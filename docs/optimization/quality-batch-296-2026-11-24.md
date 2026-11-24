# 质量优化台账 b296（2026-11-24，第67轮变化面轮）

## 1 起点与基线

- 起点：根仓 `665e377` / stepby-axum `360bcce` / stepby-vue `42ba63e`（b295 终态），三仓 tracked 干净、gitlink 逐字符一致、悬挂 23 枚无新增、无 stash、无残留进程。无未完成任务。
- 本轮性质：第 67 个质量轮。按用户本轮指示"只测变化、优化增强、新功能及受影响处，每十轮一次全量"，本轮为变化面轮，全量断面仍 b284（用户明确本轮不跑全量）。主审亲自全码深审（agent 网络不稳，本轮不启动）。
- 基线门禁：`_b296_baseline.log` 21 把 **PASS 21 / FAIL 0 / UNRUN 0**（vitest 160.6s / vuetsc / eslint / dialect / pgscan / pcdisc / cfgstruct / linkaudit / tenant / rusthyg / iflet / docgate / docnum / dangaudit + 合成夹具）；`cargo clippy -j4 --workspace --all-targets -- -D warnings` EXIT=0。
- 立项：**0 项**（深审 6+ 前几轮未触及方向，逐条回码坐实均无真实缺陷，按 b238 G1 判例不制造改动）。

## 2 深审覆盖清单（逐条回码判定，供后续轮次避免重复）

挑前几轮未深挖的安全敏感 / 业务链路方向，逐一读码坐实：

| 方向 | 命中点 | 判定 |
| --- | --- | --- |
| WebAuthn 断言防重放 | `webauthn_service.rs:662-709` b274 消费闸（SETNX+EX 60s、fail-closed、三段确定性指纹）、`dedupe_and_guard` 之外的 signCount | 库层 `passkey-server 0.1.4` 负责 counter 克隆检测，repo 无条件写是校验通过后的持久化；消费闸在校验成功后抢、失败请求不设闸（新 challenge 新指纹）——成熟，非缺陷 |
| WebAuthn 断言指纹拼接 | `assertion_digest = token_hash(id+client_data+auth_data)` | 理论拼接歧义（id="ab"/cd="c" vs id="a"/cd="bc"），但 id 由 authenticator 定、client_data 含服务端随机 challenge，攻击者无法构造碰撞；且改键形状需迁移已消费票——无真实受害者，不立项 |
| 用户匿名化擦除 | `user_erasure_service.rs`：平台/超管保护、tenant_id 收窄、单一入口锁 `anonymize_user_locked`、ERASURE_FIELDS 白名单 | `count_active_pats`/`count_sso_bindings`/`count_online_sessions` 的"读失败按 0"只用于**预检报告展示**，不参与授权边界或实际擦除执行（吊销独立执行）——best-effort 展示，非三态折叠缺陷 |
| 事件发件箱（领域事件 webhook） | `event_outbox_service.rs:143-182`：OutboundGuard RAII 指标、breaker 记录、fail-safe 配置（off/非法回落、URL 校验、timeout clamp） | fire-and-forget 无重试状态机，所有提前出口都有守卫，成熟 |
| 前端敏感数据存储 | `auth.ts` token 用 Cookie（SameSite=Lax + Secure）、`lock.ts:32-65` 走 `webStorage` 安全包装（b89 收口七处裸调） | Token 只在登录/登出/OAuth 登录时变（401 走 logOut→清 token+解锁广播），锁屏期间 token 恒定 ⇒ 锁屏签名不会因 token 静默刷新而失效——非缺陷 |
| 多标签锁屏签名 | `lock.ts computeSignature(value+token)` | 跨标签登出会广播清所有标签本地会话（含锁屏），token 变化时锁屏本就该失效——正确 |
| i18n option label 冻结 | `utils/dict.ts::resolveDictOptions`、`useTableColumns` labels 工厂、b208 七处 unfreeze | 多处单一事实源收口（label 消费侧现算/工厂随 locale 重算），无新副本 |
| b269 自审修复的同类副本 | 生成代码 `gen_table_service.rs` 调用真实引擎 `resolve_node_assignees`（无复制实现）、`dedupe_and_guard` 当前 HEAD 保留 b269 修复（line 983） | 生成代码不复制引擎规则，b269 一处修复无漏网 |

**结论**：6+ 方向逐条回码，均为已修 / 有意设计 / 无真实受害者。按 b238 G1 判例（无受害者、改法可能误伤的不立项），本轮 0 立项——不因"必须产出"而制造假修复（违反"无占位/假功能"铁律）。

## 3 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 全量断面仍 b284；距 b284 已多轮，但用户明确本轮只测变化面，未跑全量。

## 4 验证（只测变化面，全量断面 b284）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁基线 | `run-gates.py --only`（21 把，`_b296_baseline.log`） | PASS 21 / FAIL 0 / UNRUN 0 |
| 编译告警面 | `cargo clippy -j4 --workspace --all-targets -- -D warnings` | EXIT=0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 23 枚已登记、无新增 |

## 5 终态回填

- **改动面**：仅根仓新增本台账；无代码/子仓改动，gitlink 不变。CHANGELOG 不补条目——本轮 0 代码立项，修复段只记真实落地项（与 b291/b293 零立项轮同口径），避免假条目污染变更日志。
- **横查结论留痕**：8 组方向逐条回码闭合，0 新立项。
- **提交**：根仓一次提交（仅台账）。三仓 tracked 干净、双 gitlink 一致。
