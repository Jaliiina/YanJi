"""Exercise the PubMed / NCBI adapter with mocked E-utilities responses."""

from types import SimpleNamespace

import httpx
import pytest
from test_literature import XML

from yanji import db, literature
from yanji import pubmed as pm
from yanji import writing_support as w
from yanji.data import DataError

PUBMED_XML = """<?xml version="1.0"?>
<!DOCTYPE PubmedArticleSet PUBLIC "-//NLM//DTD PubMedArticle, 1st January 2025//EN" "https://dtd.nlm.nih.gov/ncbi/pubmed/out/pubmed_250101.dtd">
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>123</PMID>
      <Article>
        <Journal>
          <Title>Test Journal</Title>
          <JournalIssue><PubDate><Year>2025</Year></PubDate></JournalIssue>
        </Journal>
        <ArticleTitle>Calcium and <i>autism</i> severity</ArticleTitle>
        <Abstract><AbstractText>Calcium <b>metabolism</b> and autism severity were studied.</AbstractText></Abstract>
        <AuthorList>
          <Author><LastName>Author</LastName><ForeName>A</ForeName></Author>
          <Author><LastName>Author</LastName><ForeName>B</ForeName></Author>
        </AuthorList>
      </Article>
    </MedlineCitation>
    <PubmedData>
      <ArticleIdList>
        <ArticleId IdType="pubmed">123</ArticleId>
        <ArticleId IdType="doi">10.1/test</ArticleId>
        <ArticleId IdType="pmc">PMC123</ArticleId>
      </ArticleIdList>
    </PubmedData>
  </PubmedArticle>
</PubmedArticleSet>
"""


@pytest.fixture
def api(monkeypatch):
    calls = []
    state = {
        "search_status": 200,
        "fetch_status": 200,
        "fulltext_status": 200,
        "fulltext": XML.encode(),
        "search_body": {"esearchresult": {"count": "1", "idlist": ["123"]}},
        "fetch_body": PUBMED_XML.encode(),
    }

    def respond(req):
        calls.append(req)
        assert req.headers.get("Authorization") is None
        path = req.url.path
        if path.endswith("esearch.fcgi"):
            return httpx.Response(state["search_status"], json=state["search_body"])
        if path.endswith("efetch.fcgi") and req.url.params.get("db") == "pubmed":
            return httpx.Response(state["fetch_status"], content=state["fetch_body"])
        assert path.endswith("efetch.fcgi") and req.url.params.get("db") == "pmc"
        return httpx.Response(state["fulltext_status"], content=state["fulltext"])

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
    return state, calls


def test_search_uses_pubmed_metadata_and_caches_evidence(api):
    _, calls = api
    hits = pm.search("calcium AND autism")
    assert len(hits) == 1
    assert calls[0].url.params["term"] == "calcium AND autism"
    assert hits[0]["provider"] == "pubmed"
    assert hits[0]["pmid"] == "123"
    assert hits[0]["pmcid"] == "PMC123"
    assert hits[0]["title"] == "Calcium and autism severity"
    assert "<" not in hits[0]["snippet"]
    saved = literature.paper(hits[0]["id"])
    assert saved["pmid"] == "123" and saved["year"] == "2025"
    assert hits[0]["chunk_id"] == saved["chunks"][0]["id"]


def test_fulltext_download_via_pmc_is_cached(api):
    item = pm.search("calcium")[0]
    read = pm.read(item, "calcium severity")
    assert "PubMed Central 全文" in read["read_status"]
    assert literature.paper(item["id"])["level"] == "全文"
    before = len(api[1])
    pm.read(item, "calcium")
    assert len(api[1]) == before


def test_network_failure_is_visible(api, monkeypatch):
    def offline(*a, **k):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(pm.httpx, "Client", offline)
    with pytest.raises(DataError, match="连接失败"):
        pm.search("calcium")


def test_chinese_terms_rewrite(api):
    _, calls = api
    pm.search("钙与自闭症严重程度")
    query = calls[0].url.params["term"]
    assert "calcium" in query and "autism OR autistic OR ASD" in query
    assert "ATEC" not in query and "CARS" not in query


def test_non_asd_chinese_query_stays_on_topic(api):
    _, calls = api
    pm.search("糖尿病与炎症的关系")
    query = calls[0].url.params["term"]
    assert "diabetes" in query and "inflammation" in query
    assert "autism" not in query.lower() and "ASD" not in query
    assert "microbiota" not in query and "microbiome" not in query


def test_online_task_to_report(api, project, client):
    pid = project["id"]
    queued = client.post(
        f"/api/v1/projects/{pid}/literature",
        json={"query": "calcium autism", "source": "pubmed", "mode": "fixed"},
    )
    assert queued.status_code == 202
    result = literature.process(literature.claim())
    assert result["status"] == "completed" and result["source"] == "pubmed"
    item = result["items"][0]
    assert (
        client.put(
            f"/api/v1/projects/{pid}/papers/{item['id']}",
            json={"selected": True, "note": "在线文献"},
        ).status_code
        == 200
    )
    report = db.create("report", pid, revision=1, evidence=[], sections=[])
    response = client.post(
        f"/api/v1/projects/{pid}/reports/{report['id']}/literature",
        json={"retrieval_id": result["id"], "paper_id": item["id"], "expected_revision": 1},
    )
    assert response.status_code == 200
    evidence = response.json()["evidence"][0]
    assert evidence["values"]["provider"] == "pubmed"


def test_legacy_europe_pmc_source_routes_to_pubmed(api, project, client):
    queued = client.post(
        f"/api/v1/projects/{project['id']}/literature",
        json={"query": "calcium", "source": "europe_pmc", "mode": "fixed"},
    )
    assert queued.status_code == 202
    result = literature.process(literature.claim())
    assert result["source"] == "pubmed"
    assert result["items"][0]["provider"] == "pubmed"


def test_provider_and_probe_endpoints(api, client):
    settings = client.get("/api/v1/settings/literature").json()
    assert {"id": "pubmed", "available": True, "requires_key": False} in settings["providers"]
    probe = client.post("/api/v1/settings/literature/test").json()
    assert probe["ok"] is True
    assert "PubMed" in probe["message"]


def test_title_only_not_attachable(api, project):
    state, _ = api
    state["fetch_body"] = PUBMED_XML.replace(
        "<Abstract><AbstractText>Calcium <b>metabolism</b> and autism severity were studied.</AbstractText></Abstract>",
        "",
    ).encode()
    item = pm.search("calcium")[0]
    assert item["level"] == "仅题名"
    report = db.create("report", project["id"], revision=1, evidence=[], sections=[])
    retrieval = db.create("retrieval", project["id"], items=[item])
    with pytest.raises(DataError, match="只有题名"):
        w.attach(report, retrieval, item["id"], 1)
