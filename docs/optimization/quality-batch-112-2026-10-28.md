# 批一百一十二（b112）——浏览器能力通道第二批：全屏 / 原生通知 / 打印窗口 / Blob 保存

- **轮次档位**：**增量轮**（下一次全量 = b120）。本轮只跑受影响链路与静态/文档面；未整跑
  main / deep / a11y / 80 把电池中的非受影响项，理由见 §5.1（附文件集合证据）。
- **范围**：`stepby-vue`（4 个通道 + 8 个调用点 + 6 个新测试文件 + e2e `main.mjs`）；`stepby-axum` **零改动**。
- **主题**：b111 收的是**一个**浏览器能力（剪贴板），本批收的是**另外四种"会被浏览器拒绝、
  却被当成不会失败"的通道**：全屏、原生通知、打印窗口、Blob 保存。共同形状一句话：
  **浏览器给的"能力"是通道，不是 API——每一条都会抛错、都有"静默无效"的姿势。**

## 0. 本轮改了什么（一览）

| # | 面 | 原缺陷（诚实描述） | 落地 |
|---|---|---|---|
| T1 | 新增 `utils/fullscreen.ts` | 全屏 4 处各写一遍，且**三处不接拒绝**：导航栏 `useFullscreen().toggle()` 的 promise 无人 catch、快捷键与命令面板写 `?.()`（挡不住 reject）、报表页 catch 后只报一句 `common.failed`（说不出为什么） | 单一实现 `toggleFullscreen(target?)`：进出都走它，`Promise<boolean>`（拒绝/不支持/无 document 一律 `false`，**绝不抛错**） |
| T2 | `components/Screenfull/index.vue` | 图标状态由 `useFullscreen` 自己维护，其他入口（快捷键/命令面板/报表页）切了全屏它**不知道** | 状态改由 `fullscreenchange` 事件同步（四个入口切换时图标都跟住），失败时可见提示 + 图标不动 |
| T3 | `store/modules/notification.ts` | `new Notification(...)` 裸调用：移动端 Chrome **禁止在页面上下文构造**（须 `ServiceWorkerRegistration.showNotification`）、权限被撤/内核不支持同样抛 ⇒ 异常打断 WS 消息派发链；`onclick` 从未设置 ⇒ 点系统通知毫无反应 | try/catch 隔离（站内通知列表已先写入，附加通道失败只留痕）+ `onclick` 聚焦应用并关闭通知 |
| T4 | `utils/printTable.ts` | 子文档里的 `<script>window.onload=print()</script>` 在 CSP `script-src 'self'` 下**从未执行**（真机探针 `inlineRan=false`），打印实际只靠父窗口 1.5s 兜底；兜底定时器在用户关掉第一个打印框后才触发 ⇒ **第二次弹框**；`document.write` 裸写（弹窗被关时异常穿到点击处理器） | 删掉内联脚本，父窗口写完内容**只调一次** `print()`；写文档/打印两段各自 try/catch；失败走 `errorHub` + 不留白窗（写失败关窗、打印失败**不关**，留给用户手动 Ctrl+P）；`opener=null` |
| T5 | 新增 `utils/saveBlob.ts` | 全仓 **8 个下载点 / 3 种写法**：3 处手搓 anchor 且**同一 tick `revokeObjectURL`**（Safari/Firefox 上拿到 0 字节，Chrome 正常）、4 处直连 `file-saver` 但保存失败无人接、1 处把整张 base64 PNG 塞进 `a.href`；**八处都无视 0 字节载荷** | 单一实现 `saveBlob` / `saveDataUrl`：空载荷/空文件名/通道抛错一律 `false`、不抛错；回收时机交给 `file-saver`；8 个调用点全部迁移 |
| T6 | `common.chartDownloaded` → `chartDownloading` | 图表下载点完立刻弹"图表已下载"——**落盘不可观测**，那句话是假成功；失败分支也没有出口 | 文案改成"已发起下载，请留意浏览器下载记录"（zh/en 同步，旧键删除、全仓零引用实测）；失败走 `errorHub` |
| T7 | `tests/e2e/main.mjs` | 全屏与打印在整套 e2e 里零判据；图表下载只有一条"源码里有 `downloadChart`"的弱断言，且它的按钮选择器 `.card-header-actions` **早已不存在**（读数长期是 0，只进 detail 不进判据，于是"量不到"被当成"没有"） | 新增 `stubFullscreenDenied`/`restoreFullscreen`；F2 +4（全屏拒绝可见、图标状态不变、桩还原、桩确实装上）、F38 +1（真实点击 + 提示为"已发起下载" + 旧文案负向对照）、F52 +1（打印弹窗有真实数据行且 0 个 `<script>`） |
| T8 | 测试 | 四个通道此前都没有单测；也没有"下载只能走一条通道"的静态守卫 | `utils/fullscreen.test.ts` 9 + `components/Screenfull/screenfull.test.ts` 4 + `utils/printTable.test.ts` 7 + `utils/saveBlob.test.ts` 9 + `utils/blobDownload.guard.test.ts` 9 + `notification.test.ts` +2 |
| T9 | `views/monitor/cache/cacheOverview.test.ts` | 夹具的假 ECharts 实例**没有 `resize`**（真实实例有），且三个用例都不卸载组件 ⇒ 组件里 100ms 的 resize 定时器在**文件跑完之后**才触发，异常记到当时正在跑的另一个文件头上（本轮全量轮实测：该文件 3 条全绿，整个 vitest 却报 `1 failed`） | 夹具补齐 `resize`（形状等于生产形状）+ `afterEach` 逐个卸载；判据与用例条数不变 |

