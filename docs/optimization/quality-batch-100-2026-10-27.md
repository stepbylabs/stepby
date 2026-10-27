# 批一百（b100）质量收口 —— 实时通知链路 + 前端产物安全面（2026-10-27）

> 本批四个立项，全部有实测取证：前端产物里的 sourcemap 可被匿名下载（同时产物目录
> 积了 3 份入口 chunk / 83MB）；公告「实时推送」在前后端都写了消费方而**没有任何生产者**；
> WebSocket 连接在 JWT 过期后继续存活并接收定向消息；前端 WS 的「连接/重连」在
> CONNECTING 窗口与陈旧 socket 事件上会开出第二条连接，欢迎消息还靠**翻译文案**识别。

## 0. 结论表

| 编号 | 等级 | 问题（一句话） | 落法 | 凭证 |
|---|---|---|---|---|
| N-100-1 | 高 | `frontend-dist` 里的 `.map` 由 rust-embed 原样对外服务，匿名可下载完整前端源码；目录合并式拷贝使旧 hash chunk 永久累积（实测 3 份入口 chunk / 83MB / 5 个 map ≈60MB） | embedded 构建 `sourcemap:false`；新增 `sync-embedded.mjs`（镜像语义 + 0 map + 入口自证）；后端 `is_denied_public_asset` 拒绝 `.map`（双模式） | 运行时：入口 chunk 正常 200，紧邻同名 `.map`（文件真实存在）**404**；同步后 83MB→8.2MB、1 份入口 chunk、0 map |
| N-100-2 | 中 | 公告发布/下架/删除没有任何 WS 生产者（`state.broadcast()` 全仓 0 调用点），前端 `notification` 订阅 `notice` 却永远收不到，铃铛只能等重连才刷新 | `broadcast_to_tenant`（连接登记租户，按 `claims.tid` 过滤）+ 服务层在 add/状态迁移/删除后推送 `published/updated/closed/deleted`；前端按 `action` 分流 | 运行时探针：发布→`published`（noticeId 700）、删除→`deleted`、列表零残留；集成测试覆盖同租户收到/他租户收不到（双向） |
| N-100-3 | 中 | WS 握手只验一次 token：过期后连接继续存活并接收 `forceLogout`/`taskProgress` 等定向消息 | 握手把 `exp` 带入会话，`select!` 加到期定时器；到点先发 `system{kind:"sessionExpired"}` 再 Close；前端收到后禁止自动重连（不用过期令牌打握手） | 集成测试：1 秒有效期 token，5 秒内收到 `sessionExpired` + Close；纯函数边界 4 条；前端「不重连」单测 |
| N-100-4 | 中 | 前端 WS：`connect()` 只挡 OPEN（CONNECTING 期间再调会开第二条 socket）；陈旧 socket 的异步 `onclose` 会多排一次重连；`startHeartbeat` 覆盖定时器句柄导致旧 interval 泄漏；欢迎消息按本地化文案过滤 | socket 身份校验（`this.ws !== socket` 一律丢弃）+ CONNECTING 防重入 + 心跳先清后退；欢迎/过期消息改按 `kind` 过滤 | vitest 6 条新用例：CONNECTING 防重入、陈旧 onclose 不排重连/不派发、心跳不叠加、disconnect 仍派发 close、sessionExpired 不重连 |

## 1. 立项取证（实测）

### 1.1 sourcemap 公开可下载

```
$ curl -s -o /dev/null -w "%{http_code} %{size_download}\n" \
    http://127.0.0.1:8080/static/js/index-CoIDG-sZ.js.map
200 20805274
$ ls stepby-axum/frontend-dist/static/js/index-*.js
index-B1QkVNov.js  index-CoIDG-sZ.js  index-DRMEz5HH.js   # 3 份入口 chunk
$ du -sh stepby-axum/frontend-dist
83M
```

- `vite.config.ts` 的注释写着「浏览器不会自动拉取 ⇒ 源码不暴露给访客」——**只挡住了自动拉取**，
  不构成安全边界：`.map` 与 `.js` 同目录、名字可由入口 chunk 直接加 `.map` 推出。
