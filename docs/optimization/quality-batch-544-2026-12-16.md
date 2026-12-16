# 质量批次 b544 — 出站 HTTP 响应体流式硬上限与 tar.gz 解压炸弹防护

- 日期：2026-12-16
- 起点：根 `accd6656626cc339aa2838cb467b14db8a366db7` / 后端 `2317e51cc585d900f644387c98a7171af5f143a9` / 前端 `0cd9b6e7f1970276630418976d1b0c5147b6297c`（三仓 clean，b543 终态）
- 性质：多处出站 HTTP 响应体仍用 `.bytes()`/`.text()` 整段读入内存，远端或异常镜像返回超大响应即可撑爆进程；IP 库 tar.gz 解压同样无上限且在 Tokio worker 上同步执行，存在解压炸弹 OOM 与阻塞风险。P1 安全/可靠性

## 1. 扫描取证

本轮继续扫描后端出站 HTTP 链路、存储后端与归档/解压辅助函数，并复核已有响应体上限实现：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/ip_location_service.rs::download_from_p3terx` / `download_from_maxmind` | 两处下载均直接 `response.bytes().await` 整段读入，无任何体积上限；P3TERX 与 MaxMind 镜像/上游异常时可耗尽内存 | 确认真实缺陷（P1 可靠性/安全） |
| `service/ip_location_service.rs::extract_mmdb_from_tar_gz` | 对 `.mmdb` 条目 `entry.read_to_end(&mut buffer)` 无上限，tar.gz 解压炸弹可无限膨胀；同时解压同步执行在 async 函数中，大归档会阻塞 Tokio worker | 确认真实缺陷（P1 安全/可靠性） |
| `handler/sso_handler.rs::client_logo` | 先 `resp.bytes().await` 把完整响应体读入内存，再判断 `b.len() <= MAX_LOGO_BYTES`（256 KiB）；超大响应在检查前已完整进入内存 | 确认真实缺陷（P2 安全/可靠性） |
| `service/sys_oauth_service.rs::exchange_token` | token 响应 `resp.bytes().await` 无上限；非 2xx 分支还把整段响应体原样写日志，可能撑爆日志 | 确认真实缺陷（P2 可靠性/安全） |
| `common/upload_scan.rs::scan_bytes` | 成功路径 `resp.text().await` 无上限读取扫描端点响应，随后才解析 JSON；异常扫描端点可返回超大响应撑爆内存 | 确认真实缺陷（P2 可靠性/安全） |
| `storage/s3.rs::list_all` | `ListObjectsV2` 分页响应 `resp.text().await` 无上限读取 XML；异常 S3 兼容端点/代理可返回超大响应 | 确认真实缺陷（P2 可靠性/安全） |
| 既有已加固面（`common/outbound_error_body.rs`、`service/sys_http_debug_service.rs`、`service/sys_web_hook_service.rs`） | 非 2xx 响应已走 `read_error_body` 截断遮蔽；HTTP 调试/webhook 已用 `read_capped_bytes` 流式 cap，并有形状锁 `success_body_readers_use_streaming_cap` | 复用既有约定，不重复改造 |
| `storage/s3.rs::read` 对象下载 | `.bytes().await` 是上传后对象的业务文件内容读取，属预期文件传输；上传大小限制在入站链路约束 | 不在本批改动面，记录为已知边界 |

## 2. 缺陷取证

- IP 库下载：`download_from_p3terx` 与 `download_from_maxmind` 的 `reqwest::Response::bytes()` 会按响应体实际大小持续分配内存，没有上限。当前 `IP_DOWNLOAD_TIMEOUT_SECS=300` 只约束耗时，不约束吞吐：慢速或高带宽镜像可在这段时间内传输数百 MiB 乃至 GiB；`extract_mmdb_from_tar_gz` 的 `entry.read_to_end` 更可把压缩炸弹放大成任意大小。另 `update_now` 在 async 上下文中直接调用 `extract_mmdb_from_tar_gz`，CPU/IO 密集解压会占住执行器线程。
- 同意页 logo 代理：`MAX_LOGO_BYTES` 常量与 `b.len() <= MAX_LOGO_BYTES` 判据看起来有上限，但判据位于 `resp.bytes().await` 之后，属于典型的“读完再截”假防；免鉴权端点被配置大图或恶意地址时可先吃满内存再返回 404。
- OAuth token 交换：令牌端点响应正常仅数 KiB，但当前 `resp.bytes().await` 无上限，且 `!status.is_success()` 分支 `tracing::error!(..., String::from_utf8_lossy(&bytes))` 把整段响应写入日志，兼具内存与日志双放大面。
- 上传扫描：`scan_bytes` 成功路径 `resp.text().await` 无上限，`parse_verdict` 只需解析一个 `clean` 布尔字段，异常或失陷的扫描端点可返回超大 JSON/文本；非 2xx 已有 `read_error_body`，成功路径与失败路径不对称。
- S3 列表：`list_all` 每次分页读取 `ListObjectsV2` 的 XML，`resp.text().await` 无上限；单页最多 1000 条对象，正常 XML 仅数百 KiB，异常代理或兼容实现可返回大响应。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 各调用点保留 `.bytes()/.text()` 后再判断长度 | 把 `len() <= MAX` 检查移到读取后或加常量 | 不采用：超大响应在判断前已整段进内存，无法防 OOM |
| B. 各调用点分别手写 `content_length()` + `chunk()` 循环 | 每处复制一份限长读取逻辑 | 不采用：重复代码多、上限/错误语义易漂移，后续出站点再次漏写 |
| C. 新增公共 `common::http_body_limit::read_response_limited`（采用） | 统一实现：先看 `Content-Length` 预检，再逐 chunk 累加；`append_chunk_limited` 用 `checked_add` 防溢出，超限立即中止且不污染缓冲区；区分 `TooLarge` 与 `Read` 两档错误 | **采用**：全后端出站响应体限长单一事实源，流式读取，支持 chunked/伪造小 Content-Length 场景，配 4 条单测含本机临时 HTTP 服务验证 |
| D. 仅依赖 `Content-Length` 预检（不采用） | 只检查响应头声明长度 | 不采用：chunked 响应或伪造小 `Content-Length` 可绕过，必须逐 chunk 累加兜底 |
| E. IP 库归档仅限制单条目（不采用） | 只给 `.mmdb` 条目 `take(max+1)` | 不采用：归档中可塞入海量无关条目或超长 prefix 消耗解压 CPU/IO，需同时限制整个解压流总量 |
| F. IP 库双上限 + 非文件条目跳过 + `spawn_blocking`（采用） | `GzDecoder.take(max_total)` 限制总解压量，`.mmdb` 条目 `take(max+1)` 限制条目体量，跳过非普通文件、拒绝空条目；下载与解压分别设 256 MiB / 128 MiB / 512 MiB 硬上限；解压放入 blocking 线程池 | **采用**：在流式下载与流式解压两层拦截炸弹，避免阻塞 Tokio worker；正常 GeoLite2-City 数据（约 70 MiB）远低于上限 |
| G. 为每个出站端点分别设置上限（采用） | logo 256 KiB、扫描响应 256 KiB、OAuth token 1 MiB、S3 列表单页 8 MiB、IP 库下载 256 MiB | **采用**：按业务响应正常体量留足余量，超限走各自既有失败通道（404 / Unavailable / token_exchange_failed / s3_list_failed / 更新失败），保持调用方契约 |

## 4. 落地

### F1 公共出站响应体有界读取（`common/http_body_limit.rs`、`common/mod.rs`）

- 新增 `common/http_body_limit.rs`：
  - `BodyLimitError::{TooLarge { limit, declared }, Read(String)}`，实现 `Display` 与 `std::error::Error`，错误文案明确区分响应头声明超限与流式累加超限。
  - `append_chunk_limited(buf, chunk, limit)`：追加前使用 `checked_add` 防长度溢出；超过上限时不修改缓冲区并返回 `TooLarge`。
  - `read_response_limited(resp, limit)`：先检查 `resp.content_length()` 是否超限，再循环 `resp.chunk().await` 流式追加，超限立即终止；不整段预读。
- 在 `common/mod.rs` 第一个 `#[cfg(test)]` 之前声明 `pub mod http_body_limit;`，保证进入生产采集面；`common::prod_scan::selftests::first_attribute_wins_limitation_is_pinned` 通过。
- 新增 4 条单测：恰好上限允许、拒绝后缓冲区不被污染、零上限仅允许空 chunk；本机一次性 HTTP 服务验证恰好上限读取、`Content-Length` 预检超限、无 `Content-Length` 流式超限。

