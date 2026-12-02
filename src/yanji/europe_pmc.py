"""Europe PMC public REST adapter; fetched evidence uses the local snapshot model."""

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

BASE_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest"
MAX_BYTES = 12 * 1024 * 1024
# Cross-border links to EBI often need 15–40s; the old 15s budget failed on real networks.
TIMEOUT = httpx.Timeout(90.0, connect=20.0, read=90.0, write=30.0, pool=20.0)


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
        return "Europe PMC 连接失败：响应超时。跨国链路较慢时请重试；也可检查代理或防火墙。"
    if isinstance(exc, ProxyError):
        return "Europe PMC 连接失败：系统代理不可用，请检查代理设置后重试。"
    if isinstance(exc, ConnectError):
        return "Europe PMC 连接失败：DNS 或网络不可达，请检查网络后重试。"
    return "Europe PMC 连接失败，请检查网络后重试。"


def request(path, params=None, optional=False):
    """No user API keys are forwarded; retry transient responses, prefer direct then proxy."""
    # Prefer direct egress first; fall back to env proxies when the host blocks EBI.
    modes = [False, True] if _proxy_configured() else [False]
    last_error: BaseException | None = None
    for trust_env in modes:
        for attempt in range(2):
            try:
                with httpx.Client(
                    timeout=TIMEOUT, trust_env=trust_env, follow_redirects=True
                ) as client:
                    with client.stream(
                        "GET",
                        BASE_URL + path,
                        params=params,
                        headers={
                            "User-Agent": "YanJi-Literature/1.0",
                            "Accept": "application/json" if params else "application/xml",
                        },
                    ) as response:
                        if optional and response.status_code in {403, 404}:
                            return None
                        if response.status_code in {429, 500, 502, 503, 504} and attempt == 0:
                            time.sleep(0.8)
                            continue
                        if not response.is_success:
                            raise DataError(
                                f"Europe PMC 返回 HTTP {response.status_code}，请稍后重试。"
                            )
                        parts, size = [], 0
                        for part in response.iter_bytes():
                            size += len(part)
                            if size > MAX_BYTES:
                                raise DataError("Europe PMC 响应超过读取大小限制，已停止下载。")
                            parts.append(part)
                        content = b"".join(parts)
                        if params is None:
                            return content
                        import json

                        body = json.loads(content)
                        if not isinstance(body, dict):
                            raise ValueError("expected JSON object")
                        return body
            except DataError:
                raise
            except RequestError as exc:
                last_error = exc
                if attempt == 0:
                    continue
                break
            except (ValueError, UnicodeError):
                raise DataError("Europe PMC 返回的检索数据格式不正确。") from None
    if last_error is not None:
        raise DataError(_explain_network(last_error)) from None
    raise DataError("Europe PMC 暂不可用。")


