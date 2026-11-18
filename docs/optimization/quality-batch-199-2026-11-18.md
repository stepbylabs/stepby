# 质量批次 b199 台账（2026-11-18）— 增量深审修复轮（起点真红收口）

> **起点**：b198 完整收口（根仓 202b686），三仓干净、无 stash、无新增悬挂（red=[]）。
> Redis PONG。全量门禁电池 111 把作落地核查：**PASS 102 / FAIL 1 / UNRUN 8**——
> 唯一真红是 `libtest`，且定位为 **b198 自身引入的守卫判据过时回归**（详见 §1）。
> 用户强指令"只测变化面、每十轮一次全量" ⇒ 增量深审修复轮；全量断面仍属 b180。
>
> **方案分析纪律**：每项先回码取证（符号 + 触发链 + 用户可见后果），再问"有没有更优解"；
> 驳回项逐条给出回码依据，不凑数；落地项必带可证伪测试 + 变异实证 + 级联。

## 0 取证方法

- 全量门禁电池（run-gates.py 111 把）作起点落地核查：PASS 102 / FAIL 1（libtest）/ UNRUN 8
  （docdelta/actgate/perfthrottle/backendlog/operlog/endpcov/helmmatrix/nginx，环境缺位）。
- 三路 Explore agent 并行只读深审（后端 / 前端 / 门禁 e2e），带 b198 排除清单；主审逐条回码复核。
- **主审独立深挖**：起点 libtest 真红逐层定位（失败断言 → 语义 → 历史裁决 → 对称专测）。

## 1 落地项（本轮唯一真红，含级联 + 可证伪）

### 1.1【P1·测试基建真红】libtest FAIL：b198 fail-closed 改造后 WARN 留痕守卫判据过时

**根因（全量门禁电池抓到 + 主审逐层回码）**：`fail_closed_guard::audit_tenant_attribution_failures_are_logged`
按字符串计数要求 `sys_role_handler.rs` 有 ≥1 处 "审计归属预读失败" 的 WARN 留痕
（`cases` 含 `("src/handler/sys_role_handler.rs", 1)`）。但 b198 为修 WebHook 事件租户口径，
把 role.edit 的审计归属预读从 `match Ok + Err(warn 回落)` 升级为 fail-closed
`get_role_by_id(dto.role_id, None).await?`——WARN 回落路径被删除，计数从 1 变 0，测试 panic
（`fail_closed_guard.rs:125`）。b198 只跑了变化面（纯函数单测 + webhook service 单测），
未跑全量 libtest，导致这条跨文件守卫回归潜伏一轮，本轮起点全量电池才暴露。

**这与 user 侧完全同构**：`user.updated` 早在 b71 就从"WARN 回落"升级为 fail-closed，
并建有专测 `user_event_tenant_must_come_from_authoritative_read`；该专测注释明确写
"user 侧另有专测，故 `audit_tenant_attribution_failures_are_logged` 不含 sys_user_handler.rs"。
role 升级后应同样移出旧口径表，而非要求它退回 fail-open。

**方案分析**：
- 候选 A：把 WARN 留痕加回 role.edit（恢复 `match Ok + Err(warn 回落)`）。**否决**——
  这是退回 fail-open 口径，与 b198 修复方向相反；读失败时事件会再次错误归属（缺陷复发）。
- 候选 B：只把 role 从 `cases` 移除，不补专测。**不足**——role 的 fail-closed 接线就没有任何
  守卫（b198 只测了纯函数 `event_tenant_id`，没测 handler 是否真的用它），下次改回去无人拦。
- 候选 C（**采纳**）：让 role 与 user 完全对称——① role 从旧口径 WARN 表移出（注释说明升级口径）；
  ② 新增专测 `role_event_tenant_must_come_from_authoritative_read`，锁三件事：edit 必须 `?` 权威
  读取、不得出现 `.unwrap_or(operator.tenant_id())` 回落、改/删事件必须经 `event_tenant_id`
  单一事实源决议（≥2 处）。既解真红、又补上 b198 缺失的 handler 层守卫。

**级联**：仅 `src/handler/fail_closed_guard.rs`（测试基建），不改任何生产逻辑；rustfmt 归一格式
（首版 `.match_indices(...)` 换行不符 rustfmt，cargo fmt --all 后 FMT_EXIT 0）。

