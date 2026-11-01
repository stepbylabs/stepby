# 批一百四十六（2026-11-01）｜启动期治理的两处「读失败折叠」：套餐范围被读成「不限制」、换源父子图被读成「这一行不存在」

> 档位＝**增量轮**。只跑本批产生变化的判据 + 影响面 + 收口必跑的静态与浏览器面；全量浏览器三套件与 84 把电池整跑仍排在 **b150**（b145 N-145-G 未变）。

## 0. 一句话

b146 只做一件事：把启动期治理里**「读失败」与「业务上确实没有约束」这两种 `None` 拆开**。`ensure_tenant_role_menu_governance` 的套餐白名单读不出来时，旧代码走 `_ => targets.clone()`，把租户**白名单之外**的自助按钮全量发下去——一次列解码失败就是一次越权授权，且写进 `sys_role_menu` 之后没有撤销路径、没有归因锚点；`ensure_tenant_phase3` 的父子图读不出来时，旧代码 `continue` 剔行，而这一段是**唯一不可逆点**、入口又用"表非空即已完成"判幂等——跑一半等于永久错一半。两侧统一成"读侧不可信 ⇒ 少做/不做 + 分项计数可归因"，并把判据固化成 10 条可证伪用例。

凭证：libtest **2024 passed / 0 failed / 1 ignored**（+10 / 消失 0）、`clippy --all-targets -D warnings` / `cargo fmt --all -- --check` / `cargo build` 全 EXIT=0、受影响面 e2e（F69+F70+F73）**51 断言 / 51 通过 / 0 失败**。逐条见 §4。

---

## 1. 立项与取证

### 1.1 套餐白名单：一次列解码失败 = 一次越权授权

HEAD 口径（`src/initialize/tenant.rs`）：

```rust
let mut whitelist: HashMap<i64, Option<HashSet<i64>>> = HashMap::new();
for row in &pkg_rows {
    let Some(tid) = row.try_get::<i64>("", "tenant_id").ok() else { continue };
    let raw = row.try_get::<Option<String>>("", "menu_ids").ok().flatten();   // ← Err 与 NULL 合并
    let parsed = parse_menu_ids(&raw).map(|ids| ids.into_iter().collect());
    whitelist.insert(tid, parsed);                                            // ← None = 不限制
}
…
let allowed = match whitelist.get(&tenant_id) {
    Some(Some(set)) => targets.iter().copied().filter(|id| set.contains(id)).collect::<Vec<i64>>(),
    _ => targets.clone(),   // 「无套餐限制（或租户行缺失）」：全量补齐
};
```

这条链上有两个 `None` 被压成同一个分支：

1. `menu_ids` **读不出来**（列类型/affinity 与预期不符、驱动解码失败）⇒ `.ok().flatten()` 得 `None`；
2. `menu_ids` **为空/NULL**（`parse_menu_ids` 的既有口径：不限制功能白名单）⇒ 也得 `None`。

前者是**读侧故障**，后者是**业务语义**，而发放处只有一条 `_ => targets.clone()` 同时接走。于是一次列读取失败的结果是"这个租户不受套餐约束"，把 `TENANT_SELF_SERVICE_PERMS` 命中的全部菜单（以及 `LIST_PERMS` 之外的候选面）发给该租户的每一个管理型角色。

为什么这是**越权**而不是"少配了一点"：

- 套餐 `menu_ids` 是三层开关收敛的**第二层**（平台 `config` 能开什么 → 租户套餐能开什么 → 角色授权到谁）。跳过第二层，等于把"这个租户买了什么"从授权判定里删掉。
- 写进去的行是 `sys_role_menu` **正向授权**，没有 `revoked_by` / `revoked_at` 这类锚点；它只在启动期"补齐"里产生，事后没有任何一条日志能回答"这次多出来的 37 行是谁写的、为什么写"。
- 同一函数 ① 的收回只剔**平台专属前缀**（能力位未解锁面），不剔"越出套餐白名单"的行 ⇒ 多发的行不会被下一轮启动自愈，只会长期留在库里。

### 1.2 Phase 3 换源：读失败被折成「这一行不存在」

