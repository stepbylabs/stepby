# 质量批次 b311（2026-11-24，第 82 轮·变化面轮）

起点：根仓 `1c5ab13` / axum `8f157d8` / vue `24d4220`（b310 终态，已推 origin）。三仓干净、
悬挂 22 枚无新增、无残留进程。全量断面 b304（vitest 3077 条）/ b308（libtest 2597），
本轮第 82 轮按约定只测变化面。

本轮打法：三路限时深审（后端并发/错误/多租户、前端 UX/竞态/双端契约、门禁接线/判据/
文档），要求"同类副本专项横查"而非泛泛建议；agent 报告只作线索，**主审逐条回码坐实**。
18 条候选中 13 条回码证伪（虚构符号或已修），5 条坐实全部落地。

## 1 立项与处置总表

| 编号 | 级别 | 项目 | 来源 | 处置 |
| --- | --- | --- | --- | --- |
| B1 | P2 | 已读用户搜索转义后不声明 ESCAPE ⇒ 含 `_`/`%` 关键字搜不到 | 后端横查（b309 漏网） | 落地 |
| B2 | P3 | 已读用户列表动态排序无主键兜底 ⇒ 翻页重复/漏行 | 后端横查（b286 漏网） | 落地 |
| F1 | P2 | 导入表选择器跨页勾选被清空 ⇒ 只导入最后一页 | 前端横查（b309 F1 漏网） | 落地 |
| G1 | P2 | iflet 零容忍门禁漏全路径/嵌套 turbofish（假绿） | 门禁判据探针 | 落地 |
| G2 | P2 | iflet 门禁误报导入式日志宏（假红） | 门禁判据探针 | 落地 |
| — | — | 其余 13 条深审候选 | 三路深审 | 逐条回码证伪（见 §3） |

## 2 落地项

### B1 已读用户搜索 LIKE 转义未配对 ESCAPE

`sys_notice_read.rs::find_page_read_users` 的搜索走裸 SQL：先 `like_escape(sv)` 把 `sys_user`
转成 `sys!_user`，再拼进 `u.user_name LIKE {} OR u.nick_name LIKE {}`，但**没有** `ESCAPE '!'`。
SQLite（默认部署档）的 LIKE 没有默认转义符 ⇒ `!` 被当字面字符，模式 `%sys!_user%` 匹配 0 行；
含 `_`/`%`/`!` 的登录名/昵称完全搜不到，界面无任何反馈——比不转义更糟（b309 同类）。

- 两谓词各补 `ESCAPE '{esc}'`，转义符取 `LIKE_ESCAPE_CHAR` 单源，不在 SQL 文本写死 `'!'`。
- 判据（webhook 测试文件新增 `raw_sql_like_placeholders_declare_escape`）：只对**含
  `like_escape(` 调用**的生产文件检查其裸 SQL LIKE 字面量——"占位符 + ESCAPE 必须同字面量
  成对"，逐 LIKE 判定（一处声明替不了另一处）。**不**覆盖无转义输入的 LIKE（`perms LIKE {}`、
  审计关键词查询），避免误报。合成双向 + 多谓词半覆盖 + 真树扫描（含 like_escape 文件 ≥3）。
  变异实证：去掉 ESCAPE ⇒ 用例点名字面量并转红。

### B2 已读用户列表动态排序无主键兜底

同一文件的 `order_clause = match sort` 用裸 SQL `format!("ORDER BY {expr} ASC/DESC ")`，
白名单列（nick_name/dept_name/phonenumber/read_time）全是非唯一列，按它们排序 + LIMIT/OFFSET
分页时同值行在相邻页重复/漏显（b286 症状）。此形状逃过了 `page.rs` 的形状锁——那把锁只认
链式 `.order_by(s.column, s.dir)`，裸 SQL 整族不可见。

- 三个 arm（含默认）各补 `, r.read_id ASC/DESC` 主键兜底，保证全序唯一。
- `page.rs::dynamic_sort_arms_always_have_primary_key_tiebreaker` 新增并列判据
  `raw_order_has_tiebreaker`：扫全部 repository 的 `format!("ORDER BY ` 字面量，逗号后必须有
  第二排序键。合成双向（带/不带 `, r.read_id`）可证伪。裸 SQL 排序随重构归零不判回归
  （不钉真树下限），可证伪性由合成判据保证。

