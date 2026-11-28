-- ============================================================
-- 01. 建库：dw（数据仓库）+ qc（质检结果）
-- 为什么分两个库：dw 是"事实"，qc 是"判断"。
-- 事实和判断分开存，重跑质检不会污染原始数据。
-- ============================================================

CREATE DATABASE IF NOT EXISTS dw DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS qc DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

-- 维度：地区
DROP TABLE IF EXISTS dw.region;
CREATE TABLE dw.region (
    region_code VARCHAR(10)  NOT NULL,
    region_name VARCHAR(60)  NOT NULL,
    PRIMARY KEY (region_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 维度：指标
DROP TABLE IF EXISTS dw.item;
CREATE TABLE dw.item (
    item_code     VARCHAR(20) NOT NULL,
    item_std_name VARCHAR(60) NOT NULL,
    direction     VARCHAR(10) NOT NULL COMMENT 'income / expense',
    PRIMARY KEY (item_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 事实：报送明细（标准结构）
DROP TABLE IF EXISTS dw.monthly_report;
CREATE TABLE dw.monthly_report (
    id             BIGINT       NOT NULL AUTO_INCREMENT,
    region_code    VARCHAR(10)  NOT NULL,
    stat_month     CHAR(7)      NOT NULL COMMENT 'YYYY-MM',
    item_code      VARCHAR(20)  NOT NULL COMMENT 'TOTAL 表示合计行',
    item_name_raw  VARCHAR(60)  NULL COMMENT '上游原文名称',
    item_std_name  VARCHAR(60)  NULL COMMENT '标准化后名称',
    direction      VARCHAR(10)  NULL,
    row_type       VARCHAR(10)  NOT NULL COMMENT 'detail / total',
    amount_wan     DECIMAL(14,2) NULL,
    is_duplicate   TINYINT      NOT NULL DEFAULT 0,
    is_null_amount TINYINT      NOT NULL DEFAULT 0,
    src_file       VARCHAR(60)  NULL,
    row_no         INT          NULL COMMENT '原始文件行号，用于回溯',
    PRIMARY KEY (id),
    KEY idx_region_month (region_code, stat_month),
    KEY idx_row_type (row_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 质检结果
DROP TABLE IF EXISTS qc.issue;
CREATE TABLE qc.issue (
    issue_id    BIGINT       NOT NULL AUTO_INCREMENT,
    rule_code   VARCHAR(10)  NOT NULL,
    rule_name   VARCHAR(60)  NOT NULL,
    severity    VARCHAR(10)  NOT NULL COMMENT 'HIGH / MEDIUM / LOW',
    region_code VARCHAR(10)  NULL,
    stat_month  CHAR(7)      NULL,
    item_code   VARCHAR(20)  NULL,
    detail      VARCHAR(255) NULL,
    amount_diff DECIMAL(14,2) NULL COMMENT '合计与明细的差额',
    PRIMARY KEY (issue_id),
    KEY idx_rule (rule_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ------------------------------------------------------------
-- 规则字典：哪些规则被定义过
-- 没有这张表，"规则数"就只能从告警里数——但没抓到问题的规则会消失，
-- 于是你永远不知道 R4/R5 是"没问题"还是"没跑"
-- ------------------------------------------------------------
DROP TABLE IF EXISTS qc.rule;
CREATE TABLE qc.rule (
    rule_code VARCHAR(10)  NOT NULL,
    rule_name VARCHAR(60)  NOT NULL,
    severity  VARCHAR(10)  NOT NULL,
    rule_desc VARCHAR(200) NULL COMMENT '规则含义',
    PRIMARY KEY (rule_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO qc.rule (rule_code, rule_name, severity, rule_desc) VALUES
('R1', '金额为空',        'HIGH',   '明细行金额为空'),
('R2', '重复行',          'MEDIUM', '同一业务主键出现多行'),
('R3', '合计与明细不平',  'HIGH',   '明细汇总与报送合计差额 > 0.01'),
('R4', '金额为负',        'HIGH',   '明细行金额 < 0'),
('R5', '指标缺失',        'MEDIUM', '某地区某月明细指标数 < 8'),
('R6', '合计行重复',      'HIGH',   '同一 地区×月×方向 出现多行合计');
