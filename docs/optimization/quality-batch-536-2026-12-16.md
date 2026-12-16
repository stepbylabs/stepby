# 质量批次 b536 — HTTP 调试器跨源重定向凭据隔离与超时预算、最近访问与菜单收藏跨实例共享

- 日期：2026-12-16
- 起点：根 `edcb9b0a29fe9376aae1d486d6087fe4f101be7d` / 后端 `a5154b7583ec398766a6e1406a26ac7f07485385` / 前端 `22a1cd903e7fc5580a3a37c95ad985404d077a33`（三仓 clean）
- 性质：后端 HTTP 调试代理跨源重定向继续转发用户凭据头、客户端管理头可被伪造、非法头静默丢失、重定向链总超时失真与出网读体失败错误分类不一致；前端最近访问与菜单收藏多实例各持快照导致互相覆盖与清空后复活；P1 安全与 P2 正确性/可靠性/用户体验

## 1. 扫描取证

本轮复核历史遗留候选并扫描后端 HTTP 调试代理与出网重定向链路、前端布局层与工作台共享状态组合子（`service/sys_http_debug_service.rs`、`common/outbound_client.rs`、`service/event_outbox_service.rs`、`handler/sso_handler.rs`、`service/sys_web_hook_service.rs`；前端 `composables/useRecentViews.ts`、`useMenuFavorites.ts`、`layout/index.vue`、`layout/components/Navbar.vue`、`views/workbench/index.vue` 及相关组合子）：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| 后端 `service/sys_http_debug_service.rs` 手动重定向循环 | 旧实现每一跳调用 `apply_headers` 原样重放全部用户自定义请求头，未区分同源与跨源；A 站 302 到 B 站（或 https 降到 http、换端口）时 `Authorization`、`Cookie`、`X-Api-Key`、`X-Auth-Token` 等凭据随请求泄露给下一源 | 确认真实缺陷（P1 安全）：跨源重定向凭据头泄露 |
| 同一文件 `HOP_BY_HOP_HEADERS`、`apply_headers` 与 `precheck` | 逐跳过滤表只有 9 项，不含客户端管理头 `content-length`；用户填写的 `Content-Length` 会与实发 body 冲突，301/302 转 GET 后仍携带旧长度；非法头名或头值在 `apply_headers` 解析失败时被直接跳过，响应少头且无提示 | 确认真实缺陷（P2 正确性/UX）：客户端管理头可伪造且非法头被静默丢弃 |
| 同一文件重定向超时、读响应体失败与 `transport_error` | 每跳各调用 `.timeout(timeout)`，5 跳可把 10 秒总超时拉长到 60 秒以上并长期占用并发闸；`read_capped_bytes` 失败走 `ServiceError::bad_request`（400），与其它出网失败返回 200 加 `error` 字段相矛盾；失败构造 `transport_error` 的 `redirected` 恒为 0 | 确认真实缺陷（P2 可靠性/错误分类）：总超时失真、读体失败误归 400、重定向计数不保真 |
| 前端 `useRecentViews.ts`、`useMenuFavorites.ts` 与三个消费方 | 两个组合子各自在每次调用时 `ref(load...)` 并各自注册用户 watcher；`layout/index.vue` 的 `router.afterEach` 使用一份实例记录访问，`Navbar.vue` 与 `views/workbench/index.vue` 各持独立快照；布局层新访问不进入已挂载 Navbar，工作台清空后布局层下一次写入把旧列表整份写回复活；收藏在 Navbar 与工作台之间互不可见增删清空 | 确认真实缺陷（P2 可靠性/一致性）：多实例状态互相覆盖与清空后复活 |
| 后端其余重定向跟随点与前端其余本地状态组合子 | `outbound_client::delivery_redirect` 与 `event_outbox_service` 已限定同主机并拒绝 https 降 http；`sso_handler` 与 `sys_web_hook_service` 使用 `Policy::none()` 不跟随；前端 `useSearchPersistence` 按页面 key 单实例消费、`useColumnPreferences` 与 `useTableColumns` 走共享 settings store、`useFaviconBadge` 已聚合实例计数 | 未发现第二处同类缺陷，不改动 |

## 2. 缺陷取证

