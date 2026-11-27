# b364 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面测试轮。
> 本轮承接 b363 的「部署形态差异」切面：跨域分离部署（前端域名 ≠ API 域名）下，
> REST 与实时通道的**取源不一致**。

## 一、立项与取证

| 编号 | 缺陷 | 取证（回码） | 影响 |
| --- | --- | --- | --- |
| B364-1 | WS 地址硬拼页面 host，与 HTTP 层的 base 取源不一致 | `utils/websocket.ts:76`（旧）`` `${protocol}//${window.location.host}/ws` ``；而 HTTP 层 `utils/request.ts:266` `baseURL: import.meta.env.VITE_APP_BASE_API` 支持**绝对地址** | `VITE_APP_BASE_API` 配绝对地址（`cors_origins` 就是为这种形态准备的）时，REST 走 API 域名、WS 却连**前端域名** ⇒ 通知、强制下线、任务进度、会话到期事件**全部静默失效**（不报错、界面上也看不出实时通道没连上） |

为什么按缺陷立项：`VITE_APP_BASE_API` 是 axios 标准用法（绝对地址合法），服务端
`[server].cors_origins` + b363 的 expose/allow 清单就是为分离部署准备的——HTTP 层支持、
实时层不支持，属于同一配置项在两层语义分叉。

## 二、逐项落地（`utils/websocket.ts`）

- 抽出**纯函数** `resolveWsUrl(baseApi, location)`（可单测）：
  - base 为绝对 http(s) 地址 ⇒ 同主机 `ws(s)://<host>/ws`（后端 WS 路由在根；反代同源形态）；
  - 相对前缀 / 空值 / undefined ⇒ 页面自身 host（**推荐同源部署零变化**）；
  - 畸形绝对地址（如 `https://`）⇒ 回退页面 host（一个配置笔误不该让实时通道彻底不可用）。
- `connect()` 接线改用 `resolveWsUrl(import.meta.env.VITE_APP_BASE_API, {protocol, host})`。

## 三、同类横向检索（铁律 3，逐维）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | `VITE_APP_BASE_API` 消费方 | `request.ts`（axios baseURL）→ `blobRequest.ts` / `plugins/download.ts` 全部经同一 axios 实例；`websocket.ts` 是**唯一没跟上的** | 已收口；无第二个直接拼 host 的点（grep `window.location.host` 全 src 仅此一处） |
| 同一入口 | `/uploads` 静态 URL | 后端 `save()` 返回的 URL 本就设计为相对（前端 nginx 同源托管 `/uploads`，deploy/README §部署图） | 设计内，不改 |
| 同一渲染分支 | WS 消费方 | 通知（HeaderNotice）、强制下线、任务进度（TaskProgress）、flowTodo、sessionExpired（登出链） | 全部经同一 `wsService`，修一处全链生效 |
| 共享工具调用方 | `resolveWsUrl` | 仅 `connect()` 一个生产调用方 | 单点 |

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 单测 | `npx vitest run src/utils/websocket.test.ts` | **24/0**（原 18 + 新 6：2 条接线用例 + 3 条纯函数用例 + 1 条相对 base 回归） |
| 类型 | `npx vue-tsc --noEmit` | 绿 |
| 风格 | `eslint`（2 个改动文件）+ `prettier --check` | 绿 |

**变异实证**：把 `resolveWsUrl` 的绝对 base 分支临时改成 `if (false && …)` ⇒ 两条新用例同时判红，
接线用例的失败回显 `expected 'ws://localhost:3000/ws' to be 'wss://api.example.com/ws'`
——**正是旧实现的输出**（WS 连到前端页面 host）。逐字还原后复绿。

## 五、探针（避免下轮重复立项）

- 子路径部署（`https://host/admin/`）不受支持（router 无 `BASE_URL`、README 无此形态），
  故 `/ws` 写根路径与既有 nginx 模板一致，不需要跟随 base 的 path 段。
- `.env.*` 全系 `VITE_APP_BASE_API` 都是相对前缀（`/prod-api` 等），因此**同源部署零变化**；
  只有运维显式配绝对地址（文档允许）才走进新分支。

## 六、终态

- 提交：vue 子仓 + 根仓台账/CHANGELOG。
- 悬挂审计：提交后复核（vue 提交可能产生 lint-staged 备份 WIP，按既有流程归档）。
