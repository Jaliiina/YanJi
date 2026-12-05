"""Shared one-to-one sample alignment for cohort preparation and execution."""

import re

from .data import SAMPLE_COLUMNS, DataError, load_frame, sample_key

SAMPLE_KEY_RULE = "保留开头的 F 加数字作为样本主键；否则去掉末尾的 _combined 或 _Abundance。"


def _id_groups(values):
    """Map a sample key to the distinct raw labels that produce it. Repeated rows do not count as collisions."""
    groups = {}
    for raw in values:
        text = str(raw).strip()
        if not text or text.lower() == "nan":
            continue
        groups.setdefault(sample_key(text), set()).add(text)
    return groups


def align_id_sets(named):
    """Pair identifier columns. A usable pair differs as text but matches 1:1 after sample_key."""
    items = [(name, _id_groups(values)) for name, values in named.items() if values]
    alignments = []
    for index, (left_name, left) in enumerate(items):
        for right_name, right in items[index + 1 :]:
            exact_left = {raw for raws in left.values() for raw in raws}
            exact_right = {raw for raws in right.values() for raw in raws}
            exact = exact_left & exact_right
            shared = set(left) & set(right)
            unique = all(len(raws) == 1 for raws in (*left.values(), *right.values()))
            examples = []
            for key in sorted(shared):
                left_raw, right_raw = next(iter(left[key])), next(iter(right[key]))
                if left_raw != right_raw:
                    examples.append({"left": left_raw, "right": right_raw, "key": key})
                if len(examples) == 4:
                    break
            usable = (
                unique and len(shared) > len(exact) and len(shared) == min(len(left), len(right))
            )
            alignments.append(
                {
                    "left": left_name,
                    "right": right_name,
                    "exact_overlap": len(exact),
                    "left_only_exact": len(exact_left - exact_right),
                    "right_only_exact": len(exact_right - exact_left),
                    "normalized_overlap": len(shared),
                    "normalized_unique": unique,
                    "rule": SAMPLE_KEY_RULE,
                    "usable": usable,
                    "normalize": "sample_key" if usable else None,
                    "examples": examples,
                }
            )
    return alignments


def _table_identifiers(dataset):
    frame = load_frame(dataset)
    kind = dataset.get("data_type")
    if kind in {"taxonomy", "functional"}:
        return [str(column) for column in frame.columns], "columns", frame
    if kind in {"metadata", "table"}:
        return [str(item) for item in frame.index], "index", frame
    return [], None, frame


def join_contracts(datasets):
    """Machine-readable one-to-one join advice the planner must copy, not invent."""
    tables = []
    named = {}
    by_label = {}
    for dataset in datasets:
        identifiers, where, frame = _table_identifiers(dataset)
        if not where:
            continue
        label = dataset.get("filename") or dataset["id"]
        named[label] = identifiers
        by_label[label] = {
            "id": dataset["id"],
            "filename": label,
            "data_type": dataset.get("data_type"),
            "where": where,
            "index_name": _index_label(frame, dataset),
            "sample_count": len(identifiers),
            "sample_examples": identifiers[:6],
        }
        tables.append(by_label[label])
    contracts = []
    for row in align_id_sets(named):
        left, right = by_label[row["left"]], by_label[row["right"]]
        matrix = {left["data_type"], right["data_type"]} & {"taxonomy", "functional"}
        table_like = {left["data_type"], right["data_type"]} <= {"metadata", "table"}
        contracts.append(
            {
                **row,
                "left_id": left["id"],
                "right_id": right["id"],
                "left_where": left["where"],
                "right_where": right["where"],
                "left_index_name": left["index_name"],
                "right_index_name": right["index_name"],
                "left_key": None,
                "right_key": None,
                "skill": "join_tables" if table_like and not matrix else "custom_analysis",
                "instruction": (
                    "usable 为 true：两侧按 rule 规范化后一对一对齐；"
                    "join_tables 的 left_key/right_key 必须为 null（用登记索引），"
                    "禁止编造 sample_id；丰度/功能矩阵用 custom_analysis，"
                    "对列名与样本索引按同一 rule 对齐并保留映射审计。"
                    if row["usable"]
                    else "usable 为 false：不能模糊合并不同对象。"
                ),
            }
        )
    return {"tables": tables, "alignments": contracts, "rule": SAMPLE_KEY_RULE}


