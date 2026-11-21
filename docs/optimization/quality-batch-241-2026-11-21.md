# 质量优化台账 b241（2026-11-21）

## 1 起点与基线

- 起点：根仓 `d32d6ff` / stepby-axum `51fc584` / stepby-vue `9a70c52`，三仓 tracked 干净、无 stash、无半成品。
- 本轮性质：第 14 个质量轮（变化面轮，全量断面仍 b237）+ 三路深审（后端可靠性/前端 UX/门禁脚本）+ 主审逐条回码复核。刻意避开 b238–b240 已覆盖的项（confirmAction 闸 / DST end / LocalBias 三态 / like_escape / formIntent / dataRule PUT / docnum / chain-verify / 手册数字）。
- 悬挂提交：起点审计 17 枚历史归档（refs/archive 覆盖 164 枚），无新增，无需重做 b86 §12 内容回查。
- 基线门禁：`python scripts/run-gates.py` 全量（日志 `_b241_baseline_gates.log`），UNRUN 均为环境缺位（Redis/Docker/运行服务），逐把读数见 §5。
- 深审结论：后端 3 条成立（其中 2 条为 b239 三态修复的**同族漏网**）、前端 0 条成立（67 守卫 435 用例全绿，高怀疑候选逐条证伪）、门禁 3 条成立（两条端到端假绿 + 一条 fail-open）。**全部 6 条均主审亲自合成复现后才立项**。

## 2 复核方法（深审项一律回码坐实）

- 后端路报的 3 条均实际 read 源码确认 file:line 仍存在、触发路径真实：
  - `monitor_online_handler.rs:309` 的 `.single().unwrap_or_default()` 确实是 b239 `format_local_epoch` 反向的另一支，b239 只收口了 epoch→串，没碰串→epoch；
  - `sys_job_service.rs:922` 的窗口起点 `.single()` 确实把午夜 DST 切换日折成 400；
  - `sys_oauth_service.rs:1497` 的 `&s[i+1..i+3]` 确实是全仓唯一未防护的用户数据字节切片。
- 门禁路报的 3 条均用 `python -` 现场构造合成输入跑端到端 `scan()`/`has_guard()` 复现（不是仅单元函数级推断）：pgscan 两条假绿 `findings=0`（期望 1），py_console `has_guard=True`（期望 False）。
- 前端路 6 条高怀疑候选（alert evaluate 票序、dict detail watcher、i18n ref 冻结、ARIA 弹层、乐观更新回滚等）逐条回码确认是正确范式或不可人为触发；守卫套件 67 文件/435 用例全绿，**0 立项**。其记录的一处陈旧注释（`useCrudTable.ts:182` 写 `route.fullPath`，实际 `AppMain.vue:14` 为 `route.path`）属纯文档问题、不影响行为，本批不计入缺陷立项。

## 3 逐项落地与四维度横查

> 每项落地即四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具全部调用方），关键项有变异实证。

### B1（后端 P2）在线会话登录时间：DST 三态折叠成 epoch 0

**缺陷**：`session_login_time_millis` 把 `Local::now()` 写出的本地墙钟串经 `and_local_timezone(Local).single().unwrap_or_default()` 还原；b239 只收口了反向的 `format_local_epoch`（epoch→串）与查询 end，这条"串→毫秒"漏网。回拨日同一墙钟两次 ⇒ `Ambiguous` ⇒ `.single()`=`None` ⇒ 0 ⇒ 在线用户列表显示 1970-01-01；前拨日空档同理。

**修法**：在 `common/datetime.rs` 新增 `wallclock_to_millis_with`（注入 `LocalResult`，起点 `LocalBias::Earliest`，复用 `resolve_local_naive_with` 的空档逐分钟探测）+ 生产包装 `wallclock_to_millis`；handler 委托该单一事实源。

**四维度横查**：
- ①同一判据：全仓 `and_local_timezone` 命中 8 处，逐点判定——`datetime.rs:122`（唯一单一事实源，已三态）、handler 生产 1 处（本项已修）、handler 测试 2 处（正控夹具，保留 `.single()` 作对照组）、`sys_job_service:922`（B2 已修）；无遗漏生产点。
- ②同一入口：`session.login_time` 本地墙钟串只有这一条还原路径（降级路径 `logininfor_time_millis` 处理 UTC naive，语义不同且既有形状锁钉死）。
- ③同一渲染分支：在线用户列表单一渲染，前端按毫秒展示。
- ④共享工具调用方：新增的是共享助手，全部调用方（handler）与 `datetime` 全部 32+ 测试已跑。

