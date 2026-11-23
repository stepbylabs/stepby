# 质量批次 b279（2026-11-23）

- **轮次**：第 52 轮·变化面轮（全量断面 b267；全量触发点 b280，本轮不跑全量）
- **扫描方式**：四路并行深审（Explore×4，very thorough），本轮新方向：
  AK 前端状态一致性与边界条件；AL 后端数值/时间/序列化与查询边界；
  AM 门禁自身正确性与维护债务；AN 部署运行时可靠性与运维可操作性。前序已审族不再扫描。
- **前置**：起点三仓干净（b278 终态 `f0f7a1f`）、悬挂 22 枚无新增、18 把起点门禁 17 PASS/1 FAIL（linkaudit 基线漂移，本轮修复）。
- **证据纪律**：四路深审结论一律主审逐条回码坐实，不采信未回读摘要。b256（第29轮）时点的旧深审候选当时被判"未回读、主审独立回码 0 立项"、未正式挂账，本轮按用户"不设观察项、有问题即修、预先存在问题一并修复"的指令重新逐条坐实处置。

## 1. 落地项

### 前端（stepby-vue）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| F1 | `notice` store 的 `markRead`/`markBatchRead` 乐观更新后 `await`，失败回滚直接写 `readIds/unreadCount/topNotices`，无会话判活；登出/换号（`clearAll` 递增 `sessionEpoch`）落在在途窗口内时，旧账号的失败回滚写回新会话（跨账号数据污染）。与 b272 `refreshTopNotices` 的 epoch 判活同族遗漏。 | 两个 action 闭包开头记录 `epochAtStart`，catch 回滚前 `if (this.sessionEpoch === epochAtStart)` 判活，代次已变则整体放弃写回（错误仍上抛）。补 2 条 pending-promise 双向夹具；变异实证（判活改恒真）2 条红、恢复绿。 | P1 |
| F2 | 在线用户页 `:data="pagedOnlineList"` 每次 `getList()` 换新引用，EP `setData` 在 `dataInstanceChanged` 分支无条件 `clearSelection`（row-key 不参与该分支）⇒ 自动刷新/搜索/强退后批量勾选被静默清空、按钮变灰。原注释虚假声称走 `cleanSelection()` 保留（该函数全仓无实现）。 | el-table 加 `:row-key="row=>row.tokenId"` + selection 列 `:reserve-selection="true"`（与 `system/user/authRole.vue` 同口径），并订正错误因果注释。vue-tsc 0。 | P2（交互） |

### 后端（stepby-axum）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| B1 | `sys_role_service::select_all_auth_users`（管理员批量授权，handler `sys_role_handler.rs:566`）先读 `existing` → 内存过滤 → 裸 `insert_many`；两管理员并发勾选同一 `(user_id, role_id)` 都读到空 → 后提交者撞复合主键 → `DbErr` → HTTP 500 假失败（先提交者其实已写好）。同族 `upsert_admin_grants_conn` 有去重但也是裸 insert。 | 唯一生产调用方 `sys_user_role_repo.insert_many` 改为 `on_conflict_do_nothing_on([Column::UserId, Column::RoleId])`（三方言 ORM 生成，与 `sys_notice_read::mark_read_batch` 同口径）。补真实 SQLite 复合主键重复插入测试（`insert_many_is_idempotent_on_composite_pk_conflict`）；变异实证（去掉幂等）红、恢复绿。 | P1（假 500） |

