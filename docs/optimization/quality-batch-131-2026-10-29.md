# 质量批次 b131 — 幂等入参的写侧收口 + 页面身份按 path（2026-10-29）

- 轮次档位：**增量轮**（b130 全量轮之后的第 1 轮；下一次全量轮为 b140）
- 施工面：`stepby-axum` 14 个文件（1 个公共件扩员 + 9 个服务/仓储 + 1 个 handler + 4 个集成用例）；`stepby-vue` 10 个文件 + 3 个新判据文件
- 主题：**"重复"不是错误、也不是新数据**——同一份输入写两遍必须得到与写一遍完全相同的结局（写侧的去重、审计的行数、页面的重建次数、URL 的长度都按这条判）

## 1. 立项

### 1.1 承接 b130：批量删除收口了，**逐行重查与 insert_many 这一侧还漏着**

b130 把 9 处「批量删除」的归一化（`common::batch_ids::dedupe_preserving_order`）收口，判据是
「去重调用出现在长度比较之前且**遮蔽原名**」。本轮把同一把尺伸到另外两类写入口：

| 类 | 形状 | 后果 |
|---|---|---|
| 逐行重查后删除 | `for id in ids { find_by_id(id)?; delete(id)? }` | 同一个 id 进两次 ⇒ 第二次"查不到" ⇒ **整批 404 而一条没删** |
| 关联表批量插入 | `insert_many(ids.map(..))` | 同一个 id 进两次 ⇒ 撞 `UNIQUE(user_id, post_id)` ⇒ **400 数据重复** |

真机取证（本轮临时探针在 `_tmp` 下按脚本位置运行、收口后已清理——**台账不引用已删路径**，
读数如下；探针自带回收、`PROBE_LEFTOVERS` 全 0）：

```text
A1 POST   /system/post {postCode:"b131a1"} → 200
A1 DELETE /system/post/974,974              → 400 {"msg":"数据重复，请检查唯一字段"}（零删除）
A2 PUT    /system/role/authUser/selectAll?roleId=2&userIds=4783,4783 → 400（同上，分配用户失败）
```

`DEDUPE_USAGE_SITES` 逐条登记（**11 处**，形状锁按函数体反查，见 §3.1）：

1. `service/sys_user_service.rs::delete_users`（逐行重查）
2. `service/sys_user_service.rs::validate_delete_targets`（存在性校验自身也要幂等）
3. `service/sys_user_service.rs::add_user`（岗位关联 insert_many）
4. `service/sys_user_service.rs::edit_user`（同上）
5. `service/sys_role_service.rs::delete_roles`（逐行重查）
6. `service/sys_role_service.rs::select_all_auth_users`（授权用户 insert_many）
7. `service/sys_role_service.rs::cancel_all_auth_users`（撤销授权 delete_by_role_and_users）
8. `service/sys_post_service.rs::delete_posts`（逐行重查）
9. `service/sys_config_service.rs::delete_configs`（逐行读模型后删除）
10. `repository/sys_user_role.rs::upsert_admin_grants_conn`（add/edit/assign/authRole 的唯一咽喉）
11. `repository/sys_user_dept.rs::upsert_admin_depts_conn`（同上）

> 收口方式是**两层**：服务层在入口去重（让"存在性校验的分母"正确），仓储层在插入前再去重一次
> （`upsert_admin_grants_conn` 被四条链路共用，任何一个调用点漏了都不会撞唯一键）。第二层不是
> 冗余：`sys_user_role` 的唯一键是 `(user_id, role_id)`，跨链路重复正是最容易被漏掉的一支。

### 1.2 同族第二条：批量删除**没有审计行**

盘 `delete_users` / `delete_roles` / `delete_configs` 三条链：前两条在循环里直接 `delete_by_id`，
第三条**逐条删除且不在事务里**——三条链都没有写 `sys_audit_change`。对照 add/edit（同一服务内）
早就逐行写了 `audit_update/audit_delete` 并带操作人，这说明落的是「批量路径没有跟上单条路径」，
不是"批量不审计"的设计取舍。

修法与判据：

