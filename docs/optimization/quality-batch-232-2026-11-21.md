# 质量优化台账 b232（2026-11-21）

## 1 起点与基线

- 起点：根仓 `f6cbf78`（b231 终态）/ stepby-axum `297eb9b` / stepby-vue `3a10710`。
- **工作区存在跨会话中断的 b232 半成品**：axum 5 文件未提交（订阅推送闸 + WebHook 重试闸 +
  两个新锁键 + 构造接线）、vue 6 文件未提交（EditableCell 焦点归还、TagsView 右键菜单键盘可达、
  build-freshness 模式派生、2 个新守卫/测试）、根仓 2 文件未提交（build-all.ps1 契约行校验、
  hanging baseline 归档回填）。按项目铁律，跨会话半成品先当"未验证"处理：逐项回码取证后才继续。
- 悬挂审计起点：基线含 b231 两枚 lint-staged WIP（f4a7268 / a6e9aab）已归档 c52c306，无新增。
- 本轮性质：**半成品收口（验证 + 修半成品自带回归）+ 三路深审新立项 + 每项即时四维度横查**。
- 深审方式：后端可靠性 / 前端 UX 可访问性 / 构建门禁设施三路并行只读；主审逐条回码复核，
  深审夸大项以守卫实测为准不立项（例：前端"空 catch 吞错误"经核实 request.ts 全局拦截器已弹错，
  判为刻意避免重复提示，不立项）。

## 2 立项清单与更优方案裁决

### 2.1 b232 半成品收口（跨会话遗留，逐项回码后继续）

- **S1（订阅推送跨实例互斥闸）**：`run_sub_now`（手动）与 `run_due_subscriptions`（定时）此前都裸写
  `last_run_time`，两路并发用同一旧快照各自完整投递 ⇒ 收件人收到两份报表。半成品已落 `with_write_guard`
  按 sub_id 分片、覆盖"读 sub→快照→投递→写时间"整窗。
  - 裁决：保留。更优方案=独立锁键而非拿 `last_run_time` 当 CAS 版本号（后者会把"全部投递失败"
    也记成已执行，破坏 b98 语义）；SharedStore 抽象不硬编码 Redis（auto/local/redis 三档）。
- **S2（WebHook 失败日志重试闸）**：`retry_logs` 读失败日志逐条 `deliver_body`（外部 HTTP 不可回滚），
  原日志状态恒 '1' 无 CAS 认领，两次并发重试各发一次相同签名的重放。半成品已落按 log_id 分片的闸。
  - 裁决：保留。闸放在租户校验/payload 原样解析之后（判定失败先 continue，不"认领了没投"）；
    429 记 INFO 跳过（另一路正在重试），存储不可用 503 上抛（fail-closed 不吞成跳过）。
- **S3（EditableCell 焦点归还）**：退出编辑态焦点落到 body，键盘用户无法接着 Tab。半成品已落
  `exitEdit()` 单一出口（五个 return 点全覆盖）+ nextTick 后 focus 根单元格 + Esc 取消。
- **S4（TagsView 右键菜单键盘可达）**：b89 补了 menuitem 的 tabindex/回车，但没有"怎么进得去"和
  "怎么退出来"。半成品已落打开聚焦首项 + Esc 关菜单 + 焦点归还触发源。
  - 半成品自带回归：`contextMenuEsc.guard.test.ts` 用 `fileURLToPath(new URL('./x', import.meta.url))`
    在 vitest 下产生非 file scheme ⇒ 整个 suite TypeError（回码实测）。改为与同目录
    `tabIdentity.guard.test.ts` 同范式（`fileURLToPath(import.meta.url)` 直接取当前模块路径再 resolve）。
- **S5（build-freshness 模式派生）**：仓根硬编码清单 4 个文件里 2 个后缀早不存在，而真参与构建的
  `eslint.config.mjs`/`vitest.config.ts`/`.env.*`/`tsconfig*.json` 一个没进面 ⇒ 改它们不判陈旧，
  整组 e2e 新鲜度闸形同虚设。半成品已改按模式派生 `ROOT_FILE_RE`。
- **S6（根仓 build-all.ps1 + baseline）**：`.env.embedded` 只验文件存在，内容改坏照样构建成功。
  半成品加了契约行正则校验；baseline 补 b231 两枚 WIP 归档登记。

### 2.2 三路深审新立项（本轮新增，先证伪再立）

