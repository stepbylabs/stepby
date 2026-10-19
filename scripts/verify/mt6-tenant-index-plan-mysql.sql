-- =============================================================================
-- scripts/verify/mt6-tenant-index-plan-mysql.sql —— MT-6 多租户索引执行计划复现（MySQL 8）
-- =============================================================================
-- 台账：MT-6；文档口径见 deploy/README.md §7.1「多租户索引执行计划（MT-6）」。
-- PostgreSQL 同款对照：scripts/verify/mt6-tenant-index-plan-pg.sql（两份要一起看：MT-6 的
--   结论是"两方言在同一倾斜数据下行为不同"，只跑一份必然得出片面判断）。
--
-- 跑法（默认行为即可当门禁：任何语句失败 ⇒ mysql 客户端非 0 退出；**不要加 --force**）：
--   mysql -u <user> -p <db> < scripts/verify/mt6-tenant-index-plan-mysql.sql
--   docker 版：docker exec -i <mysql容器> mysql -u<user> -p<pwd> <db> < 本文件
--
-- 复现的是什么：
--   生产形态的列表查询 `WHERE tenant_id = ? ORDER BY <time> DESC LIMIT 20` 在两种索引下、
--   三种租户占比下，MySQL 到底选什么计划：
--     A 表 = (tenant_id, login_time) 复合索引     —— 索引顺序即可满足 ORDER BY DESC
--     B 表 = 只有 (tenant_id) 单列索引            —— 大量真表现状（idx_x_tid），排序无法省
--   占比取 60% / 35% / 5%（生产里的倾斜分布），另加一条 **100%（单租户独占整表）** 的极端档。
--
-- 结论（本脚本实测得到；deploy/README.md §7.1 已按此订正）：
--   ① A 表 5.5 万行：三个占比租户全部 `ref` + `Backward index scan`，键读≈LIMIT、无 filesort；
--   ② A 表 1 千行小表：60% / 35% / 5% 三档**同样命中索引**（旧文档写的"小表大占比会全表扫
--      + filesort"在 60% 这一档**复现不出来**）；
--   ③ 真正触发"全表扫描 + filesort"的是 **租户占比≈100%**（单租户独占整表，A 表 3000 行档）：
--      此时索引选择率≈1，optimizer 判定"回表 3000 次不如顺扫聚簇索引" ⇒ type=ALL +
--      Using where; Using filesort。这就是 MT-6 该记的**准确触发条件**，
--      而不是"小表 + 大占比"这种含糊说法。
--      —— **同一形态 PostgreSQL 仍命中索引且无 Sort**（pg 版 C 表探针实测），所以这条差异
--      是方言差异，不是数据问题；单租户/私有化部署正是落在这里的那一档。
--   ④ B 表（只有 idx_x_tid）：任何占比都必然 filesort（索引里没有排序列）⇒ 列表页要按时间
--      排序，(tenant_id, time) 复合索引不是优化项而是**必需项**。
--   ⇒ 所以"必须命中索引"不能当成 MySQL 小表断言（②），但"租户独占整表会退化成全表扫"
--     是真实存在的形态（③），单租户/私有化部署（整库只有一个租户）正好落在这里。
--
-- 判定手段为什么用 Handler/Sort 计数器的**前后差值**：
--   MySQL 的 `performance_schema.session_status` 与 `SHOW SESSION STATUS` 逐变量等值（实测），
--   因此能在 SQL 里取值入库；但 `FLUSH STATUS` 只清"会话起点"，本脚本前面还有造数 INSERT，
--   绝对值带着造数量（实测 6001），必须用 after−before 的**差值**才反映探针本身。
--   第一版按 FLUSH 后的绝对值判定 ⇒ 六条探针全部读成 0/2 之类的无意义数，判定当然错。
-- =============================================================================

-- ---------- 准备 ----------
DROP TABLE IF EXISTS mt6_index_verdict;
DROP TABLE IF EXISTS mt6_probe_tt;
DROP TABLE IF EXISTS mt6_probe_t1;
DROP TABLE IF EXISTS mt6_probe_solo;
DROP PROCEDURE IF EXISTS mt6_probe;
DROP PROCEDURE IF EXISTS mt6_assert;

