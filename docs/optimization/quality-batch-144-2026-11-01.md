# 批次一百四十四（b144）· 2026-11-01 · 增量轮

> 档位：**增量轮**（未整跑 84 把电池、未整跑浏览器全量）。
> 本轮判据取数口径见 §4；下一次全量轮 = **b150**。

---

## 0. 一句话

把"读失败被折成空集合 / 兜底值 / 未启用"这一族**假成功**从后端边界层清出去（A1–A3、A6 六条读点），
给任务状态机装上"终态是终点"的条件 UPDATE（A5），给调度器补上"租户不得触发平台专属任务"的档位闸
（多租户铁律的直接落点），把投递类出站收敛成**一条重定向安全 + 内嵌根证书回落 + DNS 守卫**的唯一通道
（B1，实测 9 处裸构造），并让前端"编辑对话框的详情读"与列表取数成为**两条各自判票的时间线**；
所有修复同时补上"判据的采集面必须由事实派生"的锁，其中三条锁的第一次真跑就抓出了**真实缺陷**
（acme/outbox 缺 DNS 守卫）与**判据自己的洞**（邮件镜像读错了比较面）。

---

## 1. 立项与取证

### 1.1 A1｜TOTP：存储故障被写成"这个用户没开 TOTP"

`src/handler/totp_handler.rs` 的 `status` / `verify` / `enable` / `disable` 四条链各自读
`totp:enabled:{user_id}`，改造前三处把 `Err` 折成 `false`（= 未启用），第四处（`disable`）折成 **404**。

- 用户侧症状：SharedStore 抖动时，已开 TOTP 的用户被告知"未启用"，于是**第二次因素被跳过**，
  登录只验口令——这不是"降级"，是把"我查不到"变成"这条保护不存在"。
- `disable` 报 404 的另一半代价：管理端把一次服务故障读成"这个用户根本不会有 TOTP"，
  于是回收动作**看起来完成了**，实际什么都没撤。
- 落法：`map_enabled_lookup` 是**唯一映射点**（三态：`Enabled / NotEnabled / Unavailable`），
  读失败一律 **503**（AGENTS C.8 契约 + B.1 fail-closed）；
  形状锁 `storage_failure_is_never_reported_as_not_enabled` 扫全 `src` 生产码，
  断言"存储故障 → 404 未启用"这一形状**全仓不存在**（含合成双向 + 采集面下限）。

### 1.2 A2｜批量导入的初始口令：兜底值只属于"没配"，不属于"读不出来"

`src/handler/sys_user_handler.rs::resolve_import_default_password`：
改造前读 `sys.user.initPassword` 失败时静默回退到硬编码兜底值，随后**用它创建账号并写库**。

- 后果比 A1 更硬：一次配置读失败会把整批新用户的初始口令设成运维以为已经改掉的那个值，
  而界面显示"导入成功 N 条"——口令是可猜测的，且没有任何一处留下"这批用的是兜底值"的痕迹。
- 落法：三态返回（配置值 / 未配置→兜底 / 读失败→上抛 503），
  读失败时**一条都不创建**；`sys_config_service.rs:329` 的旧注释
  （"读不到就用默认值，属正常路径"）同步订正——旧注释正是这一族的成因。

### 1.3 A3｜部门子树读失败被折成空集合 = 租户过滤整条被跳过

`src/service/sys_user_service.rs` 三处 `build_conditions` 前置的部门子树读取，
改造前 `Err ⇒ vec![]`。空子树喂给 `Column::deptId.is_in([])` 之前先经过
"集合为空则**不加这条谓词**"的分支——于是**读失败 = 越过滤 = 看见全部用户**。

- 这是 AGENTS 铁律「多租户」里"先读后派生写"的读侧断面第三形态（b74 B5 两例之后）。
- 落法：三处一律上抛；形状锁把"子树读失败折成空集合"钉成生产码 0 处，
  并配"空集合必须显式构造、不得由 `?` 的 `unwrap_or_default` 产生"的合成反例。

### 1.4 A4｜`sys_job.status` 只有长度校验

`src/service/sys_job_service.rs:717`：`validate_job_enum` 此前只校验 `min=1,max=1`，
任意单字节字符（`'x'`、`'9'`）都能落库，而调度器按 `'0'`/`'1'` 分派暂停态——
一个非法值让任务**既不被调度也不被人工发现**（列表页按枚举渲染标签，非法值渲染成空标签）。
落法：创建路径补枚举校验（400 + i18n 文案），编辑路径原有校验保持；
集成用例 `test_job_create_rejects_invalid_status_enum` 钉住"被拒的新增不得落库"。

### 1.5 A5｜任务状态机：迟到的回调把已完成改回 running

`src/service/sys_task_service.rs` 三个写点（`update_progress` / `finish` / `fail`）改造前是
"读整行 → 无条件写 `status`/`progress`"。两个并发回调（或一次重试的迟到回调）会
**从终态倒着走回 `running`**，且不报任何错——任务列表里的"成功"变成"进行中"，
而下一轮清理又把它当成运行中任务。

落法三条，缺一不可：
1. `OPEN_STATUSES`（`pending` / `running`）是**未结束态的单一事实源**（仓储层常量）；
2. 写侧改成**条件 UPDATE**（`advance_progress_if_open` / `settle_if_open`：
   `UPDATE … WHERE id = ? AND status IN (OPEN_STATUSES)`），返回受影响行数 ⇒ 判断与写是同一个原子决定
   （AGENTS A.1 b129 第 4 条：以行字段做 CAS 必须用加载快照当 expected，这里更强——不加载，直接由谓词裁定）；
3. 服务层按行数分流：0 行 ⇒ 读现状返回（幂等重复完成返回现状，不报错）。

### 1.6 A6｜字段级权限：`hidden_fields` 读点折成空集合 = 字段全可见

`src/service/sys_role_field_perm_service.rs:340`：两个存储读点把 `Err` 折成空集合，
而"空集合"在消费侧的语义是"这个角色没有隐藏任何字段"——
一次缓存抖动让受保护字段（薪资、身份证号）**全文返回**。
落法：上抛；形状锁判"两个读点必须带 `?`"，含合成双向。

### 1.7 B1｜投递类出站：一处通道同时解决三件事

改造前生产码有 **9 处**裸 `reqwest::Client::builder()` / `Client::new()`
（outbox / acme / av_scan / sso / s3 / ip_geo×2 / ai_config×2 / AI provider 的 `Client::new()` 兜底）。
两处代价：

- **构造期 panic 或静默失效**：宿主无系统信任库（`debian:*-slim` / distroless）时
  `build()` 直接返 `Err`，b81 为 OAuth 修过同一事故，但当时的扫描只覆盖"会 panic 的构造点"，
  于是"把失败吞成 WARN"的那一族全部合法——**能力在这台宿主上静默消失**，比炸进程更难发现。
  `Client::new()` 兜底更坏：它内部就是 `builder().build().expect(..)`，同一场景自己 panic。
- **重定向策略**：投递网关（短信 / IM 机器人 / 领域事件 / ACME）跟随 3xx 时，
  跳板主机可以把请求换到 `169.254.169.254` 或内网。

落法（`src/common/outbound_client.rs`）：
`build_delivery_client` 用 `Policy::custom`，只在**目标主机与链首相同**时才跟随，
跨主机一律拒；`webpki-roots` 内嵌根证书作为回落（构造失败不炸进程，降级为请求期错误 + 指标）；
`guard_gateway_url`（静态 + DNS 解析后逐址）在**发送之前**执行。
两条 SSRF 尺**刻意不同**且都写在代码里：`is_blocked_ip`（每请求，含内网私网）
vs `is_never_gateway_ip`（管理员配置的投递网关，只挡链路本地 / 0.x / unspecified / fe80）——
拿同一把尺量它等于砍掉"内网自建网关"这项能力（项目定位：能力全备、默认安全）。

### 1.8 调度器档位闸（多租户铁律）

`src/scheduler/registry.rs` 新增 `TaskScope { PlatformOnly, TenantNeutral }`，
`src/scheduler/mod.rs::execute_inner` 在查表调用前判 `tenant_may_invoke(scope, job_tid)`：
`job_tid != 0`（租户任务）只允许 `TenantNeutral` 目标。

- 立案理由：`invoke_target` 是**查表调用**，而"租户能填哪个 target"由表单自由文本决定——
  没有档位闸时，租户管理员把一个平台专属任务名（如清理全平台日志）填进自己的定时任务，
  就等于绕过权限层执行了平台动作。
