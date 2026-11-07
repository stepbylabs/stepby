# 质量批次 161（2026-11-08，定向批：对账收敛 + 接口失败降级常驻判据 + prettier 清零）

## 0 结论

| 项 | 读数 | 证据 |
|---|---|---|
| 立项 | 收 **N-159-A**（对账面三处消费）+ **N-160-A**（新页失败态判据）+ **N-158-C 的 5xx 面** + prettier 棘轮清零（b157 既定后续） | 本文 §2/§3/§5 |
| 功能 165（main.mjs） | **25 项判定 / 25 通过 / ❌0 / 0 SKIP**、EXIT=0 | `D:/tmp/b161_f165_final2.log`（25:25） |
| 共享清单对账 | 收敛为单一实现 `route-coverage-check.mjs`，actgate / a11y-full / collect-warnings 三处消费；行文案与 b159 逐字同形 | `stepby-vue/tests/e2e/route-coverage-check.mjs` |
| actsynth 自检（免凭据） | EXIT=0（惰性导入保住"自检不进电池、无需后端/凭据"边界） | `D:/tmp/b161_actsynth2.log` |
| prettier 棘轮 | **42 → 0**（848 文件全合规，`--update-baseline` 落盘 0）；vitest **272 文件 / 2676 测试全过**（守卫类源码形状测试零破坏） | `D:/tmp/b161_vitest.log` |
| actgate `--update-baseline`（第一轮） | **463 动作 / 覆盖 462（99.8%）**（F165 判据把「关闭此标签」转正为"名称已覆盖"）；对账行 `后端页面 60 / 清单 69 ⇒ 缺口 3（豁免 3 / 已登记 0）/ 冗余 12（豁免 12）` | `D:/tmp/b161_chain_update.log` |
| actgate `--gate`（第一轮） | **69:69 页落定 / 99.8% ≥ 99.8% / backlog 43→43 / stateLocked 26→26（基线页范围）/ 行内面通过 / `✅ 逐页明细与基线完全一致`** | `D:/tmp/b161_chain_gate.log` |
| actgate `--update-baseline`（第二轮，权威） | **463 动作 / 覆盖 462（99.8%）/ 点击证据 395（85.3%）/ backlog 42**（aiConfig bl 清空，i=3） | `D:/tmp/b161_chain_update2.log` |
| actgate `--gate`（第二轮，权威） | **69:69 页落定 / 99.8% ≥ 99.8% / backlog 42→42 / stateLocked 26→26（基线页范围）/ 行内面 98.5%（余 1 = flowDefinition「对比最新版」点击证据，既有登记）/ `✅ 逐页明细与基线完全一致`** | `D:/tmp/b161_chain_gate2.log` |
| collect-warnings 全站（69 页） | **有信号路由 0/69**（toml 白名单修复后全站零信号；对账行随启动打印） | `D:/tmp/b161_chain_cw.log` |
| a11y 全站（69 页） | **690 / 0**（`PASS=690 FAIL=0 RECORDS=690`；对账行随启动打印，`--route` 单页才跳过） | `D:/tmp/b161_chain_a11y.log` |
| 门禁电池 | **PASS 105 / FAIL 0 / UNRUN 2**（首跑 103/1/3 → 两处自曝修复后定点复跑 4/4；backendlog / operlog 无窗口按实 UNRUN） | `D:/tmp/b161_gates.log` + `D:/tmp/b161_gates_fix.log` |
| 文档族 34 把 | **PASS 34 / FAIL 0 / UNRUN 0**（53s；`docnum` ✅ JSON 22 项 + 派生 1 组；`prettier` 采集面 848 / 不合规 **0**（清零后首跑）；`docdelta` 采集面 = 本轮未提交的 `.md` 差异（含本台账）⇒ `R1 0 / R2 0`；`plan` 现打 **165 功能**） | `D:/tmp/b161_doc_family1.log` |
| 悬挂提交审计 | lint-staged 备份 ×2（84e032f / 6056600）逐枚定性 ⇒ 归档 `f6ed02a`，dispositions 99→101，复跑 0 枚新增 | `docs/optimization/dangling-audit-baseline.json` |

## 1 立项：未完成事项盘点与"更优解"甄别

上一批（b160）按实登记的欠账与本批的处理：

