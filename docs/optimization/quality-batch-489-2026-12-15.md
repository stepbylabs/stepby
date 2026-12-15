# 质量批次 b489 — 导出端点 OpenAPI 请求体与运行时对齐

- 日期：2026-12-15
- 起点：根 `3250856` / axum `12c8493` / vue `5a9d90b`，三仓 clean
- 终点：axum `459c3ac` / 根 `b4e1504` / vue `5a9d90b`（前端零改动；根仓其后仅追加
  一次悬挂基线补记提交，不再改代码或正文）
- 范围：`stepby-axum/src/docs.rs`、14 个导出 handler 的 `#[utoipa::path]`、
  `stepby-axum/tests/openapi_export_pagination.rs`

## 1. 扫描取证

b488 收尾后继续沿 OpenAPI 契约链扫描。b487 已经把导出端点的 `pageNum/pageSize`
从参数侧裁掉，契约测试也全绿；但把“参数已经干净”当成“契约已经正确”是两件事。
逐个对照 handler 的提取器与注解后，发现一条更基础的错位：

- 导出 handler 统一用 `LenientForm<XxxQueryDto>` 读取
  `application/x-www-form-urlencoded` **请求体**（前端 `download()` 也是这样发的，
  `integration_tests/flow.rs::test_flow_export_excel` 可证）；
- 但 13 个 POST 导出的注解写的是 `params(XxxQueryDto)`，把过滤器声明成 **query 参数**；
- `/monitor/operlog/export` 更彻底：注解里既没有 `params` 也没有 `request_body`，
  Swagger 上看不到任何入参，而实际读取 `OperLogExportDto`。

后果不是“少一个提示”，而是**文档承诺的调用方式在运行时不可用**：Swagger UI
按 `params` 把过滤器放进 query、body 为空，`axum::Form`（`LenientForm` 内部）
以缺少表单 content-type 拒绝，直接 415；即使某条链路容忍空 body，过滤器也全部不生效。
业务页面不受影响（它一直发 form body），所以日常测试全绿——这正是该缺陷能长期存在的原因。

对照 b487 的方案表，“逐个改注解”当时被判为“重复且会随新增导出漏掉”，但它针对的是
**分页参数**；本次要修的是**请求体本身**，没有“生成后统一补 body”这种不依赖注解的等价物，
只能把注解改对。区别在于：这次可以把 DTO 内联，让分页裁剪继续在生成后统一完成。

## 2. 方案比较

| 方案 | 改动面 | 失败面 | 结论 |
| --- | --- | --- | --- |
| 让 `LenientForm` 在 body 为空时回退读 query | 1 个提取器 + 16 个 handler 换类型 | 同一端点出现两套入参来源，优先级（body 覆盖 query？合并？）没有业务依据；等于为迁就文档扩大运行时契约 | 否 |
| 为 14 个导出各建一个“去分页”的专用 DTO | 14 个结构体 + 14 个 handler 签名 | 与 b487 已否决的方案同因：重复度最高，新增导出仍可能回退到共享 DTO | 否 |
| **注解改为 `request_body(content = inline(Dto), form)` + 生成后裁分页** | 14 处注解 + `docs.rs` 一个纯函数 + 契约测试 | 只影响文档；内联让每个导出拥有独立 schema，可安全裁分页而不动共享 components | **采用** |

选内联而不是 `$ref` 的关键理由：共享 DTO（如 `UserQueryDto`）同时被列表端点引用，
从 components 里删 `pageNum/pageSize` 会误伤列表契约；内联后每个导出拿到自己的
schema 副本，裁剪面与影响面都只落在该操作上。

## 3. 落地

### 3.1 注解改为表单请求体（14 处）

13 个从 `params(Dto)` 改为：

```rust
request_body(
    content = inline(UserQueryDto),
    content_type = "application/x-www-form-urlencoded"
),
```

涉及：`sys_user` / `sys_role` / `sys_post` / `sys_config` / `sys_dict`（type、data 两处）/
`sys_job` / `sys_job_log` / `sys_logininfor` / `sys_rate_limit` / `monitor_alert` /
`sys_web_hook`（配置、日志两处）。`sys_oper_log` 原本没有入参声明，补上
`inline(OperLogExportDto)` 同款请求体。

`flow_handler::export` 不动：它从 b-早期起就用专用 `FlowExportDto` +
`request_body(content = ..., form)`，且 DTO 本身没有分页字段；`op_recording` 也不动：
它是 POST 但读 `Path + Query`（`format`），没有表单体，属于刻意选择（前端下载通道要 POST）。

### 3.2 生成后裁掉请求体里的分页字段

`docs.rs`：

