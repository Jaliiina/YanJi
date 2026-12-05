# 研究方法与结果复用

本页说明当前研究工具实现。早期方法参考仓库为 [biology](https://github.com/Jaliiina/biology)，历史阅读版本 `1cdc64066a5a938326799f72faeef45905a3d4f2`；当前能力以本项目源码为准，不运行上游硬编码脚本。

## 分析能力

| 工具 | 实现与边界 |
| --- | --- |
| `join_tables` | 按明确标识一对一连接，支持登记索引或指定键；输出 `joined/join_audit`，拒绝重复主键、多对多或虚构编号 |
| `baseline_table` | 两组描述、有效分母与缺失；Mann–Whitney/Welch、Fisher/适用卡方、可选 BH；不作协变量调整 |
| `partial_correlation` | 数值暴露与多个结局，支持数值/分类协变量；偏 Spearman / Pearson；旧 residual_spearman 需显式选择 |
| `adjusted_regression` | 表格、物种或通路暴露对连续结局的 OLS；数值暴露及分类参考水平对比，HC3/经典标准误、CI 和多重校正 |
| `association_heatmap` | 从实际结果绘制带符号效应和显著性，不补造统计量 |
| `effect_plot` | 有 CI 的森林图，或明确选择 lollipop；可展示已有 LDA，不计算 LEfSe |
| `association_network` | 用两份相邻层关联结果构造三层图，保留符号、效应、p/q 与来源 |

偏相关在当前变量对及协变量的完整观测上取秩和残差；数值回归标准化和 CI 需结合 `metric` 解释。分类暴露按参考水平报告对比，类别结局不能交给当前 OLS；共线、缺水平或完整观测不足会记录为不可估计。

## 上游结果输入

步骤以 `depends_on` 和命名输出绑定结果，不根据文件名猜测：

```json
{
  "id": "s3",
  "skill": "effect_plot",
  "depends_on": ["s2"],
  "inputs": {"data": {"step_id": "s2", "output": "associations"}}
}
```

| 绑定 | 用途 |
| --- | --- |
| `inputs.data` | 合并表、关联表等主输入 |
| `inputs.candidates` | 差异结果中的候选特征；全样本模型仍须绑定其实际观测 |
| `inputs.left/right` | 三层关联图的两份相邻关系 |
| `program.inputs` | 动态程序读取的原始 dataset ID，在 `tables` 中提供 |
| `Step.inputs` → `results[alias]` | 动态程序显式读取上游结果表 |

仅传候选表不等于传入样本丰度；只有样本名单也不能代替观测矩阵。`cohort_from` 继承分析队列，和结果表输入是不同契约。需要在全样本回归时，不得误继承极端组队列。

执行检查项目归属、成功状态、输出键及文件哈希。修复依据实际产物结构；生产者变更会使下游结果失效。复现包按同一绑定重新传递数据。

## 统计口径

- 空白、`/`、非法数值和缺失协变量不变成零或阴性；每模型保留排除与编码审计。
- CLR 使用完整同层级成分和显式伪计数，然后选候选；不混合父子分类。
- 通路默认使用真实群落总量；`stratified` 使用物种分层，显式 `contribution_sum` 标为贡献和代理值，不当作 HUMAnN 总量。
- 研究模型默认 BH，检验家族可为全部模型或每结局；所有检验完成后才选择展示 Top N。
- 同一图中 rho、beta、LDA 等效应不能混为同一含义，跨层边宽也不能直接作定量比较。
- 没有显著候选、有效 CI 或共同边时保留原因，不放宽阈值和补造边。

这些工具主要针对独立观测，未实现注册 Logistic、重复测量/混合效应或真正中介模型。Alpha/Beta 与探索性差异不等同 LEfSe、ANCOM-BC2、ALDEx2；当前无 R 执行器。

## 验证入口

`tests/test_research_methods.py` 覆盖偏相关、HC3、BH、基线分母、CLR 顺序、候选表、跨表连接与结果绘图；`tests/test_join_alignment.py`、`test_cohort_alignment.py` 覆盖对齐与队列；`test_adaptive_analysis.py` 覆盖动态输入/输出和验收。

真实 OS 隔离测试需 `YANJI_TEST_OS_SANDBOX=1`。接口替身和合成场景用于回归，不等于真实研究已通过方法学审核。运行命令见 [README](../README.md)。
