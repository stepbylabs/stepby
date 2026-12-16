# 质量批次 b532 — 挂载点精确匹配余量探针、CSV 公式 LF 前缀对齐、空前缀缓存失效防护

- 日期：2026-12-16
- 起点：根 `2748bcf4a482c9cbed0d17d99c8e917d3ce2d11e` / 前端 `fb3e1d56d3a2684987e74c9f967fbb52c5c42441` / 后端 `76f98cadc4d4b78f37272a37b88c976b720f0ef2`（三仓 clean）
- 性质：跨前后端三处边界缺陷（磁盘余量探针在目标路径恰为挂载点时取错分区、前端 CSV 导出漏掉 LF 危险前缀、前缀失效工具对空前缀退化为全清；P1/P2 安全与可靠性）

## 1. 扫描取证

本轮覆盖后端存储/调度/通用工具模块（`common/disk_space.rs`、`log_file.rs`、`http_download.rs`、`upload_scan.rs`、`page.rs`、`query_norm.rs`、`soft_delete_*.rs`、`contact.rs`、`cron_compat.rs`、`session_owner.rs`、`token_binding.rs`、`ws_queue.rs`）与前端通用工具（`csv.ts`、`apiCache.ts`、`stepby.ts`、`webStorage.ts`、`tableColumnPersist.ts`、`permission.ts`、`validate.ts`、`phone.ts`、`dict.ts`、`clone.ts`、`redirect.ts`、`navigation.ts`、`auth.ts`、`errorHub.ts` 等），并做跨端同口径对照：

