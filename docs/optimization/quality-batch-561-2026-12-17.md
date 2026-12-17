# 质量批次 b561 — 录制编辑状态回退与可选字段清空、快捷命令部分更新缺省清零、报表编辑覆盖创建人

- 日期：2026-12-17
- 起点：根 `1fb3e4e079be22139b66794c0611b456a69649a1` / 后端 `34f1998e3dd0609307893ef2cca2912e3e7d91b8` / 前端 `51ae706812a4e12161273b0b56ef3d49c54e6550`（三仓 clean，b560 终态）
- 性质：P1 数据完整性（编辑把归档录制静默恢复为 ready、清空回放参数/说明）+ P2 审计元信息漂移（报表定义编辑覆盖创建人）

## 1. 扫描取证

本轮对全部服务层编辑/写入入口、软删过滤、审计字段写入、共享新增/编辑 DTO 的缺省语义及前端编辑载荷做复核：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/service/op_recording.rs::update` | `dto.status.as_deref().unwrap_or("ready")`：未传 `status` 时把现有状态直接写成 `ready`，已归档录制只要改名就静默恢复；`description` 直接覆盖且空值归 `None`，未传时清空原说明。 | 确认真实缺陷（P1 正确性/数据丢失，与 b556、b559、b560 编辑部分更新同族） |
| `stepby-axum/src/service/recording_command_service.rs::CommandWriteDto` 与 `update` | `CommandWriteDto` 注释“新增与编辑共用”，`icon`/`options_json` 为 `Option`、`placement`/`scope`/`enabled`/`sort` 带新增默认值；编辑分支直接按 DTO 全量写入，未传字段会清空图标/回放参数、停用命令重新启用、放置位置/作用域/排序回落默认。集成用例 `test_recording_command_crud_chain` 的编辑载荷本身省略 `icon`/`optionsJson`/`sort`，旧实现每次都清掉刚配置的回放选项。 | 确认真实缺陷（P1 功能配置丢失/停用状态回退） |
| `stepby-axum/src/service/sys_report_service.rs::edit_report` | 编辑 ActiveModel 时执行 `am.create_by = Set(Some(operator.to_string()))`，每次改报表定义都把创建人覆盖为当前操作人；管理端列表展示 `createBy` 列，创建人信息随编辑漂移。 | 确认真实缺陷（P2 审计元信息/展示一致性） |
| 全后端创建元信息写入 | 检索 `create_by`/`create_time` 的 `Set` 写入：其余命中均在新增路径（部门、菜单、角色、用户等）；只有 `edit_report` 在编辑路径覆盖 `create_by`。 | 横向确认仅该处漏网，已一并修复 |
| 全后端编辑状态/可选字段 | 复核 `dto.status` 与 `unwrap_or_else` 写入点：`data_rule_service`、`report_dataset_service`、`sys_dict_service`、`sys_msg_service`、`sys_notice_service`、`sys_post_service`、`sys_job_service`、`sys_web_hook_service`、`sys_role_service`、`sys_oauth_service` 均已保留未传字段；`flow_definition_service` 与 `report_dataset_service` 的 SQL/图字段属整行替换语义。 | 确认除本轮三处外无同类遗漏 |
| 前端录制与快捷命令页面 | `views/tool/recording/index.vue` 经 `useCrudTable` 提交整行表单（含 `status`/`description`）；`components/RecordingCommandManager` 提交含全部可选字段；前端只读扫描未发现需同步改动的展示或校验契约。 | 后端修复即可兼容现有前端载荷，本轮前端零改动 |

## 2. 缺陷取证

- 录制编辑：先建录制并显式置 `status="archived"`、`description="原始说明"`；调用编辑接口只传 `recordingId` 与 `name`（不传 `status`/`description`），旧实现把状态写回 `ready` 且说明变为 `NULL`。归档录制重新出现在可绑定/可回放状态，属于一次文本修改引发的状态越权回退。
- 快捷命令编辑：创建时配置 `placement=context`、`scope=/system`、`enabled=false`、`sort=3`、`icon=star`、`optionsJson={"stopOnError":false,"maxSteps":20}`；只改名称的 PUT 省略这些可选字段，旧实现把命令重新启用、`options_json`/`icon` 清空、`placement` 回落 `both`、`scope` 回落 `*`、`sort` 归零。现有集成测试的编辑请求正是省略 `icon`/`optionsJson`/`sort` 的形状，证明调用方预期部分更新。
- 报表定义编辑：以 `alice` 新建报表，`bob` 调用编辑；旧实现返回与落库的 `create_by` 都变成 `bob`，原创建人丢失。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只改调用方/前端始终回传全字段 | 前端或测试载荷补齐所有字段，后端保持全量覆盖 | 不采用：API 可选字段契约与共享 DTO 注释仍会误导调用方，任意省略可选字段的客户端/脚本仍会静默丢配置 |
| B. 为编辑另建独立 DTO | 新增/编辑拆分两套结构，编辑 DTO 全部 `Option` | 不采用：路由与 OpenAPI 结构翻倍，前后端共用写入契约被破坏，且 `recording_command` 的字段集合与新增完全一致，仅缺省语义不同 |
| C. 编辑统一部分更新，新增保持默认；显式空串可清空（采用） | `op_recording::update` 未传 `status`/`description` 保留现值，显式空白说明清空；`CommandWriteDto` 全部可选字段改 `Option`，新增取默认、编辑保留现值，显式空串清空 `icon`/`optionsJson`；`edit_report` 删除 `create_by` 写入 | **采用**：新增请求形状与默认值不变，编辑对省略字段零副作用，显式传值仍生效，最小改动覆盖所有旧调用方 |
| D. 编辑前把 DTO 缺省字段回填为现有值再整行写入 | 保留现有 DTO 类型，服务内逐字段以 `None` 判据合并 | 不采用：`placement`/`scope`/`enabled`/`sort` 非 `Option` 无法区分“未传”与“显式传默认值”，只能覆盖无法保留；必须将字段升级为 `Option` |

## 4. 落地

### F1 后端主项：录制编辑部分更新（`src/service/op_recording.rs`）

- `RecordingUpdateDto` 注释明确 `description`/`status` 缺省保留现值、显式空串说明清空。
- `update`：
  - 事务外先校验 `status` 仅允许 `draft`/`ready`/`archived`（若传入），不再以 `"ready"` 作为缺省回落；
  - 事务内重读 `before` 并按 `tenant_scope` 过滤，找不到时显式回滚并返回 404，避免越权请求读取他租行后再 0 行更新；
  - `status = requested_status.unwrap_or_else(|| before.status.clone())`；`description` 为 `None` 时保留 `before.description`，为 `Some` 时 trim 后空白写 `NULL`、非空写新值；
  - `affected == 0` 时显式回滚并 404；审计继续使用同事务 `before` 与重读 `after`。
- 新增 `update_preserves_omitted_status_and_description`：真迁移库验证未传 `status`/`description` 保留归档状态与说明、显式空白说明清空、显式 `draft` 改写状态、跨租户编辑 404 且原行不变。

### F2 后端主项：快捷命令可选字段部分更新（`src/service/recording_command_service.rs`）

- `CommandWriteDto` 的 `placement`、`scope`、`enabled`、`sort` 改为 `Option` 并保留 `#[serde(default)]`，与既有 `icon`、`options_json` 一致；注释说明“新增缺省取默认值，编辑缺省保留现值”。
- `create`：`placement.unwrap_or_else(default_placement)`、`scope.unwrap_or_else(default_scope)`、`enabled.unwrap_or_else(default_enabled)`、`sort.unwrap_or(0)`、`icon.unwrap_or_default()`；新增请求语义与默认值完全不变。
- `update`：事务内先重读 `before`，缺失属主行时回滚返回 `Ok(None)`；逐字段合并 `dto.X.unwrap_or_else(|| before.X)`（`enabled` 由布尔映射回 `"1"`/`"0"`），`icon`/`optionsJson` 未传保留、显式空串清空；`validate` 只对传入的 `placement`/`scope` 做值域校验，新增默认值仍合法。
- 新增 `create_defaults_and_update_preserves_omitted_fields`：真迁移库验证编辑只改名时图标/放置位置/作用域/回放参数/启停/排序全部保留，默认新建仍为 `both`/`*`/启用/排序 0/空图标，显式空串可清空，非属主返回 `None`。

