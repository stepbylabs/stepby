# 质量批次 b421（2026-12-01）

> 节奏：变化面轮（b420 全量 libtest 2962 passed 后开轮；本轮只跑变化面 + 新增探针）。
> 开轮状态：三仓干净，b420 无挂账，仅留一条"可改进项"（`tenant-audit.mjs` 白名单解析失败降级）
> ——本轮作为第 3 项落地。

## 一、立案（回码 + 真机取证）

| # | 缺陷 / 能力缺口 | 取证 | 根因 |
|---|------|------|------|
| 1 | **审批"撤回"的响应体回显动作前快照**（`status` 仍是 `pending`，而库里该轮 pending 行已 `cancelled`、单据已 `withdrawn`） | 集成测试红证（`flow::test_flow_withdraw` 打印整段响应体）：`{"code":200,"msg":"操作成功","data":{…,"status":"pending",…}}`；同族 `approve` 返回 `status:"approved"`、`transfer`/`delegate` 返回改派后行 | `withdraw()` 把事务**前** `task_by_id` 取到的 `task` 原样拼进 `FlowActOutcome`，而 handler 直接把 `outcome.task` 当 `data` 回给客户端。同文件另有 4 处构造点（approve/reject、transfer、delegate、countersign-add/del）**都**在提交后 `task_by_id` 重载——同一件事五处实现、四处对一处错，属判据漂移而非设计取舍 |
| 2 | **两条核心业务链路此前零真机覆盖**：公告已读闭环（未读数 / 行级 `isRead` / 重复标记幂等）、审批流状态机（提交→待办→审批→重复审批→撤回→重提） | `realtime_probe.py --list` 的 12 个子命令里，公告只被 `flows` 做过"新建→标记已读→readUsers 可查"三下（**没有任何一条断言看过 `unreadCount`**）；审批流完全没有子命令 | 探针扩面在 b417/b418/b420 一直聚焦"写入口/资源闸/导出/备份"，把两条**派生值链路**（计数、状态机）留在了空白区。而这类缺陷的形态恰好是"计数与行级判定不同源"——不看计数就永远绿 |
| 3 | **`tenant-audit.mjs` 的判据源损坏后降级为"按空处理"**（b420 已记，本轮闭环） | b420 实测：给 `_doc` 说明写了 ASCII 双引号 ⇒ 整表 JSON 解析失败 ⇒ 打印一行 `[warn]` 后按空表继续 ⇒ 一次报出 142 条候选（其中 133 条是"新增"），运维会去排查 133 个根本不存在的缺陷 | 失败方向虽是"变红不是变绿"，但**归因是错的**。与同文件 `baselineVerdict` 的 `UNRUN` 口径不一致：判据源缺失已是 `EXIT 2`，白名单损坏却仍在跑 |
| 4 | **探针造数命名与形状清理判据的对账缺口**：`flow_demo_doc` / `sys_flow_task` **没有产品侧 DELETE**，只能靠 `residue-cleanup` 的形状清理回收，而该谓词要求 `b###` 前缀 **且** 含 `probe`/`smoke` 两个条件同时成立 | 本轮实测：临时脚本造了两张单据，标题 `b421-flow-probe`（含 probe）被清理回收，`b421-flow-withdraw`（无 probe）**永久留下**——而 `test-data-audit` 同时报"✅ 清理盲区：命中的命名族全部被覆盖"（它的信号判据同样要求 probe 字样，两侧**一致地看不见**） | 不是引擎缺陷（两侧口径自洽），而是**约定没有判据**：只有人在写探针时自觉带上 `probe` 才不会留残留。本轮把这条约定写进脚本头注释，并让 `flow` 子命令在收尾**自断言造数标题同时满足两个条件** |