## 1. 立项依据（先量后写，逐条指到证据）

### 1.1 全屏：四处实现、三种错法

`git grep` HEAD 实测 4 个用户入口（导航栏按钮 / `Ctrl+Shift+F` / 命令面板 / 报表视图页）：

| 站点 | 改造前形状 | 用户看到什么 |
|---|---|---|
| `components/Screenfull` | `const { isFullscreen, toggle } = useFullscreen()`，模板 `@click="toggle"` | 被 iframe 策略/非用户手势拒绝时 promise 无人接 ⇒ `unhandledrejection`；屏幕上毫无变化，用户以为按钮坏了 |
| `composables/useGlobalHotkeys` | `document.documentElement.requestFullscreen?.()` / `document.exitFullscreen?.()` | `?.` 只挡"方法不存在"，挡不住**返回的 promise 被拒绝** ⇒ 同样静默 |
| `components/CommandPalette` | 同上逐字复制一遍 | 同上（"两份实现必漂"的又一例） |
| `views/report/view` | `try/await` 有；失败只 `modal.msgWarning(t('common.failed'))` | 有提示但说不出原因，且 `document.exitFullscreen` 的"当前不在全屏"分支被吞成同一条文案 |

单一实现的语义：`toggleFullscreen(target?)` 先读 `document.fullscreenElement` 决定进出，
**任何一步失败都折算成 `false`**（不是抛错——四个调用点没有一个适合写 try/catch），
调用方只做一件事：`false` 就提示。刻意**不**做 vendor 前缀（本项目目标浏览器均标准 API），
也不做"全屏不可用"的预判——`requestFullscreen` 不存在与请求被拒是两种成因，交给同一条 `false`。

### 1.2 打印窗口：CSP 是判据，不能靠"我印象里能跑"

`security_headers.rs` 的 CSP 是 `script-src 'self'`（无 `'unsafe-inline'`），
而 `window.open('', '_blank')` 得到的 about:blank 子文档**继承 opener 的 CSP**。
本轮用一次性探针（`tests/e2e/_tmp/printProbe.mjs`，`_tmp/` 被 gitignore，留档可复跑）实测：

```json
{"openResult":"opened","inlineRan":false,"bodyText":"probe"}
```

即"窗口能开、内容能写、**内联脚本不执行**"。于是原实现的两条腿里只有兜底那条活着，
而兜底是 `setTimeout(1500)` —— 用户读完第一个打印对话框往往超过 1.5s，回到页面时
**它会再弹一次**。修法不是"把定时器调长"，而是**删掉子文档脚本、父窗口只调一次 print()**。
写文档与 print 分成两段 try：写失败说明窗口里没有可用内容（关掉，别留白页）；
print 失败说明内容已就绪但打印被拦（**不关窗**，用户仍可 Ctrl+P），两支都不得报成功。

