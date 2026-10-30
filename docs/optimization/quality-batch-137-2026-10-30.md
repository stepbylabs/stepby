# 批一百三十七（b137）质量台账 — 「谁把数据带走了」在 GET 通道上是空白（数据外带审计 + 独立限流）

- 批次：b137（增量轮；下一次全量为 b140）
- 日期：2026-10-30
- 范围：后端 `stepby-axum`（新增 `common/egress_audit` 公共件 + 4 处 handler 接线 + 4 条敏感限流档 + 反向形状锁 + 3 条集成测试 + 测试 harness 关闭内置 cron）；前端 `stepby-vue`（备份下载失败重复提示修复 + F3 四条 e2e 判据 + 删除两个 i18n 死键）
- 结论：把「整库备份 / 全量审计归档 / 变更留痕 CSV / AI 历史（提问+SQL）」四条 **GET 外带出口**接进操作审计与独立限流。盘上变异 **8 条**各自只红自己那条腿（后端 5 + 前端 1 + 调度器 2），全部还原且 `diff -q` 逐字节一致（前端 `cp -p` 保 mtime、Rust 还原后 `touch` 到当下）；受影响面 main 4 功能 **42/42**、deep 2 模块 **141✅/0❌**、a11y 1 路由 **10/0**、vitest **218 文件 / 2066 例**、libtest **1890 passed / 1 ignored**、perf-budget **10/10**、静态与文档面 **11 项 PASS**、后端扫描族 **10 项 PASS**。

## §0 一句话

**`oper_log` 中间件只记写方法**，而"把整库备份 / 全量审计日志 / 变更留痕 / AI 跨租户问答导出"这四件事**全是 GET**——于是审计面上"谁在什么时候带走多少数据"整段空白，限流面上也只有一个全站共享桶。补的不是四条日志，而是**一条通道**：`EgressKind` 枚举 + 单一装配函数 + 反向形状锁（采集面由生产路由注册派生，新增导出端点漏登记即红）。

## §1 立项与取证（HEAD 断面）

### 1.1 缺口形状

| # | 端点 | HEAD 行为 | 后果 |
|---|---|---|---|
| 1 | `GET /system/backup/download/{backupId}` | `oper_log` 中间件按 `method` 过滤（只记 POST/PUT/DELETE）⇒ 不落审计 | 整库快照（实测可达 GB 级）被谁带走，审计面零记录 |
| 2 | `GET /monitor/operlog/archive/{anchorId}` | 同上 | 合规归档（单卷上限 512MB 全租户审计数据）外带无留痕 |
| 3 | `GET /system/audit-change/export` | 同上 | 全量变更 CSV 外带无留痕 |
| 4 | `GET /system/ai/history/admin/export` | 同上 | 跨租户 AI 问答与 SQL 批量外带无留痕 |
| 5 | 四条均为 | `SENSITIVE_LIMIT_TIERS` 无自有档位 ⇒ 回落全站 `(租户, IP)` 共享桶 | 反复外带只能靠全站桶兜底，且打满会饿死全站（b72 F71 形状） |

AGENTS C.10 原文即"备份恢复等敏感操作必须有**独立于全局限流**的速率限制和审计"——这一条此前只落到写操作上。

### 1.2 三条候选按 ⑯(c) 主动否决

- **给 `oper_log` 中间件加 GET 记录**：会把每一次列表查询都写进操作审计（实测 deep 全量一轮导航数千次），把真实信号淹成流水——与自己 b69 立的"机器遥测不写 oper_log"同族，方向相反。正确落点是**按出口登记**，不是按方法放开。
- **`GET /common/download?fileName=…` / `GET /common/download/resource`**：仅登录可用，且文件名/路径来自库内记录（上传时已落归属），不构成"按 id 外带全量数据集"；加档位会把普通附件下载压成 3 次/分钟。登记为 `EGRESS_LIMIT_EXEMPT` 两条**各自带独立理由**，并由锁校验"豁免必须仍命中真实路由"（豁免腐化即红）。
- **把 `record_egress` 放在响应构造之前**：会把"准备下载但失败"也写成成功外带。所有接线点都排在**真实工作完成之后**（备份：文件已打开且体积校验通过；AI/变更：xlsx/CSV 已构造；归档：存储对象已取到）。

## §2 实施

### 2.1 公共件 `src/common/egress_audit.rs`（新）

