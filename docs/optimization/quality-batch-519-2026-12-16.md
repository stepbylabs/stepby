# 质量批次 b519 — 防抖撤销、favicon 默认图标恢复、跨列表格列名对齐、强制下线单飞与下载兜底/掩码/日志边界

- 日期：2026-12-16
- 起点：根 `c5d2f818` / 前端 `defacae4` / 后端 `4ef67198`（三仓 clean）
- 性质：前端远程候选防抖竞态、favicon 持久化残留、移动卡片跨列错位、强制下线重复执行；后端下载兜底名统一、脱敏保留计数溢出、日志清理超大保留期日期溢出

## 1. 扫描取证

本轮继续扫描前端共享 composables 与 utils、后端公共基础设施模块，重点核对"手动搜索/重试是否撤销未触发的防抖定时器""无初始 favicon link 时徽标能否恢复""展开行/跨列单元格在移动卡片模式下是否被错误贴上首列列名""连续 forceLogout 推送是否被单飞闸收口""两个下载响应头是否共用同一兜底名清洗口径""掩码保留位数与日志保留天数在极端入参下是否溢出 panic"：

| 扫描面 | 结果 | 判定 |
| --------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `composables/useRemoteOptions.ts::search` | `search()` 与 `retry()` 直接发请求，不清理 `searchDebounced()` 已排定的 300ms 定时器 | 手动刷新/重试已发出最新查询后，旧防抖窗口到点仍会补发一次相同关键字请求，造成重复查询与结果竞态 |
| `composables/useFaviconBadge.ts::loadOriginalFavicon` | 只有初始存在 favicon link 时记录 `originalHref = link.href`；无 link 时取兜底 `/favicon.ico` 但不写入 `originalHref` | 页面初始无 icon link 时，`updateBadge()` 会新建 link 并写入红点 dataURL；之后 `resetBadge()`、计数归零或最后实例卸载因 `originalHref` 为空无法恢复，红点 dataURL 永久残留 |
| `composables/useMobileTableCards.ts::injectLabelsIntoTable` | 按 `td` 在行内序号取 `labels[i]`，不读取 `colSpan` | 展开行或合并单元格 `colspan=3` 会被贴上第一列列名；跨两列后后续单元格列下标也未按跨度推进，移动端字段名错位 |
| `utils/wsSessionEvents.ts::handleForceLogout` | 无执行中/跳转窗口单飞闸，重复推送会重复提示、重复调用 `logOut()` 并排多个 500ms 跳转定时器 | 同一次强制下线连续多帧会叠错误提示、重复登出请求与多次登录页跳转 |
| `common/http_download.rs::download_filename_header` 与 `ensure_extension` | `download_filename_header` 对空文件名直接 `url_encode(fallback)`，未经 `sanitize_filename` 与 ASCII 兜底；`ensure_extension` 对空基名也拼出 `.xlsx` | 两个响应头兜底名不一致（`Content-Disposition` 为 `download`，`download-filename` 为编码后的非 ASCII 串或带 CRLF 清洗差异）；空基名会生成隐藏文件 `.xlsx` |
| `utils/masking.rs::mask_keep` | `n <= keep_prefix + keep_suffix` 使用无保护 `usize` 加法，随后按 `keep_prefix` 切片 | `usize::MAX` 等极端保留位数会在 debug 溢出 panic、release 回绕后越界切片，违背"所有输入安全"的模块契约 |
| `common/log_file.rs::cleanup_expired_log_files` | `today_utc - Duration::days(i64::from(retention_days))` 直接做未检查日期减法 | `retention_days = u32::MAX` 等异常配置可能让 chrono 日期越界 panic，后台日志清理任务崩溃 |

## 2. 缺陷取证

