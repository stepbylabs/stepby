# 质量批次 b193 台账（2026-11-18）— 十轮全量轮的节奏校正 + 增量深审修复

> **节奏校正**：起点为 b193 空骨架，标题标"十轮全量轮"，理由"b180 全量后 b181–b192 共 12 批
> 增量、全量拖两批"。但**本轮用户明确指令**："因全量测试耗时太长，本轮会话只测试产生变化、
> 优化增强或新功能还有产生影响的地方等，每十轮会话进行一次全量测试。"该当次强指令优先于
> 上一批写下的骨架意向，故本轮定位为**增量深审修复轮**：三路只读深审 + 主审独立深挖，
> 每条线索回码取证；只测变化面；全量断面仍属 b180，并在此登记挂账。
>
> 由于本轮恰逢静态面全量成本低（后台一次性跑完），顺带完成了静态面全量（vitest 全量、
> cargo test --workspace --lib 经门禁电池 libtest、doc/clippy/fmt），读数优于最低要求；
> **浏览器面 e2e 依法跳过**——本轮改的两个文件（`.test.ts` 测试文件 + Python 门禁脚本）
> 均不进前端运行时产物，Vite 入口零引用、嵌入式产物未变，浏览器链路无变化面。

## 0 取证方法与节奏

- 三路 Explore agent 并行只读深审（后端 / 前端 / 门禁 e2e），各带已覆盖面排除清单 +
  "所引文件:行号必须亲眼确认符号存在"的强制纪律；agent 只给线索，回码可见、可证伪、
  能复现才立项。
- 主审独立深挖：最近 35 个后端改动文件的吞错模式、`ai/sql_guard.rs`、`code_of` 采集刀口、
  report_dataset 多租户信任模型、QuickEntryPanel 权限判据。
- 门禁自检基线改动前先跑（run-gates selftest 72/72、dangling selftest 45/45）作对照。

## 1 落地项（每项含级联影响点 + 可证伪）

### 1.1【P1·前端测试基建】未捕获 Promise 链守卫的跨函数盲区误报（实测红）

**根因（本轮变化面全量 vitest 抓到的预存回归）**：`src/utils/unhandledPromise.guard.test.ts`
的 `findOrphanChains` 只往后看 15 行找 `.catch()/.finally()`。b186（d14f88c，11-17 晚，
在 b180 全量之后）引入的两处 `triggerReloginDialog().then((decision) => {...})`
（`src/utils/request.ts:394` 与 `:492`，响应拦截器与错误拦截器各一处）被判为孤儿链：
全量 vitest `1 failed`（`expected [request.ts:394, request.ts:492] to deeply equal []`）。
b181–b192 均为增量轮、只测变化面，request.ts 不在其改动面，故该回归跨 12 批未被检出——
正是"只测变化面"节奏的盲区，本轮因跑静态面全量而捕获。

**定性（回码取证，非简单豁免）**：`triggerReloginDialog()` 定义体（`request.ts:76-111`）
自身已挂 `.catch()`（:102，把"取消"映射为 `'cancel'`）与 `.finally()`（:106，清状态），
返回的 promise 永不 reject；`.then()` 回调内 `queueRejectionFor`/`flush401Queue`
（:172/:181）是同步纯逻辑（`t()` / `new Error()` / 数组 `forEach` reject），不会抛。
故调用点无 unhandledrejection 风险，是守卫**跨函数分析盲区**的误报，不是生产缺陷。
给生产码硬加 `.catch()` 会是永不触发的死代码（违反"不写假功能"），故不取。

**修法（两层，缺一不算修完）**：

1. 守卫登记 `SELF_HANDLED_CALLEES`（被调用方自带收口的安全 callee，当前仅
   `triggerReloginDialog`）；`findOrphanChains` 识别 `foo().then(` 形态、且 `foo` 在
   白名单内时放行——与既有 `CRUDDTO_LIST_API_ALLOW`（useCrudTable getList 统一 catch）
   同类，只是由函数自身而非调用方收口。
