# 批一百零八（b108）质量台账 · 2026-10-28（增量轮）

> 轮次档位：**增量**（非十的倍数，不跑全量；全量排在 b110）。本批**纯前端 + 判据工具**：
> `stepby-axum` 零改动、Rust 未重跑；门禁电池未整跑，受影响/静态/数据面判据逐把实跑（见 §5）。

## 0. 立项：上一批登记的三条遗留 + 深挖出的两处同类缺陷

b107 台账 §6 明确登记了 N-107-C（陈旧值没有截止时刻）、N-107-D（图表失败态与
`useWidgetLoad` 两套语义）、N-107-F（`dangling_audit --update-baseline` 的 `archived`
段取自旧基线，归档动作写不进去）。本批逐条收口，并在动手前对"图表失败"这一族做了
一次取数面普查，另外抓到两处同族缺陷：

1. **图表失败会把已渲染的图抹掉**（`useEchartsWidget` + 三张小组件）：
   `v-show="!empty && !error"` 在刷新失败时把画布藏起来、换成"加载失败"。组件内部
   `lastData` 其实还在——一次网络抖动被表现成"数据没了"，用户连上次看到的是什么都会失去。
   这与 b105/b107 立下的"失败不得伪装成空/0/隐藏"是同一条纪律的图表断面。
2. **图表并发请求无 seq 守卫**：`useAutoRefresh` 虽是串行调度，但"定时器回调 + 用户点重试"
   可以重叠；先发请求的迟到响应会覆盖后发结果，且可能提前摘掉 `loading`。
3. **陈旧横幅说得出"失败了"，说不出"是哪一刻的数据"**（N-107-C）：用户无法判断该不该刷新页面。
4. **日志查看页换查询不清旧快照**（新发现）：`onFileChange` 只调 `loadTail()`，换文件/换级别/
   关键字后若新查询失败，屏上留下的是**另一个文件或另一组筛选**的日志，而横幅只说"陈旧"——
   排障页面把"A 文件的结论"当成"B 文件的结果"比裸报错更危险。
5. **N-107-F**：审计工具的动作通道缺口（先归档后登记时 `archived` 段不更新）。

## 1. 实现

### 1.1 图表族：失败保留旧图、并发后发先回、截止时刻可见

`src/composables/useEchartsWidget.ts`：

- 新增 `loaded`（至少成功过一次）、`lastSuccessAt`（最近一次成功取数时刻；失败不清空）；
- 新增 `seq` 守卫：`refresh()` 每次自增序号，`fetch` 返回后只在"仍是最后一次"时才写入
  数据 / 截止时刻 / `empty` / 渲染；迟到方不摘 `loading`、不置 `error`；
- 失败不再清 `lastData`、不重画、不清图——旧图原样保留。

三张图表小组件（`LoginTrendWidget` / `OperPieWidget` / `UserTrendWidget`）模板改为：

| 状态 | 渲染 |
|---|---|
| 首载中 | 画布可见 + loading |
| 首载失败（`error && !loaded`） | 失败态 + 重试（没有旧图可保留） |
| 成功但无数据（`loaded && empty`） | 空态（与失败态可区分） |
| 成功过再失败（`error && loaded`） | **旧图保留** + 陈旧横幅（`common.staleDataHintAt`，含 `HH:mm:ss`）+ 重试 |

### 1.2 陈旧数据必须带截止时刻（10 处接入面）

- `useWidgetLoad` 增 `lastSuccessAt`（只在成功时写入，失败不清空）；
- 新增 `src/utils/index.ts::formatClockTime(ts)`：本地 `HH:mm:ss`，取不到时刻返回 `—`
  （不得静默成空串）；配 `common.staleDataHintAt` 中英文案（`{time}` 参数）；
- 接入面：`StatCardsWidget` / `RecentOperLogWidget` / `FlowTodoWidget` / 工作台三项统计
  （页级横幅取三块里最旧的成功时刻；只要有一块从未成功过就退回"部分统计加载失败"，
  不得声称某时刻的数据）/ 工作台未读通知（新增区块内陈旧横幅）/ AI 面板历史 /
  日志查看页 / 服务器监控页。
- 服务器监控页复用既有 `lastUpdate`（本就在成功后写入），不新增第二份状态。

### 1.3 日志查看页：换查询先丢弃旧快照

新增 `applyFilter()`：清 `rows` / `total` / `tailLastSuccessAt` 后再发请求；换文件、换级别、
换行数、关键字回车/清空、筛选按钮全部接到它；刷新按钮与自动刷新仍走 `loadTail()`（同一查询）。

### 1.4 审计工具（N-107-F）

`scripts/dangling_audit.py`：

- 新增 `archived_backup_tips(repo)`：从归档引用的 `archive:` 提交里取**末位父**（本仓归档形状
  `-p 旧tip -p 备份`），得到"这一轮归档了哪些备份"；引用取不到 ⇒ `None`；
