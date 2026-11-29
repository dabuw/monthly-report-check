# 月报数据校验与汇总自动化

把政府月报报送流程中「多源接入 → 字段映射 → 单位统一 → 去重 → 总量平衡校验 → 问题定位」这一段，用 Python + SQL 做成可重复运行的流水线。

**核心产出**：一份自动生成的校验报告，把 12 条告警收敛成 3 类根因。

![校验报告](docs/screenshot.png)

两套产出：**质检报告**（查得对不对）和 **BI 看板**（业务看得懂）。

## 背景

真实场景（去标识化后重做）：

- 4 个地区按月报送财政月报，每月 8 个指标（收入/支出各 4 项）
- 各地区模板不统一：列名不同、月份格式不同、**金额单位不同**（元 / 万元）
- 数据先进中间库，校验通过后才能进正式库
- 校验方式原本是人工用 Excel 公式对合计数

问题在于：**人工对账只能发现"不平"，说不出"为什么不平"**。差额是 +120 万，可能是多报、可能是漏报、也可能是重复报送——三种情况的处理动作完全不同。

## 解决思路

把校验规则固化成 SQL，让每条问题都带着**可回溯的定位信息**（地区 / 月份 / 文件 / 行号），再做一次根因收敛。

```
data/raw/*.csv                    4 个地区，4 种模板
      │
      ├─ 00_gen_raw.py ──────────► 生成脱敏样例数据（复刻 5 类真实质量问题）
      │
      ├─ 01_ingest.py ───────────► 多模板映射 + 月份规范化 + 单位换算 + 去重打标
      │                            → data/clean/monthly_item.csv（标准长表）
      │
      ├─ sql/01_init.sql ────────► dw（事实）+ qc（质检结果）两个库
      ├─ sql/10_load.sql ────────► CSV → MySQL（LOAD DATA）
      │
      ├─ sql/20_checks.sql ──────► R1–R6 六条规则 → qc.issue
      │
      ├─ 03_report.py ───────────► docs/校验报告.md
      ├─ 04_html_report.py ──────► docs/校验报告.html
      └─ 05_bi_dashboard.py ─────► docs/看板.html（ECharts BI 看板）
```

**关于脚本编号**：`src/` 下是 `00 → 01 → 03 → 04 → 05`，缺 `02`。最初规划中装载由一个 Python 脚本承担，后来改为 `sql/10_load.sql`——装载本质上就是一条 `LOAD DATA`，用 SQL 表达更直接，也少一层依赖。编号保留未调整。

## 六条校验规则

| 规则 | 名称 | 级别 | 判定逻辑 |
|---|---|---|---|
| R1 | 金额为空 | HIGH | 明细行 `amount_wan IS NULL` |
| R2 | 重复行 | MEDIUM | 接入层按业务主键去重后标记的行 |
| **R3** | **合计与明细不平** | **HIGH** | 明细按 地区×月×方向 加总，与合计行差额 > 0.01 |
| R4 | 金额为负 | HIGH | 明细行 `amount_wan < 0` |
| R5 | 指标缺失 | MEDIUM | 某地区某月明细指标数 < 8 |
| R6 | 合计行重复 | HIGH | 同一 地区×月×方向 出现多行合计 |

**R3 是核心规则**，它的实现用 CTE 把"明细汇总"和"报送合计"两张视图对齐后求差：

```sql
WITH d AS (SELECT region_code, stat_month, direction, SUM(amount_wan) detail_sum
           FROM dw.monthly_report WHERE row_type='detail' GROUP BY 1,2,3),
     t AS (SELECT region_code, stat_month, direction, MAX(amount_wan) total_amt
           FROM dw.monthly_report WHERE row_type='total' GROUP BY 1,2,3)
SELECT ... FROM d JOIN t USING (region_code, stat_month, direction)
WHERE ABS(t.total_amt - d.detail_sum) > 0.01;
```

## 结果

| 规则 | 问题数 |
|---|---|
| R1 金额为空 | 2 |
| R2 重复行 | 3 |
| R3 合计不平 | 6 |
| R4 金额为负 | 0 |
| R5 指标缺失 | 0 |
| R6 合计行重复 | 1 |
| **合计** | **12**（高危 9） |

**12 条告警 → 3 类根因：**

