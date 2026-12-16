# 质量批次 b548 — AI SQL 围栏解析、树形排序在途编辑竞态与会话超时警告框续期

- 日期：2026-12-16
- 起点：根 `d79b8d4e62ee1a20536da9dea33841199e8b0f62` / 后端 `b2c14b1091517dccff564bcc8c400efc949baebf` / 前端 `d216de62d663180e78bdbedc70becac49c6f3e16`（三仓 clean，b547 终态）
- 性质：AI 问数解析只认小写首个 `sql` 围栏，合法大写/单行/非首个围栏块被误判为“未能从 AI 回复中提取 SQL”；树形表格保存排序成功时用屏幕当前值覆盖全部行的原始基线、失败时整表回滚，吞掉请求在飞期间的新编辑；会话超时警告框打开期间鼠标/键盘活动仍刷新最后活动时间，但倒计时文案不刷新且到点不再登出，弹框可悬挂至下一次完整超时。P2 正确性/可靠性/UX

## 1. 扫描取证

本轮扫描后端 `common`/`utils`/`ai` 与前端 `utils`/`composables` 共享基础能力，并沿调用点复核业务流程与相邻实现：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/ai/service.rs::extract_sql` | 仅调用 `answer.find` 查找固定小写 `sql` 围栏且只取首个围栏块；首个块为其它语言、标签为大写/混合大小写、单行围栏或 SQL 块不在首位时会返回 `None` 或混入闭合反引号/语言标签 | 确认真实缺陷（P2 正确性/UX） |
| `stepby-vue/src/composables/useTreeTableSort.ts::handleSaveSort` | 成功回调调用 `recordOriginalOrders(listRef.value)` 把发起请求后屏幕上所有行的当前值都写成新基线，包含请求在飞期间用户新改、后端并未保存的行；失败回调 `restore` 无差别恢复整表，吞掉在飞期间对其它行或同一行的新编辑 | 确认真实缺陷（P2 可靠性/数据一致性） |
| `stepby-vue/src/composables/useSessionTimeout.ts::handleUserActivity` | 警告框打开意味着 `warningShown=true`，但活动监听仍刷新 `lastActivity`；倒计时文案是弹框时一次性字符串不会刷新，原到点时刻因活动被推迟，框又因 `warningShown` 仍为 true 不再重弹，用户不点按钮时框可悬挂到下一次完整超时 | 确认真实缺陷（P2 安全/UX） |
| 已核查未定案的相邻候选 | 后端 `datetime` 本地/DST/UTC 区间解析、`query_norm`、`masking`、`upload`/分片上传、`url_check`/`ssrf`、`ip` 代理信任、`text_limit`、`clear_fields`、`cron_compat`、`ws_queue`、`page`/`sort`、`dns_txt`、`disk_space`、`http_download`、`cleanup_range`、`cron`；前端 `userPrefs`、`tableColumnPersist`、`searchPersistence`、`remoteOptions`、`latestGuard`、`faviconBadge`、`networkStatus`、`widgetLoad`、`export`、`mobileFilter`、`uploadAbort`、`columnPreferences`、`unsavedChangesGuard`、`pwd_policy`、`emailRecipients`、`slugFilename`、`csv`、`redirect`、`avatarFallback`、`menuQuery`、`cronPreview` 等 | 既有实现或专门单测已覆盖，无新增缺陷 |

## 2. 缺陷取证

- AI SQL 围栏解析过窄：`extract_sql` 先按字面量查找三反引号紧跟小写 `sql` 的前缀；大模型按提示词输出时仍常见首行标签为 `SQL`、`Sql`、`mysql`、`postgresql` 等大小写/方言变体，或 SQL 与开闭三反引号写在同一行的单行围栏。此时小写查找失败后，通用分支把整段（含语言标签）与 `SELECT` 做前缀比较也会失败，最终落到逐行扫描：多行代码块若首行是语言标签，会取到后面的 SELECT 行但单行围栏会把闭合反引号原样带入 SQL；回答先给出 Python/说明块时也只检查首个围栏。后果是合法 SQL 被 `chat` 判为提取失败，或带尾围栏的 SQL 进入 SQL 守卫后被拒绝。
- 树形排序基线被在途编辑污染：`handleSaveSort` 收集 `changedIds/changedOrderNums` 后发出请求，但成功回调不区分“本次提交了哪些行”，直接对当前 `listRef.value` 整树 `recordOriginalOrders`。请求在飞期间用户可继续编辑：① 改了另一行，成功后该行基线被推进到未保存的新值，后续“无变更”误判，切页/刷新后编辑丢失；② 同一行又被改了一次，成功后基线变成第一次提交值、当前值仍是新值虽保留脏态，但另一行问题仍存在。失败回调则遍历整表将每行恢复到旧基线，把在飞期间用户的新编辑一并吞掉，界面与用户刚输入的内容不符。
- 会话超时警告框倒计时与真实登出脱节：`checkTimeout` 只在 `warningShown=false` 时弹框一次；弹框文案用触发时 `remainingMs` 计算固定秒数。`handleUserActivity` 在警告框打开时仍把 `lastActivity` 刷新为当前时刻，导致 `elapsed` 重新归零，原定登出时刻不再触发 `handleLogout`；而 `warningShown` 始终为 true，下一次接近超时也不会再弹新框或刷新文案，弹框可以一直留在屏幕上直到再过一整个超时周期无操作才被动登出。对用户表现为“说 60 秒后退出却一直不退”，也会让安全会话超时被鼠标移动无意延长。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. `extract_sql` 继续用 `find` 查找固定小写 `sql` 前缀，仅补大写查找 | 追加大写标签分支并逐个处理单行 | 不采用：标签变体与多块顺序仍会漏，且每加一种写法都要再打补丁 |
| B. 直接用正则匹配 `SELECT` 片段 | 从回答中抓 `SELECT...` 到分号 | 不采用：SQL 内字符串/注释可含分号，易截断或多取，破坏守卫边界 |
| C. 扫描全部围栏块并规范化语言标签与正文（采用） | 新增 `fenced_code_blocks` 逐块找开闭围栏，`fence_info_and_body` 拆可选语言标签（大小写不敏感识别 sql/mysql/postgresql/sqlite 等；任意无空白标签块也剥掉首行标签；首行直接是 SELECT 的无标签块不误当标签）；优先 SQL 标签非空块，其次正文以 SELECT 开头的块，最后逐行剥离行内/尾部围栏并保留首条 SELECT 语义 | **采用**：覆盖大小写、单行/多行、非首个块、普通代码块，且不改变单条 SELECT 提取契约 |
| D. 树排序成功回调保留 `recordOriginalOrders` 只加按钮防重 | 依赖 `sortLoading` 禁用输入框 | 不采用：在途期间仍可能有未禁用的其它控件/快捷键改动，根因是基线推进范围不对 |
| E. 记录提交快照，成功后只推进已提交行基线（采用） | 收集变更时同步保存 `id → {submitted, previous}`；成功后只把这些 id 的 `originalOrders` 设为本次提交值，在飞期间新值保持相对基线脏态 | **采用**：后端实际持久化集合与基线推进集合一致，不吞新编辑 |
| F. 失败时整表回滚 | 保留现有 `restore(listRef.value)` | 不采用：会把在飞期间用户的新编辑回滚成旧值 |
| G. 失败时只回滚仍等于提交快照的行（采用） | 遍历当前树，仅当行当前值与 `submitted` 字符串相等时恢复 `previous`；在飞期间又被改过的行保留用户新值并继续为脏 | **采用**：已提交未再动的行恢复旧值，新编辑保留且下次保存可再次提交 |
| H. 警告框期间所有活动都直接续期并重刷倒计时 | 把弹框文案改成响应式或以活动关闭弹框 | 不采用：改动大且会弱化“弹框需显式确认”的既有安全语义；活动冒泡还可能触发重复弹框 |
| I. 警告框打开期间活动不刷新 `lastActivity`，仅确认按钮续期（采用） | `handleUserActivity` 在 `warningShown` 为 true 时直接返回；`handleWarning` 确认分支继续作为唯一续期入口 | **采用**：弹框倒计时与真实登出时刻一致，鼠标移动不会无意延长会话；取消/关闭仍走登出 |

## 4. 落地

### F1 后端 AI SQL 围栏解析（`src/ai/service.rs`）

- `extract_sql` 改为调用新增的 `fenced_code_blocks(answer)` 扫描全部闭合/未闭合反引号围栏，经 `fence_info_and_body` 拆出语言标签与正文；优先返回 SQL 语言标签（`sql`/`mysql`/`postgresql`/`postgres`/`pgsql`/`sqlite`/`sqlite3`/`tsql`/`plsql`/`mssql`，大小写不敏感）的非空代码块，其次返回任意语言块中正文以 `SELECT` 关键字开头的第一块，最后才走逐行回落。
- 单行围栏（开闭三反引号与 SQL 同行）、标签后同一行直接跟 SQL 的换行围栏、首行是 `SELECT` 的无标签块、首块为 Python 的非 SQL 块均已正确处理；回落行扫描剥离前导围栏、可选 SQL 标签与尾部闭合反引号，并在 `SELECT` 关键字后要求词边界，不再把 `SELECTED` 误判为查询。
- 新增 3 条单测：覆盖大小写/方言标签/单行/标签同行等 7 种围栏形态与尾部围栏不残留；覆盖非 SQL 首块、无标签 SELECT 块与注释开头块；覆盖无围栏普通行、行尾反引号、`SELECTED_VALUE` 否判与无 SQL 返回 `None`。

### F2 前端树形排序在途编辑快照（`src/composables/useTreeTableSort.ts`）

- `collectChanged` 在收集 `changedIds/changedOrderNums` 时同步记录 `submitted`（`Map<string, {submitted, previous}>`），以字符串主键对齐 `originalOrders` 现有口径。
- 成功回调不再对整棵当前树调用 `recordOriginalOrders`，只把本次提交过的 id 的基线设为请求中实际发送的 `submitted` 值；请求在飞期间其它行的新编辑保持旧基线、继续显示为脏。
- 失败回调 `restore` 仅对 `submitted` 中且当前值仍字符串等于 `submitted` 的行恢复 `previous`；在飞期间被再次编辑过的行保留用户新值，相对旧基线仍为脏，下一次保存可继续提交。
- `useTreeTableSort.test.ts` 新增 3 条回归：成功后不把另一行的在飞编辑写成已保存；成功后同一行更新编辑仍相对基线为脏并可再次保存；失败时只回滚未再动的提交行、保留另一行在飞新值并只再次提交它。

### F3 前端会话超时警告框续期边界（`src/composables/useSessionTimeout.ts`）

- `handleUserActivity` 在 `warningShown.value` 为 true 时直接返回，不刷新 `lastActivity`；注释明确续期唯一入口是 `handleWarning` 的 confirm 分支，点“继续操作”仍会重置活动时间，点取消/超时仍走原登出链路。
- `useSessionTimeout.test.ts` 新增 1 条回归：警告框打开后派发 `mousemove`/`keydown`/`click` 活动事件并推进 1 秒不提前登出，推进到原完整超时阈值后必须触发一次登出并显式关闭警告框；旧实现下活动事件会重置时间导致到点不登出，该用例必然失败。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test extract_sql --lib` | 3 passed，0 failed（新增 3 条围栏解析回归用例） |
| 后端 `cargo test 'ai::service' --lib` | 14 passed，0 failed（覆盖新增 3 条与既有 AI 服务用例） |
| 后端 `cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings` | 均 EXIT=0，零 warning |
| 前端变化面测试 `src/composables/useTreeTableSort.test.ts`、`useSessionTimeout.test.ts`、`src/views/system/dept/deptRace.test.ts` | 3 文件 41 passed，0 failed（15 + 23 + 3） |
| 前端 `npm run typecheck`、`npm run lint`、改动 4 文件 `prettier --check` | 全部 EXIT=0 |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| LLM 围栏代码块/SQL 提取 | 后端源码 `fenced_code_blocks`、`extract_sql`、`starts_with_select`、`is_sql_fence_lang` 全仓检索；前端 `extractSql`/`extractSQL` 检索 | 后端生产解析仅 `ai/service.rs::extract_sql` 一处，系统提示词第 3 条只是输出格式说明；无第二个 LLM 回答解析器或前端 SQL 提取副本，修复集中一处 |
| 树形表格排序保存/回滚 | 前端 `useTreeTableSort`、`handleSaveSort`、`recordOriginalOrders`、`originalOrders` 全仓检索 | 仅 `composables/useTreeTableSort.ts` 实现，调用点为 `views/system/menu/index.vue` 与 `views/system/dept/index.vue`，两处均只从列表加载后调用 `recordOriginalOrders`、保存按钮调共享 `handleSaveSort`，无页面内自写保存/回滚副本；共享修复同时覆盖两处 |
| 会话超时与空闲续期 | 前端 `useSessionTimeout`、`lastActivity`、`warningShown`、`sessionTimeout` 全仓检索 | 生产调用仅 `layout/index.vue` 一处；活动监听、定时检查与警告框确认均在该 composable 单一实现内，确认按钮是唯一续期分支；测试文件与 `visiblePolling.guard.test.ts` 无第二套超时计时器 |