### F1 导入表选择器跨页勾选丢失

`tool/gen/importTable.vue` 是 dialog 内的表选择器：勾选的表名经 `tables.value.join(',')`
直接作为 `importTable({tables})` 的唯一载荷，带 `<pagination>` 分页，却没开
`reserve-selection`。翻页时 EP 清空选中集并重发 `selection-change([])` ⇒ 第一页勾的表被
静默丢弃，界面仍提示"导入成功"，实际只导入最后一页的几张（与 b309 selectUser/authUser 同族，
b309 人工判定把本页误归为"列表页当前页作用域"而漏网）。

- selection 列补 `:reserve-selection="true"`（row-key 已在，二者缺一不可）。
- `show()` 里补 `tableRef.value?.clearSelection()`：开了保留后 EP 内部选中态也跨次残留，
  只清 `tables` 不够（b309 同类），必须清表格内部真实来源。
- 判据两层：① `importTable.test.ts` 行为锁——两页各勾一张、模拟 EP 重发累积全集，断言
  载荷为 `sys_user,sys_role`（只提交最后一页即转红）；TableStub 补 `clearSelection` 替身。
  ② `reserveSelection.guard.test.ts` 逐文件钉住四个已知选择器（selectUser/authUser/authRole/
  importTable），活性指纹 = 分页 + selection + join 载荷；不做全 views 自动分类（另有 6 个
  列表页命中同形状但属当前页作用域，b309 §5 判定不立项），新增同类须登记。变异实证：
  去掉 importTable 的 reserve-selection ⇒ 判据转红。

### G1/G2 iflet 零容忍门禁的等价形态漏判（假绿）与误报（假红）

主审用 selftest 同款多行格式跑九形态探针，实测：

| 形态 | 旧判据 | 期望 | 性质 |
| --- | --- | --- | --- |
| `std::result::Result::Ok(v)` | 0 | 1 | 假绿（全路径限定漏判） |
| `core::result::Result::Ok(v)` | 0 | 1 | 假绿 |
| `Ok::<_, Vec<E>>(v)`（嵌套泛型） | 0 | 1 | 假绿 |
| `use tracing::{warn}; ... warn!(...)` | 1 | 0 | 假红（导入式日志宏误报） |
| `use tracing::{error}; ... error!(...)` | 1 | 0 | 假红 |

- `OK_HEAD` 从 `(?:Result::)?Ok(?:::<[^>]*>)?` 改为「0+ 段 `Ident::` 前缀 + `Ok` +
  0/1 个两层可嵌套 turbofish」，覆盖全路径与 `Vec<E>`/`Result<E,F>` 容器错误类型。
- `LOUD` 增补 `\b(?:warn|error|info|debug|trace|event)!`：真实树 `ws_handler.rs:26` 就是导入式
  写法；`rust_mask_noise` 已抹字符串不会把 `"log:: failed"` 文本当出口，`\bname!` 也不误匹配
  `debug_assert!`。
- selftest 34 条双向全过（新增 5 条正控：两个全路径 + 嵌套 turbofish + 两种导入式出口），
  真树 559 文件站点 0。

## 3 证伪清单（回码结论：不是缺陷 / 不立项）

| 候选 | 回码结论 |
| --- | --- |
| webhook/gen_table/global_search 的 like_escape 漏 ESCAPE | 不成立：webhook 走 `like_contains`、gen_table 6 处裸 SQL 全带 `ESCAPE '!'`、global_search 走 `LikeExpr.escape` |
| gen_table 动态排序无主键兜底 | 不成立：按 `table_name`（schema 内唯一）排序，无并列翻页问题 |
| authRole.vue 缺 clearSelection | 不立项：它是页面内嵌选择区、有 row-key + reserve-selection，清选中集机制与 dialog 不同族；本轮只锁 reserve-selection 维度 |
| notice-center 批量已读无 reserve-selection | 不成立：有服务端 `markAllUnreadRead()` 跨页兜底且幂等（b309 §5 已判定） |
| dangling_audit 未校验 dispositions 键为 40 位 sha | 不立项：查表按完整 sha 取，写错键"证据取不到⇒拒绝"是 fail-closed，无假绿路径 |
| b295 三把门禁 CI 本体缺席 / 门禁数漂移 / CHANGELOG 缺轮次 / quality-batch-217 重号 | 全部不成立：均已修复或为已知的 compaction 期双账辨析 |

