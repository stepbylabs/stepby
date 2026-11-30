# 质量批次 b422（2026-12-01）

> 节奏：变化面轮（b421 已跑全量 libtest 2963 passed）。本轮承接 b421 末尾明示的遗留项
> ——「导出文件名仍是 ASCII 基名」——并把它一路打通到前端，顺带补上 429 限流窗口的自我
> 说明（见 §五）。

## 一、立案（回码 + 真机取证）

| # | 缺陷 | 取证 | 根因 |
|---|------|------|------|
| 1 | **16 条 xlsx 导出的下载文件名与工作表名不同源**：中文用户下载到 `flow_doc.xlsx`，打开后工作表却叫「审批单据」 | 真机 `POST /system/flow/export`：`download-filename: flow_doc.xlsx`，而同一响应体的工作表名来自 `crate::tr!("excel.sheet.flow_doc")` = 「审批单据」 | 两处各写一份名字：第一实参是 `tr!` 本地化文案，第二实参是手写 ASCII 基名（`oper_log` / `flow_doc` / `ai_chat_history`…）。b421 只补了缺失的 `.xlsx` 后缀，**同源问题还在**——而「同一件事两份派生」正是本仓反复出问题的形态 |
| 2 | **前端把服务端的本地化文件名丢掉了**：`utils/request.download()` 只用调用方自己拼的 `operlog_<时间戳>.xlsx` | 回码：b365 起后端 8 个下载构造点统一写 `download-filename`（percent-encoded），第 119-121 行注释明写「SPA 的下载通道只读这个自定义头」；但同文件 `download()` 的实现 `.then(data => saveBlob(blob, filename))` **从未读过该头**（只有 `plugins/download.ts` 那一条旧通道读它） | 又一个「写了没接线」，这次断在前端：后端把文件名做到响应头里，导出页却仍用自己拼的兜底名 ⇒ 本地化文件名对 SPA 用户永远不可见 |

**判为"非缺陷"的一项（附理由）**：服务端文件名不带时间戳（前端兜底名带）。是否加时间戳属产品口径：
浏览器对同名下载会自动加 `(1)`，而服务端加时间戳会让 `importTemplate` 这类固定名也变长——
本轮取「服务端名无时间戳 + 前端仅在无显式名时采用服务端名」，把冲突交给浏览器处理。

## 二、修法（全部真实现，无占位）

| # | 落点 | 说明 |
|---|------|------|
| 1 | 16 处导出调用（14 个文件） | 第二实参改成与第一实参**同一个** `crate::tr!("excel.sheet.*")` 表达式——复用既有 17 个 `excel.sheet.*` 键，**不新增 i18n 键**。于是文件名 = 工作表名 = `Content-Disposition` 三者恒等；中文环境回 RFC5987（`filename*=UTF-8''%E5%AE%A1…`），英文环境回 `Approval Documents.xlsx` |
| 1 | `common/excel.rs` 测试模块 | 形状锁 `export_filename_is_the_same_localized_text_as_sheet_name`：扫 `src/handler` + `src/ai` 生产码，对**每个** `export_to_excel*` 调用按**括号配平**取顶层实参，断言第 1、2 实参逐字相等且都是 `tr!("excel.sheet.*")`；采集面下限 16 个调用点。锁的是"逐调用点比对"而不是"某字符串出现 32 次"——新增导出端点自动受约束 |
| 2 | `utils/request.ts` 响应拦截器 | blob 分支把 `download-filename` **解码**后挂到 Blob 的 `_filename`（与既有 `_truncated` 同一侧道机制，解码失败不覆盖、不把下载变失败） |
| 2 | `utils/request.ts` `download()` | 第四参数新增 `preferServerName?: boolean`（从 axios 配置里解构剥离，不转发）：为真且响应带 `_filename` 时用服务端名做保存名 |
| 2 | `composables/useCrudTable.ts` | `handleExport` 区分「页面显式给名」与「只是兜底名」：前者传 `preferServerName: false`（`handleExport('x.xlsx')` 契约不变），后者传 `true` ⇒ 14 个接入页自动获得本地化名 |
| 3 | `scripts/realtime_probe.py` | `Ctx.http` 新增 `extra_headers` 参数；`flow` 子命令补英文 locale 断言（`Accept-Language: en-US` ⇒ `Approval Documents.xlsx`），顺带证明 i18n 的 task-local 在 `spawn_blocking` 前后没丢——导出是唯一跨阻塞任务边界取文案的链路 |
| 4 | `scripts/realtime_probe.py` 新增 `delete_tolerating_throttle` | 收尾 `DELETE` 撞全局令牌桶（429）时轮询重试到窗口恢复（最长 120s），404 视同"目标已不存在"。**只用于 DELETE**：删除是幂等的（再删一次得 404，不会产生重复副作用）；业务写入不许这样重试（可能重复建单）。接入 backup / notice / flow 三处关键收尾 |

## 三、同类横向检索（铁律 3，四维逐项）

