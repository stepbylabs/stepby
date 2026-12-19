# Stepby 后台管理全链路核查优化方案（2026-12-20 b651）

> 本专题为 b650 §7 优先级排序中的 **P1：全链路质量复评与运营巡检（实体表→后端→前端逐页 + 既有 UNRUN 外部环境验证矩阵复核）**。
> 主题：按台账与既有 UNRUN 清单定向复评并收口预存缺陷，覆盖审计脚本解析盲区、异步任务错误可观测性、
> 恢复缺口守卫误报、过期豁免条目与运行态逐页巡检。真实实现，无占位、TODO、假功能、mock。

## 1. 现状复核、方案比较与本轮结论

### 1.1 现状复核

- **链路审计入口失败与真实盲区**：`node scripts/verify/link-audit.mjs --gate` 首跑报
  `routes=492 vs baseline 456`、`apis=406 vs baseline 374` 计数漂移；`exportPreset.ts` 有 5 处前端
  url 表达式无法静态判定。进一步回码核查发现更严重的盲区：`url: TEMPLATES_URL`、`url: SUBSCRIPTIONS_URL`
  这类直接常量引用因为表达式内没有字符串字面量，被 `exprToPath` 返回空并静默丢弃，涉及 4 个函数；
  加上 5 个模板串端点，共 9 个端点未经链路核对。
- **异步任务 Err 分支静默折叠**：`python scripts/iflet_ok_scan.py --gate` 报 6 处异步 `Result` Err 分支
  被 `if let Ok(...)` 静默折叠，分布在 4 个文件：`stepby-axum/src/service/async_export_service.rs` 2 处、
  `stepby-axum/src/service/async_import_service.rs` 2 处、`stepby-axum/src/service/async_task_control.rs` 1 处、
  `stepby-axum/src/handler/sys_task_handler.rs` 1 处。存储后端解析失败或任务预读 Err 被折成“跳过”，
  且无日志，失败清理或成功后清理会静默留下孤儿文件，删除任务前预读失败会静默遗漏异步产物清理。
- **恢复缺口检查误报与历史引用**：`python scripts/recovery_gap.py --gate --strict-docs` 失败两项：
  1. `stepby-vue/src/utils/deployProxy.guard.test.ts` 在测试字符串中写了整段
     `import { buildProxy } from './vite/proxy.ts'`，被导入扫描误判为测试文件自身的缺损引用，
     实际断言的是 `vite.config.ts` 文本。
  2. 历史台账 `docs/optimization/quality-batch-494-2026-12-15.md:134`、`495:149` 引用已更名旧路径
     `stepby-vue/src/composables/useChunkUploadAbort.ts`，现存实现为 b495 更名后的 `useUploadAbort.ts`。
- **守卫豁免条目腐化**：`python scripts/rust_hygiene_scan.py --gate` 的已定性豁免条目
  `("src/utils/xdb_reader.rs", "std::fs::read(path).ok()?")` 本轮零命中，原先 `.ok()?` 吞错已改为
  显式 match 加 WARN，属于失效豁免，继续保留会形成恒不命中的假豁免。
- **其他静态质量面复核通过**：`db_state_audit.py` 为 CRIT 0 / WARN 1 / INFO 5（表 71），WARN 为
  `sys_oper_log.json_result` 17 行超声明列宽的 b349 前存量历史审计行，代码已修，按审计留痕不改写历史行；
  `perm_key_audit.py` 为前端 176 键 / 324 引用 / 后端 546 键 / 已撤销 2；`openapi_route_audit.py` 为
  文档出口 366 / 声明 462 / 运行面 409，基线内无文档端点 93 条不扩大；敏感路由、配置结构、占位能力位、
  SQL 方言、secret argv、ts-rs 导出覆盖均通过。
- **运行态与外部环境复核**：8080 真实 dev 库按 72 条页面路由逐页被动采集，最终 72/72 路由全部
  `sig=0`（11 类信号全零）；本机外部环境矩阵复核事实为 `helm` 命令不存在、`docker info` 无法连接
  Docker daemon、`redis-server` 不存在且 127.0.0.1:6379 连接关闭，因此保持既有 UNRUN 环境项，
  不通过 mock 或伪造来宣称通过。

