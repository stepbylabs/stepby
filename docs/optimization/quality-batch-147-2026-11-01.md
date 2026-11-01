# 批一百四十七（2026-11-01）｜操作录制与回放：把「录一次、反复跑」做成端到端可证的链路

> 档位＝**增量轮**。只跑本批产生变化的判据与影响面；全量浏览器三套件与 85 把电池整跑仍排在 **b150**（b145 N-145-G 未变）。

## 0. 一句话

本批在仓库里**从零**建起一条「把用户的真实操作录下来、再按原样重放」的链路：采集放在 HTTP 边界（唯一所有写操作必经之处），回放走**回环 HTTP**（与生产同一条中间件/权限/限流/审计链），靠「返回值抽取规则 + `{{var}}` 占位符」让"第一步新建返回的 id → 第二步删除它"这种序列可以反复执行，导出侧给 curl / `.http` / JSON 三种可交接形态。收口期一并修掉 10 处真缺陷，其中 4 处是**上一版自己写错的**（菜单号撞号、`.http` 变量语法、预检把必失败报成正常、列表页漏拉数据），全部由判据（而非通读）抓出。

凭证：libtest **2051 passed / 0 failed / 1 ignored**（排除并行窗口未跟踪模块后；含该模块为 2058/1，唯一红属其 WIP）、`clippy --all-targets -D warnings` / `cargo fmt --all -- --check` / `cargo build` 全 EXIT=0、`vitest` **240 文件 / 2244 例** EXIT=0、`vue-tsc` / `eslint` EXIT=0、新增 e2e **F158 15 断言 / 15 通过 / 0 失败**、文档面 7 把 PASS、悬挂提交审计 0 枚新增。逐条见 §4。

---

## 1. 立项：仓库里原本没有任何「录制」能力

先把"要优化的东西存不存在"查清楚，再动手——这一步决定本批是"扩建"还是"新建"。

| 探针 | 命令 | 实测 |
| --- | --- | --- |
| 生产码里的录制/回放 | `rg -n "录制\|replay" src/ --glob '!*test*'` | 0 命中 |
| 进度中心 | `sys_task` 相关处理器 | 只有进度看板（`progress/total/status`），没有"步骤"概念 |
| 既有"转发"能力 | `sys_http_debug` | 一次性手工转发：目标地址与体由调用方每次填，不保存、不可重放 |

结论：这是**新建**，不是优化既有功能；因此"设计判据"必须写在代码里（本批每份新文件头都有"为什么是这个形状"），否则下一批只能靠考古。

### 1.1 回放走哪条路：三个方案的可证伪差别

| 方案 | 走生产中间件 | 能作为"端到端可跑"的证据 | 代价 |
| --- | --- | --- | --- |
| 进程内 `Router::oneshot` | 部分（需自建请求上下文） | 弱：绕开真实监听/连接层 | 低 |
| 服务层直调 handler 内函数 | 否 | 否：等于自己调自己 | 最低 |
| **回环 HTTP（本批选定）** | **是**（auth/权限/限流/审计/操作日志全在链上） | **是**：真发请求、真收状态码 | 中（需自解析 base_url） |

选定第三条的理由只一条：**只有它能证明"这条链路端到端能跑"**——前两条即使全绿，也不能排除"真实带令牌打过来时被权限或租户谓词拦掉"。代价是必须知道自己的监听地址，因此 `self_base_url(state)` 从 `config.server.port` 取，取不到（=0）时**返回 400 而不是猜一个端口**。

---

## 2. 链路设计（每条判据都写进了代码）

### 2.1 采集放在 HTTP 边界，而不是前端埋点

前端埋点只能录"前端认为用户做了什么"，而**唯一所有写操作必经之处是 HTTP 边界**。因此采集做成中间件 `middleware/op_recording.rs`，开关是请求头 `X-Record-Into: <recordingId>`。

四条硬约束（都在代码注释里，且各有判据）：

