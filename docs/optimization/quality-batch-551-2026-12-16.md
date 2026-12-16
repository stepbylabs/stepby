# 质量批次 b551 — xlsx 导入流式限额与解压预检、多上传根清扫、前端作用域销毁后迟到任务

- 日期：2026-12-16
- 起点：根 `f2ff24beb6694bf08a8b9cedc5de3a4ced890a43` / 后端 `c1cf2ad33d48d88037b98f302591b87223c53ab2` / 前端 `2aff2546c4ca564a9563957b2c59726d063b925a`（三仓 clean，b550 终态）
- 性质：后端 xlsx 导入的行数硬顶在整表物化之后才生效且压缩包解压体量无预检；上传配置中 `common_dir` 与 `avatar_dir` 不同父目录时，分片暂存跟随头像根、`.tmp` 清扫漏掉通用文件树；前端两个组合式在作用域销毁后仍可被迟到回调重新起闸/起防抖或在飞响应失权不彻底。P2 可靠性/安全/UX

## 1. 扫描取证

本轮继续扫描后端 `common`/`scheduler`/`handler` 与前端 `composables`/`utils` 的共享能力，并沿 Excel 导入链路、上传文件落盘与清扫链路、组合式生命周期复核：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/common/excel.rs` | `read_xlsx_rows_limited` 先调用 `worksheet_range` 把首工作表整表物化为矩形 `Range`，再逐行 `take` 判断 `max_rows`；`Xlsx::new` 在流式读取前还会解压共享字符串等条目，上传层 5 MiB 只限制压缩包体积，Zip bomb 可在解析阶段展开到远超预期 | 确认真实缺陷（P2 可靠性/安全：限额在代价发生后才生效、解压放大无上限） |
| `stepby-axum/src/common/excel.rs` | 同一函数按 `max_col - min_col + 1` 铺平列跨度；单个位于远列的稀疏单元格可把矩形宽度拉到 16384 列，即使 `max_rows` 很小也会先分配巨量单元格 | 确认真实缺陷（P2 可靠性：稀疏列跨度放大） |
| `stepby-axum/src/common/upload.rs` | b550 的 `configured_upload_root` 只取 `avatar_dir` 父目录；`common_dir` 与 `avatar_dir` 分属不同父目录/盘符时，分片暂存区跟随头像根而不是分片合并最终落点 `common_dir`，`resolve_upload_root_async` 也只返回单根 | 确认真实缺陷（P2 可靠性：配置多目录时暂存与清扫地不匹配） |
| `stepby-axum/src/scheduler/mod.rs` | `.tmp` 清扫只对单一上传根调用一次 `sweep_stale_tmp_files`；两配置目录父目录不同时，另一棵树里的超龄 `.tmp` 孤儿永远不会被清理；且 `TmpSweep` 无多根合并口径，任一根不可读可能被掩盖 | 确认真实缺陷（P2 可靠性） |
| `stepby-vue/src/composables/useRetryAfterLock.ts` | `onScopeDispose` 清掉已有 timer 并置 `deadlineMs=0`，但没有 disposed 标志；销毁后迟到的失败回调调用 `startSeconds` 仍会写入 `remaining` 并新建 `setInterval`，该 timer 之后无人清理 | 确认真实缺陷（P2 生命周期/可靠性） |
| `stepby-vue/src/composables/useRemoteOptions.ts` | `onScopeDispose` 只调用 `cancelPendingDebounce`，没有让 `createLatestGuard` 失效：销毁后在飞响应仍可写 `options`/`loading`/`total`/`truncated`；迟到的 `search`/`searchDebounced` 调用还会在卸载后发请求或建防抖 timer | 确认真实缺陷（P2 生命周期/可靠性） |
| 已核查未定案的相邻候选 | 后端 `common/upload_chunk.rs` 清理计数与 `TmpSweep` 既有语义、`common/upload_scan.rs`、`common/excel.rs` 导出路径与 `import_cell_to_string` 既有单测；前端 `composables/useAliveGuard.ts`、`useSessionTimeout.ts`、`useUploadAbort.ts`、`useVisiblePolling.ts`、`useAutoRefresh.ts`、`useFaviconBadge.ts`、`utils/crossTab.ts`、`utils/apiCache.ts`、`utils/errorHub.ts`、`utils/progress.ts`、`utils/paging.ts`、`utils/deptTree.ts`、`utils/recyclePolicy.ts`、`utils/queryUrl.ts`、`utils/menuQuery.ts`、`utils/formValidate.ts`、`utils/csv.ts`、`utils/emailRecipients.ts`、`utils/backupExport.ts`、`utils/reportBoard.ts` | 既有实现或专门单测已覆盖；`useAliveGuard` 已集中处理 onScopeDispose，未发现新的同族缺陷 |

## 2. 缺陷取证

- xlsx 限额后置与解压放大：`read_xlsx_rows_limited(bytes, max_rows)` 对 `worksheet_range(&sheet_name)` 的结果调用 `range.rows()` 循环，直到 `out.len() >= max_rows` 才返回 400。构造只在第 0 行与第 500000 行各有一个单元格的合法 xlsx，上传文件本体很小，但 `Range::from_sparse` 会先分配 500001 个单元格的矩形再被行数上限拒绝；共享字符串或工作表 XML 经 Zip bomb 放大时，`Xlsx::new` 阶段更在流式限额之前完成解压。列方向同理：第 0 列与第 300 列的稀疏单元格会被原实现物化成 301 列，无列跨度上限。
- 多上传根漏扫：`configured_upload_root` 固定使用 `avatar_dir.parent()`；当 `common_dir="/data/stepby/common/file"`、`avatar_dir="/mnt/stepby/avatar"` 时，分片暂存与分片清理落在 `/mnt/stepby` 而分片合并后的通用对象落 `/data/stepby`；scheduler 只扫描头像根，`common` 树中的 `.tmp` 孤儿永不清理，且 `resolve_upload_roots` 概念缺失。即便不启用分片，分片区与最终对象目录跨父目录也会导致配置语义不一致。
- 组合式销毁后迟到任务：`useRetryAfterLock` 的异步请求失败回调如果晚于组件卸载，会重新 `setInterval(syncRemaining, 1000)`，但 `onScopeDispose` 已执行，该 interval 永不清理；`useRemoteOptions` 销毁后旧 `search` 返回时 `guard.isCurrent(ticket)` 仍为 true，继续回填候选与 loading 状态；销毁后再次调用 `search` / `searchDebounced` 会发起实际请求或在 300ms 后发请求，关闭弹窗的清理承诺不成立。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅把 `max_rows` 判断移到 `worksheet_range` 之前不可行 | calamine `worksheet_range` 没有行数上限参数 | 不采用：无法阻止整表物化 |
| B. 仅增加 `bytes.len()` 或压缩包声明大小检查 | 读取中央目录的 uncompressed size 字段 | 不采用：声明可伪造，且仍没有流式逐格早停 |
| C. 压缩包预检 + 流式单元格读取 + 行/列跨度早停（采用） | 交给 calamine 前逐条目实际读取并累计解压字节（条目数 512、单条目与总量 32 MiB）；改用 `worksheet_cells_reader` + `next_cell()` 流式逐格读取，一旦行或列跨度越界立即 400；结束后按旧 `Range` 包围盒语义补空，保持调用方矩阵形状一致 | **采用**：预检封顶 `Xlsx::new` 阶段放大，流式限额在物化前生效；旧导出/回读形状与既有单测保持兼容 |
| D. 上传清扫继续只扫头像根，另起一个独立清扫任务只扫 common | 两处分别调用 `sweep_stale_tmp_files`，各自记录日志 | 不采用：日志分散、告警口径不一，且分片根仍跟头像根走，不能保证合并落点与暂存同根 |
| E. 按配置派生多个根，主根取 `common_dir` 父目录并去重（采用） | 新增 `configured_upload_roots`、`resolve_upload_roots`、`resolve_upload_roots_async`；分片/主清扫用首根（common 优先），`.tmp` 清扫遍历全部根并用 `TmpSweep::combine` 汇总，根状态取最坏档 | **采用**：配置同父目录（默认部署）去重成一个根，行为不变；分属不同父目录时合并落点与暂存同根，所有树都被清扫且不可读根不被掩盖 |
| F. 在组合式里只清已有 timer/取消防抖，不加 disposed 标志 | 依赖 `onScopeDispose` 已执行 | 不采用：销毁后迟到的异步回调仍能重新创建 timer/请求，必须拒绝销毁后的新调度 |
| G. 增加 disposed 标志 + 销毁时让在飞守卫失效（采用） | 两组合式在 `onScopeDispose` 设 `disposed=true`；`useRetryAfterLock.startSeconds` 直接返回 false；`useRemoteOptions` 同步 `guard.invalidate()`，`search`/`searchDebounced` 在 disposed 后直接返回已解决 Promise | **采用**：挡住迟到写入与新调度，兼容现有调用方契约（返回 Promise、布尔） |

## 4. 落地

### F1 后端 xlsx 导入流式限额与解压预检（`src/common/excel.rs`、`locales/zh-CN.yml`、`locales/en-US.yml`）

- `common/excel.rs` 新增 `MAX_IMPORT_COLUMNS = 256` 与三档预检常量（条目 512、单条目 32 MiB、总解压 32 MiB）；`preflight_xlsx_archive_with_limits` 用 `zip::ZipArchive` 逐条目实际读取并累计解压后字节数，不信任中央目录声明，超限返回 400 `error.excel.content_too_large`，非法 zip 归一到既有 `error.excel.import_parse_failed`。
- `read_xlsx_rows_limited` 删除 `worksheet_range`，改用 `workbook.worksheet_cells_reader(&sheet_name)` + `reader.next_cell()` 流式读取非 `Empty` 单元格；一旦行跨度超过 `max_rows` 返回既有 `error.excel.too_many_rows`，列跨度超过 `MAX_IMPORT_COLUMNS` 返回新增 `error.excel.too_many_columns`，不再先铺平矩形。读取结束后按旧 `Range` 的包围盒（最小行/列到最大行/列）补空并放回单元格，保持 `parse_import_rows` 及既有导出回读测试的矩阵形状。
- 双语 locale 新增 `excel.content_too_large` 与 `excel.too_many_columns` 文案；预检预算测试与稀疏行/列回归测试、包围盒补空测试、生产接线静态守卫一并加入。
- `common/mod.rs` 同步导出 `resolve_upload_roots` 与 `resolve_upload_roots_async`。

### F2 后端多上传根解析与清扫合并（`src/common/upload.rs`、`src/common/upload_chunk.rs`、`src/scheduler/mod.rs`）

- `configured_root_for_dir` 抽出单目录父目录派生规则；`configured_upload_roots` 按 `common_dir` 在前、`avatar_dir` 在后收集并去重。`resolve_upload_root` / `resolve_upload_root_async` 主根改由 `common_dir` 派生（分片合并落点），新增同步/异步多根解析函数。
- `upload_chunk.rs` 新增 `TmpSweep::combine`：逐项汇总 removed/remove_failed/mtime_unknown/unreadable_dirs/entry_errors，根状态按 Unreadable 优先于 Listed 优先于 Absent，确保任一子树不可读都会触发 attention。
- `scheduler/mod.rs` 改调 `resolve_upload_roots_async(&config.upload)`：分片目录清扫使用主根，`.tmp` 清扫遍历所有根并 `TmpSweep::combine` 汇总；两配置同父时根集合去重，保持原行为与日志字段口径。
- 新增多根解析/去重单测、`TmpSweep::combine` 计数与最坏根状态单测；静态守卫改为校验 scheduler 使用多根解析与合并，handler 四处仍统一调用主根异步解析。

### F3 前端作用域销毁后拒绝迟到任务（`src/composables/useRetryAfterLock.ts`、`src/composables/useRemoteOptions.ts`）

- `useRetryAfterLock` 增加 `disposed` 标志：`onScopeDispose` 置真、清 timer 与 deadline；`startSeconds` 首行在 disposed 时返回 false，阻断迟到失败回调重建 interval 或改 ref。
- `useRemoteOptions` 增加 `disposed` 标志：`onScopeDispose` 置真、`guard.invalidate()` 并使在飞响应失去写权、取消 pending 防抖；`search` 与 `searchDebounced` 在 disposed 后直接返回已解决 Promise，不再发请求或建 300ms 防抖 timer。
- 测试：`useRetryAfterLock.test.ts` 新增作用域销毁后 `startSeconds`/`startFrom` 返回 false、timer 计数为 0；`useRemoteOptions.test.ts` 新增销毁后在飞响应不回填状态、迟到 `search`/`retry`/`searchDebounced` 不再发请求且 timer 计数为 0。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test 'common::upload::' --lib` | 35 passed，0 failed，3283 filtered out |
| 后端 `cargo test 'common::upload_chunk::' --lib` | 37 passed，0 failed，3281 filtered out（含新增 combine 单测） |
| 后端 `cargo test 'common::excel::' --lib` | 31 passed，0 failed，3287 filtered out（含新增预检、稀疏行/列与流式接线测试） |
| 后端 `cargo test 'scheduler::' --lib` | 53 passed，0 failed，3265 filtered out |
| 后端 `cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings` | 均 EXIT=0，零 warning |
| 前端变化面 2 个测试文件（`useRetryAfterLock.test.ts`、`useRemoteOptions.test.ts`） | 32 passed，0 failed（16 + 16） |
| 前端 `npm run typecheck`、`npm run lint`、改动 4 文件 `prettier --check` | 均 EXIT=0，ESLint 零 warning，Prettier 全部符合 |
| 前端 pre-commit lint-staged | 提交 `ce3e82c` 时对 4 个暂存文件执行 `eslint --fix` 与 `prettier --write` 成功；钩子自动备份 `4d5a8ad` 已按树哈希尺归档 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 后端上传根解析与清扫 | 后端全仓检索 `configured_upload_root`、`configured_upload_roots`、`resolve_upload_root`、`resolve_upload_roots`、`sweep_stale_tmp_files`、`resolve_upload_dir(`、`resolve_upload_dir("uploads")` | handler 四处统一走主根异步解析；scheduler 使用多根异步解析并合并 `.tmp` 清扫；其它 `resolve_upload_dir(&dir)` 调用（`storage/local.rs`、`health_probes.rs`、`initialize/tenant.rs`）仍传配置目录并共享候选顺序；无其它硬编码 `"uploads"` 或手写父目录推导 |
| 后端 xlsx 读取路径 | 后端全仓检索 `worksheet_range(`、`worksheet_cells_reader`、`read_xlsx_rows`、`read_xlsx_rows_limited`、`read_xlsx_rows_limited(`、`MAX_IMPORT_ROWS` | 生产代码仅 `common/excel.rs::read_xlsx_rows_limited` 一处读取，已改流式 + 预检；唯一 `worksheet_range` 命中在测试内对照文本单元格类型；`sys_user_handler` 与 `sys_user_service` 经 `read_xlsx_rows_limited` 统一受限额覆盖 |
| 前端组合式作用域销毁 | 前端 `composables` 检索 `onScopeDispose(`、`useAliveGuard`、`guard.invalidate()`、`setInterval`、`setTimeout` | 仅 4 个 composable 直接调用 `onScopeDispose`：`useAliveGuard`（集中 alive 判定）、`useRemoteOptions` 与 `useRetryAfterLock`（本轮修复），其余生命周期敏感组合式（`useSessionTimeout`、`useUploadAbort`、`useVisiblePolling`、`useAutoRefresh`、`useCommandRun`、`useChart`）已有销毁/作废守卫，未发现同族漏洞 |
| 稀疏跨度与资源上限 | 后端检索 `from_sparse`、`MAX_IMPORT_`、`ZipArchive::new`、`max_rows` | 导入读取已封顶行/列跨度与解压体量；导出路径走 `rust_xlsxwriter` 写流不受该漏洞影响；`backup` 等其它 zip 处理另有各自预算 |