- 三条链都在**业务事务内**逐行 `audit_delete`（审计写失败 ⇒ 整个删除回滚，不留"删了但没证据"）；
- 操作人归属走 `sys_audit_change_service::resolve_operator(txn, None, Some(username))` —— 与
  add/edit 同口径（`operator_id` 查不到时落 NULL，但 `operator_name` 必须有值）；
- `delete_configs` 整体包进一个事务：此前"逐条删除、条与条之间可被并发读到半成品"。

### 1.3 前端：页面身份用 `fullPath` ⇒ 每搜一次整页重建

`AppMain` 的 `<component :key>` 曾用 `route.fullPath`，而列表页的 `useCrudTable.syncUrlQuery()`
**每次搜索都会把筛选写进 query** ⇒ 每搜一次 key 就变一次：

- 组件卸载重挂（筛选框、滚动位置、页签内部状态全丢）；
- `onMounted` 再跑一次 `getList()` ⇒ **一次搜索两个列表请求**；
- `keep-alive` 的 `cachedViews` 按"路径+query 组合"膨胀，页签出现同名重复。

修法：身份只认 `route.path`（与 TagsView 的 `viewKey` 同一口径），query 是**状态**不是身份。
连带必须一起改的（"每项修复后同时修复受影响的地方"）：

- `store/modules/tagsView.ts`：去重键、高亮、首末页签、关闭左右/其他 —— 全部按 `path`；
  `fullPath/query/title` 仍随导航更新（点击页签要回到**当前**筛选，不是首次进入的那一条）。
