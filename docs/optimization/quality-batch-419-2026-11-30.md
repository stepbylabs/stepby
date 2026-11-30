# 质量批次 b419（2026-11-30）

> 开轮基线：`run-gates.py` 全量电池 **PASS 117 / FAIL 2 / UNRUN 8（127 把）**。两枚 FAIL
> （`prettier` / `prettiersynth`）是**本轮在途改动**被电池末尾扫到（`src/utils/stepby.ts`、
> `src/i18n/locales/en-US/monitor.ts` 当时尚未格式化），格式化后复跑归零；其余与 b418
> 收口一致，无产品回归。
> 节奏：本轮为变化面轮（b420 才满十轮全量）；后端跑变化面 libtest + 新增单测/集成测，
> 前端跑变化面 vitest + `vue-tsc` + `eslint`。

## 一、立案（回码取证）

| # | 缺陷 | 取证 | 根因 |
|---|------|------|------|
| 1 | **`[sys_log].*_retention_days` 配 0 会在每日清理轮清空整表** | 回码：`cleanup_expired_logs_inner` 把 `config.sys_log.retention_days` 直接代入 `now - Duration::days(n)` 作物理删除 cutoff；`n = 0` ⇒ cutoff = 此刻 ⇒ `delete_older_than(now)` 删光。同一函数里 `[log].file_retention_days = 0` 却是"显式禁用"（`cleanup_expired_log_files` 返回 `Ok(None)`）——**同一清理轮、同名族、相反语义** | 五个 `*_retention_days` 只有 `frontend_vital_retention_days` 做了 `>0` 校验（其注释已写明"`Duration::days(0)` 等于把整表埋点删光。一个笔误的负数造成数据销毁"），其余五个键**没有同一道防线**——同一族判据只写了一处。CI/单测看不见：SQLite 不校验任何东西，删除是合法 SQL |
| 2 | **清理入口"是否按区间"判据有三份，空白串会退化成全表删除** | 回码：`sys_logininfor_handler:239` / `sys_frontend_error_handler:178` 用 `begin_time.is_some() \|\| end_time.is_some()`；service 又把空白解析成 `None`，最终 `delete_by_time_range(None, None, scope)` ⇒ 删本租户全部行。`sys_oper_log_handler:155` 已是修过的版本（trim + 两侧齐备 + 倒置 400），并在注释里记录了旧缺陷 | b221 修 operlog 时没有横向检索到另外两个同类入口；三个 service 的严格度也不同（operlog 两侧齐备，另两个允许单侧/全空）。operlog 的注释本身就是"这个形状会清空全部"的实证 |
| 3 | **三页"清空"按钮都不带时间范围，用户筛了日期也删全部** | 回码：`views/monitor/operlog/index.vue:709` `cleanOperlog()`、`logininfor/index.vue:447` `cleanLogininfor()`、`frontendError/index.vue:486` 只在前端拼日期（后来者），后端三个端点**都支持** `beginTime/endTime` 却无人调用——能力死面 + 危险默认（登录日志无参分支是整表清空，operlog 保留 30 天、frontendError 保留 30 天） | 后端能力先落地（b221），前端只接了"无参清空"；三页的确认文案又都写着"清空所有"，把"筛完再清空"的预期固化成全删 |

## 二、修法（全部真实现，无占位）

