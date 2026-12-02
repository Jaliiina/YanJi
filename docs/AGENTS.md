# 多智能体分工（规划器 6.0）

研迹把分析规划拆成可协调的角色。模型只做判断与生成；数字、门禁与执行保持确定性。编排器优先让智能体自行消解缺口，只有无法唯一推断的研究判断才问用户。

## 角色

| 角色 | 模块 | 唯一产物 | 不做 |
|------|------|----------|------|
| Orchestrator | `agents/orchestrator.py` | 流程与上场顺序 | 选方法、写代码 |
| Router | `agents/router.py` | 确定性方案 / 分布绑定 | 开放式研究设计 |
| Planner | `agents/planner.py` | `AnalysisPlan`（无 code） | Python、执行 |
| Gatekeeper | `agent.validate_plan` / `checks` | 结构与前提 Blocker | 替用户改问题 |
| Resolver | `agents/resolver.py` | 唯一候选的自动写入 | 有歧义时替用户决策 |
| Design Reviewer | `adaptive.review_design` | approved / feedback | 写代码、专家签核 |
| Programmer | `adaptive.generate` | `program.code` | 改 method / 比较对象 |
| Result Reviewer | `adaptive.review` | 逐项 requirement | 数学证明 |
| Repairer | `graph_repair` + Planner repair | 修订 Plan（code 空） | 偷换研究问题 |
| Clarifier | `clarify.finish` | 可回答卡片 | 另起问答通道 |
| Writer | `agents/writer` / `writing_support` | 报告正文润色 / 文献轨迹 / 草稿 | 改分析数值 |
| Executor | `worker` / `execute` | 运行产物 | 规划决策 |

## 协调策略

1. Agent / Recommend 模式默认走 Planner：依据统一研究上下文（`research_theme`、`project_context`、`input_schemas`、文件关联）编排数据流。Router 仅保留无研究歧义的窄捷径（点名样本、纯字段分布、用户明确改为描述性）；Guided 菜单模式仍可直接出固定技能栈。组间数值比较等开放问题不再由 Router 静默短路。
2. 「还没想好，请推荐分析」使用 `mode=recommend`：由模型基于真实数据发现有价值且可执行的研究问题，禁止把系统/界面指令写成 `objective`。
3. `objective` / `research_theme` 只承载科学主题；图表样式调整走展示重渲染接口，不重新规划。
4. Planner 失败由自身有限重试；Design Review 不通过回 Planner。规划提示词只给抽象算子与契约，不绑定某个测试集案例。
5. Gatekeeper 先检查方法与数据前提，Resolver 仅补全尚未指定且只有唯一候选的参数。用户已指定的字段或比较组无效时保留问题，不替换研究对象；不支持的协变量校正不能自动降级为未校正分析。
6. 分布分析缺单位时默认「单位未知」，不阻断作图。
7. 仍属 `REPLAN_CODES` 的软失败，由 Orchestrator 交给 Planner 修复，而不是立刻甩给用户长文本。
8. 独立样本确认、多样本表歧义、等级顺序、点名样本选择等硬问题，才进入 Clarifier 卡片。
9. 前提或澄清尚未解决时保留方法方案，不调用 Programmer；确认后再生成程序，并进行完整代码检查。执行入口始终要求程序与前提均通过检查。
10. 规划输入提供原始表结构、字段语义候选及文件关联；项目字段画像采用与执行一致的一对一样本主键对齐规则。
11. Writer 依据研究主题、实际结果与文献起草正文；失败时可保留主题种子，但不得交付套话模板。错误写入 `generation_details`，默认不向用户展示内部检索过程。

## 兼容

- HTTP 与 `agent.create_plan` / `clarify` / `revise` 入口不变。
- Skill、队列、沙箱与报告契约不变；`planner_version` 记为 `6.0`。
- 方案记录可含 `agent_trace` / `agent_notes`，便于回看自动消解过程。
