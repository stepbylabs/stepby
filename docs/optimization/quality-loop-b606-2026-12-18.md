# b606 质量循环：写/测动作同步在途闸与配置加载失败闸

日期：2026-12-18

## 1. 发现与方案比较

| 候选 | 真实缺口 | 方案比较 | 采用方案 |
| --- | --- | --- | --- |
| 配置页加载失败后仍可写/测 | `aiConfig` 的测试连接按钮没有 `:disabled="!loaded"`，`onTest()` 也没有 `loaded` 早退；`uploadConfig` 的测试按钮已有同闸，但两页的 `onSave/onTest` 都只有 `saving/testing = true` 没有同步早退。加载失败时屏上是默认空表单，点“测试连通”会把“测屏上配置”的承诺变成测库里的旧值；同一拍连点/程序化二次触发可并发提交两次 | 方案 A：只在按钮加 `:loading`（下一帧才生效，挡不住同拍重入，也挡不住绕过 disabled 的脚本触发）；方案 B：仅依赖 `:disabled="!loaded"`（函数层仍无边界）；方案 C：按钮 `:disabled="!loaded"` + 处理器同步早退 `if (!loaded.value) return` + `if (saving/testing.value) return`，保存与测试两页共用同一口径 | 采用 C：界面禁用与函数边界双层防守，零后端改动 |
| IP 库配置未读到仍可打开默认表单 | `monitor/ip-location/index.vue` 初始/刷新时 `getIpLocationConfig()` 失败或 `status.configAvailable=false` 后，`config` 回落到默认 `{ updateSource: 'p3terx', autoUpdateEnabled: false }` 且凭据为空；“配置”“立即更新”仍可点，打开配置弹窗保存会覆盖真实更新源/自动更新开关。`loadConfig()` 在无 `data` 时此前还返回 `true` | 方案 A：只在模板禁用按钮；方案 B：新增 `configLoaded`（服务端配置是否真的读到）并与 `status.configAvailable` 合成 `configReady`，模板禁用 + 所有配置入口（`handleUpdate/confirmUpdate/handleOpenConfig/submitConfig`）统一同闸，`loadConfig` 无 data 也置未读到并返回 `false` | 采用 B：覆盖“请求失败”“响应无 data”“status 标记配置不可用”三种失败态 |
| 一批普通动作 handler 缺同步早退 | 静态扫描所有 `<el-button :loading="GATE">` 对应处理器，发现 23 个 Vue 文件中的写/批量/清理/提交动作只有 `GATE.value = true` 没有 `if (GATE.value) return`：流程保存/审批提交/流程审批、批量已读/全部已读、角色选人/数据权限、租户能力位保存、数据集/流程保存、消息偏好、头像上传、TOTP 生成、备份自导出、前端异常/调度日志/操作日志/WebHook 日志清空、操作日志 PDF 与链校验、可观测性清空、HTTP 调试、录制步骤/导入/回放、报表看板新建、用户偏好保存、上传配置/AI 配置保存与测试 | 方案 A：逐页人工记忆加闸（下一批新增按钮仍会漏）；方案 B：只靠 `:loading` 渲染态（同一拍重入必漏）；方案 C：处理器同步早退逐点修复 + 新守卫 `buttonActionGate.guard.test.ts` 按模板 `:loading` 数据流出口自动派生采集面，并要求早退在首个 `await` 之前；读请求加载器、上游同步闸回调、跨写者互斥别名逐条带理由豁免且校验豁免键仍被观测到 | 采用 C：结构上防新增按钮漏闸，豁免不会静默腐化 |

## 2. 落地明细

### 2.1 配置页加载失败闸与同步早退

- `src/views/system/aiConfig/index.vue`：测试按钮补 `:disabled="!loaded"`；`onSave` 加 `if (saving.value) return`；`onTest` 加 `if (!loaded.value) return` 与 `if (testing.value) return`。
- `src/views/system/uploadConfig/index.vue`：保留既有 `:disabled="!loaded"` 与 `onTest` 的 loaded 早退；`onSave` 加 `if (saving.value) return`，`onTest` 加 `if (testing.value) return`。
- `src/views/monitor/ip-location/index.vue`：新增 `configLoaded` 与 `configReady = configLoaded && configAvailable`；`loadConfig()` 成功且有 `data` 才置 `configLoaded=true`，无 `data`/异常置 `false`（异常保留 `refreshError=true`）；“立即更新”“配置”按钮加 `:disabled="!configReady"`；`handleUpdate`、`confirmUpdate`、`handleOpenConfig`、`submitConfig` 全部过 `configReady` 闸（`submitConfig` 在 `configFormRef` 检查之后立即判闸）。

