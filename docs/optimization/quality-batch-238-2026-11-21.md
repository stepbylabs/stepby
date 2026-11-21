# 质量优化台账 b238（2026-11-21）

## 1 起点与基线

- 起点：根仓 `37b30ea` / stepby-axum `e729967` / stepby-vue `b998a13`，三仓 tracked 干净、无跨会话半成品、无 stash。
- 本轮性质：**第 11 个质量轮（变化面轮，全量断面仍 b237）+ 三路深审（后端可靠性/前端 UX/门禁文档）+ 主审独立扫描 + 深审项的回码复核**。刻意避开 b237 全量已覆盖的 dataRule 占闸 / i18n 守卫 / 上传遮罩 / pcdisc / cfgstruct / recover。
- 基线全量门禁（本轮起点快照）：`python scripts/run-gates.py` → **PASS 102 / FAIL 0 / UNRUN 10**（共 112，1110s）。10 把 UNRUN 全为环境缺位：libtest（本机 Redis 缺位）、docdelta/actgate/perfthrottle/backendlog/operlog/endpcov/clickfail（需运行服务）、helmmatrix/nginx（需 Docker Desktop）。无 FAIL。
- 悬挂提交：起点审计 17 枚历史归档（refs/archive 覆盖 162 枚），无新增，无需重做 b86 §12 内容回查。
- 深审结论分布：**2 项证伪不立项**（见 §5）；**2 项复核成立并落地**（§3 F1/B1）；独立全码扫描未发现新增 TODO/占位/mock/裸吞错（均在 fold_scan 覆盖内）。

## 2 复核方法（深审项一律回码坐实，不照单立项）

三路深审并行只读，主审逐条回码确认 file:line 仍存在、触发路径真实、非设计取舍/已挂账/环境缺位后才立项：

- 后端路报「DST end 边界」→ 回码 `datetime.rs:135` 确认 `base + Duration::days(1)` 打在 **UTC** 瞬间上，本地日切换日 23/25h 会多算/漏算一小时；且 b229 台账已把相邻问题 D2（`single()` 歧义返回 400）挂账，**本项是与之不同的日历日边界问题**，不重复。成立。
- 前端路报「confirmAction 包装器族连点双写」→ 回码 8+ 站点（`ai/panel:276`、`dataRule:343`、`tenant:835/848/867`、`scimGroup:369/388`、`tenantNav:433`、`TenantDomainPanel:389/432`）确认包裹 confirm 的按钮无 `:loading`/`disabled`，`confirm.ts` 无重入闸；`confirmActionGate.guard.test.ts` 的 `DIALOG`/`API_IMPORT_RE` 采集面确实看不见包装器 + 裸 `request()` 这一族。成立，且深审建议的「逐站补 useRowActionGuard」被否决（改 8 文件、同一盲区会漏下一处），改在唯一出口做结构性修复。
- 门禁路报「config_structure_audit 后缀假绿」「n_ref 定义侧 CJK 假红」→ 主审实测语料后证伪（§5）。

## 3 逐项落地与四维度横查

> 每项落地即四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具全部调用方），全部有变异实证（旧形态精确转红、还原绿）。

### F1（前端 P2）confirmAction 连点双写 —— 在唯一出口加同步重入闸

**缺陷**：`confirmAction()` 是无重入闸的 async 包装器。8+ 个「确认后出网」站点（删除/恢复/导出/设主/批量删除/删历史）的触发按钮没有 `:loading`/`disabled`，同一 tick 连点会叠两个 `ElMessageBox.confirm`，各自点确认后写两遍（同一 id 两次 DELETE / 两次导出落两份备份 / 两次切主）。`confirmActionGate.guard.test.ts` 只认 `ElMessageBox.confirm` / `modal.confirm` 字面调用 + `@/api/*` 导入绑定，包装器 + 裸 `request()`（`@/utils/request`）这一族整族不在它面上 ⇒ 从 b152 立尺至今这几处从没被扫过。

**为什么不在 8 个站点逐个补闸**（深审建议）**：那是"修八处不是修一类"，且这八处恰好因采集面盲区永远不会转红，补完下一处同类仍会漏。真正单一事实源是 `confirm.ts` 这个唯一出口。

**修法**（`stepby-vue/src/utils/confirm.ts`）：模块级 `confirmInFlight` 标志；`confirmAction` 首行 `if (confirmInFlight) return false`（同步、在第一个 await 之前），置位后 `await modal.confirm`，`finally` 无条件释放。语义 = "全局同一时刻只有一个确认框"，与模态确认框的物理语义吻合（用户本就无法同时回答两个叠框）。后续并发调用折叠成 `false` = 调用方收起的"取消"，不多弹框也不多写；取消/关闭/异常三条路径都释放，不让一次坏框把后续确认永久挡死。