### 1.3 Blob 保存：三种写法、三种坏法

| 形状 | 站点 | 坏在哪 |
|---|---|---|
| `createObjectURL` → `a.click()` → **同步** `revokeObjectURL`，anchor 不挂 DOM | `views/ai/panel`（CSV）、`monitor/aiHistory`（xlsx）、`monitor/operlog`（归档 JSONL） | 回收抢在浏览器读 URL 之前 ⇒ Safari/Firefox 会拿到 0 字节/失败（Chrome 上完全正常，**本机测不出来**）；`click()` 抛错时 URL 永久泄漏 |
| data URL 塞 `a.href` | `composables/useEchartsWidget`（PNG） | 整张 base64 进 DOM 属性；点完立刻报"图表已下载"（假成功）；失败无出口 |
| 直连 `file-saver` | `utils/request.download`、`plugins/download.saveAs`、`api/system/auditChange`、`api/system/backup` | 回收时机对，但**保存失败无人接**：后两处把异常直接穿给页面（`auditChange` 的契约测试 mock 掉了 `file-saver` ⇒ 失败分支结构上测不到） |
| 共性 | 全部 8 处 | **0 字节载荷当成功**：导出失败却回 200 时，用户拿到一个打不开的文件，界面上是一次成功 |

> **订正 b111 §1.4**：那一行写"`createObjectURL` / `revokeObjectURL` 实测 4 处创建、4 处撤销，
> 成对存在，无泄漏"。**"成对存在"是当时那把尺的结论，不是事实的全部**——真正的问题不是
> 泄漏而是**回收太早**（同步 revoke 与浏览器读 URL 的竞态），以及 `a.click()` 失败时那对
> 就不成对了。本轮按"失败之后谁能看见什么"重盘：三种写法在失败侧全部静默，才立成 T5。

`saveBlob` 的语义刻意与 `copyText` **相反**：剪贴板能读到真实写入结果，文件不能。
所以 `saveBlob` 的 `true` 只表示"载荷非空且保存通道未抛错"，**不得据此报"下载成功"**；
这条写进模块文档，并由 T6 把唯一一处"已下载"文案改掉。

### 1.4 原生通知：构造器是通道

`new Notification(title, {body})` 在移动端 Chrome 上**直接抛** `TypeError`（页面上下文不允许，
必须经 `ServiceWorkerRegistration.showNotification`）；桌面浏览器在权限被撤/内核裁剪时同理。
站内通知列表在它之前已经写入 store，所以这里失败**只能留痕**——打断 WS 派发链会让
"一条系统通知没弹原生框"升级成"实时消息全丢"。同批补上 `onclick`：此前为空，
用户点系统通知没有任何反应，而桌面通知的全部价值就在"点了能回到应用"。

### 1.5 同时扫过并排除的面（不是"感觉没问题"）

- **`window.open` 外链**（4 处 `_blank`）：b90 已统一 `rel="noopener noreferrer"`；带 `noopener`
  时 `window.open` **即使成功也返回 `null`**，任何"被拦截检测"都测不出来（不可观测），
  且四处都是用户手势直开 ⇒ 不做通道化，理由记在此处而不是"忘了"。
- **`canvas.toBlob` / `FileReader` / `WebSocket`**：现有调用点均已带错误回调或已有单一实现
  （`useChart` / `websocket` store），本轮不动。
- **`document.write` 的其他站点**：`git grep` 实测仅 `printTable` 一处（本批已收）。

## 2. 关键实现决定（含反直觉处）

1. **全屏函数不抛错**。四个调用点里有两个是"命令/快捷键回调"，返回值没有调用方可以接；
   让函数抛错等于把 `unhandledrejection` 从 UI 层挪到通道层。代价是"为什么不支持"这一层
   信息丢了——它只进 `DEV` 日志，产品语义只需要"成功/失败"二值。
2. **`saveBlob` 只传两个参数给 `saveAs`**。`file-saver` 的第三参是选项；全仓唯一调用方
   （`plugins/download.saveAs`）从未传过，删掉这个形参防止"保存行为"重新分散回调用点。
   测试用 `toHaveLength(2)` 钉住。
