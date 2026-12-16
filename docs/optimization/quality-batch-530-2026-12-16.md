# 质量批次 b530 — 异步释放守卫取消安全（HeldLock / IdempotencySlot / JobLockGuard / WS 连接计数）

- 日期：2026-12-16
- 起点：根 `c608add296a35a16d8aacb9a88a40517bf4d3bd5` / 前端 `2cd70e949952344aa11cb13ecb1b4e8f45a3b9dc` / 后端 `9a881ee38d044f4a18d0aaf88e64f8e7eeb08031`（三仓 clean）
- 性质：四类异步 RAII 守卫在释放 await 前提前解除 Drop 兜底，future 在该 await 上被取消（客户端断开、外层 120s 止损层、进程收尾）时清理动作丢失，造成分布式锁空等 TTL、幂等槽位挂死 24h、WS 连接计数长期虚高（P1/P2 可靠性 / 取消安全）

## 1. 扫描取证

本轮先复扫后端 `common` 与前端 `utils`/`composables` 的大量纯逻辑工具（配置策略、软删、脱敏、加密值、断路器、上传分片、校验/缓存/导出/持久化等），随后沿「异步资源守卫 + Drop 兜底 + await 顺序」链路深入 `common`、`scheduler`、`handler` 与 `middleware`：

| 扫描面 | 结果 | 判定 |
| ---------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 后端 `common/held_lock.rs::HeldLock::release` | 先执行 `self.armed = false` 再等待 CAS `ops.release(..).await`；若外层请求 future 恰好在该 await 上被丢弃，Drop 看到 `armed == false` 直接跳过，后台补发释放不会发生 | 确认真实缺陷（P1，取消安全）：锁一直持有到 TTL（本仓恢复 / IP 库更新 / 防篡改链为 600s），期间合法请求持续收到「正在进行」 |
| 后端 `common/idempotency_slot.rs::IdempotencySlot::release`（含 `HeldKeyLease` 别名） | 同样先 `self.armed = false` 再 `ops.delete(..).await`；取消窗口里 Drop 不再删槽位 | 确认真实缺陷（P1，取消安全）：失败响应本应允许同 `Idempotency-Key` 重试，槽位却挂满 24h TTL，期间重试恒 409；写路径互斥闸也复用该原语 |
| 后端 `scheduler/mod.rs::JobLockGuard::finish` | 先 `self.armed = false` 再 `store.lock_release(..).await`；此时续期任务已 abort，取消后守卫已 disarm，锁不再续期也不释放，只能等 TTL（90s） | 确认真实缺陷（P1/P2，取消安全）：手动/定时任务收尾阶段被取消会让同一任务在 TTL 窗口内被误判为仍被持有 |
| 后端 `handler/ws_handler.rs` 关闭与超限回滚 | 正常关闭先 `conn_guard.disarm()` 再直接 `decr_ws_conn_count(..).await`；握手超限也直接 `decr_ws_conn_count(..).await`。两处 await 被取消都会漏减（正常关闭还同时解除守卫），计数虚高到 24h TTL | 确认真实缺陷（P2，取消安全）：在线连接数长期偏高，极端情况把单用户计数卡在超限值并阻断后续建连 |
| 后端 `common/background.rs::spawn_tracked` | 复核超时、panic 隔离、指标与 JoinHandle 语义；补充「等待方 JoinHandle await 被取消后，已 spawn 任务仍继续执行」行为测试 | 未发现缺陷；作为 WS 计数递减取消安全方案的语义依据 |
| 后端 `common` 其余模块（config_policy、features、soft_delete_policy、soft_delete_time、egress_audit、token_binding、text_limit、batch_ids、sort、page、pwd_policy、query_norm、http_status、write_guard、outbound_error_body、dashboard_outcome、store_outcome、breaker、encrypted_value、http_download、upload_chunk 等） | 逐项复核边界、拒绝路径、幂等与测试；`upload_chunk` 生产体完整通读 | 未发现新的确定缺陷，不改动 |
| 前端 `utils` 与 `composables`（validate、formValidate、clone、dict、deptTree、menuQuery、apiCache、sortDirection、timeouts、progress、patUtils、clipboard、avatarFallback、ipCredentialState、sessionExpiry、traceId、requestAbort、uploadAbort、uploadRequest、queryUrl、csv、paging、saveBlob、saveHttpBlob、blobRequest、blobError、retryAfter、passwordRule、fieldLimits、cronPreview、websocket、crossTab、userPrefs、tableColumnPersist、layoutSnapshot、latestRequest、useSessionTimeout、useAutoRefresh、useVisiblePolling、useUploadAbort、useRowActionGuard、useUnsavedGuard、useUnsavedChangesGuard、useDialogDirtyGuard、useNetworkStatus、useSearchPersistence、useColumnPreferences、useVisibilityPause、useCrudTable、queryUrlAuthority、useExport、useRecentViews、useMenuFavorites、useFaviconBadge、useRetryAfterLock、useTableColumns 等） | 与后端分页、校验、脱敏、持久化、导出、轮询口径交叉复核 | 未发现新的确定缺陷；本轮前端零改动 |

