# 质量批次 b121（2026-10-29，增量轮）：首屏 i18n 按需 + 图标目录分包与语言切换可靠性

> 档位：**增量轮**（用户节奏：每十轮一次全量；上一次全量 b120，下一次全量 b130）。
> 本批改动面：`stepby-vue` 的 i18n 装配、图标注册、`main.ts` 启动序、LangSelect、两处 e2e 判据、
> 性能预算脚本与预算值；根仓文档与基线。`stepby-axum` **零改动**（只接收重建的前端产物）。
> 本批**未增删门禁**（仍 82 把），未跑全量 battery（增量轮口径）。

## 1. 立项（先量后写）

b120 台账 §1.3 把首屏前五块逐块量过，其中两块被明确登记为"下一批候选"：

| 首屏块（b120 拆分后） | b120 实测 gzip | 成因 |
|---|---|---|
| `i18n-*.js` | **99.0KB** | `zh-CN`（180.6KB raw）与 `en-US`（184.0KB raw）**同时**进首屏 |
| `icon-*.js` | **42.1KB** | `svgicon.ts` 的 `import * as components` 全量注册 293 个图标 |

本批把这两块都做掉，判据先行、读数收口：

- 首屏 JS：**573.4KB → 499.2KB（−74.2KB / −13%）**；首屏 CSS 不变（52.3KB）。
- 其中 i18n 懒加载贡献 **45.2KB**（反事实：只做 i18n 时首屏 528.2KB，见 §3 M2 的构建读数），
  图标目录分包贡献 **29.1KB**（同样是 528.2 − 499.2）。
- 代价：全集副本只进懒加载 chunk（`IconsDialog-*.js` 44.36KB gzip / 171.87KB raw），
  全部 JS chunk 之和 **1841.6 → 1856.6KB（+15.0）**——"首屏变小、总量略增"是分包副本的必然账，
  预算表按三栏分别记录，不合并。

## 2. 实施

### 2.1 图标：显式注册表 + 设计器全集按需

1. `src/components/SvgIcon/svgicon.ts` 由 `import * as components`（293 个全量注册）改为
   **91 个显式登记**（`elementIcons`）+ `resolveElementIcon(name)`（未命中回退 `Menu`）。
   名单来源是**生产码里会以名字出现**的图标并集：模板直接标签、模板未绑定属性
   （`icon="Refresh"` / `prefix-icon="Search"`，Element Plus 按全局组件名解析字符串）、
   脚本里的字符串图标值（如 `dashboardLayout.ts` 的 widget 图标）。对"文件内已显式 import
   的标签"取超集登记，只多花几 KB，绝不出现空白图标。
2. `views/dashboard/WidgetCard.vue` 删掉 `import * as ElIcons`，改走 `resolveElementIcon`。
3. `views/tool/build/IconsDialog.vue`（唯一全集消费者）改为
   `import * as ElementPlusIconsVue from '@element-plus/icons-vue?catalog'`。
   查询后缀让打包器把它视为**另一个模块实例**，全集副本只进设计器 chunk；
   模板改为 `<component :is="iconComponents[icon]" />`，不再依赖全局注册名。
   类型声明 `src/types/element-icons-catalog.d.ts` 把该模块映射回原包导出。
4. 为什么必须用 `?catalog` 而不是普通导入：`@element-plus/icons-vue` 的 `dist/index.js`
   是**单一 ESM 模块**，首屏的具名导入与设计器的 `import *` 共用同一模块实例 ⇒
   打包器无法把"同一模块的一部分"拆到懒加载 chunk（b121 首次构建实测：改完注册表后
   首屏仍 42.4KB，全集纹丝不动地留在首屏）。`?catalog` 切断共享，才真正拆开。

### 2.2 i18n：en-US 按需 + 启动序 + 切换结局

1. `src/i18n/index.ts`：`zh-CN` 静态内置（默认语言 + 兜底），`en-US` 改 `() => import()`；
   `loadLocale` 幂等 + 并发去重 + 失败留痕（失败**不改**当前语言）；
   `loadLocaleWithTimeout` 8s 上限；`ensureInitialLocale()` 只接受已知持久化值（非法值回落
   zh-CN 且不改写存储），装载成功后应用语言并同步 `<html lang>`。