### F2 IP 库下载与 tar.gz 解压硬上限（`service/ip_location_service.rs`）

- 新增公开常量 `IP_DB_DOWNLOAD_MAX_BYTES = 256 MiB`、`MAX_MMDB_EXTRACT_BYTES = 128 MiB`、`MAX_TAR_GZ_UNPACKED_BYTES = 512 MiB`。
- `download_from_p3terx` 与 `download_from_maxmind` 的 `response.bytes().await` 均替换为 `read_response_limited(response, IP_DB_DOWNLOAD_MAX_BYTES)`；P3TERX 直接把 `bytes` 移动返回，去掉多余的 `to_vec()` 复制。
- `download_from_maxmind` 解压改为 `tokio::task::spawn_blocking(move || extract_mmdb_from_tar_gz(&bytes)).await`，避免同步解压阻塞异步执行器；保留 `outbound.succeeded()` 在取到响应体之后、解压之前的口径。
- 新增 `extract_mmdb_from_tar_gz_limited(tar_gz_bytes, max_mmdb_bytes, max_total_bytes)`：`GzDecoder::new(...).take(max_total_bytes as u64)` 限制总解压流，`.mmdb` 条目 `entry.take(max + 1)` 限制条目并使超限可判，仅接受普通文件条目（跳过符号链接/目录），空 `.mmdb` 报错；`extract_mmdb_from_tar_gz` 调用默认上限。
- 新增 3 条单测：合法归档解压返回原字节；超限 `.mmdb` 条目被拒且错误点名解压上限；总解压流超限、缺少 `.mmdb`、空 `.mmdb` 均报错。

