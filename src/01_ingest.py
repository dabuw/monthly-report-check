"""
Ingestion layer: raw region files -> one standard long table.

The four regions report in four different shapes: column names, month
formats and amount units all differ. This module normalizes them into a
single schema before anything downstream touches the data.

Responsibilities:
  1. column mapping   -- template descriptors instead of if/else branches
  2. month parsing    -- "2026年01月" / "202601" / "2026-01" -> "2026-01"
  3. unit conversion  -- HM reports yuan, the rest report wan yuan
  4. de-dup / nulls   -- flagged, not dropped, so issues stay traceable

Output: data/clean/monthly_item.csv
"""
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parents[1]
RAW = BASE / "data" / "raw"
CLEAN = BASE / "data" / "clean"
CLEAN.mkdir(parents=True, exist_ok=True)

# ---------------- per-region template descriptors ----------------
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
        "unit": "yuan",         # divided by 10000 on ingest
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
    """Normalize a month value to YYYY-MM."""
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
    # standard name and legacy name -> (standard name, direction)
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

        # unit conversion
        if tpl["unit"] == "yuan":
            df["amount_wan"] = (df["amount_wan"] / 10000).round(2)
            log.append(f"{fname}: converted yuan -> wan yuan ({len(df)} rows)")

        # region code comes from config, not from the file, to guard against upstream typos
        df["region_code"] = tpl["region_code"]

        # row type: TOTAL marks the reported total row
        df["row_type"] = (df["item_code"].astype(str).str.upper() == "TOTAL").map(
            {True: "total", False: "detail"}
        )

        # resolve standard name by code, fall back to name mapping
        df["item_std_name"] = df["item_code"].map(code_map)
        missing = df["item_std_name"].isna() & (df["row_type"] == "detail")
        if missing.any():
            df.loc[missing, "item_std_name"] = df.loc[missing, "item_name_raw"].map(
                lambda n: name_map.get(str(n).strip(), (None, None))[0]
            )
            log.append(f"{fname}: {int(missing.sum())} rows had no code match, resolved by name")

        df["direction"] = df["item_code"].map(dir_map)
        df.loc[df["row_type"] == "total", "direction"] = df.loc[
            df["row_type"] == "total", "item_name_raw"
        ].map(lambda n: "income" if "收入" in str(n) else "expense")
        # total rows carry no item_code; keep their raw label
        df.loc[df["row_type"] == "total", "item_std_name"] = df.loc[
            df["row_type"] == "total", "item_name_raw"
        ]

        df["src_file"] = fname
        df["row_no"] = range(2, len(df) + 2)   # CSV 行号，方便回溯原始文件
        frames.append(df)

    all_df = pd.concat(frames, ignore_index=True)

    # de-duplicate: keep the first occurrence, flag the rest
    key = ["region_code", "stat_month", "item_code", "amount_wan"]
    dup_mask = all_df.duplicated(subset=key, keep="first")
    all_df["is_duplicate"] = dup_mask.astype(int)
    if dup_mask.any():
        log.append(f"duplicated rows: {int(dup_mask.sum())}, first kept, rest flagged")

    # null amounts
    all_df["is_null_amount"] = all_df["amount_wan"].isna().astype(int)
    if all_df["is_null_amount"].any():
        log.append(f"null amounts: {int(all_df['is_null_amount'].sum())} rows")

    cols = [
        "region_code", "stat_month", "item_code", "item_name_raw", "item_std_name",
        "direction", "row_type", "amount_wan", "is_duplicate", "is_null_amount",
        "src_file", "row_no",
    ]
    out = all_df[cols].sort_values(["region_code", "stat_month", "row_type", "item_code"])
    out.to_csv(CLEAN / "monthly_item.csv", index=False, encoding="utf-8", na_rep="\\N")

    print("=== ingest log ===")
    for line in log:
        print(" -", line)
    print()
    print(f"rows: {len(out):,}  (detail {int((out.row_type == 'detail').sum()):,} / total {int((out.row_type == 'total').sum()):,})")
    print(f"output: {CLEAN / 'monthly_item.csv'}")


if __name__ == "__main__":
    main()
