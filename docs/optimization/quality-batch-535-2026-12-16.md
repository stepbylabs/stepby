# 质量批次 b535 — GDPR 擦除清理派生登录凭据、命令并发执行守卫隔离与轮询可中断

- 日期：2026-12-16
- 起点：根 `8309acc238c59ad9d14402e6dea24dae50536afa` / 前端 `31e753d4f3c62644c2cb90c287f94801c6cfaffc` / 后端 `9cb54f737c5c72e96aca5b055756585abd7aedac`（三仓 clean）
- 性质：后端 GDPR 匿名化漏清理第三方登录绑定与 WebAuthn 通行密钥（活跃凭据继续留库且外部身份被占住），前端命令执行 composable 共享单票守卫导致并发命令被互相作废、轮询等待不可中断；P1 隐私/安全与 P2 可靠性/用户体验

## 1. 扫描取证

本轮复核历史遗留候选并扫描后端口径工具与前端工具/组合子（`common` 权限缓存、会话归属、令牌绑定、加密值、分页、审计表守卫、用户擦除与私有数据、全局 guard；前端 `utils` 轮询/会话/跨标签/存储/列持久化/树筛选/下载/CSV/剪贴板/打印/校验/时间/备份/回收站/菜单 query/邮件收件人/WebAuthn/遥测/CrossTab/WebSocket，`composables` 最新请求、自动刷新、可见轮询、会话超时、上传中止、热键、导出、图表、命令执行、表格列、收藏、重试锁、脏表单守卫等）：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| 后端 `service/user_erasure_service.rs` 与 `integration_tests/user_erasure.rs` | 匿名化确认文案承诺「即时吊销全部凭据：PAT / 第三方登录绑定 / 在线会话」，报告统计 `sys_oauth_user` 条数，但事务内只更新 PAT 状态并吊销 Redis SSO 令牌；`sys_oauth_user` 绑定行与 `sys_user_credential` 通行密钥行均原样保留，且集成夹具插入第三方绑定后未断言其被删除 | 确认真实缺陷（P1 隐私/安全）：provider_user_id / 认证器名称公钥等可识别信息继续留库；外部身份被已擦除账号永久占住（重新绑定会撞 `bind_taken`）；确认框与实际清理范围不一致 |
| 前端 `composables/useCommandRun.ts` 与测试 | 整个 composable 共用一个 `createLatestGuard()` 实例；`runningCommandIds` 按 commandId 分键设计为允许不同命令并行，但启动命令 B 时 `guard.begin()` 会把在途命令 A 的票据作废，A 仍在服务端执行却静默丢失轮询/终态提示；`invalidate()` 后轮询 `sleep(2000)` 仍须等满一个周期才释放 running 键 | 确认真实缺陷（P2 可靠性/UX）：工作台多命令卡并发执行时先启动命令无终态反馈；关闭/切换后 2 秒内重开同命令误报重复执行 |
| 后端 `common/perm_cache.rs`、`session_owner.rs`、`token_binding.rs`、`encrypted_value.rs`、`page.rs`、`cron_compat.rs`、`sql_dialect.rs`、`extract.rs`、`url_check.rs`、`http_download.rs`、`ws_queue.rs`、`breaker.rs`、`risk_control.rs` 等 | 逐项复核边界、形状锁与回归测试，均为既有已修口径或有意边界 | 未发现新确定缺陷，不改动 |
| 前端工具与组合子（`useFaviconBadge`、`useRetryAfterLock`、`useActivatedEvents`、`latestRequest`、`crossTab`、`apiCache`、`menuQuery`、`deptTree`、`tableColumnPersist`、`stepby` 时间/树工具等） | 逐项复核异常隔离、生命周期与纯函数边界；历史 b495 登记的 `uploadViaRequest` 四消费方生命周期取消经核已由 `useUploadAbort` 落地，`Editor` 公告弹窗也已带 controller.signal | 未发现新确定缺陷，不改动 |
| 前端 `useCommandRun` 横向检索其它 `createLatestGuard()` 调用点 | 其余调用点守卫的是同一逻辑查询的最后一次请求（列表、详情、统计、预览、搜索等），与单票语义一致；仅 `useCommandRun` 在同一实例内允许按 commandId 并行却共用一个 guard | 确认为单点缺陷，按每条 run 独立持闸重构，其它调用点不改 |

