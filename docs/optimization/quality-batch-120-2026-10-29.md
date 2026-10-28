# 质量批次 b120（2026-10-29，全量轮）：恢复路由级分包与首屏预算三栏口径

> 档位：**全量轮**（用户节奏：每十轮一次全量；上一次全量是 b110）。
> 本批改动面：`stepby-vue` 的构建配置、PWA 预缓存上限、性能预算判据与两处判据夹具；
> 根仓新增两把门禁（`perfbudgetsynth` / `perfbudget`）。
> `stepby-axum` 本批**零改动**（仅接收重新构建的前端产物）。

## 1. 立项（先量后写）

### 1.1 缺陷形状：133 个路由页全部被内联进单个入口 chunk

`vite.config.ts` 的 `output.codeSplitting: false` 是历史上被迫的 workaround：Vite 8.1.5 /
Rolldown 1.1.5 在 element-plus 跨 chunk 引用处 panic。实测（本批第一次构建，`/tmp/b120_build_split1.log`）：

```
Rolldown panicked. This is a bug in Rolldown, not your code.
thread 'rolldown-worker' panicked at crates\rolldown\src\stages\generate_stage\compute_cross_chunk_links.rs:584:13:
Symbol "defaults_default" in "...element-plus/es/defaults.mjs" should belong to a chunk
```

代价由产物实测给出（b119 最终字节）：**入口 chunk 5,853,490 字节 / 1705.8KB(gzip)**，
`index.html` 只引用这一个 JS —— 登录页也要先下载整站（133 个视图 + monaco/quill/html2pdf/echarts）。

### 1.2 判据缺口：预算只有"总量"，没有"首屏"

`perf-budget.json` 的 `jsTotalGzipKb: 1800` 与 `singleJsChunkGzipKb: 1800` 在单 chunk 时代
是同一个量；分包后它们不再代表用户实际下载的量（总量含用户永远不会访问的路由 chunk）。
单靠"总量"会同时产生两种错误：① 首屏膨胀被懒加载 chunk 的"未超总量"掩盖；
② 懒加载带来的正常总量增长被当成退步。

### 1.3 同批勘察但本批不动的项（先量后写，各有实测成本）

分包之后首屏图变成可分解的（`index.html` 实测引用 **136** 个 JS/CSS，合计 624.7KB gzip），
逐文件量下来最大的五块是：

| 首屏块 | gzip | 成因 | 为什么不本批动 |
|---|---|---|---|
| `router-*.js` | **117.3KB** | 主体是 `router/index.ts` **静态 import 的 Layout 树**（b122 在最终产物上实测：chunk 120.7KB(gzip) / 399.7KB(raw)，含 `app-wrapper` / `sidebar` / `navbar` / `tags-view` 等布局标记；`__vite__mapDeps` 定义只有 15.4KB(raw) / 5.6KB(gzip)） | 压它要动 Layout 的加载时机（懒加载 / 延迟挂载），属另立批次；见 §5 已知边界 |
| `i18n-*.js` | **99.0KB** | `zh-CN`（180.6KB raw）+ `en-US`（184.0KB raw）**同时**进首屏 | 可把 `en-US` 改成按需 `import()`（切语言时 await）。但 `setLanguage` 要改成异步、`i18n-keys.test.ts` 的键集对账与 `localeFilesHaveIdenticalKeySets` 的装载面要跟着动，属独立批次（预期收益 ≈ 40KB gzip，需重测切语言全链） |
| `vue.runtime.esm-bundler-*.js` | 47.5KB | 框架本体 | 无可压空间 |
| `icon-*.js` | **42.1KB** | `src/components/SvgIcon/svgicon.ts` 的 `import * as components from '@element-plus/icons-vue'` 全量注册 | 模板里存在动态 `icon-class`（菜单/服务器配置可来自后端），改按需必须先建"名字→组件"的显式登记表并覆盖动态回退，漏一个 icon 就是空白图标；属独立批次 |
| `axios-*.js` | 18.1KB | 请求层 | 无可压空间 |

