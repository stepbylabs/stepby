# 质量批次 b309（2026-11-24，第 80 轮·变化面轮）

起点：根仓 `4972f41` / axum `9bc8951` / vue `c63a212`（b308 终态），三仓干净，悬挂 23 枚历史归档。
本轮目标：结清 b284 起的挂账（LIKE 转义族）+ 三路深审的高价值项。

## 1 立项与处置总表

| 编号 | 级别 | 项目 | 来源 | 处置 |
| --- | --- | --- | --- | --- |
| B1 | P1 | 62 处模糊搜索「转义了却从不声明 ESCAPE」；裸 SQL 用反斜杠转义（MySQL 语法错误） | b240/b284 挂账 | 落地 |
| B2 | P1 | 5 处 VO 把 UTC 库值裸格式化成"本地串"；4 处 `Expr::current_timestamp()` 交给 DB 会话时区 | 后端深审 | 落地 |
| B3 | P1 | 会签/或签聚合判定无互斥 ⇒ 两行同时通过时节点永不收敛 | 后端深审 | 落地 |
| F1 | P1 | 授权/取消授权选择器跨页勾选静默丢失（少授权、少撤销） | 前端深审 | 落地 |
| F2 | P2 | AI 面板历史在请求**之前**刷新 ⇒ 刚问的一条永不在列表 | 前端深审 | 落地 |
| — | — | 表单长度上限（scimGroup/task/job） | b284 挂账 | 复核闭合（见 §4） |
| — | — | 缓存页 5000 键静默截断 / 分片上传取消 / 归档孤儿对象 | b284 挂账 | 维持挂账（见 §6） |

## 2 B1：LIKE 转义族（跨方言搜索失效 + MySQL 语法错误）

### 2.1 机理

`common::like_escape` 转义 `%` 与 `\`，但 62 处调用形如
`.like(format!("%{}%", like_escape(x)))` —— **只转义、不声明 ESCAPE**。

- MySQL / PostgreSQL：LIKE 默认转义符恰好是 `\`，所以"看起来正常"（这也是它活了这么久的原因）。
- **SQLite（默认零依赖部署档）没有默认转义符** ⇒ `\%` 被解析成"字面反斜杠 + 任意串"。
  搜 `50%` 命中 0 行；搜 `sys_user`（下划线是单字符通配符，旧实现刻意不转）会命中 `sysXuser`。
  即：**默认部署档上"转义"反而让搜索失效**。

裸 SQL 侧还有第二个方言坑：`gen_table` 的 `information_schema` 探测写 `ESCAPE '\'`
（Rust 字面量），MySQL 把 `\'` 当转义引号 ⇒ 字面量未终止 ⇒ **语句语法错误**，
代码生成页的搜索在 MySQL 档必 500。

### 2.2 修法（单一事实源 + 成对构造）

- 新增 `LIKE_ESCAPE_CHAR = '!'`：三方言都无需引号转义，裸 SQL 与 sea-query 两条路径可共用。
- `like_escape` 改为转义 `!` `%` `_`（顺序：先 `!`，否则补出来的转义符被二次转义）；反斜杠不再转义
  （`ESCAPE '!'` 下它是普通字符，搜 `C:\temp` 现在能按字面命中）。
- 新增 `like_contains(q) -> LikeExpr`：**转义与 `ESCAPE` 一次成对生成**，61 处调用点（34 文件）全部收编。
- `global_search_service` 的私有反斜杠转义副本删除，改调 `like_escape` + `LIKE_ESCAPE_CHAR`
  （同一契约两份实现＝改一处必漏一处）。
- 裸 SQL 8 处 `ESCAPE '\'` → `ESCAPE '!'`，`'\_cf\_%'` → `'!_cf!_%'`。

### 2.3 判据（三把，均可证伪）

1. **跨方言渲染锁** `like_contains_renders_escape_in_all_dialects`：三种方言渲染都必须含
   `ESCAPE '!'`，且不得出现 `ESCAPE E'\\'` / `ESCAPE '\\'`。
2. **SQLite 运行态锁** `literal_wildcards_match_only_themselves_on_sqlite`：真跑 SQL，
   搜 `50%` 只命中 `50%`、搜 `sys_user` 只命中 `sys_user`、搜 `sys!user` 命中自身；
   **带反证**——同一模式去掉 ESCAPE 子句必须命中 0 行（证明判据不是恒真）。
3. **形状锁**（`sys_webhook_event`）升级：`.like(` 实参含 `format!` 却不用 `like_contains` 一律判红；
   新增「裸 SQL 不得用反斜杠转义」判据，采集面扩到**全部生产文件**（不只 repository/service）。
   自检双向：两种源码写法（`'\\'` 与 raw `'\'`）都要被抓、`'!'` 必须放行。