## 2. 缺陷取证

- 后端擦除范围不完整：`anonymize_user_locked` 旧事务只做「字段置换 + 停用 + 释放唯一键 + PAT 置停用 + 匿名化 AI 历史」，随后提交；`collect_counts` 统计了 `pat_count`、`sso_binding_count`、`online_session_count` 三类，`sso_binding_count` 在预检报告中展示为将受影响的第三方登录绑定，但事务内没有任何删除或解绑 `sys_oauth_user` 的语句，也没有处理 `sys_user_credential`（WebAuthn 通行密钥）表。结果是：已擦除用户的第三方绑定仍带 `provider_user_id` 并占住外部身份唯一性（同一 GitHub/微信身份再绑定新账号会被拒绝），通行密钥行仍带认证器名称与公钥且被登录页枚举，账号停用只是运行时兜底，不满足「派生活跃凭据清理」与不可逆匿名化语义。集成夹具只断言了 PAT `status='1'`，未请求绑定/密钥表，缺陷因此长期漏检。
- 前端命令守卫共享：`useCommandRun` 旧实现声明 `const guard = createLatestGuard()` 一次，`runAndWatchInner` 每条 run 调用同一 `guard.begin()`。单条命令重复点击由模块级 `runningCommandIds` 拦截，但两条不同 commandId 允许并发（工作台多命令卡）；B 启动后 A 在下一次 `isCurrent` 检查返回无 outcome 的 `{started:true}`，`runAndWatch` 不再调用 `notifyOutcome`，用户看不到 A 的成功/失败提示。`invalidate()` 只调 `guard.invalidate()`，A 的轮询仍睡满 `POLL_INTERVAL_MS` 后才退出，期间模块级 running 键不释放。
- 报告与界面口径：后端 `UserErasureReport` 缺通行密钥计数，确认框只列 PAT、第三方绑定、在线会话三类；若仅静默删除通行密钥，操作员无法知道影响了多少枚密钥。新增 `passkey_count` 并同步 ts-rs 生成类型、中英文确认文案与字段替换，使预检、幂等返回与执行返回同一口径。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 擦除时仅吊销 Redis SSO 令牌，保留绑定与通行密钥行 | 维持旧实现，只在文档说明绑定不再可用 | 不采用：活跃凭据行与 PII 继续留库，外部身份被占住，且与确认文案「吊销第三方登录绑定」不符 |
| B. 擦除事务内物理删除该用户在该租户下的 `sys_oauth_user` 与 `sys_user_credential` 行，并新增 `passkey_count` 报告字段（采用） | 两条 `delete_many` 均并列 `user_id` 与 `tenant_id` 过滤，与字段置换同一事务提交；计数函数走与 PAT/绑定一致的 fail-soft 口径；同步生成类型/确认文案/集成断言/形状锁 | **采用**：彻底清理可识别凭据、释放外部身份唯一性、审计留痕仍保留，且操作员确认框如实展示影响面 |
| C. 擦除直接复用 `user_private_data::purge` 全量删除用户私有表 | 把擦除改为物理删除所有私有数据 | 不采用：会改变既有契约（PAT 需保留停用行、审计留痕保留），且 `user_private_data` 单删/批删路径与该契约已被既有测试锁定 |
| D. 前端禁用不同命令并发（全局单飞） | 把 `runningCommandIds` 改成单一全局 running | 不采用：与按 commandId 互斥的设计和用户预期冲突，降低工作台可用性；并发本身是合理能力 |
| E. 每条 run 自持 guard，统一 `activeRuns` 集合管理，`invalidate()` 作废全部并可立即唤醒轮询等待（采用） | 去掉实例级单 guard；新增 `ActiveCommandRun` 与可取消等待 `waitForNextPoll`，`wake` 在作废时 resolve 并清理定时器，run 结束从集合移除 | **采用**：并发命令各自持有票据互不干扰，卸载/切换能立即收敛并无残留定时器，守卫语义不弱化 |
| F. 轮询等待改成更短固定间隔或忙轮询 | 缩短 `POLL_INTERVAL_MS` | 不采用：增加请求量且仍不能即时响应作废；可唤醒 Promise 更精确且无额外请求 |

## 4. 落地