```rust
let Ok(id) = row.try_get::<i64>("", "dept_id") else { continue };                   // ← 剔行
if let Ok(Some(pid)) = row.try_get::<Option<i64>>("", "parent_id") { … }             // ← Err 与 NULL 同路
…
let Ok(root_dept_id) = root.try_get::<i64>("", "dept_id") else { continue };         // ← 静默少建租户
```

三处折叠指向同一个结局：**按残缺的父子图跑完一次 remap**。

- 入口的幂等判据是 `sys_tenant > 0 || 映射 > 0` ⇒ 跑完一次就再也不会重试；
- 漏掉的部门带着旧 `tenant_id` 永久留在原处（这正是"唯一不可逆点 §29.7"的含义）；
- `roots` 段 `continue` 更直接：少建一个 `sys_tenant` 行，而它对应的一整棵子树仍挂在旧 tid 下，后续按新 id 空间的所有查询都找不到这批数据。

判据不是"读失败概率低"，而是**失败的方向**：这里失败的方向是"永久半成品"，且没有任何后续路径能纠正。与 b144/b145 的 A 族同形（失败折成默认值），只是这一处的代价是**不可逆**。

### 1.3 为什么这两处必须同批修

两处都在 `initialize`，都属"读侧不可信时的默认值选择"，但**方向相反**：

| 处 | 旧默认 | 后果 | 本批方向 |
|---|---|---|---|
| 套餐白名单 | 最宽（全量补） | 越权授权落库，无撤销/归因 | 少补 + 分项计数 |
| Phase 3 换源 | 跳过坏行（继续跑） | 永久半成品，重启不修 | 中止整轮 + 点名原因 |

只修一处会留下一个更坏的口径分裂：同一次"列读不出来"，在授权面被当成"不限制"，在换源面被当成"没有这一行"。两者都是**把读侧故障翻译成业务事实**，而正确的翻译只有一种——**说它读不出来**。

---

## 2. 落法

### 2.1 三态 + 三结局（不折叠成 `Option`）

```rust
enum TenantMenuScope { Unrestricted, Limited(HashSet<i64>), Unknown }

enum ScopeGrant { Grant(Vec<i64>), SkipUnknownScope, SkipMissingTenant }

fn menus_allowed_by_scope(scope: Option<&TenantMenuScope>, targets: &[i64]) -> ScopeGrant
```

- `Unrestricted` = 业务语义（`menu_ids` 空/NULL，口径仍由 `sys_tenant_service::parse_menu_ids` 单点给出，本类型不复述）；
- `Limited(set)` = 业务语义（白名单，**可以为空集**）；
- `Unknown` = 读侧事实（`menu_ids` 列取不出来）；
- `None`（该 `tenant_id` 在 `whitelist` 里没有键）= 租户不在册 / 套餐行无法归属。

**为什么不写成 `Option<Vec<i64>>`**：空白名单（`Limited(∅)`）与读失败（`Unknown`）的**动作相同**（都不写库），**语义相反**（"这个套餐确实什么都没给" vs "这次没读通"）。折叠成 `Option` 后两者都是 `None`，日志里再也分不出来，运维看到"少补了 N 个"无法决定是去查套餐配置还是查数据库连接。㉔「不可消除的东西至少必须可归因」在这里的形态就是**给返回类型多一个变体**。

`SkipUnknownScope` 与 `SkipMissingTenant` 也刻意分开：前者要查套餐表读取（列形状、驱动、权限），后者要查孤儿角色（`sys_role.tenant_id` 指向了 `sys_tenant` 里不存在的行）。

### 2.2 五个计量，不合并成一个总数

| 计量 | 含义 | 运维动作 |
|---|---|---|
| `pkg_rows_unattributable` | 套餐查询行的 `tenant_id` 取不出 | 查 `sys_tenant.tenant_id` 列形状 |
| `pkg_scope_unknown` | `menu_ids` 取不出（行已归属） | 查 `sys_tenant_package.menu_ids` 列形状/编码 |
| `roles_skipped_unknown_scope` | 该角色所在租户的 `menu_ids` 不可读 ⇒ 未补 | 同上，按角色数放大 |
| `roles_skipped_missing_tenant` | 角色挂在不存在的租户上 ⇒ 未补 | 查孤儿 `sys_role` / 租户删除残留 |
| `roles_unidentifiable` | 角色行自身 `role_id`/`tenant_id` 取不出 | 查 `sys_role` 列形状 |

