# 质量批次 b124（2026-10-29，增量轮）：失败响应的追踪号闭环 + 构建告警闸

> 档位：**增量轮**（上一次全量 b120，下一次全量 b130；b121–b124 均为增量轮）。
> 本批改动面：`stepby-vue` 的请求层（`utils/request.ts` + 新增 `utils/traceId.ts`）、
> `utils/errorHub.ts`、`layout/components/ErrorMonitor/index.vue`、i18n 两份文案、
> 构建配置（`utils/buildWarnings.ts` + `vite.config.ts` + `vite/plugins/*` 的相对导入后缀 +
> `vitest.config.ts`）、三处循环依赖的根修（`utils/dynamicTitle.ts`、`store/modules/permission.ts`、
> 新增 `utils/reloginHandler.ts`）、新增 `utils/sessionToken.ts` 与 `MySessionPanel.vue` 接线、
> `tests/e2e/main.mjs`（F148）；根仓台账、AGENTS、TESTING、RUN-RECIPE、基线。
> `stepby-axum` **零改动**（只接收重建的前端产物）。本批**未增删门禁**（仍 82 把），
> 未跑全量 battery（增量轮口径；受影响与静态/文档面判据逐把实跑，见 §4）。

## 1. 立项（先量后写）

### 1.1 追踪号：后端一直在发，前端一个读取点都没有

后端 `src/middleware/request_id.rs` 优先复用入站 `X-Request-Id`（缺失才生成 UUID），
`src/common/error.rs:407-424` 经 task-local 把**同值**写进响应体 `trace_id` 与响应头 `X-Request-Id`；
前端 `generateRequestId()` 本就每请求注入该头。也就是说：

- 服务端日志、`oper_log`、响应头、响应体里**都有同一个 ID**；
- 但 `git grep trace_id stepby-vue/src` 在改造前**只有类型声明**，没有任何消费点——
  用户报障时屏幕上只有「操作失败」，运维只能按时间盲搜日志。

这是"写了没接线"的典型（AGENTS 前言 ⑮）：能力存在、出口不存在。本批把它接成一条闭环：
**响应头/体 → 拦截器 → errorHub → 右上角错误监控面板（可见、可复制）→ 用户贴给运维 → 后端按 ID 反查**。

### 1.2 构建告警：五类"一定有问题"的告警此前无人判

b123 修掉 `ErrorMonitor` 的无效动态导入时实测过：构建器每轮都在报 `[INEFFECTIVE_DYNAMIC_IMPORT]`，
**没有任何判据读构建输出**，所以静默了三个批次。深入盘点后按"为什么一定有问题"筛出五族：

| code | 为什么在这棵树上必然有问题 |
|---|---|
| `INEFFECTIVE_DYNAMIC_IMPORT` | 目标已被静态导入 ⇒ 懒加载 chunk 根本不存在，分包/首屏预算量到的是另一棵依赖图 |
| `CIRCULAR_DEPENDENCY` | ESM 循环依赖靠 live binding，初始化顺序一变就是 TDZ「Cannot access before initialization」白屏 |
| `MISSING_EXPORT` | 打包不报错、运行时拿到 `undefined` 才崩 |
| `UNRESOLVED_IMPORT` | 产物里留下一个跑起来才 404 的请求 |
| `EVAL` | 本站 CSP 是 `script-src 'self'`，`eval/new Function` 在生产必然被浏览器拒绝（dev 能跑、上线必挂） |

`SOURCEMAP_BROKEN` 等"可能是环境问题"的告警**刻意不入册**——判据只收"能逐条说出为什么必然坏"的族，
否则第一个误报就会被人加豁免，闸随即失效。

### 1.3 先量两处 rolldown 的默认行为（否则闸是空的）

- `.pnpm/rolldown@1.2.15/.../create-bundler-option-DzNR1xQS.mjs:1445/1467` 实测：
  `checks.circularDependency` 与 `checks.ineffectiveDynamicImport` **默认 false**，
  不开时 `onwarn` 根本收不到这两类事件；
- 用最小 rolldown 直连探针实测：**即使开启 `ineffectiveDynamicImport`，1.2.15 也不发告警**
  （静态导入 + 动态导入同模块的最小样例，onwarn 零调用）。
  ⇒ 该族只能靠**代码形状锁**（b123 的 `routerStaticImport.guard.test.ts`）兜底，
  不能把"构建器会报"当成判据。这条如实登记，不把没发生的事写成"已覆盖"。

