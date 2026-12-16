# 质量批次 b556 — 报表看板/数据集部分更新保护、图表行列对齐与强转缺陷、文件管理上传校验收敛

- 日期：2026-12-17
- 起点：根 `399a7f0436daec796d9c6a3ff9bfcaffc021da33` / 后端 `bed2a08d6251b18a5128f90585c7c3e69e0db357` / 前端 `f52ce6d111393342258cb4bac3bd012cc0f72cb7`（三仓 clean，b555 终态）
- 性质：报表看板与数据集编辑在未传 `status`/`remark` 时把可选字段无条件覆盖，停用看板被悄悄启用、既有备注被清空；图表合成分别过滤标签与数值，任一行坏值即产生类目/数值错位，且 `Number(null/空串/布尔)` 被静默转成 0/1；布局清洗的 `Number(raw)` 让布尔、数组、空串穿过 `datasetId`/宽度校验；文件管理页仍用 `split('.').pop()` 判扩展名并把 MIME 校验写成「任意允许 MIME 即可」。P1 数据正确性、P2 数据可视化/输入校验正确性

## 1. 扫描取证

本轮从 b555 看板/上传链路继续向内核查报表设计器与文件管理页，重点检查同族部分更新语义、数据合成对齐与输入归一：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/service/report_dataset_service.rs::save_dashboard` | 更新分支把 `am.status = Set(dto.status.unwrap_or_else(默认 0))`、`am.remark = Set(dto.remark)`；前端设计器保存载荷固定只发 `status`、不发 `remark`，任意一次设计器保存都会把库中备注清成 NULL；API 调用未传 status 时停用看板被改回启用 | 确认真实缺陷（P1 数据正确性：部分更新清空/重置可选字段） |
| `stepby-axum/src/service/report_dataset_service.rs::edit_dataset` | 与看板同构：`status`/`remark` 均为 `Option`，编辑分支却无条件 `unwrap_or_else(默认 0)` / `Set(dto.remark)`；只改 SQL/名称的调用会丢备注、解锁停用状态 | 确认真实缺陷（P1 数据契约同族：与看板一并收敛） |
| `stepby-vue/src/views/report/designer/chartOption.ts` | `pickLabels` 与 `pickValues` 各自过滤后按索引拼回：任一行数值非有限或标签为空即数组错位——bar/line 把后一行数值挂到前一行类目；pie 因长度不等返回 null 整图消失；`Number(null)`/`Number('')`/`Number(' ')` = 0、`Number(true)` = 1，缺失值被画成真实 0/1 | 确认真实缺陷（P1 可视化正确性：静默造数与错位） |
| `stepby-vue/src/views/report/designer/canvasLayout.ts` | `clampSpan(raw)` 与 `sanitizeChart` 的 `datasetId` 直接用 `Number(raw)`：`true` 变成 1 被当成合法 datasetId、`[12]` 变成 12、浮点 `1.5` 前端放行而后端 `as_i64` 拒绝保存、空串/null 变 0 后按档位落到 8 | 确认真实缺陷（P2 输入归一：脏 JSON 穿过形态校验） |
| `stepby-vue/src/views/system/file/index.vue::beforeUpload` | 扩展名取 `file.name.split('.').pop()`：裸文件名 `pdf` 与隐藏文件 `.pdf` 均被判成合法扩展名；MIME 校验只用 `acceptMimeSet.has(baseType)` 判「属于任意允许 MIME」，与注释「扩展名 → MIME 映射精确匹配」相反，`evil.pdf` 报 `image/png` 或 `photo.png` 报 `application/pdf` 都放行 | 确认真实缺陷（P2 输入校验：跨类型伪装与服务端白名单口径不一致） |
| 相邻候选已核查 | 其余 `report_dataset_service` 字段：`dashboard_name`/`layout_json` 必填，`dashboard_code` 更新时不写；dataset 页编辑表单显式回填 `remark`/`status`；全站 `split('.').pop()` 仅剩生成器预览的展示扩展名（非上传校验） | 不扩大修改面；仅收敛上述确证缺陷 |

## 2. 缺陷取证

- 看板备注丢失路径：`report/designer/index.vue::handleSave` 的载荷是 `{ dashboardId, dashboardCode, dashboardName, layoutJson, status }`，没有 `remark` 字段；`DashboardUpsertDto.remark` 带 `#[serde(default)]` 反序列化为 `None`；`save_dashboard` 更新分支直接 `am.remark = Set(dto.remark)`，结果任何带备注的看板经设计器保存一次就永久清空备注。status 同理：API 调用只提交布局且未带 status 时 `unwrap_or_else` 落 `"0"`，把停用看板改回启用且不报错。
- 数据集同族路径：`DatasetUpsertDto.status/remark` 均为可选字段，`edit_dataset` 更新分支仍写 `dto.status.unwrap_or_else(|| "0")` 与 `Set(dto.remark)`；调用方只改 `sql_template`/`dataset_name` 时丢备注、解锁停用数据集。
- 图表错位路径：`rows = [{ day: 'A', cnt: 5 }, { day: 'B', cnt: 'bad' }, { day: 'C', cnt: 7 }]` 时旧实现得到 `xAxis.data = ['A','B','C']`、`series.data = [5,7]`，第二根柱子被画成 B=7、C 无数据；`pie` 因 `labels.length !== values.length` 直接 `return null`，一点坏值整图空态；`null`/`''`/`true` 过去分别变成 0/0/1 进入图表。
- 布局强转路径：`parseLayout({ charts: [{ datasetId: true }, { datasetId: [12] }, { datasetId: 1.5 }] })` 过去全部通过：`Number(true) === 1`、`Number([12]) === 12`、`Number(1.5) === 1.5`（前端存得下，后端 `as_i64` 拒绝保存返回 400），用户在设计器里能加卡片但保存才报错；`clampSpan(true)` 过去落 8 而不是缺省 12。
- 上传伪装路径：`file.name = 'pdf'`（无点裸名）时 `split('.').pop()` 返回 `'pdf'` 命中白名单；`'.pdf'` 返回 `'pdf'` 同样命中；MIME 检查只验证 `file.type` 在 `acceptMimeSet` 中，`evil.pdf` 携带 `image/png` 仍通过，与扩展名白名单要防的类型伪装目标不一致。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在设计器保存载荷补 `remark: current.remark` | 前端把读到的 remark 原样回传 | 不采用：只覆盖设计器一条链，API/脚本/旧前端仍会清空；且列表不带详情时 `current.remark` 也可能缺失 |
| B. 后端看板/数据集编辑都改为「未传保留现值、显式空串可清空」（采用） | 更新前快照 `existing_status`/`existing_remark`，`dto.status.unwrap_or(existing_status)`、`dto.remark.or(existing_remark)`；新建仍默认 `0` | **采用**：与 b555 字典部分更新语义一致；不新增迁移、不改变全量调用方（它们显式传值）语义，单测可直接证伪 |
| C. 改用 PATCH DTO 区分「字段缺失」与「显式 null」 | 引入 `Option<Option<T>>` + `serde_with` | 不采用：改动 DTO 与全部调用方/文档序列化契约，收益仅是区分显式 null 与未传；显式空串已可清空备注，超出本轮风险预算 |
| D. 图表合成分别 `pickLabels`/`pickValues` 后按相同长度截断 | `min(labels.length, values.length)` | 不采用：长度相等但行已错位时截断仍会把错值画给错类目，是治标不治本 |
| E. 抽按行成对提取 `pickPairs` + 严格数值转换（采用） | 每行同步判标签非空与数值有限，成对进结果；`null/undefined/空串/空白/布尔/对象` 不再转数字，数字串 trim 后有限才接受；bar/line/pie 共用 | **采用**：对齐与缺失语义从根上收敛；gauge/stat 明确定义为「首行」而非「首个有限值」，坏首行显示空态而不是跳到下一行/造 0 |
| F. 布局清洗继续用 `Number()` 只补 NaN 判断 | 在 `sanitizeChart` 追加 `Number.isFinite` | 不采用：放行布尔/数组/浮点，仍会在保存期被后端拒绝；必须与后端正整数语义同尺 |
| G. 抽取 `toFiniteNumericInput`/`toPositiveInt` 并拒绝非数/布尔/空串/非正/非整数（采用） | `clampSpan` 按数字或数字串解析，非法/非正回退 12；`datasetId` 只收正整数（含数字串），与后端 `as_i64 > 0` 对齐 | **采用**：脏 JSON 清洗与后端校验一致 |
| H. 文件页继续本地 `split` 判断，仅补隐藏文件特例 | 在页面里打补丁 | 不采用：与 b555 `uploadPolicy` 分叉且漏掉 MIME 映射；下一处上传页仍会写错 |
| I. 扩展 `uploadPolicy`：`fileExtensionOf` + `isMimeTypeCompatible`，页面接线并加接线守卫（采用） | 扩展名沿用 `isAllowedFileExtension`；MIME 空值放行，非空时必须等于扩展名映射的期望 MIME；补纯函数测试与页面接线静态守卫 | **采用**：单源判据 + 可证伪测试，页面无法回退成局部手写 |

