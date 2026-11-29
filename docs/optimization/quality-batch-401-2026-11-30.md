# 质量批次 b401（2026-11-30）：单发上传通道继承 30s 控制档超时（慢网大文件必中断）

## 一、扫描结论（22 个角度收敛，立案 1 项）

| 角度 | 结论 |
|---|---|
| SCIM bearer 时序攻击 | ✅ 哈希后 `constant_time_eq`（`handler/scim_handler.rs:54`），设计正确 |
| WS token 走 query 泄露 | ✅ `Sec-WebSocket-Protocol` 优先 + 审计 `oper_url` 不含查询串，fallback 是已文档化兼容决策 |
| 请求路径正则编译 | ✅ b71 已把热路径全部提为 `LazyLock`/`OnceLock`（custom_scope/page/redact 逐一核对） |
| 请求体大小上限 | ✅ `DefaultBodyLimit::max(10MB)` 全局 + 分片上传按 `body_limit` 推导（b255 容量闸） |
| zip slip | ✅ `canonicalize` 二次校验 + spawn_blocking |
| SVG/HTML 上传 | ✅ 扩展名拒绝清单 + txt 魔数嗅探（b274） |
| mass assignment | ✅ 全部 `tenant_id: Set(operator_tid)` 服务端派生；DTO 里的 `tenant_id` 是上下文/VO 出参 |
| std Mutex 跨 await | ✅ 4 候选全是 tokio Mutex 或块作用域 await 前 drop（M-2/H-1 注释明写设计） |
| cron 校验与时区 | ✅ `calc_next_valid_time` + `[scheduler].timezone` 同源（b321） |
| 主键生成形态（前端精度面） | ✅ 全部自增 serial，远低于 2^53 |
| WS 出站背压 | ✅ 有界通道（b156）+ 写超时（b321）+ 三把形状锁 |
| 调度任务重叠执行 | ✅ `concurrent='1'` 默认 + `executing_jobs` 跳过 + panic 安全清标 |
| ECharts 卸载泄漏 | ✅ `useChart` 组合子统一 dispose |
| 迁移 `down()` 完整性 | ✅ 136/137（缺的是模块注册文件） |
| `/health` 信息暴露 | ✅ `detail` 明写"脱敏后"、探针默认 off、`/ready` body 最小化（b278） |
| 连接池配置 | ✅ schema 登记（`database.max_connections`） |
| 前端 console.log 残留 | ✅ 仅文档注释示例 |
| 请求 ID 全链路 | ✅ 前端注入 → 后端结构化日志 → 错误体 `trace_id`（b124/b186） |
| 金额浮点运算 | ✅ 仅展示格式化，无金额算术 |
| 构建分包 | ✅ b120 路由级分包恢复（497 块，最大 914KB 是懒加载 pdf 库，R6-DEP-19 阈值一致） |
| Cache-Control | ✅ `security_headers.rs` 全局挂载（`router/mod.rs:457`）+ b115 SW 默认 off——**grep 被 `head -8` 截断差点误立案**，`swCache.ts` 文档引用把它救回来 |
| **单发上传超时** | ❌ **立案 b401-1** |

## 二、b401-1：单发上传通道继承 30s 控制档（XHR timeout 覆盖整个上传耗时）

**立案事实**：`utils/request.ts` 的 axios 实例默认 `timeout: CONTROL_REQUEST_TIMEOUT`（30s，b138）。浏览器 XHR 的 `timeout` 属性覆盖**「上传 + 服务端处理」全程**——上传耗时由文件大小 × 上行带宽决定，与"服务端处理快慢"无关。后端单发上限 `common_max_size` 默认 10MB（`common/upload.rs:42` 注释实证）、文件页对 >8MB 才走分片链 ⇒ **≤8MB 的整包上传在 2.2 Mbps 上行就撞 30s 中途 abort**。受影响站点（走 `service` 实例、**全部未显式设 timeout**）：

| 站点 | 内容 |
|---|---|
| `api/system/file.ts uploadFile` | 文件管理页单发路径 + MarkdownEditor 图片 |
| `api/system/user.ts uploadAvatar` | 头像（裁剪图 Blob→FormData） |
| `utils/uploadRequest.ts uploadViaRequest` | **全部 `el-upload :http-request` 组件**（用户导入 Excel 等） |

**结构性缺口**：`blobTimeout.guard.test.ts` 的判据是「每个 `responseType: 'blob'` 必须显式 timeout」（b138），上传面（FormData）不在任何守卫采集面内——与 b99/b138（备份/下载被 30s abort）同族，但那一族收口时上传通道不在刀口里。

