"""Scientific report writing from a research dossier — not template filling of skill logs."""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation, Overflow

from .discussion import WRITING_VERSION

REPORT_SYSTEM = """你是资深科研作者，根据真实分析证据撰写可发表水准的研究报告。
读者具有科研背景，但不一定熟悉本次具体方法。写作参照高质量研究论文：问题清晰、证据扎实、叙事连贯、措辞克制、阅读顺畅。

你的任务不是润色计算日志，也不是按工具执行顺序填空，更不是把每个结果配一篇文献。你要：
1. 理解研究问题、数据语义、实际完成的方法与结果；
2. 自主识别真正有研究价值的发现，忽略普通中间产物；
3. 自主决定标题、章节结构、重点取舍、图表选用与讨论深度；
4. 先形成科学论述，再按论述需要选用文献；没有可靠证据时缩小结论强度，绝不虚构引用或机制。

一、可读性（专业 ≠ 高密度堆砌）
- 先写核心观点，再用必要统计量与文献支撑；不要把多个数字、变量名和术语塞进同一长句。
- 每个自然段围绕一个相对完整的科学观点；用空行分段，按研究内容自然分层，不为凑段数或固定句式而切分。
- 重要发现优先展开；次要结果可简要概括并指向图表，避免并列信息连续堆积。
- 句子自然、连贯，避免明显的模型生成痕迹、口号式过渡和机械并列。

二、章节职责（允许按任务调整结构，但避免互相复述）
- 摘要（summary）：简洁概括研究目的、主要方法、核心发现与有限结论；不要罗列大量具体统计量，通常不写文献引用。
- 背景/目的：说明科学问题与研究对象，不要提前展开全部结果。
- 方法：写实际做了什么（材料、比较、处理、统计口径）；不写执行日志或工具目录。
- 结果：围绕实际发现组织，突出方向、效应、统计证据与图表；不要按技能名或步骤编号铺陈。
- 讨论：在结果之上解释科学意义、可能机制/测量学含义、已有证据及值得关注的问题；不要重新复述整段结果数字。
- 结论（如需要）：凝练回答研究问题；不要完整重复摘要或结果。
- 局限：只写真正影响解读的事实，不堆砌免责声明。

三、科学讨论怎么写
- 先理解本次核心发现，再判断哪些内容值得讨论；可综合多个相关发现，也可深入某一个独立发现。
- 值得讨论的内容包括：发现之间的联系、共同功能或过程、现象可能涉及的生物学/测量学解释、为何值得关注、文献能提供的解释、研究间差异的可能原因、对当前问题的意义。
- 不要写成“结果A—文献B—一致/相反”的逐条匹配；也不要为了显得深刻而强行构造无证据的机制。
- 所有解释必须建立在真实分析结果与可靠文献证据上。

四、文献使用
- 文献用于支持论述、解释发现、提供必要领域知识，而不是证明“别人也报过相似结果”。
- 按论述需要选用：功能与机制、代谢/通路、疾病过程、实验证据、方法学依据、结果差异原因等。
- 引用自然融入叙事；避免反复使用“与某研究一致/相反”“某研究也发现”等套话，确有比较价值时可以自然使用。
- literature 中的 retrieval_hint / matched_finding / evidence_scope 只是检索提示，不证明该文能支持当前句子。
- 必须判断摘要中的具体证据能否支持当前论述，并区分直接证据、间接证据与背景知识；不要混淆不同结局、人群、测量方式或证据类型。
- 不为凑引用数量引入弱相关文献；证据不足时减少或改写论述。
- 正文引用用 [编号]，编号必须来自 literature.citation_number。

五、表述准确性
- 统计不显著 ≠ 不存在关联；探索性关联 ≠ 已证实发现；相关 ≠ 因果。
- 不混淆指标、量表维度、变量含义与研究结局。
- 不用间接证据支撑过强结论；没有充分依据时不臆测其他研究的方法学问题。
- 结论强度与证据匹配；发现有限时如实呈现其实际价值，不过度解读。
- 数字优先使用 dossier 的 findings、metrics、tables；允许合理四舍五入与比例换算。
- synthetic 为 true 时必须写明数据是合成的，不得写成真实患者、临床试验或已确认的生物学发现。
- 没有趋势或剂量反应检验时，不写剂量依赖、剂量反应或剂量趋势。
- literature 为空时不写药理、生理机制、稳态缓冲或致病机制。
- 不引入 dossier 中没有的单位。Wilcoxon 或符号秩结果不写成“统计上稳健”或“适用于任意分布”。

六、图表与结构
- 标题必须是科学主题，不能是操作指令或任务名。
- 正文只放有表达价值的图表；大表与中间矩阵在补充说明中提示见复现包。
- 图注说明对象、比较/统计与可见模式，不要复述技能摘要。
- 不要输出空章节；results 可用一节或多节，但不要按每个计算步骤机械拆分。

只返回 JSON：
{
  "title": "科学报告标题",
  "summary": "摘要：目的、方法要点、核心发现与有限结论（通常无引用）",
  "sections": [
    {
      "id": "purpose|methods|results|discussion|conclusion|limitations|自定义英文短id",
      "title": "中文章节标题",
      "text": "正文自然段（段间空行），讨论/背景可含[1]引用",
      "artifact_ids": ["选用的png产物ID"],
      "figure_captions": {"artifact_id": "专业图注"},
      "evidence_ids": ["literature:..."],
      "claims": [{"text":"必须逐字复制自该节text中含[n]的句子","evidence_ids":["literature:..."],"quote":"必须逐字复制自对应snippet的连续原文"}]
    }
  ],
  "supplement_note": "一句说明完整表格与中间产物见复现包（可空）"
}
claims 仅覆盖真正引用文献的句子；claims.text 必须是章节 text 的原文子串；无文献时 claims 与引用均可为空。
"""


