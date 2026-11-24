# 质量批次 b320（2026-11-25，第 91 轮·变化面轮）

起点：根仓 `ad415e5` / axum `77673f3` / vue `6420c7b`（b319 终态）。接手上一会话未提交的在途工作并完成深审修复。
本轮主题：**PAT 越权收口（写侧 + 读侧同族）+ 录制命令链路可靠性/UX 补强 + 回放闸语义真实化**。

## 1 起点（在途工作盘点）

上一会话 b319 提交后留下双端未提交改动（无台账、无验证记录）。取证结论：主题是 b320 的 PAT 越权修复雏形 + 命令链路 UX 补强，**已完成编码但未验证、未收尾**：

- axum（6 文件）：execute 移出仅登录白名单进 PERM_ROUTE_TABLE（`tool:recording:replay`，PAT scope 交集口径）；删 handler 内 `may_replay`；`names_by_ids` tenant_scope Option 化（平台态不过滤）；icon ≤64 / maxSteps / timeoutSecs 越界 400（拒绝而非静默 clamp）；resource_gate 反查表 22 文件。
- vue（6 文件 + 2 未跟踪）：`useCommandRun` 组合式函数（执行 + 有界轮询终态兜底，菜单/工作台共用）；右键菜单触屏长按兜底 + roving tabindex；Manager 图标选择器 + 变量 JSON 非法阻断提交；i18n 段扩充。

## 2 本轮修复项（先分析更优做法，再执行）

### 2.1 在途工作验证中发现的问题

| # | 问题 | 判定 | 修复 |
|---|---|---|---|
| V1 | `useCommandRun.test.ts` 2 例红：`await Promise.resolve()` 手数微任务不足即断言 `onStarted`；`vi.clearAllMocks()` 不清 `mockResolvedValueOnce` 队列，失败用例残留的 `success` 响应泄入下例污染终态 | 测试写法缺陷（生产代码无缺陷） | `mockReset()` 按实现级重置 + 确定性 `flushStartupMicrotasks`（10 轮纯微任务冲洗，不触碰 fake timers）+ `runAllTimersAsync` 替代手数；补 2 用例（连续 3 次轮询失败→error、invalidate 迟到拦截） |
| V2 | clippy 3 枚 `QueryTrait::build` 多余 `&mut`（b318 形状锁测试遗留，lib test 目标） | 警告 | 三处去 `&mut` |

### 2.2 同类横向检索扩出的修复（铁律强制）

PAT 修复的在途判据「仅登录路径 + handler 内查用户权限串 ⇒ PAT 借属主 `*:*:*` 绕过 scope」做了四维度检索，**读侧命中两处同族缺陷，全部连带修复**：

| # | 位置 | 缺陷 | 修复 |
|---|---|---|---|
| H1 | `common_search_handler` global-search | `has_perm = 超管 \|\| 精确命中`，超管属主的空/窄 scope PAT 可检索全部 10 个域 | 收敛到新单一事实源 `permission::effective_perm_allows(pat_scopes, permissions, perm)`（PAT = 用户权限命中 **且** scope 覆盖，不享超管短路）；middleware §6 最终闸改调同一函数，两侧口径结构上不可能漂移 |
| H2 | `flow_handler::is_flow_manager`（task_detail 管理视图放宽） | 同上：超管属主 PAT 无 flow scope 也能读他属主任务详情 | 同 H1；签名改收 `&Operator` |
| H3 | 新辅助 `Operator::pat_scopes()` | handler 层此前无法取 scope | 加访问器 + 注释钉死"禁止只用用户权限串判定" |

### 2.3 深审双路（Explore×2 very-thorough）坐实并修复

**后端（6 项，修复 5、评估不立项 1）**：

