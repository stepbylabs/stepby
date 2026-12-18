# b605 质量循环：剩余已支持排序白名单列补齐与“我的登录”重置排序一致性

日期：2026-12-18

## 1. 发现与方案比较

| 候选 | 真实缺口 | 方案比较 | 采用方案 |
| --- | --- | --- | --- |
| 剩余后端排序白名单列前端未接线 | 在 b603（8 页）与 b604（5 个子列表）之后重新逐列对账后端 `*_SORTABLE_COLUMNS` 与前端首张表展示列，仍有 7 个页面共 13 列只有后端排序能力、前端表头不可排：告警规则 `id`；登录日志 `infoId`/`ipaddr`/`status`；“我的登录”`ipaddr`；操作日志 `operId`/`title`/`businessType`/`operIp`/`status`；变更留痕 `action`；岗位管理 `status`；用户管理 `loginDate` | 方案 A：前端当前页本地排序，会与 total/分页/导出错位；方案 B：复用既有 `orderByColumn`/`isAsc`、`applySortChange`、`useSortArrow`，只给后端白名单列加 `sortable="custom"` + 两态 `sort-orders`；方案 C：改后端补白名单外列（如 `dept.deptName`/`loginIp`/`silentMinutes`），改变接口契约且需要联表/表达式排序 | 采用 B：零后端源码改动、旧客户端不传排序参数行为不变；白名单外展示列保持不可排并由守卫显式锁定 |
| “我的登录”面板重置排序态不一致 | `monitor/logininfor/MyLoginPanel.vue` 的 `resetQuery()` 只把 `queryParams` 写回 `loginTime desc` 并 `handleQuery()`，没有同步表格实例排序态。Element Plus 的 `default-sort` 只在 table-header 挂载时执行 `store.commit('sort', { init: true })`（`node_modules/element-plus/es/components/table/src/table-header/index.mjs:71-81`），运行期 prop 变化不刷新箭头；用户先点 `status` 再重置时数据按 `loginTime desc` 返回但箭头仍停在 `status`，且 3 列原走默认三态轮转，可落到“无箭头但后端仍默认排序”的状态 | 方案 A：去掉程序化 `sort()`，数据与箭头继续不一致；方案 B：改 `applySortChange` 不取反，破坏用户同列再次点击切方向语义；方案 C：与 b604 六页同构——`ref="myLoginTableRef"` + `suppressSortChange` 闸住程序化 `sort('loginTime', 'descending')` 的 `sort-change` 事件 + 末尾单次 `handleQuery()`，所有列统一 `['descending', 'ascending']` 两态 | 采用 C：表头箭头、表格内部排序态与请求参数三者一致，且重置只发一次请求 |
| E2E 断言结果被 `detail.ok` 覆盖 | `sortable-completion-check.mjs` 与 b604 的 `sublist-sort-check.mjs` 都把 `check()` 写成 `{ name, ok: Boolean(ok), ...detail }`；当 `detail` 是检查结果对象（自带 `ok: true`）时，后展开的 `detail.ok` 会覆盖调用方传入的失败条件，断言失败仍可能显示 `ok: true` | 方案 A：逐个调用点删除 detail 中的 `ok`，仍可能被后续传入对象带回；方案 B：统一把 `ok: Boolean(ok)` 放到展开之后，调用方传入的判定永远优先 | 采用 B：两处 E2E 脚本同步修改并复跑通过 |

## 2. 落地明细

### 2.1 7 个页面补齐 13 个白名单展示列

| 页面 | 新增可排序列（与后端白名单对齐） | 不可排展示列（显式锁定） | 排序交互 |
| --- | --- | --- | --- |
| `src/views/monitor/alert/index.vue` | `id`（既有 name/metric/enabled/lastFiredAt 共 5 列） | `silentMinutes` | `useCrudTable` 排序事件与 `useSortArrow` |
| `src/views/monitor/logininfor/index.vue` | `infoId`、`ipaddr`、`status`（既有 userName/loginTime 共 5 列） | `loginLocation`、`browser`、`os`、`msg` | 手写 `applySortChange` + 两态 `sort-orders` |
| `src/views/monitor/logininfor/MyLoginPanel.vue` | `ipaddr`（既有 loginTime/status 共 3 列） | `loginLocation`、`browser`、`os`、`msg` | 手写 `applySortChange(..., 'short')` + 两态 `sort-orders` |
| `src/views/monitor/operlog/index.vue` | `operId`、`title`、`businessType`、`operIp`、`status`（既有 operName/operTime/costTime 共 8 列） | 无 | 手写 `applySortChange` + 两态 `sort-orders` |
| `src/views/system/auditChange/index.vue` | `action`（既有 tableName/operatorName/operatedAt 共 4 列） | `id`、`rowPk` | `useCrudTable` 排序事件与 `useSortArrow` |
| `src/views/system/post/index.vue` | `status`（既有 postId/postCode/postName/postSort/createTime 共 6 列） | 无 | `useCrudTable` 排序事件与 `useSortArrow` |
| `src/views/system/user/index.vue` | `loginDate`（既有 userId/userName/nickName/phonenumber/status/createTime 共 7 列） | `dept.deptName`、`loginIp` | `useCrudTable` 排序事件与 `useSortArrow` |