- 跨源重定向凭据头泄露：旧 `execute` 在手动逐跳跟随重定向时，把用户为初始源填写的请求头集合原样应用到下一跳请求。只要重定向目标在 scheme、host 或有效端口任一维度变化，源站返回的 `Location` 就能诱导调试代理把用户的凭据头带到第三方或明文端点；出站响应返回前没有任何剥离提示，用户也看不到下一跳实际收到的头集合。旧过滤表只排除 hop-by-hop 头，没有凭据头判定，也没有跨源判定。
- 管理头伪造与静默丢头：旧 `HOP_BY_HOP_HEADERS` 未包含 `content-length`，而 reqwest 构建请求时用户自定义头可以覆盖管理字段或与 body 长度冲突；301/302 把方法改为 GET 后仍携带旧长度会构造非法请求。`apply_headers` 对 `HeaderName::from_bytes` 或 `HeaderValue::from_str` 失败的头直接 `continue`，用户看到响应少头却不知道是填写字符非法，无法排障。
- 超时预算与错误分类：旧循环每跳重新以完整 `timeout` 设置请求超时，跳数上限乘以单跳超时成为事实上的总等待上限，长时间占用并发闸并让用户误以为总超时设置失效。响应体读取失败走 `ServiceError::bad_request` 返回 400，而连接失败、超时、TLS 错误等其它出网失败均返回 200 与 `error` 字段；前端按 HTTP 200 的传输错误卡片展示，读体失败却显示成输入非法。`transport_error` 旧签名不接收 `redirected`，所有失败响应都把已跟随跳数报 0。
- 前端多实例快照：`useRecentViews` 与 `useMenuFavorites` 旧实现把列表声明在函数体内，每次调用产生独立 `ref` 与独立用户切换 watcher。布局层的 `router.afterEach`、`Navbar` 和工作台分别调用后各自持有互不相干的列表：布局层记录的访问不会出现在已挂载的 Navbar 与工作台；工作台执行清空只清自己实例与存储，布局层下一次 `recordVisit` 用旧内存列表整份写回，刚清掉的记录复活；菜单收藏的增删清空在 Navbar 与工作台之间同样互不可见。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 跨源重定向只保留安全方法，失败时直接报错不跟随 | 检测到跨源就停止跟随并返回提示 | 不采用：调试代理的常见用途就是跟随公开重定向，直接中断降低可用性；用户需要的仍是可跟随且不泄露凭据 |
| B. 跨源时剥离按名称识别的凭据类头并永久记住已离源状态（采用） | 新增 `is_cross_origin` 比较 scheme、host 与有效端口，新增 `is_sensitive_redirect_header` 覆盖 `auth`、`cookie`、`token`、`api-key`、`apikey`、`secret`、`password`、`signature` 等凭据类名称；循环维护 `strip_credentials`，第一次离源后后续每跳都剥离，普通业务头继续转发 | **采用**：覆盖常见凭据且不误伤 `Accept`、`Content-Type`、`X-Trace-Id` 等业务头；回到原源也不重新附带凭据，避免来回跳转把凭据二次泄露 |
| C. 跨源重定向剥离全部用户自定义头 | 离源后只保留核心请求头 | 不采用：会破坏依赖自定义跟踪头或内容协商头的合法调试场景，影响面过大 |
| D. 仅在前端提示用户重定向会丢失凭据 | 保持后端原样，只在界面标注 | 不采用：凭据已经发出给第三方，提示无法挽回泄露 |
| E. `Content-Length` 加入 hop-by-hop 过滤表并在预检阶段拒绝非法头（采用） | 常量扩为 10 项，每跳统一过滤；`precheck` 对非空名称头校验 `HeaderName` 与 `HeaderValue`，非法返回 400 并指明请求头格式非法，空名称行仍按未填写跳过 | **采用**：管理字段始终由 HTTP 客户端生成，非法输入在发请求前反馈，避免静默丢头 |
| F. 每跳仍用完整超时，仅在达到跳数上限时汇总错误 | 保持单跳超时设置 | 不采用：总等待仍随跳数线性放大，无法兑现用户填写的总超时上限 |
| G. `deadline = start + timeout` 每跳取剩余预算，读体失败改走出网错误（采用） | 每跳用 `checked_duration_since` 计算剩余时间并传入 `.timeout(remaining)`，预算耗尽返回 `transport_error`；`read_capped_bytes` 失败返回 `transport_error` 并保留 `OutboundGuard` 失败结局；`transport_error` 签名增加 `redirected` | **采用**：总超时真实封顶，所有出网失败统一返回 200 与 `error` 字段并如实报告已跟随跳数 |
| H. 前端每个消费方继续各自持有 ref，只额外监听 storage 事件同步 | 保留实例状态，用 `storage` 事件桥接 | 不采用：同页多实例不会触发 `storage` 事件，且竞态写回仍会复活清空记录 |
| I. 模块级共享 ref 加单例用户 watcher 懒启动（采用） | `sharedRecentViews` 与 `sharedFavorites` 作为模块级单例列表，单例 watcher 在用户 id 变化时重载，所有实例读写同一份列表；测试导出重置函数停止 watcher 并清空单例 | **采用**：布局层、Navbar 与工作台实时看到同一列表，清空不会被旧快照复活，测试可隔离 |

