# 质量批次 b557 — 报表统计天数窗口封顶、仪表盘布局与列宽偏好强转缺陷收敛

- 日期：2026-12-17
- 起点：根 `62153741c99dd6b7ee70e5bb13a52aece9e1623c` / 后端 `2bd680f8328127d547a929dba6371eb6c1d88e61` / 前端 `4c853f55cd8d9605c0fb4d02842a35fc51c638a7`（三仓 clean，b556 终态）
- 性质：用户可写的报表 config `days` 只有 `> 0` 下界、没有上界，超大值进入登录每日统计会按天回填桶，触发无界循环/分配，极端值令 `Duration::days` panic；仪表盘布局清洗与表格列宽偏好读取仍用 `Number(raw)`，把 `null`/空串/空白/布尔/数组静默转成 0/1 或被解析成合法宽度，覆盖卡片默认宽度或让脏存档进入列宽。P1 可用性/可靠性、P2 输入归一

## 1. 扫描取证

本轮从 b556 已收敛的布局强转与报表读取链继续向内核查，重点检查用户可写配置进入统计窗口的边界，以及 persisted 布局/偏好清洗中的剩余宽松 `Number()`：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/service/sys_report_service.rs::config_days` | 只做 `as_i64().filter(d > 0)`，无上界；`report.config` 经 `validate_report_config_json` 仅校验可解析 JSON，用户可在 `login_stats` 报表 config 写任意正 `days`。`snapshot_login` 把它直接传给 `SysLogininforService::daily_stats` | 确认真实缺陷（P1 可靠性：用户可写配置驱动无界统计窗口） |
| `stepby-axum/src/service/sys_logininfor_service.rs::daily_stats` 与 `repository/sys_logininfor.rs::daily_stats` | 服务层无归一；repository 先 `today - Duration::days(days - 1)`，再 `for i in 0..days` 逐个回填日期桶。`days = i64::MAX` 等极端值会令 chrono `Duration::days` panic（请求任务 panic / 500），大值则按天数分配整段结果与循环，拖垮请求线程与内存 | 确认真实缺陷（P1 可靠性/可用性：服务层缺少最后一道窗口防线） |
| `stepby-vue/src/views/dashboard/dashboardLayout.ts::clampSpan` | 先判档位再用 `Number(raw)`：`null`/`''`/`'   '` 得 0、`true` 得 1、负数也有限，随后 `SPAN_STEPS.find(s >= num)` 恒命中 8，覆盖调用方 `def.defaultSpan`（`loginTrend` 默认 16、`userTrend`/`recentOperLog` 默认 12 被脏 localStorage 错改成 8）；数组 `[12]` 也会被解析成 12 | 确认真实缺陷（P2 输入归一：与 b556 `canvasLayout.ts` 同类） |
| `stepby-vue/src/utils/tableColumnPersist.ts::sanitizeWidth` | `typeof raw === 'number' ? raw : Number(raw)` 会把数组 `[100]`、带 `valueOf` 的对象解析成合法宽度；布尔虽被 `MIN_WIDTH=40` 拦截，但来源类型判定仍过宽，手改/旧版本残留的 `userPrefs.tableColumnWidths` 可把非标量塞进列宽 | 确认真实缺陷（P2 输入归一：持久化偏好来源类型未收紧） |
| 相邻候选已核查 | `EditableCell.numberValue` 已限定 number/string 且 trim 非空；`TaskProgress.clampPercent` 与 `monitor/server.progressPercent` 已有有限数与区间钳制；`aiHistory.parseTenantFilter` 用 trim 后 `Number` 加 `Number.isSafeInteger`/非负校验；`queryUrl` 有往返无损闸门；`EditableCell` 与 `tableColumnPersist` 现有测试明确数字串合法语义 | 不扩大修改面；仅收敛上述确证缺陷 |

## 2. 缺陷取证

- 报表天数路径：`report.config = '{"days": 9223372036854775807}'` 通过 `validate_report_config_json`（合法 JSON），`config_days` 返回 `i64::MAX`；`snapshot_login` 调用 `daily_stats(i64::MAX, tenant)`，repository 计算 `Duration::days(i64::MAX - 1)` 触发 panic；即使不 panic 的大值（如 `days = 100000000`）也会进入 `for i in 0..days` 循环并构造同长度 `Vec`，单次请求即可耗尽内存/CPU。
- 仪表盘布局路径：localStorage 存 `[{ "id": "loginTrend", "span": null }]` 或 `span: true` / `span: -5` / `span: []` 时，旧 `clampSpan` 用 `Number(raw)` 得 `0/1/-5/0`，`find(s >= num)` 命中 `8`，用户看到登录趋势卡从默认 16 列被缩成 8 列；`userTrend`/`recentOperLog` 默认 12 同样被改成 8。
- 列宽偏好路径：`sanitizeColumnWidths({ colName: [100] })` 旧实现得到 `{ colName: 100 }`；`{ colName: { valueOf: () => 120 } }` 得到 `120`，非标量脏值被静默合法化进入表格 layout。
- 同类横向证据：`sys_oper_log_handler.rs` 的 `days` 已 `clamp(1, 365)`、`sys_frontend_error_handler.rs` 已 `clamp(1, 365)`、`sys_logininfor_handler.rs` 已 `clamp(1, 90)`、`report_board_service::parse_range_days` 仅允许 `7d`/`30d`、`dashboard_service` 固定传 `1`；只有 `report.config` 的 `days` 读取点没有上界。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅在报表写入侧校验 `login_stats` config 的 `days` 上限 | 在 `create_report`/`edit_report` 增加语义校验 | 不采用：存量已落库的越界报表仍会触发；且 config 还承载 custom 等类型，写入侧语义校验容易随类型扩展漂移 |
| B. 在 `config_days` 封顶到 365，并在 `SysLogininforService::daily_stats` 再做 1..=365 归一（采用） | 新增 `MAX_DAILY_STATS_DAYS = 365` 与纯函数 `normalize_daily_stats_days`；`config_days` 对解析结果调用归一；`daily_stats` 入口同样调用归一 | **采用**：读取侧封住用户配置入口，服务层为所有调用方兜底；与全站审计/错误统计 365 天上限同尺；历史报表立即受保护 |
| C. 对越界 `days` 直接报错返回 400 | `config_days` 改为返回 `Result` 并在快照生成时拒绝 | 不采用：会让既有大天数报表快照整体失败，且用户无法通过正常入口看到有效数据；封顶到 365 保留最近一年趋势与失败原因可观测性，破坏面更小 |
| D. 只在前端限制报表表单 | 表单输入加 max | 不采用：API 直写 config JSON 绕过前端，服务端仍无防护 |
| E. `dashboardLayout.clampSpan` 继续用 `Number()` 只补 `Number.isFinite` | 在 `clampSpan` 追加有限判断 | 不采用：仍放行 `true`/`[12]`/`null`/负数和空白串，无法阻止脏 localStorage 覆盖默认宽度 |
| F. 抽取 `toFiniteNumericInput` 并拒绝非数/空串/布尔/数组/非正（采用） | 只接受有限 number 或 trim 后非空且可解析的字符串；解析失败或 `<= 0` 回退 `fallback` | **采用**：与 b556 `canvasLayout.ts` 同尺，保留既有数字串宽容口径；非法/非正值回到各卡片自身默认宽度 |
| G. `tableColumnPersist.sanitizeWidth` 仅接受 number 与数字串并 trim 非空（采用） | 先判 `typeof`，非 number/string 直接丢弃；字符串 trim 空串返回 null | **采用**：保留现有测试明确的字符串数字合法化语义，同时拒绝数组/对象/布尔静默强转 |

## 4. 落地

### F1 后端子项 A：报表天数读取封顶与登录统计窗口归一（`src/service/sys_logininfor_service.rs`、`src/service/sys_report_service.rs`）

- `sys_logininfor_service.rs` 新增 `pub const MAX_DAILY_STATS_DAYS: i64 = 365` 与 `pub fn normalize_daily_stats_days(days: i64) -> i64`（`days.clamp(1, 365)`），并新增单测 `test_normalize_daily_stats_days` 覆盖 0/负数/正常值/边界/`i64::MAX`。
- `SysLogininforService::daily_stats` 入口先 `let days = normalize_daily_stats_days(days);` 再查 repository，保证任何直接调用方都不会把越界天数传进按天回填循环。
- `sys_report_service.rs::config_days` 保留既有「非正/非数/坏 JSON 回退默认」，解析后调用 `normalize_daily_stats_days`，把 `days > 365` 封顶为 365；`test_config_days` 新增 365 边界、366 封顶、`i64::MAX` 封顶断言。

### F2 前端子项 A：仪表盘布局宽度清洗严格化（`src/views/dashboard/dashboardLayout.ts`）

- 新增内部 `toFiniteNumericInput(raw)`：仅接受有限 number 或 trim 后非空且可转有限数的字符串，`null`/空白/布尔/数组/对象返回 `null`。
- `clampSpan(raw, fallback)` 先保留合法档位直判，再走 `toFiniteNumericInput`；仅当 `num !== null && num > 0` 时查找最近不小于自身的档位，其余（含 `999` 超出上界）回退 `fallback`，保留既有档位与数字串语义（如 `'12'`）。
- `dashboardLayout.test.ts` 新增 1 条脏宽度用例：逐一传入 `null`/`undefined`/空串/空白/`false`/`true`/`-1`/`0`/`[]`/`[12]`/`NaN`/`Infinity`/`'abc'`/`999`，断言 `loginTrend` 回退 16、`userTrend` 回退 12、`operPie` 回退 8；同时断言数字串 `'12'` 仍归一为 12。

### F3 前端子项 B：表格列宽偏好来源类型收紧（`src/utils/tableColumnPersist.ts`）

- `sanitizeWidth` 改为显式分支：number 直接使用；string 先 trim，空串返回 null，再 `Number(text)`；其余类型（布尔/数组/对象/null/undefined）直接返回 null；后续有限数、四舍五入与 40..2000 区间校验保持不变。
- `tableColumnPersist.test.ts` 新增 1 条用例，验证 `true`/`false`/`[100]`/带 `valueOf` 对象/空白串/空串全部丢弃，仅合法数值保留。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib config_days` | 1 passed，0 failed（含 365/366/`i64::MAX` 新断言） |
| 后端 `cargo test --lib normalize_daily_stats_days` | 1 passed，0 failed（新增窗口归一单测） |
| 后端 `cargo test --lib service::sys_report_service::tests::` | 34 passed，0 failed（报表服务模块纯逻辑回归） |
| 后端 `cargo fmt -- --check` | EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0，零 warning |
| 前端变化面 `npx vitest run src/views/dashboard/dashboardLayout.test.ts src/utils/tableColumnPersist.test.ts` | 2 files / 42 tests passed，0 failed（dashboardLayout 9、tableColumnPersist 33） |
| 前端影响面 `npx vitest run src/views/dashboard/useDashboardLayout.test.ts src/components/StepTable/index.test.ts src/utils/persistResult.guard.test.ts` | 3 files / 31 tests passed，0 failed（useDashboardLayout 4、StepTable 13、persistResult guard 14） |
| 前端提交后复跑 `npx vitest run src/views/dashboard/dashboardLayout.test.ts src/utils/tableColumnPersist.test.ts src/views/dashboard/useDashboardLayout.test.ts` | 3 files / 46 tests passed，0 failed |
| 前端改动 4 文件 `npx eslint`、`npx prettier --check`、`npm run typecheck` | 均 EXIT=0 |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，完整 integration_tests 依赖该 fixture，沿用 b555/b556 已记边界 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 统计窗口天数 | 后端检索 `config_days`、`Duration::days(days`、`clamp(1, 365)`、`parse_range_days` | `config_days` 与 `daily_stats` 已双重归一；oper_log/frontend_error handler 原已 365 钳制，logininfor handler 原已 90 钳制，report_board 固定 7/30，dashboard 固定 1；无第二处用户可写天数入口 |
| 报表配置天数写入 | 后端检索 `validate_report_config_json`、`snapshot_login` | 写入侧仅校验 JSON 可解析，读取侧 `config_days` 已在进入统计前封顶；存量大天数报表也受保护，无需数据迁移 |
| 布局/偏好宽松强转 | 前端检索 `Number(raw)`、`Number(v)`、`parseInt(raw`、`localStorage`/`getItem` | `dashboardLayout.ts` 与 `tableColumnPersist.ts` 已收紧；`EditableCell.numberValue` 限定 number/string 且 trim 非空；`TaskProgress.clampPercent`、`monitor/server.progressPercent` 为有限数+区间钳制；`aiHistory.parseTenantFilter` 用安全整数校验；`queryUrl`/`request.ts` 按字符串往返/字符串类型处理；无同族未修点 |
| 布局清洗语义 | 前端检索 `normalizeLayout`、`SPAN_STEPS`、`visible !== false` | 仅 `dashboardLayout.ts` 一处；`visible` 继续按「只有字面 false 隐藏」的既有测试契约保留，本轮未改 |
| 列宽偏好消费者 | 前端检索 `sanitizeColumnWidths`、`mergeColumnWidth`、`tableColumnWidths` | 仅 `StepTable` 接线消费消毒后的表；`mergeColumnWidth` 复用 `sanitizeWidth`，读/合并两路本次同步收紧 |

