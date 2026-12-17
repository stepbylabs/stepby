# 十轮质量循环台账 b592–b601（2026-12-18）

- 日期：2026-12-18
- 起点：根 `39176d649b3647042cac7da3b0921a5b19bdb3ca` / 后端 `c0baf9135603ce80018963ca00db8f58267cdc38` / 前端 `2f77706cf7fe5992729356892cd9be650010d85e`（三仓 clean，b591 终态）
- 性质：P0/P1 列表筛选与排序全链路补齐、筛选输入归一化、上游错误日志脱敏，以及查询 DTO 接线常驻护栏
- 边界：按用户要求本轮只运行变化面、影响面与新增功能的测试、静态检查和构建；全量测试留给每十轮会话的定期批次；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用已知环境边界

## 1. 先看未完成项与方案比较

| 候选问题 | 可选方案 | 结论与采用理由 |
| --- | --- | --- |
| 岗位查询 DTO 已声明 `begin_time` / `end_time` 但服务层、仓储层完全未使用 | A. 删除 DTO 字段并移除前端时间控件；B. 补齐 `parse_query_range` → 仓储闭区间过滤 → 列表/导出同口径，并补回归测试 | 采用 B：生产与前端已有该筛选契约，直接删除会让既有调用方丢失能力；复用全站统一时间解析与闭区间语义，非法/倒置区间返回 400，避免静默退化为全量 |
| 定时任务列表缺创建时间区间且界面未展示创建时间 | A. 仅前端本地过滤当前页；B. 后端 DTO/仓储过滤、列表与导出同口径，前端增加日期区间与创建时间列、排序 | 采用 B：本地过滤会导致 total 与分页不一致且无法跨页；复用 `parse_query_range` 和既有 `sys_job` 排序白名单，与岗位页同构 |
| 参数设置、字典类型、OAuth 提供商、WebHook 页面后端已支持白名单排序但表头未接入 | A. 每页各写一套排序状态；B. 统一接入 `useCrudTable.supportsSort`、`handleSortChange`、`useSortArrow` 与 `sortable="custom"` | 采用 B：沿用全站单一排序设施，自动归第 1 页并同步 URL，重置清空排序态；后端白名单已存在，无需新增接口 |
| 公告管理后端已支持时间区间但前端缺控件 | A. 新增独立接口参数名；B. 复用 `addDateRange` 与 `params[beginTime]` / `params[endTime]` | 采用 B：与全站日期区间参数约定一致；把 `dateRange` 纳入 `hasQueryFilter` 并在重置时清空，避免“有筛选值但空态判断错误” |
| 文件列表文件名/扩展名筛选大小写、空白、前导点处理不一致 | A. 前端做输入格式化；B. 后端统一归一化后再比较，空值视作未指定 | 采用 B：接口直接调用同样生效，避免绕过前端；文件名 trim + 小写包含匹配，扩展名 trim + 去前导点 + 小写精确匹配，输入 `.` 或空白不会形成永远无命中的假筛选 |
| OAuth 回调 `error` 原样进入日志且 `error_description` 从未记录 | A. 不记录描述；B. 新增日志归一化函数，控制字符转空格、折叠空白、按字符截断，并记录归一化后的描述 | 采用 B：既补齐排障上下文，又防止第三方可控参数伪造多行日志或灌入超大片段；响应体仍只走既有白名单文案，不暴露原始上游串 |
| 查询 DTO 声明过滤/排序字段但未接线的问题重复出现 | A. 只靠逐页人工检查；B. 新增扫描生产源码的常驻测试锁，区分列表区间解析与日志清理区间解析 | 采用 B：合成违规与合规对照双向验证；允许 `parse_query_range` 与日志清理专用的 `parse_cleanup_range`，避免误伤真实已接线的清理 DTO |

## 2. 十轮真实实现清单

