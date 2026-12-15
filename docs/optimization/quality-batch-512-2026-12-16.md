# 质量批次 b512 — PDF 列对齐与诚实结局、排序 URL 数组边界及 WebSocket 重连定时器

- 日期：2026-12-16
- 起点：根 `1f190ff` / 前端 `1bd81aa` / 后端 `459c3ac`（三仓 clean）
- 性质：前端共享工具的导出链路、URL/排序边界与实时连接可靠性；后端零改动

## 1. 扫描取证

本轮沿着 b511 之后的共享工具与调用链路扫描，重点核对“导出结果是否与界面宣称一致”“来自 URL 的不可信标量是否会被 String 强转洗白”“自排期定时器是否可能被覆盖成孤儿”：

| 扫描面 | 结果 | 判定 |
| -------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `utils/pdf.ts::exportTableToPdf` | 只隐藏命中操作列/空表头/复选框的 `<th>`，body 侧 `operationTds.forEach` 是空循环（注释写“简化：隐藏最后一列”） | 表头少列而表体仍保留全部 `td`，操作日志等表格导出 PDF 后数据整体错列 |
| `utils/pdf.ts::exportTableToPdf` | 内部 `onBeforeExport` 直接覆盖 `...options` 传入的同名钩子 | 调用方自定义导出前处理被静默丢弃 |
| `utils/pdf.ts` + 两个调用点 | `exportElementToPdf` / `exportTableToPdf` 目标不存在时静默 resolve；operlog 与合规报告随后无条件弹成功 | 用户看到“导出成功”但没有任何文件发起保存（假成功） |
| `utils/sortDirection.ts` | `normalizeSortOrder` 用 `String(value ?? '')`；`sameColumn` 用 `String(current.prop ?? '')` | vue-router 重复 query key 给 `string[]`，`String(['asc','desc'])` 得到 `'asc,desc'` 并命中 asc 前缀 ⇒ 非法数组被读成合法方向，同列点击错误取反；数组列名也可经 String 拼成同名 |
| `utils/websocket.ts` | `scheduleReconnect` 直接覆盖 `reconnectTimer`；`connect()` 新建 socket 前不撤销尚未触发的重连定时器 | 退避窗口内手动 `connect()` 再失败时旧句柄被覆盖成孤儿；孤儿定时器按旧节奏另起连接链并虚增重连计数，过早耗尽次数 |
| `utils/websocket.ts` 心跳 | interval 回调里 `ws.send('ping')` 未包 try/catch | 连接在 readyState 检查与 send 之间转入 closing 时同步抛错，冒到全局错误处理 |

## 2. 缺陷取证

