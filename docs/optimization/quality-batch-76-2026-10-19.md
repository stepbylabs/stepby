# 批七十六台账：悬挂端点定性清零 + 三条断头链路接实（2026-10-19）

> 口径延续批七十四/七十五：**"文档写了但跑不出来的东西"一律按"没写"处理**；每条判据必须能被证伪，
> 每个"PASS"必须说清这一轮真的读了哪些输入、跑了多少条。本轮的主线不是新增功能，而是把
> `link-audit` 的 L4（后端有端点、前端无调用方）从"信息级噪声"变成"逐条有定性的清单"——
> 过程中照出三个真实的产品链路断头和两个后端行为缺陷，全部按真实实现闭环（无占位、无豁免、无 mock）。

## 1. L4 逐条定性：37 条 → 34 条，其中 3 条是真缺陷

`scripts/verify/link-audit.mjs` 的 L4 只报"前端源码里没有这个 (方法, 路径)"，不区分两种完全不同的事实。
本轮把 37 条全部取证分类，结论写入 `docs/optimization/link-audit-2026-10-03-1-tables.md` §六：

| 分类 | 条数 | 处置 |
|---|---|---|
| 产品链路断头（能力存在、入口缺失） | 3 | 本轮全部接实（见 §2），并从 `router/mod.rs` 清单 ③ 出清单 |
| 协议/静态面（调用方不是本 SPA） | 26 | 维持现状：OIDC/SCIM/swagger/openapi/`/uploads/*`，前端里出现这些调用才是错的 |
| 编排预留（真无 UI 需求） | 3 | 维持 ③：`/system/msg/send`、`/system/msg/log/retryPending/{batch}`、`/system/uploadConfig/switchBackend`，每条在注册处复核并补写理由 |
| 扫描器看不见真实调用方（工具面局限） | 3 | 保留在 L4 输出并逐条给出行号证据（`plugins/download.ts:68`、`Editor/index.vue:46` + `FileUpload/ImageUpload :action`、`views/system/flow/index.vue:462` 的 `download(...)`）；**不加白名单**，要摘出去只能给 `extractRequests` 增加通用形态识别并同步 `--selftest` |

> 定性纪律：真实调用方已存在的那 3 条，此前一直被我误当成"无入口"。若不回源码取证就会照着工具输出
> 去"补 UI"，做出重复入口；反过来，工具判"无调用方"也不能直接当"无人使用"来删端点。两头都要实测。

## 2. 三条断头链路的真实闭环（含各自照出的缺陷）

### 2.1 审批「减签」有引擎、有授权开关，却没有按钮

- **取证**：`sys_flow_service.rs:314` `FULL_ACTIONS = ["delegate","countersign_add","countersign_del"]`，
  流程设计器（`api/flow.ts:205` `FlowNodeAction`）可给节点勾选 `countersign_del`；但
  `api/flow.ts` 只有 `countersignAddFlowTask`，`views/system/flow/index.vue` 只有加签按钮
  ⇒ 管理员能授权、审批人无法行使。
- **落点**：`countersignDelFlowTask` → `POST /system/flow/task/${taskId}/countersign-del`；
  「减签」按钮挂在**会签族**节点行（`v-if="row.taskType !== 'single'"`——单审行减签必撞后端
  `countersign_del_last_assignee` 防线，出现该入口本身就是坏产品形态）。
- **顺带照出的两个契约漂移**（同源修掉）：
  1. 时间线用 `t('flow.action.' + log.action)` **动态拼键**渲染，而 `flow.action` 缺
     `countersign_add` / `countersign_del` / `delegate` 三个词条 ⇒ 此前长期把裸键文本渲染给用户
     （`i18n-keys.test.ts` 只匹配字面量键，结构上抓不到这一类）；已补双语 3 条。
  2. `SysFlowTask.taskType` 类型只写了 `'single' | 'countersign'`，而
     `NodeSpec::task_type()` 有四值（`or_sign` / `weighted` 也在写）；`FlowDemoDoc.flowMode` /
     `FlowSubmitForm.flowMode` 同样停在两值，而提交表单已提供四模式单选 ⇒ 类型面已把 or_sign/weighted
     渲染成"单审"。三处类型统一到四值，标签取值收敛为单一 `flowTypeLabel()`。

### 2.2 数据集编辑框永远取不到 SQL 明文

- **取证**：`report_dataset_service.rs:77` `DatasetVo` **不含**任何 SQL 字段（明文只由
  `POST /report/dataset/{datasetId}/sql` 经 `report:dataset:edit` 取得），而
  `views/report/dataset/index.vue` 的 `openEdit` 写的是 `sqlTemplate: d?.sqlTemplate ?? ''`
  ⇒ 恒为空串：改个名称/备注也被迫重敲整段 SQL，否则被 `handleSave` 的必填校验拦死。
- **落点**：新增 `getDatasetSql()`，`openEdit` 打开后回填明文；取不到时显式提示
  `rp.sqlLoadFailed`（不静默留空——留空会让用户以为是数据丢了）。该端点此前已被 e2e 功能 94
  在 API 层断言过，所以这不是"死端点"，而是**UI 层断链**。

### 2.3 「标记待重试」缺入口，且旧实现有两个真实缺陷

- **取证**：`sys_msg_service.rs:1504` 的文档注释本来写着"（前端「触发重试」按钮）"，但前端零调用；
  而 `repository/sys_msg_send_log.rs` 的旧实现是 `update_many().col_expr(Status,"2").filter(LogId.is_in(ids))`，
  **不带任何状态条件**。状态域为 `0=成功 1=失败(耗尽) 2=待重试`（`entity/sys_msg_send_log.rs:3`）。
- **缺陷 A（重复投递）**：批量勾选必然混入成功行，无条件置 `2` 后调度器
  （`scheduler/mod.rs:558` 每轮 `retry_pending`）会对**已送达的收件人再发一遍**真实短信/邮件。
  ⇒ 现加 `.filter(Column::Status.eq("1"))`，只交回失败终态；返回的 `rows_affected` 因此就是
  "真正交回队列的条数"，前端如实提示该数而非选中数。
- **缺陷 B（死信变死循环）**：失败终态行必然 `retry_count >= max`，而 `find_pending_retry` 只取
  `retry_count < max` 的行 ⇒ 只改 status 会让该行永远停在"待重试"（既不发送、也不再判定失败）。
  ⇒ 交回时同步 `retry_count = 0`。
- **落点**：`markPendingSendLog()` + 发送记录页多选工具条「标记待重试」
  （`v-hasPermi="['system:msg:log:retry']"` 与单条重试同权限键，`:disabled="multiple"`）。
  `retryPending/{batch}` 维持"无 UI"并写明理由：调度器每轮已执行同一 service 函数，UI 也没有
  "批次"概念可选，做成按钮只是与自动链路重复。

## 3. 门禁自己坏了的那几处（本轮一并修）

