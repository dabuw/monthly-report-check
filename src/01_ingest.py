"""
第 1 步：多源接入（ODS → 标准结构）

四个地区四种模板，列名、月份格式、金额单位全都不一样。
这一步要做的，就是把她变成长表一个标准结构：

  region_code | stat_month | item_code | item_std_name | direction
  row_type(detail/total) | amount_wan | is_duplicate | is_null_amount | src_file

四件事：
  1. 字段映射   —— 不同列名 → 统一列名（用配置驱动，不是 if-else 堆起来）
  2. 月份规范化 —— "2026年01月" / "2026-01" / "202601" → 统一 YYYY-MM
  3. 单位换算   —— 哈密报的是"元"，其余是"万元"，统一到万元
  4. 去重与空值 —— 打标记，不删行（和上一项目的原则一致）

关键设计：**映射配置写成字典，不写 if 分支**。
这样以后多一个地区，只加一条配置，不改代码。
"""
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parents[1]
RAW = BASE / "data" / "raw"
CLEAN = BASE / "data" / "clean"
CLEAN.mkdir(parents=True, exist_ok=True)

# ---------------- 每个地区的"模板描述" (配置驱动) ----------------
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
        "unit": "yuan",         # ← 单位是元，要 / 10000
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
    """月份格式统一成 YYYY-MM"""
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
    # 标准名 / 旧名 → (标准名, 方向)  两张映射表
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
            log.append(f"{fname}: 单位由【元】换算为【万元】({len(df)} 行)")

        # 地区编码以配置为准（防止上游把编码写错）
        df["region_code"] = tpl["region_code"]

        # 行类型：TOTAL 是合计行
        df["row_type"] = (df["item_code"].astype(str).str.upper() == "TOTAL").map(
            {True: "total", False: "detail"}
        )

        # 项目名标准化：用 item_code 查标准名，查不到再用名称映射
        df["item_std_name"] = df["item_code"].map(code_map)
        missing = df["item_std_name"].isna() & (df["row_type"] == "detail")
        if missing.any():
            df.loc[missing, "item_std_name"] = df.loc[missing, "item_name_raw"].map(
                lambda n: name_map.get(str(n).strip(), (None, None))[0]
            )
            log.append(f"{fname}: {int(missing.sum())} 行名称未匹配编码，按名称映射补齐")

        df["direction"] = df["item_code"].map(dir_map)
        df.loc[df["row_type"] == "total", "direction"] = df.loc[
            df["row_type"] == "total", "item_name_raw"
        ].map(lambda n: "income" if "收入" in str(n) else "expense")
        # 合计行没有 item_code，名称直接用原文
        df.loc[df["row_type"] == "total", "item_std_name"] = df.loc[
            df["row_type"] == "total", "item_name_raw"
        ]

        df["src_file"] = fname
        df["row_no"] = range(2, len(df) + 2)   # CSV 行号，方便回溯原始文件
        frames.append(df)

    all_df = pd.concat(frames, ignore_index=True)

    # 去重：完全相同的业务行只留第一条，打标记
    key = ["region_code", "stat_month", "item_code", "amount_wan"]
    dup_mask = all_df.duplicated(subset=key, keep="first")
    all_df["is_duplicate"] = dup_mask.astype(int)
    if dup_mask.any():
        log.append(f"检测到重复行 {int(dup_mask.sum())} 行，保留首条并打标记")

    # 空值
    all_df["is_null_amount"] = all_df["amount_wan"].isna().astype(int)
    if all_df["is_null_amount"].any():
        log.append(f"检测到金额空值 {int(all_df['is_null_amount'].sum())} 行")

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
    print(f"标准表行数: {len(out):,}  （明细 {int((out.row_type=='detail').sum()):,} / 合计 {int((out.row_type=='total').sum()):,}）")
    print(f"输出: {CLEAN / 'monthly_item.csv'}")


if __name__ == "__main__":
    main()