## 7. 已知边界

- 报表登录统计 `days` 上限统一为 365；配置值大于 365 时封顶为 365 并在快照 JSON 的 `days` 字段返回实际生效天数，不报错、不清空历史趋势。
- `config_days` 仍接受数字串以外的 JSON 数字类型（`as_i64` 仅接受整数 JSON number）；浮点/字符串/非正数/坏 JSON 沿用回退默认 7 的既有语义。
- 仪表盘布局 `visible` 语义保持原样（只有字面 `false` 视为隐藏，其他脏值按可见处理），与本轮既有测试 `'yes'` 期望一致。
- 数字串仍被布局档位与列宽偏好接受（trim 后非空且 `Number` 有限），未限制 `0x10` 等可解析字面量；`tableColumnPersist` 仅拒绝非 number/string 来源类型。
- 本轮按每十轮全量测试约定仅跑变化面/影响面测试；无数据库迁移、路由、前端依赖或接口字段变更。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `62153741c99dd6b7ee70e5bb13a52aece9e1623c`、后端 `2bd680f8328127d547a929dba6371eb6c1d88e61`、前端 `4c853f55cd8d9605c0fb4d02842a35fc51c638a7`。
- 后端代码提交 `be254824bc23d3e42a9e721fd52b6b3076f662cd` `fix(backend,b557): cap report stats days and clamp daily stats window`（2 文件 +39/−2）。
- 前端代码提交 `b434bb9eadd67cb36c29487692982514c780b4e9` `fix(frontend,b557): reject loose Number coercion in dashboard layout and column width prefs`（4 文件 +63/−4；pre-commit 钩子对 4 个文件执行 `eslint --fix` 与 `prettier --write` 成功，提交后复跑变化面与影响面 46 passed）。
- 悬挂提交审计：提交前只读审计 43 枚无新增（EXIT=0）；前端提交产生 1 枚 lint-staged 自动备份 `9d41675268c2bae7bc11f953cfc2e746a1642ac8`。按树哈希尺核对：`9d41675^{tree}` 与 HEAD `b434bb9^{tree}` 逐字符相同（`6a051a5055d93efa58767427db4b827c596a62e5`），`git diff --name-only 9d41675 b434bb9` 为空 ⇒ 无独有内容缺失；以旧归档 tip `1f49a3eb416cb245eef7d8db61174e6718c00a0c` 与备份枚为父生成归档包装 `8bb47ac46deee68ac6b47bca76326a85af058b93`（tree=HEAD^{tree}）并前移 `refs/archive/lint-staged-backups`，两枚 `merge-base --is-ancestor` 核对通过。证据已写入 dispositions，`--update-baseline` 后 archived 段由 370 增至 371，只读审计维持 43 枚 EXIT=0。
- graphify 已执行 `graphify update . *> _b557_graphify.log`（EXIT=0）：增量重提取 18/2755 个扫描文件，重建 45857 nodes / 95639 edges / 1721 communities（b556 为 45853 / 95640 / 1723）；保留 401 saved labels，242 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`、1 个 `tableColumnPersist.test.ts` 与 1 个 `dashboardLayout.test.ts` 无可提取符号；`graphify-out` 已被 ignore，不纳入提交。
- 根仓首提交 `afd9f0092294a91117879ed0bcf87c54b286076a` `docs(b557): record report stats window cap and persisted layout coercion fixes`（本台账、`CHANGELOG.md`、悬挂基线归档登记与两个子模块指针）。
- 文档门禁首轮（`python scripts\run-gates.py --only doc --log _b557_docgate1.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 255s，EXIT=0；docgate、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum 全 PASS）。
- 首轮 11 项手工守卫逐项运行并打印 EXIT：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py` 全部 EXIT=0（日志 `_b557_guard_*.log`）。

### 收尾记录

- 收尾文档门禁（`python scripts\run-gates.py --only doc --log _b557_docgate2.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 17s，EXIT=0）。
- 收尾 11 项手工守卫逐项运行并打印 EXIT，全部 EXIT=0（日志 `_b557_guard_final_*.log`）；终态以根仓最终文档提交为准。

## 9. 文件清单

- 修改：`stepby-axum/src/service/sys_logininfor_service.rs`
- 修改：`stepby-axum/src/service/sys_report_service.rs`
- 修改：`stepby-vue/src/utils/tableColumnPersist.ts`
- 修改：`stepby-vue/src/utils/tableColumnPersist.test.ts`
- 修改：`stepby-vue/src/views/dashboard/dashboardLayout.ts`
- 修改：`stepby-vue/src/views/dashboard/dashboardLayout.test.ts`
- 新增：`docs/optimization/quality-batch-557-2026-12-17.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`