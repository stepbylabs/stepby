# 21 张无 `tenant_id` 表的逐表审查（b479）

**审查方式**：逐表查读写路径 → 判断"是否需要 `tenant_id`" → 验证"不需要"的前提是否被代码保证。
**结论**：**21 张全部合理**，无一张应当加 `tenant_id`；但发现 1 处**可验证性缺口**（已修）。

---

## 0. 判断标准

一张表**需要** `tenant_id`，当且仅当：它承载**租户私有的业务数据**，且不同租户的同名对象必须相互隔离。

一张表**不需要** `tenant_id`，只有三种成立方式：

| 分类 | 成立的充分条件 | 失效风险 |
|---|---|---|
| `PlatformOnly` | 它是**平台级定义**（菜单/限流档位/事件目录…），租户只能读不能改 | perms 未入平台专属清单 ⇒ 租户可改全平台数据 |
| `SubjectScoped` | 它是**关联表/从表**，两侧主体都有 `tenant_id`，且**写入时校验**两侧同租户 | 校验函数被删 ⇒ 关联表可跨租户写入 |
| `Infra` | 它没有业务主体（共享态键值/锁/撤销名单） | 无（内部服务按已知键访问） |

**关键洞察**：`SubjectScoped` 的安全性**不是来自表结构**，而是来自"没有别的路径能写它 + 唯一那条路径校验了父资源"。
这句话在改造前只存在于注释里 ⇒ 删掉校验不会有任何判据变红。这是本轮修的核心缺口。

---

## 1. `PlatformOnly`（8 张）

### 1.1 `sys_menu` — 菜单定义

**为什么不需要**：菜单是**全局定义**（一套菜单按角色授权给不同租户），不是租户私有数据。
`sys_role_menu`（有角色→租户）才是隔离点。

**安全前提**：perms `system:menu:` 在平台专属清单 ⇒ 租户不可被授予该菜单。
**证据**：`PLATFORM_ONLY_PERM_PREFIXES` 含 `"system:menu:"`（b479 前已在册）。

**若不这样会怎样**：租户可改菜单的 `perms` 列为 `*:*:*`，直接命中超管短路（`is_super_admin` 判 perms 字符串）。

### 1.2 `sys_webhook_event` — WebHook 事件目录

**为什么不需要**：它是**事件类型清单**（`user.created` / `order.paid` 这类），不是订阅实例。
订阅在 `sys_web_hook`（**有** `tenant_id`），投递流水在 `sys_web_hook_log`（**有**）。

**安全前提**：perms `system:webhook:event:` / `system:webhook:test-send` 在清单。
**证据**：b478 补入（此前只有驼峰 `system:webHook:`，全小写族漏登记）。

**若不这样会怎样**：租户停用一个事件 ⇒ **所有租户**都不能再订阅该事件（b478 立案的 P1）。

### 1.3 `sys_rate_limit` — 限流档位

**为什么不需要**：档位按**路由模式**定义（`/login` 每分钟 20 次），全平台共用一套策略。
租户不该有自己的限流档位——那等于让租户关掉自己的防爆破。

**安全前提**：perms `system:rateLimit:` 在清单。
**证据**：`PLATFORM_ONLY_PERM_PREFIXES` 含 `"system:rateLimit:"`。

### 1.4 `sys_alert_rule` — 告警规则

**为什么不需要**：规则按**全局指标**评估（cpu / mem / disk / 全局登录失败次数），
这些指标本身就不是租户维度的（见 `PLATFORM_ONLY_PERM_PREFIXES` 的注释：
"指标面为 cpu/mem/disk/全局登录失败（非租户维度）⇒ 真要下放须先做租户级指标采集"）。

**安全前提**：perms `monitor:alert:` 在清单 + 通知渠道/模板按租户校验（`resolve_send_targets` 内 `tenant_allowed`）。
**证据**：`sys_alert_service.rs:466` 有双重校验。

### 1.5 `sys_log_archive_anchor` — 日志归档锚点

**为什么不需要**：它是全平台日志链的**连续性凭证**（`last_chain_hash` / `first_oper_id` / `last_oper_id`），
日志链本身是全局单链（跨租户按 `oper_id` 递增）。给它加 `tenant_id` 会把单链切成多条，
链校验语义直接失效。

**安全前提**：perms `monitor:operlogArchive:` 在清单。
**证据**：`PLATFORM_ONLY_PERM_PREFIXES` 含 `"monitor:operlogArchive:"`。

### 1.6–1.7 `gen_table` / `gen_table_column` — 代码生成表定义

**为什么不需要**：代码生成是**开发期工具**，表定义描述的是数据库结构本身（全局唯一）。
注意：生成的**业务表**若含 `tenant_id` 列，`gen_table_service.rs:1642` 会做多租户感知
（读改删按 `tenant_scope` 收敛）——那是**被生成的表**的事，不是 `gen_table` 自己的事。

**安全前提**：perms `tool:gen:` 在清单。
**证据**：`PLATFORM_ONLY_PERM_PREFIXES` 含 `"tool:gen:"`。

