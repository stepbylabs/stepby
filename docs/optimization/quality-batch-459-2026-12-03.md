# b459：治理面审计空白（域名绑定与个人访问令牌零留痕）

> 日期：2026-12-03 | 三仓：`stepby-axum` | 本轮只测变化面

## 1. 立案（真机取证）

```
SELECT DISTINCT table_name FROM sys_audit_change;
→ sys_user / sys_tenant / sys_config / sys_dept / sys_notice / sys_web_hook
  / sys_post / sys_role / sys_dict_type / sys_dict_data / gen_table / sys_menu / sys_job
```

**13 张表有留痕，20 张治理表没有。** 其中两张的风险与它们的"没留痕"完全不成比例：

### ① `sys_tenant_domain` —— 登录入口的归属凭据

这张表决定「**哪个域名能把请求路由进哪个租户**」：
`resolve_tenant_id_by_domain` 被中间件直接消费，命中即按该租户身份处理。

```
add / verify / set_primary / change_status / remove   ← 5 个写方法
grep -c "audit_" sys_tenant_domain_service.rs → 0
```

后果：任何持 `system:tenant:domain:*` 的人可以把 `attacker.example.com`
绑到任意租户并获得该租户的登录入口，而**事后无法回答"谁在什么时候绑的"**。
这不是"少一条记录"——它是权限变更的**唯一归因线索**。

### ② `sys_pat` —— 长期 API 凭证

```
create（签发 token）/ rotate_ak（换发 AK/SK）/ revoke_ak / revoke_*   ← 写方法
grep -c "audit_" sys_pat_service.rs → 0
```

PAT 的 token 可直接以该用户身份调用任意接口。后果：
**被盗会话可以给自己开一枚新 PAT**（绕过密码/2FA），此后即便原会话被吊销，
新 token 仍然有效——而审计面上看不到这枚 token 是谁开的。这是一条
**完全静默的持久化提权路径**。

## 2. 根因：没有"哪些表必须留痕"的清单

`sys_audit_change_service` 只提供写入接口（`audit_insert` / `audit_update` /
`audit_delete`），**没有任何地方定义"治理面必须留痕"这条义务**。于是：

- 新增一张治理表时，"要不要审计"靠写代码的人想起来；
- 已经漏掉的那些，没有任何判据会红；
- 其结果与"这些表不需要审计"在报告里**长得一样**。

## 3. 修法（两张表、9 个写方法）

### 3.1 事务边界是这轮的核心

审计**必须与业务写同事务**。分开写时业务已提交、审计失败就产生
"有变更无留痕"——这恰是本案的成因。于是每个写方法都变成：

```
db.transaction(|txn| {
    业务写（*_conn 版本）
    audit_*（同一 txn）
})
```

**顺带发现的同族缺陷**：三处仓储方法只有"非事务版本"（`soft_delete` /
`revoke` / `insert` 内部都用 `self.base.db()`）。它们在 `transaction(|txn| ...)`
里被调用会拿到**另一个连接** ⇒ 业务写在事务外提交、审计在事务内，
回滚时业务已落库。已补 `soft_delete_conn` / `revoke_conn` / `insert_conn`
与 `find_by_id_scoped(_conn)`，并把原方法改成它们的非事务包装
（**同一段 SQL 的唯一实现**）。

### 3.2 `sys_tenant_domain`（5 处）

| 方法 | 审计动作 | 说明 |
|---|---|---|
| `add_locked`（新建） | `audit_insert` | |
| `add_locked`（复活软删行） | `audit_update` | 复活 = 重新建立起一条登录入口，同样是治理动作 |
| `verify` | `audit_update` | **只在 `affected > 0` 时写**——CAS 未命中意味着"并发者已完成迁移"，为它留痕会让审计面出现描述"无动作"的记录 |
| `set_primary` | `audit_update` | 已有 `begin()` 事务，审计追加在 `commit()` 之前 |
| `change_status` | `audit_update` | 启停 = 开关这条登录入口 |
| `remove` | `audit_delete` | |