- `exportTableToPdf` 的旧回调对 `operationThs` 设置 `display:none`，而 `operationTds` 循环体为空。Element Plus 的 `el-table` 表头与表体是两张独立 `<table>`（各自带 `colgroup`），即使同在一张表里，只藏 `th` 也会让列数错位。实际调用点 `views/monitor/operlog/index.vue` 的表格同时有 selection 列与操作列，两列都被表头隐藏，表体却仍渲染全部列。
- 同一回调把 `options.onBeforeExport` 字段覆盖为内部函数，调用方无法在导出前进一步调整克隆 DOM；这是公开 `PdfOptions` 字段的失效。
- 两个调用点都按“函数返回即成功”写提示：`handlePrintPdf` 在 `await exportTableToPdf(...)` 后 `modal.msgSuccess`，`useComplianceReport.handleExportPdf` 在 `await exportElementToPdf(...)` 后 `ElMessage.success`。实际 DOM 目标缺失或表格尚未渲染时函数直接 return，提示与事实相反。
- `normalizeSortOrder` 在 b317 的接口注释已明确 `SortQuerySource` 的 `isAsc` 可能来自重复 query 的 `string[]`，但实现仍做 `String(value ?? '')`；单元素数组 `['asc']` 会被 String 成 `'asc'` 成为合法方向，多元素 `['asc','desc']` 命中 `^asc`。`resolveSortChange` 的 `sameColumn` 同样把 `['loginTime']` 强转成 `'loginTime'`，可被当成同列同向并错误 flip。
- `scheduleReconnect` 每次只赋值 `this.reconnectTimer = setTimeout(...)`，不先清理旧句柄；`connect()` 也不清理旧定时器。复现序列：首连失败排 1s 定时器 A → 用户在 A 触发前手动 connect 出第二连接 → 第二连接立即失败排 2s 定时器 B（A 句柄被覆盖但仍在队列）→ 1s 后 A 触发再开第三连接，第三连接失败排 C（B 又变孤儿）→ 2s 后 B 继续触发；形成两条交替重连链，`reconnectCount` 增长快于真实退避节奏并提前 `reconnectFailed`，且 `clearTimers()` 无法清掉孤儿句柄。
- 心跳 interval 中 `this.ws.send('ping')` 无保护。`readyState === OPEN` 的判断与 send 之间状态可变化（close 事件异步派发但浏览器内部状态已转 CLOSING），send 规范允许抛 `InvalidStateError`；定时器回调里的未捕获异常会进入全局错误上报，而连接随后仍会由 onclose 正常重连，属噪声与不稳定。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| A. PDF 继续只隐藏表头，把表格改成单 table 结构 | 重构克隆 DOM 合并 thead/tbody | 不采用：改的是 EP 生成的复杂固定列结构，风险高且与“按列语义隐藏”无关 |
| B. PDF 记录应隐藏的表头列下标，同时隐藏 colgroup 对应 col 与 body 对应 td | 遍历 `thead tr` 按 colspan 累计列下标；隐藏 th 并记录下标；同步隐藏所有 `colgroup` 的 col 与 `tbody tr` 中 colspan=1 的同下标 td；跨列展开行不按下标隐藏 | **采用**：不改原 DOM，不改 EP 结构；选择列与操作列在 PDF 中彻底消失且保留展开行；同时保留调用方 `onBeforeExport` 并在内置清理之后执行 |
| C. PDF 目标缺失时抛错，调用方用 catch 提示失败 | 由异常统一走 catch | 可行但调用方现有 catch 文案与错误语义耦合；返回布尔更直接表达“是否真的发起导出”，也避免把缺少表格当成运行时异常 |
| D. PDF 两个导出函数返回 `Promise<boolean>`，调用点按返回值决定成功/失败提示 | 目标缺失返回 false；保存完成返回 true；operlog 与合规报告仅在 true 时提示成功，false 走失败提示 | **采用**：与仓内 `saveBlob`/`copyText` 的诚实结局口径一致；html2pdf 自身抛错仍由调用方 catch 兜底 |
| E. `normalizeSortOrder` 对非字符串先做 String 后再白名单校验 | 校验结果是否恰为 asc/desc 等 | 不采用：仍会把 `['asc']` 洗成合法；数组是非法输入而不是一种字符串风格 |
| F. `normalizeSortOrder` 只接受字符串并 trim；`sameColumn` 要求 current.prop 也是字符串 | 非字符串（数组、数字、对象）一律 undefined；`sameColumn` 不再 String 强转 | **采用**：重复 query 键不会被误读成方向或同列，正常字符串/三字母/大小写行为不变 |
| G. WebSocket 只在 `scheduleReconnect` 入库前清理旧定时器 | 单个入口加 clear | 不够：`connect()` 新建连接时旧定时器仍可能在成功连接后才触发；需两处都收口 |
| H. 抽出 `clearReconnectTimer()`，`scheduleReconnect` 排期前清理、`connect` 真正建连前清理、定时器回调先置空句柄再 connect | 全生命周期单句柄；`clearTimers` 复用同一清理函数 | **采用**：任何时刻最多一个重连定时器，回调触发时句柄先归零，手动重连与自动退避不再产生双链 |
| I. WebSocket 心跳 send 包 try/catch 仅 DEV 留痕 | 发送失败不重抛，连接状态交给 onclose 收口 | **采用**：不改变重连语义，只消除状态竞争导致的全局未捕获异常 |

## 4. 落地

### F1 `utils/pdf.ts` 列对齐、钩子保留与布尔结局

