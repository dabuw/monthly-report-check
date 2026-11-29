"""
生成校验报告（所有数字取自数据库，不硬编码）。

规则会变：一旦把「11 条问题」「3 个根因」写进模板，改完规则报告就与数据
对不上；而报告要交给业务看，数字对不上即失去价值。

根因归因依据差额的符号和同月其他告警：

  · 差额为负                → 明细被重复计算
  · 同月存在金额为空         → 明细缺失，而非合计有误
  · 差额为正且收支差额相同   → 合计环节多报
  · 其余                    → 待人工核查

产出：docs/校验报告.md
"""
import io
import subprocess
from datetime import datetime
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parents[1]
DOCS = BASE / "docs"
DOCS.mkdir(parents=True, exist_ok=True)
OUT = DOCS / "校验报告.md"

CMD = [
    "docker", "compose", "exec", "-T", "mysql",
    "mysql", "-uroot", "-preport123",
    "--default-character-set=utf8mb4", "-B", "-e",
]


def query(sql: str) -> pd.DataFrame:
    r = subprocess.run(CMD + [sql], cwd=BASE, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    if not lines:
        return pd.DataFrame()
    return pd.read_csv(io.StringIO("\n".join(lines)), sep="\t", dtype=str, keep_default_na=False)


def md_table(df: pd.DataFrame) -> str:
    if df.empty:
        return "_（无）_"
    cols = list(df.columns)
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for _, row in df.iterrows():
        out.append("| " + " | ".join(str(v) for v in row.values) + " |")
    return "\n".join(out)


def classify_root_causes(issues: pd.DataFrame) -> pd.DataFrame:
    """给每条 R3（合计不平）归因，返回 根因 × 明细 的清单"""
    r3 = issues[issues["rule_code"] == "R3"].copy()
    if r3.empty:
        return pd.DataFrame(columns=["根因", "地区", "月份", "差额", "判断依据"])

    r1_keys = set(
        zip(
            issues.loc[issues["rule_code"] == "R1", "region_code"],
            issues.loc[issues["rule_code"] == "R1", "stat_month"],
        )
    )
    # 同一 地区×月 的收入/支出差额是否完全相等（合计环节多报的典型特征）
    r3["diff"] = r3["amount_diff"].astype(float)
    same_month = r3.groupby(["region_code", "stat_month"])["diff"].apply(
        lambda s: len(s) >= 2 and s.abs().nunique() == 1
    ).to_dict()

    rows = []
    for _, r in r3.iterrows():
        key = (r["region_code"], r["stat_month"])
        diff = r["diff"]
        if diff < 0:
            cause, why = "重复报送（明细被重复计算）", "差额为负 → 明细合计大于报送合计"
        elif key in r1_keys:
            cause, why = "明细金额缺失", "同月存在金额为空的行 → 空值不参与求和"
        elif same_month.get(key, False):
            cause, why = "上游合计环节多报", "收入与支出差额完全相等 → 同一笔偏差进了两条合计"
        else:
            cause, why = "待人工核查", "差额为正但不满足其他特征"
        rows.append({
            "根因": cause,
            "地区": r["region_code"],
            "月份": r["stat_month"],
            "差额": f"{diff:,.2f}",
            "判断依据": why,
        })
    return pd.DataFrame(rows)


def main() -> None:
    total = query("SELECT COUNT(*) AS n FROM dw.monthly_report")["n"].iloc[0]
    detail = query("SELECT COUNT(*) AS n FROM dw.monthly_report WHERE row_type='detail'")["n"].iloc[0]
    region_n = query("SELECT COUNT(*) AS n FROM dw.region")["n"].iloc[0]
    month_n = query("SELECT COUNT(DISTINCT stat_month) AS n FROM dw.monthly_report")["n"].iloc[0]
    rule_n = query("SELECT COUNT(*) AS n FROM qc.rule")["n"].iloc[0]

    # 从规则字典左连告警，这样"跑了但没问题"的规则也会显示（R4/R5 为 0）
    summary = query("""
        SELECT r.rule_code, r.rule_name, r.severity, COUNT(i.issue_id) AS issue_cnt
        FROM qc.rule r
        LEFT JOIN qc.issue i ON i.rule_code = r.rule_code
        GROUP BY r.rule_code, r.rule_name, r.severity
        ORDER BY r.rule_code
    """)
    by_region = query("""
        SELECT COALESCE(r.region_name,'—') AS region_name, i.rule_code, COUNT(*) AS cnt
        FROM qc.issue i LEFT JOIN dw.region r ON r.region_code = i.region_code
        GROUP BY r.region_name, i.rule_code ORDER BY r.region_name, i.rule_code
    """)
    issues = query("""
        SELECT rule_code, region_code, stat_month, item_code, rule_name, detail, amount_diff
        FROM qc.issue
    """)
    balance = query("""
        SELECT region_code, stat_month, detail, amount_diff
        FROM qc.issue WHERE rule_code = 'R3' ORDER BY region_code, stat_month
    """)

    n_total = len(issues)
    high_rules = set(summary.loc[summary["severity"] == "HIGH", "rule_code"])
    n_high = int(issues["rule_code"].isin(high_rules).sum()) if n_total else 0

    causes = classify_root_causes(issues)
    cause_summary = (
        causes.groupby("根因")
        .agg(告警数=("根因", "size"), 涉及地区=("地区", lambda s: "、".join(sorted(set(s)))))
        .reset_index()
        .sort_values("告警数", ascending=False)
    ) if not causes.empty else pd.DataFrame()

    md = f"""# 月报数据校验报告

> 生成时间：{datetime.now():%Y-%m-%d %H:%M}　|　数据源：{region_n} 个地区 2026 年 1–12 月报送文件
> 自动生成，可重复运行：`python src/03_report.py`

## 1. 数据范围

| 项 | 值 |
|---|---|
| 地区数 | {region_n} |
| 月份数 | {month_n} |
| 标准表总行数 | {total}（其中明细 {detail} 行） |
| 校验规则 | {rule_n} 条 |

## 2. 问题总览

**共发现 {n_total} 条问题，其中高危 {n_high} 条。**

{md_table(summary)}

## 3. 按地区分布

{md_table(by_region)}

## 4. 合计与明细不平（R3，核心规则）

{md_table(balance)}

## 5. 根因分析

合计不平只是**症状**。按「差额符号 + 同月其他告警」归因后，{len(balance)} 条不平告警收敛为 **{len(cause_summary)} 类根因**：

{md_table(cause_summary)}

### 逐条归因

{md_table(causes)}

## 6. 结论

- {n_total} 条告警收敛到 **{len(cause_summary)} 类根因**。按告警条数派人修要修 {n_total} 次，按根因修只要 {len(cause_summary)} 个动作。
- **差额的符号本身就是诊断线索**：负差额=重复计算，正差额+同月空值=明细缺失，正差额+收支同额=合计环节偏差。
- 三类问题都能在**接入层**拦住：单位换算、去重、空值标记、合计行唯一性。
- 建议把 R1–R6 固化成月度质检脚本，数据进来先跑一遍，不通过不进入汇总环节。
"""
    OUT.write_text(md, encoding="utf-8")
    print(f"报告已生成：{OUT}")
    print(f"问题 {n_total} 条 / 规则 {rule_n} 条 / 根因 {len(cause_summary)} 类")
    if not cause_summary.empty:
        print(cause_summary.to_string(index=False))


if __name__ == "__main__":
    main()
