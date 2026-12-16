# 质量批次 b546 — 异步响应作废复核、Accept-Language 边界与容量展示单一实现

- 日期：2026-12-16
- 起点：根 `a177e780ba966ecd7aa2fe6c96c5e72323e8e838` / 后端 `8e54bd07e6e4f5b5aa60d1ead6fadc903fc58618` / 前端 `e543bbed8aaa8be248514de0f783ae0731bec5e6`（三仓 clean，b545 终态）
- 性质：快捷命令轮询与报表图表重绘在跨 `await` 后缺少作废复核，切页/卸载后迟到响应仍可能落终态通知或用旧 option 覆盖新图；`Accept-Language` 语言前缀回退未按子标签边界匹配且非有限 q 值破坏排序；文件与日志列表仍各留一份止于 TB 的本地容量格式化副本，与 b540 已扩展至 EB 的共享实现漂移。P2 可靠性/正确性/UX

## 1. 扫描取证

本轮继续扫描后端请求协商/展示工具与前端异步任务、图表渲染链路，并复核既有统一实现：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-vue/src/composables/useCommandRun.ts::runAndWatchInner` | `await getRun(...)` 与 `catch` 分支后未复核 `guard.isCurrent(ticket)`；等待请求期间调用 `invalidate()`（切页/卸载/换上下文）后，迟到成功仍会 `onProgress` 并返回终态 outcome，迟到失败仍会落 `error` outcome，最终触发终态通知 | 确认真实缺陷（P2 正确性/UX） |
| `stepby-vue/src/views/report/components/ChartCard.vue::renderEcharts` | `await getChart(el)` 前构建 option，返回后未判重绘票号/容器归属；属性面板快速改字段或图型切换触发并发重绘时，先发旧 option 若晚于新重绘返回会覆盖新图；分支切走时还可能把已离开的容器记回 `lastChartEl` | 确认真实缺陷（P2 正确性/UX） |
| `stepby-axum/src/middleware/locale.rs::negotiate` | 前缀回退使用 `starts_with("zh")`/`starts_with("en")`，`zhx`、`enx` 等非中文/英文标签被误匹配；q 解析只 `unwrap_or(1.0)` 未过滤非有限值，`NaN` 进入排序比较器使 `partial_cmp` 退化为 Equal | 确认真实缺陷（P2 正确性） |
| `stepby-axum/src/handler/file_handler.rs::format_file_size`、`handler/monitor_log_handler.rs::format_file_size` | 两份本地实现单位表均止于 TB；b540 已把共享 `common/disk_space::human_bytes` 扩展到 PB/EB 且前端同步扩展，两个列表接口仍会在超过 1024 TB 时输出超大 TB 数值 | 确认真实缺陷（P2 一致性/UX） |
| `stepby-axum/src/common/http_download.rs`、`common/disk_space.rs` 其余调用 | 下载头统一实现与磁盘余量检查未见新缺口；`sys_backup_service.rs` 已走 `disk_space::human_bytes`，横向仅两个 handler 留有副本 | 收口到共享实现 |
| 前端 `useCommandRun` 调用方 `RecordingCommandMenu` / `workbench` | 组件卸载均调用 `invalidate()`；方法契约写明作废后不得迟到结论写回，修复落在 composable 单一实现即可覆盖两个消费方 | 不复制修补，统一收口 |

## 2. 缺陷取证

- 命令轮询迟到终态：`invalidate()` 只作废 `guard` 并唤醒 `waitForNextPoll`；若此时正卡在 `await getRun(...)`，迟到响应恢复后直接清 `consecutiveErrors`、调 `onProgress`，并在 `status !== 'running'` 时返回 `outcome`；`runAndWatch` 外层看到 `started && outcome` 即 `notifyOutcome`。迟到的网络失败也进入 `catch`，连续错误或 403 同样返回 `outcome: 'error'`。结果就是用户离开页面/工作台后仍收到"执行完毕/执行出错"提示，和 b475 已确立的"作废 ≠ 任务失败"语义矛盾。
- 图表旧重绘覆盖：`renderEcharts` 在 `await getChart(el)` 前已按当时 `props.chart` 与 `rows` 构造 `option`；第二次改字段触发的重绘可能先拿到容器并调用 `setOption`，随后第一次等待返回再把旧 option 写入同一实例。`getChart` 在容器尺寸未就绪时本就带等待逻辑，这条竞态有真实触发窗口；此外当前代码在 await 后把 `lastChartEl = chartRef.value`，若期间切到 table/stat 分支，`chartRef.value` 已是 `undefined`，旧实例与容器关系被记错。
- 语言标签误匹配：RFC 4647 基本过滤只允许语言范围整标签相等或紧跟 `-`；旧实现 `starts_with("en")` 使不支持的 `enx` 被当成英文（返回 `en-US` 而非默认 `zh-CN`），`starts_with("zh")` 使 `zhx, en-US` 被提前截成 `zh-CN`。同时 Rust `f32` 解析接受 `NaN`/`inf`，旧注释假设 parse 会拒绝 NaN；`NaN` 参与 `sort_by` 的 `partial_cmp` 返回 `None` 被折成 Equal，导致同一请求头的候选排序不稳定。
- 容量展示漂移：两个 handler 的本地函数用 `B/KB/MB/GB/TB` 且固定两位小数；对 1 PB 输入循环到 TB 上限后输出 `1024.00 TB`，而共享 `human_bytes` 输出 `1.0 PB`、前端 `formatFileSize` 输出 `1 PB`，同仓库错误文案/备份文案与列表字段口径不一致，且 `monitor_log_handler` 还保留一份完全重复的私有格式化函数。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 在 `invalidate()` 中取消 axios 请求 | 给 `getRun` 传 AbortSignal 并统一销毁请求 | 不采用：`getRun` 签名与 axios 封装不接收 signal，扩接口面大；且请求本身成功与否仍需作废语义兜底，单靠 abort 不能覆盖已返回排队中的微任务 |
| B. `getRun` 返回后与 `catch` 内复核 `guard.isCurrent`（采用） | 成功/异常两条恢复路径都在写进度、累计错误或产出 outcome 前判票；作废后返回 `{ started: true }` 无 outcome | **采用**：与同函数其它 `await` 后判票一致，覆盖成功、迟到失败与 403 分支，不改变未作废链路 |
| C. 只在 `runAndWatch` 外层判票后再通知 | 外层检查返回结果是否仍属当前票 | 不采用：迟到响应仍会调用 `onProgress` 写调用方状态、仍会累计错误并继续下一轮，作废后副作用未止住 |
| D. 仅给 `ChartCard` 的 watcher 加防抖 | 用 debounce 合并字段改动 | 不采用：不解决 `getChart` 异步等待导致的乱序，也挡不住 load 与展示 watcher 并发；且防抖会改变现有「改字段立即重画」体验 |
| E. 新增 `renderGuard` 并在 await 后复核票号与容器（采用） | `renderEcharts` 开头 `begin()`，`getChart(el)` 返回后要求票当前且 `chartRef.value === el` 才 `setOption`/记 `lastChartEl`；卸载时同时 invalidate renderGuard 并 dispose | **采用**：沿用全仓唯一 `createLatestGuard` 实现，锁定旧 option 与分支切换两类竞态 |
| F. locale 仅把 `starts_with` 改为 `starts_with("en-")` | 丢掉单标签 `en`/`zh` 匹配 | 不采用：`Accept-Language: en` 与 `zh` 是合法主流输入，必须同时接受整标签相等 |
| G. 子标签边界 + 非有限 q 过滤（采用） | `tag == "zh" \|\| tag.starts_with("zh-")`（en 同）并 `.filter(\|q\| q.is_finite())` 后再 clamp，畸形/非有限 q 统一回退 1.0 | **采用**：符合既有"畸形 q 回退 1.0"契约，修复误命中与排序不确定性，新增对照单测 |
| H. 两个 handler 各自把单位表补齐到 EB | 复制两份扩展到 7 档的本地函数 | 不采用：继续保留副本，仍会与共享实现/前端再次漂移 |
| I. 文件/日志列表统一调用 `common::disk_space::human_bytes`（采用） | 删除两份私有 `format_file_size`，列表 `fileSizeStr` 直接调用共享函数，并更新共享函数文档说明其为错误文案与列表共用单一实现 | **采用**：一套单位表覆盖 B..EB，与 b540 容量口径及备份文案一致 |

## 4. 落地

### F1 后端语言协商边界与容量展示单一实现（`middleware/locale.rs`、`common/disk_space.rs`、`handler/file_handler.rs`、`handler/monitor_log_handler.rs`）

- `middleware/locale.rs::negotiate`：语言前缀回退改为 `tag == "zh" || tag.starts_with("zh-")` 与 `tag == "en" || tag.starts_with("en-")`，保留大小写归一与 q 降序/精确匹配优先；q 解析链在 clamp 前增加 `.filter(|q| q.is_finite())`，`NaN`/`Infinity` 按畸形 q 回退 1.0，`q=0` 语义与越界 clamp 不变。更新解析注释，新增 `test_negotiate_prefix_requires_subtag_boundary` 与 NaN q 回归断言，更新 `test_negotiate_malformed_q_defaults_to_1`。
- `common/disk_space.rs`：`human_bytes` 文档说明扩展为错误文案与文件/日志列表共享单一实现，单位表保持 b540 的 `B..EB` 七档。
- `handler/file_handler.rs` 与 `handler/monitor_log_handler.rs`：删除各自私有 `format_file_size`，改导入并调用 `crate::common::disk_space::human_bytes` 填入 `file_size_str`；文件列表与日志列表的大容量展示随之统一到 PB/EB 口径。

### F2 前端异步作废与图表重绘竞态复核（`composables/useCommandRun.ts`、`views/report/components/ChartCard.vue`）

- `useCommandRun.ts::runAndWatchInner`：`await getRun(...)` 之后、写 `consecutiveErrors`/`onProgress`/终态 outcome 之前复核 `guard.isCurrent(ticket)`；`catch` 内 403/连续失败处理前同样复核，作废后统一 `return { started: true }`（无 outcome），迟到成功与迟到失败都不再触发 `notifyOutcome`。新增 2 条单测覆盖在途 getRun 期间 `invalidate()` 的迟到成功与迟到失败。
- `ChartCard.vue`：新增与刷新 `guard` 分离的 `renderGuard`；`renderEcharts` 先取重绘票并捕获 `const el = chartRef.value`，`await getChart(el)` 返回后要求票仍为当前且 `chartRef.value === el` 才写 `lastChartEl` 与 `setOption`；`onBeforeUnmount` 改为 invalidate `renderGuard` 后再 `dispose()`。新增图表卡单测：第一次重绘的 `getChart` 挂起、第二次改字段先落图后，再放行第一次响应，断言旧 option 不得覆盖新图。
- 测试桩 `chartCardFailure.test.ts` 将 `getChart`/`dispose` 提升为可控 hoisted mock，并在每例前重置默认实现，避免 once 队列跨用例污染。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端模块单测 `middleware::locale::tests` | 18 passed，0 failed（含新增边界与 NaN 用例） |
| 后端模块单测 `common::disk_space::tests` | 9 passed，0 failed（B..EB 断言含 PB/EB） |
| 后端模块单测 `handler::monitor_log_handler::tests` | 3 passed，0 failed；`handler::file_handler` 无匹配单测（0 tests），两处均改为编译期直连共享 `human_bytes` |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端 `cargo clippy --all-targets -- -D warnings` | PASS（EXIT=0，零 warning） |
| 前端变化面测试 `src/composables/useCommandRun.test.ts`、`src/views/report/components/chartCardFailure.test.ts`、`src/composables/latestRequest.guard.test.ts` | 3 文件 38 passed，0 failed（16 + 11 + 11；含新增 3 条回归） |
| 前端 `npm run typecheck`、`npm run lint`、改动文件 `prettier --check` | 全部 EXIT=0 |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 后端语言标签前缀匹配 | `starts_with("zh")`、`starts_with("en")`、`to_lowercase().starts_with` 全仓检索 | 生产代码仅 `middleware/locale.rs` 两处误义前缀，均补子标签边界；`common/i18n.rs` 对受控 locale 常量值 `starts_with("zh")` 仅用于 `is_zh()` 内部判断，输入面已归一且不在协商缺陷族内；`global_search_service` 是标题前缀排序，属于业务语义 |
| 后端容量格式化副本地毯检索 | `format_file_size`、`human_bytes`、`UNITS.*TB` 全仓检索 | 仅 `file_handler.rs` 与 `monitor_log_handler.rs` 两份私有实现，均已删除并改为调用 `disk_space::human_bytes`；`sys_backup_service.rs` 早已走同一共享实现，仓库现无 TB 封顶副本 |
| 前端作废后 `await getRun` 恢复路径 | `useCommandRun.ts`、`invalidate()`、`createLatestGuard` 及 `latestRequest.guard.test.ts` 检索 | `runAndWatchInner` 的 `store.execute` 后已有判票，本次补齐 `getRun` 成功/异常与 `catch` 403 分支；其它 `createLatestGuard` 站点由既有静态守卫持续扫描，真实树 0 违规 |
| 前端 ECharts 异步重绘 | `useChart.ts`、`getChart(`、`setOption(` 检索 | `useEchartsWidget.render` 等待后读取当前 `lastData` 且已判 `disposed`；`ChartCard.renderEcharts` 是唯一在 await 前捕获 option 且可并发调用的站点，本次补 `renderGuard` + 容器归属复核；`onBeforeUnmount` 同步作废 |
| 组件卸载清理同类 | `ChartCard.vue`、`useCommandRun.ts` 调用方卸载钩子 | 工作台与右键菜单卸载均调用 `invalidate()`，修复后迟到响应零副作用；图表卡卸载同时作废重绘票并释放 useChart 实例 |

## 7. 已知边界

- `useCommandRun` 的 `getRun` axios 请求本身不取消；`invalidate()` 后若请求仍在网络层，`runningCommandIds` 会保留到该请求最终 settle 才释放，避免服务端真实在途任务被前端提前当成可重发（与在途互斥设计一致）。作废后的响应与异常均不再产生进度回调或终态通知。
- `ChartCard` 的 `renderGuard` 只裁定「是否允许把本次 option 写入实例」；`buildChartOption` 仍按调用开始时的 `props.chart` 与 `rows` 快照构建，最新数据到达时仍由对应 watcher/load 发起的新渲染覆盖，不改变既有取数守卫与展示字段分离策略。
- `Accept-Language` 仍只支持 `zh-CN`/`en-US` 两种结果，不支持通配符 `*` 的 RFC 加权回退；非有限 q 按既有机型回退 1.0，而非拒绝整条语言项，与现有 `q=abc` 契约一致。
- 列表容量展示精度从两份本地实现固定两位小数变为共享 `human_bytes` 一位小数（如 `1.5 KB`、`3.0 GB`），与备份错误文案统一；文件列表字段 `fileSizeStr` 的语义仍为人类可读字符串，数值字段 `size` 不变。
- 本轮按每十轮一次约定未跑全量测试；改动面无路由/权限/数据库迁移，影响面集中在前端两个 composable/组件与后端协商/列表展示函数。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `a177e780ba966ecd7aa2fe6c96c5e72323e8e838`、后端 `8e54bd07e6e4f5b5aa60d1ead6fadc903fc58618`、前端 `e543bbed8aaa8be248514de0f783ae0731bec5e6`。
- 代码提交已完成：
  - 后端 `5cf90a4f0d8674ccf9b08472624b609238af1bf6` `fix(backend,b546): bound Accept-Language prefixes and share human_bytes`（4 文件 +26/−47，树 `44e05eea9b59a1d59d963192304f3b7cc3fb0697`）。
  - 前端 `3225e0851276e570a9e9dc8986cd775787c0375b` `fix(frontend,b546): discard stale command and chart results after invalidate`（4 文件 +101/−11，树 `8372cbe97801089f808629a00a9eb66450ab75ef`）。
- 前端 pre-commit 备份合并：lint-staged 留下备份 `6b3dcecad5ad92bdd747a1159dc01bcd3ba567b9`（WIP on main: e543bbed），两父为提交前 HEAD `e543bbed8aaa8be248514de0f783ae0731bec5e6` 与 index `53af9253871a7cf004739e0b29e2788e7d969833`；其树 `8372cbe97801089f808629a00a9eb66450ab75ef` 与提交后前端 HEAD 树逐字符相同，`git diff --name-only 6b3dcec 3225e085` 输出为空（0 文件），备份未携带任何未提交内容。已以旧归档 tip `d4c316f4f9c361d5e2b8042a9b50edc320b4a263` 与备份为父生成归档包装 `4b6a75f4c2181cc14232cb7d12b5d4951395f3a3`（树=HEAD 树），前移前端 `refs/archive/lint-staged-backups`，`merge-base --is-ancestor` 核对旧 tip 与备份均可达；在 `docs/optimization/dangling-audit-baseline.json` 写入 dispositions 并运行 `python scripts\dangling_audit.py --update-baseline`（EXIT=0），archived 段从 359 枚更新为 360 枚。
- 悬挂提交审计：首次只读审计 42 枚（根 11 / 后端 5 / 前端 26）EXIT=0；前端备份归档与基线更新后复跑 `python scripts\dangling_audit.py` 为 42 枚（根 11 / 后端 5 / 前端 26），EXIT=0，无新增不可达提交，归档引用逐枚覆盖 archived 段登记的 360 枚提交。
- graphify 已执行 `graphify update . *> _b546_graphify.log`（EXIT=0）：增量重提取 21/2738 个扫描文件，重建 45515 nodes / 94926 edges / 1765 communities（b545 为 45498 / 94887 / 1698）；保留 412 saved labels，284 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b546_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，214s）**；docgate 201.3s、dupdoc 0.8s、docdeltasynth 8.9s、docdelta 0.6s、metricsdoc 0.6s、docnumsynth 1.6s、docnum 0.2s 全部通过；11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。
- 根仓首提交 `e51e47f0b53b43c21969218b7189ff66b6942a9d` `fix(b546): guard async race results, locale boundary and shared size units`（5 文件 +134/−4，树 `a3518bbcde388a17404aee220da519a5247a0b12`），含本台账、`CHANGELOG.md`、悬挂审计基线更新与后端子模块/前端子模块指针。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b546_docgate2.log` 确认 **7 PASS / 0 FAIL / 0 UNRUN**；11 项手工守卫（同首次清单）在收尾差异上复跑全部 EXIT=0；收尾文档提交后核对三仓 clean 且根仓 `git ls-tree HEAD stepby-axum stepby-vue` 与子仓 HEAD 一致。

## 9. 文件清单

- 修改：`stepby-axum/src/middleware/locale.rs`
- 修改：`stepby-axum/src/common/disk_space.rs`
- 修改：`stepby-axum/src/handler/file_handler.rs`
- 修改：`stepby-axum/src/handler/monitor_log_handler.rs`
- 修改：`stepby-vue/src/composables/useCommandRun.ts`
- 修改：`stepby-vue/src/composables/useCommandRun.test.ts`
- 修改：`stepby-vue/src/views/report/components/ChartCard.vue`
- 修改：`stepby-vue/src/views/report/components/chartCardFailure.test.ts`
- 新增：`docs/optimization/quality-batch-546-2026-12-16.md`
- 修改：`CHANGELOG.md`