- `EgressKind` 四变体，每变体提供 `route()`（axum 路由模板）/ `handler()`（站点定位）/ `title()`（复用 `infer_module_title`）/ `business_type()` = 5；
- `EgressEvent { kind, oper_url, oper_param, detail, target_tenant_id }`——`oper_url` **不含查询串**（搜索词不进审计面），筛选条件进 `oper_param`，外带量（文件名/字节数/行数）进 `detail`；
- `compose_record()` 纯函数装配 `OperLogRecord`（`status="0"`、`request_method="GET"`、平台代管他租户时 `target_tenant_id` 记目标租户）；
- `record_egress()` 经 `spawn_tracked("egress_audit", LIGHT_DB_BUDGET, …)` 异步落库，**不阻断响应**，失败只 WARN（下载已成功，不能因为审计写失败把文件扣下）。

### 2.2 四处接线（均在真实工作完成之后）

| 端点 | 留痕时机 | `detail` |
|---|---|---|
| 备份下载 | `open_backup_file` 成功（体积校验通过）之后 | `fileName` / `backupType` / `size` |
| 归档下载 | 存储对象取到之后 | `objectKey` / `size` |
| 变更留痕导出 | CSV 构造成功之后 | `rows` |
| AI 历史导出 | xlsx 构造成功之后 | `rows` |

四处均新增 `ConnectInfo<SocketAddr>` + `HeaderMap`，用 `extract_client_ip` 取真实来源 IP（`trusted_proxies` 口径与 `oper_log` 同源）。

`sys_backup_service::open_backup_file` 返回值由 `(File, u64, String)` 收敛成 `OpenedBackupFile { file, size, file_name, tenant_id, backup_type }`：审计要记归属，再查一次库等于同一事实读两遍。

模块标题补两档（`common/i18n.rs` 的 `MODULE_TITLES` + `middleware/oper_log.rs` 的 `infer_module_title`）：`module.auditChange`（变更留痕）、`module.ai`（AI 助手）——否则审计页这两族全落"其他"。

### 2.3 独立限流档 + 反向形状锁（`initialize/rate_limit.rs`）

四条档位：备份下载 5 次/0.05 · 归档下载 3 次/0.02 · 变更导出 5 次/0.05 · AI 历史导出 5 次/0.05（秒级容量 / 每秒补充）。

反向锁的采集面**由生产路由注册派生**（`router_files()`：`src/router/**` + 任意 `router.rs`，含 `src/audit/router.rs`），`route_blocks()` 用圆括号配对解析多行 `.route(…)`：

- `get_egress_routes_are_rate_limited_or_exempt`：凡 `is_egress_route()` 命中的 GET 路由，必须要么有自己的档位、要么在 `EGRESS_LIMIT_EXEMPT` 表里带理由；
- `egress_surface_parsers_are_falsifiable`：采集面自证（扫到的文件数、解析出的路由块数为 0 即红）——"一条都没扫到"与"扫了且干净"必须可区分。

### 2.4 测试 harness 关闭内置 cron（本轮新发现的既有缺陷）

全量 libtest 首跑红一条：`integration_tests::sys_msg::test_msg_retry_pending_fails_orphan_row_without_blocking_batch`（`sys_msg.rs:1329`，兄弟行 `retryCount` 期望 1、实测 2）。取证：

- 日志逐条还原：A 行三次投递（初始 `/send` 13:48:58、显式 `retryPending` 13:49:02.88、**又一次** 13:49:03.64），B 行按 `FailRow` 落终态（13:49:01.59）；
- `JobScheduler::new` 在构造时就注册 `msg_send_retry`（cron `0 */1 * * * *`，每分钟 `retry_pending(batch, 0)` 平台作用域），而 harness 走的正是 `JobScheduler::new` ⇒ **分钟边界落在用例窗口内时，cron 会合法地再认领一轮**（CAS 保证同一版本不被双认领，两次认领是**先后**两轮，不是并发重复投递）；
- 同码单独跑恒为 1 ⇒ 判据结论由**用例运行时长**决定（AGENTS ④「判据不得与环境耦合」）。

修法不是放宽断言，而是**把前提构造出来**：`JobScheduler` 新增 `new_without_builtin_crons`（生产 `new` 不变，仍委派 `build(..., true)`），harness 改用它并在构造处 `assert!(!builtin_crons_registered())`；`invoke_target` 注册不受影响（`sys_job` 手动执行链路照常）。新增形状锁 `builtin_cron_registration_has_two_explicit_entry_points`（两条入口的委派值必须是**字面量**且方向相反 + 反脆弱：非字面量/两个委派点必须判坏 + 采集面自证恰两处）。

