# 质量批次 b510 — 监控缺失读数、缓存与分页边界及跨端看板字段口径

- 日期：2026-12-16
- 起点：根 `e49c554` / 前端 `6ed269c` / 后端 `459c3ac`（三仓 clean）
- 性质：前端共享工具边界、监控页读数诚实性、缓存/分页容错与看板校验跨端对齐；后端零改动

## 1. 扫描取证

本轮继续检查共享纯函数工具、监控读数展示与静态守卫，重点核对“缺失读数是否被伪装成零”“外部参数是否可破坏异步/分页边界”“前端校验是否与后端同尺”：

| 扫描面 | 结果 | 判定 |
| ------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `utils/index.ts::formatFileSize` | `Number('') === 0`，空串/纯空白/`null`/`undefined` 一律走成 `0 B` | 监控页 Redis `usedMemoryBytes` 缺失时显示“0 B”冒充零占用；ip-location 模板的 `\|\| 0` 同样把未取到写成 0 B |
| `views/monitor/observability/index.vue` | `formatUptime` 用 `Number(seconds) \|\| 0`；`hitRate` 对缺失计数补 0；`connectedClients` 用 `\|\| '0'` | Redis 档位缺字段时显示 `0s`/`0%`/`0`，与页面“local 档显示 — 而非误导性 0”的判据口径分叉；运行 1 秒还显示 `0m` |
| `utils/apiCache.ts::cachedApi` | `fn(...args)` 同步抛错直接逸出，不进 `.then`/`.finally`；`ttl` 为 NaN/Infinity/负数未拦截 | 同步异常会让 `pendingMap` 永久残留同一 key；非法 TTL 生成 `expireAt=NaN` 却由 `setTimeout(NaN)` 立即清理；超过 2^31-1 ms 的 TTL 被浏览器按 1ms 触发提前删掉未过期缓存 |
| `utils/paging.ts::fetchAllPages` | `pageSize` 直接用 `Math.min/Math.max`；`maxRows` 直接 `Math.max` | `pageSize: NaN` 会向接口发出 `pageSize=NaN`，小数原样下发；`maxRows: NaN` 让首屏后的循环条件恒 false，悄悄只取一页并可能误报截断 |
| `utils/theme.ts::handleThemeStyle` | 暗色判据有 `typeof document` 守卫，紧接着裸读 `document.documentElement` | 无 document 的预渲染/非浏览器宿主仍抛 ReferenceError，守卫只挡了半句 |
| `utils/reportBoard.ts::cardFieldError` | `id` 用 JS `.length`（UTF-16 code unit），标题用 Unicode 字符，而后端 `validate_config` 对 `id` 用 `.len()`（UTF-8 字节） | 22 个汉字（66 字节）或 17 个 emoji（68 字节）前端放行、后端 400；前后端上限不是同一把尺 |
| `utils/pageSizeLimit.guard.test.ts`（预先存在） | L2 规则把任意 `.length >= 50` 当成“按请求 pageSize 判截断” | b503 引入的 `if (columns.length >= 500) break`（用户偏好列白名单上限）被误报，影响面合跑时红灯；静态守卫需要区分集合帽与分页截断判据 |

## 2. 缺陷取证