## 4. 落地

### F1 后端子项 A：看板/数据集编辑部分更新保护（`src/service/report_dataset_service.rs`）

- `save_dashboard` 更新分支：进入 `m.into()` 前保存 `existing_status` 与 `existing_remark`；`am.status = Set(dto.status.unwrap_or(existing_status))`、`am.remark = Set(dto.remark.or(existing_remark))`。新建分支保持未传 status 默认 `"0"`。
- `edit_dataset` 更新分支：同样保存 `existing_status` 与 `existing_remark`，接 `unwrap_or(existing_status)` 与 `or(existing_remark)`；新建分支保持默认 `"0"`。
- 新增两条 `#[tokio::test]`（基于 `migrated_db()` 全量迁移隔离库）：
  - `dashboard_save_preserves_omitted_status_and_remark`：新建缺省状态落 `0`；新建停用+备注；部分更新保留状态 `1` 与备注；显式 `status: "0"`+`remark: ""` 启用并清空备注。
  - `dataset_edit_preserves_omitted_status_and_remark`：新建停用+备注；只改名称/SQL 且省略可选字段保留状态 `1` 与备注；显式 `status: "0"`+`remark: ""` 启用并清空。

### F2 前端子项 A：图表按行对齐与严格数值转换（`src/views/report/designer/chartOption.ts`）