### 2.4 变异实证

- 把 `sys_config.rs` 一处改回 `format!("%{}%", like_escape(name))` ⇒ 锁点名该文件与整行。
- 把 `gen_table.rs` 一处 `ESCAPE '!'` 改回反斜杠 ⇒ 锁点名胜出文件。
- 首次变异误命中**注释行**未判红——这实证了 `Comments::Blank` 口径生效（注释不参与判定）。

### 2.5 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 同一判据 | `like_escape(` / `ESCAPE` | 61 处已收编；`data_rule_service` 的 LIKE 是管理员编写的**有意通配符**，入白名单带理由；`sys_user::map_user_custom_scope` 的 `Op::Like` 同为授权者编写，不转义（注释说明） |
| 同一入口 | `.like(` 全仓 | 无残留 `format!` 形态；`global_search` 私有副本已删 |
| 同一渲染分支 | 裸 SQL `ESCAPE` | 8 处全改；判据扩到全部生产文件 |
| 共享工具调用方 | `like_escape` / `like_contains` | 改共享函数 ⇒ 全量 libtest（见 §5） |

## 3 B2：时间口径两族（UTC 裸串 / DB 会话时区）

### 3.1 VO 显示型时间：b288 锁只认 `.to_string()`

`format_utc_naive_local` 是显示型字段的既定口径（库值 UTC → 本地墙钟），但 b288 的锁只匹配
`.map(|t| t.to_string())`，看不见同族的 `.map(|t| t.format("%Y-%m-%d %H:%M:%S"))`
（默认格式恰好与 `to_string()` 相同，输出同一个 UTC 裸串）。5 处漏网：

- `sso_service`（`consented_at`、client `create_time`）
- `sys_pat_service::fmt_dt`（PAT `expires_at` 等整组 VO）
- `sys_report_board_service`（看板 `create_time`/`update_time`）
- `sys_job_service::calc_next_valid_time`（`find_next_occurrence` 给的是 UTC 瞬间）

修法：新增 `format_utc_naive_local_opt`（`Option` 透传，让"空值分支"不必各写一遍），5 处收编；
`calc_next_valid_time` 显式 `with_timezone(&Local)`。判据扩到第二种形态（逐条比对闭包变量名，
避免无反向引用误报），并保留"生产段"切分（测试夹具不参与）。

### 3.2 `Expr::current_timestamp()`：同一危害的第二个入口

`naked_sql_time_source_banned_across_production_code` 只认「同一行有 DML 关键字」的裸 SQL 文本；
`sys_flow_task` 4 处审批写用 `Expr::current_timestamp()`，渲染出来**就是** `CURRENT_TIMESTAMP`，
在 MySQL/PG 上按会话时区求值（+08 部署差 8 小时），与全项目「UTC 落库」契约冲突，
且审批时间参与 SLA 截止比较。

修法：4 处改 `Expr::value(now_naive())`；判据新增 `expr_db_clock()`（`current_timestamp/current_date/
current_time` + `cust("CURRENT_TIMESTAMP")`），自检双向（表达式形态必抓、显式绑定不得误报）。

## 4 B3：会签聚合的互斥（跨任务行竞态）

`approve_or_reject` / `countersign_del` 都是「改本行 → 读同节点全部行 → 判节点是否完成 →
写单据投影」的复合决定，b284 只把它收进了同一事务，**没有互斥**。两个审批人各自的 task 行不同：

- MySQL（RR 快照）/ PG（语句快照）下，双方都读不到对方刚写的 `approved`
  ⇒ 双双判"节点未完成" ⇒ **节点永不收敛、单据停在 pending 且无待办**（W-9 巡检只告警不回写，不可自愈）。
- SQLite（单写者 + 单连接池）会把两个事务串行化 ⇒ **测试环境结构上不可能复现**，
  这正是它长期没被发现的原因。

修法（b129 纪律）：`common::write_guard::flow_act_key(tenant, biz_type, biz_id, round)` 按**单据**分片
（按任务行分片等于没互斥），两个入口拆成「闸外壳 + `_locked` 实现」，闸覆盖整个事务窗口，
TTL 30s（RAII 守卫提交后立即释放）。`SysFlowService` 接入 `store`（两处构造点同步）。

判据：
- 结构锁 `flow_act_entries_are_wrapped_by_document_write_guard`：两个入口的函数体必须同时含
  `flow_act_key(` / `with_write_guard(` / `_locked(`（删掉闸即红；SQLite 上无法用行为测试证伪，
  故只能钉结构，理由写在用例注释里）。
- `flow_act_key` 分片单测：同单据同键、跨租户/业务键/轮次必须不同键。
- 既有 `test_flow_concurrent_approve_exactly_one_wins` 更新契约：落败者从"只能 400"改为
  「400（已被处理）或 429（写闸繁忙）」，真正的不变式是**恰一个成功**。