| # | 落点 | 说明 |
|---|------|------|
| 1 | `stepby-axum/src/config/settings.rs:1778` | `SysLogConfig::effective_retention_days(field, value, default)`：`> 0` 原样返回，`≤ 0` `WARN` 点名键名与生效值后回落该键**文档默认值**。五个访问器 `retention_days()` / `frontend_error_retention_days()` / `audit_change_retention_days()` / `msg_send_log_retention_days()` / `web_hook_log_retention_days()` 全部经它 |
| 1 | `settings.rs:1842` | `frontend_vital_retention_days()` 的"是否真分档"比较改用**生效值**：错误档配 0 时其生效值是默认 7，若拿原始 0 比，`vital=7` 会被误判成真分档而拆成两条阈值相同的删除 |
| 1 | `stepby-axum/src/scheduler/mod.rs:541,2444,2515,2554,2579,2603` / `src/handler/sys_web_hook_handler.rs:412` | 全部生产读取点改走访问器（`config.sys_log.retention_days()` 等），保留局部变量名 `retention_days` 以免破坏既有形状锁 `chrono::Duration::days(retention_days)` |
| 1 | `settings.rs:3933` / `:4007` | ① `sys_log_retention_days_never_resolve_to_non_positive`：五个键 × `{0,-1,-365}` 必须落到各自默认值；合法值原样生效；错误档非法 + `vital=默认错误档` 必须回落单档。② `production_reads_retention_days_through_accessors`：扫全部生产 `.rs`（剔除 `config/` 与 `integration_tests/`），禁止 `…sys_log.<字段>` 裸读（其后必须紧跟 `(`）；采集面 >100 文件防塌 |
| 1 | `deploy/README.md:772` / `config/config.toml.example:307` | 写明取值契约：必须正整数；`≤0` 非法 ⇒ WARN + 回落默认；禁用清理用 `retention_mode="keep"`；与 `[log].file_retention_days=0`（文件轮禁用）语义不同，别互套 |
| 2 | `stepby-axum/src/common/cleanup_range.rs`（新模块） | `parse_cleanup_range(begin, end) -> Result<Option<CleanupRange>, ServiceError>`：两侧空白/缺省 ⇒ `Ok(None)`；恰好一侧有效 ⇒ 400 `error.common.cleanup_range_both_required`；两侧有效 ⇒ `parse_query_date` + `parse_cleanup_end`（结束日含全天、完整时刻含该秒，复用 datetime 单源）+ 倒置 400。i18n 两语言同步新增 `error.common.cleanup_range_*` |
| 2 | `sys_oper_log_service.rs:646` / `sys_logininfor_service.rs:284` / `sys_frontend_error_service.rs:492` | 三个 `*_by_range` 入口全部改调 `parse_cleanup_range`；`Ok(None)` 在**服务层**直接 400——即使调用方绕过 handler 直接调 service，也不可能出现 `delete_by_time_range(None, None)`。`logininfor` / `frontendError` 单侧由"开区间删除"改为 400（与 operlog 契约对齐） |
| 2 | `sys_oper_log_handler.rs:154` / `sys_logininfor_handler.rs:242` / `sys_frontend_error_handler.rs:182` | handler 的分支判据也改用同一函数（空白 ⇒ 走保留期清理；单侧 ⇒ `?` 直接 400）。删除 operlog 的内联 `has_range` 实现，三处只剩一份判据 |
| 2 | `cleanup_range.rs:163` | 形状锁 `all_range_cleanup_services_use_the_single_parser`：三个 `*_by_range` 函数体必须出现 `cleanup_range::parse_cleanup_range(`（缺一即红；用 `prod_scan::fn_body` 取函数体，注释已剥离） |
| 2 | `integration_tests/sys_log_clean_export.rs:230` | HTTP 级 `it_clean_partial_or_blank_range_never_wipes_table`：四个单侧 URL（frontendError/logininfor 各 begin/end）必须 400；`frontendError/clean?beginTime=&endTime=` 必须 200 + `affected=0` + 记录数不变（旧实现清空全部） |
| 3 | `stepby-vue/src/utils/stepby.ts:126` | `cleanupRangeParams(dateRange)`：两侧都有效才返回 `addDateRange({}, [begin,end])`（`params[beginTime]/params[endTime]`），任一侧空白 ⇒ `undefined`（走保留期清理）。与后端 `cleanup_range` 同判据 |
| 3 | `operlog/index.vue:705` / `logininfor/index.vue:445` / `frontendError/index.vue:483` | 三页 `handleClean` 改为：先算 `params`，确认文案按是否有区间切换（`*.tip.confirmClearRange` 带 `{begin}/{end}`），再把 `params` 传给 clean API。登录日志页原先"筛了 7 天却删全部"的路径消失 |
| 3 | `api/monitor/operlog.ts:22` / `logininfor.ts:31` | 两个 API 封装加可选 `params` 并透传（`params` 出现在 `request({...})` 对象里，不是只写在签名里） |
| 3 | `stepby-vue/src/views/cleanRangeWiring.guard.test.ts`（新） | 采集面由事实派生（扫全部 `.vue` 中调用三个 clean API 的页）+ 三个 API 文件：页面必须出现 `cleanupRangeParams(dateRange.value)` 且把 `params` 传给 clean API；API 签名必须收可选 `params` 且透传。合成双向：`cleanOperlog()` 无参 ⇒ 红；合规形状不误报 |

