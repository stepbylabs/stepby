# 质量批次 b346（2026-11-26）— 录制采集 PAT 收口 + 今日日界单源 + 深链死路显式化

> 轮次定位：**变化面轮**（上一次全量 b337；b338–b346 均为变化面，全量留给 b347 前后）。
> 起点：根仓 `599cfdd` / axum `6dc1d75` / vue `d115634`，三仓干净、gitlink 一致、悬挂 `red=[]`（24 枚均在基线内，无新增）。

## 〇、深审与裁决

四路只读深审（后端可靠性 / 前端 UX / 多租户与权限 / 工程卫生）并行，候选**逐条回码**到 `file:line` 后才进裁决。

| 路线 | 候选 | 裁决 |
|---|---|---|
| 安全 | 录制采集中间件用裸 `perms.any(p == "*:*:*")` 授权，PAT scope 完全不参与 | **成立并落地**（B1，并连带收口 `permission.rs` §5 的同形状短路） |
| 后端 | 「今日/近 N 天」统计三套日界：dashboard 走 UTC、列表筛选与任务统计走本地 | **成立并落地**（B2，15 处收敛 + 2 把锁） |
| 后端 | 用户名查重预检位于 RBAC 写闸之外（浪费型竞态） | **成立并落地**（B3，连带 role 同族） |
| 后端 | `ip_locator.locate()` 在 async 请求路径上做 mmap 查询（未包 `spawn_blocking`） | **不立项**：见 §二，冷页阻塞是理论面，`locate` 内部索引查找是内存读；改签名要为 4 个调用点引入 async 传染，收益不抵风险，登记翻案条件 |
| 后端 | 在线会话 `login_time` 解析失败折 0 ⇒ 前端显示 1970-01-01 | **不立项**：触发面是"运维手工改 Redis / 跨版本脏数据"，且值为 0 时排序落末位不误导；已在 §二记为已知形态 |
| 前端 | 用户详情抽屉无取数代次，先发响应后到会覆盖后一个用户 | **成立并落地**（F1） |
| 前端 | 授权页加载失败/深链非法时"提交"仍可点，发出 `{userId: undefined}` | **成立并落地**（F2） |
| 前端 | 代码生成编辑页非法 `tableId` 停在可编辑空表单，无提示无回退 | **成立并落地**（F3） |
| 前端 | 字典下拉加载失败"页面零提示"会误导用户清空字典关联 | **证伪**：`getDictOptionselect` 走 request 拦截器，失败已由 `errorHub` 统一 toast；页面 catch 只留 DEV 日志正是 b324 去重纪律，再弹一条才是双重报错 |
| 工程 | `package.json` 的 `resolutions: { quill: 2.0.2 }` 是 yarn 字段，pnpm 根本不读 | **成立并落地**（G1，实装 2.0.3 与声明 `^2.0.3` 一致，该块纯属误导） |
| 工程 | `@types/dompurify` 是 deprecated stub、`@types/prismjs` 放错段 | **成立并落地**（G2） |
| 工程 | 两处测试用固定 `setTimeout(50/60)` 等异步收尾 | **成立并落地**（G3，改 `vi.waitFor`） |
| 后端 | AI chat/replay 与分片上传回显内部 IO 原文 | **证伪**：AI 侧错误链已在 `error.rs` 收敛为稳定文案 + 原文进日志；上传侧 `io::Error` 的 Display 只含错误码不含路径（已回码核对） |
| 工程 | 根目录约 1075 个未跟踪调试产物 | **不立项（清理）**：全部被 `.gitignore` 覆盖、未进版本库，属工作区卫生；本轮不动用户文件，只在 §二 记录建议动作 |

## 一、落地项

### B1（P1）录制采集授权漏 PAT scope——缩权令牌仍可采集任意接口的明文载荷

`middleware/op_recording.rs` 是**旁路**中间件：不走 `PERM_ROUTE_TABLE` 的路由级判定，也没有 handler 权限检查，改造前自己写了一遍超管判定：