- nginx 部署有 `*.map => deny`，但**嵌入单文件部署**（默认）根本不经过 nginx，这一支没有兜底。
- 产物目录由 `cp -r dist/. frontend-dist/` 合并拷贝：hash 换名后旧 chunk 永不消失，
  它们同样被 rust-embed 打进二进制并对外可达（实测旧入口 chunk 仍 200）。

### 1.2 公告实时推送没有生产者

```
$ grep -rn "\.broadcast(" stepby-axum/src --include=*.rs | grep -v broadcast_to_user
（仅 state.rs 注释）
$ grep -n "wsService.on('notice'" stepby-vue/src/store/modules/notification.ts
（前端订阅存在）
```

WS 模块头注释把 `notice(通知公告)` 列为消息类型，前端 `onNotice` 会入通知中心并刷新铃铛，
但全仓没有任何一处发布 `notice` 消息——**两端都写好了，中间没有生产点**。

### 1.3 WS 连接不随 token 过期关闭

`ws_handler` 只在握手调 `JwtUtils::verify_token`（校验 `exp`），`Claims.exp` 之后被丢弃；
连接此后只受心跳（90s 无响应）约束。已有令牌过期后仍可继续接收定向消息（`forceLogout`、
`taskProgress` 等），直到客户端自己断开。

### 1.4 前端 WS 连接/重连竞态

- `connect()` 的早退只判 `readyState === OPEN`；CONNECTING 期间再调会 `new WebSocket` 第二条；
- `forceReconnect()` 关闭旧 socket 后立即 `isManualClose=false`，而浏览器 `onclose` 是异步的
  ⇒ 旧 socket 的关闭事件会再排一次重连（若新 socket 仍在 CONNECTING，则真的开出第三条）；
- `startHeartbeat()` 直接覆盖 `heartbeatTimer`，旧 interval 无法被 `stopHeartbeat` 清除；
- 欢迎消息用 `message === t('notification.wsConnected')` 识别——语言/文案一变，每次连接成功
  都会在通知中心塞一条假「系统消息」。

## 2. 落地

（见各文件注释；此处只记关键取舍）

### 2.1 产物安全面

- `vite.config.ts`：`sourcemap: command === 'build' ? (mode === 'embedded' ? false : 'hidden') : 'inline'`。
  反代档保留 hidden map（nginx deny + 离线堆栈还原），嵌入档不生成——**从生成面**消除
  「运行时把源码交给访客」的可能。
- `src/embedded_assets.rs`：`is_denied_public_asset(path)` 对 `.map`（大小写不敏感）在
  **读文件之前**返回 404；嵌入与文件系统两种模式共用。这是**服务端**兜底：历史产物、
  手工拷贝、反代档 dist 误拷都拦得住。
- `stepby-vue/scripts/sync-embedded.mjs`：镜像语义（先清空目标内容），复制时排除 `.map`，
  复制后断言 index.html 指向的入口 chunk 存在且目标内 0 个 `.map`；`--check` 供跑测前复核。
  `package.json` 增 `sync:embedded` / `check:embedded`，RUN-RECIPE 的 `cp -r` 全部替换。
- `tests/e2e/build-freshness.mjs`：新增 `artifactHygiene(dir)` 并接进 `assertFreshServedApp`
  （目录名是 `frontend-dist` 时在**内容判据之前**执行）——含 `.map` ⇒ 拒绝并写出修复命令；
  多个 `static/js/index-*.js` ⇒ 说明目录没被镜像清空；文件数 `<3` ⇒ 遍历坏了拒绝判卫生。
  自检 ⑳/⑳b/⑳c/⑳d 四组：干净放行、含 map 点名、**总闸真走到这一腿**（纯函数写了不接线等于没写）、
  多入口 chunk 点名。这条闸把"安全面"从生成脚本的自律升级为跑批入口的 fail-closed 判据。

### 2.2 公告实时推送

- `AppState.ws_users` 由 `Vec<Sender>` 改为 `Vec<WsConn>{tenant_id, tx}`；
  `register_ws_user(user_id, tenant_id, tx)`；新增 `broadcast_to_tenant(tenant_id, …)` 返回投递数。