## 三、同类横向检索（四维，AGENTS 铁律 3）

| 维度 | 检索键 | 命中点与判定 |
|---|---|---|
| 同一判据（区间模式） | `begin_time.is_some()` / `end_time.is_some()` / `has_range` | 生产面仅三处清理入口，已全部改走 `parse_cleanup_range`；`grep` 复查生产源码已无 `begin_time.is_some()` 残留（仅新模块/测试注释里的历史说明） |
| 同一入口（按区间清理） | `*_by_range` / `delete_by_time_range` | `clean_oper_logs_by_range` / `clean_logininfors_by_range` / `clean_by_range` 三个服务入口全部调用单源解析并把 `Ok(None)` 判 400；`delete_by_time_range` 的其它调用点只在这三处（`grep` 全仓） |
| 同一入口（保留期 cutoff） | `Duration::days(` + 配置来源 | `scheduler` 的 6 处 `*_retention_days`、`sys_web_hook_handler` 的 1 处全部走访问器；`sys_audit_change_service` / `sys_frontend_error_service` 的 `days` 入参由调用方（已归一）提供；`common::log_file` 是 `u32` 且 0=禁用（文件轮，语义不同，已文档化）；统计类 `days` 均有 `clamp(1, 90/365)`，不构成删除 cutoff |
| 共享工具调用方 | `cleanupRangeParams` | 三个清理页是全部调用方（守卫测试按事实派生，新增清理页自动纳入）；`addDateRange` 的其它调用方（列表/导出）语义不变，未改签名 |
| 渲染分支 | `confirmClear`（三页） | operlog/logininfor/frontendError 三处确认文案均新增 `confirmClearRange`（zh/en 同步）；其它页面的 `confirmClear`（慢请求/缓存/调度日志等）不经时间区间，不改 |

## 四、候选排除（扫描后证伪，附证据）

| 候选 | 结论 | 证据 |
|---|---|---|
| `sys_web_hook` / `sys_audit_change` / `msg log` 也存在区间清理 | **证伪：不存在区间能力** | 三个 handler 的 clean 只收 `days`/`limit`，无 `begin_time/end_time` 分支（`grep` 全仓 `begin_time.is_some` 仅三处，已修） |
| `frontend_vital_retention_days` 同样漏校验 | **证伪：已有校验** | `settings.rs:1841` 的 `Some(d) if d > 0 …` + 既有单测 `sys_log_frontend_vital_retention_bucket_resolution`；本轮只把它的**比较基准**改为生效值，避免错误档 0 被误判为真分档 |
| 手动清理端点用用户输入的 `days` | **证伪：常量** | `OPER_LOG_CLEAN_RETAIN_DAYS` / `FRONTEND_ERROR_CLEAN_RETAIN_DAYS` 是常量；统计端点的 `days` 只进聚合查询且 `clamp(1, 90/365)`，不做删除 |
| 前端日期范围可能包含空串 | **确认存在（已防御）** | Element 清空通常给 `null`，但 `addDateRange` 对 `['','']` 会写 `beginTime=&endTime=`；新 `cleanupRangeParams` 两侧 trim 后为空即 `undefined`，后端 `cleanup_range` 同判据，双层兜底 |

## 五、验证

