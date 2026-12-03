# b461：`sys_user_credential` 审计空白（passkey 凭据零留痕）

> 日期：2026-12-03 | 三仓：`stepby-axum` | 本轮只测变化面

## 1. 立案（b460 挂账清单里风险最高的一项）

`sys_user_credential` 存 **WebAuthn 凭据（passkey）**：
`credential_id` + `public_key` 就是「这台设备能登录这个账号」的凭据。
改它一行 = 改变登录要素：

| 动作 | 后果 |
|---|---|
| **新增一行** | 多一台设备能免密登录。若攻击者能注册自己的认证器，等于给自己开了一个 **绕过密码的入口**——而且**改密码也不影响它** |
| **删除一行** | 那台设备登不进来（拒绝服务；也是"清理现场"的常见动作） |

而这张表**零 `audit_`**：

```
grep -c "audit_" src/service/webauthn_service.rs → 0
SELECT COUNT(*) FROM sys_audit_change WHERE table_name='sys_user_credential' → 0
```

## 2. 修法：2 处，同事务

| 方法 | 审计 |
|---|---|
| `create_passkey`（INSERT） | `audit_insert` |
| `delete_credential`（DELETE） | `audit_delete` |

### 2.1 `update_counter` **刻意不加**

按 AGENTS 第 21 条的判定问法：「这一行被改掉之后，**谁的能力变了**？」

`update_counter` 写的是 `sign_count` / `last_used_at` —— **每次成功登录都会写**，
没有任何人的能力因此改变。给它加审计的后果是**审计面被登录流水刷满**，
真实变更信号被淹没。

这条不只写在注释里，还立了一条**反向断言**（见 §3.2）。

### 2.2 `create_passkey` 的事务形态是这轮的难点

它实现的是 `webauthn-rs` 的 `PasskeyStore` trait：

```rust
async fn create_passkey(...) -> PasskeyResult<()>   // 不能在其内部构造 ServiceError 事务
```

所以用「`*_conn` + `DbErr` 事务」：审计与 insert 同提交/同回滚，
事务错误按 `PasskeyError::DatabaseError` 传播——与原 insert 失败**同一条出口**
（不新增错误分支，不改调用方的错误处理）。

### 2.3 补的仓储方法

`sys_user_credential` 原有 `insert` / `delete_owned` 内部都写死 `self.base.db()`
（b459 立过的同族缺陷：在 `transaction(|txn| ...)` 里调用会**另开连接**）。已补：

- `insert_conn`
- `delete_owned_conn`
- `find_by_cred_id`（审计要 before 快照——删除后查不到）

原方法改为它们的非事务包装（同一段 SQL 的唯一实现）。

## 3. 判据

### 3.1 形状锁（正向）

`passkey_create_and_delete_audit_inside_their_transactions`：
扫描 `create_passkey` / `delete_credential` 两个方法体，要求有 `audit_*`，
且调用点在 `transaction::<` 之后；采集面自检 ≥2。

### 3.2 形状锁（反向）— 这轮新增的判据类型

`auth_counter_updates_must_not_be_audited`：
断言 `update_counter` 的函数体里**不得出现 `audit_`**。

> 这是本仓第一条"**禁止**加审计"的判据。
> 之前所有审计判据都是"必须有"，于是"顺手多加一处"从来不会红——
> 而噪声与缺失同属口径错，且**噪声更贵**（它把真实信号淹掉）。

### 3.3 变异（`stepby-axum/scripts/verify_b461_mutations.py`，3 处）

| 变异 | 目标判据 | 结果 |
|---|---|---|
| M1 `delete_credential` 删掉 `audit_delete` | 正向 | 红 |
| M2 `create_passkey` 删掉 `audit_insert` | 正向 | 红 |
| M3 给 `update_counter` **加上** `audit_update` | **反向** | 红 |

M3 是反向断言的正控——它证明"顺手多加审计"这条路真的会被拦住。

## 3.4 真机抓到一条「判据绿、真机漏」——这是本轮最有价值的发现

给 `delete_credential` 补完审计后，真机跑删除路径，在
`sys_audit_change.before_data` 里读到了**公钥明文**：

```json
{"credId":28,"credentialId":"b461dbg-cred","publicKey":"PROBE_PUBKEY","name":"b461dbg-key",...}
```

根因不在审计代码，而在脱敏清单 `SENSITIVE_KEY_MARKS`：

| 我写的 | 真机 JSON 的键 | 匹配结果 |
|---|---|---|
| `"public_key"` | `publicKey` | `"publickey".contains("public_key")` → **false** |
| `"credential_id"` | `credentialId` | 同上，不命中 |

实体上标着 `#[serde(rename_all = "camelCase")]`，所以快照序列化出来是 **camelCase**；
而脱敏匹配是 `kl.contains(mark)`（小写后子串匹配）。snake_case 的 mark 永远打不中
camelCase 的键。

**更值得记的是判据为什么没抓到**：我写的第一版
`sanitize_masks_credential_material_keys` 用的是**手写的 snake_case JSON**，
于是判据绿、真机漏。

> **判据的输入必须复现「生产序列化形态」，不能用手写的等价结构。**
> 这里差的就是 `rename_all = "camelCase"` 这一步——它发生在 serde 里，
> 手写 `json!({...})` 完全绕过了它。

修法两条：
1. 清单**同时登记 camelCase 与 snake_case**（迁移脚本 / 裸 SQL 快照可能走另一条路）；
2. 判据改用 **camelCase 键**（照抄真机输出），并保留 snake_case 一组做交叉保护。

修完真机复验：

```
OK    E1 删除留痕         HTTP 200 DELETE=1
OK    E2 快照可辨认        含凭据名=True
OK    E3 无公钥明文        泄漏=False
清理后残留：0
```

