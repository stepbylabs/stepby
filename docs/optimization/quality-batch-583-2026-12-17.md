# 质量批次 b583 — 共享态 S1 吊销 max 原子写与密码版本并发递增治理

- 日期：2026-12-17
- 起点：根 `159231dc08a5b13e8494047657a754f91bd65560` / 后端 `7f455c0ca973c15a4ef47c44025fb8cadee1a54a` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b582 终态）
- 性质：P1 共享态 S1 安全权威层并发写覆盖/丢更新；P2 历史 NULL 密码版本在 Redis 档 DB 收敛失效

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `local_store.rs::revocation_add` | 先 `SELECT` 再构造整行 `RevActiveModel` 走 `update`，并发登记同一 token 不同过期时间时，后提交的小 `expire_at` 可覆盖先提交的大值，缩短已登出/踢线令牌的吊销窗口。 | 确认真实缺陷（P1 吊销提前失效） |
| `local_store.rs::revoke_session` | 事务内 `SELECT ... FOR UPDATE` 后无条件 `UPDATE sys_token_revocation SET expire_at = ?, source = ?`，并发强退/登出携带更短 `blacklist_ttl` 时会把既有更长吊销窗口改短。 | 确认真实缺陷（P1 吊销降级） |
| `redis_store.rs::upsert_revocation_db` | 先 `find_by_id` 再 `Some(m) if exp_at > m.expire_at` 更新、`None` 直接插入；两并发写都读到旧小值后，后写小值可覆盖大值；并发首插无唯一冲突回退，失败仅 WARN 会丢 DB 权威记录，Redis 重启回填后已吊销令牌复活。 | 确认真实缺陷（P1 权威层丢失/降级） |
| `local_store.rs::pwd_ver_incr` | 事务内 `SELECT password_version` → Rust 侧 `+ 1` → 无条件 `UPDATE`；并发改密双方都读到 `0` 都写 `1`，丢失递增，使与旧版本绑定的令牌不被吊销。 | 确认真实缺陷（P1 改密漏吊销） |
| `redis_store.rs::pwd_ver_incr` | DB 收敛 SQL `WHERE user_id = ? AND password_version < ?` 对 `password_version IS NULL` 恒为 UNKNOWN，历史 NULL 行 DB 列永不收敛到 Redis 新版本。 | 确认真实缺陷（P2 档位切换版本回退） |
| 同族清理/回填 | `shared_store/mod.rs::cleanup_expired_token_revocations` 仅按 `expire_at <= now` 删除；`redis_store.rs::bootstrap_from_db` 从 `sys_token_revocation` 回填 blacklist 键，依赖 DB 行保留较大 `expire_at`。 | 确认必须保证 DB 权威层 max 单调语义 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 沿用「SELECT 后按旧值判断再整行 update」 | 仅补事务锁或重试 | 不采用：Redis 档无事务锁，并发首插仍会撞 PK 丢记录；本地档跨连接读到旧快照问题仍在 |
| B. 为吊销表加版本列/引入悲观 `SELECT FOR UPDATE` | 迁移新列或依赖方言行锁 | 不采用：SQLite 不支持 `FOR UPDATE` 语义且需迁移；现有 `expire_at` 即单调判据，无需额外列 |
| C. 条件 UPDATE 原子 max upsert + 缺失 INSERT 冲突回退；密码版本数据库原子递增 + `COALESCE` 单调收敛（采用） | `upsert_revocation_max` 先 `UPDATE ... WHERE token_hash=? AND expire_at < ?`，0 行查缺失再 INSERT，唯一冲突重跑条件 UPDATE；本档改密 `UPDATE ... SET password_version = COALESCE(password_version,0)+1` 读回新值；Redis 档 DB 同步用 `COALESCE(password_version,0) < ?` | **采用**：零迁移、跨三方言可执行、只靠单条条件写与影响行数判定，原子性与单调性可回归、可锁 |

## 3. 落地（`stepby-axum` 3 文件 + 根仓台账/CHANGELOG）

