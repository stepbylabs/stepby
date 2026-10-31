# b142 质量批次 —— 「失败不得折叠成默认值」的全链路收口（增量轮）

> 轮次：**b142 增量轮**（每十轮一次全量的口径见 AGENTS《测试门禁全景》轮次节奏；本批只跑
> 产生变化 / 受影响面 + 收口必跑的静态与数据面判据，凭证见 §4；下一次全量在 b150）。
> 时间：2026-10-31（UTC）。HEAD 起点：根仓 `b41f0ff` / axum `baca8d5` / vue `e389124`（b140 收口轮 + b141 两枚提交）。
> 本批不新增门禁电池条目（仍 84 把），新增的是 Rust 单元锁 / 集成用例、vitest 用例与一个 deep-e2e 模块（M97）。

## §0 一句话

同一个缺陷形状在四个层面各长了一遍：**失败被默认值（0 / 空数组 / null / 空响应体 / `false`）
冒充成事实**。后端：Redis 启动回填三处把失败折成"已存在/无值"（**已吊销令牌可复活**）、
报表快照把 DB 失败折成"0 用户 0 消息"并照常推进订阅 `last_run_time`、响应缓存把读体失败折成
"200 + 空体"并缓存 60 秒、任务详情把 DB 故障折成"这条任务没有关联单据"。前端：验证码加载
失败被置成"后端关闭验证码"（隐藏输入框后必然登录失败）、命令面板搜索失败显示"未找到"、
公告详情失败显示"暂无数据"、数据规则角色下拉失败显示"没有角色"。全批按"**读失败必须留下
可观测的结局**"收口，并为每一处配"缺陷形状必须判否 / 合规形状必须放行"的活性判据；
公告详情另在真浏览器里新增 M97 锁整条链路（失败文案 / 不得空态 / 重试真的重发 / 恢复）。

## §1 立项与取证（HEAD 断面）

### 1.1 后端（四处）

| 站点 | HEAD 断面 | 用户/运维读到什么 |
| --- | --- | --- |
| `shared_store/redis_store.rs::bootstrap_from_db` ① | `EXISTS` 失败 `.unwrap_or(1)`（读成"键已存在"） | Redis 不可达时吊销键**永不补回** ⇒ 已吊销令牌重新可用（`shared_store/mod.rs` 分级的"复活"档） |
| 同上 ②③ | `SET` 结果 `let _: Result<(), _>` 丢弃；`pwd_ver` 的 `GET` `.unwrap_or(None)`、`SET` 同样丢弃 | 无论成败都打 `info!("Redis 启动回填完成")` ⇒ 运维据此认为共享态已恢复；旧口令版本继续放行 |
| `service/sys_report_service.rs` 快照族 | 三个 `snapshot_*` 返回 `Value`，所有聚合 `unwrap_or_default()` / `unwrap_or(0)`；`custom` 解析失败用 `unwrap_or_else` 折成空对象 | 一次 DB 抖动 ⇒ 报表"0 用户 0 消息"；订阅把空报表投递出去并推进 `last_run_time`（再也看不到这次失败） |
| `middleware/response_cache.rs` | `to_bytes(body, usize::MAX).await.unwrap_or_default()` | 下游响应流中断 ⇒ 客户端收到 **200 + 空响应体**，且这份空 200 被写进缓存 60s（后续请求复用同一份"空元数据"） |
| `service/sys_flow_service.rs::task_detail` | `self.doc_by_id(biz_id).await.ok()` | 一次 DB 超时/连接耗尽 ⇒ 界面显示"这条任务没有关联单据"（历史任务的单据其实还在） |

### 1.2 前端（四处）

