# b165 定向批台账（2026-11-08）：看守扫描面全 e2e 源码 + F166 展平收编 + 两套面对账行实测（a11y 断面 690→710 预存漏更正）

## 0 读数一览

| 面 | 读数 | 证据 |
|---|---|---|
| a11y 全站（71 路由） | **`PASS=710 / FAIL=0 / RECORDS=710` / 未发现无障碍问题**；对账行 **`缺口 0（豁免 0 / 已登记缺口 0）/ 冗余 11（豁免 11）`**（b164 对账层变更后本套面首次实测新读数） | `D:/tmp/b165_a11y.log`，A11Y_EXIT=0 |
| collect-warnings 全站 | **有信号的路由数 0/71**（11 类信号全 0）；对账行同上新读数 | `D:/tmp/b165_cw.log`，CW_EXIT=0 |
| F166 权威轮（r2） | **5/5 EXIT=0**：`tenant-space目录=true 路由数=41`（页面口径统一后的真实页面数）；④ `domain菜单=缺席 domain/list=拒绝(403)；nav菜单=缺席 tenant/menu/list=拒绝(403)`；③ 清理闭环 `用户5193删除=200 租户删除=200 本租户仍在列表=false 列表总行=0` | `D:/tmp/b165_f166_r2.log`（r1 为收编首跑，目录诊断误报 false，§3） |
| actsynth | **SYNTH_OK + 扫描器 8 条双向全绿**（b164 的 6 条 + b165 新增 2 条：注释提及不误中 / 缩进标记也算锚定）；真实源码看守**全 e2e 扫描面**下 main.mjs 声明 1 条；扫描面下限 10 fail-closed 在位；REAL_EXIT=0 | 终端留痕（§2） |
| 前端静态面 | vitest **272 文件 / 2676 例全过**（VITEST_EXIT=0）、eslint **EXIT=0**、vuetsc **522 条持平 / EXIT=0** | `D:/tmp/b165_vitest.log` / `b165_eslint.log` / `b165_vuetsc.log` |

## 1 立项：三个改进项的分析

- **看守扫描面（N-163-B 的完整形态）**：b164 的声明式标记在架构上已支持跨文件证据动作，但扫描面只覆盖 main.mjs——deep-e2e.mjs / 辅助件将来写证据行时仍要看守盲区。扩到 `tests/e2e` 全部 `.mjs`（递归、排除 reports/_logs/screenshots/node_modules）才真正成立。**新语义自带的坑在实施中识别并双向锁死**：扫描面含 guard 自己的源码，而 guard 的注释与错误文案里就有 "click-evidence" 字样——不锚定行首（`^\s*//\s*click-evidence`）就是每轮必红的自指误报；+2 条合成双向（"注释提及不得误中" / "缩进标记也算锚定"）+ 扫描面下限 10（"扫不到文件不得读成全部合规"，⑥）。
- **F166 展平收编**：b163 给 F166 自带了一个局部 `flat`（把 Layout 目录也计入展平数组）——同一语义存在两份实现（route-list.mjs 的 `flattenRouterPages` 是 b159 立的单一事实源），且局部版口径不纯（"路由数=54"混入 13 个目录/布局节点）。收编后页面口径统一（54→41 真实页面数），`tenant-space目录` 诊断改树查（目录节点本就不该出现在页面口径展平结果里）。
- **两套面整跑（b164 影响面的实测收尾）**：b164 §6 论证"同一把尺"不需复跑，但"对账行新读数在 a11y/cw 各自输出里正确"始终只有推理没有实测——本轮全站整跑把这一条从"同码路径推断"升级为"两处输出实测"（两套面对账行均为 `缺口 0 / 冗余 11`）。

## 2 实施

1. `action-inventory.mjs`：`scanEvidenceWindows` 标记判定改 `isMark`（锚定注释行首）；actsynth 真实源码扫描段改递归 `collectMjs(__dirname)`（skip 集合 reports/_logs/screenshots/node_modules/.git）+ 逐文件报告（有声明的文件打印声明数）+ 扫描面下限 fail-closed；evCases +2 条。
2. `main.mjs`：F166 ② 的局部 `flat` 删除，改 `import { flattenRouterPages } from './route-list.mjs'`；`hasTenantDir` 改 `findNodeByPath(tenantTree, 'tenant-space')` 树查（目录诊断不再依赖展平数组）。
3. `RUN-RECIPE.md`：**§3.140**（click-evidence 三条配方纪律：新增证据行写标记 / 锚定注释行首的原因 / 扫描面下限）+ **§3.141**（路径别名是归一化语义不是差集语义——PATH_ALIASES 的落点与豁免表从此的边界）固化配方。

