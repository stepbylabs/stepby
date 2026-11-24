# 质量批次 b318（2026-11-24，第 89 轮·变化面轮）

起点：根仓 `09508c2` / axum `58ce41c` / vue `4e18882`→`a6fd01a`（b317 终态）。
三仓干净、悬挂 23 枚零新增、无残留进程。全量断面 b304（前端）/ b308（后端），
第 89 轮按约定只测变化面。起点门禁子集 15/15 全绿。

本轮打法：四路并行深扫（后端/前端/门禁/部署，Explore×4 very-thorough），
聚焦五个**全新角度**（序列化边界 / SQL NULL 三值 / 枚举值域；Worker/SW/File API/
拖拽/键盘/虚拟滚动；门禁 glob/解码/可证伪/副作用；部署 TLS/安全头/容器权限/日志）。
主审对每条候选**回码 + 可执行证伪**逐条核实——多项纸面成立的候选被证伪排除，
最终坐实 6 项真缺陷并全部落地。

## 1 立项与处置总表

| 编号 | 级别 | 项目 | 来源 | 处置 |
|---|---|---|---|---|
| AT-1 | P2 | TreePanel 拖拽把手缺 `touchcancel`/`blur` 收尾，触摸中断后 resize 态 + 全局 `user-select:none` 永久残留 | 前端深扫 | 落地（补两支中断收尾 + 静态守卫） |
| SQL-NULL-1 | P2 | dashboard 6 处 `del_flag <> '2'` 漏掉 NULL 存活用户/角色（SQL 三值逻辑），与仓内权威 NULL-safe 口径漂移 | 后端深扫 | 落地（两个共享谓词 + 形状锁行为夹具） |
| SEC-01 | P2 | nginx 直出的 SPA shell / 错误页零安全头（后端 axum 中间件只覆盖 `/prod-api/` 代理流量） | 部署深扫 | 落地（两档 nginx 同加 6 头 + 门禁正向断言） |
| A2 | P2 | 口令守卫把 mysqldump 整类豁免，其 `-p<口令>` 同样进 argv | 门禁深扫 | 落地（mysql/mysqldump 都纳管） |
| A3 | P2 | 口令守卫三谓词强制 `$` 变量形态，明文 `-a secret` / `-p secret` 整类逃逸 | 门禁深扫 | 落地（补明文形态 + 切口避免 `local -a` 误报） |
| A5 | P2 | 口令守卫采集面坏返回 exit 1（FAIL）而非 2（UNRUN），把"没判"报成"判出违规" | 门禁深扫 | 落地（UNRUN 哨兵 + main 三态折算） |
| A1 | — | prod_mask 逐行词法漏跨行 raw string | 门禁深扫 | 证伪不立项（真树 `r#"..."#` 全单行，无受害者；改共享 lexer blast radius 大，写明触发条件） |

## 2 落地项

### AT-1：TreePanel 拖拽异常中断收尾（`stepby-vue/src/components/TreePanel/index.vue`）

**取证**：touch 分支只注册 `touchmove`+`touchend`，`stopResize` 只移除四个监听；
系统中断触摸（来电/系统手势/切 App）派发 `touchcancel` 而**不**补 `touchend` ⇒
`isResizing` 卡 true、`.tree-sidebar` 永久 `resizing`（子元素 `pointer-events:none`）、
`document.body.style.user-select='none'` 全局残留（用户无恢复入口）、悬挂 `touchmove`
让之后在页面任意滑动都改侧栏宽度、下一次 touchstart 在此脏态上叠加监听。全仓
`grep touchcancel` **0 命中**，`disableUserSelect` 唯一调用方即此处。

**修复**：touch 分支补 `addEventListener('touchcancel', stopResize)`；
按同一"起止配对"判据，桌面通道同病（alt-tab 丢 mouseup）——`startResize` 无条件
注册 `window blur → stopResize`；`stopResize` 对称移除两支。新增静态守卫
`resizeInterrupt.guard.test.ts`（三条腿：注册/对称移除/变异活性），3/3。

### SQL-NULL-1：dashboard 存活口径 NULL 安全（`stepby-axum/src/service/dashboard_service.rs`）

