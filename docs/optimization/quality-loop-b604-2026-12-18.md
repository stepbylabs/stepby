# b604 质量循环：子列表服务端排序补齐与重置排序一致性修复

日期：2026-12-18

## 1. 发现与方案比较

| 候选 | 真实缺口 | 方案比较 | 采用方案 |
| --- | --- | --- | --- |
| 子列表/弹窗排序缺口 | 后端排序白名单已开放，但 5 个列表/弹窗前端没有排序入口：`tool/gen/index.vue` 的 `tableName` / `tableComment`、`tool/gen/importTable.vue` 的 `tableName` / `tableComment`、`system/notice/ReadUsers.vue` 五个展示列、`system/role/authUser.vue` 与 `selectUser.vue` 五个展示列 | 方案 A：前端对当前页本地排序，会绕过服务端白名单导致 total、分页与导出错位；方案 B：复用既有 `orderByColumn` / `isAsc`、`useSortArrow`、`applySortChange`，只对后端白名单列开放；方案 C：改后端补更多列，改变接口契约且部分列（如导入弹窗创建/更新时间）数据库元信息查询无排序列 | 采用 B：零后端源码改动、旧客户端不传排序参数行为不变；白名单外的 `className`、邮箱、导入弹窗创建/更新时间明确不露出排序入口 |
| 重置排序方向取反 / 双请求 | 6 个手写重置页在 `resetQuery` 中调用 `table.sort(defaultSort...)`；Element Plus 的 `sort()` 无条件 emit `sort-change`。`tool/gen/index.vue` 先写回默认排序再 `sort()` 会被 `applySortChange` 同列同向取反为升序（表头仍显示降序），默认排序下还双请求；其余 5 页先 `handleQuery()` 再 `sort()` 固定双请求 | 方案 A：去掉程序化 `sort()`，表头箭头与重置后的实际排序不一致；方案 B：改 `applySortChange` 不取反，会破坏用户再次点击表头切换方向语义；方案 C：显式写默认排序字段 → 屏蔽程序化 `sort()` 的 `sort-change` 事件 → 末尾统一 `getList()` 一次 | 采用 C：六个页面同构修复，既保留表头箭头同步，又保证单次请求和方向正确 |

## 2. 落地明细

### 2.1 子列表与弹窗补齐服务端排序

| 页面 | 接入方式 | 可排序列（与后端白名单对齐） | 不可排展示列（显式锁定） |
| --- | --- | --- | --- |
| `src/views/tool/gen/index.vue` | 沿用 `useCrudTable` 排序与 `useSortArrow`；表名/表描述列加 `sortable="custom"` | `tableName`、`tableComment`、`createTime`、`updateTime` | `className` |
| `src/views/tool/gen/importTable.vue` | 手写 `handleSortChange` + `applySortChange` + `useSortArrow`；表头绑定 `:default-sort` / `@sort-change`；`show()` 与 `resetQuery` 清空排序字段并 `clearSort()` | `tableName`、`tableComment` | `createTime`、`updateTime`（`DB_TABLE_SORTABLE_COLUMNS` 不含） |
| `src/views/system/notice/ReadUsers.vue` | 手写排序接线；`open()` / `resetQuery()` / `handleClose()` 清理排序字段并 `clearSort()` | `userName`、`nickName`、`deptName`、`phonenumber`、`readTime` | 无（序号列非字段） |
| `src/views/system/role/authUser.vue` | 手写排序接线；`resetQuery()` 清空排序字段并 `clearSort()` | `userName`、`nickName`、`phonenumber`、`status`、`createTime` | `email` |
| `src/views/system/role/selectUser.vue` | 与 `authUser.vue` 同用 `AUTH_USER_SORTABLE_COLUMNS`；`show()` 与 `resetQuery()` 清空排序字段并 `clearSort()` | `userName`、`nickName`、`phonenumber`、`status`、`createTime` | `email` |

- 补 `importTable.test.ts` 的表格 stub 暴露 `clearSort`，与 Element Plus 实际实例方法一致。

### 2.2 六个手写重置页修复（同类横向）