1. **无头即零成本**：没有该头时只做一次 header 查找就 `next.run(req)`，不进 body 读取路径——它挂在所有受保护路由上，任何"每请求读一遍 body"的实现都会让全站吞吐减半；
2. **必须缓冲 body 再放回**：axum 的 `Json<T>` 会消费 body，不缓冲只能录到空体（回放时发出空请求 = 录了个寂寞）；上限 64 KiB，超限**不静默吞**（回 413，让调用方看到"体太大且你开了录制"）；
3. **凭据永不入库**：`filter_headers` 走白名单（`content-type` / `accept` / `x-request-id` 一类），`redact_json_like` / `redact_query` 按字段名（`password`/`token`/`secret`/`apikey`…）把值替换成 `***`，**不改格式**（改格式会让回放的 JSON 解析失败）；回放时身份用**执行者自己的令牌**（`bearer_auth`），所以录制不持有任何凭据，也没有提权面；
4. **采集失败不外溢**：写库在 `spawn_tracked("op_recording_capture", LIGHT_DB_BUDGET, …)` 里做——用户本来只是在正常干活，录不上是我们的问题，不能让他这次操作失败；失败留 WARN + `stepby_recording_events_total{phase="capture",outcome="error"}`。

判定函数 `decide_capture` 是**纯函数**且返回五态（`Capture` / `NotMutating` / `Excluded(&str)` / `BadPath` / `Full`），每态一个不同的 `outcome` 标签——"为什么这次没录上"必须可归因，否则用户只看到"录了三条就停了"。

### 2.2 变量链：让「录一次、反复跑」真的成立

录制如果只存死路径，第二次回放就会撞"该名称已存在"或删到别人刚建的行。让序列可重放的最小机制是两步：

1. 步骤上存 `extract_json`（`{"deptId":"data.deptId"}`）——回放该步成功后按**点路径**从响应体取值；
2. 后续步骤的 path/body 用 `{{deptId}}` 引用。

`substitute_vars` **缺变量必须点名**（`缺少变量 {{deptId}}`），不能替换成空串——空串会让请求"看起来发出去了"，实际打到 `/system/dept/`，是一次静默的错误请求。

### 2.3 预检（dry-run）**不推进变量**，这是刻意的

首版预检把抽取规则的点路径当值填进 `vars`，于是第 2 步的 `{{scratchStepId}}` 被替换成字面量 `data.stepId`、`problem` 为空——**把"真跑必失败"报成"预检通过"**。这是本批最值得记的一条：预检的价值全在"提前说出哪一步会坏"，替它猜值等于把判据变成安慰剂。现在预检只渲染、不推进变量，缺变量的步骤在预检里就被点名（判据：`preview_renders_and_flags_missing_vars_without_network`）。

### 2.4 回放执行：后台任务 + 有界轮询 + 遇错即停

- 启动即返回（`run_id` / `task_id` / `total` 在**执行前**就已入库），执行体走 `spawn_tracked("op_recording_replay", 600s, …)`：超时与 panic 都被隔离，任务行落终态；
- `stop_on_error` 默认 true：前序失败后其余步骤记 `skipped`（不是 `failed`——"没跑"与"跑了但错"是两种事实）；
- 前端轮询 60 次 × 1.5s（约 90s），**超时如实提示"仍在后台运行"**，不谎称完成；
- 逐步骤写 `detail_json`，任务被超时中断时已跑完的步骤仍可归因；`sys_task` 只管进度，逐步骤结论进 `sys_op_recording_run`（不复用 `result_msg`：把 N 条结构化结论压成一句话，事后无法归因是哪一步坏了）；
- 每一步一个 `OutboundGuard::start("recording_replay")`：一次回放 = N 条出站事实，指标里能看见"哪一步慢"。

### 2.5 重活闸与租户

回放是"对本租户连续出网并可能写对端业务数据"，因此进 `HeavyEntry::RecordingReplay`（2 许可），且取闸必须排在 `.start(` **之前**（否则拒绝发生在活干完之后）；dry-run 不占许可。三张表全带 `tenant_id`，读侧一律 `tenant_scope(tid)`，跨租户把请求录进别人的录制直接 403（不是"静默不录"——那会让攻击者以为成功）。

