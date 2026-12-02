"""Scientific dossier report writing — structure and honest failure."""

from yanji.report_writing import (
    build_dossier,
    incomplete_report,
    validate_report_draft,
    write_scientific_report,
)


def test_validate_rejects_instruction_title():
    dossier = {
        "analysis": [],
        "literature": [],
        "findings": [],
        "figures": [],
    }
    try:
        validate_report_draft(
            {
                "title": "请根据所选文件推荐分析",
                "summary": "摘要",
                "sections": [
                    {
                        "id": "purpose",
                        "title": "研究主题",
                        "text": "主题说明。",
                        "artifact_ids": [],
                        "figure_captions": {},
                        "evidence_ids": [],
                        "claims": [],
                    },
                    {
                        "id": "methods",
                        "title": "方法",
                        "text": "方法说明。",
                        "artifact_ids": [],
                        "figure_captions": {},
                        "evidence_ids": [],
                        "claims": [],
                    },
                    {
                        "id": "results",
                        "title": "结果",
                        "text": "结果说明。",
                        "artifact_ids": [],
                        "figure_captions": {},
                        "evidence_ids": [],
                        "claims": [],
                    },
                ],
            },
            dossier,
        )
        assert False, "expected rejection"
    except ValueError as exc:
        assert "操作指令" in str(exc) or "标题" in str(exc)