| 页面 | 默认排序 | 修复前行为 | 修复后行为 |
| --- | --- | --- | --- |
| `src/views/tool/gen/index.vue` | `createTime` 降序 | 先写回默认排序再 `sort()`，`sort-change` 被 `applySortChange` 同列同向取反为升序；在默认排序下双请求 | 显式写默认排序字段 → `suppressSortChange` 包住 `sort()` → 末尾单次 `getList()` |
| `src/views/monitor/job/log.vue` | `createTime` 降序 | 先 `handleQuery()` 再 `sort()`，固定两次请求 | 同上，单次请求且显式带 `createTime` 降序 |
| `src/views/monitor/logininfor/index.vue` | `loginTime` 降序 | 先 `handleQuery()` 再 `sort()`，固定两次请求 | 同上，加载时重置 `defaultSort` 后显式下发 |
| `src/views/monitor/operlog/index.vue` | `operTime` 降序 | 先 `handleQuery()` 再 `sort()`，固定两次请求 | 同上，沿用手写的 `applySortChange(..., 'short')` 用户点击语义 |
| `src/views/system/message/log/index.vue` | `sendTime` 降序 | 先 `handleQuery()` 再 `sort()`，固定两次请求 | 同上 |
| `src/views/system/webHook/log/index.vue` | `createTime` 降序 | 先 `handleQuery()` 再 `sort()`，固定两次请求 | 同上 |

### 2.3 同类横向检索

- **检索键**：后端 `*_SORTABLE_COLUMNS` 白名单、`sortable="custom"`、`@sort-change`、`applySortChange`、`useSortArrow`、`clearSort`、`.sort(defaultSort`、`defaultSort`、`resetQuery`、`handleSortChange`。
- **同一判据**：逐文件对账后端 `GenTableQueryDto::SORTABLE_COLUMNS`、`GenTableQueryDto::DB_TABLE_SORTABLE_COLUMNS`、`NoticeReadUserQueryDto::READ_USER_SORTABLE_COLUMNS`、`AuthUserQueryDto::AUTH_USER_SORTABLE_COLUMNS` 与前端表头 `prop`；5 个子列表缺口全部补齐，未引入白名单外列。全仓 `.sort(defaultSort...)` 仅命中上述 6 个页面，全部纳入修复并由守卫钉住；代码生成旧 `sortWasDefault` 分支删除。
- **同一入口**：`/tool/gen/list`、`/tool/gen/db/list`、`/system/notice/readUsers/list`、`/system/role/authUser/allocatedList`、`/system/role/authUser/unallocatedList` 五个接口均经运行态 E2E 真实点击验证排序参数、HTTP 200 与单次请求；六个重置页同法验证默认排序与单次请求。
- **同一渲染分支**：`src/views/subListSortCoverage.guard.test.ts` 按 `<el-table-column>` 开标签解析精确比较可排集合（非全文出现匹配），锁定 5 个子列表可排/不可排展示列、4 个手写重置/打开清排序与 6 个重置页的 `suppressSortChange` 结构；`sortWiring.guard.test.ts` 采集面由 31 个 `.vue` 扩到 35 个 `.vue` 并全部通过。
- **共享工具调用方**：`applySortChange` 与 `useSortArrow` 无第二份实现；6 个手写重置页统一为同一模式，无遗漏；后端代码未改，不涉及多租户/权限新接口面。

### 2.4 测试脚本与守卫

- 新增 `stepby-vue/src/views/subListSortCoverage.guard.test.ts`（4 tests）：逐列表锁定排序事件/默认箭头/`useSortArrow`/`applySortChange`、精确可排列表集合、不可排展示列、重置清排序、弹窗打开清排序、六个重置页防取反/双请求结构。
- 新增 `stepby-vue/tests/e2e/sublist-sort-check.mjs`（24 checks）：真实登录并逐一点击 5 个子列表/弹窗的排序表头，验证请求次数、`status`、`orderByColumn`、`isAsc`、重置清排序；另逐页验证 6 个手写重置页的默认排序与单次请求。
- `stepby-vue/tests/e2e/page-loop-probe.mjs`：`SORT_REQUIRED_ROUTES` 新增 `/tool/gen`，`--selftest` 输出 72 条路由、10 组无重无漏、`sortRequired=15`。
- `stepby-vue/tests/e2e/RUN-RECIPE.md` 新增 3.150 节，记录用法与 b604 教训。

