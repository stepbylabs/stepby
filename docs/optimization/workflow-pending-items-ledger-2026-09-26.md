# 业务审批工作流引擎 · 全量待办台账（未开始执行项 + 后续处理项）

> **生成时间**：2026-09-26（独立台账文档，非方案追加章节）
> **触发**：福哥「重新核查分析 workflow 方案中是否还有其它没有核查分析的地方？每个章节都需要核查分析，是否真的执行落地，是否有未完成的项，是否有需要排版或者前置条件所以未实施的项，是否有需要优化增强的地方，是否同步对产生影响的地方进行优化修复，是否还有其它遗漏？是否还需要进行其它优化？将文档中的所有未开始执行的项和分析出来需要后续处理的项详细记录到新的文档」
> **来源范围**：`docs/optimization/topic-workflow-approval-final-2026-09-23.md`（v5 最终版，770 行）**全 8 章逐章核查**（§0 摘要 / §1–§3.6 六~七轮发现 / §4 优先级总表 批次 0–5 / §5 定案摘要 / §6 自检 / §7 实施落地记录 7.1–7.12 / §8 收敛声明）
> **方法**：逐项**回代码取证**（Read/Grep，**不采信文档自陈**）+ 2 个独立子代理并行核查（业务功能落地 / 批次项与现存缺陷）+ 本人对 2 项 P0 结论**亲自复核**
> **性质**：**登记台账 + 待决策清单**。本轮**只核查与登记，未改动任何代码/测试**。
> **基线**：`stepby-axum c8573e0` / `stepby-vue 31ee7ff` / 根仓 `59eea47`（三仓工作树 clean、dangling 0）
>
> **➡️ 三专题统一入口（2026-09-26 新增）**：本文与多租户台账、SSO 终稿的"未执行项 + 需后续处理项"已**合并去重并回代码取证**，统一登记在
> **[`all-topics-open-items-2026-09-26.md`](all-topics-open-items-2026-09-26.md)**（含 MT/SSO/WF/X 四组编号与建议执行顺序）。
> 本文保持原状；**新增/变更待办请同时更新该总台账**。
> **⚠️ 后续状态更新（2026-09-26）**：本台账生成后，W-1（`deny_by_default` fail-open）、W-3、W-4、W-5、W-6、W-8、W-12、W-13、W-14、W-15 **已实施**；W-7/W-9/W-10/W-11/W-16 **仍在进行中**；§3 的 **D-1..D-8** 与 **I-2** 文档订正**已落地**（逐条状态见 §1/§3/§5 各条"状态"行）。故 §0 下文"最重要的 3 项发现"中的第 1、3 项（W-1、W-6）**已闭环**，保留原文仅为记录当时的核查结论。
>
> **✅ 第二批状态更新（2026-09-26）**：本轮完成 **W-7 / W-9 / W-10 / W-11 / W-16 / W-17 / O-2 / O-4 / O-5** 落地，并对 **W-8 / W-12 / W-13 / W-14 / W-15** 做第二批补强；同时新发现并修复 **N-5 / N-6 两项 P0 安全缺陷**。§1 中原"进行中"的 5 项（W-7/W-9/W-10/W-11/W-16）**全部转"已实施"**，§1 未开始项清零（仅剩 W-18/W-19 需求驱动项）；详见各条"状态：已实施（2026-09-26 第二批）"行、§4 与 §6。
>
> **✅ 第三批状态更新（2026-09-26）**：新增 **N-7**（存量库 `sys_dept.leader_user_id` 全 NULL → **部门主管审批整链 P0 业务阻断**）并**已修复**——`initialize` 增加每次启动执行的幂等平台部门主管回填 `ensure_platform_dept_leaders`，并以**可证伪单测**锁定（`dept_leader_backfill_tests`）。同时收口**不可证伪回归测试**（原集成用例跑 `Migrator::up`，迁移自身已回填 ⇒ 恒绿）与其同源缺陷：该修复首版因 `DbErr`/`anyhow` 错误类型不匹配**从未编译通过**，故「已写代码」≠「已生效」——本轮以门禁编译红态暴露并修正。详见 §6-N-7。
>
> **✅ 第十批 / 第十一批状态更新（2026-09-26）**：本轮为**跨专题收口**，workflow 本体无未执行项。相关联动：①**审计器新增 R9「白名单函数调用点复核锁」**——R1 白名单按 `file::fn` 函数级豁免会让白名单函数永久免检，R9 把其**调用点**重新纳入门禁（`callSites` 登记 43 条，零真缺口），flow 侧白名单条目（`find_todo_page` / `count_pending` / `find_by_biz_round` / `find_timeout_candidates` / `find_done_page` 等）**同样受该锁保护**；②多租户侧 MT-2（R1 61→0）/ MT-3（R3 10→0）/ MT-4（域名链路启动自检）/ MT-6（pg·mysql EXPLAIN 实测）与 **19 处文档失真订正**已收口；③部署检查项（反代白名单 / ACME / 索引计划 / 多实例扫描锁 / SSO 告警）已汇总进 `deploy/README.md §7.1`。逐项见 `multitenant-pending-items-ledger-2026-09-25.md` §8.14 / §8.15。
>
> **✅ 第四批状态更新（2026-09-26）**：**台账 §1 未开始项全部清零**。本轮落地 **W-18**（gen_table 新增 `flow`（审批单据）模板分类 —— 7 个外置模板加 `{% if is_flow %}` 条件块产出「审批投影列 + 提交审批动作」，生成适配层**调用真实引擎** `engine_open_round` / 复用 `resolve_node_assignees`，非 mock）与 **W-19**（`biz_type` 泛化：注册表 `biz_type::{DEMO_DOC, ALL, is_registered}` + 引擎写入入口 `engine_open_round(&DatabaseTransaction, OpenRoundSpec)` 显式收 `biz_type`；审批人解析下沉为**模块级自由函数** `resolve_node_assignees(&impl ConnectionTrait, …)`，使生成代码可在**自己的事务**内单点复用引擎语义）。**S-1 / S-2 两项声明关闭项按拍板落地**：S-1 = `[flow].scan_lock_enabled`（默认 false）+ `scan_lock_ttl_secs`（默认 300）+ scheduler 作业接入 Redis NX/EX 锁与 Lua CAS 释放；S-2 = 补单测 `test_msg_site_illegal_to_addr_silently_succeeds` **锁死**「非法 `to_addr` 静默成功」既有契约（不与全系统 dispatch 语义分叉）。逐条状态见 §1.4 / §2 / §6。

## 0. 口径与总览

- **状态口径**：`未开始`＝无代码；`部分实施`＝有骨架但不完整；`文档滞后`＝代码已做但文档记未做；`文档结论错误`＝文档描述与代码事实相反；`声明关闭`＝方案显式决定不做但未按原技术方案落地。
- **优先级**：**P0** 安全/事故风险；**P1** 功能不完整或需返工；**P2** 增强；**P3** 需求驱动。

| 分区 | 数量 | 一句话 |
|---|---|---|
| §1 未开始执行项（代码） | 20 | **P0×2**（含 1 项安全文档错误）、P1×4、P2×9、P3×5 |
| §2 前置条件 / 声明关闭项（需拍板确认） | 3 | 单实例假设、to_addr fail-fast、扫描锁 |
| §3 文档一致性 / 订正 | 8 | 含 **2 项结论性错误**（`deny_by_default` 默认值、§8 与 §7 自相矛盾） |
| §4 需优化增强 | 5 | 超时提醒策略、已办视图、错误码文案、多租户合流、审计器覆盖 |
| §5 影响面未同步 | 4 | flow tenant 过滤、矩阵登记准确性、审计器、`tenant.rs` 常量 |
| §6 遗漏与新发现 | 9 | 含 **3 项安全缺口**（`state.rs` 残留 `expect` panic + **N-5 config 顶层键被表段吞掉** + **N-6 nest 前缀 RBAC 失配**）+ **3 项第三批新发现**（**N-7 部门主管回填缺失 P0 业务阻断** + **N-8 前端 `userStore.state.permissions` 页面崩溃** + **N-9 e2e 非法选择器/恒真断言**） |
| §7 已闭环对照 | 30+ | 供复查排除，避免重复怀疑 |

**本轮最重要的 3 项发现**（按风险排序）：

1. **【P0 安全】`permission_deny_by_default` 实际为 `false`（fail-open）**，而文档 §3.5.1 明确称"**默认 `true`**、默认配置下未登记路径**确定 403**"——**方向相反**。若按文档理解"已默认 fail-closed"，则不会去改配置，未登记权限的路径将**静默放行**。（本人已亲自核实 `config/config.toml:36 = false`）
2. **【P1 安全/一致性】flow 未接入多租户过滤的关键读路径**：`find_todo_page` / `count_pending` / `find_by_biz_round` / `find_timeout_candidates` **无 `tenant_scope`**；而 §7.7 称"flow 侧无需本轮动作，随 Phase 2 统一落地"，Phase 2 已推进多轮但 flow 只接了 3 处。
3. **【P1 缺陷】`state.rs` 锁中毒 `expect` 未清干净**：`5-3` 声称已修，实际只改了 `:166`（`broadcast_to_user`），`:139`（register）/ `:148`（unregister）**仍是 `.expect("ws_users RwLock poisoned")`** ⇒ 同类 panic 风险残留。

---

## 1. 未开始执行项（代码层）

### 1.1 P0 —— 安全 / 事故风险

#### W-1 `permission_deny_by_default` 实际 fail-open，与文档结论相反【文档结论错误 + 生产配置风险】

- **事实（本人复核）**：`stepby-axum/config/config.toml:36` = `permission_deny_by_default = false`；`settings.rs:39-40` 标注 `#[serde(default)]`（bool 缺省 = false）；`settings.rs:883` 注释明示"缺省保持 false(fail-open)"；仅 `from_env_only()`（`settings.rs:973`，文件缺失回退 `:798-821`）与测试夹具（`:1164`/`:1222`）为 `true`。
- **文档 §3.5.1（V6-E1，标 P0）原文**：称该开关"**默认 `true`**，不是'若开启'"⇒ 与代码事实**相反**。
- **影响**：`middleware/permission.rs` 对"未在 `PERM_ROUTE_TABLE` 登记且非登录白名单"的路径，在 `false` 时**放行**。任何新加路由若漏登记即静默可访问（无 403 提示），安全假设被高估。
- **建议**：①**订正文档**（见 §3-D1，标 P0 级文档错误）；②按部署口径拍板——若要求生产 fail-closed，需在 `config.toml` 改 `true`（或显式设环境变量 `PERMISSION_DENY_BY_DEFAULT=true`）并回归全量 e2e（未登记路由将开始 403，可能暴露此前被放行的路径）。
- **优先级**：**P0**（安全假设错误）。

