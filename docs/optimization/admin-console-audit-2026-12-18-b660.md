# Stepby 后台管理全链路核查优化方案（2026-12-23 b660）

> 本轮性质：承接 b659 §10 优先级 **P2「OpenAPI 历史欠账收敛」**——将 93 条基线内无文档路径（113 个 handler 方法）全部补齐并导出，另修复 1 个「已有注解但未加入 docs.rs 出口」的漏导出（`serve_upload`）；给 `docs.rs` 补 4 条运行时规范完整性单测、给路由审计脚本补 [D] 闭环判据与第 10 组自检，并把无文档基线从 93 条清空为 0。全部为真实实现，无占位/TODO/mock；无 schema/迁移/权限/前端变更，主库与 8080 零写入。

## 1. 现状复核、未完成项与方案比较

### 1.1 起点复核与本轮定位

b659 收尾后三仓 clean：root `7761adf6faa88e64779852af4abbce9479a75499`、stepby-axum `459041ead5958247ed2be2364772eb15f48524d2`、stepby-vue `8261acef0ab1b7348877393a09b08d4490a3d18f`。b659 §10 列出的下一优先级中，P1 运行态/UNRUN 项依赖 Docker/Redis/Helm/浏览器/`STEPBY_TEST_USER`（本机不可得，不 mock），P2「OpenAPI 历史欠账收敛」可纯离线真实闭环，故选为 b660。

起点 `python scripts/openapi_route_audit.py` 实测：

- 文档出口 **366** 项 / 声明 **462** 条 / 运行面 path **409** 条；
- 基线内无文档端点 **93** 条（历史欠账，不阻塞）；
- 路由→handler 精确映射：93 条 path 对应 **113** 个 handler 方法，其中 **95 个已有 `#[utoipa::path]` 注解但未加入 `src/docs.rs` 的 `#[openapi(paths(...))]`**，**18 个完全没有注解**（`src/ai/handler.rs` 10 个、`src/handler/data_rule_handler.rs` 4 个、`src/handler/upload_config_handler.rs` 4 个），0 个无法解析；
- 另发现 **1 个已注解但未导出** 的 handler：`crate::handler::common_handler::serve_upload`（`GET /uploads/{path}`，原先处于豁免前缀下，审计 A/B/C 三段都不会检查「注解存在但出口缺失」）。

复核发现的具体质量缺口：

- 18 个无注解 handler 的 DTO/VO 中，`AiChatDto`/`AiHistoryPageDto`/`AiReplayDto`/`AiConfigMaskedVo`/`AiConfigUpdateDto`/`DataRuleDto`/`DataRuleVo`/`DataRuleSavedVo` 与实体 `sys_data_rule::Model` 未 derive `ToSchema`，若不补 schema 直接加注解会编译失败，或只能用 `serde_json::Value` 占位而丢失字段契约。
- 95 个已注解但未导出的 handler 的响应/请求类型虽已在编译期通过注解宏，但没有被 `docs.rs` 的 `components(schemas(...))` 统一核对是否注册；历史上仅导出部分 handler，没有任何运行时 `$ref` 解析完整性测试。
- 已导出的 `openapi_spec()` 虽调用 `openapi_ids::disambiguate_operation_ids`，但没有测试断言最终所有 operationId 非空且全局唯一。
- `openapi_route_audit.py` 的 A/B/C 三段只查「出口→声明→运行路由」与「运行路由→文档」，**不查「声明→出口」**，所以 `serve_upload` 这类「注解编译通过但永远不出现在 `/api-docs/openapi.json`」的漏导出无人发现。
- `docs.rs` 的 `tags(...)` 仅声明 36 个 tag，实际注解用到 50+ 个（dashboard/report/system-backup/system-tenant/tool-recording 等 18 个历史缺失描述，另有 `ai`/`system-data-rule`/`system-upload-config` 3 个新 tag），Swagger 分组缺少语义说明。

### 1.2 方案比较（至少两条候选与取舍）

