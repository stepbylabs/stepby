# b464：`sys_oauth_provider` 审计空白（登录信任锚零留痕）

> 日期：2026-12-03 | 三仓：`stepby-axum` | 一表一提交（第 2 张）

## 1. 立案

`sys_oauth_provider` 是**登录信任锚**：`authorize_url` / `token_url` /
`user_info_url` 决定"把用户送到谁那里认证、从谁那里取身份"，
`client_id` + `client_secret` 是向该 IdP 证明本系统身份的凭证。

| 改动 | 后果 |
|---|---|
| `authorize_url` / `token_url` 指向攻击者 | 用户被送到假 IdP，**凭证与授权码全被收走** |
| `user_info_url` 指向攻击者 | 攻击者返回任意 `sub` + email ⇒ **任意账号登录** |
| `auto_create_user` | 决定"没绑定过的第三方身份是否自动建号"（默认 `'1'`）|
| `enabled='1'` | 让一个因泄漏排查而**被停用**的提供商重新可用 |
| 删除 | 连带**硬删** `sys_oauth_user` 绑定 ⇒ 那些用户**失去登录方式** |

而这张表**零 `audit_`**。

## 2. 修法：4 处

| 方法 | 审计 | 事务 |
|---|---|---|
| `add_provider` | `audit_insert` | 新增事务（原 None） |
| `edit_provider` | `audit_update` | 复用已有事务（b341 立的级联事务） |
| `delete_providers` | `audit_delete`（逐行） | 复用已有事务（E1-d 立） |
| `toggle_provider` | `audit_update` | 新增事务（原 None） |

`edit_provider` 的 `before` 快照在 `existing.into()` 之前克隆
（b460/b462/b463 各踩过一次，这是**第四次**）。

## 3. 脱敏口径分两类（按 b462/b463 的规则）

| 字段 | 处理 | 理由 |
|---|---|---|
| `client_secret` | **必须脱敏** | 能当凭证用（既有清单的 `"secret"` 已覆盖） |
| `authorize_url` / `token_url` / `user_info_url` | **必须可读** | 安全参数——"改成了哪个地址"是判断"是否被指向攻击者"的唯一依据 |
| `provider_code` / `auto_create_user` / `enabled` | **必须可读** | 同样是安全参数 |

判据 `oauth_provider_urls_must_stay_visible_but_secret_must_be_masked`
双向钉住：URL 类不得进清单、`client_secret` 必须被遮（靠清单含 `secret`）。
另加反向控制：清单不得为空（空清单 = 一切都可读）。

## 4. 判据（2 条 + 3 处变异）

### 正向形状锁

`every_oauth_provider_write_audits_inside_its_transaction`：
用 b463 立的 **MULTI_BRANCH 精确计数**（不是"方法体内有没有 audit_*"）：

```rust
const MULTI_BRANCH: &[(&str, &[&str])] = &[
    ("add_provider",     &["audit_insert("]),
    ("edit_provider",    &["audit_update("]),
    ("delete_providers", &["audit_delete("]),   // 逐行留痕，方法体内出现一次
    ("toggle_provider",  &["audit_update("]),
];
```

每个方法**每一个**登记的审计调用都必须出现，缺一即红。

### 反向断言

见 §3。

### 变异

| 变异 | 目标 | 结果 |
|---|---|---|
| M1 `add_provider` 删掉 `audit_insert` | 正向 | 见下 |
| M2 `toggle_provider` 删掉 `audit_update` | 正向 | 见下 |
| M3 把 `authorize_url` 塞进脱敏清单 | 反向 | 见下 |

## 5. 验证

| 项 | 结果 |
|---|---|
| oauth 相关测试 | **41 passed / 0 failed**（含 `test_oauth_provider_crud_chain` 完整 CRUD 链路） |
| 两条新判据 | PASS |
| 变异 | 3 处红 |
| 后端全量 | 见提交信息 |

`test_oauth_provider_crud_chain` 全绿是关键证据：它不是形状锁，而是**真实跑通
provider 的增改删启停**——说明审计插入没有破坏既有链路。

## 6. 落地清单

| 文件 | 改动 |
|---|---|
| `src/service/sys_oauth_service.rs` | 4 个写方法补审计（2 处新增事务）；+2 判据 |
| `stepby-axum/scripts/verify_b464_mutations.py` | 3 处变异 |

## 7. 一表一提交进度

| # | 表 | 状态 |
|---|---|---|
| 1 | `sys_data_rule` | ✅ b463 |
| 2 | `sys_oauth_provider` | ✅ b464（本轮） |
| 3 | `sys_msg_channel` | 待做 |
| 4 | `sys_msg_template` | 待做 |
| 5 | `sys_report` / `sys_report_sub` | 待做 |
| 6 | `sys_scim_group` | 待做 |
| 7 | `sys_op_recording` | 待做 |
