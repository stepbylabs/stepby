# 质量批次 b177 台账（2026-11-15）

轮次：**增量轮**（全量轮按十轮节奏排在 b180；本轮只跑变化面、影响面与定向单测/浏览器面）。
本批把 b174 / b175 两条挂账收口，并补上 b176 遗留的浏览器面复验（N-176-A）：

- **N-174-B**：陈旧 `running` 回放从「只在有人重试时才惰性回收」补成**启动首轮 + 每 5 分钟**的周期扫描；
- **N-175-B**：动态图标名从「静态守卫扫不到就空白」补成**运行时按精灵图事实判定 + 中性回退 + 监控归因**，并把种子菜单里 14 个缺失图标补齐、加一条由事实派生的对账锁；
- **N-176-A**：在嵌入式环境（`:8080`，真后端 + 真数据 + 新产物）上真跑受影响 13 个功能。

## 1 挂账分析与修法取舍

### 1.1 N-174-B：陈旧 running 的周期回收

**立案**：b174 的惰性回收只在 `start()` 入口触发——没人再启动同一录制时，崩溃留下的
`running` 行会让该录制**永久 409**、任务页永久显示「进行中」，且重启不自愈（b174 实测该表
不在任何启动兜底里）。三条可选修法：

1. **只在启动时扫一次**——进程连续运行数周时，期间崩溃的孤儿仍要等到下次发版；
2. **在读路径（列表/详情）顺带回收**——读带写，且列表分页会把副作用放大到每一次渲染；
3. **本批落法**：`spawn_stale_run_reclaimer` 长驻循环，首个 tick 立即执行（等价启动收敛），
   此后每 `STALE_RECLAIM_INTERVAL_SECS = 300s` 一轮；每轮经 `background::run_tracked`
   （超时 + panic 隔离 + 失败留痕 + `bg:replayStaleReclaim` 指标），循环本身不套外层超时
   （AGENTS B.6 的边界）。回收动作与 `start()` 的惰性路径**共用** `reclaim_stale_run`：
   同一处落 `failed`、同一处收口关联任务行、`detail_json` 原样保留（崩溃前证据不擦）。

**取数面与判据同向**：新增 `Repository::find_stale_running(cutoff, limit)`，条件为
`status='running' AND (started_at IS NULL OR started_at <= cutoff)`；`cutoff = now - STALE_RUN_AFTER_SECS`，
边界取等与 `running_run_is_stale` 的 `age >= 阈值` 逐值一致。`limit = 100` 只防止一次扫全表。

**逐行独立处置**：某一行回收失败只计数留痕、不阻断本轮其余行——一行失败就整轮回滚，会让它
后面的孤儿永远排在队首，形成结构性饥饿。

**判据（3 枚 / 4 例）**：

| 判据 | 判什么 |
|---|---|
| `find_stale_running_hits_only_overdue_running_rows` | 5 个方向：过线 running 命中 / `started_at` 缺失命中 / 未过线不命中 / 终态不命中 / **边界取等**；外加 `limit` 生效与升序取最早 |
| `periodic_reclaim_settles_orphans_and_never_kills_live_runs` | 真库：陈旧行落 `failed` + `finished_at`、`detail_json` 逐字节保留、关联任务行落 `failed`、**刚刚起跑的 running 行保持不动**、第二轮扫描零命中 |
| `reclaimer_is_wired_before_router_build` | 接线锁：`main.rs` 必须在 `router::build_app(state)` **之前**启动回收（只测服务方法抓不到"忘了接进 main"） |

周期与陈旧线的关系由**编译期断言**钳住（`const _: () = assert!(INTERVAL < STALE_RUN_AFTER_SECS)`）——
两者都是常量，运行时比较会被 `clippy::assertions_on_constants` 判红，编译期钳更直接。

### 1.2 N-175-B：动态图标名的运行时回退 + 种子对账

**立案**：`SvgIcon` 只渲染 `<use xlink:href="#icon-X">`，名字不在精灵图里时浏览器**不报错、
界面留一块空白**——「图标缺失」与「本来就没有图标」逐像素同形。静态守卫只覆盖前端模板里的
字面名；真实来源还有后端 `sys_menu.icon`（以及看板配置、手工建菜单等动态数据）。

本批用真实库 + 种子双向取证，**种子里有 14 个页面菜单的图标名在精灵图里不存在**：

```
ai / alert / audit / connection / history / info / ip / key / mail / rule / send / task / video / warning
```

（另有一批 `menu_type='F'` 的按钮行用 `#` 占位——`el-button` 不消费 `icon` 列，不在判据面内。）

三条可选修法与取舍：