五个量同时为 0 时不打 WARN（正常幂等路径保持安静）；任一非 0 打一条 `tracing::warn!`，文案显式列出三类成因（无对应行 / 无法归属 / 不可解码），避免把"读失败"读成"你没配套餐"。

### 2.3 Phase 3：三处 `continue` 改成 `return Err`

- BFS 建图段两处（`dept_id`、`parent_id`）——**在 `db.begin()` 之前**，中止时一行都没写；
- `roots` 循环内一处（根部门 `dept_id`）——**在事务内**，`return Err` 时 `txn` 随 drop 回滚（未提交即整体作废）。

`parent_id` 为 **NULL** 的行仍是"跳过"：那是旧模型的根/孤儿行，是**值**不是故障。这条很重要——把 NULL 也当中止，正常存量库会一个租户都换不过来（把"默认安全"做成"默认不可用"）。§3 的对照组就是钉这一条。

`dept_name` / `status` 读失败仍走默认值（`租户{dept_id}` / `'0'`）：它们只影响显示名与初始状态，不影响 remap 的正确性，按实登记在 §7 N-146-C。

### 2.4 判据本身的两条反面教材

本批先写的两把形状锁**都红在判据自己身上**，而且两条红的方向相反：

- 否定面 `!SRC.contains(被禁形态)` **恒假**——`include_str!("tenant.rs")` 把测试模块里的断言文本一起读了进来，那个字面量就写在源码里；
- 肯定面 `SRC.contains(应有形态)` **恒真**——生产码退回旧写法时测试照样绿（比恒红更坏：它看起来在工作）。

同一个缺陷（采集面取了整份文件而不是生产视图）同时供给这两种相反结局。落法是复用仓库既有的 `common::prod_scan::prod_file`（在 `#[cfg(test)]` 处截断、注释行置空但保留行号），并给它配一条**采集面自证**（视图非空、确实截在测试模块之前、找得到被锁函数本体、有效行数 ≥ 800）。`prod_scan` 是 b140 起就在用的公共件（`egress_audit` / `outbound_client` / `resource_gate` 等六族形状锁同源），这里不新增第二份采集实现（㉘）。

---

## 3. 可证伪判据（10 条）

| # | 用例 | 钉住的事 | 类型 |
|---|---|---|---|
| 1 | `unrestricted_scope_grants_every_target` | 正常路径不被本批收紧误伤（全量补齐 + 保持顺序） | 纯函数 |
| 2 | `limited_scope_grants_only_the_intersection` | 白名单外的 id 一个都不落库 | 纯函数 |
| 3 | `empty_limited_scope_is_a_grant_of_nothing_not_a_skip` | **空白名单 ≠ 读失败**（动作同、语义反） | 纯函数 |
| 4 | `unknown_scope_must_not_fall_back_to_full_grant` | **立案点正面**：读失败不得全量补 | 纯函数 |
| 5 | `missing_tenant_row_is_not_conflated_with_unknown_scope` | 两种"不补"必须可区分（不得共用一个计数） | 纯函数 |
| 6 | `tenant_prod_view_cuts_at_the_test_module` | 采集面自证（视图非空/已截断/有效行 ≥ 800） | 前置 |
| 7 | `menu_ids_read_errors_are_not_flattened_into_unrestricted` | 生产视图里 `.ok().flatten()` 不得复活 | 形状锁 |
| 8 | `phase3_bfs_read_errors_abort_instead_of_dropping_rows` | 生产视图里三处 `continue` 不得复活 + 中止文案恰 3 处 + BFS 在事务前 | 形状锁 |
| 9 | `undecodable_parent_id_aborts_instead_of_remapping_a_partial_tree` | **真库**：`parent_id` 不可解码 ⇒ Err + `sys_tenant` 0 行 | DB 级 |
| 10 | `null_parent_id_is_a_value_and_still_remaps` | **对照组**：NULL 是值 ⇒ 换源照常成功、只建 1 个租户、code=`t200` | DB 级 |

第 9/10 条是本批最值钱的两条：它们不查源码文本，而是在 sqlite 临时库里真造一条"列里塞了非数字"的 `sys_dept.parent_id`，然后断言"中止且一行未写"。第 10 条同时是**过度收紧的反证**——如果谁把 NULL 也当成中止，它立刻红。

