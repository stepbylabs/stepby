# b143 质量批次 —— 「边界层错误契约」与「HTML 200 不得冒充成功」（增量轮）

> 轮次：**b143 增量轮**（每十轮一次全量的口径见 AGENTS《测试门禁全景》轮次节奏；本批只跑
> 产生变化 / 受影响面 + 收口必跑的静态与数据面判据，凭证见 §4；下一次全量在 b150）。
> 时间：2026-11-01（本地，UTC 2026-10-31 下午）。HEAD 起点：根仓 `7bf2e2d` / axum `3ea2461` / vue `26f49d0`。
> 本批不新增门禁电池条目（仍 84 把），新增的是 Rust 单元锁 / 集成用例、vitest 用例与两处 e2e 判据。

## §0 一句话

请求在**进入业务层之前**被拒绝时，服务端用 axum 默认的 `text/plain` 英文内部措辞回答
（`Failed to deserialize query string: pageNum: invalid digit found in string`），而同源嵌入部署的
根挂载点兜底又把**任何**未匹配路径 / 方法不匹配回成 `index.html` + 200；前端拦截器用
`data.code || 200` 把整段 HTML 字符串读成「成功但空数据」。全批按「**边界层拒绝必须是同一个
可观测契约、失败不得被成功形状冒充**」收口：后端新增提取器契约中间件与「导航 vs API」兜底分派，
前端新增 HTML 200 守卫，租户缓存回填的静默失败补 WARN；判据覆盖 3 条路由契约集成、8 条中间件
单测、1 条租户缓存形状锁、4 条拦截器单测、F24 的 XHR 对照组与 M97 的 HTML 200 注入用例。

## §1 立项与取证（HEAD 断面）

### 1.1 后端提取器拒绝绕过 C.8

HEAD 的 `Query` / `Path` / `Json` / `Form` / `Multipart` 拒绝没有统一出口：
`ValidatedJson` / `ValidatedQuery` 只覆盖带 garde 的 DTO，SSO `token` 端点单独包了
`FormRejection`，其余提取器拒绝直接落 axum 默认 `text/plain`。判据侧的证据不是「读起来像」，
而是**把契约层摘掉后真跑一次**：

- `middleware/extractor_contract` 的层被摘掉时，集成用例在
  `integration_tests/http_contract.rs:88` 失败并打印真实响应：
  `content-type="text/plain; charset=utf-8"`，正文
  `Failed to deserialize query string: pageNum: invalid digit found in string`。
- 同一形态还覆盖 415（缺 `Content-Type`）、413（超 `DefaultBodyLimit`）、422（JSON 数据类型不符）
  与 multipart 缺 boundary（400）。

### 1.2 同源嵌入兜底的「HTML 200 冒充成功」

`router::build_app` 在 `embedded_mode` 下的根挂载点原先写的是**无条件**
`app.fallback(embedded_assets::serve_spa)` 与 `method_not_allowed_fallback(serve_spa)`：
`GET /system/__nope__`（XHR）与 `PATCH /system/user/list` 都拿到 `index.html` + 200。
同一份 `api_not_found_fallback` 在 `Router::nest` 的前缀下一直是 JSON 404——只有同源部署的
根挂载点没接上（「写了没接线」的第二面）。盘上变异 A 把分派改回无条件 `serve_spa` 后，
集成用例在 `http_contract.rs:265` 失败，文案点名「XHR 请求未知路径不得再拿到 HTML 200」。

### 1.3 前端把 HTML 字符串读成成功

`src/utils/request.ts` 的成功拦截器先取 `const code = data.code || 200`，而 axios 把 HTML
响应体交给下行时 `data` 是**字符串**：`data.code` 读出 `undefined` ⇒ `code` 恒为 200，
调用方按「成功但空数据」渲染（`response.rows` 读出 `undefined`）。盘上变异 D 摘掉新守卫后，
`request.htmlResponse.test.ts` 的两条 HTML 判据同时红，而 JSON 成功与 blob 下载两条对照组保持绿
（证明守卫不是「把一切都拒掉」）。

### 1.4 租户解析缓存回填静默失败

`sys_tenant_service::redis_setex` 与 `sys_tenant_domain_service::redis_setex` 在 HEAD 都是
`let _ = self.store.set_ex(...).await`：**不阻断业务是对的**（cache-aside，下次请求回源 DB），
但存储故障时全站每次租户解析都回源，日志与指标一个字都没有。盘上变异 C 还原该形态后，
`tenant_cache_backfills_must_leave_a_trace` 在 `sys_tenant_service.rs:3021` 红。

## §2 修复（逐文件）

### 后端