```rust
let is_super = perms.iter().any(|p| p == "*:*:*");
if !is_super && !perms.iter().any(|p| p == RECORD_PERM) { /* 403 */ }
```

于是管理员给 PAT 缩到 `["system:user:list"]` 之后，持有人仍可带 `X-Record-Into` 采集**任意**受保护接口的请求体（改密、授权、批量删除的明文载荷都进 `sys_op_recording_step`），随后经录制详情/导出这一低权限面读回。b320 已把"仅登录路径 + 查权限串"的判定收敛到 `permission::effective_perm_allows`（middleware §6 / global-search / flow 三处同调），本处是当时漏掉的第四个入口。

**修法**：抽出 `capture_permission_allows(pat_scopes, permissions)`，内部即调 `effective_perm_allows(.., RECORD_PERM)`；中间件改调它。抽出纯函数是为了让"超管 + 受限 PAT"这一支能直接单测——不抽就只能靠整套集成测试，那种用例最容易写成"跑了但没断言到点子上"。

**守卫**（两把，均在 `middleware/op_recording.rs`）：
- `capture_permission_allows_honours_pat_scope`：四象限行为断言——普通登录态按权限串；**超管 + 受限 PAT 必须拒**；PAT 明确含 `tool:recording:record` 必须放；`tool:*` 通配必须放（防"修过头把所有 PAT 都拒掉"）。
- `production_code_never_hand_rolls_superadmin_permission_checks`：扫全部生产码，`== "*:*:*")` 与 `matches!(p, "*:*:*")` 两种形态**只允许**出现在 `sys_pat_service.rs`（签发侧的 scope 候选构造，非授权判定），且该登记必须仍能命中一次（活性检查，防悬空豁免）。

**这把锁立刻抓到了第二处**：`middleware/permission.rs` §5 的 `if !is_pat && is_superadmin { return Ok(next.run(req).await) }`。它与 §6 的谓词当时等价（`*:*:*` 在谓词内部已命中），所以行为上看不出问题；但它是一条**绕过单一事实源的路径**——任何人把 §6 改严（给 PAT 加维度约束、给超管加租户边界），§5 的早退就原样放行，成为无人复审的后门。**已整段删除**（连"本请求是不是超管"的判断一并交出，只剩 `is_pat` 供拒绝日志标注），三种身份此后走同一个谓词。

### B2（P2）「今日/近 N 天」三套日界——同一屏两个数字永远差一段

`+08` 部署（本仓 Dockerfile / compose / helm 均置 `TZ=Asia/Shanghai`）下：

| 口径 | 改造前的日界 | 落在哪个窗口 |
|---|---|---|
| 登录日志/操作日志/前端错误的**列表日期筛选** | `Local`（本地） | 北京 00:00 … 24:00 |
| 任务执行统计 `sys_job_service::stats` | `Local`（本地） | 同上 |
| dashboard「今日异常 IP」「今日登录」「新增用户趋势」 | `today_utc()` | **北京 08:00 … 次日 08:00** |
| 操作日志/登录日志**趋势图分桶** | `DATE(utc_col)` | 同上（每天 08:00 换日） |

管理员把卡片数字与按"今日"筛出的列表对账永远差一段；凌晨的爆破完全不计入"今日异常 IP"——值班看到的是"今天很安静"。这是 b338「同一张卡的多个数字必须同窗口」纪律在**跨模块**上的同族违约。

**修法**（口径单源化，不是逐点补丁）：
- `common/datetime.rs` 新增四个入口：`today_local()`（用户日历意义上的今天）、`local_day_start_utc(date)`（本地零点 → 库内 UTC，DST 空档逐分钟探测，与所有日期筛选同一实现）、`local_day_key(utc)` / `local_day_date(utc)`（Rust 侧分桶，走 `Local.from_utc_datetime`）、`day_bucket_sql(dialect, column)`（SQL 侧分桶，三方言各自把时间戳平移 `local_utc_offset_minutes()` 再格式化）。
- 15 处统计点改走上述入口：`sys_logininfor::{daily_stats, count_today_failed_ips}`、`sys_oper_log::stats_daily`、`dashboard_service::{week_begin, trend_begin}`、`sys_oper_log_service::stats_window_start` 与合规报告周期、`sys_frontend_error_service::get_stats` 的默认窗口、`sys_report_board_service::src_user_growth`、`sys_job_service::stats` 与 `aggregate_job_stats` 的分桶。
- 三处 SQL 分桶（logininfor / operlog）改为 `day_bucket_sql` 生成，**下界与分桶用同一个偏移**——只改下界不改分桶时，第一天的数据会挂到 UTC 日键上，Rust 侧按本地日期回填 ⇒ 图表少一天而接口照常 200。

