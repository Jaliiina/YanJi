"""Findings extraction, auto literature, and interpretive discussion on report create."""

import json
from types import SimpleNamespace

import httpx
import pandas as pd
import pytest

from yanji import db
from yanji import pubmed as pm
from yanji.interpretation import build_search_queries, extract_findings, gather_literature
from yanji.reports import create_report


def test_build_search_queries_prefer_entity_exposure_domain():
    queries = build_search_queries(
        {
            "label": "Bacteroides fragilis",
            "kind": "taxon",
            "direction": "在「高钙组」相对更高",
            "context": "",
        },
        objective="探究膳食钙对肠道菌群的影响",
        plan={"summary": "比较高低钙组"},
    )
    assert queries
    assert "Bacteroides fragilis" in queries[0] or "Bacteroides" in queries[0]
    assert "calcium" in queries[0].lower()
    assert any("microbiota" in q.lower() or "microbiome" in q.lower() for q in queries)


@pytest.fixture
def pubmed_api(monkeypatch):
    calls = []
    body = {
        "esearchresult": {"count": "1", "idlist": ["999"]},
    }
    xml = """<?xml version="1.0"?>
<PubmedArticleSet><PubmedArticle>
<MedlineCitation><PMID>999</PMID><Article>
<Journal><Title>Gut Microbes</Title><JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue></Journal>
<ArticleTitle>Bacteroides and calcium metabolism</ArticleTitle>
<Abstract><AbstractText>Bacteroides species produce short-chain fatty acids and may respond to dietary calcium.</AbstractText></Abstract>
<AuthorList><Author><LastName>Lee</LastName><ForeName>A</ForeName></Author></AuthorList>
</Article></MedlineCitation>
<PubmedData><ArticleIdList>
<ArticleId IdType="pubmed">999</ArticleId>
<ArticleId IdType="doi">10.1/demo</ArticleId>
</ArticleIdList></PubmedData>
</PubmedArticle></PubmedArticleSet>"""

    def respond(req):
        calls.append(req)
        if req.url.path.endswith("esearch.fcgi"):
            return httpx.Response(200, json=body)
        return httpx.Response(200, content=xml.encode())

    original = httpx.Client
    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(
        pm,
        "httpx",
        SimpleNamespace(
            Client=lambda **kw: original(transport=transport, **kw),
            Timeout=httpx.Timeout,
            RequestError=httpx.RequestError,
            ConnectError=httpx.ConnectError,
            ProxyError=httpx.ProxyError,
            TimeoutException=httpx.TimeoutException,
        ),
    )
    monkeypatch.setattr(pm, "_proxy_configured", lambda: False)
    monkeypatch.setattr(pm, "_throttle", lambda *_: None)
    monkeypatch.setattr(pm.time, "sleep", lambda _: None)
    return calls


def test_extract_findings_from_differential_table(project, tmp_path, monkeypatch):
    pid = project["id"]
    table = pd.DataFrame(
        {
            "feature": ["k__Bacteria|s__Bacteroides_fragilis", "k__Bacteria|s__Other"],
            "q": [0.01, 0.2],
            "p": [0.001, 0.1],
            "higher_group": ["高钙组", "低钙组"],
            "median_difference": [0.2, -0.1],
        }
    ).set_index("feature")
    path = tmp_path / "differential.tsv"
    table.to_csv(path, sep="\t")
    artifact = db.create(
        "artifact",
        pid,
        artifact_type="table",
        title="differential",
        output_key="differential",
        storage=str(path.relative_to(tmp_path)),
    )
    # Point runtime artifact path resolution via monkeypatch of artifact_path.
    monkeypatch.setattr(
        "yanji.reports.artifact_path",
        lambda artifact_id, project_id: path,
    )
    results = [
        {
            "skill": "differential",
            "status": "success",
            "summary": "高钙组与低钙组比较，1 个特征 q<0.05。",
            "method": "Mann-Whitney + BH",
            "artifacts": [artifact],
            "evidence": [],
            "metrics": {"significant": 1},
        }
    ]
    findings = extract_findings(results, pid, objective="钙与菌群", plan={})
    assert findings
    assert "Bacteroides fragilis" in findings[0]["label"]
    assert "高钙组" in findings[0]["direction"]
    assert "Bacteroides" in findings[0]["query"] or "fragilis" in findings[0]["query"]
    assert "calcium" in findings[0]["query"].lower()
    assert findings[0]["queries"] and len(findings[0]["queries"]) >= 2


