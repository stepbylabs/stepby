# 质量批次 b280（2026-11-23）

- **轮次**：第 53 轮·**全量触发轮**（b267 后第 10 轮，按"每十轮一次全量"规则跑全量门禁电池 + 全量 libtest + 全量 vitest）。
- **扫描方式**：四路并行深审（后端调度/缓存/报表、前端表格/弹窗/a11y、门禁分母/needle/载体、部署配置/探针/持久化），前序已审方向不重复。
- **前置**：起点三仓干净（`75fa297`/`e97dd58`/`07847ab`）、悬挂 22 枚无新增；18 把起点门禁 18 PASS/0 FAIL。
- **证据纪律**：四路深审结论一律主审逐条回码坐实，不采信未回读摘要。后端 agent 报的 `revoke_all_for_user` redis fail-open 经回码确认**已由 b251 修复**（当前为 `.await?`），不重复立项；部署 agent 报的 `docs_enabled=true` 经回码确认是**本地未跟踪的 config.toml**（.gitignore），非仓库缺陷，已还原本地改动、不立项。

## 1. 落地项

### 后端（stepby-axum）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| B1 | `oper_log` 中间件把 `req.uri().path_and_query()` 整段（含 query）写入 `sys_oper_log.oper_url`（P0-M2 引入），token/password/code/secret 等凭据键值落进可导出审计表；`common/redact` 已有凭据脱敏单一事实源、`egress_audit` 明确"查询串不进 oper_url"，同入口两口径。 | 新增 `common::redact::sanitize_oper_url`：只整对删除 `SENSITIVE_QUERY_KEYS` 凭据参数，**保留**非敏感参数原值（维系 P0-M2 审计目的），中间件接入；redact 15 例全绿（含正控/大小写/畸形/幂等）+ 形状锁 `oper_url_from_path_and_query_is_sanitized`（needle 精确到建立动作、变异实证摘掉即红）。 | P1（安全） |

### 前端（stepby-vue）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| F1 | a11y 守卫把 `el-link` 无条件列入 EP_FOCUSABLE 白名单，但 Element Plus 无 href 时渲染成 `<a>` 无 href（源码 `href: disabled \|\| !href ? void 0 : href`），不进 Tab 序列；6 处 `<el-link @click>` 键盘用户无法操作，守卫长期假绿。 | 守卫改条件判定（带 href 才豁免，`isElLinkWithoutHref` 与原生 a 同口径）；6 处生产点（FileUpload/ExcelImportDialog/job/dict/notice/user/webHook）改 `<el-button link>`（天然 button 可聚焦）；加正反例夹具（无 href 必报、带 href 不报）。守卫 7/7、真实树 918 点击标签 0 违规、60 例相关测试全绿。 | P2（a11y） |

