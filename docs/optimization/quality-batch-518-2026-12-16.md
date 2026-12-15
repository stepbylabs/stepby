# 质量批次 b518 — 排序方向精确白名单、非 base64 载荷字节解码、GIF 版本签名对齐、挂载点最长前缀与编码查询键脱敏

- 日期：2026-12-16
- 起点：根 `60b985d` / 前端 `ee383d0` / 后端 `989f259`（三仓 clean）
- 性质：前端排序裁定、data URL 下载字节解码、图片魔数校验；后端磁盘余量挂载点选择、操作日志与遥测 URL 凭据键脱敏

## 1. 扫描取证

本轮继续扫描前端共享 utils 与后端公共基础设施模块，重点核对"方向归一化是否会接受前缀相似的任意字符串""data URL 解码是否按字节语义处理非 UTF-8 载荷""前后端图片魔数表是否逐字节一致""多挂载点最长前缀选择在 Unix 根路径下是否真能区分根与一级挂载""query 凭据键过滤是否会被百分号编码绕过"：

| 扫描面 | 结果 | 判定 |
| --------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `utils/sortDirection.ts::normalizeSortOrder` | 用 `/^asc/i` 与 `/^desc/i` 做前缀匹配 | `description`、`ascendingx`、`desc-anything` 等非白名单字符串会被误判为合法方向，污染表头点击翻转裁定与 URL 恢复出的当前方向 |
| `utils/saveBlob.ts::saveDataUrl` | 非 base64 分支用 `decodeURIComponent(payload)` 后再 `TextEncoder` 编码 | `%00%FF%80` 等任意二进制字节会被当 UTF-8 文本解码，畸形字节直接抛错导致下载失败；载荷语义应为逐字节百分号解码 |
| `utils/validate.ts::verifyImageMagicBytes` | GIF 签名表只有 4 字节 `GIF8` | 后端 `detect_image_ext` 要求 5 字节且第 5 字节为 `0x37` 或 `0x39`；前端会放行 `GIF8` 加任意第 5 字节或截断文件，到后端才被拒，前后端口径不一致 |
| `common/disk_space.rs::free_bytes_for` | 挂载点前缀匹配直接 `probe_key.starts_with(mount_key_str)`，匹配深度用分隔符出现次数之和 | `/data` 会前缀匹配 `/database/x` 造成跨文件系统误选；且 Unix 下 `/` 与 `/data` 的分隔符计数同为 2（MAIN_SEPARATOR 与斜杠重复计数），根与一级挂载并列，遍历顺序靠前时把根分区余量当数据盘余量 |
| `common/redact.rs::sanitize_oper_url` 与 `sanitize_telemetry_page_url` | 凭据 query 键只做大小写不敏感比较，不解码百分号 | `access%5Ftoken=...`、`%74oken=...` 在服务端 Query 解码后仍是同一凭据参数，但 raw 键名不命中 `SENSITIVE_QUERY_KEYS`；操作日志脱敏会原值保留凭据，遥测保留键名 |

## 2. 缺陷取证

