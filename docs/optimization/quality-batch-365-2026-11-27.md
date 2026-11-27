# b365 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面测试轮（b357 全量）。
> 本轮两项：下载文件名头的**八站点单源收口**（体验缺陷）与 SQLite 恢复的
> **保留表建表行过滤**（基线预存、生产级失效，cargo test 首轮抓出）。

## 一、立项与取证

| 编号 | 缺陷 | 取证（回码） | 影响 |
| --- | --- | --- | --- |
| B365-1 | xlsx/CSV 等 8 个下载构造点只写 `Content-Disposition`，缺 `download-filename` 头 | `plugins/download.ts:29`（前端解析注释言明该头是 `filename*` 的派生值）；后端各 handler 旧形态只调 `content_disposition_header` | 分离部署（前端域名 ≠ API 域名）下 `Content-Disposition` 对 JS 不可读 ⇒ 保存名恒为兜底 `${url末段}_${时间戳}`，中文名/真实名全丢 |
| B365-2 | **SQLite 恢复功能整体失效（基线预存）** | sqlite3 ≥3.44 的 `.dump` 会写出 `CREATE TABLE IF NOT EXISTS sqlite_sequence(name,seq);`；`sqlite_sequence` 是内部保留名，`-safe`（b99 反 RCE 防线）拒绝手工创建 ⇒ 还原必然 400 "无法解析" | 任何**有自增主键且已产生数据**的库都无法恢复——`test_backup_restore_rolls_back_and_rejects_broken_dump` 在基线上即红（stash 前后对照证伪"我改的"） |
| B365-3 | **生产码扫描器的 `#[cfg(test)]` 截断语义假设失效（基线预存，结构性）** | `prod_scan::cut_at_test_attr` 把"文件中**首个**代码级 `#[cfg(test)]`"当整份文件的截断点（隐含假设：cfg(test) 只在文件尾的 `mod tests`）。全仓实存 **19 处 item 级**（fn/use/static）`#[cfg(test)]` 散布文件中部：b362 在 `sys_msg_service.rs:129` 加的函数级 cfg(test) 包装让该行之后约 3400 行生产码（6 处 `record_outbound`、`ChannelAddDto` 定义）从扫描视图静默消失；`error.rs:17` 的测试专用 `use` 让整份 `ServiceError` 只剩 16 行视图 | 出站指标锁 `every_registered_site_records_an_outcome` 与 DTO 线上名锁 `dto_field_wire_names_must_be_declared` 双双假红（侥幸报警——有锁的文件才看得见；落在无锁文件里就是**采集面静默缩小、锁假绿**）。两把锁在 stash pristine 上同样红 ⇒ 基线预存，按铁律 5 立项当轮修 |

B365-2 立项依据（用户裁决 2026-11-27，铁律 5）：基线红不是"环境噪声"，回码核实成立必须当轮修复，
不允许"后果轻不修"表述。已用 /d/tmp 独立目录实验：只剥保留表建表行，`-safe` 恢复即可通过，
且 `DELETE FROM` / `INSERT INTO sqlite_sequence` 保留 ⇒ **自动递增值不丢**。

## 二、逐项落地

### B365-1：下载头单源收口（`common/http_download.rs` + 8 站点）

- 新增 `apply_download_headers(headers, filename)`：`Content-Disposition`（ASCII 回退 + `filename*` RFC 5987）与 `download-filename`（percent-encode）**成对**写出，调用方不再可能只写一半；
- 新增 `download_filename_header`（`download-filename` 头名单源）；
- `url_encode` 收编 `common_handler.rs` 的副本（此前两份实现并存）；
- 8 个构造点全部接线：`audit/handler.rs`、`common/excel.rs`、`op_recording_handler.rs`、`sys_backup_handler.rs`、`sys_oper_log_handler.rs`、`sys_user_handler.rs`、`tool_gen_handler.rs`×2、`common_handler.rs`；
- 形状锁 `content_disposition_is_built_only_by_this_module` needle 改 `http_download::`（旧 needle 钉具体函数名，8 站点改走 `apply_download_headers` 后不再命中——扫描刀口随实现演进同步）。

### B365-2：SQLite 恢复保留表过滤（`service/sys_backup_service.rs`）

- 新增 `is_reserved_table_create_line`：前缀判据（`create table [if not exists] sqlite_sequence`）——刻意不用全字面，不同 CLI 版本列清单措辞可能变，**只要对象是保留表就剥**；
- 新增 `write_filtered_dump(dump: PathBuf, out: PathBuf)`：`spawn_blocking` 内**流式行拷贝**（`read_until(b'\n')` 行缓冲，不把整个 dump 读进内存；对非 UTF-8 字节二进制安全——`lines()` 遇非法 UTF-8 会整体失败）；owned 参数满足 `spawn_blocking` 的 `Send + 'static`；
- `restore_sqlite_from_dump` 接线：stdin 喂**过滤后**的 dump（原 b99 方案不变：不经点命令解析、`-safe` 禁点命令、Backup API 原子替换）；
- 过滤输入路径改为 `temp` + `".filtered.sql"`（实现期自纠：独立 uuid 命名会被 `cleanup_sqlite_temp` 的后缀清理漏删）；`cleanup_sqlite_temp` / `sweep_stale_restore_temps` 同步增加 `.filtered.sql` 后缀。

### B365-3：扫描器截断语义结构修复（`common/prod_scan.rs`）

