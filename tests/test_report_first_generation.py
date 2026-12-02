"""A first report must run literature-backed interpretation without a second polish action."""

import json
from decimal import Decimal

import pandas as pd
import pytest

from yanji import db, reports
from yanji.agents.writer import _checked_numbers, _numbers
from yanji.interpretation import extract_findings, plan_interpretation, result_contexts


@pytest.fixture
def score_run(project, tmp_path, monkeypatch):
    rows = pd.DataFrame(
        {
            "predictor": ["ATEC-3"] * 18,
            "outcome": [f"症状{i}" for i in range(18)],
            "effect": [0.7050436087260484] + [0.36815186506669567] * 17,
            "n": [200] * 18,
            "p": [2.2413513381554335e-31] * 18,
            "q": [2.2413513381554335e-31] * 18,
            "method": ["Spearman"] * 18,
        }
    )
    table = tmp_path / "association.tsv"
    rows.to_csv(table, sep="\t", index=False)
    monkeypatch.setattr(reports, "artifact_path", lambda *args: table)
    result = {
        "skill": "custom_analysis",
        "step_id": "s1",
        "status": "success",
        "summary": "完成ATEC-3与18个症状的相关分析，未校正多重比较。",
        "method": "Spearman；按用户要求未进行多重比较校正，q列等于p。",
        "metrics": {"n_samples": 200, "n_pairs": 18},
        "warnings": ["未进行多重比较校正，q列等于p。"],
        "artifacts": [{"id": "table", "artifact_type": "table", "title": "ATEC-3与症状相关"}],
        "evidence": [],
    }
    return db.create(
        "run",
        project["id"],
        status="completed",
        results=[result],
        plan={
            "objective": "ATEC3评分和每个症状的关系",
            "steps": [{"id": "s1", "skill": "custom_analysis"}],
        },
        snapshot={"datasets": {}, "study": {}},
    )


def setup_services(monkeypatch, fail_body=False):
    calls = []
    quote = "The Autism Treatment Evaluation Checklist (ATEC) has a sensory subscale. Its eighteen component items contribute to the subscale score."

    def search(query, **kwargs):
        calls.append(("search", query))
        assert "metabolism" not in query
        return [
            {
                "id": "fixture-paper",
                "title": "Autism Treatment Evaluation Checklist (ATEC) structure",
                "snippet": quote,
                "level": "摘要",
                "url": "https://example.org/fixture",
                "year": "2024",
            }
        ]

    monkeypatch.setattr("yanji.pubmed.search", search)

    def model(messages, **kwargs):
        system, payload = messages[0]["content"], json.loads(messages[1]["content"])
        if "规划员" in system:
            calls.append(("plan", None))
            return {
                "findings": [
                    {
                        "finding_index": 0,
                        "entity_terms": ["ATEC", "Autism Treatment Evaluation Checklist"],
                        "question": "这些题项与分量表是否存在构成重叠",
                        "queries": [
                            '"Autism Treatment Evaluation Checklist" AND (psychometric OR subscale)'
                        ],
                    }
                ]
            }
        if "解释证据补检" in system:
            return {"queries": []}
        if "相关性审核员" in system:
            return {
                "assessments": [
                    {
                        "id": paper["id"],
                        "score": 0.9,
                        "scope": "explanatory",
                        "quote": quote,
                        "reason": "量表结构解释",
                    }
                    for paper in payload["papers"]
                ]
            }
        if "科学讨论证据整合" in system:
            source = payload["literature"][0]
            return {
                "topics": [
                    {
                        "finding_indices": [0],
                        "question": "解释题项相关",
                        "evidence_points": [
                            {
                                "evidence_id": source["id"],
                                "quote": quote,
                                "statement": "题项构成分量表",
                                "role": "comparison",
                                "scope": "量表结构",
                            }
                        ],
                        "reasoning": "可能存在部分与整体的构成重叠",
                        "missing_links": [],
                    }
                ],
                "gaps": [],
            }
        if "科学讨论质量审稿人" in system:
            return {"approved": True, "issues": []}
        if "撰写「结果解读」" in system:
            # Legacy path kept for older helpers; dossier writer owns discussion now.
            calls.append(("discussion", None))
            source = payload["literature"][0]
            citation = f"文献描述了该量表的分量表与题项构成关系[{source['citation_number']}]。"
            return {
                "text": "本次18个症状与ATEC-3均呈正相关。" + citation + "可能存在构成重叠。",
                "evidence_ids": [source["id"]],
                "claims": [{"text": citation, "evidence_ids": [source["id"]], "quote": quote}],
                "arguments": [],
            }
        # scientific_dossier_v1 body writer
        calls.append(("body", None))
        lit = payload.get("literature") or []
        source = lit[0] if lit else None
        citation = (
            f"文献描述了该量表的分量表与题项构成关系[{source['citation_number']}]。"
            if source
            else ""
        )
        if fail_body:
            # Hard-fail path: fabricated citation index, not a soft numeric mismatch.
            return {
                "title": "请根据所选文件推荐分析",
                "summary": "无效草稿",
                "sections": [],
            }
        results_text = "纳入200个样本，对18个症状与ATEC-3做相关分析，均呈正相关（未校正）。"
        discussion_text = (
            "本次18个症状与ATEC-3均呈正相关（未校正）。"
            + citation
            + "因此，相关性可能部分反映构成重叠，应先核对题项归属与计分方向，不能据此当作独立生物影响。"
        )
        return {
            "title": "ATEC-3与症状评分的关联分析",
            "summary": "症状与量表得分呈正相关，未做多重比较校正。",
            "sections": [
                {
                    "id": "purpose",
                    "title": "研究主题",
                    "text": "研究症状评分与量表得分之间的关联。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "methods",
                    "title": "材料与方法",
                    "text": "对症状与量表得分做探索性相关分析，未做多重比较校正。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "results",
                    "title": "结果",
                    "text": results_text,
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "discussion",
                    "title": "讨论",
                    "text": discussion_text,
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [source["evidence_id"]] if source else [],
                    "claims": (
                        [
                            {
                                "text": citation,
                                "evidence_ids": [source["evidence_id"]],
                                "quote": quote,
                            }
                        ]
                        if source and citation
                        else []
                    ),
                },
            ],
        }

    monkeypatch.setattr(reports, "model_json", model)
    return calls