- `normalizeSortOrder` 被 `useCrudTable`、`useSortArrow` 与全部 16 个带 `@sort-change` 的列表页共用，读侧输入来自 URL query 与 EP 列状态。旧实现注释已指出要拒绝数组等重复 query，但前缀正则本身仍把 `String` 的任意前缀扩展形态吞下；`description` 实际是业务里常见的列名或参数值，若被塞进 `isAsc` 深链会得到稳定但错误的 `descending`。
- `saveDataUrl` 是图表导出与任意 data URL 保存的唯一入口。旧测试只覆盖 `hello%20world` 与 base64 PNG，未覆盖 `%FF` 这类非 UTF-8 字节；浏览器 echarts 只产 base64，但工具契约明确支持非 base64，按 `decodeURIComponent` 会损坏二进制载荷并把可解析输入误报为失败。
- 前端 `IMAGE_MAGIC_BYTES.gif` 只有 `47 49 46 38`，后端 `common/image.rs::detect_image_ext` 明确 `bytes.len() >= 5` 且 `bytes[4] == 0x37` 或 `0x39`。前端校验在 Editor、ImageUpload、userAvatar 上传前放行伪造 GIF，后端接收时拒绝，用户拿到"前端通过、后端报错"的不一致反馈。
- `disk_space::free_bytes_for` 的注释明确要求 `/` 与 `/data` 同时匹配 `/data/backups` 时选后者，但实现用 `matches(MAIN_SEPARATOR).count() + matches('/').count()`：Unix 下 MAIN_SEPARATOR 本身就是 `/`，`/` 与 `/data` 都得 2，严格大于比较保留先遍历到的根挂载；容器中根分区与数据盘常为不同文件系统，误选会让余量检查基于错误磁盘（可能错误拒绝或错误放行）。同一行的 `starts_with` 还缺少路径段边界，`/data` 会匹配 `/database`（Windows 下 `d:\data` 会匹配 `d:\database`）。
- `redact.rs` 的 `SENSITIVE_QUERY_KEYS` 覆盖 `code`、`token`、`access_token`、`password` 等 20 个凭据键，但两个出口都直接比较原始键名。百分号编码是 URL query 的合法等价形态（`access%5Ftoken` 解码后即 `access_token`），服务端参数解析会解码，脱敏入口不解码就会把凭据值原样写进 `sys_oper_log.oper_url`，遥测虽遮蔽值但泄漏键名且绕过"键值一起丢弃"约定。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| A. `normalizeSortOrder` 对 `asc`、`ascending`、`desc`、`descending` 四个字面量做锚定正则匹配 | 仅接受既有两种风格的 4 个字面量，保留 trim 与大小写不敏感 | **采用**：与后端 `PageDomain::is_valid_is_asc` 的 4 个白名单值一致，拒绝 `description` 等前缀扩展 |
| B. 在正则中排除已知非方向列名 | 只特判 `description` | 不采用：无法覆盖未知前缀扩展，且违背白名单单一判据 |
| C. `saveDataUrl` 非 base64 分支逐字符扫描，`%XX` 直接产出字节，普通字符按 UTF-8 编码追加，畸形百分号序列抛 URIError 由外层折算 false | 保留 base64 分支与 mime 解析，不改变 `saveBlob` 语义 | **采用**：按字节语义处理任意二进制，同时保留字面 Unicode 字符的 UTF-8 编码与畸形输入 fail-closed |
| D. 非 base64 分支直接把 payload 交给 `fetch(dataUrl)` | 借助浏览器解析 | 不采用：增加异步面与 CSP/CORS 差异，且测试与离线环境不可控；纯函数字节解码更可验证 |
| E. GIF 签名表改为每个类型持有多个候选签名数组，GIF 列 `GIF87` 与 `GIF89` 两个 5 字节前缀，逐候选比较且要求 header 长度足够 | 与后端 `detect_image_ext` 同口径 | **采用**：同时挡住非法第 5 字节与 4 字节截断，PNG/JPEG 行为不变 |
| F. 仅把 GIF 签名扩到 6 字节 `GIF89a` | 更严格 | 不采用：与后端 5 字节判据不一致，会让 `GIF89` 但第 6 字节异常的文件前后端结论相反 |
| G. 挂载点选择抽成纯函数 `pick_most_specific_mount`，先按路径段边界 `mount_prefix_matches` 过滤，再按挂载键字节长度取最长前缀 | 字节长度在互为前缀的两个挂载键间严格递增，天然区分 `/` 与 `/data` | **采用**：可直接单测双向顺序与 `/database` 边界，不依赖真实多盘环境 |
| H. 继续修正分隔符计数公式 | 例如 COUNT('/') 判根路径特例 | 不采用：规则脆且仍要单独补路径段边界；长度比较与边界助手的语义更直接 |
| I. `redact.rs` 新增 `percent_decode_key_bytes` 与 `query_key_is_sensitive`，两个出口共用同一助手 | 对 raw key 做 `%HH` 解码后与凭据键列表做 ASCII 大小写不敏感比较 | **采用**：单点修复两个出口，保持非敏感键与值的行为不变，非法转义按字面字节保留 |
| J. 在 Query 解析层直接拒绝编码键名 | 让所有接口不接受编码键 | 不采用：编码键是合法 URL 形态，服务端解析已按解码语义处理；拒绝会破坏合法客户端 |

## 4. 落地

### F1 前端 `utils/sortDirection.ts` 方向白名单精确匹配

- `normalizeSortOrder` 把两条前缀正则改为 `/^(asc|ascending)$/i` 与 `/^(desc|descending)$/i`，只有 4 个方向字面量（大小写不敏感、两侧空白允许）返回归一方向。
- `sortDirection.test.ts` 新增 `description`、`ascendingx`、`desc-anything` 返回 `undefined`，以及两侧空白的 `DESCENDING` 仍识别为 `descending` 用例。

### F2 前端 `utils/saveBlob.ts` 非 base64 data URL 字节解码

- 新增 `decodePercentEncodedData(payload)`：逐字符扫描，`%` 后必须跟两位十六进制并直接写入一个字节，其他字符按码点经 `TextEncoder` 追加 UTF-8 字节；畸形 `%` 序列抛 `URIError`，由 `saveDataUrl` 既有 `try/catch` 折算为 `false`。
- `saveBlob.test.ts` 新增 `%00%FF%80A%E4%BD%A0` 解码为原始字节数组 `[0, 255, 128, 65, 228, 189, 160]` 用例，以及 `bad%2`、`bad%ZZ` 返回 false 且不调用保存通道用例。

