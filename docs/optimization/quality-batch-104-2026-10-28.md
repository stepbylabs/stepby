# 批一百零四（b104）质量收口 —— 凭据撤权的单一事实源与失败不静默（纯后端批次）（2026-10-28）

> **轮次档位：增量轮**（按 2026-10-27 福哥定的节奏，全量测试每十轮一次；下一次全量在 **b110**）。
> 本批 `stepby-vue` **零改动**（`git status` 为空 ⇒ 前端单测/浏览器套件按"文件集合为空"判定不受影响），
> 所有改动集中在 `stepby-axum`：`SharedStore` 契约 + 9 个撤权调用点 + 1 条形状锁 + 5 条新测试。
> 所有"现行基线"数字已同步 `docs/optimization/current-baselines.json`，由
> `doc_baseline_check.py --gate` 对账（EXIT=0）。

## 0. 结论表

| 编号 | 结论 | 关键证据 |
|---|---|---|
| N-104-1 | 登录签发改为读**闸门同一事实源**（`SharedStore::pwd_ver_read`）：redis 档 = `pwd_ver:{uid}`、local 档 = `sys_user.password_version` | `test_login_claim_follows_gate_authority_after_pwd_ver_bump`；盘上变异（读错源）复现 401 |
| N-104-2 | redis 档 `pwd_ver_incr` 的 DB 列由 `+1` 改为**单调收敛到本次实时值**，一次双写失败不再变成永久落差 | `test_pwd_ver_db_column_converges_to_live_value`；变异（改回 `+1`）报 `left: 1 / right: 6` |
| N-104-3 | 撤权（pwd_ver 递增 + SSO 令牌全量吊销）收敛为 `SharedStore::revoke_credentials` **唯一出口**，9 个入口全部失败即上抛 | 形状锁 `credential_revocation_must_be_single_entry_and_fail_closed`；两腿各自盘上变异转红 |
| N-104-4 | **删除/匿名化**把撤权前移到破坏性写入之前：不再出现"错误已报出、用户已删除、重试 404、旧令牌仍可用" | `remove` 先 `validate_delete_targets` 再撤权再删；`user_erasure` 撤权在事务前 |
| N-104-5 | 补上三条**未撤权的停用入口**：SCIM（PUT/PATCH/DELETE）、编辑表单（`PUT /system/user` 带 `status`）、批量导入（`updateSupport` 更新行） | `test_scim_deprovision_revokes_existing_sessions`（变异后旧令牌 200）+ `test_edit_user_disable_invalidates_token` + 形状锁计数 3/3 |
| N-104-6 | SSO 登出（`end_session`）的 SSO 令牌全量吊销改为 fail-closed，与同流程的黑名单写入同口径 | `test_sso_v4_end_session_real_logout` / `_hint_fail_closed` 保持绿 + 形状锁 |
| N-104-7 | 本批 **+5 条测试 / 消失 0**，lib **1804 passed / 1 ignored**；`-p governance` 24 / `-p migration` 12；fmt/clippy/doc 全绿 | 见 §5 |

## 1. 立项取证

### 1.1 撤权失败被降级成 WARN（授权边界上的静默成功）

`middleware/auth.rs` 的闸门只查 `blacklist` / `pwd_ver` / 租户运行时状态，**不查**
`sys_user.status` / `del_flag`。这意味着"一个账号被停用/删除后，它的旧 JWT 还能不能用"
完全取决于撤权那两步是否成功。b104 前四处写法把失败降级成 WARN 后照常返回 200：

| 入口 | 原写法 | 后果 |
|---|---|---|
| `change_status` | `pwd_ver_incr` / `revoke_all_for_user` 失败仅 WARN | 管理员看到"修改成功"，被停用账号的旧令牌继续可用到 TTL |
| `reset_pwd` | 同上 | "重置成功"而旧会话（含被窃令牌）仍可用 |
| `update_profile_pwd` | 同上 | 本人其它设备的旧令牌不失效 |
| `remove`（批量删除） | `pwd_ver_incr` fail-closed 但**在删除事务之后**，`revoke_all_for_user` 仅 WARN | 错误已报出、用户已删除、重试只能拿到 404；SSO 令牌仍可用 |

