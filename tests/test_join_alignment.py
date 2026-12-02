"""Join-key sanitization and sample_key-aware table merges."""

import numpy as np
import pandas as pd
import pytest

from yanji import agent, data, db
from yanji.contracts import AnalysisPlan, ImportOptions, SkillParams
from yanji.sample_alignment import (
    align_join_indices,
    join_contracts,
    resolve_join_key,
    sanitize_join_plan,
)
from yanji.skills.analysis import execute
from yanji.skills.context import Context


@pytest.fixture
def suffix_pair(project):
    pid = project["id"]
    ids = [f"F{i}" for i in range(1000, 1010)]
    meta = pd.DataFrame({"序号": ids, "年龄": list(range(20, 30))})
    metadata = data.import_bytes(
        pid,
        "meta.xlsx",
        _xlsx(meta),
        ImportOptions(kind="metadata", id_column="序号"),
    )
    right = pd.DataFrame({"sample_id": [f"{s}_combined" for s in ids], "score": list(range(10))})
    second = data.import_bytes(
        pid,
        "scores.tsv",
        right.to_csv(sep="\t", index=False).encode(),
        ImportOptions(kind="metadata"),
    )
    functional = data.import_bytes(
        pid,
        "pathabundance_relab_stratified.tsv",
        pd.DataFrame(
            np.arange(20).reshape(2, 10),
            index=["PWY1", "PWY2"],
            columns=[f"{s}_combined" for s in ids],
        )
        .to_csv(sep="\t", index_label="feature")
        .encode(),
        ImportOptions(kind="functional", unit="other"),
    )
    return pid, metadata, second, functional


def _xlsx(frame):
    import io

    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(list(frame.columns))
    for row in frame.itertuples(index=False):
        sheet.append(list(row))
    raw = io.BytesIO()
    book.save(raw)
    return raw.getvalue()


def test_join_contracts_expose_usable_suffix_rule(suffix_pair):
    _, metadata, second, functional = suffix_pair
    audit = join_contracts([metadata, second, functional])
    usable = [row for row in audit["alignments"] if row["usable"]]
    assert usable
    assert all(row["left_key"] is None and row["right_key"] is None for row in usable)
    assert any(row["skill"] == "custom_analysis" for row in usable)
    pair = next(
        row for row in usable if {row["left_id"], row["right_id"]} == {metadata["id"], second["id"]}
    )
    assert pair["skill"] == "join_tables"
    assert "sample_id" in pair["instruction"]


def test_sanitize_clears_hallucinated_sample_id(suffix_pair):
    _, metadata, second, _ = suffix_pair
    plan = AnalysisPlan.model_validate(
        {
            "objective": "合并",
            "summary": "合并两表",
            "steps": [
                {
                    "id": "s1",
                    "skill": "join_tables",
                    "parameters": {
                        "dataset_id": metadata["id"],
                        "right_dataset_id": second["id"],
                        "left_key": "sample_id",
                        "right_key": "sample_id",
                    },
                }
            ],
        }
    )
    sanitize_join_plan(plan, [metadata, second])
    assert plan.steps[0].parameters.left_key is None
    assert plan.steps[0].parameters.right_key is None


def test_sanitize_rejects_functional_join_tables(suffix_pair):
    _, metadata, _, functional = suffix_pair
    plan = AnalysisPlan.model_validate(
        {
            "objective": "合并通路",
            "summary": "错误连接",
            "steps": [
                {
                    "id": "s1",
                    "skill": "join_tables",
                    "parameters": {
                        "dataset_id": metadata["id"],
                        "right_dataset_id": functional["id"],
                        "left_key": "sample_id",
                    },
                }
            ],
        }
    )
    with pytest.raises(ValueError, match="custom_analysis"):
        sanitize_join_plan(plan, [metadata, functional])


def test_sanitize_rejects_invented_key_in_custom_method(suffix_pair):
    _, metadata, _, functional = suffix_pair
    plan = AnalysisPlan.model_validate(
        {
            "objective": "年龄最大样本通路 top5",
            "summary": "找最年长者通路",
            "steps": [
                {
                    "id": "s1",
                    "skill": "custom_analysis",
                    "parameters": {},
                    "program": {
                        "method": "用 left_key='sample_id' 连接元数据与通路表后取年龄最大样本 top5",
                        "inputs": [metadata["id"], functional["id"]],
                        "requirements": [
                            {
                                "id": "r1",
                                "description": "按 sample_id 连接后输出 top5 通路",
                            }
                        ],
                        "outputs": [
                            {
                                "name": "top_pathways",
                                "kind": "table",
                                "title": "通路",
                                "columns": ["abundance"],
                                "min_rows": 1,
                            }
                        ],
                    },
                }
            ],
        }
    )
    with pytest.raises(ValueError, match="不存在的连接键 sample_id"):
        sanitize_join_plan(plan, [metadata, functional])


def test_join_tables_normalizes_combined_suffix(suffix_pair):
    pid, metadata, second, _ = suffix_pair
    assert data.load_frame(metadata).index.name == "序号"
    snap = agent.snapshot(
        pid,
        dataset_ids=[metadata["id"], second["id"]],
        study={"independent": True},
    )
    ctx = Context(
        pid,
        db.uid(),
        "s1",
        snap,
        SkillParams(
            dataset_id=metadata["id"],
            right_dataset_id=second["id"],
            left_key="sample_id",
            right_key=None,
        ).model_dump(),
    )
    result = execute(ctx, "join_tables")
    assert result["status"] == "success", result.get("summary")
    assert result["metrics"]["matched"] == 10
    assert result["metrics"]["sample_key_aligned"] is True


def test_resolve_join_key_clears_index_aliases(suffix_pair):
    _, metadata, second, _ = suffix_pair
    meta = data.load_frame(metadata)
    assert meta.index.name == "序号"
    assert resolve_join_key(meta, metadata, "sample_id") is None
    assert resolve_join_key(meta, metadata, "序号") is None
    other = data.load_frame(second)
    # sample_id was promoted to the registered index on import.
    assert other.index.name == "sample_id"
    assert resolve_join_key(other, second, "sample_id") is None
    table = pd.DataFrame({"code": ["A", "B"], "value": [1, 2]})
    fake = {
        "id": "t1",
        "filename": "plain.tsv",
        "data_type": "table",
    }
    table.index = pd.Index(["1", "2"], name="行号")
    assert resolve_join_key(table, fake, "code") == "code"
    with pytest.raises(data.DataError, match="不存在"):
        resolve_join_key(table, fake, "sample_id")


def test_align_join_indices_rewrites_suffix():
    left = pd.DataFrame({"age": [1, 2]}, index=pd.Index(["F1", "F2"], name="序号"))
    right = pd.DataFrame(
        {"score": [3, 4]}, index=pd.Index(["F1_combined", "F2_combined"], name="sample_id")
    )
    left2, right2, audit = align_join_indices(left, right)
    assert list(left2.index) == ["F1", "F2"]
    assert list(right2.index) == ["F1", "F2"]
    assert audit["normalized_overlap"] == 2
