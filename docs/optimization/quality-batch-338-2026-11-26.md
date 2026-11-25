# 质量优化台账 b338（2026-11-26，承接 b337 挂账的**当轮闭环**）

## 1 起点与性质

- 起点：b337 终态（axum `c4952fc` / vue `ed87e42` / 根 `66a3d11`，门禁 124 把）。
- 本轮性质：福哥 2026-11-26 指令「所有任务必须在当前会话完成，不允许留到下轮」。
  b337 §4 的三项挂账**全部在本轮落地**，并把它写成 AGENTS 全局铁律 4（含"台账不再设挂账节"）。
- 门禁数 **124 不变**（本轮不新增门禁，只扩既有判据的采集面）。

## 2 三项挂账的闭环

### 2.1 大屏保存 ↔ 数据集删除：`lock:report:dataset:refs`

- **命中点**：`report_dataset_service.rs::save_dashboard:789`、`remove_dataset:518`。
- **缺陷（可构造失败序）**：保存方 `validate_chart_refs` 读到数据集存在（普通 SELECT）→
  删除方开事务扫描看板引用（看不到尚未写入的看板）→ 删除提交 → 保存方 INSERT 提交。
  终态是一块**每张图都报"数据集不存在"**的看板，而两个请求都成功。
  `layout_json` 是 JSON，数据库无法用外键表达这个引用。
- **方案比较**：
  - A. 按 `dataset_id` 分片加锁：保存侧是多数据集集合、删除侧是批量，要排序多锁才不死锁；
    且平台看板可引用任意租户数据集，分片键还得跨租户——复杂度换不到吞吐（管理面低频写）。
  - B. 全局一把写闸 `lock:report:dataset:refs`：临界区是一次校验 + 一次写入（毫秒级），
    天然覆盖跨租户引用。**取 B**。
- **修复**：`write_guard::acquire_report_dataset_refs`（3×200ms 退避 → 429，存储不可用 → 503），
  `save_dashboard` 在形态校验后抢闸（覆盖两分支的校验 + 写），`remove_dataset` 在事务前抢闸
  （覆盖扫描 + 级联 + 提交）。构造器注入 `store`（state/集成测试/单测同步）。
- **同类横向检索**：① 同一判据：全仓引用 `report_dataset` 的写入方只有这两个入口
  （`sys_report_service` / `sys_report_board_service` 不引用数据集，回码 grep 为 0）；
  ② 同一入口：`dataset_delete_blockers` 的 `scan_all`（平台看板）分支与保存侧共用同一把全局键；
  ③ 同一渲染分支：无；④ 共享工具：新增 `acquire_report_dataset_refs` 只有这两处调用。
- **判据**（真库集成）：`test_b338_dashboard_save_refuses_while_dataset_gate_is_held`
  （预占闸 ⇒ 429 + 看板行数 0 → 释放后成功）、
  `test_b338_dataset_delete_refuses_while_gate_is_held`（429 后数据集仍在 → 释放后成功）。

### 2.2 RBAC 父子关联：`lock:rbac:bind`（全局一把 + 可重入边界）

- **命中点**：`delete_posts` / `delete_role` / `delete_roles` / `delete_menu` 与三类子关联写入
  （`sys_user_post` / `sys_user_role` / `sys_role_menu` / `sys_role_field_perm`）。
- **缺陷**：删除侧的子关联预检已在事务内（M-1/R12/C-05 三次修复），但写入侧不看同一把互斥 ⇒
  「查计数=0 → 软删 → 提交」可与「插关联」交错，留下指向已删父行的孤儿绑定。孤儿不提权，
  但**静默改变**用户的授权面，且用户无法自查。
- **方案比较**：
  - A. 给关联表加外键：父行是**软删**（行还在），FK 永远满足，拦不住。
  - B. 只给删除侧加锁：写入方不受约束，交错序不变，等于没修。
  - C. 按租户/父 id 分片：批量删除可跨租户、写入方只知道父 id 集合，排序多锁 + 死锁风险；
    管理面低频写换不到吞吐。
  - D. **全局一把**（取）：临界区 = 一次事务 + 几次内存失效；分片带来的收益在管理面不存在。
    嵌套问题由"入口不得互相调用"约束（`acquire_rbac_bind` 退避后 429，不会静默死锁），
    并由形状锁逐入口钉住接线。
