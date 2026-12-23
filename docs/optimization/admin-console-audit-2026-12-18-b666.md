# Stepby 后台管理全链路核查优化方案（2026-12-23 b666）

> 本轮性质：按用户选定推荐顺序推进 **P2「存量质量债——WebHook / 消息渠道旧数据清理策略评估，必要时补死信归档/导出」**。核查发现消息发送记录（`sys_msg_send_log`）存在「失败终态永远清不掉」「手工清空会把待重试队列一起删掉」「没有导出/死信归档入口」三项真实缺陷；WebHook 推送记录已在 b658/b661 具备死信筛选、同步/异步导出、批量重放与按 `create_time` 的有界保留，本轮只做评估结论登记，不重复加表/加配置。全部为真实实现，无占位/TODO/mock；不改数据库 schema/迁移/权限键/菜单/路由表，主库与 8080 零写入。

## 1. 现状复核、方案比较与同类检索

### 1.1 起点与现状取证

起点三仓 clean、stash 0：root `fdd42f228c25ed7dad607788cdf18bd53ba235c1`、stepby-axum `61e3bf09818f0374430f60a6722cb89879cb4939`、stepby-vue `bc4d44856ff10fa7881e79aca159d0428bda5aa3`。

| 对象 | 旧实现（回码取证） | 缺陷/结论 |
| --- | --- | --- |
| `sys_msg_send_log` 保留期清理 | `SysMsgSendLogRepository::delete_older_than` 过滤 `send_time IS NOT NULL AND send_time < cutoff` | 成功记录（`status='0'`）有 `send_time` 可清；**失败终态（`status='1'`，重试耗尽/渠道缺失/参数坏行）的 `send_time` 恒为 NULL**，这类死信永远不满足条件，表只增不减；另有认领后进程崩溃留下的 `status='2'` 且 `retry_count >= max_retry_count` 僵尸行，`find_pending_retry` 永不选中，同属漏清 |
| `sys_msg_send_log` 手工清空 | `clean(limit, tenant_scope)` 无差别 `DELETE`；`Some(limit)` 分支还拼裸 SQL `format!("DELETE ... LIMIT {l}")` | 会把 `status='2'` 待重试队列一起清空，静默丢失尚未投递的通知；`Some(limit)` 选中后直接按 ID 删存在与 `markPending` 并发时误删刚回到队列行的窗口；裸 SQL 不利于跨库与形状锁审计 |
| 消息发送记录导出 | 无同步/异步导出端点，前端发送记录页只有新增/删除/清空/重试/标记待重试/远程搜索/列设置 | 管理员无法在保留期清理前把失败终态（死信）按同一筛选导出归档 |
| WebHook 推送记录 | b658/b661 已落地死信过滤、同步+异步导出、批量重放；保留期按 `create_time` 清理（含死信，有界保留） | 评估结论：无需新增 schema/配置，既有导出与重放已满足死信归档需求；按创建时间有界保留是设计行为，不修改 |
| 同类清理入口 | `rg "delete_older_than\\(cutoff, None\\)" src` 命中 audit_change / job_log / logininfor / web_hook_log / msg_send_log | 其余均为按 `create_time`/`operated_at` 等非队列语义单列清理；仅消息发送记录存在「待重试队列」需要终态谓词区分，其余无同类丢队列问题 |

### 1.2 方案比较与采用