2. **可证伪（防恒真白名单）**：新增 `functionBodyHasCatch` 以大括号配对提取函数体；
   主测试对每个登记项断言"在 src 里找到定义**且体内确有 catch/finally**"，形态一变先红。
   新增 1 条双向自检：未登记时调用点仍报 / 登记且真有收口才放行 / 定义体内收口被删则
   `functionBodyHasCatch` 转 false / 白名单外近似名字不放行。

**级联 + 验证**：修复后全量 vitest **282 文件 / 2781 例全过**（原 2780 + 新增 1 条自检）；
定向守卫测试 3/3。生产运行时代码零改动，产物不受影响。

### 1.2【P1·门禁采集刀口】`code_of` 把字符串字面量里的 `//` 当注释起点

**根因（gate agent 线索，主审回码 + 实测取证）**：`scripts/prod_face.py::code_of`（:283）
原实现 `line.split("//")[0]`，把字符串字面量内的 `//`（URL，如 `"http://x"`）也当注释起点，
把同行后续代码整段截断。实测：`code_of('let u = "http://x"; if let Ok(v)=f(){}')`
→ `'let u = "http:'`，`if let Ok` 消失。该函数是 `iflet_ok_scan.py`（异步吞错零容忍门禁）与
`rust_hygiene_scan.py`（panic/spawn 门禁）共用的**单源采集刀口**（两把都从 prod_face import），
故同行写"含 URL 的字符串 + if-let-Ok/spawn/unwrap"即可逃过两把 fail-closed 门禁——
与"字符串形状锁看不见 format! 模板"同族的采集面失真。

**现网取证**：扫描 `stepby-axum/src` 全部 475 处"字符串内 // 后跟内容"的行，其中命中门禁
关心模式（if-let-Ok / spawn / unwrap 等）的 12 处**全部位于 `#[cfg(test)]` 测试夹具**
（URL parse 断言），被 `prod_face.in_prod()` 正当地排除在生产面外——**当前无现网 victim 假绿**。
但 fail-closed 门禁的采集面必须按语义剥离，不能依赖"恰好没人这么写"；符合用户"预先存在
的问题也一并修复"。

**修法**：`code_of` 改为最小 Rust 词法感知：`"…"`（含 `\"` 转义）、`r#"…"#`/`r##"…"##`
原始字符串、字符字面量 `'x'`，只在字符串**外**的 `//` 截断；方向取"宁可少剥（多扫）"。
**级联**：新增 6 条双向 selftest（真注释仍截断 / URL 不截断 / 原始字符串不截断 /
转义引号不截断 / 字符字面量 `'/'` 不误伤 / 文档注释仍返回空串）。
**变异实证**：把 `code_of` 换回 `line.split("//")`，selftest 精确报 3 条字符串断言红
（MUTANT_EXIT=1）；恢复后 34 条双向全绿（EXIT=0）。两把下游门禁本体真树判定不变：
iflet 423 文件 / 0 站点 EXIT=0、rust_hygiene 423 文件 EXIT=0。

## 2 验证（变化面 + 顺带静态面全量；浏览器面依法跳过）