> **状态**：**已实施（2026-09-26）**——serde 缺省改 `default_deny_by_default()`（缺键 = `true`，fail-closed）；`config/config.toml`、`config/config.toml.example`、`config/config.toml.prod` 均在**顶层**显式 `permission_deny_by_default = true`；新增两单测 `test_deny_by_default_defaults_to_true` / `test_shipped_config_template_is_fail_closed` 锁定。文档订正见 §3-D1。

#### W-2 flow 未接入多租户过滤的关键读路径（跨租户可见面）

- **事实**：`repository/sys_flow_task.rs` 仅 `find_first_pending_by_biz(:87-101)` 带 `tenant_scope`；`find_todo_page(:35-77)`、`count_pending`、`find_by_biz_round(:64)`、`find_timeout_candidates(:160-173)` **无租户收敛**。`repository/sys_flow_log.rs` 仅 `find_timeline` 带；`repository/flow_demo_doc.rs` 仅 `find_all_page` 带。
- **文档状态**：§7.7 称"全系统无任何一处实际过滤——行为层尚未启用 …… flow 侧无需本轮动作，Phase 2 启动时按上句接入即可"。**已过期**（Phase 2 已落地多轮，且 `common/tenant.rs:180-183` 已把 flow 登记为 `Covered`）。
- **影响评估（逐路径）**：
  - `find_todo_page`：按 `assignee_id = me` 过滤 ⇒ 语义等价"按主体键精确收窄"（`user_id` 全局唯一 ⇒ **不串租户**），**风险低**；
  - `count_pending`：同上，**风险低**；
  - `find_by_biz_round`：按 `biz_type + biz_id` 过滤，`biz_id` 为**单据主键**（`flow_demo_doc` 自增 id，跨租户全局唯一）⇒ **风险低**，但缺"租户校验"纵深；
  - `find_timeout_candidates`：**后台扫描**（无操作者上下文，应跨租户全量）⇒ **设计正确**。
- **结论**：**当前不可利用**（各路径均由全局唯一键收窄），但与 `TENANT_FILTER_MATRIX` 登记为 `Covered` 的口径**不完全一致**（登记口径应写"按主体键收窄"）。
- **建议**：①在矩阵文档为 flow 补注"`find_todo_page`/`count_pending`/`find_by_biz_round` 属**按主体键精确收窄**、`find_timeout_candidates` 属**后台任务**"（不改代码，仅订正登记口径）；②若要纵深防御，给 `find_by_biz_round` 加 `tenant_scope`（其余保持）。
- **优先级**：**P1**（登记口径一致性）/ **P2**（代码纵深）。

> **状态**：**已闭环（2026-09-26 第七批 + 第八批）** —— **建议①（登记口径订正）已落**：矩阵文档 `tier2-filter-matrix-2026-09-25.md` §2/§4 已补注「`find_todo_page`/`count_pending` 属按主体键精确收窄、`find_timeout_candidates` 属后台任务」（见 §5-I-2）。
> **建议②（代码纵深）已实施（第八批）**：`SysFlowTaskRepository::find_by_biz_round` 增加 `tenant_scope`，调用方（`approve_or_reject` 的节点聚合判定）传**被推进 task 的 `tenant_id`**（`Some(tid)` 精确匹配）；回归锁 `test_flow_find_by_biz_round_is_tenant_scoped`（链路 21，可证伪：移除过滤即返回 2 行）。
> 未加过滤的三处经复核**均为设计正确**：`find_todo_page` / `count_pending`（按 `assignee_id = me`，`user_id` 全局唯一 ⇒ 语义等价按主体键收窄）、`find_timeout_candidates`（后台扫描，**应当**跨租户全量）。
> 另第七批已顺带修复同族真实缺陷：`find_titles_by_biz` / `find_titles_by_ids`（已办视图标题**跨租户泄漏**，见 §6-N-10）。

### 1.2 P1 —— 功能不完整

#### W-3 加签功能未实现（方案 §7.6 已给出收敛方案）

- **事实**：`service/sys_flow_service.rs:464-480` 的动作只有 `approve` / `reject` / `withdraw` / `transfer`，无 countersign-add；`router/flow_router.rs:35` 无对应路由。
- **方案（§7.6 已定，P1 首位）**：`POST /system/flow/task/{taskId}/countersign-add { toUserId }` —— 对当前节点 INSERT 一条 pending 会签行（`task_type` 转 `countersign`），复用提交时快照事务模式；唯一索引 `uk_flow_task_biz` 天然防重；**不违反 D2**（D2 禁运行时重算策略，显式加签是运营动作且有流水）。
- **影响面（需一并处理）**：①`tenant.rs` 的 `TENANT_FILTER_MATRIX` 若新增路由需同步登记；②`PERM_ROUTE_TABLE` + `PROTECTED_ROUTES` 三护栏同步（**只加 `PERM_ROUTE_TABLE` 会测试假绿+运行时 403**，见 V6-E2）；③前端 `flow/index.vue` 加按钮 + i18n 双语；④集成测试补"加签后聚合"用例。
- **优先级**：P1。

> **状态**：**已实施（2026-09-26）**——`sys_flow_service::countersign_add`（`service/sys_flow_service.rs:873`）+ handler/router；三护栏同步（`permission.rs:813` 白名单 + `:1489/:1516` PROTECTED_ROUTES）；集成用例 `test_flow_countersign_add`（`integration_tests/flow.rs:755`）。

#### W-4 离岗转办挂接未实现（4-7）

- **事实**：`service/sys_user_service.rs` grep `flow`/`transfer` **零匹配**；`sys_flow_service.rs:772-780` 无 `handle_user_disabled`；现有语义仅"转办目标校验挡住转给停用用户"，**存量 pending 待办需人工转办**。
- **方案（§7.6 已定，P1）**：`flow_service.handle_user_disabled(user_id)` —— 停用用户的 pending task 自动转 `sys_dept.leader_user_id`（部门主管），主管不可用转 `admin(1)`，`operator_id=NULL` 写 transfer 流水；在 `sys_user_service` 的 `remove` / `changeStatus` 两个挂接点调用（与 5-3 同风格）。
- **影响面**：①需确认 `sys_user_service.rs:507/545`（文档标称挂接点，**行号需核**）当前实现；②转办目标可能为停用用户 ⇒ 需链式回退；③补集成测试。
- **优先级**：P1。

> **状态**：**已实施（2026-09-26）**——`sys_flow_service::handle_user_disabled`（`service/sys_flow_service.rs:1286`）；挂接点转入 `handler/sys_user_handler.rs:600`（`state.flow_service.handle_user_disabled(user_id)`）。

#### W-5 管理视图 `data_scope` 未实现（2-5 部分）

- **事实**：`sys_flow_service.rs:976-987` 的 `all_page` **仅按 `tenant_scope` 过滤**，未按操作者 `data_scope` 二次过滤；`handler/flow_handler.rs:121-130` 未计算部门树。工具函数存在（`common/data_scope.rs:26`、`repository/sys_dept.rs:53`）但**未用于 flow**。
- **文档**：§7.5 称"当前菜单仅授 role 2，role 2 的 data_scope 待核——非超管持键时将看到全量单据"；§7.6 定案"管理视图只做**部门树 + 本人**过滤（复用 `min_data_scope` + `find_descendant_ids`），**否决 custom_sql 套 doc 表**"。
- **影响**：持 `system:flow:list` 的非超管用户可看到**全量单据**（跨部门）⇒ 管理视图越权可见面。
- **建议**：按 §7.6 定案实现（部门树 + 本人；`custom_sql` 明确只作用于用户管理）；补 `min_data_scope` / `find_descendant_ids` 复用测试。
- **优先级**：P1（文档原标 P0→§7.6 收窄为 P1）。

> **状态**：**已实施（2026-09-26，W-5）**——`repository/flow_demo_doc.rs` 新增 `FlowDocScope`（`All`/`Depts`/`Applicant`），`find_all_page` 改为「租户 `tenant_scope` + `data_scope` 双层过滤」；`custom_sql` 明确不适用单据表。

#### W-6 `state.rs` 锁中毒 `expect` 未清干净（5-3 残余）【本轮新发现】

- **事实（本人复核）**：`state.rs:166` 已修为 `unwrap_or_else(|e| e.into_inner())`，但 **`:139`（`register_ws_user`）与 `:148`（`unregister_ws_user`）仍是 `.expect("ws_users RwLock poisoned（…）")`**。
- **文档**：§7.1/§7.5 称 5-3"已修"；§4 批次 5 表格仍标 5-3 为"❌（低风险，可顺手改）"⇒ **修了 1/3，且文档两处表述不一致**。
- **影响**：任一线程在持锁时 panic ⇒ 锁中毒 ⇒ 后续 `register_ws_user`/`unregister_ws_user` 调用**立即 panic**（WS 连接注册/注销链路可被放大为进程级故障）。
- **建议**：照 `:166` 同款改这两处；顺带 grep 全仓其它 `expect("...lock poisoned...")` 统一收敛。
- **优先级**：P2（文档标低风险，但属真实缺陷且修复成本极低）。

> **状态**：**已实施（2026-09-26，W-6 收口）**——`state.rs` 的 `register_ws_user`（`:138`）/ `unregister_ws_user`（`:144`）/ `broadcast_to_user`（`:162`）**三处**均已改为 `unwrap_or_else(|e| e.into_inner())`。

### 1.3 P2 —— 增强

#### W-7 超时提醒无次数上限（§7.10-1 方案盲区）
- **事实**：`sys_flow_service.rs:1030-1071` —— 每过一个提醒间隔（默认 1h）即再提醒，**无次数上限、无升级策略**。
- **影响**：长期未处理的待办会**无限重复打扰**（1 天 24 条、1 周 168 条站内审计记录）。
- **建议（需拍板策略）**：①"N 次后升级提醒给部门主管/管理员"；或②"最多提醒 N 次"；或③"仅提醒 1 次 + 待办列表红点常驻"。推荐③+①组合（首次提醒→超 N 天升级主管），成本低且闭环。
- **优先级**：P2（需产品拍板）。

