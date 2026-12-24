# b676 · 活库方言 smoke 在真实 MySQL 8.0 的收口（索引 IF NOT EXISTS + 软删回填 CAST/collation）

> 轮次：b676（2026-12-25）｜范围：`stepby-axum/migration`（索引 DDL 执行器 + 软删时刻回填迁移）、`stepby-axum/src/initialize/schema.rs`（启动兜底接线）；`stepby-vue` 零改动。
> 约束：不新增表/迁移/路由/权限/依赖/前端改动；不 mock、不写占位；两处 SQL 方言缺陷均以真实 MySQL 8.0 容器实测证据修复，并在 PostgreSQL 17 与 SQLite 文件库上回归确认无退化。

## 1. 核查、方案比较与落地

### 1.1 缺口与方案选型

| 候选 / 缺口 | 核查结论 |
| --- | --- |
| P1 运行态/UNRUN 项（本轮核查后不选） | 真实外部账号、真实平台凭据、试点用户验收与 GitHub hosted runner 仍阻塞，无法在离线环境真实闭环；不选 |
| P2 存量质量债（WebHook/消息渠道清理等） | b666 已完成评估并落地，无新增待办；不选 |
| P3 其余能力型增强 | b671–b675 已连续完成 WebAuthn 多入口、SIEM 导出、登录风险、OTLP/gRPC、OpenAPI 二期；无更优新候选；不选 |
| 活库方言 smoke 本地真跑（本轮采用） | 全量 libtest 唯一 `#[ignore]` 用例为 `integration_tests::live_db_smoke::live_dialect_migration_and_fallback_lifecycle`（需真实 MySQL/PostgreSQL）；b669 只在 SQLite 文件库跑通，b669/b670 报告仍记录「真实 PostgreSQL 17 与 MySQL 8.0 未在本机重跑」。本轮用本机 Docker 拉起的真实 MySQL 8.0 与 PostgreSQL 17 执行后，MySQL 8.0 当场暴露 3 处真实缺陷（`IF NOT EXISTS` 1064、`CAST AS VARCHAR` 1064、utf8mb4 库级/连接级 collation 1267）；采用真实容器验证并修复，不改变业务表/接口/权限 |
| 方案 A：继续把 MySQL 标为 UNRUN | 会让 CI migration-matrix 在下次推送时才首次暴露缺陷，且本机已有镜像与真实容器条件，弃 |
| 方案 B：只修两个迁移文件、改回原始 SQL | 未来新增迁移仍把 `IF NOT EXISTS` 交给执行器后再次撞 1064，且 MySQL collation 依赖库默认排序规则，弃 |
| 方案 C：执行器统一剥除 MySQL 不支持从句 + 软删回填按方言生成 CAST/比较并双接线迁移与启动兜底 + 三方言实跑回归；采用 | 结构上消除同类回潮：存在性探测继续由 `ensure_index_ddl` 单一实现接管，MySQL 真正发 DDL 前只剥 `IF NOT EXISTS`；软删回填 SQL 的唯一生成器按 backend 输出 MySQL `BINARY ... CAST(... AS CHAR)` 与 PG/SQLite 原 `CAST(... AS VARCHAR(64))`，迁移 `up()` 与启动兜底共用同一份 |

**采用方案（活库方言 smoke 收口）**：
- `migration::index_ddl_for_backend`：在 `ensure_index_ddl_impl` 的存在性探测之后、真正执行 DDL 之前，对 MySQL 剥除 `INDEX IF NOT EXISTS` 三个 token（大小写/换行不敏感，按完整 token 匹配，不误伤列名/索引名）；SQLite/PostgreSQL 原样保留。
- `backfill_sql_for_backend` / `backfill_statements_for_backend`：软删时刻回填按 backend 生成；MySQL 用 `BINARY a.row_pk = BINARY CAST({table}.{pk} AS CHAR)`（两侧二进制比较，不挑库级 collation），PG/SQLite 保持 `a.row_pk = CAST({table}.{pk} AS VARCHAR(64))`。
- 迁移 `up()` 与 `initialize::schema::ensure_soft_delete_time_backfilled()` 均改为传入 `conn.get_database_backend()` 生成语句，确保新库迁移与存量库启动兜底使用同一份方言正确 SQL。

### 1.2 缺陷、根因与落地位置

