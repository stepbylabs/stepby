# 批八十一（2026-10-21）：剩余项收口——事务化已读、索引计划锁、轮询声明、文档基线锁

> 起点是 b79 §10 与 b80 收口后仍未了结的 N 系列（N-2 / N-5 / N-8 / N-9 / N-12 / N-16 /
> N-17 / N-21 / N-22）。本批先逐项给出"更好的解法"，再按可证伪的判据落地：
> 能做成**结构锁/计划锁/登记表**的不写成注释纪律；确实需要一整套夹具或六段全量重跑的，
> 明确列为未完成，不把"跑过相关模块"改写成"已完成"。

## 1. N-2：「全部已读」读集合与写已读记录分属两个事务

**问题**：`mark_all_unread_read` 先 `SELECT` 未读集合，再逐租户 `INSERT` 已读行。
两步之间公告被删除时，读记录会指向已删公告；并发两次「全部已读」也没有共同快照。

**修复**：读、写放进同一事务（`DatabaseConnection::transaction`，返回类型 `ServiceError`）：

- `SysNoticeRepository::find_id_tenant_pairs_conn(filter, conn)`：与列表/角标共用的
  `base_query`，只把连接换成事务。
- `SysNoticeReadRepository::mark_read_batch_conn(conn, ids, user_id, tenant_id)`：
  批量 `ON CONFLICT DO NOTHING`，并发重复标记仍幂等。
- 非事务版本保留为薄委托（单条已读路径本身即原子）。

**M1 用例自身还有一个空跑缺陷（本轮实测抓到）**：批量已读的未读夹具在「全部已读」之前
就被删除，UI 上的未读数只是陈旧值（库里已 0），快照为空 ⇒ 标记链路没有可标记对象，
"未读数清零"仍然会绿。修法：

1. 夹具删除挪到「全部已读 + 按快照复原」之后（删除公告由产品侧同事务级联删已读行）；
2. 新增判据「未读快照与 UI 未读数一致」：UI 说 N 条而 API 快照 0 条 ⇒ 红，
   不允许复原步骤静默空跑；
3. 复原仍走"读侧产品接口 + 写侧按快照删 read 行"，远端/无库时 SKIP。

**实测**：`cargo test -j 4 --lib sys_notice` 8 passed；M1 `--feature=1` 86✅ / ❌0 / SKIP 1，
凭证为 `UI=1 快照=1` → `markAllUnreadRead` 200 → `快照 1 条，删除已读行 1` → 夹具删除 200。

## 2. N-9：通知已读半连接逐页多一次往返，且索引前缀不匹配

**实测计划（改造前）**：`EXPLAIN QUERY PLAN SELECT notice_id FROM sys_notice_read
WHERE user_id=? AND tenant_id=?` ⇒ `SEARCH ... USING INDEX idx_sys_notice_read_tid (tenant_id=?)`。
既有索引 `(notice_id, user_id)` 首列不是 `user_id`；`(tenant_id)` 对平台操作者无区分度。

**更好的解法**：不做"SQLite 基准"（跑一次建库/播种的耗时大于 measurement 窗口，且机器快慢
会让判据变成环境耦合），而是：

1. 新增 `idx_sys_notice_read_user_tenant_notice (user_id, tenant_id, notice_id)`：
   平台谓词走 `user_id` 前缀、租户谓词走 `user_id + tenant_id`，子查询只取 `notice_id`
   ⇒ 覆盖索引，不回表。迁移 `m20261021_000001_notice_read_user_index` +
   存量库 `ensure_perf_indexes` 兜底（存量库启动不跑 `Migrator::up`，只加迁移会造成
   "新装库有、升级库永远没有"的分裂）。
2. 计划锁 `integration_tests::tenant_index_plan::it_notice_read_user_index_used_for_platform_and_tenant_sqlite`：
   - 平台/租户两种谓词都必须命中新索引且出现 `COVERING INDEX`；
   - **变异控制组**：`DROP INDEX` 后同一判据必须不再命中，再还原索引；
   - 不测耗时，只测计划形状。
3. 实测：两种谓词计划均为
   `SEARCH sys_notice_read USING COVERING INDEX idx_sys_notice_read_user_tenant_notice (user_id=?[ AND tenant_id=?])`；
   存量 dev 库重启后索引由兜底补齐（`sqlite_master` 回查存在）。

## 3. N-21：已声明轮询清单（风暴判据的唯一缺口）

**问题**：`request-storm` 只有"新键每导航 ≥5 次必报"一条兜底。合法的周期性出网
（服务器监控 2s、健康页按用户偏好、任务页有 running 时 5s）第一次跑就会被判成风暴；
把阈值放宽又会放走真正的逐行请求。

**更好的解法**：声明做成事实源，而不是注释：

- `tests/e2e/polling-declarations.json`：`key`（`METHOD /path`）、`intervalMs`、
  `source`（**相对路径:行号**）、`why`（≥10 字符）。当前 5 条：
  `/monitor/server` 2s、`/health` `/monitor/db-pool` `/metrics` 按用户偏好 30s、
  `/system/task/list` 仅 running 时 5s。
