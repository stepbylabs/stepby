# b164 定向批台账（2026-11-08）：对账豁免表清零 + 证据窗看守自动发现 + 能力位条件链路（三项挂账全收）

## 0 读数一览

| 面 | 读数 | 证据 |
|---|---|---|
| actgate 权威轮（update + gate） | update **463 动作 / 覆盖 462（99.8%）/ 点击证据 395（85.3%）/ 基线已更新**（EXIT=0）；gate **71:71 页落定（最慢 /monitor/server 3622ms）/ 通道=请求静默 71、时间兜底 0 / `✅ 覆盖率棘轮通过 99.8% ≥ 99.8%` / backlog 42→42 / stateLocked 26→26（基线页范围）/ 行内面 98.5% ≥ 98.5%（分母 65）/ `✅ 逐页明细与基线完全一致`**（EXIT=0） | `D:/tmp/b164_act_update1.log` + `D:/tmp/b164_act_gate2.log` |
| **对账行（豁免表清零首次生效）** | `共享清单对账：后端页面 60 / 清单 71 条 ⇒ 缺口 0（豁免 0 / 已登记缺口 0）/ 冗余 11（豁免 11）`——**缺口 1→0、冗余 12→11**，无"缺口结清 ℹ"提示（exemptExtra 删键不触发 closedExtra，knownMissing 本就空） | 同上两份日志 |
| F166 首跑 + 权威轮（各 5/5） | ① 开租户 `code=200 tenant_id=2647`（首跑）/ 2648（权威）；② 泄漏=[]；**④ `能力位态=domain:关(默认) / nav:关(默认)；domain菜单=缺席 domain/list=拒绝(403)；nav菜单=缺席 tenant/menu/list=拒绝(403)`**；③ 清理闭环 `用户5190删除=200 租户删除=200 本租户仍在列表=false`（权威轮 5191/2648） | `D:/tmp/b164_f166.log`（权威）；终端留痕为首跑 |
| actsynth 自检 | **SYNTH_OK + 6 条新双向全绿**（别名折叠 2：正向/对称；证据窗扫描器本体 4：正向/折行丢失复刻 b163 事故形状/无标记不误报/多条独立）+ 真实源码看守 `main.mjs 声明 1 条 click-evidence，每条 ±3 行内均有真实点击`；**REAL_EXIT=0** | 终端留痕（§3） |
| a11y / collect-warnings | 本批**零产品改动**，共享清单页数不变（71）⇒ 两套面不受影响（route-list 的 ROUTES 未动，动的是对账比较层）；对账面经由 `runRouteCoverageGate` 自动受益（同一实现对账行） | §6 影响面分析 |

## 1 立项：三项挂账的更优解分析

b163 剩三项挂账，本批逐一分析后全部收口（前两项按更优方案落地，第三项按节奏维持）：

- **N-163-B（看守只保护已登记的名字）**——原方案是"将来新增证据动作时手工同步登记 `evidenceWindowGuards` 条目"，这是**把结构性缺口留给纪律**（忘登记 = b163 根因链原样复发）。更优解：**声明式标记 + 自动发现**——证据行处写 `// click-evidence`（与必须写的 `// prettier-ignore` 同处，是写证据行时的自然动作），扫描器找出测试源码中全部标记并逐条断言 ±3 行内有真实 `.click(`。新增证据动作**自动入看守，无清单可漏**；扫描器本体另由 4 条合成双向锁死（"看守也要被看守"）。
- **对账豁免表最后 1 条（/dashboard/index 别名，缺口 1 的唯一成员）**——豁免是**把语义相同的路径当成差集成员再人工解释**，且 exemptMissing 与 exemptExtra 两条理由互指（"见同一条理由"）。更优解：**别名是归一化语义，不是差集语义**——`PATH_ALIASES` + `canonicalPath` 在归一化层折叠，差集天然为空，豁免表清零（exemptMissing `{}`、exemptExtra 删 `/dashboard` 条目 12→11）。对账行从"缺口 1（豁免 1）"的常驻噪声变成"缺口 0"。
- **N-163-A（租户开启能力位后两页健康未测）**——b163 时按"后端将来给租户开启 domain 能力位"理解；本批查实机制后方案升级：能力位是 `tenant.domain_self_service` / `nav.l3`（`features.rs` 注册表，默认 off），开启后 `unlocked_capability_perms` 按 **perms 粒度**解锁 + 治理回填只给 **role 2 模板**（`initialize/tenant.rs` "一剔一补"）⇒ **新建租户**即得菜单。F166 ① 建的正是新租户 ⇒ 判定可写成**自适应三态**：菜单面与 API 面成对同态（关 ⇒ 双缺 / 开 ⇒ 双在 / 混合必红），当前默认关即实测"双缺"，将来开启自动升格"双在"——**挂账变常驻判据，且不需要人为干预**。

## 2 三项实施

1. **PATH_ALIASES 归一折叠**（`route-list.mjs`）：`canonicalPath = normPath 后查别名表（键值两侧登记时写自然斜杠形式，运行时预归一为 `CANONICAL_ALIASES`——首版直接用原始键查表被自检当场抓红：键 `/dashboard/index` 对 normPath 后的 `dashboard/index` 查不中，"归一化必须发生在比较的两边"这条 b159 教训在别名表上复现）；`routeCoverageReport` 两侧差集全走 `canonicalPath`。三处消费方（actgate / a11y-full / collect-warnings 经 `runRouteCoverageGate`）自动受益。
2. **scanEvidenceWindows 自动发现**（`action-inventory.mjs`）：纯函数（`found`/`lost` 行号集）+ actsynth 真实源码扫描（main.mjs，声明数打印可目视）+ 4 条合成双向；手工 `evidenceWindowGuards` 数组退役。F165 ③ 证据行加 `// click-evidence` 标记（prettier-ignore 保持钉住）。
3. **F166 ④ 能力位条件链路**（`main.mjs`）：`domMenu ⇔ domApi`（`/tenant-space/my-domain` 菜单在场 ⇔ 租户 token `GET /system/tenant/domain/list` 200）、`navMenu ⇔ navApi`（`/tenant-space/my-nav` ⇔ `GET /system/tenant/menu/list`）**两对独立同态**（能力位各自独立解锁，互不绑债）；无租户 token ⇒ ④ 红（fail-closed）。JSDoc 同步（变异预言 +1：④红）。