- 新增 `hideNonDataColumns(clone, operationText)`：遍历 `thead tr` 的直接 `th` 子节点，按 `colSpan` 累计真实列下标；命中操作列文案、空表头文本或含 `.el-checkbox` 的列隐藏 `th` 并登记其覆盖的全部下标；随后对所有 `colgroup > col` 与 `tbody tr` 的直接 `td` 按同一套下标隐藏；`td.colSpan > 1` 的展开行不按其起始列下标隐藏。
- 固定列副本 `.el-table__fixed` / `.el-table__fixed-right` 先摘除，排序图标 `.caret-wrapper` 继续清理；内置清理完成后调用 `options.onBeforeExport?.(clone)`，不再覆盖调用方钩子。
- `exportElementToPdf` 与 `exportTableToPdf` 返回 `Promise<boolean>`：目标缺失返回 false，`html2pdf().save()` 完成后返回 true；html2pdf 自身异常仍向调用方抛出。
- 调用点：`views/monitor/operlog/index.vue` 依据返回值在成功/失败文案间分支；`views/monitor/audit-dashboard/useComplianceReport.ts` 仅 `exported === true` 时 `ElMessage.success`，否则 `errorHub.report` 导出失败且不报成功。

### F2 `utils/sortDirection.ts` 拒绝数组/非字符串输入

- `normalizeSortOrder` 仅接受 `typeof value === 'string'`，trim 后判 asc/desc 前缀；数组（重复 query key）、数字、对象一律返回 undefined。
- `resolveSortChange` 的 `sameColumn` 改为 `typeof current.prop === 'string' && current.prop === prop`，不再把数组列名经 `String()` 拼成同名。
- 测试新增重复 query 数组、单元素数组、数字输入、数组列名的对照用例；原有字符串风格与三连点交替用例保持通过。

### F3 `utils/websocket.ts` 重连定时器与心跳

- 新增私有 `clearReconnectTimer()`；`scheduleReconnect` 排期前先清理已有定时器；`connect()` 在真正 `new WebSocket` 前清理待触发定时器；`setTimeout` 回调先 `this.reconnectTimer = null` 再 `connect()`；`clearTimers()` 复用 `clearReconnectTimer`。
- 心跳发送包裹 try/catch，同步抛错仅在 DEV 记录告警，不在定时器内重新抛出。
- 测试新增“退避窗口内手动 connect 再失败不叠加孤儿重连（1s 不新增连接、2s 按第 2 次退避新建）”与“心跳 send 同步抛错不冒成全局异常”两组假时钟用例。

### F4 判据

- 核心变化面 3 文件 **42 tests passed**（pdf 4、sortDirection 11、websocket 27）。
- 变化面 + 影响面合跑 14 文件 **239 tests passed**（含 pdf、sortDirection、websocket、useSortArrow、useCrudTable、useCrudTable.stubApi.guard、useVisiblePolling、visiblePolling.guard、asyncApiRejection.guard、outboundSyncGate.guard、printTable、auditDashboardFailure、pdfPreviewLifecycle、notification）。
- 整仓全量测试按“每十轮一次”约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| -------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 核心工具测试（3 文件） | **42 tests passed**（pdf 4、sortDirection 11、websocket 27） |
| 变化面 + 影响面合跑（14 文件） | **239 tests passed**（含排序、列表、守卫、打印、审计看板、PDF 预览与通知链路） |
| 定向 `vue-tsc`（6 个改动工具/判据 TS 文件） | PASS（临时 `_tsconfig_b512.json` 纳入改动文件与 `src/types/global.d.ts`，跑完已删除，不入库） |
| `npx prettier --check` / `npx eslint --max-warnings=0` | 8 个改动前端文件 PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，23.73s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438/480KB、首屏 CSS 36.6/40KB、全部 JS 1908.3/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、设计器图标目录/布局树首屏命中 0 |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定，本轮仅跑变化面与影响面，未跑全量 |
| 后端 | 零改动（`459c3ac` 不变） |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | ---------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| PDF 导出调用点 | `exportTableToPdf` / `exportElementToPdf` / `utils/pdf` | 生产调用点仅 operlog 页与合规报告 composable 两处，均已改为消费布尔返回值；未发现其它直接跳过返回值报成功的入口 |
| 导出前钩子覆盖 | `onBeforeExport` | 仅 `pdf.ts` 定义与透传；修复后内置清理先执行、调用方钩子后执行，其余无覆盖路径 |
| 排序方向解析 | `normalizeSortOrder` / `resolveSortChange` | 消费方 `useSortArrow`、`applySortChange` 及 14 个页面统一走同一函数；仅接受字符串后数组 query 不再被当方向，正常字符串输入零变化 |
| 重连/自排期定时器 | `scheduleReconnect` / `reconnectTimer` / `setTimeout(` | `websocket.ts` 是唯一维护重连定时器的模块，已做到排期前、建连前、回调入口三处单句柄；`visiblePolling.guard` 自排期扫描仍为 2 处豁免，无新增未登记站点 |
| WebSocket 发送点 | `.send(` | 心跳与 pong 回复两条发送路径：心跳已捕获同步异常，pong 位于 onmessage 外层 try/catch 内不会逃逸 |

