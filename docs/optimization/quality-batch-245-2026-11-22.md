# 质量优化台账 b245（2026-11-22）

## 1 起点与基线

- 起点：根仓 `de6fdbe` / stepby-axum `6942007` / stepby-vue `9374f0a`，三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂审计无新增（18 枚已登记）。无未完成任务（上轮 b244 全部完成）。
- 本轮性质：第 18 个质量轮（变化面轮，全量断面仍 b237）+ 全码深审。三路深审 agent 本轮可用：前端路（Explore-2）返回 0 立项的完整报告；后端路与门禁路报告因任务收口未能回读，故三处立项**全部由主审亲自回码坐实 + 端到端合成复现**，不依赖未核实的 agent 结论。
- 基线门禁：`_b245_baseline2.log` 17 把（vitest/vuetsc/eslint/docnum/dialect/pcdisc/dangaudit/pgscan/rusthyg/cfgstruct/linkaudit/tenant + 各自 synth）**PASS 17 / FAIL 0 / UNRUN 0**；clippy `-D warnings`、fmt、cargo doc 起点全绿。全量 libtest 按约定不跑（变化面轮）。
- 立项：**3 项**（均为门禁 P2 防御性加固，端到端合成复现坐实，改法不误伤）。前端深审 0 立项（与 b244 判据一致：异步竞态/表单 XSS/ARIA/权限/分页/WebSocket 六向均有守卫或有意设计）。

## 2 复核方法（深审候选一律回码坐实 + 端到端复现）

- 前端路报告逐条回码：6 处 `v-html` 全部转义/净化、`checkPermi` 识别超管且全树无裸 `permissions.includes()`、`createLatestGuard` 13 页 + 2 composable 收敛、`websocket.ts` 单例/心跳/退避/订阅成对——0 坐实缺陷。
- 后端路自审：`sql_guard` 租户谓词形状校验、`guarded.sql`（非 raw）才是执行语句、`config_policy` 三态快照按 scope 分片、调度器 overlap/TTL/RAII——均已成熟，0 新缺陷；`sms_provider`/`im_robot_provider` 的 `.unwrap()` 命中全在 `#[cfg(test)]` 本地 TCP mock，非生产。
- 三处立项全部用 Python 现场构造合成输入跑 `audit_file()` / `classify()` 端到端复现（NEAR/FAR/NO 三向对照或合规/违规对照），而非单元级推断；每处均有变异实证（旧判据红、新判据绿）。

## 3 逐项落地与四维度横查

### G1（门禁 P2）pg_placeholder_scan 函数起点正则漏泛型/生命周期函数

**缺陷（端到端复现坐实）**：`FN_START_RE = …fn\s+[A-Za-z0-9_]+\s*\(` 要求函数名后紧跟 `(`，匹配不上 `fn vulnerable<T: Clone>(` / `fn f<'a>(`。合成：前一个函数有 `DatabaseBackend::Postgres =>` 方言分支，后一个**泛型**函数含裸 `?` SQL——旧判据 `findings=0`（起点回退到固定窗、把上一函数的方言分支当本函数声明）；把同一函数改成非泛型 `fn vulnerable()` 则 `findings=1`。与 b241（pgscan S3 固定窗）、b242（dialect adapt 固定窗）同族的第三处固定窗漏网。

**修法（更优：与兄弟脚本同口径）**：删 `FN_START_RE`，新增 `fn_scope_start(masked, pos, fallback)`——在 `mask_code_noise` 等长掩码视图上 `rfind("fn ", 0, pos)` 直接定位最近 `fn ` 关键字，找不到才退回固定窗。这与 `dialect_audit.function_scope_end` 用的是同一口径（掩码视图上找 `fn `），泛型/lifetime/const/async/pub 一视同仁，字符串/注释已被掩码置空不干扰。新增 2 条夹具（`s3_generic_fn` / `s3_lifetime_fn`）锁死该形态。