- `src/common/response.rs`：新增 `status_error(status, msg)`——HTTP 状态与 `body.code` 恒等、
  msg 本地化、**在请求作用域内附带 `trace_id`**（与响应头 `X-Request-Id` 同源同值，b124 口径）；
  `transport_error` 保留为语义别名，既有 408/414/431/404 调用点不破坏。
- `src/middleware/extractor_contract.rs`（新）：全局中间件把 **400 / 413 / 415 / 422 且
  `Content-Type: text/plain`** 的响应改写为同一 JSON 契约；413/415 使用各自文案，其余用
  `error.common.parse_failed`；原拒绝体有界读完丢弃（读失败也留 debug 痕迹，不静默）。
  刻意不改写 404/405：静态资源缺失是资产语义，路由级 404/405 已由 router 兜底产出 JSON。
- `src/router/mod.rs`：拆出 `build_app_with_embedded_mode(state, embedded_mode)`（`build_app`
  仍从 `is_embedded_mode()` 解析后调用同一实现，集成测试可显式指定档位）；
  嵌入模式根挂载点改为 `spa_or_api_not_found`（导航 → SPA；真实静态资源 → 照发；其余 → JSON 404）
  与 `spa_or_method_not_allowed`（导航 → SPA；XHR/API → JSON 405）；分离模式补
  `api_method_not_allowed`，405 不再随档位变成 `text/plain`；提取器契约层挂在 request_id 之内、
  全部路由之外。
- `src/embedded_assets.rs`：`serve_spa` 只服务**真实存在的静态资源**与 `index.html`；
  新增 `try_serve_asset(&str) -> Option<Response>`，被安全策略拒绝的 sourcemap 类资源返回
  `Some(404)`，文件不存在返回 `None` 交回调用方；删除 `serve_embedded` / `serve_from_fs` 两份旧实现。
- `src/middleware/spa_fallback.rs`：`is_browser_navigation` 提升为 `pub(crate)`，router 兜底与
  既有 SPA 中间件**共用同一判据**（否则「导航拿到 JSON、XHR 拿到 HTML」会同时存在）。
- `locales/zh-CN.yml`、`locales/en-US.yml`：新增 `error.common.method_not_allowed` /
  `payload_too_large` / `unsupported_media_type` 三键（两语种同键）。
- `src/service/sys_tenant_service.rs`、`src/service/sys_tenant_domain_service.rs`：
  缓存回填失败改 `if let Err(e)` + 分档 WARN（写明「下次请求回源 DB，不影响正确性」）；
  同文件新增 `tenant_cache_backfills_must_leave_a_trace`，按**函数体**读取，注释里的
  `let _ =` 不参与判定，并含合成双向与采集面缺失必红。

### 前端

- `src/utils/request.ts`：成功拦截器在 blob/arraybuffer 分流之后、`code === 401` 之前，
  对 `content-type` 含 `text/html` 的 2xx 响应 `errorHub.report` + `reject`，文案走
  `common.unexpectedResponse`，追踪号取 `pickTraceId`（取不到不得凭空造）。
- `src/i18n/locales/{zh-CN,en-US}/common.ts`：新增 `unexpectedResponse` 两语种文案。
- `src/utils/request.htmlResponse.test.ts`（新）：4 例——HTML 200 必拒且提示带追踪号、
  无追踪号不得造 ID、正常 JSON 200 必须照常成功、blob + `text/html` 下载通道不得被拦。
- `tests/e2e/main.mjs` F24：SPA fallback 判据显式声明**导航语义**，并新增对照组
  「同一未知路径的 XHR 必须拿到 JSON 404（`body.code=404`）」；综合断言从 6 项变 7 项。
- `tests/e2e/modules/noticeDetailFailure.mjs` M97：新增 97.6——`page.route` 把详情响应换成
  一整张 HTML 200，断言抽屉落失败态、用户可见提示命中、不得出现「暂无数据」、页面不卸载；
  原 97.6/97.7 顺延为 97.7/97.8。

## §3 判据与盘上变异（每条只红自己那条腿）

### 3.1 新判据