| 编号 | 缺口 | 方案比较 | 采用 |
| --- | --- | --- | --- |
| A | 失败终态死信永不清理、僵尸待重试漏清 | A 把清理改成按 `send_time` 兜底或按 `status='1'` 无时间限制全删（丢保留期语义）；B 以 `create_time < cutoff` + 唯一终态谓词（成功/失败终态 + 额度耗尽的僵尸待重试 + 旧数据 `status IS NULL AND send_time IS NOT NULL`）清理；C 不做保留期清理只加导出 | B：保留期语义不变且跨库可判；`status='2'` 仍有重试额度者永不清理；僵尸待重试不可再投递故按终态收敛 |
| B | 手工清空误删待重试队列且 limit 分支裸 SQL | A 清空前先 SELECT 再循环删（更宽竞态）；B 统一走 SeaORM 查询/删除并共用终态谓词，`Some(limit)` 选中后删除时再次带终态谓词封住并发改判窗口；C 保留裸 SQL 只加 `WHERE status IN ('0','1')` | B：与保留期共用 `terminal_send_log_condition()` 单一事实源；无裸 SQL；待重试保留，`limit`/租户过滤语义维持 |
| C | 消息发送记录无死信归档导出 | A 为消息记录新建异步导出模块 + 新导出任务元数据 + 新权限键；B 复用列表查询构造与列表权限 `system:msg:log:list`，新增同步 `POST /system/msg/log/export`（上限 `EXPORT_MAX_ROWS`，复用 `export_to_excel` 的资源闸/截断标记/下载头/本地化/列宽能力）与前端 `useExport` 按钮；C 只给前端加 CSV 导出（绕开后端权限/租户/筛选） | B：列表与导出共用 `query_send_logs`（过滤/时间/排序白名单/`tenant_scope` 同口径），`status='1'` 即死信归档；复用已有权限不新增权限种子/迁移；导出走公共唯一构造点自动进入资源闸与 `X-Export-Truncated` 契约 |
| D | WebHook 旧数据清理与归档策略 | A 也无差别加归档表/新配置；B 评估既有 b658/b661 能力并登记结论；C 改变 WebHook 保留期口径 | B：WebHook 已有死信过滤/导出/重放且 `create_time` 有界保留；本轮只在报告与台账记录评估结论，不重复建设 |

### 1.3 横向同类检索与影响面（四维）

| 修复点 | 检索键 | 四维命中与逐点判定 | 影响面/验证 |
| --- | --- | --- | --- |
| 清理/清空丢弃待重试队列 | `delete_older_than(cutoff, None)`、`\.clean\(`、`send_time IS NOT NULL`、`execute_unprepared` | 同一判据：全仓 `delete_older_than` 调用点逐一复核，仅消息发送记录有队列状态；同一入口：仓储 `delete_older_than` / `clean` 与调度 `clean_send_logs_expired` / handler `clean_send_logs` 全部对齐终态谓词；同一渲染分支：无；共享工具：`terminal_send_log_condition()` 为两入口唯一谓词 | 保留期与手工清空均只删终态；`scheduler/mod.rs` 过时注释同步修正；单元/集成测试覆盖成功、失败终态、待重试保留、僵尸待重试清理、`status IS NULL` 兼容、边界 cutoff、租户过滤、limit 分支 |
| 读后删竞态 | `clean(` 里 SELECT ids → `delete_many().is_in(ids)` | 同一判据：删除语句同时带终态谓词；同一入口：`clean(Some(limit))`；同一渲染分支：无；共享工具：同一 `terminal_send_log_condition()` | 选中后并发被 `markPending` 改回 `status='2'` 的行不再被误删；`clean(None)` 原本单条 DELETE 已带谓词 |
| 列表/导出口径漂移 | `get_send_log_page`、`export_send_logs`、`find_page_filtered` | 同一判据：两入口都调唯一 `query_send_logs`（`parse_query_range`、排序白名单、`tenant_scope` 共用）；同一入口：列表 handler `send_log_list` 与导出 handler `send_log_export` 共用 `SendLogQueryDto`；同一渲染分支：前端列表与 `useExport` 使用同一 `queryParams`+`dateRange`；共享工具：`send_log_status_label` 状态翻译与列表前端 `msg.log.status.*` 同词，未知 code 原样保留 | 导出筛选/排序/租户与列表一致；单元测试实证租户 1 只导出本租户 `status='1'` 死信且与列表同集同序，平台视角含租户 2；集成测试真实 HTTP 表单导出返回 xlsx（ZIP 魔数 + Content-Type + 下载头） |
| 权限与 OpenAPI/路由 | `PERM_ROUTE_TABLE`、`PROTECTED_ROUTES`、`ApiDoc`、`test_msg_log_perms` | 同一判据：导出复用 `system:msg:log:list`，不新增权限键；同一入口：路由 `sys_msg_router.rs`、权限映射/保护清单、OpenAPI `docs.rs`、handler `#[utoipa::path]` 同步；同一渲染分支：按钮 `v-hasPermi="['system:msg:log:list']"`；共享工具：导出走 `common::excel::export_to_excel` 公共构造点（资源闸/截断头/下载头） | `docs::tests` 5 passed；OpenAPI 审计 488/488/488/412 债务 0；`test_msg_log_perms` 通过；导出端点自动进入 `export_gate` 前置拒绝与 `EXPORT_MAX_ROWS` 截断契约 |
| 旧数据清理评估结论 | `WebHook`、`web_hook_log`、`dead_letter`、`replay_dead_letters`、`export_logs` | 同一判据：WebHook 清理按 `create_time` 有界保留；同一入口：列表/同步导出/异步导出/批量重放均已有死信过滤；同一渲染分支：前端 WebHook 推送记录页已有死信筛选/重试/导出（b661）；共享工具：无新增重复实现 | 评估结论写入本报告与主台账，不新增 schema/配置/权限，主库/8080 零写入 |
| 文案与确认提示 | 前端 `confirmClean`、后端 locale `msg.send_status.*`、`excel.sheet.msg_send_log` | 同一判据：中英双语同步更新；同一入口：清空按钮提示与后端状态翻译导出；同一渲染分支：发送记录页导出按钮与列表状态列同词；共享工具：无 | 前端 `export.link.test.ts` 4 tests + `markPending.link.test.ts` 6 tests；prettier 通过 |