### 根仓：门禁

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| G1 | `probe_path_audit` 用固定 600 字符向后窗判 ready handler 是否用 `ready_status_code`，窗尾滑进紧邻同名函数 `ready_status_code` 的定义名 ⇒ 把 ready 里的调用换成 `StatusCode::OK`（恒 200）仍判绿（端到端复现违规数 0）。与 b279 D2 needle 精度同族。 | 改 `rust_fn_body` 花括号配平取函数体（止于函数结束），定位失败 fail-closed（旧 `if ready_fn and ...` 定位失败直接跳过也是假绿）；加 2 反例（真树形状"恒200+下一函数同名"、"花括号不配平"）。selftest 9 例、真树 gate PASS。 | P2（假绿） |
| G2（预先问题） | 全量门禁 `prodsynth` FAIL：`prod_face.py:939` 真实正控 needle 写死 `pub use health::{health, metrics};`，b278 加 `/ready` 后代码变成 `pub use health::{health, metrics, ready};` ⇒ needle 失配假红（导出清单每加一项就要改判据）。 | needle 放宽到花括号内首项 `pub use health::{health, metrics`（容忍后续新增导出，仍锚定"公共导入在生产视野内"）。selftest EXIT=0（真实树正控 7 条）。 | P2（假红，b278 收尾遗漏） |
| G3（预先问题） | 全量门禁 `helmvalues` FAIL：`helm_values_audit.py:115` 用 `std::env::var\("NAME"\)` 提取后端 env 名，b278 把布尔开关收口到 `env_bool("NAME")` 后 `PERMISSION_DENY_BY_DEFAULT`/`SSO_ENABLED`/`SCIM_ENABLED` 被误判"后端不认"。 | 正则扩为 `(?:std::env::var\|env_bool)\("([A-Z0-9_]+)"\)`（两种读取形态都认，仍只认字面量）；selftest 加 env 形态正控夹具。gate+selftest 全绿。 | P2（假红，b278 收尾遗漏） |
| G4（自引入修复） | 全量 libtest FAIL：B1 新增形状锁的 needle 逐字含 `&req\n  .uri()`，`cargo fmt --all` 合并成 `&req.uri()` 后失配 ⇒ 单跑绿、全量红。 | needle 改正则容忍空白（`let\s+oper_url\s*=\s*…sanitize_oper_url\s*\([\s\S]{0,200}?\.path_and_query\s*\(`），仍锚定建立动作、注释打不中。fmt 后单测绿。 | P2（假红，本轮自引入） |

## 2. 同类横向检索（四维度铁律）

- **B1 族**（oper_url 凭据脱敏）：
  - ① 同一判据：`common/redact` 的 `SENSITIVE_QUERY_KEYS` 单一事实源被 sanitize_oper_url / sanitize_telemetry_page_url / redact_query_values 共用，口径各异（前者只删凭据键、后两者全遮蔽）但各有场景、不冲突。无遗漏。
  - ② 同一入口：全仓 oper_url 赋值点逐一核查——中间件（唯一带 query，已修）、ai/audit handler（纯路径常量）、egress_audit（路径+ID 无 query）、sys_backup/sys_oper_log（路径+ID）、auth/sso（纯路径）。无第二处带 query 的入口。
  - ③ 不适用（后端）。
  - ④ 共享工具调用方：`sanitize_oper_url` 新函数仅中间件调用；未改动既有工具语义，无级联。
- **F1 族**（el-link 键盘可达）：
  - ① 同一判据：全仓仅 `a11yClickTarget.guard.test.ts` 有 EP_FOCUSABLE 白名单，已修。其它 a11y 守卫无此集合。
  - ② 同一渲染分支：6 处 `<el-link @click>` 全部改 `<el-button link>`；带 href 的 el-link（FileUpload:42、index.vue:101）保留（天然聚焦）。about 页纯展示 el-link 无 @click 不在守卫采集面。
  - ③ 同一 UI 模式：表格行内"查看/编辑"链接（job/dict/notice/user/webHook）+ 上传删除 + 模板下载，6 处同构已一并修。
  - ④ 共享工具：EP_FOCUSABLE 判据函数仅本守卫使用，无级联。
- **G1 族**（函数体固定窗）：
  - ① 同一判据：全脚本 grep 固定 `pos+N` 窗——dialect_audit.function_scope_end 已用花括号配平、pgscan 已用方言 arm 区间，无同形态固定窗。
  - ② 同一入口：探针判据仅本门禁；health.rs 的 ready 函数体由本锁钉死。
  - ③ 不适用。
  - ④ 共享工具：新增 rust_fn_body 为本脚本私有纯函数，无其它调用方。

