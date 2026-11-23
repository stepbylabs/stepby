# 质量批次 b270 台账（2026-11-22，第 43 轮·变化面轮）— 审批任务的租户边界 + 角色删除的部门关联孤儿

> **起点**：b269 终态（根仓 `e9110ba` / stepby-axum `e7e050f` / stepby-vue `4bbef25`），
> 三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂 20 枚无新增。
>
> **本轮性质**：第 43 个质量轮（变化面轮，距 b267 第 40 轮全量 3 轮）——按约定只测变化面，
> 全量断面仍 b267（libtest 2477 passed / 1 ignored 为基准，7 例 Redis 争用已定性；
> vitest 321 文件 / 2993 例）。
>
> **选题**：沿"读侧已经按租户过滤"的既有注释反查**写侧与同族入口是否同一判据**。b153/b152
> 已把审批角色解析按单据租户收窄，但同一条链上的**任务转办/委派/加签目标**、**待办/已办/
> 详情读侧**、**推进动作前置校验**、**节点级批量写**都没有租户谓词；另一条独立线是角色删除
> 只清 `role_menu` / `role_field_perm` / `user_role`，漏了 `role_dept`，把"部门删除"变成
> 永久死路。两项都按"一处修复不是修一类"逐入口横查后落地。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 审批链写侧扫描 | `transfer` / `delegate` / `countersign_add` 只校验目标用户"存在+启用+未删"，不判租户 ⇒ A 租审批人可把待办转给 B 租任意用户 | **真缺陷（P0 跨租写 + 跨租读）**：三入口统一 `grant_ends_match` + 读侧四处同判据 |
| 审批链读侧扫描 | `find_todo_page` / `count_pending` 只按 `assignee_id`；`task_detail` 管理视图只判权限；`load_task_for_act` 只判 assignee；`find_done_page` 只按 operator | **真缺陷（同一判据四份副本）**：全部补租户谓词，`task_detail`/动作用 `tenant_allowed` |
| 审批人解析 | `User` 策略是设计器手填裸 ID；`dedupe_and_guard` 的 admin 补位硬编码平台用户 ⇒ 可能解析出他租审批人（单据静默卡死） | **真缺陷（解析结果最后出口）**：`resolve_node_assignee_pairs` 统一按单据租户收尾，清空即 400 |
| 角色删除扫描 | 单条/批量删除只清三张关联表，`sys_role_dept` 残留 ⇒ `delete_dept` 被永久拦住（界面找不到占用者） | **真缺陷（P1 孤儿数据/死路）**：两条路径同事务清 `role_dept` |
| 全量并行回归 | `it_opl_chain_anchor_retention` 偶发 `id1 == id2` | **真缺陷（预先存在的测试入口未接增量判据）**：轮询改为"等第 N+1 条" |

## 1 审批任务的四道租户边界（后端 P0）

### 1.1 缺陷回码

任务行 `sys_flow_task.tenant_id` = **单据归属租户**（提交人租户）。改造前同一条链上的判据是分裂的：

| 入口 | 改造前判据 | 后果 |
|---|---|---|
| `transfer` / `delegate` / `countersign_add` | 目标用户存在 + `status='0'` + 未软删 | A 租审批人可把待办改派给 B 租任意用户（ID 可枚举） |
| `find_todo_page` / `count_pending` | `assignee_id = 我` | 他租任务出现在我的待办与红点里（跨租读） |
| `find_done_page` | `operator_id = 我` | 已办里出现他租单据的动作/意见 |
| `task_detail` | assignee / applicant / `system:flow:list` | 任一租户管理员按 taskId 直查可读他租单据正文与时间线 |
| `load_task_for_act` | `assignee_id == operator` | 历史脏数据下的他租用户可用自己的会话推进本租审批链 |
| `cancel_pending_by_biz(_conn)` / `mark_node_countersign` / `exists_node_assignee` | `(biz_type,biz_id,round,node)` | 唯一索引是 `uk_flow_task_tenant_biz (tenant_id, …)` ⇒ 同号不跨租唯一，会改/判到他租同号单据 |
| `resolve_node_assignee_pairs` | `Role` 已按租户（b153）；`User`/`DeptLeader`/admin 补位未判 | 解析出他租审批人 ⇒ 对方看不到待办、提交方收到 200，单据**静默卡死** |

同一文件 `sys_flow_task.rs:75-79` 的注释早已写明"`(biz_type,biz_id,round_no)` 不跨租户唯一，
不带租户收敛会把他租同号行计入/改掉"，而 `find_todo_page` 的注释又假定"待办列表按操作者租户
过滤"——**注释之间互相矛盾，代码两边都没做到**。这正是本轮立项的直接证据。

### 1.2 落地