## 4 同类横向检索（全局铁律第 3 条）

| 维度 | 检索键 | 命中与逐点判定 |
| --- | --- | --- |
| 同一判据 | `like_escape(` 全仓生产调用 | 8 处：webhook（like_contains 内）、gen_table×6（带 ESCAPE）、global_search（LikeExpr.escape）、notice_read（本轮唯一漏网⇒已修）；形状锁从链式扩到裸 SQL |
| 同一判据 | `format!("ORDER BY` / `.order_by(s.column` | 裸 SQL 2 arm（notice_read⇒已修+新判据）、链式 23 处（b286 原锁覆盖）；gen_table 按唯一列排序不同族 |
| 同一入口 | 跨页选中集 `join(',')` 提交 | 10 处命中：4 个选择器（已修/已钉）、6 个列表页（当前页作用域，服务端兜底，b309 §5 不立项）；逐文件白名单钉住 |
| 同一渲染分支 | selection 列 reserve-selection | 4 处已有（b309 三处 + 本轮 importTable）；guard 逐文件钉住，新增须登记 |
| 共享工具调用方 | `OK_HEAD` / `LOUD` 正则 | IF_LET/LET_OK/CHAIN 三支共用 OK_HEAD（改一处三支受益）；LOUD 被 4 处出口判定复用；selftest 34 条双向 + 九形态探针覆盖全调用方 |
| 变异实证 | 每把新判据 | B1 去 ESCAPE 转红、B2 去 tie-breaker 转红、F1 去 reserve-selection 转红、G1/G2 六形态探针方向正确 |

**连带修复**：5 项各自闭环，无跨项遗留；修 B1/B2 同文件时一并扩展两把形状锁，修 G1/G2 同脚本时
一并补 selftest 正控，符合"每项落地即触发四维度检索 + 连带修复"。

## 5 验证

- 后端 `cargo fmt --all -- --check` 干净；`cargo clippy --all-targets --all-features -- -D warnings` **0 warning**。
- 后端单测：`dynamic_sort_arms_always_have_primary_key_tiebreaker` 1/1、
  `raw_sql_like_placeholders_declare_escape` 1/1（均含合成双向可证伪）。
- 门禁变化面 11/11 PASS：iflet / ifletsynth（34 条双向）/ rusthyg / docgate / docnum /
  eolcheck / dangaudit / placeholder / gatesynth。
- 前端：`vue-tsc --noEmit` 0；vitest 定向 8/8（importTable 5 + reserveSelection 守卫 3）。
- 主审九形态探针：B1/B2 两把 Rust 锁的合规/违规两侧、G1/G2 六种合法 Rust 形态方向全部正确。

## 6 终态与提交

- axum：新增两把形状锁 + notice_read 两处修复。
- vue：importTable.vue 两处修复 + importTable.test.ts 行为锁 + reserveSelection.guard.test.ts 新守卫。
- scripts：iflet_ok_scan.py 的 OK_HEAD/LOUD 正则 + 5 条 selftest 正控。
- 根仓：本台账 + CHANGELOG 修复条目 + 双 gitlink 更新。

- axum 提交 `0f6a305`（3 文件）；vue 提交 `32a9f51`（3 文件，husky lint-staged 备份
  `49d1e16` 按既有流程归档）；根仓台账 + CHANGELOG + iflet 脚本 + 双 gitlink。

终态验证：fmt/clippy 0、门禁变化面 11/11、vue-tsc 0、vitest 8/8、libtest 两锁 1/1+1/1、
悬挂审计 `red: []`（归档后）。
