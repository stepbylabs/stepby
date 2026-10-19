# 批七十一 —— 质量提升批：机械取证取代"代理结论" + 分页/热路径/N+1/吞错/并发/契约六族收口 + 上传链与 11 处 fail-open 真缺陷

> 日期：2026-10-16　范围：`stepby-axum`（54 文件 +1605/−489，含新增 `handler/fail_closed_guard.rs`、`integration_tests/monitor_alert.rs`；分页单一事实源 / 热路径重复构造 / N+1 同族 / 静默吞错两波 / WebHook 出站闸 / 契约清单证伪订正 / 守卫 fail-closed）/ `stepby-vue`（40 文件 +872/−283 + 6 个新测试文件 1056 行；上传链 multipart、类型契约纠错、a11y、i18n、死代码）/ 根仓文档
> 主题：对 b70 遗留的全部剩余项**先机械取证再动手**，逐项真实修复并同步处理影响面；每条业务链路以真实门禁 + 全量 e2e/deep-e2e/a11y 实证收口。
> **本批最大价值**：抓出三个"文档说已修复 / 代理说存在"的假结论，并把两个**自 initial commit 就存在、被 1211 条 e2e 断言集体漏掉**的真缺陷根除并上回归锁——
> ① axios 实例默认 `Content-Type` 使 FormData 上传被 JSON 化（文件字节整体丢失）；
> ② 12 处 `if let Ok(…) = …await` 形态的异步吞错，其中 4 处属**安全/一致性 fail-open**（超管解锁守卫、SCIM externalId 唯一性、JWKS 降级发布空文档、跨租户事件归属）。

---

## 一、执行口径（对应用户要求）

1. **深入分析所有剩余项是否有更优方案**：先建扫描器取证，再按"更优方案"判定动手（§二）；
2. **每项执行后一并修复有影响的地方**：如 offset 收敛后 4 个调用方 + SCIM startIndex 钳制同批改；删死代码同步删用例；改上传头同步修 MarkdownEditor 响应形状（§三）；
3. **保证每个业务流程和链路都能跑通**：main.mjs 1211 + deep-e2e 全模块 + a11y 560 + 九项门禁全绿实证（§四/§五）；
4. **真实实现，零占位/TODO/假功能/mock**：新增 12 个后端回归锁 + 6 个前端测试文件全为真实行为断言，并做**变异证伪**（§六）；
5. **并行 + 长任务前台阻塞监控**：axum 与 vue 的取证/分析并行；e2e 分段前台直跑直等，超时被系统转后台时以日志实证接管（§五）；
6. **完成后核查落地 + 更新测试脚本与所有文档**：§六落地核查 + §七文档矩阵；
7. **预先存在的问题一并修复**：multipart 默认头污染、MarkdownEditor 图片上传响应形状、workbench/sso 头像缺 alt 均为存量缺陷（§三.7/§三.9）；
8. **悬挂提交分析**：§九；
9. **修错误与警告后 git**：§十。

## 二、取证方法：为什么必须自建扫描器

首批两个审计子代理交付的"缺陷清单"经回代码核对，**含不存在的文件、不存在的符号与一个伪造的"跨租户删除"严重缺陷**。结论：任何未经机械取证的缺陷描述都不得作为动手依据。

因此本批先落地常驻扫描器再分析：

- `scripts/rust_hygiene_scan.py`（**常驻工具，本批落地并改名固化**）：按 `#[cfg(test)]` 花括号深度切分**生产码/测试码**，只对生产码报告六类风险；用法 `python scripts/rust_hygiene_scan.py stepby-axum [输出]`；
- **修复前**取证：unwrap/expect **40** · `Regex::new` **3** · `std::fs` **29** · 静默吞错 **14** · `tokio::spawn` **18** · 循环体内点查（N+1）**15**（共 103 条明细）；
- **修复后复跑**（同工具、同口径）：unwrap/expect 40（**全部定性保留**，见下） · `Regex::new` 3（均为 LazyLock 一次性构建） · `std::fs` 29（均在 `spawn_blocking` 或存储层，非请求热路径） · 静默吞错 **14→9**（5 条真吞错上抛/留痕） · `tokio::spawn` 18（WebHook 两轨已并入全局投递闸） · N+1 **15→4**（11 条改批查，余 4 条定性为单点查找）；
- **差值即本批战果的可复现度量**——后续批次跑同一脚本比差值，不再重述缺陷清单；
- 另证伪 b71 在制品 `router/mod.rs` 契约清单中 **4 条假声明**（§3.6）。

定性口径（写进台账供后续批次复用）：`unreachable!("unknown backend")` 属**穷尽匹配的可证伪不变量**（后端枚举只有三档，新增档必编译失败或测试红）→ 保留；`expect("HMAC 接受任意长度密钥")`、`expect("静态正则")` 属**库契约不变量** → 保留并注释；LazyLock 内 `Regex::new(...).expect(...)` 为**一次性构建** → 保留；真正的缺陷是**每请求重复构造**与**吞掉 Err 当 None**。

## 三、执行明细

### 3.1 分页 offset 单一事实源与溢出治理（axum）

- `common/page.rs` 新增 `pub fn offset_of(page_num, limit) -> u64`：`page_num==0` 归一到 1，`saturating_sub(1).saturating_mul(limit)` 后再 **`.min(i64::MAX as u64)`**；`PageDomain::offset()` 改为薄委托；
- **为什么钳到 `i64::MAX` 而不是饱和到 `u64::MAX`**（优于原提案）：下游 raw SQL 存在 `offset as i64`（`repository/sys_notice_read.rs`），u64 饱和转 i64 会翻负并在 DB 层报错——钳制口径必须跟随最窄的消费者；
- 接入点全量收敛（同族一次收干净）：`data_rule_service.rs:146`、`scim_group_service.rs:697`、`sso_service.rs:2024`、`sys_oper_log_service.rs:796`；`scim_group_service::list_groups` 另加 `start_index.clamp(1, i64::MAX as u64)`（SCIM 客户端可控入参）；
- 测试：旧用例 `page_domain_offset_saturates_on_overflow`（断言饱和到 u64::MAX）替换为 `page_domain_offset_clamps_to_i64_max_on_overflow` + `offset_of_matrix_and_parity_with_page_domain`（矩阵 + 两口径一致性）。

