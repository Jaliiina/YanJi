# 分析工具目录与开发约定

工具执行权限来自 `src/yanji/skills/registry.py` 静态注册表及执行 handler，本文是说明文档。运行时目录和参数 schema 由 `GET /api/v1/skills` 返回；版本和命名输出以接口及源码为准。

## 当前注册工具

| ID | 名称 | 必要输入类别 | 用途与限制 |
| --- | --- | --- | --- |
| `join_tables` | 按编号合并表格 | `research` | 按明确的一对一标识连接两份样本表或普通表；输出匹配审计和合并表，不猜测多对多连接。 |
| `baseline_table` | 分组基线表 | `research` | 两组数值均值/标准差、中位数/四分位数、类别n/N与缺失分母；Mann–Whitney或Welch、Fisher/卡方及可选BH。 |
| `partial_correlation` | 偏相关与批量相关 | `research` | 单指标对多个量表或单题；可控制数值/分类协变量，秩先变换的偏Spearman、Pearson或明确选择旧版残差Spearman；全部检验后BH。 |
| `adjusted_regression` | 协变量校正回归 | `research` | 表格、物种或通路对多结局的OLS，HC3或经典标准误、可选CLR/log1p、标准化效应和95%CI；支持候选结果表输入，逐检验记录样本与家族BH。 |
| `association_heatmap` | 关联效应热图 | `research` | 从已有完整关联结果绘制效应热图，颜色对应真实效应、星号对应q或明确选择的p，不重新计算或补造显著性。 |
| `effect_plot` | 效应与置信区间图 | `research` | 从已有结果绘制森林/效应点图，保留效应、95%CI和q；需明确效应量含义，不能把LDA、rho、beta混用。 |
| `association_network` | 三层关联桑基图 | `research` | 连接两份相邻层关联表，显式按q/p筛选，边宽使用绝对效应，保留符号和来源，展示关联而非因果或代谢通量。 |
| `custom_analysis` | 按研究目标编写分析 | `custom` | 现有工具无法表达时，按确认的方法与验收要求生成 Python 分析，隔离执行、检查输出、失败后按原目标修正。 |
| `prepare_cohort` | 准备分析队列 | `any` | 按明确规则依次筛选、计算新列、分位数或阈值分组、重编码；输出纳入名单、排除原因和实际阈值。 |
| `group_feature_summary` | 各组优势特征 | `groups` | 在指定队列内按组独立计算均值、中位数、检出率和 Top N 排名，分别作图；描述性优势不等于显著富集。 |
| `table_overview` | 表格概览 | `table` | 查看一张表的列、缺失、数值分布与类别，不预设研究分组。 |
| `field_distribution` | 字段分布 | `table` | 对一张表中的一个或多个字段做分布：数值给出直方图和描述统计，类别给出频数，有序等级按已确认的顺序排列。 |
| `table_correlation` | 两字段相关分析 | `table` | 对一张表中指定的两个字段进行 Spearman 相关，输出散点图与有效观测。字段可以是数值，或已确认等级顺序的有序等级。 |
| `group_numeric_compare` | 分组数值比较 | `table` | 对样本表或普通表中的一个数值字段，按分类列分成两组或多组，做 Mann–Whitney 或 Kruskal–Wallis，并给出各组中位数与箱线图。不校正协变量。 |
| `sankey` | 桑基图 | `table` | 从已有关系表的起点、终点和非负权重绘制桑基图，保留完整边表。 |
| `taxa_association` | 连续指标与物种关联 | `taxa_numeric` | 按样本对应连续指标与物种相对丰度，Spearman 相关及 BH 校正。必须指定 variable。 |
| `diversity_association` | 连续指标与多样性关联 | `taxa_numeric` | 连续指标与四项 Alpha 多样性关联，Spearman 相关及 BH 校正。必须指定 variable。 |
| `functional_association` | 连续指标与通路关联 | `functional_numeric` | 连续指标与群落总通路丰度关联，不使用物种分层行。必须指定 variable。 |
| `variable_distribution` | 连续指标分布 | `metadata_numeric` | 指定数值字段的分布、缺失数与描述统计。必须指定 variable。 |
| `data_check` | 数据体检 | `any` | 检查数据规模、单位、样本与可用能力。 |
| `metadata_overview` | 样本特征概览 | `metadata` | 样本字段缺失率、数值分布与分类构成，不推断分组。 |
| `composition` | 菌群组成 | `taxonomy` | 门/科/属/种组成、检出率、Top N 堆叠图与热图；可限定样本。 |
| `sample_profile` | 指定样本组成 | `taxonomy` | 查看一个或多个具名样本在指定分类层级的组成剖面与优势特征。 |
| `sample_comparison` | 指定样本组成对比 | `taxonomy` | 对两个及以上具名样本做描述性组成对比：丰度对照、共有/特有检出与并排图。不做统计检验。 |
| `core_taxa` | 核心与共有特征 | `taxonomy` | 按检出率阈值识别核心菌；有分组时给出各组核心及共有/特有集合。 |
| `alpha_diversity` | Alpha 多样性 | `taxonomy` | Shannon、Simpson、检出特征数与均匀度。 |
| `beta_diversity` | Beta 多样性 | `taxonomy` | Bray–Curtis 距离与 PCoA，保留负特征值警告。 |
| `alpha_comparison` | 多样性组间检验 | `groups` | 两组 Mann–Whitney 或三组及以上 Kruskal–Wallis；BH 校正。 |
| `community_comparison` | 群落组间检验 | `groups` | 两组或多组 PERMANOVA 与 PERMDISP，固定随机种子。 |
| `differential` | 探索性物种差异 | `groups` | 检出率过滤后两组秩和或三组及以上 Kruskal–Wallis，BH 校正，并给出丰度对比。 |
| `functional_overview` | 通路概览 | `functional_total` | 仅使用群落总丰度行，排除特殊条目。 |
| `functional_differential` | 探索性通路差异 | `functional_groups` | 群落总通路丰度的两独立组探索性比较。 |
| `pathway_contribution` | 通路物种贡献 | `functional_stratified` | 展示指定通路分层丰度，绝不恢复群落总丰度。 |
| `report` | 研究报告 | `results` | 把计算结果、图表、方法和局限汇总为可编辑报告。 |