这四项都是**真实的**后续空间，但本批已改构建链并要跑全量轮 ⇒ 若现在再动 `src/`，
全量轮的权威字节就失效（AGENTS ㊲）。因此按实测成本登记为下一批候选，
不改判据、不预先放宽任何阈值。

## 2. 实施

1. **升级构建链**：`vite 8.1.5 → 8.3.5`（rolldown 1.1.5 → 1.2.15），同一份源码构建通过，
   移除 `codeSplitting: false`，恢复 `() => import('@/views/...')` 的路由级分包。
2. **PWA 预缓存上限收紧**：`maximumFileSizeToCacheInBytes` 20MB → 5MB。原 20MB 是为
   "单 chunk 约 9.5MB"放宽的；恢复分包后最大单文件是 html2pdf chunk（0.89MB raw），
   5MB 既留足余量，又让"某个 chunk 意外膨胀"在构建期失败而不是被悄悄预缓存。
   预缓存面保持"全部构建产物"（实测 576 条）——全路由离线可用是既有能力，不因分包砍掉。
3. **预算三栏化**（`perf-budget.json` + `scripts/check-perf-budget.mjs`）：
   - `initialJsGzipKb: 640` / `initialCssGzipKb: 60`：从 `index.html` 的 `<script src>` +
     `<link rel=modulepreload|stylesheet>` 解析入口及其静态依赖图，逐个文件 gzip 后求和
     （**用户首屏真正要下载的量**）；
   - `singleJsChunkGzipKb: 300`：单个懒加载 chunk 上限（防某页拖进巨型库）；
   - `jsTotalGzipKb: 1950` / `cssTotalGzipKb: 120`：全部 chunk 之和（构建/磁盘卫生），
     与首屏解耦并由口径说明写清——换尺与重设基线同批完成。
4. **判据自检与载体**：`--selftest` 14 组双向（引用解析去重与 CDN 归一、每一栏
   "只有它红"的排他断言、缺产物/引用缺失必须 exit 2、预算缺键必须拒绝）；
   接入根仓门禁电池 `perfbudgetsynth` + `perfbudget`（80 → 82 把），
   两仓 `ci.yml` 在预算本体前各加一步自检。
5. **节流判据随实测收紧**：slow-3g 的 `lcpMul` 5 → 3（实测 LCP 5360ms，上限 7500ms）；
   自检夹具改为**由倍数表派生**（原硬编码 9000/7201 在倍数收紧后把"两项都达标"的正控顶成越限——
   夹具记的是旧上限，这正是 b88 §12 那条"记数字不如记关系"的复现）。
6. **判据采集面**：分包后主套件 33 处「源码检查」只读入口 chunk ⇒ 30 条假红（见 AGENTS 前言 53(e)）。
   统一改走 `readAppSourceBundle()`（全部已发布 JS，自带目录 / chunk 数 / 总量三条 fail-loud 前置），
   每轮打「源码检查采集面：N 个 chunk / X.XXMB」自证。
7. **harness 的"死浏览器"不得产出产品结论**（全量轮实测后补）：deep 全量到 M81 时 Chromium 崩了，
   M81 的登录在死页面上无声失败（停在 `/login`、无错误提示）被记成产品失败；紧接的 M82 在
   `newContext` 上抛 `Target page, context or browser has been closed` 才暴露真相。修法是在
   `runner.mjs` 的 `!loggedIn` 分支加**活体探针**（`browser.isConnected()` + `!page.isClosed()` +
   `page.evaluate(() => 1)`），不可用即并入既有的"浏览器失联 ⇒ 重启并重试本模块"通道，绝不记产品失败；
   页面仍活着的登录失败照旧记失败（对照组，见 §3 变异 C/D）。