### 3.2 热路径重复构造（axum）

- `sys_user_service.rs` 手机号区域校验：7 条正则在**每次调用**里 `Regex::new` → 改 `const REGION_PHONE_PATTERNS: [(&str,&str); 7]` + `static REGION_PHONE_REGEXES: LazyLock<Vec<(&'static str, Regex)>>`，尾部 `find(...).is_some_and(|(_,re)| re.is_match(phone))`；
- `gen_table_service.rs` Tera：每请求重新注册过滤器 + 解析模板 → `fn build_gen_tera()` + `static GEN_TERA: LazyLock<TeraResult<Tera>>`；
  **缓存 `Result` 而非 `expect`**（优于原提案）：构建期失败不能在请求路径 panic，同时 `as_ref().map_err(...)` 仍返回 500 `error.gen.template_load_failed`，保住该 i18n 键有真实消费者（否则会被"零引用键"清理误删）；
- 新增回归锁：`region_phone_regex_table_maps_each_region_to_its_own_pattern`（直接钉编译后的正则表，防"七区共用一条"漂移）+ `region_phone_validation_is_crate_first_and_fail_closed_on_unknown_region`（如实记录 phonenumber crate 优先、未知区域回落 fail-closed 的分工）。

### 3.3 N+1 同族补齐（axum，扫描器 15 点逐条定性）

| 位置 | 原判 | 处置 |
|---|---|---|
| `flow_definition_service::remove` | 循环内 `find_by_id` + 逐条 update | 一次 `is_in` 批查 → 按入参序 `ensure_access` → 单条 `update_many`（HashMap + `remove(&fid)` 处理重复 id） |
| `report_dataset_service::remove_dashboard` | 同上，且**整段无事务** | 镜像 `remove_dataset` 并**补事务**（缺陷不只 N+1，半途失败会留孤儿） |
| `scim_group_service`（grant/patch/diff/parse 四点） | 成员×目标 笛卡尔点查 | 新增 `member_target_ids()` / `grant_member_targets()`：一次 `is_in` 存在性批查、只补缺失绑定、保持"不覆盖 admin/它组来源"语义；`grant_member` 改收 `&[i64]`；删 `grant_single`；调用方全部预载绑定 |
| `sys_user_service` xlsx 导入阶段 2 | 每行查部门/用户名 | `dept_repo.find_active_all(None)` + trim 精确匹配；新增仓储 `find_active_by_user_names()`；**顺带订正原注释谎称"含软删除"**（实为 active-only） |
| `sys_flow_service::inspect_consistency` | A/B 两类漂移各一轮循环点查 | 各改一次批查，新增 `sys_flow_task::find_pending_biz_ids`、`flow_demo_doc::find_statuses_by_ids` |
| `sys_user_handler` / `sys_role_handler` 批量删除审计租户预解析 | 逐条 `get_user_by_id`（100 ID ≈ 500 次往返） | 复用既有批量方法 + 新增 `role_service.tenant_ids_by_role_ids` |
| `sys_web_hook_service.rs:1563`、`sys_user_service.rs:2847/2859`、`local_store.rs:473` | 循环/单条点查 | 定性为**单次查找或已有批查入口**，保留（不制造伪改动） |

### 3.4 静默吞错治理（axum，扫描器 14 点）

真缺陷（Err 被当成 None/Ok 吞掉）已修：`sso_service::client_logo_source`、`upload_config_service::restore_backend_if_changed`、`scheduler` lock_release、`sys_flow_service` `touch_reminded`/`write_log` ×2（去重事实源失效必须留痕）、`sms_provider.rs:478` `m.get(*k).unwrap()` → `.filter_map(|k| m.get(*k))`。

**两处升级为行为修复**：

- `sys_web_hook_service::retry_logs`：原 `_ =>` 分支把 DB 故障折叠成"用快照 URL + 无密钥投递"（**fail-open**，安全语义倒置）→ 改 `?` 上抛；且**谎报成功**（投递失败也计数）改为按 `deliver` 真实结果计数并 `warn` 留痕，新增集成回归锁 `test_webhook_retry_reports_real_delivery_result`（含变异证伪）；
- `sys_report_board_service::resolve_source`：4 个数据源的错误被吞成空值 → 改 `Result` 上抛；`online_count` 保留**已记录在案**的"Redis 故障降级 + WARN"设计（那是刻意的可用性取舍，不是吞错）；不可达 arm 改显式 internal error 而非 `unwrap_or_default`。

保留并注释的不变量类：`let _ = sender.send(...)`（WS 关闭路径，写失败无可操作面）、`let _ = txn.rollback()`、`on_conflict_do_nothing`。

### 3.5 WebHook 出站并发闸（axum，对齐"资源硬上限 + 背压"硬基线）

`const WEBHOOK_DELIVERY_PERMITS: usize = 16;` + `webhook_delivery_gate(): OnceLock<Arc<Semaphore>>`；`dispatch_event`/`emit` 内层 `acquire_owned`。
**取舍**：配额满时**排队等待而非丢弃事件**（与"出站事件是设计取舍例外"一致），但并发不再无界——批量事件风暴不会拖垮出站与 DB 池。

### 3.6 契约审计清单证伪订正（axum `router/mod.rs`）

原清单 4 条被逐条证伪：`batchGenCode`、`/common/download/resource` **有前端调用方**；`GET /system/user` 空路径、`/system/post/optionselect` **路由根本不存在**。清单按"路径 + 方法"限定口径重写，并声明**与注册处注释双向对账**；注册点注释以 ASCII 路由路径为锚点插入，实测计数 **15 行 / 12 个文件**（`grep -r "b71 契约审计" src --include=*.rs`，含 `audit/router.rs`；`router/mod.rs` 2 行、`sys_msg_router.rs` 3 行）——一次性脚本用完即删，避免留下"重跑会误插新路由"的漂移工具。

同批订正 `sys_msg_service.rs` 头部投递语义（真实 provider 派发 / 站内即 send_log 记录 + 偏好免打扰），消除"文档描述与实现相反"。

### 3.7 上传链 multipart 真缺陷（vue，本批头号修复）

**现象**：e2e F141 ④/⑤ 稳定失败（UI 上传不落库），报告 JSON 给出决定性证据
`net=[POST 400 /system/file/upload :: Invalid 'boundary' for multipart/form-data request]`。