| 层 | 判据 | 覆盖 |
| --- | --- | --- |
| 后端单测 | `middleware::extractor_contract::tests` 8 条 | Query / Path / 畸形 JSON / JSON 数据 422 / 缺 Content-Type 415 / 超限 413 / 200 text-plain 放行 / 404 text-plain 放行 + 非拒绝状态不改写 |
| 后端集成 | `integration_tests::http_contract` 3 条 | 真实提取器链 5 种拒绝；分离模式 404/405；嵌入模式导航 vs XHR 四向 + 真实静态资源 |
| 后端单测 | `tenant_cache_backfills_must_leave_a_trace` 1 条 | 两个租户服务的 `redis_setex` 函数体；合成缺陷必抓、合规不误报、采集面缺失必红 |
| 前端单测 | `request.htmlResponse.test.ts` 4 条 | HTML 200 必拒 / 不造追踪号 / JSON 对照组 / blob 对照组 |
| main | F24 新增 1 条 | 未知路径 XHR ⇒ 404 + `application/json` + `body.code=404`；导航仍拿 index.html |
| deep | M97 新增 1 条 | HTML 200 注入 ⇒ 失败态 + 可见提示 + 无空态 + 页面存活 |

### 3.2 盘上变异（A–D 各自只红自己那条腿）

| 变异 | 刀口 | 结果 | 还原 |
| --- | --- | --- | --- |
| A | `spa_or_api_not_found` 改回无条件 `serve_spa` | 集成用例在 `http_contract.rs:265` 红：「XHR 请求未知路径不得再拿到 HTML 200」 | `diff -q` 逐字节相同 + `touch` 到当下 |
| B | 摘掉 `extractor_contract` 层 | 集成用例在 `http_contract.rs:88` 红：content-type `text/plain`、正文为 axum 英文措辞；**同时中间件单测 8/8 保持绿** ⇒ 接线腿与实现腿独立 | 同上 |
| C | 租户 `redis_setex` 改回 `let _ =` | `tenant_cache_backfills_must_leave_a_trace` 在 `sys_tenant_service.rs:3021` 红：缓存回填失败不得被 `let _ =` 静默吞掉 | 同上 |
| D | 摘掉前端 HTML 200 守卫 | `request.htmlResponse.test.ts` 两红两绿：两条 HTML 判据红，JSON 与 blob 对照组绿 | `cp -p` 保留 mtime，`diff -q` 逐字节相同 |

### 3.3 判据自身的两处收口

- **`rusthyg` 先抓到了本批自己**：契约中间件初版写 `let _ = axum::body::to_bytes(...).await`，
  `rust_hygiene_scan` 的 `silent_ok` 当场命中（`scan_out.txt` 点名该行）。修法不是登记豁免，
  而是改成 `if let Err(e) = … { tracing::debug!(…) }`——丢弃拒绝体时的读失败同样要留痕。
- **变异 B 的独立性由「单测仍绿、集成红」两向作证**：只删全局层的接线时，单测仍在自己组装的
  迷你 Router 上通过；如果只跑单测，就会把「写了没接线」判成绿（AGENTS ⑬/⑮ 的同族）。

## §4 增量轮测试凭证（权威读数取在最终字节上）

