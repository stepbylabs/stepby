# 质量批次 b408（2026-11-30）

## 一、扫描结论（真机冒烟 + 静态审计，立案 1 项、连带 4 处）

本轮先做**真机链路冒烟**（本地 SQLite + local 共享态启动后端，逐条打真实接口），再针对冒烟中暴露的
异常做静态取证：

| 角度 | 结论 |
|---|---|
| 登录 / 鉴权 / `/getInfo` | ✅ 200（admin 已改密，启动日志不再打印默认凭据） |
| 11 条核心列表（user/role/config/dict/notice/backup/task/online/my-session/recording/pat） | ✅ 全部 200 且 `rows` 非空 |
| 字典 CRUD 往返（增/查/改/详情/删/删后详情） | ✅ 全通过 |
| 导出 Excel（表单编码通道） | ✅ 200 + `PK` 魔数 + `Content-Disposition` |
| 公告创建 / 列表 / 删除、PAT 签发 / 列表 / 吊销、我的会话 | ✅ 全通过 |
| 边界：重复字典类型、重复用户名、删/停用超管、pageSize 越界、排序注入、LIKE 通配符 | ✅ 均按契约拒绝或钳制（0 处 500） |
| 错误契约：404/405/401/畸形 JSON/CORS 预检 | ✅ JSON 契约 + trace_id；CORS 预检头齐全 |
| **体积超限（413）** | ❌ **立案 b408-1**（同一原因三种结论，且状态/载荷矛盾） |
| 审计/上传/提取器同族 | ❌ 连带 4 处（见 §三） |

## 二、b408-1：请求体超限的状态语义分裂（真机取证）

同一份 11MB JSON（全局 `DefaultBodyLimit = 10MB`），三个入口三种结论：

| 入口 | 改造前 | 根因 |
|---|---|---|
| `/login`（裸 `Json`，经 `extractor_contract` 中间件） | 413 ✅ | 中间件按状态码分档 |
| `/system/config`（`ValidatedJson`，覆盖绝大多数写接口） | **400「请求参数解析失败」** | 提取器把**一切**拒绝折叠成 400 |
| 无 Content-Length（chunked）→ 任意 JSON 接口 | **400「请求参数解析失败」** | 审计中间件读体超限后**转发空体**，下游按 EOF 判成畸形 JSON |

且即便修好提取器，`AppError::new(413, …)` 在默认 `legacy` 档会回落 **200 OK**——真机实测出现
「HTTP 200 + body 413」的矛盾响应（监控按 200 计数、代理/SDK 按成功处理）。

**修法（单一事实源 + 状态语义保留）**：

1. `common::extract` 新增 `rejection_message(status)` / `rejection_to_app_error(status)`：
   413 = 体积超限、415 = 内容类型不支持、其余解析类拒绝 = 400；`ValidatedJson` / `ValidatedQuery`
   与 `middleware::extractor_contract` **共用**这一份映射（此前是两份实现，必然漂移）。
2. `common::http_status::legacy_status` 补 `413 → PAYLOAD_TOO_LARGE`、`415 → UNSUPPORTED_MEDIA_TYPE`
   （标准 HTTP 语义，与「未归类业务码回落 200」的兼容口径无关）。
3. `middleware::oper_log`：请求体读不出时**不再转发空体**，改 fail-closed 413
   （审计行不落：没有任何业务操作发生）；响应体读失败仍落 `unreadable_sentinel`（响应已生成）。
4. `common::upload` 两处超限从「413 语义的 400」改为真正的 413（头像/文件/导入/分片四个入口
   都走 `read_field_limited` / `save_upload_bytes`，单点收口）。

## 三、连带修复（同类横向检索的产物）

| 位置 | 问题 | 处置 |
|---|---|---|
| `ValidatedJson::missing_content_type` 单测 | 旧断言把「缺 Content-Type → 400」固化，而裸 `Json` 同一拒绝是 415 | 改 415 + 内容类型文案（口径与中间件一致） |
| `middleware::oper_log` 哨兵形状锁 | 断言"两处读失败都落哨兵"，与新契约（请求侧 fail-closed）冲突 | 重写为双腿：请求侧 413 fail-closed / 响应侧哨兵 |
| `common::upload` 两条超限单测 | 断言 400 | 改 413 |
| `http_status` 已知码清单（模块文档 + `settings` 配置文档 + 单测） | 未含 413/415 | 同步补全 |

## 四、同类横向检索（铁律三）