## 2. 本轮改动文件与实现

| 仓库 | 文件/分组 | 改动 |
| --- | --- | --- |
| axum | `src/repository/sys_msg_send_log.rs` | 新增唯一谓词 `terminal_send_log_condition()`（成功/失败终态 + `retry_count >= max_retry_count` 的僵尸待重试 + `status IS NULL AND send_time IS NOT NULL` 旧数据终态；仍有额度的 `status='2'` 永不清理）；`delete_older_than` 改按 `Column::CreateTime.lt(cutoff)` + 终态谓词 + 可选租户；`clean` 改 SeaORM 查询/删除、去掉裸 SQL，limit 分支删除时再次带终态谓词封住并发改判窗口；新增/扩充单测覆盖终态/待重试/僵尸待重试/边界/租户/limit |
| axum | `src/service/sys_msg_service.rs` | 抽取唯一 `query_send_logs` 供列表与导出共用（过滤/时间区间/排序白名单/`tenant_scope`）；新增 `export_send_logs`（offset=0、limit=`EXPORT_MAX_ROWS`）；`SendLogQueryDto` derive `ToSchema`；清理注释更新；新增 `b666_export_send_logs_matches_list_filters_and_tenant_scope` |
| axum | `src/handler/sys_msg_handler.rs` | 新增 `POST /system/msg/log/export` handler `send_log_export`（utoipa、`LenientForm<SendLogQueryDto>`、强制 pageNum=1/pageSize=MAX、导出列、状态逐行翻译）；新增 `send_log_status_label`（0/1/2 用 `msg.send_status.*`，未知原样）与单测；修正文档注释重复行 |
| axum | `src/service/export_columns.rs` | 新增 `msg_send_log_columns()`（`logId,templateCode,channelCode,toAddr,subject,status,retryCount,lastError,sendTime,createTime`，retry 输出 `retry/max`）与键稳定性单测 |
| axum | `src/router/sys_msg_router.rs`、`src/middleware/permission.rs`、`src/docs.rs` | 注册 `/system/msg/log/export`（位于动态 `{logIds}` 前）；权限映射复用 `system:msg:log:list` 并加入 `PROTECTED_ROUTES`/测试断言；OpenAPI paths 登记 `send_log_export` |
| axum | `locales/zh-CN.yml`、`locales/en-US.yml` | 新增 `msg.send_status.success/failed/pending` 与 `excel.sheet.msg_send_log` |
| axum | `src/scheduler/mod.rs` | 同步保留清理注释为「按 create_time 清理终态 + 仍可重试的 status='2' 保留 + 额度耗尽僵尸待重试清理」 |
| axum | `src/integration_tests/retention_cleanup.rs`、`src/integration_tests/sys_msg.rs` | 保留清理集成测试重写为终态/待重试/新鲜/边界多 case；生命周期集成测试新增真实 HTTP 表单导出 xlsx 断言（ZIP 魔数、xlsx Content-Type、下载头） |
| vue | `src/views/system/message/log/index.vue` | 引入 `useExport('/system/msg/log/export','msg_send_log')`，工具条新增导出按钮（`system:msg:log:list`、重入闸 loading、`addDateRange(queryParams,dateRange)` 透传当前筛选/时间范围） |
| vue | `src/i18n/locales/zh-CN/system.ts`、`src/i18n/locales/en-US/system.ts` | 新增 `msg.log.btn.export`；`msg.log.tip.confirmClean` 明确「清空终态、保留尚有重试额度的待重试记录」 |
| vue | `src/views/system/message/log/export.link.test.ts`（新建） | 4 条静态链路守卫：前端接线/权限/筛选透传、后端列表导出共用查询与上限、仓储终态谓词与禁止裸 SQL、双语文案与待重试说明 |

