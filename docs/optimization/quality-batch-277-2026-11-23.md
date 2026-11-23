# 质量批次 b277（2026-11-23）

- **轮次**：第 50 轮·变化面轮（全量断面 b267；全量触发点 b280，本轮不跑全量）
- **扫描方式**：三路并行深审（Explore×3，very thorough），本轮轮换新方向 AE/AF/AG：
  AE 前端可靠性/边界语义/并发细节；AF 后端边界语义/类型正确性/并发；AG 门禁与 e2e 结构性盲区。
  前序已审族不再扫描。
- **前置**：起点三仓干净（b276 终态 `4632b1b`）、悬挂 22 枚无新增、基线门禁 18/18 EXIT=0。

## 1. 落地项

### 前端（stepby-vue）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| AG-1 | `utils/listPageSurface.ts::maskVueScript` 用 `search`/`indexOf` **只取第一个** `<script>` 块——真实载体 `views/report/components/ChartCard.vue` 有 `<script setup>` + 常规 `<script>` 两块，第二块的取数/写入/失败标志整块不在面上。7 个消费守卫（latestRequest / listEmptyLoadError / loadBeforeWrite / sortWiring / dataRulePayload 等）对它一无所知；`busyGateOrder` 与 `listEmptyLoadError` 甚至各自写注释"只截第一块、面不得缩小"并绕开——共享工具的洞被多个守卫分别补丁 | 改为全局正则 `/<script\b[^>]*>([\s\S]*?)<\/script>/g` 派生**所有**块区间（与 `blankOutsideVueScripts` 同一块派生正则/长度不变式），每块体单独 `muteNonCode`（块间空腔不串味）；`listEmptyLoadError.guard.test.ts` 增加 ⑧b 双块夹具并更新过时注释 | P2 |
| AE-A1 | `views/monitor/audit-dashboard/useComplianceReport.ts::handleExportPdf` 设 `exporting.value=true` 却**无同步重入闸**——项目已为所有导出/出站处理器立同步闸纪律（`useExport::handleExport` 的 `if (downloadLoading.value) return`，注释明说"`:loading` 只改样式不拦点击"），此处漏网；同一 tick 连点/程序化二次触发会并发跑两份报表+两份 PDF | 前置 `if (exporting.value) return`（任何 await 之前同步早退，finally 统一复位）；把 `useComplianceReport.ts#handleExportPdf/exporting` 加入 `outboundSyncGate.guard.test.ts` 的 CASES 清单（此前硬编码只列 4 个出站处理器，硬编码清单采集面盲区，b246 同族） | P2 |

## 2. 同类横向检索（四维度铁律）

- **AG-1 族**（脚本块掩码）：
  - ① 同一判据副本：`maskVueSource`（全文掩码，保留字符串）与 `blankOutsideVueScripts`（已用 `/g` 全块）不受影响；`listPageSurface.ts:templateRegion` 用 `search` 取第一个 script **之前**的模板区——真实双块载体是"模板在前、两块 script 在后"形状，模板区完整落在该点之前，无误伤，且它语义是"取模板"（第一块之前的整段），与 `maskVueScript` "取所有脚本块"不同，非同族。
  - ② 同一入口：`maskVueScript` 的 7 个消费守卫全部从这一处取脚本面，一处修复全覆盖；`exportElementToPdf` 生产调用方仅 `handleExportPdf` 一处（AE-A1）。
  - ③ 无 UI 注明。
  - ④ 共享工具调用方：8 个消费测试文件共 50 测试全跑（latestRequest / listEmptyLoadError / loadBeforeWrite / sortWiring / dataRulePayload / outboundSyncGate / confirmReentrancy / audit-dashboard），零误伤。
