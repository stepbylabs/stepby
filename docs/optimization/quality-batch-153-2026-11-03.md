# 批次一百五十三（b153）· 增量轮 · 2026-11-03

> **档位：增量轮。** 本批收掉 b152 按实登记的三条遗留项（N-152-C / N-152-D / N-152-E），
> 只跑「产生变化的判据 + 影响面 + 收口必跑的静态与数据面」；全量轮排在 b160。
> 不跑的部分在权威读数一节逐条写出**为什么不受本批影响**，而不是"上次是绿的"。

## 0 本轮的立项问法

b152 留下的三条按实登记项有一个共同形状：**判据存的是聚合，事实却是逐页/逐调用点的**，
于是"变了"看得见、"变了什么"说不出；而"说不出"的下一步动作往往就是把事实签成与判据一致。

- **N-152-C**：一条租户归属判据散在 16 个被调方里，其中 5 个真喂给数据权限。
  只修一处（flow）就是「修一处不是修一类」的再一次复发（本条 65 的原文就是这么写的）。
- **N-152-D**：动作清单报"这个动作没有 UI 点击证据"，而缺的通道是 `setInputFiles`——
  文件选择型交互在真浏览器里本来就不靠点按钮留下证据。
- **N-152-E**：`totalBacklog` 只许降、容差 2，但基线里没有逐页集合 ⇒ 聚合降了说不出是哪几页，
  聚合升了也说不出是哪几页变坏（正是 ㉙"一次性取证没有可复跑标识集合"在判据自身的复发）。

三条的正确动作都是**加闸而不是改数**：把判据的采集面换成由事实派生的集合，让下一批想漂
必须先红一条。

## 1 后端：脏 `sys_user_role` 关联的租户归属收窄（收 N-152-C）

### 1.1 可脏面与后果

`sys_user_role` 是**无 `tenant_id` 列**的关联表 ⇒ 它的一致性不能由自己作证，只能由
**两端各自的租户列比出来**：`sys_user.tenant_id == sys_role.tenant_id`。
正常写入路径不会产生跨租行，但手工改库 / 外部同步 / 历史迁移残缺都能造出一行。
一行脏关联的后果分三档，方向各不相同：

| 面 | 脏关联的实际效果 | 为什么不能只"少补" |
|---|---|---|
| 数据权限档位 | `min_data_scope(&roles)` 取到**他人租户**角色的档位 ⇒ 本租可见范围被放宽 | 放宽即越权，必须剔除该角色行 |
| 菜单与 perms | 他租角色的菜单授权被下发给本租用户 | 同上，剔除 |
| 审批人解析 | 他租用户被选为审批人 ⇒ 单据永久卡死（他租看不见本租待办，提交方却收到 200） | 这一档"剔除"会静默少人，全员皆脏时必须**响亮拒绝** |

所以判据本体只有一个，结局方向按面分：读侧一律剔除，审批人面在结果为空时回 400。

### 1.2 判据单一事实源

`stepby-axum/src/common/tenant.rs`：

```rust
pub fn grant_ends_match(left_tid: i64, right_tid: i64) -> bool { left_tid == right_tid }
pub fn role_grant_is_consistent(user_tid: i64, role_tid: i64) -> bool { grant_ends_match(user_tid, role_tid) }
```

具名包装只给「用户 ↔ 角色」这一对（名字即语义），底层只有一个实现。两条关键锁：

- `role_grant_consistency_is_stricter_than_operator_permission`：
  **`tenant_allowed(0, 7)` 为真而 `role_grant_is_consistent(0, 7)` 为假**。这一条是本项的承重墙——
  平台操作者（`tid=0`）对任意租户恒放行，所以**任何一处把守卫写成 `tenant_allowed` 都挡不住脏关联**。
  写侧的 SCIM 绑定检查因此刻意放在 `tenant_allowed` **之外**作为第二条腿。
- `the_named_wrapper_and_the_base_judge_agree_on_every_pair`：逐格对账，防"具名包装偷偷不等于底层判据"。
- `the_two_predicates_differ_exactly_on_the_platform_side`：两个谓词的差异**恰好只在平台侧**，
  否则就是有人把语义漂成了另一回事。

### 1.3 三条读侧

| 读侧 | 位置 | 落法 |
|---|---|---|
| ① 角色档位 | `src/repository/sys_role.rs` `find_by_user_id` | 先**只投影** `tenant_id` 取用户自己的归属，再 `.filter(\|r\| role_grant_is_consistent(user_tid, r.tenant_id))`；用户行读失败一律 `?` 上抛，读不到用户 ⇒ 空集合（fail-closed，不回退成"不限制"） |
| ② 菜单与 perms | `src/repository/sys_menu.rs`（SQLite / PG 两支 SQL） | DB 侧镜像谓词 `AND r.tenant_id = su.tenant_id` |
| ③ 审批人成员 | `src/service/sys_flow_service.rs` `ApproverPolicy::Role` | 投影补 `sys_user::Column::TenantId`，过滤补 `grant_ends_match(role.tenant_id, *user_tid)` |

②刻意留在 SQL 里而不是改调 ①：`getRouters` 是热路径，单次 `INNER JOIN` 与"先取角色再逐个匹配"
是两个成本量级（代码注释写明）。因此这份判据**必然有两份实现**，漂移由两条锁同时兜：
`sys_menu_sql_carries_the_tenant_predicate`（形状锁，含 `branches >= 2` 的输入自证——
只扫到一支就说明采集面坏了）与 §1.5 的集成用例（行为锁，真造脏关联断言两侧同时失效）。

### 1.4 写侧四个入口，结局分两型：收敛 / 响亮拒绝

**先记一条被证伪的设计**：本项最初落的是"不一致就整批 400"（`ensure_roles_match_user_tenant`）。
权威轮 main **F69 三条红**把它证伪了——运行库里只有 `tenant_id=0` 的角色，
"平台管理员给租户用户授普通角色"这条**既有能力**因此结构上永远走不通。
项目定位禁止"收益低就把功能砍掉"（项目定位一节），一刀切拒绝正是砍掉。
按根改成了**收敛**，拒绝只保留在"换了它就不是用户要操作的那个东西"的入口上。

