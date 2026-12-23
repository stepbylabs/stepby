# Stepby 后台管理全链路核查优化方案（2026-12-23 b661）

> 本轮性质：承接 b660 §7 的下一优先级 **P2「通知渠道增强候选」→ WebHook 死信治理增强**——给 WebHook 推送记录补齐死信筛选（列表/同步导出/异步导出/预设参数）、一键批量重放死信（写闸内二次确认、父行接管清除死信态、越界 limit 拒绝）与前端入口；同时修复「手动重试后父行 `dead_letter` 永久为 true、UI 仍显示死信、批量重放可能重复投递」的真实缺陷，并顺带清理 `cargo clippy --lib --tests` 暴露的 5 处存量告警。全部为真实实现，无占位/TODO/mock；无 schema/迁移/新权限键变更，主库与 8080 零写入。

## 1. 现状复核、方案比较与同类检索

### 1.1 起点复核与方案选择

b660 收尾后三仓 clean：root `69201e5f0b94ae6545a2f06794e480d080bb8bfc`、stepby-axum `81cd3da65129721f03123e8775b5de59df8dd1dd`、stepby-vue `8261acef0ab1b7348877393a09b08d4490a3d18f`。对 b660 §7 的下一优先级候选比较如下：

| 编号 | 候选 | 价值与改动面 | 取舍 |
| --- | --- | --- | --- |
| A | WebHook 死信治理增强：死信筛选贯通 list/export/异步导出/预设、批量重放复用人工重试写闸、父行接管清除死信态 | 补齐 b658 自动退避重试/死信闭环的最后一公里；复用既有权限键 `system:webHook:log:retry` 与出站 16 permits 闸，不发散外部协议 | **采用**：缺口真实且可离线/隔离全链路验证 |
| B | Alertmanager 入站 receiver → 站内信/WebHook 路由 | 需公开路由、独立 Bearer 鉴权、配置段/配置对账/安全白名单与审计 | 本批不采用：范围与安全评审过重 |
| C | OpenAPI 质量二期（Value 响应具名化、x-perm/x-tenant-scope 元数据） | 契约质量增强 | 暂缓：优先级低于已存在的死信治理缺陷 |

### 1.2 发现的真实缺陷与修复设计

| 缺口/缺陷 | 根因与风险 | 候选与采用 | 落地 |
| --- | --- | --- | --- |
| 手动重试后父行 `dead_letter` 永久为 true | `clear_next_retry` 只清 `next_retry_time`，父行仍被列表显示为死信；后续批量重放/自动调度会再次向第三方投递同一事件 | A 保留父行死信态、仅靠子行成功表达（UI 与批量选择仍误判） vs B 人工接管即清空 `next_retry_time` 并置 `dead_letter=false`，失败态由新建子行承接；采用 B | `clear_next_retry` 更名 `mark_manual_takeover`，清排期同时清死信；同步更新人工重试调用点与形状锁 |
| 批量重放在并发/重复点击下可能重复投递 | 选 id 与出站之间无状态复核，另一路已接管时仍会再发一次 | A 仅按列表读到的 id 直接发 vs B 写闸内重读 `status='1' AND dead_letter AND !payload_truncated` 二次确认，已接管/截断/无 payload/并发 429 计 skipped；采用 B | `retry_logs_report(ids, tid, only_dead_letter)` 统一人工重试与批量重放；重复点击 `selected=0` 不重复出站 |
| 死信筛选只存在于页面/单查询 | `WebHookLogQueryDto` 无 `dead_letter`，列表/同步导出/异步导出/导出预设无法按死信过滤 | A 前端过滤当前页（漏数据、导出不一致） vs B DTO/仓储/服务/异步导出全链路同一判据；采用 B | `WebHookLogQueryDto.dead_letter: Option<bool>`；`find_page_filtered`/`find_all_filtered` 同判据；异步导出筛选解析 `deadLetter` 并断言 |
| 批量重放参数无边界契约 | limit 缺失/越界若静默截断会给出与请求不符的批量结果 | A 静默 clamp vs B 默认 50、硬上限 200，越界 400 并返回中英错误文案；采用 B | `WebHookDeadLetterReplayDto`、`error.web_hook.dead_letter_limit_invalid`、OpenAPI path/schema 与权限表/PROTECTED_ROUTES/oper_log 归类 |
| 存量 clippy 告警（`--tests`） | `mailer_service.rs` 两处 `>= x + 1` 与重复 if 分支、`sys_tenant_service.rs` 两处 `>= x + 1` | 直接按 clippy 建议收敛为 `> x` 与合并无副作用分支，保持断言语义等价 | `cargo clippy --lib --tests -- -D warnings` EXIT=0 |