| 轮次 | 批次 | 发现的问题 | 真实改动 | 守卫与测试 |
| --- | --- | --- | --- | --- |
| R1 | b592 | 岗位 DTO 声明了时间字段但列表/导出均未生效 | 后端 `sys_post` 仓储 `find_page_filtered` 增加创建时间闭区间；`SysPostService::get_post_page` 与 `export_posts` 调用 `parse_query_range` 并传入边界。前端岗位页新增日期区间、可排序列、`orderByColumn` / `isAsc`、`addDateRange`、重置清区间，类型与中英文文案补齐 | 后端 `post_page_and_export_apply_create_time_range` 真迁移 SQLite 验证列表/导出命中 2026 行、倒置区间 400；前端 `post/index.guard.test.ts` |
| R2 | b593 | 参数设置页表头不可排序，重置还被本地包装覆盖 | 前端参数页启用 `supportsSort`、表头排序列、`sortArrow`、`handleSortChange`，移除本地 `resetQuery` 覆盖并删掉多余导入，统一由 `useCrudTable` 重置排序态 | 前端 `config/index.guard.test.ts` |
| R3 | b594 | 字典类型页表头不可排序且本地重置覆盖 | 前端字典类型页启用 `supportsSort`、表头排序列、`sortArrow`、`handleSortChange`，移除本地 `resetQuery`；补全 `dictType` 列的 `prop` 让表头排序绑定真实字段 | 前端 `dict/index.guard.test.ts` |
| R4 | b595 | 定时任务查询缺创建时间区间，界面也没有创建时间列与排序 | 后端 `JobQueryDto` 增加 `begin_time` / `end_time` 并兼容 `params[...]` 别名；仓储增加闭区间过滤；`get_job_page` 与 `export_jobs` 统一走 `parse_query_range`。前端任务页新增日期区间、创建时间列、可排序列、类型扩展与守卫 | 后端 `job_page_and_export_apply_create_time_range` 真迁移 SQLite 验证列表/导出与 400；前端 `job/index.guard.test.ts` |
| R5 | b596 | 文件名/扩展名筛选空白、大小写与前导点口径不一致 | 后端文件处理器新增 `normalize_file_name_filter` 与 `normalize_ext_filter`；列表按归一化后的关键字做大小写不敏感包含、扩展名去点精确匹配；空串与孤立 `.` 视作未指定 | 后端 `normalize_file_filters_trims_and_normalizes_ext_dot` 与既有文件测试 7 条通过 |
| R6 | b597 | OAuth 回调上游错误原文进日志，描述字段丢失且可被控制字符注入 | 后端新增 `sanitize_oauth_upstream_log`，将控制字符转空格、折叠连续空白、按字符截断（错误 128、描述 512，超长追加省略号）；回调日志分别记录归一化后的错误与描述，空描述不输出字段；响应文案逻辑不变 | 后端 `oauth_upstream_log_sanitizer_folds_control_chars_and_truncates` |
| R7 | b598 | 公告管理缺创建时间筛选控件 | 前端公告页新增日期区间、`addDateRange` 传参、重置清区间，并把 `dateRange` 纳入 `hasQueryFilter`；类型增加 `params`，中英文新增文案 | 前端 `notice/index.guard.test.ts` |
| R8 | b599 | OAuth 提供商页表头不可排序 | 前端提供商页启用 `supportsSort`、排序列、`sortArrow`、`handleSortChange`，移除本地重置覆盖；类型增加排序参数；为启停列补 `prop="enabled"` | 前端 `oauth/provider/index.guard.test.ts` |
| R9 | b600 | WebHook 列表表头不可排序 | 前端 WebHook 页启用 `supportsSort`、排序参数、`sortArrow`、`handleSortChange`；保留自定义 `handleQuery` / `resetQuery` 对事件类型数组的同步与导出参数逻辑，排序接入不破坏原链路 | 前端 `webHook/index.guard.test.ts` |
| R10 | b601 | 查询 DTO 声明过滤/排序字段但未接线的问题可能复发 | 后端新增 `handler/query_dto_filter_guard.rs` 并在 `handler/mod.rs` 注册：扫描生产源码中名称含 `Query` 的 `pub struct`，要求 `begin_time` / `end_time` 成对且文件调用 `parse_query_range` 或 `parse_cleanup_range`，要求 `order_by_column` 伴随 `resolve_column` 或 `camel_to_snake` 解析 | 后端 `query_filter_dto_fields_are_really_wired` 全仓扫描 + `guard_catches_synthetic_unwired_query_struct` 双向合成对照 |

