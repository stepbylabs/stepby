# 质量批次 b564 — 流程定义草稿发布入口死锁、历史版本发布 500 与并发发布/删除竞态

- 日期：2026-12-17
- 起点：根 `90ce61dc74cc0125d980e2bcae3d390b56f9e8ff` / 后端 `bdacc892021bc1786a91d14b4b8e5304a2e60a91` / 前端 `51ae706812a4e12161273b0b56ef3d49c54e6550`（三仓 clean，b563 终态）
- 性质：P1 功能死锁/UX（新建流程无法发布）+ P1 并发正确性（发布/删除竞态）+ P2 错误语义（历史版本发布撞唯一索引 500）

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-vue/src/views/flow/designer/index.vue` 发布按钮 | `v-if="row.isLatest === '1'"`。但后端 `flow_definition_service::add` 新建草稿固定写 `is_latest="0"`（集成测试断言 `isLatest == Some("0")`），实体注释口径为 `'1'=每 code 最新已发布版 / '0'=历史草稿` ⇒ 新建流程保存后列表里永远没有发布按钮，画图→保存→发布的闭环在真实 UI 断开。 | 确认真实缺陷（P1 功能死锁/UX） |
| `flow_definition_service::publish` 版本与状态 | 对任意 `flow_id` 直接发布时按 `m.version + 1` 插新行；发布 v1 草稿生成 v2 后，旧 v1 再被调用（旧草稿/历史版本）会插 version=2 撞 `(tenant_id, flow_code, version)` 唯一索引，返回 500 而非业务可理解的 4xx。 | 确认真实缺陷（P2 错误语义/API 健壮性） |
| `publish` 并发认领 | 事务内按租户+编码查 is_latest='1' 后按主键无条件 `update` 降级，未校验 is_latest 条件与影响行数；并发发布同一最新版时后者可覆盖前者刚插入行的 is_latest 再靠唯一索引失败，且草稿并发发布没有认领 CAS。 | 确认真实缺陷（P1 并发正确性/审计幂等） |
| `flow_definition_service::remove` 并发删除 | 事务内先查存活行，再把每条按 `flow_id` 无条件更新 del_flag/改名；并发删除第二请求可把已删行再次改名并按原 operator/now 再写一条 DELETE 审计，未限定 `del_flag='0'` 也未校验影响行数。 | 确认真实缺陷（P2 并发审计幂等） |
| 版本对比同编码过滤 `openDiff` | 前端 `sameCode` 只按 `flowCode` 过滤；平台操作者列表可同时含多个租户，同编码跨租户会取到别的租户 latest 做对比基准。 | 确认真实缺陷（P2 多租户 UX/正确性），与本批发布判定同源按 `tenantId + flowCode` 收敛 |
| 其它流程入口 | `edit` 已有 update_time CAS；`add` 的查重/唯一索引与既有集成链路一致；`sys_flow_service` 只读取已发布 latest 推进单据，不写 flow_definition。 | 无需改动 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| 前端只放开草稿按钮，后端保持任意 flow_id 可发布 | 仅改 `v-if` 一行 | 不采用：历史草稿仍可经 API 发布撞唯一索引 500，并发发布/删除仍可双写或覆盖 |
| 后端把 `add` 改为 `is_latest='1'` | 让新草稿变 latest | 不采用：与实体语义（'1'=最新已发布版）和既有集成断言冲突，且历史草稿/并发问题仍在 |
| 后端按可发布态分分支并在事务内条件认领 + 前端按「latest 或尚无 latest 的草稿」显示按钮（采用） | `publish`：`is_latest='1'` 走 `is_latest='1'` 条件降级 CAS；`status='0'` 草稿在无同租户同编码 latest 时走 update_time 快照 CAS 认领；其它状态 400 `def_not_latest`；失败方 409 且不写审计。`remove`：更新加 `del_flag='0'` 并校验影响行数，不足 404 回滚整批。前端 `isPublishable` 按同租户同编码判断，`openDiff` 同源加 `tenantId`。 | **采用**：保持 `is_latest` 语义与集成测试契约，修复 UI 闭环与 API 并发/错误语义 |

## 3. 落地

### F1 后端发布状态机与条件认领（`src/service/flow_definition_service.rs`）

- 新增双语错误文案 `error.flow.def_not_latest`（`locales/zh-CN.yml`、`locales/en-US.yml`）。
- `publish` 在事务内按三类处理：
  1. `m.is_latest == "1"`：查本行 `is_latest='1'` + `del_flag='0'`，用 `update_many` 带 `FlowId + IsLatest='1' + DelFlag='0'` 条件降级并断言 `rows_affected == 1`，否则 409 `error.flow.def_conflict`。
  2. `m.status == "0"`（新建草稿）：查同租户同编码存活 latest，存在则 400 `def_not_latest`；不存在则用 `update_time` 快照（`Some` 用 `eq`、`None` 用 `is_null`）条件认领草稿行（同步刷新 `update_time/update_by`），`rows_affected != 1` 返回 409，防并发草稿双发布。
  3. 其它（历史已发布版等）：400 `def_not_latest`，不再撞唯一索引返 500。
- 新版本插入 `version = m.version + 1`、`is_latest='1'`、`status='1'` 与审计保持同事务提交/回滚。

### F2 后端删除并发保护（`src/service/flow_definition_service.rs::remove`）

- 逐条软删 UPDATE 增加 `DelFlag.eq("0")` 过滤，并校验 `removed.rows_affected == 1`；不足返回 404 `error.flow.def_not_found`，事务未提交即整体回滚（含前面已改名/已写审计行）。

### F3 前端发布入口与版本对比租户隔离（`src/views/flow/designer/index.vue`）

- 新增 `isPublishable(row)`：`isLatest === '1'` 可发布；`status === '0'` 草稿且同 `tenantId + flowCode` 无其它 latest 时可发布；其余不可发布。
- 发布按钮改为 `v-if="isPublishable(row as FlowDefinition)"`。
- `openDiff` 的 `sameCode` 过滤同步增加 `tenantId` 相等，避免平台多租户同编码错配版本基准。

### F4 守卫与回归测试

- 后端形状锁 `publish_and_remove_guard_stale_and_concurrent_writes`：钉住 latest/草稿/旧版本三分支、`def_not_latest` 400、`update_time` 快照 CAS、`rows_affected` 校验与 `def_conflict`；钉住删除 `removed.rows_affected != 1` 与 404。
- 后端真迁移库回归 `publish_rejects_history_revision_and_keeps_latest`：add 草稿 v1（isLatest=0）→ publish 得 v2 → 再用 v1 发布必须 400 且不插入新行 → 用 v2 继续发布得 v3 且 v3 为 latest、v2/v1 为 0；最终 3 行状态逐项断言。
- 前端静态守卫扩展 `isLatestContract.guard.test.ts`：断言按钮走 `isPublishable`、草稿 `status !== '0'` 拦截、同租户同编码 latest 判定与 `openDiff` 的 `tenantId` 过滤均存在。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::flow_definition_service::tests::` | 3 passed、0 failed（3.42s） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY2_EXIT=0，零 warning（复跑 49.10s） |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用前几批边界 |
| 前端 `npx vitest run src/views/flow/designer` | 4 Test Files / 16 Tests passed |
| 前端 `npx eslint`（两个改动文件，`--max-warnings=0`） | ESLINT_EXIT=0（pre-commit lint-staged 再次 eslint --fix 通过） |
| 前端 `npx vue-tsc --noEmit` | TSC_EXIT=0 |
| 前端钩子后复跑 `isLatestContract.guard.test.ts` | 3 passed（3.78s） |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 流程定义写入口 | `is_latest: Set` / `flow_definition_service` 全部 `update` | 仅 add/publish/edit/remove 四处写；edit 已有 update_time CAS（既有形状锁），本批补 publish/remove |
| 唯一索引冲突错误语义 | `def_published_immutable` / `def_code_duplicate` / `def_not_found` 同族 | 新增 `def_not_latest` 补齐双语；publish 不再以唯一索引 500 作为并发/历史版本兜底 |
| 前端同编码版本比较 | `flowCode === row.flowCode` | `index.vue` 两处（发布判定、openDiff）全部加 `tenantId`；`graphDirtySave.test.ts` 的版本对比夹具只做单租户 diff，不受影响 |
| 发布/删除行级条件 | `update_many()` 无行数校验的流程定义写入 | publish 两分支、remove 均加条件与 `rows_affected` 校验；add 走 insert 唯一索引兜底未改 |
| 其它 service 同类字段 | 搜索 `is_latest ==` / `IsLatest.eq` | 仅 `flow_definition_service` 与集成夹具使用，无第二套流程状态机 |

