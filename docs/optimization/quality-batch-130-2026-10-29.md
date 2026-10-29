# 质量批次 b130 — 「批量」只有一种语义：幂等入参 + 整批原子（2026-10-29）

- 轮次档位：**全量轮**（每十轮一次；上一轮 b129 为增量轮）
- 施工面：`stepby-axum`（新建 1 个公共件 + 改 9 个服务 + 1 个重试体、i18n 两条）
- 前端：零改动（缺陷全在后端批量语义；前端只消费统一错误契约）

## 1. 立项：两个"批量"缺陷，一个形状两种表现

### 1.1 承接 N-129-A（b129 §1.3 已登记、本批收口）

b129 在盘"批量删除"时立过一条负结论与一条真缺陷：

- 负结论：**"删除不存在的 id 返回成功"不是缺陷**（幂等 DELETE 语义，目标状态已达成，用户刷新后看到的结果与成功一致）；
- 真缺陷：**用"原始列表长度"当分母判断缺失**。真机取证（b130 复现，探针 `tests/e2e/_tmp/probe-b130-batch-delete.mjs`）：

  ```text
  POST   /system/msg/channel            → 200，channelId=735
  DELETE /system/msg/channel/735,735    → 404 {"msg":"消息渠道不存在"}   （而 735 就在库里）
  GET    /system/msg/channel/735        → 200                            （零删除）
  ```

  同一个**真实 id 写两遍**是完全合法的幂等请求（前端勾选后重复拼参、脚本重试、`?ids=` 拼接、幂等重放都会出现），得到的却是"不存在"，**用户无法自行修复**——只能改客户端。9 处服务同形：

  | # | 站点 | 长度比较的写法 |
  |---|---|---|
  | 1 | `sys_dict_service::delete_dict_types` | `models.len() != dict_ids.len()` |
  | 2 | `sys_msg_service::delete_channel` | `existing.len() != channel_ids.len()` |
  | 3 | `sys_msg_service::delete_template` | `existing.len() != template_ids.len()` |
  | 4 | `sys_msg_service::delete_send_logs` | `existing.len() != log_ids.len()` |
  | 5 | `sys_notice_service::delete_notice` | `existing.len() != notice_ids.len()` |
  | 6 | `sys_oauth_service::delete_providers` | `existing.len() != provider_ids.len()` |
  | 7 | `sys_report_service::delete_report` | `existing.len() != report_ids.len()` |
  | 8 | `sys_report_service::delete_sub` | `existing.len() != sub_ids.len()` |
  | 9 | `gen_table_service::delete_tables` | `existing.len() != table_ids.len()` |

  第 10 处是 `scim_group_service::admin_batch_delete`，b127 已经做对（一个事务内先全量校验再统一拆除），但它用的是**手写 `Vec::contains` 的 O(n²) 去重**——同一个语义的第二份实现，本批一并收口。

### 1.2 新立案 N-130-A：批量重试的"静默部分成功"

`sys_msg_service::retry_loaded_logs` 把渠道解析（`find_by_code`）写在**投递循环内**，`?` 上抛：

- 批内第 3 条的渠道已被删除 ⇒ 前 2 条**已经真实投递出去**（`dispatch` 不可回滚），接口却回 404 且不返回 `processed`；
- 用户看到"失败"，实际发出了两条短信/邮件；他无法判断哪些发出去了，**重复重试就会重复投递**。

这比整批拒绝坏得多：整批拒绝是"什么都没发生"，部分成功是"发生了但没人知道"。

### 1.3 判定口径（先定义什么才算缺陷，避免"顺手改一切"）

1. **入参归一必须发生在判断之前**：去重放在校验之后等于没做（分母已经按原始长度算过）；
2. **整批原子性不得被去重破坏**：`{真实 id},{不存在的 id}` 仍必须 404 且**零删除**（b127 立的语义）；
3. **副作用（外部投递）之前必须完成整批前置校验**；前置失效的处理**按入口语义分档**（见 §2.2）；
4. **只有一份实现**：同一语义写两遍必然漂（b127 的 SCIM 手写版与九处逐字版就是两份）。

### 1.4 刻意不做的两件事（负结论也是交付物）

1. **不改错误文案**（"消息渠道不存在"不追加"缺失的是 735"）。原因有二：
   - 批量与单条共用同一句文案（`error.msg.channel_not_found` 在单条详情/删除/连通性测试三处都在用），拆成两句会把"单条"的语义也改掉；
   - 错误文案是 `oper-log-allowlist.json` 的**匹配输入**（实测 `"msg": "^报表不存在$"` 这类锚定条目存在），改文案必须同批重生成允许表——属另一批次的影响面。
   登记为 **N-130-B**（不在本批）。