## 2. 缺陷取证

- 共同机制：这些守卫都依赖「`armed == true` 时 Drop 派生后台清理」保护 future 取消。但 `release()`/`finish()` 自身是 async 函数，`await` 点就是取消点；旧写法把 `armed = false` 放在 `await` 之前，一旦请求 future 在等待共享态（Redis/SQLite 往返）时被丢弃，Drop 误以为清理责任已经交出去，实际清理却未完成。
- `HeldLock::release`：取消发生在 CAS await 时，锁键仍保留 TTL 600s；后续恢复 / IP 库更新 / 操作日志链与调度器共享锁请求都会在 600s 内被拒绝，业务链路出现「没有任务在跑但一直说正在进行」。
- `IdempotencySlot::release`：失败响应本意是释放槽位让客户端重试；取消发生在 DEL await 时，槽位保留到 24h TTL，同 key 重试始终 409，客户端只能等待或换 key，破坏幂等键的可重试承诺；`common::write_guard` 复用的 `HeldKeyLease` 同受影响。
- `JobLockGuard::finish`：进入 finish 前已经 `renew_handle.take().abort()`，续期停止；若 CAS await 被取消且提前 disarm，锁既不续期也不再释放，只能等 90s TTL，期间同任务被其他实例误判并发而跳过。
- WS 连接计数：`sync` 关闭路径先 disarm 再直接 await DECR；取消正好命中该 await 时，既无 Drop 兜底也无已派发任务，计数永久多 1。握手超限回滚也直接 await DECR，取消会让该用户计数卡在超限值直到 24h TTL，后续建连全部 429。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ---------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 守卫释放保持先 disarm 再 await，靠外层减少取消 | 不改变 await 顺序，仅约定调用方不取消 | 不采用：axum 连接断开、120s 止损层与运行时收尾都可能丢弃任意 await 点上的 future，无法靠约定保证 |
| B. 守卫改为先 await 完成，再 disarm（采用） | `HeldLock` / `IdempotencySlot` / `JobLockGuard` 均把 disarm 移到清理 await 返回之后；取消期间 armed 保持为真，由 Drop 派生同参数后台清理 | **采用**：CAS 释放带 fencing token、DEL 本身幂等，显式路径与 Drop 补发可安全共存；失败响应仍能记录告警并在完成后 disarm，不改变既有成功/失败语义 |
| C. 删除显式释放，完全依赖 Drop | 业务结束直接离开作用域由 Drop spawn 清理 | 不采用：无法等待释放完成再返回响应，也无法在显式路径输出失败告警；改变既有同步语义 |
| D. 用 `tokio::select!` 在 release 内部做超时兜底 | 只保护超时取消 | 不采用：外层 future 被 drop 是整条栈取消，不经过 select 分支；仍需要 Drop 兜底 |
| E. WS 连接计数采用「先 await 再 disarm」 | 与锁/槽位同样交换顺序 | 不采用：DECR 不是带 token 的幂等 CAS，若第一次 DECR 已到达 Redis 但响应被取消，Drop 再减一次会造成重复递减，误伤同用户其他在线连接 |
| F. WS 连接计数改为独立任务执行并等待句柄（采用） | `spawn_decr_ws_conn_count` 统一派生受守卫任务（5s 预算 + panic 隔离 + 指标）；正常关闭、超限回滚、Drop 都走同一入口；同步先派发再 await JoinHandle | **采用**：任务一经 spawn 即独立于调用方 future，外层取消只 detach JoinHandle 不取消任务，恰好递减一次；正常路径仍等待完成，超限回滚不丢失，Drop 仍兜底未进入关闭流程的连接 |

