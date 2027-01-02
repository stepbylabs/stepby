# b709 外部阻塞项与试点准入实操手册（2027-01-02）

本手册面向业务方/运维/实施同学，把 E2b（企业通道与试点用户）、E3（云托管 Redis TLS）、R4（真实 Vault 外部密钥）与 G7（真实 LLM 问数）从“缺少凭据无法验证”推进到**可一条命令核验、失败可定位、边界不冒充**的状态。所有探针均为真实出站/真实服务调用，不使用 mock/占位；缺凭据时明确 `BLOCKED`，不伪造通过。

## 1. 当前状态总览

| 项 | 本轮结果 | 证据 | 仍缺什么 |
| --- | --- | --- | --- |
| G7 真实 LLM 端到端问数 | **19/19 PASS**（本机真实 Qwen2.5-1.5B-Instruct GGUF + node-llama-cpp OpenAI 兼容推理） | `_logs/b709_g7_results.json`、`_logs/b709_g7_probe3.log` | 无本机阻塞；生产仍建议用企业真实模型端点做质量/容量评估 |
| R4 外部密钥 Vault 真实联调 | **15/15 PASS**（HashiCorp Vault v2.2.3 真实 dev TLS + KV v2 + token_file；含重启解密/换错 key fail-closed/错 token 403/错 CA/不可达） | `_logs/b709_r4_results.json`、`_logs/b709_r4_probe2.log` | 云 KMS 原生 SDK provider 仍属 P3（本项验证的是既有 `provider=vault`） |
| E2b 企业通道与试点用户 | 探针工具已入仓；厂商公开测试企业 `gettoken` **1 项真实 OK**，其余 **7 项 BLOCKED** | `_logs/b709_e2b_probe.json`、`_logs/b709_e2b_probe.log` | 业务方提供真实企微/飞书/钉钉/公众号/OIDC 凭据、群机器人 webhook、5–10 名试点用户与验收窗口 |
| E3 云托管 Redis TLS | 探针工具与容器化真实验证已入仓；本机真实 Docker Redis TLS 正向 **9/9**、拒绝场景 **4/4**；缺云连接串时返回 `BLOCKED` | `_logs/b709_e3_local_tls_probe.json`、`_logs/b709_e3_probe_blocked.log` | 云厂商 Redis TLS 地址、CA 文件与账号密码（或可用的云实例测试环境） |
| R3 ABAC/OPA | 复核后建议**本轮不落地半成品引擎**，保留统一策略决策扩展点与影子评估立项门槛 | `docs/optimization/r3-r5-positioning-review-2027-01-02.md` | 产品/安全给出属性模型与策略用例后按 `off → shadow → enforce` 立项 |
| R5 高级 BPMN/BI | 复核后建议**本轮不落地 XL 子系统**，保留流程事件/数据集只读集成点建议 | 同上 | 独立产品立项、元素/数据源清单与资源排期 |

## 2. E2b：企业通道与试点用户

### 2.1 当前代码能力边界（避免承诺不存在的通道）

- 第三方登录/OAuth provider 枚举：`github` / `gitee` / `wecom` / `oidc`（`stepby-axum/src/service/sys_oauth_service.rs`）。
- 消息通道枚举：`email` / `sms` / `site` / `wecom_robot` / `dingtalk_robot`（`stepby-axum/src/service/sys_msg_service.rs`）；群机器人出站实现见 `src/service/im_robot_provider.rs`（企微/钉钉 webhook，含钉钉加签与 SSRF 防护）。
- **飞书/钉钉/微信公众号没有实现用户 OAuth 登录**；试点若需企业单点登录，优先选择**企业微信**或**标准 OIDC 企业 IdP**。飞书/钉钉/微信公众号探针只验证其应用凭据/令牌接口可连通，不冒充已支持的登录通道。

### 2.2 厂商公开测试凭据能证明什么

- 微信开放文档公开的固定企微测试企业账号（仅用于小程序 `code2session` 调试场景，来源 `https://developers.weixin.qq.com/miniprogram/dev/devtools/qywx-dev.md`）已在探针 `--wecom-official-test` 中经 env 注入用于 `GET /cgi-bin/gettoken`：实测 `errcode=0`、`expires_in=7200`、`token_len=214`。
- 探针源码不内嵌该 secret：需从上述文档取得 corpid/secret 后经 `STEPBY_E2B_WECOM_CORP_ID`/`STEPBY_E2B_WECOM_CORP_SECRET` 环境变量注入并显式加 `--wecom-official-test`（报告标记 `scope=vendor_public_test_credential`；避免 gitleaks 把公开测试凭据误判为真实密钥泄露）。
- 该凭据 **只能证明** 本机出站网络/DNS/HTTPS/响应解析与企微 `gettoken` 协议连通；**不能**证明企业应用可见范围、消息发送、OAuth 回调、试点用户登录验收。探针在报告中标记 `scope=vendor_public_test_credential`，不会当成企业验收通过。
- 公开调研结论：钉钉官方文档无匿名沙箱（需建测试应用/体验组织）；飞书测试企业需登录开发者后台并手机验证码；微信公众号测试号需扫码；Redis Cloud Free 套餐不支持 TLS，需付费/云厂商 Redis TLS 实例并下载 CA；未找到可匿名使用且可写键的公开云 Redis TLS 端点。

