# 质量批次 b196 台账（2026-11-18）— 增量深审修复轮

> **起点**：b195 完整收口（根仓 be3f4ff），三仓干净、无 stash、无新增悬挂（red=[]）、
> Redis 在线（PONG）。无遗留任务、无半成品，本轮为全新增量轮。用户强指令"只测变化面、
> 每十轮一次全量" ⇒ 增量深审修复轮；全量断面仍属 b180（本轮按要求不跑全量浏览器 e2e）。
>
> **方案分析纪律**：每项先回码取证（符号 + 触发链 + 用户可见后果），再问"有没有更优解"；
> 驳回项逐条给出回码依据，不凑数；落地项必带可证伪测试 + 变异实证 + 级联。

## 0 取证方法

- 起点先跑**全量门禁电池**（run-gates.py 111 把）作落地核查基线：PASS 102 / FAIL 1（fmt）/
  UNRUN 8（docker/浏览器/日志/运行库环境缺位）——这直接暴露了本轮唯一真红 fmt。
- 三路 Explore agent 并行只读深审（后端 / 前端 / 门禁 e2e），带 b195 排除清单 +
  "所引文件:行号必须亲眼确认"纪律；主审对每条回报再回码复核，重复历史裁决的先查台账。

## 1 落地项（每项含级联 + 可证伪）

### 1.1【P1·门禁基建·实测红】rustfmt 1.11 下 fmt 门禁失败（CI 会红）

**根因**：b194 提交的 `upload_chunk.rs` / `upload_chunk_handler.rs` 三处写法（单行 let-else
`let Some(x) = … else { continue };`、长 assert! 单行、`.ok_or_else` 闭包体内缩）在新版
rustfmt 1.11.0 下被判格式不符。`cargo fmt --all -- --check` EXIT=1，而 CI 的 `Format check`
步正是这条命令 ⇒ main 分支在 CI 上必红。全量门禁电池实测唯一 FAIL 就是这把 `fmt`。

**修法**：`cargo fmt --all` 归一 3 处（2 文件、10 插 5 删），纯格式无语义变化。
**级联验证**：clippy --workspace --all-targets -D warnings 0；upload_chunk 定向 28/28；
`run-gates --only fmt` 由 FAIL 转 PASS。

### 1.2【P1·门禁基建】view_reachability_scan 采集面无下限（假绿）

**根因（gate agent 报 + 主审回码 + 变异实证）**：`iter_source_files(VIEWS)` 用 os.walk，
目录消失/改名时静默产 0 个视图；`orphans = []`、`broken=[]`（库侧无有效 component 时）、
`lost_sentinels=[]` 同时成立 ⇒ `--strict` 返回 0 并打印"✅ 无孤儿视图"。这是把"扫了 0 个
视图"读成"扫了且干净"。全仓其它扫描门禁都有 `MIN_*`/`require_volume` 地板（prod_face、
config_structure、dialect、e2e_assertion…），唯独这把在 b187 补地板时漏掉。

**方案分析**：
- 候选 A：硬编码一个大常量。风险是随页面增删腐化。
- 候选 B（**采纳**）：`MIN_VIEWS=100`（真树实测 147、留足正常增删余量）+ `--views-root`
  覆盖参数（仅自检用）。面 < 下限 ⇒ FATAL EXIT=2（"本轮不作数，判据没跑不是通过"），
  与 `prod_face.require_volume` 同口径。下限不消除菜单 component 断链判据对"整棵 views
  消失"的兜底，而是补上它兜不住的"采集器漏掉一个子目录"这一刀。

**级联**：`view_reachability_selftest.py` 增 ④ 薄面变异（临时薄 views 目录 + --views-root ⇒
必须 EXIT=2 且点名"视图采集面只有"），真树正控仍在③，双向闭合。
**证伪**：把 `MIN_VIEWS` 临时改 1 后自检精确报"下限失效"；恢复全绿。

### 1.3【P2·前端 UX】flow designer 新增边弹窗取消后脏值残留

**根因（frontend agent 报 + 主审回码确认）**：`flow/designer/index.vue:153` 打开按钮直接
`addEdgeOpen = true`，`useDialogDirtyGuard(addEdgeOpen, form)` 只接了 beforeClose/cancel、
**没传第三参 `onClosed`**；只有 `confirmAddEdge()` 成功路径清零 `newEdgeFrom/newEdgeTo`。
取消（含 Esc/遮罩确认离开）走 `cancel()`/`beforeClose()` → `onClosed` 钩子（本站点没传）⇒
半填端点残留。下次打开带着旧值，用户只改一端就确认 ⇒ 建出指向错误节点的连线（保存即
流程走向错误）。

**方案分析**：候选 A 在打开按钮处复位（要改模板 + 与 dirty guard 快照时机打架）；候选 B
在 `useDialogDirtyGuard` 的 `onClosed` 复位（该钩子语义正是"确认离开后复位"，confirmLeave
确认后 `beforeClose`/`cancel` 都会调它）——**采纳 B**，且 `confirmAddEdge` 直接置 false 不走
守卫、它自己已清零，两条路径互不干扰。
**证伪**：静态形状守卫 `addEdgeReset.guard.test.ts`（括号平衡取 `useDialogDirtyGuard(addEdgeOpen,…)`
调用文本，钉 onClosed 复位两个 ref）+ 合成正控（换别的 visible 不得误纳）。变异删掉 onClosed
块后精确红 1 条、正控仍绿。