- **写侧目标校验**：`transfer`（`:1819`）/ `delegate`（`:1942`）/ `countersign_add`（`:2141`）
  在加载目标用户后统一判 `common::tenant::grant_ends_match(task.tenant_id, target.tenant_id)`，
  不同租返回 400 `error.flow.target_tenant_mismatch`。用**严格相等**而不是 `tenant_allowed`：
  后者对平台操作者恒放行，会把"平台能看"误当成"这条授权合法"。
- **读侧同判据**：
  - `find_todo_page` / `count_pending`（`repository/sys_flow_task.rs:40/65`）增加
    `tenant_scope: Option<i64>`，服务层用 `tenant_scope(operator_tid)` 传入（平台 `None`）。
  - `find_done_page`（`repository/sys_flow_log.rs:55`）同形。
  - `task_detail`（`:2780`）：先判 `tenant_allowed(operator_tid, task.tenant_id)`，再判归属/管理权限；
    内联单据前再判一次 `tenant_allowed`（纵深防御，防任务与单据租户不一致的脏数据）。
  - `load_task_for_act`（`:3142`）：assignee 判据之外增加租户判据——两个判据缺一不可
    （只判 assignee 是他租用户推进本租链；只判租户是同租任意用户代人审批）。
- **节点级批量写**：`exists_node_assignee` / `mark_node_countersign(_conn)` / `cancel_pending_by_biz(_conn)`
  全部增加 `tenant_scope`，调用方传 `Some(task.tenant_id)`；`countersign_add` 里那段内联
  `update_many` 改为调用 `mark_node_countersign_conn`（消灭第二份判据）。
- **审批人解析最后出口**：`resolve_node_assignee_pairs` 在 `dedupe_and_guard` 之后按
  `applicant_tenant_id` 批量校验剩余用户的租户，剔除他租；剔除后为空 ⇒ 400
  `error.flow.assignee_tenant_mismatch`（不是 `Ok(vec![])`，否则上层当成"解析出了人"）。
  这一处覆盖四条来源（`User` 裸 ID / `DeptLeader` 脏部门 / `Role` 成员 / admin 补位），
  不改 `resolve_policy` 逐策略各写一份。与 b269 的"补位不得加回提交人"正交：
  b269 管**自审**，本项管**跨租**。

### 1.3 测试（`src/integration_tests/flow_task_tenant.rs`，5 例）

1. `it_flow_assignment_targets_must_share_the_document_tenant`：三个写入口他租目标 400 且点名，
   同租目标转办成功（反向对照）。
2. `it_todo_and_count_are_scoped_to_the_operator_tenant`：跨租脏任务不进待办/红点；
   B 租视角只看到自己那行；同一判据的"已办"入口同时验证。
3. `it_task_detail_rejects_cross_tenant_managers`：A 租管理员读 B 租任务 403；
   同租申请人可读（反向对照）。
4. `it_resolved_approvers_must_share_the_document_tenant`：他租 `User` 策略解析报错；
   同租照常；申请人+同租审批人同列时 admin 补位（平台租户）被剔除。
5. `it_role_delete_clears_department_grants`：单条与批量删除后 `sys_role_dept` 计数为 0。

**变异实证**（临时改坏判据 → 精确转红 → 还原转绿）：
`grant_ends_match` 三处短路 + 解析出口过滤关闭 ⇒ ①②④ 红；待办/计数租户过滤关闭 ⇒ ② 红；
`role_dept` 清理删除 ⇒ ⑤ 红；`task_detail` 租户判定关闭 ⇒ ③ 单独红。还原后 5/5 绿。

## 2 角色删除的部门关联孤儿（后端 P1）

### 2.1 缺陷回码

`update_data_scope` 把自定义数据权限写入 `sys_role_dept`；`delete_role` / `delete_roles`
的级联清单是 `role_menu` → `role_field_perm` → `user_role`，**唯独没有 `role_dept`**。
`delete_dept` 的事务内判据是 `SysRoleDept::find().filter(dept_id).count() > 0`，不看角色是否已删。

复现链：建角色（`dataScope=2` + 部门 D）→ 删角色（成功）→ 删部门 D → 400
`error.dept.assigned_to_role`，而角色列表里已找不到任何占用者 ⇒ 用户无法自助解除。

### 2.2 落地

- `delete_role`（`sys_role_service.rs:958`）与 `delete_roles`（`:1098`）在同一事务内
  `role_dept_repo.delete_by_role_id_conn(txn, role_id)`（仓储方法早已存在，只是没接）。
- 快照/审计/软删主表/清三张既有从表的顺序与幂等语义不变；清理范围 = 本角色全部行，
  与 `update_data_scope` 的写入范围同源。