## 4. 落地

### F1 `HeldLock::release` 改为 await 后 disarm（`common/held_lock.rs`）

- `release()` 保存清理结果，等 `ops.release(&self.handle).await` 返回后再执行 `self.armed = false`；失败告警路径不变。
- 新增取消行为测试：`BlockingOnceOps` 第一次 release 停在 never-ready future，`timeout` 取消后断言守卫仍 `is_armed()`，drop 后 Drop 补发第二次 CAS 经 `Notify` 确认，调用计数为 2。
- 新增测试后既有 6 项 held_lock 测试全部通过（含失败不重试、显式释放 disarm、Drop 路径、重复释放幂等）。

### F2 `IdempotencySlot::release` 改为 await 后 disarm（`common/idempotency_slot.rs`）

- `release()` 等 `ops.delete(&self.key).await` 返回后再 disarm；`keep()` 与失败告警语义不变。
- 新增取消行为测试：第一次删除停在 never-ready future，取消后断言 `is_armed()` 为真，drop 触发 Drop 删除并计数为 2。
- 既有 6 项 idempotency_slot 测试全部通过，`HeldKeyLease` 别名同步受益。

### F3 `JobLockGuard::finish` 改为 await 后 disarm（`scheduler/mod.rs`）

- `finish()` 先 abort 续期任务，再保存 `store.lock_release` 的 await 结果，完成后才 disarm；失败告警不变。
- 新增形状锁测试 `job_lock_guard_finish_disarms_only_after_release_await`：在生产码 `impl JobLockGuard` 块内断言 `lock_release(&self.handle).await` 位于 `self.armed = false` 之前，避免同族顺序回潮；既有 finish 释放与 Drop 释放两项 LocalStore 行为测试保持通过。

### F4 WS 连接计数递减取消安全（`handler/ws_handler.rs`）

- 新增 `spawn_decr_ws_conn_count(state, user_id)`：统一经 `background::spawn_tracked` 派发 `ws_conn_decr`（预算 `LIGHT_DB_BUDGET`、指标 `MetricsRegistry::global()`、内部调用 `decr_ws_conn_count`）。
- `WsConnGuard` 以 `finish().await` 取代旧 `disarm()` + 手工 await：先同步 `armed = false` 并 spawn 任务，再等待 JoinHandle；Drop 仍对未进入 finish 的连接派发同一任务。
- 握手超限回滚改走同一 helper 并 await 句柄，取消不再丢回滚。
- 新增形状锁测试 `ws_conn_cleanup_is_cancellation_safe`：断言 `handle_ws` 调用 `conn_guard.finish().await`、不得出现 `conn_guard.disarm()`、握手函数含独立任务回滚调用，且 `finish` 中先派发再 await。

### F5 `background` 取消语义测试与判据口径

- `common/background.rs` 新增 `spawned_task_survives_dropped_joiner`：等待方 1ms 超时丢弃 JoinHandle 后，30ms 后置位的任务仍执行到完成，证明 detach 不会取消已 spawn 任务。
- 后端变化面与影响面 **8 组 66 tests passed**：held_lock 6、idempotency_slot 6、background 6、ws_handler 17、scheduler job_lock_guard 3、write_guard 12、middleware idempotency 11、scheduler execute_with_logging 5。
- `cargo fmt -- --check`、`cargo check --lib`、`cargo clippy --lib -- -D warnings` 全部 PASS 且零 warning；本轮前端零改动；只测变化面与影响面，全量测试按每十轮一次约定未跑。

## 5. 验证