**取证**（一次性浏览器探针，抓真实上线的字节）：

```
content-type = "application/json;charset=UTF-8"
post-data    = {"file":{"uid":1792149854495}}      ← 30 字节，文件整体不存在
```

**根因链**（三层叠加，缺一不炸）：

1. `request.ts` 自 initial commit 起有 `service.defaults.headers['Content-Type'] = 'application/json;charset=utf-8'`（实例**顶层**默认头，会合并进每个请求，含 FormData）；
2. axios 1.20 `transformRequest`：`hasJSONContentType && isFormData` → 走 `formDataToJSON` 把 FormData 变成 JSON（文件字段被吞成 `{uid}`）；
3. axios 的"FormData 时移除 Content-Type"分支在 `resolveConfig` 里，**判的是已被转成字符串的 data** → 救不回来（`xhr.js` 无 FormData 特例）。

**为什么 1211 条 e2e 断言集体漏掉**：头像/分片/富文本上传此前要么走**裸 axios**（`api/upload.ts`、`Editor/index.vue`，不受实例默认头影响），要么 e2e 用**手工拼 multipart 的 API 级**请求（main.mjs 自带 boundary 构造函数）——只有"经 `service` 的浏览器 UI 上传"这条链从未被覆盖，F141（b70 新增）是第一个。

**修复**（`request.ts` 请求拦截器，同族一次收干净）：

```ts
function isUploadPayload(data: unknown): boolean {
  if (typeof FormData !== 'undefined' && data instanceof FormData) return true
  return typeof Blob !== 'undefined' && data instanceof Blob
}
// 拦截器内：上传载荷一律压制 Content-Type
if (isUploadPayload(config.data)) config.headers.setContentType(false)
```

置 `false` 而非 `delete`：`dispatchRequest` 随后对 post/put/patch 有 `setContentType('application/x-www-form-urlencoded', false)` 的缺省补值（`rewrite=false` 仅在头**缺省**时生效），`delete` 会被它重新填上；`false` 既不被覆盖，又被 `AxiosHeaders.toJSON` 过滤（null/undefined/false 不上线）⇒ 头不发出，浏览器自动补 boundary。

**修复实证**（同一探针复跑）：

```
content-type = "multipart/form-data; boundary=----WebKitFormBoundary..."
response     = 200 {"code":200,"data":{"url":"/uploads/0/file/f9f03a87-….txt",...}}
```

### 3.8 MarkdownEditor 双缺陷（同族，§3.7 影响面）

`components/MarkdownEditor/index.vue` 图片上传：

- **缺陷 A**：手动 `headers: { 'Content-Type': 'multipart/form-data' }`（无 boundary）→ 必 400，与 b70 文件页同类；
- **缺陷 B**（更隐蔽）：读 `res.url`，而后端 `/system/file/upload` 返回 `AjaxResult<FileUploadResponse>`，URL 在 **`data.url`** ——即便上传成功也判定失败，`failCount++` 且图片永不插入。

处置：改走类型化 `uploadFile(formData)`（消除双轨漂移）+ 读 `res.data?.url`。

### 3.9 前端 a11y / i18n / 类型契约 / 死代码（vue）

- **a11y（560 检查 0 失败）**：`TreePanel/index.vue`（el-icon 当按钮 → `el-button` + aria-label，样式改按前端规范豁免注释）、`RightPanel.vue:356`、`DraggableItem.vue`、`Breadcrumb`、`flow/designer` 两个 el-select、`workbench/index.vue` 头像 `alt`（新增 `avatarAlt` computed，复用既有 `layout.navbar.avatarAlt` 键）、`sso/consent.vue` logo `:alt="clientName"`；全仓 `<img>` 缺 alt 静态扫描归零。
- **i18n 硬编码收口**：`utils/phone.ts` 区域表 → `{value, labelKey}` + `profile.region.*`；`flow/definition/flowGraph.ts` 25 条校验消息 → `flowDef.validate.*`；`data/changelog.ts` items → `changelog.item.*`（消费方 `views/index.vue`、`views/tool/changelog/index.vue` 用 `t(item)`，搜索改按译文匹配）。
- **类型契约纠错**：`types/api/system/user.ts` 的 `externalId?: string` → **`scimExternalId?: string | null`**（后端 `entity/sys_user.rs:81 scim_external_id` + `generated/UserVo.ts:45` 为准——**契约以生成物为单一事实源**，b71 早期引入的错误字段名被回代码证伪）；`role/config/dept/menu/notice.ts` 与 generated 对齐；`common.ts` 删 `reasonable`。
- **死代码/一致性**：删 `types/global.d.ts` 幻影 `declare module 'splitpanes'`、`utils/stepby.ts` 的 `mergeRecursive` 及其用例；`utils/request.ts` console 诊断包 `import.meta.env.DEV`；`printTable.ts`/`HeaderSearch` 私有 escapeHtml 统一到 `@/utils` 单点；`plugins/download.ts` 新增 `resolveFilename(raw, fallback)`（防 `decodeURIComponent(undefined)`→文件名 "undefined" 与 URIError 丢弃已成功 blob）。
- **e2e 定位加固**：F63 工具栏按钮改为 `.top-right-btn` 作用域 + `getByRole(name)` 正则，摆脱全页文本抢命中。

### 3.10 新增测试（前端 6 文件 / 后端 12+ 回归锁）

- 前端：`utils/request.upload.test.ts`（§3.11 头号回归锁）、`composables/useUnsavedGuard.test.ts`、`utils/auth.test.ts`、`plugins/download.test.ts`(15)、`plugins/modal.test.ts`(15)、`utils/dict.test.ts`(8)；
- 后端：`test_webhook_retry_reports_real_delivery_result`（集成）、`test_scim_group_members_reject_unknown_users_in_input_order`（集成）、区域手机号 2 例、`global_search` 3 例、`sys_frontend_error` 3 例、`page` 2 例（offset 矩阵/钳制）等。

### 3.11 上传头回归锁的可证伪性（变异实证）

`request.upload.test.ts` 用**真实 service 实例 + 桩适配器**：桩适配器看到的 config 已跑完"请求拦截器 → transformRequest"，与浏览器实际发出的载荷同源。

