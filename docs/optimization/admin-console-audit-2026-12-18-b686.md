# b686：近期新增 UI 功能真实浏览器 E2E 覆盖增强（MQ 管理面 + 我的消息收件箱）

- 时间：2026-12-31（本机本地时间；UTC 日志为 2026-12-30 晚）
- 范围：`stepby-vue/tests/e2e/main.mjs`（新增 F167、F168 并注册至 168）；根仓文档（本报告、主台账 §95、CHANGELOG、TESTING、基线 features=168、悬挂基线归档登记）。`stepby-axum` 零源码变更。
- 前置：b684（MQ 管理面）、b678/b679（我的消息收件箱与未读角标）、b685（三仓基线 root `dd56d0e6` / axum `93be2430` / vue `00816a7f`）。
- 结论：**b684 的 `/monitor/mq` 管理面与 b678/b679 的 `/user/profile/messages` 收件箱此前只有 Vitest / 后端单测，没有任何真实浏览器 E2E 覆盖**；本轮在隔离真实后端 + 真实 SQLite 隔离库 + 真实 Playwright Chromium 上补齐两条全链路，均通过，不引入任何产品 mock。

## 1. 方案核查与比选

| 议题 | 候选方案 | 取舍与落地 |
| --- | --- | --- |
| 剩余项选题 | A. E1/E2/E3 外部/远端阻塞项；B. Kafka TLS/SASL 原生依赖；C. 近期新增 UI 功能真实浏览器 E2E 覆盖增强 | **选 C**：A 中 E1 受根仓无 remote 阻塞、E2 需业务方真实账号、E3 多主机 TLS 集群耗时与外部依赖高；B 需联网补 openssl-src / nasm 等原生构建链；C 完全在本机可验证、直接补此前只有单测的两块新功能，风险低且当日可闭环。E1/E2/E3 等保留在路线图未完成清单。 |
| 测试数据注入 | A. 纯 UI 新建数据；B. 真实 API 造数；C. node:sqlite 直连隔离库注入并 finally 清理 + 真实接口/浏览器双端对账 | **选 C**（沿用 main.mjs 既有 E2E 夹具范式）：MQ outbox 三态与站内信发送日志没有面向测试的公开创建接口，`node:sqlite` 只充当测试夹具注入器；所有断言仍由真实后端 API、真实页面 DOM、真实 SQLite 落库结果互相印证，不是 mock 产品行为。 |
| 失败态验证 | A. 跳过失败态；B. `page.route` 对单次 GET 注入 500 后撤拦截重试；C. 改产品代码造错 | **选 B**：沿用既有错误态 E2E 写法，仅注入一次 HTTP 500 验证页面「显示失败态而非空态 + 重试恢复」，不让产品代码为测试开后门；该 500 属测试主动制造，不是产品 mock。 |
| MQ 重放测试 | A. 只测前端按钮；B. 走真实 POST 重放并核对 DB 状态/审计/概览/幂等；C. 直接改 DB 模拟结果 | **选 B**：覆盖确认框取消零 POST 零审计 → 确认重放 `requested=1/replayed=1/skipped=0` → 行翻待投递与概览计数回归 → DB `status=pending/attempts=0/next_retry_at,last_error,published_at` 清空 → 同事务 1 条 `sys_audit_change UPDATE` 前后快照 → 同 id 再放幂等 `skipped=1` 且审计仍 1 条 → 清理零残留。 |
| 收件箱过滤口径 | A. 只验三条可见行；B. 额外注入两条应被过滤干扰行并断言不可见 | **选 B**：注入 `site` 但 `send_time IS NULL`、`channel_code=email` 两条干扰行，验证接口过滤口径 `site+成功+有发送时间+本人` 与 `isRead` 派生，UI 行数与角标同时闭合。 |

## 2. 落地内容

