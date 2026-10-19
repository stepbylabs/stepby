-- =============================================================================
-- scripts/verify/mt6-tenant-index-plan-pg.sql —— MT-6 多租户索引执行计划复现（PostgreSQL）
-- =============================================================================
-- 台账：MT-6；文档口径见 deploy/README.md §7.1「多租户索引执行计划（MT-6）」。
-- MySQL 同款对照：scripts/verify/mt6-tenant-index-plan-mysql.sql（两份必须一起看，
--   MT-6 的结论是"两方言在同一倾斜数据下行为不同"，只跑一份必然得出片面判断）。
--
-- 跑法（必须带 ON_ERROR_STOP，否则断言失败也只会打印一行继续跑）：
--   psql -v ON_ERROR_STOP=1 -h <host> -U <user> -d <db> -f scripts/verify/mt6-tenant-index-plan-pg.sql
--   docker 版：docker cp 本文件进容器后
--             docker exec <pg容器> psql -v ON_ERROR_STOP=1 -U <u> -d <db> -f /tmp/mt6.sql
--
-- 复现的是什么：
--   生产里租户数据是**倾斜**的（平台租户占大头、小租户只占零头），列表页的查询形态固定是
--   `WHERE tenant_id = ? ORDER BY <time> DESC LIMIT 20`。索引 `idx_{table}_tid_time` 是
--   (tenant_id, <time>) 的 btree（真表形态见 sys_logininfor / sys_oper_log）。
--   理想情况下这个形态应走"索引倒序扫 + Limit 取 20 行"，而不是"全表扫 + 排序 + 截断"。
--   代价模型会不会因为"某个租户几乎等于整表"而放弃索引 —— 这就是 MT-6 要钉死的问题。
--
-- 结论（本脚本实测得到，deploy/README.md §7.1 已按此订正；10 条探针全部符合期望）：
--   ① (tenant_id, login_time) 复合索引下，5.5 万行与 1 千行两档、60%/35%/5% 三档占比**全部
--      命中索引**，计划是 `Limit → Index Scan Backward using idx_..._tid_time`，**没有 Sort
--      节点** —— 因为 (tenant_id, time) 的 btree 顺序本身就满足 ORDER BY time DESC，LIMIT 20
--      只取前 20 个键。
--   ② **单租户独占整表**（3000 行全属一个租户，即私有化/单租户部署的常态）在 PostgreSQL 上
--      也照样命中索引、无 Sort；而 MySQL 在同形态下选 **全表扫描 + filesort**
--      （见 mysql 版结论③）。这才是 MT-6 真正要记的方言差异，**不是**旧文档写的
--      "MySQL 小表 + 大占比(60%) 会全表扫"——那个形态实测复现不出来。
--   ③ 只有 `idx_x_tid` 单列索引的表（大量真表现状）两方言**都必然排序**（Sort / Using
--      filesort）⇒ 列表页要按时间排序时，(tenant_id, time) 复合索引不是优化项而是必需项。
--   ⇒ 不要把"必须命中索引"写成 MySQL 的小表断言（它取决于占比）；要写成"占比接近 1 时
--     MySQL 会退化成全表扫 + filesort"，并且把"索引必须含排序列"当作硬约束来登记。
--
-- 判定手段为什么是 EXPLAIN (FORMAT JSON) 而不是 pg_stat 计数：
--   第一版这里用 `pg_stat_reset_single_table_counters()` + `seq_scan/idx_scan` 增量，实测
--   **不可靠**：PG 的累积统计按 PGSTAT_MIN_INTERVAL(1s) 分批落共享内存，紧跟查询之后读到的
--   常常是 0/0（六条探针全部误判"未命中"），`pg_sleep(1.3)` 后才看得见；而且重置之前那次
--   查询的挂起统计会在重置**之后**落地，把 seq_scan 平白加 2（同样实测到）。
--   改成 PL/pgSQL 里 `EXECUTE 'EXPLAIN (ANALYZE, FORMAT JSON) …' INTO j`、直接从计划 JSON 取
--   Node Type / Index Name：确定性、无时序依赖，判定用的就是 planner 的真实产物。
--   （EXPLAIN ANALYZE 会真跑查询，所以"真实执行"这一条也保住了。）
-- =============================================================================