- `loadDeclarations()` 对缺失/版本/空清单/无行号/间隔非法/理由过短/重复键一律 EXIT=2；
  声明项在 `stormRegressions` 里**只记密度、不设阈**，未声明项照旧。
- 自检第 ⑭ 组双向：声明项每导航 400 次不报；**摘掉 `declared` 参数后同一端点必须报**
  （证明不是通配）；九类坏清单必须拒。

**同时修正一个判据口径缺陷**：采集键是 `"<动作> | METHOD /path"`，同一端点在不同动作里
各成一条，既无法回答"这个端点每页打几次"，也让"按端点声明"永远匹配不上。
聚合时剥掉动作前缀，`METRIC` 从 `density-per-nav` 升为 `density-per-nav-endpoint`。
换判据必须与重生成基线同批；新增 `--reset-baseline`（**只能与 `--update-baseline` 同用**，
且只在磁盘 `metric` 与代码不同时放行；同口径 reset 会抹掉棘轮，必须拒绝），
重建时写 `resetFrom` 留痕。

**实测**：`--selftest` SYNTH_OK 14 组；旧数据集聚合后声明项全部命中
（`/monitor/server`、`/health`、`/monitor/db-pool`、`/metrics`、`/system/task/list`）。

## 4. N-16：时间戳时区口径（判据阈值）

**实测**：`max(sys_oper_log.oper_time)=2026-10-20 18:14`，同刻本机挂钟
`2026-10-21 02:19`（UTC+8）；`sys_logininfor.login_time` 同为 UTC。
全仓落库走 `now_naive()` = `Utc::now().naive_local()`（chrono 的 naive-local，**不是**本机时区）
与 `migration::seed_now_expr()`（UTC 字面量），二者同为 UTC 语义。
b79 写的"`sys_notice.create_time` 一类是本地文本"与本轮实测不符（写侧 `now_naive()`）。

**修复**：`test-data-audit` 的 `NOW_EXPR` 由 `datetime('now','localtime','+1 hour')`
改为 `datetime('now','+1 hour')`；带 `localtime` 会把阈值前移 8 小时，最近 8 小时内的
未来时间行全部漏报（"少报而不报错"，与 b74 轮 25 同族）。自检加入一条形状锁：
`NOW_EXPR` 不得包含 `localtime`。`--selftest` 98 条双向全绿。

## 5. N-22：未触达写端点收口

M88 新增 8.1–8.8，全部是**写后读回 / 前后配对 / 取消不出网**，不是"请求 200 就算过"：

| 族 | 判据形状 |
|---|---|
| 定时任务 changeStatus | 改前采集 → 切换 → 读回 → 复原读回 |
| 菜单 updateSort | 成对写 → 读回 → 复原（含值相同时的去重前置） |
| jobLog / alert 导出 | Form 编码 + Content-Type + 附件名 + 字节数 |
| uploadConfig/test | 200 连通或 400 可读失败；不接受 500/空 msg；S3 不可达时实测 400 |
| 会话撤销 | 新开独立会话（唯一 UA 避免按 UA 合并）→ 撤销前 200 / 后 401；online 用次级账号（超管受保护），主会话不连坐 |
| 代码生成 | 结构化建表 + 导入 → synchDb 回查列数 → PUT 读回 → DELETE 配置读回归零 → 物理 DROP（本地库） |
| 消息记录 | 直接落库造失败终态/待重试夹具（产品无造记录接口）→ markPending 1→2 → retry 2→0 → retryPending 2→0；channel=site 不外呼；finally 物理删除 |

租户导航三件套在运行库无租户（dev 单租户基线），由
`integration_tests/tenant_nav_mount.rs` 覆盖（options → POST → PUT → DELETE → 重挂载）。
**不记 SKIP**：SKIP 棘轮只许降，这三条不是"漏测"，是另一套件已覆盖；登记表按
`other-suite` 归属。

**收口**：全量轮后按实际触达集合删除已覆盖登记项；`kind=todo` 清零，剩余条目改实际归属
（flow resubmit / msg 三件套 → `other-suite`；备份自助导出 → `needs-fixture`；
IP 库更新 → `by-design`，它是真实外网下载而非"更新一行"）。

## 6. N-5：文档现行基线对账锁

**问题**：AGENTS 测试门禁表的"现行数字"靠人手刷新，同一张表里还留着历史数字；
deep-e2e 模块数写 86、vitest 写 95/1212 都被当成现行值引用过。

**更好的解法**：不追求"自动从日志抓"（日志路径/格式随套件变，判据会先坏在解析上），
而是：

- `docs/optimization/current-baselines.json` 保存收口实测值 + `source`；
- `scripts/doc_baseline_check.py` 只抽 AGENTS **现行行**（正则锚定行首表格单元格），
  与 JSON 逐项比对；历史数字带批次号，不参与；
- `--selftest` 对 11 个捕获组逐个 +1 变异并删行，要求对比式点名、缺行响亮失败；
- `run-gates.py` 新增 `docnumsynth` / `docnum`，每次门禁都跑。