2. `src/main.ts`：把 `app.use(router)` 从顶层移到 `startApp()`，**先 `await ensureInitialLocale()`
   再 `app.use(router)` 再 `mount`**——初始导航会触发 permission 守卫里的布局挂载，
   若语言包尚未就绪会出现"首帧中文再跳英文"；顺序由形状锁钉住（M6）。
3. `setLanguage` 变异步并返回 `{ ok, applied, persisted }`；`switchOutcome` 归一成四种结局
   （`failed / superseded / switched / switched-not-persisted`）；连点用 b119 的
   `createLatestGuard` 票据，"最后一次点击生效"（M4）。
4. `LangSelect` 按四种结局分别提示（失败 / 静默被取代 / 成功 / 已切换但偏好未保存），
   文案 zh/en 同步新增 `switchFailed` / `switchNotPersisted`。
5. 测试：`i18n/index.test.ts` 重写为异步契约（7 例 → 5 例，原"启动读取 localStorage"两例
   由 `lazyLocale.test.ts` 以更真实的重导模块方式覆盖）；新增 `lazyLocale.test.ts` 11 例
   （启动已存 en / 非法值回落 / 加载失败 / 切换失败 / 四种结局 / 持久化失败 / 连点竞态 /
   超时 + 三条接线形状锁）。新增 `elementIcons.guard.test.ts` 8 例（见 §2.3）。

### 2.3 判据：名字级图标对账 + 首屏哨兵

1. `src/components/SvgIcon/elementIcons.guard.test.ts`：扫描全部 `.vue` 的模板标签与未绑定
   `icon|prefix-icon|suffix-icon` 属性、以及生产 `.ts` 里的 `icon:` / `titleIcon:` 字符串，
   逐个与 `@element-plus/icons-vue` 的真实导出对账。采集面自证（`vueCount>180`、`tsCount>250`、
   名字 ≥80、must-hit `Folder/Document/Refresh/Grid/Search`）；注册表每个键必须是真实导出；
   `svgicon.ts` 不得回到 `import *`；注册必须经 `main.ts` 生效；设计器必须以 `?catalog` +
   组件对象渲染；WidgetCard 不得直接引用图标包；配合成双向（标签 / 属性 / 脚本 / 注释 / 拼错）
   与**活性**用例（往真实 `.vue` 模板插一条 `icon="Cpu"`，同一个扫描器必须抓到）。
2. `scripts/check-perf-budget.mjs` 新增 `R102-PERF-013`：以哨兵 `IceCream`（只存在于全集、
   91 个登记图标里没有它）判"全集是否只进懒加载 chunk"。首屏命中必须为 0。
   **两种失败必须分开**：哨兵在首屏命中 ⇒ 真实回归（PERF-013 红）；哨兵在全部产物里都找不到
   ⇒ 判据输入坏了（EXIT=2）。第一版把两者都当输入坏（M2 实测：设计器改回普通导入时首屏
   528.2KB、哨兵只在首屏，判据打 EXIT=2 而不是 PERF-013）——那会把"回归"报成"判据坏"，
   把人支使去修判据；本批按根修并补 ⑯b 双向。
3. `perf-budget.json`：`initialJsGzipKb` 640 → **560**（当前 499.2，余量约 12%）；
   新增 `iconCatalogInInitial: 0`（缺键拒绝判据）。收紧方向与"首屏变小"同向，
   不是把更大的总量签进预算。

## 3. 盘上变异（每条只红自己那条腿，还原 `diff -q` 逐字节一致）

