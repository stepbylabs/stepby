# 质量批次 b563 — 消息渠道删除与模板绑定引用竞态、并发删除重复审计

- 日期：2026-12-17
- 起点：根 `d1fa11135499e4f46681f6bfc880241a3f7ae2a5` / 后端 `f37623f8e5b586dac29e60775e5256e67ce8b8b9` / 前端 `51ae706812a4e12161273b0b56ef3d49c54e6550`（三仓 clean，b562 终态）
- 性质：P1 引用完整性/并发正确性（渠道删除 vs 模板绑定/改码）+ P2 审计幂等（重复删除）

## 1. 扫描取证

本轮对消息渠道/模板写链路、字符串外键引用完整性、删除影响行数与事务外校验做复核：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/service/sys_msg_service.rs::delete_channel` | 模板占用检查 `find_referenced_channel_codes`、行存在性/租户校验都在事务外，随后才开事务删除；`add_template`/`edit_template` 校验渠道存在后也各自在另一事务写入，两段可交错。删除事务还忽略 `delete_by_ids_conn` 的 `DeleteResult.rows_affected`，并发重复删除时仍逐行写 DELETE 审计。 | 确认真实缺陷（P1 引用完整性：可留下绑定已删渠道的启用模板，通知发送静默失败；P2 重复审计） |
| `sys_msg_service.rs::edit_channel` | 修改渠道行并改码级联模板在同一事务内（b336 已保证），但读旧行、唯一编码预检与整段事务无跨请求互斥；与删除渠道/模板写入口交错时仍可产生失效引用。 | 确认真实缺陷（P1 并发窗口） |
| `sys_msg_service.rs::add_template` / `edit_template` / `delete_template` | 校验绑定渠道或存在性在事务外，写入/删除在事务内；模板删除忽略 `delete_by_ids_conn` 返回的影响行数。 | 确认真实缺陷（P1/P2，与渠道删除同族） |
| `sys_msg_service.rs::add_channel` | 全局唯一 `channel_code` 的 `exists_by_code` 预检与 INSERT 之间无互斥，并发新增/改码撞唯一索引会返回 500 而非 400。 | 确认真实缺陷（P2 错误语义/UX） |
| 写闸设计 `common/write_guard.rs` | 已有数据集引用闸 `report_dataset_refs_key` 用全局一把锁串行化「引用扫描 → 删除」与「保存校验 → 写入」；消息渠道-模板引用同属字符串外键 + 无数据库外键，当前无对应闸。 | 采用同范式新增全局消息引用闸 |
| 其它同族入口 | `edit_channel` 级联仅由 `cascade_template_channel_code` 直接实现且只被 `edit_channel` 调用；`recycle_service` 的表配置仅做通用回收站软删/恢复，不在本轮消息 CRUD 范围内；`add_channel` 不建立模板引用但共享编码唯一性校验。 | 渠道/模板 6 个写入口全部纳入同一把闸，见下 |
| 前端关联 | 渠道删除、模板新增/编辑/删除均不改变响应字段与错误码（锁占用返回统一 429 + Retry-After）；前端现有并发冲突处理已覆盖。 | 前端只读扫描，零改动 |

## 2. 缺陷取证

- 悬空引用：渠道 `c1` 当前无模板引用。管理员 A 调用 `delete_channel(c1)`，事务外占用检查返回空；同时管理员 B 调用 `add_template`，`validate_channel_exists("c1")` 通过并在另一事务插入模板。随后 A 的删除事务提交，库内留下 `channel_code='c1'` 的启用模板，发送链路按编码查渠道得到 `channel_not_found`，相关通知静默丢失。
- 改码/删除交错：`edit_channel` 把渠道 `old` 改名为 `new` 并级联模板期间，`delete_channel` 若已按旧码查无引用并进入删除事务，提交顺序可导致模板仍指向不存在编码。
- 重复删除：两个并发 DELETE 都在事务外通过 `find_by_ids` 存在性检查；第一请求删完后第二请求的 `delete_by_ids_conn` 实际影响 0 行，旧实现仍写一整批 DELETE 审计，审计出现两条同目标删除而第二次没有业务变化。
- 新增/改码撞唯一索引：两个并发 `add_channel` 使用同一 `channel_code`，或 `add_channel` 与 `edit_channel` 改码撞同一编码，预检都通过后其中一个 INSERT/UPDATE 撞唯一索引，旧实现把数据库错误直接映射为 500。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在删除事务内重查模板引用 | 缩小窗口但不能覆盖 `add_template`/`edit_template` 在删除事务提交后才写入的情况，且需要新增多条 conn 查询方法 | 不采用：仍是 check-then-act 跨事务交错 |
| B. 加数据库外键 `sys_msg_template.channel_code -> sys_msg_channel.channel_code` | 由数据库阻止悬空引用 | 不采用：渠道/模板已有历史软删与多方言（SQLite/MySQL/PG）迁移成本高，且改码级联需要延迟约束，改动面过大 |
| C. 新增全局消息渠道-模板引用写闸，6 个写入口在读库校验前抢闸；删除事务校验实际影响行数（采用） | `write_guard::msg_channel_ref_key()` + `acquire_msg_channel_refs` 复用唯一 `acquire_named_lock` 三档语义；`add_channel`/`edit_channel`/`delete_channel`/`add_template`/`edit_template`/`delete_template` 全部在闸内读判写；两处删除校验 `rows_affected == expected`，不足则返回 404 回滚且不写审计 | **采用**：与既有数据集引用闸/RBAC 闸同范式，覆盖所有服务层写入口，不改变表结构与成功响应 |
| D. 把渠道与模板合并成一次聚合事务而不加跨实例互斥 | 单进程内事务可串行化 | 不采用：部署支持多实例与 Redis 共享态，进程内锁与 SQLite 默认隔离不足以保证跨实例一致 |

## 4. 落地

### F1 新增消息渠道-模板引用写闸（`src/common/write_guard.rs`）

- 新增 `msg_channel_ref_key()`：`lock:msg:channel:ref`，与 `msg:retry:` 键空间分离。
- 新增 `MSG_CHANNEL_REFS_TTL_SECS = 60` 与 `acquire_msg_channel_refs(store)`，复用 `acquire_named_lock`（占用退避 3×200ms 后 429 + Retry-After，存储不可用 503 fail-closed，RAII fencing 释放）。
- 全局一把：渠道编码全局唯一，改码级联可能触碰同租户多行模板，管理面低频写，与 `report_dataset_refs_key` 同取舍。

### F2 六个写入口接入同一把闸（`src/service/sys_msg_service.rs`）

- `add_channel`：i18n 校验后、`validate_channel_type`/编码预检前抢闸，串行化 `exists_by_code → INSERT`，撞码返回 400 而非 500。
- `edit_channel`：读旧渠道与整段更新+级联事务都在闸内。
- `delete_channel`：去重前抢闸，占用检查、存在性/租户校验、删除事务全部在闸内。
- `add_template`：校验渠道存在前抢闸。
- `edit_template`：读旧模板、校验渠道、更新事务全部在闸内。
- `delete_template`：存在性/租户检查、删除事务都在闸内。

### F3 删除影响行数校验（`src/service/sys_msg_service.rs`）

- `delete_channel` 与 `delete_template` 事务内先取 `expected = existing.len()`，调用 `delete_by_ids_conn` 后若 `rows_affected != expected` 返回 404 并回滚，不写任何 DELETE 审计；正常路径成功时审计与删除同事务提交不变。

### F4 形状锁（`src/service/sys_msg_service.rs`）

- 新增 `msg_channel_reference_writes_share_the_guard`：钉住 6 个写入口均含 `write_guard::acquire_msg_channel_refs(&self.store)` 且抢闸位置早于首个读库校验/删除查询；钉住两处删除包含 `deleted.rows_affected != expected` 及对应 404 错误键；钉住 `write_guard.rs` 存在键函数与 acquire 函数且键独立于 `msg:retry:`。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::sys_msg_service::tests::` | 28 passed、0 failed（3.05s） |
| 后端 `cargo test --lib common::write_guard::` | 12 passed、0 failed（7.91s） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning（复跑 43.96s） |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用 b555～b562 边界 |
| 前端 | 只读扫描，零改动；前端仓库保持 clean |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 字符串引用无外键 | 检索 `channel_code` 在 `sys_msg_service.rs` 的校验与写入点 | 6 个渠道/模板写入口全部纳入同一把引用闸；`cascade_template_channel_code` 仅由 `edit_channel` 在闸内调用 |
| 删除影响行数 | 检索 `delete_by_ids_conn` 调用点 | `delete_channel`/`delete_template` 原先均忽略 `DeleteResult`，已补 `rows_affected != expected` 404 回滚；其它消息删除（发送记录）为无审计批量日志清理 |
| 写闸键空间 | 检索 `write_guard.rs` 全部 `*_key` | 新键 `lock:msg:channel:ref` 独立于 `lock:msg:retry:{log_id}`、`lock:report:dataset:refs`、`lock:rbac:bind`，锁序无嵌套 |
| 同步管理写入口 | 检索 `SysMsg(Channel\|Template)` 在其它服务的写入 | 其它服务仅只读查询/告警发送读取，无第二套写入口 |
| 前端 | 检索消息渠道/模板页面消费的错误码与响应字段 | 字段不变；429 统一冲突提示与 Retry-After 处理已存在，无需前端改动 |

