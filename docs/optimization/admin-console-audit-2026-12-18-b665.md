# Stepby 后台管理全链路核查优化方案（2026-12-23 b665）

> 本轮性质：按用户选定推荐顺序同时推进 **P1「下一十轮全量回归结果处置」** 与 **P2「OpenAPI 质量二期」**：真实执行后端完整 libtest 与前端全量 vitest/lint/typecheck/build，逐项修复回归暴露的失败与预存缺陷；把 OpenAPI 中 `AjaxResult<()>` / `Value` 匿名响应收敛为具名 VO/NoData、统一 DELETE 路由占位符并补齐 5 个分片上传端点注解、注入权限元数据，并在根仓 `openapi_route_audit.py` 增加 E/F 响应契约守卫与 selftest。全部为真实实现，无占位/TODO/mock；不改数据库 schema/迁移/权限键/路由表，主库与 8080 零写入；三仓 Git 收尾与门禁实测见 §6。

## 1. 现状复核、方案比较与同类检索

### 1.1 起点与全量回归结果

起点三仓 clean、stash 0：root `be304d03eb655f3c0bad4571ed4a78bbb074edd0`、stepby-axum `90920e9465bbf23b87710a8e726359fddba2bb3a`、stepby-vue `5d2ea623b3ce4f36981071f59c94ab1b5c55dee7`。

后端首次完整 `cargo test --lib`（清空 `.env` 带入的 `REDIS_PASSWORD`/`REDIS_URL` 后连接临时 Redis 容器 `stepby-test-redis-b665`）得到 **3675 passed / 8 failed / 1 ignored**（共 3684，日志 `_logs/b665_full_backend3.log`）。8 条失败逐项回码定位并修复：

| 失败用例 | 根因（回码取证） | 修复 |
| --- | --- | --- |
| `docs::tests::openapi_spec_injects_rbac_metadata_from_permission_source` | 测试把 `/system/user/export` 当 GET（真实为 POST）；修正后又暴露 PERM_ROUTE_TABLE 与 `#[utoipa::path]` 路径占位符不一致及 5 个分片上传端点完全缺注解 | 测试改 POST；批量把 DELETE 注解占位符统一为 PERM 表/路由器单数形式（`{id}`/`{datasetId}` 等）；补齐 chunk 5 个端点注解与 DTO `ToSchema`；最终 5 条 docs 测试全过 |
| `integration_tests::flow_approver_tenant::it_dirty_dept_leader_is_not_an_escalation_target` | b656 起超时扫描按活跃租户过滤，夹具只插用户/部门未插 active `sys_tenant` 行，租户被判非 Active 导致提醒为 0 | 新增 `insert_tenant` helper 为 TID_A/TID_B 插入启用未删租户行 |
| `integration_tests::monitor_alert::test_alert_send_resolved_preflight_failure_leaves_retriable_log` | b482 起校验错误使用中文字段显示名「模板编码」，测试仍断言 `template_code` | 断言改为「模板编码」（错误消息与 `last_error` 两处） |
| `integration_tests::pwd_expiry::deny_write_blocks_mutations_then_self_service_clears_gate` | 测试 helper `as_token` 未注入 `ConnectInfo<SocketAddr>`，`profile/updatePwd` 提取器返回 axum 默认纯文本 500（非业务逻辑错误） | `as_token` 构造请求时插入 `ConnectInfo((ctx.peer_ip, 4321))` |
| `integration_tests::sys_frontend_error::it_clean_split_vital_is_atomic` | `ActiveModelBehavior::before_save` 插入时强制覆盖 `create_time` 为当前时间，样本不再是 10 天前，首轮清理返回 `Ok((0,0))` 未触发第二条 DELETE 触发器 | 插入后 SQL 将 `create_time` 回拨到旧时间；清理调用为 `clean_split_vital(1, 1, None)`，复跑验证事务回滚与成功计数 `(1,1)` |
| `integration_tests::sys_report::test_report_sub_recipients_are_tenant_scoped` | b656 起报表订阅推送要求租户 Active，夹具未落 `sys_tenant` 行，平台手动运行返回 403「租户已被停用」 | 为租户 9010/9020 插入 active `sys_tenant` 行 |
| `integration_tests::sys_user_pref::test_user_pref_filter_schemes_chain` | 对预期 404 使用 `ctx.post_json`/`ctx.delete_json`，其内部 `send_json` 强制断言业务码 200 先 panic | 改用带 `ConnectInfo` 的 `ctx.send_raw` 原始请求，断言 HTTP 404 与业务码 404 |
| `integration_tests::sys_oauth::test_oauth_state_and_handoff_require_browser_cookie_and_ip` | `GET /oauth2/authorize` 返回裸 `{authorizeUrl}` 与全站 `AjaxResult` 契约不一致；统一封装后测试重放断言读 `message` 而错误体字段为 `msg` | 后端 `begin_oauth` 返回 `AjaxResult<AuthorizeResult>` 并保留 state Cookie；前端 `getAuthorizeUrl` 与两处调用读取 `res.data?.authorizeUrl`；探针白名单登记 `begin_oauth`；测试改读 `msg`，定向通过 |