| 扫描面 | 结果 | 判定 |
| ---------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 后端 `common/disk_space.rs::mount_prefix_matches` | 挂载点前缀匹配要求挂载串以 `/` 或 `\` 结尾，或 `probe_key` 在挂载串长度处还有分隔符；当目标路径**恰好等于**非根挂载点本身（如 `/data`）时两者都不成立，返回 false，被漏配到 `/` 根分区余量 | 确认真实缺陷（P2）：`/data` 与 `/` 分属不同分区（容器/独立数据盘常见）时，备份余量闸拿根盘余量判定；数据盘将满时误放行写满，或根盘小而数据盘大时误拦合法备份 |
| 前端 `utils/csv.ts::DANGEROUS_PREFIX` | 危险起始字符正则只含 `= + - @ 制表符 CR`，漏掉 `LF`；后端 `audit::handler::csv_escape` 已在 b317 F1 补入 `\n`，两侧注释都声称“同口径/六类一致” | 确认真实缺陷（P1 安全）：AI 查询结果前端导出 CSV 时，以换行开头的单元格不加前缀单引号，与后端导出防护分叉，存在公式注入绕过面 |
| 前端 `utils/apiCache.ts::invalidateByPrefix` | 空前缀 `''` 满足所有 key 的 `startsWith('')`，会删除全部缓存与全部在途 pending，并递增全局 `sessionEpoch` 令所有在途请求失去回写资格，等价一次隐式 `clearAllApiCache` | 确认真实缺陷（P2）：前缀参数为空/脏值时把局部失效放大成全站缓存清空，且调用方无感；显式全清应走 `clearAllApiCache` |
| 其余后端模块与前端工具 | 逐项复核日期/文件头/上传扫描/分页/软删除/清洗与前端权限、校验、字典、存储、布局快照等 | 未发现新的确定缺陷，不改动 |

## 2. 缺陷取证

- 后端余量探针：`free_bytes_for` 先把路径规范化为 `probe_key`，再在全部挂载点中按最长前缀选匹配项。旧 `mount_prefix_matches("/data", "/data")` 因 `/data` 不 ends_with 分隔符，随后 `probe_key.as_bytes().get(6)` 越界返回 `None`，判定不匹配；只剩 `/` 匹配（`/` 以分隔符结尾）。若备份目录配置为独立挂载点根目录（如 `/mnt/backup`、`/data`），余量检查查询的是根分区可用空间：根盘空闲 100GB、数据盘空闲 100MB 时 `headroom_is_sufficient` 误判为够，备份写到 ENOSPC；反之误拒。`sys_backup_service::disk_headroom_wiring_tests` 已通过 `free_bytes_for` 接入两条备份写入口，缺陷会作用到真实备份链路。
- 前端 CSV 导出：`views/ai/panel/index.vue` 的“导出 CSV”直接调用 `csvEscape` 拼行。旧正则漏 `\n` 时，单元格 `"\n=HYPERLINK(\"...\")"` 输出带外层双引号但内部不以 `'` 中和，部分表格软件会把引号内的 LF 后公式当活动内容；后端审计变更导出对同一输入已输出 `"'\n..."`（b317 F1 已修复），两端口径分叉也让“与后端同源”的注释失真。
- 前端缓存前缀：当前唯一生产调用点 `api/system/config.ts` 传常量 `system:config:configKey:`，但 `invalidateByPrefix` 是导出通用入口，页面配置与调用方动态拼接前缀时可能得到空串或 `undefined`；一旦发生即清空全部 `cachedApi` 条目与在途请求并推进代次，其他模块正常预热/在途结果全部失效（用户侧表现为整站短时重复请求、详情页缓存被误清），且返回值 void 无任何信号。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ---------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 磁盘挂载匹配改成 `Path::starts_with` | 用 `Path` 组件比较 | 不采用：现有匹配键已统一 Windows verbatim 前缀/大小写与分隔符，改成 Path 需在全平台重做归一，破坏既有归一逻辑；缺口只是精确相等未覆盖 |
| B. `mount_prefix_matches` 在越界检查前补 `probe_key == mount_key_str ⇒ true`（采用） | 精确路径是挂载点本身；其余仍按路径段边界判定 | **采用**：最小改动、保持 `/database` 不被 `/data` 误匹配、嵌套挂载点仍取最长前缀，现有 7 项判据不回归 |
| C. 余量探针失败时跳过检查/默认放行 | 无法确定挂载点就放行 | 不采用：与 b420 fail-open 仅限“量不出来”的边界混淆；精确挂载点是可判定的真实分区，跳过会让数据盘写满风险保留 |
| D. 前端 CSV 仅在 `csvEscape` 里特殊判断 `\n` 开头加引号 | 不改危险前缀表 | 不采用：换行仍在双引号内，与后端 b317 的“前缀单引号在引号内”口径不一致，且后续新增危险前缀仍会漏 |
| E. 危险前缀表补 `\n` 与后端七类逐字对齐（采用） | `DANGEROUS_PREFIX` 增加 LF，继续走“先中和再 RFC 4180 加引号”单链 | **采用**：与后端 `neutralize_formula + csv_escape` 同序同集合，现有数字豁免与逗号/引号规则不受影响 |
| F. `invalidateByPrefix` 空前缀转调 `clearAllApiCache` | 保留显式全清的语义 | 不采用：前缀空值是调用契约破坏而非“想清空全部”，静默全清会让一次局部配置刷新清掉全站预热缓存；显式清空已有唯一入口 |
| G. `invalidateByPrefix` 拒绝非字符串/空前缀并直接 return（采用） | 不触碰缓存、不递增代次、不抛错 | **采用**：与 b531 `webStorage.removeByPrefix` 同口径；调用方局部失效不受影响，契约破坏时保持幂等无副作用 |

## 4. 落地

### F1 挂载点精确匹配（后端 `disk_space.rs`）

- `mount_prefix_matches` 在 `starts_with` 通过后先判 `probe_key == mount_key_str` 返回 true，再走原有分隔符边界与最长前缀筛选。
- 新增单测 `exact_mount_point_is_matched_and_wins_over_parent_mount`：`/data` 精确命中、`/` 仍命中、`/database` 不误命中，`/` 与 `/data` 两种顺序均选 `/data`，嵌套 `/data/backups` 取 `3`。

### F2 CSV 危险前缀补 LF（前端 `csv.ts`）

- `DANGEROUS_PREFIX` 由 `/^[=+\-@\t\r]/` 改为 `/^[=+\-@\t\r\n]/`，与后端 `audit::handler::csv_escape` 的七类危险起始字符集合一致；注释同步为含 CR/LF。
- `csv.test.ts` 参数化列表增加 `\n=1+1`，并新增精确断言：`csvEscape('\n=1+1')` 为 `"'\n=1+1"`、`csvEscape('\ncmd')` 为 `"'\ncmd"`。