| 站点 | HEAD 断面 | 用户读到什么 |
| --- | --- | --- |
| `views/login.vue` `getCode` catch | `captchaEnabled.value = false` | 验证码参数读取失败被显示成"后端关闭验证码"：输入框消失、无提示无重试；用户提交后后端仍要校验 ⇒ 必然失败且没有解释，且界面把防爆破关掉了 |
| `components/CommandPalette/index.vue` `runGlobalSearch` catch | `searchResults.value = []` | 全局搜索失败与"未找到相关内容"逐像素同形 |
| `layout/components/HeaderNotice/DetailView.vue` catch | `detail.value = null` | 公告详情请求失败显示「暂无数据」且无重试入口 |
| `views/system/dataRule/index.vue` `loadRoles` catch | 只写 DEV console | 生效角色下拉空白（= "系统里没有角色"），用户无法调整绑定也没有重试 |

### 1.3 判据面（本批新立的锁）

| 判据 | 位置 | 判什么 |
| --- | --- | --- |
| `bootstrap_failures_are_counted_and_reported` | `redis_store.rs` 同文件 `#[cfg(test)]` | `bootstrap_from_db` **代码行**里不得出现 `unwrap_or(1)` / `let _: Result<(), _>`，且必须含 `rev_failed += 1` / `ver_failed += 1` / 三类失败 WARN 文案 / `回填未完全成功` / `revocations_failed = rev_failed` / `pwd_versions_failed = ver_failed` |
| `bootstrap_detector_ignores_comments` + `bootstrap_failure_detector_is_falsifiable` | 同上 | 刀口只落代码（注释里的被禁形状不得判红）；HEAD 缺陷形状必须判否、合规形状必须放行 |
| `snapshot_helpers_never_fold_db_errors_into_zero` | `sys_report_service.rs` | 五个快照函数体内**含 `.await` 的语句**不得出现 `unwrap_or(0)` / `unwrap_or_default()` / `.ok()`（派生默认值与整数溢出兜底不误伤） |
| `generate_snapshot_propagates_every_branch` | 同上 | 三条分支必须真的 `?`，不是只把返回类型改宽 |
| `custom_config_parse_failure_is_not_folded` | 同上 | 必须点名 `error.report.config_json_invalid` 且不得用 `unwrap_or_else` 折成空对象 |
| `snapshot_fold_detector_is_falsifiable` | 同上 | 把 HEAD 的四种折叠形状喂给同一谓词必须全抓（含跨行链式调用） |
| `body_read_errors_are_never_folded_into_an_empty_cache_entry` | `response_cache.rs` | 中间件必须经 `read_full_body` 且失败转 `AppError::into_response()`；reader 自身必须返回 `Err(ServiceError::internal ..)`，两处均禁 `unwrap_or_default()` |
| `read_full_body_fails_loudly_when_stream_errors` | 同上 | 用真实错误流造断面：必须 `Err` 且 `code=500`、`message` 非空 |
| `empty_cache_fold_detector_is_falsifiable` | 同上 | HEAD 形状（`to_bytes(...).unwrap_or_default()`）必须被同一谓词判否 |
| `task_detail_only_downgrades_missing_doc_not_db_errors` | `sys_flow_service.rs` | 必须 `match self.doc_by_id(task.biz_id).await`、只在 `e.code == 404` 降级、其余 `return Err(e)`；代码行里不得 `.await.ok()`（注释不参与） |
| `missing_doc_downgrade_detector_is_falsifiable` | 同上 | HEAD 的 `.ok()` 形状必须被同一谓词判否 |
| `shared_store_bootstrap.rs` 两例（集成） | `integration_tests/` | ①清空两类键后回填必须恢复：blacklist 值 `"1"`、TTL ∈ 1..=600、pwd_ver 等于 DB 权威值；再调一次幂等（不改值、TTL 不被重置）②Redis 已有更新版本（99 > DB 42）时**不得降级**（回填方向判据） |
| `login.captcha.test.ts` 3 例 | vitest | 读取失败：验证码输入框仍在 + 失败条可见 + 可重试；重试成功后失败条消失；**提交闸**：uuid 缺失时不发 `/login`，uuid 就绪后照常提交（对照组） |
| `CommandPalette/index.test.ts` 改名 + 扩断言 | vitest | 搜索失败必须显式失败态（不得显示成「未找到」），重试可恢复 |
| `detailView.test.ts` 3 例 | vitest | 失败显示失败文案 + 重试入口、不得「暂无数据」；重试按最近一次 ID 重发；成功后失败态消失 |
| `dataRulePage.test.ts` +1 例 | vitest | 角色下拉失败可见失败条；重试成功后消失 |
| deep **M97**（`modules/noticeDetailFailure.mjs`，8 条 + 模块汇总） | e2e | 97.0 夹具创建 / 97.1 铃铛弹出层命中 / 97.2 **成功路径对照** / 97.3 关闭前置 / 97.4 失败注入 ⇒「加载失败」可见且**不得**「暂无数据」/ 97.5 重试**真的重发**详情请求 / 97.6 撤故障后恢复正文且失败态消失 / 97.7 夹具清理 |

