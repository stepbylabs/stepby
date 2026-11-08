# 质量批次 b169（2026-11-08）——@click 无参绑定改显式调用（类型谎言消除 + 类型欠债 -20）

## 0 一句话

14 个页面 20 处工具栏 `@click="handleXxx"`（handler 签名 `(row?: T) => void`）改
`@click="handleXxx()"`——无参绑定把 MouseEvent 传成 row，靠 `pickId` 容错"碰巧正确"；
显式化后语义本就正确。vuetsc 棘轮 522→502。actgate 新产物复采零漂移。

## 1 立项分析与甄别

| 候选 | 分析 | 结论 |
|---|---|---|
| **click 无参绑定簇** | vue-tsc 报 20 处 `'(row?: T) => void' is not assignable to '((evt: MouseEvent) => any)'`——模板 `@click="handleUpdate"` 把 MouseEvent 实传给期望行对象的 handler；useCrudTable.handleUpdate 内 `row ? pickId(row[idField]) ?? ids[0] : ids[0]`，`MouseEvent['id']`=undefined ⇒ pickId null ⇒ 回落选中首项——**碰巧正确**（`:disabled="single"` 保证选中非空），但实参契约是"行对象"实收 MouseEvent 属类型谎言 | **做**——显式 `()` 调用，类型 + 运行时双修 |
| vuetsc DefaultRow 簇（103 条） | el-table slot row（`Record<string, any>`）传具体类型函数；EP 2.14.3 泛型 table 可修但 30 文件模板大改 | 跨批工程，本批不动 |
| vuetsc undefined 赋值簇（78 条） | 可选表单字段绑必选 prop——每处要业务判断（undefined=空 vs 0），机械改会变 UI 行为 | 跨批工程，本批不动 |
| N-167-A 复现 | cargo test 复跑 0 failed（本轮未复现瞬态） | 维持登记 |
| XSS 面审查 | v-html 9 处全部有防护（HeaderSearch highlightText 走统一 escapeHtml、DetailView 过 sanitizeHtml、job 页 i18n 非用户输入有注释论证）、window.open 全带 `noopener,noreferrer` | 该面健康（此前批次已收口） |
| debug 残留 | console.log 仅 3 处（2 测试文件 + 1 JSDoc 示例）、TODO/FIXME 0 | 干净 |

## 2 实施

- 14 文件 20 处：`@click="handleUpdate"` → `@click="handleUpdate()"`（行号导向批量修，
  仅匹配"引号内纯 handler 名"形态，带参调用/修饰符不受影响）；分布：webHook 4、
  alert/job/rateLimit/oauth×2 各 2、其余 9 文件各 1。
- **防复发不需要新规则**：vue-tsc 类型检查 + 棘轮（502）已挡住同类回归——绑定值签名
  不匹配是类型错误，任何回潮都会被棘轮红。

## 3 过程事实（非跳过）

1. **actgate gate 首跑 UNRUN（产物陈旧）**——预检正确拦截：13 个改动 .vue 比产物新
   507.9 分钟，"浏览器加载的必然不含这些改动"。这正是预检存在的理由（㉕）：修的是
   模板，不重建产物跑出来的读数是旧字节的。处置：`build:embedded` → `sync:embedded`
   （1035 文件镜像，入口 `index-GiDrYXFb.js`）→ gate 复跑。
2. **gate 复跑 EXIT=0**：新产物新鲜且与服务一致 / 463 动作 / 覆盖 462（99.8%）/
   点击 395（85.3%）/ backlog 42→42 / stateLocked 26→26 / **逐页明细与基线完全一致**
   ——14 页工具栏按钮（含修改/删除/导出）复采**零漂移**，运行时等价性由采集实测证明。
3. **静态面**：vitest 272 文件全过、eslint（14 文件）0、actsynth 0；vue-tsc 502
   （探针活性 2/2）。

## 4 权威读数

- vuetsc 棘轮基线 `tests/typecheck-baseline.json`：522 → **502**（`((evt: MouseEvent)`
  不匹配类 20 条清零；按码 TS2322=287 TS2345=156 TS2339=14 TS18047=12 TS18048=10
  TS2353=6 …）
- actgate gate（`D:/tmp/b169_act_gate2.log`，EXIT=0）
- axum 仓 frontend-dist 不入 git（gitignore）——构建镜像不产生提交

## 5 按实登记

- N-167-A 维持：cargo test 复跑 0 failed（本轮未复现，瞬态更稀疏）。
- N-161-C 维持：全量轮十轮节奏顺延（b170）。
- **N-169-A（新）**：vuetsc 类型欠债 502 条跨批清偿工程——DefaultRow 簇（103，30 文件，
  EP 泛型 table 方案）与 undefined 赋值簇（78，逐处业务判断）两条主线，每批按文件清、
  棘轮只许降。

## 6 文档面

- TESTING b169 bullet；AGENTS 前言 981 (b) 段是 1885 断面历史叙述不动（502 由棘轮
  基线自管，不在 docnum 正控键内）。
- RUN-RECIPE 不加节：显式调用是一次性修复 + 类型棘轮防复发，无新配方语义。

## 7 悬挂提交审计

提交 `f53ba10` 留备份 **6d9c976**——**树哈希尺成立**（git diff 空输出；14 个 staged
文件均预格式化，钩子零改写，预防连续第六批生效）⇒ 归档提交 `9047df4`
（parents=[85505cb, 6d9c976]），`refs/archive/lint-staged-backups` → 9047df4；
`dispositions` **108 → 109 条**、archived 106 → 107。提交后 dangsynth / dangaudit /
docnum 复跑见 git 段。