## 7. 已知边界

- `extract_sql` 只识别反引号围栏（不解析 `~~~` 围栏），语言标签白名单覆盖常见 SQL 方言别名；无标签块正文不以 `SELECT` 开头但后续行含 SELECT 时沿用既有逐行回落只取首条 SELECT 行；单条 SELECT 与安全守卫契约不变，生成多条语句仍由 `sql_guard` 拒绝。
- 树排序快照以 `String(id)` 为键，与既有 `originalOrders` 基线键一致，假定树内节点 id 唯一；成功后只更新本次提交 id 的基线，请求期间在列表中被移除的行不会写回基线，重新加载页面会由 `recordOriginalOrders` 重建。若在飞期间用户把行改回旧基线值，失败时当前值不等于提交值故保留旧基线值，界面与服务端一致。
- 警告框打开期间的活动事件被忽略是刻意的安全/UX 边界：用户必须点击“继续操作”才续期，鼠标移动/键盘事件不再延长会话；实际登出仍由 10 秒间隔的定时检查触发，弹框文案为触发时四舍五入后的剩余秒数，与到点时刻存在既有最多约 10 秒检查粒度差。
- 本轮按每十轮一次约定未跑全量测试；改动无路由/权限/数据库迁移，影响面集中在后端 AI 服务 SQL 提取与前端树形排序、会话超时 composable 及其 menu/dept 消费页面。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `d79b8d4e62ee1a20536da9dea33841199e8b0f62`、后端 `b2c14b1091517dccff564bcc8c400efc949baebf`、前端 `d216de62d663180e78bdbedc70becac49c6f3e16`。
- 代码提交已完成：
  - 后端 `698454d159b63f60748b1e5845b7eb33fef5dbd9` `fix(backend,b548): parse fenced SQL blocks case-insensitively`（1 文件 +217/−19，树 `9f15b89d6e55cb88aa392ef3a0c89068d59175d9`）。
  - 前端 `33b15d2cf102ab7eecf687501fca10241fff27a9` `fix(frontend,b548): preserve in-flight tree sort edits and honor timeout warning`（4 文件 +127/−5，树 `fdf501ade1bf54d5f3e6186b04bb179d85fbb542`）。
