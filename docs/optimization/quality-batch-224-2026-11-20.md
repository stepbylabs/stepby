# 质量批次 b224 台账（2026-11-20）— 参数化数据集打通大屏 + 大屏↔数据集引用完整性 + b211 挂账竞态

> **起点**：b223 收口态（根仓 `045dcdb` / axum `4702249` / vue `9d3486e`），三仓 tracked 干净、
> 悬挂 17 枚全在基线、gitlink 一致、无 stash。b217 挂账的两条 P2（`preview` 回写 `columns_meta`、
> SCIM `externalId` 索引）复核后**已在既有批次落地**（`report_dataset_service.rs:611` 回写采样、
> `initialize/tenant.rs:743` 建 `idx_sys_user_scim_external_id`），不重开。
>
> **本轮选题**：b223 把"数据集行级作用域"收口后，顺链检查"作者建的数据集到底能不能用起来"，
> 发现**参数化数据集在大屏上是一条断链**（§1），并顺带发现"大屏引用完整性"两侧都空（§2）。
> 再收 b211 唯一挂账（订阅页候选竞态）。
>
> **方案分析纪律**：每项先回码 + 可运行反例坐实根因；每项落地即触发四维度同类横向检索（全局铁律 3），
> 本批因此把"参数 schema 解析/归型"的两份拷贝收成一份（§4 ①）。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 链路检查（b223 后续） | 参数化数据集**无法上大屏**：`ChartCard` 与设计器列探测都恒传 `params: {}` ⇒ 声明了必填参数的数据集一律 400「缺少必填参数」，设计器连字段都探不出来 | **真缺陷（链路断裂）**，本轮打通：图表卡片新增 `params`，设计器按 schema 渲染输入并归型，运行态按配置传参取数 |
| 引用完整性 | `save_dashboard` 对 `charts[].datasetId` **零校验** ⇒ 可保存指向不存在/他租/停用数据集的画布，运行态永久报错而保存时无提示 | **真缺陷**，保存期四条判据（存在/可见/未停用/必填参数齐）+ 点名 `chartId` |
| 引用完整性 | `remove_dataset` 不查引用 ⇒ 删掉被大屏引用的数据集，大屏静默坏掉（同族 `delete_report` 有级联） | **真缺陷**，删除期拦 + 点名看板，事务内一行不改 |
| b211 挂账 | `report/sub` 的 `ensureReportOption` 缺竞态守卫：快速关开对话框时先发的 `getReport` 晚到会污染候选（标签指向另一份报表） | **真缺陷（后果可证）**，本轮修：票据 + 当下 `reportId` 复验 + 响应自证身份 + 去重 |
| 同类横向检索命中 | `params_schema` 解析与"输入串→绑定值"归型有**两份拷贝**（数据集页 / 设计器），严格度不同（一处只认 `number`）；`__scope_tid` 字面量散落三处 | **真缺陷（同一纪律写几遍就有几个严格度）**，收成 `views/report/params.ts` 单一实现 |
| 同一入口（作者面） | 模板写了 `:param` 却没在 `params_schema` 声明 ⇒ 两个界面都按 schema 渲染输入，**没有输入框可填** ⇒ 数据集"保存成功、永远 400" | **真缺陷（链路断裂）**，保存侧要求占位符 ⊆ schema 声明并点名缺失项 |
| 同一入口（运行期口径） | 保存期按 `params_schema.required` 判必填，运行期 `preview_dataset` 却对**每个占位符**都要求"请求里必须有" | **真缺陷（两把尺）**，保存期改用模板占位符（`runtime_params_of`），与运行期同判 |

## 1 参数化数据集的断链（P1 链路）

### 1.1 回码：三处都恒传空参数

| 调用点 | 现状 | 后果 |
|---|---|---|
| `views/report/components/ChartCard.vue` 运行态取数 | `previewDataset({ datasetId, params: {} })` | 数据集声明了 `required` 参数 ⇒ 后端 400，大屏每张图永久错误横幅 |
| `views/report/designer/index.vue::loadEditingColumns` 属性面板列探测 | 同上 | 字段下拉永远为空 ⇒ 连 X/Y 轴都绑不上，"选中数据集后什么都做不了" |
| `layout_json.charts[]` 存储结构 | 只有 `chartType/datasetId/字段绑定`，**没有参数位** | 即使手工改库也存不下参数 |