### F3 空前缀缓存失效防护（前端 `apiCache.ts`）

- `invalidateByPrefix` 入口对非字符串或 `length === 0` 直接 return，不递增 `sessionEpoch`、不删除缓存/在途项；正常前缀仍先递增代次再删除命中缓存与 pending。
- `apiCache.test.ts` 新增用例：已有两个缓存键在 `invalidateByPrefix('')` / `invalidateByPrefix(undefined)` 后仍命中（请求函数各只调用 1 次），且空前缀调用期间的在途请求仍能写入缓存供后续命中（证明代次未被误递增）。

## 5. 验证

| 命令 | 结果 |
| ---------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| 后端 `cargo fmt` / `cargo fmt -- --check` | PASS |
| 后端 `cargo test --lib disk_space` | **8 passed**（新增 1 条精确挂载点判据，原 7 条全过） |
| 后端影响面 `cargo test --lib sys_backup_service` | **29 passed**（含 `disk_headroom_wiring_tests` 两条余量闸接线测试） |
| 后端 `cargo check --lib` 与 `cargo clippy --lib -- -D warnings` | 均 EXIT=0，零 warning |
| 前端变化面 `npx vitest run src/utils/csv.test.ts src/utils/apiCache.test.ts` | **2 files / 42 tests passed**（csv 15、apiCache 27） |
| 前端影响面 `npx vitest run src/store/modules/user.test.ts` | **1 file / 23 tests passed**（登出/换会话清缓存调用链） |
| 前端 `npx eslint` 改动 4 文件 | EXIT=0 |
| 前端 `npx prettier --check` 改动 4 文件 | PASS（首次检查 csv.test.ts 有格式提示，`prettier --write` 后复检通过） |
| 前端提交钩子 lint-staged | PASS（eslint --fix、prettier --write） |
| 文档门禁与 11 把手工守卫 | 结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 挂载点/余量探针 | 后端 `mount_prefix`、`free_bytes_for`、`pick_most_specific_mount` 全仓检索 | 仅 `common/disk_space.rs` 一处定义，唯一生产消费为 `service/sys_backup_service.rs` 的余量闸；修复后 29 项备份服务测试全过，其他分区/磁盘检查无第二份前缀匹配实现。 |
| CSV 公式注入 | 前端 `DANGEROUS_PREFIX`、`csvEscape`、`utils/csv` 与后端 `neutralize_formula`、`is_plain_number` 跨端检索 | 前端生产调用仅 `views/ai/panel/index.vue` 的导出 CSV，已随 `csvEscape` 修复覆盖；后端 `audit::handler::csv_escape` 已含 `\n` 且测试覆盖；两端数字豁免均为有限 f64 同口径，未发现第三处 CSV 转义实现。 |
| 前缀失效/删除 | 前端 `ByPrefix`、`startsWith(prefix)`、`removeByPrefix` 全仓检索 | `apiCache.invalidateByPrefix` 已加空/非字符串闸；`webStorage.removeByPrefix` 已在 b531 加同口径闸；`cookieConsent.ts` 仅按固定 cookie 名单过滤；`tableColumnPersist.ts::siblingKeys` 以 `routePath#` 构造前缀且只读筛选不删除；`opRecordingCapture.ts` 仅固定路径前缀排除。未发现其他“空前缀命中全量”的破坏性入口。 |
| 缓存代次语义 | `cachedApi`/`invalidateApiCache`/`clearAllApiCache` 调用链与 `store/modules/user.ts` | `clearAllApiCache` 仍是唯一全清入口（登出调用）；`invalidateApiCache(key)` 仍按单 key 清理并推进代次；`invalidateByPrefix` 空参不再误推进代次，23 项 user store 测试全过。 |

## 7. 已知边界