**实测**：`--gate` 11 项一致；`--selftest` SYNTH_OK。该锁的价值在下一批：再有人只改文档
不改 JSON（或反之）时，门禁会红，而不是靠下一轮人工发现。

## 6.5 测试域广度/深度（收口轮新增，回答"测试过程是否合理"）

### 6.5.1 登录结局判据把"慢"误判成"坏"（假失败）

**实证**：全量 r1 的 M6 记 `❌ FAIL [M6] 登录 - login 失败`，诊断行为
`url=http://localhost:8080/index（无错误提示）`，截图却是**已登录后的 /index**（Tour 已弹出）。
判据在 15s 固定窗口结束时读 `page.url()` 得到 `/login`，随后诊断阶段（读 Toast + 截图）
页面才完成跳转，于是"成功"被写成"失败"。

**修法**：不再"等固定时长后一锤定音"，改为 `Promise.race`：
成功跳转（URL 离开 `/login`）**或**可见 `.el-message--error` 先到者为准；超时分支再回查一次 URL。
登录真失败时 error toast 立即返回，不会白等 30s。`main.mjs` 的登录助手是同一形状，一并改。

**为什么不是放宽**：成功判据仍是"URL 离开登录页"，失败判据多了一条"错误提示"；
变化的是**等待方式**，不是结论条件。修复后 r2 的 M6 实测 8✅/0❌（同一台机器、同一服务）。

### 6.5.2 代码生成页：可访问名与实际动作不符（真实 UI 缺陷）

**实证**：M3 两条 SKIP（`行数=1, 同步=false, 生成=false`）。库里有 1 行 `flow_demo_doc`，
物理表存在。根因不在数据，在模板：

- 同步按钮 tooltip 是「同步」，`aria-label` 却写成 `gen.btn.refresh`（「刷新」）；
- 生成代码按钮 tooltip 是「生成代码」，`aria-label` 却写成 `gen.btn.download`（「下载」）。

读屏会把动作播报错；测试按 aria-label 找按钮也找不到。修 `src/views/tool/gen/index.vue`
两处 `aria-label` 与 tooltip 对齐。**这不是"改测试迁就 UI"**：可访问名必须描述动作，
a11y 全站门禁只要求"有名字"，抓不到"名字是错的"。

**回归锁**：新增 `src/i18n/tooltipAria.test.ts`，扫全仓
`<el-tooltip :content="t('A')">` 紧邻 `<el-button :aria-label="t('B')">`，比较**解析后的文案**
（不是键名——`common.preview` 与 `gen.btn.preview` 键名不同、文案相同，要求键名一致只会制造噪声）。
全仓 9 处键名不同里 8 处文案相同，唯一的语义包含关系（角色页「选择用户」tooltip /「分配角色」
aria）进 ALLOW 表并带理由；合成用例覆盖"同值不同键不报 / 不同值必报 / 允许表生效 / 缺键交给
i18n 键完整性守卫"。这把锁上线即能抓住本次两处缺陷（`刷新≠同步`、`下载≠生成代码`）。

**修好标签后暴露的第二层缺陷**：`handleSynchDb` 先弹确认框，旧用例只点同步不点确认，
修标签后会从 SKIP 变成"0 响应"的假失败 ⇒ 用例补完整链路（点同步 → 确认框出现 →
点确定 → 等 `synchDb` 响应）。同时修出一个被 SKIP 掩盖的判据错误：同步成功被判
`bizCode === 0`，而本项目业务成功码是 **200**（`utils/request.ts` 按 `code !== 200` 判失败）；
旧用例从未真正执行过，所以这个错误从未暴露。生成代码的响应匹配补上
`/tool/gen/batchGenCode`（默认 `genType=0` 走 ZIP 下载，不是 `/download`）。

**修复后实测（r2）**：`同步数据库-API调用` → `确认框=true, httpStatus=200, bizCode=200`；
`生成代码-下载触发` → `download=true, httpStatus=200, filename=flow_demo_doc.zip`。
两条从 SKIP 变成真实执行，且都不是"点了就算"——确认框真的出现、API 真的回 200、下载真的落地。

### 6.5.3 动作清单从"提及"升级为"点击证据"

`action-inventory` 的 `covered` 只要求按钮文案在测试源码里出现过，注释、断言、表格列名
都能满足 ⇒ 100% 覆盖不代表点过。新增 `clicked`：文案 ±3 行内必须有真实交互调用
（`.click(` / `.fill(` / `.selectOption(` / `getByRole(...).click()` 等）。报告新增
"提及但无点击证据"清单与 `interactionCoverage`，基线 `perRoute` 记录 `i` 供趋势查看。
**不升级为硬棘轮**：locator 与 click 跨行拆写的写法会漏报，用它判红等于把写法差异当退步。
自检 10 条双向（含"只断言不算点过""注释不算点过""交互离得太远不得误算""状态成对仍适用"）。
**b81 收口补一条漏报形态**：M89 用 `click(locator)` 辅助函数包一层（为了让"点击是否真的落地"
返回布尔），原正则只认 `.click(`，于是"确实点了"的树刷新/折叠在报告里仍显示无点击证据。
正则补 `\b(click|realClick|safeClick|clickButton|tap)\s*\(`，并加两条双向自检：
辅助函数包一层必须算点过、同名变量未调用不得误算——否则为消除假盲区会把"没点"洗成"点过"。