- `useRemoteOptions` 是远程下拉候选源的统一入口，`search` 被 `retry` 与页面手动刷新复用。旧实现中 `searchDebounced` 的定时器只在 `reset` 与作用域销毁时取消；用户在输入防抖窗口内点击查询/重试时，`search` 先发一次请求，300ms 后旧定时器再发一次同关键字请求，后发响应会覆盖先发结果并让 loading 二次闪烁。
- `useFaviconBadge` 的徽标能力作用于全局 `document.head`。页面没有初始 `<link rel="icon">` 时，`getFaviconLink()` 创建空 href 节点，`loadOriginalFavicon` 又只在 `link` 存在时记录原始 href；新建节点经 `link.href` 读取还可能得到空串或解析后的页面 URL。结果恢复分支 `if (originalHref)` 永远不进，红点 dataURL 留在 favicon 上直到刷新页面。
- 移动卡片模式由 `injectLabelsIntoTable` 给每个 `td` 写 `data-label`，CSS 用 `::before` 显示列名。Element Plus 展开行与合并行只有一个跨列 `td`，旧实现把它当第一列并把后续列名整体错位；展开详情顶部会出现"第一列列名"，后续列若存在则拿到错误字段名。
- `wsSessionEvents` 在 `main.ts` 全局注册一次，强制下线由服务端连续推送多帧是既有容错场景。旧实现每帧都执行提示、`await userStore.logOut()` 与 500ms 后 `goLogin()`；无单飞闸时重复提示、并发登出以及多个跳转定时器同时存在，登出慢时还会无限叠加。
- `http_download` 的形状锁要求 `Content-Disposition` 与 `download-filename` 必定成对且同名。`build_content_disposition` 已把兜底名清洗并做 ASCII 校验，但 `download_filename_header` 单独用原始 `fallback` 编码：空文件名 + 非 ASCII 兜底名时，两个头分别给出 `download` 与百分号编码原文，甚至 CRLF 会进入兜底名后再被前端解码；`ensure_extension` 对所有无扩展名输入都拼 `.{ext}`，空基名会变成隐藏文件 `.xlsx` 而不是走兜底名。
- `masking::mask_keep` 文档承诺空串/过短串/极端入参安全。`usize::MAX + 1` 在 debug 直接 panic，在 release 回绕为 0 后 `n <= 0` 为假，随后 `chars[..usize::MAX]` 越界 panic；两个保留位数任一为极大值即可触发。
- `log_file::cleanup_expired_log_files` 的 `retention_days` 来自配置 `u32`，未限制上限。`Duration::days(4_294_967_295)` 约 1170 万年后与 `NaiveDate` 相减超出 chrono 可表示范围，减法实现会 panic，后台清理线程随之中断。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| A. `useRemoteOptions.search` 入口调用 `cancelPendingDebounce()`，并把防抖状态与取消助手移到 `search` 之前 | 立即搜索/重试撤销未触发的定时器并放行被合并的等待 Promise，随后正常发起新请求 | **采用**：手动刷新后不再补发重复请求；等待中的 `searchDebounced` 调用方不会永久 pending；防抖到点路径已先清空 timer 与等待列表，调用 `search` 时取消助手为 no-op |
| B. 仅在 `retry` 中取消防抖 | 只修重试按钮 | 不采用：`search` 是公开入口，页面手动查询同样会触发重复请求；收口在入口才能覆盖全部调用方 |
| C. `loadOriginalFavicon` 改用 `getAttribute('href')` 取原始值并统一写入 `originalHref`，缺省为 `/favicon.ico` | 现有 link、无 href 的新建 link、完全无 link 三种形态共用同一原始地址口径 | **采用**：避免 IDL `href` 空值/页面 URL 污染加载与恢复；恢复分支对无初始 link 场景同样生效 |
| D. 无初始 link 时在 reset 后直接移除新建 link | 用节点存在性代替原始地址 | 不采用：无法区分调用方后续新增的 link，且与已有"恢复到原 href"路径分裂；统一记 `/favicon.ico` 更简单可测 |
| E. `injectLabelsIntoTable` 维护 `colIndex`，按 `colSpan` 推进；跨列 `td` 不加 `data-label` | 单元格跨度大于 1 时不冒充单列字段名，普通单元格按累计列下标取表头 | **采用**：修复展开行与部分合并行，普通表格行为不变，测试可覆盖混合跨度行 |
| F. 移动卡片模式直接把展开行/合并表挂 `no-mobile-cards` | 整体回退横滚表格 | 不采用：会把仅含个别跨列行的正常业务表也一刀切退回横滚，体验倒退 |
| G. `handleForceLogout` 增加模块级单飞标志，覆盖提示、登出与 500ms 跳转窗口，跳转发起后复位 | 用 Promise 等待跳转定时，`finally` 复位；外层捕获异常避免未处理拒绝；`logOut` 失败仍继续跳转 | **采用**：重复帧只执行一次；跳转完成后下一次强制下线仍生效；保留既有提示与 500ms 延时时序 |
| H. 强制下线后永久锁死不再响应 | 简单布尔锁 | 不采用：同一 SPA 生命周期内用户重新登录后再次被强制下线将失效 |
| I. `http_download` 抽 `effective_fallback` 供两个头共用，统一清洗与 ASCII 兜底为 `download`；`ensure_extension` 对空基名/纯点号不拼扩展名 | 兜底名单一判据，空基名留给后续兜底逻辑 | **采用**：两头条名一致，空基名回落到 `export.xlsx` 或 `download`，不再产生 `.xlsx` 隐藏文件；既有 `x.` 继承扩展名行为保持 |
| J. 只在 `download_filename_header` 补一次清洗但不改 `ensure_extension` | 局部修一个出口 | 不采用：`ensure_extension` 空基名会把名义文件名先变成 `.sql`，导致清洗后仍绕过兜底并生成隐藏文件 |
| K. `mask_keep` 用 `saturating_add` 判定保留长度之和 | 溢出必然大于 `n`，走整串掩码 `***` fail-closed | **采用**：一行修复，避免溢出与越界切片；不改变正常输入输出 |
| L. `mask_keep` 用 `checked_add` 溢出时 panic 或返回空串 | 显式拒绝极端入参 | 不采用：违背模块"极端输入安全"契约，且空串会造成展示缺失；`***` 与过短串口径一致 |
| M. 日志清理用 `checked_sub_signed` 失败时取 `NaiveDate::MIN` | 保留期大到早于所有可能日志日期，等价全部保留 | **采用**：安全降级不 panic，不误删任何日志；正常日期范围行为不变 |
| N. 限制配置层 `retention_days` 上限并在函数内保持旧减法 | 从入口拒绝超大值 | 不采用：函数是公共 API，仍可能被其它调用方或测试以极端值调用；函数内检查才是完整防线 |

