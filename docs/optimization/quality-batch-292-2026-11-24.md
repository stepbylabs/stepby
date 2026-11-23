# 质量优化台账 b292（2026-11-24）

## 1 起点与基线

- 起点：根仓 `dd77b44` / axum `68b3778` / vue `d8be667`（b291 终态，三仓 tracked 干净、gitlink 一致）。
- 本轮性质：**同类副本专项横查（以已修模式的漏网副本为靶）+ 1 项落地 + 文档债务补录**。
- 全量断面 b286（第 59 轮），本轮第 63 个质量轮、变化面轮，只测变化面。
- 悬挂 22 枚全在基线、无新增；eol 三仓合规；门禁数 122。

## 2 方法：从 git 历史找"已修一处的同类副本"

连续两轮 0 立项后，本轮改换打法：不做泛泛深审，而是**以近 30 轮 fix 提交里"收口/单源/N 处修复"的项为靶**，全仓 grep 同一判据/同一入口的全部副本，找漏网。这是全局铁律第 3 条的核心动作，历史最高产（b264 StoreError、b286 23处分页、b290 iflet 形态皆此类）。

横查了 6 个已修模式：b286 动态排序主键兜底（全仓 28 处均在 repository，守卫采集面完整——排除）、b285 同名无标签指标族（grep 全部指标渲染，唯一无标签样本是 b285 改名后的独立族——排除）、b280 oper_log query PII（**命中漏网副本，见 §3**）、b281/b282 revoke 部分失败（sys_tenant_service 撤权循环有分状态计数——排除）、b288 SCIM 错误码映射（scim_to_app 全覆盖含兜底——排除）、b289 静态资源 404 缓存（其它响应头注入中间件不涉及缓存语义——排除）。另核查 ak_sign、配置缓存失效、路径规范化、AI SQL 注入、调度锁、跨租户身份重载守卫——均完备。

## 3 落地项与四维度横查

### 3.1 权限拒绝审计的 oper_url 绕过凭据脱敏（P2，b280 同类副本漏网）

- **证据**：b280 在 `common/redact.rs:204` 建立 `sanitize_oper_url` 单源（只删 `SENSITIVE_QUERY_KEYS` 里的凭据键整对、保留非敏感参数维系 P0-M2 审计目的），并在 `oper_log.rs:219` 接线 + 形状锁 `oper_url_from_path_and_query_is_sanitized` 声称"oper_url 是唯一从 path_and_query 落 sys_oper_log 的入口"。但 **`permission.rs:260-264` 的 `spawn_permission_denied_audit` 是第二个落库副本**：直接 `req.uri().path_and_query()` 原文写 `oper_url`，绕过脱敏。
- **受害者**：权限拒绝（越权尝试）路径恰恰最可能带 `token`/`password`/`code` 等凭据 query——攻击者构造 `GET /system/user?token=SECRET&password=pw` 触发 403，完整凭据原文落进**可导出**的 sys_oper_log（泄漏）。比正常操作日志更敏感。
- **更优方案判定**：候选"给 permission.rs 单独加一行脱敏"——否决（补丁式，形状锁仍只扫一个文件，第三个副本还会漏）。**选"修一类"**：① permission.rs 走 `sanitize_oper_url` 单源；② **把 b280 形状锁从单文件升级为全仓扫描**——用 `prod_scan::walk_rs(src)` 扫所有生产文件，任何 `let oper_url = …path_and_query()` 建立动作都必须包在 `sanitize_oper_url` 内，并断言采集面 ≥2 处（防扫描器失效恒绿）。结构上禁止第三个副本逃逸。
- **四维度横查**：
  - ①同一判据（凭据 query 脱敏）：`SENSITIVE_QUERY_KEYS` 单一事实源，`path_and_query()` 落 oper_url 生产点全仓仅 2 处（oper_log 已脱敏 + permission 本次修复）；`uri_limit.rs` 的 path_and_query 用于长度限制不下库，不同族 ✓
  - ②同一入口（sys_oper_log.oper_url）：正常操作日志 + 权限拒绝审计两条写入路径本次同源；其它 oper_url 赋值全是代码写死纯路径/路径+ID（ai/audit/sso/backup/operlog handler），无 query，不同族 ✓
  - ③无 UI（后端审计落库）。
  - ④共享工具：`sanitize_oper_url` 是纯函数，新增一个调用方无级联；b280 的 15 例行为测试（凭据删除/大小写/幂等/畸形）继续保证单源正确性，不重复造测试 ✓
- **证伪测试**：升级后的形状锁全仓扫描，`checked >= 2` 反证采集面；**变异实证**：把 permission.rs 脱敏摘掉 → 锁精确转红并点名 `permission.rs` + 违规代码片段（EXIT=101），恢复后绿。

### 3.2 文档债务：CHANGELOG 落后代码 5 轮（补录，无代码）

- **证据**：CHANGELOG 的 `### 修复` 段停在 b286，而 b287–b290 四轮的真实落地项完全缺失（b287–b291 各 0 处提及）。用户明确要求"更新所有文档"。
- **修法**：按 b280–b286 既有格式补录四条——b287 favicon 红点 lost update + CI compose 路径、b288 13处VO时间早8小时 + SCIM 403吞500 + CI compose-config恒红、b289 静态资源404 immutable + CI cargo依赖锁、b290 键盘可达 + iflet 等价形态。b291 为 0 立项轮（同 b265 惯例不单独记 CHANGELOG）。
- **验证**：文档族 15/15 全绿（含提交前 docdelta）。

## 4 验证（本轮只测变化面，全量断面 b286）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 格式/clippy | `cargo fmt --all --check` / `cargo clippy -j4 --lib -- -D warnings` | 0 警告 |
| 脱敏形状锁 | `cargo test --lib oper_url_from_path_and_query_is_sanitized` | 1/1 PASS，全仓采集面 ≥2 |
| 形状锁变异 | 摘掉 permission.rs 脱敏 | 精确转红点名 permission.rs，还原绿 |
| oper_log/permission 模块 | `cargo test --lib middleware::oper_log` / `middleware::permission` | PASS |
| 文档族 | docnum/docdelta/mdtable/heading/dupdoc/entryglue/nclaim/mdsurfface | 15/15 PASS |
| 悬挂 | `python scripts/dangling_audit.py` | 22 枚红=[] 无新增 |
| eol / 门禁数 | `eol_discipline.py` / `run-gates.py --count` | 合规 / 122 |

## 5 终态回填

- **改动面**：stepby-axum 2 文件（`middleware/permission.rs` 接线 + `middleware/oper_log.rs` 形状锁升级）；根仓 CHANGELOG + 本台账；vue 无改动。
- **深审结论留痕**：横查 6 个已修模式 + 多项独立核查，1 个坐实（b280 同类副本）、其余闭合；未凑数。
- **提交**：stepby-axum `a99b05c` → 根仓（CHANGELOG + 台账 + gitlink），一次写对不用 amend。
- **悬挂**：wip 审计 22 枚 red=[] 无新增；eol 合规；门禁数 122 不变。