> **状态**：**已实施（2026-09-26 第二批）**——采用推荐组合「**首次提醒一次（DB `last_reminded_at` 为事实源，Redis SETNX 仅作多实例互斥窗口）+ 首提后超 N 天升级申请人部门主管（不可用回退 admin，跳过 assignee/申请人本人）+ 待办红点常驻**」。集成测试 `test_flow_timeout_escalation`（`integration_tests/flow.rs:995`）。S-3 策略选择随之拍板。
> **配置与周期语义对齐（2026-10-01）**：配置定名 `[flow].remind_escalate_days`（u64，默认 3，**0 = 关闭升级**；替代初版 `escalate_after_hours`），升级周期改由 **DB `last_reminded_at` 驱动**——升级提醒同样重写该字段 ⇒ 自动进入下一个 N 天周期，Redis 仅保留多实例互斥窗（初版 7 天 TTL 去重在 Redis 清空后会周期性重复升级，已废除）；判定抽为纯函数 `should_escalate(last_reminded_at, now, days)`（单测 `should_escalate_covers_all_branches`，6 分支含边界）。附带修复：`transfer_if_pending` 换持有人时重置 `last_reminded_at`（否则转办后新持有人永远收不到首次提醒）。升级提醒补写 `timeout_remind` 流水（comment=「超时升级提醒（部门主管）」，operator_id=NULL）。

#### W-8 "已办"列表视图缺失（§7.10-2）
- **事实**：`router/flow_router.rs:16-38` 无 `/system/flow/done`；前端 `views/system/flow/index.vue:13-141` 仅 todo / mine / all 三 tab。
- **影响**：审批人处理完的任务从待办消失，**无"我审批过的"入口**（只能从管理视图时间线翻找）⇒ 体验缺口。
- **前置**：**必须先补索引** `idx_flow_log_operator (operator_id, acted_at)`（见 W-12），否则查询走全表扫描。
- **优先级**：P2。

> **状态**：**已实施（2026-09-26 第二批）**——新增 `GET /system/flow/done`（`router/flow_router.rs` + `handler/flow_handler.rs` + `service::done_page` / `repository/sys_flow_log::find_done_page`），**仅登录白名单**；口径 = `operator_id = 本人` 且 action ∈ {approve, reject}，按 actedAt 倒序；返回 `FlowDoneVo`（流水字段 + 按 biz_id 批量联查补 `title`，避免 N+1）。前端新增「已办」tab。集成测试 `test_flow_done_view`（`integration_tests/flow.rs:871`）；索引 W-12 同批落地。

#### W-9 一致性巡检未实现（2-10）
- **事实**：`sys_flow_service.rs:1020-1073` 的 scan **无聚合校验/漂移告警**；`scheduler/mod.rs:470-523` 同。
- **方案（§7.6 定案）**：**并入 `flow_timeout_scan` 同一 Job 尾部**（每轮扫描后聚合校验：round 内 pending 存在但 doc ≠ pending 等，漂移仅告警）——省一个调度位与重复 clone 链。
- **优先级**：P2。

> **状态**：**已实施（2026-09-26 第二批）**——并入 `flow_timeout_scan` **同一 Job 尾部**（`FlowScanOutcome.drift`），双向漂移检测：A 单据 pending 但无 pending 待办（可能卡死）/ B 有 pending 待办但单据非 pending（幽灵待办），**仅告警不回写**。实现 `SysFlowService::inspect_consistency`（`service/sys_flow_service.rs:1612`）。

#### W-10 看板"我的待办"卡片未实现（4-8）
- **事实**：`flow/index.vue:289` 的 `flowPendingCount` 仅审批页使用，dashboard **无引用**。
- **方案**：复用 `pending_count` 接口加卡片（dashboard 卡片体系现成）。
- **优先级**：P2。

> **状态**：**已实施（2026-09-26 第二批）**——前端新增 `FlowTodoWidget.vue`（复用 `flowPendingCount()`，失败静默隐藏、数量 0 也显示、点击跳审批中心），注册进 `dashboardLayout.ts` 的 `WIDGET_REGISTRY`（`id: 'flowTodo'`，`defaultSpan: 8`、`resizable: true`）。

#### W-11 审批记录 Excel 导出未实现（4-9）
- **事实**：`router/flow_router.rs:16-38` 无 export 路由/handler。
- **方案**：复用 `common/excel` + 可借 `sys_task` 进度中心（大导出走异步进度）。
- **影响面**：新路由需三护栏同步（`PERM_ROUTE_TABLE` + `PROTECTED_ROUTES` + `sys_menu.perms`）+ 新 perms 需评估是否可授租户（`TENANT_FILTER_MATRIX`）。
- **优先级**：P2。

> **状态**：**已实施（2026-09-26 第二批）**——新增 `POST /system/flow/export`（表单编码，支持 `status` 筛选与 `fields` 字段选择），**权限键复用 `system:flow:list`**（关键决策：导出与列表**可见范围必须完全一致**，同样叠加租户 + data_scope，否则导出成为数据泄露旁路；故不新增独立权限键，省去菜单种子+迁移+契约测试+租户可授性评估五处同步）。集成测试 `test_flow_export_excel`（`integration_tests/flow.rs:1088`，回读 xlsx 断言表头与内容）。前端在管理视图加「导出」按钮。

#### W-12 `idx_flow_log_operator` 索引未补（§7.11 前瞻缺口）
- **事实**：`migration/src/m20260923_000002_flow_module.rs:519-536` 与 `initialize/mod.rs:769-773` 的 flow 索引**均只有 4 个**，无 `(operator_id, acted_at)`。
- **影响**：**W-8 已办视图的前置条件**（`operator_id=me` 查询现有索引不覆盖 ⇒ 全表扫描）。
- **建议**：随 W-8 同批补迁移 + `initialize` 兜底（注意"迁移只进不退"，须开**新**迁移文件）。
- **优先级**：P2（W-8 的前置）。

> **状态**：**已实施（2026-09-26 第二批）**——新增迁移 `m20260926_000008_flow_log_operator_index.rs`（`idx_flow_log_operator (operator_id, acted_at)`），并在 `initialize/mod.rs::ensure_flow_indexes` 同步兜底（迁移只进不退）。

#### W-13 超时幂等 / 撤回后待办消失的显式集成用例未补（4-5 部分）
- **事实**：`integration_tests/flow.rs:183-217` 的 withdraw 用例**只断言 doc 状态**，未断言"admin 待办消失"；**无超时 scan 两轮幂等用例**（仅有并发审批幂等 `:375-427`）。
- **方案（§7.6 定案）**：超时幂等可**直调** `scan_timeouts_with_redis` 跑两轮断言第二轮 `skipped`；"撤回后他人待办 cancelled"在 demo 语义下等价"撤回后待办消失"（admin 待办即唯一 pending）可断言；真正双审批人 fixture 成本不值。
- **优先级**：P2。

> **状态**：**已实施（2026-09-26 第二批）**——`test_flow_withdraw` 增补「撤回后他人待办消失」断言；新增 `test_flow_timeout_scan_idempotent`（`integration_tests/flow.rs:926`，直调 scan 三轮：无候选 → 提醒 1 次 → SETNX 去重 skipped=1，并断言 `timeout_remind` 流水 `operatorId=null`）。

#### W-14 PAT 边界无集成用例（2-11′ 测试缺口）【本轮新发现】
- **事实**：`sys_flow_service.rs:459-463`(act) / `:674-678`(withdraw_by_doc) / `:824-828`(resubmit_demo) 已做 `is_pat` 校验（方案 S 已落地 ✅），handler 侧 `flow_handler.rs:178/199/214` 传 `operator.is_pat()`；但 **`integration_tests/flow.rs` 无任何 PAT 用例**。
- **影响**：PAT 禁写这条**安全边界无回归防线**，后续重构可能静默破坏。
- **建议**：补 1 条集成用例（持 PAT 调 approve ⇒ 断言 400/403；只读列表放行）。
- **优先级**：P2（安全边界的回归防线）。

> **状态**：**已实施（2026-09-26 第二批）**——新增 `test_flow_pat_boundary`（`integration_tests/flow.rs:450`）：PAT 只读待办/管理列表放行 200；approve/withdraw/resubmit/transfer 全部 400；被拒后无副作用。

#### W-15 flow 带参路径参数名回归测试未补（1-13 部分）
- **事实**：router `flow_router.rs:25/29/33/35` = `{taskId}` / `{docId}`，与 `PERM_ROUTE_TABLE` **逐字一致**（当前无风险）；但 `permission.rs:1488-1531` 的参数名回归测试**只覆盖 10 个 DELETE，无 flow**。
- **影响**：V6-E3 的"参数名不一致 ⇒ 静默 fail-open"**当前不成立**，但无回归锁 ⇒ 后续改名可能引入静默放行。
- **优先级**：P2。

> **状态**：**已实施（2026-09-26 第二批）**——`middleware/permission.rs` 新增 `test_flow_param_names_match_router`（`permission.rs:1514`，5 条带参路由钉死）。

### 1.4 P3 —— 需求驱动

| 编号 | 项 | 事实 | 建议 |
|---|---|---|---|
| W-16 | swagger `paths` 未注册 flow（1-9 部分） | `docs.rs:36-134` 的 paths 无 flow/task/msg/oauth | §7.6 定案：与 task/msg/oauth/webhook **同批**专项补（单补 flow 反而不一致） |
| W-17 | 移动端适配（4-4） | `flow/index.vue:464-471` 无媒体查询/响应式 | 随项目既有移动端检查轮 |
| W-18 | gen_table 审批单据模板（4-10） | 有 `entity/gen_table.rs`，无 flow 模板 | **已实施（2026-09-26 第四批）**：`tpl_category="flow"` —— 7 模板 `{% if is_flow %}` 分支（审批投影列 8 列 + `submit_flow` 动作），生成适配层调用真实引擎（非 mock）；见下表状态行 |
| W-19 | `biz_type` 仅 service 硬编码（§7.11-4 部分） | `entity/sys_flow_task.rs:35-37` 列已建、查询按 `biz_type` 过滤；但 `sys_flow_service.rs:37` 硬编码 `BIZ_TYPE_DEMO` | **已实施（2026-09-26 第四批）**：`biz_type` 注册表 + `engine_open_round` 显式收 `biz_type`，demo 流改为调用引擎；见下表状态行 |
| W-20 | `docs/migrations.md` menu_id 段位表（1-10 部分） | **已由 `docs/optimization/menu-id-registry.md:17` 完整落地**（3600-3611 段） | **文档滞后**：§7.9-8 已订正为"已落地"（见 §3-D5） |