## 4. 落地

### F1 前端 `composables/useRemoteOptions.ts` 立即搜索撤销 pending 防抖

- 防抖状态、`cancelPendingDebounce` 与 `onScopeDispose` 移到 `search` 之前；`search` 入口先调用 `cancelPendingDebounce()`，撤销未触发定时器并让被合并的 `searchDebounced` 等待 Promise 立即 resolve。
- `useRemoteOptions.test.ts` 新增用例：`searchDebounced('old')` 后立即 `search('fresh')`，只发一次 `fresh` 请求，推进 600ms 不再补发，候选保持 `fresh`。

### F2 前端 `composables/useFaviconBadge.ts` 原始图标地址与无 link 恢复

- `loadOriginalFavicon` 改用 `link?.getAttribute('href')?.trim() || '/favicon.ico'` 取原始地址，并无论 link 是否存在都写入 `originalHref`；避免新建/无 href 节点的 IDL `href` 为空或解析成页面 URL。
- `useFaviconBadge.test.ts` 的"无 link 时创建"用例补充 `resetBadge()` 后断言 link 恢复到 `/favicon.ico`。

### F3 前端 `composables/useMobileTableCards.ts` 跨列单元格列名对齐

- 注入循环维护 `colIndex`，按 `Math.max(1, colSpan || 1)` 推进；跨度大于 1 的 `td` 移除 `data-label`，普通单元格按累计列下标取表头。
- `useMobileTableCards.test.ts` 新增展开行 `colspan=3` 与跨两列后接普通单元格用例：跨列格无 `data-label`，后续单元格正确拿到第三列表头。