**离线预估（不启动浏览器，用 b79 清单的动作名回放新判据）**：404 个动作中 323 个有点击证据、
81 个只有提及。高频缺口集中在树表折叠（部门/菜单「展开/收起」）、工作台入口、看板布局、
构建器「添加规则」、调试器「添加请求头」等——它们正是下一轮广度用例的选择依据，
而不是拿"100% 提及覆盖"当已测过。

### 6.5.4 后端日志捕获通道（此前缺失）

后端自身有按日轮转文件（`logs/app.log.<date>`），但 `start-backend.mjs` 以 `stdio: 'ignore'`
拉起进程，**启动阶段（tracing 初始化前）的输出、panic 与 stderr 不进该文件**；而按日文件把
多轮跑批混在同一天里，归因要靠时间戳人工切。新增 `STEPBY_BACKEND_LOG`：存在时把 stdout/stderr
写入指定文件（detached 子进程持有 fd，启动器退出后继续写），不设置时行为与原来逐字节一致。
本轮起每次全量有一份**按轮隔离**的后端侧证据，与前端 capture-hub 日志按同一时间窗口对齐分析；
按日文件继续保留（进程级历史），两者互补而不是替代。

**把"看日志"变成判据**：新增 `tests/e2e/backend-log-audit.mjs` + `backend-log-allowlist.json`。
WARN/ERROR **逐条登记**（`level + 正则 + why`），未登记即红；panic/stderr 裸行（非 tracing 格式）
同样红；空日志/文件缺失 EXIT=2（没跑 ≠ 跑干净）。13 条双向自检覆盖解析/续行/窗口/
允许表坏形状/空日志/未登记必红。已接入 `run-gates.py` 的 `backendlog`：
日志路径由 `STEPBY_BACKEND_LOG` 显式给（未给则 UNRUN）。r2 实测 660 条记录、WARN 4 条
全部命中允许表、非 tracing 0 条，EXIT=0。

### 6.5.5 动作广度模块 M89（第三阶段迁移的第一个独立模块）

离线预估的 81 个"提及但未点击"动作里，多数是可安全真点的只读交互。新增
`tests/e2e/modules/actionBreadth.mjs`（M89），由 deep-e2e 注入 `record/log/safeGoto/...`
共享 helpers，不复制判据实现；`action-inventory.loadSuiteSources()` 同步纳入 `modules/**.mjs`
（否则模块里的文案不在入口源码里，"已补测"仍会被报成盲区）。

七条用例，每条都有**结果闭环**而不是"点到了"：

| 页面 | 动作 | 判据 |
|---|---|---|
| 部门管理 | 展开/收起 | 可见行数变化（树表只隐藏不卸载，必须数 `:visible`），再点一次回到**点击前实测值** |
| 菜单管理 | 展开/收起 | 同上（244 行，重建给 10s） |
| 用户管理 | 刷新树列表 | `/system/user/deptTree` 200 + 树仍可见 |
| 数据看板 | 自定义布局 | 「恢复默认」出现 → 点「完成」→ 消失 → 「自定义布局」回来 |
| 工作台 | 我的通知 | 真实 SPA 跳到 `/system/notice-center` |
| 缓存管理 | 刷新统计 | 第三页签激活 + `/monitor/cache/prefixStats` 200 |
| HTTP 调试器 | 添加请求头 | 行数 +1 → 填入值可读 → 删除 → 行数复原 |

**为什么放独立文件而不是继续堆进 deep-e2e**：入口已两万行；第三阶段迁移约定就是
`modules/*`。注入 helpers 而不是 `import` deep-e2e（入口 import 即执行），与
`dataset-window.mjs` 那条"判据脚本之间只能共享纯函数"同源。
M89 在 r3 启动后才接入注册表，因此 r2/r3 的 verdict 差集仍对应同一份入口代码。

### 6.5.6 测试数据态：租户导航孤儿与清理顺序

运行库审计发现 `sys_tenant_menu` 有 1 行指向不存在的租户（tenant 1，而 `sys_tenant` 为空）：
`residue-cleanup` 只清软删租户本体，未收口域名/菜单子表，外键级联未覆盖该表 ⇒ 每轮留下孤儿。
修法：在 `tenants` 物理删除**之后**追加两条孤儿谓词（`tenant_id NOT IN (SELECT tenant_id FROM sys_tenant)`）——
顺序不能反：租户行还在（即使是软删）时，`NOT IN` 不会命中，子表永远清不掉；
`test-data-audit` 的孤儿检查新增 `tenant_menu→tenant`，合成 DDL 同步补表。
预清理实测删除 111 行（含该孤儿 1 行、过期共享键 107 行、common 角色平台专属残留 3 行）。