1. **只做后端白名单校验**——运维加一个图标要发版，且治不了已有库里的存量行；
2. **只写文档**——现状，缺陷继续静默；
3. **本批落法（两层）**：
   - **运行时**：`components/SvgIcon/spriteIcon.ts` 按 `document.getElementById('icon-X')` 的
     真实事实判定，未知名回退到中性图标 `component`，并按名字去重记一条 `errorHub`（`warning` /
     `other`，不弹窗）——生产不再空白，数据面的错误在「问题监控」抽屉里有落点；DEV 额外
     `console.warn`。空名保持空（「没有图标」是合法状态，不能安一个回退图标）。
   - **静态**：补齐 14 个 SVG（描边风格，`viewBox 0 0 24 24`）+ 新增
     `svgMenuIcons.guard.test.ts`：扫描后端迁移与 initialize 里的菜单行（15 列形状），
     取 `menu_type ∈ {C, M}` 且 icon 非空非 `#` 的站点，逐个与精灵图文件名对账。

**顺带修出的存量缺陷**：`button.svg` 末尾多了一个 `</path>`（XML 不合法，浏览器靠容错解析）——
按根删掉重复闭合标签，`ET.parse` 全树 101 个 SVG 现在只有它是合法的。

### 1.3 N-176-A：b176 六处行为变化的浏览器面复验

环境：`[cache].mode = local`（后端本机无 Redis 依赖）+ 新建的 debug 二进制 + **嵌入式**产物
（`build:embedded → sync:embedded`，入口 `index-CU-1WCJg.js` / 166,623 字节）。Redis 由 WSL
Ubuntu 的 `redis-server 8.0.5` 在 `:6379` 提供，仅服务 `cargo test` 的集成夹具。

跑受影响 13 个功能（含 F24 嵌入模式本身）：

```
8, 9, 21, 22, 24, 35, 54, 78, 101, 110, 113, 123, 151
```

结果 **155 项判定 / 155 通过 / 0 失败**；浏览器控制台未分类错误 0；后端日志窗口内 ERROR/WARN 0。

**一条负结论（环境归因）**：先用 `vite preview :4173` 跑同一子集时控制台出现 `YAMLException`。
定位到 `swagger-ui-bundle.js`，原因是 preview 只代理 `/prod-api` 前缀，iframe 里的
`/api-docs/openapi.json` 命中 SPA fallback 拿到 HTML ⇒ swagger-ui 按 YAML 解析失败。
直接取 `:8080/api-docs/openapi.json` 验证：200 / `application/json` / 589,934 字节 / 285 paths /
359 schemas，JSON 合法。换到嵌入式 `:8080` 后同一子集未再出现 ⇒ **preview 环境的产物，不是产品缺陷**。

**图标修复的浏览器取证**：登录后实测 `document.querySelectorAll('symbol').length = 108`，
14 个新图标 id **14/14 存在**，页面上所有 `svg.svg-icon use` 的引用**没有一条指向不存在的 symbol**
（`undefinedIcons: []`）。

## 2 判据与自证

**新增判据文件（3 枚 / 12 例）**：

- `src/components/SvgIcon/spriteIcon.test.ts`（8 例）：空名 ≠ 未知名；真实 DOM 的 symbol 判定；
  组件级已知/未知名渲染；只记一条监控；reset 后可再报。
- `src/components/SvgIcon/svgMenuIcons.guard.test.ts`（4 例）：采集面自证（≥15 个种子文件 /
  ≥25 个页面图标 / must-hit），真实树全绿，b177 补齐的 14 个名字回归锁，扫描器合成双向。
- `src/integration_tests/replay_reclaim.rs`（2 例）：见 §1.1 表格；仓库侧另有 1 例单测。

**变异自证（真实树）**：把 `info.svg` 临时移出精灵图 → 守卫**恰红两条**（真实树判据点名
`m20260725_000001_add_mylogin_about_menus.rs#124(关于系统)=info`，回归锁同时红）；移回后
3 个 SvgIcon 判据文件 20/20 绿。证明"删掉修复"会被抓，而不是只靠合成夹具。

**既有判据无放宽**：没有修改任何既有守卫的阈值、豁免表或基线断言；`tenant-audit-allow.json`
新增的是两条**新代码**的登记（`find_stale_running` 的 R1 与它的 R9 调用点），理由写在
`_doc` 里（为什么不加租户谓词：消费者是无租户上下文的系统循环，加谓词会让孤儿永远留着）。

## 3 读数

**后端（`stepby-axum`）**：

| 判据 | 读数 |
|---|---|
| `cargo test -j 4 --lib` | **2347 passed / 0 failed / 1 ignored**（214.06s，最终字节上复跑；相对 b175 的 2344 **新增 3 / 消失 0** = `repository::op_recording::tests::find_stale_running_hits_only_overdue_running_rows` 1 + `integration_tests::replay_reclaim` 2） |
| `cargo fmt --all -- --check` | EXIT=0 |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0（0 warning，1m54s） |
| `cargo doc --no-deps --document-private-items`（`RUSTDOCFLAGS="-D warnings"`） | EXIT=0 —— **首跑 EXIT=101** 红在本批新写的两处链接（模块常量里的 `[spawn_stale_run_reclaimer]` 未带类型前缀 ⇒ unresolved；公有方法文档链到私有 `[Self::reclaim_stale_run]`），按根改成代码 Span 后复跑（不是删注释、不是加 allow） |
| `cargo test -p governance` / `-p migration` | 24 passed / 15 passed |
| `tenant-audit --full --gate` | PASS：566 文件 / 候选 8 条 / 差集 0（新增 2 条登记后由 9 → 8） |