取证时踩到的一条事实（按实记）：第 10 条第一版红在 `no such column: tenant_id`——`ensure_tenant_phase3` 的 remap 段对 `sys_dept` / `sys_user` 的 `UPDATE … SET tenant_id` 是**无条件语句**（`remap_tables` 的列存在性判断只覆盖"其余承载表"）。真实库里 Phase 2 兜底已保证这两列存在，所以这是**测试库造得不够真**，不是产品缺陷；修法是按真实形态补列，产品代码未动。这一条登记为 N-146-B（极旧库缺列时它表现为启动失败 = fail-loud，是否补守卫另批决定）。

---

## 4. 轮测断面

| 门禁 | 读数 |
|---|---|
| `cargo test --lib`（全量） | **2024 passed / 0 failed / 1 ignored**，179.22s，EXIT=0（`/tmp/b146_libtest.log`）；**第二把同数**（162.17s，`/tmp/b146_libtest2.log`）⇒ "2024"这条数有两枚独立凭证。相对 b145 的 2014 **+10 / 消失 0**，构成按模块名逐条对上 = `initialize::tenant::menu_scope_tests` **8**（5 纯函数 + 1 采集面自证 + 2 形状锁）+ `initialize::tests::tenant_phase3_read_failure_tests` **2**（中止面 + 对照组） |
| `cargo clippy --all-targets -- -D warnings` | **EXIT=0**，无 error / 无 warning（日志 152 字节，只有 `Finished dev profile` 一行：`/tmp/b146_clippy.log`）。中途红过一次：新写的 doc 注释里 `- 否定面 …` 列表项后紧跟普通段落，触发 `clippy::doc_lazy_continuation` 3 处；加空行分段后转绿。这条与 b145 的 `docgate` 首跑红同族——**新写的注释也要自己先跑一遍**，它只在收口时红 |
| `cargo fmt --all -- --check` | **EXIT=0**（`/tmp/b146_fmt.log`） |
| `cargo build`（debug，含嵌入产物） | **EXIT=0** 12.62s（`/tmp/b146_be_build2.log`）。首次失败是 `拒绝访问 (os error 5)`——旧后端进程占着 `target/debug/stepby-axum.exe`；按流程先 `Stop-Process` 再构建，这是"跑批前重启后端"那条纪律的反向约束（构建也要先停） |
| 前端嵌入产物 | **重建**：入口 chunk `index-BqvZRq-p.js`，镜像 **1026** 文件、`.map` **0**（`/tmp/b146_fe_build.log`）。起因是 e2e 段首预检 `❌ 产物陈旧：… 比产物新 93.8 分钟`——上一批的前端源码已提交但未重建，`EXIT=2` 拒绝起跑。本批未改前端，重建只为让预检的判据成立（"测的是提交的那份字节"） |
| e2e（受影响面） | **51 断言 / 51 通过 / 0 失败**，EXIT=0，`/tmp/b146_e2e2.log`（10:17:22–10:19:55）；功能集合＝F69 多租户管理 + F70 配额/生命周期/停用吊销 + **F73 套餐白名单/到期三态/文件跨租户隔离**（F73 单功能 15/15）。选取依据＝改动面：本批改的正是"套餐白名单 ∩ 角色授权"这条链，F73 的前置用例里就有"租户 A 管理员角色已含越界菜单 105"，随后验证 `套餐③变更收敛` 与 `越界菜单被拒 403` 两条 —— 与本批读侧三态同一条链 |
| 后端启动日志 | 本轮窗口内 `Phase 3.5h` **没有**打印 §2.2 那条 WARN ⇒ 五个计量全 0（正常幂等路径），同时 `多租户 Phase 3.5h 租户角色菜单治理完成` INFO 仍在 ⇒ "治理确实跑了、且这一轮没有读侧故障" |
| `python scripts/dangling_audit.py` | **根仓 0 / stepby-axum 0 / stepby-vue 1**（那一枚是基线内已登记的归档提交 `b4cf85f`）⇒ `✅ 无新增不可达提交` |