`requires` 为能力分类，实际执行前还校验字段、单位、样本、分组和研究设计；不是只要类别相符就能运行。`report` 由步骤执行器单独处理，`custom_analysis` 使用动态执行入口。

## 参数与数据流

| 任务 | 关键参数 / 绑定 |
| --- | --- |
| 字段分布 | `dataset_id`、`fields`；缺单位可标未知 |
| 两字段相关 | `dataset_id`、`x/y`；有序字段需确认等级顺序 |
| 分组数值比较 | `dataset_id`、`group_by`、`variable`；两组 Mann–Whitney，多组 Kruskal–Wallis；不校正协变量 |
| 丰度连续关联 | `variable`、相应样本表和物种/总通路矩阵；输出真实匹配观测及 BH |
| 分组与具名样本 | `group_values` 或两组 `group_a/group_b`；描述性工具支持 `samples` |
| 偏相关/回归 | `predictors/outcomes`、`covariates/categorical_covariates`、参考水平、变换、校正家族 |
| 基线表 | `fields`、`group_by`、两个组、`baseline_test/baseline_categorical` |
| 合表 | 左/右数据或 `inputs.data`、`left_key/right_key`；真实登记索引可用 null 键 |
| 队列 | `parameters.preparation`、`cohort_from` 和显式依赖 |
| 上游结果 | `inputs.data/candidates/left/right` 等别名，绑定 `{step_id, output}` |
| 展示 | `title/palette/top_n/group_order`；支持的参数走展示重渲染 |

参数定义见 `contracts.SkillParams`，不是所有字段适用于所有工具。多个同类输入须明确绑定；用户指定的无效字段不能自动替换为另一研究对象。

## 输入、输出与版本

`Spec` 声明 ID、名称、说明、必要输入类别、版本和可复用 outputs。`Context` 提供确认快照、输入、准备队列、上游表、分组检查、结果目录和产物注册。

执行函数返回统一 `SkillResult`：skill、version、status、summary、method、metrics、warnings、evidence、artifacts。表和图由 `Context.table/chart` 等保存，产物包含来源、名称、类型和内容哈希。

上游输出要在目录中显式声明并以稳定名称注册，供 `result_inputs.resolve/read_tables` 使用。缓存包含工具版本、数据及语义快照、计算参数、准备器版本和上游绑定；修改算法、过滤或输入语义须递增版本。

`skills.analysis.execute` 将固定工具的 `DataError` 转为 skipped，未知异常由步骤执行层记录失败。动态程序使用 `adaptive.execute`；不能将 skipped 当成功研究结论。

## 新增或修改工具

1. 在 registry 添加或修改 `Spec`，声明真实输入要求、版本和命名输出。
2. 在 `analysis.py` 或专用模块实现计算，注册到 `HANDLERS`；通过 Context 使用所选快照，不任意读取其他项目或外部路径。
3. 新参数扩展 `SkillParams` 及适用条件检查；更新契约后重新生成前端类型，命令见 [README](../README.md)。
4. 通过 `Context.table/chart/evidence` 保存真实结果与方法语义，保证下游能读取所声明输出。
5. 检查 `interpretation.extract_findings/result_contexts` 及 `report_writing.build_dossier` 能否使用该结果；新增特定结果结构时补充提取适配，不能预填研究结论。
6. 添加必要的已知数值、边界和集成验证；确认固定入口可独立运行后再纳入规划。

数值计算使用明确方法及成熟库，不能调用模型代算；上传文本和 Markdown 不得扩大执行能力。动态程序扩展遵循 [动态分析契约](DYNAMIC_ANALYSIS.md)。

## 方法与验证导航

- [数据与方法](DATA_AND_METHODS.md)：归一化、统计条件和检验族。
- [研究方法](BIOLOGY_METHODS.md)：校正模型、候选结果、CI 与关联图。
- [执行恢复](EXECUTION_RECOVERY.md)：失效、重试和依赖修复。
- `tests/test_understanding_and_tools.py`、`test_research_methods.py`、`test_group_numeric_compare.py`、`test_analysis.py`：工具与方法回归入口。