**前端（`stepby-vue`）**：

| 判据 | 读数 |
|---|---|
| `vitest run`（全量） | **277 文件 / 2736 例** 全过（相对 b176 的 275/2724 = **+2 文件 / +12 例**，恰为本批两枚新判据 8 + 4） |
| `check-vuetsc.mjs` | **0 条 / 0 文件**，活性探针 **2/2 命中** |
| `eslint src --max-warnings=0` | EXIT=0 |
| `prettier --check "src/**/*.{ts,vue}"` | `All matched files use Prettier code style!` |
| `vite build:prod` | EXIT=0（入口 `index-BDUYXV_0.js` / 166,632 字节） |
| `perf-budget` | 10/10（首屏 **442.3/480KB** gzip、CSS 35.2/40、全部 JS 1925.6/1950、单 chunk 258.4/300、两枚懒加载哨兵首屏命中各 0；首屏相对 b176 的 438.6 **+3.7KB** 即 14 枚新图标的实测代价，仍留 37.7KB 余量） |

**浏览器面（嵌入式 `:8080`，入口 `index-CU-1WCJg.js` / 166,623 字节）**：

| 判据 | 读数 |
|---|---|
| main 受影响 13 功能 | **155 / 155 通过 / 0 失败**（`_logs/b177_e2e_embedded.log`） |
| 控制台未分类错误 | 0（capture-hub：已知环境噪声 39 + 资源状态码 1 + 未分类 0） |
| 后端日志窗口 | ERROR/WARN 0 |
| 图标面 | 108 symbols / 14 图标 14 命中 / `undefinedIcons=[]` |

main / deep / a11y / actgate 的全量断面仍是各自上一轮数字（增量轮不重跑全量；下一次全量轮 b180）。

## 4 剩余挂账

- **N-177-A**：浏览器面本轮只跑受影响 13 功能（155 条判定），不是 166 功能的全量；b180 全量轮按影响面重跑。
- **N-177-B**：动态图标名只有运行时回退 + 监控，没有静态判据——手工建菜单 / 直改库里的未知名仍只能靠回退兜住。
- **N-177-C**：周期回收的陈旧判定用**单实例本地时钟**；跨副本时钟偏差由 180s 余量吸收，未做 NTP 校验。
- **N-177-D**：MySQL / PostgreSQL 实库未跑（延续 N-175-A：`STEPBY_SMOKE_DATABASE_URL` 未配置）。
- **N-176-B（不变）**：类型债基线 0，没有容差；`N-176-C`（EP 大版本升级后要复跑 `epModel.test.ts`）不变。

## 5 悬挂提交审计

**提交前**（三仓只读，基线 `docs/optimization/dangling-audit-baseline.json`）：根仓 0 枚 / stepby-axum 0 枚 /
stepby-vue 3 枚（`4c3689d` / `b4cf85f` / `84e032f`，均在上轮 `archived` 段在册）⇒ `✅ 无新增不可达提交`。

**提交后**：根仓 0 / stepby-axum 0 / stepby-vue 仍为那 3 枚；本批 `stepby-vue 9c43ef0` 提交时
lint-staged 又留了一枚备份 `156bf53` ⇒ 按树哈希尺定性并归档：

- `git rev-parse 156bf53^{tree}` 与 `9c43ef0^{tree}` **逐字符相同**（`28247be4992f0f04e48517cb21f4dfb9213e0ca5`），
  `git diff --name-only 156bf53 9c43ef0` **文件数 0** ⇒ 备份未携带任何未提交内容，钩子在提交时一字未改；
- 归档进 `refs/archive/lint-staged-backups`（新 tip `d8069a9`，双父 `8e1c32f` + `156bf53`），
  `rev-list` 覆盖 **121 枚**（原 120 + 本批 1）；逐枚证据写进基线 `dispositions`；
- 复跑审计：`✅ 无新增不可达提交`（合计 3 枚；`--update-baseline` EXIT=0）。**不做任何不可逆清理**。

**判据侧顺带修出的存量缺陷**：`scripts/dangling_audit.py` 的 `--update-baseline` 用
`subprocess.run(["date", "-u", ...])` 取时间戳——Windows 上没有 `date.exe`，写口直接
`FileNotFoundError`；而**读路径照常工作** ⇒ 这个写口坏了两批都没人发现（本批第一次真用它才红）。
已改为 Python `datetime.now(timezone.utc).strftime(...)`，落盘前后各跑一次审计（EXIT=0）。

**三仓提交**：`stepby-vue 9c43ef0`（图标） / `stepby-axum 0d4ec3e`（周期回收） /
根仓 `c2c6141`（台账 + 基线 + 指针）与回填提交。三仓工作树在回填前均为干净（只余本节的基线/脚本改动）。