## 2. 实施

### 2.1 追踪号闭环

**读取侧单一出口**（新增 `src/utils/traceId.ts`）：

- `normalizeTraceId(value)`：trim、长度上限 128、**逐字符码点**拒绝空白与控制字符
  （`/\s|\u0000-\u001f/` 这类正则会被 `eslint no-control-regex` 拦，改成
  `for (const ch of id) { const code = ch.codePointAt(0) ?? 0; … }`）。ID 会被拼进
  toast / DOM / 日志，不是富文本。
- `readTraceIdFromBody` / `readTraceIdFromHeaders` / `pickTraceId(body, headers)`：
  **body 优先、header 兜底**——网关 HTML 错误页没有 JSON 体，但响应头仍可能带 ID。
- `attachTraceId(err, id)`：挂到 Error 的 `traceId` 字段（`TracedError`），供 `download()` 等
  不从 errorHub 取值的链路复用。

**写入侧覆盖全部失败出口**（`src/utils/request.ts`）：

- 成功拦截器：`pickTraceId(data, res.headers)` 后，body code `401/400/403/500/503/601/1003/other`
  **每一个** `errorHub.report(level,'api',msg,traceId)` + `Promise.reject(attachTraceId(...))`；
  401 队列路径（`reloginCanceled`）与 `sessionExpiredError` 同样 attach。
- 错误拦截器：`pickTraceId(blobBody ?? response.data, response.headers)`；
  `/login` 与 `/lock` 的 **ElMessage 文案**追加 `error.monitor.traceSuffix`（`（追踪号：…）`），
  但 reject 的 `Error.message` **保持纯文案**——既有断言与调用点按 message 判断"是密码错还是过期"，
  往里拼 ID 会让文案成为判据的一部分。其余分支 report 第 4 参 + attach；默认网络/超时分支
  `t('common.retryHint', { message: message + traceSuffix })`。
- `readBlobErrorBody` 增读 `trace_id`：导出族的错误体是 blob，不取就等于导出失败仍然无号可查。
- `download()` 的 JSON 错误体与 catch 路径都取 traceId 并上报。

**展示侧**（`ErrorMonitor/index.vue`）：每条 issue 渲染 `data-trace-id` 行 + `<code>` + 复制按钮
（`v-copyText` + `:callback`，成功/失败都有可见提示），`aria-label` 带 ID。
errorHub 的去重键**仍是 level+source+message**，traceId 不参与——否则同一故障每次都算新条目，
面板会被刷爆；合并时把 traceId 更新为**最近一次**的值（用户要的是"刚才那次的号"）。

**i18n**：`error.monitor.traceSuffix` / `traceLabel` / `copyTraceAria` 中英成对。

### 2.2 构建告警闸（`src/utils/buildWarnings.ts` + `vite.config.ts`）

```ts
// 只按 code 判、不按 message 文本判：文本是构建器的措辞（版本升级就变），
// 而且"某条无害告警的正文里恰好提到这个名字"会把它误伤成致命。
export function fatalBundleWarningReason(warning: BundleWarningLike): string | undefined
export function createBuildWarningHandler(): BuildWarnHandler
```

- 命中五族 ⇒ `throw new Error('[build-warning] <CODE> 不允许存在：<理由>…')`，构建**非零退出**；
  未命中 ⇒ 走默认处理器（行为与改造前一致，不吞无害告警）。
- `vite.config.ts` 打开 `rollupOptions.checks.circularDependency` 与 `ineffectiveDynamicImport`
  并挂 `onwarn`。类型上 Vite 的 `OnwarnFunction` 第二参是 `(warning: RolldownLog | (() => RolldownLog)) => void`，
  严格函数参数逆变要求我方声明写成 `(warning: never) => void` 再在调用处收窄
  （写成 `unknown` 会 TS2769）。
- 顺带修掉 Vite `configLoader: 'native'` 的告警：`vite.config.ts` 的 `__dirname` →
  `import.meta.dirname`，`vite/plugins/*` 的相对导入补 `.ts` 后缀，`tsconfig.json` 开
  `allowImportingTsExtensions`；`vitest.config.ts` 同两处一并修（否则每次 vitest 都打同一条告警）。

### 2.3 同批根修（预先存在，实测暴露）