def build_dossier(
    *,
    project,
    objective,
    plan,
    results,
    findings,
    contexts,
    figures,
    study_context,
    literature_evidence,
    provenance,
    warnings,
    run_id,
):
    """Pack the evidence the writer needs — richer than skill one-liners."""
    from .skills.registry import CATALOG

    analysis = []
    for index, result in enumerate(results):
        if result.get("skill") in {"report", "data_check"} and len(results) > 1:
            continue
        if result.get("status") in {"failed", "skipped"}:
            analysis.append(
                {
                    "section_hint": f"result_{index}",
                    "skill": result.get("skill"),
                    "skill_name": CATALOG[result["skill"]].name
                    if result.get("skill") in CATALOG
                    else result.get("skill"),
                    "status": result.get("status"),
                    "summary": result.get("summary", ""),
                    "method": result.get("method", ""),
                }
            )
            continue
        context = next((c for c in contexts if c.get("section_id") == f"result_{index}"), {})
        # Keep only the most informative rows so the writer narrates findings,
        # not an inventory of every ranked statistic.
        ranked = _ranked_highlights(context.get("tables") or [], limit=12)
        pngs = [
            {"id": a["id"], "title": a.get("title", "")}
            for a in result.get("artifacts", [])
            if a.get("artifact_type") == "png"
        ]
        raw_metrics = {
            key: value
            for key, value in (result.get("metrics") or {}).items()
            if key != "attempts" and isinstance(value, (int, float, str, bool))
        }
        analysis.append(
            {
                "section_hint": f"result_{index}",
                "skill": result.get("skill"),
                "skill_name": CATALOG[result["skill"]].name
                if result.get("skill") in CATALOG
                else result.get("skill"),
                "status": result.get("status"),
                "summary": result.get("summary", ""),
                "method": result.get("method", ""),
                "metrics": {**(context.get("metrics") or {}), **raw_metrics},
                "warnings": result.get("warnings") or [],
                "correction": context.get("correction"),
                "verified_proportions": context.get("verified_proportions") or {},
                "highlight_rows": ranked,
                "available_figures": pngs,
                "table_titles": [
                    {
                        "artifact_id": t.get("artifact_id"),
                        "title": t.get("title"),
                        "row_count": t.get("row_count"),
                    }
                    for t in context.get("tables") or []
                ],
            }
        )
    literature = []
    for entry in literature_evidence:
        values = entry.get("values") or {}
        literature.append(
            {
                "evidence_id": entry["id"],
                "citation_number": entry.get("citation_number"),
                "title": values.get("title") or entry.get("statement"),
                "year": values.get("year"),
                "journal": values.get("journal"),
                "snippet": (values.get("snippet") or "")[:4000],
                "pmid": values.get("pmid") or values.get("remote_id"),
                # Retrieval association only — does not authorize cite-after-finding pairing.
                "retrieval_hint": values.get("matched_finding") or "",
                "evidence_scope": values.get("evidence_scope") or "",
                "support_quote": (values.get("support_quote") or "")[:800],
                "support_reason": (values.get("support_reason") or "")[:800],
                "search_role": values.get("search_role") or "",
            }
        )
    return {
        "writing_version": WRITING_VERSION,
        "project_name": project.get("name"),
        "synthetic": bool(project.get("synthetic")),
        "research_theme": objective,
        "plan_summary": (plan or {}).get("summary") or "",
        "plan_steps": [
            {
                "id": s.get("id"),
                "skill": s.get("skill"),
                "reason": s.get("reason"),
            }
            for s in (plan or {}).get("steps", [])
            if isinstance(s, dict) and s.get("skill") not in {"report", "data_check"}
        ][:12],
        "study_context": study_context or {},
        "findings": findings or [],
        "analysis": analysis,
        "figures": figures or [],
        "literature": literature,
        "known_limitations": warnings or [],
        "data_provenance": provenance,
        "run_id": run_id,
        "guidance": {
            "prefer_finding_driven_structure": True,
            "omit_empty_sections": True,
            "body_tables_only_if_explanatory": True,
            "full_matrices_belong_in_repro_package": True,
            "argument_first_then_cite": True,
            "one_idea_per_paragraph": True,
            "avoid_section_repetition": True,
            "analysis_is_evidence_not_outline": True,
            "literature_hints_are_not_entailment": True,
            "note": (
                "analysis 与 findings 是证据来源，不是报告大纲；"
                "literature.retrieval_hint 仅表示检索关联，不授权逐条配对引用。"
            ),
        },
    }


