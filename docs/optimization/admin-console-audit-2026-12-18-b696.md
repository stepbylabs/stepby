# 管理台审计 b696：E2 真实外部服务联调（SMTP/IMAP/WebHook/OIDC/真实 Alertmanager）+ 告警入站取消安全与去重键治理（2027-01-01）

> 批次：b696（E2 可公开验证子集）｜范围：`stepby-axum/src/common/background.rs`、`src/handler/alertmanager_handler.rs`、`src/service/alertmanager_service.rs`、`src/handler/fail_closed_guard.rs`；外部真实联调探针（不入库）与根仓文档 README/deploy/CHANGELOG/TESTING/路线图/主账本 §105。
> 结论：用**真实公开外部服务**完成 E2 中无需企业凭据即可验证的全链路——Ethereal Email 真实 SMTP 发信 + IMAP 收件、httpbin.org 第三方 WebHook 回显、Duende 官方演示 IdentityServer OIDC 授权码登录/自动建用户/绑定、真实 Alertmanager 0.35.1（Go 源码本地构建）Webhook 触发/恢复 → 邮件 → IMAP。真实联调中复现一个**生产级缺陷**：Alertmanager 因通知 deadline 早于慢速 SMTP 投递而断开 HTTP 请求时，原 handler 直接 `.await service.process` 被取消 ⇒ SMTP 投递中止、发送日志未落库，但 SharedStore 去重键已占用；Alertmanager 重试命中 duplicate 并 200 误确认，告警通知永久丢失。已用真实取消安全实现修复（不改去重语义、不提高 Alertmanager 超时、不关去重）：入站处理放入 `spawn_tracked_capture`（丢弃等待只 detach 不取消），去重键复用既有 `IdempotencySlot` RAII（取消 Drop 后台删键），`status='2'` 改计 queued 不冒充 sent。真实探针 **25/25 PASS**。微信/企微/飞书/钉钉企业租户凭据与 5–10 名试点用户仍属 E2b 外部注册前置，不冒充完成。

## §1 问题与方案比选

### 1.1 为什么选 E2 可公开验证子集，以及真实外部证据

- 路线图 E2 原范围含微信/企微/飞书/钉钉/IdP、真实 SMTP 商、第三方 WebHook/Alertmanager、5–10 名试点用户；b663 §7 明确真实外部通道不得以 mock/fixture 冒充，b678–b680/b694 将其列为外部阻塞。
- E2 拆成两段：**E2a（公开外部服务可验证子集）**——通用 SMTP、公网 WebHook、标准 OIDC IdP、真实 Alertmanager；**E2b（企业租户凭据 + 试点用户）**——IM 厂商 OAuth/群机器人、真实企业 IdP、试点验收。
- E2b 本轮仍无法匿名落地，已核对官方口径（2027-01-01）：
  - 企业微信：小程序开发文档的固定测试企业仅用于小程序 `code2session` 调试，需登录微信开发者工具且不是 OAuth/IM 群机器人测试租户（`https://developers.weixin.qq.com/miniprogram/dev/devtools/qywx-dev.md`）。
  - 飞书：测试企业与人员需在开发者后台登录后以手机号+验证码创建，最多 3 个测试企业/100 测试人员，无匿名公开账号（`https://open.feishu.cn/document/isv-guides/publish-your-app/step6-test-the-store-application?lang=zh-CN`、`https://open.feishu.cn/document/home/introduction-to-custom-app-development/testing-enterprise-and-personnel-functions?lang=zh-CN`）。
  - 钉钉：开放平台没有提供沙箱环境，建议在开发者后台建测试应用/租户；第三方应用体验组织同样需登录开发者后台（`https://open-dingtalk.github.io/developerpedia/docs/develop/best-practices/testing/`、`https://open.dingtalk.com/document/isvapp/application-development-process-of-third-party-enterprises`）。
  - 微信公众号测试号：需手机微信扫码登录申请（`https://developers.weixin.qq.com/doc/oplatform/developers/basic_func/sandbox.html`、`https://mp.weixin.qq.com/debug/cgi-bin/sandbox?t=sandbox/login`）。
