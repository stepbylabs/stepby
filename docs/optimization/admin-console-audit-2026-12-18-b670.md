# Stepby 后台管理全链路核查优化方案（2026-12-24 b670）

## 1. 现状取证、方案比较与落地

### 1.1 起点：P1-3 下一十轮全量回归暴露 5 处真实失败（后端 3、前端 1、集成 1）

推荐顺序中 P1-1（b668）、P1-2（b669）、P2-4（b659/b667）、P2-5（b660/b665）均已收口，本轮进入 **P1-3 下一十轮全量回归**：后端全量 `cargo test --lib --offline`、独立集成目标（`tests/*.rs` 3 个）、前端全量 vitest + lint/typecheck/build。全量首轮并非绿，逐条取证修复如下：

1. **后端 libtest 首跑 3689 passed / 2 failed / 1 ignored（1665.84s，RC=101）**
   - `handler::api_contract_guard::api_contract_mod::export_query_services_honour_sort_whitelist` 报 `src/service/sys_msg_service.rs::export_send_logs`。根因：b666 新增的 `export_send_logs` 把排序与租户过滤委托给同文件 `query_send_logs`（helper 内有 `PageDomain::from` + `resolve_column`），而守卫只检查导出函数体自身两行标记，把合法“委托同源 helper”误判为缺陷。
   - `middleware::permission::tests::non_get_routes_must_not_use_read_only_perms` 报 `[("POST", "/system/msg/log/export", "system:msg:log:list")]`。根因：b666 新增消息发送记录导出端点走只读 `:list` 权限（与列表同 DTO/过滤/租户口径、无写副作用），但 `NON_GET_READ_PERM_ALLOW` 例外表未登记该只读导出端点。
2. **后端终验首跑 3690 passed / 1 failed / 1 ignored（539.33s）**
   - `shared_store::local_store::tests::b586_concurrent_set_add_and_set_rem_keep_all_members` 报 `set_rem 不续期，expire_at 必须保持不变 left Some(1798104703) right Some(1798104702)`。根因：测试在 4 个并发 `set_add`（语义刷新 TTL）尚未 await 完成时抓 `exp_before = kv_expire_at`，快照后完成的 add 合法把 expire_at 顺延 1 秒，被误判成 `set_rem` 续期；属测试竞态，不是产品逻辑。
3. **前端全量 vitest 首跑 4241 passed / 1 failed / 4242**
   - `src/components/HeaderSearch/index.test.ts` 的 `b617：close 取消未触发防抖，关闭后在飞旧响应不得回填 options`：断言 `listUser` 不得被调用但实际调用 1 次（`{pageNum:1,pageSize:5,userName:"/system"}`）。根因：该测试文件只 mount 不 unmount 包装器，前一条用例在真实定时器下 `querySearch('/system')` 排入 250ms 数据搜索定时器，`afterEach` 的 `vi.clearAllTimers()` 管不到真实定时器，旧实例回调跨用例打进后续 `listUser` mock；组件 `onBeforeUnmount` 已有 `cancelPendingDataSearch`，缺陷在测试隔离。
4. **独立集成目标 `openapi_export_pagination` 2 passed / 1 failed**
   - `post_export_operations_document_form_body_instead_of_query_filters` 在 `tests/openapi_export_pagination.rs:101` 报 `/tool/recording/{recordingId}/export 未声明请求体：运行时用 LenientForm 读表单体，Swagger 无法调用`。根因：该端点实际签名是 `Query(query): Query<ExportQuery>`，注解只声明 `format` query 参数，前端 `src/api/tool/recording.ts` 固定以 `?format=...` 调用；它不是 `LenientForm` 列表导出，判据把“全部 POST `/export`”一律当成表单导出，属判据把非表单脚本导出误纳。
   - 其余两个集成目标 `otlp_export_integration`（1 passed）与 `otlp_protobuf_exemplar_integration`（1 passed）直接通过。

### 1.2 方案比较与采用