### 2.2 写/批量/清理动作同步早退闸（23 个 Vue）

- 组件与浮层：`src/components/UserPrefsDialog/index.vue`（`handleSave`）、`src/views/flow/designer/index.vue`（`handleSave`、`confirmGraphSubmit`）、`src/views/report/dataset/index.vue`（`handleSave`）。
- 系统管理：`src/views/system/flow/index.vue`（`handleAct`）、`src/views/system/notice-center/index.vue`（`handleBatchRead`、`handleMarkAllRead`）、`src/views/system/role/selectUser.vue`（`handleSelectUser`）、`src/views/system/role/DataScopeDialog.vue`（`submitDataScope`）、`src/views/system/tenant/index.vue`（`saveCapabilities`）、`src/views/system/backup/index.vue`（`handleSelfExport`）、`src/views/system/webHook/log/index.vue`（`handleClean`）、`src/views/system/user/profile/msgPref.vue`（`handleSave`）、`src/views/system/user/profile/totp.vue`（`handleSetup`）、`src/views/system/user/profile/userAvatar.vue`（裁剪回调首行 `submitLoading` 早退）。
- 监控与工具：`src/views/monitor/frontendError/index.vue`（`handleClean`）、`src/views/monitor/job/log.vue`（`handleClean`）、`src/views/monitor/operlog/index.vue`（`handleClean`、`handlePrintPdf`、`handleVerifyChain`）、`src/views/monitor/observability/index.vue`（`handleClearSlow`、`handleClearError`）、`src/views/tool/http-debugger/index.vue`（`send`）、`src/views/tool/recording/index.vue`（`submitStepEdit`、`submitImport`、`submitReplay`）、`src/views/tool/reportBoard/index.vue`（`postNewBoard`）。

### 2.3 同类横向检索

- **检索键**：模板 `<el-button :loading="裸标识符">`、脚本 `GATE.value = true`、`if (GATE.value) return`、`await` 先后顺序、`loaded`、`configReady/configLoaded/configAvailable`、`saving/testing/submitLoading/cleanLoading/replayLoading`。
- **同一判据**：全仓 180+ 个 Vue 自动扫描出所有 `:loading` 布尔闸的写/测动作，全部 23 个文件补齐同步早退；`aiConfig` 与 `uploadConfig` 的保存/测试统一为“加载闸 + 在途闸”；`ipLocation` 的所有基于配置的入口统一为同一个 `configReady`。读请求加载器/预览（`HeaderNotice/DetailView#fetchDetail`、`JobStatsPanel#load`、`operlog#loadArchiveList/#loadComplianceReport`、`dataset#runPreview`、`dataRule#loadRoles`、`recycle#getList`、`reportBoard#loadPage`、`ai/panel#ask`）、回调入口（`ExcelImportDialog#handleHttpRequest` 由 `handleSubmit` 同步首行闸守卫）、别名同步闸（`gen/importTable#handleImportTable` 由 `importBusy` 守卫）逐条带理由列入 `BUTTON_ACTION_GATE_EXEMPT`，并断言每个豁免键仍被源码观测到。
- **同一入口**：配置接口 `GET /system/aiConfig`、`GET /system/uploadConfig`、`GET /system/ipLocation/config` 的失败态经新 E2E 在真实嵌入式前端验证；所有动作按钮处理器早退由单测行为测试与静态守卫双重覆盖。`ipLocation` 的 `loadConfig()` 无 data 返回 `false` 同步修正了刷新成功提示口径（两路都真成功才提示成功）。
- **同一渲染分支**：新守卫直接按模板 `:loading` 绑定派生，不维护页面/函数白名单；合成测试覆盖缺早退、`if (gate.value || ...) return`、注释里的假闸、早退晚于 `await`、豁免命中与过期豁免断言。
- **共享工具调用方**：未修改共享请求/弹窗/排序工具；新守卫复用 `maskVueSource`、`templateRegion`、`scanFunctionRanges`，`templateRegion` 覆盖所有 `<script>` 块、掩码保持等长并屏蔽注释；既有 `busyGateOrder`/`outboundSyncGate`/`submitGuard`/`confirmReentrancy` 全部复跑通过。

