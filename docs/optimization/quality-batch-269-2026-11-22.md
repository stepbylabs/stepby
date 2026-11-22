# 质量优化台账 b269（2026-11-22，第42轮·变化面轮）

## 1 起点与基线

- 起点：根仓 `5003a08` / stepby-axum `a0f2018` / stepby-vue `4bbef25`（b268 终态），三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂 20 枚无新增。无未完成任务。
- 本轮性质：第 42 个质量轮（变化面轮，距 b267 全量 2 轮）——按约定只测变化面，全量断面仍 b267。主审亲自全码深审（前几轮 agent 因网络失败，本轮不启动）。
- 基线门禁：`_b269_baseline.log` 18 把 **PASS 18 / FAIL 0 / UNRUN 0**；clippy `-D warnings` 全绿。
- 立项：1 项（后端 P1，自审安全漏洞，端到端坐实：超管提交时 admin 补位把提交人重新加回审批人）。

## 2 复核方法（候选回码坐实）

主审逐一深审并回码判定：
- 工作流引擎（前几轮未深挖）：`resolve_node_assignees` / `resolve_node_assignee_pairs` / `dedupe_and_guard`（V2 §6-4 自审剔除 + 去重取高权重）、`resolve_policy`（User/DeptLeader/Role 三策略，租户+启用态过滤）、`load_task_for_act`（只校验 `assignee==operator`）、`approve_or_reject`（条件更新幂等）。
- 定时任务调度器：`cluster.rs` 集群锁（fencing token + CAS 释放 + TTL 自愈）、`mod.rs` 内置 cron/lock_renew——成熟。
- 通知公告已读：`mark_read` / `mark_read_all` / `mark_all_unread_read`（事务 + 按父公告租户分组 + `ON CONFLICT DO NOTHING` 幂等 + unread_filter 单一事实源）——成熟。
- 共用解析函数 `parse_id_list` / `dedupe_preserving_order` 单一事实源——成熟。
- **坐实**：`dedupe_and_guard`（`sys_flow_service.rs:919-927`）的 admin 补位分支无"提交人是否为超管"前提。提交人 uid=1 且节点解析出 `[admin(1), other(2)]` 时：retain 剔除 1 → 剩 `[2]` → 补位分支 `!seen.contains(1)` 为真 → push `(1,1)` ⇒ 提交人 admin 被重新加回审批人。审批期 `load_task_for_act` 只校验 `assignee==operator`，不校验 `operator!=applicant` ⇒ 可自审。加真实函数测试跑红坐实：`out=[(2,1),(1,1)]`（期望 `[(2,1)]`）。
- **设计意图反证**：`docs/optimization/audit-oss-benchmark-2026-10-05.md:575/614` 明确记载"graph 链节点全用 `role:admin` 触发禁止全链自审 400，测试改用 stepby 提交/admin 审批"——证明系统铁律是"admin 提交绝不可自审"，补位加回 admin 是缺陷而非设计。注释 line 844 旧描述"admin 自身提交且无其他审批人时保留 admin"与实际 400 行为矛盾（过时认知，正是 bug 根源），本轮一并订正。

## 3 逐项落地与四维度横查

### B1（后端 P1）超管提交时 admin 补位重新制造自审

**缺陷**：`dedupe_and_guard` 的 admin 补位分支 `if !seen.iter().any(|uid| *uid == 1) { seen.push((1,1)) }` 缺少"提交人非超管"前提。当提交人就是超管（uid=1，`SUPER_ADMIN_USER_ID`）且节点审批人解析结果含 admin 本人 + 他人时，剔除提交人后补位逻辑把 admin（=提交人）重新加回审批人列表 ⇒ 违反 V2 §6-4「提交人不得自审」铁律。可触发路径：`ApproverPolicy::User{user_id:1}` 显式指定或 `Role` 策略把超管解析进审批人，配合 admin 本人提交单据；审批期 `load_task_for_act` 仅校验持有者身份，无二次自审拦截。

**修法**：补位分支加前提 `applicant_id != SUPER_ADMIN_USER_ID`，与同族 `resolve_reassign_target`（:2586 `c == applicant_id → continue`）、`resolve_escalation_target`（:2628 同）口径对齐——补位候选必须先排除提交人。同时订正 line 843-846 的过时注释（旧描述把 400 行为误记为"保留 admin"）。一处修复覆盖全部开轮路径。

**四维度横查**：
- ①同一判据（admin 补位是否排除提交人）：全仓 `dedupe_and_guard` / `SUPER_ADMIN_USER_ID` 补位点逐点判定——`sys_flow_service.rs:931`（本项，已修）、`:2583+2586` resolve_reassign_target（候选循环已有 `c == applicant_id → continue`，正确）、`:2626+2628` resolve_escalation_target（同，正确）、`:1083` notice 超管判定（通知收件人语义，非审批人补位）、`constants.rs:8` 常量定义——无同族漏网。三处 admin 回退判据现已同源。
- ②同一入口：`dedupe_and_guard` 是唯一自审剔除/补位守卫，全部开轮路径（`:985`/`:1141`/`:1506`，含 `engine_open_round`）都经 `resolve_node_assignee_pairs → dedupe_and_guard`——一处修复全覆盖。
- ③同一渲染分支：无 UI 渲染分支（后端纯函数）。
- ④共享工具调用方：`SUPER_ADMIN_USER_ID` 常量只读引用，其它调用方（在线踢人/角色保护/通知等）语义不同、不受影响；flow 全部 16 个单测 + clippy 全跑。

**变异实证**：修复前 `test_dedupe_guard_super_admin_applicant_not_readded_by_fallback` 红（`out=[(2,1),(1,1)]`）；修复后绿。同测试新增 3 组对照——普通用户提交时 admin 补位仍生效（防过度修复）、全链自审仍返回空交 400、一人一票取最高权重不变——全部通过。

## 4 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 深审其它方向（工作流策略解析/调度器集群锁/公告已读/共用解析函数）均回码证伪，无立项。
- 备注：admin 补位的设计初衷（剔除提交人后仍有他人时保证有一名兜底审批人）在无自审冲突时保留，本项只收窄"提交人=超管"这一种会自审的情形。

## 5 验证汇总（只测变化面，全量仍 b267 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁基线 | `run-gates.py --only {18 把}` (`_b269_baseline.log`) | PASS 18 / FAIL 0 / UNRUN 0 |
| flow 单测 | `cargo test --lib service::sys_flow_service::tests` | 16/16（含 1 新增四场景测试） |
| clippy | `cargo clippy --workspace --all-targets -- -D warnings` | 全绿（两次） |
| 变化面门禁 | `run-gates.py --only {16 把}` (`_b269_verify1.log`) | PASS 16 / FAIL 0 / UNRUN 0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 20 枚已登记、无新增 |

## 6 提交

- 提交序：stepby-axum 先行（`service/sys_flow_service.rs`），根仓随后（本台账 + CHANGELOG + gitlink）。vue 无改动。
- 悬挂：终点审计无新增；三仓 tracked 干净、无残留进程。
