# 批次一百五十九（b159）· 增量轮 · 2026-11-08

> 主题：把「共享清单有没有洞」从一次顺手测量变成**每轮全量跑批自己证明一遍**的对账面
> （收 b158 N-158-A）；顺带把 b158 按实登记的产品侧变异 **M-B** 补上（收 N-158-B）。
> 轮次档位：**增量轮**（全量轮排在 b160）。

## 0 本轮的立项问法

b158 量出了缺口：`getRouters` 60 页 vs 共享清单 59 条、差集 13（豁免 3）、**10 页从未被
a11y / collect-warnings / action-inventory 任何一套扫过**。但那是一次性测量——没有任何东西
阻止清单再长出新洞，"10 页"也没有生效路径让它可见。本轮问的是：这个数能不能每轮自己刷新，
并且**多出一张新脸就当场红**？

## 1 对账面：`route-list.mjs` + `action-inventory.mjs`

### 1.1 落法：纯函数 + 上界基线 + 棘轮，全放在清单自己的文件里

- `flattenRouterPages(routers)`：后端菜单树 ⇒ 真实页面路径（`component` 不是
  `Layout` / `ParentView` / `InnerLink` 的节点；隐藏页也算页面，它们可直达）。
- `routeCoverageReport(pages, routes)`：归一化集合差（`missing` / `extra`）。
- `ROUTE_COVERAGE_BASELINE`：差集的**上界**基线——`exemptMissing`（3 条，逐条带理由）、
  `knownMissing`（b158 实测的 10 页）、`exemptExtra`（12 条"隐藏可直达/带参/别名"，逐条带理由）。
- `coverageGateProblems(report, baseline)`：棘轮判定——**新增缺口即红**（清单外多出一张
  谁都不认识的页面 = 三套采集面又瞎一页）、**结清不红**（knownMissing 里的页面补进了清单 ⇒
  ℹ 提示从常量移除，减法永远允许）、**豁免必须带理由**（空理由的"豁免"不是豁免）。

### 1.2 接线：动作清单启动时（浏览器之前）

`action-inventory.mjs` 在产物预检之后、浏览器启动之前做对账：API 登录（与
`check-routers.mjs` 同一条通道）→ `getRouters` → 对账 → 打一行
`共享清单对账：后端页面 60 / 清单 59 条 ⇒ 缺口 13（豁免 3 / 已登记缺口 10）/ 冗余 12（豁免 12）`。

- `--gate` 与 `--update-baseline` 下出现基线外差异 ⇒ **exit 1**（点名每一页 + 动作：
  补清单，或带理由登记豁免）；普通跑只报告。
- `--route=` 单页模式跳过（对账是整表性质，单页没有分母）。
- 取不到 `getRouters` ⇒ **fail-closed exit 2**："页面覆盖"一词没有事实基础时不得继续扫。
- 放在浏览器之前：对账红就不必烧完 10 分钟扫描才失败。

### 1.3 为什么本体不进门禁电池

对账本体需要活后端 + 凭据，与 `main` / `deep` / `a11y` 同一条边界（`run-gates.py` 头注
"浏览器级套件刻意不在本清单"）。进电池的是它的**自检**：`action-inventory --selftest` 新增
**9 条双向**（新增即红 / 已登记缺口不红 / 豁免不计红 / 空理由不算豁免 / 结清给
`closedMissing` / 冗余新增即红 / 冗余豁免不红 / 归一化 / 页面口径），随 `actsynth` 进电池——
棘轮入口的可信度每轮都验，本体的红绿由每轮全量跑批自己出。

## 2 N-158-B 补课：产品侧变异 M-B（补上 b158 未做的那一支）

- 变异：`src/views/flow/designer/index.vue` 保存按钮的
  `:disabled="graphDirty && !graphOverwriteConfirmed"` 前置 `false &&`（守卫永不生效）；
- 重建嵌入产物（入口 `index-BExCINX2.js`）→ 单跑功能 164：**只有 ② 红**
  （`徽标可见=true 保存禁用=false`，其余 ⑤ 条全绿）——与 b158 写下的预测**逐字一致**；
- 还原（`diff -q` 与备份逐字节相同）→ 重建（入口 `index-B-oWEnYs.js`）→ 功能 164 **7/7**。

至此功能 164 的三支变异（M-A / M-B / M-C）全部由本轮或上轮实测背书，红集合
{②③} / {②} / {④} 两两不同。

## 3 自曝

1. **自检第一跑就红 2 条，红的是棘轮自己**："豁免不计红"与"冗余豁免不红"当场假红——
   豁免表键带前导斜杠（`'/b'`），查找时却用归一化后的键（`'b'`）⇒ **永远查不中**。
   修法是把归一化放到**比较的两边**（`exemptReasonOf` 统一出口），并顺手把"理由必须非空"
   钉进同一条查找里。这正是判据要自检的原因：这个缺陷在真实基线上**不可见**（豁免恰好
   全部失效 = 全部按"新脸"处理 ⇒ 会把 3 + 12 条可解释差集全判红），但它迟早会在
   第一次真豁免时把人引去改产品而不是改查找。