`user_erasure` 当时已对 `pwd_ver` fail-closed，但 SSO 全量吊销仍在匿名化事务**之后**且仅记日志
（GDPR 语境下"匿名化后 AT 仍能换到身份"是实质缺陷）。

### 1.2 登录与闸门读的不是同一个源（永久登录失败）

b104 前：

- 登录签发 JWT 时 `read_pwd_ver_from_db` **直读 DB 列**；
- redis 档闸门读 **Redis `pwd_ver:{uid}`**；
- `RedisStore::pwd_ver_incr` = `INCR` Redis + `UPDATE ... password_version + 1`（DB 双写失败仅 WARN）。

三者组合出一个不可自愈的断面：一次 DB 双写失败 ⇒ DB 列永久落后 Redis（后续每次 `+1` 只维持差距），
而登录每次都签发"落后一档"的令牌 ⇒ **该账号此后每次登录都 401**，只能人工修库；
启动回填只升不降（`cur < db_ver` 才写），也救不回来。

### 1.3 三条根本没有撤权的停用入口

| 入口 | 原行为 | 缺口 |
|---|---|---|
| `DELETE/PUT/PATCH /scim/v2/Users` | 只把 `status` 改成 `'1'` | IdP 显示"已停用"，平台 JWT / 不透明 SSO AT 活到 TTL（PAT 侧另有属主回查，不受影响） |
| `PUT /system/user`（编辑表单带 `status`） | 只写 status | 与 `changeStatus` 是两条入口，编辑保存可静默停用而不撤权 |
| `POST /system/user/importData?updateSupport=1` | 更新行按行写 `status` | 批量导入可静默停用而不撤权 |

## 2. 落法

### 2.1 `SharedStore` 契约（`src/shared_store/mod.rs`）

- `pwd_ver_read(uid) -> Result<Option<u64>, StoreError>`：与 `auth_gate_check` **同一事实源**的读；
  口径与闸门一致（键缺失/行不存在/不可解析 = `None`）。
- `revoke_credentials(uid)`（提供方法）= `pwd_ver_incr` + `revoke_all_for_user`，两条腿一起走、
  任一步失败上抛。文档里写明不得降级为 WARN、以及"失败后的重试必须由调用方保证可重放"。

### 2.2 两个实现

| 档位 | `pwd_ver_read` | `pwd_ver_incr` 的 DB 侧 |
|---|---|---|
| local | `SELECT password_version FROM sys_user`（`auth_gate_check` 改为调用它，删掉重复 SQL） | 不变（事务内 SELECT+UPDATE） |
| redis | `GET pwd_ver:{uid}` + 同闸门的解析规则 | `UPDATE ... SET password_version = ? WHERE user_id = ? AND password_version < ?`（**收敛到实时值**，只升不降） |

`finalize_login` 改走 `store.pwd_ver_read`，读取失败 fail-closed 503（`error.auth.auth_unavailable`）：
签一个注定被拒的令牌比明确报错更糟。`read_pwd_ver_from_db` 随之删除（唯一调用点已迁走）。

### 2.3 九个撤权入口

