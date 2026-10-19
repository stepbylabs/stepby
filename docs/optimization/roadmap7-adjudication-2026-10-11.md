# audit §7.3 路线图 7 项裁决报告（2026-10-11，批四十一）

> 方法：逐项回代码取证（行号+量化），抽验关键反直觉结论（initialize 6778 行 ✓ / permission
> cache-aside 三件套 ✓ / 等价双写 48 处 ✓）。结论：**4 项已过时销项，2 项可执行，1 项维持缓**。

> **b71 状态回填（2026-10-16，回代码复验）**：本文件的"待执行"结论已部分被后续批次超越——
> - **#1 initialize 拆分：已按方案 A 执行完毕**。实测 `src/initialize/mod.rs` = **737 行**
>   （本文件记录 6778 行），`ensure_*` 已按阶段迁出至
>   `initialize/{schema,flow,scim,tenant,oauth_sso,ledger,menu,helpers,tests}.rs`，mod.rs 只留编排；
>   等价性回归锁（迁移↔兜底全量对账）亦已落地（见 `AGENTS.md` 后端 lib tests 行）。
>   **本文件正文保留不改**，作为 2026-10-11 当时的裁决快照；后续引用请以本回填为准。
> - **#6 oper_log 快照并行化：裁决为"不执行"**（后续取证：`tokio::join!` 并行会引入
>   handler 与快照捕获的 DB 竞态，破坏 before 语义 ⇒ 维持同步捕获）。见
>   `enterprise-delivery-remaining-2026-10-13.md §六` P3 与 `file-audit/fa-middleware.md` F-MW-4。
> - **#7 oper_log 审计批量路径：维持缓**（逐行写是 `sys_audit_change` 链式哈希的可验证性前提）。

## 裁决总表

| # | 项 | 裁决 | 核心证据 |
|---|---|---|---|
| 1 | initialize 双写未收口 + 拆分 | **执行-高** | 6778 行（较记录 5818 净增 960），等价双写 48 处、ensure_* 69 个 |
| 6 | oper_log 快照同步查库 | **执行-低** | 每次 PUT/DELETE 1 次同步 SELECT（请求失败也执行=纯浪费） |
| 7 | oper_log 审计批量路径 | **缓（倾向否决）** | oper_log 无缺口（每请求 1 条 spawn 异步）；逐行的是 sys_audit_change 链式哈希 |
| 2 | i18n thread-local RAII | **否决（已过时）** | 主路径 task_local 自动回收；thread_local 仅 1 处且 set/clear 闭环 |
| 3 | upload.rs 重复逻辑 | **否决（已过时）** | 4 入口已全部复用 save_upload_bytes 统一校验链，可收敛点≈0 |
| 4 | permission 每请求 DB 查询缓存化 | **否决（已过时）** | cache-aside + singleflight + 空值防穿透 + SCAN 失效三触发点，全套齐备 |
| 5 | 前端 static t() 批量 | **否决（不成立）** | 零处模块顶层 t()；疑似点均为 computed/函数体运行时求值 + i18n-keys 静态守卫 |

## 执行项详解

### #1 initialize 拆分（执行-高，独立批次）

- **现状**：`initialize/mod.rs` **6778 行**、`fn ensure_*` 幂等兜底 **69 个**、与迁移侧"等价迁移"
  注释 **48 处**——每加一个特性就多一处跨 crate 手工同步点，漂移风险随行数线性上升。
- **方案 A（推荐）**：先锁后拆——把 mod.rs:6095 已有的「迁移产出 = 兜底产出」回归锁雏形扩展到全部
  48 处等价项（锁先行，任何漂移即刻可证伪），再按阶段拆
  `initialize/{schema,flow,scim,tenant_phase,oauth_sso,ledger,batch_fallbacks}.rs`，mod.rs 只留
  `run()` 编排；~680 行测试同步随迁。
- **方案 B（更激进，不推荐本轮）**：迁移侧成为唯一事实源、兜底侧由构建期生成——需跨 crate 代码
  生成机制，超出当前工程收益。
- **量级**：锁扩展 1-2 天 + 拆分 1-2 天（含回归），**独立批次**执行（不动业务语义，e2e 全量回归兜底）。

### #6 oper_log 快照并行化（执行-低，可随手批）

- **现状**：`middleware/oper_log.rs:241` 快照捕获在 handler 前**同步**执行；且请求失败时
  before 快照白查（结果丢弃）。
- **方案**：`tokio::join!(next.run(req), capture_before_snapshot())` 并行——中间件先于 handler
  独占执行的窗口保证 before 语义不破坏；PUT/DELETE 延迟抵消 1 次 RTT。
- **量级**：中间件一处改动 + 现有 oper_log 用例回归，**可并入下一个功能批次顺手做**。

## 否决/缓项依据（防回归复立）

- #7 批量化会破坏 **chain_hash 链式审计**的顺序写入前提（链可验证性 > 同事务内 N 次小 INSERT）。
- #2/#3/#4/#5 四项在既往批次中已被实现/收敛（task_local、save_upload_bytes、cache-aside 三件套、
  i18n-keys 守卫）——路线图条目**滞后于代码**，本次回代码取证后销项；后续审计引用本报告为准。

## 执行建议汇总

1. **#1**：建议执行，独立批次（先锁后拆），预计 2-4 天含回归——收益是消除最大的结构性漂移源。
2. **#6**：建议执行，低成本（一处 join!），随下批顺手。
3. **#7**：维持缓，除非出现大数据量导入的实测痛点。
4. **#2/#3/#4/#5**：销项（已过时），从挂起清单移除。

## 批四十二修正：#6 撤销执行建议（2026-10-11）

- **原建议前提有误**：`join!` 并行化会让快照 SELECT 与 handler UPDATE 在 DB 层竞速——
  `join!` 仅保证首个 future 先被 poll，**不保证 SELECT 先于 UPDATE 到达数据库**；
  坏情况下 before==after，静默污染 oper_before/字段级 diff（审计数据质量）。
- **修正**：快照先于 handler 的同步序是审计语义的必要条件，**维持现状（否决并行化）**。
  1 次 SELECT/写请求的延迟是审计正确性的合理成本。「请求失败时白查」为不可预测开销，一并接受。
- 本次深想一层即证伪原建议——裁决报告的价值恰在执行前的再验证。

## 批四十六修正：#1「锁扩展相位」由 schema 等价性总锁取代，正式闭环（2026-10-12）

- 原方案「回归锁扩展至 48 处等价项」被批四十三的 **schema 等价性总锁**（schema_equivalence_lock_tests）
  取代——总锁在 schema 级（表集合/列指纹/种子键集）自动覆盖全部等价对，无需逐对手写锁；
  另有 harness 覆盖静态锁保证新增兜底必入对账。
- 手抄 DDL 锁（single_source_sql_tests 3 迁移）与总锁并存不冲突（前者锁 SQL 文本形态，后者锁产物）。
- 复跑验证（批四十六）：总锁 2 用例随 1347 lib tests 全绿在位；补漏门禁复跑全过
  （perf-budget 6/6、duplicate-deps 零重复、ux-compat-verify 11/11 三视口——批三十一后首跑，
  期间前端 40+ 批次变更零回归）。
- **audit #1 至此全部相位闭环**：拆分 ✓（批四十二）/ 锁 ✓（批四十三总锁取代）。
