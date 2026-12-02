"""Research context: intent separation, theme sanitization, display-only params."""

from yanji.contracts import AnalysisPlan, ResearchAim, ResearchDesign, Step
from yanji.research_context import (
    classify_intent,
    compute_params,
    display_params,
    is_display_only_change,
    is_meta_objective,
    research_theme,
    sanitize_plan_objective,
)


def test_recommend_intent_and_meta_objective():
    assert classify_intent("比较两组差异", "agent") == "explicit"
    assert classify_intent("任意", "recommend") == "recommend"
    assert (
        classify_intent("请根据所选文件及已保存背景，设计最少必要的描述性探索分析。", "agent")
        == "recommend"
    )
    assert is_meta_objective("重新运行组成分析，按新参数生成图表和报告。")


def test_research_theme_prefers_aims_over_meta_message():
    plan = AnalysisPlan(
        objective="请推荐分析",
        summary="探讨锌水平与菌群组成的关联。",
        steps=[Step(id="s1", skill="data_check")],
        research_design=ResearchDesign(
            aims=[
                ResearchAim(
                    id="a1",
                    question="锌水平与肠道菌群组成是否相关？",
                    relation="association",
                    step_ids=["s1"],
                )
            ]
        ),
    )
    theme = research_theme(message="请推荐分析", intent="recommend", plan=plan)
    assert "锌" in theme
    assert "请推荐" not in theme
    sanitize_plan_objective(plan, message="请推荐分析", intent="recommend")
    assert plan.objective == theme
    assert plan.research_theme == theme


def test_display_params_split():
    params = {
        "title": "新标题",
        "palette": "ocean",
        "top_n": 10,
        "group_order": ["A", "B"],
        "variable": "年龄",
        "rank": "species",
    }
    assert display_params(params) == {
        "title": "新标题",
        "palette": "ocean",
        "top_n": 10,
        "group_order": ["A", "B"],
    }
    assert "variable" in compute_params(params)
    assert "title" not in compute_params(params)
    assert is_display_only_change(
        {"variable": "年龄", "title": "旧"},
        {"variable": "年龄", "title": "新", "palette": "earth"},
    )
    assert not is_display_only_change(
        {"variable": "年龄"},
        {"variable": "体重"},
    )
