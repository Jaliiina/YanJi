"""Orchestrator: coordinate agents so plans self-heal before asking the user."""

from __future__ import annotations

from ..contracts import AnalysisPlan, ChatRequest, SkillParams
from ..data import DataError, selected_inputs
from . import planner, router
from .resolver import try_auto_resolve
from .roles import REPLAN_CODES
from .state import PlanState


def create_plan(project_id, request: ChatRequest, answered=None, accepted=None, keep=None):
    """Design a plan via multi-agent coordination.

    Preference order: deterministic router → planner → auto-resolve unique blockers
    → planner repair for soft failures → clarification cards only for hard gaps.
    """
    from .. import agent, db
    from ..clarify import finish, model_cards
    from ..research_context import classify_intent, sanitize_plan_objective

    answered = list(answered or [])[-24:]
    accepted = list(dict.fromkeys(accepted or []))
    datasets = selected_inputs(project_id, request.dataset_ids)
    if not datasets:
        raise DataError("请先上传至少一份数据文件。")
    db.create("message", project_id, role="user", content=request.message)
    study = request.study.model_dump() if request.study is not None else None
    snap = agent.snapshot(project_id, request.dataset_ids, study)
    intent = classify_intent(request.message, request.mode, answered)

    state = PlanState(
        project_id=project_id,
        request=request,
        datasets=datasets,
        study=study,
        snap=snap,
        answered=answered,
        accepted=accepted,
        keep=keep,
        intent=intent,
        prior_theme=getattr(request, "_prior_theme", "") or "",
    )
    state.log("orchestrator", "start", f"{request.mode}:{intent}")

    if not router.draft(state):
        plan, raw_cards, _ctx = planner.draft(state)
        state.plan = plan
        state.raw_cards = raw_cards
        state.origin = "model"
        state.log("orchestrator", "planner_done")

    model_questions = list(state.plan.questions)
    state.model_questions = model_questions
    requested = {
        k: v
        for k, v in request.parameters.model_dump(exclude_unset=True).items()
        if k != "preparation" and v is not None and v != "" and v != []
    }
    if keep is None:
        for step in state.plan.steps:
            step.parameters = SkillParams.model_validate(
                {**step.parameters.model_dump(), **requested}
            )

    if "__distribution__" in state.notes:
        state.plan = router.soft_enrich_distribution(
            state.plan, request.message, state.datasets, request.include_report
        )
        agent.validate_plan(state.plan, project_id, state.datasets)
        state.notes = [n for n in state.notes if n != "__distribution__"]
    elif keep is None and state.origin == "model" and (model_questions or state.raw_cards):
        state.plan.clarifications = model_cards(state.raw_cards, model_questions, state.datasets)
        state.plan.questions = []

    effective = dict(snap["study"])
    issues = agent.checks(
        state.plan, project_id, state.datasets, effective, state.accepted, require_code=False
    )
    issues, effective, state.accepted, auto_notes = try_auto_resolve(
        state.plan, issues, state.datasets, effective, state.accepted
    )
    for note in auto_notes:
        state.log("resolver", "auto", note)
        state.notes.append(note)

    # Re-check after auto fills; unique choices may unlock the next unique choice.
    for _ in range(3):
        if not auto_notes:
            break
        issues = agent.checks(
            state.plan, project_id, state.datasets, effective, state.accepted, require_code=False
        )
        issues, effective, state.accepted, auto_notes = try_auto_resolve(
            state.plan, issues, state.datasets, effective, state.accepted
        )
        for note in auto_notes:
            state.log("resolver", "auto", note)
            state.notes.append(note)

    # Soft failures: ask planner to repair instead of dumping a free-text card on the user.
    soft = [issue for issue in issues if getattr(issue, "code", "") in REPLAN_CODES]
    if soft and state.origin == "model" and keep is None and request.mode in {"agent", "recommend"}:
        feedback = "；".join(str(issue) for issue in soft)[:3500]
        try:
            state.log("orchestrator", "repair_round", feedback[:200])
            plan, raw_cards, _ctx = planner.repair(state, feedback)
            state.plan = plan
            state.raw_cards = raw_cards
            state.origin = "model"
            if keep is None:
                for step in state.plan.steps:
                    step.parameters = SkillParams.model_validate(
                        {**step.parameters.model_dump(), **requested}
                    )
            if state.plan.questions or state.raw_cards:
                state.plan.clarifications = model_cards(
                    state.raw_cards, list(state.plan.questions), state.datasets
                )
                state.plan.questions = []
            issues = agent.checks(
                state.plan,
                project_id,
                state.datasets,
                effective,
                state.accepted,
                require_code=False,
            )
            issues, effective, state.accepted, auto_notes = try_auto_resolve(
                state.plan, issues, state.datasets, effective, state.accepted
            )
            for note in auto_notes:
                state.notes.append(note)
        except (DataError, agent.ModelError) as exc:
            state.log("orchestrator", "repair_failed", str(exc)[:200])
            # Fall through: remaining issues become clarification cards.

    if state.notes:
        suffix = " ".join(n for n in state.notes if not n.startswith("__"))
        if suffix and suffix not in (state.plan.summary or ""):
            state.plan.summary = ((state.plan.summary or "").rstrip() + " " + suffix).strip()[:800]

    # Keep user-facing objective as the scientific theme, never system/UI copy.
    theme = sanitize_plan_objective(
        state.plan,
        message=request.message,
        intent=getattr(state, "intent", "explicit"),
        prior_theme=state.prior_theme,
    )
    state.plan.research_theme = theme
    state.plan.intent = getattr(state, "intent", "explicit")

    finish(state.plan, issues, state.datasets, effective)
    # Resolve scientific prerequisites before asking the programmer to implement
    # them. A pending clarification must still produce a usable method card.
    if not state.plan.questions:
        planner.fill_programs(state)
        agent.validate_plan(state.plan, project_id, state.datasets)
        final_issues = agent.checks(
            state.plan, project_id, state.datasets, effective, state.accepted
        )
        if final_issues:
            finish(state.plan, final_issues, state.datasets, effective)
    elif any(step.skill == "custom_analysis" for step in state.plan.steps):
        state.log("programmer", "deferred", "等待研究前提或必要澄清后再生成程序。")
    from ..preparation import preview

    try:
        preparation_preview = preview(state.plan, state.datasets, effective)
    except DataError:
        preparation_preview = []

    base_study = dict(snap.get("study") or {})
    if study is not None or effective != base_study:
        study_override = {
            "group_column": effective.get("group_column"),
            "independent": bool(effective.get("independent")),
            "excluded_samples": list(effective.get("excluded_samples") or []),
        }
    else:
        study_override = None
    # Resolver / soft distribution may write understanding or study; refresh fingerprint inputs.
    state.datasets = selected_inputs(project_id, request.dataset_ids)
    snap = agent.snapshot(project_id, request.dataset_ids, study_override)
    row = db.create(
        "plan",
        project_id,
        **state.plan.model_dump(),
        preparation_preview=preparation_preview,
        clarification_log=state.answered,
        accepted=state.accepted,
        request_parameters=request.parameters.model_dump(exclude_unset=True),
        snapshot=snap,
        dataset_ids=request.dataset_ids,
        study_override=study_override,
        request_mode=request.mode,
        skill_id=request.skill_id,
        fingerprint=agent.fingerprint(snap),
        origin=state.origin,
        planner_version="6.0",
        agent_trace=[entry.as_dict() for entry in state.trace],
        agent_notes=[n for n in state.notes if not str(n).startswith("__")],
    )
    db.create(
        "message", project_id, role="assistant", content=state.plan.summary, plan_id=row["id"]
    )
    return row