前端全量 vitest 首轮暴露的 5 个文件失败与 2 例并发超时（`passwordRule.test.ts` 等，独立运行通过，判定为与后端全量测试并发争抢资源导致 30s 超时）已在前段修复并在无并发后端测试下复跑：**469 Test Files passed（469）/ 4236 Tests passed（4236）**，耗时 283.35s（`_logs/b665_full_frontend4.log`）；`npm run lint`、`npm run typecheck`、`npm run build:prod` 与修改文件 `prettier --check` 均 EXIT=0（`_logs/b665_fe_*.log`）。

### 1.2 OpenAPI 质量二期缺口与方案比较

| 编号 | 缺口（回码取证） | 方案比较 | 采用 |
| --- | --- | --- | --- |
| A | 响应类型大量为 `AjaxResult<()>`（utoipa 无法解析元组，实际只能失败或退化为 `Value`）与裸 `Json<Value>`（AI 5 个端点、结构化匿名 JSON） | A 保留匿名 Value 只补注解；B 定义 `NoData`/具名 VO 并全仓替换，保留少量有理由白名单；C 为 `()` 手写 ToSchema（不现实） | B：229 处 `AjaxResult<()>` → `AjaxResult<NoData>`；31 处仅消息响应改 `NoData`；AI 响应 VO 化、`TokenUsage` derive `ToSchema`；结构化响应新增 `ClearedVo`/`DatasetPreviewVo`/`SsoConsentVo`/`BindOAuthVo`/`BatchLogoutResultVo`/`SwitchBackendResultVo`/`WebHookLogCleanVo`/`CountVo`/`ReportedVo`/`AffectedVo`/`EmptyVo` 等；全仓仅余 3 个 `AjaxResult<Value>` 例外（`flow_handler::task_detail`、`webauthn_handler::register_start/login_start`）并登记白名单 |
| B | 同一路由 GET 与 DELETE 使用不同占位符（`{id}` vs `{ids}`、`{datasetId}` vs `{datasetIds}`），OpenAPI 拆成两个 path item；另 5 个分片上传端点只有权限/路由无注解 | A 只改 docs 测试；B 以运行时路由器与 `PERM_ROUTE_TABLE` 为单一事实源统一注解 path/params 并补 5 个注解；C 改路由器路径破坏既有客户端 | B：以 HEAD 全量 482 条注解与 343 条 PERM 路由精确比对共 31 条缺口，批量修正 26 条 DELETE 注解 path/params（其中 5 条在 docs 测试复跑时补上），为 `upload_chunk_handler` 5 个端点补 `#[utoipa::path]`、并注册 `ChunkInitDto/ChunkInitVo/ChunkProgressVo/ChunkCompleteDto` schema；docs 测试口径唯一 path 数 425→406（19 个 GET/DELETE 伪重复合并），method+path 操作数 487 与原声明一致 |
| C | OpenAPI 未携带 RBAC 权限/平台专属/仅登录元数据 | A 每个 handler 手写扩展（易漂移）；B 从运行时 `get_required_perm`/`is_platform_only_perm`/`is_login_only_path` 单一事实源注入；C 不注入只在文档外维护表 | B：`docs.rs` 规范化阶段注入 `x-stepby-perm`、`x-stepby-platform-only`、`x-stepby-auth`；测试正向校验扩展与运行时一致，反向遍历 `PERM_ROUTE_TABLE` 要求每条 method+path 都有 operation 且 perm 相同 |
| D | `openapi_route_audit.py` 只查无文档/方法，不查响应 schema 是否可解析、`AjaxResult<Value>` 匿名响应、无法解析的元组泛型 | A 仅在 Rust 单测断言；B 在静态审计脚本加 E/F 硬缺陷与 selftest 合成夹具；C 两处都做 | C/B：脚本新增 E（`AjaxResult<()>`/`AjaxResult<Value>` 等禁止或白名单）与 F（响应包装契约）守卫、`AJAX_VALUE_ALLOWED` 3 条与 `RESPONSE_WRAPPER_ALLOWED` 3 条（含 `begin_oauth`：需追加 state 绑定 HttpOnly Cookie），`--selftest` 14 组双向；docs.rs 运行时测试同时保证规范可解析、无悬空 `$ref`、operationId 唯一 |
| E | `GET /oauth2/authorize` 裸对象响应偏离统一封装 | A 后端保持裸响应并放宽测试；B 后端改 `AjaxResult` + 前端两处调用适配 + 审计白名单说明；C 仅前端兼容两种形态 | B：统一响应契约，前端 `src/api/oauth.ts`、`src/views/login.vue`、`src/views/system/user/profile/oauth.vue` 同步；探针白名单登记，无静默默认分支 |

