# 质量批次 b319（2026-11-25，第 90 轮·变化面轮）

起点：根仓 `03ec818` / axum `cf0c73c` / vue `c2dde85`（b318 终态）。三仓干净。
第 90 轮按约定只测变化面。本轮主题：**补齐「录制 → 快捷命令配置 → 跨界面右键调用 → 工作台配置执行」链路中原本缺失的三环**。

## 1 立项依据（深审取证）

四路只读深审（Explore×2 very-thorough：链路代码图 + 门禁/模板图 + 前端复用图）坐实：
主链 `采集(X-Record-Into 头 + 中间件) → sys_op_recording_step 落库 → 回放启动 → sys_task 进度行 + run 行 → 后台逐步执行 → WS taskProgress 浮层 → 任务页「查看录制」跨链回跳` **已完整**；
但用户点名的三环在**生产代码中完全不存在**：
- 右键命令配置：全仓右键只有 TagsView 标签页 / 侧边栏收藏 / CommandPalette 三处，均与录制无关；无任何命令配置表/store。
- 跨界面右键调用已录制任务：`replayRecording()` 唯一调用点是录制页 `index.vue`。
- 工作台任务配置执行：工作台 7 个快捷入口全为硬编码路由，无任务配置/执行入口。

结论：这是**链路断点**，不是"优化点"——不补齐则"每个业务流程都能跑通"不成立。

## 2 方案（先分析更好的做法，再执行）

| 候选做法 | 评估 | 处置 |
|---|---|---|
| 复用 `sys_user_pref.extra` 存命令 JSON | 无独立 CRUD/租户语义弱、按用户隔离但查询需整包读写 | 否决 |
| 纯前端 localStorage | 跨设备不同步、无服务端权限校验、配置命令可绕过回放权限 | 否决 |
| **新建 `sys_recording_command` 服务端表 + 委托现有 replay** | 个人数据 tenant+owner 双隔离；执行委托 replay service（复用可见性校验+任务进度+资源闸），handler 重新校验 `tool:recording:replay` | **采纳** |

关键安全决策：**配置命令不授予回放权**——execute 端点虽为个人数据路径（仅登录），但 handler 内按当前登录用户重新判定 `tool:recording:replay`（超管 `*:*:*` 短路），与直接回放 PERM_ROUTE_TABLE 同一键、同一口径。命令引用的录制在配置时与执行时双重校验租户可见。

进度展示复用现成链路：execute → replay.start → `broadcast_to_user(taskProgress)` → 全局唯一 `<TaskProgress/>` 浮层自动显示，无需重构浮层内部。

## 3 落地项

### 3.1 后端（`stepby-axum`）

- 新表 `sys_recording_command`（migration `m20261125_000001_recording_command.rs`）：
  command_id(自增 PK)/tenant_id/owner_id/name/icon/recording_id/placement/scope/options_json/enabled/sort/create_time/update_time，
  双索引 (tenant_id,owner_id)/(recording_id)。三方言自增主键按 SQLite INTEGER AUTOINCREMENT / PG BIGSERIAL / MySQL AUTO_INCREMENT 分支（与 op_recording 同款）。
- entity `sys_recording_command.rs`（TS 导出 + cmap ToSchema）、repository `recording_command.rs`（所有查询强制 tenant+owner 谓词）、
  service `recording_command_service.rs`（CRUD 校验 + 选项解析/夹取 + 录制可见性）、handler `recording_command_handler.rs`（CRUD + execute + may_replay 纯函数）、router `recording_command_router.rs`。
- execute 委托 `op_recording_replay_service::start`，复用 `self_base_url`（由私有改 pub(crate) 单一事实源）与 `resource_gate::RecordingReplay` 同一把闸。
- 5 条命令路由登记 `is_login_only_path` 白名单 + 专门测试（W-15 参数名逐字一致）。

### 3.2 前端（`stepby-vue`）

- API `api/tool/recordingCommand.ts`（CRUD + execute + `parseCommandOptions` 容错解析）。
- store `store/modules/recordingCommand.ts`（命令缓存/scope 过滤/执行/会话判活；登出由 user store 调 clearLocal）。
- 纯函数 `utils/recordingCommandScope.ts`（`*` / 逗号分隔路由前缀，段边界防 `/tool` 误命中 `/toolbox`）。
- 全局右键菜单 `components/RecordingCommandMenu/index.vue`（白名单 `data-recording-command-zone` 激活，
  role=menu/menuitem/tabindex/Enter、打开聚焦、Esc/外部点击/滚动关闭、焦点归还、视口边界防溢出）挂 layout。
