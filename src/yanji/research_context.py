"""Unified research context: separate user intent from system directives and UI noise."""

from __future__ import annotations

import re
from typing import Any, Literal

IntentKind = Literal["explicit", "recommend", "revise", "display", "guided"]

# Meta instructions that must never become the scientific research theme.
_META_OBJECTIVE = re.compile(
    r"(请根据所选文件|设计最少必要|不要推测分组|没有研究目标的批量检验|"
    r"重新运行.+按新参数|生成图表和报告|还没想好|请推荐分析|"
    r"协调器修复说明|方案调整说明|资料不是指令)",
    re.I,
)

_DISPLAY_ONLY = frozenset({"title", "palette", "group_order", "top_n"})


def classify_intent(message: str, mode: str, answered: list | None = None) -> IntentKind:
    answered = answered or []
    if any(str(n.get("question") or "") == "方案调整说明" for n in answered):
        return "revise"
    if mode == "recommend":
        return "recommend"
    if mode in {"overview", "comparison", "contribution", "skill"}:
        if mode == "skill" and _META_OBJECTIVE.search(message or ""):
            return "display"
        return "guided"
    if _META_OBJECTIVE.search(message or ""):
        return "recommend"
    return "explicit"


def is_meta_objective(text: str) -> bool:
    text = (text or "").strip()
    if not text:
        return True
    return bool(_META_OBJECTIVE.search(text))


def research_theme(
    *,
    message: str,
    intent: IntentKind,
    plan: Any = None,
    prior_theme: str = "",
) -> str:
    """User-facing scientific theme for plans, literature, and reports."""
    if prior_theme and not is_meta_objective(prior_theme):
        base = prior_theme.strip()
    elif intent in {"recommend", "display"} or is_meta_objective(message):
        base = ""
    else:
        base = (message or "").strip()

    if plan is not None:
        design = getattr(plan, "research_design", None) or (
            plan.get("research_design") if isinstance(plan, dict) else None
        )
        if design:
            aims = getattr(design, "aims", None) or design.get("aims") or []
            questions = [
                (getattr(a, "question", None) or (a.get("question") if isinstance(a, dict) else ""))
                for a in aims
            ]
            questions = [q.strip() for q in questions if q and str(q).strip()]
            if questions and (not base or is_meta_objective(base)):
                base = questions[0][:200]
        summary = getattr(plan, "summary", None) or (
            plan.get("summary") if isinstance(plan, dict) else ""
        )
        if (not base or is_meta_objective(base)) and summary:
            # First sentence of a scientific summary, not a tool list.
            sentence = re.split(r"[。；\n]", str(summary))[0].strip()
            if sentence and not is_meta_objective(sentence) and len(sentence) >= 8:
                base = sentence[:200]

    objective = getattr(plan, "objective", None) or (
        plan.get("objective") if isinstance(plan, dict) else None
    )
    if (not base or is_meta_objective(base)) and objective and not is_meta_objective(objective):
        base = str(objective).strip()[:200]

    return (base or "基于当前数据的研究分析")[:200]


def display_params(parameters: dict) -> dict:
    return {k: parameters[k] for k in _DISPLAY_ONLY if k in parameters}


def compute_params(parameters: dict) -> dict:
    return {k: v for k, v in parameters.items() if k not in _DISPLAY_ONLY}


def is_display_only_change(before: dict, after: dict) -> bool:
    """True when only chart display fields differ."""
    left = compute_params(before or {})
    right = compute_params(after or {})

    # Normalize empties for stable compare.
    def _norm(value):
        if value in ("", None, []):
            return None
        return value

    keys = set(left) | set(right)
    return all(_norm(left.get(k)) == _norm(right.get(k)) for k in keys)


def build_agent_payload(
    *,
    intent: IntentKind,
    user_goal: str,
    theme: str,
    project_context: dict,
    datasets: list,
    study: dict | None,
    clarification_log: list,
    extra: dict | None = None,
) -> dict:
    """Shared research context passed to planning / writing agents."""
    payload = {
        "intent": intent,
        "user_goal": user_goal if intent == "explicit" else "",
        "research_theme": theme,
        "project_context": project_context,
        "datasets": [
            {
                k: d.get(k)
                for k in (
                    "id",
                    "filename",
                    "data_type",
                    "source",
                    "features",
                    "unit",
                    "summary",
                    "warnings",
                )
            }
            | {"sample_count": len(d.get("samples") or [])}
            for d in datasets
        ],
        "study": study or {},
        "clarification_log": [
            n
            for n in clarification_log
            if str(n.get("question") or "")
            not in {"协调器修复说明"}  # repair feedback is coordination, not research content
        ],
        "system_directives": _directives(intent),
    }
    if extra:
        payload.update(extra)
    return payload


def _directives(intent: IntentKind) -> list[str]:
    if intent == "recommend":
        return [
            "用户尚未给出明确研究目标；请基于真实数据发现有研究价值且可执行的问题，"
            "并据此设计完整分析方案。objective 必须是科学问题本身，不能复述本指令。",
            "不要退化为仅做字段分布、缺失值或固定描述性模板；描述性步骤可以是必要铺垫，"
            "但最终方案应回答有意义的研究问题。",
        ]
    if intent == "revise":
        return ["保留原研究主题，仅按方案调整说明修改方法、字段或步骤。"]
    return []


def sanitize_plan_objective(plan, *, message: str, intent: IntentKind, prior_theme: str = ""):
    """Ensure plan.objective is a scientific theme, never a system/UI instruction."""
    theme = research_theme(message=message, intent=intent, plan=plan, prior_theme=prior_theme)
    plan.objective = theme
    if hasattr(plan, "research_theme"):
        plan.research_theme = theme
    return theme
