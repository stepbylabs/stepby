# 质量批次 b393（2026-11-29）

## 一、扫描结论（本轮新角度全部收敛）

延续 b392 后再扫七个未覆盖角度，六个有既有防线、两个立案：

| 角度 | 结论 |
|---|---|
| 下载文件名 RFC5987 编码 | ✅ `common/http_download.rs` 统一收口（b139/b365 历史修复在档） |
| 筛选变化重置页码（17 处 handleQuery） | ✅ `useCrudTable` 组合子内置 pageNum 重置（b151 #22）；逐页核对 5 个疑似页：MySessionPanel/tenant 全量列表、menu/dept 树形，均不适用；webHook 走 crudHandleQuery ✅ |
| 大数 ID JSON 精度 | ✅ 业务主键数据库自增（小数值）；uuid 仅文件名 |
| 401 并发竞态 | ✅ U19 Promise 队列 + b186 逐项 traceId + b251 内部请求识别 |
| 请求超时 / panic hook / 安全头 | ✅ 按路由分档超时（b140）、panic hook 结构化日志（P0-New-4）、security_headers 最外层 |
| keep-alive 缓存清理 | ✅ tagsView delView 时回收 cachedViews |
| 导出单次数据量 | ✅ EXPORT_MAX_ROWS 在 SQL 层生效（page_size clamp + X-Export-Truncated 头） |
| **panic 逃逸监控统计面** | ❌ **立案 b393-1** |
| **remote-method 输入流无防抖** | ❌ **立案 b393-2** |

## 二、b393-1：panic 响应面收口（CatchPanicLayer）

**立案事实**：handler/service 的 panic 沿 tokio 任务炸穿整条中间件链——① 客户端拿到**连接重置**而非结构化响应（前端 b151 的 `classifyTransportFailure` 能兜底翻译，但 HTTP 语义上是传输层失败而非服务端 500）；② observability 的 `record` 永不执行 ⇒ **5xx 指标对 panic 频发完全失明**（只能翻 panic hook 日志，无指标可告警）——运维可见性缺陷，用户与监控都无法自行修复。

**方案比较**：
- A：全请求包 catch_panic（最外层）——把中间件自身 panic 也吞进来，但 catch_unwind 边界跨中间件后 request_id/locale 的 task-local 语义不可靠，且外层意味着 panic 500 不经过 monitoring（指标仍失明）。**否决**。
- B（选定）：CatchPanicLayer 挂 **layer 链最内层**（第一个 `.layer()`，紧贴 handler）——业务层 panic（绝对多数）被转成 `transport_error(500)`，回程穿过 request_id/monitoring/locale/security_headers：500 计入指标、带 trace_id 与安全头。中间件自身 panic 不在射程内（代码路径极简，炸断连接与 500 对调用方都可辨认为服务端故障）——取舍写入接线注释。

**实现**：`tower-http` 加 `catch-panic` 特性；回调提成具名函数 `b393_panic_to_response`（layer 与测试共享同一份实现，不存在"锁住 A、跑的是 B"）；msg 复用既有键 `error.common.internal`（与 `AppError::internal` 同源，不新造文案）；locale 在 catch_unwind 边界内 task-local 仍存活可读，`current_locale` 另有 zh-CN 兜底。

**判据**：
- 行为测试：500 + `code==500` + msg 含"内部错误" + content-type JSON；
- 形状锁：接线存在且引用具名函数 + 层序判据（CatchPanic 行号早于 Compression 与 request_timeout = 更内层）+ Cargo.toml 特性登记；
- 变异实证三刀：删接线（编译错拦）、挪层序（形状锁精确红："必须在 Compression 之前添加"）、回调改 503（行为测试精确红）——还原后全绿。

## 三、b393-2：remote-method 输入流防抖（useRemoteOptions 单点）