| 用例 | 断言 | 变异证伪（临时注掉 `setContentType(false)`） |
|---|---|---|
| FormData 上传 | `config.data === form`（文件仍在 FormData 里）且头不上线 | **变红**：`expected '{"file":{}}' to be FormData{}` |
| Blob/File 载荷 | 同上 | **变红**：`expected 'application/json;charset=utf-8' to be undefined` |
| 普通 JSON 载荷 | 头仍是 `application/json;charset=utf-8`（修复不得顺手删掉 L4 默认值） | 保持绿（说明修复精准） |
| 全仓静态守卫 | 源码中不存在手写 `Content-Type: multipart/form-data` | 保持绿（MarkdownEditor 已修） |

### 3.12 显式延后项（如实登记，不假装完成）

见 §3.16（本批末已把其中"告警引擎集成层 0 覆盖"一项做完，其余两项连同理由与立项判据一并登记）。

### 3.13 吞错族第二波：`if let Ok(…) = …await` 形态（扫描器盲区自纠）

A4 首轮口径是 `.ok()??` / `let _ = …await`。复扫时发现**第三类形态**完全没被覆盖：
`if let Ok(x) = …await { … }`——代码"看起来有分支处理"，实际把**数据库故障**折叠成
"没查到 / 不冲突 / 不是超管"。新增该类专项取证后实测 **12 处**，逐条定性后修 11 处、1 处判定良性保留
（`sys_rate_limit_service.rs:436` 序列化自有结构做缓存写，失败即不缓存）。

| 点 | 真实语义后果 | 处置 |
|---|---|---|
| `sys_logininfor_handler.rs:115` unlock | **超管保护（P0-R81-006）在 DB 故障时被绕过**（fail-open） | 改 `?` 读取 + `is_some_and` 判定，fail-closed |
| `scim_service.rs:517/551` | externalId 唯一性校验静默通过 ⇒ IdP 映射写成重复值，按 externalId 反查同步互相覆盖 | 统一走新 helper `ensure_external_id_available`（DB 故障 → SCIM 500） |
| `scim_service.rs` PUT 入口 | **同一字段两条写入口径不一致**：PATCH 查重，PUT 完全不校验（重复值与 >255 长度均可裸写） | PUT 同走 helper（补 409 + 400 两条口径） |
| `sso_service.rs::jwks` | DB 故障时对外发布 `{"keys":[]}`——**语法合法但内容错误**，RP 用它校验 RS256 id_token 会全部误拒并可能缓存 | `jwks() -> Result<_, ServiceError>`；handler 5xx（RP 沿用上一份 JWKS）；新增 i18n 键 `error.sso.jwks_unavailable`（zh/en 同步） |
| `sys_user_handler.rs:505-510` | ①同一用户**连查两次**（纯浪费一轮往返）②两处都把读失败折叠成"回落操作者租户" ⇒ 平台代管编辑租户用户时 `user.updated` 事件可能被投给**另一个租户**的回调组 | 合并为一次读取 + `?`（fail-closed，事件租户=主体租户） |
| `sys_msg_service.rs:1181` | 偏好读取失败当作"允许投递" ⇒ 免打扰在 DB 抖动期被违反且无从排障 | 保留可用性取舍，`match` 三态 + Err 分支 WARN 留痕 |
| `dept/post/role` handler 归属预读 ×4 | 审计 `target_tenant_id` 静默回落操作者租户（平台代管留痕张冠李戴） | `match` + WARN 留痕（不阻断主操作） |
| `sys_user_handler.rs` 匿名化归属预读 | 同上 | **保留 best-effort + WARN**（见下"实测抓回"） |

**实测抓回（本批最有价值的一次自我纠错）**：把匿名化预读也改成 fail-closed 后，
`integration_tests::user_erasure::test_erasure_full_executes_and_is_idempotent` 立即变红——
erasure 的**幂等契约**是"二次调用 200 + 零计数报告"，而 `get_user_by_id` 对已匿名化用户返回 not_found，
fail-closed 会把合法幂等重放变成 404。**教训：fail-closed 不是普遍正确的默认值，
必须先问"这条链路的幂等/重放契约是什么"**——匿名化回退为"容忍未命中 + WARN 留痕"，
并把这个反例写进守卫测试的正向断言里（`fail_closed_guard.rs`）。

**回归锁**：新增 `src/handler/fail_closed_guard.rs`（7 例，与 b66 `no_panic_guard` 同族同源）——
以"剔除注释后的生产码语句"为扫描面（首轮踩坑：治理点注释里引用旧写法会把文档误判成回归），
既锁"旧写法不得复现"，也锁"必须存在 fail-closed / WARN 留痕形状"。

**扫描器升级（工具即产出物）**：`scripts/rust_hygiene_scan.py` 新增第七类 `silent_iflet`
（`if let Ok(..) = …await`，跨行窗口取到 `) {` 判 `.await`），后续批次直接比这一类的计数。

### 3.14 `SharedStore::get_many` 批量化（同族最后一处 N+1 清零）

`shared_store/local_store.rs::get_many` 原为逐键点查（注释自证"量小：≤4 键"），与同文件
`delete_many` 已有的 `IN (placeholders)` 形状不一致。改为单条
`KvColumn::KvKey.is_in(keys)` 批查 + HashMap 回填，**语义逐项保持**：缺失键 → None、
已过期 → None（不做惰性删除避免读放大写）、返回顺序严格跟随入参、空入参短路。
扫描器 `n_plus_one` 计数由 15 → **0**（生产码全清）。

### 3.15 历史文档"过期结论"逐条回代码订正

文档里"待办/缺口/已修复"三类断言都会随代码演进失真，本批把**每条都回代码复验**后就地订正
（保留原文 + 加"b71 订正"注记，不静默改写历史判断链）：