### 1.3 横向同类检索与影响面

| 修复点 | 检索键 | 四维命中与处置 | 影响面/验证 |
| --- | --- | --- | --- |
| DELETE 注解占位符与权限表不一致 | `#[utoipa::path]` + `PERM_ROUTE_TABLE` + `delete,`，精确 `(method, path)` 集合比对 | 同一判据：HEAD 全仓 482 个注解与 343 条 PERM 路由逐条比对，精确发现 31 条缺口（26 DELETE 占位符 + 5 chunk 缺注解）；同一入口：运行时路由器 `*_router.rs`、权限中间件表、OpenAPI 注解三处均核对（router 与 PERM 一致，注解是偏差点）；同一渲染分支：无前端；共享工具：`openapi_route_audit.py` 与 `docs.rs` 双向断言 | 26 条 DELETE + 5 chunk 全部修正；`PERM` 缺口 0；`docs::tests` 5 passed；OpenAPI 487 声明/487 出口/487 响应契约/411 运行面 path，无文档债务 0 |
| `AjaxResult<()>` 与 `AjaxResult<Value>` | `AjaxResult<()>`、`AjaxResult<Value>`、`Json<Value>`、`api_contract_guard` | 同一判据：全仓 grep + `api_contract_guard.rs` 别名识别与 3 组控制组；同一入口：所有 handler 与 AI handler 响应类型；同一渲染分支：无；共享工具：`openapi_route_audit.py` E/F 守卫与 `AJAX_VALUE_ALLOWED` 白名单 | 229 处元组改 `NoData`、31 处消息响应改 `NoData`；AI 5 个裸 `Json<Value>` 改具名 VO；仅余 3 个 `AjaxResult<Value>` 例外并由脚本白名单锁定；序列化仍为 `data:null`/原 JSON 字段，不改前端既有消费 |
| OAuth authorize 响应封装 | `/oauth2/authorize`、`authorizeUrl`、`RESPONSE_WRAPPER_ALLOWED`、`begin_oauth` | 同一判据：响应契约守卫 F + 集成测试 `v["msg"]`；同一入口：后端 `begin_oauth`、前端 `api/oauth.ts`、登录页与个人中心绑定页 2 个消费点；同一渲染分支：两处前端读取同一 `res.data?.authorizeUrl`；共享工具：无复制实现 | 后端封装 + state Cookie 同响应；前端两个入口同步；`sys_oauth` 集成测试定向通过；`openapi_route_audit.py` 全绿 |
| 回归夹具租户/请求上下文缺失 | `b656` 活跃租户过滤、`as_token`、`ConnectInfo`、`clean_split_vital`、`create_time`、`send_raw` | 同一判据：测试失败日志逐条根因；同一入口：4 个集成测试夹具；同一渲染分支：无；共享工具：仅修改各测试 helper，不改生产逻辑降级门禁 | 全部定向复跑通过并进入完整 libtest 回归 |
| 文档级悬挂误报 | `scripts/good.py`、`scripts/live.py`、`SELF_SOURCE_SKIP`、`recovery_gap_allow.json` | 同一判据：`recovery_gap --gate --strict-docs`；同一入口：文档引用与自检合成夹具；同一渲染分支：无；共享工具：`recovery_gap_allow.json` 新增 2 条带理由定性（前置 b664 只在源码侧登记） | 首跑静态矩阵 recovery_gap 阻断 2 条，补定性后 `RECOVERY_GAP 通过（阻断 0 项）`，文档级悬挂 49（已定性 49 / 未定性 0），selftest 34 组双向 |
| 前端 e2e 强制点击绕过真实用户事件 | `force: true`、`config-load-gate-check.mjs` | 同一判据：e2e 脚本点击调用点；同一入口：4 处 `force: true`；同一渲染分支：Playwright 测试脚本；共享工具：无 | 改为真实 DOM `click()`，避免绕过可点击性/遮挡检查；前端全量测试与构建通过 |
| 权限元数据与路由对账 | `PERM_ROUTE_TABLE`、`get_required_perm`、`is_login_only_path`、`x-stepby-perm` | 同一判据：docs.rs 正向+反向双向校验；同一入口：所有 PERM 表路由与登录白名单路由；同一渲染分支：无；共享工具：`middleware/permission.rs` 暴露查询函数供 docs 复用（不改鉴权行为） | 正向 400+ 操作、反向 343 条 PERM 路由全部通过；`x-stepby-platform-only` 与 `is_platform_only_perm` 同源 |