**M88 另外两族夹具的崩溃兜底**（本轮补）：消息记录夹具由产品无"造失败终态"接口而直接落库，
正常路径靠内存 id 在 `finally` 删除——进程被杀就永久留下 `status='1'` 的假失败记录；
代码生成全链会自删配置并在收尾 DROP 物理表——中断轮会留下 `gen_table` 行、列定义与
`e2egen<ts>` 物理表（删除配置不级联列定义）。清理器补三条窄谓词：
`remark = 'b81 e2e fixture'`、`gen_table_column` / `gen_table` 的 `e2egen%` 前缀；
物理表另做**严格正则** `^e2egen\d+$` 后再插值 DROP（不让清理器自己变成按 LIKE 拼 DDL 的注入面）。
`test-data-audit` 的跨表孤儿新增 `gen_table_column→gen_table`，合成库补
`gen_table`/`gen_table_column`/`sys_msg_send_log.remark`，否则新谓词会在自检里"查询失败"。

**明确不做的**：M88 租户导航行没有可安全识别的夹具标记（`sys_tenant_menu` 无 remark，
`order_num` 是用户真实数据），崩溃遗留的挂载行**不**用哨兵值硬删——那会把清理器变成
"按启发式删真实配置"的工具。正常路径按返回的 `l3Id` 删除；写接口闭环由隔离库的
`integration_tests/tenant_nav_mount.rs` 覆盖。这是**边界**而非漏项，写在这里防止下一批
为了"清零"加一条危险的 LIKE。

### 6.5.7 操作日志的失败面（`sys_oper_log.status='1'`）

只数"接口 200"不够：产品的写操作会落 `sys_oper_log`，**失败也落**（`status='1'` + `error_msg`）。
本轮按窗口 `oper_time >= r2 起始` 分组查 `(request_method, oper_url, status, count)`，再把每条失败
与同一时刻的测试断言对账。r2 中段实测 3 条失败，全部是设计内负路径：

| 时间（UTC） | 操作 | HTTP/业务 | 对应断言 |
|---|---|---|---|
| 18:52:10 | `POST /system/user`（stepby） | 403 缺少 `system:user:add` | M9 权限隔离（普通用户越权必须被拒） |
| 19:01:14 | `POST /system/post`（admin） | 400 岗位编码已存在 | M26 唯一性校验（弹窗仍在=true） |
| 19:05:59 | `POST /system/file/upload`（admin） | 400 图片 magic bytes 不符 | M31 伪造文件必须被拒（列表未增加） |

结论口径：**失败不是噪声，必须逐条能对上一条"期望失败"的断言**。对不上的失败写操作是
真实缺陷（被前端 Toast 吞掉的那些最危险）。b81 把这条口径从"收口时人工对一遍"升级为判据：
`tests/e2e/oper-log-audit.mjs` + `oper-log-allowlist.json`（version 1，`method + url 正则 +
error 正则 + why≥10 字符`），`--gate` 在窗口内逐条匹配，**未登记失败即红**；窗口由
`STEPBY_OPER_SINCE`（UTC，与 `oper_time` 同口径）显式给，未给/库缺失/窗口内零操作 ⇒ EXIT=2
（"没跑"与"零失败"必须可区分）。窗口比较截到秒再比——落库文本是 9 位小数秒，直接按字符串
`<= until` 会把端点秒自身的行判到窗口外。17 条双向自检覆盖窗口方向/成功行排除/业务 `msg` 精度/
允许表坏形状/日落豁免（`until` 之前放行、当秒起必须重新变红）/未登记必红/零操作；已接入
`run-gates.py` 的 `operlog`（读运行库，归入 `LIVE_DB_GATES`）。r2 中段实跑：窗口内操作 20 条 /
失败 3 条 / 未登记 0 / EXIT=0。**收口终值（r3 + 六段 main 同窗口）**：窗口 770 条操作 /
失败 140 条 / 已登记 140 / 未登记 0；允许表 75 条逐条带理由，覆盖主套件与 deep 的全部
设计内负路径（权限拒绝、租户生命周期、平台治理、配额、域名校验、上传/流程/报表/回调负路径等）。
**新增负路径必须同时登记允许表**，否则下一轮这条判据会红——这正是它要的效果。

## 7. N-12：两轮全量 verdict 差集

r2 全量 88 模块 / 1263✅ / 3❌ / 32 SKIP；r3 分段全量 89 模块 / 1282✅ / 0❌ / 32 SKIP / 六段
EXIT=0。逐条判定行 1282 + 32 + 0 = **1314**。`deep-verdict-diff.mjs` 对两份全量日志做逐条差集：
**恰好 3 条翻红变绿**（M64/M73/M81，均已在 §11.4 归因为执行器缺陷并修复）+ **16 条新增键**
（M89 15 条 + M73 固定头部几何锁 1 条），其余 1295 条 verdict **逐条一致**。差集里没有
"无法归因的翻转"，因此 r3 可以作为确定性证据，而不是"换了一轮代码"的解释。

## 8. N-8：`force: true` 点击未被本批收敛（明确未完成）

**实测数**：`main.mjs` 78 行含 `force: true`（`click({ force: true` 74 + `check({ force: true` 2 +
2 行注释），`deep-e2e.mjs` 6 行（含 `realClick` 的 step-2 与两处散点）。与 b79 登记数一致。