## 6. 已知边界

- 后端在事务内用 `update_time` 快照认领草稿会改写草稿行的 `update_time/update_by`；该行随后成为历史草稿（is_latest=0），与既有 edit CAS 语义兼容。
- `add` 的编码查重仍是预检 + 数据库唯一索引兜底，极端并发新增同编码可能返回 500；与流程发布主链路分离，留待后续批次需要时引入独立写闸。
- 完整集成套件按每十轮全量约定及本机 Redis 边界未跑；本轮运行流程定义模块测试、格式、clippy 与前端设计器测试/类型/ESLint。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `90ce61dc74cc0125d980e2bcae3d390b56f9e8ff`、后端 `bdacc892021bc1786a91d14b4b8e5304a2e60a91`、前端 `51ae706812a4e12161273b0b56ef3d49c54e6550`。
- 后端提交 `edca603fd4b115cb481a9f3b9f73b95afd7cf2e5` `fix(backend,b564): guard flow publish revisions and concurrent claims`（3 文件 +202/−15）。
- 前端提交 `9ca10d5486c5573dc01e9172dd3295533e435b3e` `fix(frontend,b564): expose publish for draft flow and scope diff by tenant`（pre-commit lint-staged 产生备份 `d1e21649792dd8bb49b989568ebf861e20122e7e`，与最终提交仅差 2 处 prettier 换行/引号格式，无语义差异）。
- 悬挂处置：`d1e21649` 以旧归档 tip `f3a5fc3b33eb4aeae4b7de2ff7d6e4e71068f233` 与本枚为父生成归档包装 `fc915466dfd2740d349f02ab8aa7425eb5509012`（tree=HEAD^{tree}），`refs/archive/lint-staged-backups` 前移；`dispositions` 写入逐枚树哈希/差异证据，`dangling_audit.py --update-baseline` 通过，`archived` 373 → **374** 枚；复判不可达提交维持 43 枚（根 11 / 后端 6 / 前端 26），EXIT=0。
- graphify 已执行 `graphify update . *> _b564_graphify.log`（EXIT=0）：增量重提取 17/2764 个扫描文件，重建 46011 nodes / 95783 edges / 1752 communities（b563 为 45989 / 95762 / 1689）；保留 395 saved labels、227 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 根仓文档、子模块指针与悬挂基线提交：`099372887d8e564acf2108d2fc7acdd64c07cba9` `docs(b564): record flow publish guard fixes and archive lint-staged backup`（本台账、`CHANGELOG.md`、悬挂基线、`stepby-axum`、`stepby-vue`；5 文件 +121/−4）。

