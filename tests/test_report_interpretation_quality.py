"""Regression checks for grounded interpretation, citation numbering and figure captions."""

import json

import pytest

from yanji.agents.writer import polish, write_discussion
from yanji.interpretation import (
    build_search_queries,
    extract_findings,
    finalize_citations,
    gather_literature,
    result_contexts,
    screen_literature,
)


def paper(identifier="paper1", snippet="Bacteroides fragilis responds to dietary calcium."):
    return {
        "id": identifier,
        "title": "Bacteroides fragilis and calcium",
        "snippet": snippet,
        "level": "摘要",
        "year": "2024",
    }


def evidence(number=2):
    return {
        "id": "literature:p",
        "statement": "Example paper",
        "citation_number": number,
        "values": paper(),
        "parameters": {"source": "literature"},
    }


def test_citation_number_is_not_checked_as_a_study_measurement():
    entry = evidence(2)
    sentence = "既往研究提示该菌对膳食钙有响应[2]。"
    response = {
        "text": sentence,
        "evidence_ids": [entry["id"]],
        "claims": [
            {"text": sentence, "evidence_ids": [entry["id"]], "quote": entry["values"]["snippet"]}
        ],
    }
    section, warning = write_discussion("研究问题", {}, [], [], [entry], lambda *a, **k: response)
    assert not warning
    assert section["claims"] and section["text"] == sentence


def test_available_papers_do_not_force_unsupported_citations():
    section, warning = write_discussion(
        "研究问题",
        {},
        [],
        [],
        [evidence()],
        lambda *a, **k: {"text": "现有文献未提供直接解释。", "claims": [], "evidence_ids": []},
    )
    assert not warning and section["evidence_ids"] == []


def test_discussion_rejects_new_study_measurements():
    _, warning = write_discussion(
        "研究问题",
        {},
        [],
        [],
        [],
        lambda *a, **k: {"text": "本研究有效样本为99999。", "claims": [], "evidence_ids": []},
    )
    assert "未提供" in warning


def test_reference_list_only_contains_used_papers_in_appearance_order():
    entries = [evidence(1), {**evidence(2), "id": "literature:other", "statement": "Cited paper"}]
    sentence = "有来源的解释[2]。"
    sections = [
        {
            "id": "discussion",
            "title": "结果解读",
            "text": sentence,
            "evidence_ids": ["literature:other"],
            "artifact_ids": [],
            "claims": [{"text": sentence, "evidence_ids": ["literature:other"], "quote": "quote"}],
        },
        {"id": "references", "text": "old"},
    ]
    updated, revised = finalize_citations(sections, entries)
    assert updated[0]["text"] == "有来源的解释[1]。"
    assert updated[0]["claims"][0]["text"] == updated[0]["text"]
    assert updated[-1]["evidence_ids"] == ["literature:other"]
    assert "Example paper" not in updated[-1]["text"]
    assert revised[1]["citation_number"] == 1
    assert entries[1]["citation_number"] == 2


def test_queries_do_not_inject_microbiome_into_other_research():
    queries = build_search_queries(
        {"kind": "association", "label": "TP53", "context": "gene expression"},
        objective="TP53 expression and cancer",
    )
    assert all("microbio" not in q and "gut" not in q for q in queries)
    assert all("TP53" in q for q in queries)
    queries = build_search_queries(
        {"kind": "summary", "label": "adjusted_regression"}, objective="钙与评分"
    )
    assert all("adjusted_regression" not in q for q in queries)


def test_low_relevance_papers_are_discarded_even_from_prestigious_journals(project, monkeypatch):
    from yanji import pubmed

    monkeypatch.setattr(
        pubmed,
        "search",
        lambda *a, **k: [
            {
                **paper("wrong", "Unrelated cancer research."),
                "title": "Unrelated paper",
                "journal": "Nature",
            },
            paper("correct"),
        ],
    )
    findings = [
        {
            "kind": "taxon",
            "label": "Bacteroides fragilis",
            "query": "Bacteroides calcium",
            "statement": "高钙组该菌丰度高",
        }
    ]
    items, retrieval, _ = gather_literature(project["id"], "钙与菌群", findings)
    assert [h["id"] for h in items] == ["correct"]
    assert items[0]["relevance_score"] >= items[0]["relevance_threshold"]
    assert retrieval["request"]["rejected"][0]["id"] == "wrong"


