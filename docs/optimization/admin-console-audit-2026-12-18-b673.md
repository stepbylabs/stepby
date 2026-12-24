# b673 · 登录风险自适应认证（P3 能力型增强）

> 轮次：b673（2026-12-24）｜范围：`stepby-axum` 后端风险评分/策略与三条登录链路接线、配置/文档/测试；`stepby-vue` 零改动。
> 约束：默认 `off` = 现状（不查历史登录、不评分、零行为变更）；不新增数据表、不引入新依赖、不 mock；每条登录链路真实走通。

## 1. 核查、方案比较与落地

### 1.1 缺口与方案选型

| 候选 / 缺口 | 核查结论 |
| --- | --- |
| P3 剩余候选：风险自适应认证（本轮采用） | 仓内已有 `[risk_control]` 集成点（`login_ua_filter` / `login_geo_alert`）与 `sys_logininfor` 登录历史，具备纯本地、可验证、默认关闭的落地条件；可真实覆盖密码 / WebAuthn / OAuth 三条登录链路，不需外部凭据或新依赖 |
| gRPC OTLP | 需 tonic/h2/prost 等新依赖，当前离线环境无法真实验证；弃 |
| 云 KMS | 无本地云凭据，且已有 env/file/vault + CSI 等密钥路径；无法做真实凭据闭环；弃 |
| ABAC / OPA | 侵入全鉴权链与数据权限模型，改动面与回归成本超过本轮一小时量级；弃 |
| 高级 BPMN / BI | 属于全新子系统，超出单项半小时至一小时约束；弃 |

**采用方案**：在既有风控内核旁新增**登录风险评分 + 自适应策略**，不造新引擎/新存储/新表：
- 纯内核（`common/risk_control.rs`）负责证据 → 分数/因子 → 处置动作，不读时钟、不查库，单测可逐信号证伪；
- 服务层（`service/auth_service.rs`）只负责从本租户 `sys_logininfor` 取数、落地留痕/拒绝；
- 配置（`settings.rs` 的 `RiskControlConfig`）新增 3 个字段，默认 `off`；关闭态零查询、零额外日志、零行为变化。

### 1.2 评分信号、策略矩阵与落地位置

| 风险信号 | 权重 | 判定口径 |
| --- | --- | --- |
| 回看窗口内失败登录次数 | 8 分/次，最多计 5 次（封顶 40） | 本租户同用户名 `sys_logininfor.status="1"` 且 `login_time >= now-window` |
| IP 变化 | 20 | 本次 IP 与本租户同用户名最近一次成功登录 `ipaddr` 不同（任一侧为空不判定） |
| 浏览器变化 | 15 | 本次解析出的浏览器与最近成功登录 `browser` 不同（任一侧为空/Unknown 不臆造） |
| OS 变化 | 10 | 本次解析出的 OS 与最近成功登录 `os` 不同（同上） |
| 粗粒度异地 | 25 | 复用既有 `geo_alert(..., Alert, 上一跳, 本次)`，只按国家+省份判定；任一侧未知不判定 |
| 异常时段 | 10 | 本地时间 00:00-05:59 |

总分封顶 100；阈值默认 50（配置 1..=100 钳制），回看窗口默认 30 分钟（1..=1440 钳制）。无任何信号时总分 0、无因子；无历史成功登录时不会因"没有基线"产生 IP/浏览器/OS/异地变化分。

| `login_risk_mode` | 分数 < 阈值 | 分数 ≥ 阈值：密码入口（未通过 TOTP） | 分数 ≥ 阈值：密码入口（已通过 TOTP） | 分数 ≥ 阈值：WebAuthn / OAuth |
| --- | --- | --- | --- | --- |
| `off`（默认 = 现状） | 放行、不查库 | 放行、不查库 | 放行、不查库 | 放行、不查库 |
| `monitor` | 放行、不留痕 | 放行 + WARN + 成功日志写入 `score=/factors=` | 同左 | 同左 |
| `enforce` | 放行 | **403 + 失败登录日志**（要求先完成双因素认证） | 放行 + WARN + 成功日志留痕 | 放行 + WARN + 成功日志留痕（本身已是强多因素） |