- **AE-A1 族**（出站同步闸）：
  - ① 同一判据副本：`confirmReentrancy.guard.test.ts`（模块级 confirmInFlight）、`useCrudTable::submitBusy/deleteBusy`、`useExport::downloadLoading`、`outboundSyncGate` 4 个处理器——全仓同步闸形态一致，`handleExportPdf` 是唯一漏网；已补齐并纳入静态守卫清单。
  - ② 同一入口：`exporting.value` 仅 `handleExportPdf` 使用，一处修复闭合。
  - ③ 无 UI 注明（`:loading="exporting"` 是渲染反馈，非判据）。
  - ④ 共享工具：`outboundSyncGate::auditSyncGate` 由硬编码 CASES 驱动，新增一项后自动进入"真实处理器早退"与"刀口活性"两条测试。

## 3. 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py`（18 把，含 vitest/vuetsc/eslint/docnum/dialect/dangaudit/rusthyg/cfgstruct/linkaudit/tenant） | **PASS 18 / FAIL 0 / UNRUN 0** |
| 变化面守卫 | `vitest run` 两守卫 + 6 个 maskVueScript 消费守卫 + audit-dashboard | **8 文件 50 测试全 PASS** |
| 类型与 lint | `check-vuetsc.mjs` / `eslint` 变化面 4 文件 | 全 PASS（详见 §5） |
| 行尾 | `python scripts/eol_discipline.py` | 三仓全绿 |
| 悬挂 | `python scripts/dangling_audit.py` | 22 枚已登记、无新增 |

### 可证伪实证（变异）

- **AG-1**：把 `maskVueScript` 改回单块 span 派生 → ⑧b 夹具立即红（"第二块的 getList 必须在脚本面内"），还原后绿。
- **AE-A1**：摘掉 `handleExportPdf` 的 `if (exporting.value) return` → `outboundSyncGate` 2 条测试红（含"刀口活性：真实文件中删掉同步早退必须被抓"），还原后绿。

## 4. 后端与门禁其余方向：0 立项（排除清单）

- **AF 后端（整数溢出/字符串字节/并发细节/错误传播/边界条件）**：七个方向均有成熟守卫；`docs.rs::openapi_json` 的 get_or_init 缓存错误值是 P3 观察项——`openapi_spec()` 为 utoipa 编译期静态生成、序列化失败不可达，无真实受害者，不立项。
- **AG 门禁与 e2e 其余方向**：真树正控、门禁依赖顺序、e2e 结果/状态错位、测试顺序依赖、守卫 glob 面均已覆盖或有守卫；AG-1 是唯一坐实项。

## 5. 验证终值

- 起点门禁：PASS 18 / FAIL 0 / UNRUN 0（327s，日志 `_b277_baseline.log`）。
- 变化面守卫：8 文件 50 测试 PASS。
- vue-tsc / eslint / eol：全绿。
- 全量断面：仍 b267（触发点 b280，本轮变化面轮不跑全量）。

## 6. 悬挂提交处理

- 起点：`dangling_audit.py` 22 枚已登记、无新增。
- 提交后新增 1 枚 WIP `928725b`（vue lint-staged 备份，父=旧 HEAD 55351a5 + index）。`git diff 928725b HEAD` 仅 `listEmptyLoadError.guard.test.ts` 一文件、且差异**纯为 prettier 把 3 条 `.replace()` 拆行**——语义一致、两版均含 ⑧b 夹具、提交后 vitest 14/14 绿 ⇒ WIP 未携带未落地内容（树哈希尺扩展判定：diff 仅格式=已落地）。
- 归档包装 `f95c04d`（旧 tip `fd046d9` + WIP 双父、tree=HEAD），前移 `refs/archive/lint-staged-backups`；dispositions 写格式化差异证据；终验 PASS（179 枚归档覆盖、无新增）。

## 7. 提交

- 提交序：stepby-vue `203089f`（AG-1 + AE-A1 四文件）→ 根仓 `067eb76`（台账 + CHANGELOG + gitlink）。提交后复验两守卫 14/14、悬挂审计 PASS、三仓干净、gitlink 一致。