## 3. 横向排查与影响面核查

| 检查面 | 方式 | 结果 |
| --- | --- | --- |
| 岗位/任务列表与导出同口径 | 两个服务都在列表和导出入口各自调用同一 `parse_query_range` 并把同一组边界传给仓储 | 已核查；新增测试同时断言列表与导出行数/主键一致 |
| 前端分页、URL、重置 | 各页统一接入 `useCrudTable.supportsSort` 与 `useSortArrow`；已移除自写重置以消除排序态残留 | 已核查；7 个页面守卫测试覆盖排序属性、方向派生、重置清区间等接线 |
| 时间参数兼容性 | 后端兼容 `beginTime` / `endTime` 与 `params[beginTime]` / `params[endTime]`；前端走共用 `addDateRange` | 已核查；旧客户端不传时行为与改造前一致，非法/倒置区间返回 400 |
| 文件筛选归一化 | 归一化在后端列表入口执行，不依赖前端输入格式 | 已核查；空白、`.`、大小写、前导点均有单测覆盖，空值不会变成永久无命中 |
| OAuth 日志边界 | 归一化函数只用于 tracing，原始错误值仍用于既有白名单匹配，用户响应不拼接上游原文 | 已核查；控制字符、超长截断、纯空白输入均有单测覆盖 |
| 全仓 Query DTO 扫描 | 护栏遍历 `prod_scan::rel_paths("src")` 生产源码并跳过 entity | 首轮实际抓出 `LogininforCleanQuery` / `OperLogCleanQuery` 两个日志清理 DTO，确认它们走 `parse_cleanup_range` 属真实接线后放宽为识别两类规范解析函数，复跑通过 |
| 测试与文档 | 变化面测试、格式化、静态检查、构建、文档守卫与悬挂审计 | 结果见下节；本轮不执行全量测试 |

## 4. 验证证据