- 配套：`sys_job` 创建时 `tenant_id = operator_tid`，创建 / 编辑 / 执行三条链共用同一租户谓词。
- 集成用例四条：租户任务调平台目标被拒且**零执行记录**、租户任务调中立目标成功、
  平台任务（`tid = 0`）调平台目标成功、被拒的创建不落库。

### 1.9 oper_log 脱敏：三处各写一份、只核对两处

`src/middleware/oper_log.rs` 的 `is_sensitive_key` / `sanitize_value` / 请求体 JSON 分支
三处各自维护键名清单，实测两侧都缺蛇形 `id_card`（注释声称覆盖），
`password` 用精确匹配而改密请求体的键是 `newPassword` / `oldPassword`（于是要么漏掩、要么误伤），
整体 `safe_truncate` 后 JSON 解析失败时**原文进库**。
落法：三份清单收成一条（同一常量派生），补凭据类键名，截断分支走"解析失败 ⇒ 逐值遮蔽后重排"，
并新增三条对账锁（含"截断后的体不得含任何凭据类键的值"）。

### 1.10 邮件三态与健康探针

`src/service/mailer_service.rs` 的可用性由 `(enabled, transporter)` 派生，
新增 `MailState::{Off, Broken, Ready}`：`Broken`（启用但构建失败）此前被读成 `Off`，
`/health` 因此打 `SKIPPED`——**配置坏了**与**没配**在运维面上同形。
`src/handler/health_probes.rs::probe_mail` 按三态分流（Off⇒Skipped / Broken⇒Down / Ready⇒handshake），
构建失败仍保留 `enabled: true`（可用性由第二项决定，这是语义不是笔误，注释写明）。

### 1.11 前端：编辑详情取数与列表取数是两条时间线

`src/composables/latestRequest.guard.test.ts` 的采集面此前只覆盖"列表页 + `getList`"，
而**设计器 / 数据集的「编辑」**把详情**派生成可编辑态**（写侧事故面）没有任何守卫：
连点两行的「编辑」时先发的详情后到，把 A 的节点/SQL/编码写进 B 的画布或表单，
随后一次保存就把 A 的内容落到 B 的行上（`src/views/flow/designer/index.vue`、
`src/views/report/dataset/index.vue`）。

落法：`useCrudTable` 对外暴露 `listGuard`（此前内部持有，页面绕过 `getList` 自己取数时无票可判，
`src/views/system/task/index.vue` 的静默轮询正是这一形状），
新增**承诺面**（非列表页的取数链）表：`openEdit` / 详情读 / 轮询各按名字登记，逐条判票；
`src/views/system/user/profile/patToken.vue` 补"读成功才能写"（与 b133 同源）；
`CacheKeys` / `CacheStats` / `observability` 三页把"加载失败"与"没有数据"分开
（AGENTS ㊷① 的又一处断面）。

### 1.12 前端：跨仓邮箱判据镜像 + 离场幽灵面

- `src/utils/emailRecipients.ts` + `emailMirror.guard.test.ts`：
  服务端 `split_emails` / `is_valid_email` 与前端"看起来合法就提交"是两套规则，
  此前只有后端单测，前端把服务端会拒的串发出去 ⇒ 用户看到的是"订阅保存失败"而不是哪一个收件错。
  镜像锁**读另一仓源码**解析 `let valid` / `let invalid` 夹具集合（两侧各 ≥6 条下限），
  行为对账而不是文本对账。
- `transitionGhostSurface.guard.test.ts` 的采集面由**模板派生**（`<Transition>` / `<TransitionGroup>`
  的 `name` 属性，含 EP 自带的 `el-fade-in` / `el-fade-in-linear`），
  立因是 b131 那条纪律在 `BatchActions` 上复发（0.25s 淡出期间旧操作栏仍可见可命中但处理器已卸载）；
  同批修掉 `min-w-[480px]` 在窄视口溢出与 Tailwind v4 的 `translate` 属性写法差异。

---

## 2. 修复（逐文件）

### 2.1 后端（39 文件，+4257 / −358；其中 +43 / −2 属 §3.9 那句"仍未闭合的那一半"注释）

| 文件 | 修复 |
|---|---|
| `src/handler/totp_handler.rs` | A1：`map_enabled_lookup` 唯一映射点（三态），四链读失败一律 503；形状锁 |
| `src/handler/sys_user_handler.rs` | A2：`resolve_import_default_password` 三态，读失败零创建 |
| `src/service/sys_config_service.rs` | A2 成因订正：旧注释"读不到用默认值属正常路径"改为写明两种来源的语义差 |
| `src/service/sys_user_service.rs` | A3：三处部门子树读失败上抛（空集合 = 跳过租户谓词） |
| `src/service/sys_job_service.rs` | A4：创建路径补 `status` 枚举校验 |
| `src/service/sys_task_service.rs` | A5：三个写点改条件 UPDATE + 行数分流（幂等返回现状） |
| `src/repository/sys_task.rs` | A5：`OPEN_STATUSES` / `advance_progress_if_open` / `settle_if_open` + 五把锁（含跨仓镜像） |
| `src/service/sys_role_field_perm_service.rs` | A6：两个 `hidden_fields` 读点上抛 + 形状锁 |
| `src/handler/sys_role_field_perm_handler.rs` | A6：处理器侧把 `Err` 映射到 `error.common.db_failed`，不返空数组 |
| `src/scheduler/registry.rs` | 新增 `TaskScope` + 每个注册任务的档位声明 |
| `src/scheduler/mod.rs` | `tenant_may_invoke` 档位闸 + `every_task_dispatch_site_is_behind_the_scope_gate`（查表调用必同函数段内有档位闸） |
| `src/integration_tests/sys_job.rs` | 档位闸四条集成用例 |
| `src/integration_tests/sys_task.rs` | A5 终态不可回退 / 迟到失败回调 / 幂等完成三条 |
| `src/common/outbound_client.rs` | B1：`build_delivery_client`（`Policy::custom` 同主机才跟）+ 内嵌根证书回落 + **由源码事实派生的投递族**判据 |
| `src/common/ssrf.rs` | `is_never_gateway_ip` 与 `is_blocked_ip` 两把尺（语义差异写进注释）+ `guard_gateway_url` / `may_follow_redirect` |
| `src/service/sms_provider.rs` | B1：三家 provider（通用 / 阿里云 / 腾讯云）走投递类构造点 |
| `src/service/im_robot_provider.rs` | B1：IM 机器人走投递类构造点 |
| `src/service/event_outbox_service.rs` | B1：改走唯一通道 + **DNS 守卫**（真实缺口，见 §3.3）；五条提前出口注释重写 |
| `src/service/acme_service.rs` | B1：同上（同一族第二个真实缺口） |
| `src/handler/sso_handler.rs` | 走 `build_with`（内嵌根回落），"不跟随重定向"保持不变并写明理由 |
| `src/ai/config_service.rs` | 两处走 `build_with`，label 单独成桶（`ai_config_check` 与 `ai` 是两个故障面） |
| `src/ai/provider.rs` | 删掉 `Client::new()` 兜底（同一失败场景自己 panic），改走唯一通道 |
| `src/common/upload_scan.rs` | 走 `outbound_client::build`（缺 `ca-certificates` 时不再静默失效） |
| `src/service/ip_location_service.rs` | 两支走 `build_with`，label 与出站指标同名 |
| `src/storage/s3.rs` | 走唯一通道（此前为裸 builder 站点之一） |
| `src/handler/outbound_metrics_guard.rs` | `is_construction` 认通道调用点；REGISTRY 逐条迁移（11 条目重对账）+ 两条合成正/反控 |
| `src/service/mailer_service.rs` | `MailState::{Off,Broken,Ready}` 三态派生 |
| `src/handler/health_probes.rs` | `probe_mail` 按三态分流（Broken ⇒ Down，不再 SKIPPED） |
| `src/middleware/oper_log.rs` | 脱敏三份清单收成一条 + 截断分支逐值遮蔽 + 三条对账锁 |
| `src/handler/sys_backup_handler.rs` | 恢复后按**恢复后的库**重同步调度器（此前用注册那一刻的行快照） |
| `src/service/sys_msg_service.rs` | 渠道连通性测试接 `is_never_gateway_ip`（拒"永不可用"、放行内网网关） |
| `src/service/sys_notice_service.rs` | 群发后台任务的 `operator_tid` 在 spawn 前作为参数捕获（后台无 `RequestParts`） |
| `src/service/sys_report_service.rs` | `split_emails` / `is_valid_email` 夹具注释点名前端镜像锁 |
| `src/service/sys_web_hook_service.rs` | `webhook` label 经唯一通道（此前 `if let Ok` 吞构造失败） |
| `src/integration_tests/ai_config.rs`、`ai_history_http.rs`、`mod.rs` | AI 夹具去环境耦合：`AI_PUBLIC_BASE_URL = "https://1.1.1.1/v1"`（见 §3.5） |
| `locales/zh-CN.yml`、`locales/en-US.yml` | 新增 503 / 400 / 邮件 Broken 三档文案键（两侧键集由 i18n 锁对等） |

