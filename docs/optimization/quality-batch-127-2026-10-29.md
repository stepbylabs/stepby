# 质量批次 b127（2026-10-29）——批量语义、读路径往返与"选中态由谁保管"

> 档位：**增量轮**（全量轮为 b130；本轮只跑本批产生变化的判据 + 影响面 + 收口静态/数据面）。
> 主题三条：① 同一份事实被读两遍（N+1），② 批量操作的部分成功被报成失败，③ **一个被双向证伪的
> 前端假设**，以及它掩盖的真缺陷（`:data` 内联表达式让任何重渲染清空选中态）。

## 1. 立项（先量后写）

### 1.1 SCIM 组管理端列表每行两条 COUNT（N+1）

`stepby-axum/src/service/scim_group_service.rs::admin_list` 原实现对分页后的**每一行**发两条
`SELECT COUNT(*)`（成员数、绑定数）：一页 100 行 = 1 次查行 + 200 次往返。更麻烦的是语义：
"行已查出、计数查询失败"会让整页 500，而前半段工作全部作废——**同一份事实读两遍不增加任何保证，
只增加失败面**。同文件的 `admin_detail` 早就是"一次取成员 + 一次取绑定"的批量形态，列表是唯一例外。

### 1.2 批量删除是"逐条删、首错即中断"的静默部分成功

`admin_batch_delete` 原先 `for id in ids { self.admin_delete(id, operator_tid).await?; }`。
`DELETE /system/scimGroup/{g1},{g2},<不存在>` 会先把 g1/g2 真删掉，再因为第三个 404 返回失败：
使用者看到"失败"，**数据已经部分消失**，响应里也看不出哪几个已被删。同仓
`sys_dict_service::delete_dict_types` 的批量语义是"任一不存在 ⇒ 整体拒绝、零删除"——
同一个仓里的"批量删除"只能有一种语义。

### 1.3 WebHook 事件键校验把一次保存变成 N 次往返

`sys_web_hook_service::validate_subscribed_events` 原先对每个键查一次目录。N 个订阅键 = N 次查询；
逐键查还让"停用/未知"的判定与目录快照之间产生 N 个时间断面。改为一次 `is_in` 批查 + 按**输入序**判定，
三条既有语义逐条保留：只报首个违规键、空串在同一序位上优先于"未知键"、`extra_allowed`（存量豁免）
优先于目录 enabled。

### 1.4 前端多选选中态：一个被双向证伪的假设，与它掩盖的真缺陷

初始假设是"缺 `row-key` ⇒ 选中态丢失"，据此给两个页面加了 `:row-key`。两条独立证据把它证伪：

- **源码**：`element-plus/es/components/table/src/store/index.mjs::setData` 依次判
  `reserveSelection`（无则 `assertRowKey`）→ `if (reserveSelection) … else if (dataInstanceChanged)
  clearSelection(); else cleanSelection()`。**row-key 不参与 `dataInstanceChanged` 分支**——
  数据换了实例就是无条件清空。
- **真机**：只加 `:row-key` 后 F151 的"切搜索面板后选中态仍在"读 `checkedRows=0, enabled=false`。

同一份源码还否掉了第二条候选修法 `reserve-selection`：它跳过 `cleanSelection`，会**保留已消失行的键**
（陈旧键），而 b127 刚把批量删除改成原子的——不可见的历史 id 会让整批被拒，且用户在界面上无法取消勾选。

真缺陷是另一个：`views/monitor/online/index.vue` 的
`:data="onlineList.slice((pageNum - 1) * pageSize, pageNum * pageSize)"` **每次重渲染都产出新数组**
⇒ 父组件任意一次重渲染（切搜索面板、`loading` 翻转、取数完成）都触发 `dataInstanceChanged`
⇒ 选中态被静默清空、批量按钮变灰。全仓扫描 `:data` 内联表达式**仅此 1 处**（其余列表页都是稳定引用）：

```
src\views\monitor\online\index.vue:68: onlineList.slice((pageNum - 1) * pageSize, pageNum * pageSize)
total 1
```

## 2. 实施

### 2.1 后端：两处读路径批量化