## 7. 已知边界

- 写闸为共享态租约锁，TTL 60s 仅兜持锁方崩溃止损；正常路径由 `HeldLock` 在函数结束时按 fencing token CAS 释放。若持锁进程卡顿超过 60s，后继者可进入；此时删除事务的 `rows_affected` 校验仍能阻止无变化写审计，但无法阻止极端超时下模板方基于过期渠道校验写入，属租约锁通用边界。
- `recycle_service` 的回收站软删/恢复路径不经过本闸；其操作对象是已进入回收站的行，与在线渠道/模板 CRUD 不同窗口，如需完全覆盖可在后续批次为其加同类引用校验。
- 完整集成套件按每十轮全量约定及本机 Redis 边界未跑；本轮只运行消息服务与写闸模块测试、格式检查与 clippy。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `d1fa11135499e4f46681f6bfc880241a3f7ae2a5`、后端 `f37623f8e5b586dac29e60775e5256e67ce8b8b9`、前端 `51ae706812a4e12161273b0b56ef3d49c54e6550`。
- 后端代码提交 `bdacc892021bc1786a91d14b4b8e5304a2e60a91` `fix(backend,b563): serialize message channel and template reference writes`（2 文件 +132/−2）。
- 前端无改动，无 lint-staged 临时备份产生。
- 只读悬挂审计 `python scripts\dangling_audit.py` 维持 43 枚（根 11 / 后端 6 / 前端 26）、archived 373，EXIT=0；无新增不可达提交，无需更新 baseline。
- graphify 已执行 `graphify update . *> _b563_graphify.log`（EXIT=0）：增量重提取 14/2763 个扫描文件，重建 45989 nodes / 95762 edges / 1689 communities（b562 为 45967 / 95722 / 1710）；保留 398 saved labels、244 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 根仓文档与子模块指针提交：`f4d34dea4e84b46298468d25a374cb804f3d5e4f` `docs(b563): record message channel reference guard fixes`（本台账、`CHANGELOG.md` 与后端子模块指针；3 文件 +116/−1）。
- 首轮文档门禁（`python scripts\run-gates.py --only doc --log _b563_docgate1.log`）：**PASS 6 / FAIL 0 / UNRUN 1**（7 把合计 143s，EXIT=1；因台账与 CHANGELOG 已先提交，`docdelta` 无未提交 .md 差异而 UNRUN，其余 6 把全部 PASS）。

### 收尾记录

- 根仓首提交 `f4d34dea4e84b46298468d25a374cb804f3d5e4f` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 收尾文档门禁（`python scripts\run-gates.py --only doc --log _b563_docgate2.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 11s，EXIT=0；docdelta 采集到未提交台账差异并真实执行通过）。
- 11 项手工守卫逐项运行并打印 EXIT，全部 EXIT=0（`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`）。

## 9. 文件清单

- 修改：`stepby-axum/src/common/write_guard.rs`
- 修改：`stepby-axum/src/service/sys_msg_service.rs`
- 新增：`docs/optimization/quality-batch-563-2026-12-17.md`
- 修改：`CHANGELOG.md`