| # | 变异 | 期望红 | 实测 |
|---|---|---|---|
| M1 | 注册表对象里删掉 `Folder`（**不是** import 列表） | 图标守卫"未登记：Folder" | `Tests 1 failed / 7 passed`，失败文案 `未登记：Folder`；还原 md5 `48f7dc33…` 一致 |
| M2 | 设计器 `?catalog` → 普通导入，重建 | 仅 `R102-PERF-013` 红、首屏回到 528.2KB | 首屏 **528.2KB**、仅 PERF-013 红（首轮误判 EXIT=2，见 §2.3-2 的根修） |
| M3 | `en-US` loader 改成 reject | 启动回退 / 切换失败 / 形状锁 | 3 条红：启动已存 en、持久化失败、en-US 必须动态 import |
| M4 | 删掉 `switchGuard.isCurrent(ticket)` 判票 | 连点竞态 | 1 条红：连点竞态（1 failed / 10 passed） |
| M5 | `switchOutcome` 忽略 persisted | 结局归一 | 1 条红：四种结局各归其位 |
| M6 | `main.ts` 启动序改回 `use(router)` 先于 `await ensureInitialLocale()` | 启动序形状锁 | 1 条红：main.ts 必须在 app.use(router) 之前 await |
| M7 | `applyHtmlLang` 不写 `document.documentElement.lang` | 启动语言落地 | 1 条红：启动已存 en（`expected 'zh-CN' to be 'en-US'`） |
| M8 | 预算脚本把"只在首屏"改回抛 InputError | ⑯b 双向 | 1 条红：⑯b（文案点名"抛了：…"），其余 18 条绿 |

M1 首轮变异删错了位置（删的是 import 列表里的 `Folder,`，模块引用未定义标识符、整文件加载失败，
红在 `Tests no tests`）——按 AGENTS ㉖ 重做在注册表对象上，才得到预期的那条腿。

## 4. 读数（全部本轮实测，取自最终字节）

- 构建：入口 `index-BUlLfuY3.js` / 161,007 字节（62.2KB gzip）；图标全集在
  `IconsDialog-C43wAIzI.js` / 171.87KB raw（44.36KB gzip）；首屏 **499.2KB**、CSS 52.3KB、
  全 JS 1856.6KB、单 chunk 258.4KB、全 CSS 109.5KB、单图 126.4KB、字体 0、第三方 0、
  图标首屏命中 **0**；`perf-budget` 9/9，自检 **19/19**。
- 单测：`vitest` **183 文件 / 1832 例** EXIT=0（31.01s；相对 b120 的 181/1815 净 **+2 文件 / +17 例**
  = 新增 8 + 11、`i18n/index.test.ts` 7 → 5；`/tmp/b121_vitest_final.log`）；`vue-tsc` EXIT=0；`eslint`（src / scripts / tests/e2e 的 main.mjs 与 deep-e2e.mjs）EXIT=0（`/tmp/b121_eslint_final.log`）。
- 浏览器（最终产物，`:8080` PID 24100，`build-freshness` 预检"入口 `index-BUlLfuY3.js` / 161,007 字节 —
  新鲜且与服务一致"）：
  - main 受影响 4 功能（F12 i18n 全链 / F33 错误页与 Dashboard / F36 工作台与快捷键中心 /
    F108 表单构建器含图标选择器）= **37 断言 / 37 通过 / 0 失败**（`/tmp/b121_main_final.log`）；
    F12 新增两条判据：刷新后仍以 en-US 启动（`lang=en-US, 表头=true`）、切回中文以
    `html lang` 实测收局（`lang=zh-CN`）。
  - deep 受影响 4 模块：M5 **27✅**、M10 **4✅**、M30 **8✅**、M72（表单设计器，含 IconsDialog）
    **10✅**，合计 **49✅ / 0❌**（`/tmp/b121_deep_final_m5/m10/m30/m72.log`）。
  - a11y 全站 56 路由 / **PASS=560 FAIL=0**，入口 chunk 同上（`/tmp/b121_a11y_final.log`）。
- 静态/文档面：`mdtable` / `headingsynth` / `heading` / `recover` / `assertscan` / `flagdisc` /
  `nclaimsynth` / `nclaim` / `pcdisc` / `perfbudgetsynth` / `perfbudget` / `freshsynth`
  **PASS 12 / FAIL 0 / UNRUN 0**。