**四维度横查**：
- ①同一判据（函数起点定位）：全仓门禁脚本 `rfind("fn ")` / `FN_START_RE` / `fn\s+` 命中逐点判定——`dialect_audit:427` 已是 `rfind("fn ")`（正确口径，本次正是向它对齐）、`config_parity_scan` 的 `fn default_x()` 是提取默认值的专用解析（语义不同）、`db_state_audit` 的 `fn other()` 是 selftest 夹具字符串——无第二处同类缺陷。
- ②同一入口（S3 函数起点判据）：`classify()` 是裸 `?` SQL 方言判定的唯一入口，`fn_scope_start` 由其单独调用，无旁路。
- ③同一渲染分支：无 UI 分支（门禁脚本）。
- ④共享工具全部调用方：`mask_code_noise`（委托 `lib.rust_lex.rust_mask_noise`）的其它调用方（S1/S2 判定）只读等长掩码、不改原文，签名与行为不变；pgscan selftest 19 组 + 本体全量跑。

**变异实证**：泛型夹具旧判据 `findings=0`（假绿坐实）、改成非泛型同名函数 `findings=1`；修复后泛型/生命周期两夹具均 `findings=1`、`s3_cross_function`（非泛型）仍 `findings=1`、所有 S1/S2/S3 合法夹具仍绿；真树扫描 0 违规。

### G2（门禁 P2）dialect_audit SQL marker 固定 220 窗洗绿长 SQL

**缺陷（端到端复现坐实）**：`window = stripped[pos-220:pos+220]`；合成一条几十列的 `UPDATE bigtable SET c0=?,…,c29=? WHERE id=$1`，`$1` 离 `UPDATE … SET` marker 560 字符，落在窗外 ⇒ `findings=0`（同形态短 SQL `findings=1`）。b244 台账称"其余固定窗均为日志截断/语义不同无同族"——本项证伪该结论：这是第三处真实同族漏网。

**修法（更优：按结构定位而非调窗大小）**：新增 `enclosing_string_literal(code, pos)` 返回命中点所在字符串字面量的半开区间（支持 `r"…"`/`r#"…"#`/`br"…"` 与转义），marker 判定改在**本字面量**上做——marker 与 `$n` 必须同串，跨串不互相背书（放大固定窗会让隔壁 marker 洗绿本串，按语句界又会串台，两者都不取）。落不到字面量的 token 退回旧窗保覆盖。

**连带修复（同类点，本项落地即触发横向检索）**：改字面量判定后，真树 `m20260801_000002` 的 `adapt_placeholders(backend, format!("…$1…", now).as_str())` 浮出——`$1` 是格式串占位符、结果整体喂给适配器，是合法写法，但旧 `enclosing_call` 只看最内层调用（`format!`）认不出（旧窗因 marker 不在窗内直接跳过该 token，属"错有错着"的假绿）。新增 `format_fed_to_adapt(code, quote)`：在字面量所在语句内，`adapt_placeholders(` 位于本串最近 `format!(` 之前、且两者间只有 backend 实参 ⇒ 判为已适配。真树该迁移从"浮出误报"恢复为合规（合规 token 281→282）。

**四维度横查**：
- ①同一判据（固定窗切片）：全仓门禁 `pos±N` / `[:N]` 形态逐点判定——`dialect_audit:505` 的 `pos-300` 取最近 `let format!`（另有 `function_scope_end` 函数界约束，非 marker 判定）、`doc_heading_guard:227` 单行内归属窗、`config_structure_audit` 文件类型启发式——语义均不同；b241 pgscan、b242 adapt 两处已修，本次补齐 dialect marker 第三处。
- ②同一入口（`$1` 豁免判定）：`audit_file` 的单 `$1` 豁免路径（`enclosing_call` → `format_fed_to_adapt` → `let` 变量链）是唯一实现，三分支顺序互斥、共享同一 `adapted` 标志。
- ③同一渲染分支：无 UI 分支。
- ④共享工具全部调用方：`strip_comments` / `rust_mask_noise` / `enclosing_call` 的其它调用方签名与行为不变；新增的 `enclosing_string_literal` 仅本脚本 marker 判定调用；dialect selftest 25 类 + 本体 659 文件全跑。

**变异实证**：长 SQL 夹具旧判据 `findings=0`（假绿坐实）、同形态短 SQL `findings=1`；新判据长 SQL `findings=1`、跨字面量夹具（marker 在 A 串、`$1` 在 B 串）`findings=0`（不互相背书）、`placeholder_inline_format_adapted` 合规 0；真树 659 文件 0 finding、282 合规 token（含修复后正确识别的 m20260801）。