- 因此本轮真实外部服务选择：Ethereal Email（`https://api.nodemailer.com/user` 创建真实测试账号；`smtp.ethereal.email:587` STARTTLS 发信、`imap.ethereal.email:993` IMAP 验证收件）、`https://httpbin.org/post`（真实公网回显）、Duende 官方演示 IdentityServer `https://demo.duendesoftware.com`（公共客户端 `interactive.confidential.nopkce`/`secret`、测试用户 `alice`/`alice`、`/connect/authorize`、`/connect/token`、`/connect/userinfo`）、真实 Alertmanager v0.35.1（Docker daemon 不可用且 GitHub release 资产下载被阻断，改用 `GOPROXY=https://goproxy.cn,direct` 取源码到 `_logs/b696_tools/am-src`，补最小 `ui/app/dist/elm/index.html` 与 `mantine/index.html` 满足 `//go:embed app/dist` 后 `go build` 得到真实 `alertmanager.exe` 53,747,712 bytes）。

### 1.2 真实联调复现的生产级缺陷

- 隔离环境（主库不动、端口 18100/19093）：复制主库到 `_logs/b696_e2_run/data/b696_e2.db`，admin 邮箱改为 Ethereal 捕获地址，写入真实 SMTP、健康探测与 Alertmanager 多路由配置；`_logs/b696_probe.py` 启动隔离后端与真实 Alertmanager。
- 修复前探针 **22/25 PASS**：SMTP/IMAP、WebHook、OIDC 17 项全过；Alertmanager firing 阶段失败（`row=None`）。Alertmanager 日志：`11:18:33.913 Notify failed ... contextDeadlineExceeded ... notify retry canceled after 1 attempts`，279ms 后重试收到 200；后端只有 resolved 的发送成功日志，无 firing 发送日志。
- 根因：配置 `group_interval: 1s` 使通知上下文仅约 1.3s（叠加首轮 gossip settle 后更短）；原 `alertmanager_handler` 直接 `service.process(payload).await`，Alertmanager 断开导致 axum handler future 被 drop ⇒ 内层 SMTP 投递被取消、`send_resolved` 未走到 `sys_msg_send_log` 插入；但 `AlertmanagerService::process` 早已 `set_nx_ex` 占用去重键。Alertmanager 重试命中 `Ok(false)` duplicate → 200 确认，工作永久丢失且无发送日志可追。附带语义缺陷：`send_resolved` 对 dispatch 失败（status='2'）返回 `Ok(model)`，原 `process` 把任何 `Ok(_)` 都记成 sent。

### 1.3 方案比选

| 维度 | 候选 A：调大 Alertmanager 超时/group_interval | 候选 B（采用）：入站任务取消安全 + 既有 `IdempotencySlot` RAII + status 分类 | 候选 C：关闭 Alertmanager 去重 | 候选 D：把投递全部改成 fire-and-forget 入队 |
|---|---|---|---|---|
| 保住重试不丢 | 依赖外部调用方超时永远够长；真实网络/慢 SMTP 下不可控 | 客户端断开时内层任务继续，落 status='0' 或 status='2' 可重试载体；超时/panic 时 Drop 后台删键，重试可重新认领 | 会重复投递（内部重试链 + AM 重试并发） | 语义大改，丢同步 200/400/503 契约，需重建响应映射 |
| 去重语义 | 不改，但缺陷仍可复现 | 保留；复用 b184/b530 已验证的 `IdempotencySlot`，不复制取消清理代码 | 破坏 | 保留但契约变了 |
| 附带问题 | 不改 | 同步修 status='2' 被误记 sent；保留 503 映射 | 不改 | 不改 |
| 工作量/风险 | 低但治标 | 小：3 个生产文件 + 守卫白名单 + 单测，真实探针复验 | 小但行为倒退 | 大 |
| 结论 | 不采用 | **采用** | 不采用 | 不立项 |

## §2 落地内容

### 2.1 取消安全与去重键守卫

