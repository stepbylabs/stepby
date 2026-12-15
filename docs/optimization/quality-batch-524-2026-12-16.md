# 质量批次 b524 — HTTP(S) URL 语法统一、SSO/Settings 入口校验、WebAuthn origin 规范化、i18n panic 恢复与错误码误判

- 日期：2026-12-16
- 起点：根 `c504d6b0` / 前端 `5e61ae7b` / 后端 `37a67c7f`（三仓 clean）
- 性质：URL 语法校验多处手写且口径不一；SSO 客户端与 Settings 入口放行无法解析目标；WebAuthn origin 未规范化导致浏览器口径失配；`with_locale_sync` 在 panic 展开时不清 thread-local；数据库错误码子串匹配误判普通错误

## 1. 扫描取证

本轮从后端 `common`、`config`、`service` 与前端 `utils`/`composables` 做候选扫描，复核既有守卫与测试，聚焦配置/协议入口的 URL 合法性、线程上下文清理与异常归类：

| 扫描面 | 结果 | 判定 |
| ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `common/webhook.rs::url_is_http` | 手工切 `://` 后只判 authority 非空，未交给 `url::Url` 解析；`http://@/hook`、`http://:9000/hook`、`http://host:abc`、`http://host:99999`、`http://[::1` 均被放行，配置保存成功但投递期网关守卫失败 | 确认真实缺陷；同时是 `clippy::manual_contains` 唯一既有 warning 所在 |
| `service/sso_service.rs` 三个 URL 校验函数 | `validate_redirect_uris` / `validate_logo_uri` / `validate_sector_identifier` 只判 `http(s)://` 前缀；`https://`、`https:///cb`、带空格 host、带 fragment、非法端口均被接受 | 确认真实缺陷（RFC 6749 禁止 redirect_uri fragment；非法目标写入客户端后授权恒失败） |
| `config/settings.rs` SSO issuer 与 WebAuthn | `SSO_ISSUER` 本地例外用 `starts_with("http://localhost")` / `starts_with("http://127.0.0.1")`，域名前缀可绕过 HTTPS；WebAuthn origin 只判 `Url::parse().is_ok()` 且保留原串，`:443` 或尾斜杠与浏览器发送值永久失配 | 确认真实缺陷（校验绕过与功能恒失败） |
| `common/i18n.rs::with_locale_sync` | thread-local locale 在 `f()` 返回后才清空；panic 展开时跳过清理，线程回池污染后续请求；嵌套调用会把外层 locale 清成 `None` | 确认真实缺陷（线程池上下文泄漏） |
| `common/db_error.rs` 约束错误判定 | `is_unique_violation` 用裸 `contains("1062")`，`Unknown column 'tag1062'` 等普通错误会被误判为唯一冲突并把 500 回落成 400；外键判定同样裸匹配 `1451`/`1452` | 确认真实缺陷（错误归类掩盖真实故障，与模块自述的失败安全口径不符） |
| `service/sys_oauth_service.rs` provider URL 校验 | 另有一份手写前缀 + `Url::parse` 判据，与 `url_check` 口径重复且协议名大小写敏感、不拒端口 0 与控制字符 | 同类缺口，一并收口到共享判据 |
| 前端 `paging` / `fieldLimits` / `patUtils` / `phone` / `slugFilename` / `timeouts` / `websocket` / `apiCache` / `oauth` / `webauthn` / `redirect` / `errorCode` 等候选 | 多数已有测试与守卫锁定既有语义，本轮未确认同等级确定缺陷 | 前端本轮零改动 |

## 2. 缺陷取证