## 4. 落地

### F1 跨源重定向剥离凭据头（后端 `service/sys_http_debug_service.rs`）

- 新增 `is_cross_origin(current, next)`：比较 scheme、host 与由 url crate 归一化后的有效端口，任一变化即判定跨源（含 https 降 http 与换端口）。
- 新增 `is_sensitive_redirect_header(name)`：匹配名称含 `auth`、`cookie`、`token`、`api-key`、`apikey`、`secret`、`password`、`signature` 的凭据类头，覆盖 `Authorization`、`Cookie`、`X-Api-Key`、`X-Auth-Token`、`X-Stepby-Signature` 等常见写法。
- 重定向循环维护 `strip_credentials`，第一次离开初始源后置为真并保持到结束；`apply_headers` 重构为自由函数 `(req, headers, strip_credentials)`，先过滤 hop-by-hop 头，再在需要时过滤凭据类头；`Accept`、`Content-Type`、`X-Trace-Id` 等业务头继续转发。
- 新增单测 `cross_origin_detects_scheme_host_and_port_changes`、`sensitive_redirect_header_names_cover_common_credentials`、`cross_origin_redirect_strips_credentials_but_keeps_business_headers`、`same_origin_redirect_keeps_explicit_user_credentials`，锁定跨源剥离、同源保留与业务头转发。

### F2 管理头过滤与非法请求头预检（后端 `service/sys_http_debug_service.rs`）

- `HOP_BY_HOP_HEADERS` 由 9 项扩为 10 项，加入 `content-length`，与 `host`、`connection` 等管理字段一起在每一跳过滤，避免伪造长度与转 GET 后残留旧长度。
- `precheck` 对非空名称的请求头校验 `HeaderName::from_bytes`（转小写）与 `HeaderValue::from_str`，非法时返回 400「请求头格式非法（名称或值包含不允许的字符）」；空名称行仍按未填写跳过，与前端过滤口径一致。
- 扩展 `hop_by_hop_filtered` 验证 `Content-Length` 被过滤；新增 `precheck_rejects_malformed_headers_instead_of_silently_dropping_them`。

### F3 重定向链总超时预算与出网失败分类（后端 `service/sys_http_debug_service.rs`）

- `execute` 在开始时计算 `deadline = start + timeout`，每跳请求用 `deadline.checked_duration_since(Instant::now())` 作为 `.timeout(remaining)`；预算耗尽返回 `HttpDebugVo::transport_error`，文案为「请求超时：超过总超时上限」。
- `read_capped_bytes` 失败由 `ServiceError::bad_request` 改为 `HttpDebugVo::transport_error(...)`，保留 `OutboundGuard` 的失败结局，使所有出网失败统一返回 200 与 `error` 字段。
- `transport_error` 签名由 `(msg, start)` 扩为 `(msg, start, redirected)`，全部调用点带当前 `redirected`（缺客户端分支传 0），失败响应保留已跟随跳数；同步改写模块头文档说明跨源剥离凭据、客户端管理字段与总超时预算。
- 扩展 `transport_error_shape` 验证 `redirected=2`。

### F4 最近访问与菜单收藏跨实例共享（前端 `composables/useRecentViews.ts`、`useMenuFavorites.ts`）

- 两个组合子改为模块级共享 `sharedRecentViews` 与 `sharedFavorites` ref，所有调用实例读写同一份列表；模块级单例用户切换 watcher 通过 `ensureSharedRecentViews` 与 `ensureSharedFavorites` 懒启动并保存 `stopUserWatcher`，用户 id 变化（含登出清空 id）时由 watcher 或 `sharedUserId !== currentUserId()` 同步重载。
- `currentUserId` 返回类型改为 `string | number`，读取 `useUserStore().id`，修复空 id 与数字 id 的类型不匹配。
- 为测试隔离导出 `__resetRecentViewsForTest()` 与 `__resetMenuFavoritesForTest()`，停止 watcher 并清空共享 ref 与记录的用户 id；两个测试文件在 `beforeEach` 调用。
- `useRecentViews.test.ts` 新增「shares one live list across instances so a clear cannot be resurrected (b536)」，验证实例间实时同步、清空共享、后续记录不复活旧项且最后一次写入存储仅保留新项；`useMenuFavorites.test.ts` 新增「shares one live list across instances for add/remove/clear (b536)」，验证增删清空跨实例一致及落盘一致。

