"""Scientific discussions connect observed results to specific external evidence."""

import json
from copy import deepcopy

import pytest

from yanji.agents.writer import write_discussion
from yanji.discussion import build_discussion_brief
from yanji.interpretation import expand_explanatory_evidence, gather_literature


@pytest.fixture
def scientific_case():
    findings = [
        {
            "label": "Example species",
            "kind": "taxon",
            "result_index": 0,
            "statement": "Example species与症状评分显著负相关。",
            "direction": "负相关",
            "statistics": {"n": 100, "rho": -0.4, "q": 0.01},
            "significance": "BH q<0.05",
        }
    ]
    quotes = [
        "Example species produces metabolite X in a culture experiment.",
        "Metabolite X altered barrier function and behavioral scores in an animal model of condition Z.",
    ]
    evidence = [
        {
            "id": f"literature:{i}",
            "statement": f"Synthetic experimental source {i}",
            "citation_number": i + 1,
            "values": {"snippet": quote, "level": "摘要"},
            "parameters": {"source": "literature"},
        }
        for i, quote in enumerate(quotes)
    ]
    brief = {
        "topics": [
            {
                "finding_indices": [0],
                "question": "该菌与评分的负相关有什么功能线索",
                "evidence_points": [
                    {
                        "evidence_id": e["id"],
                        "quote": e["values"]["snippet"],
                        "statement": "实验中观察到了相关功能。",
                        "role": "experiment",
                        "scope": "培养或动物模型",
                    }
                    for e in evidence
                ],
                "reasoning": "功能与表型的模型证据有助于提出候选解释，人群介导路径仍未证实。",
                "missing_links": ["本次没有测量代谢物X"],
            }
        ],
        "gaps": [],
    }
    observation = "本次Example species与评分负相关，n=100，rho=-0.4，q=0.01。"
    sentences = [
        "培养实验显示该菌可产生代谢物X[1]。",
        "另有动物模型实验发现X可影响屏障功能与行为评分[2]。",
    ]
    interpretation = "这提示与较低评分相伴的该菌可能标记X相关的功能状态，但本次未测量X，尚不能确认人群中的介导路径。"
    draft = {
        "text": observation + "\n\n" + "".join(sentences) + interpretation,
        "evidence_ids": [e["id"] for e in evidence],
        "claims": [
            {"text": s, "evidence_ids": [e["id"]], "quote": e["values"]["snippet"]}
            for s, e in zip(sentences, evidence)
        ],
        "arguments": [
            {
                "finding_indices": [0],
                "observation": observation,
                "interpretation": interpretation,
                "evidence_ids": [e["id"] for e in evidence],
            }
        ],
    }
    return findings, evidence, brief, draft


def test_one_finding_can_be_explained_without_forced_grouping(scientific_case):
    findings, evidence, brief, draft = scientific_case
    stages = []

    def model(messages, **kwargs):
        system, payload = messages[0]["content"], json.loads(messages[1]["content"])
        if "科学讨论证据整合" in system:
            stages.append("brief")
            assert payload["findings"] == findings
            return brief
        if "科学讨论质量审稿人" in system:
            stages.append("review")
            assert payload["draft"]["claims"] and payload["literature"][1]["snippet"]
            return {"approved": True, "issues": []}
        stages.append("write")
        assert payload["discussion_brief"]["topics"][0]["finding_indices"] == [0]
        return draft

    section, warning = write_discussion(
        "研究condition Z的相关因素", {}, findings, [], evidence, model
    )
    assert not warning and stages == ["brief", "write", "review"]
    assert "人群中的介导路径" in section["text"]
    assert len(section["claims"]) == 2
    assert "arguments" not in section  # Internal annotations never leak into report prose.


def test_shallow_but_citation_valid_discussion_is_rewritten_with_specific_feedback(scientific_case):
    findings, evidence, brief, draft = scientific_case
    shallow = deepcopy(draft)
    old = shallow["arguments"][0]["interpretation"]
    shallow["text"] = shallow["text"].replace(old, "这些结果值得关注。")
    shallow["arguments"][0]["interpretation"] = "这些结果值得关注。"
    writes, reviews = [], []

    def model(messages, **kwargs):
        system, payload = messages[0]["content"], json.loads(messages[1]["content"])
        if "科学讨论证据整合" in system:
            return brief
        if "科学讨论质量审稿人" in system:
            reviews.append(payload)
            if len(reviews) == 1:
                return {
                    "approved": False,
                    "issues": ["只罗列功能，未说明文献如何帮助理解本次负相关。"],
                }
            return {"approved": True, "issues": []}
        writes.append(messages)
        if len(writes) == 2:
            assert "未说明文献如何帮助理解本次负相关" in messages[-1]["content"]
        return shallow if len(writes) == 1 else draft

    section, warning = write_discussion("condition Z", {}, findings, [], evidence, model)
    assert not warning and len(writes) == len(reviews) == 2
    assert section["text"] == draft["text"]