| 维度 | 检索键 | 判定 |
|---|---|---|
| 同判据（提取器拒绝 → 响应契约） | `ValidatedJson` / `ValidatedQuery` / 全局 `extractor_contract` 中间件 / 裸 `Json`/`Form`/`Query`/`Path` | 前两者与中间件收敛到 `rejection_message`；裸提取器仍走中间件（`text/plain` 改写），三条路径同一文案 ✅ |
| 同入口（`AppError::new(<4xx>)` 的状态映射） | 全仓生产码字面量状态码 | 新增形状锁 `test_every_literal_error_code_maps_to_itself_in_legacy`：字面量构造的 4xx/5xx 必须在 legacy 映射为同名状态（新增未登记码即红） |
| 同渲染分支（前端 413 处理） | `utils/request.ts` 错误分支 | 413 落 `statusText` 兜底且**后端 msg 优先**（b231 已修），无需改动；上传组件同通道 ✅ |
| 共享工具调用方（体积上限判据） | `read_field_limited` / `save_upload_bytes` / `DefaultBodyLimit` / `oper_log` 读体上限 | 四个上传入口（common/file/avatar/import/chunk）全部经同一函数 ⇒ 单点改即全覆盖 ✅ |

## 五、验证结果

| 项 | 结果 |
|---|---|
| 全量 `cargo test --lib` | 首轮 2899 passed / **1 failed**（`ai_history_http` 的 snake 键用例断言 400，而提取器现按 `JsonDataError` 保留 422）→ 见 §六一致性取舍，用例改为 422；复跑 **2900 passed / 0 failed / 1 ignored** |
| 变化面测试族（http_contract / extract / oper_log / http_status / upload / file_common / api_contract / error） | **203 passed / 0 failed** |
| 新增集成测试 `it_validated_json_rejections_keep_http_status_semantics` | 三条腿：带 Content-Length 413、无 Content-Length（chunked）413、畸形 JSON 仍 400 |
| 新增单测 | 映射保留状态语义（413/415/400/422）、形状锁（提取器与中间件共用映射、无第二份 match）、字面量状态码自映射 |
| 变异（三刀，均观察具体失败消息） | ① 提取器退回无条件 400 ⇒ 集成 `left:400 right:413` 红；② 摘掉 `413`/`415` 映射 ⇒ 单测 `left:200 right:413` + 集成 `left:200` 双红；③ 审计中间件退回转发空体 ⇒ 集成 ①b `left:400 right:413` 红。三刀均 `cp` 还原 + `touch` 复绿 |
| **真机复验**（重建二进制） | 带 Content-Length → **413**；chunked → **413**；11MB 头像上传 → **413「文件大小不能超过 5MB」**；三种形态 body 与状态行一致 |
| clippy / fmt | `clippy --lib --tests` 0 警告；`cargo fmt --all -- --check` 通过 |

## 六、一致性取舍：JSON 数据错误从 400 改为 422

提取器保留拒绝自身状态后，`JsonDataError`（未知字段 / 类型不符 / 缺必填）由 400 变为 **422**。
这不是副作用而是**消除第二处分裂**：裸 `Json`（`/login` 等）经边界中间件对同一类拒绝一直是 422
（`extractor_contract` 的受理状态集合本就是 400/413/415/422），而 `ValidatedJson` 过去把所有拒绝
折叠成 400 —— 同一种"JSON 合法但语义不符"在两条提取路径上给出两种状态码。

- 前端无需改动：`request.ts` 已覆盖 422 分支（后端 msg 优先），错误文案仍统一为
  `error.common.parse_failed`（**不回显字段名/字段路径**，C.9 口径不变）。
- 全量测试里唯一断言"该场景必须 400"的是 `ai_history_http` 的 snake 键用例（它要判的是
  "未知字段被拒"，状态码是顺带写的），已改为 422 并注明原因。
- 兼容性边界：`legacy` 档的"未归类业务码回落 200"只针对**未登记**的码；400/413/415/422
  都是标准 HTTP 语义，两档一致。

## 七、遗留与边界（当轮闭环声明）

- **无挂账**。`413` 进已知码只影响 `AppError::new(413, …)` 的发声面（此前无生产调用点，
  唯一字面量来自本轮 upload 改造），`restful` 档语义不变（400..=599 取自身）。
- 前端零改动：413 的后端 msg 经既有 `statusText` 兜底优先展示（b231 口径），不需要新增分支。
- 代理层（nginx/CDN）自身的 413 仍可能早于应用返回且无 JSON 体，属部署面边界，前端已按通用文案兜底。
