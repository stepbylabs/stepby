# 质量批次 b552 — 后端原子写入异步非阻塞与口令天数饱和、前端通知并发回滚与监控边界

- 日期：2026-12-16
- 起点：根 `ad4588a7d32c8076594437ec90147072ace77533` / 后端 `fc430503d5297e41a3eb7946ae64fd6755268eaa` / 前端 `ce3e82c5fe9ca9e19cf1daf590f628226e5bab34`（三仓 clean，b551 终态）
- 性质：后端异步私有落盘在 Windows 退回同步阻塞且并发 rename 无异步重试；口令过期天数乘法可溢出绕过判据；前端通知 store 在刷新落地与乐观回滚交错、批量去重、换号后补刷等处存在状态污染；标签页更新未持久化且不同步 iframe 副本；错误监控资源去重表可无界增长，快照可被外部就地修改，transport 同步抛错会中断主错误链。P2 可靠性/一致性/安全/UX

## 1. 扫描取证

本轮继续扫描后端 `common` 与备份链路、前端 `store/modules` 与 `utils` 错误监控链路的共享能力，重点核对异步 IO 边界、算术溢出、并发回滚与监控资源上界：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/common/atomic_write.rs` | `write_atomic_private_async` 在 `cfg(not(unix))`（Windows）直接调用同步 `write_atomic_sync(path, bytes, false)`，把备份加密产物和恢复临时明文的写盘与 `fsync` 跑在 tokio worker 线程上；Windows 并发 rename 的 `ACCESS_DENIED`/`SHARING_VIOLATION` 瞬时竞争也没有异步重试 | 确认真实缺陷（P2 可靠性：异步入口阻塞 runtime，并发替换丢失瞬时重试） |
| `stepby-axum/src/common/pwd_policy.rs` | `password_expired` 用 `days * SECONDS_PER_DAY` 计算阈值秒数，公开判据传入 `i64::MAX` 等极大天数会在 debug panic、release 回绕成负数误判 | 确认真实缺陷（P2 可靠性/安全：算术溢出） |
| `stepby-vue/src/store/modules/notice.ts` | `refreshTopNotices` 的 `finally` 在 `alive()` 之外执行 `loading = false`，旧会话在途刷新收尾会熄灭新会话的 loading；`markRead`/`markBatchRead` 的失败回滚只判会话代次，不判期间是否有新的服务端刷新落地，旧快照会覆盖新数据；`markBatchRead` 不去重导致重复 ID 多扣未读与重复发接口；`markAllUnreadRead` 在换号后仍调用 `refreshTopNotices` | 确认真实缺陷（P2 一致性/隐私：跨会话与并发回滚污染） |
| `stepby-vue/src/store/modules/tagsView.ts` | `updateVisitedView` 只 `Object.assign` 内存中的 `visitedViews`，不调用 `saveVisitedViews`，刷新或重启后恢复旧 fullPath/query/meta；同名 iframe 条目也不更新 | 确认真实缺陷（P2 一致性：持久化与内存分叉） |
| `stepby-vue/src/utils/frontendErrorReporter.ts` | `shouldReportAsset` 只在 `reportedAssets.size > 500` 时删除过期项，同一小时内超过 500 个不同资源时表仍无界增长 | 确认真实缺陷（P2 可靠性：内存无界增长） |
| `stepby-vue/src/utils/errorHub.ts` | `issues` getter 直接返回内部数组，`subscribe` 初始回调和 `emit` 向多个订阅者传同一个数组引用，外部或某个订阅方就地修改会污染内部记录并影响其他订阅者 | 确认真实缺陷（P2 可靠性：监控快照隔离缺失） |
| `stepby-vue/src/utils/errorReporter.ts` | `this.transport?.(err, context)` 未包裹 `try/catch`，transport 同步抛错会中断主错误处理且跳过 `errorHub.record` | 确认真实缺陷（P2 可靠性：错误上报链路自毁） |
| 已核查未定案的相邻候选 | 后端 `common/upload.rs`、`storage/local.rs`、`service/sys_backup_service.rs` 的原子写调用点与同步/异步选择；`common/pwd_policy.rs` 其它判据调用点；前端 `layout/components/HeaderNotice/index.vue`、`views/system/notice-center/index.vue`、`store/modules/notification.ts`、`utils/dict.ts`、`utils/progress.ts`、`utils/apiCache.ts`、`utils/errorReporter.test.ts` 相邻上报链路 | 调用点与同族实现已一并核对；未发现需要额外改动的同族缺陷 |

## 2. 缺陷取证

- Windows 异步私有写退化：`sys_backup_service.rs` 在 async 上下文中调用 `write_atomic_private_async(&tmp_path, &encrypted)` 与恢复临时明文写入；Windows 分支原样落入 `write_atomic_sync`，备份产物写盘与 `fsync` 占住 tokio worker。并发覆盖同一目标时，`MoveFileEx(REPLACE_EXISTING)` 的瞬时 `ERROR_ACCESS_DENIED(5)`/`ERROR_SHARING_VIOLATION(32)` 在异步路径没有像同步路径那样的有界重试。
- 口令天数溢出：`password_expired(now, pwd_update_time, days)` 对 `Some(long_ago)` 与 `i64::MAX` 计算 `days * 86400`，debug 直接 panic，release 回绕为负值使本应到期的口令被判未过期。
- 通知 store 并发与回滚：刷新成功落地的 `topNotices/unreadCount/readIds` 与乐观已读的失败回滚之间存在 stale rollback；批量已读传入重复 ID 时 `unreadIds.length` 与接口参数都重复计数；`markBatchRead` 失败整表覆盖会吞掉在途期间其他公告的已读；旧会话刷新 finally 清掉新会话 loading；换号后旧 `markAllUnreadRead` 返回时仍触发新一轮刷新。
- 标签页持久化错位：`updateVisitedView` 只改内存，`cache.local.setJSON` 中的恢复数据仍是旧 fullPath/query/meta；iframe 视图按 key 匹配的另一份条目也未同步。
- 资源错误去重表上界：`shouldReportAsset` 的清理循环只删除 `now - ts >= 1h` 的过期项，短时间大量不同资源注入时 `Map` 突破 500 且不会淘汰最旧项。
- 监控快照隔离：`issues` getter 返回内部数组引用，`notify(cb, this.items)` 在初始订阅与 emit 时把同一数组交给每个订阅者；任一订阅方排序/清空/改写对象会直接影响内部 `items` 与其他订阅方。
- transport 异常隔离：`errorReporter.report` 先调用 transport，同步抛错时不进入 `errorHub.record`，全局错误处理再次抛出。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 异步私有写在 Windows 包一层 `spawn_blocking` | 把 `write_atomic_sync` 放进阻塞池执行 | 不采用：仍走同步编排、没有异步 rename 重试，且大文件备份与恢复调用点多一次线程切换 |
| B. 全平台统一改用 tokio 原语并保留有界 rename 重试（采用） | `write_atomic_private_async` 使用 `tokio::fs::OpenOptions`（Unix 保留 `mode(0o600)`）、`write_all`、`sync_all`、`tokio::fs::rename`；复用 `RENAME_RETRY_LIMIT=64` 与 `is_transient_rename_conflict`，通过 `tokio::time::sleep(1ms)` 让出执行权；失败清理 `.tmp`，临时名分配 64 次重试 | **采用**：跨平台行为一致，Windows 并发替换与 Unix 私有权限都保留，worker 不被同步 IO 阻塞 |
| C. 口令过期乘法改为 `saturating_mul`（采用） | `days.saturating_mul(SECONDS_PER_DAY)` 后比较 | **采用**：极大天数饱和为 `i64::MAX` 秒阈值，不 panic 且不误判过期；负值与 0 的既有语义不变 |
| D. 通知 store 仅加全局锁或禁止并发操作 | 串行化全部通知请求 | 不采用：会阻塞用户操作、改变接口时序，且无法解决旧响应回写新会话 |
| E. 通知 store 增加 `stateVersion` 与作用域回滚（采用） | 每次刷新成功落地与 `clearAll` 递增 `stateVersion`；`markRead`/`markBatchRead` 失败仅在 `sessionEpoch` 与 `stateVersion` 都未变时回滚；批量先 `Set` 去重并记录受影响条目快照；`markAllUnreadRead` 记录 epoch 并在换号后跳过刷新；`refreshTopNotices` 的 `finally` 收尾移入 `alive()` | **采用**：保留乐观更新体验与 Promise 契约，并发刷新落地后不被旧回滚覆盖，跨账号隔离彻底 |
| F. 标签页更新在调用点逐个保存 | 在每个调用 `updateVisitedView` 的页面手工调用持久化 | 不采用：容易漏调用，无法覆盖 iframe 副本 |
| G. `updateVisitedView` 内同步持久化与 iframe 副本（采用） | 更新 `visitedViews` 后调用 `saveVisitedViews`，并按 `viewKey` 同步更新 `iframeViews` 对应条目 | **采用**：单一入口保证内存与持久化一致 |
| H. 资源去重表仅调大阈值 | 把 500 改成更大数值 | 不采用：仍可被短时大量不同资源打爆 |
| I. FIFO 淘汰 + 过期刷新（采用） | 新增 `MAX_REPORTED_ASSETS=500`；过期重报先 delete 再 set 刷新插入顺序；先清理过期项，仍超上限则按 `Map.keys()` 插入顺序淘汰最旧项；`reset()` 同步清空 | **采用**：内存有确定上界，常用新资源保留，测试可注入计数 |
| J. 监控快照深拷贝对象、逐订阅者独立快照（采用） | `issues` getter 返回 `cloneIssues()`，`push`/`record`/`report` 返回克隆，`subscribe` 初始回调与 `emit` 每个订阅者各自拿独立快照 | **采用**：兼容现有类型，杜绝跨订阅者与外部就地修改污染 |
| K. transport 异常在内部隔离并继续记录（采用） | `report` 用 `try/catch` 包裹 transport 调用，失败仅 `console.error` 告警，不阻断 `errorHub.record` | **采用**：错误上报通道故障不反噬主错误处理链 |

## 4. 落地

### F1 后端异步私有原子写跨平台化与口令天数饱和（`src/common/atomic_write.rs`、`src/common/pwd_policy.rs`）

- `common/atomic_write.rs`：`write_atomic_private_async` 删除 Windows 同步回落，统一使用 `tokio::fs::OpenOptions`、`AsyncWriteExt::write_all`、`sync_all`、`tokio::fs::rename`；Unix 保留 `mode(PRIVATE_FILE_MODE)`；rename 阶段与同步版共用 `RENAME_RETRY_LIMIT=64` 与 `is_transient_rename_conflict`，通过 `tokio::time::sleep(1ms)` 异步退避，目标为目录等确定性失败不重试；失败路径清理 `.tmp`，临时名分配 64 次重试。更新函数文档说明为何不采用 `spawn_blocking`。
- 新增测试：`write_atomic_private_async_concurrent_writes_are_atomic`（multi_thread 4 worker、8 任务各 8 次、128 KiB 负载，验证最终内容等于某份完整负载且无 `.tmp`）、`write_atomic_private_async_failure_cleans_temp_file`（写目录失败清理临时文件）、`async_private_write_has_no_sync_fallback_or_blocking_sleep`（静态守卫禁止异步函数体内出现 `write_atomic_sync` 与 `std::thread::sleep`，要求 `tokio::time::sleep`）；扩展现有 `write_atomic_private_async_writes_exact_bytes` 覆盖嵌套目录、覆盖短内容与无残留临时文件。
- `common/pwd_policy.rs`：`password_expired` 改为 `let threshold_seconds = days.saturating_mul(SECONDS_PER_DAY);` 并按该阈值比较；新增 `huge_days_saturates_without_overflow`（`i64::MAX` 不 panic 且不过期，`days=1` 对照组过期）。

### F2 前端通知 store 并发与跨会话一致性（`src/store/modules/notice.ts`、`src/store/modules/notice.test.ts`）

- `refreshTopNotices`：`finally` 中的 `loading = false`、`refreshPromise = null`、`refreshQueued = false` 全部移入 `if (alive())`，旧会话收尾不再熄灭新会话 loading；成功落地服务端数据后递增 `stateVersion`。
- `markRead`：记录起始 `versionAtStart` 与实际扣减量 `optimisticDelta`，失败仅在 `sessionEpoch` 与 `stateVersion` 均未变时回滚，避免期间已落地刷新被旧快照倒回。
- `markBatchRead`：先用 `Set` 去重，再过滤已读；记录受影响顶部公告的逐项旧快照 `oldTopById`；乐观扣减 `Math.min(unreadCount, unreadIds.length)`；失败仅在 epoch/version 未变时只回滚本批条目，保留并发已读/刷新结果。
- `markAllUnreadRead`：记录起始 epoch，换号或登出后请求返回时跳过 `refreshTopNotices()`，不驱动新会话刷新；`clearAll()` 同步递增 `stateVersion`。
- 测试：`notice.test.ts` 新增 4 个用例覆盖旧会话刷新收尾不得熄灭新会话 loading、乐观已读失败遇到期间刷新落地不得旧快照回滚、`markBatchRead` 去重且失败只回滚本批、换号后旧账号 `markAllUnreadRead` 完成不得刷新新会话。

### F3 前端标签页持久化同步（`src/store/modules/tagsView.ts`、`src/store/modules/tagsView.test.ts`）

- `updateVisitedView` 更新 `visitedViews` 匹配项后调用 `saveVisitedViews(this.visitedViews)`，并查找 `iframeViews` 同 key 条目执行 `Object.assign` 同步。
- 扩展 `tagsView.test.ts` 的 `updateVisitedView` 用例，断言 iframe meta 同步且 `cache.local.setJSON` 持久化新 fullPath/meta。

### F4 前端资源去重表上界与监控快照/上报隔离（`src/utils/frontendErrorReporter.ts`、`src/utils/frontendErrorReporter.test.ts`、`src/utils/errorHub.ts`、`src/utils/errorHub.test.ts`、`src/utils/errorReporter.ts`、`src/utils/errorReporter.test.ts`）

- `frontendErrorReporter.ts`：新增 `MAX_REPORTED_ASSETS=500`；`shouldReportAsset` 对过期重报先 `delete` 再 `set` 刷新插入顺序；先清理过期项，仍超上限时按 `Map.keys()` 插入顺序淘汰最旧项；`__testables` 暴露 `shouldReportAsset` 与 `reportedAssetCount`，`reset()` 清空 `reportedAssets`。
- `frontendErrorReporter.test.ts` 新增上界/淘汰/reset 用例（600 个资源后计数不超过 500、最新资源仍去重、最旧资源被淘汰可重报、reset 后清空）。
- `errorHub.ts`：新增 `cloneIssues()`，`issues` getter、`push` 返回值、`subscribe` 初始回调和 `emit` 每个订阅者均使用独立逐项克隆快照。
- `errorHub.test.ts` 扩展快照隔离用例，新增每订阅者独立快照回归。
- `errorReporter.ts`：`report` 用 `try/catch` 包裹 `this.transport?.(err, context)`，transport 同步抛错只输出 `console.error` 告警，保证 `errorHub.record` 继续执行；新增 `errorReporter.test.ts` 覆盖 transport 抛错不中断记录与正常透传。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test 'common::atomic_write::' --lib` | 11 passed，0 failed，3311 filtered out |
| 后端 `cargo test 'common::pwd_policy::' --lib` | 9 passed，0 failed，3313 filtered out（含新增溢出回归） |
| 后端 `cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings` | 均 EXIT=0，零 warning |
| 前端变化面 5 个测试文件（`errorReporter.test.ts`、`errorHub.test.ts`、`notice.test.ts`、`frontendErrorReporter.test.ts`、`tagsView.test.ts`） | 98 passed，0 failed（2 + 23 + 24 + 17 + 32） |
| 前端 `npm run typecheck`、`npm run lint`、改动 10 文件 `prettier --check` | 均 EXIT=0，ESLint 零 warning，Prettier 全部符合 |
| 前端 pre-commit lint-staged | 提交 `e9afc24` 时对 10 个暂存文件执行 `eslint --fix` 与 `prettier --write` 成功；钩子自动备份 `e916332` 已按树哈希尺归档 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 后端原子写调用点 | 后端检索 `write_atomic_private_async`、`write_atomic_private(`、`write_atomic(` | 异步入口仅 `common/atomic_write.rs` 定义，生产调用集中在 `service/sys_backup_service.rs`（加密产物与恢复临时明文）；其余生产写点 `storage/local.rs`、`common/upload.rs`、`service/sys_backup_service.rs` 走同步私有写且在阻塞上下文/既有编排内；未发现绕过原子写的新写点 |
| 后端口令过期判据 | 后端检索 `password_expired(`、`days * SECONDS_PER_DAY`、`saturating_mul(SECONDS_PER_DAY)` | 唯一算术阈值点已改饱和乘法；`must_change_pwd` 短路与 `auth_service.rs` 调用点沿用同一判据；无其它未受保护的日期秒数乘法 |
| 前端通知已读入口 | 前端检索 `markBatchRead`、`markRead(`、`markAllUnreadRead`、`notification.ts::markRead` | `notice.ts` 三条入口已统一 epoch/version 守卫；`HeaderNotice/index.vue` 与 `notice-center/index.vue` 共用 store 调用，无需重复回滚逻辑；`notification.ts` 为纯本地通知队列，无服务端乐观回滚 |
| 前端标签页持久化 | 前端检索 `saveVisitedViews`、`updateVisitedView`、`iframeViews` | `tagsView.ts` 所有变更入口均已调用 `saveVisitedViews`；`updateVisitedView` 已补齐持久化与 iframe 同步，无其它只改内存的 visited 更新旁路 |
| 前端错误监控与资源上界 | 前端检索 `reportedAssets`、`issues`、`subscribe`、`transport`、`new Map<` | 资源去重表仅在 `frontendErrorReporter.ts` 一处维护且有 500 上限；`errorHub` 所有对外列表出口均走克隆；`errorReporter` 唯一 transport 调用已隔离；相邻 `dict.ts` 等缓存有各自约束，未发现同族无界 Map |
| 异步等待与静态守卫 | 后端检索 `std::thread::sleep`、`tokio::time::sleep` 与 `async_private_write_has_no_sync_fallback_or_blocking_sleep` | 异步私有写函数内无同步阻塞调用，新增静态守卫防止回归 |

