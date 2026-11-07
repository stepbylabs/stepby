# b162 定向批台账（2026-11-08）：N-161-D 定性反转 + N-158-C 全轴收口 + N-161-A 加固

## 0 读数一览

| 面 | 读数 | 证据 |
|---|---|---|
| skipTour 定性探针（5 变体独立上下文） | **none / skipBtn / mbCancel / escape / full-skipTour 全部 toast 正常出现**（hits=1、toastSeen=true ×5） | `D:/tmp/b162_skiptour_probe.cjs` 运行输出 |
| main F165（b162 判据形态） | **27 项判定 / 27 通过 / ❌0 / 0 SKIP**、EXIT=0（首跑 25/27：⑤ 跨轴污染 + ⑥ 契约预期错，读实现改判后全绿；入口 `index-C3LAVxzp.js` / 163287 字节 = b161 产物未重建） | `D:/tmp/b162_f165_r2.log`（权威）/ `D:/tmp/b162_f165.log`（首跑存证） |
| 文档族 34 把（含全部受影响门禁） | **PASS 34 / FAIL 0 / UNRUN 0**（77s；`docnum` ✅ JSON 22 项 + 派生 1 组；`prettier` 采集面 848 / 不合规 **0**；`mdtable` 171 份；`plan` 现打 **165 功能**；`docdelta` 采集面 3 份 `.md`（+71/−2）⇒ `R1 0 / R2 0`；`assertscan` 面 20 个 `.mjs`） | `D:/tmp/b162_gates.log` |
| 文档族 34 把 | **PASS 34 / FAIL 0 / UNRUN 0**（同上轮；§8 是它之后唯一的 `.md` 写入，定稿提交后复跑 dangaudit/docnum/mdtable/prettier 见 §8） | `D:/tmp/b162_gates.log` |
| 悬挂提交审计 | lint-staged 备份 a4d188d 树哈希==HEAD ⇒ 归档 `b021441`，dispositions 101→102，复跑 0 枚新增 | `docs/optimization/dangling-audit-baseline.json` |

## 1 立项与甄别

b161 按实登记了 N-161-A/B/C/D 四笔。本批逐笔分析：

- **N-161-D（skipTour 互斥）**：b161 的二分结论（"skipTour 兜底点击掐断失败加载的错误反馈链路"）经不起复证——本批受控探针在**独立上下文 × 5 变体**下实测，完整 skipTour 复刻（skipBtn 探测点击 + message-box 取消 + Escape，三动作逐字复刻 `skipTour` 实现）下吐司**照常出现**（`toastSeen=true`，且页侧 XHR 日志显示失败加载只有一次请求 `?delFlag=0`——即页面自己的请求，b161 r6 "两个客户端拷贝"的读数同样存疑）。**结论反转**：b161 r9 的红是快速补丁迭代期的环境伪相关（r6 诊断插桩残留 + 多轮 python 补丁叠加的不可复现状态），不是 skipTour 的因果。处置：代码注释与文档全部修正（§3），gotoPage165 **保留**但理由改为确定性本身。
- **N-161-B（N-158-C 剩余两面）**：两面都有真实产品契约可测（§4），本批一次收口 ⇒ N-158-C 三轴（结构漂移 / 5xx / 权限）全部有常驻判据。
- **N-161-A（③ 支 EP 形状耦合）**：真实耦合点只有一处——`.el-select__wrapper` 是 EP 2.2+ 内层形状；`.el-select` 根节点点击在两代都开下拉。一处替换即收口。
- **N-161-C（全量轮顺延）**：维持按十轮节奏，本批不动。

## 2 skipTour 定性反转（收 N-161-D）

探针设计（`D:/tmp/b162_skiptour_probe.cjs`，仓内临时拷贝执行后删除）：