def test_first_generation_has_cited_discussion_without_polish(score_run, monkeypatch, client):
    calls = setup_services(monkeypatch)
    response = client.post(
        f"/api/v1/projects/{score_run['project_id']}/runs/{score_run['id']}/report"
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["generation_status"] == "complete", report["ai_warning"]
    assert report["generation_details"]["literature"]["cited"] == 1
    abstract = next(s for s in report["sections"] if s["id"] == "key_findings")
    assert abstract["evidence_ids"] == []
    discussion = next(s for s in report["sections"] if s["id"] == "discussion")
    assert "[1]" in discussion["text"] and "构成重叠" in discussion["text"]
    assert any(s["id"] == "references" for s in report["sections"])
    assert next(i for i, call in enumerate(calls) if call[0] == "search") < next(
        i for i, call in enumerate(calls) if call[0] == "body"
    )
    assert all("BH" not in finding["significance"] for finding in report["findings"])


@pytest.mark.parametrize("endpoint", ["regenerate", "polish"])
def test_regeneration_still_runs_literature_if_body_generation_fails(
    score_run, monkeypatch, client, endpoint
):
    calls = setup_services(monkeypatch, fail_body=True)
    old = db.create(
        "report",
        score_run["project_id"],
        title="旧报告",
        run_id=score_run["id"],
        revision=1,
        sections=[],
        evidence=[],
        snapshot=score_run["snapshot"],
    )
    response = client.post(
        f"/api/v1/projects/{score_run['project_id']}/reports/{old['id']}/{endpoint}",
        json={"expected_revision": 1},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["generation_status"] == "partial"
    assert updated["generation_details"]["body"]["status"] == "failed"
    assert updated["generation_details"]["literature"]["retrieved"] >= 1
    assert any(call[0] == "search" for call in calls)
    assert any(call[0] == "body" for call in calls)
    assert updated["revision"] == 2 and db.get(score_run["id"])["status"] == "completed"


def test_regeneration_cannot_overwrite_a_concurrent_manual_edit(score_run, monkeypatch, client):
    old = db.create(
        "report",
        score_run["project_id"],
        run_id=score_run["id"],
        revision=1,
        title="原标题",
        sections=[],
        evidence=[],
    )

    def concurrent_edit(*args, **kwargs):
        db.update(old["id"], revision=2, title="用户刚修改的标题")
        return {"title": "模型新标题", "sections": []}

    monkeypatch.setattr(reports, "compose_report", concurrent_edit)
    response = client.post(
        f"/api/v1/projects/{score_run['project_id']}/reports/{old['id']}/regenerate",
        json={"expected_revision": 1},
    )
    assert response.status_code == 409
    assert db.get(old["id"])["title"] == "用户刚修改的标题"


def test_small_result_tables_are_not_cut_off_at_twelve_rows(score_run):
    context = result_contexts(score_run["results"], score_run["project_id"])[0]
    assert len(context["tables"][0]["rows"]) == 18
    assert not context["tables"][0]["truncated"]
    assert context["correction"] == "none"
    findings = extract_findings(
        score_run["results"], score_run["project_id"], score_run["plan"]["objective"]
    )
    assert findings[0]["kind"] == "measure" and findings[0]["direction"] == "正相关"
    assert "未校正p" in findings[0]["significance"]
    assert all("ATEC-3 AND (function" not in q for f in findings for q in f["queries"])


def test_standard_name_query_is_not_rejected_for_omitting_internal_column_name():
    findings = [{"label": "SCALE-3", "kind": "measure", "query": "SCALE-3"}]
    result = plan_interpretation(
        findings,
        [],
        "分量表与题项的关系",
        lambda *a, **kw: {
            "findings": [
                {
                    "finding_index": 0,
                    "entity_terms": ["Example Checklist"],
                    "queries": ['"Example Checklist" AND validity'],
                }
            ]
        },
    )
    assert result[0]["query"] == '"Example Checklist" AND validity'


@pytest.mark.parametrize("text", ["p=2.24×10^-31", "p=2.24 × 10⁻³¹", "p=2.24e-31"])
def test_scientific_notation_is_a_single_number(text):
    assert _numbers(text) == {(Decimal("2.24e-31"), False)}


def test_statistical_cutoffs_require_a_valid_bound_not_a_made_up_observation():
    allowed = _numbers("0.36815186506669567 0.7050436087260484 2.2413513381554335e-31")
    contexts = [{"tables": [{"rows": [{"p": 2.2413513381554335e-31}], "truncated": False}]}]
    assert _checked_numbers("rho=0.368-0.705，p<0.001。", allowed, contexts)
    assert _checked_numbers("所有p值均小于0.001。", allowed, contexts)
    assert _checked_numbers("p<10⁻⁶。", allowed, contexts)
    assert not _checked_numbers("p=0.001。", allowed, contexts)
    assert not _checked_numbers("rho=-0.705。", allowed, contexts)
    assert not _checked_numbers("p<1e-40。", allowed, contexts)
    assert _numbers("ATEC-3，IL-6和COVID-19") == set()