- **B1（P1，后端可靠性）**：报表订阅邮件投递把"邮件未启用"折叠成"投递成功"。
  - 证据（回码）：`send_text` → `send` → `send_gate()`，Off 态返回 `Ok(())` no-op；报表订阅
    `Ok(()) => emails_sent += 1` 计成功，绕过 b98"全部失败不推进 last_run_time"。而同投递体内
    站内信"模板缺失→warn 不计成功"口径相反。横查 `sys_msg_service.rs:1187` 对 `availability()`
    三态显式处理（Off→400 / Broken→503 / Ready→发），是本缺陷的正确范式。
  - 更优方案：不用布尔 `is_enabled()`（会把 Off/Broken 折成一个 false，正是 b144 立案形状），
    而是复用 `availability()` 三态与 sys_msg_service 同源：Off→warn 一次且**不计 attempts**
    （渠道关闭=没尝试，符合 b98"没尝试仍算完成"），Broken/Ready→进投递分支（Broken 的 send_text
    返回 Err 自然计失败）。
- **B2（P1，S6 半成品横查连带）**：S6 的契约行正则只验"存在一行空基址"，可被后置重复键绕过。
  - 证据（PowerShell 真机）：`VITE_APP_BASE_API=''` 后追加 `='/prod-api'` 时正则仍 PASS，但 dotenv
    后写胜出，实际生效值是 `/prod-api`（嵌入形态全 404）。
  - 更优方案：取**最后一个**赋值行（= 实际生效值）判空，并禁重复定义（多写本身即隐患，易漂移）。
- **G1（P1，S5 半成品横查连带）**：S5 修了仓根配置文件采集面，但 appSources 仍漏 .svg 与 public/。
  - 证据（回码）：`APP_EXT` 不含 `.svg`，而 `src/assets/icons/svg` 下 113 个图标经 `import.meta.glob`
    被 vite 打进产物；`walk` 只扫 `src/`，而 `public/` 下 pwa/icon.svg、favicon、bg-login.webp 被
    vite 原样拷入产物（`stepby-axum/frontend-dist/pwa/icon.svg` 实证）。改这些文件不判陈旧=假绿。
  - 更优方案：`APP_EXT` 补 `.svg`；`public/` 整目录纳入（不限扩展名，public 下任何文件都是产物输入），
    walk 加 `allFiles` 参数；selftest 补 svg/webp 两类夹具。
- **F1（P2，前端 UX）**：个人资料页 nickName 校验口径漂移。
  - 证据（回码）：后端 `ProfileUpdateDto.nick_name` 带 `garde(length 2..30)`，前端 `userInfo.vue`
    只 `required` + HTML maxlength=30（1 字放行→后端 400）。横查 `nickNameRequired` 全树仅两处，
    姊妹页 UserFormDialog 已接 FIELD_LIMITS，userInfo 是唯一漏点。
  - 更优方案：与姊妹页同源走 `FIELD_LIMITS.nickName` 单一事实源，任一侧改数字由
    `fieldLimits.guard.test.ts` 跨仓钉住；守卫扩 L5 腿覆盖两页（防一处被回退）。
  - 存疑证伪：深审另报"`.catch(() => {})` 空吞 400 让用户看不到错误"——回码 `request.ts:605`
    全局拦截器已对所有 error 弹 `ElMessage`，空 catch 是刻意避免重复提示，**不立项**。

### 2.3 存疑挂账（维持不动，附理由）

- Pagination pageSize 双请求（b231 挂账）：本轮无新 victim，维持。
- password 策略 / DST 歧义 / AK 签名不含 query / 配置 clamp / 租户配置兜底 / 2 处并发写唯一约束：
  沿用 b217–b231 裁决（产品语义层差异 / 无触发语料 / 协议兼容 / fail-closed / 设计决定 / 唯一约束已兜底）。

## 3 逐项落地与四维度横查

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具调用方），发现同类一并修复。

### S1 订阅推送互斥闸（P1）

- **落地**：`write_guard.rs` 新增 `report_sub_push_key(sub_id)`；`SysReportService` 注入 store，
  `run_subscription` 抢闸（`REPORT_SUB_PUSH_LOCK_TTL_SECS=120s`）后委托 `run_subscription_locked`；
  `state.rs` / `scheduler/mod.rs` 构造接线（两处都从同一 AppState.store 取，手动与定时落同一键）。
  两枚形状锁（`report_push_is_guarded_before_any_delivery`、`report_push_key_is_sharded_by_sub_id`）。
- **四维度横查**：
  - ① 同一判据（with_write_guard 调用）：全 `src` 8 处（pat/dept/replay/erasure/chunk/report/webhook/
    upload_chunk），逐个确认 with_write_guard 三铁律（覆盖整窗/提交后释放/不可用 503）——共享实现单点，
    本处只新增调用方，无判据副本。
  - ② 同一入口（run_sub_now 手动 + run_due_subscriptions 定时）：回码确认两处都汇入 `run_subscription`
    （1114/1128 行），无旁路直调 `run_subscription_locked`（形状锁断言全局仅定义+调用各一次）。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：改 `SysReportService::new` 签名后全量 grep 构造点——state.rs 1 + scheduler 1，
    cargo check --all-targets EXIT=0 确认无遗漏调用方。