- `src/common/background.rs`：
  - 新增私有 `run_tracked_capture<T>`：沿用 `timeout(budget, AssertUnwindSafe(Box::pin(task)).catch_unwind())`，正常完成返回 `(Completed, Some(T))`，panic/超时返回 `None`，指标/告警口径与旧 `run_tracked` 完全一致。
  - 保持 `run_tracked` 返回 `TaskOutcome`、`spawn_tracked` 返回 `JoinHandle<()>` 的既有契约（首版把 `spawn_tracked` 改成返回 `JoinHandle<Option<T>>` 时编译暴露 `ws_handler::spawn_decr_ws_conn_count -> JoinHandle<()>` 类型不兼容；改为新增 `spawn_tracked_capture<T> -> JoinHandle<Option<T>>`，旧调用方零改动）。
  - **取消语义**：丢弃/取消等待句柄只 detach，不取消已 spawn 的任务；正常等待时可拿到任务输出（None = panic/超时）。
- `src/handler/alertmanager_handler.rs`：`webhook` 不再直接 `.await service.process(payload)`，改为 `spawn_tracked_capture("alertmanager_webhook", 120s, Some(metrics), async move { service.process(payload).await })` 并 await 句柄；`Ok(Some(result))` 走原 200/400 映射，`Ok(None)`/`Err(_)`（120s 超时或 panic）映射既有 503 `alertmanager processing interrupted`；请求体读取完成后才进入受保护任务，鉴权/解析错误语义不变。
- `src/service/alertmanager_service.rs`：
  - `process` 在 `set_nx_ex` 成功后构造 `Option<IdempotencySlot<dyn SharedStore>>`；`send_resolved` 返回 `Ok(model)` 后 `keep()` 解除守卫（status=0 或 2 均已有可重试载体）；发送日志 `SendLogPersistFailed`（无可重试载体）时 `release().await` 删除去重键并 503；`process` future 被取消/超时/panic 丢弃时由 `IdempotencySlot::drop` 派生后台 `run_tracked` 删除键，Alertmanager 重试可重新认领。
  - 新增 `send_log_delivered_immediately(Option<&str>) -> bool`：仅 `status='0'` 计 `sent`；`status='2'`/`'1'`/`None` 计 `queued` 并 WARN（修复 `send_resolved` 派发失败但已落待重试行时被误记 sent）。
- `src/handler/fail_closed_guard.rs`：形状锁 `via_helper` 识别扩展为 `run_tracked(`/`run_tracked_capture(`/`spawn_tracked(`/`spawn_tracked_capture(`，与共享工具调用方同步（避免新增 capture 变体后 `background.rs` 内 `tokio::spawn` 窗口被误报）。
- 单测：`common::background::tests::spawned_task_returns_output_or_none_on_panic_and_timeout`（正常输出 Some(42)、panic None、超时 None）；`service::alertmanager_service::tests::only_status_zero_counts_as_immediately_delivered`（0/2/1/None 分类）。

### 2.2 真实外部探针结果（最终轮 25/25 PASS）

