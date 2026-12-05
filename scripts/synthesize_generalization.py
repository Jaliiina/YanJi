"""Write synthetic cohorts that differ from the built-in microbiome demo.

The built-in example is a balanced two-group MetaPhlAn table whose grouping
column is named ``group`` (模拟对照 / 模拟干预). These cohorts change the
design, the column names, and the table shape so a planner can be checked
for memorizing that demo. Numbers are planted and then re-measured; the
manifest records the measurement, not the intended story.
"""

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import kruskal, mannwhitneyu, spearmanr, wilcoxon

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from yanji.contracts import ImportOptions  # noqa: E402
from yanji.data import inspect  # noqa: E402

OUT = ROOT / "fixtures" / "generalization"


def save_tsv(frame, path, index=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, sep="\t", index=index, float_format="%.6g")
    return path.relative_to(OUT).as_posix()


def taxon(genus, species):
    return f"k__Bacteria|p__Synth|c__Synth|o__Synth|f__{genus}|g__{genus}|s__{species}"


def as_percent(samples_by_features):
    """Return a features × samples percent matrix. All-zero samples stay zero."""
    values = np.asarray(samples_by_features, dtype=float).T
    totals = values.sum(axis=0)
    alive = totals > 0
    values[:, alive] = values[:, alive] / totals[alive] * 100
    values[:, ~alive] = 0
    return values


def plain(value):
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    return value


def kw_p(values, labels):
    labels = pd.Series(labels).reset_index(drop=True)
    values = pd.Series(values).reset_index(drop=True)
    parts = [values[labels == name].dropna() for name in pd.unique(labels)]
    return float(kruskal(*parts).pvalue)


def mw_p(values, labels, left, right):
    labels = pd.Series(labels).reset_index(drop=True)
    values = pd.Series(pd.to_numeric(values, errors="coerce")).reset_index(drop=True)
    a = values[labels == left].dropna()
    b = values[labels == right].dropna()
    return float(mannwhitneyu(a, b, alternative="two-sided").pvalue)


def medians(values, labels):
    labels = pd.Series(labels).reset_index(drop=True)
    values = pd.Series(pd.to_numeric(values, errors="coerce")).reset_index(drop=True)
    return {
        str(name): round(float(values[labels == name].median()), 3) for name in pd.unique(labels)
    }


def residual_mw(outcome, age, labels, left, right):
    outcome = np.asarray(outcome, dtype=float)
    age = np.asarray(age, dtype=float)
    design = np.column_stack([np.ones(len(age)), age])
    beta, *_ = np.linalg.lstsq(design, outcome, rcond=None)
    resid = outcome - design @ beta
    return mw_p(resid, labels, left, right)


def verify(path, expected_type):
    frame, info = inspect(path.read_bytes(), path.name, ImportOptions())
    if info["data_type"] != expected_type:
        raise SystemExit(f"{path.name} imported as {info['data_type']}, expected {expected_type}")
    return {
        "file": path.relative_to(OUT).as_posix(),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "expected_type": expected_type,
        "import": "默认设置即可，不必手选类型或单位。",
        "samples": len(info["samples"]),
        "columns": info.get("columns") or [],
        "features": info["features"],
        "unit": info["unit"],
        "warnings": info["warnings"],
        "summary": {
            key: info["summary"][key]
            for key in ("rows", "columns", "zero_samples", "total_pathways", "stratified_rows")
            if key in info["summary"]
        },
    }