def revise(project_id, plan_id, body):
    from .. import db

    row = db.get(plan_id, "plan")
    if row["project_id"] != project_id:
        raise DataError("记录不属于当前项目。")
    from ..contracts import StudyConfig

    note = {"question": "方案调整说明", "answer": body.message.strip()}
    theme = row.get("research_theme") or row["objective"]
    request = ChatRequest(
        message=theme,
        mode="agent",
        dataset_ids=row.get("dataset_ids"),
        study=StudyConfig.model_validate(row["study_override"])
        if row.get("study_override") is not None
        else None,
        include_report=any(step.get("skill") == "report" for step in row.get("steps", [])),
        skill_id=None,
        parameters=SkillParams.model_validate(row.get("request_parameters") or {}),
    )
    request._prior_theme = theme  # noqa: SLF001 — carry theme across revise without polluting message
    return create_plan(
        project_id,
        request,
        answered=[*(row.get("clarification_log") or []), note],
        accepted=list(row.get("accepted") or []),
    )


def clarify(project_id, plan_id, body):
    from .. import db
    from ..clarify import apply_answers
    from ..contracts import StudyConfig
    from ..plan_inputs import rebind_plan_inputs, resume_sample_mapping

    row = db.get(plan_id, "plan")
    if row["project_id"] != project_id:
        raise DataError("记录不属于当前项目。")
    row, completed = resume_sample_mapping(project_id, row, body.answers)
    out = apply_answers(project_id, row, body.answers, completed_mappings=completed)
    if out.dataset_replacements:
        row = rebind_plan_inputs(row, out.dataset_replacements)
    study = row.get("study_override") if out.study is None else out.study
    mode = row.get("request_mode") or "agent"
    parameters = dict(row.get("request_parameters") or {})
    keep = None
    if out.replan:
        if out.instructed:
            mode = "agent"
        parameters.update(out.params)
    else:
        steps = []
        for step in row["steps"]:
            patch = out.step_params.get(step["id"])
            steps.append({**step, "parameters": {**step["parameters"], **patch}} if patch else step)
        keep = (
            AnalysisPlan(
                objective=row.get("research_theme") or row["objective"],
                research_theme=row.get("research_theme") or row["objective"],
                summary=row["summary"],
                steps=steps,
                research_design=row.get("research_design"),
                intent=row.get("intent") or "explicit",
            ),
            row.get("origin") or "guided",
        )
    theme = row.get("research_theme") or row["objective"]
    request = ChatRequest(
        message=theme,
        mode=mode if mode != "recommend" else "agent",
        dataset_ids=row.get("dataset_ids") if out.dataset_ids is None else out.dataset_ids,
        study=StudyConfig.model_validate(study) if study is not None else None,
        include_report=any(step.get("skill") == "report" for step in row.get("steps", [])),
        skill_id=row.get("skill_id"),
        parameters=SkillParams.model_validate(parameters),
    )
    request._prior_theme = theme  # noqa: SLF001
    return create_plan(
        project_id,
        request,
        answered=[*(row.get("clarification_log") or []), *out.notes],
        accepted=[*(row.get("accepted") or []), *out.accepted],
        keep=keep,
    )
