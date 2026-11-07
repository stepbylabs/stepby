# 批次一百五十八（b158）· 增量轮 · 2026-11-07

> 主题：**「一次性取证」升成常驻判据**。b157 修好了流程图设计器的「原图读不出来」分支，也留了证据，
> 但那枚证据是**不可复跑**的：前置要把运行库的 `graph_json` 从外部改成非法 JSON，跑完再还原。
> 本轮把这条分支做成不碰库、每轮都能跑的浏览器判据（功能 164），并把 N-157-A 点到的另一半
> ——`/system/flowDefinition` 不在共享路由清单里——补上；顺带把"清单到底漏了多少页"量了出来。
> 轮次档位：**增量轮**（按 AGENTS §测试门禁全景，全量轮排在 b160）。

## 0 本轮的立项问法

b157 §8 的落法是对的：解析失败不再折成"空流程"，`[data-test="flow-graph-unreadable"]` 单独成一档，
保存禁用、`handleSave` 首行再守一次。问题在**证据的形状**：

| 那枚一次性探针（`D:/tmp/b157_flowgraph_probe.cjs`） | 后果 |
|---|---|
| 前置：把运行库 `flow_definition.flow_id=1` 的 `graph_json` 改成非法 JSON | 换一台机器 / 一个新库就复跑不了；CI 里没有"外部改库"这一步 |
| 改库是**写**操作，失败时留下坏图 | 下一个人看到的"产品坏了"其实是探针没还原 |
| `/system/flowDefinition` 不在 `route-list.mjs` | a11y / collect-warnings / action-inventory 三套共用清单**都看不见这一页** |

所以本批问的是两件事：① 这条已经修好的分支，能不能有一条**不碰库**的常驻判据？
② 共享清单的缺口到底有多大——N-157-A 的根不在"少了一条路由"，在"没有任何东西量过少了多少条"。

## 1 判据面：功能 164（`tests/e2e/main.mjs`）

### 1.1 落法：响应拦截，而不是改库

在浏览器侧用 `page.route` 拦 `GET /system/flow/definition/{id}`，`route.fetch()` 取到真实响应后
只改一个字段（`data.graphJson = '{ this is not json'`），再 `fulfill` 回去。对调用点而言，
"这一列真的坏了"与"这一跳的响应坏了"同形；对库**零写入**（⑤ 数写请求为 0），失败也不留脏数据。

这不是"更聪明的探针"，而是把判据的**输入面**与产品的**状态面**分开：坏的是这一跳的输入，
不是共享状态。一次性探针改的是后者，所以它只能是取证，不能是判据。

### 1.2 六条判据

| # | 判据 | 堵住的恒绿形状 |
|---|---|---|
| ① | 列表渲染出可编辑行 | 页面没进来也能"没有报错" |
| ② | 原图读不出来：徽标可见 **且** 保存禁用（并记拦截命中数） | 只判可见会放过"提示了但照样能保存"；只判禁用会放过"禁用了但用户不知道为什么"；没有命中计数则"装置没生效"与"产品已修好"同形 |
| ③ | 显式确认后：重建说明可见 + 保存恢复 + 画布出现 `start`/`end` | "点了复选框但什么都没铺" |
| ④ | 对照组（撤拦截重进）：不报读不出来、保存默认可用 | ② 可以由"这个徽标永远显示"满足；同时反查忘记撤拦截 |
| ⑤ | 全程非 GET 的流程定义请求 = 0 | 判据自己把用户的流程保存了 |
| ⑥ | 收尾回列表 | 脏编辑态留给后续功能 |

### 1.3 与单测的分工（㉖）

解析三态（`null`/空串 ⇒ 合法空图；非法 JSON / 非对象 / `nodes`/`edges` 非数组 ⇒ 脏）由
`src/views/flow/designer/graphDirtySave.test.ts` 的 8 例判；功能 164 判的是浏览器里的**结局**。
两边都记，谁也不顶谁。

### 1.4 盘上变异

| 变异 | 改在哪 | 红集合 |
|---|---|---|
| M-A | `isDetailGet` 前置 `false &&` ⇒ 拦截永不命中 | ②（命中 0、徽标不出现）、③ |
| M-C | 删掉 Phase B 的 `unrouteAll` ⇒ 对照组也带着坏图 | ④ |

两支都改在**被真正执行的那份字节**上，还原后 `diff -q` 与备份逐字节相同。
（M-B：摘掉模板里的 `:disabled` 守卫 ⇒ 只有 ② 红，需要重建嵌入产物；见 §6 N-158-B 的说明。）

## 2 采集面：`route-list.mjs` 补入与缺口实测

### 2.1 补入 `/system/flowDefinition`