### 2.2 前端（27 改 +1536 / −224；4 个新文件合计 740 行）

| 文件 | 修复 |
|---|---|
| `src/composables/useCrudTable.ts` | 对外暴露 `listGuard`（页面绕过 `getList` 自取数时必须拿同一枚票） |
| `src/composables/latestRequest.guard.test.ts` | 采集面按**语义**认 import；新增承诺面表（`openEdit` / 详情读 / 轮询）；盘上变异抓出的 `/\.begin\(\)/` 洞补双向 |
| `src/views/flow/designer/index.vue` | 「编辑」详情取数独立判票（连点两行不得串画布） |
| `src/views/report/dataset/index.vue` | 同上（编码 / 名称 / SQL 不得串行） |
| `src/views/system/task/index.vue` | 静默轮询复用 `listGuard` |
| `src/views/monitor/cache/CacheKeys.vue`、`CacheStats.vue`、`src/views/monitor/observability/index.vue` | "加载失败"与"没有数据"分开，失败态可重试 |
| `src/views/system/user/profile/patToken.vue` | 读成功才允许写（与 b133 同源） |
| `src/utils/emailRecipients.ts`、`emailRecipients.test.ts`、`emailMirror.guard.test.ts`（新） | 与服务端同源的收件人拆分/校验 + 跨仓镜像锁 |
| `src/views/system/report/SubReportSection.vue`、`src/views/system/report/sub/index.vue` | 消费同一份 `recipientRule`；两份取数的"最后一次"分成两枚 guard |
| `src/assets/styles/transition.scss`、`transitionGhostSurface.guard.test.ts` | 离场幽灵面声明补齐（含 EP 自带两档），采集面由模板派生 |
| `src/components/BatchActions/index.vue` | 幽灵面 + 窄视口溢出 + `translate` 属性写法 |
| `src/utils/asyncApiRejection.guard.test.ts` | 解析器把 `'vue'` 导入并进 api 集合的洞（变异取证）；返回类型注解不再被误认函数体 |
| `src/components/AnnouncementBanner/index.vue`、`CommandPalette/index.vue`、`CookieConsent/index.vue`、`src/views/system/role/index.vue`、`scimGroup/index.vue`、`tenant/index.vue`、`aiHistory/index.vue` | 本批链路影响面的接线修正（守卫扩面后逐点补齐） |
| `src/i18n/locales/zh-CN/system.ts`、`en-US/system.ts` | 新增键双语对等 |
| `tests/e2e/modules/editDetailFailure.mjs`（新，M98） | 编辑详情读失败 ⇒ 不得打开空表单、不得卸载整页（7 条判定） |
| `tests/e2e/deep-e2e.mjs` | 注册 M98（模块总数 97 → 98） |
| `tests/e2e/request-storm.mjs` | 派生量的 `source` 换成夹具自证 + 合成夹具改**仓形状**（见 §3.6） |
| `tests/e2e/polling-declarations.json` | 轮询登记册随 `task/index.vue` 接线更新 |

### 2.3 根仓

| 文件 | 修复 |
|---|---|
| `scripts/verify/link-audit.mjs` | `cfgTestRanges` 与 `parseRoutes` **共用** `literalOffsets`：字面量里的 `#[cfg(test)]` 不得成为截断点（新增事故形状自检 + 真文件正控） |
| `scripts/recovery_gap_allow.json` | 定性表里 `stepby-vue/dist/perf-budget-report.json` 那条的**两处文本与事实不符**按根修：命令写成了并不存在的 npm 脚本、`refs` 指到同一 step 的 `if:` 行（见 §3.8 末段） |
| `AGENTS.md` | 新前言条目 **69**（"读不出来"被折叠成"没有这件事"四族 / 收口后登记型判据必须跟着迁移采集面 / 派生采集面抓出真缺口 / 终态谓词 / 同一把镜像锁两次自曝 / 一条负结论），并刷新受本批影响的**现行行** |
| `TESTING.md` | `cargo test --lib` 与 vitest 两条基线行按本轮实测刷新 + 追加 b144 增量轮读数条目 |
| `docs/optimization/current-baselines.json` | `backend.libPassed` 与 `frontend` 两项按实测刷新，`generatedAt` 与 `source` 长句追加 b144 断面（`main.checks` / `deep` / `a11y` 三栏仍是 b140 全量轮断面——增量轮不重跑全量） |
| `docs/optimization/quality-batch-144-2026-11-01.md`（新） | 本台账 |

---

## 3. 判据与盘上变异

### 3.1 任务分派档位闸：由"查表调用"派生采集面

`scheduler/mod.rs::every_task_dispatch_site_is_behind_the_scope_gate`：
凡函数体内出现 `registry::get_task(` 的**生产**函数，同一函数段内必须出现 `tenant_may_invoke(`；
`get_task` 的定义本身不算分派点（它不执行任务）。豁免表空。
纯函数 `ungated_dispatch_sites` + `fn_segment_starts`（花括号配平，顶格 `}` 为界）+ `fn_name_at`。
自检配"合成未闸站点必须被识别 + 已闸站点必须放行"两条，红的时候点名函数名与行号。

### 3.2 出站构造收口后，登记锁必须跟着迁移（否则整批判据失明）

`client_construction_sites_are_fully_registered` 此前按字面 `Client::builder(` 采集。
把 9 处收进唯一通道后，**消费者侧一条都采不到**，锁当场报"登记但已不存在"10 条——
那次红是对的（登记与事实不符），但错误动作是删登记：删了就等于"出站指标登记册"
不再约束任何站点。按根修两步：
① `is_construction` 增认 `outbound_client::build(` / `build_with(` / `build_delivery_client(`（通道调用点即构造点）；
② REGISTRY 逐条迁移（`ai/provider.rs` 的 `new` 由 2 → 1：兜底已删；
`outbound_client.rs` 的两条 `build_with` 保留，它们描述的是通道内部两条物理构造路径），
并新增 im_robot / sms×3 / http_debug / oauth_token / webhook 五条结局归属。
两条合成用例（正控：通道调用点必须被认成构造点且回溯到 `new`；
反证：通道内部裸委托 `build_with(` 不得被记成新站点）。
**盘上变异**：删掉 `sms_provider.rs` 三条登记中的一条 ⇒ 恰该锁红并打印"实测 3 处 / 登记 2 处"，
其余 10 条测试保持绿；还原 `diff -q` 逐字节相同 + `touch` 到当下。

### 3.3 投递族改由事实派生之后，当场抓出两处真实缺口

`delivery_providers_use_the_redirect_safe_constructor` 原先写死"两个文件名"。
换成 `delivery_family_files()`（全生产码里出现 `outbound_client::build_delivery_client(` 的文件，
含下限 `family.len() >= 2` 与 `send_lines >= 5` 的防空转断言）之后，
`every_gateway_send_path_guarded_its_url` 覆盖面扩到 acme / outbox，
**第一轮就红**：两条链的 `spawn_emit` / 推送只做了静态 URL 校验，没有 DNS 层守卫。

- 关键定性：这一族的 SSRF **不需要重定向**——第一跳就是用户可写的 `sys_config` 值，
  填 `http://attacker.test` 再 302 到元数据地址只是第二条路径。
- 落法是**补守卫**而不是缩判据：两条链在熔断检查之前插 `guard_gateway_url(&url).await`，
  失败记 `record_outbound("outbox"|"acme", "rejected", 0.0)` + WARN（跳过本次推送，不影响业务已提交的事实）。
- 顺带修掉两处"注释与事实相反"：两处函数头都写"本函数有 4 条提前出口"，加守卫后是 5 条，
  注释改为逐条枚举（AGENTS ㉒"注释与事实相反"的第三次抓到）。

### 3.4 任务谓词choke point + 一次判据自曝（读错了比较面）

`every_task_bulk_update_carries_the_open_status_predicate`：凡函数体内出现 `update_many(`
针对 `sys_task` 的站点，同一函数段必须出现 `Status.is_in(`（谓词与写在同一条语句里才算原子）；
采集面由"引用 `entity::sys_task` 的文件"派生，下限 ≥3 文件 / 闸点 ≥2。
`mask_literals` 只掩双引号字符串、不成对的左引号不掩（自检含该形状）。