| 判据面 | 读数 | 凭证 |
| --- | --- | --- |
| 后端 `fmt` | EXIT=0 | `cargo fmt --all -- --check` |
| 后端 `clippy` | EXIT=0（0 warning） | `cargo clippy -j 4 --all-targets -- -D warnings` |
| 后端 `docgate` | EXIT=0（1m34s） | `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` |
| 后端 `libtest` | **1946 passed / 1 ignored / 0 failed**，242.88s | `/tmp/b143_libtest.log`；相对 b142 的 1934 **+12 / 消失 0**，按用例名集合做差 = `extractor_contract` 8 + `http_contract` 3 + `tenant_cache_backfills_must_leave_a_trace` 1 |
| 前端 `vitest` | **233 文件 / 2163 例**，49.43s | `/tmp/b143_vitest.log`；相对 b142 的 232/2159 **+1 文件 / +4 例** = 新增 `request.htmlResponse.test.ts` |
| 前端 `vue-tsc` | EXIT=0 | `/tmp/b143_vuetsc.log` |
| 前端 `eslint .` | EXIT=0 | `/tmp/b143_eslint.log` |
| 前端 `prettier` | 6 个改动文件 unchanged | `/tmp/b143_prettier.log` |
| main F24 | **9/9 通过 / 0 失败**（含 F0 注册表自检） | `/tmp/b143_main_f24.log`；入口 `index-CCrtSjnA.js` / 162,183 字节 |
| main 受影响 5 功能（33/142/149/152/153） | **42/42 通过 / 0 失败** | `/tmp/b143_main_subset.log` |
| deep 定点 M97 | **10✅ / ❌0 / SKIP 0**，16.7s | `/tmp/b143_deep_m97.log`；97.6 读数 `增量=1 / 失败态=true / 无空态=true / 提示命中=true / 页面存活=true` |
| 产物新鲜度 | 通过 | `index-CCrtSjnA.js` / 162,183 字节 — 新鲜且与服务一致（重启后复跑） |
| `perf-budget` | **10/10**（自检 23/23） | 首屏 JS **433.1/480KB(gzip)**、CSS **34.9/40**、全部 JS **1889.1/1950**、单 chunk **258.4/300**、全部 CSS **111.6/120**、单图 **126.4/140**、两枚哨兵 0 |
| 静态门禁（15 把） | PASS 15 / FAIL 0 / UNRUN 0 | `assertscan` / `placeholderbg` / `flagdisc` / `eolcheck` / `dangsynth` / `dangaudit` / `perfbudgetsynth` / `perfbudget` / `prodsynth` / `hygsynth` / `ifletsynth` / `hygqualified` / `rusthyg` / `iflet` / `tenant`（**543 文件 / 候选 8 / 基线差集 0**，本轮 `extractor_contract.rs` / `http_contract.rs` 进采集面） |
| 文档面门禁（11 把） | PASS 11 / FAIL 0 / UNRUN 0 | `mdtable` / `headingsynth` / `heading` / `docnumsynth` / `docnum` / `recover` / `assertscan` / `flagdisc` / `nclaimsynth` / `nclaim` / `pcdisc`；**`mdtable` 首轮红在本批自己写的表格上**——AGENTS 的 deep 行里失败注入三档的竖线少转义一处（单元格内裸竖线撑破列），补转义后复跑 PASS |
| 数据面门禁（4 把） | PASS 4 / FAIL 0 / UNRUN 0 | `tzaudit` / `testdatasynth` / `dbstate` / `testdata` |
| `backendlog` | **诚实 UNRUN（EXIT=2）** | 窗口 `16:33–16:40Z`；窗口内 144 条（INFO 138 / WARN 6）、WARN/ERROR 扫描 6 / 已登记 6 / **未登记 0** / 非 tracing 行 0 / 停顿 0；与最近全量 deep 窗口不相交 ⇒ 按 ㊱ 本轮不作数（未命中 14 条属窗口选错，不得退役） |
| `operlog` | **诚实 UNRUN（EXIT=2）** | 同窗口 7 条操作 / 失败 1 / 已登记 1 / **未登记 0**；同样因窗口不相交不作数（允许表未命中 82 属窗口选错） |

**未跑项与理由**（轮次节奏「只跑变化 + 影响面」）：

- `a11y`：本批未新增路由、未改任何可访问名；前端只加请求层守卫与一条 toast 文案，模板零改动。
- `actgate`：未增删页面控件；`clickfail`：本批两套件均为分段轮，无同批全量断面，按 ⑲ 不拿单路冒充。
- 全量 main / deep / a11y：下一次全量轮 b150 重跑；本批 main 断言总数仍取 b140 的 1387，
  新增 F24 一条 ⇒ 下一次全量轮预期 **1388**；deep 注册表 97、M97 由 9 行变 10 行 ⇒
  下一次全量轮预期 **1422**（1412 + 9 + 1）。

**环境说明**：`:8080` 由本仓 `target/debug/stepby-axum.exe` 承载（PID 2708，重启后
`/health` 就绪）；前端产物 `index-CCrtSjnA.js` 在 e2e 前同步进 `stepby-axum/frontend-dist/`，
`build-freshness` 在重启后复跑通过。

## §5 提交面闭环（㊲）

- 提交前先跑钩子要做的事：`stepby-vue` 对 6 个改动文件跑 `eslint --fix` + `prettier --write`
  （输出全部 `unchanged`），随后提交时钩子又真跑了一遍 lint-staged（`eslint --fix` /
  `prettier --write` 均成功），**树哈希证明它一字未改**；`stepby-axum` 无活动钩子，
  `cargo fmt --all -- --check` EXIT=0；根仓无钩子。前端产物 `index-CCrtSjnA.js` / 162,183 字节、
  后端 exe 均在提交前的最终字节上跑完 §4 权威读数。
- 三仓 `git write-tree`（提交前）与提交后 `HEAD^{tree}` 逐字符相同：

| 仓 | 提交 | 提交信息 | 提交前 `write-tree` | 提交后 `HEAD^{tree}` |
| --- | --- | --- | --- | --- |
| stepby-axum | `0e426a0` | fix(backend): b143 边界层拒绝统一 JSON 契约，嵌入兜底按导航分派 | `4dd40b9ea91bd8768c584fe2bb537f95603609d5` | `4dd40b9ea91bd8768c584fe2bb537f95603609d5` |
| stepby-vue | `9f2c2e2` | fix(frontend): b143 HTML 200 不得冒充成功，未知路径 XHR 必须拿到 JSON 404 | `77ee13ed66a015c51b101e8b30480a44ff6b09f4` | `77ee13ed66a015c51b101e8b30480a44ff6b09f4` |
| 根仓 | `687b621` | docs(quality): b143 边界层错误契约与 HTML 200 拒收（台账 + 基线） | `bb399a61a7881ad2463781f9bff95bc322cdfc75` | `bb399a61a7881ad2463781f9bff95bc322cdfc75` |