- `admin_list`：先取本页行，再对这批 `group_id` 各做**一次**分组聚合
  （`select_only().column(group_id).column_as(Expr::col(group_id).count(), "cnt")…group_by`），
  结果落 `HashMap<i64,u64>` 再逐行查表。新增私有辅助 `group_counts<E: EntityTrait>`。
  `is_in` 只限扫描面（映射只按本页 id 取值，去掉它结果一样但会扫全表）——注释写明，防下一次"顺手删冗余"。
- `validate_subscribed_events`：新增 `SysWebhookEventRepository::find_by_event_keys(&[String])`
  一次 `is_in` 批查，循环里**只做判定**、不再访问数据库；错误仍只报输入序首个违规键。
- `admin_batch_delete`：**一个事务内**先全量校验（存在 + 未软删 + `tenant_allowed` 租户谓词），
  缺任何一个 ⇒ 汇总全部缺失 id、排序后一次性点名 `Group not found: {list}` ⇒ 整批拒绝、零删除；
  全部合法才逐条 `teardown_group`。入参先去重保序（`?ids=5,5` 只拆一次、错误点名不重复）。

### 2.2 前端：切页数组做成 computed

`pagedOnlineList = computed(() => onlineList.value.slice(...))`：三个依赖（`onlineList` / `pageNum` /
`pageSize`）不变时返回同一引用 ⇒ 表格的 `data` watcher 不触发 ⇒ 走 `cleanSelection()` 按行对象引用
保留仍在本页的行。注释里写明 EP 的两个分支与 row-key 不参与哪一个，避免下一个人再按旧假设改回去。
`system/scimGroup` 页的 `:row-key` 一并撤除（该页 `:data` 是稳定引用，加它不解决任何问题）。

### 2.3 判据

- 后端新增 3 条：`scim_group_admin_list_counts_are_correct_for_every_group`（每个组计数正确、
  零成员显式 0、与详情同源）、`scim_group_batch_delete_is_atomic_and_names_missing_ids`
  （混入缺失 id ⇒ 404 且点名、两条都在；合法批 ⇒ 真删；重复 id 只拆一次）、
  `subscribed_event_keys_are_validated_in_one_batch_preserving_input_order`（6 组：规范化保序、
  停用键点名、存量豁免、多个未知键只报首个、空串与未知键的**序位**判定、空列表 = 订阅全部）。
- 前端重写 F151（`main.mjs`）：① 页面可达 ② 至少 1 行 ③ 勾选首行 ⇒ 批量按钮可用
  ④ **切搜索面板（纯 `v-show`，不发请求）**：切换必须**自证落地**（面板可见性翻转）且选中态仍在
  ⑤ 对照组：取消勾选 ⇒ 按钮变灰。刻意不用"刷新"作触发——刷新会合法地换掉行对象，
  无法区分"被清空"与"行确实没了"。

## 3. 盘上变异（每条各自转红，未波及另一条腿）

| 变异 | 改法 | 预期红 | 实测 |
|---|---|---|---|
| A 原子性 | `admin_batch_delete` 退回"逐条删、首错即中断"（各自一个事务） | 只红原子性用例 | `integration_tests::scim_groups::test_scim_group_batch_delete_is_atomic_and_names_missing_ids` FAILED（`src/integration_tests/scim_groups.rs:691` 混入缺失 id 后 g1/g2 已被真删）；计数用例 **ok**；MUTA_EXIT=101 |
| B 计数 | 两张表的聚合并列互换（成员数↔绑定数） | 只红计数用例 | `test_scim_group_admin_list_counts_are_correct_for_every_group` FAILED（`成员计数: {"bindingCount":2,"memberCount":1…}`）；原子性用例 **ok**；MUTB_EXIT=101 |
| C 序位 | 校验循环改 `keys.iter().rev()`（批查保留，只打乱序位） | 只红序位用例 | `subscribed_event_keys_are_validated_in_one_batch_preserving_input_order` FAILED；同批 23 条 webhook 用例全 **ok**；MUTC_EXIT=101 |
| D 前端 | `:data` 改回内联 `onlineList.slice(...)` 并重建产物 | 只红 F151 ④，⑤ 仍绿 | ④ FAILED（`toggled=true, wasVisible=true, checkedRows=0, enabled=false`）、⑤ ✅、①②③ ✅（`/tmp/b127_f151_mut.log`，入口 `index-BtejyvBH.js`） |