### 收尾记录

- 根仓首提交 `099372887d8e564acf2108d2fc7acdd64c07cba9` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b564_docgate2.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 159.9s、`dupdoc` 1.0s、`docdeltasynth` 5.9s、`docdelta` 0.4s、`metricsdoc` 0.6s、`docnumsynth` 1.3s、`docnum` 0.2s，共 169s）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（其中 5 项单参数守卫首次因 PowerShell 单元素数组切片重复传脚本路径误报 usage，修正调用后复跑全部 EXIT=0）。
- 后端 `cargo clippy --all-targets -- -D warnings` 在测试断言扩展后复跑第三次：`CLIPPY3_EXIT=0`，36.91s 零 warning（`_b564_clippy3.log`）。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `edca603fd4b115cb481a9f3b9f73b95afd7cf2e5` / `9ca10d5486c5573dc01e9172dd3295533e435b3e`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 374 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/service/flow_definition_service.rs`
- 修改：`stepby-vue/src/views/flow/designer/index.vue`
- 修改：`stepby-vue/src/views/flow/designer/isLatestContract.guard.test.ts`
- 修改：`docs/optimization/dangling-audit-baseline.json`
- 新增：`docs/optimization/quality-batch-564-2026-12-17.md`
- 修改：`CHANGELOG.md`