### 3.3 `sys_pat`（4 处）

| 方法 | 审计动作 |
|---|---|
| `create_locked` | `audit_insert` |
| `revoke_with_audit`（**新抽的共用实现**） | `audit_update` |
| `rotate_ak` | `audit_update`（不给密文任何形态进审计） |
| `revoke_ak` | `audit_update` |

`revoke_mine` / `revoke_by_admin` 原先各写一份 `revoke(...)`，审计若也各写一份
必然漂移（同 `perm_cache` 立过的那类案）⇒ 收成一个 `revoke_with_audit`，
两个入口只负责算 scope。同时**先读 before 快照**——没有它，
"吊销了哪一个"就答不出来。

## 4. 判据

### 4.1 两条形状锁（后端）

| 判据 | 采集面 | 断言 |
|---|---|---|
| `every_write_method_audits_inside_its_transaction` | `sys_tenant_domain_service.rs` 的 5 个写方法 | 每个都调 `audit_*`，且调用点在 `transaction::<` / `.begin()` **之后** |
| `every_credential_write_audits_inside_its_transaction` | `sys_pat_service.rs` 的 4 个凭据写方法 | 同上 |

两条都带**采集面自检**（"扫到 0 个"与"全部合规"同形 ⇒ 断言 ≥4/≥5）。

`set_primary` 用 `self.db().begin()`（手动式）而非 `transaction(|txn|)`，
判据刻意认可两种形态——否则会把一个正确的实现判红。

### 4.2 变异验证（2 处全红 + 逐字节还原）

```
OK   M1 租户域名 remove 删掉 audit_delete → 红
     捕获: remove: 写方法没有调用 audit_*（变更无人归因）
OK   M2 PAT create_locked 删掉 audit_insert → 红
     捕获: create_locked: 凭据类写方法没有调用 audit_*（签发/轮换无人归因）
```

### 4.3 真机验证

`verify_b459_domain_audit.py`（租户域名）：

```
OK    B1 新增留痕       domain_id=553 INSERT 条数=1
OK    B2 启停留痕       HTTP 200 UPDATE 条数=1
OK    B3 删除留痕       HTTP 200 DELETE 条数=1
OK    B4 同事务         三条 operated_at=[08:29:05.393, 08:29:06.801, 08:29:07.929]
清理后残留：domain=0 audit=0
```

B4 的间隔恰好是我 `sleep(1.1)` 的节拍 ⇒ 证明是**写时立即留痕**，
不是延迟补写。

`verify_b459_pat_audit.py`（个人访问令牌）：

```
OK    C1 签发留痕       pat_id=954a87ec... INSERT=1
OK    C3 可归因         operator_name='admin'
OK    C2 吊销留痕       HTTP 200 UPDATE=1
清理后残留：0
```

C3 是这条判据的意义所在：不只要有行，还要**答得出是谁**。

## 5. 一条如实记录：本轮只修了 2/20

真机扫出 20 张治理表无审计。本轮按**风险×可归因性**只修了 2 张：

| 已修 | 理由 |
|---|---|
| `sys_tenant_domain` | 决定请求路由到哪个租户 = 登录入口归属 |
| `sys_pat` | 长期 API 凭证 = 静默持久化提权路径 |

**其余 18 张明确挂账（§6）**，因为它们的修复需要逐表判断
"哪些写方法算治理动作"（例如 `sys_task` 的进度更新显然不该留痕、
`sys_op_recording` 的步骤写入是数据面而非治理面），
一次性批量加会产生大量描述"无动作"的噪声记录——**噪声比缺失更难排障**
（这正是 `verify` 只在 `affected > 0` 时留痕的同一条理由）。

## 6. 有意挂账（§7）

