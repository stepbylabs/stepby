# 质量批次 b585 — 操作录制步骤编辑/删除/清空链路原子化与归档写闸治理

- 日期：2026-12-17
- 起点：根 `fcabd3f0193ee3f03eec7dfaee887c36a6eb23e8` / 后端 `7efc7a4e508a27acffdf9cdcb91cdb20a5be08f6` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b584 终态）
- 性质：P1 并发/事务一致性治理（步骤旧快照整行回写丢失更新、步骤写与抬头非原子、归档 TOCTOU、删步/清空拆事务与快照外重排）

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `repository/op_recording.rs::update_step_fields` | 先 `Step::find` 读整行，租户校验后 `let mut am: StepActiveModel = model.into()`（全部旧列置 `Set`），覆盖 8 个字段（含 `content_type`）后 `am.update(db)` 整行回写；随后另起自动提交语句更新抬头 `update_time`。存在四类问题：① 并发两次编辑后写者用旧快照覆盖前写者字段（丢失更新），也会把旧 `seq/headers_json/content_type/create_time/tenant_id/recording_id` 一并写回；② 仓储写入无归档条件，service 预检 `status == archived` 后并发归档仍在窗口内被改写（TOCTOU）；③ 步骤更新与抬头 `update_time` 非同一事务，后一步失败留下漂移；④ 编辑通道仍用入参 `step.content_type` 覆盖原值，与「content_type 继承原值参与校验」契约不符。 | 确认真实缺陷（P1 并发/事务/归档不变量） |
| `service/op_recording.rs::delete_step` + `repository::delete_step/compact_seq` | 旧实现 `delete_step` 单条自动提交 DELETE 后才调用 `compact_seq`；`compact_seq` 又在 `begin()` **之前**读步骤快照，再在事务内按旧快照做负数两轮重排。问题：① 删行已提交而 `compact_seq` 失败时，`seq` 断号与抬头 `step_count` 永久漂移；② 与并发删步/追加交错时用旧 `seq` 覆盖别人的结果甚至撞唯一索引；③ 整条链路未检查归档状态，已归档录制仍可删步。 | 确认真实缺陷（P1 事务/并发） |
| `service/op_recording.rs::clear_steps` + `repository::delete_steps_of/recount_steps` | service 预读录制只做租户校验后 `let _ = recording;`，未检查归档；`delete_steps_of` 自动提交后另起 `recount_steps`（COUNT 再 UPDATE 抬头），中途失败留下「步骤已清空、抬头仍 N 步」；归档录制可被清空。 | 确认真实缺陷（P1 事务/归档） |
| 同族写面横向排查 | `recording_command_service::update` 在事务内用显式字段部分 `CommandActive` + `update_conn` 并写审计；`op_recording_replay::update_run` 传部分字段 `RunActiveModel`；`sys_msg_send_log` 重试为局部字段 + CAS + 写闸；流程文档/任务更新为局部字段且在审批事务内；`op_recording::update_run` 调用方均为 `..Default::default()` 局部字段。 | 同型整行旧快照回写仅命中本批 `update_step_fields`，其余已安全 |
| `handler/op_recording_handler.rs` OpenAPI 文档 | `remove_step` / `clear_steps` 仅声明 200，未声明本批及既有实现会返回的 400（已归档）与 404（步骤/录制不存在）。 | 文档缺口，本批同步补齐 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 保留先查后写，只在 service 层加归档重检/互斥 | 写入前再读一次状态，或进程内串行化 | 不采用：重检仍有 TOCTOU；进程内锁不跨实例；旧快照整行回写与拆事务问题仍在 |
| B. 给步骤表增加 `update_time` 版本列做乐观 CAS | 迁移加列 + 每次编辑带旧版本，冲突返回 409 让用户重试 | 不采用：需要新迁移与跨端重试交互；未解决步骤与抬头同事务、删步/清空拆事务与归档闸问题，改动面反而更大 |
| C. 事务内抬头条件写闸 + 步骤显式列 UPDATE + 删步/清空与重排/计数同事务（采用） | 以 `UPDATE sys_op_recording SET update_time=? WHERE recording_id=? [AND tenant_id=?] AND status<>'archived'` 同时校验归档/租户并锁住抬头行；步骤编辑只写 7 个可编辑列；删步/清空在同一个事务内删行、按事务内快照重排 `seq`、重算 `step_count`；归档命中返回专用标记由 service 折 400 | **采用**：三方言可执行、零迁移、与既有 `append_step`「先锁抬头再动步骤」同序，真库并发回归可证伪 |