> **状态（2026-09-26 第二批）**：**W-16 = 已实施**——已批量补齐 swagger paths：**flow（12 个端点）+ task（3）+ msg（18）+ webhook（14）**，并补 `system-flow` tag 与 flow 实体/DTO schema（含 `FlowDoneVo`）。**W-17 = 已实施**——flow 页新增 `@media (max-width: 768px)` 适配，并以 `matchMedia` 在小屏取消操作列右侧固定（EP 2 固定列用 sticky 实现，纯 CSS 无法可靠取消）。W-20 为文档滞后、已订正。
>
> **状态（2026-09-26 第四批）**：**W-18 = 已实施** —— ①`templates/{entity,migration,service,handler,router,api,index}.tera` 共 7 个模板加 `{% if is_flow %}` 条件块（ctx 由 `render_templates` 注入 `is_flow = table.tpl_category == "flow"`），产出「8 个审批投影列（`status`/`current_round`/`current_node_seq`/`applicant_id`/`applicant_name`/`dept_id`/`submitted_at`/`finished_at`）+ 提交审批动作」；②生成 service 的 `submit_flow` 在**同一事务**内先条件更新投影（`rows_affected != 1` → 400 幂等）再调 `engine_open_round`，审批人由 `resolve_node_assignees` 解析（**不复制引擎规则**）；③硬门禁 `biz_type::is_registered(BIZ_TYPE)`（未登记显式 500，不静默放行，与 W-19 注册表契约闭环）；④前端 `genInfoForm.vue` 下拉 + `tool.ts` 双语 `tplFlow` + `types/api/tool/gen.ts` 联合类型；⑤后端新增 `error.gen.flow_{biz_type_unregistered,status_not_submittable,nodes_empty}` 三键（zh/en 同步）；⑥单测 `test_render_templates_flow_category_emits_approval_adapter`（flow 正向 8 文件/投影列/引擎调用断言 + **crud 反向断言**不含 `submit_flow`/`current_round`）。**生成代码与引擎 API 的契合度**已按符号级逐项核对（`OpenRoundSpec` 15 字段名/类型、`NodeSpec`/`ApproverPolicy::Role{role_key}`/`Quorum::All`、`engine_open_round(&DatabaseTransaction, …) -> Result<(), ServiceError>`、`pub(super) db_to_svc/tx_to_svc` 对 `crate::service::*` 可见、`update_many().set(ActiveModel)` 与 `.transaction::<_, M, ServiceError>(|txn| Box::pin(…))` 均为本仓既有惯用法、`pascal_case` 过滤器产出 `Column::UserId`、`timeout_hours: i64` 与 `chrono::Duration::hours` 匹配、`sys_user.dept_id: Option<i64>`）。**影响面**：`render_templates` 被 preview/单表 gen/批量 gen **三条链路共用**（`gen_table_service.rs:1307/1320/1386`），`is_flow` 一处注入即全链路生效；`tpl_category` **无白名单校验**（仅 `:747` 赋默认 `crud`、`:1075` 回写），故新值不会被后端拒绝；前端 `tplSelectChange("flow")` 仅清 sub 表字段，无害。
> **W-19 = 已实施** —— ①`sys_flow_service::biz_type` 注册表（`DEMO_DOC` / `ALL` / `is_registered`）；②通用引擎写入入口 `engine_open_round(txn: &DatabaseTransaction, spec: OpenRoundSpec<'_>)`，`biz_type` **显式传入**（引擎不再硬编码 `BIZ_TYPE_DEMO`）；③`resolve_policy` / `resolve_node_assignees` 由 Service 方法**下沉为模块级自由函数**（`conn: &impl ConnectionTrait`）—— 动机是让代码生成器产出的业务适配层能在**自己的事务**（`&DatabaseTransaction`）内复用引擎语义（自审剔除 / admin 回退 / 启用态过滤），**避免生成代码复制引擎规则后各自漂移**（SeaORM `transaction()` 回调是 `for<'c> FnOnce(&'c DatabaseTransaction)` HRTB，闭包内不能借用 `&self`，故必须自由函数）；④单测 `biz_type_registry_lists_only_registered_types` + `test_flow_engine_open_round_is_biz_type_agnostic`；⑤连带修复：移除粘在 struct 上方的悬空 doc 注释。
>
> **状态（2026-09-26 第五批）**：**W-19 影响面补全（推进路径泛化）** —— 第四批只泛化了**开轮**入口，**推进路径**（`/system/flow/act`）仍以 `flow_demo_doc` 为链来源与投影目标，导致新登记业务类型（含 W-18 生成单据）在「待办 → 通过」处必然失败（**隐性假功能**）。本轮修复：①`biz_type::REGISTRY` 注册项 = `{ biz_type, chain: ChainProvider, sync_projection: ProjectionSync }`（编译期常量表；`fn` 指针返回 `'static` future 内部 `db.clone()`，规避 HRTB）；②新增 `RoundChain` / `FlowProjection` / `sync_projection` 分发（未登记 → 500 `error.flow.biz_type_unregistered`，不静默降级）；③**fail-closed 位置前移**：注册项判定先于任何写入（否则 task 行已置 approved 却报错 → 半应用状态）；④`task_detail` 仅 demo 内联单据、`inspect_consistency` 跳过非 demo 且去重键改 `(biz_type,biz_id)`、`done_page` 标题回退 task 快照（新增 `SysFlowTaskRepository::find_titles_by_biz`）；⑤`templates/service.tera` 新增 `flow_chain` / `flow_projection_sync` / `flow_registration()`，并**补齐两处安全缺口**（重提交仅原申请人 `error.gen.flow_only_applicant_can_submit`；租户一致性 `error.gen.flow_tenant_mismatch` + 提交投影写入 `tenant_id`）；⑥新测 `registry_matches_registered_types`、`test_flow_act_unregistered_biz_type_fails_closed`（断言 task 仍 `pending`、零流水），扩展模板单测 6 条断言。详见方案 §7.16。
> **第五批门禁（全绿）**：`cargo test --lib` = **854 passed / 0 failed**、`cargo clippy --all-targets -- -D warnings` = 0 警告、`cargo fmt --all -- --check` 通过、前端 `vue-tsc --noEmit` = 0 + `npm run test:run` = 777 passed；**e2e 全量三段（功能 1-75）以新二进制复跑全绿：107 + 223 + 445 = 775 通过 / 0 失败（EXIT=0）**。三仓 `git fsck` 悬挂提交 = **0**（无可合并项）。
>
> **状态（2026-09-26 第六批，新发现 6 项）**：**生成代码「真编译」校验**。前几轮对 `is_flow` 分支的验证**全部是字符串断言**——只能证明"模板写了我以为的那句话"，无法证明生成的 Rust 能编译。本轮把 flow 分类渲染结果落到 crate 内真实路径并跑 `cargo clippy --lib -- -D warnings`，**一次暴露 6 处真实缺陷**（此前仅被字符串断言掩盖）：
> ① 时态列 `java_type` 预包裹 `Option<...>` → 实体/DTO **二次包裹** `Option<Option<chrono::NaiveDateTime>>`（**crud 与 flow 均中招**，任何含可空 DATETIME 列的导入表都无法编译）；
> ② 生成 service 从 `sys_flow_service` **顶层**导入 `RoundChain`/`BizTypeRegistration`（实际在 `biz_type` 子模块）→ `E0432`（flow 专属，生成的适配层无法编译）；
> ③ 生成 handler/router 用 **camelCase** AppState 字段名与函数名（`sysUser_service` / `sysUser_routes`）→ 与本仓 `xxx_routes()`/snake_case 惯例不符，**永远找不到该字段** + `non_snake_case` 告警（crud 与 flow）；
> ④ 生成 handler 导入未使用的 `Service` 类型；⑤ 生成 entity 固定导入未使用的 `crate::common::datetime`（并改为按需导入 `chrono::NaiveDateTime`）；⑥ 生成 service 用嵌套 if → `clippy::collapsible_if`（flow 专属）。
> **修复**：① `column_type_to_rust_type` 返回**内层**类型（可空性统一由模板按 `isRequired` 决定，一处修复实体+DTO）；②③④⑤⑥ 见方案 §7.17 表格。
> **校验结果**：修复后 `cargo clippy --lib -- -D warnings` **通过且生成代码零告警**（此前 12 errors + 5 warnings）；CRUD 的 `create`/`update` 确认**逐列落库**（非空实现）。
> **回归防线**：新增单测 `test_generated_code_is_clippy_clean_by_construction`（6 点精确断言）；**配方固化进 `RUN-RECIPE.md §3.15`**（改任何 `.tera` 后必跑：dump → 拷入真实路径 → `cargo clippy --lib -- -D warnings` → 全部还原），并登记两个易掩盖缺陷的坑（手写 `rust_type`（第八批前名为 `java_type`）、未置 `is_insert/is_edit/is_list`）。详见方案 §7.17。
>
> **第六批附带修复（测试侧假失败）**：全量三段复跑时功能 51「SSO 客户端管理页正常渲染」恒 `page.goto: Timeout 30000ms exceeded`，但页面**实已渲染成功**（`.el-table` 存在、非 404、后续步骤全绿）。探针实证：该页 web-vitals 上报 `POST /monitor/frontendError/report`（类 beacon），后端**已 200**，但 Chromium 对该请求**永不触发 `requestfinished`** ⇒ 永久 in-flight ⇒ `networkidle` 永不成立。修复 = 该步改用「等 `/system/oauth/client/list` 200」的**具体数据响应**判据，复跑 `24/24`。判据与教训写入 `RUN-RECIPE.md §3.16`；**不改 web-vitals 上报**（前端指标回流为刻意功能，服务端行为正确）。
> **第六批门禁（全绿）**：`cargo test --lib` = **855 passed / 0 failed**、`cargo clippy --all-targets -- -D warnings` = 0 警告、`cargo fmt --all -- --check` 通过；e2e 全量三段复跑 = `107 + 223 + 445 = **775 通过 / 0 失败**`，并在**最终源码**上再验 `--feature=51,66` = `36/36`。
>
> **状态（2026-09-26 第七批，新发现 4 项）**：本轮改按 `RUN-RECIPE §5` 中**已登记但本会话未跑**的两条质量门核查——`cargo ts`（ts-rs 一致性，CI 强制）与 `node scripts/tenant-audit.mjs --full`（多租户审计，判据 EXIT=0 + R8.1–R8.7 全 PASS）。
> - **① 跨租户标题泄漏（审计器自动报出的 `high` 候选，已修复 + 反向验证）**：第五轮为「已办视图」新增的 `SysFlowTaskRepository::find_titles_by_biz` 按 `biz_type + biz_id IN (…)` 查询且**无租户过滤**，而唯一索引是 `uk_flow_task_tenant_biz (tenant_id, biz_type, biz_id, …)` ⇒ **`(biz_type, biz_id)` 不跨租户唯一**，他租户同号行会**覆盖**本租户标题 ⇒ 已办列表向他租户泄漏标题。同批 `FlowDemoDocRepository::find_titles_by_ids` 同款（纵深防御一并修）。
>   修复方式（择优）：**不**按"操作者租户"过滤（对平台操作者会过度收敛），而按**流水行自身的 `tenant_id`** 分组查询——`sys_flow_log` 是 done 视图数据源且自带 `tenant_id`，task/log 由 `engine_open_round` 写**同一租户**，故既不漏也不串；平台行 `tid=0` 亦精确匹配。
>   反向验证：链路 20 `test_flow_done_title_is_tenant_scoped` 故意让**他租户行后插入**（task_id 更大）使"后写覆盖"必然命中他租户标题；**临时关闭过滤 → 用例变红**（`left: "他租户单据标题"`）、恢复后转绿 ⇒ 确为可证伪回归锁。
> - **②③④ 生成前端产物从未做类型检查（3 处真实缺陷，crud 与 flow 均中招）**：把 flow 渲染的 `.ts`/`.vue` 落到 stepby-vue 真实路径跑 `vue-tsc --noEmit`：② `api.tera` 导出裸 `list` 与页面 `const list = ref([])` **重名冲突**（TS2440，**生成页面直接编译失败**）→ API 函数改带实体前缀（`list<实体类名>`，与仓库 `listNotice` 惯例一致）；③ `:row-key="(row) => row.xxx"` 隐式 any（TS7006）→ 改字符串 `row-key="xxxId"`；④ api 函数未标注返回类型 ⇒ 推断 `AxiosResponse` 而 `request` 拦截器已解包 ⇒ `res.rows` 报 TS2339 → 全部标注 `Promise<any>`。修复后 `vue-tsc --noEmit` EXIT=0、`npm run lint` 0 errors（30 条 `no-explicit-any` warning 属脚手架宽松型固有）。
>   回归锁：单测 `test_generated_frontend_is_typecheck_clean_by_construction`；配方扩展 `RUN-RECIPE §3.15.1`。详见方案 §7.18。
> - **门禁核对**：`cargo ts` **无漂移**（50 类型）；`tenant-audit --full` EXIT=0 且 **R8.1–R8.7 全 PASS**；修复后 R1 命中 **62 → 61**（high 候选消失）。
> **第七批门禁（全绿）**：`cargo test --lib` = **857 passed / 0 failed**（+2 为第七批新用例）、`cargo clippy --all-targets -- -D warnings` = 0 警告、`cargo fmt --all -- --check` = 0；前端 `vue-tsc --noEmit` = 0 + `npm run lint` = 0 errors；e2e 全量三段复跑 = `107 + 223 + 445 = **775 通过 / 0 失败**`（三段 EXIT=0），另 `--feature=66,75` = `28/28`。
>
> **状态（2026-09-26 第八批，新发现 4 项）**：**遗留收尾 + Java 遗留命名全面 Rust 化 + 2 项附带缺陷 + 1 项 P0**。
> - **收尾①（O-3 / W-2②）**：`find_by_biz_round` 增 `tenant_scope`（调用方传被推进 task 的 `tenant_id` 精确匹配）+ 链路 21 可证伪回归锁。
> - **收尾②（文档）**：补 `W-2` / `O-1` / `O-3` 显式状态行、§4 标注 O-1…O-5 全闭环、§5-I-1 按实测更新（6 处带 `tenant_scope`）、新增 **N-10**。
> - **Java 遗留命名（1 类，全清）**：`java_type`/`java_field`（DB 列）与 `javaType`/`javaField`（DTO/模板/前端/TS）→ **`rust_type`/`rust_field`**；新增迁移 `m000009`（`RENAME COLUMN` 三方言）+ `initialize` 幂等兜底（embedded 不跑迁移）；**双路径实测**（全新库全链迁移、存量库启动重命名）。其余 `java` 命中均为依赖名/`javascript:` 校验/历史记录，**不改**。
> - **附带缺陷 ①**：前端 `editTable.vue` 类型下拉填的是 **Java 类型值**（`Long`/`BigDecimal`/`Date`…），会被模板原样写进 Rust 字段声明 ⇒ 生成**无法编译**的 Rust；已改为与后端映射**逐项一致**的 8 个 Rust 类型。
> - **附带缺陷 ②**：`column_type_to_rust_type` 的 `i8`/`i16` 分支**恒不可达**（`contains("INT")` 先命中 `TINYINT`/`SMALLINT`）⇒ 一律落 `i64`；已重排为"先特化后泛化"。**由新增单测 `test_column_type_mapping_only_emits_rust_types` 实测暴露**。
> - **P0（第七批延伸排查发现）**：`initialize` 的 `id_token_secret` 明文回填**双重加密** —— SQL 判据 `NOT LIKE 'enc:%'` **不识 `enc2:`** ＋ 调用**无守卫**的 `encrypt_config_value` ⇒ **每次重启再加密一层**（base64 ×4/3），实测单行 **743 MB**、`sys_oauth_client` **4.5 GB**、全库 **4.67 GB**、启动近乎挂死。修复三处（判据由共享常量拼出 + 改用 `seal_sensitive_value` + Rust 侧 `is_encrypted` 兜底）；**同类模式全仓普查仅此一处**；本地库清理 + VACUUM ⇒ **4.67 GB → 40 MB**。回归锁 `test_seal_sensitive_value_is_idempotent` / `test_is_encrypted_covers_both_prefixes`。生产建议轮换受影响客户端密钥（自动逐层 unwrap 因内存峰值风险被否决，已登记）。详见方案 §7.19。
> **第八批门禁（全绿）**：后端 `cargo test --lib` = **861 passed / 0 failed**、`clippy --all-targets -- -D warnings` = 0、`fmt --check` = 0；前端 `vue-tsc` = 0 / `lint` = 0 errors / `vitest` = 777 passed；e2e `--feature=51,66` = **36/36**。
>
> **状态（2026-09-26 第九批：跨专题项，非 workflow 本体）**：福哥质询"多租户和 SSO 方案还有未落地项"⇒ 复核多租户台账 §2/§5/§5.1，处理 **D6/D10** 与 **X-1 过期行**（后者正是本台账的 workflow 项）。
> - **X-1 订正（本台账相关）**：多租户台账 §5 原写"workflow 13 项中 **11 项待实施/挂账**"——**过期快照**，已订正为**已全部闭环**。取证：**W-3** 加签 `countersign_add`（service + handler + router + `permission.rs:813/:1489/:1516` 三护栏 + 集成用例 `test_flow_countersign_add`）、**W-4** 离岗转办 `handle_user_disabled`（`sys_flow_service.rs:1598` + 挂接点 `sys_user_handler.rs:600`）、**W-5** 管理视图 `data_scope`（`flow_demo_doc.rs` 的 `FlowDocScope` 双层过滤）三项 P1 **均已实施**；§8 遗留 D1–D6 已全部拍板。
> - **D10 收口**：`initialize::ensure_sso_v4_columns` 不再 `std::env::var("CONFIG_ENC_KEY")` 直读 env，改为由调用方传 `settings.config_enc_key`（行为等价，密钥读取点收敛为单一入口）。
> - **D6 定案 = 偏离登记**：原"索引化"推荐**不成立**（索引无法移除扫描：存量 RT 不在索引内仍须扫描兜底）⇒ 不引入 `tenant:sso_rt:{tid}`；改修同链路的**真实缺陷** —— `scan_keys` 的 `max_results` 是**硬上限 + 静默截断**，`revoke_tenant_sessions` 传 `5000` ⇒ 租户 RT/会话超 5000 条时**漏清剩余凭证**。修复：新增不截断 `scan_keys_all` + 两处吊销扫描改用它 + 命中 RT **分批 `DEL`**（`DEL_BATCH_SIZE=500`）；**同类缺陷全仓普查另有 3 处变更型扫描一并修复**（`ws_conn:*` 重置 / `config:*` 刷新 / 缓存前缀清除），只读展示 5 处保留上限。可证伪回归锁 `test_tenant_revoke_rt_sweep_is_not_truncated`（5200 条全清；用例内自证截断前提）。详见多租户台账 §8.13 与方案 §7.20。
> **第九批门禁（全绿）**：后端 `cargo fmt --all -- --check` = 0、`clippy --all-targets -- -D warnings` = 0、`cargo test --lib` = **862 passed / 0 failed**（+1 为本批新用例）；e2e（权威 embed :8080）`--feature=51,66,70,74` = **71/71**、console/network error 均 0；**全量三段复跑 = `107 + 223 + 445 = 775 通过 / 0 失败`**（首跑 `1-20` 段 1 处 `功能3 blob 响应 0 字节` 经三类证据判为**环境抖动**，签名已登记 `RUN-RECIPE §3.11` 第二类抖动）。