**为什么不在本批硬改**：`force` 跳过 actionability 按坐标点，遮挡物存在时事件打在遮挡物上，
"点了没反应"会被记成"点成功了"。正确改法是**按动作分批摘掉 force**，每改一类只跑对应
feature 段，并逐条复核"点击结果不是唯一证据"；一次替换 74 处再跑六段全量，失败点会与
真实回归混在一起，无法归因。本批把六段全量预算用在 b81 的判据新增上，N-8 保留原数，
下一批按动作分批处理（优先 `realClick` step-2 与 `.catch(() => {})` 且无状态断言的站点）。

## 9. 验证与基线

### 9.1 两轮全量 deep-e2e（N-12 的判据）

- 机器：本机 dev SQLite（`cache.mode=local`，无 Redis 依赖）；后端日志按轮落
  `stepby-axum/logs/b81_r2.log` / `b81_r3.log`（b81 起 `STEPBY_BACKEND_LOG` 可指定）。
- 轮次约定：**r2 与 r3 必须跑同一份 `deep-e2e.mjs`**（r3 启动后再把 M89 接入注册表；
  运行中的进程已载入旧模块表，不受磁盘改动影响）。这样 `deep-verdict-diff` 的逐条差集
  才是"判据确定性"的证据，而不是"两轮代码不同"的解释。
- 判据：两轮 `❌ 0`、EXIT=0、`TOOL_BROKEN_RE` 命中 0、SKIP 不高于棘轮基线；
  `node tests/e2e/deep-verdict-diff.mjs <r2> <r3>` 的翻转条目必须逐条归因
  （允许的解释只有"环境/时序"且必须给出构造式修法；"代码改了"不算解释）。
- **实测**：r2 全量 88 模块 / 1263✅ / 3❌ / 32 SKIP（3 条失败全在 M64/M73/M81，见 §11.4）；
  r3 按 `--plan` 分六段（1-15 / 16-30 / 31-45 / 46-60 / 61-75 / 76-89）全量复跑：
  `318 + (82+106) + 138 + 167 + 150 + 321 = 1282✅`，89 模块逐段 `❌ 0` / EXIT=0，
  SKIP 32、工具自曝 0；M87 另单独复跑 95✅/0❌（含菜单页 toolbar 旋转采样修复）。
  s2 整段的 186✅ 被 M25 修复后的 s2a+s2b（188✅）取代，故最终以 1282 计。

### 9.2 六段 main + a11y + 运行时采集

- `main.mjs` 六段（1-24 / 25-48 / 49-72 / 73-96 / 97-120 / 121-144）逐段 EXIT=0：
  **189 + 222 + 340 + 223 + 139 + 150 = 1263 / ❌0 / SKIP 8**。
  F143 在收口时另单独复跑 7/7（修复见 §11.5）。
- `a11y-full.mjs` 在布局/aria 改动后复跑：**56 路由 / PASS=560 / FAIL=0 / EXIT=0 / 4m20s**。
- `collect-warnings.mjs`（默认 + `INTERACT=1`）覆盖 11 类运行时信号（新增 M89 页面）：
  默认档 56 路由 / 有信号 0；交互档 68 次只读点击、21 页新增按钮、18 页行内编辑/查看、
  12 页导出物证、未保存守卫误弹 0、收尾残留浮层 0。
- 后端日志（`b81_r3.log`）：**3441 条记录 / WARN 74 + ERROR 2 = 76 条扫描 / 已登记 76 /
  未登记 0 / 非 tracing 行 0**；允许表 19 条逐条带理由（设计内负路径、环境缺件、
  生命周期用例、可选离线库缺失等）。窗口内没有未归因的 ERROR/WARN。

### 9.3 后端与门禁

- `cargo test -j 4 --lib`：**1570 passed / 1 ignored**（`--list` 1571；其中
  `integration_tests::` **308** 条）；`-p governance` **16**；`-p migration` **12**。
- `cargo clippy -j 4 --all-targets -- -D warnings`、`cargo fmt --check`、
  `RUSTDOCFLAGS="-D warnings" cargo doc` 全绿。
- `vitest run`：**101 文件 / 1257 例**（含新增 `tooltipAria.test.ts` 2 例）；`vue-tsc`、eslint 全绿。
- `run-gates.py` 全量（含 `backendlogsynth/backendlog`、`operlogsynth/operlog`）：
  **39/39 PASS / FAIL 0 / UNRUN 0（227s）**；其中 `libtest` 135s 跑完 1570 条；
  `viewreach` 144 视图 / 0 孤儿 / 0 断链；`dbstate` CRIT 0 / WARN 0；`testdata` 全部判据为 0；
  `tenant` PASS（基线仅余 8 条 info）；`endpcov` 未触达 136 → **119**（登记 119/119，
  `kind=todo` 欠账 5 条、可退役 17 条）；`storm` 229 键 / 6592 请求
  （density-per-nav-endpoint）；`action-inventory` **406 动作 / 覆盖 406（100%）/
  点击证据 338（83.3%）**；`recover` 33/33。

（所有数字来自本轮实跑日志与判据输出；不以"跑过相关模块"代替全量数。）