1. **三个循环依赖**（开 `checks.circularDependency` 后构建当场点名第一条）：
   - `store/modules/settings.ts ↔ utils/dynamicTitle.ts`：`dynamicTitle` 改成
     `applyDynamicTitle({ dynamicTitle, title })` 纯函数，store 把字段传进来；
   - `store/modules/user.ts ↔ store/modules/permission.ts`：`generateRoutes(auth: RouteAuth)`，
     权限/角色由守卫（`src/permission.ts`）注入；
   - `store/modules/user.ts ↔ api/login.ts ↔ utils/request.ts`：新增
     `utils/reloginHandler.ts`（`registerReloginHandler` / `getReloginHandler`），
     user store 在模块末尾注册登出动作，request 不再 import store。
   三条都按"依赖方向改成单向"修，不是把 checks 关掉。修完构建绿 ⇔ 全仓无环
   （该检查是**全图**判定，不是只判被点名的那一条）。
2. **ErrorMonitor 列表冻结**（既有真缺陷，由新面板测试抓到）：`errorHub.emit()` 传的是
   同一个数组引用，订阅方 `items.value = list` 第二次收到时引用未变 ⇒ Vue 不重渲染，
   面板永远停在第 1 条。修法 `cb([...this.items])` 发快照。
   新测试"先记一条无 trace、再记一条有 trace"能稳定抓住它（变异 C 实测 2 红 2 绿）。
3. **`crypto.subtle.digest` 的拒绝没接**（`MySessionPanel.vue` 内联实现）：`if (!subtle)` 只挡
   "能力不存在"，挡不住 `subtle` 存在但 `digest` 被策略/内核拒绝——async 函数的拒绝直接逸出，
   整页取数链断在算哈希。抽成 `utils/sessionToken.ts::identifyToken(token, subtle)`：
   缺失与拒绝**同一档** ⇒ 尾 8 位弱匹配 + `degraded: true`（页面既有降级提示条会显示）。
4. **`vitest.config.ts` 的 native 配置告警**：与 `vite.config.ts` 同两处（`import.meta.dirname` +
   相对导入后缀），修后 vitest 启动不再打该告警。

## 3. 盘上变异（每条只红自己那条腿，还原后逐字节相同）

| 变异 | 改法 | 实测结果 |
|---|---|---|
| A 构建闸 · EVAL | 源码注入一处直接 `eval` | 构建 **EXIT=1**，`[build-warning] EVAL 不允许存在：…` + 具体告警正文（`/tmp/b124_mut_eval.log:1040-1045`） |
| B 构建闸 · 循环依赖 | 临时恢复 `dynamicTitle.ts` 的 store import | 构建 **EXIT=1**，点名 `settings.ts -> dynamicTitle.ts -> settings.ts`（`/tmp/b124_checks_circle.log:1038-1043`）；根修后构建绿 |
| B′ 无效动态导入 | 注入 `import('@/router')` | 构建 **EXIT=0**、无 `[INEFFECTIVE_DYNAMIC_IMPORT]`（`/tmp/b124_mut_ineffective.log`）⇒ 该族在 rolldown 1.2.15 不发事件，判据只能靠 b123 的形状锁；如实登记，不写成"已由构建器覆盖" |
| C 面板列表冻结 | `emit()` 改回传同一数组引用 | ErrorMonitor 测试 **2 红 / 2 绿**（恰"列表跟随 / 复制最新一条"两条），其余通过（`/tmp/b124_mut_c.log`） |
| D 追踪号进 toast | `request.ts` 的 `/login` 分支去掉 `traceSuffix` + 重建 | F148 **①✅ ②❌ ③✅**、`总计 4 通过 3 失败 1`、EXIT=1（`/tmp/b124_mut_d_main.log`）⇒ 判据②真的约束"用户看得见"，不是只看 JSON 字段 |
| E 致命族分类 | `fatalBundleWarningReason` 恒返回 `undefined` | buildWarnings 测试 **2 红 / 4 绿**（恰"命中五族必抛 / 未知名不拦"两条）（`/tmp/b124_mut_e.log`） |
| F 能力拒绝 | `identifyToken` 去掉 try/catch | sessionToken 测试 **2 红 / 2 绿**（恰"digest 拒绝 ⇒ 降级 / 同步抛错 ⇒ 降级"两条）（`/tmp/b124_mut_f.log`） |