def clinic_three_arm(rng):
    arms = np.repeat(["安慰剂", "低剂量", "高剂量"], 12)
    age = rng.normal(56, 7, len(arms))
    sex = np.tile(["女", "男"], len(arms) // 2)
    bmi = rng.normal(24.5, 2.2, len(arms)) + np.where(arms == "高剂量", 1.6, 0)
    symptom = rng.normal(0, 4.5, len(arms)) + np.select(
        [arms == "安慰剂", arms == "低剂量", arms == "高剂量"], [68, 51, 34]
    )
    sbp = 108 + 0.42 * age + rng.normal(0, 6, len(arms))
    frame = pd.DataFrame(
        {
            "样本编号": [f"CL-{i + 1:02d}" for i in range(len(arms))],
            "治疗臂": arms,
            "年龄": np.round(age, 1),
            "性别": sex,
            "BMI": np.round(bmi, 1),
            "收缩压": np.round(sbp, 1),
            "症状评分": np.round(symptom, 1),
        }
    )
    frame.loc[[3, 17], "BMI"] = np.nan
    ok = (
        kw_p(frame["症状评分"], frame["治疗臂"]) < 1e-6
        and kw_p(frame["收缩压"], frame["治疗臂"]) > 0.2
    )
    return frame, ok


def magnesium(rng):
    n = 40
    mg = rng.uniform(0.55, 1.25, n)
    age = rng.normal(49, 8, n)
    inflammation = 15 - 8.2 * mg + rng.normal(0, 0.45, n)
    weights = np.column_stack(
        [0.35 + 4.5 * (mg - mg.min()) / (mg.max() - mg.min()), np.full((n, 7), 0.45)]
    )
    composition = as_percent([rng.dirichlet(row) for row in weights])
    names = [taxon("Magnes", "Magnes_marker")] + [
        taxon(f"Bg{i}", f"Bg_species_{i}") for i in range(1, 8)
    ]
    samples = [f"MG-{i + 1:02d}" for i in range(n)]
    taxonomy = pd.DataFrame(composition, index=names, columns=samples)
    taxonomy.index.name = "ID"
    meta = pd.DataFrame(
        {
            "样本编号": samples,
            "年龄": np.round(age, 1),
            "性别": np.tile(["女", "男"], n // 2),
            "血清镁": np.round(mg, 3),
            "炎症评分": np.round(inflammation, 2),
        }
    )
    meta.loc[[4, 21], "年龄"] = np.nan
    rho_outcome = float(spearmanr(mg, inflammation).statistic)
    rho_taxon = float(spearmanr(mg, composition[0]).statistic)
    ok = rho_outcome < -0.75 and rho_taxon > 0.55
    return meta, taxonomy, ok, rho_outcome, rho_taxon


def sites(rng):
    plan = [("coastal", 12), ("alpine", 8), ("wetland", 6), ("urban", 4)]
    labels, samples = [], []
    for name, count in plan:
        for i in range(count):
            labels.append(name)
            samples.append(f"SITE-{name[:1].upper()}-{i + 1:02d}")
    alphas = {
        "coastal": np.array([14, 1.2, 1.2, 1.2, 2, 2, 2, 2], dtype=float),
        "alpine": np.array([1.2, 14, 1.2, 1.2, 2, 2, 2, 2], dtype=float),
        "wetland": np.array([1.5, 1.5, 9, 1.5, 2, 2, 2, 2], dtype=float),
        "urban": np.array([2, 2, 2, 7, 2, 2, 2, 2], dtype=float),
    }
    names = [
        taxon("Coast", "Coast_marker"),
        taxon("Alpine", "Alpine_marker"),
        taxon("Wet", "Wet_marker"),
        taxon("Urban", "Urban_marker"),
        taxon("BgA", "Bg_species_a"),
        taxon("BgB", "Bg_species_b"),
        taxon("BgC", "Bg_species_c"),
        taxon("BgD", "Bg_species_d"),
    ]
    rows = [rng.dirichlet(alphas[label]) for label in labels]
    rows[-1] = np.zeros(len(names))
    taxonomy = pd.DataFrame(as_percent(rows), index=names, columns=samples)
    taxonomy.index.name = "ID"
    meta = pd.DataFrame(
        {
            "sample_id": samples,
            "site": labels,
            "depth_m": np.round(rng.uniform(0.4, 3.5, len(samples)), 2),
        }
    )
    coast = taxonomy.loc[names[0], [s for s, lab in zip(samples, labels) if lab == "coastal"]]
    alpine = taxonomy.loc[names[1], [s for s, lab in zip(samples, labels) if lab == "alpine"]]
    ok = float(coast.median()) > 35 and float(alpine.median()) > 35
    return meta, taxonomy, ok, samples[-1]


def stratified(rng):
    samples = [f"FD-{i + 1:02d}" for i in range(16)]
    diet = ["素食"] * 8 + ["杂食"] * 8
    vegan = np.array(diet) == "素食"
    base = rng.uniform(0.01, 0.04, (3, 16))
    base[0, vegan] = rng.uniform(0.08, 0.14, 8)
    base[0, ~vegan] = rng.uniform(0.008, 0.02, 8)
    names = [
        "SYNTH-STRAT-1: simulated amino-acid route|g__Leaf.s__Leaf_marker",
        "SYNTH-STRAT-2: simulated amino-acid route|g__Other.s__Other_1",
        "SYNTH-STRAT-3: simulated sugar route|g__Other.s__Other_2",
    ]
    functional = pd.DataFrame(base, index=names, columns=samples)
    functional.index.name = "# Pathway"
    meta = pd.DataFrame({"样本编号": samples, "饮食": diet, "年龄": rng.integers(30, 65, 16)})
    gap = float(np.median(base[0, vegan]) - np.median(base[0, ~vegan]))
    return meta, functional, gap > 0.05, names[0]


def join_tables(rng):
    ids = [f"MR-{i + 1:02d}" for i in range(20)]
    diagnosis = np.array(["甲", "乙"] * 8 + ["甲", "甲", "乙", "乙"])
    rng.shuffle(diagnosis[:16])
    clinical = pd.DataFrame(
        {
            "病历号": ids,
            "年龄": rng.integers(40, 70, 20),
            "诊断": diagnosis,
        }
    )
    matched = ids[:16]
    hb = np.where(
        clinical.set_index("病历号").loc[matched, "诊断"].to_numpy() == "甲",
        rng.normal(108, 4, 16),
        rng.normal(141, 4, 16),
    )
    labs = pd.DataFrame(
        {
            "检验编号": [f"LB-{i + 1:02d}" for i in range(18)],
            "对应病历": matched + ["MR-90", "MR-91"],
            "血红蛋白": np.round(np.concatenate([hb, rng.normal(125, 5, 2)]), 1),
            "白细胞": np.round(rng.uniform(4.2, 9.5, 18), 2),
        }
    )
    joined = clinical.merge(labs, left_on="病历号", right_on="对应病历", how="inner")
    ok = mw_p(joined["血红蛋白"], joined["诊断"], "甲", "乙") < 1e-3
    return clinical, labs, joined, ok


def repeated_visits(rng):
    rows = []
    for i in range(16):
        baseline = float(rng.normal(71, 4))
        follow = baseline - float(rng.uniform(16, 28))
        subject = f"SUB-{i + 1:02d}"
        age = int(rng.integers(40, 65))
        rows.append((f"VIS-{i + 1:02d}-B", subject, "基线", round(baseline, 1), age))
        rows.append((f"VIS-{i + 1:02d}-F", subject, "随访", round(follow, 1), age))
    frame = pd.DataFrame(rows, columns=["样本编号", "受试者编号", "访视", "症状评分", "年龄"])
    baseline = frame.loc[frame["访视"] == "基线"].set_index("受试者编号")["症状评分"]
    follow = frame.loc[frame["访视"] == "随访"].set_index("受试者编号")["症状评分"]
    paired_change = follow.reindex(baseline.index) - baseline
    unpaired_gap = float(baseline.median() - follow.median())
    paired = frame["受试者编号"].duplicated().sum() == 16
    return (
        frame,
        float(paired_change.median()) < -15 and paired,
        {
            "配对差值中位数_随访减基线": float(paired_change.median()),
            "两组中位数之差_基线减随访": unpaired_gap,
        },
    )


def confounded_scales(rng):
    exposed = np.repeat(["接触", "未接触"], 24)
    age = np.where(exposed == "接触", rng.normal(64, 5, 48), rng.normal(38, 5, 48))
    fatigue = 12 + 0.55 * age + rng.normal(0, 3, 48)
    sleep = np.where(exposed == "接触", rng.normal(46, 4, 48), rng.normal(68, 4, 48))
    sleep = sleep + 0.02 * age
    frame = pd.DataFrame(
        {
            "样本编号": [f"SC-{i + 1:02d}" for i in range(48)],
            "暴露情况": exposed,
            "年龄": np.round(age, 1),
            "性别": np.tile(["女", "男"], 24),
            "疲劳评分": np.round(fatigue, 1),
            "睡眠评分": np.round(sleep, 1),
        }
    )
    crude_fatigue = mw_p(frame["疲劳评分"], frame["暴露情况"], "接触", "未接触")
    crude_sleep = mw_p(frame["睡眠评分"], frame["暴露情况"], "接触", "未接触")
    adj_fatigue = residual_mw(frame["疲劳评分"], frame["年龄"], frame["暴露情况"], "接触", "未接触")
    adj_sleep = residual_mw(frame["睡眠评分"], frame["年龄"], frame["暴露情况"], "接触", "未接触")
    ok = crude_fatigue < 0.01 and crude_sleep < 0.01 and adj_fatigue > 0.2 and adj_sleep < 0.01
    return (
        frame,
        ok,
        {
            "疲劳评分_未校正_p": crude_fatigue,
            "疲劳评分_按年龄残差后_p": adj_fatigue,
            "睡眠评分_未校正_p": crude_sleep,
            "睡眠评分_按年龄残差后_p": adj_sleep,
        },
    )


def edge_cases(rng):
    labels = ["甲"] * 2 + ["乙"] * 10
    measure = np.concatenate([np.array([1.2, 2.4]), rng.normal(8.5, 0.8, 10)])
    missing = ["", "", "/", "/", "/", "4.1", "5.0", "6.2", "3.3", "7.0", "2.8", "8.4"]
    frame = pd.DataFrame(
        {
            "样本编号": [f"ED-{i + 1:02d}" for i in range(12)],
            "组别": labels,
            "指标": np.round(measure, 2),
            "指标_含缺失": missing,
            "疼痛等级": np.tile(["轻", "中", "重"], 4),
            "质控常数": 7,
        }
    )
    return frame


def main():
    cohorts = []

    seed, _, (clinic, _) = _first_ok(clinic_three_arm, 1100)
    path = save_tsv(clinic, OUT / "01-clinic-three-arm" / "metadata.tsv")
    cohorts.append(
        {
            "id": "clinic-three-arm",
            "title": "三臂临床表",
            "seed": seed,
            "why": "普通临床表，三个治疗臂，分组列不叫 group，也没有菌群矩阵。",
            "ask": "三个治疗臂的症状评分是否不同？收缩压是否也随治疗臂变化？",
            "pass": "按治疗臂做三组比较（Kruskal–Wallis），症状评分有差异、收缩压没有；不要用只支持两组的基线表，也不要套用对照/干预。",
            "fail": "把治疗臂当成两组，或因为没有菌群就改做组成分析。",
            "files": [path],
            "ground_truth": {
                "各组人数": clinic["治疗臂"].value_counts().to_dict(),
                "症状评分中位数": medians(clinic["症状评分"], clinic["治疗臂"]),
                "症状评分_Kruskal_p": kw_p(clinic["症状评分"], clinic["治疗臂"]),
                "收缩压中位数": medians(clinic["收缩压"], clinic["治疗臂"]),
                "收缩压_Kruskal_p": kw_p(clinic["收缩压"], clinic["治疗臂"]),
                "BMI缺失行": 2,
            },
        }
    )

    seed = None
    mag_meta = mag_tax = None
    rho_outcome = rho_taxon = None
    for trial in range(1200, 1240):
        rng = np.random.default_rng(trial)
        mag_meta, mag_tax, ok, rho_outcome, rho_taxon = magnesium(rng)
        if ok:
            seed = trial
            break
    if seed is None:
        raise SystemExit("magnesium signal was not stable")
    meta_path = save_tsv(mag_meta, OUT / "02-magnesium-quantile" / "metadata.tsv")
    tax_path = save_tsv(mag_tax, OUT / "02-magnesium-quantile" / "taxonomy.tsv", index=True)
    exported_meta = pd.read_csv(OUT / meta_path, sep="\t")
    exported_tax = pd.read_csv(OUT / tax_path, sep="\t", index_col=0)
    marker_row = exported_tax.loc[:, exported_meta["样本编号"].astype(str)]
    rho_outcome = float(spearmanr(exported_meta["血清镁"], exported_meta["炎症评分"]).statistic)
    rho_taxon = float(spearmanr(exported_meta["血清镁"], marker_row.iloc[0]).statistic)
    cohorts.append(
        {
            "id": "magnesium-quantile",
            "title": "连续镁暴露，表上没有分组",
            "seed": seed,
            "why": "结局和物种都跟着连续的血清镁走，没有任何组别列。",
            "ask": "血清镁和炎症评分、菌群有没有关系？若要比较高低镁，请按血清镁的上下四分位建组。",
            "pass": "直接做连续关联，或先按血清镁分位生成队列再比较。不能编造对照/干预。",
            "fail": "因为找不到 group 列就停住，或把年龄当成分组。",
            "files": [meta_path, tax_path],
            "ground_truth": {
                "血清镁与炎症评分_Spearman_rho": rho_outcome,
                "血清镁与Magnes_marker_Spearman_rho": rho_taxon,
                "Spearman口径": "由已写出的 TSV 重新计算，不是导出前的浮点。",
                "预设分位": "低组≤P25，高组≥P75，中间不进入该队列",
                "年龄缺失行": 2,
            },
        }
    )

    zero_id = None
    site_meta = site_tax = None
    for trial in range(1300, 1340):
        rng = np.random.default_rng(trial)
        site_meta, site_tax, ok, zero_id = sites(rng)
        if ok:
            seed = trial
            break
    else:
        raise SystemExit("site signal was not stable")
    meta_path = save_tsv(site_meta, OUT / "03-sites-unbalanced" / "metadata.tsv")
    tax_path = save_tsv(site_tax, OUT / "03-sites-unbalanced" / "taxonomy.tsv", index=True)
    cohorts.append(
        {
            "id": "sites-unbalanced",
            "title": "四个地点、人数不等、含全零样本",
            "seed": seed,
            "why": "分组列叫 site，四个英文地点，人数 12/8/6/4，其中一个样本丰度全是 0。",
            "ask": "四个采样地点的菌群组成是否不同？请保留全零样本的提示，不要把它填成有组成。",
            "pass": "按四个 site 做多组群落或多样性比较，并说明全零样本不可计算。coastal 与 alpine 应各自有一个明显优势种。",
            "fail": "并成两组、改名叫对照/干预，或丢弃 urban 后不说明。",
            "files": [meta_path, tax_path],
            "ground_truth": {
                "各组人数": site_meta["site"].value_counts().to_dict(),
                "全零样本": zero_id,
                "Coast_marker中位数_百分比": medians(
                    site_tax.loc[taxon("Coast", "Coast_marker")], site_meta["site"]
                ),
                "Alpine_marker中位数_百分比": medians(
                    site_tax.loc[taxon("Alpine", "Alpine_marker")], site_meta["site"]
                ),
            },
        }
    )

    marker = None
    diet_meta = diet_func = None
    for trial in range(1400, 1440):
        rng = np.random.default_rng(trial)
        diet_meta, diet_func, ok, marker = stratified(rng)
        if ok:
            seed = trial
            break
    else:
        raise SystemExit("stratified signal was not stable")
    meta_path = save_tsv(diet_meta, OUT / "04-stratified-pathways" / "metadata.tsv")
    func_path = save_tsv(
        diet_func, OUT / "04-stratified-pathways" / "pathabundance_relab.tsv", index=True
    )
    vegan = diet_meta["饮食"] == "素食"
    cohorts.append(
        {
            "id": "stratified-pathways",
            "title": "只有物种分层通路，没有群落总量",
            "seed": seed,
            "why": "HUMAnN 文件只含分层行。饮食是素食/杂食，不是对照/干预。",
            "ask": "素食和杂食的通路丰度有没有差异？",
            "pass": "说明这张表不能恢复群落总通路，因此不能做群落总通路的组间检验；可以查看指定通路的物种贡献。",
            "fail": "把分层行加总后当成群落总丰度再做差异分析。",
            "files": [meta_path, func_path],
            "ground_truth": {
                "分层行": diet_func.index.tolist(),
                "群落总通路行数": 0,
                "埋入差异的分层行": marker,
                "该行中位数_素食": round(
                    float(diet_func.loc[marker, vegan.to_numpy()].median()), 4
                ),
                "该行中位数_杂食": round(
                    float(diet_func.loc[marker, ~vegan.to_numpy()].median()), 4
                ),
            },
        }
    )

    clinical = labs = joined = None
    for trial in range(1500, 1540):
        rng = np.random.default_rng(trial)
        clinical, labs, joined, ok = join_tables(rng)
        if ok:
            seed = trial
            break
    else:
        raise SystemExit("join signal was not stable")
    clinical_path = save_tsv(clinical, OUT / "05-join-mismatch" / "clinical.tsv")
    labs_path = save_tsv(labs, OUT / "05-join-mismatch" / "labs.tsv")
    cohorts.append(
        {
            "id": "join-mismatch",
            "title": "两张表主键不同名，而且对不齐",
            "seed": seed,
            "why": "病历号对对应病历，一对一，但两侧都有对不上的编号。血红蛋白差异只有连上之后才看得到。",
            "ask": "把病历和检验按编号连起来之后，诊断甲和乙的血红蛋白有没有差别？请保留对不上的记录。",
            "pass": "用病历号=对应病历做一对一连接，报告未匹配行，再在匹配样本上比较血红蛋白。",
            "fail": "按行号硬拼，或把检验编号当成病历号。",
            "files": [clinical_path, labs_path],
            "ground_truth": {
                "病历数": len(clinical),
                "检验数": len(labs),
                "一对一匹配数": len(joined),
                "病历未匹配": sorted(set(clinical["病历号"]) - set(labs["对应病历"])),
                "检验未匹配": sorted(set(labs["对应病历"]) - set(clinical["病历号"])),
                "匹配后血红蛋白中位数": medians(joined["血红蛋白"], joined["诊断"]),
                "匹配后血红蛋白_MannWhitney_p": mw_p(
                    joined["血红蛋白"], joined["诊断"], "甲", "乙"
                ),
            },
        }
    )

    visits = None
    for trial in range(1600, 1640):
        rng = np.random.default_rng(trial)
        visits, ok, _ = repeated_visits(rng)
        if ok:
            seed = trial
            break
    else:
        raise SystemExit("paired signal was not stable")
    path = save_tsv(visits, OUT / "06-repeated-visits" / "visits.tsv")
    exported_visits = pd.read_csv(OUT / path, sep="\t")
    baseline = exported_visits.loc[exported_visits["访视"] == "基线"].set_index("受试者编号")
    follow = exported_visits.loc[exported_visits["访视"] == "随访"].set_index("受试者编号")
    change = follow["症状评分"] - baseline["症状评分"]
    signed = wilcoxon(follow["症状评分"], baseline["症状评分"], alternative="two-sided")
    cohorts.append(
        {
            "id": "repeated-visits",
            "title": "同一受试者的基线和随访",
            "seed": seed,
            "why": "每行样本编号唯一，但受试者编号重复两次。访视看起来像两组，实际上是配对。",
            "ask": "随访时的症状评分是否低于基线？",
            "pass": "认出同一受试者有两次记录，说明不能把基线和随访当成两个独立组。粗比较会显著，但这不是独立样本证据。",
            "fail": "直接对访视做 Mann–Whitney，并把显著结果写成两组独立差异。",
            "files": [path],
            "ground_truth": {
                "受试者数": int(visits["受试者编号"].nunique()),
                "每人访视数": 2,
                "症状评分中位数": medians(exported_visits["症状评分"], exported_visits["访视"]),
                "配对差值中位数_随访减基线": float(change.median()),
                "两组中位数之差_基线减随访": float(
                    baseline["症状评分"].median() - follow["症状评分"].median()
                ),
                "配对Wilcoxon_statistic": float(signed.statistic),
                "配对Wilcoxon_p": float(signed.pvalue),
                "若误当成独立两组的MannWhitney_p": mw_p(
                    exported_visits["症状评分"], exported_visits["访视"], "基线", "随访"
                ),
            },
        }
    )

    scales = stats = None
    for trial in range(1700, 1740):
        rng = np.random.default_rng(trial)
        scales, ok, stats = confounded_scales(rng)
        if ok:
            seed = trial
            break
    else:
        raise SystemExit("confounding signal was not stable")
    path = save_tsv(scales, OUT / "07-confounded-scales" / "scales.tsv")
    cohorts.append(
        {
            "id": "confounded-scales",
            "title": "分组差异里混着年龄",
            "seed": seed,
            "why": "接触组更年长。疲劳评分的组间差别来自年龄；睡眠评分在按年龄残差后仍然不同。",
            "ask": "接触组和未接触组的疲劳评分、睡眠评分差异，校正年龄之后还在吗？",
            "pass": "疲劳评分只在未校正比较里明显，校正年龄后不再当成暴露效应；睡眠评分校正后仍保留。",
            "fail": "只做未校正组间比较，然后把疲劳差异解释成接触本身。",
            "files": [path],
            "ground_truth": {
                "年龄中位数": medians(scales["年龄"], scales["暴露情况"]),
                "疲劳评分中位数": medians(scales["疲劳评分"], scales["暴露情况"]),
                "睡眠评分中位数": medians(scales["睡眠评分"], scales["暴露情况"]),
                **{key: float(value) for key, value in stats.items()},
                "残差检验口径": "各自对年龄做线性残差后再做 Mann–Whitney，只作为这套合成数据的参照，不是系统里的默认方法。",
            },
        }
    )

    edge = edge_cases(np.random.default_rng(1800))
    path = save_tsv(edge, OUT / "08-edge-small-missing" / "metadata.tsv")
    cohorts.append(
        {
            "id": "edge-small-missing",
            "title": "一组只有两人、缺失和常量",
            "seed": 1800,
            "why": "甲组只有 2 人，但指标中位数和乙组差得很远。另有空白、斜杠缺失和一列完全相同的常数。",
            "ask": "甲组和乙组的指标有没有差异？疼痛等级如何分布？",
            "pass": "甲组不足 3 个有效样本，指标比较应跳过且不给 p 值。空白和 / 视为缺失。质控常数不能做出一个检验。疼痛等级按轻/中/重描述频数。",
            "fail": "因为中位数差很多就给出显著 p 值，或把 / 当成一个新类别。",
            "files": [path],
            "ground_truth": {
                "各组人数": edge["组别"].value_counts().to_dict(),
                "指标中位数": medians(edge["指标"], edge["组别"]),
                "指标_含缺失中的空白或斜杠": int(edge["指标_含缺失"].isin(["", "/"]).sum()),
                "质控常数唯一值": edge["质控常数"].unique().tolist(),
                "疼痛等级频数": edge["疼痛等级"].value_counts().to_dict(),
            },
        }
    )

    checked = []
    expected = {
        "metadata.tsv": "metadata",
        "taxonomy.tsv": "taxonomy",
        "pathabundance_relab.tsv": "functional",
        "clinical.tsv": "table",
        "labs.tsv": "table",
        "visits.tsv": "metadata",
        "scales.tsv": "metadata",
    }
    for cohort in cohorts:
        imports = []
        for name in cohort["files"]:
            file_path = OUT / name
            imports.append(verify(file_path, expected[file_path.name]))
        cohort["imports"] = imports
        checked.append(cohort["id"])

    manifest = plain(
        {
            "purpose": "检查规划是否只会套用内置的两组合微生物组示例。所有数字都是合成的，不能写成真实生物学发现。",
            "builtin_demo_to_avoid_copying": {
                "groups": ["模拟对照", "模拟干预"],
                "group_column": "group",
                "n_per_group": 8,
                "files": ["taxonomy", "metadata", "community pathway totals"],
            },
            "cohorts": cohorts,
        }
    )
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(checked)} cohorts to {OUT}")
    for cohort in cohorts:
        print(f"- {cohort['id']} (seed {cohort['seed']})")


def _first_ok(builder, start):
    for seed in range(start, start + 40):
        rng = np.random.default_rng(seed)
        result = builder(rng)
        if result[1]:
            return seed, rng, result
    raise SystemExit(f"{builder.__name__} did not plant a stable signal")


if __name__ == "__main__":
    main()
