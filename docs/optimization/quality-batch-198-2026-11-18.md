# 质量批次 b198 台账（2026-11-18）— 增量深审修复轮

> **起点**：b197 完整收口（根仓 51682a9），三仓干净、无 stash、无新增悬挂（red=[]）。
> Redis 关闭 ⇒ 启动 WSL Redis（PONG）后跑全量门禁电池作落地核查：PASS 103 / FAIL 0 /
> UNRUN 8（环境缺位）——基线无真红。无遗留任务、无半成品，本轮为全新增量轮。
> 用户强指令"只测变化面、每十轮一次全量" ⇒ 增量深审修复轮；全量断面仍属 b180（按要求不跑全量浏览器 e2e）。
>
> **方案分析纪律**：每项先回码取证（符号 + 触发链 + 用户可见后果），再问"有没有更优解"；
> 驳回项逐条给出回码依据，不凑数；落地项必带可证伪测试 + 变异实证 + 级联。

## 0 取证方法

- 全量门禁电池（run-gates.py 111 把）作起点落地核查基线：PASS 103 / FAIL 0 / UNRUN 8
  （docdelta/actgate/perfthrottle/backendlog/operlog/endpcov/helmmatrix/nginx，环境缺位）——无真红。
- 三路 Explore agent 并行只读深审（后端 / 前端 / 门禁 e2e），带 b197 排除清单 +
  "所引文件:行号必须亲眼确认"纪律；主审对每条回报再回码复核，重复历史裁决先查台账。
- 主审独立深挖 emit_event 全 10 处租户口径、latestRequest 原语与承诺面、baseline 快照生成链。

## 1 落地项（每项含级联 + 可证伪）

### 1.1【P1·前端 UX/多租户】tenant/nav 目标租户下拉切换 loadAll 无竞态守卫 → 跨租户写错对象

**根因（frontend agent 报 + 主审回码确认）**：`views/system/tenant/nav/index.vue::loadAll`（:293）
是平台代管"自建导航"页的取数入口，被租户下拉 `@change`（:21）/重试/刷新/保存后回调多处触发，
用 `Promise.all([listTenantNav(targetTenantId), tenantNavOptions(targetTenantId)])` 后**无条件**
写 `rows/menuOptions/blocked/loadFailed/finally:loading`，无任何 latest guard 或身份对账。
慢网下平台操作者先选租户 A（请求在途）、再改选 B，A 的迟到响应后到覆盖表格为 A 的导航项；
用户看到的是 B 下拉却点 A 行「修改」，`openEdit`/`submitForm`（:361/:389）以当前下拉的
`targetTenantId=B` 提交 A 行的主键 `l3Id` ⇒ **跨租户把 A 的导航配置写到 B 名下**，属写侧事故。
该函数既不叫 `getList`（避开规则 A 的派生采集面），也不在规则 D 的 `WIRED_TARGETS` 白名单，
因此既有竞态守卫恒绿——白名单盲区（与 b181 三个高频页同族）。

**方案分析**：候选 A 给下拉加 disabled 锁（降 UX、且保存后回调仍会并发，不根治）；
候选 B（**采纳**）复用本仓单一原语 `createLatestGuard`：`begin()` 放在**所有早退判断之前**
（清空选择 `canLoad=false` 时也要作废旧票），`try/catch/finally` 三落地块各判 `isCurrent(ticket)`。
身份切换由 `begin()` 的作废机制天然提供（每次 `@change` 都重新 begin），无需手写身份快照。

**级联**：
- 组件 import + 实例 + loadAll 三块判票（1 文件）。
- `latestRequest.guard.test.ts` 的 `WIRED_TARGETS` 新增 `views/system/tenant/nav/index.vue::loadAll`
  （承诺面函数 30→31、文件 18→19），使其受⑦真实树逐块判票 + ⑨差异法活性（变异摘票必红）保护。

**证伪**：变异把 3 处 `loadGuard.isCurrent(ticket)` 改名后，⑦精确报 3 条"落地块未判票"、
⑨报"无可摘判票"，还原后 10/10 绿。定向 vitest 16/16。

### 1.2【P2·后端数据正确性/多租户】WebHook 三处"改/删"事件取操作者租户，与同族主体租户口径矛盾