### 2.4 测试脚本与守卫

- 新增 `stepby-vue/src/utils/buttonActionGate.guard.test.ts`（3 tests）：合成双向（缺早退/复合条件/注释假闸/晚于 await 的闸）、豁免键观测与过期豁免断言、真实树采集面（文件数 ≥180、观测闸数 ≥35）。
- 补充页面行为测试：
  - `aiConfigPage.test.ts`：加载失败时测试连通按钮禁用且点击不出网；测试连接/保存同一拍连点两次各只发一次请求。
  - `uploadConfigPage.test.ts`：测试连接与保存同一拍连点两次各只发一次请求。
  - `ipLocationPage.test.ts`：配置请求失败 / `configAvailable=false` 时配置与立即更新均禁用且绕过点击不打开弹窗、不发更新请求；配置保存同一拍连点两次只发一次保存请求（`el-form` stub 补 `validate`）。
- 新增 `stepby-vue/tests/e2e/config-load-gate-check.mjs`（8 项断言）：真实登录 + 路由拦截三处配置读取失败，断言 `aiConfig`/`uploadConfig` 测试连通按钮禁用且零 `/test` 请求、`ipLocation` 配置与立即更新按钮禁用且零更新请求/无确认弹窗、无 pageerror。
- `stepby-vue/tests/e2e/RUN-RECIPE.md` 增 3.152 节记录脚本用法与教训（页面路由与配置 API 同路径时必须按 `resourceType` 放行 document 请求；按钮实际文案为“测试连通”）。

## 3. 变化面验证

| 检查 | 结果 |
| --- | --- |
| 新增守卫 `buttonActionGate.guard.test.ts` | 3 passed、0 failed（合成含 `await` 前置反例判红；真实树 0 违规、0 过期豁免） |
| 目标页面测试（aiConfig/uploadConfig/ipLocation + 新守卫） | 4 文件 31 passed、0 failed |
| 关联页面/守卫测试（19 个目录 36 个文件 + 5 个工具守卫） | 36 文件 216 passed、0 failed |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run lint`（全仓 `eslint . --max-warnings=0`） | EXIT=0 |
| 变更与新增文件 Prettier `--check` | 全部匹配 |
| 前端 `npm run build:prod` | EXIT=0 |
| `npm run build:embedded` + `sync:embedded` + `check:embedded` | EXIT=0；嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-C40m6IDp.js` |
| 后端仅重建嵌入产物 `cargo build -j 4`（无后端源码改动） | EXIT=0（1m40s）；`cargo clippy --lib` 先前 EXIT=0 无 warning；停旧 pid 32972、重启后 pid 10336，`/health` 返回 `code=200`、`status=UP`、`db=UP`、`redis=UP` |
| 后端运行日志（E2E + 逐页探针） | 183 行中仅 3 条启动期预期 WARN（local 模式忽略 Redis 配置、GeoLite2 缺失、permission fail-closed 提示），无运行期 WARN/ERROR |
| 运行态 `config-load-gate-check.mjs` | EXIT=0：8/8 通过、`failed=0`（aiConfig 2 项、uploadConfig 2 项、ipLocation 3 项、noPageErrors 1 项） |
| 运行态 `page-loop-probe.mjs` 改动面 22 条路由 | EXIT=0：`pages=22 signalPages=0 backendWarnError=0 dbErrors=0`，逐页 `toast=0 sig=0` |
| 文档门禁与手工守卫 | 见第 5 节收尾记录 |
| 悬挂提交审计 | 见第 5 节收尾记录 |

## 4. 文件清单