### F1 吊销权威层原子 max upsert（`shared_store/mod.rs`、`local_store.rs`、`redis_store.rs`）

- `shared_store/mod.rs` 新增 `pub(crate) async fn upsert_revocation_max<C: ConnectionTrait>(conn, token_hash, exp_at, source)`：先用 `RevEntity::update_many()` 显式 Set `expire_at/source` 并过滤 `TokenHash.eq` 与 `ExpireAt.lt(exp_at)`；`rows_affected > 0` 即返回；0 行再 `find_by_id` 存在则幂等返回；缺失则构造 `RevActiveModel` INSERT；INSERT 撞唯一键冲突（`common::db_error::is_unique_violation`）时再跑一次条件 UPDATE，覆盖并发首插场景。
- `local_store.rs::revocation_add` 删除旧 SELECT 与整行 `RevActiveModel`，统一委托 `upsert_revocation_max(&self.db, ...)`；失败仍映射为 `StoreError::Backend`。
- `local_store.rs::revoke_session` 在保留原有 3 次重试事务内改为条件 `UPDATE sys_token_revocation SET expire_at = ?, source = ? WHERE token_hash = ? AND expire_at < ?`；0 行再查存在性，缺失则 INSERT，唯一冲突回滚重试；随后继续清理 online/sso_at 等会话键并提交，强退默认权限语义不变。
- `redis_store.rs::upsert_revocation_db` 删除旧 ORM 读后整行更新，改调 `upsert_revocation_max(&self.db, ...)`，失败仍仅 WARN 不影响 Redis 当期安全。

### F2 密码版本并发递增与 NULL 行收敛（`shared_store/mod.rs`、`local_store.rs`、`redis_store.rs`）

- `local_store.rs::pwd_ver_incr` 改为事务内数据库原子 `UPDATE sys_user SET password_version = COALESCE(password_version, 0) + 1 WHERE user_id = ?`；0 行（用户不存在）沿用按 1 返回并告警；命中后事务内读回权威 `password_version`（解码失败上抛 `StoreError::Backend`，不折默认值）再提交，返回值为数据库实际落库版本，并发递增不再丢更新。
- `shared_store/mod.rs` 新增常量 `PWD_VER_MONOTONIC_SQL = "UPDATE sys_user SET password_version = ? WHERE user_id = ? AND COALESCE(password_version, 0) < ?"`；`redis_store.rs::pwd_ver_incr` DB 同步改用该 SQL，历史 NULL 行按 0 参与比较并可被单调收敛，同时不回退 Redis 侧更大版本。
- 清理 `redis_store.rs` 不再使用的 `ActiveModelTrait`、`EntityTrait`、`Set` 与 `sys_token_revocation` 导入，并修正吊销落库文档注释为「仅 expire_at 严格更大时更新 source」。

### F3 测试（`shared_store/local_store.rs`、`shared_store/mod.rs`）