- `is_pagination_name`：`pageNum/pageSize` 与 `page_num/page_size` 共用一份判据，
  参数侧与请求体侧不再各写一份字符串比较；
- `strip_pagination_from_request_body`：只处理 `RefOr::T(RequestBody)` 下
  `RefOr::T(Schema::Object)` 的内联对象，从 `properties` 与 `required` 同时移除分页字段；
  遇到 `$ref` 或非对象 schema 直接跳过（flow 的专用 DTO 天然无分页）；
- `strip_export_pagination_params` 对八个方法逐一调用上述函数，仍在 `/export` 路径上生效。

### 3.3 判据

`tests/openapi_export_pagination.rs` 新增
`post_export_operations_document_form_body_instead_of_query_filters`：

1. 每个 POST `/export` 必须存在 `requestBody`，且 content 含
   `application/x-www-form-urlencoded`（采集面 ≥14，防采集面塌陷）；
2. 请求体 schema 不得出现任何分页字段（camelCase 与 snake_case 都查；
   内联对象直接读 `properties`，`$ref` 到 `components.schemas` 的也解析后读——
   只查内联会让 flow 的 `$ref` 请求体在断言里恒真）；
3. `/system/user/export` 的 `userName` 必须出现在 body 属性里，且不得再是 query 参数；
4. b487 的两条既有断言保持：所有 `/export` 参数无分页、`/system/user/list` 仍保留分页；
   b488 的 `operationId` 唯一性断言保持。

## 4. 验证（本机真实执行）

| 检查 | 结果 |
| --- | --- |
| `cargo check --lib`（`RUST_MIN_STACK=64MB`、`JOBS=1`、`INCREMENTAL=0`） | **PASS**（1m26s，无 `error[E...]`） |
| `cargo test --test openapi_export_pagination` | **3 passed / 0 failed**（0.10s） |
| `cargo clippy --lib --tests -j 1 -- -D warnings` | **PASS**（6m10s） |
| `cargo fmt --all -- --check` | **PASS** |
| `python scripts/doc_num_guard.py` | **PASS**（21 接线文件 / 30 接线点 / 18 入口 / 69 限流档位） |
| `python scripts/run-gates.py --only manualnum --quiet` | **PASS**（2 项） |
| `node scripts/verify/link-audit.mjs --gate` | **PASS**（tables 69 / routes 456 / apis 374 / pages 135，L1/L2=0） |
| `python scripts/openapi_route_audit.py` | **退出码 0**（文档出口 330 / 声明 426 / 运行面 377，基线内无文档端点 93 条不扩大） |
| 前端全量 vitest（扫描阶段基线） | **391 files / 3525 tests 全绿**（本轮无前端改动） |

运行时行为零变化：只改 OpenAPI 注解与文档生成后处理，`LenientForm`、返回体、
权限表、限流档位、导出取数逻辑均未动；`integration_tests/flow.rs` 的表单编码导出链路
仍然走同一提取器。

## 5. 同类横向检索（强制四维）

| 维度 | 检索键 / 采集面 | 命中与判定 |
| --- | --- | --- |
| 同一判据 | `ends_with("/export")`（`docs.rs`、契约测试、`initialize/rate_limit.rs`）；全仓 `"/…export…"` 路由字符串 | 17 条已文档化 `/export`；`/system/backup/tenant-export/{tenantId}` 与 `/system/backup/self-export` 也导出但不带分页，且限流表已逐条登记，不适用本判据；无“导出但路径不以 `/export` 结尾且带分页”的端点 |
| 同一入口 | 全仓 `LenientForm<` 消费者（15 个）与 `Form<` 消费者（3 个 SSO） | `LenientForm` 恰好等于 15 个导出 handler：14 个本轮修正/补声明，`flow` 原本已正确；无导出之外的 `LenientForm` 用户。3 个 SSO 已声明 `request_body(content = TokenParams, form)`。类的闭合数为 18/18 |
| 同一渲染分支 | OpenAPI 参数渲染通道：query params vs requestBody | 13 个 POST 导出从 query 分支迁到 body 分支；`audit-change/export`（GET）与 `op_recording`（POST + Path/Query）保留 query，属真实读取方式；`/system/user/list` 作为反向样例仍保留分页 query |
| 共享工具 | `is_pagination_name` 的全部调用点 | 参数侧（`is_pagination_parameter`）与请求体侧（`strip_pagination_from_request_body`）共用同一函数；契约测试独立写死字段名作为外部判据，避免“生产代码改错、测试跟着错” |

影响面复核：OpenAPI 操作数仍为 330（`openapi_route_audit` 与 operationId 测试均通过），
`operationId` 生成规则未变；前端未改，下载链路未改；文档体积仅增加 14 份内联 schema。

