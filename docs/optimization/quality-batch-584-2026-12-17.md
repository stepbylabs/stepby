# 质量批次 b584 — 平台配置与 OAuth 同意 upsert 原子化及配置写治理收口

- 日期：2026-12-17
- 起点：根 `c751c626e9f9761d0bb3604a3d9456b549b630f7` / 后端 `5eebfe5043362b61b77ab4238f63288bb0ab155c` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b583 终态）
- 性质：P1 并发写治理（IP 库配置旁路写绕过配置写闸/缓存失效/整行旧快照覆盖）；P2 授权同意首次并发 upsert 唯一冲突与整行回写

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `ip_location_service.rs::upsert_config_value_conn` | `find_platform_by_key_conn` 先查旧行，命中则 `model.into()` 后 `active.update(conn)` 整行回写，未命中则直接 `insert`。存在四类问题：① 并发首写同一键撞 `(tenant_id, config_key)` 唯一索引直接 500；② 旧 `ActiveModel` 携带全部旧列（`config_name/config_type/scope/tenant_editable/visible_to_tenant/remark/create_by/create_time` 等），会覆盖管理面并发编辑后的元数据与治理列；③ 保存绕过 `write_guard::acquire_config_write`，与参数配置管理面编辑/删除/平台批量写交错时会产生旧快照覆盖或改名/删除竞态；④ 提交后未失效 `config:def:{key}` 平台默认层缓存，旧值可继续服务到 300s TTL。 | 确认真实缺陷（P1 并发/配置治理） |
| `sys_config_service.rs::upsert_platform_row` | 已有原子 `OnConflict` upsert 与写闸 + 缓存失效实现，但私有在 Service 内；与 IP 库旁路写形成两套配置写路径。 | 收口为共享仓库实现，避免继续漂移 |
| `repository/sys_oauth_consent.rs::upsert` | 先 `find(...).one(db)`，存在则把整行转为 `ActiveModel` 后 `am.update(db)`（整行写回旧快照），不存在则 `am.insert(db)`。唯一索引 `uq_sso_consent_user_client(user_id, client_id)` 已由迁移 `m20260924_000002` 与启动兜底 `ensure_sso_consent_unique` 保证；同一用户并发授权同一客户端时两个首次写都走 insert，必有一方唯一冲突 500。 | 确认真实缺陷（P2 并发授权可靠性 + 显式列写治理） |
| `sso_service.rs::revoke_user_grant` 文档注释 | 注释称「软删同意记录」，但仓库 `revoke` 自 v5-E1 起为物理删除（组合唯一索引下软删会占位）。 | 文案与实现不一致，本批一并修正 |
| 同族 `upsert` 面 | `sys_user_pref::upsert` 已是方言原生 upsert；`sys_user_role::upsert_admin_grants_conn` / `sys_user_dept::upsert_admin_depts_conn` 为批量授权 upsert；`shared_store::upsert_revocation_max` 为 b583 条件 max upsert。 | 已安全或另行治理，本批未发现同型未收口路径 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 保留先查后写，仅捕获唯一冲突重试 | 首次并发冲突后重查再更新旧快照 | 不采用：非原子，旧快照覆盖元数据/治理列与缓存失效遗漏仍在，且多一次往返 |
| B. 给 `sys_config`/`sys_oauth_consent` 加应用层互斥锁 | 所有写入串行化 | 不采用：多实例不共享本地锁；全局共享写闸还要求 IP 库与 OAuth 全链路占同一把锁，成本大于收益 |
| C. 数据库原生 `ON CONFLICT` 原子 upsert + 显式列更新 + 复用配置写闸与精确缓存失效（采用） | `SysConfigRepository::upsert_platform_value_conn` 按 `(tenant_id, config_key)` 冲突只更新 `config_value/update_time/update_by`；`SysOauthConsentRepository::upsert` 按 `(user_id, client_id)` 冲突只更新同意相关五列；IP 库保存复用配置写闸并在提交后失效实际写入键缓存 | **采用**：三方言可编译执行、零迁移、原子性由唯一索引与单语句保证，真库回归可验证 |

## 3. 落地（`stepby-axum` 9 文件 + 根仓台账/CHANGELOG）

### F1 IP 库配置写入收口到共享原子平台 upsert、写闸与缓存失效