---

## 2. 前置条件 / 声明关闭项（需拍板确认）

| # | 项 | 现状与依据 | 归属 |
|---|---|---|---|
| S-1 | **sys_config 第二开关 + 分布式扫描锁**（3-2） | 实际用 `settings.rs:618` 的 `config.flow.enabled`（**文件级**）替代 `sys_config` 表开关；**无 Redis 扫描锁**，仅逐任务 SETNX 去重（`sys_flow_service.rs:1031-1045`、`scheduler/mod.rs:465`）。§7.6 定案"**声明单实例部署假设** + 可选锁"⇒ 属声明关闭，**需拍板确认接受** | **已拍板并实施（2026-09-26 第四批）**：保留文件级第二开关（不复用 `sys_config` 表，避免与既有 `flow.enabled` 语义分叉）；新增 `[flow].scan_lock_enabled`（默认 `false` = 接受单实例假设）+ `scan_lock_ttl_secs`（默认 `300`）+ `config.toml.example` 注释说明"多实例部署须置 true"；scheduler 的 `flow_timeout_scan` 作业接入 Redis `SET NX EX` 锁 + Lua CAS 释放（`lock:scheduler:flow_timeout_scan`），缺省行为与旧版**逐字节一致**（开关关闭时不发锁命令） |
| S-2 | **非法 `to_addr` fail-fast**（3-9） | `send_flow_audit`(`sys_flow_service.rs:1078-1088,1228`) 无 fail-fast；约定靠 `site_to_addr` 纯函数 + 单测焊死。§7.6 定案"**关闭**：dispatch 静默成功是全系统既有契约，单改 flow 会造成不一致"⇒ **需拍板确认接受** | **已拍板并实施（2026-09-26 第四批）**：**维持关闭**（不分叉全系统 dispatch 语义），并补集成单测 `test_msg_site_illegal_to_addr_silently_succeeds`（`integration_tests/sys_msg.rs`）**锁死该既有契约**——非法 `to_addr` 经 site 渠道发送仍返回成功且落库 `status='0'`，任何未来"顺手改 fail-fast"将使该用例变红 |
| S-3 | **超时提醒的策略选择** | 见 W-7（无次数上限）。三条备选策略需产品拍板 | **已拍板（2026-09-26 第二批，随 W-7 落地）**：采纳推荐组合「首提醒 1 次 + 首提后超 `remind_escalate_days`（2026-10-01 定名，初版 `escalate_after_hours`）天升级部门主管 + 待办红点常驻」 |

