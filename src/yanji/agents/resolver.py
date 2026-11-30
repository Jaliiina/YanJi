"""Resolver agent: settle unique or policy-safe blockers without user cards."""

from __future__ import annotations

from ..clarify import _PARAM_LABELS, _numeric, _ordered, _profiles, _ungrouped
from ..contracts import SkillParams
from ..data import Blocker
from .roles import AUTO_CODES


def _usable_group_columns(profiles, metadata):
    if not metadata:
        return []
    return [
        info
        for info in profiles
        if info["dataset_id"] == metadata["id"]
        and 2 <= info["nunique"] <= 12
        and not _numeric(info)
    ]


def _apply_step_param(plan, steps, name, value):
    targets = steps or [step.id for step in plan.steps if step.skill != "report"]
    for step in plan.steps:
        if step.id not in targets:
            continue
        data = step.parameters.model_dump()
        data[name] = value
        step.parameters = SkillParams.model_validate(data)


def try_auto_resolve(plan, issues, datasets, study, accepted=None):
    """Mutate plan/study/accepted for blockers that have a unique safe answer.

    Returns (remaining_issues, study, accepted, notes).
    """
    accepted = list(accepted or [])
    study = dict(study or {})
    notes = []
    remaining = []
    profiles = _profiles(datasets)
    metadata = next((d for d in datasets if d["data_type"] == "metadata"), None)
    by_id = {d["id"]: d for d in datasets}
    steps = {step.id: step for step in plan.steps}

    for issue in issues:
        if not isinstance(issue, Blocker) or issue.code not in AUTO_CODES:
            remaining.append(issue)
            continue
        code, data = issue.code, issue.data
        first = steps.get((data.get("steps") or [None])[0])
        resolved = False

        if code == "group_column_missing":
            usable = _usable_group_columns(profiles, metadata)
            if len(usable) == 1:
                study["group_column"] = usable[0]["name"]
                notes.append(f"自动选用分组列「{usable[0]['name']}」。")
                resolved = True

        elif code == "groups_unselected":
            values = list((data.get("values") or {}).keys())
            selected = first and (
                first.parameters.group_values
                or first.parameters.group_a
                or first.parameters.group_b
            )
            if len(values) == 2 and first and not selected:
                params = first.parameters.model_dump()
                params["group_values"] = values
                params["group_a"], params["group_b"] = values[0], values[1]
                first.parameters = SkillParams.model_validate(params)
                notes.append(f"自动比较两组：{' vs '.join(values)}。")
                resolved = True

        elif code == "table_missing":
            # Only fill when the step did not already name a table. An explicit but
            # invalid/foreign id must stay visible so the user can correct it.
            current = first.parameters.dataset_id if first else None
            tables = [d for d in datasets if d["data_type"] in {"table", "metadata"}]
            if not current and len(tables) == 1 and first:
                _apply_step_param(plan, data.get("steps"), "dataset_id", tables[0]["id"])
                notes.append(f"自动选用表格「{tables[0]['filename']}」。")
                resolved = True

        elif code in {"variable_missing", "variable_unusable"}:
            table_id = data.get("dataset_id") or (first.parameters.dataset_id if first else None)
            if not table_id and metadata:
                table_id = metadata["id"]
            current = first.parameters.variable if first else None
            usable = [
                info
                for info in profiles
                if (not table_id or info["dataset_id"] == table_id)
                and _numeric(info)
                and info["name"] != current
            ]
            if not usable and metadata:
                usable = [
                    info
                    for info in profiles
                    if info["dataset_id"] == metadata["id"]
                    and _numeric(info)
                    and info["name"] != current
                ]
            if len(usable) == 1 and first and not current:
                _apply_step_param(plan, data.get("steps"), "variable", usable[0]["name"])
                notes.append(f"自动选用数值指标「{usable[0]['name']}」。")
                resolved = True

        elif code in {"group_by_missing", "group_by_invalid"}:
            table_id = data.get("dataset_id") or (first.parameters.dataset_id if first else None)
            if not table_id and metadata:
                table_id = metadata["id"]
            usable = [
                info
                for info in profiles
                if (not table_id or info["dataset_id"] == table_id)
                and not _numeric(info)
                and info.get("role") not in {"identifier", "subject", "time"}
            ]
            if len(usable) == 1 and first and not first.parameters.group_by:
                _apply_step_param(plan, data.get("steps"), "group_by", usable[0]["name"])
                notes.append(f"自动选用分组字段「{usable[0]['name']}」。")
                resolved = True

        elif code == "samples_ungrouped":
            source = by_id.get(data.get("dataset_id"))
            if source is not None and metadata is not None and study.get("group_column"):
                missing = _ungrouped(source, metadata, study)
                excluded = list(dict.fromkeys([*(study.get("excluded_samples") or []), *missing]))
                study["excluded_samples"] = excluded
                notes.append(f"自动排除 {len(missing)} 个无组别样本。")
                resolved = True

        elif code in {"columns_invalid", "not_continuous", "columns_unusable"} and first:
            columns = [info for info in profiles if info["dataset_id"] == data.get("dataset_id")]
            taken = {
                getattr(first.parameters, name)
                for name in _PARAM_LABELS
                if name not in data.get("params", [])
            }
            patch = first.parameters.model_dump()
            ok = True
            for name in data.get("params", []) or []:
                if patch.get(name):
                    ok = False
                    break
                usable = [
                    info
                    for info in columns
                    if info["name"] not in taken
                    and (
                        first.skill == "sankey"
                        and name != "weight"
                        or _numeric(info)
                        or (first.skill == "table_correlation" and _ordered(info))
                    )
                ]
                if len(usable) != 1:
                    ok = False
                    break
                patch[name] = usable[0]["name"]
                taken.add(usable[0]["name"])
                notes.append(f"自动选用{_PARAM_LABELS.get(name, name)}「{usable[0]['name']}」。")
            if ok and data.get("params"):
                first.parameters = SkillParams.model_validate(patch)
                resolved = True

        elif code == "fields_invalid":
            items = [
                info["name"] for info in profiles if info["dataset_id"] == data.get("dataset_id")
            ]
            if len(items) == 1 and first and not first.parameters.fields:
                _apply_step_param(plan, data.get("steps"), "fields", items)
                notes.append(f"自动选用字段「{items[0]}」。")
                resolved = True

        if not resolved:
            remaining.append(issue)

    return remaining, study, accepted, notes
