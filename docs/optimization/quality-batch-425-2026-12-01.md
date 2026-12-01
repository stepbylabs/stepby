# 质量批次 425（2026-12-01 · 变化面轮）

> 承接 b424。本轮换了立项方法：**"注册路由 × 集成测试触达 × 探针触达"三方对账**，
> 扫出 22 条"集成测试与探针都没碰过"的路由（脚本 `_scratch/_b425_gap.py`：
> 注册 370 条 / 集成测试触达 314 / 探针触达 91）。从中挑出可本地自足验证的监控·审计面，
> 真机逐条探活，**当场撞出一个真实缺陷**：`/monitor/log/tail` 只认 snake_case 查询参数。

## 一、本轮立案

| # | 缺陷 | 取证 | 判定 |
|---|---|---|---|
| 1 | **`GET /monitor/log/tail` 只认 `file_name`，按平台统一约定拼 `?fileName=` 直接 400「请求参数解析失败」** | 真机：`?fileName=app.log.2026-11-30` ⇒ **400**；`?file_name=app.log.2026-11-30` ⇒ 200。全仓 300+ 查询参数都是 camelCase（`pageNum` / `userName` / `beginTime` …），`LogTailQuery` 是 3 个例外之一（另两个是 `AnchorListQuery`、`ScimGroupQueryDto`） | 缺陷。axum 的 Query 拒绝**不点名缺哪个字段**，按约定拼参数的调用方（第三方集成 / fork 出去的 SDK / 写探针的人）只能靠猜。本轮我第一次探这条端点就撞上，用的正是 `fileName` |

## 二、修法（全部真实现）

| # | 落点 | 做法 |
|---|---|---|
| 1 | `handler/monitor_log_handler.rs`（`LogTailQuery`） | 补 `#[serde(rename_all = "camelCase")]` + `#[serde(alias = "file_name")]`：camelCase 为主名、旧 snake_case 仍可用 ⇒ **现有前端零改动**（`views/monitor/logtail` 发的就是 `file_name`） |
| 1 | `handler/sys_oper_log_handler.rs`（`AnchorListQuery`） | 同法：`pageNum`/`pageSize` 为主名 + `page_num`/`page_size` 别名 |
| 1 | `handler/sys_scim_group_handler.rs`（`ScimGroupQueryDto`） | 同法：4 个字段全部加 camelCase 主名 + snake_case 别名 |
| 1 | `handler/api_contract_guard.rs`（**判据 6**，新增） | 形状锁 `query_dtos_use_camel_case_params`：生产面所有被 `Query<T>` 消费的 DTO，若含下划线字段则属性段必须 `rename_all = "camelCase"`，否则红并点名 `file::struct  下划线字段=[…]`。**白名单只给协议强制项**（RFC 6749/7636/7592 的 `AuthorizeQuery.client_id` / `LogoutQuery.id_token_hint`），且白名单自身做活性校验（结构体与字段都必须还在），避免"代码删了白名单照绿"。含合成双向（坏形状必须被抓、好形状不得误报） |

## 三、同类横向检索

| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ① 同判据 | `Query<` 消费的 DTO + 下划线字段 + 缺 `rename_all` | 生产面共 **26 个**含下划线字段的查询 DTO；本轮修的 3 个是唯一缺 `rename_all` 的，其余 21 个早已合规，2 个是协议强制（不改）。修完锁绿 |
| ② 同入口 | 三处 DTO 的前端/其它调用方 | `LogTailQuery`：`views/monitor/logtail/index.vue` 发 `file_name`（alias 保活）；`AnchorListQuery`：前端未调用（仅运维/脚本），OpenAPI 文档随之更新；`ScimGroupQueryDto`：`views/system/scimGroup` 若发 snake_case 同样保活。**三处都没有"必须改成 camelCase"的调用方** ⇒ 纯增量兼容 |
| ③ 同渲染分支 | 前端 TS 对应类型 | `api/monitor/logtail.ts` 的 `tailLogFile(params)` 用 `file_name`，与 alias 一致，未改；响应侧 `LogTailResponse` 本来就是 camelCase，未动 |
| ④ 共享工具 | `compliance-report` / `stats` 两个"同一张表的两个 total" | 真机核对：`compliance-report.summary.total = 4389`（全量，等于 `sys_oper_log` 行数），`stats?days=7` 的 `total = 2290`（窗口内）。**两者口径不同但各自自洽**（`total = success + fail`、`businessTypes` 求和 = total），且 `stats` 的 `days` 参数在 utoipa 里已文档化、前端 7/14/30 选择器显式传 ⇒ **判为非缺陷**，但把"自洽性"与"窗口单调性"两条钉进探针（口径漂移会立刻红） |

## 四、验证

| 项 | 结果 |
|---|---|
| 新增形状锁 | `query_dtos_use_camel_case_params` 绿；变异（去掉 `LogTailQuery` 的 `rename_all`）⇒ 红并点名 `src/handler/monitor_log_handler.rs::LogTailQuery  下划线字段=["file_name"]` |
| 探针新增 `auditops` | 见 §五（12 条此前零覆盖端点，含"camelCase 可用 / snake_case 仍可用 / 穿越拒绝"三面） |
| 全量 libtest / 静态门禁 / 真机 all | 见 §五 |

## 五、提交

- `stepby-axum` **bfcd985**（4 文件，+212）：三个查询 DTO 统一 camelCase 主名 +
  snake_case 别名；`api_contract_guard` 新增判据 6（含白名单活性校验与合成双向）。
- 根仓 **0ec0d0d**（5 文件，+320/-2）：探针第 18 子命令 `auditops`、TESTING 17→18、
  CHANGELOG、本台账。
- `stepby-vue` 本轮无改动（三处 DTO 都靠 `alias` 兼容，前端零改动）。
- 悬挂：`stepby-vue` 无改动 ⇒ lint-staged 未触发；审计"合计 27 枚 = 基线、无新增不可达提交"。

## 六、本轮验证数字

- 全量 libtest：**2969 passed / 0 failed / 1 ignored**（455.60s；b424 为 2968，+1 新锁）。
- `cargo fmt -- --check` 0；`clippy --all-targets --all-features -- -D warnings` 0。
- `api_contract_guard` 全组 **22 passed**（改格式后复跑）。
- 真机探针 `all`（18 子命令）：**262 PASS / 0 FAIL**，`EXIT=0`（b424 为 236，+26）；
  `auditops` 单跑 23/23，含 `/monitor/log/tail?fileName=…` 修复后实测 200
  （修复前恒 400「请求参数解析失败」）与 `../` 穿越实测 400「无效的日志文件名」。
- 变化面静态门禁：**22 / 22 PASS**。
- `test-data-audit`：**全部判据为 0**（残留清理 34 行含 `probe_shape:sys_pat=1` 后，
  等静默 10 分钟再判）。
- 变异：去掉 `LogTailQuery` 的 `rename_all` ⇒
  `query_dtos_use_camel_case_params` 红并点名
  `src/handler/monitor_log_handler.rs::LogTailQuery  下划线字段=["file_name"]`；还原后绿。