| 判据                                                             | 读数                                                                                                                                                                                                                                            |
| ---------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 全量 vitest（顺带静态面全量）                                    | 282 文件 / 2781 例全过，EXIT=0（修复前 1 failed / 2780）                                                                                                                                                                                        |
| 守卫测试定向                                                     | 3/3，EXIT=0                                                                                                                                                                                                                                     |
| vue-tsc / eslint / prettier                                      | 全 EXIT=0                                                                                                                                                                                                                                       |
| cargo check --lib（axum）                                        | EXIT=0                                                                                                                                                                                                                                          |
| cargo test --workspace --lib（门禁 libtest）                     | PASS（b191 workspace 覆盖，三 crate 全绿）                                                                                                                                                                                                      |
| run-gates selftest                                               | 72/72（改动前基线同）                                                                                                                                                                                                                           |
| run-gates 全门禁电池                                             | 首跑 PASS 102 / FAIL 1（prettiersynth）/ UNRUN 8；修复 prettier 格式后复跑 prettiersynth 26/26 + prettier 本体 864 文件 0 不合规 ⇒ ** FAIL 清零**；UNRUN 8 把均为环境缺位（后端产物陈旧/8080 未起 5 把、docker 未起 2 把，prettier 已复跑转绿） |
| docnumsynth（文档基线自检）                                      | 24 项双向 EXIT=0                                                                                                                                                                                                                                |
| prod_face selftest                                               | 34 条双向 EXIT=0（原 28 + 6）                                                                                                                                                                                                                   |
| iflet_ok_scan selftest / 本体                                    | 17 条双向 EXIT=0 / 423 文件 0 站点 EXIT=0                                                                                                                                                                                                       |
| rust_hygiene_scan selftest / 本体                                | 25 条双向 EXIT=0 / 423 文件 EXIT=0                                                                                                                                                                                                              |
| doc 门禁 5 把（n_claim / heading / baseline / md_table / n_ref） | 全 EXIT=0                                                                                                                                                                                                                                       |
| 配置对账 config_parity --gate                                    | EXIT=0                                                                                                                                                                                                                                          |
| 租户审计 --full --gate                                           | PASS（567 文件 / 候选 8 无新增）                                                                                                                                                                                                                |
| 悬挂审计                                                         | red=[]（vue 不可达回到基线 5 枚；0f38423 已树哈希尺定性并归档，覆盖 132 枚）                                                                                                                                                                    |
| 生产码占位/TODO 扫描                                             | todo!/unimplemented! 0 处                                                                                                                                                                                                                       |

**浏览器面 e2e 跳过依据**：本轮两处改动均为 `.test.ts`（Vite 入口零引用）与 Python 门禁脚本，
嵌入式产物未变（`check:embedded` 入口 `index-B5X86EMG.js` 与源码一致），运行时链路零变化面。
按本轮"只测变化面"指令，不重启后端跑 1 小时+ 的 main/deep/a11y 全量。

## 3 判定不落地的发现（逐条回码取证）

- 【后端 P1·驳回】`report_dataset_service.rs:525-527` 试跑直接执行租户注册的 SQL 模板、
  未注入 tenant_id 谓词，agent 忧"跨租读 sys_user 全表"。回码取证：这是**受信任管理员
  预注册报表 SQL**能力，信任模型与 LLM 不可信 SQL（`ai/sql_guard.rs`）是两类；能力位
  `report.designer` 默认 off、三层开关收敛（`ensure_designer_write/read` :213/:238），
  归属守卫 `ensure_access` :198 用 `tenant_allowed` 限本租数据集，校验器
  `validate_select_template` fail-closed（拒 DML/UNION/子查询/注释/多语句）+ LIMIT 100 硬顶。
  G-01 设计文档（g01-g02-design §183/§190）明确把该风险的兜底定为"只读账号 + LIMIT"，
  开放问题拍板"各自隔离（tenant_scope 收窄数据集元数据行），共享留 M3"，从不承诺对
  管理员注册的 SQL 做谓词改写。强行注入谓词会破坏报表灵活性，属需求变更/能力收窄，
  不是本批缺陷修复。按 AGENTS"能力全备、默认安全、开源用户自配"定位，驳回。
- 【前端 4 候选·驳回】workbench `onMounted(async)` await 后写 ref（Vue3 对卸载组件写 ref
  无可见后果）、TenantFilter 非法输入回弹后回车用回弹值（界面行为一致、注释声明设计）、
  UserFormDialog `resetFields` 空操作（前面已整体替换 form，无残留）、QuickEntryPanel
  `roles.includes('admin')` 旁路（`roles`/`permissions` 由 getInfo 同次同源下发，超管必持
  `*:*:*`，checkPermi 已识别；后端有超管角色/用户保护）。均无可见后果或有设计声明，不立项。