## §2 修复（逐文件）

### 后端

1. `src/shared_store/redis_store.rs`
   - `EXISTS` 失败 ⇒ `warn!` + 按缺失（`0`）处理并尝试 `SETEX`（TTL 由 DB 权威行剩余有效期算出，重写幂等）；
   - `SET` / `pwd_ver` 的 `GET` / `SET` 失败逐项计数（`rev_failed` / `ver_failed`），首次失败打一条样例 WARN（键名是凭据派生值，**不落日志**）；
   - 末尾按结局分档：有失败 ⇒ `warn!(revocations_failed, pwd_versions_failed, "Redis 启动回填未完全成功…")`，全成功才 `info!("…完成")`。
2. `src/service/sys_report_service.rs`
   - `snapshot_login` / `snapshot_user` / `snapshot_msg` / `count_of` 全部改 `Result<_, ServiceError>`，聚合一律 `?`；
   - `generate_snapshot` 三分支 `?`；`custom` 解析失败 ⇒ WARN（带 `report_id`）+ `400 error.report.config_json_invalid`；
   - `snapshot_msg` 四个计数改为同构循环 `for status in [None, Some("0"), Some("1"), Some("2")]`，每个 `count(db).await?`（避免逐个手写四段折叠代码）。
   - 两个调用点（预览 / 订阅推送）原本就是 `?`，语义闭环：失败 ⇒ 预览 500 / 订阅不投递且 `last_run_time` 不前进。
3. `src/middleware/response_cache.rs`
   - 抽出 `read_full_body(body) -> Result<Vec<u8>, ServiceError>`：失败 WARN（只打错误、不打请求体/路径）+ `Err(ServiceError::internal)`；
   - 中间件读到 `Err` 直接 `AppError::from(e).into_response()`（统一错误契约），**不缓存、不返回半截 200**。
4. `src/service/sys_flow_service.rs`
   - `task_detail` 的单据读取改 `match`：`Ok` 内联 / `Err(e) if e.code == 404` 降级为 `None` / 其余 `return Err(e)`。
5. `src/integration_tests/shared_store_bootstrap.rs`（新建）+ `integration_tests/mod.rs` 注册
   - 两条端到端用例；用例自清理（键 + `sys_token_revocation` 行）。

### 前端

6. `src/views/login.vue` + `src/views/login.captcha.test.ts`（新建 3 例）
   - 新增 `captchaLoadFailed` 与失败条（`role="alert"` + 重试）；catch 保持 `captchaEnabled=true` 并清空 `codeUrl/uuid`；
   - `handleLogin` 首部闸：`captchaEnabled && !uuid` ⇒ 警告 + 重取验证码 + **不发** `/login`（避免注定失败的请求并累加后端失败计数）。
7. `src/components/CommandPalette/index.vue` + `index.test.ts`
   - 新增 `searchFailed` / `retrySearch()`；失败分支清空结果的同时置失败态；本地命中仍在展示时另给一条"全局搜索失败"横条（`role="alert"` + 重试）。