def unique_sample_binding(datasets):
    """Bind the only metadata index to the only matrix when sample ids match exactly."""
    metas = [d for d in datasets if d.get("data_type") == "metadata"]
    matrices = [d for d in datasets if d.get("data_type") in {"taxonomy", "functional"}]
    if len(metas) != 1 or len(matrices) != 1:
        return {
            "exact": False,
            "reason": "多份同类表或缺少可对齐的样本表与矩阵时，不能自动挑选。",
        }
    meta_ids, _, meta_frame = _table_identifiers(metas[0])
    matrix_ids, _, _ = _table_identifiers(matrices[0])
    matched = set(meta_ids) & set(matrix_ids)
    return {
        "exact": set(meta_ids) == set(matrix_ids) and len(meta_ids) == len(set(meta_ids)),
        "metadata_id": metas[0]["id"],
        "matrix_id": matrices[0]["id"],
        "identifier": "index",
        "index_name": meta_frame.index.name,
        "matched": len(matched),
        "metadata_only": len(set(meta_ids) - set(matrix_ids)),
        "matrix_only": len(set(matrix_ids) - set(meta_ids)),
        "duplicate_metadata_ids": len(meta_ids) != len(set(meta_ids)),
    }


def apply_unique_bindings(plan, datasets):
    """Fill the single exact metadata/matrix link. Never guess among several candidates."""
    binding = unique_sample_binding(datasets)
    if not binding.get("exact"):
        return binding
    from .skills.registry import CATALOG

    matrix_needs = {
        "taxa_numeric",
        "functional_numeric",
        "taxonomy",
        "groups",
        "functional_total",
        "functional_groups",
        "functional_stratified",
    }
    meta_needs = matrix_needs | {"metadata_numeric", "metadata"}
    for step in plan.steps:
        requirement = CATALOG[step.skill].requires
        if requirement in meta_needs and not step.parameters.metadata_id:
            step.parameters.metadata_id = binding["metadata_id"]
        if requirement in matrix_needs and not step.parameters.dataset_id:
            step.parameters.dataset_id = binding["matrix_id"]
    return binding


def _index_label(frame, dataset=None):
    if frame.index.name is not None:
        return str(frame.index.name)
    label = (dataset or {}).get("identifier_column")
    return str(label) if label else None


def resolve_join_key(frame, dataset, key):
    """Return a real join key or None to use the registered index.

    Invented names like sample_id are cleared when the table already carries a
    unique sample index. Ordinary tables with auto row numbers still need a real
    column.
    """
    if not key:
        return None
    if key in frame.columns:
        return key
    index_name = _index_label(frame, dataset)
    if key == index_name:
        return None
    kind = dataset.get("data_type")
    if kind == "metadata" or (kind == "table" and index_name and index_name != "行号"):
        return None
    hint = f"「{index_name}」" if index_name else ""
    raise DataError(
        f"连接字段「{key}」不存在于 {dataset.get('filename') or dataset['id']}。"
        f"请填写真实列名，或省略以使用索引{hint}。"
    )


def _known_identifiers(datasets):
    names = set()
    for dataset in datasets:
        frame = load_frame(dataset)
        names.update(str(column) for column in frame.columns)
        if frame.index.name is not None:
            names.add(str(frame.index.name))
    return names


def assert_no_invented_join_keys(plan, datasets):
    """Reject custom programs that invent sample_id when no such column exists."""
    known = {name.lower() for name in _known_identifiers(datasets)}
    if "sample_id" in known or "sampleid" in known:
        return
    pattern = re.compile(
        r"left_key\s*[=:]\s*['\"]?sample_id|right_key\s*[=:]\s*['\"]?sample_id|"
        r"按\s*sample_id\s*(?:连接|合并|对齐)|连接键[^。；\n]{0,20}sample_id",
        re.I,
    )
    contracts = join_contracts(datasets)
    usable = next((row for row in contracts["alignments"] if row["usable"]), None)
    for step in plan.steps:
        if step.skill != "custom_analysis" or not step.program:
            continue
        text = (
            step.program.method
            + " "
            + " ".join(item.description for item in step.program.requirements)
        )
        if not pattern.search(text):
            continue
        hint = (
            usable["instruction"]
            if usable
            else "请使用各表登记索引或真实列名，并按 sample_alignment.rule 规范化。"
        )
        raise ValueError(
            f"步骤 {step.id} 使用了不存在的连接键 sample_id。"
            f"样本标识在登记索引上（索引名可能是序号等）。{hint}"
        )


