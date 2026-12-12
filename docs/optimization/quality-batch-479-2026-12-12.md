# 质量批次 b479：租户面防复发判据 + 两条 b478 建议的证伪

**日期**：2026-12-12
**起点**：b478 已提交（三仓干净）。根仓 HEAD=338b8ca / axum=ac55c39 / vue=b65534a。

---

## 1. 立项依据

b478 台账声明"无挂账"，`n_claim_check` 通过。但 `.workbuddy/memory/CURRENT.md` 里留了
3 条"下一轮建议"。本轮逐条核实，**结果与建议本身不同**：

| 建议 | 核实结论 |
|---|---|
| 1. 无 `tenant_id` 表的平台专属面系统盘点 | 缺口**真实存在**，但建议的**判据形式不可行**（见 §2） |
| 2. `SsoService` 剩余的 TTL 分叉 | 已无第二处硬编码；但存在**静默退化**隐患（见 §3） |
| 3. `reserve-selection` 的 5 个页面受影响 | **原判断错误**，实测只有 1 个页面真受影响且同向（见 §4） |

> 这三条都是"建议"而非"挂账"——它们没有对应的缺陷编号，是方法论层面的待办。
> 本轮把它们全部收敛成判据或证伪，因此 b479 之后**连建议也不留**。

---

## 2. 建议 1：判据形式必须换（原方案实测不可行）

### 2.1 原方案为什么不行

建议原文：「`schema_scan` 全集 ∩ 无 `tenant_id` 者，与
`PLATFORM_ONLY_PERM_PREFIXES` ∪ `TENANT_FILTER_MATRIX` 求差；差集里的表必须显式登记」。

实测三个问题：

**① 差集几乎恒为空。** 21 张无 `tenant_id` 的表里，**20 张**已被清单里的前缀"覆盖"：

| 表 | 被哪个前缀"覆盖" | 覆盖是否成立 |
|---|---|---|
| `sys_user_role` / `sys_user_post` / `sys_user_dept` | `system:user:` | ❌ 巧合——它们不需要平台专属，是因为**只随用户表写入** |
| `sys_role_menu` / `sys_role_dept` / `sys_role_field_perm` | `system:role:` | ❌ 同上 |
| `sys_scim_group_*` | `system:scimgroup:` | ❌ 同上 |
| `sys_shared_kv` / `sys_shared_lock` / `sys_token_revocation` | （无菜单面） | ❌ 根本不该被"覆盖" |
| `sys_webhook_event` | `system:webhook:` | ✅ 真覆盖（b478 刚补） |

差集只剩 `sys_webhook_event` 一张，**而它已修** ⇒ 判据永远绿，等于没判。

**② 表名 → perms 映射没有事实源。** `sys_role_menu` 归 `system:role:` 是**人的推断**，
代码里没有任何地方声明这层关系。把推断写成求差逻辑，就是又一份需要持续维护的清单——
本仓明令禁止的形态（AGENTS ㉘）。

**③ 判据要抓的缺陷不在"表没登记"这一层。** b478 两条 P1 的共性是"写入口没门控
或 perms 未入清单"。而 `ensure_platform` 全仓只有 8 处调用，说明绝大多数平台表靠
**perms 清单**而非 handler 门控 ⇒ 该守的不变式是"门控方式必须明确"，不是"表名对得上"。

### 2.2 实际采用的形式：台账 + 三向对账

新增 `TENANT_SURFACE_LEDGER`（`common/tenant.rs`），逐表登记
`class`（三分类）+ `why` + `gate`（平台专属落法）+ `perms`：

```rust
pub struct TenantSurfaceEntry {
    pub table: &'static str,
    pub class: TenantSurface,        // PlatformOnly / SubjectScoped / Infra
    pub why: &'static str,           // 为什么归这一类（SubjectScoped/Infra 必写"租户如何触达不到"）
    pub gate: Option<TenantGate>,    // PermPrefix / ServiceGuard（PlatformOnly 必填）
    pub perms: &'static [&'static str],
}
```

**为什么 `gate` 是必需的**：本轮实测到两条互不重叠的平台专属落法，混为一谈会造出假矛盾——

- `PermPrefix`：perms 进清单 ⇒ `is_grantable_perm` 判不可授予，菜单**根本不出现**在
  租户可授权面（`sys_menu` / `sys_webhook_event` / `sys_rate_limit` / `sys_alert_rule` /
  `sys_log_archive_anchor` / `gen_table` / `gen_table_column`）