8. `src/layout/components/HeaderNotice/DetailView.vue` + `detailView.test.ts`（新建 3 例）
   - 抽 `fetchDetail(id)` / `reload()` / `lastId`；失败态 `el-empty`（`layout.headerNotice.detailLoadFailed` + 重试）排在「暂无数据」**之前**；关闭时复位失败态。
9. `src/views/system/dataRule/index.vue` + `dataRulePage.test.ts`（+1 例）
   - 新增 `rolesLoadFailed` / `rolesLoading` 与角色下拉下的失败条（`role="alert"` + 重试），`loadRoles` 失败置位、`finally` 收 loading。
10. i18n（zh-CN / en-US 各 3 键）：`layout.headerNotice.detailLoadFailed`、`commandPalette.searchFailed`、`dataRule.rolesLoadFailed`。
11. `tests/e2e/modules/noticeDetailFailure.mjs`（新建）+ `tests/e2e/deep-e2e.mjs`
    - 模块工厂注入 `record/log/CONFIG/checkConsoleErrors/sleep/dismissTour/clickButton/getApiToken`；`testFns` 增加 `97`，`--plan` 现派生 **97 模块 / 末段 91-97**。

## §3 判据与盘上变异（每条只红自己那条腿）

> 变异铁律：Rust 还原 = 内容逐字节相同（`diff -q`）+ **`touch` 到当下**（㉖）；前端还原 = `cp -p`
> 保留 mtime + `diff -q`；浏览器面变异必须**重建产物**再跑。下面日志全部留在 `/tmp/b142_*`。

| 变异 | 改回 HEAD 的哪一处 | 期望 | 实测 |
| --- | --- | --- | --- |
| M-B1 | `EXISTS` 改回 `.unwrap_or(1)`，并删掉 `rev_failed += 1` | `bootstrap_failures_are_counted_and_reported` 红 | **FAILED（1 failed / 0 passed）**，失败文案点名「不得 unwrap_or(1)」；还原后该模块 **3 passed**（`/tmp/b142_mut_b1.log`、`_b1_restore.log`） |
| M-B2 | `counts.push(q.count(db).await?)` → `.unwrap_or(0)` | `snapshot_helpers_never_fold_db_errors_into_zero` 红 | **FAILED**，点名 `snapshot_msg 命中 ["unwrap_or(0)"]`；还原后该模块 **23 passed**（`/tmp/b142_mut_b2.log`、`_b2_restore.log`） |
| M-B2b | `custom` 分支改回 `unwrap_or_else` 空对象兜底 | `custom_config_parse_failure_is_not_folded` 红 | **FAILED**；还原后 23 passed（`/tmp/b142_mut_b2b.log`） |
| M-B3 | `read_full_body` 的 `Err(ServiceError::internal…)` → `Ok(Vec::new())` | 形状锁 + 行为用例同时红 | **2 failed / 5 passed**（`body_read_errors…`、`read_full_body_fails_loudly…`）；还原后 **7 passed**（`/tmp/b142_mut_b3.log`、`_b3_restore.log`） |
| M-B4 | `task_detail` 的 `match` → `self.doc_by_id(..).await.ok()` | 形状锁红、其余 9 条绿 | **1 failed / 9 passed**；还原后 **10 passed**（`/tmp/b142_mut_b4.log`、`_b4_restore.log`） |
| M-F1 | `login.vue` catch 改回 `captchaEnabled.value = false` | 三条验证码用例全红 | **3 failed / 18 passed**（`/tmp/b142_mut_f1.log`） |
| M-F2 | 摘掉 `searchFailed.value = true` | 命令面板失败态用例红 | **1 failed / 20 passed**（`/tmp/b142_mut_f2.log`） |
| M-F3 | `DetailView` catch 只 `detail = null`（不置 `loadError`） | 两条详情失败态用例红 | **2 failed / 19 passed**（`/tmp/b142_mut_f3.log`） |
| M-F3b | 同上改回缺陷形状 + `npm run build:embedded` + 覆盖 `frontend-dist` | M97 的 97.4/97.5/97.6 红，97.0–97.3/97.7 绿 | **✅6 / ❌3**，97.4「失败文案=false / 无空态=false」、97.5「按下=false / 增量=0」、97.6「增量=0」；变异产物入口 `index-Bu1rmKCZ.js`，日志 `/tmp/b142_deep97_mut.log`；还原后重建 `index-Brp9OOhN.js` 并复跑 **9✅**（`/tmp/b142_deep97_restore.log`） |
| M-F4 | 摘掉 `rolesLoadFailed.value = true` | 角色下拉失败条用例红 | **1 failed / 20 passed**（`/tmp/b142_mut_f4.log`） |