### 1.2 方案比较

- **总体路径**：A 只刷新基线/加允许项掩盖失败（会让 9 个端点永久失去链路保护，否决）；
  B 逐项回码修复真实缺陷并增强静态解析器，再刷新有事实依据的基线、保留真实 UNRUN 证据（采纳）；
  C 通过 mock Redis/Docker/Helm 让所有检查变绿（违反真实实现要求，否决）。
- **link-audit 解析盲区**：A 把前端 9 处 URL 改为重复字面量（破坏 DRY 且未来仍会复发，否决）；
  B 在 `extractRequests`/`exprToPath` 中增加同文件唯一 `const` 纯静态路径解析（结构化修复并覆盖未来同类，采纳）；
  C 给 9 个端点登记 allow（把审计盲区固化成白名单，否决）。
- **异步 Err 折叠**：A 删除检查脚本（失去全仓守门，否决）；B 改为显式 `match` 并在 Err 分支记录脱敏
  `tracing::warn!`，404 保持既有正常业务语义（采纳）；C 仅改注释不改行为（仍无日志，否决）。
- **恢复缺口误报与历史引用**：A 改写历史台账把旧路径替换掉（篡改历史记录，否决）；B 把测试期望串
  拆分为等价拼接避免被当成真实 import，并对 2 条历史更名引用在 `recovery_gap_allow.json` 登记
  “历史记录 + 原因 + refs”（采纳）；C 放宽 `--strict-docs` 门槛（掩盖未定性悬挂，否决）。
- **过期守卫豁免**：A 保留零命中的旧豁免（形成假豁免，否决）；B 删除失效条目并留下 b651 退役注释，
  同步保留相邻 `ip_location_service.rs` 契约说明（采纳）。

### 1.3 横向同类与边界

- **同一判据**：`link-audit.mjs` 的所有请求入口统一经 `exprToPath(expr, resolveConst)`；同文件仅允许
  “唯一赋值且初值为 `/` 开头纯静态字面量”的常量解析，多次赋值或动态值返回 null（宁可标未解析，不猜）。
- **同一入口**：6 处异步任务 Err 分支统一改为显式 match，全部带 `task_id`、`action`、经
  `fold_abs_paths` 脱敏的 `error` 与中文上下文说明；`sys_task_handler` 的 404 分支保持原有业务语义。
- **共享工具全部调用方**：审计脚本的 selftest 全部复跑（link 71 类、iflet 34 条、recovery 34 组、
  rust hygiene 33 条），确认共享解析器/扫描器改动没有误伤其他调用点。
- **边界**：不新增表/迁移/权限键/菜单/前端产品路由/OpenAPI 路由；不改动历史台账正文；不伪造
  Redis/Docker/Helm/Vault 外部环境，UNRUN 项由静态对账、单元测试与本地真实服务覆盖补偿。

## 2. 本轮改动面与基线