def probe():
    """Bounded connectivity check used by settings; does not require an API key."""
    started = time.monotonic()
    try:
        body = request(
            "/search",
            {
                "query": "SRC:MED",
                "format": "json",
                "resultType": "lite",
                "pageSize": 1,
            },
        )
        hits = body.get("hitCount")
        return {
            "ok": True,
            "latency_ms": round((time.monotonic() - started) * 1000),
            "hit_count": hits if isinstance(hits, int) else None,
            "message": "Europe PMC 连接正常。",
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
        raise DataError("Europe PMC 检索词不能为空或超过 2000 字符。")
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


def search(query, top_k=8):
    effective_query = prepare_query(query)
    body = request(
        "/search",
        {
            "query": effective_query,
            "format": "json",
            "resultType": "core",
            "pageSize": min(25, max(1, top_k)),
        },
    )
    result_list = body.get("resultList")
    if not isinstance(result_list, dict) or not isinstance(result_list.get("result"), list):
        raise DataError("Europe PMC 返回的文献列表格式不正确。")
    items, seen = [], set()
    for hit in result_list["result"][:top_k]:
        if not isinstance(hit, dict) or not hit.get("id") or not hit.get("source"):
            continue
        remote_id, source = str(hit["id"]), str(hit["source"])
        if not re.fullmatch(r"[A-Za-z0-9_-]+", source + remote_id):
            continue
        pmcid = str(hit.get("pmcid") or (remote_id if source == "PMC" else ""))
        if not re.fullmatch(r"PMC\d+", pmcid):
            pmcid = ""
        journal = hit.get("journalInfo") or {}
        journal = journal.get("journal", {}) if isinstance(journal, dict) else {}
        meta = {
            "title": plain(hit.get("title")) or remote_id,
            "pmid": str(hit.get("pmid") or (remote_id if source == "MED" else "")),
            "pmcid": pmcid,
            "doi": str(hit.get("doi") or ""),
            "authors": plain(hit.get("authorString")),
            "year": str(hit.get("pubYear") or ""),
            "journal": plain(journal.get("title") if isinstance(journal, dict) else ""),
            "abstract": plain(hit.get("abstractText")),
            "provider": "europe_pmc",
            "remote_id": remote_id,
            "remote_source": source,
            "is_open_access": hit.get("isOpenAccess") == "Y",
            "license": str(hit.get("license") or ""),
            "url": f"https://europepmc.org/article/{source}/{remote_id}",
            "fetched_at": db.now().isoformat(),
        }
        identifier = literature.identity(meta)
        if identifier in seen:
            continue
        seen.add(identifier)
        with literature.connect() as c:
            literature.store_document(c, meta, [("摘要", meta["abstract"])], "摘要")
        # Use saved canonical chunk IDs; never treat the title as supporting evidence.
        document = literature.paper(identifier)
        chunk = next(
            (x for x in document["chunks"] if x["location"].startswith("摘要")),
            document["chunks"][0],
        )
        items.append(
            {
                **meta,
                "id": identifier,
                "source": "europe_pmc",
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
    if not re.fullmatch(r"PMC\d+", pmcid) or not item.get(
        "is_open_access", document.get("is_open_access")
    ):
        return {**item, "read_status": "无可获取的开放全文，保留摘要或题名"}
    try:
        content = request(f"/{pmcid}/fullTextXML", optional=True)
        if content is None:
            return {**item, "read_status": "Europe PMC 未提供该文献全文，保留摘要"}
        documents = literature.xml_content(content, pmcid + ".xml")
        if len(documents) != 1:
            raise DataError("Europe PMC 全文不含可识别的单篇论文。")
        meta, chunks, level = documents[0]
        if meta.get("pmcid") and meta["pmcid"] != pmcid:
            raise DataError("Europe PMC 返回的全文编号与请求不一致。")
        # Keep the search identity; mismatched strong identifiers must not overwrite another paper.
        if meta.get("doi") and item.get("doi") and meta["doi"].lower() != item["doi"].lower():
            raise DataError("Europe PMC 全文 DOI 与检索记录不一致。")
        combined = {
            **{
                k: v
                for k, v in document.items()
                if k not in {"chunks", "id", "content_sha256", "level"}
            },
            **{k: v for k, v in meta.items() if v},
        }
        for key in ("doi", "pmid", "pmcid"):
            if document.get(key):
                combined[key] = document[key]
        if literature.identity(combined) != item["id"]:
            # Identity is frozen when metadata lacks a DOI/PMID later supplied by XML.
            for key in ("doi", "pmid", "pmcid"):
                combined[key] = document.get(key, "")
        with literature.connect() as c:
            literature.store_document(c, combined, chunks, level)
        return {
            **literature.read(item, query),
            "read_status": "已获取 Europe PMC 全文并读取相关原文片段"
            if level == "全文"
            else "已读取 Europe PMC 摘要",
        }
    except (DataError, ET.ParseError) as exc:
        return {**item, "read_status": "全文读取未完成，保留已有摘要", "read_error": str(exc)[:500]}