- 租户取握手 JWT 的 `tid`：与请求期租户判定同源（`Operator::tenant_id()`），不在推送时回查库。
- 服务层：
  - `add_notice`（status=0）→ `published`；放在邮件群发之前（不让秒级出站阻塞推送）；
  - `edit_notice`：未发布→发布 `published`；发布→下架 `closed`；已发布且标题/正文变化 `updated`；
    其余不推；
  - `delete_notice`：按被删行的租户去重后逐个 `deleted`。
- 载荷 `{action, noticeId, title, noticeType}` 不含正文（浏览器原生通知不塞富文本）。
- 前端 `onNotice`：`published` 入通知中心，其余只 `refreshTopNotices()`（缺 `action` 按
  `published` 兼容旧后端）。

### 2.3 WS 会话到期

- 握手把 `claims.tid` 与 `claims.exp` 传入 `handle_ws`；
- `session_expiry_delay(now, exp)` 纯函数（已过期 0，极端 exp 不溢出），以独立 `sleep`
  进 `select!`——**到点即断**，不是「下一拍心跳才断」；
- 断开前发 `system{kind:"sessionExpired", message: tr!("websocket.sessionExpired")}` 再 Close；
- 前端收到该 `kind` 后置 `isManualClose=true`，不再拿过期令牌自动重连（否则连续 401）。

### 2.4 前端连接竞态

- `bindEvents(socket)` 把回调绑定到具体实例，所有回调先判 `this.ws === socket`；
- `connect()` 对 OPEN **与 CONNECTING** 都早退；
- `startHeartbeat()` 先 `stopHeartbeat()`；
- `disconnect()` 自己派发 `close`（身份校验会丢弃陈旧 socket 的 onclose，连接态必须显式收口）；
- 欢迎消息按 `data.kind === 'connected'` 过滤，`sessionExpired` 同样不入通知中心。

## 3. 控制组与变异
| 对象 | 正向控制 | 反向控制 / 变异 |
|---|---|---|
| `.map` 拒发 | 同名 `.js` 200（5,826,576 字节）、缓存头正常 | 在产物目录**真实写入**同名 `.map` 后请求 ⇒ **404**（不是「文件不存在」的 404）；删除后目录 0 map |
| 产物同步 | `sync:embedded` 后入口 chunk 存在、index.html 200 | 同步脚本对「目标含 map / 入口 chunk 缺失」直接 fail；源产物 0 map（embedded 构建实测） |
| 租户隔离 | 租户 42 公告 → 租户连接收到；平台公告 → 平台连接收到 | 两个方向都断「另一侧 300ms 内无帧」 |
| 公告动作 | 发布/下架/重发/删除四种动作逐一收到 | 已下架再编辑 ⇒ 300ms 无帧（不打扰用户）；平台连接收不到租户公告 |
| 会话到期 | 1s token ⇒ `sessionExpired` + Close | 关闭前必须先有到期通知（可归因，不是静默掉线）；`session_expiry_delay` 边界 4 条 |
| 前端连接 | 新 socket 正常工作 | 陈旧 socket 的 onclose/onmessage 均被丢弃；CONNECTING 防重入；心跳不叠加；sessionExpired 不重连 |

## 4. 权威轮数字（全量轮：b100 是十的倍数轮次）

> **收口期做过一次格式化 + 产物重建**：为满足"权威轮测的字节 = 提交的字节"（AGENTS ㊲），
> 提交前手跑了 lint-staged 要做的事（`prettier --write` 改了 **4** 个文件：`src/utils/websocket.ts` /
> `src/store/modules/notification.ts` / `src/utils/websocket.test.ts` / `scripts/sync-embedded.mjs`；
> `eslint --fix` 零错误），随后按 RUN-RECIPE 顺序 `build:embedded → sync:embedded → build:prod` 重建，
> 入口 chunk 由 `index-DITQEIe_.js` 换成 **`index-DECPIeeC.js`（5,826,576 字节，与前者同大小）**，
> 并**重跑了 main / a11y / deep 三个浏览器套件**。下面引用的都是**重建后**的读数。