- `ServiceGuard`：perms **故意**下放，但写入口守 `ensure_platform*`
  （`sys_tenant_package`——它的 `system:tenant:` 族必须下放，否则租户看不到自己的租户信息；
  `tenant.rs:1419` 有既有判据钉住"租户管理非平台专属"）

首版台账把 `sys_tenant_package` 标成 `PermPrefix` + `system:tenant:`，判据当场红：
**`system:tenant:` 不在清单里**。这不是缺陷，是我的分类错了——加 `gate` 维度才对。

### 2.3 三条判据

| 判据 | 守什么 | 失效方向 |
|---|---|---|
| `every_table_without_tenant_id_is_classified` | 实体无 `tenant_id` 列的表必须登记；台账里的表必须**真的**没有该列 | 新表漏登记 ⇒ 租户可改全平台数据；台账说假话 ⇒ 掩盖真问题 |
| `platform_only_entries_are_wired_into_the_perm_prefix_list` | `PlatformOnly` 必须写 `gate`；`PermPrefix` 的 perms 必须在清单、`ServiceGuard` 的 perms **不得**在清单 | 登记了分类却没落实 ⇒ 假入口或越权 |
| `every_platform_only_prefix_hits_a_real_perm_literal` | 清单每个前缀必须**真能命中**至少一个 perms 字面量 | 拼写失配（驼峰 vs 全小写，b478 实证）⇒ 前缀永远不生效 |

每条都配**采集面自检**（数量下限 + 点名对象），防止"目录/形态一错就恒绿"。

### 2.4 关键结论：当前状态本来干净

21 张无 `tenant_id` 表里 **20 张原本就安全**，唯一漏的 `sys_webhook_event` 是 b478
刚修的。所以本轮**没有修任何业务缺陷**——做的是**防复发机制**。这一点必须写明，
否则会误以为 b479 又抓了一批问题。

### 2.5 逐表审查（21 张全部分类，详见独立文档）

**用户要求"逐个分析 21 张表是否合理，以及如果确实不需要的理由"**，产出
`docs/optimization/tenant-surface-21-tables-audit-2026-12-12.md`。核心结论：

**21 张全部合理，无一张应当加 `tenant_id`。**

| 分类 | 数量 | 为什么不需要 |
|---|---|---|
| `PlatformOnly` | 8 | 平台级**定义**（菜单/限流档位/事件目录/告警规则/归档锚点/代码生成/套餐），租户只能读不能改 |
| `SubjectScoped` | 9 | 纯**关联表**，两侧主体都有 `tenant_id`，写入时校验两侧同租户 |
| `Infra` | 4 | 无业务主体（共享态键值/锁/令牌撤销名单/租户迁移映射） |

**为什么关联表不加 `tenant_id`（反方论证）**——这是最值得写下的部分：

支持加的理由是"纵深防御：即使校验漏了，读侧还能过滤"。**仍然不加**：

1. 关联行的 `tenant_id` 与两侧主体可能不一致，且**没有机制保证一致**。
   不一致时读侧按哪一侧过滤？按关联行过滤会让正确关联消失，按主体过滤则该列完全冗余。
2. **冗余列必然漂移**：主体改租户时（平台代管迁移），关联行的 `tenant_id` 不会自动跟改
   ⇒ 出现"用户在新租户、关联行还在旧租户"的静默不一致，比没有更难排查。
3. **本仓已有先例代价**：`sys_tenant_migration_map` 就是为"租户 ID 变了要映射"而存在的，
   说明租户迁移是真实场景。给关联表加冗余列会让每次迁移多一批要同步的列。
4. **正确做法是"单一事实源 + 写入校验"**，而不是"冗余列 + 双写"。
   本轮把校验函数登记成可判据对象（`enforced_by`），比加一列更能防止校验被删。

### 2.6 核心产出：`enforced_by` 堵住可验证性缺口

9 张 `SubjectScoped` 表的安全性**完全依赖** 7 个不同校验函数，散在 4 个服务文件
+ `tenant.rs` + 3 个 repository 里，**没有任何一处把它们与表对应起来**：

