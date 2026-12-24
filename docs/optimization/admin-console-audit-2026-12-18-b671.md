# Stepby 后台管理全链路核查优化方案（2026-12-24 b671）

## 1. 现状取证、方案比较与落地

### 1.1 起点：P3 能力型增强按需立项核查，选定 WebAuthn 多信任入口

推荐顺序中 P1-1（b668）、P1-2（b669）、P2（b659/b667/b660/b665/b666）、P1-3（b670 全量回归）均已收口，本轮进入 **P3 能力型增强**。只读核查 b659/b660/b664/b665 中登记为“按需立项 / 无明确需求前保持可插拔或外部承接”的候选：

| 候选 | 现状证据 | 结论 |
| --- | --- | --- |
| gRPC OTLP 导出 | 现有链路是 OTLP/HTTP（JSON + 手写 protobuf 编码 `otlp_proto.rs`）；`grpc` 被明确拒绝并 fail-closed | 引入 `tonic`/`h2`/`prost` 重依赖，本机离线环境不可行且与既有 HTTP 传输重复；**不选** |
| 云 KMS SDK | `[secrets] provider = env\|file\|vault` 已有文档化的云 CSI / Vault Agent / secret-sync 落盘后走 `file` 等价比路径；非法 provider fail-closed | 真实 SDK 需要外部云凭据且会引入多套云厂商依赖；**不选** |
| 多 rp_id / 多 origin Passkey | `deploy/README.md` 明确“passkey 绑定在单一 rp_id；租户自定义域名需重新绑定；多域需部署多实例/多 rp_id”，是真实功能缺口；依赖 `passkey-server 0.1.4` 的 `start_registration/start_login` 只用传入 `PasskeyConfig.rp_id/rp_name/origin`，状态只存 challenge；`finish_*` 按传入 config 校验 `clientDataJSON.origin` 与 `authData.rpIdHash`，**无需换库**即可在服务层做多信任入口 | **选定：b671 WebAuthn 多信任入口（单实例多 origin + 多 rp_id 成对绑定）** |

### 1.2 方案比较与采用

| 议题 | 方案比较 | 采用与理由 |
| --- | --- | --- |
| 多域 Passkey 的形态 | A 维持单信任锚，要求多实例/多域各自部署（运维成本高，单实例租户域不可用）；B 更换 WebAuthn 库支持多依赖方；C 在现有 `PasskeyConfig` 构造点做**多信任入口列表**：配置增加 `[[webauthn.bindings]]`（每项 origin + rp_id 成对），开始阶段按 `Origin` 头选入口、完成阶段按 `clientDataJSON.origin` 匹配入口构造 config；采用 C | **采用 C**：库不换、依赖不增；旧配置（`bindings` 为空）走原主入口解析，行为与存量逐字节等价；默认关闭态仍是空 bindings = 单入口 |
| 非法 / 歧义绑定配置的失败方向 | A 忽略非法项继续用其余项（fail-open，部分用户被悄悄导向错误 rp_id）；B 仅 WARN 回落主入口（绑错租户域仍表现为可登录但凭据不可用）；C 任一条非法 / 同 origin 不同 rp_id / 超过 32 条 ⇒ `resolved()` 返回 `None`，所有 WebAuthn 端点 503（fail-closed，沿用 `ensure_ready` 既有 503 通道）；采用 C | **采用 C**：信任锚配置是“要么整体可信、要么整体不可用”，与仓内枚举/开关 fail-closed 口径一致；`WEBAUTHN_BINDINGS` 环境变量解析失败同样写入非法占位使 `resolved()` 为 `None`，不回落成假成功 |
| 主入口与 bindings 的优先级 | A 主入口永远从 `cors_origins` 推导并混入 bindings（部署只配 bindings 时被 `cors_origins` 首个来源偷偷带出一个未声明的信任锚）；B 只有主入口 `origin` 与 `rp_id` **都为空且 bindings 非空**时不再推导主入口，只使用 bindings；主入口显式非空则继续作为第一入口；采用 B | **采用 B**：显式配置优先级高于启发式；避免 `cors_origins` 首项（常为 Vite dev 源）在纯 bindings 部署中被当成合法信任锚 |
| 入口匹配时机 | A 只按开始阶段 `Origin` 头写死状态（`passkey-server` 状态只存 challenge，finish 不读该选择，且无 Origin 的隐私浏览器会误判）；B 开始阶段按 `Origin` 头选择（最贴近浏览器要求），完成阶段从**待验签的 `clientDataJSON.origin`** 再匹配入口并用该入口 rp_id 校验 rpIdHash，未命中回落主入口交由库返回 `OriginMismatch`（仍 400）；采用 B | **采用 B**：两阶段独立按真实 origin 选中同一成对 entry；跨入口“origin 取 A、rpIdHash 取 B”被 rpIdHash 校验拒绝（集成测试 C 覆盖）；无 Origin 头/未知 origin 回落主入口后由库按既有 origin 校验拒绝，不新增放行面 |
| 前端是否改动 | A 前端按租户域动态拼装 options；B 前端继续原样透传后端返回的 `publicKey.rp.id` / `allowCredentials`，由 `navigator.credentials` 在当前页面源下消费；采用 B | **采用 B**：`stepby-vue/src/utils/webauthn.ts` 与 `api/webauthn.ts` 已原样透传 `rp.id`，登录页/个人 passkey 页无硬编码 rpId/origin；本轮零前端改动 |