\set ON_ERROR_STOP on
\timing off

DROP TABLE IF EXISTS mt6_index_verdict;
DROP TABLE IF EXISTS mt6_probe_big;
DROP TABLE IF EXISTS mt6_probe_small;
DROP TABLE IF EXISTS mt6_probe_solo;
DROP TABLE IF EXISTS mt6_probe_t1only;

-- 表形状对齐真表：tenant_id bigint + 时间列 + 正文列（决定"回表"要不要读宽行）
CREATE TABLE mt6_probe_big (
    id         bigserial PRIMARY KEY,
    tenant_id  bigint      NOT NULL,
    login_time timestamp   NOT NULL,
    status     char(1)     NOT NULL DEFAULT '0',
    msg        varchar(200) NOT NULL
);
CREATE TABLE mt6_probe_small (
    id         bigserial PRIMARY KEY,
    tenant_id  bigint      NOT NULL,
    login_time timestamp   NOT NULL,
    status     char(1)     NOT NULL DEFAULT '0',
    msg        varchar(200) NOT NULL
);
CREATE INDEX idx_mt6_probe_big_tid_time   ON mt6_probe_big   (tenant_id, login_time);
CREATE INDEX idx_mt6_probe_small_tid_time ON mt6_probe_small (tenant_id, login_time);

-- C 表：单租户独占整表（3000 行全是租户 9）—— MySQL 在这形态下退化成"全表扫 + filesort"，
-- PostgreSQL 怎么选正是 MT-6 要并记的方言差异。
CREATE TABLE mt6_probe_solo (
    id         bigserial PRIMARY KEY,
    tenant_id  bigint      NOT NULL,
    login_time timestamp   NOT NULL,
    status     char(1)     NOT NULL DEFAULT '0',
    msg        varchar(200) NOT NULL
);
CREATE INDEX idx_mt6_probe_solo_tid_time ON mt6_probe_solo (tenant_id, login_time);

-- D 表：**只有 idx_x_tid 单列索引**（大量真表的现状，如 sys_config/sys_dict_data）。
-- 排序列不在索引里 ⇒ 排序省不掉，这正是"(tenant_id, time) 复合索引是必需项"的对照组。
CREATE TABLE mt6_probe_t1only (
    id         bigserial PRIMARY KEY,
    tenant_id  bigint      NOT NULL,
    login_time timestamp   NOT NULL,
    status     char(1)     NOT NULL DEFAULT '0',
    msg        varchar(200) NOT NULL
);
CREATE INDEX idx_mt6_probe_t1only_tid ON mt6_probe_t1only (tenant_id);

CREATE TABLE mt6_index_verdict (
    probe       text    NOT NULL,
    tbl         text    NOT NULL,
    tenant      bigint  NOT NULL,
    top_node    text    NOT NULL,
    index_names text    NOT NULL,
    has_sort    boolean NOT NULL,
    plan_rows   bigint  NOT NULL,
    expect_kind text    NOT NULL,
    expect_idx  text    NOT NULL
);

-- 倾斜数据：60% / 35% / 5%（档 1 = 5.5 万行，档 2 = 1 千行）。
-- 时间戳打散到一年内，避免大量同键让统计信息失真。
INSERT INTO mt6_probe_big (tenant_id, login_time, msg)
SELECT v.tid, timestamp '2025-01-01' + (random() * interval '365 days')::interval, 'row-t' || v.tid
FROM (VALUES (1, 33000), (2, 19250), (3, 2750)) AS v(tid, n)
CROSS JOIN LATERAL generate_series(1, v.n);

INSERT INTO mt6_probe_small (tenant_id, login_time, msg)
SELECT v.tid, timestamp '2025-01-01' + (random() * interval '365 days')::interval, 'small-t' || v.tid
FROM (VALUES (1, 600), (2, 350), (3, 50)) AS v(tid, n)
CROSS JOIN LATERAL generate_series(1, v.n);

-- C 表：单租户独占 3000 行（与 MySQL 版 C 表同量，便于逐条对照）
INSERT INTO mt6_probe_solo (tenant_id, login_time, msg)
SELECT 9, timestamp '2025-01-01' + (random() * interval '365 days')::interval, 'solo'
FROM generate_series(1, 3000);