8. **夹具的回收通道补一条**（全量轮 testdata 实测后补）：b119 的 F145 用 `e2e119_<随机>` 造字典
   类型 + 11 条数据，正常路径在用例 `finally` 里 API 自清；**中断轮**（被 kill / 清理请求失败）
   留下的类型行不带 `del_flag='2'`，既不在既有 `e2e%` 软删那一步、也不在 `i18n_test_` 族
   ⇒ 全量轮 testdata 报 **14 个命名族**（7 个类型 × 2 列，共 77 行）在库中累积。
   修法两条：① F145 的夹具族改名为 `e2e145_`（与 `e2e140-`/`e2e75-` 同约定），
   ② `residue-cleanup.mjs` 增加按 `dict_type GLOB 'e2e[0-9]*'` 收口的两步（命名族判据，
   种子字典类型不命中），并对运行库执行一次清理（实测删 77 行）⇒ testdata 复跑 PASS。

## 3. 判据与盘上变异

| 变异 | 刀口 | 结果 | 还原 |
|---|---|---|---|
| A | `perf-budget.json` 的 `initialJsGzipKb` 640 → 500 | `EXIT=1`，**只有** `R102-PERF-011` 红（573.4 > 500） | `cp -p` 还原，`cmp` 逐字节相同，复跑 `EXIT=0` |
| B | `vite.config.ts` 重新加回 `codeSplitting: false` 并重建 | `R102-PERF-011` 1704.8 > 640、`R102-PERF-012` 79.8 > 60、`R102-PERF-006b` 1704.8 > 300 三项红；且 PWA 5MB 预缓存上限**直接让构建失败**（5.85MB 单 chunk 不被预缓存 ⇒ `PLUGIN_ERROR`，`EXIT=1`） | `cp -p` 还原配置（`cmp` 相同），重建 + `sync-embedded`，预算 8/8 绿，入口 `index-viVoJY5u.js` |
| C | `runner.mjs` 的活体探针短路（`if (false && !alive)`） | 探针 A（登录 false + 浏览器已关）**恰好翻红**：失联重试 0 次、预算用尽 0、冒出 1 条「登录 - login 失败」产品失败行；对照组 B（页面仍活 + 登录 false）保持绿 | `cp -p` 还原，`cmp` 逐字节相同；复跑 `PROBE_RESULT A=OK B=OK` |
| D | 对照组方向（页面活着必须记失败） | 未单独变异：C 的变异下 B 仍绿 ⇒ C 只红 A、不红 B，两条腿互相独立，修复没有把真登录失败一起洗掉 | — |

变异 B 同时证明了两件事：新预算能抓住"退回单 chunk"这一原始缺陷形状；
PWA 上限收紧后，单 chunk 时代那条 workaround 即使被重新加上也无法**构建成功**。

## 4. 验证（全量轮）

### 4.1 浏览器全量（断面与判据）

| 套件 | 读数 | 凭证 |
|---|---|---|
| main | 145 功能 / **1288 断言 / 1288 通过 / 0 失败 / 8 SKIP**；窗口 17:06:44–17:41:09Z；入口 `index-viVoJY5u.js` / 161,030 字节（段首预检"新鲜且与服务一致"） | `tests/e2e/_logs/b120_main3.log`；clickfail `main-clickfails.json` = full=true / 145 计划=入场 / 失败 0 / 未救回 0 / 形状 0 / 探针 OK |
| deep | **96 模块 / 1410 ✅ / 0 ❌ / 32 SKIP**，3010.7s；权威轮窗口 18:58:06–19:48:24Z；数据集 full=true / 96 计划=入场 / 1442 判定行 / 环境断网 0 | `/tmp/b120_deep4.log`（最终产物 `index-CHPh1bj5.js` 上重跑）；首轮 round3（`tests/e2e/_logs/b120_deep3.log`）是 **1402 ✅ / 1 ❌ / 32 SKIP**，那 1 ❌ = M81「登录」——**Chromium 崩溃的连带账**（见 §4.2）；1410 = 1402 + M81 复跑的 8，逐条对得上 |
| a11y | **56 路由 / PASS=560 / FAIL=0**；入口 `index-CHPh1bj5.js` / 161,030 字节 | `/tmp/b120_a11y_final.log` |