跨仓镜像锁 `open_statuses_match_frontend_task_progress_filter` **第一次真跑就报出**
前端 `[failed, pending, running, success]` vs 后端 `[pending, running]`。
逐条回读 `TaskProgress/index.vue` 才定性：**这不是漂移，是我读错了面**——
视图里另有两处 `status === 'success'` / `'failed'` 的单值比较，属于**展示分支**（画什么颜色），
不属于"未结束态"集合。判据的采集面若含展示分支，就把"渲染 4 种状态"读成"4 种都未结束"。
修法按 ⑯(c)：**改判据形状**（只取"集合运算行"里的 `||` 组，锚点 `.filter(` / `.some(` / `.every(`），
而不是给后端 `OPEN_STATUSES` 加两个终态——那会直接把 A5 的闸拆掉。

**同一把锁在同一批里自曝了第二次**，且这次的形态更值得记：改完 `status_or_groups` 后
两条用例（真文件对账 + 解析器双向）**同时红在"一组都没取到"**。原因是第二版手工续 `||` 链时
要求下一段**以 `status === '` 开头**，而前端写的是
`visibleTasks.value.some((t) => t.status === 'pending' || t.status === 'running')`
——右操作数带接收者前缀 `t.`，链在第一个 `||` 处就断了。
两条判据方向都是对的（取不到即"本次对账不作数"的响亮失败），所以红出来的正是"输入坏了"，
而不是"两侧一致"。落法换成**按行 + 按 `||` 切段**（每段各取一个字面量，任一段取不到就不成组，
方向取"宁可少一组"，由上限兜住而不是把半截链当成可信集合），
并给解析器补**七条断言**（条数由用例体自证，不靠文档抄）：带前缀的组必须取出（`.filter(` 夹具）/
`.some(` 一行**恰一组**（正控总量写 `== 1`，不写 `>= 1`）/ 无锚点的模板 `v-if` 行不得进面 /
混入非状态比较的半截链不得进面 / 单个比较不成组 / 注释里的形状被掩码后不得进面 /
**跨行链不在本口径视野内**（按实登记为已知局限：
真文件没有这种形状，将来出现时判据红在"一组都没取到"，而不是静默放行）。
可推广的形状：**"我构造了一个解析器"与"它采到了我以为的东西"是两件事，
后者只能由第一次真跑 + 一条正控总量断言（`== 1 组`而不是 `>= 0`）作证**（⑥⑬ 的同族第三面）。

### 3.5 AI 夹具去环境耦合（判据不得由 DNS 决定绿红）

`integration_tests/ai_config.rs` / `ai_history_http.rs` 用 `https://example.com/v1` 之类的
配置做"校验应通过/应失败"的夹具，而 `validate_host_resolution` 会**真解析 DNS**：
无网机器与有网机器结论不同（b144 实测在离线轮里红两条）。
落法：harness 统一给 `AI_PUBLIC_BASE_URL = "https://1.1.1.1/v1"`（字面 IP，解析不依赖解析器），
`mod.rs` 的钳制表登记，用例翻档只走 `configure` 通道（AGENTS 开关规范⑧ / 本表 ㉒）。

### 3.6 两处"判据自己坏了"的盘上取证

1. `request-storm.mjs` 里留着一条**未还原的变异**（`&& false`）——它让某一组判定恒不触发，
   而 `--selftest` 照常 SYNTH_OK。根因是合成夹具的形状不是仓形状（键名与真实数据集不同），
   夹具喂进去的项**结构上打不中**任何真实规则。现夹具按仓形状构造，派生量从 `source` 换成
   自证字段；复跑自检 **20 组双向 SYNTH_OK**（口径戳 `density-per-nav-endpoint-v2`）。
2. `recover`（悬挂引用审计）的合成路径需要一条"必然不可达的假路径"作正控；
   根仓 `link-audit.mjs` 的 `cfgTestRanges` 与 `parseRoutes` 原是两份字面量扫描，
   注释里写的 `#[cfg(test)]` 会截断生产体（㉓ 的 JS 侧断面）——共用 `literalOffsets` 后补
   事故形状自检 + `src/middleware/extractor_contract.rs` 真文件正控。

### 3.7 判据新增/改动清单（本批写入的锁）

| 锁 | 载体 | 判据 |
|---|---|---|
| 任务分派档位闸 | `scheduler/mod.rs` | `get_task(` 必同段有 `tenant_may_invoke(` |
| 出站构造登记对账 | `handler/outbound_metrics_guard.rs` | 通道调用点=构造点；REGISTRY 与实测双向差集 0 |
| 投递族构造姿势 | `common/outbound_client.rs` | 族由源码派生；族内禁裸 `build(`；promise 侧条数对账 |
| 网关 URL 守卫 | 同上 | 每条 `send` 前必有 `guard_gateway_url` |
| 任务条件 UPDATE | `repository/sys_task.rs` | `update_many(` 必同段有 `Status.is_in(` |
| 任务未结束态跨仓镜像 | 同上 | 只取集合运算行的多值或比较组，逐组等于后端 `OPEN_STATUSES` |
| 存储故障不得折成"没有" | `totp_handler.rs` / `sys_user_service.rs` / `sys_role_field_perm_service.rs` | 三族形状各一条，含合成双向 |
| oper_log 脱敏三处对账 | `middleware/oper_log.rs` | 清单单一来源 + 截断体不含凭据值 |
| 邮件三态 | `mailer_service.rs` / `health_probes.rs` | `Broken` 不得被读成 `Off` |
| 前端承诺面判票 | `latestRequest.guard.test.ts` | `openEdit` / 详情读 / 轮询逐条必判票 |
| 收件人跨仓镜像 | `emailMirror.guard.test.ts` | 读另一仓源码夹具集合，行为对账 + 两侧 ≥6 下限 |
| 离场幽灵面 | `transitionGhostSurface.guard.test.ts` | `name` 由模板派生；每条必须有 leave-active 声明 |
| cfg 截断共用掩码 | 根仓 `scripts/verify/link-audit.mjs` | 字面量里的 `#[cfg(test)]` 不得成截断点 |

### 3.8 一条候选缺口经查**不是**缺口（负结论连同取证命令一起记）

收口清单里写着"退役一条从未命中的豁免：`stepby-vue/dist/perf-budget-report.json`"。
逐层证伪后**撤销该动作**，理由三条，每条都可复跑：

1. 该条目在 `scripts/recovery_gap_allow.json`（悬挂引用定性表），**不是**四张带
   `--retire-stale` 通道的"命中即有效"表之一——这张表的语义是"这条路径为什么允许不存在"，
   没有"本轮没出现 ⇒ 撤销"的方向，按后者去"退役"它等于给一张定性表配一个不适用的动作通道；
2. `python scripts/recovery_gap.py` 实测 `RECOVERY_GAP 通过（阻断 0 项）｜文档级悬挂 35（已定性 35 / 未定性 0）`，
   条目仍在被消费（`recover` 门禁 PASS，2.9s）；
3. 条目声称的生产者经查**真实存在**：`stepby-vue/scripts/check-perf-budget.mjs:524-527`
   确实 `writeFileSync(join(root, distDir, 'perf-budget-report.json'), …)` 并打印"报告已写入"，
   而根仓 `.github/workflows/ci.yml` 跑该门禁后把同一路径当 artifact 上传 ⇒
   "CI 趋势数据"这条承诺有生效路径（⑮）。

**但"不是缺口"不等于"条目全对"**——按 ⑯(a)「判据读的必须是全文与事实」回读那三行文本，
查出两处**登记内容自己**与事实不符，本批按根修（改文本，不删条目、不加豁免）：

| 登记原文 | 实测事实 | 处置 |
|---|---|---|
| "perf-budget 步骤跑 `npm run perf:budget`" | `stepby-vue/package.json` **没有** `perf:budget` 这一项（只有 `perf:throttle`）；CI 那一步写的是 `node scripts/check-perf-budget.mjs --dir dist`（`ci.yml:167`） | 改为实际命令，并写明 npm 脚本不存在——登记里的"动作"必须是能被复跑的那一条 |
| `refs: .github/workflows/ci.yml:170` | 170 行是 `if: always()`；声明产物路径的是 174 行，门禁本体在 166–167 | 改为 `ci.yml:166、ci.yml:174`（两个各指一件事，不再用区间中的一行冒充） |

**纪律**：`登记加一条` 之前先问"这个形状可能成立吗"，`撤销一条` 之前先问"这张表有没有撤销通道"，
而**两者之间还有一问**："这条登记里写的命令与行号，现在还对吗"——一张定性表不会被 `--retire-stale`
检验，因此它的文本漂移没有任何载体，只能靠"引用它的那一次人读"补上（⑩ 的第六个断面）。

