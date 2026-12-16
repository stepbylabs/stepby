# 质量批次 b539 — 上传实际扩展名白名单复检、文件名边界与缓存失效面修复

- 日期：2026-12-16
- 起点：根 `4c8e9da19d7f8effa660fa72d64b93584e327f04` / 后端 `dbacf4cc794d455aacda43300497611f1c6aa720` / 前端 `9105ef02d0d8a3b7f8b23fccc1441369994171fd`（三仓 clean）
- 性质：上传链路在按 magic bytes 改写实际扩展名后漏掉运维白名单复检，允许配置外的图片类型落盘；录制导出文件名截断可能留下尾部连字符导致前后端同语义契约破坏；数据权限表单正则误拒后端合法的下划线开头标识符；前端 API 缓存失效在无命中或 key 不存在时仍递增全局代次，扩大无关在途请求的缓存失效面。P1 安全/一致性、P2 正确性/UX/可靠性

## 1. 扫描取证

本轮扫描后端 `common/`、`utils/`、`service/`、`handler/`、`scheduler/` 与前端 `utils/`、`composables/`，并复核既有优化点，重点检索外部输入校验、实际类型覆盖、跨端文件名同语义、标识符白名单与缓存失效代次：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `common/upload.rs::save_upload_bytes` | 先按声明扩展名校验白名单，图片分支随后以 magic bytes 识别的 `detected` 覆盖 `ext`，未再用实际类型复检 `allowed_exts` | 确认真实缺陷（P1 安全/一致性）：配置外图片类型可落盘 |
| `common/upload_chunk.rs::validate_init` | 分片 init 自己按 `eq_ignore_ascii_case` 查白名单，未与 `save_upload_bytes` 共用 `jpg`/`jpeg` 归一语义 | 确认真实缺陷（P2 一致性）：同族白名单口径漂移 |
| `service/op_recording.rs::sanitize_filename` 与前端 `utils/slugFilename.ts::slugifyFilename` | 两端都是折叠后 trim、按 60 UTF-8 字节截断，但截断后未再次去掉尾部 `-` | 确认真实缺陷（P2 UX/跨端一致性）：可能生成悬挂连字符文件名 |
| `service/data_rule_service.rs::is_valid_identifier` 与前端 `utils/dataRuleRules.ts::IDENTIFIER_PATTERN` | 后端只拒绝数字开头（允许 `_` 开头），前端正则要求 `a-z` 开头，守卫测试也未覆盖 `_` 前缀 | 确认真实缺陷（P2 正确性）：合法输入被表单提前拒绝 |
| `utils/apiCache.ts::invalidateByPrefix` 与 `invalidateApiCache` | 非空前缀无论是否命中、目标 key 无论是否存在都会递增 `sessionEpoch`，令无关在途请求放弃写缓存 | 确认真实缺陷（P2 可靠性与性能）：缓存失效面被无谓放大 |
| 其余已复核模块（后端 `order_num`、`tree`、`text_norm`、`json_text`、`sanitize`、`retry`、`page`、`sort`、`raw_cell`、`cleanup_range`、`upload_scan`、`double_opt`、`soft_delete_time`、`session_owner`、`token_binding`、前端 `validate`、`paging`、`apiError`、`storage` 等） | 未发现与上述同等强度的真实缺陷；前端 `validate.ts::verifyImageMagicBytes` 已严格校验扩展名、允许类型与 magic bytes 三者一致 | 不扩大修改面 |

## 2. 缺陷取证