- `repository/sys_config.rs` 新增 `PlatformConfigWrite` 载荷与 `SysConfigRepository::upsert_platform_value_conn`：基于 `Entity::insert(am).on_conflict(OnConflict::columns([TenantId, ConfigKey]).update_columns([ConfigValue, UpdateTime, UpdateBy]))` 的单语句原子 upsert；新行写完整展示元数据与 fail-closed 治理列（`platform_only`、`tenant_editable=0`、`visible_to_tenant=0`），已有行只改值/时间/操作者，不碰元数据与治理列。
- `service/sys_config_service.rs::upsert_platform_row` 改为委托上述仓库方法（参数 `config_name=key`、`config_type=N`、`operator=system`），管理面平台批量写行为与测试保持不变；新增 `pub(crate) async fn invalidate_platform_cache_keys(&self, keys: &[&str])`，复用 `default_cache_key` + `del_cache_keys` 的立即删除 + 延迟二次删除语义。
- `service/ip_location_service.rs`：`IpLocationService` 新增 `store: Arc<dyn SharedStore>` 注入；4 处组装点同步接线（`initialize/mod.rs`、`integration_tests/mod.rs` 重排 store 先行、`scheduler/mod.rs` 测试、`service/sys_job_service.rs` 测试）。`save_config` 返回类型由 `anyhow::Result<()>` 改为 `Result<(), ServiceError>`，使配置写闸占用的 429 与存储不可用 503 原样透出而不是折成 500；在加密校验后、事务开始前调用 `write_guard::acquire_config_write(&self.store)`，事务内 4 个键全部通过新 `upsert_config_value_conn`（委托仓库原子 upsert，保留 `config_type=Y`、`operator=admin`、备注「IP 库管理配置」与 4 键同事务），提交后按实际写入键集合调用 `invalidate_platform_cache_keys`。
- 原有凭据加密、`None` 不动 / `Some("")` 清空 / 非空加密、`CONFIG_ENC_KEY` fail-closed 校验与信封长度判定全部保留；`upsert_config_value_conn` 不再有 `find_platform_by_key_conn`、`model.into()`、`active.update(conn)`。

### F2 OAuth 同意记录原子 upsert（显式列）

- `repository/sys_oauth_consent.rs::upsert` 重写为 `Entity::insert(am).on_conflict(OnConflict::columns([Column::UserId, Column::ClientId]).update_columns([Column::Scopes, Column::ClientNameSnapshot, Column::ConsentedAt, Column::DelFlag, Column::UpdateTime]))`：首次并发授权不再暴露唯一冲突 500；已有行只更新同意五列，不覆盖 `tenant_id/create_time/consent_id` 等无关列；`DelFlag='0'` 保证历史遗留软删行重新同意时复用原 `consent_id` 并复活。
- 修正 `service/sso_service.rs::revoke_user_grant` 注释为「物理删除同意记录」，与仓库实际 `revoke` 一致。

### F3 测试

