# b675 · OpenAPI 契约质量二期收官（具名 VO + 租户可见性元数据 + 生成式客户端契约测试 + 裸 JSON 守卫）

> 轮次：b675（2026-12-25）｜范围：`stepby-axum` OpenAPI 契约与响应类型、`scripts/openapi_route_audit.py`；`stepby-vue` 零改动。
> 约束：不新增表/迁移/路由/权限/依赖/前端改动；响应 JSON 形状保持兼容；全部用真实实现与真实 `openapi_spec()` 校验，不 mock、不写占位。

## 1. 核查、方案比较与落地

### 1.1 缺口与方案选型

| 候选 / 缺口 | 核查结论 |
| --- | --- |
| P3 OpenAPI 契约质量二期（本轮采用） | b665 已完成大部分 VO 化，但仍留下 3 个 `AjaxResult<Value>` 白名单、规范无机器可读的租户可见性元数据、没有跨全部 operation 的生成式客户端契约测试，静态审计也只校验 AjaxResult 注解而未拦裸 `Value` 请求体/响应体；三项都能在本机离线闭环，且直接决定外部客户端/生成器对 488 条文档出口的可消费性 |
| 云 KMS / ABAC / OPA / 高级 BPMN / BI | 无本地云凭据或离线依赖、侵入全鉴权链、或属于全新子系统，均无法在离线与一小时量级内真实闭环；弃 |
| P1 运行态/UNRUN 项 | 依赖真实外部账号、真实平台凭据与试点用户，仍阻塞；弃 |
| 方案 A：只加强静态脚本 | 无法验证 `openapi_spec()` 真实输出的 operationId/路径参数/schema 可被客户端生成器消费；弃 |
| 方案 B：手写一份前端 TypeScript 客户端并从规范对照 | 手写客户端本身会漂移且生成物不是单源真相，无法阻止未来注解退化；弃 |
| 方案 C：真实规范导出 + 具名 ToSchema VO + 四类租户可见性扩展 + 全 operation 生成式客户端契约测试 + 静态 G 守卫；采用 | 规范生成、运行路由、权限中间件三处事实源互相校验；响应 VO 与历史 JSON 等值由单测/集成测试锁定；协议自由 JSON 必须登记且做腐化复核，裸 `Value` 不能静默回流 |

**采用方案（OpenAPI 契约二期收官）**：
- 清零剩余 `AjaxResult<Value>` 与裸 JSON 请求体：补具名 `ToSchema` VO/DTO 并保持历史 JSON 形状。
- 每个 operation 无条件注入 `x-stepby-tenant-scope`（`platform` / `tenant` / `login` / `public`），取值由运行期路由权限事实源推导。
- `docs.rs` 新增全 operation 生成式客户端契约测试，检查 operationId、tags、租户扩展自洽、路径占位符与 Path 参数、请求体 schema、2xx JSON schema。
- `scripts/openapi_route_audit.py` 增加 G 判据拦截未登记的裸 `Value` 响应/请求体，并维持例外活性校验。

### 1.2 契约口径、协议细节与落地位置

