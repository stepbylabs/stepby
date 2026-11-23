# 质量批次 b278（2026-11-23）

- **轮次**：第 51 轮·变化面轮（全量断面 b267；全量触发点 b280，本轮不跑全量）
- **扫描方式**：三路并行深审（Explore×3，very thorough），本轮轮换新方向 AH/AI/AJ：
  AH 前端可访问性/表单语义/数据呈现；AI 后端配置语义/部署边界/方言差异；AJ 测试基建与文档一致性。
  前序已审族不再扫描。
- **前置**：起点三仓干净（b277 终态 `595722b`）、悬挂 22 枚无新增、基线门禁 18/18 EXIT=0。
- **补充指令**：用户明示"不设观察项——有问题即分析、必要即修、当前会话完成"，故 AI-2 / AJ-01 两个初判不立项候选经复查后**全部纳入本轮修复**。

## 1. 落地项

### 后端（stepby-axum）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| AI-1 | `config/settings.rs` 的 `PERMISSION_DENY_BY_DEFAULT` env 开关用 `v == "true" \|\| v == "1"` 解析——运维在 K8s Secret / CI 里写大写 `TRUE`（合法且常见）会被判 false，把 fail-closed 安全开关**静默降级成 fail-open**；更严重的是 `router/mod.rs` 的 fail-closed 告警只在 true 分支打印，降级后无任何信号。同处 `SSO_ENABLED`/`SCIM_ENABLED` 同形态；对照组 `DOCS_ENABLED` 早已用 `eq_ignore_ascii_case` | 新增模块级 `env_bool(name)` 单一事实源（`trim` + 大小写不敏感 + `true`/`1` 为真），四处 env 开关（PERMISSION/SSO/SCIM/DOCS）统一接入；真值表测试 `env_bool_switches_are_case_and_whitespace_insensitive`（6 真值 + 6 假值 × 3 开关） | P1 |
| AI-2 | helm `deployment.yaml` 的 `readinessProbe` 与 `livenessProbe`/`startupProbe` **全指向 `/health`**——`/health` 是 liveness/诊断语义（DB DOWN 仍返回 200，body 里报 `status: DEGRADED`），K8s httpGet 探针只看 HTTP code、读不到 body 字段 ⇒ DB 断连时坏实例**不被摘流**，请求持续打到无法服务的实例 | 后端新增 `/ready`（免鉴权、实时探测不读 `/health` 的 5s 缓存；DB/共享态任一非 UP ⇒ 503 ⇒ 摘流，全 UP ⇒ 200）；`ready_status_code` 纯函数 + 真值表测试；`probe_core_status` 从 `core_status` 抽出（后者保留 5s 缓存供 `/health`）；`public.rs` 注册路由、`handler/mod.rs` 导出；helm `readinessProbe.path` 改 `/ready`，liveness/startup 保持 `/health`（防 DB 抖动雪崩） | P2（可用性） |

### 根仓：门禁与文档

| 编号 | 缺陷 | 修复 |
|---|---|---|
| AI-2 配套门禁 | 探针接线"写了没接线"无人守卫（b276 nginx 同族） | 新增 `scripts/probe_path_audit.py`（readiness=/ready、liveness/startup=/health、后端 `/ready` 已接线且用 `ready_status_code`；7 个 selftest 正反用例）；`run-gates.py` 注册 `probesynth`/`probe` 两把 ⇒ 门禁 117→119；AGENTS.md:1044 / TESTING.md:301 计数同步 |
| AJ-01 | 批次号 `b217` **一号两账**：11-20 台账号（起点 `504d302`）与 11-21 台账（起点 `cb35bbf`）立项清单完全不同；32 处源码注释 `b217 F1/F2/A1/B1` 只存在于后者，按号检索会迷路；b270"b227 号段不存在"陈述未交代这一层 | 两份 b217 台账头部各加"一号两账辨析"（列起点、主题、Finding 归属、成因）；b270 编号说明补 b278 回注。不重命名文件（32 处注释 + 4 条 commit subject 已引用，重编破坏引用） |

## 2. 同类横向检索（四维度铁律）

- **AI-1 族**（env 布尔解析）：
  - ① 同一判据副本：全仓 `== "true"` 5 处——settings.rs 三处（已修）+ `ip_location_service.rs:277`（解析 `sys_config` 表值，写入侧 UI 规范化）+ `storage/s3.rs:274`（解析 S3 XML `<IsTruncated>true</IsTruncated>`，协议小写）——后两者为"结构化来源规范字面量"，非用户手写 env，非同族。对照组 `eq_ignore_ascii_case("true")` 9+ 处，证明大小写不敏感是本仓既定口径。
  - ② 同一入口：四开关均在 `Settings::apply_env_overrides`，一处工具全覆盖；env→config→middleware 三层口径一致，只动解析层。
  - ③ 无 UI。④ `env_bool` 新增、仅四处调用，未来新开关接入即自动归一。
