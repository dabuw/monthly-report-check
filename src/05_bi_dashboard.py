"""
生成 BI 看板（静态 HTML + ECharts）。

选型说明：
  · 静态页面而非 Streamlit —— 无需安装依赖、无需启动服务，双击即可打开，
    也便于随仓库归档
  · ECharts 本地 vendor 而非 CDN —— 国内网络下 CDN 不可靠，本地化才能离线可用

看板结构：
  · 首屏给出四个核心指标
  · 每张图只回答一个问题，不做装饰性图表
  · 支持按地区筛选，从整体下钻到单个地区

产出：docs/看板.html
"""
import json
import subprocess
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DOCS = BASE / "docs"
OUT = DOCS / "看板.html"

CMD = [
    "docker", "compose", "exec", "-T", "mysql",
    "mysql", "-uroot", "-preport123",
    "--default-character-set=utf8mb4", "-B", "-e",
]


def query(sql: str) -> list[list[str]]:
    r = subprocess.run(CMD + [sql], cwd=BASE, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    return [ln.split("\t") for ln in lines[1:]] if lines else []


def main() -> None:
    # 明细：地区 × 月 × 指标 × 方向（384 行，前端拿它算所有聚合）
    rows = query("""
        SELECT g.region_name, m.stat_month, m.item_std_name, m.direction,
               ROUND(SUM(m.amount_wan), 2)
        FROM dw.monthly_report m
        JOIN dw.region g ON g.region_code = m.region_code
        WHERE m.row_type = 'detail'
          AND m.amount_wan IS NOT NULL   -- 金额为空的行不计入金额，由质量规则 R1 单独报出
        GROUP BY g.region_name, m.stat_month, m.item_std_name, m.direction
        ORDER BY g.region_name, m.stat_month
    """)
    detail = [
        {"r": r[0], "m": r[1], "i": r[2], "d": r[3], "a": float(r[4])} for r in rows
    ]

    # 质量问题：地区 × 规则 × 级别
    issues = query("""
        SELECT COALESCE(g.region_name, '—'), i.rule_name, i.severity, COUNT(*)
        FROM qc.issue i
        LEFT JOIN dw.region g ON g.region_code = i.region_code
        GROUP BY g.region_name, i.rule_name, i.severity
        ORDER BY i.severity, i.rule_name
    """)
    issue_data = [
        {"r": x[0], "rule": x[1], "sev": x[2], "c": int(x[3])} for x in issues
    ]

    regions = sorted({d["r"] for d in detail})
    months = sorted({d["m"] for d in detail})

    payload = {
        "detail": detail,
        "issues": issue_data,
        "regions": regions,
        "months": months,
        "generated": f"{datetime.now():%Y-%m-%d %H:%M}",
    }

    tpl = (DOCS / "_dashboard.tpl.html").read_text(encoding="utf-8")
    html_out = tpl.replace("__DATA__", json.dumps(payload, ensure_ascii=False))
    OUT.write_text(html_out, encoding="utf-8")

    total_in = sum(d["a"] for d in detail if d["d"] == "income")
    total_out = sum(d["a"] for d in detail if d["d"] == "expense")
    print(f"看板已生成：{OUT}")
    print(f"明细 {len(detail)} 行 / 地区 {len(regions)} / 月份 {len(months)}")
    print(f"收入 {total_in:,.2f} 万元 / 支出 {total_out:,.2f} 万元")


if __name__ == "__main__":
    main()