| 编号 | 问题 | 候选方案 A | 候选方案 B | 采用与理由 |
| --- | --- | --- | --- | --- |
| D1 | 93 条路径/113 handler 如何补齐 | 引入 build.rs/AST 自动扫描 `#[utoipa::path]` 生成 `paths(...)` | 在 `docs.rs` 显式导出全部 handler，保留手写清单并用 [D] 形状锁强制「声明 ⇔ 导出」 | 采用 B：显式清单可审计、改动面小；build.rs 生成会在宏展开前与 utoipa 派生耦合且引入构建复杂度，仍无法替代 18 个缺失注解。D 锁把「忘导出」变成可证伪失败 |
| D2 | 18 个无注解 handler 的 schema | 用 `body = serde_json::Value` 快速占位 | 给真实 DTO/VO/实体补 `ToSchema`，写真实 `params`/`request_body`/`responses`，并在 `components(schemas(...))` 登记 12 个类型 | 采用 B：符合「不允许占位/假契约」；运行时 `$ref` 完整性测试保证没有悬空 schema |
| D3 | 如何证明规范真的可被 Swagger/客户端使用 | 只断言 `docs.rs` 文本包含路径 | 在 `src/docs.rs` 增加 4 条运行时测试：93 条历史路径及方法存在、规范 path 数不回退（≥425）、所有 `$ref` 可解析、所有 operationId 非空且唯一 | 采用 B：直接调用 `openapi_spec()` 序列化遍历，能抓到缺 schema、重复 ID、路径遗漏三类真实故障 |
| D4 | 历史欠账基线怎么处理 | 保留 93 条豁免基线，只保证不扩大 | 清零后写空基线 `undoc: []` | 采用 B：93 条已全部补文档，清零后任何新增未文档端点立即被 [C] 判红，不再有「历史欠账」噪声 |
| D5 | `GET /system/ai/history/admin/export` 的参数声明 | 照搬 `AiHistoryPageDto` 把 page/size/tenantFilter 全列为 query 参数 | 只声明运行时真正消费的 `tenantFilter`；`page`/`size` 不列出 | 采用 B：handler 走导出路径固定 `EXPORT_MAX_ROWS`，不消费 page/size；避免 Swagger 给调用方「可分页」的错误承诺（与 b489 导出参数裁剪同源） |
| D6 | 审计脚本的「注解漏导出」盲区 | 保持 A/B/C 三段，靠人工核对 | 新增 [D]：每条 `#[utoipa::path]` 声明必须在 `docs.rs` 出口；`--selftest` 增加第 10 组正反控；`serve_upload` 一并导出达到 480 声明/480 出口 | 采用 B：注解存在 ⇔ 出口存在 ⇔ 路由真实存在，三者形成闭环；与 b426 「文档出口×运行路由表」原判据同源 |
| D7 | 注解中的错误码是否照抄模板 | 给 delete/replay 也写 404 等常见状态码 | 对照 handler/service 真实返回修正：`remove_my_history` 对不存在/非本人记录返回 200 + `data.deleted=false`（横向越权防护不泄露归属），不声明 404；`replay` 所有服务失败统一映射 400，不声明 404 | 采用 B：文档状态码与真实响应一致，避免契约误导 |

### 1.3 横向同类检索与影响面

