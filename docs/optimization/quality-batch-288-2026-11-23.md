# 质量优化台账 b288（2026-11-23）

## 1 起点与基线

- 起点：根仓 `2e1c3b4` / axum `efedb8f` / vue `931e99a`（b287 已收口，三仓干净、gitlink 一致）。
- 本轮性质：**第 61 个质量轮（变化面轮，全量断面仍 b286 第 59 轮）+ 三路深审（后端错误语义 / 前端错误一致性 / 门禁测试有效性）+ 主审独立回码**。
- 悬挂：22 枚全在基线，无新增。
- 深审报告：三路均限时 15 turns 并及时回读。后端路 3 候选（2 成立 1 证伪）；前端路 3 候选（全部证伪/不立项）；门禁路 2 候选（全部不立项）。主审独立回码 9 方向（XSS / 限流 IP / 测试假绿 / 请求超时 / 本地存储 / 导出租户 / 文件名净化 / token 刷新 / i18n 双档）全 0 发现。

## 2 复核方法（深审项一律回码坐实）

- 三路深审共 8 候选，逐条回码后 2 成立、6 证伪/不立项。
- 本轮深审幻觉与夸大再次实证：
  - 前端 P1「非字符串 msg 渲染 [object Object]」——后端 `AjaxResult.msg` 是编译期 `String`，无真实非字符串形态，降级不立项；
  - 前端 P2「Pagination 应回最后一页」——`currentPage*val>total → 回第 1 页` 是 element-plus 官方防越界惯例，主观偏好非缺陷；
  - 门禁 P2「prod_face selftest 正控可跳过」——真码用 3 个独立 TemporaryDirectory + 逐条真实断言，无 src_root 参数/旁路，描述与真码不符。
- 两处成立项均带四维度横查 + 变异实证守卫非虚锁。

## 3 逐项落地与四维度横查

### B1（P1）SCIM 组管理端把 403 跨租户越权吞成 500

**缺陷**：`src/handler/sys_scim_group_handler.rs::scim_to_app` 只映射 400/404/409，其余落 `_ => AppError::internal`。而 `scim_group_service.rs:950-992` 有 4 处 `ScimError::new(403, …)`（跨租户角色/部门绑定越权，`tenant_allowed`/`grant_ends_match` 失败）——租户操作者绑跨租户角色时拿到"内部错误 500"而非"禁止访问 403"，与协议端 `scim_handler.rs::scim_error_response_for_app`（尊重任意 `ScimError.status`）口径漂移。

**修法**（单一事实源 + 结构化，非逐个补 403）：`scim_to_app` 改为尊重 `ScimError.status` 的任意合法 4xx/5xx（400-599）：常见码 400/401/403/404/409/429 走语义构造器，其余 `AppError::new(status,…)`；非数字/越界 fail-closed 回落 500。`AppError.code` 即 HTTP 状态码（`IntoResponse` 按 code 映射，测试 `new(418,…)` 保留）。结构上不再可能漏映射任何 status。

**四维度横查**：
- ①同一判据：`ScimError → AppError` 转换仅 `scim_to_app` 一处（`map_err` 于 69/92/138/181 四个管理端端点），修一处全覆盖；协议端 `scim_error_response_for_app` 是另一入口且已尊重任意 status，非同类缺陷 ✓
- ②同一入口：4 个管理端端点（detail/bind/edit/delete）共用该转换 ✓
- ③同一渲染分支：无 UI 分支，HTTP 状态码语义统一 ✓
- ④共享工具调用方：`AppError` 构造器未改，仅调整调用，无需级联 ✓

**验证**：新增 2 条单测（8 组 status 映射 + 非法 status fail-closed），403→403 核心断言。

### B2（P2）13 处 VO 显示型时间字段用 UTC 裸串 → 前端早 8 小时

**缺陷**：5 个 service 共 13 处 VO 时间字段（`create_time`/`update_time`/`last_login_time: Option<String>`）用 `m.create_time.map(|t| t.to_string())`。`NaiveDateTime::to_string()` 输出 `2026-01-02 03:04:05`（空格分隔、UTC 墙钟无标注）。库里存的是 UTC naive（`now_naive` 写入），前端 `parseTime`（`stepby.ts:41-46`）把空格串按**本地串**解析 ⇒ +08 部署显示比实际早 8 小时。而同系统其它端点用 `datetime::serialize`（ISO+Z）⇒ 解析正确。受害端点实证：`report/index.vue:136` 用 `prop="createTime"` 直接显示 UTC 裸串；`scimGroup/index.vue:77` 用 `.replace('T',' ')` 兼容两种。

**已有先例**：`sys_oper_log_service.rs:1200` 早已用 `format_utc_naive_local` 修过同类（注释明载"此前 UTC 裸串被前端按本地解析 → 早 8 小时"）。本轮是把这个正确口径铺到全部同类点。

**修法**：13 处统一改为 `.map(crate::common::datetime::format_utc_naive_local)`（UTC→真本地墙钟，与 sys_oper_log 同口径；对前端 prop 直接显示与 parseTime 两种消费方式都正确）。