2. **不给"删除不存在的 id"改成报错**：幂等 DELETE 是既有契约，b129 已立过负结论，本批不动。

## 2. 实施

### 2.1 公共件：`common::batch_ids::dedupe_preserving_order`（唯一实现）

新文件 `stepby-axum/src/common/batch_ids.rs`：`HashSet` 去重、保留**首次出现顺序**（O(n)）。

- 顺序必须保留：审计留痕与错误点名都按输入序给出；
- 9 处调用点一律写成 `let ids = dedupe_preserving_order(&ids);`——**结果遮蔽原名**，后续任何一处读 `ids` 都拿不到未去重的列表；
- SCIM 组的手写 O(n²) 版本换成这一份（语义等价：输入序 + 只拆一次）。

### 2.2 重试体：前置校验 + 两种失效策略

`retry_loaded_logs(logs, orphan_policy)` 分两段：**先整批解析渠道（纯读、零副作用）**，再进入认领与投递。渠道已消失的处理按入口分档，两个取值**刻意方向相反**：

| 策略 | 入口 | 语义 | 为什么 |
|---|---|---|---|
| `AbortBatch` | `retry_logs`（前端按 id 批量重试） | 任一行前置不成立 ⇒ 整批 404、**零投递**，消息点名是哪条记录 | 用户选了哪几条是他知道的；整批拒绝才可理解、可重试 |
| `FailRow` | `retry_pending`（调度器自选的待重试批次） | 失效行落**终态失败**（`status='1'` + `last_error` 写原因），其余行照常投递，返回值为"本轮处理条数"（含落终态的那条） | 那一行**永远投不出去**（渠道已删）。若让它整批失败，调度器每轮都在同一行上终止 ⇒ **待重试队列永不排空**（比部分成功更糟） |

两处细节各自有理由：

- **返回值计入落终态的行**：否则"一批全是死信"会打出 `0`，与"本轮无事可做"逐字节同形，而队列其实被清理过；
- **落终态写 `retry_count+1`**：让"这条被处理过"在数据面可追溯；`status='1'` 是既有终态，用户补建渠道后可手动「标记待重试」把它交回队列（`mark_pending_retry` 只认失败终态）。

### 2.3 判据

| # | 判据 | 形态 |
|---|---|---|
| 1 | `common::batch_ids::tests::dedupe_keeps_first_seen_order` | 纯函数边界（空 / 单元素 / 交错 / 全同 / `i64::MIN/MAX`） |
| 2 | `batch_delete_dedupes_before_existence_check` | **形状锁**：`src/service/**` 里每处 `existing.len() != ` / `models.len() != ` 都必须在同一函数体内、且在长度比较**之前**调用去重，且**结果遮蔽原名**；采集面 ≥45 文件（实测 51）、判定点 ≥8 处（实测 9） |
| 3 | `shape_lock_catches_both_directions` | 合成三向：没有去重 ⇒ 红（点名文件:行 + 函数名）；去重晚于判定 ⇒ 红；**去重了但没遮蔽原名 ⇒ 红**；合规形状不得误报 |
| 4 | `lock_reads_real_repository_files` | 采集面自证（读的是真实目录） |
| 5 | `test_msg_channel_batch_delete_dedupes_repeated_ids` | 集成三判：重复 id ⇒ 200 且行真删 / 真缺失混入 ⇒ 404 且零删除 / 对照组单 id 照常 200 |
| 6 | `test_dict_type_batch_delete_dedupes_repeated_ids` | 同上，覆盖 `models.len()` 命名的第二个接入面 |
| 7 | `test_msg_retry_batch_preflights_channels_before_any_delivery` | 集成：批内含渠道已删的记录 ⇒ 404 并点名该记录；**`retryCount` 仍是 0**（认领记号，证明投递循环一次都没进）；对照组单条重试 ⇒ `retryCount=1`（证明该记号可证伪） |
| 8 | `test_msg_retry_pending_fails_orphan_row_without_blocking_batch` | 集成：调度器批次里失效行落终态（`status='1'` + 原因含"渠道不存在"）、正常行照常认领、返回值为 2（1 投递 + 1 落终态） |

### 2.4 盘上变异（每条腿单独证伪）