| 面 | 根因与实测证据 | 落地实现 |
| --- | --- | --- |
| MySQL 8.0 `CREATE INDEX IF NOT EXISTS` 1064 | `ensure_index_ddl_impl` 对不存在的索引直接 `execute_unprepared(sql)`；`m20261125_000002` 与 `m20261126_000001` 把带 `IF NOT EXISTS` 的原始 SQL 传给 `execute_index_ddl_ic`，MySQL 8.0 不支持该从句（MariaDB 扩展）。真实 MySQL 8.0 前滚到 `m20261125_000002` 报 1064 `near 'IF NOT EXISTS idx_msg_send_log_send_time ...'`（`_logs/b676_smoke_mysql.log`） | `migration/src/lib.rs` 新增 `index_ddl_for_backend(backend, sql)`，在共享执行器 `ensure_index_ddl_impl` 的 MySQL 分支执行前剥除三个 token；迁移侧 `ensure_index_ddl_in_tx` 与兜底侧 `ensure_index_ddl` 自动共用；新增单测 `index_ddl_for_backend_剥掉_mysql_不认的_if_not_exists_从句`（含大小写/换行/UNIQUE、列清单同名单词不误删、SQLite/PG 原样返回） |
| MySQL 8.0 `CAST(... AS VARCHAR(64))` 1064 | `m20261203_000002_soft_delete_time_backfill::backfill_sql` 写死 `CAST({pk} AS VARCHAR(64))`，MySQL 的 CAST 目标类型只支持 `CHAR`/`SIGNED`/`DECIMAL` 等，不支持 `VARCHAR(n)`；真实 MySQL 8.0 前滚 140 条后卡在 `m20261203_000002_soft_delete_time_backfill` 报 1064 `near 'VARCHAR(64)) ) WHERE sys_user.update_time IS NULL ...'`（`_logs/b676_smoke_mysql2.log`） | 同文件新增 `backfill_sql_for_backend(backend, table, pk)` 与 `backfill_statements_for_backend(backend)`：MySQL 用 `CAST(... AS CHAR)`，PG/SQLite 保留 `CAST(... AS VARCHAR(64))`；迁移 `up()` 与 `initialize/schema.rs::ensure_soft_delete_time_backfilled()` 都改传 backend；保留 `backfill_sql/backfill_statements` 默认入口兼容既有单测文本；新增单测 `mysql_uses_char_cast_and_others_keep_varchar` |
| MySQL 1267 Illegal mix of collations | 测试库显式采用常见生产配置 `utf8mb4_unicode_ci`，MySQL 8.0 连接默认 collation 为 `utf8mb4_0900_ai_ci`；`CAST(... AS CHAR)` 与 `sys_audit_change.row_pk` 两侧都是隐式 collation 且不同，真实 MySQL 8.0 报 1267（`_logs/b676_migration_cli_mysql_up.log`） | MySQL 分支改为两侧 `BINARY` 比较（`BINARY a.row_pk = BINARY CAST(... AS CHAR)`），审计主键是整数字符串，按字节比较等值且不挑库/连接排序规则；PG/SQLite 分支不含 `BINARY`（首版把 `BINARY` 写在公共 format 模板里导致 PG smoke 报 `syntax error at or near "a"`，`_logs/b676_smoke_pg2.log`，已按 backend 分支修正并加测试断言） |
| 迁移与启动兜底双入口一致性 | 存量库按架构约定不跑 `Migrator::up`；若只修迁移文件，启动兜底仍会执行旧 SQL（MySQL 1064/1267、或 PG/SQLite 文本漂移） | `initialize/schema.rs` 的 `ensure_soft_delete_time_backfilled` 改为调用 `backfill_statements_for_backend(backend)`；单测同时断言 MySQL 含 `BINARY ... AS CHAR`、PG/SQLite 含 `AND a.row_pk = CAST(` 且不含 `BINARY` |
| 同类索引写法现状复核 | 全仓 `migration/src` 搜索 `INDEX IF NOT EXISTS`：仅 `m20261125_000002`、`m20261126_000001`（共 3 条 `execute_index_ddl_ic` 调用）与 `m20261003_000003` 的非 MySQL 条件分支；`src/initialize` 已无裸 `CREATE INDEX IF NOT EXISTS`；`CAST(` 全仓仅软删回填一处非注释代码 | 统一执行器剥除后，3 条 `execute_index_ddl_ic` 调用都受益；`m20261003_000003` 已有 `is_postgres` 或 `is_sqlite` 条件分支仅在非 MySQL 用该从句，MySQL 走 plain `CREATE INDEX`，无需改动；`m20261002_000001` 等历史方言分支保持原样并由三方言 smoke 实跑覆盖 |

### 1.3 同类横向检索（四维）