两轮同数说明：本批 libtest 的全量跑过三把，读数分别是 **2022**（追加 DB 级两条之前，只有菜单侧 8 条）→ **2024** → **2024**。前两把之间只多了 `tests.rs` 的两条用例；后两把之间只改了一条 WARN 文案（补三类成因），**没有任何既有用例消失**。诚实记一句：**2022 那把没有独立日志文件**——它跑在任务流里，读数取自当次输出，落盘的只有后两把（`/tmp/b146_libtest.log` 与 `/tmp/b146_libtest2.log`）。这样记是因为"两轮同数"要用两份文件说话，而那份中间态只配当过程记录，不配当基线。

---

## 5. 影响面同步

| 改了什么事实 | 同批同步的引用面 |
|---|---|
| `HashMap<i64, Option<HashSet<i64>>>` → 三态 `TenantMenuScope` | ① 发放点改成**穷尽 match 三臂**（无 `_` 兜底，新增变体会编译失败）；② 五个计量进 WARN 字段；③ 形状锁第 7 条钉住 `.ok().flatten()` 不得复活；④ `TenantMenuScope` 从 `pub(crate)` 降为**模块私有**（全仓仅本文件使用，grep 0 处外部引用）——不给"别处顺手拿它做范围判断"留口子 |
| Phase 3 三处 `continue` → `return Err` | ① 三条错误文案各自点名列（`sys_dept.dept_id` / `sys_dept.parent_id` / 根部门行），运维据此查列形状而不是猜；② 事务内那处依赖 `txn` drop 回滚（注释写明"未提交即整体作废"）；③ 形状锁第 8 条同时钉"文案恰 3 处"与"BFS 在 `db.begin()` 之前" |
| `fresh_db` 由 `schema_equivalence_lock_tests` 私有改为 `pub(super)` | 新增的 `tenant_phase3_read_failure_tests` 复用同一份临时库构造，不复制第二份（临时库路径唯一靠进程内 `AtomicU64` 序号，复制实现就会撞路径 ⇒ 随机红）。改动只动可见性，不动实现 |
| 新增 8+2 条用例 | `TESTING.md` 的 libtest 基线行 2014 → **2024**，并写明增量构成；`current-baselines.json` 无 libtest 键（该数字的单一事实源是 `TESTING.md` + AGENTS 行，b145 §5 已定这条口径） |
| AGENTS 多租户铁律补一段 | 第 19 行末尾追加"范围读失败不得回退成「不限制」"与"唯一不可逆迁移里读失败必须中止"，各带 b146 实证一句 |

---

## 6. 悬挂提交分析（三仓，全程只读）

`python scripts/dangling_audit.py`（§4 末行）：

| 仓 | 不可达提交 | 定性 |
|---|---|---|
| 根仓 | **0** 枚 | 本批收口前无改写钩子（`git config core.hooksPath` 未设置；`.git/hooks` 仅 `*.sample`） |
| `stepby-axum` | **0** 枚 | 该仓无 lint-staged 钩子（b145 §6 已实测） |
| `stepby-vue` | **1** 枚 | 基线内已登记的归档提交 `b4cf85f`，非本批产生 |

本批**没有**做任何不可逆清理（`git gc --prune` 一律禁止，b86 N-5）；前端重建只改 `frontend-dist/`（已被 `.gitignore` 忽略，不进仓库），`dist/` 由 `sync:embedded` 的镜像语义清空重建，仓库内无新增产物文件。

---

## 7. 按实登记的待处置项