- 上传实际类型绕过白名单：`save_upload_bytes` 在声明 `jpg` 且运维配置仅放行 `["jpg"]` 时，如果文件字节是 PNG，初始声明校验通过，随后 `detect_image_ext` 返回 `png` 并直接作为落盘扩展名，最终返回成功且存储后端收到 `.png` 文件名；运维配置的白名单被实际类型改写绕过。`upload_chunk::validate_init` 与保存入口也缺少统一的 `jpg`/`jpeg` 别名归一，导致配置 `jpeg` 时 `jpg` 声明被拒。
- 文件名截断尾连字符：输入 59 个 `a` 加 `" b"`，折叠后为 59 个 `a` + `-` + `b`（61 字节）；按 60 字节截断得到 59 个 `a` + `-`，尾部保留 `-`。后端 `sanitize_filename` 生成 `recording-1-<59个a>-.sh`，前端 `slugifyFilename` 生成同样形态的保存名，违反两端注释声明的“首尾 `-` 去掉”契约。
- 数据权限标识符误拒：后端 `is_valid_identifier` 判据为“非空 + 不以数字开头 + 字符均属 `[a-z0-9_]`”，`_audit`、`_id` 合法；前端正则 `/^[a-z][a-z0-9_]*$/` 拒绝所有 `_` 开头输入，用户在表单保存前即收到字段错误，无法创建后端原本接受的数据规则。两端 i18n 文案均写“不以数字开头”，与后端一致、与旧正则不一致。
- 缓存失效面扩大：`invalidateByPrefix('cfg:')` 在当前没有任何 `cfg:` key 时也会 `sessionEpoch++`，正在途的部门树请求 resolve 后因代次不等于发起值而跳过 `setEntry`，下一次调用被迫重新出网；`invalidateApiCache('not-exist-key')` 同样无条件递增代次。功能结果不脏，但无相关对象的失效操作会连累所有无关在途请求。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 上传只在声明扩展名处校验白名单 | 维持旧逻辑，图片仅以 magic bytes 为准 | 不采用：实际落盘扩展名才是最终暴露面，绕过运维白名单的安全缺口仍在 |
| B. 图片类型与声明不一致时一律拒绝 | detected 与 declared 不同即返回 400 | 不采用：既有契约与单测 `save_upload_bytes_image_uses_detected_real_type` 明确以实际类型保存，直接拒绝会破坏合法图片上传兼容性 |
| C. 识别实际类型后按白名单复检，并统一别名归一（采用） | 抽出 `is_ext_allowed`，按 `common::image::normalize_ext` 归一 `jpg`/`jpeg` 与大小写；`save_upload_bytes` 对 `detected` 复检并保留危险扩展名兜底判断；`upload_chunk::validate_init` 复用同一 helper | **采用**：既堵住配置外图片落盘，又保持“以实际类型为准”的既有行为与跨入口一致性 |
| D. 文件名仅前端 trim 尾部连字符 | 只改 `slugFilename` | 不采用：后端 `sanitize_filename` 是导出归档/Content-Disposition 侧的同语义合同，两端必须同步，否则跨端文件名再次分叉 |
| E. 文件名单端或两端截断后二次 trim（采用） | 两端在 `truncate_bytes(.., 60)` / `truncateUtf8Bytes(.., 60)` 后再去掉尾部 `-`，空值仍回落 `recording` | **采用**：与“首尾 `-` 去掉”语义一致，避免悬挂连字符，且不超过 60 字节上限 |
| F. 数据权限让后端也拒绝 `_` 开头 | 修改 `is_valid_identifier` 收紧为必须字母开头 | 不采用：会破坏既有合法表/列（含下划线前缀命名）的数据规则，且前后端文案本就写“不以数字开头”；应让表单对齐后端权威判据 |
| G. 前端标识符正则允许 `_` 开头并补守卫（采用） | `IDENTIFIER_PATTERN` 改为 `/^[a-z_][a-z0-9_]*$/`，守卫测试和文档注释同步，后端补 `_` 开头断言 | **采用**：前端放行后端已接受输入，后端权威判据与测试双向锁定 |
| H. 缓存失效始终递增代次 | 保持旧行为，仅把空/非字符串前缀挡掉 | 不采用：无命中前缀与不存在 key 的失效不涉及任何在途/缓存项，全局递增只会扩大无关缓存失效面 |
| I. 先判断是否存在命中对象再递增代次（采用） | `invalidateByPrefix` 先采集 `cacheMap ∪ pendingMap` 命中 key，为空直接返回；`invalidateApiCache` 在 key 既无缓存也无 pending 时直接返回；有实际失效对象才 `sessionEpoch++` | **采用**：保持命中失效的旧数据防回写语义与 b258 的 pending 清理契约，同时不连累无关在途请求；`clearAllApiCache` 继续作为会话边界无条件递增 |

## 4. 落地

