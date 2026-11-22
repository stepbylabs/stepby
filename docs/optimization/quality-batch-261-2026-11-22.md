# 质量优化台账 b261（2026-11-22）

## 1 起点与基线

- 起点：根仓 `32ebc13`（b260 终态）/ stepby-axum `e9ee325` / stepby-vue `6f233e5`，三仓 tracked 干净、无半成品。
- 本轮性质：**三路深审（限时回读）+ 主审独立回码 + 3 项落地**。
- 深审回读：三路均在 15 tool turns 内回；后端 2 P2（数值 PII fail-open、导出类型不一致）、
  前端 1 P2（useExport 重入）、门禁 1 P2（ROUTE_ONLY 旁路）+ 1 附带观察（CI checkout 缺失），
  逐条主审回码复核后裁决。
- 与 b233–b260 刻意不重叠：不碰互斥闸/邮件三态/焦点族/字段长度/查询空串/字节格式化/
  提交假闸/SCIM 错误脱敏/WS 握手鉴权/i18n/apiCache/固定窗/方言门禁/悬挂归档。

## 2 立项清单与更优方案裁决

### 2.1 坐实落地项（3 项）

- **B1（P2，主审独立回码）**：报表订阅邮件**失败日志把原始 email 打进 WARN**。
  - 证据（回码）：`sys_report_service.rs` 失败分支 `tracing::warn!("...to={}", email)` 直出邮箱，
    而项目已有 `utils::masking::log_mask_email` 单一事实源（mailer_service 两处失败/成功日志都用它，
    `masking.rs:157` + b84 注释明确"邮箱属 PII"）。这是 b232 我改邮件三态分支时继承的旧代码——
    同一判据（PII 不进日志）在报表侧漏网。
  - 四维度横查：全后端 `tracing` 里带 email/to_addr 的生产点——mailer_service 已脱敏（2 处）、
    sys_msg_service 的 `to_addr` 是 user_id 数字（已 `parse::<i64>()`，非 PII，判不同）、
    sys_notice_service 只打封数（无 PII）——只有报表侧一处漏网。
  - 更优方案：直接复用 `log_mask_email(email)` 单一事实源（不是另写一个 mask），加形状守卫
    钉死"任何含 `to={}` 的 tracing 行必须含 log_mask_email"，且正向断言脱敏调用存在（防采集面空恒绿）。
- **F1（P2，前端深审）**：`useExport.handleExport` 无同步重入闸，连点并发多份导出。
  - 证据（回码）：`handleExport` 首行直接 `downloadLoading.value = true` 后发 `download()`，
    Element Plus loading 只改样式不拦点击；连点会重复发同一查询的导出请求（重复落盘、后端重复跑报表）。
    同一判据在 `ExportDialog::handleConfirm`（`if (exporting.value) return`）与 b259 的 12 处提交闸
    都已治理——useExport 是同族漏网。
  - 更优方案：不是给按钮加 disabled 样式，而是在 `handleExport` 首行加 `if (downloadLoading.value) return`
    同步闸（Vue3 ref 读写同步，b259 已证），success/fail 由 `.finally` 复位；测试用永不 settle 的
    Promise 模拟慢导出，断言"连点只发一份 + 释放后可再导出（闸不粘死）"。