| 编号 | 事项 | 为什么本批不做 |
|---|---|---|
| **N-146-A** | **同族第三处**：`whitelist` 的 `LEFT JOIN` 把"套餐行不存在"读成 `menu_ids = NULL` = `Unrestricted`。租户 `package_id` 指向已删/不存在的套餐 ⇒ 启动治理仍会全量补。修法要同时改 `sys_tenant_service`（该处 `package.as_ref().and_then(parse_menu_ids)` 也是同一个语义），否则会出现"启动兜底严、运行时松"的层间分裂 | 这是**跨层语义决策**（"套餐行缺失"算不限制还是算配置损坏），需要服务层与启动兜底同批改 + 一条运行期用例，本批只收"同一个函数内的解码故障折叠" |
| **N-146-B** | Phase 3 remap 段对 `sys_dept` / `sys_user` 的 `UPDATE … SET tenant_id` 无列存在性判断；极旧库缺列时表现为启动失败（fail-loud，不是静默错） | 真实库由 Phase 2 兜底保证列存在；是否补 `sso_has_column` 守卫属健壮性取舍，且要一台"缺列"环境的实测才敢写，无实测不写代码（㉔） |
| **N-146-C** | `dept_name` / `status` 读失败仍走默认值（`租户{dept_id}` / `'0'`） | 只影响显示名与初始状态，不影响 remap 正确性；按 ㉔ 的要求它"可归因"（tenant_code 是确定性的 `t{dept_id}`，名字错了能从 code 反推），故不升级为中止 |
| **N-146-D** | `granted` 差集读失败仍 `.ok()` 折叠 ⇒ 该角色被当成"未授权任何菜单" ⇒ 尝试重复 INSERT ⇒ 撞 `sys_role_menu` 复合主键 `(role_id, menu_id)` ⇒ **启动失败** | 方向是显性失败（不是静默越权），且不产生脏数据；改成"带上下文上抛"会改变启动行为（一次读异常从"可能成功"变成"一定起不来"），需要单独评估，本批只登记 |
| **N-146-E** | 本批 e2e 只跑 F69/F70/F73（受影响面），未跑全量三套件与 84 把电池 | 轮次节奏（2026-10-27 明示）：每十轮一次全量，b150 执行（延续 N-145-G） |
| **N-146-F** | `pkg_rows_unattributable` 只计数、不打印具体 `tenant_id`（行本身不可归属，没有可打的键）；排查要另跑一条 `SELECT` 看列形状 | 归因粒度受限于"这一行连键都读不出来"；能做的只有计数 + 点名列，已在 WARN 文案里写明 |

---

## 8. 收口复跑（提交后对账）

**根仓无改写钩子的实测**（不是推断）：

| 探针 | 读数 |
|---|---|
| `git config core.hooksPath`（根仓） | 未设置（退出码 1，无输出） |
| `ls .git/hooks \| grep -v sample` | 空 ⇒ 只有 `*.sample` 十四枚，全部不可执行 ⇒ 无 `pre-commit` |

**提交形状**（根仓两笔 + 子仓一笔）：

| 提交 | 范围 | 断面 |
|---|---|---|
| `aab6c28`（`stepby-axum`） | `src/initialize/tenant.rs` `src/initialize/tests.rs` | **+493 / −23** |
| `64ae29a`（根仓） | `deploy/scripts/preflight-check.sh` `scripts/run-gates.py` | **+487 / −36**（同批发布预检线产出，收口时一并落库） |
| `722b230`（根仓） | `AGENTS.md` `TESTING.md` 台账 `stepby-axum`(gitlink) | **+214 / −5**（4 文件） |

**树哈希**：`git write-tree`（提交前）= `7509db27ec7decb185e10363181763f99aa35ae2`；提交后 `HEAD^{tree}` = **同值** ⇒ 钩子一字未改，"权威轮测读的字节"就是"仓库里落的字节"（㊲）。

**gitlink 前移**：

| 子仓 | 上一批收口指针 | 本批 |
|---|---|---|
| `stepby-axum` | `b88dadd`（b145） | **`aab6c28`**（b146） |
| `stepby-vue` | `c5086ca`（b145） | **未动**——⚠ 这一格的归因**是错的，b149 已按 transcript 时间戳订正**（见本节末「订正」）：那二十余个前端文件是本会话自己写的 b146 前端项，不是"另一条线" |

**提交后复跑**：

- `python scripts/dangling_audit.py` ⇒ 根仓 **0** / `stepby-axum` **0** / `stepby-vue` **1**（基线内已登记的归档提交 `b4cf85f`），`✅ 无新增不可达提交`，归档引用逐枚 `rev-list` 覆盖 `archived` 段 **84** 枚。
- 文档与门禁族 **9 把** ⇒ **PASS 9 / FAIL 0 / UNRUN 0**（5s，`/tmp/b146_gates_final.log`）：`mdtable` `headingsynth` `heading` `docnumsynth` `docnum` `linkaudit` `nclaimsynth` `nclaim` `preflightsynth`。这一把跑在**提交后的工作树**上，因此同时证明三件事：① 台账的表格/标题/引用合法；② `docnum` 的两处派生数（门禁 85 / libtest 2024）与工具现打一致；③ 新增的 `preflightsynth` 在提交后的字节上仍绿。