## 6. 已知边界

- “导出端点”在本仓仍以 `/export` 后缀识别（b487/b489 与限流表同口径）。备份包导出
  `/system/backup/tenant-export/{tenantId}`、`/system/backup/self-export` 不走这条判据，
  它们没有分页 DTO；新增这类端点时应在限流表逐条登记（既有形状锁会检查档位 ⊆ 路由表）。
- 内联 schema 会让同一 DTO 在文档里出现多份（每个导出一份）。这是为了“可安全裁分页、
  不动共享 components”付出的体积代价；若未来 DTO 数量继续增长，可改为“克隆 components
  并重命名”的方案，当前 14 份的规模不值得引入引用重写。
- `request_body` 的 `required` 由 utoipa 依字段 `Option` 生成；过滤字段均为可选，
  Swagger 不会强制填写。若未来某导出新增必填字段，注解与 DTO 必须同步，否则
  文档会先于运行时拒绝。

## 7. 悬挂提交处置

`python scripts/dangling_audit.py` 首跑报红：根仓新增 4 枚不可达提交
（`82db501` / `d95b205` / `4766668` / `b4f0132`，同一时间戳，均为
`docs(b488): record OpenAPI operationId uniqueness and dangling baseline`）。
逐枚用 `git diff <sha> HEAD -- CHANGELOG.md docs/optimization/quality-batch-488-2026-12-15.md`
核对：删除行全部是 b488 草稿阶段的旧表述（内联 `disambiguate_operation_ids`、
旧终点提交、『本机未跑通』），最终版本已以独立 crate 方案重写并落在 HEAD；
四枚之间的差异也只有 1–2 行文档措辞。结论：**无独有内容，不需要合并**。

按 b86 §12 的证据下限，把四枚的逐条判据写进
`docs/optimization/dangling-audit-baseline.json` 的 `dispositions`，再执行
`--update-baseline` 登记；复跑结果为 `合计 37 枚；基线=有 / ✅ 无新增不可达提交`。

同一轮内为补入 `$ref` 测试改进与台账终点行做的两次 `--amend` 又产生 3 枚不可达提交
（axum `bba1ab1`、根 `5cb2b06` / `fdfa429`）。逐条比对：`bba1ab1` 与最终 `459c3ac`
仅差 `$ref` 解析那 17+/10− 行测试改动；两枚根仓草稿与最终 `b4e1504` 仅差台账头部
与 submodule 指针。最终树均已包含其全部内容，同样以逐条证据登记进 baseline，
不再做任何 amend（后续基线补记走独立提交，避免自造新的悬挂）。

## 8. 文件清单

- `stepby-axum/src/docs.rs`：`is_pagination_name`、`strip_pagination_from_request_body`、
  文档注释更新。
- `stepby-axum/src/handler/sys_user_handler.rs`
- `stepby-axum/src/handler/sys_role_handler.rs`
- `stepby-axum/src/handler/sys_post_handler.rs`
- `stepby-axum/src/handler/sys_config_handler.rs`
- `stepby-axum/src/handler/sys_dict_handler.rs`（type / data 两处）
- `stepby-axum/src/handler/sys_job_handler.rs`
- `stepby-axum/src/handler/sys_job_log_handler.rs`
- `stepby-axum/src/handler/sys_logininfor_handler.rs`
- `stepby-axum/src/handler/sys_rate_limit_handler.rs`
- `stepby-axum/src/handler/monitor_alert_handler.rs`
- `stepby-axum/src/handler/sys_web_hook_handler.rs`（配置 / 日志两处）
- `stepby-axum/src/handler/sys_oper_log_handler.rs`（补请求体声明）
- `stepby-axum/tests/openapi_export_pagination.rs`（新增 1 条契约测试）
- `docs/optimization/quality-batch-489-2026-12-15.md`（本文件）
- `docs/optimization/quality-batch-488-2026-12-15.md`（§6.2 复核补记）
- `docs/optimization/dangling-audit-baseline.json`（4 枚 b488 草稿的逐条证据登记）
- `CHANGELOG.md`

## 9. 复跑命令

```powershell
cd D:\Projects\stepby\stepby-axum
$env:RUST_MIN_STACK='67108864'
$env:CARGO_BUILD_JOBS='1'
$env:CARGO_INCREMENTAL='0'
cargo check --lib
cargo test --test openapi_export_pagination
cargo clippy --lib --tests -j 1 -- -D warnings
cargo fmt --all -- --check

cd D:\Projects\stepby
python scripts\doc_num_guard.py
python scripts\run-gates.py --only manualnum --quiet
node scripts\verify\link-audit.mjs --gate
python scripts\openapi_route_audit.py
python scripts\dangling_audit.py
```