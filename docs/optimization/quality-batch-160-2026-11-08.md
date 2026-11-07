# 批次一百六十（b160）· 增量轮（定向批）· 2026-11-08

> 主题：**一次性结清 N-159-B**——b158 实测"从未被三套采集面扫过"的 **10 页**全部补入共享清单，
> 三套采集面逐页取证，动作基线随批重生成。补页第一轮就扫出了两页信号，顺带修掉判定器的一个
> 真缺口；数量棘轮也被新页的结构性 stateLocked 拒了一次，暴露并补齐了它与逐页 bl 豁免的不一致。
> 轮次档位：**增量轮（定向批，用户指令）**——main / deep 整跑不在本轮，按实登记 N-160-C，全量轮顺延。

## 0 本轮的立项问法

b159 把"清单有没有洞"变成了每轮自证的对账面，但 `knownMissing` 里还躺着 **10 页**欠账：
tenant、auditChange、aiConfig、uploadConfig、dataRule、scimGroup、reportDataset、
reportDashboard、aiHistory、alert——它们从建页起没被 a11y / collect-warnings / action-inventory
任何一套看过。本批问的是：**把 10 页一次性全部入册，三套采集面会看见什么？**

## 1 补清单与对账面状态

- `route-list.mjs`：**+10 条路由**（59 → 69），`ROUTE_COVERAGE_BASELINE.knownMissing` **清空**
  ——此后清单外页面由对账面**直接判红**，不再有"已登记缺口"缓冲（N-160-B）。
- 对账面现读：`后端页面 60 / 清单 69 条 ⇒ 缺口 3（豁免 3 / 已登记缺口 0）/ 冗余 12（豁免 12）`，
  `newMissing` / `newExtra` 均空。

## 2 三套采集面逐页取证（10 页）

| 面 | 读数 |
|---|---|
| a11y（逐页） | **10 页 × `PASS=10 FAIL=0`，零缺陷**（`D:/tmp/b160_a11y_10pages.log`）；全站 **690 / 0**（69 页 × 10 项，`D:/tmp/b160_a11y_full.log`） |
| collect-warnings（逐页） | 首扫 **2 页有信号**（`/system/aiConfig`、`/system/uploadConfig` 各 `i18nLeak=1`，token = `config.toml`）——见 §3；修后 **10 页全部 0 信号**（11 类逐类对账，`D:/tmp/b160_warnings_10pages.log` 与复跑控制台） |
| action-inventory | 全量入册，见 §4 |

**§3 的教训先说结论**：补页的意义正是让这类事实第一次可见——这两页的文案里引用真实文件名
`config.toml`（如「配置热生效：sys.ai.* 优先于 config.toml [ai] 段」），而 i18n 泄漏判定器的
扩展名白名单有 `json / yaml / yml` **没有 `toml`** ⇒ `config` 恰是 i18n 命名空间，
"config.toml" 被当成疑似键上屏报信号。修复：`DOTTED_EXTS` 补 `'toml'`（与 json/yaml 同类的
真实文件扩展名，判定器自己注释里写明的用途），**不改产品文案**；两页复跑 `sig=0`。

## 3 数量棘轮被新页拒绝 → 补齐它与逐页豁免的不一致

`--update-baseline` 首跑被拒：`stateLocked 23 → 26（只许降，容差 2）`。

定性（读逐页 `stateLockedCount`）：**+3 全部来自新页**——`/system/log/auditChange`、
`/system/dataRule`、`/monitor/aiHistory` 各 1 个**结构性禁用的「上一页」**（单页数据 ⇒
翻页钮禁用）。这正是该棘轮自己注释里写的**成因①（数据态）**，不是成因②（把点得到的改判成
点不动来白赚覆盖率）。而逐页补测队列比较式对新增页面早有豁免（"新增页面：基线无从比对，
只打印——否则每加一页都必红"），**数量棘轮没跟上**：b158 加一页只 +1、落在容差内是运气，
不是判据成立。