## 2. 本轮改动文件与实现

| 仓库 | 文件/分组 | 改动 |
| --- | --- | --- |
| root | `scripts/openapi_route_audit.py` | 新增 E/F 响应契约守卫（禁止 `AjaxResult<()>`、限制 `AjaxResult<Value>` 白名单、响应包装契约校验），新增自定义豁免参数与 14 组双向 selftest；实测 487/487/487/411 通过、无文档债务 0 |
| root | `scripts/recovery_gap_allow.json` | 新增 `scripts/good.py`、`scripts/live.py` 两条自检合成夹具定性（b664 自检夹具在文档中被字面引用造成文档级悬挂 2 条） |
| axum | `src/common/response.rs`、`src/common/mod.rs` | 新增 `NoData` 单元结构（序列化 `null`）与 `ClearedVo`/`AffectedVo`/`CountVo`/`ReportedVo`/`EmptyVo` 等具名 VO，`success_with_msg` 与导出统一 |
| axum | `src/docs.rs` | 注入 `x-stepby-perm`/`x-stepby-platform-only`/`x-stepby-auth` 权限元数据；注册新增 VO 与 `Chunk*` DTO schema；导出 5 个 chunk handler；更新 docs 测试的 POST 判定、canonical path 数量 406 与 `/monitor/alert/{id}` 预期 |
| axum | `src/handler/api_contract_guard.rs` | `Json<Value>` 别名识别并补 3 组控制组，配合全仓 VO 化守卫 |
| axum | `src/ai/handler.rs`、`src/ai/provider.rs` | AI 5 个裸 `Json<Value>` 响应改具名 VO（返回 `AjaxResult`）；`TokenUsage` derive `ToSchema`；删除未使用导入 |
| axum | 约 50 个 `src/handler/*_handler.rs`（含 `upload_chunk_handler.rs`、`sys_oauth_handler.rs`、`report_dataset_handler.rs`、`sys_dict_handler.rs`、`sys_msg_handler.rs`、`sys_report_handler.rs`、`sys_web_hook_handler.rs` 等） | 229 处 `AjaxResult<()>` → `AjaxResult<NoData>`；31 处 message-only 响应改 `NoData`；DELETE 注解 path/params 占位符统一为运行时/权限表单数形式；`upload_chunk_handler` 新增 `ChunkInitDto`/`ChunkCompleteDto` `ToSchema` 与 5 个 `#[utoipa::path]`；`begin_oauth` 返回 `AjaxResult<AuthorizeResult>` 并保留 state Cookie；`sys_user_handler::remove` 等注解路径修正 |
| axum | `src/middleware/permission.rs` | `get_required_perm`/`is_login_only_path` 对 docs/审计可见（仅暴露既有判定函数，不改鉴权语义） |
| axum | P1 定向修复：`src/common/prod_scan.rs`、`src/service/alertmanager_service.rs`、`src/handler/url_format_guard.rs`、`src/handler/text_length_unit_guard.rs`、`src/middleware/oper_log.rs`、`src/repository/sys_audit_change.rs`、`src/service/download_share_service.rs`、`src/service/sys_tenant_service.rs` | 修复全量回归/静态扫描暴露的 8 项预存检查问题（prod_scan 断言、alertmanager 裸 `unwrap_or_default`、url/text guard 豁免、oper_log 前缀、audit_change 孤儿键误报、download_share 测试确定性篡改、tenant 形状锁） |
| axum | `src/integration_tests/{flow_approver_tenant,monitor_alert,pwd_expiry,sys_frontend_error,sys_oauth,sys_report,sys_user_pref,sort_order_num_b374}.rs` | 8 条全量回归失败夹具修复（活跃租户行、中文错误断言、ConnectInfo、create_time 回拨、send_raw 404、OAuth 封装断言与 msg 字段等） |
| axum | `src/common/extract.rs`、`src/middleware/request_id.rs`、`src/handler/{sys_report_board_handler,sys_role_field_perm_handler,sys_webhook_event_handler,sys_role_handler}.rs` | 同批响应契约/注解/测试口径收敛（详见 §1.3 与 diff） |
| vue | `src/api/oauth.ts`、`src/views/login.vue`、`src/views/system/user/profile/oauth.vue` | `getAuthorizeUrl` 改为 `Promise<AjaxResult<OauthAuthorizeResult>>`，两处调用改读 `res.data?.authorizeUrl` |
| vue | 测试与前端预存修复：`ExportPresetDialog/index.vue`、`HeaderSearch/index.test.ts`、`ImageUpload/policy.test.ts`、`TaskShareDialog/*`、`AsyncImportDialog/index.vue`、`FilterSchemeMenu/index.vue`、`SvgIcon/svgicon.ts`、`types/vue-globals.d.ts`、`views/system/webHook/log/index.vue`、`views/monitor/observability/index.vue`、`views/system/task/index.vue`、`views/system/dept/deptRace.test.ts`、`views/exportParamsWiring.guard.test.ts`、`views/b612LoaderRace.guard.test.ts`、`utils/submitGuard.guard.test.ts`、`utils/checkPermiReactive.guard.test.ts`、`tests/e2e/config-load-gate-check.mjs` | 修复全量 vitest/typecheck/lint 暴露的夹具与依赖/竞态问题；e2e 4 处 `force: true` 改真实 DOM click；不改变前端产品业务行为 |