### F5 判据与文档同步

- 后端新增 5 条单测并扩展 2 条既有单测，单元测试模块由 8 条增至 13 条；前端两个组合子测试文件新增跨实例用例并保留原有全部用例。
- 模块头文档与代码注释同步说明跨源剥离凭据、客户端管理字段、总超时预算与读体失败分类；台账与 CHANGELOG 记录本批缺陷、方案与实测值。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端 `cargo test --lib sys_http_debug_service` | **13 passed**，0 failed，3251 filtered out（含新增 5 条与扩展 2 条） |
| 后端 `cargo clippy --lib --tests -- -D warnings` | EXIT=0，零 warning |
| 前端 `npm run typecheck` | PASS（EXIT=0） |
| 前端 `npx vitest run src/composables/useRecentViews.test.ts src/composables/useMenuFavorites.test.ts src/views/workbench/workbenchRender.test.ts` | **3 files / 34 tests passed**（useRecentViews 13 + useMenuFavorites 18 + workbenchRender 3） |
| 前端 `npx eslint --max-warnings=0` 改动 4 文件 | EXIT=0，零 warning |
| 前端 `npx prettier --check` 改动 4 文件 | PASS（EXIT=0） |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量；本机无 Redis 的环境限制沿用既有记录 |
| 文档门禁与 11 把手工守卫 | 结果见 §8 |
| graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 后端手动跟随重定向 | 后端 `redirect::Policy`、`Policy::none`、`redirected`、`is_redirection`、`sys_http_debug_service` 全仓检索 | 仅 `sys_http_debug_service` 手动逐跳跟随并重放用户自定义头；`outbound_client::delivery_redirect` 与 `event_outbox_service` 的投递族重定向守卫此前已修（同主机才跟、https 降 http 拒绝）；`sso_handler` 与 `sys_web_hook_service` 使用 `Policy::none()` 不跟随，无第二处需改 |
| 后端出站请求头过滤与预检 | 后端 `HOP_BY_HOP_HEADERS`、`apply_headers`、`HeaderName::from_bytes`、`HeaderValue::from_str`、`content-length` 检索 | 只有 HTTP 调试代理接受用户任意请求头并过滤管理头，`Content-Length` 与非法头预检已统一收口到该模块；其它出网调用由程序构造请求头，不接收用户原始头列表 |
| 前端跨实例本地列表状态 | 前端 `ref(load`、`watch(() => useUserStore`、`localStorage` 持久化组合子全仓检索 | `useRecentViews` 与 `useMenuFavorites` 是仅有的两个在多个已挂载组件间共享且各自持有加载快照的列表；`useSearchPersistence` 按页面 key 单实例消费，`useColumnPreferences` 与 `useTableColumns` 走共享 settings store，`useFaviconBadge` 已做模块级实例聚合 |
| 前端消费方接口 | 前端 `useRecentViews(`、`useMenuFavorites(`、`recordVisit`、`clearRecentViews` 检索 | 布局层、Navbar 与工作台继续使用原导出接口，签名不变；改为共享后无需修改消费方即可获得跨组件实时一致行为 |
| 历史遗留候选 | 后端 `delivery_redirect`、`event_outbox_service`、前端 `useSearchPersistence`、`useColumnPreferences`、`useFaviconBadge` 复核 | 均已有对应守卫或共享口径测试，本轮未发现新确定缺陷，不改动 |

## 7. 已知边界