---

## 3. 收口期修掉的 12 处真缺陷

按发现顺序，**括号里是抓住它的判据**——没有判据兜底的修复，本批一律不认。

| # | 现象 | 根因 | 修法 | 判据 |
| --- | --- | --- | --- | --- |
| 1 | 页面菜单根本没建；`tool:recording:list/query/add` 三个权限无法授予 | 菜单号 4000-4002 与 `m20261003_000001_audit_change`（变更留痕）撞号，`INSERT OR IGNORE` 静默跳过 | 换 **4200-4207** 段（全仓扫描确认空闲），段位理由写进迁移头 | `menu_perm_contract` |
| 2 | 表与菜单只存在于迁移侧，兜底侧一片空白 | 新模块没有任何 `ensure_*` 兜底 | 登记 `MIGRATION_ONLY_TABLES`（3 表）+ `seed_diff_whitelisted`（4200-4207），理由写明"整模块迁移管理，只补菜单会造出假入口" | `schema_equivalence_lock` |
| 3 | common 角色的裸授权从 47 顶到 49 | 直接插 `VALUES (2, id)` | 改走 `governance::common_role_grant_select_body`（策略落在数据层） | `fallback_grants_never_use_bare_common_role_values` 棘轮 |
| 4 | `X-API-KEY` 被判成"非敏感字段"，值原样入库 | 归一化后 `xapikey` ≠ 登记名 `apikey` | 剥一个 `x` 前缀后**完全相等**再判（刻意不用 `contains`：那会把 `tokenCount` 一起折叠） | `field_name_matching_ignores_case_and_separators` |
| 5 | 导出的 `.http` 在 JetBrains / VS Code REST Client 里变量不替换 | 写成 `{@base}`（私有/无效语法），正确是定义侧 `@base =`、引用侧 `{{base}}` | 改 `{{base}}` / `{{token}}` 并补 `@token` 占位行 | `http_script_uses_variables_and_base` |
| 6 | 预检把"必失败"报成"正常" | 预览把抽取规则的点路径当值塞进 vars | 预检不推进变量 | `preview_renders_and_flags_missing_vars_without_network` |
| 7 | 列表页永远"共 0 条 · 暂无数据"，新建后也找不到 | 漏调 `getList()`（`useCrudTable` 只提供，不自动加载） | setup 末尾显式 `getList()` | e2e **F158 ⑭** |
| 8 | 回放对话框 Esc/遮罩/× 静默丢输入；回放请求失败会逸出到全局 ErrorBoundary | 无 `:before-close`；`try/finally` 无 `catch` | 接 `useDialogDirtyGuard`（三通道汇一处）+ `catch` 收尾 | `dialogCloseSemantics` / `asyncApiRejection` / `unhandledPromise` |
| 9 | 375 宽度下首屏被筛选表单占满 | 列表页有筛选控制点但没接 `useMobileFilter` | 接线（模板无需改，共享同一 `showSearch`） | `useMobileFilter.binding` |
| 10 | i18n 键全部落到裸键（界面显示 `recording.detail` 这类文本） | 命名空间错：`tool.*` 实际是**扁平**的 `tool.ts`；`common.action` / `msg.success.default` 不存在；菜单 i18n_key 必须是 `menu.*` | 批量改 `recording.*` / `common.column.operation` / `common.success`；`menu.opRecording` 落 system.ts | `i18n-keys` |
| 11 | 提交树类型检查红：`exportScript` 声明 `Promise<boolean>`，实现直接 `return download(...)` 得到 `void` | 写代码时看的是**工作区**的 `request.ts`（并行批次正把 `download()` 升级成 `Promise<boolean>`），而该改动不在本批提交里 ⇒ 提交树上的契约仍是 `void` | 按**形态取值**：`(await download(...)) as unknown as boolean \| undefined`，`outcome !== false` 即视为已交给通道。两种契约都编译得过、也都不说谎（失败分类始终由 `download()` 内部完成） | 提交树 `vue-tsc`（下见 §4） |
| 12 | `cargo doc -D warnings` 红：`public documentation for preview_steps links to private item render_url` | 公有项的文档注释用 `[`render_url`]` 链到**模块私有**函数 | 改成代码 Span（不带链接），并注明"公有文档链私有项会让 docgate 直接失败" | `docgate`（`--only doc`） |

