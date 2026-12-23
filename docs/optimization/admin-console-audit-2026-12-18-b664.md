# Stepby 后台管理全链路核查优化方案（2026-12-23 b664）

> 本轮性质：按用户选定推荐顺序推进 **P1「发布级 CI 流水线固化」**，并把 P1「UNRUN 项 CI 化」中可离线闭环的部分（39 节静态审计矩阵、Helm 渲染/nginx 模板校验、文档与手工守卫、独立写链路探针、Graphify、悬挂审计）真实接入 `.github/workflows/ci.yml`。新增 `scripts/ci_gate_coverage_guard.py`（GATES 脚本门禁 × CI 载体逐条对账）与 `scripts/ci_zero_config_write_smoke.py`（零配置独立 SQLite + 真实 HTTP 写链路探针），并把覆盖守卫成对注册进 `run-gates.py` GATES（132→134 把）。全部为真实实现，无占位/TODO/mock；无业务 schema/迁移/权限键/前端产品源码改动，主库与 8080 零写入；GitHub 远端本次未实际触发 CI 运行（仅本地 YAML/守卫/脚本/探针实测）。

## 1. 现状复核、方案比较与同类检索

### 1.1 优先级纠偏与起点复核

用户指出上一轮 b663 未按“P1 UNRUN 项 CI 化与运行态数据集刷新 → 发布级 CI 流水线固化 → 下一十轮全量回归 → P2 通知渠道生产化剩余项 / 接口契约历史欠账 / 存量质量债 → P3 能力型增强”的顺序执行；b663 §7 曾因 P1 依赖 Docker/Redis/Helm/浏览器/测试账号而重排到 P2 Alertmanager 路由。本轮回到用户选定列表，选择**当前无阻塞且不依赖在线运行态的 P1「发布级 CI 流水线固化」**，同时把可离线执行的 UNRUN 门禁（`helm_render_matrix`、`helm_nginx_conf_render_check` 等）纳入 CI。

起点三仓 clean：root `0f79806696b25906a13a6fd1d29752675793d22e`、stepby-axum `aaeb8749b2d6f18159613f25e1c00947fee04910`、stepby-vue `5d2ea623b3ce4f36981071f59c94ab1b5c55dee7`。核查发现：

| 缺口 | 事实（回码取证） | 风险 |
| --- | --- | --- |
| CI 与本地门禁电池覆盖脱节 | `scripts/run-gates.py` GATES 125 条脚本门禁（b664 前）中大量只在本地 `_logs` 手工跑；`ci.yml` 的 doc-gates 仅跑部分脚本 | 下一批新增门禁可能只写本地入 GATES、CI 永远不跑；或只跑 `--selftest` 不跑本体，CI 绿而真实判据不生效 |
| 部分门禁本体缺席或只跑 selftest | `helm_values_audit.py` 只跑 selftest、`sensitive_route_audit.py` 无本体、`dialect_audit.py --gate` / `config_structure_audit.py --gate` / `recovery_gap.py --gate --strict-docs` / `n_ref_check.py --gate` 等缺失；`probe_path_audit.py` 无 selftest | CI 不能代表发布门禁；40 余条离线静态判据只靠人工记忆 |
| doc-gates 缺 Python 依赖安装 | `ci.yml` doc-gates 未执行 `pip install -r scripts/requirements.txt`，而 Helm 渲染/矩阵解析需要 PyYAML | 在无预装 yaml 的 runner 上 `ModuleNotFoundError` 裸栈退出（脚本坏了而不是判据红） |
| 前端类型/格式门禁形状弱 | frontend job 仍裸跑 `npx vue-tsc --noEmit`（类型面塌陷时会静默 0 错）；prettier ratchet 未进 CI | 类型/格式债可无声回归 |
| CI 无历史审计与 Graphify | `ci.yml` 无 dangling_audit、无 `graphify update .` | 悬挂提交/图结构漂移只在本地收尾被检查 |
| CI 无独立写链路冒烟 | cold-start 只测零配置启动 `/health`，不写业务链路 | “零配置能起”不等于“登录/写 CRUD/导入/回收站链路能跑” |

### 1.2 方案比较

