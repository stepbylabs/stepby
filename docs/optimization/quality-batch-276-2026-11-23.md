# 质量批次 b276（2026-11-23）

- **轮次**：第 49 轮·变化面轮（全量断面 b267；全量触发点 b280/第 50 轮）
- **扫描方式**：三路并行深审（Explore×3，very thorough），本轮轮换新方向 AB–AD：
  AB 前端状态管理/观察器清理/i18n 深度/错误边界；AC 后端可观测性/资源清理/出站边界；
  AD 运维脚本/部署配置/CI workflow。前序已审族不再扫描。
- **前置**：起点三仓干净（b275 终态）、悬挂 22 枚无新增、基线门禁 EXIT=0。

## 1. 落地项

### 运维与部署（根仓）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| AD-1 | `stepby-vue/nginx.conf` 与 `deploy/helm/stepby/templates/configmap-nginx.yaml` 两份反代配置的 `/prod-api/` 块都**没有** `client_max_body_size`（nginx 默认 1m），而后端 `DEFAULT_BODY_LIMIT_BYTES=10MB`、分片单片也按 10m 设计、`deployment.md` 更是明写 10m ⇒ 走标准反代的生产部署上传/分片必 413（真实受害者）。既有 nginx 门禁只比对"源 vs 渲染"一致性，两份都缺也判一致（假绿） | 两份配置补 `client_max_body_size 10m`；门禁 `helm_nginx_conf_render_check.py` 新增判据③——从后端源码解析 `DEFAULT_BODY_LIMIT_BYTES` 作单一事实源，要求两份配置的 `/prod-api/` 块必须有该指令且值相等；新增 `--selftest`（正/反/对照三向 + 真树两份配置，不依赖 docker）；`run-gates.py` 补 `nginxsynth` 常驻载体 | 中 |

### 后端（stepby-axum）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| AC-1 | `sys_http_debug_service` 用 `response.bytes().await` 一次性把整个响应体读进内存，`MAX_BODY_BYTES=1MB` 只在 `decode_body` 里做"读完再截断"——模块头承诺的"避免资源耗尽"未兑现，大响应体可打爆进程 | 出站响应体读取提升为共享工具 `common::outbound_error_body::read_capped_bytes(resp, cap)`（chunk 流式读，前 cap 字节进内存、超出只累计真实长度）；http_debug 复用它，`decode_body_with_total` 截断提示报真实大小 | 中低 |
| AC-1b（同类连带） | `sys_web_hook_service` 的 `r.text().await` + `truncate_utf8(8KiB)` 与 AC-1 完全同形态——8KiB 存库上限是"读完再截"的假防，webhook URL 由用户配置 | 同样改走 `read_capped_bytes(r, MAX_STORED_RESPONSE_BYTES)`；新增形状锁 `success_body_readers_use_streaming_cap` 钉死两个文件不得回退裸读 | 中低 |

## 2. 同类横向检索（四维度铁律）

- **AD-1 族**（nginx 配置副本）：全仓 nginx 配置命中——`stepby-vue/nginx.conf`（源）、`deploy/helm/.../configmap-nginx.yaml`（ Helm 渲染源）、`.release-build/stepby-vue/nginx.conf`（gitignore 的构建临时产物，下次构建重复制、不入库，非受控副本）、`stepby-axum/docs/deployment.md`（文档，已有 10m）；`deploy/docker-compose.prod.yml` 直接用 `stepby-vue/nginx.conf` 自动继承。受控的两份都已修复。
- **AC-1 族**（出站响应体"读完再截"）：扫全部 `.bytes()/.text().await` 生产点并逐点判定——`sso_handler.rs:685`（logo 代理，bytes 后有 `MAX_LOGO_BYTES` 检查、OIDC 配置可信 URL）、`sys_oauth_service.rs:1067`（token 端点，配置 URL 且响应体为小 JSON）、`storage/s3.rs:437`（对象下载，有意返回完整对象）、`common/upload_scan.rs:135`（扫描端点，配置 URL）均非"用户可控 URL + 大响应体打爆"的同受害者形态，判有意设计；`web_hook:1393` 与 http_debug 同为"展示/存库上限 + 用户配 URL"，判同类并连带修复。`read_capped_bytes` 置于 `outbound_error_body`（已是出站响应体读取单一事实源模块），既有 `read_error_body` 也改为复用它，不新增第二份流式读取实现。
- **判据自身**：新增 `--selftest` 触发 run-gates 的"合成载体"纪律（写了自检必须有常驻载体），补 `nginxsynth` 条目消除 FATAL，并验证 nginxsynth/nginx 双门禁 PASS。

## 3. 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁全集 | `run-gates.py --only vitest/vuetsc/eslint/docnum/dialect/pgscan/pcdisc/dangaudit/rusthyg/cfgstruct/linkaudit/tenant/cfgparity/eolcheck/cicheckout/nginx/nginxsynth` | **全 PASS**（详见 §5 终值） |
| nginx 本体 + selftest | `helm_nginx_conf_render_check.py` / `--selftest` | 判据①②③全过、nginx -t 通过；selftest 三向 + 真树两份配置 PASS |
| 出站体读取 | `cargo test --lib common::outbound_error_body::tests` | **9 passed**（含新增形状锁 + 活体 2MiB 响应体） |
| http_debug | `cargo test --lib service::sys_http_debug_service::tests` | **8 passed**（含流式 cap 活体 + 真实大小断言） |
| webhook | `cargo test --lib service::sys_web_hook_service::tests` | **22 passed** |
| 静态 | `cargo fmt --check` / `cargo clippy --workspace --all-targets -D warnings` | **PASS / PASS** |

> b276 会话内曾修复 4 个 vitest 守卫假红（见 b275）——本轮起点已含该修复，全量 vitest 门禁通过。

## 4. 悬挂提交

- 起点审计 22 枚（b275 已登记，无新增）。提交过程若产生 lint-staged WIP，按树哈希尺逐枚核实并在台账回填，终点零新增。

## 5. 提交

- 提交序：axum、vue、根仓（含 gitlink）、悬挂基线尾随（详见 git log 与工作树终态）。
- 三仓 tracked 干净、无残留临时文件。