| 修复点 | 检索键 | 四维命中与处置 | 影响面/验证 |
| --- | --- | --- | --- |
| 93 条无文档路径 / 113 handler | `openapi-undoc-baseline.json`、`parse_routes`、`parse_annotations`、`paths(` | 同一入口：24 个 router 文件的 93 条 path 全量映射（`_logs/b660_exact.txt`）；同一判据：95 已注解全部导出、18 无注解全部补注解并导出、0 无法解析；同一渲染分支：Swagger URL `/api-docs/openapi.json` 由 `openapi_spec()` 统一生成；共享工具：未改运行处理器业务逻辑 | 文档出口 366→480、声明 462→480、无文档 93→0；`docs::tests` 4 条全过 |
| AI 10 个 handler 与配置/历史 DTO | `src/ai/handler.rs`、`src/ai/config_service.rs`、`AiChatDto`、`AiHistoryPageDto`、`AiReplayDto`、`AiConfigMaskedVo`、`AiConfigUpdateDto` | 同一判据：全部按真实 handler 形态写 `Json<Value>`/`AjaxResult<T>`、状态码、Query/Path 参数；同一入口：chat/tables/replay 共用 AI 三层校验与推理闸说明；同一渲染分支：tag `ai`；共享工具：3 个 handler DTO + 2 个 config 类型补 `ToSchema`，未改 runtime 类型字段 | `cargo test --lib ai::` 44 passed；`$ref` 无悬空 |
| dataRule 4 个 handler 与实体/VO | `data_rule_handler.rs`、`data_rule_service.rs`、`sys_data_rule::Model`、`DataRuleVo` | 同一判据：list 返回 `TableDataInfo<DataRuleVo>`、save/update 返回 `AjaxResult<DataRuleSavedVo>`、remove 返回统一 `AjaxResult`；同一入口：POST/PUT 共用 `DataRuleDto` 且 update 以路径 id 为准；同一渲染分支：tag `system-data-rule`；共享工具：实体补 `ToSchema`（`#[schema(as = SysDataRule)]` 防与其它 `Model` 撞名） | `service::data_rule_service::tests` 12 passed |
| uploadConfig 4 个 handler | `upload_config_handler.rs`、`UploadConfigMaskedVo`、`UploadConfigUpdateDto`、`SwitchBackendDto` | 同一判据：test/update 共用 `UploadConfigUpdateDto`，switchBackend 用 `SwitchBackendDto`，全部平台专属 403；同一入口：四个端点都声明 `tenant_id == 0` 平台校验/403；同一渲染分支：tag `system-upload-config`；共享工具：复用既有 `ToSchema` 类型并登记 3 个 components | `cargo test --lib upload_config` 9 passed |
| 注解漏导出 `serve_upload` | `serve_upload`、`/uploads/{path}`、`docs.rs paths(`、`openapi_route_audit.py [D]` | 同一判据：全仓 480 条注解 vs 480 条出口精确相等（修复前 479/480）；同一入口：`/uploads/{*path}` 运行路由与 `GET /uploads/{path}` 声明匹配；同一渲染分支：新增 tag 说明；共享工具：审计脚本新增 [D] 硬缺陷与自检第 10 组 | `openapi_route_audit.py` 480/480/409，`--selftest` 10 组 OK |
| 组件 schema 完整性 | `components(schemas(`、`collect_refs`、`$ref` | 同一判据：规范 JSON 递归遍历所有 `$ref`，必须解析到 `components.schemas`；同一入口：12 个新增 schema 登记；同一渲染分支：无；共享工具：无 | `openapi_spec_has_no_dangling_schema_refs` passed |
| operationId 唯一性 | `openapi_spec()`、`openapi_ids::disambiguate_operation_ids`、`operation_id` | 同一判据：8 种 HTTP 方法全部遍历，非空且 BTreeMap 检测重复；同一入口：新增 114 个导出全部经过 `disambiguate_operation_ids`；共享工具：无改动 | `openapi_spec_operation_ids_are_unique` passed |
| tag 描述 | `tag = "`、`tags(` | 同一判据：补齐 21 个 tag（3 个本轮新 tag：`ai`/`system-data-rule`/`system-upload-config`；18 个历史缺失描述：dashboard/report/system-report/tool-report-board/monitor-frontend-error/system-audit-change/system-backup/system-ip-location/system-msg/system-rate-limit/system-recycle/system-role-field-perm/system-scim-group/system-task/system-tenant/system-tenant-nav/tool-recording/tool-recording-command）；同一入口：`docs.rs` 单一 tags 表；其余无渲染分支 | 仅影响 Swagger 分组说明，无运行行为变更 |
| 前端/实体/中间层影响 | stepby-vue、migrations、service handler | 同一判据：无 schema/migration/权限键/API 路径/请求响应字段变化；实体 `sys_data_rule::Model` 仅增加 `ToSchema` derive（不增删字段、不改 sea_orm 属性）；前端无 diff；共享工具：`ai`/`data_rule`/`upload_config` 业务逻辑未变 | stepby-vue 无 diff；`db_state_audit` 71 表 CRIT 0/WARN 1/INFO 5；`link-audit` 69/492/406/135 L0/L1/L2=0；`view 152/152` |