| 编号 | 候选方案 | 取舍理由 | 结论 |
| --- | --- | --- | --- |
| A | 把 GATES 125 条脚本门禁原样全塞进 `ci.yml` | live DB（`dbstate`/`operlog`/`operlogprobe`）、浏览器运行态（`viewreach`/`storm`/`clickfail`/`consolexempt`/`backendlog`/`perfthrottle`/`actgate`）、未提交 diff（`docdelta`）与外部日志（`tsexport`/`endpcov`）在 PR CI 无稳定前提，硬塞会常红；常红的 CI 最终被忽略 | 不采用 |
| B | 逐条点名单补几个缺失脚本，不建对账 | 能补当前已知缺口，但下一批新增 GATES 仍会漏，无法证伪；也无法防止“同脚本 selftest 行冒充本体” | 不采用 |
| C | AST 解析 GATES → CI 载体覆盖守卫（脚本 basename + 全部旗标同现 + 豁免逐条理由 + 关键载体 + 采集面下限）+ 补齐全部离线静态/前端/历史/Graphify 门禁 + 独立写链路探针；守卫自身成对进 GATES | 结构上不再能漏：新增 GATES 脚本门禁若未接 CI 或未写豁免，守卫当场红；可离线者真跑本体，不可离线者明确豁免并定期复评；不 mock live/browser 门禁 | **采用** |
| D | 用 mock 伪造 live DB/浏览器运行态门禁并接入 PR CI | 违反“真实实现，不 mock、不改写历史证据”约束，且 mock 会掩盖真实运行态故障 | 不采用（保留边界登记） |

### 1.3 缺口与修复设计

| 缺口/风险 | 方案比较与采用 | 落地 |
| --- | --- | --- |
| GATES 与 CI 漂移 | C 覆盖守卫：用 Python `ast` 解析 `run-gates.py` 的 `GATES`（只取 `scripts/...` 脚本门禁），要求 `ci.yml` 同一行同时出现脚本 basename 与全部旗标；无旗标本体不得被同脚本 `--selftest` 行冒充；未命中者只能在 `EXEMPT` 逐条写明依赖边界，豁免条目必须仍在 GATES（防腐化）；额外校验 11 条关键载体（依赖安装、覆盖守卫自检+本体、dangling 自检+本体、`graphify update .`、独立写链路探针、checkout/lockfile 守卫自检+本体）与采集面下限（≥120 条脚本门禁） | 新增 `scripts/ci_gate_coverage_guard.py`（125→127 条脚本门禁全覆盖，15 条豁免全部带理由；11 条双向自检）；成对注册进 `run-gates.py` GATES（132→134 把），并同步 `AGENTS.md`/`TESTING.md` 现行条数与 `doc_baseline_check --gate` |
| doc-gates 缺离线静态门禁 | 缺什么补什么（自检先于本体）：在 `ci.yml` doc-gates 增 `pip install -r scripts/requirements.txt`，补 `md_fence`、`doc_delta_guard --selftest`、`doc_num_guard`、`dialect_audit --gate`、`sensitive_route_audit`、`config_structure_audit --gate`、`probe_path_audit --selftest`、`eol_discipline`、`metrics_doc_coverage`、`openapi_route_audit`、`perm_key_audit`、`recovery_gap --gate --strict-docs`、`n_ref_check --gate`、`libtest_diff`/`exe_diff_regions` selftest、`view_reachability_selftest`、`link-audit` selftest+`--gate`、`e2e_skip_anchor_audit` selftest+body、`cleanup-orphan-uploads --selftest`、`helm_values_audit --gate`、`helm_render_matrix` selftest+body、`helm_nginx_conf_render_check` selftest+body、`stepby-vue/tests/e2e/main-feature-diff.mjs --selftest` | `ci.yml` doc-gates 补齐；本地复跑全部本体 EXIT=0（详见 §5） |
| 前端类型/格式门禁形状弱 | 裸 `vue-tsc --noEmit` 在遮蔽/类型面塌陷时静默 0 错；改为既有 `check-vuetsc.mjs --selftest` + 本体（已知必错探针证明类型面活着 + 逐文件棘轮），并接入 `prettier_ratchet.py --selftest` + 本体 | `ci.yml` frontend job 更新；本地 selftest/body 通过（类型债 0、prettier 1106 tracked 0 不合规） |
| 历史审计与 Graphify 未进 CI | 新增 `repo-history` job：三仓 checkout `fetch-depth: 0`、安装 `scripts/requirements.txt`、跑 `dangling_audit.py --selftest` + 本体；`pip install graphifyy[all]==0.9.131` 后 `graphify --version`、`graphify update .` 并断言 `graphify-out/graph.json` 非空 | `ci.yml` 新增 `repo-history` job（9 jobs 之一）；本地 dangling/graphify 实测通过 |
| 无独立写链路冒烟 | 新增 `scripts/ci_zero_config_write_smoke.py`：临时目录零配置启动后端（无 `config.toml`/`DATABASE_URL`/`REDIS_URL`/`JWT_SECRET`，默认端口 18083）完成 SQLite 初始化 → 停止后在**临时库**只关闭验证码（`sys_config` + 本地共享态 `sys_shared_kv`）→ 重启并真实 HTTP 执行已入库的 `stepby-axum/scripts/verify_b652_write_smoke.py`，断言退出码 0、`SUMMARY passed=total` 且 total≥54；finally 清理临时目录/进程；支持 `STEPBY_BIN`/`STEPBY_SMOKE_PORT`/`STEPBY_SMOKE_TAG`/`STEPBY_SMOKE_OUT`/`STEPBY_KEEP_RUN_DIR` | `ci.yml` cold-start job 接入（新增根仓 checkout + Setup Python）；本地 `SUMMARY passed=54/54`、`WRITE_SMOKE_PASS` |
| 自检夹具被当作悬挂引用 | `ci_gate_coverage_guard.py` 自检用合成路径 `scripts/good.py`/`scripts/live.py`，被 `recovery_gap --strict-docs` 报 2 条未定性文档级悬挂 | 按既有同族夹具口径把 `scripts/ci_gate_coverage_guard.py` 登记进 `recovery_gap.py::SELF_SOURCE_SKIP` 并写明理由；`recovery_gap --gate --strict-docs` 阻断 0（46 条已定性 / 0 未定性） |
| b653 写冒烟不纳入 CI | 本地在全新零配置 SQLite 上跑 `verify_b653_write_smoke.py` 得 57/62，5 项失败均为 `task_cancel_pending`/幂等取消/重试相关：新库导出任务完成过快，未出现 pending 窗口（返回 409），属时序敏感 | 不把时序敏感探针硬塞 CI、不改产品/脚本以伪造通过；CI 仅接入稳定 54/54 的 b652 写链路探针，b653 保留本地/受控运行态验证边界 |

