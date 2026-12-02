"""Sample clarification must survive the dataset revision it creates itself."""

from copy import deepcopy

import pytest

from yanji import agent, data, db
from yanji.contracts import AnalysisPlan, ClarifyRequest, ImportOptions
from yanji.data import DataError
from yanji.plan_inputs import rebind_plan_inputs, resume_sample_mapping


@pytest.fixture
def pending(project):
    pid = project["id"]
    meta = data.import_bytes(
        pid,
        "meta.tsv",
        b"sample\tCalcium\nF1\t1\nF2\t2\nF3-Z\t3\nF4-L\t4\n",
        ImportOptions(kind="metadata"),
    )
    taxa = data.import_bytes(
        pid,
        "tax.tsv",
        b"feature\tF1\tF2\tF3\tF4\ns__Species\t1\t2\t3\t4\n",
        ImportOptions(kind="taxonomy", unit="counts"),
    )
    spec = {
        "method": "按确认的样本对应关系连接样本信息和丰度，计算相关。",
        "inputs": [meta["id"], taxa["id"]],
        "requires_independent": False,
        "requirements": [{"id": "r1", "description": "使用匹配后的真实数据"}],
        "outputs": [
            {
                "name": "correlations",
                "kind": "table",
                "title": "关联",
                "columns": ["rho"],
                "min_rows": 0,
            }
        ],
        "code": "",
    }
    parsed = AnalysisPlan(
        objective="Calcium与菌种的关系",
        summary="检查关联",
        steps=[{"id": "s1", "skill": "custom_analysis", "program": spec}],
    )
    snap = agent.snapshot(pid, [meta["id"], taxa["id"]])
    plan = db.create(
        "plan",
        pid,
        **parsed.model_dump(exclude={"clarifications", "questions"}),
        questions=["确认样本对应"],
        clarifications=[
            {
                "id": "c1",
                "kind": "samples",
                "code": "samples_unmatched",
                "dataset_id": taxa["id"],
                "prompt": "确认样本对应",
                "items": [{"value": "F3"}, {"value": "F4"}],
            }
        ],
        dataset_ids=[meta["id"], taxa["id"]],
        snapshot=snap,
        fingerprint=agent.fingerprint(snap),
        origin="model",
        request_mode="agent",
        request_parameters={},
        planner_version="6.0",
    )
    body = ClarifyRequest(answers=[{"id": "c1", "mapping": {"F3": "F3-Z", "F4": "F4-L"}}])
    return pid, meta, taxa, plan, body


def test_first_submission_rebinds_custom_program_inputs_and_snapshot(pending, monkeypatch):
    pid, old, _, plan, body = pending
    generated = []

    def fill(state):
        generated.append(state.plan.steps[0].program.inputs)

    monkeypatch.setattr("yanji.agents.planner.fill_programs", fill)
    ready = agent.clarify(pid, plan["id"], body)
    newer = data.active(pid)[0]
    assert newer["parent_version"] == old["id"]
    assert old["id"] not in ready["dataset_ids"]
    assert ready["steps"][0]["program"]["inputs"][0] == newer["id"]
    assert ready["snapshot"]["datasets"]["metadata"] == newer["id"]
    assert ready["fingerprint"] == agent.fingerprint(ready["snapshot"])
    assert generated == [[newer["id"], plan["dataset_ids"][1]]]


def test_retry_after_programmer_failure_reuses_exact_mapping_version(pending, monkeypatch):
    pid, old, _, plan, body = pending

    def fail(*args, **kwargs):
        raise agent.ModelError("模拟程序生成失败")

    monkeypatch.setattr("yanji.agents.planner.fill_programs", fail)
    with pytest.raises(agent.ModelError):
        agent.clarify(pid, plan["id"], body)
    newer = next(d for d in data.active(pid) if d["data_type"] == "metadata")
    count = len(db.list_records("dataset", pid))
    monkeypatch.setattr("yanji.agents.planner.fill_programs", lambda state: None)
    ready = agent.clarify(pid, plan["id"], body)
    assert ready["dataset_ids"][0] == newer["id"]
    assert len(db.list_records("dataset", pid)) == count
    assert ready["clarification_log"][0]["answer"] == "F3 对应 F3-Z；F4 对应 F4-L"
    assert db.get(plan["id"])["dataset_ids"][0] == old["id"]


def test_recovery_checks_all_values_not_only_source_hash(pending, monkeypatch):
    pid, old, _, plan, body = pending
    newer = data.remap(old["id"], {"F3-Z": "F3", "F4-L": "F4"}, [])
    real_load = data.load_frame

    def changed(dataset):
        frame = real_load(dataset)
        if dataset["id"] == newer["id"]:
            frame.iloc[0, 0] = 999
        return frame

    monkeypatch.setattr("yanji.plan_inputs.load_frame", changed)
    with pytest.raises(DataError, match="无法确认"):
        resume_sample_mapping(pid, plan, body.answers)


def test_recovery_rejects_a_different_uploaded_file(pending):
    pid, _, _, plan, body = pending
    data.import_bytes(
        pid,
        "another.tsv",
        b"sample\tCalcium\nF1\t1\nF2\t2\nF3\t3\nF4\t4\n",
        ImportOptions(kind="metadata"),
    )
    # Remove the old selection as a genuine replacement, rather than a remap descendant.
    project = db.get(pid)
    db.update(pid, material_ids=[i for i in project["material_ids"] if i != plan["dataset_ids"][0]])
    with pytest.raises(DataError, match="无法确认"):
        resume_sample_mapping(pid, plan, body.answers)


def test_recovery_rejects_answers_that_do_not_match_the_saved_mapping(pending):
    pid, old, _, plan, _ = pending
    data.remap(old["id"], {"F3-Z": "F3", "F4-L": "F4"}, [])
    changed = ClarifyRequest(answers=[{"id": "c1", "mapping": {"F3": "F4-L", "F4": "F3-Z"}}])
    with pytest.raises(DataError, match="无法确认"):
        resume_sample_mapping(pid, plan, changed.answers)


def test_all_structured_bindings_are_updated_and_old_code_is_invalidated():
    plan = {
        "dataset_ids": ["old", "tax"],
        "request_parameters": {"metadata_id": "old"},
        "steps": [
            {
                "id": "s1",
                "parameters": {
                    "dataset_id": "old",
                    "right_dataset_id": "old",
                    "preparation": [{"dataset_id": "old", "column": "Calcium"}],
                },
                "program": {
                    "inputs": ["old", "tax"],
                    "code": "tables['old']",
                    "method": "保留研究方法",
                },
                "inputs": {"old": {"step_id": "s0", "output": "old"}},
            }
        ],
        "clarifications": [
            {"dataset_id": "old", "options": [{"dataset_id": "old", "field": "Calcium"}]}
        ],
    }
    original = deepcopy(plan)
    updated = rebind_plan_inputs(plan, {"old": "new"})
    assert updated["steps"][0]["parameters"]["preparation"][0]["dataset_id"] == "new"
    assert updated["steps"][0]["program"]["inputs"] == ["new", "tax"]
    assert not updated["steps"][0]["program"]["code"]
    assert updated["steps"][0]["inputs"] == original["steps"][0]["inputs"]
    assert updated["request_parameters"]["metadata_id"] == "new"
    assert plan == original