**根因（backend agent 报 + 主审回码确认）**：`emit_event` 第 4 参经 `filter_groups_by_tenant`
（`sys_web_hook_service.rs:598`）精确过滤"事件投给哪个租户的回调组"，payload 的 `tenantId`
也随之写到事件体。全 10 处 emit 盘点：`role.created`（:221）/`user.created`（:493）/
`user.updated`（:562，b71 已按主体租户修复）/`login.success` 均取**事件主体租户**；唯独
`role.updated`（:275）/`role.deleted`（:352）/`user.deleted`（:691）取 `operator.tenant_id()`。
平台管理员（tid=0）代管编辑/删除租户的角色/用户时，事件被投给**平台 hook**，目标租户的
订阅者永远收不到，payload `tenantId` 被写成 0（错误归属）——与 user.updated 的 b71 修复
同一族的跨租户投递缺陷。`webhook_tenant.rs` 集成测试只覆盖 user.created，三处无锁。

**方案分析**：
- agent 首发（批量按主体租户**分组发多个事件**）：事件数从 1 变 N、破坏下游 webhook 契约、
  拆散"一次批量操作"的整体语义，改动大风险高。
- 备选（补 subjectTenantIds 由下游路由）：投递过滤逻辑外泄到消费者，不彻底。
- 候选（**采纳**）：抽单一纯函数 `event_tenant_id(subject, operator)`（`sys_web_hook_service.rs`），
  语义"有唯一主体取主体、无主体回落操作者"。单主体事件（role.updated）fail-closed 取
  `vo.role.tenant_id`（与 user.updated 同构：`get_role_by_id` 失败时 edit_role 内部 find_by_id
  也必失败，不改变用户可见结果）；批量删除复用审计已解析的"唯一主体租户"
  （`all_resolved && len==1` 才 `Some`，与 target_tenant 保持 NULL 的口径一致），跨租户/解析
  失败回落操作者。事件数不变、零额外查询、三处共用单一事实源。

**级联**：
- `sys_web_hook_service.rs` 新增 `event_tenant_id` 纯函数 + 单测。
- `sys_role_handler.rs::edit` 由 `match Ok + warn 回落` 改 fail-closed 单读，同时供审计与事件。
- `sys_role_handler.rs::remove` / `sys_user_handler.rs::remove` 审计归属块改建决议变量供事件复用。

**证伪**：变异把 `event_tenant_id` 改回恒定操作者（旧口径）后，单测精确红（left:0 right:42），
还原绿。webhook service 单测 20/20、clippy -D warnings 0、check 0。

### 1.3【P2·门禁基建】e2e_assertion_scan 的 baseline.files 死数据 → 删记账文件可绕过棘轮

**根因（gate agent 报 + 主审回码 + 运行复现）**：`scripts/e2e_assertion_scan.py` 的
`baseline_problems`（:557）只比 `total` / `by_kind`，从不读快照的 `files` 段——该段生成后
**从无人消费**（`scripts/e2e-assertion-baseline.json` 14 个文件清单形同虚设）。采集面防线只有
`MIN_TARGET_FILES=6` + 4 个钉死入口，远低于真树 23。删掉一个含记录点的记账文件（连带其内
恒真断言一起消失）能把 total 洗低、门禁照常绿 ⇒ "用删文件绕过棘轮"。附带发现：快照生成把
**机器绝对路径**（`D:/...`）写进 files 键，换机器/换目录重生成即整段漂移，不可移植。

**方案分析**：
- 候选 A 抬 MIN 阈值（点名不了具体文件、阈值随真树增长反复调、假红）——否。
- 候选 B 手抄全 23 文件白名单（必腐化，b89 教训）——否。
- 候选（**采纳**）：① 激活 `files` 为**登记型**判据——baseline 登记的每个文件必须仍在当前
  采集面（路径归一化消除 `./` 与绝对路径差异），判"删文件绕过"；只禁删不禁增（b194 扩面
  14→23 是合法演进，硬卡数量会假红），新增由 total/by_kind 棘轮 + strict 面约束。
  ② 快照 files 键改相对 root 的正斜杠路径（可移植）。③ 刷新 baseline 至当前 23 文件（LF）。

**证伪**：selftest 新增 5 例（登记文件消失判红并点名 / 两种路径形状都在不误报 / 新增不误报 /
cur_files=None 跳过）；变异把登记判据整段失效后 selftest 精确红 1 条，还原绿。真树
`--strict --baseline` 绿（total 0→0）。eol 门禁绿（LF 无 CRLF）。

## 2 验证（变化面，本轮增量）