| 5 | **所有 xlsx 导出的 `Content-Disposition` / `download-filename` 文件名都没有扩展名**（如 `filename="flow_doc"`，与同响应的 sheet 名「审批单据」也不一致） | 真机：`POST /system/flow/export` → `Content-Disposition: attachment; filename="flow_doc"`、`download-filename: flow_doc`；响应体是真实 xlsx（`PK` 魔数，5687 字节） | 16 条导出统一走 `common::excel::export_to_excel_with_fields`，而调用方传的是**基名**（`oper_log` / `flow_doc` / `ai_chat_history`），扩展名从来没人补。SPA 的 `useCrudTable.handleExport` 自己拼了 `_时间戳.xlsx`，所以界面上看不出来；但任何按 `Content-Disposition` 落盘或只读 `download-filename` 的客户端（curl / 第三方集成 / fork 出去的后台）拿到的是**无扩展名文件**——Windows 双击打不开、Excel 不认 |

## 二、修法（全部真实现，无占位）

| # | 落点 | 说明 |
|---|------|------|
| 1 | `service/sys_flow_service.rs:1878` | 撤回分支提交后改为 `task: self.task_by_id(task_id).await?`——与 `transfer`(1947) / `delegate`(2087) / `countersign_del`(2438) 完全同形；`approve/reject`(1533) 与 `countersign_add`(2242) 走 `outcome.task = self.task_by_id(...)`。修复后五个构造点**全部**回载动作后状态，规则统一 |
| 1 | `service/sys_flow_service.rs` 测试模块 | 新增形状锁 `act_outcomes_return_post_action_task_not_pre_action_snapshot`：生产视图（`prod_scan::squeezed_prod_view`，注释剔除 + 空白折叠）里每个 `Ok(FlowActOutcome {` 之后必须出现 `task: self.task_by_id(`，且 `outcome.task = self.task_by_id(` 至少 2 处；采集面下限 `>= 4` 个构造点（锚点失配则锁恒真，必须先修采集面）。锁的是**构造形态**而不是"withdraw 这个词"，所以将来新加任何动作都自动受约束 |
| 1 | `integration_tests/flow.rs:test_flow_withdraw` | 在既有链路断言前插入响应体判据：`v["data"]["status"] == "cancelled"`，并把"前端按返回值刷新会显示待审批 / 再点审批必 400"的后果写进注释 |
| 2 | `scripts/realtime_probe.py` 新增 `cmd_notice`（17 条断言） | 新增前先取 `listTop` 基线（`unreadCount` / `totalCount` / 行）；新建 ⇒ 未读 +1、总数 +1；标记已读 ⇒ 未读 -1；**重复标记不重复扣减**（扣成负数就是"红点消失但永远不回来"）；`listTop` 行与 `list` 行的 `isRead` 都必须与计数一致；按 id 批量已读后计数不变；`ids=abc` 400；不存在 id 4xx；删除后未读数与总数回到基线。**刻意不测 `markAllUnreadRead`**：它按 `unread_filter` 把当前用户全部未读（含真实告警公告）一次标掉，属不可逆状态破坏，观测价值不足以抵——批量面用 `markReadAll?ids=` 覆盖 |
| 2 | `scripts/realtime_probe.py` 新增 `cmd_flow`（27 条断言，双账号） | 自建临时提交人（与审批人同部门）+ 登录 → 提交 → 提交人 `mine` 命中 / 自己不进待办 → 审批人 `todo` 按 `bizId` 命中且带 `nodeName`/`dueAt` → 详情含 doc+task+timeline → 非法 action 400 → 加签不存在用户 404 → 审批通过（`taskStatus=approved`）→ **重复审批必拒** → 已办命中 → 推进中可撤回 → 第二单：撤回（响应体为 `cancelled`）/ 单据 `withdrawn` / 待办清空 / 重提轮次 +1 回 `pending` / 待办重现 → 删临时用户。**双账号是必须**：单账号提交会被"禁止全链自审"挡下（这是正确防线，不是环境问题，首版探针就撞在这里） |
| 2 | `scripts/realtime_probe.py` 头注释 | 补"两个条件缺一不可"的说明：只满足 `b###` 前缀而标题不含 `probe`/`smoke` 的造数，形状清理与 `testdata` 信号判据会**一致地看不见**（不是漏报，是双方口径都不认为它是测试数据）⇒ 永久残留；没有产品 DELETE 的资源（`flow_demo_doc`/`sys_flow_task`）尤其不能脱离信号词 |
| 3 | `scripts/tenant-audit.mjs:331` | 白名单解析失败 ⇒ `EXIT 2` + `UNRUN` 措辞，与 `baselineVerdict` 的"判据源缺失 ⇒ 本轮不作数"统一；错误信息点名常见坑（说明文字里的 ASCII 双引号）与修法 |
| 3 | `scripts/tenant-audit.mjs` 注释 | 写清"失败方向虽然是变红，但归因错了会让人排查不存在的缺陷"——这是它与"真绿/真红"三类结局里的第三类：**结论不可用** |
| 4 | `scripts/realtime_probe.py` + `TESTING.md` | 见上两行；`TESTING.md` 常驻扫描器表由 12 子命令更新为 14，并列出两条新链路的断言面 |
| 5 | `common/http_download.rs`（新增 `ensure_extension`） | `apply_download_headers` 内先补扩展名、再用**同一个**最终名生成两个头——只补一处就会出现「Content-Disposition 说 x.xlsx、download-filename 说 x」的自我矛盾。口径刻意取窄：仅当 `Path::extension()` 为 `None` 且 `fallback` 带扩展名时才补 ⇒ 已带扩展名的调用点（备份 `.sql` / 代码包 `.zip` / 变更留痕 `.csv` / 导入模板 `.xlsx`）**零行为变化**；尾部点号不会拼出 `x..xlsx` |
| 5 | `scripts/realtime_probe.py`（`flow` 子命令） | 新增三条断言把这件事钉在真机上：导出 200 / 响应体 `PK` 魔数 / `Content-Disposition` 与 `download-filename` **都**以 `.xlsx` 结尾。此前该端点既不在任何子命令、也不在 `endpoints` 的 GET 扫描面内（导出是 POST）——「闸接没接上、字节是不是 xlsx」从来没被真机验证过 |

