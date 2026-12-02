"""A retry repairs missing observations across a DAG, not just the traceback."""

from copy import deepcopy

import pytest

from yanji import adaptive, agent, data, db, worker
from yanji.contracts import AnalysisPlan, AnalysisProgram, ImportOptions
from yanji.graph_repair import actual_outputs, repair_graph, retain_results
from yanji.skills.context import Context


@pytest.fixture
def broken_chain(project, monkeypatch):
    monkeypatch.setattr(adaptive, "available", lambda: True)
    pid = project["id"]
    meta = data.import_bytes(
        pid,
        "clinical.tsv",
        b"sample_id\tx\ty\nF1\t1\t6\nF2\t2\t5\nF3\t3\t4\nF4\t4\t3\nF5\t5\t2\nF6\t6\t1",
        ImportOptions(kind="metadata"),
    )
    matrix = data.import_bytes(
        pid,
        "pathways.tsv",
        b"feature\tF1_combined\tF2_combined\tF3_combined\tF4_combined\tF5_combined\tF6_combined\nPWY1|speciesA\t1\t2\t3\t4\t5\t6",
        ImportOptions(kind="functional", unit="other"),
    )

    def program(inputs, name, columns, code=""):
        return {
            "method": "使用真实逐样本观测值做Spearman关联，BH校正，不改变样本范围。",
            "inputs": inputs,
            "requirements": [{"id": "r1", "description": "保留实际观测和关联方向"}],
            "outputs": [{"name": name, "kind": "table", "title": name, "columns": columns}],
            "code": code,
        }

    plan = AnalysisPlan.model_validate(
        {
            "objective": "x—通路—y探索性关联",
            "summary": "同一批样本的关联",
            "steps": [
                {
                    "id": "s1",
                    "skill": "custom_analysis",
                    "program": program(
                        [meta["id"], matrix["id"]],
                        "cohort",
                        ["x", "y", "n_features"],
                        "frame = tables.copy()",
                    ),
                },
                {
                    "id": "s2",
                    "skill": "custom_analysis",
                    "program": program(
                        [], "assoc_x", ["feature", "rho", "p", "q"], "frame = tables['data']"
                    ),
                    "depends_on": ["s1"],
                    "inputs": {"data": {"step_id": "s1", "output": "cohort"}},
                },
                {
                    "id": "s3",
                    "skill": "custom_analysis",
                    "program": program(
                        [], "assoc_y", ["feature", "rho", "p", "q"], "frame = tables['data']"
                    ),
                    "depends_on": ["s1"],
                    "inputs": {"data": {"step_id": "s1", "output": "cohort"}},
                },
                {
                    "id": "s4",
                    "skill": "custom_analysis",
                    "program": program([], "combined", ["feature"], "frame = results.copy()"),
                    "depends_on": ["s2", "s3"],
                    "inputs": {
                        "left": {"step_id": "s2", "output": "assoc_x"},
                        "right": {"step_id": "s3", "output": "assoc_y"},
                    },
                },
            ],
        }
    )
    snapshot = agent.snapshot(pid)
    row = db.create(
        "plan",
        pid,
        **plan.model_dump(),
        snapshot=snapshot,
        dataset_ids=None,
        fingerprint=agent.fingerprint(snapshot),
        origin="model",
        planner_version="5.0",
    )
    run = db.create(
        "run",
        pid,
        plan_id=row["id"],
        plan=plan.model_dump(),
        snapshot=snapshot,
        status="failed",
        progress=25,
        results=[],
        cancel_requested=False,
        failures=[
            {"step_id": "s2", "detail": "tables为空"},
            {"step_id": "s3", "detail": "缺少逐特征观测值"},
        ],
    )
    ctx = Context(pid, run["id"], "s1", snapshot, {})
    cohort = data.load_frame(meta).copy()
    cohort["n_features"] = 1
    ctx.table(cohort, "cohort", "仅包含样本信息和数量")
    result = {
        "step_id": "s1",
        "skill": "custom_analysis",
        "status": "success",
        "artifacts": ctx.artifacts,
        "evidence": [],
        "metrics": {},
    }
    run = db.update(run["id"], results=[result])
    revised = plan.model_dump()
    for step in revised["steps"]:
        if step["id"] in {"s2", "s3"}:
            step["program"]["inputs"] = [matrix["id"]]
    return run, revised, matrix