| 项 | 值 |
| --- | --- |
| 起点基线 | 三仓 clean：根 `151d1ec`、axum `10828bd`、vue `82337e8`（b650 收尾） |
| 盘点复核 | link-audit 计数 tables=69 / routes=492 / apis=406 / pages=135；db_state_audit 实际表 71；views 151；OpenAPI 366/462/409（欠账 93 不扩大）；权限键 176/324/546；敏感路由 490/71/79；配置面结构体 38 / 代码键 195 / 模板键 168 / 模板段 38（schema 195/1）；指标 48 族/53 token |
| 后端改动 | `src/service/async_export_service.rs`、`src/service/async_import_service.rs`、`src/service/async_task_control.rs`、`src/handler/sys_task_handler.rs`（6 处 Err 分支显式告警，无行为回归） |
| 脚本/审计改动 | `scripts/verify/link-audit.mjs`（常量解析 + 2 条 selftest）、`scripts/link-audit-baseline.json`、`scripts/recovery_gap_allow.json`（历史更名条目）、`scripts/rust_hygiene_scan.py`（退役过期豁免） |
| 前端改动 | `stepby-vue/src/utils/deployProxy.guard.test.ts`（测试期望串拆分为等价拼接，仅测试代码） |
| 文档改动 | 新增本专题文档、主台账 §60、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md` |
| 明确不做 | 不改产品 UI/API 行为；不新增功能；不 mock 外部环境；不改历史台账；不新增占位/TODO/假功能 |

## 3. 实体表 → 后端 → 前端逐项核查记录

- **实体表与持久化面**：`link-audit` 对 69 个实体表建模证据核对，L2 orphan-table 为 0、L0 off-surface 为 0、
  路由声明无法静态判定 0 处；`db_state_audit.py` 逐表扫描实际库 71 张表，CRIT 0 / WARN 1 / INFO 5，
  WARN 为已定性的 b349 前历史审计行（17 行 `sys_oper_log.json_result` 超声明列宽，代码已修，不改写审计留痕）。
  本轮无新增/修改迁移、实体或表结构。
- **后端业务面**：`iflet_ok_scan.py --gate` 扫描 628 个生产文件，Err 静默折叠站点 0；`dialect_audit.py --gate`
  扫描 755 个 `.rs` 文件，合规 token 285 / 测试面豁免 74，无 FINDING；`placeholder_flag_scan.py --gate`
  扫描 628 个生产文件，占位能力位 0、未命中豁免 0；`secret_argv_guard.py --gate` 扫描 67 文件 0 违规。
- **接口面**：492 条去重端点（由 495 条路由声明展开）、406 个前端 API 调用、135 个页面；前端 url
  无法静态判定 0 处；L0 off-surface 0 / L1 dangling-api 0 / L2 orphan-table 0；信息级 L3 30 条、
  L4 37 条为既有统计。OpenAPI 文档出口 366 / 声明 462 / 运行面 409，基线外无新增欠账。
- **权限与敏感面**：`perm_key_audit.py` 前端 176 键（324 引用点）/ 后端 546 键 / 已撤销 2 键，全部有当前
  有效发放点；`sensitive_route_audit.py` 已注册路由 490 条、命中敏感面 71 条、已登记档位 79 条，
  凭据变更、破坏性批量、治理写、出站探测、恢复备份、密钥轮换、会话终止七类全部拥有自有档位。
- **配置、指标与视图面**：`config_parity_scan.py --gate` 结构体 38 / 代码键 195 / 模板键 168 / 模板段 38
  （模板值不可判定 81 条），schema 已知路径 195 / 开放前缀 1，双向零漂移；`helm_values_audit.py --gate`
  未消费键 0 / 悬空引用 0 / 假 env 名 0 / 档位值域 2 项；`config_structure_audit.py --gate` 无 FINDING；
  `metrics_doc_coverage.py` 代码侧 48 族 / 说明书 53 token 全覆盖；`view_reachability_scan.py` views 151 /
  可达 151 / 孤儿 0 / 断链 component 0 / 哨兵失配 0；`ts_export_audit.py` 89/89/89/89 通过。
- **异步任务链路**：导出创建失败清理、导出元数据清理、导入创建失败清理、导入文件清理、重试幂等槽写入
  失败清理、删除任务前预读六条链路逐条核对；全部在存储解析成功时保持原删除/清理动作，Err 分支输出
  WARN 且业务主流程不中断，`sys_task_handler` 对 404 保持原“任务不存在”由后续 `delete_tasks` 维持语义。

## 4. 前端界面 → API → 后端 → 实体表反向核查记录

- **运行态逐页巡检**：使用 `collect-warnings.mjs` 对运行中的 8080 真实 dev 服务按 72 条路由逐页采集
  11 类信号（console、pageErr、reqFail、http>=400、biz、toast、dialog、i18nLeak、brokenImg、404、总数），
  最终 `有信号的路由数: 0/72`（`_logs/b651_collect_warnings.log`）：72 条路由全部
  `sig=0 console=0 pageErr=0 reqFail=0 http>=400=0 biz=0 toast=0 dialog=0 i18nLeak=0 brokenImg=0 404=false`。
- **页面 → API → 后端**：`link-audit` 前端 135 页面、406 API 调用与 492 路由端点逐一配对，L1 dangling-api 为 0；
  `exportPreset.ts` 的 5 个模板串 URL 修复后全部可静态判定；4 个直接常量 URL 函数（模板列表/模板详情类、
  订阅列表/订阅详情类）不再被静默丢弃，9 个端点重新进入链路核对。
- **API → 后端 → 实体表**：全部前端调用反向命中的后端路由均能在路由注册面与实体证据面找到对应证据；
  69 个实体表无 orphan-table，实际库 71 张表状态审计无 CRIT；本轮未修改业务读写 SQL/Schema。
- **前端改动面**：仅修改 `stepby-vue/src/utils/deployProxy.guard.test.ts` 的测试期望串构造方式，断言语义不变；
  运行 `npx vitest run src/utils/deployProxy.guard.test.ts src/api/system/exportPreset.test.ts`：
  2 文件 / 8 tests passed（`_logs/b651_vue_targeted.log`）。前端生产代码保持 clean，无新增页面/菜单/权限键。

## 5. 中间层专项核查

### 5.1 link-audit 静态解析器增强

- 在 `scripts/verify/link-audit.mjs` 中复用既有 `constInitializer(src, name)`，新增 `resolveConst`：
  只有当文件级同名 identifier 唯一赋值、初值到换行为止、且初值为以 `/` 开头的纯静态路径字符串时才采信；
  多次赋值、动态表达式、找不到初值一律返回 null。
- `exprToPath(expr, resolveConst)` 支持：标识符直接引用、字符串拼接前缀常量、模板插值
  `${CONST}`/`${expr}` 中的常量还原；`collect()` 对函数体调用 `extractRequests(body, src)`，继承文件级
  const 表，避免函数体上下文丢失常量定义。
- 新增 2 条 selftest：同文件唯一常量直接引用、函数体上下文继承文件级常量；`--selftest` 结果为
  `LINK_AUDIT SELFTEST OK：71 类判据全部符合预期`；主扫描修复后 `apiUnparsed=0`、`routeSkipped=0`。
- 同步刷新 `scripts/link-audit-baseline.json` 的 counts 为 `{"tables":69,"routes":492,"apis":406,"pages":135}`；
  `--gate` 输出 `LINK-AUDIT GATE PASS：{"tables":69,"routes":492,"apis":406,"pages":135}，L1/L2 均为 0`，
  完整叙述见 `_logs/b651_link_full.log`（L0 0 / L1 0 / L2 0，L3 30 / L4 37 为信息级）。

### 5.2 异步任务 Err 分支可观测性

- `async_export_service.rs:538` 创建异步导出任务失败清理（`action="cleanup_created_export_task"`）与
  `:639`/`:817` 导出元数据清理（`action="cleanup_export_meta"`）：`resolve_storage()` Err 不再静默跳过，
  输出 `tracing::warn!`，错误文本经 `fold_abs_paths` 折叠路径。
- `async_import_service.rs:471` 导入任务创建失败清理（`action="cleanup_created_import_task"`）与
  `:552` 导入文件清理（`action="cleanup_import_files"`）：同上，记录 `task_id`、`action`、脱敏 `error`
  与“跳过文件清理（文件可能残留）”上下文。
- `async_task_control.rs:179` 重试幂等槽写入失败后的清理（`action="abort_unspawned_retry"`）：
  存储解析 Err 记录 WARN 后保留任务行，不改变幂等槽与任务状态主流程。
- `sys_task_handler.rs:137` 删除任务前预读：404 分支保持 `Err(err) if err.code == 404 => {}`，仍由
  `delete_tasks` 维持既有“任务不存在/跨租户”错误语义；其他 Err 记录
  `action="delete_tasks_prefetch"` 的 WARN，避免静默漏清异步产物。
- 所有告警字段只含 `task_id`、`action`、脱敏 `error` 文案，不含存储绝对路径、凭据或 PII；全仓扫描
  （`iflet_ok_scan.py --gate`）现为面 628 个文件 / Err 静默折叠站点 0。

### 5.3 恢复缺口误报修复与历史更名登记

- `stepby-vue/src/utils/deployProxy.guard.test.ts` 将期望 import 串由整段字面量改为
  `['import { buildProxy } from', "'./vite/proxy.ts'"].join(' ')`，断言同一期望文本，扫描器不再把它
  误识别为测试文件的缺损 import。
- `scripts/recovery_gap_allow.json` 新增键 `stepby-vue/src/composables/useChunkUploadAbort.ts`，
  verdict 为“历史记录”，reason 说明 b495 更名为 `useUploadAbort.ts` 且现文件存在并被页面使用，
  refs 列出 `quality-batch-494-2026-12-15.md:134`、`quality-batch-495-2026-12-15.md:149` 与
  `stepby-vue/src/composables/useUploadAbort.ts`；不改写历史台账正文。
- 复跑 `python scripts/recovery_gap.py --gate --strict-docs`：阻断 0 项，基线缺失 0 / 代码级悬挂 0 /
  文档级悬挂 47（已定性 47 / 未定性 0）；`--selftest` 为 `SYNTH_OK 34 组双向`。

### 5.4 rust hygiene 过期豁免退役

- 删除 `rust_hygiene_scan.py` 中 `("src/utils/xdb_reader.rs", "std::fs::read(path).ok()?")` 失效条目，
  保留 b651 退役注释说明 xdb_reader 已改为显式 match + WARN；未改动 `ip_location_service.rs` 等其余
  已定性条目。复跑 `--gate`：面 628 个文件（下限 250）/ open 222 / qualified 52，EXIT=0；
  `--selftest`：`HYG_SYNTH_OK 33 条双向`。

## 6. 运行态运营巡检与 UNRUN 外部环境矩阵复核

### 6.1 运行态逐页巡检

- 8080 服务使用 b651 重建后的 `stepby-axum.exe` 在本地真实 dev 库启动（SQLite，本地服务），`GET /health`
  返回 200；使用 `STEPBY_TEST_USER=admin`、`STEPBY_BASE_URL=http://127.0.0.1:8080` 登录后按
  `route-list.mjs` 的 72 条路由逐页被动采集（不注入写操作、不触发业务变更）。