- `formatFileSize('')`：`typeof bytes === 'string'` 后 `Number('')` 为 0，命中 `n === 0` 返回 `0 B`；`null` 经宽松路径同样折成 0。Redis INFO 未返回 `used_memory` 时后端字段为空串，监控页因此把“取不到”绘成“零占用”。
- `formatUptime('')` 与 `Number(seconds) || 0` 同族；`hitRate` 对 `keyspaceHits`/`keyspaceMisses` 空串各补 0 后算出 `0%`；`connectedClients || '0'` 也在空串时落成 `0`。此外 `formatUptime('1')` 走 `m = Math.floor(1 / 60) = 0` 返回 `0m`，不足一分钟的真实运行时长被四舍五入成零分钟。
- `apiCache.ts` 的 `const p = fn(...args).then(...).finally(...)` 要求 `fn` 一定返回可链式 Promise；若适配层同步抛错，异常在 `pendingMap.set(cacheKey, p)` 之前逸出，后续同 key 调用若命中残留 pending 会永远拿到旧 rejected Promise。`setTimeout(ttl + 100)` 在超过 `MAX_TIMER_DELAY_MS`（2_147_483_647）时溢出为 1ms，条目尚未过期就被清掉。
- `fetchAllPages` 的 `Math.max(1, options.pageSize ?? 100)` 对 NaN 仍为 NaN，`Math.min(NaN, 100)` 继续为 NaN；`maxRows` 为 NaN 时 `rows.length < maxRows` 与 `rows.length > maxRows` 均恒 false，循环只拿第一页且 `truncated` 与真实上限脱节。
- `handleThemeStyle` 在 `typeof document !== 'undefined'` 的同一函数里裸读 `document.documentElement`；在无 DOM 环境调用必然抛错，与 `fullscreen.ts` 等对外工具的无 DOM 静默返回约定不一致。
- `reportBoard.ts` 后端 `sys_report_board_service.rs::validate_config` 校验 `card.id.len() > 64`（Rust `String::len` 为 UTF-8 字节数），前端旧实现 `card.id.length > 64` 按 UTF-16 码元计数；两者对中文/emoji 的放行边界不同。
- `pageSizeLimit.guard.test.ts::findRequestValueThresholds` 的正则覆盖所有 `.length >= N` 行，不区分 `if (...) break` 这种集合上限帽式与真正把行数和请求值比较的截断判据，导致 b503 正常代码被误伤。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| -------------------------------------------------------------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| A. 保留 `Number('') === 0`，由调用方各自判空 | 监控页每个字段自己判空 | 不采用：同一缺失值口径要散落到多页，ip-location 模板已经再犯一次 |
| B. `formatFileSize` 显式把空白/`null`/非法类型当哨兵；监控页集中数值解析 | 工具层对空值返回 `—`；页面用 `parseMetricNumber` 统一校验非负有限数，缺任一计数则命中率 `—` | **采用**：单一事实源，合法 0 仍显示 0、合法 0 B 仍显示 0 B，缺失读数不再伪装成零 |
| C. 只修 `formatFileSize`，保留 Redis 其他字段的 `\|\| 0` | 范围最小 | 不采用：同一卡片里内存显示 `—`、运行时长/命中率/连接数仍显示 0 会形成新的内部矛盾 |
| D. 把 `apiCache` 失效口径改成单 key 只影响自己 | 缩小代次递增范围 | 不采用：现有代次保守策略是 b253/b257/b258 已锁定的正确性判据，本轮不动 |
| E. `cachedApi` 用 `Promise.resolve().then(() => fn())` 延迟调用 | 统一转 rejected Promise | 不采用：会把 `fn` 的同步调用语义改为微任务，破坏现有并发/调用次数断言；改为同步 try/catch 包成 rejected Promise 保留即时调用 |
| F. 非法 TTL 统一不缓存；大 TTL 分片续排 | `isCacheableTtl` 拒绝 0/负/NaN/Infinity；`scheduleExpiry` 按上限续排并在到期前重新计时 | **采用**：既不残留 NaN/负定时器，也不把超过 24.8 天的合法 TTL 提前清掉 |
| G. `fetchAllPages` 归一页大小与最大行数为有限正整数 | 非有限 pageSize 回 100、小数/越界取整钳制；非有限 maxRows 回默认硬上限 | **采用**：防止非法查询参数发出，同时保持合法调用语义不变 |
| H. `handleThemeStyle` 在函数入口统一守门 | 无 document/documentElement 直接返回 | **采用**：与同模块 `fullscreen` 等工具一致，测试用 stub 全局验证 |
| I. 看板 id 校验改按 UTF-8 字节计数 | 复用 `TextEncoder` 计算字节长度，对齐后端 `.len()` | **采用**：前后端同一上限，ASCII 行为不变，中文/emoji 不再前端放行后端拒绝 |
| J. 守卫 L2 引入同行 `break/continue` 帽式豁免 | 仅跳过单行 `if (...length >= N) break/continue`，块语句/赋值形态继续报错 | **采用**：修复 b510 前已存在的误报，同时用合成用例锁住真实分页误判仍必抓 |

## 4. 落地

### F1 `utils/index.ts::formatFileSize` 与监控页缺失读数

- `formatFileSize` 入参类型扩展为 `number | string | null | undefined`；空串/纯空白、`null`/`undefined`、非法类型与 NaN/负数统一返回 `—`；合法 `0` 仍返回 `0 B`。
- `observability/index.vue` 新增 `parseMetricNumber`（空串/非数字/负数返回 null）；`formatUptime` 对缺失显示 `—`，不足 60 秒按秒显示、0 秒显示 `0s`；`hitRate` 任一计数缺失显示 `—`，合法零流量显示 `0%`；`connectedClients` 缺失显示 `—`、合法 0 仍显示 `0`；`usedMemoryBytes` 直接交给 `formatFileSize`。
- `ip-location/index.vue` 两处 `formatFileSize(status?.mmdbSize || 0)` 改为直接传 `status?.mmdbSize`，状态未取到或字段缺失时显示 `—` 而非 `0 B`。
- 测试新增空串/空白/`null`/`undefined` 判据、监控页缺字段与合法零值/1 秒时长判据、ip-location 缺失大小判据。

### F2 `utils/apiCache.ts::cachedApi`

