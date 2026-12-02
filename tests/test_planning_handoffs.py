"""Planning prerequisites and schema facts must survive agent handoffs."""

import pandas as pd

from yanji import adaptive, agent, data
from yanji.contracts import ChatRequest, ClarifyRequest, ImportOptions, RunConfirm
from yanji.flask_routes import confirm_run
from yanji.project_context import describe


def test_context_profiles_suffix_aligned_observations(project):
    pid = project["id"]
    samples = [f"F{1000 + i}" for i in range(8)]
    data.import_bytes(
        pid,
        "clinical.tsv",
        pd.DataFrame({"sample_id": samples, "Calcium": range(8)})
        .to_csv(sep="\t", index=False)
        .encode(),
        ImportOptions(kind="metadata"),
    )
    data.import_bytes(
        pid,
        "tax.tsv",
        pd.DataFrame([range(1, 9)], index=["species"], columns=[f"{s}_combined" for s in samples])
        .to_csv(sep="\t", index_label="feature")
        .encode(),
        ImportOptions(kind="taxonomy", unit="counts"),
    )
    context = describe(pid)
    assert context["matched_metadata"] == 8
    calcium = next(f for f in context["fields"] if f["name"] == "Calcium")
    assert calcium["numeric_count"] == 8 and calcium["continuous"]


def test_custom_method_waits_for_prerequisites_before_programming(project, monkeypatch):
    pid = project["id"]
    dataset = data.import_bytes(
        pid,
        "clinical.tsv",
        b"sample_id\tx\ty\nA\t1\t3\nB\t2\t5\nC\t3\t7\nD\t4\t9\nE\t5\t11",
        ImportOptions(kind="metadata"),
    )
    calls = []

    def model(messages, **kwargs):
        calls.append(messages)
        return {
            "objective": "相关",
            "summary": "计算 x/y 的相关。",
            "steps": [
                {
                    "id": "s1",
                    "skill": "custom_analysis",
                    "program": {
                        "method": "用独立观测计算 x/y Spearman 相关。",
                        "inputs": [dataset["id"]],
                        "requires_independent": True,
                        "requirements": [{"id": "r1", "description": "保留全部有效观测"}],
                        "outputs": [
                            {
                                "name": "correlation",
                                "kind": "table",
                                "title": "相关",
                                "columns": ["rho"],
                            }
                        ],
                    },
                }
            ],
        }

    monkeypatch.setattr(agent, "model_json", model)
    monkeypatch.setattr(adaptive, "review_design", lambda *a, **k: None)
    monkeypatch.setattr(
        adaptive,
        "generate",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不能在独立性确认前生成程序")),
    )
    pending = agent.create_plan(
        pid, ChatRequest(message="计算x和y的Spearman相关", include_report=False)
    )
    assert len(calls) == 1
    assert pending["questions"] and not pending["steps"][0]["program"]["code"]
    card = next(c for c in pending["clarifications"] if c["target"] == "study.independent")
    generated = []

    def generate(spec, *args, **kwargs):
        generated.append(spec)
        return spec.model_copy(update={"code": "result = tables[" + repr(dataset["id"]) + "]\n"})

    monkeypatch.setattr(adaptive, "generate", generate)
    ready = agent.clarify(
        pid, pending["id"], ClarifyRequest(answers=[{"id": card["id"], "picked": ["yes"]}])
    )
    assert not ready["questions"] and ready["steps"][0]["program"]["code"]
    assert len(calls) == 1 and len(generated) == 1
    assert confirm_run(pid, RunConfirm(plan_id=ready["id"]))["status"] == "queued"