### F4 前端 `utils/wsSessionEvents.ts` 强制下线单飞闸

- 模块级 `forceLogoutInFlight` 在提示与 `logOut()` 之前置位；用 `await new Promise` 等待 500ms 跳转定时并在 `finally` 复位，覆盖登出完成到跳转发起窗口内的重复推送；外层捕获异常避免未处理拒绝，`logOut` 抛错仍继续回登录页。
- 新增 `src/utils/wsSessionEvents.test.ts`：三帧并发只提示/登出一次；499ms 未跳转、500ms 跳转一次；闸复位后下一次强制下线再次生效；`logOut` 抛错仍跳转；`registerWsSessionEvents()` 幂等只注册一组监听。

### F5 后端 `common/http_download.rs` 下载兜底名统一与空基名保护

- 新增 `effective_fallback(fallback)`：先 `sanitize_filename`，为空或非 ASCII 时退化为 `download`；`build_content_disposition` 与 `download_filename_header` 共用。
- `ensure_extension` 在 `filename.trim_end_matches('.')` 为空（空基名或纯点号）时原样返回，不再拼出 `.xlsx` 隐藏文件。
- 测试新增 `download_filename_header_shares_sanitized_fallback_with_content_disposition`：兜底名 CRLF 清洗为 `bad.xlsx`；无扩展名非 ASCII 兜底与空基名 ASCII 兜底时两个响应头同名；`ensure_extension` 对空串与纯点号原样返回。

### F6 后端 `utils/masking.rs` 掩码保留计数饱和加法

- `mask_keep` 将 `n <= keep_prefix + keep_suffix` 改为 `n <= keep_prefix.saturating_add(keep_suffix)`，溢出时直接整串替换为 `***`。
- 新增 `test_mask_keep_overflowing_keep_counts_fail_closed`：`usize::MAX` 分别作为前缀、后缀与双保留位数均返回 `***`，不 panic。

### F7 后端 `common/log_file.rs` 超大保留期日期下溢保护

- `cleanup_expired_log_files` 使用 `today_utc.checked_sub_signed(Duration::days(i64::from(retention_days))).unwrap_or(NaiveDate::MIN)`；异常超大保留期降级为全部保留。
- 新增 `huge_retention_days_saturates_to_keep_all_without_panic`：`u32::MAX` 保留期下旧日志保留、`removed = 0`、`kept = 1`、不 panic。

### F8 判据与验证口径