- 采集汇总：`有信号的路由数: 0/72`，72 条路由的 11 类信号全部为 0，无 404、无控制台错误、无页面异常、
  无请求失败、无 toast/dialog 异常、无 i18n 泄漏、无坏图（`_logs/b651_collect_warnings.log`）。
- 数据状态巡检：`db_state_audit.py` 表 71，CRIT 0 / WARN 1 / INFO 5（`_logs/b651_static_audits_extra.log`）；
  WARN 17 行为 b349 前历史审计行，代码已修，不重写历史审计；INFO 为迁移种子与历史租户留痕语义。
- 构建与恢复：`cargo build --offline` EXIT=0 重建后端可执行文件后恢复 8080 服务（PID 43612），轮询 `/health` 返回 200，
  登录返回 token、`/getInfo` 返回 200（用户 admin），stderr 日志为空；证据见 `_logs/b651_build.log`、
  `_logs/b651_8080_out.log`/`_logs/b651_8080_err.log` 与 `_logs/stepby_8080.pid`。

### 6.2 既有 UNRUN 外部环境验证矩阵复核

| 项目 | 复核结论 | 本轮证据 | 处置 |
| --- | --- | --- | --- |
| Helm chart 实际渲染（helm_nginx_conf_render_check） | UNRUN | `helm` 命令不存在；`docker info` 报无法连接 `dockerDesktopLinuxEngine`（`_logs/b651_unrun_evidence.log`） | 保持 UNRUN；由 `helm_values_audit.py --gate` 与 `--selftest` 三方静态对账（未消费 0 / 悬空 0 / 假 env 0）补偿，不 mock |
| 原生集成 harness 的 Redis 测试槽 | UNRUN | `redis-server` 不存在；127.0.0.1:6379 连接关闭；`cargo test --lib --offline async_` 中 `integration_tests::sys_task::test_async_task_cancel_state_machine_and_retry_guards` 在 `integration_tests/mod.rs:487` 三次 Redis 5s 超时失败，其余 30 passed | 保持 UNRUN（环境限制，不改 harness 为 mock/伪造 Redis）；用定向单元测试 21 passed 与静态门禁补偿 |
| 外部 Vault KV v2 / PG / MySQL / Redis TLS 真实集群 | UNRUN | 本机无这些外部集群；b649 已用本地 loopback Vault/mTLS 探针与真实 TLS 工具单测覆盖协议与材料校验 | 保持边界；不宣称真实集群通过，不伪造服务；静态配置与 helm 审计持续兜底 |
| Docker Compose 生产编排实际启动 | UNRUN | Docker daemon 不可达 | 不宣称启动验证；以配置结构审计、helm 静态对账与既有文档边界说明兜底 |

