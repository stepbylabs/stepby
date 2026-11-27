# b360 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面测试轮（b357 全量电池轮之后）。
> 本轮从「内容协商的 HTTP 语义」切面立项——b359 刚把用户可见文案全链本地化，
> 这一环决定"协商本身是否正确、缓存是否会把语言串用"。另记一条**证伪**（索引缺口），
> 保留取证过程以免下轮重复排查。

## 一、立项与取证

| 编号 | 缺陷 | 取证（回码） | 影响 |
| --- | --- | --- | --- |
| B360-1 | `q=0` 被当成"可接受"参与命中 | `middleware/locale.rs:35`（旧）只按 q 降序排、不过滤 0 值；旧用例 `test_negotiate_q_zero_still_matched` 把该行为写成契约 | `Accept-Language: en-US;q=0, zh-CN`（明确"不要英文"）被协商成 en-US，语义相反 |
| B360-2 | q 参数位置/大小写解析错误 | 同上：`rest.split('=').nth(1)` 假定 q 是第一个参数、名字恰为小写 | `en-US;level=1;q=0.5, zh-CN;q=0.9` 里 q 解析失败抬成 1.0 ⇒ 选错语言 |
| B360-3 | 响应缺 `Vary: Accept-Language` | `middleware/locale.rs:101`（旧）只写 `Content-Language`；全仓 `grep -i vary` 为空 | 响应体随语言变化却未声明变体：共享缓存（CDN / 开 proxy_cache 的反代）可能把中文响应复用给英文客户端 |
| B360-4 | `/health` 探针 detail 全中文 | `handler/health_probes.rs` 生产码 12 处 detail 字面量（邮件/AI/WebHook/IP 归属地/上传目录/超时/panic） | `/health` 是**公开端点**且被前端健康页直接渲染：英文部署看到整屏中文诊断 |

### 证伪记档：热点日志表"缺 tenant 复合索引"

初判依据是"迁移里只有 SeaORM builder 式索引"，实测**不成立**：

- 运行库 `PRAGMA index_list` 实测：`sys_oper_log` 有 `idx_sys_oper_log_tid_time(tenant_id, oper_time)`、
  `idx_sys_oper_log_tid(tenant_id)`、`idx_sys_oper_log_s(status)`、`idx_sys_oper_log_bt(business_type)`；
  `sys_logininfor` 有 `idx_sys_logininfor_tid_time`；`sys_job_log` 有 `tid`/`status`/`create_time`；
  `sys_msg_send_log` 有 `tid_time`；`sys_audit_change` 有 `tenant`/`time`；`sys_frontend_error` 有 `tid`；
  `sys_flow_task` 有 `uk_flow_task_tenant_biz` / `idx_flow_task_due` / `idx_flow_task_assignee`。
- 这些索引由 `CREATE INDEX` 原生 SQL 建在迁移与 `initialize` 幂等兜底里（如
  `initialize/flow.rs:211`），扫描器只认 builder 形态才漏判。
- 仓内还有专门判据 `integration_tests/tenant_index_plan.rs` 断言查询计划走 tenant 索引。

结论：**非缺陷**（既有索引已覆盖 tenant+时间/状态谓词），不新增索引迁移（避免无据的写放大）。

## 二、逐项落地（`middleware/locale.rs`）

- **B360-1**：解析阶段 `q <= 0.0` 直接丢弃条目（`locale.rs:35` 起），并写清 RFC 依据；
  反转旧用例为 `test_negotiate_q_zero_is_not_acceptable`（四断言：唯一候选被拒、与 zh 并存、
  低 q 并存、全部 q=0），文档注释说明"旧用例把实现细节写成了契约"及影响面（只影响显式拒绝
  某语言的客户端）。
- **B360-2**：q 解析改为遍历全部 `;` 参数、按参数名（大小写不敏感）取 `q`，越界 `clamp(0,1)`；
  新增 `test_negotiate_q_after_other_params`（3 断言，含大写 `Q`）。
- **B360-3**：中间件在 `Content-Language` 之后 **append** `Vary: Accept-Language`
  （`locale.rs:117`）。用 append 而非 insert 是硬要求：CorsLayer 会写 `Vary: Origin`，
  覆盖会破坏按 Origin 区分的 CORS 缓存语义。新增路由级用例
  `middleware_sets_content_language_and_appends_vary`：内层 handler 预置 `Vary: Origin`，
  断言两份 Vary 都在、`Content-Language` 分别为 en-US / 缺省 zh-CN。
- **B360-4**：`/health` 探针 detail 全部改 `pick` / `pick_owned`（11 处替换，覆盖 5 个探针的
  Up/Down/Skipped 三态文案 + 超时/panic 两条兜底）。**刻意不动** `tracing::*` 日志里的中文
  （本项目日志语言一贯为中文，属运维面；与 b359 对 `internal` 的边界同一条口径），
  也不动 `ServiceError::internal` 的"探针未实现"漂移诊断（500 诊断上下文）。

## 三、同类横向检索（铁律 3，逐维）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | q 值语义 | 全仓仅 `locale::negotiate` 一处解析 `Accept-Language` | 单点已修；无第二实现 |
| 同一判据 | `Vary` 声明 | 全仓 `grep -i vary` 未命中（旧）；本轮只在 locale 中间件单点写入 | 其余响应不随请求头变化，无遗漏 |
| 同一入口 | 内容协商响应头 | `locale_middleware` 是**唯一**写 `Content-Language` 的地方（grep 唯一） | 覆盖全部路由：locale 层挂在 app 全局层（含 public/静态） |
| 同一渲染分支 | 前端请求头 | `utils/request.ts:312` 已注入 `Accept-Language: getLanguage()`（应用语言，非系统语言） | 链路完整；浏览器/服务端协商一致 |
| 共享工具调用方 | `negotiate` 调用方 | 仅 `locale_middleware`；单测 17 例 | 无旁路 |
| 同一渲染分支 | `/health` detail 文案 | 5 个探针的 Up/Down/Skipped 文案 + 超时/panic 兜底（11 处）；日志与 `internal` 诊断按口径保留中文 | 公开响应面已清零，日志面显式保留 |

补充取证：`Accept-Language` 协商对**公开路由**同样生效——locale 层挂在全局 `app.layer`
（`router/mod.rs:455`，最外层仅 security_headers），且有真机用例
`integration_tests::i18n_keys::middleware_rejection_messages_follow_negotiated_locale`
（414/431 拒绝文案随语言变化）作证，登录/健康检查等公开面不落在作用域外。

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 编译 | `cargo check --lib --tests` | 绿 |
| 格式 | `cargo fmt --check` | 绿 |
| 静态 | `cargo clippy --lib --tests -- -D warnings` | 绿（0 warning） |
| locale 单测 | `cargo test --lib middleware::locale` | 17/0（新增 2 例 + 反转 1 例） |
| i18n 集成 | `cargo test --lib i18n` | 25/0（含真机协商用例、键完整性） |
| 安全头 | `cargo test --lib security_headers` | 13/0（Vary 追加不影响既有响应头契约） |
| CORS/SPA | `cargo test --lib cors` | 1/0 |

## 五、终态

- 提交：axum 子仓 + 根仓台账/CHANGELOG。
- 悬挂审计：提交后 `python scripts/dangling_audit.py` 复核（axum 无 lint-staged 钩子，
  本轮不动 vue ⇒ 预期无新增不可达提交）。