| 链路 | 真实外部服务 | 证据（`_logs/b696_e2_probe.json` / 运行日志） |
|---|---|---|
| 健康检查 + SMTP 探针 | `smtp.ethereal.email:587` STARTTLS | `/health` 200；`mail=UP latencyMs=3598 detail=SMTP 握手成功` |
| 模版邮件真实发信 | Ethereal SMTP | `POST` 消息中心发 `notice_email` 200，发送日志 status=0；主题 `b696 E2 real SMTP 1798773634`；Ethereal IMAP INBOX 真实收到 |
| 第三方 WebHook | `https://httpbin.org/post` | 新增渠道 200、测试推送 `ok=true/statusCode=200`；发送日志 response 含 marker 与 httpbin 回显请求体 |
| OIDC IdP | `https://demo.duendesoftware.com` | 以原始 scope `openid profile email` 新增 provider；`/oauth2/authorize?providerCode=...` 302 到 Duende；自动提交真实登录表单（alice/alice + `__RequestVerificationToken`）后回调携带 code/state 且 state 一致；带 HttpOnly Cookie 回调返回 `/oauth-login?token=...`；token 调 `/getInfo` 成功（用户名 `b696_duende_demo_1`）；DB `sys_oauth_user` 绑定 provider=`b696_duende_demo`, provider_user_id=`1`, 自动建用户 status=`0` |
| Alertmanager firing | 真实 Alertmanager 0.35.1 → Stepby → Ethereal SMTP → IMAP | AM `POST /api/v2/alerts` 200；AM 首轮通知在 `11:21:26.057` 因 `contextDeadlineExceeded` 断开（仅约 1.3s deadline），279ms 后重试命中 duplicate 并 200；**内层任务未被取消**，`03:21:29.689` 日志 `邮件发送成功: subject=[触发] b696E2RealAlert (critical)`；`sys_msg_send_log` log_id=1755 status=`0`、`send_time=2027-01-01 03:21:25.250`；Ethereal IMAP 真实收到主题 `[触发] b696E2RealAlert (critical)` 且正文含 marker。 |
| Alertmanager resolved | 同上 | 恢复通知 status=0、`send_time=03:21:46.359`；AM `Notify success duration=4.029s`；Ethereal IMAP 收到 `[已恢复] b696E2RealAlert (critical)`；active alerts 清空=0。 |
| 指标与去重 | `/metrics` | `stepby_alertmanager_webhook_events_total{outcome="accepted"} 3`、`duplicate 1`、`sent 2`；`stepby_outbound_requests_total{component="bg:alertmanager_webhook",outcome="ok"} 3`（首轮被 AM 取消的 firing 任务仍以 ok 完结，是取消安全的直接证据）；HTTP `POST /public/alertmanager/webhook` 200 两次（AM 首轮断开不计入完成请求，重试 duplicate + resolved 各 1）。 |
| 内部重试链兜底（首轮真实网络慢速证据） | 同上（Ethereal SMTP + IMAP + 内置 `msg_send_retry`） | 首轮修复后运行 24/25（仅探针快照时机）：firing 单次 SMTP 超过 10s 超时 → status='2' 已落库（log_id=1755，`last_error=邮件发送超时（SMTP 无响应）`），`msg_send_retry` 下一分钟重试成功，DB 终态 status='0'、`_logs/b696_e2_run/backend.log` 有 `03:19:04 邮件发送成功 [触发]...`，IMAP 真实收到；探针当时立即快照到 status='2' 并误报，改为等待最终 status='0' 后通过。这说明即使单次 SMTP 超过 10s，也不会再「键占住、无日志、AM 重试 200 丢工作」。 |

> 说明：Ethereal 账号凭据保存在 `_logs/b696_e2_secrets.json`（本机敏感，不入库）；隔离运行目录 `_logs/b696_e2_run`、`_logs/b696_am`、探针脚本 `_logs/b696_prep.py`/`_logs/b696_probe.py` 均不入库；主库与 8080 未被触碰。

## §3 同类横向检索（四维）