- **修复**：`write_guard::acquire_rbac_bind`（TTL 60s，3×200ms 退避，503 fail-closed）。
  接线 **18 个入口**：`sys_user_service`（add_user / edit_user / assign_user_roles）、
  `sys_post_service::delete_posts`、`sys_role_service`（add_role / edit_role / delete_role /
  delete_roles）、`sys_menu_service::delete_menu`、`sys_role_field_perm_service::save_matrix`、
  `scim_group_service` 六入口（create/put/patch/admin_update/admin_batch_delete/
  cleanup_user_membership）、`sys_tenant_service::add`、`sys_oauth_service::auto_create_and_bind`。
  **抢闸位置必须早于"父行存在性/归属"校验**——否则校验读到的父行在抢闸前已被删，闸等于白加
  （b337「闸只串行化写、不串行化读的时点」同形，本轮在 add_user / assign_user_roles /
  edit_role / add_role 四处纠正了初版位置）。
- **同类横向检索**：① 同一判据：写入 `sys_user_role` / `sys_user_post` / `sys_role_menu` /
  `sys_role_field_perm` 的全部服务入口——用户 3、岗位 1、角色 4、菜单 1、字段权限 1、
  SCIM 6、建租户 1、OAuth 1 = **18**；`sys_tenant_service::resolve_default_role_for_tenant`
  只在已持闸的调用链内（add_user/edit_user 的收敛、OAuth、建租户），故不在内部再抢闸
  （嵌套会 429）；② 同一入口：删除侧与写入侧共用同一把键（不是各持一把）；
  ③ 同一渲染分支：无；④ 共享工具：新增 `acquire_rbac_bind` 的调用点全部由形状锁登记。
- **判据**：
  - `test_b338_post_delete_refuses_while_rbac_gate_is_held`（429 + 岗位仍活跃 → 释放后成功）；
  - `test_b338_role_delete_refuses_while_rbac_gate_is_held`（429 + 角色仍活跃 → 释放后软删）；
  - `every_binding_writer_holds_the_gate_before_db_access`（18 入口逐条判"写锚点必须在抢闸之后"，
    带变异体 + 正控：闸在前不得误报）。

### 2.3 前端错误统计：窗口跟随列表筛选 + 来源分布同窗

- **命中点**：`stepby-vue/src/views/monitor/frontendError/index.vue`、
  `stepby-axum/src/{handler,sys_frontend_error_handler.rs, service/sys_frontend_error_service.rs,
  repository/sys_frontend_error.rs}`。
- **缺陷（两条，第二条是回码时才发现的同族）**：
  1. `statsDays` 是常量 7：页面筛 30 天，统计卡仍只统计 7 天；
  2. `stats_by_source` **不带时间条件**（建库以来全量），而旁边的趋势线是"最近 N 天"——
     同一张卡里三个数字讲三个窗口，互相矛盾时值班无法判断该信哪个。
- **为什么不需要产品确认**：默认实现取"跟随列表筛选（未选则最近 7 天）"是唯一不产生
  自相矛盾数字的选择；"来源分布与趋势同窗"更是缺陷修复，不是口径选择。超过 366 天由后端
  400 拒绝（**不静默截断**：静默改窗口比报错更坏）。
- **修复**：
  - 后端：`stats_by_source(begin, end, tenant_scope)`、`stats_daily_errors(begin, end, ...)`
    （SQL 加 `create_time <= ?`，PG 占位符 `$3` 租户）；`get_stats(days, range, tenant_scope)`
    统一算窗口；handler 新增 `beginTime/endTime`（与 `days` 二选一，只给一端 **400**
    `error.frontend_error.range_partial`，倒挂/超 366 天 400 `range_invalid`）；
  - 前端：`statsWindowOf(range)` 纯函数（非法日期回落默认窗口、闭区间天数、
    `YYYY-MM-DD ~ YYYY-MM-DD` 文案）；`useWidgetLoad` 的 fetcher 传区间；
    `watch(dateRange)` 触发重取（与自动刷新共用同一实现）；卡片文案按窗口显示区间或天数。