## 7. 同类横向检索

- **检索键 `exprToPath` / `extractRequests` / `constInitializer`**：全仓 `scripts/*.py` 与
  `scripts/verify/*.mjs` 仅 `scripts/verify/link-audit.mjs` 命中；同一文件全部调用点（`extractRequests` 401/410/422/434/440、
  `exprToPath` 465/471/474/508、`collect` 765/773）统一走新解析器；无其他脚本持有同一份前端 URL 解析逻辑。
- **检索键 `if let Ok(` + `.await`（异步 Result 折叠）**：`iflet_ok_scan.py --gate` 全仓 628 个生产文件
  命中 0；本轮修复的 6 处覆盖导出/导入创建清理、元数据清理、幂等槽清理、任务预读五类入口；
  `common::fold_scan::tests` 与 `iflet_ok_scan --selftest` 34 条双向通过，无同类未修项。
- **检索键测试内 import 字面量与 `useChunkUploadAbort`**：全仓 `stepby-vue/src/**/*.test.ts` 未再命中
  伪造 import 串；`recovery_gap.py --gate` 代码级悬挂 0；旧路径只存在于 b494/b495 两份历史台账叙述，
  已在允许清单中以“历史记录 + reason + refs”定性，未新增其他遗留。
- **检索键 `std::fs::read(path).ok()?` 与 `xdb_reader` 豁免**：`rust_hygiene_scan.py --gate` 全仓 628 文件
  该锚点 0 命中；删除后 qualified 52 条均为仍有效条目；`--selftest` 33 条双向通过。