### F3 其余出站端点流式上限（`handler/sso_handler.rs`、`service/sys_oauth_service.rs`、`common/upload_scan.rs`、`storage/s3.rs`）

- `handler/sso_handler.rs::client_logo`：用 `read_response_limited(resp, MAX_LOGO_BYTES)` 替换 `resp.bytes()` 后再 `len` 判断；超限与读取失败统一记录告警并返回既有 404 `error.sso.logo_unavailable`，不再让超限响应进入内存。
- `service/sys_oauth_service.rs::exchange_token`：新增 `OAUTH_TOKEN_RESPONSE_MAX_BYTES = 1 MiB`，用 `read_response_limited` 读取；读取失败/超限记录日志并映射既有 `error.oauth.token_exchange_failed`；非 2xx 错误日志改用 `outbound_error_body::mask_and_clip` 遮蔽截断，避免整段响应进日志。
- `common/upload_scan.rs::scan_bytes`：新增 `MAX_SCAN_RESPONSE_BYTES = 256 KiB`，成功路径改用 `read_response_limited`，丢失字节转为 `ScanOutcome::Unavailable`（沿用 `fail_closed` 闸门）。
- `storage/s3.rs::list_all`：新增 `S3_LIST_RESPONSE_MAX_BYTES = 8 MiB`，单页 XML 改用 `read_response_limited`，超限/读取失败记录日志并返回既有 `error.storage.s3_list_failed`。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端模块单测 `common::http_body_limit::tests` | 4 passed，0 failed（新增） |
| 后端模块单测 `service::ip_location_service::tests` | 10 passed，0 failed（含新增 3 条） |
| 后端模块单测 `common::upload_scan::tests` | 4 passed，0 failed |
| 后端模块单测 `service::sys_oauth_service::tests` | 18 passed，0 failed |
| 后端模块单测 `storage::s3::tests` | 12 passed，0 failed |
| 后端模块单测 `handler::sso_handler::tests` | 5 passed，0 failed |
| 后端形状锁 `common::prod_scan::selftests::first_attribute_wins_limitation_is_pinned` | 1 passed，0 failed |
| 后端模块单测 `like_escape_tests`（含 `common/mod.rs` 编译与通配转义测试） | 9 passed，0 failed |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端 `cargo clippy --all-targets -- -D warnings` | PASS（EXIT=0） |
| 前端变化面测试 | 本轮无前端改动，未触发前端测试 |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 后端出站响应体整段读取 | 全后端 `.bytes().await` / `.text().await` 字面检索 | 生产代码剩余 `storage/s3.rs:470` 对象下载 `.bytes().await` 属业务文件读取（记录为已知边界）；`handler/upload_chunk_handler.rs` 的 `field.text().await` 是入站 multipart 字段解析，不属出站响应；其余命中均为注释、测试夹具或既有形状锁字符串。出站读取站点已全部改走 `http_body_limit::read_response_limited` |
| 归档/解压读取上限 | 全后端 `read_to_end`、`read_exact`、`GzDecoder`、`ZipArchive` 检索 | 生产代码仅 `ip_location_service.rs` 使用 `GzDecoder` 解压且已加双上限；`utils/dns_txt.rs` 为固定长度报文读取；`monitor_log_handler.rs` 固定 buffer 读取；`common/shutdown.rs` 测试读响应；`integration_tests/tool_gen.rs` 仅测试 zip；其他 `read_exact` 在 im/sms 测试 mock 响应中，均无解压炸弹面 |
| 既有响应体上限实现 | `outbound_error_body`、`read_capped_bytes` 检索 | `sys_http_debug_service.rs` 与 `sys_web_hook_service.rs` 已有流式 cap 且由 `success_body_readers_use_streaming_cap` 形状锁钉住；`outbound_error_body::read_error_body` 负责全部非 2xx 截断读取，本批新增站点继续沿用，未破坏既有形状锁 |
| 前端出站响应处理 | 前端无本轮改动 | 浏览器端响应体由前端运行时托管，不涉及服务端进程内存上限；本轮只加固后端出站链路，前端测试未触发 |