**判据自身的两处自曝**（M97 首跑与二跑，均修判据不修产品）：

1. 97.1 首跑 `铃铛=false`：铃铛是 **hover 打开、click 取反**（`onNoticeEnter` 置 true / `toggleNotice` 取反），而 Playwright 的 `click` 先 hover 再按下 ⇒ 自己把自己关掉。改为 `.hover()` 后轮询 `.notice-item` 可见（`/tmp/b142_deep97.log`）。
2. 97.2 次跑抽屉 10s 不可见：`previewNotice` 先 `await markRead`，未读项随之重渲染，点击可能落进重渲染的缝。新增 `openDrawer()`（最多 3 次 `clickButton`，只认抽屉真的可见）（`/tmp/b142_deep97b.log`），第三跑 **9✅ / ❌0**（`/tmp/b142_deep97c.log`）。

## §4 增量轮测试凭证（权威读数取在最终字节上）

> **权威产物**：`stepby-axum/frontend-dist` 入口 `index-Brp9OOhN.js` / 162,183 字节（三次构建的入口分别是
> `index-BWOOL0qX.js`（初始）→ `index-Bu1rmKCZ.js`（M-F3b 变异）→ **`index-Brp9OOhN.js`（还原后最终）**）。
> 本批**是增量轮**：不整跑 84 把电池（未增删门禁，仍 84 把），按"本批变化 + 影响面 + 静态与数据面"取证；
> 下一次全量在 b150。所有浏览器面判据的段首预检都读到同一枚最终入口。