- 不做"删除部门时忽略已删角色"的替代方案：那会让 `sys_role_dept` 永久膨胀，且恢复角色时
  会复活一段早已不该生效的数据权限。**从表与主表同生命周期**才是单一判据。

## 3 同类横向检索（四维度，逐点判定）

### ① 同一判据的其它副本（租户谓词）

| 命中点 | 判定 |
|---|---|
| `find_todo_page` / `count_pending` | 同缺陷，已修（`tenant_scope`） |
| `find_done_page`（流水） | 同缺陷，已修 |
| `task_detail` / `load_task_for_act` | 同缺陷，已修 |
| `find_by_biz_round` / `find_first_pending_by_biz` / `find_titles_by_biz` / `cancel_pending_by_node` | 已有租户谓词（b71/b152/b153），不改 |
| `cancel_pending_by_biz(_conn)` / `mark_node_countersign(_conn)` / `exists_node_assignee` | 同缺陷，已修 |
| `update_status_if_pending` / `transfer_if_pending` / `delegate_if_pending` / `cancel_row_if_pending` / `discard_row_if_approved` / `touch_reminded` | 均以**全局主键 `task_id`** 为谓词，且调用前已经 `load_task_for_act`/租户化查询 ⇒ 不同（无同号歧义） |
| `find_timeout_candidates` / `find_pending_page` / `find_pending_by_assignee` | 系统级扫描，逐行从任务自身取 `tenant_id` 写流水/通知；无用户可见面 ⇒ 不同 |
| `find_pending_biz_ids` | 一致性巡检 A 类；`doc_id` 为全局自增主键，跨租同号不可构造，且仅 WARN 无用户面 ⇒ 不同 |
| `inspect_consistency` | 同上；巡检查询按全局 `biz_id` 批读，只影响告警计数，不影响授权与写入 ⇒ 不同 |
| `transfer` / `delegate` / `countersign_add` 目标校验 | 同缺陷，已修 |
| `resolve_node_assignee_pairs` 解析出口 | 同缺陷，已修（覆盖 `User`/`DeptLeader`/`Role`/admin 补位） |

### ② 同一入口（同一业务键在各层的口径）

- 待办：`GET /system/flow/todo`（handler→service→repo）三处现共用 `tenant_scope(operator_tid)`；
  红点 `GET /system/flow/pending-count` 同源；已办 `GET /system/flow/done` 同源。
- 详情：`GET /system/flow/task/{id}` 的 `is_manager` 仍按权限键判定，但**先过租户**；
  平台操作者经 `tenant_allowed` 保留代管能力。
- 动作：`POST /system/flow/task/{id}/action`（approve/reject/transfer/delegate）与
  `countersign-add` / `countersign-del` 全部经 `load_task_for_act` + 目标校验；
  `withdraw` 走申请人身份判据（`applicant_id == operator`），不受影响。
- 前端：待办/已办/详情均不传租户参数（服务端从会话取），前端零改动；接口形状不变。

### ③ 同一渲染分支

本轮为后端授权面，无 UI 渲染分支改动。角色删除后的部门选择器行为不变（数据权限关联在保存时
读取，删除后自然为空）。

### ④ 共享工具的全部调用方

- `common::tenant::grant_ends_match`：本轮新增 4 处调用（3 个写入口 + 解析出口），
  既有调用方（角色解析、SCIM 组绑定、授权一致性）不受影响——函数语义未改。
- `common::tenant::tenant_allowed` / `tenant_scope`：语义未改，仅新增调用点。
- `role_dept_repo.delete_by_role_id_conn`：既有方法（`update_data_scope` 已在用），本轮新增
  两个删除调用方；`sys_dept` / `sys_user` / `sys_post` / `sys_menu` 的关联清理逐点回查：
  - `sys_user_service` 删除用户：`user_role` + `user_post` + `user_dept` 全清 ✅
  - `sys_menu_service` 删除菜单：`role_menu` 清 ✅
  - `sys_dept_service` 删除部门：`sys_user_dept` 清、`sys_role_dept`/`sys_user` **有引用即阻断**（设计如此）✅
  - `sys_post_service` 删除岗位：`sys_user_post` 有引用即阻断 ✅
  - 角色删除：本轮补 `role_dept` 后四张从表全清 ✅

## 4 预先存在问题：操作日志轮询的增量判据没接到入口

`integration_tests/sys_oper_log.rs` 的 `wait_operlog_by_url_n(expected_count)` 早已记录
"同 URL 两次 create 会在第二次落库前重复取到第一条 ⇒ id1==id2"，但唯一入口 `create_oper_log`
仍调用 `wait_operlog_by_url(..., 1)`。b270 全量并行回归实测复现（`两次写入 oper_id 应递增` 红，
隔离复跑绿）。修法：新增 `operlog_count_by_url` 先读当前条数，POST 后等 `before + 1` 条；
删除无人调用的 `wait_operlog_by_url` 包装。回归 `integration_tests::sys_oper_log` 8/8 绿。