- 新增纯函数 `merge_archived(old, coverage, gone_report)`：**旧登记 ∪ 本轮引用里新归档的 ∪
  消失枚解释**；取不到引用不得读成"没有归档"；没有引用名的仓不得凭空造条目；
- `--update-baseline` 改走该纯函数（此前只从"消失枚"反推）。
- 自检 30 → **35 条双向**：新增 4 条纯函数双向 + 1 条**真仓正控**（归档提交的命名约定必须
  产出非空 tips 且逐枚落在 `archived` 段内——改名会让自动并集静默失效）。

## 2. 判据与盘上变异

| 腿 | 文件 | 覆盖 |
|---|---|---|
| 组合子行为 | `src/composables/useEchartsWidget.test.ts`（新，5 例） | 首载失败 / 成功再失败保留旧图与截止时刻 / 重试恢复 / 并发后发先回（含迟到失败不置 error）/ 空数据与失败可区分 |
| 组件失败态 | `src/views/dashboard/widgets/echartsWidgetFailure.test.ts`（新，4 例） | 三张图的失败态与"旧图仍在"（含 `HH:mm:ss` 断言）、重试恢复、空态 |
| 日志页快照 | `src/views/monitor/logtail/logtailFilterReset.test.ts`（新，2 例） | 换查询立即清旧行/截止时刻；同查询刷新失败保留行与时刻、成功后前移 |
| 截止时刻工具 | `src/utils/index.test.ts`（+2） | `HH:mm:ss` 补零；null/undefined/0/NaN/负数 ⇒ `—` |
| 组合子时刻 | `src/composables/useWidgetLoad.test.ts`（+1） | 只在成功时写入；失败不清空；重试后前移 |
| 工具 | `scripts/dangling_audit.py --selftest` | 30 → 35 条双向 |

**盘上变异**（各自独立转红、逐字节还原，`diff -q` + 计时点取证）：

| 变异 | 改回缺陷形状 | 结果 |
|---|---|---|
| A | `LoginTrendWidget` 的 `v-show` 回到 `!empty && !error` | 组件腿**恰 1 条**红（画布仍可见）；组合子腿保持绿 |
| B | `useEchartsWidget` 失败分支加 `loaded.value = false` | 组合子腿**恰 1 条**红（loaded 仍真/截止时刻不被覆盖） |
| C | 陈旧横幅标题退回无时刻的 `common.staleDataHint` | 组件腿**恰 1 条**红（`HH:mm:ss` 缺失） |
| D | `applyFilter` 不再清 `rows/total/tailLastSuccessAt` | 日志页腿**恰 1 条**红（旧文件的行留在屏上） |
| E | `merge_archived` 丢掉"引用覆盖"只留 `explained` | 工具自检**恰 1 条**红（新归档枚未并入） |

## 3. 浏览器面（权威轮，三轮同读一枚产物）

产物：`index-BV9IGIBj.js` / **5,840,113 字节**，20 文件、`.map=0`；
三轮段首预检均打"新鲜且与服务一致"。

| 套件 | 范围 | 结果 | 日志 |
|---|---|---|---|
| main | 功能 22（日志模块+服务器监控）/ 33（数据看板）/ 34（快捷入口）/ 36（工作台）/ 47（日志 tail）/ 86（AI 面板） | **73 / 73**，❌0，EXIT=0（02:14:34–02:16:17Z） | `_logs/b108_main_subset2.log` |
| deep | M5 Dashboard + 工作台 | **27 ✅ / 0 ❌**，EXIT=0（02:16:34–02:17:04Z） | `_logs/b108_deep_m5.log` |
| a11y | 56 路由 | **PASS=560 / FAIL=0**，EXIT=0（02:17:10–02:21:42Z；逐路由 560 行求和 == 汇总行） | `_logs/b108_a11y.log` |

main 的点击落地数据集：`full=false / modulesPlanned=attempted=6 / envNetworkAbort=0 /
channelProbe ok / methodsPatched=12=expected / overflow=false / totals 全 0`。
另：首轮误启动一条无凭据的空跑（`b108_main_subset.log` = `STEPBY_TEST_USER` 缺失即退），
按"空跑不作数"记档，不计入任何结论。

## 4. 收口数字

| 门禁 | 结果 |
|---|---|
| vitest（全量，最终字节） | **147 文件 / 1585 例**全绿（runner 自打；相对 b107 +3 文件 / +14 例） |
| `vue-tsc --noEmit` / `eslint src --max-warnings 0` | EXIT=0 |
| `build:embedded` + `sync:embedded` + `check:embedded` | EXIT=0；`index-BV9IGIBj.js` / 5,840,113 字节 / 20 文件 / `.map=0` |
| `build-freshness`（直接复跑） | `✅ 产物新鲜且服务即产物` |
| `run-gates --only=dangsynth` / `--only=dangaudit` | 各 PASS（1/0/0）；自检 35 条双向 |
| Rust | 本批零改动，未重跑（基线仍 b105：1805 passed / 1 ignored） |

## 5. 遗留与风险（按实登记）