**变异实证**：`wallclock_millis_resolves_ambiguous_to_earliest_not_zero` 喂合成 `LocalResult::Ambiguous`，断言取较早瞬间且 `!= Some(0)`，并断言旧口径 `.single()` 确实为 `None`（对照）；handler 形状锁断言函数体含 `wallclock_to_millis` 且不含 `.single()`。

### B2（后端 P2）任务日志统计窗口起点：午夜 DST 切换日整条接口 400

**缺陷**：`get_job_log_stats` 的窗口起点用 `window_start_local.and_time(MIN).and_local_timezone(Local).single()`；b239 已在 datetime 层修好三态，这里残留同款形态。午夜切换时区（America/Santiago、Asia/Beirut）且 `days` 使起点恰为切换日 ⇒ `None`/`Ambiguous` ⇒ 400。

**修法**：委托 b239 既有公共助手 `parse_local_date_to_utc_naive_with_bias(date_str, LocalBias::Earliest)`（内部含空档探测），与查询起点的三态口径同源。

**四维度横查**：①同一判据：见 B1 的 8 处全量清单，本项是该清单的第二个生产点；②同一入口：`days` 只能经这一条 stats 入口；③同一渲染分支：看板"任务日志统计"单一卡片；④共享工具：复用 b239 助手（其自身已有双向测试），新增形状锁。变异实证：`job_stats_window_uses_three_state_helper` 断言函数体含该助手、不含 `and_local_timezone`。

### B3（后端 P2）OAuth form 解码：多字节字符紧贴 `%` 触发 panic

**缺陷**：`percent_decoder` 用 `&s[i+1..i+3]` 按**字节**下标切片。外部 IdP 返回非 JSON 的 form-encoded 响应时走该分支；若 `%` 后紧跟多字节 UTF-8 字符（如 `名字%中文值`），`i+3` 不是 char boundary ⇒ Rust panic（远程可触发 500）。全仓唯一未防护的用户数据动态切片。

**修法**：`s.get(i+1..i+3)`，非边界返回 `None` ⇒ 原样 push `%` 继续，逐字节还原不丢数据。

**四维度横查**：①同一判据：全仓 `&s[i +` / `[i+1..i+3]` 形态扫描，其余为 `storage/s3.rs:161`（ASCII 定长格式串）、`middleware/permission.rs:2341`（ASCII 括号）、测试夹具，判定不同、不动；②同一入口：`percent_decode` 唯一调用点是 token 交换的 form 解析；③同一渲染分支：无 UI 分支；④共享工具调用方：`percent_decode` 全部测试（含 roundtrip）已跑。变异实证：`test_percent_decode_multibyte_after_percent_never_panics` 直接调用 5 个多字节夹具（旧形态当场 panic 转红）+ 合法 `%XX` 对照组证明解码仍生效。

### G1（门禁 P2）pgscan 的 S2 `ph(` 裸子串 → `graph(` 洗绿

**缺陷**：`classify` 用 `"ph(" in code_call or "ph(" in wide[-700:]` 裸子串；任何以 `ph(` 结尾的无关标识符（`graph(`、`seraph(`）落在窗内就把裸 `?` SQL 洗成 S2 合规。真树 `flow_graph.rs` 有 30+ 处 `graph(`，已具触发条件。合成端到端 `scan()` 实测 `findings=0`（期望 2）。

**修法**：`PH_CALL_RE = (?<![A-Za-z0-9_])ph\s*\(` 要求左边界；`FN_START_RE` 定函数起点。新增两条合成夹具（graph 后缀必须报 / 真 `ph(` 仍合规）。

### G2（门禁 P2）pgscan 的 S3 固定 1500 字符窗 → 跨函数方言分支洗绿

**缺陷**：S3 取调用点前固定 1500 字符宽窗，前一个无关函数里的 `DatabaseBackend::Postgres =>` 就能洗绿后一个函数的裸 `?` SQL（两调用相距 90 字符即可）。合成端到端 `findings=0`（期望 1）。

**修法**：用掩码视图上的最近 `fn` 起点界定"上游视野"（找不到才退回固定窗）。先验证真树 2 个 S3 站点都在函数起点之后（dist 1506/3498），函数界窗不会误判；修复后真树仍 0 违规、17 组 selftest 全过。新增 `s3_cross_function_cannot_wash_green` 夹具。

### G3（门禁 P2）py_console `code_only` 解析失败 fail-open