数据集试跑对话框（`dataset/index.vue`）本身支持填参数——于是同一份数据集"试跑有数、上大屏没数"，
作者无从理解。b223 的集成用例已证明 `params_schema` 是真实契约（缺参 400）。

### 1.2 方案对拍

| 候选 | 裁决 |
|---|---|
| **图表卡片带静态参数**（`charts[].params`，设计器按 schema 渲染输入） | **采用**。改一处结构（layout 增量字段）+ 三处取数点，语义由作者掌握；`sanitizeChart` 清洗后与既有脏数据处理同一通道 |
| 大屏级筛选器（运行时统一填参数，按数据集 schema 求并集） | 否。需要新的筛选器 UI + 跨数据集参数映射 + URL/全屏状态同步，是独立子系统；且"每张图自己的参数"在报表场景更常见（例：某图固定看"华东"） |
| 服务端给缺省值（schema 里 `default`） | 否。schema 目前没有 `default` 约定，凭空加会与"必填"语义打架（缺省 vs 作者显式选择无法区分） |
| 在数据集列表里禁止选参数化数据集 | 否。砍掉刚建好的能力，且不解决"参数填了没用"的认知 |

### 1.3 落地

- `api/report.ts`：`DashboardChart.params?: Record<string, string | number | boolean>`（仅标量——模板占位符只能绑标量）。
- `canvasLayout.ts::sanitizeParams`：只收标量，剔除保留参数 `__scope_tid`，键 ≤64 字符、值 ≤512、
  最多 32 个（`layout_json` 是用户可写字段，无上限等于存储放大面）；空结果 → `undefined`（不留空对象，
  否则脏判定/快照被空对象扰动）。
- 设计器属性面板：按 `params_schema` 渲染「查询参数」输入（必填带 `*`，缺填时黄字点名），
  `change` 时按类型归型写回并**重探列**（`SELECT *` 的参数会改变列集合）；列探测加票据，
  连改两个参数时先发后到不得覆盖当前列集合。
- `ChartCard`：按 `chart.params` 取数；取数身份 = `datasetId + JSON.stringify(params)`
  （参数变了就是另一个问题，但属性面板是原地改对象 ⇒ 用签名而非 deep 监听，避免纯展示字段触发请求）。

## 2 大屏 ↔ 数据集引用完整性（保存期 + 删除期）

### 2.1 判据（保存期，四条）

1. **形态**：`charts` 必须是数组、元素必须是对象、`datasetId` 必须是正整数——否则 400 点名 `#序号`/`chartId`。
   静默跳过坏元素等于"保存成功、卡片消失"，比拒绝更糟。
2. **存在**：`datasetId` 必须对应未软删的数据集行，否则 400 点名 `chartId`。
3. **可见**：`tenant_allowed(operator_tid, dataset.tenant_id)`（与 `ensure_access` 同一把尺），否则 403。
   **顺序**：更新路径先确认"这块看板归你"再校验图表引用——否则无权碰这块看板的人能借错误文案逐个探测数据集 id。
4. **未停用 + 必填参数齐**：`status == "0"`；`params_schema` 里 `required = true` 的参数必须有值
   （缺失 / `null` / 空串都算没填，与 `bind_named_params` 的绑定口径同判），否则 400 点名参数。

### 2.2 判据（删除期）

`remove_dataset` 在事务内扫描"可能引用待删数据集"的大屏：`del_flag = '0'` 且
`tenant_id ∈ {数据集归属租户, 0}`（平台看板可引用任意租户数据集；数据集本身是平台级时退化为全表扫描，
宁多扫不漏判）。命中即 400，文案点名数据集、被引用数量与前 3 块看板名，并说明"请先移除图表"。