## 3 首跑自曝（1 条，判据的坑）

**别名键没归一**：首版 `canonicalPath` 用 `PATH_ALIASES` 原始键（带斜杠）查表，而 normPath 之后的路径无斜杠 ⇒ 两条新自检用例当场红（`实际 {"missing":["/dashboard/index"],"extra":["/dashboard"]}`）——**这条自检线正是为本批新语义建的，上线第一轮就抓到自己的第一版实现**（前言 ⑥"反脆弱必须配正控"的又一次实例化）。修法：`CANONICAL_ALIASES` 模块加载时预归一（键值两侧都 normPath），登记形式与查表语义解耦。修后 actsynth REAL_EXIT=0。

## 4 权威轮与影响面

- **改动面**：`stepby-vue/tests/e2e/route-list.mjs`（别名 + 豁免表清零）、`action-inventory.mjs`（scanEvidenceWindows + 6 条自检）、`main.mjs`（F166 ④ + F165 ③ 标记）、`action-inventory-baseline.json`（update 轮重生成，逐页无差异）。**产品源码零改动**，嵌入产物未重建。
- **受影响面全部整跑**：actsynth（REAL_EXIT=0）、F166 首跑 5/5 + 权威轮 5/5、actgate update+gate 权威轮（EXIT=0，逐页明细与基线完全一致）。
- **对开发库的影响**：F166 两轮各建 1 租户、全部闭环清理（③ 断言本租户缺席 + 列表总行=0）；无探针残留。
- **文档面**：AGENTS actgate 行首段追加 b164 读数（锚内 ≤120 字：104 字符）；TESTING 逐页动作清单行 + 增量轮读数段更新；current-baselines.json 键值全部不变（features=166 / pages=71 / actions=463）。

## 5 按实登记

- **收口**：N-163-A（F166 ④ 能力位条件链路常驻自适应判据——菜单面与 API 面成对同态，链路变化永不静默）、N-163-B（证据窗看守声明式自动发现——手工登记退役，新增证据动作写 `click-evidence` 标记即自动入看守）、对账豁免表清零（缺口 1→0，`knownMissing` 与 `exemptMissing` 双空，清单外页面由对账面直接判红且无豁免缓冲）。
- **N-161-C 维持**：全量轮按十轮节奏顺延（本轮增量轮，只测变化面：actsynth / F166 / actgate update+gate）。

## 6 a11y / collect-warnings 不复跑的理由（影响面分析，非跳过）

本批动的对账比较层（`routeCoverageReport`）只影响**对账行文本与差集判定**；a11y-full / collect-warnings 的**采集清单**来自 `ROUTES`（未动，71 条），逐页取证行为不变。两套面的对账行经由 `runRouteCoverageGate` 消费同一实现——actgate 权威轮已实测该实现的新读数（缺口 0 / 冗余 11），同一次比较逻辑在两套面里是同一份代码路径（b161 收敛的单一实现），不复跑不是省事，是同一份字节上的同一把尺（㊲：改正文档数字前先确认它真由这把尺给出）。若后续电池轮触发两套面，对账行自动带新读数。

## 7 文档族与悬挂提交审计

- **文档族 31 把（--only 组合：mdtable/heading/entryglue/dupdoc/mdsurf/docdelta/metricsdoc/prettier/docnum/dialect/recover/assertscan/nclaim/ncite/pcdisc/flagdisc/eolcheck/dangsynth/dangaudit/plansynth/plan）**：**PASS 31 / FAIL 0 / UNRUN 0**（64s）——`docnum` 按锚捕获 b164 actgate 行首段（≤120 字：实测 104 字符）；`docdelta` 判未提交 .md 差异无标题吞失；`dangaudit` 提交前复跑 103 条处置 0 新增。首跑被 `--only mdtable,heading,…` 拦下（**整个逗号串被当单个子串**，UNRUN 2 且给出最接近门禁名——旗标误用被门禁自己挡住，前言 ⑨ 的 fail-closed 形状），改逐项 `--only` 后过。
- **预防生效（b163 教训落地）**：commit 前对四个测试文件按钩子同款 `prettier --write` 预格式化（main.mjs unchanged；基线 json 从 583 行 diff 缩到 2 行 = generatedAt + `/monitor/audit-dashboard` 的 rt 数据态微调 30→29），actsynth 复验 REAL_EXIT=0 ⇒ 提交时钩子 **eslint --fix / prettier --write 零改写**。
- **悬挂提交**：提交 `def5062` 留备份 **4dfae60**——**树哈希尺成立**（`git diff 4dfae60^{tree} HEAD^{tree}` 空输出 = 逐字节相同，与 b163 d155bb4 差 1 文件的情形不同；预格式化让钩子无事可做）⇒ 归档提交 `d8d0680`（parents=[2cbe17e, 4dfae60]，tree 复用备份），`refs/archive/lint-staged-backups` → d8d0680；`dispositions` **103 → 104 条**（处置文本记"树哈希尺成立 + 预防生效"）、archived commits 101 → 102。提交后 dangsynth / dangaudit 复跑见 git 段。