## 2 验证（变化面，本轮增量）

| 判据 | 读数 |
| --- | --- |
| 全量门禁电池（起点落地核查） | PASS 102 / FAIL 1（fmt）/ UNRUN 8（环境缺位）；修后 fmt 转 PASS |
| cargo fmt --all -- --check | EXIT=0（修复前 EXIT=1，3 处） |
| cargo clippy --workspace --all-targets -D warnings | EXIT=0 |
| cargo test --lib upload_chunk | 28/28（fmt 改动面） |
| run-gates --selftest | 76/76 |
| view_reachability_selftest / scan --strict | SYNTH_OK / 147 视图全可达、0 孤儿 0 断链 |
| viewreach 下限变异实证 | MIN_VIEWS=1 时自检精确报"下限失效"，恢复全绿 |
| 前端相关 vitest（flow/dialog 守卫 4 文件） | 37/37 |
| flow 复位守卫变异实证 | 删 onClosed 精确红 1 条、正控绿 |
| vue-tsc / eslint / prettier（改动面） | 全 EXIT=0 |
| md table / eol / dangling / tenant-audit --full --gate | 全 EXIT=0 |
| py_compile（2 个改动脚本） | EXIT=0 |

**浏览器面 e2e 跳过**：本轮改动为门禁 Python 脚本、前端组件守卫接线、Rust 纯格式，嵌入式
产物未变，按"只测变化面"不跑 1 小时+ 全量浏览器 e2e。全量断面仍属 b180（下批十轮节点补跑）。

## 3 判定不落地 / 挂账（逐条回码取证）

- 【后端 P0·重复驳回】报表数据集试跑 SQL 无租户谓词——与 b193 §3 完全同一条，b193 已回码
  G-01 设计 §183/§190 + 三层开关（report.designer 默认 off）+ 归属守卫 `ensure_access` +
  `validate_select_template` fail-closed + LIMIT 100 + 只读账号兜底 + M1"各自隔离"拍板，
  结论"注入谓词属需求变更/能力收窄，非缺陷修复"。按 AGENTS"能力全备、默认安全、开源自配"
  定位，本轮不重复立项（排除清单未列该条导致 agent 重报，已在台账固化裁决供下轮带面）。
- 【后端其余 4 向】update lost-update（全仓 last-write-wins 既有契约、无版本号、无法写红测）、
  批量导入（单事务 + 逐行 tenant_allowed）、缓存租户污染（键含 tid、失效带 tid）、路径穿越
  （文件名清洗 + canonicalize + Zip Slip 防护）、审计链（锁 + sequence + verify fail-closed）
  均回码确认有防护，不立项。
- 【门禁候选 2·tz 棘轮反向】`regressions` 只遍历 current：设计文档明确"列消失/新增 ⇒ 报告
  列出，改善只算提示"，坏列消失是改善（该写路径已删），不是退步；且该列若复现 local 时
  prev=None 仍会被判新退步，无永久防护丢失。驳回（设计口径，非缺陷）。
- 【门禁候选 3·skip 逐身份对账】skip 基线是**固定全量套件的 total 天花板**，身份级棘轮要改
  基线 schema + runner 通道（设计变更，非缺陷）；`isToolBrokenSkip` 桶已挡工具自曝类 skip，
  业务 skip 的逐 case 追踪属增强需求。驳回。
- 【门禁方向 1】run-gates 主循环异常路径全部 fail-closed（UNRUN 计入非零退出码），无吞成
  PASS 站点；`PermissionError` 裸栈是整轮中止（红、概率极低），不立项。

## 4 悬挂提交分析

三仓 `git fsck --dangling --no-reflogs`：**根仓 0 / axum 0 / vue 5**，无新增不可达提交；
vue 5 枚全部在 `dangling-audit-baseline.json` dispositions 有逐枚定性（历史归档包装作废件），
`dangling_audit.py` 判 `✅ 无新增不可达提交`。**无需合并处理的悬挂提交**。本轮若 vue commit
产生新 WIP 备份，按树哈希尺定性后归档（见 §5）。

## 5 提交与门禁数（终态）

- **提交**：axum `7d54a68`（rustfmt 1.11 格式归一，2 文件）/ vue `e8e478b`（新增边取消复位，
  2 文件 94 插入）/ 根仓 `（本条提交后回填）`（2 门禁脚本 + b196 台账 + 双 gitlink + 悬挂基线）。
- **lint-staged WIP**：vue commit 留备份 `d8cc708`；树哈希尺定性——WIP^{tree}=297a842 与提交后
  HEAD^{tree}=297a842 整树逐字节相同、git diff 空输出，无独有内容。归档包装 `9f5f39e`
  （父 5978c9+d8cc708、树=HEAD 297a842）并入 `refs/archive/lint-staged-backups`；
  dispositions 144→145、archived 134→135、tip→9f5f39e，悬挂 red=[]，无不可逆清理。
- **门禁数**：run-gates 111 把不变（本轮未新增门禁；viewreach 下限加在既有脚本内 + 自检加一条）。
- **三仓干净**：提交后 axum/vue 工作区无改动；根仓 gitlink 指向 axum `7d54a68` / vue `e8e478b`。