| 维度 | 检索键 | 命中点 | 判定 |
|------|--------|--------|------|
| ① 同一判据（文件名 ⊇ 工作表名） | `export_to_excel` / `export_to_excel_with_fields` 全部调用点 | 16 处 / 14 文件（ai、flow、alert、config、dict×2、job、job_log、logininfor、operlog、post、rate_limit、role、user、web_hook×2） | 全部改为同源表达式；形状锁逐点比对，变异任一处置回 ASCII 基名即红 |
| ② 同一入口（`download-filename` 的**消费方**） | `download-filename` 全仓引用 | 产出侧 8 个构造点（b365 已收口）；消费侧 2 个通道：`plugins/download.ts`（早就在读）、`utils/request.download()`（**本轮补**）；另有 `process.env` 无关的 `common_handler` 下载通道 | 除 request.download 外无第三处缺口；`api/system/*` 里直连 blob 的两个端点（归档 JSONL、备份下载）走的是自建保存名，与服务端名无关，不改 |
| ③ 同一渲染分支（导出按钮的 14 个页面） | `handleExport(` 调用点 | 14 页共用 `useCrudTable.handleExport`；另有页面显式传名（`handleExport('x.xlsx')`） | 两类语义都在本轮显式区分（`explicitName`），`useCrudTable.test.ts` 三处断言补上第四实参把契约钉住 |
| ④ 共享工具 | `Ctx.http` 签名 / 收尾删除路径 | 14 个子命令全部经它发请求 | 新增参数为**可选且默认空**，既有调用零改动（探针 `all` 14 子命令全跑通即为证） |

## 四、判据与变异（可证伪）

| 变异 | 预期 | 实测 |
|---|---|---|
| `sys_user_handler` 的用户导出改回 ASCII 基名 `"user"` | 形状锁转红并点名文件 | `FAILED`：`src/handler/sys_user_handler.rs: 下载文件名必须与工作表名同源（同一个 tr! 表达式）…` |
| 还原后复跑 | 绿 | `export_filename_is_the_same_localized_text_as_sheet_name ... ok`（`excel::tests` 全组 22 passed） |
| 前端：显式名场景不传 `preferServerName` | 保存名仍是页面给的 | `request.download.test.ts` 两条 + `useCrudTable.test.ts` 93 passed（含"显式覆写不被夺权"） |
| 真机 zh / en 双语 | 文件名随之切换 | zh：`download-filename` 解码 = `审批单据.xlsx`，`Content-Disposition` 带 `filename*=UTF-8''%E5%AE%A1%E6%89%B9…`；en：`Approval Documents.xlsx` |

## 五、验证（含一次"环境即噪声"的记录）

- `cargo fmt --check` 0；`clippy --all-targets --all-features -D warnings` 0。
- `excel::tests` 22 passed（含新锁）；全量 libtest 见收口日志。
- 前端 `vue-tsc --noEmit` 0；`request.download.test.ts` 10 passed；`useCrudTable.test.ts` **93 passed**。
- 真机探针 `all`（14 子命令）见 `_b422_probe.log` / `_b422_probe.json`。
- 真机探针 `all`（14 子命令）：**198 PASS / 0 FAIL / 0 WARN**，退出码 0。
- **一次假红与随之落地的工具修复**：连续跑探针（`flow` → `all`）时整轮出现 11 处
  `429 请求过于频繁`（ws 2 / gen 3 / flow 4 / report 1 / soak 1），连"造数用户创建"都被挡；
  紧接着复跑又在 backup 收尾的 `DELETE` 上 429 ⇒ **本轮备份没删掉**（造数不清理会变成下一轮的
  `testdata` 残留判红）。限流是产品既定防抖、不是缺陷，但"收尾因限流失败就放任残留"是工具缺陷：
  已加 `delete_tolerating_throttle`（仅 DELETE 重试，见 §二.3）。隔窗口复跑全绿。

## 六、观察项（非挂账，均已有明确结论）

- 业务**写入**（POST/PUT）遭遇 429 仍如实报 FAIL：重试可能重复建单/重复导出，宁可报红也不制造假绿。
  仅 DELETE 做了退避重试（幂等）。
- 服务端导出文件名不带时间戳（见 §一 末段的产品口径说明）：同名下载由浏览器加 `(1)` 收口。

## 七、提交

- `stepby-axum` **8f63b77**（15 文件，+126/-16）：16 处导出文件名与工作表名同源 + 形状锁（括号配平取参、采集面下限 16）。
- `stepby-vue` **269e08a**（4 文件，+87/-9）：拦截器挂 `_filename` + `download()` 的 `preferServerName` + `handleExport` 区分显式/兜底名 + 两组测试。
- 根仓 **5ab4de8**：探针 `extra_headers` / 英文 locale 断言 / `delete_tolerating_throttle`、TESTING、CHANGELOG、本台账。
- 悬挂处置：lint-staged 产生 WIP stash `d6ca04e`（tree == HEAD 整树、diff 空）⇒ 并入归档链（链尾 `85706aa`）、逐枚证据写入 dispositions、基线已更新；复跑 27 枚 = 基线。