def test_unsupported_shared_function_does_not_pass_as_finished_discussion(scientific_case):
    findings, evidence, brief, draft = scientific_case
    findings = [
        *findings,
        {**findings[0], "label": "Other species", "statement": "另一菌种也负相关"},
    ]
    bad = deepcopy(draft)
    inference = "两种菌均具有产生X的共同功能，因此共同解释了评分变化。"
    bad["text"] = bad["text"].replace(bad["arguments"][0]["interpretation"], inference)
    bad["arguments"][0].update(finding_indices=[0, 1], interpretation=inference)

    def model(messages, **kwargs):
        system = messages[0]["content"]
        if "科学讨论证据整合" in system:
            return brief
        if "科学讨论质量审稿人" in system:
            return {
                "approved": False,
                "issues": ["没有Other species产生X的依据，不能归纳共同功能。"],
            }
        return bad

    section, warning = write_discussion("condition Z", {}, findings, [], evidence, model)
    assert "没有Other species" in warning
    assert not section["claims"]
    assert "两种菌均具有产生X的共同功能" not in section["text"]


def test_source_sentence_cannot_hide_an_invented_study_sample_size(scientific_case):
    findings, evidence, brief, draft = scientific_case
    draft = deepcopy(draft)
    observation = draft["arguments"][0]["observation"].replace("n=100", "n=9999")
    draft["text"] = draft["text"].replace(draft["arguments"][0]["observation"], observation)
    draft["arguments"][0]["observation"] = observation
    # Put the whole paragraph inside a citation claim: numeric checks still apply
    # to its annotated study observation rather than exempting the cited paragraph.
    draft["claims"][0]["text"] = draft["text"]

    def model(messages, **kwargs):
        return brief if "科学讨论证据整合" in messages[0]["content"] else draft

    _, warning = write_discussion("condition Z", {}, findings, [], evidence, model)
    assert "本次观察包含未提供的数值" in warning


def test_missing_mechanistic_evidence_can_be_stated_without_forcing_a_story(scientific_case):
    findings, evidence, _, _ = scientific_case
    text = "本次该菌与评分显著负相关。但给定资料缺少该功能在人群中影响评分的直接证据，尚无法确定其介导路径。"

    def model(messages, **kwargs):
        system = messages[0]["content"]
        if "科学讨论证据整合" in system:
            return {"topics": [], "gaps": ["缺少功能与本次人群结局的直接连接"]}
        if "科学讨论质量审稿人" in system:
            return {"approved": True, "issues": []}
        return {"text": text, "claims": [], "evidence_ids": [], "arguments": []}

    section, warning = write_discussion("condition Z", {}, findings, [], evidence, model)
    assert not warning and section["text"] == text and not section["claims"]


def test_evidence_brief_discards_fabricated_quotes(scientific_case):
    findings, evidence, brief, _ = scientific_case
    brief["topics"][0]["evidence_points"][0]["quote"] = (
        "An invented intervention restored symptoms."
    )
    result, warning = build_discussion_brief(
        "condition Z", findings, evidence, lambda *a, **k: brief
    )
    assert not result["topics"] and "未匹配文献原文" in warning


def test_function_search_runs_even_after_an_association_hit(project, monkeypatch):
    calls = []

    def search(query, **kwargs):
        calls.append(query)
        functional = "function" in query
        return [
            {
                "id": "function" if functional else "association",
                "title": "Example species study",
                "snippet": "Example species produces metabolite X in culture."
                if functional
                else "Example species and calcium were associated.",
                "level": "摘要",
            }
        ]

    monkeypatch.setattr("yanji.pubmed.search", search)
    items, _, _ = gather_literature(
        project["id"],
        "钙与菌群",
        [{"kind": "taxon", "label": "Example species", "query": '"Example species" AND calcium'}],
    )
    assert {item["id"] for item in items} == {"association", "function"}
    assert len(calls) == 2 and "function" in calls[1]