落法（`action-inventory.mjs`，口径戳 `backlog-face-v5 → v6`）：

1. `perRoute[path].sl` 进基线（逐页 stateLocked 数）——没有它，"按基线页范围"就分不清 +3 来自谁；
2. `scopeCountsToBaseline(base, pages)`：`totalBacklog` / `totalStateLocked` 两个数量棘轮改为
   **按基线页范围合计**后比较，新增页面不计入（与逐页 bl 的豁免同一条原则）；新页的
   sl / bl 逐页打 ℹ 留痕——不计入判定不等于静默；
3. 棘轮通过行的打印改为**参与判定的范围化值**并注明"新增页面不计入"（⑧ 标签与计数同源：
   原实现打全局合计，在有新页的轮次会打出"判的是 23、显示的是 26"）;
4. 自检 **+5 条双向**（新页不计入 / 基线页增长照红 / 无基线回落全量 / 缺席页不计 / 持平正控），
   随 `actsynth` 进电池。

看守职责的重新分工：**清单增长**由共享清单对账面看守（新增缺口即红）；**新页的盲区**由逐页
bl 登记看守；数量棘轮继续看守**基线内页面**的数据态漂移与白赚覆盖率。

## 4 权威读数

| 面 | 读数 | 日志 |
|---|---|---|
| actgate `--update-baseline`（v6 重生成） | **69 页 / 463 动作 / 覆盖 461（99.6%）/ 点击证据 394（85.1%）/ backlog 43 / stateLocked 26 / 行内面 Σt=65、Σc=64（98.5%）**；`ℹ 新增页面 10 页不计入数量棘轮（stateLocked=3 / backlog=1，逐页…）`；对账行见 §1 | `D:/tmp/b160_actgate_update2.log` |
| actgate `--gate`（权威轮） | **69 页 / 463 动作 / 覆盖 461（99.6%）/ 点击证据 394（85.1%）/ backlog 43→43 / stateLocked 26→26（基线页范围，各自只许降，容差 2；新增页面不计入，本轮已逐页留痕）/ 行内面 98.5% ≥ 98.5%（分母固定 65）/ 69:69 页落定 / `✅ 逐页明细与基线完全一致`**（最慢 `/monitor/server` 3878ms，通道=请求静默 69 / 时间兜底 0，数据事件 1137、下溢 0；对账行 = `缺口 3（豁免 3 / 已登记缺口 0）/ 冗余 12（豁免 12）`） | `D:/tmp/b160_actgate_gate2.log` |
| a11y 全站 | **690 检查 / 0 FAIL**（69 页 × 10 项；相对 b158 的 590 +100 = 10 页 × 10；入口 `index-B-oWEnYs.js` / 163287 字节） | `D:/tmp/b160_a11y_full.log` |
| actsynth 自检 | **+5 条双向**（数量棘轮基线页范围族） | `D:/tmp/b160_selftest3.log` |
| 文档族 34 把 | **PASS 34 / FAIL 0 / UNRUN 0**（53s；`docnum` ✅ JSON 22 项 + 派生 1 组；`prettier` 采集面 848 / 不合规 **42** ≤ 基线 46 且成员无新增；`docdelta` 采集面 = 本轮未提交的 `.md` 差异（含本台账与悬挂审计节）⇒ `R1 0 / R2 0`；`assertscan` 面 20 个 `.mjs` / 恒真断言 0；`plan` 现打 **164 功能**） | `D:/tmp/b160_doc_family2.log`（权威轮：§7 悬挂审计落盘之后起跑；本节是它之后唯一的 `.md` 写入） |

## 5 按实登记