| 文档 | 原断言 | 复验结论 |
|---|---|---|
| `SECURITY.md` 已知问题表 | "不存在列级脱敏" | **与现状相反**：`should_mask_pii` 三口径 + `mask_user_pii_in_place` + M2 字段级 hidden 已默认生效，残留边界只有"超管看他人原值/本人看自己"两条有意设计，均有单测 |
| `SECURITY.md` | "限流 per-IP 且**仅单实例有效**、`route_pattern` 精确匹配" | 两条均已解：`[rate_limit].mode=redis` Lua CAS 跨实例配额（未注入 Redis 时 fail-closed）+ `MatchedPath` 路由模板匹配；残留 `trusted_proxies` 部署项 |
| `SECURITY.md` | "sms 渠道模拟发送，warn 后返回成功" | 已真实派发（generic / 阿里云 / 腾讯云三型），失败进重试链；残留边界改为"网关回执对账" |
| `roadmap7-adjudication-2026-10-11.md` | #1 "initialize 6778 行待拆分" | 已按方案 A 执行完毕（现 **737 行**，`ensure_*` 分阶段迁出 `initialize/{schema,flow,scim,tenant,oauth_sso,ledger,menu,helpers,tests}.rs`）；#6 并行化裁决为"不执行"（会引入 handler 与快照捕获竞态）；#7 维持缓（链式哈希需逐行可验证） |
| `link-audit-2026-10-05.md` | "AI 无前端配置界面（真实缺口）" | 已闭合：`views/system/aiConfig/index.vue` + `api/system/aiConfig.ts`（GET/PUT + `/test` 连通性）在线且被 e2e 负路径覆盖 |
| `fa-vue-infra.md` | L112 实例默认头"良好实践"；"axios 1.x 对 FormData 通常会重设 header 兜底" | **两条都错**（§3.7 实证）：默认头污染所有上传；xhr 路径没有 FormData 兜底。就地加注并指向 b71 台账 |
| `OPTIMIZATION_PLAN_ROUNDS101-102.md` | API-002 "✅ 已修复" | 改为"⚠ 修复不完整"：删手动头不足以恢复上传链，实例默认头仍致命；b71 终修 + 回归锁 |
| `AGENTS.md` / `TESTING.md` | 后端 lib 1372 vs 1371 两处不一致；deep-e2e 2106 | 对账为 1394 / integration_tests 270；2106 证伪为 1053（§八.11） |

### 3.16 显式延后项（更新：原 Tier1 一项已在本批完成）

- ~~告警引擎集成层 0 覆盖~~ → **本批已补** `integration_tests/monitor_alert.rs`（292 行：规则 CRUD 全链、
  命中触发、静默窗口抑制、`silentMinutes=0` 复触发、非法 metric/comparator 400、
  平台专属守卫 403 用租户合成令牌）——原先只有单测 `compare()` + e2e F77 兜底；
- `SharedStore` 批量吊销：`pwd_ver_incr` / `revoke_all_for_user` 仍逐用户扇出，
  **必须先在 trait 层设计批量方法**（铁律：新共享态用途先归入方法集），留待独立批；
- backup self-export 三层门 / my-session 归属校验 / 套餐 features PUT 的集成测试：需专用隔离环境矩阵，留待独立批。

## 四、门禁结果（全量真实执行，最终产物）

| 门禁 | 结果 |
|---|---|
| `cargo fmt --check`（axum） | PASS（0 diff） |
| `cargo clippy --all-targets -- -D warnings` | PASS（EXIT=0） |
| `cargo test --lib` | **1394 passed / 0 failed**（b70 基线 1372 → +22；integration_tests 270） |
| `RUSTDOCFLAGS="-D warnings" cargo doc` | PASS（0 警告，42.78s） |
| `vue-tsc --noEmit` | 0 错误 |
| `eslint .` | 0 error / 0 warning |
| `vitest run` | **87 文件 / 1096 用例全绿**（+6 测试文件；b70 后 81/1047） |
| `vite build`（embedded + production 双模式，按 RUN-RECIPE 顺序） | EXIT=0；`frontend-dist` 入口 chunk 零 `/prod-api`、`dist` 入口 chunk 18 处（模式正确性以**入口 chunk** 为准，不看 index.html） |
| `scripts/seed_diff.py` | **PASS：漂移 0**（留档 29 / PENDING 0 / 运行行 264609 不计） |
| e2e 主套件（main.mjs，分 5 段前台跑） | **142 features / 1211 断言 / 0 失败**——**在最终代码上跑了两轮**：前端修复后一轮、后端 fail-closed 修复 + 重启后端后又一轮（235 / 352 / 343 / 151 / 130，10 段全 EXIT=0） |
| a11y 全站（a11y-full.mjs） | **560 / 560**，EXIT=0（最终前端产物；其后仅后端改动，DOM 不变故未重跑，口径如实登记） |
| ux-compat（三视口 11 项） | **11/11 PASS**（`STEPBY_UI_URL=http://localhost:8080` 显式指定——缺省指向 :5173，embedded 权威环境下会 CONNECTION_REFUSED 假失败） |
| perf-budget / duplicate-deps | **6/6 PASS**（JS 1687KB/1800KB gzip、CSS 79.5KB/85KB）/ **0 重复**（68 个依赖四段互不重叠） |
| deep-e2e（deep-e2e.mjs 全量单轮 + 分片交叉验证） | **86 模块 / ✅ 1053 / ❌ 0 / SKIP 48**——修复中期产物单轮 2423.2s、**最终二进制单轮 2550.3s** 两次全绿，分 6 段求和 1054 互证；被吞异常 0、后端 ERROR·WARN 0，全轮 EXIT=0。历史基线"2106"证伪订正见 §八.11 |

## 五、循环轮记录（真实执行与失败归因）