- **共享工具全部调用方回归**：link-audit selftest 71 类、recovery_gap selftest 34 组、iflet selftest 34 条、
  rust hygiene selftest 33 条全部通过；静态审计矩阵与前端定向测试均无回归；历史台账、产品代码行为、
  数据库结构与权限语义均未改动。

## 8. 验证、门禁、悬挂审计与三仓收尾

### 8.1 后端测试与构建

- 定向单元测试（`_logs/b651_cargo_test_unit.log`）全部 EXIT=0：`service::async_export_service::tests`
  12 passed、`service::async_import_service::tests` 7 passed、`service::async_task_control::tests` 1 passed、
  `common::async_task_cancel::tests` 1 passed，合计 **21 passed / 0 failed**；`handler::sys_task_handler`
  filter 0 tests（模块仅有 handler 与编译覆盖，无内部单测）。
- 宽口径 `cargo test --lib --offline async_`（`_logs/b651_cargo_test.log`）为 **30 passed / 1 failed**；
  唯一失败是 `integration_tests::sys_task::test_async_task_cancel_state_machine_and_retry_guards`
  在 `src/integration_tests/mod.rs:487` 因本机 Redis 不可达三次超时，属于 6.2 已登记的 UNRUN 环境限制，
  非本次代码断言失败；未通过 mock Redis 伪造通过。
- `cargo fmt --all -- --check` EXIT=0；`cargo clippy --all-targets --offline -- -D warnings` EXIT=0
  （`_logs/b651_clippy.log`）；`cargo build --offline` EXIT=0（`_logs/b651_build.log`），重建后恢复 8080
  服务 PID 43612，`/health` 200、登录与 `/getInfo` 均 200，stderr 日志为空。

### 8.2 前端定向测试

- `npx vitest run src/utils/deployProxy.guard.test.ts src/api/system/exportPreset.test.ts`：
  2 文件 / 8 tests passed（`_logs/b651_vue_targeted.log`），覆盖测试期望串等价断言与 exportPreset
  模板参数解析；前端生产代码无改动。

### 8.3 静态审计矩阵（均 EXIT=0）