还原纪律：全部 `cp -p` 保留 mtime + `diff -q` 逐字节相同；变异 D 额外重建产物并在最终字节上复跑。

## 4. 最终字节上的权威读数

先跑提交前钩子要做的动作（`eslint --fix` + `prettier --write` 本批改动文件，**进包源码零改写**；
`RUN-RECIPE.md` 的 §3.121 是在这次格式化之后追加的，提交时被钩子重排 3 行，见 §7），
再重建嵌入产物并覆盖 `stepby-axum/frontend-dist`（入口 `index-Cd_aFXc6.js` / **161,886 字节**，
1021 个文件 / 0 个 `.map`），下列判据全部读同一枚入口：

- **F148 = 4/4（+F0 注册表自检 = 4 条总计）EXIT=0**，段首预检"新鲜且与服务一致"：
  ① `header=5a273e28… body=5a273e28…`（头体同源同值）、② `toast=用户名或密码错误（追踪号：5a273e28…）`、
  ③ 失败后仍停留 `/login`（`/tmp/b124_main_148_final3.log`）。
  用例用**不存在的用户名**（反枚举下仍是统一 401，且不累加 admin 的失败计数），
  独立浏览器上下文，`serviceWorkers: 'block'` 防止 SW 缓存干扰。
- **vitest 195 文件 / 1909 例 EXIT=0**（36.49s，`/tmp/b124_vitest_final3.log`；
  `Test Files 195 passed` / `Tests 1909 passed` 由 runner 给）。
  相对 b123 的 189/1870：**+6 文件 / +39 例** = 新增
  `traceId.test.ts` 9 + `request.traceId.test.ts` 7 + `request.relogin.test.ts` 4 +
  `buildWarnings.test.ts` 6 + `sessionToken.test.ts` 4 + `ErrorMonitor/index.test.ts` 4 = 34，
  加 `errorHub.test.ts` 12 → 17（+5）。`settings.test.ts` 20 / 迁移后的
  `store/modules/permission.test.ts` 12 条数不变（改为注入式构造）。
- **`vue-tsc --noEmit` EXIT=0（0 error）** / **`eslint .` EXIT=0**（`/tmp/b124_vuetsc_final3.log`、
  `/tmp/b124_eslint_final3.log`）。
- **perf-budget 10/10**：首屏 JS **431.9 / 480KB(gzip)**、首屏 CSS **34.9 / 40**、
  全部 JS 1876 / 1950、单 chunk **258.4 / 300**、全部 CSS 111.6 / 120、单图 126.4 / 140、
  字体 0 / 100、第三方脚本 0 / 0、图标哨兵 0、布局哨兵 0；`--selftest` **23/23**
  （`/tmp/b124_perf2.log`、`/tmp/b124_perf_synth.log`）。
  首屏相对 b123 的 424.3 **+7.6KB(gzip)**：追踪号读取链（traceId 工具 + errorHub 字段 +
  面板行/复制按钮 + 两条拦截器接线）的实测代价；仍低于 480 预算 48.1KB。
  入口 `161,886B raw / 64.97KB(gzip)`，布局 chunk `157.17KB raw / 48.08KB(gzip)`。
- **deep 定点 M9 = 12✅ / M95 = 11✅，合计 23✅ / ❌0**（`/tmp/b124_deep_m9.log`、
  `/tmp/b124_deep_m95.log`；两段各自 `✅ 全部模块通过`）。
  M9 覆盖失败请求与 console 401 豁免（本批改了 401 的两条通道），M95 覆盖
  "接口失败/取消不得卸载整页"（本批改了拦截器的 reject 形状）。
- **main 定点 F13 = 3/3**（`/tmp/b124_main_13.log`：登录 → 角色信息 `roles=common`），
  证 401 通道改写后正常登录链不受影响。
- **`deps:check` 无重复**（68 个依赖声明，四段互不重叠；`/tmp/b124_deps.log`）。

## 5. 边界与负结论

- **traceId 不做成全局 toast 后缀**：只有失败提示追加，成功提示不加——ID 是排障信息，
  不是给用户看的常规内容。`Error.message` 保持纯文案（同上 §2.1 的理由）。