| 维度 | 检索键与命中点 | 判定与处置 |
|---|---|---|
| ① 同一判据（先占键后出站 + 请求取消） | 全仓 `set_nx_ex(` 命中：`middleware/idempotency.rs`、`service/alertmanager_service.rs`、`service/auth_service.rs`（OAuth state `used_key`）、`handler/totp_handler.rs`（TOTP `enabled_key`）、`service/webauthn_service.rs`（assertion consumed）、`handler/sys_backup_handler.rs`（`acquire_rate_lock` + `HeldLock`）、`scheduler/mod.rs`（周期任务抢占/retention catchup）、`scheduler/cluster.rs`（集群锁） | 幂等中间件本就用 `IdempotencySlot` RAII（本次复用同一实现，不复制清理逻辑）；OIDC state/TOTP/WebAuthn 的键是**一次性安全消费语义**（消费后重放必须拒绝，取消后留键是安全侧正确）；备份 rate lock 是 60s 频控/`HeldLock` 有 RAII；调度器为后台任务且非 HTTP 取消面。未发现第二处「HTTP 入站先占去重键、再同步慢出站、取消后重试被 200 误确认」 |
| ② 同一入口 | `AlertmanagerService::process` 调用点（`alertmanager_handler.rs` 唯一生产入口；`/public/alertmanager/webhook` 路由只注册该 handler）；`send_resolved` 调用点（仅 alertmanager_service 内部；消息中心/通知走各自的发送方法） | webhook 唯一入口已接 `spawn_tracked_capture`；鉴权/Bearer 校验、body 解析、结果 200/400/503 映射保持原契约；无第二路由或第二 handler 绕过 |
| ③ 同一渲染/分类分支 | `alertmanager_service.rs` 中 `Ok(model)` 后的 `status` 判定（sent/queued 分支唯一）；`send_resolved` 返回 `Ok(model)` 的派发失败分支（`sys_msg_service.rs:2570-2586`）；全仓 `send_resolved(` 调用点（`sys_alert_service.rs:1246`、`alertmanager_service.rs:255`、`sys_msg_service.rs:2459` 委派、`integration_tests/monitor_alert.rs`） | `alertmanager_service` 是唯一把 `Ok(model)` 一律记 sent 的调用点，已收敛为 `send_log_delivered_immediately` 单函数并加单测（0/2/1/None）；`sys_alert_service.rs:1260` 早已用 `MSG_SEND_LOG_DELIVERED` 正确区分 status=0 与 queued 并返回 `notify_queued_for_retry`，无需改动；`sys_msg_service::send` 委派与集成测试不参与 sent/queued 分类 |
| ④ 共享工具全部调用方 | `spawn_tracked(` 全仓调用点（各 handler/service/scheduler/ws_handler）逐个核对返回类型；`run_tracked(` 现有单测；`spawn_tracked_capture(` 新增仅 alertmanager；`fail_closed_guard` 的 `via_helper` 白名单；`background.rs` 既有 `spawned_task_survives_dropped_joiner` | 保留 `spawn_tracked -> JoinHandle<()>`，首版改签名的唯一不兼容点 `ws_handler::spawn_decr_ws_conn_count` 已通过保留旧契约消除（无需改 ws_handler）；所有既有调用方行为不变；新 capture 变体只影响 alertmanager；白名单同步纳入 capture 名称；`spawned_task_survives_dropped_joiner` 继续证明丢句柄不取消任务 |

## §4 验证与证据

| 验证项 | 结果 | 证据 |
|---|---|---|
| 后端编译 | `cargo build --offline --bin stepby-axum` EXIT=0（首轮改签名暴露 `ws_handler` 类型错误，保留旧契约后二轮成功，18m12s） | `_logs/b696_build2.log` |
| 真实外部探针 | **25/25 PASS / EXIT=0**（SMTP/IMAP、WebHook、OIDC、真实 Alertmanager firing/resolved/metrics） | `_logs/b696_e2_probe.json`、`_logs/b696_probe_run2.log`、`_logs/b696_e2_run/backend.log`、`_logs/b696_am/alertmanager.log` |
| 修复前复现 | 22/25 PASS（firing 丢失、无发送日志、AM 1.4s 断开重试 duplicate） | `_logs/b696_e2_probe.json`（已覆盖，历史结果见 §1.2 与初始探针日志） |
| 格式检查 | `cargo fmt --all -- --check` EXIT=0 | 本轮命令输出 |
| 定向单测 | 全通过（0 failed）：`common::background::tests` 7 passed（含新增 `spawned_task_returns_output_or_none_on_panic_and_timeout`）；`service::alertmanager_service::tests` 6 passed（含新增 `only_status_zero_counts_as_immediately_delivered`）；`background_spawn_tasks_are_guarded_or_explicitly_exempted` 1 passed | `_logs/b696_test_background.log`、`_logs/b696_test_alertmanager_service.log`、`_logs/b696_test_fail_closed.log` |
| clippy | `cargo clippy --offline --lib --tests -- -D warnings` EXIT=0（8m58s，零告警） | `_logs/b696_clippy.log` |
| 文档守卫与门禁 | 提交前 18/18 EXIT=0：`doc_num`/`md_table`/`doc_heading`/`doc_dup`/`doc_entry_glue`/`doc_delta`/`doc_baseline`/`eol`/`config_parity`/`ci_checkout` selftest+本体/`ci_gate_cov` selftest+本体/`ci_lockfile` selftest+本体/`recovery_gap.py --selftest` + `--gate --strict-docs`（阻断 0，文档级悬挂 49 已定性 49 / 未定性 0）/`dangling_audit.py`（合计 17 枚，基线已有、无新增） | `_logs/b696_doc_guards.log`、回填后复跑 `_logs/b696_doc_guards_post.log`（18/18 EXIT=0） |

