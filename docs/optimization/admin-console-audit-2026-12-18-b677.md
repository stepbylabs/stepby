# b677 · 告警与消息高级路由统一审查（报表订阅模板解析 fail-closed 收敛 + 报表快照闸测试串行化）

> 轮次：b677（2026-12-25）｜范围：`stepby-axum/src/service/sys_report_service.rs`、`locales/{zh-CN,en-US}.yml`、`src/common/resource_gate.rs`、`src/integration_tests/{sys_report,resource_gate}.rs`；`stepby-vue` 零改动。
> 约束：不新增表/迁移/路由/权限/依赖/配置项/前端改动；不 mock、不写占位；保留 b98/b232 既定语义（邮件渠道关闭/收件人为空仍算已完成），只把"配置或基础设施解析失败被当成没有尝试"的静默失败收敛为可归因的 fail-closed。

## 1. 核查、方案比较与落地

### 1.1 候选与高级路由四路审查

| 候选 / 路由入口 | 核查结论 | 证据位置 | 判定 |
| --- | --- | --- | --- |
| P1 运行态/UNRUN 项（本轮不选） | 真实外部账号、平台凭据、试点用户验收与远端 CI 仍阻塞，本机无法真实闭环；不选 | b663 §7 / b670 报告未验证边界 | 维持阻塞 |
| P2 告警与消息高级路由统一审查（选中） | b663 §7 指定候选；逐路复核模板/渠道选择是否存在"解析失败静默改道/静默丢通知" | 本节下表 | 采用 |
| `sys_alert_rule` 外发 | 已 fail-closed：发送前统一 `resolve_notify_route(channel_id, template_id)`，解析失败写 `status='2'` 待重试行并返回原因；协议字段与 `SendDto.channel_code` 均使用规则显式配置渠道，不回落默认渠道；`evaluate_all` 对坏指标/比较器显式失败聚合 WARN | `sys_alert_service.rs::notify` / `resolve_notify_route` / `evaluate_rule_detailed` | 无需改动 |
| Alertmanager 入站 | b663 已 fail-closed：有序多路由取首条命中，命中路由解析失败直接 503 且不回溯到后续路由；模板固定 `alertmanager_alert` / `alertmanager_recovered` | `alertmanager_service.rs`（b662/b663 已验） | 无需改动 |
| 导出订阅结果通知 | 逐渠道走 `msg_service.send`（`channel_code` 显式），模板/渠道缺失或停用返回 `Err` 计入 `failed`，写 `last_notify_status/error` 并在管理端可见；租户门禁 blocked 记 skipped/failed 留痕；补偿扫描有界 | `export_preset_service.rs::send_subscription_notify_channel` / `notify_one_subscription` / `sweep_export_subscription_notifications` | 无需改动 |
| WebHook 事件 | `subscribed_events` 为 NULL 才是全事件；非空 JSON 解析失败按 fail-closed 返回"不匹配"，不会静默扩成全事件；未命中回调不投递也不会伪造成功日志；无模板路由分支 | `sys_web_hook_service.rs::hook_matches_subscribed` / `emit_event` | 无需改动 |
| 通知邮件 `notice_email` 模板 | `render_template_by_code("notice_email")` 除 `Some` 外（含 `None`/`Err`）回落内置等价默认文案，仍真实投递邮件，不是静默跳过；属于有意回退 | `sys_notice_service.rs::render_notice_email` | 有意回退，不改 |
| 报表订阅站内信 `report_push` 模板 | **缺口**：`Ok(None)`（模板缺失或停用）与 `Err`（查询失败）原先都只打 WARN、不计 `delivery_attempts`；只配站内信的订阅因此 0 投递却返回成功并推进 `last_run_time`，调度器此后不再补发；同时配邮件时邮件先发出，模板查询失败在错误时点暴露 | `sys_report_service.rs::run_subscription_locked`（b677 前 1975–2057 行） | **本轮修复** |
| 报表快照闸 `report:snapshot` 测试并发 | **附带发现**：5 个 `sys_report` 集成测试均真实经过 `report:snapshot`（2 permits），并行执行时 `test_report_chain` 被并发订阅用例挤到 429（`_logs/b677_sys_report_suite.log`）；`resource_gate` 满闸用例同样需要独占两路许可 | `sys_report_handler.rs` 两处 `try_enter(ReportSnapshot)`；`resource_gate.rs` 满闸测试 | **本轮修复** |