**取证**：`sys_user.del_flag` / `sys_role.del_flag` 均为 `Option<String>`（migration
`.char().default("0")` 无 NOT NULL）。SQL 三值逻辑下 `del_flag <> '2'` 对 NULL
求值为 NULL（不匹配），存量 NULL 存活用户/角色被整类漏掉。仓内**权威对照**：
`scim_group_service.rs:421-432` 明确注释"内存判定 `as_deref() != Some("2")` 把 NULL
视为存活，SQL 侧必须补 `IS NULL`"，`sys_audit_change_service.rs:254` 亦用同款；
dashboard 6 处（用户总数/启停/周新增/趋势/角色总数/启用角色）却全是裸 `.ne("2")`。

**修复**：两个共享谓词 `user_alive_condition()` / `role_alive_condition()`
（`Condition::any().add(DelFlag.ne("2")).add(DelFlag.is_null())`），6 处读点全改走它们。
形状锁 `null_del_flag_rows_count_as_alive`：两谓词生成的 SQL 必须同时含 `<> '2'` 与
`IS NULL`，反例夹具（裸 ne）证明判据可证伪，生产视图 `DelFlag.ne("2")` 恰 2 次
（只在 helper 定义处）。8/8 测试绿。

### SEC-01：nginx 直出路径安全头（`stepby-vue/nginx.conf` + Helm configmap）

**取证**：后端 `security_headers` 中间件只覆盖 `/prod-api/` 代理流量；nginx 直出的
`index.html`、静态资源、错误页零安全头（两文件 `grep add_header` 只有 Cache-Control
系列）。Helm/本地两档有逐指令对账门禁，必须同步改。

**修复**：两处 `location = /index.html` 块同加 6 头（nosniff / X-Frame-Options:DENY /
Referrer-Policy / X-Permitted-Cross-Domain-Policies / Permissions-Policy / HSTS），
`always` 覆盖错误态。刻意**不加 CSP** 于 SPA shell（内联脚本/样式需逐页验证，另案）。
`helm_nginx_conf_render_check.py` 加正向断言（三类代表头缺任一即红）——堵住
"两份都缺也判一致"的假绿（b276 同型）。nginx -t / 逐指令一致 / body limit 三判据全过。

### A2/A3/A5：口令 argv 守卫补漏（`scripts/secret_argv_guard.py`）

- **A2**：`bad_mysql_argv` 的 `or "mysqldump" in line` 整类豁免——mysqldump 同样吃
  `-p<口令>` 且同样支持 MYSQL_PWD。改为 `mysql|mysqldump` 两入口都纳管。
- **A3**：三条谓词强制 `\x24`（`$`）变量形态，明文 `-a secret123` / `-p secret123`
  逃逸。补明文形态。**关键切口**：redis 谓词只取 `redis-cli` **之后**的 `-a`——
  真树 `backup.sh:225` 的 `local -a cli=(redis-cli ...)` 是 bash 数组声明旗标，
  不切口会误报（b317 G2 教训：把合规判违禁比漏报更伤门禁可信度）；该合规串入
  selftest good 夹具锁死。
- **A5**：`scan()` 采集面坏返回 problems，但 `main` 一律 exit 1（FAIL）。加
  `UNRUN_PREFIX` 哨兵，main 分折：采集面坏 = UNRUN(2)，抓到违禁 = FAIL(1)，
  与 run-gates 三态同口径。selftest 加 A5 腿。

selftest 现 5 合规 + 10 违禁 + 1 注释 + G1 递归 + A5 三态；真树 58 文件 0 违规。

## 3 四维度同类横查（每项落地即触发）

- **AT-1**：① 同一判据"指针起止配对"——全仓 touch 监听唯一此一处，桌面通道同判据
  已一并修（blur）；② 同一入口 resize-handle 唯一；③ 同一渲染分支——`onBeforeUnmount`
  的 stopResize 兜底不覆盖"组件仍挂载的中断"，已确认；④ 共享工具 `disableUserSelect`
  唯一调用方即此。
- **SQL-NULL-1**：① 同一判据 `DelFlag.ne("2")`——全仓 30+ 处，逐一核实体可空性：
  sys_user/sys_role/sys_dept/sys_menu/dict 等可空；oauth_client/report/web_hook 等
  实体 `del_flag: String` 非可空（豁免）。本轮先修有数据正确性影响的 dashboard 6 处；
  ② 同一入口——看板与报表快照共用这些聚合原语（b156 并轨），一处修两产品受益；
  ③ 无 UI 分支；④ 共享工具——两个谓词单一实现，视图锁钉死裸 ne 不再新增。