def install_repair(monkeypatch, revised):
    calls = []
    monkeypatch.setattr(agent, "model_json", lambda *a, **kw: deepcopy(revised))
    monkeypatch.setattr(
        adaptive, "review_design", lambda *a, **kw: calls.append(kw["confirmed_plan"])
    )

    def generate(program, datasets, objective, **kwargs):
        aliases = list(kwargs["upstream"])
        code = "\n".join(
            [
                f"raw = tables[{program.inputs[0]!r}]" if program.inputs else "",
                *[f"frame = results[{alias!r}]" for alias in aliases],
            ]
        )
        updated = program.model_copy(update={"code": code})
        adaptive.validate_spec(
            updated, datasets, has_upstream=bool(aliases), upstream_aliases=aliases
        )
        return updated

    monkeypatch.setattr(adaptive, "generate", generate)
    return calls


def test_retry_repairs_missing_matrix_and_resumes_downstream(broken_chain, client, monkeypatch):
    run, revised, matrix = broken_chain
    reviews = install_repair(monkeypatch, revised)
    response = client.post(f"/api/v1/projects/{run['project_id']}/runs/{run['id']}/retry")
    assert response.status_code == 200
    queued = response.json()
    assert queued["repair_requested"] and len(queued["repair_failures"]) == 2
    observed = actual_outputs(queued)["s1.cohort"]
    assert observed["columns"] == ["x", "y", "n_features"]
    assert observed["value_examples"]["n_features"] == ["1", "1", "1"]
    called = []

    def compute(run, step, *args):
        called.append(step["id"])
        if step["id"] in {"s2", "s3"}:
            assert step["program"]["inputs"] == [matrix["id"]]
            assert step["inputs"]["data"]["step_id"] == "s1"
        return {
            "step_id": step["id"],
            "skill": step["skill"],
            "status": "success",
            "summary": "完成",
            "artifacts": [],
            "evidence": [],
            "metrics": {},
        }

    monkeypatch.setattr(worker, "execute_step", compute)
    worker.run_one(worker.claim_next())
    final = db.get(run["id"], "run")
    assert final["status"] == "completed" and not final["repair_requested"]
    assert called == ["s2", "s3", "s4"]
    assert final["results"][0] == run["results"][0]
    assert reviews[0]["objective"] == run["plan"]["objective"]
    audit = db.get(final["repair_history"][0], "plan_repair")
    assert audit["retained_steps"] == ["s1"]
    assert audit["original_plan"]["steps"][1]["program"]["inputs"] == []


def test_changed_producer_invalidates_successful_descendants(broken_chain):
    run, revised, _ = broken_chain
    revised = deepcopy(run["plan"])
    results = [{"step_id": step["id"], "status": "success"} for step in revised["steps"]]
    assert len(retain_results(run["plan"], revised, results)) == 4
    revised["steps"][0]["program"]["outputs"][0]["columns"].append("real_abundance")
    assert retain_results(run["plan"], revised, results) == []


def test_missing_input_automatically_escalates_to_graph_repair(broken_chain, monkeypatch):
    run, revised, matrix = broken_chain
    install_repair(monkeypatch, revised)
    called = []

    def compute(run, step, *args):
        called.append(step["id"])
        if step["id"] in {"s2", "s3"} and not step["program"]["inputs"]:
            raise RuntimeError("KeyError: missing feature observations")
        if step["id"] in {"s2", "s3"}:
            assert step["program"]["inputs"] == [matrix["id"]]
        return {
            "step_id": step["id"],
            "skill": step["skill"],
            "status": "success",
            "summary": "完成",
            "artifacts": [],
            "evidence": [],
            "metrics": {},
        }

    monkeypatch.setattr(worker, "execute_step", compute)
    worker.run_one(run)
    final = db.get(run["id"], "run")
    assert final["status"] == "completed" and final["graph_repair_attempts"] == 1
    assert called == ["s2", "s3", "s2", "s3", "s4"]
    assert final["results"][0] == run["results"][0]


def test_failed_graph_repair_preserves_plan_and_results(broken_chain, client, monkeypatch):
    run, revised, _ = broken_chain
    revised["objective"] = "改成另一个研究"
    monkeypatch.setattr(agent, "model_json", lambda *a, **kw: deepcopy(revised))
    client.post(f"/api/v1/projects/{run['project_id']}/runs/{run['id']}/retry")
    monkeypatch.setattr(worker, "execute_step", lambda *a: pytest.fail("无效修复不能启动计算"))
    worker.run_one(worker.claim_next())
    final = db.get(run["id"], "run")
    assert final["status"] == "failed" and "不能更换" in final["repair_error"]
    assert final["plan"] == run["plan"] and final["results"] == run["results"]
    assert not db.list_records("plan_repair", run["project_id"])