- **AI-2 族**（健康探针接线）：
  - ① 同一判据副本：全仓 `readinessProbe`/`livenessProbe`/`startupProbe` 命中 helm `deployment.yaml`（后端三探针）+ `frontend-deployment.yaml`（前端两探针，纯静态资源、无 DB 依赖，保持 `/health` 正确）+ `docker-compose.prod.yml` healthcheck（`curl -f /health` 用于 `depends_on` 启动门控 + 进程存活，非摘流语义，保持）——逐一判定，只有后端 readiness 是同族缺陷。
  - ② 同一入口：`/health` 与 `/ready` 共用 `probe_core_status` 探测源；差异只在缓存（前者 5s、后者实时）与 HTTP code（前者恒 200、后者按可用性）——两端点语义分野在 handler 与路由两处同时落地。
  - ③ 无 UI。④ `probe_core_status` 为 `core_status`（`/health`）与 `ready`（`/ready`）共享，重构后 `/health` 既有语义与缓存逐字不变。
- **AJ-01 族**（批次号）：
  - ① 同一事实副本：两份 b217 台账 + 32 处源码注释 + b270 编号说明 + CHANGELOG；全部通过"加辨析说明"覆盖，未改任何引用键。
  - ② 同一入口：台账是 Finding 编号的取证入口，辨析置于两份台账首行，任何按 b217 检索者第一眼可见。
  - ③ 无 UI。④ doc_num/doc_delta 守卫对新增说明段无影响（已跑）。

## 3. 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py`（18 把） | **PASS 18 / FAIL 0 / UNRUN 0**（305s，日志 `_b278_baseline.log`） |
| AI-1 真值表 | `cargo test --lib config::settings::tests::env_bool_switches...` | 1 passed；变异实证红→还原绿 |
| settings 全模块 | `cargo test --lib config::settings::tests` | 34 passed |
| AI-2 真值表 | `cargo test --lib handler::health::tests::ready_probe...` | 1 passed；变异实证（恒 200）红→还原绿 |
| 新增门禁 | `probe_path_audit.py --selftest` / 本体 | selftest 7 正反用例全过；本体 PASS |
| 变化面门禁 | `run-gates.py --only probe/probesynth/docdelta/docnum/cfgstruct/cfgparity/...` | 全 PASS（详见 §5） |
| clippy / fmt / eol | 三仓 | EXIT=0 全绿 |

### 可证伪实证（变异）

- **AI-1**：`env_bool` 改回大小写敏感 → `"TRUE" 应被三个开关识别为真` 红；还原绿。
- **AI-2**：`ready_status_code` 改回恒 200 → `db=DOWN store=UP 的就绪码应为 503` 红；还原绿。
- **探针门禁**：selftest 含 7 组（正控 + readiness 指回 /health + liveness 误改 /ready + 缺 startup + 路由漏注册 + handler 恒 200 + 源缺失 fail-closed），每组注入都预期红。

## 4. 排除方向（确无问题、无需修）

> 初稿此处为 `## 4. 不立项候选（观察项）`（含 AI-2 健康探针、AJ-01 批次号两项），按用户"不设观察项、有问题即修"的指令，两项已全部纳入 §1 落地修复，故该小节标题删除、内容并入 §1 与本节。此说明交代标题去向（docdelta R1）。

- **AH 前端可访问性/数据呈现 5 方向**：0 立项——字典回落、日期、百分比防零除、CSV 公式注入、密码 autocomplete、img alt、SvgIcon aria-hidden、错误聚合均有成熟守卫或属改法误伤合法场景（b238 G1）。
- **AI 方言差异/启动引导/优雅关闭/日志追踪**：逐项核对有针对性方言处理、启动读失败 fail-closed、axum 标准 graceful shutdown、trace_id 双通道 + 敏感信息脱敏锁。无需修。

## 5. 验证终值

- 起点门禁：PASS 18 / FAIL 0 / UNRUN 0（305s）。
- 变化面：settings 34 + AI-1/AI-2 真值表 + 新门禁 7 selftest + clippy/fmt/eol 全绿。
- 门禁数：117 → 119（`probesynth`/`probe`），AGENTS.md / TESTING.md 同步。
- 全量断面：仍 b267（触发点 b280，本轮变化面轮不跑全量）。

## 6. 悬挂提交处理

- 起点与终点均以 `dangling_audit.py` 审计：22 枚已登记、无新增。
- 本轮 axum 无 husky、根仓文档提交不产生 lint-staged WIP；提交后复验确认。

## 7. 提交

- 提交序：stepby-axum 先行（AI-1 settings + AI-2 ready/probe），根仓随后（新门禁 + 计数同步 + 台账 + CHANGELOG + gitlink）。提交后复验关键门禁与悬挂审计。
