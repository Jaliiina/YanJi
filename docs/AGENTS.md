# 多智能体分工与协调

当前规划记录使用 `planner_version=6.0`。角色由项目内 Python 编排模块协调，共享研究上下文；角色表不是独立部署服务列表。

## 角色契约

| 角色 | 实现入口 | 职责 |
| --- | --- | --- |
| Context | `project_context`、`research_context`、`sample_alignment` | 装配项目背景、科学主题、字段及对齐摘要 |
| Orchestrator | `agents/orchestrator.py` | 决定角色顺序、自动消解与结束条件 |
| Router | `agents/router.py`、`routing.py` | 窄确定性路径、分布绑定及 guided 工具 |
| Planner | `agents/planner.py` | 生成无代码 `AnalysisPlan`，设计方法与数据流 |
| Gatekeeper | `agent.validate_plan/checks` | 确定性结构、字段和统计前提检查 |
| Resolver | `agents/resolver.py` | 只补充未指定且唯一的参数与设置 |
| Design Reviewer | `adaptive.review_design` | 审核方法和目标忠实度，不作专家签核 |
| Programmer | `adaptive.generate` | 按已确认 method / requirements / outputs 生成代码 |
| Result Reviewer | `adaptive.review` | 对照实际产物审核逐项要求 |
| Repairer | `graph_repair`、Planner repair | 保持研究问题修复方法方案或数据流 |
| Clarifier | `clarify.finish`、`plan_inputs` | 生成可回答卡片、处理映射恢复和输入重绑定 |
| Writer | `reports`、`report_writing`、`interpretation`、`writing_support`、`agents/writer` | 首稿、文献证据、章节草稿与兼容润色 |
| Executor | `worker`、`execute`、`program_runner` | 队列、计算、隔离、缓存与产物 |

后端入口相对 `src/yanji/`。Planner 不写 Python，Programmer 不修改研究对象和方法；模型不代替数值计算。

## 协调策略

1. Agent / Recommend 主要交给 Planner，以 `research_theme`、project context、输入结构和文件关联设计研究。Router 仅处理无研究歧义的窄路径；guided 菜单仍可直接使用固定工具。
2. 推荐模式基于真实数据提出科学问题，操作文案不写入 objective。调整方案保留主题；展示参数更新走重渲染。
3. 确定性检查先产生结构和前提问题，Resolver 迭代补全唯一候选；明确指定但无效的字段/组别不能被替换。
4. 可修复的软失败反馈 Planner，必要歧义才形成澄清卡片；独立性、等级顺序、多输入范围和样本映射等需保留真实判断。
5. 分布缺单位可保守标未知；不支持校正不能静默改未校正。
6. 澄清未解决时保留方法方案并延后 Programmer；解决后生成代码并完整检查。
7. 规划方案解析仅清理校验器识别的未知 null 字段，不放宽公开契约。
8. 自动绑定以真实一对一样本主键和覆盖为依据；多候选、碰撞和不完整对齐不能猜测。
9. 程序失败在原方法内有限修复；数据流修复读取实际产物，生产者变更时失效下游。
10. Writer 从实际运行 dossier 撰写科学正文，首次报告即检索文献；失败保留状态和可用材料，不用模板日志充作完成正文。

## 接口与追溯

HTTP 和 `agent.create_plan/clarify/revise` 入口保持稳定；计划记录 `agent_trace/agent_notes`。结构、数据、代码和结果仍受 Pydantic、注册表、系统隔离与产物契约约束。

完整运行的 polish 转入报告重新生成，旧记录才走 `agents.writer` 兼容改写；章节证据草稿另存后由用户采用。当前报告部分数值及原文核对警告不阻断保存，不能把 Writer 检查当成科学结论保证。