### 1.3 实际落地清单

- `stepby-axum/src/config/settings.rs`：
  - 新增 `WebauthnBinding { origin, rp_id }`（`Deserialize`、字段默认空）与 `WebauthnConfig.bindings: Vec<WebauthnBinding>`（`#[serde(default)]`，默认空）；常量 `WEBAUTHN_MAX_BINDINGS = 32`。
  - `ResolvedWebauthn` 改为 `{ rp_name, state_ttl_secs, entries: Vec<ResolvedWebauthnEntry> }`，新增 `ResolvedWebauthnEntry { rp_id, origin }`、`primary()`、`find_by_origin(origin)`；`ResolvedWebauthn::resolved(server)` 逻辑见 §1.2：主入口显式或 bindings 为空走原路径（含 `cors_origins` 首个来源推导与注册域启发式），主入口两字段都空且 bindings 非空只用 bindings。
  - 新增 `validate_webauthn_entry`：`origin` 经 `common::url_check::normalized_origin` 规范化（`is_valid_webauthn_origin`），`rp_id` 空则按该 origin 推导注册域，否则 trim + 小写；要求 origin host 等于 rp_id 或为其子域（域名子域要求 rp_id 含点、非首尾点、无 `..`；IP/localhost 必须精确相等；拒绝 `"com"` 这类 TLD 后缀）；同 origin 同 rp_id 去重；同 origin 不同 rp_id / 任一非法 / 超 32 条 ⇒ 整个 `resolved()` 为 `None`。
  - `apply_env_overrides` 新增 `WEBAUTHN_BINDINGS`（JSON 数组 `[{"origin":"...","rp_id":"..."}]`）：空白忽略；解析失败 `tracing::warn!` 并写入非法占位 binding（origin=`invalid:webauthn-bindings-env`）使 `resolved()` 返回 `None`（fail-closed）。
- `stepby-axum/src/config/mod.rs`：导出 `ResolvedWebauthnEntry`、`WebauthnBinding`。
- `stepby-axum/src/initialize/helpers.rs`：`init_webauthn_output` 有有效解析时改打 `entry_count` 与 `trust_anchors = "origin -> rp_id, ..."`（逐条列出），不再只打单一 rp_id/origin。
- `stepby-axum/src/service/webauthn_service.rs`：
  - `passkey_config(&self, r, entry)` 从 `ResolvedWebauthnEntry` 取 `rp_id/origin`。
  - 新增 `CLIENT_DATA_MAX_B64_LEN = 16 * 1024`、`select_entry_for_origin_header(resolved, Option<&str>)`（`Origin` 头经 `normalized_origin` 后精确命中，缺失/空/`null`/未知回落主入口）、`client_data_origin(b64)`（严格无填充 Base64url 解码 + JSON `origin` + `normalized_origin`，失败/超长返回 `None`）、`select_entry_for_client_data(resolved, b64)`（命中 entry，否则回落主入口交由库 `OriginMismatch`）。
  - 4 个端点均按入口构造 config：`register_start(user_id, origin_header)` / `login_start(username, origin_header)` 用 `Origin` 头；`register_finish` / `login_finish` 在 `dto.into_lib()` 前从 `dto.response.client_data_json` 选入口。
  - 来源失配日志补充 `[[webauthn.bindings]]` / `WEBAUTHN_BINDINGS` 排障指向。