**守卫**（均在 `common/datetime.rs`）：
- `user_visible_day_windows_never_use_the_utc_boundary`：生产码出现 `::today_utc()` 即红（定义处 `fn today_utc()` 不含 `::`，天然不误伤），并要求扫描面 ≥200 文件（防目录改名后空转）。
- `local_day_start_round_trips_to_local_midnight`：本地日界换回本地必须是当天 00:00；非零偏移时区额外断言"不等于 UTC 日界"（CI 常跑 UTC，只靠"插一条凌晨数据"会在那里假绿）。
- `day_bucket_sql_embeds_the_same_offset_in_all_dialects`：三方言都带同一偏移 + 列名，且三种写法互不相同（同一串返回三遍说明其中两个方言语法必错）。

`today_utc()` 保留但文档改写为"只给纯 UTC 语义（保留期截止等）"，明确禁止用于用户可见统计。

### B3（P2）唯一键查重预检在写闸之外——白付 Argon2 与租户配额事务

`sys_user_service::add_user` 的用户名查重在 `acquire_rbac_bind` **之前**：两个并发同名创建都能通过预检，后到者靠 `uk_sys_user_name` 兜底（结果正确），但白付一次 Argon2（`spawn_blocking`，约百毫秒 CPU）与一次租户配额事务后才回滚。这与同在文件里的 b338 注释自相矛盾——那段注释明写"闸必须早于所有父行存在性/归属校验"。

**修法**：查重挪进闸内（双检），Argon2 留在闸外。取舍写明在注释里：hash 进锁会把"创建用户"整体串行化（批量导入逐条走本函数），同名并发极罕见，多算一次 hash 远小于锁内做 CPU 密集活。

**同类横查**：`sys_role_service::add_role` 的 `role_key` 查重同位置同缺陷（闸在查重之后），一并移入闸内；`sys_dept_service`（无 RBAC 闸，靠父行 + 唯一索引）与 `sys_post_service`（闸已在事务前）核实无需改动。

### F1（P2）用户详情抽屉无取数代次——旧响应覆盖新用户

`views/system/user/view.vue::load()` 直接 `Object.assign(info, res.data)`，既无 `createLatestGuard` 票据也不比对 `currentUserId`。`open()` 是 `defineExpose` 的公开入口（列表每次点行都调），两次交错时先发的响应后到会把 A 的手机号/部门/角色写进 B 的抽屉——"看错人"级别的误导。b185 已在 `useCrudTable` 为同一形状立过案，本页是手写详情因而漏网。

**修法**：接 `createLatestGuard`，三段判票（数据 / 失败 / loading 终态）。旧代次连 `loading` 都不能改——否则新请求还在飞时屏上先闪一下"读完了"。

**守卫**：`userViewDrawer.test.ts` 新增 ⑥（先发后到不得覆盖，且不得误报失败）与 ⑦（旧代次失败后到不得把已成功渲染的新数据打成失败态），用 deferred promise 精确控制到达顺序。变异（删掉成功路径的 `isCurrent` 早退）→ ⑥ 精确转红，还原后 7/7 绿。

**同类横查**：全仓 `defineExpose` 的手写抽屉里，`notice/ReadUsers.vue` 与 `role/selectUser.vue` 都已接 `listGuard`（写法与本轮修法逐字同形）；`view.vue` 是唯一漏网。

### F2（P2）授权页加载失败/参数非法时"提交"仍可点——发出 `{userId: undefined}`