| # | 问题 | 根因与修复 | 证伪方式 |
|---|---|---|---|
| G-1 | `cargo test --lib` 挂死 15 分钟 | 我把本轮改造的 mock 网关从"accept 一次"改成"accept 两次"，而原测试在**第一次投递后就 `join()`** 取响应体 ⇒ 第二次连接发生在 join 之后，主线程与网关线程互等。改为 `Arc<Mutex<String>>` 共享缓冲（先入账再应答），去掉 `join()` | 复跑同两个用例 11.6s 通过；新增断言"send 与 retry 各产生一次真实网关请求"，把"第二次投递确实发生"钉成前提而非猜测 |
| G-2 | `seed_diff.py` 单参数调用恒得"零漂移" | 单参数时 live 缺省成 `data/stepby.db`，我把同一个库同时当种子与运行库比——**自比自必然零差异**，是典型假绿。现同文件硬拒绝（退出码 2）并打印建纯种子库的步骤；文档同时补上漏写的一步：sqlx 的 SQLite 连接默认不建文件，须先 `touch data/seed-check.db`，否则报 code 14 退出 | 同文件调用实测 `EXIT=2`；两文件真实比对实测 `漂移 0 / 豁免 85 / PENDING 0 / 运行库独有 189679 行`（公共表 66 张） |
| G-3 | `preflight-check.sh` 注释里举了一个不存在的示例脚本路径当"原实现"说明 | 那条假路径被 `recovery_gap.py` 记为"未定性悬挂 1"，`--strict-docs` 因此持续报红。改写为不含假路径的事实描述（台账本身也不复述该假路径，免得下一轮又被扫出来） | `recovery_gap --gate --strict-docs` 由 EXIT=1 → **EXIT=0**（32 条文档级悬挂全部已定性） |
| G-4 | `cargo fmt --check` 7 处漂移（其中 5 处非本轮引入） | `config/settings.rs`、`handler/file_handler.rs`、`handler/ip_location_handler.rs`（2 处）、`initialize/menu.rs` 早在恢复树里就与 rustfmt 1.10.0-stable 不一致；`cargo fmt` 归零 | `cargo fmt --check` EXIT=0，全仓 0 Diff |
| G-5 | clippy `-D warnings` 两处红（本轮引入） | `doc_lazy_continuation`（列表项后未空行）与 `useless_format`（对无占位符的字符串用 `format!`）——都是我自己新写的代码 | 修后 `cargo clippy --all-targets -- -D warnings` **EXIT=0** |

## 4. 敏感写端点反向审计：40 条缺口清零（AGENTS C.10 的"该登记的都登记了吗"）

批七十四把 `sensitive_route_audit.py` 入库并接进 `ci.yml` 的 `doc-gates`，同时明确
"40 条**不登记成豁免**，逐条登记档位"，并把这一项列为"遗留到下一轮"。本轮执行完毕：

- 实测起点：已注册路由 378 条 / 命中敏感面 58 条 / 已登记档位 19 条 ⇒ **缺口 40 条（EXIT=1）**。
- 落点：`initialize/rate_limit.rs::SENSITIVE_LIMIT_TIERS` 新增 **37 条**（限流只按 `MatchedPath`
  模板匹配、不含方法，故同一模板的 POST/PUT 共用一条档位，40 条缺口对应 37 个模板）。
  分档按"打得断爆破、又打不断业务"逐条给理由，三类口径：
  审计销毁面（各 `*/clean`、整租户外带）最严 `3 / 0.02`；出站探测与凭据/域名切换类 `5 / 0.05`；
  批量删除 `10 / 0.2`；批量提权/摘权 `10 / 0.1`；治理表单写 `20~30 / 0.3~0.5`；
  菜单拖拽排序 `60 / 1.0`（一次整理常产生几十次逐条保存，此处过严会 429 打断且顺序半应用）。
  全部严格紧于全局 `100 / 10.0`，形状锁（模板必须逐字存在于 router、必须紧于全局、禁止旧 `:id` 写法）
  由 `cargo test` 常驻校验。
- 播种生效取证：重启后端日志 `已为 37 个敏感操作插入独立限流档位`，运行库 `sys_rate_limit` 由
  25 行 → **62 行**；`db_state_audit` 在重启前如实报 `CRIT 1（敏感档位未落库）`、重启后 `CRIT 0`
  ——说明这一条数据卫生判据是真的在管播种结果，不是装饰。
- 实测终点：`sensitive_route_audit.py` **EXIT=0**，`已登记档位 56 / 缺口 0`。

## 5. 本轮门禁矩阵实测（逐项写明读什么、跑多少）

| 门禁 | 命令 | 实测结果 |
|---|---|---|
| 后端全量单测 + 集成 | `cargo test --lib -j 4` | **1532 passed / 0 failed**，156.64s（较上轮 +2：本轮新增 1 个 markPending 闭环用例，并把 lifecycle 用例改写为可证伪对照）；后半程复跑 **1537 passed / 0 failed**，173.09s（+5：`flow_action_dict` 2 + `migration_registry` 3；`cargo test --lib -- --list` 交叉核对同为 1537，其中 `integration_tests::` 292 项） |
| clippy 零告警 | `cargo clippy --all-targets -j 4 -- -D warnings` | EXIT=0 |
| 治理包 | `cargo test -p governance -j 4` | 16 passed / 0 failed |
| 文档生成 | `cargo doc --no-deps -j 4` | EXIT=0，无 intra-doc link 报错 |
| 格式 | `cargo fmt --check` | EXIT=0（先 `cargo fmt` 归零 7 处漂移） |
| 前端类型 | `vue-tsc --noEmit` | EXIT=0（先暴露本轮 2 处隐式 any 并修掉） |
| 前端全量单测 | `vitest run` | **98 文件 / 1235 项全通过**（上轮 95/1212；本轮 +3 套件 +23 例）；后半程复跑 **99 文件 / 1244 项全通过**（+`bundleAnalyze.link.test.ts` 8 例、+`frontendErrorReporter` keepalive 1 例） |
| 前端 lint | `eslint .` | EXIT=0，0 error 0 warning |
| 全链路双向对账 | `node scripts/verify/link-audit.mjs --gate`（+ `--selftest`） | **PASS**：`tables=65 / routes=426 / apis=344 / pages=133`，L0/L1/L2 = 0，L4 = 34；自检 58 类判据 OK。基线由 341→344（三只新 api 函数），原因写入 §六 |
| 敏感路由反向审计 | `python scripts/sensitive_route_audit.py` | EXIT=0：58 敏感面 / 56 档 / 缺口 0 |
| 运行库数据卫生 | `python scripts/db_state_audit.py data/stepby.db`（+ `--selftest`） | CRIT 0 / WARN 0 / INFO 3（表 66）；`--selftest` SYNTH_OK |
| 视图可达性 | `python scripts/view_reachability_scan.py`（+ `--selftest`） | 144/144 可达、孤儿 0、断链 component 0；SYNTH_OK |
| SQL 方言分叉 | `python scripts/dialect_audit.py --gate`（+ `--selftest`） | 584 个 .rs、263 条已分叉 token、0 FINDING；自检 16 类样本 OK |
| 种子 vs 运行库 | `python scripts/seed_diff.py data/seed-check.db data/stepby.db` | PASS：漂移 0 / 豁免 85 / PENDING 0（同文件调用现硬退出 2） |
| 租户索引/链路 | `node scripts/tenant-audit.mjs --gate --full` | PASS：扫 583 文件、候选 8 条（R6=1 / R8=7），基线键 0→0 |
| e2e 断言质量 | `python scripts/e2e_assertion_scan.py --strict`（+ `--selftest`） | 合计 **0 处**（本轮把新增用例里的 `.catch(() => true)` 改为 fail-closed try/catch）；自检 SYNTH_OK |
| 恢复完整度 | `python scripts/recovery_gap.py --gate --strict-docs` | EXIT=0：基线缺失 0 / 代码级悬挂 0 / 文档级悬挂 32（未定性 0） |
| 配置结构 | `python scripts/config_structure_audit.py` | 0 FINDING |
| Rust 卫生 / if-let-Ok | `rust_hygiene_scan.py` / `iflet_ok_scan.py` | 0 / 0 |
| helm 三把 | `helm_values_audit.py` / `helm_nginx_conf_render_check.py` / `helm_render_matrix.py` | OK / `nginx -t` 通过且两仓 71 条指令逐条一致 / 10 形态全部符合预期 |
| CI 与监控配置 | actionlint 1.7.7（显式列 3 个 workflow）/ promtool v2.53.0 | 3 个 workflow 0 issue；`rules.yml` 28 条规则 SUCCESS |
| Shell 全量 | `shellcheck -S style`（11 个脚本，含本轮改动的 `preflight-check.sh`） | 0 输出（EXIT=0） |
| Markdown 表格 | `python scripts/md_table_guard.py`（本轮改动的 TESTING.md 与 link-audit 台账） | 列数一致、无单元格内字面竖线 |
| 发布预检 | `bash deploy/scripts/preflight-check.sh --env .env --strict` | **EXIT=0**：FAIL=0 / WARN=3（均为本机路径与开发密钥形态，非缺陷） |
| 生产构建链 | `powershell -File scripts/build-all.ps1 -Release -Jobs 4 -SkipFrontend` | EXIT=0，用时 1419.4s，产物 `release/stepby-axum.exe` 99.9 MB（含嵌入前端）+ `migration.exe`；产物路径解析已按 `CARGO_TARGET_DIR`/`config.toml` 实测生效 |
| e2e 定向回归 | `node main.mjs --headless --feature=75,94,113` | 功能 94 **9/9**、功能 113 全绿（新增 ①b/①c/①d），功能 75 的 C5–C13 全部 PASS；全量分段结果见 §6 |
| 后半程：静态门禁复跑 | `recovery_gap --strict-docs`、`config_structure_audit`、`md_table_guard`、`rust_hygiene_scan`、`iflet_ok_scan`、`e2e_assertion_scan --strict`、`view_reachability_scan`+`selftest`、`sensitive_route_audit`、`dialect_audit`、`db_state_audit`、`link-audit` | 全绿：悬挂 0 未定性 / 同源 0 FINDING / 表格一致 / open-qualified 0 / if-let-Ok 0 / 断言 0 处 / 视图 144-144 / 敏感档位缺口 0 / 方言 0 FINDING / CRIT 0 WARN 0（`sys_rate_limit` 62 行）/ link-audit PASS 且 L4 仍为已定性的 34 条 |
| 后半程：交付物 oracle | `promtool check rules`（v2.53.0）、`shellcheck -S warning`、`actionlint 1.7.7`、`k6 inspect`、helm 三把 | rules.yml **28 条规则 SUCCESS**；`wrk-smoke.sh`+`rollback.sh`+`preflight-check.sh` 0 输出；三个 workflow 各 0 issue；`k6-smoke.js` 场景解析通过（captcha/login 等分场景）；helm 10 形态 OK / values 0 漂移 / nginx 71 条指令一致 + `nginx -t` 通过 |
| 后半程：新迁移三库实测 | `DATABASE_URL=<三库> cargo run -q -p migration` + 运行库快照 | SQLite 快照（sqlite backup API 出的运行库副本）`待执行 1 → 0`、复跑 `0 → 0`；MySQL 8.0.46 全新库 `120 → 0 → 0` 且 `HEX(dict_label)` 复核为真 UTF-8；PG 17.10 全新库 `120 → 0 → 0`，字典 10 行中英标签齐全 |
| 后半程：新门禁 | `python scripts/ts_export_audit.py --selftest` + 本体（已接进 ci.yml backend job） | 自检 6 项合成判据 OK；本体 **声明 86 == 实出 86 == 库内 86**、无孤儿（修复前是 86 声明 / 64 实出） |
| 后半程：无障碍与信号采集 | `node a11y-full.mjs`、`node collect-warnings.mjs` | a11y 首跑 4 路由各 1 处无名输入框 → 修复后 **EXIT=0「未发现无障碍问题」**；collect-warnings 56/56 路由、11 类信号里仅 `frontendError/report` 被自动化切页打断这一类（定性见 R-7），console/pageError/i18n 泄漏/破图/404 全 0 |
| 后半程：分析档构建实测 | `npm run build:analyze`（两轮） | 恢复 `.env.analyze` 后闸门真的打开：产出 treemap 报告（含 element-plus/echarts 模块树，nodeParts 4 段）；订正 `filename` 后报告只落 `dist/stats.html`、包根无残留 |

