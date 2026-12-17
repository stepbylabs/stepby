# 质量批次 b586 — 共享态本地档 KV 原子 upsert、集合索引 CAS 重试与 SSO 会话索引兜底治理

- 日期：2026-12-17
- 起点：根 `a21302098a36647281f76ec7f89dd7cc7af24867` / 后端 `c151519163d008ef56771d083d6ccca72935393e` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b585 终态）
- 性质：P1 并发/可靠性/安全治理（本地档 KV 先查后整行回写删行竞态、JSON 数组集合读改写丢成员、SSO 登录会话索引无扫描兜底）

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `shared_store/local_store.rs::upsert_kv` | 先 `KvEntity::find_by_id` 读行，命中则 `let mut am: KvActive = m.into()` 整行置 `Set` 后 `am.update(&self.db)`；未命中则 INSERT，撞唯一冲突再查再整行更新。存在三类问题：① 读到旧行后并发 `del`/过期清理/`consume` 把行删掉，UPDATE 0 行触发 SeaORM `RecordNotUpdated`，正常无条件覆盖（`set_ex`）被误报为 `StoreError::Backend`；② 唯一冲突回退路径若行再次消失直接报「插入竞态后消失」；③ 用整行旧快照回写而非仅覆盖 `kv_value`/`expire_at`。语义为 Redis SETEX 无条件覆盖，本应单语句原子 upsert。 | 确认真实缺陷（P1 并发/可靠性） |
| `shared_store/local_store.rs::set_add` | 实现为 `self.get(key)` 读 JSON 数组 → append → `serde_json::to_string` → `self.set_ex` 两段读改写，doc 自述「非原子」。同键并发 `set_add` 不同成员会互相覆盖丢成员。`sso:user_at`/`sso:user_rt` 有 b281 `binding_hashes_for_user` 扫描兜底，但 `sso:sess:{uid}`（浏览器 SSO 登录会话索引，`resolve_session` 登记）只认该集合，没有兜底；丢成员会使 `end_session` 的 `blacklist_user_sessions` 漏拉黑有效登录会话。 | 确认真实缺陷（P1 并发/安全） |
| `shared_store/local_store.rs::set_rem` | 先读整行快照 → 解析数组过滤 → 为空无条件 `self.del`，非空 `self.upsert_kv(key,&json,m.expire_at)`；与并发 `set_add` 交错时，旧快照回写覆盖新成员，或删空时把并发刚写入的新成员整键误删。语义要求不续期 TTL、空集合自动删键、缺失/已过期幂等。 | 确认真实缺陷（P1 并发） |
| `service/sso_service.rs::blacklist_user_sessions` | 只读 `store.set_members(&sess_key)` 后逐 hash `revocation_add`，索引为空直接 return；索引因历史并发写丢成员时没有恢复/兜底路径。`online:{token_hash}` 的 `OnlineSession` JSON 含 `user_id`，共享 `binding_hashes_for_user(store, "online:", uid)` 可扫描找回同用户在线会话。 | 确认真实缺口（P1 安全兜底） |
| 同族写面横向排查 | `local_store` 的 `consume`/`try_incr_once`/`decr`/`set_nx_ex`/`lock_acquire`/`revoke_session` 已为事务或旧值 CAS；`redis_store` 的 `set_add` 为 SADD+EXPIRE pipe（SADD 原子），`set_rem` 为 SREM；全仓 `sys_shared_kv` 写面仅 `local_store.rs`。`get/set_ex` 及其他键族无同型读改写。 | 同型缺陷命中本批三处写面；其余已安全 |
| 文档与形状锁 | `local_store.rs` 模块文档仍写「禁用 ON CONFLICT、UPSERT 一律先查后写」；`shared_store/mod.rs` trait 文档仍描述 `set_add` 非原子。既有 `try_incr_once_cas_shape` 全文件统计 `WHERE kv_key = ? AND kv_value = ?`，新增集合 CAS 辅助函数会令其误计。 | 需同步更新文档并把形状锁按函数体精确统计 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 保留先查后写，仅捕获 `RecordNotUpdated` 重试 | 失败重读再更新或忽略 0 行 | 不采用：不能消除先查后写的竞态窗口与整行旧快照回写；并发删行时多次重试仍可能失败，且无法阻止覆盖并发修改 |
| B. 三方言手写事务 + `SELECT FOR UPDATE` | 本地档通过事务与行锁串行化 | 不采用：SQLite 无 `FOR UPDATE`；跨三方言手写 UPSERT 语句不通用，事务读改写代码量更大且需处理 MySQL/PG 锁行为差异 |
| C. SeaORM 单语句 `OnConflict` upsert + 集合旧值 CAS 重试 + `online:` 扫描兜底（采用） | `upsert_kv` 用查询构造器生成三方言 `ON CONFLICT/ON DUPLICATE KEY` 原子覆盖两列；`set_add`/`set_rem` 以「读旧值+旧过期时间 → 条件 UPDATE/DELETE → 0 行重读重试」闭环；`blacklist_user_sessions` 合并 `online:*` 按 `user_id` 扫描结果 | **采用**：零迁移、三方言通用（由 SeaORM 适配）、CAS 条件同时比对值与 `expire_at`（含 `IS NULL` 分支）防 ABA/漏判；重试耗尽 fail-closed；既治并发丢成员，也为历史丢索引补安全兜底，真库并发回归可证伪 |