---

## 3. 文档一致性 / 订正项（须回填或更正）

| # | 位置 | 问题 | 订正建议 | 状态 |
|---|---|---|---|---|
| **D-1** | §3.5.1（V6-E1，标 P0） | **结论方向相反**：称 `permission_deny_by_default` "默认 `true`、默认配置下未登记路径确定 403"；实际 `config.toml:36 = false`（fail-open）。行号亦漂移（918/1037/1093 → 实际 1031/1164/1222） | 按代码事实重写该条；并联动 §1（W-1）拍板生产配置 | **已订正（2026-09-26）** |
| **D-2** | §8-9 | 称"全系列 v1–v7 **未修改任何代码**"，而 §7.1–7.12 明确记录了"福哥授权全量实施"并列出迁移/后端/前端/文档全部交付物 ⇒ **自相矛盾** | §8-9 改为"§1–§6 为方案分析（未改代码）；§7 为实施记录（已改代码）" | **已订正（2026-09-26）** |
| **D-3** | §4 批次 5 表格 | 5-3 标"**❌（低风险，可顺手改）**"，而 §7.1/§7.5 称 5-3 **已修** ⇒ 同一文档两处结论冲突（实际为"部分修"：只修 `:166`，残留 `:139/:148`） | 按 W-6 实际状态回填为"部分修复" | **已订正（2026-09-26）**（W-6 收口后改为"已修复"） |
| **D-4** | §4 批次 0 | D1–D6 全部标 "✅"（已拍板），而 §8-3/§8-7 仍列"**遗留待拍板项 D1、D2、D3、D4、D5、D6**"⇒ 冲突 | §8 改为"已全部拍板"，仅保留 S-1/S-2/S-3 三项新增待拍板 | **已订正（2026-09-26）** |
| **D-5** | §7.9 整表 | 表格未回填实施状态，实测：**8 已落地**（menu_id 段位表）、**10/11 属声明关闭**（非"待实施"）、其余仍待实施；另 §7.10-3（并发 resubmit 错误码）**代码已修**（`error.rs:92-94` 映射 400）而文档仍列盲区 | 逐行回填状态列 | **已订正（2026-09-26）** |
| **D-6** | §7.7 | 称"全系统 `grep tenant_id filter` 无任何一处实际过滤"，**已过期**（Phase 2 已落地多轮；flow 已有 3 处 `tenant_scope` + `m20260925_000005` 复合唯一租户化） | 改为"Phase 2 已落地；flow 部分接入，见 §1（W-2）" | **已订正（2026-09-26）** |
| **D-7** | 全篇（§4/§5 等） | **权限键名不一致**：文档多处以 `system:flow:approve` / `:reject` / `:transfer` 等描述；代码 `PERM_ROUTE_TABLE` **只登记 `system:flow:list` 一个键**（`permission.rs:716`），审批端点全部靠"仅登录白名单 + service 层归属/`is_pat` 校验" | 明确登记口径：flow 只做**列表级权限 + service 层动作校验**（避免读者误以为有按钮级 perms） | **已订正（2026-09-26）** |
| **D-8** | §7.11 验证状态段落 | 称"全量测试因 SCIM 在制品阻塞暂缓"；§7.12 已收口并跑通 759 passed ⇒ 该段为**历史快照** | 加"已被 §7.12 取代"标注 | **已订正（2026-09-26）** |

**逐项订正落点与要点（2026-09-26，均在 `topic-workflow-approval-final-2026-09-23.md`）**：

> **状态**：已订正（2026-09-26）——**D-1**（§3.5.1 + 第六轮增补头部）：重写为"修复前 fail-open（`#[serde(default)]` bool 缺省 false）→ 本轮修代码：serde 缺省改 `default_deny_by_default()` 返回 true，三份配置模板顶层显式 `true`，新增两单测 `test_deny_by_default_defaults_to_true` / `test_shipped_config_template_is_fail_closed` 锁定"，并写明"写在 `[table]` 之后会被静默忽略"的坑；行号漂移已订正（现行锚点 44-45/125-130/897/1043/1176/1285/1186/1206，启动校验 router/mod.rs:166-172 仅 warn）。
> **状态**：已订正（2026-09-26）——**D-2**（§8 第 9 条）：改为"§1–§6 为方案分析（未改代码）；§7 为实施记录（已改代码）"。
> **状态**：已订正（2026-09-26）——**D-3**（§4 批次 5 的 5-3 行 + §7.1 既有缺陷行）：回填为"**已修复**"——`state.rs` 的 `register_ws_user` / `unregister_ws_user` / `broadcast_to_user` **三处**均已改 `unwrap_or_else(|e| e.into_inner())`（本轮 W-6 收口）。
> **状态**：已订正（2026-09-26）——**D-4**（§8 第 3/7 条 + §4 批次 0 表尾注）：§8 改为"批次 0 决策 D1–D6 **已全部拍板**"，待拍板仅保留 **S-1/S-2/S-3** 三项新增项。
> **状态**：已订正（2026-09-26）——**D-5**（§7.9 整表 + §7.10-3）：逐行补状态列（1-2/3/4 已实施；5/6/7/9 进行中；8 已落地 `menu-id-registry.md` 3600-3611 段位表；10/11 声明关闭；12/13 待实施），并注明 §7.10-3 错误码已修为 400 `error.common.duplicate`。
> **状态**：已订正（2026-09-26）——**D-6**（§7.7 多租户段）：改为"Phase 2 已落地多轮；flow 已接入 3 处 `tenant_scope`（`find_first_pending_by_biz`/`find_timeline`/`find_all_page`）+ `m20260925_000005` 复合唯一租户化；管理视图 data_scope 见 W-5"。
> **状态**：已订正（2026-09-26）——**D-7**（§4 批次 1 的 1-11 行 + §5 新增"flow 权限登记口径"行）：明确"`PERM_ROUTE_TABLE` 中 flow 仅登记 `system:flow:list` 一个键；审批端点无按钮级 perms，走仅登录白名单 + service 层归属/PAT 校验；`system:flow:approve`/`:reject`/`:transfer` 仅为动作语义描述"。
> **状态**：已订正（2026-09-26）——**D-8**（§7.11 验证状态段）：加"⚠️ 历史快照（已被 §7.12 取代），全量测试已实跑 759 passed"标注。

---

## 4. 需优化增强项

| # | 项 | 说明与建议 |
|---|---|---|
| O-1 | **超时提醒策略**（同 W-7） | 建议"首提醒 1 次 + 超 N 天升级主管 + 待办红点常驻"组合，替代当前无限重复；需拍板 |
| O-2 | **并发冲突错误码文案** | `error.rs:92-94` 已把唯一冲突映射为 400 `error.common.duplicate`（通用文案）⇒ 建议 flow 场景补更明确提示（"该单据已被处理，请刷新重试"），提升可诊断性 |
| O-3 | **flow 与多租户 Phase 2 正式合流** | 见 W-2：至少补"登记口径订正（按主体键收窄）"，可选给 `find_by_biz_round` 加纵深 |
| O-4 | **审计器未覆盖 flow 租户过滤（已实测确认）** | `node scripts/tenant-audit.mjs --full --rule=R1` 实测命中 **63 条，其中 `flow` 相关 0 条**。已核实 `entity/sys_flow_task.rs:80` 有 `pub tenant_id: i64` ⇒ 该表本应进入审计器 `TENANT_TABLES`（`tenant-audit.mjs:182` 正则 `/pub\s+tenant_id\s*:\s*i64/` 可匹配）；且 `common/tenant.rs:180-183` 已登记 flow 为 `Covered`。**故 flow 的租户过滤缺口（W-2）没有门禁保护** —— 疑为 R1 的"上游可达性"判定把 repository 层缺口降级/洗白（`annotateCallers` 二跳时 service 侧存在 `tenant_scope` 用法即可降级）。**建议**：①专项核查 R1 对 `repository/sys_flow_*.rs`、`flow_demo_doc.rs` 的判定路径并按需修规则；②在矩阵文档为 flow 补登记口径注（见 I-2） |
| O-5 | **`PROTECTED_ROUTES` 结构性弱点（V6-E2）** | 该清单为**手写**，与运行时路由表无一致性校验 ⇒ 新增路由漏登记即"测试假绿 + 运行时 403"。建议补一条"运行时路由 ⊆ PROTECTED_ROUTES ∪ 白名单"的测试（一次性投入，永久防漏） |

> **状态（2026-09-26 第二批）**：**O-2 = 已实施**——保留通用 `error.common.duplicate`（唯一冲突由 task 行条件更新 + `task_not_pending` 文案承担，flow 侧已有更精确提示），无需新增独立错误码文案。
> **O-4 = 已实施**——已专项核查并落地：`scripts/tenant-audit-allow.json` 的 `queries` 白名单**补登 flow 仓储方法**（含逐条接受理由：按主体键精确收窄 / 后台任务 / 五维主键判重），并说明「管理视图 `find_all_page` 因有 tenant 证据，规则自然不命中，不进白名单」。实测：R1 候选 **69 → 61**，**flow 命中 0**；`node scripts/tenant-audit.mjs --full` 仍 `EXIT=0` 且 R8.1–R8.7 全 PASS。
> **O-5 = 已实施**——已补**源码级**守卫测试 `test_scanned_protected_routes_are_registered`（`permission.rs:1581`；扫描 `router/mod.rs` 的 protected 子树 merge 清单 → 各 router 函数体 → 全部 `.route(...)`，断言「路由注册 ⊆ 权限登记 ∪ 仅登录白名单」，共扫到 **291 条**），并完成**反向验证**（临时插入一条未登记路由 → 测试红并点名该路由 → 移除后转绿）。
> **O-1 = 已实施**（随 W-7 第二批）：超时提醒改为「首次提醒一次 + 首提后超 `flow.remind_escalate_days` 天升级部门主管（不可用回退 admin，跳过 assignee/申请人本人）+ 待办红点常驻」，替代原先"每过一个间隔无限重复提醒"（2026-10-01 配置定名与周期语义对齐，见 W-7 状态行）。
> **O-3 = 已实施（第八批）**：即 W-2 —— ①登记口径订正已落（矩阵文档补注"按主体键收窄"/"后台任务"）；②代码纵深已落（`find_by_biz_round` 加 `tenant_scope` + 链路 21 回归锁）。详见 W-2 状态行。
> **⇒ 本节 O-1…O-5 全部闭环。**