### F1 GDPR 擦除清理第三方绑定与通行密钥（后端 `service/user_erasure_service.rs`）

- `UserErasureReport` 新增 `passkey_count: u64`（`passkeyCount`），注释同步说明第三方绑定与通行密钥均在执行时删除、四个计数均为 best-effort。
- 新增 `count_passkeys(user_id, tenant_id)` 统计 `sys_user_credential`，读取失败置 `counts_incomplete=true`；`collect_counts` 扩为五元组，预检、已匿名幂等分支、执行分支三处统一返回 `passkey_count`。
- `anonymize_user_locked` 在置换 `sys_user` 字段的同一事务内，按 `user_id` + `tenant_id` 删除 `sys_oauth_user` 绑定与 `sys_user_credential` 通行密钥，记录删除行数日志；提交后报告返回与预检一致的计数。
- 新增单元测试 `erasure_purges_oauth_bindings_and_passkeys_inside_txn`：以 `prod_scan` 掩码查看生产函数体，断言两条 `delete_many` 均位于 `txn.commit()` 之前、各带一次 `TenantId.eq(target.tenant_id)` 过滤，且报告字段含 `passkey_count`。

### F2 擦除集成夹具与断言补齐（后端 `integration_tests/user_erasure.rs`）

- 夹具新增一条 `sys_user_credential` 通行密钥行；断言预检 `report["passkeyCount"] == 1`。
- 执行后断言 `sys_oauth_user` 与 `sys_user_credential` 中该用户的残留行数为 0，防止未来只修报告不修删除。

### F3 命令执行并发隔离与可中断轮询（前端 `composables/useCommandRun.ts`）

- 移除实例级单 guard，新增 `ActiveCommandRun` 接口与 `activeRuns` 集合；每条 `runAndWatchInner` 创建独立 `createLatestGuard()` 并在 `finally` 从集合移除。
- 新增 `waitForNextPoll(run)`：2000ms 定时与 `run.wake` 二选一 resolve，resolve 时清理定时器并置空 wake；`invalidate()` 遍历当前全部 run 执行 `guard.invalidate()` 与 `run.wake?.()` 后清空集合。
- 新增测试「同一实例并发执行两条不同命令互不作废，两条都收敛并各自提示」与「invalidate 立即唤醒轮询等待并释放命令互斥，无需等满一个轮询周期」，保留原有互斥、作废静默、403 快速退出、回调异常隔离等 12 条测试。

### F4 擦除报告类型、确认文案与页面传参（前端类型/国际化/用户管理页）