**三次作废/拦截（逐次诚实记录）**：

1. round 1（17:00 前）在分包产物上跑出 F37–F40/F44 共 30 条假红 —— 根因是"源码检查"只读入口 chunk，
   按 AGENTS 前言 53(e) 修采集面后作废，不记进任何数字。
2. a11y 首次启动（18:30:35Z）被 `build-freshness` **当场拦下**：`vite.config.ts` 比产物新 55.3 分钟
   ⇒ 「产物陈旧」EXIT=1。这不是判据误报，而是 b120 自己改了构建配置后**必须先重建**
   （本轮在改完 `vite.config.ts` 注释与 `runner.mjs` 后重建两次，见 §4.3）。
3. deep M81 的 ❌ 经取证是浏览器崩溃（M82 紧接报 `browser.newContext: Target page, context or
   browser has been closed`，runner 自动重启 1 次后 M82 起全部正常），**不是产品缺陷**（§4.2）。

### 4.2 M81：一次"死浏览器被记成产品失败"的实测与根修

- 现象：`[18:22:15] ❌ 登录失败: url=/login（无错误提示）` → `❌ FAIL [M81] 登录 - login 失败`。
- 取证：`[18:22:17] 🔌 [M82] 浏览器失联（browser.newContext: Target page, context or browser
  has been closed）——第 1/2 次重启后重试本模块`；M82 起 15 个模块全绿 ⇒ 崩的是 Chromium，
  不是后端或登录链路（同一时段 main 的登录链路与后端日志无异常）。
- 根因：`runner.mjs` 只在**模块体内抛错**时识别"浏览器失联"；`login()` 在死页面上是**返回 false**
  （不抛错），于是 M81 走进"登录失败 ⇒ 记产品失败"那条分支。
- 根修：`!loggedIn` 分支加活体探针（`browser.isConnected()` + `!page.isClosed()` +
  `page.evaluate(() => 1)`），不可用即 `throw` 到失联重启通道。盘上变异 C/D 见 §3。
- 复验（最终产物 `index-CHPh1bj5.js`）：M81 单模块 **8 ✅ / 0 ❌**（`/tmp/b120_deep_m81_final.log`，
  57.6s），且不再出现"登录失败"分支。

### 4.3 最终字节与产物的对账

- 改完 `vite.config.ts`（注释整理）与 `runner.mjs` 后重建两次：build#2 入口 `index-1xDZKbvn.js`、
  build#3 入口 `index-CHPh1bj5.js`，**两者均 161,030 字节**；逐字节对账 **60 字节 / 11 个区间**，
  逐条都是 chunk 名哈希引用（`index`/`router`/`RightToolbar`/`config` 四个文件名），
  没有一处落在业务代码上 ⇒ "重建噪声类"= 内容哈希级联，不是产品变化。
- 产品源码零改动由 `git diff --stat -- stepby-vue/src` 为空坐实 ⇒ 全量轮（build#1）与最终产物
  （build#3）之间只隔构建时间戳与上述哈希级联。
- 最终产物上的复验（全部重跑，不靠推断）：main F37–F44 = **71/71**（`/tmp/b120_main_srcchk_final.log`）、
  deep M81 = **8/0**、a11y 全站 = **560/0**、`perf-budget` = **8/8**（入口 `index-CHPh1bj5.js`）。

### 4.4 门禁电池（82 把）与数据面

**最终一轮（最终字节）**：`python scripts/run-gates.py` ⇒ **PASS 82 / FAIL 0 / UNRUN 0（621s）**
（`stepby-vue/tests/e2e/_logs/b120_gates_final.log`，82 条 `--- <name> EXIT=0` 凭证逐条回数）。
首轮 80 / 1 / 1 两处非绿均已按根因处置：