| 轮次 | 范围 | 结果 | 判定与动作 |
|---|---|---|---|
| 轮 1 | e2e 121-142（修复前产物） | 128/130，F141 ④⑤ 红 | 定性为真回归：浏览器探针取证 → multipart 默认头污染（§3.7） |
| 轮 2 | F141 单跑 | 5/5 绿 | 修复 + 重建产物 + 探针复跑 200 实证 |
| 轮 3 | e2e 1-30 / 31-60 / 61-90 / 91-116,118-120 / 121-142（修复后产物） | 235 / 352 / 343 / 151 / 130，**全绿，5 段 EXIT=0** | 分段前台直跑；F117 为保留未注册编号（设计内不产条目），分段用 `91-116,118-120` 规避"假失败" |
| 轮 4 | a11y-full | 首轮 **559/560**：`/workbench/index` 图片缺 alt | 真缺陷：el-avatar 未给 `alt` → 补 computed + 复用既有 i18n 键；同族扫 `sso/consent.vue`；复跑 **560/560** |
| 轮 5 | deep-e2e（分 6 段前台） | 见下 | 全模块 0 失败 |
| 轮 6 | 后端四门禁 + vitest/tsc/eslint 复跑 | 全绿 | 最终产物与最终代码状态一致复验 |
| 轮 7 | §3.13 吞错族第二波修复后：`cargo test --lib` | **首跑 2 红**——① `fail_closed_guard` 自身误报（治理点注释里引用了被禁的旧写法，扫描面没剔注释）② `user_erasure` 幂等重放被我的 fail-closed 改坏（404 而非 200） | 两处都是**测试抓住真问题**而非测试脆：① `prod_src` 改为"剔 `//` 行"；② 匿名化回退为 best-effort + WARN，并把该反例写成正向断言锁死。修复后 **1394 / 0 失败** |
| 轮 8 | 后端改动后重启 :8080（停计划任务 → `cargo build -j 4` → 起任务 → 探活 + 25s 预热），**全量复跑** main.mjs 5 段 | 235 / 352 / 343 / 151 / 130 = **1211/1211，10 段累计全 EXIT=0** | 前端产物未变，后端 fail-closed 改动经全量业务链路复验 |
| 轮 9 | deep-e2e 全量单轮（最终二进制）+ 分 6 段交叉验证（修复中期产物） | **86 模块 / ✅ 1053 / ❌ 0 / SKIP 48 / 2550.3s**（最终单轮）与分段求和 1054 互证；被吞异常 0、后端 ERROR·WARN 0，全轮 EXIT=0 | 同时证伪历史基线 2106（§八.11）——两次全量单轮同数、且 `record(` 调用点总量仅 1167 |
| 轮 10 | ux-compat 三视口 + perf-budget + duplicate-deps + seed_diff + a11y | 11/11、6/6、0 重复、漂移 0、560/560 | ux-compat 首跑 `ERR_CONNECTION_REFUSED :5173` 为**环境性假失败**（缺 `STEPBY_UI_URL`），补 env 后 11/11（RUN-RECIPE §3.57.7） |

告警对账（末段 121-142）：`pageErrors=0`；`networkErrors=3`（`/system/user/totp/verify`、`/report/dataset`、`/system/msg/channel/test/85`）与 hub 镜像"未分类 2"一一对账，全部是**设计内负路径**且各自被通过断言覆盖（F128 ⑤ 负例 UPDATE 被拒、F134 ③ email 未启用负路径、TOTP 负路径）——非新噪声。

## 六、落地核查清单（逐项实证）

- [x] offset 单一事实源：`offset_of` 存在且 4 调用方 + SCIM 钳制接线（grep 实证），饱和口径改 i64::MAX 并有矩阵用例；
- [x] 热路径：`REGION_PHONE_REGEXES`/`GEN_TERA` 为 `LazyLock`，每请求构造计数归零；
- [x] N+1：扫描器 15 点逐条定性（7 点修复 / 8 点定性保留），修复点均有批查方法或新仓储方法落地；
- [x] 吞错：14 点定性，6 点修复（含 2 处 fail-open/谎报成功升级修复），保留项带不变量注释；
- [x] WebHook 并发闸：Semaphore 16 + `acquire_owned` 排队，集成回归锁绿；
- [x] 契约清单：4 条假声明删除 + 注册点注释双向对账（`grep -r "b71 契约审计" stepby-axum/src --include=*.rs` = **15 行 / 12 文件**）；
- [x] 上传链：浏览器探针实证 200 + 落库 + 列表首行新增（F141 ④⑤ 绿），变异证伪见 §3.11；
- [x] MarkdownEditor：类型化 api + `res.data.url`，全仓静态守卫"无手写 multipart 头"绿；
- [x] a11y 560/560、seed_diff 零漂移、九项门禁全绿；
- [x] 吞错族第二波（`if let Ok(…) = …await`）：扫描器补类后实测 12 处 → 修 11 处（4 处属安全/一致性 fail-open）
 + 1 处判定良性保留；`fail_closed_guard.rs` 7 例形状锁绿，`silent_iflet` 计数 **12→1**；
- [x] `SharedStore::get_many` 单条 `IN` 批查（语义逐项保持）；扫描器 `n_plus_one` **15→0**（生产码清零）；
- [x] SCIM externalId 三条写入口（PUT / PATCH path-op / PATCH no-path-op）统一校验器 + 集成测试 4 组新断言；
- [x] JWKS 由"降级发布空文档"改 5xx + i18n 键（zh/en 同步）；
- [x] 文档：TESTING.md / AGENTS.md / RUN-RECIPE / 本台账（§七）+ 历史文档假结论订正 4 处（§3.15）。

## 七、文档更新矩阵