- WebHook 出站目标：旧实现只判断 `split_once("://")` 后文本非空且协议前缀匹配，不验证 host、端口数字范围、IPv6 方括号闭合与整体可解析性。配置入口保存后，投递期 `reqwest` 构建或网关守卫才失败，表现为“配置成功、投递恒失败”。
- SSO 客户端：`validate_redirect_uris` 接受 `https:///cb`（WHATWG 会把第三段当 host，某些客户端按非法 URL 处理）与带 `#fragment` 的回调；`validate_logo_uri` 前缀判据大小写敏感且二次解析；`validate_sector_identifier` 只认小写 `https://` 前缀，`https://`、空格 host、非法端口都会入库。
- Settings SSO issuer：`http://localhost.evil.com` 与 `http://127.0.0.1.attacker.test` 均命中 `starts_with` 本地例外，攻击者可在仅允许本地开发 HTTP 的部署里配置明文 issuer；同时 query/fragment/凭据未拒绝。
- WebAuthn：`WebauthnConfig::resolved` 直接把配置串作为 `ResolvedWebauthn.origin`。配置 `https://example.com:443/` 时，浏览器 `clientDataJSON.origin` 为 `https://example.com`，字符串比较恒失败；带路径/查询/凭据的 origin 也被误接受。`rp_id` 只拒 `/`、`:`、字面空格，反斜杠、`@`、换行等控制字符可透过。
- i18n：`with_locale_sync` 在调用前 `replace`，调用后 `store(None)`；若闭包 panic（`spawn_blocking` 捕获后线程回池），locale 残留；嵌套调用返回后外层 locale 丢失。需要 RAII 守卫在任意退出路径恢复进入前的值。
- 错误码：MySQL 驱动错误文本可能被截断或经上游包装；直接用 `contains("1062")`/`contains("1451")`/`contains("1452")` 会把列名、数据值或语法错误里的数字当成错误码。应只认带上下文的码形态（`error 1062`、`code: 1062`、`: 1062 (`、`errno 1062` 等），并保留 `unique`/`duplicate`/`foreign key` 的文本标记。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| -------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 新增 `common/url_check.rs` 作为 HTTP(S) 语法单一事实源 | `parse_http_url` 先拒绝任意空白/控制字符，再要求显式 `http(s)://<authority>` 形态（拒绝 `http:///path`、`http:example.com`），随后 `url::Url` 解析、协议白名单、host 非空、端口非 0；派生 `is_http_url` / `is_https_url` / `is_http_url_without_fragment` / `normalized_origin` | **采用**：所有入口共享同一判据，修复 WebHook、SSO、Settings、SysOAuth 四处缺口；单测锁定可解析性与 WHATWG 静默归一陷阱 |
| B. 在每个调用点各自补 `Url::parse` 与字段检查 | 各写一份前缀、host、端口判断 | 不采用：调用点跨 `common`、`config`、`service`，重复形状容易漂移，且已出现 `sys_oauth_service` 第二套判据 |
| C. 只依赖 `url::Url::parse` 不做显式 authority 与空白预检 | 接受 WHATWG 归一结果 | 不采用：`http:///path` 会被归一为 host=path、`http://exa\nmple.com` 会吞换行，配置入口不应把畸形输入静默改写为另一目标 |
| D. SSO 三个字段分别改用共享判据 | redirect_uri 用 `is_http_url_without_fragment`，logo_uri 用 `is_http_url`，sector_identifier_uri 用 `is_https_url` | **采用**：redirect_uri 按 RFC 6749 §3.1.2 禁止 fragment；logo_uri 允许 http/https 且协议名大小写不敏感；sector 强制 https |
| E. Settings 的 SSO issuer 改为解析后按 host 精确匹配 | 拒绝 query/fragment/凭据；https 放行；http 仅 host 精确为 `localhost` 或 `127.0.0.1` | **采用**：堵住 `localhost.evil.com` 等前缀绕过，同时保留本地开发例外 |
| F. WebAuthn origin 输出浏览器同口径序列化 | 拒绝凭据/非根路径/query/fragment，输出 `origin().ascii_serialization()`；`rp_id` 拒绝任意空白/控制符以及 `/`、`\`、`:`、`@` | **采用**：`https://example.com:443/` 与浏览器 `https://example.com` 恢复一致，Passkey 不再配置“看着合法、恒失败” |
| G. `with_locale_sync` 用 RAII 守卫恢复前值 | `SyncLocaleGuard(Option<String>)` 在 `Drop` 恢复进入前 locale；`with_locale_sync` 用 `replace` 保存并持有守卫 | **采用**：正常返回、panic 展开、嵌套调用三条路径都恢复外层值，覆盖 `spawn_blocking` 线程回池场景 |
| H. 错误码改为带上下文锚点匹配 | `has_mysql_error_code` 只认 `error 1062`、`code 1062`、`code: 1062`、`errno 1062`、`: 1062 (`、`(1062,`；外键码 1451/1452 同规则 | **采用**：保留截断文本下仍可识别的能力，同时不误伤列名/数据值/语法错误里的数字子串 |

