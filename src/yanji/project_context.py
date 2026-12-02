"""Project-specific schema and readiness, without exposing individual clinical records."""

import hashlib
from functools import lru_cache

import numpy as np
import pandas as pd

from .data import active, load_frame, mapping_suggestions


@lru_cache(maxsize=1)
def example_hashes():
    from .examples import frames, raw

    tax, metadata, functional = frames()
    return {
        hashlib.sha256(raw(f, index)).hexdigest()
        for f, index in [(tax, True), (metadata, False), (functional, True)]
    }


def describe(project_id, datasets=None):
    datasets = datasets if datasets is not None else active(project_id)
    fields = []
    matched_metadata = 0
    metadata = next((d for d in datasets if d["data_type"] == "metadata"), None)
    reference = next((d for d in datasets if d["data_type"] == "taxonomy"), None)
    if reference is None:
        reference = next((d for d in datasets if d["data_type"] == "functional"), None)
    if metadata:
        from .understanding import describe as field_profile

        meanings = {f["name"]: f for f in field_profile(metadata)["fields"]}
        frame = load_frame(metadata)
        if reference:
            from .sample_alignment import align_join_indices

            frame, reference_frame, _ = align_join_indices(
                frame, pd.DataFrame(index=reference["samples"])
            )
            frame = frame.loc[frame.index.intersection(reference_frame.index)]
            matched_metadata = len(frame)
        for name in frame:
            text = frame[name].astype(str).str.strip().replace("", np.nan)
            numeric = pd.to_numeric(text, errors="coerce").replace([np.inf, -np.inf], np.nan)
            fields.append(
                {
                    "name": name,
                    "numeric_count": int(numeric.notna().sum()),
                    "missing_count": int(text.isna().sum()),
                    "unique_count": int(text.nunique()),
                    "continuous": meanings[name]["role"]
                    not in {"categorical", "ordinal", "identifier", "subject", "time"}
                    and bool(numeric.notna().sum() >= 5 and numeric.nunique() >= 3),
                }
                | {
                    k: meanings[name][k]
                    for k in ("meaning", "unit", "encoding", "role", "confirmed")
                }
            )
    return {
        "fields": fields,
        "contains_example_data": any(d["source_sha256"] in example_hashes() for d in datasets),
        "datasets": [
            _dataset_profile(project_id, d) for d in datasets
        ],
        "reference_samples": len(reference["samples"]) if reference else 0,
        "matched_metadata": matched_metadata,
        "file_links": _file_links(datasets, matched_metadata, reference),
    }


def _dataset_profile(project_id, dataset):
    from .understanding import describe as field_profile

    profile = {
        "id": dataset["id"],
        "filename": dataset["filename"],
        "type": dataset["data_type"],
        "revision": dataset["revision"],
        "samples": len(dataset["samples"]),
        "features": dataset["features"],
        "mapping_required": mapping_suggestions(project_id, dataset)["needs_confirmation"],
        "description": dataset.get("understanding", {}).get("description", ""),
        "fields": [],
        "relations": [],
    }
    if dataset["data_type"] in {"table", "metadata"}:
        understood = field_profile(dataset)
        profile["fields"] = understood["fields"]
        profile["relations"] = understood.get("relations", [])
    elif dataset["data_type"] == "taxonomy":
        profile["relations"] = [
            {
                "kind": "feature_matrix",
                "description": "分类学丰度矩阵：行为特征、列为样本（或相反方向以登记信息为准）。",
                "confidence": "structural",
            }
        ]
    elif dataset["data_type"] == "functional":
        profile["relations"] = [
            {
                "kind": "feature_matrix",
                "description": "功能/通路丰度矩阵，可与样本信息按样本标识对齐。",
                "confidence": "structural",
            }
        ]
    return profile


def _file_links(datasets, matched_metadata, reference):
    links = []
    if reference and matched_metadata:
        meta = next((d for d in datasets if d["data_type"] == "metadata"), None)
        if meta:
            links.append(
                {
                    "left": meta["id"],
                    "right": reference["id"],
                    "via": "sample_index",
                    "matched_samples": matched_metadata,
                    "note": "样本信息与组学矩阵可通过样本标识一对一对齐。",
                }
            )
    tables = [d for d in datasets if d["data_type"] in {"table", "metadata"}]
    if len(tables) > 1:
        links.append(
            {
                "kind": "multiple_tables",
                "dataset_ids": [d["id"] for d in tables],
                "note": "存在多份表格；跨表分析前需明确主键与用途，不可默认拼接。",
            }
        )
    return links