- **G1（P2，门禁深审附带观察→主审坐实）**：CI `doc-gates` job 缺 `stepby-axum` checkout，推远端后四把门禁恒 FATAL。
  - 证据（回码）：`.github/workflows/ci.yml` 的 doc-gates job 只 checkout 根仓 + stepby-vue，
    但 run 块里 `placeholder_flag_scan.py`（AXUM=`stepby-axum/src`）、`config_parity_scan.py`
    （SETTINGS/TEMPLATE 在 stepby-axum/）、`pg_placeholder_scan.py`（AXUM=stepby-axum）、
    `stepby-axum/scripts/seed_diff.py --selftest` 四步硬依赖 axum 源码；根仓 gitlink 是空壳
    （无 .gitmodules），其余 7 个 job 都有显式 `path: stepby-axum` checkout，唯独此 job 漏。
    当前根仓无 remote、CI 从未执行，故是"预先存在的问题"而非当前假绿——但一旦推送即恒红。
  - 更优方案：补与其他 job 同形的 `actions/checkout`（repository: stepbylabs/stepby-axum,
    path: stepby-axum），并在 preflight 加 `test -d stepby-axum/src` fail-fast；新建
    `ci_checkout_guard.py` 静态守卫扫所有 job 的"run 引用子仓路径 ↔ checkout path"一致性，
    带 selftest 合成双向 + 真树采集面自证（≥8 job）。**可运行复现**：从真树临时删掉该 checkout，
    守卫精确点名 `job 'doc-gates' 的 run 引用了 stepby-axum/ 但没有 path: stepby-axum`。

### 2.2 深审候选裁决（不立项，附理由）

- **后端 P2「数值型 PII 脱敏 fail-open」**：`sanitize_value` 的 phone/idcard/email/bankcard
  分支要求 `val.as_str()`，数值型走不到 mask。但回码确认本系统所有 phone/email DTO 均为 String
  （sys_user/dept/tenant/entity 全数 String），无数值型字段；属"理论结构开口、当前无受害者"，
  按 b238/b243"防御性改进不立项"裁决，记入存疑。
- **后端 P2「导出类型不一致」**：深审描述模糊，主审回码 export 族已由 `excel.rs` 单一构造点
  + resource_gate 统一（b89/b90），未找到具体口径漂移 victim，不立项。
- **门禁 P2「ROUTE_ONLY 环境变量旁路 collect-warnings --gate」**：`enforceBaseline` 的
  `if (routeOnly) return 0` 是**设计意图**——分段跑批分母不是全站，本就不能与全站基线比；
  且该门禁仅人工台账跑（CI 不执行），深审给的"构造 summary"是理论风险非真实受害者。
  按"防御性改进不立项"驳回。

## 3 逐项落地与四维度横查

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具调用方）。

### B1 报表邮件日志 PII 脱敏（P2）

- **落地**：失败 WARN 改用 `crate::utils::masking::log_mask_email(email)`；形状守卫
  `subscription_logs_mask_email_addresses` 扫生产段所有 `tracing` + `to={}` 行必须含脱敏调用。
- **四维度横查**：
  - ① 同一判据（邮箱 PII 不进日志）：全后端 tracing 带 email/to_addr 生产点 4 处——
    mailer_service 2 处已脱敏、sys_msg_service 2 处 to_addr 是 user_id 数字（脚本 parse 已证）、
    sys_notice_service 只打封数、报表侧 1 处已修；无遗漏。
  - ② 同一入口（邮件发送失败）：send_text→send→send_gate 单一通道，失败只在这一处记日志。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：`log_mask_email` 是只读共享函数（masking.rs:157），未改其实现，无级联。

### F1 useExport 同步重入闸（P2）

- **落地**：`handleExport` 首行 `if (downloadLoading.value) return`；测试新增 1 条（11/11），
  慢导出 Promise 模拟连点只发一份 + 释放后可再导出。
- **四维度横查**：
  - ① 同一判据（导出的同步重入闸）：`useExport`（3 调用方：logininfor/dict-data/rateLimit）、
    `ExportDialog::handleConfirm`（已有闸）、`useCrudTable::handleExport`（b259 12 处提交闸）——
    三族同判据，前两处已有闸，useExport 本轮补齐。
  - ② 同一入口（handleExport）：composable 单一入口，3 页面共用，改一处全覆盖。
  - ③ 同一渲染分支（导出按钮 :loading）：3 页面按钮绑 `downloadLoading`，闸与 loading 同一 ref。
  - ④ 共享工具调用方：`download()` 未改，无级联；useExport.test.ts 11/11 全绿。

### G1 CI checkout 完整性（P2）