- `types/api/generated/UserErasureReport.ts` 同步生成 `passkeyCount` 与字段注释（ts-rs 测试导出一致）。
- 中英文 `user.erasure.confirm` 增加通行密钥 `{passkeys}` 计数；`views/system/user/index.vue` 二次确认参数传入 `report.passkeyCount ?? 0`。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端 `cargo test --lib service::user_erasure_service` | **4 passed**，0 failed（含新增形状锁与 ts-rs 导出测试） |
| 后端 `cargo test --lib fail_closed_guard` | **11 passed**，0 failed |
| 后端 `cargo test --lib service::user_private_data::tests` | **5 passed**，0 failed |
| 后端 `cargo clippy --lib --tests -- -D warnings` | EXIT=0，零 warning（含新增集成夹具类型编译） |
| 后端 `cargo test --lib user_private_data` | 5 条单元测试通过；同过滤器命中的 2 条 integration 测试因本机无 Redis（`127.0.0.1:6379` 三次超时）失败，属环境前置不满足；新增 `integration_tests::user_erasure` 断言已随 `--tests` 编译通过，全量环境有 Redis 时执行 |
| 前端 `npm run typecheck` | PASS（零 error） |
| 前端变化面 `npx vitest run src/composables/useCommandRun.test.ts src/i18n/i18n-keys.test.ts src/i18n/locales/i18n.test.ts src/views/system/user/userViewDrawer.test.ts` | **4 files / 72 tests passed**（useCommandRun 14 + i18n-keys 5 + i18n 46 + userViewDrawer 7） |
| 前端 `npx eslint` 改动 5 个源码文件 | EXIT=0，零 warning |
| 前端 `npx prettier --check` 改动 5 个源码文件 | PASS（生成类型注释保持 ts-rs 原格式） |
| 全量测试 | 按「每十轮一次」约定本轮仅跑变化面与影响面，未跑全量；后端 Redis 集成限制已单列记录 |
| 文档门禁与 11 把手工守卫 | 结果见 §8 |
| graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 擦除清理范围 | 后端 `SysOauthUser`、`OAuthUserColumn`、`SysUserCredential`、`sys_oauth_user`、`sys_user_credential`、`user_private_data::purge` 全仓检索 | `user_private_data::purge` 的注册表已包含通行密钥与第三方绑定（单删/批删物理清理路径完整）；`user_erasure_service` 是唯一 GDPR 擦除入口，本轮补上同事务删除与报告计数；其它登录页/绑定流程无需改动，擦除用户仍按停用+绑定不存在 fail-closed |
| 擦除报告计数口径 | 后端 `collect_counts`、`sso_binding_count`、`counts_incomplete` 与前端 `UserErasureReport`、`ssoBindingCount` 检索 | 预检、已匿名幂等、执行三处共用 `collect_counts`，新增 `passkey_count` 后三处同步；前端仅用户管理确认框消费该报告，已补占位与类型，无第二份擦除确认文案 |
| 最新请求守卫并发 | 前端 `createLatestGuard()`、`invalidate()`、`runningCommandIds` 全仓检索 | 绝大多数调用点对应单一逻辑问题的先后请求（列表/详情/统计/预览/搜索），保留 latest 语义；`useCommandRun` 是唯一在单实例内按 commandId 允许并行却共用单 guard 的站点，已改为每条 run 独立持闸并由 `activeRuns` 统一作废 |
| 命令执行消费方 | 前端 `useCommandRun(`、`runAndWatch(`、`invalidate()` 检索 | 消费方仍通过 `runAndWatch` / `invalidate` 接口调用，签名不变；工作台多卡并发路径获得两条独立终态提示，右键菜单与工作台跨实例同命令互斥保持由模块级 `runningCommandIds` 保障 |
| 历史遗留候选 | 前端 `uploadViaRequest`、`useUploadAbort`、`Editor` 公告上传与 `useFaviconBadge` 边界测试检索 | `uploadViaRequest` 四消费方已完成生命周期 controller 接线；`useFaviconBadge` 行为由既有测试锁定且无新确定缺陷，本轮不改 |

## 7. 已知边界