### F1 上传实际扩展名白名单复检与别名统一（`common/upload.rs`、`common/upload_chunk.rs`）

- 新增 `pub(crate) fn is_ext_allowed(allowed_exts, ext)`，通过 `common::image::normalize_ext` 统一大小写与 `jpeg`→`jpg` 别名后比较；`save_upload_bytes` 声明扩展名校验与分片 `validate_init` 的 `common_allowed_exts` 校验均改用该 helper。
- 图片分支识别 `detected` 后再次执行 `DANGEROUS_EXTS` 与 `is_ext_allowed(allowed_exts, &detected)` 复检，不在配置白名单内则返回 400 `error.file.unsupported_type` 且不调用存储后端；仍保留既有“扩展名与 magic 不一致时以实际类型为准”的保存语义。
- 新增 `save_upload_bytes_rejects_detected_image_outside_whitelist`（仅允许 jpg + PNG 字节声明 jpg → 400 且 mock 存储零调用）、`save_upload_bytes_treats_jpg_jpeg_as_same_whitelist_alias`（仅允许 jpeg 时声明 jpg 的 JPEG 成功保存为 `.jpg`）；`upload_chunk` 新增 `test_validate_init_accepts_jpg_jpeg_alias_consistently` 验证别名归一不放宽到未配置的 png。

### F2 文件名截断后尾部连字符清理（`service/op_recording.rs`、`utils/slugFilename.ts`）

- 后端 `sanitize_filename`：折叠并首尾 trim 后若为空返回 `recording`；否则 `truncate_bytes(trimmed, 60)` 后再 `trim_end_matches('-')`，若二次 trim 为空仍回落 `recording`。
- 前端 `slugifyFilename`：`truncateUtf8Bytes(trimmed, SLUG_MAX_BYTES)` 后 `.replace(/-+$/, '')`，空结果回落 `SLUG_FALLBACK`；两端注释同步说明截断后二次去尾连字符。
- 后端新增 `sanitize_filename_trims_trailing_dash_after_byte_truncation`（ASCII 59+分隔符截断、恰好 60 字节对照、中文 19 字+分隔符截断、纯符号兜底与常规样例）；前端 `slugFilename.test.ts` 增加 3 组同类边界断言（含中文字节截断）。

### F3 数据权限标识符正则对齐后端（`utils/dataRuleRules.ts`、`utils/dataRuleRules.guard.test.ts`、`service/data_rule_service.rs`）

- `IDENTIFIER_PATTERN` 改为 `/^[a-z_][a-z0-9_]*$/`，与后端 `is_valid_identifier` 的“非空、非数字开头、仅 `[a-z0-9_]`”一致；模块头注释标明允许 `_` 开头。
- 守卫测试 L1b 增加 `_user`、`_` 必须匹配的断言并修正注释；后端 `validate_rejects_bad_identifier` 增加 `_audit` / `_id` 必须通过 `validate_dto` 的断言，双向钉住契约。

### F4 API 缓存无命中失效不递增全局代次（`utils/apiCache.ts`、`utils/apiCache.test.ts`）