3. **`saveDataUrl` 自己解 base64**（`atob` + `Uint8Array`），而不是把 data URL 直接交给锚点：
   这样空载荷、畸形串、编码失败都落进同一个 `false`，且 DOM 里不再出现兆级字符串。
   非 base64 的百分号编码也支持（`getDataURL` 只产 base64，但解出来的工具不该只认一种）。
4. **打印失败不关窗、写文档失败才关窗**。两者都是"失败"，但用户手里的东西不同：
   前者内容已经渲染好（只是打印被拦），关掉等于把他的数据一起扔掉。
5. **图标状态由事件同步，不由动作同步**。四个入口都能切全屏，任何"动作方自己改状态"的写法
   都会在另外三个入口上不同步；`fullscreenchange` 是浏览器给的单一事实源。
6. **e2e 判据的三条自证**：桩必须证明"真的装上了"（装不上即红，零捕获≠PASS）、
   "点击真的落地"（提示出现才算落地）、"还原真的执行了"（后续用例不得继承被改造的环境）。
   全屏"图标不变"的期望值取**点击前实测标签**，不硬编码（前言 ③）。

## 3. 判据与测试（逐条可复跑）

### 3.1 单测（新增 6 个文件 / 40 例）

| 文件 | 例 | 钉住什么 |
|---|---|---|
| `utils/fullscreen.test.ts` | 9 | 状态读取；进入 resolve ⇒ true / reject ⇒ false / 方法缺失 ⇒ false；显式目标元素；退出 resolve ⇒ true / reject ⇒ false / 方法缺失 ⇒ false；**两条路径都不抛** |
| `components/Screenfull/screenfull.test.ts` | 4 | 失败 ⇒ 警告 + 图标仍报"进入全屏"；成功 + `fullscreenchange` ⇒ 图标报"退出全屏"；外部切全屏 ⇒ 图标跟着变；**add/remove 监听成对**（`removed === added`） |
| `utils/printTable.test.ts` | 7 | 写入内容 + **只 print 一次** + 报成功 + 子文档**不含 `<script>`**；`autoPrint=false`；标题/单元格转义；弹窗为 null ⇒ errorHub + 不报成功；写文档抛错 ⇒ 关窗 + 不 print + 不报成功；print 抛错 ⇒ 不关窗 + 不报成功；无数据 ⇒ 只报 noData 且不开窗 |
| `utils/saveBlob.test.ts` | 9 | 参数原样透传（两个参数）；0 字节 / 非 Blob / 空文件名 / 通道抛错 ⇒ 全 `false` 且**都没碰** `saveAs`；base64 PNG 解出的字节以 PNG 魔数开头且 mime 取自 data URL；非 base64 的百分号编码；畸形串（空 / 非 `data:` / 无逗号 / 非法 base64）⇒ `false`；`data:,` ⇒ 0 字节 ⇒ `false` |
| `utils/blobDownload.guard.test.ts` | 9 | 真实树 **510 文件 / 裸下载 0 处 / 直连 `file-saver` 0 处 / 8 条接线反查**；PDF 预览的唯一 object URL 豁免**必须仍命中**（失效即报撤销）；通道自身双出口 + 空载荷判据 + 不含手搓锚点；四类合成违规必抓（含 `.vue` 脚本区间行号）+ 七类反例不误报；**刀口活性 509/510**（豁免页另用锚点形状证明刀口还在） |
| `store/modules/notification.test.ts` | +2 | 构造器抛错 ⇒ 站内列表与未读数照常写入、不抛；`onclick` ⇒ `window.focus()` 恰一次 + `close()` 恰一次 |

### 3.2 e2e（`_logs/b112_main_subset3.log`，53/53 / ❌0 / 1 SKIP / EXIT=0）

```
产物预检：…（入口 /static/js/index-BTKhAgw3.js / 5844046 字节）— 新鲜且与服务一致
✅ [功能2] 全屏拒绝桩已装上
✅ [功能2] 全屏被拒时给出可见提示（点击落地 + 文案） - 按钮可见=true 点击=true 提示=true
✅ [功能2] 全屏被拒后图标状态不得变化 - 前="进入全屏" 后="进入全屏"
✅ [功能2] 全屏桩还原（后续用例不得继承被改造的环境）
✅ [功能38] TierS-6 图表下载真实点击（提示为「已发起下载」而非「已下载」） - 画布=true, 按钮=true, 提示=true, 旧文案=0
✅ [功能52] 打印弹窗有真实数据行且不含内联脚本 - 弹窗行数=2 脚本数=0 标题="用户管理"
总计: 53  通过: 53  失败: 0  其中 SKIP: 1
```