- `main.mjs` 全量单轮：`_logs/b100_main_final.log`，`.exit`=0，段首预检
  "入口 `/static/js/index-DECPIeeC.js` / 5,826,576 字节 — 新鲜且与服务一致"；浏览器会话
  11:49:31–12:22:05Z；`✅ PASS [功能N]` **1257** + `⏭ SKIP` **8** + ❌0 = **1265**，与汇总行
  `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8` 同源；clickfail **0 失败 / 0 未救回 / 0 形状**。
- `a11y-full`：`_logs/b100_a11y_final.log`，56 路由 / `PASS=560 FAIL=0 RECORDS=560`，
  EXIT=0，同一入口 chunk（12:23:41Z → 12:28:14Z）。
- `build-freshness --selftest`：**23 组双向**（前端 12 / 后端 11），含本批新增的
  ⑳/⑳b/⑳c/⑳d 四组（干净放行 / 含 map 点名 / 总闸真接线 / 多入口 chunk 点名）；
  重建后真跑预检 **EXIT=0**（"产物新鲜且服务即产物"）。
- 真实产物卫生：`sync:embedded --check` ⇒ 入口 `static/js/index-DECPIeeC.js`、`.map=0`、
  共 **20** 个文件；`artifactHygiene` 同结论（入口 chunk 唯一）。
- `vitest` / `vuetsc` / `eslint` 在**最终字节**（格式化 + 重建之后）逐把复跑：**133 文件 / 1501 例**
  （34.5s）、vue-tsc 17.7s、eslint 18.2s，三把 EXIT=0，逐数与电池内（36.7s）相同 ⇒
  格式化只改空白，但"结论所在的字节"必须是提交的字节（AGENTS ㊲），故不拿电池那一把代替。
- `deep-e2e` 全量单轮：`_logs/b100_deep_final.log`，`.exit`=0，**93 模块 / ✅ 1366 / ❌ 0 / 32 SKIP**
  （3183.1s），工具自打 `耗时: 3183.1s | 模块: 93 | 检查: ✅ 1366 / ❌ 0` 与 93 条模块结束行求和
  （`pass=1366 fail=0`）互证，且 `1398 = 1366 + 32` 轮内自洽；数据集自证
  `full=true / modulesPlanned=modulesAttempted=93 / totalVerdictRows=1398 / envNetworkAbort=0`，
  窗口 `2026-10-27 12:28:19.892 → 13:21:28.225` UTC；SKIP 32 == 棘轮基线。
- 跨轮 `deep-verdict-diff` 两对都是**逐条完全一致、翻转 0**：
  ① `_logs/b100_deep_full.log` ↔ `b100_deep_final.log`（同一份码、重建产物前后）；
  ② `_logs/_b99_deep_full.log` ↔ `b100_deep_final.log`（不同批、不同产物
  `index-CoIDG-sZ.js` → `index-DECPIeeC.js`）⇒ 本批产品码改动未造成任何判据漂移，且判据不依赖时序。
- 静态面：`doc_heading_guard` EXIT=0（无重号/无悬空）、`md_table_guard` EXIT=0（78 文件）、
  `py_console_discipline` EXIT=0（28 脚本）、`e2e_flag_discipline` EXIT=0（92 文件）、
  `n_claim_check` EXIT=0（36 份台账 / 未开工声明 0）、`doc_baseline_check` EXIT=0。