## 7. 已知边界

- `exportTableToPdf` 的隐藏列仍保持既有语义：操作列按当前语言的 `common.column.operation` 文本匹配、空表头与含复选框列隐藏；如果业务表格确有需要保留的无标题列，仍会沿用旧行为被隐藏，本轮未扩大该判定范围。
- `colSpan > 1` 的展开行不参与隐藏；普通数据单元格若自身带 `colSpan` 也不按下标隐藏，避免误伤合并单元格。
- `exportElementToPdf` 返回 true 只表示 html2pdf 已执行完 `save()` 的调用链，浏览器是否真正落盘仍不可观测（与 `saveBlob` 同一边界）。
- WebSocket 重连退避基值、30s 上限与 0~1s 抖动保持不变；本次只消除孤儿定时器与计数虚增。心跳发送失败仅在 DEV 打印告警，生产环境由连接关闭事件继续驱动重连。
- 整仓 `npm run typecheck` 在当前 Windows 会话仍受既有 OOM 环境限制；本轮以 6 个工具/判据 TS 文件的定向 `vue-tsc`、8 个改动文件的 ESLint 与完整 `vite build` 覆盖类型与模板编译。
- 按约定本轮不跑全量测试套件；验证集中于改动文件、排序/列表/监控调用链、守卫与构建体积。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`8f75761a3b4949c86ab3e9e3cd10d3e50c58799e` `fix(frontend,b512): align PDF columns, sort query guards and WS reconnect timers`。
- 根仓提交：`f9ad8b51ff8dd596814b087ae034a136e45950af` `docs(b512): record PDF alignment, sort guards and WS reconnect batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `8f75761`）；本段 graphify 实测值回填后再做一次根仓文档提交。
- 后端零改动，`459c3ac` 保持 clean。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `e595f06f2fc921b77eff2f5b56dd03c30e2a06b0`（树 `d7f15738a68064ab34883b3751689555ead5624c` 与最终提交 `8f75761` 逐字节相同，`git diff HEAD e595f06` 为空）；已造归档 wrapper `856dedd9c9ffeda9132ccbde448cfacc13124e3e`（父提交为旧 wrapper `879fe70` 与本备份）接入 `refs/archive/lint-staged-backups`，baseline `dispositions` 登记后执行 `--update-baseline`。最终 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，合计 **41 枚**；归档引用逐枚覆盖 **335 枚**（b511 为 334），无新增不可达提交，审计绿灯。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **22/2700** 个扫描文件，重建 **44614 nodes / 93691 edges / 1666 communities**（b511 为 44588 / 93621 / 1684）；448 个已保存标签，245 个社区按 hub 重命名；warning 仍为 2 个 `.sql` 缺 `tree_sitter_sql`，另有 1 个代码文件无符号提示（`stepby-vue/src/utils/sortDirection.test.ts`）；`graphify-out/graph.json` **49,523,012 bytes**，产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/pdf.ts`
- 新增：`stepby-vue/src/utils/pdf.test.ts`
- 修改：`stepby-vue/src/utils/sortDirection.ts`
- 修改：`stepby-vue/src/utils/sortDirection.test.ts`
- 修改：`stepby-vue/src/utils/websocket.ts`
- 修改：`stepby-vue/src/utils/websocket.test.ts`
- 修改：`stepby-vue/src/views/monitor/operlog/index.vue`
- 修改：`stepby-vue/src/views/monitor/audit-dashboard/useComplianceReport.ts`
- 新增：`docs/optimization/quality-batch-512-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`