- `invalidateApiCache(key)`：`cacheMap` 与 `pendingMap` 均无该 key 时直接返回，不再 `sessionEpoch++`；存在对象时保持原顺序递增代次并删除。
- `invalidateByPrefix(prefix)`：保持空/非字符串前缀早退；改为先收集 `cacheMap ∪ pendingMap` 中 `startsWith(prefix)` 的 key，若为空直接返回；有命中才递增代次并逐个清 timer、删缓存与 pending。
- 新增两条回归：失效不存在的 key 与无命中前缀均不令无关在途请求失去缓存写回资格；既有 b258 用例先写入 `cfg:initPassword` 使前缀真实命中，保留“前缀失效后无关 key 不残留僵尸 pending”的验证。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端模块单测 `common::upload::tests` | 31 passed，0 failed（含 2 条新增） |
| 后端模块单测 `common::upload_chunk::tests` | 35 passed，0 failed（含 1 条新增） |
| 后端模块单测 `service::op_recording::tests` | 11 passed，0 failed（含 1 条新增） |
| 后端模块单测 `service::data_rule_service::tests` | 7 passed，0 failed（含扩展的 `_` 开头断言） |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0，零 warning |
| 前端变化面测试 `apiCache.test.ts`、`slugFilename.test.ts`、`dataRuleRules.guard.test.ts` | 3 文件 45 tests passed（apiCache 29、slugFilename 9、dataRuleRules.guard 7） |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run lint`（eslint `.` `--max-warnings=0`） | EXIT=0 |
| 前端改动文件 `prettier --check` | EXIT=0，All matched files use Prettier code style |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 图片实际类型与扩展名白名单 | `detect_image_ext`、`normalize_ext`、`allowed_exts`、`eq_ignore_ascii_case` 全仓检索 | `detect_image_ext` 仅被 `save_upload_bytes` 调用；四处上传 handler（通用、文件、分片完成、头像）共享 `save_upload_bytes`，均在修复覆盖面内；分片 init 已改用 `is_ext_allowed`；前端 `verifyImageMagicBytes` 原本就要求扩展名、允许类型与 magic 三者一致 |
| 文件名截断与尾部连字符 | `truncate_bytes`、`sanitize_filename`、`slugifyFilename`、`trim_matches`、`trim_end_matches` 检索 | 后端录制文件名只此一处；`common/http_download.rs::sanitize_filename` 负责 HTTP 响应头字符清洗，不做 60 字节截断，语义不同；前端 `slugifyFilename` 仅录制页导出使用，单源修复即覆盖 |
| 数据权限标识符白名单 | `IDENTIFIER_PATTERN`、`is_valid_identifier`、`a-z0-9_` 全仓检索 | 前端仅有 `dataRuleRules.ts` 一处；后端 `is_valid_identifier` 仅数据权限规则服务使用；中英文错误文案早已写明“不以数字开头”，无需改动；守卫测试与后端单测已同步 |
| API 缓存代次递增 | `sessionEpoch`、`invalidateApiCache`、`invalidateByPrefix`、`clearAllApiCache` 检索 | 递增点仅三个失效 API；`clearAllApiCache` 仍按会话边界无条件递增（登出/换号语义）；`invalidateApiCache` 与 `invalidateByPrefix` 均改为有实际失效对象才递增；业务调用点为菜单树、部门树与配置缓存前缀，无第三个定制失效入口 |

## 7. 已知边界

- `is_ext_allowed` 将 `jpg`/`jpeg` 视为同一类型，运维配置只写 `jpeg` 时声明 `jpg` 也会放行并最终以 `detect_image_ext` 的 `jpg` 落盘；这是对同一图片格式的别名归一，不扩展到未配置的 png/gif。
- 图片分支的 `DANGEROUS_EXTS` 复检属于纵深防御；当前 `detect_image_ext` 只可能返回 `jpg`/`png`/`gif`，不会命中危险扩展名表。
- `sanitize_filename` 与 `slugifyFilename` 截断前首字符必为字母/数字（最大 4 字节，60 字节上限下不会截空），二次 trim 后的空值兜底仍保留，用于防止未来修改截断上限或折叠规则时产出空 slug。
- 数据权限 `_` 开头标识符（含单个 `_`）现与后端判定一致放行，但是否真实对应数据库表/列仍由后端业务执行与查询决定；本轮只统一录入校验口径。
- `sessionEpoch` 仍是全局代次：只要前缀或 key 真实命中并执行失效，为避免旧响应回写，代次会递增并让同时段其它无关在途请求放弃写缓存；本轮只消除“零命中/不存在 key”造成的无对象失效面，不改变真实失效时的一致性取舍。
- 按每十轮一次约定本轮未跑前后端全量测试；后端仅跑四个变化模块，前端跑三个变化测试文件与全量 typecheck、eslint。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`188e3353d6e86a0290d9976a5cfc02f70ec120a8` `fix(backend,b539): recheck actual image ext and trim filename tail`（4 文件，+117/−11）；后端树 `c51287ce6747eecac37ce70933072d16ee854537`。
- 前端代码提交：`2a8072cddac1d114acb6f4dbe59943eb139e94b7` `fix(frontend,b539): align identifier regex, filename truncate, and cache invalidation`（6 文件，+87/−14）；前端树 `9bcf364a5a425be015982a995e5fb2676e42f0ab`。
- 根仓文档首次提交：`ea23dc6a4905e3856a674ef4ebacbac3c4d43cc0` `fix(b539): recheck image whitelist, filename truncation, identifier and cache invalidation`（本台账 + `CHANGELOG.md` + 两子模块指针，4 文件 +146/−2，树 `a0ee7de3d9d5c00edee7d0bc6fd7c32bb1ac9c79`）；本条回填实测值与门禁结果后做第二次根仓文档提交。
- 文档门禁首次：`python scripts\run-gates.py --only doc --log _b539_docgate1.log` 为 **6 PASS / 0 FAIL / 1 UNRUN**（docgate 89.1s、dupdoc 0.9s、docdeltasynth 7.4s、docdelta UNRUN 0.2s、metricsdoc 0.5s、docnumsynth 1.3s、docnum 0.2s，共 100s）；`docdelta` 需在 `git commit` 前有未提交 `.md` 差异，故回填后复跑记录于末条。
- 前端 pre-commit 钩子产生新 lint-staged 备份 `0b936218c455f4530582c71bb4fffc370da3308b`（树 `9bcf364a5a425be015982a995e5fb2676e42f0ab` 与前端提交树逐字节相同，6 文件改动已全部落地）；只读悬挂审计首次因此新增 1 枚报红。已按归档约定用 `git commit-tree` 以旧归档 tip `6018b44...` 与备份为双父创建归档提交 `a46e78fa04813bccf598586eae2561064fbdf5a6` `archive: lint-staged backup 0b93621 (b539)` 并更新 `refs/archive/lint-staged-backups`，在基线 `dispositions` 写入整树 diff 为空的逐枚证据后执行 `python scripts\dangling_audit.py --update-baseline` 登记 `archived` 段（353→354 枚）；复跑只读审计 EXIT=0，根仓 11 / 后端 4 / 前端 26 合计 **41 枚**，基线一致无新增。
- graphify：根仓首次提交后执行 `graphify update .`（`_b539_graphify.log`），增量重提取 **23/2731** 个扫描文件（AST 缓存 0/60），重建 **45341 nodes / 94618 edges / 1718 communities**（b538 为 45315 / 94595 / 1694）；416 个已保存标签，1718 个社区按 hub 重命名 246 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`、2 个测试文件无符号；`graphify-out/graph.json` **50,356,378 bytes**，产物被 `.gitignore` 忽略，不入库。
- 回填后文档门禁与手工守卫复跑：`python scripts\run-gates.py --only doc --log _b539_docgate2.log` **7 把全 PASS**（docgate 2.4s、dupdoc 0.6s、docdeltasynth 6.7s、docdelta 0.5s、metricsdoc 0.4s、docnumsynth 1.2s、docnum 0.2s，共 12s）；11 把手工文档守卫全部 **EXIT=0**（md_table_guard 549 份、doc_heading_guard 无重号/悬空引用、doc_entry_glue_scan 549 份 0 粘连、doc_dup_guard 549 文件 0 红、md_surface 三把同面 549 份、doc_delta_guard 本轮 2 份 .md 差异 0 缺失/0 抄本、doc_baseline_check 基线一致、n_claim_check 473 份 quality-batch、doc_num_guard 一致、n_ref_check 未在册 0、eol_discipline 三仓 OK）。

## 9. 文件清单

- 修改：`stepby-axum/src/common/upload.rs`
- 修改：`stepby-axum/src/common/upload_chunk.rs`
- 修改：`stepby-axum/src/service/op_recording.rs`
- 修改：`stepby-axum/src/service/data_rule_service.rs`
- 修改：`stepby-vue/src/utils/slugFilename.ts`
- 修改：`stepby-vue/src/utils/slugFilename.test.ts`
- 修改：`stepby-vue/src/utils/dataRuleRules.ts`
- 修改：`stepby-vue/src/utils/dataRuleRules.guard.test.ts`
- 修改：`stepby-vue/src/utils/apiCache.ts`
- 修改：`stepby-vue/src/utils/apiCache.test.ts`
- 修改：`docs/optimization/dangling-audit-baseline.json`
- 新增：`docs/optimization/quality-batch-539-2026-12-16.md`
- 修改：`CHANGELOG.md`