2. **同源重建 ⇒ 同哈希，在本仓不成立**：`vite.config.ts:85/101` 往包里注入
   `__BUILD_TIME__`（`new Date().toISOString()`）⇒ 每次构建入口 chunk 名必变
   （本批三次构建：`IrkQPMJ8` → `BExCINX2`（变异）→ `B-oWEnYs`（还原））。
   各台账引用入口 chunk 时必须**以当轮预检行为准**，不得跨批比对哈希；build-freshness
   判的是"dist 与服务一致"，不是"与上一批一致"。

## 4 权威读数

| 面 | 读数 | 日志 |
|---|---|---|
| actgate `--gate`（含新对账面） | `共享清单对账：后端页面 60 / 清单 59 条 ⇒ 缺口 13（豁免 3 / 已登记缺口 10）/ 冗余 12（豁免 12）`；**59 页 / 422 动作 / 覆盖 421（99.8%）/ 点击证据 357（84.6%）/ backlog 42→42 / stateLocked 23→23 / 行内面 98.4%（分母 64）/ 59:59 页落定 / `✅ 逐页明细与基线完全一致`**（最慢 `/monitor/server` 3640ms，通道=请求静默 59 / 时间兜底 0，数据事件 1001、下溢 0；入口 `index-B-oWEnYs.js` / 163287 字节） | `D:/tmp/b159_actgate_gate.log` |
| F164（还原字节） | **7 项判定 / 7 通过 / ❌0 / 0 SKIP**、EXIT=0 | `D:/tmp/b159_f164_green.log` |
| M-B 变异 | **只有 ② 红**（6/7，EXIT=1） | `D:/tmp/b159_mutB.log` |
| actsynth 自检 | **+9 条双向**（共享清单对账族），总串由脚本自打 | `--selftest` 控制台 |
| 门禁（受影响面） | `actsynth` / `docnum` / `mdtable` / `docdelta` / `prettier` / `plan` 逐条 EXIT=0 | `C:/Users/Jeff/AppData/Local/Temp/stepby-gates.log` |
| 文档族 34 把 | **PASS 34 / FAIL 0 / UNRUN 0**（53s；`docnum` ✅ JSON 22 项 + 派生 1 组；`prettier` 采集面 848 / 不合规 **42** ≤ 基线 46 且成员无新增；`docdelta` 采集面 = 本轮未提交的 `.md` 差异（含本台账与悬挂审计节）⇒ `R1 0 / R2 0`；`assertscan` 面 20 个 `.mjs` / 恒真断言 0；`plan` 现打 **164 功能**） | `D:/tmp/b159_doc_family2.log`（权威轮：§6 悬挂审计落盘之后起跑；本节是它之后唯一的 `.md` 写入） |

## 5 按实登记

| 编号 | 事项 | 为什么本批不动 |
|---|---|---|
| N-159-A | 对账面只在 actgate 一处接线；a11y / collect-warnings 仍以 `ROUTES` 为界但**各自不查** | 两处接线就是两份实现（㉘）；a11y 的"全站"字样以 actgate 每轮打印的缺口数为界（同一张表、同一份常量）。要接属工具面扩张，另行立项 |
| N-159-B | `knownMissing` 的 **10 页仍是欠账**——本批把"漏了"变成"每轮可见的欠账"，没有把它们补进清单 | 逐页补清单要同批补该页判据与基线（a11y +10/页、actgate 逐页动作），一次吞 10 页会把三个基线面搅在一起；按页分批结清，`--gate` 的 ℹ 会逐页提醒 |
| N-159-C | `exemptMissing` 里 `/dashboard/index` 与清单 `/dashboard` 是**别名对**（两边各记一条） | 归一化到"同一页面"需要引入别名表，那是新的语义面；两处各带同一条理由注释，红绿语义不变，先按实记 |

## 6 悬挂提交审计

- **收口前只读审计**（文档族里的 `dangsynth` / `dangaudit`，根仓提交之前）：三仓新增 **0** 枚；
  归档引用覆盖 `archived` 段登记的 **96** 枚（逐枚 `rev-list` 核对）。
- **提交后实测**：前端提交 `cfab859` 时 lint-staged 留下备份
  `c6e31c0d93539f59d84fba086c9e9dad8bba76e5`（父形状 `WIP on main: 0a808b0`）。树级定性——
  `^{tree}` = `59af9d4f978ff49f4c1f0d7b3ecfa67610dd557d`，与提交后 `HEAD^{tree}` **逐字符相同**，
  `git diff --name-only c6e31c0 HEAD` 为 **0 文件** ⇒ 结构上不可能携带任何未提交内容。
  `git commit-tree HEAD^{tree} -p 3ad61b3 -p c6e31c0` 生成新归档 tip `190c027`，
  `refs/archive/lint-staged-backups` 前移，`archived` **96 → 97 枚**、`dispositions` **97 → 98 条**；
  复跑 `dangsynth` / `dangaudit` **PASS / 0 枚新增**、`✅ 无新增不可达提交`。
- 根仓 `d2c307f` / 本笔补记提交都没有钩子（`.git/hooks` 除 sample 外为空），不产生备份；
  **未执行任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）。
