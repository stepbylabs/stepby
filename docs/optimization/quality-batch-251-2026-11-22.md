# 质量优化台账 b251（2026-11-22）

## 1 起点与基线

- 起点：根仓 `67c0ee6` / stepby-axum `b2c5916` / stepby-vue `938bfc3`，三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂审计无新增（18 枚已登记）。
- 本轮性质：**第 24 个质量轮（变化面轮，全量断面仍 b247 第20轮）**——按「每十轮一次全量」规则不跑全量。三路深审（后端幂等/共享态、前端链路、门禁语义）并行后台运行，结果未回读（网络原因，历史有先例），主审亲自逐路回码 + 端到端复现立项。
- 基线门禁：`_b251_baseline.log` 18 把 **PASS 18 / FAIL 0 / UNRUN 0**，EXIT=0（161s，vitest 全量在内）。
- 立项：**3 项**（F1 前端死锁 P1、B1 后端 fail-open P1、G1 门禁回归 P1——b250 引入）。三项均有端到端复现与可证伪锁。

## 2 深审结论汇总（逐条回码判定）

三路 agent 报告未回读，主审亲自回码，未采信任何口头摘要。除下列 3 项外，逐路排查的其它候选均降级：

- 前端：401 队列 b124/b186/P1 多轮修复成熟、i18n/Vue warn 为测试夹具噪音——不立项（与 b250 一致）。
- 后端：错误响应 `ServiceError::internal(&e.to_string())` 多为不可能路径或管理员诊断文案（`common::redact` 已有绝对路径收敛）——防御性改进，不立项。
- 门禁：run-gates fail-closed（gate_state/gate_label 同源、overall_exit 空结果 UNRUN、321 条双向自检）与门禁数对账（114=114）均已充分守卫——不立项。

## 3 立项实施与四维度同类横向检索

### F1（P1）前端：重登录确认后 logout 撞自身 401 → 死锁 60s

- **缺陷机理**：token 过期 → 弹"重新登录"对话框（`reloginPromise` 非 null）→ 点确认 → `triggerReloginDialog` 内 `await logout()`（`/logout` 带过期 Bearer，后端 protected 路由 + handler 都从 Authorization 取 token）→ 后端 401 → 响应拦截器 code 401 分支因 `reloginPromise` 非空而 `enqueue401Request` 挂起 → 队列等 `flush401Queue`、flush 又卡在同一 `await logout()` ⇒ 互等到 60s 队列超时才跳登录页。
- **端到端复现**：临时 vitest 让 reloginHandler 内发 401 请求，`goLogin` 3s 内未发生（TIMEOUT_3S）；现有 `request.relogin.test.ts` 的 handler 都是直接 resolve/throw 的简单 mock，从不真发 `/logout`，故逃逸测试。
- **修法**：导出 `RELOGIN_INTERNAL_HEADER` 常量（单一事实源）；`login.ts` 的 `logout()` 打该 header；request.ts 两个 401 分支（code/httpStatus）识别后立即 `Promise.reject`（不入队/不弹对话框），交回 `logOut()` 的 catch/finally 收场；helper 兼容 axios 把布尔 header 字符化成 `"true"`。
- **四维度横查**：① 同一判据——两个 401 分支都加短路（已连带）；② 同一入口——`registerReloginHandler` 唯一调用方是 `user.ts:324 logOut()`，其内部唯一网络调用是已打标记的 `logout()`，无遗漏；③ 渲染分支不适用；④ 共享工具——常量只 login.ts 用、helper 只两分支用。
- **验证**：新增 `reloginLogoutDeadlock.test.ts` 3 例（含"无标记仍入队"负控，证明非恒真）、相关 vitest 54/54、vue-tsc 0 错误、eslint 0 警告。

### B1（P1）后端：`revoke_all_for_user` redis 档读索引失败 fail-open

- **缺陷机理**：redis 档两处读索引（`set_members`）失败仅 WARN 后按空集继续、最终 `Ok(0)`；local 档同处 `set_members(...).await?` 直接上抛。上层 `revoke_user_sso_tokens`（b104）明确"失败必须上抛——登出成功但 RT/AT 仍有效与没登出同义"。后果：Redis 读故障时用户被告知"已登出"但令牌仍有效。
- **修法**：redis 档两处索引读改 `.await?` 上抛，与 local 档同口径；新增形状锁单测 `revoke_all_for_user_index_read_is_fail_closed`（两处 `set_members` 都必须带 `?`，退化夹具判否）。
- **四维度横查**：① 同一判据——逐条 EXISTS/DEL 失败的 `failed` 计数是 b102 有意设计（有上报），与"读索引失败按空集静默"不同，不改；② 同一入口——两档现已一致 fail-closed；③ 不适用；④ `set_members` 其余业务调用方：sso_service 2694/2747（`revoke_user_client_tokens` b102/b156 `tally.index_read_failed` 留痕）、2896（`blacklist_user_sessions` 保留索引以便重试）均为 fail-visible + 可恢复，语义不同，不连带。
- **验证**：cargo test shared_store 31/31（含新锁 + local revoke_all）、cargo clippy --lib 0 警告 0 错误。

