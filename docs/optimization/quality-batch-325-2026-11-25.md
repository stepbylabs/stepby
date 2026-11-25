# 质量轮台账 b325（2026-11-25）

本轮主题：**共享写闸 fencing token + 通知链路可靠性 + e2e 链路真实性**。四路深审（后端事务/调度、前端数据展示/i18n、e2e 链路、会话/密钥安全）产出 6 个候选，主审逐条回码坐实：C-1（P1 写闸无 fencing）、C-2（P2 告警通知丢失）、E-1（P1 e2e 切号不回滚）、E-2（P1 e2e 弱断言）、E-3（P2 SKIP 计 PASS）五项成立并落地；前端数据展示/i18n（0 项，zh/en 叶子键 4219/4219 精确对齐、占位符差异 0）与会话/密钥安全（0 项，改密撤权/RT 原子消费/信封加密轮换/CSRF 均有单一事实源 + fail-closed）两路有充分排除证据，不凑数。

## 一、落地项

### C-1（P1）：共享写闸 `with_write_guard` 无 fencing token，陈旧持锁者删掉后继者的锁

**缺陷**：`with_write_guard` 用 `set_nx_ex(key, "1", ttl)` + `HeldKeyLease`（裸 `DEL`）实现互斥闸。持锁方业务体耗时超过 TTL（大报表订阅逐封发信、WebHook 外部 HTTP 重放、匿名化撤权出站）——A 租约过期 → B 抢同键成功 → A 完成时裸 `DEL` 删掉 B 的锁 → C 再抢 ⇒ 不可回滚外部副作用重复（收件人多份报表、下游重复扣款/建单、重复撤权）。Drop 兜底同样裸删，取消路径亦中招。6 个短业务体单测（`async { Ok(()) }`）无一构造"业务超过 TTL + 后继重抢"断面，`cancelled_future_releases_guard_via_drop` 反而固化了裸删行为。

**修复**：改用共享态已有的 CAS 锁原语——`lock_acquire` 写入 UUID fencing token → `HeldLock` 持有，显式/Drop 释放都走 `lock_release(handle)`（仅 token 匹配才删）。陈旧持锁者 TTL 过期后释放时 token 已被后继者替换 ⇒ CAS 命不中 ⇒ 后继者的锁完好。与 `scheduler::ClusterLock`/`JobLockGuard` 同一范式。
- `common/write_guard.rs`：`with_write_guard` 主体切换 + 模块文档补立案说明；4 处测试预占/验证从 `set_nx_ex` 改 `lock_acquire`（键空间不同：`sys_shared_kv` vs `sys_shared_lock`）。
- 新增可证伪测试 `stale_holder_release_does_not_delete_successor_lock`：A 以 ttl=1 抢锁 → 业务体等租约真实过期 → B 抢同键 → A 显式 release → 用 B 的 handle `lock_renew` 成功断言其锁仍在。**旧实现此测试必红**（裸 DEL 删掉 B 的锁后 renew 返回 false）。
- `integration_tests/write_guards.rs`：3 处预占 `set_nx_ex`→`lock_acquire`、3 处释放 `del`→`lock_release(&held)`。