### 1.8 `sys_tenant_package` — 租户套餐

**为什么不需要**：套餐是**平台供给侧**的定义（"标准版含 50 账号 / 企业版含 500"），
租户是被分配方，不是定义方。给它加 `tenant_id` 会变成"每个租户定义自己的套餐"——语义相反。

**安全前提**：`ServiceGuard`（不是 perms 清单！）
**证据**：写入口 `add_package` / `edit_package` 守 `ensure_platform_operator`（`sys_tenant_service.rs:928`）。
**为什么不能走 perms 清单**：它的 perms 族 `system:tenant:` **必须**下放给租户
（租户要看自己的租户信息、改自己的域名），`tenant.rs:1419` 有既有判据钉住
`!is_platform_only_perm("system:tenant:list")`。整族进清单会把功能砍掉。

> 这是本轮发现的**分类陷阱**：`sys_tenant_package` 看起来像 `PermPrefix`（有 perms 族），
> 实际是 `ServiceGuard`。首版台账标错，判据当场红并指出 `system:tenant:` 不在清单。

---

## 2. `SubjectScoped`（9 张）

这 9 张都是**关联表**：两侧主体各有 `tenant_id`，关联行本身不需要。
安全性来自**写入时校验父资源**——本轮逐张确认了校验函数，并把它登记进台账。

| 表 | 校验函数 | 位置 | 校验什么 |
|---|---|---|---|
| `sys_user_role` | `ensure_roles_tenant_allowed` + `role_grant_is_consistent` | `sys_user_service:1856` / `tenant.rs:554` | 角色属于本租户；且"这次改写能不能替别的租户落授权" |
| `sys_user_post` | `ensure_posts_tenant_allowed` | `sys_user_service:2005` | 岗位属于本租户 |
| `sys_user_dept` | `ensure_depts_tenant_allowed` | `sys_user_service:1972` | 部门属于本租户 |
| `sys_role_menu` | `ensure_menus_exist` + 套餐白名单 | `sys_role_service:346` | 菜单存在且可授予（菜单本身全局，无需租户校验） |
| `sys_role_dept` | `active_id_tenant_pairs` 内联 | `sys_role_service:1435` | 部门属于本租户（b188/b340） |
| `sys_role_data_rule` | `ensure_role_ids_tenant_allowed` | `data_rule_service:340` | 角色属于本租户（b188） |
| `sys_role_field_perm` | `ensure_role_tenant_allowed` | `sys_role_field_perm_service:324` | 角色属于本租户 |
| `sys_scim_group_binding` | `grant_ends_match` + `tenant_allowed` | `scim_group_service:1122` | **双层**：角色属于操作者租户 **且** 角色与本组同租户 |
| `sys_scim_group_member` | `validate_members_batch` | `scim_group_service:1547` | 成员属于本组租户 |

### 2.1 写入路径完整性核查

**为什么必须查这个**：`SubjectScoped` 的安全性依赖"没有别的路径能写它"。
若存在第二个写入口且它不校验，整张表就漏了。

| 表 | 写入点 | 是否都在校验之后 |
|---|---|---|
| `sys_user_post` | `repository:64/72/91`（delete）+ `:104`（insert_many）+ `user_private_data:147`（GDPR 删除） | ✅ 前四个经 `edit_user`（已校验）；GDPR 删除是按 user_id 精确删，无绑定注入风险 |
| `sys_user_dept` | `repository:77/90/102`（delete）+ `:115`（insert_many）+ `:166`（`set_admin_depts` 的 insert）+ `:169`（update）+ `scim_group_service:1371`（SCIM 删） | ✅ `set_admin_depts` 由 `edit_user` 调用；SCIM 那条是 `delete_many` + `source like "scim:%"`（删除不产生绑定） |
| `sys_role_field_perm` | `repository:86/146`（delete）+ `:166`（insert，三方言 ON CONFLICT） | ✅ 唯一调用方 `sys_role_field_perm_service`，已有 `ensure_role_tenant_allowed` |

**结论**：无遗漏写入口。

### 2.2 为什么这几张表不加 `tenant_id`（反方论证）

支持加的理由：加了就能"纵深防御"——即使校验漏了，读侧还能按租户过滤。

**为什么仍然不加**：

1. **关联表的 `tenant_id` 与两侧主体可能不一致**，且没有机制保证一致。
   一旦不一致，读侧按哪一侧过滤？按关联行的 `tenant_id` 过滤会让"正确的关联"消失，
   按主体过滤则关联行的 `tenant_id` 完全冗余。
2. **冗余列必然漂移**：主体改租户（平台代管迁移）时，关联行的 `tenant_id` 不会自动跟着改
   ⇒ 出现"用户在新租户、关联行还在旧租户"的静默不一致，比没有更难排查。
3. **本仓已有先例代价**：`sys_tenant_migration_map` 就是为"租户 ID 变了要映射"而存在的，
   说明租户迁移是真实场景。给关联表加 `tenant_id` 会让每次迁移多一批要同步的冗余列。
