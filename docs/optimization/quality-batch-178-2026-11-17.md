# 质量批次 b178 台账（2026-11-17）

轮次：**增量轮**（全量轮按十轮节奏排在 b180；本轮只跑变化面、影响面与定向单测/类型/静态门禁）。
本批从剩余挂账中挑出**可真实落地且可增量验证**的三条，并对其中两条做级联收口：
后端回放链两处真缺陷（漏补偿 / 错误折叠），前端 N-177-B 的判据盲区，以及两个被静态守卫结构化漏掉的
可靠性与移动端缺陷。

## 0 立项取舍：为什么是这五条

上一批 b177 的剩余挂账四条，逐条判定本轮是否动：

| 挂账 | 本轮判定 | 理由 |
|---|---|---|
| N-177-A（全量浏览器面只跑 13 功能） | **不动**，按节奏 b180 | 全量轮，增量轮不重跑 |
| N-177-B（动态图标无静态判据） | **部分收口** | 静态守卫存在结构性盲区（只扫 INSERT 元组、漏全部 UPDATE 图标），本轮补盲区；启动期 DB distinct 对账属跨仓、排 b180 |
| N-177-C（周期回收单实例时钟 / NTP） | **不动（维持现状）** | DB `CURRENT_TIMESTAMP` 方案在 MySQL/PG 引入会话时区偏差（仓库静态锁明禁），比现状更差；真实余量 190s 吸收正常 NTP 抖动。写进运维约定即可，不改代码 |
| N-177-D（MySQL/PG 实库未跑） | **不动** | 无环境（`STEPBY_SMOKE_DATABASE_URL` 未配置、无 psql/mysql 监听） |

另从只读深挖中新增三条**真实缺陷**（非风格、可证伪、可增量验证），一并在本轮落地：

1. 回放启动闸内撞唯一约束后的重读失败漏补偿（task 行永久孤儿化）；
2. 回放响应体流式读取错误被折叠成"正常结束"，指标误报 `ok`；
3. logtail 快速切换筛选的竞态 + IconSelect 触控目标 25px 违反 44px 规范（均被静态守卫结构化漏掉）。

## 1 后端（stepby-axum）两处真缺陷

### 1.1 撞唯一约束后重读失败 ⇒ task 行永久孤儿化（P0）

**立案**：`service/op_recording_replay.rs` 的 `start_locked` 在 `:456` 先建任务行，再在 `insert_run`
撞唯一约束（`uk_op_recording_run_active`）分支里重读 `find_running_run_of(recording_id)`。
那处重读用的是 `.await?`——它是一次独立的 DB 调用，连接池抖动/超时即可失败；`?` 直接上抛会
**跳过本分支全部 `compensate_unstarted_task`**，于是：

- 任务行停在 `running`，任务页永远显示一条假进度；
- 运行行没落库 ⇒ 周期回收（`find_stale_running`）扫不到它 ⇒ **没有任何自愈通道**；
- 与同函数另外三条出口（冲突 / 回收失败 / 落库失败）"先补偿再退出"的语义不一致——是遗漏，不是设计。

**修法**：把 `.await?` 改成显式 `match`，`Err` 分支先 `compensate_unstarted_task` 再 `return Err(e.into())`，
与另外三条出口同构。文案走 `pick` 双语。

**判据**：`start_is_the_only_entry_into_the_replay_guard` 的补偿调用点下限 3→4，并新增一段
"撞约束分支窗口"断言：该窗口内必须含 `find_running_run_of(...).await`、**不含** `.await?` 形态、
且必须含 `compensate_unstarted_task(`。取分支窗口而非全段判，避免误伤闸内第一次读
（那次在 `create_task` 之前，用 `?` 上抛无需补偿）。

### 1.2 响应体读取错误被折叠 + 指标误报 ok（P1）

**立案**：`run_one` 流式读取响应体前若干字节的循环里，`Err(_) => break` 把"读取中断"折成
"响应正常结束"：无 WARN、无指标，而调用方 `OutboundGuard` 因 `run_one` 返回 `Ok` 仍记
`outcome=ok`。于是一次导致后续 `{{var}}` 抽取连锁失败的故障，在可观测面上完全消失——
这正是 b155–b157 反复治理的"读失败折成正常值"族在本模块的漏网点。

**修法**：`Err(e)` 分支按故障面分桶记 `record_outbound("recording_replay:body_read", "error", …)`
（component 加 `:body_read` 后缀带 op，b72 口径，不扩 `outcome` 枚举），并打一条带步骤序号的
WARN。已读到的部分仍照旧抽取（大响应只取前若干字节是有意设计）。