- `stepby-axum/src/handler/webauthn_handler.rs`：新增 `origin_header(headers) -> Option<&str>`；`register_start`、`login_start` 增加 `HeaderMap` 参数（置于 `Json` 前，保持 `FromRequestParts` 顺序）并传入 `origin_header(&headers)`。
- `stepby-axum/config/config.toml.example`：`[webauthn]` 新增 `bindings = []` 与多信任入口注释（同 rp 多 origin / 独立 rp_id 两例、整段 fail-closed、主入口都空且 bindings 非空只用 bindings、开始按 Origin 头选 `rp.id`、完成按 `clientDataJSON.origin` 匹配 entry、`WEBAUTHN_BINDINGS` JSON 数组环境变量覆盖）。
- `stepby-axum/src/config/config_schema.rs`：`python scripts/config_parity_scan.py --emit-schema` 重新生成：已知路径 **206 → 207 条**（新增 `webauthn.bindings`），开放前缀仍 1 条（`features`）；`--gate` 通过（结构体 42 / 代码侧键 207 / 模板键 179 / 模板段 40 / C3 不可判定 86）。
- `deploy/README.md`：Passkey 上线核对更新多信任入口、自定义租户域加入 bindings、32 条上限与 fail-closed 503 口径；同步修正该清单中“passkey 登录不叠加 TOTP”的过期文案（b478 起 `login/finish` 已调 `verify_totp_for_webauthn_login`，与密码登录同源）。
- `stepby-axum/src/config/settings.rs` 注释：`apply_env_overrides` 覆盖项列表与环境覆盖注释补 `WEBAUTHN_BINDINGS`。

**边界与默认值**：`bindings` 默认空 ⇒ 存量单入口配置（`origin`/`rp_id` 或 `cors_origins` 推导）解析结果与改造前等价（集成测试 E 无 Origin 头回落主入口 `localhost` 覆盖）；新增校验使 `rp_id` 必须与 origin host 构成相等/子域关系并小写化（此前宽松值在浏览器侧本不可用，属配置纠错方向）；无 schema/迁移/权限键/路由注册表/前端源码变更。

## 2. 同类横向检索（四维）

- **同判据 1（WebAuthn origin / rp_id 校验）**：全仓检索 `is_valid_webauthn_origin` / `is_valid_rp_id` / `validate_webauthn_entry` / `normalized_origin` 在 WebAuthn 配置内的调用：校验只在 `settings.rs` 一份，`validate_webauthn_entry` 同时服务主入口与每个 binding；`ResolvedWebauthn::resolved` 调用方仅 2 处——`initialize/helpers.rs::init_webauthn_output`（已适配多 entry 日志）与 `webauthn_service::WebauthnService::new`（保留解析结果），均无旧字段 `rp_id`/`origin` 直读残留（`cargo check` 通过）。`WEBAUTHN_ORIGIN` / `WEBAUTHN_RP_ID` 环境覆盖仅 `apply_env_overrides` 一处，新增 `WEBAUTHN_BINDINGS` 同点；无第二份解析/校验实现。
- **同入口 2（WebAuthn 四个端点）**：`register/start`、`login/start`、`register/finish`、`login/finish` 全部逐一接线：两个 start 经 `origin_header` → `select_entry_for_origin_header`；两个 finish 在 `dto.into_lib()` 前经 `client_data_origin` → `select_entry_for_client_data`。全仓构造 `PasskeyConfig` 仅 `webauthn_service::passkey_config` 一处（4 个调用点）。`register_finish`/`login_finish` 失败路径仍为既有 `map_passkey_error`（`OriginMismatch` 400、其它校验失败 400），无新增信息泄漏。`WebauthnEnabled` 关闭态仍 404、未绑定配置非法 503 先在 `ensure_ready` 失败（集成测试 10 个既有 + 1 新增非法 bindings 503 全部通过）。
- **同渲染分支 3（前端 options 透传）**：`stepby-vue/src/api/webauthn.ts`、`src/utils/webauthn.ts`（`toCreationOptions` / `toRequestOptions`）、`login.vue`、`profile/passkeys.vue` 均原样透传后端 `publicKey.rp.id` / `rpId`、`allowCredentials`，`navigator.credentials.create/get` 未硬编码 rpId/origin（仅 `utils/webauthn.test.ts` fixture 用 `example.com`）；多入口下浏览器按当前页面 origin 消费后端返回的 `rp.id`，无需分支改动；本轮 vue 仓无 diff。
- **共享工具全部调用方 4（新增 helper 与日志）**：`origin_header` 仅被 `webauthn_handler.rs` 两个 start handler 调用；`select_entry_for_origin_header` 仅被 `register_start`/`login_start` 调用；`client_data_origin` 仅被 `select_entry_for_client_data` 与单测调用；`select_entry_for_client_data` 仅被两个 finish 调用；`passkey_config` 仅被 4 个 service 方法调用，逐点均已切到 entry 参数。`ResolvedWebauthn::entries` 的其它读取点（`primary()` / `find_by_origin()`）只在 `webauthn_service.rs` 使用，无绕过入口选择直取 `rp_id` 的调用方。