**立案事实**：`useRemoteOptions.search` 直连 el-select 的 `:remote-method`——每敲一个字符发一个 DB 查询；SQLite 档 `max_connections=1`（单写者），输入 10 字符 = 10 次串行查询排队。竞态正确性有后发先回守卫兜底（不显示错结果），但请求浪费面真实。全仓 4 文件 5 处绑定（alert×2 / flow / message-template / report-sub）。

**方案比较**：
- A：`search` 内部全防抖——被**证伪**：`report/sub` 的 `ensureReportOption` `await searchReports('')` 依赖完成时序（编辑不在首页的报表时补标签），全防抖破坏 await 语义（timber 弹）。
- B（选定）：组合子并排导出 `search`（立即，供 await 时序依赖与 retry）+ `searchDebounced`（防抖 300ms，remote-method 专用）——5 处换绑；防抖窗口合并请求、被合并调用静默 resolve（不永久 pending——**测试抓到的第二个实现缺陷**：初版被取消的旧 Promise 永挂，任何 await 方挂死）；keyword 同步更新（retry 读它不拿旧值）；pending timer 在 `reset`（关闭弹窗 loading 不得闪起）与作用域销毁（onScopeDispose）双点清理。

**判据**：
- 行为用例 4 条：连续 5 输入只发最后关键字 + search/searchDebounced 鉴别对 + reset 取消 pending + 作用域销毁取消 pending；
- **新守卫** `remoteMethodDebounce.guard.test.ts`：全仓 `:remote-method="X"` 的 X 必须以 `Debounced` 结尾——绑错（复制粘贴惯性最强的点）从静默浪费变显式红；
- 变异实证两刀：删防抖（4 用例红）、绑非 Debounced（守卫红）——还原后全绿。

## 四、同类横向检索（铁律三，四维全扫）

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| ① 同判据（输入流直连请求） | debounce/timer/remote | CommandPalette `scheduleGlobalSearch` 300ms ✅ / HeaderSearch `dataSearchTimer` 250ms ✅ | 既有防抖在档，仅 useRemoteOptions 缺——已修 |
| ② 同入口（同一组合子） | `useRemoteOptions` 全部调用方 | alert/flow/message-template/report-sub 4 文件 | 5 处绑定全换 Debounced ✅ |
| ③ 同渲染分支 | `:remote-method="` 属性字面量 | 5 处 | 全部 Debounced + 守卫防回潮 ✅ |
| ④ 共享工具全部调用方 | `search`/`retry`/`reset` 的既有调用 | `ensureReportOption` await search ✅ 保持即时 / retry 用户显式动作保持即时 ✅ / reset 清 pending ✅ | 语义零破坏（vue-tsc 0 error + 受影响测试全绿佐证） |

## 五、验证结果（变化面）

| 项 | 结果 |
|---|---|
| 后端 `cargo test --lib router::` | **3 passed / 0 failed**（cookie 1 + b393 2） |
| 后端 `cargo clippy --lib` | **0 警告 0 错误** |
| 前端 composables 全量 + b391 回归面（tableColumnPersist/StepTable） | **615/615 全绿** |
| 前端 `vue-tsc --noEmit` | **0 error** |
| 前端 eslint（全部改动文件） | **0 error** |
| 变异实证 | 后端三刀（编译拦/层序红/回调红）+ 前端两刀（防抖红/守卫红），还原全绿 |

按"每十轮全量"节奏，本轮（b393，十轮节点在 b400）执行变化面；共享工具（useRemoteOptions）按纪律已跑 composables 目录全量。

## 六、遗留与边界（当轮闭环声明）

- 无挂账。两项立案当轮落地、判据与变异齐全。
- EP 升级若给 remote-method 增加新语义（如防抖内置），守卫判据需复审——已写进守卫文档。
- panic 回调复用 `error.common.internal`：若未来该文案改语义（如变为"数据异常"），panic 语境措辞需同步——形状锁未钉文案语义（属于产品文案面，非结构面）。
