# BioInsight

**基于大语言模型智能体的生物科研辅助平台**

面向处理后的研究表格，提供从数据理解、研究设计、统计分析到文献检索、结果解读和报告导出的完整工作流。支持普通研究表格及微生物组物种、通路数据，研究主题由项目背景、实际输入和用户问题共同确定。

平台以项目组织数据、分析 case、文献和报告。模型负责研究规划、程序生成与科学写作，数值计算由注册分析工具或隔离 Python 程序执行；输入版本、样本匹配、方法参数、结果产物和引用证据分别记录，便于追溯与复现。

## 功能概览

| 模块 | 当前能力 |
| --- | --- |
| 项目工作区 | 项目创建、编辑与删除；统一管理文件、分析 case、项目文献和报告；可单独删除 case 及关联报告 |
| 数据导入与理解 | Excel、CSV、TSV、TXT、记录型 JSON；预览工作表、调整表头/编码/分隔符、确认样本映射；字段画像、单位、编码与人工/模型说明；保留数据版本 |
| 研究设计 | 自然语言提问、基于数据推荐研究、快捷工具；结合项目背景、字段语义与文件关联生成多步骤方案；自动消解唯一候选，必要时提出澄清卡片 |
| 数据准备 | 一对一样本对齐与合表、筛选、派生列、重编码、阈值/分位数分组；预览实际队列并输出纳排、匹配和阈值审计 |
| 分析与绘图 | 描述统计、组间比较、相关/偏相关、校正回归、基线表；菌群组成、多样性、物种/通路差异与关联；结果表、PNG/SVG 和适用的 ECharts 交互图 |
| 动态分析 | 固定工具无法表达时，按确认的方法与验收要求生成 Python 程序；执行前检查、系统隔离、产物校验、目标审核与有限修复 |
| 任务与恢复 | SQLite 持久化队列、步骤级子进程、进度/日志、取消、缓存与失败后继续；多步骤数据流修复时使受影响的下游结果失效 |
| 项目文献 | 本地全文索引、PubMed 在线检索、可用 PMC 开放全文获取；固定/智能检索、收藏、标签和备注；保存检索轨迹与原文片段 |
| 科学报告 | 首次生成即基于研究主题、执行方案、真实结果、图表和检索文献撰写正文；支持结果解读、编号引用、章节编辑、证据约束起草与重新生成 |
| 导出与复现 | DOCX、PDF 和 ZIP 复现包；导出图表、结果表、参数、执行代码及报告证据快照 |

## 架构与实现

### 分层架构

| 层级 | 实现方式 | 主要入口 |
| --- | --- | --- |
| 前端工作区 | React 页面与组件，HTTP JSON API；任务状态定时刷新，后端另提供 SSE | `frontend/src/main.tsx`、`pages/`、`components/` |
| 接口与契约 | Flask Blueprint 提供 `/api/v1`；Pydantic 校验请求、方案和结果，并生成前端类型 | `flask_app.py`、`flask_routes.py`、`contracts.py` |
| 研究规划 | 自定义多角色编排，共享研究主题、项目上下文、字段画像和文件关联 | `agent.py`、`agents/`、`research_context.py` |
| 计算执行 | 注册工具与动态程序两条路径；worker 按依赖执行步骤，管理缓存、取消和恢复 | `skills/`、`adaptive.py`、`worker.py`、`execute.py` |
| 文献与写作 | 本地段落检索 / PubMed → 证据筛选 → 写作材料汇编 → 报告生成与引用检查 | `literature.py`、`pubmed.py`、`interpretation.py`、`report_writing.py` |
| 持久化 | SQLAlchemy + SQLite 保存业务记录；文件保存输入、标准化数据和产物；文献单独使用 SQLite FTS5 索引 | `db.py`、`migrations.py`、`runtime/` |

### 研究规划与计算