### 2.5 前端：备份下载失败只剩一条提示

`views/system/backup/index.vue::handleDownload` 的 `catch` 去掉 `modal.msgError(t('backup.tip.downloadFail'))`——请求层失败已由拦截器按统一文案上报并带追踪号（`plugins/modal.ts:35` 的 `msgError` **本身也走 `errorHub`**，页面再弹一次必成两条）。两个 i18n 死键（zh/en `backup.tip.downloadFail`）随之删除。

### 2.6 e2e 判据（main F3 扩 4 条）

`page.route('**/system/backup/download/**')` 注入 403（JSON 体 `trace_id` + `x-request-id` 头），9s/250ms **累积采样** `.el-message`：

1. 后端理由在提示里且**只一条**；2. 同一条追踪号出现在提示里；3. 页面未被整页卸载；4. **对照组**：`unroute` 后同一按钮仍能下载。

## §3 变异证伪（盘上 8 条，逐条只红自己那条腿）

| # | 变异 | 结果 |
|---|---|---|
| M1 | 移除备份下载的 `record_egress` | 接线锁 FAILED + 备份链断言 "3s 内没有等到…（现有 GET 审计: []）" |
| M2 | 删掉 audit-change 档位 | 反向锁点名该路由 + `every_egress_kind_has_a_sensitive_rate_limit_tier` 红 |
| M3 | `compose_record` 的 `status` 由 `"0"` 改 `"1"` | 单测 + 集成状态断言双红 |
| M4 | 采集面退回只扫 `src/router/` | 采集面自证红（点名 `src/audit/router.rs`），两条依赖锁红、其余 3 绿 |
| M5 | `oper_url` 拼上查询串 | 集成精确 URL 超时并打印带 `?tableName=sys_user` 的现有行 |
| M6 | 前端 `catch` 补一条 `modal.msgError('下载失败（b137 变异体）')` | F3 ①② 红（`errorHub` 把 403 的 warning 与该 error 合并成「发现 2 个问题：1 个错误，1 个警告」，后端理由与追踪号都被丢掉）、③④ 保持绿 |
| M7 | 生产 `new` 委派值改 `false` | 形状锁 FAILED，文案点名"生产路径必须委派 true" |
| M8 | harness 退回 `JobScheduler::new` | 运行期断言 FAILED："测试 harness 不得注册内置 cron" |

M6 的读数值得单独记：**计数类断言（`toastCount === 1`）抓不住这个缺陷**——`errorHub` 会把同一窗口内的两条合并成一条聚合文案；真正抓住它的是"后端理由必须在提示里"这一条。这就是为什么四条判据是**复合**而不是"只数条数"。

## §4 验证矩阵（增量轮：本批变化 / 受影响 / 收口静态与数据面）

| 面 | 实测 |
|---|---|
| 后端 `cargo test -j 4 --lib` | **1890 passed / 0 failed / 1 ignored**（EXIT=0，197.68s；相对 b132 的 1879 **+11 / 消失 0** = `egress_audit` 单测 5 + 两条限流锁 + 三条集成 + 一条调度器锁） |
| `cargo fmt --all -- --check` / `clippy --all-targets -D warnings` | EXIT=0 / EXIT=0 |
| 后端源码扫描族 | `prodsynth` `hygsynth` `ifletsynth` `hygqualified` `rusthyg` `pgscan` `tzaudit` `cfgparity` `cfgparitygate` `tenant --full --gate` **10 项 PASS**（tenant 采集面 538 → **539** 文件 = 新增 `common/egress_audit.rs` 进面；候选仍 8 条 = R6 1 + R8 7，基线差集 0 ⇒ 结论未变，报告只改 `generatedAt` 与 `scannedFiles` 两行） |
| 静态与文档面 | `mdtable` `headingsynth` `heading` `docnumsynth` `docnum` `recover` `assertscan` `flagdisc` `nclaimsynth` `nclaim` `pcdisc` **11 项 PASS** |
| 悬挂提交审计 | `dangsynth` / `dangaudit` **2 项 PASS** |
| 前端 `vitest run` | **218 文件 / 2066 例 EXIT=0**（本轮前端未新增单测文件，与 b136 同数） |
| `vue-tsc` / `eslint` / `prettier --check`（改动 4 文件） | EXIT=0 / EXIT=0 / 全部符合 |
| main 受影响功能 | F3 **12/12**（含四条新判据 + 对照组）· F8/F30/F31 **30/30**（新增 4 条限流档把 `sys_rate_limit` 行数推高、备份权限矩阵回归）——入口 `static/js/index-DVf9M7k_.js` / 162,722 字节，段首预检"新鲜且与服务一致" |
| deep 定点 | M1（备份管理 + 限流配置）**86✅** + M2（操作日志）**55✅** = **141✅ / ❌0**，161.2s |
| a11y | `/monitor/backup` **10/10** |
| perf-budget | **10/10**（首屏 432.9/480KB gzip · CSS 34.9/40 · 全部 JS 1883.8/1950 · 单 chunk 258.4/300 · 全部 CSS 111.6/120 · 单图 126.4/140 · 两枚哨兵 0） |
| `deps:check` | 无重复（68 个声明） |
| `backendlog` / `operlog` | **诚实 UNRUN（EXIT=2）**——增量轮无全量断面，窗口 13:38:00→13:49:35Z 与最近一次 deep 全量轮自证窗口（2026-10-29 14:45–15:32Z）不相交；窗口内 202 条 / WARN 13 全部已登记、23 条操作 / 失败 5 全部已登记（口径闸按 ㊱ 跳过两张清单） |