- 每变体**独立 browser context**（`serviceWorkers: 'block'` 同 main.mjs），避免缓存/状态串扰；
- 统一前奏：UI 登录 → tour 抑制标记 → **正常加载** `/system/tenant`（等价 findPrimary，populate 状态）→ 装 catch-all + isPrimary 拦截（与 F165 同构）→ 失败加载；
- 变体只差 skipTour 的子动作：`none` / `skipBtn`（可见即点）/ `mbCancel`（message-box 取消）/ `escape` / `full-skipTour`（三动作全做，时序逐字复刻）；
- 页侧插桩：XHR 完成日志（tenant/list）、document 级 click 捕获、MutationObserver toast-add。

**读数：五个变体 `hits=1, toastSeen=true` 全同**——失败加载只有一次网络请求（`?delFlag=0`，即 tenant 页自身的 `queryForm: { tenantName:'', tenantCode:'', delFlag:'0' }`，`src/views/system/tenant/index.vue:440`），注入 500 ⇒ errorHub 弹错误吐司（时长 6000ms，`errorHub.ts:205`），产品行为完全正确。

**b161 二分为何得出假结论**：r7/r8/r9 三轮二分跑在 r6 诊断插桩尚未摘除的文件上、且每轮之间只做 python 补丁无复跑基线；r9 与 r8 的唯一差异（skipTour）在今日受控条件下不可复现 ⇒ 按"快速迭代期的伪相关"归档。教训入账：**二分结论必须在干净字节上复跑复证才能入档**（与 ⑧"标签与计数同源"同族：结论与证据也要同源）。

## 3 代码与文档修正清单

- `tests/e2e/main.mjs` F165 JSDoc：skipTour 条目加删除线 + 反转说明；gotoPage165 JSDoc 理由改写（确定性，非互斥）。
- `tests/e2e/main.mjs` ③ 支：`.el-select` 根节点点击替换 `.el-select__wrapper` filter（§5）。
- `TESTING.md` b161 bullet 的 skipTour 句修正。
- `.workbuddy/memory/2026-11-08.md` 追加反转记录。
- 本台账 §2 存证。

## 4 设计器详情三轴（收 N-161-B ⇒ N-158-C 全轴）

F165 设计器段从两支扩为四支（④ 5xx / ⑤ 403 / ⑥ 结构漂移 / ⑦ 恢复），判据来源全部是产品源码契约：

- **⑤ 权限轴**：`request.ts:483-486` HTTP 403 ⇒ `errorHub.report('warning', ...)` + reject ⇒ openEdit catch 留在列表。判据：**warning 吐司出现 且 无 error 吐司 且 仍在列表（保存钮不在）且 零写**——与 ④（error 级）红集合互不相同（反馈级别就是契约的一部分）。**跨轴污染与静默窗**：④ 的 error 吐司存活 6000ms（`errorHub.ts:205`），首跑实证它会活着进入 ⑤ 的断言窗 ⇒ 轴间加"吐司退场"静默窗（`waitFor(!errToast && !warnToast, 9000)`）。
- **⑥ 结构漂移轴**：真实契约与立项时的推断**不同**——`flowGraph.ts:225` 三态解析：`raw == null`（字段缺失）⇒ **空图且不脏**（"这一版还没存过图"的合法形态，新建流程即此形状）；"读不出来"脏档只属于非法 JSON（F164 已判）。首跑按错误预期（徽标+禁用）红了，读实现后改判：**进编辑态 + 保存可用 + 无徽标 + 零写**——钉住三态解析的缺省档，未来若把"已有定义的字段缺失"改成脏档必须是有意识的产品决定。
- `readFacts` 扩两件事实：`warnToast`（el-message--warning）、`graphUnreadable`（徽标可见性）。
- `backToList` 助手处理编辑态返回确认（handleBack 的 unsavedConfirm 弹窗点"确定"，⑥ 未脏时不弹、助手幂等）。

## 5 ③ 支去形状耦合（收 N-161-A）

`.el-select__wrapper`（EP 2.2+ 内层）→ `.el-select` 根节点点击（EP 1.x/2.x 通吃）。aria-label「关闭此标签」本就是 EP 无障碍约定，保留。

## 6 验证与影响面

