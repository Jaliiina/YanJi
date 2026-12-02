"""Local, versioned literature corpus with paragraph-level FTS search.

The source crawl is read-only. Normalized snapshots live in the application's runtime;
project selections and retrievals use the normal project record lifecycle.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

from pydantic import Field

from . import db
from .config import ROOT, runtime_root
from .contracts import StrictModel
from .data import DataError


class ImportRequest(StrictModel):
    path: str = Field(default="", max_length=4000)


class PaperSelection(StrictModel):
    selected: bool = True
    note: str = Field(default="", max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=20)


def source_directory():
    return Path(os.environ.get("YANJI_LITERATURE_DIR", ROOT.parent / "现有文献"))


@contextmanager
def connect():
    c = sqlite3.connect(runtime_root() / "literature.sqlite3", timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=30000")
    c.executescript("""
    CREATE TABLE IF NOT EXISTS papers (
      id TEXT PRIMARY KEY, metadata TEXT NOT NULL, content_hash TEXT NOT NULL,
      level TEXT NOT NULL, imported_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS chunks (
      id TEXT PRIMARY KEY, paper_id TEXT NOT NULL, position INTEGER NOT NULL,
      location TEXT NOT NULL, text TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS chunks_paper ON chunks(paper_id, position);
    CREATE VIRTUAL TABLE IF NOT EXISTS literature_fts USING fts5(
      chunk_id UNINDEXED, paper_id UNINDEXED, title, text, tokenize='unicode61');
    """)
    try:
        yield c
        c.commit()
    finally:
        c.close()


def status():
    with connect() as c:
        total = c.execute("SELECT count(*) FROM papers").fetchone()[0]
        full = c.execute("SELECT count(*) FROM papers WHERE level='全文'").fetchone()[0]
        chunks = c.execute("SELECT count(*) FROM chunks").fetchone()[0]
    return {
        "total": total,
        "fulltext": full,
        "abstract_only": total - full,
        "chunks": chunks,
        "source_available": source_directory().is_dir(),
        "source_directory": str(source_directory()),
    }


def clean(text):
    return re.sub(r"\s+", " ", text or "").strip()


def xml_documents(path):
    return xml_content(path.read_bytes(), path.name)


def xml_content(content, filename="article.xml"):
    path = Path(filename)
    root = ET.fromstring(content)
    for el in root.iter():
        el.tag = el.tag.rsplit("}", 1)[-1]
    articles = [root] if root.tag == "article" else root.findall(".//article")
    result = []
    for article in articles:
        meta = article.find("./front/article-meta")
        if meta is None:
            continue

        def tx(node):
            return clean(" ".join(node.itertext())) if node is not None else ""

        ids = {n.get("pub-id-type"): tx(n) for n in meta.findall("article-id")}
        pmcid = ids.get("pmcid") or ids.get("pmc", "")
        if pmcid and not pmcid.startswith("PMC"):
            pmcid = "PMC" + pmcid
        metadata = {
            "title": tx(meta.find("./title-group/article-title")) or path.stem,
            "pmid": ids.get("pmid", ""),
            "pmcid": pmcid,
            "doi": ids.get("doi", ""),
            "authors": "; ".join(tx(x) for x in meta.findall("./contrib-group/contrib/name")),
            "journal": tx(article.find("./front/journal-meta/journal-title-group/journal-title")),
            "year": tx(meta.find("./pub-date/year")),
            "abstract": "\n".join(tx(x) for x in meta.findall("abstract")),
            "source_filename": path.name,
        }
        chunks = []
        for i, abstract in enumerate(meta.findall("abstract")):
            if tx(abstract):
                chunks.append((f"摘要 {i + 1}", tx(abstract)))
        body = article.find("body")
        if body is not None:

            def visit(node, section):
                if node.tag == "sec":
                    section = tx(node.find("title")) or section
                if node.tag in {"p", "table-wrap"}:
                    value = tx(node)
                    if value:
                        chunks.append((section or "正文", value))
                    return
                for child in node:
                    visit(child, section)

            visit(body, "正文")
        metadata["url"] = (
            f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/"
            if pmcid
            else f"https://pubmed.ncbi.nlm.nih.gov/{metadata['pmid']}/"
            if metadata["pmid"]
            else ""
        )
        result.append((metadata, chunks, "全文" if body is not None else "摘要"))
    return result


def identity(meta):
    key = (
        ("doi:" + meta["doi"].lower().strip())
        if meta.get("doi")
        else (
            "pmid:" + str(meta["pmid"])
            if meta.get("pmid")
            else "pmc:" + meta["pmcid"]
            if meta.get("pmcid")
            else "title:" + clean(meta["title"]).lower()
        )
    )
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def store_document(c, meta, chunks, level):
    pid = identity(meta)
    chunks = [
        (loc, text[j : j + 2400])
        for loc, text in chunks
        if text.strip()
        for j in range(0, len(text), 2400)
    ]
    # Documents without an abstract are still discoverable by their title.
    if not chunks:
        chunks = [("题名（无摘要）", meta["title"])]
        level = "仅题名"
    digest = hashlib.sha256(
        json.dumps(
            [{k: v for k, v in meta.items() if k != "fetched_at"}, chunks],
            ensure_ascii=False,
            sort_keys=True,
        ).encode()
    ).hexdigest()
    old = c.execute("SELECT content_hash,level FROM papers WHERE id=?", (pid,)).fetchone()
    if old and (old["content_hash"] == digest or (old["level"] == "全文" and level != "全文")):
        return False
    c.execute("DELETE FROM literature_fts WHERE paper_id=?", (pid,))
    c.execute("DELETE FROM chunks WHERE paper_id=?", (pid,))
    c.execute(
        "INSERT OR REPLACE INTO papers VALUES (?,?,?,?,?)",
        (pid, json.dumps(meta, ensure_ascii=False), digest, level, db.now().isoformat()),
    )
    for i, (location, value) in enumerate(chunks):
        cid = hashlib.sha256(f"{pid}:{digest}:{i}".encode()).hexdigest()[:32]
        c.execute(
            "INSERT INTO chunks VALUES (?,?,?,?,?)",
            (cid, pid, i, f"{location} · 段落 {i + 1}", value),
        )
        c.execute("INSERT INTO literature_fts VALUES (?,?,?,?)", (cid, pid, meta["title"], value))
    return True


def import_directory(path=None, task_id=None):
    directory = Path(path) if path else source_directory()
    directory = directory.expanduser().resolve()
    if not directory.is_dir():
        raise DataError("文献文件夹不存在，请提供完整目录路径。")
    result = {"processed": 0, "updated": 0, "errors": [], "cancelled": False}
    # Commit batches: search continues against a consistent corpus while importing.
    with connect() as c:
        queue = directory / "queue.sqlite3"
        if queue.is_file():
            source = sqlite3.connect(queue.as_uri() + "?mode=ro", uri=True)
            try:
                for (raw,) in source.execute("SELECT metadata FROM papers ORDER BY pmid"):
                    if task_id and result["processed"] % 50 == 0 and cancelled(task_id):
                        result["cancelled"] = True
                        break
                    try:
                        meta = json.loads(raw)
                        if not meta.get("title"):
                            raise ValueError("缺少题名")
                        meta["year"] = str(
                            meta.get("year")
                            or meta.get("pub_year")
                            or meta.get("publication_date", "")
                        )[:4]
                        meta["url"] = (
                            f"https://pubmed.ncbi.nlm.nih.gov/{meta['pmid']}/"
                            if meta.get("pmid")
                            else ""
                        )
                        result["updated"] += store_document(
                            c, meta, [("摘要", meta.get("abstract", ""))], "摘要"
                        )
                    except (ValueError, TypeError) as exc:
                        result["errors"].append({"file": "queue.sqlite3", "error": str(exc)[:200]})
                    result["processed"] += 1
                    if result["processed"] % 100 == 0:
                        c.commit()
                        if task_id:
                            db.update(task_id, progress=result.copy())
            finally:
                source.close()
        if not result["cancelled"]:
            raw_dir = directory / "raw" if (directory / "raw").is_dir() else directory
            files = sorted(raw_dir.rglob("*.xml"))
            for path in files:
                if task_id and cancelled(task_id):
                    result["cancelled"] = True
                    break
                try:
                    documents = xml_documents(path)
                    if not documents:
                        # PubMed XML response dumps are metadata already imported from queue.
                        result.setdefault("skipped", 0)
                        result["skipped"] += 1
                    for meta, chunks, level in documents:
                        result["updated"] += store_document(c, meta, chunks, level)
                except (ET.ParseError, OSError, ValueError) as exc:
                    result["errors"].append({"file": path.name, "error": str(exc)[:200]})
                result["processed"] += 1
                if result["processed"] % 30 == 0:
                    c.commit()
                    if task_id:
                        db.update(task_id, progress=result.copy())
            c.commit()
    return {**result, "corpus": status()}


STOPWORDS = set(
    "the a an and or of in to for with on is are by from as at this that study studies research relationship between".split()
)
# Optional Chinese→English hints for offline/fixed search only.
# Primary PubMed strategy is model-generated English queries from research context;
# this table must never inject a default disease domain into unrelated topics.
SYNONYMS = {
    "肠道": "gut intestinal",
    "菌群": "microbiota microbiome",
    "微生物组": "microbiome microbiota",
    "益生菌": "probiotic probiotics",
    "代谢": "metabolic metabolism metabolite",
    "通路": "pathway pathways",
    "钙": "calcium",
    "膳食": "dietary diet",
    "饮食": "diet dietary",
    "锌": "zinc",
    "镁": "magnesium",
    "铁": "iron",
    "年龄": "age aging",
    "性别": "sex gender",
    "严重程度": "severity",
    "丰度": "abundance relative abundance",
    "富集": "enrichment enriched",
    "炎症": "inflammation inflammatory",
    "免疫": "immune immunity immunological",
    "肿瘤": "tumor tumour neoplasm cancer",
    "癌症": "cancer carcinoma",
    "糖尿病": "diabetes diabetic",
    "高血压": "hypertension",
    "抑郁": "depression depressive",
    "焦虑": "anxiety",
    "肥胖": "obesity obese",
    "儿童": "children pediatric paediatric",
    "成人": "adult adults",
    "患者": "patient patients",
    "临床": "clinical",
    "预后": "prognosis prognostic outcome",
    "治疗": "treatment therapy therapeutic",
    "诊断": "diagnosis diagnostic",
    "基因": "gene genetic genome",
    "测序": "sequencing RNA-seq",
    "表达": "expression transcript",
    "蛋白": "protein proteomic",
    "差异": "differential difference",
    "相关": "association correlation",
    "关联": "association",
    "随机": "randomized",
    "对照": "controlled placebo",
    # Domain-specific disease terms: expand only when the user/research theme
    # actually contains them — never as a global default.
    "自闭症": "autism autistic ASD",
    "孤独症": "autism autistic ASD",
}


def terms(query):
    expanded = query.lower()
    for word, translated in SYNONYMS.items():
        if word in query:
            expanded += " " + translated.lower()
    return list(
        dict.fromkeys(
            t for t in re.findall(r"[a-z0-9]+", expanded) if t not in STOPWORDS and len(t) > 1
        )
    )[:40]


def search(query, top_k=8):
    tokens = terms(query)
    if not tokens:
        return []
    expression = " OR ".join('"' + t + '"' for t in tokens)
    with connect() as c:
        rows = c.execute(
            """SELECT f.chunk_id,f.paper_id,bm25(literature_fts,0,0,3,1) AS rank,
                            ch.location,ch.text,p.metadata,p.level,p.content_hash
                            FROM literature_fts f JOIN chunks ch ON ch.id=f.chunk_id
                            JOIN papers p ON p.id=f.paper_id
                            WHERE literature_fts MATCH ? ORDER BY rank LIMIT 600""",
            (expression,),
        ).fetchall()
    grouped = {}
    for row in rows:
        meta = json.loads(row["metadata"])
        text = (meta["title"] + " " + row["text"]).lower()
        coverage = sum(bool(re.search(r"\b" + re.escape(t) + r"\b", text)) for t in tokens) / len(
            tokens
        )
        score = coverage * 5 + math.log1p(abs(row["rank"]))
        item = {
            **meta,
            "id": row["paper_id"],
            "snippet": row["text"],
            "level": "摘要"
            if row["location"].startswith("摘要")
            else ("正文片段" if row["level"] == "全文" else row["level"]),
            "chunk_id": row["chunk_id"],
            "location": row["location"],
            "content_sha256": row["content_hash"],
            "score": round(score, 4),
            "source": "local",
        }
        if row["paper_id"] not in grouped or score > grouped[row["paper_id"]][0]:
            grouped[row["paper_id"]] = (score, item)
    return [item for _, item in sorted(grouped.values(), key=lambda x: x[0], reverse=True)[:top_k]]


def paper(identifier):
    with connect() as c:
        row = c.execute("SELECT * FROM papers WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise KeyError("记录不存在")
        chunks = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM chunks WHERE paper_id=? ORDER BY position", (identifier,)
            )
        ]
    return {
        **json.loads(row["metadata"]),
        "id": identifier,
        "level": row["level"],
        "content_sha256": row["content_hash"],
        "chunks": chunks,
    }


def read(item, query=""):
    document = paper(item["id"])
    tokens = terms(query)

    def rank(chunk):
        return sum(
            bool(re.search(r"\b" + re.escape(t) + r"\b", chunk["text"].lower())) for t in tokens
        )

    selected = (
        sorted(document["chunks"], key=rank, reverse=True)[:5] if tokens else document["chunks"][:5]
    )
    # Evidence always points to one exact saved chunk; additional passages are separate candidates.
    candidates = [
        {"chunk_id": x["id"], "location": x["location"], "snippet": x["text"]} for x in selected
    ]
    best = candidates[0] if candidates else {}
    return {
        **item,
        **best,
        "passages": candidates,
        "read_status": "已读取相关原文片段",
        "level": "仅题名"
        if document["level"] == "仅题名"
        else ("摘要" if best.get("location", "").startswith("摘要") else "正文片段"),
        "document_level": document["level"],
        "content_sha256": document["content_sha256"],
    }


def listing(pid, query="", selected=False, offset=0, limit=30):
    db.get(pid, "project")
    membership = {x["paper_id"]: x for x in db.list_records("project_paper", pid)}
    if query:
        docs = search(query, 200)
    else:
        with connect() as c:
            docs = [
                {**json.loads(r["metadata"]), "id": r["id"], "level": r["level"]}
                for r in c.execute(
                    "SELECT * FROM papers ORDER BY json_extract(metadata,'$.year') DESC,id"
                )
            ]
    docs = [
        {
            **p,
            "selected": membership.get(p["id"], {}).get("selected", False),
            "note": membership.get(p["id"], {}).get("note", ""),
            "tags": membership.get(p["id"], {}).get("tags", []),
        }
        for p in docs
    ]
    if selected:
        docs = [p for p in docs if p["selected"]]
    return {"items": docs[offset : offset + limit], "total": len(docs), "offset": offset}


def select_paper(pid, identifier, body):
    db.get(pid, "project")
    paper(identifier)
    with db.session() as session:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        from sqlalchemy import select

        rows = session.scalars(
            select(db.Record).where(db.Record.kind == "project_paper", db.Record.project_id == pid)
        ).all()
        row = next((r for r in rows if r.data["paper_id"] == identifier), None)
        if row is None:
            row = db.Record(kind="project_paper", project_id=pid, data={"paper_id": identifier})
            session.add(row)
        row.data = {**row.data, **body.model_dump()}
        session.flush()
        return db.serialize(row)


def cancelled(task_id):
    return db.get(task_id).get("cancel_requested", False)


def queue_import(pid, path=""):
    db.get(pid, "project")
    return db.create("literature_import", pid, path=path, status="queued", progress={})


def claim():
    from sqlalchemy import select

    with db.session() as session:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        rows = session.scalars(
            select(db.Record)
            .where(db.Record.kind.in_(["retrieval", "literature_import"]))
            .order_by(db.Record.created_at)
        ).all()
        row = next((r for r in rows if r.data.get("status") == "queued"), None)
        if row is None:
            return None
        row.data = {**row.data, "status": "running"}
        session.flush()
        return db.serialize(row)


def process(task):
    if task["kind"] == "literature_import":
        result = import_directory(task.get("path"), task["id"])
        return db.update(
            task["id"], status="cancelled" if result["cancelled"] else "completed", progress=result
        )
    from .writing_support import LiteratureRequest, retrieve

    return retrieve(
        task["project_id"], LiteratureRequest.model_validate(task["request"]), task=task
    )


def run_worker():
    import fcntl
    import signal

    stop = False

    def stopping(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, stopping)
    signal.signal(signal.SIGINT, stopping)
    db.initialize()
    lock = (runtime_root() / "literature-worker.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    for kind in ("retrieval", "literature_import"):
        for task in db.list_records(kind):
            if task.get("status") == "running":
                db.update(
                    task["id"],
                    status="interrupted",
                    error="文献服务重启，已保留结果；可重新发起任务。",
                )
    while not stop:
        task = claim()
        if task:
            try:
                process(task)
            except Exception as exc:
                db.update(task["id"], status="failed", error=str(exc)[:1000])
        else:
            time.sleep(0.4)


if __name__ == "__main__":
    run_worker()