> 未改数据库 schema/迁移/权限键/路由注册表/菜单；未触碰主库与 8080 运行态；未 mock 任何测试或外部服务。

## 3. 实体表 → 后端 → 前端与前端 → 实体表影响面复核

- 实体表：无新增/修改表、列、索引、迁移或种子权限。所有 OpenAPI/响应 VO 改动仅影响序列化类型声明与文档，不改变既有 JSON 字段名/值（`NoData` 序列化为 `null`）。
- 后端链路：响应契约二期覆盖全部 handler/AI 响应类型；权限元数据从运行时 `get_required_perm`/`is_platform_only_perm`/`is_login_only_path` 单源注入 OpenAPI，正向 400+ 操作与反向 343 条 PERM 路由双向校验；`GET /oauth2/authorize` 改为统一 `AjaxResult` 封装并保留 state Cookie 校验，回调与绑定端的 Cookie/IP 校验不变；完整 libtest 回归见 §5。
- 前端链路：唯一产品行为接口变化为 OAuth authorize 响应解包（`res.data?.authorizeUrl`），登录页与个人中心绑定页同步；其余为测试夹具/类型/守卫修复与 e2e 真实点击，未改菜单/权限/路由/业务页面逻辑。
- 中间层与门禁：静态矩阵 39 节（含 config 206/1、OpenAPI 487/487/487/411 债务 0、link 69/494/407/135、view 152/152、metrics 54 族/59 token、db_state 71 表 CRIT 0/WARN 1/INFO 5、recovery_gap 未定性 0）全部复核；文档门禁与三仓提交见 §6。

