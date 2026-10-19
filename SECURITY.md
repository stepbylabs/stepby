# 安全政策

## 支持版本

| 版本 | 支持状态 |
|------|----------|
| 最新主干 | ✅ 安全更新 |
| 历史版本 | ❌ 不支持 |

## 漏洞上报

如果您发现安全漏洞，请通过以下方式上报：

1. **私有披露**（推荐）：发送邮件至 security@stepby.com，请勿公开 Issue
2. **GitHub Security Advisory**：使用 GitHub 的 Security 标签页创建私有 Advisory

### 上报格式

- 漏洞类型（SQL 注入 / XSS / 权限绕过 / 信息泄露等）
- 影响范围（受影响的接口/文件）
- 复现步骤
- 影响评估
- 建议修复方案（可选）

## 响应 SLA

- 确认接收：24 小时内
- 初步评估：72 小时内
- 修复发布：7 个工作日内（Critical）/ 30 天（High）

## 安全措施

- 密码使用 Argon2id 加盐哈希存储
- 密码复杂度校验（至少 8 位 + 3 类字符）+ 弱口令黑名单拦截（admin123/password 等）
- JWT Token 认证 + Redis 在线状态管理
- 所有 /system/* 路由强制权限校验
- 操作日志审计（oper_log_middleware）
- 安全响应头（CSP / HSTS / X-Frame-Options 等）
- 文件上传 Magic Bytes 校验
- SQL 参数化查询，禁止字符串拼接
- WebSocket token 优先通过 `Sec-WebSocket-Protocol` 子协议头传递（避免出现在 URL/日志中）；为兼容旧前端仍保留 `?token=xxx` query 参数作为 fallback，新前端应统一改用子协议头
- 分布式锁使用 UUID fencing token（持有者标识），释放锁采用 Lua CAS DEL（仅当 token 匹配才删除），防止超时后误删他人锁导致死锁或并发执行
- oper_log 响应体脱敏覆盖 10+ 字段（token/password/pwd/phone/mobile/idCard/idNo/email/bankCard/cardNumber/salt/secret/apiKey 等），serde_json 递归遍历掩码处理（手机号中间 4 位掩码、身份证中间 8 位掩码、邮箱本地部分掩码、银行卡中间掩码，其余敏感字段直接替换为 `***`）
- **普通角色（`common`，`role_id = 2`）默认不持任何写权限按钮**（b73）：新租户默认管理员角色由 `common` 复制菜单而来，因此该角色的默认授权面就是"租户侧出厂可写面"。判据收敛为单一事实源 `governance::COMMON_ROLE_READONLY_PERM_SUFFIXES` + `COMMON_ROLE_WRITE_EXCEPTIONS`（例外逐条带理由，作用域限本人或受能力位默认 `off` 封顶），迁移、启动兜底、菜单种子三条路径一律走 `common_role_grant_select_body()` 的策略子句（DB 侧 `INSERT … SELECT … WHERE` 生效，调用方无法绕过）；回收类语句只允许挂在一次性窄撤销迁移（`m20261017_000001_common_role_grant_erosion`），**不挂启动兜底**（否则每次启动都会摧毁管理员的运营意图）。采用"存量库启动不跑 `Migrator::up`"形态的部署需由管理员在角色管理里收紧，见 `deploy/README.md §3.3` 升级公告

## 已知安全边界与在办项

> 以下为经源码核验确认的**现存边界**与**规划中特性（AI Copilot / NL2SQL）的攻击面**，
> 完整分析与执行优先级见 `docs/optimization/topic-ai-nl2sql-final-2026-09-23.md`（终版）。
> 状态标注：**现存**=当前代码即如此；**在办**=已登记待修/待实现。

### 现存边界

| 项 | 说明 | 状态 |
|---|---|---|
| 列表/导出接口的 **PII 明文可见面** | **b71 订正（原写"不存在列级脱敏"，与现状相反）**：脱敏已落地且**默认生效**——`should_mask_pii` 三口径（`src/service/sys_user_service.rs:74`）规定"非超管看他人一律掩码"（手机号 `138****5678`、邮箱 `a****@…`，`mask_user_pii_in_place:104`），列表 `:998`/详情 `:1264`/导出 `:2790` 三处出口同一实现；在其之上还有 **M2 字段级权限**（`apply_field_perm_and_mask:121`，hidden 置 NULL 优先于掩码，按角色配置）。**残留边界**：① 超管视角（`user_id==1` 或持有平台超管角色 `is_system && tenant_id==0`）看任何人都是原值——这是运维需要的**有意设计**，不是缺陷；② 本人看自己原值。两条均有可证伪单测（`should_mask_pii_*` / `mask_user_pii_in_place_*` / `hidden_fields_*`） | **现存**（仅超管原值面，口径已登记） |
| LIKE 过滤参数与**请求行长度** | **b74 订正（原写"`UserQueryDto` 未 derive `garde::Validate` ⇒ `phonenumber`/`user_name` 无长度与字符集限制；query string 无显式上限"——第一条与现状不符，第二条本批已解）**：① LIKE 模式长度**早有全站单点兜底**——`like_escape`（`stepby-axum/src/common/mod.rs:86-98`，W9）把任何进入 LIKE 的值截到 `MAX_LIKE_PATTERN_LEN = 100` 字符，`UserQueryDto` 缺 `garde` 只是少一层业务级提示，**不构成无限放大器**（原条目把两件事混为一谈）；② 请求行此前确实**无任何上限**（`DefaultBodyLimit` 只作用请求体，实测 59KB 查询串照常 HTTP 200 进业务层），本批新增 `[server].max_uri_bytes`（默认 **16384**，取 `0` = 显式回退不设限）+ `src/middleware/uri_limit.rs` 超限返回 **414 + 统一错误体**（日志**只记长度**，C.9），顺带封住"参数个数不限"这条免费放大器（`?title=a&title=b&…` 重复千次同样吃满字节预算）；③ **残留边界**：`like_escape` 有意不转义 `_`（转义等于砍掉管理员有意写的单字符通配），100 个 `_` 的全通配仍是一次无索引 LIKE 扫描——属"有上限的 CPU 成本"而非无限放大。判据：`integration_tests/path_param_decode.rs::it_overlong_query_string_is_rejected`（超长必拒 + 8KB 合法对照放行 + `max_uri_bytes=0` 档对照放行） | **已解**（请求行上限）/ **现存**（`_` 通配口径） |
| `#[garde(..)]` **死规则**与 **i18n 键查无文案** | **b74 新增登记（两条都是"看起来正常、实际等于没检验"的静默形状）**：① garde 规则写在裸 `Json<>`/`Query<>` 提取的 DTO 上**不会有任何报错**——derive 照常生成、单测照常绿、接口照常 200，规则只是永不执行。本批实测抓到 **5 条**（`AssignAuthRoleDto` 查询面 + `BindOauthDto.handoff` + `ReportStatusDto.status` + `SubStatusDto.status` + `FlowGraphSubmitDto.{flow_code,title}`），后果不是"提示不美观"而是**任意长度的凭据被拼进存储键 / 任意长度的状态值直接落库**；全部改走 `ValidatedJson`/`ValidatedQuery`（新增 `ValidatedQuery` 提取器，此前只有 JSON 侧有）。锁：`api_contract_guard::garde_rules_must_be_executed_at_every_extraction_site`（三档放行：Validated 提取器 / 同函数 `i18n::validate(&binding)` / 转发目标里"形参类型即本 DTO 且校验了该形参"，两跳都要实参对得上——只查一边等于免费通行证）；② 新键被追加到 `locales/*.yml` **文件末尾**就会落到错误的顶层节下（本批 `error.dataRule.*` 八条实际写在 `alert:` 里），而 rust_i18n 查不到时**把键名原样返回**：接口照常 400、`assert_eq!(msg, tr!("同一条键"))` 形状的既有单测**两边同时是键名 ⇒ 恒真**，用户看到的却是 `error.dataRule.name_invalid`。锁：`common::i18n::tests::every_i18n_key_literal_resolves_in_all_locales` + `locale_files_have_identical_key_sets`（双语单边键在 `fallback = "zh-CN"` 下表现为"英文用户静默收中文"，只有集合相等判据能看见） | **已解**（b74，两把锁常驻） |
| 敏感操作**无独立限流**（AGENTS C.10 缺口） | **b72 已解**：`sys_rate_limit` 此前仅 6 条种子（全局 `*` 100 突发/10·s⁻¹ + 5 条 SSO），改密、重置他人密码、TOTP 绑定/校验/解绑、WebAuthn 注册、PAT AK 轮换/吊销、OAuth client secret 轮换、第三方解绑、会话吊销、备份恢复/自导出、租户恢复、用户匿名化、批量导入等**高危写操作全部只靠全局限流兜底**——全局档语义是"别把服务打爆"，不是"别把某个凭据爆破成功"（二者差 1~2 个数量级）。现由 `src/initialize/rate_limit.rs::SENSITIVE_LIMIT_TIERS`（**19 条**，代码侧单一事实源）经 `ensure_sensitive_rate_limit_tiers` 幂等播种（只补缺失 `route_pattern`，**不覆盖管理员调过的配额**）。取值口径：**打得断爆破、打不断业务**（桶容量按"一次正常人工操作的实际请求数"上取整，改密/绑定 TOTP 一次流程 ≤3~5 次；补充速率保证 20 分钟窗口累计额度远大于任何 UI 流程）。**三条形状锁**：档位 ⊆ `src/router/*.rs` 注册模板逐字对账（写成真实路径会**静默失配回落 `*`**、规则形同虚设）、每条严格紧于全局默认、禁 `:id` 形态（axum 0.8 用 `{id}`）。**分桶修复（b72 真缺陷）**：命中自有档位的走路由级桶（`rate_limit_route_bucket_key`），回落全局的走 (租户,IP) 共享桶——共用桶时打满 `/profile/updatePwd` 会令该客户端**全站**接口 429（e2e F71 实测抓回）。**新增敏感写端点必须在此登记一条** | **已解**（b72） |
| `/health` 无外部依赖探活（AGENTS #5 缺口） | **b72 已解**：`[health].external_probes = off \| basic`，**默认 `off` = 现状**（`config.toml.example` 缺省 off 且有单测钉死；off 档响应体**不含** `external`/`externalStatus`，由集成契约锁保证"与改造前逐字段等价"）。`basic` 档五个探针全部真实打依赖且**零副作用**：`mail` = SMTP handshake（绝不发信）、`ai` = `GET {base}/models`（**零 token**，未启用 ⇒ `SKIPPED`）、`storage` = 写-删往返（无残留断言，同步 IO 走 `spawn_blocking`）、`webhook` = 只数库不投递、`ip_geo` = DNS TXT。三条设计铁律：**① 不改公开端点默认行为**（新字段 `skip_serializing_if`）**② 不打爆依赖**（超时 clamp 200..=10000ms + 结果缓存 clamp 5..=3600s + **轮次互斥**：同轮并发只跑一次真实探测）**③ 不误杀实例**（`ProbeStatus{Up,Degraded,Down,Skipped}`，可选依赖未配置为 `SKIPPED` 且在聚合中**中性**，聚合仅 `DOWN > DEGRADED > UP`）。detail 一律过 `sanitize_detail()`（URL userinfo 剥离 + `password=/token=/secret=/bearer` → `<redacted>` + 200 字符截断，C.9 同源）；探活自身计入 `stepby_outbound_*{component="probe:…"}`；启动侧由 `spawn_tracked("health_startup_probe", 30s)` 真探一次。**残留边界**：`basic` 档只做可达性/能力判定，不做业务级端到端投递；`full` 档（真实发信/发回调）刻意不提供——那是攻击面而非健康面 | **已解**（b72，`full` 档按需另立项） |
| 限流为 **per-IP** | **b71 订正（原写"仅单实例有效 + route_pattern 精确匹配"，两条均已解）**：① `[rate_limit].mode = "redis"`（2026-09-28 收口）用 Lua CAS 令牌桶承载跨实例共享配额，`local` 档在多副本下由启动自检 WARN（`initialize/helpers.rs` `init_rate_limit_guards`，b64 M-8）提示必须切 redis；未注入 Redis 连接时 `mode=redis` **fail-closed**（`middleware/rate_limit.rs:324-327`）；② §5.35/F-MW-2 已改用 `MatchedPath` 路由模板匹配（`:300-306`），与 permission 口径同源，不再因精确 path 失配静默回退 `"*"`。**残留边界**：`trusted_proxies` 默认空 → 反向代理后未配置时审计 IP 失真且共享同一来源桶（属部署项，见 `deploy/README.md §7.1` MT-4）；**b72 补**：共享桶失真同样会放大"跨档饿死"（见上条分桶修复） | **现存**（仅 trusted_proxies 部署项，在办：5-2） |
| `sms` 消息渠道 | **b71 订正（原写"未接入短信网关，日志 warn 后返回成功"，已过期）**：真实派发已落地——generic HTTP 网关 / 阿里云 / 腾讯云三型 provider（`sys_msg_service.rs:1085-1105` 派发点，`sms_provider.rs` 实现），配置无效 → 400、投递失败 → 显式报错并进入重试链路（`retry_logs` / `retry_pending`，耗尽置 status='1'）。模块文档口径同步订正于 `sys_msg_service.rs:14-21`。**残留边界**：generic 网关的**回执状态回调**无统一校验面（受理成功≠终端送达），下游若按"已送达"计费需自带对账 | **现存**（回执对账，非"模拟发送"） |
| 自定义数据权限 `custom_sql` 可配置 PII 列过滤 | `USER_CUSTOM_COLUMNS` 含 `phonenumber`/`email`（`src/common/custom_scope.rs:98`）——**仅管理员可配置**，非终端用户可控 | **现存**（口径已登记） |

### 规划中特性（AI Copilot / NL2SQL）的攻击面

| 攻击面 | 要点 |
|---|---|
| **数据出境合规** | 调用境外 LLM 将 schema/数据送出境构成个人信息出境；敏感个人信息（身份证等）**不享**《促进和规范数据跨境流动规定》第五条的 10 万人豁免；即便落入豁免，**PIPL 第 39 条告知+单独同意义务不免除** |
| **生成式 AI 服务备案/登记与内容标识** | 通过 API 调用已备案模型的应用/功能由**地方网信办登记**；对外交付需**公示**模型名称与备案号；《人工智能生成合成内容标识办法》（2025-09-01 施行）要求生成内容**显式标识**、复制/导出文件携带标识、元数据**隐式标识**，且**禁止删改隐匿** |
| **间接提示词注入** | 检索内容/库内容进入 prompt 可被恶意数据劫持；模型输出必须锁定为结构化 schema，且**过滤值须过字符集白名单** |
| **超管短路 + 自然语言取数** | 超管 `*:*:*` 在 `permission.rs:150-164` 直接放行 → 一句自然语言可批量取敏感列；**列级黑名单须独立于 permission 生效（超管亦受限）** |
| **PAT 旁路** | `scope_allows` 缺省段按 `*`（`src/service/sys_pat_service.rs:313-326`）→ 宽 scope PAT 可覆盖 AI 权限键，绕过"人在回路"与 UI 标识；只读 AI 查询允许 PAT 但须**审计标 `via_pat` + 计入配额 + 响应带结构化标识字段** |
| **配置型 SSRF / 凭据外送** | `ai.base_url` 为管理员可配 → 必须过 `src/common/ssrf.rs` 校验 + 域名白名单；排查「服务端发起出站 HTTP」类问题时统一参照该模块 |
| **审计表成为 PII 聚集地** | 用户自然语言天然含 PII；且 `sys_log.retention_days`（默认 90）+ 每日 `cleanup_expired_logs`（`0 0 3 * * *`）会**定期删除**审计 → 合规举证类记录需**独立表且不纳入**该清理任务 |
| **无人值守外发通道** | 报表**定时订阅**（`scheduler/mod.rs` 内置任务 `report_sub_due`，每分钟扫描 + 邮件外发）若承载 AI 查询结果，将使 data_scope/脱敏/审计在无人复核下执行 → AI 结果**默认禁止**进入订阅/定时/webhook（与 `topic-workflow-approval-final` 3-7 同口径） |
| **密钥与出站** | `ai.api_key` 应与 SSO `id_token_secret` 同级，走 `CONFIG_ENC_KEY` 信封加密；出站使用 rustls（`Cargo.toml`），自签证书需显式 CA 注入而**不得关闭校验**；**前端永不直连 provider** |
| **路径说明** | 前端 TypeScript 类型由 **ts-rs** 导出（`src/bin/export_ts.rs`，`cargo ts`），非 OpenAPI 生成 |

## 免责声明

本项目仅供学习和参考使用，生产部署前请进行完整的安全审计。