另有三处**形状锁连带**（加成员必然要过的门）：`ENTRY_COUNT 15→16`、接线反查 `20→21 文件`、出站构造点登记 `src/service/op_recording_replay.rs::execute_steps`。这三处不是缺陷，而是"新增一条重活/出站面时，锁逼着作者重新数一遍"的设计在起作用。

---

## 4. 凭证（本批在最终字节上的读数）

| 面 | 读数 | 证据 |
| --- | --- | --- |
| 后端 libtest（本批口径） | **2051 passed / 0 failed / 1 ignored**（219.66s，`--skip common::session_owner`） | `/tmp/b147_lib_skip.log` |
| 后端 libtest（含并行窗口） | 2058 passed / 1 failed / 1 ignored（208.26s） | `/tmp/b147_lib_all2.log`；唯一红＝`common::session_owner::tests::the_shape_lock_is_falsifiable`（并行窗口未跟踪文件，见 §5.1） |
| 本批新增用例 | **25 条** = `service::op_recording_replay` 16 + `repository::op_recording` 7 + `middleware::op_recording` 2 | `cargo test --lib -- --list` |
| 受影响面单点 | `cargo test --lib -- op_recording resource_gate outbound_metrics schema_equivalence menu_perm_contract` → **61 passed / 0 failed** | `/tmp/b147_locks1.log` |
| clippy / fmt / build | 全 **EXIT=0**（`--all-targets -D warnings`） | `/tmp/b147_clippy3.log`、`/tmp/b147_build5.log` |
| 前端单测 | **240 文件 / 2244 例** EXIT=0（60.38s） | `/tmp/b147_vitest3.log` |
| `vue-tsc` / `eslint` | 0 error / EXIT=0 | `/tmp/b147_tsc6.log`、`/tmp/b147_eslint.log` |
| e2e 新增 F158 | **15 断言 / 15 通过 / 0 失败**（11.3s；`--feature=158`） | `/tmp/b147_e2e158f.log` |
| 数据面自清理 | 三张表 0 行、`sys_dict_type` 无 `e2e_b147%` 残留 | 直接查库 |
| 文档面 | `mdtable` / `heading` / `docnum` / `nclaim` + 两把自检 = **PASS 7 / FAIL 0**；`--only doc` 三把（docgate / docnumsynth / docnum）修完缺陷 12 后 **PASS 3 / FAIL 0** | `/tmp/b147_docgates2.log`、`target/b147patch/doc.log` |
| 悬挂提交 | 三仓不可达提交 **0 枚新增**；本批提交 `stepby-vue` `a2f8ccd` 时 lint-staged 留下一枚 stash 备份 `bb578a9`（树级定性：对工作区仅 3 文件 prettier 重排、无内容增删）⇒ 并入 `refs/archive/lint-staged-backups`（tip `4df575a`），`archived` 84 → **85 枚**、`dispositions` 85 → **86 条** | `/tmp/b147_dangling.log`、`docs/optimization/dangling-audit-baseline.json` |
| **提交树自证（后端）** | `HEAD + 索引` 单独检出后 `cargo check -j 4 --all-targets` **EXIT=0**（2m39s） | `target/b147patch/check2.log` |
| **提交树自证（前端）** | 同一手法检出后 `vue-tsc --noEmit`：**首跑 EXIT=2**（缺陷 11），修后 **EXIT=0**（15s） | `node_modules/.cache/b147patch/tsc.log` / `tsc2.log` |