## 4. 十轮循环核查记录

| 轮次 | 方向 | 实际检查与发现 | 处置与结果 |
| --- | --- | --- | --- |
| R1 | P1 全量回归首跑 | 清空 `.env` Redis 密码变量后跑完整后端 libtest：3675 passed / 8 failed / 1 ignored；前端全量 vitest 469 文件 4236 tests | 8 条失败逐条回码定位；前端记录 469/4236 通过基线，修复暴露的超时/夹具后复跑 |
| R2 | 租户运行态类夹具 | 2 条集成测试因 b656 后需要 active `sys_tenant` 行，夹具缺失导致提醒为 0/403 停用 | 为 flow_approver_tenant 与 sys_report 测试插入启用租户行，定向复跑 1 passed |
| R3 | 请求上下文/错误文案/时间戳夹具 | `as_token` 缺 `ConnectInfo` 导致 500；告警测试断言旧字段名；`before_save` 强制覆盖 `create_time`；404 断言 helper 先 panic；OAuth 测试读错 `msg` 字段 | 逐条修复 helper/断言，定向复跑 1 passed |
| R4 | OpenAPI 权限表双向测试 | 先修 `/system/user/export` GET→POST；再暴露 DELETE 占位符不一致与 5 个 chunk 端点缺注解；静态比对发现 31 条缺口 | 批量统一 26 条 DELETE 注解 path/params，补 5 个 chunk 注解与 4 个 schema；用只读脚本确认 `PERM` 缺口归零 |
| R5 | 注解路径归一后的 docs 测试回归 | 首轮改完仍有 5 条遗漏（webHook、dataset、dict/type、msg/channel、system/report）；docs 测试硬编码旧复数路径且 path 数阈值 425 源于伪重复 | 补改 5 条并更新 docs 测试预期为 `{id}` 与 406（说明 19 个 GET/DELETE 伪重复合并）；`docs::tests` 5 passed |
| R6 | OpenAPI 响应契约二期 | 全仓 229 处 `AjaxResult<()>`、31 处 message-only、AI 5 处裸 `Json<Value>` 与匿名结构化响应无法被 utoipa 结构化描述 | 引入 `NoData`/具名 VO，AI 响应 VO 化，仅保留 3 个有理由白名单 `AjaxResult<Value>`；注册 schema 并测试无悬空 `$ref` 与 operationId 唯一 |
| R7 | OpenAPI 静态守卫 | 原有审计只查文档覆盖与路径方法，不检查响应泛型可解析/匿名化漂移 | 新增 E/F 守卫与白名单/豁免、14 组 selftest；实测 487/487/487/411、无文档债务 0 |
| R8 | OAuth 契约横向闭环 | 后端封装后前端两处调用与测试需同步；探针响应包装白名单需登记 `begin_oauth`（state Cookie 同一响应） | 前端 `api/oauth.ts`/登录页/个人中心绑定页同步；白名单登记；集成测试与前端全量 vitest/typecheck/lint/build/prettier 全绿 |
| R9 | 静态与手工门禁 | 静态矩阵首跑 recovery_gap 报 2 条未定性（文档引用自检合成夹具 `scripts/good.py`/`scripts/live.py`）；手工守卫除 doc_delta（无 md 变更待写）外全绿 | 在 `recovery_gap_allow.json` 增两条带理由定性；复跑 `recovery_gap --gate --strict-docs` 阻断 0 / 未定性 0，selftest 34 组；静态矩阵复核全绿 |
| R10 | 文档/门禁/Graphify/悬挂/三仓提交 | 编写报告/主台账/CHANGELOG/testing-guide，运行文档门禁、手工守卫、静态矩阵、Graphify、dangling 与三仓 Git | 结果见 §5、§6；实测数字以日志为准，未验证边界明确登记 |

## 5. 验证结果汇总（真实输出）