- 新增 `isCacheableTtl`：仅有限正数可缓存；0/负数/NaN/Infinity 不写缓存、不设定时器。
- 新增 `CacheRecord`、`unrefTimer`、`scheduleExpiry`：单次延时上限 2_147_483_647 ms，超长 TTL 先按上限分片，回调未到期则重排，到期才删除；保留原先 `unref` 行为。
- `fn(...args)` 同步调用包入 try/catch：同步抛错转 rejected Promise，仍经过 `.then`/`.finally` 清理 pending，调用方契约保持返回 Promise；正常调用仍保持同步发起语义。
- 测试新增同步抛错后恢复、四类非法 TTL 不缓存且零定时器、30 亿 ms 超长 TTL 分片续排判据。

### F3 `utils/paging.ts::fetchAllPages`

- 新增 `normalizePageSize`：非数字/非有限回 `SERVER_MAX_PAGE_SIZE`，小数向下取整并钳到 1..100。
- 新增 `normalizeMaxRows`：非数字/非有限回默认 `FETCH_ALL_MAX_ROWS`，小数向下取整且不小于 pageSize。
- 测试新增 NaN/小数/负数/0 pageSize，NaN/Infinity maxRows 与小数 maxRows 判据，原有逐页截断断言保持不变。

### F4 `utils/theme.ts::handleThemeStyle`

- 函数入口增加 `typeof document === 'undefined' || !document.documentElement` 守卫，无 DOM 宿主静默返回；后续暗色判据不再重复判空。
- 测试新增 stub 全局无 document 时两次调用不抛错、恢复后可正常写 CSS 变量判据。

### F5 `utils/reportBoard.ts::cardFieldError`

- 新增模块级 `TextEncoder` 与 `utf8ByteLength`，卡片 id 上限按 UTF-8 字节比对后端 `validate_config` 的 `.len()`。
- 测试新增中文 21/22 字、emoji 16/17 个、ASCII 64/65 字节边界判据。

### F6 `utils/pageSizeLimit.guard.test.ts`（预先存在误报）

- `findRequestValueThresholds` 在数字阈值分支跳过单行 `if (...length >= N) break/continue` 的集合上限帽式，保留块语句/赋值形态与常量阈值扫描。
- 测试新增 `columns.length >= 500) break` 放行与 `rows.length >= 100) { truncated = true }` 必抓的对照，守卫恢复绿灯。

### F7 判据

- 核心工具变化面 5 个文件 **97 tests passed**（index 29、apiCache 26、reportBoard 24、paging 9、theme 9）；页面变化面 2 个文件 **17 tests passed**（observability 9、ip-location 8）。
- 变化面 + 影响面合跑 17 个文件 **225 tests passed**，覆盖 formatFileSize/pageSizeLimit 守卫、settings/user store、useRemoteOptions、报表看板与多个分页消费页。
- 整仓全量测试按“每十轮一次”约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| -------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 核心工具测试（5 文件） | **97 tests passed**（reportBoard 24、paging 9、apiCache 26、theme 9、index 29；含本轮全部新增判据） |
| 页面变化面（2 文件） | **17 tests passed**（observabilityPage 9、ipLocationPage 8） |
| 变化面 + 影响面合跑（17 文件） | **225 tests passed**（另含 formatFileSize.guard、pageSizeLimit.guard、settings、user、useRemoteOptions、reportBoardSnapshot、dictDetailStats、mappingType、previewRace、designerPage） |
| 定向 `vue-tsc`（11 个改动 TS/判据文件） | PASS（临时 tsconfig 仅纳入改动 TS 文件并以最小 API 类型桩隔离 request→router 级联，跑完已删除，不入库） |
| `npx prettier --check` / `npx eslint --max-warnings=0` | 15 个改动前端文件 PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，23.18s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438/480KB、首屏 CSS 36.6/40KB、全部 JS 1908.2/1950KB、单 chunk 257.9/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、设计器图标目录/布局树首屏命中 0 |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定，本轮仅跑变化面与影响面，未跑全量 |
| 后端 | 零改动（`459c3ac` 不变） |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | ------------------------------------------------------ | ------------------------------------------------------------------------------------------------ |
| 文件大小展示 | `formatFileSize(` / `mmdbSize \|\| 0` | 27 处调用逐一看过：observability 改直接传值，ip-location 两处去掉 `\|\| 0`；其余调用传入后端数值字段，合法 0 保留 `0 B`，缺失/null 由统一工具返回 `—` |
| 监控指标缺失 | `Number(...) \|\| 0` / `uptime` / `keyspaceHits` | observability 四个 Redis 专属字段统一走 `parseMetricNumber`；health 页走 `useUptimeClock` 且已有“未采样不造数”测试，不受影响 |
| 定时器延时 | `setTimeout(` + 变量延时 | 其余命中为固定轮询/退避常量（errorHub FLUSH_MS、websocket 重连退避、无头轮询），没有第二个可由外部 TTL 传入的缓存定时器 |
| 分页选项 | `fetchAllPages(` 全部消费页 | EventCatalogSection、dict detail、scimGroup、report designer、SubReportSection 等同一入口；新增归一不改变合法调用，`useRemoteOptions` 与 `pageSizeLimit.guard` 全绿 |
| 无 DOM 边界 | `typeof document` / `document.documentElement` | `theme.ts` 补齐入口守卫；`fullscreen`、`formValidate`、`scroll-to` 等已有各自守卫，未发现同函数内半句裸读 |
| 看板字段校验 | `MAX_FIELD_LEN` / `card.id` / `.length` | `reportBoard.ts` 仅 id 改字节口径，标题保持 Unicode 字符口径与后端 `chars().count()` 对齐；前后端 24 卡上限与 sourceKey 白名单断言不变 |

