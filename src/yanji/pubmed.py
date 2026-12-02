"""PubMed / NCBI E-utilities adapter; evidence is stored in the local snapshot model."""

from __future__ import annotations

import os
import re
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

import httpx
from httpx import ConnectError, ProxyError, RequestError, TimeoutException

from . import db, literature
from .data import DataError

BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
MAX_BYTES = 12 * 1024 * 1024
TIMEOUT = httpx.Timeout(45.0, connect=15.0, read=45.0, write=20.0, pool=15.0)
_LAST_CALL = 0.0


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain(value):
    parser = _Text()
    parser.feed(str(value or ""))
    return literature.clean(" ".join(parser.parts))


def _credentials():
    values = {}
    try:
        from dotenv import dotenv_values

        from .config import ROOT

        values = dotenv_values(ROOT / ".env")
    except Exception:
        values = {}
    email = os.environ.get("YANJI_NCBI_EMAIL", values.get("ncbi_email", "") or "").strip()
    key = os.environ.get("YANJI_NCBI_API_KEY", values.get("ncbi_api_key", "") or "").strip()
    return email, key


def _proxy_configured():
    return any(
        os.environ.get(name)
        for name in (
            "HTTPS_PROXY",
            "HTTP_PROXY",
            "ALL_PROXY",
            "https_proxy",
            "http_proxy",
            "all_proxy",
        )
    )


def _explain_network(exc: BaseException) -> str:
    if isinstance(exc, TimeoutException):
        return "PubMed 连接失败：响应超时，请稍后重试。"
    if isinstance(exc, ProxyError):
        return "PubMed 连接失败：系统代理不可用，请检查代理设置后重试。"
    if isinstance(exc, ConnectError):
        return "PubMed 连接失败：DNS 或网络不可达，请检查网络后重试。"
    return "PubMed 连接失败，请检查网络后重试。"


def _throttle(has_key: bool):
    """Respect NCBI unauthenticated (~3 rps) and keyed (~10 rps) guidance."""
    global _LAST_CALL
    gap = 0.12 if has_key else 0.35
    wait = gap - (time.monotonic() - _LAST_CALL)
    if wait > 0:
        time.sleep(wait)
    _LAST_CALL = time.monotonic()


def request(path, params=None, *, accept="application/json", optional=False):
    """Call NCBI E-utilities without forwarding unrelated platform credentials."""
    email, api_key = _credentials()
    query = dict(params or {})
    query.setdefault("tool", "YanJi")
    if email:
        query["email"] = email
    if api_key:
        query["api_key"] = api_key
    modes = [False, True] if _proxy_configured() else [False]
    last_error: BaseException | None = None
    for trust_env in modes:
        for attempt in range(2):
            try:
                _throttle(bool(api_key))
                with httpx.Client(
                    timeout=TIMEOUT, trust_env=trust_env, follow_redirects=True
                ) as client:
                    with client.stream(
                        "GET",
                        f"{BASE_URL}/{path}",
                        params=query,
                        headers={
                            "User-Agent": "YanJi-Literature/1.0",
                            "Accept": accept,
                        },
                    ) as response:
                        if optional and response.status_code in {403, 404}:
                            return None
                        if response.status_code in {429, 500, 502, 503, 504} and attempt == 0:
                            time.sleep(1.0)
                            continue
                        if not response.is_success:
                            raise DataError(
                                f"PubMed 返回 HTTP {response.status_code}，请稍后重试。"
                            )
                        parts, size = [], 0
                        for part in response.iter_bytes():
                            size += len(part)
                            if size > MAX_BYTES:
                                raise DataError("PubMed 响应超过读取大小限制，已停止下载。")
                            parts.append(part)
                        content = b"".join(parts)
                        if accept.endswith("json"):
                            import json

                            body = json.loads(content)
                            if not isinstance(body, dict):
                                raise ValueError("expected JSON object")
                            return body
                        return content
            except DataError:
                raise
            except RequestError as exc:
                last_error = exc
                if attempt == 0:
                    continue
                break
            except (ValueError, UnicodeError):
                raise DataError("PubMed 返回的检索数据格式不正确。") from None
    if last_error is not None:
        raise DataError(_explain_network(last_error)) from None
    raise DataError("PubMed 暂不可用。")