1. **构建上下文**：读取所选数据版本、字段说明、项目背景和样本设置，将科学研究主题与界面操作指令分开。
2. **生成方案**：自然语言分析与研究推荐主要由 Planner 规划；Router 处理无研究歧义的窄路径，快捷工具可直接生成固定步骤。
3. **检查与消解**：校验工具契约、字段、样本、方法前提和步骤依赖；Resolver 只填补唯一候选，软失败交回规划器有限修复。不能唯一确定的研究判断进入澄清卡片。
4. **生成动态程序**：存在 `custom_analysis` 时，在研究前提解决后进行方法审核和程序生成；检查代码、输入绑定和声明产物。
5. **确认与执行**：方案绑定输入及语义快照，确认后进入后台队列。步骤可以显式消费上游结果表和队列，避免只凭文件名推断输入。
6. **验收与恢复**：检查实际产物与目标；失败时区分程序问题和步骤依赖问题，有限修复并保留未受影响的有效结果。

多角色由项目内 Python 模块协调：Planner、Resolver、Design Reviewer、Programmer、Result Reviewer、Repairer、Clarifier 和 Writer 等各有独立职责。编排与执行入口见 [多智能体分工](docs/AGENTS.md) 和 [动态分析执行](docs/DYNAMIC_ANALYSIS.md)。

### 文献与首次报告生成

报告由写作模型基于结构化研究材料生成。首次生成已包含文献检索与结果解读；完整运行的润色接口当前也转入整份重新生成，章节起草则作为独立编辑能力。

1. 从实际结果提取研究发现、效应方向、显著性与校正背景，整理可用图表和字段说明。
2. 根据具体发现生成检索词，检索 PubMed，并纳入项目收藏文献；按需要补查功能及研究背景证据，筛选相关原文。
3. 汇编研究材料（dossier）：研究目标、设计、实际方法、结果、图表、文献片段及局限。
4. 生成摘要、背景/目的、方法、结果和讨论等章节，将图表与正文关联，以 `[1][2]` 标注文献。
5. 检查章节结构、图表和引用 ID、编号及原文论述关系，记录正文/图注数值核对提示；参考文献列表仅保留正文实际引用的来源。

文献证据保存 DOI/PMID、原文位置、内容哈希与检索记录。未找到相关证据时记录缺口；写作失败时保留分析结果和已获取文献，并标记生成状态。**数值不匹配与部分原文核对问题当前以警告记录，引用检查也不能证明所有解释成立，报告仍需核对原始结果与来源。**

### 技术栈

| 用途 | 技术 |
| --- | --- |
| 前端 | React 19、TypeScript 5.8、Vite 6、Tailwind CSS 4、Lucide React |
| 可视化 | ECharts 5、Matplotlib，支持中文字体 |
| 后端与契约 | Python 3.12、Flask 3、Pydantic 2、HTTPX、python-dotenv |
| 状态与索引 | SQLAlchemy、SQLite WAL、SQLite FTS5 |
| 数据与统计 | pandas、NumPy、SciPy、statsmodels、scikit-bio、openpyxl |
| 模型调用 | HTTPX 直接连接 OpenAI 兼容接口；项目内实现规划、检索、写作与修复编排 |
| 文献来源 | NCBI E-utilities（PubMed / PMC）、本地 PMC/JATS XML、可选通用文献服务 / ai-localbase |
| 文档导出与读取 | python-docx、ReportLab、pypdf |
| 开发验证 | pytest、Ruff、TypeScript 编译、Vite 构建、GitHub Actions |

详细执行分支和源码索引见 [功能实现 Pipeline](docs/IMPLEMENTATION_PIPELINE.md)。

## 快速开始

### 1. 安装依赖

推荐 **Python 3.12、Node.js 22 和 npm**。Node.js 用于前端开发与构建；构建后的页面由 Flask 提供。

**动态 Python 分析当前依赖 macOS 的 `/usr/bin/sandbox-exec`**，其他系统尚未实现对应隔离后端；固定工具不依赖该动态执行后端。

```bash
git clone https://github.com/Jaliiina/YanJi.git
cd YanJi
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
```

### 2. 配置模型与文献连接

```bash
cp .env.example .env
```

填写 `.env` 中的模型连接：

```dotenv
api_key=你的模型服务密钥
base_url=https://your-provider.example/v1
model=你的模型名称
```

接口需兼容 OpenAI 协议，供字段建议、研究规划、程序生成和写作使用。没有模型连接时仍可使用固定快捷工具；完整智能分析与科学报告需要可用模型。

