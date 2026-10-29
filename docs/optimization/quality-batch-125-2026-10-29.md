# 质量批次 b125（2026-10-29，增量轮）：错误文案单一出口 + 下载并行通道的失败结局

> 档位：**增量轮**（上一次全量 b120，下一次全量 b130；b121–b125 均为增量轮）。
> 本批改动面：`stepby-vue` 的 `utils/errorCode.ts`（重写）、新增 `utils/apiError.ts` 与
> `utils/blobError.ts`（从 `utils/request.ts` 抽出）、`utils/request.ts`（两处调用点 + 下载 catch 去重报）、
> `plugins/download.ts`（三条通道的失败解析）、`utils/buildWarnings.ts` + `vite.config.ts`
> （按实测收紧致命表）、`tests/e2e/main.mjs`（F149）；根仓台账、AGENTS、TESTING、RUN-RECIPE、基线。
> `stepby-axum` **零改动**（只接收重建的前端产物）。本批**未增删门禁**（仍 82 把），
> 未跑全量 battery（增量轮口径；受影响与静态/文档面判据逐把实跑，见 §4）。

## 1. 立项（先量后写）

### 1.1 `errorCode` 的 Proxy 让"后端说的人话"结构性不可达

HEAD 的 `src/utils/errorCode.ts` 是一个 `Proxy`，`get` 钩子对**任意**键返回
`i18n.global.t(target[prop] || target['default'])`。三处调用点的写法都是
`errorCode[code] || data.msg || errorCode['default']`（`utils/request.ts` 成功拦截器、
`utils/request.download` 的 JSON 错误体、`plugins/download.printErrMsg`）：

- 第一段**永远**取到"系统未知错误"⇒ `data.msg` 与第三段**结构性不可达**；
- 未登记码（`601` / `1003` / 网关给的任意业务码）与已登记码在调用点**无法区分**——
  两者都回一个非空字符串，"取不到"被读成"有值"（`Number(null) === 0` 那一族）。

实证代价：b98 的导出闸 429 响应体里带着"导出任务繁忙（export:excel），请 30 秒后重试"，
用户在下载通道里看到的却是通用文案；`plugins/download.test.ts` 里**两条既有用例把这个缺陷
写成了期望**（`code:500, msg:'服务器开小差'` ⇒ 断言 `errorCode.500`；
"未登记的错误码 ⇒ 仍上报 `errorCode.default`（不回退 `rspObj.msg`）"），
即缺陷被测试锁住、下一次重构没人敢动。

### 1.2 下载是第二条并行通道，b124 的追踪号闭环漏了它

`plugins/download.ts` 直接用裸 axios（不经 `service` 拦截器），三条通道
（`name` / `resource` / `zip`）的 `.catch` 一律只报 `common.downloadError`：

- HTTP 403 / 404 / 500、网关 HTML 错误页、网络中断**四种结局一句话**；
- **没有追踪号**——b124 只把 `trace_id` 接进了 `utils/request` 主通道；
- `printErrMsg`（HTTP 200 + 非 blob 错误体）同样只报通用文案。

生产面实测：`utils/request.download` 被 **10 个文件**导入调用（导出族统一走它），
`plugins/download` 被 **3 个视图**导入（`system/file` 行内下载、`tool/build` 保存、
`tool/gen` 批量 zip）。两条通道的失败必须给同一套结局。

### 1.3 N-124-A：构建告警五族里有两族"永远收不到"

b124 把 `MISSING_EXPORT` / `UNRESOLVED_IMPORT` 也写进了致命表。本批逐个注入实测：
它们由构建器**硬错误**阻断（后者实际码是 `UNLOADABLE_DEPENDENCY`），**不经 `onwarn`**——
留在致命表里等于给下一个人"我们有一条判据在管它"的错觉（AGENTS ⑯(c)）。

## 2. 实施

### 2.1 错误文案单一出口

`utils/errorCode.ts` 不再导出 Proxy/默认对象，只导出两个函数：

```ts
export function translateErrorCode(code: unknown): string | undefined // 未登记/非数值 ⇒ undefined
export function defaultErrorMessage(): string                          // 永远可翻译
```

新增 `utils/apiError.ts` 作为**唯一**组合出口：