| 议题 | 方案比较 | 采用与理由 |
| --- | --- | --- |
| 导出排序守卫误判 helper 委托 | A 把 `export_send_logs` 复制一份 `PageDomain::from + resolve_column` 迎合守卫（同源逻辑双份，易漂移）；B 守卫识别同文件 `self.<helper>(`/`Self::<helper>(` 委托给已含两标记的 helper，并补合成正反测试；C 放宽断言删掉守卫 | **采用 B**：守行为不变式“导出最终经过排序白名单”，不钉“必须把两行代码复制进每个导出函数”；反面仍锁委托无排序 helper 与 `other.helper(` 不算。 |
| `POST /system/msg/log/export` 只读权限例外 | A 把路由改成写权限（前端按钮/角色/套餐全要跟改，且导出确为只读语义）；B 在 `NON_GET_READ_PERM_ALLOW` 登记并写自足理由，合成夹具同步；C 删除断言 | **采用 B**：与既有 4 个只读导出、`async-task/submit` 例外同表；测试采集面自证“非 GET + 读权限必须恰好等于例外表”，多一条/少一条都红。 |
| 脚本导出被当成 LenientForm 导出 | A 给 handler 虚构表单 `requestBody`（运行时读 Query，Swagger 调用反坏）；B 把 handler 改 `LenientForm`（前端与已发布契约全破）；C 判据登记 `QUERY_DRIVEN_EXPORTS` 例外并断言该路径确实声明 `format` query、无分页字段、例外表无腐化条目 | **采用 C**：运行时、前端、OpenAPI 三处一致才是真契约；例外表带理由且双向对账（条目必须命中 POST 路径，否则红）。 |
| `b586` 并发 TTL 断言竞态 | A 放宽差值断言（会放过 `set_rem` 真续期）；B 先 await 4 个并发 `set_add` 落定再抓 `exp_before`，并发 `set_rem` 独立验证，并发 add/rem 线性化仍由第 3 步覆盖；C 删除该测试 | **采用 B**：set_add 的语义就是刷新 TTL，“add 在飞时抓基线”本身不成立；断言方向不变（set_rem 不得续期）。 |
| HeaderSearch 跨用例真实定时器泄漏 | A 给每个用例改假定时器（会改动真实定时器行为，且组件已有 `onBeforeUnmount` 清理）；B 记录所有 `mount` 包装器，`afterEach` 最前逐个 `unmount()` 触发 `onBeforeUnmount → cancelPendingDataSearch`，再清假定时器/恢复真实定时器；C 提高防抖或删测试 | **采用 B**：修测试隔离，不弱化 b617 行为断言，不动产品逻辑。 |

### 1.3 实际落地清单

- `stepby-axum/src/handler/api_contract_guard.rs`：新增 `fn_signature_name`；`export_query_services_without_sort` 先收集同文件含 `PageDomain::from(` + `resolve_column` 的 helper 名，导出函数直接命中或去空白后命中 `self.<helper>(`/`Self::<helper>(` 均合规；新增三组合成断言（委托合规 helper 通过、委托无排序 helper 仍红、`other.helper(` 不算），实测 rustfmt 折行 `self\n .query_send_logs(` 也被识别。
- `stepby-axum/src/middleware/permission.rs`：`NON_GET_READ_PERM_ALLOW` 增 `("POST", "/system/msg/log/export")` 并写明只读导出理由；注释 6→7 条；合成夹具增加该导出例外。
- `stepby-axum/src/shared_store/local_store.rs`：`b586_concurrent_set_add_and_set_rem_keep_all_members` 拆分 `add_handles`/`rem_handles`，先 await 并发 add 再抓 `exp_before`，再并发 rem 校验 TTL 不变。
- `stepby-axum/tests/openapi_export_pagination.rs`：新增 `QUERY_DRIVEN_EXPORTS` 常量（脚本导出只读 `format` query），循环内对其断言 `format` 存在、无分页字段，表单 POST 导出计数仍须 ≥14，且例外条目必须全部命中（防腐化）。
- `stepby-vue/src/components/HeaderSearch/index.test.ts`：新增 `mountedWrappers`，`factory()` 记录包装器，`afterEach` 最前循环 `unmount()` 触发组件清理，再 `vi.clearAllTimers()`/`vi.useRealTimers()`。