## 7. 已知边界

- `write_atomic_private_async` 的 Windows rename 竞争重试上限为 64 次、每次间隔 1ms，最坏约 64ms；持续占用目标的外部程序仍会得到最终失败并清理 `.tmp`，这是有界退让而非无限重试。
- 通知 `stateVersion` 只防止刷新落地与旧回滚互相覆盖；若刷新在乐观已读发出后落地，服务端尚未反映已读时仍需等待后续刷新/接口结果，不在本地强行重放已读。
- 资源错误去重表上限 500 为进程内去重窗口上界，超出后淘汰最旧项；被淘汰资源再次报错会重新进入上报流程，属预期行为。
- 本轮按既定节流约定只跑变化面/影响面测试，未跑全量测试；改动无数据库迁移、路由变更或新增依赖。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `ad4588a7d32c8076594437ec90147072ace77533`、后端 `fc430503d5297e41a3eb7946ae64fd6755268eaa`、前端 `ce3e82c5fe9ca9e19cf1daf590f628226e5bab34`。
- 后台与前端代码提交已完成：
  - 后端 `1119e948948dac9dd4804a6dc0e303c8663302f8` `fix(backend,b552): make async atomic writes nonblocking and saturate password expiry`（2 文件 +190/−48，树 `282ef64991121eca9cbac7fd53910caca0bebb49`）。
  - 前端 `e9afc24f9a47999f14d8d7a5b22cbc2fe262c987` `fix(frontend,b552): harden notice rollback, tab persistence and error reporting boundaries`（10 文件 +304/−32，树 `5786aa9a048d53109c78256d3b00de133433c3cc`）。