| 候选 | 裁决 |
|---|---|
| **拦 + 点名** | **采用**。删除是显式动作，报错可行动；被拦时事务内一行不改（可重复尝试） |
| 级联删除引用它的图表 | 否。会悄悄改别人的画布（图表凭空消失），比报错更不可接受 |
| 允许删除、渲染时提示 | 否。这正是当前缺陷：删的人看不到后果，看的人只看到"数据集不存在" |

同族对照：`sys_report_service::delete_report` 对订阅是**级联软删**（订阅离开报表没有独立价值），
数据集对大屏不是（画布是用户的编排成果）——两处口径不同是**对象性质不同**，不是遗漏，故本批不统一。

### 2.3 作者面：占位符必须可填（同一入口的两把尺）

- **回码**：`preview_dataset` 的判据是"模板里的每个占位符都必须在请求里出现"（缺一个 400）；
  而两个界面的参数输入框都**只按 `params_schema` 渲染**。于是模板写了 `:days`、schema 没声明时，
  这个参数在界面上永远填不出来 ⇒ 数据集从保存那刻起就不可用，作者只看到"缺少必填参数"。
- **落地**：`add_dataset` / `edit_dataset` 增加覆盖判据 `undeclared_params`（纯函数）——
  占位符（剔除 `:__scope_tid`）必须都能在 `params_schema` 的 `name` 里找到，否则 400 点名。
  位置在**作用域判据之后**：租户数据集缺 `tenant_id` 谓词时仍先报那条（b223 的错误优先级不变）。
- **同时纠正的两把尺**：保存大屏时的必填参数此前按 `params_schema.required` 判，
  但运行期对**每个**占位符都要求存在 ⇒ 改成 `runtime_params_of`（模板占位符全量，剔除保留参数）。
  `params_schema.required` 现在只是界面提示（`*` 与缺失提示），不再是判据来源。
- 存量坏模板（手改库 / 历史行）在保存大屏时 400 并给出模板错误原因（`chart_dataset_sql_invalid`），
  不再"猜它需要什么参数"。

### 2.4 落地位置

- `service/report_dataset_service.rs`：`ChartRef` / `ChartDatasetFacts` / `parse_chart_refs`（形态）/
  `required_params_of`（schema→必填名，剔除保留参数）/ `param_filled`（"填了"的唯一判据）/
  `validate_chart_refs`（纯函数判据）/ `load_chart_dataset_facts`（DB 事实）/ `dataset_delete_blockers`
  + `dataset_in_use_error`（删除期）。`save_dashboard` 两条分支各自接线，`remove_dataset` 在写库前拦截。
- i18n：zh-CN / en-US 各 7 条（`chart_invalid` / `chart_dataset_required` / `chart_dataset_missing` /
  `chart_dataset_forbidden` / `chart_dataset_disabled` / `chart_param_missing` / `dataset_in_use`），
  占位符用 `tr!` 的具名插值。

### 2.5 变异实证（判据活性，两次）

| 变异 | 期望 | 实测 |
|---|---|---|
| `validate_chart_refs` 在 `B224_MUT_REF` 下直接返回 Ok | 集成用例红 | 红在"引用不存在的数据集必须拒"，`DashboardVo` 被返回（保存成功） |
| 删除守卫在 `B224_MUT_DEL` 下短路 | 集成用例红 | 红在"被拦下的删除不得改动任何行"（数据集已被删，后续读取 404） |

还原后同命令全绿（`report_dashboard_integrity` 1 passed）。

## 3 b211 挂账：订阅页候选补齐竞态

- **缺陷**：`ensureReportOption` 先 `await searchReports('')` 再 `await getReport(id)` 后**插到候选头**；
  两条在飞（先 A 后 B）时先发后到会把 A 插进 B 的候选。后果：下拉标签指向另一份报表，用户按名字提交、存进去的是 B。
- **修法**：`createLatestGuard` 票据（`begin()` 早于第一个 await；落地判 `isCurrent`）；
  搜索后**重读**当下 `reportId`（等待期间可能已换条）；`getReport` 返回后再验
  `isCurrent && form.reportId === id`；响应需**自证身份**（`hit.reportId === id`）并去重；
  关闭对话框 `invalidate()`（关闭后不得再往候选里插）。