| 写侧入口 | 位置 | 结局 | 为什么是这个结局 |
|---|---|---|---|
| 用户新增 / 编辑 / 分配角色 | `src/service/sys_user_service.rs` `converge_roles_to_user_tenant`（3 个调用点） | **收敛**：跨租槽位换成本租户普通角色；角色不存在 ⇒ 400 `role_grant_target_missing`；解析不到本租普通角色 ⇒ 400 `role_grant_no_tenant_default` | 操作对象是**用户的授权面**，收窄到本租档位正是该入口想要的结果；且下一次保存顺带修好存量脏关联（收窄是安全方向） |
| 角色授权目标用户 | `src/service/sys_role_service.rs` | **响亮拒绝** 400 `error.user.role_tenant_mismatch` | 操作对象**就是那个角色**，换成另一个角色等于替用户改掉他要操作的东西 |
| SCIM 组成员解析 | `src/service/scim_group_service.rs` `parse_member_ids` / `validate_member` | 剔除并点名 | 组的面 = 成员集合，剔除即收窄，语义无损 |
| SCIM 角色/部门绑定 | 同文件 `MAPPING_ROLE` / `MAPPING_DEPT` 两处 | `grant_ends_match(m.tenant_id, role.tenant_id)` 放在 `tenant_allowed` **之后**作为第二条腿 | `tenant_allowed(0, x)` 恒真 ⇒ 只用它挡不住平台侧造脏关联（§1.2 那条承重墙） |

两类缺口**分别点名**——"角色不存在"要查入参，"解析不到本租普通角色"要查租户配置与角色创建，
方向完全相反；折叠成一句话就让人去查错的地方（AGENTS ⑨）。
新增文案键 `error.user.role_grant_no_tenant_default`（zh/en 同时落，键集对等由 `i18n.test.ts` 钉）。

**留痕来源不能复用错**：收敛复用了 OAuth 自动建号那条解析路径
（`resolve_default_role_for_tenant`，定案同源：「绝不回退平台角色以免跨租户引用」），
但直接把 OAuth 的解析器拿来会把人工创建的角色的 `create_by` 写成 `oauth:auto-register`、
remark 写成"OAuth 自动建号"——**注释与事实相反的数据版**。
故新增 `DefaultRoleOrigin { OauthAutoRegister, UserGrant }`，
`actor()` / `remark()` / `label()` 三处由它给，日志的 `origin=` 字段同样取自它而不是硬编码文本。

`COMMON_ROLE_ID` 由 `governance::COMMON_ROLE_ID` 单一来源消费，本地那份 `const = 2` 已删。

### 1.4b 判据本体做成了纯函数（为什么不是 if-else 散在 service 里）

`src/common/tenant.rs` 新增 `GrantSlot { Keep(i64), ConvergeToTenantDefault }` +
`RoleGrantPlan { slots, missing, converged }` + `plan_role_grant(user_tid, role_ids, known)` +
`apply_grant_plan(plan, tenant_default_role_id)`：

- **槽位保序**：`slots` 与入参一一对应，所以"哪些是合法授权"这件事不会被去重/排序洗掉；
  `converged` 记的是**原始**角色 id（不是收敛后的），日志才能回答"把什么换掉了"。
- **`missing` 与 `converged` 分家**：两者都要拒绝/都要留痕，但动作相反，混在一个集合里就只剩一句话可说。
- **`is_noop()` 单独成判据**：合法授权不得白跑一次角色解析——盘上变异 C 证明这条短路同时承重两件事
  （见 §1.8：摘掉它，租户不存在的合法授权直接 400）。
- 纯函数才能逐格断言：`plan_role_grant_covers_every_direction` 六个方向（含**平台用户 + 租户角色**
  这一支反方向）各一条，`missing` 那一支要求 `slots` 为空（防"半批计划半批拒"）。


### 1.5 判据与集成用例

- 单测（`src/common/tenant.rs`）：上述三把语义锁 + 规划器三把
  （`plan_role_grant_covers_every_direction` 六向逐格 / `plan_role_grant_keeps_slot_order_and_separates_missing`
  含"半批计划半批拒必须不存在" / `apply_grant_plan_fills_converged_slots_and_dedupes` 含全 `Keep` 对照组）
  + `every_rust_side_consumer_stays_wired_to_the_grant_predicate`
  （接线表按**文件 + 锚点 + 至少几处**逐条计数，锚点走 `prod_scan::squeezed_prod_view`）
  + `grant_predicate_lock_is_falsifiable_on_both_sides`（可证伪正控）。
- **锚点形状有两条方向相反的约束**，都承重，都写进了判据注释与自检：
  ① 不得写完整的 `self.名字(`——`cargo fmt` 把长调用折成 `self` 换行 `.名字(`，
     按完整字面量匹配就**因为排版而失配**（b140(e) 那把"格式无关"的尺在锚点侧的断面）；
  ② 不得写裸的 `名字(`——函数**定义**那一行自己就把计数顶住，删掉一个调用点照常绿。
     带前导点的末段形状同时满足两条。自检里 ⑤b 用"只有定义、零调用点"钉住②，
     ⑤c 用一份**换行后的真实形状**同时钉住两面：折叠视图满足点分锚点、**不满足**完整字面量。
- 集成（`src/integration_tests/data_scope_tenant.rs`）
  `it_cross_tenant_role_grant_is_inert_on_both_read_sides`：脏关联在 ①②两条读侧都失效，
  并配三侧对照——同租宽角色确实放宽档位、他租角色在**自己租户内**确实下发菜单、平台同租仍是 `*:*:*`。
  没有对照组，"永远剔除"也能满足"脏关联不生效"。
- 集成（`src/integration_tests/flow_approver_tenant.rs` ⑤）
  `it_dirty_member_from_another_tenant_is_not_an_approver`：脏成员被排除（`got == vec![9422]`）、
  全员皆脏必须 `expect_err` 且文案含「审批角色下无可用用户」、补一名同租成员后必须 `vec![9424]`。