### S2 WebHook 重试闸（P1）

- **落地**：`write_guard.rs` 新增 `webhook_retry_key(log_id)`；`SysWebHookService` 注入 store，
  `retry_logs` 逐条按 log_id 抢闸（`WEBHOOK_RETRY_LOCK_TTL_SECS=60s`）后投递；`with_shared` 构造
  local store（该路径只走 deliver，不进重试闸）；5 处测试构造点接线。两枚形状锁
  （`webhook_retry_is_guarded_before_delivery`、`webhook_retry_key_is_sharded_by_log_id`）。
- **四维度横查**：
  - ① 同一判据：同 S1，with_write_guard 共享实现，无副本。
  - ② 同一入口（retry_logs）：handler `sys_web_hook_handler.rs:447` 唯一入口；横查 `sys_msg_handler::
    retry_logs` 是**消息中心**重试（不同业务、同一方法名），其 `sys_msg_service::retry_logs` 已有
    `retry_pending` 单一事实源治理，不属本次 WebHook 贷物重放面，判定非同类。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：`SysWebHookService::new` 改签名后全量构造点（state.rs + 5 测试）已改，
    cargo check --all-targets EXIT=0。

### S3/S4 前端焦点族（P2）

- **落地**：EditableCell 的 `exitEdit()` 单一出口 + rootRef + Esc 取消（switch/select/date 编辑态
  也能 Esc）；TagsView 打开菜单聚焦首项、Esc 关菜单（早于全屏分支）、关闭归还 trigger。
  2 个测试 + 1 个静态守卫。修半成品回归：`contextMenuEsc.guard.test.ts` 源码读取范式改同目录已验证写法。
- **四维度横查**：
  - ① 同一判据（`fileURLToPath(new URL(...))` 崩溃范式）：全 `stepby-vue` grep 仅此 1 处，已修，无副本。
  - ② 同一入口（退出编辑态）：commit 的 5 个 return 点全走 exitEdit（单一出口）；cancel 也走，无遗漏。
  - ③ 同一渲染分支（右键菜单键盘可达）：b89 面（menuitem tabindex/回车）与本次面（进入/退出焦点）
    互补；`role="button" tabindex=0` 组件全树扫描，其余组件无"打开后焦点滞留触发源"同缺陷。
  - ④ 共享工具调用方：无共享工具改动。

### S5/S6/G1/B2 构建闸族（P1）

- **落地**：S5 ROOT_FILE_RE 模式派生仓根配置采集；S6 .env.embedded 契约行校验；
  G1 APP_EXT 补 .svg + public/ 整目录采集（walk allFiles 参数）+ 2 类 selftest 夹具；
  B2 契约行改"取最后一条赋值 + 禁重复定义"。
- **四维度横查**：
  - ① 同一判据（硬编码文件清单 / 只验存在）：`grep ROOT_FILES|postcss.config.js|VITE_APP_BASE_API`
    全仓仅 build-freshness.mjs 与 build-all.ps1，均已修，无第三处副本。
  - ② 同一入口（产物新鲜度）：`appSources` 是唯一采集点（backend-log-audit.mjs 等 e2e 脚本扫日志/
    性能，不判产物时效，非同类）；`build-all.ps1` 是唯一嵌入契约校验点（package-release.ps1 只处理
    反代档 dist，VITE_APP_BASE_API=/prod-api 是预期，非同类）。
  - ③ 同一渲染分支：无（构建设施）。
  - ④ 共享工具调用方：`walk()` 加 allFiles 可选参数（默认 false 兼容 src 原有调用），selftest 29 组
    双向全过，真树 appSources 采集数未因 public 加入而触发下限拒绝。

### B1 报表邮件三态（P1）

- **落地**：`sys_report_service.rs` 邮件分支改用 `MailAvailability` 三态（Off→warn 不计 attempts /
  Broken|Ready→投递），新增形状锁 `report_email_delivery_distinguishes_off_from_broken`。
- **四维度横查**：
  - ① 同一判据（MailerService 可用性三态）：`mailer.availability()` 是单一事实源（不设第三字段），
    调用方 sys_msg_service（三态正确）、health_probes、channel test 均已按三态处理，无副本。
  - ② 同一入口（send_text 调用方）：全 `src` 3 处（mailer_service 自身测试 2 + sys_msg_service 1 +
    sys_report_service 1）——sys_msg_service 已三态守卫，sys_report_service 本轮修，无遗漏。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：未改 send_text / availability 实现，只改报表一处调用口径，无级联。