**证伪**：变异把 role.edit 的 `.await?` 改成 `.await.unwrap()` 后，新专测精确报
"edit 必须以 `?` 读取目标角色租户归属（不得静默回落）"（MUTANT_EXIT=101），还原后绿。
（另试 `unwrap_or_default()` 因 RoleVo 无 Default 编译失败——编译错误不算证伪，已弃用该变异。）

## 2 验证（变化面，本轮增量）

| 判据 | 读数 |
| --- | --- |
| 全量门禁电池（起点落地核查） | PASS 102 / FAIL 1（libtest）/ UNRUN 8 |
| **libtest 门禁（修复后复核）** | **PASS（起点 FAIL → PASS）**；全量 `cargo test -j4 --workspace --lib` = 2380 passed / 0 failed / 1 ignored |
| fmt 门禁（修复后复核） | PASS（首版 FAIL，cargo fmt --all 归一后转绿） |
| cargo clippy --workspace --all-targets -D warnings | EXIT=0 |
| fail_closed_guard 定向测试 | 10/10（含新增 role 专测） |
| 变异实证（role `.await?`→`.unwrap()`） | 精确变红（MUTANT_EXIT=101）、还原绿 |
| 悬挂审计 / stash | dangling_audit PASS（无新增不可达）/ 三仓无 stash |

**浏览器面 e2e / 前端测试跳过**：本轮唯一改动是后端测试基建（`fail_closed_guard.rs`），生产逻辑、
前端组件、嵌入式产物均未变，按"只测变化面"不跑浏览器 e2e 与前端 vitest。全量断面仍属 b180。

## 3 判定不落地 / 挂账（逐条回码取证）

- 【后端 agent】无 P0/P1。唯一存疑"WebHook finish_log 失败卡中间态"——回码 `sys_web_hook_service.rs`
  的 finish_log 失败分支已落 log 行并计入指标（b191 已修同族），判定为合理设计，**驳回**。
  其余读-判断-写竞态、多租户三态、权限契约、fail-open、资源背压、出站 RAII 均已确认防护到位。
- 【前端 agent】无 P0/P1。三条存疑：monitor/health `loadHealth`（展示侧、无写侧事故、状态标签仅做
  展示）、report/designer `handlePreview`（仅展示 loading 标志、无写侧事故）、HeaderNotice 同类
  ——均按"后果轻/窗口小、无写侧事故"驳回（与 b198 同类裁决）；记台账供累计阈值再议。
- 【门禁 agent】无 P0/P1。唯一存疑"tenant-audit --gate 基线缺失静默 PASS"——回码
  `tenant-audit.mjs:1225-1273` 的 `readBaseline()` + `gateAgainstBaseline()` 对 `!baseline` /
  `baseline.full !== true` / `!FULL` 均有硬失败 `process.exit(1)`，事实已有 fail-closed 防护，
  判定证据不足，**驳回**。其余 prod_face/view_reachability/载体/门禁数均已确认。
- 【主审独立】深挖三路 agent 未覆盖的"增量轮只测变化面导致跨文件守卫潜伏"流程缺口——
  本轮已通过补 role handler 层专测把 b198 回归的载体钉住；流程节奏按用户强指令维持增量。

## 4 悬挂提交分析

三仓 `git fsck --dangling --no-reflogs`：无新增不可达提交（vue 5 枚均在 dispositions 定性为历史
归档包装作废件，axum 0 commit），`dangling_audit.py` 判 `✅ 无新增不可达提交`，三仓无 stash。
**无待合并悬挂提交**。本轮只有 axum 单仓测试文件改动（无 vue 改动），vue commit hook 不触发，
不产生新的 lint-staged WIP。

## 5 提交与门禁数（终态）

- **提交**：axum `cb1e6a5`（role 事件租户守卫改 fail-closed 专测，收口 libtest 真红，
  1 文件 31 插入）; vue 本轮无改动（不触发 lint-staged，无新 WIP）; 根仓（b199 台账 + gitlink）。
- **门禁数**：run-gates 111 把不变（本轮未新增门禁，仅在既有 fail_closed_guard 测试模块内
  改判据 + 新增 1 专测）。
- **三仓干净**：提交后 axum/vue 工作区无改动；根仓 gitlink 指向 axum `cb1e6a5` / vue `b839eb4`。
- **悬挂**：无新增 WIP、无待合并悬挂，red=[]，dispositions/archived 不变。
