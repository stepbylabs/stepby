# 质量优化台账 b332（2026-11-25）

## 1 起点与基线

- 起点：根仓 `9386c85` / axum `d122cf1` / vue `78f54f8`（b331 终态，三仓干净、gitlink 一致）。
- 本轮性质：**变化面轮**（全量断面 b327 第 100 轮，本轮第 105 轮）+ 同类副本专项横查（后端/前端两路 agent）+ 主审独立回码。
- 悬挂：23 枚全在基线，无新增。门禁数 124（`run-gates.py --count` 唯一事实源，AGENTS.md 同步）。
- 起点 10 门禁全绿、eol 合规、无残留进程。

## 2 复核方法

延续 b292 起有效的"同类副本专项横查"打法：从近轮"收口/单源/N处修复"模式为靶，全仓 grep 同一判据/入口/渲染分支的全部副本找漏网。三路产出共 4 候选，主审逐条回码坐实 3 项成立、1 项证伪（前端"上传组件双 toast"——真实组件 `FileUpload` 的 catch 是空的，无重复 toast，agent 路径 `UploadFile/index.vue` 不存在）。

一项方法论教训：**b331 CI 修复的技术归因不准**——GitHub Actions Linux 未指定 shell 时默认是 `bash -e {0}`（官方文档核实），`-e` 本就默认开启；b331 真正生效的是 `-o pipefail`（pipeline 中 curl 失败但 grep 成功时 `-e` 不触发）。据此改以"含 pipeline 断言但缺 pipefail"为判据横查全部 workflow，其它四个 `set -e` 块均无 pipeline 断言 ⇒ b331 修的是唯一 pipeline 点，无同类副本，不立项。

## 3 逐项落地与四维度横查

### P1　保留期整轮锁用非原子 check-then-act 释放 → 陈旧持锁者删掉后继者锁

**缺陷**：`scheduler/mod.rs::run_cleanup_expired_logs` 用裸 `set_nx_ex(RETENTION_RUN_LOCK_KEY, owner, ttl=3600)` + 释放前 `get` 比对 owner 再 `del`。这是**两次独立往返的非原子 check-then-act**：A 的 TTL(3600s) 过期后 B 用新 owner 抢占成功；若 B 在 A 的 `get`（读到旧 owner=自己）与 `del` 之间写入，A 的比较通过并 `del` 删掉 B 的锁 ⇒ C 再抢入，两个实例同时归档 + 写重复锚点。与 b325 修 `with_write_guard` 的是同一族（陈旧持锁者删后继者锁），而 b325 台账 §①竟把这段判为"**已手写 fencing 的正确样板**"——非原子比对被误认为等价 CAS。

**修法**：改用共享态 CAS 锁原语 `store.lock_acquire(key, ttl)`（UUID fencing token 封装进 LockHandle）+ `store.lock_release(&handle)`（Redis Lua GET+DEL / local 单语句 `WHERE token=?`，仅 token 匹配才删，幂等）。三条触发径共用本函数，单点修复全覆盖。

**判据**：形状锁 `retention_run_lock_uses_atomic_cas_not_check_then_delete` 在生产视图上钉"获取必用 lock_acquire、释放必用 lock_release、不得再有 `get(RETENTION_RUN_LOCK_KEY)` + `del(&[RETENTION_RUN_LOCK_KEY`"，并含变异实证夹具。行为测试 `retention_lock_stale_holder_release_keeps_successor_lock` 用 LocalStore 真库：A 抢锁(ttl=1) → sleep 1.2s 过期 → B 抢占 → A 陈旧 `lock_release` → 断言 B 的 `lock_renew` 成功（旧实现此处必红）。

**四维度横查**：① 同一判据：全仓 `set_nx_ex` 生产点逐一核释放形态——`sys_backup_handler::acquire_rate_lock` 是纯频率闸（无释放动作、TTL 自动放行，b325 已判定无 fencing 需求）、`ak_sign` nonce 是一次性抢占、`idempotency_slot` 语义相反（成功时保留槽位）、`oauth_sso` 一次性迁移标记；retention 是唯一"抢锁 + 比对释放"副本，已修。② 同一入口：三条触发径（定时/手动/补跑）都汇入 `run_cleanup_expired_logs`，单点覆盖。③ 渲染分支：无。④ 共享工具：`lock_acquire`/`lock_release` 是 b325 已证的 CAS 单源，全部调用方语义一致。

### P1　告警 resolve_notify_route 失败只 warn 不落库 → 静默期内永久漏通知

**缺陷**：`sys_alert_service.rs::notify` 在 `claim_fire` 已推进 `last_fired_at` 后调用 `resolve_notify_route`；若渠道/模板此刻被软删/停用（Err 臂），原实现只 `tracing::warn` + 返回 reason，**不创建任何发送记录**。下一轮评估在静默期内跳过，`retry_pending` 又无行可认领 ⇒ 那次通知永久丢失且无痕。与 b325 C-2 修的"send_resolved 前置校验 Err 零落库"逐字同族——b325 只修了 `send_resolved` 内三处前置校验，漏了这条更早的解析失败腿。

