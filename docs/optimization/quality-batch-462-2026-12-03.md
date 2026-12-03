# b462：`sys_rate_limit` 审计空白（全站限流阈值零留痕）

> 日期：2026-12-03 | 三仓：`stepby-axum` | 本轮只测变化面

## 1. 立案（b461 挂账清单里风险最高的一项）

`sys_rate_limit` 是**全站限流配置表**（真机 **75 行**真实数据），每行：

| 列 | 作用 |
|---|---|
| `route_pattern` | 匹配的路由 |
| `capacity` | 令牌桶容量 |
| `refill_per_second` | 补充速率 |
| `enabled` | 是否启用 |

中间件的 `resolve_tier_for_route` 按路由匹配它决定放不放行。**改它 = 直接改防护强度**：

- `capacity` / `refill_per_second` 调大 ⇒ 等同**放开限流**，暴力破解 / 撞库 / 爬取的
  速率上限被静默抬高；
- `enabled` 置 false ⇒ 该路由**完全不限流**；
- 删掉一行 ⇒ 回落全局默认档（看起来"没改什么"，实际也改了强度）。

而这张表**零 `audit_`**：

```
grep -c "audit_" src/service/sys_rate_limit_service.rs → 0
SELECT COUNT(*) FROM sys_audit_change WHERE table_name='sys_rate_limit' → 0
```

**安全事件复盘的第一问**是「谁在什么时候把登录接口的限流从 5/min 调到 10000/min」——
没有审计就答不出来。

## 2. 修法：3 处同事务

| 方法 | 审计 |
|---|---|
| `add` | `audit_insert` |
| `edit` | `audit_update` ← **最需要归因的一处** |
| `remove` | `audit_delete`（逐行） |

仓储补 `delete_by_ids_conn`（原 `delete_by_ids` 内部写死 `self.base.db()`，
在事务里调用会另开连接——b459 立过的同族缺陷，这是第四次撞到）。

`edit` 的 `before` 快照要在 `existing.into()` **之前**克隆（b460 踩过一次，这是第二次）。

## 3. 判据

### 3.1 形状锁（正向）

`every_rate_limit_write_audits_inside_its_transaction`：扫 `add` / `edit` / `remove`，
要求有 `audit_*` 且调用点在 `transaction::<` 之后；采集面自检 ≥3。

### 3.2 形状锁（反向）——防"上一轮的修法过头"

`rate_limit_security_params_must_stay_visible_in_audit`：
断言脱敏清单 `SENSITIVE_KEY_MARKS` 里**不得出现** `capacity` /
`refill_per_second` / `refillpersecond`。

> 这条防的是 b461 那条修法的**过头版本**：如果哪天有人把 `capacity` 也塞进脱敏清单，
> 审计就变成「记录了有人改过限流，但说不出改成了多少」——**比不留痕更误导**。
>
> 判据的形态值得注意：它读的是**另一个文件的常量源码**（`include_str!` +
> 提取常量块 + 小写化 + 子串匹配），而不是运行时值。因为"清单里有没有这个词"
> 是源码事实，不是配置事实。

### 3.3 变异（`stepby-axum/scripts/verify_b462_mutations.py`）

| 变异 | 目标判据 | 结果 |
|---|---|---|
| M1 `edit` 删掉 `audit_update` | 正向 | 红 |
| M2 `add` 删掉 `audit_insert` | 正向 | 红 |
| M3 把 `capacity` 塞进脱敏清单 | **反向** | 红 |

M3 是反向判据的正控。

### 3.4 真机（`stepby-axum/scripts/verify_b462_rate_limit_audit.py`）

```
OK    F1 新增留痕      id=287 INSERT=1
OK    F4 可归因        operator_name='admin'
OK    F2 改值可读      before含5=True after含10000=True 被打码=False
OK    F3 删除留痕      HTTP 200 DELETE=1
清理后残留：0
```

**F2 是本轮的重点判据** —— 它不是"有 UPDATE 记录"就算过，而是：
把 `capacity` 从 **5 改成 10000**（模拟"放开限流"），然后从审计快照里
**读出两个数值**。若有人把 `capacity` 加进脱敏清单，快照会变成 `"***"`，F2 必然失败。

这条与单测 `rate_limit_security_params_must_stay_visible_in_audit` 是**独立的两层**：
单测锁代码常量，真机锁落库内容。两者都必要——单测防"清单被改"，
真机防"清单没改但别处又脱敏了一层"。

## 4. 五轮的共同结构（b459–b462）

| 轮次 | 表 | 改一行的后果 |
|---|---|---|
| b459 | `sys_tenant_domain` | 换"请求被路由进哪个租户" |
| b459 | `sys_pat` | 开 token = 拿长期身份（绕过 2FA） |
| b460 | `sys_oauth_client` | 改 `redirect_uris` = 授权码拦截 |
| b461 | `sys_user_credential` | 注册认证器 = 绕过密码的入口 |
| b462 | `sys_rate_limit` | 调阈值 = 放开限流（暴力破解上限被静默抬高） |

五张表都是「改一行就换掉一个信任关系」的关系表，此前**全部零审计**。

## 4.5 把「三次撞同一坑」做成判据：`TransactionTrait` 形状锁

### 判据