- 【主审独立·驳回】sso_service 两处 `.ok()`（:1030 票据解码 fail-closed 同一通用文案防探测
  侧信道、:3116 不验签 JWT peek 供路由，注释明确）；`ai/sql_guard.rs` 注释剥离（b186/b71
  已修透，保守方向）；`code_of` 的 12 处现网 victim 全在测试夹具被正当排除。

## 4 剩余挂账

- 全量断面仍属 b180（main 1496/0/18、deep 1440/0、a11y 710/0、vitest 旧 279-2752）。
  本轮静态面已顺带全量刷新（vitest 282-2781、libtest workspace PASS），浏览器面未重跑。
  按用户"每十轮一次全量"，下个十轮节点或用户明确要求时补跑浏览器面全量。
- N-187-B（n_claim `\b`）、N-186-A（数据集试跑租户谓词——本轮已定性为设计取舍，维持）、
  db_state_audit / doc_heading_guard / view_reachability_scan 低收益候选维持。

## 5 终态回填

**改动面**：根仓 `scripts/prod_face.py`（+92：字符串字面量感知的 code_of + 6 条双向 selftest）、
本台账、`stepby-vue` gitlink；`stepby-vue` 仓 `src/utils/unhandledPromise.guard.test.ts`
（安全 callee 白名单 + 可证伪自检）；**stepby-axum 零改动**。

**级联修复**：

1. 全门禁电池首跑 `prettiersynth` FAIL —— 根因是我改完守卫测试后未重新格式化该文件
   （`⑩e 真树全合规` 检出 1 个不合规文件）。`npx prettier --write` 该文件后复跑
   prettiersynth 26/26 + prettier 本体 864 文件 0 不合规，FAIL 清零。
2. 写台账后复跑 doc 门禁 5 把全绿、台账 .md 经 prettier 格式化。
3. `current-baselines.json` / AGENTS.md / TESTING.md 三处 vitest 断面数字保持 b180 权威值
   279/2752 不动（与 b181–b192 增量轮惯例一致；本轮 282/2781 记在 §2 作增量实测证据，
   不破坏"b180 权威读数"的历史叙述，doc 门禁三方一致保持绿）。

**提交**：`stepby-vue` `0d40509`（守卫测试修复，lint-staged eslint+prettier 正常执行）；
根仓 `e6f2128`（`scripts/prod_face.py` + 台账 + gitlink）+ `46ff95a`（悬挂基线终态）；
axum 零改动无提交。

**悬挂终态**：审计 EXIT=0，red=[]（vue 不可达回到基线 5 枚）。vue 提交产生的 lint-staged
备份 `0f38423` 按 b191/b192 先例以树哈希尺定性——`0f38423^{tree}` = HEAD `0d40509^{tree}` =
`8d71758`（逐字符相同，`git diff --name-only` 0 文件）⇒ 钩子零改写、内容 100% 已落地；
已用 `commit-tree`（父 = 旧 tip `877877b` + 本枚）生成归档 `234d9e7`，
`refs/archive/lint-staged-backups` 前移、`merge-base --is-ancestor` 通过，
`dangling-audit-baseline.json` 的 repos/archived(131→132)/tip/dispositions 四项同步登记，
悬挂审计由 RED（新增 1 枚）转绿。全程未做不可逆清理（b86 N-5）。

**验证终态**：全量 vitest 282/2781 EXIT=0、守卫定向 3/3、prettiersynth 26/26、
prettier 本体 864 文件 0 不合规、run-gates selftest 72/72、dangling selftest 45/45、
prod_face selftest 34 条双向 + 变异实证（换回旧刀口精确报 3 条红，恢复全绿）、
iflet/rusthyg 两把门禁 selftest + 本体全绿、doc 门禁 5 把全 0、config_parity 0、
租户审计 PASS、py_compile 0。门禁电池 PASS 102→FAIL 清零（UNRUN 8 把为环境缺位，
均非本轮引入：后端产物陈旧/8080 未起 5 把、docker 未起 2 把，prettier 已复跑转绿）。