```ts
export function resolveApiErrorMessage(code: unknown, backendMsg?: unknown): string {
  const msg = typeof backendMsg === 'string' && backendMsg.trim() !== '' ? backendMsg : undefined
  if (msg) return msg                       // 后端 msg 优先
  return translateErrorCode(code) ?? defaultErrorMessage()  // 映射码 ⇒ default
}
```

**为什么是 msg-first 而不是 mapped-first**：映射文案按"HTTP 码语义"写，后端 msg 按
"这次为什么失败"写，后者严格更具体（429 带入口名与重试秒数、403 带"被清理"等原因）。
这与本仓既有口径一致：HTTP 错误拦截器一直是 `backendMsg || fallback`，b98 导出闸也是这样
把入口名送到用户面前。映射码只在"后端没给理由"时兜底——它是兜底而非首选，
`request.traceId.test.ts` 里保留了一条"无 msg ⇒ 回落 `errorCode.500`"的正控钉住这个方向。

接线三处 + 抽公共解析：

- `utils/request.ts` 成功拦截器与 `download()` 的 JSON 错误体；
- `plugins/download.ts` 的 `buildDownloadFailure` / `printErrMsg`；
- `readBlobErrorBody` 从 `request.ts` 抽到 `utils/blobError.ts`（两条通道都要读 blob 错误体），
  `request.ts` 原样 re-export 保住既有导入点。

### 2.2 下载失败：同一个 429 契约、同一个追踪号、只一条提示

`plugins/download.ts` 新增 `buildDownloadFailure(error)`：

1. 错误体（blob JSON）里有 `code`/`msg` ⇒ `resolveApiErrorMessage`；
2. 只有 HTTP 状态（网关 HTML 页）⇒ 用状态码映射（403 ⇒ "没有权限"比"下载失败"准确）；
3. 网络中断/DNS ⇒ `common.downloadError`；
4. 追踪号取体 `trace_id` 或响应头 `X-Request-Id`，作为 `errorHub.report` 的**独立字段**，
   **消息本身不拼后缀**——errorHub 渲染时统一追加（否则同一条会带两个追踪号）。

`utils/request.download()` 的 catch 同时修掉一处**重复上报**：请求层失败已由响应拦截器按
HTTP/业务码解析成可读文案并上报（`source='api'`，带 traceId），下载通道再报一条
"下载失败"只会让同一次失败出现两条不同措辞（`errorHub` 按 source+message 去重，跨 source 不去重）。
现用 `isRequestLayerError(r)` 跳过；只有成功处理器内部的意外（如 `saveBlob` 抛错）才补一条。

### 2.3 构建告警：按实测收紧致命表

`FATAL_BUNDLE_WARNING_CODES` 收为三项（`INEFFECTIVE_DYNAMIC_IMPORT` / `CIRCULAR_DEPENDENCY` / `EVAL`）；
新增 `BUILDER_ENFORCED_BUNDLE_CODES` 登记 `MISSING_EXPORT` / `UNRESOLVED_IMPORT` 及其实测码，
值里写清"由构建器自己硬错误阻断、不经 onwarn"，构建器升级后要重新量。
`vite.config.ts` 的 `onwarn` 注释同步改成实测口径（不再声称那两族由本表接管）。

## 3. 盘上变异（每条只红自己那条腿，还原后逐字节相同）

### 3.1 前端修复（A–F）

| 变异 | 改法 | 实测结果 |
|---|---|---|
| A 文案优先级 | `resolveApiErrorMessage` 退回 mapped-first（映射码顶掉 msg） | **9 红 / 29 绿**（4 个文件：`apiError` 3、`download` 4、`request.download` 1、`request.traceId` 1），恰是"msg 优先"的九条判据（`/tmp/b125_mutA.log`） |
| B 下载失败解析 | `buildDownloadFailure` 退化为只返回通用文案 | **2 红 / 22 绿**（`download.test.ts` 的 403 映射文案、429 msg+trace 两条），其余 22 条不受影响（`/tmp/b125_mutB.log`） |
| C 单出口守卫 | `request.ts` 的错误解析改回直拼映射（旁路 `resolveApiErrorMessage`） | 守卫"真实树零违规且两条通道已接线"**1 红 / 2 绿**，合成违规用例不受影响（`/tmp/b125_mutC.log`） |
| D 下载去重报 | `request.download` catch 去掉 `isRequestLayerError` 判断 | **2 红 / 2 绿**（403 与网络中断两条"只一条提示"用例），另两条不重复上报的对照保持绿（`/tmp/b125_mutD.log`） |
| E 未登记码语义 | `translateErrorCode` 对未登记码回落 `default`（恢复旧 Proxy 行为） | **1 红 / 9 绿**（`errorCode.test.ts` 的"未登记码返回 undefined"），其余 9 条绿（`/tmp/b125_mutE.log`） |
| F 整包（浏览器面） | `download.ts` 的失败解析降级为通用文案、无 trace ⇒ 重建产物 | F149 **7 通过 / 2 失败**：④（提示仍是"下载文件出现错误，请联系管理员！"）与⑤（无追踪号）红，⑥⑦⑧ 绿（`/tmp/b125_main_f149_mutF2.log`，变异产物入口 `index-BXjS5Qlc.js`） |