| 面 | 口径与实现 |
| --- | --- |
| `AjaxResult<Value>` 清零 | `sys_flow_service::FlowTaskDetailVo { task, doc, timeline }`（`Serialize + ToSchema`，JSON 键仍为 `task/doc/timeline`）替换 `task_detail` 动态 `Value`；`webauthn_service` 新增 7 个镜像 VO（`WebauthnRpEntityVo`、`WebauthnUserEntityVo`、`WebauthnPubKeyCredParamVo`、`WebauthnCredentialDescriptorVo`、`WebauthnAuthenticatorSelectionVo`、`WebauthnCreationOptionsVo`、`WebauthnRequestOptionsVo`）与 `From<passkey_server::types::{...}>`，字段重命名/`skip_serializing_if` 与协议类型逐项一致；`sys_web_hook_service::WebHookStatusDto`（`garde(length(chars,min=1,max=2))`）替换 webhook 启停请求体 `Value`，handler 改用 `ValidatedJson<WebHookStatusDto>` 保留 413/415/本地化 400 语义 |
| 静态白名单 | `AJAX_VALUE_ALLOWED` 清空为 `{}`（F 判据仍保留，任何新裸 `AjaxResult<Value>` 直接失败）；新增 `BARE_JSON_ALLOWED` 16 条仅覆盖协议自由 JSON：SSO 6 条（discovery/jwks/token/introspect/userinfo/logout）+ SCIM 10 条（用户/组 list/get/create/put/patch），逐条做活性复核，代码不再裸 `Value` 即报「已腐化」 |
| `x-stepby-tenant-scope` | `docs.rs` 新增常量 `TENANT_SCOPE_PLATFORM="platform"`、`TENANT_SCOPE_TENANT="tenant"`、`TENANT_SCOPE_LOGIN="login"`、`TENANT_SCOPE_PUBLIC="public"` 与 `tenant_scope_label(method, path)`：有权限键且 `is_platform_only_perm` ⇒ platform；有权限键否则 ⇒ tenant；无权限键且 `is_login_only_path` ⇒ login；其余 ⇒ public；`inject_permission_metadata` 为每个 operation 无条件写入该扩展，原有 `x-stepby-perm`/`x-stepby-platform-only`/`x-stepby-auth` 不变 |
| 租户扩展自洽断言 | 规范测试逐 operation 校验：platform ⇔ 有 perm 且 platform-only=true；tenant ⇔ 有 perm 且 platform-only=false；login ⇔ 无 perm 且 auth=login-only；public ⇔ 无 perm 且无 auth；并断言四类计数均大于 0、无权限路由不得带 perm/auth；与 `get_required_perm`、`is_platform_only_perm`、`is_login_only_path` 运行期事实源直接比对 |
| 生成式客户端契约测试 | `docs::tests::openapi_spec_meets_generated_client_contract` 遍历 `openapi_spec()` 全部 paths/operations：① operationId 非空且已由 `openapi_ids::disambiguate_operation_ids` 去重；② tags 非空；③ `x-stepby-tenant-scope` 合法且与权限扩展自洽；④ 路径 `{param}` 均在 path/operation 级 Path 参数中声明且 `required=true`；⑤ 请求体每种媒体类型有非空 schema；⑥ 2xx 响应含非空 content，`application/json` 响应 schema 非空；仅 OIDC/SCIM 协议前缀豁免空体/自由 JSON，3xx 浏览器重定向与 101 WebSocket 升级允许无 2xx；采集 operation 阈值 ≥480、JSON 响应 schema 计数阈值与重定向计数阈值防塌陷 |
| 2xx 响应注解补全 | 35 个 `Result<AjaxResult<T>/TableDataInfo<T>, AppError>` 注解补 `body`：`flow_definition_handler` 2（publish→`FlowDefPublishVo`、remove→`String`）、`op_recording_handler` 13、`recording_command_handler` 4、`report_dataset_handler` 8（含 remove→`String`）、`sys_msg_handler` 4（`NoData`）、`sys_pat_handler` 1、`sys_report_board_handler` 1、`sys_role_field_perm_handler` 1、`sys_webhook_event_handler` 1（均 `NoData`）；`definition_remove`/`dataset_remove`/`dashboard_remove` 由 `AjaxResult<&'static str>` 改为 `AjaxResult<String>`，JSON 仍为字符串；5 个二进制/脚本下载端点补 `content_type`（`async_import_handler::download_report` xlsx、`common_handler::serve_upload` octet-stream、`download_share_handler::public_download` octet-stream、`sys_task_handler::download_async_export` octet-stream、`op_recording_handler::export` text/plain 并在描述注明 curl/http/json 实际媒体类型） |
| Schema 注册与引用闭合 | `docs.rs` components(schemas) 新增 12 个引用类型：`FlowDefPublishVo`、`DatasetVo`、`DashboardVo`、`RecordingDetailVo`、`ReplayStartVo`、`StepPreview`、`RunDetailVo`、`StepOutcome`、`CommandVo`、`sys_op_recording::Model`（`SysOpRecording`）、`sys_op_recording_step::Model`（`SysOpRecordingStep`）、`sys_op_recording_run::Model`（`SysOpRecordingRun`）；`openapi_spec_has_no_dangling_schema_refs` 通过 |
| 兼容性锁定 | `openapi_named_response_vos_keep_legacy_json_shapes` 断言 `FlowTaskDetailVo` 属性含 `task/doc/timeline`、WebAuthn options 关键字段；`webauthn_options_vo_mirror_passkey_server_json` 用全量可选字段样本校验镜像 VO 与 `passkey_server::types` 序列化结果逐值相等；`integration_tests/flow_task_tenant.rs` 断言改为类型字段 `detail.task.task_id`；其余端点序列化仍走原 `AjaxResult<T>` 泛型，仅注解补齐 |
| 静态 G 守卫 | `openapi_route_audit.py` 的 `parse_response_contracts` 采集 `bare_json`，`audit` 新增 `bare_json_allowed` 与 G 判据：`body = Value`/`request_body = Value`（非 `AjaxResult` 包裹）未登记报 `[G]`，登记但代码已不裸 Value 报 `[G] 已腐化`；自检扩为 17 组（G×4：响应未登记拒绝、已登记协议响应放行、已失效响应例外报腐化、请求体裸 Value 拒绝） |
| 实现位置 | `src/docs.rs`（schema 注册、tenant-scope 常量/推导函数/注入、RBAC 元数据断言增强、生成式客户端契约测试、具名 VO 形状测试）；`src/service/{sys_flow_service,webauthn_service,sys_web_hook_service}.rs`；`src/handler/{flow_handler,webauthn_handler,sys_web_hook_handler,flow_definition_handler,op_recording_handler,recording_command_handler,report_dataset_handler,sys_msg_handler,sys_pat_handler,sys_report_board_handler,sys_role_field_perm_handler,sys_webhook_event_handler,async_import_handler,common_handler,download_share_handler,sys_task_handler}.rs`；`src/integration_tests/flow_task_tenant.rs`；`scripts/openapi_route_audit.py` |