| 挂账 | 更优解分析 | 本批处置 |
|---|---|---|
| **N-160-A**：入册 ≠ 有判据（10 页 41 动作 = 40 覆盖 + 1 补测 + 3 结构性 stateLocked；逐页 F164 式失败态判据未写） | 逐页写 10 支 F164 式功能 = 10 × 判据成本，且各页失败形态各异；**共性是"主接口失败时页面的降级表现"**——errorHub 统一弹窗 + 页面各自降级档。一支通用判据（注主接口 500 → 判反馈/不白屏/零写 → 撤拦截判恢复）覆盖十页，真实且可维护 | 收口：**功能 165**（§3） |
| **N-159-A**：对账面只接 actgate 一处 | 复制两份到 a11y/collect-warnings = 三处漂移源；**收敛单一实现**（纯逻辑已在 route-list.mjs，出网装配抽 `route-coverage-check.mjs`），三处消费同一行文案 | 收口：§2 |
| **N-158-C**：F164 只改一个字段，不覆盖 5xx/结构变化/权限变化 | 5xx 面并入功能 165（设计器详情 5xx 一支）；结构漂移/权限轴是另一族判据，不顺手写 | **5xx 面收口**；其余两条按实转 N-161 |
| **N-160-B**：对账面无缓冲，暂缓页必须走带理由豁免 | 政策性登记，无实现动作 | 维持 |
| **N-160-C**：全量轮顺延 | 用户口径：本轮会话只测受影响面，每十轮一次全量 | 维持顺延（§6 各受影响面均整跑） |
| **prettier 42 个不合规（b157 记录的存量）** | b157 立项时"先上锁后清零"——锁（棘轮）已在位三批，清零的两个反对理由（无锁会涨回 / 46 文件 diff 淹没批次）前者已解、后者用**独立 commit**化解 | 清零：§5 |

## 2 共享清单对账收敛（收 N-159-A）

- 新增 `tests/e2e/route-coverage-check.mjs`：`fetchRouterPages`（API 登录 → getRouters → flatten，429 退避 3 次）+ `runRouteCoverageGate`（对账行 / 结清 ℹ / 差异明细，**文案与 b159 actgate 逐字同形**——台账引用的就是这行）。纯逻辑仍只在 route-list.mjs（routeCoverageReport / coverageGateProblems / exemptReasonOf）。
- actgate：删除本地 `fetchRouterPages` + `routeCoverageFace` + 40 行内联块，改为调用共享助手；退出码语义逐字保持（差异红 exit 1 / fail-closed exit 2）。
- **a11y-full**：产物预检之后、浏览器启动之前对账；`--route` 单页跳过；对账红记 `__setup__` 失败行并跳过逐页扫描（走自己的汇总退出，报告/日志照写）。
- **collect-warnings**：`ROUTE_ONLY` 分段跳过；fail-closed exit 2 与 actgate 同义；基线外差异在 `--gate` / `--update-baseline` 下 exit 1（bootstrap 之前，不烧扫描时长）。
- **自曝（第 0 条）**：共享助手最初静态 `import test-config`，而 test-config 对缺失凭据 fail-fast ⇒ actgate `--selftest`（电池内 actsynth，**免凭据边界**）当场崩。修法 = `fetchRouterPages` 内**惰性动态导入**，自检路径不再触发凭据要求；复跑 EXIT=0。collect-warnings 的凭据要求是**既有设计**（run-gates EXTERNAL_SELFTEST 表已登记理由与载体），不受影响。

## 3 功能 165：接口失败降级常驻判据（收 N-160-A + N-158-C 5xx 面）

**注入形状**：`page.route` 把主接口响应换成 HTTP 200 + `{code:500,msg:'[F165 注入] 主接口业务失败'}`——镜像 request.ts:380 的真实业务失败路径（errorHub.report('error') → 聚合弹窗 FLUSH_MS=600）。