### F3 前端 `utils/validate.ts` GIF 版本字节与后端对齐

- `IMAGE_MAGIC_BYTES` 值类型改为每个类型持有候选签名数组；GIF 配 `GIF87` 与 `GIF89` 两个 5 字节前缀；校验要求 header 长度不小于签名长度后再逐字节比较。
- `validate.test.ts` 把 GIF 正控扩展为 `GIF87a` 与 `GIF89a` 双正控，并新增第 5 字节为 `0x00` 与仅 4 字节 `GIF8` 截断两项拒绝用例。

### F4 后端 `common/disk_space.rs` 挂载点匹配边界与最长前缀

- 抽出 `pick_most_specific_mount(probe_key, mounts)` 与 `mount_prefix_matches(probe_key, mount_key_str)`：挂载键为空或非前缀直接跳过；挂载键不以分隔符结尾时，要求 `probe_key` 下一个字节为 `/` 或 `\`，封堵 `/data` 吞掉 `/database`；候选间用挂载键字节长度取代双分隔符计数，取最长前缀。
- `free_bytes_for` 只负责 canonicalize、取挂载键并收集 `disks.list()`，选择逻辑全部走纯函数。
- 新增 `most_specific_mount_is_selected_regardless_of_order`：根在前与数据盘在前两种顺序都选 `/data`，`/database/x` 只匹配 `/`，无匹配返回 `None`。

### F5 后端 `common/redact.rs` 编码凭据查询键脱敏

- 新增 `percent_decode_key_bytes(raw_key)`：将合法 `%HH` 解成字节，非法转义保留字面字节；新增 `query_key_is_sensitive(raw_key)`：解码后与 `SENSITIVE_QUERY_KEYS` 做 `eq_ignore_ascii_case` 比较。
- `sanitize_telemetry_page_url` 与 `sanitize_oper_url` 均改用该助手，删掉两处各自的内联列表比较。
- `oper_url_drops_only_credential_params_and_keeps_audit_values` 新增 `access%5Ftoken=SECRET`、`%74oken=t2` 被整对删除、`pass%77ord=pw` 不含 `pw`；遥测同步断言编码凭据键被丢弃而普通参数仍保留为 `***`。

### F6 判据与验证口径

- 前端核心变化测试 3 文件 **95 tests passed**（sortDirection、saveBlob、validate）。
- 前端影响面 6 文件 **32 tests passed**（useSortArrow、useEchartsWidget、blobDownload.guard、Editor uploadGuard.guard、sortWiring.guard、ImageUpload singleAbort）。
- 前端变化面与影响面合计 **9 files / 127 tests passed**。
- 后端 2 组定向过滤 **27 tests passed**（`common::disk_space::tests` 7、`common::redact::tests` 20）。
- 整仓全量测试按"每十轮一次"约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| ----------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 前端定向 `npx vitest run`（3 文件） | **3 files / 95 tests passed** |
| 前端影响面 `npx vitest run`（6 文件） | **6 files / 32 tests passed** |
| 前端合并复跑 `npx vitest run`（9 文件） | **9 files / 127 tests passed** |
| 前端 `npx prettier --check` 与 `npx eslint --max-warnings=0`（6 个改动文件） | PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，25.71s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438.6/480KB、首屏 CSS 36.6/40KB、全部 JS 1909.5/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、图标目录与布局树首屏命中 0 |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo test --lib disk_space::tests` | **7 tests passed**（含新增挂载点最长前缀与边界用例） |
| 后端 `cargo test --lib redact::tests` | **20 tests passed**（含编码凭据键用例） |
| 后端编译警告 | 定向测试日志未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按"每十轮一次"约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------------- | ------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 排序方向归一 | `normalizeSortOrder`、`/^asc`、`/^desc`、`startsWith('asc'` | 生产实现仅 `sortDirection.ts` 一处，全部列表排序经 `applySortChange` 与 `useSortArrow` 复用；16 个 `@sort-change` 页面的守卫测试与影响面全绿，无第二套前缀正则 |
| data URL 解码 | `decodeURIComponent(payload)`、`atob(`、`saveDataUrl` | 前端 data URL 保存仅 `saveBlob.ts` 一处；`blobDownload.guard` 扫描 603 个文件确认无裸下载绕过，`useEchartsWidget` 调用方测试全绿 |
| 图片魔数 | `GIF8`、`IMAGE_MAGIC_BYTES`、`detect_image_ext` | 前端签名表仅 `validate.ts` 一处，后端仅 `common/image.rs` 一处；Editor、ImageUpload、userAvatar 均经 `verifyImageMagicBytes`，两侧 5 字节 GIF 口径一致 |
| 挂载点选择 | `mount_point()`、`free_bytes_for`、`MAIN_SEPARATOR` | 磁盘余量路径解析仅 `common/disk_space.rs`；`monitor_server_handler` 仅枚举展示不参与余量判定；无其它最长前缀挂载点选择实现 |
| 查询键脱敏 | `SENSITIVE_QUERY_KEYS`、`sanitize_oper_url`、`sanitize_telemetry_page_url`、`redact_query_values` | 凭据查询键列表仅 `common/redact.rs` 一个常量；两处 URL 出口均改用 `query_key_is_sensitive`；自由文本脱敏 `redact_query_values` 按所有值换星号，不保留凭据值，无需同一过滤 |