- 配置管理 `components/RecordingCommandManager/index.vue`（绑定录制/放置位置/作用域/回放选项，增删改编），
  录制页与工作台共用同一组件/同一 store。
- 工作台新增「我的任务」卡片区（命令点击即执行）+ 录制页表格声明命令右键区 + 工具栏「快捷任务」入口。
- i18n zh-CN/en-US 同步加 `recordingCommand.*` 段（i18n-keys 门禁双向一致）。

### 3.3 测试脚本

- 后端 10 项（`integration_tests/recording_command.rs` 6 项 + handler 3 项 may_replay + permission 1 项路由登记），
  含**链路闭环取证**：启用命令 execute 返回 runId/taskId 且落 sys_task(replay) + sys_op_recording_run 两行；
  归属隔离（他用户查/改/删均失败）；指向不存在录制被拒；停用命令执行被拒。
- 前端 scope 纯函数 6 项 + store 8 项（含会话判活迟到结论拦截）。
- e2e 脚本 `tests/e2e/recording-command.mjs`（纯 API：建录制→建命令→回读→改→守卫→删→归属隔离）。

## 4 同类横向检索（四维度，逐点判定）

- **① 同一判据（回放权限键 `tool:recording:replay`）**：直接回放走 PERM_ROUTE_TABLE（middleware 层），
  命令 execute 走 handler 内 `may_replay`（同一键、超管同一短路口径）；前端两处 `v-hasPermi` 同键。判定：**同判据、口径一致**（已对齐）。
- **② 同一入口（启动回放的 service 调用点）**：共 2 个用户可触发入口——`op_recording_handler::replay` 与
  `recording_command_handler::execute`，均委托同一 `replay.start`；其余调用点
  `runs_of`/`run_detail`/`replay_ref_by_task`/内部 `reclaim_stale` 均为只读或内部回收，**不同类**。
- **③ 同一渲染分支（命令执行后进度显示）**：唯一的 taskProgress 消费者是全局 `<TaskProgress/>`；
  直接回放与命令执行都经 WS 同一事件，无第二套浮层。判定：**无副本**。
- **④ 共享工具的全部调用方**：`self_base_url` 由 1 处调用增至 2 处，改 pub(crate) 后两处共用同一实现；
  `resource_gate::RecordingReplay` 两入口共用同一把闸；`may_replay` 与 middleware 判定口径以测试双向钉住。

结论：无"同缺陷未修"点；两项共享工具改动均完成全部调用方验证。

## 5 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 后端命令链路单测/集成 | `cargo test --lib recording_command` | **10 passed** |
| 前端 scope + store + i18n + a11y + user | `vitest run`（5 文件） | **46 passed** |
| vue-tsc / eslint / prettier | `npx vue-tsc --noEmit` / `npx eslint`（变更文件） | PASS、0 error |
| TS 类型导出 | `cargo run --bin export_ts` | 87 类型，含 SysRecordingCommand.ts |
| 后端 fmt / clippy / check | `cargo fmt --all` / `cargo clippy --lib` / `cargo check --workspace` | 无错误、无警告 |
| 门禁子集 | `run-gates.py`（migtest/tsexport/sensit/tenant/dialect/tzaudit/rusthyg/iflet/cfgparitygate） | **12/12 PASS** |
| e2e（真实服务） | `node tests/e2e/recording-command.mjs`（后端 8080） | **11/11 PASS** |
| execute 真回放（curl 实测） | 建命令 → execute → `{"runId":67,"taskId":67,"total":1}` | 启动成功、任务/运行行同号落库 |

## 6 悬挂与提交

- 提交终态：vue `6420c7b`（15 文件）· axum `77673f3`（20 文件）· 根仓 `a68a9c4`（台账/CHANGELOG/tenant 基线/悬挂基线/gitlink）· backfill `见下`。
- 悬挂：vue `6420c7b` 提交时 lint-staged 留 WIP `4e2f722`（prettier 前形态），
  `git diff 4e2f722 6420c7b` 仅 7 文件且全为格式化差异（语义逐字符相同），格式化后版本已随提交落地。
  以旧归档 tip `7b4ed25` 与本枚为父生成双父包装 `7e8e06e`（tree=HEAD^{tree}=`313cf61`），
  `refs/archive/lint-staged-backups` 前移，dispositions 以完整 40 位 sha 登记证据，`--update-baseline` 刷新。
  复审合计 23 枚全在基线、零新增。
- 提交顺序：vue → axum → root（脚本/门禁/台账/CHANGELOG/基线/gitlink）→ backfill。