| 验证项 | 命令/材料 | 结果 |
| --- | --- | --- |
| 后端定向 docs 测试 | `cargo test --lib --offline docs::tests::`（日志 `_logs/b665_docs_tests2.log`） | **5 passed / 0 failed**（含权限元数据双向、debt paths、无悬空 ref、operationId 唯一） |
| OpenAPI 审计守卫 | `python scripts/openapi_route_audit.py --selftest` / 本体（日志 `_logs/b665_openapi_audit_selftest.log`、`b665_openapi_audit.log`） | selftest **14 组判据 OK**；本体 **文档出口 487 / 声明 487 / 响应契约 487 / 运行面 path 411**，基线内无文档端点 0，`✅ 文档声明与运行路由表一致` |
| 后端完整 libtest | `$env:REDIS_PASSWORD=""; $env:REDIS_URL=""; cargo test --lib --offline`（日志 `_logs/b665_full_backend4.log`） | **3683 passed / 0 failed / 1 ignored**（495.84s，EXIT=0）；相较首跑 3675 passed / 8 failed 的 8 条失败已全部修复，总用例 3684 不变 |
| 后端格式/静态检查/构建 | `cargo fmt --all -- --check`、`cargo clippy --lib --tests --offline -- -D warnings`、`cargo build --offline` | 均 **EXIT=0**（`_logs/b665_final_checks.log`）；最终树定向 `cargo test --lib --offline api_contract_guard` **24 passed / 0 failed**（`_logs/b665_contract_guard_test.log`） |
| 前端全量 vitest | `node node_modules/vitest/vitest.mjs run`（日志 `_logs/b665_full_frontend4.log`） | **469 Test Files passed（469）/ 4236 Tests passed（4236）**，耗时 283.35s |
| 前端静态与构建 | `npm run lint`、`npm run typecheck`、`npm run build:prod`、修改文件 `prettier --check` | 均 **EXIT=0**（日志 `_logs/b665_fe_lint1.log`、`b665_fe_typecheck1.log`、`b665_fe_build1.log`、`b665_fe_prettier1.log`） |
| 静态审计矩阵 | `_logs/b665_run_static.ps1`（日志 `_logs/b665_static_audits.log`） | **39 节全部 EXIT=0**（脚本退出 0；含 config_parity 206/1、OpenAPI 487/487/487/411 债务 0、link 69/494/407/135、view 152/152、metrics 54 族/59 token、db_state 71 表 CRIT 0/WARN 1/INFO 5、recovery_gap 阻断 0/未定性 0） |
| recovery_gap 夹具定性 | `python scripts/recovery_gap.py --gate --strict-docs --show 60`、`--selftest`（日志 `_logs/b665_recovery_gap.log`） | **阻断 0 项**，基线缺失 0 / 代码级 0 / 文档级 49（已定性 49 / 未定性 0）；`SYNTH_OK 34 组双向` |
| 文档门禁 | `python scripts/run-gates.py --only doc --log _logs/b665_gates_doc.log` | **PASS 7 / FAIL 0 / UNRUN 0**（72s，EXIT=0；docgate 62.4s 修复 rustdoc 注释后通过） |
| 手工守卫 | `_logs/b665_run_guards.ps1`（日志 `_logs/b665_manual_guards.log`） | **11 项全部 EXIT=0**（首轮 eol_discipline 报 2 文件 mixed，按 `.gitattributes` 声明归一 LF 后复跑全绿） |
| Graphify | `C:\Users\Jeff\.local\bin\graphify.exe update .` | EXIT=0，**51416 nodes / 108151 edges / 1758 communities**（`_logs/b665_graphify.log`，产物不入库） |
| 悬挂提交审计 | `python scripts/dangling_audit.py` | 提交前 EXIT=0：**合计 20 枚与基线一致无新增**（stepby-vue archived 430 枚逐枚核对通过）；提交后复跑无新增（`_logs/b665_dangling_pre.log`、`b665_dangling_post.log`） |
| 未验证边界 | 运行态 deep-e2e 数据集刷新；GitHub 远端 CI；b653 pending 窗口时序 | 缺 `STEPBY_TEST_USER`/`STEPBY_TEST_PASS` 与 Playwright npm 模块，deep-e2e 数据集未刷新、未 mock；GitHub workflow 未实际触发；b653 时序敏感保持原登记边界，不宣称通过 |