| 根因 | 表现 | 差额特征 | 处理动作 |
|---|---|---|---|
| 上游合计多报 | 吐鲁番 2026-07 | 收入支出各 +120.00，**差额完全一致** | 退回重报 |
| 明细金额为空 | 乌鲁木齐 2026-01 / 05 | 明细 < 合计，差额较大 | 标记该月不可用，要求补齐 |
| 重复报送 | 伊犁州 2026-01 | 明细 > 合计，**差额为负** | 接入层去重 |

**关键洞察一：差额的符号和一致性，本身就是诊断线索。**正的、成规律的差额指向报送逻辑错误；负的指向重复计算；大额零散差额指向明细缺失。只按告警条数派人修要修 12 次，按根因修只要 3 个动作。

**关键洞察二：规则是在踩坑中补出来的。**R3 用 `MAX()` 取合计值，前提是"每个维度只有一行合计"——这个假设没人验证过。核查后发现伊犁州有一行重复的合计，于是补了 R6 做唯一性校验。如果两行合计金额不同，`MAX()` 会静默取大的那条，得到一个"看起来对上了其实错了"的结果。

## 技术要点

- **配置驱动的多模板映射**：四个地区四种列名，用字典描述而不是 `if-else` 分支，新增地区只加一条配置
- **单位统一**：哈密报送的是「元」，其余是「万元」，在接入层统一到万元并在日志里留痕
- **去重与空值只打标不删行**：保留可追溯性，`is_duplicate` / `is_null_amount` 交给下游判断
- **每条问题带文件 + 行号**：能直接回到原始报送文件核对
- **事实与判断分库存放**：`dw` 存数据，`qc` 存校验结论，重跑质检不污染原始数据
- **规则字典表 `qc.rule`**：报告从字典左连告警，所以"跑了但没问题"的规则（R4/R5）也会显示为 0，而不是从报告里消失
- **报告零硬编码**：规则数、问题数、根因分类全部从数据库动态生成，改规则不需要改模板

## 局限

- 原始数据涉密，仓库内为**按真实表结构与问题类型复刻的样例数据**。问题类型与真实情况一致：单位不统一、合计不平、空值、重复报送、模板升级滞后；因此结论可验证，但数字不代表真实业务规模
- 只做了单月平衡校验，没有做跨月/跨年勾稽（如年初结转、年末决算）
- 规则是硬编码的阈值（0.01），没有做按指标配置的差异化容差

## BI 看板

![数据看板](docs/dashboard.png)

**4 个 KPI + 4 张图，支持按地区下钻：**

| 图表 | 回答什么问题 |
|---|---|
| 月度收支趋势 | 有没有季节性、年末集中支出有多猛 |
| 各地区收支对比 | 规模差异多大，资源该往哪投 |
| 支出构成 | 哪个科目占大头 |
| 数据质量问题分布 | 该先修哪个地区 |

**设计取舍：**

- **用 ECharts 而不是 Streamlit**：零依赖，双击 HTML 就能演示，面试现场不会因为装包失败翻车；ECharts 也是国内大屏的事实标准
- **ECharts 本地 vendor**：不依赖 CDN，离线可开
- **KPI 用亿元、明细用万元**：财政数据的真实量级用亿元更好读，但存储和计算仍以万元为单位，避免精度损失
- **金额为空的行不计入金额**：这类问题由 R1 单独报出，不能被"算成 0"掩盖
- **质量分布图不随地区筛选变化**：它回答的是"该先修谁"，必须始终显示全部地区

## 技术栈

Python（pandas）· MySQL 8（CTE / 多表关联 / 聚合）· ECharts 5 · Docker Compose

## 快速开始

```bash
docker compose up -d                       # MySQL 8 → 3308
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python src/00_gen_raw.py                   # 生成脱敏样例数据
python src/01_ingest.py                    # 接入：映射 / 换算 / 去重

docker compose exec -T mysql mysql -uroot -preport123 --default-character-set=utf8mb4 < sql/01_init.sql
docker compose exec -T mysql mysql -uroot -preport123 --default-character-set=utf8mb4 --local-infile=1 < sql/10_load.sql
docker compose exec -T mysql mysql -uroot -preport123 --default-character-set=utf8mb4 < sql/20_checks.sql

python src/03_report.py                    # → docs/校验报告.md
```

再生成一份可以直接打开、可以截图的可视化报告：

```bash
python src/04_html_report.py        # → docs/校验报告.html（双击用浏览器打开）
python src/05_bi_dashboard.py       # → docs/看板.html（BI 看板，支持按地区下钻）
```