## 3. 测试与可证伪判据

- **配置解析单测（`settings.rs::url_policy_tests`）**：`webauthn_legacy_single_anchor_resolves_unchanged`（默认空 bindings 主入口等价）；`webauthn_bindings_support_multi_origin_and_multi_rp_id`（同 rp 多 origin + 独立 rp_id 均解析，`find_by_origin` 命中，空 rp_id 推导注册域）；`webauthn_bindings_only_skips_cors_derived_primary`（主入口两字段空只用 bindings，不偷带 `cors_origins` 首项）；`webauthn_bindings_fail_closed_on_invalid_or_ambiguous_entries`（非法 origin / rp_id 后缀 / TLD 后缀 / IP 后缀 / localhost 子域 / 空 origin / 同 origin 不同 rp_id / 33 条超限均整体 `None`）；`webauthn_template_defaults_to_empty_bindings`（模板默认 `bindings = []`）；扩展 `test_webauthn_env_override`（合法 `WEBAUTHN_BINDINGS` JSON 覆盖、空白忽略、非法 JSON ⇒ `resolved None`）。
- **服务选择单测（`webauthn_service.rs::tests`）**：`origin_header_selects_matching_entry_and_falls_back_to_primary`（大小写/尾斜杠归一化、`None`/空/`null`/未知回落主入口）；`client_data_origin_is_extracted_strictly`（正常/大写归一/非法 base64/非 JSON/缺 origin/带路径 origin/超长）；`client_data_selection_uses_origin_bound_entry_and_falls_back`（按 origin 命中成对 rp_id、未知/坏包回落主入口）。
- **集成测试（`src/integration_tests/webauthn.rs`，真实软认证器 ES256 签名 + 临时 Redis）**：
  - 既有 10 条全通过（含 happy path、错误 origin/rpId 401、replay/tamper、feature off 404、username 枚举同形）。
  - 新增 `test_multi_trust_anchor_origin_and_rp_id_roundtrip`：A `Origin: http://127.0.0.1:8080` 注册/登录，断言 options `rp.id/rpId == "127.0.0.1"` 且 token 可访问 `/getInfo`；B `Origin: http://localhost:8080` 注册/登录断言 `localhost`；C 允许 origin `localhost:8080` 但 rpIdHash 用 `127.0.0.1`（跨 entry 拼配）⇒ 401；D 未知 origin `http://evil.example` + 允许 rp_id ⇒ 401；E 无 Origin 头 ⇒ 回落主入口 `localhost`。
  - 新增 `test_invalid_bindings_fail_closed_with_503`：非法 binding（origin `https://app.example.com`, rp_id `evil.example`）⇒ `register/start` 返回 HTTP 503 且 `code == 503`。
- **定向运行记录**：`cargo test --lib --offline webauthn -- --nocapture`（无测试 Redis 时）显示 settings/service 单测全部通过，仅集成测试因 `连接测试 Redis 失败` 失败；启动临时容器 `stepby-test-redis-b671`（`redis:7-alpine` 映射 `127.0.0.1:6379`、无密码，清空 `REDIS_PASSWORD`/`REDIS_URL`）后 `cargo test --offline --lib integration_tests::webauthn:: -- --nocapture`：首轮 **10 passed / 0 failed / 0 ignored（6.35s，`_logs/b671_webauthn_it.log`）**；追加 503 用例后复跑 **11 passed / 0 failed / 0 ignored（7.71s，`_logs/b671_webauthn_it2.log`）**。

## 4. 验证、文档门禁与三仓提交

