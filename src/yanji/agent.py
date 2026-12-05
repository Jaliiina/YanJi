"""Bounded structured planning and evidence-referenced report assistance."""

import hashlib
import json
import re
import time
from urllib.parse import urlsplit

import httpx

from . import db
from .config import model_config
from .contracts import AnalysisPlan, ChatRequest, Step
from .data import Blocker, DataError, _slot, active, selected_inputs
from .skills.registry import CATALOG


class ModelError(ValueError):
    pass


def snapshot(project_id, dataset_ids=None, study=None):
    project = db.get(project_id, "project")
    datasets = selected_inputs(project_id, dataset_ids)
    inputs = {}
    for d in datasets:
        key = _slot(d)
        inputs[key if key not in inputs else key + ":" + d["id"]] = d["id"]
    base = {
        "datasets": inputs,
        "study": study if study is not None else project.get("study", {}),
    }
    meanings = {d["id"]: d["understanding"] for d in datasets if d.get("understanding")}
    if meanings:
        base["understanding"] = meanings
    return base


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def model_json(messages, timeout=90, max_tokens=12000, thinking=None):
    cfg = model_config()
    if not cfg["api_key"] or not cfg["base_url"]:
        raise ModelError("模型接口尚未配置；可使用引导分析入口运行固定方案。")
    url = cfg["base_url"]
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    if not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise ModelError("模型接口必须使用 HTTPS 或本机 HTTP。")
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": 0.1,
        "stream": False,
        "response_format": {"type": "json_object"},
        "max_tokens": max_tokens,
    }
    if thinking is not None and urlsplit(url).hostname == "api.deepseek.com":
        payload["thinking"] = {"type": "enabled" if thinking else "disabled"}
    for attempt in range(2):
        try:
            started = time.monotonic()
            with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as client:
                r = client.post(
                    url,
                    headers={"Authorization": "Bearer " + cfg["api_key"]},
                    json=payload,
                )
            if r.status_code in {429, 500, 502, 503, 504} and attempt == 0:
                continue
            if not r.is_success:
                raise ModelError(f"模型接口返回 HTTP {r.status_code}，请检查配置或稍后重试。")
            envelope = r.json()
            usage = envelope.get("usage", {})
            db.create(
                "model_call",
                model=cfg["model"],
                duration_ms=round((time.monotonic() - started) * 1000),
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
                total_tokens=usage.get("total_tokens"),
                http_status=r.status_code,
                finish_reason=envelope.get("choices", [{}])[0].get("finish_reason"),
            )
            if envelope.get("choices", [{}])[0].get("finish_reason") == "length":
                raise ModelError("模型输出被长度限制截断，请精简分析程序与注释后重新生成。")
            content = envelope["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError()
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise ValueError("expected object")
            return parsed
        except ModelError:
            raise
        except (httpx.RequestError,):
            if attempt == 1:
                raise ModelError("模型连接超时或失败；请重试，数据和已有结果不受影响。") from None
        except (KeyError, IndexError, TypeError, ValueError):
            raise ModelError("模型返回的内容不是合法 JSON。") from None
    raise ModelError("模型调用失败。")


def validate_plan(plan, project_id, datasets=None):
    from .preparation import compile_cohorts
    from .result_inputs import validate_bindings

    compile_cohorts(plan)
    ids = []
    for step in plan.steps:
        if step.skill not in CATALOG:
            raise ValueError(f"未知 Skill：{step.skill}")
        if step.id in ids:
            raise ValueError("步骤 ID 重复")
        if any(i not in ids for i in step.depends_on):
            raise ValueError("依赖必须引用前面的步骤")
        ids.append(step.id)
    validate_bindings(plan)
    if plan.research_design:
        design = plan.research_design
        by_id = {step.id: step for step in plan.steps}
        if len({aim.id for aim in design.aims}) != len(design.aims):
            raise ValueError("研究问题ID不能重复。")
        for aim in design.aims:
            if any(
                identity not in by_id or by_id[identity].skill in {"report", "data_check"}
                for identity in aim.step_ids
            ):
                raise ValueError(
                    "每个研究问题必须对应真实分析步骤，不能仅以体检或文字报告充当分析。"
                )
        if design.synthesis_step:
            if design.synthesis_step not in by_id:
                raise ValueError("综合分析步骤不存在。")

            def consumed(identity):
                step = by_id[identity]
                parents = [binding.step_id for binding in step.inputs.values()]
                if step.skill == "report":
                    parents = [s.id for s in plan.steps[: plan.steps.index(step)]]
                return {identity}.union(*(consumed(parent) for parent in parents))

            used = consumed(design.synthesis_step)
            if any(not set(aim.step_ids).issubset(used) for aim in design.aims):
                raise ValueError(
                    "综合步骤没有读取所有研究问题的分析结果；depends_on只是先后顺序，须用inputs传递真实证据。"
                )
    if any(s.skill == "report" for s in plan.steps[:-1]):
        raise ValueError("报告必须位于最后一步")
    available = datasets if datasets is not None else active(project_id)
    for step in plan.steps:
        if step.skill == "custom_analysis":
            from .adaptive import validate_spec

            validate_spec(step.program, available, has_upstream=bool(step.inputs))
        elif step.program is not None:
            raise ValueError("只有按目标编写的分析步骤可以携带计算程序。")
        req = CATALOG[step.skill].requires
        if req == "metadata" and not any(d["data_type"] == "metadata" for d in available):
            raise ValueError("样本特征概览需要样本信息表")
        if req in {"taxonomy", "groups", "taxa_numeric"} and not any(
            d["data_type"] == "taxonomy" for d in available
        ):
            raise ValueError("所选分析需要微生物丰度表")
        if req in {
            "functional_total",
            "functional_groups",
            "functional_numeric",
        } and not any(
            d["data_type"] == "functional" and d["summary"]["total_pathways"] for d in available
        ):
            raise ValueError("所选功能分析需要群落通路总丰度；不能由物种分层行求和替代")
        if req == "functional_stratified" and not any(
            d["data_type"] == "functional" and d["summary"]["stratified_rows"] for d in available
        ):
            raise ValueError("通路贡献需要物种分层功能表")
    return plan


def checks(plan, project_id, datasets=None, study=None, accepted=(), require_code=True):
    """Failed preconditions of a plan, each as a Blocker that says how to resolve it."""
    from .data import load_frame

    found = {}

    def block(message, code, step=None, **data):
        # The same precondition failing in several steps is one thing to resolve.
        issue = found.setdefault(message, Blocker(message, code, steps=[], **data))
        if step is not None and step.id not in issue.data["steps"]:
            issue.data["steps"].append(step.id)

    def caught(exc, step, **data):
        if isinstance(exc, Blocker):
            block(str(exc), exc.code, step, **{**exc.data, **data})
        else:
            block(str(exc), "other", step, **data)

    datasets = datasets if datasets is not None else active(project_id)
    study = study if study is not None else db.get(project_id, "project").get("study", {})
    excluded = study.get("excluded_samples") or []
    metadata = next((d for d in datasets if d["data_type"] == "metadata"), None)
    base_study = study
    for step in plan.steps:
        study = dict(base_study)
        frame = load_frame(metadata).astype(str) if metadata else None
        from .preparation import prepare

        try:
            prepared = prepare(datasets, step.parameters.preparation, study)
        except DataError as exc:
            caught(exc, step)
            continue
        if prepared is not None:
            if metadata and step.parameters.preparation[0].dataset_id == metadata["id"]:
                frame = prepared.frame.astype(str)
                if prepared.group_column:
                    study["group_column"] = prepared.group_column
        requirement = CATALOG[step.skill].requires
        if requirement == "research":
            from .skills.research import STAT_SKILLS, validate_parameters

            try:
                validate_parameters(step, datasets, study)
                if step.skill in STAT_SKILLS and not study.get("independent"):
                    block(
                        "请确认该分析的观测来自独立研究对象。",
                        "independence_unconfirmed",
                        step,
                    )
            except DataError as exc:
                caught(exc, step)
            continue
        if step.skill == "custom_analysis":
            from .adaptive import validate_spec

            try:
                if plan.questions and step.program and not step.program.code:
                    continue
                from .adaptive import derives_groups_from_identifier

                if derives_groups_from_identifier(step.program):
                    block(
                        "不能从样本编号或标识前缀构造研究分组。请提供真实的分组字段，或说明目前无法回答该分组问题。",
                        "group_column_missing",
                        step,
                    )
                validate_spec(
                    step.program,
                    datasets,
                    require_code=require_code,
                    has_upstream=bool(step.inputs),
                )
                if step.program.requires_independent and not study.get("independent"):
                    block(
                        "请确认该方法的观测来自独立研究对象。",
                        "independence_unconfirmed",
                        step,
                    )
            except DataError as exc:
                caught(exc, step)
            continue
        if (
            prepared is not None
            and requirement
            in {
                "groups",
                "functional_groups",
                "taxa_numeric",
                "functional_numeric",
                "metadata_numeric",
            }
            and metadata
            and step.parameters.preparation[0].dataset_id != metadata["id"]
        ):
            block(
                "该分析的准备队列必须绑定本次样本信息表，不能混用另一张表的分组。",
                "other",
                step,
            )
            continue
        kinds = {"taxonomy"} if requirement in {"taxonomy", "groups", "taxa_numeric"} else set()
        if requirement in {
            "metadata",
            "metadata_numeric",
            "taxa_numeric",
            "functional_numeric",
            "groups",
            "functional_groups",
        }:
            kinds.add("metadata")
        if requirement.startswith("functional"):
            kind_datasets = [
                d
                for d in datasets
                if d["data_type"] == "functional"
                and d["summary"].get(
                    "stratified_rows"
                    if requirement == "functional_stratified"
                    else "total_pathways"
                )
            ]
            if len(kind_datasets) > 1:
                block(
                    "有多份功能表，请在本次使用的文件中保留需要的一份。",
                    "several_inputs",
                    step,
                    ids=[d["id"] for d in kind_datasets],
                )
        for kind in sorted(kinds):
            same = [d["id"] for d in datasets if d["data_type"] == kind]
            if len(same) > 1:
                label = "样本表" if kind == "metadata" else "物种表"
                block(
                    f"本次分析包含多份{label}，请选择一份对应的物种表或样本表；系统不会自行拼接。",
                    "several_inputs",
                    step,
                    ids=same,
                )
        if requirement == "table":
            from .skills.tabular import validate_tabular

            try:
                validate_tabular(datasets, step.skill, step.parameters, study)
            except DataError as exc:
                caught(exc, step)
            continue
        if requirement.endswith("_numeric"):
            from .skills.association import numeric_variable

            if frame is None:
                block("连续指标分析需要上传真实样本信息表。", "file_missing", step)
                continue
            # Preflight uses the same sample and variable checks as computation.
            source = None
            try:
                if requirement == "metadata_numeric":
                    samples = None
                else:
                    source_kind = (
                        "functional" if requirement == "functional_numeric" else "taxonomy"
                    )
                    source = next(
                        (
                            d
                            for d in datasets
                            if d["data_type"] == source_kind
                            and (source_kind != "functional" or d["summary"].get("total_pathways"))
                        ),
                        None,
                    )
                    if source is None:
                        block("缺少与指标关联所需的丰度数据。", "file_missing", step)
                        continue
                    samples = [
                        x
                        for x in (
                            prepared.frames[source["id"]].columns
                            if prepared is not None
                            else source["samples"]
                        )
                        if x not in excluded and (prepared is None or x in prepared.frame.index)
                    ]
                # Lightweight context: no output directory or figure creation during planning.
                from types import SimpleNamespace

                context = SimpleNamespace(
                    params=step.parameters,
                    prepared=prepared,
                    snapshot={"study": study},
                    find=lambda kind: metadata,
                )
                numeric_variable(context, samples)
            except DataError as exc:
                caught(exc, step, dataset_id=source["id"] if source else None)
            continue
        if requirement not in {"groups", "functional_groups"}:
            continue
        if not study.get("group_column"):
            block("这项比较需要选择用哪一列区分两组。", "group_column_missing", step)
        if step.skill != "group_feature_summary" and not study.get("independent"):
            block(
                "请在样本设置中确认独立样本设计；配对与协变量分析暂不支持。",
                "independence_unconfirmed",
                step,
            )
        if frame is None or study.get("group_column") not in frame:
            continue
        kind = "functional" if requirement == "functional_groups" else "taxonomy"
        source = next(
            (
                d
                for d in datasets
                if d["data_type"] == kind
                and (kind != "functional" or d["summary"].get("total_pathways"))
            ),
            None,
        )
        if source is None:
            continue
        samples = [
            x
            for x in (
                prepared.frames[source["id"]].columns if prepared is not None else source["samples"]
            )
            if x not in excluded and (prepared is None or x in prepared.frame.index)
        ]
        missing = set(samples) - set(frame.index)
        if missing:
            block(
                f"{source['filename']} 有 {len(missing)} 个样本尚未匹配样本信息，请先确认映射。",
                "samples_unmatched",
                step,
                dataset_id=source["id"],
            )
            continue
        groups = frame.loc[samples, study["group_column"]].str.strip()
        if groups.eq("").any():
            block(
                "所选样本存在空分组，请修复样本信息。",
                "samples_ungrouped",
                step,
                dataset_id=source["id"],
            )
        counts = {str(k): int(v) for k, v in groups[groups.ne("")].value_counts().items()}
        selected_values = [v for v in step.parameters.group_values if v]
        if not selected_values and step.parameters.group_a and step.parameters.group_b:
            selected_values = [step.parameters.group_a, step.parameters.group_b]
        if selected_values:
            if len(set(selected_values)) != len(selected_values) or not set(
                selected_values
            ).issubset(set(groups)):
                block(
                    "请选择存在的比较组。",
                    "groups_unselected",
                    step,
                    values=counts,
                )
                continue
            groups = groups[groups.isin(selected_values)]
        # More than two levels: require an explicit pick so we never silently
        # compare every level when the question meant a pairwise contrast.
        if not selected_values and groups.nunique() > 2:
            block(
                "请选择本次要比较的组别（至少两个）。",
                "groups_unselected",
                step,
                values=counts,
            )
        elif groups.nunique() < 2:
            block(
                "请在分析参数中明确选择至少两个比较组。",
                "groups_unselected",
                step,
                values=counts,
            )
        elif groups.value_counts().min() < (1 if step.skill == "group_feature_summary" else 3):
            block(
                "每个比较组至少需要三个样本；当前可改为描述性分析。",
                "groups_too_small",
                step,
                values=counts,
                dataset_id=source["id"],
            )
        if step.skill == "group_feature_summary":
            continue
        for column in frame.columns:
            if column.lower() in {
                "subject_id",
                "participant_id",
                "patient_id",
                "受试者编号",
            } or any(
                f["name"] == column and f.get("role") == "subject"
                for f in (metadata or {}).get("understanding", {}).get("fields", [])
            ):
                ids = frame.loc[groups.index, column].str.strip()
                if ids[ids.ne("")].duplicated().any():
                    block(
                        "检测到重复受试者标识，首版不能按独立样本进行推断。",
                        "repeated_subjects",
                        step,
                    )
    message = "当前目标涉及首版不支持的研究设计，请改为描述性分析或独立两组探索性比较。"
    custom_design = any(s.skill == "custom_analysis" for s in plan.steps)
    if not custom_design and re.search(r"配对|重复测量", plan.objective):
        block(message, "design_unsupported")
    elif (
        not custom_design
        and not any(s.skill in {"partial_correlation", "adjusted_regression"} for s in plan.steps)
        and re.search(r"协变量|混杂|回归", plan.objective)
        and "adjustment_unsupported" not in accepted
    ):
        block(message, "adjustment_unsupported")
    return list(found.values())


def prerequisites(plan, project_id, datasets=None, study=None, accepted=()):
    return [str(issue) for issue in checks(plan, project_id, datasets, study, accepted)]


def guided(request, project_id):
    datasets = selected_inputs(project_id, request.dataset_ids)
    has_tax = any(d["data_type"] == "taxonomy" for d in datasets)
    has_total = any(
        d["data_type"] == "functional" and d["summary"]["total_pathways"] for d in datasets
    )
    has_strat = any(
        d["data_type"] == "functional" and d["summary"]["stratified_rows"] for d in datasets
    )
    skills = ["data_check"]
    if request.mode == "skill":
        if request.skill_id not in CATALOG or request.skill_id == "report":
            raise DataError("请选择一个可运行的分析 Skill。")
        skills += [request.skill_id]
    elif request.mode == "contribution":
        if not has_strat:
            raise DataError("请先导入物种分层功能丰度表。")
        skills += ["pathway_contribution"]
    else:
        if any(d["data_type"] == "metadata" for d in datasets):
            skills += ["metadata_overview"]
        if has_tax:
            skills += ["composition", "alpha_diversity", "beta_diversity"]
        if has_total:
            skills += ["functional_overview"]
        if request.mode == "comparison":
            if has_tax:
                skills += ["alpha_comparison", "community_comparison", "differential"]
            if has_total:
                skills += ["functional_differential"]
        elif has_strat:
            skills += ["pathway_contribution"]
    skills = list(dict.fromkeys(skills)) + (["report"] if request.include_report else [])
    steps = [
        Step(
            id=f"s{i + 1}",
            skill=s,
            reason=CATALOG[s].description,
            parameters=request.parameters.model_copy(deep=True),
            depends_on=[] if i == 0 else [f"s{i}"],
        )
        for i, s in enumerate(skills)
    ]
    if request.mode == "overview":
        tables = [d for d in datasets if d["data_type"] == "table"]
        if len(steps) + len(tables) > 12:
            raise DataError("本次文件较多，请先选少量相关文件进行概览。")
        report_steps = [s for s in steps if s.skill == "report"]
        steps = [s for s in steps if s.skill != "report"]
        steps += [
            Step(
                id="s1",
                skill="table_overview",
                reason="先了解这份表的内容和缺失情况。",
                parameters=request.parameters.model_copy(update={"dataset_id": d["id"]}),
            )
            for d in tables
        ]
        steps += report_steps
        for i, step in enumerate(steps):
            step.id = f"s{i + 1}"
    for step in steps[1:]:
        step.depends_on = [] if step.skill == "report" else ["s1"]
    if request.parameters.preparation:
        steps[0].skill = "prepare_cohort"
        steps[0].reason = "保留原分析队列，按同一准备规则重新生成结果。"
        for step in steps[1:]:
            if step.skill == "report":
                step.parameters.preparation = []
            else:
                step.cohort_from = steps[0].id
                step.depends_on = [steps[0].id]
    from .research_context import classify_intent, is_meta_objective

    intent = classify_intent(request.message, request.mode)
    objective = "数据概览与描述性分析" if is_meta_objective(request.message) else request.message
    return AnalysisPlan(
        objective=objective,
        research_theme=objective,
        intent=intent if intent != "explicit" else "guided",
        summary="使用已验证的分析工具完成任务，计算结束后生成可核查报告。"
        if request.include_report
        else "执行数据检查与所选工具，生成结果表和图表。",
        steps=steps,
    )


def create_plan(project_id, request: ChatRequest, answered=None, accepted=None, keep=None):
    """Design a plan via the multi-agent orchestrator.

    `keep` is (plan, origin): the steps stay as they are and only the checks run
    again, so answering a check never costs another round with the model.
    """
    from .agents import orchestrator

    return orchestrator.create_plan(
        project_id, request, answered=answered, accepted=accepted, keep=keep
    )


def sample_alignment(datasets):
    """Identifier overlap the planner can trust; empty when tables cannot be read."""
    try:
        from .sample_alignment import join_contracts

        return join_contracts(datasets)
    except (OSError, ValueError, KeyError):
        return {"tables": [], "alignments": [], "rule": ""}


def plan_schema():
    """The plan shape the model fills in; cards are described in the prompt instead."""
    schema = AnalysisPlan.model_json_schema()
    schema["properties"].pop("clarifications", None)
    for name in ("Clarification", "Choice", "FieldOption"):
        schema.get("$defs", {}).pop(name, None)
    # Code is produced by a later programmer call. Leaving it in the schema
    # makes the planner spend the whole output budget on Python and get cut off.
    program = schema.get("$defs", {}).get("AnalysisProgram", {})
    program.get("properties", {}).pop("code", None)
    return schema


def revise(project_id, plan_id, body):
    """Re-plan from a ready design using the user's free-text adjustment."""
    from .agents import orchestrator

    return orchestrator.revise(project_id, plan_id, body)


def clarify(project_id, plan_id, body):
    from .agents import orchestrator

    return orchestrator.clarify(project_id, plan_id, body)