## 6. 全量 e2e 分段（后台跑批，数字以日志为准）

| 段（`--feature`） | 总计 | 通过 | 失败 | SKIP | 日志 |
|---|---|---|---|---|---|
| 1-40 | 348 | 348 | 0 | 1 | `_b76_e2e_1-40.log` |
| 41-75 | 457 | 455 | **2** | 0 | `_b76_e2e_41-75.log` |
| 76-110 | 249 | 249 | 0 | 2 | `_b76_e2e_76-110.log` |
| 111-144 | 201 | 201 | 0 | 5 | `_b76_e2e_111-144.log` |
| 合计 | 1255 | 1253 | 2 | 8 | 段汇总 `_b76_e2e_all.log`（EXIT 0/1/0/0） |

- 那 2 条失败是**同一个根因的两行**（功能 41 的 `Perf-2` 明细 + 它的"第五批次综合验证"
  计数行），根因与收口见 §9.2；修复后定向复跑 `--feature=41,75,94,113` = **48/48**，
  功能 41 五项 `4/4`。8 条 SKIP 都是既有的"无运行时 API 可兜底"登记项（如功能 2 的
  scheduler 注册只能看启动日志），不是本轮新增的回避。
- **R-3 就此定性**：本轮新增的 37 个敏感档位**没有打断任何 e2e 用例** —— 四段日志里
  `429`/`过于频繁` 零命中；后端日志的 3 处 `429` 子串全是 `request_id` 里的十六进制片段
  （逐条回看过，如 `request_id=7f0521e4-d1f0-4293-…`），不是状态码。`sys_rate_limit`
  实测 25 → 62 行，`db_state_audit` 的"敏感档位未落库"CRIT 由 1 归 0。


## 7. 遗留与下一轮（明确立案，不写成已完成）