### 1.3 同类横向检索（四维）

- **同判据**：`x-stepby-tenant-scope` 的唯一注入点为 `docs.rs::inject_permission_metadata`，唯一分类函数为 `tenant_scope_label`，直接复用运行期 `middleware::permission::get_required_perm` / `is_login_only_path` 与 `common::tenant::is_platform_only_perm`，不维护第二份路由权限清单；契约测试同时断言扩展与实际写入的 perm/platform-only/auth 一致，避免元数据自说自话。静态审计中 E/F 仍负责 AjaxResult 注解契约，新增 G 只负责非 AjaxResult 的裸 `Value` 响应/请求体，判据边界不重叠；`openapi_spec_has_no_dangling_schema_refs` 继续兜底 `$ref` 闭合。
- **同入口**：所有规范消费方都经 `docs.rs::openapi_spec()` 单一入口，租户扩展与权限扩展在同一遍遍历写入；客户端契约测试直接读取该函数产出的真实 `OpenApi` 序列化 JSON（不是手写 fixture），覆盖全部 480+ operation。全仓检索 `AjaxResult<Value>`/`AjaxResult<serde_json::Value>` 响应与 `x-stepby-tenant-scope` 均无第二份实现；OpenAPI 元数据测试与静态路由审计都读取同一 `PERM_ROUTE_TABLE`/`USER_PERM_ROUTE_TABLE` 来源，488 条文档出口与 412 条运行面 path 对账保持一致。
- **同配置**：无新增配置项、环境变量、表、迁移、Redis 键、依赖、路由或权限键；`config_parity_scan.py --gate` 维持 226 路径 / 模板键 198 / 开放前缀 1；`stepby-vue` 零改动（沿用 b670 基线 470 files / 4242 tests）。三个 `&'static str` 返回改为 `String` 不改变 JSON 编码（均为 JSON 字符串），无调用方签名依赖；webhook 启停改用 `ValidatedJson` 沿用公共 JSON 拒绝映射，状态码与本地化语义与其它 ValidatedJson 端点一致。
- **同基础设施**：不引入代码生成器或新工具链，契约验证内聚在现有 Rust libtest（随全量回归自动执行）与现有 `scripts/openapi_route_audit.py`（已纳入 39 节静态矩阵）；schema 注册复用 utoipa components(schemas) 机制；协议自由 JSON 复用同一 `BARE_JSON_ALLOWED` 白名单并做活性校验，避免「登记后永不清理」；WebAuthn 镜像 VO 与 `passkey_server` 协议类型的等值测试复用现有测试模块，不新增依赖或 mock。

### 1.4 实测问题与处置