## 10. 悬挂提交

`stepby-vue` 有 10 个 unreachable commit（`git fsck --unreachable --no-reflogs`），
`git stash list` 为空 ⇒ 是 b79/b80 期间 `git stash` 后 drop 留下的 5 对 WIP/index 快照
（2026-10-20 16:06 / 22:46 / 23:01、2026-10-21 01:52 / 01:53），不是未合并的功能分支。

**机械核对**（不靠"抽样看过"）：对每个 WIP 快照，取其 base（`$c^1`）与快照的 diff，
把全部新增行（去掉空行与纯符号行）逐行 `git grep -F -q -- "$line" HEAD` 回查：

| WIP | base | 新增行 | HEAD 中缺失 |
|---|---|---|---|
| `e5cf0bf` | `3802c90` | 507 | 0 |
| `1e15bdc` | `02003cd` | 22 | 0 |
| `2b636a8` | `1a88fbe` | 6049 | 0 |
| `0126df6` | `466a253` | 413 | 0 |
| `2de8f49` | `71807e7` | 344 | 0 |

合计 7335 行新增内容在 HEAD 全部可寻，**没有独有工作**。`git merge-tree` 对旧快照会产冲突
标记（HEAD 已在前），合并只会把旧状态带回；处置结论是**不合并、不删除**（unreachable 对象
由 git 自行回收），并把这份核对留作凭证。

**提交后的新增一对**：本批在 `stepby-vue` 提交时，lint-staged 钩子又留下 1 对备份快照
（`ff0e5b8` WIP / `0e3e16f` index，2026-10-21 07:27:30，base `809ea13`）。机械核对不是看 stat，
而是**逐文件去掉全部空白后比对哈希**：与 HEAD `3592eaf` 的 12 个差异文件哈希全部相等
（`CONTENT-DIFF` 0 条）⇒ 只是 prettier 展开/折行的空白差异，没有独有内容。
因此 `stepby-vue` 的 unreachable commit 总数由 10 变 12 并不代表有 2 笔新工作；
结论仍是**不合并、不删除**。

根仓与 `stepby-axum` 侧 `git fsck --unreachable` 无悬挂 commit。

## 11. 收口轮实测暴露的真实缺陷与执行器缺陷

这一轮把"日志/请求/状态"都变成判据后，抓到的不是测试噪声，而是三个**用户可感知**的缺陷。
每条都按"根因 → 修法 → 反证/回归锁 → 修复后证据"记录。

### 11.1 N-23：种子任务的 Quartz cron 无法被调度器装载（后端）

**证据链**：r2 末尾 backend 日志出现
`change_status: 调度器 add_job 失败，DB 已更新为运行，重启后生效 job_id=1
error=invalid cron expression: ... single number steps like "0/10" are not allowed`，
紧接着 `任务移除跳过：调度器中不存在 job_id=1`。`sys_job` 三条种子任务的 cron 是
`0/10 * * * * ?` / `0/15` / `0/20`（Quartz 风格），而调度器用 `croner` +
`Seconds::Required`，明确拒绝单值步长。结果是：用户在任务页点「启用」→ DB 变成运行态、
WARN 说"重启后生效"，但重启后仍然装不进调度器——**任务永远不会执行**。

**同族口径分裂**：`sys_job_service::calc_next_valid_time` 用的是 `Cron::from_str` 默认解析
（接受 5 字段），调度器 `validate_cron` 却要求 6 字段 ⇒ 5 字段表达式能通过 API 校验、
装载时必失败。两个解析器各写各的，正是"同一语义两处实现必然漂移"。

**修法**（`src/common/cron_compat.rs`，全仓唯一解析入口）：
- `normalize_quartz_cron`：`?` 仅在日/周字段换成 `*`；`0/N` ⇒ `*/N`；`N/M` ⇒
  `N-<字段上限>/M`（Quartz 的"从 N 起每 M 一次"），其余原样；无法识别的形态仍交给解析器拒绝。
- `parse_cron`：`Seconds::Required + dom_and_dow(true)`。调度器装载、任务下次执行时间、
  报表订阅三处全部改调它；`add_job` 把归一后的字符串交给 `Job::new_async`（只在校验侧归一
  仍会在装载侧失败）。
- 单测 6 条（种子三条、`?` 位置、显式起点步长、已兼容表达式逐字节不变、5 字段仍拒、坏步长仍拒）
  + 调度器 `validate_cron` 接受种子 cron + service `calc_next_valid_time` 与调度器同契约。

**修复后证据**：用新二进制跑 M88（含 job changeStatus 可逆切换）63✅/0❌；后端日志中
两条 job WARN **消失**，只余 M80/M88 的权限拒绝与不可达目标（均为设计内负路径）。
`backend-log-audit` 对 r2 跑出"仅这两条未登记"，对 r3 同窗口 0 未登记。

### 11.2 N-24：固定头部遮住内容区首行（前端布局）