- 根仓首提交 `226a58f90ee98180b10f11ba1c398fa59d4183cd` `docs(b552): record async atomic write, notice rollback and error monitoring fixes`（5 文件 +158/−4，树 `366664ac11def2d7a881467adaec9f0bf9a84ed9`），含本台账、`CHANGELOG.md`、悬挂基线归档登记与两个子模块指针。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b552_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，174s）**；docgate 159.8s、dupdoc 1.4s、docdeltasynth 9.3s、docdelta 0.6s、metricsdoc 0.8s、docnumsynth 1.5s、docnum 0.2s 全部通过；11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）在首轮文档差异上全部 EXIT=0。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b552_docgate2.log` 确认 **7 PASS / 0 FAIL / 0 UNRUN（共 7，18s）**（docgate 5.7s、dupdoc 0.9s、docdeltasynth 8.7s、docdelta 0.5s、metricsdoc 0.5s、docnumsynth 1.4s、docnum 0.2s）；11 项手工守卫（同首次清单）在收尾差异上复跑全部 EXIT=0；收尾文档提交后核对三仓 clean 且根仓 `git ls-tree HEAD stepby-axum stepby-vue` 与子仓 HEAD 一致。
- 悬挂提交审计：前端新增 lint-staged 备份 `e9163323aba941c21e0c577753ae2bca53b9eac7`（`^{tree}` 与前端 HEAD `e9afc24^{tree}` 相同 `5786aa9a048d53109c78256d3b00de133433c3cc`，`git diff --name-only` 为空 ⇒ 无独有内容缺失）。已以旧归档 tip `64add0090b8ddabe6e0a786b86d88350f8f23d57` 与本枚为父生成归档包装 `c581b61f51460d7f997dee2a4efb38316e922005`，`refs/archive/lint-staged-backups` 前移并核对可达；基线 dispositions 已登记证据并执行 `--update-baseline`，archived 段由 364 枚增至 365 枚，只读 `dangling_audit.py` 恢复 43 枚 EXIT=0。
- graphify 已执行 `graphify update . *> _b552_graphify.log`（EXIT=0）：增量重提取 25/2746 个扫描文件，重建 45690 nodes / 95323 edges / 1690 communities（b551 为 45665 / 95271 / 1724）；保留 405 saved labels，246 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。

## 9. 文件清单

- 修改：`stepby-axum/src/common/atomic_write.rs`
- 修改：`stepby-axum/src/common/pwd_policy.rs`
- 修改：`stepby-vue/src/store/modules/notice.ts`
- 修改：`stepby-vue/src/store/modules/notice.test.ts`
- 修改：`stepby-vue/src/store/modules/tagsView.ts`
- 修改：`stepby-vue/src/store/modules/tagsView.test.ts`
- 修改：`stepby-vue/src/utils/frontendErrorReporter.ts`
- 修改：`stepby-vue/src/utils/frontendErrorReporter.test.ts`
- 修改：`stepby-vue/src/utils/errorHub.ts`
- 修改：`stepby-vue/src/utils/errorHub.test.ts`
- 修改：`stepby-vue/src/utils/errorReporter.ts`
- 新增：`stepby-vue/src/utils/errorReporter.test.ts`
- 新增：`docs/optimization/quality-batch-552-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（archived 364 → 365，新增备份 `e916332` 的逐枚证据；只读审计维持 43 枚）