还原：A/B 用同一份 `cp -p` 备份还原后 `diff -q` 逐字节相同；C 同法并 `touch` 到当下（Rust 侧纪律）；
前端还原 `cp -p`（保留 mtime）+ **重建产物**，再取权威读数。

## 4. 验证读数（最终字节）

- 后端全量 lib：**1819 passed / 0 failed / 1 ignored**（`cargo test -j 4 --lib`，`/tmp/b127_libtest_final2.log`；
  相对 b126 的 1816 **+3**，逐条 = §2.3 的三条新用例）。
- `cargo clippy --all-targets -- -D warnings` **EXIT=0**（`/tmp/b127_clippy.log`）；
  `cargo fmt --all -- --check` **EXIT=0**（先应用 rustfmt：它只重排了 `scim_groups.rs` 的调用实参换行，
  `/tmp/b127_fmt.log` 逐处可见）。
- 前端单测：**200 文件 / 1949 例 EXIT=0**（`Test Files 200 passed (200)` / `Tests 1949 passed (1949)`
  由 runner 给，`/tmp/b127_vitest.log`；与 b126 逐数相同——本批曾写一把 `tableSelectionRowKey.guard.test.ts`
  （201/1953），前提被证伪后连同两页 `:row-key` 一起撤销，故净 0）。
- 前端类型/静态：`vue-tsc --noEmit` **EXIT=0**（`/tmp/b127_vuetsc2.log`）；
  改动文件 `eslint` **EXIT=0**（`/tmp/b127_eslint2.log`、`/tmp/b127_eslint3.log`）；
  `perf-budget` **10/10**（首屏 432.1/480KB、CSS 34.9/40、全部 JS 1876.8/1950、两枚哨兵 0，
  `/tmp/b127_perf.log`）+ 自检 **23/23**（`/tmp/b127_perf_synth.log`）。
- 受影响 main 判据（F92 / F101 / F118 / F119 / F151）= **29 断言 / 29 通过 / 0 失败 / 3 SKIP**
  （提交前格式化之后的权威轮 `/tmp/b127_main_final.log`，入口 `index-DUP8DtQ4.js` / 161,886 字节，
  段首预检"新鲜且与服务一致"；同数同结论的钩子前一轮为 `index-CsAbsieR.js`，`/tmp/b127_main_subset3.log`；
  F92 3 + F101 13 + F118 3 + F119 1 + F151 5 + F0 自检 1 + 3 SKIP = 29；三条 SKIP 全是 SCIM 前置
  ——无 `SCIM_BEARER_TOKEN`、无组数据行，与 b103/b105 同因，不是本批引入）。
  F151 在该轮 **5/5 全绿**（④ `toggled=true, wasVisible=true, checkedRows=1, enabled=true`）。
  ⚠ 这一把前有两次 `EXIT=2` 被**新鲜度闸**拦下：第一次是后端 `scim_group_service.rs` 比 exe 新 8.9 分钟
  （注释补充之后未重建），第二次是前端 `online/index.vue` 比产物新 1.0 分钟（同一处注释）。
  两次都按"重建 + 重启 + 复跑"处置，闸本身是对的。
- deep 定点：`M76`（SCIM 组 API + 页面）= **11✅ / ❌0 / 12.6s**（`/tmp/b127_deep_m76.log`）。
- a11y 两条受影响路由（`/monitor/online`、`/system/oauth/scimGroup`）各 **10/10**、
  `A11Y_EXIT=0`（`/tmp/b127_a11y_online2.log`、`/tmp/b127_a11y_scim2.log`）。
  ⚠ 首跑两条都红在 `__setup__`：MSYS 把 `--route=/monitor/online` 改写成
  `C:/Program Files/Git/monitor/online`，加 `MSYS_NO_PATHCONV=1` 后正常——红在启动方式，判据没坏。