## 3. 变化面验证

| 检查 | 结果 |
| --- | --- |
| 新增守卫 `subListSortCoverage.guard.test.ts` | 4 passed、0 failed |
| 排序守卫 `listSortCoverage.guard.test.ts` + `sortWiring.guard.test.ts` | 2 passed + 4 passed；`sortWiring` 采集面 35 个 `.vue` |
| 关联页面/工具测试（9 文件） | 32 passed、0 failed（subListSortCoverage、listSortCoverage、sortWiring、importTable、JobStatsPanelRace、archiveRace、markPending.link、dataScopeDialog、notice/index.guard） |
| 并发/弹窗/选择语义守卫（4 文件） | 17 passed、0 failed（dialogCloseSemantics、listFailureClearsRows、reserveSelection、sortWiring） |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run lint` | EXIT=0（全仓 `eslint . --max-warnings=0`） |
| 前端 Prettier `--check`（变更与新增文件） | 全部匹配 |
| 前端 `npm run build:prod` | EXIT=0 |
| 前端 `npm run build:embedded` + `sync:embedded` + `check:embedded` | EXIT=0；嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-B3tmQCuV.js` |
| 后端仅重建嵌入产物 `cargo build -j 4` | EXIT=0（1m03s；无后端源码改动）；重启后 pid 7468，`/health` 返回 `code=200`、`data.status=UP`、`data.db=UP`、`data.redis=UP` |
| 后端运行日志（E2E + 逐页探针） | 仅 3 条启动期预期 WARN（local 模式忽略 Redis 配置、mmdb 缺失、fail-closed 提示），无运行期 WARN/ERROR |
| 运行态 `sublist-sort-check.mjs` | EXIT=0：24/24 checks 通过、`failed=0`；真实请求示例：`/tool/gen/list?...orderByColumn=tableName&isAsc=descending`、`/tool/gen/db/list?...orderByColumn=tableComment&isAsc=descending`、`/system/notice/readUsers/list?...orderByColumn=readTime&isAsc=descending`、`/system/role/authUser/allocatedList?...orderByColumn=userName&isAsc=descending`、`/system/role/authUser/unallocatedList?...orderByColumn=createTime&isAsc=descending` |
| 运行态重置单请求（6 页） | 全部 `count=1`、`status=200`、显式默认排序：gen `createTime desc`、job-log `createTime desc`、logininfor `loginTime desc`、operlog `operTime desc`、msg-log `sendTime desc`、webhook-log `createTime desc` |
| 运行态 `page-loop-probe.mjs --selftest` | `ok=true`、`total=72`、`routes=72`、`sortRequired=15` |
| 运行态逐页探针定向回归（8 条触达路由） | `pages=8 signalPages=0 backendWarnError=0 dbErrors=0`；`/tool/gen sortReq=3`，`/system/notice`、`/system/role`、`/monitor/job`、`/monitor/logininfor`、`/system/log/operlog`、`/system/msg/log`、`/system/webHook/log` 均 `sortReq=2`、`toast=0`、`sig=0` |
| 文档门禁与手工守卫 | `run-gates.py --only doc` PASS 7 / FAIL 0 / UNRUN 0（210s）；11 项手工守卫全部 EXIT=0 |
| 悬挂提交审计 | 归档 lint-staged 备份 `81a6ad5` 后 `dangling_audit.py --update-baseline` EXIT=0；复跑 `dangling_audit.py` EXIT=0（三仓不可达 43 枚全部在基线内，`archived` 段 382 枚逐枚核对） |

## 4. 文件清单