### 2.3 业务方需要提供的凭据（按试点实际选用的通道提供，不必全选）

| 通道 | 环境变量 | 真实验收命令触发点 | 备注 |
| --- | --- | --- | --- |
| 企业微信 OAuth/应用 | `STEPBY_E2B_WECOM_CORP_ID`、`STEPBY_E2B_WECOM_CORP_SECRET`、可选 `STEPBY_E2B_WECOM_AGENT_ID` | `scripts/verify_b709_e2b_external_channels.py` 的 `wecom_oauth_token`（有 agent_id 时追加真实 `agent/get`） | 试点登录主推通道 |
| 企业微信/钉钉群机器人 | `STEPBY_E2B_WECOM_ROBOT_WEBHOOK` 或 `STEPBY_E2B_DINGTALK_ROBOT_WEBHOOK`（钉钉加签可选 `STEPBY_E2B_DINGTALK_ROBOT_SECRET`） | 探针默认只校验已配置（SKIPPED）；显式加 `--send-test-message` 才会真实发一条群消息 | 会产生真实群消息，请先在测试群执行 |
| 飞书自建应用 | `STEPBY_E2B_FEISHU_APP_ID`、`STEPBY_E2B_FEISHU_APP_SECRET` | `tenant_access_token/internal` 真实换取令牌 | 仅令牌连通；OAuth 登录未实现 |
| 钉钉应用 | `STEPBY_E2B_DINGTALK_CLIENT_ID`/`_SECRET`（或 `APP_KEY`/`APP_SECRET`） | `v1.0/oauth2/accessToken` 真实换取令牌 | 仅令牌连通；OAuth 登录未实现 |
| 微信公众号 | `STEPBY_E2B_WECHAT_APP_ID`、`STEPBY_E2B_WECHAT_APP_SECRET` | `cgi-bin/stable_token` 真实换取令牌 | 仅令牌连通；OAuth 登录未实现 |
| 企业 OIDC IdP | `STEPBY_E2B_OIDC_ISSUER`（可选 `CLIENT_ID`/`CLIENT_SECRET` 记录完整性） | 拉取 `/.well-known/openid-configuration` 并校验 issuer/端点均为 HTTPS | 与 E2a Duende demo 不同，这里要求企业真实 IdP |
| 试点名单 | `STEPBY_E2B_PILOT_USERS`（逗号分隔 5–10 个账号/标识） | 仅核对人数规模 | 不代表已完成登录/业务试点验收 |

命令（在仓库根目录执行，输出只打印令牌长度不打印明文）：

```powershell
$env:STEPBY_E2B_WECOM_CORP_ID = "<测试企业 corpid>"
$env:STEPBY_E2B_WECOM_CORP_SECRET = "<应用 secret>"
$env:STEPBY_E2B_WECOM_AGENT_ID = "<可选 agentid>"
$env:STEPBY_E2B_WECOM_ROBOT_WEBHOOK = "<可选 群机器人 webhook>"
$env:STEPBY_E2B_OIDC_ISSUER = "<可选 企业 IdP issuer>"
$env:STEPBY_E2B_PILOT_USERS = "u001,u002,u003,u004,u005"
python stepby-axum/scripts/verify_b709_e2b_external_channels.py --send-test-message --out _logs/b709_e2b_probe_enterprise.json
```

退出码：`0` = 至少一项真实 OK 且无 FAIL；`1` = 有真实 FAIL；`2` = 全部 BLOCKED/SKIPPED（仍缺凭据）。
试点准入验收仍需业务方在浏览器完成：OIDC/企微授权回调登录、自动建用户/绑定、消息通道实际送达、5–10 名试点用户名单核对与验收记录；本探针不替代浏览器验收。

## 3. E3：云托管 Redis TLS 一条命令验证

### 3.1 探针能力

`stepby-axum/scripts/verify_b709_e3_cloud_redis_tls.py`：