def probe():
    started = time.monotonic()
    try:
        body = request(
            "esearch.fcgi",
            {"db": "pubmed", "term": "microbiome", "retmax": 1, "retmode": "json"},
        )
        count = body.get("esearchresult", {}).get("count")
        return {
            "ok": True,
            "latency_ms": round((time.monotonic() - started) * 1000),
            "hit_count": int(count) if str(count).isdigit() else None,
            "message": "PubMed 连接正常。",
        }
    except DataError as exc:
        return {
            "ok": False,
            "latency_ms": round((time.monotonic() - started) * 1000),
            "hit_count": None,
            "message": str(exc),
        }


def prepare_query(query):
    query = query.strip()
    if not query or len(query) > 2000:
        raise DataError("PubMed 检索词不能为空或超过 2000 字符。")
    if not re.search(r"[\u4e00-\u9fff]", query):
        return query
    groups = []
    for word, translation in literature.SYNONYMS.items():
        if word in query:
            groups.append("(" + " OR ".join(translation.split()) + ")")
    english = re.findall(r"[a-zA-Z][a-zA-Z0-9_-]*", query)
    groups += [x for x in english if x.lower() not in literature.STOPWORDS]
    if not groups:
        raise DataError(
            "该中文主题暂无固定术语映射，请使用英文关键词，或选择智能检索自动生成英文检索式。"
        )
    return " AND ".join(dict.fromkeys(groups))


def _text(node):
    return plain("".join(node.itertext())) if node is not None else ""


def _parse_pubmed_xml(content: bytes):
    root = ET.fromstring(content)
    articles = []
    for article in root.findall(".//PubmedArticle"):
        medline = article.find("MedlineCitation")
        if medline is None:
            continue
        pmid = _text(medline.find("PMID"))
        if not re.fullmatch(r"\d+", pmid):
            continue
        art = medline.find("Article")
        if art is None:
            continue
        abstract_nodes = art.findall("./Abstract/AbstractText")
        abstract = "\n".join(t for t in (_text(n) for n in abstract_nodes) if t)
        authors = []
        for author in art.findall("./AuthorList/Author"):
            collective = _text(author.find("CollectiveName"))
            if collective:
                authors.append(collective)
                continue
            name = " ".join(
                part
                for part in (_text(author.find("ForeName")), _text(author.find("LastName")))
                if part
            )
            if name:
                authors.append(name)
        journal = art.find("Journal")
        year = ""
        if journal is not None:
            year = (
                _text(journal.find("./JournalIssue/PubDate/Year"))
                or _text(journal.find("./JournalIssue/PubDate/MedlineDate"))[:4]
            )
        ids = {}
        for node in article.findall("./PubmedData/ArticleIdList/ArticleId"):
            kind = node.get("IdType") or ""
            value = _text(node)
            if kind and value:
                ids[kind] = value
        pmcid = ids.get("pmc", "")
        if pmcid and not pmcid.startswith("PMC"):
            pmcid = "PMC" + pmcid
        if not re.fullmatch(r"PMC\d+", pmcid):
            pmcid = ""
        articles.append(
            {
                "title": _text(art.find("ArticleTitle")) or pmid,
                "pmid": pmid,
                "pmcid": pmcid,
                "doi": ids.get("doi", ""),
                "authors": ", ".join(authors[:12]),
                "year": year,
                "journal": _text(journal.find("Title") if journal is not None else None),
                "abstract": abstract,
                "is_open_access": bool(pmcid),
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            }
        )
    return articles


