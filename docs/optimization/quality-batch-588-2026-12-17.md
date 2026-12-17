# 质量批次 b588 — IP 库更新热加载一致性、阻塞 IO 与错误折叠治理

- 日期：2026-12-17
- 起点：根 `bb6942de25e808897d86ef9633ee8b710919a672` / 后端 `f98248b0d39f4f1cf59e09004e9d03462aee7c77` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b587 终态）
- 性质：P1/P2 可靠性/阻塞治理/安全脱敏/UX 防重入治理（IP 库更新校验与热加载二次读盘且失败仍报成功、文件探测错误折叠、陈旧备份/临时文件与恢复语义、async 上下文同步读盘与 stat、路径日志脱敏、页面连点重入）

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/ip_location_service.rs::update_now` | 校验阶段在 async 上下文直接同步 `maxminddb::Reader::open_readfile(&temp_path)` 整读 mmdb；rename 之后又调用同步 `self.ip_locator.reload(&mmdb_path)` 二次读盘，失败只打 `tracing::error!` 并明确「不返回错误」，随后仍返回 `UpdateResult { success: true }` 与「IP 库更新成功」。结果：界面与定时任务日志显示成功，但运行态仍服务旧库直到重启。 | 确认真实缺陷（P1 一致性/可靠性/性能） |
| `service/ip_location_service.rs::update_now` 文件替换段 | 旧文件存在性、失败恢复前的备份存在性、更新后清理备份存在性三处都用 `tokio::fs::try_exists(...).await.unwrap_or(false)` 把探测失败折成「不存在」；旧文件备份前不清陈旧 `.bak`（Windows rename 目标已存在会失败）；替换失败恢复时未区分「本次是否真的备份过旧文件」，陈旧 `.bak` 可能被误恢复成正式库；失败分支不清理 `.tmp`；任何错误串直接拼 `temp_path`/`mmdb_path` 绝对路径。 | 确认真实缺陷（P2 可靠性/清理/脱敏） |
| `service/ip_location_service.rs::reload` 与 `utils/ip_location.rs::reload` | `reload_xdb` 已有注释与 `spawn_blocking` 移出 Tokio worker，但体积更大的 mmdb 手动热加载 `reload` 仍在 async 上下文同步整读文件；`IpLocator::reload` 失败路径的 Reader 装载无法仅靠重读自证一致。 | 确认真实缺陷（P2 阻塞/可靠性，同文件同族遗漏） |
| `handler/ip_location_handler.rs::reload` / `reload_xdb` | async handler 用 `std::path::Path::new(&path).exists()` 同步 stat；WARN 日志直接 `path = %mmdb_path` / `%xdb_path` 输出绝对路径；探测失败无独立分支。 | 确认真实缺陷（P2 阻塞/脱敏/错误折叠） |
| `utils/xdb_reader.rs::from_file` | `std::fs::read(path).ok()?` 把权限/IO 读失败与格式错误折成同一条无因 `None`，只留下游通用「文件不存在或格式错误」。 | 确认真实缺陷（P2 可观测性/错误折叠） |
| 前端 `views/monitor/ip-location/index.vue::handleRefresh` / `confirmUpdate` | 两处只有 `refreshing.value = true` / `updating.value = true`，缺少首个 await 前的同步 `if (...value) return`；按钮 `:loading` 要等下一次渲染才置位。连点刷新会并行发两轮状态+配置请求并可能旧响应覆盖新响应；连点立即更新会重复发下载更新，第二次被后端更新锁拒绝并弹错。同页 `submitConfig` 已有 `if (saving.value) return`。 | 确认真实缺陷（P2 并发/UX，同页同族遗漏） |
| 同族横向排查 | 全仓生产 `try_exists(...).await.unwrap_or(false)` 仅命中本文件 3 处；async handler 内同步 `Path::new(...).exists()` 仅命中本文件 2 处；`ip_location` 全链路 `spawn_blocking` 仅 `reload_xdb`、`get_status` metadata、`old_size` 与 tar 解压，`reload`/更新校验遗漏；`monitor_log_handler`、`storage/local` 等文件 IO 已在 `spawn_blocking`；`xdb_reader` 是 `.ok()?` 折叠命中点。 | 同族缺陷命中 3 类 5 处调用面，已一并收口 |
| 文档与形状锁 | `utils::ip_location` 既有 `test_reload_function` 钉住 reload 错误只带文件名；`ip_location_service` 既有 b584 形状锁只看配置保存；无锁约束「更新单次装载、替换后不得二次读盘、探测不得折 false」。 | 需新增形状锁与真文件回归锁定结构不变量 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在热加载失败时改打 WARN/返回 `success=false` | 保留校验时一次读盘、rename 后 `reload` 二次读盘；失败仅改结果标记 | 不采用：仍需二次同步读盘并在 async 上下文阻塞；前端当前忽略 `res.data.success`、调度器只看 `Ok`，失败标记仍容易被读成成功；磁盘与运行态分裂窗口仍在 |
| B. 更新前先把新 Reader 换入运行态再 rename 文件 | 先装载并 `store` 新 Reader，再替换磁盘文件 | 不采用：文件替换失败会留下「运行态新库、磁盘旧库」的反向分裂，重启回退且失败回滚语义不可控 |
| C. 阻塞池单次装载 Reader → 落盘原子替换 → 用同一 Reader 原子替换运行态 + 文件替换助手 + 异步探测/路径脱敏 + 前端同步占闸（采用） | 校验与装载合并到一次 `spawn_blocking`，产出 `Reader<Vec<u8>>`；文件替换抽成 `swap_in_mmdb_file`（显式 match `try_exists`、清陈旧备份、仅备份过才恢复、失败清理 temp、错误仅文件名）；`replace_reader` 无 IO 不可失败，在 rename 成功后立即装入同一个 Reader；手动 `reload` 走 `spawn_blocking`；handler 改 `tokio::fs::try_exists` 并日志脱敏；`XdbReader` 读错留 WARN；前端两处补同步占闸并补 vitest 双击回归 | **采用**：磁盘替换失败时运行态保持旧库，替换成功时运行态必已装入同一已校验 Reader，「文件已更新但热加载失败仍报成功」结构上不可达；同步 IO 全部移出 async 上下文；错误与日志只暴露文件名；前端连点只发一次请求 |

## 3. 落地（`stepby-axum` 4 文件 + `stepby-vue` 2 文件 + 根仓台账/CHANGELOG）

### F1 更新链路单次装载 Reader 并对齐磁盘/运行态

- `service/ip_location_service.rs::update_now`：校验改为 `spawn_blocking` 内调用 `IpLocator::load_reader(&temp_path)`，一次读取同时完成校验与装载并产出 `Reader<Vec<u8>>`；落盘由 `Self::swap_in_mmdb_file(&mmdb_path, &temp_path).await?` 完成后，调用 `self.ip_locator.replace_reader(loaded_reader)` 原子替换运行态（无 IO、不会失败），删除原先 rename 后 `self.ip_locator.reload(&mmdb_path)` 二次读盘与「失败不返回错误」分支。校验任务 join 失败、非法文件、写入失败都走显式清理并上抛，错误文案仅带文件名。
- `utils/ip_location.rs`：抽出共享 `pub(crate) fn file_label`（`IpLocator` 与 service/handler 共用），新增 `IpLocator::load_reader`（错误折叠绝对路径并只保留文件标签）与 `pub(crate) fn replace_reader`；`IpLocator::reload` 改为 `load_reader → replace_reader` 单一路径。

### F2 文件替换助手收口探测折叠、陈旧备份、恢复与清理

- `service/ip_location_service.rs::swap_in_mmdb_file`：`try_exists` 三处全部改为显式 `match`，探测失败上抛并清理 `.tmp`；旧文件存在时先检查/清理上次残留 `.bak` 再 rename（Windows 兼容）；替换失败仅在 `had_existing` 时恢复备份，失败日志用文件名标签与 `io_error_detail`（`fold_abs_paths`）脱敏；任何失败分支清理 `.tmp`；成功清理备份失败只 WARN 不影响主流程。新增 `cleanup_mmdb_temp_file` 与 `io_error_detail` 辅助函数。

### F3 热加载/探测非阻塞与路径脱敏

- `service/ip_location_service.rs::reload`：改为 `spawn_blocking` 包装 `ip_locator.reload(&mmdb_path)`，与 `reload_xdb` 同口径，不再在 async 上下文整读 mmdb。
- `handler/ip_location_handler.rs::reload` / `reload_xdb`：同步 `Path::new(...).exists()` 改为 `tokio::fs::try_exists(...).await`，明确区分「不存在 ⇒ 400」与「探测失败 ⇒ 500」；WARN 日志改用 `file = %file_label(...)` 且错误经 `fold_abs_paths` 脱敏。
- `utils/xdb_reader.rs::from_file`：`std::fs::read(path).ok()?` 改为 `match`，读失败留 WARN（文件名 + 折叠错误）后返回 `None`，与格式错误分支可区分。

### F4 前端刷新/立即更新同步占闸

- `stepby-vue/src/views/monitor/ip-location/index.vue`：`handleRefresh` 首行补 `if (refreshing.value) return`，`confirmUpdate` 首行补 `if (updating.value) return`，均在首个 await 与写闸之前挡住第二次点击；不改接口与成功提示行为。
- 测试：后端新增 `b588_ip_location_update_reload_are_blocking_single_load_and_sanitized` 形状锁（装载在 `spawn_blocking` 内且先于文件替换、替换后调用 `replace_reader`、禁止 update_now 内 `self.ip_locator.reload(` 与 `try_exists`、手动 reload 走 `spawn_blocking`、生产码禁止 `.await.unwrap_or(false)`、handler 两处异步探测且日志只用 `file_label`）与真文件回归 `b588_swap_in_mmdb_file_handles_backup_restore_and_sanitized_errors`（陈旧 `.bak` 清理、首次安装、失败恢复旧库且错误不含绝对路径、无旧库时不误恢复陈旧 `.bak`）；`utils/ip_location` 新增 `test_load_reader_errors_are_sanitized`（缺失/非法文件错误含文件名不含目录）；前端新增 2 条 vitest 回归（刷新连点只发一轮请求、立即更新确认连点只发一次请求）。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::ip_location_service::` | 14 passed、0 failed（含新增形状锁与文件替换回归） |
| 后端 `cargo test --lib utils::ip_location::` | 8 passed、0 failed（含新增 load_reader 脱敏回归） |
| 后端 `cargo test --lib handler::ip_location_handler::` | 4 passed、0 failed |
| 后端 `cargo test --lib utils::xdb_reader::` | 6 passed、0 failed |
| 后端 `cargo test --lib handler::api_contract_guard::` | 24 passed、0 failed |
| 后端 `cargo test --lib handler::fail_closed_guard::` | 11 passed、0 failed |
| 后端宽过滤 `cargo test --lib ip_location` | 27 个单元测试通过；7 个依赖 `TestContext` 的集成用例因本机 Redis 6379 不可达失败（沿已知环境边界，未计入变更面通过数） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端 `cargo doc --no-deps` | DOC_EXIT=0，零 warning |
| 前端 `npx vitest run src/views/monitor/ip-location/ipLocationPage.test.ts` | 10 passed（含新增 2 条防重入回归） |
| 前端 `npx eslint src/views/monitor/ip-location/index.vue src/views/monitor/ip-location/ipLocationPage.test.ts` 与 `npm run lint` | 均 EXIT=0，零 warning |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run build:prod` | EXIT=0（3678 modules transformed，产物压缩完成） |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 文件探测失败折 false | `try_exists\([^)]*\)\.await\.unwrap_or` / `\.await\.unwrap_or\(false\)`（`stepby-axum/src` 生产） | 全仓仅 `ip_location_service.rs` 3 处命中，已全部改为显式 `match` 并纳入形状锁；其它生产 `.unwrap_or(false)` 均为配置/解析/可选字段判定，不承担关键文件写读语义 |
| async handler 同步 stat | `Path::new\(...\)\.exists\(\)`（`stepby-axum/src/handler` 生产） | 仅 `ip_location_handler.rs::reload`/`reload_xdb` 2 处命中，已改 `tokio::fs::try_exists`；同仓日志/存储读文件路径（`monitor_log_handler`、`storage/local`）已在 `spawn_blocking` |
| mmdb 装载/热加载入口 | `Reader::open_readfile` / `IpLocator::reload` / `load_reader` / `replace_reader` | 全仓 mmdb 读取收口到 `IpLocator::new`（启动）、`load_reader`（更新单次装载/手动 reload）与 `replace_reader`（无 IO 原子替换）；`update_now` 不再残留二次读盘与吞错分支 |
| 绝对路径进日志/错误 | `path = %` / `temp_path` / `backup_path` / `mmdb_path` 日志拼接（ip_location 链路） | 更新失败文案、替换失败日志、备份清理告警、handler 两处 WARN 全部改用 `file_label` 或 `io_error_detail`（`fold_abs_paths`）；`get_status` 返回给状态页的路径字段为既有协议，不属于日志/错误响应 |
| 前端忙碌闸同页一致 | `if (saving.value) return` / `if (updating.value) return` / `if (refreshing.value) return`（`views/monitor/ip-location/index.vue`） | 同页 `submitConfig` 原有 `saving` 同步闸；本批补齐 `handleRefresh`/`confirmUpdate`，与其它管理页（tenant/dataRule/webHook 等）既定同步占闸范式一致；两处 `:loading` 绑定保留 |
| `std::fs::read` 折叠为 `None` | `std::fs::read\(path\)\.ok\(\)\?`（`utils/xdb_reader.rs`） | 仅此一处命中，已改显式 `match` 留 WARN；`XdbReader::from_file` 仍返回 `Option` 保持调用方降级语义不变 |

## 6. 已知边界

- 本机未启动 Redis 6379，宽过滤 `ip_location` 命中的 7 个 `TestContext` 集成用例沿用已知环境边界未执行；本批以真文件回归、单测与形状锁覆盖变更链路，未使用 mock 或占位实现。
- `update_now` 的真实远端下载（MaxMind/P3TERX 网络）不在本机单测中执行；更新链路一致性通过「阻塞池单次 `load_reader` + 落盘助手 + 无 IO `replace_reader`」形状锁与 `swap_in_mmdb_file` 真文件多分支回归覆盖，`load_reader` 缺失/非法文件错误脱敏由单测覆盖。
- 运行态 Reader 成功替换路径需要合法 mmdb fixture（仓库未内置 `.mmdb` 二进制），通过 `replace_reader` 不触碰文件系统、`load_reader` 产出类型与调用顺序形状锁证明；`IpLocator::reload` 既有缺失文件失败与 `is_loaded` 行为回归保持通过。
- 前端仅改 `ip-location` 页面防重入与对应页面测试；全量前端构建/类型检查/lint 已执行通过，未改动其它页面与接口类型。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `bb6942de25e808897d86ef9633ee8b710919a672`、后端 `f98248b0d39f4f1cf59e09004e9d03462aee7c77`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `8c3583473ef100e683c5e3da96fbfc0137e9ecf6` `fix(backend,b588): make IP db update atomic and non-blocking`（4 文件 +489/−77）。
- 前端提交 `3593ab3367d6d661bc7050706eac8f44a63b6433` `fix(frontend,b588): guard IP location refresh and update reentry`（2 文件 +70/−0）。
- 根仓首提交 `bd0681b2873530d76e0b27a11da97a47cbd5571d` `docs(quality,b588): record IP db reload and reentry governance batch`（4 文件 +125/−2，含后端 gitlink 更新至 `8c3583473ef100e683c5e3da96fbfc0137e9ecf6`、前端 gitlink 更新至 `3593ab3367d6d661bc7050706eac8f44a63b6433`）。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 后端修复提交 `8c3583473ef100e683c5e3da96fbfc0137e9ecf6`、前端修复提交 `3593ab3367d6d661bc7050706eac8f44a63b6433` 与根仓首提交 `bd0681b2873530d76e0b27a11da97a47cbd5571d` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- `python scripts/run-gates.py --only doc --log _b588_docgate.log`：**PASS 7 / FAIL 0 / UNRUN 0（174s）**；`docgate` 163.9s、`dupdoc` 0.9s、`docdeltasynth` 6.3s、`docdelta` 0.6s、`metricsdoc` 0.7s、`docnumsynth` 1.3s、`docnum` 0.2s；`docdelta` 采集面为 1 份未提交 .md（新增 3 行 / 删除 2 行），R1 缺失标题 0 处、R2 无出处抄本 0 处。
- `graphify update .`：EXIT=0；增量重提取 19/2789 文件，AST 缓存 0/52（52 全量提取），重建后 46717 nodes / 96807 edges / 1700 communities，376 保存标签保留、按 hub 重命名 265 个社区，curated graph 已备份到 `2026-12-17/`；2 个 `.sql` 因未安装 `tree_sitter_sql` 未入图（既有依赖告警）。
- 悬挂审计：首检发现前端提交 `3593ab3` 时 lint-staged 留下备份 `ff5691dffb6c88a79dd6f9c130efe478dc378a0d`（唯一新增 1 枚 ⇒ EXIT=1）。树级定性：其 `^{tree}=e27e432a7324e7f794669f7ac0605a2d6597fadc` 与提交后 `HEAD^{tree}=cf1c8b69467c3ab19b9e16cd9ba3c37ef593d225` 仅差 `ipLocationPage.test.ts` 的 prettier 折叠（`git diff --numstat` 1 增 3 删，一行 `find(...)` 由三行折成一行，语义与内容已全部落地，无独有内容）。处置：`git commit-tree HEAD^{tree} -p 56badd86a5bda98b129e0e39611efcb5a4d492ab -p ff5691dffb6c88a79dd6f9c130efe478dc378a0d` 生成归档包装 `14dd443ff3a7e9f5b7c68f8345fdb8e19db7a483`，`refs/archive/lint-staged-backups` 前移，旧 tip 与本枚 `merge-base --is-ancestor` 均 EXIT=0；证据写入基线 `dispositions` 后 `python scripts/dangling_audit.py --update-baseline` 自动并集登记 `archived`（375 → 376 枚，EXIT=0）；复跑三仓审计 EXIT=0：不可达提交根仓 11 / 后端 6 / 前端 26 共 43 枚（均为既有基线内），归档引用覆盖 376 枚逐枚 `rev-list` 核对，`✅ 无新增不可达提交`。
- 11 项手工守卫复跑：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py` 均 EXIT=0。
- 收尾提交前状态：后端、前端工作树 clean；根仓待提交 `docs/optimization/quality-batch-588-2026-12-17.md`（收尾记录回填）与 `docs/optimization/dangling-audit-baseline.json`（归档登记），根仓 gitlink 已指向后端 `8c3583473ef100e683c5e3da96fbfc0137e9ecf6`、前端 `3593ab3367d6d661bc7050706eac8f44a63b6433`。

## 8. 文件清单

- 修改：`stepby-axum/src/handler/ip_location_handler.rs`
- 修改：`stepby-axum/src/service/ip_location_service.rs`
- 修改：`stepby-axum/src/utils/ip_location.rs`
- 修改：`stepby-axum/src/utils/xdb_reader.rs`
- 修改：`stepby-vue/src/views/monitor/ip-location/index.vue`
- 修改：`stepby-vue/src/views/monitor/ip-location/ipLocationPage.test.ts`
- 新增：`docs/optimization/quality-batch-588-2026-12-17.md`
- 修改：`CHANGELOG.md`