- 集成（`src/integration_tests/tenant_binding_guard.rs` ⑨⑩⑪，写侧结局三型各一条 + 对照组）：
  ⑨ 平台操作者把**平台角色**授给租户用户 ⇒ 必须**放行**且落库的是该租户自己的普通角色
  （`role_key = {code}_common`、`role.tenant_id == 用户租户`、`create_by == "user:grant"` 三个方向同时判）；
  ⑩ 同租角色 ⇒ 原样落库且**不凭空建角色**（钉 `is_noop` 短路）；
  ⑪ 批内角色不存在 ⇒ 400 且**整批零落库**（b127/b130 的原子语义，与"收敛"两类结局不得折叠）。

### 1.6 顺手收掉的一处两份实现

`src/common/session_owner.rs` 的本地 `squeezed()` 改为委托
`src/common/prod_scan.rs` 新增的 `squeezed_prod_view`（掩码注释 + 折叠空白）。
同一件事写两份必然漂（㉘），而这一份漂移的后果是"`cargo fmt` 一折行就把接线锚点判瞎"。

### 1.7 先量后写：存量影响面

运行库 `stepby-axum/data/stepby.db` 实测 `sys_user_role` **仅 2 行**，跨租脏行 **0**、孤儿行 **0**
⇒ 收窄对存量部署**零行为变化**。这一条必须在动写侧之前量，否则"按根修"会退化成"按根改数据"。

### 1.8 盘上变异（九支，逐支只红自己该红的）

按 RUN-RECIPE 的口径落在**被真正执行的那份文件**上，还原用 `cp` + `diff -q` 逐字节校验 + `touch` 到当下
（Rust 侧与前端产物侧方向相反）。每支的 `rc` 与非绿用例逐名取自各自日志（`/tmp/b153_mut*.log`）。