- **去重键不含 traceId**：同一故障重复发生时应合并计数，而不是被 ID 拆成 N 条。
- **`INEFFECTIVE_DYNAMIC_IMPORT` 的构建器判据不成立**（1.2.15 实测不发事件）；
  防线仍是 b123 的形状锁。若升级 rolldown 后开始发该事件，`buildWarnings` 会自动接住——
  这正是"按 code 判、不按 message 判"的收益。
- **循环依赖检查打开后对构建时间的影响**：本批构建 9.44s（b123 同规模构建约 9s），无可测退化。
- **已知边界（登记，不算欠账）**：追踪号只在"后端真的返回了 ID"时出现；若请求死在前端
  （例如被请求拦截器拒绝、或浏览器 DNS 失败拿不到响应），没有 ID 可展示——
  这时的排障入口是 errorHub 的 message + 时间，本批不伪造一个本地 ID 冒充服务端追踪号
  （那会让运维按一个后端查不到的号去搜日志，比没有更坏）。

## 6. 待处置

- **N-124-A（观察）**：`buildWarnings` 的 `MISSING_EXPORT` / `UNRESOLVED_IMPORT` 两族本轮**没有**
  真变异样本（构造它们要临时改坏一个导出/路径，收益低于风险）；分类函数有单测覆盖，
  但"rolldown 真的会发这两个 code"尚未在本仓实测。下一次需要动构建链时补一支真变异。
- **N-124-B（观察）**：`errorHub` 的 `MAX_ISSUES=200` 截断在 traceId 合并时按"最近"更新；
  若同一故障跨 200 条窗口，用户看到的 ID 可能已是最新一次的——语义正确，但面板无"这是第 N 次"
  的显式提示（count 字段已有）。不改，登记。
- **N-124-C（留人工裁定）**：`stepby-vue` 的 lint-staged 备份处置见 §7，
  清理不可逆，不在本批执行。

## 7. 提交与悬挂

- **`stepby-vue`：`c611018`**（生产码 + 三个新 util + 六个测试文件 + e2e + 构建配置 + RUN-RECIPE §3.121，
  32 文件 / +1358 −140）。提交前 `git write-tree` = `8dcf5ccf0d9a058bb0a928b5e3de4ccc405881cf`，
  提交后 `HEAD^{tree}` = `458b62fb01350882e81bb55240c3965c8a4c0aee`——**两枚不相等**，
  原因是钩子把 `tests/e2e/RUN-RECIPE.md` 重排了 3 行（prettier 列表规整）：
  `git diff --stat 8dcf5ccf 458b62fb -- src vite vite.config.ts vitest.config.ts tsconfig.json
  tests/e2e/main.mjs` **为空** ⇒ 进包源码与测试脚本的字节与权威轮完全一致，产物无需重建。
  **这条差异必须用 diff 证明，不能默认"钩子只会改格式"**（b88 §11 的同一把尺）。
- **根仓：`c2c9528`**（本台账 + AGENTS/TESTING/current-baselines + `stepby-vue` gitlink）；
  提交前后树哈希同为 `aab772c619fb3bfd293ee2983999a201b0eab742`（根仓无钩子）。
  `stepby-axum` 零改动不提交（`frontend-dist` 被 gitignore）。
- **悬挂提交**：本轮 lint-staged 备份 `5668a55a05df02143afac925c2c22a09696fb21c`，
  其 `^{tree}` = `8dcf5ccf…`（**正是提交前 `git write-tree` 的被测树**），与 `HEAD^{tree}` 的差异
  只有 `RUN-RECIPE.md` 一个文件（3 增 2 删）；`git commit-tree HEAD^{tree} -p 84acc434 -p 5668a55`
  生成新归档 tip `7b386cfecf9bd55d068113223ab35b5eedfba68e`，`refs/archive/lint-staged-backups` 前移，
  `archived` **59 → 60 枚**逐枚 `rev-list` 核对；证据写进 `dispositions`（61 条）后
  `--update-baseline` 走登记通道落盘，复跑三仓审计 **0 枚新增**、`✅ 无新增不可达提交`
  （`/tmp/b124_dang_update.log`、`/tmp/b124_dang_final.log`）。仍剩的 1 枚 `b4cf85f`
  是已登记的归档提交；清理不可逆、处置留人工裁定。

## 8. 状态

**收口**（两项主体完成；盘上变异六条各自只红自己那条腿；最终字节上 F148 4/4、
vitest 195/1909 EXIT=0、vue-tsc/eslint EXIT=0、perf-budget 10/10 + 自检 23/23）。
