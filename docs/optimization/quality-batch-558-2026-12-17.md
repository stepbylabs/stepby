# 质量批次 b558 — HTTP 调试超时零值下界、列显隐数组形态索引错配与 TreePanel 宽度严格解析

- 日期：2026-12-17
- 起点：根 `325d25aa19d46dcf93b8e928d5047b963fc0ce20` / 后端 `be254824bc23d3e42a9e721fd52b6b3076f662cd` / 前端 `b434bb9eadd67cb36c29487692982514c780b4e9`（三仓 clean，b557 终态）
- 性质：HTTP 调试器 `timeoutSecs=0` 通过 `min` 钳制后构造 `Duration::ZERO`，用户以为是一次正常调试却必然立即超时；RightToolbar 对「数组形态列」按 `col.key` 而非 transferData 使用的数组下标查找，字符串键列在复选/穿梭框里勾选无反应或无法隐藏；TreePanel 本地宽度偏好用 `parseInt` 做部分解析，`280abc`、`1e2`、`0x100` 会被洗成合法宽度。P1 可靠性/功能失效 + P2 输入归一

## 1. 扫描取证

本轮延续 b557 的输入归一与窗口边界线，扩大扫后端所有出站超时/数值钳制点、前端全部 `parseInt`/`parseFloat` 与本地偏好解析，以及组件公开的数组/对象双形态列显隐契约：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/service/sys_http_debug_service.rs::precheck` | 超时取 `dto.timeout_secs.unwrap_or(10).min(30)`，只有上界没有下界；`timeoutSecs=0` 得 `Duration::from_secs(0)` 交给 reqwest 出站，无论目标多快都按立即超时失败。同仓 webhook、回放、录制命令的超时均夹取 `1..=30`，这里漏了下界 | 确认真实缺陷（P1 可靠性：合法传输的 0 被当成无限快超时，调试功能对 API 调用方静默失效） |
| `stepby-vue/src/components/RightToolbar/index.vue::checkboxChange` 数组分支 | 模板数组 `v-for="(item, key) in columns"` 的 `key` 是数组下标，分支却用 `columns.filter(item => String(item.key) === String(key))` 查找；列定义 `key` 为字符串（如 `userName`）时永远匹配不到，勾选/取消不改变任何列的 `visible` | 确认真实缺陷（P2 功能失效：公开支持数组形态列，数组项 key 常为字符串） |
| `stepby-vue/src/components/RightToolbar/index.vue::dataChange` 数组分支 | `transferData` 的 key 恒为数组下标（`columns.map((item,index)=>({ key:index, label }))`），`el-transfer` 回传的 `data` 也是下标；分支却 `parseInt(String(columns[item].key))` 后 `data.includes(...)`，字符串 key 得 `NaN`，`data.includes(NaN)` 恒为 false，穿梭框勾选无法隐藏任何数组列 | 确认真实缺陷（P2 功能失效：与复选框分支同根因） |
| `stepby-vue/src/components/TreePanel/index.vue::getSavedWidth` | `cache.local.get` 取到的字符串直接用 `parseInt(savedWidth, 10)`；`280abc`、`1e2`、`0x100`、`+260` 等非规范/localStorage 手改串会被部分解析后当成合法宽度，且 `parseInt('999999999999999999999')` 会得到巨大数再被范围拦但字符串本身已被接受 | 确认真实缺陷（P2 输入归一：与 b557 列宽/布局偏好的持久化严格化同类） |
| 横向同类检索 | 后端 `rg` 检索 `.unwrap_or(...).min(`、`Duration::from_secs`、`timeout_secs`：webhook `normalize` 与投递均 `clamp(1, 30)`，回放 `ReplayOptions::timeout` `clamp(1, 30)`，录制命令 `clamp(1, 30)`，acme/event_outbox 配置 `1..=60`，仅 HTTP 调试器缺下界；前端 `rg parseInt/parseFloat`：去掉本轮改掉的 TreePanel 后仅剩 `useChart.inferHeightFromClass`（自有 Tailwind class 正则 `h-\[(\d+)px\]` 纯数字捕获）、TopNav/TopBar 布局宽度除法、Tour CSS 坐标与主题/文件大小格式转换，均为受控内部输入，无第二处持久化偏好部分解析 | 已横向确认并记录 |

## 2. 缺陷取证

- HTTP 调试路径：`HttpDebugDto { method: "GET", url: "https://api.example.com/debug", timeoutSecs: Some(0) }` 经 `precheck` 得 `timeout = Duration::ZERO`；`precheck` 的既有测试只覆盖 `Some(999)` 上界与默认值，没有覆盖 0；reqwest 对 0 时长超时直接判超时，返回 `status=0, error=超时`，与用户「我传了 0 以为很快就有结果」形成静默失败。
- RightToolbar 复选路径：数组列 `[{ key: 'userName', label: '用户名', visible: true }]`，用户点掉复选框后 `checkboxChange(false, 0)` 在数组里找 `String(item.key) === '0'` 找不到 `col`，`columns[0].visible` 仍为 true；界面复选状态回弹。
- RightToolbar 穿梭路径：同一数组列下 `dataChange([0])` 当前逐列取 `parseInt('userName') => NaN`，`data.includes(NaN)` 为 false ⇒ 所有列继续 `visible=true`；用户把「用户名」移到右侧隐藏区，表格列仍在。
- TreePanel 宽度路径：localStorage `tree-sidebar-width = "280abc"` 旧 `parseInt` 得 `280` 并在 180..400 内，组件按 280 渲染；`"0x100"` 得 256 也被接受，用户写入的脏串从未被清理。
- 横向证据：HTTP 调试器超时是唯一 `min` 无下界的服务端超时；前端持久化偏好中只剩 TreePanel 宽度仍在用 `parseInt` 部分解析（b557 已修仪表盘布局与列宽偏好）。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. HTTP 调试 `timeoutSecs=0` 直接返回 400 | `precheck` 判 `timeout_secs == Some(0)` 报参数错误 | 不采用：会让现有把 0 当作「用最小值/尽快」的调用方从可执行变报错；同仓 webhook/回放/录制都采用夹取下界 1 秒，语义统一更稳 |
| B. 仅前端输入控件补 min=1 | 模板 `<el-input-number :min="1">` | 不采用：API 直调绕过前端，且 `precheck` 是服务端单点校验，必须在服务层兜底 |
| C. 服务端 `clamp(1, MAX_TIMEOUT_SECS)` 并补 0 值断言（采用） | `precheck` 把 `timeout_secs` 夹到 `1..=30`；DTO 注释标明范围 1..=30；既有 precheck 测试补 `Some(0) => 1s` 断言 | **采用**：与 webhook/回放/录制命令同尺，实际出站至少有一次真实尝试，不改变默认值/上界/其他字段行为 |
| D. RightToolbar 数组分支继续按 `col.key` 查找，仅在调用方要求数组列 key 必须是数字下标 | 文档约定数组列 key 必须等于下标 | 不采用：对象列与数组列公开类型允许任意 `key`，而且 `transferData` 本身已决定 key=数组下标；应在组件内部按同一坐标系索引，不能倒逼调用方造约束 |
| E. RightToolbar 复选框/穿梭框数组分支统一按数组下标映射，并保留显式列 key 兜底（采用） | `checkboxChange` 优先把 `key` 当整数下标取 `columns[index]`，越界/字符串列 key 走原值匹配兜底；`dataChange` 用 `Set` 收集整数下标并按下标设置 `visible`；transfer 初始化也改用 `columns.forEach((col,index) => ...)` | **采用**：与 `transferData` key 和各分支的存储/恢复顺序完全一致；对象列分支不变；兼容测试或外部直接传列 key 的调用 |
| F. TreePanel 只把 `parseInt` 换成 `Number` | `Number(savedWidth)` | 不采用：`Number(' 120 ')` 接受空白、`Number('0x100')` 仍接受十六进制；且未限整数位数 |
| G. 抽 `parseSavedTreeWidth` 纯函数：trim 后 `/^\d+$/`、安全整数、闭区间校验（采用） | `TreePanel/widthStorage.ts` 导出纯函数，组件 `getSavedWidth` 调用；补有效/非法格式/越界/超安全整数单测 | **采用**：与 `tableColumnPersist` 的持久化严格化一致，便于单测且存储写读同口径；保留原有空白 trim 与上下界语义 |

## 4. 落地

### F1 后端子项：HTTP 调试超时下界（`src/service/sys_http_debug_service.rs`）

- `precheck` 中 `dto.timeout_secs.unwrap_or(DEFAULT_TIMEOUT_SECS).min(MAX_TIMEOUT_SECS)` 改为 `.clamp(1, MAX_TIMEOUT_SECS)`；注释说明 0 秒过去会构造 `Duration::ZERO` 必然立即超时，与文档预期相悖。
- `HttpDebugDto::timeout_secs` 注释同步为「默认 10，范围 1..=30」。
- 既有 `precheck_normalizes_without_any_io_and_rejects_bad_input_with_400` 新增 `Some(0)` 断言 `Duration::from_secs(1)`。

### F2 前端子项 A：RightToolbar 数组列索引坐标系（`src/components/RightToolbar/index.vue`）

- `checkboxChange` 数组分支：优先按整数下标（数字或纯数字串）直接取 `columns[index]`；不满足时再按 `String(item.key) === String(key)` 兜底；对象列分支不变。
- `dataChange` 数组分支：先构造 `Set<number>`（仅收有限整数，过滤可能混入的非数字脏值），再 `columns.forEach((col,index)=> col.visible = !hiddenIndexes.has(index))`，不再读 `col.key`。
- transfer 初始化隐藏列改用 `columns.forEach((col, index) => ...)` 直接写数组下标，去掉 `for...in` + `parseInt(item)`。
- `index.test.ts` 新增 2 条用例：数组列字符串 key 的复选框下标/字符串下标/显式列 key 三种调用路径；穿梭框模式 `dataChange([1])`、`dataChange([0])`、`dataChange([])` 的隐藏与恢复。

### F3 前端子项 B：TreePanel 宽度偏好严格解析（`src/components/TreePanel/widthStorage.ts`、`src/components/TreePanel/index.vue`）

- 新增 `parseSavedTreeWidth(raw, minWidth, maxWidth): number | null`：非字符串返回 null；trim 后必须匹配 `/^\d+$/`；`Number(text)` 须为安全整数且落在闭区间 `[minWidth, maxWidth]`。
- `TreePanel.getSavedWidth` 改为调用该函数，移除 `parseInt` 部分解析；`cache.local.get` 的 try/catch 与存储不可用时的原行为保留。
- 新增 `widthStorage.test.ts` 3 条用例：有效数字与边界（含 trim）、部分解析/科学计数/十六进制/带符号/小数/空白/null 拒绝、越界与超安全整数拒绝。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 前端变化面 `npx vitest run src/components/RightToolbar/index.test.ts src/components/TreePanel/widthStorage.test.ts src/components/TreePanel/resizeInterrupt.guard.test.ts` | 3 files / 16 tests passed，0 failed（RightToolbar 10、widthStorage 3、resizeInterrupt 3） |
| 前端影响面 `npx vitest run src/utils/persistResult.guard.test.ts src/utils/persistResult.test.ts src/components/StepTable/index.test.ts src/composables/useTableColumns.test.ts` | 4 files / 50 tests passed，0 failed（guard 14、persistResult 17、StepTable 13、useTableColumns 6） |
| 前端提交后复跑变化面 3 文件 | 3 files / 16 tests passed，0 failed |
| 前端改动 5 文件 `npx eslint`、`npx prettier --check`、`npm run typecheck` | 均 EXIT=0 |
| 后端目标单测 `cargo test --lib precheck_normalizes_without_any_io_and_rejects_bad_input_with_400` | 1 passed，0 failed（新增 0 秒断言生效） |
| 后端模块单测 `cargo test --lib service::sys_http_debug_service::tests::` | 13 passed，0 failed |
| 后端 `cargo fmt -- --check` | EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0，零 warning（`Finished dev profile ... in 49.26s`） |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，完整 integration_tests 依赖该 fixture，沿用 b555/b556/b557 已记边界 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 服务端出站超时下界 | `rg "timeout_secs"`、`.min(MAX_TIMEOUT_SECS)`、`Duration::from_secs` | HTTP 调试器已 `clamp(1,30)`；webhook 录入 `normalize` 与投递均 `clamp(1,30)`；回放 `ReplayOptions::timeout` `clamp(1,30)`；录制命令 `clamp(1,30)`；acme/event_outbox 配置测试覆盖 0→1；无其他只 min 不 max 入参 |
| 前端持久化宽度/尺寸部分解析 | 检索 `parseInt` 与 `parseFloat` 调用（排除测试与生成物） | TreePanel 已改用严格数字串解析；`useChart.inferHeightFromClass` 只对自有正则 `h-\[(\d+)px\]` 的纯数字捕获 parseInt；TopNav/TopBar 对内部布局宽度除法；Tour/CacheOverview/utils 的 parseFloat 只读受控样式或 Redis INFO 数字文本；无第二处用户持久化偏好 |
| RightToolbar 列显隐双形态 | `checkboxChange`、`dataChange`、`transferData`、`showColumnsType` 全文件与视图接线 | 对象列分支一直按 `Object.keys` 下标处理未改；数组列分支复选/穿梭/初始化三处现统一用数组下标，且复选框保留显式列 key 兜底；视图侧传入 `columns` 均为对象形态，数组形态属于组件公开契约的回归修复 |
| 存储恢复/写入结局 | `persistResult.guard.test.ts`、`reportPersistWrite/Unavailable` | 本轮未新增写入点或新存储键，既有写入结局守卫 14 条与全部持久化提示测试保持通过 |

## 7. 已知边界

- HTTP 调试 `timeoutSecs=0` 统一夹到 1 秒（与 webhook/回放/录制命令同尺）；仍保留 30 秒上限与默认 10 秒不变。
- RightToolbar 仅修复数组形态列的下标映射；对象形态列原行为不变；`el-transfer` 穿梭仅按下标隐藏（`value` 由组件内部维护），显式把非整数或对象当 `data` 传入会被忽略为非隐藏项，不抛错。
- TreePanel 宽度解析拒绝带单位的 `"280px"`、科学计数 `"1e2"`、十六进制 `"0x100"` 与带符号数字；写入端始终写十进制整数字符串，正常用户路径不受影响。
- 本轮按每十轮全量测试约定只跑变化面/影响面与相关模块测试；无数据库迁移、路由、接口字段或依赖变更。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `325d25aa19d46dcf93b8e928d5047b963fc0ce20`、后端 `be254824bc23d3e42a9e721fd52b6b3076f662cd`、前端 `b434bb9eadd67cb36c29487692982514c780b4e9`。
- 后端代码提交 `11cdcae169debd1fc0fad9be218c754c6e2d2ef7` `fix(backend,b558): clamp HTTP debug timeout lower bound to one second`（1 文件 +8/−2）。
- 前端代码提交 `205a0261c520bd30a26638cae9f01e0c5e1f3884` `fix(frontend,b558): fix array-column toolbar visibility and strict tree width prefs`（5 文件 +117/−15；pre-commit 钩子 5 文件 `eslint --fix` + `prettier --write` 成功，提交后复跑变化面 16 passed）。
- 悬挂提交审计：提交前只读审计 43 枚无新增（EXIT=0）；前端提交产生 1 枚 lint-staged 自动备份 `2d41e86f545ab974888962d8e357cb439abeb3e2`。树哈希尺核对：`2d41e86^{tree}` 与 HEAD `205a026^{tree}` 均为 `8bc81a569e0ed8b302d2c0a2f1b320af7754c6bd`，`git diff --name-only 2d41e86 205a026` 为空 ⇒ 无独有内容；以旧归档 tip `8bb47ac46deee68ac6b47bca76326a85af058b93` 与备份枚为父生成归档包装 `4739b4e0d6c2d7af11a3656baf38a5df8e84bd64`（tree=HEAD^{tree}）并前移 `refs/archive/lint-staged-backups`，两枚 `merge-base --is-ancestor` 均 EXIT=0。证据写入 dispositions，`--update-baseline` 后 archived 段由 371 增至 372，只读审计维持 43 枚。
- graphify 已执行 `graphify update . *> _b558_graphify.log`（EXIT=0）：增量重提取 18/2758 个扫描文件，重建 45875 nodes / 95677 edges / 1698 communities（b557 为 45857 / 95639 / 1721）；保留 401 saved labels，242 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`、1 个 `TreePanel/widthStorage.test.ts` 无可提取符号；`graphify-out` 已被 ignore，不纳入提交。
- 根仓首提交 `87ad190e7edf7c04bbf2417b2ee3679062a9b4f6` `docs(b558): record HTTP debug timeout floor and toolbar/tree prefs fixes`（本台账、`CHANGELOG.md`、悬挂基线归档登记与两个子模块指针）。
- 文档门禁首轮（`python scripts\run-gates.py --only doc --log _b558_docgate1.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 201s，EXIT=0；docgate、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum 全 PASS）。
- 首轮 11 项手工守卫：`md_table_guard.py` 先抓到台账横向检索表内代码正则含字面竖线（1 处列数不一致），改写为文字描述后复跑全部 11 项逐项 EXIT=0（`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`）。

### 收尾记录

- 收尾文档门禁（`python scripts\run-gates.py --only doc --log _b558_docgate2.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 17s，EXIT=0）。
- 收尾 11 项手工守卫逐项运行并打印 EXIT，全部 EXIT=0（日志 `_b558_guard_final_*.log`）；台账定稿后复跑文档门禁确认全部通过，终态以根仓最终文档提交为准。

## 9. 文件清单

- 修改：`stepby-axum/src/service/sys_http_debug_service.rs`
- 修改：`stepby-vue/src/components/RightToolbar/index.vue`
- 修改：`stepby-vue/src/components/RightToolbar/index.test.ts`
- 修改：`stepby-vue/src/components/TreePanel/index.vue`
- 新增：`stepby-vue/src/components/TreePanel/widthStorage.ts`
- 新增：`stepby-vue/src/components/TreePanel/widthStorage.test.ts`
- 新增：`docs/optimization/quality-batch-558-2026-12-17.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`