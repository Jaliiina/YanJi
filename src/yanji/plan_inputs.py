"""Rebind plan inputs after explicit sample mapping, without accepting changed data."""

from copy import deepcopy

from . import db
from .data import DataError, load_frame, materials


def rebind_plan_inputs(plan, replacements):
    """Replace structured dataset references only; prose and output aliases stay intact."""
    updated = deepcopy(plan)
    dataset_fields = {
        "dataset_id",
        "metadata_id",
        "outcome_dataset_id",
        "right_dataset_id",
        "left_dataset_id",
        "left_id",
        "right_id",
    }

    def parameters(value):
        if isinstance(value, list):
            return [parameters(item) for item in value]
        if not isinstance(value, dict):
            return value
        return {
            key: replacements.get(item, item)
            if key in dataset_fields and isinstance(item, str)
            else parameters(item)
            for key, item in value.items()
        }

    if updated.get("dataset_ids") is not None:
        updated["dataset_ids"] = [replacements.get(i, i) for i in updated["dataset_ids"]]
    updated["request_parameters"] = parameters(updated.get("request_parameters") or {})
    for step in updated.get("steps", []):
        step["parameters"] = parameters(step.get("parameters") or {})
        if step.get("program"):
            step["program"]["inputs"] = [
                replacements.get(i, i) for i in step["program"].get("inputs", [])
            ]
            # Generated code may embed IDs, sample names or prior cohort assumptions.
            # Rebuild and re-review it using the newly confirmed inputs.
            step["program"]["code"] = ""
    for card in updated.get("clarifications", []):
        if card.get("dataset_id") in replacements:
            card["dataset_id"] = replacements[card["dataset_id"]]
        for option in card.get("options", []):
            if option.get("dataset_id") in replacements:
                option["dataset_id"] = replacements[option["dataset_id"]]
    return updated


def resume_sample_mapping(project_id, plan, answers):
    """Recover a prior partially completed submission only if its exact mapping exists.

    A dataset from the same upload is insufficient: require ancestry, mapping-only
    transformations and equality of every value after applying these very answers.
    """
    selected = plan.get("dataset_ids")
    if selected is None:
        selected = list((plan.get("snapshot") or {}).get("datasets", {}).values())
    current = materials(project_id)
    available = {d["id"] for d in current}
    stale = [identifier for identifier in selected if identifier not in available]
    if not stale:
        return plan, {}
    cards = {card["id"]: card for card in plan.get("clarifications", [])}
    intended, completed = {}, {}
    for answer in answers:
        card = cards.get(answer.id, {})
        if card.get("kind") != "samples" or card.get("code") == "samples_ungrouped":
            continue
        mapping = {target: sample for sample, target in answer.mapping.items() if target}
        if len(mapping) != len([target for target in answer.mapping.values() if target]):
            raise DataError("每个样本只能对应样本信息里一条还没有被使用的记录。")
        if mapping:
            allowed = {item["value"] for item in card.get("items", [])}
            if allowed and not set(mapping.values()).issubset(allowed):
                raise DataError("样本对应关系与原方案不一致，请重新选择文件并生成方案。")
            if any(
                target in intended and intended[target] != sample
                for target, sample in mapping.items()
            ):
                raise DataError("同一条样本信息不能对应多个样本。")
            intended.update(mapping)
            completed[answer.id] = {
                sample: target for sample, target in answer.mapping.items() if target
            }
    if not intended:
        raise DataError("本次分析的文件已变化，请重新选择项目文件。")
    replacements = {}
    for identifier in stale:
        old = db.get(identifier, "dataset")
        if old["project_id"] != project_id or old["data_type"] != "metadata":
            raise DataError("本次分析的文件已变化，请重新选择项目文件。")
        old_frame = load_frame(old)
        if not set(intended).issubset(set(map(str, old_frame.index))):
            raise DataError("样本对应关系与原方案不一致，请重新选择文件并生成方案。")
        expected = old_frame.rename(index=intended)
        matches = []
        for candidate in current:
            if (
                candidate["data_type"] != old["data_type"]
                or candidate.get("source_id") != old.get("source_id")
                or candidate.get("source_sha256") != old.get("source_sha256")
            ):
                continue
            child, seen = candidate, set()
            while (
                child["id"] != identifier
                and child.get("parent_version")
                and child["id"] not in seen
            ):
                seen.add(child["id"])
                parent = db.get(child["parent_version"], "dataset")
                previous = parent.get("transformations", [])
                transforms = child.get("transformations", [])
                if (
                    parent["project_id"] != project_id
                    or transforms[: len(previous)] != previous
                    or not transforms[len(previous) :]
                    or any(
                        t.get("operation") != "sample_mapping" or t.get("excluded")
                        for t in transforms[len(previous) :]
                    )
                ):
                    break
                child = parent
            if child["id"] == identifier and expected.equals(load_frame(candidate)):
                matches.append(candidate)
        if len(matches) != 1:
            raise DataError(
                "本次分析的文件已变化，无法确认是同一次样本对应更新，请重新选择文件并生成方案。"
            )
        replacements[identifier] = matches[0]["id"]
    updated = rebind_plan_inputs(plan, replacements)
    if updated.get("dataset_ids") is None:
        updated["dataset_ids"] = [replacements.get(i, i) for i in selected]
    return updated, completed