### 1.2 方案比较与采用

| 方案 | 取舍 | 结论 |
| --- | --- | --- |
| A：仅把 WARN 升级为 ERROR，不改执行结果 | `last_run_time` 仍会被推进、调度器仍不补发；运维不看日志就永远发现不了漏发 | 弃 |
| B：连带把邮件渠道 Off 也改成失败 | 改变 b232-B1 与 b98 既定口径（平台邮件未启用=该渠道没有尝试，默认部署零 SMTP 时不应让存量订阅全部变红） | 弃 |
| C：模板查询失败只计 attempts 并继续邮件，最后统一报 `push_all_failed` | 邮件在模板查询失败后才发送，若错误提前暴露会重复发；且错误文案无法归因到 `report_push` | 弃 |
| D：投递前预检 + 基础设施失败早退 + 模板缺失/停用按待投递人数计失败 + 全失败返回可归因 400 + 保持邮件 Off/空接收人既有语义 | 接收人解析与模板查询都在任何投递动作前完成；`Err` 零投递上抛，避免重复邮件；`Ok(None)` 每个待投递接收人计一次失败尝试，全部失败时不推进 `last_run_time` 并点名 `report_push`；配置恢复后下个周期自然到期补发；邮件与站内信部分成功仍按既有"全部失败才不推进"策略 | **采用** |
| 报表快照闸并发方案 A：把生产 `ReportSnapshot.permits()` 从 2 提到 3+ | 为测试放宽生产并发上限，且会增加快照计算并发压力；违反"不要为测试放宽生产闸" | 弃 |
| 报表快照闸并发方案 B：移除 `resource_gate` 满闸测试或跳过 `sys_report` 断言 | 降低真实覆盖 | 弃 |
| 报表快照闸并发方案 C：测试专用 `REPORT_SNAPSHOT_TEST_LOCK` 串行化所有同闸测试 | 生产 permits/断言零变化；只在 `#[cfg(test)]` 存在；彻底消除"绿红由并行度决定" | **采用** |

### 1.3 缺陷、根因与落地位置

| 面 | 根因与实测证据 | 落地实现 |
| --- | --- | --- |
| 报表订阅 `report_push` 模板解析失败被当成"没有尝试" | 旧 `run_subscription_locked` 先发邮件、后查站内信模板；`Ok(None)` / `Err` 两支只 `tracing::warn!` 后跳过，`delivery_attempts` 不加。只配站内信且模板缺失/停用时 `delivery_attempts=0`，直接越过 `attempts>0 && emails_sent+site_msgs==0` 判定并 `update_last_run_time`；同时配邮件且模板查询 `Err` 时邮件已发出，若后续改为报错会重复投递 | `stepby-axum/src/service/sys_report_service.rs`：接收人 `parse_id_list`/`partition_recipients` 与 `render_template_by_code("report_push")` 移到邮件投递之前；`Err(e)` 直接 `?` 上抛（零投递）；`Ok(Some)` 存 `site_recipients`；`Ok(None)` 记 `site_template_missing_recipients`；进入站内信段后 `delivery_attempts += site_template_missing_recipients`；全失败且模板缺失时返回 `ServiceError::bad_request(error.report_sub.push_template_missing)`，否则沿用 `push_all_failed` |
| 新增错误文案 | 无现成可归因 key，前端/API 只能看到泛化"尝试 N 次成功 0 次" | `stepby-axum/locales/zh-CN.yml` / `en-US.yml` 的 `error.report_sub.push_template_missing`（点名 `report_push` 与待投递人数，说明未推进上次执行时间） |
| 并发集成测试撞 `report:snapshot` 2 permits | `sys_report_handler.rs` 的 `/system/report/{reportId}/preview` 与 `/system/report/sub/{subId}/run` 都 `try_enter(HeavyEntry::ReportSnapshot)`；此前 4 个 `sys_report` 集成测试并行已接近上限，新增第 5 个后 `test_report_chain` 实测 HTTP 429（`_logs/b677_sys_report_suite.log`）；`resource_gate` 满闸测试注释此前称"ReportSnapshot 无任何测试占用"已不符合事实 | `stepby-axum/src/common/resource_gate.rs` 新增 `#[cfg(test)] pub(crate) static REPORT_SNAPSHOT_TEST_LOCK: tokio::sync::Mutex<()>`（仅测试存在）；`integration_tests/sys_report.rs` 5 条测试与 `integration_tests/resource_gate.rs` 满闸测试、`sys_report_service.rs` b656 用例（直连 service，防御性持锁）在用例入口获取同一把锁；更新 `resource_gate` 的过时注释；生产 `permits=2` 与业务断言零改动 |
| 集成测试回归判据 | 需证明不是"一律拒绝"也不是只校验状态码 | `integration_tests/sys_report.rs` 新增 `test_subscription_site_template_missing_fails_closed_and_recovers`：无模板触发 ⇒ 400 + 文案含 `report_push` + `last_run_time` 保持 NULL + 发送日志 0 条；创建启用模板 ⇒ 200 且 `siteMsgs=1` + 写入时间；停用模板并重置 `last_run_time=NULL` ⇒ 仍 400 + 保持 NULL；重新启用 ⇒ 恢复 200 和 `siteMsgs=1` |