### 1.3 横向同类检索与影响面

| 修复点 | 检索键 | 四维命中与处置 | 影响面/验证 |
| --- | --- | --- | --- |
| 死信过滤贯通 | `dead_letter`、`WebHookLogQueryDto`、`find_page_filtered`、`find_all_filtered`、`async_export` | 同一判据：列表、同步导出、异步导出、导出预设/筛选解析均用 `dead_letter` 同字段；同一入口：list/export/async-export 三端共享 DTO 与仓储谓词；同一渲染分支：前端推送记录页 `deadLetter` 下拉仅看/排除死信；共享工具：`tenant_scope` 与时间过滤沿用原谓词 | 后端 43 条 WebHook 服务测试通过；异步导出 12 条通过；HTTP 探针 list/export 死信过滤 PASS |
| 批量重放写闸与父行接管 | `retry_logs`、`retry_logs_report`、`mark_manual_takeover`、`webhook_retry_key`、`with_write_guard` | 同一判据：人工重试与批量重放共用 `retry_logs_report`，批量仅在写闸内额外二次确认死信态；同一入口：`POST /monitor/webHook/log/{id}/retry` 与 `POST /monitor/webHook/log/dead-letter/retry` 共用实现；同一渲染分支：前端单行重试与批量重放共享 `useRowActionGuard` 同步重入闸与 `system:webHook:log:retry` 权限；共享工具：出站 16 permits 闸与 SSRF/签名/截断跳过逻辑原样复用 | 新单测 `b661_replay_dead_letters_delivers_once_and_clears_parent_dead_state`、`b661_replay_dead_letters_counts_failure_and_rejects_invalid_limit` 通过；HTTP 探针 20/20（真实出站 1 次、HMAC 校验、二次点击不重复） |
| 前端死信入口与筛选 | `deadLetter`、`replayWebHookDeadLetters`、`useRowActionGuard`、`system:webHook:log:retry` | 同一判据：查询参数/请求/响应类型与后端 DTO 字段一致（`deadLetter`/`limit`）；同一入口：`src/api/system/webHook.ts` 唯一 API 包装；同一渲染分支：`log/index.vue` 死信筛选与重放按钮，i18n 中英同步；共享工具：复用 `checkPermi`/`useRowActionGuard`/分页加载流程 | 守卫测试 `deadLetterReplay.guard.test.ts` 2 passed；受影响 5 个守卫文件 42 passed；typecheck/build/perf-budget/vue-tsc 全 EXIT=0 |
| 权限/审计/文档出口 | `log_replay_dead_letters`、`PROTECTED_ROUTES`、`oper_log`、`docs.rs`、`openapi_route_audit.py` | 同一判据：新路由入权限表、受保护清单、oper_log 业务类型与 OpenAPI path/schema；同一入口：路由唯一注册；同一渲染分支：无；共享工具：`openapi_route_audit` 声明=出口=481/481、link-audit 路由 493/API 407 基线刷新（新增 1 路由 + 1 前端调用） | `middleware::permission::tests` 61 passed、oper_log 归类 1 passed、`docs::tests` 4 passed；静态矩阵 39 节 EXIT=0 |
| clippy 存量告警同类扫描 | `>= .*+ 1`、`if_same_then_else`（`cargo clippy --lib --tests`） | 同一判据：断言等价改 `>`，重复分支合并；同入口：仅测试代码与测试 SMTP 桩；共享工具：无生产逻辑变化 | clippy `--lib --tests` EXIT=0；定向测试通过 |