## 4. 落地

### F1 后端 `common/url_check.rs` 与 WebHook / SysOAuth 入口收口

- 新增 `common/url_check.rs`：`has_explicit_authority` 要求显式 `http(s)://<非空且不以 /? # 开头>`；`parse_http_url` 拒绝空白/控制字符、协议白名单、host 非空、端口非 0；派生 `is_http_url`、`is_https_url`、`is_http_url_without_fragment`、`normalized_origin`。`common/mod.rs` 注册模块。
- `common/webhook.rs::url_is_http` 委托 `url_check::is_http_url`，同时消除 `clippy::manual_contains` warning；测试补齐 `http://@/hook`、`http://:9000/hook`、`http://host:abc`、`http://host:99999`、`http://host:0`、`http://[::1`、换行与 `http:///path` 等拒绝样本。
- `service/sys_oauth_service.rs` provider URL 校验改走 `url_check::is_http_url`，删除第二份手写判据。
- `common/fuzz_invariants.rs` 不变量参考判据同步升级为“显式 authority + 完整 `url::Url` 语法 + host 非空 + 端口非 0 + 无空白控制符”，3000 随机样本通过。

### F2 后端 `service/sso_service.rs` 客户端 URL 字段校验

- `validate_redirect_uris` 改用 `is_http_url_without_fragment`：`https://`、`https:///cb`、空格 host、非法端口、fragment 与 `http://@/cb` 全部拒绝；大写协议名接受。
- `validate_logo_uri` 改用 `is_http_url`，覆盖 `HTTPS://` 合法、`https://` 与超长、`javascript:`/`data:`/`ftp:` 拒绝。
- `validate_sector_identifier` 改用 `is_https_url`，补齐 `https://`、`https:///sector`、空格 host、非法端口、换行与大写 HTTPS 接受样本。
- 单测扩展 `validate_redirect_uris_rules`、`sector_identifier_validation`，新增 `logo_uri_validation`。

### F3 后端 `config/settings.rs` SSO issuer 与 WebAuthn