F149 的 toast 观测在变异轮里自曝过一处判据缺陷：第一版在 12 秒后读 `.el-message` 数量，
而 EP 的 toast 6 秒自消 ⇒ 读到 0，把"措辞不对"读成"没有提示"，同时"只一条"也失去观测。
改为 **9 秒内每 250ms 采样累积**（`maxCount` + `seenToasts`），变异复跑才稳定给出
`count=1, toast=下载文件出现错误…`。

### 3.2 构建告警逐族注入（N-124-A 收口）

| 注入 | 结果 |
|---|---|
| 直接 `eval` | `[build-warning] EVAL 不允许存在…`，构建 **EXIT=1**（`/tmp/b125_build_eval.log`） |
| 两个临时模块互引 | `[build-warning] CIRCULAR_DEPENDENCY 不允许存在…`，**EXIT=1**（`/tmp/b125_build_cycle.log`） |
| 不存在的具名导入 | rolldown **硬错误**：`Build failed with 1 error: [MISSING_EXPORT] "__b125_missing_export_probe__" is not exported by "src/utils/stepby.ts"`，**不经 onwarn**（`/tmp/b125_build_missing.log`） |
| 不存在的导入路径 | 硬错误 `[UNLOADABLE_DEPENDENCY] Could not load src/utils/__b125_unresolved_probe__`（码名与 `UNRESOLVED_IMPORT` 不同，**不经 onwarn**）（`/tmp/b125_build_unresolved.log`） |
| 无效动态导入（五种形状：入口模块、跨模块、懒加载组件内等） | 六份构建日志 `[build-warning]` 命中 **0**（`/tmp/b125_build_ineffective{,2..6}.log`）⇒ 当前依赖图下复现不出；b120 构建日志确曾触发（`src/router/index.ts is dynamically imported by ErrorMonitor/index.vue … but also statically imported by …`），日常防线是 b123 的 `routerStaticImport.guard.test.ts` 形状锁 |

## 4. 最终字节上的权威读数

先跑提交前钩子要做的同等动作（`eslint --fix` + `prettier --write`）：第一次对 14 个改动文件运行，
`prettier` 实际改写 **3 个**（`download.test.ts` / `download.ts` / `request.download.test.ts`，
其余 11 个 `(unchanged)`）；随后 `npm run build:embedded` 重建并 `scripts/sync-embedded.mjs`
镜像到 `stepby-axum/frontend-dist`（入口 **`index-K_rR_yOT.js` / 161,886 字节**，
1021 个文件 / 0 个 `.map`）。提交前又对**全部**改动文件跑了一遍同等动作（含 `tests/e2e/main.mjs`
与 `tests/e2e/RUN-RECIPE.md`）：`main.mjs` 被 prettier 重排，`RUN-RECIPE.md` 与全部 `src/**`
均 `(unchanged)`；`main.mjs` 在 `tests/` 下、不进包，因此无需重建，复跑 F149 与 vitest 后数字与上一步相同。下列判据读同一枚入口：

- **F149 = 8/8（+F0 注册表自检 = 总计 9/9）EXIT=0**，段首预检"新鲜且与服务一致"：
  ① 页面可达 · ② 有可下载行（20 行）· ③ 行内下载按钮可定位 ·
  ④ `count=1, toast=文件已被清理，请联系管理员重新生成（b125 故障注入）（追踪号：b125dl-…）` ·
  ⑤ 同一追踪号在提示里 · ⑥ 同次失败只一条提示 · ⑦ 页面未被卸载 ·
  ⑧ **对照组**：`page.unroute` 后同一按钮仍能下载（`file=e6e83853-….txt`）
  （`/tmp/b125_f149_final2.log`）。故障注入为 `page.route(/\/common\/download\?/)` 返回
  403 + JSON 体 + `x-request-id` 头，走的是真实下载链，不是桩组件。