打印那条是**真浏览器**证据：`window.open` 出来的子文档由父窗口写入，Playwright 抓到的是一个
**0 个 `<script>` 却有 2 行真实数据、标题非空**的弹窗——同时证明"内容不依赖脚本"与"链路还能跑"。

## 4. 顺手修掉的既有缺陷（不在本批主题内，但当场看见了）

1. **`cacheOverview.test.ts` 的定时器跨文件爆炸**（T9）：全量轮第一次跑出
   `1 failed | 162 passed`，而该文件单独跑 3/3 全绿；错误堆栈是 `commandstatsInstance?.resize is
   not a function`，抛在一个 100ms 的 `setTimeout` 里、**记在另一个测试文件头上**。
   根因两条：假 ECharts 实例缺 `resize`（形状与生产码产出的实例不符，AGENTS ㉓）、
   用例不卸载组件（定时器活过文件生命周期）。修法是两头补齐，条数不变。
2. **F38 的陈旧选择器**：`.card-header-actions .el-button` 指向一个早已不存在的容器类，
   `按钮数` 读数长期是 0。它只进 detail 不进判据 ⇒ "量不到"被当成"没有"，静默了整批。
   改成按可访问名 `button[aria-label="下载为图片"]` 精确命中，并由新判据给它一个真实用途。
3. **`unhandledPromise.guard` 抓回本批自己的写法**：两处全屏入口最初写
   `void toggleFullscreen().then(...)`，被 b72 的守卫判红——`void` 并不构成"认领"
   （若 promise 拒绝，仍是 unhandled）。改 `async + await` 形态，与报表页既有写法一致。
4. **悬挂审计工具的登记通道在"先归档、再登记"顺序下 100% 打不中**（详见 §7.4）：b111 新增的
   `missing_archive_registrations` 被放进 `audit()` 的结构性红，而 `--update-baseline` 见结构性红
   就拒绝落盘 ⇒ 它自己给的提示（"先跑 `--update-baseline` 逐枚核对登记"）是一条空头支票。
   同一根因的第二处：`--selftest` 的真实仓正控要求"归档 tips 逐枚已在 archived 段内"，
   于是"需要登记的那一刻"这条正控自己先红（把**登记状态**错当成命名约定）。两处一并按
   "两条通道对同一件事要不同结局"修好，并补 5 条双向与两次盘上变异。

## 5. 验证与未跑面

### 5.1 本轮实跑（全部在**最终字节**上）

| 面 | 结果 | 凭证 |
|---|---|---|
| `vue-tsc --noEmit` | 0 错误 | 本轮终端 |
| `eslint`（24 个改动文件） | 0 error / 0 warning | 本轮终端 |
| `vitest run`（全量） | **163 文件 / 1691 例 / 0 失败**，28.08s | 本轮终端 |
| `build:embedded` + `sync:embedded` | 20 个文件、跳过 0 个 `.map`，入口 `index-BTKhAgw3.js` / 5,844,046 字节 | 构建日志 |
| `build-freshness` | ✅ 产物新鲜且服务即产物 | 段首预检 |
| main 受影响子集 F2/F5/F11/F38/F52 | **53/53 / ❌0 / 1 SKIP / EXIT=0**；clickfail 0 条 / 未被救回 0 | `_logs/b112_main_subset3.log` |
| deep M5（Dashboard）/ M10（i18n 完整性） | M5 **27✅/0❌**、M10 **4✅/0❌**（英文模式中文残留 0 处——新增的 zh/en 文案对等由它实证） | `_logs/b112_deep_m5.log`、`_logs/b112_deep_5_10.log` |
| a11y 全站 | **56 路由 / 560 PASS / 0 FAIL / EXIT=0**（逐条 `PASS [` 行 560 = 汇总行 `总计：PASS=560 FAIL=0 RECORDS=560`；入口 `index-BTKhAgw3.js` / 5,844,046 字节） | `_logs/b112_a11y.log` |
| `e2e_assertion_scan --strict --baseline` | 0 处；基线 0 → 0（**+0**） | 本轮终端 |
| `click-failure-audit --gate` | 通过（deep 9 失败 / 1 未救回 / 已登记 1；main 0），两路断面 1.5h | 本轮终端 |
| 悬挂提交审计 | 0 枚 / 归档 **46** 枚全在基线内；自检 43 条双向 | §7 |