def _ranked_highlights(tables, limit=8):
    rows = []
    for table in tables:
        for row in table.get("rows") or []:
            score = _row_priority(row)
            rows.append({"table": table.get("title"), "score": score, "row": row})
    rows.sort(key=lambda item: item["score"])
    return [{"table": item["table"], **item["row"]} for item in rows[:limit]]


def _row_priority(row):
    for key in ("q", "p", "pvalue", "padj"):
        if key in row:
            try:
                value = float(row[key])
                if value == value:
                    return value
            except (TypeError, ValueError):
                continue
    return 1.0


def write_scientific_report(dossier, model_json, key_numbers=None):
    """Ask the model to author a full scientific report from the dossier.

    The dossier is the context. Hard failures are reserved for broken structure or
    fabricated literature IDs — not ordinary academic wording or method detail.
    """
    from .agent import ModelError

    messages = [
        {"role": "system", "content": REPORT_SYSTEM},
        {"role": "user", "content": json.dumps(dossier, ensure_ascii=False)},
    ]
    last_error = ""
    for attempt in range(2):
        response = None
        try:
            response = model_json(messages, timeout=120, thinking=False)
            draft = validate_report_draft(response, dossier, key_numbers=key_numbers)
            notes = "；".join(draft.pop("validation_warnings", []) or [])
            return draft, notes
        except (ValueError, KeyError, TypeError, AttributeError, ModelError) as exc:
            last_error = str(exc)
            if isinstance(exc, ModelError) or attempt == 1:
                break
            messages.extend(
                [
                    {"role": "assistant", "content": json.dumps(response, ensure_ascii=False)},
                    {
                        "role": "user",
                        "content": (
                            "上一稿结构或文献引用未通过。请基于同一 dossier 重写完整 JSON："
                            "只使用已提供文献；无文献则不要编造引用；不要输出空章节。"
                            "反馈：" + last_error[:1500]
                        ),
                    },
                ]
            )
    return None, last_error[:800]