**实现位置**：
- `src/config/settings.rs`：`LoginRiskMode`（`Off`/`Monitor`/`Enforce`，非法值 WARN 回落 `Off`）、`LOGIN_RISK_MODES`、阈值/窗口常量、`RiskControlConfig` 3 字段与 `risk_mode()/risk_threshold()/risk_window_minutes()`；`Default` 与 `config.toml.example` 同步。
- `src/config/config_schema.rs`：由 `python scripts/config_parity_scan.py --emit-schema` 重生成，已知路径 223 → **226**（+3），开放前缀仍为 1（`features`）。
- `src/common/risk_control.rs`：`LoginRiskEvidence`、`LoginRiskPath`、`LoginRiskAssessment`、`LoginRiskAction`、`login_risk_assessment()`、`login_risk_action()`；新增 4 条单测（空证据 0 分、权重/封顶/因子顺序、动作矩阵、模式解析与阈值/窗口钳制）。
- `src/repository/sys_logininfor.rs`：抽取 `find_latest_success()`（`status="0"` + 用户名 + 租户，按 `login_time DESC, info_id DESC`），`find_latest_success_location()` 委托复用；新增 `count_failures_since()`（`status="1"` + 用户名 + 租户 + `login_time >= since`）。
- `src/service/auth_service.rs`：新增 `enforce_login_risk()`（取数、评分、WARN、失败日志、403）；`verify_totp_if_enabled()` 返回 `Result<bool, ServiceError>`（是否已通过 TOTP，供策略判断）；密码 / WebAuthn / OAuth 三条成功路径均接线并合并异地与风险两类审计说明（`combine_login_notes`）；`finalize_login` 参数由 `geo_note` 改为更准确的 `audit_note`（关闭态仍为 `None`，成功日志文案逐字节不变）。
- `locales/zh-CN.yml` / `locales/en-US.yml`：新增 `error.auth.risk_step_up_required`、`log.auth.risk_prefix`、`log.auth.risk_step_up_required` 三组双语键。
- `src/integration_tests/login_risk.rs` + `mod.rs`：3 条真实 `/login` HTTP 集成测试（enforce 403 + 失败日志、monitor 放行 + 风险留痕、off 零改动）。

### 1.3 同类横向检索（四维）

- **同判据**：全仓 `finalize_login` 调用点共 3 处（密码 `login`、`finalize_webauthn_login`、`oauth_finalize_login`），本轮全部接入；WebAuthn handler 在 `finalize_webauthn_login` 前调用 `verify_totp_for_webauthn_login`（内部委托 `verify_totp_if_enabled`，签名适配为忽略布尔返回值）；OAuth 无本地 TOTP 校验，按外部 IdP 强认证处理；`unlock_screen` 是已登录会话的屏幕解锁而非新会话签发，未接线并在文档说明；无第 4 个登录发 token 入口。策略判定只在 `login_risk_action()` 一份，服务层不复制阈值/入口分支。
- **同入口**：`verify_totp_if_enabled` 是唯一 TOTP 校验入口，改为返回是否通过后密码与 WebAuthn 两条路径均受益且不会绕过 TOTP；`find_latest_success` 是最近成功登录的唯一查询，异地告警与风险评分共用同一租户隔离和排序口径（`find_latest_success_location` 不再另写查询）；`count_failures_since` 只统计 `status="1"`，不会把成功日志误算为失败。
- **同配置**：`RiskControlConfig::default()`、`config.toml.example`、`config_schema.rs` 三处字段名/默认值一致（`login_risk_mode=off`、`login_risk_threshold=50`、`login_risk_window_minutes=30`）；非法 mode 回落 `off` 并 WARN，阈值/窗口越界在访问器钳制；关闭态 `enforce_login_risk` 首行返回 `Ok(None)`，不执行任何仓储查询。`config_parity_scan.py --gate` 已通过。
- **同基础设施**：不新增数据库表/迁移/Redis 键/依赖；复用 `sys_logininfor` 既有索引字段与 `[risk_control]` 配置段；历史查询失败按不评分降级并打 WARN（登录日志是补充防线，不因审计表抖动造成全体登录 503；验证码/限流/失败锁定/TOTP 仍独立生效）；`stepby-vue` 无任何 API/DTO/UI 变更，错误以既有 403 JSON 返回，前端现有错误展示可直接呈现。