---

### 3.9 一次"新鲜度闸拦在我自己刚写的注释上"，以及它给出的最便宜定性法

浏览器链的最后两把（a11y / actgate）在段首预检同时被拦：

```
[FATAL] 后端产物陈旧：exe 编译于 2026-11-01T03:42:08.965Z，而 1 个后端文件比它新——
首推 src\repository\sys_task.rs（比 exe 新 19.5 分钟）
```

而那份"更新"是**一句注释**：我在链跑到 M87 时给 `SysTaskRepository` 补了"仍未闭合的那一半"
的说明（见 §7 N-144-G）。两把门的结局各自诚实——`a11y-full` 把它记成 `__setup__` 一条 FAIL 并
EXIT=1，`actgate` 经 `run-gates.py` 折算成 **UNRUN**（EXIT=1，文案写明"没跑成，不是这一侧没有回归"）。
判据一字未错，**错的是我的批次时序**：批内还有在跑的浏览器轮次时，不得触碰后端源码。

重构建后用 ㉕ 那把最便宜的尺定性（**先量再判，不靠"只是注释"这句话**）：两枚 exe 各
111,188,480 字节，逐字节对账 **29 字节 / 10 个区间**，按 PE 节表归位——

| 区间 | 所在节 | 定性 |
|---|---|---|
| 256–257（2B） | PE 文件头（节表之前） | COFF `TimeDateStamp` |
| 93108836 / 93108864 / 93108892（各 2B） | `.rdata` 内嵌 COFF 伪节头 | 各调试节自己的 `TimeDateStamp` |
| 93109244–93109259（16B） | `.rdata` | `RSDS` 的 PDB GUID + age |
| 84343992 / 84344064 / 84344088 / 84344200 / 84344224（各 1B，全部 4 字节对齐） | `.rdata` 内嵌对象的行号/符号区 | 注释插入使后续源码行号整体 +7 ⇒ 行表偏移的**低字节**变化 |

`.text`（raw 1024..84063232）、`.data`、`.pdata`、`.reloc` **一字节未变**。
所以"陈旧"这一次的真实含义是"行号变了、生产码没变"，`main` 与 `deep` 那 16 个模块的读数
**不需要**因这句注释重跑（它们跑在包含死码删除的那枚 exe 上）；被拦下的两把在重构建 + 重启
（PID 30512 → 31460）后重跑。

可推广的形状：**mtime 型新鲜度闸无法区分"改了行为"与"改了行号"，但成本极低的字节区间对账能**——
它给出的不是"要不要重跑"的命令，而是"上一轮的结论能不能引用"的证据（㉕ 的同一把尺，第二次用法）。
教训登记为 **N-144-H**：批内时序纪律应当是"浏览器轮次结束前，产品与判据源码只读；文档可写"。

---


### 3.10 `eolcheck` 第一次红在**我自己刚写的那份 JSON** 上（b140 (i) 那条纪律当天复发当天被抓）

收口期刷 `docs/optimization/current-baselines.json` 时用的是 `json.dump(..., open(p, 'w', encoding='utf-8'))`——
Windows 上文本模式会把 `
` 翻译成 `
`，于是这份**声明 `eol=lf`、blob 恒 LF** 的文件在工作树里漂成 29 处 CRLF，
而 `git status` **一字不显**（`core.autocrlf` 的清洗语义把差异抹平）。抓它的不是人，是 b140 刚立的这对门禁：

```
eolcheck  FINDING [R1] .：docs/optimization/current-baselines.json 声明 eol=lf，工作树却是 CRLF
                          （blob 仍是 LF ⇒ git status 一字不显，只有这里看得见）
eolsynth  SYNTH_FAIL E9 真实树当前 0 违规 ⇒ 实际 1 条
```

处置按声明归一字节（`replace('
', '
')` 后按二进制写回），并在改写前后各做一次
`json.loads` **语义相等断言** —— "只换行尾、不动内容"这句话必须是测出来的，不能是声明的（AGENTS ⑰ 同一条纪律
在**写入侧**的形状）。归一后实测：CRLF 29 → **0**、LF 行数 29 不变、`len(before) - CR == len(after)` 为真 ⇒
差异只有行尾。复跑 `eolsynth` + `eolcheck` ⇒ **PASS 2 / FAIL 0**。

三条可推广的形状：
1. **判据第一次真跑就抓在写它的人身上**，这条记录本身是该门禁有效性的最强证据（比任何"存量 0 违规"都强）；
2. Python 侧写仓库内文本文件一律 `open(p, 'wb')` 或 `io.open(..., newline='
')`——**默认文本模式在本平台是错的**；
3. b140 (i) 写下的"批量改文件必须保持行尾"不是一次性教训：本批两处文件写入（AGENTS/TESTING 用 `newline='
'` 的脚本、
   JSON 用 `json.dump` 默认模式）一正一反，恰好构成同一判据的**受约束对照组**。

## 4. 本轮门禁读数（增量轮）

> 档位＝**增量轮**：只跑本批产生变化的判据 + 影响面 + 收口必跑的静态与数据面；
> 全量浏览器三套件与 84 把电池整跑排在 **b150**。

### 4.1 静态与单测（已定稿）

| 门禁 | 读数 |
|---|---|
| `cargo fmt --all -- --check` | EXIT=0（§3.9 那句注释落盘后复跑一次，仍 0） |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0（0 warning；重跑耗时 42.75s，输出只有 Checking/Finished 两行） |
| `cargo test -j 4 --lib` | **1993 passed / 0 failed / 1 ignored**（最终字节复跑 213.71s，`/tmp/b144_libtest_v2.log`；`grep -c "^test .* ok$"` = **1993** 与 libtest 自打的 `test result: ok. 1993 passed` 两源互证）。同一条线在 §3.9 之前另跑过一轮同数（174.71s）⇒ **那句注释对生产码采集面零影响**，这是"条数不变"的独立证据，不是推断 |
| `cargo test -p governance` / `-p migration` | **24** / **12**，各 EXIT=0（`/tmp/b144_gov_v2.log`、`/tmp/b144_mig_v2.log`） |
| `RUSTDOCFLAGS="-D warnings" cargo doc` | EXIT=0（docgate 绿；`/tmp/b144_doc_v3.log` 里 `warning` 计数 **0**——注释用的是 `//` 而非 `///`，不进 rustdoc） |
| `vue-tsc --noEmit` / `eslint .` / 改动文件 `prettier --check` | EXIT=0 |
| `vitest` 全量 | **235 文件 / 2204 例**，EXIT=0；**+41 例逐只闭合**（两条独立尺）：runner 单跑给出 `emailRecipients` 22 + `emailMirror.guard` 6 = **28**（两枚新文件），三把改动文件单跑 10 / 8 / 8，同三把在 HEAD 的 `^\s*(it\|test)\(` 静态计数是 6 / 3 / 4 ⇒ **+13**；28 + 13 = 41 与全量差逐数对上。静态计数在这一族上等于 runner 计数是**验出来的**（三把文件 `it.each` / `test.each` 出现次数 HEAD 与 worktree 同为 **0**，所以没有展开形状），不是默认假设（AGENTS ㉘） |
| `perf-budget`（最终字节复跑） | **10/10**（自检 23/23）：首屏 **433.2 / 480**KB(gzip)、首屏 CSS **35 / 40**、全部 JS **1890.6 / 1950**、单 chunk 258.4 / 300、全部 CSS 111.7 / 120、单图 126.4 / 140、字体 0 / 100、第三方跨域脚本 0 / 0，**两枚哨兵各 0**（`IconsDialog-DVzjjAV0.js` 与 `layout-BgQNV9tx.js` 都在懒加载侧）——`/tmp/b144_perf` |
| 静态批次 | 16 项 + 20 项 + 17 项 + 11 项 PASS；`linkaudit` / `recover` / `mdtable` / `heading` / `dangsynth` / `dangaudit` / `assertscan` / `flagdisc` / `freshsynth` / `perfbudgetsynth` / `prodsynth` / `hygsynth` / `ifletsynth` / `hygqualified` 复跑全绿。**文档面最终批次**（`mdtable` `headingsynth` `heading` `docnumsynth` `docnum` `recover` `nclaimsynth` `nclaim` `assertscan` `flagdisc` `pcdisc` `eolsynth` `eolcheck` `linkaudit` `dangsynth` `dangaudit`）⇒ **PASS 16 / FAIL 0 / UNRUN 0**（24s，`/tmp/b144_docs3`；同一批里第一次跑时 `eolsynth` + `eolcheck` 各红一条，红的是本批自己写坏的 JSON 行尾，见 §3.10，归一字节后复跑才是这 16 把） |

