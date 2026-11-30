"""Named multi-agent roles for YanJi planning and execution."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Role:
    name: str
    title: str
    owns: str
    never: str


ROLES = {
    "orchestrator": Role(
        name="orchestrator",
        title="编排器",
        owns="流程顺序、谁上场、何时结束",
        never="选方法、写代码、改原始数据",
    ),
    "context": Role(
        name="context",
        title="语境装配",
        owns="snapshot、字段概况、对齐摘要",
        never="规划、澄清文案、推断",
    ),
    "router": Role(
        name="router",
        title="确定性路由",
        owns="命名样本、组×数值、分布绑定、guided 菜单",
        never="自定义程序、开放式研究设计",
    ),
    "planner": Role(
        name="planner",
        title="研究规划",
        owns="AnalysisPlan（无 code）、澄清意向",
        never="Python 代码、执行、改原始文件",
    ),
    "gatekeeper": Role(
        name="gatekeeper",
        title="方案门禁",
        owns="结构校验与前提 Blocker",
        never="替用户改研究问题、调用模型",
    ),
    "resolver": Role(
        name="resolver",
        title="自动消解",
        owns="唯一候选参数/设置的自动写入",
        never="在有歧义时替用户做研究判断",
    ),
    "design_reviewer": Role(
        name="design_reviewer",
        title="方案忠实度",
        owns="custom/多目标方案的 approved/feedback",
        never="写代码、当专家签核",
    ),
    "programmer": Role(
        name="programmer",
        title="分析程序员",
        owns="AnalysisProgram.code",
        never="改 method/requirements/比较对象",
    ),
    "result_reviewer": Role(
        name="result_reviewer",
        title="结果忠实度",
        owns="运行后逐项 requirement 审核",
        never="数学证明、专家签核",
    ),
    "repairer": Role(
        name="repairer",
        title="数据流修复",
        owns="失败后修订 Plan（code 留空）",
        never="偷换研究问题或统计家族",
    ),
    "clarifier": Role(
        name="clarifier",
        title="澄清面",
        owns="无法自动消解时的可回答卡片",
        never="另起一套问答通道",
    ),
    "writer": Role(
        name="writer",
        title="文献与写作",
        owns="研究报告正文润色、文献轨迹、带引用草稿",
        never="改分析数值或方案步骤",
    ),
    "executor": Role(
        name="executor",
        title="执行器",
        owns="队列、子进程、Skill、沙箱、缓存",
        never="规划与澄清决策",
    ),
}

# Blockers the resolver may settle without asking the user when the choice is unique
# or the safe default is already product policy.
AUTO_CODES = frozenset(
    {
        "group_column_missing",
        "groups_unselected",
        "table_missing",
        "variable_missing",
        "variable_unusable",
        "group_by_missing",
        "group_by_invalid",
        "samples_ungrouped",
        "columns_invalid",
        "not_continuous",
        "columns_unusable",
        "fields_invalid",
    }
)

# Still need a human when these remain after auto-resolve / planner repair.
HARD_CODES = frozenset(
    {
        "independence_unconfirmed",
        "several_inputs",
        "samples_unmatched",
        "samples_unknown",
        "samples_required",
        "groups_too_small",
        "repeated_subjects",
        "design_unsupported",
        "file_missing",
        "needs_order",
    }
)

# Feed back to the planner instead of a free-text redesign card when possible.
REPLAN_CODES = frozenset(
    {
        "other",
        "brand_new",
        "repeated_subjects",
        "design_unsupported",
        "groups_too_small",
    }
)
