"""
第 0 步：模拟上游报送数据（可重复生成）

为什么要有这一步：
真实项目里数据是别人给你的，但作品集里你不能用公司数据。
所以我们**造一份"同样脏"的样例数据**——脏的方式要和真实情况一致，
这样面试时你说"我处理过单位不统一、合计不平、旧模板字段名"，才是可信的。

四个地区，四种模板，五种典型问题：
  吐鲁番  旧模板：列名中文带单位后缀，项目名用旧称
  哈密    英文列名，单位是【元】（不是万元）——最常见的坑
  乌鲁木齐 列名是"指标/数值"，月份格式 2026-01
  伊犁州  列名是"县市/月"，混进了 3 行重复数据

另外每月有两条"合计"行（收入合计 / 支出合计），用来做总量平衡校验。
故意让其中几处合计和明细对不上。
"""
from pathlib import Path

import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parents[1]
RAW = BASE / "data" / "raw"
RAW.mkdir(parents=True, exist_ok=True)

RNG = np.random.default_rng(20261128)

# ---------------- 维度：地区 ----------------
REGIONS = [
    ("TLF", "吐鲁番市", "tlf"),
    ("HM", "哈密市", "hm"),
    ("WLMQ", "乌鲁木齐市", "wlmq"),
    ("YLZ", "伊犁州", "ylz"),
]

# ---------------- 维度：指标 ----------------
# code, 标准名称, 旧模板名称(吐鲁番在用), 方向
ITEMS = [
    ("GEN_REV", "一般公共预算收入", "一般预算收入", "income"),
    ("FUND_REV", "政府性基金收入", "基金收入", "income"),
    ("SOE_REV", "国有资本经营收入", "国资收益", "income"),
    ("SOC_REV", "社会保险基金收入", "社保收入", "income"),
    ("GEN_EXP", "一般公共预算支出", "一般预算支出", "expense"),
    ("FUND_EXP", "政府性基金支出", "基金支出", "expense"),
    ("SOE_EXP", "国有资本经营支出", "国资支出", "expense"),
    ("SOC_EXP", "社会保险基金支出", "社保支出", "expense"),
]
ITEM_BY_CODE = {i[0]: i for i in ITEMS}

MONTHS = [f"2026-{m:02d}" for m in range(1, 13)]

# 每个地区/指标的基准规模（万元），让数字看起来像真的
BASE_SCALE = {"TLF": 3800, "HM": 5200, "WLMQ": 26000, "YLZ": 4100}


def gen_amount(region_code: str, item_code: str, month: str) -> float:
    base = BASE_SCALE[region_code] * (1.6 if item_code.startswith("GEN") else 0.6)
    # 12 月有年末集中支出，符合财政节奏
    if month.endswith("-12"):
        base *= 1.9
    if item_code.endswith("_EXP"):
        base *= 1.15
    return round(float(base * RNG.uniform(0.75, 1.25)), 2)


def build_long(region_code: str) -> pd.DataFrame:
    """生成标准结构的长表：一行一个 地区×月×指标"""
    rows = []
    for month in MONTHS:
        for code, std_name, old_name, direction in ITEMS:
            rows.append({
                "region_code": region_code,
                "stat_month": month,
                "item_code": code,
                "item_std_name": std_name,
                "item_old_name": old_name,
                "direction": direction,
                "amount_wan": gen_amount(region_code, code, month),
            })
    return pd.DataFrame(rows)


def with_totals(df: pd.DataFrame) -> pd.DataFrame:
    """在明细后面追加 每月×方向 的合计行"""
    out = []
    for (month, direction), g in df.groupby(["stat_month", "direction"], sort=True):
        out.append(g)
        total = g.copy()
        total["item_code"] = "TOTAL"
        total["item_std_name"] = "收入合计" if direction == "income" else "支出合计"
        total["item_old_name"] = total["item_std_name"]
        total["amount_wan"] = round(g["amount_wan"].sum(), 2)
        # 只保留一行合计
        total = total.iloc[[0]]
        out.append(total)
    return pd.concat(out, ignore_index=True)