- 新增 `is_valid_sso_issuer`：`parse_http_url` 后可解析、拒绝凭据/query/fragment；https 放行，http 仅 host 精确等于 `localhost` 或 `127.0.0.1`；`Settings::validate` 改调用此函数并补充错误说明。
- `is_valid_rp_id` 拒绝任意空白/控制字符以及 `/`、`\`、`:`、`@`；`is_valid_webauthn_origin` 改为返回 `Option<String>` 并委托 `normalized_origin`；`WebauthnConfig::resolved` 使用规范化 origin。
- 新增 `url_policy_tests`：覆盖 issuer 合法/绕过样本、origin 规范化与非法路径/查询/凭据、rp_id 合法与非法字符。

### F4 后端 `common/i18n.rs` locale 守卫

- 新增 `SyncLocaleGuard`：进入 `with_locale_sync` 时 `replace` 当前 locale 并保存前值，守卫 `Drop` 恢复前值；正常返回、panic 展开、嵌套调用均恢复外层 locale。
- 新增 `with_locale_sync_restores_previous_locale_when_nested` 与 `with_locale_sync_restores_previous_locale_on_panic` 两个单测。

### F5 后端 `common/db_error.rs` 错误码上下文锚定与判据

- 新增 `has_mysql_error_code(text, code)`，唯一冲突只认 `unique`/`duplicate` 或带上下文锚点的 `1062`；外键冲突只认 `foreign key`/`constraint failed: foreign` 或带锚点的 `1451`/`1452`。
- 测试补齐普通错误反证（`Unknown column 'tag1062'`、`syntax error near 1062`、`value 10620 out of range`、`col1451` 等）与截断上下文正证（`error 1062 (23000)`、`: 1062 (`、`code: 1062` 等），新增 `foreign_key_codes_require_context`。

### F6 判据与验证口径

- 后端 9 组变化面与直接调用方定向过滤共 **132 tests passed**（url_check 5、db_error 4、webhook 2、fuzz_invariants 4、sso_service 29、settings 41、settings::url_policy 3、i18n 26、sys_oauth_service 18）；`cargo fmt -- --check`、`cargo check --lib`、`cargo clippy --lib` 均 PASS，无 warning/error。
- 本轮未改前端；整仓全量测试按“每十轮一次”约定本轮未跑，仅覆盖变化与直接影响面。

## 5. 验证

| 命令 | 结果 |
| --------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo check --lib` | PASS；0 warning / 0 error |
| 后端 `cargo clippy --lib` | PASS；0 warning / 0 error（原 `webhook.rs` 的 `manual_contains` warning 已消除） |
| 后端 `cargo test --lib common::url_check::tests` | **5 tests passed** |
| 后端 `cargo test --lib common::db_error` | **4 tests passed**（含错误码上下文反证与正证） |
| 后端 `cargo test --lib common::webhook::tests` | **2 tests passed** |
| 后端 `cargo test --lib common::fuzz_invariants` | **4 tests passed**（3000 随机样本 URL 不变量） |
| 后端 `cargo test --lib service::sso_service::tests` | **29 tests passed** |
| 后端 `cargo test --lib config::settings::tests` | **41 tests passed** |
| 后端 `cargo test --lib config::settings::url_policy_tests` | **3 tests passed** |
| 后端 `cargo test --lib common::i18n::tests` | **26 tests passed** |
| 后端 `cargo test --lib service::sys_oauth_service` | **18 tests passed** |
| 后端测试日志 `_b524_*.log` | 未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | ---------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| URL 前缀/手写解析 | `starts_with("http://")`、`starts_with("https://")`、`starts_with("http://localhost`、`split("://")` | `webhook`、`sso_service`、`settings`、`sys_oauth_service` 四处已全部收口到 `url_check`；`sys_web_hook_service::validate_target_url` 走 `ssrf::validate_url` 静态层，未重复前缀判据；`im_robot_provider` 用 `Url::parse` 且另有配置入口校验，未发现同等级缺陷 |
| WebAuthn origin / rp_id | `is_valid_webauthn_origin`、`is_valid_rp_id`、`ResolvedWebauthn` | `resolved` 是唯一生产构造点，输出已规范化；`registrable_domain_of_origin` 接收的是规范化 origin，不会受尾斜杠影响 |
| 线程上下文清理 | `with_locale_sync`、`LOCALE` thread-local | `i18n.rs` 内所有 locale 读写入口均经同一 thread-local；新增 RAII 守卫覆盖正常/panic/嵌套三条退出路径 |
| 数据库约束错误归类 | `is_unique_violation`、`text_is_unique_violation`、`is_foreign_key_violation` | 两个唯一冲突入口共用 `text_is_unique_violation` 与 `has_mysql_error_code`；外键入口同规则；无第三份错误码子串实现 |
| 前端候选复核 | `paging`、`fieldLimits`、`patUtils`、`phone`、`slugFilename`、`timeouts`、`websocket`、`apiCache`、`oauth`、`webauthn`、`redirect`、`errorCode` | 均有既有测试或守卫锁定语义，本轮未确认确定缺陷；前端零改动，无 lint-staged 备份与构建变化 |

## 7. 已知边界

- `is_http_url` 拒绝 `http:///path` 与 `http:example.com` 这类 WHATWG 可静默归一的写法；若存量配置依赖该畸形形态，保存校验会给出明确错误并要求补全 `://host`。
- SSO redirect_uri 禁止 fragment 是 RFC 6749 §3.1.2 的要求；历史数据若带 fragment，保存/校验时会被拒绝，需要先修正配置。
- `normalized_origin` 只接受无路径（根路径 `/` 等价）的 http(s) origin；带子路径的反向代理部署应配置独立子域或根路径。
- WebAuthn origin 规范化仅做浏览器同口径序列化，不改变 `rp_id` 注册域启发式规则。
- 错误码锚定仅覆盖常见驱动文本形态（`error N`、`code: N`、`errno N`、`: N (`、`(N,`）；若未来引入非文本结构化错误源，应优先使用结构化错误码。
- 按约定本轮不跑全量测试套件；前端无改动，未重复执行前端构建与性能预算。

## 8. 提交、悬挂提交与 graphify

- 后端提交：`48198c9b0ddf542db315891ab880c390c70cdcf9` `fix(backend,b524): unify HTTP(S) URL checks, harden settings and fix locale/db error handling`（9 文件，+588/−85，新增 `url_check.rs`）；后端树 `86d21f1e27235cc0b6fa8e1130d742579e4db995`。
- 前端提交：本轮前端零改动，沿用起点 `5e61ae7b96e49d553dbb5334b44f65586cc8dca5`，未触发 lint-staged 备份，无新增悬挂。
- 文档门禁：写文档后执行 `python scripts\run-gates.py --only doc` **7 把全 PASS**，docgate 56.8s、dupdoc 0.7s、docdeltasynth 7.4s、docdelta 0.6s、metricsdoc 0.6s、docnumsynth 1.7s、docnum 0.2s，共 68s，docgate 输出无 warning；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段后复跑仍全绿。
- 根仓文档首次提交：`726ddabc281a1954cdc4dbf2dceee861f255fb31` `fix(b524): unify URL validation and document batch`（本台账 + `CHANGELOG.md` + 后端子模块指针 `48198c9b`，3 文件 +153/−1，树 `b2aebada6cedd615fbe65ceb6500978b371bd92a`）；本段实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **22/2715** 个扫描文件（AST 缓存 0/57），重建 **44945 nodes / 94296 edges / 1664 communities**（b523 为 44901 / 94294 / 1705）；428 个已保存标签，229 个社区按 hub 重命名；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **49,926,741 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：`python scripts\dangling_audit.py` 在提交后复核，输出根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**；归档引用 `refs/archive/lint-staged-backups` 逐枚覆盖 archived 段登记的 **345 枚**；baseline 已存在且无新增不可达提交，无需 `--update-baseline`，审计绿灯。

## 9. 文件清单

- 新增：`stepby-axum/src/common/url_check.rs`
- 修改：`stepby-axum/src/common/mod.rs`
- 修改：`stepby-axum/src/common/webhook.rs`
- 修改：`stepby-axum/src/common/fuzz_invariants.rs`
- 修改：`stepby-axum/src/service/sso_service.rs`
- 修改：`stepby-axum/src/service/sys_oauth_service.rs`
- 修改：`stepby-axum/src/config/settings.rs`
- 修改：`stepby-axum/src/common/i18n.rs`
- 修改：`stepby-axum/src/common/db_error.rs`
- 新增：`docs/optimization/quality-batch-524-2026-12-16.md`
- 修改：`CHANGELOG.md`