**后端 lib 的 +47 逐模块对账**（两条尺互证：libtest 自打的 `1993 passed` 与用例名集合差）：`common::outbound_client` 7 / `common::ssrf` 7 / `middleware::oper_log` 5 / `scheduler::tests` 5 / `repository::sys_task` 4 / `service::mailer_service` 4 / `handler::sys_user_handler` 3 / `handler::outbound_metrics_guard` 2 / `handler::sys_backup_handler` 2 / `service::sys_report_service` 2 / `handler::totp_handler` 1 / `integration_tests::sys_job` 1 / `integration_tests::sys_msg` 1 / `integration_tests::sys_task` 1 / `service::sys_role_field_perm_service` 1 / `service::sys_user_service` 1 = **47**，**消失 0**（改名也为 0——本批没有把任何既有用例挪走）。

### 4.2 浏览器面（已定稿；权威轮全部跑在 §3.9 重建后的字节上）

| 门禁 | 读数 |
|---|---|
| e2e 主套件（受影响面） | **259 断言 / 259 通过 / ❌0 / 2 SKIP**，`MAIN_EXIT=0`（`/tmp/b144_main_final.log`，03:42:55–03:48:13Z，**跑在删除死码并重建后的最终字节上**）；段首产物预检「入口 `/static/js/index-B3Dzi1Mz.js` / 162183 字节 — 新鲜且与服务一致」；功能集合 `5-7,19,22-23,35,48,52,61,65,69,86,94,101,107,110,118,145,153-157`（含 F0 注册表自检）——按本批改动页选取：任务进度中心（F6＝页面确定态 + `TaskProgress` 浮层折叠态；**`OPEN_STATUSES` 与前端过滤集合的对账不靠这一条**——本轮该页 `emptyState=true`、无任务数据行，真机面落空，等值由跨仓镜像锁在单测级承担，deep M1 的"进度条"一条同因 SKIP）/ 定时任务链（F19/65＝档位闸 + `status` 枚举）/ 缓存与可观测页（F22＝失败态与空态分离）/ 角色与租户页（F23/61/69＝读失败闸的影响面）/ 数据集与设计器（F94/110/156＝编辑详情两条时间线）/ 报表订阅（F107＝收件人镜像）/ PAT（F48＝读成功才能写）/ AI 历史（F86＝构造通道）/ SCIM（F101/118）/ 列表竞态与深链族（F145/153-157）。轮内自洽：逐条 `✅ PASS [功能]` 257 + `⏭ SKIP` 唯一 2 = 259（SKIP 在正文与末尾汇总各打一遍，聚合前必须剔除同形行）。2 条 SKIP 均为 F118 的 SCIM 前置（无 `SCIM_BEARER_TOKEN`、无组数据行），与 b103/b127/b136/b141 同因。**与删除死码之前那一轮（`/tmp/b144_main_subset.log`，03:34:21–03:39:36Z，同一枚入口 chunk）逐数相同** ⇒ 「删掉 `SysTaskRepository::update`」对主套件零判据漂移，这是两条独立读数互证的事实，不是推断 |
| deep 定点模块 | **16 模块 = 463 ✅ / ❌0 / 4 SKIP，十六个 `DEEP_<n>_EXIT` 逐条 = 0**（`/tmp/b144_deep_final.log`，03:49:58–04:01:40Z；⚠ 该文件是**追加写**，前 13,751 字节属上一轮（作废轮，入口 `index-Z_7IWQM6.js`），本轮一律从偏移 13752 起读——按 AGENTS ⑫「`--log` 目标必须不存在」这条本轮违反了，教训见 §3.9）。逐模块：`1`=86 / `2`=55 / `5`=27 / `22`=16 / `25`=25 / `30`=8 / `31`=13 / `35`=13 / `44`=6 / `76`=11 / `77`=15 / `87`=95 / `88`=63 / `95`=11 / `97`=10 / `98`=**9**（新增模块首轮入场）。求和 463 + 4 SKIP = 467 判定行，轮内自洽；四条 SKIP 逐条对因：M1「任务进度: 进度条」表格无数据行（与 F6 的 `emptyState=true` 同一事实，见上一行）、M25 CookieConsent 已同意、M31 下载按钮不可见（无文件）、M35 Ctrl+K 无匹配，均属 b103/b127 起既有的数据/前置族，**不是本轮新形状**。**M98 首轮入场 9 条全绿**，其覆盖面按实登记有边界（见 §7 N-144-D）：失败注入只挂在"编辑有独立详情 GET"这一形状上，列表内联编辑（无详情请求）不由该模块负责，归 b133 的 `loadBeforeWrite` 族 |
| a11y 全站 | **56 路由 / PASS=560 / FAIL=0 / `A11Y_EXIT=0`**（`/tmp/b144_a11y_final2.log`，04:05:32–04:09:55Z；段首预检「入口 `/static/js/index-B3Dzi1Mz.js` / 162183 字节 — 新鲜且与服务一致」；逐条 `PASS [` 行求和 560 == 汇总行，求和前剔除 `总计：` 同形行）。**本批前端改动集中在取数时机、失败态与两个公共件，未新增路由、未改可访问名 ⇒ 清单零漂移**（断面仍与 b140 同数） |
| actgate（action-inventory --gate） | **EXIT=0（PASS，297.5s）**：56 页 / **404** 动作 / 覆盖 404（**100.0%**）/ 点击证据 342（84.7%）/ backlog **44 → 40** / stateLocked **22 → 22** / 行内动作面 **59/59（100%）** / **56:56 页落定**（最慢 `/monitor/server` 3596ms；通道=请求静默 56、时间兜底 0；数据事件 1068 次、下溢 0 次）（`/tmp/b144_actgate_final2.log` + `stepby-gates.log`）。逐页明细与基线 **4 处差异全是"点击证据 +1"**（`/system/file` 8→9、`/system/notice` 11→12、`/system/role` 14→15、`/system/user` 17→18），动作数与覆盖数逐页不变 ⇒ 与 b142 同形：多出来的是点击落地通道的取证条数，不是页面控件变化。**第一次那把（04:01:41Z）被新鲜度预检拦成 `__setup__` FAIL / actgate UNRUN，成因与定性见 §3.9** |
| backendlog / operlog | 见下方"数据面"（增量轮预期诚实 UNRUN：判定窗口与最近全量轮不相交） |

### 4.3 数据面（浏览器流量停止后跑；`run-gates.py` 一批 12 把 ⇒ **PASS 12 / FAIL 0 / UNRUN 0**，6s）