- **同判据**：索引 DDL 方言判据收敛在唯一函数 `migration::index_ddl_for_backend`（`ensure_index_ddl_impl` 唯一调用），不再在每个迁移里写 `match backend`；软删回填 CAST/collation 判据收敛在 `backfill_sql_for_backend` 唯一生成器。全仓 `grep "CAST("` 于 `src` 零命中、于 `migration/src` 仅本文件非注释代码；全仓 `grep "INDEX IF NOT EXISTS"` 命中的两处迁移都经 `execute_index_ddl_ic` 收口，`m20261003_000003` 已带方言分支排除 MySQL。
- **同入口**：迁移侧 `SchemaManagerConnection::execute_index_ddl_ic` → `ensure_index_ddl_in_tx` → `ensure_index_ddl_impl`；启动兜底侧 `ensure_index_ddl` → 同一个 `ensure_index_ddl_impl`，两个入口在 MySQL 分支都经 `index_ddl_for_backend` 剥除。软删回填在 `Migration::up()` 与 `initialize::schema::ensure_soft_delete_time_backfilled()` 两个调用点都改为 `backfill_statements_for_backend(conn.get_database_backend())`，无第二份 SQL 文本。
- **同配置**：无新增配置项、环境变量、表结构、迁移、路由、权限键、Redis 键、依赖或前端改动；`stepby-vue` 零改动（沿用 b670 基线 470 files / 4242 tests）；`config_parity_scan.py --gate` 维持 226 路径 / 模板键 198 / 开放前缀 1。
- **同基础设施**：索引存在性探测三方言（SQLite `sqlite_master` / PG `pg_indexes` / MySQL `information_schema.statistics`）沿用既有 `index_exists` 唯一实现；软删回填的三方言共同写法（相关子查询 + `MAX(operated_at)`）不变；CPU/容器侧只在本地临时容器 `stepby-smoke-mysql-b676`（127.0.0.1:53306）与 `stepby-smoke-pg-b676`（127.0.0.1:55432）执行，不触碰主库、8080 与生产容器；本地测试库显式 `utf8mb4_unicode_ci` 验证了非默认 collation 场景。

### 1.4 实测问题与处置

- **MySQL 1064（`IF NOT EXISTS`，`_logs/b676_smoke_mysql.log`）**：初版 smoke 在 `Migrator::up` 第 125 条左右 `m20261125_000002` 失败；执行器加 MySQL 剥除后，migration CLI 可前滚到 140 条。
- **MySQL 1064（`CAST AS VARCHAR`，`_logs/b676_smoke_mysql2.log`）**：前滚 140 条后卡在 `m20261203_000002_soft_delete_time_backfill`；按 backend 分支为 MySQL `CHAR` 后，migration CLI 全量前滚 144 条成功。
- **MySQL 1267（collation，`_logs/b676_migration_cli_mysql_up.log`）**：库级 `utf8mb4_unicode_ci` 与连接 `utf8mb4_0900_ai_ci` 冲突；MySQL 分支两侧加 `BINARY` 后，`cargo run -p migration` 与 `--down`、重放全链 144 条成功（`_logs/b676_migration_cli_mysql_up2.log` / `b676_migration_cli_mysql_down.log` / `b676_migration_cli_mysql_replay.log`）。
- **PG 回归（`_logs/b676_smoke_pg2.log`）**：首版把 `BINARY` 写在所有方言共用的 format 模板里，PostgreSQL 17 smoke 重放段报 `syntax error at or near "a"`；改为仅 MySQL 分支带 `BINARY` 后复跑通过（`_logs/b676_smoke_pg3.log`），证明方言差异必须由 backend 分支而不是「MySQL 可执行就好」。
- **三方言最终实跑**：MySQL 8.0 `live_db_smoke` **1 passed / 0 failed / 0 ignored（179.14s，`_logs/b676_smoke_mysql4.log`）**；PostgreSQL 17 **1 passed（10.18s，`_logs/b676_smoke_pg3.log`）**；SQLite 文件库 **1 passed（35.27s，`_logs/b676_smoke_sqlite.log`）**。三者均验证 144 条迁移 `up→down→up`、11 个兜底函数 4 轮全 Ok、18 个期望索引齐全、`demo_v2` 种子恰好 1 行。

## 2. 测试、门禁与验证