### 根仓：门禁 / 部署 / 文档

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| D1 | `rollback.sh --db-restore` 分支 `compose_stop_backend` 后紧跟 `compose_up_backend \|\| true`，backend 在数据库恢复（第5步）前就起来连旧库（启动迁移/接受写入），第5步再 `pg_restore --clean` ⇒ "新写入+旧结构"混合态，与紧邻注释"第5步恢复完再一起起"直接矛盾。 | 删除提前拉起，backend 保持停止直到第5步恢复完成、末尾唯一一次 `compose_up_backend`。`bash -n` 通过。 | P1（可靠性） |
| D2 | `preflight-check.sh` Redis 用 `redis-cli -a "$PASS"`、MySQL 用 `mysql -p"$PASS"`，口令进 argv（同机 `ps`/`/proc/<pid>/cmdline` 可读）；与同仓 `backup.sh`（`REDISCLI_AUTH`）、`backup-db.sh`（`MYSQL_PWD`）的安全基线直接冲突。 | 改走 `REDISCLI_AUTH`/`MYSQL_PWD` 环境变量，节末 `unset`；E3 形状锁从裸 `REDISCLI_AUTH` 收紧到 `export REDISCLI_AUTH=`（防止 `unset` 行误命中制造恒真）。selftest 49 条；变异实证（摘掉 export）红、恢复绿。 | P1（安全） |
| G1 | `view_reachability_scan.menu_components` 的分母 SQL 只过滤 `del_flag='0'`，但真值源 `getRouters` 还 retain 掉 F 按钮 / 隐藏 / 停用三类 ⇒ 三类"系统不注册路由"的 component 进断链分母（假红+假绿双向）。selftest ②b 只覆盖软删一种变体。 | SQL 补 `menu_type<>'F' AND visible='0' AND status='0'`（与 Rust `as_deref()==Some("0")` 同口径）；selftest 扩到软删/F/隐藏/停用四类。本体 0 断链 0 孤儿；变异实证（去三过滤）三类夹具红、恢复绿。 | P2 |
| G2 | `sensitive_route_audit.parse_routes`、`ts_export_audit.declared_targets` 硬编码根 crate `src`，workspace 成员 crate（governance/migration）注册的敏感写路由 / `#[ts(export)]` 类型永久逃过采集面。b247 已把 iflet/metrics/placeholder 接到 `workspace_prod_rust_files` 单源，这两把是"修一处同源未同步"。 | 两把改接 `prod_face.workspace_prod_rust_files` 单源（含逐成员 fail-closed），保留既有载体存在性检查。两把本体+selftest 全绿（敏感端点全有档位、ts 声明/实出/入库 86 对齐）。 | P2（潜伏假绿） |
| G3 | `md_fence.fenced_lines`（mdtable/heading 共享单源）闭合围栏判定只比字符+长度，不约束尾随内容 ⇒ 代码块内 ` ```rust `/`~~~ text` 等内容行被当闭合符，造成表格行分类反转（假红+假绿）。 | `FENCE_RE` 增捕获尾随、闭合追加 `not rest.strip()`；selftest 7→9 条含双向夹具。变异实证（去尾随检查）红、恢复绿；下游 mdtable/heading 本体全绿。 | P2（潜在） |
| O1 | 起点门禁 `linkaudit FAIL`：基线 routes=443，当前 444——b278 新增 `/ready` 端点未刷新基线（b278 收尾遗漏）。 | `node scripts/verify/link-audit.mjs --baseline` 刷新到 444，复验 PASS。 | P2（预先问题） |
| O2 | 变化面门禁 `recover FAIL`：b276 台账用 `deploy/helm/.../configmap-nginx.yaml` 省略号缩写被当字面悬挂路径判未定性（起点 18 把不含 recover 故未暴露）。 | `recovery_gap_allow.json` 补定性登记（与 `stepby-axum/src/x.rs` 路径形状样例同族，不建文件）。复验未定性 0。 | P2（预先问题） |

## 2. 同类横向检索（四维度铁律）

- **F1 族**（乐观回滚判活）：
  - ① 同一判据副本：全仓"乐观更新+catch 回滚"点——`notice.ts` 两处（已修）、`notification.ts:188`（原生通知构造失败只 console.warn，无状态回滚，不同族）、`permission.ts:117`（上抛异常，无乐观回滚，不同族）。无遗漏。
  - ② 同一入口：`markNoticeRead*` 生产调用仅 notice.ts 两处，全覆盖；`clearAll` 唯一调用方 `user.ts:293`（登出）。
  - ③ 无 UI 渲染分支副本。④ `sessionEpoch` 判活模式源于 b272 `refreshTopNotices`，本次两处复用同一字段，不新增第二套代次。
- **B1 族**（批量授权幂等）：
  - ① 同一判据副本：全仓 `on_conflict_do_nothing_on` 先例 `sys_notice_read`（单条 + 批量两处），本次第三处采用同口径；`sys_user_role` 的 `insert_many_conn`/`upsert_admin_grants_conn` 另有调用方与语义（事务内、source 抢占），非本条假 500 断面，未动。
  - ② 同一入口：`sys_user_role_repo.insert_many` 唯一调用方是 `select_all_auth_users`（已覆盖）；`insert_many_conn` 调用方（oauth/tenant/role）走独立方法，不共享本次改动。
  - ③ 无 UI。④ 改的是唯一调用方的仓储方法，无其它调用点受影响。
- **D1/D2 族**（shell 顺序与口令）：
  - ① 同一判据副本：全仓口令进 argv 检索 0 残留；`compose_stop_backend` 后紧跟 `compose_up_backend` 的模式仅 rollback 一处（已修）。
  - ② 同一入口：`--db-restore` 唯一分支；preflight 口令注入点两处（Redis/MySQL）全修。
  - ③ 无 UI。④ `REDISCLI_AUTH`/`MYSQL_PWD` 为同仓既有纪律，非新增机制。
- **G1/G2/G3 族**（门禁判据/采集面/共享单源）：
  - ① 同一判据副本：workspace 采集硬编码 src 的门禁逐把甄别——sensitive_route/ts_export 本轮修；iflet/metrics/placeholder 已接单源（grep 命中 import）；pgscan 的 ROOTS 在 b257 已改为 Cargo.toml 派生；db_state_audit/n_ref_check 语义不同（DB 状态对账 / 前后端引用计数）。无遗漏。
  - ② 同一入口：md_fence 是 mdtable/heading 共享单源，两把下游本体复验全绿；view_reachability 分母与 getRouters retain 四条件一一对齐。
  - ③ 无 UI。④ `workspace_prod_rust_files` 已由 iflet/rusthyg/placeholder 三把验证可证伪，本轮两把新调用方接入，不重复建设成员夹具。

## 3. 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py`（18 把） | 17 PASS / FAIL 1（linkaudit 基线漂移，本轮修）；日志 `_b279_baseline.log` |
| notice 判活 | `vitest run notice.test.ts` | 20 passed；变异实证 2 条红→恢复绿 |
| 前端相关 | `vitest run notice+notification+websocket` | 67 passed；vue-tsc 0；eslint 0；prettier 全合规 |
| 批量授权幂等 | `cargo test --lib insert_many_is_idempotent_on_composite_pk_conflict` | 1 passed；变异实证红→恢复绿 |
| 后端整体 | `cargo fmt --check` / `cargo clippy --workspace --all-targets -D warnings` | FMT=0 / CLIPPY=0 |
| shell | `bash -n rollback.sh` / `preflight-check.sh --selftest` | 语法 OK / 49 条双向全过；preflight 认证形状变异红→恢复绿 |
| 门禁夹具 | viewreach selftest / sensitive selftest / ts_export selftest / md_fence selftest | 全部 SYNTH_OK；viewreach+md_fence 变异实证红→恢复绿 |
| 变化面门禁 | `run-gates.py --only {linkaudit,viewreach,sensit,tsexport,mdtable,heading,recover,...}` | 23 PASS / UNRUN 1（docdelta 提交后口径）；日志 `_b279_changed_gates.log` |

