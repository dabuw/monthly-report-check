"""
生成 HTML 版校验报告。

选型说明：输出静态页面而非 Streamlit 应用。质检结果是一次性交付物，
静态页面双击即可查看、便于归档与截图，也不需要额外启动服务或安装依赖。
实现上不引入图表库，用字符串拼装 HTML、纯 CSS 绘制条形图。

产出：docs/校验报告.html
"""
import html
import subprocess
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DOCS = BASE / "docs"
OUT = DOCS / "校验报告.html"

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
    if not lines:
        return []
    rows = [ln.split("\t") for ln in lines]
    return rows[1:]          # 去掉表头


def esc(v: str) -> str:
    return html.escape(str(v))


def bar(pct: float, color: str = "#2F6F5E") -> str:
    w = max(0.0, min(100.0, pct))
    return f'<div class="bar"><span style="width:{w:.1f}%;background:{color}"></span></div>'


def main() -> None:
    rules = query("""
        SELECT r.rule_code, r.rule_name, r.severity, COUNT(i.issue_id)
        FROM qc.rule r LEFT JOIN qc.issue i ON i.rule_code = r.rule_code
        GROUP BY r.rule_code, r.rule_name, r.severity ORDER BY r.rule_code
    """)
    regions = query("""
        SELECT COALESCE(g.region_name,'—'), COUNT(*)
        FROM qc.issue i LEFT JOIN dw.region g ON g.region_code = i.region_code
        GROUP BY g.region_name ORDER BY COUNT(*) DESC
    """)
    balance = query("""
        SELECT region_code, stat_month, detail, amount_diff
        FROM qc.issue WHERE rule_code = 'R3' ORDER BY region_code, stat_month
    """)
    kpi = query("""
        SELECT COUNT(*), SUM(rule_code='R3'), COUNT(DISTINCT region_code)
        FROM qc.issue
    """)[0]

    n_total = int(kpi[0])
    n_balance = int(kpi[1])
    n_region = int(kpi[2])
    n_rule = len(rules)
    max_rule = max((int(r[3]) for r in rules), default=1) or 1
    max_region = max((int(r[1]) for r in regions), default=1) or 1

    sev_color = {"HIGH": "#B3372F", "MEDIUM": "#B57A18", "LOW": "#5A6672"}

    rule_rows = "\n".join(
        f"""<tr>
          <td class="mono">{esc(code)}</td>
          <td>{esc(name)}</td>
          <td><span class="sev" style="background:{sev_color.get(sev, '#5A6672')}1a;color:{sev_color.get(sev, '#5A6672')}">{esc(sev)}</span></td>
          <td class="num">{cnt}</td>
          <td class="barcell">{bar(int(cnt) / max_rule * 100, sev_color.get(sev, '#2F6F5E'))}</td>
        </tr>"""
        for code, name, sev, cnt in rules
    )

    region_rows = "\n".join(
        f"""<tr><td>{esc(name)}</td><td class="num">{cnt}</td>
        <td class="barcell">{bar(int(cnt) / max_region * 100)}</td></tr>"""
        for name, cnt in regions
    )

    bal_rows = "\n".join(
        f"""<tr>
          <td class="mono">{esc(rc)}</td>
          <td>{esc(m)}</td>
          <td class="detail">{esc(d)}</td>
          <td class="num {'neg' if float(diff) < 0 else 'pos'}">{float(diff):,.2f}</td>
        </tr>"""
        for rc, m, d, diff in balance
    )

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>月报数据校验报告</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: -apple-system, "PingFang SC", "Hiragino Sans GB", sans-serif;
    background: #F7F7F5; color: #22201D; line-height: 1.6;
    padding: 40px 20px 60px; -webkit-font-smoothing: antialiased;
  }}
  .wrap {{ max-width: 940px; margin: 0 auto; }}
  h1 {{ font-size: 26px; color: #1F3A5F; letter-spacing: .5px; }}
  .sub {{ color: #6F6A63; font-size: 13px; margin: 6px 0 26px; }}
  h2 {{ font-size: 15px; color: #1F3A5F; margin: 30px 0 12px;
        padding-bottom: 6px; border-bottom: 1px solid #E2DFD8; letter-spacing: .5px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 8px; }}
  .kpi {{ background: #fff; border: 1px solid #E6E3DD; border-radius: 12px; padding: 16px 18px; }}
  .kpi .v {{ font-size: 28px; font-weight: 700; color: #1F3A5F; line-height: 1.2; }}
  .kpi .l {{ font-size: 12px; color: #6F6A63; margin-top: 2px; }}
  .card {{ background: #fff; border: 1px solid #E6E3DD; border-radius: 12px; overflow: hidden; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th {{ text-align: left; font-weight: 600; color: #6F6A63; font-size: 12px;
        padding: 10px 14px; background: #FBFAF8; border-bottom: 1px solid #E6E3DD; letter-spacing: .3px; }}
  td {{ padding: 10px 14px; border-bottom: 1px solid #F1EFEA; vertical-align: middle; }}
  tr:last-child td {{ border-bottom: none; }}
  td.num {{ text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; }}
  td.mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: #1F3A5F; }}
  td.detail {{ font-size: 12px; color: #4A4A4A; }}
  td.neg {{ color: #B3372F; }}
  td.pos {{ color: #2F6F5E; }}
  td.barcell {{ width: 34%; }}
  .bar {{ background: #F1EFEA; border-radius: 4px; height: 8px; width: 100%; overflow: hidden; }}
  .bar span {{ display: block; height: 100%; border-radius: 4px; }}
  .sev {{ display: inline-block; font-size: 11px; font-weight: 600; padding: 1px 8px;
          border-radius: 20px; letter-spacing: .3px; }}
  .note {{ background: #fff; border: 1px solid #E6E3DD; border-left: 3px solid #2F6F5E;
           border-radius: 8px; padding: 14px 18px; font-size: 13.5px; margin-top: 10px; }}
  .note b {{ color: #2F6F5E; }}
  .foot {{ margin-top: 34px; font-size: 12px; color: #8A857D; }}
</style></head>
<body><div class="wrap">

  <h1>月报数据校验报告</h1>
  <div class="sub">4 个地区 · 2026 年 1–12 月 · 生成于 {datetime.now():%Y-%m-%d %H:%M} · 由 <code>src/04_html_report.py</code> 自动生成</div>

  <div class="kpis">
    <div class="kpi"><div class="v">{n_rule}</div><div class="l">校验规则</div></div>
    <div class="kpi"><div class="v">{n_total}</div><div class="l">发现问题</div></div>
    <div class="kpi"><div class="v">{n_balance}</div><div class="l">合计不平</div></div>
    <div class="kpi"><div class="v">{n_region}</div><div class="l">涉及地区</div></div>
  </div>

  <h2>规则命中情况</h2>
  <div class="card"><table>
    <thead><tr><th>规则</th><th>名称</th><th>级别</th><th class="num">问题数</th><th>分布</th></tr></thead>
    <tbody>{rule_rows}</tbody>
  </table></div>
  <div class="note">R4、R5 命中 <b>0</b> 条，不代表没跑——它们在规则字典 <code>qc.rule</code> 里定义着，报告从字典左连告警。若只从告警里统计规则数，这两条会从报告中消失，从而无法区分"没问题"与"没跑"。</div>

  <h2>问题按地区分布</h2>
  <div class="card"><table>
    <thead><tr><th>地区</th><th class="num">问题数</th><th>分布</th></tr></thead>
    <tbody>{region_rows}</tbody>
  </table></div>

  <h2>合计与明细不平（R3 核心规则）</h2>
  <div class="card"><table>
    <thead><tr><th>地区</th><th>月份</th><th>说明</th><th class="num">差额（万元）</th></tr></thead>
    <tbody>{bal_rows}</tbody>
  </table></div>
  <div class="note">
    <b>差额的符号本身就是诊断线索：</b>负差额 → 明细被重复计算；正差额且同月有金额为空 → 明细缺失；正差额且收入支出同额 → 上报的合计本身多算了。
  </div>

  <div class="foot">数据源：4 个地区 2026 年月报报送文件（模拟数据，问题类型与真实场景一致）　|　全流程可复跑：<code>00_gen_raw.py → 01_ingest.py → sql/10_load.sql → sql/20_checks.sql → 03_report.py</code></div>

</div></body></html>
"""
    OUT.write_text(doc, encoding="utf-8")
    print(f"HTML 报告已生成：{OUT}")
    print(f"规则 {n_rule} 条 / 问题 {n_total} 条 / 涉及 {n_region} 个地区")


if __name__ == "__main__":
    main()