- 静态/文档面：`mdtable` / `headingsynth` / `heading` / `docnumsynth` / `docnum` / `recover` /
  `assertscan` / `flagdisc` / `nclaimsynth` / `nclaim` / `pcdisc` **11 项 PASS**
  （`/tmp/b127_gates_static_final.log`，7s；`docnum` 与 `docnumsynth` 是本批改了 AGENTS/TESTING/基线
  之后必须重跑的那两把）；
  ⚠ 首轮 `assertscan` 曾红 **+1**——本批新写的 F151 ⑤ 用了 `catch(() => true)`，
  已按根修成"读不到就继续轮询、轮完仍未知即判红"，复跑 0 处，`/tmp/b127_assert2.log`）。
- **提交前格式化之后的最终字节复跑**（㊲：先手跑钩子要做的事 —— `prettier --write` 改写了
  `online/index.vue` 与 `tests/e2e/main.mjs`、`eslint --fix` 无改动 ⇒ 重建 `build:embedded`
  （入口 `index-DUP8DtQ4.js`）+ `sync:embedded`（1021 文件 / 0 `.map`）⇒ 在最终字节上重跑）：
  `vitest` **200 文件 / 1949 例** EXIT=0（`PASS 8 / FAIL 0 / UNRUN 0`，49.7s）、`vue-tsc` / `eslint`
  EXIT=0、`perf-budget` **10/10**（首屏 432.1/480KB、CSS 34.9/40、单图 126.4/140、两枚哨兵 0）
  且自检 **23/23**、`assertscan` / `mdtable` / `freshsynth` PASS（`/tmp/b127_gates_front_final.log`）、
  main 子集 29/29（`/tmp/b127_main_final.log`，F151 ④ `toggled=true, checkedRows=1, enabled=true`、
  ⑤ `enabled=false`）。
- 后端族：`cargo fmt --all -- --check` EXIT=0、`clippy --all-targets -- -D warnings` EXIT=0、
  `docgate` PASS（82.9s）、`cfgparity` / `cfgparitygate` / `prodsynth` / `hygsynth` / `ifletsynth` /
  `hygqualified` / `rusthyg` **7 把 PASS**（`/tmp/b127_gates_backend.log`）、
  `tenant --full --gate` PASS（`/tmp/b127_tenant.log`）。
- backendlog / operlog：**诚实 UNRUN（EXIT=2）**——本批是增量轮，判定窗口 `09:39–09:44Z` 与最近一次
  deep 全量轮自证窗口（`2026-10-28 18:58–19:48Z`）**不相交**，按 `dataset-window.mjs` 的口径闸本轮不作数。
  窗口内的读数如实记录：后端 136 条（INFO 130 / WARN 6，6 条全部已登记、未登记 0、非 tracing 行 0、
  允许表未命中 14、整机停顿 0）；操作 5 条 / 失败 1 / 已登记 1 / 未登记 0（`/tmp/b127_backendlog.log`、
  `/tmp/b127_operlog.log`）。

## 5. 文档与基线

- `AGENTS.md`：前言新增第 60 条（批量语义只有一种 / N+1 两种形态 / `row-key` 不参与
  `dataInstanceChanged` / 负结论要连守卫一起撤 / `assertscan` 抓到我自己新写的 `catch-true`）；
  六行基线刷新（main features 150→**151**、后端 lib 1816→**1819**、vitest 与 deep/a11y 追加本批段落、
  门禁电池行追加本批段落）。
- `TESTING.md`：lib 基线 1816→**1819**、vitest 段落追加本批说明（净 0 并给出原因）。
- `docs/optimization/current-baselines.json`：`main.features` 150→**151**、`backend.libPassed` 1816→**1819**；
  `source` 追加 b127 段落。`main.checks`（1288）/ deep / a11y / frontend / gates 均未变。

## 6. 悬挂审计与提交面

- **提交前截面**：`dangsynth` PASS（6.7s）/ `dangaudit` PASS（6.1s，`✅ 无新增不可达提交`，
  归档段 63 枚逐枚 `rev-list` 核对）；`/tmp/b127_dang_pre.log`。