- `_logs/b651_static_audits.log`：config parity `--gate` 38/195/168/38 + schema 195/1、`--selftest` 54 条；
  helm values `--gate` 未消费 0 / 悬空 0、`--selftest` 通过；perm 176/324/546/撤销 2；OpenAPI 366/462/409
  欠账 93 不扩大；view 151/151 孤儿 0 断链 0；metrics 48 族/53 token；iflet `--gate` 0 站点 + `--selftest`
  34 条；recovery `--gate --strict-docs` 阻断 0 + `--selftest` 34 组；rust hygiene `--gate` open 222 /
  qualified 52 + `--selftest` 33 条；dialect 755 文件 0 FINDING；placeholder 628 文件 0 占位；
  secret argv 67 文件 0 违规；link-audit `--gate` PASS + `--selftest` 71 类。
- `_logs/b651_static_audits_extra.log`：sensitive 已注册 490 / 命中 71 / 登记 79 全部自有档位；
  config structure 无 FINDING；db_state CRIT 0 / WARN 1 / INFO 5（表 71）；ts export 89/89/89/89 通过。

### 8.4 文档门禁、手工守卫、graphify、悬挂审计与三仓提交

- 文档门禁：执行 `python scripts/run-gates.py --only doc --log _logs/b651_gates_doc.log`，覆盖 docgate、
  dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum 共 7 项，逐项结果以该日志为准。
- 11 项手工守卫全部 EXIT=0（`_logs/b651_manual_guards.log`）：`md_table_guard` 扫描 652 文件列数一致且无单元格竖线、
  `doc_heading_guard` 25 份现行文档无重号无悬空、`eol_discipline` 三仓工作树行尾一致、`doc_entry_glue_scan --gate`
  652 份粘连 0、`doc_dup_guard --gate` 652 文件红 0、`doc_num_guard` 22 接线文件/32 接线点/20 入口/79 档位一致、
  `n_claim_check` 523 份 quality-batch 对账通过、`n_ref_check --gate` 47 编号/189 处引用未在册 0、
  `md_surface --consistency` 三把锁 652 份同面、`doc_baseline_check --gate` 现行基线一致、
  `doc_delta_guard` R1 缺失标题 0/R2 抄本 0。
- graphify：`graphify update .` 运行日志见 `_logs/b651_graphify.log`（`graphify-out` 产物不入库）。
- 提交前后悬挂审计：提交前 `python scripts/dangling_audit.py` EXIT=0（46 枚在基线内、无新增不可达提交，
  `_logs/b651_dangling_pre.log`）；提交后复核见 `_logs/b651_dangling_post.log`。
- 三仓提交与 clean/gitlink：提交与状态核验输出见 `_logs/b651_git_*.log`，根仓子模块 gitlink 与
  `stepby-axum`、`stepby-vue` 的 HEAD 一致。

## 9. 结论与后续优先级建议

- **本轮结论**：b651 完成 4 类真实缺陷的根因修复与横向同类检索，9 个原被静默丢弃的前端端点恢复链路审计，
  6 处异步 Err 分支均有脱敏 WARN 可观测性，恢复缺口检查与 rust hygiene 守卫零误报/零过期豁免；
  72 条页面路由运行态逐页巡检 0 信号，DB 状态审计无 CRIT，静态门禁与测试全部通过（除已登记 UNRUN
  外部环境项），无挂账遗留项。
- **后续优先级建议**：
  1. **P1：写操作全链路冒烟与租户隔离回归**——在只读逐页巡检零信号基础上，补充自动化写链路冒烟
     （CRUD、导入/导出、取消/重试、回收站恢复/彻底删除、签名下载），验证每步数据状态与租户边界。
  2. **P2：UNRUN 外部环境验证 CI 化**——在具备 Docker daemon、Redis、Helm 与外部 TLS 依赖的环境中把
     `helm_nginx_conf_render_check.py`、原生集成 harness 与真实 Vault/PG/MySQL/Redis TLS 场景纳入可重复任务。
  3. **P3：历史文档引用索引治理**——47 条已定性文档级历史悬挂保持事实不改写，可补充只读索引页方便检索，
     不再用修改历史台账的方式消除引用。