def search(query, top_k=8):
    effective_query = prepare_query(query)
    found = request(
        "esearch.fcgi",
        {
            "db": "pubmed",
            "term": effective_query,
            "retmax": min(25, max(1, top_k)),
            "retmode": "json",
            "sort": "relevance",
        },
    )
    result = found.get("esearchresult") or {}
    ids = result.get("idlist") or []
    if not isinstance(ids, list):
        raise DataError("PubMed 返回的文献列表格式不正确。")
    ids = [str(x) for x in ids if re.fullmatch(r"\d+", str(x))][:top_k]
    if not ids:
        return []
    xml = request(
        "efetch.fcgi",
        {"db": "pubmed", "id": ",".join(ids), "retmode": "xml"},
        accept="application/xml",
    )
    try:
        records = _parse_pubmed_xml(xml)
    except ET.ParseError as exc:
        raise DataError("PubMed 返回的文献 XML 无法解析。") from exc
    by_pmid = {row["pmid"]: row for row in records}
    items, seen = [], set()
    for pmid in ids:
        hit = by_pmid.get(pmid)
        if not hit:
            continue
        meta = {
            **hit,
            "provider": "pubmed",
            "remote_id": pmid,
            "remote_source": "pubmed",
            "license": "",
            "fetched_at": db.now().isoformat(),
        }
        identifier = literature.identity(meta)
        if identifier in seen:
            continue
        seen.add(identifier)
        with literature.connect() as c:
            literature.store_document(c, meta, [("摘要", meta["abstract"])], "摘要")
        document = literature.paper(identifier)
        chunk = next(
            (x for x in document["chunks"] if x["location"].startswith("摘要")),
            document["chunks"][0],
        )
        items.append(
            {
                **meta,
                "id": identifier,
                "source": "pubmed",
                "search_query": effective_query,
                "snippet": chunk["text"],
                "location": chunk["location"],
                "chunk_id": chunk["id"],
                "content_sha256": document["content_sha256"],
                "level": "仅题名"
                if document["level"] == "仅题名"
                else "摘要"
                if chunk["location"].startswith("摘要")
                else "正文片段",
            }
        )
    return items


def read(item, query=""):
    document = literature.paper(item["id"])
    if document["level"] == "全文":
        return {**literature.read(item, query), "read_status": "已读取已保存的全文相关片段"}
    pmcid = item.get("pmcid") or document.get("pmcid", "")
    if not re.fullmatch(r"PMC\d+", pmcid):
        return {**item, "read_status": "无可获取的开放全文，保留摘要或题名"}
    try:
        content = request(
            "efetch.fcgi",
            {"db": "pmc", "id": pmcid.replace("PMC", "", 1), "retmode": "xml"},
            accept="application/xml",
            optional=True,
        )
        if content is None:
            return {**item, "read_status": "PubMed Central 未提供该文献全文，保留摘要"}
        documents = literature.xml_content(content, pmcid + ".xml")
        if len(documents) != 1:
            raise DataError("PubMed Central 全文不含可识别的单篇论文。")
        meta, chunks, level = documents[0]
        if meta.get("pmcid") and meta["pmcid"] != pmcid:
            raise DataError("PubMed Central 返回的全文编号与请求不一致。")
        if meta.get("doi") and item.get("doi") and meta["doi"].lower() != item["doi"].lower():
            raise DataError("PubMed Central 全文 DOI 与检索记录不一致。")
        combined = {
            **{
                k: v
                for k, v in document.items()
                if k not in {"chunks", "id", "content_sha256", "level"}
            },
            **{k: v for k, v in meta.items() if v},
            "provider": "pubmed",
        }
        for key in ("doi", "pmid", "pmcid"):
            if document.get(key):
                combined[key] = document[key]
        if literature.identity(combined) != item["id"]:
            for key in ("doi", "pmid", "pmcid"):
                combined[key] = document.get(key, "")
        with literature.connect() as c:
            literature.store_document(c, combined, chunks, level)
        return {
            **literature.read(item, query),
            "read_status": "已获取 PubMed Central 全文并读取相关原文片段"
            if level == "全文"
            else "已读取 PubMed 摘要",
        }
    except (DataError, ET.ParseError) as exc:
        return {**item, "read_status": "全文读取未完成，保留已有摘要", "read_error": str(exc)[:500]}