### 1.4 同类横向检索（四维）

- **同判据**：全仓 `render_template_by_code(` 共 3 处命中，仅 2 个业务调用点——`sys_report_service.rs`（本轮修复）与 `sys_notice_service.rs::render_notice_email`（缺失/查询异常回落内置等价默认文案，仍真实发送，属有意回退，不改）；第 3 处为 `sys_msg_service.rs` 定义本身。`msg_service.send` 调用方逐一复核：`sys_report_service.rs`（本轮）、`export_preset_service.rs`（错误计 `failed` 并写 `last_notify_status/error`）、`sys_flow_service.rs`（失败 WARN 不阻断业务审批流，模板由 flow 初始化 seed 提供）、`sys_msg_handler.rs`（后台管理手动发送直接返回业务错误）——均无"解析失败后伪装成功"。
- **同入口**：`/system/report/{reportId}/preview`（`sys_report_handler::report_preview`）与 `/system/report/sub/{subId}/run`（`sys_report_handler::sub_run`）是两个唯一获取 `HeavyEntry::ReportSnapshot` 的入口；服务层 `run_due_subscriptions` / `run_sub_now` 直连不经 HTTP 闸，保持原样；所有会真实进入该闸的测试已统一持有 `REPORT_SNAPSHOT_TEST_LOCK`。
- **同配置**：无新增配置项、环境变量、表、迁移、路由、权限键、Redis 键、依赖或前端改动；`config_parity --gate` 维持结构体 44 / 代码侧键 226 / 模板键 198 / 不可判定 95，已知路径 226 / 开放前缀 1；`stepby-vue` 零改动（沿用 b670 基线 470 files / 4242 tests）。
- **同基础设施**：仅新增 1 条 `error.report_sub.push_template_missing` 中英文文案（键集对称）；报表快照闸的 `permits=2`、指标渲染与反查表零改动；测试串行锁仅编译进 `cfg(test)`，生产二进制不含该静态量。

## 2. 测试、门禁与验证