-- 形状对齐真表（tenant_id bigint + 时间列 + 正文列，决定回表要不要读宽行）
CREATE TABLE mt6_probe_tt (
    id         bigint NOT NULL AUTO_INCREMENT,
    tenant_id  bigint NOT NULL,
    login_time datetime NOT NULL,
    status     char(1) NOT NULL DEFAULT '0',
    msg        varchar(200) NOT NULL,
    PRIMARY KEY (id),
    KEY idx_mt6_probe_tt_tid_time (tenant_id, login_time)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4;

CREATE TABLE mt6_probe_t1 (
    id         bigint NOT NULL AUTO_INCREMENT,
    tenant_id  bigint NOT NULL,
    login_time datetime NOT NULL,
    status     char(1) NOT NULL DEFAULT '0',
    msg        varchar(200) NOT NULL,
    PRIMARY KEY (id),
    KEY idx_mt6_probe_t1_tid (tenant_id)      -- 只有单列索引：排序列不在索引里
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4;

CREATE TABLE mt6_probe_solo (
    id         bigint NOT NULL AUTO_INCREMENT,
    tenant_id  bigint NOT NULL,
    login_time datetime NOT NULL,
    status     char(1) NOT NULL DEFAULT '0',
    msg        varchar(200) NOT NULL,
    PRIMARY KEY (id),
    KEY idx_mt6_probe_solo_tid_time (tenant_id, login_time)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4;

CREATE TABLE mt6_index_verdict (
    probe        varchar(64) NOT NULL,
    tbl          varchar(32) NOT NULL,
    tenant       bigint      NOT NULL,
    expect_kind  varchar(8)  NOT NULL,
    rnd_next     bigint      NOT NULL,   -- 顺序行读：全表扫的特征量
    key_reads    bigint      NOT NULL,   -- 键读：走索引的特征量
    sort_rows    bigint      NOT NULL,   -- 需要额外排序的行数：filesort 的特征量
    rows_total   bigint      NOT NULL,
    exec_rows    bigint      NOT NULL
);

-- 递归 CTE 造数（MySQL 没有 generate_series；默认 depth=1000 会截断，用完恢复）
-- 连接字符集必须是 utf8mb4：探针标签里有中文，latin1 连接会把它们存成乱码
SET NAMES utf8mb4;

SET SESSION cte_max_recursion_depth = 40000;

-- A 表：5.5 万行，60% / 35% / 5%
INSERT INTO mt6_probe_tt (tenant_id, login_time, msg)
WITH RECURSIVE s(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM s WHERE n < 33000)
SELECT 1, TIMESTAMP('2025-01-01') + INTERVAL FLOOR(RAND(n) * 525600) MINUTE, 'row-t1' FROM s;
INSERT INTO mt6_probe_tt (tenant_id, login_time, msg)
WITH RECURSIVE s(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM s WHERE n < 19250)
SELECT 2, TIMESTAMP('2025-01-01') + INTERVAL FLOOR(RAND(n) * 525600) MINUTE, 'row-t2' FROM s;
INSERT INTO mt6_probe_tt (tenant_id, login_time, msg)
WITH RECURSIVE s(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM s WHERE n < 2750)
SELECT 3, TIMESTAMP('2025-01-01') + INTERVAL FLOOR(RAND(n) * 525600) MINUTE, 'row-t3' FROM s;

-- B 表：同规模同分布，只是没有 (tenant_id, login_time) 复合索引
INSERT INTO mt6_probe_t1 (tenant_id, login_time, msg)
SELECT tenant_id, login_time, msg FROM mt6_probe_tt;

-- C 表：单租户独占整表（③的触发条件）
INSERT INTO mt6_probe_solo (tenant_id, login_time, msg)
WITH RECURSIVE s(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM s WHERE n < 3000)
SELECT 9, TIMESTAMP('2025-01-01') + INTERVAL FLOOR(RAND(n) * 500000) MINUTE, 'solo' FROM s;

SET SESSION cte_max_recursion_depth = DEFAULT;

-- ANALYZE 是前提：InnoDB 持久统计不会随写自动刷新到最新，没有准确统计，
-- planner 的"走不走索引"与生产环境看到的完全是两件事。
ANALYZE TABLE mt6_probe_tt;
ANALYZE TABLE mt6_probe_t1;
ANALYZE TABLE mt6_probe_solo;

SELECT '规模' AS step,
       (SELECT COUNT(*) FROM mt6_probe_tt) AS a_55k,
       (SELECT COUNT(*) FROM mt6_probe_tt WHERE tenant_id = 1) AS a_t1,
       (SELECT COUNT(*) FROM mt6_probe_t1) AS b_55k,
       (SELECT COUNT(*) FROM mt6_probe_solo) AS c_solo;

-- ---------- 探针过程：前后快照取差值，顺带打印 EXPLAIN ----------
DELIMITER //
CREATE PROCEDURE mt6_probe(
    IN p_probe varchar(64), IN p_tbl varchar(32), IN p_tid bigint, IN p_expect varchar(8))
BEGIN
    DECLARE b_rnd  BIGINT DEFAULT 0;
    DECLARE b_key  BIGINT DEFAULT 0;
    DECLARE b_sort BIGINT DEFAULT 0;
    DECLARE a_rnd  BIGINT DEFAULT 0;
    DECLARE a_key  BIGINT DEFAULT 0;
    DECLARE a_sort BIGINT DEFAULT 0;
    DECLARE total  BIGINT DEFAULT 0;

    SELECT CAST(variable_value AS UNSIGNED) INTO b_rnd
      FROM performance_schema.session_status WHERE variable_name = 'Handler_read_rnd_next';
    SELECT CAST(variable_value AS UNSIGNED) INTO b_key
      FROM performance_schema.session_status WHERE variable_name = 'Handler_read_key';
    SELECT CAST(variable_value AS UNSIGNED) INTO b_sort
      FROM performance_schema.session_status WHERE variable_name = 'Sort_rows';

    -- 生产形态的查询原文（给人看的计划就是它）
    SET @q = CONCAT('SELECT id, tenant_id, login_time, status, msg FROM ', p_tbl,
                    ' WHERE tenant_id = ', p_tid, ' ORDER BY login_time DESC LIMIT 20');
    SET @ex = CONCAT('EXPLAIN ', @q);
    PREPARE st FROM @ex; EXECUTE st; DEALLOCATE PREPARE st;

    -- 真跑一次才有计数器。用 COUNT(*) INTO 包一层**只为把 20 行结果咽掉**：
    -- 带 LIMIT 的派生表不会被 merge 掉，内层仍是同一条索引/全表访问路径。
    SET @run = CONCAT('SELECT COUNT(*), MAX(login_time) INTO @c, @m FROM (', @q, ') mt6_exec');
    PREPARE sq FROM @run; EXECUTE sq; DEALLOCATE PREPARE sq;

    SELECT CAST(variable_value AS UNSIGNED) INTO a_rnd
      FROM performance_schema.session_status WHERE variable_name = 'Handler_read_rnd_next';
    SELECT CAST(variable_value AS UNSIGNED) INTO a_key
      FROM performance_schema.session_status WHERE variable_name = 'Handler_read_key';
    SELECT CAST(variable_value AS UNSIGNED) INTO a_sort
      FROM performance_schema.session_status WHERE variable_name = 'Sort_rows';
    SET @sql_total = CONCAT('SELECT COUNT(*) INTO @total FROM ', p_tbl);
    PREPARE tq FROM @sql_total; EXECUTE tq; DEALLOCATE PREPARE tq;
    SET total = @total;

    INSERT INTO mt6_index_verdict
    VALUES (p_probe, p_tbl, p_tid, p_expect,
            a_rnd - b_rnd, a_key - b_key, a_sort - b_sort, total, @c);
END //

-- ---------- 断言过程：与期望不符即 SIGNAL（⇒ 客户端非 0 退出） ----------
-- 计数器语义（实测得到，别按字面猜）：
--   Handler_read_key   = **索引搜索次数**（≈范围起点数），不是"读了多少行"：一条 ref+LIMIT 20
--                        的查询只记 4 次左右 ⇒ 绝不能用它当"读行数"来判"有没有走索引"。
--   Handler_read_rnd_next = 顺序行读次数。**type=ALL 的探针**里它≈表行数（实测单租户独占
--                        3000 行时 3022），这是判"全表扫"的主判据；而 ref / ref+filesort 的
--                        探针里它只有 21 —— 因为脚本用 COUNT(*) 包了一层派生表把 20 行结果咽掉，
--                        21 反映的是**派生表自己的顺序读**，不是内层扫描量。
--                        ⇒ 判"ref 还是 ALL"只能用"rnd_next 是否与表行数同量级"这一条，
--                          不能用它反推"索引路径读了多少行"。
--   Sort_rows          = 进入排序器的行数：0 ⇒ 索引顺序直接满足 ORDER BY；>0 ⇒ filesort。
--                        （注意 LIMIT 下它也可能只记到 LIMIT 量级，所以只用来判"有没有排序"，
--                          不用来判"排了多少行"。）
--   因此三类判据实际只用：sort_rows（有没有 filesort）+ rnd_next 与 rows_total 的比例（是不是
--   全表扫），并且一律用 after−before 的差值（FLUSH STATUS 之后仍有造数量，见文件头）。
CREATE PROCEDURE mt6_assert()
BEGIN
    DECLARE bad INT DEFAULT 0;
    SELECT COUNT(*) INTO bad FROM mt6_index_verdict
    WHERE (expect_kind = 'index' AND NOT (sort_rows = 0 AND rnd_next <= 40))
       OR (expect_kind = 'sort'   AND NOT (sort_rows >= 20))
       OR (expect_kind = 'scan'   AND NOT (rnd_next >= CAST(rows_total * 0.5 AS SIGNED) AND sort_rows >= 20));

    IF bad > 0 THEN
        SET @mt6_msg = CONCAT('MT6-MYSQL FAIL：', bad,
            ' 条探针与 mt6-tenant-index-plan-mysql.sql 头部记录的结论不符 ⇒ MySQL 代价模型口径变了，',
            '必须回改该文件头部与 deploy/README.md §7.1，不要让门禁自己猜。');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = @mt6_msg;
    END IF;
END //
DELIMITER ;

-- ---------- 档 1：A 表 5.5 万行（复合索引），三档占比 ----------
CALL mt6_probe('A表5.5万-租户1(60%)', 'mt6_probe_tt', 1, 'index');
CALL mt6_probe('A表5.5万-租户2(35%)', 'mt6_probe_tt', 2, 'index');
CALL mt6_probe('A表5.5万-租户3(5%)',  'mt6_probe_tt', 3, 'index');

-- ---------- 档 2：A 表小表（千行级）三档占比（旧文档说这里会全表扫，实测看是否） ----------
DELETE FROM mt6_probe_tt WHERE tenant_id IN (1, 2, 3);
INSERT INTO mt6_probe_tt (tenant_id, login_time, msg)
WITH RECURSIVE s(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM s WHERE n < 600)
SELECT 1, TIMESTAMP('2025-01-01') + INTERVAL FLOOR(RAND(n) * 500000) MINUTE, 'small-t1' FROM s;
INSERT INTO mt6_probe_tt (tenant_id, login_time, msg)
WITH RECURSIVE s(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM s WHERE n < 350)
SELECT 2, TIMESTAMP('2025-01-01') + INTERVAL FLOOR(RAND(n) * 500000) MINUTE, 'small-t2' FROM s;
INSERT INTO mt6_probe_tt (tenant_id, login_time, msg)
WITH RECURSIVE s(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM s WHERE n < 50)
SELECT 3, TIMESTAMP('2025-01-01') + INTERVAL FLOOR(RAND(n) * 500000) MINUTE, 'small-t3' FROM s;
ANALYZE TABLE mt6_probe_tt;

CALL mt6_probe('A表1千行-租户1(60%)', 'mt6_probe_tt', 1, 'index');
CALL mt6_probe('A表1千行-租户2(35%)', 'mt6_probe_tt', 2, 'index');
CALL mt6_probe('A表1千行-租户3(5%)',  'mt6_probe_tt', 3, 'index');

-- ---------- 档 3：C 表单租户独占（③的真实触发条件） ----------
CALL mt6_probe('C表3千行-单租户独占100%', 'mt6_probe_solo', 9, 'scan');

-- ---------- 档 4：B 表（只有 idx_x_tid）⇒ 排序列不在索引里，必然 filesort ----------
CALL mt6_probe('B表5.5万-租户1(60%)-无时间索引', 'mt6_probe_t1', 1, 'sort');
CALL mt6_probe('B表5.5万-租户3(5%)-无时间索引',  'mt6_probe_t1', 3, 'sort');

-- ---------- 判定 ----------
SELECT probe,
       expect_kind,
       rnd_next,
       key_reads,
       sort_rows,
       rows_total,
       exec_rows,
       CASE
           WHEN expect_kind = 'index' AND sort_rows = 0 AND rnd_next <= 40
               THEN '符合：索引顺序满足排序、无 filesort'
           WHEN expect_kind = 'sort' AND sort_rows >= 20
               THEN '符合：出现 filesort（排序列不在索引里）'
           WHEN expect_kind = 'scan' AND rnd_next >= CAST(rows_total * 0.5 AS SIGNED) AND sort_rows >= 20
               THEN '符合：全表扫描 + filesort'
           ELSE CONCAT('不符合：expect=', expect_kind, ' rnd=', rnd_next, ' key=', key_reads, ' sort=', sort_rows)
       END AS verdict
FROM mt6_index_verdict
ORDER BY tbl, probe;

CALL mt6_assert();

SELECT 'MT6-MYSQL PASS' AS result, COUNT(*) AS probes FROM mt6_index_verdict;

DROP PROCEDURE mt6_assert;
DROP PROCEDURE mt6_probe;
DROP TABLE mt6_index_verdict;
DROP TABLE mt6_probe_tt;
DROP TABLE mt6_probe_t1;
DROP TABLE mt6_probe_solo;