- **同类横向检索**：① 同一判据：全仓"统计卡天数常量"只有 `frontendError` 一处
  （`grep statsDays` 仅本页）；② 同一入口：`stats_by_source` / `stats_daily_errors` 的调用方
  只有 `get_stats`（回码 grep）；③ 同一渲染分支：`audit-dashboard` / `CacheOverview` 的
  统计卡不接列表筛选（它们没有筛选器），不属同类；④ 共享工具：无。
- **判据**：后端 `it_stats_window_follows_explicit_range_and_by_source_uses_same_window`
  （窗口外那条不计入来源分布、日期轴覆盖闭区间、倒挂 400、默认 7 天含今天）；
  前端 `statsWindow.test.ts` 9 例（纯函数 + 接线锁 + 两条变异：删 `watch(dateRange)`、
  去掉区间传参都必须被抓）。

## 3 规则与记忆

- `AGENTS.md` 全局铁律新增 **第 4 条「当轮闭环」**：不允许挂账到下一轮；不确定时先回码取证 →
  比较至少两条方案 → 取结构上不可再犯的那条；确有产品歧义则当轮给默认实现（现状等价）+
  可配置/可回退开关；台账不再设"挂账"节，收尾第二问 = "挂账清零了吗？"。
- `MEMORY.md` 同步：RBAC 闸的接线面与"抢闸必须早于父行校验"、统计窗口同窗口径。
- **b337 台账 §4 标题改写说明**：原标题 `## 4 挂账（有意留到下一轮，附翻案/落地条件）`
  改为 `## 4 挂账（b338 当轮已全部闭环——本节保留为承接记录）`——因为铁律 4 起"挂账留到
  下一轮"不再合法，三项均在本轮落地（逐项闭环结论已就地追加）；保留本节是为了留下
  "为什么当时判为可挂账、后来怎么闭环"的可追溯记录，不是删掉。
- 同批修掉 `doc_delta` 抓到的标题静默消失（R1）：改写标题必须在当批台账新增行里交代原行。

## 4 验证断面

- **backend 全量 lib**：`cargo test -j 4 --workspace --lib` → **2645 passed / 0 failed / 1 ignored**
  （起点 2638；本轮 +7：RBAC 行为 2、形状锁 1、正控 1、数据集行为 2、统计区间 1）。
  governance 15 / migration 0 独立二进制同批绿。
- **frontend 全量 vitest**：**344 文件 / 3156 例**（起点 343 / 3147；+1 文件 `statsWindow.test.ts`，
  +9 例）。变化面复跑 10 文件 75 例全绿。
- **clippy / fmt / vue-tsc / eslint**：全 0。
- **全门禁 124 把**：**PASS 116 / FAIL 0 / UNRUN 8**（8 把 UNRUN 与 b337 同因：
  活服务/测试账号/新鲜 e2e 断面）。
- **收口期抓到的两次红**（都是判据在起作用，不是放宽）：
  1. `fmt`：新增的 18 条形状锁数组未格式化 → `cargo fmt` 后复跑 PASS；
  2. `prettier` + `prettiersynth`：新文件未格式化，且棘轮自检要求"不合规文件必须在
     git 跟踪面里"（未跟踪的新文件直接判红）→ `prettier --write` 后复跑 PASS；
  3. `docdelta`（R1 标题静默消失）：b337 §4 标题改写未在本批新增行交代 → 在 §3 补交代后 PASS。

## 5 终态（回填）

- 三仓提交：axum `eee6942`（22 文件：两把写闸 + 18 入口接线 + 统计区间 + 7 例测试）、
  vue `c7f8e62`（6 文件：统计窗口纯函数 + 接线 + i18n + 9 例）、根仓 `91362a2`
  （AGENTS 铁律 4 + CHANGELOG + b337/b338 台账 + 双 gitlink）；门禁数 124 不变。
- 提交后：`eolcheck` / `recover` / `tenant` PASS；`dangaudit` 首跑红（lint-staged 备份
  `a0bd011`，树哈希与 HEAD 相同 + diff 空 → 并入 `refs/archive/lint-staged-backups`
  （tip `994c712`）→ dispositions 登记完整 sha → `--update-baseline`）→ 复跑 PASS。
- 承接：b337 §4 三项挂账已在本轮全部闭环（逐项结论就地追加）；本轮无新增挂账。