## 7. 已知边界

- `formatFileSize` 的空白哨兵只识别空串/纯空白；`'0'`、`0` 仍是合法零值，返回 `0 B`，避免把真实零读数吞成 `—`。
- Redis INFO 字段缺失时命中率显示 `—` 而不是按 0/0 的 `0%`；合法零流量（hits=0, misses=0 均返回）仍显示 `0%`。
- `apiCache` 非法 TTL 统一按“不缓存”处理；调用方传 0 不再产生“立即过期但短暂命中”的模糊态。
- `fetchAllPages` 的 `maxRows` 显式传 `Infinity` 视为非法输入回默认 1000 硬上限；显式有限大值仍按调用方意图执行。
- `reportBoard` id 字节上限通过 `TextEncoder` 计算，孤立代理项按 UTF-8 替换字符计 3 字节；后端 JSON 反序列化不会产生此类非法 id。
- 整仓 `npm run typecheck` 在当前 Windows 会话仍受既有 OOM 环境限制，本轮以定向 `vue-tsc` + 构建覆盖类型。
- 按约定本轮不跑全量测试套件；验证集中于改动文件、共享工具消费者、守卫与构建体积。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`9ae1a9d fix(frontend,b510): harden formatting, cache, pagination and telemetry boundaries`。
- 根仓提交：本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json`。
- 后端零改动，`459c3ac` 保持 clean。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `b05a6b1`（树 `3416352` 与最终提交
  `9ae1a9d` 逐字节相同）；已造归档 wrapper `ce2e269`（父提交为旧 wrapper `2c2f023` 与 `b05a6b1`）
  接入 `refs/archive/lint-staged-backups`，baseline `dispositions` 登记证据后执行
  `--update-baseline`。最终 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，
  合计 **41 枚**；归档引用逐枚覆盖 **333 枚**（b509 为 332），无新增不可达提交，审计绿灯。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、docdelta、
  metricsdoc、docnumsynth、docnum）；11 把手工文档守卫（md_table_guard、doc_heading_guard、
  doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、
  doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）
  全部 EXIT=0。
- graphify：提交后执行 `graphify update .`，增量重提取 **29/2696** 个扫描文件，重建
  **44561 nodes / 93544 edges / 1653 communities**（b509 为 44530 / 93471 / 1683）；
  453 个已保存标签，274 个社区按 hub 重命名；warning 仍为 2 个 `.sql` 缺 `tree_sitter_sql`，
  另有 2 个代码文件无符号提示（`stepby-vue/src/utils/apiCache.test.ts`、
  `stepby-vue/src/utils/index.test.ts`）；`graphify-out/graph.json` 49,453,544 bytes，
  产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/apiCache.ts`
- 修改：`stepby-vue/src/utils/apiCache.test.ts`
- 修改：`stepby-vue/src/utils/index.ts`
- 修改：`stepby-vue/src/utils/index.test.ts`
- 修改：`stepby-vue/src/utils/pageSizeLimit.guard.test.ts`
- 修改：`stepby-vue/src/utils/paging.ts`
- 修改：`stepby-vue/src/utils/paging.test.ts`
- 修改：`stepby-vue/src/utils/reportBoard.ts`
- 修改：`stepby-vue/src/utils/reportBoard.test.ts`
- 修改：`stepby-vue/src/utils/theme.ts`
- 修改：`stepby-vue/src/utils/theme.test.ts`
- 修改：`stepby-vue/src/views/monitor/ip-location/index.vue`
- 修改：`stepby-vue/src/views/monitor/ip-location/ipLocationPage.test.ts`
- 修改：`stepby-vue/src/views/monitor/observability/index.vue`
- 修改：`stepby-vue/src/views/monitor/observability/observabilityPage.test.ts`
- 新增：`docs/optimization/quality-batch-510-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`