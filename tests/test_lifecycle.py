import os
import subprocess
import sys
import zipfile
from unittest.mock import patch

from pypdf import PdfReader

from yanji import agent, db, worker
from yanji.contracts import ChatRequest, RunConfirm
from yanji.flask_routes import confirm_run
from yanji.reports import export


def short_plan(pid):
    return agent.create_plan(
        pid, ChatRequest(message="数据体检", mode="skill", skill_id="data_check")
    )


def test_concurrent_updates_keep_both_fields(example):
    import threading

    pid = example["id"]
    barrier = threading.Barrier(2)
    errors = []

    def write(**patch):
        barrier.wait()
        try:
            db.update(pid, **patch)
        except Exception as exc:
            errors.append(exc)

    threads = [
        threading.Thread(target=write, kwargs={"description": "并发说明"}),
        threading.Thread(target=write, kwargs={"archived": True}),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    saved = db.get(pid, "project")
    assert not errors
    assert saved["description"] == "并发说明"
    assert saved["archived"] is True


def test_claim_cancel_retry_and_recovery(client, example):
    pid = example["id"]
    plan = short_plan(pid)
    run = confirm_run(pid, RunConfirm(plan_id=plan["id"]))
    claimed = worker.claim_next()
    assert claimed["id"] == run["id"]
    assert worker.claim_next() is None
    worker.recover()
    assert db.get(run["id"])["status"] == "interrupted"
    retry = client.post(f"/api/v1/projects/{pid}/runs/{run['id']}/retry")
    assert retry.status_code == 200 and retry.json()["status"] == "queued"
    cancel = client.post(f"/api/v1/projects/{pid}/runs/{run['id']}/cancel")
    assert cancel.json()["status"] == "cancelled"
    assert worker.claim_next() is None


def test_full_worker_report_edit_and_exports(client, example, monkeypatch, tmp_path):
    pid = example["id"]
    plan = short_plan(pid)
    run = confirm_run(pid, RunConfirm(plan_id=plan["id"]))
    monkeypatch.setattr("yanji.pubmed.search", lambda *a, **k: [])
    with patch("yanji.reports.model_json", return_value={"notes": []}):
        worker.run_one(worker.claim_next())
    completed = db.get(run["id"])
    assert completed["status"] == "completed"
    report = db.list_records("report", pid)[-1]
    root = f"/api/v1/projects/{pid}/reports/{report['id']}"
    bad = {
        "title": "研究报告",
        "sections": [{**report["sections"][0], "evidence_ids": ["invented"]}],
        "expected_revision": 1,
    }
    assert client.put(root, json=bad).status_code == 422
    body = {"title": "编辑后的中文报告", "sections": report["sections"], "expected_revision": 1}
    saved = client.put(root, json=body)
    assert saved.status_code == 200 and saved.json()["revision"] == 2
    assert client.put(root, json=body).status_code == 409
    paths = {kind: export(report["id"], kind) for kind in ("pdf", "docx", "zip")}
    assert "编辑后的中文报告" in "".join(p.extract_text() for p in PdfReader(paths["pdf"]).pages)
    with zipfile.ZipFile(paths["docx"]) as z:
        assert "word/fonts/yanji.odttf" in z.namelist()
        assert "编辑后的中文报告" in z.read("word/document.xml").decode()
    with zipfile.ZipFile(paths["zip"]) as z:
        assert ".env" not in z.namelist()
        assert any(x.startswith("inputs/") for x in z.namelist())
        extracted = tmp_path / "repro"
        z.extractall(extracted)
    env = {**os.environ, "PYTHONPATH": str(extracted / "src")}
    result = subprocess.run(
        [sys.executable, str(extracted / "reproduce.py")],
        cwd=extracted,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert (extracted / "reproduced/results.json").exists()
    # Cache reuse must retain checked output while rebinding evidence IDs.
    plan2 = short_plan(pid)
    run2 = confirm_run(pid, RunConfirm(plan_id=plan2["id"]))
    with patch("yanji.reports.model_json", return_value={"notes": []}):
        worker.run_one(worker.claim_next())
    assert db.get(run2["id"])["results"][0]["reused_from"] == run["id"]


def test_report_unverified_narrative_falls_back(example, monkeypatch):
    from yanji.reports import create_report

    monkeypatch.setattr("yanji.pubmed.search", lambda *a, **k: [])
    monkeypatch.setattr(
        "yanji.reports.model_json",
        lambda *a, **kw: {"notes": [{"evidence_id": "fake", "text": "编造结论"}]},
    )
    r = create_report(example["id"], "test", "测试", [], agent.snapshot(example["id"]))
    assert r["ai_status"] == "template" and r["ai_warning"]
    assert r["generation_status"] == "failed"
    # Failed writing must not invent a finished scientific discussion.
    assert not any(
        s["id"] == "discussion" and (s.get("text") or "").strip() for s in r["sections"]
    )
    purpose = next(s for s in r["sections"] if s["id"] == "purpose")
    assert "本研究旨在" not in (purpose.get("text") or "")
    assert purpose.get("text") in {"", None, "测试"}
    assert any(s["id"] == "status" for s in r["sections"])


def test_live_step_cancel(client, example):
    # Cancellation before a claimed step starts must preserve queue state and avoid running tools.
    pid = example["id"]
    plan = short_plan(pid)
    run = confirm_run(pid, RunConfirm(plan_id=plan["id"]))
    claimed = worker.claim_next()
    db.update(run["id"], cancel_requested=True)
    worker.run_one(claimed)
    assert db.get(run["id"])["status"] == "cancelled"
    assert not db.get(run["id"])["results"]


def test_cancel_active_subprocess(client, example):
    import threading
    import time

    pid = example["id"]
    plan = short_plan(pid)
    run = confirm_run(pid, RunConfirm(plan_id=plan["id"]))
    claimed = worker.claim_next()
    thread = threading.Thread(target=worker.run_one, args=(claimed,))
    thread.start()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        state = db.get(run["id"])
        if state.get("child_pid"):
            break
        time.sleep(0.02)
    assert state.get("child_pid")
    assert client.post(f"/api/v1/projects/{pid}/runs/{run['id']}/cancel").status_code == 200
    thread.join(timeout=10)
    assert not thread.is_alive() and db.get(run["id"])["status"] == "cancelled"


def test_stale_report_keeps_user_content(client, example, monkeypatch):
    from yanji.reports import create_report

    monkeypatch.setattr("yanji.pubmed.search", lambda *a, **k: [])
    with patch("yanji.reports.model_json", return_value={"notes": []}):
        report = create_report(
            example["id"], "stale-test", "研究目标", [], agent.snapshot(example["id"])
        )
    db.update(example["id"], study={"group_column": None, "independent": False})
    fetched = client.get(f"/api/v1/projects/{example['id']}/reports/{report['id']}").json()
    assert fetched["stale"] is True
    purpose = next(s for s in fetched["sections"] if s["id"] == "purpose")
    assert "研究目标" in purpose["text"]
    assert purpose["title"] == "研究主题"


def test_report_polishes_prose_and_keeps_evidence(example, monkeypatch):
    from yanji.reports import create_report

    output = {
        "skill": "composition",
        "summary": "描述性结果",
        "method": "已审核方法",
        "warnings": [],
        "artifacts": [],
        "evidence": [
            {
                "id": "s1:overview",
                "statement": "描述性结果",
                "values": {},
                "artifact_ids": [],
                "dataset_ids": [],
                "parameters": {},
            }
        ],
    }

    def writer(messages, **kwargs):
        import json

        body = json.loads(messages[1]["content"])
        if "规划员" in messages[0]["content"]:
            return {"findings": []}
        if "资深科研作者" in messages[0]["content"] or "科研作者" in messages[0]["content"]:
            return {
                "title": "样本组成特征的描述性研究",
                "summary": "描述性组成分析已完成，样本主要特征可见。",
                "sections": [
                    {
                        "id": "purpose",
                        "title": "研究主题",
                        "text": "本研究围绕样本组成特征开展描述性分析。",
                        "artifact_ids": [],
                        "figure_captions": {},
                        "evidence_ids": [],
                        "claims": [],
                    },
                    {
                        "id": "methods",
                        "title": "材料与方法",
                        "text": "对纳入样本的物种相对丰度进行组成描述。",
                        "artifact_ids": [],
                        "figure_captions": {},
                        "evidence_ids": [],
                        "claims": [],
                    },
                    {
                        "id": "results",
                        "title": "主要结果",
                        "text": "本节展示观测到的优势组成，帮助判断样本的主要特征。",
                        "artifact_ids": [],
                        "figure_captions": {},
                        "evidence_ids": [],
                        "claims": [],
                    },
                    {
                        "id": "discussion",
                        "title": "讨论",
                        "text": "组成结果已描述；本次未挂接外部文献，机制解释证据不足。",
                        "artifact_ids": [],
                        "figure_captions": {},
                        "evidence_ids": [],
                        "claims": [],
                    },
                ],
                "supplement_note": "完整结果表见分析复现包。",
            }
        # Ignore leftover discussion/polish prompts if any appear.
        return {"findings": body.get("findings", [])}

    monkeypatch.setattr("yanji.pubmed.search", lambda *a, **k: [])
    monkeypatch.setattr("yanji.reports.model_json", writer)
    report = create_report(
        example["id"], "approved-test", "目的", [output], agent.snapshot(example["id"])
    )
    assert report["ai_status"] == "assisted"
    assert "样本组成特征" in report["title"]
    result = next(s for s in report["sections"] if s["id"] == "results")
    assert "帮助判断样本的主要特征" in result["text"]
    assert report.get("literature_status") == "empty"
    assert next(s for s in report["sections"] if s["id"] == "discussion")["text"]
    assert report["generation_details"]["pipeline"] == "scientific_dossier_v1"