| # | 问题 | 处置 |
|---|---|---|
| B1 | **删录制不清理 `sys_recording_command` 子行** → 死配置（必 404 的命令留在菜单/工作台） | **修复**：`purge_children_conn` 级联清理命令（不限属主——录制删除无恢复路径，任何用户的命令都成死配置），并入 b284 同一事务（注释三条 DELETE → 四条）；仓库测试 `purge_children_cascades_recording_commands_of_given_ids_only`（含"他录制命令幸存"反例） |
| B2 | **回放闸语义不真实**：取闸在两个 handler、随 HTTP 响应释放，注释声称的"整机最多几个在跑"从不成立——回放的真实成本是执行期连续出站写 | **修复**：取闸点移入 `replay_service::start`（dry_run 预检之后），许可随 spawn 闭包**持至执行结束**；`AppError→ServiceError` 逐字段迁移保 429 契约；反查表 2 行收敛为 1 行（service 单点接线，21 文件/28 点），AGENTS.md 数字同步，`doc_num_guard.py` 实测一致 |
| B3 | options_json 无长度上限（TEXT 列无 DDL 防线，认证用户可写任意大 JSON 行） | **修复**：总长 ≤4096、变量 ≤20 条、键 ≤64、值 ≤2048，超限 400；集成测试三连断言（超长拒/超量拒/20 条合法通过的正向对照） |
| B4 | b129「读-判断-写」窗口：create/update 的 `ensure_recording_visible` 与 INSERT 之间无事务 | **评估不立项**：b129 三判据须同时成立，②"用户无法自行修复或对外可见的重复副作用"不成立（死配置用户可自删、无重复副作用、无不可逆）；且 B1 级联已把窗口从"永久死配置"缩到"竞态秒级孤儿"。记档不再扩 |
| B5 | 注销（user_erasure）不清理命令行 | **评估不立项**：erasure 是"匿名化保留内容"范式（b102/b204），sys_op_recording 本体同样保留；命令与本体同处置才是一致语义。记 P3 备注，翻案需先定"录制内容在注销后的保留策略" |
| B6 | clippy `QueryTrait::build` 警告 | 同 V2 |

**前端（8 项，修复 7、有意不修 1）**：

| # | 问题 | 处置 |
|---|---|---|
| F1 | **重复点击重复执行**：execute 进行中再点（同组件双击 / 跨组件菜单+工作台）→ 重复回放（sys_task/run 各多一行） | **修复**：`useCommandRun` 模块级 `runningCommandIds`（reactive Set）在途互斥，`duplicate: true` 与启动失败分开提示；跨实例共享（菜单和工作台是两个独立实例，实例级 Set 挡不住）；测试钉住"执行中再点→duplicate 且不重复发 execute、终态后解除" |
| F2 | **跨命令互踩伪造 error**：单 guard 实例下点 A 再点 B，A 的票据被 B 作废 → A 弹"进度暂不可查"假错误 | **修复**：互斥集合按 commandId 生效 + 轮询容错保留；同一命令在途期再次点击不再发起新 execute（F1），不同命令的 guard 互踩只影响"被顶掉的轮询结论"（信息性提示，可接受） |
| F3 | Manager 表单校验合并提示（缺名缺绑定只显示"名称"） | **修复**：拆两条独立提示 |
| F4 | 编辑绑定录制已被删的命令：下拉只剩裸 recordingId 无法辨认 | **修复**：补禁用空态选项（emptyBinding 文案） |
| F5 | 轮询预算 90s ≪ 后端执行预算 600s：任务还在跑、轮询先放弃 → 误报"仍在运行" + 互斥提前解除（重复点击撞 409） | **修复**：2s × 350 = 700s ≥ 600s 预算 + 余量；测试 runAllTimersAsync 与间隔解耦，无需改 |
| F6 | 轮询端点按 `tool:recording:query` 鉴权，仅有 replay 权限的用户每次轮询 403，3 次重试注定全败 | **修复**：403 快速退出（axios `response.status` 判定），不空转 3 次；进度仍可经 WS 浮层 |
| F7 | 终态映射宽 else（后端新增状态串会误报"失败"） | **修复**：显式映射 success/failed，其余 → error（宁可"进度暂不可查"不误报成败）；测试钉住未知串 |
| F8 | ① roles 分隔符硬编码 `、`（英文界面中文标点）；② 工作台任务卡无在途态 | **修复**：① `roleSeparator` i18n 键双语言；② `isRunning` 响应式暴露 → 卡片转圈 + `aria-busy` + 视觉禁点（点击仍被 F1 互斥兜底） |

**有意不修**：WS 浮层与轮询终态提示在 success 时的"双通道重复提示"（浮层进度 + doneSuccess 消息）——浮层是进行时反馈、消息是结论，语义不重叠；全量去重需引入跨组件 hasTerminal 状态，收益不抵复杂度。记档，后续若用户反馈再立项。

## 3 同类横向检索（四维度，逐点判定）

检索键：`may_replay` / PAT scope 判定 / `effective_perm_allows` / `names_by_ids` / `purge_children` / `runningCommandIds` / options 校验。