## 2. 本轮改动文件与实现

| 仓库 | 文件 | 改动 |
| --- | --- | --- |
| stepby-axum | `src/ai/handler.rs` | 10 个 handler 补 `#[utoipa::path]`（tag `ai`，真实 params/request_body/responses，导出仅声明 tenantFilter；修正 delete/replay 状态码）；3 个 DTO（`AiChatDto`/`AiHistoryPageDto`/`AiReplayDto`）补 `ToSchema` |
| stepby-axum | `src/ai/config_service.rs` | `AiConfigMaskedVo`/`AiConfigUpdateDto` 补 `ToSchema` |
| stepby-axum | `src/entity/sys_data_rule.rs` | `Model` 补 `ToSchema` 与 `#[schema(as = SysDataRule)]`（仅文档 schema 元数据） |
| stepby-axum | `src/service/data_rule_service.rs` | `DataRuleDto`/`DataRuleVo` 补 `ToSchema` |
| stepby-axum | `src/handler/data_rule_handler.rs` | 4 个 handler 补 `#[utoipa::path]`（tag `system-data-rule`）；`DataRuleSavedVo` 补 `ToSchema` |
| stepby-axum | `src/handler/upload_config_handler.rs` | 4 个 handler 补 `#[utoipa::path]`（tag `system-upload-config`，含 switchBackend） |
| stepby-axum | `src/docs.rs` | 导出清单新增 114 项（95 已注解 + 18 新注解 + `serve_upload`），`components(schemas(...))` 新增 12 个类型，`tags(...)` 新增 21 个（3 新 tag + 18 历史缺失描述）；新增 4 条运行时 OpenAPI 测试（93 条历史 path+方法、path 数 ≥425、`$ref` 无悬空、operationId 唯一） |
| root | `scripts/openapi_route_audit.py` | 新增 [D]「注解声明必须被 docs.rs 导出」硬缺陷、纳入 run_gate hard、selftest 增加第 10 组；基线 `_doc` 注明 b660 清零 |
| root | `docs/optimization/openapi-undoc-baseline.json` | `--update-baseline` 重写为 `undoc: []`（93→0） |
| root | `docs/optimization/admin-console-audit-2026-12-18-b660.md`、`docs/optimization/admin-console-audit-2026-12-18.md`、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md` | 新增本轮报告、主台账 §69、CHANGELOG、测试指引 |

> 未改 schema/迁移/权限键/前端源码/运行处理器逻辑；变更均为文档契约、DTO schema 派生与静态/运行测试面。

## 3. 实体表 → 后端 → 前端与前端 → 实体表影响面复核

本轮不改任何实体表结构、列、索引或迁移；`db_state_audit` 对 71 张表检查结果 CRIT 0 / WARN 1 / INFO 5（与 b659 基线一致）。实体侧唯一改动是给 `sys_data_rule::Model` 增加 `utoipa::ToSchema` 派生（只影响 OpenAPI components schema 生成，不改变字段类型、序列化形态或查询行为）。

前端 stepby-vue 保持 `8261acef0ab1b7348877393a09b08d4490a3d18f` 无 diff；`view_reachability_scan --strict` 152/152，`link-audit` 表 69 / 路由 492 / API 406 / 页面 135（L0/L1/L2 = 0）。前端调用方无需修改：93 条路径原有前后端契约不变，仅补齐 Swagger 文档描述与请求/响应 schema。中间层（handler → service → repository/entity）除 `ToSchema`/`#[utoipa::path]` 元信息外无逻辑改动；`docs.rs` 为唯一文档出口，运行时测试直接走 `openapi_spec()` 验证导出与引用闭环。