## 4. 排除方向（确无问题、无需修）

- **后端日期溢出**（AL 深审候选）：`parse_query_end` 的 `base + 1s` 在 chrono 最大时刻溢出 panic，28 处生产调用；但需用户构造接近 ±262143 年的极端日期、且本地→UTC 转换先失败返回 400，触发条件窄、panic 被 axum 隔离为 500 不崩进程。挂账附修法 `checked_add_signed`，本轮不扩大改动面。
- **后端字典缓存回填竞态 / 删除权限事务外**（b256 深审未采纳候选）：竞态窗口型，前者需延迟双删或版本 fencing、后者需窄并发提权时序；均为设计权衡/低危，挂账。
- **部署日志清理 / LASTSAVE 秒级**（b256 深审未采纳候选）：日志只轮转不清理需新增定时清理（改动大）；LASTSAVE 秒级严格递增在小库同秒 BGSAVE 误判超时——两者附方案挂账。
- **门禁路其余 6 焦点**（幽灵豁免/计数对账/selftest 恒真/fail-closed/采集漂移/CI 一致）：深审逐条回码 0 立项，计数 119 与 AGENTS/TESTING 同步到位。

## 5. 验证终值

- 变化面：前端 67 + notice 20 + 后端幂等测试 + 各门禁 selftest + 变异实证 5 处（notice/B1/preflight/G1/G3）全绿；clippy/fmt/vue-tsc/eslint/prettier/eol 全绿。
- 变化面门禁：23 PASS / UNRUN 1（docdelta 提交后口径）。
- 全量断面：仍 b267（触发点 b280，本轮变化面轮不跑全量）。

## 6. 悬挂提交处理

- 起点与终点均以 `dangling_audit.py` 审计：22 枚已登记、无新增；未发现需合并的独有内容悬挂。
- 本轮 axum/vue 提交可能触发 husky lint-staged WIP；按 b86 §12 树哈希尺核对，无独有内容则双父包装归档并更新基线。

## 7. 提交

- 提交序：stepby-axum（B1 `e97dd58`）→ stepby-vue（F1/F2 `07847ab`，husky WIP `3b9fe36` 树哈希尺确认无独有内容、双父包装归档）→ 根仓（`e300da9`：D1/D2/G1/G2/G3/O1/O2 + CHANGELOG + 台账 + 悬挂基线 + 两个 gitlink）。提交后复验关键门禁与悬挂审计。
- **终态三仓哈希**：stepby-axum `e97dd58` / stepby-vue `07847ab` / 根仓主提交 `e300da9`（本台账在随后的 docs 回填提交中记录自身哈希）。