### 1.4 实测问题与处置

- **集成测试首跑 3 failed**（`_logs/b673_login_risk_it.log`）：三条用例均在建 `TestContext` 时 Redis 连接超时（本机 6379 无监听，测试 harness 的 `dotenvy` 会读取 `stepby-axum/.env` 的 `REDIS_PASSWORD`）。按 b672 同口径以 `.env` 中同值密码启动一次性容器 `stepby-test-redis-b673`（`redis:7-alpine --requirepass <同值>`，映射 `127.0.0.1:6379`），轮询 `redis-cli ping` 就绪后重跑 **3 passed / 0 failed / 0 ignored（5.54s，`_logs/b673_login_risk_it2.log`）**。非代码缺陷；临时容器收尾移除。
- **首轮单测编译 2 处 E0063**：新增单测构造 `LoginRiskEvidence` 未写全字段，补 `..Default::default()` 后风险内核 10 项测试全过（`_logs/b673_risk_unit.log`）。
- **Clippy 首跑 1 处 `useless_conversion`**（`_logs/b673_clippy.log`，首跑 EXIT=101）：`src/common/risk_control.rs` 中 `u32::from(evidence.recent_failures.min(5))` 对同类型 `u32` 做多余转换；去掉 `u32::from(...)`（语义不变，纯机械修复）后 `cargo clippy --offline --lib --tests --bins -- -D warnings` EXIT=0（10m14s，`Finished dev profile`，`_logs/b673_clippy.log/.exit`）。修复后重新执行格式检查、11 项手工守卫、文档门禁与全量回归（见 §2）。

## 2. 测试、门禁与验证