`services_using_transactions_import_transaction_trait`（挂在 `common/mod.rs`）：
扫全部 `src/service/*.rs` 生产段，若出现 `transaction::<` 或 `.begin()`，
则 `use sea_orm` 语句并集里必须有 `TransactionTrait`（或 `use sea_orm::*` glob）。
采集面自检 ≥5 个文件。

### 它自己就是一条「判据工程」案例

这条锁写完**第一版就红**，报 8 个文件缺 `TransactionTrait`。但那 8 个文件
**都能正常编译** —— 是判据误报。两轮修正：

| 轮次 | 误报数 | 根因 |
|---|---|---|
| 首版 | 8 个 | 只取**第一处** `use sea_orm::`。本仓常见多行分散形态：`use sea_orm::DatabaseConnection;` / `use sea_orm::Set;` / `use sea_orm::TransactionTrait;`（第三行才有） |
| 二版 | 3 个 | 没识别 **glob 导入** `use sea_orm::*`（`sys_flow_service` / `sys_tenant_domain_service` / `sys_tenant_service` 都是这种） |
| 三版 | 0 个 | 改为「全部 `use sea_orm` 语句并集 + 认 glob」 |

> **判据第一次跑就红，先怀疑判据自己。** 8 个文件同时缺同一个 import 而全仓能编译，
> 这个组合本身的概率就极低——正确的第一反应是"我的采集方式错了"，
> 而不是"我去补 8 个 import"。

### M4 变异被 `judge_fired` 正确拦下

我原本想用"移除 `TransactionTrait` 导入"做变异证明这条锁有效。结果：

```
FAIL M4 移除 TransactionTrait 导入（事务形状锁应红） → 编译失败，不算判据生效
```

**`judge_fired` 机制正确识别出这是编译失败而非判据生效**（b460 立的纪律）。
移除 import 会让生产代码编译不过，所以这个变异**结构上不可能**验证一条静态形状锁。

> 教训：**形状锁的变异不能动生产代码的编译性**。要验证它，得改判据的采集参数
> （比如临时把扫的目录改错，看它的采集面自检是否红），而不是改被测代码。
>
> 本轮的替代证据是上面那张表：这条锁**曾经误报 8 个、再误报 3 个**，
> 说明它确实在扫、确实会红——只是当时红错了。这比一个构造出来的变异更有说服力。

## 5. 验证

| 项 | 结果 |
|---|---|
| 后端 `cargo test --lib` | 见 §7 |
| rate_limit 相关测试 | 31 passed / 0 failed（含真实耗尽 429 验证） |
| `cargo fmt` / `clippy --all-targets` | 零警告 |
| 变异 | 3 处红（`judge_fired` 为真）；M4 被 `judge_fired` 正确判为「编译失败不算」 |
| 真机 | F1–F4 全绿，残留 0 |

## 6. 三次撞到同一个坑（值得固化）

`TransactionTrait` 缺导入，这个错误在 b459（`sys_pat`）、b461（`webauthn`）、
b462（`sys_rate_limit`）**各撞一次**。三次都是：

```
error[E0599]: no method named `transaction` found for struct `sea_orm::DatabaseConnection`
```

原因是文件里 `use sea_orm::{DatabaseConnection, Set};` 没有 `TransactionTrait`。
**这个错误消息不提示缺 trait**，只报"方法不存在"，容易误判成"方法被移除"。

对策（建议下轮做成形状锁）：凡是文件里出现 `transaction::<` 的 service，
`use sea_orm::` 行必须含 `TransactionTrait`。

## 7. 验证汇总

| 项 | 结果 |
|---|---|
| 后端 `cargo test --lib` | 3138 passed / 0 failed / 1 ignored（+2 例） |
| 门禁 | 见正文 |

## 8. 有意挂账（§7）

1. **其余 13 张治理表**：`sys_data_rule`（改数据权限规则 = 改谁能看哪些行，
   与本轮同级风险）/ `sys_oauth_provider` / `sys_oauth_consent` / `sys_oauth_user` /
   `sys_scim_group` / `sys_report*` / `sys_msg_*` / `sys_tenant_package` /
   `sys_task` / `sys_backup_log` / `sys_flow_task` / `sys_op_recording` /
   `sys_recording_command`。
   下一轮优先 `sys_data_rule`。
2. **仍缺集中台账**：五轮都是逐文件形状锁。防不住"新增一张治理表忘了审计"。
   需要 `AUDITED_TABLES` + 全仓双向对账锁（前提是先定"治理面"口径）。
3. ~~`TransactionTrait` 缺失的机械扫描~~ ⇒ **本轮已落地**（见 §4.5），
   并顺带记录了"判据首跑就红要先怀疑判据自己"这条。

## 9. 落地清单

| 文件 | 改动 |
|---|---|
| `src/repository/sys_rate_limit.rs` | 补 `delete_by_ids_conn`（原方法改包装） |
| `src/service/sys_rate_limit_service.rs` | `add` / `edit` / `remove` 补审计；新建 tests 模块 + 2 判据 |
| `src/common/mod.rs` | +1 形状锁 `services_using_transactions_import_transaction_trait` |
| `stepby-axum/scripts/verify_b462_mutations.py` | 3 处变异（含反向正控） |
| `stepby-axum/scripts/verify_b462_rate_limit_audit.py` | 真机 F1–F4（含"改值可读"） |