| 判据 | 首轮 | 根因 | 处置 | 复跑 |
|---|---|---|---|---|
| `testdata` | FAIL（14 个命名族 / 77 行） | b119 F145 的字典夹具在被 kill 的轮次里没有清理通道 | 夹具族改名 `e2e145_` + `residue-cleanup` 增 `dict_type GLOB 'e2e[0-9]*'` 两步 + 清一次运行库（77 行） | ✅ 全项 0（`b120_gate_testdata2.log`） |
| `endpcov` | UNRUN（基线窗口陈旧） | 首轮 deep 数据集窗口 17:41–18:30 与基线 04:42–05:33 不同断面（且该轮 M81 崩溃 ⇒ 少 2 条 oauth 端点） | 重跑 deep 全量（deep4，M81 恢复）后同批 `--update-baseline --operlog`：**106 → 106，无放松**；`--gate` 通过 | ✅ 197 路由 / 106 未触达 = 基线 / todo 0 |

最终一轮的关键读数（均为本轮实测）：

| 判据 | 读数 |
|---|---|
| `vitest` | 181 文件 / 1815 例，EXIT=0（34.1s） |
| `vue-tsc` / `eslint` | EXIT=0（17.6s / 21.1s） |
| `libtest` | 1808 passed / 0 failed / 1 ignored（162.4s；后端零改动，与 b117 同数） |
| `backendlog` | 窗口 17:00–19:55Z：**3699 条**（INFO 3632 / WARN 65 / ERROR 2）/ 扫描 67 全部已登记 / 未登记 0 / 非 tracing 0 / 允许表未命中 0 / 整机停顿 0 |
| `operlog` | 同窗口：操作 809 / 失败 134 / 已登记 134 / 未登记 0 / 允许表 83 条 |
| `actgate` | 56/56 页落定（最慢 3700ms）/ 覆盖率 100% / **backlog 44 → 40** / stateLocked 22 → 22 / 行内动作面 100%；ℹ 4 页点击数 +1（动作与覆盖不变） |
| `storm` | 658 键 / 83524 次，无密度退步（1 项相对翻倍但增量 < 25 次，仅记 ℹ） |
| `clickfail` | 形状 3 类 / 失败 9 / 未救回 1 / 已登记 1 类 / 未登记 0；探针 OK |
| `consolexempt` | 11 条登记全部命中（16 次）/ 兜底 0 |
| `perfbudget` | 8/8：首屏 573.4/640KB + 52.3/60KB、单 chunk 258.4/300、总 JS 1841.6/1950、CSS 109.5/120、单图 126.4/140、字体 0/100、三方 0/0 |
| `testdata` / `endpcov` / `dangaudit` / `tenant` / 静态面 11 把 | 全 PASS（见上表与 §6） |

> 台账与 `AGENTS.md` / `TESTING.md` 在电池跑批期间仍在写入，因此**静态文档 6 把**
> （`mdtable` / `heading` / `docnum` / `recover` / `nclaim` / `pcdisc`）在最终文档上**单独复跑一次**，
> 全部 PASS；其余 76 把与文档字节无关。

### 4.5 已知的信息性差异（不判红、不登记豁免）

- `actgate` 4 页「点击 8→9 / 11→12 / 14→15 / 17→18」：动作与覆盖均不变，只是采集到的点击次数 +1；
  该量不参与棘轮（棘轮只看动作/覆盖/backlog/stateLocked/行内动作面）。
- `storm` 的 `PUT /system/oauth/provider/N/status` 多 1 次：低于绝对下限 25 次/轮，按 ⑱ 只留痕。


## 5. 边界与已知限制

- **首屏仍是 573.4KB(gzip)**：其中 router chunk **120.7KB(gzip)**（b122 在最终产物上实测）。
  本行原文写"router chunk 内的 Vite `__vite__mapDeps` 表约 118KB(gzip)"，**归因错误**：
  实测 `__vite__mapDeps` 定义只有 15.4KB(raw) / 5.6KB(gzip)，chunk 主体是
  `router/index.ts` 静态 import 的 Layout 树。当前不单独设闸，登记为已知边界；
  若将来要压，得改 Layout 的加载时机（懒加载 / 延迟挂载），"减少 chunk 数"不能回收它，
  属另立批次。