| 面 | 权威读数 | 凭证 |
| --- | --- | --- |
| 后端单测 | **1934 passed / 0 failed / 1 ignored**，206.49s，EXIT=0；相对 b141 的 1919 = **+15 / 消失 0**（按用例名集合做差逐条对上：`shared_store_bootstrap` 2 + `response_cache` 4 + `sys_flow_service` 2 + `sys_report_service` 4 + `redis_store` 3） | `/tmp/b142_libtest.log`、`/tmp/b142_names.txt` |
| 后端回填集成 | `integration_tests::shared_store_bootstrap::` **2 passed / 0 failed**（2.15s），夹具自清理 | `/tmp/b142_st_bootstrap.log` |
| Rust 静态 | `cargo fmt --all -- --check` EXIT=0；`clippy -j 4 --all-targets -- -D warnings` **0 warning** EXIT=0；`docgate` EXIT=0；`-p governance` **24** / `-p migration` **12** | `/tmp/b142_fmt2.log`、`/tmp/b142_clippy.log`、`/tmp/b142_docgate.log`、`/tmp/b142_gov.log`、`/tmp/b142_mig.log` |
| 前端单测 | **232 文件 / 2159 例**，EXIT=0，50.24s；相对 b141 的 230/2152 = **+2 文件 / +7 例**（新增 `login.captcha.test.ts` 3 + `detailView.test.ts` 3；`dataRulePage.test.ts` +1；`CommandPalette/index.test.ts` 改名+扩断言、例数不变） | `/tmp/b142_vitest_full.log`、`/tmp/b142_vitest_attr2.log` |
| 前端静态 | `vue-tsc --noEmit` **0 error**；`eslint .` EXIT=0；改动文件 `prettier --check` 全部通过；`perf-budget` **10/10**（首屏 433/480KB gzip、CSS 34.9/40、单 chunk 258.4/300、全部 JS 1889/1950、CSS 111.6/120、两枚哨兵 0） | `/tmp/b142_vuetsc1.log`、`/tmp/b142_eslint_full.log`、`/tmp/b142_prettier3.log`、`/tmp/b142_perfbudget.log` |
| main（受影响 5 功能 + F0） | **30 通过 / 0 失败 / 0 SKIP**（F0 1 + F91 3 + F101 13 + F132 6 + F148 3 + F14 4），会话 12:06–12:08Z，跑在 `index-Brp9OOhN.js` 上；**首跑 18/23（5 条红）**的原因已定性并修好：子集只跑了 `F13`（以 `stepby` 只读账号收尾）却漏掉 `F14`（F14 末尾才登回 admin）⇒ 后续页面落在 404 页；改跑 `--feature=14,91,101,132,148` 后 30/30（b123 ⑤ 的"子集必须覆盖会改变全局状态的恢复路径"同一条） | `/tmp/b142_main_subset.log`（首跑）、`/tmp/b142_main_subset2.log`、`/tmp/b142_main_f14.log` |
| deep（6 模块） | **86✅ / ❌0**：M22 16 / M25 25 / M35 13 / M91 14 / M92 9 / M97 9；M97 在**最终产物**上 9/9（`index-Brp9OOhN.js`），其余 5 模块同读该入口 | `/tmp/b142_deep_m22.log`、`_m25.log`、`_m35.log`、`_m91.log`、`_m92.log`、`/tmp/b142_deep97_restore.log` |
| a11y | **未跑（按影响面）**：本批未新增路由、未改任何可访问名，改动页 `/login`（不在 a11y 采集清单）与 `dataRule` / 公告抽屉 / 命令面板（均为既有可访问名，只加失败条）；a11y 全站断面仍是 b140 的 560/0 | — |
| action-inventory | **56 页 / 404 动作 / 覆盖 100% / backlog 44→40 / stateLocked 22 / 行内动作面 59/59**；56/56 页落定（最慢 `/monitor/server` 3356ms，通道=请求静默 56 / 时间兜底 0）；逐页 4 处差异全部是「点击证据 +1」（/system/file 8→9、/system/notice 11→12、/system/role 14→15、/system/user 17→18），控件结构零变化 | 门禁日志 `C:\Users\Jeff\AppData\Local\Temp\stepby-gates.log`（`actgate` 段） |
| 数据面 | `testdata` PASS、`dbstate` **CRIT 0 / WARN 0 / INFO 4**（66 表；INFO 均为种子/保留期边界，逐条有解释）；`clickfail --gate` EXIT=0（读 b140 全量断面：deep 5 失败 / 1 未救回已登记、main 1 失败 / 0 未救回，未登记 **0**） | `/tmp/b142_gates_db.log`、`/tmp/b142_dbstate.log`、`/tmp/b142_clickfail.log` |
| 日志判据 | `backendlog` / `operlog` **诚实 UNRUN（EXIT=2）**：判定窗口 11:50:07–12:28:00Z 与最近一次全量轮 07:42:54–08:28:55Z **不相交**，窗口内只有分段轮流量（M91-M92 12:15:06–12:15:37Z）⇒ 本轮不作数，文案点名"跑一轮**全量** deep-e2e（分段轮不算）"。窗口内读数：backendlog 421 条 / WARN 7（全登记）/ 非 tracing 0 / 停顿 0；operlog 36 操作 / 失败 2（全登记） | `/tmp/b142_backendlog.log`、`/tmp/b142_operlog.log` |
| 静态 / 文档面 | **PASS 27 / FAIL 0 / UNRUN 0**（mdtable / headingsynth / heading / recover / assertscan / flagdisc / nclaim / pcdisc / eolsynth / eolcheck / plansynth / plan / viewsynth / viewreach / placeholder / placeholderbg / dialectsynth / dialect / cfgstruct / cfgstructsynth / helmvalues / helmvaluessynth / senitsynth / sensit / tsexport / linkaudit）+ **PASS 12 / FAIL 0 / UNRUN 0**（cfgparity / cfgparitygate / pgscan / tz / prodsynth / hygsynth / ifletsynth / hygqualified / rusthyg / iflet / tenant） | `/tmp/b142_gates_static1.log`、`/tmp/b142_gates_static2.log` |