**四维度同类横向检索**：
- ① 同一判据副本：`IdempotencySlot`（`idempotency_slot.rs`，幂等槽 24h）——判**不同族不连带**：语义相反（幂等槽成功时 `keep()` 保留槽位满 TTL 防重复提交，互斥闸用完即放），且 router 120s 止损远小于 24h TTL ⇒ `next.run` 超 TTL 的触发条件不成立。`scheduler/mod.rs:1987` 保留期运行锁已手写 fencing（`set_nx_ex` 写 owner + 释放前 `get` 比对 owner 再删，:2016-2018）——正确样板。`HeldLock`/`ClusterLock`/`JobLockGuard` 已 CAS。`sys_backup_handler::acquire_rate_lock` 是纯限流锁（无释放动作、TTL 自动放行），无 fencing 需求。
- ② 同一业务键各层：`report_sub_push_key` 同时被定时 `run_due_subscriptions` 与手动 `run_sub_now` 使用，二者都汇入 `with_write_guard`——修复落在公共闸，两路同时受益，无需改入口。
- ③ 同族任务：`ClusterLock` 保护的 flow/mmdb/msg_retry/chunk_cleanup/alert 五个 job 不受本缺陷影响；`report_sub`/`webhook_retry`/`erasure` 三个带不可回滚外部副作用的路径正是本闸的受益方。
- ④ 共享工具全部调用方：生产 9 处（`sys_pat_service:208`、`sys_dept_service:536`、`sys_menu_service:479`、`sys_flow_service:1388/2102/2291`、`sys_report_service:1190`、`sys_web_hook_service:1993`、`user_erasure_service:308`、`op_recording_replay:371`、`upload_chunk_handler:366`）均经 `with_write_guard` 单点，调用方零改动；测试侧 write_guard 单测 + integration write_guards 已同步。

### C-2（P2）：告警触发权先推进 + 发送失败无可重试行 ⇒ 静默期内永久漏通知

**缺陷**：`sys_alert_service.rs:593-613` 先 `claim_fire`（命中即无条件推进 `last_fired_at`），后 `notify`（:612）。`notify` 的 Err 分支（:720-728）注释称"由消息重试机制兜底"，但 `send_resolved` 的 `i18n::validate?`（:1525）、`sms_params_pair?`（:1540）、`send_log_repo.insert(...)?`（:1593）三处 `?` 上抛时**不创建任何日志行** ⇒ `retry_pending` 无行可认领；而 `last_fired_at` 已推进 ⇒ 下一轮评估静默期 `claim_fire` 返回 0 ⇒ 通知永久丢失。与 `sys_report_service.rs:1230-1233`「全部投递失败不推进 last_run_time」(b98) 口径相反。

**修复**（方案 A）：在 `send_resolved` 内把前置校验（`i18n::validate` / `sms_params_pair`）收进暂存的 `preflight`，任何校验失败先在 `preflight` 分支落一条 `status='2'`、`send_time=NULL`、`retry_count=0`、`max_retry_count>0`、带可归因 `last_error` 的待重试行，**insert 成功之后**才上抛暂存的 Err；正常投递 `status='0'` 语义完全不变；唯一例外 `insert` 自身失败（存储故障无法凭空造行）按原样上抛并诚实注释。告警侧删掉"由消息重试机制兜底"的空承诺文案。中英双语 `notify_send_failed` 文案从绝对化"已交由重试机制兜底"改为"已记为待重试（若落库成功则由消息重试机制投递）"，消除 insert 失败时的错误承诺（横查连带修复）。

**可证伪**：集成测试 `integration_tests/monitor_alert.rs:745-875`——合法 DTO 正控 `status='0'`；非法模板编码触发前置校验 Err，断言恰落 1 条 `status='2'` 待重试行。红灯实证：临时复位成旧行为（直接 `return Err(e)`、零落库）测试失败于 `rows.len(): left 0 / right 1`，随后完整还原。

**四维度同类横向检索**：
- ① "重试兜底"承诺副本：全仓检索命中 3 处——alert service 原注释（已改）、新增测试说明（描述缺陷）、`locales/{zh-CN,en-US}.yml:929` 文案（本轮连带改）；`sys_msg_service:705` / `sys_report_service:1328` 的"等重试链兜底"针对 `Ok(status='2')` 分支（行确已落库，成立，不同族）。
- ② `send_resolved` 全部调用方：仅 `sys_msg_service::send:1508`（API 入口自身 validate→400）与 `sys_alert_service::notify:694`（Err 分支已修）；`sys_flow_service:3370` / `sys_report_service:1326` 走 `send`，Err 只 WARN 且 report 以 `delivery_attempts` 计失败，无错误兜底假设。
- ③ 时间标记推进前置条件：`sys_report_service:1361-1371` 全失败不推进 `last_run_time`（正确口径）；`claim_fire` 仍命中即推进，但修复后每次 Err 都有可重试行，通知不再丢失，与 b98"任务不丢"口径等价。
- ④ 共享工具调用方：改动仅在 `send_resolved` 尾段与告警文案，`sys_alert`(6)/`sys_msg`(37)/`monitor_alert`(6) 全绿。