### 1.4 横向同类检索与影响面

| 修复点 | 检索键 | 四维命中与处置 | 影响面/验证 |
| --- | --- | --- | --- |
| GATES × CI 覆盖对账 | `GATES`、`run-gates.py`、`.github/workflows/ci.yml`、`--selftest` | 同一判据：唯一覆盖守卫 `extract_gates` + `ci_has_gate`；同一入口：只在 `ci.yml` doc-gates 与 GATES 双条目运行，不接业务请求；同一渲染分支：无前端；共享工具：复用既有 checkout/lockfile 守卫，不复制其逻辑（仅保留 `npm run lint` 对 eslint 豁免的载体断言） | `ci_gate_coverage_guard.py --selftest` 11 条双向 + 本体 127/15 全绿；`ci_checkout_guard` 自检+本体、`ci_lockfile_guard` 自检+本体（8 条 cargo `--locked`）全绿 |
| CI YAML 语法与 job 结构 | `ci.yml`、PyYAML、`jobs:` | 同一判据：PyYAML `safe_load` 实测 9 jobs（backend/frontend/compose-config/migration-matrix/tenant-guard/doc-gates/repo-history/security/cold-start）；同一入口：GitHub Actions 唯一 CI workflow；同一渲染分支：无；共享工具：依赖声明唯一来源 `scripts/requirements.txt` | YAML 解析 OK，jobs=9；`ci_checkout_guard`/`ci_lockfile_guard` 仍过 |
| 静态/手动守卫离线全部接线 | `run-gates.py`、`doc-gates`、`helm_render_matrix`、`helm_nginx_conf_render_check`、`check-vuetsc.mjs`、`prettier_ratchet.py` | 同一判据：覆盖守卫按 GATES 派生真实清单（127 条脚本门禁）不手抄列表；同一入口：CI doc-gates/frontend/repo-history/cold-start；同一渲染分支：前端类型门禁改 `check-vuetsc` 的活性+棘轮唯一入口；共享工具：全部复用既有脚本，无新 mock | 本地逐条复跑缺失静态门禁与 selftest 全 EXIT=0（§5）；39 节静态审计矩阵全 EXIT=0 |
| 独立写链路探针 | `ci_zero_config_write_smoke.py`、`verify_b652_write_smoke.py`、`sys_config`、`sys_shared_kv` | 同一判据：零配置启动后只改临时库验证码开关（`sys_config` + `sys_shared_kv`），不绕鉴权/不 mock HTTP；同一入口：cold-start job 唯一调用，脚本只写临时目录 SQLite；同一渲染分支：无前端；共享工具：复用 `verify_b652_write_smoke.py` 不改其 54 项断言 | 本地 54/54 PASS；主库、8080 与既有 4 个容器零触碰；b653 时序失败记边界不通过 |
| GATES 条数文档一致性 | `run-gates.py --count`、`doc_baseline_check.py`、`doc_num_guard.py`、`AGENTS.md`、`TESTING.md` | 同一判据：门禁条数唯一事实源 `run-gates.py --count`（134）；同一入口：`doc_baseline_check --gate` 派生对账两文档现行行；同一渲染分支：无；共享工具：`doc_num_guard` 手册数字核对 22 项通过 | `run-gates.py --selftest` 89 条双向（首跑因新脚本未登记报“真实清单当前无缺口”失败，登记后绿）；`doc_baseline_check --gate`、`doc_num_guard` 全绿 |
| 文档夹具豁免与悬挂审计 | `SELF_SOURCE_SKIP`、`recovery_gap --strict-docs`、`dangling_audit` | 同一判据：`recovery_gap.py` 按 `SELF_SOURCE_SKIP` 排除整脚本的合成夹具路径（同 `perm_key_audit` 族）；同一入口：只在 recovery_gap 扫描面生效；同一渲染分支：无；共享工具：未改 `dangling_audit` 本体 | 首跑 `recovery_gap --gate --strict-docs` 报 2 条未定性（`scripts/good.py`/`scripts/live.py`），登记后阻断 0 / 未定性 0；`dangling_audit.py --selftest` 45 条双向、本体 EXIT=0 |
| 实体表/前端/权限/租户影响面 | `sys_config`、`sys_shared_kv`、`PROTECTED_ROUTES`、`sys_menu`、`stepby-vue/src` | 本批不改业务源码、schema、迁移、权限键、路由与前端组件；写链路探针只读/写临时 SQLite 的 `sys_config` 与 `sys_shared_kv`，用于真实关闭验证码；不触达主库租户/权限数据 | stepby-axum/stepby-vue 无 diff；DB `sys_oper_log` 历史 WARN 1 仍按既有登记；无新增菜单/权限/租户面 |