**主接口映射**（事实源 = src/api/*.ts 的 url 字段，不猜）：tenant→`/system/tenant/list`、auditChange→`/system/audit-change/list`、aiConfig→`/system/aiConfig`、uploadConfig→`/system/uploadConfig`、dataRule→`/system/dataRule/list`、scimGroup→`/system/scimGroup/list`、reportDataset/reportDashboard→`/system/report/list`、aiHistory→`/system/ai/history/admin`、alert→`/monitor/alert/list`。运行时只验证"映射确实在飞"，映射落空即前置判红。

**每页判据**：
- ① 错误反馈出现（`.el-message--error`）且内容区不白屏且失败窗口零写请求（遥测豁免）；
- ② 撤拦截后恢复：主接口 200、4s 观察窗无新错误吐司、内容区活着；
- ①b（aiConfig 独有）：页面降级档 `data-test="ai-config-load-error"` 可见 + 保存禁用（组件注释 103-105 行的设计决定：未读到服务端配置不许保存，防默认值整段写回 sys.ai.*）；
- ③（aiConfig 独有）：多选下拉「关闭此标签」chip 真实增删循环（无已选项先点开下拉选一项再删；不保存=零写）——b160 动作清单唯一行内补测项就此转正；
- ④⑤（设计器，收 N-158-C 5xx 面）：详情 GET 注入 500 ⇒ 错误反馈 + 不进编辑态（openEdit catch 留在列表）+ 零写；撤拦截后进编辑、保存可用。

**防缓存/多客户端**：全量 `page.route(通配, continue)` 接管——Playwright 路由接管即绕过 HTTP 缓存，且 isPrimary 在其后注册（后注册者优先），命中主接口的**所有**拷贝（同名接口存在布局组件与页面两个客户端）。

## 4 判据自身的自曝与二分定位（r1→r9，全部是判据的坑，产品无恙）

| # | 症状 | 根因 | 修法 |
|---|---|---|---|
| ① | aiConfig/uploadConfig 内容区=false、页面不挂载 | 路由路径与 API 路径**同串** ⇒ document 请求被拦成 JSON | 处理器只拦 xhr/fetch，document 放行 |
| ② | auditChange/scimGroup/aiHistory 等拦到 `/system/notice/listTop` | 布局请求混进"第一条业务 GET"；按页面路径猜段全错（audit-change 带连字符等） | 主接口按 src/api 固化映射 + 运行时验证 |
| ③ | 写请求=1 全红 | 前端错误遥测 `/monitor/frontendError/report` 是错误路径自己的声音 | 计数豁免该端点 |
| ④ | 十页错误吐司全部不出现（探针 v2/v3/v4 同注入下正常） | **skipTour 兜底点击**（openPage 尾部对可见「跳过」钮的保险丝点击）掐断 report/render 链路——页侧 MutationObserver 证实连 toast-add 都没有；二分：裸 goto ✓ / +presetTourDisabled ✓ / **+skipTour ✗** | F165 自带 `gotoPage165` 最小导航（is404 保留，skipTour 不进失败相） |
| ⑤ | ②全红 + ③级联红 | `page.unroute(handler, {behavior})` 签名误用（第二参应是 handler），拦截静默未撤 | `unroute(isPrimary)` |

定位工具链：最小探针 v1（token 键错，进登录页）→ v2（UI 登录，**toast 正常**）→ v3（同上下文二次加载，toast 正常）→ v4（禁 SW，toast 正常）→ F165 页侧 XHR/MutationObserver 插桩（app 实收 `{code:500}` 但 toast-add 从未发生）→ main.mjs 内二分（r7 裸 goto ✅ → r8 +presetTour ✅ → r9 +skipTour ❌）。**结论：产品错误反馈链路健康，判据导航方式踩了 skipTour 的保险丝。**

## 5 prettier 清零（b157 棘轮锁的既定后续）+ 单测全量

- 848 文件全量 `prettier --check` 实测不合规 **42**（41 个 + `src/utils/generator/icon.json` 被初版过滤器漏计）；`--write` 后全绿；`prettier_ratchet.py --update-baseline` 落盘 **0**（"结清"语义：只许降，本批降到 0）。
- **vitest 全量 272 文件 / 2676 测试全过**——清零刻意验证过"守卫类测试按源码文本形状匹配"（b128 cargo fmt 教训）不被排版重排击穿。
- 格式化变更单独成 commit（vue 仓两段式提交），不与本批判据改动混淆。

## 6 受影响面读数（本轮只测变化面；全量轮按十轮节奏顺延）

- **main**：F165 + F0 权威轮 F165 终字节复跑 **25/25 EXIT=0**（`D:/tmp/b161_chain_f165.log`，入口 `index-C3LAVxzp.js` / 163287 字节）；点击助手提升后（§4 ⑤附带）点击证据与真实交互对齐，第二轮 update 物化 backlog 43→42 / 点击 394→395 / 行内面 64→65（100%）
- **actgate**：两轮 update+gate——第一轮物化覆盖 462（F165 把「关闭此标签」转正），第二轮（点击助手对齐证据窗）物化 **点击 395 / backlog 42 / aiConfig bl 清空**；权威 gate **69:69 落定 / 99.8% ≥ 99.8% / backlog 42→42 / stateLocked 26→26（基线页范围）/ `✅ 逐页明细与基线完全一致`**（`D:/tmp/b161_chain_gate2.log`）
- **collect-warnings**：全站 69 页 **0/69 有信号**（toml 白名单修复后全站零信号；对账行随启动打印，`D:/tmp/b161_chain_cw.log`）
- **a11y**：全站 69 页 **690 / 0**（对账面接入启动路径后的全量验证，`D:/tmp/b161_chain_a11y.log`）
- **vitest**：2676 全过（§5）
- deep-e2e / 后端 lib tests：本轮无后端/深度面改动，不整跑（N-161-C）

## 7 按实登记

- **N-161-A**：F165 判据的 ③（aiConfig chip 增删）依赖 `.el-select` 交互形状（EP 版本耦合）；EP 升级时该支可能需要跟 selector。
- **N-161-B**：N-158-C 剩余两面（后端结构漂移 / 权限变化）未写判据——属契约测试族，另批立项。
- **N-161-C**：全量轮（main 165 功能 / deep 98 模块 / 后端 lib）按十轮节奏顺延；本批受影响面（a11y / collect-warnings / actgate / F165 / vitest）均整跑。
- **N-161-D**：skipTour 兜底点击与错误反馈链路的互斥只在 F165 语境下实证；其余 144 个功能走 openPage + skipTour，若未来有"整页加载后立即断言 toast"的新判据，应复用 gotoPage165 的形态。

## 8 门禁电池与文档族

门禁电池整跑（107 把，`D:/tmp/b161_gates.log`，588s）：首跑 **PASS 103 / FAIL 1 / UNRUN 3**——FAIL 是 `prettiersynth`（§5 清零后 ⑩e 用例按其自带的"若已真清零"指引翻转为"必须为空"），UNRUN 的 `actgate` 是对账助手静态凭据语义误杀（§2 第 0 条同族：改镜像 actgate 的 env-缺省语义）。两处修复后定点复跑 **prettiersynth / prettier / actsynth / actgate 4/4 PASS**（`D:/tmp/b161_gates_fix.log`，actgate 353.7s）⇒ 合计 **PASS 105 / FAIL 0 / UNRUN 2**（backendlog / operlog 无窗口，按实记 UNRUN）。

自曝第 ⑥ 条：对账助手的凭据语义必须与宿主门禁一致——actgate 在电池里**不注入 env**（自带缺省 admin/admin123:8080，b158-b160 三批实证），而 test-config.mjs fail-fast；共享件引用"更严格的凭据尺"等于悄悄改了宿主的运行契约。

文档族 34 把：**PASS 34 / FAIL 0 / UNRUN 0**（53s；`docnum` ✅ JSON 22 项 + 派生 1 组；`prettier` 采集面 848 / 不合规 **0**（清零后首跑）；`docdelta` 采集面 = 本轮未提交的 `.md` 差异（含本台账）⇒ `R1 0 / R2 0`；`mdtable` 170 份；`plan` 现打 **165 功能**；`assertscan` 面 20 个 `.mjs`）。`D:/tmp/b161_doc_family1.log`；§9 是它之后唯一的 `.md` 写入，其后的字节由最终提交定版并已复跑 dangaudit / docnum / mdtable / prettier 6 把全绿。

## 9 悬挂提交审计

本批两次前端提交各留一枚 lint-staged 备份：**84e032f**（第一段 b268d46）与 **6056600**（第二段 5e06ae7）。

- 6056600：树哈希尺直接成立（^{tree}=d285ec4 == 提交后 HEAD^{tree}，diff 0 文件）。
- 84e032f：与其所属提交 b268d46 差 44 文件——42 个 src 是**清零后格式化版**（与独立提交 5e06ae7 的 src 逐字节相同，git diff 0 行，非独占内容）+ main.mjs / 基线 JSON 的钩子 prettier 折行（b268d46 已含，语义逐值相等）⇒ 零独占内容。

两枚并入归档引用（新 tip `f6ed02a`），`dispositions` **99 → 101 条**逐枚登记；复跑 `dangaudit` **0 枚新增**（`archived` 段自动并集同步）。