- GDPR 匿名化仍沿用既有契约：保留 `sys_user` 匿名主体与审计留痕，PAT 行仅置停用（`status='1'`）不物理删除；本轮新增清理的是活跃登录凭据（`sys_oauth_user` 第三方绑定、`sys_user_credential` 通行密钥）。SCIM 外部隶属、OAuth 同意记录、用户偏好等非活跃凭据表不在本轮扩大删除范围，避免改变既有 `user_private_data` 契约。
- `counts_incomplete` 仍为四个计数的 fail-soft 汇总；数据库读取失败时计数按 0 返回并置位，不阻断擦除，前端确认框继续提示计数不完整。
- 后端新增的 `integration_tests::user_erasure` 断言需要测试上下文 Redis，本机无 Redis 未能执行；已通过 `cargo clippy --lib --tests -- -D warnings` 完成编译校验，后续全量测试环境（含 Redis）会真实跑通删除与残留断言。
- 前端 `useCommandRun` 的 `invalidate()` 立即唤醒轮询等待并释放互斥，但已经发出的 `store.execute` / `getRun` 网络请求本身不带 AbortSignal，无法在传输层取消；作废后其响应会被票据判票丢弃，且不再发送新的轮询请求。
- 本轮按每十轮一次约定未跑前后端全量测试；历史 `useFaviconBadge` 等仅复核未改动。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`a5154b7583ec398766a6e1406a26ac7f07485385` `fix(backend,b535): purge OAuth bindings and passkeys during user erasure`（2 文件，+154/−14）；后端树 `9fc7b7af4f3d435767a3562912998b046dd00a72`。
- 前端代码提交：`22a1cd903e7fc5580a3a37c95ad985404d077a33` `fix(frontend,b535): isolate concurrent command runs and show passkey erasure count`（6 文件，+133/−52）；前端树 `6ae55856758222b6be33709d5c01fa27a1415792`。
- 根仓文档首次提交：`3cb4541484bca85010ce3d13b5b13ebe775b758b` `fix(b535): purge erasure credentials, isolate command runs and record b535`（本台账 + `CHANGELOG.md` + 两子模块指针 + 悬挂基线，5 文件 +143/−4，树 `251044f505801c4df19e64191be1efb66d75a613`）；本条回填实测值与悬挂审计后做第二次根仓文档提交。
- 文档门禁：根仓首次提交后首跑 `python scripts\run-gates.py --only doc --log _b535_docgate1.log` 为 **6 PASS / 0 FAIL / 1 UNRUN**（docgate 89.8s、dupdoc 1.0s、docdeltasynth 8.4s、docdelta UNRUN 0.2s、metricsdoc 0.6s、docnumsynth 1.4s、docnum 0.2s，共 102s）；`docdelta` 提示需在 `git commit` 前有未提交 `.md` 差异，故写回填段后复跑记录于本条末。
- graphify：根仓首次提交后执行 `graphify update .`（`_b535_graphify.log`），增量重提取 **22/2726** 个扫描文件（AST 缓存 0/55），重建 **45217 nodes / 94642 edges / 1663 communities**（b534 为 45194 / 94602 / 1736）；417 个已保存标签，1663 个社区按 hub 重命名 243 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`、2 个 i18n locale TS 未产出符号；`graphify-out/graph.json` **50,210,467 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：前端提交钩子 lint-staged 产生备份 `d851e084e51265069b4693a746c44e888468a72d`（WIP on main: `31e753d4`），两父为提交前 HEAD `31e753d4f3c62644c2cb90c287f94801c6cfaffc` 与 index `4fa374ca47ab535082b4b500477208bba0db1950`；其树 `6ae55856758222b6be33709d5c01fa27a1415792` 与提交后前端 HEAD 树逐字符相同，`git diff --name-only d851e08 22a1cd90` 输出为空（0 文件）⇒ 备份未携带任何未提交内容。以旧归档 tip `fca05ee41ca9b01a0d99d615aa6108b1a8a050ad` 与该枚为父生成归档包装 `748e009616f6067284c99b4674c408dfd6e9a2d5`，前移 `refs/archive/lint-staged-backups` 并逐枚 `merge-base --is-ancestor` 验证旧 tip、本枚、index 与归档包装均可达；基线 `dispositions` 补入完整 sha 与证据后运行 `python scripts\dangling_audit.py --update-baseline`（archived 段 351 → 352 枚）；终态只读审计：根仓 **11**、后端 **4**、前端 **26**，合计 **41 枚**，无新增不可达提交（EXIT=0）。
- 回填后文档门禁与手工守卫复跑：`python scripts\run-gates.py --only doc --log _b535_docgate2.log` **7 把全 PASS**（docgate 2.7s、dupdoc 0.6s、docdeltasynth 7.1s、docdelta 0.4s、metricsdoc 0.4s、docnumsynth 1.3s、docnum 0.2s，共 13s）；11 把手工文档守卫全部 **EXIT=0**（md_table_guard 545 份、doc_entry_glue_scan 545 份 0 粘连、doc_dup_guard 545 文件 0 红、md_surface 三把同面 545 份、doc_delta_guard 本轮 1 份 .md 新增 4 行删除 3 行 0 缺失/0 抄本、doc_baseline_check 基线一致、n_claim_check 469 份、doc_num_guard 一致、n_ref_check 未在册 0、eol_discipline 三仓 OK）。

## 9. 文件清单

- 修改：`stepby-axum/src/service/user_erasure_service.rs`
- 修改：`stepby-axum/src/integration_tests/user_erasure.rs`
- 修改：`stepby-vue/src/composables/useCommandRun.ts`
- 修改：`stepby-vue/src/composables/useCommandRun.test.ts`
- 修改：`stepby-vue/src/types/api/generated/UserErasureReport.ts`
- 修改：`stepby-vue/src/i18n/locales/zh-CN/system.ts`
- 修改：`stepby-vue/src/i18n/locales/en-US/system.ts`
- 修改：`stepby-vue/src/views/system/user/index.vue`
- 新增：`docs/optimization/quality-batch-535-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（登记 b535 lint-staged 备份处置证据并更新归档基线）