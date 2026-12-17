# 质量批次 b587 — 备份/探针失败折叠、调度注册自愈与重载一致性治理

- 日期：2026-12-17
- 起点：根 `852cc01bc0563294e59b8d7b9cb740f6639ce494` / 后端 `07b276324e7bcc051ea5ce796e976a1327781a42` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b586 终态）
- 性质：P1/P2 可靠性/可观测性/安全治理（临时视图探针吞错并跳过清理、加密备份头读失败折成明文、磁盘余量查询静默降级、调度器 cron 失配自愈与重载/启停残留双注册）

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/report_dataset_service.rs::probe_columns_via_temp_view` | 读列语句用 `txn.query_all_raw(...).await.ok()?` 把数据库/驱动故障静默折成 `None`：既无 WARN 日志，又直接跳出函数跳过后面的显式 `DROP` 清理；`let _drop_result = txn.execute_raw(...drop_sql).await` 丢弃 DROP 失败不留痕；`let _ = txn.commit().await` 丢弃提交失败不留痕。同函数事务开启/建视图失败均已有 WARN。 | 确认真实缺陷（P2 可观测性/资源清理/故障归因） |
| `service/sys_backup_service.rs::is_encrypted_backup_file` | `f.read(&mut head).await.unwrap_or(0)` 把文件头读取失败折成 0 字节，随后 `is_encrypted_file(&head[..0])` 判为明文；加密备份会被当作明文交给恢复/下载链路，破坏 at-rest 加密与 fail-closed。 | 确认真实缺陷（P1 安全/可靠性） |
| `service/sys_backup_service.rs::latest_backup_size_hint` | `find_excess_success_ids(0).await.ok()?` 与 `find_by_id(latest).await.ok().flatten()?` 把数据库故障与「确实没有历史备份」折成同一 `None`，运维日志看不到磁盘余量估计已退化为保底值；`u64::try_from(model.file_size).ok()` 对负体积/溢出脏数据静默返回 `None` 无日志。 | 确认真实缺陷（P2 可观测性/降级审计） |
| `scheduler/mod.rs::add_job` cron 失配自愈分支 | `let _ = sched.remove_job(job_id).await;` 忽略摘除错误后继续 `add_job_erased(&job)`：remove 失败时旧注册仍在、`running_jobs` 记账被新 guid 覆盖 ⇒ 孤儿旧注册持续触发、每轮双执行；remove 成功但 add 失败时旧注册已摘掉 ⇒ 任务静默丢失到重启。 | 确认真实缺陷（P1 调度一致性/重复副作用） |
| `scheduler/mod.rs::reload_jobs` / `load_from_db_with` | `reload_jobs` 先从 `running_jobs` 删除记账再 `self.scheduler.remove(&guid)`：remove 失败时只 WARN 继续，旧注册孤儿化；随后 `load_from_db_with` 对所有启用任务直接 `add_job`，同一 `job_id` 新注册覆盖记账，旧孤儿注册再也无法被任何入口摘除（备份恢复后双触发）。 | 确认真实缺陷（P1 调度一致性/恢复链路） |
| `service/sys_job_service.rs::change_status` | 暂停→运行分支调用 `self.scheduler.add_job(&updated)`：若上一轮运行→暂停的 `remove_job` 失败，旧注册仍占用调度器且记账仍在；直接 `add_job` 覆盖记账留下孤儿旧注册（每轮双触发）。 | 确认真实缺陷（P1 调度一致性，同族写入口） |
| 同族写面横向排查 | `sys_job_service::edit_job` 已走 `update_job`；`add_job` 仅对新建自增 `job_id` 注册；`remove_job` 已按 b477「先摘调度器成功后删记账」；`scheduler::update_job` 已具备「先加新、remove 旧失败回滚新并恢复旧 guid」语义；`reload_jobs`/`load_from_db_with`/`change_status` 为本批同族残留。 | 同族缺陷命中 3 处调用面，已一并收口 |
| 错误折叠横向 grep | 全仓生产 `.ok()?` 剩余命中：`ai/gate.rs` 并发闸获取、`config/settings.rs` URL 解析、`logger.rs` 日志路径解析、`shared_store/mod.rs` 端口解析、`common/disk_space.rs` 当前目录缺失回退、`common/datetime.rs` 日期/秒数解析、`utils/xdb_reader.rs` IP 库解析、`middleware/oper_log.rs` JSON 解析、`storage/s3.rs` URL 解析、`common/soft_delete_key.rs` id 解析、`service/upload_config_service.rs` 既有 b4xx 留痕修复复核、`service/sys_user_pref_service.rs` JSON/时分解析、`common/url_check.rs` URL 解析、`router/mod.rs` Cookie 解析、`service/op_recording.rs` JSON 解析、`service/sso_service.rs` URL/SSRF 校验与 `handler/sso_handler.rs` Cookie/JWT 解析；均属解析失败或可选能力探测，不承担数据库/文件关键写读语义。 | 同型错误折叠仅剩已修复两处，其余为合理可选解析 |
| 文档与形状锁 | `scheduler` 既有 `cron_mismatch_check_stays_in_fire_closure` 要求 `pub fn add_job_erased`；`reload_jobs` 既有形状锁要求先 guid 比对后删记账、失败 `continue`、唯一 `load_from_db_with(job_repo,false)` 收尾；`sys_job_service` 既有形状锁要求 `change_status` 含 `self.scheduler.add_job(`。改动必须同步更新这些锁并保持反脆弱。 | 需同步更新 3 处形状锁 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅给吞错点补日志，保留原控制流 | `.ok()?` 前手写 match 打日志后仍提前 return；调度自愈 remove 失败也继续 add | 不采用：探针读列失败仍跳过显式 DROP；调度 remove 失败继续 add 仍双注册；问题只从「静默」变成「有日志的双注册」 |
| B. 每个调用点各自手写回滚 | 在 cron 失配、reload、change_status 各自复制「先加新、失败再恢复旧」逻辑 | 不采用：三处同族逻辑重复且易漏（本批恰是三处都漏）；`update_job` 已有经过锁定的统一回滚语义 |
| C. 结构化故障收敛 + 复用 `update_job` 语义 + 装载顺序修正（采用） | 探针先保存查询结果、无条件执行显式 DROP 与 commit 并逐臂 WARN；文件头读错用 `?` 上抛；余量查询每个降级分支 WARN；cron 失配新增 `update_job_erased` 复用 `update_job`；`reload_jobs` 改为 remove 成功后再删记账；`load_from_db_with` 改走 `update_job`；`change_status` 改走 `update_job`；同步更新形状锁与真库/SQLite 回归 | **采用**：每处都在结构上消除错误折叠或孤儿注册；调度统一到 `update_job` 唯一失败回滚实现，形状锁可证伪，新增回归覆盖真实链路 |

## 3. 落地（`stepby-axum` 4 文件 + 根仓台账/CHANGELOG）

### F1 临时视图探针不再吞错并确保清理可观测

- `service/report_dataset_service.rs::probe_columns_via_temp_view`：读列改为先保存 `query_result = txn.query_all_raw(...).await`，不再 `.ok()?` 提前返回；随后无条件执行显式 `DROP` 并检查结果，失败记录 WARN（含脱敏截断后的错误详情）；提交事务失败同样记录 WARN；最后再 match 查询结果，失败记录 WARN 并返回 `None` 回退词法推断。清理失败仍不阻断已取到的列，但池化连接残留/连接回收异常不再无信号。
- 保持 `txn\n        .execute_raw(` / `txn\n        .query_all_raw(` 同一事务连接的既有形状锁（3 处调用计数）与 `let snapshot_update_time` 写法不变。

### F2 备份文件头与磁盘余量错误不再折叠

- `service/sys_backup_service.rs::is_encrypted_backup_file`：`f.read(&mut head).await.unwrap_or(0)` 改为 `f.read(&mut head).await?`，IO 错误上抛由恢复/下载入口映射为 internal，防止加密备份因读取瞬态失败被误判明文。
- `service/sys_backup_service.rs::latest_backup_size_hint`：成功备份列表查询、按 id 查记录、记录缺失、`file_size` 负数/溢出全部保留 `None` 降级口径但逐分支记录 WARN（错误详情经 `fold_abs_paths` 脱敏）；`ids.first().copied()?` 仅处理真实无历史记录，不再吞 DB 错误。

### F3 调度 cron 失配自愈与重载/装载统一到安全替换语义

- `scheduler/mod.rs`：新增 `update_job_erased<'a>`（`Box::pin(self.update_job(job))`），cron 失配自愈分支改用 `sched.update_job_erased(&job).await` 并保留失败 WARN；自愈因此复用 `update_job` 的「先加新、成功后再 remove 旧，remove 失败回滚新注册并恢复旧 guid」语义，不再忽略 `remove_job` 错误后继续 add。
- `scheduler/mod.rs::reload_jobs`：改为先 `self.scheduler.remove(&guid).await`，失败 WARN 后 `continue` 且**保留** `running_jobs` 记账；摘除成功后再按原 guid 比对删除记账。`load_from_db_with` 改用 `self.update_job(&job).await`（空映射等价 `add_job`），重同步阶段若仍有摘除失败的旧记账，安全替换或回滚，不产生无人可见的孤儿旧注册。
- 形状锁同步：`cron_mismatch_check_stays_in_fire_closure` 改断言 `pub fn update_job_erased` / `sched.update_job_erased(&job).await` 且禁止 `let _ = sched.remove_job(job_id).await;`；`reload_jobs_gaps` 增加「必须先成功摘除调度器注册再清 running_jobs 记账」判定及变异正控；`reload_jobs_shape_lock_is_executed_and_falsifiable` 增加装载必须走 `update_job`、不得直接 `add_job` 的断言。

### F4 任务启停入口消除同族双注册并补测试

- `service/sys_job_service.rs::change_status`：暂停→运行分支由 `self.scheduler.add_job(&updated)` 改为 `self.scheduler.update_job(&updated)`，失败日志同步；既有形状锁改为 CAS 早于 `update_job`/`remove_job` 且禁止 `change_status` 内出现 `self.scheduler.add_job(`。
- 测试：`report_dataset_service` 新增形状锁（禁止 `.ok()?`、三条失败臂必须留痕、禁止 `let _drop_result`/`let _ = txn.commit()`）与真实 SQLite 回归 `b587_probe_columns_returns_columns_and_cleans_temp_view`（真实列名 + `sqlite_temp_master` 无 `__rs_probe_%` 残留）；`sys_backup_service` 新增形状锁与真迁移 SQLite 回归 `b587_latest_backup_size_hint_uses_latest_success_and_rejects_corrupt_size`（无历史/取最新 success/running 忽略/负体积不复用旧记录）及真文件回归 `b587_is_encrypted_backup_file_reads_magic_and_propagates_open_error`；`scheduler` 新增真实回归 `test_scheduler_update_job_erased_replaces_guid_and_keeps_old_on_failure`（更新换 guid；非法 cron 失败时旧 guid 与记账原样保留）。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::report_dataset_service::` | 20 passed、0 failed（含新增形状锁 + SQLite 探针清理回归） |
| 后端 `cargo test --lib service::sys_backup_service::` | 39 passed、0 failed（含新增形状锁 + 余量/加密头回归） |
| 后端 `cargo test --lib scheduler::` | 54 passed、0 failed（含新增类型擦除边更新/回滚回归与更新后的软/硬形状锁） |
| 后端 `cargo test --lib service::sys_job_service::` | 20 passed、0 failed（含更新后的 `change_status` 形状锁与 b573 真库回归） |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed |
| 后端 `cargo test --lib 'handler::fail_closed_guard::'` | 11 passed、0 failed |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端 `cargo doc --no-deps` | DOC_EXIT=0，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮只测变化面/影响面；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite 回归、真文件回归、服务/调度链路回归与形状锁覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 错误折叠 `.ok()?` | `\.ok\(\)\?`（`stepby-axum/src` 生产） | 数据库/文件关键路径命中两处已修复：`probe_columns_via_temp_view` 读列、`latest_backup_size_hint` 两次查询；其余为 URL/JSON/端口/日期/id/Cookie 等解析或并发闸 try_acquire 可选判定，不承担关键写读语义；`upload_config_service.rs` 仅历史注释，已复核 |
| 文件头读取折默认 | `\.read\(&mut head\).*unwrap_or\(0\)` / `is_encrypted_backup_file` | 全仓仅 `sys_backup_service.rs` 一处文件头判定；调用方恢复/下载两入口均 `map_err` 为 internal，已恢复 fail-closed 上抛；备份临时文件其它读路径均 `?`/`map_err` |
| 临时对象探针清理 | `probe_columns_via_temp_view` / `execute_raw` 结果丢弃 | 全仓探针仅此一处；explicit DROP 失败、commit 失败、读列失败均 WARN 留痕；同一事务连接 3 调用形状锁保持通过 |
| 调度注册入口 | `\.add_job\(` / `\.update_job\(` / `\.remove_job\(` / `running_jobs` | 新建任务 `sys_job_service::add_job` 的 `add_job` 仅针对新自增 job_id（无既有注册）；`edit_job`/`change_status`/`reload_jobs`/`load_from_db_with` 均走 `update_job` 安全替换；`remove_job` 与 `reload_jobs` 均先摘调度器成功再删 `running_jobs` 记账；`update_job` 失败回滚保留旧 guid 已由真实回归验证 |
| 调度失败折叠 | `let _ = .*remove_job` / `\.await\.ok\(\)\?`（`scheduler/`） | 生产调度器内仅原 cron 失配自愈命中，已改 `update_job_erased` + 失败 WARN；其余移除失败均 `if let Err` WARN 或回滚，无静默丢弃 |
| 整行旧快照回写 | `ActiveModel = ...into()` / `.update(&self.db)` | 本批未新增写路径；既有数据规则/流程定义/报表看板/Webhook/OAuth/报告服务写点已复核为 CAS 或显式列更新；本批只改失败处理与调度器内存注册，不触碰表写语义 |

## 6. 已知边界

- 本机未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件沿用已知环境边界未执行；本批以真迁移 SQLite、真文件与调度器运行时回归 + 形状锁覆盖变更链路，未使用 mock 或占位实现。
- 探针读列失败与 DROP/commit 失败 SQL 注入故障难以在真实数据库上稳定构造，采用形状锁锁定「禁止 `.ok()?`、三臂必须 WARN、DROP/commit 结果不得丢弃」+ 真实 SQLite 成功清理回归覆盖。
- 调度器底层 `remove` 失败同样难以在真实 croner 上稳定注入；通过 `update_job_erased` 真运行时失败回滚回归 + 三处形状锁（cron 失配、reload 顺序、change_status 禁 add_job）锁定结构不变量。
- 磁盘余量查询数据库失败臂采用形状锁锁定逐分支 WARN，真实迁移 SQLite 回归覆盖无历史/取最新 success/忽略 running/负体积脏数据行为；查询失败仍按原设计 fail-open 到保底余量，不阻断首次备份。
- 前端未改，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `852cc01bc0563294e59b8d7b9cb740f6639ce494`、后端 `07b276324e7bcc051ea5ce796e976a1327781a42`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `f98248b0d39f4f1cf59e09004e9d03462aee7c77` `fix(backend,b587): stop folding failures and harden scheduler resync`（4 文件 +392/−44）。
- 根仓首提交 `1be3f2fa2bc21d3697acc6f2944af51798f8536f` `docs(quality,b587): record failure folding and scheduler resync governance batch`（3 文件 +118/−1，含后端 gitlink 更新至 `f98248b0d39f4f1cf59e09004e9d03462aee7c77`）。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 后端修复提交 `f98248b0d39f4f1cf59e09004e9d03462aee7c77` 与根仓首提交 `1be3f2fa2bc21d3697acc6f2944af51798f8536f` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b587_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 164.6s、`dupdoc` 1.1s、`docdeltasynth` 6.4s、`docdelta` 0.5s、`metricsdoc` 0.7s、`docnumsynth` 1.3s、`docnum` 0.2s，共 175s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 5 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update .`（EXIT=0）：增量重提取 17/2788 个扫描文件（AST 缓存 0/51，51 个重提取），重建 46690 nodes / 96744 edges / 1734 communities；warning 为 55 个不支持扩展文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；社区标签集变化提示按 hub 重命名 250 个社区（`graphify-out` 已被 ignore）。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `f98248b0d39f4f1cf59e09004e9d03462aee7c77` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/src/scheduler/mod.rs`
- 修改：`stepby-axum/src/service/report_dataset_service.rs`
- 修改：`stepby-axum/src/service/sys_backup_service.rs`
- 修改：`stepby-axum/src/service/sys_job_service.rs`
- 新增：`docs/optimization/quality-batch-587-2026-12-17.md`
- 修改：`CHANGELOG.md`