| 表 | 校验函数 | 位置 |
|---|---|---|
| `sys_user_role` | `ensure_roles_tenant_allowed` + `role_grant_is_consistent` | `sys_user_service:1856` / `tenant.rs:554` |
| `sys_user_post` | `ensure_posts_tenant_allowed` | `sys_user_service:2005` |
| `sys_user_dept` | `ensure_depts_tenant_allowed` | `sys_user_service:1972` |
| `sys_role_menu` | `ensure_menus_exist` + 套餐白名单 | `sys_role_service:346` |
| `sys_role_dept` | `active_id_tenant_pairs` 内联 | `sys_role_service:1435` |
| `sys_role_data_rule` | `ensure_role_ids_tenant_allowed` | `data_rule_service:340` |
| `sys_role_field_perm` | `ensure_role_tenant_allowed` | `sys_role_field_perm_service:324` |
| `sys_scim_group_binding` | `grant_ends_match` + `tenant_allowed`（**双层**） | `scim_group_service:1122` |
| `sys_scim_group_member` | `validate_members_batch` | `scim_group_service:1547` |

**删掉 `ensure_posts_tenant_allowed` 在改造前不会有任何判据变红**——这就是缺口。
现在台账登记 + 判据 4 检查"名字必须对应真实存在的 `fn <name>`"。

**写入路径完整性也已逐表核查**（`SubjectScoped` 的安全性依赖"没有第二条写路径"）：
`sys_user_post` / `sys_user_dept` / `sys_role_field_perm` 的全部写入口已列出并确认
都在校验之后（SCIM 的 `delete_many` + `source like "scim:%"` 是删除，不产生绑定注入）。

### 2.7 判据开发过程中的自我证伪（有效性证据）

判据 4 `subject_scoped_tables_name_a_live_enforcement_fn` 在实现过程中**三次命中
我自己的采集面错误**：

1. 漏 `tenant.rs` ⇒ 报 `role_grant_is_consistent` 找不到
2. 漏 `repository/sys_dept.rs` ⇒ 报 `active_id_tenant_pairs` 找不到
3. 漏三个 repository ⇒ 同上

三次都是"采集面按函数名建面，但文件清单凭印象写"的典型失效。这证明判据确实在扫、
会红——比"写完一次就绿"的可信度高得多。

---

## 3. 建议 2：`SsoService` 的 TTL 注入已完整，但存在静默退化

核实结果：
- 生产构造点**只有** `state.rs:410` 一处，已调 `with_session_ttl_secs(config.jwt.effective_expire_secs())`
- `grep 86_400` 在 `sso_service.rs` 只剩**注释**，无第二处硬编码

但 builder 的语义是"漏注入时静默退化 24h"：

```rust
session_ttl_secs: 24 * 3600,   // 默认值
pub fn with_session_ttl_secs(mut self, secs: u64) -> Self {
    if secs > 0 { self.session_ttl_secs = ... }   // 0 也退化成默认
    self
}
```

这个退化在默认配置（`expire_hours = 24`）下**完全等价**，所以**任何测试都不会红**。
一旦有人把 `expire_hours` 配成 72 而新构造点忘了调 builder，会话又会在 24h 后复活——
b478 立案的缺陷原样重现，而"碰巧没坏"不体现在任何断言里。

**加形状锁** `production_state_must_inject_the_real_session_ttl`：钉住 `state.rs` 里
`SsoService::new(...)` 之后必须出现 `.with_session_ttl_secs(`，且实参来自
`config.jwt.effective_expire_secs()`（手算 `expire_hours * 3600` 会漏掉钳制）。

---

## 4. 建议 3：原判断错误（已证伪）

CURRENT.md 原写：「给 `getList` 加了 `clearSelection()`，对 **5 个**开
`reserve-selection` 的页面也生效……当前判定是逻辑推理而非实证」。

实测：

| 页面 | 开 `reserve-selection` | 真调 `useCrudTable()` |
|---|---|---|
| `monitor/online/index.vue` | ✅ | ✅ **真调** |
| `system/recycle/index.vue` | ✅ | ❌ 只 import `pageAfterEmptyResult` |
| `system/role/authUser.vue` | ✅ | ❌ 同上 |
| `system/role/selectUser.vue` | ✅ | ❌ 同上 |
| `system/user/authRole.vue` | ✅ | ❌ 手写取数 |
| `tool/gen/importTable.vue` | ✅ | ❌ 只 import 工具函数 |

**只有 1 个页面真受影响**，而它自己（`online/index.vue:284-286` 的注释）就写明
"`reserve-selection` 保留的已下线行必须清掉"，且在 `getList()` 前**主动**调
`clearSelection()` ⇒ 与 b478 的改动**同向**，甚至消除了重复。

