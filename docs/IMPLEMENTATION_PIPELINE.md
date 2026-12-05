# 功能实现 Pipeline 与源码索引

本文按当前代码描述数据、规划、计算、文献与报告链路。历史静态流程图不作为当前实现依据。

## 数据进入研究方案

| 阶段 | 输入与处理 | 输出 / 入口 |
| --- | --- | --- |
| 导入预览 | 工作表、表头、编码、分隔符、类型、单位及矩阵方向 | `flask_routes.import_preview`、`data.inspect` |
| 保存数据 | 原文件、规范化矩阵、样本/特征、来源哈希和整理记录 | `data.import_bytes`、独立 dataset 版本 |
| 理解数据 | 字段画像、人工说明、模型建议、文件关联和主键对齐摘要 | `understanding.py`、`project_context.py`、`sample_alignment.py` |
| 装配任务 | 本次 `dataset_ids`、study、问题、推荐意图与研究主题 | `research_context.py`、`agent.snapshot` |
| 规划与检查 | Router / Planner、结构检查、唯一候选消解、有限重规划 | `agents.orchestrator.create_plan` |
| 澄清与程序 | 必要卡片；前提解决后审核方法、生成动态代码 | `clarify.py`、`plan_inputs.py`、`agents.planner.fill_programs` |
| 认可 | 重验指纹、数据和方法前提，保存确认快照 | `flask_routes.confirm_run` → queued run |

## 计算分支

```mermaid
flowchart TD
    Q["已确认任务"] --> W["worker 逐步骤执行"]
    W --> C{"有效缓存？"}
    C -->|是| R["统一 SkillResult"]
    C -->|否| K{"步骤类型"}
    K -->|注册工具| F["Context 与固定计算"]
    K -->|动态程序| S["规格 / AST / 输入检查"]
    S --> O["macOS 隔离运行"]
    O --> V["产物与目标验收"]
    V -->|通过或带审核警告| R
    V -->|失败| P["原方法内有限修复"]
    O -->|失败| P
    P -->|还有尝试机会| S
    P -->|耗尽| E["结构化失败"]
    F --> R
    R --> N["保存产物、证据与事件"]
    E --> B["阻断依赖分支"]
    N --> W
```

固定执行入口为 `skills.analysis.execute`，动态入口为 `adaptive.execute`。两者输出统一 `SkillResult`。worker 按顺序串行处理，独立分支可在其他分支失败后继续；report 不使用计算缓存。

动态程序在确认前生成但不运行；单次隔离墙钟上限 90 秒、CPU 60 秒，整步骤上限 600 秒。每次 execute 最多三次执行尝试，保持已确认方法、对象、阈值和验收要求。输出检查通过但模型审核不可用时可能保留结果并附警告。

## 首次报告链路

```mermaid
flowchart TD
    A["运行结果与研究快照"] --> F["提取发现与解释线索"]
    F --> P["PubMed 与背景补查"]
    L["项目收藏原文"] --> S["筛选与整理文献证据"]
    P --> S
    S --> D["汇编科学写作 dossier"]
    A --> D
    D --> W["生成正文、图注与引用"]
    W --> V{"结构与证据检查"}
    V -->|可接受| R["报告与生成状态"]
    V -->|可修正| W
    V -->|写作失败| I["保留分析和文献，标记未完成"]
    R --> X["编辑 / DOCX / PDF / ZIP"]
```

`reports.compose_report` 调用 `interpretation` 提取发现、检索证据、规划解释；`report_writing` 构建 dossier 并生成科学正文；`finalize_citations` 整理正文实际使用的引用。

报告可通过方案 report 末步生成，也可在 completed run 上按需生成。按需生成和重新生成是同步接口。完整运行的 polish 同样转入重新生成；章节证据草稿是另一条需采用并保存的编辑路径。

记录 `generation_status`、`generation_details`、`ai_warning` 和证据缺口。数值异常和部分原文核对不一致为警告，结构检查不能替代科学审核；report 步骤成功返回也不保证报告生成状态为 complete。

## 核心契约

| 契约 | 含义 |
| --- | --- |
| `material_ids` / `dataset_ids` | 项目材料目录 / 本次选择的输入版本 |
| `snapshot` / `fingerprint` | 确认时的数据、语义和 study / 过期检查 |
| `Step.depends_on` | 执行依赖，必须引用前序步骤 |
| `Step.cohort_from` | 继承前序准备队列，由准备解释器编译 |
| `Step.inputs` | 用 `{step_id, output}` 显式绑定上游命名表 |
| `AnalysisProgram.inputs` | 动态程序的原始 dataset ID，运行时由 `tables` 读取 |
| `results[alias]` | 动态程序显式绑定的上游结果 |
| `SkillResult` | 状态、摘要、方法、指标、警告、证据与产物 |
| `revision` | 字段说明和报告等编辑操作的并发覆盖检查 |

缓存及恢复均核验产物哈希；数据流修复后，修改过的生产者及其消费者必须重新计算，见 [执行恢复](EXECUTION_RECOVERY.md)。

## 源码阅读顺序

1. 启动与工作区：`app.py`、`worker.py`、`frontend/src/main.tsx`。
2. API 与契约：`src/yanji/flask_routes.py`、`contracts.py`。
3. 数据与语境：`data.py`、`understanding.py`、`sample_alignment.py`、`project_context.py`、`research_context.py`。
4. 规划：`agent.py`、`agents/orchestrator.py`、`agents/planner.py`、`agents/resolver.py`、`plan_parsing.py`、`clarify.py`、`plan_inputs.py`。
5. 准备与结果输入：`preparation.py`、`result_inputs.py`、`skills/context.py`。
6. 计算与恢复：`worker.py`、`execute.py`、`skills/analysis.py`、`adaptive.py`、`program_runner.py`、`graph_repair.py`。
7. 文献与报告：`literature.py`、`pubmed.py`、`writing_support.py`、`interpretation.py`、`report_writing.py`、`reports.py`。
8. 展示与编辑：`display.py`、`frontend/src/components/Results.tsx`、`ReportEditor.tsx`、`LiteraturePanel.tsx`。

除显式前缀外，后端文件均位于 `src/yanji/`。这是本地表格科研工作台，未集成原始 FASTQ 工作流和分布式调度。