| 文档 | 更新 |
|---|---|
| 本台账 | 新建 `docs/optimization/quality-batch-71-2026-10-16.md` |
| `AGENTS.md` 门禁表 | 后端 lib tests 1372→**1394**、integration_tests 262→**270**；vitest 81/1047→**87/1096** 并写全 src 实测覆盖率 **68.66 / 62.09 / 55.40 / 69.69**（b70 为 67.50 / 61.14 / 53.46 / 68.55）；e2e 主套件行补 F141 抓到 multipart 真缺陷的实证；**deep-e2e 行 2106→1053 证伪订正**（并记最终二进制 42.5min / 中期产物 40.4min 两次单轮 + 分段 1054 互证）与"基线须与断言调用点总量做量级对账"；a11y 行补 **aria-label 撞全页 getByRole** 与补 alt 纪律 |
| `TESTING.md` | 后端基线行 1371/1372 两处漂移对账为 **1394 / 集成 270**，逐项列本批 +22 例；前端 81/1047→**87/1096** 与新测试面说明；门槛行补"构建模式看入口 chunk"；deep-e2e 行改 **86 模块 / 1053✅ / 48 SKIP** |
| `tests/e2e/RUN-RECIPE.md` | 头部"75 个功能"→142（过期订正）；b70 小节 **§3.55 与 b64 同名冲突 → 重编号 §3.56**；新增 §3.57：multipart wire-level 探针取证配方、F63 aria-label 撞车、F117 分段假信号、入口 chunk 判模式、b71 门禁终值、**§3.57.6 deep-e2e 基线证伪**、**§3.57.7 ux-compat 需 `STEPBY_UI_URL`**、**§3.57.8 后端改动后重跑 e2e 的固定顺序（exe 锁 + 计划任务 + 25s 预热）** |
| `SECURITY.md` 已知问题表 | 三行过期断言回代码订正（列级脱敏已存在 / 限流已跨实例 + MatchedPath / sms 已真实派发），各写明**残留边界** |
| `docs/optimization/roadmap7-adjudication-2026-10-11.md` | 头部加"b71 状态回填"：#1 initialize 拆分已执行（6778→**737 行**）、#6 裁决不执行、#7 维持缓 |
| `docs/optimization/file-audit/fa-vue-infra.md` | 三处订正：L112 实例默认头原判"良好实践"作废、"axios 会对 FormData 兜底"证伪、§8.3 P2 建议改判（删除手动头不足以复原链路） |
| `docs/optimization/OPTIMIZATION_PLAN_ROUNDS101-102.md` | API-002 由"✅ 已修复"改判"⚠ 修复不完整"，指向 b71 终修与回归锁 |
| `docs/optimization/link-audit-2026-10-05.md` | "AI 无前端配置界面"缺口已闭合（`views/system/aiConfig/index.vue` 实证），保留原文 + 注记 |
| `docs/optimization/enterprise-delivery-remaining-2026-10-13.md` | §五加"b71 对账"：e2e/deep-e2e/vitest/后端数字与 Vue 覆盖率口径全部更新，并声明 2106 不可复现 |
| `scripts/rust_hygiene_scan.py` | 由 b71 一次性脚本**固化为常驻工具**（改名 + 输出参数化 + 七类含 `silent_iflet`）；一次性插注释脚本用完删除 |
| 历史台账类 | 不改写（b70 台账 §七提到的 `RUN-RECIPE §3.55` 因重编号需在**本台账**留一句：该小节现为 §3.56） |

## 八、方法论沉淀

1. **代理/文档结论一律要机械取证**：本批两个审计代理交付含不存在文件与伪造严重缺陷；`scripts/rust_hygiene_scan.py` 的**七类**计数才是动手依据。**取证脚本本身是产出物**——常驻工具化后下一批直接比差值（本批终值：N+1 **15→0**、`silent_ok` **14→9**、新增类 `silent_iflet` **12→1**），比"重述缺陷清单"更抗漂移；反之**一次性迁移脚本（如批量插注释）用完必须删**，留着就会被当成可重跑工具而误伤新代码。
2. **"已修复"必须问"被哪条断言保护"**：F141 之所以能抓住 multipart 缺陷，是因为它是**第一条经 `service` 的浏览器 UI 上传链**；此前所有上传断言要么走裸 axios 要么手工拼 multipart，默认头污染因此隐身自 initial commit。链路覆盖的"形状"决定了缺陷能不能被发现。
3. **axios 1.x 实例默认头是全局污染源**：`instance.defaults.headers['Content-Type']` 会合并进**每一个**请求；FormData 在 transformRequest 阶段就被 JSON 化，而"移除头"的逻辑在之后的 resolveConfig——**顺序性缺陷无法靠上游默认值修**，必须在请求拦截器压制（`setContentType(false)`，且不能用 `delete`，会被 dispatchRequest 的 urlencoded 缺省补值回填）。
4. **响应包装形状要按后端单一事实源核对**：`AjaxResult<T>` 的 `T` 在 `data` 下，读 `res.url` 编译期无感、运行期恒失败——类型生成物（`generated/*.ts`）与手写 types 的漂移同样要回代码证伪（§3.9 externalId）。
5. **钳制口径跟随最窄消费者**：offset 饱和到 u64::MAX 在 Rust 侧"更安全"，但下游 `offset as i64` 会翻负——先找最窄消费者再定钳制值（§3.1）。
6. **缓存"构建可能失败"的东西要缓存 Result**：`LazyLock<TeraResult<Tera>>` 既不 panic 到请求路径，又保留 fail-closed 500 与 i18n 键消费者（§3.2）。
7. **吞错与 fail-open 要分开定性**：`let _ = rollback()` 是噪声；`_ =>` 把 DB 故障折叠成"无密钥投递"是**安全语义倒置**；重试计数不看投递结果是**谎报成功**。三种"看起来都在吞"，处置完全不同（§3.4）。
8. **a11y 属性会撞 e2e 定位器**：给树刷新按钮补 `aria-label="刷新"` 后，F63 的全页 `getByRole(/^刷新$/)` 抢先命中树面板按钮 → 点了别的接口 → `reqs=0` 真回归。双侧修：可访问名去歧义（`刷新树列表`，本身也是 a11y 缺陷）+ 用例限定 `.top-right-btn` 作用域。**加可访问名必须全仓 grep 同名定位器**。
9. **分段跑要把"设计内不产条目"的编号排除在区间外**：`--feature=91-120` 会把保留未注册的 F117 当成缺失而报失败假信号，正确写法 `91-116,118-120`。
10. **模式正确性以入口 chunk 验证**：embedded/prod 差异在 baseURL 注入，`index.html` 里查 `/prod-api` 是空探针；正确姿势是 grep `static/js/index-*.js`。
11. **基线数字要做"量级对账"，不只是复跑**：deep-e2e 历史基线记 2106，而全文件断言调用点只有 1167 处——
    任何**超过调用点总量**的基线必然错（翻倍誊写）。对账三件套：全量单轮、分段求和、调用点总量。
12. **fail-closed 不是普遍正确的默认值**：把匿名化审计归属预读改成 `?` 后，
    `user_erasure` 的**幂等重放契约**（二次调用 200 + 零计数）当场被打破成 404。
    改吞错为抛错前必须先问"这条链路的幂等/重放/未命中语义是什么"——
    守卫类读取（超管保护、唯一性校验、事件租户归属）fail-closed；
    重放/展示类预读（匿名化归属、审计富化）应"容忍未命中 + 必须留痕"。
13. **形状锁的扫描面必须剔注释**：治理点的注释天然会引用被禁的旧写法（"原写 `if let Ok(…)`"），
    不排除就会把文档判成回归（本批 `fail_closed_guard` 首跑即自爆）。
    凡是源码形状测试，统一以"`#[cfg(test)]` 之前 + 非 `//` 行"为语句面。