`views/system/user/authRole.vue::submitForm()` 用 `userId!` 非空断言骗过 TS，而 `form.userId` 只有 `getAuthRole` 成功才有值：加载失败或深链参数非法时点"提交"，发出 `{userId: undefined, roleIds: ''}`，用户得到一条与角色无关的报错；更糟的是空表还在暗示"这个用户没有角色"。

**修法**：① `submitForm` 加运行时判据（类型断言不能当判据）；② 按钮 `:disabled="!form.userId || loadError"`；③ 深链参数非法走 `invalidParam` 态——`el-result` 明确提示 + **只给"返回"**（重试必然还失败，给了就是假入口）。

### F3（P2）代码生成编辑页非法 `tableId` 停在可编辑空表单

`views/tool/gen/editTable.vue::onMounted` 在 `tableId === 0` 时整段什么都不做：`loadFailed` 保持 false，页面呈现"基本信息 + 字段列表全空"的**可编辑**表单，无提示、无重试、无返回；用户从旧书签/截断 URL 进来只会对着空表单，还可能直接点保存。

**修法**：非法分支置 `invalidParam`，整卡替换为 `el-result`（文案与 F2 共用 `common.invalidParam`，只给返回）。与"读失败"（可重试）严格分开。

**守卫**：新增 `editTable.invalidParam.guard.test.ts`（形状锁四条：状态位存在、非法分支置位**且 return**、模板整卡替换且卡内无"重试"、`loadDetail` 只出现在合法分支且在判据之后）。用形状锁而非挂载测试的理由写在文件头：本页 setup 依赖 Sortable + 两个子表单 + 路由 + 未保存守卫，为一条 if 搭整套夹具不划算，而这条链没有中间计算；挂载级行为断言由依赖更少的 `authRolePage.test.ts` 覆盖同族。

**同类横查**：全仓 8 处 `toPositiveInt(route...)` 深链解析逐点核实——`monitor/job/log.vue`（有失败态 + 重试）、`system/dict/data.vue`（有 `else if` 分支走列表）、`notice-center`（`query.id` 可选，无 id 即不打开详情）、`gen/index.vue`（`pageNum` 可选）、`role/authUser.vue`（非法 roleId 使列表自然为空，与"该角色无用户"同形——登记为可接受，因该页没有"提交"按钮，不会写出错误数据）。真正需要"死路"语义的只有本轮的 F2 / F3 两处。

### G1（P3）`package.json` 的 `resolutions` 是死配置

`"resolutions": { "quill": "2.0.2" }` 是 yarn 字段，本仓 `packageManager: pnpm@11.15.1` 且**没有** `pnpm.overrides` ⇒ 该块从未生效：`dependencies` 声明 `quill: ^2.0.3`、实装 2.0.3、`resolutions` 却号称钉 2.0.2。三方矛盾会让后人误以为"quill 已回滚到 2.0.2"。已删除（实装与声明一致，无 pin 需求），`pnpm install --lockfile-only` 同步 lock。

### G2（P3）`@types` 放错段 + 一个 deprecated stub

`@types/dompurify` 在 `dependencies`，而 `dompurify@3.4.17` 自带 `types`，该包官方已标 deprecated "stub types definition"；`@types/prismjs` 同样在运行时依赖段（项目其余 `@types/*` 均在 `devDependencies`）。删掉 dompurify 的 stub、把 prismjs 移入 devDependencies，lock 同步，`check-vuetsc` 0 条。

### G3（P3）两处测试用固定 sleep 等异步收尾

- `MarkdownEditor/index.a11y.test.ts`：`await new Promise(r => setTimeout(r, 50))` 等 onMounted→nextTick 的注入，注释自述"等注入完成"却用固定时长——慢机器假红、快机白等。改 `vi.waitFor`（断言输入区真的出现，timeout 3s / interval 20ms）。
- `ErrorBoundary/errorBoundary.test.ts`：轮询等请求完成后紧跟无条件 `setTimeout(60)`。改为对**终态本身**轮询（页面保留 + 错误 UI 不出现 + 子组件还在），判据与等待对象同一件事。