### E-1（P1）：e2e 切号会话不回滚污染后续 feature

**缺陷**：`main.mjs` 的 F13/F14/F17/F18/F35 把 admin 会话切到普通用户态做权限验证，feature 结束/异常时未恢复。F35→F36-F42 继承被污染的会话 ⇒ 后续 7 个 feature 的权限断言在普通用户态跑，假绿或误判。

**修复**：per-feature wrapper 统一处理——入口用 `readSessionUserName`（真实请求 `/prod-api/getInfo` 取 `user.userName`）+ `judgeAdminSession` 与 `CONFIG.username` 比对，写一条"会话身份基线（admin）"判定（读不到即判红，可证伪）；finally 无条件 `restoreAdminStorageState`（清 cookie + 回填 storageState 的 cookies/localStorage，不是 goto /login 重登）。异常路径同样恢复。一处覆盖全部 5 个切号 feature。

**四维度同类横向检索**：① 同一 session 切号形态：`deep-e2e.mjs:5280` 模块 9 也有 `login(stepby 用户)` 切号——但该模块切号后全是"验证 stepby 用户看到什么"的终态段，无后续依赖 admin 的操作，与 main.mjs「切号后还有 7 个依赖 admin 的 feature」**不同族，不连带**；② 同一业务键各层：session 身份判定在 wrapper 单点，5 个切号 feature 全覆盖；③ 同一渲染分支：F36-F42 的权限断言现在是真 admin 态执行；④ 共享 helper 调用方：`restoreAdminStorageState` 只 wrapper 一处调用（finally）。

### E-2（P1）：F17 "success" 弱断言假绿

**缺陷**：F17 某 API 断言只检查 "success"/"成功" 字串存在，`{"code":500,"msg":"操作成功但内部失败"}` 也含该串 ⇒ 假绿。F32 已有正确写法（解析 JSON 双判）。

**修复**：F17 对齐 F32——纯函数 `isApiSuccess` 判 HTTP 非 403 + 业务 `code===200` + 业务数据非空，并配变异夹具验证"含 success 字的错误响应必须判红"。四维度横查：①同一弱断言副本按 F13/F14/F17/F18/F35 全扫（agent 报告未发现其它同形）；②同一业务键前后端口径：双判与后端 `AjaxResult` code 契约同源；③同一渲染分支：仅 F17 消费点；④共享 helper：`isApiSuccess` 新增单点，调用方为 F17。

### E-3（P2）：SKIP 计 PASS 掩盖覆盖缺口

**缺陷**：`recordSkip` 把 SKIP 计进 passed 计数、汇总报告 SKIP 与 PASS 混列，覆盖缺口被"通过率"掩盖。

**修复**：三态计数（pass/fail/skip 分列），报告明确列出 SKIP 条目与原因；新增 `scripts/e2e-skip-baseline.json`（26 条已知 SKIP 登记，键 `feature|name`、reason 原文、source 锚点），新增未登记 SKIP 由 main.mjs 汇总门禁判红（参照 `e2e-assertion-baseline.json` 棘轮模式）。四维度横查：①同一 SKIP/Pass 计数逻辑其它脚本：仓内其它 e2e 脚本无同类混计；②同一业务流程各层：SKIP 登记在 main.mjs 汇总单点；③同一渲染分支：报告块 SKIP 单独分列；④共享 helper：`recordSkip` 调用方全部走新基线校验。

## 二、验证断面

