# 质量优化台账 b301（2026-11-24，第72轮变化面轮）

## 1 起点与基线

- 起点：根仓 `3adcc96` / stepby-axum `a07bca6` / stepby-vue `42ba63e`（b300 终态），三仓 tracked 干净、gitlink 逐字符一致、悬挂 23 枚无新增、无 stash、无残留进程。无未完成任务。
- 本轮性质：第 72 个质量轮（变化面轮，按用户本轮指示只测变化面，全量断面仍 b284）。主审亲自全码深审（agent 网络不稳，本轮不启动）。
- 基线门禁：`_b301_baseline.log` 21 把 **PASS 21 / FAIL 0 / UNRUN 0**（vitest 182.4s / vuetsc 35.1s / eslint / dialect / pgscan / pcdisc / cfgstruct / linkaudit / tenant / rusthyg / iflet / docgate / docnum / dangaudit + 合成夹具）；`cargo clippy -j4 --workspace --all-targets -- -D warnings` EXIT=0。
- 立项：**0 项**（本轮聚焦「同一判据多处副本漂移」高发族，8+ 方向逐条回码坐实均无真实缺陷，按 b238 G1 判例不制造改动）。

## 2 深审覆盖清单（判据副本漂移专项，逐条回码判定）

| 方向 | 命中点 | 判定 |
| --- | --- | --- |
| 时间解析/时区副本 | `datetime.rs` 单一事实源 + 散落 `parse_from_str`：`monitor_online_handler:313`（b241 已委托 `wallclock_to_millis`）、`sys_oper_log_service:1830`（测试夹具）、`storage/s3:322`（S3 RFC 格式不同语义） | 生产码时间解析全部收口三态单一事实源；其余是夹具/异格式——无漏网 |
| 操作日志链负载归一化 | `ChainPayload::normalize`（`sys_oper_log_service:160`）写读共用；写库侧 `record_oper_log:1257` 仅 3 字段 empty→None | 写读两端都经 `normalize`（校验端 `unwrap_or_default` 后归一化），序列化逐字节一致，且有写读一致性测试锁——证伪；写库 3 字段与链负载无关 |
| 分页 clamp 副本 | `sso_service:2200`、`sys_oper_log_service:861` 手写 `clamp(1,100)` + `max(1)`；`page_args_capped` 单一事实源 | 两处均用 `offset_of`（`saturating_sub/mul().min(i64::MAX)` 饱和乘法，b229 修），功能等价、只是写法不同；有 offset 饱和测试锁——非缺陷 |
| 租户 `tid==0` 判断副本 | 136 处直接判 tid；`tenant_scope`/`scope_allows` 单一事实源 | `tenant_scope` 只用于 SQL 过滤谓词；平台专属功能（能力位/擦除/超管视角）必须直接判 0，语义不同非同族；`dataset_delete_blockers:1205` 的 `scan_all=any(tid==0)` 是"宁多扫不漏判"保守方向——合理 |
| 删除保护判据副本 | `sys_role_service` 单删:893 `==SUPER_ADMIN_ROLE_ID` / 批删:1028 `.contains()`；`sys_user_service` 单删:2455 / 批删:2598 同形态 | 单删/批删两对判据完整、超管 ID 常量同源、批删有 `dedupe_preserving_order` + 事务内 TOCTOU 二次校验——闭合 |
| 假星号守卫绕过面 | `fakeRequiredField.guard.test.ts` 只认裸 `required`；全 src 唯一 `:required=` 是 `build/DraggableItem:23` | `DraggableItem` 是设计态画布预览（注释明确"预览用、控件套控件"），`:required="element.required"` 是 schema 驱动的视觉反馈，非运行态表单校验——守卫"只认裸 required"判断正确，无绕过 |
| confirmAction 竞态守卫覆盖 | 10 页用 confirmAction，5 页无 `useRowActionGuard`（ai/panel、report/designer、report/view、dataRule、scimGroup） | `confirm.ts:29` 有模块级 `confirmInFlight` 同步闸（b238 把单一事实源放唯一出口），同 tick 连点只进一个确认框、finally 必释放；`useRowActionGuard` 是"按 id 分片 + loading"的更细粒度，非必需。5 页中 3 页是脏数据放弃确认/报表操作，2 页删除是幂等 DELETE——无真实受害者 |
| confirmInFlight 跨页泄漏 | 全局单 boolean，路由切换时是否永久吞后续确认 | `finally` 保证 await 结束（含确认框随组件卸载 reject）必释放——无泄漏 |

**结论**：8+ 方向均为已收口单一事实源 / 语义不同 / 保守方向 / 有意权衡。按 b238 G1 判例 0 立项——不因"必须产出"制造假修复。

## 3 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 「confirmAction 5 页无行守卫」曾列候选，经回码确认模块级闸已覆盖（见 §2）——非挂账，直接闭合。
- 全量断面仍 b284；用户明确本轮只测变化面，未跑全量。

## 4 验证（只测变化面，全量断面 b284）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁基线 | `run-gates.py --only`（21 把，`_b301_baseline.log`） | PASS 21 / FAIL 0 / UNRUN 0 |
| 编译告警面 | `cargo clippy -j4 --workspace --all-targets -- -D warnings` | EXIT=0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 23 枚已登记、无新增 |

## 5 终态回填

- **改动面**：仅根仓新增本台账；无代码/子仓改动，gitlink 不变。CHANGELOG 不补条目——本轮 0 代码立项，修复段只记真实落地项（与 b291/b293/b296/b298/b299/b300 零立项轮同口径）。
- **横查结论留痕**：8+ 方向逐条回码闭合，0 新立项。
- **提交**：根仓一次提交（仅台账）。三仓 tracked 干净、双 gitlink 一致。