### F1 nickName 校验口径（P2）

- **落地**：`userInfo.vue` 引入 FIELD_LIMITS，nickName rule 加 min/max + 参数化文案；
  `fieldLimits.guard.test.ts` 加 L5 腿（覆盖 userInfo + UserFormDialog 两页）。
- **四维度横查**：
  - ① 同一判据（FIELD_LIMITS.nickName）：全树引用点 UserFormDialog + userInfo + fieldLimits.ts 定义，
    现两页均引用，无写死 2..30 的第三处。
  - ② 同一入口（个人资料更新 vs 用户管理新增/编辑）：后端共用 `ProfileUpdateDto`/`UserEditDto` 的
    nick_name garde 2..30（同一约束），前端两入口已对齐。
  - ③ 同一渲染分支（nickName 输入框）：无其他渲染 nickName 的表单（grep nickNameRequired 仅两处）。
  - ④ 共享工具调用方：FIELD_LIMITS 是共享常量（只读引用），未改其值，无级联。

## 4 验证（本轮只测变化面，全量留第 10 轮）

> 上一全量在 b226（2026-11-20）；b232 为变化面轮。两个 cargo 任务曾并发争 target 锁（3 进程，
> 各跑 7 分钟无输出），诊断后停掉改串行，避免空等。

| 项 | 命令 | 结果 |
| --- | --- | --- |
| axum 编译 | `cargo check --all-targets` | EXIT=0（构造调用方全量一致） |
| axum clippy | `cargo clippy --lib -- -D warnings` | CLIPPY_OK / 0 warning |
| axum 两闸守卫 | `cargo test --lib …::report_push` / `…::webhook_retry` | 2/2 + 2/2 PASS |
| axum 写闸套件 | `cargo test --lib common::write_guard` | 7/7 PASS（含 fail-closed / Drop 兜底） |
| B1 形状锁 | `cargo test --lib …::report_email_delivery_distinguishes_off_from_broken` | 1/1 PASS |
| B1 变异实证 | 把三态 match 改回 `if is_enabled()` 折叠形态（编译合法） | 守卫精确转红并点名"必须显式处理 Off"，EXIT=101；还原后 Off arm=3、绿 |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue / baseline | 6 把全 PASS（240 md 0 违规，无悬空引用） |
| 前端焦点族 | `vitest run EditableCell/index.test.ts ContextMenu.focus.test.ts contextMenuEsc.guard.test.ts` | 9/9 + guard 4/4 PASS |
| fieldLimits | `vitest run fieldLimits.guard.test.ts` | 4/4 PASS（含新增 L5） |
| 构建新鲜度 | `node build-freshness.mjs --selftest` | SYNTH_OK 29 组双向（含 svg/public 夹具） |
| B2 契约闸 | PowerShell 真机 5 路径 | LEGAL PASS；覆盖/重复/删除/非空全 REJECT |
| PS 语法 | `Parser::ParseFile build-all.ps1` | 0 error |
| vue-tsc / eslint | `vue-tsc --noEmit` / `eslint` | 0 / 0 |
| prettier | `prettier --check` | 格式化后全合规 |

## 5 悬挂审计与提交

（见 §6 回填）

## 6 终态回填

- **环境缺位说明**：`cargo test --lib webhook_retry` 的宽过滤同时命中两个 Redis 集成测试
  （`test_webhook_retry_reports_real_delivery_result` / `…form_payload_is_not_degraded_to_placeholder`），
  `REDIS_URL` 未设、本机 6379 不可达 ⇒ 2 failed。这两枚是既有集成测试（本次 diff 未碰
  `src/integration_tests/`），属十轮全量 UNRUN 同类环境缺位，非本批代码缺陷；精确路径过滤的
  两枚形状锁单测 `…::webhook_retry_is_guarded_before_delivery` /
  `…webhook_retry_key_is_sharded_by_log_id` 均 2/2 PASS。
- **预先存在问题一并修复**：`cargo fmt --all --check` 暴露 b231 遗留的
  `src/handler/report_dataset_handler.rs` 注释对齐漂移（非本批改动），一并 fmt 归一；
  fmt 后复验 clippy 0 warning、三把形状锁全绿。
- **提交哈希**：stepby-axum `6d06a76` → stepby-vue `7ab2d87` → 根仓 `ca5635f`（脚本+TESTING+
  baseline+台账+2 gitlink）→ 本轮回填 `dangling-audit-baseline.json`（b232 lint-staged WIP
  `9027daa` 树哈希尺：tree=958134d=HEAD 7ab2d87 整树，diff 空，归档包装 `112e02c`）。
  三仓 tracked 干净、gitlink 逐字符一致；悬挂审计 17 枚全归档、无新增、覆盖 157 枚。