## 2. 同类横向检索（四维）

- **同判据 1（导出排序白名单）**：全仓 `export_query_services_without_sort`/`fn_signature_name` 只在 `api_contract_guard.rs` 一份；测试自动扫描全部 `export_*` QueryDto 服务（`sys_alert_service::export_rules` 等），真树 `export_query_services_honour_sort_whitelist` 通过。`export_send_logs` 的 helper 委托是唯一同类命中点，已由守卫通用识别；无第二份排序白名单解析实现。
- **同入口 2（非 GET 只读权限）**：`NON_GET_READ_PERM_ALLOW` 只在 `middleware/permission.rs` 一份（7 条）；`non_get_routes_must_not_use_read_only_perms` 按真实 `PERM_ROUTE_TABLE` 全量枚举非 GET + 读后缀端点，要求集合恰好等于例外表。`POST /system/msg/log/export` 为 b666 新增唯一漏登项，其余 6 条（4 个只读导出 + `http-debug/execute` + `async-task/submit`）均已有理由；无其它位置复制路由权限判断。
- **同入口/同契约 3（POST `/export` 的 OpenAPI 请求体）**：全量枚举 handler 的 `path = ".*export"` 注解 18 个，其中 `/system/backup/self-export` 以 `-export` 结尾不在 `/export` 判据内；其余 17 个以 `/export` 结尾的 POST 中 16 个为表单导出（计数阈值仍 ≥14 全部命中），唯一 query 驱动脚本导出为 `/tool/recording/{recordingId}/export`，前端 `src/api/tool/recording.ts` 逐行确认传 `?format=${format}`；无第二个用 Query 的 POST `/export`。`export_paths_do_not_advertise_pagination` 同时仍守全部 17 个导出操作不暴露分页参数。
- **共享工具全部调用方 4（前端测试真实定时器隔离）**：全仓检索 `.test.ts` 中含 `vi.clearAllTimers`/`vi.useRealTimers` 的文件 28 个，筛出“mount 但无 unmount/autoUnmount”的仅剩 `CommandPalette/index.test.ts` 1 个；核查其防抖用例全部 `vi.useFakeTimers()` + `afterEach vi.useRealTimers()`，无真实定时器跨用例泄漏，判定不同缺陷无需改动。`HeaderSearch` 修后全量 470 文件/4242 用例通过，无第二处泄漏。
- **同判据 5（TTL 快照断言）**：`local_store.rs` 中 `kv_expire_at` 仅 4 处调用：定义 1 处、顺序覆盖用例 2 处（行 2360/2362，无并发在飞写）、并发用例 1 处（行 2448 已改为等待 add 落定后取快照）；无其它同类竞态快照。

## 3. 本地可复现验证