def test_write_scientific_report_success():
    dossier = build_dossier(
        project={"name": "Demo", "synthetic": False},
        objective="年龄与组成的关系",
        plan={"summary": "描述性分析", "steps": []},
        results=[
            {
                "skill": "composition",
                "status": "success",
                "summary": "完成组成描述",
                "method": "相对丰度排序",
                "metrics": {"samples": 10},
                "artifacts": [],
                "evidence": [],
            }
        ],
        findings=[{"statement": "优势菌相对丰度已描述", "kind": "summary"}],
        contexts=[
            {
                "section_id": "result_0",
                "metrics": {"samples": 10},
                "tables": [],
                "verified_proportions": {},
            }
        ],
        figures=[],
        study_context={},
        literature_evidence=[],
        provenance="demo.tsv",
        warnings=[],
        run_id="run1",
    )

    def model(messages, **kwargs):
        return {
            "title": "年龄相关的菌群组成描述",
            "summary": "对10个样本的组成进行了描述。",
            "sections": [
                {
                    "id": "purpose",
                    "title": "研究主题",
                    "text": "探讨年龄与样本组成特征。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "methods",
                    "title": "材料与方法",
                    "text": "基于相对丰度排序描述组成。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "results",
                    "title": "结果",
                    "text": "共纳入10个样本，完成组成描述。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "discussion",
                    "title": "讨论",
                    "text": "本次为描述性分析，未引入外部文献。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
            ],
        }

    draft, error = write_scientific_report(dossier, model)
    assert error == ""
    assert draft["title"].startswith("年龄")
    assert any(s["id"] == "results" for s in draft["sections"])


def test_incomplete_report_is_honest():
    doc = incomplete_report("研究主题A", "data", "run-x", "模型超时")
    assert doc["sections"][0]["text"] == "研究主题A"
    assert any(s["id"] == "status" for s in doc["sections"])
    assert "重新生成" in next(s for s in doc["sections"] if s["id"] == "status")["text"]


def test_numeric_mismatch_is_warning_not_hard_failure():
    """Full dossier context → model writes; stray method numbers must not kill the draft."""
    dossier = {
        "analysis": [
            {
                "section_hint": "result_0",
                "summary": "n=200",
                "metrics": {"n_samples": 200},
                "highlight_rows": [],
                "table_titles": [],
            }
        ],
        "literature": [],
        "findings": [],
        "figures": [],
        "study_context": {},
        "known_limitations": [],
        "data_provenance": "demo.xlsx · 200 样本",
    }
    draft = validate_report_draft(
        {
            "title": "重金属与症状评分",
            "summary": "纳入200个样本。",
            "sections": [
                {
                    "id": "purpose",
                    "title": "研究主题",
                    "text": "探讨关联。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "methods",
                    "title": "方法",
                    "text": "分析在 Python 3.11 完成，显著性水平 0.05，纳入200例。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "results",
                    "title": "结果",
                    "text": "共纳入200个样本。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "discussion",
                    "title": "讨论",
                    "text": "结果需结合设计解释。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
            ],
        },
        dossier,
    )
    assert draft["sections"]
    assert isinstance(draft.get("validation_warnings"), list)


def test_validate_methods_allows_tool_versions_and_alpha_rules():
    dossier = {
        "analysis": [
            {
                "section_hint": "result_0",
                "summary": "Spearman，n=200，105个组合，0个显著",
                "method": "有效值比例≥0.6且不同取值数≥5；未检出×0.5",
                "metrics": {"n_samples": 200, "n_associations": 105, "n_significant_q05": 0},
                "highlight_rows": [],
                "table_titles": [],
            }
        ],
        "literature": [],
        "findings": [],
        "figures": [],
        "study_context": {},
        "known_limitations": [],
        "data_provenance": "demo.xlsx · 200 样本",
    }
    draft = validate_report_draft(
        {
            "title": "重金属与自闭症严重程度的关联分析",
            "summary": "在200个样本中完成探索性相关分析。",
            "sections": [
                {
                    "id": "purpose",
                    "title": "研究主题",
                    "text": "探讨重金属与自闭症严重程度评分的关系。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "methods",
                    "title": "材料与方法",
                    "text": (
                        "分析在 Python 3.11 环境完成。纳入200例样本，"
                        "对金属与量表评分做 Spearman 相关；显著性水平取 α=0.05，"
                        "并以 Benjamini-Hochberg 法控制 FDR（q<0.05）。"
                    ),
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "results",
                    "title": "结果",
                    "text": "共检验105个组合，未发现 q≤0.05 的关联。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "discussion",
                    "title": "讨论",
                    "text": "本次未检出经多重比较校正后的显著关联，解释需谨慎。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
            ],
        },
        dossier,
    )
    assert next(s for s in draft["sections"] if s["id"] == "methods")["text"]


def test_validate_accepts_rounded_and_threshold_stats():
    dossier = {
        "analysis": [
            {
                "section_hint": "result_0",
                "summary": "Spearman rho=0.368151865，p=2.24e-31，n=200",
                "metrics": {"n_samples": 200, "n_pairs": 18},
                "highlight_rows": [
                    {"feature": "Pb", "rho": 0.368151865, "p": 2.24e-31, "q": 2.24e-31},
                    {"feature": "Hg", "rho": 0.205, "p": 0.03, "q": 0.12},
                ],
                "table_titles": [{"row_count": 18}],
            }
        ],
        "literature": [],
        "findings": [{"statement": "铅与评分正相关 rho=0.368"}],
        "figures": [],
        "study_context": {},
        "known_limitations": [],
        "data_provenance": "demo.xlsx · 200 样本",
    }
    draft = validate_report_draft(
        {
            "title": "重金属与症状评分的关联",
            "summary": "在200个样本中观察到铅相关关联。",
            "sections": [
                {
                    "id": "purpose",
                    "title": "研究主题",
                    "text": "探讨重金属与症状评分。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "methods",
                    "title": "方法",
                    "text": "Spearman 相关，并报告未校正 p。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "results",
                    "title": "主要结果",
                    "text": "铅与评分呈正相关（rho=0.37，p<0.05，n=200）。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "results_secondary",
                    "title": "次要结果",
                    "text": "汞的关联较弱（rho=0.21，p=0.03，q=0.12），未通过多重比较校正。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "discussion",
                    "title": "讨论",
                    "text": "上述关联需结合暴露测量与研究设计解释。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
            ],
        },
        dossier,
    )
    assert any(s["id"] == "results_secondary" for s in draft["sections"])


def test_validate_recovers_paraphrased_claim_text():
    snippet = "Lead exposure is associated with autism severity in children."
    dossier = {
        "analysis": [],
        "literature": [
            {
                "evidence_id": "literature:a",
                "citation_number": 1,
                "snippet": snippet,
            }
        ],
        "findings": [],
        "figures": [],
    }
    body = "既往研究提示铅暴露与自闭症严重程度相关[1]。这为解释本次关联提供了背景。"
    draft = validate_report_draft(
        {
            "title": "重金属与自闭症严重程度的关联",
            "summary": "探索性关联分析。",
            "sections": [
                {
                    "id": "purpose",
                    "title": "研究主题",
                    "text": "探讨重金属与自闭症严重程度。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "methods",
                    "title": "方法",
                    "text": "进行探索性关联分析。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "results",
                    "title": "结果",
                    "text": "观察到若干探索性关联。",
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": [],
                    "claims": [],
                },
                {
                    "id": "discussion",
                    "title": "讨论",
                    "text": body,
                    "artifact_ids": [],
                    "figure_captions": {},
                    "evidence_ids": ["literature:a"],
                    "claims": [
                        {
                            # Paraphrase of the body sentence — previously rejected the whole draft.
                            "text": "既往研究显示铅暴露可能与自闭症严重程度相关[1]。",
                            "evidence_ids": ["literature:a"],
                            "quote": snippet,
                        }
                    ],
                },
            ],
        },
        dossier,
    )
    discussion = next(s for s in draft["sections"] if s["id"] == "discussion")
    assert discussion["claims"]
    assert discussion["claims"][0]["text"] in body


def test_dossier_packs_literature_as_argument_hints_not_pairing_keys():
    dossier = build_dossier(
        project={"name": "Demo", "synthetic": False},
        objective="暴露与结局",
        plan={"summary": "关联分析", "steps": []},
        results=[
            {
                "skill": "association",
                "status": "success",
                "summary": "观察到关联",
                "method": "相关分析",
                "metrics": {"n": 50},
                "artifacts": [],
                "evidence": [],
            }
        ],
        findings=[{"statement": "实体A与结局相关", "kind": "association", "label": "EntityA"}],
        contexts=[{"section_id": "result_0", "metrics": {"n": 50}, "tables": []}],
        figures=[],
        study_context={},
        literature_evidence=[
            {
                "id": "literature:demo",
                "citation_number": 1,
                "statement": "Demo paper",
                "values": {
                    "title": "Demo paper",
                    "year": 2020,
                    "journal": "Demo J",
                    "snippet": "EntityA modulates pathway X in a mouse model.",
                    "matched_finding": "实体A与结局相关",
                    "evidence_scope": "explanatory",
                    "support_quote": "EntityA modulates pathway X",
                    "support_reason": "功能线索，属间接外推",
                    "search_role": "function",
                    "pmid": "123",
                },
                "parameters": {"source": "literature"},
            }
        ],
        provenance="demo.tsv",
        warnings=[],
        run_id="run1",
    )
    assert dossier["writing_version"] >= 7
    assert dossier["guidance"]["argument_first_then_cite"] is True
    assert dossier["guidance"]["literature_hints_are_not_entailment"] is True
    lit = dossier["literature"][0]
    assert lit["retrieval_hint"] == "实体A与结局相关"
    assert lit["support_quote"].startswith("EntityA")
    assert "matched_finding" not in lit
    assert "REPORT_SYSTEM" not in str(dossier)