| 命令 | 结果 |
| ------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo check --lib` | PASS |
| 后端 `cargo clippy --lib -- -D warnings` | PASS；0 warning / 0 error |
| 后端 `cargo test --lib common::held_lock::tests` | **6 tests passed** |
| 后端 `cargo test --lib common::idempotency_slot::tests` | **6 tests passed** |
| 后端 `cargo test --lib common::background::tests` | **6 tests passed** |
| 后端 `cargo test --lib handler::ws_handler::tests` | **17 tests passed** |
| 后端 `cargo test --lib scheduler::tests::job_lock_guard` 与 `scheduler::tests::test_job_lock_guard` | **1 + 2 tests passed** |
| 后端 `cargo test --lib common::write_guard::tests` | **12 tests passed** |
| 后端 `cargo test --lib middleware::idempotency::tests` | **11 tests passed** |
| 后端 `cargo test --lib scheduler::tests::test_execute_with_logging` | **5 tests passed** |
| 后端测试日志 `_b530_*.log` | 均为 PASS，未见 warning 或 error |
| 前端 | 本轮零改动，未运行前端测试 |
| 文档门禁 | 写文档后执行 `python scripts\\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 守卫提前 disarm | `self.armed = false`、`armed = false`、`disarm()` 全后端检索 | 生产码命中集中在 `held_lock`、`idempotency_slot`、`scheduler::JobLockGuard`、`scheduler::ExecutingFlagGuard`、`ws_handler::WsConnGuard`。前三个已在 await 前 disarm，全部修复；`ExecutingFlagGuard::disarm` 是同步从内存 map 移除，其后无依赖守卫的 await，安全；WS 已改为独立任务派发后等待句柄。 |
| Drop 中异步清理 | `impl Drop for` 全后端 13 处命中 | `WsConnGuard` 与 `WsUserChannelGuard`（同步注销注册表）、`ExecutingFlagGuard`（同步移除）、`JobLockGuard`、`ClusterLock`、`HeldLock`/`IdempotencySlot`（泛型守卫）、`InferencePermit`、`SyncLocaleGuard`、`OutboundGuard`、`TempPlainFileGuard` 等逐项复核；`ClusterLock` 显式释放后 Drop 仍补发同 token CAS 属幂等冗余，无取消泄漏。 |
| `HeldLock` 全部直接调用面 | `HeldLock::new` 全后端检索 | 覆盖 `common/write_guard.rs`、`scheduler/mod.rs` IP 更新锁、`handler/sys_backup_handler.rs`、`handler/ip_location_handler.rs`、`service/sys_oper_log_service.rs` 防篡改链/租约等；均经共享 `release()` 修复，`write_guard` 12 tests 与 `sys_oper_log` 相关既有用例口径不变。 |
| 幂等槽全部直接调用面 | `IdempotencySlot::new`、`HeldKeyLease` 检索 | 中间件 `middleware/idempotency.rs` 与 `common/write_guard.rs` 共用本原语；11 项中间件测试与 12 项 write_guard 测试全部通过。 |
| 调度器锁守卫 | `JobLockGuard`、`lock_release`、`execute_with_logging` 检索 | `JobLockGuard` 只在 `execute_with_logging` 构造；finish 顺序已修复并加形状锁，execute_with_logging 5 项集成式测试通过。 |
| WS 计数入口 | `incr_ws_conn_count`、`decr_ws_conn_count`、`spawn_decr_ws_conn_count` 检索 | INCR 后仅超限回滚与正常关闭/Drop 两处递减，三处入口现已统一到 `spawn_decr_ws_conn_count`；`ws_handler` 17 tests 覆盖原有广播三态、定向队列、租户边界、写超时与新增取消安全形状锁。 |
| 前端同类风险 | 前端 async 守卫/Drop 兜底模式与持久化工具复核 | 前端无 Rust 式 Drop 取消守卫；上传/请求中止、轮询可见性暂停、未保存守卫、表格列与用户偏好持久化等复核未发现新的确定缺陷。 |

## 7. 已知边界

