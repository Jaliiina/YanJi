"""Empty model annotations must not invalidate an otherwise typed plan."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from yanji import adaptive, agent, data
from yanji.contracts import AnalysisPlan, ChatRequest, ImportOptions
from yanji.plan_parsing import parse_model_plan


@pytest.fixture
def body():
    return {
        "objective": "检查数据并汇总",
        "summary": "依据实际输入完成分析。",
        "steps": [
            {"id": "s1", "skill": "data_check"},
            {"id": "s2", "skill": "data_check"},
            {
                "id": "s3",
                "skill": "custom_analysis",
                "program": {
                    "method": "汇总真实观测数量",
                    "inputs": ["dataset1"],
                    "inputs_note": None,
                    "requirements": [{"id": "r1", "description": "核对观测数量"}],
                    "outputs": [{"name": "counts", "kind": "table", "title": "数量"}],
                },
            },
        ],
    }


def test_exact_inputs_note_null_error_is_normalized_without_mutating_response(body):
    original = deepcopy(body)
    parsed = parse_model_plan(body)
    assert parsed.steps[2].program.inputs == ["dataset1"]
    assert "inputs_note" not in parsed.steps[2].program.model_dump()
    assert body == original
    # Public HTTP/persistence contracts remain strict; tolerance is LLM-specific.
    with pytest.raises(ValidationError, match="inputs_note"):
        AnalysisPlan.model_validate(body)


@pytest.mark.parametrize("value", ["", {}, [], False, 0, "按样本配对后连接"])
def test_non_null_unknown_fields_require_correction(body, value):
    body["steps"][2]["program"]["inputs_note"] = value
    with pytest.raises(ValidationError, match="inputs_note"):
        parse_model_plan(body)


def test_multiple_nested_null_annotations_are_removed_but_binding_values_survive(body):
    body["extra_note"] = None
    body["steps"][2]["parameters"] = {
        "preparation": [
            {
                "op": "recode",
                "dataset_id": "dataset1",
                "column": "group",
                "output": "new_group",
                "mapping": {"A": "Low", "B": "High"},
                "note": None,
            }
        ]
    }
    body["steps"][2]["program"]["outputs"][0]["note"] = None
    body["steps"][2]["program"]["requirements"][0]["note"] = None
    parsed = parse_model_plan(body)
    assert parsed.steps[2].parameters.preparation[0].mapping == {"A": "Low", "B": "High"}
    assert parsed.steps[2].program.outputs[0].name == "counts"


def test_invalid_declared_fields_still_fail_after_empty_extras_are_removed(body):
    body["steps"][2]["program"]["inputs"] = None
    with pytest.raises(ValidationError) as error:
        parse_model_plan(body)
    assert any(e["loc"] == ("steps", 2, "program", "inputs") for e in error.value.errors())


@pytest.mark.parametrize("entry", ["initial", "revise"])
def test_generation_and_free_text_revision_accept_empty_annotations(
    body, project, client, monkeypatch, entry
):
    pid = project["id"]
    table = data.import_bytes(
        pid, "records.tsv", b"sample_id\tx\nA\t1\nB\t2", ImportOptions(kind="metadata")
    )
    body["steps"][2]["program"]["inputs"] = [table["id"]]
    calls = []

    def model(messages, **kwargs):
        calls.append(messages)
        return deepcopy(body)

    monkeypatch.setattr(agent, "model_json", model)
    monkeypatch.setattr(adaptive, "available", lambda: True)
    monkeypatch.setattr(adaptive, "review_design", lambda *a, **kw: None)
    monkeypatch.setattr(
        adaptive,
        "generate",
        lambda spec, *a, **kw: spec.model_copy(
            update={"code": "frame = tables[" + repr(table["id"]) + "]"}
        ),
    )
    if entry == "initial":
        plan = agent.create_plan(pid, ChatRequest(message="检查数据并汇总", include_report=False))
    else:
        initial = agent.create_plan(
            pid,
            ChatRequest(
                message="检查数据", mode="skill", skill_id="data_check", include_report=False
            ),
        )
        response = client.post(
            f"/api/v1/projects/{pid}/plans/{initial['id']}/revise",
            json={"message": "增加汇总真实观测数量"},
        )
        assert response.status_code == 201, response.text
        plan = response.json()
    assert not plan["questions"] and len(calls) == 1
    assert "inputs_note" not in plan["steps"][2]["program"]
    assert plan["steps"][2]["program"]["inputs"] == [table["id"]]