| 变异 | 内容 | 实测结果 |
|---|---|---|
| A | 删掉 `sys_dict_service` 的去重行（回到缺陷形状） | 恰 1 条红，点名 `src/service/sys_dict_service.rs:677 函数 delete_dict_types`，其余 3 条绿 |
| B | 把 `retry_loaded_logs` 退回"渠道解析写在投递循环里" | 恰断在 `retryCount == 0`（实测 `left: 1 / right: 0`），即旧实现**真的**认领并投递了批内第一条 |
| C | 去重结果改成 `let _deduped = ...(&channel_ids)`（不遮蔽原名） | 恰 1 条红，点名 `src/service/sys_msg_service.rs:673 函数 delete_channel 去重后没有遮蔽原名` |
| D | 把 `retry_pending` 的策略从 `FailRow` 换成 `AbortBatch` | 恰 1 条红：`业务码应为 200（HTTP 404 Not Found）… {"msg":"发送记录 2 的渠道不存在，整批未投递"}`——即"调度器批次被单行卡死"的形状 |

四次变异均按"还原后 `diff -q` 逐字节一致 + `touch` 到当下"处理（Rust 侧不做 mtime 回拨，否则 cargo 会复用变异体的旧产物）。

## 3. 真机复验（修复后）

同一探针（自建夹具、自清理）在**重建并重启后的**后端上复跑：

```text
POST   /system/msg/channel                     → 200，channelId=737
DELETE /system/msg/channel/737,737             → 200 {"msg":"删除成功"}
GET    /system/msg/channel/737                 → 404   （行真的删掉了）
DELETE /system/msg/channel/737                 → 404   （清理：无残留）
```

与 §1.1 的取证逐字对照：**同一请求，修复前 404 + 零删除，修复后 200 + 真删除。**

## 4. 验证（全量轮）

**档位：全量轮。** 本批改了后端 9 个 service 的批量删除路径 + 公共件 `common::batch_ids` + 重试体两阶段化 + 4 条集成用例与 4 条单测 ⇒ 后端族全部重跑，浏览器三套件按"每十轮一次全量"口径整跑。

### 4.1 权威读数

| 面 | 读数 | 凭证 |
|---|---|---|
| `cargo test -j 4 --lib` | **1862 passed / 0 failed / 1 ignored**（177.10s）；`--list` 1863 = 1862 + 1 条 `#[ignore]` 活库方言 smoke | `/tmp/b130_libtest.log` |
| `-p migration` / `-p governance` | 12 / 24（电池内 `migtest` 1.1s PASS） | `b130_gates.log` |
| `vitest run` | **200 文件 / 1949 例** EXIT=0（前端本批零改动，仍复跑取数） | `/tmp/b130_vitest.log` |
| main（151 功能） | **1322 断言 / 1322 通过 / 0 失败 / 8 SKIP**，EXIT=0；会话 14:12:37–14:45:47Z；入口 `index-BdfOAVV2.js` / 161,886 字节，段首预检"新鲜且与服务一致" | `stepby-vue/tests/e2e/_logs/b130_main.log` |
| deep-e2e（96 模块） | **1410 ✅ / 0 ❌ / 32 SKIP**，EXIT=0，2767.7s；数据集自证窗口 14:45:56.742–15:32:09.635Z | `stepby-vue/tests/e2e/_logs/b130_deep.log` |
| deep SKIP 棘轮 | `--update-skip-baseline-from=` 复证 **收紧为 32（原 32）** | `/tmp/b130_skipratchet.log` |
| a11y（56 路由） | **PASS=560 / FAIL=0 / RECORDS=560**，`A11Y_EXIT=0`；15:32:24–15:36:46Z，同一枚入口 chunk | `/tmp/b130_a11y.log` |
| backendlog | 窗口 14:12:05–15:40:00Z，**2094 条记录**（全文件）/ 扫描 45 / 已登记 45 / **未登记 0** / 非 tracing 行 0 / 允许表未命中 0 / **整机停顿 0** | `%TEMP%/stepby-gates.log` |
| operlog | 同窗口，**583 条操作 / 失败 94 / 已登记 94 / 未登记 0**（允许表 83 条） | 同上 |
| endpcov | **106 → 106**（触达源 oper_log+reqstats / 写路由 197），基线已按**同一轮数据集窗口**重生成 | `/tmp/b130_endpcov_up2.log`、`/tmp/b130_endpcov_gate.log` |
| testdata | **全部判据为 0**（软删残留 / 跨表孤儿 / 状态枚举 / 未来时间 四项终态全 0） | `/tmp/b130_testdata2.log` |
| tzaudit | 47 个有时间列（**utc 19 / local 0 / unknown 28**），基线重生成 19/0，`--gate` EXIT=0，自检 5 + 3 条双向 | `/tmp/b130_tzaudit3.log`、`/tmp/b130_tzst.log` |
| dbstate / tenant | dbstate PASS；tenant `--full --gate` PASS（采集面 536 → **538**，R6=1 / R8=7，与基线差集 0） | `b130_gates.log` |
| 门禁电池 | 82 把；首轮 **PASS 78 / FAIL 3 / UNRUN 1**（729s），四条非绿逐条定性后（§4.2）复跑见 §4.4 | `stepby-vue/tests/e2e/_logs/b130_gates.log` |