**原判断错在哪**：用 `grep useCrudTable` 而不是 `grep 'useCrudTable\s*[<(]'`。
前者会命中 `import { pageAfterEmptyResult } from '@/composables/useCrudTable'`——
5 个页面只是借了同一个文件里的**工具函数**，没调用 composable 本体。

**这正是 AGENTS 的"采集面"纪律在人工判断上的复现**：判据（这里是 grep 模式）
写宽一格，结论就从"1 个"变成"5 个"，而两者对应的行动完全不同。

已补 3 条判据钉住 `clearSelection` 的三字段同步语义（`useCrudTable.test.ts`）：
`ids` 清空后 `single`/`multiple` 必须回到空选态（与 `handleSelectionChange([])` 逐字段一致），
否则会出现"`ids` 空了但 `multiple` 还是 false ⇒ 批量按钮永久禁用"。

---

## 5. 变异验证（本轮的判据必须可证伪）

`stepby-axum/scripts/verify_b479_tenant_surface_mutations.py`，6 条变异：

| # | 变异 | 期望命中的判据文案 |
|---|---|---|
| M1 | 台账里某表名改成未登记的 | 但未在 TENANT_SURFACE_LEDGER 登记 |
| M2 | 把有 `tenant_id` 的表登记成无 | 但它**有** tenant_id 列 |
| M3 | `PlatformOnly` 的 perms 改成清单外的 | 未进 PLATFORM_ONLY_PERM_PREFIXES |
| M4 | 清单里塞一个拼错的前缀 | 命中 0 个 perms 字面量 |
| M5 | `ServiceGuard` 改成 `PermPrefix`（两法混用） | 两种落法混用 |
| M6 | `SubjectScoped` 偷带 perms | 分类与 perms 自相矛盾 |

### 5.1 第一次跑：全部假绿，且留下残留变异

首版脚本报"6 条变异全部未触发"，日志显示 `running 0 tests`：

**根因 1（假绿）**：用了 `cargo test -- --exact <短名>`。Rust 测试全名是
`common::tenant::tests::<name>`，`--exact` 匹配不到 ⇒ **0 用例 + 退出码 0**
⇒ 脚本把"没跑"读成"绿"。这是本仓已记过的坑，我**自己又踩了一次**。

**根因 2（残留变异，更严重）**：`finally` 里写回的是内存里的 `text.encode()`，
而 M6 的 `old` 片段当轮匹配到的是**上一轮遗留的变异态**（`perms: &["system:post:"]`），
于是"还原"把变异永久留在了盘上，脚本却仍报"还原 ✅"——因为它的复核读的也是内存。

**修复**：
1. 去掉 `--exact`，改用子串过滤 + **断言 `running 0 tests` 不出现** +
   **断言 `test result: ok. 1 passed`**；
2. `finally` 改为**写回原始 `raw` 字节**，并**重新从磁盘读回逐字节比对**；
3. 四重判定：`rc != 0` **且** 编译通过 **且** 确实跑了 ≥1 例 **且** 命中它自己的文案。

> **这条教训值得单独记**：变异脚本的"还原"如果用内存副本，而变异片段本身可能
> 是上一轮的遗留态，就会把变异永久写进源码，且**自我复核也会被骗**（复核读内存）。
> 还原必须"写原始字节 + 从磁盘读回比对"。

---

## 6. 变化面测试

| 面 | 结果 |
|---|---|
| `cargo test --lib common::tenant::tests` | 29 passed（含新增 3 条） |
| `cargo test --lib production_state_must_inject_the_real_session_ttl` | 1 passed |
| `vitest run src/composables/useCrudTable.test.ts` | 99 passed（含新增 3 条） |
| 变异验证 | 见 §5（修脚本后重跑） |

---

## 7. 结论

- b478 留的 3 条建议**全部收敛**：1 条落地（换判据形式）、1 条加锁、1 条**证伪**
- 本轮**没有业务缺陷**——21 张表里 20 张原本安全，唯一漏的 b478 已修。
  做的是**防复发机制**：让"新表漏登记"在 CI 里当场可见
- 两条建议的原始判断都被推翻：建议 1 的判据形式不可行（差集恒空）、
  建议 3 的受影响页面数错 5 倍（grep 模式写宽了）
- 变异脚本自身踩到"`--exact` 短名 0 用例"与"还原写内存导致残留变异"两个坑，
  后者会让源码被永久改坏且**自我复核被骗**——已修成"写原始字节 + 读回比对"