- **后端定向**：`export_query_services_honour_sort_whitelist` 1 passed（`_logs/b670_target_export_sort3.log`）；`non_get_routes_must_not_use_read_only_perms` 1 passed（`_logs/b670_target_non_get_perm.log`）；`b586_concurrent_set_add_and_set_rem_keep_all_members` 1 passed（`_logs/b670_target_set_rem.log`）。
- **后端全量**：清空 `$env:REDIS_PASSWORD`/`$env:REDIS_URL`，临时无密码 Redis 容器 `stepby-test-redis-b670`，`cargo test --lib --offline` 终验 **3691 passed / 0 failed / 1 ignored（543.98s，RC=0）**（`_logs/b670_full_backend_final.log/.exit`）；`libtest_diff.py` 对账 b665 3683 → b670 3691 **+8 / 消失 0**（`_logs/b670_libtest_diff.log`）。首跑/次跑失败证据保留在 `_logs/b670_full_backend.log`（3689/2 failed）、`_logs/b670_full_backend_second.log`（3690/1 failed）。
- **集成目标**：`otlp_export_integration` **1 passed**、`otlp_protobuf_exemplar_integration` **1 passed**（`_logs/b670_it_otlp_*`）；`openapi_export_pagination` 修复后复跑 **3 passed / 0 failed**（`_logs/b670_it_openapi_export_pagination_rerun.log`）。
- **前端全量**：先修测试后定向 `HeaderSearch` **36 tests passed**（`_logs/b670_target_headersearch.log`）；`node node_modules/vitest/vitest.mjs run` 终验 **470 Test Files passed（470）/ 4242 Tests passed（4242）**（226.08s，RC=0，`_logs/b670_full_frontend.log/.exit`）；`npm run lint`、`npm run typecheck`、`npm run build:prod` 全部 EXIT=0（`_logs/b670_fe_lint.log`/`b670_fe_typecheck.log`/`b670_fe_build.log`，`_logs/b670_fe_checks.exit` = `CODES=lint=0 typecheck=0 build=0`）；修改文件 `prettier --check` EXIT=0；后端 `cargo fmt --all -- --check` EXIT=0。
- **静态/门禁**：静态矩阵 39 节全部 EXIT=0（`_logs/b670_static_audits.log`：OpenAPI 488/488/488/412、metrics 54 族/未说明 0、link 69/495/407/135 L1/L2=0、db_state 71 表 CRIT 0/WARN 1/INFO 5、ts_export 89/89/89/89 逐字一致、probe_path/py_console 通过）；11 项手工守卫（`_logs/b670_manual_guards.log`，文档写入后复跑全部 EXIT=0）；文档门禁 `python scripts/run-gates.py --only doc --log _logs/b670_gates_doc.log`（文档写入后复跑见 §4）；悬挂审计 `python scripts/dangling_audit.py` EXIT=0（`_logs/b670_dangling_pre.log`：合计 20 枚无新增，archived 433 枚逐枚核对）。

## 4. 文档、Graphify、悬挂审计与三仓提交

- 文档：新增本报告；主台账 `docs/optimization/admin-console-audit-2026-12-18.md` 追加 §79；`stepby-axum/docs/testing-guide.md` 追加 b670 附录（全量回归口径、5 处失败与修复、临时 Redis 清理约束）；`CHANGELOG.md` 追加 b670 条目。
- 收尾：文档写入后复跑文档门禁 **PASS 7 / FAIL 0 / UNRUN 0（119s，docdelta PASS，`_logs/b670_gates_doc.log`）**；11 项手工守卫全部 EXIT=0（`_logs/b670_manual_guards.log`，含行尾归一后复跑）；静态矩阵 39 节全部 EXIT=0（`_logs/b670_static_audits.log`）；Graphify update EXIT=0（`_logs/b670_graphify.log`：51641 nodes / 108498 edges / 1837 communities，graph.html aggregated 1837 community nodes / 7658 cross-community edges）；悬挂审计 EXIT=0（`_logs/b670_dangling_pre.log`：合计 20 枚无新增，archived 433 枚逐枚核对）；三仓提交：stepby-axum `1759b0944c419b81e20cf4c4b0dac32bbd52b494`、stepby-vue `1f27969d54f6fbbec408e2ef606006fe21c3a29b`、root 主提交 `a55178c2c795f5d91718fc132bf526b6f4f9f74a` + 收尾哈希记录补提交（三仓 clean / stash 0 / gitlink 与子仓 HEAD 一致，核验 `_logs/b670_git_verify.log`）；临时 Redis 容器 `stepby-test-redis-b670` 已移除，生产容器与主库零触碰。

## 5. 未验证边界

- P1-2 发布级 CI 的 GitHub 远端实际触发仍为未验证边界（根仓 `git remote -v` 为空）；本轮的 `cargo test --lib`、独立集成目标、vitest 与静态门禁均在本机真实执行，不冒充远端跑绿。
- 真实 PostgreSQL 17 / MySQL 8.0 与 GitHub hosted runner 未在本机重复执行；临时 Redis 仅用于 `--lib` 所需的本地共享态（无密码），未接生产 Redis。
- 主库与 8080 零写入；不触碰 `stepby-backend`/`stepby-frontend`/`stepby-postgres-prod`/`stepby-redis-prod` 生产容器；不改写任何历史证据日志。