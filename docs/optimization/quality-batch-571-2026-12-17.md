# 质量批次 b571 — 参数配置管理写并发、唯一冲突文案与缓存失效一致性

- 日期：2026-12-17
- 起点：根 `26bbdd1e5e635f5caa58af50ef069ce78bc5f98a` / 后端 `5597cfb136a1e4b573729832ddb57ff0969b4c08` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b570 终态）
- 性质：P1 参数配置并发覆盖/审计一致性 + P1 物理删除重复审计 + P2 唯一冲突文案与内部写通道缓存失效一致性

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_config_service.rs::add_config` | `(tenant_id, config_key)` 复合唯一域的 `find_by_tenant_key` 预检与事务内 `insert_conn` 之间无互斥；并发同租户同键新增均可通过预检，后者撞唯一索引后经旧 `?` 映射成通用重复错误，不是 `error.config.key_exists`。租户新增分支的可写性读取 `ensure_tenant_can_write` 也在另一窗口读取平台治理行，与平台改治理列/删平台行可交错。 | 确认真实缺陷（P2 并发错误语义 + P1 治理判断窗口） |
| `sys_config_service.rs::edit_config` | 事务外 `get_config_by_id` 读旧行、改名唯一性预检和租户可写性读取均在事务外，随后把 `existing.into()` 成 `SysConfigActiveModel`，事务内 `update_conn` 仅按主键无条件覆盖。并发删除后仍可改写已删行并写 UPDATE 审计；并发两编辑静默覆盖先写者、审计 before 与真实落库版本漂移；改名撞唯一索引退化为通用重复错误。 | 确认真实缺陷（P1 参数/治理配置并发覆盖与审计失真） |
| `sys_config_service.rs::delete_configs` | 虽然读与删已收进同一事务，但 `delete_by_ids_conn` 的影响行数被忽略：并发双删/写闸失效/外部写入导致行缺失时，仍可对 0 行命中提交并逐行写 DELETE 审计。 | 确认真实缺陷（P1 物理删除重复审计） |
| `sys_config_service.rs::delete_configs` 缓存失效 | 删除提交后直接 `self.store.del(&keys)` 一次，未走 `del_cache_key` 的延迟二次删除；cache-aside「miss 读旧值 → 删除提交 + DEL → 旧值回填」窗口会把已物理删除的参数继续服务到 300s TTL。同文件 add/edit 都已有延迟二次删除，唯删除批量路径漏了。 | 确认真实缺陷（P1 删后旧值脏读） |
| `sys_config_service.rs::set_platform_values`（AI 六键 / 上传八键 / 存储档位内部写通道） | 与管理面 add/edit/delete 写同一张 `sys_config` 表，但事务无共享互斥：内部 upsert 可与管理面读旧行/CAS/删行交错，使管理面按旧快照覆盖平台键或审计失真；提交后不自行失效对应默认层缓存，完全依赖调用方事后 `refresh_cache_best_effort` 全量扫描，扫描失败时新值要等 TTL 才生效。 | 确认真实缺陷（P1 配置并发窗口 + 缓存热生效不一致） |
| 写闸基线 | `write_guard.rs` 已有告警规则、限流、报表配置/数据集、消息渠道、OAuth 提供商、RBAC 关联等写闸；参数配置所有写入口尚无对应闸。`sys_config` 仅 5 处生产写入口（`set_platform_values` 内部 upsert、`add_config`、`edit_config`、`delete_configs` 以及平台键单键封装 `set_platform_value` 委托 `set_platform_values`），全仓无第二套写路径。 | 需新增参数配置全局写闸并覆盖内部写通道 |
| 同族横向面 | `sys_notice_service`、`sys_dict_service` 等仍有「读旧行 + 无条件 update_conn」形态；与本批参数配置治理面不耦合，按既有节奏留待后续批次按同尺单独收口，本批不扩大改表改动。前端 `views/system/config/index.vue` 已使用 `useRowActionGuard` 且展示后端 `message`，响应字段不变。 | 已核查，本批聚焦参数配置 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅给 `add_config` / `edit_config` 加事务内预检，不加跨请求互斥 | 把读取搬进事务 | 不采用：数据库默认隔离级别下预检与写仍可并发，SQLite 单写序列化不代表 PG/MySQL 一致；治理判断与内部 upsert 交错仍存在 |
| B. 仅依赖唯一索引与行级校验 | 冲突映射文案 + 删除校验行数 | 不采用（保留为兜底）：无法覆盖改治理列/删除与租户写交错、内部 upsert 与管理面编辑互相覆盖，以及并发编辑「都成功但后写覆盖」的语义 |
| C. 按 `(tenant_id, key)` 分片锁 | 细粒度互斥 | 不采用：管理面可改 key、平台键 upsert 可批量写多键；按 key 分片需排序多锁且无法覆盖「租户发现平台无此 key → 平台同时创建同名行」的跨键判定 |
| D. 参数配置全局写闸 + `edit_config` 的 `update_time` 快照 CAS/影响行数 + 删除影响行数校验 + 唯一冲突具体文案 + 全部路径统一延迟二次缓存失效 + 平台键批量写纳入同一写闸并精确失效默认层（采用） | 采用方案 | **采用**：与 b570 同范式，临界区为一次唯一性预检/治理读 + 单事务 + 缓存失效，管理面低频写可接受；不改表结构与成功响应字段，CAS/唯一索引/行数继续兜底租约失效或外部写入 |

## 3. 落地（`stepby-axum` 5 文件）

### F1 新增参数配置全局写闸（`src/common/write_guard.rs`）

- 新增 `config_write_key()` → `lock:config:write`、`CONFIG_WRITE_TTL_SECS = 60`、`acquire_config_write(store)`，委托唯一 `acquire_named_lock` 三档语义（占用 3×200ms 退避后 429 + Retry-After；存储不可用 503 fail-closed；`HeldLock` fencing token CAS 释放）。
- 纳入 `lock_acquire_semantics_have_a_single_implementation` 单实现判据；新增键隔离测试 `config_write_key_is_distinct_and_readable`，校验统一前缀、可读性且不与告警/限流/报表/消息/OAuth/RBAC 闸键冲突。

### F2 管理面写并发、CAS/行数与唯一冲突（`sys_config_service.rs`、`repository/sys_config.rs`）

- `add_config`：基础校验后抢 `acquire_config_write`，随后才执行 `find_by_tenant_key` 唯一性预检与 `ensure_tenant_can_write` 治理读取；事务闭包改为 `ServiceError` 分层，`insert_conn` 识别唯一索引冲突映射 400 `error.config.key_exists`，审计改用 `audit_insert` 同事务提交；事务连接错误映射 `error.common.tx_failed`。
- `edit_config`：校验后抢配置写闸再读 `existing`/做改名预检；不再把 `existing` 整体 `.into()` 成 ActiveModel，改为显式构造仅含可更新列的 `SysConfigActiveModel`（`tenant_id`/`config_id`/`create_by`/`create_time` 不写，租户行归属与固定治理列不会被改写），保留部分更新语义（未提交的 name/value/type/remark 保留现值、治理列按平台/租户分别推导）。
- `edit_config` 主体更新改为事务内 `SysConfig::update_many().set(am)` + `ConfigColumn::ConfigId.eq(id)` + `UpdateTime` 快照条件（`Some(eq)` / 存量 `None(is_null)`）；唯一索引冲突映射 400 `error.config.key_exists`；`rows_affected != 1` 回读存活区分 400 `error.config.conflict` / 404 `error.config.not_found` 并回滚整事务；成功后事务内回读 `saved` 写 UPDATE 审计。
- `delete_configs`：空列表 early return 后抢配置写闸；事务内读取/治理校验/删除/审计整窗互斥；先 `delete_by_ids_conn` 并校验 `deleted.rows_affected == expected`，不足即 404 `error.config.not_found` 整批回滚，命中后才逐行 `audit_delete`。
- `SysConfigRepository` 新增 `find_by_id_conn(conn, config_id)` 供事务内 CAS 落空存活判定与成功回读。

### F3 内部平台键写通道与缓存失效一致性（`sys_config_service.rs`）

- `set_platform_values`：纯值域校验后抢同一配置写闸，持有到事务提交之后，与全部管理面写入口互斥；提交成功后对本次写入的平台键计算 `config:def:{key}` 并调用统一 `del_cache_keys` 精确失效（不再只依赖调用方全量刷新）。
- 抽取 `del_cache_keys(&[String])`：一次批量 `store.del` + 一个 `spawn_tracked` 1s 延迟二次删除任务（保留 `LIGHT_DB_BUDGET` 守卫与既有日志口径），`del_cache_key` 委托之；`delete_configs` 改为走 `del_cache_keys`，补上物理删除路径缺失的回填窗口兜底。

### F4 文案与测试

- `locales/zh-CN.yml` / `locales/en-US.yml` 新增 `error.config.conflict`（中英文齐备）：参数配置已被其他操作修改或删除，请刷新后重试 / The configuration was modified or deleted by another operation; please refresh and retry.
- 形状锁 `config_writes_share_guard_cas_and_cache_invalidation_contract`：断言 `add_config` 抢闸早于唯一性预检并映射唯一冲突；`edit_config` 抢闸早于读库，含 `snapshot_update_time`、`SysConfig::update_many()`、`UpdateTime` 快照 eq/is_null、`rows_affected != 1`、冲突文案与唯一冲突兜底且无 `update_conn(txn` 回退；`delete_configs` 抢闸早于读库、校验删除行数、改走 `del_cache_keys` 且不再直接 `self.store.del(&keys)`；`set_platform_values` 抢闸早于事务并精确失效；写闸键与中英文案存在。
- 真迁移库回归 `config_admin_cas_unique_delete_and_cache_invalidation_work_on_migrated_db`：新增清默认层缓存、重复键 400 具体文案；改名撞码 400 且原行键名/`update_time` 不变；拨旧 `update_time` 并预置新旧缓存后编辑成功推进快照、保留未提交的 `config_name`/`remark` 与治理列、旧新缓存都清空；租户自建参数固定 `tenant_private` 且编辑后归属租户与治理列不被改写、租户层缓存清空；内部 `set_platform_value` 写入后默认层缓存失效且缓存读取拿到新值；删除清缓存、物理不存在、DELETE 审计仅 1 条，重复删除/删后编辑 404，租户行删除失效租户层缓存。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::sys_config_service::tests::` | 13 passed、0 failed（8.52s；原 11 + 新增 2） |
| 后端 `cargo test --lib common::write_guard::` | 16 passed、0 failed（7.48s；原 15 + 新增 1） |
| 后端 `cargo test --lib service::upload_config_service::tests::` | 8 passed、0 failed（1.72s；调用 `set_platform_values` 影响面） |
| 后端 `cargo test --lib ai::config_service::tests::` | 2 passed、0 failed（0.00s；调用 `set_platform_values` 影响面） |
| 后端 `cargo test --lib handler::identity_trim_guard::` | 8 passed、0 failed（1.57s；`add_config`/`edit_config` 标识归一化形状守卫） |
| 后端 `cargo test --lib handler::sys_config_handler::b442_config_governance_columns::` | 3 passed、0 failed（0.01s） |
| 后端 `cargo test --lib handler::status_enum_guard::` | 5 passed、0 failed（1.26s） |
| 后端 `cargo test --lib common::i18n::` | 26 passed、0 failed（2.62s；新增中英文案键影响面） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，编译 4m04s，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用前几批边界 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 参数配置生产写入口 | `SysConfigActiveModel` / `SysConfig::update_many` / `SysConfig::delete` / `insert_conn` 全仓 | 生产写全部位于 `sys_config_service.rs`（`set_platform_values` + `upsert_platform_row`、`add_config`、`edit_config`、`delete_configs`）与 `repository/sys_config.rs`（`delete_by_ids_conn`）；全部写入口已持同一把 `config:write` 闸，管理写有 CAS/行数/唯一冲突兜底，内部写精确失效默认层缓存 |
| 缓存失效构造点 | `sys_config_service.rs` 中 `del_cache_key` / `del_cache_keys` / `store.del` | 配置写路径的缓存失效全部统一到 `del_cache_keys`（立即 DEL + 延迟二次 DEL）；`refresh_cache` 为显式全量/租户作用域刷新，按既有严格语义返回删键数，不在单键写路径复用 |
| 写闸键空间 | `write_guard.rs` 全部 `*_key` | 新键 `lock:config:write` 与告警、限流、报表配置/数据集、消息渠道、OAuth 提供商、RBAC、租户域名等既有闸键互不重叠；`acquire_config_write` 纳入单实现判据并委托 `acquire_named_lock` |
| 调用方影响面 | `set_platform_value` / `set_platform_values` 全仓 | 仅 `ai/config_service.rs` 六键保存、`upload_config_service.rs` 七键保存与存储档位持久化、`sys_config_service.rs` 单键封装与单测；这些调用方仍保留既有 `refresh_cache_best_effort`，在本批精确失效基础上多一层全量兜底，语义不变 |
| 处理器与前端 | `handler/sys_config_handler.rs`、`stepby-vue/src/views/system/config/index.vue`、`src/api/system/config.ts` | 处理器按既有 `ServiceError` 透传 400/404；前端参数页已使用 `useRowActionGuard` 且操作结果展示后端 `message`，新增 400 冲突/重复文案可直接显示；成功响应字段未变，无需前端改动 |
| 同族 service 写路径 | 全仓 `update_conn(` / `delete_by_ids_conn` 扫描 | `sys_notice_service.rs`、`sys_dict_service.rs` 等仍有无条件 `update_conn`/忽略删除行数形态；本轮不扩大改动面，留待后续批次按同尺单独收口 |

## 6. 已知边界

- 完整集成套件按每十轮全量约定及本机 Redis 未启动边界未跑；本批跑了参数配置、写闸、上传/AI 配置、处理器形状守卫、状态枚举守卫与国际化单测及全目标 clippy。
- 写闸为共享态租约锁，TTL 60s 仅兜持锁方崩溃止损；若持锁进程卡顿超 60s，后继者可进入，管理写仍由 `update_time` 快照 CAS、唯一索引与删除 `rows_affected` 兜底部分重复写；极端租约失效下的平台键 upsert/管理写交错成本与同范式批次一致。
- 写闸被占用时 `add_config`/`edit_config`/`delete_configs`/内部平台键保存返回 429 + `Retry-After`，沿用统一并发冲突语义；AI/上传配置保存页面已有统一错误展示，不改变成功响应。
- `set_platform_values` 现在提交后自行精确失效 `config:def:{key}`，调用方随后 `refresh_cache_best_effort` 仍保留为容错全量兜底；两者幂等，不新增失败路径。
- 历史已存在的 `sys_config` 重复键或悬空治理列不在本批自动清理；表结构未改，保持既有三方言迁移基线。
- 同族 `sys_notice_service`、`sys_dict_service` 的写并发/删除审计问题未纳入本批，后续批次单独按同尺收口。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `26bbdd1e5e635f5caa58af50ef069ce78bc5f98a`、后端 `5597cfb136a1e4b573729832ddb57ff0969b4c08`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `b616bbd03d445273bc9ed47ea66906543b1c8190` `fix(backend,b571): guard config admin writes with CAS, row counts and cache invalidation`（5 文件 +700/−104）。
- 前端无代码改动，未产生新的 lint-staged 备份；`dangling_audit.py` 初判 EXIT=0：不可达维持 43 枚，archived 维持 375 枚，无新增不可达提交。
- graphify 已执行 `graphify update . *> _b571_graphify.log`（EXIT=0）：增量重提取 18/2772 个扫描文件，重建 46210 nodes / 96154 edges / 1696 communities（b570 为 46162 / 96085 / 1731）；保留 388 saved labels、按 hub 重命名 249 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。

### 收尾记录

- 根仓首提交 `1616701a133407480881ba78691686639ae4f641` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b571_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 239.3s、`dupdoc` 1.1s、`docdeltasynth` 6.6s、`docdelta` 0.5s、`metricsdoc` 0.8s、`docnumsynth` 1.4s、`docnum` 0.2s，共 249.9s，7 项全 EXIT=0）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `b616bbd03d445273bc9ed47ea66906543b1c8190` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/src/common/write_guard.rs`
- 修改：`stepby-axum/src/repository/sys_config.rs`
- 修改：`stepby-axum/src/service/sys_config_service.rs`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 新增：`docs/optimization/quality-batch-571-2026-12-17.md`
- 修改：`CHANGELOG.md`