### 5.2 未跑面与理由（文件集合证据，不是"上次绿"）

- **80 把电池未整跑**：本轮未增删门禁（仍 80 把）。**收口期改过一把门禁脚本**
  （`scripts/dangling_audit.py`，见 §7.4）⇒ 它的自检与本体已按"改了就复跑"逐把实跑
  （`dangsynth` / `dangaudit` = PASS 2 / FAIL 0）；其余受影响的三把
  （`vitest` / `assertscan` / `clickfail`）已逐把单跑，见 5.1。
- **`backendlog` / `operlog` / `endpcov` / `seed_diff` / `seed` 族未跑**：`stepby-axum` 零改动，
  种子/迁移零改动；这四把的断面闸要求"覆盖一次全量浏览器轮"，本轮是部分轮 ⇒ 跑了也只会
  UNRUN，按纪律不把这句"没跑"洗成结论。
- **`actgate` 未跑**：页面控件增删改零处（新增的两个判据都在既有控件上打，未加按钮、
  未改可访问名；`chartDownloaded`→`chartDownloading` 只动提示文案，不进动作清单）。
- **main / deep / a11y 全量**按十轮节奏排在 b120；本轮三段受影响面已给出可复跑凭证。

## 6. 遗留与边界

- **`window.open` 被拦不可观测**（1.5）：带 noopener 时返回值恒 null，"能开/不能开"无法区分；
  四处站点均为用户手势直开，风险面可接受。要真正可观测只能去掉 noopener 再用 `window.closed`
  轮询——那是**拿安全换遥测**，明确不做。
- **打印内容不判样式**：判据只看"有数据行 + 无脚本 + 标题非空"，不判打印排版；
  `@media print` 的样式由人工按需检查。
- **原生通知的成功链**只在 jsdom 里被钉住（headless 无法授权 `Notification.permission`），
  真机行为（尤其是移动端走 SW 的路径）没有 CI 载体；记录在此而不是假装覆盖了。
- **`saveBlob` 的 `true` 不等于落盘**：这是通道的硬边界，任何"下载成功"文案都是假成功，
  由模块文档 + T6 的 e2e 负向对照共同钉住。

## 7. 悬挂提交审计与提交面闭环

### 7.1 提交树哈希（被测字节 == 提交字节）

| 仓 | 提交 | 提交前 `git write-tree` | 提交后 `HEAD^{tree}` | 结论 |
|---|---|---|---|---|
| `stepby-vue` | `fb7e3ec362a3be0db04c63e3042f12eae61083c7` | `5702ca07432d66cfe7de61e24627dea43dcf968f` | `5702ca07432d66cfe7de61e24627dea43dcf968f` | 钩子一字未改 |
| 根仓 | `44a5beea2f06bbe6b97a2ab1aea1cecaa2722022` | `3de47fb8e5001f2b81704f9f7f50f258e563af2b` | `3de47fb8e5001f2b81704f9f7f50f258e563af2b` | 根仓 `.git/hooks` 为空（无钩子）⇒ 结构上不可能改写 |

`stepby-vue` 那次是 26 文件 / +1294 −92；提交后 `git status` 干净。`stepby-axum` 本批零改动、无提交。

### 7.2 lint-staged 备份（钩子的副作用）

本次提交时 lint-staged 留下 `45285dceaad24993ad62514f85c3336948948ece`（`WIP on main: 4d44165 …`，
2026-10-28T15:33:53+08:00）。按 ㊲ 的推论，**树哈希相等 ⇒ 不必再做分层内容回查**：

- `git rev-parse 45285dc^{tree}` = `5702ca07…`，与提交后 `HEAD^{tree}` 逐字符相同；
- `git diff --name-only 45285dc HEAD` = **0 文件** ⇒ 结构上不可能携带未提交内容。