- **vitest 199 文件 / 1934 例 EXIT=0**（31.82s，`/tmp/b125_vitest_auth.log`；
  `Test Files 199 passed` / `Tests 1934 passed` 由 runner 给）。
  相对 b124 的 195/1909：**+4 文件 / +25 例** = 新增
  `apiError.test.ts` 6 + `errorCode.test.ts` 4 + `apiErrorMessage.guard.test.ts` 3 +
  `request.download.test.ts` 4 = 17（四把新文件单跑合计 17），加既有文件净 +8
  （`download.test.ts` 重写两条缺陷锁并新增 5 条、`request.traceId.test.ts` +1、
  `buildWarnings.test.ts` +2）。
- **`vue-tsc --noEmit` EXIT=0（0 error）** / **`eslint .` EXIT=0**。
- **perf-budget 10/10**：首屏 JS **432 / 480KB(gzip)**、首屏 CSS **34.9 / 40**、
  全部 JS **1876.2 / 1950**、单 chunk **258.4 / 300**、全部 CSS 111.6 / 120、单图 126.4 / 140、
  字体 0 / 100、第三方脚本 0 / 0、设计器图标哨兵 0、布局树哨兵 0（`/tmp/b125_budget.log`）。
  首屏相对 b123 的 424.3 **+7.7KB(gzip)**：文案解析与下载失败链的实测代价，仍低于预算 48KB。
- **`build-freshness` 通过**：入口 `index-K_rR_yOT.js` / 161,886 字节，新鲜且服务即产物
  （`/tmp/b125_fresh.log`）。
- **main 定点 4 功能 = 35/35、❌0**（`/tmp/b125_main_subset.log`，入口 `index-x5zcIvCF.js` /
  161,886 字节，段首预检"新鲜且与服务一致"）：F0 1 + F3 备份下载链 7 + F26 通用文件上传/
  下载/路径穿越 12 + F141 文件页 UI 全链 12 + F148 追踪号登录链 3。下载插件的三条生产入口
  里 `system/file` 在 F149 与 F141 双覆盖，`tool/gen` 的 zip 由 F26/F141 的下载链间接覆盖。
- **deep 定点 M83 = 9✅ / ❌0**（`/tmp/b125_deep_m83.log`，同一枚入口；M83 覆盖下载与
  文件预览的负路径）。
- **静态与文档面 12 项 PASS**（`mdtable` / `headingsynth` / `heading` / `docnumsynth` /
  `docnum` / `recover` / `assertscan` / `flagdisc` / `nclaimsynth` / `nclaim` / `pcdisc` /
  `dangsynth`，14s，`PASS 12 / FAIL 0 / UNRUN 0`，`/tmp/b125_gates_static1.log`）。

## 5. 边界与负结论

- **`INEFFECTIVE_DYNAMIC_IMPORT` 的构建器判据不成立**：六种注入形状都不再触发（b124 已记
  1.2.15 不发该事件），本轮再次实测。该条目保留的理由是 b120 构建日志在同一棵树、同一构建器
  版本上确曾触发；它不是"已覆盖"，日常防线是 b123 的形状锁。若升级后重新开始发事件，
  致命表会自动接住——这正是"按 code 判、不按 message 判"的收益。
- **`MISSING_EXPORT` / `UNRESOLVED_IMPORT` 不是闸**：构建器自己会以硬错误阻断，
  它们留在 `BUILDER_ENFORCED_BUNDLE_CODES` 只是"为什么不在致命表"的说明书。
- **追踪号只在"服务端确实返回了 ID"时出现**：请求死在前端（拦截器拒绝、DNS 失败拿不到响应）
  时没有 ID 可展示，不伪造本地 ID 冒充服务端追踪号（那会让运维按一个后端查不到的号搜日志）。
- **下载成功不弹"下载成功"**：`saveBlob` 的 `true` 只证明"载荷非空且保存通道未抛错"，
  不证明落盘（b112 口径）；本批不改这个取向。
- **`common.downloadError` 仍是网络中断的最终兜底**：没有状态码、没有错误体时，
  能说的只有"下载失败"；这不是"没解析"，而是确实没有更多事实。

