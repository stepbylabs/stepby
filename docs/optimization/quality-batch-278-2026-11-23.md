# 质量批次 b278（2026-11-23）

- **轮次**：第 51 轮·变化面轮（全量断面 b267；全量触发点 b280，本轮不跑全量）
- **扫描方式**：三路并行深审（Explore×3，very thorough），本轮轮换新方向 AH/AI/AJ：
  AH 前端可访问性/表单语义/数据呈现；AI 后端配置语义/部署边界/方言差异；AJ 测试基建与文档一致性。
  前序已审族不再扫描。
- **前置**：起点三仓干净（b277 终态 `595722b`）、悬挂 22 枚无新增、基线门禁 18/18 EXIT=0。

## 1. 落地项

### 后端（stepby-axum）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| AI-1 | `config/settings.rs` 的 `PERMISSION_DENY_BY_DEFAULT` env 开关用 `v == "true" \|\| v == "1"` 解析——运维在 K8s Secret / CI 里写大写 `TRUE`（合法且常见）会被判 false，把 fail-closed 安全开关**静默降级成 fail-open**；更严重的是 `router/mod.rs` 的 fail-closed 告警只在 true 分支打印，降级后无任何信号。同处 `SSO_ENABLED`/`SCIM_ENABLED` 同形态（开启类开关写大写会静默不开）；对照组 `DOCS_ENABLED` 早已用 `eq_ignore_ascii_case` | 新增模块级 `env_bool(name)` 单一事实源（`trim` + 大小写不敏感 + `true`/`1` 为真），四处 env 开关（PERMISSION/SSO/SCIM/DOCS）统一接入；新增真值表测试 `env_bool_switches_are_case_and_whitespace_insensitive`（6 个真值 × 3 开关 + 6 个假值） | P1（安全态静默降级） |

## 2. 同类横向检索（四维度铁律）

- **AI-1 族**（env 布尔解析）：
  - ① 同一判据副本：全仓 `== "true"` 命中 5 处——settings.rs 三处（PERMISSION/SSO/SCIM，本轮已修）+ `ip_location_service.rs:277` + `storage/s3.rs:274`。后两处逐一判定**非同族**：前者解析 `sys_config` 表值（写入侧由 UI 规范化为小写 `true`/`false`），后者解析 S3 XML `<IsTruncated>true</IsTruncated>`（协议规定小写）——均为"结构化来源的规范字面量"，非用户手写 env。对照组 `eq_ignore_ascii_case("true")` 全仓 9+ 处（ai/config_service、pwd_policy、auth_service、sys_role_field_perm、upload_config_service 等），证明大小写不敏感是本仓既定口径。
  - ② 同一入口：四个开关均在 `Settings::apply_env_overrides` 内解析，一处工具函数覆盖全部；三层（env → config → middleware/router 消费）口径一致，修复只动解析层，不改消费语义。
  - ③ 无 UI 注明（配置层）。
  - ④ 共享工具：`env_bool` 为本轮新增、仅此四处调用，未来新增 env 开关接入即自动获得大小写/空白归一。

## 3. 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py`（18 把） | **PASS 18 / FAIL 0 / UNRUN 0**（305s，日志 `_b278_baseline.log`） |
| 真值表回归 | `cargo test --lib config::settings::tests::env_bool_switches...` | **1 passed**（6 真值 + 6 假值 × 3 开关） |
| settings 全模块 | `cargo test --lib config::settings::tests` | **34 passed / 0 failed** |
| clippy / fmt | `cargo clippy --workspace --all-targets -- -D warnings` / `cargo fmt --all -- --check` | 均 EXIT=0（零警告、格式合规） |
| 行尾 | `python scripts/eol_discipline.py` | 三仓全绿 |

### 可证伪实证（变异）

- **AI-1**：把 `env_bool` 改回大小写敏感（`v.trim() == "true"`）→ 真值表测试立即红（`"TRUE" 应被三个开关识别为真`），还原后绿。

## 4. 不立项候选（观察项）

| 候选 | 判定 |
|---|---|
| AI-2 健康探针 readiness 用 `/health`（DB 故障时 K8s 不摘流） | **不立项**：`/health` 返回 200 是明确注释的设计（`core_status`: "任一依赖 DOWN 则 DEGRADED，仍返回 200 便于探针观察细节，生产如需 503 可根据 status 判断"），属 liveness/诊断语义；分离 `/ready` 是新功能而非修复缺陷，且 liveness/readiness 共用端点是为避免 DB 抖动触发容器重启雪崩的设计取舍。无用户可见错误结果（DB DOWN 时请求返回 503 是正确降级）。记为"未来可考虑分离就绪探针"观察项，另案评估。 |
| AJ-01 台账批次号 b217 一号两账 + b270 台账"b227 号段不存在"陈述 | **不立项**：b217 确有 11-20 / 11-21 两份台账（起点哈希 `504d302` vs `cb35bbf`、立项清单不同，是历史 compaction 期批次编号混乱），b270 的陈述与该事实一致、非错误。重命名/重编号会牵动 memory、CHANGELOG、多份台账的交叉引用，属需全仓统一治理的另案；仅记录以避免后续重复取证。 |
| AH 前端可访问性/数据呈现 5 方向 | 0 立项：均有成熟守卫或类型设计覆盖（详见各方向排除清单）。 |

## 5. 验证终值

- 起点门禁：PASS 18 / FAIL 0 / UNRUN 0（305s）。
- 变化面：settings 34 测试 + 真值表 + clippy/fmt/eol 全绿。
- 全量断面：仍 b267（触发点 b280，本轮变化面轮不跑全量）。

## 6. 悬挂提交处理

- 起点与终点均以 `dangling_audit.py` 审计：22 枚已登记、无新增。
- 本轮仅 axum 有改动（不涉及 vue husky），预期无新 WIP；提交后复验确认。

## 7. 提交

- 提交序：stepby-axum 先行（settings.rs），根仓随后（台账 + CHANGELOG + gitlink）。提交后复验关键门禁与悬挂审计。