### B2 补充（全量轮抓出的三个同族漏网点）

首次全量 lib 轮把 B2 的三处"只改窗口没改分桶"全部抓了出来，逐个修复：

| 漏网点 | 症状 | 修法 |
|---|---|---|
| `repository/sys_frontend_error.rs::stats_daily_errors` | `GROUP BY strftime(create_time)` + 序列起点取 `begin_time.date()` ⇒ 默认窗口返回 **8 桶**（断言 7） | 分桶改 `day_bucket_sql`；起点/天数改 `local_day_date` |
| `service/dashboard_service.rs::bucket_create_trend` | 键 `ct.format("%Y-%m-%d")`（UTC 日）与已改本地的 `trend_begin` 错位一天 | 键改 `local_day_key`，序列起点改 `local_day_date(begin)` |
| `integration_tests/sys_frontend_error.rs::it_stats_window_follows_explicit_range` | 用 UTC 字面量 `00:00`/`23:59:59` 造区间，在 +08 下按本地日折算成 3 天（断言 2） | 区间端点改由 `local_day_start_utc` 换算（与页面筛选的真实链路一致） |

这正是"只改一处视为未完成"的实例：三处若留一处，图表就少一天而接口照常 200。

## 二、证伪与不立项

| 候选 | 结论 | 证据 |
|---|---|---|
| 字典下拉失败"零提示" | 证伪 | `getDictOptionselect` 走 request 拦截器，失败已被 `errorHub` toast；页面 catch 留 DEV 日志是 b324 去重纪律 |
| AI chat/replay 回显 anyhow 全链（含 SQL） | 证伪 | `common/error.rs` 的 `From<DbErr>` 把非唯一冲突一律折成 `error.common.db_failed` 稳定文案，原文只进日志 |
| 分片上传回显 `io::Error` 原文 | 证伪 | `std::io::Error` 的 Display 只含错误码与简短描述，不含完整路径；与 Redis 分支的严格度差异不构成泄露 |
| `ip_locator.locate()` 未包 `spawn_blocking` | 不立项 | 冷 mmap 页的 major fault 是理论面；`locate` 主体是内存索引查找，实测调用点均为单次（在线会话列表为 N 次但 N 有上限）。翻案条件：有 pp99 尾延迟归因到 worker 阻塞的实证 |
| `login_time` 解析失败折 0（前端显示 1970） | 不立项 | 触发面是手工改 Redis / 跨版本脏数据；0 值排序落末位不误导主要信息。已在下方"已知形态"记录 |
| 根目录 1075 个未跟踪调试产物 | 不清理 | 全部被 `.gitignore` 覆盖、`git status` 未跟踪项为 0；本轮不动用户文件。建议动作见 §五 |

## 二·五、预先存在的全量轮失败（本轮一并修复）

首次全量 lib 轮（Redis 就绪后）除本轮改动引入的 2 项外，还暴露 4 项**改造前就已存在**的失败——b341 的"AI 测试连接改走草稿通道"改了代码却没跟新三把锁的期望，而之后几轮都是变化面，没人跑过全量：

| 锁 / 用例 | 失败事实 | 修法 |
|---|---|---|
| `upload_config_service::draft_and_stored_entries_each_have_a_registered_consumer_set` | 草稿消费者实测 2 处（多了 `src/ai/handler.rs`）、已存消费者实测 1 处（少了 `src/ai/handler.rs`） | 两个集合按当前代码逐字更新，并在注释里写清"AI 走草稿、上传配置走草稿、`/health` 走已存"三条通道各自的归属 |
| `outbound_metrics_guard::client_construction_sites_are_fully_registered` | 登记 `ai/config_service.rs::test_connectivity`，实测宿主函数已改名为 `probe` | 登记表跟着改名（`OutboundGuard::start("ai_config_test")` 的 needle 仍在 `probe` 内，故结局判据依然成立） |
| `outbound_metrics_guard::every_registered_site_records_an_outcome` | 同一根因（`test_connectivity` 找不到函数体） | 同上 |
| `fail_closed_guard::background_spawn_tasks_are_guarded_or_explicitly_exempted` | WebHook 两处派发裸 `tokio::spawn` 的豁免 needle 写的是 `let Ok(_permit) = gate.acquire_owned().await`——b345 把取闸下沉到 `deliver_body()` 后该行已不存在，豁免变悬空 | 豁免锚点改为两条派发轨道各自的 `.deliver(...)` 调用（严格一一对应），理由按现状重写（超时由 per-hook `timeout_secs` 负责、许可随栈归还、结局有审计与指标） |