- 悬挂提交审计（提交前）：三仓不可达提交 **0 枚**，归档引用覆盖 31 枚（逐枚 `rev-list` 核对）。
- **80 把门禁电池**：`stepby-vue/_logs/b100_gates.log`，**PASS 79 / FAIL 0 / UNRUN 1**，921s。
  该轮 actgate 段首预检打的是**重建前**的入口 `index-CoIDG-sZ.js`（电池跑完才手跑 lint-staged
  要做的事并重建，顺序见本节开头）；因此重建后把浏览器面判据（actgate）与 main/a11y/deep 一起
  在新产物 `index-DECPIeeC.js` 上重跑，frontend 三把（vitest/vuetsc/eslint）在最终字节上复跑，
  Rust 面源码 mtime 全部早于电池（本批 Rust 改动停在 15:49），不受格式化影响。
  唯一 UNRUN 是 `endpcov`——基线窗口停在上轮（05:59–06:51），与本轮 deep 数据集
  （10:29:39.511–11:21:35.232）不同断面 ⇒ 按纪律**同批重生成基线**而不是刷新数字：
  `--update-baseline --operlog` 得 **106 → 106（无放松）**、106/106 已签名、`kind=todo` 欠账 0，
  随后 `--gate --operlog` 复跑 **EXIT=0（逐条一致）** ⇒ 等价 80/0/0。
  读数（电池内 + 重建后逐项复跑，后者为最终权威断面）：
  - `libtest` **1791 passed / 0 failed / 1 ignored**（198.54s；`--list` **1792**；
    `integration_tests::` 唯一名 **354** = 351 + 本批 3 条 WS 集成用例；
    `-p migration` 12 / `-p governance` 24 在同轮独立跑 EXIT=0）。
  - `vitest` **133 文件 / 1501 例**（36.7s；相对 b99 的 1495 例 **+6**，逐条 = websocket 4 +
    notification 2 族，全部为本批新增；文件数不变）。
  - `actgate`（重建后重跑）**404 个动作 / 覆盖 100% / 点击证据 338（83.7%）/ backlog 44 → 44 /
    stateLocked 22 → 22 / 行内动作面 59 → 59 / 落定 56/56（最慢 `/monitor/server` 3975ms，
    通道=请求静默 56、时间兜底 0）/ `✅ 逐页明细与基线完全一致`**。
  - `backendlog` **4427 条记录**（窗口 08:06:00→13:23:00Z，覆盖 main 两轮、a11y 两轮、deep 两轮
    与电池全程）/ 扫描 95 / 已登记 95 / **未登记 0 / 非 tracing 0 / 未命中允许表 0** / 允许表 25 条。
  - `operlog` **1113 条操作 / 失败 188 / 已登记 188 / 未登记 0 / 允许表未命中 0**（同窗口，允许表 83 条）。
  - `endpcov`（按最终 deep 数据集窗口 12:28:19.892–13:21:28.225 重生成）：**197 写路由 / 106 未触达 /
    106 已签名 / kind=todo 欠账 0**，基线 **106 → 106（无放松）**，`--gate` 复跑 EXIT=0。
  - `clickfail`：deep **3 类形状 / 9 条失败 / 未被救回 1 条 / 已登记 1 类 / 未登记 0 类**；
    main **0 / 0 / 0**；两路断面 11:49–12:22 与 12:28–13:21 ⇒ 跨度 1.6h < `BATCH_SPAN_HOURS=8`。
  - `consolexempt`：**表 11 条 / 命中条目 11 / 条目命中合计 16 次 / 主通道 16 / 整页兜底 0**，
    零命中条目 0 ⇒ 无退役动作。
  - `testdata` / `storm` / `dangsynth`+`dangaudit` / `seedsynth` / `flagsynth` / `nclaim` /
    `pcdisc` / `cfgparitygate` 等全部 EXIT=0。
- `seed_diff`：夹具按 b87 配方**删库重建**（`rm data/seed-check.db` → 第二实例 `SERVER_PORT=8094`
  → 轮询到 `sys_menu` 稳定在 **252** 行 → 停实例）后 **漂移 0 / 豁免 89 / PENDING 0**。
- 文档/表格/纪律扫描：`doc_heading_guard` / `md_table_guard`（78 文件）/
  `py_console_discipline`（28 脚本）/ `e2e_flag_discipline`（92 文件）/ `n_claim_check`（36 份台账）/
  `doc_baseline_check` 全部 EXIT=0。

## 5. 已知边界

- **多实例部署**：WS 注册表仍是进程内结构（与改造前一致），公告推送只覆盖当前实例的连接；
  跨实例需 Redis Pub/Sub 或等价通道（既有 N 项，未在本批扩大）。
- **公告推送不做「已读态」裁剪**：同租户在线用户都会收到一次 `published`；已读记录仍由
  `listTop` 的未读谓词决定（推送只影响「提示」，不影响可见性）。
- **嵌入档不再产 map**：需要离线还原嵌入构建的堆栈时，用同一提交的 `build:prod` 产物
  （`dist/` 保留 hidden map；两者只差 baseURL，源码一致）。反代档行为不变。
