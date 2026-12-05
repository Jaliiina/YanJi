# 系统架构与开发

本文依据当前源码说明本地工作台架构。安装、配置和启动命令见 [README](../README.md)，完整链路见 [功能实现 Pipeline](IMPLEMENTATION_PIPELINE.md)。

## 分层与技术栈

| 层级 | 实现 | 代码入口 |
| --- | --- | --- |
| 工作区 | React 19、TypeScript、Vite、Tailwind CSS；ECharts 交互图 | `frontend/src/main.tsx`、`pages/`、`components/` |
| HTTP 与契约 | Flask Blueprint、Pydantic；`/api/v1` JSON、事件查询与 SSE | `flask_app.py`、`flask_routes.py`、`contracts.py` |
| 数据与语境 | 不可变导入、字段画像、一对一样本对齐、项目背景与研究主题 | `data.py`、`understanding.py`、`sample_alignment.py`、`project_context.py`、`research_context.py` |
| 规划编排 | Router / Planner / Resolver / Clarifier 与方法审核、程序生成 | `agent.py`、`agents/`、`clarify.py`、`adaptive.py` |
| 计算 | 注册工具、动态 Python 程序、步骤子进程与结果绑定 | `skills/`、`program_runner.py`、`execute.py`、`result_inputs.py` |
| 调度与恢复 | SQLite 持久化队列、进程锁、缓存、取消、依赖修复 | `worker.py`、`graph_repair.py` |
| 文献与报告 | 本地 FTS5、PubMed/PMC、证据筛选、科学正文、编辑导出 | `literature.py`、`pubmed.py`、`interpretation.py`、`report_writing.py`、`reports.py`、`writing_support.py` |
| 存储 | SQLAlchemy、SQLite WAL、版本化 JSON 记录与运行文件 | `db.py`、`migrations.py`、`runtime/` |

后端模块路径均相对 `src/yanji/`。模型通过 HTTPX 直连 OpenAI 兼容接口，多角色协调由项目自己的 Python 模块实现。

## 业务状态与版本

`records` 按 kind 保存 project、dataset、plan、run、event、artifact、report、cache、model_call、retrieval、project_paper、writing_draft 等记录。Pydantic 约束边界，聊天文本不等于已执行操作。

原始文件、标准化矩阵、代码、日志、表格、图表和导出物写入运行目录；文献段落单独存于 `runtime/literature.sqlite3`。迁移按版本执行并加进程锁，升级不删除用户库。

方案认可绑定输入版本、字段语义和 study 快照，以指纹检查过期输入。文件重新映射或解释会生成版本；历史运行继续引用自己的输入。

## 规划与执行分离

规划入口为 `agent.create_plan`，内部由 `agents.orchestrator` 协调。自然语言与推荐研究主要走 Planner，窄确定性任务及 guided 工具走固定路径。检查器验证字段、研究前提、工具参数和依赖；唯一候选自动填补，其余进入可回答卡片。

`AnalysisPlan` 中的 `research_design` 关联研究问题与步骤。Planner 输出方法与数据流，Programmer 在前提解决后补充 `AnalysisProgram.code`，用户确认后才运行计算。模型方案解析仅容忍未知且值为 null 的附加字段，其余额外字段和非法值仍须修正。

worker 单消费者领取分析 run，按方案顺序执行；依赖图用于校验与阻断，当前没有并行 DAG 调度。每步骤使用可终止子进程，固定方法调用注册 handler，动态程序进一步进入 macOS Seatbelt 隔离环境。

## 队列、缓存和恢复

任务领取使用 `BEGIN IMMEDIATE`，worker 持有文件锁。每步骤限时 600 秒，约每 0.3 秒检查停止；取消会终止步骤进程组。服务恢复会标记中断任务，并在核对自有进程身份后处理遗留子进程。

缓存键包含数据 ID/来源哈希、整理记录、字段语义、study、工具版本、计算参数、程序、上游绑定与准备器版本；命中还核验产物文件与哈希。展示参数从计算参数中分离；`report` 步骤不使用计算缓存。

恢复保留有效成功步骤，失败只阻断依赖分支。`graph_repair` 依据实际结果表修正数据流；生产者改变时失效其下游结果。详见 [执行恢复](EXECUTION_RECOVERY.md)。

## 文献与报告

本地库导入现有抓取包及 PMC/JATS XML，抽取正文、摘要和表格，排除参考文献列表，建立题名加权 FTS5 索引；DOI/PMID 去重并保留全文优先和内容版本。源目录只读，收藏、标签和备注按项目保存。

`pubmed.py` 使用 NCBI E-utilities 获取题录、摘要与可用 PMC 开放全文。交互检索支持 local / pubmed / auto；auto 优先本地，无本地资料且没有旧文献接口时使用 PubMed。旧 Europe PMC 来源标识转接 PubMed。

导入和交互检索为持久化后台任务，由独立文献消费者处理；主 worker 管理其生命周期。智能检索默认最多八个动作、150 秒预算，调用还有各自超时。取消不能保证立即打断已进行的外部请求。

完整报告主链路为 `compose_report` → 发现提取与解释规划 → PubMed 及项目收藏证据 → dossier → 科学正文 → 引用整理。首次生成即检索文献，保存正文、图表、发现、证据、生成状态和缺口。

按需生成、重新生成和章节起草目前为同步 HTTP 调用；方案中的 report 末步则在 worker 子进程处理。完整运行的 polish 接口转入完整重新生成；旧记录的兼容路径才改写已有章节。文献章节草稿另存，采用后需保存。

首次报告对虚构编号、结构和部分过度解释作阻断；未知图表引用会移除，数值和部分原文核对问题以警告保留。可导出不等于所有结论已核实。编辑使用 revision 检查；重新生成会替换该报告正文，不重新计算数值分析。

## 本地接口与构建

服务监听 loopback，校验 Host 和写请求 Origin。上传入口仅接受表格，产物经生成 ID 访问。动态程序不获得应用数据库和模型密钥，网络和系统子进程受隔离策略约束。

Flask 提供 `frontend/dist`，Node.js 仅用于开发与构建；Vite 默认将 `/api` 代理到本地 8810。前端任务状态由定时刷新恢复，后端另提供 SSE。

完整检查、前端类型生成及模型/文献配置见 [README](../README.md)。