- **F167 `/monitor/mq`（MQ Outbox 监控与死信重放）**：在 `stepby-vue/tests/e2e/main.mjs` 新增 `testFeature167(page)` 并注册 `{id:167}`。覆盖：平台管理员 API 登录与概览基线；`node:sqlite` 注入 pending/dead/published 三态 outbox 夹具（唯一 eventType/eventId/payload 明文标记）；打开 `/monitor/mq` 捕获 `/monitor/mq/overview` 与 `/monitor/mq/outbox/list`；三态行、最近错误文案渲染；概览卡片 Provider 状态（off）与三项计数、最老 pending 与 API 对账；列表 DTO 不含 payload 明文；checkbox 仅 dead 可勾选、重放按钮「重放所选（0/1）」与禁用态联动；eventType / 状态=死信 筛选与重置；确认框取消零 POST/零审计/DB 保持 dead；确认重放真实接口回执与结果弹窗明细；重放后行状态翻待投递、概览 pending+2/dead 回落；DB 状态重置（attempts=0、next_retry_at/last_error/published_at 清空）与 `sys_audit_change` 1 条 UPDATE 前后快照；同 id 再次 API 重放幂等 `skipped=1` 且审计仍 1 条；finally 清理 outbox 夹具与对应审计行零残留。
- **F168 `/user/profile/messages`（我的消息收件箱）**：新增 `testFeature168(page)` 并注册 `{id:168}`。覆盖：API 登录与 admin `user_id` / 未读基线；注入 2 未读 + 1 已读站内信夹具 + 2 条过滤干扰行；接口可见夹具且不泄漏干扰行、`isRead` 派生正确；深链打开 `/user/profile/messages` 验证活动 Tab「我的消息」、三行列表、未读角标=基线+2；点击未读消息打开详情弹窗显示正文并 `POST /system/profile/messages/read/{id}` affected=1、角标减一、行标签转已读、DB `read_time` 落库；点「全部已读」`POST /system/profile/messages/read-all` affected=剩余未读、toast、未读角标消失、按钮禁用、API unread=0、DB 三行已读；`page.route` 注入一次列表 GET 500 后重新进入页面，断言失败态 `[data-test="my-messages-load-error"]` 可见、空态不可见、列表 0 行，unroute 后点「重试」200 恢复三行；finally 删除夹具并恢复基线未读行 `read_time`。
- **注册表与脚本卫生**：`features` 数组扩到 168 项、编号 1..168 连续；`npx prettier --write tests/e2e/main.mjs` 与 `node --check tests/e2e/main.mjs` 通过；F167 独立跑 **21 passed / 0 failed**（注册表自检 1 + 会话身份基线 1 + 功能断言 19），F168 独立跑 **10 passed / 0 failed**（注册表自检 1 + 会话身份基线 1 + 功能断言 8）；合并 `--feature=167,168` **30 passed / 0 failed / 0 SKIP**（注册表自检 1 + F167 20 + F168 9）。

## 3. 同类横向检索（四维）

1. **同判据**：检索 `main.mjs` / `deep-e2e.mjs` 内 `monitor/mq`、`mq/outbox`、`profile/messages`、`siteMessage`、`收件箱`、`我的消息` 引用。结论：本轮之前 `main.mjs` 与 `deep-e2e.mjs` 对 b684 MQ 管理面与 b678/b679 我的消息页均零 E2E 引用；`main.mjs` 中通知中心 notice-center 相关用例与站内信收件箱不是同一组接口/页面（`/system/notice` vs `/system/profile/messages`）。本轮补齐两条引用后再次检索确认 F167/F168 分别唯一注册、无重复编号。
2. **同入口**：MQ 管理面 3 个后端入口（`overview`、`outbox/list`、`outbox/replay`）全部经真实 HTTP 验证；站内信 4 个入口（`messages` 列表、`unread-count`、`read/{id}`、`read-all`）全部经真实 HTTP 验证；页面 DOM 与 API 返回及隔离 SQLite 状态三方对账。API 入口无 mock、无绕过。
3. **同渲染分支**：MQ 页三态行 + 概览卡片 + 筛选 + 按钮禁用态 + 结果弹窗均覆盖；我的消息页活动 Tab、列表、未读角标、详情弹窗、全部已读按钮、失败态/空态互斥与重试恢复均覆盖。未发现其它近期新增页面存在类似「只有 Vitest、无浏览器 E2E」的白名单面（b684 前端仅新增 MQ 页与告警指标选项；b678/b679 前端仅新增 profile 收件箱组件与 Navbar 角标，后者实时推送链路有 Vitest 与后端集成测试）。
4. **共享工具调用方**：沿用 `main.mjs` 既有 `apiLogin` / `api` / `assert` / `poll` / `launchBrowser` 等共享测试工具，不新增独立测试框架；新增的 `node:sqlite` 夹具连接复用既有 E2E_DB_PATH / STEPBY_DB 口径；`page.route` 500 注入后在 `finally` 中 `unroute` 并清理，合并跑验证 F168 的拦截不会漏到后续或前序功能（30/30 通过）。

## 4. 验证