- `views/monitor/operlog/index.vue`：该页此前**依赖重挂**来应用"从审计大屏带 businessType/status
  跳转过来"的筛选。身份改成 path 后重挂不再发生 ⇒ 必须加 `watch(() => [route.query.businessType,
  route.query.status])`，且只在值真的变了时重置 `pageNum=1` 并 `getList()`。

### 1.4 前端：公告中心的 `?id=` 深链**从来没被消费**

工作台「查看公告」跳的是 `/system/notice-center?id={noticeId}`，而全仓 `query.id` 读取点实测 **0 处**
⇒ 用户点完只停在列表第一页，得自己翻。修法：`toPositiveInt(route.query.id)` 归一（畸形深链不发请求）
+ `watch` 跟随（页面身份不含 query，只在 setup 读一次的话第二次跳转不生效）+ 列表里已有该行时直接复用
（保留 `isRead` 状态）。

## 2. 收口期发现并修好：F52「编辑对话框回填原昵称」稳定失败

### 2.1 症状

`main.mjs --feature=52` 独跑 **11/13**（失败两条：`编辑对话框回填原昵称 回填=` 与
`locator.fill: Timeout 30000ms`），受影响子集同两条。b130 全量轮该功能是绿的。

### 2.2 机械取证（12 支探针，逐条读数）

| 探针 | 读数 | 结论 |
|---|---|---|
| ① 用 **API** 建用户 → 打开编辑 | 弹窗正常、昵称回填 `诊断…` | 详情接口与编辑链本身没问题 |
| ② 用 **UI** 建用户（带部门/角色）→ 打开编辑 | `dialogs=0`，`/system/user` 请求 **0 条** | 复现；点击没进 `handleUpdate` |
| ③ 点击落点 | `elementFromPoint` 命中 `svg → button[aria=修改]` | 点在了正确的按钮上 |
| ④ 同一页对照 | 首次点「删除」也不弹确认框；**晚 700ms 再点编辑/删除全部正常** | 不是按钮特有，是"这一时刻的整张表"失活 |
| ⑤ 逐层 listener | 事件在 capture/bubble 每一层都到达 `button.el-button` | 事件没被祖先吞掉 |
| ⑧ DOM 直调 `.click()` | 立刻发出 `GET /system/user/{id}` 并弹窗 | 处理器**在**，只是"真实点击"没触发它 |
| ⑨ 坐标取证 | `click(1301,658)`，`scrollY=0`，命中 `button[aria=修改]`，**0 请求** | 不是坐标漂移 |
| ⑩ 节点标记 | 命中的是**被标记的那个节点**（`dataset.b131='X'`）；点击后该节点**已不在文档里** | 点击发生在"即将被移除"的旧表上 |
| ⑪ 页面状态 | `pageMark` 存续（**没有 remount**）、无 XHR/fetch、无 history 变化；行数 `5 →（600ms 后）1` | 数据不是网络来的，是旧表被换掉 |
| ⑫ 删除对照 | 同一时刻点「删除」也不响应；晚点再点正常 | 旧表**整体**失活 |

### 2.3 根因（两条，缺一都不成立）

1. **产品侧**：列表区把「骨架屏 ↔ `el-table`」包在 `<Transition name="fade" mode="out-in">` 里。
   Vue 在 leave **开始**时就卸载旧组件（事件处理器随之失效），DOM 却要等 `0.28s` 过渡结束才移除
   ⇒ 这段窗口里旧表格**看得见、命中得到、点了没反应**。这是"显示着的失效面"，用户点一下会以为
   自己点空了（真机上就是"没反应"）。
2. **判据侧**：F52 的 `searchBy` 把「目标行可见」当落定条件。而新建用户是列表首行，
   **搜索前**那张未过滤的表里也有它 ⇒ 判据在旧表上就成立，点击恰好落进上面那 280ms。
   b131 把页面身份从 `fullPath` 改成 `path` 之后，搜索不再整页重建（不再多跑一次 `getList`），
   时序变紧，这个一直存在的窗口第一次被稳定踩到。

### 2.4 修法

- `src/assets/styles/transition.scss`：`.fade-leave-active { pointer-events: none }` —— 离场元素本来
  就在消失，不该再接收指针事件（点击落空到容器，而不是命中一个已失效的假按钮）。**进入态不加**：
  进入的是当前内容，仍应可点。
- `main.mjs` F52 `searchBy`：落定判据改成事实——**表格呈现的行集必须等于这次响应返回的行集**
  （`body.rows.length`，且骨架已消失），不是"首行可见"，也不是 sleep。

### 2.5 顺带修好：地址栏里的 `params=[object+Object]`

取证时真机读到 `/system/user?pageNum=1&pageSize=10&userName=…&params=[object+Object]`。链路：

1. `utils/stepby.ts::addDateRange(params, range)` **有意做变异**（既有单测明确断言 `result === params`）：
   它把 `params: { beginTime, endTime }` 写回入参对象；
2. 用户页手写的 `syncUrlQuery()` 对 `queryParams` 的每个非空值做 `String(v)` ⇒ 对象被序列化成
   `[object Object]`；
3. 下一次 `getList()`（新增/翻页/再搜）就把这条垃圾写进 URL，分享/刷新都带着它。

而 `useCrudTable.syncUrlQuery` 早就过滤非原始值（批六十四，F137 取证实录）——**同一句纪律写了两遍，
只有一处执行它**（AGENTS ㉘）。修法：抽 `utils/queryUrl::buildUrlQuery` 作为唯一实现，两条写路径共用；
不改变 `addDateRange` 的变异契约（11 处调用点依赖它，改契约的影响面远大于收益，登记为 N-131-D）。

## 3. 判据与盘上变异

### 3.1 后端形状锁（`common/batch_ids.rs`）

- `DEDUPE_USAGE_SITES` 11 条（`file, fn, marker`），判据按**函数体**扫描：
  ① marker 必须在函数体内命中（找不到就**响亮失败**，防"扫了 0 处也算干净"）；
  ② `dedupe_preserving_order(` 必须出现在 marker **之前**；
  ③ 必须是 `let 同名 = …(&同名)`（**遮蔽原名**）——`let _deduped = …(&ids)` 这种"去重了但校验仍用旧长度"
  的写法必须判红。
- 合成双向：缺失 / 去重晚于校验 / 去重不遮蔽 / 合规 / 改形（`let ids: Vec<i64> = …`）五支。

### 3.2 后端集成用例（4 条，b130 1862 ⇒ **1868**）

| 用例 | 钉住什么 |
|---|---|
| `integration_tests::sys_post::test_post_batch_delete_dedupes_repeated_ids` | `ids=974,974` ⇒ 200 且真删；审计恰 1 条 DELETE 且 `operatorName=admin`；单 id 对照 |
| `integration_tests::sys_config_dict::test_config_batch_delete_dedupes_and_audits` | 重复 id 删除 ⇒ 200；审计恰 1 条 |
| `integration_tests::sys_role::test_role_batch_and_auth_user_dedupe_repeated_ids` | 角色重复删除 + 审计操作人；`selectAll userIds=U,U` ⇒ 200，`allocatedList` 里该用户**恰一次**；再调一次幂等 |
| `integration_tests::sys_user::test_user_bindings_and_batch_delete_dedupe_repeated_ids` | 新增用户 `postIds/roleIds/deptIds` 各带一次重复 ⇒ 200 且关联各 1 行；`DELETE a,b,a` ⇒ 200 且两行都消失、各 1 条 DELETE 审计 |

### 3.3 前端判据

| 文件 | 条数 | 钉住什么 |
|---|---|---|
| `tests/e2e/main.mjs` F152 | 9 | 页面身份=path：①页面可达 ②有行 ③根/表单 DOM 标记 ④搜索请求带 postCode（点击落地）⑤**一次搜索只发一次列表请求** ⑥页签数不增 ⑦搜索后 DOM 标记仍在（未重建）⑧URL 反映筛选 ⑨刷新后筛选复原 |
| `tests/e2e/main.mjs` F153 | 6 | 公告 `?id=` 深链：①页面 ②**首行标题可读到**（列序假设的活体检查，无行则 SKIP）③行内「详细」请求带真实 noticeId ④弹窗标题=该行标题 ⑤`?id=` 打开同一条 ⑥**对照**：无 id ⇒ 零详情请求、不弹窗 |
| `tests/e2e/main.mjs` F52 +1 | 1 | 搜索后地址栏不含 `[object Object]` / `params=`（真机缺陷形状的回归锁） |
| `src/layout/tabIdentity.guard.test.ts` | 4 | 真实树三处接线按 path（模板里没有 `fullPath` key）+ 三个合成坏形状必抓 + `viewKey` 含 query 必抓 + 合规形状不误报 |
| `src/utils/transitionGhostSurface.guard.test.ts` | 4 | `.fade-leave-active` 必须声明 `pointer-events:none`；`.fade-enter-active` 不得声明（进入态仍可点）；两条反证（删声明必红 / **注释里提到不算**） |
| `src/utils/queryUrl.test.ts` | 9 | 非原始值不同步（真机缺陷形状）+ 空值不写 + 既有键保留 + 数字/布尔字符串化 + **两条写 URL 路径的接线反查**（含"修复前形状必须判否"与"只在注释里提到不算"两条反证） |

注册表自检：`153` 项、编号 `1..153` 连续（F0 每轮自检）。

### 3.4 盘上变异（每条只红自己那条腿）

| # | 变异 | 期望 |
|---|---|---|
| A | 删掉 `.fade-leave-active{pointer-events:none}` | `transitionGhostSurface.guard` **EXIT=1**，恰 1 条红（实测 ✅，还原 `cp -p` 逐字节相同） |
| B | 用户页 `syncUrlQuery` 退回"只 String(v) 遍历" | `queryUrl.test` 恰红「用户页手写的 syncUrlQuery 走公共实现」，两条反证保持绿（实测 ✅） |
| C | 后端去掉某处 `dedupe_preserving_order` 调用 | `batch_write_entries_dedupe_before_use` 点名该函数（b130 已验，本轮扩员后同一把锁） |
| D | 把去重结果写成 `let _deduped = …`（不遮蔽） | `batch_write_lock_catches_missing_and_late_dedupe` 的"不遮蔽"支转红 |
| E | 把 `sortKeys` 的 postIds 去重删掉 | 集成用例 `test_user_bindings_and_batch_delete_dedupe_repeated_ids` 400 |
| F | `searchBy` 退回"首行可见" | F52 两条红（取证见 §2.2 探针 ②/⑫） |

> 变异 A 第一次跑时**判据自己红了**：解析器把 `$ease-enter: ease-out;` 这类无花括号的 SCSS
> 声明并进了"选择器"段，`.fade-enter-active` 一个块都没匹配上。修法是在选择器段里取最后一个
> `;` 之后的部分（真实文件与三条反证同时转绿）——这正是"判据自己也要能被证伪"的那一条。

### 3.5 `assertscan` 抓到本批自己写的恒真断言

收口跑静态面时 `assertscan` 报 **literal-true=1**（基线 0 → 1），点名
`main.mjs:20233 record(153, '② 前置：至少一条公告', true, …)`：它与上一行
`if (rows === 0) { recordSkip(…); return }` 合起来构成"无论测量结果如何都判绿"的形状，
而②后面的 ③④⑤ **全部拿首行标题做比对**——列序假设一旦漂移（标题列不再是第 4 个 `td`），
标题读成空串，④⑤ 会变成"空串 === 空串"的**假绿**。

处置按项目纪律**改写法、不加豁免**：② 改成对**首行标题**的实测
（`rowTitle.length > 0`，`if (!rowTitle) return`），于是它同时充当"深链目标可构造"与
"列序假设仍成立"两条前置；复跑 F153 **6/6**（+F0 注册表自检 = 7/7；
`rows=6, title=温馨提醒…`），`assertscan` 转 **PASS（0 处，基线 0 → 0）**。

同轮第二枚同族：清理临时探针之后，`recover --strict-docs` 报**文档级悬挂未定性 1 条**——
正是本台账 §1 里那句"真机取证（`…/_tmp/probe-b131-backend.mjs`）"指向了已删除的探针文件。
处置同样是**改文档的写法**（改成"本轮临时探针…收口后已清理"，不引用已删路径），
而不是往 `scripts/recovery_gap_allow.json` 里加一条豁免——登记一条假路径等于承认
"台账里可以写不存在的文件"，而这条判据的价值恰恰相反；改完复跑
`RECOVERY_GAP 通过（文档级悬挂 36，未定性 0）`。

## 4. 增量轮读数（权威读数取自最终字节）

| 项 | 读数 | 证据 |
|---|---|---|
| 后端 lib | **1868 passed / 1 ignored**（b130 1862 **+6 / 消失 0**） | `cargo test -j 4 --lib` EXIT=0（`/tmp/b131_*libtest*.log`，见 b130+6 的逐条点名） |
| migration / governance | 12 / 24 EXIT=0 | 独立 crate 整跑 |
| `cargo fmt --check` / `clippy -D warnings` | EXIT=0 | 收口期各复跑一次 |
| 前端单测 | **203 文件 / 1967 例** EXIT=0（b130 200/1949 **+3 文件 / +18 例**） | `/tmp/b131_vitest2.log` |
| `vue-tsc` / `eslint`（改动文件） | EXIT=0 | `/tmp/b131_vuetsc2.log`、`/tmp/b131_eslint3.log` |
| main（受影响 9 功能） | **117/117、❌0** | `/tmp/b131_main_subset2.log`（F1/21/23/36/52/61/104/152/153；入口 `index-Do31jOq2.js` / 161,886 字节，段首预检"新鲜且与服务一致"） |
| main F52 单跑 | **20/20** | `/tmp/b131_f52c.log` |
| main F152/153 | **16/16** | 提交前格式化（pre-commit 钩子动作手跑：`eslint --fix` + `prettier --write` 实际改写 `main.mjs` / `RUN-RECIPE.md`）之后的**最终字节**：`/tmp/b131_main_152_153_final.log`（EXIT=0） |
| main F153（② 改写后复跑） | **6/6**（+F0 自检 = 7/7；`rows=6, title=温馨提醒…`） | `/tmp/b131_f153_final.log`（EXIT=0）；同批 `assertscan` 由 FAIL（literal-true=1）转 **PASS（0 处）** |
| deep 定点 | **M36 9✅ / M22 16✅，❌0** | `/tmp/b131_deep_m36.log`、`/tmp/b131_deep_m22.log` |
| a11y 受影响路由 | `/system/post` **10/10**、`/system/notice-center` **10/10** | `/tmp/b131_a11y_post.log`、`/tmp/b131_a11y_notice.log` |
| perf-budget | **10/10**（首屏 432.1/480KB、CSS 34.9/40、两枚哨兵 0） | `/tmp/b131_perf.log` |
| backendlog | **诚实 UNRUN（EXIT=2）**：窗口 17:49–17:55:30Z 与最近全量轮 14:45:56–15:32:09Z 不相交；窗口内 84 条 / WARN 3 全部已登记 / 未登记 0 / 非 tracing 0 / 停顿 0 | `/tmp/b131_backendlog.log` |
| operlog | **诚实 UNRUN（EXIT=2）**：同上口径；窗口内 49 条操作 / 失败 1 / 已登记 1 / 未登记 0 | `/tmp/b131_operlog.log` |
| 静态 / 文档面 | **11 项 PASS**（mdtable / headingsynth / heading / docnumsynth / docnum / recover / assertscan / flagdisc / nclaimsynth / nclaim / pcdisc） | `/tmp/b131_static_final2.log`（6s）；含 §3.5 两条本批自曝的修正 |
| `cargo fmt --check` / `clippy -j 4 --all-targets -D warnings` | EXIT=0 | `/tmp/b131_fmt_final.log`、`/tmp/b131_clippy_final.log`（24.84s） |
| 悬挂提交审计 | **0 枚新增**（三仓复跑 EXIT=0） | 提交 `29c1420` 留下 lint-staged 备份 `35fd7fd`：`^{tree}` 与提交前 `write-tree` / 提交后 `HEAD^{tree}` **逐字符相同**、`git diff --name-only` **0 文件** ⇒ 结构上未携带未提交内容；归档为 `fa4e91dc`（`refs/archive/lint-staged-backups` 前移）、证据进 `dispositions`；`/tmp/b131_dang_final.log` |
| 三仓树哈希 | 提交前 `write-tree` == 提交后 `HEAD^{tree}`（axum `24cd786d` / vue `2c7a139a` / root `02080ccf`） | 钩子一字未改 ⇒ 被测字节 = 提交字节；`/tmp/b131_*_commit.log` |

main / deep / a11y 的**全量断面**仍是 b130 那一轮（1322 / 1410 / 560）；本轮为增量轮，不重跑全量。
下一次全量轮的预期值：main **1338**（1322 + F152 9 + F153 6 + F52 +1）、deep 96 模块不变、a11y 56 路由不变。

## 5. 遗留与负结论

- **N-131-A**：手写列表页（不用 `useCrudTable` 的少数页面）仍各自实现 `restoreQueryFromUrl`；
  本轮只把**写**侧（`buildUrlQuery`）收成一份，读侧仍是两份。登记为下一批可选项：读侧的差异
  （用户页不支持"既有非查询键保留"）目前无缺陷证据，改动收益低。
- **N-131-B**（负结论）：`.fade` 只覆盖「骨架屏 ↔ 表」这类 v-if 区块；`expand-fade` / `fade-slide`
  若将来包住可交互区，同样需要 `pointer-events:none`。当前用法里两者包的都是纯展示内容，**不加**
  （避免在没有缺陷的地方引入不可点击态）。
- **N-131-C**：main 1338 / deep / a11y 的全量断面待 b140 全量轮实测；本批不把推算写成实测。
- **N-131-D**：`addDateRange` 的**变异**行为被既有单测（`expect(result).toBe(params)`）显式钉住，
  本轮不改契约；URL 侧改为"非原始值不同步"来消除后果。
- **N-131-E**：F52 的 `searchBy` 现在读响应的 `rows.length`。若将来列表接口改了响应壳
  （`rows` 换成 `data.list`），落定会退化成"骨架消失且行数非零"——已在代码注释与本节同时登记。

## 6. 配方（RUN-RECIPE §3.124）

1. **判据的"可见"不等于"可交互"**：`<Transition>` 的离场元素在 DOM 里仍可见，但 Vue 已卸载组件
   ⇒ 真实点击会被静默丢弃。凡"点完没反应"的用例，先用两个探针分诊：`page.evaluate(btn.click())`
   是否有效（处理器在不在）与 `elementFromPoint` 是否命中（坐标对不对）。
2. **列表页的落定取"响应里的行集"，不取"首行可见"**：新建/更新后的目标行往往在**旧表**里也存在
   （新记录是首行），"首行可见"会在旧表上提前成立。
3. **一个缺陷的修法要同时落在产品与判据**：产品侧让离场元素不可命中（`pointer-events:none`），
   判据侧按事实落定；只做一侧，要么用户仍会点到失效面，要么判据仍靠时序。