- 前端核心变化测试 5 文件 **52 tests passed**（useRemoteOptions、useFaviconBadge、useMobileTableCards、wsSessionEvents、sessionExpiry）；直接守卫/回归影响面 4 文件 **30 tests passed**（activatedEvents、remoteMethodDebounce、loadBeforeWrite、pageSizeLimit）；合并 **9 files / 82 tests passed**；提交后核心 5 文件复跑 **52 tests passed**。
- 后端 3 组定向过滤 **43 tests passed**（`utils::masking::tests` 26、`common::http_download::tests` 11、`common::log_file::tests` 6）。
- 整仓全量测试按"每十轮一次"约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| ----------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 前端定向 `npx vitest run`（核心 5 文件） | **5 files / 52 tests passed** |
| 前端守卫/影响面 `npx vitest run`（4 文件） | **4 files / 30 tests passed** |
| 前端合并复跑 `npx vitest run`（9 文件） | **9 files / 82 tests passed** |
| 前端提交后核心复跑 `npx vitest run`（5 文件） | **5 files / 52 tests passed** |
| 前端 `npx prettier` 与 `npx eslint --max-warnings=0`（8 个改动文件） | PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，27.28s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438.7/480KB、首屏 CSS 36.6/40KB、全部 JS 1909.7/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、图标目录与布局树首屏命中 0 |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo test --lib utils::masking::tests` | **26 tests passed**（含溢出保留位数用例） |
| 后端 `cargo test --lib common::http_download::tests` | **11 tests passed**（含兜底名一致与空基名用例） |
| 后端 `cargo test --lib common::log_file::tests` | **6 tests passed**（含超大保留期用例） |
| 后端编译警告 | 定向测试日志未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按"每十轮一次"约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------------- | ------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 远程候选防抖 | `searchDebounced`、`cancelPendingDebounce`、`debounceTimer`、`useRemoteOptions` | 防抖状态仅 `useRemoteOptions.ts` 一处；`search`、`retry`、`reset`、作用域销毁共享同一取消助手；`remoteMethodDebounce.guard` 形状锁通过；无第二套未清理的防抖请求队列 |
| favicon 原始地址 | `originalHref`、`getFaviconLink`、`link[rel~="icon"]` | 仅 `useFaviconBadge.ts` 维护 favicon link；初始 href 统一经 `getAttribute` 读取并在无 link 场景回落到 `/favicon.ico`，更新/重置/卸载三条恢复路径共用同一 `originalHref` |
| 移动卡片列名 | `data-label`、`injectLabelsIntoTable`、`colSpan` | 生产注入仅 `useMobileTableCards.ts` 一处；跨列格统一跳过标记并按跨度推进列下标；普通表、合并表头 `no-mobile-cards` 重评与语言切换逻辑保持 |
| 强制下线 | `handleForceLogout`、`forceLogout`、`sessionExpired` | 强制下线处理仅 `wsSessionEvents.ts` 一处，已加单飞；`sessionExpiry.ts` 的 `handling` 闸与 `permission.ts` 登录后复位未受影响，`sessionExpiry.test` 接线断言通过 |
| 下载兜底与扩展名 | `effective_fallback`、`ensure_extension`、`download-filename`、`build_content_disposition` | 响应头构造形状锁确认 `Content-Disposition` 与 `download-filename` 只能经 `common/http_download.rs` 成对生成；两个头的兜底名统一助手；其余下载站点均走 `apply_download_headers`，无第二套兜底逻辑 |
| 掩码保留计数 | `mask_keep`、`keep_prefix + keep_suffix`、`saturating_add` | `mask_keep` 为共享字符掩码函数，已用饱和加法；`mask_phone` 固定 (3, 4) 或 (1, 1)、`mask_email` 仅切首字符，无同类无保护加法 |
| 日志清理日期减法 | `retention_days`、`Duration::days`、`checked_sub_signed`、`parse_log_file_date` | 按日轮转日志清理仅 `common/log_file.rs` 一处；保留期转日期改用 `checked_sub_signed` 并回落到 `NaiveDate::MIN`；文件名日期解析已拒绝不存在的日历日期 |

## 7. 已知边界

- `useRemoteOptions.search` 取消 pending 防抖时会让被合并的旧 `searchDebounced` 调用立即 resolve；该行为只表示旧关键字已被新请求取代，不等待新请求完成。
- favicon 无初始 link 时恢复写入 `/favicon.ico`（站点默认约定路径），不会重建原 link 节点；若站点部署在子路径且依赖相对图标路径，仍以 `/favicon.ico` 绝对根路径为准。
- 移动卡片跨列单元格统一不设置 `data-label`，展开行内容直接按卡片区展示，不再显示列名；`colSpan` 非正数按 1 归一。
- `handleForceLogout` 单飞覆盖从提示到 500ms 跳转发起完成的区间；若 `logOut()` 永不返回则闸保持占用，行为与 `sessionExpiry` 的登出等待一致。
- 下载兜底名统一只接受清洗后非空 ASCII 名称，否则退化为 `download`；空基名由后续兜底逻辑给出最终名，不再生成 `.xlsx` 等隐藏文件。
- `mask_keep` 保留位数之和溢出时按整串覆盖处理返回 `***`；`cleanup_expired_log_files` 日期减法越界时等价全部保留，不删除历史日志。
- 按约定本轮不跑全量测试套件，后端仅跑 3 组定向 lib 测试过滤；前端跑变化面与影响面 9 个测试文件。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`d6dc8bc570688f1a554cbd8fc3edcdc26e617098` `fix(frontend,b519): cancel stale debounce, restore favicon, align table labels and gate force logout`（8 文件，+209/−40，树 `2ab6332f44cb85ff5f7d572449d1b538c3d45b39`）。
- 后端提交：`0f45b81a63799a192f262e647aaac39c5bcb533a` `fix(backend,b519): stabilize download fallback names, mask overflow and huge log retention`（3 文件，+90/−16，树 `fd64080dbbb06da463f6ede21f6b81f2e7a79049`）。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `5ebc797ad4bac7b23f85de55c8da49374ecdb2c8`（树 `2ab6332f44cb85ff5f7d572449d1b538c3d45b39` 与最终提交 `d6dc8bc` 逐字节相同）；已造归档 wrapper `e51789aab91a4296b36508d9909962828800fa2c`（父提交为旧 wrapper `ec65cf344c32e504eea1cb03757086e9242f6b8b` 与本备份）接入 `refs/archive/lint-staged-backups`，baseline `archived` 与 `dispositions` 登记后执行 `--update-baseline`，输出归档覆盖 **342 枚**、`dispositions` **408**。后端提交未触发 lint-staged 备份，后端无新增悬挂。
- 文档门禁：`python scripts\run-gates.py --only doc` **7 把全 PASS**（docgate 52.3s、dupdoc 0.7s、docdeltasynth 7.4s、docdelta 0.6s、metricsdoc 0.6s、docnumsynth 1.7s、docnum 0.3s，共 63s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段后复跑仍全绿。
- 根仓文档首次提交：`a01b06be226d3492541f437070ddeb5d90489fe0` `docs(b519): record debounce, favicon, table label, force logout and download/log boundary batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `d6dc8bc` + 后端子模块指针 `0f45b81`，5 文件 +185/−4，树 `3690e34948be34ebff6d85134f3d230864fb19f2`）；本段实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **25/2709** 个扫描文件（AST 缓存 0/58，58 枚未缓存文件全部重提取），重建 **44801 nodes / 94193 edges / 1646 communities**（b518 为 44772 / 94114 / 1666）；436 个已保存标签，267 个社区按 hub 重命名；warning 为 2 个 `.sql` 缺 `tree_sitter_sql` 及 55 个无受支持扩展名文件跳过；`graphify-out/graph.json` **49,830,805 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：`python scripts\dangling_audit.py` 输出根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**；归档引用逐枚覆盖 **342 枚**；无新增不可达提交，审计绿灯。

## 9. 文件清单

- 修改：`stepby-vue/src/composables/useRemoteOptions.ts`
- 修改：`stepby-vue/src/composables/useRemoteOptions.test.ts`
- 修改：`stepby-vue/src/composables/useFaviconBadge.ts`
- 修改：`stepby-vue/src/composables/useFaviconBadge.test.ts`
- 修改：`stepby-vue/src/composables/useMobileTableCards.ts`
- 修改：`stepby-vue/src/composables/useMobileTableCards.test.ts`
- 修改：`stepby-vue/src/utils/wsSessionEvents.ts`
- 新增：`stepby-vue/src/utils/wsSessionEvents.test.ts`
- 修改：`stepby-axum/src/common/http_download.rs`
- 修改：`stepby-axum/src/common/log_file.rs`
- 修改：`stepby-axum/src/utils/masking.rs`
- 新增：`docs/optimization/quality-batch-519-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`