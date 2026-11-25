# 质量轮台账 b327（2026-11-25）

## 一、起点与基线

- 起点：根仓 `ee7fc30` / axum `f63ead7` / vue `98ef421`（b326 已收口，三仓干净、gitlink 一致）。
- 本轮性质：**第 100 个质量轮（全量断面轮）+ 三路深审 + 全量门禁 8 FAIL 逐条归因修复**。
- 悬挂：23 枚全在基线，无新增。
- 深审报告：前端 0 立项（6 方向逐条排除）；后端 1 项 P1（跨租户审计 PII 泄漏，主审回码坐实立项）；门禁 1 项 P2（Helm uploadBackend 值域盲区，主审回码判定**不立项**——后端无注册常量，硬抄清单=造第二事实源，属能力增强非缺陷，按 b238 判例挂账）。

## 二、落地项与四维度横查

### A1（P1）审计快照在鉴权前按平台视角读取，跨租户 PII 写进 oper_before

**缺陷**：`middleware/oper_log.rs` 的 `capture_before_snapshot` 在 `next.run(req)`（鉴权/判权）**之前**调用 `fetch_snapshot_value`，后者按平台视角读实体——`get_user_by_id(id)` 只按主键查、无 tenant 谓词。租户 A 操作者 PUT/DELETE 他租 uid 时请求会被 handler 403/404，但中间件已把目标用户的完整 `UserVo`（flatten `SysUserModel`，含 phonenumber/email/身份字段）经 `audit_value_json`（无脱敏直序列化）写进 `sys_oper_log.oper_before`；租户管理员可读审计日志 ⇒ **跨租户 PII 泄漏**。根因是"先读后派生写"的读侧与写侧谓词不一致（AGENTS 全局铁律第 1 条）。

**更优方案判定**：agent 建议"延后快照到鉴权后"——破坏 `oper_before` 语义（须变更前数据）、且鉴权后目标可能已变；"给 13 处 service 加 scoped 重载"——签名各异、改动面大。正解：**在唯一出口 `snapshot_outcome` 按实体自带 `tenantId` 做读侧谓词校验**，一处收口、所有 13 个读点自动生效、不改任何 service 签名。无 `tenantId` 的平台共享实体（sys_menu）放行。他租 ⇒ `Absent`（与"这一行不在"同形、无可泄漏内容），不新增枚举分支、不破坏既有 ③ 三态语义。

**修法**：`snapshot_outcome` 加 `operator_tid` 参数，在 `Ok(value)` 分支读 `tenantId`/`tenant_id`（camel/snake 兼容）经既有单源 `tenant_allowed` 校验；调用链 `capture_before_snapshot`→`read_snapshot_for_audit`→`fetch_snapshot_value` 全传参；变更前（299 行）与变更后（417 行）两条路径都覆盖。新增单测 `snapshot_outcome_drops_cross_tenant_entity_before_audit_log`（他租 Absent / 本人 Found / 平台 Found / 无 tenantId 放行 / snake_case 兼容五分支）。

**四维度横查**：①同一判据——13 个生产快照读点 + 5 个测试调用全部经 `snapshot_outcome` 唯一出口收口（Rust 类型检查保证参数齐全）✓；②同一入口——before/after 两条读路径都传 operator_tid ✓；③其它审计出口——`permission.rs` 的 `oper_before: String::new()` 是失败占位、无内容，`sys_oper_log_service` 只读不生成快照 ✓；④共享工具——`tenant_allowed` 既有单源判据复用未改 ✓。**无同族漏网**。

**变异实证**：去掉 tenant 校验，新测试立刻红（点名 Absent 断言）；还原后绿。

### D1~D4（全量门禁 8 FAIL 逐条归因，4 项真缺陷已修）

本轮第 100 轮全量门禁 124 把，首跑 **110 PASS / 8 FAIL / 6 UNRUN**。逐条回码归因：