- **预缓存全量 chunk**（576 条，后台下载）：保留"任意路由可离线"的能力；首次访问的
  SW 安装流量与改造前同量级（单 chunk 5.85MB → 分包合计约 6MB raw），但**渲染路径**
  从 5.85MB 降到 1.89MB raw / 573.4KB gzip。
- `initial*` 只统计 `index.html` 直接引用的 JS/CSS；由 CSS 触发的图片/字体不在内
  （由 `imageMax` / `fontTotal` 两栏约束）。
- 构建产物 `dist` 与嵌入目录 `stepby-axum/frontend-dist` 的同步仍由 `sync-embedded.mjs` 保证；
  分包后实测镜像 942 个文件（跳过 0 个 `.map`），入口解析仍恰好一个 `<script src>`。

## 6. 收口

### 6.1 文档刷新

- `AGENTS.md`：前言新增第 53 条（a–e：首屏/总量三栏、变异 B 与 PWA 上限、夹具由倍数派生、
  两种"没测到"必须 EXIT=2、源码检查采集面）；门禁电池行 **80 → 82 把**并写 b120 实测；
  main / deep / a11y 三行的现行数字改为本轮实测；补漏门禁行 `perf-budget 6/6 → 8/8`。
- `TESTING.md`：门禁电池 **80 → 82 把**、新增预算命令两行、b120 全量读数。
- `stepby-vue/docs/performance.md`：把"单 chunk"限制改成 b120 的路由级分包与三栏预算。
- `stepby-vue/tests/e2e/RUN-RECIPE.md`：新增 **§3.117**（源码检查的采集面 + 派生夹具）。
- `docs/optimization/OPTIMIZATION_PLAN_ROUNDS101-102.md`、`scripts/recovery_gap_allow.json`：
  把 "codeSplitting:false" 标为历史，指向本轮口径。
- `docs/optimization/current-baselines.json`：main.checks 1288 / deep 96·1410·32 / gates 82。

### 6.2 三仓树哈希与悬挂审计

| 仓 | 提交 | 提交前 `git write-tree` | 提交后 `HEAD^{tree}` | 结论 |
|---|---|---|---|---|
| `stepby-vue` | `ce7b502`（15 文件） | `7052f78cef5f75222d19bb59c1f7e5ec387107b5` | 同左 | pre-commit 钩子（eslint --fix + prettier --write，8 个 js/mjs + 5 个 json/md）**一字未改** |
| `stepby`（根） | `d07ff34`（9 文件） | `563aa2673b4a398754a43a1b3ddcdcff57461e9e` | 同左 | 无钩子；两枚逐字符相同 |
| `stepby-axum` | 无改动 | — | — | 本批零改动（仅接收重建的前端产物，产物目录不入库） |

**悬挂审计**（只读，`--branches --tags`）：提交时 lint-staged 留下备份 `8123d1395d734b110dc221e1bb3162710bc6e1fb`。
其 `^{tree}` 与提交后 `stepby-vue HEAD^{tree}` **逐字符相同**（`7052f78c…`）、`git diff --name-only 8123d13 HEAD`
为 **0 文件** ⇒ 结构上未携带任何未提交内容（比 b86 §12 的分层回查便宜且更强）。已
`git commit-tree HEAD^{tree} -p <旧 tip> -p 8123d13` 归档进 `refs/archive/lint-staged-backups`（新 tip `2a1101de`，
逐枚 `rev-list` 核对 **55 → 56 枚**），证据写进基线 `dispositions`（57 条）后 `--update-baseline` 走登记通道落盘。
复跑三仓：根 0 / axum 0 / vue 1 枚（`b4cf85f`，即上批归档提交本身，已在基线）⇒ **✅ 无新增不可达提交**。