**四维度横查**：
- ①同一判据（"确认后再写"的同步早退）：`confirmActionGate`（字面 confirm 族）判据正确、仍覆盖 `ElMessageBox`/`modal` 直调站点；本项是它采集面外的另一族，不改它（放宽它的 DIALOG 到包装器会让 67 处合规站点全进面，属判据扩张另案）。新落 `confirmReentrancy.guard.test.ts` 专锁包装器闸的三条形状。
- ②同一入口：全仓 `export.*confirm` 仅 `confirm.ts:29` 一个出口（无第二个包装器可绕过），19 处 `await confirmAction` 调用方经 grep 全量列出，全部自动受新闸保护，无需逐个改。
- ③同一渲染分支：8+ 站点的裸 `@click` 是同一族交互，闸在下游统一拦截，不依赖各页 loading 绑定。
- ④共享工具调用方：改 `confirmAction` 是共享工具变更 ⇒ 跑全部相关调用方测试：`confirm.test.ts` 10/10（含新增 3 例重入）、`confirmActionGate.guard` 37/37（与 dataRule/flow designer 同批）、vue-tsc / eslint / prettier 全 0。

**变异实证（非虚锁）**：行为层用可控 deferred 把第一个确认挂起、在途期再调一次 ⇒ 第二个同步返回 false、`modal.confirm` 只被调用 1 次（旧实现会调 2 次）；形状锁三腿各做反例——删模块级标志 / 把早退挪到 await 之后 / 去掉 finally 释放，三把反例全部精确转红，还原绿。

### B1（后端 P2）查询/清理 end 的 DST 日历日边界

**缺陷**：`parse_query_end` 是全部 end 入参的单一事实源（b229 立）。纯日期分支用 `base + Duration::days(1)`，而 `base` 是**UTC**瞬间、用户选的是**本地日历日**。在有 DST 的部署时区，切换日只有 23/25 小时：固定 +86400s 会落在次日本地 01:00（前拨日，多算一小时）或 23:00（回拨日，漏算最后一小时），`lte(end)` 于是串日/漏数据；清理路径经 `parse_cleanup_end` 委托同一函数，同样多删/漏删。生产若恒为 UTC / Asia-Shanghai（无 DST）不可触发——这是 b229/b235 长期挂账的相邻问题 D2 之外的**另一维**（D2 是 `single()` 歧义返回 400，本项是日历日边界偏移）。

**修法**：新增 `end_of_local_date_with(s, next_day, to_utc)` 可注入日历辅助函数——纯日期按**日历步进**到次日零点（`succ_opt`），再经 `parse_local_date_to_utc_naive` 用该日本地偏移换 UTC，减 1ns 得含尾上界；DST 由 chrono 的 `and_local_timezone(Local)` 吸收。生产用 `calendar_next_day` / `local_date_midnight_utc` 注入；完整时刻分支保持"该秒 +1s -1ns"（绝对时刻，无日历语义）。注入两闭包是为了能在**无 DST 的本机 +08:00**用合成时钟证伪旧口径——否则两种实现恒等，测试无法区分（假绿）。

**四维度横查**：
- ①同一判据（"次日零点"的构造）：全仓 `Duration::days(1)` / `hours(24)` 命中逐点判定——`datetime.rs` 是本项（已改为日历）；`tenant.rs:1085/1094` 是 now±1天的**相对 TTL**，`health_probes.rs:449` / `sys_alert_service.rs:764` 是"最近 24 小时"滚动窗口（绝对时刻起算）——三者都不是"用户选的本地日历日"，改错反而破坏语义，判定不同、不动。
- ②同一入口：`parse_query_end` / `parse_cleanup_end` 在 15 个 service 文件共 28 处调用点，全部经同一函数，`parse_cleanup_end` 仍是纯委托；既有形状锁 `query_end_branch_never_uses_parse_query_date` 确认查询 end 分支无一绕过。一处修覆盖查询与清理两条链。
- ③同一渲染分支：前端纯日期选择器（`value-format="YYYY-MM-DD"`）全走这条 end 口径，无第二套边界计算。
- ④共享工具调用方：改的是 end 单一事实源 ⇒ 跑 `cargo test --lib common::datetime::tests` 26/26（含既有 `test_parse_query_end_is_single_source_and_includes_whole_day`、`test_parse_cleanup_end_two_shapes` 与 `query_end_branch_never_uses_parse_query_date` 三把回归），全绿；cargo clippy 0 warning。