四项都不是本轮改动引入，但按"预先存在的问题也要一并修复"一并闭环；修的是**锁与代码的对账**，没有放宽任何判据（豁免仍是函数级 needle，不是文件级白名单）。

## 三、同类横向检索（铁律 3，四维度）

| 落地项 | ① 同一判据 | ② 同一入口 | ③ 渲染分支 | ④ 共享工具 |
|---|---|---|---|---|
| B1 | 全仓 `== "*:*:*")` / `matches!(p,"*:*:*")` 形态扫描：`permission.rs` §5（已删）、`sys_pat_service.rs`（签发侧，登记 + 活性） | `effective_perm_allows` 生产调用点 = §6 / global-search / flow / 录制，四处口径一致 | 无 | 谓词语义未改，其单测（超管/精确键/scope 交集）全绿 |
| B2 | `today_utc()` 15 处全改；`Local::now().date_naive()` 生产码仅剩 job stats（已改单源）；`DATE(col)` / `format("%Y-%m-%d")` 分桶两处收进 `day_bucket_sql` / `local_day_key` | dashboard / operlog / logininfor / frontend_error / report_board / job stats 六条链路同一窗口 | 前端无需改（日期由后端给） | 新增 4 个函数 + 3 把锁；`parse_local_date_to_utc_naive_with_bias`（列表筛选）保持不变，与新入口经 `resolve_local_naive` 同源 |
| B3 | 唯一键查重与写闸顺序：`add_user` / `add_role` 两处同一缺陷（均修）；`sys_post` / `sys_dept` 核实无同形 | 两条 create 链路 | 无 | `write_guard` 语义未改 |
| F1 | 手写详情取数代次：`ReadUsers` / `selectUser` 已接、`view.vue` 本轮补上 | 三个按 id 取详情的暴露入口 | 抽屉/对话框各自模板，无共享分支 | `createLatestGuard` 未改 |
| F2/F3 | `toPositiveInt(route...)` 8 处逐点裁决（见 F3 横查） | 两个深链编辑页共用 `common.invalidParam` 文案与"只给返回"语义 | 两处 `el-card` + `el-result` 同形 | i18n 新增键 zh/en 对齐 |
| G1/G2/G3 | `resolutions` 全仓仅此一处；`@types` 段位全量核对；测试内固定 `setTimeout` 残留已清零（本轮两处） | package.json 单文件 + 两个测试文件 | 无 | vitest 版本支持 `vi.waitFor`（4.1.11） |

## 四、验证断面

