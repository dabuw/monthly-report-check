-- ============================================================
-- 10. 装载：CSV → dw（维度表 + 事实表）
-- ============================================================

TRUNCATE TABLE dw.region;
LOAD DATA LOCAL INFILE '/data/dim_region.csv'
INTO TABLE dw.region
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 LINES
(region_code, region_name, @region_key);

TRUNCATE TABLE dw.item;
LOAD DATA LOCAL INFILE '/data/dim_item.csv'
INTO TABLE dw.item
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 LINES
(item_code, item_std_name, @item_old_name, direction);

TRUNCATE TABLE dw.monthly_report;
LOAD DATA LOCAL INFILE '/data/clean/monthly_item.csv'
INTO TABLE dw.monthly_report
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 LINES
(region_code, stat_month, item_code, item_name_raw, item_std_name, direction,
 row_type, amount_wan, is_duplicate, is_null_amount, src_file, row_no);

SELECT 'dw.region' AS t, COUNT(*) AS n FROM dw.region
UNION ALL SELECT 'dw.item', COUNT(*) FROM dw.item
UNION ALL SELECT 'dw.monthly_report', COUNT(*) FROM dw.monthly_report
UNION ALL SELECT '  明细行', COUNT(*) FROM dw.monthly_report WHERE row_type = 'detail'
UNION ALL SELECT '  合计行', COUNT(*) FROM dw.monthly_report WHERE row_type = 'total';