def test_no_broad_fallback_overrides_a_missing_entity(project, monkeypatch):
    from yanji import pubmed

    monkeypatch.setattr(
        pubmed,
        "search",
        lambda *a, **k: [
            {
                **paper("wrong", "Calcium affects gut microbiota."),
                "title": "General calcium research",
            }
        ],
    )
    items, retrieval, _ = gather_literature(
        project["id"],
        "钙与菌群",
        [{"kind": "taxon", "label": "Bacteroides fragilis", "query": "Bacteroides calcium"}],
    )
    assert not items and retrieval["status"] == "no_results"


def test_semantic_gate_requires_both_relevance_and_a_real_supporting_quote():
    items = [paper("direct"), paper("broad"), paper("fake")]
    response = {
        "assessments": [
            {"id": "direct", "score": 0.9, "scope": "direct", "quote": items[0]["snippet"]},
            {"id": "broad", "score": 0.3, "scope": "indirect", "quote": items[1]["snippet"]},
            {
                "id": "fake",
                "score": 0.95,
                "scope": "explanatory",
                "quote": "Invented evidence that does not exist",
            },
        ]
    }
    selected, warning = screen_literature(items, [], "钙与菌群", lambda *a, **k: response)
    assert not warning and [h["id"] for h in selected] == ["direct"]


def test_generated_program_table_supplies_entities_and_actual_stats(project, tmp_path, monkeypatch):
    path = tmp_path / "program.tsv"
    path.write_text(
        "ID\tfeature\thigher_group\tq\tmedian_high\tmedian_low\n0\ts__Bacteroides_fragilis\t高钙组\t0.2\t0.3\t0.1\n"
    )
    monkeypatch.setattr("yanji.reports.artifact_path", lambda *a: path)
    results = [
        {
            "skill": "program",
            "status": "success",
            "summary": "描述性差异",
            "method": "Mann-Whitney",
            "artifacts": [{"id": "table", "artifact_type": "table", "output_key": "custom"}],
        }
    ]
    findings = extract_findings(results, project["id"], "钙与菌群")
    assert findings[0]["label"] == "Bacteroides fragilis"
    assert findings[0]["statistics"]["q"] == 0.2
    assert "未达到" in findings[0]["significance"]
    contexts = result_contexts(results, project["id"])
    assert contexts[0]["tables"][0]["rows"][0]["median_high"] == 0.3


def test_custom_species_column_drives_specific_queries_instead_of_disease_only(
    project, tmp_path, monkeypatch
):
    path = tmp_path / "species.tsv"
    path.write_text(
        "ID\tspecies\tatec_score\tn\trho\tp\tq\n0\tBacteroides_intestinalis\tATEC-1\t191\t-0.31384060448\t0.0000098195\t0.01353127\n"
    )
    monkeypatch.setattr("yanji.reports.artifact_path", lambda *a: path)
    result = {
        "skill": "custom_analysis",
        "status": "success",
        "summary": "关联分析完成",
        "artifacts": [{"id": "a", "artifact_type": "table", "title": "菌种相关性"}],
    }
    findings = extract_findings([result, result], project["id"], "肠道菌种与自闭症严重程度的关系")
    assert len(findings) == 1
    assert findings[0]["label"] == "Bacteroides intestinalis"
    assert findings[0]["kind"] == "taxon"
    assert "ATEC-1" in findings[0]["statement"]
    assert "Bacteroides intestinalis" in findings[0]["query"]
    assert "autism" in findings[0]["query"]


