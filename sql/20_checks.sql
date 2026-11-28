-- ============================================================
-- 20. 质检规则：六条
--
-- 规则以 SQL 表达而非一次性检查，为的是三件事：
--   1. 可重复 —— 每批数据到货后重跑，规则不依赖人的记忆
--   2. 可追溯 —— 每条问题都带来源文件与行号
--   3. 可下钻 —— 从地区到月份到明细逐层定位
--
-- 规则清单：
--   R1 金额为空        HIGH
--   R2 重复行          MEDIUM   （接入层已打标，此处复核）
--   R3 合计与明细不平  HIGH     （核心规则）
--   R4 金额为负        HIGH
--   R5 指标缺失        MEDIUM
--   R6 合计行重复      HIGH     （保证 R3 的前提：每个维度只有一行合计）
-- ============================================================

TRUNCATE TABLE qc.issue;

-- ---------- R1 金额为空 ----------
INSERT INTO qc.issue (rule_code, rule_name, severity, region_code, stat_month, item_code, detail)
SELECT 'R1', '金额为空', 'HIGH', region_code, stat_month, item_code,
       CONCAT(src_file, ' 第 ', row_no, ' 行')
FROM dw.monthly_report
WHERE row_type = 'detail'
  AND (amount_wan IS NULL OR is_null_amount = 1);

-- ---------- R2 重复行 ----------
INSERT INTO qc.issue (rule_code, rule_name, severity, region_code, stat_month, item_code, detail)
SELECT 'R2', '重复行', 'MEDIUM', region_code, stat_month, item_code,
       CONCAT(src_file, ' 第 ', row_no, ' 行，金额 ', amount_wan)
FROM dw.monthly_report
WHERE is_duplicate = 1;

-- ---------- R3 合计与明细不平（核心规则） ----------
-- 逻辑：明细按 地区 × 月 × 方向 汇总，与合计行求差，差额超过 0.01 即报出
INSERT INTO qc.issue (rule_code, rule_name, severity, region_code, stat_month, item_code, detail, amount_diff)
WITH d AS (
    SELECT region_code, stat_month, direction, ROUND(SUM(amount_wan), 2) AS detail_sum
    FROM dw.monthly_report
    WHERE row_type = 'detail'
    GROUP BY region_code, stat_month, direction
),
t AS (
    SELECT region_code, stat_month, direction, ROUND(MAX(amount_wan), 2) AS total_amt, MAX(src_file) AS src
    FROM dw.monthly_report
    WHERE row_type = 'total'
    GROUP BY region_code, stat_month, direction
)
SELECT 'R3', '合计与明细不平', 'HIGH',
       d.region_code, d.stat_month, NULL,
       CONCAT(d.direction, '：明细合计 ', d.detail_sum, '，报送合计 ', t.total_amt, '（', t.src, '）'),
       ROUND(t.total_amt - d.detail_sum, 2)
FROM d
JOIN t ON t.region_code = d.region_code
      AND t.stat_month = d.stat_month
      AND t.direction = d.direction
WHERE ABS(t.total_amt - d.detail_sum) > 0.01;

-- ---------- R4 金额为负 ----------
INSERT INTO qc.issue (rule_code, rule_name, severity, region_code, stat_month, item_code, detail)
SELECT 'R4', '金额为负', 'HIGH', region_code, stat_month, item_code,
       CONCAT('金额 ', amount_wan, '，', src_file, ' 第 ', row_no, ' 行')
FROM dw.monthly_report
WHERE row_type = 'detail' AND amount_wan < 0;

-- ---------- R5 指标缺失 ----------
-- 每个地区每月应有 8 个明细指标，少于该数量即报出
INSERT INTO qc.issue (rule_code, rule_name, severity, region_code, stat_month, item_code, detail)
WITH expect AS (SELECT COUNT(*) AS n FROM dw.item),
cnt AS (
    SELECT region_code, stat_month, COUNT(DISTINCT item_code) AS c
    FROM dw.monthly_report
    WHERE row_type = 'detail'
    GROUP BY region_code, stat_month
)
SELECT 'R5', '指标缺失', 'MEDIUM', cnt.region_code, cnt.stat_month, NULL,
       CONCAT('应有 ', e.n, ' 项，实际 ', cnt.c, ' 项')
FROM cnt CROSS JOIN expect e
WHERE cnt.c < e.n;

-- ---------- R6 合计行重复 ----------
INSERT INTO qc.issue (rule_code, rule_name, severity, region_code, stat_month, item_code, detail)
SELECT 'R6', '合计行重复', 'HIGH', region_code, stat_month, NULL,
       CONCAT(direction, ' 方向出现 ', COUNT(*), ' 行合计')
FROM dw.monthly_report
WHERE row_type = 'total'
GROUP BY region_code, stat_month, direction
HAVING COUNT(*) > 1;
-- ============================================================
-- 结果总览
-- ============================================================
SELECT rule_code AS rule, rule_name AS name, severity AS severity, COUNT(*) AS issue_cnt
FROM qc.issue
GROUP BY rule_code, rule_name, severity
ORDER BY rule_code;

SELECT 'ALL' AS rule, '' AS name, '' AS severity, COUNT(*) AS issue_cnt FROM qc.issue;