## 3. 落地（`stepby-axum` 3 文件 + 根仓台账/CHANGELOG）

### F1 `upsert_kv` 改为单语句原子 upsert

- `shared_store/local_store.rs::upsert_kv`：移除 `find_by_id` + `KvActive = m.into()` + `am.update(&self.db)` 的整行回写与唯一冲突回退分支，改为 `KvEntity::insert(KvActive{...}).on_conflict(OnConflict::columns([KvColumn::KvKey]).update_columns([KvColumn::KvValue, KvColumn::ExpireAt]).to_owned()).exec(&self.db)`；仅覆盖值与过期时间两列，无条件覆盖语义与 Redis SETEX 对齐，并发删行/清理不再产生 `RecordNotUpdated` 误报。移除不再使用的 `ActiveModelTrait` 导入。
- 模块文档同步：裸 SQL 禁用跨方言 UPSERT 子句，无条件 UPSERT 走 SeaORM 查询构造器由三方言适配；集合读改写已 CAS 化。

### F2 `set_add` / `set_rem` 改为旧值 CAS 重试闭环

- 新增私有 `cas_replace_kv`（条件 `UPDATE sys_shared_kv SET kv_value=?, expire_at=? WHERE kv_key=? AND kv_value=? AND expire_at=?`，旧过期时间为 `None` 时走 `expire_at IS NULL`，命中 `rows_affected == 1`）与 `cas_delete_kv`（同条件 `DELETE FROM sys_shared_kv`）。
- `set_add`：32 次 CAS 重试；SELECT 旧值/旧过期时间，不存在则 INSERT（唯一冲突即并发首插，`is_unique_conflict` 后继续重试）；已过期行按空数组重建并覆盖；未过期解析 JSON（损坏返回 `Corrupted` 原口径），去重追加后刷新 `expire_at = now + ttl`，调用 `cas_replace_kv` 未命中重读；耗尽 fail-closed 返回 `StoreError::Backend`，错误文案不携带键名/成员哈希。
- `set_rem`：同 32 次重试；键不存在或已过期幂等返回 Ok；未过期损坏仍返回 `Corrupted`；成员不在幂等返回 Ok；剩余为空走 `cas_delete_kv`（不误删并发 `set_add` 新写值），非空走 `cas_replace_kv` 且新 `expire_at` 沿用旧值（不续期 TTL）；耗尽 fail-closed 返回 `StoreError::Backend`。
- `shared_store/mod.rs` trait 文档同步 `set_add`/`set_rem` local 档为旧值 CAS 重试语义；`binding_hashes_for_user` 注释保持历史 b281 背景表述为「曾用」。