- `HeldLock` / `IdempotencySlot` / `JobLockGuard` 的修复依赖清理动作幂等：取消发生在 await 中途时，第一次请求可能已到达服务端并生效，随后 Drop 补发的第二次 CAS 释放或 DEL 是幂等的（CAS 凭 fencing token 不会误删后继锁，DEL 重复删除无副作用）。
- 取消后清理由 Drop 在运行时内派生后台任务完成；若进程正在收尾且运行时已关闭，Drop 不 spawn，锁/槽位/计数仍由既有 TTL 兜底，这是原守卫已声明的边界。
- WS 计数改走 `spawn_tracked` 后，正常关闭路径仍然等待递减任务完成再返回；该任务带 `LIGHT_DB_BUDGET`（5s）预算，超时或失败会按既有后台任务范式留痕并计入 `bg:ws_conn_decr` 指标，不再无限阻塞关闭流程。
- 本轮未对 `ClusterLock` 做改动：其显式释放与 Drop 均发 CAS 释放，本就对取消安全，重复释放是幂等冗余。
- 按约定本轮不跑全量测试；前端 Windows 整仓 `npm run typecheck` 已知易 OOM，本轮前端零改动未执行。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`76f98cadc4d4b78f37272a37b88c976b720f0ef2` `fix(backend,b530): preserve guard cleanup across cancelled release awaits`（5 文件，+264/−20）；后端树 `342f9c382e412c6ae47988b7a69fd0a43fc6ee87`。
- 前端代码提交：本轮零改动，仍为 `2cd70e949952344aa11cb13ebc1b4e8f45a3b9dc`。
- 根仓文档首次提交：`7c03f54617253c50de394d7229bb9b144c2ee36c` `fix(b530): preserve async guard cleanup across cancelled release awaits`（本台账 + `CHANGELOG.md` + 后端子模块指针，3 文件 +145/−1，树 `e50d150d7dcf93a1882d9f857b4a6c3726d68cb5`）；本条实测值与悬挂基线回填后再做一次根仓文档提交。
- 文档门禁：写文档后首跑 `python scripts\\run-gates.py --only doc` **7 把全 PASS**（docgate 103.0s、dupdoc 0.9s、docdeltasynth 7.3s、docdelta 0.4s、metricsdoc 0.4s、docnumsynth 1.3s、docnum 0.2s，共 114s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段与基线后复跑仍 **7/7 PASS** 且 11 把守卫全部 **EXIT=0**。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **18/2721** 个扫描文件（AST 缓存 0/55），重建 **45097 nodes / 94415 edges / 1714 communities**（b529 为 45064 / 94460 / 1666）；422 个已保存标签，1714 个社区按 hub 重命名 290 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **50,124,145 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：首次审计发现 1 枚新增不可达提交 `6b7cb405515d0fc83caa2b2040aa01aaf877f865`（后端 amend 前旧提交，基于 b529 后端 `9a881ee`，树 `b8e393b1`）；核对 `git diff 6b7cb40 76f98ca` 仅 `src/scheduler/mod.rs` 新增 26 行 JobLockGuard finish 顺序形状锁，生产代码逐项一致、无独有内容缺失，新提交 `76f98ca` 为其超集。以旧归档 tip `2373e451` 与该枚为父生成归档包装 `944129c8b210cc766d03d4f13e9823454000a00c`（tree=new HEAD 树），前移后端 `refs/archive/lint-staged-backups` 并逐枚 `merge-base --is-ancestor` 验证可达；基线 `dispositions` 补入该枚证据后运行 `python scripts\\dangling_audit.py --update-baseline`，前端归档段仍登记 347 枚；终态只读审计：根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**，无新增不可达提交，审计绿灯。

## 9. 文件清单

- 修改：`stepby-axum/src/common/background.rs`
- 修改：`stepby-axum/src/common/held_lock.rs`
- 修改：`stepby-axum/src/common/idempotency_slot.rs`
- 修改：`stepby-axum/src/handler/ws_handler.rs`
- 修改：`stepby-axum/src/scheduler/mod.rs`
- 新增：`docs/optimization/quality-batch-530-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（登记 b530 amend 孤儿 `6b7cb40` 处置证据）