## 3 首跑自曝（1 条，树形状是事实题）

**目录节点 path 带前导斜杠**：F166 收编首跑 `tenant-space目录=false`（此前 true）——`findNodeByPath` 按精确匹配 `'tenant-space'` 查，而平台树实测该节点 `path="/tenant-space"`（component=Layout，children=2）。修为斜杠归一比较（normSeg 两侧）。**"树长什么样"由盘上实测给出，不按记忆的形态猜**——b163 台账写的是"目录 3950（tenant-space）"，节点 path 的字节形态当时没有被记，本轮补上（平台树 `path="/tenant-space"` / 租户树同节点 children=null）。修正后权威轮 `tenant-space目录=true` 恢复。

## 4 预存问题修正：a11y 全站断面 690 停了两批

b163 补 /tenant-space 两页后，全站检查数应为 71×10=710，但 b163 只做了两新页单页取证（10+10），全站没有整跑——`current-baselines.json` 的 `a11y.checks` 停在 690（generatedAt 2026-11-06），AGENTS a11y 行现行读数也停在 690。**690→710 当时是推算，本轮全站实测坐实**（不是把推算签成结论）：`PASS=710 FAIL=0 RECORDS=710`。两处同步更新：`current-baselines.json`（checks=710 + source 追加 b165 记录）与 AGENTS 1043 行（现行读数 710 + b165 段，docnum 锚形状保持 `**710 检查 / 0 FAIL**`）。这是"增量轮只测变化面"节奏的一个结构性代价：**补页批之后的全站断面要等下一次全站跑才能坐实**——本轮等到了。

## 5 验证与影响面

- **改动面**：`stepby-vue/tests/e2e/action-inventory.mjs`（扫描面 + 2 自检）、`main.mjs`（F166 收编 + 树查）、`RUN-RECIPE.md`（§3.140/§3.141）、根仓 `AGENTS.md`（a11y 行 710）/ `TESTING.md`（b165 bullet）/ `current-baselines.json`（a11y.checks 710 + source）。**产品源码零改动**，嵌入产物未重建。
- **受影响面全部整跑**：actsynth（REAL_EXIT=0）、F166 首跑 5/5（自曝后修正）+ 权威轮 5/5、a11y 全站 710/0、cw 全站 0/71、vitest/eslint/vuetsc 全绿。
- **对开发库的影响**：F166 两轮各建 1 租户、全部闭环清理（列表总行=0）；getRouters 只读探测 1 次。
- **文档族**：提交前跑（docdelta 判未提交 .md 差异）。

## 6 按实登记

- **收口**：N-163-B 完整形态（看守扫描面 = 全部 e2e 测试源码，跨文件证据动作自动入看守）；b164 对账层变更的两套面实测收尾；a11y 断面 690→710 预存漏更正。
- **N-161-C 维持**：全量轮按十轮节奏顺延（本轮增量轮：actsynth / F166 / a11y / cw / 静态面，未整跑 main 全量与 deep）。

## 7 文档族与悬挂提交审计

- **文档族 31 把（--only 组合同 b164）**：**PASS 31 / FAIL 0 / UNRUN 0**（70s）——`docnum` 校验 a11y 行 `**710 检查 / 0 FAIL**` 与 `current-baselines.json` 的 a11y.checks=710 对齐（预存漏更正的修正落在锚形状内）；`docdelta` 判未提交 .md 差异（AGENTS/TESTING/RUN-RECIPE/台账）无标题吞失。
- **悬挂提交**：提交 `4fcc614` 留备份 **e4eca06**——**树哈希尺成立**（`git diff e4eca06^{tree} HEAD^{tree}` 空输出；三个 staged 文件全部预格式化，钩子零改写）⇒ 归档提交 `c891927`（parents=[d8d0680, e4eca06]），`refs/archive/lint-staged-backups` → c891927；`dispositions` **104 → 105 条**、archived commits 102 → 103。提交后 dangsynth / dangaudit 复跑见 git 段。