## 5 F1：选择器跨页勾选丢失（静默少授权/少撤销）

`role/selectUser.vue`（给角色授权用户）与 `role/authUser.vue`（批量取消授权）都设了 `row-key`
却没有 `reserve-selection`：翻页/搜索后 Element Plus 清空选中集，而提交只带当前页的勾选。

- 场景：第 1 页勾 3 人 → 翻到第 2 页再勾 1 人 → 确定。实际只授权 1 人，提示"成功"，**无任何反馈**。
- 修法：两处加 `:reserve-selection="true"`；`selectUser.show()` 增加 `clearSelection()`
  （b135 只清 `userIds` 不够——表格内部状态才是选中集的真实来源，刷新后会再发一次
  `selection-change` 把它们塞回来）；`authUser` 单条/批量取消成功后同样清空
  （保留选择下已撤销的行会一直留在选中集）。
- 同类横查：35 个 `type="selection"` 表格中 30 个无 reserve-selection。逐一判定：
  **列表页的批量操作以当前页为作用域**，翻页后工具栏计数与勾选同降（`useCrudTable` 的
  `ids.length` 门控按钮），属可见约定；**只有"选择器"语义（选中集就是提交载荷）的两处是静默的**，
  已修。`user/authRole.vue` 早有 reserve-selection（本轮复核一致）。

## 6 F2 + 复核闭合与维持挂账

- **F2 落地**：`ai/panel` 的 `ask()` 在 `aiChat` **之前**调 `loadHistory()`，读到的是"本次提问入库
  之前"的快照 ⇒ 刚问的一条永不在列表。改为 `finally` 里刷新（失败记录同样入库，成功/失败都刷）。
- **复核闭合（原判缺陷不成立或已修）**：
  - 表单长度上限：`monitor/job` 的 `jobName` 已有 `:maxlength="64"`；`scimGroup` 编辑弹窗只有
    只读字段（`displayName`/`externalId` disabled）⇒ 无输入面，无需封顶。
  - 列表页「失败仍有旧数据且无提示」：与 ai 面板的 `useWidgetLoad` 陈旧横幅不同，
    CRUD 列表的请求失败统一经 `errorHub.report` 弹错（`utils/request.ts` 逐一分支），
    不是静默；行内横幅属可选增强，不立项。
- **维持挂账**（附理由，见 §8 未立项）：
  - 缓存页 5000 键静默截断：需后端返回 `truncated` 契约（跨端 API 变更），单独立项。
  - 分片上传取消：需 `AbortSignal` 贯穿 init/part/complete + 取消后分片清理，产品能力缺口。
  - 归档对象孤儿：上传成功而事务失败时无补偿删除，需与 W4 同族的补偿任务设计。

## 7 验证

- `cargo fmt --all` 干净；`cargo clippy --all-targets --all-features -- -D warnings` **0 warning**。
- 全量 libtest：见 §9 实测（本轮改了共享工具 `common/mod.rs`、`datetime.rs`、`write_guard.rs`
  ⇒ 按 AGENTS 触发全量）。
- 变化面：`common::like_escape_tests` 8/8、`common::datetime` 35/35、
  `repository::sys_webhook_event` 4/4、`service::global_search_service` 6/6、
  `service::sys_flow_service` 20/20、`integration_tests::flow` 53/53。
- 前端：`vue-tsc --noEmit` 0。
- 门禁子集：见 §9。

## 8 未立项（逐条理由）

- 深审「4 个独立 COUNT 合成一次聚合」：收益是 4 次往返变 1 次，属性能优化；
  现状无正确性问题，且改动会在统计口径上引入风险，留性能专项。
- 深审「合规报告 anomalies 未按时间窗过滤」：需先确认产品口径（异常清单是"窗内"还是"全量参考"），
  口径未定前改动可能把正确行为改错，挂账待确认。
- 深审「列表失败仍有旧数据」：已由 `errorHub` 承担用户可见反馈（见 §6）。

## 9 终态

- 提交：`8f157d8`（fix(search,b309)）；其中 `common/mod.rs` / `write_guard.rs` /
  `sys_flow_service.rs` 因与 b310 同文件，先随 `2adf53a` / `a0406eb` / `9957fe9` 入库。
- 全量 libtest：**2564 passed / 0 failed / 1 ignored**（b310 开始时实测，b309 变更全在其中）。
- 变化面：`common::like_*` 8/8、`common::datetime` 35/35、`repository::sys_webhook_event` 4/4、
  `service::global_search_service` 6/6、`integration_tests::flow` 53/53。
- 遗留（b310 结清）：缓存页截断契约、分片上传取消、归档孤儿补偿——见
  `quality-batch-310-2026-11-24.md` §2。