- 后端 `cargo check --all-targets --all-features` EXIT=0；`cargo fmt -- --check` FMT=0；`cargo clippy --all-targets --all-features -- -D warnings` **CLIPPY=0**（3m40s）。
- 单测：`cleanup_range` 6/6；`sys_log_retention_days_never_resolve_to_non_positive` 1/1；`production_reads_retention_days_through_accessors` 1/1；`range_cleanup` 5/5。
- 集成测：`it_clean_partial_or_blank_range_never_wipes_table` 1/1；`it_retention_cleanup_is_mutually_exclusive` 1/1（改为"造旧两行（3/2 天前）+ 保留 1 天"，0 值语义已废）。
- **全量 libtest**（改了共享 `config` 读取面，按纪律跑全量）：`cargo test -j 4 --workspace --lib` EXIT=0，**2947 passed / 0 failed / 1 ignored**，335.77s；governance 24 / migration 16 独立二进制另计。相对 b418 的 2938 增 9 = `cleanup_range` 6 + `settings` 2 + `sys_log_clean_export` 1。
- 前端：`cleanRangeWiring.guard.test.ts` 4/4；`stepby.time.test.ts` 40/40；受影响 6 文件 **68 passed**；`vue-tsc --noEmit` 无输出；`eslint` 改动文件无输出；`prettier --check` 通过。
- 变化面门禁：**PASS 49 / FAIL 0 / UNRUN 0**（242s，含 prettier 本体与合成、doc 族、heading、mdtable、nclaim、dupdoc、docnum、eol、rusthyg、iflet、placeholder、prodsynth、recover、tenant、sensit、cfgstruct、dialect、pgscan、cicheckout、pcdisc、tz、console、viewreach）。
- `doc_baseline_check --gate` / `doc_delta_guard` 均 0；基线同步为 **2947**（AGENTS/TESTING/current-baselines.json 三处）。

## 六、落地与收口

| 仓 | hash | 内容 |
|---|---|---|
| stepby-axum | `1e69465` + `5504944` + `6a2854a` | 保留期非法值收敛 + 清理区间判据单源 + 集成测/形状锁（16 文件） |
| stepby-vue | `8702f0a` | 三页清理按时间范围 + 共享参数判据 + 守卫（10 文件） |
| 根仓 | `3996afb` + `0eb25e3` | 台账 + CHANGELOG + 部署文档/示例配置 + 基线 2947 + 子仓指针 + 租户审计快照 |

- **变异三刀（全部当场红，`cp` 还原 + `touch` 复绿）**：① `effective_retention_days` 的 `value > 0` 改成 `>= 0` ⇒ `sys_log_retention_days_never_resolve_to_non_positive` 红；② `sys_frontend_error_handler` 的区间判据回退成 `begin_time.is_some() || …` ⇒ HTTP 集成测红（空白串被 400 拒绝，而非回落 30 天保留期）；③ operlog 页改回 `cleanOperlog()` ⇒ `cleanRangeWiring` 红。
- **悬挂提交**：vue 提交时 lint-staged 留下 1 枚备份 `b615688`（tree=`1b8274a` = HEAD `8702f0a` 整树、`git diff` 空输出）——按「先归档、再登记」并入 `refs/archive/lint-staged-backups`（链尾 `e026f51`），`dispositions` 写入逐枚证据；`--update-baseline` 后复审 **27 枚 = 基线，无新增**。
- **基线同步**：`AGENTS.md` / `TESTING.md` / `docs/optimization/current-baselines.json` 同批更新为 **2947**；`tenant-audit.json/report.md` 为门禁重扫产物（601→602 文件，无新增候选）。

## 七、挂账

无。

## 八、过程记录

- **同一族判据只写在最显眼的那一处**：`frontend_vital_retention_days` 的注释把"`Duration::days(0)` 会把整表删光"写得明明白白，但主键 `retention_days` 自己没这道防线——写注释的人知道危险，却没把判据推广到同族五个键。**注释里的危险认知不是防线**。
- **"修过一个入口"不等于"这一类入口都安全"**：operlog 的清理注释甚至记录了"空串 ⇒ 清空全部"的旧缺陷，但 logininfor/frontendError 两个同类入口仍保留原形状。b221 的修复没有连带检索，本轮才算真正收口（三处只剩一份判据 + 服务层类型级兜底）。
- **能力死面也是缺陷**：后端三个清理端点的区间能力从 b221 起就没有前端调用方，而页面确认文案写"清空所有"——"支持但不可达"与"没有"在用户侧同形；本轮把能力接上，并把文案按区间切换。
- **0 的两种语义**：`[log].file_retention_days=0` = 禁用，`[sys_log].retention_days=0` = 删光。同名族相反语义是配置面的经典陷阱；解法不是"再加一个 bool"，而是**非法值回落 + 唯一禁用开关（`retention_mode=keep`）**，并把契约写进部署文档与示例配置。