def test_gather_literature_attaches_pubmed_hits(project, pubmed_api):
    findings = [
        {
            "entity": "Bacteroides",
            "label": "Bacteroides",
            "kind": "taxon",
            "query": "Bacteroides calcium",
            "statement": "Bacteroides 在高钙组更高",
        }
    ]
    items, retrieval, warnings = gather_literature(project["id"], "钙与菌群", findings)
    assert items and retrieval["status"] == "completed"
    assert items[0]["provider"] == "pubmed"
    assert not any("失败" in w for w in warnings)


def test_create_report_writes_discussion_with_literature(
    project, pubmed_api, tmp_path, monkeypatch
):
    pid = project["id"]
    table = pd.DataFrame(
        {
            "feature": ["k__Bacteria|s__Bacteroides_fragilis"],
            "q": [0.01],
            "p": [0.001],
            "higher_group": ["高钙组"],
            "median_difference": [0.2],
        }
    ).set_index("feature")
    path = tmp_path / "differential.tsv"
    table.to_csv(path, sep="\t")
    artifact = db.create(
        "artifact",
        pid,
        artifact_type="table",
        title="differential",
        output_key="differential",
        storage=str(path.relative_to(tmp_path)),
    )
    monkeypatch.setattr("yanji.reports.artifact_path", lambda *a: path)
    run = db.create(
        "run",
        pid,
        status="completed",
        plan={
            "objective": "钙与菌群差异",
            "summary": "比较高低钙组菌种",
            "steps": [
                {"id": "s1", "skill": "differential", "reason": "比较高低钙组"},
            ],
        },
        results=[
            {
                "skill": "differential",
                "status": "success",
                "summary": "高钙组 Bacteroides 相对更高，显著特征 1 个。",
                "method": "Mann-Whitney + BH",
                "artifacts": [artifact],
                "evidence": [{"id": "ev1", "statement": "差异结果"}],
                "metrics": {"significant": 1},
                "warnings": [],
            }
        ],
        snapshot={"datasets": {}, "study": {}},
        current_step=0,
    )

    def model(messages, **kwargs):
        content = messages[0]["content"] if messages else ""
        user = json.loads(messages[-1]["content"])
        if "规划员" in content:
            return {
                "findings": [
                    {
                        "finding_index": 0,
                        "question": "为什么高钙组菌种较多",
                        "queries": ["Bacteroides AND calcium"],
                    }
                ]
            }
        if "解释证据补检" in content:
            return {"queries": []}
        if "科学讨论证据整合" in content:
            source = user["literature"][0]
            return {
                "topics": [
                    {
                        "finding_indices": [0],
                        "question": "如何理解高钙组丰度较高",
                        "evidence_points": [
                            {
                                "evidence_id": source["id"],
                                "quote": source["snippet"],
                                "statement": "文献提示这些菌可响应膳食钙。",
                                "role": "function",
                                "scope": "属水平证据",
                            }
                        ],
                        "reasoning": "可能提示膳食钙相关生态变化。",
                        "missing_links": ["直接介导机制未验证"],
                    }
                ],
                "gaps": [],
            }
        if "科学讨论质量审稿人" in content:
            return {"approved": True, "issues": []}
        if "相关性审核员" in content:
            paper = user["papers"][0]
            return {
                "assessments": [
                    {
                        "id": paper["id"],
                        "score": 0.9,
                        "scope": "direct",
                        "quote": paper["snippet"][:40],
                        "reason": "实体与暴露匹配",
                    }
                ]
            }
        if "撰写「结果解读」" in content:
            lit = user["literature"][0]
            sentence = f"文献描述这些菌可产生短链脂肪酸并可能响应膳食钙[{lit['citation_number']}]。"
            return {
                "text": "本次结果显示高钙组 Bacteroides 相对更高。" + sentence,
                "evidence_ids": [lit["id"]],
                "claims": [
                    {"text": sentence, "evidence_ids": [lit["id"]], "quote": lit["snippet"]}
                ],
                "arguments": [],
            }
        # scientific_dossier_v1
        lit = (user.get("literature") or [None])[0]
        sentence = (
            f"文献描述这些菌可产生短链脂肪酸并可能响应膳食钙[{lit['citation_number']}]。"
            if lit
            else ""
        )
        return {
            "title": "高低钙组菌种相对丰度差异",
            "summary": "高钙组 Bacteroides 相对更高。",
            "sections": [
                {
                    "id": "purpose",
                    "title": "研究主题",
                    "text": "比较高低钙组的菌种相对丰度差异。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "methods",
                    "title": "材料与方法",
                    "text": "对高低钙组进行探索性相对丰度差异检验。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "results",
                    "title": "结果",
                    "text": "高钙组 Bacteroides 相对更高，显著特征 1 个。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "discussion",
                    "title": "结果解读",
                    "text": "本次结果显示高钙组 Bacteroides 相对更高。"
                    + sentence
                    + "这一线索提示，膳食钙相关的生态变化可能有助于理解本次丰度差异，但其介导机制仍不清楚。",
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

    report = create_report(
        pid,
        run["id"],
        run["plan"]["objective"],
        run["results"],
        run["snapshot"],
        plan=run["plan"],
    )
    discussion = next(s for s in report["sections"] if s["id"] == "discussion")
    assert discussion["claims"]
    assert discussion["title"] == "结果解读"
    assert "[" in discussion["text"]
    assert any(e.get("parameters", {}).get("source") == "literature" for e in report["evidence"])
    assert report.get("literature_status") == "attached"
    refs = next(s for s in report["sections"] if s["id"] == "references")
    assert refs["title"] == "参考文献"
    assert refs["text"].startswith("[1]")
    assert report["ai_status"] == "assisted"
    assert next(s for s in report["sections"] if s["id"] == "purpose")["title"] == "研究主题"
    assert next(s for s in report["sections"] if s["id"] == "methods")["title"] == "材料与方法"
    ids = [s["id"] for s in report["sections"]]
    assert ids.index("discussion") < ids.index("references")


def test_create_report_degrades_without_literature(project, monkeypatch):
    pid = project["id"]
    run = db.create(
        "run",
        pid,
        status="completed",
        plan={"objective": "描述年龄分布", "summary": "", "steps": []},
        results=[
            {
                "skill": "field_distribution",
                "status": "success",
                "summary": "年龄中位数 30。",
                "method": "描述统计",
                "artifacts": [],
                "evidence": [],
                "metrics": {"n": 30},
                "warnings": [],
            }
        ],
        snapshot={"datasets": {}, "study": {}},
        current_step=0,
    )

    def offline(*a, **k):
        raise pm.ConnectError("offline")

    monkeypatch.setattr(pm.httpx, "Client", offline)
    monkeypatch.setattr(pm, "_proxy_configured", lambda: False)

    def model(messages, **kwargs):
        json.loads(messages[-1]["content"])
        if "撰写「结果解读」" in (messages[0]["content"] if messages else ""):
            return {
                "text": "年龄分布已描述；外部文献不足，机制解释证据缺口仍在。",
                "evidence_ids": [],
                "claims": [],
            }
        return {
            "title": "年龄分布描述",
            "summary": "年龄中位数 30。",
            "sections": [
                {
                    "id": "purpose",
                    "title": "研究主题",
                    "text": "描述年龄分布。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "methods",
                    "title": "材料与方法",
                    "text": "对年龄字段做描述统计。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "results",
                    "title": "结果",
                    "text": "年龄中位数 30。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "discussion",
                    "title": "讨论",
                    "text": "年龄分布已描述；外部文献不足，机制解释证据缺口仍在。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
            ],
        }

    monkeypatch.setattr("yanji.reports.model_json", model)

    report = create_report(
        pid,
        run["id"],
        run["plan"]["objective"],
        run["results"],
        run["snapshot"],
        plan=run["plan"],
    )
    discussion = next(s for s in report["sections"] if s["id"] == "discussion")
    assert discussion["text"]
    assert report.get("literature_status") == "empty"
    assert not any(
        e.get("parameters", {}).get("source") == "literature" for e in report["evidence"]
    )