- 新增真文件 SQLite 回归 `b583_revocation_and_pwd_ver_concurrent_writes_are_monotonic`：验证 `upsert_revocation_max` 先小后大推进、大后小不降级、相等不覆盖 source；`revoke_session` 更短 TTL 不缩短既有吊销窗口；`PWD_VER_MONOTONIC_SQL` 对 `NULL` 行收敛、对旧版本 0 行；`tokio::join!` 并发调用两个 `LocalStore` 实例的 `pwd_ver_incr` 得到 `1/2` 且最终落库为 2。
- 新增形状锁 `b583_s1_revocation_and_pwd_ver_writes_are_atomic`：锁住共享 helper 的条件 max 更新与唯一冲突回退、本地 `revocation_add`/`redis upsert_revocation_db` 禁止整行 `am.update`、`revoke_session` 带 `expire_at <` 条件、本地改密数据库原子递增、Redis 档使用 `COALESCE` 单调收敛 SQL。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib shared_store::` | 47 passed、0 failed（含新增 1 条真文件库回归 + 1 条形状锁） |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed（覆盖裸 SQL 解码不折默认值等守卫） |
| 后端 `cargo test --lib 'handler::fail_closed_guard::'` | 11 passed、0 failed |
| 后端 `cargo test --lib 'common::i18n::'` | 26 passed、0 failed |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮仅测变化面/影响面；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真文件 SQLite 并发回归 + 纯形状锁覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 吊销表生产写面 | `sys_token_revocation` | 生产写入口仅为 `revocation_add`、`revoke_session`、`redis_store::upsert_revocation_db`，均已收口到条件 max 语义；`cleanup_expired_token_revocations` 仅删过期行不冲突；读取仅 `auth_gate_check`/回填/统计 |
| 密码版本写面 | `password_version` | 共享态写入仅 `local_store::pwd_ver_incr` 与 `redis_store::pwd_ver_incr` DB 收敛；前者数据库原子递增、后者 `COALESCE` 单调条件，全仓无其它 SELECT 后 +1 写面 |
| 吊销读取兜底 | `revocation_add` / `revoke_session` 调用方 | `sso_service` 登出拉黑与强退踢线均经 trait 方法，未改接口签名；Redis 档失败仅 WARN 语义保持；本地档 busy/唯一冲突重试语义保持 |
| 裸 SQL 解码守卫 | `try_get` / `.ok()` | `pwd_ver_incr` 新读回解码改为 `map_err` 上抛，未产生默认值折叠，`raw_sql_decoding_must_not_fold_errors` 24/24 全绿 |
| 同族遗留候选 | `update(am)` 整行回写 | 沿用 b582 扫描结论记录：`sys_msg_service` 终态回写在写闸 + `claim_retry` 闸内；`ip_location_service`/`sys_oauth_consent` 为配置/同意 upsert 候选，留待后续批次单独评估，未在本批扩大改动面 |

## 6. 已知边界

- 本机未安装/未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件沿用已知环境边界未执行；本批以真文件 SQLite 并发回归与纯形状锁覆盖同一写链路，未使用 mock 或占位实现。
- Redis 档 `upsert_revocation_db` 仍保持失败仅 WARN 不上抛：Redis SETEX 已提供当期阻断，DB 只承担重启/切换回填源；并发首插冲突回退由共享 helper 在 SQLite 真库回归覆盖，三方言 SQL 形状由编译类型检查与形状锁覆盖。
- 本地档并发改密依赖 `sys_user.password_version` 行级原子 SQL，SQLite 单写锁下 `tokio::join!` 实测得到连续两个版本号；MySQL/PostgreSQL 行锁下语句语义一致。
- 前端未改，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `159231dc08a5b13e8494047657a754f91bd65560`、后端 `7f455c0ca973c15a4ef47c44025fb8cadee1a54a`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `5eebfe5043362b61b77ab4238f63288bb0ab155c` `fix(backend,b583): make shared-store revocation and password-version writes monotonic`（3 文件 +288/−124）。
- 根仓首提交由本台账与 CHANGELOG 首次落库时生成；收尾记录补充提交哈希、门禁/守卫/graphify/悬挂实测结果。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `b31b93d749231e6df74108c112279817ab632cfa` `docs(quality,b583): record shared-store revocation and password-version governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 docdelta 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b583_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 234.2s、`dupdoc` 1.4s、`docdeltasynth` 7.9s、`docdelta` 0.6s、`metricsdoc` 0.7s、`docnumsynth` 1.9s、`docnum` 0.3s，共 247s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 2 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b583_graphify.log`（EXIT=0）：增量重提取 16/2784 个扫描文件，重建 46589 nodes / 96548 edges / 1783 communities（b582 为 46570 / 96551 / 1702）；保留 378 saved labels，社区集合变化后按 hub 重命名 273 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `5eebfe5043362b61b77ab4238f63288bb0ab155c` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/src/shared_store/mod.rs`
- 修改：`stepby-axum/src/shared_store/local_store.rs`
- 修改：`stepby-axum/src/shared_store/redis_store.rs`
- 新增：`docs/optimization/quality-batch-583-2026-12-17.md`
- 修改：`CHANGELOG.md`