## 4. 十轮循环核查记录

| 轮次 | 方向 | 实际检查与发现 | 处置与结果 |
| --- | --- | --- | --- |
| R1 | 起点盘点与路由映射 | 运行 `scripts/openapi_route_audit.py` 与 `_logs/b660_exact.py`：366 出口 / 462 声明 / 409 运行 path / 93 欠账；93 path → 113 handler（95 已注解 + 18 未标注 + 0 无法解析） | 建立 b660 分析证据 `_logs/b660_undoc_list.txt`、`_logs/b660_route_map.txt`、`_logs/b660_exact.txt` |
| R2 | 无注解 handler 补齐 | 18 个 handler 的 DTO/VO/实体缺 `ToSchema`；逐个补 derive 与 12 个 components schema，按真实返回写 `params/request_body/responses` | 编译通过；`$ref` 完整性测试通过 |
| R3 | 已注解 handler 导出与漏导出发现 | 95 个已注解 handler 加入 `paths(...)`；核对声明 462+18=480 与出口 366+95+18=479 的 1 条差额，定位 `serve_upload` 仅注解未导出 | 导出 `serve_upload`，达到 480 声明 / 480 出口；`openapi_route_audit.py` 新增 [D] 锁住该类漏导出 |
| R4 | 运行时规范完整性首跑 | `cargo test --lib --offline docs::tests` 首跑 3 passed / 1 failed：path 数断言按运行面 409 写死，实际规范含通配段命名化后为 424 | 将断言修正为 ≥425（含新增 serve_upload）；重新编译复跑 **4 passed / 0 failed** |
| R5 | `$ref` 与 operationId 验证 | `openapi_spec_has_no_dangling_schema_refs`、`openapi_spec_operation_ids_are_unique` 均通过；确认 114 个新增导出经 `openapi_ids` 消歧无重复/空 ID | 两条运行时测试保留为回归判据 |
| R6 | 审计脚本闭环与自检 | 新增 [D] 判据；`--selftest` 首跑含新第 10 组；`--update-baseline` 将 93 条基线清零 | `openapi_route_audit.py` 输出 480/480/409、基线 0、EXIT=0；`--selftest` 10 组 OK |
| R7 | 定向/影响面单测 | 直接运行已编译测试二进制定向过滤：`ai::` 44 passed、`service::data_rule_service::tests` 12 passed、`upload_config` 9 passed、`docs::tests` 4 passed，合计 **69 passed / 0 failed**；`integration_tests::data_rule` 需本机 Redis（127.0.0.1:6379 不可达）未纳入本批 | 注册/配置/实体影响面单测全绿；Redis 集成套件登记为本机环境边界 |
| R8 | 格式/静态质量/构建 | `cargo fmt --all -- --check` EXIT=0；`cargo clippy --lib --offline -- -D warnings` **EXIT=0**（1m33s）；`cargo build --offline` **EXIT=0**（41.57s） | 通过（日志 `_logs/b660_clippy.log`/`_logs/b660_cargo_build.log`） |
| R9 | 静态审计矩阵与文档门禁 | 39 节静态审计脚本（含 2 组自检）**全部 EXIT=0**；文档门禁 `run-gates.py --only doc` 与 11 项手工守卫见 §5 | 39 节静态审计全部 EXIT=0；文档门禁 PASS 7 / FAIL 0 / UNRUN 0（100s）；11 项手工守卫全部 EXIT=0 |
| R10 | 隔离 HTTP 规范探针与收尾提交 | 独立 SQLite + 18095 隔离后端启动后真实 GET `/api-docs/openapi.json`：**425 paths / 480 operations / 480 unique operationId / 514 schemas / 691 refs / 悬空 0**，serve_upload 与新 3 tag 均在；Graphify、悬挂审计、三仓 Git 与 clean/gitlink 核验见 §6 | HTTP 探针 **PASS**（`_logs/b660_http_smoke.log`）；三仓 clean、root gitlink 与子模块 HEAD 一致（详见 §6） |