## 2. 本轮改动文件与实现

| 仓库 | 文件 | 改动 |
| --- | --- | --- |
| stepby-axum | `src/service/sys_web_hook_service.rs` | DTO 增加 `dead_letter: Option<bool>`；新增 `WebHookDeadLetterReplayDto`（`hookId/eventType/beginTime/endTime/limit`）与 `DeadLetterReplayResult {selected,succeeded,failed,skipped}`；`replay_dead_letters` 选可重试死信 id 并委托 `retry_logs_report(ids, tid, true)`；`retry_logs_report` 写闸内二次确认死信态、429/已接管计 skipped；`mark_manual_takeover` 清排期并清死信；新增 3 条单测并更新形状锁 |
| stepby-axum | `src/repository/sys_web_hook_log.rs` | `find_page_filtered`/`find_all_filtered` 增加 `dead_letter` 过滤；新增 `find_dead_letter_ids_filtered`（同租户谓词，id 升序）；`mark_manual_takeover` |
| stepby-axum | `src/handler/sys_web_hook_handler.rs` | 新增 `log_replay_dead_letters` handler，返回统一 `AjaxResult<DeadLetterReplayResult>`，limit 越界 400；导出 DTO 传 `dead_letter` |
| stepby-axum | `src/router/sys_web_hook_router.rs` | 注册 `POST /monitor/webHook/log/dead-letter/retry` |
| stepby-axum | `src/middleware/permission.rs`、`src/middleware/oper_log.rs` | 新路由登记权限表、`PROTECTED_ROUTES`（复用 `system:webHook:log:retry`）与 oper_log 业务类型测试 |
| stepby-axum | `src/docs.rs`、`locales/zh-CN.yml`、`locales/en-US.yml` | OpenAPI path 与 `WebHookDeadLetterReplayDto`/`WebHookDeadLetterReplayResult` schema 导出；中英错误文案 `error.web_hook.dead_letter_limit_invalid` |
| stepby-axum | `src/service/async_export_service.rs` | 异步导出筛选解析断言增 `deadLetter` 验证 |
| stepby-axum | `src/service/mailer_service.rs`、`src/service/sys_tenant_service.rs` | 收敛 clippy `int_plus_one` 与 `if_same_then_else` 存量告警（断言语义等价，不改生产逻辑） |
| stepby-vue | `src/types/api/system/webHook.ts`、`src/api/system/webHook.ts` | `deadLetter?: boolean`、`WebHookDeadLetterReplayParams/Result`、`replayWebHookDeadLetters` |
| stepby-vue | `src/views/system/webHook/log/index.vue`、`src/i18n/locales/{zh-CN,en-US}/system.ts` | 死信状态下拉（仅看死信/排除死信，clearable）、「重放死信」按钮（loading、复用 retry 权限、确认与同步重入闸、传 hookId/eventType/beginTime/endTime/limit=50、结果消息与刷新）；中英 i18n |
| stepby-vue | `src/views/system/webHook/log/deadLetterReplay.guard.test.ts` | 新增静态守卫测试（2 tests），含反例夹具证明非恒真 |
| root | `scripts/link-audit-baseline.json` | 基线刷新 tables 69 / routes 493 / apis 407 / pages 135（新增 1 路由 + 1 前端调用方，L1/L2 仍为 0） |
| root | 本报告、主台账 §70、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md` | 文档与测试口径 |

> 未改任何 schema/迁移/权限键/实体；新增接口复用既有权限键；`mark_manual_takeover` 复用现有 `dead_letter`/`next_retry_time` 列语义。

## 3. 实体表 → 后端 → 前端与前端 → 实体表影响面复核

- 实体表：`sys_web_hook_log` 的 `dead_letter` / `next_retry_time` / `payload_truncated` / `status` / `source` 语义均沿用 b658 已建列，无迁移；`db_state_audit` 对 71 张表检查 CRIT 0 / WARN 1 / INFO 5（与 b659/b660 基线一致）。写路径：人工重试/批量重放均经 `mark_manual_takeover` 清父行排期与死信态，子行由 `deliver_body_with_retry` 落库（`source='retry'`，带重试计数），失败态由子行承接，不再让父行永久死信。
- 后端链路：handler（新 `log_replay_dead_letters`、导出 `dead_letter`）→ service（`replay_dead_letters`/`retry_logs_report`/导出筛选）→ repository（`find_dead_letter_ids_filtered`/`find_*_filtered`/`mark_manual_takeover`）→ entity（无改动）；`tenant_scope` 同谓词、租户越权 403、租户非 Active 门禁、载荷截断 fail-closed、出站 16 permits 闸与 SSRF/签名均保持。
- 前端链路：`log/index.vue` 查询参数 `deadLetter` → `getWebHookLogList` → 后端 list；导出表单带 `deadLetter`；重放按钮 → `replayWebHookDeadLetters` → 新 POST；结果刷新列表。`view_reachability_scan --strict` 152/152；`link-audit` 69/493/407/135（L0/L1/L2 = 0）。
- 中间层：权限（复用 `system:webHook:log:retry`，已入权限表/PROTECTED_ROUTES）、审计（oper_log 业务类型归类测试）、OpenAPI（path+schema 导出，运行面 481/481）、i18n 中英同步。

## 4. 十轮循环核查记录

| 轮次 | 方向 | 实际检查与发现 | 处置与结果 |
| --- | --- | --- | --- |
| R1 | 起点与候选比较 | 对比 A 死信治理 / B Alertmanager receiver / C OpenAPI 二期；确认 A 可离线闭环且存在真实缺陷（手动重试父行死信不清理） | 采用 A；明确不发散外部协议与配置段 |
| R2 | 后端读写闭环复核 | 排查 `clear_next_retry` 调用点、`retry_logs` 与自动重试/批量重放共用路径；发现父行死信态残留与写闸外选择风险 | 改为 `mark_manual_takeover` 清死信；批量重放写闸内二次确认；`retry_logs` 委托唯一实现 |
| R3 | 筛选贯通全链路 | 对照 list/export/异步导出/导出预设 DTO 与仓储/服务；确认仅加 DTO 不够，需仓储过滤与异步导出解析同步 | `dead_letter` 贯通 4 处；新增异步导出断言与后端过滤/租户隔离单测 |
| R4 | 边界与异常契约 | 检查 limit 缺失/0/201、截断载荷、无 payload、无 hook、并发 429、租户越权/非 Active | 默认 50、上限 200、越界 400；截断/无 payload/并发 429 计 skipped；保留 403 与租户门禁 |
| R5 | 权限/审计/OpenAPI | 新路由权限键、受保护清单、oper_log 归类、OpenAPI path/schema 与声明出口 | 全部补齐；`docs::tests` 4 passed、permission 61 passed、oper_log 1 passed |
| R6 | 后端定向测试首轮与形状锁 | WebHook 服务测试与形状锁；旧形状锁指向旧实现切片导致一次失败，修正指向 `retry_logs_report` 并断言 `retry_logs` 委托 | 最终 `sys_web_hook_service::tests` **43 passed**、形状锁 1 passed，定向合计 **121 passed / 0 failed** |
| R7 | 前端入口与守卫 | 对照类型/API/页面/i18n；补死信筛选、重放按钮、确认/重入闸与静态守卫（含反例夹具） | typecheck EXIT=0；受影响 5 文件 **42 passed**（含守卫 2 passed）；ESLint/Prettier/build:prod/perf-budget/vue-tsc 全 EXIT=0 |
| R8 | 格式/静态质量/构建 | `cargo fmt --check` 与 `cargo clippy --lib --tests -D warnings`；clippy 暴露 5 处存量 `--tests` 告警（mailer 3、sys_tenant 2） | 按建议等价收敛；复跑 `cargo clippy --lib --tests -- -D warnings` **EXIT=0**；`cargo build --offline` **EXIT=0** |
| R9 | 静态矩阵与文档门禁 | 39 节静态脚本首跑 link-audit 计数漂移（routes 492→493、apis 406→407，因新增 1 路由 + 1 前端调用） | 刷新 link 基线并复跑 PASS；其余 38 节原样 PASS；文档门禁/手工守卫见 §5 |
| R10 | 隔离 HTTP 探针与收尾 | 独立 SQLite + 18096 后端 + 18097 收件桩：OpenAPI、过滤、空参数归一、limit 越界、导出 xlsx、批量重放真实出站 1 次 HMAC、父行清死信、子行落库、二次点击 selected=0 | 首跑夹具缺陷（hook 订阅 login.success 导致登录事件也在桩里、schema 名写错）修正后 **20/20 PASS**；三仓提交/clean/gitlink 见 §6 |

## 5. 验证结果汇总（真实输出）

| 验证项 | 命令/材料 | 结果 |
| --- | --- | --- |
| 后端定向单测 | WebHook 服务 43 + docs 4 + permission 61 + oper_log 1 + async_export 12 | **121 passed / 0 failed**；`_logs/b661_backend_targeted.log` |
| WebHook 形状锁 | `webhook_retry_is_guarded_before_delivery` | **1 passed / 0 failed**；`_logs/b661_backend_shape_lock.log` |
| 格式/静态检查/构建 | `cargo fmt --all -- --check`、`cargo clippy --lib --tests -- -D warnings`、`cargo build --offline` | **均 EXIT=0**；日志 `_logs/b661_fmt_check.log`/`b661_clippy.log`/`b661_build.log` |
| 前端类型/单测/构建 | `npm run typecheck`、受影响 5 守卫文件、ESLint/Prettier、`npm run build:prod`、perf-budget、check-vuetsc | **全部 EXIT=0**；受影响守卫 **42 passed / 0 failed**（含新增 `deadLetterReplay.guard.test.ts` 2 passed）；首屏 JS 447/480KB、CSS 36.7/40KB、全部 JS 1936.6/1950KB、单 chunk 258.1/300KB；`_logs/b661_vue_checks.log`/`b661_vue_related_guards.log` |
| 隔离 HTTP 运行态探针 | `_logs/b661_probe_prep.py` + `_logs/b661_probe.py`（独立 SQLite + `127.0.0.1:18096`，收件桩 18097） | **20/20 PASS**：OpenAPI 426 paths / 481 operations / 517 schemas / 693 refs（悬空 0、operationId 唯一）、deadLetter 过滤、空参数归一、limit 0/201→400、export xlsx、批量重放计数 1/1/0/0、真实出站 1 次带 HMAC、父行 deadLetter=false/无 nextRetryTime、子行 retry 成功、二次重放 selected=0 且不出站；`_logs/b661_http_probe.json`/`b661_probe_out.txt`；探针进程已停止，主库与 8080 零写入 |
| 静态审计矩阵 | `_logs/b661_run_static.ps1` | **39 节全部 EXIT=0**；OpenAPI 481/481/410 无文档 0、link 69/493/407/135 L0/L1/L2=0（基线刷新原因：新增 1 路由 + 1 前端调用）、view 152/152、metrics 53 族/58 token、db_state 71 表 CRIT 0/WARN 1/INFO 5、recovery_gap 未定性 0；`_logs/b661_static_audits.log` |
| 文档门禁 | `python scripts/run-gates.py --only doc --log _logs/b661_gates_doc.log` | **PASS 7 / FAIL 0 / UNRUN 0**（54s，EXIT=0；首跑暴露新增 DTO 注释 `params[endTime]` 的 rustdoc 未解析链接，改为反引号后复跑通过）；`_logs/b661_gates_doc.log` |
| 手工守卫 | `_logs/b661_run_guards.ps1` | **11 项全部 EXIT=0**（md_table/doc_heading/eol/doc_entry_glue/doc_dup/doc_num/n_claim/n_ref/md_surface/doc_baseline/doc_delta）；`_logs/b661_manual_guards.log` |
| Graphify | `graphify update .` | **EXIT=0**（`_logs/b661_graphify.log`：51160 nodes / 107485 edges / 1810 communities，产物不入库） |
| 悬挂提交审计 | `python scripts/dangling_audit.py` | 提交前 **EXIT=0**（20 枚与基线一致无新增、archived 430 枚核对通过，`_logs/b661_dangling_pre.log`）；提交后见 §6 |
| UNRUN 边界 | 本机无 Redis（127.0.0.1:6379 不可达）→ 依赖 Redis 的集成测试套件未运行；真实外部 SMTP/第三方 WebHook 服务、Docker/Helm/浏览器等外部环境未纳入本批 | 不 mock、不宣称通过；仅报告已完成离线与隔离实测 |

## 6. 收尾校验与提交

- 文档门禁：`python scripts/run-gates.py --only doc --log _logs/b661_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0**（54s，EXIT=0）；11 项手工守卫 `_logs/b661_manual_guards.log` 全部 **EXIT=0**。
- 静态矩阵：`_logs/b661_static_audits.log` 39 节全部 **EXIT=0**（OpenAPI 481/481/410 无文档 0、link 69/493/407/135 L0/L1/L2=0、view 152/152、db_state 71 表 CRIT 0/WARN 1/INFO 5、recovery_gap 未定性 0）。
- Graphify：`graphify update .` **EXIT=0**（`_logs/b661_graphify.log`：51160 nodes / 107485 edges / 1810 communities，产物不入库）。
- 悬挂审计：提交前 **EXIT=0**（20 枚与基线一致无新增、archived 430 枚核对通过，`_logs/b661_dangling_pre.log`）；提交后首跑发现 stepby-vue 2 枚 lint-staged 备份（`dbba2368`/`b1d17244`，tree 均为 `ea177520462d1da75dd91e8b7c167396cb2a30aa` = HEAD `5d2ea623` 整树、`git diff --stat` 为空，内容已全部落地）；按 b658 先例在 stepby-vue 执行 `git reflog expire --expire=now --all` + `git gc --prune=now` 清理后复跑 **EXIT=0**（合计 20 枚、无新增，`_logs/b661_dangling_post.log`）。
- 三仓提交：stepby-axum **`fcc16b2f930198ccc2c3626f72b1cfd5d7c6eaef`**（13 files，+673/-31）；stepby-vue **`5d2ea623b3ce4f36981071f59c94ab1b5c55dee7`**（6 files，+215/-5）；root 文档提交 **`74606c783b5a50b4517369e9f7f9de551c4c7d86`** + 本收尾记录补提交（最终 HEAD 见 `_logs/b661_git_verify.log`）。三仓 worktree clean、stash 为空，root `git ls-tree HEAD stepby-axum` / `stepby-vue` 与子仓 HEAD 一致。
- 三仓收尾顺序：先 stepby-axum（代码 + testing-guide），再 stepby-vue（代码 + 测试），最后 root（报告/主台账/CHANGELOG/link 基线/gitlink）；ignored 日志与探针脚本不入库。