def sanitize_join_plan(plan, datasets):
    """Rewrite hallucinated join keys using real columns and alignment contracts."""
    by_id = {d["id"]: d for d in datasets}
    for step in plan.steps:
        if step.skill != "join_tables":
            continue
        params = step.parameters
        left = by_id.get(params.dataset_id)
        right = by_id.get(params.right_dataset_id)
        if not left or not right:
            continue
        for side in (left, right):
            if side.get("data_type") in {"taxonomy", "functional"}:
                raise ValueError(
                    "join_tables 只能连接样本表或普通表；"
                    "丰度/功能矩阵请改用 custom_analysis，"
                    "并按 sample_alignment.rule 对齐列名与样本索引。"
                )
        left_frame, right_frame = load_frame(left), load_frame(right)
        params.left_key = resolve_join_key(left_frame, left, params.left_key)
        params.right_key = resolve_join_key(right_frame, right, params.right_key)
    assert_no_invented_join_keys(plan, datasets)
    return plan


def align_join_indices(left, right):
    """Normalize both indices with sample_key when that yields a usable 1:1 match."""
    named = {
        "left": [str(item) for item in left.index],
        "right": [str(item) for item in right.index],
    }
    pairs = align_id_sets(named)
    if not pairs or not pairs[0]["usable"]:
        return left, right, None
    left = left.copy()
    right = right.copy()
    left.index = left.index.map(lambda value: sample_key(str(value).strip()))
    right.index = right.index.map(lambda value: sample_key(str(value).strip()))
    if not left.index.is_unique or not right.index.is_unique:
        raise DataError("按样本主键规范化后标识不再唯一，不能一对一连接。")
    return (
        left,
        right,
        {
            "rule": SAMPLE_KEY_RULE,
            "normalized_overlap": pairs[0]["normalized_overlap"],
            "examples": pairs[0]["examples"],
        },
    )


def harmonize_job_frames(table_frames, table_types, upstream_frames):
    """Rewrite sample identifiers to the shared key when the match is one-to-one.

    Exact matches are left unchanged. A collision on one side blocks rewriting.
    """
    id_names = {name.lower() for name in SAMPLE_COLUMNS}
    named, writers = {}, {}

    def remember(label, values, write):
        if not values:
            return
        named[label] = values
        writers[label] = write

    for identity, frame in table_frames:
        kind = table_types.get(identity)
        if kind in {"taxonomy", "functional"}:
            values = [str(column) for column in frame.columns]

            def write_columns(new, frame=frame):
                frame.columns = new

            remember(f"table:{identity}:columns", values, write_columns)
        elif kind in {"metadata", "table"}:
            values = [str(item) for item in frame.index]

            def write_index(new, frame=frame):
                name = frame.index.name
                frame.index = new
                frame.index.name = name

            remember(f"table:{identity}:index", values, write_index)
    for alias, frame in upstream_frames.items():
        for column in list(frame.columns):
            if str(column).strip().lower() not in id_names:
                continue
            values = [str(value) for value in frame[column].tolist()]
            remember(
                f"{alias}.{column}",
                values,
                lambda new, frame=frame, column=column: frame.__setitem__(column, new),
            )
    usable = set()
    for row in align_id_sets(named):
        if row["usable"]:
            usable.add(row["left"])
            usable.add(row["right"])
    audit = []
    for label in sorted(usable):
        old = named[label]
        new = [sample_key(value.strip()) for value in old]
        writers[label](new)
        changed = {before: after for before, after in zip(old, new) if before != after}
        audit.append(
            {
                "label": label,
                "changed": len(changed),
                "mapping": changed,
                "examples": [
                    {"from": before, "to": after} for before, after in list(changed.items())[:6]
                ],
            }
        )
    return audit


def load_analysis_frames(datasets):
    """Return aligned copies and a mapping audit without modifying imported versions."""
    frames = {d["id"]: load_frame(d).copy() for d in datasets}
    audit = harmonize_job_frames(
        list(frames.items()), {d["id"]: d["data_type"] for d in datasets}, {}
    )
    return frames, audit