- **改动面**：仅 `stepby-vue/tests/e2e/main.mjs`（F165 判据与注释）——不改路由清单、动作面、产品源码，故 actgate / a11y / collect-warnings 的基线与共享清单**零变化**（对账行三处同形照旧）；嵌入产物未重建（入口仍 `index-C3LAVxzp.js` / 163287 字节，预检行确认新鲜一致）。
- **F165**：首跑 25/27（⑤ 跨轴污染、⑥ 契约预期错——两条都是判据的坑）→ 修后权威轮 **27/27 EXIT=0**（3m 9s）。
- **F165 判据首跑两条自曝**（都进了 §4）：① ④ 的 error 吐司（6000ms）跨轴活着进入 ⑤ 的"无 error"断言窗 ⇒ 轴间加吐司退场静默窗；② ⑥ 按"读不出来同档"预期写红，读 `flowGraph.ts:225` 三态解析后改判为"未存图"档（缺省 ⇒ 空图**不脏**）——教训：写契约判据前先读实现，"应该怎样"不能代替"实际怎样"。
- **文档族 34 把**：全绿（§0 表）。

## 7 按实登记

- **N-161-A：收口**——③ 支已知 EP 形状耦合点（`.el-select__wrapper`）消除，改根节点点击（EP 1.x/2.x 通吃）；aria-label「关闭此标签」本是无障碍约定保留。
- **N-161-B：收口**——N-158-C 三轴全部有常驻判据：结构漂移（⑥）/ 5xx（④，b161）/ 权限（⑤，本批）。
- **N-161-C**：维持十轮节奏顺延（本批受影响面 = F165 + 文档族，均已整跑）。
- **N-161-D：定性反转并收口**——b161 的"skipTour 掐断反馈链路"结论被 5 变体受控探针推翻（§2）；`gotoPage165` 保留（理由 = 确定性）。新教训入账：**二分结论必须在干净字节上复跑复证才能入档**。
- **新登记 N-162-A（已当场查证并降级）**：⑥ 钉住的"未存图"档意味着已有定义的 graphJson 字段缺失时，用户可对着空画布点保存（前端不拦）。**写侧护栏后端已有**：`flow_graph.rs:191` `nodes.is_empty() ⇒ Err("nodes 不能为空")`，且三条写路径（`flow_definition_service.rs:217` 新增 / `:278` 更新 / `:310` 发布族）全部调用 `parse_and_validate` 实证在位 ⇒ "漂移 + 保存 = 静默丢图"链路被最后一道防线挡住，保存失败会以 400 明示原因。残余仅为 UX 层面（用户看到的是校验失败而非"图丢了"的预警）；若产品想更前置（前端把"已有定义 + 空图"改成脏档）属产品决定，按实登记不擅自改契约。

## 8 悬挂提交审计

本批前端提交 `e1246eb` 留下一枚 lint-staged 备份 **a4d188d**：树哈希尺直接成立（`^{tree}=89039f1` == 提交后 HEAD^{tree}，diff 0 文件 ⇒ 结构上未携带未提交内容）。并入归档引用（新 tip `b021441`），`dispositions` **101 → 102 条**逐枚登记；复跑 `dangsynth` / `dangaudit` **PASS 2 / FAIL 0**（`archived` 段自动并集同步）。本节是文档族权威轮之后唯一的 `.md` 写入，其后的字节由最终提交定版并复跑 dangaudit / docnum / mdtable / prettier 四把。

**docdelta 首跑红一次（R1 标题静默消失）**：定稿时删除了本台账内一枚重复的 `## 7 按实登记` 存根（§6 回填时自带了一份完整 §7，骨架里的空存根成了重复），差里出现一行被删标题且无人交代 ⇒ R1 红。属本批内部"先建后删"的净零操作（净标题数 9 → 9），非内容丢失；教训入账：**台账骨架的占位节在提交前就应清点，避免"已提交的标题在后续差里被删"**——守卫无法区分"有意的净零"与"静默丢失"，这个保守是对的。

| 悬挂提交审计 | lint-staged 备份 a4d188d 树哈希==HEAD ⇒ 归档 `b021441`，dispositions 101→102，复跑 0 枚新增 | `docs/optimization/dangling-audit-baseline.json` |
