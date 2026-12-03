# b466：`sys_msg_template` 审计空白（消息模板零留痕）

> 日期：2026-12-03 | 三仓：`stepby-axum` | 一表一提交（第 4 张）

## 1. 立案

`sys_msg_template` 决定「系统发给用户的邮件/短信**长什么样**」：
`template_subject` + `template_content`（含占位符）+ `channel_code`。

| 改动 | 后果 |
|---|---|
| `template_content` 换成钓鱼正文 | 系统用自己的域名/号码发出**伪造通知**（用户无法分辨真假） |
| 加一个指向攻击者的链接 | 同上，且以官方身份引导点击 |
| `channel_code` 换渠道 | 站内信→短信会**产生真实费用** / 暴露手机号 |
| `status` 置非 `'0'` 或删除 | 相关通知**静默不发** |

而这张表**零 `audit_`**（真机 5 行）。

## 2. 修法：3 处（原本都无事务）

| 方法 | 审计 | 事务 |
|---|---|---|
| `add_template` | `audit_insert` | **新增**（原直接 `insert`） |
| `edit_template` | `audit_update` | **新增**（原直接 `update`） |
| `delete_template` | `audit_delete`（逐行） | **新增**（原直接 `delete_by_ids`） |

仓储补 `delete_by_ids_conn`（**第六次**撞到"内部写死 `self.base.db()`"）。
`edit_template` 的 `before` 快照在 `existing.into()` 之前克隆（**第六次**）。

> 这两个"第六次"值得注意：说明这不是偶发失误，而是本仓长期存在的两个结构性缺口
> （仓储方法缺 `_conn` 变体、审计快照取在 `into()` 之后）。
> 前几轮都是逐点修，本轮仍是逐点修——**但应该有一条形状锁**（见 §5 挂账）。

## 3. 判据

`every_msg_template_write_audits_inside_its_transaction`：
MULTI_BRANCH 精确计数（b463 立的形状），三个方法各查对应审计调用且都要在事务内；
采集面自检 ≥3。

## 4. 变异（3 处）

| 变异 | 结果 |
|---|---|
| M1 `add_template` 删掉 `audit_insert` | 红 |
| M2 `edit_template` 删掉 `audit_update` | 红 |
| M3 `delete_template` 删掉 `audit_delete` | 红 |

## 5. 验证

| 项 | 结果 |
|---|---|
| template 相关测试 | **37 passed / 0 failed**（含 `channel_code_rename_cascades_same_tenant_templates_only`） |
| 新判据 | PASS |
| 变异 | 3 处红 |
| 后端全量 | 见提交信息 |

## 6. 下一个该做的是「不再逐表修」的那一步

六轮（b459–b466）都是**逐表**补审计 + **逐文件**形状锁。这条路已经走完 6 张表，
还剩 4 张业务域。但更根本的问题一直没动：

> **没有集中的 `AUDITED_TABLES` 台账 + 全仓双向对账锁。**
> 现在的判据都是 `include_str!("本文件")` + 方法名清单 ——
> **新增一张治理表时，没有任何东西会红。**

本轮之后应该优先做这一步（而不是继续逐表补），否则"补完 10 张表"只解决存量，
不解决增量。这也是 §7 挂账里躺了三轮的那一条。

## 7. 一表一提交进度

| # | 表 | 状态 |
|---|---|---|
| 1 | `sys_data_rule` | ✅ b463 |
| 2 | `sys_oauth_provider` | ✅ b464 |
| 3 | `sys_msg_channel` | ✅ b465 |
| 4 | `sys_msg_template` | ✅ b466（本轮） |
| 5 | `sys_report` / `sys_report_sub` | 待做 |
| 6 | `sys_scim_group` | 待做 |
| 7 | `sys_op_recording` | 待做 |