- 风险内核定向单测：`cargo test --lib --offline risk_control` **10 passed / 0 failed / 0 ignored**（模块总数；新增 4 条，`_logs/b673_risk_unit.log`）。
- 集成测试：`cargo test --lib --offline integration_tests::login_risk::` **3 passed / 0 failed / 0 ignored（5.54s，`_logs/b673_login_risk_it2.log`）**。三条用例使用真实 `TestContext` + 真实 `POST /login`（含不同 peer IP / User-Agent）：enforce 高风险纯密码 403 且失败日志可统计、monitor 高风险放行且成功日志含 `score=/factors=` 与 `new_ip/new_browser/new_os`、off 即使阈值设 1 仍成功且无风险留痕。
- 配置对账：`python scripts/config_parity_scan.py --gate` EXIT=0（结构体 44 / 代码侧键 **226** / 模板键 **198** / 模板段 41 / 值不可判定 95，已知路径 226 / 开放前缀 1）。
- 全量后端：临时密码 Redis 容器 `stepby-test-redis-b673`（密码同 `stepby-axum/.env` 的 `REDIS_PASSWORD`）下 `cargo test --lib --offline`：首跑 **3721 passed / 0 failed / 1 ignored（483.83s，EXIT=0，`_logs/b673_full_backend.log/.exit`）**；Clippy 机械修复（删多余 `u32::from`，语义等价）后重跑 **3721 passed / 0 failed / 1 ignored（512.16s，EXIT=0，`_logs/b673_full_backend2.log/.exit`）**；相对 b672 3714 passed **+7 / 消失 0**（4 单测 + 3 集成测试）。
- 格式 / Clippy / 静态 / 守卫 / 文档门禁 / Graphify：`cargo fmt --all -- --check` EXIT=0（`_logs/b673_fmt.log/.exit`）；`cargo clippy --offline --lib --tests --bins -- -D warnings` EXIT=0（10m14s，Finished dev profile，`_logs/b673_clippy.log/.exit`）；静态矩阵 39 节全部 EXIT=0（`_logs/b673_static_audits.log`，含 ts_export_audit）；11 项手工守卫提交前全部 EXIT=0（`_logs/b673_manual_guards.log`）；提交后复跑 10 项 EXIT=0，`doc_delta_guard` 因无未提交 .md 差异按设计返回 EXIT=2（无可判对象，记录于 `_logs/b673_manual_guards_post.log`）；文档门禁 `python scripts/run-gates.py --only doc --log _logs/b673_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0（177s）**；Graphify `graphify update .` EXIT=0（`_logs/b673_graphify.log`：51946 nodes / 109182 edges / 1873 communities，graph.html aggregated 1873 community nodes / 8231 cross-community edges）。
- 文档占位符扫描、三仓状态与悬挂审计：文档占位符扫描（收尾补提交后）0；三仓 clean / stash 0 / gitlink 与子仓 HEAD 一致；悬挂提交前后均 20 枚既有基线无新增（root 14 / stepby-axum 6 / stepby-vue 0）；临时容器 `stepby-test-redis-b673` 已移除，`docker ps` 仅剩生产容器。

## 3. 影响面、文档与未验证边界

- 文档同步：`CHANGELOG.md` 顶部 b673 条目；`deploy/README.md` 风控集成点表新增 3 行并写清 `enforce` 前置条件与降级口径；`stepby-axum/docs/testing-guide.md` 追加 b673 测试口径附录；主台账 `docs/optimization/admin-console-audit-2026-12-18.md` §82。
- 代码影响面：`settings.rs` / `config_schema.rs` / `risk_control.rs` / `sys_logininfor.rs` / `auth_service.rs` / 双语 locale / 集成测试；无迁移、无新依赖、无前端改动（沿用 b670 前端基线 470 files / 4242 tests）。
- 未验证边界：未接真实外部 OAuth IdP 与真实硬件 Passkey 跑高风险放行（由既有 WebAuthn/OAuth 集成测试与策略单测组合覆盖）；未在浏览器端做 TOTP 绑定后高风险登录的端到端手工验收（后端错误码沿用既有 403 结构，前端无需改动）；真实 PG/MySQL 上的 `sys_logininfor` 风险查询未在本机重跑（SQL 由 SeaORM 跨库谓词生成，SQLite 集成测试覆盖执行路径）；GitHub 远端 CI（根仓无远端）未触发。
- `enforce` 启用前置条件（已在 README 与模板注释标明）：目标用户须先在可信环境完成 TOTP 绑定；否则其高风险纯密码登录会被拒绝并写入失败日志，管理员可临时切回 `monitor` 或 `off` 放行后引导绑定。历史登录查询失败时按不评分降级并 WARN，不阻断登录。

## 4. 三仓提交与收尾

- 三仓提交（b673）：stepby-axum `b6cd4c45e4f203eb61b14720cb578955d48e8ec0`（主实现 `70840f7af9a8c38611b26531e09a185b5b504de5` + testing-guide 末尾空行清理 `b6cd4c4`）、stepby-vue 无变更（保持 b671 HEAD `1f27969d54f6fbbec408e2ef606006fe21c3a29b`）、root 主提交 `52d72b7c4cfbc7b664e5108b021b00f8df489252` + 收尾哈希记录与守卫口径补记提交（三仓 clean / stash 0 / gitlink 与子仓 HEAD 一致，核验 `_logs/b673_git_verify.log`）。
- 悬挂审计：提交前 `_logs/b673_dangling_pre.log` 合计 20 枚既有基线无新增（root 14 / stepby-axum 6 / stepby-vue 0）；提交后 `_logs/b673_dangling_post.log` EXIT=0，合计 20 枚无新增（root 14 / stepby-axum 6 / stepby-vue 0），archived 433 枚逐枚核对；archived 433 枚逐枚核对。
- 临时容器 `stepby-test-redis-b673` 收尾移除；生产容器、主库与 8080 零触碰；文档占位符扫描（收尾补提交后）0；不执行远端 push（root 无远端，axum 本地按既定策略不 push）。