## 3. 落地（`stepby-axum` 3 文件 + 根仓台账/CHANGELOG）

### F1 步骤编辑改为单事务显式列条件 UPDATE + 归档写闸

- `repository/op_recording.rs` 新增 `RECORDING_ARCHIVED_TAG` / `is_recording_archived_error` 与私有 `guard_recording_writable`：在同一事务内条件更新抬头 `update_time`（`status <> 'archived'` + 可选 `tenant_id` 收敛），成功即锁定抬头行并校验存在/租户/未归档；0 行时回查区分「已归档」（专用 `DbErr::Custom` 标记）与「不存在/跨租户」（返回 `Ok(false)`，调用方回滚后折 404）。
- `update_step_fields` 重写：`begin()` → `guard_recording_writable` → `Step::update_many()` 仅显式更新 `method/path/query_string/body/extract_json/expect_status/note` 七列（带 `step_id/recording_id` 与可选 `tenant_id` 过滤）→ 事务内按主键重读模型 → `commit()`。不再 `model.into()` / `am.update()`，不再写 `content_type/headers_json/seq/tenant_id/create_time`；任一条件不满足即回滚返回 `None`，抬头 `update_time` 与步骤更新原子生效。

### F2 删步/清空与 `seq` 重排、`step_count` 重算收进单事务并复用同一写闸

- `delete_step(recording_id, step_id, tenant_scope, now)` 重写为事务法：`guard_recording_writable`（归档/租户/锁行 + `update_time`）→ 条件 `delete_many`（0 行回滚返回 `None`）→ 事务内按 `seq` 升序读取剩余步骤，先逐行挪负区间再回写 `1..n`（防唯一索引瞬时冲突）→ 同一事务把 `step_count` 写为真实行数 → 提交并返回 `Some(actual)`。
- 新增 `clear_steps(recording_id, tenant_scope, now)`：同一事务内写闸 → 按录制（及可选租户）删除全部步骤 → 事务内 COUNT 真实剩余数 → 回写抬头 `step_count` → 提交返回 `Some(actual)`；`None`/归档错误语义与 `delete_step` 一致。
- 移除拆段旧方法 `compact_seq`、`recount_steps`、`delete_steps_of`，避免后续调用绕过统一事务与归档写闸；与 `append_step` 保持「先锁抬头行、再动步骤行」同序，避免死锁。

### F3 Service 归档语义映射与 handler OpenAPI 文档补齐

- `service/op_recording.rs`：`update_step` 对仓储归档标记折 400「已归档的录制不可修改步骤」；`delete_step` 改为单次原子仓储调用并映射 400「已归档的录制不可删除步骤」/404「步骤不存在或无权删除」；`clear_steps` 移除无用的预读 `let _ = recording` 并映射 400「已归档的录制不可清空步骤」/404「录制不存在」。
- `handler/op_recording_handler.rs`：`remove_step`、`clear_steps` 的 `utoipa` 响应声明补充 400 与 404。

### F4 测试