def test_writer_accepts_valid_rounding_without_changing_counts_or_sign():
    sections = [
        {
            "id": "result_0",
            "text": "n=191，rho=-0.31384060448，q=0.01353127。",
            "artifact_ids": [],
            "evidence_ids": [],
        }
    ]

    def response(text):
        return lambda *a, **k: {"sections": [{"id": "result_0", "text": text}]}

    _, status, warning = polish("关联", sections, [], [], response("n=191，rho=-0.314，q=0.014。"))
    assert status == "assisted" and not warning
    for text in [
        "n=190，rho=-0.314，q=0.014。",
        "n=191，rho=0.314，q=0.014。",
        "n=191，rho=-0.314，q=0.01。",
    ]:
        _, status, _ = polish("关联", sections, [], [], response(text))
        assert status == "template"


def test_caption_uses_own_table_values_and_cannot_borrow_from_other_results():
    sections = [
        {
            "id": "result_0",
            "title": "差异",
            "text": "描述性差异",
            "artifact_ids": ["fig"],
            "evidence_ids": [],
        }
    ]
    contexts = [
        {"section_id": "result_0", "tables": [{"rows": [{"q": 0.2}]}]},
        {"section_id": "result_1", "tables": [{"rows": [{"q": 0.0001}]}]},
    ]
    figures = [{"artifact_id": "fig", "section_id": "result_0"}]

    def model(messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        assert payload["actual_results"] == contexts
        return {
            "sections": [
                {
                    "id": "result_0",
                    "text": "描述性差异，q=0.2。",
                    "figure_captions": {"fig": "组间差异检验，q=0.2，未达到显著性。"},
                }
            ]
        }

    edited, status, _ = polish(
        "钙与菌群", sections, [], [], model, contexts=contexts, figures=figures
    )
    assert status == "assisted" and edited[0]["figure_captions"]["fig"]
    response = {
        "sections": [
            {
                "id": "result_0",
                "text": "差异显著，q=0.0001。",
                "figure_captions": {"fig": "q=0.0001。"},
            }
        ]
    }
    _, status, warning = polish(
        "钙与菌群", sections, [], [], lambda *a, **k: response, contexts=contexts, figures=figures
    )
    assert status == "template" and "未提供" in warning


@pytest.mark.parametrize("bad", [{}, {"other": "无关图注"}])
def test_missing_or_unbound_caption_cannot_pass_polishing(bad):
    sections = [{"id": "result_0", "text": "结果", "artifact_ids": ["fig"], "evidence_ids": []}]
    _, status, warning = polish(
        "问题",
        sections,
        [],
        [],
        lambda *a, **k: {"sections": [{"id": "result_0", "text": "结果", "figure_captions": bad}]},
        figures=[{"artifact_id": "fig", "section_id": "result_0"}],
    )
    assert status == "template" and "图" in warning


def test_docx_and_pdf_export_use_the_same_caption_without_internal_evidence_ids(
    tmp_path, monkeypatch
):
    from docx import Document
    from PIL import Image

    from yanji import reports

    image = tmp_path / "figure.png"
    Image.new("RGB", (320, 200), color="white").save(image)
    monkeypatch.setattr(reports, "artifact_path", lambda *a: image)
    monkeypatch.setattr(reports, "result_table", lambda *a: None)
    caption = "高钙组与低钙组的描述性差异；BH q=0.2，未达到显著性。"
    report = {
        "title": "菌群研究",
        "project_id": "p",
        "run_id": "r",
        "figures": [{"artifact_id": "fig", "number": 1}],
        "sections": [
            {
                "id": "result_0",
                "title": "研究结果",
                "text": "观察到描述性差异。",
                "artifact_ids": ["fig"],
                "evidence_ids": ["internal:evidence"],
                "figure_captions": {"fig": caption},
            }
        ],
        "evidence": [{"id": "internal:evidence", "statement": "原始结果"}],
    }
    docx = tmp_path / "report.docx"
    pdf = tmp_path / "report.pdf"
    reports.export_docx(report, docx)
    reports.export_pdf(report, pdf)
    paragraphs = "\n".join(p.text for p in Document(docx).paragraphs)
    assert "图 1：" + caption in paragraphs
    assert "internal:evidence" not in paragraphs
    assert "文献证据摘录" not in paragraphs
    assert pdf.read_bytes().startswith(b"%PDF")


def test_existing_report_polish_regenerates_discussion_and_references(client, project, monkeypatch):
    from yanji import db

    result = {
        "skill": "custom_analysis",
        "status": "success",
        "summary": "描述性差异，q=0.2。",
        "method": "组间检验",
        "artifacts": [],
        "metrics": {},
        "evidence": [],
        "warnings": [],
    }
    run = db.create(
        "run",
        project["id"],
        status="completed",
        plan={"objective": "钙与菌群", "steps": []},
        results=[result],
        snapshot={"datasets": {}, "study": {}},
    )
    old = db.create(
        "report",
        project["id"],
        run_id=run["id"],
        revision=1,
        title="研究报告",
        evidence=[evidence(2)],
        sections=[
            {
                "id": "purpose",
                "title": "研究主题",
                "text": "钙与菌群",
                "artifact_ids": [],
                "evidence_ids": [],
            },
            {
                "id": "result_0",
                "title": "研究结果",
                "text": result["summary"],
                "artifact_ids": [],
                "evidence_ids": [],
            },
            {
                "id": "discussion",
                "title": "结果解读",
                "text": "旧模板",
                "artifact_ids": [],
                "evidence_ids": [],
            },
        ],
    )

    def model(messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        if "规划员" in messages[0]["content"]:
            return {"findings": []}
        if "解释证据补检" in messages[0]["content"]:
            return {"queries": []}
        if "科学讨论证据整合" in messages[0]["content"]:
            return {"topics": [], "gaps": ["目前只提供响应膳食钙的线索，缺少具体机制实验。"]}
        if "科学讨论质量审稿人" in messages[0]["content"]:
            return {"approved": True, "issues": []}
        if "相关性审核员" in messages[0]["content"]:
            source = payload["papers"][0]
            return {
                "assessments": [
                    {
                        "id": source["id"],
                        "score": 0.9,
                        "scope": "direct",
                        "quote": source["snippet"],
                    }
                ]
            }
        if "撰写「结果解读」" in messages[0]["content"]:
            source = payload["literature"][0]
            sentence = f"既往研究提示该菌对膳食钙有响应[{source['citation_number']}]。"
            return {
                "text": "本次仅观察到描述性差异，q=0.2。" + sentence,
                "evidence_ids": [source["id"]],
                "claims": [
                    {"text": sentence, "evidence_ids": [source["id"]], "quote": source["snippet"]}
                ],
                "arguments": [],
            }
        lit = (payload.get("literature") or [None])[0]
        sentence = (
            f"既往研究提示该菌对膳食钙有响应[{lit['citation_number']}]。" if lit else ""
        )
        return {
            "title": "钙与菌群的描述性比较",
            "summary": "描述性差异，q=0.2。",
            "sections": [
                {
                    "id": "purpose",
                    "title": "研究主题",
                    "text": "探讨钙与菌群的关系。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "methods",
                    "title": "材料与方法",
                    "text": "进行组间描述性比较。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "results",
                    "title": "结果",
                    "text": "本次仅观察到描述性差异，q=0.2。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "discussion",
                    "title": "结果解读",
                    "text": "本次仅观察到描述性差异，q=0.2。"
                    + sentence
                    + "这为膳食钙相关的菌群变化提供了研究线索，但仍缺少解释本次差异的直接机制证据。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [lit["evidence_id"]] if lit else [],
                    "claims": (
                        [
                            {
                                "text": sentence,
                                "evidence_ids": [lit["evidence_id"]],
                                "quote": lit.get("snippet") or "",
                            }
                        ]
                        if lit and sentence
                        else []
                    ),
                },
            ],
        }

    monkeypatch.setattr("yanji.reports.model_json", model)
    monkeypatch.setattr("yanji.pubmed.search", lambda *a, **k: [paper()])
    response = client.post(
        f"/api/v1/projects/{project['id']}/reports/{old['id']}/polish",
        json={"expected_revision": 1},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["ai_status"] == "assisted", updated.get("ai_warning")
    discussion = next(s for s in updated["sections"] if s["id"] == "discussion")
    assert "[1]" in discussion["text"] and discussion["claims"]
    assert any(s["id"] == "references" for s in updated["sections"])
    assert updated["revision"] == 2
    assert db.get(run["id"])["results"] == [result]