**判据**：新增 `replay_body_read_error_is_observed_not_folded_into_success`，在 run_one 的
chunk 循环窗口内断言：Err 具名绑定（`Err(e) =>`，非裸 `Err(_)`）、含 `:body_read` 与 `"error"`、
含 `tracing::warn!`。采集面自证：必须取到 `body.chunk()` 锚点，否则判"扫描坏了"而非"无违规"。

## 2 前端（stepby-vue）三条

### 2.1 N-177-B 判据盲区：UPDATE 图标写入面（P0）

**立案**：`svgMenuIcons.guard.test.ts` 的 `MENU_ROW_RE` 只认 15 列 INSERT 元组，扫不到后端
迁移与 initialize 里约 25 处 `UPDATE sys_menu SET icon = 'X'`（字面量）+ 两张参数化数组
（`ICON_UPDATES` 16 值 / `rollback_icons` 10 值）。这些 icon 值同样渲染在侧边栏，写错名字的
后果与 INSERT 完全相同（空白图标），守卫却完全失明。实测现有值全部在精灵图里——**不是现存
缺陷，是判据盲区**，正是 N-177-B"未知名仍能溜进库"的真实入口之一。

**修法**：新增 `scanMenuIconUpdates` 双路扫描：字面量 UPDATE 直接取引号内名字；参数化数组
从 `ICON_UPDATES` / `rollback_icons` 声明块的 `(id, "icon")` 元组取第二列（跳过 `'{}'` 模板）。
并入同一份精灵图对账面。

**判据**：采集面自证（≥20 处、literal/array 两路都命中、must-hit `message`/`peoples`/`backup`）
+ 真实树全绿 + 合成双向（字面量/参数化各植入一个未知名必须红，模板与占位符忽略）。

**取舍**：这是唯一能在 CI 抓"代码里写错图标名"的静态手段；覆盖不到"运维手工在 DB 里填任意
字符串"（那不在源码里，任何静态手段都无能为力）——那部分靠 b177 的运行时回退 + 监控兜底，
启动期 DB distinct 对账排 b180。

### 2.2 logtail 快速切换筛选竞态（P1）

**立案**：`views/monitor/logtail/index.vue` 的 `loadTail` 无"最新请求"保护。快速切换文件/级别/
关键字连发多个 `loadTail`，慢响应后到会覆盖新筛选的 `rows`/`total`，并把 `tailLoadError=false`、
`tailLastSuccessAt=现在` 一并错误刷新，抹掉"陈旧"横幅——排障页把旧文件的日志当当前结论。
本页函数叫 `loadTail`、正文不是 `el-table`，被 `latestRequest` 守卫的采集面结构化漏掉，故长期未修。

**修法**：接入单一实现 `createLatestGuard()`：`loadTail` 开头 `begin()` 拿票据，try/catch/finally
落地处（数据、错误态、截止时刻、loading、滚动）全部 `isCurrent(ticket)` 判票；`applyFilter`
清空快照前先 `invalidate()`，让在飞旧请求立刻失去写权。

**判据**：`logtailFilterReset.test.ts` 新增两条行为测试——旧请求后到不覆盖新正文/错误态/截止时刻、
旧请求失败后到不把新结果改写成"加载失败"。

### 2.3 IconSelect 触控目标 25px → 44px（P1，级联几何）

**立案**：`components/IconSelect/index.vue` 的图标项 `role=button` 可点，行高仅 25px、每行 3 列，
违反 MOBILE-UX-GUIDELINES 全局标准第 2 条"触控目标 ≥44px"。手机档打开"菜单→新增→选图标"
误触率高。`a11yClickTarget` 守卫只验键盘三件套（本项齐备）、不验尺寸，结构性不管。

**修法**：行高 25→44（≥44px）、列数 3→2（宽度也达标），同步 JS 虚拟滚动几何常量
（`ICON_COLUMNS`/`ICON_ROW_HEIGHT`）与 CSS（`.icon-item-wrapper` 的 width/height/line-height）。
图标图形尺寸 `h-[25px] w-4` 非触控目标，保持不变。

**级联修复**：`index.virtual.test.ts` 的 `MAX_RENDERED`（36→18）与容器高度断言（`/3*25`→`/2*44`）
随几何更新；新增守卫锁定"JS 常量与 CSS 逐值一致 + 触控目标 ≥44px"，取 `.icon-item-wrapper`
块内的 height（不误取 `.icon-list` 的 200px 可视区高度）。

## 3 验证读数

（增量轮；全量断面仍为 b177 数字，下一次全量轮 b180）

**后端**：

| 判据 | 读数 |
|---|---|
| `cargo check --lib` | EXIT=0（0 warning） |
| `cargo test --lib op_recording_replay` | **22 passed / 0 failed**（含新增 `replay_body_read_error_is_observed_not_folded_into_success` 与改写的 `start_is_the_only_entry_into_the_replay_guard`；2327 filtered out） |
| `cargo clippy --lib -- -D warnings` | EXIT=0（0 warning） |