**设计（两案比较）**：

- **方案 A（采纳）**：`utils/timeouts.ts` 新增 `UPLOAD_TIMEOUT = 600_000`（与 `FILE_DOWNLOAD_TIMEOUT` 同一量纲：传输时长由大小 × 链路决定、需有限上限防挂死），在 `request.ts` 拦截器的 **`isUploadPayload` 分支内**（b71 既有 Content-Type 收口点）按载荷形状注入；优先序判据 `config.timeout === CONTROL_REQUEST_TIMEOUT` ⇒ 只有"未显式设置"才注入，调用点显式值优先。
- **方案 B（否决）**：三个 api 站点各自补 `timeout: UPLOAD_TIMEOUT`。否决理由——正是 b371/b144 的"多份副本"形态：新增第 4 个上传端点时逐点补 `timeout` 一定漏，且没有任何判据会发现；`isUploadPayload` 分支是"上传载荷走 service 实例"的**唯一构造点**，按形状注入结构上不可能漏。

**互不影响面**：分片上传（`api/upload.ts` 直连裸 axios，单片 `CHUNK_PART_TIMEOUT=120s` 显式）不经本实例；blob 下载/长任务（`FILE_DOWNLOAD_TIMEOUT`/`LONG_TASK_TIMEOUT` 显式、载荷非 FormData）不受注入影响；`blobRequest`/`plugins/download` 直连通道无 FormData 载荷。

**判据**：

- 行为锁 4 条（`utils/request.upload.test.ts`，真实实例 + 桩适配器）：FormData 注入 / Blob 注入 / **JSON 控制请求仍 30s（不得连带放宽）** / 显式非默认 timeout 优先；
- 结构锁 3 条（`api/blobTimeout.guard.test.ts` 新 describe）：`UPLOAD_TIMEOUT` 住 timeouts.ts 单一事实源、注入三件套齐全且**优先序判据在赋值之前**（取分支体到闭合大括号，注入块加行不漂出采集面）、全文件**只有一处** `config.timeout =` 赋值（第二份注入点 = 第二份副本即红）。

## 三、同类横向检索（铁律三）

| 维度 | 命中点 | 判定 |
|---|---|---|
| 同一判据（等待上限 vs 传输时长） | 下载族（`FILE_DOWNLOAD_TIMEOUT`，b138 收口）/ 长任务族（`LONG_TASK_TIMEOUT`，b140 双侧锁对账）/ 上传族（本轮） | 三族同一语义三份常量，各自住在 timeouts.ts 单一事实源，各有守卫；上传族本轮补齐后**"等待上限"语义族无第四条漏网通道**（`timeout: 0` 已被 b138 禁） |
| 同一入口（`isUploadPayload`） | `Content-Type` 置 false（b71）+ timeout 注入（本轮） | 同一分支两件事，注释互相引用 |
| 同一渲染分支（el-upload 通道） | `uploadViaRequest`（b138 收编）与 `:action` 直传 | 直传通道已在 b138 论证禁止（守卫 `directChannel.guard`） |
| 共享工具全部调用方 | `request.ts` 被全仓 import | 请求族 20 文件 / 173 用例全绿 + eslint/prettier 绿 |

## 四、验证

| 面 | 命令 | 结果 |
|---|---|---|
| 行为 + 结构锁 | `vitest run src/utils/request.upload.test.ts src/api/blobTimeout.guard.test.ts` | **22 passed** |
| 请求/上传族全量 | `vitest run`（20 文件） | **173 passed / 0 failed** |
| 静态 | `eslint` + `prettier --check` + `vue-tsc` | 绿 / 绿 / 绿 |

**变异实证（双向）**：

- 删注入两行 ⇒ 守卫腿 2 条 + 行为用例 2 条**四红**（`FormData 上传…改走 UPLOAD_TIMEOUT` 判 `expected 600000, received 30000`）；
- 改成无条件注入（删优先序判据）⇒ 守卫"三件套齐全"腿 + 行为"调用方值优先"用例**双红**；
- `cp` + `touch` 还原后 22/22 复绿（b370 教训：还原后刷新 mtime 再跑）。

## 五、提交与终态

- `stepby-vue`（本轮唯一改动仓）：`utils/timeouts.ts` / `utils/request.ts` / `utils/uploadRequest.ts` / `utils/request.upload.test.ts` / `api/blobTimeout.guard.test.ts`。
- `stepby-axum`：无改动（后端 `common_max_size` 10MB 上限与 body limit 本就自洽）。
- 行尾纪律 / 悬挂审计 / 文档门禁：见终态复核。
