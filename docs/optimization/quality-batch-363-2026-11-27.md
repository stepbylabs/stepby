# b363 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面测试轮。
> 本轮从「跨域部署的两份清单」立项：CORS 的 `allow_headers` / `expose_headers` 与前端代码
> 是各自演进的字面量，同源部署完全无感，跨域部署要么整链失败、要么静默降级。

## 一、立项与取证

| 编号 | 缺陷 | 取证（回码） | 影响 |
| --- | --- | --- | --- |
| B363-1 | 预检未放行前端**每个请求**都带的 `X-Request-Id`（及录制采集的 `X-Record-Into`） | `router/mod.rs:598`（旧）`allow_headers` 只有 authorization/content-type/accept/idempotency-key；前端 `utils/request.ts:307` 无条件注入 X-Request-Id、`opRecordingCapture.ts:222` 注入 X-Record-Into | 二者都不在 CORS-safelisted 请求头里 ⇒ 预检拒绝 ⇒ **跨域部署下所有 API 调用被浏览器拦下**（同源无感） |
| B363-2 | 未 `expose_headers`：前端读的 4 个自定义响应头在跨域下不可见 | 旧 `build_cors_layer` 无 `expose_headers`；前端读 `x-export-truncated`（`request.ts:399`、`plugins/download.ts:108`、`aiHistory:197`）、`download-filename`（`download.ts:102`）、`retry-after`（`retryAfter.ts`）、`x-request-id`（`traceId.ts:25`） | 跨域下：导出截断提示**静默消失**（用户以为拿到全量）、下载名回退通用名、429 倒计时丢失、报障追踪号读不到——全是"看起来正常"的降级 |

**严重度排序理由**：B363-1 是硬失败（请求发不出去），B363-2 是软失败（功能静默降级），
后者更难发现，故两条都必须钉住。

## 二、逐项落地（`router/mod.rs: build_cors_layer`）

- `allow_headers` 增加 `x-request-id`、`x-record-into`（`router/mod.rs:598` 起，新增两行在 609-610），
  并注明 `accept-language` 属 CORS-safelisted 请求头、无需列入（避免下一个人"补全"时误加）。
- 新增 `expose_headers`：`x-request-id` / `x-export-truncated` / `download-filename` /
  `retry-after`（`router/mod.rs:616-621`），逐条注释对应前端消费点。
- 不做 `allow_headers` 的 `mirror_request` 放宽：固定清单更符合"最小放行"，新增头必须显式登记。

## 三、同类横向检索（铁律 3，逐维）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | 浏览器**发送**的自定义头 | `X-Request-Id`、`X-Record-Into`、`Idempotency-Key`（已在册）、`Accept-Language`（safelisted） | 缺的两个已补；无第三个（`X-Tenant-Code` 由反代注入，不经浏览器） |
| 同一判据 | 浏览器**读取**的响应头 | `x-request-id` / `x-export-truncated` / `download-filename` / `retry-after`；`content-type` 属 safelisted | 四个全 expose；无第五个（`content-disposition` 前端不读，走 `download-filename`） |
| 同一入口 | `build_cors_layer` | 全仓唯一 CORS 构造点（`grep CorsLayer` 仅此处 + 导入） | 单点收口，无第二份清单 |
| 共享工具调用方 | 前端请求层 | `request.ts` 拦截器是注入点唯一实现；`blobRequest.ts` 复用同一头常量 | 服务端放行即全链生效 |

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 编译 | `cargo check --lib --tests` | 绿 |
| 格式 | `cargo fmt --check` | 绿 |
| 静态 | `cargo clippy --lib --tests -- -D warnings` | 绿（0 warning） |
| CORS 契约 | `cargo test --lib cors_headers` | 2/0（新增） |

新增用例（`integration_tests/cors_headers.rs`，打完整 app，不是纯函数）：

1. `preflight_allows_every_custom_request_header_the_spa_sends`：OPTIONS 预检带
   `access-control-request-headers: x-request-id,x-record-into`，断言
   `access-control-allow-headers` 覆盖两者 + `idempotency-key`/`authorization`。
2. `responses_expose_every_custom_header_the_spa_reads`：GET `/health`（带 Origin），断言
   `access-control-expose-headers` 覆盖四个头。

**变异实证**：临时删掉 `x-record-into` 的放行行 ⇒ 用例 1 精确判红
（实测回显 `"authorization,content-type,accept,idempotency-key,x-request-id"`，正是修复前形态）；
逐字还原后复绿（未用 `git checkout`）。

## 五、探针与证伪（避免下轮重复立项）

- **配置"假旋钮"扫描**：对 `config/settings.rs` 的 31 个结构体 / 184 个字段做全仓读点统计，
  **零读点字段 0 个** ⇒ 不存在"文档写了、代码不读"的配置项（b355 移除的 timezone 是最后一例）。
- 说明：`[server].cors_origins` 的默认值是 Vite 开发端口（5173），开发态通常经 dev proxy 同源，
  因此这条缺陷在生产分离部署（前端独立域名/CDN + 后端 API 域名）才会暴露——正因如此
  之前的多轮同源回归全绿也不会发现它。

## 六、终态

- 提交：axum 子仓 + 根仓台账/CHANGELOG。
- 悬挂审计：提交后 `python scripts/dangling_audit.py` 复核。