## 3. 验证断面（全量触发轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py --only {18 把}` (`_b280_baseline.log`) | PASS 18 / FAIL 0 / UNRUN 0（271s，含 vitest 全量） |
| 后端 redact | `cargo test --lib common::redact` | 15/15（含新 oper_url 脱敏） |
| 后端形状锁 | `cargo test --lib middleware::oper_log::tests::oper_url_from_path_and_query_is_sanitized` | 1/1（含变异实证） |
| 前端 a11y 守卫 | `vitest run a11yClickTarget.guard.test.ts` | 7/7（918 点击标签 0 违规） |
| 前端变化面 | `vitest run {a11y + 6 组件/页面}` | 13 文件 / 60 例全绿 |
| 前端类型/lint | `vue-tsc --noEmit` / `eslint {8 变化文件}` | 0 错误 / 0 警告 |
| 门禁变化面 | `probe_path_audit --selftest` / 本体 / `fmt` gate | 9 例 / PASS / PASS |
| **全量门禁电池（首轮）** | `run-gates.py`（119 把，`_b280_full_gates.log`） | PASS 110 / FAIL 3 / UNRUN 6（1281s）；FAIL=libtest/prodsynth/helmvalues，三项均定位并修复 |
| **全量门禁电池（修复后复跑）** | `run-gates.py`（119 把，`_b280_full_gates2.log`） | **PASS 113 / FAIL 0 / UNRUN 6**（950s；UNRUN 全为环境缺位，设计内） |
| **全量 libtest** | `cargo test -j 4 --workspace --lib`（门禁内） | 首轮 2509 passed / 1 failed（G4 自引入 needle 假红），复跑 **2510 passed / 0 failed / 1 ignored** |
| **全量 vitest** | `vitest run --maxWorkers=4`（门禁内） | **PASS**（161.4s） |
| 悬挂审计 | `python scripts/dangling_audit.py` | 22 枚已登记、无新增 |

> 全量轮说明：① 首次全量门禁 `fmt` FAIL（我改的 Rust 代码格式不规整），`cargo fmt --all` 修复、fmt gate PASS 后重跑；② 第二轮 119 把跑完 FAIL 3：`libtest`（我新增形状锁 needle 被 fmt 改形，G4）、`prodsynth`（b278 加 ready 后 prod_face 正控 needle 陈旧，G2）、`helmvalues`（b278 env_bool 重构后 helm 门禁采集面未跟上，G3），三项均修复且未放宽判据；③ 6 把 UNRUN 为环境缺位（actgate/perfthrottle/backendlog/operlog/endpcov/clickfail，需 :8080 在线服务或浏览器），设计内。

## 4. 排除方向（确无问题、无需修）

- 后端 `revoke_all_for_user` redis 档 fail-open（agent 报）：回码确认已由 b251 修复为 `.await?`，当前代码 fail-closed。不重复立项。
- 生产 Swagger 暴露 / trusted_proxies 空（agent 报）：`docs_enabled=true` 在 `stepby-axum/config/config.toml`，该文件被 `.gitignore` 排除、非 git 跟踪（本地环境文件），Dockerfile COPY 的是部署者自行提供的配置；helm 已注入 DOCS_ENABLED=false 与 trustedProxies=10.244.0.0/16。属运维责任而非仓库缺陷；本地改动已还原。不立项。
- 后端日期溢出（b279 挂账）：极端日期 + 本地→UTC 转换先失败返回 400，触发窄、panic 被 axum 隔离。维持挂账。

## 5. 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、PROTECTED_ROUTES 全量派生、幂等 cancel-after-commit 窗口、status 值域全仓约定、getJSON 形状未校验、日期溢出——本轮无新受害者，不动。
- 变异实证：B1 摘掉 sanitize 形状锁红 / 恢复绿；F1 el-link 无 href 反例红、带 href 正控绿；G1 退化固定 600 窗两反例红 / 配平判据绿。三项均非虚锁。

## 6. 悬挂提交处理

- 起点 22 枚已登记、无新增。vue 提交（`33cf8ab`）的 husky 生成 WIP `ca91c5d`：tree=HEAD tree（`6d5bcd2d`，diff 空）⇒ 内容 100% 落地，双父包装归档 `72503fb`，disposition 登记，`--update-baseline` 自动并集。终点审计 PASS（22 枚全在基线、无新增）。

## 7. 提交

- 待全量验证完成后提交（axum / vue / 根仓 + gitlink + 台账）。