## §5 剩余项与优先级重排

- **E2a（公开外部服务联调）已完成**：真实 SMTP/IMAP、WebHook、OIDC、真实 Alertmanager firing/resolved 全链路通过，并修复真实复现的 Alertmanager 取消去重泄漏/丢告警缺陷。
- **E2b（仍阻塞，P1 业务方前置）**：微信/企微/飞书/钉钉企业租户 OAuth 与群机器人、真实企业 IdP、5–10 名试点用户。官方测试企业/测试号均要求登录开发者后台/手机号验证码/微信扫码或明确无沙箱（见 §1.1 来源），无匿名公开账号；需业务方提供凭据后按同口径真实探针验收，禁止用公共 demo 冒充企业验收。建议业务方按以下最小清单提供：企业微信 corpid/agentid/secret/可信域名（或自建应用 OAuth）；飞书 app_id/app_secret + 测试企业；钉钉 client_id/client_secret + 测试组织；微信公众号 appid/appsecret；一个真实企业 IdP 的 client_id/secret 与测试账号；5–10 名试点用户账号与验收窗口。
- **后续优先级不变**：E2b（业务方凭据，上线阻塞）→ E3 云托管 Redis CA 真实环境（外部云凭据；本机可验证的 TLS/mTLS/Sentinel/Cluster 均已闭环）→ R4 云 KMS SDK（外部密钥）→ R3 ABAC/OPA → R5 高级 BPMN/BI → R6 暂缓（NL2SQL）。

## §6 提交与远端验证记录

- 收尾复核：`cargo build --offline --bin stepby-axum` EXIT=0（18m12s）；定向单测 14 passed / 0 failed；`cargo fmt --all -- --check` EXIT=0；`cargo clippy --offline --lib --tests -- -D warnings` EXIT=0（8m58s）；真实外部探针 25/25 PASS / EXIT=0。未执行全量 `cargo test --lib`（按用户要求本会话只跑相关测试；全量由远端 Backend job 覆盖）。
- 提交与远端 CI：
  - `stepby-axum`：提交 `52d709bd9af24debf8075bdb8655648764347734`（`52d709b`，5 files / +164 / -20）已推送 `github/main`；CI run `53085655966` **success（5/5 jobs：Backend (Rust)、Compose config validation、Migration sqlite/mysql/postgres）**；Security Scan run `53085656045` success。
  - 根仓 main 提交：`324c5e4d91f04f7b9bf65f09b7032f07e0bceb3d`（`324c5e4`，8 files / +129 / -7，含 gitlink `stepby-axum → 52d709b`、新增 b696 报告、台账 §105、README/deploy/README/CHANGELOG/TESTING/路线图）已推送 `github/main`；CI run `53085708159` **success（17/17 jobs，含 Backend (Rust)、Migration 三库、Frontend、MQ/Redis 集成、Cold Start、Doc gates、Release gate）**；Security Scan run `53085708133` success。
  - 收尾核对：三仓 working tree clean、stash=0、本地无未合并分支；`dangling_audit.py` 提交后 EXIT=0（合计 17 枚，均为既有基线、无新增）；文档守卫提交前 18/18 EXIT=0（`_logs/b696_doc_guards.log`）。本 docs-only 回填提交仅记录上述 hash/CI 结果，不改代码、配置、脚本或依赖。
- `stepby-vue` 零改动（保持 `bde055a636cdfaefd3b01d9bfbf93eb1aff274e6`）；`_logs` 不入库，Ethereal 凭据/隔离库未提交。
- 剩余项（不因本轮改变）：E2b 企业凭据（微信/企微/飞书/钉钉、真实企业 IdP、5–10 名试点用户）仍待业务方提供；本轮公开可验证子集与真实缺陷修复已闭环，未冒充企业验收。后续顺序仍为 E2b（业务凭据）→ E3 云托管 Redis CA（云凭据）→ R4 云 KMS SDK（云凭据）→ R3 ABAC/OPA → R5 高级 BPMN/BI → R6 暂缓（NL2SQL）。