- 跨源剥离按凭据类名称识别，不会解析每个头的语义；自定义非凭据名称但实际承载凭据的头不在识别范围，需使用常见凭据命名或避免跨源使用。初始请求与同源重定向仍保留用户显式填写的全部非管理头，以兼容同源鉴权调试。
- 一旦离源即永久进入剥离状态，即使后续跳回到初始源也不重新附带凭据；这是有意的防回跳泄露边界，往返重定向场景下凭据不会二次发送。
- `content-length` 始终由 HTTP 客户端按实发 body 生成，用户填写的值被忽略；非法头名或头值在预检返回 400，不再静默丢弃。
- 总超时预算覆盖整条重定向链的请求发送与响应等待，预算在跳间耗尽返回传输错误且不再发下一跳；已经读到的响应体仍受 `MAX_BODY_BYTES` 截断且总长度计数保真。
- 前端共享单例在用户切换时重载列表；模块级 watcher 在应用生命周期内常驻，测试通过导出重置函数隔离。同一用户多标签页之间的存储同步仍沿用既有跨标签机制，不在本轮扩大范围。
- 本轮按每十轮一次约定未跑前后端全量测试；后端 Redis 集成测试本机无 Redis 未能执行。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`1c9f50f4d02796de22f08f263a672102164ec4a3` `fix(backend,b536): harden HTTP debugger redirect headers and timeout budget`（1 文件，+307/−40）；后端树 `92d858354d4b777f026d8160aafdd9641a776f65`。
- 前端代码提交：`9105ef02d0d8a3b7f8b23fccc1441369994171fd` `fix(frontend,b536): share live recent views and menu favorites across instances`（4 文件，+117/−19）；前端树 `a529d7b5938fc75d40fe9250cf0e431c57843513`。
- 根仓文档首次提交：`e0c08519f2e1382ca98ceb2f14e116b390915e96` `fix(b536): harden HTTP debugger redirects and share recent views across instances`（本台账 + `CHANGELOG.md` + 两子模块指针 + 悬挂基线，5 文件 +152/−4，树 `ef9e8d08877cf761cb759ae1ceb2ef076541302a`）；本条回填实测值与门禁结果后做第二次根仓文档提交。
- 文档门禁：根仓首次提交后首跑 `python scripts\run-gates.py --only doc --log _b536_docgate1.log` 为 **6 PASS / 0 FAIL / 1 UNRUN**（docgate 100.5s、dupdoc 0.9s、docdeltasynth 9.2s、docdelta UNRUN 0.3s、metricsdoc 0.7s、docnumsynth 1.8s、docnum 0.3s，共 114s）；`docdelta` 提示需在 `git commit` 前有未提交 `.md` 差异，故写回填段后复跑记录于本条末。
- graphify：根仓首次提交后执行 `graphify update .`（`_b536_graphify.log`），增量重提取 **19/2727** 个扫描文件（AST 缓存 0/52），重建 **45254 nodes / 94713 edges / 1715 communities**（b535 为 45217 / 94642 / 1663）；417 个已保存标签，1715 个社区按 hub 重命名 215 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **50,321,520 bytes**，产物被 `.gitignore` 忽略，不入库。
- 回填后文档门禁与手工守卫复跑：`python scripts\run-gates.py --only doc --log _b536_docgate2.log` **7 把全 PASS**（docgate 3.0s、dupdoc 0.6s、docdeltasynth 8.2s、docdelta 0.5s、metricsdoc 0.6s、docnumsynth 1.5s、docnum 0.2s，共 15s）；11 把手工文档守卫全部 **EXIT=0**（md_table_guard 546 份、doc_entry_glue_scan 546 份 0 粘连、doc_dup_guard 546 文件 0 红、md_surface 三把同面 546 份、doc_delta_guard 本轮 1 份 .md 新增 4 行删除 3 行 0 缺失/0 抄本、doc_baseline_check 基线一致、n_claim_check 470 份、doc_num_guard 一致、n_ref_check 未在册 0、eol_discipline 三仓 OK）。
- 只读悬挂审计：前端提交钩子 lint-staged 产生备份 `a32c3853a0a634dd7e915d619820a52b155f3fce`（WIP on main: `22a1cd90`），两父为提交前 HEAD `22a1cd903e7fc5580a3a37c95ad985404d077a33` 与 index `158caabc23b851ee726e3fcdd8210420e9300c01`；其树 `a529d7b5938fc75d40fe9250cf0e431c57843513` 与提交后前端 HEAD 树逐字符相同，`git diff --name-only a32c385 9105ef02` 输出为空（0 文件）⇒ 备份未携带任何未提交内容。以旧归档 tip `748e009616f6067284c99b4674c408dfd6e9a2d5` 与该枚为父生成归档包装 `6018b44a73e95464b49c1195bd9862b6d976e08c`，前移 `refs/archive/lint-staged-backups` 并逐枚 `merge-base --is-ancestor` 验证旧 tip、本枚、index 与归档包装均可达；基线 `dispositions` 补入完整 sha 与证据后运行 `python scripts\dangling_audit.py --update-baseline`（archived 段 352 → 353 枚）；终态只读审计：根仓 **11**、后端 **4**、前端 **26**，合计 **41 枚**，无新增不可达提交（EXIT=0）。

## 9. 文件清单

- 修改：`stepby-axum/src/service/sys_http_debug_service.rs`
- 修改：`stepby-vue/src/composables/useRecentViews.ts`
- 修改：`stepby-vue/src/composables/useRecentViews.test.ts`
- 修改：`stepby-vue/src/composables/useMenuFavorites.ts`
- 修改：`stepby-vue/src/composables/useMenuFavorites.test.ts`
- 新增：`docs/optimization/quality-batch-536-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（登记 b536 lint-staged 备份处置证据并更新归档基线）