- `cut_at_test_attr` 升级为双语义：**mod 边界截断**（`#[cfg(test)]` 同行或前瞻非空非注释行是 `mod` 声明 ⇒ 截到属性前，既有行为不变）+ **item 级剥除**（fn/use/static/… ⇒ 剥掉属性行与 item 本体，其后生产码照常保留）；
- 剥除终点：fn 按花括号平衡归零、无花括号 item（use/static/const）按 `;` 行——统一判据天然覆盖（fn 体 `opened` 守卫下语句分号不触发、无体 `fn f();` 两种都命中）；计数在 `masked_body_source` **掩码视图**上做（逐字节等长，字符串语料/char/注释不造深度；19 处 item 实测无 raw string，不触其已知局限）；500 行硬上限防失控（宁可由形状锁报红可见，不静默吞码）；
- 修后真实回响：outbound_client.rs 视图恢复完整——`real_files_keep_their_production_body` 的构造点计数经历 2→3→2（第 3 处是测试辅助语料字符串，第一版"只不截"实现里冒充生产构造点，剥除语义后回归 2），既有对账用例钉住正确值；
- 新增活性单测 `item_level_cfg_test_does_not_cut_the_file`：item 剥除 + mod 截断 + 字符串 `"{}"` 不造深度 + 同行形态 + 属性接属性接 mod，双向钉死。

方案取舍（铁律 4，两案比较）：候选 B"把 19 处 item 级测试辅助 fn 搬进各自 mod tests"——对 `pub fn test_instance()` 类**跨文件测试辅助**不可行（搬到本文件 tests mod 后其他文件的测试看不见），且不阻止未来再犯；取"结构上不可再犯"的 C（扫描器语义升级），搬迁为零。

## 三、同类横向检索（铁律 3，逐维）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | `attachment;` 生产构造点 | grep 全 src（剔 `http_download.rs` 本体与测试）**零命中** | 8 站点收口后无残留裸构造 |
| 同一入口 | `download-filename` 消费方 | 前端 `plugins/download.ts` 单点解析（zip/png 分支同源） | 修后端一处全链生效 |
| 同一渲染分支 | 下载导出族 | 导出（excel/csv/pdf）、备份文件、录像、代码生成预览 | 全部在 8 站点清单内 |
| 共享工具调用方 | `apply_download_headers` / `url_encode` | 单源于 `http_download.rs`；`common_handler` 副本已收编 | 无第二个实现 |
| B365-2 同型缺陷 | `sqlite_sequence` 其余引用 | dump 侧 `DELETE/INSERT` 保留（递增值不丢）；`-safe` 只拦**建表** | 过滤粒度最小化 |

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 目标用例 | `cargo test --lib sys_backup` | **14/0**（含基线红的 `test_backup_restore_rolls_back_and_rejects_broken_dump` 转绿） |
| 变化面 | `cargo test --lib download / http_download / gen / audit / recording` | 14+8+38+46+60 全绿 |
| 扫描器 | `cargo test --lib prod_scan` | **19/0**（含新活性用例；`real_files_keep_their_production_body` 的 outbound_client 构造点计数经 2→3→2 收敛回正确值 2） |
| 假红锁 | `every_registered_site_records_an_outcome` / `dto_field_wire_names_must_be_declared` / `raw_sql_decoding_must_not_fold_errors` | 全部转绿（第三个是 B365-3 的真实回响：`dataset_scope.rs` 消费面恢复后补登记 `RAW_CELL_WIRING` 16→17，对账腿从长期假绿转真绿） |
| 全量 | `cargo test --lib`（2727 用例） | 全绿 |
| 编译 | `cargo check --lib --tests`、`cargo clippy --lib --tests -- -D warnings`、`cargo fmt --check` | 绿 |
| 门禁 | docgate / docdelta / docnum / mdtable / heading / dupdoc / eolcheck 等 | 绿 |

**变异实证（铁律）**：
- B365-2：把 `is_reserved_table_create_line` 临时改为恒 `false` ⇒ `test_backup_restore_rolls_back_and_rejects_broken_dump` **立即转红**（0 passed; 1 failed）——证明转绿来自过滤逻辑而非用例自身松动。精确反向替换还原后复绿（未用 git checkout）。
- B365-3：剥除语义由合成源码活性用例双向钉死（item 剥除 + mod 截断 + 字符语料不造深度 + 同行形态）；真实树上"恢复的视图抓出漏登记"本身就是活性证明（修前假绿三十年无人知，修后第一轮全量就红了一条对账腿）。

## 五、探针（避免下轮重复立项）

- `write_filtered_dump` 为 async 包装 `spawn_blocking`：还原已在后台线程池跑 SQL，IO 过滤同样不占 runtime 线程；
- 过滤只剥**建表行**，`DELETE FROM sqlite_sequence` / `INSERT INTO` 保留——递增值语义实测无回退；
- 前端 `plugins/download.ts` 对缺头/空串/畸形 percent 已有兜底用例（download.test.ts 5 条），本轮后端补齐后兜底路径降为纯防御；
- B365-3 修后 `error.rs` / `metrics.rs` / `permission.rs` / `http_status.rs` / `slow.rs` 等文件的生产视图恢复完整——本轮全量 libtest 只多红了一条对账腿（已补登记），说明其余视图恢复没有新的形态冲突；后续若在依赖这些文件的锁上遇到新红，先怀疑"视图恢复后真形态首次可见"，再查代码本身；
- b140 记录的"`mod tests` 之后还有生产码"既有限制（sys_job_service.rs 1061-1241）不受本轮影响：mod 边界截断语义保持原样，那条限制的既有用例继续钉住。

## 六、终态

- 提交：axum 子仓（12 文件：b365 两项 + prod_scan/api_contract_guard）+ 根仓（台账/CHANGELOG/submodule 指针）。
- 悬挂审计：提交后复核，lint-staged 备份 WIP 按既有流程树哈希归档核销。