**四维度横查**（深审只报 flow_definition 1 处，横查扩至 13 处）：
- ①同一判据：全 service 扫 `create_time|update_time|last_login_time` 的 `.map(|t| t.to_string())`，精确命中 13 处（flow_definition 2 / report_dataset 4 / scim_group 2 / sys_msg 2 / sys_oauth 3），全改；`sys_user:3473` 的 `.map(|t| t.to_string())` 是部门 ID 列表（非时间），排除 ✓
- ②同一入口：各 VO 的 `from_model` 映射，无别的出口 ✓
- ③同一渲染分支：report/scimGroup 两种消费方式均兼容本地墙钟串 ✓
- ④共享工具调用方：`format_utc_naive_local` 既有函数，未改动其内部，仅新增 13 调用点 ✓

**实施插曲**：批量替换脚本的字段访问链提取错误，生成 `m.create_time..map(...)` 双点语法（cargo check 报 26 个 E0308/E0425）——这是"每项落地必须验证"的价值，立即修正为单点后重新编译通过。

**验证**：新增守卫 `vo_display_time_fields_use_local_wallclock_not_raw_utc_string`（扫全部 service，禁止 UTC 裸串时间字段 + 要求新口径命中 ≥13 防恒绿 + 合成双向）。

## 4 证伪与不立项

| 候选 | 来源 | 判定 | 理由 |
|---|---|---|---|
| 非字符串 msg 渲染 `[object Object]` | 前端深审 P1 | 不立项 | 后端 `AjaxResult.msg` 编译期 `String`，正常响应无非字符串形态；无真实受害者（request.ts 10 处直接拼接确绕过 resolveApiErrorMessage 守卫，但类型契约保证） |
| `code \|\| 200` 吞 code=0 | 前端深审 P2 | 证伪 | 后端成功码 200（`AjaxResult::success`），无 code=0 形态 |
| Pagination pageSize 回第 1 页而非末页 | 前端深审 P2 | 证伪 | `currentPage*val>total → 第 1 页` 是 element-plus 官方防越界惯例，主观偏好非缺陷 |
| 错误文案绕过 i18n（英文请求返中文） | 后端深审 P2 | 不立项 | 需逐端点确认是否有真实英文 API 消费者；本轮无具体受害端点，防御性改进按判例不立 |
| CI 用 `ref: main` 覆盖 gitlink pin 的版本 | 门禁深审 P1 | 不立项 | 当前 gitlink SHA 与子仓 main HEAD 完全一致（efedb8f/931e99a）、无真实 drift；根仓无 remote、CI 从未执行、改动无法端到端验证；属架构张力非确定缺陷 |
| prod_face selftest 正控可跳过 | 门禁深审 P2 | 证伪 | 真码用 3 个独立 TemporaryDirectory + 逐条真实断言，无 src_root 参数/旁路，描述与真码不符 |
| XSS / 限流 IP / 测试假绿 / 请求超时 / 本地存储 / 导出租户 / 文件名净化 / token 刷新 / i18n 双档 | 主审独立回码 9 方向 | 0 发现 | 全部已单源化+守卫（highlight 先 escapeHtml、extract_client_ip 可信代理门控、0 个 skip/only、timeouts 单一源、无敏感存储、导出复用 list 租户谓词、sanitize_filename、U19 401 队列、ZH/EN 双档 835=835） |

## 5 验证汇总

| 项 | 命令 | 结果 |
|---|---|---|
| 后端编译 | `cargo fmt --all --check` / `cargo check --lib` | 0 / 0（中间态双点语法错误已修） |
| SCIM 映射单测 | `cargo test --lib scim_to_app` | 2/2 PASS |
| 时间口径守卫 | `cargo test --lib vo_display_time_fields_use_local_wallclock_not_raw_utc_string` | 1/1 PASS |
| SCIM 守卫变异 | 去掉 403 臂 + 通用臂只收 5xx（403→500） | 精确转红（403 映射测试 FAILED，EXIT=101），还原绿 |
| 时间守卫变异 | 一处时间字段改回 t.to_string()（正则跨行锚点） | 精确转红并点名"UTC 裸串（前端早 8 小时）"，EXIT=101，还原绿 |
| 后端 clippy | `cargo clippy --lib -- -D warnings` | 0 warning |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue | 全过（296 md，无悬空/重号/粘连） |

## 6 终态回填

- **落地 2 项**：B1 SCIM 403 越权不再吞成 500（sys_scim_group_handler.rs + 2 单测）；B2 13 处 VO 显示型时间字段 UTC 裸串 → 本地墙钟（5 个 service + datetime.rs 守卫）。深审另 6 候选 + 主审 9 方向全不立项/0 发现。
- **验证**：cargo fmt/check/clippy 全 0（中间态双点语法错误 + repo_root 私有 + 跨行锚点三次自曝均当场修）；SCIM 2/2、时间守卫 1/1；两守卫变异实证均精确转红（403→500、UTC 裸串），还原绿；文档守卫 5 把（296 md）全过。
- **未跑全量**：变化面轮，全量断面仍 b286，下一十轮全量另行安排。
- **提交**：stepby-axum → 根仓（台账 + gitlink）。vue 本轮零改动（`931e99a`）。提交哈希见收口记录。