### F3 后端主项：报表创建人保护（`src/service/sys_report_service.rs`）

- `edit_report` 删除 `am.create_by = Set(Some(operator.to_string()))`，保留 `create_by` 原值，仅刷新 `update_time`；未传 `status`/`remark` 继续保留现值。
- 新增 `edit_report_preserves_create_by_and_omitted_status`：真迁移库中由 `alice` 新建、`bob` 编辑，断言返回值与库内 `create_by` 仍为 `alice`，且未传 `status`/`remark` 保持原值。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::op_recording::tests::` | 12 passed、0 failed（2.73s） |
| 后端 `cargo test --lib service::recording_command_service::tests::` | 1 passed、0 failed（2.66s） |
| 后端 `cargo test --lib service::sys_report_service::tests::` | 35 passed、0 failed（2.68s） |
| 后端 `cargo test --lib sort_range_guard` | 4 passed、0 failed（2.08s；`CommandWriteDto.sort` 变为 `Option<i32>` 后登记面仍闭合） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning（`Finished dev profile ... in 37.44s`） |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，完整 integration_tests 依赖该 fixture（沿用 b555～b560 边界） |
| 前端 | 只读扫描，零改动；三仓中前端保持 clean，未新增前端提交 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 创建元信息误写 | 检索 `create_by = Set`、`create_time = Set` 及 `create_by:` 写入 | 仅 `sys_report_service::edit_report` 位于编辑路径；其余部门/菜单/角色/用户等命中均为新增路径，不需改 |
| 状态编辑保留 | 检索 `status` 的 `unwrap_or`/`unwrap_or_else` 写入点（排除测试） | 本次唯一漏网为 `op_recording::update`；前几轮已修的规则、数据集、看板、字典、消息、公告、岗位、任务、WebHook、OAuth、SSO、客户端等均保留现值 |
| 共享写入 DTO 缺省语义 | 检索 `CommandWriteDto` / `RecordingUpdateDto` 全部构造与 JSON 调用 | `CommandWriteDto` 仅命令创建/编辑 handler 使用，`RecordingUpdateDto` 仅录制编辑 handler；前端载荷字段齐全，集成用例省略可选字段的调用因部分更新修复自动受益 |
| 可选字段省略清空 | 核对 `record` 的 `description`、快捷命令的 `icon`/`options_json` 及全仓 `Option` 字段直写 | `op_recording::update` 与 `recording_command_service::update` 已改为保留；报表配置/SQL 字段属整行替换语义；其余服务前几轮已使用 `or(existing)` 模式 |
| 事务内重读与越权 | 复核 `op_recording::update`、`recording_command_service::update` 的 before 快照 | 两处均在事务内重读并过滤租户/属主，缺失行显式回滚返回 404 或 `None`，审计继续用同事务 before/after |
| 前端关联 | 检索录制页面、快捷命令组件与 API 类型 | 前端不依赖后端新增的分支；`CommandWriteDto` 线上 JSON 形状兼容（字段仍可用，仅省略语义改为保留） |

## 7. 已知边界

- `CommandWriteDto` 的 `placement`/`scope`/`enabled`/`sort` 类型在 Rust 侧由非空类型改为 `Option`，JSON 线上契约不变（字段仍可选）；若外部代码直接构造该 Rust 结构需用 `Some(...)`，仓库内无其他 Rust 调用方。
- `icon`/`optionsJson` 的“清空”仍以显式空串表达（与项目内 remark/description 约定一致），JSON `null` 视为未传并保留现值。
- 编辑 `op_recording::update` 未传 `status` 时保留原状态；若存量行状态超出 `draft/ready/archived`，仍按原值保留，只有显式传入非法状态才 400。
- 完整集成套件按每十轮全量约定及本机 Redis 边界未跑；本轮只运行受影响服务模块与排序守卫测试。首轮用宽过滤器 `preserves_` 时同时命中 `integration_tests::sso::test_sso_refresh_preserves_acr_claim` 并因 Redis 不可达失败，已改用模块过滤器复跑并全部通过，未记作业务回归。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `1fb3e4e079be22139b66794c0611b456a69649a1`、后端 `34f1998e3dd0609307893ef2cca2912e3e7d91b8`、前端 `51ae706812a4e12161273b0b56ef3d49c54e6550`。
- 后端代码提交 `3a27eead3f5701876641211bc7acbc69cfbb84eb` `fix(backend,b561): preserve edit metadata and omitted command fields`（3 文件 +423/−73）。
- 前端无改动，无 lint-staged 临时备份产生。
- 只读悬挂审计 `python scripts\dangling_audit.py` 维持 43 枚（根 11 / 后端 6 / 前端 26）、archived 373，EXIT=0；无新增不可达提交，无需更新 baseline。
- graphify 已执行 `graphify update . *> _b561_graphify.log`（EXIT=0）：增量重提取 15/2761 个扫描文件，重建 45945 nodes / 95712 edges / 1697 communities（b560 为 45920 / 95691 / 1706）；保留 400 saved labels，247 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 根仓首提交 `4cd8318565fc1703ec670b8e9674b15304c7ae64` `docs(b561): record recording and command edit preservation fixes`（本台账、`CHANGELOG.md` 与后端子模块指针；3 文件 +120/−1）。
- 首轮文档门禁（`python scripts\run-gates.py --only doc --log _b561_docgate1.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 218s，EXIT=0；docdelta 采集到 2 份未提交 md、新增 120 行并通过）。
- 收尾文档门禁与 11 项手工守卫结果（待回填）。

### 收尾记录

- 收尾文档门禁（`python scripts\run-gates.py --only doc --log _b561_docgate2.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 13s，EXIT=0；docdelta 在有未提交台账差异时真实执行并通过）。
- 收尾 11 项手工守卫逐项运行并打印 EXIT，全部 EXIT=0（`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`）；台账定稿后终态以根仓最终文档提交为准。

## 9. 文件清单

- 修改：`stepby-axum/src/service/op_recording.rs`
- 修改：`stepby-axum/src/service/recording_command_service.rs`
- 修改：`stepby-axum/src/service/sys_report_service.rs`
- 新增：`docs/optimization/quality-batch-561-2026-12-17.md`
- 修改：`CHANGELOG.md`