- lint-staged 备份 `24941b1bb43a608c1486d02be41310b4ec380dfe` 的 `^{tree}` 与提交前后树哈希
  **逐字符相同**，`git diff --name-only 24941b1 HEAD` 为 **0 文件** ⇒ 结构上未携带任何未提交内容。
  已按 ㉙ 归档：`git commit-tree 77ee13ed… -p 2925b191… -p 24941b1…` 生成归档 tip
  `c10620f57029befb4f6ea63fa932431595c3cfdc`，`refs/archive/lint-staged-backups` 前移，
  `archived` 80 → **81 枚**（逐枚 `rev-list` 核对）。
- 本补记提交 `5ac43b8` 的提交前 `write-tree` 与提交后 `HEAD^{tree}` 同为
  `fecaa787fc0d406eb0273caebd1a1dc156969971`。补记自身的树哈希无法写进自身，故此处只作校验、
  不再回填——**收口链的终点是"最后一次提交的树哈希已由提交前后两次计算证明相等"**，
  而不是把数字无限追写下去。

## §6 悬挂提交审计

- `python scripts/dangling_audit.py`（三仓只读）终值：根仓 **0 枚**、axum **0 枚**、
  vue **1 枚**（`b4cf85f`，已登记的 `archive: 7d27dcb b119 lint-staged backup`）；
  `✅ 无新增不可达提交 ⇒ 不需要重做 b86 §12 那套内容回查`。
- 本轮新增备份的定性证据写进 `docs/optimization/dangling-audit-baseline.json` 的
  `dispositions`（81 → **82 条**，键为完整 40 位 SHA），`--update-baseline` 走归档事实自动并集
  落入 `archived` 段后复跑 EXIT=0。全程只读（未用 `--lost-found`），未做任何不可逆清理。

## §7 待处置 / 已知局限

| 编号 | 事项 | 说明 |
| --- | --- | --- |
| N-143-A | JSON 405 不携带 `Allow` 头 | `method_not_allowed_fallback` 的签名拿不到「该路径允许哪些方法」，本批优先保证 JSON 契约与状态码；RFC 9110 的 `Allow` 建议留待「按路由表反查方法集」的实现（需要拿到 axum 的 MethodRouter 内部信息或自建路由索引）。 |
| N-143-B | 提取器契约按「状态 + text/plain」匹配，不区分来源 | 因此 `/swagger-ui-static` 的 400（路径穿越文件名）也会被改写成 JSON。取「资产语义」还是「API 契约」目前以状态码族为准；若后续要给 swagger 静态面保留纯文本，应给它单独的出口而不是放宽中间件。 |
| N-143-C | 413 只在迷你 Router 的 8 字节上限上覆盖 | 真实路由的 10MB 上限与迷你 Router 走同一中间件分支，差别只在阈值数值；用真实 10MB 请求体做集成会显著增加测试成本，按「分支同一实现」登记。 |
| N-143-D | HTML 200 判据只认 `content-type` 含 `text/html` | 网关返回 `application/xhtml+xml`、或根本没有 content-type 的 HTML 不在本判据面内；判据刻意取窄以避免误伤合法下载与文本接口。 |
| N-143-E | a11y / actgate / clickfail / 全量 main/deep 未跑 | 见 §4 未跑项与理由；下一次全量轮 b150 统一复核。 |
| N-143-F | `backendlog` / `operlog` 本轮为 UNRUN | 分段轮窗口与最近一次全量 deep 窗口不相交。窗口内未登记 0、非 tracing 0、停顿 0；两把允许表的「未命中」按 ㊱ 不退役。 |
| N-143-G | M97 的提示采样会把上一档的 toast 一并收集 | 97.6 在业务失败档之后立即执行，采样窗口内仍能看到上一档的「e2e97 注入的业务失败」；判据要求「HTML 文案必须命中」，因此旧 toast 不会造成假绿，但凭证里会出现两段文案。若后续要更干净的断面，可在注入前等 `.el-message` 清空。 |

---

**本批新增/修改的判据计数**（由工具/runner 自打，不手抄）：libtest **+12**；vitest **+1 文件 / +4 例**；
main 注册表 157 不变、F24 +1 条；deep 注册表 97 模块不变、M97 +1 条；门禁电池仍 84 把。