- **首轮编译失败（`_logs/b675_docs_tests1.log`，E0425 / E0608）**：测试模块引用了未导入的 `TENANT_SCOPE_*` 常量与 `tenant_scope_label`，且把 `&str` 常量直接用作 `match` 模式；改为在 `tests` 模块显式导入并改用字符串相等分支后编译通过。
- **第二轮契约首跑失败（`_logs/b675_docs_tests2.log`）**：`get /oauth2/callback` 是 302 浏览器重定向，天然无 2xx，首版测试错误要求每个 operation 必须有 2xx；改为允许 3xx 重定向或无 2xx 的 101 WebSocket 升级（并统计重定向 operation 数量防豁免滥用），回调协议链路原行为未改。
- **第三轮 72 项缺口分类与处置（`_logs/b675_docs_tests3.log`）**：① 28 项为非 JSON 二进制下载未声明 schema（xlsx/csv/zip/octet-stream 等），这类下载流本就无 JSON 结构，契约口径明确为只要求 `application/json` 响应必须具备非空 schema，同时为 5 个二进制端点补齐 `content_type`；② 40 项业务 2xx 缺响应契约，已为 35 个 JSON 响应注解补 `body`（含 3 个 `&'static str` 改 `String` 并保持 JSON 字符串）、5 个二进制端点补 `content_type`；③ 3 项为 SCIM 204 删除与 SSO RFC 7009 吊销 200 恒空体，属协议允许，仅对 `/oauth2/`、`/sso/`、`/scim/`、`/.well-known/` 前缀豁免；④ 1 项为 `/ws` 仅有 101 升级属 WebSocket 握手，计入 3xx/101 豁免。同步注册 12 个新引用 schema，避免 `$ref` 悬空。
- **格式门禁首跑失败（`_logs/b675_fmt.log`）**：`docs.rs` 新增契约测试中一处链式调用换行不符合 rustfmt；执行 `cargo fmt --all` 后 `cargo fmt --all -- --check` EXIT=0（`_logs/b675_fmt.log/.exit`）。

## 2. 测试、门禁与验证