**main 的 1288 → 1322 已逐功能对账，不是判据漂移**：把两份全量日志按 `[功能N]` 逐功能计数（PASS+SKIP）取差集，145 个老功能**逐条同数**，差异恰 7 项 —— `功能12` 4→6（b121 新增两条 i18n 判据）+ `功能146..151` 从 0 起（b122–b127 六批新增功能面，合计 32 条）。`1288 + 2 + 32 = 1322`。

**后端 1854 → 1862 = +8 / 消失 0**：`common::batch_ids::tests` 4 条（顺序去重 / 生产码逐函数反查 / 合成三方向 / 采集面自证）+ 4 条集成用例（渠道批量删除去重、字典类型批量删除去重、批内失效渠道 ⇒ 整批 404 且零投递、调度器批次失效行落终态且不卡批）。

### 4.2 电池首轮四条非绿：没有一条是产品回归

| 门禁 | 首轮形态 | 根因（回库/回码逐条定性） | 处置 | 复跑 |
|---|---|---|---|---|
| `operlog` | 未登记 1：`DELETE /system/msg/channel/737 [14:12:01.805737300] HTTP 404` | **我自己取证探针的清理行**：§3 那次复验里"重复 id 已把行删掉"，而 `finally` 仍无条件 DELETE ⇒ 造出一条 404 失败写。产品侧无缺陷（该 404 正是单条删除的幂等语义，且批量语义已由集成用例锁定） | ①探针改"存在才删"（`GET` 200 才 `DELETE`），从源头不再产生失败写；②窗口起点取 `14:12:05`（b94 先例：人工探针被主套件窗口刻意排除，其行为由集成用例覆盖），终点仍 15:40:00；窗口与 deep 自证窗口相交 ⇒ 口径闸放行 | **583 / 94 / 94 / 未登记 0** |
| `tzaudit` | `sys_pat.expires_at` 落**会话时区**（基线=新列，未登记） | **判据假阳性**：该列语义是"未来时间"（`create_time + 1 天`），而分类器拿 `max(col)` 与"现在"的距离判档 —— 本机 UTC+8 下"未来 13.2h"被读成"本地墙钟"，"未来 21.2h"才读成 UTC。**未来时间列的 max 永远不在 now 附近，这个分类器对它结构上不成立** | 登记派生关系 `FUTURE_DERIVED = {sys_pat.expires_at: sys_pat.create_time}` + `derived_verdict()`：逐行要求与参照列**微秒相同**且差值为**正整数天**，任一违约 ⇒ local；读不出 ⇒ unknown（不冒充干净）。自检 +3 条双向（已登记必 utc / 加 8h 必 local / 未登记不得被这条规则放行） | **utc 19 / local 0 / unknown 28**，基线重生成 19/0 |
| `testdata` | 7 条发现 | **我自己历史探针的残留**：`b128probe` 报表大屏 112 与数据集 474、`b129probe` 字典类型 873、`b129-smoke` PAT `c15bd0f…`（b128/b129 取证时创建，未回收） | 四行均无子表引用，物理删除；删除后这 9 个时间列**没有数据行**（不进采集面，落到 unknown，与该工具"空列不下结论"的既定口径一致） | **全部判据为 0** |
| `endpcov` | UNRUN：基线窗口 2026-10-28 18:58–19:48 ≠ 本轮数据集自证窗口 2026-10-29 14:45:56–15:32:09 | ⑩ 立的案：基线必须与产生它的那一轮**同批重生成**，"同口径"不等于"同断面" | 同批 `--update-baseline --operlog`（窗口取自数据集自证字段）⇒ **106 → 106，消掉 0 / 新增 0**（只换断面，不放宽）；再 `--gate` | EXIT=0 |