> 未改数据库 schema/迁移/权限键/菜单/路由注册表；未触碰生产容器（`stepby-backend`/`stepby-frontend`/`stepby-postgres-prod`/`stepby-redis-prod`）、主库与 8080；临时 Redis 容器仅用于集成测试并在结束后停止清除。

## 3. 实体表 → 后端 → 前端与前端 → 实体表影响面复核

- 实体表：`sys_msg_send_log` 无结构变更，仍为 `status` 0=成功 1=失败 2=待重试、`retry_count`/`max_retry_count`/`send_time`/`create_time` 既有列；无迁移/种子/索引变化。
- 后端链路：写入侧（send/retry 落库 `status`/`retry_count`/`send_time`）不变；调度清理 `clean_send_logs_expired` → `delete_older_than` 按 `create_time` + 终态谓词；手工清空 `clean_send_logs` → `clean` 同谓词且按 `tenant_scope` 限定，保留仍有额度的待重试行；列表 `get_send_log_page` 与导出 `export_send_logs` 共用 `query_send_logs`；导出 handler 走 `export_to_excel` 公共构造点（资源闸/截断头/下载头/本地化），权限复用 `system:msg:log:list`；OpenAPI 路径与权限元数据测试通过。
- 前端链路：发送记录页按钮调用 `useExport` 同步 POST 表单，透传 `queryParams` + `dateRange`；无 API 模块新增（`api/system/msg.ts` 不走 `useExport` 直接函数）；状态列文案与导出状态翻译同词；清空确认文案与后端保留待重试语义一致。
- 中间层与门禁：`sys_msg_router` 静态导出路由在动态 `{logIds}` 前；`PERM_ROUTE_TABLE`/`PROTECTED_ROUTES`/`docs.rs` 三处同步；静态矩阵 39 节、文档门禁、手工守卫、Graphify 与悬挂审计实测见 §5、§6。

## 4. 十轮循环核查记录