- 前端 pre-commit 备份合并：lint-staged 留下备份 `8412a5b75b14dd9d92552dbf4c9b660d1e48e587`（WIP on main: d216de6），两父为提交前 HEAD `d216de62d663180e78bdbedc70becac49c6f3e16` 与 index `63b039e461d0a3108ccf24a42d1999807340eaae`；其树 `fdf501ade1bf54d5f3e6186b04bb179d85fbb542` 与提交后前端 HEAD `33b15d2cf102ab7eecf687501fca10241fff27a9` 树逐字符相同，`git diff --name-only 8412a5b 33b15d2` 输出为空（0 文件）。已以旧归档 tip `5f8b2060983320366ff9757c99a20f22baba1a49` 与备份为父生成归档包装 `9c58acadcdac155190d52a57377f3c8e0bc37d27`（树=HEAD 树），前移前端 `refs/archive/lint-staged-backups`，`merge-base --is-ancestor` 核对旧 tip 与备份均可达；写入 dispositions 并运行 `python scripts\dangling_audit.py --update-baseline`（EXIT=0），archived 段从 361 枚更新为 362 枚。
- 悬挂提交审计：只读 `python scripts\dangling_audit.py` 为 43 枚（根 11 / 后端 6 / 前端 26），EXIT=0，无新增未处置不可达提交，归档引用逐枚覆盖 archived 段登记的 362 枚提交。
- graphify 已执行 `graphify update . *> _b548_graphify.log`（EXIT=0）：增量重提取 19/2740 个扫描文件，重建 45574 nodes / 95044 edges / 1728 communities（b547 为 45544 / 95004 / 1684）；保留 408 saved labels，316 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b548_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，237s）**；docgate 222.8s、dupdoc 1.3s、docdeltasynth 9.5s、docdelta 0.6s、metricsdoc 0.8s、docnumsynth 1.5s、docnum 0.3s 全部通过；11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。
- 根仓首提交 `608ef8625a1f0ec9afad5e73a2a5615892ed3a9c` `docs(b548): record fenced SQL, tree sort race and session timeout fixes`（5 文件 +127/−4，树 `a91c9efaca82732dbd8919db936a1eca66217bed`），含本台账、`CHANGELOG.md`、悬挂审计基线更新与后端子模块/前端子模块指针。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b548_docgate2.log` 确认 **7 PASS / 0 FAIL / 0 UNRUN（共 7，15s）**（docgate 3.4s、dupdoc 0.6s、docdeltasynth 8.0s、docdelta 0.6s、metricsdoc 0.5s、docnumsynth 1.5s、docnum 0.2s）；11 项手工守卫（同首次清单）在收尾差异上复跑全部 EXIT=0；收尾文档提交后核对三仓 clean 且根仓 `git ls-tree HEAD stepby-axum stepby-vue` 与子仓 HEAD 一致。

## 9. 文件清单

- 修改：`stepby-axum/src/ai/service.rs`
- 修改：`stepby-vue/src/composables/useTreeTableSort.ts`
- 修改：`stepby-vue/src/composables/useTreeTableSort.test.ts`
- 修改：`stepby-vue/src/composables/useSessionTimeout.ts`
- 修改：`stepby-vue/src/composables/useSessionTimeout.test.ts`
- 新增：`docs/optimization/quality-batch-548-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`