- 说明：`system/auditChange/index.vue` 的 `id` 列与 `rowPk` 列不在 `AuditChangeQueryDto` 的可排白名单内，保持不可排；`system/user` 的部门名称是嵌套展示列（`dept.deptName`），后端白名单为 `dept_id`，不制造假排序入口。
- 所有新增排序列都加 `:sort-orders="['descending', 'ascending']"`，避免点出第三态“取消排序”后箭头消失、后端又回落默认排序的展示不一致。

### 2.2 “我的登录”面板重置排序一致性

- 表格加 `ref="myLoginTableRef"`，脚本增加 `const myLoginTableRef = useTemplateRef('myLoginTableRef')` 与 `let suppressSortChange = false`。
- `resetQuery()`：先清空日期与状态并写回 `orderByColumn = 'loginTime'`、`isAsc = 'desc'`；随后 `suppressSortChange = true` → `myLoginTableRef.value?.sort('loginTime', 'descending')` → `suppressSortChange = false` → `handleQuery()` 一次。
- `handleSortChange()` 首句 `if (suppressSortChange) return`，屏蔽程序化 `sort()` 产生的 `sort-change` 事件，防止重复请求。
- `loginTime`/`status`/`ipaddr` 三列统一 `:sort-orders="['descending', 'ascending']"` 两态；`status` 列在重置后 `aria-sort` 回到空、`loginTime` 回到 `descending`。

### 2.3 同类横向检索

- **检索键**：后端 `*_SORTABLE_COLUMNS` 白名单、`<el-table-column` 开标签、`sortable="custom"`、`:sort-orders`、`resetQuery`、`table.*\.sort(`、`suppressSortChange`、`check(name, ok, detail)`、`SORT_REQUIRED_ROUTES`。
- **同一判据**：全量后端排序白名单与前端首张表展示列逐页对账（`monitor/alert`、`monitor/logininfor`、`monitor/logininfor/MyLoginPanel`、`monitor/operlog`、`system/auditChange`、`system/post`、`system/user`），13 个缺口全部补齐；白名单外展示列全部显式锁为不可排，未新增假入口。`table.sort` 调用点全仓 7 处：b604 的 6 个手写重置页 + 本轮 `MyLoginPanel`，全部为“query 预写 + `suppressSortChange` 闸 + 末尾单次取数”。
- **同一入口**：`/monitor/alert/list`、`/monitor/logininfor/list`、`/monitor/my-login/list`、`/monitor/operlog/list`、`/system/audit-change/list`、`/system/post/list`、`/system/user/list` 七个接口均经真实登录 E2E 点击验证：`orderByColumn` 精确等于列 prop、HTTP 200、每次点击只发一次请求。
- **同一渲染分支**：新增 `sortColumnCompletion.guard.test.ts` 只解析每页**首张表**的 `<el-table-column>` 开标签，精确断言 7 页可排集合等于后端白名单，并锁定不可排展示列；避开 `operlog` 合规/归档弹窗同名副表列的干扰。既有 `subListSortCoverage.guard.test.ts`、`listSortCoverage.guard.test.ts`、`sortWiring.guard.test.ts` 全部复跑通过（`sortWiring` 采集面 35 个 `.vue`）。
- **共享工具调用方**：`applySortChange`/`useSortArrow` 保持单一实现，未新增第二套排序协议；`sortable-completion-check.mjs` 与 `sublist-sort-check.mjs` 的 `check()` 断言覆盖缺陷同步修复；`page-loop-probe.mjs` 的 `SORT_REQUIRED_ROUTES` 扩到 20 条（新增 `/monitor/alert`、`/monitor/logininfor`、`/system/log/operlog`、`/system/log/auditChange`、`/system/user`）。
- **后端/多租户/权限面**：本轮无后端源码、无新接口、无权限点变更；排序仅作用于既有列表查询的 `ORDER BY` 白名单，沿用各服务原有租户过滤与权限校验路径。