单页取证（在同一枚产物上）：

- `a11y --route=/system/flowDefinition`：**10/10 PASS / 0 FAIL**，无无障碍问题；
- `collect-warnings`（`ROUTE_ONLY`）：**11 类信号全 0**（`sig=0 console=0 pageErr=0 reqFail=0
  http>=400=0 biz=0 toast=0 dialog=0 i18nLeak=0 brokenImg=0 404=false`）。

所以补这条路由不是"为改动而加"，也不是"加了会红"。

### 2.2 清单 vs 后端菜单：缺口实测

用 `getRouters` 的真实返回（登录后拉取）与 `ROUTES` 逐条对账，页面口径 = 有真实组件且不是
`Layout` / `ParentView` / `InnerLink`：

| 口径 | 读数 |
|---|---|
| 后端菜单页面数 | **60** |
| 共享清单条数（补入后） | **59** |
| 清单里但后端没有（隐藏可直达 / 参数路由 / 别名） | 12 |
| 后端有但清单没有 | **13** |
| 其中可解释 | 3（`/dashboard/index` 与 `/dashboard` 同页；`/tenant-space/my-domain`、`/tenant-space/my-nav` 平台管理员不落这组菜单） |
| **真正从未被三套采集面扫过的页面** | **10**：`/system/tenant`、`/system/log/auditChange`、`/system/aiConfig`、`/system/uploadConfig`、`/system/dataRule`、`/system/oauth/scimGroup`、`/system/reportDataset`、`/system/reportDashboard`、`/monitor/aiHistory`、`/monitor/alert` |

这个数字是本批**顺手量出来**的：如果只补 `flowDefinition` 就收工，它还会继续不被任何人知道。
按实登记为 N-158-A（§6），不假装"清单已经全了"。

## 3 基线刷新

| 项 | 旧值 | 新值 | 依据 |
|---|---|---|---|
| `main.features` | 163 | **164** | 新增功能 164（F0 注册表自检当场判"1..164 连续"） |
| `main.checks` | 1412 | **1412 不刷新** | 仍是 b150 全量断面；增量轮不整跑（㉑） |
| `a11y.checks` | 580 | **590** | 全站 59 页 × 10 项，实测 `PASS=590 FAIL=0` |
| `action.pages` | 58 | **59** | 共享清单 +1 页 |
| `action.actions` | 413 | **422** | 该页控件面 |
| `action.backlog` | 40 | **42** | 40 → 42：新页行内侧「对比最新版」+1、`/monitor/online` 行内侧「注销」+1；行内侧新增只登记、不判红 |

三处同源（`AGENTS.md` / `TESTING.md` / `docs/optimization/current-baselines.json`）由 `docnum` 对账。

## 4 自曝

1. **判据首版等错了锚点**：探针用 `.el-card` 当"编辑态已打开"的信号，而坏图分支**恰好把节点清空**
   ——`el-card` 只在有节点时渲染，于是"原图读不出来"这条路自己把等待条件抹掉了，首跑 15s 超时。
   改用"保存按钮可见"（两种结局都存在）作锚点后一次通过。与 b157 §12.1 的 EP 复选框是同一族：
   **锚点必须是两种结局都存在的元素，不能是其中一种的产物**。
2. **MSYS 路径转换把参数改成了盘符路径**：`--route=/system/flowDefinition` 与 `ROUTE_ONLY` 都被
   Git Bash 转成 `C:/…/system/flowDefinition`，两次读数分别是 `--route 非法` 与 `0/0 扫描`。
   加 `MSYS_NO_PATHCONV=1` 后正常。这是工装环境，不是产品缺陷；记在这里是因为"0/0"看起来
   像"这一页没有信号"，与真正的"干净"同形。
3. **M-A 第一次跑出的是判据自己的缺陷，不是产品的**：坏图没出现时勾选框根本不存在，
   `locator.click()` 抛 10s 超时 ⇒ ③ 与 ⑥ 的判据行没写成，屏幕上只剩一句「测试执行 - 异常」。
   已改成"先数再点"（没有就跳过点击），让 ③ 照常落一条 FAIL。**"这一支不成立"与"工具崩了"
   必须能分开**（㉞）；否则下一次真回归时，看到的同样是一句异常，没人知道该修哪边。

## 5 权威读数

