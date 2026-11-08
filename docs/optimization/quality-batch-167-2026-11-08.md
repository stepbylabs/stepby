# b167 定向批台账（2026-11-08）：证据窗判定严判（注释行自证洞根修）+ 活性验证 + MSYS 旗标语义固化

## 0 读数一览

| 面 | 读数 | 证据 |
|---|---|---|
| 盘上变异活性验证（承诺面看守，76(b) 先证活性） | 变异 deep-e2e「下载」证据点 ⇒ **不红**（some 语义多命中点稀释——与 actgate 本体同尺，非看守失灵）；变异 main.mjs「关闭此标签」证据组（唯一证据点，插 2 行把声明推到 ±3 外）⇒ **双通道红**：`❌ 证据窗丢失：main.mjs:23174` + `❌ 承诺名证据窗丢失：「关闭此标签」`；还原 ⇒ 双绿 | 终端留痕（§2）；变异零残留（git diff 空） |
| **真实缺陷发现与根修（b167 主收获）** | 严判暴露：**注释行里的 `.click(` 字样被 `isInteractionLine` 当成交互行**——b164 给「关闭此标签」加的三行标记注释把真实声明推到名称 5 行外，**本体（actgate）靠注释假证据判绿养了两批**（点击证据 395 里含 1 条假成分）。根修三件：① `makeInteractionChecker` 默认排除注释行（本体与看守同尺严判）；② `scanEvidenceWindows` 同步严判；③ main.mjs F165 ③ 证据组重排（三行说明合并为一行 click-evidence，声明挪回名称 ±3 窗内） | §2–§3 |
| actgate update+gate 权威轮（严判后） | **463 动作 / 覆盖 462（99.8%）/ 点击证据 395（85.3%）——与修复前逐数相同**：假证据仅「关闭此标签」一处且已修真，其余 394 条全是真点击；gate `✅ 逐页明细与基线完全一致` / backlog 42→42 / stateLocked 26→26 / 对账行缺口 0 / 冗余 11；**基线实质 diff 仅 generatedAt**（ev/k/bl 零漂移） | `D:/tmp/b167_act_update1.log` + `b167_act_gate1.log`，双 EXIT=0 |
| actsynth | **REAL_EXIT=0**：扫描器 **13 条双向**（b166 的 12 + b167 新增「注释行里的 .click( 字样不得自证」）+ 真实双通道全绿；prettier 后复验仍 0 | 终端留痕 |
| RUN-RECIPE | **§3.143**：`MSYS_NO_PATHCONV` 保护的是**参数值**不是调用路径（b166 电池首跑 Errno 2 的根因固化：脚本路径用 cd+相对路径，参数值才加旗标） | `tests/e2e/RUN-RECIPE.md` |

## 1 立项：活性验证（先证活性再谈条数，76(b)）

b166 承诺面看守上线时只有合成用例（ promiseEvidenceGaps 的 4 条双向），**真实源的盘上变异**没做过——"判据逻辑对"与"判据在真实文件上真的会红"之间隔着 coverageKeys 归一、some 语义、行号漂移三层现实。b167 第一件事就是补活性验证，结果**第一铲就挖出真缺陷**（§3）——这正是 76(b) 存在的理由。

## 2 活性验证过程（两段）

1. **deep-e2e「下载」（行 6705 注释 + 6706 点击）**：插 4 行把点击推出 ±3 窗 ⇒ actsynth **不红**。定性：`interacted`/看守是 **some 语义**（coverageKeys 命中的**任意一处**名称行 ±3 窗内有交互行即算有证据）——deep-e2e 里「下载」多处出现，其它证据点健在 ⇒ 本体同样不会红。**这不是看守失灵，是同尺语义**；变异要选**唯一证据点**的名字（python 简查 17 个候选，但其字面匹配与真实 coverageKeys 归一有偏差）。
2. **main.mjs「关闭此标签」（b163 真实事故原型、ev 名单成员、唯一证据点）**：在标记注释与声明之间插 2 行 ⇒ 首跑 actsynth **仍绿**——第二铲挖出真缺陷（§3）；`makeInteractionChecker` 严判修复后复跑同一变异 ⇒ **双通道红**（click-evidence 扫描段 + 承诺面 ev 各自点名）；还原 ⇒ 双绿，git diff 零残留。

## 3 真实缺陷：注释行自证洞（本体被假证据养了两批）

- **洞的形状**：`isInteractionLine` 只看文本形态（INTERACTION_RE + DEFINITION_RE 反查），**注释行与代码行同判**。b164 给 F165 ③ 证据组加三行说明注释（其中两行写着 ".click(" 字样），声明行被推到名称行 5 行外——超出 ±3 窗，但窗内的**注释行**命中 INTERACTION_RE ⇒ 本体判"有证据"。
- **为什么两批没发现**：actgate 本体与看守同用 `isInteractionLine` ⇒ 看守对本体同款误判免疫（同盲区）；`--gate` 的逐页明细对账只比数量（点击 395 稳定）不比证据真伪。
- **根修**：① `makeInteractionChecker(sources, {strict})`——**默认排除注释行**（`/^\s*\/\//` 判定），本体 `interacted` 与看守 `promiseEvidenceGaps` 同尺同语义（旧行为留 `{strict:false}` 对照通道，当前无调用方）；② `scanEvidenceWindows` 内联同款排除；③ 证据组重排（见 §4）。
- **影响面核算**：严判后 update 权威轮点击证据 **395 不变**——假证据全库仅此一处（重排后归真），**读数零漂移**，不需要口径戳迁移。

## 4 F165 ③ 证据组重排（真窗恢复）

三行说明注释合并为一行 `// click-evidence：…`（保留全部关键信息：b163 折行事故 + b167 自证洞 + 声明挪回窗内），声明行回到名称行 +3（`const chipClose` → 1 行标记 → 1 行 prettier-ignore → 2 行声明）。**prettier-ignore 与标记行共存的三行结构是紧凑下限**（标记 + prettier-ignore + 声明 = 3 行，说明只能合并进标记行）——这本身就是配方：**标记行注释可以长，但不能超过一行**（超出会把声明推窗，且新自检会红）。

## 5 验证与影响面

- **改动面**：`stepby-vue/tests/e2e/action-inventory.mjs`（严判 ×2 + 自检 +1）、`main.mjs`（证据组重排）、`RUN-RECIPE.md`（§3.143）、基线（仅 generatedAt）。**产品源码零改动**。
- **受影响面全部整跑**：actsynth（REAL_EXIT=0，13 条自检 + 双通道）、actgate update+gate（双 EXIT=0、逐页一致、基线零漂移）、盘上变异两段（红/绿/还原）、prettier 复验。
- **变异零残留**：deep-e2e.mjs 的 4 行 MUTATION 由 `git checkout --` 还原（第一次变异后未及时还原，收口核查 `git diff` 抓到）；main.mjs 由 Edit 反向还原。

## 6 按实登记

- **收口**：证据窗判定语义统一（本体 = 看守 = "非注释交互行"）；活性验证补齐（b166 看守的盘上变异证明）；MSYS 旗标语义固化（RUN-RECIPE §3.143）。
- **N-161-C 维持**：全量轮十轮节奏顺延（b170）。

## 7 悬挂提交审计

提交 `346d46b` 留备份 **0f49957**——**树哈希尺成立**（git diff 空输出；四个 staged 文件均预格式化，钩子零改写，预防连续第四批生效）⇒ 归档提交 `ac9138e`（parents=[6fe2377, 0f49957]），`refs/archive/lint-staged-backups` → ac9138e；`dispositions` **106 → 107 条**、archived 104 → 105。提交后 dangsynth / dangaudit / docnum 复跑 PASS（见 git 段）。