### 2.4 测试脚本与守卫

- 新增 `stepby-vue/src/views/sortColumnCompletion.guard.test.ts`（2 tests）：
  - 7 页首张表可排 prop 集合精确等于后端白名单，每个新增列同时具备 `sortable="custom"` 与两态 `:sort-orders`；13 个不可排展示列必须存在且不可排。
  - 锁定 `MyLoginPanel` 的 `ref`/`useTemplateRef`/`suppressSortChange` 变量、`resetQuery` 中 `suppressSortChange = true` → `table.sort('loginTime', 'descending')` → `suppressSortChange = false` → 单次 `handleQuery()`、不直接 `getList()`，以及 `handleSortChange` 首句短路。
- 新增 `stepby-vue/tests/e2e/sortable-completion-check.mjs`（16 项断言）：逐页真实点击 12 个新增列（alert 1 + logininfor 3 + operlog 5 + auditChange 1 + post 1 + user 1）+ MyLoginPanel 的 `ipaddr`/`status` 2 项 + 重置默认排序单请求 + 重置后 `aria-sort` 归位 2 项。
- 修复 `sortable-completion-check.mjs` 与 `sublist-sort-check.mjs` 的 `check()` 字段覆盖缺陷：`{ name, ...detail, ok: Boolean(ok) }`。

## 3. 变化面验证