归档：`git commit-tree 5702ca07… -p 233d70ba… -p 45285dc… -m "archive: b112 lint-staged 备份…"`
⇒ 新 tip `a989d75fd73e445e9b2b62ae89db0853b516bf62`，`refs/archive/lint-staged-backups` 前移，
`archived` **45 → 46** 枚（逐枚 `rev-list` 核对）；证据写进基线 `dispositions`（46 条，
`45285dc…` 那条含树哈希与 diff 计数）。

### 7.3 收口实测

- `python scripts/dangling_audit.py` ⇒ 三仓 `不可达提交 0 枚`、`✅ 无新增不可达提交`，
  `ℹ 归档引用 refs/archive/lint-staged-backups 覆盖 archived 段登记的 46 枚提交`，EXIT=0；
  根仓提交 `44a5bee` 之后复跑**同数**（三仓 0 枚 / 46 枚覆盖）；
- `--selftest` ⇒ `SYNTH_OK …（43 条双向）`，EXIT=0（条数由脚本自打）；
- `run-gates.py --only dangsynth --only dangaudit` ⇒ **PASS 2 / FAIL 0 / UNRUN 0**。

### 7.4 顺手修：登记通道在"先归档、再登记"顺序下 100% 打不中（工具自身缺陷）

第一次跑 `--update-baseline` 被自己拒绝：

```
❌ 拒绝落基线：比对本身跑不起来（结构性红），不得把'比不了'写成'已登记'
  · stepby-vue：1 枚已归档的备份没有登记进 archived 段（首枚 45285dcea） ⇒ 归档事实没有生效路径；
    先跑 --update-baseline 逐枚核对登记，若仍缺则检查归档提交的 subject 是否以 archive 开头
```

它给的动作**正是**我刚跑的那条命令。根因：b111 新增的 `missing_archive_registrations` 被放进
`audit()` 的**结构性红**里，而 `--update-baseline` 见结构性红就拒绝落盘 ⇒ b86 的既定顺序
（先归档、再登记）**必然**撞上它。这是前言 ⑮"提示没有动作通道 = 没判"在审计工具自己身上的第三面
（前两面是 b88 的 `--update-baseline` 复用判定红、b107 的 N-107-F）。

同一根因还有第二处：`--selftest` 的真实仓正控写的是"归档 tips 必须非空**且逐枚落在 archived 段内**"，
于是"需要登记的那一刻"这条正控自己先红 ⇒ 审批线把人堵在门口，而它守的东西（命名约定）与
登记状态是**两件事**。

修法（与 `fresh_by_repo` / `unbacked_fresh` 的既定范式同族——两条通道对同一件事要不同结局）：

- `audit()` 返回值加一项 `unregistered_archive`，**不再把它放进结构性红**；
- 门禁侧由 `archive_registration_reds()` 点名（基线不得长期比归档事实少）；
- 登记侧只打 `ℹ 归档事实待登记：… ⇒ 本轮由 archived 段的自动并集写入` 并照常落盘；
- 真实仓正控收回到本意（命名约定 ⇒ tips 非空），另加一条真实仓断言
  "`audit()` 不得把'已归档未登记'放进结构性红"（此刻恰好处于中间态，这条是活的正控）；
- 自检新增 5 条双向（门禁侧点名 / 门禁侧不误报 / 登记侧并集确实覆盖 / 两通道方向相反 / 真实仓断言）。
  下一句原先直接索引 `["stepby-vue"]["commits"]`，变异 B 让它崩在 `KeyError` ⇒ 改成取不到也给名字。

**盘上变异（改在被真正执行的那份文件上，`cp` 还原后 `diff -q` 逐字节相同）**：

- A：`archive_registration_reds` 恒返回空集 ⇒ **恰 2 条**红（"门禁侧必须点名" + "两通道方向相反"），
  其余 41 条保持绿；
- B：`merge_archived` 的并集摘掉（`new = set(explained)`）⇒ **恰 3 条**红（b108 那条"自动并入" +
  新增的"登记侧必须并入" + "方向相反"），无 traceback。

初始记录里那 43 条由脚本自打；文档不抄历史条数。