E2 与 E3 同时绿是关键：**凭据名保留**（答得出删的是哪一把）而**公钥打码**
（不复制凭据材料）—— 这才是审计该有的形态。

### 3.5 这条发现的意义超出本轮

它说明「脱敏」这个动作有三个容易分裂的口径，本仓此前只守住了一个：

| 口径 | 谁在用 | 本轮状态 |
|---|---|---|
| **数据库列名**（snake_case） | 迁移、裸 SQL | 已登记 |
| **序列化键名**（camelCase） | 实体 `Serialize` → 审计快照 | **本轮补上**（此前漏） |
| **日志字段名** | `tracing` 结构化字段 | 既有（`oper_log` 的 10 字段口径） |

**同一个逻辑字段（公钥）在三处有三个名字**，任何一处按"我记得的列名"写清单就会漏。

## 3.6 顺带：`tenant` 门禁 R1 抓到「凭据查询缺租户谓词」

给审计补 before 快照时新加了 `find_by_cred_id(cred_id, user_id)`，
`tenant` 门禁当场红：

```
R1|stepby-axum/src/repository/sys_user_credential.rs::find_by_cred_id（基线 0 → 当前 1）
```

这是**真实的多租户缺陷**，不是误报：`cred_id` 是**全局自增主键、跨租户唯一**，
只按 `(cred_id, user_id)` 过滤在"平台操作者代管"场景下会把另一个租户的行读出来
写进审计快照 —— 那是跨租户数据泄漏。

修法：`find_by_cred_id` / `delete_owned_conn` 都增 `tenant_id: Option<i64>`，
语义与 `tenant_scope` 三态一致（`Some(tid)` 只该租户 / `None` 不限制）；
服务层 `delete_credential` 与 handler 贯通 `tenant_scope(operator.tenant_id())`。

`PasskeyStore::delete_passkey` 那条路径**保留不限租户**，并在注释里写明理由：
webauthn-rs 的契约只给 `user_id` + `credential_id`，拿不到 tenant 上下文；
而 `user_id` 全局唯一且一条用户只属于一个租户，所以"按 user_id 收敛"在这里
等价于按租户收敛。**这不是放宽，是把两种收敛方式的等价性写清楚。**

## 4. 验证

| 项 | 结果 |
|---|---|
| 后端 `cargo test --lib` | 见 §6 |
| webauthn 相关测试 | 20 passed / 0 failed（含 `test_register_happy_path_with_soft_authenticator`，真实走完注册链路） |
| 变异 | 3 处红（`judge_fired` 为真） |

`test_register_happy_path_with_soft_authenticator` 全绿是本轮的关键证据：
它不是形状锁，而是**真实跑通注册链路**——说明审计插入没有破坏 passkey 注册。

## 5. 四轮的共同结构（b459/b460/b461）

| 轮次 | 表 | 缺审计的后果 | 本轮补的 |
|---|---|---|---|
| b459 | `sys_tenant_domain` | 域名绑定 = 登录入口归属，查不到谁绑的 | 5 方法 |
| b459 | `sys_pat` | 长期 token ⇒ 绕过 2FA 的静默持久化提权 | 4 方法 |
| b460 | `sys_oauth_client` | 改 `redirect_uris` = 授权码拦截 | 6 方法 |
| b461 | `sys_user_credential` | 注册认证器 = **绕过密码的登录入口** | 2 方法 + 1 条反向断言 |

四张表都是「改一行就换掉一个信任关系」的关系表。

## 6. 验证汇总

| 项 | 结果 |
|---|---|
| 后端 `cargo test --lib` | 3136 passed / 0 failed / 1 ignored（+3 例：2 正 + 1 反） |
| `cargo fmt` / `clippy --all-targets` | 零警告 |
| 变异 | 3 处红 + 逐字节还原自证 |
| 门禁 | 见正文 |

## 7. 有意挂账（§7）

1. **其余 14 张治理表**：`sys_oauth_provider` / `sys_oauth_consent` / `sys_oauth_user` /
   `sys_scim_group` / `sys_data_rule` / `sys_report*` / `sys_msg_*` / `sys_rate_limit` /
   `sys_tenant_package` / `sys_task` / `sys_backup_log` / `sys_flow_task` /
   `sys_op_recording` / `sys_recording_command`。
   其中 `sys_rate_limit`（改限流阈值 = 直接削弱防护）与 `sys_data_rule`
   （改数据权限规则 = 改谁能看哪些行）风险最高。
2. **仍然没有集中台账**：四轮都是**逐文件**形状锁。防不住"新增一张治理表忘了审计"。
   需要 `AUDITED_TABLES` + 全仓双向对账锁，前提是先定"治理面"口径。
   **本轮补了反向断言之后，这个缺口更值得修**：现在能防"多加"，但还防不住"漏加"。

## 8. 落地清单

| 文件 | 改动 |
|---|---|
| `src/repository/sys_user_credential.rs` | 补 `insert_conn` / `delete_owned_conn` / `find_by_cred_id`；原方法改包装 |
| `src/service/webauthn_service.rs` | `create_passkey` / `delete_credential` 补审计；+2 判据（1 正 1 反） |
| `src/service/sys_audit_change_service.rs` | **脱敏清单补凭据材料（camelCase + snake_case）**；+1 判据 |
| `src/handler/webauthn_handler.rs` | `delete_credential` 传 `tenant_scope(operator.tenant_id())` |
| `stepby-axum/scripts/verify_b461_mutations.py` | 3 处变异（含反向正控） |
| `stepby-axum/scripts/verify_b461_passkey_audit.py` | 真机 E1–E3（含"无公钥明文"） |
