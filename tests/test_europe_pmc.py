"""Exercise the real HTTP adapter with Europe PMC-shaped responses, without live network."""

from types import SimpleNamespace

import httpx
import pytest
from test_literature import XML

from yanji import db, literature
from yanji import europe_pmc as ep
from yanji import writing_support as w
from yanji.data import DataError


@pytest.fixture
def api(monkeypatch):
    calls = []
    state = {
        "search_status": 200,
        "fulltext_status": 200,
        "fulltext": XML.encode(),
        "body": {
            "hitCount": 1,
            "resultList": {
                "result": [
                    {
                        "id": "123",
                        "source": "MED",
                        "pmcid": "PMC123",
                        "doi": "10.1/test",
                        "title": "Calcium and <i>autism</i> severity",
                        "authorString": "Author A, Author B",
                        "pubYear": "2025",
                        "journalInfo": {"journal": {"title": "Test Journal"}},
                        "abstractText": "<p>Calcium <b>metabolism</b> and autism severity were studied.</p>",
                        "isOpenAccess": "Y",
                        "license": "cc by",
                    }
                ]
            },
        },
    }

    def respond(req):
        calls.append(req)
        assert req.headers.get("Authorization") is None
        if req.url.path.endswith("/search"):
            return httpx.Response(state["search_status"], json=state["body"])
        assert req.url.path.endswith("/PMC123/fullTextXML")
        return httpx.Response(state["fulltext_status"], content=state["fulltext"])

    original = httpx.Client
    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(
        ep,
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
    monkeypatch.setattr(ep, "_proxy_configured", lambda: False)
    monkeypatch.setattr(ep.time, "sleep", lambda _: None)
    return state, calls


def test_search_uses_core_metadata_and_caches_readable_evidence(api):
    _, calls = api
    hits = ep.search("calcium AND autism")
    assert len(hits) == 1
    assert calls[0].url.params["query"] == "calcium AND autism"
    assert calls[0].url.params["resultType"] == "core"
    assert hits[0]["title"] == "Calcium and autism severity"
    assert "<" not in hits[0]["snippet"]
    assert hits[0]["provider"] == "europe_pmc"
    saved = literature.paper(hits[0]["id"])
    assert saved["pmid"] == "123" and saved["year"] == "2025"
    assert saved["chunks"][0]["text"] == hits[0]["snippet"]
    assert hits[0]["chunk_id"] == saved["chunks"][0]["id"]


def test_fulltext_download_is_parsed_cached_and_reused(api):
    _, calls = api
    item = ep.search("calcium")[0]
    read = ep.read(item, "calcium severity")
    assert "已获取 Europe PMC 全文" in read["read_status"]
    document = literature.paper(item["id"])
    assert document["level"] == "全文"
    assert any("Results" in chunk["location"] for chunk in document["chunks"])
    assert read["chunk_id"] in {x["id"] for x in document["chunks"]}
    assert not any("Unrelated citation" in x["text"] for x in document["chunks"])
    before = len(calls)
    ep.read(item, "calcium")
    assert len(calls) == before
    ep.search("calcium")
    assert literature.paper(item["id"])["level"] == "全文"
    assert literature.status()["total"] == 1


@pytest.mark.parametrize("status", [403, 404])
def test_unavailable_fulltext_preserves_abstract(api, status):
    state, _ = api
    state["fulltext_status"] = status
    item = ep.search("calcium")[0]
    result = ep.read(item)
    assert result["snippet"] == item["snippet"] and result["level"] == "摘要"
    assert "保留摘要" in result["read_status"]
    assert literature.paper(item["id"])["level"] == "摘要"


def test_non_open_access_does_not_attempt_fulltext(api):
    state, calls = api
    state["body"]["resultList"]["result"][0]["isOpenAccess"] = "N"
    result = ep.read(ep.search("calcium")[0])
    assert len(calls) == 1
    assert "无可获取" in result["read_status"]


def test_bad_xml_and_mismatched_article_do_not_overwrite_evidence(api):
    state, _ = api
    item = ep.search("calcium")[0]
    state["fulltext"] = b"<invalid>"
    read = ep.read(item)
    assert read["read_error"] and read["snippet"] == item["snippet"]
    state["fulltext"] = XML.replace("PMC123", "PMC999").encode()
    read = ep.read(item)
    assert "编号" in read["read_error"]
    assert literature.paper(item["id"])["level"] == "摘要"


def test_transient_failure_retries_and_fails_explicitly(api):
    state, calls = api
    state["search_status"] = 503
    with pytest.raises(DataError):
        ep.search("calcium")
    assert len(calls) == 2
    assert literature.status()["total"] == 0


def test_network_failure_is_visible_and_bounded(api, monkeypatch):
    def offline(*a, **k):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(ep.httpx, "Client", offline)
    with pytest.raises(DataError, match="连接失败"):
        ep.search("calcium")


def test_empty_results_and_invalid_json_structure(api):
    state, _ = api
    state["body"]["resultList"]["result"] = []
    assert ep.search("calcium") == []
    state["body"] = {"unexpected": True}
    with pytest.raises(DataError, match="列表格式"):
        ep.search("calcium")


def test_chinese_terms_and_advanced_english_query(api):
    _, calls = api
    ep.search("钙与自闭症严重程度")
    query = calls[0].url.params["query"]
    assert "calcium" in query and "autism OR autistic OR ASD" in query
    assert " AND " in query
    exact = 'TITLE_ABS:"autism" AND FIRST_PDATE:[2020-01-01 TO 2025-12-31]'
    ep.search(exact)
    assert calls[-1].url.params["query"] == exact
    with pytest.raises(DataError, match="英文关键词"):
        ep.prepare_query("完全未知的词语")


def test_search_title_only_records_are_not_supporting_evidence(api, project):
    state, _ = api
    state["body"]["resultList"]["result"][0].pop("abstractText")
    item = ep.search("calcium")[0]
    assert item["level"] == "仅题名"
    report = db.create("report", project["id"], revision=1, evidence=[], sections=[])
    retrieval = db.create("retrieval", project["id"], items=[item])
    with pytest.raises(DataError, match="只有题名"):
        w.attach(report, retrieval, item["id"], 1)


def test_fetch_paper_endpoint_reuses_same_local_paper_id(api, project, client):
    item = ep.search("calcium")[0]
    result = client.post(
        f"/api/v1/projects/{project['id']}/papers/{item['id']}/fetch", json={"query": "calcium"}
    )
    assert result.status_code == 200 and result.json()["id"] == item["id"]
    assert result.json()["level"] == "全文"


def test_size_limit_stops_response_without_caching(api, monkeypatch):
    monkeypatch.setattr(ep, "MAX_BYTES", 20)
    with pytest.raises(DataError, match="大小限制"):
        ep.search("calcium")
    assert literature.status()["total"] == 0


def test_search_does_not_change_chunk_versions_on_timestamp_only_changes(api):
    first = ep.search("calcium")[0]
    second = ep.search("calcium")[0]
    assert first["chunk_id"] == second["chunk_id"]


def test_europe_pmc_adapter_still_searches_independently(api):
    hits = ep.search("calcium AND autism")
    assert hits and hits[0]["provider"] == "europe_pmc"