| 门禁 | 读数 |
|---|---|
| `testdata` | 发现面 **67 张表 / 111 个候选列**（豁免日志面 8 张、无主键 0 张）⇒ **全部判据为 0**；`testdatasynth` **98 条双向** PASS；"时序前置"闸未拒（最近一条 `sys_oper_log` 距读数 >2 分钟 ⇒ 套件确已停笔，快照才是停库后的那一份） |
| `dbstate` | **CRIT 0**（3.7s） |
| `tzaudit` / `pgscan` | 各 PASS（0.3s；`tzsynth` / `pgsynth` 同批绿） |
| `tenant --full --gate` | 全量扫 **543** 文件 / 候选 **8** 条（R6=1、R8=7）/ 基线差集 **0** ⇒ PASS；**结论未变 ⇒ 报告保持原样**（b84 N-32 的落盘形态，实测打印那句原话）。采集面 538 → **543** = 本批新增的 5 个生产文件进面，"扫得更多而候选没变"是这条门禁应有的形状 |
| `endpcov --gate --operlog` | 窗口**取自数据集自证字段 = b140 全量轮**（2026-10-31 07:42:54.998 .. 08:28:55.761Z），写路由 197 条 / 触达写端点类型 106 种 / 未触达 106 条 **全部已签名**（`kind=todo` 欠账 **0**、可退役 0）⇒ 与基线逐条一致（106 → 106）。⚠ **断面属 b140，不是本批**——增量轮没有全量浏览器断面可给它读，这一条只证"判据与基线仍自洽"，不证"本批改动面被触达"（那由本批 main/deep 的定点覆盖负责，见 §4.2） |
| `storm --gate` | 同 b140 窗口；基线 230 键 → 本轮 **713 键 / 总 105712 次**，✅ **无出网密度退步**；**已声明轮询 5 条全部命中**（`GET /monitor/server` / `/health` / `/monitor/db-pool` / `/monitor/metrics-summary` / `/system/task/list`=0.03/nav）⇒ `polling-declarations.json` v2 的 needle 锚点在本批改过 `system/task/index.vue` 之后**仍然命中**（"声明未命中 ⇒ 报撤销"那条判据没响，就是它还在生效的证据）；`stormsynth` 20 组双向 PASS |
| `clickfail --gate` | 形状 **4** 类 / 失败 **6** 条 / 未被救回 **1** 条（已登记：`deep\|M81\|取消` 对话框关闭动画）/ 未登记 **0** 类 / 采集通道自证 OK；两路断面 05:02–08:28Z 跨 **3.4h** < `BATCH_SPAN_HOURS=8` ⇒ PASS。同样是 **b140 断面**；与 b142 记的"deep 5 + main 1 = 6 条失败"逐数相同 ⇒ 两批之间没有新形状 |
| `consolexempt --gate` | 表 **11** 条 / 命中条目 **11** 个 / 条目命中合计 **12** 次 / 主通道 **12** / 兜底 **0** ⇒ PASS（零命中条目 0 ⇒ 无退役动作）。⚠ 命中数从 b140 断面的 16 变成本轮的 12 不是退化：`--gate` 读的是**当前** `deep-e2e-reqstats.json` 所指向那一轮的账，b140 之后运行库与数据集都被分段轮覆盖过，判据只判"在册的每条都被命中过、兜底没成主通道" |
| `backendlog --gate` | **诚实 UNRUN（EXIT=2）**——输入 `stepby-axum/logs/app.log.2026-11-01`，窗口 `03:33:00 → 04:20:00Z`（起点 = 本轮后端进程初始化 03:33:15Z，终点早于读数时刻且盖住 main/deep/a11y/actgate 四路）；与最近一次 deep **全量**轮（b140）自证窗口**不相交** ⇒ 本轮不作数。窗口内 **1085** 条（INFO 1051 / WARN 33 / ERROR 1；全文件 1350 条、窗口外 **265** 条不参与判定）/ 扫描 **34** / 已登记 **34** / **未登记 0** / 非 tracing 行 **0** / 允许表未命中 6（按口径闸**跳过清单**，不作撤销依据）/ 条件型豁免未触发但生产者仍在 6 / **整机停顿 0**（04:02:30→04:05:19 那段是**重启接缝**，不是停顿——b102 那条判据在这一轮真的出现过这个形状并且没误报） |
| `operlog --gate` | **诚实 UNRUN（EXIT=2）**——同一窗口口径，读运行库 `stepby-axum/data/stepby.db`：**273** 条操作 / **失败 32** / 已登记 **32** / **未登记 0** / 允许表未命中 60（同上，跳过）/ 条件型未触发 0 |
| 两把日志判据的 UNRUN 文案 | 打印的是 b134 落地的 `partialRunDetail` 分支（"窗口内只有**分段轮**流量（`deep-e2e-reqstats.incremental.json` 自证：**1 个模块** / 04:01:22 → 04:01:40Z）"）⇒ 通道在位。**"1 个模块"是最后一次 `--module` 调用的自证，不是本轮模块数**（本批 deep 实跑 16 个模块、每模块一次调用，各自覆盖同一份 incremental 文件）——按实记在这里，免得下一个人把 1 读成"本轮只跑了一个模块" |

> 数据面这批的取数时刻在 §3.9 的重建与重启**之后**，因此两把日志判据的输入里同时有旧进程（03:33–04:02，服务 main/deep）与新进程（04:05 之后，服务 a11y/actgate）两段；窗口横跨两者是刻意的（㊱ 的"窗口起点必须盖住本轮全部流量"），而接缝没有产生裸行、也没有被算成停顿。

---

## 5. 影响面同步（改了事实，就必须同批改掉引用它的地方）

| 影响面 | 同步动作 |
|---|---|
| 9 处裸构造收进 `common::outbound_client` | `handler/outbound_metrics_guard.rs` 的 `is_construction` 认通道调用点 + REGISTRY 逐条迁移 + 两条合成正/反控（§3.2） |
| `OPEN_STATUSES` 成为未结束态唯一事实源 | `sys_task_service` 三个写点、`repository` 两条通道、跨仓镜像锁、集成用例三条同时改 |
| 仓储删掉裸 `update` | 同文件注释改为"刻意不提供"并写明判据载体；`every_task_bulk_update_carries_the_open_status_predicate` 的采集面（`update_many(`）不受影响，闸点仍 ≥2 |
| 调度器新增 `TaskScope` | `scheduler/registry.rs` 每个任务声明档位 + `execute_inner` 闸 + 形状锁 + 四条集成用例 + `locales/*.yml` 拒绝文案 |
| `MailState` 三态 | `mailer_service`（派生）+ `health_probes::probe_mail`（分流）+ 文案键 |
| oper_log 三份脱敏清单收成一条 | `middleware/oper_log.rs` 三条对账锁 + 截断分支逐值遮蔽 |
| `useCrudTable` 暴露 `listGuard` | `latestRequest.guard` 承诺面表 + `system/task/index.vue` 轮询接线 |
| 新增 deep 模块 M98 | `deep-e2e.mjs` 注册（96 → **98**，含 b142 的 M97）+ `--plan` 分片口径 `91-98` |
| 前端新增两个测试文件 | vitest 断面 233/2163 → **235/2204**（+2 文件 / +41 例 = 两枚新文件 28 例 + 三把改动文件 +13，逐只对账见 §4.1） |
| 后端 lib 断面 | 1946 → **1993 passed / 1 ignored**（**+47 / 消失 0**，16 个模块分组逐条对账见 §4.1 末段） |
| `request-storm` 派生量的来源字段 | `polling-declarations.json` 随 `system/task/index.vue` 接线更新，自检复跑 20 组双向 |
| AGENTS 基线行 | `后端 lib tests` / `前端单测` / `deep-e2e` / `e2e 主套件` / `a11y` / `门禁电池` 六行 + `current-baselines.json` 同批改（`docnum` 对账） |

---

## 6. 悬挂提交分析（AGENTS ㉙ / ㊲）

**跑批前**（三仓未提交状态）：`run-gates.py --only dangsynth --only dangaudit` ⇒ **PASS 2 / FAIL 0 / UNRUN 0**
（`dangaudit` 8.2s）——基线之外**没有新增不可达提交**，此时无需归档动作。

**提交后的处置**（㉙ + ㊲ 的闭环，两个动作互为证据）：

| 仓 | 提交 | 提交前 `git write-tree` | 提交后 `HEAD^{tree}` | 结论 |
|---|---|---|---|---|
| `stepby-axum` | `93bf70c`（39 文件 / +4257 / −358） | `ea179cadce93335d55d75f0d812995d692f0e48c` | 同值 | 该仓无钩子（`.git/hooks` 只有模板）⇒ 钩子不参与，等式是"staged 即提交"的直接证明 |
| `stepby-vue` | `6c85e7b`（31 文件 / +2276 / −224） | `69609684efe71eec903cdb845b97b84130194dd7` | 同值 | **lint-staged（`eslint --fix` + `prettier --write`）一字未改** ⇒ 本批的权威轮读数与提交字节是同一棵树 |
| 根仓 | `217ec9f`（9 文件 / +626 / −26，含两枚子模块指针） | `b684689d61793724ddb050a349e14ccf6fe89aed` | 同值 | 该仓同样无钩子 ⇒ 文档与判据脚本的提交字节 = 跑批字节 |

- `stepby-vue` 提交时 lint-staged 仍留下一枚备份 **`5ff3450c344894a8634e39232d08ad272c5a11e2`**：
  它的 `^{tree}` = `69609684efe71eec903cdb845b97b84130194dd7`，**与提交前 `git write-tree`、提交后 `HEAD^{tree}` 逐字符相同**，
  且 `git diff --name-only 5ff3450 HEAD` = **0 文件** ⇒ 结构上不可能携带未提交内容（这就是台账 §19 那条推论的第二次实测：
  **㊲ 的树哈希等式一旦成立，备份的内容回查就退化成一次哈希比对**，不必做 b86 §12 那四把尺）。
