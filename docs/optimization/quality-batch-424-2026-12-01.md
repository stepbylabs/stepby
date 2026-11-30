# 质量批次 424（2026-12-01 · 变化面轮）

> 承接 b423。本轮从"导出内容"这一**从未被真机校验过**的面上切入：b422 只断言过
> `/system/flow/export` 的**文件名**，导出端点的**内容**（过滤有没有进 SQL、字段选择
> 有没有真生效）此前零覆盖。深审过程中立项一处真实缺陷（字段选择部分未命中静默少列）。

## 一、本轮立案

| # | 缺陷 | 取证 | 判定 |
|---|---|---|---|
| 1 | **导出 `fields` 部分未命中时静默丢列**：只有"全部未命中"报 `fields_empty`，部分未命中被 `filter_map` 丢掉 | 真机（修复前）：`POST /monitor/operlog/export` + `fields=operTime,bogus_col` ⇒ **200**，表头只剩 `['操作时间']`——用户勾了 2 列、拿到 1 列，没有任何提示 | 缺陷。导出是异步落盘，用户很难对比出少了哪一列；同一条契约在"全错"上 400、在"错一个"上静默，正是本仓反复记过的**"两份严格度必漂"**形态。前端 `ExportDialog` 的字段清单与后端 `ExcelColumn.key` 一旦漂移一项，症状就是这个 |

## 二、修法（全部真实现）

| # | 落点 | 做法 |
|---|---|---|
| 1 | `stepby-axum/src/common/excel.rs`（`build_xlsx_inner`） | 选列时收集未命中项：**任一项未命中即 400**，文案 `error.excel.fields_unknown` 点名未知 key（`%{fields}`）。命中项顺序、去重、旧中文表头名兼容三条既有语义都不变；`fields` 为 `None`/空数组仍是"全部列"（`export_blank_fields_keep_all_columns` 继续绿） |
| 1 | `stepby-axum/locales/{zh-CN,en-US}.yml` | 新增 `error.excel.fields_unknown` 双语文案（说明"未知字段不再静默少列"） |
| 1 | `stepby-axum/src/common/excel.rs`（测试） | `build_xlsx_inner_field_selection_and_errors` 三处加强：全未命中改点名 `nope`；**部分未命中**必须 400 且**只点名未知项**（`driftedKey` 在、`userName` 不在）；已知列单独导出仍成功且表头恰 1 列 |

## 三、同类横向检索

| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ① 同判据 | `fields_empty`（"未命中"的严格度） | 生产面 1 处（`excel.rs::build_xlsx_inner`）。现在两条分支同一严格度：全未命中 → `fields_unknown`（点名）或 `fields_empty`（列集为空）；部分未命中 → `fields_unknown`。`fields_empty` 仍保留给"端点本身没有列"的退化情形，不是死代码 |
| ② 同入口 | `export_to_excel_with_fields(` 全部 16 个调用点 | 逐个核对 `fields` 来源：**只有 `sys_oper_log_handler` 传用户可选 `fields`**（来自 `ExportDialog`），其余 15 处传 `None` ⇒ 本轮改动对它们**零行为变化**。`export_to_excel(` 便捷封装内部传 `None`，同样不受影响 |
| ③ 同渲染分支 | 前端"勾选字段 → 下载"链路 | 全仓只有 1 个页面接 `ExportDialog`（`views/monitor/operlog/index.vue`）。逐项比对它的 11 个 `field` 与后端 11 个 `ExcelColumn.key`：**完全一致**（operId/title/businessType/requestMethod/operName/operUrl/operIp/status/errorMsg/operTime/costTime）⇒ 今天的用户路径不会撞上 400；将来任一侧漂移会立刻 400 并点名，而不是静默少列 |
| ④ 共享工具全部调用方 | `_xlsx_rows`（探针新增的 xlsx 解包） | 新工具，唯一调用方是 `cmd_exportfilters`。解包失败**不当空表**：返回 `{"error": ...}` 并让断言红（"扫不到"不能读成"没问题"） |

## 四、验证

| 项 | 结果 |
|---|---|
| `common::excel::` 测试组 | **22 passed**（含改强的三处断言） |
| 真机 `exportfilters`（新增，只读不造数） | 见 §五 |
| 变异 | 去掉"部分未命中即 400"分支 ⇒ 断言红（`status=200`）；见 §五 实测 |
| 静态门禁 / 全量 libtest / clippy | 见 §五 |

## 五、提交

- `stepby-axum` **7fb9aae**（3 文件，+49/-5）：字段部分未命中改 400 点名 + 双语文案 +
  测试三处加强。
- 根仓 **1837f42**（5 文件，+250/-2）：探针第 17 子命令 `exportfilters`、TESTING 16→17、
  CHANGELOG、本台账。
- `stepby-vue` 本轮无改动。
- 悬挂：本轮 `stepby-vue` 无改动 ⇒ lint-staged 未触发；审计"合计 27 枚 = 基线、
  无新增不可达提交"。

## 六、本轮验证数字

- 全量 libtest：**2968 passed / 0 failed / 1 ignored**（486.62s；与 b423 同数——
  本轮是把既有用例改强，未新增用例）。
- `cargo fmt -- --check` 0；`clippy --all-targets --all-features -- -D warnings` 0。
- `common::excel::` 测试组 **22 passed**。
- 真机探针 `all`（17 子命令）：**236 PASS / 0 FAIL**，`EXIT=0`（b423 为 225，+11）；
  `exportfilters` 单跑 11/11，含修复后 `fields` 未知列名实测 **400**（修复前 200 + 少一列）。
- 变化面静态门禁：**22 / 22 PASS**。
- `test-data-audit`：**全部判据为 0**（残留清理 35 行后，等静默 12 分钟再判）。
- 变异：`if !unknown.is_empty()` → `if false && …` ⇒ `build_xlsx_inner_field_selection_and_errors`
  在「部分未命中必须拒绝而非静默少列」处转红（src\common\excel.rs:659）；还原后 1/1 绿。
