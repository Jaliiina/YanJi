"""Re-render charts from completed analysis without re-planning."""

from __future__ import annotations

from . import db
from .contracts import DisplayUpdate, SkillParams
from .data import DataError
from .research_context import display_params
from .skills.analysis import execute
from .skills.context import Context, clean_json
from .skills.registry import CATALOG


def update_step_display(project_id: str, run_id: str, step_id: str, body: DisplayUpdate):
    """Apply display-only chart options and re-render one completed step."""
    run = db.get(run_id, "run")
    if run["project_id"] != project_id:
        raise DataError("运行不属于当前项目。")
    if run.get("status") not in {"completed", "failed", "interrupted", "cancelled"}:
        raise DataError("分析仍在进行中，请完成后再调整图表。")

    plan = run.get("plan") or {}
    step = next((s for s in plan.get("steps", []) if s.get("id") == step_id), None)
    if step is None:
        raise DataError("未找到对应分析步骤。")
    skill = step.get("skill")
    if skill in {None, "report", "data_check", "custom_analysis"}:
        raise DataError("该步骤不支持仅调整图表展示。")
    if skill not in CATALOG:
        raise DataError("未知分析步骤。")

    result_index = next(
        (i for i, r in enumerate(run.get("results") or []) if r.get("step_id") == step_id),
        None,
    )
    if result_index is None:
        raise DataError("该步骤尚无结果，无法调整图表。")
    previous = run["results"][result_index]
    if previous.get("status") != "success":
        raise DataError("仅成功完成的分析步骤可以调整图表。")
    if previous.get("evidence") and any(
        (e.get("upstream_inputs") or {}) for e in previous.get("evidence") or []
    ):
        raise DataError("依赖上游结果的图表请通过修改分析方案调整。")

    params = dict(step.get("parameters") or {})
    params.update(body.model_dump())
    step = {**step, "parameters": SkillParams.model_validate(params).model_dump()}

    completed = [
        r
        for r in run.get("results") or []
        if r.get("step_id") != step_id
        and r.get("status") == "success"
        and plan.get("steps")
        and next(
            (s for s in plan["steps"] if s.get("id") == r.get("step_id")),
            {},
        ).get("id")
        in (step.get("depends_on") or [])
    ]
    # Provide all prior successful results for skills that only need snapshot data.
    if not completed:
        completed = [
            r
            for r in run.get("results") or []
            if r.get("step_id") != step_id and r.get("status") == "success"
        ]

    context = Context(
        project_id,
        run_id,
        step_id,
        run["snapshot"],
        step["parameters"],
        completed,
        step.get("inputs") or {},
    )
    output = execute(context, skill)
    if output.get("status") != "success":
        raise DataError(output.get("summary") or "图表重新渲染失败。")

    output = clean_json(
        {
            **output,
            "step_id": step_id,
            "display_update": display_params(step["parameters"]),
        }
    )
    results = list(run.get("results") or [])
    results[result_index] = output
    steps = [
        {**s, "parameters": step["parameters"]} if s.get("id") == step_id else s
        for s in plan.get("steps", [])
    ]
    updated_plan = {**plan, "steps": steps}
    run = db.update(run_id, results=results, plan=updated_plan)

    _sync_report_figures(project_id, run_id, previous, output)
    return {"run": run, "result": output}


def _sync_report_figures(project_id, run_id, previous, output):
    report = next(
        (r for r in db.list_records("report", project_id) if r.get("run_id") == run_id), None
    )
    if not report:
        return
    old_titles = {
        a["id"]: a.get("title")
        for a in previous.get("artifacts") or []
        if a.get("artifact_type") == "png"
    }
    new_by_name = {
        a.get("filename", "").rsplit(".", 1)[0]: a
        for a in output.get("artifacts") or []
        if a.get("artifact_type") == "png"
    }
    # Map old artifact ids → new ones by basename when possible.
    rename = {}
    for old in previous.get("artifacts") or []:
        if old.get("artifact_type") != "png":
            continue
        stem = (old.get("filename") or "").rsplit(".", 1)[0]
        if stem in new_by_name:
            rename[old["id"]] = new_by_name[stem]

    sections = []
    changed = False
    for section in report.get("sections") or []:
        artifacts = list(section.get("artifact_ids") or [])
        captions = dict(section.get("figure_captions") or {})
        new_artifacts = [rename.get(aid, aid) for aid in artifacts]
        new_captions = {}
        for aid, caption in captions.items():
            target = rename.get(aid, aid)
            title = next(
                (a.get("title") for a in output.get("artifacts") or [] if a.get("id") == target),
                None,
            )
            if title and aid in old_titles and old_titles[aid] != title:
                # Replace leading old title in caption when present.
                text = caption
                if old_titles[aid] and caption.startswith(old_titles[aid]):
                    text = title + caption[len(old_titles[aid]) :]
                new_captions[target] = text
                changed = True
            else:
                new_captions[target] = caption
        if new_artifacts != artifacts:
            changed = True
        sections.append(
            {
                **section,
                "artifact_ids": new_artifacts,
                "figure_captions": new_captions,
            }
        )
    if changed:
        db.update(report["id"], sections=sections, revision=int(report.get("revision") or 1) + 1)