## 5. 验证结果汇总（真实输出）

| 验证项 | 命令/材料 | 结果 |
| --- | --- | --- |
| OpenAPI 审计 | `python scripts/openapi_route_audit.py` | **文档出口 480 / 声明 480 / 运行面 path 409 / 基线内无文档 0 / hard 0**，EXIT=0；`_logs/b660_openapi_final.log` |
| OpenAPI 审计自检 | `python scripts/openapi_route_audit.py --selftest` | **SELFTEST OK（10 组）**，EXIT=0 |
| 运行时规范测试 | `cargo test --lib --offline docs::tests` | **4 passed / 0 failed**（93 条历史 path+方法、path 数 ≥425、无悬空 `$ref`、operationId 唯一）；`_logs/b660_docs_tests.log` |
| 影响面回归单测 | `ai::` / `service::data_rule_service::tests` / `upload_config` / `docs::tests` | **69 passed / 0 failed**（44 + 12 + 9 + 4）；日志 `_logs/b660_reg_*.log` |
| 格式/静态检查/构建 | `cargo fmt --all -- --check`、`cargo clippy --lib --offline -- -D warnings`、`cargo build --offline` | **均 EXIT=0**；clippy 1m33s、build 41.57s（`_logs/b660_clippy.log`/`_logs/b660_cargo_build.log`） |
| 静态审计矩阵 | `_logs/b660_run_static.ps1` | **39 节全部 EXIT=0**（含全部 `--selftest`）；`_logs/b660_static_audits.log`：OpenAPI 480/480/409 债务 0、link 69/492/406/135 L0/L1/L2=0、view 152/152、db_state 表 71 CRIT 0/WARN 1/INFO 5、recovery_gap 未定性 0 |
| 文档门禁 | `python scripts/run-gates.py --only doc --log _logs/b660_gates_doc.log` | **PASS 7 / FAIL 0 / UNRUN 0**（125s，`_logs/b660_gates_doc.log`） |
| 手工守卫 | `_logs/b660_run_guards.ps1` | **11 项全部 EXIT=0**（md_table/doc_heading/eol/doc_entry_glue/doc_dup/doc_num/n_claim/n_ref/md_surface/doc_baseline/doc_delta；`_logs/b660_manual_guards.log`） |
| Graphify | `graphify update .` | EXIT=0（`_logs/b660_graphify.log`：51105 nodes / 107387 edges / 1805 communities，产物不入库） |
| 悬挂提交审计 | `python scripts/dangling_audit.py` | 提交前 EXIT=0（`_logs/b660_dangling_pre.log`：合计 20 枚与基线一致无新增，archived 430 枚逐枚核对通过）；提交后 EXIT=0（合计 20 枚与基线一致无新增；`_logs/b660_dangling_post.log`） |
| 前端 | stepby-vue 无 diff | 保持 b659 收尾提交；本轮无变化面，未重复运行前端门槛 |
| 隔离 HTTP 运行态探针 | `python _logs/b660_http_probe.py`（独立 SQLite + `127.0.0.1:18095`） | **HTTP_OPENAPI_SMOKE_OK**：`GET /api-docs/openapi.json` 200；**425 paths / 480 operations / 480 unique operationId / 514 schemas / 691 refs / 悬空 0**；93 债务抽样 path 均在，`/uploads/{path}` 在，`ai`/`system-data-rule`/`system-upload-config` 3 个新 tag 在；`_logs/b660_http_smoke.log`/`b660_http_smoke.json`；探针进程已停止，主库与 8080 零写入 |
| 运行态单测边界 | OpenAPI 规范另由 `docs::tests` 直接调用 `openapi_spec()` 断言 | 4 passed；与 HTTP 探针双证据一致（path 425） |
| UNRUN 边界 | 本机无 Redis（127.0.0.1:6379 不可达）→ `integration_tests::data_rule` 依赖 Redis 的集成套件未运行；P1 外部环境（Docker/Helm/浏览器/`STEPBY_TEST_USER`）不可得 | 不 mock、不宣称通过；仅报告已完成离线/隔离实测 |