## 2. 本轮改动文件与实现

| 仓库 | 文件 | 改动 |
| --- | --- | --- |
| root | `.github/workflows/ci.yml` | doc-gates 增加 `Install gate Python dependencies` 与覆盖守卫 selftest+本体，补齐 20+ 离线静态门禁/自检/Helm 渲染/nginx 渲染/feature-diff 自检；frontend 用 `check-vuetsc.mjs` selftest+本体替换裸 `vue-tsc` 并接入 `prettier_ratchet.py` selftest+本体；新增 `repo-history` job（三仓 depth 0 + dangling selftest/本体 + `graphifyy[all]==0.9.131` update/断言）；cold-start 增加根仓 checkout、Setup Python 与 `ci_zero_config_write_smoke.py` |
| root | `scripts/ci_gate_coverage_guard.py`（新增） | AST 解析 `run-gates.py` GATES 脚本门禁（127 条）；CI 同脚本 basename + 全部旗标同现；15 条 `EXEMPT` 逐条理由并校验豁免活性；11 条 `REQUIRED_SNIPPETS` 关键载体；`MIN_SCRIPT_GATES=120` 采集面下限；`--selftest` 11 条双向 |
| root | `scripts/ci_zero_config_write_smoke.py`（新增） | 临时目录零配置独立 SQLite 启动后端；仅临时库关验证码（`sys_config` + `sys_shared_kv`）；重启后真实 HTTP 跑 `stepby-axum/scripts/verify_b652_write_smoke.py`；断言退出码 0、`SUMMARY passed=total`、total≥54；finally 清理；支持 `STEPBY_BIN`/`STEPBY_SMOKE_PORT`/`STEPBY_SMOKE_TAG`/`STEPBY_SMOKE_OUT`/`STEPBY_KEEP_RUN_DIR` |
| root | `scripts/run-gates.py` | 新增成对条目 `cigatecoveragesynth`/`cigatecoverage`（GATES 132→134 把） |
| root | `scripts/recovery_gap.py` | `SELF_SOURCE_SKIP` 登记 `scripts/ci_gate_coverage_guard.py`（自检合成夹具路径 `scripts/good.py`/`scripts/live.py`，同族判据工具口径） |
| root | `AGENTS.md`、`TESTING.md` | 门禁电池现行条数 132→134（派生锁对账）；本轮报告/主台账/CHANGELOG/`deploy/README.md`/`stepby-axum/docs/testing-guide.md` 同步 |