| 轮次 | 方向 | 实际检查与发现 | 处置与结果 |
| --- | --- | --- | --- |
| R1 | 保留清理语义回码 | 旧 `delete_older_than` 按 `send_time IS NOT NULL < cutoff`，失败终态 `send_time` 恒 NULL 永不清理 | 改按 `create_time < cutoff` + 终态谓词；单测覆盖过期成功/失败终态清理与新鲜/边界保留 |
| R2 | 手工清空同族排查 | `clean` 无差别 DELETE，limit 分支裸 SQL 会清掉 `status='2'` 待重试队列 | 统一 SeaORM 查询/删除并共用终态谓词；新增 limit/租户/待重试保留单测 |
| R3 | 僵尸待重试边界 | 认领 `claim_retry` 后崩溃会遗留 `status='2'` 且 `retry_count >= max_retry_count`，`find_pending_retry` 永不选中，仍占表且旧谓词漏清 | 终态谓词加入 `status='2' AND retry_count >= max_retry_count`；保留期单测新增僵尸行清理断言 |
| R4 | 并发读后删窗口 | `clean(Some(limit))` 先 SELECT ids 再按 ids DELETE，期间被 `markPending` 改回 `'2'` 的行会被误删 | DELETE 再带终态谓词；`clean(None)` 单条 DELETE 自带谓词 |
| R5 | 列表/导出单一查询与租户 | 需避免列表与导出各写过滤/排序/租户；`tenant_scope` 对租户操作者仅本租户、平台全量 | 抽取 `query_send_logs` 共用；服务单测验证租户 1 只导本租户 `status='1'` 且与列表同集同序，平台含租户 2 |
| R6 | HTTP 导出链路与前端接线 | 同步导出需表单解析、xlsx 字节与下载头、权限复用、按钮透传筛选 | 新增 `test_msg_send_log_lifecycle` 真实 HTTP 导出断言通过；前端 `export.link.test.ts` 4 tests + 既有 6 tests 通过；prettier 归一 |
| R7 | 权限/路由/OpenAPI 对账 | 新 path 需同时登记路由、权限表/保护清单、OpenAPI 与测试清单 | `test_msg_log_perms` 1 passed、`docs::tests` 5 passed；`openapi_route_audit.py` 488/488/488/412 债务 0，selftest 14 组 OK |
| R8 | 集成测试真实 Redis 前提 | 本机 6379 无监听，`TestContext` 连接失败（非断言失败） | 自建临时容器 `stepby-test-redis-b666`（`redis:7-alpine` 映射本地 6379），复跑保留清理与生命周期集成测试均 1 passed，结束后停止清除；未触碰生产容器 |
| R9 | 静态/文档/手工门禁与结构图 | 代码注释、locale、报告与主台账/CHANGELOG/testing-guide 需同步；静态矩阵与文档门禁复核 | 见 §5 全量实测数字；首轮问题按日志修复后复跑 |
| R10 | 悬挂审计与三仓提交 | 提交前/后核对悬挂审计、三仓 clean、stash 0、根仓 gitlink 与子仓 HEAD 一致 | 实测与提交哈希见 §6 |

## 5. 验证结果汇总（真实输出）