| 面 | 读数 | 日志 |
|---|---|---|
| main（F164 + F0） | **7 项判定 / 7 通过 / ❌0 / 0 SKIP**、EXIT=0（11.2s） | `D:/tmp/b158_main_f164.log` |
| a11y 全站 | **590 检查 / 0 FAIL**（59 页） | `D:/tmp/b158_a11y_full.log` |
| collect-warnings（新页） | 11 类信号全 0 | 控制台（§2.1） |
| action-inventory `--update-baseline` + `--gate` | **59 页 / 422 动作 / 覆盖 421（99.8%）/ 点击证据 357（84.6%）/ backlog 42→42 / stateLocked 23→23 / 行内面 98.4%（分母 64）/ 59:59 页落定 / `✅ 逐页明细与基线完全一致`** | `D:/tmp/b158_actgate_update.log` / `D:/tmp/b158_actgate_gate.log` |
| 文档族 34 把 | **PASS 34 / FAIL 0 / UNRUN 0**（66s；`docnum` ✅ JSON 22 项 + 派生 1 组；`prettier` 采集面 848 / 不合规 **42** ≤ 基线 46 且成员无新增；`docdelta` 采集面 = 本轮未提交的 `.md` 差异（含本台账）⇒ `R1 缺失标题 0 / R2 无出处抄本 0`；`mdtable` 167 份；`plan` 现打 **164 功能**） | `D:/tmp/b158_doc_family3.log`（权威轮：§7 悬挂审计落盘之后起跑；本节是它之后唯一的 `.md` 写入） |
| 门禁电池 | **PASS 105 / FAIL 0 / UNRUN 2**（107 把，942s；UNRUN = `backendlog` / `operlog`——增量轮不带窗口是设计，路径与窗口是"这一批的事实"，按实记 UNRUN，不写成"等价 107/0/0"（㊱）） | `D:/tmp/b158_gates.log` |

## 6 按实登记

| 编号 | 事项 | 为什么本批不动 |
|---|---|---|
| N-158-A | 共享清单与 `getRouters` 的页面集合**没有对账载体**：实测 60 页 vs 59 条，差集 13（3 可解释），**10 页从未被 a11y / collect-warnings / action-inventory 扫过** | 做棘轮要先定"页面口径"（`Layout`/`ParentView`/隐藏页/租户页/参数路由各自怎么算）与基线语义（允许的差集要逐条带理由），还要把 a11y 与 actgate 的启动路径接上；本批只把 `flowDefinition` 这一条（就是有失败态判据的那一条）补齐，其余按实登记，不静默 |
| N-158-B | 功能 164 的 M-B 变异（摘掉模板 `:disabled` 守卫 ⇒ 只有 ② 红）**未在本批执行**：它要重建设计器所在的嵌入产物并重启 :8080，与本批"只加判据、不改产品字节"的边界冲突 | 产品侧守卫由 `graphDirtySave.test.ts` 8 例与 b157 一次性探针共同承重；② 读的是运行时 `button.disabled`，摘掉守卫必然红——这条推理**未由本轮测量背书**，故如实标注为未做，而不是写成"已变异" |
| N-158-C | 响应拦截判据只改 `graphJson` 一个字段，不覆盖"后端返回结构变化 / 接口 5xx / 权限变化"这三类 | 后两类由既有失败态判据与拦截器契约承重；本批判的是"原图坏掉"这一支，不扩权 |

## 7 悬挂提交审计

- **收口前只读审计**（电池里的 `dangsynth` / `dangaudit`，提交之前）：三仓新增 **0** 枚、`✅ 无新增不可达提交`；
  归档引用覆盖 `archived` 段登记的 **95** 枚（逐枚 `rev-list` 核对）。
- **提交后实测**：前端提交 `0a808b0` 时 lint-staged 留下备份 `3eb0908c6a4c56553f810292a269622820d56245`
  （父形状 `WIP on main: 4e53ff0`，即 pre-commit 时刻的 HEAD）。树级定性——`^{tree}` =
  `c99a60c43ee64c6909f64e7e02822e3eb81fa3d4`，与提交后 `HEAD^{tree}` **逐字符相同**，
  `git diff --name-only 3eb0908 HEAD` 为 **0 文件** ⇒ 结构上不可能携带任何未提交内容
  （比 b86 §12 那四把尺便宜，因为比的是树不是行）。`git commit-tree HEAD^{tree} -p 4456ef6 -p 3eb0908`
  生成新归档 tip `3ad61b3`，`refs/archive/lint-staged-backups` 前移，`archived` **95 → 96 枚**、
  `dispositions` **96 → 97 条**（证据按 `dispositions` 逐枚带自足定性，`--update-baseline` 打
  「ℹ 归档事实待登记：stepby-vue 1 枚 ⇒ 本轮由 archived 段的自动并集写入」后落盘）；复跑
  `dangsynth` / `dangaudit` **PASS / 0 枚新增**、`✅ 无新增不可达提交`。
- 根仓 `3965670` 与后端提交都没有钩子（`.git/hooks` 除 sample 外为空），不产生备份；
  **未执行任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）。