_DOSE_CLAIM = re.compile(r"剂量依赖|剂量反应|剂量趋势")
_MECHANISM_CLAIM = re.compile(r"药理|生理机制|稳态缓冲|致病机制")
_UNIT_CLAIM = re.compile(r"g/L|mg/dL|mmol/L|mmHg|μg/mL|µg/mL|ng/mL")
_SYNTHETIC_AS_REAL = re.compile(r"患者|临床试验|真实生物学|临床发现")
_WILCOXON_OVERCLAIM = re.compile(r"统计上稳健|任意分布")


def _interpretation_violations(text, dossier):
    """Reject claims the analysis evidence does not support. Legal zeros are not claims."""
    problems = []
    evidence = json.dumps(dossier, ensure_ascii=False)
    if (
        dossier.get("synthetic")
        and _SYNTHETIC_AS_REAL.search(text)
        and "合成" not in text
    ):
        problems.append("合成数据必须标明合成，不能写成真实患者、临床试验或已确认发现。")
    if _DOSE_CLAIM.search(text) and not re.search(r"Jonckheere|趋势检验|trend", evidence, re.I):
        problems.append("未做趋势或剂量反应检验，不能写剂量依赖或剂量反应。")
    if _MECHANISM_CLAIM.search(text) and not dossier.get("literature"):
        problems.append("没有文献证据时不能写药理、生理或致病机制。")
    invented = []
    for unit in _UNIT_CLAIM.findall(text):
        if unit not in evidence and unit not in invented:
            invented.append(unit)
    if invented:
        problems.append("单位未出现在分析证据中：" + "、".join(invented))
    if re.search(r"Wilcoxon|符号秩", text) and _WILCOXON_OVERCLAIM.search(text):
        problems.append("Wilcoxon 或符号秩结果不能写成统计上稳健或适用于任意分布。")
    return problems