def test_cancelled_repair_does_not_commit(broken_chain, monkeypatch):
    run, revised, _ = broken_chain
    db.update(run["id"], cancel_requested=True)
    monkeypatch.setattr(agent, "model_json", lambda *a, **kw: pytest.fail("已取消不能调用模型"))
    with pytest.raises(data.DataError, match="取消"):
        repair_graph(run)
    assert db.get(run["id"], "run")["plan"] == run["plan"]


@pytest.mark.parametrize(
    "code,raw,aliases",
    [
        ("a = tables['data']", [], ["data"]),
        ("a = list(tables.values())[0]", [], ["data"]),
        ("a = results['analysis_matrix']", [], ["data"]),
        ("a = tables['missing_file']", ["real_file"], []),
    ],
)
def test_unbound_input_access_rejected_before_execution(code, raw, aliases):
    program = AnalysisProgram(
        method="检查输入",
        inputs=raw,
        requirements=[{"id": "r1", "description": "保留原始观测"}],
        outputs=[{"name": "data", "kind": "table", "title": "数据"}],
        code=code,
    )
    with pytest.raises(adaptive.ProgramFailure, match="绑定"):
        adaptive.validate_input_access(program, aliases)


def test_graph_repair_accepts_model_null_annotations(broken_chain, monkeypatch):
    run, revised, matrix = broken_chain
    revised["steps"][2]["program"]["inputs_note"] = None
    install_repair(monkeypatch, revised)
    repaired = repair_graph(run)
    assert repaired["plan"]["steps"][2]["program"]["inputs"] == [matrix["id"]]
    assert "inputs_note" not in repaired["plan"]["steps"][2]["program"]


def test_retry_of_fixed_runtime_contract_keeps_plan_and_successful_results(broken_chain, client):
    run, _, _ = broken_chain
    failures = [
        {"step_id": identity, "detail": "NameError: name 'input_namespaces' is not defined"}
        for identity in ["s2", "s3"]
    ]
    db.update(run["id"], failures=failures)
    response = client.post(f"/api/v1/projects/{run['project_id']}/runs/{run['id']}/retry")
    assert response.status_code == 200, response.text
    queued = response.json()
    assert queued["repair_requested"] is False
    assert queued["plan"] == run["plan"]
    assert queued["results"] == run["results"]


def test_graph_repair_retries_malformed_model_json(broken_chain, monkeypatch):
    run, revised, _ = broken_chain
    install_repair(monkeypatch, revised)
    calls = []

    def model(messages, **kwargs):
        calls.append(list(messages))
        if len(calls) == 1:
            raise agent.ModelError("模型返回的内容不是合法 JSON。")
        assert "合法 JSON" in messages[-1]["content"]
        return deepcopy(revised)

    monkeypatch.setattr(agent, "model_json", model)
    repaired = repair_graph(run)
    assert len(calls) == 2
    assert repaired["repair_requested"] is False
    assert repaired["results"] == run["results"]


def test_retry_invalidates_results_from_an_older_custom_engine(broken_chain, client):
    run, _, _ = broken_chain
    results = deepcopy(run["results"])
    results[0]["version"] = "1.6.0"
    db.update(run["id"], results=results)
    response = client.post(f"/api/v1/projects/{run['project_id']}/runs/{run['id']}/retry")
    assert response.status_code == 200
    assert response.json()["results"] == []


@pytest.mark.parametrize(
    "detail",
    [
        "ValueError: 图表须与确认的方案一致：top_associations_heatmap",
        "第 17 行输出未遵守确认方案：emit_chart 的名称 'extra' 未声明为 chart",
        "ValueError: 结果表名称须与确认的方案一致，且不能重复：extra",
        "计算失败（退出码 71）：sandbox-exec: sandbox_apply: Operation not permitted",
    ],
)
def test_output_contract_retry_repairs_code_without_redesign(broken_chain, client, detail):
    run, _, _ = broken_chain
    db.update(run["id"], failures=[{"step_id": "s2", "detail": detail}])
    response = client.post(f"/api/v1/projects/{run['project_id']}/runs/{run['id']}/retry")
    assert response.status_code == 200, response.text
    queued = response.json()
    assert queued["repair_requested"] is False
    assert queued["plan"] == run["plan"]
    assert queued["results"] == run["results"]