**缺陷**：b239 立 `code_only` 为"注释里的守卫不算合规"，但 tokenize 失败时 `return text`（原文）⇒ 裸正则把被注释掉的 `# sys.stdout.reconfigure(...)` 认成合规；与本文件声明方向相反。合成 `has_guard= True`（期望 False）。

**修法**：解析失败改 `return ""`（fail-closed：无法证明守卫可执行 ⇒ 判缺席）。先实测真实树 44 份脚本 tokenize 失败数为 0，不会引入假红。新增 `S0b` 夹具。

### D0（预先存在，P1）基线全量暴露 linkaudit FAIL —— b239 遗留

**缺陷**：起点基线 114 把门禁 **FAIL 1 = linkaudit**：① `dataRule/index.vue` 的 `url: isEdit ? … : …` 三元让链路审计把本页记成"url 表达式无法静态判定"的审计面破洞；② 路由计数基线 442 → 当前 443（b239 新增 `PUT /system/dataRule/{id}` 后从未刷新）。b239–b240 只跑变化面子集，未覆盖 linkaudit，全量基线首曝。

**修法**：
- 前端把三元拆成两条 `request({url: 字面量})` 显式分支（行为等价：同一 payload、同一 `isEdit` 判据），让 POST 与 PUT 两条端点都进 link-audit 静态面；同步把 b239 的形状守卫 `dataRuleEndpoint.guard` 改成**载体无关**（三元或显式双分支都认，仍钉"按身份分流"这件事本身，并新增"两分支都发 post"反例防洗绿）。
- 刷新 `scripts/link-audit-baseline.json` routes 442→443（b239 PUT 端点的合法增量，文档在此记录原因）；刷新后 `link-audit.mjs --gate` PASS。

**四维度横查**：①同一判据：全仓 `url:` 三元形态扫描，其余均为可静态判定的模板字面量（link-audit 打印"无法判定 0 处"佐证）；②同一入口：`submitRule` 单一提交口；③同一渲染分支：守卫改为载体无关，避免把"写法"当"语义"；④共享工具调用方：`dataRuleEndpoint` 全部 2 例 + `dataRulePayload` 3 例 + 页面/竞态 6 例全绿。

## 4 挂账与证伪

- 前端 6 条候选全部证伪（正确范式/不可人为触发）；`useCrudTable.ts:182` 陈旧注释属纯文档，不影响行为，未立项。
- 长期挂账维持：Pagination 双请求、password 策略、AK 签名、配置 clamp、并发写唯一约束、租户配置兜底——本轮无新受害者，不动。

## 5 验证汇总（只测变化面，全量仍 b237 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| pgscan | `python scripts/pg_placeholder_scan.py --selftest` / 本体 | 17 组 SYNTH_OK、真树 0 违规；两条端到端反例 findings=1 |
| py_console | `python scripts/py_console_discipline.py --selftest` / 本体 | 14 条 SYNTH_OK、真树 44 脚本 0 违规；反例 `has_guard=False` |
| datetime | `cargo test --lib common::datetime::tests` | 34/34（含 2 新增变异实证） |
| monitor_online | `cargo test --lib handler::monitor_online_handler::tests` | 5/5（含新形状锁） |
| oauth | `cargo test --lib service::sys_oauth_service::tests` | 含新 panic 反例 |
| sys_job | `cargo test --lib service::sys_job_service::tests` | 含新形状锁 |
| 基线门禁 | `python scripts/run-gates.py` | **PASS 103 / FAIL 1 / UNRUN 10**（FAIL=linkaudit，已由 D0 修复；UNRUN 全环境缺位） |
| 变化面门禁（16 把） | `run-gates.py --only {linkaudit,pgscan,pcdisc,docgate,docdelta,docnum,dupdoc,eol,mdtable,heading,nclaim,dialect,cfgparity,rusthyg,placeholder,manualnum}` | 逐把 PASS / FAIL 0 / UNRUN 0；linkaudit 由基线 FAIL 转 PASS |
| dataRule 前端 | `vitest run src/views/system/dataRule/` + vue-tsc/eslint/prettier | 11/11；静态 0 / 0 / 全合规 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 17 枚历史归档，无新增 |

## 6 提交

- 提交序（子仓先行，根仓 gitlink 随后）：stepby-axum `f278a3c` → stepby-vue `9374f0a` → 根仓（台账 + CHANGELOG + link-audit 基线 + 两把门禁脚本 + 2 gitlink）→ 终态哈希回填（本次收口提交，沿用 b237 写法：写自身哈希的提交不能把它写进正文）。
- 悬挂：终点审计 17 枚历史归档、无新增；三仓 tracked 干净、gitlink 逐字符一致、无残留进程。