| 入口 | 位置 | 顺序与失败语义 |
|---|---|---|
| 停用用户（changeStatus） | `SysUserService::update_user_status` | 状态落库 → 撤权（fail-closed，可重试） |
| 重置密码 | `sys_user_handler::reset_pwd` | 口令落库 → 撤权（可重试） |
| 自助改密 | `sys_user_handler::update_profile_pwd` | 口令落库 → 撤权（错误文案指向"重新登录"） |
| 批量/单个删除 | `sys_user_handler::remove` | 预校验 → **撤权** → 删除（删除不可重放，撤权必须先做） |
| 用户匿名化 | `UserErasureService::anonymize_user` | 撤权 → 匿名化事务（两者都在破坏性写入之前） |
| SCIM PUT / PATCH / DELETE | `ScimService::{put_user,patch_user,delete_user}` | 写 status → 结果状态为 `'1'` 即撤权（取结果状态而非跃迁：失败后重放必须重试撤权） |
| 编辑表单停用 | `SysUserService::edit_user` | 编辑事务 → 结果状态为 `'1'` 即撤权 |
| 批量导入停用 | `SysUserService::import_users` | 事务提交后按"被更新且状态为 '1' 的行"逐个撤权（新插入行没有既有会话） |
| SSO 登出 | `SsoService::revoke_user_sso_tokens` | 返回 `Result`，两个调用点 `?` 上抛（与同流程黑名单写入同口径） |

新增/复用 i18n 键（zh/en 双语）：`error.user.status_change_revoke_failed`（新增）、
`error.user.delete_revoke_failed`（新增）；`pwd_reset_token_invalidate_failed` /
`pwd_change_token_invalidate_failed` / `erasure_revoke_failed` 文案改为如实描述
"已生效但会话吊销失败，请重试/重新登录"。

### 2.4 形状锁（`src/handler/fail_closed_guard.rs`）

`credential_revocation_must_be_single_entry_and_fail_closed`：

1. 全生产码（`prod_scan`，≥300 文件 / ≥40000 行）除 `src/shared_store/**` 与
   `src/service/sso_service.rs`（登出只吊销 SSO 令牌、不递增平台版本，属另一语义）外，
   **不得**直接调用 `.pwd_ver_incr(` / `.revoke_all_for_user(`；
2. 每个 `.revoke_credentials(` 调用点的后续 500 字符内必须出现 `return Err(` 或 `map_err(`；
3. 计数锚点：handler ≥3、erasure ≥1、`sys_user_service` ≥3、SCIM `revoke_after_deactivation` 恰 3、
   SSO `revoke_user_sso_tokens(store, uid).await?` 恰 2。

## 3. 测试与变异证伪

| 判据 | 变异 | 结果 |
|---|---|---|
| `test_login_claim_follows_gate_authority_after_pwd_ver_bump` | `finalize_login` 改读 `pwd_ver_read("0")`（模拟读 DB 的旧行为） | 第 4 步 `401 vs 200` 转红，文案点名"新令牌被自己的闸门拒绝" |
| `test_pwd_ver_db_column_converges_to_live_value` | SQL 改回 `password_version + 1` | `left: 1 / right: 6` 转红 |
| `test_scim_deprovision_revokes_existing_sessions` | 删掉 `delete_user` 里的 `revoke_after_deactivation` | 旧令牌 `200 vs 401` 转红 |
| 形状锁腿①（单一出口） | `change_status` 改回 `store.pwd_ver_incr(...)` | 红并点名 `src/handler/sys_user_handler.rs: if let Err(e) = state.store.pwd_ver_incr(...)` |
| 形状锁腿②（失败不上抛） | 撤权失败分支替换为 `tracing::warn!` 后继续 | 红并点名该调用点；腿①保持绿（两腿独立） |
| `pwd_ver_incr_transactional_semantics`（扩展） | — | 新增 `pwd_ver_read` = `Some(3)` 且与 `auth_gate_check` 同值；行不存在/非数值 uid 均为 `None` |

所有变异均改在**被真正执行的那份文件**上，还原后 `diff -q` 逐字节一致并按 Rust 侧配方 `touch` 到当下。

## 4. 影响面与"为什么没跑全量"

- 改动文件集合（`git -C stepby-axum diff --stat`）：15 个 `.rs` + 2 个 locale 文件 + 文档；
  `stepby-vue` 与 e2e 判据**零改动** ⇒ vitest / main / deep / a11y / action-inventory / 各静态守卫
  的输入未变，不存在"判据随本批漂移"的可能。
