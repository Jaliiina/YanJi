"""Report editing improves prose while retaining computed facts and references."""

import json
from copy import deepcopy

import pytest

from yanji.agents.writer import polish


@pytest.fixture
def sections():
    return [
        {
            "id": "inputs",
            "text": "clinical.tsv · 版本 1 · 100 样本",
            "evidence_ids": [],
            "artifact_ids": [],
        },
        {"id": "purpose", "text": "研究钙与评分的关系", "evidence_ids": [], "artifact_ids": []},
        {
            "id": "result_0",
            "text": "有效样本 100，rho=0.31，q=0.04。",
            "evidence_ids": ["ev1"],
            "artifact_ids": ["figure1"],
        },
        {"id": "limitations", "text": "", "evidence_ids": [], "artifact_ids": []},
        {"id": "reproduction", "text": "运行编号 run1", "evidence_ids": [], "artifact_ids": []},
    ]


def response(sections):
    return {
        "sections": [
            {"id": s["id"], "text": s["text"]}
            for s in sections
            if s["id"] not in {"inputs", "reproduction"}
        ]
    }


def test_writer_rewrites_actual_prose_and_keeps_links(sections):
    original = deepcopy(sections)
    evidence = [{"id": "ev1", "statement": "关联结果"}]

    def model(messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        assert payload["evidence"] == evidence
        assert all(s["id"] not in {"inputs", "reproduction"} for s in payload["editable_sections"])
        answer = response(sections)
        answer["sections"][1]["text"] = (
            "钙含量与评分呈正相关（rho=0.31，q=0.04）；分析纳入有效样本 100。"
        )
        return answer

    edited, status, warning = polish("研究关系", sections, evidence, [], model)
    assert status == "assisted" and not warning
    assert edited[2]["text"] != sections[2]["text"]
    assert edited[2]["evidence_ids"] == ["ev1"] and edited[2]["artifact_ids"] == ["figure1"]
    assert edited[0] == sections[0] and edited[-1] == sections[-1]
    assert sections == original


@pytest.mark.parametrize("problem", ["number", "omission", "ids", "empty", "limitation"])
def test_invalid_polish_keeps_computed_report_without_disclaimer(sections, problem):
    answer = response(sections)
    if problem == "number":
        answer["sections"][1]["text"] = answer["sections"][1]["text"].replace("0.31", "0.91")
    elif problem == "omission":
        answer["sections"][1]["text"] = "有效样本 100，rho=0.31。"
    elif problem == "ids":
        answer["sections"][1]["id"] = "invented"
    elif problem == "empty":
        answer["sections"][1]["text"] = ""
    else:
        answer["sections"][2]["text"] = "请专业人士审核，仅供参考。"
    edited, status, warning = polish("研究关系", sections, [], [], lambda *a, **kw: answer)
    assert status == "template" and warning
    purpose = next(s for s in edited if s["id"] == "purpose")
    result = next(s for s in edited if s["id"] == "result_0")
    # Keep the research theme; never invent boilerplate purpose prose.
    assert purpose["text"] in {"", "研究关系", sections[1]["text"]}
    assert "本研究旨在" not in purpose["text"]
    assert result["text"] == sections[2]["text"]
    assert not next(s for s in edited if s["id"] == "limitations")["text"]


def test_unavailable_writer_does_not_fail_completed_analysis(sections):
    from yanji.agent import ModelError

    def unavailable(*args, **kwargs):
        raise ModelError("连接失败")

    edited, status, warning = polish("研究关系", sections, [], [], unavailable)
    assert status == "template"
    purpose = next(s for s in edited if s["id"] == "purpose")
    result = next(s for s in edited if s["id"] == "result_0")
    assert purpose["text"] in {"", "研究关系", sections[1]["text"]}
    assert result["text"] == sections[2]["text"]
    assert warning and all("润色暂未完成" not in s["text"] for s in edited)


def test_writer_can_use_verified_metrics_and_write_specific_titles(sections):
    answer = response(sections)
    answer["summary"] = "在 100 个有效样本中观察到正相关，实际检验 8505 个特征。"
    answer["sections"][1]["title"] = "钙含量与评分的关联"
    answer["sections"][1]["text"] = (
        "100 个有效样本的相关系数 rho=0.310，q=0.040；共检验 8505 个特征。"
    )
    results = [{"metrics": {"tested_rows": 8505, "attempts": 3}}]

    def model(messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        assert payload["verified_metrics"]["result_0"] == {"tested_rows": 8505}
        return answer

    edited, status, _ = polish("研究关系", sections, [], results, model)
    assert status == "assisted"
    assert next(s for s in edited if s["id"] == "key_findings")["evidence_ids"] == []
    assert next(s for s in edited if s["id"] == "result_0")["title"] == "钙含量与评分的关联"


def test_invalid_writer_response_gets_specific_feedback_before_fallback(sections):
    calls = []

    def model(messages, **kwargs):
        calls.append(list(messages))
        answer = response(sections)
        if len(calls) == 1:
            answer["sections"][1]["text"] = "无关联。"
        else:
            assert "result_0" in messages[-1]["content"] and "遗漏" in messages[-1]["content"]
            assert json.loads(messages[-2]["content"])["sections"][1]["text"] == "无关联。"
        return answer

    edited, status, warning = polish("研究关系", sections, [], [], model)
    assert status == "assisted" and not warning and len(calls) == 2
    assert edited[2]["text"] == sections[2]["text"]


def test_failed_polish_exposes_actual_reason(sections):
    _, status, warning = polish("研究关系", sections, [], [], lambda *a, **kw: {"sections": []})
    assert status == "template" and "章节不完整" in warning


def test_table_excerpt_uses_pathway_and_species_instead_of_row_index(tmp_path, monkeypatch):
    from yanji import reports

    table = tmp_path / "associations.tsv"
    table.write_text(
        "ID\tpathway\tspecies_key\tn\trho\tp\tq\n0\tPWY1\ts__Species_A\t191\t0.2\t0.01\t0.4\n"
    )
    monkeypatch.setattr(
        reports.db,
        "get",
        lambda *a: {"results": [{"artifacts": [{"id": "a1", "artifact_type": "table"}]}]},
    )
    monkeypatch.setattr(reports, "artifact_path", lambda *a: table)
    rows = reports.result_table({"run_id": "run1", "project_id": "project1"}, "result_0")
    assert rows[0][:2] == ["通路", "菌种"]
    assert rows[1][:2] == ["PWY1", "Species A"]
    assert rows[1][2:] == ["0.2", "191", "0.01", "0.4"]


def test_existing_report_can_be_polished_without_recomputing(
    client, project, sections, monkeypatch
):
    from yanji import db

    pid = project["id"]
    run = db.create("run", pid, status="completed", plan={"objective": "研究关系"}, results=[])
    report = db.create(
        "report",
        pid,
        run_id=run["id"],
        revision=1,
        sections=sections,
        evidence=[],
        ai_status="template",
        ai_warning="写作未完成",
    )
    answer = response(sections)
    answer["sections"][1]["text"] = "100 个有效样本显示正相关（rho=0.31，q=0.04）。"
    monkeypatch.setattr("yanji.agent.model_json", lambda *a, **kw: answer)
    url = f"/api/v1/projects/{pid}/reports/{report['id']}/polish"
    polished = client.post(url, json={"expected_revision": 1})
    assert polished.status_code == 200, polished.text
    assert polished.json()["revision"] == 2 and polished.json()["ai_status"] == "assisted"
    assert db.get(run["id"])["status"] == "completed"
    assert client.post(url, json={"expected_revision": 1}).status_code == 409


def test_polish_will_not_overwrite_an_edit_made_during_generation(
    client, project, sections, monkeypatch
):
    from yanji import db

    pid = project["id"]
    run = db.create("run", pid, plan={"objective": "研究关系"}, results=[])
    report = db.create("report", pid, run_id=run["id"], revision=1, sections=sections, evidence=[])

    def model(*a, **kw):
        db.update(report["id"], revision=2, title="用户刚刚修改的标题")
        return response(sections)

    monkeypatch.setattr("yanji.agent.model_json", model)
    result = client.post(
        f"/api/v1/projects/{pid}/reports/{report['id']}/polish", json={"expected_revision": 1}
    )
    assert result.status_code == 409
    assert db.get(report["id"])["title"] == "用户刚刚修改的标题"