> 四条里只有 `tzaudit` 是**判据本身**的缺陷（其余三条分别是我自己的探针噪声 ×2 与一道按设计该拦的断面闸）。判据修复按"改判据不改事实"的纪律走：分类器不认得的列不再靠调阈值绕开，而是把**语义关系**（派生列）登记进代码，并由自检的三条双向钉住"已登记必 utc / 违约必 local / 未登记不得被顺带放行"。

### 4.3 本批落盘的基线与报告（逐条都是判据输入）

| 文件 | 变化 | 为什么必须同批 |
|---|---|---|
| `scripts/tz-column-baseline.json` | utc 27 / local 1 → **utc 19 / local 0 / unknown 28** | 判据修好后原基线里的 1 条 `local` 是假阳性；且四条探针残留被清后 9 列无行（不进采集面），断面变了就必须重生成，否则下一轮读的是旧断面 |
| `stepby-vue/tests/e2e/endpoint-coverage-baseline.json` | 未触达 106 → **106**（只换窗口） | ⑩：基线与本轮数据集窗口必须逐字符相同 |
| `stepby-vue/tests/e2e/deep-e2e-skip-baseline.json` | SKIP 32 → **32**（note 指向本轮） | 棘轮只许降，持平可写；note 由工具派生 |
| `docs/optimization/tenant-audit.json` / `-report.md` | `scannedFiles` 536 → **538**（b129 的 `common/write_guard.rs` + 本批的 `common/batch_ids.rs` 进面），`totals` R6=1 / R8=7 **未变** | b84 N-32：结论未变时只随采集面滚动这两行 |
| `stepby-vue/tests/e2e/_tmp/probe-b130-batch-delete.mjs`（gitignore） | 清理改"存在才删" | 探针本身也是判据输入：它的失败写会被 operlog 判据抓到（本轮实证） |

### 4.4 全量复跑（收口轮）

按 §4.2 修完之后整跑一次 `python scripts/run-gates.py`（后端 `:8080` 全程同一个进程、env 与首轮相同）：

```text
PASS 82 / FAIL 0 / UNRUN 0  （共 82，629s）
GATES_EXIT=0
```

凭证 `stepby-vue/tests/e2e/_logs/b130_gates_final.log` + 内部日志 `%TEMP%/stepby-gates.log`（82 条 `--- <name> EXIT=0 ---` 逐条回数）。

**两轮逐门禁对账**（按名字取 `PASS/FAIL/UNRUN`，不是数总数）：82 把里**只有 4 把变了**，且正是 §4.2 修好的那四条 —— `endpcov` UNRUN→PASS、`operlog` FAIL→PASS、`testdata` FAIL→PASS、`tzaudit` FAIL→PASS；其余 78 把两轮同结论，**没有一条从绿变红**。

电池内复现的关键读数：`libtest` **1862 passed / 1 ignored**（167.41s）、`migtest` 12、`backendlog` 2094 条 / 未登记 0、`operlog` 583 / 94 / 未登记 0、`endpcov` 106→106、`tzaudit` utc 19 / local 0、`testdata` 全部判据为 0、`dbstate` PASS、`tenant` PASS、`actgate` **404 动作 / 覆盖 100% / backlog 44→40 / stateLocked 22→22 / 行内动作面 100%（59/59）**。

一处**刻意不处置**的 ℹ（`actgate`）：逐页明细 4 处差异 —— `/system/file` 点击 8→9、`/system/notice` 11→12、`/system/role` 14→15、`/system/user` 17→18，聚合点击证据 338→342（83.7% → 84.7%）。四页**动作数与覆盖数一字未变**，只是"这次点击真的落地"的动作各多了一个（四页都带弹窗，而弹窗关闭是 b88 已登记的时序面）。**不重生成 `action-inventory` 基线**：本批前端零改动、采集尺也没换（`sampling=page-scope-v4` 未动），把一个与时序相关的 +4 签进基线，下一轮回落就会变成一条**假红**；基线保持 2026-10-26（b96）断面，这条 ℹ 按"留痕不判红"处理。

### 4.5 文档与基线同步

- `AGENTS.md`：门禁电池 / main / deep / a11y / 后端 lib / vitest / backendlog / operlog 八行改现行值，新增前言 62（批量语义 + 未来时间列分类器）。
- `TESTING.md`：后端 lib 基线 1854 → 1862，新增 b130 全量轮读数条目。
- `docs/optimization/current-baselines.json`：`main.checks` 1288 → **1322**、`backend.libPassed` 1854 → **1862**，`source` 追加 b130 段；`deep` / `a11y` / `frontend` / `gates` 四栏未变。
- 三处数字由 `docnum` 对账（电池内 PASS），不是人工抄一致。