## 7. 结论与后续优先级建议

本轮完成 b660 §7 的 P2「通知渠道增强候选」中的 WebHook 死信治理增强：死信筛选贯通列表/同步导出/异步导出/预设；新增一键批量重放死信接口（默认 50、上限 200、越界 400；写闸内二次确认；父行接管清死信态）；修复手动重试后父行永久死信导致重复投递的真实缺陷；前端补齐死信筛选、重放按钮/确认/重入闸与中英文案；顺带收敛 5 处存量 clippy 告警。无 schema/迁移/新权限键变更，主库与 8080 零写入。

下一批优先级建议：

1. **P1：运行态与 UNRUN 项 CI 化**——具备 Docker/Redis/Helm/浏览器与 `STEPBY_TEST_USER` 的环境刷新全量 deep-e2e 数据集并运行 UNRUN 门禁；不 mock。
2. **P2：Alertmanager 入站 receiver / 告警通知路由模板**——需公开路由、独立 Bearer 鉴权、配置段对账与安全白名单评审，建议单独批次设计。
3. **P3：OpenAPI 质量二期**——将 `serde_json::Value` 响应逐步收敛为具名 VO，补充权限/租户元数据与生成式客户端契约测试。
4. **P3：通知渠道真实外部验证**——真实 SMTP 商与第三方 WebHook 接收方联调（需外部环境与凭据，不以 mock 替代）。