**变异实证（非虚锁）**：`dst_fall_back_day_end_is_next_calendar_midnight_not_fixed_24h` 注入合成回拨日（次日零点 = 当日+25h），断言上界 = 25h−1ns 且 `assert_ne!(end, 24h−1ns)`——若退回固定 +24h 立即红；`dst_spring_forward_...` 注入前拨日（23h）对称断言；`query_end_pure_date_uses_calendar_helper` 形状锁断言生产 `parse_query_end` 委托 `end_of_local_date_with`，回退旧实现立即红。

## 4 证伪与挂账（深审命中但回码不成立，不立项）

- **G1（门禁路 P2）config_structure_audit 后缀假绿**：深审报 `claimed.endswith("/"+actual)` 让 `// settings.rs` 这类丢前缀声称放行。主审在真实树复跑采集面：后缀放行的 392 条中 378 条是 `.release-build/` 镜像（首行写仓根相对、实际路径多 `.release-build/` 前缀，正是该放行的设计目的），14 条是 sub-repo 相对写法（`stepby-vue/src/api/login.totp.test.ts` 首行写 `src/api/...`，属注释明示允许的"子仓相对"）。深审的合成输入与真实语料形态不同——**无真实受害者**，放宽/收紧都会误伤，维持不动。
- **G2（门禁路 P2）n_ref_check 定义侧 CJK 假红**：深审报 `DEF_BOLD_RE` 的 `\b` 在 `N-901-A台账收口` 处漏采定义。回码 `n_ref_check.py:63-65` 注释**明确记载这是有意的不对称**（定义侧故意收紧，避免把正文顺带提及当登记 = 假绿方向；引用侧 b184 已放宽朝 fail-closed）。真实语料全量扫描只有 1 处 `N-155-G条`（b184，纯属叙述提及，定义在 b155/b156 按规范格式登记），无假红受害者。判定为设计取舍，维持不动。
- **长期挂账维持**：D2（`single()` 在 DST 歧义时刻返回 400，需部署 DST 时区且选到切换小时）、Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底——本轮无新受害者，不动。

## 5 验证汇总（只测变化面，全量仍 b237 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 基线全量门禁 | `python scripts/run-gates.py` | PASS 102 / FAIL 0 / UNRUN 10（环境缺位） |
| datetime 单测 | `cargo test --lib common::datetime::tests` | 26/26（含 3 新增 + 3 DST 变异实证） |
| 后端格式/clippy | `cargo fmt -- --check` / `cargo clippy --lib` | 0 error / 0 warning |
| confirm 行为+形状守卫 | `vitest run confirm.test.ts confirmReentrancy.guard.test.ts` | 10/10（含 3 重入 + 3 形状反例） |
| 受影响调用方 | `vitest run` confirmActionGate/dataRuleRace/dataRulePage/graphDirtySave | 37/37 |
| 前端静态 | `vue-tsc --noEmit` / `eslint` / `prettier --check` | 0 / 0 / 全合规 |
| 变化面门禁子集 | `run-gates.py --only {docgate,docdelta,docnum,dupdoc,eol,mdtable,heading,nclaim,dialect,cfgparity,prodsynth,mdsurfface,rusthyg,placeholder}` | 逐把 PASS / FAIL 0 / UNRUN 0（详见 `_b238_gate_*.log`） |
| 悬挂审计 | `python scripts/dangling_audit.py` | 17 枚历史归档，无新增 |

## 6 落地核查与提交

- **提交序（子仓先行，根仓 gitlink 跟随后回填）**：
  - `stepby-vue` `cd00753`（confirmAction 重入闸本体 + 行为测试 + 形状守卫）
  - `stepby-axum` `e684cc5`（日历日 end 单一事实源 + 3 测试）
  - 根仓 `008c2b7`（台账 + TESTING 守卫清单 + CHANGELOG + 2 gitlink）→ 终态哈希回填（本次收口提交，与 b237 §5 同写法：写自己哈希的提交不能把自身哈希写进正文）。
- **悬挂**：终点审计 17 枚历史归档、无新增；commit 前后 tracked 三仓干净、gitlink 逐字符一致。
- 变更文件：
  - `stepby-vue/src/utils/confirm.ts`（重入闸本体）
  - `stepby-vue/src/utils/confirm.test.ts`（+3 行为用例）
  - `stepby-vue/src/utils/confirmReentrancy.guard.test.ts`（新形状守卫 +3 反例）
  - `stepby-axum/src/common/datetime.rs`（日历日 end 辅助 + 生产接线 +3 测试）
  - 本文档 + 后续 TESTING/CHANGELOG 更新
