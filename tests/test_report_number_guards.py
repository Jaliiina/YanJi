"""Regressions from failed real report generation, independent of its disease domain."""

from decimal import Decimal

from yanji.agents.writer import _checked_numbers, _numbers, write_discussion
from yanji.data import DataError
from yanji.interpretation import entity_terms, extract_findings, gather_literature


def test_statistical_decision_rule_is_not_a_measured_p_value():
    allowed = _numbers("0.045866 0.8")
    contexts = [{"tables": [{"rows": [{"q": 0.045866}, {"q": 0.8}]}]}]
    assert _checked_numbers("以q<0.05为显著性阈值，最小q=0.0459。", allowed, contexts)
    assert _checked_numbers("其他比较未达到校正q<0.05。", allowed, contexts)
    assert not _checked_numbers("所有比较q<0.05。", allowed, contexts)
    assert not _checked_numbers("q=0.05。", allowed, contexts)
    non_significant = [{"tables": [{"rows": [{"q": 0.2}, {"q": 0.8}]}]}]
    assert _checked_numbers("所有q值均大于0.05。", allowed, non_significant)
    assert not _checked_numbers("所有q值均大于0.05。", allowed, contexts)


def test_metal_and_adjusted_effect_are_not_misread_as_outcome(project, tmp_path, monkeypatch):
    table = tmp_path / "metal.tsv"
    table.write_text(
        "metal\toutcome\trho_raw\trho_adjusted\tp\tq\nUranium\tSCALE-总\t0.1\t-0.177\t0.004\t0.09\n"
    )
    monkeypatch.setattr("yanji.reports.artifact_path", lambda *a: table)
    findings = extract_findings(
        [
            {
                "skill": "program",
                "status": "success",
                "summary": "BH校正",
                "artifacts": [{"id": "table", "artifact_type": "table"}],
            }
        ],
        project["id"],
        "暴露与评分的关系",
    )
    assert findings[0]["label"] == "Uranium"
    assert findings[0]["direction"] == "负相关"
    assert "未达到" in findings[0]["significance"]
    assert "SCALE-总" in findings[0]["statement"]


def test_measure_alias_removes_internal_total_or_dimension_suffix():
    assert "SCALE" in entity_terms({"kind": "measure", "label": "SCALE-总"})
    assert "SCALE" in entity_terms({"kind": "measure", "label": "SCALE-3"})


def test_local_evidence_survives_remote_failure_and_irrelevant_remote_hits(project, monkeypatch):
    local = {
        "id": "local",
        "title": "TP53 function",
        "snippet": "TP53 regulates the cellular response.",
        "level": "摘要",
    }
    monkeypatch.setattr("yanji.literature.search", lambda *a, **kw: [local])

    def unavailable(*a, **kw):
        raise DataError("PubMed timeout")

    monkeypatch.setattr("yanji.pubmed.search", unavailable)
    findings = [{"kind": "association", "label": "TP53", "query": "TP53 AND cancer"}]
    items, _, warnings = gather_literature(project["id"], "TP53 and cancer", findings)
    assert [h["id"] for h in items] == ["local"]
    assert warnings
    monkeypatch.setattr(
        "yanji.pubmed.search",
        lambda *a, **kw: [
            {
                "id": "wrong",
                "title": "Unrelated",
                "snippet": "Unrelated cancer research.",
                "level": "摘要",
            }
        ],
    )
    items, _, _ = gather_literature(project["id"], "TP53 and cancer", findings)
    assert [h["id"] for h in items] == ["local"]


def test_available_evidence_cannot_be_silently_omitted(monkeypatch):
    monkeypatch.setattr(
        "yanji.discussion.build_discussion_brief",
        lambda *a: (
            {
                "topics": [
                    {"finding_indices": [0], "evidence_points": [{"evidence_id": "literature:x"}]}
                ]
            },
            "",
        ),
    )
    section, warning = write_discussion(
        "研究问题",
        {},
        [{"statement": "本次发现"}],
        [],
        [],
        lambda *a, **kw: {"text": "现有文献不足。", "claims": [], "evidence_ids": []},
    )
    assert "必须据此形成有引用的解释" in warning
    assert not section["claims"]


def test_report_table_keeps_entity_adjusted_effect_and_significance(project, tmp_path, monkeypatch):
    from yanji import reports

    table = tmp_path / "metal.tsv"
    table.write_text(
        "ID\tmetal\toutcome\trho_raw\trho_adjusted\tn\tp\tq\n0\tUranium\tSCALE\t0.1\t-0.177\t200\t0.004\t0.09\n"
    )
    monkeypatch.setattr(reports, "artifact_path", lambda *a: table)
    monkeypatch.setattr(
        reports.db,
        "get",
        lambda *a: {
            "results": [{"summary": "BH校正", "artifacts": [{"id": "a", "artifact_type": "table"}]}]
        },
    )
    rows = reports.result_table({"run_id": "r", "project_id": project["id"]}, "result_0")
    assert rows[0][:2] == ["金属", "结局指标"]
    assert "调整后相关系数" in rows[0] and "校正后 q 值" in rows[0]
    assert Decimal(rows[1][rows[0].index("校正后 q 值")]) == Decimal("0.09")