- **验证**：`optionRace.test.ts` 3 条（旧响应不落 / 正控补齐 / 关闭后失效）；
  变异（退回无票据实现）⇒ 2 条转红（`[1,2]` vs `[2]`）。

## 4 同类横向检索（四维度，逐点判定）

### ① 同一判据的其它副本

| 检索键 | 命中点 | 判定 / 处置 |
|---|---|---|
| `params_schema` 解析（`Array.isArray` + `name/type/required`） | `dataset/index.vue::previewParams`、`designer/index.vue::editingParams` | **两份拷贝，严格度不同**（后者是本批新写）⇒ 抽出 `views/report/params.ts::paramFieldsOf`，两处 + 单测共用 |
| 输入串→绑定值归型 | `dataset/index.vue::runPreview`（只认 `number`）、`designer::setChartParam`（认 `number`/`boolean`） | 同上 ⇒ `coerceParamValue` 单一实现；dataset 页此前 `true/false` 会当字符串绑定 |
| 保留参数名字面量 | `dataset/index.vue`、`designer/index.vue`、`canvasLayout.ts`（三处 `'__scope_tid'`） | ⇒ `params.ts::RESERVED_PARAM` 单一定义；SQL 文本里的 `:__scope_tid`（提示文案/模板）保留字面量（那是给作者看的 SQL） |
| "参数是否填了" | 后端 `param_filled`（缺失/null/空串 ⇒ 没填）、前端 `coerceParamValue`（空白 ⇒ undefined）、`missingRequiredParams` | 三处语义逐条对齐并各带单测（空白/`null`/空串同判） |
| `params: {}` 硬编码取数 | 全仓 product 代码 grep：**0 处**（仅测试断言内出现） | 已随 §1 清除 |
| "删除被引用对象" | `delete_report`（级联订阅）、`remove_dataset`（本批改拦） | 对象性质不同（见 §2.2），口径差异写明，不强行统一 |
| 大屏布局 schemaVersion 校验 | `save_dashboard`（对象 + 1..=10）、`parseLayout`（任意→合法） | 两侧职责不同（服务端 fail-closed / 客户端清洗），未改 |

### ② 同一入口 / 同一业务键的分层口径

| 检索键 | 命中点 | 判定 |
|---|---|---|
| 数据集**执行**入口 | 仅 `preview_dataset`：数据集试跑对话框、设计器列探测、`ChartCard` 运行态、b223 作用域兜底 | 参数与作用域在**同一条**通道生效，无旁路 |
| 大屏**写入**入口 | 仅 `save_dashboard`（新建/更新两分支） | 两分支都已接线（更新分支的顺序：归属 → 引用） |
| 数据集**删除**入口 | `DELETE /report/dataset/{ids}`：单删与批删同一个 service 函数 | 守卫一处生效；被拦时事务内零改动 |
| `datasetId` 的**读取**口径 | `get_dataset_by_id` / `preview_dataset` / `get_dataset_sql` 都先 `del_flag = '0'` 再 `ensure_access` | 与保存期校验同口径（未软删 + `tenant_allowed`） |

### ③ 同一渲染分支

| 检索键 | 命中点 | 判定 |
|---|---|---|
| `ChartCard` | 设计器画布、运行态大屏（同一组件） | 参数流共享，不存在"设计态有参、运行态无参" |
| `parseLayout` | 设计器加载、运行态加载 | 参数清洗在两侧同时生效（脏数据不会只在一边被清洗） |
| 图表渲染器（bar/line/pie/gauge/stat/table） | 都只消费 `rows/columns` | 参数只影响取数，不影响渲染分支，无双份改造 |

### ④ 共享工具的全部调用方