| 检查 | 结果 |
| --- | --- |
| 新增守卫 `sortColumnCompletion.guard.test.ts` | 2 passed、0 failed |
| 排序覆盖守卫（`subListSortCoverage` / `listSortCoverage` / `sortWiring`） | 4 + 2 + 4 passed、0 failed；`sortWiring` 采集面 35 个 `.vue` |
| 关联页面/工具测试（10 文件合计） | 36 passed、0 failed（新增守卫 2、`subListSortCoverage` 4、`listSortCoverage` 2、`sortWiring` 4、`MyLoginPanel` 5、`operlog/archiveRace` 4、`system/user` 目录 15） |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run lint` | EXIT=0（全仓 `eslint . --max-warnings=0`） |
| 前端 Prettier `--check`（变更与新增文件） | 全部匹配 |
| 前端 `npm run build:prod` | EXIT=0（入口 chunk `static/js/index-Xw1vSCTU.js`） |
| `npm run build:embedded` + `sync:embedded` + `check:embedded` | EXIT=0；嵌入 1074 文件、`.map=0` |
| 后端仅重建嵌入产物 `cargo build -j 4` | EXIT=0（1m13s；无后端源码改动）；重启后 pid 32972，`/health` 返回 `code=200`、`data.status=UP`、`data.db=UP`、`data.redis=UP` |
| 后端运行日志（E2E + 逐页探针） | 3 条启动期预期 WARN（local 模式忽略 Redis 配置、GeoLite2 缺失、permission fail-closed 提示）+ 1 条 `sys_frontend_error` web-vitals 批量写入慢 SQL（1.75s），无运行期错误 |
| 运行态 `sortable-completion-check.mjs` | EXIT=0：16/16 checks 通过、`failed=0`；`initStatus=200`；请求参数逐列核对：`orderByColumn=id/infoId/ipaddr/status/operId/title/businessType/operIp/status/action/status/loginDate/ipaddr/status`，均 `count=1`、`status=200` |
| 运行态“我的登录”重置 | EXIT=0：`mylogin.resetDefaultSortOnce` `count=1`、`status=200`、`orderByColumn=loginTime`、`isAsc=desc`；`mylogin.resetArrowBackToLoginTime` `firstAria=descending`、`statusAria=""` |
| 运行态 `sublist-sort-check.mjs` 复跑 | EXIT=0：24/24 通过、`failed=0`（验证修复后的 `check()` 辅助函数未破坏 b604 回归） |
| 运行态 `page-loop-probe.mjs --selftest` | `ok=true`、`total=72`、`routes=72`、`sortRequired=20` |
| 运行态逐页探针定向回归（6 条触达路由） | `pages=6 signalPages=0 backendWarnError=0 dbErrors=0`：`/monitor/alert sortReq=2`、`/monitor/logininfor sortReq=3`、`/system/log/operlog`/`/system/log/auditChange`/`/system/post`/`/system/user` 各 `sortReq=2`、`toast=0`、`sig=0` |
| 文档门禁与手工守卫 | 见第 5 节收尾记录 |
| 悬挂提交审计 | 见第 5 节收尾记录 |

## 4. 文件清单

- 前端修改（7 个 Vue）：`stepby-vue/src/views/monitor/alert/index.vue`、`stepby-vue/src/views/monitor/logininfor/index.vue`、`stepby-vue/src/views/monitor/logininfor/MyLoginPanel.vue`、`stepby-vue/src/views/monitor/operlog/index.vue`、`stepby-vue/src/views/system/auditChange/index.vue`、`stepby-vue/src/views/system/post/index.vue`、`stepby-vue/src/views/system/user/index.vue`
- 前端修改（测试与文档）：`stepby-vue/tests/e2e/sublist-sort-check.mjs`、`stepby-vue/tests/e2e/page-loop-probe.mjs`、`stepby-vue/tests/e2e/RUN-RECIPE.md`
- 前端新增：`stepby-vue/src/views/sortColumnCompletion.guard.test.ts`、`stepby-vue/tests/e2e/sortable-completion-check.mjs`
- 根仓修改：`CHANGELOG.md`、`docs/optimization/admin-console-audit-2026-12-18.md`、`docs/optimization/quality-loop-b605-2026-12-18.md`、`docs/optimization/dangling-audit-baseline.json`（若本轮归档 lint-staged 备份）、`stepby-vue` gitlink
- 后端修改：无（仅重建嵌入产物）

## 5. 收尾记录

- 后端提交：无源码改动，不新增后端提交；后端 HEAD 保持 `e98a26f2dd6e4a3bdef0b701596f583dc4c09e15`，工作树 clean（仅运行时重建嵌入产物）。
- 前端提交：`7bf67d449027ae282e768262a53a82955adaa385` `feat(frontend): complete whitelisted server sorting and fix my-login reset sort state`（12 文件，+483 / -10；工作树 clean）。
- 根仓提交：本轮 b605 文档与 gitlink 同步提交包含本文件、`CHANGELOG.md`、`docs/optimization/admin-console-audit-2026-12-18.md`、`docs/optimization/dangling-audit-baseline.json` 与 `stepby-vue` gitlink；提交后核对根仓 gitlink 指向前端 `7bf67d449027ae282e768262a53a82955adaa385`，三仓工作树 clean。
- 文档门禁：`python scripts/run-gates.py --only doc --log _b605_docgate.log` 结果 **PASS 7 / FAIL 0 / UNRUN 0（275s）**（docgate 264.8s、dupdoc 1.1s、docdeltasynth 6.7s、docdelta 0.5s、metricsdoc 0.7s、docnumsynth 1.3s、docnum 0.2s）；11 项手工守卫（`md_table_guard.py`、`doc_heading_guard.py`、`eol_discipline.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`doc_num_guard.py`、`n_claim_check.py`、`md_surface.py --consistency`、`doc_baseline_check.py --gate`、`n_ref_check.py --gate`、`doc_delta_guard.py`）全部 EXIT=0。
- 悬挂提交审计：前端提交时 lint-staged 生成备份 `8c6f171f83b1e02b98e010ecc4080db86fb7fbcf`（tree `4ed4c3deb4435bac9fe3928b03aa5d80d084b5f2`，与前端 HEAD `7bf67d449027ae282e768262a53a82955adaa385` 的 tree 逐字符相同，`git diff --name-only 8c6f171 HEAD` 为 0 文件）；已以旧归档 tip `ff55fd853ae4c214ad2693397ad5ba2f635381b0` 与本枚为父生成归档包装 `3d7de2058a78f34e2053f383a67544f187f59a94` 并前移 `refs/archive/lint-staged-backups`，旧 tip 与本枚均经 `merge-base --is-ancestor` 核对可达（EXIT=0）；在 `docs/optimization/dangling-audit-baseline.json` 写入逐枚 disposition 并执行 `dangling_audit.py --update-baseline`（archived 段覆盖 stepby-vue 383 枚），复跑 `dangling_audit.py` EXIT=0（三仓不可达合计 43 枚，全部在既有基线内）。
- 运行态服务：后端 pid 32972 保持运行，`/health` 返回 `data.status=UP`、`data.db=UP`、`data.redis=UP`。