## 7. 已知边界

- `normalizeSortOrder` 只接受 `asc`、`ascending`、`desc`、`descending` 四个 ASCII 字面量；其他历史别名或本地化方向词会返回 `undefined` 并按取消排序处理。
- 非 base64 data URL 按百分号字节语义解码：裸 `%` 必须合法转义为 `%25`；未转义的非 ASCII 字面字符按 UTF-8 编码，符合浏览器 data URL 的常见文本形态。
- GIF 校验与后端 `detect_image_ext` 都只检查前 5 字节 `GIF8` 加 `37` 或 `39`，不验证第 6 字节 `a` 与后续逻辑屏幕描述符；完整解码仍由图像解码器负责。
- 挂载点前缀边界助手按 `/` 与 `\` 两种分隔符判定，兼容 `mount_key` 归一后的平台形态；Windows 盘符与大小写归一仍由既有 `mount_key` 承担。
- `query_key_is_sensitive` 做单层百分号解码以匹配服务端 Query 解析语义；双重编码键在服务端解码一次后也不是凭据键名，不会误判为同一参数。
- 按约定本轮不跑全量测试套件，后端仅跑 2 组定向 lib 测试过滤；前端跑变化面与影响面 9 个测试文件。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`defacae46e1dad55fc6df904c86c436143861fed` `fix(frontend,b518): tighten sort direction, data URL bytes and GIF signature`（6 文件，+70/−14，树 `dd8b3968222672f10387769cc319d7f708c8c7e7`）。
- 后端提交：`4ef671986fd614e2c3851b362c0a1feb0c8b75d4` `fix(backend,b518): fix mount prefix selection and encoded query key redaction`（2 文件，+99/−16，树 `f44332c190f91d51233db2e7560bcbbe62820de0`）。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `5e287b4a78c58785867245f5862a1d9b9cf84b43`（树 `dd8b3968222672f10387769cc319d7f708c8c7e7` 与最终提交 `defacae` 逐字节相同）；已造归档 wrapper `ec65cf344c32e504eea1cb03757086e9242f6b8b`（父提交为旧 wrapper `1e2a8b31a9ac905f8c1ea263cdf3e4c9169cb80b` 与本备份）接入 `refs/archive/lint-staged-backups`，baseline `archived` 与 `dispositions` 登记后执行 `--update-baseline`。只读 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，合计 **41 枚**；归档引用逐枚覆盖 **341 枚**（b517 为 340），无新增不可达提交，审计绿灯。后端提交未触发 lint-staged 备份，后端无新增悬挂。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0；回填本段后复跑仍全绿。
- 根仓文档首次提交：`6d5a8be97f98ade1b213208a7da4a3de4dd10778` `docs(b518): record sort whitelist, data URL bytes, GIF signature, mount selection and redaction batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `defacae` + 后端子模块指针 `4ef6719`，5 文件 +159/−4）；本段 graphify 实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **22/2707** 个扫描文件（AST 缓存 0/55，55 枚未缓存文件全部重提取），重建 **44772 nodes / 94114 edges / 1666 communities**（b517 为 44745 / 94059 / 1664）；438 个已保存标签，223 个社区按 hub 重命名；warning 为 2 个 `.sql` 缺 `tree_sitter_sql` 及 1 个未产出符号文件（`stepby-vue/src/utils/sortDirection.test.ts`）；`graphify-out/graph.json` **49,750,347 bytes**，产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/sortDirection.ts`
- 修改：`stepby-vue/src/utils/sortDirection.test.ts`
- 修改：`stepby-vue/src/utils/saveBlob.ts`
- 修改：`stepby-vue/src/utils/saveBlob.test.ts`
- 修改：`stepby-vue/src/utils/validate.ts`
- 修改：`stepby-vue/src/utils/validate.test.ts`
- 修改：`stepby-axum/src/common/disk_space.rs`
- 修改：`stepby-axum/src/common/redact.rs`
- 新增：`docs/optimization/quality-batch-518-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`