-- D 表：与 B 表同一份倾斜数据，只是索引只有 (tenant_id)
INSERT INTO mt6_probe_t1only (tenant_id, login_time, msg)
SELECT tenant_id, login_time, msg FROM mt6_probe_big;

-- ANALYZE 是这几档实验的前提：没有统计信息，planner 的取舍与生产环境无关。
ANALYZE mt6_probe_big;
ANALYZE mt6_probe_small;
ANALYZE mt6_probe_solo;
ANALYZE mt6_probe_t1only;

\echo ''
\echo '===== 造数规模 ====='
SELECT '档1 mt6_probe_big' AS probe_table, count(*) AS rows_total,
       count(*) FILTER (WHERE tenant_id = 1) AS t1_60pct,
       count(*) FILTER (WHERE tenant_id = 2) AS t2_35pct,
       count(*) FILTER (WHERE tenant_id = 3) AS t3_5pct
FROM mt6_probe_big
UNION ALL
SELECT '档2 mt6_probe_small', count(*),
       count(*) FILTER (WHERE tenant_id = 1),
       count(*) FILTER (WHERE tenant_id = 2),
       count(*) FILTER (WHERE tenant_id = 3)
FROM mt6_probe_small
UNION ALL
SELECT 'C mt6_probe_solo(单租户)', count(*), count(*), 0, 0 FROM mt6_probe_solo
UNION ALL
SELECT 'D mt6_probe_t1only(无时间索引)', count(*),
       count(*) FILTER (WHERE tenant_id = 1),
       count(*) FILTER (WHERE tenant_id = 2),
       count(*) FILTER (WHERE tenant_id = 3)
FROM mt6_probe_t1only;

-- ---------- 探针：四张表 × 多档租户，全部用计划 JSON 判定 ----------
DO $$
DECLARE
    j      jsonb;
    r      record;
    v_top  text;
    v_idx  text;
    v_sort boolean;
    v_rows bigint;
    q      text;