- **隔离环境**：`_logs/b686_e2e_prep.py` 只读快照主库到 `_logs/b686_e2e_run/data/stepby.db`（users=2），复制 `.env`/uploads/backups，改写 `config.toml` 为 `127.0.0.1:18096` SQLite 隔离实例，镜像最新 `stepby-vue/dist`（`npm run build:embedded` 16.51s）；隔离后端由 `_logs/b686_start_backend.ps1` 启动（PID 24512，`/health` 200），`stepby-axum` 默认 feature `cargo build --offline --bin stepby-axum` 成功（11m19s）。未触碰生产 8080/主库。
- **后端日志通道**：`_logs/b686_e2e_run/logs/app.log` 硬链接到 `backend.stdout.log` 并设置 `STEPBY_BACKEND_LOG_DIR`，E2E 摘要确认「后端日志本轮窗口内无 ERROR/WARN 异常」。
- **F167 独立跑**：`_logs/b686_e2e_f167_2.log`，**21 passed / 0 failed / 0 SKIP**（日志汇总行），功能耗时 9.3s，点击落地失败 0，capture-hub 未分类 console error 0，后端日志窗口无 ERROR/WARN。
- **F168 独立跑**：`_logs/b686_e2e_f168.log`，**10 passed / 0 failed / 0 SKIP**，功能耗时 11.8s，后端日志窗口无 ERROR/WARN；浏览器控制台/网络错误各 1 条为测试主动注入的列表 500，capture-hub 已按资源状态码对账、未分类 0。
- **合并跑**：`_logs/b686_e2e_merged.log`，`node main.mjs --headless --feature=167,168` **30 passed / 0 failed / 0 SKIP**（F0 注册表自检 1 + F167 20 + F168 9），点击落地失败 0，capture-hub 未分类 0，后端日志窗口无 ERROR/WARN；验证顺序执行、夹具清理与路由拦截无相互污染。
- **脚本静态**：`node --check tests/e2e/main.mjs` EXIT=0；`npx prettier --check tests/e2e/main.mjs` **EXIT=0**（All matched files use Prettier code style，`_logs/b686_prettier_check.log`）。
- **收尾**：隔离后端 PID 24512 已停止、18096 端口不再监听；提交前 `dangling_audit.py` EXIT=0；stepby-vue 提交 `0af6901ede60cd6e76fd7380685d563b9f1ec18a`；root 主提交 `f78310bda3e47ce8d45db57f1ef3c283b7472727`（含 `stepby-vue` gitlink 更新与报告/台账/CHANGELOG/TESTING/AGENTS/基线，8 files / +70 / -4），`stepby-axum` 无改动保持 `93be24307cd90888fc0cdd044679a4eb6686e55d`；本段哈希回填随紧随的 docs 提交落地；提交后首跑抓到 lint-staged 备份 `484773f922db575ea6d409f8d3fd59861bb99cab`（树与 HEAD 逐字符相同、`git diff --stat` 为空），以旧归档 tip `705babcf2ca33f74fa446267aa801a1ca97837c9` 与备份为父生成归档包装 `15ce52fbc1bfd777ef0ca9444ca2c451809e2298`（tree=HEAD^{tree}），`refs/archive/lint-staged-backups` 前移并在 `docs/optimization/dangling-audit-baseline.json` dispositions 登记证据、`--update-baseline` 后 archived 438→439，复跑 `dangling_audit.py` **EXIT=0**（`_logs/b686_dangling_pre.log` / `_logs/b686_dangling_post2.log`）。
- **文档门禁**：首跑 `python scripts/run-gates.py --only doc` **PASS 6 / FAIL 1**——`docnum` 报 `main.features（AGENTS）: 文档=166 / JSON=168`，已同步 `AGENTS.md` 该行 166→168；复跑 `doc_num_guard.py` EXIT=0；终跑 **PASS 7 / FAIL 0 / UNRUN 0（30s，EXIT=0，`_logs/b686_gates_doc2.log`）**。`current-baselines.json` `main.features` 166→168。

## 5. 未覆盖边界（如实声明）

- F167 未覆盖 `monitor:mq` 租户普通用户的 403 / 菜单不可见浏览器面（后端集成与权限守卫已有测试；平台专属三层守卫已在 b684 验证）。
- F168 未覆盖 Navbar 未读角标与 WebSocket `siteMessage` 实时推送的浏览器驱动链路（b679 已有 Vitest 与后端测试；本批仅覆盖「我的消息」页签内列表/未读/已读/失败态/重试，未驱动真实 WebSocket 推送刷新 Navbar 角标）。
- F168 的一次 HTTP 500 为 `page.route` 测试注入以验证失败态与重试，不是产品缺陷或 mock 产品行为。
- 默认只跑本会话相关测试，未跑全量 main/deep/a11y/actgate 与 cargo 全量；按十轮节奏由后续全量轮覆盖。
- 路线图更大范围未完成项（本轮未动）：E1 远端 CI 实跑（根仓无 remote）、E2 真实外部账号/试点验收（需业务方）、E3 多主机 TLS/mTLS Redis 集群联调、Kafka TLS/SASL、M4 远端 CI 容器化、R3 ABAC/OPA、R4 云 KMS SDK、R5 高级 BPMN/BI、R6 NL2SQL（暂缓）。