| 命令或检查 | 最终结果 |
| --- | --- |
| 后端 `cargo test --lib post_page_and_export_apply_create_time_range` | 1 passed、0 failed |
| 后端 `cargo test --lib job_page_and_export_apply_create_time_range` | 1 passed、0 failed |
| 后端 `cargo test --lib handler::file_handler::` | 7 passed、0 failed |
| 后端 `cargo test --lib oauth_upstream_log_sanitizer_folds_control_chars_and_truncates` | 1 passed、0 failed |
| 后端 `cargo test --lib handler::query_dto_filter_guard::` | 2 passed、0 failed |
| 后端 `cargo fmt -- --check` | EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0，零 warning |
| 前端目标 Vitest 7 个页面守卫文件 | 7 files passed，13 tests passed |
| 前端 `npm run lint`（`--max-warnings=0`） | EXIT=0 |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run build:prod` | EXIT=0 |
| 前端变更文件 Prettier `--check` | 全部匹配 Prettier 代码风格 |
| 文档与悬挂审计 | 见本批收尾记录 |

验证过程中实际发现并修正的问题：岗位时间测试夹具误带了 `post_name="b592"` 而插入行不含该关键字，已改为不过滤名称；护栏首跑误报两个日志清理 DTO，核实其真实使用 `parse_cleanup_range` 后修正判据；字典类型表头缺 `prop="dictType"` 导致排序与守卫同时失配，已补全；首次改造后 Prettier 报 9 个文件样式差异，已统一格式化并复检通过。

## 5. 文件清单

- 新增：`docs/optimization/quality-loop-10-2026-12-18.md`
- 后端新增：`stepby-axum/src/handler/query_dto_filter_guard.rs`
- 后端修改：`stepby-axum/src/handler/mod.rs`、`src/handler/file_handler.rs`、`src/repository/sys_job.rs`、`src/repository/sys_post.rs`、`src/service/sys_job_service.rs`、`src/service/sys_oauth_service.rs`、`src/service/sys_post_service.rs`
- 前端修改：`stepby-vue/src/views/system/post/index.vue`、`src/views/system/config/index.vue`、`src/views/system/dict/index.vue`、`src/views/monitor/job/index.vue`、`src/views/system/notice/index.vue`、`src/views/system/oauth/provider/index.vue`、`src/views/system/webHook/index.vue`
- 前端类型与文案：`stepby-vue/src/types/api/system/post.ts`、`src/types/api/system/notice.ts`、`src/types/api/monitor/job.ts`、`src/types/api/oauth.ts`、`src/i18n/locales/zh-CN/system.ts`、`src/i18n/locales/en-US/system.ts`
- 前端新增测试：`stepby-vue/src/views/system/post/index.guard.test.ts`、`src/views/system/config/index.guard.test.ts`、`src/views/system/dict/index.guard.test.ts`、`src/views/monitor/job/index.guard.test.ts`、`src/views/system/notice/index.guard.test.ts`、`src/views/system/oauth/provider/index.guard.test.ts`、`src/views/system/webHook/index.guard.test.ts`
- 根仓修改：`CHANGELOG.md`、`docs/optimization/admin-console-audit-2026-12-18.md`

## 6. 收尾记录

- 后端提交：`aa660fe4fb7d216146787e79055a44b24eb51927` `feat(backend,b592-b601): wire list filters, normalize file/oauth logs, add query DTO guard`（8 文件，+406 / -12；工作树 clean）。
- 前端提交：`81f42f13eb4ca4f9bb45829b9fe9dda23565c5c4` `feat(frontend,b592-b601): wire list sorting and date filters across admin pages`（20 文件，+597 / -70；工作树 clean）。
- 文档门禁：`python scripts/run-gates.py --only doc --log _b601_docgate.log` 结果 **PASS 7 / FAIL 0 / UNRUN 0（229s）**；`docgate` 219.5s、`dupdoc` 1.2s、`docdeltasynth` 6.2s、`docdelta` 0.5s、`metricsdoc` 0.7s、`docnumsynth` 1.3s、`docnum` 0.2s。11 项手工守卫（`md_table_guard.py`、`doc_heading_guard.py`、`eol_discipline.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`doc_num_guard.py`、`n_claim_check.py`、`md_surface.py --consistency`、`doc_baseline_check.py --gate`、`n_ref_check.py --gate`、`doc_delta_guard.py`）均 EXIT=0。
- 悬挂提交审计：前端提交时 lint-staged 生成备份 `88a1a365993840db965e9db2ac7f91333475628a`（tree `4235e7cbf1d1def9e62657361f1360f2c175669b`，与前端 HEAD `81f42f13eb4ca4f9bb45829b9fe9dda23565c5c4` 的 tree 相同，`git diff --name-only 88a1a36 HEAD` 为空）；已以旧归档 tip `8992a02f699af2bce367e3e092307bc0109f1aa2` 与备份为父生成归档包装 `2a93a8d68c2ad45f0575b40774fcca88af7ba33a` 并前移 `refs/archive/lint-staged-backups`，旧 tip 与备份均经 `merge-base --is-ancestor` 核对可达；已在 `docs/optimization/dangling-audit-baseline.json` 写入逐枚证据并执行 `dangling_audit.py --update-baseline`（archived 段登记前端 379 枚），复跑 `dangling_audit.py` 为 EXIT=0（三仓不可达提交合计 43 枚，全部在基线内）。
- 根仓提交：`3aacc35b036220612be480e2cf113682ed73398e` `docs(quality,b592-b601): record ten-round quality loop, audit updates and dangling baseline` 已提交 `CHANGELOG.md`、`docs/optimization/admin-console-audit-2026-12-18.md`、`docs/optimization/quality-loop-10-2026-12-18.md`、`docs/optimization/dangling-audit-baseline.json` 与两个子仓 gitlink；根仓 gitlink 与后端 HEAD `aa660fe4fb7d216146787e79055a44b24eb51927`、前端 HEAD `81f42f13eb4ca4f9bb45829b9fe9dda23565c5c4` 一致。本收尾记录随后随根仓最终收尾提交入库，三仓工作树均为 clean。