- 未跑（增量轮口径，见 §6）：main 全量、deep 全量、82 把电池整跑、backendlog / operlog /
  actgate / clickfail / endpcov / storm（它们依赖全量浏览器断面）；`stepby-axum` 零改动 ⇒
  后端族（libtest / clippy / fmt / docgate / cfgparity / prodsynth 等）结构性不受影响。

## 5. 同批修掉的既有缺陷（不是本批引入，但同链路）

1. **F12 的"切回中文"从未生效**：英文态下该选项文案是 "Simplified Chinese"（i18n 正确行为），
   而恢复步骤按 `简体中文` 定位 ⇒ 结构上永远命中不到。全量轮之所以没炸，是因为紧随其后的
   F13 会登出并清存储，把语言顺手带回中文；子集跑（跳过 F13）才会暴露成"后继功能全英文"。
   本批改为"首个未禁用项"并新增一条判定（`切回中文（html lang 落地）`）。
2. **`main.mjs` 的注释仍在说"点击 English 触发页面 reload"**：b121 起切换不再重载，
   判据改为轮询 `documentElement.lang`（与 deep M10 同口径），并补"刷新后仍以 en-US 启动"
   的启动路径判据（把懒加载启动从"只有单测"提升到真浏览器）。

## 6. 已知边界与负结论

- **单 ESM 图标包无法部分分包**：具名导入与 `import *` 共用模块实例，唯一可行拆法是制造第二
  模块实例（`?catalog`）。代价是全集在懒加载侧**多存一份**（+44.36KB gzip），只影响访问设计器的
  用户；总量预算因此略升，已在三栏口径中分开记录。
- **首帧语言是无 DOM 证据的时序属性**：本批只以"刷新后 `<html lang>` + 表头语言"证明启动路径，
  没有断言"第一帧不是中文"。该属性要抓需要 mutation-observer 级别取证，性价比低，按实登记。
- **deep M10 仍只有 4 条判据**（页面中文残留扫描为主），切语言链路的强度主要由 main F12 承担；
  两者不重叠、也不互相替代。
- **`LangSelect` 的 `currentLang` 与实际 locale 的单一事实源仍是 vue-i18n**（组件内仅做展示态，
  唯一写入点是 `setLanguage`）；本批没有引入第二份"当前语言"状态。
- **e2e 子集不能拿全量轮的"0 失败"当证据**（本批 F12 缺陷正是这样潜伏下来的）：
  子集选择必须覆盖"前序功能会改变全局状态（语言/主题/尺寸）"的恢复路径。

## 7. 提交面

- 三仓提交（`stepby-axum` 本批零改动、`frontend-dist` 为其 gitignore 产物，故实际两笔），根仓无 remote（不推送）；
  提交前手跑钩子动作（`eslint --fix` + `prettier --write`），重建嵌入产物并重跑受影响判据。
  `stepby-vue` 提交 `ca0b02d`：提交前 `git write-tree` = 提交后 `HEAD^{tree}` = `f6ff8e7ee95c52b1995dc7d2cd3cd5b158a1aedf`（钩子一字未改）；
  根仓提交 `75a0995`：`8493745ecb2488eaf06644060e82697f5c4c95b8` 前后一致。
- lint-staged 备份：`stepby-vue` 提交 `ca0b02d` 留下 `03a50785f4319427c68ee3fc98cb1dd705742dcf`，其 `^{tree}` 与提交后
  `HEAD^{tree}` 逐字符相同（`f6ff8e7e…`）且 `git diff --name-only 03a5078 HEAD` 为 0 文件 ⇒ 未携带任何未提交内容；
  归档为 `10df15d0…`（`refs/archive/lint-staged-backups`，`archived` 56 → 57），证据写进 dispositions 后
  `--update-baseline` 落盘，复跑三仓审计 **0 枚新增**（仍剩的 1 枚 `b4cf85f` 是 b119/b120 已登记的归档提交）。
  不执行任何不可逆清理。
