"""Regressions for data-driven planning and honest report delivery."""

from yanji.agents import planner
from yanji.agents.writer import polish, write_discussion
from yanji.interpretation import (
    build_search_queries,
    design_seed,
    discussion_seed,
    extract_findings,
    topic_seed,
)


def test_planner_prompt_has_no_named_magnesium_cookbook():
    assert "Magnesium" not in planner.PLANNER_SYSTEM
    assert "Mg_group" not in planner.PLANNER_SYSTEM
    assert "数据画像" in planner.PLANNER_SYSTEM or "project_context" in planner.PLANNER_SYSTEM


def test_report_seeds_are_not_deliverable_prose():
    # Purpose seed may carry the scientific theme; methods/discussion stay blank
    # so the writer must draft them from evidence rather than shipping boilerplate.
    assert topic_seed("任意研究问题") == "任意研究问题"
    assert topic_seed("请根据所选文件推荐分析") == ""
    assert design_seed({"summary": "x", "steps": []}, ["method"]) == ""
    assert discussion_seed([{"statement": "发现A"}], 3) == ""


def test_polish_failure_does_not_ship_purpose_template():
    sections = [
        {"id": "purpose", "title": "研究主题", "text": "", "evidence_ids": [], "artifact_ids": []},
        {
            "id": "methods",
            "title": "材料与方法",
            "text": "",
            "evidence_ids": [],
            "artifact_ids": [],
        },
        {
            "id": "result_0",
            "title": "研究结果",
            "text": "rho=0.31，q=0.04。",
            "evidence_ids": [],
            "artifact_ids": [],
        },
        {
            "id": "limitations",
            "title": "局限与说明",
            "text": "",
            "evidence_ids": [],
            "artifact_ids": [],
        },
        {"id": "inputs", "title": "附录", "text": "data", "evidence_ids": [], "artifact_ids": []},
    ]

    def bad_model(*_a, **_k):
        return {"summary": "坏结果", "sections": []}

    updated, status, warning = polish(
        "研究问题",
        sections,
        [],
        [{"metrics": {"rho": 0.31}, "summary": "rho=0.31，q=0.04。"}],
        bad_model,
    )
    assert status == "template"
    assert warning
    purpose = next(s for s in updated if s["id"] == "purpose")
    methods = next(s for s in updated if s["id"] == "methods")
    result = next(s for s in updated if s["id"] == "result_0")
    # Keep the scientific theme seed; never invent boilerplate purpose prose.
    assert purpose["text"] == "研究问题"
    assert methods["text"] == ""
    assert "本研究旨在" not in purpose["text"]
    assert result["text"] == "rho=0.31，q=0.04。"


def test_discussion_failure_leaves_section_unwritten(monkeypatch):
    monkeypatch.setattr(
        "yanji.discussion.build_discussion_brief",
        lambda *a: ({"topics": []}, ""),
    )

    def boom(*_a, **_k):
        raise ValueError("bad draft")

    section, warning = write_discussion(
        "研究问题",
        {},
        [{"statement": "实体A：正相关（校正q<0.05）。"}],
        [],
        [],
        boom,
    )
    assert section["text"] == ""
    assert section.get("unwritten")
    assert "尚未形成通过证据" not in section["text"]
    assert "主要发现：" not in section["text"]
    assert "bad draft" in warning or "observations=" in warning


def test_literature_queries_do_not_inject_unrelated_domains():
    finding = {
        "label": "TP53",
        "kind": "association",
        "direction": "负相关",
        "context": "expression association",
        "statement": "TP53：负相关（校正q<0.05）。",
    }
    queries = build_search_queries(finding, objective="TP53 expression and tumor grade")
    joined = " ".join(queries).lower()
    assert "tp53" in joined
    assert "autism" not in joined and "asd" not in joined
    assert "gut microbiota" not in joined and "intestinal microbiome" not in joined


def test_extract_findings_works_for_generic_program_tables(project, tmp_path, monkeypatch):
    table = tmp_path / "assoc.tsv"
    table.write_text("gene\toutcome\teffect\tp\tq\nBRCA1\tgrade\t-0.22\t0.001\t0.02\n")
    monkeypatch.setattr("yanji.reports.artifact_path", lambda *a: table)
    findings = extract_findings(
        [
            {
                "skill": "custom_analysis",
                "status": "success",
                "summary": "自定义关联完成",
                "artifacts": [
                    {"id": "table", "artifact_type": "table", "output_key": "associations"}
                ],
            }
        ],
        project["id"],
        "BRCA1 expression and tumor grade",
    )
    assert findings[0]["label"] == "BRCA1"
    assert findings[0]["direction"] == "负相关"
    assert "BRCA1" in findings[0]["statement"]
    assert "自定义关联完成" not in findings[0]["statement"]
    joined = " ".join(findings[0]["queries"]).lower()
    assert "brca1" in joined
    assert "autism" not in joined