## §5 文档与基线

- `AGENTS.md`：主套件行、后端 lib tests 行、门禁电池总条数行、前端单测行、补漏门禁行更新为 b137 断面。
- `docs/optimization/current-baselines.json`：`backend.libPassed` 1879 → **1890**；`frontend` 218/2066 不变；`main.checks` 仍为 b130 全量断面 1322（本轮未重跑全量，**不把推算写成本轮实测**）。
- `TESTING.md` 同步。

## §6 提交面闭环（AGENTS ㊲）

三仓分别 `git write-tree` 取树哈希 → 提交 → `git rev-parse HEAD^{tree}` 逐字符比对：

| 仓 | 提交 | 提交前 `write-tree` == 提交后 `HEAD^{tree}` |
|---|---|---|
| `stepby-axum` | `ace5d80` | `0d27210e396e04d9f5990e95c3b13085ff3c6824`（无钩子） |
| `stepby-vue` | `1a0a6a6` | `b7358e8375807755ebd975fb8fc19308634c276e`（lint-staged 实跑 eslint --fix + prettier --write，**一字未改**） |
| `stepby`（根） | `4f92c48` | `447d11fbfcd7583c8b6f3dd546c76e004ab9a146`（无钩子） |

lint-staged 在 vue 提交时留下的备份 `16b2d35ed686d719bf699e3fafa7ce942e233eb0`：`^{tree}` 与提交前 `git write-tree` 及提交后 `HEAD^{tree}` **逐字符相同**，`git diff --name-only 16b2d35 HEAD` = **0 文件** ⇒ 结构上未携带任何未提交内容；`git commit-tree HEAD^{tree} -p 244f074 -p 16b2d35` 生成新归档 tip `79992c2f`，`refs/archive/lint-staged-backups` 前移，`archived` 71 → **72 枚**（逐枚 `rev-list` 核对），证据写进 `dispositions`（73 条）后 `--update-baseline` 走登记通道落盘；复跑 `dangsynth`/`dangaudit` **2 项 PASS**。

## §7 已知边界与待处置

- **N-137-A**：`/common/download` 与 `/common/download/resource` 未加独立档位（理由见 `EGRESS_LIMIT_EXEMPT`）——它们的外带量由库内记录决定、无"按 id 取全量数据集"语义；若要收紧，应先量这两条的真实调用密度再立项。
- **N-137-B**：harness 关闭内置 cron 后，**cron 调度本身**（每分钟触发、集群锁、轮次语义）不再被集成测试覆盖；它的判据落在 `scheduler` 单测与生产部署观测面上，不得把"测试不跑 cron"读成"cron 已验证"。
- **N-137-C**：b137 之前产生的历史外带下载**没有**审计行，不回溯补写（补写等于伪造时间线）；审计面从本批起完整。
- **N-137-D**：`oper_log` 中间件仍只记写方法——这是刻意口径（避免列表查询刷满审计），新增外带端点必须走 `egress_audit`，由反向形状锁在注册表层兜底。