## 6. 收尾校验与提交

- 文档门禁：`python scripts/run-gates.py --only doc --log _logs/b660_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0**（100s，EXIT=0）；11 项手工守卫 `_logs/b660_manual_guards.log` 全部 **EXIT=0**。
- 静态矩阵：`_logs/b660_static_audits.log` 39 节全部 **EXIT=0**（openapi_route_audit 480/480/409 债务 0、link 69/492/406/135 L0/L1/L2=0、view 152/152、db_state 71 表 CRIT 0/WARN 1/INFO 5、recovery_gap 未定性 0）。
- Graphify：`graphify update .` **EXIT=0**（`_logs/b660_graphify.log`：51105 nodes / 107387 edges / 1805 communities，产物不入库）。
- 悬挂审计：提交前 `python scripts/dangling_audit.py` **EXIT=0**（20 枚与基线一致无新增、archived 430 枚核对通过，`_logs/b660_dangling_pre.log`）；提交后复跑 **EXIT=0**（合计 20 枚与基线一致无新增，`_logs/b660_dangling_post.log`）。
- 三仓提交：stepby-axum **`81cd3da65129721f03123e8775b5de59df8dd1dd`**（8 files，+625/-11）；stepby-vue 保持 `8261acef0ab1b7348877393a09b08d4490a3d18f`（无 diff）；root 文档提交 `b4841626e6c4fe8640233bb20fb118991e094be9`（本报告、主台账 §69、CHANGELOG、审计脚本、清零基线及 gitlink 更新）+ 本收尾记录补提交；最终 HEAD 见 `_logs/b660_git_root_head.txt`。三仓 worktree clean、stash 为空，root `git ls-tree HEAD stepby-axum` 与 axum HEAD 一致（`_logs/b660_git_verify.log`）。

## 7. 结论与后续优先级建议

本轮完成 b659 §10 的 P2「OpenAPI 历史欠账收敛」：93 条无文档路径 / 113 个 handler 全部补齐并导出，额外修复 `serve_upload` 漏导出，OpenAPI 文档出口达到 480/480；新增 4 条运行时规范完整性测试（历史路径及方法、path 数、`$ref` 无悬空、operationId 唯一）；审计脚本新增 [D]「声明必须导出」闭环与第 10 组自检；无文档基线由 93 清空为 0。无 schema/迁移/权限/前端改动，主库与 8080 零写入。

下一批优先级建议（沿用并按 b660 更新）：

1. **P1：运行态与 UNRUN 项 CI 化**——在具备 Docker/Redis/Helm/浏览器与 `STEPBY_TEST_USER` 的环境刷新全量 deep-e2e 数据集并运行 8 个 UNRUN 门禁；`promtool check rules` 纳入该环境；不手改历史证据。
2. **P2：通知渠道增强候选**——按需增加告警通知路由模板（Alertmanager receiver 到站内信/WebHook）、死信重放批处理/导出与真实外部 SMTP 商验证（需外部环境与凭据，不以 mock 替代）。
3. **P3：OpenAPI 质量二期**——将仍用 `serde_json::Value` 的响应（如 AI 问数/历史分页、通用状态查询）逐步收敛为具名 `ToSchema` VO；补充权限键/租户可见性元数据（x-perm/x-tenant-scope）并纳入生成式客户端契约测试。
4. **P3：能力型增强按需立项**——ABAC/OPA、云 KMS SDK、SIEM 导出、gRPC OTLP、高级 BPMN/BI、风险自适应认证、多 rp_id Passkey；无明确需求前保持可插拔或外部承接。