## 7. 已知边界

- xlsx 解压预检上限为 32 MiB（单条目与总量同限）、条目数 512：极端合法的超大工作表（10k 行且单元格文本极长）可能触达 32 MiB 上限并收到 400 `content_too_large`，需精简后重试；此上限用于换取可预测的内存与 CPU 边界。
- 导入列跨度上限 256 列（模板 7 列）；超过 256 列（含稀疏空洞）的 xlsx 返回 400 `too_many_columns`，不再按 Excel 最大 16384 列铺平。
- 上传根清扫按配置父目录去重后遍历；分片暂存区与 `__chunks` 清扫落在 `common_dir` 派生的主根下，`avatar_dir` 若与 `common_dir` 不同父目录仍会由 `.tmp` 清扫覆盖，但不会在其下创建分片目录。
- 本轮按既定节流约定只跑变化面/影响面测试，未跑全量测试；改动无数据库迁移、路由变更或新增依赖（`zip`、`calamine` 均为既有依赖）。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `f2ff24beb6694bf08a8b9cedc5de3a4ced890a43`、后端 `c1cf2ad33d48d88037b98f302591b87223c53ab2`、前端 `2aff2546c4ca564a9563957b2c59726d063b925a`。
- 后台与前端代码提交已完成：
  - 后端 `fc430503d5297e41a3eb7946ae64fd6755268eaa` `fix(backend,b551): stream xlsx import limits and sweep all upload roots`（7 文件 +435/−34，树 `a54a8b564b5af43f8734e6f4e97cfa52b008779c`）。
  - 前端 `ce3e82c5fe9ca9e19cf1daf590f628226e5bab34` `fix(frontend,b551): stop disposed composables from scheduling late work`（4 文件 +51/−1，树 `1fbd34c118971d081106acdb688e0e304c8d07d7`）。
