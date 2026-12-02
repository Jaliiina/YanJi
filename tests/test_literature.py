"""Integration tests for the local literature -> trace -> citation -> report workflow."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from yanji import agent, db, literature
from yanji import writing_support as w
from yanji.data import DataError

XML = """<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record><metadata>
<article xmlns="https://jats.nlm.nih.gov/ns/archiving/1.4/">
<front><journal-meta><journal-title-group><journal-title>Test Journal</journal-title></journal-title-group></journal-meta>
<article-meta><article-id pub-id-type="pmid">123</article-id><article-id pub-id-type="pmcid">PMC123</article-id>
<article-id pub-id-type="doi">10.1/test</article-id><title-group><article-title>Calcium and autism severity</article-title></title-group>
<pub-date><year>2025</year></pub-date><abstract><p>Calcium metabolism and autism severity were studied.</p></abstract></article-meta></front>
<body><sec><title>Results</title><p>Calcium was associated with severity in the studied cohort.</p>
<p>No causal effect was established.</p></sec></body><back><ref-list><ref><p>Unrelated citation must not become body evidence.</p></ref></ref-list></back>
</article></metadata></record></GetRecord></OAI-PMH>"""


@pytest.fixture
def corpus(tmp_path):
    source = tmp_path / "sources"
    (source / "raw").mkdir(parents=True)
    (source / "raw" / "PMC123.xml").write_text(XML)
    c = sqlite3.connect(source / "queue.sqlite3")
    c.execute("CREATE TABLE papers(pmid TEXT,metadata TEXT)")
    c.execute(
        "INSERT INTO papers VALUES (?,?)",
        (
            "123",
            json.dumps(
                {
                    "pmid": "123",
                    "doi": "10.1/test",
                    "title": "Calcium and autism severity",
                    "abstract": "Calcium metabolism and autism severity were studied.",
                    "year": "2025",
                }
            ),
        ),
    )
    c.execute(
        "INSERT INTO papers VALUES (?,?)",
        (
            "456",
            json.dumps(
                {
                    "pmid": "456",
                    "title": "Probiotics and gut microbiota",
                    "abstract": "Probiotics altered gut microbiota composition.",
                    "year": "2024",
                }
            ),
        ),
    )
    c.commit()
    c.close()
    result = literature.import_directory(source)
    assert not result["errors"]
    return source


def make_report(project):
    return db.create(
        "report",
        project["id"],
        title="报告",
        run_id="test-run",
        revision=1,
        evidence=[],
        sections=[
            {
                "id": "discussion",
                "title": "讨论",
                "text": "",
                "evidence_ids": [],
                "artifact_ids": [],
            }
        ],
    )


def attach_first(project):
    report = make_report(project)
    run = w.retrieve(project["id"], w.LiteratureRequest(query="calcium severity", source="local"))
    item = next(x for x in run["items"] if x["doi"] == "10.1/test")
    report = w.attach(report, run, item["id"], 1)
    return report, run, item


def test_namespace_import_dedup_fulltext_and_source_untouched(corpus):
    before = (corpus / "raw" / "PMC123.xml").read_bytes()
    result = literature.import_directory(corpus)
    assert result["updated"] == 0
    assert literature.status()["total"] == 2
    assert literature.status()["fulltext"] == 1
    hits = literature.search("钙与自闭症严重程度")
    assert hits and hits[0]["title"] == "Calcium and autism severity"
    p = literature.paper(hits[0]["id"])
    assert p["year"] == "2025" and p["doi"] == "10.1/test"
    assert any("Results" in x["location"] for x in p["chunks"])
    assert all("Unrelated citation" not in x["text"] for x in p["chunks"])
    assert before == (corpus / "raw" / "PMC123.xml").read_bytes()


def test_bad_document_is_reported_without_losing_valid_documents(corpus):
    (corpus / "raw" / "bad.xml").write_text("<invalid>")
    result = literature.import_directory(corpus)
    assert result["errors"][0]["file"] == "bad.xml"
    assert result["corpus"]["total"] == 2


def test_project_favorites_notes_and_pagination(corpus, project, client):
    pid = project["id"]
    listing = client.get(f"/api/v1/projects/{pid}/papers").json()
    assert listing["total"] == 2
    paper = listing["items"][0]
    path = f"/api/v1/projects/{pid}/papers/{paper['id']}"
    assert (
        client.put(path, json={"selected": True, "note": "方法依据", "tags": ["方法"]}).status_code
        == 200
    )
    saved = client.get(f"/api/v1/projects/{pid}/papers?selected=true").json()["items"]
    assert len(saved) == 1 and saved[0]["note"] == "方法依据"
    assert client.get(f"/api/v1/projects/{pid}/papers?offset=-3").status_code == 200
    assert client.get(f"/api/v1/projects/{pid}/papers?offset=abc").status_code == 422
    other = client.post("/api/v1/projects", json={"name": "其他项目"}).json()
    assert client.get(f"/api/v1/projects/{other['id']}/papers?selected=true").json()["total"] == 0


def test_queued_api_worker_claim_cancel_and_project_ownership(corpus, project, client):
    pid = project["id"]
    r = client.post(
        f"/api/v1/projects/{pid}/literature",
        json={"query": "calcium", "source": "local", "mode": "fixed"},
    )
    assert r.status_code == 202 and r.json()["status"] == "queued"
    tid = r.json()["id"]
    with ThreadPoolExecutor(2) as pool:
        claims = list(pool.map(lambda _: literature.claim(), range(2)))
    tasks = [t for t in claims if t]
    assert len(tasks) == 1
    assert literature.process(tasks[0])["status"] == "completed"
    assert client.get(f"/api/v1/projects/{pid}/literature/tasks/{tid}").json()["items"]
    other = client.post("/api/v1/projects", json={"name": "其他项目"}).json()
    assert client.get(f"/api/v1/projects/{other['id']}/literature/tasks/{tid}").status_code == 404
    pending = client.post(f"/api/v1/projects/{pid}/literature", json={"query": "autism"}).json()
    assert (
        client.post(f"/api/v1/projects/{pid}/literature/tasks/{pending['id']}/cancel").json()[
            "status"
        ]
        == "cancelled"
    )
    assert literature.claim() is None


def test_import_is_a_background_task(project, client, corpus):
    response = client.post(
        f"/api/v1/projects/{project['id']}/literature/import", json={"path": str(corpus)}
    )
    assert response.status_code == 202
    result = literature.process(literature.claim())
    assert result["status"] == "completed" and result["progress"]["updated"] == 0


def test_agent_recovers_from_invalid_action_and_sees_real_feedback(corpus, project, monkeypatch):
    calls = []
    item = literature.search("calcium")[0]
    decisions = iter(
        [
            {"action": "get", "paper_id": "invented"},
            {"action": "search", "query": "calcium severity"},
            {"action": "get", "paper_id": item["id"]},
            {"action": "finish", "reason": "找到相关证据", "gaps": ["缺少因果研究"]},
        ]
    )

    def model(messages, **kwargs):
        calls.append(json.loads(messages[1]["content"]))
        return next(decisions)

    monkeypatch.setattr(agent, "model_json", model)
    result = w.retrieve(
        project["id"], w.LiteratureRequest(query="钙与自闭症严重程度", source="local", mode="agent")
    )
    assert result["status"] == "completed" and result["gaps"] == ["缺少因果研究"]
    assert result["steps"][0]["status"] == "failed"
    assert "尚未检索" in calls[1]["steps"][0]["observation"]
    assert result["items"][0]["passages"][0]["chunk_id"]
    assert result["duration_ms"] >= sum(x["duration_ms"] for x in result["steps"]) - 10


def test_agent_repetition_bounded_and_cancellation_retains_items(corpus, project, monkeypatch):
    monkeypatch.setattr(
        agent, "model_json", lambda *a, **k: {"action": "search", "query": "calcium"}
    )
    result = w.retrieve(
        project["id"], w.LiteratureRequest(query="calcium", source="local", mode="agent")
    )
    assert result["status"] == "failed" and len(result["steps"]) == 3 and result["items"]
    task = w.queue_retrieval(project["id"], w.LiteratureRequest(query="calcium", source="local"))
    db.update(task["id"], cancel_requested=True)
    result = w.retrieve(
        project["id"], w.LiteratureRequest(query="calcium", source="local"), task=task
    )
    assert result["status"] == "cancelled" and not result["steps"]


def test_analysis_context_is_real_and_cross_project_is_rejected(
    corpus, project, monkeypatch, client
):
    run = db.create(
        "run",
        project["id"],
        plan={"objective": "分析钙"},
        results=[{"summary": "n=12", "metrics": {"n": 12}}],
    )

    def model(messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        assert payload["analysis"]["results"][0]["metrics"]["n"] == 12
        return {"action": "finish", "reason": "未找到直接证据", "gaps": ["需要直接研究"]}

    monkeypatch.setattr(agent, "model_json", model)
    result = w.retrieve(
        project["id"],
        w.LiteratureRequest(query="calcium", source="local", mode="agent", run_id=run["id"]),
    )
    assert result["status"] == "no_results"
    other = client.post("/api/v1/projects", json={"name": "其他"}).json()
    assert (
        client.post(
            f"/api/v1/projects/{other['id']}/literature", json={"query": "x", "run_id": run["id"]}
        ).status_code
        == 422
    )


def test_snapshot_attachment_dedups_and_is_revision_guarded(corpus, project, client):
    report, retrieval, item = attach_first(project)
    eid = report["evidence"][0]["id"]
    assert report["evidence"][0]["citation_number"] == 1
    assert report["evidence"][0]["values"]["location"]
    assert "[1]" in report["sections"][-1]["text"]
    second = w.attach(report, retrieval, item["id"], 2)
    assert len(second["evidence"]) == 1 and second["evidence"][0]["id"] == eid
    with pytest.raises(DataError):
        w.attach(report, retrieval, item["id"], 1)
    # Snapshot continues to be available if the live corpus is updated.
    with literature.connect() as c:
        c.execute("DELETE FROM chunks")
    assert db.get(second["id"])["evidence"][0]["values"]["snippet"]


def test_direct_paragraph_selection_and_cross_project_report(corpus, project, client):
    report = make_report(project)
    doc = literature.paper(literature.search("calcium")[0]["id"])
    path = f"/api/v1/projects/{project['id']}/reports/{report['id']}/papers"
    payload = {"paper_id": doc["id"], "chunk_id": doc["chunks"][1]["id"], "expected_revision": 1}
    response = client.post(path, json=payload)
    assert response.status_code == 200
    assert response.json()["evidence"][0]["values"]["snippet"] == doc["chunks"][1]["text"]
    other = client.post("/api/v1/projects", json={"name": "其他"}).json()
    assert client.post(path.replace(project["id"], other["id"]), json=payload).status_code == 404
    payload["chunk_id"] = "invented"
    assert client.post(path, json=payload).status_code == 422


def test_evidence_bound_writing_quote_checks_and_human_edit(corpus, project, client, monkeypatch):
    report, _, _ = attach_first(project)
    evidence = report["evidence"][0]
    sentence = "既往研究报告了钙指标与严重程度的关联[1]。"
    output = {
        "text": sentence,
        "evidence_ids": [evidence["id"]],
        "claims": [
            {
                "text": sentence,
                "evidence_ids": [evidence["id"]],
                "quote": evidence["values"]["snippet"],
            }
        ],
    }
    monkeypatch.setattr(agent, "model_json", lambda *a, **k: output)
    payload = {
        "section_id": "discussion",
        "instruction": "结合文献起草讨论",
        "expected_revision": report["revision"],
    }
    draft = client.post(
        f"/api/v1/projects/{project['id']}/reports/{report['id']}/draft", json=payload
    )
    assert draft.status_code == 200 and draft.json()["claims"][0]["review_status"] == "pending"
    assert db.get(report["id"])["sections"][0]["text"] == ""
    section = {
        **report["sections"][0],
        **{k: draft.json()[k] for k in ("text", "evidence_ids", "claims")},
    }
    section["claims"][0]["review_status"] = "accepted"
    saved = client.put(
        f"/api/v1/projects/{project['id']}/reports/{report['id']}",
        json={
            "title": report["title"],
            "expected_revision": report["revision"],
            "sections": [section, report["sections"][-1]],
        },
    )
    assert (
        saved.status_code == 200
        and saved.json()["sections"][0]["claims"][0]["review_status"] == "accepted"
    )
    output["claims"][0]["quote"] = "Invented quote that is not in the article."
    with pytest.raises(DataError):
        w.draft(
            saved.json(),
            w.WritingRequest(**{**payload, "expected_revision": saved.json()["revision"]}),
        )


def test_unknown_inline_citation_and_unrelated_claim_rejected(corpus, project, client):
    report, _, _ = attach_first(project)
    section = {**report["sections"][0], "text": "不支持的论述[99]。"}
    path = f"/api/v1/projects/{project['id']}/reports/{report['id']}"
    response = client.put(
        path, json={"title": "报告", "expected_revision": 2, "sections": [section]}
    )
    assert response.status_code == 422


def test_results_draft_does_not_change_computed_numbers(project, monkeypatch):
    report = db.create(
        "report",
        project["id"],
        revision=1,
        sections=[
            {
                "id": "result_0",
                "title": "结果",
                "text": "n=12, p=0.04",
                "evidence_ids": ["calc"],
                "artifact_ids": [],
            }
        ],
        evidence=[
            {"id": "calc", "statement": "计算", "parameters": {}, "values": {"n": 12, "p": 0.04}}
        ],
    )
    monkeypatch.setattr(
        agent, "model_json", lambda *a, **k: {"text": "n=120, p=0.04", "evidence_ids": ["calc"]}
    )
    with pytest.raises(DataError, match="计算数值"):
        w.draft(
            report, w.WritingRequest(section_id="result_0", instruction="润色", expected_revision=1)
        )


def test_exports_include_readable_citations_without_internal_evidence_appendices(
    corpus, project, tmp_path
):
    from docx import Document

    from yanji.reports import export_docx, export_pdf

    report, _, _ = attach_first(project)
    text = "已有相关研究[1]。"
    report["sections"][0].update(text=text, evidence_ids=[report["evidence"][0]["id"]])
    docx = tmp_path / "report.docx"
    pdf = tmp_path / "report.pdf"
    export_docx(report, docx)
    export_pdf(report, pdf)
    document = Document(docx)
    content = "\n".join(p.text for p in document.paragraphs)
    assert text in content and "[1] Calcium and autism severity" in content
    assert "文献证据摘录" not in content and "证据索引" not in content
    assert report["evidence"][0]["id"] not in content
    assert report["evidence"][0]["values"]["snippet"]  # Audit evidence stays in the document model.
    assert pdf.stat().st_size > 1000


def test_title_only_records_cannot_become_supporting_evidence(corpus, project, client):
    with literature.connect() as c:
        literature.store_document(
            c, {"title": "Autism title without abstract", "pmid": "999"}, [], "摘要"
        )
    item = next(x for x in literature.search("autism") if x["pmid"] == "999")
    read = literature.read(item, "autism")
    assert read["level"] == "仅题名"
    report = make_report(project)
    retrieval = db.create("retrieval", project["id"], items=[read])
    with pytest.raises(DataError, match="只有题名"):
        w.attach(report, retrieval, read["id"], 1)
    doc = literature.paper(read["id"])
    response = client.post(
        f"/api/v1/projects/{project['id']}/reports/{report['id']}/papers",
        json={"paper_id": doc["id"], "chunk_id": doc["chunks"][0]["id"], "expected_revision": 1},
    )
    assert response.status_code == 422


def test_draft_receives_research_question_and_actual_result_sections(corpus, project, monkeypatch):
    report, _, _ = attach_first(project)
    report["sections"] += [
        {
            "id": "purpose",
            "title": "研究目的",
            "text": "问题X",
            "evidence_ids": [],
            "artifact_ids": [],
        },
        {
            "id": "result_0",
            "title": "计算结果",
            "text": "n=12",
            "evidence_ids": [],
            "artifact_ids": [],
        },
    ]
    eid = report["evidence"][0]["id"]
    snippet = report["evidence"][0]["values"]["snippet"]

    def model(messages, **_):
        payload = json.loads(messages[1]["content"])
        assert payload["research_question"] == "问题X"
        assert payload["analysis_results"][0]["text"] == "n=12"
        return {
            "text": "相关研究[1]。",
            "evidence_ids": [eid],
            "claims": [{"text": "相关研究[1]。", "evidence_ids": [eid], "quote": snippet}],
        }

    monkeypatch.setattr(agent, "model_json", model)
    w.draft(
        report,
        w.WritingRequest(section_id="discussion", instruction="起草讨论", expected_revision=2),
    )


def test_regular_polish_preserves_reviewed_literature_sections(corpus, project):
    from yanji.agents.writer import polish

    report, _, _ = attach_first(project)
    report["sections"][0].update(text="文献讨论[1]。", evidence_ids=[report["evidence"][0]["id"]])

    def model(messages, **_):
        payload = json.loads(messages[1]["content"])
        assert not payload["editable_sections"]
        return {"sections": [], "summary": ""}

    sections, status, _ = polish("主题", report["sections"], report["evidence"], [], model)
    assert status == "assisted"
    assert sections == report["sections"]


def test_main_worker_starts_independent_literature_consumer(corpus, project):
    import os
    import subprocess
    import sys
    import time
    from pathlib import Path

    task = w.queue_retrieval(project["id"], w.LiteratureRequest(query="calcium", source="local"))
    process = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve().parents[1] / "worker.py")],
        env=os.environ.copy(),
    )
    try:
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            result = db.get(task["id"])
            if result["status"] not in {"queued", "running"}:
                break
            time.sleep(0.1)
        assert result["status"] == "completed" and result["items"]
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def test_multiple_passages_from_same_paper_share_reference_number(corpus, project):
    report, retrieval, item = attach_first(project)
    second = next(x for x in item["passages"] if x["chunk_id"] != item["chunk_id"])
    report = w.attach(report, retrieval, item["id"], report["revision"], second["chunk_id"])
    assert len(report["evidence"]) == 2
    assert {x["citation_number"] for x in report["evidence"]} == {1}
    assert report["sections"][-1]["text"].count(item["title"]) == 1


def test_every_generated_inline_citation_needs_a_corresponding_claim(corpus, project):
    report, _, _ = attach_first(project)
    evidence = report["evidence"][0]
    with pytest.raises(DataError, match="尚未对应"):
        w.validate_draft(
            {
                "text": "已有研究[1]。额外未经关联的论述[1]。",
                "evidence_ids": [evidence["id"]],
                "claims": [
                    {
                        "text": "已有研究[1]。",
                        "evidence_ids": [evidence["id"]],
                        "quote": evidence["values"]["snippet"],
                    }
                ],
            },
            report,
            report["sections"][0],
            report["evidence"],
        )