- 定向集成测试：`cargo test --lib --offline integration_tests::sys_report::test_subscription_site_template_missing_fails_closed_and_recovers -- --exact --nocapture` **1 passed / 0 failed（6.30s，`_logs/b677_targeted_report_template.log`）**，覆盖模板缺失、创建恢复、停用再失败、重新启用恢复四段真实 HTTP 链路。
- 并发回归：`cargo test --lib --offline integration_tests::sys_report::` 首跑在加锁前 **4 passed / 1 failed**（`test_report_chain` 因 `report:snapshot` 闸满 429，`_logs/b677_sys_report_suite.log`）；加锁后随全量回归 5 条全部通过（`_logs/b677_full_backend.log`）。
- 全量后端回归：临时密码 Redis 容器 `stepby-test-redis-b677` 下 `cargo test --lib --offline` **3729 passed / 0 failed / 1 ignored（484.40s，TEST_EXIT=0，`_logs/b677_full_backend.log/.exit`）**；较 b676 的 3728 **+1 / 消失 0**。
- 格式：`cargo fmt --all -- --check` EXIT=0（`_logs/b677_fmt.log/.exit`）。
- Clippy：`cargo clippy --offline --lib --tests --bins -- -D warnings` EXIT=0（1m32s，`_logs/b677_clippy.log/.exit`）。
- 静态矩阵：`_logs/b677_run_static.ps1` 39 节全部 EXIT=0（`_logs/b677_static_audits.log`，`STATIC_SCRIPT_EXIT=0`）；`config_parity --gate` 结构体 44 / 代码侧键 226 / 模板键 198 / 模板段 41 / 不可判定 95，已知路径 226 / 开放前缀 1；`openapi_route_audit` 文档出口 488 / 声明 488 / 响应契约 488 / 运行面 path 412，基线内无文档端点 0。
- 手工守卫：`_logs/b677_run_guards.ps1` 11/11 EXIT=0（`_logs/b677_manual_guards.log`）。
- 文档门禁：`python scripts/run-gates.py --only doc --log _logs\b677_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0（123s，DOC_GATE_EXIT=0，`_logs/b677_gates_doc.log`）**。
- Graphify：`C:\Users\Jeff\.local\bin\graphify.exe update .` EXIT=0（52082 nodes / 109436 edges / 1847 communities，`_logs/b677_graphify.log`）。
- 悬挂审计：提交前 `_logs/b677_dangling_pre.log` EXIT=0、提交后 `_logs/b677_dangling_post.log` EXIT=0，合计 20 枚既有基线无新增（root 14 / stepby-axum 6 / stepby-vue 0），archived 433 枚逐枚核对。
- 未触碰：生产容器、主库 `stepby.db` 与 8080 端口；仅本地临时测试 Redis 容器 `stepby-test-redis-b677`，收尾移除（`_logs/b677_container_cleanup.log`，`LEFTOVER` 为空）。

## 3. 影响面、文档与未验证边界

- 文档同步：新建本报告；主台账 `docs/optimization/admin-console-audit-2026-12-18.md` 新增 §86；`CHANGELOG.md` 顶部新增 b677 条目；`stepby-axum/docs/testing-guide.md` 追加 b677 附录。
- 代码影响面：`stepby-axum` 6 个源码/文案文件（`src/service/sys_report_service.rs`、`locales/zh-CN.yml`、`locales/en-US.yml`、`src/common/resource_gate.rs`、`src/integration_tests/sys_report.rs`、`src/integration_tests/resource_gate.rs`）+ `docs/testing-guide.md`；无新表、无新迁移、无路由/权限/依赖/配置/前端改动。
- 兼容性：既有成功链路、部分成功链路、邮件渠道 Off、接收人为空、`push_all_failed` 文案与 HTTP 500 语义保持；仅模板缺失/停用且全部尝试失败从"200 成功"改为"400 可归因错误 + 不推进 `last_run_time`"；模板查询基础设施失败从"吞掉 WARN"改为"提前上抛、零投递"。
- 未验证边界：GitHub 远端 CI（根仓无远端）未触发；真实外部账号/平台凭据/试点用户（P1）仍阻塞；`sys_alert_rule` 外发、Alertmanager 入站、导出订阅通知、WebHook 事件本轮为只读复核与既有测试基线，未新增真实外部服务联调（不 mock）；生产库、8080 与生产容器零触碰。

## 4. 三仓提交与收尾

- `stepby-axum`：`9c09908b01d78b7aea437eb0ce29a5397c5f048d`（commit `9c09908`，7 files / +344 / -82：`docs/testing-guide.md`、`locales/en-US.yml`、`locales/zh-CN.yml`、`src/common/resource_gate.rs`、`src/integration_tests/resource_gate.rs`、`src/integration_tests/sys_report.rs`、`src/service/sys_report_service.rs`）。
- `stepby-vue`：无变更，保持 `1f27969d54f6fbbec408e2ef606006fe21c3a29b`（commit `1f27969d`）。
- `root` 主提交：`51651a9be6558f261715a290709368207e1bcf44`（commit `51651a9`，4 files / +115 / -1：`CHANGELOG.md`、主台账 §86、本报告、`stepby-axum` gitlink 更新为 `9c09908`）。
- 收尾核验 `_logs/b677_git_verify.log`：root/axum/vue 三仓工作区均 clean、stash 0、root gitlink 与 `stepby-axum` HEAD 一致；提交后悬挂审计 20 枚既有基线无新增（`_logs/b677_dangling_post.log`）；临时 Redis 容器已移除（`_logs/b677_container_cleanup.log`）；收尾哈希记录提交见根仓 `docs(root,b677)` 提交。