- `repository/op_recording.rs`：新增形状锁 `b585_step_writes_are_transactional_explicit_columns_and_archive_guarded`（禁止 `model.into()`/`am.update()`；校验显式七列与禁止不可编辑列；校验删步/清空含写闸/事务/`StepCount`；校验拆段旧方法已移除）；真库回归 `b585_update_step_fields_is_atomic_and_archive_guarded`（七列更新、`content_type/headers/seq` 保留、抬头时间同事务；跨租户返回 `None` 且回滚抬头时间；归档拒绝带标记且无部分写入）；`b585_delete_and_clear_steps_are_atomic_and_archive_guarded`（归档拒绝/回滚、跨租户回滚、删步重排与计数、清空归零、缺失录制返回 `None`）；真迁移 SQLite 并发回归 `b585_concurrent_delete_steps_serialize_on_recording_guard`（两路并发删不同步骤均成功、最终 `seq=1` 且 `step_count=1`）；更新既有删步测试为原子方法。
- `service/op_recording.rs`：新增形状锁 `b585_service_step_writes_map_archived_error_and_use_atomic_repo_methods` 与服务链路回归 `b585_step_write_flows_reject_archived_and_keep_count_in_sync`（归档拒绝改/删/清 400 且步骤不变；恢复后改步继承 `content_type`、删步返回重算步数、跨租户清空 404、同租户清空归零）。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib op_recording` | 62 passed、0 failed（含新增 6 条 b585 测试；覆盖 repository/service/middleware 与 replay 受影响面） |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed |
| 后端 `cargo test --lib 'handler::fail_closed_guard::'` | 11 passed、0 failed |
| 后端 `cargo fmt -- --check` | FMTCHECK_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮只测变化面/影响面；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite 并发回归 + 形状锁 + service 链路回归覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 整行旧快照回写 | `ActiveModel = .*\.into\(\)` / `\.update\(` | 生产命中中的 `recording_command_service::update`（显式字段部分 `CommandActive` + 事务）、`op_recording_replay::update_run`（部分字段 `RunActiveModel`）、`sys_msg_send_log`（局部字段 + CAS + 写闸）、`flow_demo_doc`/`sys_flow_task`（局部字段且在审批事务内）均非整行旧快照；唯一命中 `op_recording::update_step_fields` 已在本批收口 |
| 录制步骤写面 | `update_step_fields` / `compact_seq` / `recount_steps` / `delete_steps_of` / `clear_steps` | 服务面仅 `service/op_recording.rs` 三处调用；拆段旧方法已从仓储与生产面移除，形状锁禁止回流；`append_step` 既有条件占位 + 事务 + 唯一冲突重试保持不变 |
| 录制命令 | `RecordingCommandService::update` / `UpdateDto` | 同一录制模块的快捷命令编辑已是事务 + 显式列 + 审计；未发现整行回写 |
| 回放运行写 | `update_run` / `RunActiveModel` | 调用方均只 `Set` 状态/计数/明细等局部列（`..Default::default()`），不会覆盖并发写入的其他列 |
| 归档不变量 | `status == "archived"` / `status <> 'archived'` | `append_step` 与 `update_step` 保持 service 可读 400 预检，数据库侧统一由 `guard_recording_writable`/条件更新兜底；删步与清空新增归档拒绝，避免已归档录制被修改 |

## 6. 已知边界

- 本机未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件沿用已知环境边界未执行；本批以真迁移 SQLite（`migrated_db()` / `mem_db()`）回归、并发回归与形状锁覆盖变更链路，未使用 mock 或占位实现。
- 步骤写闸依赖抬头行条件 `UPDATE` 作为跨实例锁：MySQL/PostgreSQL 下为行锁，SQLite 下为库级写事务串行化；与 `append_step` 保持相同「先抬头后步骤」加锁顺序，避免死锁。
- 归档拒绝在并发归档与步骤写同时发生时以抬头行锁仲裁先后：先写步骤者成功、后归档者随后生效；先归档者成功、后写步骤者得到 400。两种结果均为合法线性化顺序。
- 前端未改，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `fcabd3f0193ee3f03eec7dfaee887c36a6eb23e8`、后端 `7efc7a4e508a27acffdf9cdcb91cdb20a5be08f6`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `5abf329b22b8a3605ba1a2fd64f7b12d99515d13` `fix(backend,b585): make op recording step writes atomic and archive-guarded`（3 文件 +710/−114）。
- 后端收尾提交 `c151519163d008ef56771d083d6ccca72935393e` `docs(backend,b585): use code spans for private archive tag link`（1 文件 +2/−2，修复 rustdoc 对私有常量文档链接的告警；后端 tip `c151519163d008ef56771d083d6ccca72935393e`）。
- 根仓首提交 `f6092d52acc647ba9e0a3b09003dd1b20b7dd7c2` `docs(quality,b585): record op recording step write governance batch`（3 文件 +109/−1，含后端 gitlink 更新至 `5abf329b22b8a3605ba1a2fd64f7b12d99515d13`）。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 后端修复提交 `5abf329b22b8a3605ba1a2fd64f7b12d99515d13` 与 rustdoc 链接收尾提交 `c151519163d008ef56771d083d6ccca72935393e` 已落库；根仓首提交 `f6092d52acc647ba9e0a3b09003dd1b20b7dd7c2` 已落库，收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b585_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 217.6s、`dupdoc` 1.4s、`docdeltasynth` 8.5s、`docdelta` 0.6s、`metricsdoc` 0.9s、`docnumsynth` 1.9s、`docnum` 0.3s，共 231s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 2 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b585_graphify.log`（EXIT=0）：增量重提取 12/2786 个扫描文件（AST 缓存 0/47，47 个重提取），重建 46640 nodes / 96645 edges / 1732 communities；warning 为 55 个不支持扩展文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `c151519163d008ef56771d083d6ccca72935393e` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/src/repository/op_recording.rs`
- 修改：`stepby-axum/src/service/op_recording.rs`
- 修改：`stepby-axum/src/handler/op_recording_handler.rs`
- 新增：`docs/optimization/quality-batch-585-2026-12-17.md`
- 修改：`CHANGELOG.md`