def validate_report_draft(response, dossier, key_numbers=None):
    """Validate structure and literature authenticity. Numeric mismatches are warnings only."""
    if not isinstance(response, dict):
        raise ValueError("报告输出必须是 JSON 对象")
    title = response.get("title")
    summary = response.get("summary")
    sections = response.get("sections")
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        raise ValueError("报告标题无效")
    if _looks_like_instruction(title):
        raise ValueError("报告标题不能是操作指令或任务名")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 4000:
        raise ValueError("摘要无效")
    if not isinstance(sections, list) or not sections:
        raise ValueError("缺少章节")
    allowed_artifacts = {
        fig["id"]
        for item in dossier.get("analysis") or []
        for fig in item.get("available_figures") or []
    }
    allowed_evidence = {item["evidence_id"] for item in dossier.get("literature") or []}
    snippets = {
        item["evidence_id"]: item.get("snippet") or "" for item in dossier.get("literature") or []
    }
    allowed_numbers = key_numbers or collect_key_numbers(dossier)
    number_contexts = _number_contexts(dossier)
    warnings = []
    missing = _unsupported_numbers(summary, allowed_numbers, number_contexts, section_id="summary")
    if missing:
        warnings.append("摘要出现分析证据中未直接出现的数值：" + missing)
    blocked = _interpretation_violations(summary, dossier)
    if blocked:
        raise ValueError("摘要超出证据：" + "；".join(blocked))
    normalized = []
    seen = set()
    for section in sections:
        if not isinstance(section, dict):
            raise ValueError("章节格式错误")
        identity = section.get("id")
        heading = section.get("title")
        text = section.get("text")
        if not isinstance(identity, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", identity):
            raise ValueError("章节 ID 无效")
        if identity in seen:
            raise ValueError("章节 ID 重复")
        seen.add(identity)
        if not isinstance(heading, str) or not heading.strip() or len(heading) > 200:
            raise ValueError(f"章节{identity}标题无效")
        if not isinstance(text, str) or not text.strip() or len(text) > 20000:
            raise ValueError(f"章节{identity}正文无效")
        artifact_ids = section.get("artifact_ids") or []
        captions = section.get("figure_captions") or {}
        evidence_ids = section.get("evidence_ids") or []
        claims = section.get("claims") or []
        missing = _unsupported_numbers(
            text, allowed_numbers, number_contexts, claims=claims, section_id=identity
        )
        if missing:
            warnings.append(f"章节{identity}出现分析证据中未直接出现的数值：" + missing)
        blocked = _interpretation_violations(text, dossier)
        if blocked:
            raise ValueError(f"章节{identity}超出证据：" + "；".join(blocked))
        if not isinstance(artifact_ids, list) or set(artifact_ids) - allowed_artifacts:
            # Unknown figure refs: drop instead of killing the whole draft.
            artifact_ids = [aid for aid in artifact_ids if aid in allowed_artifacts]
            warnings.append(f"章节{identity}移除了未知图表引用")
        if not isinstance(captions, dict):
            captions = {}
        captions = {
            key: value
            for key, value in captions.items()
            if key in artifact_ids
            and isinstance(value, str)
            and value.strip()
            and len(value) <= 2000
        }
        for key, caption in list(captions.items()):
            cap_missing = _unsupported_numbers(
                caption, allowed_numbers, number_contexts, section_id=identity
            )
            if cap_missing:
                warnings.append("图注出现分析证据中未直接出现的数值：" + cap_missing)
        if not isinstance(evidence_ids, list):
            evidence_ids = []
        evidence_ids = [eid for eid in evidence_ids if eid in allowed_evidence]
        if not isinstance(claims, list):
            claims = []
        citation_of = {
            item["evidence_id"]: item.get("citation_number")
            for item in dossier.get("literature") or []
            if item.get("evidence_id")
        }
        checked_claims = _recover_claims(
            claims, text, evidence_ids, snippets, citation_of=citation_of
        )
        cited = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
        available = {
            item["citation_number"]
            for item in dossier.get("literature") or []
            if item.get("citation_number") and item["evidence_id"] in evidence_ids
        }
        if cited - available:
            # Fabricated citation index — hard fail; model must not invent [n].
            raise ValueError(f"章节{identity}正文引用编号与所选文献不一致")
        if cited and not checked_claims:
            warnings.append(f"章节{identity}文献引用句未能完成原文核对，已保留正文编号")
        normalized.append(
            {
                "id": identity,
                "title": heading.strip(),
                "text": text.strip(),
                "artifact_ids": list(dict.fromkeys(artifact_ids)),
                "figure_captions": captions,
                "evidence_ids": list(dict.fromkeys(evidence_ids)),
                "claims": checked_claims,
            }
        )
    required_families = {"purpose", "methods", "results", "discussion"}
    present = {s["id"].split("_")[0] for s in normalized}
    # Accept results_main etc. as results family.
    present |= {s["id"] for s in normalized if s["id"].startswith("results")}
    if "results" not in present and not any(s["id"].startswith("results") for s in normalized):
        if "result" in present:
            pass
        else:
            # At least one results-like section by title keywords if id is custom.
            if not any("结果" in s["title"] for s in normalized):
                raise ValueError("报告缺少结果章节")
    if "purpose" not in {s["id"] for s in normalized} and not any(
        s["id"] in {"purpose", "background", "introduction"} for s in normalized
    ):
        if not any(k in s["title"] for s in normalized for k in ("主题", "背景", "目的")):
            raise ValueError("报告缺少研究主题/背景章节")
    if "methods" not in {s["id"] for s in normalized} and not any(
        "方法" in s["title"] for s in normalized
    ):
        raise ValueError("报告缺少方法章节")
    del required_families  # documented intent only
    supplement = response.get("supplement_note") or ""
    if supplement and (not isinstance(supplement, str) or len(supplement) > 1000):
        raise ValueError("补充说明过长")
    return {
        "title": title.strip(),
        "summary": summary.strip(),
        "sections": normalized,
        "supplement_note": supplement.strip() if isinstance(supplement, str) else "",
        "validation_warnings": warnings[:8],
    }


def collect_key_numbers(dossier):
    """Numbers the writer may legitimately use, including derived percentages."""
    from .agents.writer import _numbers

    blobs = [
        dossier.get("research_theme"),
        dossier.get("plan_summary"),
        dossier.get("data_provenance"),
        json.dumps(dossier.get("findings") or [], ensure_ascii=False),
        json.dumps(dossier.get("analysis") or [], ensure_ascii=False),
        json.dumps(dossier.get("figures") or [], ensure_ascii=False),
        json.dumps(dossier.get("study_context") or {}, ensure_ascii=False),
        json.dumps(dossier.get("known_limitations") or [], ensure_ascii=False),
    ]
    allowed = _numbers("\n".join(str(x) for x in blobs if x))
    # Literature metadata (year / PMID) may appear in prose without being study stats.
    for item in dossier.get("literature") or []:
        allowed |= _numbers(
            " ".join(
                str(item.get(key) or "")
                for key in ("year", "pmid", "citation_number", "title", "journal")
            )
        )
    # Always allow common derived percentages from verified proportions already in analysis.
    extras = set()
    percents = [number for number, percent in allowed if percent]
    for number, percent in list(allowed):
        try:
            if percent:
                extras.add((number / Decimal(100), False))
            else:
                extras.add((number * Decimal(100), True))
        except (InvalidOperation, Overflow):
            continue
    # Percentage-point gaps between two observed percents (e.g. 64.6% − 39.6% → 25).
    for i, left in enumerate(percents):
        for right in percents[i + 1 :]:
            gap = abs(left - right)
            extras.add((gap, False))
            # Common one-decimal rounding of the gap.
            try:
                extras.add((gap.quantize(Decimal("0.1")), False))
            except InvalidOperation:
                pass
            try:
                extras.add((gap.quantize(Decimal("1")), False))
            except InvalidOperation:
                pass
    # Conventional alpha cutoffs used in "p<0.05" style reporting, not as invented stats.
    for alpha in ("0.05", "0.01", "0.001", "0.1"):
        extras.add((Decimal(alpha), False))
    return allowed | extras


def _number_contexts(dossier):
    """Rebuild lightweight table contexts so p/q inequalities can be checked."""
    contexts = []
    for item in dossier.get("analysis") or []:
        rows = item.get("highlight_rows") or []
        if not rows:
            continue
        contexts.append(
            {
                "section_id": item.get("section_hint"),
                "tables": [
                    {
                        "title": "highlights",
                        "rows": rows,
                        "truncated": len(rows)
                        < int(
                            (item.get("table_titles") or [{}])[0].get("row_count") or len(rows) + 1
                        ),
                    }
                ],
            }
        )
    return contexts


def _strip_tool_versions(text):
    """Drop runtime/tool versions — they are not study measurements."""
    text = str(text or "")
    text = re.sub(
        r"(?i)\b(?:python|r|matlab|stata|spss|julia|pandas|numpy|scipy|sklearn|"
        r"scikit-learn|torch|pytorch|tensorflow|biopython|qiime2?|mothur|vegan|"
        r"ggplot2?|dplyr|statsmodels|pingouin)\s*[vV]?\s*\d+(?:\.\d+){0,3}\b",
        " ",
        text,
    )
    text = re.sub(r"(?i)\b(?:version|ver\.?|v)\s*\d+(?:\.\d+){1,3}\b", " ", text)
    text = re.sub(r"(?i)\b\d+(?:\.\d+){1,3}\s*版\b", " ", text)
    return text


def _strip_method_rule_numbers(text):
    """Method sections state analysis rules; cutoffs are not observed statistics."""
    text = str(text or "")
    text = re.sub(
        r"(?i)(?:显著性(?:水平|阈值|标准)|检验水准|alpha|α|FDR|BH|Benjamini[-–—]?Hochberg)"
        r"[^。；;\n]{0,24}?(?:p|q|α|alpha)?\s*[<≤＜]=?\s*0\.0?\d+",
        "统计判定阈值",
        text,
    )
    text = re.sub(
        r"(?i)(?:阈值|水平|标准|取|设为|设定为|定义为)[^。；;\n]{0,12}?(?:α|alpha|p|q)\s*[=＝]?\s*0\.0?\d+",
        "统计判定阈值",
        text,
    )
    text = re.sub(
        r"(?i)(?:双侧|单侧)\s*(?:检验)?",
        " ",
        text,
    )
    return text


def _study_numeric_text(text, claims=None, *, section_id=""):
    """Remove citation markers, tool versions, and literature-attributed sentences."""
    study = _strip_tool_versions(re.sub(r"\[\d+\]", "", str(text or "")))
    for claim in claims or []:
        claim_text = ""
        if isinstance(claim, dict):
            claim_text = str(claim.get("text") or "")
        if claim_text:
            study = study.replace(claim_text, " ")
    identity = (section_id or "").split("_")[0]
    if identity in {"methods", "purpose", "background", "introduction", "limitations"}:
        study = _strip_method_rule_numbers(study)
    return study


def _section_numbers_ok(text, allowed, contexts, claims=None, section_id=""):
    from .agents.writer import _checked_numbers

    return _checked_numbers(
        _study_numeric_text(text, claims, section_id=section_id), allowed, contexts
    )


def _unsupported_numbers(text, allowed, contexts, claims=None, section_id=""):
    from .agents.writer import _number_supported, _numbers

    study = _study_numeric_text(text, claims, section_id=section_id)
    if _section_numbers_ok(text, allowed, contexts, claims=claims, section_id=section_id):
        return ""
    missing = {
        str(value[0]) + ("%" if value[1] else "")
        for value in _numbers(study)
        if not _number_supported(value, allowed)
    }
    return ", ".join(sorted(missing)[:12]) or "（阈值或格式无法核对）"


def incomplete_report(objective, provenance, run_id, error, analysis_summaries=None):
    """Honest incomplete document — never fake a finished scientific report."""
    summaries = [
        summary.strip()[:2000]
        for summary in analysis_summaries or []
        if isinstance(summary, str) and summary.strip()
    ]
    sections = [
        {
            "id": "purpose",
            "title": "研究主题",
            "text": (objective or "").strip()[:2000],
            "artifact_ids": [],
            "figure_captions": {},
            "evidence_ids": [],
            "claims": [],
        },
        {
            "id": "status",
            "title": "报告生成状态",
            "text": (
                "专业报告正文尚未完成。分析结果与图表已保留，可在不重跑计算的情况下重新生成报告。"
                + ((" 原因：" + error) if error else "")
            )[:2000],
            "artifact_ids": [],
            "figure_captions": {},
            "evidence_ids": [],
            "claims": [],
        },
    ]
    if summaries:
        sections.append(
            {
                "id": "analysis_outputs",
                "title": "附录：计算摘要（未经科学解读）",
                "text": "\n".join(summaries)[:12000],
                "artifact_ids": [],
                "figure_captions": {},
                "evidence_ids": [],
                "claims": [],
            }
        )
    sections.extend(
        [
            {
                "id": "inputs",
                "title": "附录：数据来源",
                "text": provenance,
                "artifact_ids": [],
                "figure_captions": {},
                "evidence_ids": [],
                "claims": [],
            },
            {
                "id": "reproduction",
                "title": "附录：复现信息",
                "text": f"运行编号：{run_id}\n完整结果表与中间产物见分析复现包。",
                "artifact_ids": [],
                "figure_captions": {},
                "evidence_ids": [],
                "claims": [],
            },
        ]
    )
    return {
        "title": (objective or "研究报告")[:200],
        "summary": "",
        "sections": sections,
        "supplement_note": "",
    }


def _looks_like_instruction(text):
    return bool(
        re.search(
            r"请根据|重新运行|按新参数|还没想好|请推荐|生成图表|不要推测|批量检验",
            text,
        )
    )


def _collapse_ws(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _find_in_text(needle, haystack):
    """Exact match first; otherwise locate by whitespace-normalized equality."""
    if not needle:
        return ""
    if needle in haystack:
        return needle
    compact_needle = _collapse_ws(needle)
    if not compact_needle:
        return ""
    parts = re.split(r"(?<=[。！？；\n])", haystack)
    for part in parts:
        if _collapse_ws(part) == compact_needle:
            return part.strip()
        if compact_needle in _collapse_ws(part) and len(compact_needle) >= 12:
            return part.strip()
    # Whole-text normalized containment → keep the original needle only if exact
    # normalized form appears; otherwise fail recovery.
    if compact_needle in _collapse_ws(haystack):
        return compact_needle
    return ""


def _find_quote(quote, snippet):
    if not quote:
        return ""
    if quote in snippet:
        return quote
    compact = _collapse_ws(quote)
    snippet_compact = _collapse_ws(snippet)
    if compact and compact in snippet_compact:
        # Return the compact form; downstream only needs membership against snippet.
        # Prefer returning a real substring from the original snippet when possible.
        pattern = re.escape(compact).replace(r"\ ", r"\s+")
        match = re.search(pattern, snippet, flags=re.S)
        return match.group(0) if match else compact
    return ""


def _sentence_with_citation(text, number):
    marker = f"[{int(number)}]"
    if marker not in text:
        return ""
    for part in re.split(r"(?<=[。！？；\n])", text):
        if marker in part:
            return part.strip()
    return ""


def _recover_claims(claims, text, evidence_ids, snippets, citation_of=None):
    """Accept exact claims; repair minor mismatches; drop irreparable ones."""
    recovered = []
    evidence_ids = list(evidence_ids or [])
    citation_of = citation_of or {}
    for claim in claims or []:
        if not isinstance(claim, dict):
            continue
        claim_text = str(claim.get("text") or "")
        quote = str(claim.get("quote") or "")
        claim_ids = claim.get("evidence_ids") or []
        if not isinstance(claim_ids, list) or not claim_ids:
            continue
        if set(claim_ids) - set(evidence_ids):
            continue
        matched_text = _find_in_text(claim_text, text)
        if not matched_text:
            # Model often paraphrases claim.text; recover from the cited sentence.
            numbers = [int(n) for n in re.findall(r"\[(\d+)\]", claim_text)]
            if not numbers:
                numbers = [
                    citation_of[eid] for eid in claim_ids if isinstance(citation_of.get(eid), int)
                ]
            for number in numbers:
                sentence = _sentence_with_citation(text, number)
                if sentence:
                    matched_text = sentence
                    break
        if not matched_text:
            continue
        matched_quote = ""
        quote_ok = True
        for eid in claim_ids:
            found = _find_quote(quote, snippets.get(eid, ""))
            if not found:
                quote_ok = False
                break
            matched_quote = found
        if not quote_ok:
            continue
        recovered.append(
            {
                "text": matched_text,
                "evidence_ids": list(dict.fromkeys(claim_ids)),
                "quote": matched_quote,
                "review_status": "pending",
            }
        )
    return recovered