**前端**：

| 判据 | 读数 |
|---|---|
| `vitest run`（3 个改动测试文件） | 3 文件 / **18 例** 全过（svgMenuIcons 7 / logtailFilterReset 4 / IconSelect 7） |
| `vue-tsc --noEmit` | EXIT=0（类型债基线 0，未抬） |
| `eslint`（5 个改动文件 --max-warnings=0） | EXIT=0 |
| `prettier --check`（5 个改动文件） | All matched files use Prettier code style! |
| `vite build:prod` | EXIT=0（3643 模块转换，产物正常出具） |

**文档 / 系统门禁**：

| 判据 | 读数 |
|---|---|
| `n_claim_check` / `n_ref_check` | EXIT=0 / EXIT=0（未在册引用 0） |
| `md_table_guard`（新台账） | EXIT=0（列数一致、无字面竖线） |
| `doc_heading_guard` / `doc_baseline_check --gate` | EXIT=0 / EXIT=0 |
| `tenant-audit --full --gate` | PASS（566 文件 / 候选 8 / 差集 0；未引入新候选） |

**浏览器面（嵌入式 `:8080`，入口 `index-C1i2KLJL.js` / 166,623 字节，新产物预检"新鲜且与服务一致"）**：

| 判据 | 读数 |
|---|---|
| `--feature=1,47,115` 定向 | **14 / 14 通过 / 0 失败**（`_b178_e2e_targeted.log`） |
| F47 logtail 核心 | 文件列表 / 尾部读取 / 非法名防护 / 401 / 页面渲染 全过（综合 5/5） |
| F115 logtail autoRefresh | 页可达 + 错误聚合查询 + 开关开启后出现轮询 tail 请求（关闭还原）全过 |
| 控制台未分类错误 / 后端 ERROR-WARN / 点击落地失败 | 0 / 0 / 0 |

> 增量轮：本批只跑上述变化面 / 影响面 / 定向判据。main 166 功能、deep 98 模块、a11y、perf-budget
> 的全量断面仍是 b177 数字；前端单测总数（2736）与后端 lib 总数（2347）本批未全量重跑，
> 断面数字待 b180 统一刷新。相关守卫级联复跑：visiblePolling / transitionGhostSurface /
> latestRequest / loadBeforeWrite 四族全绿（26 + 27 例），确认无跨页回归。

## 4 剩余挂账

- **N-177-A**（全量浏览器面）→ b180 全量轮按影响面重跑。
- **N-177-B 余项**：启动期 DB distinct 图标对账（跨仓 + 需接在 migrate 后）→ b180。
- **N-177-C**：维持现状；补运维约定"所有副本 NTP 同步、偏差 <190s"到部署文档（下一文档批）。
- **N-177-D**：MySQL/PG 实库未跑（无环境）。
- **N-176-B / N-176-C**：不变。

## 5 悬挂提交审计

**提交前**（三仓只读，基线 `docs/optimization/dangling-audit-baseline.json`）：根仓 0 枚 /
stepby-axum 0 枚 / stepby-vue 3 枚（`4c3689d` / `b4cf85f` / `84e032f`，均在上轮 `archived`
段在册）⇒ `✅ 无新增不可达提交`。

补记一次取证：`--unreachable` 原始输出比审计脚本的 `--dangling` 多两枚（`d24887b` /
`4159407`），核实后分别是 `4c3689d` 的父与 `84e032f` 的第二父——属同一备份链的祖先节点，
不是独立悬挂内容；审计脚本按 tip 口径只报 3 枚是正确的。不做任何不可逆清理。

**提交后**：根仓 0 / stepby-axum 0 / stepby-vue 曾因 lint-staged 提交多出一枚 WIP 备份 `76b6419`
——按树哈希尺定性：`76b6419^{tree}` 与提交 `bde9243^{tree}` 逐字符相同（`9c8b26e291b41c6a1fec605375123026969e00d3`），
`git diff --name-only 76b6419 bde9243` 文件数 0 ⇒ 钩子（eslint --fix + prettier --write）一字未改。
归档进 `refs/archive/lint-staged-backups`（新 tip `51bba2a`，双父 `d8069a9` + `76b6419`），
`--update-baseline` 登记 dispositions 与 archived 段（覆盖 121→122），复跑审计 `✅ 无新增不可达提交`。
**不做任何不可逆清理**。

**三仓提交**：`stepby-axum 7735deb`（回放两缺陷）/ `stepby-vue bde9243`（三处前端修复）/
根仓本批（台账 + 悬挂基线）。三仓工作树在收尾时均为干净。
