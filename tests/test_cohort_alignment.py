"""Align before computing quantiles and filtering downstream inputs."""

import json

import numpy as np
import pandas as pd
import pytest

from yanji import adaptive, agent, data, db
from yanji.contracts import AnalysisPlan, AnalysisProgram, ImportOptions, Preparation, SkillParams
from yanji.preparation import prepare
from yanji.skills.analysis import execute
from yanji.skills.context import Context


@pytest.fixture
def aligned_inputs(project):
    pid = project["id"]
    ids = [f"F{i}" for i in range(1000, 1024)]
    meta = pd.DataFrame(
        {"sample_id": [s + "-L" for s in ids] + ["F9999"], "Calcium": list(range(24)) + [99999]}
    )
    metadata = data.import_bytes(
        pid, "meta.tsv", meta.to_csv(sep="\t", index=False).encode(), ImportOptions(kind="metadata")
    )
    matrix = pd.DataFrame(
        [np.arange(1, 25), np.arange(24, 0, -1)], index=["bug1", "bug2"], columns=ids
    )
    taxonomy = data.import_bytes(
        pid,
        "taxonomy.tsv",
        matrix.to_csv(sep="\t", index_label="feature").encode(),
        ImportOptions(kind="taxonomy", unit="counts"),
    )
    matrix.columns = [s + "_combined" for s in ids]
    matrix.index = ["PWY1|g__A.s__A", "PWY2|g__B.s__B"]
    functional = data.import_bytes(
        pid,
        "pathways.tsv",
        matrix.to_csv(sep="\t", index_label="feature").encode(),
        ImportOptions(kind="functional", unit="other"),
    )
    recipe = Preparation(
        op="quantile_group",
        dataset_id=metadata["id"],
        column="Calcium",
        output="Ca_group",
        low_label="low",
        high_label="high",
    )
    return pid, [metadata, taxonomy, functional], recipe


def test_align_before_quantiles_and_filtering(aligned_inputs):
    pid, datasets, recipe = aligned_inputs
    prepared = prepare(datasets, [recipe])
    assert len(prepared.frame) == 12
    assert prepared.operations[0]["before"] == 24
    assert prepared.operations[0]["low_threshold"] == 5.75
    assert prepared.operations[0]["high_threshold"] == 17.25
    assert prepared.operations[0]["counts"] == {"low": 6, "high": 6}
    assert prepared.membership.loc["F9999", "status"] == "未匹配丰度样本"
    assert sum(row["changed"] for row in prepared.alignment) == 48
    assert data.load_frame(datasets[0]).index[0] == "F1000-L"
    assert data.load_frame(datasets[2]).columns[0] == "F1000_combined"
    snap = agent.snapshot(pid, study={"independent": True})
    ctx = Context(pid, db.uid(), "s1", snap, SkillParams(preparation=[recipe]).model_dump())
    for kind, stratified in [("taxonomy", False), ("functional", True)]:
        matrix = ctx.matrix(kind, stratified=stratified)
        assert set(matrix.index) == set(prepared.frame.index)
        assert ctx.groups(matrix.index, required=True).value_counts().to_dict() == {
            "low": 6,
            "high": 6,
        }
    result = execute(ctx, "prepare_cohort")
    assert result["metrics"]["sample_alignment"] == prepared.alignment
    comparison = execute(ctx, "differential")
    assert comparison["metrics"]["group_counts"] == {"low": 6, "high": 6}
    excluded = prepare(datasets, [recipe], {"excluded_samples": ["F1000_combined"]})
    assert "F1000" not in excluded.frame.index
    assert excluded.membership.loc["F1000", "status"] == "用户排除"


def test_reviewer_receives_real_counts_and_cohort(aligned_inputs, monkeypatch):
    _, datasets, recipe = aligned_inputs
    plan = AnalysisPlan(
        objective="按钙上下四分位分组",
        summary="高低钙比较",
        steps=[{"id": "s1", "skill": "prepare_cohort", "parameters": {"preparation": [recipe]}}],
    )
    captured = {}

    def model(messages, **kwargs):
        captured.update(json.loads(messages[-1]["content"]))
        return {"approved": True}

    monkeypatch.setattr(agent, "model_json", model)
    adaptive.review_design(plan, plan.objective, datasets)
    assert captured["preparation_preview"][0]["included"] == 12
    assert captured["inputs"][1]["sample_count"] == 24
    pair = next(
        row
        for row in captured["sample_alignment"]["alignments"]
        if row["left"] == "taxonomy.tsv" or row["right"] == "taxonomy.tsv"
    )
    assert pair["usable"] and pair["normalized_overlap"] == 24


def test_isolated_program_receives_same_prepared_samples(aligned_inputs, tmp_path, monkeypatch):
    _, datasets, recipe = aligned_inputs
    prepared = prepare(datasets, [recipe])
    metadata, taxonomy, functional = datasets
    code = f"""meta = tables[{metadata["id"]!r}]
tax = tables[{taxonomy["id"]!r}]
func = tables[{functional["id"]!r}]
check('r1', len(meta) == 12 and set(tax.columns) == set(meta.index) and set(func.columns) == set(meta.index), 'three inputs use the same 12 samples')
emit_table(meta[['Calcium', 'Ca_group']], 'cohort')
finish('aligned cohort', metrics={{'samples': len(meta)}})
"""
    program = AnalysisProgram(
        method="核对三表的高低钙队列",
        inputs=[d["id"] for d in datasets],
        requirements=[{"id": "r1", "description": "三表均为同一12人"}],
        outputs=[
            {
                "name": "cohort",
                "kind": "table",
                "title": "队列",
                "columns": ["Calcium", "Ca_group"],
                "min_rows": 12,
            }
        ],
        code=code,
    )

    def inspect_inputs(*args, **kwargs):
        frames = {
            d["id"]: pd.read_json(tmp_path / "job" / (d["id"] + ".json"), orient="split")
            for d in datasets
        }
        meta = frames[metadata["id"]]
        assert len(meta) == 12
        assert set(frames[taxonomy["id"]].columns) == set(meta.index)
        assert set(frames[functional["id"]].columns) == set(meta.index)
        assert meta.Ca_group.value_counts().to_dict() == {"low": 6, "high": 6}
        raise RuntimeError("isolated inputs verified")

    monkeypatch.setattr(adaptive, "available", lambda: True)
    monkeypatch.setattr(adaptive.subprocess, "run", inspect_inputs)
    with pytest.raises(RuntimeError, match="isolated inputs verified"):
        adaptive.run_isolated(
            program, datasets, tmp_path / "job", prepared=prepared, preparation=[recipe]
        )
    audit = json.loads((tmp_path / "job" / "sample_alignment.json").read_text())
    assert sum(row["changed"] for row in audit) == 48