> 未改 stepby-axum / stepby-vue 源码、schema、迁移、权限键、路由与运行态配置；新增 root 两个 Python 门禁/探针脚本（已过 `py_console_discipline` 与 `eol_discipline`）。

## 3. 实体表 → 后端 → 前端与前端 → 实体表影响面复核

- 实体表：无新增/修改。写链路探针仅在临时 SQLite 创建标准初始化表，并在临时库更新 `sys_config`（关闭验证码）与本地共享态 `sys_shared_kv`；不触碰主库、租户、权限、审计历史数据。
- 后端链路：`ci_zero_config_write_smoke.py` 走真实编译产物启动 → 自动建库/初始化 → 临时库关验证码 → 重启 → 真实 HTTP 登录与 b652 54 项写链路（含用户/角色/部门/字典/参数/通知/文件/导入导出/回收站等既有断言）；不改后端业务代码。CI 其余新增步骤只读源码/文档/配置。
- 前端链路：仅 CI frontend job 的判据升级（`check-vuetsc.mjs` 活性探针 + 逐文件棘轮；`prettier_ratchet.py`）；不改 `stepby-vue/src` 与产品构建产物；无菜单/权限/固定路由变化。
- 中间层：覆盖守卫 127 条脚本门禁 / 豁免 15；静态矩阵 39 节全绿（config_parity 206/1、OpenAPI 无文档 0、link 69/494/407/135、metrics 54 族/59 token、view 152/152、db_state 71 表 CRIT 0/WARN 1/INFO 5、recovery_gap 未定性 0）；`recovery_gap` 文档级悬挂 46 已定性/0 未定性。

## 4. 十轮循环核查记录