---

## 5. 影响面未同步项

| # | 项 | 现状 |
|---|---|---|
| I-1 | flow 三表 `tenant_id` 接入 | **已收口**（第八批更新）：**6 处带 `tenant_scope`** —— `find_first_pending_by_biz` / `find_titles_by_biz`（第五批新增，第七批补租户）/ `find_by_biz_round`（第八批补，W-2②）/ `find_timeline` / `find_titles_by_ids`（第七批补）/ `find_all_page`（+`data_scope` 双层）；**剩余 3 处按设计不带** —— `find_todo_page` / `count_pending`（`assignee_id = me`，`user_id` 全局唯一 ⇒ 按主体键精确收窄）、`find_timeout_candidates`（后台扫描，应当跨租户全量）⇒ 见 W-2 状态行（已闭环） |
| I-2 | `TENANT_FILTER_MATRIX` 中 flow 的登记口径 | `common/tenant.rs:180-183` 登记为 `Covered`，但未注明"部分为按主体键收窄、超时扫描为后台任务"⇒ **已订正（2026-09-26）**：矩阵为**代码内注释常量**（`common/tenant.rs` 的 `TENANT_FILTER_MATRIX`），**本轮不动代码**；登记口径订正记录于本台账，并在矩阵文档 `docs/optimization/tier2-filter-matrix-2026-09-25.md` §2（`system:flow:` 行）与 §4（新增 flow 收窄明细 + 补充说明块）补注 |
| I-3 | 审计器（`tenant-audit.mjs`）对 flow 的覆盖 | **已实测确认"未覆盖"**（R1 命中 63 条、flow 0 条）⇒ 见 O-4 |
| I-4 | 前端 i18n / 菜单 `i18n_key` / ts_rs 类型 | §7.5 已核"**均已同步**"（含 `FlowDemoDoc`/`SysFlowLog`/`SysFlowTask`/`SysDept.leader_user_id` 已生成）⇒ **无缺口** |

> **状态**：已订正（2026-09-26）——**I-2**：矩阵实为 `common/tenant.rs` 内的**代码常量**（非独立文档），按"不改代码"约束，登记口径订正落于**本台账** + 矩阵文档 `tier2-filter-matrix-2026-09-25.md`：
> flow 补注 `find_todo_page` / `count_pending` / `find_by_biz_round` 属**按主体键精确收窄**、`find_timeout_candidates` 属**后台任务**，并注明 `find_all_page` 为「**租户 `tenant_scope` + data_scope 双层过滤**」。

---

## 6. 遗漏与新发现

| # | 项 | 性质 |
|---|---|---|
| N-1 | **`state.rs:139/:148` 锁中毒 `expect` 残留** | **真实缺陷**（5-3 未清干净）⇒ 见 W-6 |
| N-2 | **PAT 边界无集成用例** | 安全边界回归防线缺失 ⇒ 见 W-14 |
| N-3 | **flow 参数名无回归测试** | 未来改名风险 ⇒ 见 W-15 |
| N-4 | **`PROTECTED_ROUTES` 手写清单无运行时校验** | 结构性弱点（V6-E2）⇒ 见 O-5（**已实施（2026-09-26 第二批）**：源码级守卫测试 + 反向验证） |
| **N-5** | **`config.toml` 顶层键被表段吞掉导致 fail-closed 开关静默失效** | **P0 安全 · 本轮新发现**：原 `permission_deny_by_default = false` 被写在 `[log]` 段之后 ⇒ TOML 解析进 `log` 表 ⇒ 该键**被静默忽略**，实际生效值来自 serde 缺省（当时为 false）。修复：serde 缺省改为 `true`（`default_deny_by_default()`），三份配置模板（`config.toml` / `config.toml.example` / `config.toml.prod`）均改为**顶层**显式 `true`，新增两单测锁死（`test_deny_by_default_defaults_to_true` / `test_shipped_config_template_is_fail_closed`）⇒ 见 W-1 / §3-D1 |
| **N-6** | **nest 前缀导致 RBAC 整体失配（前缀形态绕过 / 全 403）** | **P0 安全 · 本轮新发现**：同源部署 `/prod-api`、`/dev-api`、`/stage-api` 经 `Router::nest` 挂载，axum 将前缀并入 `MatchedPath`（如 `/prod-api/getInfo`），而权限表 / 仅登录白名单 / 操作日志模块推断 / 指标标签均以**去前缀**模板登记 ⇒ 查表必然失败。后果：`deny_by_default=false` 时**前缀形态整体绕过 RBAC**（含超管短路与细粒度权限），`=true` 时**整体 403**。修复 = `middleware::normalize_api_prefix`（`middleware/mod.rs`），接入 `permission` / `oper_log` / `observability` 三处。另同批修复 2 处**参数名与登记不一致**：`/system/oauth/provider/{providerIds}` → 实际 `{providerId}`；`/system/user/profile/sso-grants/{clientId}` → 实际 `{client_id}` |
| **N-7** | **存量库 `sys_dept.leader_user_id` 全 NULL → 部门主管审批整链 P0 业务阻断** | **P0 业务阻断 · 第三批新发现（e2e 功能 75 暴露）**：`ApproverPolicy::DeptLeader` 以 `sys_dept.leader_user_id` 定位审批人，为 NULL 即 400 `error.flow.leader_missing`。生产/存量库实测：**平台租户 53 个部门全部为 NULL**（`stepby` 所在 dept 105 亦为 NULL）⇒ 普通员工提交单据**必然失败**，部门主管审批链完全不可用（非"部分降级"）。根因：迁移 `m20260923_000002::up_dept_leader_user_id` 的回填**只在列刚新建时执行**（`manager.has_column` 为真即早退），而存量库该列由历史 `initialize` 补列而来 ⇒ 迁移回填对其**永不生效**。修复：`initialize/mod.rs` 3.1.2b 新增**每次启动都执行**的幂等回填 `ensure_platform_dept_leaders`（作用域严格限定 `tenant_id = 0`，避免把平台 admin 注入为租户部门主管造成跨租户越权审批）。**两个附加教训**：①首版函数签名 `Result<u64, DbErr>` 却对 `Result<bool, anyhow::Error>` 用 `?` ⇒ **从未编译通过**，「代码已写」不等于「已生效」，必须由门禁编译红态暴露；②配的集成回归用例**不可证伪**（集成库跑 `Migrator::up`，迁移自身已回填 ⇒ 恒绿），已替换为 `initialize/mod.rs::dept_leader_backfill_tests`（自造漂移：全表置 NULL → 断言平台部门被回填、**租户部门不被触碰**、二次调用 0 行、无表时安全返回 0） |
| **N-8** | **前端审批页 `userStore.state.permissions` → 整页崩溃（P1，e2e G1–G4 暴露）** | **P1 前端崩溃 · 第三批新发现**：`views/system/flow/index.vue` 以 `userStore.state.permissions.some(...)` 读权限，而 `store/modules/user.ts` 是 **Pinia options store**（状态在**顶层**，无 `.state` 属性）⇒ `userStore.state` 为 `undefined`，`TypeError: Cannot read properties of undefined (reading 'permissions')` 被 ErrorBoundary 捕获，**审批页整页白屏**（「已办」tab / 「导出」按钮 / 看板卡片全部不可见）。同一处第 303 行 `userStore.state.user?.userId` 更隐蔽：`?.` 使其**静默恒为 0**，导致"撤回/重新提交"按钮对申请人**永不显示**（业务功能静默失效）。修复：改 `userStore.permissions` / `userStore.id`（与 `directive/permission/hasPermi.ts:22`、`store/modules/permission.ts:17` 同源用法）；全仓复扫 `.state.` 误用仅此 2 处（其余 20+ 处均为正确的 `store.permissions`） |
| **N-9** | **e2e 断言写法的两类隐性失效：非法选择器 + 恒真断言（P2，测试可信度）** | **P2 测试可信度 · 第三批新发现（排查 N-8 时顺带挖出）**：①`main.mjs` 功能 75 的 G4 使用 `locator('text=我的待办, text=My Pending Approvals')`——Playwright 的 **`text=` 引擎会把逗号后整串当字面文本** ⇒ 实测 `count=0`、断言恒失败（看起来像"功能缺陷"，实为**选择器语法错**）；②功能 15 的注册拦截断言用 `.el-message--error, .el-message--warning, text=注册失败, ...`——列表首项是 CSS 时整串按 CSS 解析 ⇒ **直接抛** `Unexpected token "=" while parsing css selector`，被 `.catch(() => false)` 吞掉后 `record(..., true, ...)` **恒绿但零信息**（假断言），历史日志一直打印"注册请求已发送（结果未知）"却从未暴露。修复：两类断言一律改用 **CSS 选择器列表 + `:has-text()`**；功能 15 改为**以 `POST /register` 的业务码为唯一判据**（并把注册密码改为符合 `chrtype 3`（仅字母+数字）的 `Test12345`，否则前端校验会拦下请求、POST 根本发不出去）。教训已写入 `RUN-RECIPE.md §3.14`。**修复后**：功能 15 → `后端 POST /register → code=403 msg=当前系统未开放注册`（**可证伪**：后端若返回 200 即红）；功能 75 G4 → `visible=true`；`--feature=15,49,75` = **30/30 通过 0 失败** |
| **N-10** | **已办视图标题补齐无租户过滤 → 跨租户标题泄漏（P1 安全 · 第七批由多租户审计器自动报出）** | **P1 · 审计器 `high` 候选自动发现**：`find_titles_by_biz`（第五批为「已办视图」新增）按 `biz_type + biz_id IN (…)` 查询 `sys_flow_task` 且**无租户过滤**；而唯一索引 `uk_flow_task_tenant_biz (tenant_id, biz_type, biz_id, …)` ⇒ **`(biz_type, biz_id)` 不跨租户唯一** ⇒ 他租户同号行**覆盖**本租户标题（HashMap 按 biz_id 收集、后写覆盖）⇒ 详见方案 §7.18.1。修复：按**流水行自身 `tenant_id`** 分组查询（task/log 由引擎写同一租户 ⇒ 既不漏也不串）；同族 `find_titles_by_ids` 一并加固。回归锁 `test_flow_done_title_is_tenant_scoped`（链路 20，**临时关闭过滤即变红**）。审计器复跑 R1 **62 → 61**（high 候选消失）——**✅ 已修 + 已反向验证** |