### F3 `blacklist_user_sessions` 增加 `online:` 扫描兜底

- `service/sso_service.rs` 新增 `ONLINE_KEY_PREFIX = "online:"`；`blacklist_user_sessions` 读取 `sso:sess:{uid}` 后调用 `crate::shared_store::binding_hashes_for_user(store.as_ref(), ONLINE_KEY_PREFIX, &uid_text)`，把同 `user_id` 的在线会话 hash 去重合并进待拉黑集合；扫描失败仅记录 error 日志并降级为只拉黑索引成员，不阻断已确认成员的吊销；合并后再判空早退；全部 `revocation_add` 成功后才清理索引键不变的语义保持。

### F4 测试

- `shared_store/local_store.rs`：新增形状锁 `b586_kv_upsert_and_set_writes_are_atomic_and_shape_locked`（upsert 必须 `OnConflict` 两列更新且禁先查后写/整行回写；`set_add` 禁 `get`/`set_ex`/`upsert_kv`/`del`；`set_rem` 禁无条件 `del`/`upsert_kv`/`find_by_id`；CAS 辅助必须含值+过期时间与 `IS NULL` 分支）；真库回归 `b586_upsert_kv_is_atomic_under_concurrent_set_and_delete`（覆盖写刷新 TTL、8 路并发 `set_ex` + 4 路并发 `del` 全部成功无删行竞态错误）；`b586_concurrent_set_add_and_set_rem_keep_all_members`（8 路并发 `set_add` 不丢成员且刷新 TTL、并发 add/rem 线性化且 `set_rem` 不续期、删空与新增并发不误删新成员、过期重建/损坏 `Corrupted`/空集删键边界）；更新 `try_incr_once_cas_shape` 为按函数体分别计数（`try_incr_once` 1 处 + `decr` 2 处），保持既有旧值 CAS 约束且不被同族集合辅助干扰。
- `service/sso_service.rs`：新增形状锁 `b586_blacklist_user_sessions_scans_online_fallback`（兜底扫描必须位于 `hashes.is_empty()` 早退之前）；真迁移 SQLite 回归 `b586_blacklist_user_sessions_covers_lost_index_members_via_online_scan`（索引丢成员 `lost` 与索引内 `idx-only` 均被拉黑、其他用户 `other` 不误伤、成功后清理索引；按生产同源补建 `sys_user.password_version` 列）。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib shared_store::` | 50 passed、0 failed（含新增 b586 local_store 3 条与既有 shared_store 形状锁/行为用例） |
| 后端 `cargo test --lib service::sso_service::tests::b586` | 2 passed、0 failed（新增形状锁 + 真迁移库回归） |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed |
| 后端 `cargo test --lib 'handler::fail_closed_guard::'` | 11 passed、0 failed |
| 后端 `cargo fmt -- --check` | FMTCHECK_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端 `cargo doc --no-deps` | DOC_EXIT=0，零 warning（私有方法文档链接已改为 code span） |
| 后端完整集成套件 | 按每十轮全量约定本轮只测变化面/影响面；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite 并发回归 + 形状锁 + 服务链路回归覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 本地 KV 写面 | `sys_shared_kv` / `kv_value` | 全仓写该表仅 `shared_store/local_store.rs`；`consume`/`try_incr_once`/`decr`/`set_nx_ex`/`lock_acquire`/`revoke_session` 均已为事务或旧值 CAS；`upsert_kv` 为本批唯一先查后整行写点，已原子化；`get`/`ttl` 惰性清理单通道形状锁保持通过 |
| 集合索引调用方 | `\.set_add\(` / `\.set_rem\(` | 生产调用点：`sso_service.rs` 签发 RT/AT（失败 fail-closed 返回 token_failed）、`resolve_session` 登记 `sso:sess`（失败留痕，新增 online 兜底可恢复丢索引）、`purge_token`/`revoke_user_client_tokens`/全量吊销清理悬空成员；并发丢成员路径已由 CAS 闭环消除，历史/异常丢索引由 `online:` 扫描兜底 |
| 取消索引丢成员兜底一致性 | `binding_hashes_for_user` | `sso:at:` / `sso:rt:` 已有 b281 扫描兜底；本批为 `sso:sess:` 补 `online:*` 扫描兜底并复用同一 helper（JSON `user_id` 三态口径一致），`shared_store/mod.rs` 既有「两档各 2 支」形状锁保持通过 |
| Redis 档同族语义 | `redis_store.rs` `set_add` / `set_rem` / `upsert_kv` | Redis 档 `set_add` 为 SADD+EXPIRE pipe（SADD 原子），`set_rem` 为 SREM；无需改动，trait 文档两档口径一致 |
| 整行旧快照回写 | `KvActive = m.into()` / `am.update` | `local_store.rs` 已无生产命中；形状锁禁止回流；其他模块先前批次已治理 |

## 6. 已知边界

- 本机未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件沿用已知环境边界未执行；本批以真文件/真迁移 SQLite 回归、并发回归与形状锁覆盖变更链路，未使用 mock 或占位实现。
- 集合 CAS 重试上限 32 次：极端热点下耗尽返回 `StoreError::Backend`（不静默丢成员、不泄露键名/哈希）；调用方按各链路既有错误策略处置（签发链路 fail-closed 返回错误，索引登记链路留痕并由 `online:` 兜底）。
- SQLite 在 sea-orm 2.0.4 下连接池受单连接约束，并发用例通过多任务交错驱动 CAS 重试路径；MySQL/PG 池化连接下的并发正确性由同一 SQL 条件写语义与形状锁保证。
- `online:*` 扫描包含同用户 `source=sso` 的在线 AT 会话，登出时一并拉黑其 hash 属于保守安全增量；扫描失败仅降级并记录错误，不阻断索引内成员拉黑。
- 前端未改，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `a21302098a36647281f76ec7f89dd7cc7af24867`、后端 `c151519163d008ef56771d083d6ccca72935393e`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `07b276324e7bcc051ea5ce796e976a1327781a42` `fix(backend,b586): make local store kv and set writes atomic`（3 文件 +631/−92）。
- 根仓首提交 `ca3101bb44e815fcb6f5ced1ecfd7f6999aa77bf` `docs(quality,b586): record shared store atomic write governance batch`（3 文件 +110/−1，含后端 gitlink 更新至 `07b276324e7bcc051ea5ce796e976a1327781a42`）。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 后端修复提交 `07b276324e7bcc051ea5ce796e976a1327781a42` 与根仓首提交 `ca3101bb44e815fcb6f5ced1ecfd7f6999aa77bf` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b586_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 235.4s、`dupdoc` 1.3s、`docdeltasynth` 7.2s、`docdelta` 0.5s、`metricsdoc` 0.9s、`docnumsynth` 1.5s、`docnum` 0.2s，共 247s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 5 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update .`（EXIT=0）：增量重提取 16/2787 个扫描文件（AST 缓存 0/49，49 个重提取），重建 46667 nodes / 96701 edges / 1723 communities；warning 为 55 个不支持扩展文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；社区标签集变化提示重命名 267 个社区（`graphify-out` 已被 ignore）。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `07b276324e7bcc051ea5ce796e976a1327781a42` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/src/shared_store/local_store.rs`
- 修改：`stepby-axum/src/shared_store/mod.rs`
- 修改：`stepby-axum/src/service/sso_service.rs`
- 新增：`docs/optimization/quality-batch-586-2026-12-17.md`
- 修改：`CHANGELOG.md`