### G1（P1）门禁回归：b250 修复引入的注释伪臂洗绿

- **缺陷机理**：b250 把 pgscan S3 判据改为 `backend_match_ranges(text)`，但 `text` 是 `prod_view` 结果（只截 cfg(test)、**不剥注释**）。复用 `dialect_audit.backend_match_ranges` 时没带上"必须传剥注释视图"这一调用前提：注释里的 `if backend == DatabaseBackend::Postgres {` 产生伪区间洗绿下游裸 SQL；同一函数 `call_close(text, op)` 在注释 `/* ) */` 处提前截断 call_text，`has_placeholder_literal` 变假阴。端到端复现两者 findings=0（应 1）。
- **修法**：`call_close` 与 `backend_match_ranges` 都改喂 `mask_code_noise(text)` 掩码视图（注释/字符串置空、保留代码括号与方言 token、等长下标）；字符串字面量的 `?` 判定仍用原文。加 2 反例夹具。
- **四维度横查**：① 同一判据——pgscan 内定位调用边界/方言臂的点已全收口到掩码，`has_placeholder_literal` 用原文语义不同；② 同一入口——两把门禁仍共用 `backend_match_ranges` 单一事实源且都传剥离视图（dialect 传 stripped、pgscan 传 masked）；③ 不适用；④ 共享工具调用方全查（见 §3 G1 与横查命令），无遗漏。
- **证伪**：退化回原文视图两反例立即假绿 0 → selftest 红。
- **验证**：pgscan selftest 23 组全绿、真树 0 违规、gate EXIT=0。

## 4 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、PROTECTED_ROUTES 全量派生、幂等 cancel-after-commit 窗口、status 值域全仓约定、getJSON 形状未校验（b250 降级）——本轮无新受害者，不动。
- 全量断面仍 b247（第20轮）；本轮变化面轮按约定不跑全量。
- 变异实证总表：F1 无标记负控仍入队（红）→ 有标记立即 reject（绿）；B1 退化 `Vec::new()` 形状锁红 → `.await?` 绿；G1 退化原文视图两反例假绿 0（红）→ 掩码视图 1（绿）。三项均非虚锁。

## 5 验证汇总（只测变化面，全量仍 b247 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py --only {18 把}` (`_b251_baseline.log`) | PASS 18 / FAIL 0 / UNRUN 0 |
| 前端回归 | `vitest run reloginLogoutDeadlock.test.ts` | 3/3（含负控） |
| 前端相关组 | `vitest run {relogin,sessionExpired,request,user 等 5 文件}` | 54/54 |
| 前端类型/lint | `vue-tsc --noEmit` / `eslint {3 变化文件}` | 0 错误 / 0 警告 |
| 后端单测 | `cargo test --lib shared_store::` | 31/31 |
| 后端 lint | `cargo clippy --lib` | 0 警告 0 错误 |
| pgscan | `--selftest` / 本体 gate | 23 组 / 真树 0 违规 |
| 变化面门禁批 | `run-gates.py --only {12 把}` (`_b251_gates.log`) | PASS 15 / FAIL 0 / UNRUN 0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 18 枚已登记、无新增 |

## 6 悬挂提交处理

- 起点悬挂审计 18 枚已登记、无新增。根仓 `4682cf9`（b242 amend 旧提交）与后继 `a05b343` 逐文件 diff 空 ⇒ 内容已落地，无需合并（按 b242 登记为已知悬挂）。
- 本轮 vue 提交（`ea36d95`）的 husky lint-staged 生成 1 枚 WIP `2a9dc05`：与 HEAD 树不同（prettier 把测试文件花括号展开），逐行核对 diff 27+/7- **全为格式变化、功能内容 100% 落地**。按 b171"格式差异包装"先例双父包装归档（tree=HEAD，父=旧 ref + WIP），新 tip `a79a561`，`merge-base --is-ancestor` 通过；disposition 写证据，`--update-baseline` 自动并集，archived 覆盖 169→170。终点悬挂审计 PASS（无新增）、三仓干净。

## 7 提交

- stepby-vue：`request.ts` + `login.ts` + 新回归测试；stepby-axum：`redis_store.rs`；根仓：`pg_placeholder_scan.py` + CHANGELOG + 本台账。提交后复验悬挂、gitlink、关键门禁。