- 读取与 Rust `#[ignore]` 集成测试 `db::redis::tests::redis_tls_it_real_handshake` 完全相同的 `STEPBY_REDIS_TLS_IT_*` 环境变量约定；
- 直接按 `verify_full`/`url`/`disable` 做真实 TLS 1.2+ 握手、CA/主机名校验、可选 mTLS（同时提供 `_CERT_FILE` 与 `_KEY_FILE`）、真实 Redis `AUTH`（支持 URL 用户名+密码）、`PING`、`SELECT`、`SET/GET/DEL`；
- `EXPECT=reject` 时确认确实拒绝且满足 `_EXPECT_MAX_MS` 预算（Rust 稳定诊断码由 `--run-rust-test` 的 Rust 集成测试断言，不伪造）；
- `--run-rust-test` 追加执行生产 `init_redis` 链路的 `cargo test --locked --offline --lib db::redis::tests::redis_tls_it_real_handshake -- --ignored --nocapture`；
- 不打印密码或完整连接串；缺 `STEPBY_REDIS_TLS_IT_URL` 明确输出 `BLOCKED` 并退出 2。

### 3.2 业务方/运维提供云实例后执行

```powershell
$env:STEPBY_REDIS_TLS_IT_URL = "rediss://:<password>@<cloud-redis-host>:<port>/0"
$env:STEPBY_REDIS_TLS_IT_MODE = "verify_full"
$env:STEPBY_REDIS_TLS_IT_CA_FILE = "D:/path/to/cloud-redis-ca.pem"
$env:STEPBY_REDIS_TLS_IT_CERT_FILE = ""   # mTLS 时填
$env:STEPBY_REDIS_TLS_IT_KEY_FILE = ""    # mTLS 时填
$env:STEPBY_REDIS_TLS_IT_EXPECT = "ok"
python stepby-axum/scripts/verify_b709_e3_cloud_redis_tls.py --run-rust-test --out _logs/b709_e3_cloud_probe.json
```

### 3.3 本轮真实容器验证证据（非云实例，不冒充云 CA 通过）

- 使用根仓 `scripts/redis_it_ci.sh up` 启动隔离的 `b709-redis-it` 真实 `redis:7-alpine` TLS 容器（端口 17479/17480/17481，避免触碰其它窗口的生产容器）；
- 证书补齐 SKI/AKI（`scripts/redis_it_ci.sh` 生成的 CA/服务端/客户端/错主机名证书加入 `subjectKeyIdentifier=hash` 与 `authorityKeyIdentifier=keyid,issuer`，满足 OpenSSL 3.5 / Python 严格校验），`bash -n scripts/redis_it_ci.sh` EXIT=0；
- 探针正向真实 TLS 1.3 + `AUTH`/`PING`/`SELECT`/`SET`/`GET`/`DEL` → **9/9 PASS**（`_logs/b709_e3_local_tls_probe.json`，handshake 60ms，TLS_AES_256_GCM_SHA384）；
- `EXPECT=reject` 对未监听端口 → **4/4 PASS**（`_logs/b709_e3_probe_reject.log`）；
- 追加 `--run-rust-test` 走生产 `init_redis` 的 `redis_tls_it_real_handshake` → **10/10 PASS**（`E3_SUMMARY status=OK ok=10 fail=0`，Rust 用例 1 passed / 0.17s，`_logs/b709_e3_local_tls_probe_rust2.log`）；
- 缺云连接串时 `python stepby-axum/scripts/verify_b709_e3_cloud_redis_tls.py` → 输出 `BLOCKED`、退出码 2。

## 4. R4 / G7 复现说明

- R4：`scripts/verify_b709_r4_vault.py` 需搭配已运行的官方 HashiCorp Vault 2.2.3 dev TLS 服务（`-dev-tls -dev-tls-cert-dir=...`），前置准备 Vault 二进制、证书目录、token 文件；脚本会从 `stepby-axum/data/stepby.db` 复制隔离库到 `_logs/b709_r4_run`，使用 `stepby-axum/target/debug/stepby-axum.exe` 完成 15 项真实断言（含 Vault 外部密钥解析、信封加密、重启解密、换错 key/错 token/错 CA/不可达 fail-closed）。
- G7：`scripts/verify_b709_g7_real_llm.py` 需先运行本机真实 LLM OpenAI 兼容服务（`_logs/b709_tools/llm/openai_real_llm_server.mjs`，真实 Qwen2.5-1.5B-Instruct GGUF + node-llama-cpp，监听 `127.0.0.1:18090`）；脚本会准备隔离库与配置（密钥按生产 `enc3:k1` 信封格式封装，不放宽 PUT `/system/aiConfig` 对 `127.0.0.1` 的 SSRF 校验），完成 19 项真实断言（配置读取/连通测试/表结构/非流式问数/历史/SSE 流式/DB 留痕）。
- 两者均已使用本轮最新编译的 `stepby-axum.exe` 跑通：R4 15/15、G7 19/19。

## 5. R3 / R5 结论

详见 `docs/optimization/r3-r5-positioning-review-2027-01-02.md`：按“开源中后台、大而全、按需配置、提供集成点/开关、禁止空壳”的定位，本轮不落地 ABAC/OPA 引擎、BPMN 2.0 引擎或完整 BI 子系统，也不新增空配置开关；保留后续立项的统一策略决策扩展点、流程事件与数据集只读集成点方案及触发条件。