| 编号 | 事项 | 为什么本批不动 |
|---|---|---|
| N-160-A | 新页 10 页入册 **41 个动作**：40 覆盖 + 1 进补测队列（`/system/aiConfig` 行内侧「关闭此标签」）+ 3 个结构性 stateLocked；**逐页功能面判据（F164 式）未写**——"入册"只保证三套采集面看得见、失败态可归因，不等于每页都有失败态判据 | 每页一条 F164 式判据 = 每页一次"立案 → 落法 → 变异"的完整轮次；10 页混进本批会让逐页对账失效。按页分批补，对账面每轮都会把清单亮出来 |
| N-160-B | `knownMissing` 清空后对账面**不再有缓冲**：未来任何清单外页面直接判红 | 这是"一次性补完"的语义结果（用户指令）；后续若确需暂缓某页，必须在 `exemptMissing` 逐条带理由登记，走的是明路 |
| N-160-C | 本轮为**定向批**：main（164 功能）与 deep（98 模块）整跑未执行 | 用户指令定向收 N-159-B；main / deep 不消费 route-list / actgate 基线 / a11y 总数（受影响面 = a11y、collect-warnings、actgate、对账面，已各自整跑或逐页取证）。全量轮顺延至下一整十轮或用户指定时点，届时 main / deep / a11y / 电池整跑照常 |

## 6 自曝

1. **补页第一轮就扫出 2 页信号**——如果这 10 页继续躺在 `knownMissing` 里，`config.toml`
   白名单缺口会一直不可见。判定器的错不是"误报"二字能带过的：`json/yaml` 在册而 `toml`
   缺席，是白名单维护时没跟着产品文案走。
2. **数量棘轮的拒绝是判据按设计工作**：首跑被拒时正确动作是读逐页数据定性（成因① vs ②），
   而不是放宽阈值——定性结果是工具自己缺豁免，于是修工具而不是改数据讨好棘轮。
3. **真实树正控拦住了我两次**：口径戳 v5→v6 后 `--selftest` 立刻红（"换判据必须与重生成基线
   同批"）——这是那条正控第一次在我手里触发，行为与注释完全一致。
4. **判据开发中的两次自伤**：`scopeCases` 与 b89 既有块撞名（eslint `no-redeclare` 当场红）；
   改名时漏改循环变量导致 `c.run is not a function` 崩溃——都是 eslint / 自检当场抓住，
   没有带病落盘。

## 7 悬挂提交审计

- **收口前只读审计**（文档族里的 `dangsynth` / `dangaudit`，根仓提交之前）：三仓新增 **0** 枚；
  归档引用覆盖 `archived` 段登记的 **97** 枚（逐枚 `rev-list` 核对）。
- **提交后实测**：前端提交 `5b74562` 时 lint-staged 留下备份
  `9bc17da59a4cfdc1d73752196c1b0e47e9e8fb4a`（父形状 `WIP on main: cfab859`）。
  ⚠ **树哈希尺在本枚首次失效**：`^{tree}` = `6101a4d8…` ≠ 提交后 `HEAD^{tree}` `23455d67…`，
  `git diff --name-only` 为 **1 个文件**（`action-inventory-baseline.json`，+93/−584）——
  逐字节不同。改用**语义等价尺**：两棵树的 blob 各自 `json.loads` 后 **dict 逐值相等**
  （sampling / routes / totalActions / totalCovered / totalBacklog / totalStateLocked 等
  全部字段一致）⇒ 差异只是 lint-staged 的 prettier 把工具写出的展开数组折叠成单行
  （钩子自己折叠并已随提交入册）⇒ **内容零缺失**。
  `git commit-tree HEAD^{tree} -p 190c027 -p 9bc17da` 生成新归档
  tip `e0097ed`，`archived` **97 → 98 枚**、`dispositions` **98 → 99 条**；复跑
  `dangsynth` / `dangaudit` **PASS / 0 枚新增**。
- 根仓 `a45e050` 与本笔补记提交都没有钩子（`.git/hooks` 除 sample 外为空），不产生备份；
  **未执行任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）。
- **给下一批的尺**：lint-staged 会对 staged 的 JSON 跑 prettier ⇒ 只要基线是工具展开写出、
  钩子折叠提交，备份树就**必然**≠提交树。此后该枚族的定性尺应是"语义等价"（blob 各自
  json.loads 后相等），树哈希相等只是它的特例。