### G3（门禁 P2）export_gate "路由覆盖"断言恒真

**缺陷（逻辑复现坐实）**：`export_path_predicate_covers_registered_routes` 只把 `ends_with("/export")` 的路由收进 `paths`，再 `for p in paths { assert!(is_export_path(p)) }`——而 `is_export_path` 就是 `ends_with("/export")`，**断言恒真**。测试文档声称能抓"新增了导出端点但没按 `/export` 命名"的情况，但这样的路由根本不会被收进 `paths`，结构上永远抓不到。合成：新增 `/tool/gen/doExport`，旧判据采集面不含它 ⇒ 全绿（假绿）。

**修法（更优：可证伪 + 显式豁免）**：改收**全部含 export（大小写不敏感）**的路由；每条要么符合 `/export` 后缀（自动进闸）、要么在 `NONCONFORMING_EXEMPT` 具名豁免表带理由。真树 20 条：18 条合规 + 2 条 backup 流式 JSON 导出（`self-export` / `tenant-export/{tenantId}`，走自己的 `backup:{tid}:{uid}` 写锁与 request_timeout 流式档，不属 ExcelExport 资源族）登记豁免。再加"豁免表不得腐化"反向校对（登记的每条必须仍在真实路由面）。

**四维度横查**：
- ①同一判据（`/export` 后缀）：全仓 `ends_with("/export")` / `is_export_path` 命中逐点判定——生产中间件 `export_gate_middleware` 用 `is_export_path`（正确，本次不动其语义，只修测试判据）；`docs.rs`/`initialize/rate_limit.rs`/`egress_audit.rs` 的 `/export` 字面量是文档/限流/审计清单，非路由覆盖判据——无第二处同类缺陷。
- ②同一入口（路由采集）：`prod_files(Scan::default())` 扫全部 `src`（含 `audit/router.rs`）是唯一采集面，本次沿用、仅改过滤条件。
- ③同一渲染分支：无 UI 分支。
- ④共享工具全部调用方：`is_export_path` 的生产调用方（中间件）与测试调用方语义一致、未改；测试内新增豁免表常量，无外部依赖。

**变异实证**：现状 PASS；注入未登记的非规范路由 `/tool/gen/doExport` ⇒ FAIL 并点名；注入合规 `/tool/gen/report/export` ⇒ PASS；豁免表删一条 ⇒ "豁免腐化"断言红。2 个 export_gate 单测全绿。

## 4 挂账与证伪

- 前端深审 0 立项：`QuickEntryPanel` 权限快照非 computed（身份变更走整页 reload，无受害者）、`Editor` toolbar mousedown（随 DOM 销毁）、全局 network/error 监听（模块级幂等闸）——均判有意设计/已有守卫，不动。
- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 全量断面仍 b237；本轮为变化面轮，按约定不跑全量 libtest（本机网络曾致个别测试挂起）。

## 5 验证汇总（只测变化面，全量仍 b237 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py --only {12 组}` (`_b245_baseline2.log`) | PASS 17 / FAIL 0 / UNRUN 0 |
| dialect selftest | `python scripts/dialect_audit.py --selftest` | 25 类样本 + 豁免通道全绿 |
| dialect 本体 | `python scripts/dialect_audit.py --gate` | 659 文件 0 finding；合规 282 / 豁免 56；m20260801 正确识别 |
| pgscan selftest | `python scripts/pg_placeholder_scan.py --selftest` | 19 组双向通过、真树 0 违规 |
| export_gate 单测 | `cargo test --lib middleware::export_gate::tests` | 2/2 |
| 变化面门禁全集 | `run-gates.py --only {12 组}` (`_b245_final.log`) | PASS 18 / FAIL 0 / UNRUN 0 |
| clippy / fmt / doc | `cargo clippy -D warnings` / `cargo fmt --check` / `cargo doc --no-deps` | 全 EXIT=0 |
| 文档基线 | `python scripts/doc_baseline_check.py` | 一致 EXIT=0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 18 枚已登记、无新增 |

## 6 提交

- 提交序：stepby-axum 先行（export_gate 1 文件），根仓随后（两个门禁脚本 + CHANGELOG + 本台账），gitlink 随 axum 更新；vue 无改动。
- 三仓 tracked 干净、无残留进程。