| 共享件 | 调用方 | 判定 |
|---|---|---|
| `createLatestGuard` | 新增 `columnsGuard`（设计器列探测）、`reportOptionGuard`（订阅页候选） | 三条义务逐条满足：`begin()` 早于第一个 await、每个落地处判 `isCurrent`（含 `finally`）、换身份/关闭时 `invalidate()` |
| `paramFieldsOf` / `coerceParamValue` | 数据集页、设计器、canvasLayout | 单测 `params.test.ts` 2 条钉住容错语义；调用方目标面测试全绿 |
| `useRemoteOptions` | 订阅页候选搜索 | 未改；其自带票据保证"旧关键字结果不覆盖新关键字"，与本批修的"补齐"是两条线，互不替代 |

## 5 测试

### 5.1 后端（目标面）

- `cargo test --lib service::report_dataset_service::tests`：**12 passed**（新增 5：
  `parse_chart_refs_rejects_malformed_layout` / `validate_chart_refs_checks_existence_visibility_status_and_params` /
  `runtime_params_of_matches_preview_contract` / `undeclared_params_requires_schema_coverage` /
  `dataset_in_use_error_names_dataset_and_dashboards`）。
- `cargo test --lib integration_tests::report_`：**7 passed**（新增 `report_dashboard_integrity` 1 条，
  8 段判据：缺数据集 / 停用 / 必填参数 / 参数落库往返 / 删除被拦且零改动 / 移除图表后可删 / 更新路径同样校验 /
  占位符未声明 400 且补齐后可存 / 形态）。
- `cargo fmt --all -- --check`：EXIT=0；`cargo clippy -j 4 --workspace --all-targets -- -D warnings`：EXIT=0。

### 5.2 前端（改动面）

- `npx vitest run src/views/report src/views/system/report`：**7 文件 / 54 passed**。
  新增：`params.test.ts` 2、`canvasLayout.test.ts` +3、`chartCardFailure.test.ts` +1、
  `designerPage.test.ts` +1、`optionRace.test.ts` 3。
- `eslint`（report 目录 + sub 页 + api + 双语 locale）：0 error / 0 warning；
- `prettier --check`：全部命中；
- `vue-tsc --noEmit`：EXIT=0（门禁 `vuetsc` 同命令）。

### 5.3 前端变异实证（三次）

| 变异 | 期望 | 实测 |
|---|---|---|
| `ChartCard` 退回 `params: {}` | 卡片用例红 | 红在"参数按图表配置传给 preview" |
| 设计器列探测退回 `params: {}` | 设计器用例红 | 红在 `previewDataset` 未被以 `{days:7}` 调用 |
| 订阅页退回"无票据"实现 | 竞态用例红 | 红 2 条：`[1,2]` vs `[2]`、关闭后仍插入 |

### 5.4 回归面

`integration_tests::report_` 全绿（数据集 CRUD / 分号硬顶 / 零行采样 / 写权限拆分 / 同码重建 /
b223 作用域）——平台数据集与租户作用域路径未被引用校验误伤。

## 6 兼容性与存量影响

- **读取/渲染路径零变化**：本批两条校验都在**写入**路径（`save_dashboard` / `remove_dataset`）。
  已有画布里的坏引用照旧在图上显示错误横幅（b109 语义），不会因为升级而"突然不能看"。
- **存量画布含坏引用** ⇒ 下次保存返回 400 并点名 `chartId`/缺的参数；按提示换数据集或删图即可。
  升级说明写在 `deploy/README.md`（§3 升级小节新增 b224 段）。
- **删除被引用数据集** ⇒ 400 点名看板；软删释放编码的既有语义不变（守卫在改名/软删之前）。
- **`layout_json` 结构**：`charts[].params` 是**新增可选字段**，旧画布解析结果为 `undefined`（不发该键），
  与升级前行为一致；`sanitizeParams` 剔除保留参数，客户端伪造 `__scope_tid` 不会落库（服务端另有覆盖，b223）。
- **明确不改的两处**（避免过度拦截）：
  ① 数据集**停用**（`status=1`）仍允许被引用：可逆、且运行态错误文案明确，拦截会让"临时下线"变成改画布；
  ② 编辑数据集导致 `params_schema` 新增必填项时，不回头校验已有画布：渲染期 400 会点名参数，
     拦截编辑反而堵住合法迁移。