- `service/ip_location_service.rs` 新增形状锁 `b584_ip_location_config_save_uses_shared_atomic_upsert_guard_and_cache_invalidation`（写闸早于事务、提交后缓存失效、禁止旧先查后写/整行回写、仓库 upsert 冲突目标与显式更新列）与真迁移 SQLite 回归 `b584_save_config_preserves_metadata_invalidates_cache_and_respects_write_guard`（写闸占用 429 且不写库不提前清缓存；释放后保存成功读取解密值；既有行自定义 name/type/remark/治理列保留且 update_time 推进；被删缺失键按完整元数据与 fail-closed 治理列补建；平台默认层缓存立即失效）。同步更新既有 b284 形状锁的事务锚点。
- `repository/sys_oauth_consent.rs` 新增形状锁 `b584_consent_upsert_uses_on_conflict_and_explicit_columns` 与真迁移 SQLite 回归 `b584_upsert_is_atomic_and_revives_legacy_soft_deleted_row`（首次插入全字段；历史 `del_flag=2` 行重新同意复用 `consent_id`、保留 `create_time`、更新同意五列并复活；`tokio::join!` 并发首写同一 `(user_id, client_id)` 两边均成功、仅一行、`client_name_snapshot` 与 `scopes` 成对来自同一写者）。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib 'service::ip_location_service::'` | 12 passed、0 failed（含新增 2 条） |
| 后端 `cargo test --lib 'repository::sys_oauth_consent::tests::'` | 2 passed、0 failed（含新增 2 条） |
| 后端 `cargo test --lib 'service::sys_config_service::'` | 13 passed、0 failed（平台批量写/CAS/缓存失效/治理列回归） |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed |
| 后端 `cargo test --lib 'handler::fail_closed_guard::'` | 11 passed、0 failed |
| 后端 `cargo test --lib 'repository::sys_config::'` | 0 passed、0 failed（该仓库模块无单测，编译通过） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮只测变化面/影响面；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite 回归 + 形状锁 + 既有 sys_config 管理面回归覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 全仓 upsert 写面 | `async fn upsert` | 生产命中：b583 `upsert_revocation_max`、`SysConfigService::upsert_platform_row`（已收口共享仓库）、`IpLocationService::upsert_config_value_conn`（本批收口）、`SysOauthConsentRepository::upsert`（本批收口）、`sys_user_pref::upsert`（方言原生 upsert）、`sys_user_role/sys_user_dept` 管理授权批量 upsert（b 系列既有批次已治理） |
| `sys_config` 平台写旁路 | `find_platform_by_key_conn` / `config_value = Set` | `find_platform_by_key_conn` 仅剩仓库定义与形状锁字符串；`config_value` 直接写面均汇入 `SysConfigRepository::upsert_platform_value_conn` 或管理面 `SysConfigService` 写闸/CAS 路径 |
| OAuth 同意写面 | `sys_oauth_consent` / `consent_repo` | 写入入口仅 `SysOauthConsentRepository::upsert`；撤销 `revoke` 按主键物理删除，读取 `find_by_user_client` 过滤 `del_flag='0'`，与 upsert 复活语义兼容 |
| IP 库构造注入 | `IpLocationService::new` | 全仓 4 处调用全部同步（initialize、integration_tests、scheduler 测试、sys_job_service 测试），`cargo test --lib` 编译覆盖全部 target |
| 错误语义 | `save_config` 调用方 | 仅 `handler/ip_location_handler.rs` 调用，`ServiceError -> AppError` 透传 429/503；`CONFIG_ENC_KEY` 缺失与加密失败仍经 `From<anyhow::Error>` 记日志并返回内部错误，未泄露密钥细节 |

## 6. 已知边界

- 本机未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件沿用已知环境边界未执行；本批以真迁移 SQLite（`migrated_db()`）回归与纯形状锁覆盖变更链路，未使用 mock 或占位实现。
- `SysOauthConsentRepository::upsert` 的 `ON CONFLICT` 目标依赖 `uq_sso_consent_user_client(user_id, client_id)` 唯一索引；该索引由迁移 `m20260924_000002_sso_consent_unique` 与启动兜底 `ensure_sso_consent_unique` 双路径保证，存量库启动即对齐。
- `IpLocationService::save_config` 写闸占用时会按 `acquire_config_write` 既定语义退避后返回 429（与参数配置管理面一致）；这是并发保护预期行为，不再折成 500。
- 前端未改，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `c751c626e9f9761d0bb3604a3d9456b549b630f7`、后端 `5eebfe5043362b61b77ab4238f63288bb0ab155c`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `7efc7a4e508a27acffdf9cdcb91cdb20a5be08f6` `fix(backend,b584): make platform config and oauth consent upserts atomic`（9 文件 +483/−125）。
- 根仓首提交由本台账与 CHANGELOG 首次落库时生成；收尾记录补充提交哈希、门禁/守卫/graphify/悬挂实测结果。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `38d1df61d55c24869b4626afa59c266ddcab691c` `docs(quality,b584): record platform config and oauth consent upsert governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 docdelta 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b584_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 305.1s、`dupdoc` 1.5s、`docdeltasynth` 9.1s、`docdelta` 0.7s、`metricsdoc` 1.0s、`docnumsynth` 2.0s、`docnum` 0.3s，共 320s，7 项全 EXIT=0；`docdelta` 采集到 2 份未提交 .md 差异（新增 3 行 / 删除 2 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b584_graphify.log`（EXIT=0）：增量重提取 22/2785 个扫描文件，重建 46614 nodes / 96594 edges / 1786 communities；保留 378 saved labels，社区集合变化后按 hub 重命名 265 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `7efc7a4e508a27acffdf9cdcb91cdb20a5be08f6` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/src/repository/sys_config.rs`
- 修改：`stepby-axum/src/repository/sys_oauth_consent.rs`
- 修改：`stepby-axum/src/service/ip_location_service.rs`
- 修改：`stepby-axum/src/service/sys_config_service.rs`
- 修改：`stepby-axum/src/service/sso_service.rs`
- 修改：`stepby-axum/src/initialize/mod.rs`
- 修改：`stepby-axum/src/integration_tests/mod.rs`
- 修改：`stepby-axum/src/scheduler/mod.rs`
- 修改：`stepby-axum/src/service/sys_job_service.rs`
- 新增：`docs/optimization/quality-batch-584-2026-12-17.md`
- 修改：`CHANGELOG.md`