这是"修了判据没修入口"的又一例，按预存在问题一并修复。编号说明：本轮初稿沿用会话上下文里的旧批次号 b227，落盘前核对仓库实际批次（b269 为最新、**当时认定** b227 号段不存在）后统一订正为 **b270**，代码注释与本台账同步改名。（b278 补记：该"号段不存在"的判断只对**文件名**成立——紧接 b226 的那轮实际落盘为 `quality-batch-217-2026-11-21.md`，是历史 compaction 期把 b227 误标成重号的 b217；两份 b217 台账已在各自头部交叉辨析。）

## 5 兼容性与存量影响

- **接口形状不变**：无新端点、无 DTO 变更、无数据库迁移。
- **行为变化（均为安全修正，需在发布说明点明）**：
  1. 跨租户改派/委派/加签从"成功"变为 400 并点名租户不一致；
  2. 租户管理员不能再按 taskId 读取他租任务详情（平台操作者保留代管）；
  3. 若历史脏数据把本租任务挂到他租用户名下，该用户的待办/红点会减少（数据回到正确一侧）；
  4. 若单据的审批人解析结果**全部**是他租用户，提交从 200 变为 400
     `assignee_tenant_mismatch`——这是把"静默卡死"提前成"可行动的报错"。
- **存量脏数据**：`sys_role_dept` 中角色已软删的孤儿行不会被自动清理（避免启动期写放大），
  但新删除路径不再产生；如需清理可另案提供一次性脚本。`delete_dept` 的拦截行为不变。

## 6 验证汇总（只测变化面，全量仍 b267 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 新增租户边界测试 | `cargo test -j2 --lib integration_tests::flow_task_tenant` | **5 passed / 0 failed** |
| 流程全链路回归 | `cargo test -j2 --lib integration_tests::flow` | **47 passed**（含 5 新例） |
| 流程服务单测 | `cargo test -j2 --lib sys_flow_service` | **17 passed** |
| 角色/部门/用户回归 | `cargo test -j2 --lib integration_tests::sys_` | 首次 106 passed / 1 failed（§4 偶发，已修）；复跑操作日志 8/8 绿 |
| 操作日志回归 | `cargo test -j2 --lib integration_tests::sys_oper_log` | **8 passed** |
| i18n 键对齐 | `cargo test -j2 --lib integration_tests::i18n_keys` | **3 passed**（新增 2 键 zh/en 同步） |
| 日志导出回归 | `cargo test -j2 --lib integration_tests::sys_log_clean_export` | **4 passed** |
| 格式 | `cargo fmt --all -- --check` | PASS（顺带修正 b223 遗留的 `dataset_sql.rs` 测试格式漂移） |
| 静态检查 | `cargo clippy -j4 --workspace --all-targets -- -D warnings` | PASS |
| 变化面门禁 | `run-gates.py --only …`（见 `_b270_changed_gates`） | 见 §7 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 无新增不可达提交 |

**基线口径**：本轮为变化面轮，**不刷新** libtest/vitest 计数基线（下一全量轮统一刷新）；
新增 5 条集成测试已计入本轮实测，基线 JSON 仍记录 b226 全量断面，属既有口径，
不在本轮改动（避免把"增量读数"签成"全量承诺"）。

## 7 门禁与提交

### 7.1 变化面门禁

见 `_b270_changed_gates.stdout`：`docnum` / `rusthyg` / `iflet` / `cfgstruct` / `dialect` /
`pcdisc` / `pgscan` / `dangaudit` / `tenant` / `linkaudit` / `doc heading` / `mdtable` /
`eol` / `docbaseline` 等后端与文档判据（前端本轮零改动，`vitest`/`vue-tsc`/`eslint` 不跑）。

### 7.2 提交

- **终态**：stepby-axum `842758b` · 根仓 `4462dff` · stepby-vue `4bbef25`（无改动）。
- **stepby-axum**：`service/sys_flow_service.rs`、`repository/sys_flow_task.rs`、
  `repository/sys_flow_log.rs`、`service/sys_role_service.rs`、`handler/flow_handler.rs`、
  `locales/{zh-CN,en-US}.yml`、`common/dataset_sql.rs`（格式）、
  `integration_tests/{flow_task_tenant.rs(新),sys_oper_log.rs,flow.rs,mod.rs}`。
- **根仓**：本台账 + `CHANGELOG.md` + gitlink。
- **stepby-vue**：无改动。
- 三仓 tracked 干净、无 stash；悬挂提交按 `dangling_audit.py` 复核后登记。