- **① 同一判据（PAT scope 交集 / 超管短路）**：生产码 `"*:*:*"` 判定副本全仓 grep = middleware §5（保留为短路优化，最终闸已统一走 `effective_perm_allows`）、`common_search`（已修 H1）、`flow_handler`（已修 H2）、`sys_menu_service`（getInfo 权限串生成，非授权闸）、`sys_pat_service::scope_options`（UI 帮助函数，非闸）⇒ **授权闸副本全部收口**。
- **② 同一入口（回放启动 / 命令执行）**：`replay_service::start` 调用点 = 直接回放 handler + 命令 execute，两入口现共用同一闸位/同一释放时机（B2）；`start_is_the_only_entry_into_the_replay_guard`（写闸）不变。
- **③ 同一渲染分支（命令执行反馈）**：消费方仅菜单 + 工作台两处，均改走 `useCommandRun` 单一实现（F1/F2/F5/F6/F7 全部落单一实现）；`store.execute` 无第三个调用点（grep 实测）。
- **④ 共享工具的全部调用方**：`effective_perm_allows`（新增，3 调用点：middleware §6 + 两 handler）；`names_by_ids`（1 调用点，b320 在途已同步）；`purge_children_conn`（2 调用点：`purge_children` 包装 + `delete` 事务，级联扩员对两者同生效）；`Operator::pat_scopes`（2 调用点）；`runningCommandIds`（模块级，2 实例共享）。

结论：无"同缺陷未修"点。

## 4 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 后端录制/回放/命令 | `cargo test --lib recording` | **55 passed**（b322 全量轮实测回填：options 限额用例补齐后为 **56 passed**） |
| permission 中间件（含 effective_perm_allows 5 项新单测） | `cargo test --lib middleware::permission` | **55 passed** |
| flow 集成（含 task_detail PAT 收口新用例） | `cargo test --lib integration_tests::flow` | **54 passed** |
| flow_task_tenant（含 PAT 管理视图新用例 + JWT 正向对照） | `cargo test --lib integration_tests::flow_task_tenant` | **6 passed** |
| common_search（含 PAT 域收敛新用例 + JWT 对照 + 半开对照） | `cargo test --lib integration_tests::common_search` | **4 passed** |
| resource_gate（反查表 21 文件等式 + 全部形状锁） | `cargo test --lib resource_gate` | **14 passed** |
| i18n 键一致性门禁 | `cargo test --lib integration_tests::i18n_keys` | **3 passed** |
| 后端 fmt / clippy | `cargo fmt --all` / `cargo clippy --lib --all-targets` | 0 warning 0 error |
| 文档数字守卫 | `python scripts/doc_num_guard.py` | 21 文件/28 点/17 入口 一致 |
| 门禁子集 | `run-gates.py --only`（tsexport/sensit/migtest/dialect/rusthyg/cfgparity/tenant + synth） | 全 PASS |
| 前端命令链路三件套 | `vitest run`（useCommandRun 7 + store 7 + scope 6） | **20 passed** |
| vue-tsc / eslint（全部变更文件） | `npx vue-tsc --noEmit` / `npx eslint` | RC=0 |
| e2e（真实服务，改动后重建二进制） | `node tests/e2e/recording-command.mjs`（后端 8080） | **13/13 PASS**（execute 真启动 runId=69/taskId=69） |

## 5 悬挂与提交

- 提交终态：vue `01bad09`（10 文件，含 useCommandRun 新增）· axum `99bd557`（15 文件）· 根仓本提交（台账/CHANGELOG/AGENTS 接线数字/悬挂基线/gitlink）。
- 悬挂：vue `01bad09` 提交时 lint-staged 留 WIP `652f12f`（prettier 前形态），
  `git diff 652f12f 01bad09` 仅 4 文件且全为 prettier 换行重排（语义逐字符相同），格式化后版本已随提交落地。
  以旧归档 tip `7e8e06e` 与本枚为父生成双父包装 `55b3ebc`（tree=HEAD^{tree}=`53b6b58`），
  `refs/archive/lint-staged-backups` 前移，dispositions 以完整 40 位 sha `652f12f5a4ce5c0faff98cf2f00223b6af119440` 登记证据，`--update-baseline` 刷新。
  复审合计 23 枚全在基线、归档引用覆盖 204 枚、零新增。
- 提交顺序：vue → axum → root（台账/CHANGELOG/AGENTS/悬挂基线/gitlink）。