| 验证项 | 命令/材料 | 结果 |
| --- | --- | --- |
| 后端仓库单测 | `cargo test --lib --offline sys_msg_send_log::tests -- --nocapture`（`_logs/b666_repo_test.log`） | **4 passed / 0 failed**（含终态/待重试/僵尸待重试/边界/租户/limit 清理） |
| 后端 b666 定向单测 | `cargo test --lib --offline b666 -- --nocapture`（`_logs/b666_b666_test.log`） | **3 passed / 0 failed**（handler 状态翻译、导出列键、service 导出筛选/租户/列表同口径） |
| 后端 docs/权限/列单测 | `cargo test --lib --offline docs::tests`、`test_msg_log_perms`、`service::export_columns`（`_logs/b666_docs_test.log`、`b666_perm_test.log`、`b666_cols_test.log`） | docs **5 passed**；权限 **1 passed**；列 **4 passed** |
| 后端集成测试（临时 Redis） | `it_ret_msg_send_log_clean_expired`、`test_msg_send_log_lifecycle`（`_logs/b666_retention_test.log`、`b666_msg_lifecycle_test.log`） | 各 **1 passed / 0 failed**（含真实 HTTP 表单导出 xlsx 断言）；临时容器已停止清除 |
| 后端格式/静态检查/构建 | `cargo fmt --all -- --check`、`cargo clippy --lib --tests --offline -- -D warnings`、`cargo build --offline`（`_logs/b666_fmt.log`、`b666_clippy.log`、`b666_build.log`） | 均 **EXIT=0**（clippy 50.93s，build 2m43s） |
| OpenAPI 审计守卫 | `python scripts/openapi_route_audit.py --selftest` / 本体（`_logs/b666_openapi_selftest.log`、`b666_openapi_audit.log`） | selftest **14 组判据 OK**；本体 **文档出口 488 / 声明 488 / 响应契约 488 / 运行面 path 412**，无文档端点 0，全绿 |
| 前端定向测试与静态 | `vitest run export.link.test.ts markPending.link.test.ts`、全量 eslint/typecheck/build、修改文件 `prettier --check`（`_logs/b666_vue_links.log`、`b666_vue_lint.log`、`b666_vue_typecheck.log`、`b666_vue_build.log`） | **2 files / 10 tests passed**；eslint/typecheck/build/prettier 均 **EXIT=0** |
| 静态审计矩阵 | `_logs/b666_run_static.ps1`（`_logs/b666_static_audits.log`） | **39 节全部 EXIT=0**（OpenAPI 488/488/488/412 债务 0、link 69/495/407/135（新路由 `/system/msg/log/export` 使 routes 494→495，已刷新 `scripts/link-audit-baseline.json` 后 `--gate` PASS、L1/L2 0、selftest 71 类 OK）、view 152/152、metrics 54 族/59 token、db_state 71 表 CRIT 0/WARN 1/INFO 5、recovery_gap 阻断 0/未定性 0） |
| 文档门禁 | `python scripts/run-gates.py --only doc --log _logs/b666_gates_doc.log` | **PASS 7 / FAIL 0 / UNRUN 0**（EXIT=0；首轮 docgate 报 `clean` 文档注释链接私有函数 `terminal_send_log_condition`，改普通反引号后复跑通过） |
| 手工守卫 | `_logs/b666_run_guards.ps1`（`_logs/b666_manual_guards.log`） | **11 项全部 EXIT=0**；`eol_discipline.py` 三仓行尾符合 `.gitattributes` |
| Graphify | `C:\Users\Jeff\.local\bin\graphify.exe update .`（`_logs/b666_graphify.log`，产物不入库） | EXIT=0，**51465 nodes / 108202 edges / 1743 communities** |
| 悬挂提交审计 | `python scripts/dangling_audit.py`（`_logs/b666_dangling_pre.log`、`b666_dangling_post.log`、`b666_dangling_update.log`） | 提交前 EXIT=0：**合计 20 枚与基线一致无新增**（stepby-vue archived 430 枚逐枚核对通过）；提交后首跑捕获 lint-staged 备份 `dee8293e`（树哈希 `3423ac8e` 与 HEAD `1c1e2d33` 逐字符相同、`git diff --name-only` 0 文件），已生成归档包装 `5401d333` 并入 `refs/archive/lint-staged-backups`（431 枚）并更新基线，复跑 EXIT=0 无新增 |
| 未验证边界 | 真实外部 SMTP/IM/WebHook/Alertmanager 联调；P1 deep-e2e 运行态数据集（缺 `STEPBY_TEST_USER`/`STEPBY_TEST_PASS`、Playwright 模块）；GitHub 远端 CI | 未联调/未触发，不 mock、不宣称通过；本批只测变化/影响面/新功能，非十轮全量回归 |

## 6. 收尾校验与提交

