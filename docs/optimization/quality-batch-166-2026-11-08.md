# b166 定向批台账（2026-11-08）：承诺面证据窗看守（perRoute.ev）+ 全量门禁电池

## 0 读数一览

| 面 | 读数 | 证据 |
|---|---|---|
| actgate update 权威轮 | **463 动作 / 覆盖 462（99.8%）/ 点击证据 395（85.3%）/ 基线已更新（ev 落盘）**，EXIT=0；首跑被 `ReferenceError: toolbar is not defined` 拦下（§3），基线文件未写坏（抛错先于 writeFileSync） | `D:/tmp/b166_act_update1.log`（首跑存证）/ `b166_act_update2.log`（权威） |
| actgate gate 复核 | **`✅ 覆盖率棘轮通过 99.8% ≥ 99.8%` / backlog 42→42 / stateLocked 26→26 / 行内面 98.5% / `✅ 逐页明细与基线完全一致`**，EXIT=0——ev 落盘后既有判定**零漂移** | `D:/tmp/b166_act_gate1.log` |
| actsynth | **REAL_EXIT=0**：扫描器 **12 条双向**（b165 的 8 + b166 承诺面 4）；真实看守双通道——click-evidence 声明 1 条 + **承诺面 ev 名单 72 个承诺名全部在套件源码 ±3 行内**（prettier --write 后复验仍全绿，看守自证无破坏） | 终端留痕（§2） |
| 基线 ev 落盘 | 71 页全带 `ev`，去重 **72 个承诺名**；prettier 归一后实质 diff 223/73 行（ev 数组 + generatedAt + rt 数据态） | `git diff` + §4 |
| 全量门禁电池 | （见 §5，电池读数在收口时补记） | `D:/tmp/b166_gates_full1.log` |

## 1 立项：承诺面看守（b165 扫描面扩展遗留的最后一块盲区）

b165 把 click-evidence 标记的扫描面扩到全部 e2e 源码，但**既有**证据行不在看守面内——
deep-e2e.mjs 有 **240 处 `.click(`** 且 0 条标记，形态各异（链式 / 多行 / 助手封装），
逐行补标记不可行。更优解不在"标记"而在**持久化**：b163 的根因是"运行时事实采集完就散"——
`interacted()` 判定结果只进当轮报告（不入 git），折行破坏的下次发现要等 actgate 全量采集
（约 6 分钟）的棘轮红。把"谁有证据"记进基线（`perRoute.ev`），actsynth 用 **actgate 同一把尺**
（`makeInteractionChecker`）对承诺名断言证据窗——破坏在电池内秒级红，且天然覆盖
main/deep-e2e/modules 全部源码。**bl（补测队列）刻意不进看守**：它承诺的恰是"还没补"。

## 2 实施

1. `action-inventory.mjs` 本体：`--update-baseline` 给每页记 `perRoute[path].ev`（该页有点击证据的动作名，升序；从 `p.toolbar/p.rowActions` 的 `clicked` 布尔推导）+ 基线 note 补 ev 语义。
2. 纯函数 `promiseEvidenceGaps(baseline, sources)`：收集基线全部 ev 名 → `makeInteractionChecker`（与 actgate 同尺、含 coverageKeys 归一）逐名断言 → `{comparable, checked, missing}`。**ev 是增量字段**：缺 ev 的旧基线 ⇒ 不可比（打印、不判红），不需要口径戳升级也不触发 UNRUN。
3. actsynth 看守块（真实基线 × 真实源码）+ 自检 **4 条双向**（旧基线不可比不误报 / ev 在场全绿且 bl 不进面 / ev 被折走点名 / 空基线不可比——"扫不到不读成全绿"，⑥）。
4. `RUN-RECIPE.md` **§3.142**：承诺面看守的配方与理由（为什么标记覆盖不了既有行、为什么 bl 不进面、为什么不需要口径戳）。

## 3 首跑自曝（1 条，作用域题）

`ev: [...toolbar, ...rowActions]…` 首版直接引用了**采集循环的局部变量** `toolbar`——而写基线的代码在 `main()` 顶层作用域，那里只有 `pages`（每页 rec 数组）。`ReferenceError: toolbar is not defined` 让落盘求值当场失败；**基线文件未写坏**（抛错先于 `writeFileSync` 的参数求值），盘上仍是 b164 版基线。修为 `p.toolbar / p.rowActions`（每页 rec 自带 clicked 布尔）后 update 权威轮 EXIT=0。教训同 b165 的目录 path：**变量在哪个作用域由代码结构决定，不由直觉决定**；而"抛错先于落盘"保证了首跑失败零副作用（fail-closed 的又一个实例）。

