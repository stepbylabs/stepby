# b362 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面测试轮。
> 本轮从「静默且不可撤回的副作用」切面立项：短信/邮件一旦发出无法召回，
> 因此"发之前没有一个信号"本身就是缺陷（b71 吞错治理同族）。另附两条探针的**证伪/残余风险**记录。

## 一、立项与取证

| 编号 | 缺陷 | 取证（回码） | 影响 |
| --- | --- | --- | --- |
| B362-1 | 消息模板缺参时渲染为空串，**零信号**且状态记成功 | `service/sys_msg_service.rs:126`（旧，现行号已变）`params.get(key).unwrap_or("")`，`send`（旧 1751）与 `render_template_by_code`（旧 546）两处直接调用 | 模板写 `{{username}}` 而调用方传 `userName` 时，用户收到"验证码："、邮件正文缺段；`sys_msg_send_log` 记 `status='0'` 成功，日志/监控无任何异常 |

**为什么这是缺陷而不是"设计如此"**：缺参渲染成空串本身是既定语义（可选变量要允许省略，
旧用例 `test_render_template_missing_var_blank` 已钉住），但"渲染出空洞"这件事**必须留痕**——
短信/邮件不可撤回，管理端事后无法从留痕里区分"模板就是这样"与"参数名写错了"。

## 二、逐项落地

- **渲染层**：新增 `render_template_with_missing(template, params) -> (String, Vec<String>)`
  （`sys_msg_service.rs:144`）。语义与旧实现逐字一致（缺参仍替换为空串），额外返回
  "模板里出现、params 未提供"的键名，**去重且按首次出现顺序**；`{{}}`（空键）不算缺参。
- **留痕点**（两条渲染入口全覆盖，不留第三处）：
  - `send`（发送路径，`sys_msg_service.rs` 的 `send_resolved` 段）；
  - `render_template_by_code`（订阅推送/告警/公告等"按 code 渲染"路径）。
  两处都走同一个 `warn_if_template_params_missing`（单点，`sys_msg_service.rs:180`），WARN 带 `template_code`、
  `scene`（发送/渲染）、`subject_missing`、`content_missing`。
- **旧函数降级**：`render_template` 收为 `#[cfg(test)]` 包装（生产只走可归因版本），
  避免死代码警告，同时让既有渲染语义用例保持最简表达。

## 三、形状锁同步（改共享形态的必做项）

`delivery_tail_has_exactly_one_implementation` 有两处依赖渲染调用的**字面形态**：

1. 投递段必须留在唯一实现里 —— needle `"render_template(&template.template_subject"`
   在函数改名后不再命中 ⇒ 改为 `"render_template_with_missing(&template.template_subject"`；
2. "先渲染再委托"的反例判据 —— `body.find("render_template(")` 带括号会漏掉新函数名
   ⇒ 改为前缀 `"render_template"`（两种名字都命中），并在注释里写明为什么不能用带括号形态。

**若不同步，这两支否定面会退化成恒真**（锁还在跑、但不再承重）——这正是 AGENTS
"改共享形态时先 grep 形状锁"的现场。

## 四、探针与残余风险（避免下轮重复立项）

- **`PageDomain::limit()` 对 `page_size = 0` 返回 0 行**（既有测试
  `page_domain_limit_clamps_to_max` 显式断言），与 `page_args_capped` 的 `clamp(1, …)` 不同。
  判定**不改**：前端深链经 `toPositiveInt` 不注入 0、`useCrudTable` 兜底 10，0 只能由构造请求
  到达，"要 0 行就给 0 行"是合法语义；两个入口服务不同调用形态（显式 size vs 分页域）。
- **归档下载（≤512 MB）为整体读入内存**：`StorageBackend` 无 `stat`/流式接口，读前无法预检
  对象体积；现防线是写入侧 `ARCHIVE_MAX_BYTES` + 平台专属 + `ArchiveDownload` 并发闸。
  只有"对象被外部替换成更大文件"才会突破，属控制边界之外，记为残余风险（改 trait 需
  三后端 + 测试件同步，非本轮范围）。

## 五、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 编译 | `cargo check --lib --tests` | 绿 |
| 格式 | `cargo fmt --check` | 绿 |
| 静态 | `cargo clippy --lib --tests -- -D warnings` | 绿（0 warning） |
| 消息服务单测 | `cargo test --lib sys_msg_service` | 25/0（含新增缺参用例 + 形状锁） |
| 消息集成 | `cargo test --lib sys_msg` | 41/0（渠道/模板/发送/重试/留痕全链） |
| 文档注释 | `run-gates --only docgate` | **首跑 FAIL** → 修复后 PASS（见下） |

**docgate 首跑红（本批真收获）**：新函数文档写了 `[`render_template`]` 的 intra-doc 链接，而它指向的
旧包装是 `#[cfg(test)]`——非测试构建的 rustdoc 看不到该条目，`-D warnings` 下破链即 101。
单测/集成全绿也发现不了（只影响 rustdoc），与 b357 同一教训。修复：去掉链接改纯反引号，
并在注释里写明"为什么这里不能写链接"。

新增用例 `render_template_reports_missing_keys_without_duplicates`：缺参去重保序、
全命中不报、空键不报、未闭合括号既不改渲染也不误报。

## 六、终态

- 提交：axum 子仓 + 根仓台账/CHANGELOG。
- 悬挂审计：提交后 `python scripts/dangling_audit.py` 复核。