- 静态审计矩阵 **39 节全部 EXIT=0**（`_logs/b666_static_audits.log`；首轮 link-audit 因新增导出路由 routes 494→495 失败，刷新基线为 `{"tables":69,"routes":495,"apis":407,"pages":135}` 后复跑 link `--gate` PASS、selftest 71 类 OK，再整体重跑矩阵 39 节全绿）；文档门禁 **PASS 7 / FAIL 0 / UNRUN 0**（`_logs/b666_gates_doc.log`）；11 项手工守卫全部 **EXIT=0**（`_logs/b666_manual_guards.log`）；Graphify EXIT=0（**51465 nodes / 108202 edges / 1743 communities**，产物不入库，`_logs/b666_graphify.log`）；提交前悬挂审计 EXIT=0（**合计 20 枚与基线一致无新增**，stepby-vue archived 430 枚逐枚核对通过，`_logs/b666_dangling_pre.log`）；提交后首跑捕获 lint-staged 备份 `dee8293ea12b8817e5f219a10426754fc50c1c10`（WIP on main: bc4d4485，树哈希 `3423ac8e588af546a53688f7b4095cfa4ce8b96e` 与 HEAD `1c1e2d33` 逐字符相同、diff 0 文件），确认无独有内容后以旧归档 tip `9bb6a71f` 与本枚为父生成归档包装 `5401d333b2831c6b860537b95979f53a1743cf4b` 并入 `refs/archive/lint-staged-backups`（431 枚），补 dispositions 逐枚证据并 `--update-baseline` 登记，复跑 EXIT=0 无新增（`_logs/b666_dangling_update.log`、`b666_dangling_post.log`）。
- 三仓提交：stepby-axum `a4301fa7bbec585a8fdb0a33434a6c0722cf15d1`；stepby-vue `1c1e2d3346d3202ef3863bfe2528c1ea2b60b987`；root 文档/脚本/子模块指针提交 `919c150d96fbe295320f579f798b331490b256f9` + 收尾哈希记录/归档基线补提交（最终 HEAD、三仓 clean、stash 0、根仓 gitlink 与子仓 HEAD 一致核验见 `_logs/b666_git_verify.log`）。
- 未验证边界：无 `STEPBY_TEST_USER`/`STEPBY_TEST_PASS` 与 Playwright npm 模块，运行态 deep-e2e 数据集未刷新、未 mock；GitHub 远端 CI workflow 尚未实际触发；真实外部 SMTP/IM/WebHook/Alertmanager 服务未联调；b653 pending 窗口时序保持原登记边界。

## 7. 结论与后续优先级建议

本轮按用户选定推荐顺序完成 **P2 存量质量债中的「WebHook / 消息渠道旧数据清理策略评估，必要时补死信归档/导出」**：修复消息发送记录失败终态死信永不清理（改按 `create_time` + 唯一终态谓词）、修复手工清空误删待重试队列与 limit 裸 SQL/读后删竞态、把额度耗尽的僵尸待重试纳入终态、新增复用列表筛选/排序/租户/权限的同步导出与前端导出按钮、补真实 HTTP 导出集成测试与双语文案；评估确认 WebHook 既有死信筛选/导出/重放与 `create_time` 有界保留已满足要求，不重复加表/加配置。未改 schema/迁移/权限键/前端路由，主库与 8080 零写入。

下一批优先级建议（沿用用户选定列表顺序）：

1. **P1：运行态数据集刷新与 UNRUN 门禁**——具备可登录测试账号与 Playwright 浏览器环境后刷新 deep-e2e/console 豁免数据集并运行在线门禁，不 mock、不改写历史证据；GitHub 远端推送后实测 CI workflow。
2. **P2：通知渠道生产化剩余项**——SMTP STARTTLS 与 465 隐式 TLS 双模式真实本地桩复核、渠道健康/失败告警指标与死信自动重试→告警闭环按环境实施；真实外部通道联调。
3. **P2：OpenAPI 与存量债维护**——保持 488 操作与权限元数据双向锁；`db_state` 历史 `sys_oper_log` WARN 1 保持登记；历史文档悬挂仅在大规模重构时清理。
4. **P3：能力型增强**——ABAC/OPA/Cedar/ReBAC 外部策略引擎、云 KMS SDK 直连等按明确需求单独立项，不凭默认假设扩面。