| 支 | 改回的缺陷形状 | 红在哪里 | 结论 |
|---|---|---|---|
| A | 写侧退回"不一致就 400"（本批改掉的那个形状） | ⑨ 一条（其余 10 条绿） | 收敛这条腿单独承重"能力不被砍掉" |
| B | 入口**只校验不改写**（`Ok(ids)` 顶掉 `apply_grant_plan`） | ⑨ 的 `assert_ne!(landed, ROLE_PLATFORM)` + 接线锁点名「tenant::apply_grant_plan(」实际 0 处 | 闸是摆设这件事有两把锁各自抓到 |
| C | 摘掉 `is_noop` 短路 | ⑩ `created 1 != 0`，**另外**既有的"同租授权放行"用例当场 400「没有可用的本租普通角色」 | 这条短路的代价比预想大：摘掉后合法授权被"角色解析可用性"绑死 |
| D | 接线锚点写成完整字面量 `self.名字(` | 接线锁红（生产码一字未改）：「实际 2 处 / 至少 3 处」 | 排版失配是真的，约束①由盘上作证而非推理 |
| E | 锚点退回裸名 `名字(` **且**删掉一个调用点 | 接线锁**照常绿**（2 调用 + 1 定义 = 3 ≥ 3），只有 ⑨ 与 ⑪ 两条行为用例红 | 约束②由这一支作证：裸名锚点结构上抓不到"少一处接线" |
| E 对照 | 同一个缺陷，只把锚点换回点分形状 | 接线锁红「实际 2 处 / 至少 3 处」 | 两支互为对照，差的只有锚点 |
| F | 读侧①的 `filter(role_grant_is_consistent(..))` 摘掉 | 接线锁点名 sys_role.rs 0 处 + 档位断言红（脏关联把可见范围从 2 人放宽到 4 人） | 档位侧独立承重 |
| G1 | SQL **通用支**（`$1`，集成测试实际走的那一支）少谓词 | 形状锁点名**支号 [2]** + 集成用例红在 `perms` 那一行（档位那一行照常绿） | 两条读侧互不顶班；支号粒度对得上 |
| G2 | SQL **MySQL 支**（`?`）少谓词 | **只有形状锁红**（点名支号 [1]），集成用例全绿 | 这一支 SQLite 跑不到 ⇒ 形状锁是它唯一的载体，两条锁缺一不可 |
| H | 审批人判据写成 `grant_ends_match(role.tenant_id, role.tenant_id)`（自比恒真） | 只有行为用例红（`got [9422, 9423]`），接线锁**照常绿** | 接线锁只判"有没有接"，**不判"接得对不对"**——语义只能由集成用例承重 |

H 这一支是本节最贵的一条：**锚点在场而语义错位**是形状判据的结构性盲区，
把它记在这里是为了下一批不要把"接线锁绿"读成"判据接对了"。

## 2 前端：文件选择型动作的真实点击判据（收 N-152-D）

### 2.1 缺的是通道，不是豁免

`action-inventory` 的"点击证据"由**反查 e2e 套件是否真点过这个动作名**得出。
b152 报 `/tool/recording` 的「导入脚本」未覆盖，根因有两层，缺一都不成立：

1. 套件里根本没有点那个按钮的用例（F158/F159 走的是 `POST /tool/recording/import` 的 API 面）；
2. 采集用的 `INTERACTION_RE` 不认 `setInputFiles` —— 而文件选择型交互在真浏览器里的
   **用户动作就是往 `input[type=file]` 落一个文件**，点按钮只是打开系统选择器，
   Playwright 里它不产生任何可断言的落地事实。

所以修法必须是**两条一起**：补真点按钮 + 把 `setInputFiles` 承认成一条点击通道。
给 `action-inventory` 加豁免（65(c)：给不可能的形状编理由）与把基线改写成 99.8%
（㉗：把一次数据态签成更松的承诺）都是错的方向。

### 2.2 落地的判据

- `stepby-vue/tests/e2e/main.mjs` **F158 ⑮⑯**：真点「导入脚本」→ 对话框出现 →
  `setInputFiles` 内存 buffer → **textarea 回显**证明组件真的读到了文件内容 →
  `waitForResponse(/tool/recording/import)` 拿 200 与新 id → 列表回显该录制且**来源列＝「脚本导入」**。
  ⑯ 这一跳是"写进库里看不见"的反面：导入成功但界面不认，用户只能重复导入。
- 同文件 **F140 ⑤⑥⑦**（同类第二条，看板页）：编辑模式开关必须点 `.el-switch` **外层**
  而不是挂 `role=switch` 的隐藏 input（点了不落地）；以「保存看板」按钮的可见性作
  **点击前后实测对照**（不硬编码终态，前言 ③）；添加卡片 → 取数请求 200 →
  再真点「刷新数据」并确认**又发一次**请求。
- 通道侧：`INTERACTION_RE` 增 `setInputFiles`，并配**两条自检**——
  必须带接收者的调用形状（`.setInputFiles(`）才算点过；只出现同名标识符（`const setInputFiles = "..."`）
  **必须不算**。方向与既有 `fill` / `selectOption` 一致。

## 3 判据：动作清单基线的逐页补测队列集合（收 N-152-E）

### 3.1 换尺

`stepby-vue/tests/e2e/action-inventory.mjs` 的口径戳 `page-scope-v4` → **`backlog-face-v5`**，
基线 `perRoute` 每条新增 `bl`（该页**补测队列成员**的名字集合，排序后落盘、**保留重复**）。
保留重复不是疏漏：它是 `Σ perRoute.bl === totalBacklog` 这条守恒正控的输入（㉗的分母来自承诺）。

### 3.2 `backlogSurface` 的三条方向

新纯函数 `backlogSurface(base, curMap)`，三个方向**刻意不对称**：

| 变化 | 判定 | 理由 |
|---|---|---|
| 工具栏侧**新增**补测成员 | **判红** | 待办变多是真退步 |
| 行内侧**新增**成员 | 只登记，文案带「行=N」 | 行内动作只在有数据行时存在于 DOM（㉗），新增往往是本轮有了数据 |
| 成员**结清**（离开队列） | **永不判红** | 补了判据是好事；判红等于惩罚修复 |

`rowCount` 取不到 ⇒ 文案写「行=未知」而**不得落成 0**（`NaN > 容差` 恒 false 那一族）；
基线缺 `bl` 栏 ⇒ 走 `comparable:false` 的**不可比通道**（前缀「基线缺」供口径迁移通道识别），
不能读成"没有差异"（⑩：换尺与重生成基线必须同批，不同断面只能判不可比）。

### 3.3 自检与正控

`--selftest` 新增两组：`逐页补测队列集合 7 条双向` + `退步文案/留痕/行数缺失/缺栏 4 条`，
另加一条**真实基线正控**：`Σ perRoute.bl === totalBacklog`。
这条上线第一轮就抓出我自己的落盘写法（排序前少收一条 ⇒ 39 vs 40），
是 ⑬"锁的输入必须实测"在新生成基线上的又一次复发。

### 3.4 换尺之后，"把这一栏抄在文档里"这件事本身进了锁

项 3 落地时顺带量到一处**没有载体的抄本**：`TESTING.md` 的「逐页动作清单」现行基线行停在
**b89 的 `56 页 / 404 动作 / backlog 44`**，而 `AGENTS.md` 的同一事实已是 b152 的 `58 / 413 / 42`
——**漂了两批、没有任何判据看过它一眼**（72(a)「记下来的数漂的时候不报错」在文档面的断面，
前两个断面是基线断面与派生条数；㉘「同一句纪律写几遍就有几个严格度」的镜像：同一数抄两处而只有一处被对账）。

修法不是把那行刷新一次（刷新只是把漂移推到下一批），而是**给它加闸**：

- `docs/optimization/current-baselines.json` 新增 `action.{pages,actions,backlog}`；
- `scripts/doc_baseline_check.py` 的 `PATTERNS` 新增 **6 条**（三量 × 两份文档），行首锚抽成
  `ACT_AGENTS_HEAD` / `ACT_TESTING_HEAD` 两个常量而不是在六条正则里各写一遍——**锚写六遍，
  改天措辞一动就有五条失配**，报出来是"现行行未匹配"（㉘）；锚刻意不写死批次号，也不写死
  "增量轮/全量轮"字样，下一批换轮次标签必须照常命中（否则就是"改文档 ⇒ 判据瞎"）；
- `unpinned_keys()` 那道口径闸自动把三个新键认成"在册"（b149 立的"基线每个叶子键必须有消费它的
  判据"，新加键若忘了加正则，形状闸当场点名而不是静多个键）。

`--gate` 现 **✅ 22 项 + 派生 1 组**、`--selftest`（`docnumsynth`）现 **24 项双向**（条数由脚本自打）。
顺带把 `AGENTS.md` 常驻扫描器行里那句"`docnum` **12 项一致**"改成"项数一律由 `--gate` 结论行自打、
文档不抄"——那句本身就是这一族要消灭的形状（一个抄在常驻文档里、没有任何锁读它的数）。
TESTING 那一行的现行值已按实测改到 `58 / 413 / 40` 并写明"本批起由 `docnum` 钉住"。

## 4 权威读数（增量轮档位）

> 档位＝**增量轮**：只跑①本批产生变化的判据、②影响面、③收口必跑的静态与数据面。
> 全量轮排在 b160。不跑的部分逐条写出**为什么不受本批影响**，而不是"上次是绿的"。

### 4.1 后端链路（最终字节，一条串跑完，退出码逐条单独落盘）

`cargo fmt --all -- --check` / `cargo clippy -j 4 --all-targets -- -D warnings` /
`cargo test -j 4 --lib` / `-p governance` / `-p migration` / `docgate`
⇒ **RC = 0 / 0 / 0 / 0 / 0 / 0**（`/tmp/b153_chain.log`，逐把正文 `/tmp/b153_{fmt,clippy_final,libtest_final,gov,mig,docgate}.log`）。
libtest **2182 passed / 0 failed / 1 ignored**（227.52s），相对 b152 的 2168：
**新增 14 / 消失 0，逐名闭合**（`python scripts/libtest_diff.py <b152 日志> <b153 日志>` ⇒
`对账通过：passed=2182 failed=0 ignored=1（与名字集合同数）`）=
`common::tenant::tests` **+9**（三把语义锁 + `sys_menu_sql_carries_the_tenant_predicate` +
接线反查 + 可证伪正控 + 规划器三条方向）+ `integration_tests::tenant_binding_guard` **+3**（⑨⑩⑪）+
`integration_tests::data_scope_tenant` **+1** + `integration_tests::flow_approver_tenant` **+1**。
"消失 0"是**名字集合差**给的，不是由 `2182 > 2168` 推出来的（㉗）——总数口径看不见成员变化。

⚠ **权威读数取在重构建之后**：libtest 那把跑在 22:13，exe 在 22:20 重构建、`:8080` 于
14:20:42Z 由 PID 20220 承载，随后浏览器四路全部跑在新字节上（㊲）。
中间那段时间窗里 exe 是旧的（20:53 那一枚），所以**浏览器轮只能在重启之后跑**，
顺序不可换（换了就又是 b82 那条"UI 判据加载的是改动之前的包"）。

九支盘上变异（§1.8）之后，五枚被改文件 `md5` 与变异前备份**逐字节相等**、`touch` 到当下，
还原复跑定向用例 **37 条绿**（`/tmp/b153_post_restore.log`）⇒ 权威读数是恢复后的码，不是变异体。

### 4.2 浏览器四路（都跑在同一枚入口 chunk 上）

段首预检四路各读到 **`/static/js/index-DqUxMWIz.js` / 163263 字节 — 新鲜且与服务一致**
（㉕ 的取证形态：四路各自预检到同一 chunk，才算跑在同一份前端字节上；
后端字节由 4.1 的 exe 时刻与 `:8080` PID 作证）。

| 路 | 读数 | 凭证 |
|---|---|---|
| main 受影响面 | `--feature=52,61,69,101,104,118,140,158,159` ⇒ **113 判定 / 113 通过 / ❌0 / 2 SKIP**，EXIT=0（14:25:04→14:27:47Z） | `D:/tmp/b153_main_final2.log`；逐功能 0/52/61/69/101/104/118/140/158/159 = 1+19+15+19+14+9+3+6+16+9，`111 ✅ + 2 ⏭ = 113` 轮内自洽（⑧） |
| deep 定点 | `--module 1,73,76,77,85,87,88` ⇒ **7 模块 / 305✅ / ❌0 / 1 SKIP**，EXIT=0，382.3s | `D:/tmp/b153_deep_final.log`；逐模块 86+12+11+15+15+95+71 = **305** 与汇总行同源 |
| a11y 受影响路由 | 五条各 **10 检查 / PASS=10 / FAIL=0**，合计 **50 / 0**，逐条 RC=0 | `%TEMP%/b153_a11y__<route>.log` 五份（`/system/user` `/system/role` `/system/flow/todo` `/tool/recording` `/tool/reportBoard`）；逐条 `PASS [` 行各 10、与各自汇总行 `总计：PASS=10 FAIL=0 RECORDS=10` 同源，五份段首预检同读入口 `index-DqUxMWIz.js` / 163263 字节（14:35:39→14:36:32Z）；路由名**取自 `route-list.mjs`**（72(b)：手抄清单会命中 404 兜底页），每腿都带 `MSYS_NO_PATHCONV=1`（77(d)） |
| `actgate` | **58 页 / 413 动作 / 覆盖 413（100.0%）/ 点击证据 351（85.0%）/ backlog 40→40 / stateLocked 22→22 / 行内动作面 100%（分母固定 Σt=59）/ 58:58 页落定**（最慢 `/monitor/server` 3604ms，通道=请求静默 58、时间兜底 0；数据事件 1106 次、下溢 0 次）+ `✅ 逐页明细与基线完全一致`，EXIT=0 | `D:/tmp/b153_actgate_final2.log`；与 20:06 那一把（重启前）**逐数相同** ⇒ 两把独立读数互证，不是同一把尺读两遍 |

三条本批新判据在**最终字节上真的被执行过**（不是"写了没接线"）：
`F140 ⑤⑥⑦`（编辑模式点外层 `.el-switch` ⇒ 添加卡片 ⇒ 取数 200 ⇒ 再真点「刷新数据」又发一次）、
`F158 ⑮`（真点「导入脚本」→ `setInputFiles` 内存 buffer → textarea 回显 → `waitForResponse(/tool/recording/import)` 200 与新 id）、
`F158 ⑯`（导入行在列表回显且**来源列=「脚本导入」**）。
覆盖率因此从 b152 的 **99.8%（412/413）回到 100%（413/413）**，backlog **42 → 40**——
方向是**收紧**（棘轮只许升的那一栏真升了），不是把数据态签进基线。

两条 SKIP 逐条对因：F118 的两条都是 SCIM 前置（未注入 `SCIM_BEARER_TOKEN`、组数据行由 IdP 同步产生 ⇒
兜底 API=200 ✓ 照旧）、M1 那条是任务进度表本轮无数据行 ⇒ 均属既有数据/前置族，**不是本批新形状**。
deep 的 2 条失败请求逐条为设计内负路径（`PUT /system/flow/definition` ⇒ 400「已发布版本不可改图定义」、
`POST /tool/http-debug/execute` ⇒ 400「禁止访问保留域名后缀 localhost」，两条登记都在册）；
被吞掉的异常 0 种；窗口内后端 WARN/ERROR **3 种**，逐条在 `backend-log-allowlist.json`（表 25 条）里查得到登记
（WebHook 重试投递未成功 / 权限拒绝 / S3 请求失败——最后一条是 M88 指向未启动的 S3，b79 起的设计内负路径）；
main 侧点击落地通道本轮自己的数据集 **失败 0 / 未救回 0 / 形状 0**（`main-clickfails.incremental.json`）。

### 4.3 数据面与静态面

- `tenant-audit --selftest` ⇒ **SYNTH_OK 37 条双向**；`--full --gate` ⇒ **PASS**（全量扫 **559** 文件 /
  候选 8 条（R6=1、R8=7）/ 基线差集 **0**）——**采集面与 b152 逐字相同**：本批新增的两枚文件都在
  `src/integration_tests/`，该模块在 `src/lib.rs` 由 `#[cfg(test)] mod integration_tests;` 声明、
  整体剔出采集面（b84 的派生口径）。"扫得一样多而候选没变"在本批是**预期**而不是巧合：
  写侧新增的三条腿走的是**已登记**的那条判据通道。
- `action-inventory --selftest`（`actsynth`）⇒ **SYNTH_OK**（条数由脚本自打），其中含本批新加的
  `真实基线自证：perRoute.bl 58 页 / Σbl=40 === totalBacklog=40` 那条正控 ⇒ 新栏位不是只写在代码里
  的注释，它在已提交基线上当场对账通过。
- 前端静态链：`vue-tsc` 经 `check-vuetsc.mjs` ⇒ **545 条持平 / 探针 2/2 命中**（活性先证，再谈条数）；
  `vitest` ⇒ **257 文件 / 2449 例**（与 b152 同数——本批**零新增 vitest 文件**，判据全落在 e2e 侧，
  所以这一栏本轮**没有**结论可刷新，如实记持平）；`eslint .` ⇒ EXIT=0；
  `prettier --check` 三枚改动文件 ⇒ EXIT=0（`/tmp/b153_prettier_final.log`；
  链里那句 `PRETTIER_RC=1` 是"先比后写"的**比**那一步，`--write` 之后复校为 0，两件事都要说清）。

### 4.4 两把日志判据：诚实 UNRUN（不是缺陷，也不是通过）

**实测跑过**（不是按规则推断）：窗口 `2026-11-03T14:20:42Z → 14:47:00Z`——起点取新后端进程的
启动接缝之后（PID 20220 于 14:20:42Z 承载 `:8080`，㊱ 的"不与旧进程混读"），终点**早于读数时刻**
且盖住本批四轮浏览器流量（main 14:25→14:27 / deep 14:28→14:34 / a11y / actgate，㉑ 的"窗口终点
必须早于读数时刻"——后端仍在往同一份日志里写，取"到现在"会让这一栏的数字一直在动）。

- `backend-log-audit --gate --log=…/app.log.2026-11-03` ⇒ **EXIT=2**（`D:/tmp/b153_backendlog.log`）：
  窗口内 **501** 条（INFO 482 / WARN 18 / ERROR 1；全文件 4004 条、**窗口外 3503 条不参与判定**）/
  扫描 **19** / 已登记 **19** / **未登记 0** / 非 tracing 行 **0** / 允许表未命中 8（按口径闸跳过清单，
  **不作撤销依据**）/ 条件型未触发但生产者仍在 6 / **整机停顿 0**。
- `oper-log-audit --gate` ⇒ **EXIT=2**（`D:/tmp/b153_operlog.log`）：窗口内 **217** 条操作 /
  失败 **24** / 已登记 **24** / **未登记 0** / 未命中 66（同上，不作撤销依据）/ 条件型未触发但生产者仍在 1。
  deep 定点轮那 2 条设计内负路径（`PUT /system/flow/definition` 已发布不可改、`POST /tool/http-debug/execute`
  保留域名）逐条命中既有登记 ⇒ **本批没有新形状，也没有新增一条豁免**。

判红的原因不是缺陷：判定窗口与最近一次 deep **全量**轮自证窗口（`2026-11-02 12:23→13:11Z`，
由 `deep-e2e-reqstats.json` 自己证）**不相交**，而本轮的 `…incremental.json` 自证的正是分段流量
（**7 个模块 / 14:28:21→14:34:49Z**——注意这一句只反映最后一次 `--module` 调用，本批 deep 实跑也是 7 个模块）。
⇒ 按 ㊱ 本轮不作数，文案走 b134 的 `partialRunDetail` 分支。这一对在本轮**没有"补跑成 PASS"这条路**，
所以如实记 EXIT=2，不写成"等价 PASS"（b152 同一处收口的口径）。

### 4.5 门禁电池整跑（101 把，最终字节，代码与文档此刻都已冻结）

`python scripts/run-gates.py --log=C:/Users/Jeff/AppData/Local/Temp/b153_gates_final.log`
⇒ **PASS 99 / FAIL 0 / UNRUN 2（共 101 把，709s）**，整体退出码 1 是 UNRUN 的既定折算而不是 FAIL（㊸）。
两把 UNRUN 是 `backendlog` / `operlog`——电池不带窗口是设计（§4.4 已实测跑过那两把并如实记 EXIT=2），
本批**没有**"补跑成 PASS"这条路，所以不写成"等价 101 / 0 / 0"。

电池内那几把就是本轮的第二次独立读数，与 §4.1–§4.3 的权威读数**逐数相同**（㉑ 的两轮同数互证）：

| 把 | 电池内读数 | 凭证 |
|---|---|---|
| `libtest` | **2182 passed / 0 failed / 1 ignored**（205.26s，段 `EXIT=0` 206.1s） | 与 §4.1 那一把同数 ⇒ 条数不是单源 |
| `vitest` | **257 文件 / 2449 例**（Duration 50.00s，段 51.6s） | 与 §4.3 同数 |
| `vuetsc` | **✅ 类型债持平（545 条）** + 探针 2/2（24.0s） | 活性先证再谈条数（76(b)） |
| `actgate` | 段首预检同读 `/static/js/index-DqUxMWIz.js` / **163263 字节**，覆盖率棘轮 **100.0% ≥ 100.0%**、**backlog 40 → 40**、**stateLocked 22 → 22**、行内动作面 **100%（分母固定 59）**、`✅ 逐页明细与基线完全一致`（307.3s） | 与 §4.2 那一把**逐数相同**（两枚独立读数，不是同一把尺读两遍） |
| `docnum` | **✅ 文档现行基线一致（JSON 22 项 + 派生 1 组）** | 含本批新加的 `action.*` 三条 × 两份文档（§3.4） |
| `tenant` / `tenantsynth` | `[gate] PASS：无新增候选（本轮全量扫 **559** 文件 / 候选 8 条，R6=1、R8=7）` / **37 条双向** | 与 §4.3 同数；报告"结论未变 ⇒ 保持原样不重写"（b84 N-32） |
| `gatesynth` / `freshsynth` / `preflightsynth` / `dangsynth` | **61 条双向** / **29 组双向** / **48 条双向** / **43 条双向** | 条数一律由脚本自打（72(a)） |
| `dangaudit` | `✅ 无新增不可达提交` | 集合差为 0，无需重做 b86 §12 那套内容回查 |
| `endpcov` / `storm` / `clickfail` / `consolexempt` | 基线 **105 → 本轮 105**（消 0 / 新增 0）/ 无出网密度退步（已声明轮询 5 条全命中；ℹ 另有 1 项相对翻倍但整轮增量 < 25 次）/ 形状 5 类、失败 8 条、**未救回 1 条已登记**、未登记 0 类 / 每条豁免本轮都被真实命中 | 这四把读的是 **b150 全量断面**（增量轮不刷新数据集，⑲㊱） |
| `testdata` / `dbstate` / `tzaudit` / `pgscan` | 发现面 70 表 / 114 候选列，四类终态**全 0** / **CRIT 0** WARN 0 INFO 3（迁移种子不计残留）/ 时间列口径照旧 / 裸 SQL 未声明 0 处 | 数据面与静态面本轮无退步 |
| `perfbudget` | **10/10**，首屏 **438.5/480KB**(gzip)、CSS **35.2/40**、单图 126.4/140、两枚哨兵 **0/0** | 首屏较 b152 的 +5KB 属 F140/F158 判据无关（判据在 e2e 侧不进包），留 41.5KB 余量 |

⚠ **这一把之后仍有一次文档写入**（§4.5 / §6 与 `AGENTS.md` 电池行要把上面的数记进去），
所以按 b150 那条"**改文档与跑门禁不得并发**；改完必须把文档族在最终字节上复跑一遍并把那一轮当权威"：
提交前在**提交字节**上单跑文档族（清单见 §6），那一轮的读数才是文档面的权威读数。
后端与浏览器那几把不受 `.md` / JSON 叙述文本影响（判据本体与后端字节一字未改），
`git status` 的改动面因此只有 `.md`、`current-baselines.json` 与 `doc_baseline_check.py` 三类。

## 5 按实登记的遗留与负结论

- **N-153-A（负结论，不是缺陷）**：`find_role_ids_by_user_ids` 的四个消费点逐条读过，
  **不加**租户谓词。理由按代码作证而不是按印象：① `get_user_page` / 导出侧的 `UserVo` 只带**裸 role id**，
  角色名由前端从**已按租户过滤**的 `role/list` 里解析（对不上就渲染空），所以脏关联在这里不泄露名字；
  ② `authRole` 视图的角色集合来自 `find_active_all(tenant_scope)`，脏 id 只是"勾不上"，
  不会把别租角色摆进列表；③ `check_vertical_auth_by_role_ids` 把脏 id 计进"目标有多高的权限"，
  方向是**更容易拒绝**（fail-closed 侧）。⇒ 给这一处补判据属于"给不可能的形状编理由"（⑯(c)），
  正确动作是按实记这条**负结论**，不动尺。
- **N-152-A 继续按实携带**（b152 立）：`sys_user_role` 无 `tenant_id` 列 ⇒ 本批改的是"脏关联不被消费"，
  不是"脏关联产生不出来"。手工改库 / 外部同步仍可造出行，读侧一律剔除、审批人面响亮拒绝；
  **不加**该列（那是三方言迁移 + 存量回填的独立影响面，收益不属本批缺陷面）。
- **N-152-D 收口**：由 §2 完成（覆盖率 99.8% → 100%，backlog 42 → 40）。
- **N-152-E 收口**：由 §3 完成（逐页 `bl` 集合 + 守恒正控），"聚合降了说不出是哪几页"这一维
  现在有集合可对账。
- **N-152-C 收口**：由 §1 完成（三条读侧 + 四条写侧入口 + 规划器 + 九支变异）。


## 6 提交面闭环（结论的字节 = 提交的字节）

**顺序**：字节冻结 → 整跑电池 101 把（§4.5）→ 在**提交字节**上单跑文档族 30 把 → `build-freshness`
→ 先手跑钩子要做的事 → 提交三仓 → 回填本节 SHA 表与悬挂处置 → 文档族再跑一遍 → 第二次根仓提交。
后两步是 b150 那条「改文档与跑门禁不得并发」的兑现：§4.5 与本节写进去的都是前面那几把的读数，
而写它们这件事本身改了 `.md`，所以**文档面的权威读数只能是 §6.5 那一轮**（全部文档写入落定之后），
不是电池那一轮，也不是 §6.1 那一轮。

### 6.1 文档族 30 把（第一次：§4.5 落盘之后、本节写出来之前）

`PASS 30 / FAIL 0 / UNRUN 0（共 30，34s）`（汇总 `D:/tmp/b153_docfam_outer.log`，逐把正文
`C:/Users/Jeff/AppData/Local/Temp/b153_docfam.log`，30 条 `--- <name> EXIT=0 ---` 凭证逐条回数，⑧）。
清单：`docnum` / `docnumsynth` / `mdtable` / `heading` / `headingsynth` / `entryglue` / `entrygluesynth` /
`dupdoc` / `dupsynth` / `mdsurfface` / `mdsurfsynth` / `recover` / `recoversynth` / `assertscan` / `flagdisc` /
`pcdisc` / `pcdsynth` / `eolcheck` / `eolsynth` / `dangaudit` / `dangsynth` / `linkaudit` / `viewsynth` /
`viewreach` / `plan` / `plansynth` / `nclaim` / `nclaimsynth` / `freshsynth` / `actsynth`。

关键行（逐字取自那一轮正文）：

| 把 | 读数 |
|---|---|
| `docnum` | `✅ 文档现行基线一致（JSON 22 项 + 派生 1 组（覆盖 2 个文档行）` ⇒ 含本批新加的 `action.pages/actions/backlog` 三条 × 两份文档（§3.4），六条正则共用两枚锚点常量（锚写六遍 ⇒ 措辞一动就有五条失配，㉘） |
| `linkaudit` | `LINK-AUDIT GATE PASS：{"tables":68,"routes":441,"apis":357,"pages":134}，L1/L2 均为 0` |
| `dangaudit` | `✅ 无新增不可达提交`（基线之外的集合差为 0） |
| `eolcheck` | `[OK] 三仓工作树/索引行尾全部等于 .gitattributes 声明` |
| `plan` | `功能总数 160`（main 注册表，本批未新增功能号） |

⚠ **一次取证通道自己的假信号**（记在这里是因为它的形状值得复用）：我第一次读 `LINK-AUDIT`
那行时中文全是替换字符，据此几乎要写下「电池日志解码坏了」——按**字节**回查是
`\xef\xbc\x9a`（全角冒号）与 `\xe5\x9d\x87\xe4\xb8\xba`（「均为」），文件本身是合法 UTF-8，
坏的是我那一句 `print` 没走 `sys.stdout.reconfigure(encoding='utf-8')`（`py_console_discipline`
管判据脚本，管不到一次性读的探针）。㊵ 说「证据通道的解码方式同样是判据对象」，
这一条是它在**人这一侧**的镜像：先分清是我的终端还是它的文件，再决定要不要动尺（⑯(a)）。

### 6.2 先手跑钩子要做的事 + 产物新鲜度

`stepby-vue` 的 `pre-commit` 是 husky + lint-staged（`eslint --fix` + `prettier --write`），
根仓与 `stepby-axum` **没有钩子** ⇒ 那两仓的树只可能因我自己而变。

- `prettier --check` 对 4 枚暂存文件 ⇒ **RC=1，只点名 `tests/e2e/RUN-RECIPE.md`** 一枚 ⇒
  用钩子同一口径 `prettier --write` 落盘，复检 **RC=0**（先比后写，⑤）。`main.mjs` /
  `action-inventory.mjs` / `action-inventory-baseline.json` 本来就已合规。
- `eslint` 两枚 `.mjs` ⇒ 无诊断（电池内那把 `eslint` 跑的是全仓，同结论）。
- ⇒ **钩子无事可改**，这正是 b152 那条「先手跑一遍就把内容回查从一次哈希比对降到零次」的复现。
- `node tests/e2e/build-freshness.mjs` = **FRESH_RC=0**，正文
  `✅ 产物新鲜且服务即产物：D:\Projects\stepby\stepby-axum\frontend-dist（入口 /static/js/index-DqUxMWIz.js / 163263 字节）`
  ⇒ 与 §4.2 四段浏览器套件读的是**同一枚 chunk**。本批 `stepby-vue` 的改动全在 `tests/e2e/`
  （判据脚本 + 基线 JSON + 配方），**不进包** ⇒ 不需要重构建，也不需要重跑浏览器面。

### 6.3 三仓提交与树哈希核对（结论的字节 = 提交的字节）

| 仓 | 提交 | 提交前/等价树 | 提交后 `HEAD^{tree}` | 同一性 |
|---|---|---|---|---|
| stepby-axum | `d70db3d` | `12abb4c0e002636a4ab8fcb5199b51bc2545e185` | 同左 | ✅ 逐字符相同 |
| stepby-vue | `daa6121` | 钩子动作**之前**的暂存树 = `b63b826…`（取自 lint-staged 备份 `ccaaf09^{tree}`） | `b63b826224b67a58711f6f61c640ea76d9269637` | ✅ 逐字符相同 ⇒ 钩子一字未改 |
| 根仓（本批第一笔） | `ba08873` | `a1820b71cb3bfb93e14b29e6ff77b817b214f502` | 同左 | ✅ 逐字符相同 |

- **vue 那一行为什么换了尺**：我把 `TB=$(git write-tree)` 与 `git commit` 串在同一条命令里，
  却只把 TB 交给了提交、没有把它打出来 ⇒ 事后拿不到"提交前"那个数。换一把**更强且不依赖我打数**的：
  lint-staged 备份 `ccaaf09` 的第二父是"钩子动作之前"的 index 提交，它的 `^{tree}` 就是那一刻的暂存树，
  而它与提交后 `HEAD^{tree}` 逐字符相同、`git diff --name-only ccaaf09 HEAD` 为 **0 文件**
  ⇒ "钩子对树一字未改"由字节作证，而不是由"钩子日志打了 Done"作证。
  axum 与根仓没有钩子，那一列就是常规的提交前/后对账（`TB` 排在 `git add` **之后**，b152 §14 那条）。
- **推论（写下来以免下批再犯）**：`TB` 必须**既算又打**，只算不打等于把这条判据降级成一次口头承诺。
- `git status` 在提交后只剩 `docs/optimization/dangling-audit-baseline.json` 一枚（§6.4 与下面两笔同批）。

### 6.4 悬挂提交（按用户授权"合并处理"）

钩子留下一枚备份 `ccaaf092e2a512a48252fab719f37276e0481e21`（`WIP on main: ffd6cc7…`，
两父形状：第一父＝提交前 HEAD `ffd6cc7`，第二父＝其 index 提交 `53c8cf9`）。定性用最便宜也最强的一把尺
——见 §6.3 那一行（树相同 + 差异 0 文件 ⇒ 结构上不可能携带未提交内容）。
处置：`git commit-tree HEAD^{tree} -p e7aed0d -p ccaaf09 -m "archive: ccaaf09 b153 lint-staged backup"`
⇒ 新 tip **`66849b8`**，`refs/archive/lint-staged-backups` 前移；证据逐枚写进 `dispositions` 后走
`--update-baseline`，工具先打「ℹ 归档事实待登记：stepby-vue 1 枚（首枚 ccaaf092e） ⇒ 本轮由 archived
段的自动并集写入」再落盘。复跑审计：三仓不可达提交合计 **1 枚**（`b4cf85f`，是已登记的
`archive: 7d27dcb b119 …` 归档提交形状，非新增）+ 「ℹ 归档引用覆盖 archived 段登记的 **91** 枚
（逐枚 rev-list 核对）」+ **`✅ 无新增不可达提交`**，`archived` **90 → 91**、`dispositions` **91 → 92**。
**没有执行任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）。

### 6.5 文档面权威读数（提交字节上那一轮）

§6.1 那一把跑在 §6.1/§6.2 刚落盘、§6.3–§6.5 尚未写下之时，因此它不是文档面的权威读数。
权威读数取**这一把**：同一 30 把清单、`--only` 指名、`D:/tmp/b153_docfamB.log`，
**`PASS 30 / FAIL 0 / UNRUN 0（共 30，30s）`、外层 `RC=0`**（结论行与逐把 30 条 `EXIT=0` 凭证同源，⑧）。
"本节这段文字自己会不会改变形状判据"这件事不靠推断：写完 §6.3–§6.5 之后再跑一遍同一清单，
**只有当第二把与这一把逐字同数时**才提交，第二把的读数写进第二笔根仓提交的正文。
