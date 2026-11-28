"""
接入层：各地区原始文件 → 一张标准长表。

四个地区的报送格式各不相同：列名、月份写法、金额单位都不一致。
本模块在任何下游逻辑接触数据之前，把它们统一到同一套结构。

职责：
  1. 字段映射   —— 用模板描述代替 if/else 分支
  2. 月份解析   —— "2026年01月" / "202601" / "2026-01" 统一为 "2026-01"
  3. 单位换算   —— 哈密报送单位为元，其余为万元
  4. 去重与空值 —— 打标而非删除，保证问题可追溯

产出：data/clean/monthly_item.csv
"""
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parents[1]
RAW = BASE / "data" / "raw"
CLEAN = BASE / "data" / "clean"
CLEAN.mkdir(parents=True, exist_ok=True)

# ---------------- 各地区模板描述 ----------------
TEMPLATES = {
    "tlf_2026.csv": {
        "region_code": "TLF",
        "cols": {
            "地区编码": "region_code", "月份": "stat_month",
            "项目编码": "item_code", "项目名称（万元）": "item_name_raw",
            "金额": "amount_wan",
        },
        "month_fmt": "cn",      # 2026年01月
        "unit": "wan",          # 万元
        "use_old_name": True,   # 项目名用的是旧称
    },
    "hm_2026.csv": {
        "region_code": "HM",
        "cols": {
            "area_code": "region_code", "month": "stat_month",
            "item_code": "item_code", "item_name": "item_name_raw",
            "amount": "amount_wan",
        },
        "month_fmt": "iso",     # 2026-01
        "unit": "yuan",         # 入库前除以 10000
        "use_old_name": False,
    },
    "wlmq_2026.csv": {
        "region_code": "WLMQ",
        "cols": {
            "地区": "region_code", "统计月份": "stat_month",
            "指标编码": "item_code", "指标": "item_name_raw",
            "数值": "amount_wan",
        },
        "month_fmt": "iso",
        "unit": "wan",
        "use_old_name": False,
    },
    "ylz_2026.csv": {
        "region_code": "YLZ",
        "cols": {
            "县市": "region_code", "月": "stat_month",
            "项目编码": "item_code", "项目": "item_name_raw",
            "金额(万元)": "amount_wan",
        },
        "month_fmt": "iso",
        "unit": "wan",
        "use_old_name": False,
    },
}


def norm_month(value: str, fmt: str) -> str:
    """把月份统一成 YYYY-MM。"""
    s = str(value).strip()
    if fmt == "cn":                      # 2026年01月
        s = s.replace("年", "-").replace("月", "")
        year, mon = s.split("-")[:2]
        return f"{year}-{int(mon):02d}"
    if len(s) == 6 and s.isdigit():      # 202601
        return f"{s[:4]}-{s[4:]}"
    return s[:7]                         # 2026-01


def main() -> None:
    dim_item = pd.read_csv(BASE / "data" / "dim_item.csv")
    # 标准名与旧名 → (标准名, 方向)
    name_map = {}
    for _, r in dim_item.iterrows():
        name_map[r["item_std_name"]] = (r["item_std_name"], r["direction"])
        name_map[r["item_old_name"]] = (r["item_std_name"], r["direction"])
    code_map = dict(zip(dim_item["item_code"], dim_item["item_std_name"]))
    dir_map = dict(zip(dim_item["item_code"], dim_item["direction"]))

    frames = []
    log = []

    for fname, tpl in TEMPLATES.items():
        df = pd.read_csv(RAW / fname, encoding="utf-8-sig")
        df = df.rename(columns=tpl["cols"])
        df["stat_month"] = df["stat_month"].map(lambda v: norm_month(v, tpl["month_fmt"]))
        df["amount_wan"] = pd.to_numeric(df["amount_wan"], errors="coerce")

        # 单位换算
        if tpl["unit"] == "yuan":
            df["amount_wan"] = (df["amount_wan"] / 10000).round(2)
            log.append(f"{fname}: 单位由元换算为万元（{len(df)} 行）")

        # 地区编码取自配置而非文件，防止上游把编码写错
        df["region_code"] = tpl["region_code"]

        # 行类型：TOTAL 表示报送的合计行
        df["row_type"] = (df["item_code"].astype(str).str.upper() == "TOTAL").map(
            {True: "total", False: "detail"}
        )

        # 优先按编码取标准名，取不到再按名称映射
        df["item_std_name"] = df["item_code"].map(code_map)
        missing = df["item_std_name"].isna() & (df["row_type"] == "detail")
        if missing.any():
            df.loc[missing, "item_std_name"] = df.loc[missing, "item_name_raw"].map(
                lambda n: name_map.get(str(n).strip(), (None, None))[0]
            )
            log.append(f"{fname}: {int(missing.sum())} 行未匹配到编码，按名称映射补齐")

        df["direction"] = df["item_code"].map(dir_map)
        df.loc[df["row_type"] == "total", "direction"] = df.loc[
            df["row_type"] == "total", "item_name_raw"
        ].map(lambda n: "income" if "收入" in str(n) else "expense")
        # 合计行没有指标编码，沿用原文名称
        df.loc[df["row_type"] == "total", "item_std_name"] = df.loc[
            df["row_type"] == "total", "item_name_raw"
        ]

        df["src_file"] = fname
        df["row_no"] = range(2, len(df) + 2)   # CSV 行号，方便回溯原始文件
        frames.append(df)

    all_df = pd.concat(frames, ignore_index=True)

    # 去重：保留首次出现，其余打标
    key = ["region_code", "stat_month", "item_code", "amount_wan"]
    dup_mask = all_df.duplicated(subset=key, keep="first")
    all_df["is_duplicate"] = dup_mask.astype(int)
    if dup_mask.any():
        log.append(f"重复行 {int(dup_mask.sum())} 条：保留首条，其余打标")

    # 空值
    all_df["is_null_amount"] = all_df["amount_wan"].isna().astype(int)
    if all_df["is_null_amount"].any():
        log.append(f"金额为空 {int(all_df['is_null_amount'].sum())} 行")

    cols = [
        "region_code", "stat_month", "item_code", "item_name_raw", "item_std_name",
        "direction", "row_type", "amount_wan", "is_duplicate", "is_null_amount",
        "src_file", "row_no",
    ]
    out = all_df[cols].sort_values(["region_code", "stat_month", "row_type", "item_code"])
    out.to_csv(CLEAN / "monthly_item.csv", index=False, encoding="utf-8", na_rep="\\N")

    print("=== 接入日志 ===")
    for line in log:
        print(" -", line)
    print()
    print(f"标准表行数: {len(out):,}  （明细 {int((out.row_type == 'detail').sum()):,} / 合计 {int((out.row_type == 'total').sum()):,}）")
    print(f"输出: {CLEAN / 'monthly_item.csv'}")


if __name__ == "__main__":
    main()