**未跑的面与理由**：main 157 功能 / deep 97 模块 / a11y 56 路由的全量断面按轮次节奏留待 b150；
`endpcov` / `storm` 本批未跑（未增删端点、未改出网面，且无本轮全量断面；它们读 b140 全量数据集的
旁证已由 b141 提供）。`clickfail` 读上次全量断面，只作"本批改动没有改变这些面"的旁证（⑩ / ⑲）。
`tenant --full --gate` 在静态面内（PASS，结论未变 ⇒ 报告保持原样，采集面本批无新文件）。
**M-F3b 的浏览器级变异日志**：`/tmp/b142_deep97_mut.log`（见 §3 表）。

## §5 提交面闭环（㊲）

起点：axum `baca8d5`（b140）/ vue `e389124`（b141）/ 根仓 `b41f0ff`（b141 补记）。每仓提交前跑
`TB=$(git write-tree)`，提交后用 `git rev-parse HEAD^{tree}` 与 `TB` 逐字符对账：

| 仓库 | 提交 | 提交前 `write-tree` | 提交后 `HEAD^{tree}` | 结论 |
| --- | --- | --- | --- | --- |
| `stepby-axum` | `3ea2461` | `cccb2f510183d30fd8e6fb456f893c7d62cbea7f` | `cccb2f510183d30fd8e6fb456f893c7d62cbea7f` | **逐字符相同** ⇒ 6 文件（5 改 1 新）/ +573 −52；Rust 仓无钩子。提交后重建 exe（源码 mtime 因变异还原变新）并重启 `:8080`（PID 7700），`build-freshness` 通过 |
| `stepby-vue` | `26f49d0` | `4e0ee47f935c687112aa10d3f1985919263e8535` | `4e0ee47f935c687112aa10d3f1985919263e8535` | **逐字符相同** ⇒ 16 文件（3 新）/ +807 −10；`eslint --fix` + `prettier --write` 预跑后树哈希前后一致 ⇒ 钩子一字未改，§4 浏览器断言的最终产物 `index-Brp9OOhN.js` 就是本轮提交的字节；提交后复跑 `build-freshness` 仍为 `✅ 产物新鲜且服务即产物` |
| 根仓（文档 + 子仓指针） | `fd5e49b` | `1781023a83a9b9efed016f50d7f16e44e0751e44` | `1781023a83a9b9efed016f50d7f16e44e0751e44` | **逐字符相同** ⇒ 6 文件（AGENTS / TESTING / 基线 JSON / 新台账 + axum/vue 两个指针 `3ea2461` / `26f49d0`） |
| 根仓（补记 1） | `8139e65` | `840e62b5402803684a74104447c4ab6cccc94dfe` | `840e62b5402803684a74104447c4ab6cccc94dfe` | **逐字符相同** ⇒ 台账 §5/§6 + 悬挂审计基线（`dispositions` 81 条、`archived` 80 枚） |
| 根仓（补记 2） | `2f8cf01` | `f365c5961beaf01e92dd9eb7d9402fd361e9d1b6` | `f365c5961beaf01e92dd9eb7d9402fd361e9d1b6` | **逐字符相同** ⇒ 台账 §5 补记 1 的树哈希行 |