BEGIN
    -- (标签, 表名, 租户, 是否只取索引内两列, 期望类别, 期望命中的索引)
    -- expect_kind：'index' 必须命中 expect_idx 且计划里没有 Sort；'sort' 必须出现 Sort。
    FOR r IN
        SELECT * FROM (VALUES
            ('档1-5.5万行-租户1(60%)',          'mt6_probe_big',    1::bigint, false, 'index', 'idx_mt6_probe_big_tid_time'),
            ('档1-5.5万行-租户2(35%)',          'mt6_probe_big',    2::bigint, false, 'index', 'idx_mt6_probe_big_tid_time'),
            ('档1-5.5万行-租户3(5%)',           'mt6_probe_big',    3::bigint, false, 'index', 'idx_mt6_probe_big_tid_time'),
            ('档1-5.5万行-租户1(60%)覆盖索引',  'mt6_probe_big',    1::bigint, true,  'index', 'idx_mt6_probe_big_tid_time'),
            ('档2-1千行-租户1(60%)',            'mt6_probe_small',  1::bigint, false, 'index', 'idx_mt6_probe_small_tid_time'),
            ('档2-1千行-租户2(35%)',            'mt6_probe_small',  2::bigint, false, 'index', 'idx_mt6_probe_small_tid_time'),
            ('档2-1千行-租户3(5%)',             'mt6_probe_small',  3::bigint, false, 'index', 'idx_mt6_probe_small_tid_time'),
            ('C-3千行-单租户独占100%',          'mt6_probe_solo',   9::bigint, false, 'index', 'idx_mt6_probe_solo_tid_time'),
            ('D-5.5万行-租户1(60%)-无时间索引', 'mt6_probe_t1only', 1::bigint, false, 'sort',  'idx_mt6_probe_t1only_tid'),
            ('D-5.5万行-租户3(5%)-无时间索引',  'mt6_probe_t1only', 3::bigint, false, 'sort',  'idx_mt6_probe_t1only_tid')
        ) AS t(label, tbl, tid, covering, expect_kind, expect_idx)
    LOOP
        -- 覆盖索引形态只 SELECT (tenant_id, login_time)：这两列都在索引里 ⇒ 期望
        -- Index Only Scan；其余形态要取正文列 ⇒ 期望 Index Scan + 回表。
        IF r.covering THEN
            q := format('SELECT tenant_id, login_time FROM %I WHERE tenant_id = %s ORDER BY login_time DESC LIMIT 20',
                        r.tbl, r.tid);
        ELSE
            q := format('SELECT id, tenant_id, login_time, status, msg FROM %I WHERE tenant_id = %s ORDER BY login_time DESC LIMIT 20',
                        r.tbl, r.tid);
        END IF;

        EXECUTE 'EXPLAIN (ANALYZE, FORMAT JSON) ' || q INTO j;

        v_top  := j -> 0 -> 'Plan' ->> 'Node Type';
        v_idx  := COALESCE((SELECT string_agg(DISTINCT x #>> '{}', ',' ORDER BY x #>> '{}')
                            FROM jsonb_path_query(j, '$.**."Index Name"') x), '(无索引节点)');
        v_sort := EXISTS (SELECT 1 FROM jsonb_path_query(j, '$.**."Node Type"') x
                          WHERE x #>> '{}' IN ('Sort', 'Incremental Sort'));
        v_rows := COALESCE((j -> 0 -> 'Plan' ->> 'Plan Rows')::bigint, -1);

        INSERT INTO mt6_index_verdict
        VALUES (r.label, r.tbl, r.tid, v_top, v_idx, v_sort, v_rows, r.expect_kind, r.expect_idx);
    END LOOP;
END
$$;

-- ---------- 判定 ----------
\echo ''
\echo '===== 逐条判定（expect=index 必须命中指定索引且无 Sort；expect=sort 必须出现 Sort） ====='
SELECT probe,
       expect_kind,
       top_node,
       index_names,
       has_sort,
       plan_rows,
       CASE
           WHEN expect_kind = 'index' AND position(expect_idx IN index_names) > 0 AND NOT has_sort
               THEN '符合：命中 ' || expect_idx
           WHEN expect_kind = 'sort' AND has_sort
               THEN '符合：出现 Sort 节点（排序列不在索引里，省不掉）'
           ELSE CONCAT('不符合：expect=', expect_kind, ' idx=', index_names, ' has_sort=', has_sort)
       END AS verdict
FROM mt6_index_verdict
ORDER BY probe;

\echo ''
\echo '===== 计划原文（档 1 大占比租户 + 覆盖索引形态） ====='
EXPLAIN (ANALYZE, BUFFERS, COSTS off)
SELECT id, tenant_id, login_time, status, msg
FROM mt6_probe_big
WHERE tenant_id = 1
ORDER BY login_time DESC
LIMIT 20;

EXPLAIN (COSTS off)
SELECT tenant_id, login_time
FROM mt6_probe_big
WHERE tenant_id = 1
ORDER BY login_time DESC
LIMIT 20;

-- 判定写成异常而不是只打印，这样 CI / 预检脚本可以直接拿 psql 的退出码当门禁；哪天
-- planner 改了口径，门禁会要求回来改文档，而不是让人猜为什么红。
DO $$
DECLARE
    bad text;
BEGIN
    SELECT string_agg(probe, ', ' ORDER BY probe) INTO bad
    FROM mt6_index_verdict
    WHERE (expect_kind = 'index' AND NOT (position(expect_idx IN index_names) > 0 AND NOT has_sort))
       OR (expect_kind = 'sort'   AND NOT has_sort);
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'MT6-PG FAIL：以下探针与文件头/deploy README §7.1 记录的计划形态不符 ⇒ planner 口径变了，必须回改两处文档与索引设计：%', bad;
    END IF;
    RAISE NOTICE 'MT6-PG PASS：% 条探针全部符合期望计划形态（index=命中 (tenant_id, login_time) 且无 Sort；sort=出现 Sort）',
        (SELECT count(*) FROM mt6_index_verdict);
END
$$;

DROP TABLE mt6_index_verdict;
DROP TABLE mt6_probe_big;
DROP TABLE mt6_probe_small;
DROP TABLE mt6_probe_solo;
DROP TABLE mt6_probe_t1only;
\echo ''
\echo 'MT6-PG 完成：探针表已清理。'