14. **同一字段的多个写入口径要一次对齐**：SCIM `externalId` 的 PATCH 查重、PUT 裸写——
    只修"发现的那条"就会留下第二条。收口方式是抽**一个校验 helper** 并断言"调用点 ≥ 入口数"。
15. **降级发布"合法但错误"的文档比 5xx 更危险**：JWKS 在 DB 故障时返回 `{"keys":[]}` 会被 RP
    当作权威并缓存，导致全部 id_token 误拒；返回 5xx 时 RP 会沿用上一份。
    凡"缓存型公理文档"（JWKS/discovery/能力矩阵）都应 fail-closed 而非降级为空。


## 九、悬挂提交分析（三仓逐项定性）

| 仓 | dangling | 定性 | 处置 |
|---|---|---|---|
| `stepby-axum` | 0 | — | 无需处理 |
| 根仓 | `04cbc86`（"批七十台账一次达标"，父 `be715b6`） | `403b9b8` 的 **amend 前版本**（同内容、gitlink 指向旧 vue） | 残骸，HEAD 已含全部工作 |
| 根仓 | `e15d753`（"批六十五台账补依赖安全处置"，父 `cee9aa4`） | `c9dca96` 的 amend 前版本；`git diff HEAD:file e15d753:file` 显示 **HEAD 多两行**（CI 双绿 + cargo audit 结论）⇒ HEAD 为超集；且该 commit 曾误加 `姒夓趓痱拽.txt`（mojibake 垃圾文件），amend 已剔除（`git ls-files` 现仅 `deploy/helm/.../NOTES.txt`） | 残骸，零未合并内容 |
| `stepby-vue` | `4048c53`（恢复 makeMap/titleCase） | HEAD `a014c56` 同标题的 amend 前版本 | 残骸 |
| `stepby-vue` | `bdf4179`（死代码清理 27 项） | HEAD `2136767` 的 amend 前版本；与 HEAD 的 3 个文件差异全部来自**后续** `a014c56` 的恢复改动 | 残骸 |
| `stepby-vue` | `28c83c0`（b65 覆盖率工程，587 files / 216165 insertions） | `git diff --name-only 28c83c0 HEAD` 的 630 项差异**全部**是 `coverage-new/**/.tmp/*.json` 临时覆盖率产物（amend 已剔除）；四套测试文件与 main.mjs 改动均在 HEAD（`git ls-tree HEAD` 实证存在） | 残骸，且是"误提交产物被 amend 剔除"的正样本 |

**结论**：5 处悬挂提交**全部是 amend 前残骸**，逐项以"HEAD 是否为其超集"验证（非凭标题推断），**零未合并工作**，故无需 merge。
**本批 git 收尾后复扫（`git fsck --no-reflogs --unreachable`）**：`stepby-axum` **0**、根仓仍是上述 2 处、
`stepby-vue` 由 3 处增至 **5 处**——新增的 `7796775` / `fb045f1` 是**本会话我自己两次"仅改提交信息"的 amend 前版本**
（首版信息被 heredoc 截断、第二版用例数未经证就写）。对 HEAD~1 做 `git diff --stat` **两侧同树（空输出）**，
即零内容损失，属最良性的一类残骸。教训：**提交信息里的数字必须先核实再落笔**（本次 `1051→1096` 的
per-file `it(` 计数核对就是补做这一步），以及 **amend 只改 message 也要留下可核证的同树证据**。
**不执行 `git gc --prune=now`**：该操作不可逆且对体积无收益，残骸会随仓库自动 pack 自然回收；
判据与处置口径记入本节供后续批次复用。
**纪律沉淀**：`587 files / 216165 insertions` 的悬挂体是"临时产物差点入库"的指纹——
提交前 `git diff --cached --stat` 审 include 内容（本批 vue/axum 提交前均执行）。

## 十、Git 收尾

- `stepby-axum`（1 个主题提交）：`f9e21a1` 六族收口 + 守卫 fail-closed 第二波（56 文件 +2040/−489）
- `stepby-vue`（3 个提交）：`ae959a2` 上传链默认头真缺陷 + wire-level 回归锁（3 文件）/
  `28767f5` 类型契约 + a11y + i18n + 死代码 + 覆盖率工程（41 文件，用例 1051→1096）/
  `697de33` F63 定位加固 + RUN-RECIPE 配方与基线订正
- 根仓：本提交（台账 + AGENTS/TESTING/SECURITY + 历史文档订正 + `scripts/rust_hygiene_scan.py`
  + graphify 同步 + 两个 gitlink）
- **不入库的本会话外工作**：`stepby-logo.miora`、`stepby-logo_assets/*.png`、
  `stepby-vue/src/assets/logo/logo-monochrome.svg`（+ `logo.svg` 修改）属用户 logo 作业，逐路径排除；
  `stepby-vue/graphify-out/` 为早前一次性 graphify 运行产物（无内层 .gitignore），保持未跟踪不入库。
- 四远端推送（fast-forward，无 force）：
  `stepby-axum` `c95c6c0..f9e21a1` → origin / labs / github / gitee 四仓全成功；
  `stepby-vue` `a014c56..697de33` → 同四仓全成功（github 首次 `git fetch` 出现
  `expected flush after ref listing` 的瞬时传输错误，不影响 ref 判定，push 一次即成功）；
  根仓无远端（仅本地历史）。
- **CI 双仓四绿（GitHub Actions，main 分支，head_sha 精确匹配）**：
  `stepby-axum f9e21a1` 的 CI + Security Scan、`stepby-vue 697de33` 的 CI + Security Scan
  **均 conclusion=success**（axum CI 轮询 9 次约 4 分钟后转绿；首轮 WinError 10060 为 API 侧瞬时超时，
  非流水线失败）。根仓回填提交：`d37d4a5`（台账 + 基线同步 + gitlink）→ 本回填提交。
- **发布前安全审查口径**：Qoder Security 的 `l2_enabled` / `l3_enabled` 在本机均为 `false`
  （`status=ok`，即组件已就绪但档位关闭），故本次**无法**执行人工 L2/L3 审查；
  实际安全门禁由推送时自动扫描（0 findings）+ 双仓 CI 的 Security Scan（success）承担，
  并已在台账内如实记录"未做人工深度审查"这一事实。要补做需在 Qoder Agent SDK 的
  `securityScan` / `security_scan` 选项开启对应档位后重跑。
