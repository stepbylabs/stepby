# 质量优化台账 b298（2026-11-24，第69轮变化面轮）

## 1 起点与基线

- 起点：根仓 `0898e76` / stepby-axum `a07bca6` / stepby-vue `42ba63e`（b297 终态），三仓 tracked 干净、gitlink 逐字符一致、悬挂 23 枚无新增、无 stash、无残留进程。无未完成任务。
- 本轮性质：第 69 个质量轮（变化面轮，按用户本轮指示只测变化面，全量断面仍 b284）。主审亲自全码深审（agent 网络不稳，本轮不启动）。
- 基线门禁：`_b298_baseline.log` 21 把 **PASS 21 / FAIL 0 / UNRUN 0**（vitest 178.6s / vuetsc / eslint / dialect / pgscan / pcdisc / cfgstruct / linkaudit / tenant / rusthyg / iflet / docgate / docnum / dangaudit + 合成夹具）；`cargo clippy -j4 --workspace --all-targets -- -D warnings` EXIT=0。
- 立项：**0 项**（深审 8+ 方向逐条回码坐实均无真实缺陷，按 b238 G1 判例不制造改动）。

## 2 深审覆盖清单（逐条回码判定，供后续轮次避免重复）

延续 b297"以锁/守卫为靶、全仓横查"的方法，本轮挑了相邻但未深挖的方向：

| 方向 | 命中点 | 判定 |
| --- | --- | --- |
| 锁 TTL 与操作时长匹配 | 全仓 `lock_acquire` TTL + 各 `*_LOCK_TTL_SECS` 常量 | 定时任务 `LOCK_TTL = TASK_TIMEOUT×1.5` + 半程 `lock_renew`（CAS）+ fail-closed；mmdb 双锁 b297 已修；backup restore 600s / report push 120s / webhook retry 60s 均覆盖各自操作窗——无 TTL 短于操作的可证伪点 |
| 未保存守卫四 composable | `useUnsavedChangesGuard`（路由+beforeunload）/ `useUnsavedGuard`（弹窗 before-close）/ `useDialogDirtyGuard`（组合两者，10+ 调用方）/ `useCrudTable` 内联 | 四者语义不同（页面级 vs 弹窗级）不可互替，非重复实现；组合关系清晰、`flush:'post'` 补拍快照、nextTick 补拍、markSaved 重拍均有据——非缺陷 |
| 缓存失效一致性 | `sys_dict_service::invalidate_cache/tid+dict_type`（含 old_dict_type 一起失效）、`sys_config_service::invalidate_tenant_cache`、`perm_cache::invalidate_all_perm_cache`、`response_cache` HTTP 级 60s TTL | 业务缓存 (`dict:*`/`config:*`) 写后立即失效且覆盖旧键；HTTP 级 `optionselect` 白名单缓存陈旧 ≤60s 自愈，注释明确此权衡（TTL 短、无失效接口是有意设计）——非缺陷 |
| 报表订阅推送双入口 | service `run_subscription`（b232 手动 sub_run + 定时 run_due_subscriptions 共用）与 scheduler `REPORT_SUB_LOCK_KEY` | b232 已把锁下沉到私有统一入口 `run_subscription`（`report_sub_push_key(sub_id)` + write_guard 覆盖读→投递→写整窗），两条路径汇入同一闸——这正是 b297 mmdb 的正确范式先例，无漂移 |
| write_guard 锁键粒度 | `pat_create_key(uid)` / `dept_tree_key(tid)` / `recording_replay_key(id)` / `erasure_key(uid)` / `chunk_complete_key(tid,session)` / `report_sub_push_key(sub_id)` / `webhook_retry_key(log_id)` | 全部按受影响范围分片（用户/租户/记录主键），符合 AGENTS 铁律；无跨租户串锁 |
| SSRF 与 fail-closed | `common/ssrf.rs`、`handler/fail_closed_guard.rs` | SSRF IPv4/IPv6 阻断段完整（CGNAT/元数据/文档段）、动态 DNS 全地址 fail-closed、逐跳重定向校验；fail_closed_guard 是治理形状总锁——均成熟 |
| b297 形状的自身稳健性 | `scheduler/mod.rs::production_view()` 的 `find("\n#[cfg(test)]\nmod tests {")` | 文件仅 1 个真实测试模块起点（第 2 处是测试内字符串），切片正确；b297 新增形状锁断言在生产码区（line 948 < 2293）——修复自身稳健 |

**结论**：8 组方向逐条回码闭合，均为已修 / 有意设计 / 无真实受害者。按 b238 G1 判例（无受害者、改法可能误伤不立项），本轮 0 立项——不因"必须产出"制造假修复。

## 3 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 全量断面仍 b284；用户明确本轮只测变化面，未跑全量。

## 4 验证（只测变化面，全量断面 b284）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁基线 | `run-gates.py --only`（21 把，`_b298_baseline.log`） | PASS 21 / FAIL 0 / UNRUN 0 |
| 编译告警面 | `cargo clippy -j4 --workspace --all-targets -- -D warnings` | EXIT=0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 23 枚已登记、无新增 |

## 5 终态回填

- **改动面**：仅根仓新增本台账；无代码/子仓改动，gitlink 不变。CHANGELOG 不补条目——本轮 0 代码立项，修复段只记真实落地项（与 b291/b293/b296 零立项轮同口径）。
- **横查结论留痕**：8 组方向逐条回码闭合，0 新立项。
- **提交**：根仓一次提交（仅台账）。三仓 tracked 干净、双 gitlink 一致。