| 轮次 | 方向 | 实际检查与发现 | 处置与结果 |
| --- | --- | --- | --- |
| R1 | 优先级纠偏与取证 | 对照用户选定列表与 b663 §7 排序，确认本轮应回到 P1；读取 `run-gates.py` GATES、`ci.yml` 与既有守卫，统计 125 条脚本门禁中大量缺席/只跑 selftest | 定题“发布级 CI 流水线固化 + 可离线 UNRUN 门禁 CI 化”；写清 live/browser 边界 |
| R2 | 覆盖守卫设计与双向自检 | 比较 A 全塞/ B 点名补/ C 对账守卫/ D mock；确定 C；设计 AST 提取+旗标同现+豁免活性+关键载体+采集面下限 | 新增 `ci_gate_coverage_guard.py`，`--selftest` 11 条双向（含 selftest 不得冒充本体、腐化豁免必报、关键载体缺失必报、空源码采集 0 条） |
| R3 | ci.yml doc-gates 补线 | 核对缺哪些静态门禁与依赖；发现未安装 `scripts/requirements.txt`（PyYAML）；逐条补 selftest+本体并保持 selftest 在前 | `ci.yml` doc-gates 更新；PyYAML 解析 OK 9 jobs；本地缺失门禁全部 EXIT=0 |
| R4 | 前端类型/格式门禁形状 | 发现裸 `npx vue-tsc --noEmit` 会遮蔽回归；确认仓内已有活性探针+棘轮与 prettier ratchet | frontend job 换 `check-vuetsc.mjs` selftest/本体 + `prettier_ratchet.py` selftest/本体；本地 selftest 41 条/本体 0 债、prettier 26 条/1106 tracked 0 不合规 |
| R5 | 历史审计与 Graphify 进 CI | 检查 dangling 与 graphify 版本/安装命令；确认 graphify 本地 0.9.131 与 `graphifyy[all]==0.9.131` 对应 | 新增 `repo-history` job（三仓 depth 0 + dangling selftest/本体 + graphify update + `graph.json` 非空断言）；本地两工具实测通过 |
| R6 | 独立写链路探针 | 尝试把 b653 也纳入：全新库 57/62，5 项 pending 窗口过短属时序敏感；比较“改探针/等固定 sleep/只接稳定 b652” | 不伪造通过、不固定 sleep；只接入稳定 54/54 的 b652；新增 `ci_zero_config_write_smoke.py` 并在冷启动 job 接线；本地 54/54 PASS |
| R7 | GATES 登记与文档派生数 | 首跑 `run-gates.py --selftest` 因新脚本带 `--selftest` 未登记报“真实清单当前无缺口”失败（形状锁真实生效） | 登记 `cigatecoveragesynth`/`cigatecoverage`；更新 `AGENTS.md`/`TESTING.md` 132→134；`run-gates.py --count` 134、selftest 89 条双向、`doc_baseline_check --gate` 全绿 |
| R8 | 悬挂审计夹具误报修复 | 首跑 `recovery_gap --gate --strict-docs` 报 2 条未定性（`scripts/good.py`/`scripts/live.py`）来自覆盖守卫自检夹具 | 按同族口径登记 `SELF_SOURCE_SKIP`；复跑 selftest 34 组、`--gate --strict-docs` 阻断 0 / 未定性 0 |
| R9 | 守卫/风格/静态矩阵 | 运行 `ci_checkout_guard`/`ci_lockfile_guard`/`py_console_discipline`/`eol_discipline`、Helm 渲染/nginx、39 节静态矩阵 | 全 EXIT=0；py_console 作用域 104 个 .py 零违规；eol 三仓全绿；静态矩阵 39/39 EXIT=0 |
| R10 | 文档门禁/手工守卫/Graphify/悬挂/三仓提交 | 写报告/主台账/CHANGELOG/README/testing-guide，运行文档门禁与 11 项手工守卫、graphify、pre/post dangling、三仓 Git | 结果见 §6；全程真实输出，未执行项明确边界 |

## 5. 验证结果汇总（真实输出）

