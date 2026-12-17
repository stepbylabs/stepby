# 质量批次 b569 — OAuth 提供商配置并发写入与绑定引用生命周期竞态

- 日期：2026-12-17
- 起点：根 `451ffe28c46ac335f2e1e9f5202d47f41f059c66` / 后端 `e88813d560916692938d86e40ae7f9dededd1aa9` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b568 终态）
- 性质：P1 引用完整性/并发（OAuth 提供商删除/改码 vs 登录回调/人工绑定）+ P1 管理写覆盖与审计幂等 + P2 唯一编码冲突文案/UX

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_oauth_service.rs::add_provider` | `provider_code` 全局唯一，`exists_by_code` 预检与事务内 `insert_conn` 之间无互斥；并发两个同码新增可同时通过预检，后者撞唯一索引后经旧 `?` 映射成通用 `error.common.duplicate`，而非具体的 `error.oauth.provider_code_exists`。 | 确认真实缺陷（P2 并发错误语义/UX） |
| `sys_oauth_service.rs::edit_provider` | 读旧行、改名 `exists_by_code` 预检、级联改绑定与主体更新分处事务外/内且无互斥；主体 `provider_repo.base().update_conn(txn, am)` 按主键无条件更新，无 `update_time` 快照 CAS、无 `rows_affected` 校验；并发编辑互相覆盖，并发删除后仍可更新 0 行却提交级联与 UPDATE 审计，改名撞唯一索引同样退化为通用重复文案。 | 确认真实缺陷（P1 并发覆盖/幽灵审计） |
| `sys_oauth_service.rs::delete_providers` | 事务外读 `existing` 生成旧 `provider_codes`，事务内先按旧码删绑定再 `delete_by_ids_conn` 删主体，忽略 `rows_affected`；与改码交错会按旧码清绑定而留下新码孤儿绑定；并发双删/重复删除会对 0 行命中仍“成功”并重复写 DELETE 审计；`oauth_callback`/`bind_oauth` 在删除窗口仍可写入指向已删提供商的绑定。 | 确认真实缺陷（P1 引用完整性/审计幂等） |
| `sys_oauth_service.rs::toggle_provider` | 事务内无条件 `update_conn(txn, am)`，无快照 CAS/影响行数校验；并发删除后启停仍可更新 0 行并写 UPDATE 审计，并发启停/编辑互相覆盖。 | 确认真实缺陷（P1 并发覆盖/审计一致性） |
| `sys_oauth_service.rs::oauth_callback` | 外部换取 userinfo 后直接使用入口处读到的 provider 做身份映射、自动建号/绑定、更新 token 与签发 handoff；期间若提供商被删除、停用或改码，可能按旧码写绑定、给已删提供商签发 handoff，或忽略刚发生的停用。 | 确认真实缺陷（P1 绑定生命周期竞态） |
| `sys_oauth_service.rs::bind_oauth` | 消费 handoff 后直接按 `info.provider` 字符串查重并插绑定，未校验该提供商仍存活；已删/改码前签发的旧 handoff 可绑定出孤儿引用。 | 确认真实缺陷（P1 孤儿绑定） |
| `sys_oauth_service.rs::auto_create_and_bind` | 内部已有 `acquire_rbac_bind` 闸；调用方只有 `oauth_callback`，需由调用方持 OAuth 提供商引用闸并传入回读后的最新 provider，避免同键嵌套抢闸。 | 需在调用方收口（锁序 `oauth_provider -> rbac_bind`） |
| 已有写闸与同族入口 | `write_guard.rs` 已有数据集引用、报表配置引用、消息渠道引用、RBAC 绑定等写闸；`sys_oauth_provider` / `sys_oauth_user` 写路径缺少独立引用闸。全仓 `SysOauthProviderActiveModel` / `SysOauthUserActiveModel` 生产写入均在 `sys_oauth_service.rs`，无第二套管理写入口。 | 需新增 OAuth 提供商引用写闸并纳入管理写与登录绑定入口 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 数据库外键 `sys_oauth_user.provider -> sys_oauth_provider.provider_code` | 由数据库约束阻止悬空绑定 | 不采用：`provider_code` 可改名且迁移需 `ON UPDATE CASCADE`，绑定表为字符串引用；多方言行为差异与历史孤儿清理成本高，且不能解决管理写覆盖与重复审计 |
| B. 仅在事务内重查 provider 存活/编码 | 把预检塞进写事务 | 不采用：`edit_provider` 的绑定级联与主体 CAS 之间、`add_provider` 预检与 INSERT 之间仍需跨请求互斥；SQLite 无 `FOR UPDATE`，跨实例并发仍可交错 |
| C. 进程内 `Mutex` 串行化 | 进程内锁 | 不采用：部署支持多实例 + Redis 共享态，进程内锁不能跨实例 |
| D. 只补齐唯一冲突文案与 CAS | 不引入写闸，靠 CAS/唯一索引兜底 | 不采用（保留为兜底）：能防止静默覆盖，但无法阻止删除与登录绑定交错产生孤儿绑定或给已删提供商签发 handoff |
| E. 新增全局 OAuth 提供商引用写闸（采用）+ 管理写 CAS/影响行数/唯一冲突具体文案 + 绑定路径闸内回读与存活校验 | `write_guard::oauth_provider_refs_key()` 全局一把，`add_provider` / `edit_provider` / `delete_providers` / `toggle_provider` / `oauth_callback` / `bind_oauth` 在读库前抢同一把闸；管理写走 `update_time` 快照 CAS 与 `rows_affected == 1`；唯一冲突映射 `error.oauth.provider_code_exists`；落空回读区分 404/409；`bind_oauth` 校验 provider 仍存活；`oauth_callback` 闸内回读最新 provider 并按启用态/新码继续 | **采用**：与 b563 消息引用闸、b568 报表配置引用闸同范式；不改变成功响应与表结构；同时覆盖编码并发、管理写覆盖/重复审计与绑定孤儿引用 |

## 3. 落地（`stepby-axum` 4 文件）

### F1 新增 OAuth 提供商引用写闸（`src/common/write_guard.rs`）

- 新增 `oauth_provider_refs_key()` → `lock:oauth:provider:refs`，与报表配置引用、数据集引用、消息渠道引用等键空间隔离。
- 新增 `OAUTH_PROVIDER_REFS_TTL_SECS = 60` 与 `acquire_oauth_provider_refs(store)`，复用唯一 `acquire_named_lock` 三档语义（占用退避 3×200ms 后 429 + Retry-After；存储不可用 503 fail-closed；`HeldLock` 按 fencing token CAS 释放）。
- 锁序约定：`oauth_provider -> rbac_bind`；`oauth_callback` 持 OAuth 闸后调用 `auto_create_and_bind`，后者只抢 `rbac_bind`，不嵌套同键闸。

### F2 四个管理写入口接入写闸并补齐 CAS/影响行数（`src/service/sys_oauth_service.rs`）

- `add_provider`：校验后、`exists_by_code` 预检前抢闸；预检失败返回 400 `error.oauth.provider_code_exists`；事务内 `insert_conn` 识别唯一索引冲突（`common::db_error::is_unique_violation`）并映射同一具体 400 文案，其余数据库错误保持原映射；审计仍在事务内。
- `edit_provider`：提取 `provider_id` 后、`find_by_id` 前抢闸；预检失败用具体文案；保存 `snapshot_update_time`，事务内先保留级联把 `sys_oauth_user.provider` 旧码改新码，再将主体 `update_conn` 改为 `Entity::update_many().set(am)` + `ProviderId` + `UpdateTime` 快照（`Some(t)` 用 `eq(t)`，存量 `None` 用 `is_null()`）；唯一冲突映射 400 具体文案；`rows_affected != 1` 回读存活区分 400 `error.oauth.provider_conflict` / 404 `error.oauth.provider_not_found` 并回滚整批；成功后回读库内真值行写 UPDATE 审计。
- `delete_providers`：空列表 early return 后、去重/`find_by_ids` 前抢闸；`expected` 为去重后待删数量；事务错误类型由 `DbErr` 改为 `ServiceError`，事务内先清绑定再删主体并校验 `deleted.rows_affected == expected`，不足即 404、整批回滚不写审计；仅整批命中后逐行写 DELETE 审计；外层映射 `TransactionError::Transaction` / `Connection` → `error.common.tx_failed`。
- `toggle_provider`：enabled 值域校验后、`find_by_id` 前抢闸；保存 `snapshot_update_time`，事务内改为同款 `update_time` 快照 CAS，落空回读区分 409 `provider_conflict` / 404 `provider_not_found`；成功后回读库内真值行写 UPDATE 审计。

### F3 登录回调与人工绑定闸内回读/校验（`sys_oauth_service.rs`）

- `oauth_callback`：换取 userinfo 得到 provider 身份后、第 3 步身份映射前抢同一把闸，并在闸内 `find_by_id(provider.provider_id)` 回读最新 provider；不存在返回 404 `error.oauth.provider_not_found`，停用返回 400 `error.oauth.provider_disabled`；后续身份映射、token 更新、`auto_create_and_bind`、`issue_handoff` 均使用最新 provider（改码后按新码落绑定/签发 handoff）。
- `bind_oauth`：函数开头（消费 handoff 前）抢同一把闸；解析 `HandoffInfo` 后、查重与插绑定前校验 `exists_by_code(&info.provider)`，已删/改码前旧 handoff 返回 404 `provider_not_found` 且不写绑定。
- `auto_create_and_bind`：仅补充锁序注释；内部继续 `acquire_rbac_bind`，不再抢同键闸。

### F4 文案与守卫/回归测试

- `locales/zh-CN.yml` / `locales/en-US.yml`：`error.oauth` 段新增 `provider_conflict` 中英文案。
- 形状锁 `oauth_provider_lifecycle_and_binding_writes_share_reference_guard`：按方法切片断言 `add_provider` / `edit_provider` / `delete_providers` / `toggle_provider` / `oauth_callback` / `bind_oauth` 的抢闸位置早于各自首个读库/消费锚点；断言管理写的 CAS 字段、`rows_affected`、409/404 区分、唯一冲突映射且不再含 `update_conn(txn`；断言 `auto_create_and_bind` 不含 provider 闸且保留 RBAC 闸；断言写闸键与中英文案存在。
- 真迁移库回归 `oauth_provider_admin_cas_cascade_and_bind_guard_work_on_migrated_db`：重复编码新增返回 400 且消息等于 `error.oauth.provider_code_exists`；改名撞码 400 且原编码/`update_time` 不变；拨旧 `update_time` 后编辑成功并推进快照；改码级联绑定到新码；拨旧后启停成功且快照推进；删除后主体物理不存在、绑定清零、DELETE 审计仅 1 条；重复删除 404 且审计仍 1 条；删后编辑/启停均 404；`bind_oauth` 拒绝已删/不存在提供商的 handoff 且零绑定；存活提供商的正向 handoff 正常绑定。
- 既有形状锁 `edit_provider_cascades_code_rename_inside_transaction` 更新主体更新锚点为 `sys_oauth_provider::Entity::update_many()`，保留级联早于主体更新断言。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::sys_oauth_service::tests::` | 20 passed、0 failed（6.29s；原 18 + 新增 2） |
| 后端 `cargo test --lib common::write_guard::` | 14 passed、0 failed（16.37s；含新增键测试） |
| 后端 `cargo test --lib handler::status_enum_guard::` | 5 passed、0 failed（2.27s；OAuth 管理写未破坏状态枚举守卫） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，编译 1m22s，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用前几批边界 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| OAuth 提供商/绑定生产写入口 | `SysOauthProviderActiveModel` / `SysOauthUserActiveModel` 全仓 | 生产代码全部位于 `sys_oauth_service.rs`（add/edit/toggle/delete/oauth_callback/bind_oauth/auto_create_and_bind），管理写与登录回调/人工绑定均已纳入同一把闸；`unbind_oauth` 只删除绑定、不写引用关系，不参与本闸 |
| 提供商仓库方法 | `provider_repo.` / `oauth_user_repo.` 全仓 | 除已收口的写路径外仅列表/详情/登录页读取；`delete_by_providers_conn` 唯一调用方是 `delete_providers`，`delete_by_ids_conn` 唯一调用方是 `delete_providers` |
| 写闸键空间 | `write_guard.rs` 全部 `*_key` | 新键 `lock:oauth:provider:refs` 与 `lock:report:config:refs`、`lock:report:dataset:refs`、`lock:msg:channel:ref`、`lock:rbac:bind` 等互不重叠；`oauth_callback` 持 provider 闸后只调用 `auto_create_and_bind` 内的 `rbac_bind` 闸，锁序固定且无同键嵌套 |
| 旧 `update_conn` 兜底面 | `sys_oauth_service.rs` 内 `update_conn` | 管理写仅剩 `sys_oauth_user` token 刷新/级联更新（位于已有闸/事务内）；`sys_oauth_provider` 主体新增/编辑/启停不再使用无条件 `update_conn` |
| 前端 | `stepby-vue/src/api/oauth.ts`、`views/system/oauth/provider/index.vue` | 成功响应字段与 HTTP 错误码保持兼容（冲突仍为 400，新增 409 文案由后端返回）；前端按后端 `message` 展示即可，无前端改动 |

## 6. 已知边界

- 完整集成套件按每十轮全量约定及本机 Redis 未启动边界未跑；本批跑了 OAuth 服务、写闸、状态枚举守卫测试及全目标 clippy。
- 写闸为共享态租约锁，TTL 60s 仅兜持锁方崩溃止损；正常路径由 `HeldLock` 在函数结束时按 fencing token CAS 释放。若持锁进程卡顿超 60s，后继者可进入；此时唯一索引、`update_time` CAS 与删除 `rows_affected` 仍能兜底部分重复写，但极端租约失效下登录绑定一致性边界同 b563/b568。
- `bind_oauth` 对提供商改码/删除前签发的旧 handoff 会返回 404，用户需重新发起登录获取新 handoff；`oauth_callback` 在换取 token/userinfo 期间若提供商被改名，会按闸内回读的新码继续，若被停用或删除则拒绝登录。
- 回收站/用户注销等路径仅间接清理 `sys_oauth_user` 绑定，不写 `sys_oauth_provider`，不经过本批管理写闸；`user_erasure_service` 既有事务清理逻辑未改。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `451ffe28c46ac335f2e1e9f5202d47f41f059c66`、后端 `e88813d560916692938d86e40ae7f9dededd1aa9`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `7ae53189c802b8c59181e15ff85458ada5c6a3ce` `fix(backend,b569): serialize oauth provider writes with CAS and bind guards`（4 文件 +634/−22）。
- 前端无代码改动，未产生新的 lint-staged 备份；`dangling_audit.py` 初判 EXIT=0：不可达维持 43 枚，archived 维持 375 枚，无新增不可达提交。
- graphify 已执行 `graphify update . *> _b569_graphify.log`（EXIT=0）：增量重提取 16/2769 个扫描文件，重建 46132 nodes / 96010 edges / 1689 communities（b568 为 46107 / 95960 / 1662）；保留 391 saved labels、1689 communities 按 hub 重命名 251 个；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。

### 收尾记录

- 根仓首提交 `5e56cd66eb65ba759fba6c8744296af3cba0a858` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b569_docgate2.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 298.3s、`dupdoc` 1.4s、`docdeltasynth` 7.2s、`docdelta` 0.5s、`metricsdoc` 0.7s、`docnumsynth` 1.3s、`docnum` 0.2s，共 309.6s，7 项全 EXIT=0）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `7ae53189c802b8c59181e15ff85458ada5c6a3ce` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/src/common/write_guard.rs`
- 修改：`stepby-axum/src/service/sys_oauth_service.rs`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 新增：`docs/optimization/quality-batch-569-2026-12-17.md`
- 修改：`CHANGELOG.md`