`stepby-vue` 的勾子在暂存前已手工跑过（`prettier --write` 全量改动文件 + `eslint .`），实测 lint-staged
跑完后暂存树哈希不变（`4e0ee47…` → `4e0ee47…`）。本批补记提交（含台账 §5/§6 与悬挂审计基线）
的树哈希见 §6 末行。

## §6 悬挂提交审计

- 提交后复跑 `dangling_audit.py`：根仓 0 / `stepby-axum` 0 / `stepby-vue` **2 枚**——一枚是已登记的
  归档提交 `b4cf85f`，另一枚是 `stepby-vue` 提交 `26f49d0` 时 pre-commit 钩子留下的备份
  `e46ac21aaf9b2c57edc0ff4b2512606fa765b2a8`（`WIP on main` 形状）。
- 定性：`^{tree}` = `4e0ee47f935c687112aa10d3f1985919263e8535` 与提交后 `HEAD^{tree}` **逐字符相同**，
  `git diff --name-only e46ac21 HEAD` = **0 文件** ⇒ 结构上未携带任何未提交内容（比 b86 §12 的分层回查
  便宜得多，因为它比的是树不是行）。
- 归档：`git commit-tree HEAD^{tree} -p ef3150d -p e46ac21 -m "archive: e46ac21 b142 lint-staged backup"`，
  新 tip `2925b191f417ed2ad151f8c96bdd2748a641bebe`，`refs/archive/lint-staged-backups` 前移。
- 证据写进 `dispositions`（80 → **81** 条，自足、无跨条目指代）；`--update-baseline` 打
  `ℹ 归档事实待登记：stepby-vue 1 枚 ⇒ 由 archived 段的自动并集写入`，`archived` 79 → **80**。
- 最终审计：根仓 0 / `stepby-axum` 0 / `stepby-vue` 1（`b4cf85f` = 已登记的归档提交），
  `✅ 无新增不可达提交`（`/tmp/b142_dang_final.log`）。全程只读（不带 `--lost-found`），
  **未做任何不可逆清理**（`git gc --prune` 禁止，b86 N-5 留人工裁定）。
- 补记提交：`8139e65`（树哈希 `840e62b…`，与提交前 `git write-tree` 逐字符相同）。

## §7 待处置 / 已知局限

| 编号 | 事项 | 说明 |
| --- | --- | --- |
| N-142-A | `RedisStore` 的"写失败"分支没有端到端断面 | `RedisStore` 持有 `ConnectionManager`，没有注入点，构造"Redis 拒绝写入"需要依赖注入改造。本批用两条腿覆盖：形状锁钉住"失败必须计数 + 分档 WARN"，集成用例钉住"成功路径真的回填 + 不降级"；两者互补，但"失败→计数"这一跳没有运行时用例。若后续引入可注入连接，应补一条集成用例。 |
| N-142-B | a11y 未跑 | 本批未新增路由/未改可访问名；`/login` 不在 a11y 采集清单。按"只跑变化 + 影响面"（轮次节奏），留待 b150 全量轮连同新增失败条一起复核。 |
| N-142-C | 失败注入用业务码 500 而不是 HTTP 500 | M97 用 `page.route` 返回 `{code:500,msg:...}`（HTTP 200），避免 Chromium 把真实 500 记为 `Failed to load resource` console 噪声（b83 同口径）。它验的是前端对"业务失败"的展示，HTTP 失败由拦截器统一处理（F149 已覆盖）。 |
| N-142-D | `CommandPalette` 既有测试的 `el-button` stub 增强 | 新增失败条的重试按钮需要点击事件；stub 从纯 `<button>` 改为透传 `$emit('click')`，属测试夹具修正（不是产品改动）。 |

---

**本批新增/修改的判据计数**（由工具/runner 自打，不手抄）：libtest +15；vitest +7 例（+2 文件）；
deep 注册表 96 → **97 模块**（新增 M97 8 条判据 + 模块汇总行），下一次全量轮预期 **1421** = 1412 + 9；
main 注册表 157 不变。