- **三仓提交与树哈希**（㊲：`git add` 之后 `TB=$(git write-tree)`，提交后取 `HEAD^{tree}` 逐字符比）：

  | 仓 | 提交 | `TB` = `HEAD^{tree}` |
  |---|---|---|
  | `stepby-axum` | `c838c4c` | `23e38d6be285ea7639be5057804654f4a9e6f95d` ✔ |
  | `stepby-vue` | `dc18341` | `19ca69afc31a5c1ed849c8ea95bca52c5eb0cb97` ✔ |
  | 根仓 | `3a12b22` | `585759a9727fbb4b89ebb95a26b41f048a7ae4e4` ✔ |

  `stepby-vue` 的钩子在提交里打出了 `✔ prettier --write` / `✔ Done staging changes from tasks!`，
  而树哈希一字未变 ⇒ **钩子这一轮没有改写已暂存字节**（不是靠"我先手跑过格式化"推断）。
- **悬挂备份处置**：钩子留下 `f1d2d818a68268ac77c7dc877b43914042f61bc1`（`WIP on main: a336c2b`，
  双父 = HEAD + index，`git stash create` 形状）。定性用的是最便宜且最强的那把尺：
  `^{tree}` = `19ca69a…` = 提交前 `write-tree` = 提交后 `HEAD^{tree}`，`git diff --name-only f1d2d81 HEAD`
  **0 文件** ⇒ 结构上不可能携带未提交内容。
  `git commit-tree HEAD^{tree} -p 3b51c74 -p f1d2d81` ⇒ 归档 tip `af7a40f`，
  `refs/archive/lint-staged-backups` 前移，`archived` **63 → 64 枚**逐枚核对。
- **登记通道**：证据写进 `dispositions`（64 → 65 条）后 `--update-baseline` 打印
  「ℹ 归档事实待登记：stepby-vue 1 枚（首枚 f1d2d818a）⇒ 本轮由 archived 段的自动并集写入」并落盘；
  复跑三仓 **0 枚新增**、`✅ 无新增不可达提交`（`/tmp/b127_dang_final.log`）。
  仍剩的 1 枚 `b4cf85f` 是 b119/b120 已登记的归档提交（`archive: 7d27dcb …`），非本批新增。
- 基线文件与本节自身的改动随**补记提交**（根仓第二笔）落盘，`TB` 与 `HEAD^{tree}` 同样逐字符比对。

## 7. 待处置 / 已知限制

- **N-127-A（待裁定）**：`monitor/online` 的自动刷新（`useAutoRefresh`，默认 0 = 关）一旦开启，
  取数会整体换掉行对象 ⇒ 选中态清空。两条候选：`reserve-selection`（陈旧键不可见；该端点是非原子
  部分成功语义，只会在 `failed` 里出现不可撤销的项）或自研"刷新后按键回填仍存在行"。本轮不做：
  当前语义（列表是权威、勾选只对当前页有效）诚实，且不会产生用户无法取消的勾选。
- **N-127-B**：批量删除的去重保序用 `Vec::contains`（O(n²)）；`ids` 上限由 handler 卡在 200，
  最坏 2 万次比较可忽略。若上限放宽须改 `HashSet` + 保序容器。
- **N-127-C**：运行实例未启用 SCIM（`stepby-axum/.env` 无 `SCIM_BEARER_TOKEN`），库内
  `sys_scim_group` 0 行、`sys_web_hook` 0 行 ⇒ 本批两条后端链路的**端到端**证明由集成测试承担
  （同一 `router + handler + service + 真库`，经 HTTP 端点驱动）；线上探针只验到"路由/鉴权面"
  （`POST /system/scimGroup` 无此路由 ⇒ 回落到 SPA 首页，这一条本身已记在探针输出里）。
- **N-127-D**：row-key 的负结论必须与"该页 `:data` 是否稳定"一起读——**不是**"所有多选表都该加 row-key"，
  也**不是**"row-key 无用"（`cleanSelection` 有 row-key 时按键匹配，行对象被替换但键未变时能保留）。
  本批不新增全仓形状锁：前提不成立时的守卫就是每轮产出噪声的负资产（AGENTS ⑯(c)）。