## 6. 待处置

- **N-125-A（观察）**：`utils/request.download` 与 `plugins/download` 仍是**两条**下载实现
  （前者经 `service`、后者裸 axios）。本批只统一了失败文案与追踪号，没有合并实现——
  合并要重写三条通道的请求契约（`common/download` vs 任意 URL + 响应头文件名），
  影响面覆盖导出族 10 个文件，属另立批次。登记，不在本批做。
- **N-125-B（观察）**：`errorCodeKeyMap` 仍手写 10 个标准码；后端 `src/common/http_status.rs`
  的映射是另一份事实源。两处漂移只会在"用户看到哪句兜底"上体现，不影响正确性；
  跨语言对账需要后端导出码表，收益低于成本。登记。
- **N-125-C（留人工裁定）**：`stepby-vue` 的 lint-staged 备份处置见 §7，清理不可逆，不在本批执行。

## 7. 提交与悬挂

- **`stepby-vue`：`e389124`**（生产码 + 两个新 util（`apiError` / `blobError`）+ 四个新测试文件 +
  `download`/`request` 接线 + 构建告警表 + F149 + RUN-RECIPE §3.122，**16 文件 / +940 −92**）。
  提交前 `git write-tree` = `b98ba3876e730ecc9e2fff4f9fb486231502132b`，提交后 `HEAD^{tree}` =
  **同一枚**（钩子一字未改；格式化动作在提交之前就手工跑过：`prettier` 改写
  `download.test.ts` / `download.ts` / `request.download.test.ts` / `main.mjs`，**`src/**` 全部
  `(unchanged)`** ⇒ 产物仍是同一份源码构建的 `index-K_rR_yOT.js`，改写后复跑 F149 9/9、
  vitest 同数 199/1934）。
- **根仓：`1f62595`**（本台账 + AGENTS（新前言 58 + 三行基线）+ TESTING + `current-baselines.json` +
  `dangling-audit-baseline.json` + `stepby-vue` gitlink，**6 文件 / +249 −13**）；提交前后树哈希同为
  `9262cfeb1c63fe102341162f884b22bedf42d820`（根仓无钩子）。其后的补记提交只动本台账正文
  （补记提交哈希、订正格式化时序与补记范围描述），**不改变任何被引用的判据与数字**。
- **`stepby-axum` 零改动不提交**（`frontend-dist` 被 gitignore，只作为 `:8080` 的运行产物）。
- **悬挂提交**：本轮 lint-staged 备份 `1c8bd41cbbbc8465465ce0a73f9fc43059e7cfa2`，
  其 `^{tree}` = `b98ba387…` **正是提交前 `git write-tree` 的被测树**，与 `HEAD^{tree}` 逐字符相同、
  `git diff --name-only 1c8bd41 HEAD` 文件数 **0** ⇒ 结构上未携带任何未提交内容；
  `git commit-tree HEAD^{tree} -p 7b386cf -p 1c8bd41` 生成新归档 tip
  `48c7dcad1dd569421c4eb162287d8cb1a480c220`，`refs/archive/lint-staged-backups` 前移，
  `archived` **60 → 61 枚**逐枚 `rev-list` 核对；证据写进 `dispositions`（62 条）后
  `--update-baseline` 走登记通道落盘（工具先打「归档事实待登记：1 枚 ⇒ 由 archived 段的自动并集写入」），
  复跑三仓审计 **0 枚新增**、`✅ 无新增不可达提交`（`/tmp/b125_dang_update.log`、`/tmp/b125_dang_final.log`）。
  仍剩的 1 枚 `b4cf85f` 是已登记的归档提交；清理不可逆、处置留人工裁定（§6 N-125-C）。
- **观察项（不是本批引入，未处置）**：`stepby-vue/stepby-vue/` 是一个 2026-10-28 生成的意外嵌套目录
  （被 gitignore，内容只有 `auto-imports.d.ts` 与空的 `tests/e2e/_logs`）。删除属破坏性动作，
  留人工裁定；本批未动它，也未让任何判据读它。

## 8. 状态

**收口**（两项主体完成；盘上变异六条各自只红自己那条腿；最终字节上 F149 9/9、
vitest 199/1934 EXIT=0、vue-tsc/eslint EXIT=0、perf-budget 10/10、freshness 通过、静态面 12 PASS；
main 定点 35/35、deep M83 9/9）。
