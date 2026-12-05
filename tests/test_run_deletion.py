"""Deleting a case never deletes another case's reused artifacts or input data."""

import pytest

from yanji import db
from yanji.config import runtime_root


def make_run(pid, status="completed", plan=None):
    plan = plan or db.create("plan", pid, objective="test", steps=[])
    return db.create(
        "run",
        pid,
        plan_id=plan["id"],
        status=status,
        plan={"objective": "case", "steps": []},
        results=[],
    )


def test_delete_case_removes_owned_records_and_retains_inputs_and_reused_artifacts(client, project):
    pid = project["id"]
    run = make_run(pid)
    kept = make_run(pid)
    source = db.create("dataset", pid, filename="input.csv")
    file = runtime_root() / "shared.svg"
    file.write_text("shared chart")
    artifact = db.create("artifact", pid, storage="shared.svg")
    db.update(
        kept["id"], results=[{"reused_from": run["id"], "artifacts": [{"id": artifact["id"]}]}]
    )
    report = db.create("report", pid, run_id=run["id"])
    event = db.create("event", pid, run_id=run["id"])
    cache = db.create("cache", pid, run_id=run["id"])
    kept_report = db.create("report", pid, run_id=kept["id"])
    response = client.delete(f"/api/v1/projects/{pid}/runs/{run['id']}")
    assert response.status_code == 200 and response.json() == {"id": run["id"], "deleted": True}
    for identifier in [run["id"], run["plan_id"], report["id"], event["id"], cache["id"]]:
        with pytest.raises(KeyError):
            db.get(identifier)
    for identifier in [
        source["id"],
        kept["id"],
        kept["plan_id"],
        kept_report["id"],
        artifact["id"],
    ]:
        assert db.get(identifier)
    assert file.read_text() == "shared chart"
    assert client.get(f"/api/v1/projects/{pid}/runs/{run['id']}").status_code == 404
    assert client.post(f"/api/v1/projects/{pid}/runs/{run['id']}/retry").status_code == 404


@pytest.mark.parametrize("status,child", [("queued", None), ("running", None), ("cancelled", 123)])
def test_active_case_cannot_be_deleted(client, project, status, child):
    run = make_run(project["id"], status)
    if child:
        db.update(run["id"], child_pid=child)
    response = client.delete(f"/api/v1/projects/{project['id']}/runs/{run['id']}")
    assert response.status_code == 409
    assert db.get(run["id"]) and db.get(run["plan_id"])


def test_delete_case_checks_ownership_and_missing_ids(client, project):
    other = client.post("/api/v1/projects", json={"name": "other"}).json()
    run = make_run(other["id"])
    assert client.delete(f"/api/v1/projects/{project['id']}/runs/{run['id']}").status_code == 404
    assert client.delete(f"/api/v1/projects/{project['id']}/runs/missing").status_code == 404
    assert db.get(run["id"])


def test_shared_plan_is_retained_for_another_case(client, project):
    first = make_run(project["id"])
    second = make_run(project["id"], plan=db.get(first["plan_id"]))
    assert client.delete(f"/api/v1/projects/{project['id']}/runs/{first['id']}").status_code == 200
    assert db.get(second["id"]) and db.get(first["plan_id"])