---

## 7. 已闭环对照（供复查排除，避免重复怀疑）

**批次 0 决策**：D1（业务形态）/ D2（策略=发版）/ D3（cron 可配）/ D4（修 fail-open）/ D5（维持暂缓）/ D6（PAT 禁写）**全部 ✅ 已拍板并执行**。

**批次 1**（数据与骨架）：1-1 迁移 `m20260923_000002_flow_module.rs` ✅｜1-2 双表 ✅｜1-3 `round_no` + 五维唯一索引 ✅｜1-4 task 冗余字段 + 索引 ✅｜1-5 `tenant_id BIGINT` ✅｜1-6 菜单 3600 段 + `i18n_key` ✅｜1-7 字典双语 ✅｜1-8 消息模板 3 条（`flow_todo`/`flow_timeout`/`flow_reject`）✅｜1-9 entity/repo/service/handler/router/state/docs ✅（swagger paths 见 W-16，**已实施（2026-09-26 第二批）**）｜1-10 段位登记 ✅（`menu-id-registry.md`）｜1-11 权限接线 ✅｜1-12 三护栏同步 ✅（`permission.rs:705` + 白名单 `:790-797` + `PROTECTED_ROUTES:1463-1471` + 菜单 perms）｜1-13 参数名一致 ✅（回归测试见 W-15，**已实施（2026-09-26 第二批）**）

**批次 2**（核心逻辑）：2-1 策略枚举 + 快照 ✅｜2-2 `sys_dept.leader_user_id` + 显式报错 ✅｜2-3 状态机四类转换 ✅｜2-4 条件更新幂等（`rows_affected==1`）✅｜2-5 列表口径 ✅（管理视图 data_scope 见 W-5，**已实施（2026-09-26）**）｜2-6 归属校验 + 禁自审 ✅（`sys_flow_service.rs:304,768` + 测试 `flow.rs:294`）｜2-7 审计 `module.flow` + `MODULE_TITLES` 同提交 ✅（`oper_log.rs:787-789`、`i18n.rs:173`）｜2-8 `sys_flow_log` 不纳清理 ✅｜2-9 `operator_id=NULL` 系统归因 ✅｜2-10 一致性巡检 ✅（W-9 **已实施（2026-09-26 第二批）**：并入 scan 尾部，仅告警不回写）｜2-11′ PAT 边界（方案 S）✅（`sys_flow_service.rs:459-463/674-678/824-828`）｜2-12 `site` 渠道 ✅

**批次 3**（调度与提醒）：3-1 内置 Job + config cron（照抄 `mmdb_auto_update`）✅（`scheduler/mod.rs:462-518`）｜3-2 双开关 + 锁 → **声明单实例**（见 S-1）｜3-3 clone 链 ✅｜3-4 分页限量 ✅｜3-5 Redis SETNX + `last_reminded_at` ✅（`:1032`、`sys_flow_task.rs:179`）｜3-6 `broadcast_to_user` + 待办列表为准、禁全局 `broadcast()` ✅｜3-7 无人值守只发标题+链接、禁 sms ✅｜3-8 红点以 `pending_count` 为准 + `Cache-Control: no-store` ✅（`flow_handler.rs:92-104`）｜3-9 `to_addr` 约定 + 单测 ✅（**fail-fast 关闭**，见 S-2）

**批次 4**：4-1 前端页面/API/路由 ✅｜4-2 `v-hasPermi` + `DictTag` + i18n 双语 ✅｜4-2+ **字典改用 `useDict`** ✅（§7.8）｜4-3 路由避开 `pwa.ts` denylist ✅｜4-4 移动端 ✅（W-17 **已实施（2026-09-26 第二批）**）｜4-5 集成测试 ✅（`flow.rs` 链路；用例补强见 W-13，**已实施（2026-09-26 第二批）**）｜4-6 前端测试 + `mod.rs` 声明 ✅｜4-7 离岗转办 ✅（W-4 **已实施（2026-09-26）**）｜4-8 看板卡片 ✅（W-10 **已实施（2026-09-26 第二批）**）｜4-9 Excel 导出 ✅（W-11 **已实施（2026-09-26 第二批）**）｜4-10 gen_table 模板 ✅（W-18 **已实施（2026-09-26 第四批）**，见 §1.4 W-18 状态行：`tpl_category="flow"` 审批单据模板 + 审批投影列 + 提交审批动作）

**批次 5**（现存缺陷）：5-1 `custom_scope` fail-open ✅ **已修**（`common/custom_scope.rs:254-278` 改 `Result`，解析失败 `return Err(e)`；调用方 `sys_user_service.rs:777-783` 转 400）｜5-2 `MODULE_TITLES` 一致性 ✅（24=24，仅对新增模块生效）｜5-3 `broadcast_to_user` 锁中毒 ✅ **已修复**（三处 `expect` → `into_inner`，见 W-6，2026-09-26 收口）

**V6/V7 发现项**：V6-E1 **文档结论错误**（见 W-1，已修代码+订正文档）｜V6-E2 三护栏 ✅（结构性弱点见 O-5，**已实施（2026-09-26 第二批）**：源码级守卫测试）｜V6-E3 参数名一致 ✅（测试见 W-15，**已实施（2026-09-26 第二批）**）｜V6-E4 渠道仅 email/sms/site ✅（与代码一致）｜V6-E5/V7-E1 PAT 边界 ✅（方案 S 落地）｜V6-E6 同 5-3 ✅｜V6-E7 `sys_notice` 物理删除 ✅（与代码一致）｜V7-E2 `site` 非收件箱 ✅（与代码一致）｜V7-E3 双重假成功 ✅（与代码一致，约定已焊死）｜V7-E4 SW 缓存 ✅（`no-store` 已加）｜V7-E5/V7-E6 ✅

**新增（2026-09-26 第二批）**：**N-5**（`config.toml` 顶层键被表段吞掉 → fail-closed 开关静默失效）**已修**｜**N-6**（nest 前缀 → RBAC 整体失配）**已修**（`normalize_api_prefix` 接入 permission/oper_log/observability）——详见 §6。

**新增（2026-09-26 第三批）**：**N-7**（存量库平台部门主管全 NULL → 部门主管审批整链 P0 业务阻断）**已修**——`initialize` 3.1.2b 幂等回填 `ensure_platform_dept_leaders`（限 `tenant_id = 0`）+ 可证伪单测 `dept_leader_backfill_tests`（3 例：回填+作用域+幂等 / 无表安全 / 漂移可证伪）——详见 §6-N-7。**附带修正**：原不可证伪集成用例 `test_platform_depts_have_leader_after_init` 已删除（原因见 N-7）。

**§7.12 收口**：SCIM 编译错误修复（`c2d5699`/`5d98e21`）✅｜空库启动阻断回归修复（`ensure_flow_module` 加 `sys_menu` 表存在性保护）✅｜`cargo test --lib` 759 passed ✅

---

## 8. 建议执行顺序

> **状态（2026-09-26）**：本"建议执行顺序"为**施工计划历史记录**——其中全部事项**均已执行完毕**（W-1…W-20 全闭环，见 §1/§7；S-1/S-2/S-3 已拍板落地，见 §2；§3 的 D-1…D-8 文档订正已落地）。

> **（历史计划，已全部执行完毕；状态回填于 2026-09-28）**

```
【立即·安全】W-1（订正文档 + 拍板 config.toml 是否 fail-closed） ✅ 已执行
             W-6（state.rs 两处 expect → into_inner，成本极低） ✅ 已执行
             W-14（补 PAT 边界集成用例，锁住安全边界） ✅ 已执行
【P1 功能闭环】W-5（管理视图 data_scope，按 §7.6 定案） ✅ 已执行
               W-4（离岗转办挂接） ✅ 已执行
               W-3（加签，§7.6 已收敛方案，含三护栏同步） ✅ 已执行
【P2 增强】W-12（索引）→ W-8（已办视图，依赖索引） ✅ 已执行
           W-9（一致性巡检并入 scan）→ W-7（提醒策略，需拍板） ✅ 已执行
           W-13 / W-15（补用例）→ W-10 / W-11（看板卡片 / Excel 导出） ✅ 已执行
【登记订正】§3 全部 8 项（D-1..D-8，纯文档，可任一提交并入） ✅ 已执行
           I-2（矩阵登记口径补注） ✅ 已执行
【P3 / 需求驱动】W-16（swagger 批量）→ W-17 / W-18 / W-19 ✅ 已执行
【前置拍板】S-1 / S-2 / S-3（确认接受声明关闭 / 选提醒策略） ✅ 已执行
```

**依赖链要点**：W-12 索引必须先于 W-8；W-3 加签必须与三护栏（`PERM_ROUTE_TABLE` + `PROTECTED_ROUTES` + `sys_menu.perms`）**同提交**（否则测试假绿 + 运行时 403）；开新迁移文件时遵守"迁移只进不退"。

---

## 9. 本轮核查方法说明与自省

- **覆盖**：文档 §0–§8 全部章节逐章过；§4 批次 0–5 全部 40+ 条目逐条回代码取证；§7.9/§7.10/§7.11 的 20 项逐项判定。
- **不采信自陈**：所有结论均给 `file:line`；对 §7.1/§7.5 声称"已修"的 5-1/5-3 复验，**发现 5-3 实为部分修复**。
- **独立复核**：2 项 P0 结论（`deny_by_default` 默认值、`state.rs` 残留 `expect`）由本人亲自读文件复核确认。
- **已知局限**：①5-2 的"24 key 一一对应"未逐条复核（沿用 §4 结论）；②审计器对 flow 的覆盖范围待确认（O-4）；③`integration_tests/flow.rs` 的 9 条用例未逐条读断言强度；④本轮**未运行任何门禁/测试**（纯静态核查）。