- 根仓首提交 `824b8d51dfb34820acbaa248cd48773e70b621e3` `docs(b551): record xlsx import limits, upload root sweep and disposed composables fixes`（5 文件 +139/−4，树 `cd8c4a7fc21dc4fa5447669af4c5b6695cbdb6df`），含本台账、`CHANGELOG.md`、悬挂基线归档登记与两个子模块指针。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b551_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，183s）**；docgate 171.0s、dupdoc 1.1s、docdeltasynth 8.3s、docdelta 0.5s、metricsdoc 0.8s、docnumsynth 1.5s、docnum 0.2s 全部通过；11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）在首轮文档差异上全部 EXIT=0。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b551_docgate2.log` 确认 **7 PASS / 0 FAIL / 0 UNRUN（共 7，15s）**（docgate 3.9s、dupdoc 0.7s、docdeltasynth 7.8s、docdelta 0.4s、metricsdoc 0.5s、docnumsynth 1.4s、docnum 0.2s）；11 项手工守卫（同首次清单）在收尾差异上复跑全部 EXIT=0；收尾文档提交后核对三仓 clean 且根仓 `git ls-tree HEAD stepby-axum stepby-vue` 与子仓 HEAD 一致。
- 悬挂提交审计：提交后只读 `python scripts\dangling_audit.py` 发现前端新增 1 枚 lint-staged 备份 `4d5a8ad2efe1a2b2b7aaf205cce823919dadb535`；其 `^{tree}` 与 HEAD `ce3e82c^{tree}` 逐字符相同（`1fbd34c118971d081106acdb688e0e304c8d07d7`），`git diff --name-only 4d5a8ad ce3e82c` 为空 ⇒ 无独有内容缺失。已以旧归档 tip `6323d3f7146ad300724e51887aa55ec869a19cf1` 与本枚为父生成归档包装 `64add0090b8ddabe6e0a786b86d88350f8f23d57`（tree=HEAD^{tree}），`refs/archive/lint-staged-backups` 前移并逐枚核对可达；在基线 `dispositions` 登记逐枚证据并执行 `--update-baseline`，archived 段由 363 枚增至 364 枚，`dangling_audit.py` 恢复 43 枚（根 11 / 后端 6 / 前端 26）EXIT=0，无新增不可达提交。
- graphify 已执行 `graphify update . *> _b551_graphify.log`（EXIT=0）：增量重提取 24/2744 个扫描文件，重建 45665 nodes / 95271 edges / 1724 communities（b550 为 45626 / 95165 / 1676）；保留 405 saved labels，266 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。

## 9. 文件清单

- 修改：`stepby-axum/src/common/excel.rs`
- 修改：`stepby-axum/src/common/mod.rs`
- 修改：`stepby-axum/src/common/upload.rs`
- 修改：`stepby-axum/src/common/upload_chunk.rs`
- 修改：`stepby-axum/src/scheduler/mod.rs`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-vue/src/composables/useRemoteOptions.ts`
- 修改：`stepby-vue/src/composables/useRemoteOptions.test.ts`
- 修改：`stepby-vue/src/composables/useRetryAfterLock.ts`
- 修改：`stepby-vue/src/composables/useRetryAfterLock.test.ts`
- 新增：`docs/optimization/quality-batch-551-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（archived 363 → 364，新增备份 `4d5a8ad` 的逐枚证据；只读审计维持 43 枚）