- 新增内部 `toFiniteNumber(raw)`：仅有限 `number` 或 trim 后非空且 `Number()` 为有限数的字符串；`null`/`undefined`/空串/空白/布尔/对象/数组一律返回 `null`，杜绝 `Number(null/''/true)` 的 0/1 造数。
- 新增 `toLabel(raw)`：`null`/`undefined`/纯空白视为空标签；新增 `pickPairs(rows, labelField, valueField)` 逐行成对校验后返回 `{ label, value }[]`。
- `buildChartOption`：
  - bar/line 改用 `pickPairs` 同源生成 `xAxis.data` 与 `series[0].data`，空则返回 null；
  - pie 改用 `pickPairs` 逐行生成 `{ name, value }`，单行坏值只跳过该行，不再整图判空；
  - gauge 改为取 `rows[0][valueField]` 经 `toFiniteNumber`，首行缺失/无效返回 null；
  - `pickValues`/`pickLabels` 保留导出但同步采用严格转换（筛选口径不倒退）；
  - `buildStatValue` 改为首行严格转换，缺绑定或首行无效返回 null（不再跳到后面的有限值或造 0）。

### F3 前端子项 B：布局清洗数值归一（`src/views/report/designer/canvasLayout.ts`）

- 新增 `toFiniteNumericInput(raw)`：仅接受有限数字或 trim 后非空且可转有限数的字符串；布尔/数组/对象/null/空串返回 null。
- `clampSpan`：解析失败或 `<= 0` 回退缺省 `12`；正数按最近合法档位取，超出上界取 `24`。
- `sanitizeChart`：`datasetId` 改用 `toPositiveInt`（有限正整数，允许数字串，拒绝布尔/数组/浮点/0/负/空串），与后端 `as_i64 > 0` 同口径；无有效 datasetId 的卡片丢弃。
- `canvasLayout.test.ts` 新增 1 条 clampSpan 脏值用例与 1 条 parseLayout datasetId 形态用例，并补充图表对齐测试 4 条。

### F4 前端子项 C：文件管理页扩展名与 MIME 精确匹配（`src/utils/uploadPolicy.ts`、`src/views/system/file/index.vue`）