**证据链**：M73「基本信息表单」连续两轮失败，Playwright 报
`#tags-view-container from .fixed-header subtree intercepts pointer events`；
几何实测 `header.bottom=121`、`app-main.top=84`、`#tab-basic.top=100..140` ⇒
页签中心点正好落在遮挡带。**真实用户点不动「基本信息」页签**（不是测试选择器问题）。
根因：公告横幅出现时头部高度从 84 涨到 121，而 `AppMain` 的 `margin-top` 硬编码 84px。

**修法**：`layout/index.vue` 给头部挂 `ResizeObserver`，实测高度写入
`--fixed-header-height`；`AppMain` 的 margin/height（含移动端 dvh 分支）全部读该变量，
保留 50/84 作为变量未就绪时的回落。**回归锁**：M73 新增
「编辑页首个页签不被固定头部遮挡」——用 `elementFromPoint` 判命中点确实落在 `#tab-basic`
内（修复后 `tabTop=137 / headerBottom=121`），而不是只点一下看有没有报错。

**同批修掉的测试自欺**：M73 原来用 `.app-container` 判"编辑页已加载"，而列表页也有该类 ⇒
点击没跳转时仍是 PASS；现改为"URL 命中 `/tool/gen-edit/index/<id>` **且** 编辑页独有的
`.el-tabs` 可见"，并把跳转等待从固定 2s 改为轮询 URL。

### 11.3 N-25：用户管理「刷新树列表」点了等于没点（前端缓存）

**证据链**：M89 点「刷新树列表」后 `clicked=true` 但 8s 内没有 `/system/user/deptTree` 请求。
根因：`deptTreeSelect` 被 `cachedApi` 包了 30s TTL，而树面板的刷新事件直接调它，
没有先失效缓存 ⇒ 30 秒内点击是空操作（部门管理页改部门时会失效缓存，但用户管理页
不会——用户看到的是"刷新成功"但树没变）。

**修法**：用户页新增 `refreshDeptTree()`：先 `refreshDeptTreeSelect()` 再 `getDeptTree()`，
模板 `@refresh` 改接它；挂载路径仍走缓存。M89 判据改为"点击后必须发出 200 请求且树仍在"
（修复前已实际转红，修复后 `http=200`）。

### 11.4 测试执行器自身的三个假红/假绿（r2 → r3 的差集来源）

| 模块 | r2 现象 | 根因 | 修法 |
|---|---|---|---|
| M64 | 头像裁剪器 2s 内不可见 | `vue-cropper` 是动态 import，图片解码 + chunk 加载在负载下 >2s | 轮询 10s（不是放宽为"对话框在就算过"） |
| M73 | 基本信息表单失败 | 头部遮挡（11.2）+ `.app-container` 假绿 + 固定 2s 等待 | 见 11.2 |
| M81 | 删除后 `HTTP n/a` | 响应监听在点击后才建立，DELETE <1s 返回时漏掉（`sys_oper_log` 证明删除成功） | 监听先于点击，且限定 `DELETE + provider 路径`；切换开关同法 |

**口径**：这三个是**测试执行器缺陷**，不是产品缺陷；r2 的 1263✅/3❌ 不能当作"产品回归"，
也不能把 r2 当"两轮确定性"的第二轮。r3 在修复后的同一产物上重跑，差集里只应出现
这三条 + 新增的 M89 行；其余判定必须逐条一致。

### 11.5 限流压测的请求体缺字段（由 operlog 判据抓到的执行器缺陷）

**证据链**：`operlog` 收口对账在窗口内发现 **20 条 `POST /system/user/totp/verify` HTTP 422**
（两次 segment 6 各 10 条，时间簇 22:05:02 / 22:19:05），而主套件本身全绿。根因是 F143
「敏感档打满返回 429」只用裸 fetch 发 `{code:'000000'}`，而 `TotpVerifyRequest` 的 garde
规则要求 `code` 与 `secret` **同时存在** ⇒ 请求在业务层之前被 422 拒绝。路由级限流中间件仍
照常扣桶，所以"第 11 次 429"的断言依然成立——**判据绿了，但它证明的只是"桶会空"，
没有证明"敏感端点真实业务失败路径也在消耗桶"**。

**修法**：
- F143 请求体补 `secret`（合法形状），让 10 次请求真正进入 verify 业务层；
- 断言从"出现过 429"收紧为"**非 429 状态必须全部是 400**"（`seen.every(...)`），
  这样请求体再次退化成 422/500 时用例当场红，而不是靠 operlog 事后发现；
- 修复后单跑 F143：状态序列 `400×10, 429`，7/7 通过（429 + Retry-After + 跨档不饿死）。

**历史行处置**：这 20 条 422 是"缺陷已修复、旧窗口审计行仍需定性"的场景。允许表新增可选
`until`（不含）字段：条目只对 `oper_time < until` 的历史行生效，之后同类信号**未登记即红**；
配套 3 条双向自检（until 前放行 / 当秒起转红 / 坏 until 形状拒绝）。此机制不用于放宽端点，
只用于给已修复缺陷的历史证据一个明确的日落时间。另有 10 条修复后产生的
"绑定会话已过期"400 按精确文案登记（F143 故意不做 setup，pending 缺失是正确结局；
成功启用链由 F20/F123 覆盖）。