| 判据 | 读数 |
| --- | --- |
| 全量门禁电池（起点落地核查） | PASS 103 / FAIL 0 / UNRUN 8（环境缺位）；无真红 |
| 变化面门禁（assertscan/docgate/mdsurfface/eol/iflet/rusthyg） | 9/9 PASS |
| 文档/租户/配置门禁（docnum/nclaim/ncite/tenant/cfgparity/cfgstruct/linkaudit） | 14/14 PASS |
| cargo fmt --all / clippy --workspace --all-targets -D warnings / check --workspace | 全 EXIT=0 |
| 后端 webhook service 单测（含新增 event_tenant_id） | 20 passed / 0 failed |
| 前端定向 vitest（latestRequest guard + 行为） | 16/16 |
| vue-tsc / eslint / prettier（改动面） | 全 EXIT=0（守卫测试改后已重跑 prettier） |
| assertscan selftest / --strict --baseline 真树 | SYNTH_OK / total 0→0 EXIT=0 |
| 三处变异实证（前端判票 / 后端决议 / 门禁登记判据） | 各精确变红、还原全绿 |
| py_compile（改动脚本）/ eol / dangling_audit | 全 EXIT=0 |

**浏览器面 e2e 跳过**：本轮改动为前端组件守卫接线 + 后端 handler/service、门禁 Python 脚本，
嵌入式产物未变，按"只测变化面"不跑全量浏览器 e2e。全量断面仍属 b180（下批十轮节点补跑）。

## 3 判定不落地 / 挂账（逐条回码取证）

- 【前端 agent 3 条存疑】report/designer loadDashboards（调用点窗口小、loadLayout 已有身份对账）、
  monitor/frontendError loadStats（statsDays 常量、语义相同、旧 finally 仅关 loading）、
  HeaderNotice/DetailView fetchDetail（抽屉遮罩降低触发、仅展示侧错位）——均回码确认后果轻/已有
  部分防护，不值当本轮立项；记台账供后续累计到阈值再处理。
- 【前端 agent 已核方向】权限判定、空载荷崩溃、Vue key、导出重复提交、弹窗脏值——全仓确认已有防护。
- 【后端 agent 5 方向】读-判断-写竞态、多租户范围读三态、权限契约、fail-open/一次性迁移、
  资源上限背压、出站 RAII——均已回码确认现有防护到位，无真缺陷。
- 【门禁 agent 已驳回方向】prod_face Cargo.toml fail-open（b197 已 FATAL）、iflet/rust_hygiene
  成员消失（逐成员 fail-closed + MIN_FACE）、view_reachability（b196/b197 已修）、自检载体
  （76 条 SYNTH_OK、synth 缺口 0）、门禁数文档漂移（--count=111 一致）、`//` 截断（b193 已修）。

## 4 悬挂提交分析

起点三仓 `git fsck --dangling --no-reflogs`：根仓 7 blob / axum 1 blob + 1 tree（无 commit）/
vue 5 commit（全部在 dispositions 有逐枚定性，历史归档包装作废件）；`dangling_audit.py` 判
`✅ 无新增不可达提交`。**无待合并悬挂提交**。本轮 vue/axum commit 若留 lint-staged WIP 备份，
按树哈希尺定性后归档（见 §5）。

## 5 提交与门禁数（终态）

- **提交**：axum `73f2f69`（WebHook 改删事件租户口径统一为事件主体，3 文件）/
  vue `b839eb4`（租户导航取数竞态守卫 + 承诺面扩员，2 文件，lint-staged hook 正常执行）/
  根仓 `c13b8c6`（门禁脚本 + baseline 刷新 + b198 台账 + 双 gitlink + 悬挂基线）。
  提交后 doc/eol 门禁复核 12/12 全绿。
- **lint-staged WIP**：vue commit 留备份 `bb5092d`；树哈希尺定性——WIP^{tree}=9856c8d 与提交后
  HEAD b839eb4^{tree}=9856c8d 整树逐字节相同、git diff 空输出，无独有内容。归档包装 `d8e7f03`
  （父 89d37e2+bb5092d，树=HEAD 9856c8d）并入 `refs/archive/lint-staged-backups`；dispositions
  146→147、archived 136→137、tip→d8e7f03，悬挂 red=[]，无不可逆清理。
- **门禁数**：run-gates 111 把不变（本轮未新增门禁；assertscan 改动在既有脚本内 + selftest 扩员 5 例，
  latestRequest.guard 承诺面扩 1 站点）。
- **三仓干净**：提交后 axum/vue 工作区无改动；根仓 gitlink 指向 axum `73f2f69` / vue `b839eb4`。