- `uploadPolicy.ts` 新增 `fileExtensionOf(fileName)`：统一小写扩展名提取，裸名/隐藏文件（点在开头）/尾点返回空串；`isAllowedFileExtension` 改为复用该函数，去掉重复实现。
- 新增 `isMimeTypeCompatible(fileName, mimeType, expectedByExt)`：浏览器未提供 MIME（空/undefined）放行；有 MIME 时扩展名必须有映射且去掉 `; charset=...` 后必须与期望 MIME 精确相等，只属于集合的其它类型一律拒绝。
- `views/system/file/index.vue::beforeUpload`：删除 `split('.').pop()` 与 `acceptMimeSet.has`，接入 `isAllowedFileExtension(file.name, extOptions)` 与 `isMimeTypeCompatible(file.name, file.type, extToMime)`，两处拒绝仍 `modal.msgError(t('file.tip.unsupportedType'))`。
- 测试：`uploadPolicy.test.ts` 新增 3 条（`fileExtensionOf` 边界、MIME 精确匹配/错配、空 MIME/未知扩展名）；新增 `views/system/file/uploadPolicy.guard.test.ts` 2 条静态守卫（helper 接线、禁止 `split('.').pop()`/`acceptMimeSet.has`、两分支保留提示）。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib preserves_omitted_status_and_remark` | 2 passed，0 failed（新增看板/数据集部分更新回归） |
| 后端 `cargo test --lib report_dataset_service::tests::` | 19 passed，0 failed（含原有摘要/CAS/参数绑定/列探针等 17 条与新增 2 条） |
| 后端 `cargo fmt -- --check` | EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0，编译与检查零 warning |
| 前端 `npx vitest run src/utils/uploadPolicy.test.ts src/views/system/file/uploadPolicy.guard.test.ts src/views/report/designer/canvasLayout.test.ts` | 3 files / 32 tests passed，0 failed（uploadPolicy 8、file guard 2、canvasLayout 22） |
| 前端影响面 `npx vitest run src/utils/uploadPolicy.test.ts src/views/report/designer/canvasLayout.test.ts src/components/FileUpload/fileSizeGate.test.ts src/components/ImageUpload/policy.test.ts` | 4 files / 43 tests passed，0 failed（FileUpload/ImageUpload 共用 uploadPolicy 复跑通过） |
| 前端改动 7 文件 `npx eslint`、`npx prettier --check`、`npm run typecheck` | 均 EXIT=0 |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，完整 integration_tests 依赖该 fixture，沿用 b555 已记边界 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 可选字段部分更新 | 后端检索 `report_dataset_service.rs` 内 `unwrap_or_else(默认 0)`、`am.remark = Set(dto.remark)`、`status.unwrap_or` | 看板与数据集两处编辑/保存分支均已改为保留现值；新建两处仍默认 `"0"`；同文件其他 `remark` 写入仅新建路径，不存在第三个读改写口 |
| 图表数值转换/对齐 | 前端检索 `pickValues`、`pickLabels`、`Number(r[`、`buildStatValue`、`buildChartOption` | 仅 `report/designer/chartOption.ts` 一处合成实现；调用方 `ChartCard.vue` 只读结果；测试覆盖 bar/line/pie/gauge/stat 全类型，无第二套过滤后按索引拼回的逻辑 |
| 布局数值强转 | 前端检索 `report/designer` 与 `canvasLayout.ts` 的 `Number(`、`parseInt(` | `clampSpan`/`sanitizeChart` 已统一走 `toFiniteNumericInput`/`toPositiveInt`；`sanitizeParams` 原本已拒绝非有限数与非标量，无 `Number(raw)` 残留 |
| 上传扩展名判定 | 前端检索 `split('.').pop()`、`isAllowedFileExtension`、`acceptMimeSet` | 文件管理页已删除本地 `split`/`acceptMimeSet` 判据并接入 helper 守卫；其余命中为 `IconSelect`/生成器预览的展示用路径拆解，不承担上传准入；全站上传入口统一走 `uploadPolicy` |
| MIME 校验 | 前端检索 `file.type`、`file.type.split`、`isMimeTypeCompatible` | 仅文件管理页存在浏览器 MIME 断言，已改为扩展名映射精确匹配；FileUpload/ImageUpload/Editor 走扩展名白名单+服务端/魔数校验，无同族「集合命中即放行」的第二处 |

## 7. 已知边界

- 看板/数据集更新仍无法区分「字段未出现在 JSON」与「显式传 null」：两者反序列化都是 `None`，均按未传保留现值；需要清空备注请传空串。这与 b555 字典口径一致，未引入 `Option<Option<T>>` 序列化契约变更。
- `edit_dataset` 更新分支不修改 `dataset_code`（与原实现一致）；本轮只收敛 `status`/`remark` 部分更新语义，不改变唯一键与软删约束。
- 看板新建仍以操作者租户归属（`operator_tid`）写入且 `status` 未传默认 `"0"`；`save_dashboard` 的 CAS 与审计事务语义未改，新增测试覆盖正常写路径，不替代集成套件的并发 CAS 场景。
- 图表严格数值转换只接受有限数字与十进制可解析数字串（`Number(trimmed)`），不接受 `true/false`/空串/null；字符串 `'0x10'` 等 `Number()` 可解析值仍按有限数处理，未额外限制进制字面量。
- gauge/stat 明确取首行：单行聚合 SQL 是推荐口径；若数据集返回多行，gauge/stat 不会自动求和或取首个有效行，请用聚合查询/配合 table 图表展示明细。
- `isMimeTypeCompatible` 仅在浏览器提供 `file.type` 时生效；空 MIME 交由扩展名白名单与服务端裁决。部分系统对 `.docx`/`.xlsx` 上报非标准 MIME（如 `application/octet-stream`）会被拒，这是精确匹配的预期严格面，可让用户改选或由后端按魔数兜底。
- 本轮按每十轮全量测试约定仅跑变化面/影响面测试；无数据库迁移、路由或依赖变更。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `399a7f0436daec796d9c6a3ff9bfcaffc021da33`、后端 `bed2a08d6251b18a5128f90585c7c3e69e0db357`、前端 `f52ce6d111393342258cb4bac3bd012cc0f72cb7`。
- 后端代码提交 `2bd680f8328127d547a929dba6371eb6c1d88e61` `fix(backend,b556): preserve omitted dashboard and dataset status and remark on edit`（1 文件 +174/−4）。
- 前端代码提交 `4c853f55cd8d9605c0fb4d02842a35fc51c638a7` `fix(frontend,b556): align report chart rows and harden upload MIME and layout sanitization`（7 文件 +308/−40；pre-commit 钩子对 7 个文件执行 `eslint --fix` 与 `prettier --write` 成功，提交后复跑变化面 vitest 32 passed）。
- 悬挂提交审计：提交前只读审计 43 枚无新增（EXIT=0）；前端提交产生 1 枚 lint-staged 自动备份 `13bef441de3b936f8c8972423f2b6f58935c8eee`。按树哈希尺核对：`13bef44^{tree}` 与 HEAD `4c853f5^{tree}` 逐字符相同（`52e81006fb6578d3931bbf27856ddebca7e46704`），`git diff --name-only 13bef44 HEAD` 为空 ⇒ 无独有内容缺失；以旧归档 tip `b8cf807bf6a0ac2b61d74d2a86f95a4e6fac696d` 与备份枚为父生成包装 `1f49a3eb416cb245eef7d8db61174e6718c00a0c`（tree=HEAD^{tree}）并前移 `refs/archive/lint-staged-backups`，两枚 `merge-base --is-ancestor` 核对通过。证据已写入 dispositions，`--update-baseline` 后 archived 段由 369 增至 370，只读审计维持 43 枚 EXIT=0。
- graphify 已执行 `graphify update . *> _b556_graphify.log`（EXIT=0）：增量重提取 22/2755 个扫描文件，重建 45853 nodes / 95640 edges / 1723 communities（b555 为 45823 / 95563 / 1667）；保留 402 saved labels，260 communities 按 hub 重命名；warning 仍为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`、1 个 `uploadPolicy.test.ts` 无可提取符号；`graphify-out` 已被 ignore，不纳入提交。
- 文档门禁（`python scripts\run-gates.py --only doc --log _b556_docgate1.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 194s，EXIT=0；docgate 172.1s、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum 全 PASS）。
- 11 项手工守卫逐项运行并打印 EXIT：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py` 全部 EXIT=0（日志 `_b556_guard_*.log`）。
- 根仓首提交 `12607b46f2e334e221e5da608bb4f0c2e0fb3e07` `docs(b556): record report partial-update, chart alignment and upload guard fixes`（本台账、`CHANGELOG.md`、悬挂基线归档登记与两个子模块指针）。
- 收尾文档门禁（`_b556_docgate2.log`）：**PASS 7 / FAIL 0 / UNRUN 0**；收尾 11 项手工守卫逐项 EXIT=0（日志 `_b556_guard_final_*.log`）；终态以根仓最终文档提交为准。

## 9. 文件清单

- 修改：`stepby-axum/src/service/report_dataset_service.rs`
- 修改：`stepby-vue/src/utils/uploadPolicy.ts`
- 修改：`stepby-vue/src/utils/uploadPolicy.test.ts`
- 修改：`stepby-vue/src/views/report/designer/chartOption.ts`
- 修改：`stepby-vue/src/views/report/designer/canvasLayout.ts`
- 修改：`stepby-vue/src/views/report/designer/canvasLayout.test.ts`
- 修改：`stepby-vue/src/views/system/file/index.vue`
- 新增：`stepby-vue/src/views/system/file/uploadPolicy.guard.test.ts`
- 新增：`docs/optimization/quality-batch-556-2026-12-17.md`
- 修改：`CHANGELOG.md`