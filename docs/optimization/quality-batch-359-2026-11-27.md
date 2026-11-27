# b359 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面测试轮（b357 已做全量电池轮）。
> 本轮立项来自「用户可见文案的 i18n 单源」维度（共 78 条文案：4xx 字面量 40 + 原因前缀 16 + SSRF 原因 18 + 成功提示 4）：先用 grep 取样，再用一把新形状锁把采集面
> 推到全仓生产码（435 文件 / 11 万行），后者当场又抓出 11 处取样漏网形态——判据比人眼更可靠。

## 一、立项与取证

| 编号 | 缺陷 | 取证（回码） | 影响 |
| --- | --- | --- | --- |
| B359-1 | 4xx 用户可见错误正文写裸中文，绕开 i18n | 录制命令/录制采集两模块 26 处（`recording_command_service.rs`、`middleware/op_recording.rs`、两 handler）；形状锁扩面后再抓 11 处（`sys_job_service.rs:55/64/73`、`sys_user_service.rs:1243`、`sys_flow_service.rs:485`、`upload_config_service.rs:433`、`upload_config_handler.rs:77`、`ai/config_service.rs:358/405`、`ai/handler.rs:118`、`op_recording_handler.rs:201`） | `ServiceError::bad_request/…` 的 message **原样进响应体**，前端拦截器直接当 toast 展示 ⇒ 英文界面弹中文 |
| B359-2 | 4xx 原因前缀用 `&format!("中文: {e}")`，内层原因也全是中文 | `ai/config_service.rs` 6 处、`service/upload_config_service.rs` 6 处、`ai/handler.rs:537`、`common/upload_chunk.rs:79/117` | 同上；且内层 `e` 来自 `common/ssrf.rs` 的中文 `Err(String)`，只改前缀会得到"英文前缀 + 中文原因"的混排 |
| B359-3 | 成功路径提示同样是裸中文 | `ai/config_service.rs`（"连通正常（模型 …）"×2）、`health_probes.rs:428`（上传目录可写）、`sys_alert_service.rs:1060`（告警评估汇总） | 英文界面下"测试连通"成功、健康页、任务结果都显示中文 |

## 二、逐项落地

### B359-1 4xx 文案：全部改 `pick(zh, en)`

沿用同模块已有的双语形态（`service/op_recording.rs` 早已用 `pick`，`tr!` 需要新增
双语言键，而这两族文案是模块内自描述、无跨端复用，`pick` 与既有代码一致）。

覆盖点（全部为**参数位置直接字面量**，形状锁可机检）：

- `middleware/op_recording.rs`：7 处（录制 ID 非法 / 未认证 / 令牌主体非法 / 缺采集权限 /
  录制不存在 / 跨租户 / 已归档）
- `service/recording_command_service.rs`：15 处（JSON 非法 / 不存在 / 已停用 / 名称与图标与
  作用域与步数与超时与变量边界 / placement 枚举 / recordingId）
- `handler/op_recording_handler.rs`：3 处；`handler/recording_command_handler.rs`：2 处
- `service/sso_service.rs`：2 处（`sector_identifier_uri` 长度与 https 要求）
- 形状锁扩面后补：`sys_job_service.rs` 3 处、`sys_user_service.rs` 1 处、
  `sys_flow_service.rs` 1 处、`upload_config_service.rs` 1 处、`upload_config_handler.rs` 1 处、
  `ai/config_service.rs` 2 处、`ai/handler.rs` 1 处、`op_recording_handler.rs` 1 处

### B359-2 原因前缀与 SSRF 原因：`pick_owned` + 全链本地化

新增 `common/i18n.rs:118` `pick_owned(zh: String, en: String) -> String`——`pick` 收 `&'a str`，
而 `&format!(…)` 是临时值，借不到生命周期；调用形态固定为
`pick_owned(format!("…{e}"), format!("…{e}"))`。

- 16 处 `bad_request(&format!("中文前缀: {e}"))` 改 `&pick_owned(...)`（ai 配置 6、上传配置 5、
  AI 回放 1、分片 2、连通失败 2）。
- `common/ssrf.rs` 的 **18 条 `Err(String)`** 全部改 `pick_owned`（`validate_url`
  `common/ssrf.rs:145`、`validate_gateway_url_static`、`guard_gateway_url:281`、
  `validate_host_resolution:360`）——否则英文前缀后面仍跟着"禁止访问内网/保留地址"。

### B359-3 成功路径提示

4 处 `Ok(format!("…中文…"))` 改 `pick_owned`；`health_probes` 里 `<配置目录>` 占位与
"，目录将在首次上传时创建"后缀各自补英文版本（`note` / `note_en` 两个变量，避免
"英文句式里嵌中文从句"）。

### B359-4 新形状锁：`handler/user_facing_error_i18n_guard.rs`