- **SEC-01**：① 同一判据安全头——后端 middleware 已全，缺口只在 nginx 直出；
  ② 同一入口——两档 nginx（本地 conf / Helm configmap）同步；③ 无 UI 分支；
  ④ 共享工具——nginx 对账门禁加正向断言防双缺假绿。
- **A2/A3/A5**：① 同一判据三谓词 + 采集面；② 同一入口 `scan()` 被 main 与 selftest
  共用，本轮把 selftest 从"只测谓词"补到覆盖采集链/三态；③ 无 UI；④ run-gates
  两把（`secretargv`/`secretargvsynth`）双绿。

## 4 证伪排除与不立项

- **门禁 A1（prod_mask 跨行 raw string）**：可执行实测 `prod_mask` 对 `r#"..."#`
  跨行内容未掩码——但真树所有 raw string 均单行（`grep r#"` 全为单行），无假红受害者；
  且 `prod_spans` 是 b253 建立的"等长保行"共享 lexer，改成跨行状态机 blast radius
  大、易破坏行数不变式。**触发**：某次门禁出现 raw string 跨行内容导致的假红/假绿时，
  另案专修 lexer 并全量门禁验证。
- **后端候选**：序列化边界（serde/chrono）、枚举值域——逐条核有防线或属恒真豁免，0 坐实。
- **前端其余四角度**：SW/PWA 治理完备（autoUpdate + 缓存回收 + 形状锁，Web Worker
  全仓 0）；File/Blob 唯一入口成对回收带双锁；键盘焦点/IME/Tab 陷阱有集中守卫；
  虚拟滚动仅 IconSelect 且固定行高由守卫逐值对齐——均 0 坐实。
- **部署其余角度**：TLS/证书校验、CORS 白名单、容器 securityContext、日志脱敏——
  逐条有防线，0 坐实。
- **挂账**：B1–B8/C1–C3 已闭合（b303/304c）；C4 password 策略、C5 i18n 静态包
  触发条件未满足，维持。

## 5 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 后端 dashboard（SQL-NULL-1） | `cargo test --lib service::dashboard_service::tests` | **8 passed** |
| 前端 AT-1 守卫 + 排序回归 | `vitest run resizeInterrupt.guard + sortDirection` | **13 passed** |
| 口令守卫 selftest + 本体 | `secret_argv_guard.py --selftest` / 本体 | 5+10+1+G1+A5 双向；58 文件 0 违规 |
| nginx 三判据 | `helm_nginx_conf_render_check.py` | 头正向 + 逐指令一致 + nginx -t 全过 |
| fmt / clippy / vue-tsc | `cargo fmt --check` / `clippy -D warnings` / `vue-tsc` | PASS |
| 门禁子集 | `run-gates.py` 14 把 | PASS 14 / FAIL 0 / UNRUN 0 |

## 6 悬挂与提交

- 提交终态：vue `c2dde85`（3 文件 +74/-1，含 nginx.conf 与 AT-1 守卫）·
  axum `cf0c73c`（1 文件 +84/-6）· 根仓 `9df3b39`（8 文件 +210/-13）·
  backfill（本 hash 回填）。三仓 `git status --porcelain` 全 0，gitlink 与子仓 HEAD 一致。
- 悬挂：vue 两次提交（首次被 commitlint subject-case 拒、次次成功）产两枚 WIP——
  `3b0be55`（首次尝试，tree≠HEAD，差异仅 prettier 把守卫测试两行断言合并为一行，
  语义相同、格式化版已随提交落地）与 `13ff8ff`（tree=HEAD 整树、diff 空）。两枚
  并入归档 `7b4ed25`（旧 tip `9a7d39a` 起双父链）+ dispositions 逐枚完整 40 位 sha
  证据 + `--update-baseline`；复审合计 23 枚全在基线、零新增。
- 提交顺序：vue → axum → root（脚本/两档 nginx/门禁/台账/CHANGELOG/gitlink）→ backfill。
