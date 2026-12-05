# BioFlow 上游数据兼容

历史兼容核对来源为 [BioFlow](https://github.com/CenMunn/BioFlow)，参考提交 `e599c8355b18e442d30cfc85e3e0f8bc5ed5669f`。本文描述本项目当前适配范围，不代表对上游最新版本的联网核验。

## 已接入的标准长表

`data.py` 支持以 `sample_id`、`feature_id`、`value` 为核心列的标准长表，导入时显式选择 taxonomy 或 functional。转换为本项目矩阵后，沿用数据版本、数值检查、分析工具、结果与报告链路。

| 条件 | 当前处理 |
| --- | --- |
| 标识 | 样本和特征标识均非空，组合唯一 |
| 单位 | `unit` 可选 fraction / percent / counts / other，同一表必须一致；无单位列时需明确输入尺度 |
| 冲突 | `unit` 与手动选择冲突则拒绝 |
| 完整性 | 每个样本×特征组合必须存在；缺失不自动补零 |
| 重复 | 不自动对重复组合求和 |
| 展开 | 不超过 1,000 万单元格；标准长表不再转置或另选 ID 列 |
| 数值 | 沿用非负、有限值、比例范围和整数计数等检查；覆盖度不冒充丰度 |

转换记录写入 `transformations`。相关测试见 `tests/test_bioflow_long.py`，覆盖长宽表等价、类型、单位、重复、缺失和非法值。

## 服务与运行边界

本项目不依赖 BioFlow 解释器、密钥或服务地址，不直接执行其上游工作流代码。原始 FASTQ、组装、MAG、Nextflow、参考数据库和外部分析工具未接入当前执行器。

本项目已经独立实现本地文献索引、PubMed/PMC、报告检索与写作；这些能力不表示接入了 BioFlow 的文献或写作服务。可选 ai-localbase 需显式配置接口与知识库 ID，见 [README](../README.md)。