4. **正确的做法是"单一事实源 + 写入校验"**，而不是"冗余列 + 双写"。
   本轮把校验函数登记成可判据对象（`enforced_by`），比加一列更能防止校验被删。

---

## 3. `Infra`（4 张）

### 3.1 `sys_shared_kv` — 共享态键值

**为什么不需要**：存 token 黑名单 / 验证码 / 幂等键。键本身**已经是全局唯一的**
（`login_fail:admin` / `pwd_ver:5`），加 `tenant_id` 没有意义——同一把钥匙不该有两个租户副本。

**访问方式**：`shared_store/local_store.rs` 的 raw SQL（50 处），不走实体。
**为什么 raw**：共享态是"与业务同库但语义独立"的一层，用实体会把它和业务表混在一个 ORM 面里。

### 3.2 `sys_shared_lock` — 共享态分布式锁

**为什么不需要**：锁键全局唯一（`rbac_bind` / `replay_start`），跨租户共享是**设计意图**
（两个租户不能同时改 RBAC 关联）。

### 3.3 `sys_token_revocation` — 令牌撤销名单

**为什么不需要**：`token_hash` 全局唯一，令牌本身就是全局标识。

### 3.4 `sys_tenant_migration_map` — 租户迁移映射

**为什么不需要**：它**就是**租户维度的映射表（`old_tid → new_tenant_id`）。
它的"主键"是 `old_tid`，加 `tenant_id` 会变成"某租户的迁移映射表"，语义自指且无意义。

---

## 4. 本轮发现的缺口与修复

### 4.1 可验证性缺口（已修）

**问题**：9 张 `SubjectScoped` 表的安全性完全依赖 7 个不同的校验函数，
分散在 4 个服务文件 + `tenant.rs` + 3 个 repository 里，
**没有任何一处把它们与表对应起来**。删掉 `ensure_posts_tenant_allowed` 不会有判据变红。

**修复**：
1. 台账新增 `enforced_by: &[&str]` 字段，逐表登记校验函数名；
2. 新判据 `subject_scoped_tables_name_a_live_enforcement_fn`：
   - 每个 `SubjectScoped` 必须有 `enforced_by`（不能只写"只随主体表写入"这句无法证伪的话）
   - 登记的名字必须在采集面里以 `fn <name>` 形态出现
   - 其余分类**不得**登记

**判据的开发过程本身就是证据**：它在实现过程中三次命中我自己的采集面错误
（漏 `tenant.rs`、漏 `sys_dept.rs`、漏三个 repository），说明它确实在扫、会红。

### 4.2 `sys_tenant_package` 的分类陷阱（已修）

首版台账把它标成 `PermPrefix` + `perms: &["system:tenant:"]`，判据当场红：
`system:tenant:` 不在平台专属清单。**这不是缺陷，是我的分类错了**——
它的 perms 族必须下放给租户（否则租户看不到自己的租户信息）。

修复：新增 `TenantGate` 枚举区分两种落法（`PermPrefix` / `ServiceGuard`），
并把"`ServiceGuard` 的 perms **不得**在清单里"写成反向判据。

---

## 5. 优化增强方案（已落地）

### 5.1 三条判据（见 §4.1 + 台账双向对账）

| 判据 | 守什么 |
|---|---|
| `every_table_without_tenant_id_is_classified` | 实体无 `tenant_id` 的表必须登记；台账里的表必须**真的**没有该列 |
| `platform_only_entries_are_wired_into_the_perm_prefix_list` | `PlatformOnly` 必须写 `gate`；两种落法的 perms 必须各自符合 |
| `every_platform_only_prefix_hits_a_real_perm_literal` | 清单每个前缀必须**真能命中**至少一个 perms 字面量 |
| `subject_scoped_tables_name_a_live_enforcement_fn` | `SubjectScoped` 的校验函数必须真实存在 |

### 5.2 对其他位置的影响（已核查）

| 影响面 | 结论 |
|---|---|
| `TenantSurfaceEntry` / `TenantSurface` / `TenantGate` 的外部引用 | **0 处**（仅 `tenant.rs` 内部使用） |
| 台账是否被生产代码读取 | **否**（与 `AUDIT_TABLES` 同惯例：判据对象放生产段但只被测试使用） |
| 新增 `include_str!` 是否影响编译期 | 8 份文件静态内嵌，编译期固定；缺文件直接编译失败（这是**期望行为**） |
| 二进制体积 | 台账约 6KB 静态数据，与 `AUDIT_TABLES` 同量级，可接受 |
| 运行时行为 | **零变化**——没有改任何业务逻辑，只加了台账与测试 |

### 5.3 未做但值得记的（下一轮候选）

1. **`Tier2` 侧的同类缺口**：有 `tenant_id` 但集合读未接过滤的表，目前只靠
   `TENANT_FILTER_MATRIX` + 文档对账，**缺"新增带 `tenant_id` 的表必须进矩阵"的强制判据**
   （与本轮第 1 条完全同构）。
2. **`ensure_platform` 只有 8 处调用**，说明平台门控主要靠 perms 清单。
   哪些"应当"用 `ServiceGuard` 而未用的，可系统性盘一遍。
