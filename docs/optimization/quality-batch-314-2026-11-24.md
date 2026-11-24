# 质量批次 b314（2026-11-24，第 85 轮·变化面轮）

起点：根仓 `d5042d1` / axum `f212ea6` / vue `3fb521d`（b313 终态）。三仓干净、
悬挂 23 枚零新增、无残留进程。全量断面 b304（前端）/ b308（后端），本轮第 85 轮
按约定只测变化面。

本轮打法：**失败路径 / 部分成功语义对账**——成功路径已被前序反复审过，本轮专攻
"出错/中途失败时会发生什么"。三路深审，主审逐条回码坐实 1 项连带修复 4 页，
后端与门禁路 0 立项（候选逐条证伪）。

## 1 立项与处置总表

| 编号 | 级别 | 项目 | 来源 | 处置 |
|---|---|---|---|---|
| AN-1 | P2 | 4 个手写列表页加载失败只置 loadError 不清空行集 ⇒ 失败提示藏在 #empty 槽里不可见，用户盯着陈旧数据 | 前端失败路径 | 落地（4 页 + 守卫） |
| AO（后端失败路径 5 方向） | — | 事务中途失败/批量部分失败/外部调用降级/存储 fail-open/清理失败 | 后端深审 | 0 立项（逐条证伪，见 §4） |
| AP（门禁失败路径 5 方向） | — | 判据源读取失败/子进程失败/基线损坏/守卫假阴性/e2e 失败断言 | 门禁深审 | 0 立项（逐条证伪，见 §4） |

## 2 落地项：AN-1 手写列表页失败态不可见（P2）

**取证链**：`ListEmpty` 组件挂在 `el-table` 的 `#empty` 槽里——**只有表格无行时渲染**。
`useCrudTable.ts:499-502` 的基准 catch 是 `loadError=true; dataList=[]; total=0`（注释
"失败清空列表避免显示陈旧数据"）。但 `system/user`、`monitor/pat`、`monitor/aiHistory`、
`monitor/job/log` 四个手写页的 catch 只置 `loadError=true`，不清空行集/不归零 total：
用户翻到第 2 页后刷新失败，旧 rows 仍在 ⇒ `#empty` 槽不渲染 ⇒ "加载失败 + 重试"
完全不可见，用户盯着陈旧数据以为是最新的。四页注释都自称"与 useCrudTable 同口径"，
意图清晰、实现漏了清空这一步。

**修复**：四处 catch 在判票通过后同时 `loadError=true` + `行集=[]` + `total=0`：
- `system/user/index.vue`：`userList=[]`, `total=0`
- `monitor/pat/index.vue`：`tokenList=[]`, `total=0`
- `monitor/aiHistory/index.vue`：`rows=[]`, `total=0`
- `monitor/job/log.vue`：`jobLogList=[]`, `total=0`

新增 `listFailureClearsRows.guard.test.ts` 静态守卫：四页 CASES 清单，逐 CASE 定位
`loadError=true` 后 8 行内必须有行集清空与 total 归零（缺一即红，fail-closed）；
合成双向（合规不误报、缺清空/缺归零/站点消失逐条点名）。

**变异实证**：从 user/index.vue 删掉清空语句 → 守卫立即红（"失败时未清空 userList"
+"未把 total 归零"），还原绿。

**四维度横查**：
- ① 同一判据副本：全仓 33 处 `loadError=true` 逐一分析——`useCrudTable`（基准，已清空）、
  `useRemoteOptions`/`useWidgetLoad`（下拉/组件，非列表空态）、`system/flow`（有意保留旧数据
  + `lastSuccessAt` 横幅声明）、`monitor/server`（首载失败整屏 + 刷新失败快照横幅）、
  `logininfor/MyLoginPanel`（`:137` 有 `v-if="loadError && loginList.length > 0"` 陈旧告警条）、
  `dict/data`、`notice/ReadUsers`、`role/authUser`、`role/selectUser`、`scimGroup`、`tenant/index`、
  `user/authRole`、`tool/gen/importTable`（均已清空）——其余为弹窗内列表/非 el-table 空态。
  本守卫承诺面精确限定为"无横幅/无告警 + 自称 useCrudTable 同口径"的 4 页，不误伤有意设计。
- ② 同一入口前后端口径：`loadError` 是纯前端 UX 态，无后端口径。
- ③ 同一 UI 模式其它组件：`ListEmpty` 单一实现，失败提示只在 `#empty` 槽——所有挂它的
  手写页都必须保证失败时进入槽（清空行集）或用横幅另行声明陈旧。
- ④ 共享工具：`useCrudTable` 基准 catch 未改；四个手写页各自 catch 独立补齐，无共享函数遗漏。

## 3 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | run-gates.py 18 把 | PASS 18 / FAIL 0 / UNRUN 0（287s，`_b314_baseline.log`） |
| AN-1 守卫+相关测试 | vitest 6 文件（守卫/listEmptyLoadError/user/pat/aiHistory/job） | 37 测试 PASS |
| 类型/lint | check-vuetsc.mjs / eslint 变化面 5 文件 | 全 PASS |
| eol | eol_discipline.py | 三仓全绿 |

## 4 不立项候选（逐条证伪）

- **AO 后端失败路径 5 方向**：事务中途失败有补偿/单事务、批量部分失败聚合返回、外部调用
  fire-and-forget outbox 是有意设计、SharedStore 不可用 fail-closed、清理失败有告警——
  均已有成熟守卫或属明确设计取舍，无真实受害者。
- **AP 门禁失败路径 5 方向**：判据源读取失败（json.load 异常 → return 2，抽查
  doc_baseline_check/e2e_assertion_scan 均 fail-closed）、子进程失败、基线 JSON 损坏、
  守卫假阴性、e2e 失败断言——逐条核对无假绿载体；两个"观察项"不产生错误结论、非缺陷。

## 5 悬挂/提交

- 起点悬挂 23 枚零新增；vue 提交后新增 1 枚 lint-staged WIP `f447366`（diff 仅 prettier 把两条长 expect 拆行、语义一致 ⇒ 内容已落地），归档包装 `f192ff8`（旧 tip `6ecc1be` + WIP 双父、tree=HEAD），基线 197→198 枚，终验 PASS 无新增。
- 提交序：stepby-vue `6596229`（AN-1 四页 + 守卫）→ 根仓 `2c169f7`（台账 + CHANGELOG + gitlink）。三仓干净、gitlink 逐字符一致、无残留进程。