- **C-1 编译**：`cargo check --all-targets` 初次暴露 fencing 测试的 `'static` 生命周期问题（`tokio::spawn` 借用局部 store/key），修正为 owned clone move 进外层 async 块后通过。
- **C-1 单测**：`cargo test --lib common::write_guard` **9/9 绿**（含新增 `stale_holder_release_does_not_delete_successor_lock`）；4 处旧测试预占从 `set_nx_ex` 改 `lock_acquire`。
- **C-1 集成**：`cargo test --lib integration_tests::write_guards` 并行跑 7/8，`test_replay_start_conflicts_while_a_run_is_running` 因回放资源闸 `tool:recording-replay` permits=2 被同组其它测试的对照组占满而先返 429（期望 409）——**单跑该用例绿、串行 `--test-threads=1` 8/8 绿**，确认是既有并行资源竞争 flaky，与 C-1 改动无关。该 flaky 与 b324 登记的 export/bulk-delete 闸容量同族（回放闸许可随 spawn 持至执行结束，并行对照组占满 2 个许可），改动面涉及全局 `resource_gate` permits 与回放链路，超出本轮 C-1 授权域，**诚实登记为既有可靠性问题**，不在此处放宽判据消化。
- **变化面门禁**：`clippy`/`fencesynth`/`docnum`/`cfgparity`/`eolcheck` 全 PASS；`assertscan` 首跑 FAIL——命中 `stepby-vue/tests/e2e/recording-command.mjs:59` 的 `record('登录取 token', true)`（基线 0→1）。该文件非本轮 e2e agent 改动域，属既有恒真断言；回读确认它在 `if(!token){record(false);return}` 之后，语义上不是真缺陷，但字面 `true` 被门禁判恒真。按「不放宽门禁消化」纪律，改为数据驱动的 `!!token`（前置 return 后必真，但判据来自真实 token），保留可证伪性并重跑门禁。
- **辅助核查（开场，全排除）**：`cargo clippy --all-targets` 零警告；生产码无真 TODO/unimplemented（Rust 3 处、前端 0 处均为概念注释）；静态扫描未豁免候选逐条回读排除（`sys_backup_service.rs:1414` writer spawn 由外层 timeout+abort 兜住、`monitor_server_handler.rs:146` sleep 在 spawn_blocking 内、`sys_http_debug_service.rs:235` method 由 `precheck` 白名单校验）；导出链路 19 个 handler 租户隔离逐一核对（平台级表无 tenant_id、租户级表均传 `tenant_scope`）；守卫族基线 65 文件/398 例全绿；两语言叶子键 4219/4219 对齐；ErrorBoundary 已在 `AppMain.vue:11` 挂载；快捷键 `useGlobalHotkeys:74` 有 `isEditableTarget` 排除。

## 三、终态

- 提交链：axum `6f38ef3` → vue `d91959c` → 根仓主 `2260205` → 台账/基线回填（本提交）。
- 验证终值：全量 lib **2612 passed / 0 failed / 1 ignored**（261s）；clippy 0、fmt 0；变化面门禁 clippy/fencesynth/docnum/cfgparity/eolcheck/assertscan 全 PASS（assertscan 首跑暴露既有 `recording-command.mjs:59` 字面 true，改 `!!token` 后转绿）；docdelta R1/R2 双零。
- 悬挂：vue lint-staged 1 枚 WIP `4cba59f`，diff 仅 prettier 换行（去空白 md5 与 HEAD 完全相同 `ca57326b...`），双父归档 `dbf8598` + 完整 40 位 sha 证据登记；复审 23 枚零新增。
- 诚实登记：① 回放资源闸 permits=2 的并行集成 flaky（单跑/串行绿，改闸容量超本轮授权域）；② `deep-e2e.mjs:5280` 模块 9 切号是该模块终态段（无后续 admin 操作），与 main.mjs 切号污染后续 feature 不同族，不连带；③ e2e 每 feature 新增 1 条「会话身份基线（admin）」记录，全量轮结果条目约 +150（AF 计数口径变化，非失败）。