| 验证项 | 命令/材料 | 结果 |
| --- | --- | --- |
| CI 覆盖守卫 | `python scripts/ci_gate_coverage_guard.py --selftest` / 本体 | `SYNTH_OK 11 条双向`；本体 `CI_GATE_COVERAGE OK：GATES 脚本门禁 127 条全部有 CI 载体或显式豁免（豁免 15 条）`；日志 `_logs/b664_cov_synth.log`、`b664_cov_body.log` |
| 门禁电池登记与计数 | `python scripts/run-gates.py --count`、`--selftest`、`doc_baseline_check.py --gate` | count **134**；selftest **89 条双向** EXIT=0；文档现行基线一致（JSON 22 项 + 派生 1 组覆盖 2 行）；日志 `_logs/b664_rungates_synth2.log` |
| CI 结构守卫 | `ci_checkout_guard.py --selftest/body`、`ci_lockfile_guard.py --selftest/body` | 均 EXIT=0；checkout 检查所有 job 子仓显式 checkout 与六把零容忍门禁接线；lockfile 8 条受管 cargo 命令带 `--locked`；日志 `_logs/b664_ci_checkout*.log`、`b664_ci_lock*.log` |
| CI YAML 解析 | `python -c "import yaml; yaml.safe_load(ci.yml)"` | `YAML_OK jobs= 9 backend,frontend,compose-config,migration-matrix,tenant-guard,doc-gates,repo-history,security,cold-start` |
| 独立写链路探针 | `python scripts/ci_zero_config_write_smoke.py`（`STEPBY_SMOKE_TAG=b664_local_smoke`） | **EXIT=0，`SUMMARY passed=54/54`，`WRITE_SMOKE_PASS`**；临时 SQLite + 真实 HTTP（18083），主库与 8080 零触碰；日志 `_logs/b664_ci_write_smoke.log` |
| 零配置新库先行验证 | `_logs/b664_ci_smoke_try.py`（临时目录 + 全新 SQLite） | b652 写冒烟 **54/54 PASS**；b653 写冒烟 **57/62**（5 项 pending 窗口时序失败，记边界，不纳入 CI） |
| doc-gates 离线门禁补齐 | 本地逐条复跑新增脚本（selftest + 本体），日志 `_logs/b664_check_*.log` | eol_discipline（三仓全绿，跟踪 750/889/1439）；doc_num_guard（22 个接线事实与手册一致）；metrics_doc_coverage（14 双向、54 族/59 token、未说明 0）；n_ref_check（19 双向、全有载体）；openapi_route_audit（10 组、通过、无文档债务 0）；perm_key_audit（8 组、通过）；recovery_gap（34 组、阻断 0、未定性 0）；helm_values_audit --gate OK；link-audit（selftest 71 类、--gate 69/494/407/135、L0/L1/L2=0）；e2e_skip_anchor_audit selftest/body OK；md_fence --selftest 9；doc_delta_guard --selftest 31；cleanup-orphan-uploads --selftest 8/8；libtest_diff --selftest 8；exe_diff_regions --selftest 19；view_reachability_selftest OK；dangling_audit --selftest 45 双向/body OK；prettier_ratchet selftest 26/body 1106 tracked 0 不合规；stepby-vue `check-vuetsc.mjs` selftest 41/body 0 债（探针 2 命中）；helm_render_matrix selftest 11/body 11 形态 OK；helm_nginx_conf_render_check selftest/body（nginx -t 通过）；dialect_audit --gate OK；sensitive_route_audit OK；config_structure_audit --gate OK；probe_path_audit --selftest OK；main-feature-diff --selftest 29；全部 EXIT=0 |
| 脚本控制台/EOL 纪律 | `py_console_discipline.py --selftest/body`、`eol_discipline.py` | py_console 作用域 104 个 .py，零违规；eol 三仓工作树/索引行尾全部等于 `.gitattributes` 声明；日志 `_logs/b664_pcd*.log`、`_logs/b664_eol_new.log` |
| 静态审计矩阵 | `_logs/b664_run_static.ps1` | **39 节全部 EXIT=0**：config_parity 206 已知路径 / 1 开放前缀；OpenAPI 无文档债务 0；link 69/494/407/135 L0/1/2=0；view 152/152；metrics 54 族/59 token；db_state 71 表 CRIT 0/WARN 1/INFO 5；recovery_gap 阻断 0/未定性 0；日志 `_logs/b664_static_audits.log` |
| 文档门禁 | `python scripts/run-gates.py --only doc --log _logs/b664_gates_doc.log` | **PASS 7 / FAIL 0 / UNRUN 0**（135s，EXIT=0，docgate/dupdoc/docdeltasynth/docdelta/metricsdoc/docnumsynth/docnum 全绿；`metricsdoc` 54 族/59 token 全覆盖）；日志 `_logs/b664_gates_doc.log` |
| 手工守卫 | `_logs/b664_run_guards.ps1` | **全部 EXIT=0**（`_logs/b664_manual_guards.log`；md_table/doc_heading/eol/doc_entry_glue/doc_dup/doc_num/n_claim/n_ref/md_surface/doc_baseline/doc_delta） |
| Graphify | `graphify update .` | **EXIT=0**（`_logs/b664_graphify.log`：**51338 nodes / 107858 edges / 1740 communities**，产物不入库） |
| 悬挂提交审计 | `python scripts/dangling_audit.py` | 提交前 **EXIT=0**（`_logs/b664_dangling_pre.log`：合计 20 枚与基线一致无新增，stepby-vue archived 430 枚逐枚核对通过）；提交后见 `_logs/b664_dangling_post.log` |
| UNRUN/未验证边界 | 浏览器运行态 UNRUN 项（`viewreach`/`dbstate`/`testdata`/`tz`/`operlog`/`operlogprobe`/`endpcov`/`storm`/`clickfail`/`consolexempt`/`backendlog`/`perfthrottle`/`actgate`/`docdelta`/`eslint` 中部分只在本地面板）；真实外部 SMTP/IM/Alertmanager；GitHub 远端 CI 实际执行 | 不 mock、不宣称通过；静态可离线项已在本机真实跑过并接线，远端 workflow 待推送后由 GitHub 触发实测；b653 写冒烟时序问题保持边界登记；不把 `total<54` 或 selftest 冒充本体 |

