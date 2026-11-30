"""Deterministic router: named samples, group×numeric, distribution, guided menus."""

from __future__ import annotations

import re

from ..contracts import AnalysisPlan, Step


def needs_preparation(message: str) -> bool:
    return bool(
        re.search(
            r"基线|批量|热图|森林图|三层|分位|百分位|quartile|quantile|percentile|派生|重编码|先筛选|校正|控制|回归|混杂|配对|重复|bootstrap|聚类|PCA|ROC|预测|生存|拟合|交互|批次|插补|连接|合并|t检验|ttest|ANOVA|方差|Welch|Pearson|偏相关|正态|Fisher|卡方",
            message,
            re.I,
        )
    )


def draft(state):
    """Return True if state.plan was filled by a deterministic path."""
    from .. import agent
    from ..clarify import resolves_distribution
    from ..routing import (
        normalize_goal,
        resolve_group_numeric,
        resolve_named_samples,
    )

    request = state.request
    request.message = normalize_goal(request.message)
    revised = any(str(note.get("question") or "") == "方案调整说明" for note in state.answered)
    prep = needs_preparation(request.message)
    distribution = (
        not prep
        and state.keep is None
        and not revised
        and request.mode == "agent"
        and resolves_distribution(request.message, state.datasets)
    )
    group_numeric = (
        None
        if state.keep is not None or revised or prep or request.mode != "agent" or distribution
        else resolve_group_numeric(request.message, state.datasets, request.include_report)
    )
    named = (
        None
        if state.keep is not None
        or revised
        or request.mode != "agent"
        or distribution
        or prep
        or group_numeric is not None
        else resolve_named_samples(request.message, state.datasets, request.include_report)
    )
    descriptive = any(
        "改为描述性组成对比" in str(note.get("answer") or "") for note in state.answered
    )

    if state.keep is not None:
        state.plan, state.origin = state.keep
        agent.validate_plan(state.plan, state.project_id, state.datasets)
        state.log("router", "keep")
        return True
    if group_numeric is not None:
        state.plan = group_numeric
        state.origin = "guided"
        agent.validate_plan(state.plan, state.project_id, state.datasets)
        state.log("router", "group_numeric")
        return True
    if named is not None:
        state.plan = named
        state.origin = "guided"
        agent.validate_plan(state.plan, state.project_id, state.datasets)
        state.log("router", "named_samples")
        return True
    if descriptive and any(d["data_type"] == "taxonomy" for d in state.datasets):
        state.plan = AnalysisPlan(
            objective=request.message,
            summary="按你的说明改为描述性菌群组成，不做组间统计检验。",
            steps=[
                Step(id="s1", skill="data_check", reason="确认丰度表可读取。"),
                Step(
                    id="s2",
                    skill="composition",
                    reason="描述各组或全体样本的菌种组成与优势特征。",
                    parameters=request.parameters.model_copy(
                        update={"rank": request.parameters.rank}
                    ),
                    depends_on=["s1"],
                ),
            ]
            + (
                [Step(id="s3", skill="report", reason="整理描述性结果。")]
                if request.include_report
                else []
            ),
        )
        state.origin = "guided"
        agent.validate_plan(state.plan, state.project_id, state.datasets)
        state.log("router", "descriptive")
        return True
    if distribution:
        state.plan = AnalysisPlan(
            objective=request.message,
            summary="先确认字段对应，再计算分布。",
            steps=[Step(id="s1", skill="data_check", reason="确认所选表格可以读取。")],
        )
        state.origin = "guided"
        state.notes.append("__distribution__")
        state.log("router", "distribution")
        return True
    if request.mode == "agent":
        return False
    state.plan = agent.guided(request, state.project_id)
    agent.validate_plan(state.plan, state.project_id, state.datasets)
    state.origin = "guided"
    state.log("router", "guided", request.mode)
    return True


def soft_enrich_distribution(plan, message, datasets, include_report):
    """Enrich distribution; missing units default to 单位未知 so charts can proceed."""
    from ..clarify import _store, enrich_distribution

    by_id = {d["id"]: d for d in datasets}

    def strip_units(current):
        patches = {}
        kept = []
        for card in current.clarifications:
            if card.kind == "unit" and card.dataset_id and card.field:
                patches.setdefault(card.dataset_id, {})[card.field] = {"unit": "单位未知"}
            else:
                kept.append(card)
        for dataset_id, fields in patches.items():
            dataset = by_id.get(dataset_id)
            if dataset is not None:
                # Reload in case understanding was updated.
                from .. import db

                dataset = db.get(dataset_id, "dataset")
                by_id[dataset_id] = dataset
                _store(dataset, fields)
                by_id[dataset_id] = db.get(dataset_id, "dataset")
        current.clarifications = kept
        current.questions = [card.prompt for card in kept]
        return bool(patches), current

    # Datasets may be refreshed after unit writes.
    refreshed = [by_id.get(d["id"], d) for d in datasets]
    plan = enrich_distribution(plan, message, refreshed, include_report)
    wrote, plan = strip_units(plan)
    if wrote:
        refreshed = [by_id.get(d["id"], d) for d in datasets]
        if plan.clarifications:
            # Still need bind/encoding from the user; keep those cards.
            if "单位未知" not in (plan.summary or ""):
                plan.summary = (plan.summary or "") + " 未标明单位的数值字段按「单位未知」继续。"
            return plan
        # Units were the only gap: rebuild an executable plan.
        plan = enrich_distribution(plan, message, refreshed, include_report)
        _, plan = strip_units(plan)
        if not plan.clarifications:
            plan = enrich_distribution(plan, message, refreshed, include_report)
            _, plan = strip_units(plan)
            if not plan.clarifications:
                plan = enrich_distribution(plan, message, refreshed, include_report)
    return plan