- **`sync-embedded` 只镜像、不判断产物模式**：把 prod 产物同步进 frontend-dist 仍是错误用法，
  由 RUN-RECIPE 的顺序约束与 build-freshness 兜底（与改造前同）。
- **`artifactHygiene` 按目录名 `frontend-dist` 生效**：这是 rust-embed 的约定目录。若有人把
  产物落到别的名字再让服务去服务它，卫生闸不覆盖——但后端 `is_denied_public_asset` 的 `.map`
  拒发仍然兜底（那道闸在**读文件之前**、与目录名无关）。
- **`broadcast_to_tenant` 是 O(在线连接) 的线性扫描**：与进程内 `ws_users` 注册表同一取舍
  （见上一条多实例边界）。单实例中后台规模下可接受；要索引化必须先有跨实例通道，
  否则两套结构会各自演化。
- **浏览器原生通知需要授权**：未授权时公告只进站内通知中心（`Notification.permission` 判断
  在 store 内），这是浏览器能力边界而非缺陷。

## 6. 提交面（树哈希与悬挂）

三仓按 `stepby-axum → stepby-vue → 根仓` 顺序提交，均不 push（根仓无 remote）。

| 仓 | 提交 | 树哈希（提交前 `git write-tree` / 提交后 `HEAD^{tree}`） |
|---|---|---|
| stepby-axum | `a105d9d` | `552cd9cbb5aa24c3be6c5926445c50cfe2c78e5f` / 同（8 文件 +507/−13） |
| stepby-vue | `f7858a6` | `b8c38a55377b4123e82c9471fcd1c1113fea6255` / 同（11 文件 +435/−48；钩子在提交时一字未改） |
| 根仓 | `5100f7b` | `39ef6971c52550b0c45e6bb0ba740c185c8bd860` / 同（8 文件 +290/−34；`git write-tree` 的值同时写进提交信息） |

- **格式化 + 重建的顺序做了两遍验证**（AGENTS ㊲）：`lint-staged` 要做的事在提交前手跑
  （`npx --no-install lint-staged`，eslint --fix + prettier --write 零新增改动），产物按
  `build:embedded → sync:embedded → build:prod` 重建（入口 `index-DECPIeeC.js` / 5,826,576 字节），
  main / a11y / deep / actgate 四个浏览器面判据都跑在新产物上；`vitest/vuetsc/eslint` 三把在最终字节上
  复跑同数（133/1501、17.7s、18.2s，均 EXIT=0）。vue 仓实际提交时 `git write-tree` 与
  `HEAD^{tree}` 逐字符相同 ⇒ 钩子没有改写任何已暂存文件。
- lint-staged 备份：本批新增 **2 枚**不可达提交，均用 b89 那条最便宜的尺定性——其 `^{tree}` 与提交后
  `HEAD^{tree}` **逐字符相同**（均为 `b8c38a55…`）且 `git diff --name-only <sha> HEAD` **0 文件**
  ⇒ 结构上不可能携带未提交内容：
  - `abbea0015fae8b644d87f8e2cd549febd23949e9`（22:02:40，手动预跑 lint-staged 时生成）；
  - `1e73ce3cdb1400f5dbf10988efb0c2b209d627b1`（22:04:35，提交钩子运行时生成）。
  `git commit-tree` 以旧归档 tip `d9a8204` 与两枚为父生成 `cdff006`（tree = `HEAD^{tree}`），
  `refs/archive/lint-staged-backups` 前移，`archived` 31 → **33 枚**逐枚 `rev-list` 核对；
  逐枚证据写进 `dispositions`（33 条），`--update-baseline` 落盘后 `--gate` 复跑
  `✅ 无新增不可达提交`，`--selftest` 保持 **30 条双向**。
- 悬挂审计复跑（三仓提交之后）：根仓 0 / stepby-axum 0 / stepby-vue 0 枚不可达提交，
  `✅ 无新增不可达提交`；归档引用 `refs/archive/lint-staged-backups` 覆盖 `archived` 段登记的
  **33 枚**（逐枚 `rev-list` 核对）。
- 未做任何不可逆清理（`git gc --prune` 一律禁止，清理留人工裁定）。