- 前端修改：`stepby-vue/src/views/tool/gen/index.vue`、`stepby-vue/src/views/tool/gen/importTable.vue`、`stepby-vue/src/views/tool/gen/importTable.test.ts`、`stepby-vue/src/views/system/notice/ReadUsers.vue`、`stepby-vue/src/views/system/role/authUser.vue`、`stepby-vue/src/views/system/role/selectUser.vue`、`stepby-vue/src/views/monitor/job/log.vue`、`stepby-vue/src/views/monitor/logininfor/index.vue`、`stepby-vue/src/views/monitor/operlog/index.vue`、`stepby-vue/src/views/system/message/log/index.vue`、`stepby-vue/src/views/system/webHook/log/index.vue`、`stepby-vue/tests/e2e/page-loop-probe.mjs`、`stepby-vue/tests/e2e/RUN-RECIPE.md`
- 前端新增：`stepby-vue/src/views/subListSortCoverage.guard.test.ts`、`stepby-vue/tests/e2e/sublist-sort-check.mjs`
- 根仓修改：`CHANGELOG.md`、`docs/optimization/admin-console-audit-2026-12-18.md`、`docs/optimization/quality-loop-b604-2026-12-18.md`、`docs/optimization/dangling-audit-baseline.json`、`stepby-vue` gitlink
- 后端修改：无（仅重建嵌入产物）

## 5. 收尾记录

- 后端提交：无源码改动，不新增后端提交；后端 HEAD 保持 `e98a26f2dd6e4a3bdef0b701596f583dc4c09e15`，工作树 clean（仅运行时重建嵌入产物）。
- 前端提交：`384d9fa0b506f9cae8cf0007bcda87c6623f1c33` `feat(frontend): wire sublist server sorting and fix reset sort duplicate requests`（15 文件，+765 / -41；工作树 clean）。
- 根仓提交：本轮 b604 文档与 gitlink 同步提交包含本文件、`CHANGELOG.md`、`docs/optimization/admin-console-audit-2026-12-18.md`、`docs/optimization/dangling-audit-baseline.json` 与 `stepby-vue` gitlink；提交后核对根仓 gitlink 指向前端 `384d9fa0b506f9cae8cf0007bcda87c6623f1c33`，三仓工作树 clean。
- 文档门禁：`python scripts/run-gates.py --only doc --log _b604_docgate.log` 结果 **PASS 7 / FAIL 0 / UNRUN 0（210s）**（docgate 201.7s、dupdoc 0.9s、docdeltasynth 5.2s、docdelta 0.4s、metricsdoc 0.6s、docnumsynth 1.1s、docnum 0.2s）；11 项手工守卫（`md_table_guard.py`、`doc_heading_guard.py`、`eol_discipline.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`doc_num_guard.py`、`n_claim_check.py`、`md_surface.py --consistency`、`doc_baseline_check.py --gate`、`n_ref_check.py --gate`、`doc_delta_guard.py`）全部 EXIT=0；`scripts/doc_num_guard.py` 确认资源闸数字与代码一致。
- 悬挂提交审计：前端提交时 lint-staged 生成备份 `81a6ad51194c73f3fecc795e8990c8d3c0c74956`（tree `3a70a8629ac1b8be8cb421fee99468d8a9ea2704`，与前端 HEAD `384d9fa0b506f9cae8cf0007bcda87c6623f1c33` 的 tree 逐字符相同，`git diff --name-only 81a6ad5 HEAD` 为空）；已以旧归档 tip `9fe431cdb1bb95396abe7b5b83c2d3a074737531` 与本枚为父生成归档包装 `ff55fd853ae4c214ad2693397ad5ba2f635381b0` 并前移 `refs/archive/lint-staged-backups`，旧 tip 与本枚均经 `merge-base --is-ancestor` 核对可达；在 `docs/optimization/dangling-audit-baseline.json` 写入逐枚 disposition 并执行 `dangling_audit.py --update-baseline`（archived 段覆盖 stepby-vue 382 枚），复跑 `dangling_audit.py` EXIT=0（三仓不可达合计 43 枚，全部在既有基线内）。
- 运行态服务：后端 pid 7468 保持运行，`/health` 返回 `data.status=UP`、`data.db=UP`、`data.redis=UP`。