- `free_bytes_for` 对不存在路径仍只回退到父目录做一次匹配（b420 既有口径），多层不存在的备份目录可能落到更上层挂载点；本轮只修精确挂载点漏配，不改变该既有回退策略。
- 挂载点比较仍按字符串归一（去 Windows verbatim 前缀、统一分隔符、Windows 小写）；不解析符号链接/bind mount 的真实块设备，沿用 sysinfo 挂载表口径。
- `csvEscape` 保持与后端一致的七类首字符集合与纯数字豁免；首字符为空白后再跟公式（例如前导空格）不在两端危险前缀判据内，若未来扩展需前后端同步改。
- `invalidateByPrefix` 现在对空/非字符串前缀静默 no-op（不抛错）；需要清空全部缓存必须显式调用 `clearAllApiCache()`。
- 本轮未跑全量测试；后端仅跑受影响模块与备份服务测试，前端仅跑 csv/apiCache 与 user store 影响测试。

## 8. 提交、悬挂提交与 graphify

- 前端代码提交：`7d8d7468c4f07c398672c372da299fc1cdb85c3a` `fix(frontend,b532): guard empty api cache prefix and LF CSV formula`（4 文件，+52/−5）；前端树 `eaf376dad909de8396dbe7227a02d1502ba900df`。
- 后端代码提交：`303aced6530535d7d5e33ed151155dc85f33d14e` `fix(backend,b532): match exact mount point in disk headroom probe`（1 文件，+27/−0）；后端树 `d0d5dd123b97a778d7c6068385c1f0807ec39e00`。
- 根仓文档首次提交：`342514b4f9a8807f107d44eaba3fdf3fc9e2db32` `fix(b532): improve disk headroom mount match, CSV LF and cache prefix guard`（本台账 + `CHANGELOG.md` + 前端/后端子模块指针，4 文件 +123/−2，树 `87bb657a4e8da1a2c9f8e7de5f41546e65532302`）；本条回填实测值与悬挂基线后做第二次根仓文档提交。
- 文档门禁：写文档后首跑 `python scripts\\run-gates.py --only doc --log _b532_docgate1.log` **7 把全 PASS**（docgate 107.7s、dupdoc 1.4s、docdeltasynth 11.1s、docdelta 0.7s、metricsdoc 0.8s、docnumsynth 1.9s、docnum 0.3s，共 124s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段与基线后复跑仍 7/7 PASS 且 11 把守卫全部 EXIT=0。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **19/2723** 个扫描文件（AST 缓存 0/52），重建 **45133 nodes / 94490 edges / 1715 communities**（b531 为 45114 / 94444 / 1685）；420 个已保存标签，1715 个社区按 hub 重命名 252 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`、2 个改动测试文件 `apiCache.test.ts` / `csv.test.ts` 无符号产出（0.02 MB）；`graphify-out/graph.json` **50,133,610 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：首次审计发现 1 枚新增不可达提交 `240eebd1902fd71c90895bdf24670a306de61837`（前端 lint-staged 备份，两父为提交前 HEAD `fb3e1d56` 与 index `b23ac232`，树 `eaf376dad909de8396dbe7227a02d1502ba900df`）；核对 `git rev-parse 240eebd^{tree}` 与提交后 `7d8d7468^{tree}` 逐字符相同、`git diff --name-only 240eebd 7d8d7468` 为空（0 文件）⇒ 备份未携带任何未提交内容。以旧归档 tip `71038e51220e5098a6c265f5571f1af81d817530` 与该枚为父生成归档包装 `a87e99bdff55be046667acceb3408a59f442e07e`（tree=HEAD 树），前移前端 `refs/archive/lint-staged-backups` 并逐枚 `merge-base --is-ancestor` 验证旧 tip、本枚与 index `b23ac232` 均可达；基线 `dispositions` 补入该枚证据后运行 `python scripts\\dangling_audit.py --update-baseline`，前端归档段登记由 348 枚增至 349 枚；终态只读审计：根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**，无新增不可达提交，审计绿灯。

## 9. 文件清单

- 修改：`stepby-axum/src/common/disk_space.rs`
- 修改：`stepby-vue/src/utils/csv.ts`
- 修改：`stepby-vue/src/utils/csv.test.ts`
- 修改：`stepby-vue/src/utils/apiCache.ts`
- 修改：`stepby-vue/src/utils/apiCache.test.ts`
- 新增：`docs/optimization/quality-batch-532-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（登记 b532 lint-staged 备份 `240eebd` 处置证据并更新归档基线）