- 后端成功路径的**外部可观察行为未变**（停用/改密/删除的响应与状态一致），变化只在
  "存储层失败"这一分支：从"静默成功"改为"显式错误"。该分支在健康环境里不触发，浏览器面无法构造。
- 因此本批的链路证明落在**集成测试**（真实 `build_app` + 中间件 + Redis + SQLite，
  覆盖停用→旧令牌 401→启用后仍需重登→重登可用；SCIM deprovision→401；编辑停用→401；
  Redis/DB 漂移→重登可用）。
- 后端 exe 已重建并重启 `:8080`（同一个调试实例），`build-freshness` 的后端腿在下一轮浏览器跑批时
  能自证"产物与服务一致"。

## 5. 收口数字与门禁

| 项 | 结果 |
|---|---|
| 后端 lib | **1804 passed / 1 ignored**（EXIT=0，144.95s；`--list` 1805） |
| `integration_tests::` 唯一名 | **361** = 360 执行 + 1 ignored（b103 为 357，+4） |
| `-p governance` / `-p migration` | 24 / 12，均 EXIT=0 |
| `cargo fmt --all -- --check` | EXIT=0 |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0 |
| `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` | EXIT=0 |
| `doc_baseline_check.py --gate` | EXIT=0（12 项 + 派生 1 组） |

## 6. 遗留与风险（本批不处理，按实登记）

- **N-104-1**：LocalStore 档没有端到端集成覆盖（测试 harness 固定 redis 档）。本批对 local 档的
  改动是"抽出一份私有实现供两处共用 + 默认方法组合"，由 `local_store` 单测覆盖取值与同源，
  端到端行为变化为零。真正的档位级回归要另立"local 档 harness"批次。
- **N-104-2**：redis → local 切换时，若 DB 列在一次失败的 `pwd_ver_incr` 之后再也没有新的递增，
  DB 列仍可能比 Redis 低一档（收敛只在下次递增时发生）。该窗口的触发条件是"双写失败 + 立刻切档 +
  期间无任何改密/停用"，比 b104 前的"永久落后"低一个量级；根治需要跨档对账任务，另立批次。
- **N-104-3**：批量导入的"更新行停用"路径只有形状锁 + `edit_user`/SCIM 的同类用例覆盖，
  没有独立集成用例（需要构造第二行 xlsx 夹具）。函数级语义与 `edit_user` 共用同一出口，
  风险已登记为低。
- **N-104-4**：`revoke_credentials` 的默认方法没有 fake-store 单测（实现为 3 行 `?` 链）。
  它的正确性由 9 个真实调用点的集成用例 + 形状锁共同约束；引入一个 33 方法的测试替身
  收益低于其维护成本。

## 7. 提交面闭环（树哈希 + 悬挂处置）

| 仓 | 提交 | 钩子是否改写 | 证据 |
|---|---|---|---|
| stepby-axum | `9d00b76` | 否 | 提交前 `git write-tree` = `b362366f2bbf1e683cfcf8e3bec1aa5696939d8b`，提交后 `git rev-parse HEAD^{tree}` 逐字符相同；15 文件 |
| stepby-vue | 无（零改动） | — | `git status --porcelain` 为空 ⇒ 不造空提交（空提交会把"本批动过前端"这一事实签反） |
| 根仓 | `a9b3b98` | 否 | 提交前 `git write-tree` = `5bb378ee3f53fb93fa653aba1791ed27d278a7c3`，提交后 `HEAD^{tree}` 逐字符相同；5 文件（含 axum 指针） |

悬挂审计（`python scripts/dangling_audit.py`，plain 模式即 `--gate`）：三仓不可达提交 **0 枚**，
基线外新增 **0 枚** ⇒ 无内容回查、无归档动作；`stepby-vue` 的 `refs/archive/lint-staged-backups`
仍覆盖 `archived` 段登记的全部 **37 枚**（逐枚 `rev-list` 核对），基线未改动。
本轮不存在 lint-staged 备份：`stepby-axum` 无该钩子（提交前后树哈希相等即证），`stepby-vue` 零改动。