- **D1 docgate（P2，预先存在）**：`scim_group_service.rs:1279` 的 `[`validate_member`]` 是失效 intra-doc 链接（函数根本不存在），`dashboard_service.rs:354` 的 `Option<String>` 被 rustdoc 当未闭合 HTML 标签。两处是我未改的文件、b318/b325 遗留。**修法**：前者去方括号改普通文本（不编造指向），后者加反引号标记为源码。单跑 cargo doc 从 FAIL 转 PASS。
- **D2 hygqualified（P2，预先存在）**：`rust_hygiene_scan.py:159` 的豁免条目 `ws_handler.rs::let _ = sender.send(` 本轮 0 命中——b321 已把裸发改成 `send_with_deadline`，条目腐化。这正是门禁"语料变了登记留着=给未来同类缺陷留后门"检测生效。**修法**：退役该条目 + 注明原因。转 PASS。
- **D3 recover/recoversynth（P2，预先存在）**：`recovery_gap.py --strict-docs` 报两项——① 根下新出顶层目录 `backups/`（rollback 本机产物，0 跟踪文件）未在 `PREFIX_EXCLUSIONS` 登记；② 4 条文档级悬挂未定性（`docs/optimization/x.md`、`docs/quality-ledger/x.md` = doc_delta_guard 的路径形状夹具，`scripts/bench/_t/x.sh`、`scripts/x.py` = b317 的临时注入夹具，均按设计不存在）。**修法**：backups 登记为"本机产物/非契约面"（目录消失时报撤销、不永久豁免）；4 条夹具在 `recovery_gap_allow.json` 逐条定性（verdict+reason+refs），**不补空文件**（补空文件会让反脆弱用例恒绿）。转 PASS（43/43 全定性）。
- **诚实登记（不立项，非代码缺陷）**：
  - **perfbudget**（2 项）：全部 JS chunk 1973.9 > 1950KB(gzip)（+1.2%）、设计器图标目录哨兵 `IconsDialog-CPpuDqoe.js` 首屏命中 1（预算 0）。重建后稳定复现（非构建波动）。这是构建卫生真实回归（近几轮新增功能累积），但修法需前端分包架构调整（`?catalog` 独立实例为何被首屏拉回）+ 可能同步收紧/重设预算——`perf-budget.json` 的 $comment 明确"后续优化应同步收紧预算而非放宽"，强行改阈值违反纪律。**列为下一轮首项**，本轮不在 P1 修复轮硬塞跨端优化。
  - **环境类 6 把**（actgate/actsynth/backendlog/backendlogsynth/operlog/endpcov/clickfail 等）：需 `STEPBY_TEST_USER`/`:8080`/`STEPBY_BACKEND_LOG` 等运行态前置，本会话未设 ⇒ 脚本 fail-fast rc=1 被 gate_state 判 FAIL（设计上这些是 UNRUN，b325 台账即如此登记）。属**测试环境缺位**，非代码缺陷；run-gates 将其判 FAIL 而非 UNRUN 是脚本 fail-fast 时机问题（test-config.mjs 模块加载即抛），改它需动所有 e2e 脚本的账号注入架构——另案。

## 三、验证断面（第 100 轮全量）

- **全量 lib 测试 2613 passed / 0 failed / 1 ignored**（EXIT 0，387s）——比起点 2611 多 2 条（审计 PII 测试 + b326 新增）；首跑曾遇 `test_alert_rule_crud_chain` 并行 flaky（单跑/模块连跑 3 次绿、全量复跑绿），确认为集成测试并行资源竞争、非业务缺陷。
- **全量 vitest 3117 passed / 337 文件**（143s）——起点全量断面。
- **全量门禁 124 把**：首跑 110 PASS / 8 FAIL / 6 UNRUN；修复 D1~D3 后关键子集 11/11 PASS（docgate/recover/recoversynth/hygqualified/docdelta/docnum/heading/eolcheck）；perfbudget 2 项与环境类 6 项按上述诚实登记。
- **静态**：cargo fmt/clippy/check 全 0；RUSTDOCFLAGS=-D warnings cargo doc EXIT 0。
- **业务链路**：审计快照修复不涉及接口行为变化（只影响失败请求的日志内容），全量 lib 集成测试覆盖；本轮未做重复启动冒烟。
- **租户审计报告自动刷新**：`tenant-audit-report.md`/`.json` 由全量门禁重生成（扫描 576→578 文件），候选总计仍 8、规则命中 R6=1/R8=7 不变——无新增租户隔离缺陷。

## 四、教训

1. **审计快照的"读"也是派生写的一部分**：鉴权前为记日志而读实体，读侧没有租户谓词就会把越权请求的Target PII 写进自己租户可见的日志——"先读后派生写"铁律的读侧同样适用于审计，不只是业务写。
2. **收口点选在"归一出口"而非"每个调用点"**：13 个 service 读点签名各异，在 `snapshot_outcome` 唯一出口按实体自带 tenantId 校验，一处改动全链路生效——比逐点加 scoped 重载更少、更不易漏。
3. **门禁豁免表的"未命中"是活性信号不是噪声**：b321 改了 ws_handler 的发送方式后旧豁免条目 0 命中，门禁立刻报"腐化"——这类检测要保留，退役条目时写明原因，不能反过来把检测放宽。
4. **全量轮 8 FAIL 要逐条归因而非一刀切**：4 项真缺陷（rustdoc 2 + 豁免腐化 1 + 悬挂定性 1 组）当场修；2 项构建卫生（perf）列为专项不硬塞；6 项环境缺位诚实登记为 UNRUN——把 FALSE 都当真缺陷改会引入跨端大改造，把真缺陷都当环境问题放过着实失职。

## 五、终态

- 提交顺序：axum（A1 + D1 两处 rustdoc）`65d2de9` → 根仓（D2/D3 脚本+allow + 台账 + CHANGELOG + 2 份 tenant-audit 产物 + gitlink）`2349ec8` → 回填。
- 终态哈希：axum **`65d2de9`** / vue **`98ef421`**（无改动）/ 根仓主提交 **`2349ec8`**（回填提交为其后一条，不再追记）。
- 悬挂：提交后复验 23 枚全在基线、无新增（vue 无提交，未产生 husky WIP）。