- axum：`cargo fmt --all -- --check` 通过；`cargo clippy -j 4 --workspace --all-targets -- -D warnings` **0 warning**；`cargo test --lib` **2685 passed / 0 failed / 1 ignored**（含 460 余个集成用例，Redis 由 WSL 内 `redis-server` 提供：本机无 Docker，WSL 监听 6379 并置 `requirepass stepby123` 与 `config/config.toml` 的 `[redis].url` 对齐）。
- 变异实证 2 次（后端）：把 `capture_permission_allows` 改回"忽略 pat_scopes 的裸判定" ⇒ `capture_permission_allows_honours_pat_scope` 精确转红，还原后 4/4 绿；形状锁本身在落地过程中**真实抓到** `permission.rs` §5 短路（不是合成变异）。
- vue：变化面 4 个测试文件 **18 例**绿（userViewDrawer 7 / authRolePage 7 / editTable.invalidParam 4 / 见下）；i18n 与视图面 10 文件 **96 例**绿；组件 2 文件 **12 例**绿；`check-vuetsc` 0 条（基线 0）；eslint 0；prettier 0（3 个文件已按仓库配置格式化）。
- 变异实证 2 次（前端）：删掉详情抽屉成功路径的 `isCurrent` 早退 ⇒ 竞态用例转红；删掉 `submitForm` 的 `!form.value.userId` 运行时判据 ⇒ "没有 userId 时不得发请求"转红。均还原复绿。
- 门禁静态族：`rust_hygiene_scan`（改锚点后无未命中豁免）、`placeholder_flag_scan --gate`、`config_parity_scan --gate`、`dialect_audit --gate`、`n_ref_check`、`n_claim_check`、`doc_dup_guard --gate`、`md_surface --consistency`、`doc_entry_glue_scan --gate`、`e2e_flag_discipline`、`doc_heading_guard`、`md_table_guard`、`doc_baseline_check --gate`、`eol_discipline`、`doc_delta_guard` 全部 PASS。
- 悬挂：本轮 vue 提交的 lint-staged WIP 备份 `6f1b42c`（树 `0e145ad` = HEAD `68e233d` 整树、diff 空）已并入 `refs/archive/lint-staged-backups`（tip `3834e84`），dispositions 逐枚登记；复审 `red=[]`。
- 真实进程冒烟（`cargo build --bin` 后以 `config/config.toml` 默认档启动：SQLite + `[cache].mode=local`）：`/health` → `{"status":"UP","db":"UP","redis":"UP"}`、`/ready` 200、`/captchaImage` 200、`/metrics` 200、**未带 token 访问 `/system/user/list` → 401**、`/login` 错误口令 → `{"code":401,"msg":"用户名或密码错误","trace_id":"…"}`（认证链、错误码与 trace 贯穿都成立）。启动期迁移与种子无报错；认证后的业务链路由 460 余个集成用例（真实 DB + Redis + HTTP）覆盖。

## 五、终态

- stepby-axum：`4229079`（17 文件，+546/−150）
- stepby-vue：`68e233d`（12 文件，+329/−73）
- 根仓：`5573cf3`（台账 + CHANGELOG + 门禁锚点 + 悬挂证据 + 双仓指针）、`36714dd`（终态回填）、`d42d922`（真实进程冒烟断面）
- 三仓工作树干净；gitlink 与子仓 HEAD 逐字一致（axum `42290796541c` / vue `68e233d7e61f`）
- 悬挂审计：合计 24 枚全在基线，本轮 lint-staged 备份 `6f1b42c` 已归档并入 `refs/archive/lint-staged-backups`（归档 tip `3834e84`，覆盖 226 枚），`red=[]`
- 门禁静态族全 PASS（清单见 §四）

## 六、经验

- ㊿+2 **旁路入口必须自查权限口径**：不走 `PERM_ROUTE_TABLE` 的中间件最容易被漏，因为它"看起来只是录个日志"。形状锁要扫**行为形态**（`== "*:*:*")`）而不是变量名，才能连 §5 那种"当前等价、未来成后门"的短路一起抓出来。
- ㊿+3 **日界是产品概念，不是存储概念**：库内 UTC 与"用户说的今天"必须分开两个函数，且分桶（SQL / Rust 两侧）与窗口起点必须同源。只改窗口不改分桶，会让图表比原来更错（少一天，且 200 照旧）。
- ㊿+4 **类型断言不是运行时判据**：`userId!` 掩盖了"加载失败就没有 id"，按钮可点 + 处理函数不挡 = 发出注定失败的请求。可点性由数据决定，不由类型决定。
- ㊿+5 **"重试必然失败"的分支不要给重试按钮**：参数非法与读取失败是两种死法，前者只能"返回"。混在一起就是 b343 立过的"假入口"。
- ㊿+6 **固定 sleep 是负资产**：它在快的机器上白等、慢的机器上假红，而且把"等多久"写成常量会让判据从"状态成立"退化成"时间到了"。`vi.waitFor` 的断言对象就是判据本身。