## 4 验证与影响面

- **改动面**：`stepby-vue/tests/e2e/action-inventory.mjs`（ev 写入 + promiseEvidenceGaps + 看守块 + 4 自检）、`action-inventory-baseline.json`（ev 落盘，71 页/72 名）、`RUN-RECIPE.md`（§3.142）。**产品源码零改动**，嵌入产物未重建。
- **受影响面全部整跑**：actsynth（REAL_EXIT=0，prettier 后复验仍全绿）、actgate update 权威轮（EXIT=0）+ gate 复核（EXIT=0、逐页明细与基线完全一致——ev 增量字段对既有判定零漂移）。
- **对开发库的影响**：actgate 两轮只读采集，无写库。
- **文档面**：RUN-RECIPE §3.142；TESTING b166 bullet；AGENTS actgate 行（ev 语义与基线读数，数字不变故只补语义描述）；current-baselines.json 键值不变（actgate 数字同 b164）。

## 5 全量门禁电池（b164/b165 未跑面的收口）

b164/b165 两批只跑了文档族 31 把 + actgate/a11y/cw/F166/静态面——电池里后端 libtest、fmt/clippy、perfbudget、数据面 12 把（storm/clickfail/testdata/dbstate/tzaudit/endpcov 等）自 b163 后没整跑过。本轮全量电池 107 把整跑（825s）：

- **PASS 105 / FAIL 0 / UNRUN 2**（backendlog / operlog）——两把 UNRUN 是**增量轮的既定诚实终态**（b152 先例）：`operlog` 的口径闸要求判定窗口覆盖最近一次 deep-e2e 全量轮的自证窗口（当前停在 2026-11-02），增量轮没有 deep 全量断面 ⇒ "未命中 N 条"是窗口选错不是豁免该撤销；`backendlog` 补跑（全日日志）同样"窗口内零 tracing 记录"不作数。**增量轮没有"补跑成 PASS"这条路**（b152 定案），UNRUN 不折算成 PASS，等价读数如实记 105/0/2。
- 电池内 `actsynth` **PASS 0.7s**（含 b166 承诺面看守通道——ev 落盘后看守从"不可比"翻为"72 名全绿"）；`actgate` 电池内复跑与独立 gate 复核互证。
- 启动自曝 1 条：首跑命令把 `MSYS_NO_PATHCONV=1` 用在了**脚本路径**上——该旗标本意是防"参数值里的 POSIX 路径被误转"（如 `--route=/system/user`），对脚本路径自己它反而**禁止了正当转换**，Windows python 把 `/d/Projects/...` 读成 `d:\d\Projects\...`（Errno 2）。修为 cd + 相对路径。教训：**NO_PATHCONV 保护的是参数值，不是调用路径**。

## 5b 按实登记（电池）

- **收口**：证据窗看守三代演进收官（b163 手工清单 → b164 声明式标记 → b166 承诺面持久化）——三层叠加：标记管"新写的证据行"，ev 管既有的全部证据，actgate 管运行时增量；deep-e2e 的 240 处点击从此在 actsynth 有秒级看守。
- **N-161-C 维持**：全量轮按十轮节奏顺延（本轮增量轮；电池整跑含 actgate 全量复跑，main 全量与 deep 全量仍留 b170——operlog/backendlog 两把 UNRUN 也随全量轮的 deep 断面自然转绿）。

## 6 按实登记

- **收口**：证据窗看守三代演进收官（b163 手工清单 → b164 声明式标记 → **b166 承诺面持久化**）——三层叠加：标记管"新写的证据行"，ev 管既有的全部证据，actgate 管运行时增量；deep-e2e 的 240 处点击从此在 actsynth 有秒级看守。
- **N-161-C 维持**：全量轮按十轮节奏顺延（本轮增量轮；电池整跑含 actgate 全量复跑，main 全量与 deep 全量仍留 b170）。

## 7 悬挂提交审计

提交 `4754743` 留备份 **75479bb**——**树哈希尺成立**（`git diff 75479bb^{tree} HEAD^{tree}` 空输出；三个 staged 文件均预格式化，钩子零改写，预防连续第三批生效）⇒ 归档提交 `6fe2377`（parents=[c891927, 75479bb]），`refs/archive/lint-staged-backups` → 6fe2377；`dispositions` **105 → 106 条**、archived commits 103 → 104。提交后 dangsynth / dangaudit / docnum 复跑 PASS（见 git 段）。