- 前端修改（23 个 Vue）：`stepby-vue/src/components/UserPrefsDialog/index.vue`、`stepby-vue/src/views/flow/designer/index.vue`、`stepby-vue/src/views/monitor/frontendError/index.vue`、`stepby-vue/src/views/monitor/ip-location/index.vue`、`stepby-vue/src/views/monitor/job/log.vue`、`stepby-vue/src/views/monitor/observability/index.vue`、`stepby-vue/src/views/monitor/operlog/index.vue`、`stepby-vue/src/views/report/dataset/index.vue`、`stepby-vue/src/views/system/aiConfig/index.vue`、`stepby-vue/src/views/system/backup/index.vue`、`stepby-vue/src/views/system/flow/index.vue`、`stepby-vue/src/views/system/notice-center/index.vue`、`stepby-vue/src/views/system/role/DataScopeDialog.vue`、`stepby-vue/src/views/system/role/selectUser.vue`、`stepby-vue/src/views/system/tenant/index.vue`、`stepby-vue/src/views/system/uploadConfig/index.vue`、`stepby-vue/src/views/system/user/profile/msgPref.vue`、`stepby-vue/src/views/system/user/profile/totp.vue`、`stepby-vue/src/views/system/user/profile/userAvatar.vue`、`stepby-vue/src/views/system/webHook/log/index.vue`、`stepby-vue/src/views/tool/http-debugger/index.vue`、`stepby-vue/src/views/tool/recording/index.vue`、`stepby-vue/src/views/tool/reportBoard/index.vue`
- 前端修改（测试与文档）：`stepby-vue/src/views/system/aiConfig/aiConfigPage.test.ts`、`stepby-vue/src/views/system/uploadConfig/uploadConfigPage.test.ts`、`stepby-vue/src/views/monitor/ip-location/ipLocationPage.test.ts`、`stepby-vue/tests/e2e/RUN-RECIPE.md`
- 前端新增：`stepby-vue/src/utils/buttonActionGate.guard.test.ts`、`stepby-vue/tests/e2e/config-load-gate-check.mjs`
- 根仓修改：`CHANGELOG.md`、`docs/optimization/admin-console-audit-2026-12-18.md`、`docs/optimization/quality-loop-b606-2026-12-18.md`、`docs/optimization/dangling-audit-baseline.json`（若本轮归档 lint-staged 备份）、`stepby-vue` gitlink
- 后端修改：无（仅重建嵌入产物）

## 5. 收尾记录

- 前端提交：`7dd20134f0068438aab06cde8284642a59e23d78` `fix(frontend): guard action reentry and config-load failure gates`（29 文件，+644 / -7；工作树 clean）。
- 根仓提交：本轮 b606 文档、CHANGELOG、audit、baseline 与 `stepby-vue` gitlink 同步提交；提交后核对根仓 gitlink 指向前端 `7dd20134f0068438aab06cde8284642a59e23d78`，三仓工作树 clean，后端 HEAD 保持 `e98a26f2dd6e4a3bdef0b701596f583dc4c09e15`。
- 文档门禁：`python scripts/run-gates.py --only doc --log _b606_docgate.log` 结果 **PASS 7 / FAIL 0 / UNRUN 0（168s）**（docgate 158.1s、dupdoc 1.1s、docdeltasynth 5.9s、docdelta 0.4s、metricsdoc 0.7s、docnumsynth 1.2s、docnum 0.2s）；11 项手工守卫（`md_table_guard.py`、`doc_heading_guard.py`、`eol_discipline.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`doc_num_guard.py`、`n_claim_check.py`、`md_surface.py --consistency`、`doc_baseline_check.py --gate`、`n_ref_check.py --gate`、`doc_delta_guard.py`）全部 EXIT=0。
- 悬挂提交审计：前端提交时 lint-staged 生成备份 `f782a089b452ebe8e226129b4b884de64e8ae8d0`（tree `172144cfb0eee3cf5f29d5d8b19ceda5cdea47a4`，与前端 HEAD `7dd20134f0068438aab06cde8284642a59e23d78` 的 tree 逐字符相同，`git diff --name-only f782a08 HEAD` 为 0 文件）；已以旧归档 tip `3d7de2058a78f34e2053f383a67544f187f59a94` 与该备份为父生成归档包装 `ff5e88ef1e8af85592691505ee3dc9a8429d8f0a` 并前移 `refs/archive/lint-staged-backups`，旧 tip 与备份均经 `merge-base --is-ancestor` 核对可达（EXIT=0）；在 `docs/optimization/dangling-audit-baseline.json` 写入逐枚 disposition 并执行 `dangling_audit.py --update-baseline`（archived 段覆盖 stepby-vue 384 枚），复跑 `dangling_audit.py` EXIT=0（三仓不可达合计 43 枚，全部在既有基线内）。
- 运行态服务：后端 pid 10336 保持运行，`/health` 返回 `data.status=UP`、`data.db=UP`、`data.redis=UP`。