- **无数据库迁移**、无配置项新增。

## 7 门禁与终态

### 7.1 全量门禁电池（共享服务 + 前端多页改动，按铁律整跑）

`python scripts/run-gates.py --quiet`（**在最终字节上整跑**；中间字节上另跑过一次同电池，结论相同）：
**PASS 103 / FAIL 0 / UNRUN 8**（111 把，850s；runner 的退出码因"有 UNRUN"为 1，这是三态设计本意，
不是回归——8 条 UNRUN 全为环境缺位，见下）。

- `libtest`（`cargo test -j 4 --workspace --lib`）：EXIT=0，185.59s，根 crate **2420 passed / 0 failed / 1 ignored**
  （governance 24 / migration 15 为独立二进制，另计）——比 b223 的 2414 多 6 条（本批新增 5 单测 + 1 集成）。
- `vitest`：EXIT=0，128.6s，**301 文件 / 2885 例**（b223 为 299 / 2875；本批 +2 文件 / +10 例：
  `params.test.ts` 2、`optionRace.test.ts` 3、canvasLayout +3、ChartCard +1、designer +1）。
- `fmt` / `clippy -D warnings` / `docgate` / `vuetsc` / `eslint` / `prettier` / `migtest` / `tenant` /
  `dbstate` / `tzaudit` 全 PASS。
- 8 条 UNRUN 全为**环境缺位**：docker 2 把（`helmmatrix` / `nginx`）、需 :8080 在线服务与浏览器的 6 把
  （`actgate` / `perfthrottle` / `backendlog` / `operlog` / `endpcov` / `clickfail`）——不是"跑干净了"，也不是回归。

### 7.2 基线文档刷新（同一事实三处，必须同源）

`libtest` 2420/1 + `vitest` 301 文件 2885 例按工具读数写入 `AGENTS.md` 两行、`TESTING.md` 两行、
`docs/optimization/current-baselines.json`，`python scripts/doc_baseline_check.py` **PASS**
（JSON 22 项 + 派生 1 组覆盖 2 个文档行）。

### 7.3 悬挂提交与行尾

- `dangling_audit.py`：本批前端提交触发 husky/lint-staged 备份 `ce0f992`（subject `WIP on main: 9d3486e`）。
  **内容回查（树哈希尺）**：`git diff --stat ce0f992 HEAD` **空输出** ⇒ 备份整树 = 已提交的 `56e7c2b` 整树，
  钩子的 `prettier --write` / `eslint --fix` 一个字节都没改；按 b86 §12 / b91 通道 `commit-tree` 生成
  `74728bf` 挂 `refs/archive/lint-staged-backups`，逐枚证据写进 baseline `dispositions` 后
  `--update-baseline` 登记。复跑：**无新增不可达提交**（合计 17 枚全在基线、归档引用覆盖 148 枚逐枚核对）。
- `eol_discipline.py`：三仓工作树/索引行尾与 `.gitattributes` 声明一致。

### 7.4 提交

- 终态：**stepby-axum `372f6d5`** · **stepby-vue `56e7c2b`** · **根仓 `9c267de`**（前序：本台账/基线/CHANGELOG）。
  三仓 tracked 干净、gitlink 逐字符一致（`372f6d5` / `56e7c2b`）、无 stash。
- **stepby-axum**：`service/report_dataset_service.rs`（引用完整性 + 删除守卫 + 单测）、
  `integration_tests/{mod,report_dashboard_integrity}.rs`、`locales/{zh-CN,en-US}.yml`。
- **stepby-vue**：`views/report/params.ts`（新）+ `params.test.ts`、`views/report/designer/{index.vue,canvasLayout.ts}`、
  `views/report/components/ChartCard.vue`、`views/report/dataset/index.vue`、`views/system/report/sub/index.vue`
  + `optionRace.test.ts`、`api/report.ts`、双语 locale、三份既有用例文件。
- **根仓**：本台账 + `CHANGELOG.md` + `deploy/README.md` + `AGENTS.md` / `TESTING.md` /
  `current-baselines.json` + 子模块 gitlink。