- 采集面：`prod_scan` 生产码视图（`#[cfg(test)]` 之前、注释置空、排除自身）——本轮实测
  **435 文件 / 111424 行**，带 `require_volume` 体量下限（空采集面直接 panic，不是通过）。
- 判据：`bad_request|not_found|forbidden|conflict|unauthorized` 的参数位置（允许跨行空白）
  是 `"…"` 字面量或 `&format!("…")` 且含 CJK ⇒ 违规。
- **不误伤合规写法**：参数是 `pick(` / `&pick_owned(` / `&crate::tr!(` 时形态不同；
  `internal("中文")` 显式排除（500 的诊断上下文，配套 `with_source`，b351/b352 的方向），
  理由写在文件头，避免下一个人当成漏网。
- 活性：`detector_flags_bare_literal_but_not_bilingual_helpers` 用两段手写样本双向验证
  （裸字面量 + `&format!` 必须抓到；`pick`/`pick_owned`/`tr!`/`internal`/纯英文必须不误报）。

## 三、同类横向检索（铁律 3，逐维）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | 4xx 构造器 + 中文字面量 | 40 处（人工取样 29 + 锁扩面 11） | 全部已改双语；锁常驻防回潮 |
| 同一判据 | `4xx(&format!("中文…"))` | 16 处 | 全部 `pick_owned`；内层原因（SSRF/分片/上传）同步本地化 |
| 同一判据 | 成功路径 `Ok(format!("中文…"))` | 4 处 | 已改；无第五处（`grep -P 'Ok\(format!\(".*CJK'` 复扫为空） |
| 同一入口 | 错误正文出口 | `ServiceError::bad_request/not_found/forbidden/conflict/unauthorized`（唯一出口，四层：handler/middleware/service/common） | 采集面覆盖全 `src`，无旁路（`AppError` 与 `ServiceError` 同锁） |
| 同一渲染分支 | 前端 toast 直出 `err.msg` | 前端无硬编码中文（既有 `i18n-keys` / 模板扫描守卫）；本轮文案质量即前端渲染质量 | 后端为唯一来源，已收口 |
| 共享工具调用方 | `pick_owned` / `ssrf::*` | `ssrf` 的 3 个调用方（http-debug / 渠道测试 / 上传配置）全部经同一函数取文案 | 自动继承本地化 |

复扫取证（形状锁之外的人工抽查）：

- `grep -rP '(bad_request|not_found|forbidden|conflict|unauthorized)\(\s*"[^"]*[\x{4e00}-\x{9fa5}]'` → 0（生产码）
- `grep -rP 'Ok\(format!\("\s*[^"]*[\x{4e00}-\x{9fa5}]'` → 0（生产码）

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 编译 | `cargo check --lib --tests` | 绿 |
| 格式 | `cargo fmt --check` | 绿 |
| 静态 | `cargo clippy --lib --tests -- -D warnings` | 绿（0 warning） |
| 新形状锁 | `cargo test --lib user_facing_error_i18n_guard` | 2/0（含活性双向用例） |
| SSRF | `cargo test --lib ssrf` | 22/0（含 3 个集成：ai_config / http_debug / replay 路径） |
| 上传链 | `cargo test --lib upload` | 86/0（分片全链 + 存储档位切换） |
| AI | `cargo test --lib ai::` | 34/0 |
| 任务/调度 | `cargo test --lib sys_job` / `scheduler` | 20/0 / 43/0 |
| 录制 | `cargo test --lib recording` | 60/0 |
| SSO | `cargo test --lib sso` | 83/0 |
| 流程 | `cargo test --lib flow` | 121/0 |
| 用户 | `cargo test --lib sys_user` | 70/0 |
| 健康/告警 | `cargo test --lib health` / `alert` | 18/0 / 21/0 |

说明：本批只改**文案与其取数方式**，无控制流/契约变化；集成用例仍全绿（含
`test_ai_config_ssrf_rejects_private_base_url` 与 `test_http_debug_rejects_ssrf_targets`
两条依赖 SSRF 文案路径的断言）。

## 五、变异实证与终态

> 本节原名「五、终态」：b359 补入变异实证后改名。本条即对这次标题变更的交代——
> docdelta 的 R1 只认"删掉的编号标题必须被点名"，改名在同一提交里不会自动豁免，
> 所以把旧名写在这里（下一次有人核对历史差异时能对上）。

- **变异实证**：把 `middleware/op_recording.rs:117` 的 `pick("未认证的录制请求", …)` 临时改回裸字面量
  ⇒ 锁精确判红并点名该行（`435 文件 / 111459 行` 采集面自证）；**逐字反向替换**还原后复绿
  （不用 `git checkout`——工作区有未提交改动时它连带撤掉全部修复）。
- 提交：axum `4138b8a`、根仓台账 `f8c216b`（+ 本文件终态补充提交）。
- 悬挂审计：提交后 `python scripts/dangling_audit.py` → 无新增不可达提交（axum 无 lint-staged
  钩子、本轮未动 vue ⇒ 无新备份 WIP）。