- **落地**：ci.yml doc-gates 补 axum checkout + preflight `test -d stepby-axum/src`；
  新建 `scripts/ci_checkout_guard.py`（本体 + --selftest），run-gates.py 注册 `cicheckoutsynth`/`cicheckout` 两把。
- **四维度横查**：
  - ① 同一判据（job run 引用子仓路径 ↔ checkout path）：全 8 个 job 扫描，doc-gates 修复前唯一违例；
    改后真树 0 findings；合成的"有 checkout"/"不引用子仓"两好 job 不误报。
  - ② 同一入口（checkout 配置）：`actions/checkout` with.path 是全 workflow 统一形态（6 job 已有），
    本轮 doc-gates 补齐第 7 处，无第二套机制。
  - ③ 同一渲染分支：无（CI 配置）。
  - ④ 共享工具调用方：新增独立脚本，接进 run-gates 电池两把（自检+本体），selftest 87 条全过、
    `--only cicheckout` PASS；未改既有门禁脚本，无级联。

## 4 验证（本轮只测变化面，全量断面 b257）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 后端 PII 守卫 | `cargo test --lib ...subscription_logs_mask_email_addresses` | 1/1 PASS |
| PII 守卫变异 | 改回裸 email WARN | 精确点名第 1238 行，EXIT=101；还原 grep=2 |
| 后端格式/clippy | `cargo fmt --all --check` / `cargo clippy --lib -- -D warnings` | 见 §5 回填 |
| 前端 useExport | `vitest run useExport.test.ts` | 11/11 PASS（格式化前后各一次） |
| 前端类型/lint/格式 | vue-tsc / eslint / prettier | 0 / 0 / 全合规 |
| CI 守卫 | `ci_checkout_guard.py --selftest` + 真树 | SELFTEST_OK + 真树 0 findings |
| CI 守卫变异 | 真树临时删掉 doc-gates 的 axum checkout | 精确点名 doc-gates（可运行复现） |
| run-gates 接线 | `--selftest` + `--only cicheckoutsynth` / `--only cicheckout` | 87 条 + 1/1 + 1/1 PASS |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue | 5 把全 PASS（269 md 0 违规） |

## 5 终态回填

- **改动面**：axum 1 文件（sys_report_service.rs PII 日志 + 守卫）、vue 2 文件（useExport.ts 重入闸 +
  测试）、根仓 4 项（ci.yml checkout、ci_checkout_guard.py 新脚本、run-gates.py 两把门禁、本台账）。
  **三处守卫/测试全部做了变异实证**（PII 日志去脱敏→点名 1238 行；useExport 去闸→重入测试红；
  CI 去 checkout→点名 doc-gates），证明非虚锁。
- **两个不立项项的理由留痕**：数值型 PII（DTO 全 String，无数值受害者）、ROUTE_ONLY 旁路
  （分段跑批设计意图，仅人工台账跑）——按 b238/b243"防御性改进不立项"裁决。
- **后台任务协调**：cargo（axum）与 vitest（vue）工具链不同可并行；cargo test 与 clippy 曾因并发
  争 target 锁（历史教训），本轮合并为单次串行调用，无锁死。
- **提交**：stepby-axum `0c2833d` → stepby-vue `eada57e` → 根仓 `6d7d112`（ci.yml + 新脚本 +
  run-gates + 台账 + 2 gitlink）→ 本轮 baseline 回填。
- **悬挂审计**：两枚新增——axum `34c0100`（amend 中间态，tree=`e7ab5e6`=HEAD 整树，归档
  `f7918e6`，axum 首次建 archive ref）、vue `311679a`（lint-staged WIP，tree=`bf09de4`=HEAD 整树，
  归档 `f7bbf93`）——均树哈希尺空 diff、无独有内容。最终 18 枚 red=[]，覆盖 vue 174 枚。
- **终态**：三仓 tracked 干净、gitlink 逐字符一致、无残留 cargo 进程。