| # | 事项 | 现状取证 | 下一轮该做什么 |
|---|---|---|---|
| R-1 | 字典 `sys_flow_action` 缺 `countersign_add` / `countersign_del` / `delegate` 三个值 | **已收口（§9.1）**：新迁移 `m20261018_000001` + `initialize::flow` 同三行 + 实体注释订正 + 两把锁（源码穷举→真库包含→两侧种子同构），MySQL/PG/SQLite 全新库与存量库快照升级路径全部实测 | 遗留：该字典目前仍**无前端消费方**（时间线走 i18n）。要么把字典改成时间线的单一事实源（i18n 动态拼键的覆盖盲区随之消失），要么明确它是"给运维/导出用的字典"并在 `docs/` 定位；现在这样两套真值并存是本批漂移的土壤 |
| R-2 | L4 的 3 条"工具看不见真实调用方"仍是噪声 | §1 表最后一行，三条均给到行号证据 | 若要摘除，必须给 `extractRequests` 增加 `download('literal', ...)` 与 `el-upload :action` 两种**通用**形态识别并同步 `--selftest` 双向判据；不接受白名单 |
| R-3 | 本轮新增档位对 e2e 全量的影响尚未验证 | **已定性（§6）**：1255 条断言里 429 零命中，后端日志 3 处 `429` 子串全是 `request_id` 十六进制片段（逐条回看）；未把任何用例改成"容忍 429" | 若后续再加更紧的档位，仍按这条口径复跑并核对 `Retry-After`，而不是放宽用例 |
| R-4 | `auto_approve` 只有字典与 i18n 词条、无写入点 | 三条独立取证（源码穷举 / `sys_flow_service.rs:852` 显式拒绝自审 / 运行库 0 行） | **已收口（§10.1）**：新迁移摘除字典行 + 兜底种子/实体注释/前端类型/i18n/着色分支四处同源收口，锁改为双向（库侧、兜底侧、类型侧、词条侧），三次变异证伪均按预期转红 |
| R-5 | 前端产物与二进制的一致性 | **已收口（§11）**：`scripts/build-all.ps1 -Release -Jobs 4` 全链跑通（exit 0，1901.6s）；两档产物逐字核对——反代档 `dist/static/js/index-eAxfViX0.js` 含 `/prod-api` 18 处、embedded 档 `frontend-dist/static/js/index-Pk3JL6bv.js` 含 0 处，两个入口哈希不同即证明两档确是两次独立构建 | 部署目录未复制 22 GB 的 `stepby-axum/target/`（cargo 缓存跨盘后指纹失效、等于搬一堆死字节），需要二进制时在部署目录重跑同一条命令即可 |
| R-6 | `cargo ts` 根清单漏 22 个类型，而文档把它当规范命令 | 声明 86 / 实出 64（`_probe/ts_export_inventory.py` 实测），CI 跑 `cargo test` 所以看不见 | **本批已修**（补 22 个根 + 新门禁 `scripts/ts_export_audit.py` + 接进 ci.yml）。下一轮该做的是把 `RUN-RECIPE.md` 里"当前 50 个类型"那句一并校准（现值 86） |
| R-7 | `collect-warnings` 每页 2-3 条 `POST /monitor/frontendError/report` 被 `ERR_ABORTED` | 56/56 路由唯一信号，其余 11 类全 0（`_b76_collectwarn.log`）；`FLUSH_DEBOUNCE_MS=2000` 撞上自动化切页 | 定性为测试节奏产物、**不改判据也不加白名单**；真人走 SPA 路由不卸载文档，故不构成用户可见缺陷。顺带修掉的是同一条链路上真正会静默丢数据的 keepalive 上限问题（§9.5） |
| R-8 | 一次性探针脚本堆在 `tests/e2e` | 78 个 `_*.mjs` 全部未被 git 跟踪（跟踪的是 `__baselines__/*.png` 与 `_run_e2e.py`，均已保留） | 本批已移到 `C:\stepby-restore\_quarantine_e2e_scratch\`（带 MANIFEST，可逆）。下一轮该给"探针脚本"定个归宿：要么进 `tests/e2e/probes/` 并在 README 说明，要么写进 `.gitignore` 的显式规则，别再散落在主目录 |
| R-9 | 本批后半程 e2e 的浏览器引擎与前四段不同 | `npx playwright install` 下载失败（CDN 不可达）且清掉了 1.62.1 需要的 `chromium_headless_shell-1234`；改用全局 1.61.1 + 缓存里的 `chromium-1228`（Chromium 149）续跑 | 见 §9.8。**待办**：网络可达后 `npx playwright install chromium` 复原 1234，并把 `tests/e2e/node_modules/{playwright,playwright-core}__v1621_bak` 改回原名（当前 e2e 依赖这对临时目录，还原前别删） |
| R-10 | 121 条迁移的 `down()` 从未被执行过（无 CLI 入口、无测试） | `grep -rn "Migrator::down" src/ migration/ tests/` 零命中；加 `--down` 后第一次全量回滚当场抓到 §10.2 的 3 个缺陷 | **已收口**：`cargo run -p migration -- --down`（逐条走、失败带迁移名）、`test_every_migration_implements_down` 锁、CI 三库各加一趟 down。遗留：down() 里"MySQL 无 IF EXISTS"这类形态仍靠演练而非静态门禁（粗筛器在 `_probe/down_dialect_scan.py`，假阳性 5/10） |
| R-11 | PG 全量回滚后**再**前滚，第 64 条 `m20260925_000004` 中断 | 报的是 PG 二级错（`current transaction is aborted`），一级错被吞；库停 63 条。第 1 趟从零上到 121 全绿 ⇒ 问题在"某条 down() 回滚不彻底" | **已收口（批七十七）**：卡住点实测是 `m20260925_000003_tenant_phase3`；根因是索引执行器"按错误文案吞错"在 PG 事务语义下结构性失效，改为「按方言探测存在性 → 必要时 SAVEPOINT 隔离」，三库 up→down→up 全绿并进 CI。详见 `quality-batch-77-2026-10-19.md` |

## 8. 变更文件清单（供 git 阶段逐只核对，不含 logo/graphify 等排除项）

- 后端：`src/repository/sys_msg_send_log.rs`、`src/service/sys_msg_service.rs`、`src/handler/sys_msg_handler.rs`、
  `src/router/{mod,sys_msg_router,flow_router,report_dataset_router}.rs`、`src/initialize/rate_limit.rs`、
  `src/integration_tests/sys_msg.rs`、`scripts/seed_diff.py`；fmt-only：
  `src/config/settings.rs`、`src/handler/file_handler.rs`、`src/handler/ip_location_handler.rs`、`src/initialize/menu.rs`。
- 前端源码：`src/api/{flow,report}.ts`、`src/api/system/msg.ts`、`src/views/system/flow/index.vue`、
  `src/views/system/message/log/index.vue`、`src/views/report/dataset/index.vue`、
  `src/i18n/locales/{zh-CN,en-US}/system.ts`（词条）+ 20 个分类文件的头注释订正（"split_i18n.py 是一次性迁移，
  分类文件即事实源"——原注释"勿手工编辑"与新文案自相矛盾）。
- 前端测试：新增 `src/views/system/flow/countersign.link.test.ts`（10 例）、
  `src/views/report/dataset/sqlBackfill.test.ts`（4 例）、
  `src/views/system/message/log/markPending.link.test.ts`（6 例）；改写 `tests/e2e/main.mjs`
  功能 75（C5–C13）、功能 94（3b 明文回填）、功能 113（①b–①d）。
- 根仓：`scripts/link-audit-baseline.json`（341→344）、`docs/optimization/link-audit-2026-10-03-1-tables.md`（§六）、
  `TESTING.md`（99/1244、1537/292、四套新守卫 + ts-rs 覆盖门禁一行）、`deploy/scripts/preflight-check.sh`（占位符清除）、本台账。
- 后端（后半程）：`migration/src/migrations/m20261018_000001_flow_action_dict.rs`（新）、
  `migration/src/migrations/mod.rs`、`migration/src/lib.rs`（登记 + 去掉写死的"86 个"条数 + 新增第 4 步）、
  `src/initialize/flow.rs`（`action_rows` +3 行）、`src/entity/sys_flow_log.rs`（动作全集注释）、
  `src/integration_tests/flow_action_dict.rs`（新，2 例）、`src/integration_tests/migration_registry.rs`（新，3 例）、
  `src/integration_tests/mod.rs`（登记两个测试模块）、`src/bin/export_ts.rs`（补 22 个根 + 文件头口径）。
- 前端（后半程）：`src/utils/bundleAnalyze.link.test.ts`（新，8 例）、`src/utils/frontendErrorReporter.ts`
  （keepalive 上限判据）、`src/utils/frontendErrorReporter.test.ts`（+1 例）、
  `src/views/system/user/profile/userInfo.vue`（手机号 `aria-label`）、`vite/plugins/visualizer.ts`
  （`filename` 落 dist）、`.env.analyze`（新，恢复丢失的模式档）、`.gitignore`（env 规则由枚举白名单改为
  "先放行再精确忽略"）、`docs/performance.md`（§1.3 补闸门来源与产物口径）、
  `src/types/api/generated/*.ts`（`cargo ts` 刷新：`SysFlowLog.ts` 等含新注释，行尾统一为 LF）。
- e2e：`tests/e2e/collect-warnings.mjs`（FRONTEND_URL 口径与凭据来源对齐兄弟套件）。
- 根仓（后半程）：`scripts/ts_export_audit.py`（新常驻门禁）、`.github/workflows/ci.yml`
  （backend job 接入该门禁，自检先于本体）、本台账 §6/§9。

## 9. 后半程（同一批的续跑段）：R-1 收口 + 又挖出 5 处真实断链

### 9.1 R-1 字典补齐（立案 → 修复 → 三库实测 → 两把锁）

- **取证**（机械，不靠猜）：写 `_probe/extract_flow_actions.py` 按顶层逗号切分 `write_log(` 的
  **第 5 实参**（字符串/字符字面量与嵌套括号都记账，跳过 `async fn write_log(` 定义行），
  再并上 `action: Set("…")` 形态 ⇒ 引擎可写动作全集 9 个：`submit approve reject withdraw
  transfer delegate countersign_add countersign_del timeout_remind`；而字典 `sys_flow_action`
  （dict_id=71）只有 710-716 七行 ⇒ 缺 `delegate/countersign_add/countersign_del`，
  另有一个引擎从不写入的 `auto_approve`（716，按 R-4 单独定性，不在本迁移夹带删除）。
- **落点四处**：新迁移 `m20261018_000001_flow_action_dict.rs`（717/718/719，三方言幂等
  `INSERT`，`down()` 按 dict_value 精确删自己新增的三行）+ `initialize/flow.rs` 的
  `action_rows` 补同三行（存量库兜底侧与迁移侧同构）+ `entity/sys_flow_log.rs` 的模块与字段
  注释订正为真实动作全集（该注释会经 ts-rs 落进前端 `SysFlowLog.ts`）+ `migration/src/lib.rs`
  登记。
- **实测**：① 测试隔离库（`Migrator::up` 全量建库）字典值域 10 个，覆盖引擎全集；
  ② 运行库重启后 `sys_flow_action` 由 7 → 10 行（`seaql_migrations` 仍是 119，因为启动
  **刻意不跑迁移**，这三行由兜底种下——正是"迁移侧 + 兜底侧必须同时被锁住"的原因）；
  ③ 存量库升级路径：对运行库做 sqlite backup 快照后跑迁移，`待执行 1 → 0`、复跑 `0 → 0`，
  字典仍 10 行（幂等无重复）；④ 三方言全新库：MySQL 8.0.46 `待执行 120 → 0` + 复跑 `0 → 0`，
  PG 17.10 同口径 `120 → 0 → 0`；MySQL 侧另用 `HEX(dict_label)` 复核存的是 `E5A794E68998`
  （委托）等真 UTF-8，不是 CLI 渲染出来的 `??`。
- **两把新锁 + 证伪**：`integration_tests/flow_action_dict.rs`（穷举源码字面量 → 查真库 →
  比两侧种子，第 5 实参若非字面量则显式判红，防静态穷举悄悄失效）与
  `integration_tests/migration_registry.rs`（文件集 == `pub mod` == `Box::new`，两处顺序严格
  字典序，显式 `fn name()` == 文件名 stem；解析器逐行跳过注释，因为 `lib.rs` 文件头散文里
  就有一句 `Box::new(<mod名>::Migration)`）。证伪跑：临时取消新迁移的登记 ⇒ 前者报
  `缺失的动作: ["countersign_add","countersign_del","delegate"]`、后者报登记三处不一致，
  恢复后 5/5 绿。

### 9.2 `npm run build:analyze` 整条是断的：`.env.analyze` 从未存在过

`docs/performance.md` §1.3 与 `OPTIMIZATION_PLAN_ROUNDS101-102` 都写着"✅ 已修复"，但 e2e
功能 41 的 Perf-2 实测 `env=false, flag=false`：`.env.analyze` 在恢复树里根本没有
（`_sources.tsv` 显示磁盘上有过，`_pairs.txt` 有配对，但从未进 git —— 老 `.gitignore` 的
"忽略 `.env.*` + 只放行 example"吞的）。缺它 ⇒ `viteEnv.VITE_ANALYZE` 永远取不到 `true`
⇒ `vite/plugins/index.ts` 的闸门永不打开 ⇒ 这条"已完成的优化"其实整条不工作。

- 按真实消费点重建 `.env.analyze`（BOM+LF，与其余四个模式文件同编码；除 `VITE_ANALYZE=true`
  外逐字对齐 `.env.production`，否则分析的不是上线包）。
- 实测跑通两遍 `npm run build:analyze`：产物 treemap 报告含 element-plus/echarts 真实模块树。
- 顺带抓到第二个缺陷：`visualizer.ts` 的 `filename: 'stats.html'` 由 **cwd** 解析（不是 rollup
  的 `output.dir`），报告落在 `stepby-vue/stats.html`（2 MB，且 `.gitignore` 只忽略 `dist/`），
  与文档口径 `dist/stats.html` 相反 ⇒ 改为 `dist/stats.html`，复跑确认只写 dist、包根无残留。
- 新守卫 `src/utils/bundleAnalyze.link.test.ts`（8 例，见 `TESTING.md`）。
- e2e 复跑 `--feature=41,75,94,113`：**48/48 通过**，功能 41 五项 `4/4`。

### 9.3 `.gitignore` 的枚举白名单是同一个失误的第二代偿

`.env.embedded`（批七十五）与 `.env.analyze`（本批）被同一条规则吞掉两次，根因不是"忘了补
一行"，而是**判据靠枚举**：每加一个 `--mode <x>` 档都要记得回来补 `!`。现改为"先 `!.env.*`
放行、再精确忽略 `.env` / `.env.local` / `.env.*.local`"（gitignore 是"最后匹配生效"，
顺序不能反）。用一次性临时 git 仓逐文件验证 9 个形态：`.env`/`.env.local`/`.env.x.local`
仍忽略，四个模式文件与任意新档（`.env.qwe`）可入库。守卫把这套语义做成最小模拟器，并用
**历史规则**跑同一个模拟器证明"新增模式文件确实会被吞"（否则绿色是虚的）。

### 9.4 a11y：`/user/profile/*` 四个路由的手机号输入框没有可访问名称

`a11y-full.mjs` 首跑 EXIT=1，4 个路由各 1 处 `input.el-input__inner` 无名字。探针
`_probe/a11y_named_input.mjs` 打出父链定位为 `el-form-item > el-input` 且带 `#prepend` 的
区号选择器：**Element Plus 把 `el-form-item` 的 `label for` 只关联到插槽内第一个表单控件**
（即区号 select），于是手机号框本身没有任何名称，读屏只念"编辑框"。补
`:aria-label="t('profile.label.phone')"`（与同格区号 select 的既有做法一致），重建
embedded 产物后复跑 ⇒ **EXIT=0，"未发现无障碍问题"**。

### 9.5 观测上报的 keepalive 上限：超限是 reject，不是退化发送

`collect-warnings.mjs` 逐页扫 56 条路由，唯一信号是 `POST /monitor/frontendError/report ::
net::ERR_ABORTED`（每页 2-3 条，其余 console/pageError/i18n 泄漏/破图/404 全 0）。定性：
`FLUSH_DEBOUNCE_MS=2000` 的 Web Vitals 批次被自动化导航打断，**不是产品缺陷**（真人切页走
SPA 路由，不卸载文档）。但顺着看代码发现一条真实的静默丢失路径：`flush()` 恒用
`keepalive: true`，而各浏览器对 keepalive 请求体有 64 KiB 硬上限，**超限时 fetch 直接
reject**，被那个静默 catch 吞掉 ⇒ 一批含长 stack/长 message 的记录永远发不出去（`message`
不截断，`MAX_BUFFER=50` 完全可能超）。改为按实际字节数决定：≤60 KiB 用 keepalive，超限
退化为普通请求（页面在就发得出）。补 1 例回归（大批体 + 小批体对照组）。

### 9.6 `cargo ts` 的根清单漏了 22 个类型（20%），而它正是文档规定的本地命令

批七十六改 `entity/sys_flow_log.rs` 注释后跑 `cargo ts`，`SysFlowLog.ts` **一字未变**。
机械核对（`_probe/ts_export_inventory.py`）：src 里 `#[ts(export…)]` 声明 86 个（73 个写
`export_to` + 13 个只写 `export`、按类型名/rename 落盘），而 `cargo ts` 只实出 64 个 ⇒
22 个类型的 `.ts` 只能靠 `cargo test` 的 derive 兜底刷新。CI 恰好跑的是 `cargo test`，
所以**这条断裂 CI 永远看不见**，只有照文档用本地命令的人拿到过期类型。补齐 16 + 6 两个
形态共 22 个根，实测 `cargo ts` 由 64 → 86；新常驻门禁
`scripts/ts_export_audit.py`（`--selftest` 6 项合成判据，含"散文行不得被当成声明"与
"老规则必须复现吞文件"；找不到可执行文件退出 2 不返回 0），并接进
`.github/workflows/ci.yml` backend job（自检先于本体）。actionlint 对改后的 ci.yml 仍 0 issue。

### 9.7 测试目录卫生：78 个一次性探针脚本被隔离

`tests/e2e` 里 `_*.mjs` 有 78 个，`git ls-files` 实测**一个都没被跟踪**（跟踪的是
`__baselines__/*.png` 三张与 `_run_e2e.py`，全部原样保留），都是历轮取证随手写的脚本从磁盘
恢复回来的。部署后它们会让 `git status` 出现 78 个未跟踪文件并极易被 `git add .` 误提交
⇒ 移动到 `C:\stepby-restore\_quarantine_e2e_scratch\`（含 `MANIFEST.txt`，可逆）。

### 9.8 环境事故登记（必须如实写）：后续 e2e 用的浏览器与前面四段不是同一个版本

`npx playwright install chromium` 想把 `tests/e2e` 里 playwright 1.62.1 需要的
`chromium_headless_shell-1234`（Chrome for Testing 151）补上，**下载失败**（CDN 不可达，
换镜像站同样失败），而这次失败的安装把原本已存在的 1234 目录清掉了 —— §9.4 之后
`a11y-full`/`deep-e2e` 无法再启动浏览器。处置：把 `tests/e2e/node_modules/{playwright,
playwright-core}` 换成全局 1.61.1（其 `chromium-1228` = Chrome for Testing 149 在缓存里
可用），原目录改名保留，跑完必须还原。**因此本批 e2e 数据的引擎口径是混合的**：
§6 的 `main.mjs` 四段 = Chromium 151，§9.2/§9.4 之后的复跑与 `deep-e2e` = Chromium 149。
两者都是真实执行、判据一致，但不是同一颗浏览器，跨段比对时要按这条注记看。

## 10. 终程：R-4 摘除预留值 + R-10 首次全量回滚演练（照出 3 个真实缺陷）+ 第二起环境事故

### 10.1 R-4：`auto_approve` 是"与既有设计相矛盾的预留值"，摘除并把锁改成双向

取证三条，彼此独立：

1. **源码穷举**：`flow_action_dict.rs` 从 `sys_flow_service.rs` 抽出的引擎可写动作全集是 9 个，
   不含 `auto_approve`；`grep -rn '"auto_approve"' src/` 只命中注释与字典种子；
2. **设计口径冲突**（这条决定了"补写入点"不是选项）：`sys_flow_service.rs:852` 写明
   "剔除后为空 → 该节点唯一审批人就是提交人（全链自审）→ **调用层显式 400**"，
   即引擎**故意拒绝**自动通过；文档全树 `grep -rn "自动通过" docs/` 也只命中本台账自己；
3. **数据事实**：运行库 `sys_flow_log` 的 action 分布 = `submit/approve/withdraw/countersign_add/
   countersign_del`，`auto_approve` **0 行**（`_probe/flow_action_live.py`）⇒ 删除不改变任何历史流水。

落地：新迁移 `m20261019_000001_flow_action_dict_drop_reserved`（按 `dict_type + dict_value`
精确删一行，`down()` 逐字回种）；`initialize::flow` 兜底种子去掉 716 行；实体注释、
前端 `api/flow.ts` 联合类型、`flow/index.vue` 的 `timelineType` 死分支、zh/en i18n 词条
四处同源收口。**不回头改已发布的 `m20260923_000002`**——它的多余值由新迁移在库侧删除，
两条迁移各管一件事，回滚粒度才对得上问题粒度。

锁升级为双向（单向存在性判定天生抓不到"多一个"）：
后端 `reserved_in_dict()`（库侧值域 ⊆ 引擎动作）+ `seed_dict_values()`（兜底种子与引擎**恰好相等**，
按"首元是纯数字"取第 3 元，避开同行类型标注 `(i64, &str, …)`）；
前端 `extraOf()`（联合类型与 i18n 键集都须与引擎动作域恰好相等）。
三次变异证伪全部按预期转红：① 把新迁移 `up()` 掏空 → "字典 sys_flow_action 存在引擎永不写入的
预留值: ["auto_approve"]"；② 把 716 塞回兜底种子 → "兜底多出 ["auto_approve"]"；
③ 把 `auto_approve` 塞回 `api/flow.ts` → "类型含引擎不写入的动作: ['auto_approve']"。

存量库升级路径实测：对 193 MB 的开发库跑 `DATABASE_URL=sqlite://./data/stepby.db?mode=rwc
./target/debug/migration.exe` → "实进 2 条"（m20261018 + m20261019），复核结果
`sys_flow_action` 恰为 9 值、`dict_code=716` 残留 0、`seaql_migrations` 121 条。

### 10.2 R-10：本仓 121 条迁移的 `down()` 从未被执行过——加 `--down` 入口后当场抓到 3 个缺陷

立项动因（机械取证）：`grep -rn "Migrator::down" src/ migration/ tests/` **零命中**，
`migration` CLI 只有前向档。也就是说"可回滚"一直是注释里的承诺，`down()` 写错要等到
真出事那天才第一次被发现。

补的入口：`cargo run -p migration -- --down [步数]`。两个实现要点：

- **逐条走而不是 `Migrator::down(db, None)` 一把梭**：全量失败时 sea-orm 只回一句
  `回滚执行失败`，不带迁移名——回滚现场拿到这种报错等于什么都没拿到。改成
  每次 `down(Some(1))`，失败时打印"卡在 <迁移名>（已退 N 条，库内仍余 M 条）"。
  前滚档同口径改造（`next_pending()`），两边报错都可定位；
- 未知 flag 一律退出码 2，避免"把回滚命令拼错成前滚"——那会把一次演练变成一次真实升级。

演练结果（三趟 = 全新库 up 全量 → down 全量 → 再 up 全量）：

| 方言 | 第 1 趟 up | 第 2 趟 down | 第 3 趟再 up | 终局字典 |
|---|---|---|---|---|
| SQLite（`_probe/…` 临时库） | 121→0 ✅ | 121→0 ✅（修完后） | 121→0 ✅ | 9 值 ✅ |
| MySQL 8.0（scratch `drill_b76_my`，跑完即删） | 121→0 ✅ | 121→0 ✅（修完后） | 121→0 ✅ | 9 值 ✅ |
| PostgreSQL 17（一次性容器 `drill_b76_pg`，跑完 `docker rm -f`） | 121→0 ✅ | 121→0 ✅ | ❌ 第 64 条中断 | — |

第一趟实测照出来的三个缺陷（都已修，`up()` 一律没碰）：

1. `m20260806_000002_add_task_operator_id` 是 121 条里**唯一没写 `down()`** 的——
   默认实现返回 `Err(Migration("We Don't Do That Here"))`，既不编译报错也不影响前滚，
   回滚链跑到它时已退掉 87 条、库停在半路（最坏形态：回滚本身变成一次半成品变更）。
   补 `down()`：MySQL/PG `ALTER TABLE sys_task DROP COLUMN operator_id`，SQLite 按同族
   `m20260822_000001` 的口径 warn 后跳过；
2. `m20260924_000006_scim_external_id` 与 `m20260926_000003_logininfor_user_id` 的 `down()`
   用 `DROP INDEX IF EXISTS`——MySQL 不认这个语法（1064）。而 `m20260925_000001` 文件里
   自己就写着"MySQL 无 DROP INDEX IF EXISTS，语法为 DROP INDEX \<idx\> ON \<table\>"，
   同族 `m20260926_000008`/`m20261004_000001` 都按这条写对了：两处补 `match backend` 分支；
3. `m20260925_000001_multitenant_phase2` 的 `down()` 对 27 张表无条件删
   `idx_<表>_tid_time`，可这个组合索引 `up()` 只在 `BIG_TABLES` 三张大表上建过 ⇒ MySQL
   在 `sys_dept` 上 `1091 Can't DROP`。改成删除动作与 `up()` 的分段一一对应
   （组合索引↔BIG_TABLES 先删，单列索引 + DROP COLUMN↔TABLES 后删；先删索引再删列，
   否则 MySQL 会因索引仍引用该列而失败）。

新增的常驻锁：`migration_registry.rs::test_every_migration_implements_down`——逐行找
`async fn down(`（注释里的散文不算，判据在合成样本上验过"抓得到坏例 + 对照组不误报"），
并核对"检查到的条数 ≥100"防止目录读空把锁洗绿。变异证伪：临时抹掉 `m20260806_000002`
的 `down()` ⇒ 报出 `["m20260806_000002_add_task_operator_id"]`。
CI 侧 `migration-matrix` 每个方言在 `Run migration` 之后加一趟 `cargo run -p migration -- --down`
（actionlint 1.7.7 干净）；第三趟"回滚后再前滚"**故意不放**，原因见 R-11。
> **批七十七订正**：R-11 已收口，第三趟已进 CI（`Replay drill`），并另加一条活库方言
> smoke 步骤；见 `quality-batch-77-2026-10-19.md` §2/§4。

静态枚举器 `_probe/down_dialect_scan.py` 留作下一轮的粗筛工具：它按 down 体里的
MySQL 不可能语法列嫌疑（121 条里报 10 条，其中 5 条是已正确守卫的假阳性——
真正的 oracle 是演练本身，所以它进 `_probe` 而不做成门禁）。

### 10.3 R-11 立案：PG 全量回滚后**再**前滚，在 `m20260925_000004_tenant_saas_governance` 中断

现象：第 3 趟跑到第 64 条（`m20260925_000004`）报
`Query Error: current transaction is aborted, commands ignored until end of transaction block`
——这是 PG 的"事务里前一条已经失败、后续语句全被拒"的二级错误，**首条真错被吞了**；
库停在 63 条已应用、字典回到 7 值（含尚未被 m20261019 删除的 `auto_approve`）。
定性：不是"迁移本身写坏"（第 1 趟从零上到 121 全绿），而是**某条迁移的 `down()` 回滚不彻底**，
残留对象让重放撞上已存在物。要收口需要先把 PG 的一级错误捞出来（在 `m20260925_000004`
里逐语句试跑，或给 CLI 加"失败时打印该迁移内失败的语句序号"），再定位是哪条 `down()`
没删干净。本轮不夹带这个未知深度的改动，登记为 R-11，CI 只钉 up→down 两趟。

> **批七十七订正（两处）**：
> 1. **卡住的那条不是 `m20260925_000004`**。本节按"已应用 63 条"推断出 000004，
>    给 CLI 加上逐条步进 + 打印当前迁移名之后，实测报的是 **`m20260925_000003_tenant_phase3`**
>    （`uk_sys_tenant_migration_map_old` 索引残留）。教训写进规范：**靠计数推断失败点
>    不如让工具报出名字**——这一条直接促成了 `--down`/步进式 CLI 的"失败必带迁移名"设计。
> 2. 根因不是"某条 `down()` 回滚不彻底"这么简单：真正坏的是索引执行器**先执行、再按
>    错误文案吞掉**的幂等做法。R-11 的收口过程、以及它顺带照出的 R-12/R-13，
>    见 `quality-batch-77-2026-10-19.md`。

### 10.4 第二起环境事故：C 盘写满把 e2e 打成假失败

`SEG 61-86` 首跑 EXIT=1，两条 ❌ 全在 M78「报表订阅：删除订阅」，HTTP 500；
同窗口后端日志是 `数据库错误: (code: 13) database or disk`（SQLite `SQLITE_FULL`）——
`df` 实测 C 盘 476G/476G、可用 0。处置与结论：

- 释放空间后**重跑同一段**：`✅ 291 / ❌ 0 / SKIP 10`，M78 全绿 ⇒ 两条 ❌ 是环境产物，
  不是产品缺陷，也没有用"容忍 500"去洗它；
- 满盘期间的活库做完整性复核：`PRAGMA integrity_check` = ok、`quick_check` = ok ⇒
  SQLite 是把写事务干净地失败掉，没有留下半截库；
- 同一次满盘还让 `cargo test` 编译直接失败（`写入 query cache … 磁盘空间不足 (os error 112)`），
  腾出空间后重跑才是 1538/0 的真值。
- 教训写进 RUN-RECIPE：跑三库演练/全量 e2e 前先 `df -h /c`，可用低于 ~10 GB 不要开跑。

### 10.5 终程实测数字（全部为实跑，逐项可对账）

| 项 | 命令 | 结果 |
|---|---|---|
| 后端全量单测 | `DATABASE_URL="sqlite::memory:" cargo test -j 4 --lib` | 1538 passed / 0 failed（152.16s，基线 +1＝新 down() 锁） |
| clippy | `cargo clippy -j 4 --all-targets -- -D warnings` | 退出 0，0 warning |
| 前端全量 | `npx vitest run` | 99 文件 / 1246 用例全绿 |
| 深度端到端 | `deep-e2e.mjs --feature=1-20/21-40/41-60/61-86` | 86 模块 ✅1080 / ❌0 / SKIP 41 |
| ts-rs 覆盖门禁 | `python scripts/ts_export_audit.py` | 声明 86 = 实出 86 = 库内 86 |
| 恢复缺口 | `python scripts/recovery_gap.py --strict-docs` | 基线缺失 0 / 代码悬挂 0 / 文档悬挂 32（未定性 0） |
| Markdown 表格守卫 | `python scripts/md_table_guard.py` | 53 个文件全过 |
| e2e 断言质量扫描 | `python scripts/e2e_assertion_scan.py` | 5 个套件 0 处恒真 |
| workflow 校验 | `rhysd/actionlint:1.7.7` | 退出 0 |
| 迁移三库演练 | 见 §10.2 表 | SQLite/MySQL 三趟全绿；PG up+down 绿、重放见 R-11 |
| 存量库升级 | `migration.exe` 打到 193 MB 开发库 | 实进 2 条，字典 9 值、716 残留 0、迁移表 121 |

- 后端（终程 R-4/R-10）：`migration/src/migrations/m20261019_000001_flow_action_dict_drop_reserved.rs`（新）、
  `m20260806_000002_add_task_operator_id.rs`（补 `down()`）、`m20260924_000006_scim_external_id.rs`、
  `m20260926_000003_logininfor_user_id.rs`、`m20260925_000001_multitenant_phase2.rs`（三处 down 方言/越界删修）、
  `m20261018_000001_flow_action_dict.rs`（文件头"不在本迁移夹带"改为指向后继迁移）、
  `migration/src/main.rs`（`--down` 档 + 逐条执行 + 前后滚失败都带迁移名）、
  `migration/src/{lib.rs,migrations/mod.rs}`（登记第 121 条）、`src/initialize/flow.rs`（去 716 行）、
  `src/entity/sys_flow_log.rs`（九值即全集）、`src/integration_tests/flow_action_dict.rs`（双向锁 + ⑤⑥ 证伪）、
  `src/integration_tests/migration_registry.rs`（`test_every_migration_implements_down` + ④ 证伪）。
- 前端（终程）：`src/api/flow.ts`（联合类型去 `auto_approve`）、`src/views/system/flow/index.vue`
  （`timelineType` 死分支）、`src/i18n/locales/{zh-CN,en-US}/system.ts`（词条）、
  `src/views/system/flow/countersign.link.test.ts`（双向判据 + `extraOf` + 变异证伪，12 例）、
  `src/types/api/generated/SysFlowLog.ts`（`cargo ts` 重生成）。
- 根仓（终程）：`.github/workflows/ci.yml`（migration-matrix 每方言加一趟 `--down`）、
  `.gitignore`（Agent 簿记/一次性取证脚本块，`_probe/ignore_check.py` 实测 21 项全部 IGNORED）、
  `TESTING.md`（1538 基线 + down() 锁 + `--down` 口径）、`stepby-vue/tests/e2e/RUN-RECIPE.md`
  （三库回滚演练步骤与"开跑前查磁盘"）、本台账 §7/§8/§10。

## 11. 部署与 git 收口（本批终点，全部实测）

### 11.1 部署：`C:\stepby-restore\merged` → `D:\Projects\stepby`

拷贝方式 `robocopy /E /MT:16`（**只用 /E，不用 /MIR**——目标目录里任何我没取证过的文件都不该被"同步"掉）：

| 项 | 数 |
|---|---|
| 目录 / 文件 | 25,115 / 219,814 |
| 字节 | 2.447 GB |
| 失败 | 0 |
| 排除 | `stepby-axum/target/`（22 GB cargo 缓存；跨盘后 fingerprint 指向旧绝对路径会整体作废，搬过去只是死字节）、`node_modules` 之外的 `.pnpm-store/`、`.pw-browsers/`、`.workbuddy/`、`graphify-out/`、以及 Agent 簿记与一次性取证脚本（`_c*.txt`、`_scratch/`、`.tmp-dbg/`、`backups/`、`audit_*.py`、`push-all.mjs`、`scan_out.txt`、`.git-msg-*.txt`、`*.provenance`、`fix_*.py`）；`merged` 里那两个假的 `.git`（只有 `COMMIT_MSG_P3*.txt`）没有跟着进项目目录 |

对账（不是"拷完了"，是"拷对了"）：

- 非 `node_modules` 文件数：merged 1,926 / deploy 1,885，差 41 项**逐条列过**，全部是刻意不部署的
  簿记/备份/假 `.git`/`backups/*.db`；deploy 侧只多 `preview.log`/`preview.err.log` 两个运行日志；
- `diff -rq`（排除产物目录后）只剩三处差异：两个 `.gitignore`（部署侧新加的探针脚本忽略规则，见 §11.3）
  与 `logs/app.log.2026-10-19`（运行时日志）⇒ 源码零漂移；
- 两档前端产物按 md5 聚合比对：`dist/` 与 `frontend-dist/` 与 merged **一致**。

### 11.2 git：根仓历史不可恢复，必须如实写成"断裂"而不是"重建"

取证结论（三处独立）：

1. 恢复出来的 `stepby-axum/.git`、`stepby-vue/.git` 是**本地克隆**，HEAD 分别停在
   `f9e21a1`(b71) / `697de33`(b71)；`git cat-file -t 37ca4a0` / `f0f9d38` 都是
   `Not a valid object name` ⇒ b72 那几个未推送提交的对象随原 `.git` 一起没了；
2. 根层从来没有远端（`_git_records/remotes.txt` 里 `== root remotes ==` 下方为空），
   也没有可用的克隆副本 ⇒ 根仓历史**无法恢复**，只能从本次重新起步；
3. `git fsck`：根仓 0、axum 0、vue 4 —— 四条都是 **dangling blob**（内容是 logo 相关的
   HTML/SVG 片段，即 §11.3 那批刻意不提交的在制文件留下的孤儿对象），
   **没有任何 dangling commit** ⇒ 台账要求的"悬挂提交合并处理"结论是：无提交可并。

落地动作：

- 真实 `.git` 安装到部署目录的两个子仓（`cp -a`，源目录保留作备份）；
- 按 `_git_records/remotes.txt` 逐字恢复远端布局（4 个：`origin`=gitcode.com/bmate、
  `github`/`gitee`/`labs`=stepbylabs），并把 `main` 的上游解绑——恢复前的 `git status -sb`
  就是裸 `## main`（无 upstream），克隆自带的 `origin/main` 跟踪反而会指向错的仓库。
  **只写配置，不 fetch、不 push**：本次不向任何远端推送，这是纪律而不是疏漏；
- `git init -b main` 建根仓（根 `.gitignore` 第 16 行 `.env` 已验证覆盖 `deploy/.env`
  的演练口令，`git check-ignore` 实跑确认；`deploy/helm/stepby/templates/secret.yaml` 只有 `.Values` 占位符）；
- 三次提交：`stepby-axum d7fb1c4`（247 文件 / +15027 / -1781）、
  `stepby-vue dd78dda`（147 文件 / +14379 / -7425）、根 `d9b7fa1`（124 条，
  两个子仓按 pre-wipe 原样以 gitlink 记录，无 `.gitmodules`——恢复前的仓库也没有）。

### 11.3 刻意**不**提交的东西（要留给用户处置，不许悄悄吞进版本库）

- 用户的 logo 在制品：`stepby-vue/logo-c2-canvas.html`、`logo-c2-editor.html`、
  `logo-c2-preview.html`、`stepby-vue/src/assets/logo/logo-monochrome.svg`
  （`git status` 在根仓显示为 `stepby-vue (untracked content)`，即预期状态）；
  顺带核实：`src/assets/logo/logo.svg`、`src/assets/icons/svg/logo.svg`、
  `Sidebar/Logo.vue` 与 HEAD **没有内容差异**（只是 mtime 脏），因此没有"半套设计改动"
  被误提交的风险；
- 历轮一次性改造/探针脚本：为避免 R-8 再现（78 个 `_*.mjs` 差点被 `git add .` 吞掉），
  这次把判据写成显式规则下沉到两个子仓的 `.gitignore`（`/patch_*.py`、`/verify_*.py`、
  `/wire_*.py`、`/split_*.py`、`/data_fix_*.py`、`/seed_diff_r*.py`、`/commit_msg*.txt`、
  `/_m.txt`、`/scripts/_tmp_*.py`，vue 侧另加 `/tests/e2e/_*.{py,cjs}`、`_tmp/`、
  `diag-*.mjs`、`probe-*.mjs`）——文件仍在原地可复查，只是不再出现在 `git status` 里；
  加完复核：axum 未跟踪从 38 → 20、vue 从 62 → 28，剩下的**逐条看过全是交付物**
  （新迁移、新模块、link/guard 测试族、`page-state.mjs` 等）。

### 11.4 遗留给用户的三件事（本轮做不到或不该我代做）

1. 部署目录没有 `target/`，第一次要自己出二进制：
   `powershell -File scripts/build-all.ps1 -Release -Jobs 4`（同一条命令在 merged 实跑 exit 0，31.7 分钟）；
2. Playwright 引擎待还原（R-9）：网络可达后 `npx playwright install chromium` 补回
   `chromium_headless_shell-1234`，再把 `tests/e2e/node_modules/{playwright,playwright-core}__v1621_bak`
   改回原名——当前 e2e 依赖这对临时目录，还原前不要删；
3. 凭证泄露仍未闭环：10 个恢复出来的 scratch 文件里硬编码过 gitcode token
   `f_zy-Z7rDYocHx7gxhyYmEGh`（已隔离到 `C:\stepby-restore\_quarantine_scratch\`），
   **必须在 gitcode 侧撤销/轮换**，这一步只有账号所有者能做。