## 7. 已知边界

- `read_response_limited` 的最终内存上界由调用方 `limit` 决定（缓冲区随 chunk 增长，不做超限预分配）；`Content-Length` 只作预检，chunked 或伪造小长度由逐 chunk 累加兜底，超限立即返回错误，不保留已读数据。
- IP 下载上限 256 MiB、单条目 128 MiB、解压流 512 MiB 为当前常量：正常 `GeoLite2-City` 数据约 70 MiB，留有余量；若未来上游数据合法增长超过上限，应调整常量而不是绕过流式限制。非普通文件条目（符号链接/目录）被跳过，空 `.mmdb` 条目被拒。
- `storage/s3.rs::read` 对象下载仍为业务文件传输（非控制面元数据），不纳入本批 8 MiB 列表上限；其入站上传体积由既有上传限制约束。
- 超限错误均走各调用方既有失败通道（logo 404、OAuth token 交换失败、扫描不可用 fail-closed、S3 列表失败、IP 库更新失败），不新增对外错误码；错误文案包含上限字节数以便运维定位。
- 解压仍保留在 `spawn_blocking` 中执行，若恶意归档压缩比极高，受总解压上限 512 MiB 与条目上限 128 MiB 双重截断；`IP_DOWNLOAD_TIMEOUT_SECS` 仍为 300 秒，不改变既有超时预算。

## 8. 提交、悬挂提交与 graphify

- 代码提交已完成：
  - 后端 `affc2470249778cd75d2920aed97b1e5647b0ba9` `fix(backend,b544): cap outbound HTTP bodies and tar.gz extraction`（7 文件 +363/−32，树 `da4f6edc3359ada5a8301d1a227874b6625b3e92`）。
  - 前端本轮无改动，保持 `0cd9b6e7f1970276630418976d1b0c5147b6297c`，未触发前端 pre-commit，无新增 lint-staged 备份。
- 悬挂提交审计：`python scripts\dangling_audit.py` 只读核查根仓 11 枚、后端 5 枚、前端 26 枚合计 42 枚，EXIT=0 无新增；归档引用 `refs/archive/lint-staged-backups` 覆盖 archived 段登记的 358 枚提交，本批无新增悬挂，无需更新 `dangling-audit-baseline.json`。
- graphify 已执行 `graphify update . *> _b544_graphify.log`（EXIT=0）：增量重提取 20/2737 个扫描文件（AST cache 0/52），重建 45481 nodes / 94867 edges / 1676 communities（b543 为 45436 / 94806 / 1665）；保留 413 saved labels，259 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b544_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，152s）**；docgate 137.7s、dupdoc 1.3s、docdeltasynth 9.3s、docdelta 0.6s（采集本轮未提交 2 份 `.md`，新增 130 行）、metricsdoc 0.8s、docnumsynth 1.7s、docnum 0.2s 全部通过。
- 11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）在首次门禁时全部 EXIT=0。
- 根仓首次提交 `cbbb96f95d7f3c6eca76cc144590d7d1c207c76c` `fix(b544): cap outbound HTTP bodies and tar.gz extraction`（3 文件 +130/−1，树 `968caaec0aa931d7308b4412de9659e2a34e86e2`），含本台账、`CHANGELOG.md` 与后端子模块指针。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b544_docgate2.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，199s）**；docgate 185.1s、dupdoc 1.1s、docdeltasynth 9.4s、docdelta 0.9s、metricsdoc 0.9s、docnumsynth 1.7s、docnum 0.3s 全部通过；11 项手工守卫在收尾差异上复跑全部 EXIT=0。收尾文档提交后核对三仓 clean，且根仓 `git ls-tree HEAD stepby-axum stepby-vue` 的 gitlink 与子仓 HEAD 一致。

## 9. 文件清单

- 新增：`stepby-axum/src/common/http_body_limit.rs`
- 修改：`stepby-axum/src/common/mod.rs`
- 修改：`stepby-axum/src/service/ip_location_service.rs`
- 修改：`stepby-axum/src/handler/sso_handler.rs`
- 修改：`stepby-axum/src/service/sys_oauth_service.rs`
- 修改：`stepby-axum/src/common/upload_scan.rs`
- 修改：`stepby-axum/src/storage/s3.rs`
- 新增：`docs/optimization/quality-batch-544-2026-12-16.md`
- 修改：`CHANGELOG.md`