## 6. 收尾校验与提交

- 后端最终树复验：`cargo fmt --all -- --check`、`cargo clippy --lib --tests --offline -- -D warnings`、`cargo build --offline` 均 EXIT=0（`_logs/b665_final_checks.log`）；修正 `src/ai/handler.rs` 注释反引号与 `api_contract_guard.rs` let-chain 后定向 `cargo test --lib --offline api_contract_guard` **24 passed / 0 failed**（`_logs/b665_contract_guard_test.log`）；完整 libtest 3683 passed / 0 failed / 1 ignored 见 §5。临时 Redis 容器 `stepby-test-redis-b665` 已清理，未触碰生产容器/主库/8080。
- 门禁与静态审计：文档门禁 **PASS 7 / FAIL 0 / UNRUN 0**（72s，EXIT=0，`_logs/b665_gates_doc.log`）；静态矩阵 **39 节全部 EXIT=0**（`_logs/b665_static_audits.log`）；11 项手工守卫全部 EXIT=0（`_logs/b665_manual_guards.log`）；Graphify EXIT=0（51416 nodes / 108151 edges / 1758 communities，产物不入库，`_logs/b665_graphify.log`）；提交前悬挂审计 EXIT=0（合计 20 枚与基线一致无新增，stepby-vue archived 430 枚逐枚核对通过，`_logs/b665_dangling_pre.log`），提交后复跑无新增（`_logs/b665_dangling_post.log`）。
- 三仓提交：stepby-axum `61e3bf09818f0374430f60a6722cb89879cb4939`；stepby-vue `bc4d44856ff10fa7881e79aca159d0428bda5aa3`；root 文档/脚本/子模块指针提交 `532d689c5794c6a78dd17ec1408de23ace9f6102` + 收尾哈希记录补提交（最终 HEAD、三仓 clean、stash 0、根仓 gitlink 与子仓 HEAD 一致核验见 `_logs/b665_git_verify.log`）。
- 未验证边界（不宣称通过）：无 `STEPBY_TEST_USER`/`STEPBY_TEST_PASS` 与 Playwright npm 模块，运行态 deep-e2e 数据集未刷新、未 mock；GitHub 远端 CI workflow 尚未实际触发；真实外部 SMTP/IM/Alertmanager 服务未联调；b653 pending 窗口时序保持原登记边界。

## 7. 结论与后续优先级建议

本轮按用户选定推荐顺序完成 **P1 全量回归结果处置**（修复后端 8 条回归失败与前端全量回归问题，补齐测试夹具真实前提，不改生产门禁降级）与 **P2 OpenAPI 质量二期**（229 处元组响应改 `NoData`、31 处消息响应结构化、AI 5 个匿名响应 VO 化、全仓仅剩 3 个登记例外；26 条 DELETE 注解占位符统一并补 5 个分片上传端点注解；注入权限元数据并双向校验；新增 E/F 响应契约静态守卫与 14 组 selftest；恢复 `recovery_gap` 文档级悬挂定性 0）。未改 schema/迁移/权限键/路由/前端业务行为（仅 OAuth authorize 解包适配），主库与 8080 零写入。

下一批优先级建议（沿用用户选定列表顺序）：

1. **P1：运行态数据集刷新与 UNRUN 门禁**——具备可登录测试账号与 Playwright 浏览器环境后刷新 deep-e2e/console 豁免数据集并运行在线门禁，不 mock、不改写历史证据；GitHub 远端推送后实测 CI workflow。
2. **P2：接口契约与文档维护**——保持 OpenAPI 487 操作与权限元数据双向锁，后续新增端点必须过 E/F 守卫与 docs 测试；逐步清理 49 条已定性历史文档级悬挂（仅重构时）。
3. **P2：存量质量债**——评估 WebHook/消息渠道旧数据清理与死信归档/导出策略；`db_state` 存量 `sys_oper_log` 历史行 WARN 1 保持登记不可改写；通知渠道真实外部 SMTP/WebHook 联调按环境实施。
4. **P3：能力型增强**——ABAC/OPA/Cedar/ReBAC 外部策略引擎、云 KMS SDK 直连等按明确需求单独立项，不凭默认假设扩面。