最后两行是本批新增的**验证手法**，也是缺陷 11 的发现通道：工作区同时含两个会话的改动时，"工作区能编译"证明不了"这个提交能编译"。做法是 `git worktree add --detach HEAD` 到仓外目录 → `git apply` 索引补丁（`git diff --cached --binary`）→ 在**只含本批改动**的树上跑全目标检查。后端那次被 `build.rs` 的 `frontend-dist/` 前置拦下（worktree 里没有这个 gitignore 产物），用目录联接补上后通过——**这不是绕过判据，是补全构建前置**。

F158 的 15 条断言里，**第 ⑦ 条是这条链路的"存在性证明"**：回放跑完后草稿箱里净 0 步——第 1 步追加、第 2 步按第 1 步抽取出的 `stepId` 删除，两步互相抵消。写死路径也能"跑通"，但只有变量链成立时才会出现"跑完什么都没留下"这个可观测结果。

---

## 5. 影响面与未做项

### 5.1 与并行窗口的边界（诚实记一笔）

收口期同一工作树里有另一个会话在改「旧会话租户归属回查」（新增未跟踪文件 `src/common/session_owner.rs` + 三处站点）。这造成两件事，本批只记录、不越界修改：

1. `cargo build` 的 4 条 `dead_code` 告警来自该未跟踪模块（`--all-targets` 下被测试用到，故 clippy 不报）；不属本批改动面；
2. `build-freshness` 判据三次把本批 e2e 拦下（"后端产物陈旧：`src/common/session_owner.rs` 比 exe 新"）——这是判据**该有的行为**：端口上跑的 exe 确实不含那些改动。处理方式是等源码静默 ≥60s 后重建重启再跑，而不是绕过判据。

提交时**只暂存本批文件**，该模块与其 4 处站点改动留给对应会话。

收口末期工作树里还能看到**另一组**并行改动（`[rate_limit].mode` 新增 `auto` 档、`upload_config` 服务与页面、`deploy/helm` 的 values + 审计脚本、以及 `i18n` 里 `lockedListUnknown` / `selfExport*` 等键）。它们同样不属本批，提交时一律留在工作区。这带来两处必须处理的**混合文件**：

- `stepby-axum/src/initialize/tests.rs`：本批改 `MIGRATION_ONLY_TABLES` 与 `seed_diff_whitelisted`，并行批次改 `rate_limit_guard_tests`（`mode()` → `mode(bool)`）。整文件暂存会让这个提交的测试引用未提交的 `settings.rs` ⇒ **按 hunk 拆**（`git apply --cached --recount` 只落本批两个 hunk），并回查索引 blob 里 `rate_limit.mode` 全是**无参**形态、`auto_mode_on_multi_replica` 计数为 0。
- `stepby-vue/src/i18n/locales/{zh-CN,en-US}/system.ts`：本批只加 `menu.opRecording` 一行，其余键属并行批次 ⇒ 同样按 hunk 拆，索引 blob 里只多这一行。

### 5.2 本批没做（明确挂账，不装作做了）

- **全量浏览器三套件（main / deep / a11y）与 85 把电池整跑**：按用户口径排在 **b150**；本批只跑 F158 与受影响面。
- **deep-e2e 新模块**：录制链路的浏览器面目前只由 main F158 覆盖（列表/行内按钮/回放对话框入口）；绘图式深链、移动端 375 宽布局、a11y 可访问名三面尚未进 deep/a11y 判据，排 b150。
- **录制步骤的行内编辑**：当前可在详情抽屉里删除单步 / 清空，但"改某一步的期望状态码"要走 API；界面侧留待下一批（需要先定"改步骤是否重排 seq"的语义）。
- **回放并发上限的可观测性**：`stepby_resource_gate_*{entry="tool:recording-replay"}` 已随 `HeavyEntry::ALL` 自动出现在 `/metrics`，但没有面板/告警阈值，属 b150 的观测面收口。