PubMed 已内置，无需配置 `literature_url`，可选填写 `ncbi_email`、`ncbi_api_key`。本地文献和其他服务配置见下方 [配置说明](#配置说明)。

### 3. 启动服务

```bash
python app.py
```

访问 <http://127.0.0.1:8810>。默认同时启动网页服务、分析 worker 和独立文献消费进程。关闭页面不会中断后台任务；在终端按 `Ctrl+C` 停止服务。

独立管理网页和 worker：

```bash
# 终端一：网页服务
YANJI_EXTERNAL_WORKER=1 python app.py

# 终端二：后台任务（同时管理文献消费进程）
python worker.py
```

## 使用流程

1. 新建项目，填写研究背景，上传并预览数据，核对表头、样本编号、字段含义和单位。
2. 选择本次输入，描述研究问题；也可让系统推荐分析，或使用快捷工具。
3. 核对方法方案、变量、分组、队列和纳排规则，补充必要澄清后认可方案。
4. 在分析结果中查看进度、日志、图表和结果表；失败或中断后可继续执行。
5. 在“项目文献”检索、阅读和收藏来源；在“论文与报告”生成完整报告，核对解释与引用，编辑后导出。

方案确认绑定数据版本、字段语义和研究设置。输入或含义发生变化后需要重新规划和认可。支持的图表标题、配色等展示调整走重渲染接口，无需重新规划统计分析。

## 数据与方法范围

### 输入数据

- 普通表格、样本信息表、明确类型及单位的矩阵。
- MetaPhlAn 分类表、HUMAnN 群落总通路和物种分层通路。
- Excel 工作表分别登记；文本支持 UTF-8、GB18030 和常用分隔符。
- 未知结构保留为普通表；不默认解释为物种矩阵，不自动补零或用物种分层值恢复通路总量。

分析上传入口处理表格，不处理原始 FASTQ、PDF、图片或复杂嵌套 JSON。文献工作区的 PMC/JATS XML 导入走独立链路。

### 注册分析方法

| 类别 | 实现能力 |
| --- | --- |
| 表格与队列 | 表格/字段概览、一对一合表、队列准备、基线表、按组优势特征摘要 |
| 比较与关联 | Mann–Whitney、Kruskal–Wallis、Spearman / Pearson、偏相关、协变量校正 OLS；支持相应工具的 HC3 标准误、置信区间及 BH 多重校正 |
| 组成与多样性 | 分类层级组成、具名样本剖面/对比、核心特征；Shannon、Simpson、检出数、均匀度；Bray–Curtis、PCoA、PERMANOVA / PERMDISP |
| 物种与功能 | 探索性物种/通路差异、连续指标与物种/多样性/通路关联、总通路概览、通路物种贡献 |
| 结果可视化 | 分布图、箱线图、散点图、组成图、热图、效应/置信区间图、桑基图与三层关联图 |

每个工具声明输入要求与可复用输出，规划器只能调用注册能力；新方法也可通过受约束的 `custom_analysis` 扩展。配对、重复测量和特殊算法能否执行取决于对应实现与方法检查。前提不满足时输出跳过或失败原因，阻断相关依赖步骤。

工具与统计口径见 [分析工具目录](docs/SKILLS.md)、[数据与方法](docs/DATA_AND_METHODS.md) 和 [研究方法说明](docs/BIOLOGY_METHODS.md)。

## 配置说明

### 模型与运行选项

| 配置 | 默认值 / 说明 |
| --- | --- |
| `.env`：`api_key`、`base_url`、`model` | 模型连接；可分别用进程环境变量 `YANJI_API_KEY`、`YANJI_BASE_URL`、`YANJI_MODEL` 覆盖 |
| `YANJI_PORT` | 进程环境变量；默认 `8810` |
| `YANJI_RUNTIME` | 进程环境变量；默认项目下 `runtime/` |
| `YANJI_EXTERNAL_WORKER` | 进程环境变量；设为 `1` 后 `app.py` 不再自动启动 worker |
| `YANJI_LITERATURE_DIR` | 进程环境变量；默认项目同级的 `现有文献/` |
| `YANJI_REPORT_RELEVANCE_THRESHOLD` | 报告文献词项相关性阈值，默认 `0.65`；可在 `.env` 或进程环境中设置 |

端口、运行目录等启动选项直接读取进程环境，不能仅依赖 `.env` 中的同名配置。例如：

```bash
YANJI_PORT=8820 python app.py
```

### 文献来源

- **PubMed / PMC**：通过 NCBI E-utilities 检索题录和摘要，并尝试获取开放全文。`.env` 中可选配置 `ncbi_email`、`ncbi_api_key`，也支持进程环境变量 `YANJI_NCBI_EMAIL`、`YANJI_NCBI_API_KEY`。全文不可用时保留摘要及获取状态。
- **本地索引**：读取 `YANJI_LITERATURE_DIR` 中现有抓取包的 `queue.sqlite3` 元数据及 `raw/` 下的 PMC/JATS XML，将正文、摘要和表格段落写入共享全文索引；项目单独保存收藏、标签和备注。源目录只读。
- **可选外部服务**：`.env` 设置 `literature_url`、`literature_api_key`、`literature_kind`；接 ai-localbase 时设 `literature_kind=localbase` 并填写 `literature_kb`。

交互检索支持显式选择 `local` 或 `pubmed`；`auto` 优先本地，无本地资料且未配置旧接口时使用 PubMed。旧 `europe_pmc` 来源标识保留兼容，当前路由到 PubMed。

通用外部文献服务契约：

```text
POST /search
请求：{"query":"研究问题","top_k":5}
响应：{"items":[{"id":"文献ID","title":"题名","abstract":"摘要","url":"来源链接"}]}

GET /papers/{id}
响应：{"content":"可读取的正文"}
```

智能检索在有限动作和时间预算内执行 `search/get/finish`，保存轨迹和未覆盖问题；导入与交互检索使用独立持久化消费进程。章节起草接收真实分析结果和所选原文，输出正文、证据 ID 及论述关系，用户采用并保存后写入报告。

## 项目结构

```text
YanJi/
├── app.py                     # Flask 网页入口，默认启动后台 worker
├── worker.py                  # 独立后台入口
├── src/yanji/
│   ├── flask_app.py            # 应用工厂、静态资源与本地请求保护
│   ├── flask_routes.py         # /api/v1 业务接口
│   ├── contracts.py            # 数据、方案、程序和结果契约
│   ├── config.py               # 模型配置、运行目录与资源限制
│   ├── db.py / migrations.py   # SQLite 业务记录与迁移
│   ├── data.py                 # 数据导入、版本和映射
│   ├── understanding.py        # 字段画像、单位与语义说明
│   ├── project_context.py      # 项目资料与跨文件上下文
│   ├── research_context.py     # 研究主题、意图与统一模型上下文
│   ├── agent.py / agents/     # 规划入口与多角色协调
│   ├── plan_parsing.py         # 模型方案解析
│   ├── clarify.py              # 澄清卡片及回答处理
│   ├── plan_inputs.py          # 样本映射后恢复与输入重绑定
│   ├── preparation.py          # 数据准备、队列编译与预览
│   ├── sample_alignment.py     # 样本主键对齐与审计
│   ├── result_inputs.py        # 上游结果与输入绑定
│   ├── skills/                 # 注册表、统计、微生物组分析与绘图
│   ├── adaptive.py             # 动态程序生成、审核与有限修复
│   ├── program_runner.py       # 系统隔离中的 Python 计算入口
│   ├── worker.py / execute.py  # 持久化队列、缓存和步骤子进程
│   ├── graph_repair.py          # 多步骤数据流修复与结果失效处理
│   ├── display.py              # 展示参数更新与图表重渲染
│   ├── literature.py           # 本地文献导入、FTS5 与后台任务
│   ├── pubmed.py               # PubMed / PMC 在线检索与读取
│   ├── writing_support.py      # 交互检索与证据约束章节起草
│   ├── interpretation.py       # 发现提取、解释规划、文献筛选与引用
│   ├── report_writing.py       # dossier、科学正文生成与校验
│   ├── discussion.py           # 写作辅助与兼容流程
│   └── reports.py              # 报告编排、证据快照和导出
├── frontend/src/
│   ├── main.tsx                # 工作区与页面导航
│   ├── pages/                  # 项目、数据、分析及工具页面
│   ├── components/             # 方案、结果、文献与报告编辑组件
│   ├── api.ts / types.ts       # API 调用与前端类型
│   └── generated-api.d.ts      # 从后端契约生成的类型
├── tests/                     # 接口、方法、规划、恢复与写作回归
├── scripts/                   # 类型生成、合成场景与离线复现
├── docs/                      # 架构、功能、方法和维护说明
├── assets/fonts/              # 中文字体及许可证
├── .env.example               # 配置示例
├── requirements.txt           # 运行依赖
├── requirements-dev.txt       # 开发与测试依赖
└── pyproject.toml              # pytest 与 Ruff 配置
```

## 数据保存与复现

业务状态保存在 SQLite，原文件、标准化数据、结果、报告和日志写入 `runtime/`；共享文献索引位于 `runtime/literature.sqlite3`。数据库使用 WAL，迁移与任务消费分别加锁，避免重复升级和重复领取。

步骤缓存绑定数据来源及版本、字段语义、队列准备、样本设置、工具版本、计算参数与上游输入。报告绑定具体运行，重新执行不会覆盖历史报告；恢复前核对输入快照，只复用仍有效的结果。

ZIP 复现包包含所选数据、参数、执行代码、结果和依赖说明。解压、安装依赖后执行 `python reproduce.py`；离线计算无需模型密钥，动态程序仍需兼容的隔离环境。

模型请求包含研究目标、数据画像、用户说明和必要结果证据，不发送完整丰度矩阵。生成程序仅获得本次输入和输出辅助接口，不获得应用数据库或模型凭据。服务默认只监听本机，并校验 Host 和写请求 Origin。

`runtime/`、研究数据、`.env`、本地依赖、缓存、日志和构建产物不进入版本控制。

## 开发与验证

```bash
python -m pip install -r requirements-dev.txt
python -m ruff check .
python -m ruff format --check .
python -m pytest -q
npm --prefix frontend run build
```

测试覆盖数据导入/对齐、方法计算、规划与澄清、动态程序契约、依赖修复、缓存恢复、文献检索、报告首稿、数值与引用校验等。默认使用临时运行目录、合成数据与接口替身；本地研究文件缺失时相应测试跳过。真实系统隔离集成测试需设置 `YANJI_TEST_OS_SANDBOX=1`，接口替身测试不代表真实模型和外部文献连接已验证。

前端开发时先启动 Flask，再另开终端：

```bash
npm --prefix frontend run dev
```

Vite 将 `/api` 转发至 `http://127.0.0.1:8810`。修改后端端口时需同步调整 `frontend/vite.config.ts`。

修改后端契约后重新生成前端类型：

```bash
python scripts/generate_contracts.py /tmp/yanji-contracts.json
cd frontend
npx openapi-typescript /tmp/yanji-contracts.json -o src/generated-api.d.ts
```

GitHub Actions 分别执行 macOS 后端检查/测试与 Ubuntu 前端构建。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [系统架构](docs/ARCHITECTURE.md) | 分层、持久化、执行与模型边界 |
| [功能实现 Pipeline](docs/IMPLEMENTATION_PIPELINE.md) | 链路分支与源码索引 |
| [多智能体分工](docs/AGENTS.md) | 角色、自动消解和协调策略 |
| [使用指南](docs/USER_GUIDE.md) | 工作区操作 |
| [项目与分析流程](docs/PRODUCT_FLOW.md) | 项目、输入选择和方案确认 |
| [数据与方法](docs/DATA_AND_METHODS.md) | 格式、统计口径与限制 |
| [分析工具目录](docs/SKILLS.md) | 注册工具与参数 |
| [动态分析执行](docs/DYNAMIC_ANALYSIS.md) | 动态准备与隔离程序 |
| [研究目标与执行恢复](docs/EXECUTION_RECOVERY.md) | 任务恢复与结果复用 |
| [研究方法说明](docs/BIOLOGY_METHODS.md) | 生物分析方法 |
| [项目智能分析约定](docs/PROJECT_INTELLIGENCE.md) | 项目上下文与智能分析 |
| [BioFlow 上游兼容](docs/BIOFLOW_UPSTREAM.md) | 上游数据约定 |

问题反馈请提交至 [Issues](https://github.com/Jaliiina/YanJi/issues)，附复现步骤及脱敏日志。第三方字体授权见 [OFL.txt](assets/fonts/OFL.txt)。