- 定向 docs 契约测试：`cargo test --lib --offline docs::tests::` **7 passed / 0 failed / 0 ignored（0.15s，`_logs/b675_docs_tests4.log`）**；新增 `openapi_spec_meets_generated_client_contract`（全 operation 生成式客户端契约）与 `openapi_named_response_vos_keep_legacy_json_shapes`（具名 VO 兼容形状），扩展现有 `openapi_spec_injects_rbac_metadata_from_permission_source`（每 op `x-stepby-tenant-scope` 与运行期事实源一致、四分类均非空、public 无 perm/auth 负向断言）；`openapi_spec_has_no_dangling_schema_refs` 通过。
- 静态 OpenAPI 审计：`python scripts/openapi_route_audit.py --selftest` **SELFTEST OK（17 组判据，含 G×4）**；`python scripts/openapi_route_audit.py` **文档出口 488 项 / 声明 488 条 / 响应契约 488 条 / 运行面 path 412 条，基线内无文档端点 0 条，全部通过**；`AJAX_VALUE_ALLOWED={}`、`BARE_JSON_ALLOWED` 16 条活性校验通过。
- 全量后端回归：临时密码 Redis 容器 `stepby-test-redis-b675`（`127.0.0.1:6379`，密码同 `stepby-axum/.env` 的 `REDIS_PASSWORD`，不触碰生产容器）下 `cargo test --lib --offline` **3728 passed / 0 failed / 1 ignored（488.44s，TEST_EXIT=0，`_logs/b675_full_backend.log/.exit`）**；相对 b674 3725 passed **+3 / 消失 0**（docs 2 条 + webauthn 镜像等值 1 条），原有 flow 集成测试、webhook/flow 服务与路由测试全部保持通过。
- 格式：`cargo fmt --all -- --check` EXIT=0（`_logs/b675_fmt.log/.exit`）。
- Clippy：`cargo clippy --offline --lib --tests --bins -- -D warnings` **EXIT=0（12m 00s，`_logs/b675_clippy.log/.exit`）**，无错误无警告。
- 静态矩阵：39 节全部 EXIT=0（`_logs/b675_static_audits.log`，`STATIC_SCRIPT_EXIT=0`，含 `openapi_route_audit`/`--selftest`、`perm_key_audit`、`helm_values`、`ts_export_audit` 等）。
- 手工守卫：11 项全部 EXIT=0（`_logs/b675_manual_guards.log`）；首跑 `eol_discipline` 报主台账追加段 CRLF 混入（`_logs/b675_manual_guards.log` 首轮），已把主台账归一为 LF 并整套复跑全绿。
- 文档门禁：`python scripts/run-gates.py --only doc --log _logs/b675_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0（280s，`GATE_EXIT=0`）**。
- Graphify：`graphify update .` EXIT=0（`_logs/b675_graphify.log`：52035 nodes / 109344 edges / 1847 communities，graph.html aggregated 1847 community nodes / 8061 cross-community edges）。
- 提交前悬挂审计：`python scripts/dangling_audit.py` EXIT=0，20 枚既有基线无新增（root 14 / stepby-axum 6 / stepby-vue 0，archived 433 枚逐枚核对，`_logs/b675_dangling_pre.log`）。

## 3. 影响面、文档与未验证边界

- 文档同步：新建本报告；主台账 `docs/optimization/admin-console-audit-2026-12-18.md` 新增 §84；`CHANGELOG.md` 顶部新增 b675 条目；`stepby-axum/docs/testing-guide.md` 追加 b675 附录测试口径。
- 代码影响面：`stepby-axum` 21 个文件（docs.rs、3 个 service、14 个 handler、1 个集成测试）+ root `scripts/openapi_route_audit.py`；无迁移、无路由/权限/依赖/前端改动（沿用 b670 前端基线 470 files / 4242 tests）。
- 兼容性：地址/方法/权限键/认证语义全部不变；响应 JSON 形状由镜像 VO 等值单测、VO 形状断言与既有 flow 集成测试锁定；`&'static str`→`String` 仅放宽返回类型，JSON 编码仍为同一字符串；webhook 启停状态校验长度 1..=2 与原服务校验一致，错误映射沿用 `ValidatedJson` 公共实现。
- 未验证边界：未在本机安装外部 OpenAPI 生成器生成真实 TypeScript/Go 客户端（离线工具链不含生成器；改为在测试内对真实 `openapi_spec()` 输出逐项执行生成器依赖的全部结构契约：operationId 唯一非空、tags、路径参数 required、请求体 schema、2xx JSON schema、租户作用域）。协议自由 JSON 端点（OIDC/SCIM）与二进制下载流按标准不作强 schema 约束；外部 OIDC/SCIM 联调、GitHub 远端 CI（根仓无远端）未触发。
- 回退与后续防线：新增 `AjaxResult<Value>` 或业务裸 `Value` 会被静态 G / F 判据拦截，缺失 `x-stepby-tenant-scope` 或扩展不自洽会被 docs 契约测试拦截，新增响应 VO 未注册 schema 会被 `$ref` 闭合测试拦截；若需支持新的协议自由 JSON 端点，必须同步在两个豁免点登记并接受活性复核。

## 4. 三仓提交与收尾

- 三仓提交（b675）：stepby-axum `04f47bba4945ea2863a19b19fbd88ea11b1c7f48`（`feat(backend,b675): OpenAPI 契约二期收官（具名 VO + 租户可见性元数据 + 生成式客户端契约测试）`，22 files changed / 695 insertions / 88 deletions）；stepby-vue 无变更（保持 b671 HEAD `1f27969d54f6fbbec408e2ef606006fe21c3a29b`）；root 主提交 `c6d2417d2cc8d693fb18d2708aaf5802e4ed7e86`（`feat(root,b675): OpenAPI 契约二期收官落地、台账与测试口径更新`，5 files changed / 222 insertions / 12 deletions）+ 本收尾哈希记录提交（三仓 clean / stash 0 / gitlink 与子仓 HEAD 一致，核验 `_logs/b675_git_verify.log`）。
- 悬挂审计：提交前 `_logs/b675_dangling_pre.log` EXIT=0 合计 20 枚既有基线无新增（root 14 / stepby-axum 6 / stepby-vue 0，archived 433 枚逐枚核对）；提交后 `_logs/b675_dangling_post.log` EXIT=0，合计 20 枚无新增（root 14 / stepby-axum 6 / stepby-vue 0），archived 433 枚逐枚核对。