1. **其余 18 张治理表的审计**：`sys_oauth_client` / `sys_oauth_provider` /
   `sys_oauth_consent` / `sys_oauth_user` / `sys_scim_group` / `sys_data_rule` /
   `sys_report` / `sys_report_board` / `sys_report_sub` / `sys_msg_channel` /
   `sys_msg_template` / `sys_rate_limit` / `sys_tenant_package` / `sys_user_credential` /
   `sys_task` / `sys_backup_log` / `sys_flow_task` / `sys_op_recording` /
   `sys_recording_command`。
   其中 `sys_oauth_client`（client_secret）与 `sys_user_credential`（passkey/2FA）
   风险最高，下一轮应优先。
   **挂账条件**：需要一份"治理动作清单"（哪些方法必须留痕、哪些是数据面），
   先定义再落代码——否则就是批量加噪声。

2. **"治理面必须留痕"没有统一判据**：本轮的两条形状锁是**逐文件**的
   （`include_str!` 本文件 + 方法名清单）。要防"新增一张治理表忘了审计"，
   需要一份集中的 `AUDITED_TABLES` 台账 + 一条扫全仓的对账锁
   （类似 `backfill_face_covers_every_recycle_table` 的双向集合比较）。
   这需要先确定"治理面"的判定口径（带 `tenant_id`？带 `status`？），
   而当前 20 张表的特征差异较大（有的纯日志、有的半治理），
   口径定错会产生大面积误报。

## 7. 顺带修（两条，都是既有判据抓到的）

### 7.1 三条 i18n 判据抓到我用了不存在的 key

本轮新写的错误文案用了 `error.pat.revoke_failed`，而 `locales/*.yml` 里没有这个 key。
`cargo test --lib` 的后端全量首次跑就红了三条：

```
common::i18n::tests::every_i18n_key_literal_resolves_in_all_locales
common::i18n::tests::every_tr_call_key_resolves_to_a_real_localized_text
integration_tests::i18n_keys::all_tr_keys_exist_in_both_locale_files
```

**这条值得记**：`crate::tr!` 在运行时对缺失 key 会**回退成 key 本身或默认文案**，
所以编译过、接口能跑、页面上看着也"有字"。只有这三条判据会红。
已补 `pat.revoke_failed`（中英两份）。

### 7.2 三处仓储方法缺事务内版本

`soft_delete` / `revoke` / `insert` 三处都只有"用 `self.base.db()`"的版本。
在 `transaction(|txn| ...)` 里调用它们会**另开连接**——这是本轮加审计时
第一个撞到的问题，也是"审计跨事务"的真实成因之一。

已补：`sys_tenant_domain::soft_delete_conn`、`sys_pat::revoke_conn` /
`insert_conn` / `find_by_id_scoped(_conn)`，原方法改为它们的非事务包装。

**这条值得作为纪律**：任何会被"业务写 + 审计留痕"共同调用的仓储方法，
都必须有 `*_conn` 版本；否则同事务只是设计意图，不是事实。

## 8. 验证汇总

| 项 | 结果 |
|---|---|
| 后端 `cargo test --lib` | 见 §9（本轮新增 2 例） |
| `cargo fmt` / `clippy --all-targets` | 零警告 |
| 变异 | 2 处全红 + 逐字节还原自证 |
| 真机（域名） | B1–B4 全绿，清理后残留 0 |
| 真机（PAT） | C1/C2/C3 全绿，清理后残留 0 |

## 9. 落地清单

| 文件 | 改动 |
|---|---|
| `src/service/sys_tenant_domain_service.rs` | 5 个写方法补审计（同事务）；+1 形状锁 |
| `src/repository/sys_tenant_domain.rs` | 补 `soft_delete_conn`（原方法改为包装） |
| `src/service/sys_pat_service.rs` | 4 个凭据写方法补审计；抽出 `revoke_with_audit` + `PatRevokeParts`；+1 形状锁 |
| `src/repository/sys_pat.rs` | 补 `insert_conn` / `revoke_conn` / `find_by_id_scoped(_conn)` |
| `stepby-axum/scripts/verify_b459_mutations.py` | 2 处变异 |
| `stepby-axum/scripts/verify_b459_domain_audit.py` | 真机 B1–B4 |
| `stepby-axum/scripts/verify_b459_pat_audit.py` | 真机 C1–C3 |