**并行工作线的处置（按实记录，供下一个读到这里的人对齐）**：本批有另一条线同时改 `deploy/scripts/preflight-check.sh`、`scripts/run-gates.py` 与前端十余个文件。处置三条：

1. **各自独立成提交**：`64ae29a` 只带预检脚本与门禁清单，`722b230` 只带后端收口的文档与 gitlink；两笔都不碰对方的执行面。
2. **未完成的一条不冻进仓库**：前端那条线留在工作树（`gitlink stepby-vue` 不动），避免"提交了半成品而被当成已验证"。⚠ 这条的**前提**（前端是"另一条线"）经 transcript 取证不成立，见本节末「订正」；处置动作本身（半成品不冻进仓库）仍然是对的，错在把我自己的交付当成了别人的半成品。
3. **数字必须与产生它的那一笔同批**：门禁条数 85 由 `preflightsynth` 决定，所以它与 `64ae29a` 同轮落库——只改文档会让 `docnum` 在干净检出上红（"文档说 85、HEAD 的工具还是 84"），只改工具会让文档漂。

**一处未收口的事实（不下结论、只登记）**：`stepby-vue` 工作树仍有未提交改动，因此本批**不能**声称"根仓三仓全部干净"。这一点与 b145 §8 的差别是刻意的：那一批是单线作业，这一批不是。

**订正（b149，2026-11-02）——上面那句"另一条线"的前端归因不成立**

本节原先把 `stepby-vue` 的十余个未提交前端文件（导出/下载/备份/上传配置/参数治理/用户详情等）记成"另一条线的未提交改动"，据此让 `gitlink stepby-vue` 停在 `c5086ca`。取证方法只有一条，且是可复跑的：**读会话 transcript 里 `Write`/`Edit` 工具调用的 `file_path` 与 `timestamp`**（脚本 `_scratch/b149_author_probe4.py`，逐条打印"该路径由本会话改过几次、首末时刻"）。实测结果：

- 本批 29 个 `stepby-vue` 脏文件（24 改 + 5 新）里，**每一个**都出现在本会话的 `Write`/`Edit` 记录中，首末时刻 `2026-11-01T09:59:39Z … 12:21:09Z`（＝本地 17:59 … 20:21，正是 b146 的收口窗口）；其中 `tests/e2e/endpoint-coverage-reasons.json` 一侧计数为 0，因为它是本批用 Python 脚本改的（不走 `Write`/`Edit`），不属于"另一条线"的证据。
- 反向对照（同一把尺量真·并行线的产物）：`views/tool/recording/index.vue`、`api/tool/recording.ts`、`repository/op_recording.rs`、`service/op_recording_replay.rs`、`tests/e2e/main.mjs` 在本会话的 `Write`/`Edit` 记录里**一次都不出现**（只在 `git diff` / `git log` 的输出正文里出现）⇒ 录制那条线确实是另一条线，两批（b147 `a2f8ccd`、b148 `6c64534`）由它自己落库。

所以"另一条线"这个说法对录制成立、对前端不成立。后果不是措辞问题：这批前端交付（含五把新判据 `downloadOutcome.guard` / `fileSizeGate` / `lockedKeysState` / `userViewDrawer` / `uploadConfig` 与它们的生产码改动）**悬挂了两个批次**，而 b147/b148 的台账把随之而来的条数变化（`vitest` 236/2213 → 240/2244 → 241/2253）逐笔记成"并行窗口未提交改动"——那句话按上面的取证看，记的正是我自己的未提交文件。b149 把它们全部落库，并在 §测试门禁 的 `vitest` 行按实重述归属。

**可推广的一条**（与 AGENTS ⑬/㉖"锁的输入必须实测""结论只能由改回缺陷形状的那一次执行作证"同族，只是这次的面在**归属**上）：**"这不是我写的"也是一句需要证据的断言**，而 `git status` 给不出它——未跟踪文件对两条线长得一模一样。便宜的尺是 transcript 的工具调用记录（改过几次 + 首末时刻）与 `git log -S` 的反查，二者都只读；拿"另一条线"当默认解释，代价是自己交付的东西悬着没人落库，而每一批的基线行都在替它把数字越记越远。