- 归档动作：`git commit-tree 69609684… -p c10620f… -p 5ff3450…` ⇒ 新 tip **`e7fbe47`**
  （message `archive: b144 lint-staged backup 5ff3450`），`refs/archive/lint-staged-backups` 前移；
  证据写进 `dispositions`（82 → **83** 条，逐枚自足、无跨条目指代）后 `dangling_audit.py --update-baseline`
  打印 `ℹ 归档事实待登记：stepby-vue 1 枚（首枚 5ff3450c3）⇒ 本轮由 archived 段的自动并集写入` 并落盘
  （b112 修好的那条登记通道第二次在真仓上命中：判定侧见新增即红、登记侧只拒"没证据的那几枚"，方向刻意相反）；
  复跑 `dangsynth` + `dangaudit` ⇒ **PASS 2 / FAIL 0 / UNRUN 0**，三仓不可达提交 **根仓 0 / axum 0 / vue 1**
  （那一枚是已登记的归档提交 `b4cf85f`），`archived` 段 **82 枚**逐枚 `rev-list` 核对通过，✅ **无新增不可达提交**。
- **没有做任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5 的处置留给人工裁定）。

---

## 7. 按实登记的待处置项

| 编号 | 事项 | 为什么这一批不做 |
|---|---|---|
| N-144-A | 跨仓镜像判据只编码"本地 monorepo 布局"（后端读 `../stepby-vue/…`、前端读 `../stepby-axum/…`），而子仓独立 CI 的第二枚 checkout 落在 `<workspace>/stepby-vue` ⇒ 那种布局下判据会**响亮失败**而不是跳过 | 与既有三处同源（`governance/src/lib.rs:1633`、`src/api/blobTimeout.guard.test.ts:46`、`src/utils/pageSizeLimit.guard.test.ts:30`），不是本批新洞；改法是按 `src/bin/export_ts.rs:46-56` 的双根探测统一三处 + CI 的 `path:` 一并核对，属 CI 形态变更，且根仓无 remote、这些 workflow 从未执行 ⇒ 单独立项，不在增量轮里改 CI |
| N-144-B | `OPEN_STATUSES` 镜像口径不覆盖**跨行**写的“或”链（锚点与字面量分处两行时不成组） | 真文件没有该形状；已把它签成解析器自检的一条"不得静默放行"反证（将来出现时红在"一组都没取到"），扩口径会同时动刀口，属另批采集面扩张 |
| N-144-C | 投递族 DNS 守卫只在**发送前**解析一次，未覆盖解析→连接之间的 rebinding 窗口 | 与既有 `common::ssrf` 的既定边界同源（`may_follow_redirect` 已挡跨主机跳转）；真正的收口要拿"解析后的 IP 去连接"，那是 reqwest 连接器层面的改造，不在本批影响面 |
| N-144-D | M98 的详情读失败注入依赖"编辑有独立详情端点"；列表内联编辑（无详情 GET）无法用同一形状构造 | 覆盖面由事实界定并已写进模块注释；内联编辑的失败态由 b133 的 `loadBeforeWrite` 族判据管，不重复造通道 |
| N-144-E | 全量浏览器断面仍停在 b140（main 1387 / deep 1412 / a11y 560 / 电池 84） | 轮次节奏：下一次全量 = **b150**；本批增量轮的凭证只对本批改动面负责，不拿全量断面冒充 |
| N-144-F | `src/api/login.ts:99` 的 `checkRegisterEnabled()` 是**零调用点的向后兼容壳**：实测全仓引用只有两处——它自己的定义与 `src/views/register.vue:240` 那句"不再单独调用 `checkRegisterEnabled()` 探测 `/register`，避免触发 403 控制台错误"的注释。它内部 `.catch(() => false)` 的方向是 fail-closed（读不到 ⇒ 不显示注册入口），语义无害，但按 AGENTS「不留向后兼容壳 / 确证无用即删」应当删除 | 删除属**前端生产码改动** ⇒ 嵌入产物必须重建、浏览器面（main/deep/a11y/actgate）必须在最终字节上重跑；本批这四面正在跑，为一条无害的死壳重跑 25–30 分钟不值得。**证伪材料已备齐**（上面的两处引用 + 零调用），下一批（b145）连同其它前端改动一起做，避免单独触发一轮重跑 |
| N-144-G | `SysTaskRepository::base()`（第 31 行）仍是**公有访问器**，它交出 `BaseRepository<SysTask>` 而后者自带整行 `update(model)` —— 于是"状态类写入只剩两条受闸通道"这句话目前靠的是**没人调用**，不是**结构上不可能**；谓词形状锁也抓不到这条逃逸形状（它扫 `update_many(`，而这里写的是 `.base().update(`）。取证（HEAD 口径实测）：全仓 `.base()` 共 156 处，**没有一处**落在 `SysTaskRepository` 上——该类型只在 `service/sys_task_service.rs` 被持有（字段名 `task_repo`），而那个文件内零处 `.base()` | 收口动作 = 删掉这个访问器（与 §2 的 `update` 同一条处置：确证零调用点即删载体）。它是后端生产码改动 ⇒ `:8080` 的 exe 必须重构建，而本批的浏览器面（main 16 功能 / deep 16 模块 / a11y 56 路由 / actgate 56 页）刚跑完并正被本批引用；为一条零调用点的访问器再触发一整轮重跑，代价远大于收益。**下一批（b145）连同其它后端改动一起做**，届时把 `every_task_bulk_update_carries_the_open_status_predicate` 扩一条"本表不得再暴露 `base()`"的负向腿 |
| N-144-H | **批内时序纪律**（本批实际付出的一次代价，取证见 §3.9）：浏览器轮次在跑时改后端源码，`build-freshness` 会把尚未跑完的后续阶段拦在段首预检上——本批 a11y 记成 `__setup__` 一条 FAIL、actgate 折算成 UNRUN，两者都**不是**产品回归，却都要重跑 | 现状是"判据正确、时序错误"，且没有任何载体能事前提醒"有浏览器轮次在飞"（预检只能事后证明源码比 exe 新）。可做的收口有两种：把"批内改源码前先查在跑任务"写进 RUN-RECIPE 的启动清单（低成本，靠人守）；或让 `build-freshness` 在检测到陈旧时**顺带打印**当前 :8080 监听 PID 与 exe 路径，使人一眼看出"拦的是刚写的注释还是真没重建"（中等成本，属判据输出改进）。本批先按实登记，两案留 b145 裁定 |
| N-144-I | IP 库状态页仍有一处**故障→默认值**折叠：`src/service/ip_location_service.rs:296` 的 `let cfg = self.read_config().await.unwrap_or_default();`（同一函数的其余三处 `read_config()` 调用点都诚实上抛——`ip_location_handler.rs:116/154/231` 与 `scheduler/mod.rs:905` 分别 `?` 或 `match` 记 ERROR 后跳过本轮）。因此"配置读不出来"时运维看到的是**默认档**：`auto_update_enabled=false`、凭据空 ⇒ 与"确实没配"逐字段同形（AGENTS ㊷ / 本批 A2 的同一族在展示面的残留） | 本批已把这条扫进 §1 的 A 族采集口径（形状锁扫的是"故障→空/默认值/未启用"三类），但**修法需要同时动后端结构体 + 前端可见态 + 双语 i18n**，属产品改动；此刻批内浏览器四路刚在最终字节上收口，任何后端源码改动都会把下一把新鲜度闸重新触发（见 §3.9 与 N-144-H）。正确形状不是 `?` 上抛（那会把"文件信息"这一半有用的数据一起扔掉），而是**状态里带一个"配置未取到"的可区分标记**，前端把"未取到"与"未启用"分开展示。与 b141 的 `reportBoard` / b143 的边界层契约同族，建议与 b145 的失败态族一起做 |
| N-144-J | 出站**错误响应体**读取普遍折叠成空串：`ai/config_service.rs:294`、`ai/provider.rs:193`、`common/upload_scan.rs:124`、`service/im_robot_provider.rs:179/240`、`service/ip_location_service.rs:517`、`service/sms_provider.rs:203` 等站点写的是 `resp.text().await.unwrap_or_default()` ⇒ 依赖方返回的"为什么拒绝我"（配额、无效凭据、地区限制）在日志与告警里退化成空字符串，运维只剩"HTTP 4xx"可看。这与 A 族不同层：它不改变程序判定，只**削减可诊断性**，所以严重度低于 A2/A3，但成本同样低 | 需要一把跨出站的公共件（"读错误体 → 过 `sanitize_response_body` + `safe_truncate` → 空则给一个显式哨兵如 `（未取到响应体）`"），并让 `egress_audit` 与 `outbound_metrics` 的 reason 字段共用它。b137/b138 已把脱敏与截断收进单一实现，这一条是把"读取"也收进去；因涉及 6+ 个 provider 的返回形状，属独立一批（b145），且必须配一条"错误体读不到时文案不为空"的判据，否则改动只是把 `unwrap_or_default()` 换成 `unwrap_or("")`（同一件事的第二份写法，㉘） |