- migration crate 单测：`cargo test --offline -p migration --lib` **32 passed / 0 failed / 0 ignored（`_logs/b676_migration_lib_tests_final.log`）**，新增 2 条（`index_ddl_for_backend` MySQL 剥除 + `mysql_uses_char_cast_and_others_keep_varchar` 方言生成与 PG/SQLite 负向断言）。
- 活库方言 smoke：MySQL 8.0 / PostgreSQL 17 / SQLite 三方言均通过（日志见 §1.4）；MySQL 以 `utf8mb4_unicode_ci` 库级排序规则运行，覆盖非默认 collation 场景。
- 迁移 CLI：PostgreSQL 17 与 MySQL 8.0 各自 `up 144 → down 144 → up 144` 全链成功（`_logs/b676_migration_cli_{pg,mysql}_{up,down,replay,up2}.log`）。
- 全量后端回归：临时密码 Redis 容器 `stepby-test-redis-b676`（`127.0.0.1:6379`，密码同 `stepby-axum/.env` 的 `REDIS_PASSWORD`，不触碰生产容器）下 `cargo test --lib --offline` **3728 passed / 0 failed / 1 ignored（488.45s，TEST_EXIT=0，`_logs/b676_full_backend.log/.exit`）**；本次无新增应用层单测（新增测试位于 migration crate），既有 3728 条（含 PG/SQLite/MySQL 共用 SQLite 测试环与唯一 ignored live smoke）全部保持通过。
- 格式：`cargo fmt --all -- --check` EXIT=0（`_logs/b676_fmt.log/.exit`）。
- Clippy：`cargo clippy --offline --lib --tests --bins -- -D warnings` EXIT=0（1m03s，`_logs/b676_clippy.log/.exit`）。
- 静态矩阵：`_logs/b676_run_static.ps1` 全部 39 节 EXIT=0（`_logs/b676_static_audits.log`，`STATIC_SCRIPT_EXIT=0`）；`config_parity_scan.py --gate` 结构体 44 / 代码侧键 226 / 模板键 198 / 模板段 41 / 不可判定 95，已知路径 226 / 开放前缀 1；`openapi_route_audit.py` 文档出口 488 / 声明 488 / 响应契约 488 / 运行面 path 412，基线内无文档端点 0。
- 手工守卫：`_logs/b676_run_guards.ps1` 11/11 EXIT=0（`_logs/b676_manual_guards.log`，含 `doc_delta_guard` 在提交前核验未提交文档差异）。
- 文档门禁：`python scripts/run-gates.py --only doc --log _logs\b676_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0（177s，`DOC_GATE_EXIT=0`）**，7 项（docgate / dupdoc / docdeltasynth / docdelta / metricsdoc / docnumsynth / docnum）全绿。
- Graphify：`C:\Users\Jeff\.local\bin\graphify.exe update .` EXIT=0（52061 nodes / 109380 edges / 1840 communities，`_logs/b676_graphify.log`）。
- 提交前悬挂审计：`_logs/b676_dangling_pre.log` EXIT=0，合计 20 枚既有基线无新增（root 14 / stepby-axum 6 / stepby-vue 0），archived 433 枚逐枚核对。
- 提交后悬挂审计：`_logs/b676_dangling_post.log` EXIT=0，合计 20 枚既有基线无新增（archived 433 枚逐枚核对）；临时容器清理 `_logs/b676_container_cleanup.log`（三个 b676 临时容器已移除，`LEFTOVER` 为空）。

## 3. 影响面、文档与未验证边界

- 文档同步：新建本报告；主台账 `docs/optimization/admin-console-audit-2026-12-18.md` 新增 §85；`CHANGELOG.md` 顶部新增 b676 条目；`stepby-axum/docs/testing-guide.md` 追加 b676 附录。
- 代码影响面：`stepby-axum` 3 个文件（`migration/src/lib.rs`、`migration/src/migrations/m20261203_000002_soft_delete_time_backfill.rs`、`src/initialize/schema.rs`）；无新表、无新迁移、无路由/权限/依赖/前端改动。
- 兼容性：SQLite/PostgreSQL 的索引 DDL 文本与软删回填 SQL 文本均保持修改前原样（测试断言 PG/SQLite 仍含 `a.row_pk = CAST(` 与 `AS VARCHAR(64))` 且不含 `BINARY`）；MySQL 侧行为由原先必然失败（1064/1267）变为按探测结果创建索引并完成回填；所有既有 JSON/HTTP 契约与权限语义不变。
- 未验证边界：GitHub 远端 CI（根仓无远端）未触发；MySQL 8.0 使用 `utf8mb4_unicode_ci`（比 CI 默认库 collation 更严格）；未连接真实外部账号/平台凭据/试点用户（P1 仍阻塞）；生产库、8080 与生产容器零触碰。

## 4. 三仓提交与收尾

- `stepby-axum`：`f7db6f20ea001762756e5f5a933865bdd1414887`（commit `f7db6f2`，4 files / +176 / -7：`migration/src/lib.rs`、`m20261203_000002_soft_delete_time_backfill.rs`、`src/initialize/schema.rs`、`docs/testing-guide.md`）。
- `stepby-vue`：无变更，保持 `1f27969d54f6fbbec408e2ef606006fe21c3a29b`（commit `1f27969d`）。
- `root` 主提交：`5d61d6cb242ef574e3fc89f2462975359a25b0a4`（commit `5d61d6c`，4 files / +116 / -1：`CHANGELOG.md`、主台账 §85、本报告、`stepby-axum` gitlink 更新为 `f7db6f2`）。
- 收尾核验 `_logs/b676_git_verify.log`：root/axum/vue 三仓工作区均 clean、stash 0、root gitlink 与 `stepby-axum` HEAD 一致；提交后悬挂审计 20 枚既有基线无新增（`_logs/b676_dangling_post.log`）；收尾哈希记录提交见根仓 `docs(root,b676)` 提交。