## 三、同类横向检索（铁律 3，四维逐项）

| 维度 | 检索键 | 命中点 | 判定 |
|------|--------|--------|------|
| ① 同一判据（"响应体必须是动作后状态"） | 生产视图全部 `FlowActOutcome {` 构造点 | 7 处：`withdraw`(1878，**已修**)、`transfer`(1947，已重载)、`delegate`(2087，已重载)、`countersign_del`(2438，已重载)、`approve/reject`(1439 建 + 1533 重载)、`countersign_add`(2235 建 + 2242 重载)、离岗自动转办(2935，`settle_node` 消费、**不出口**） | 除 withdraw 外全部正确；2935 不构成响应体，故形状锁只对 `Ok(FlowActOutcome {` 强制。已加锁防复发 |
| ② 同一入口（handler 把 `outcome.task` 当 `data` 回传） | `flow_handler.rs` 里 `outcome.task` | 6 处回传点（`withdraw_demo` 363、`act` 527、`resubmit_demo` 562、`countersign_add` 615、另有 2 处只取 `title` 用于提示） | `resubmit_demo` 返回的是**重载后**的单据投影（真机验证 `status=pending` 且单据确实回到 pending，正确）；`act` 走 approve 分支已在 1533 重载。无第二处缺陷 |
| ③ 同一渲染分支（前端消费撤回返回值） | `withdrawFlowDemo` 调用点 | `views/system/flow/index.vue:776` —— `await withdrawFlowDemo(row.docId)` 后**丢弃返回值**，用 `loadMine()` + `loadPendingCount()` 重读 | 前端当前不消费 ⇒ **不是当下可见的界面错误**；但 API 契约本身与事实相反（`AjaxResult<SysFlowTaskModel>` 回 `pending`），任何乐观更新/新消费方都会踩。按铁律 5"不得以后果轻不修"落地 |
| ④ 共享工具（下载响应头构造点） | 全部 `apply_download_headers(` 调用方 | 8 处：`common/excel.rs`（16 条 xlsx，传基名 → **已由单一构造点修复**）、`audit/handler.rs`（`audit_change.csv`）、`op_recording_handler.rs`（`recording.txt`）、`sys_backup_handler.rs`（`backup.sql`）、`sys_user_handler.rs`（`user_import_template.xlsx`）、`tool_gen_handler.rs` ×3（`code.zip` / `batch.zip`） | 除 xlsx 族外都自带扩展名 ⇒ 修复后零行为变化（由 `ensure_extension` 的幂等断言钉住）；xlsx 族在构造点一处修好，16 条端点自动继承 |
| ⑤ 共享工具（判据源损坏后的降级） | 全仓 `JSON.parse` + `catch` 降级 | `tenant-audit.mjs`（**已改硬失败**）、`scripts/config_parity_scan.py`（Python，缺键即报）、`tenant-audit.mjs:1425` 基线读取（已由 `baselineVerdict` 判 `UNRUN`） | 无其它"判据源坏了我照跑"的点 |

## 四、判据与变异（可证伪）

| 变异 | 预期 | 实测 |
|---|---|---|
| 撤回分支改回 `task,` 快照形态（其余不动） | 形状锁转红 + 集成测试转红 | 形状锁 `FAILED`：`位于字节 35163 的 Ok(FlowActOutcome { … }) 没有重载动作后的任务行`；集成测试 `assertion left: "pending" right: "cancelled"` |
| 还原后复跑 | 双绿 | 形状锁 `ok`；`test_flow_withdraw` `ok`（2963 filtered out，1 passed） |
| 白名单注入语法错误后跑 `--full --gate` | `EXIT 2` + UNRUN 措辞 | `EXIT=2`，输出点名文件与"ASCII 双引号"坑；还原后 `[gate] PASS（基线键 1 → 当前 1 / 候选 9）` |
| 探针 `notice` 在真实库上跑 | 17 条全绿且**不改动**其它公告已读态 | 17 PASS；收尾 `unread=0 / total=7` 与基线一致 |
| 探针 `flow` 在真实库上跑 | 全绿 + 收尾不留非 probe 命名残留 | 修正断言后全绿；临时用户已删，单据标题含 `probe` 由形状清理回收（收尾自断言） |

## 五、验证

- `cargo test --lib flow::test_flow_withdraw` → ok（修复前红，红证保留在 §一.1）。
- `cargo test --lib flow_service::tests::act_outcomes_return_post_action_task_not_pre_action_snapshot` → ok。
- `python scripts/realtime_probe.py notice` → 17 PASS / 0 FAIL。
- `python scripts/realtime_probe.py flow` → 全绿（含双账号状态机 27 条）。
- `node scripts/tenant-audit.mjs --full --gate` → PASS（603 文件 / 候选 9 / 基线键 1 → 1）；破坏白名单时 EXIT 2。
- 变化面门禁 + libtest 全量见提交前的 `_b421_gates_*.log`。

## 六、提交

- `stepby-axum` **75dd250**（3 文件，+146/-3）：撤回响应体回载 + 形状锁 + 集成断言 + 导出文件名补扩展名与其单测。
- 根仓 **5c49473**：探针 notice/flow 两子命令、脚本头命名约定、TESTING 12→14、`tenant-audit.mjs` 白名单硬失败、
  CHANGELOG 三条修复 + 一条变更、本台账。
- `stepby-vue` 本轮无改动（前端 `withdrawFlowDemo` 丢弃返回值属正确兜底，无需改）。