## 6. 收尾校验与提交

- 文档门禁：`python scripts/run-gates.py --only doc --log _logs/b664_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0**（135s，EXIT=0；docgate/dupdoc/docdeltasynth/docdelta/metricsdoc/docnumsynth/docnum 全绿）。
- 11 项手工守卫：`_logs/b664_run_guards.ps1`（`md_table_guard`、`doc_heading_guard`、`eol_discipline`、`doc_entry_glue_scan --gate`、`doc_dup_guard --gate`、`doc_num_guard`、`n_claim_check`、`n_ref_check --gate`、`md_surface --consistency`、`doc_baseline_check --gate`、`doc_delta_guard`）**全部 EXIT=0**（`_logs/b664_manual_guards.log`）。
- Graphify：`graphify update .` **EXIT=0**（`_logs/b664_graphify.log`：**51338 nodes / 107858 edges / 1740 communities**，产物不入库）。
- 悬挂审计：提交前 `python scripts/dangling_audit.py` **EXIT=0**（`_logs/b664_dangling_pre.log`：合计 20 枚与基线一致无新增，stepby-vue archived 430 枚逐枚核对通过）；提交后 `_logs/b664_dangling_post.log` 无新增。
- 三仓提交：stepby-axum **`90920e9465bbf23b87710a8e726359fddba2bb3a`**（`docs/testing-guide.md`，1 file）；stepby-vue 保持 `5d2ea623b3ce4f36981071f59c94ab1b5c55dee7`（无 diff）；root 提交 **`1c19d264e4052d21aaa42ae69f4ed0989af5d58a`**（12 files：本报告、主台账 §73、`CHANGELOG.md`、`AGENTS.md`、`TESTING.md`、`deploy/README.md`、`.github/workflows/ci.yml`、`scripts/ci_gate_coverage_guard.py`、`scripts/ci_zero_config_write_smoke.py`、`scripts/run-gates.py`、`scripts/recovery_gap.py`、`stepby-axum` gitlink）+ 本收尾记录补提交（最终 HEAD 见 `_logs/b664_git_verify.log`）；三仓 clean、stash 为空，根仓 gitlink 与子仓 HEAD 一致。

## 7. 结论与后续优先级建议

本轮按用户选定推荐顺序完成 **P1「发布级 CI 流水线固化」**：新增 `ci_gate_coverage_guard.py` 把 GATES 127 条脚本门禁与 `ci.yml` 逐条对账（15 条 live/browser/未提交 diff 等依赖边界逐条理由豁免），并自带 11 条双向自检；`ci.yml` 补齐 PyYAML 安装、20+ 离线静态/文档/手工守卫、Helm 渲染/nginx 校验、前端 vue-tsc 活性+棘轮与 prettier 棘轮、`repo-history`（dangling+Graphify）与 cold-start 零配置独立写链路探针（b652 54/54 真实 HTTP）；覆盖守卫成对进 GATES（132→134）并由文档派生锁对账；修复了夹具路径造成的 2 条悬挂误报。b653 写冒烟在新库存在 pending 窗口时序敏感（57/62），不纳入 CI 且不改写/不 mock。无业务源码/schema/权限/前端改动，主库与 8080 零写入；GitHub 远端尚未实际触发 workflow，属未验证边界。

下一批优先级建议（沿用用户选定列表顺序）：

1. **P1：运行态数据集刷新与下一十轮全量回归**——具备浏览器/Playwright、可登录测试账号（`STEPBY_TEST_USER`）和在线服务后刷新 deep-e2e 数据集并跑全量后端 libtest/integration/前端测试与 UNRUN 门禁；不 mock。
2. **P2：OpenAPI 质量二期**——将 `serde_json::Value` 响应逐步收敛为具名 VO，补充权限/租户元数据与客户端契约测试。
3. **P2：通知渠道生产化剩余项**——真实外部 SMTP/WebHook/Alertmanager 联调与 WebHook 死信归档/导出策略评估（b659 已完成 STARTTLS/465 双模式本地 TLS 桩与四族指标）。
4. **P3：能力型增强与外部系统**——ABAC/OPA/Cedar/ReBAC、云 KMS 等按需求立项，不凭默认假设扩面。