def break_balance(df: pd.DataFrame, month: str, delta: float) -> pd.DataFrame:
    """把某月的合计调偏，模拟"合计与明细对不上"——最常见的数据质量问题"""
    mask = (df["stat_month"] == month) & (df["item_code"] == "TOTAL")
    df.loc[mask, "amount_wan"] = (df.loc[mask, "amount_wan"] + delta).round(2)
    return df


def main() -> None:
    # 维度表
    pd.DataFrame(REGIONS, columns=["region_code", "region_name", "region_key"]).to_csv(
        BASE / "data" / "dim_region.csv", index=False, encoding="utf-8-sig"
    )
    pd.DataFrame(
        [(c, s, o, d) for c, s, o, d in ITEMS],
        columns=["item_code", "item_std_name", "item_old_name", "direction"],
    ).to_csv(BASE / "data" / "dim_item.csv", index=False, encoding="utf-8-sig")

    # ---------- 吐鲁番：旧模板，中文列名 + 旧项目名 ----------
    tlf = build_long("TLF")
    tlf_old = tlf.copy()
    tlf_old["item_std_name"] = tlf_old["item_old_name"]      # 用旧称
    tlf_old = with_totals(tlf_old)
    tlf_old = break_balance(tlf_old, "2026-07", 120.00)      # 7 月合计偏高 120 万
    tlf_out = tlf_old.rename(columns={
        "region_code": "地区编码",
        "stat_month": "月份",
        "item_code": "项目编码",
        "item_std_name": "项目名称（万元）",
        "amount_wan": "金额",
    })[["地区编码", "月份", "项目编码", "项目名称（万元）", "金额"]]
    tlf_out["月份"] = tlf_out["月份"].str.replace("-", "年", regex=False) + "月"
    tlf_out.to_csv(RAW / "tlf_2026.csv", index=False, encoding="utf-8-sig")

    # ---------- 哈密：英文列名 + 单位是【元】 ----------
    hm = with_totals(build_long("HM"))
    hm_out = hm.rename(columns={
        "region_code": "area_code",
        "stat_month": "month",
        "item_code": "item_code",
        "item_std_name": "item_name",
        "amount_wan": "amount",
    })[["area_code", "month", "item_code", "item_name", "amount"]]
    hm_out["amount"] = (hm_out["amount"] * 10000).round(0)   # 万元 → 元
    hm_out.to_csv(RAW / "hm_2026.csv", index=False, encoding="utf-8-sig")

    # ---------- 乌鲁木齐：指标/数值 + 空值 ----------
    wlmq = with_totals(build_long("WLMQ"))
    wlmq_out = wlmq.rename(columns={
        "region_code": "地区",
        "stat_month": "统计月份",
        "item_code": "指标编码",
        "item_std_name": "指标",
        "amount_wan": "数值",
    })[["地区", "统计月份", "指标编码", "指标", "数值"]]
    # 注入 2 行空值
    wlmq_out.loc[wlmq_out.index[5], "数值"] = None
    wlmq_out.loc[wlmq_out.index[40], "数值"] = None
    wlmq_out["统计月份"] = wlmq_out["统计月份"].str.replace("-", "", regex=False)  # 2026-01 → 202601
    wlmq_out.to_csv(RAW / "wlmq_2026.csv", index=False, encoding="utf-8-sig")

    # ---------- 伊犁州：县市/月 + 重复行 + 单位换算错 ----------
    ylz = with_totals(build_long("YLZ"))
    ylz_out = ylz.rename(columns={
        "region_code": "县市",
        "stat_month": "月",
        "item_code": "项目编码",
        "item_std_name": "项目",
        "amount_wan": "金额(万元)",
    })[["县市", "月", "项目编码", "项目", "金额(万元)"]]
    dup = ylz_out.iloc[[3, 4, 5]]
    ylz_out = pd.concat([ylz_out, dup], ignore_index=True)    # 3 行重复
    ylz_out.to_csv(RAW / "ylz_2026.csv", index=False, encoding="utf-8-sig")

    print(f"已生成 {len(list(RAW.glob('*.csv')))} 个报送文件 + 2 张维度表 → {RAW}")
    print("注入的问题：单位（元）、合计不平、空值、重复行、旧模板字段名/旧项目名")


if __name__ == "__main__":
    main()