def test_bridge_search_uses_a_quoted_function_without_requiring_the_original_species(monkeypatch):
    quote = "Example species produces metabolite X in a culture experiment."
    initial = [
        {
            "id": "function",
            "title": "Culture experiment",
            "snippet": quote,
            "matched_findings": [{"finding_index": 0}],
        }
    ]
    finding = {"label": "Example species", "kind": "taxon", "statement": "与condition Z评分负相关"}
    query = '"metabolite X" AND "condition Z"'
    calls = []

    def search(text, **kwargs):
        calls.append(text)
        return [
            {
                "id": "bridge",
                "title": "Metabolite X in condition Z",
                "snippet": "Metabolite X altered barrier function in condition Z experiments.",
                "level": "摘要",
            }
        ]

    monkeypatch.setattr("yanji.pubmed.search", search)
    response = {
        "queries": [
            {
                "finding_indices": [0],
                "anchor_paper_id": "function",
                "concept": "metabolite X",
                "quote": quote,
                "query": query,
            }
        ]
    }
    items, queries, warning = expand_explanatory_evidence(
        initial, [finding], "condition Z symptom score", lambda *a, **k: response
    )
    assert not warning and calls == queries == [query]
    assert "Example species" not in items[-1]["snippet"]
    assert items[-1]["search_role"] == "context_bridge"
    assert items[-1]["anchor_quote"] == quote


@pytest.mark.parametrize("bad", ["concept", "quote", "context", "finding"])
def test_bridge_search_cannot_invent_a_function_or_change_the_study_context(monkeypatch, bad):
    quote = "Example species produces metabolite X in a culture experiment."
    initial = [{"id": "a", "snippet": quote, "matched_findings": [{"finding_index": 0}]}]
    target = {
        "finding_indices": [0],
        "anchor_paper_id": "a",
        "concept": "metabolite X",
        "quote": quote,
        "query": '"metabolite X" AND "condition Z"',
    }
    if bad == "concept":
        target.update(concept="invented pathway", query='"invented pathway" AND "condition Z"')
    elif bad == "quote":
        target["quote"] = "This invented quote mentions metabolite X."
    elif bad == "context":
        target["query"] = '"metabolite X" AND diabetes'
    else:
        target["finding_indices"] = [1]

    def unexpected_search(*args, **kwargs):
        pytest.fail("Invalid bridge target reached PubMed")

    monkeypatch.setattr("yanji.pubmed.search", unexpected_search)
    items, queries, warning = expand_explanatory_evidence(
        initial,
        [{"label": "Example species"}],
        "condition Z",
        lambda *a, **k: {"queries": [target]},
    )
    assert items == initial and not queries and not warning


def test_section_draft_uses_scientific_discussion_without_overwriting_report(
    scientific_case, project, monkeypatch
):
    from yanji import db
    from yanji.writing_support import WritingRequest, draft

    _, evidence, brief, response = scientific_case
    result = {
        "skill": "custom_analysis",
        "status": "success",
        "artifacts": [],
        "summary": "Example species与评分负相关，n=100，rho=-0.4，q=0.01。",
    }
    run = db.create(
        "run", project["id"], plan={"objective": "condition Z", "steps": []}, results=[result]
    )
    report = db.create(
        "report",
        project["id"],
        run_id=run["id"],
        revision=1,
        evidence=evidence,
        sections=[
            {
                "id": "discussion",
                "title": "结果解读",
                "text": "旧正文",
                "evidence_ids": [],
                "artifact_ids": [],
            }
        ],
    )

    def model(messages, **kwargs):
        system, payload = messages[0]["content"], json.loads(messages[1]["content"])
        if "科学讨论证据整合" in system:
            return brief
        if "科学讨论质量审稿人" in system:
            return {"approved": True, "issues": []}
        assert payload["editor_instruction"] == "重点解释实验线索"
        return response

    monkeypatch.setattr("yanji.agent.model_json", model)
    drafted = draft(
        report,
        WritingRequest(
            instruction="重点解释实验线索",
            section_id="discussion",
            expected_revision=1,
            evidence_ids=[e["id"] for e in evidence],
        ),
    )
    assert drafted["text"] == response["text"] and drafted["claims"]
    assert drafted["report_revision"] == 1 and drafted["review_status"] == "pending"
    assert db.get(report["id"])["sections"][0]["text"] == "旧正文"
    assert len(db.list_records("writing_draft", project["id"])) == 1