**修法**：在 `SysMsgService` 新增 `record_unresolved_failure()` 公共方法（落 status='2'、`last_error` 记原因、tenant=0 平台级、template/channel code 保留规则上配置的 ID 串作线索），alert 的 Err 臂调用它再返回；落库自身失败（存储故障）诚实 warn 留痕。错误路径复用 `ServiceError::from(DbErr)` 脱敏单源（原文只进 tracing）。

**判据**：形状锁在 `notify_targets_share_one_resolution_and_gate_the_write` 内追加"notify 生产体必须含 `record_unresolved_failure(`"；行为测试 `test_alert_unresolved_route_leaves_retriable_log`（integration_tests/monitor_alert.rs）真调落行方法并查库断言 status='2'/retry_count=0/send_time=NULL/last_error 可归因/template+channel 线索保留。两项变异实证均精确转红：retention 形状锁点名"裸 del 锁键"；alert 形状锁点名"通知链路解析失败必须先落待重试行"。

**四维度横查**：① 同一判据：claim_fire 后三条腿——no_channel（未配置，设计跳过不算故障）/ resolve Err（本次修复）/ send_resolved Err（b325 已修），现全部合规。② 同一入口：手动评估(:551)与定时评估(:533)都汇入 `evaluate_rule_detailed`，单点覆盖。③ 渲染分支：无。④ 共享工具：`record_unresolved_failure` 是新增单方调用，`send_log_repo.insert` 行为由 b325 测试保证，`ServiceError::from(DbErr)` 复用脱敏单源。

### P2　仪表盘布局全局单键在会话边界未清 → 跨账号串布局

**缺陷**：`useDashboardLayout.ts` 的 `STORAGE_KEY = 'dashboard-layout'` 是不含 uid 的全局单键，账号 A 调整卡片顺序/显隐后登出，账号 B 进入仪表盘读到 A 的布局。`clearLocalSession()` 清了 user-prefs(b326)/search-persist(b305)/apiCache/dict/录制态等，**唯独漏了本键**——b326 教训第2条明写"清理清单要按键是否含 uid 逐项对账"，但 b326 自身只清了 user-prefs，未扫全仓其它无 uid 键。

**修法**：在 `useDashboardLayout.ts` 导出 `clearDashboardLayout()`（与 STORAGE_KEY 同文件，避免键字面量漂移），`user.ts::clearLocalSession` 调用它（在 resetUserPrefs 之后）。layout ref 是 composable 内每次调用新建（非模块级 const），且 `delAllViews()` 会清空 keep-alive 名单令 dashboard 组件卸载 ⇒ 下次进入必然重新 `loadLayout()`，清 localStorage 即覆盖内存断面，无需额外 reset（与 b326 user-prefs 的模块级 const 不同）。

**判据**：`user.test.ts` 加 dashboard mock + 断言登出链调用 `clearDashboardLayout`；`useDashboardLayout.test.ts` 行为测试真写布局→clear→断言 localStorage 键消失且新实例读回默认。变异实证：删掉 user.ts 的调用后 user.test 精确转红。

**四维度横查**：① 同一判据：全仓 8 个存储键逐一判定——`language`/`layout-setting` 是全局设置（跨账号保留合理）、`tags-view-visited` 由 delAllViews 清、`user-prefs` b326 已清、`screen-lock` 签名绑 token（登出后失效且 unlockScreen 清，不同族）、`announcement-banner-dismissed` 是公告展示态（非个人偏好）、`dashboard-layout` 本次修。② 同一入口：`clearLocalSession` 被 logOut 与跨标签 session-ended 两处调用，单点覆盖。③ 渲染分支：仅 dashboard/index.vue 一处消费。④ 共享工具：clearDashboardLayout 是新增单方调用，cache.local.remove 为既有通道。

## 4 提交与终态

- 提交链：axum `a20cac6`（保留期锁 CAS + 告警落行）→ vue `0dd8843`（仪表盘布局清键）→ 根仓（CHANGELOG + 台账 + 双 gitlink）。一次写对提交信息，无 amend。
- vue lint-staged 留一枚 WIP 备份——按树哈希纪律核对并归档（dispositions 键用完整 40 位 sha）。

## 5 验证断面（变化面轮）

- **后端**：`cargo fmt --all -- --check` 干净；`cargo clippy -j 4 --lib -- -D warnings` 0 warning；`scheduler::tests::retention` 5/5；`sys_alert_service::tests` 5/5；`sys_msg_service::tests` 全绿；`integration_tests::monitor_alert` 全绿（含新增行为测试）。
- **前端**：`vitest run user.test.ts useDashboardLayout.test.ts` 27/27；`vue-tsc --noEmit` 0 error。
- **门禁**：起点 10 门禁全绿；文档族提交前复跑；门禁数 124 不变。
- **eol**：三仓工作树/索引行尾全部等于 .gitattributes 声明。

## 6 观察点（不立项）

- `doc_baseline_check.py` 的 `main.checks` 正则无行首锚 + `re.search` 取首处，现行值恰好排第一故当前无假绿；构造假绿需人为插历史文字，属防御性假设（门禁 agent 亦判不立项）。
- b331 CI 修复的技术归因不准（真正生效的是 pipefail 非 set -e）——文档小瑕疵，不影响代码正确性，记此备查。
- 前端"上传组件双 toast"候选经主审回码证伪（真实组件 catch 为空，无重复 toast）。
