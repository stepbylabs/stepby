# b465：`sys_msg_channel` 审计空白（通知渠道零留痕）

> 日期：2026-12-03 | 三仓：`stepby-axum` | 一表一提交（第 3 张）

## 1. 立案

`sys_msg_channel` 决定「系统通知从哪条通道发出去、发给谁」：`channel_type`
（email / sms / site）+ `config_json`（SMTP 主机、短信网关 URL、鉴权头、webhook）。

| 改动 | 后果 |
|---|---|
| `config_json` 的 SMTP 主机/凭据改成攻击者的 | 所有系统邮件（含**验证码**、告警）**经过攻击者** |
| 短信网关 URL 改成攻击者的 | 所有短信（含**验证码**）外流 |
| `status` 置非 `'0'` | 渠道停用 ⇒ 告警**静默不发**（可用来压制通知） |
| 删除 | 同上，且连带删模板引用校验过的绑定 |

而这张表**零 `audit_`**（真机 3 行数据）。

## 2. 修法：3 处

| 方法 | 审计 | 事务 |
|---|---|---|
| `add_channel` | `audit_insert` | **新增**事务（原 None） |
| `edit_channel` | `audit_update` | 复用已有事务（b336 立的改名级联事务） |
| `delete_channel` | `audit_delete`（逐行） | **新增**事务（原 `delete_by_ids` 无事务） |

仓储补 `delete_by_ids_conn`（原方法内部写死 `self.base.db()` —— b459 立过的同族缺陷，
这是**第五次**撞到）。

`edit_channel` 的 `before` 快照在 `existing.into()` 之前克隆（**第五次**）。

## 3. 新情形：单字段内混合「凭证 + 配置」

`config_json` 是 `EncryptedString`（落库前加密），所以审计快照的 after 拿到的是**密文**：

- **好的一面**：明文不会进审计表（符合 b461 立的"凭据材料不进快照"）；
- **需注意的一面**：密文也让审计**回答不了"改成了什么"**——这是与前几轮的实质差异。

### 本轮的取舍：接受密文，不解密

理由三条：

1. 该列本身是"凭证 + 配置"的混合体，**拆不开就无法只遮一半**；
2. 审计仍能回答最关键的三个问题：**谁**、**什么时候**、**哪一行的哪个字段变了**
   （`diff_changed_fields` 会列出 `config_json`）；
3. 若强行解密再进快照，等于把凭证复制到**权限面更宽**的表——正是 b461 立过的反面。

这条**写进了判据的文档注释**，避免下一轮有人"顺手解密以便审计可读"。

### 与 b462/b463/b464 的口径关系

| 轮次 | 字段 | 处理 | 理由 |
|---|---|---|---|
| b462 | `capacity` / `refill_per_second` | 可读 | 安全参数，不是凭证 |
| b463 | `rule_value` / `op` | 可读 | 规则语义就是审计要记的 |
| b464 | `authorize_url` / `token_url` | 可读 | "改成了哪个地址"是唯一判断依据 |
| b464 | `client_secret` | 脱敏 | 凭证 |
| **b465** | **`config_json`（整列）** | **密文原样** | 混合体拆不开；不解密是**主动选择**，有明确理由 |

## 4. 判据

### 正向形状锁

`every_msg_channel_write_audits_inside_its_transaction`：MULTI_BRANCH 精确计数
（b463 立的形状），`add_channel` / `edit_channel` / `delete_channel` 各查对应审计调用，
且都要在事务内。

### 变异（3 处）

| 变异 | 目标 |
|---|---|
| M1 `add_channel` 删掉 `audit_insert` | 正向 |
| M2 `edit_channel` 删掉 `audit_update` | 正向 |
| M3 `delete_channel` 删掉 `audit_delete` | 正向 |

## 5. 验证

| 项 | 结果 |
|---|---|
| msg 相关测试 | **54 passed / 0 failed** |
| 新判据 | PASS |
| 变异 | 3 处红 |
| 后端全量 | 见提交信息 |

## 6. 落地清单

| 文件 | 改动 |
|---|---|
| `src/repository/sys_msg_channel.rs` | 补 `delete_by_ids_conn`（原方法改包装） |
| `src/service/sys_msg_service.rs` | 3 个写方法补审计（2 处新增事务）；+1 判据 |
| `stepby-axum/scripts/verify_b465_mutations.py` | 3 处变异 |

## 7. 一表一提交进度

| # | 表 | 状态 |
|---|---|---|
| 1 | `sys_data_rule` | ✅ b463 |
| 2 | `sys_oauth_provider` | ✅ b464 |
| 3 | `sys_msg_channel` | ✅ b465（本轮） |
| 4 | `sys_msg_template` | 待做 |
| 5 | `sys_report` / `sys_report_sub` | 待做 |
| 6 | `sys_scim_group` | 待做 |
| 7 | `sys_op_recording` | 待做 |