- 后端全量：清空 `$env:REDIS_PASSWORD`/`$env:REDIS_URL`，临时无密码容器 `stepby-test-redis-b671` 下 `cargo test --lib --offline` 终验 **3701 passed / 0 failed / 1 ignored（524.48s，RC=0）**（`_logs/b671_full_backend.log/.exit`）；相对 b670 基线 3691 passed **+10 / 消失 0**（新增 5 条配置解析单测 + 3 条服务层单测 + 2 条集成测试；既有 `test_webauthn_env_override` 为扩展非新增）。
- 格式与静态检查：`cargo fmt --all -- --check` RC=0（`_logs/b671_fmt.log/.exit`）；`cargo clippy --offline --lib --tests --bins -- -D warnings` RC=0（5m21s，`_logs/b671_clippy.log/.exit`，含 bin 目标）；`python scripts/config_parity_scan.py --gate` RC=0（结构体 42 / 代码侧键 207 / 模板键 179 / 模板段 40 / C3 不可判定 86，已知路径 207 / 开放前缀 1，双向对账零漂移）。
- 静态矩阵：`_logs/b671_run_static.ps1` → `_logs/b671_static_audits.log` **39 节全部 EXIT=0（NONZERO=0）**（含 OpenAPI 488/488/488/412、config parity `--selftest`、db_state 71 表、ts_export 逐字一致、link/metrics/iflet_ok/recovery_gap/rust_hygiene/dialect/placeholder/secret_argv/sensitive_route/config_structure/probe_path/py_console 全套）。
- 手工守卫：`_logs/b671_run_guards.ps1` → `_logs/b671_manual_guards.log` **11 项全部 EXIT=0**（md_table/doc_heading/eol_discipline/doc_entry_glue/doc_dup/doc_num/n_claim_check/n_ref_check/md_surface/doc_baseline_check/doc_delta_guard，文档定稿后复跑）。
- 文档门禁：`python scripts/run-gates.py --only doc --log _logs/b671_gates_doc.log` → **PASS 7 / FAIL 0 / UNRUN 0**（docgate 首跑曾因公共文档 `WebauthnConfig` 链到私有常量 `WEBAUTHN_MAX_BINDINGS` 报 `rustdoc::private-intra-doc-links`，改为纯代码标记后 docgate PASS；文档定稿后终跑见 §5）。
- 配置 schema：`src/config/config_schema.rs` 由 `config_parity_scan.py --emit-schema` 重生成（+1 行 `webauthn.bindings`，207 路径），committed 生成物键集等于当下重算。
- Graphify：`graphify update .` EXIT=0（`_logs/b671_graphify.log`：51688 nodes / 108608 edges / 1816 communities，graph.html aggregated 1816 community nodes / 8017 cross-community edges）。
- 悬挂审计（提交前）：`python scripts/dangling_audit.py` EXIT=0（`_logs/b671_dangling_pre.log`：合计 20 枚无新增（root 14 / stepby-axum 6 / stepby-vue 0），archived 433 枚逐枚核对）；不重做 b86 §12 内容回查。
- 前端：本轮未改 `stepby-vue` 源码（`api/webauthn.ts`、`utils/webauthn.ts` 原样透传 `rp.id`/`rpId`，`vue` 仓无 diff），沿用 b670 全量基线 470 files / 4242 tests；未重复跑全量前端。
- 临时 Redis `stepby-test-redis-b671` 收尾移除；未触碰生产容器、主库与 8080 端口，不 mock、不改写历史证据。

## 5. 收尾、三仓提交与未验证边界

- 收尾：文档定稿后复跑文档门禁 **PASS 7 / FAIL 0 / UNRUN 0（204s，`_logs/b671_gates_doc.log`）** 与 11 项手工守卫全部 EXIT=0（`_logs/b671_manual_guards.log`）；三仓提交：stepby-axum `60c1459dbf777824ae87a89b034943fb58b3b29e`、stepby-vue 无变更（保持 b670 HEAD `1f27969d54f6fbbec408e2ef606006fe21c3a29b`）、root 主提交 `56943383a0001cc738fd6d990ca11de417ec219e` + 收尾哈希记录补提交（三仓 clean / stash 0 / gitlink 与子仓 HEAD 一致，核验 `_logs/b671_git_verify.log`）；提交后悬挂审计 EXIT=0（`_logs/b671_dangling_post.log`：合计 20 枚无新增，archived 433 枚逐枚核对）；临时容器 `stepby-test-redis-b671` 已移除。
- 未验证边界：浏览器真实多域/多 RP 的端到端手工操作（由真实软认证器 ES256 集成测试覆盖多入口注册/登录/跨入口拼配拒绝，浏览器需实际 HTTPS 域名才能触发）；GitHub 远端 CI 未触发（根仓无远端）；真实 PG/MySQL 与 hosted runner 未在本机重跑（不 mock）。