- **N-108-A**：图表族的陈旧横幅只显示 `HH:mm:ss`，跨天数据会读成"今天这个点"。当前
  自动刷新粒度（秒级轮询 + 用户会重试）下影响有限；若要做跨天溯源应换成带日期的格式
  （`formatClockTime` 的第二个参数化入口）。
- **N-108-B**：本批只统一了 `useEchartsWidget` 一族（3 张小组件）。经典首页 `views/index.vue`、
  `tool/reportBoard`、`monitor/audit-dashboard`、`monitor/cache` 仍各自维护图表失败语义
  （它们的失败横幅已存在，但没有"截止时刻"与"保留旧图"的统一契约）——属下一批观察项。
- **N-108-C**：日志页换查询会先清空快照，加载期间显示空白（诚实但视觉有跳动）；未做骨架屏。
- **N-108-D**：`merge_archived` 的自动并集依赖归档提交 message 以 `archive:` 开头；已用真仓
  正控钉住（tips 非空且 ⊆ archived 段），改名会当场红。
- **N-108-E**：deep/main **全量**口径仍是 b100（93 模块 / 1366 / 32 SKIP；main 144/1265），
  b110 重生成前所有引用必须带批次口径；deep 注册表已到 95 模块，不得把 93 的结论套过去。
- **N-108-F**：两把日志判据（backend-log-audit / oper-log-audit）本轮未跑：部分轮窗口与最近
  全量轮不相交 ⇒ 按前言 ㊱ 会判 UNRUN，不是"通过"；允许表未改动。

## 6. 提交面闭环（树哈希 + 悬挂处置）

### 6.1 三仓提交与树哈希（AGENTS ㊲）

| 仓 | 提交 | `HEAD^{tree}`（提交后） | 提交前 `git write-tree` | 结论 |
|---|---|---|---|---|
| stepby-axum | 本批无改动（未提交） | — | — | — |
| stepby-vue | `e64f16eadef563ff86539b9fce0e43e4952662bd` | `1f17f07654d2f7b444f61f628af8253d8639afe4` | `1f17f07654d2f7b444f61f628af8253d8639afe4` | 逐字符相同 ⇒ 钩子（eslint --fix + prettier --write，20 文件）在提交时一字未改 |
| 根仓 | `1102d8e10939fa2650863d5377b36ed04bfa00db` | `519ca65eeac6c46eb0e701932e5d8074c14c68e3` | `519ca65eeac6c46eb0e701932e5d8074c14c68e3` | 逐字符相同 |

提交前已按 ㊲ 手跑 `eslint --fix` + `prettier --write`（首轮实际改写 6 个文件），随后在最终字节上
重跑 vitest（147/1585）、vue-tsc、eslint 并重建嵌入产物，三轮浏览器面各自段首预检都读到同一枚
`index-BV9IGIBj.js`（5,840,113 字节）——"权威轮测的字节"与"提交的字节"由上面这枚树哈希对上。

### 6.2 悬挂提交处置（AGENTS ㉙/㊲）

本批 `stepby-vue` 提交 `e64f16e` 时 lint-staged 留下备份
**`2356b0576144b24a6f5290920ab30b723c03e4f9`**（`WIP on main: 0d3e6be`）：

- `git rev-parse 2356b05^{tree}` = `1f17f07654d2f7b444f61f628af8253d8639afe4`，与提交后
  `HEAD^{tree}` 逐字符相同；`git diff --name-only 2356b05 HEAD` = **0 文件** ⇒ 未携带任何未提交内容。
- `git commit-tree HEAD^{tree} -p e7b045fdc84f0cdabcffeb1a2ff08e416f51b83a -p 2356b05…`
  生成新归档 tip **`2b17eb39916bebcf0ed0bcca950b6309d4d60427`**，`refs/archive/lint-staged-backups`
  自 `e7b045fd` 前移，`archived` 41 → **42 枚**（逐枚 `rev-list` 核对）。
- 证据写入 `dispositions`（完整 40 位 SHA ⇒ 自足证据），随后 `--update-baseline`：
  **新增枚由 `merge_archived` 自动并入 `archived` 段（41 → 42）**——这正是 N-107-F 修复的
  端到端验证（旧实现在"先归档后登记"时会把这一枚丢掉）。复跑审计：三仓 **0 枚**、
  `✅ 无新增不可达提交`、`--selftest` **35 条双向**；未做任何不可逆清理（`git gc --prune` 禁止）。

### 6.3 收口后的状态

- 三仓 `git status` 干净（`dist/` 与 `stepby-axum/frontend-dist/` 按 `.gitignore` 不入提交）。
- 文档/基线锁（补记提交前复跑）：`docnum` 12 项一致、`mdtable` 86 文件 0 处、`docheading` 0、
  `nclaim` 0、`pycons` 0；`build-freshness` 打"新鲜且服务即产物"。
- 悬挂审计 0 枚、归档覆盖 42 枚；`current-baselines.json` 的 frontend 已更新为 147/1585。
