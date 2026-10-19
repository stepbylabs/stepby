# 专题方案 · AI Copilot / NL2SQL · 最终核查优化增强方案（最终版，vFinal）

> 状态：**对 v1→v4 四版方案的最终核查与优先级定稿**。
> 本版任务与前三轮不同：**不再做方案空间探索**（v3 已宣告收敛、v4 已确认零方向性推翻），
> 而是回答两个交付问题：① **v4 是否仍有遗漏或需增强**？② **把全部整改项排序成一份可直接开工的执行清单**。
>
> **vFinal 一句话结论**：
> ① **v4 仍有 9 处遗漏**（D1–D9），其中三处是**前四版共同盲区**：
> **双 schema 路径**（`migration` + `initialize` 运行时 DDL/补列/种子）、**PAT × AI 边界**（宽 scope PAT 可覆盖 AI 权限键）、
> **跨专题一致性**（同一仓库存在 `topic-workflow-approval-*` 专题族，其 3-7 已单向引用本专题 v3-X1，本专题却从未反向核验）；
> 另修正 v2/v3 的 **2 处事实**（`sys_oper_log` 清理策略**已存在**；备份是**整库 dump**）。
> ② 全部整改项已按 **6 个批次（批次 0–5）+ 前置依赖 + 验收标准** 排序定稿（§3），**当前可立即开工的仅批次 0（6 项，全部与 AI 无关）**。
>
> 全部结论 source-grounded，附 `文件:行号`。核查日期：2026-09-23
>
> **【增补轮 r2（2026-09-23 晚）】福哥质询"是否还有**从未亲自读过的落地点**"——盘点后确认存在，遂对 13 个被引用却未亲读的落地点逐一补读
> （`base.rs` / `extract.rs` / `auth.rs` / `i18n.rs` / `security_headers.rs` / `scheduler` 清理实现 / PAT scope 校验 / `OperLogRecord` / 前端 `request.ts` 等），
> 产出 **E1–E10 十项核查结果**（见文末 §9 增补轮）：
> **① 0-1 的落点被修正**——`extract.rs` 只有 `ValidatedJson`、**没有 `ValidatedQuery`**（GET 查询参数无任何校验执行器，
> "给 DTO 加 garde"根本不会跑）→ 更优方案：**新建 `ValidatedQuery` 提取器**（对齐 P1-24 范式）；
> **② architecture-reservation.md §1.3 "base.rs 具备集中注入点" 经亲读证伪**（薄封装、无钩子）→ 已修正该文档；
> **③ D4 风险实锤**——PAT scope 创建是**格式校验且允许 `*` 段**（`is_valid_perm_key`，`:295-308`），用户可**自助**创建 `system:*` PAT；
> **④ 后端 i18n 是 YAML（`locales/{zh-CN,en-US}.yml`）而非 fluent .ftl**（v1 机制错误沿袭五版）；
> **⑤ X12 修正**——`alarm_status` 只是查询端点，**无主动推送**；
> **⑥ 新增 Operator 扩展待办**（`is_pat()` 访问器）等。**优先级表以 §9-r2 修订表为准（批次结构与 P0/P1 定级不变）。**
>
> **【增补轮 r3（2026-09-23 深夜）】福哥质询"是否考虑过**多租户和 SSO** 的问题、**兼容性与配合**遗漏、还有**从未亲读的落地点**"——
> 补读 9 个落地点（SSO 迁移/Service/Entity 的 `tenant_id`、`jwt/claims.rs`、`idempotency.rs` 主体、`error.rs`、`i18n::validate`、
> `initialize` 的 `sys_menu` 补种、前端 PAT 表单、`sys_config` 缓存主体、`load-test/`），产出 **F1–F10**（见文末 §10）：
> **① 多租户现状精确化**——`sys_oauth_client.tenant_id` 为**纯预留死列**（默认 0/写死/不参与过滤），
> AI 新表照抄该范式（BIGINT 统一 + JSON/TEXT 列清单）；**新增硬约束：租户上下文只从鉴权上下文取、绝不进 AI 意图 JSON**（防提示注入跨租户）；
> **② 权限键同步从"三处"修正为"四处"**——`initialize/mod.rs:844-881` **确有 `sys_menu` 补种**（检查-后-插入，含 `i18n_key` 列）；
> **③ PAT 越权 scope 端到端实锤**——前端选项虽来自用户权限集，但**后端 create 无 scope⊆用户权限校验**（`sys_pat_service.rs:140-160`）→
> 登记**待拍板**收紧（G1）；**④ 幂等中间件实为 fail-closed**（头部注释"fail-open"过时）→ 3-6 降为 P2/UX；
> **⑤ SSO 建号用户无角色 → AI 可见数据≈仅本人**（预期管理，F5）。**优先级表以 §10-r3 修订表为准。**
>
> **【增补轮 r4（2026-09-24）】福哥质询"深入核查**每个未来需要执行的实体表**、是否同步修复了产生影响的地方"——
> 亲读范式基准（`sys_pat`/`sys_rate_limit`/`sys_oper_log` 实体、`sys_pat`/`flow_module` 迁移、scheduler 的 flow job）后，
> 产出 **H1–H8 逐表定稿**（见文末 §11）：`sys_query_policy`/`sys_ai_audit` 字段级设计（含 **TABLE_REGISTRY deny-by-default**——
> 策略列名必须映射 SeaORM Column 枚举，防策略表自身成为注入源）、`sys_oper_log` **零 DDL**（1-3 范围缩小）、
> 菜单 **3700 段** + `i18n_key` 必填、Redis 键清单、三方言 DDL checklist。
> **⚠️ 重大背景变化（并行会话已落地代码）**：多租户 **Phase 2 已启动**（`m20260924_000005_user_tenant_id.rs` 给 `sys_user` 加列，
> **`Claims.tid` 已存在**、`Operator::is_pat()/tenant_id()` 访问器已就位——**2-6 已被完成**，r3-F2 结论过期已修正）；
> **workflow 已落地**（`sys_flow_log`"永不参与 cleanup"注释实体化、`flow_timeout_scan` 按 D6 范式落地）；
> 迁移注释"Repository 过滤层仍属 Phase 2 后续"→ **`policy::apply` 执行器升格为 AI ∩ 多租户的共享过滤层（两专题合流点，§11.2）**。
> **优先级表以 §11-r4 修订表为准；待拍板累计 10 项。**

---

## 0. 本版核查方式与现场纪律

| 项 | 说明 |
|---|---|
| 核查对象 | v4 全文断言 + v1–v3 中尚未被独立核验的结论 |
| 核查手段 | 全部回到源码实时 `Read/Grep`，**不引用任何前版文档里的行号** |
| **并行冲突复核（先做）** | `git status` 显示：`docs/optimization/topic-workflow-approval-2026-09-22.md` **正被并行修改**；`stepby-axum` 子模块亦有改动（另有会话在跑质量门禁，见未跟踪的 `_clippy_fix_tail*.txt`/`_fixgate.exit`）。→ **按"冲突文件先跳过"纪律：本版全程只写 `topic-ai-nl2sql-*` 系列文件，不触碰 workflow 专题文档，不运行重量构建/测试**（避免打断并行门禁）。 |
| 交付物 | 本文件（最终版）+ 前版顶部后继提示更新 |

---

# 第一部分 · v4 的遗漏核查：D1–D9

## D1【P0·前四版共同盲区】本项目有**双 schema 路径** —— 新表/新列必须 **`migration` + `initialize` 双写**

v1 至 v4 反复提"新增迁移 `migration/src/m*_*.rs`"，**从未提及 `initialize`**。

**实测 `src/initialize/mod.rs` 是第二条运行时 schema 路径**：
- **运行时建表**：`:443` `db.execute(Statement::from_string(backend, create_sql))`（示例为 `CREATE TABLE sys_pat (...)`，`:435-442`）；
- **运行时建索引**：`:454` `"CREATE UNIQUE INDEX IF NOT EXISTS uk_sys_pat_token_hash ON sys_pat(token_hash)"` + `"CREATE INDEX IF NOT EXISTS idx_sys_pat_user_id ..."`，
  且注释写明"**并发/已存在时忽略失败（表与索引已由 migration 建好属正常情况）**"——**双路径互认**；
- **运行时补列**：SSO v4 加固即用此范式——`:543` "SSO 表尚未创建，跳过 v4 列检查（**由 migration 负责建表**）"，
  随后 `ALTER TABLE sys_oauth_client ADD COLUMN update_by ...`（`:547-551`）、`ADD COLUMN del_flag ...`（`:553-558`）；
- **辅助探测函数**：`async fn sso_has_column(...)`（`:490`）——列存在性探测，与 `if_not_exists` 配套；
- **运行时种子**：`:540-613` 及之后大段 `INSERT`/`UPDATE` 种子。

**对 AI 特性的后果（具体）**：
| 新增对象 | 必需动作 |
|---|---|
| `sys_query_policy`（W2 定的策略载体） | `migration` 建表/种子 **+** `initialize` 建表 `IF NOT EXISTS`（否则 SQLite 开发态/既有库缺表） |
| `sys_ai_query_log`（若采纳独立审计表） | 同上 + **纳入/排除清理任务**（见 D3） |
| 审计表新增列（地基 5 的 `extra`） | `migration` **+** `initialize` 的 `ALTER TABLE ... ADD COLUMN`（照抄 `sso_has_column` 范式），否则**老库升级后缺列** |
| 权限键种子 | `migration` 的 `sys_menu` 种子（v2-S1 已提）+ `initialize` 若有菜单种子则同样需要 |

**vFinal 定案**：把"**双写**"写成新表/新列的**强制交付清单项**（§3 批次 1 的 1-1/1-3 已挂依赖）。

## D2【P1·前四版遗漏】`AppState` 接线 —— 新 Service 必须进 `state.rs` 构造块与 `Self` 字段

**实测 `src/state.rs`**：服务在构造块集中实例化并 clone 注入（`:190-217`：`SysUserService/SysRoleService/SysMenuService`、
`config_service`、`AuthService`、`Observability`），随后逐个落入 `Self { ... }`（`:220+`，如 `user_service`、`user_pref_service`、`pat_service`）。

→ 新增 `AiQueryService`（v1 §五-2 提出）必须 **① `state.rs` 构造 ② `Self` 字段 ③ handler 取用**，
前四版只提了 handler/router，**漏了 AppState**。
（同类遗漏：`sys_query_policy` 的 Service 若带缓存，也需 `redis.clone()` 注入，对齐 `config_service` 的既有写法。）

## D3【P0·前四版共同盲区】审计**保留期**口径：清理任务**已存在**，会**定期删除**审计

v2-S6 写"`sys_oper_log` 膨胀 → 需归档/清理策略（`sys_job` 定时？）"——**写成待建，实为已有**：

- `config/settings.rs:82-90`：`sys_log.retention_days`（默认 90，环境变量 `LOG_RETENTION_DAYS`），注释："**供每日归档任务 `cleanup_expired_logs` 读取（cron: "0 0 3 * * *"）**"；
- `config/settings.rs:104,109`：`retention_days: default_sys_log_retention_days()`；
- `scheduler/mod.rs:160` `register_builtin_scheduled_jobs` 注册内置任务；`cleanup_expired_logs` cron `"0 0 3 * * *"`；
- 各 monitor 控制器另有手动 `clean` 端点（`docs.rs:128,134,139,150`：joblog/logininfor/operlog/frontendError）。

**这不是"要补的功能"，而是一个必须做的决策**：AI 审计若写 `sys_oper_log`，**默认 90 天后被自动删除**。
而 AI 审计中**出境合规举证、越权追溯**类记录通常需要**更长留存**。

**vFinal 定案（分级，并与 workflow 专题统一口径）**：
| 审计类别 | 载体 | 保留期 | 理由 |
|---|---|---|---|
| 常规 AI 查询（成功、有权限） | `sys_oper_log` | 随 `sys_log.retention_days`（默认 90 天） | 运维排查够用，享受既有治理 |
| **拒绝 / 越权尝试 / 触发限流或预算 / 出境计数事件 / break-glass 申领** | **独立表**（建议 `sys_ai_audit`） | **不纳入 `sys_log.retention_days`**，独立可配（默认 ≥ 365 天） | 合规举证与追责证据 |
| 口径对齐依据 | **同仓 `topic-workflow-approval-final-2026-09-23.md` 已对同类问题定案**：其 2-8 项"**显式写明 `sys_flow_log` 不纳入 `sys_log.retention_days` 清理**"，并在 v3 §4-18 要求"**必须在代码里写明这条边界**，否则后人会'顺便'把审批表也加进清理任务" | | **本专题必须采用同一模式**，避免同仓两套相反设计 |

## D4【P0·前四版共同盲区】**PAT × AI 边界** —— 宽 scope PAT **可覆盖** AI 权限键

前四版把 AI 查询一律当"人在 UI 前"设计（人在回路、UI 标识、单独同意），**从未考虑 PAT（个人访问令牌）通道**。

**实测两段代码**：
1. `permission.rs:150-175`：PAT 请求**不享受超管短路**（`is_pat` 判断，`:154`），有效权限 = **令牌 scope ∩ 用户权限**（`:169-174`）；
2. `sys_pat_service.rs:313-326` `scope_allows`：按 `:` 分段逐段比对，`*` 匹配任一段，且**缺省段按 `*` 处理**
   （注释原文："**缺省段按 '*' 处理，便于 `"*:*:*"` / `"system:*"` 覆盖三段**"）。

→ 推论：一个 scope 为 `system:*`（或 `*:*:*`）的 PAT **可以覆盖 `system:ai:query`**。
**后果**：AI 数据查询可被**脚本化、无 UI、无人在回路、无"AI 生成"标识**地高频调用——
W8 的 UI 显式标识、H 的人确认、X13 的会话留存策略**全部被旁路**；且若按用户授予配额，脚本可批量拉取。

**vFinal 定案（与 workflow 专题 2-11′ 同一设计模式）**：
1. **只读 AI 查询允许 PAT**（它本质是数据读，与既有 `list` 接口同级，不必像审批那样要求"本人会话"）；
2. **但必须补偿三件事**：① 审计标注 `via_pat`（对齐 `permission.rs` 既有的 `is_pat` 日志字段用法）；
   ② 计入 **per-user 配额**（W10/X6，PAT 归属于 user）；③ **响应体带结构化标识字段**（见 D5）；
3. 与 workflow 2-11′（审批**写动作**要求 `claims.pat_scopes.is_none()`）**区分**：写动作用"禁"，只读数据用"允许+补偿"——
   两专题口径需在文档中互相引用以防漂移。

## D5【P1】**W8 只覆盖了 UI/复制/导出，漏了 API 响应字段** —— 标识必须结构化

v4 §2-W8 的三件动作全在**前端与文件**层面（UI 角标 / 复制文本 / 导出文件元数据）。
但 AI 能力的**主要消费者可能不是 UI**（见 D4 的 PAT、以及任何集成方）：
- 若响应体没有机器可读的标识，**集成方无从知晓内容由 AI 生成**，也无法在二次展示时履行标识义务；
- `《人工智能生成合成内容标识办法》第十条**禁止"恶意删除、篡改、伪造、隐匿"标识** ——
  若下游二次分发时无标识可携带，责任落在谁身上是模糊的。

**vFinal 定案**：AI 响应体增加**结构化字段**（如 `aiGenerated: true` + `model` + `generatedAt`），
使标识**随数据流动**（对齐 ts-rs 类型导出，见 §2 V4-E7）；UI 角标与复制文本均**从该字段渲染**（单一数据源，避免前端硬编码漂移）。

## D6【P2】未来 AI 定时任务的**正确范式**（若做"AI 用量日报"等）

`report_sub_due`（`scheduler/mod.rs:452`）是**硬编码 cron** `"0 */1 * * * *"`（每分钟扫描、按订阅自身 cron 到期推送）；
而 `mmdb_auto_update`（`:455-489`）是更优范式：**cron 来自 `config`，为空则整任务不注册**
（`:469` 日志"未注册：`config.ip_location.auto_update_cron` 为空（禁用自动更新）"）+ **Redis 分布式锁**（`:459` 注释）。

**vFinal 定案**：AI 相关定时任务（如有）**照抄 `mmdb_auto_update`**（config-driven cron + 空=禁用 + Redis 锁），
**不照抄 `report_sub_due` 的硬编码 cron**（运维不可配）。

## D7【P2】URI/query 长度**无显式上限** —— `DefaultBodyLimit` 只管 body

**实测**：`router/mod.rs:278` `.layer(DefaultBodyLimit::max(DEFAULT_BODY_LIMIT_BYTES))`（`:37` 注释"对齐全局 DefaultBodyLimit 10MB"）——
**只限制请求体**；全仓 `grep max_header|http1_max` **无命中**。

→ W9 的 LIKE 病态模式经 **query string** 传入（`?phonenumber=...`），**不受 body limit 约束**，仅受底层 HTTP 解析缓冲上限约束。
**vFinal 定案**：① W9 的"长度上限"是**应用层唯一可靠闸门**（正因如此必须做）；
② 附加加固：对受保护路由设置**URI 长度上限**（超限 414），作为纵深防御。

## D8【P2】通知渠道：**禁配 `sms`**（该渠道是模拟发送，会记"成功"）

**实测** `sys_msg_service.rs:679-684`：
```rust
"sms" => {
    tracing::warn!("消息渠道 sms 暂无短信网关接入，模拟发送成功: to={}", to_addr);
    Ok(())
}
```
→ sms 渠道**不真发短信但返回 Ok**（下游记为成功）。若 AI 相关通知（如"预算已用尽""出境计数告警"）走 sms，
会得到**假成功**（与"禁止占位/假功能"纪律正面冲突，属既有状态）。
**vFinal 定案**：AI 相关通知**只配 `site`/`email`**；若确需 sms，须先真实接入网关（另立专项）。
（另：`site` 渠道 `to_addr` 必须为**字符串化的 `user_id`**，见 workflow 3-9；AI 通知复用 `sys_msg_service` 时同样遵守。）

## D9【P1·方法论】**跨专题一致性核验**：前四版全程缺失

**实测同目录存在并行专题族**：`topic-workflow-approval-{,-v2,-v3,-v4,-final}-2026-09-23.md`、`topic-sso-multitenant-{,-v2,-v3,-v4-final}-2026-09-23.md`。

它们的关切与本专题**高度重叠**：
| 重叠域 | workflow 专题已有结论 | 本专题对应项 | 是否冲突 |
|---|---|---|---|
| 无人值守外发 | **3-7**"无人值守外发只发'标题+链接'（**与 NL2SQL v3-X1 统一口径**）" | v3-X1 | **已单向对齐**（workflow → NL2SQL），需**互为口径** |
| 审计保留期 | **2-8** `sys_flow_log` 不纳入 `sys_log.retention_days` | D3（本版新增） | 本版按同一模式定案，**一致** |
| PAT 边界 | **2-11′** 写动作要求 `pat_scopes.is_none()` | D4（本版新增） | 模式一致（写=禁、读=允许+补偿） |
| 定时任务注册范式 | **3-1 / 3-3**（照抄 `mmdb_auto_update`、clone 链） | D6（本版新增） | **一致** |
| 审计模块分支 | **2-7** `oper_log.rs` 加分支须与 `i18n.rs` 的 `MODULE_TITLES` **同提交** | 地基 5（AI 审计扩展） | **本版需补同一同步点**（见 §3 批次 1-3） |
| 消息渠道 | **3-7** 禁 `sms`、`site` 非收件箱 | D8（本版新增） | **一致** |

**vFinal 定案**：
1. **登记"跨专题口径表"**（上表），作为后续任何一专题改动的**回归检查清单**；
2. 本专题的对外结论（X1 / 审计保留 / PAT 边界 / 定时任务范式）**标注与 workflow 专题的对应编号**，
   使任一侧被修改时另一侧能被检索到；
3. **不修改 workflow 专题文档**（该文件正被并行编辑，按冲突纪律跳过）——以本文件作为本侧的权威口径。

---

# 第二部分 · 对 v4 的复核结论（无误部分 + 2 处事实修正）

## 2.1 v4 结论经复核成立（不再改动）

| v4 结论 | 复核方式 | 结果 |
|---|---|---|
| E1 TS 类型走 **ts-rs** | 实测 `.cargo/config.toml` 存在且含 `[env] TS_RS_EXPORT_DIR = "../stepby-vue/src/types/api/generated"` | ✅ 成立，**并获增量**：该文件还有 `[alias] ts = "run --bin export_ts"` → **规范命令是 `cargo ts`**（比 v4 写的 `cargo run --bin export_ts` 更准确）；`Cargo.toml` 无 `[[bin]]` 段（`src/bin/*.rs` 自动发现）；`TS_RS_LARGE_INT = "number"` |
| E2 排序两层防线 + `PageCursor` | 实测 `common/page.rs:64-79,92-96,122-137` | ✅ 成立 |
| E4 `trusted_proxies` 部署陷阱 | 实测 `rate_limit.rs:164-171` + `config.toml.example:28` | ✅ 成立 |
| E5 配置分层 | 实测 `settings.rs:695-723` 一次性加载；运行时范式在 `sys_config` | ✅ 成立 |
| E6 审计告警已存在 | 实测 `sys_oper_log_handler.rs:460-505` | ✅ 成立 |
| W9 LIKE 参数无约束 | 实测 `UserQueryDto`（`sys_user_service.rs:344-354`）无 garde、无长度约束；`DefaultBodyLimit` 仅限 body（D7） | ✅ 成立（**其 DoS 加固需加 URI 上限，见 D7**） |
| W8 法规引用 | 联网核验（2025-09-01 施行） | ✅ 成立（**但漏 API 侧标识，见 D5**） |

## 2.2 复核中发现的 **2 处 v2/v3 事实错误**（v4 未捕获）

**V4-E7【P1】`sys_oper_log` 清理策略"已存在"，v2-S6 的"需新建"表述不成立** → 见 §1-D3（`sys_log.retention_days` + `cleanup_expired_logs`）。
正确表述应为：**"清理已有，AI 审计需决策是否纳入"**。

**V4-E8【P2】备份/恢复是"整库 dump"，不存在"新表漏注册"问题；但审计表增长会挤压备份窗口**
- 实测 `sys_backup_service.rs:1-40`：通过 **`pg_dump` / `mysqldump` / `sqlite3` 子进程**做**整库**备份/恢复（非按表枚举）
  → 新增表**自动纳入**，无需注册；
- **但**：`BACKUP_TIMEOUT_SECS = 300`（`:33-34`，"子进程执行设置 5 分钟超时，避免恶意大库阻塞"）
  → **审计表快速增长会同时增大备份体积与耗时**，"AI 审计保留期"（D3）因此也影响**备份可用性**（超时即备份失败）。

---

# 第三部分 · 统一执行优先级总表（最终版）

> **合并 v1–v4 全部整改项 + 本版 D1–D9**，按批次排序。
> 每条含：**编号 / 事项 / 优先级 / 来源 / 前置 / 验收标准（DoD）**。
> 「前置」为空 = 可立即开工。**批次 0 全部与 AI 无关，可今天开始。**

## 批次 0 · 立即（现存缺陷修复 + 文档纠错）— **与前四版结论相比，本批次是"现在就做"的全部**

| 编号 | 事项 | 优先级 | 来源 | 前置 | 验收标准（DoD） |
|---|---|---|---|---|---|
| **0-1** | **LIKE 参数长度上限 + 字符集白名单**（`UserQueryDto` 等 Query DTO；phonenumber→`[0-9]`、user_name→受限字符集）；对可 LIKE 列统一校验函数 | **P0** | v4-W9 / **vFinal 升格为立即** | 无 | ① 超长/含 `%`/`_`/`'` 的输入返回 **400**（单测断言）；② 各 `like_escape` 调用点的 Query DTO 全部覆盖（清单化） |
| **0-2** | **抽出 `utils/redact.rs`**：把 `oper_log.rs:586-604,876-916` 的私有掩码函数公共化 + **按列名策略**（`MaskKind`）+ **NL/任意文本 PII 正则脱敏** | **P0** | v2 地基1 / v3 升格（明文 PII 全站直出） | 无 | ① 敏感列清单枚举断言（每列脱敏结果 ≠ 原值）；② `oper_log` 既有全部脱敏单测继续绿（行为等价）；③ `clippy -D warnings` 0 警告 |
| **0-3** | **列级敏感清单 + VO 断言**：`password/salt/api_key/client_secret/token/secret/config_value` **永不 select**（**超管亦受限**）；`phonenumber/email/login_ip/login_date` 输出即掩码 | **P0** | v2 地基4 + **v4-X14** | 0-2 | ① 清单外无遗漏（对照 `sys_user.rs:24-61` 全字段枚举）；② VO 单测断言敏感字段不出现明文 |
| **0-4** | **文档机制纠错**：更正 v2/v3 的"TS 类型由 openapi 生成"→ **ts-rs**；规范命令 **`cargo ts`**（`.cargo/config.toml` 的 `[alias]`） | **P0** | **v4-E1 + vFinal 增量** | 无 | vFinal §2.1 已留痕；后续文档不得再写 openapi 生成 |
| **0-5** | **文档图谱同步收尾**：① `OPTIMIZATION_PLAN_P0-P3.md:1209`（P3-1）**回填本专题文档族指针**；② `SECURITY.md` 登记新攻击面（数据出境 / 提示词注入 / 配置型 SSRF / 模型诱导越权 / 审计表 PII 聚集 / PAT 旁路）；③ `architecture-reservation.md` 增 AI 表策略的 `tenant_column` 前向说明 | **P0** | v3-Y1（部分已做） | 无 | 三个目标文件均可检索到本专题编号（v1 顶部提示已于上一轮完成） |
| **0-6** | **修正 `common/mod.rs:55-59` 的错误论证注释**（保留"不逃逸 `_`"的结论，改掉"不能枚举全表"的错误理由），避免后人误判风险等级 | P1 | v3-W4 | 无 | 注释与实现一致；`like_escape` **行为零变更**（单测不变绿） |

## 批次 1 · 地基（与 AI 无关，为未来铺路）

| 编号 | 事项 | 优先级 | 来源 | 前置 | 验收标准（DoD） |
|---|---|---|---|---|---|
| **1-1** | **`sys_query_policy` 策略表**：DB 表 + Redis（TTL 300s）+ 进程内缓存（10s，上限 1024）+ 变更失效（**完整对齐 `sys_rate_limit` 范式**）；字段含 `selectable_columns` / `filterable_columns` / `owner_columns` / `soft_delete_column` / `tenant_column` / `sortable_columns` / `max_rows` / `allow_subscribe` | **P0** | v3-W2 / v4-E2 | **无（但必须双写，见下）** | ① 策略 CRUD + 缓存命中（单测）；② **双写**：`migration/src/m*_*.rs` **与** `initialize/mod.rs` 建表/种子**同时具备**（D1）；③ 启动期自检：声明了 `del_flag` 的表**未声明软删列 → 拒绝启动** |
| **1-2** | **统一 data_scope 解析**：收敛 `sys_user_service.rs:662` 与 `sys_role_service.rs:1042` 两份重复实现 + 新增「表 → 归属列」策略 | P0（**需先拍板**） | v2 地基2 | **拍板**（动既有链路，用户铁律 1） | ① 两份重复实现删除；② 5 种 `data_scope` + 超管 + 无角色**逐一断言与原实现等价**；③ 全量集成测试绿 |
| **1-3** | **审计结构化扩展**：≥8KB 意图 JSON **无截断** + **落库前脱敏**（防审计表成为 PII 聚集地）；**并按 D3 分级**：常规入 `sys_oper_log`、拒绝/越权/出境/break-glass 入独立表且**不纳入** `sys_log.retention_days` | **P0** | v2 地基5 + v3-X8 + **D3** | 0-2、拍板（保留期口�径） | ① 8KB 无截断断言；② 含手机号的文案落库后**正则断言已脱敏**；③ 代码内**显式写明**独立表不纳入清理任务（对齐 workflow 2-8 模式）；④ 若加 `oper_log.rs` 模块分支，**与 `i18n.rs` 的 `MODULE_TITLES` 同提交**（对齐 workflow 2-7） |
| **1-4** | **软删列强制 + 启动自检**：口径严格为 `Column::DelFlag.eq("0")`（**禁 NULL 分支**，与既有 37 业务仓储一致） | P0 | v2-R7 / v3-E3 精确化 | 1-1 | ① 口径单测；② 未声明软删列的自检拒绝启动 |
| **1-5** | **排序两层防线 + 租户前向登记**：语法校验（既有 `is_valid_order_by_column`）+ **每表可排序列白名单**；`tenant_column` 字段先留空 | P1 | v3-E2 / v4-E2 | 1-1 | ① `password` 等敏感列**不可排序**（断言）；② 多租户开关打开时，未声明 tenant 列的表被拒 |

## 批次 2 · 第 0 阶段：G 模板意图路由（**零 LLM**）

| 编号 | 事项 | 优先级 | 来源 | 前置 | 验收标准（DoD） |
|---|---|---|---|---|---|
| **2-1** | **统一 Copilot 承载层**（异步 action + 远程源注册 + 结果区 + 确认区 + 降级区）；`CommandPalette` **保持纯导航职责不变** | P1 | v3-Y2 | 批次 0 | ① 异步命令可承载；② `CommandPalette` 现有行为不变（既有单测绿） |
| **2-2** | **Top-N 模板意图路由**：同义词 + 槽位 → **既有已鉴权接口**（零新取数面） | P1 | v2 地基6 | 2-1 | ① Top-N 问句全部映射到既有接口（**无一条新查询面**）；② 未匹配输入返回**候选列表**而非报错 |
| **2-3** | **AI 内容标识（前端侧）**：UI 固定"AI 生成"角标 + 复制文本携带标识 | P1 | v4-W8 | 2-1 | 中英 i18n 键齐全（`zh-CN`/`en-US` 双侧断言） |
| **2-4** | **AI 标识（API 侧）**：响应体结构化字段 `aiGenerated/model/generatedAt`，UI 从该字段渲染（单一数据源） | P1 | **vFinal-D5** | 2-3 | ① 响应字段存在且被 UI 消费（非硬编码）；② ts-rs 导出后前端类型可见 |
| **2-5** | **确认区（人在回路预埋）**：查询前展示"将查询的表/条件/行上限"，用户确认后执行 | P2 | v3-H | 2-1 | 确认动作可测；未确认不执行 |

## 批次 3 · AI 本体准入（**需"合规 + 预算 + 护栏"三清**）

| 编号 | 事项 | 优先级 | 来源 | 前置 | 验收标准（DoD） |
|---|---|---|---|---|---|
| **3-1** | **配置分层**：熔断/每日预算/出境计数 → **`sys_config`（运行时，≤5min 生效或 `refresh_cache` 立即）**；provider/base_url/model/api_key → 启动期 `[ai]` | **P0** | v4-W7 | 3-2 | ① 改 `sys_config` 后 **≤5min 生效**（集成断言）；② `AI_ENABLED=true` 时启动强校验（api_key 非空 / base_url 过 SSRF / model 非空 / `data_egress` 显式） |
| **3-2** | **合规（W1 分级）**：敏感个人信息列**硬排除**（不进 prompt、不进响应）→ 压回"非 CIIO + <10 万人"豁免区；**出境人数 Redis 计数 + 阈值告警 + 熔断**；**PIPL 39 单独同意弹窗**（显式点击、**不允许超时默示**）**并入标识方法说明**；对外交付时完成**地方网信办登记 + 公示** | **P0** | v4-W1 / v3-W1 | **法务放行** | ① 敏感列硬排除断言；② 计数达阈值告警且可熔断；③ 同意弹窗不可超时默示（交互断言）；④ 法务书面放行留痕 |
| **3-3** | **出站与密钥**：`api_key` 走 `CONFIG_ENC_KEY` 信封加密；`base_url` 过 `ssrf::validate_url` + 域名白名单；rustls **自签证书 CA 注入方案**（**禁止**关闭校验开关）；代理出口合规复核；**前端永不直连 provider**（CSP `connect-src` 核查） | **P0** | v2-M2 / v3-X4 / v3-X5 / v3-X11 | 3-1 | ① 密钥不出现在任何响应/日志；② 改 base_url 为内网地址被拒；③ 前端包内**无 provider 域名与 key**（构建产物断言） |
| **3-4** | **成本与配额**：**per-user** token 预算 + **每日行数配额**（防 keyset 采集循环）；检查点必须在 **handler 内、provider 调用之前**；**失败也记账** | **P0** | v2-R6 / v3-X6 / v4-W10 | 3-1 | ① 预算不足**不发请求**（断言 provider 未被调用）；② 失败重试也计数；③ 分页循环累计计行（断言） |
| **3-5** | **限流接线**：注册 **精确匹配**的 `route_pattern`（`rate_limit.rs:174` 实测为**精确匹配 + `*` 兜底**，无前缀通配）；**不得依赖 per-IP**；注意 `trusted_proxies` 部署前提 | P1 | v2-M1 / v3-E4 / v4-E4 | 3-1 | ① AI 路由命中专属限流配置（断言非 `*` 兜底）；② `trusted_proxies` 已在 deploy 检查清单（Y9） |
| **3-6** | **幂等结果复用**：首次执行 + 结果按 `idempotency:{user}:{key}` 短 TTL 复用；**不采用既有 409 语义**（`idempotency.rs:15-18`）；注意 Redis value 体积上限（只存必要摘要或指针） | P1 | v3-X7 | 3-1 | 重复请求返回**同一结果**（非 409）；大结果不撑爆 Redis（体积上限断言） |
| **3-7** | **缓存分层**：**NL→意图 JSON 可跨用户缓存**（降本）；**结果绝不缓存**（`response_cache` 白名单**不得**加入 AI 路由，`response_cache.rs:40-57`） | P1 | v3-W5 / v2-M4 | 3-1 | ① 白名单未包含 `/system/ai/*`（断言）；② 意图缓存命中率可观测 |
| **3-8** | **schema 裁剪**：先选表（关键词/表注释匹配，**不需向量库**）再问模型；**对话历史截断**；基数按实测 **37 业务仓储** | P1 | v3-W6 / v4-E3 | 3-1 | prompt 仅含候选表 schema（断言）；历史超限被截断 |
| **3-9** | **PAT 边界**：只读 AI 查询**允许 PAT**，但 ① 审计标 `via_pat` ② 计入 per-user 配额 ③ 响应带结构化标识（2-4）；**与 workflow 2-11′ 的写动作"禁 PAT"区分** | **P0** | **vFinal-D4** | 2-4 | ① 宽 scope PAT（`system:*`）可调用并在审计中**标出 via_pat**（断言）；② 边界在文档中与 workflow 2-11′ 互相引用 |
| **3-10** | **提示词注入防护**：模型输出**锁定为结构化 JSON schema**（不输出可执行内容）；检索/库内容标记为数据非指令；**过滤值过 0-1 的字符集白名单** | P1 | v2-R2 | 3-1 | 恶意 fixture 意图（如 `columns:["password"]`）被拒（断言） |
| **3-11** | **告警接入**：拒绝率 / provider 失败率 / 预算触顶 → 接入既有 `sys.audit.alarm.*`（`sys_oper_log_handler.rs:460-505`），**不新建指标系统** | P1 | v4-E6 | 3-1 | 阈值可配、超阈告警（集成断言） |
| **3-12** | **对话历史留存策略**：默认**不持久化**（或 TTL ≤24h）；若留存则**只存 NL + 意图 JSON，不存结果行** | P1 | v3-X13 | 3-1 | ① 默认刷新即失（断言）；② 留存模式下**结果行不入库**（断言） |
| **3-13** | **测试替身隔离**：`FixtureAiProvider` 必须 `#[cfg(test)]` 或 feature gate，**release 构建下启用即拒绝启动** | P1 | v3-Y3 | 3-1 | release 产物中不含 fixture（构建断言） |
| **3-14** | **权限键与迁移同一提交**：`permission.rs::PERM_ROUTE_TABLE` + `migration` 的 `sys_menu` 种子（+ `initialize` 种子若有）**同批**；fail-closed 下漏登记 = **永远 403**；契约测试 `menu_perm_contract` 必绿 | **P0** | v3-X2 | 无 | ① 契约测试绿；② **移除种子后该测试必须变红**（验证测试有效性） |
| **3-15** | **菜单 component 存在性**：`sys_menu.component` 字符串必须指向真实视图，否则**404 + warning 且不报构建错** | P1 | v3-X3 | 3-14 | 菜单进入目标页面无 404 回退 |
| **3-16** | **接线收尾**：`state.rs` 构造新 Service + `Self` 字段（**D2**）；`docs.rs` 登记 OpenAPI；**ts-rs**：`#[derive(TS)]` + `export_ts.rs` 注册 + `cargo ts`；`docs.rs` 与 ts-rs **两条独立链路都要改** | **P0** | v2-S2/S3 / **v4-E1 / D2 / Y8** | 3-14 | ① `cargo ts` 后前端类型含新 DTO；② `docs.rs` Swagger 可见新端点；③ `state.rs` 编译通过 |
| **3-17** | **定时任务范式（如有 AI 任务）**：照抄 `mmdb_auto_update`（`scheduler/mod.rs:455-489`）——**config cron + 空=禁用 + Redis 锁** | P2 | **vFinal-D6** | 3-1 | 空 cron 时任务**不注册**（日志断言） |

## 批次 4 · 第 2 阶段：开放域受约束取数（B/E）

| 编号 | 事项 | 优先级 | 来源 | 前置 | 验收标准（DoD） |
|---|---|---|---|---|---|
| **4-1** | **查询资源隔离（F，硬前置）**：独立只读连接池/信号量（**主池实测 `max_connections = 10`**，`config.toml.example:40`）+ `statement_timeout`（PG/MySQL）+ **SQLite 降级**（`tokio::time::timeout` + `PRAGMA query_only`） | **P0** | v2-F | 批次 3 | ① 慢查询不占用主池（并发断言）；② 超时被中止并留审计 |
| **4-2** | **语义层 E**：指标 + 维度模型（表策略驱动的受限取数） | P0 | v3-W2/E | 4-1、批次 1 | 越权表/列/超限行被拒（断言） |
| **4-3** | **SSE 能力（含全部成本项）**：axum SSE + 前端 `fetch + ReadableStream`（`EventSource` 不能带 Authorization）+ `oper_log` 的 `to_bytes` 缓冲**豁免** + Nginx `proxy_buffering off` + CSP/`security_headers` 核查 | P2 | v2-R5 / v3-Y7 | 4-2 | ① 流式不被缓冲（端到端断言）；② AI 路由在 `oper_log` 中豁免；③ 第 0/1 阶段**未提前引入 SSE** |
| **4-4** | **导出与采集联动**：AI 结果导出受 `EXPORT_MAX_ROWS=50000` 与独立审计约束；**`ai_max_rows ≤ export_max_rows` 写死在策略里** | P1 | v2-R13 / v3-W3 | 4-2 | 分页循环采集被每日配额拦住（断言） |
| **4-5** | **URI 长度上限**（纵深防御）：受保护路由加 URI 上限（超限 414） | P2 | **vFinal-D7** | 无 | 超长 URI 返回 414 |

## 批次 5 · 治理与长期

| 编号 | 事项 | 优先级 | 来源 | 前置 | 验收标准（DoD） |
|---|---|---|---|---|---|
| **5-1** | **订阅/定时/webhook 隔离**：策略 `allow_subscribe=false`（默认）；**禁 `sms` 渠道**（`sys_msg_service.rs:679-684` 为模拟发送）；`site` 的 `to_addr` 须为字符串 `user_id` | P1 | v3-X1 + workflow 3-7/3-9 + **D8** | 1-1、4-2 | 构造 AI 查询订阅 → **被拒**（集成断言）；通知渠道白名单断言 |
| **5-2** | **`trusted_proxies` 部署核查**进 `deploy/README`（忘配 = 限流全站一桶 + 审计 IP 失真） | P1 | v4-E4/Y9 | 无 | 部署清单含该检查项 |
| **5-3** | **审计保留期与备份**：确认 D3 分级已落地；评估审计表增长对**整库 dump 备份（5 分钟超时）**的影响 | P1 | v2-S6 / **D3 + V4-E8** | 1-3 | 备份耗时在基线内（压测/实测记录） |
| **5-4** | **既有原生 SQL 的 data_scope 口径评估**（9 处，尤其 3 处统计类） | P2 | v2-N4 | 1-2 | 逐处结论（缺陷/非缺陷）+ 定级 |
| **5-5** | **与 P3-4（Casbin）排期联动**，登记技术债 | P2 | v2-S10 | 拍板 | 技术债条目入库 |
| **5-6** | **`testing-guide.md` 更新**：ts-rs 计数（现 19 个 struct，`:203`）随新 DTO 更新 | P2 | v2-S11 / v4-Y10 | 3-16 | 文档计数与 `export_ts.rs` 实际一致 |
| **5-7** | **P3-1 其余 4 项能力另开专题**（操作引导=可并入批次 2 / 代码生成增强 / 错误诊断 / 文档问答） | P2 | v2 §9 / v3-Y2 | 拍板 | 专题文档建立 |
| **5-8** | **break-glass 明文申领**（审批 + 强审计 + 限次/限时），防"掩码被绕过列表页导出" | P2 | v3-Y6 | **产品拍板** | 申领审计独立可查 |
| **5-9** | **`load-test` 基线**纳入新端点 | P3 | v2-S12 | 批次 3 | 基线更新 |
| **5-10** | **跨专题口径回归检查清单**（§1-D9 表）纳入流程 | P2 | **vFinal-D9** | 无 | 任一专题改动后按表回归 |

---

# 第四部分 · 依赖拓扑（关键路径）

```
批次 0（全部可立即开工，无前置）
   └─ 0-2 (redact) ──> 0-3 (敏感清单) ──┐
                                        ├─> 1-3 (审计扩展+分级) ──> 5-3 (保留期/备份)
   0-1 (LIKE 防护) ────────────────────┘
                                        └─> 2-4 (API 标识) ──> 3-9 (PAT 边界)

1-1 (sys_query_policy，含双写 D1) ──┬─> 1-4 (软删自检)
                                    ├─> 1-5 (排序/租户)
                                    └─> 4-2 (语义层 E) ──> 4-4 (导出/采集)

1-2 (统一 data_scope)  [需拍板]

2-1 (Copilot 承载层) ──> 2-2 (模板路由) ──> 2-5 (确认区)
                    └─> 2-3 (UI 标识) ──> 2-4 (API 标识)

3-2 (合规) / 3-1 (配置分层) / 3-3 (密钥与出站)  ← 三者是 AI 本体的准入闸门
   └─> 3-4 (配额) / 3-5 (限流) / 3-6 (幂等) / 3-7 (缓存) / 3-8 (schema 裁剪)
   └─> 3-10..3-13、3-16（工程收尾）

3-14 (权限键+迁移同提交) ──> 3-15 (菜单) ──> 3-16 (接线)

4-1 (资源隔离，硬前置) ──> 4-2 (E) ──> 4-3 (SSE)
```

**关键路径（决定最早可交付时间）**：
`批次 0 全部` → `1-1（含 migration+initialize 双写）` → `1-3（审计分级，需保留期拍板）` → `2-1/2-2（G 阶段可上线）`
→ 〔法务放行〕 → `3-2/3-1/3-3` → `3-14/3-16` → 〔AI 本体可上线〕 → `4-1/4-2`（开放域）

---

# 第五部分 · 待拍板清单（累计 7 项，无新增争议）

| # | 事项 | 影响 | 建议 |
|---|---|---|---|
| 1 | 是否动既有 data_scope 链路（**1-2**） | 阻塞 1-2、4-2 | 先出等价性验证方案再动 |
| 2 | 审计保留期分级口径（**D3 / 1-3**）——**并且必须与 workflow 专题 2-8 同口径** | 阻塞 1-3、5-3 | 建议采纳"常规入 oper_log / 合规类独立表不纳入 retention" |
| 3 | 合规路径三选一（**3-2**）：境内 provider / 私有化部署 / 出境+豁免 | 阻塞整个批次 3 | 有内网算力 → 私有化最稳 |
| 4 | `AI_QUERY_MAX_ROWS` 取值（对齐 `MAX_PAGE_SIZE=100` 或自成档位，且 `≤ EXPORT_MAX_ROWS`） | 影响 4-4 | 建议对齐 100 档 + 策略可覆盖 |
| 5 | 是否提供 break-glass 明文申领（**5-8**） | 掩码可用性 | 建议提供（否则掩码会被绕过） |
| 6 | 对话历史是否需要留存（**3-12**） | 影响 3-12 | 建议默认不留存 |
| 7 | P3-1 其余 4 项是否另开专题（**5-7**） | 范围管理 | 建议另开，避免与本专题混同 |

---

# 第六部分 · 成文后自检

| # | 自检 | 结果 |
|---|---|---|
| 1 | 本版是否自引用前版行号？ | 否——全部行号本轮实时读取（`.cargo/config.toml`、`initialize/mod.rs`、`state.rs`、`scheduler/mod.rs`、`sys_pat_service.rs`、`sys_msg_service.rs`、`sys_backup_service.rs`、`settings.rs`、`config.toml.example`、`rate_limit.rs`） |
| 2 | 是否违反并行冲突纪律？ | 未触碰 `topic-workflow-approval-2026-09-22.md`（正被并行修改）；未运行重量构建（另有会话在跑门禁）；只写本专题文件 |
| 3 | **（当场修正）** D4 初稿主张"AI 查询应禁止 PAT"，是否过度？ | **是，已修正**：PAT 本质是数据读、与既有 `list` 同级，禁止会破坏集成场景；改为"**允许 + 三项补偿**（via_pat 审计 / 计入配额 / 响应标识）"，仅**写动作**才适用 workflow 2-11′ 的"禁 PAT"模式 |
| 4 | **（当场修正）** W9/D7 的 DoS 论证是否夸大？ | 已限定：`MAX_PAGE_SIZE=100` **限返回行数不限扫描行数**，收益在 CPU 而非结果集；且**URI 无显式上限**（D7）使其可行——两条一起才构成完整论证 |
| 5 | 本版是否与 v3/v4 的收敛判定冲突？ | 不冲突：**仍为零方向性推翻**；本版新增均为"前四版共同盲区"（D1/D3/D4/D9 尤为典型），非方案空间探索 |
| 6 | 优先级表是否可直接执行？ | 是：每条含编号/优先级/来源/前置/DoD；批次 0 的 6 项**无任何前置**；关键路径已给出 |
| 7 | 是否有"待办式交回"？ | 否——无前置的项已列为可立即开工；受阻项已**显式写明阻塞点+拍板项**（§5），不隐藏 |

---

# 第七部分 · 收敛声明与交付记录

## 7.1 五版演进总览

| 版本 | 性质 | 关键产出 |
|---|---|---|
| v1 | 首版 | 拒绝 A、暂缓 AI 本体、七条护栏（含 5 处锚点错误） |
| v2 | 结构性复审 | 纠 5 锚点、补 4 类方案、13 约束、12 影响面、D+ 六项地基 |
| v3 | 收敛性复审 | 纠 v2 六处（4 处漏看既有能力）、W1-W6、X1-X9、Y1-Y7、宣告收敛 |
| v4 | 实现前精度校准 | 纠 6 处（ts-rs 机制等）、W7-W10、X10-X14、Y8-Y11 |
| **vFinal（本版）** | **最终核查 + 优先级定稿** | **补 D1-D9（三处为前四版共同盲区：双 schema 路径 / PAT 边界 / 跨专题一致性）；修正 2 处事实（审计清理已存在、备份为整库 dump）；产出 6 批次执行清单 + 依赖拓扑 + 7 项拍板** |

## 7.2 交付记录（本版实际落盘）

1. **新增** `docs/optimization/topic-ai-nl2sql-final-2026-09-23.md`（本文件）；
2. 前版顶部后继提示已在此前轮次完成（v1 指向 v4、v3 指向 v4）——**本版为终版，编号 `vFinal`**；
3. **未修改**：`topic-workflow-approval-*`（并行编辑中，按纪律跳过）、`stepby-axum`/`stepby-vue` 任何源码。

## 7.3 跨专题口径状态（需对方专题知悉）

| 口径 | 本专题编号 | 对方专题编号 | 状态 |
|---|---|---|---|
| 无人值守外发只发"标题+链接" | v3-X1 | workflow 3-7（已引用本专题） | **已单向对齐**，本版登记为互为口径 |
| 审计表不纳入 `sys_log.retention_days` | D3 | workflow 2-8 | 本版采用同一模式 |
| 写动作禁 PAT / 只读允许+补偿 | D4 | workflow 2-11′（写=禁） | 模式一致，语义范围不同（已说明） |
| 定时任务 config cron + 空=禁用 | D6 | workflow 3-1 | 一致 |
| 审计模块分支须与 `i18n.rs` 同提交 | 1-3 | workflow 2-7 | **本版补齐该同步点** |
| 禁 `sms` 渠道 | D8 | workflow 3-7 | 一致 |

---

## 八、参考锚点（本版新增，均为本轮实时核验）

**双 schema 路径与接线**
- `stepby-axum/src/initialize/mod.rs:435-460`（运行时 `CREATE TABLE sys_pat` / `CREATE UNIQUE INDEX IF NOT EXISTS` / "表与索引已由 migration 建好属正常情况"）、`:490`（`sso_has_column`）、`:543-558`（"由 migration 负责建表" + `ALTER TABLE ... ADD COLUMN`）
- `stepby-axum/src/state.rs:190-225`（Service 构造 + `Self { ... }` 字段）

**审计保留期与备份**
- `stepby-axum/src/config/settings.rs:82-90,104,109`（`sys_log.retention_days` 默认 90 / `LOG_RETENTION_DAYS` / "供每日归档任务 `cleanup_expired_logs` 读取（cron: 0 0 3 * * *）"）
- `stepby-axum/src/scheduler/mod.rs:160`（`register_builtin_scheduled_jobs`）、`:452`（`report_sub_due` 硬编码 cron）、`:455-489`（`mmdb_auto_update`：config cron + 空则禁用 + Redis 锁）
- `stepby-axum/src/service/sys_backup_service.rs:1-40`（整库 dump、`BACKUP_TIMEOUT_SECS = 300`）
- `stepby-axum/src/docs.rs:128,134,139,150`（各 monitor `clean` 端点）

**PAT / 消息 / 限制**
- `stepby-axum/src/service/sys_pat_service.rs:305-326`（`scope_allows`：缺省段按 `*`）
- `stepby-axum/src/middleware/permission.rs:150-175`（PAT 不享超管短路；有效权限 = scope ∩ 用户权限）
- `stepby-axum/src/service/sys_msg_service.rs:676-690`（`sms` 为模拟发送返回 Ok；`site` 的 `to_addr` 为 `user_id`）
- `stepby-axum/src/router/mod.rs:55,278`（`DefaultBodyLimit`，仅限 body）
- `stepby-axum/src/middleware/rate_limit.rs:174`（`route_pattern` **精确匹配** + `*` 兜底）
- `stepby-axum/config/config.toml.example:28,40`（`trusted_proxies = []`、`max_connections = 10`）

**ts-rs 机制**
- `stepby-axum/.cargo/config.toml`（`[alias] ts = "run --bin export_ts"`；`[env] TS_RS_EXPORT_DIR = "../stepby-vue/src/types/api/generated"`；`TS_RS_LARGE_INT = "number"`）
- `stepby-axum/Cargo.toml:112`（ts-rs 12；无 `[[bin]]` 段）

**跨专题（只读引用，未修改）**
- `docs/optimization/topic-workflow-approval-final-2026-09-23.md`（2-7 / 2-8 / 2-11′ / 3-1 / 3-3 / 3-7 / 3-9 等）

---

# §9 · 增补轮 r2：从未亲读落地点的补读核查（2026-09-23 晚）

> 动机：福哥质询"是否还有**从未亲自读过的落地点**"。盘点 v1–vFinal 全部引用后发现 **13 个落地点被引用/依赖却从未打开读过**
> ——这正是本专题自身方法（v2 批评 v1"沿用他人文档描述未实时 Read"）的残留死角，必须补齐并据此修正结论。
> 本轮全部为**亲读后的事实核查**，无一处沿用前版行号。

## 9.1 补读清单与核查结果（E1–E10）

### E1【P0·方案落点修正】`ValidatedJson` 存在、**`ValidatedQuery` 不存在** —— 0-1 的实现方式必须改

**亲读 `src/common/extract.rs`（全文 124 行）**：
- 仅有 `ValidatedJson<T>`（P1-24）：`FromRequest` + 解析后自动 `i18n::validate(&value)`（garde），失败 400（`:36-52`）；
- **不存在任何 `Query` 的校验提取器**；且实测 `sys_user_handler.rs:102` 为裸 `Query(query): Query<UserQueryDto>`。

**推论（修正 v3-W4 / 本文件 0-1 的实现表述）**：
- v3-W4 说"在 DTO 层做字符集白名单（项目已用 `garde`）"——**方向对、落点错**：`Query<T>` 提取路径**没有校验执行器**，
  就算给 `UserQueryDto` derive 了 `garde::Validate`，**校验也不会被执行**；
- **更优方案（本轮交付）**：新建 **`ValidatedQuery<T>`** 提取器（`FromRequestParts` + `i18n::validate`，**完整对齐 `ValidatedJson` 范式**），
  然后各 Query DTO derive garde。一处实现，**全站所有 GET 查询参数受益**（不止 AI）；
- 迁移策略：先在 AI/G 阶段涉及的端点使用，再渐进替换既有裸 `Query<>`（替换属行为增强，需逐端点过测试）。

**优先级表影响**：0-1 修订（见 §9.3）；新增 **0-7**（ValidatedQuery 基础设施）。

### E2【P0·论据失真】`architecture-reservation.md` §1.3 "base.rs 具备集中追加 tenant_id 的注入点" **经亲读证伪**

**亲读 `src/repository/base.rs`（全文 409 行）**：`BaseRepository<E>` 是**薄封装**——
`find_all/find_by_id/count/insert/update/delete_by_id` + `find_many/find_one(Select<E>)` + `_conn` 事务系列（`:22-216`）。
**没有钩子、没有拦截器、没有统一 filter 注入点**；`find_many(Select)` 只执行调用方构造好的查询。

**推论**：
1. 多租户行级隔离**不能靠 base.rs 免费获得**（原文"具备集中注入点"是过度乐观，**已修正该文档**，见 §9.4）；
2. **1-1/1-5 的执行器落点修正**：不是"base 层拦截"，而是 **`policy::apply(table_key, &mut Select)` 风格的 helper + Service 层查询入口逐个接线**；
   `base.rs` **保持零侵入不动**；
3. **成本表述修正**：从"一处注入"改为"**先只给 AI/G 阶段涉及的表接线**（每张表 1-3 个查询入口），其余仓储渐进"。

### E3【P1·机制失真】后端 i18n 是 **YAML**，不是 fluent —— v1 的机制错误沿袭了五版

**亲读**：`src/common/i18n.rs:8`（"模块标题等少量动态 key：`MODULE_TITLES` 表 + `module_title`（本地查表，无 YAML）"）、`:133`（`i18n::validate`，garde 错误消息 locale 化入口）、`:149`（`MODULE_TITLES` 三元组表）；
仓库实存 **`locales/zh-CN.yml` / `locales/en-US.yml`**（stepby-axum 根下）——rust-i18n 风格 YAML + `crate::tr!`。
**v1 §五-5 写"后端 fluent `locales/{zh,en}/app.ftl`"**——文件类型、目录、机制全错，v2–vFinal 均未查获。
**修正**：1-3 / 2-3 的 i18n 同步点 = **两份 yml + `MODULE_TITLES` 表**；AI 错误文案 key 前缀 `error.ai.*`。

### E4【P0·D4 风险实锤】PAT scope 创建是**格式校验且允许 `*`** —— 用户可**自助**创建宽 scope PAT

**亲读 `sys_pat_service.rs`**：
- 创建校验（`:112-133`）：名称 ≤100 字符、scopes 非空、逐个过 `is_valid_perm_key`、每用户数量上限（`config.max_per_user`）；
- `is_valid_perm_key`（`:295-308`）：**纯格式校验**（≤128 字符、≤3 段、段内允许 `*` 或字母数字/`_`/`-`/`.`）——**无受控枚举/管理员审批**，`*:*:*` 格式合法。

**推论**：
1. D4 的"宽 scope PAT 可覆盖 AI 权限键"从**机制推论升级为用户可自助达成的事实** → **3-9 维持 P0** 且必要性上升；
2. 登记**既有边界**：PAT scope 无管理员受控；若未来收紧为 scope 白名单，属**既有行为变更，需拍板**（不擅动）；
3. 待核项：前端 PAT 表单是否另有限制（本轮未读，不影响后端事实）。

### E5【P1·X12 修正】`alarm_status` 只是**查询端点**，无主动推送

**亲读 `sys_oper_log_handler.rs:460-511`**：读取阈值（请求参数覆盖 or `sys.audit.alarm.*`，带 clamp）→ `get_alarm_status(...)` → 返回 VO。**没有推送/邮件/定时评估**。
**修正 X12/3-11**：接入既有机制 = ① 告警**状态查询**加 AI 维度（供面板与 Prometheus 抓取）；
② **主动告警动作（推送）当前不存在**，若需要须另接 `sys_msg`/webhook（禁 `sms`，D8）——**新增一条拍板项（推送通道选型）**。

### E6【P1·D3 精化】`cleanup_expired_logs` 实测**只清两表**；独立审计表天然不在范围

**亲读 `scheduler/mod.rs:157-234`**：该任务只清理 **操作日志**（`:201`）与 **登录日志**（`:214`）；
且存在**第二条注册路径**（sys_job registry，`:1258-1309`、`:1540`）。
**修正 D3**：
- 独立审计表 `sys_ai_audit` **天然不被清理**（未注册）→ 边界工作 = "**代码内显式注释边界**"（与 workflow 2-8 同型），零清理改造；
- **新增发现**：该任务**内置注册 + sys_job 注册双路径并存**（与 workflow"三条路径"结论互证）——AI 定时任务只走 config-cron 内置路径（D6），不再添第三种。

### E7【P2·X11 精化】CSP 已是 `connect-src 'self'` —— "provider 不进 CSP"自动满足

**亲读 `middleware/security_headers.rs:115,129`**：`connect-src 'self'`（严格同源）。
**修正 X11**：CSP 半边已被现状满足（只需**保持**，未来放宽 CSP 时禁止加 provider 域名）；
顺带登记既有边界：Swagger 页版本含 `script-src 'unsafe-inline'`（`:115`）——与本专题无关，不扩权。

### E8【P1·新增待办】`Operator` 提取器需扩展 `is_pat()`；PAT 的合成 Claims `exp/iat = 0`

**亲读 `middleware/auth.rs`**：
- `Operator`（`:207-241`）：封装 `username()/user_id()/iat()`，注释 R5-TYPE-16"避免穿透封装"——**未暴露 `pat_scopes`**；
- `authenticate_pat`（`:155-198`）合成 Claims：`exp: 0, iat: 0`、`iss/aud = pat.prefix`、`pat_scopes: Some(scopes)`（`:187-197`）。

**推论**：
1. **3-9/3-4 的实现落点**：给 `Operator` 增加 **`is_pat()` / `pat_scopes()` 访问器**（保持封装纪律）——此前所有版本只说"审计标注 via_pat"，从未给出 API 落点；
2. **审计字段设计约束**：PAT 请求 `claims.exp/iat` 恒为 0 → **审计时间不得取自 claims**，应取服务端时刻与 PAT 查库数据。

### E9【P2·小事实】jwt 是目录 `src/jwt/{mod.rs, claims.rs}`，v1 的"`jwt.rs`"文件名不准；`Claims` 字段（sub/username/exp/iat/iss/aud/jti/pwd_ver/pat_scopes）以 `claims.rs` 为准（已由 auth.rs 测试构造交叉验证）。

### E10【P2·前端落点】`stepby-vue/src/utils/request.ts` 有统一 axios 封装与 **401 并发队列**（U19，`:24-82`）
→ 批次 2 Copilot 的 API 层**必须走统一 request.ts**（复用 token 注入/401 处理）；
未来若上 SSE，流式响应需 `fetch + ReadableStream`（axios 不支持 SSE），鉴权走一次性 ticket（v2-R5 已定）。

## 9.2 第二问：既有"已落地执行"产物中未同步修复的地方

| 编号 | 产物 | 未同步点 | 本轮处置 |
|---|---|---|---|
| **U-1** | **skill `plan-doc-review-three-rounds`**（v3 轮创建，两轮复审中实际使用） | 使用中暴露 **2 个新失败模式**未沉淀：**FM6 跨专题一致性核验**、**FM7 从未亲读的落地点/引用他人文档结论当证据**（本轮 D9/E2/E3 全部由此发现） | **已更新 SKILL.md**（本轮完成） |
| **U-2** | `architecture-reservation.md` §1.3 | "base.rs 具备集中注入点"论据失真（E2） | **已修正**（§9.4） |
| **U-3** | vFinal 自身 0-1 / 1-1 / 1-5 / 3-9 / 3-11 条目 | 落点/成本表述需按 E1/E2/E5/E8 修订 | **见 §9.3 修订表** |
| **U-4** | v1 §五-5 fluent 机制错误 | 沿袭五版未查获（E3） | 本版留痕，统一为 **YAML + `MODULE_TITLES`** |

## 9.3 优先级修订表（r2 —— 与 §3 冲突时以本表为准）

| 编号 | 修订内容 | 优先级变化 |
|---|---|---|
| **0-1** | 落点改为：**`ValidatedQuery<T>` + Query DTO derive garde + AI/G 端点先行接入**；DoD 增加"未接校验的 Query DTO 清单归零" | 不变（P0），范围明确化 —— **批七十四已落地**（`ValidatedQuery` + `api_contract_guard::garde_rules_must_be_executed_at_every_extraction_site` 把"未接校验的 garde DTO 清单"钉成常驻锁：Validated 提取器 / 同函数 `i18n::validate` / 转发目标按形参类型+实参双重对账，三档都不满足即红） |
| **0-7（新增）** | `ValidatedQuery` 基础设施 + 测试（合法/解析失败/校验失败/locale 消息四条路径，对齐 `extract.rs:54-124` 测试范式） | **P0**（0-1 前置）—— **批七十四已落地**（`common/extract.rs::ValidatedQuery`，四条路径各有单测；同时补 `[server].max_uri_bytes` 请求行上限，见 `SECURITY.md` 现存边界表） |
| **1-1 / 1-5** | 执行器落点改为 **`policy::apply(table_key, &mut Select)` helper + Service 查询入口接线**；`base.rs` 零侵入不动；先覆盖 AI/G 涉及的表 | 不变 |
| **1-3** | i18n 同步点修正为 **两份 yml + `MODULE_TITLES`**；审计时间**不得取 claims.exp/iat**（E8）；独立表边界注释为唯一动作（E6） | 不变 |
| **3-9** | 新增**前置 2-6**；登记"PAT scope 可自助创建 `system:*`"为既有边界（E4） | 维持 P0 |
| **2-6（新增）** | `Operator` 访问器扩展（`is_pat()/pat_scopes()`），零行为变更 | **P1** |
| **3-11** | `alarm_status` 无主动推送（E5）→ 接入=加查询维度；**主动推送通道（sys_msg/webhook，禁 sms）为新增拍板项** | 维持 P1，新增拍板子项 |
| **3-2（合规）** | 登记既有边界：PAT scope 自助创建允许 `*`（E4）——收紧属行为变更需拍板 | 不变 |
| **3-3（含 X11）** | CSP 半边已被 `connect-src 'self'` 满足（E7）→ DoD 改为"**保持**同源不被放宽" | 不变 |
| **§7.3 口径表** | 追加：i18n 机制（YAML + `MODULE_TITLES`）与 workflow 2-7 **共用同一张表**（改一处两专题都受影响） | 登记性 |

**批次结构与 P0/P1 总定级不变**；仅修订落点、DoD，并新增 0-7、2-6 两个条目。

### 9.3.1 重排后的批次 0（最终开工序列）

| 顺序 | 编号 | 事项 |
|---|---|---|
| 1 | **0-7** | `ValidatedQuery<T>` 基础设施（0-1 前置，纯新增，零行为变更） |
| 2 | **0-1** | LIKE 参数长度/字符集白名单（derive garde + AI/G 端点接入 `ValidatedQuery`） |
| 3 | **0-2** | `utils/redact.rs` 公共脱敏 API |
| 4 | **0-3** | 列级敏感清单 + VO 断言（依赖 0-2） |
| 5 | **0-6** | `like_escape` 论证注释修正（零行为） |
| 6 | **0-4 / 0-5** | 文档纠错与图谱同步（**已于本轮提前完成**） |

## 9.4 已执行的同步修复（本轮落盘）

1. **`docs/architecture-reservation.md` §1.3 修正**：将"repository::base 具备集中追加 `tenant_id` 的注入点"修正为
   "base.rs 为薄封装、无集中注入点；多租户行级过滤需经**策略 helper + Service 查询入口接线**（见 §3.1）"；
2. **本文件 §9 增补轮** + 顶部摘要行更新（对齐 SSO v4"第五轮增补"模式，不开新文件）；
3. **skill `plan-doc-review-three-rounds` 更新**：新增 FM6（跨专题一致性）、FM7（亲读落地点盘点/引用即验证）。

## 9.5 r2 自检

| # | 自检 | 结果 |
|---|---|---|
| 1 | "从未亲读的落地点"盘点是否穷尽？ | 覆盖 v1–vFinal 引用的后端机制文件 13 个 + 前端 1 个 + locales 目录；低风险未读项（`main.rs` 装配、`utils/ip.rs`、`db/redis.rs`）为通用设施、结论不依赖其细节，登记为"低风险未读"，不作断言 |
| 2 | E1 是否推翻 0-1 的必要性？ | 否——反而**加强**：GET 通道连校验执行器都没有，洞比 v3 判断的更深；0-1 从"补校验"升级为"补校验基础设施（GET 半边）" |
| 3 | E2 是否动摇多租户预留结论？ | 否——结论不变，变的是**实现成本与落点**（从"免费"到"逐入口接线"），预留价值因此更真实 |
| 4 | （当场修正）E4 是否需验证 scope 前缀限制？ | 已补验证：`is_valid_perm_key` 允许 `*` 段且无资源限制（`:295-308`）——前端 PAT 表单是否另有限制登记为待核项，不影响后端事实 |
| 5 | 是否再开新版本文件？ | 否——按福哥指示**更新到 vFinal 文档内**，保持"打开任意一版找到终版"不变量 |

---

# §10 · 增补轮 r3：多租户 × SSO 配合核查 + 第二批未读落地点（2026-09-23 深夜）

> 动机：福哥质询"是否考虑过**多租户和 SSO** 的问题，是否有**兼容性以及配合**等其它遗漏？是否还有**从未亲自读过的落地点**？"
> 本轮盘点 r2 后仍被引用却未亲读的落地点 **9 个**（`jwt/claims.rs`、`idempotency.rs` 主体、`common/error.rs`、`i18n::validate` 函数体、
> `initialize` 的 `sys_menu` 补种、SSO 迁移/Service/Entity 的 `tenant_id`、前端 PAT 表单、`sys_config` 缓存主体、`load-test/`），全部补读。
> **同时纠正 r2 自检 4 遗留的待核项（前端 PAT scope 限制）——结果比预期更严重。**

## 10.1 多租户现状亲读：**预留死列，而非半实现**（F1–F3）

### F1【P0·现状精确化】`sys_oauth_client.tenant_id` 是**纯预留死列**；AI 新表可**照抄该范式**

**亲读三处**：
- `migration/src/m20260922_000001_sso_module.rs:14`："**tenant_id 多租户前向兼容预留（默认 0，本轮不回填存量、不参与过滤）**"；
- `service/sso_service.rs:1281`：创建时**写死** `tenant_id: Set(0)`；
- `entity/sys_oauth_client.rs:10,50-51`：字段注释"预留（默认 0，**本轮不参与查询过滤**）"。

**推论**：
1. 多租户的真实状态 = **无租户上下文、无租户过滤、Claims 无租户字段**——比 vFinal R8 的"前向登记"更明确：**不存在需要兼容的半实现**，AI 策略表是第一批真正带租户语义的表；
2. **`sys_oauth_client` 就是 AI 新表的预留列范式**：`tenant_id 列 + DEFAULT 0 + 注释"预留、不参与过滤"`——`sys_query_policy` / `sys_ai_audit` **照抄**；
3. **顺带发现（skill FM9 实例再现）**：三方言类型**不统一**——SQLite `INTEGER`（迁移 `:155`）vs PG/MySQL `BIGINT`（`:174/:193`）。
   → AI 新表的 `tenant_id` **统一按 BIGINT/`big_integer()`**（SeaORM 类型层），不写方言字面量。

### F2【P0·配合硬约束】租户上下文载体：**Claims 现无 tenant 字段**，AI 执行器必须与"载体决策"解耦

**亲读 `src/jwt/claims.rs:11-40`**：`Claims = sub/username/exp/iat/iss/aud/jti/pwd_ver/pat_scopes`——**无 tenant_id**。
多租户落地时按 `architecture-reservation §1.3` 的路径是"Claims 平缓加入 `tenant_id` 声明"——这是 **JWT 结构变更**：
旧 token 无该字段（serde `#[serde(default)]` 兼容）、PAT 合成 Claims（`auth.rs:187-197`）也要同步加、SSO 合成 Claims 同理。

**vFinal 缺失的硬约束（本轮补入 1-1/1-5 DoD）**：
> **租户上下文只允许从鉴权上下文（Claims/中间件注入）获取，绝不允许出现在 AI 意图 JSON 里。**
> 否则一次提示词注入即可让模型输出 `{"tenant_id": 2}` 直接**跨租户**——策略表里"从哪取租户"必须写死为"鉴权上下文"。

### F3【P1】审计表与策略表的 DDL 预留

`sys_ai_audit`（D3）与 `sys_query_policy`（W2）的 DDL **均预留 `tenant_id BIGINT NOT NULL DEFAULT 0`** + 范式注释；
多租户开启后由"预留"变"强制过滤"（执行器读鉴权上下文）。

## 10.2 SSO × AI 的配合核查（F5 + 两个"无新洞"确认）

### F5【P2·预期管理】SSO/第三方登录自动建号的用户，AI 可见数据≈仅本人

SSO（GitHub/Gitee/企业微信/通用 OIDC）自动创建的平台用户**可能无任何角色** → `resolve_data_scope` 无角色分支"安全失败=仅本人"
（`sys_user_service.rs:726-728`）→ **AI 查询对这类用户几乎无数据可看**。这不是缺陷，是 data_scope 的正确 fail-closed；
但产品预期要写清：**SSO 新用户需先被授予角色，AI 才有用**（进 2-2/3-2 的产品口径）。

### 确认"无新洞"两处

1. **SSO AT 与 AI 通道**：SSO 签发的历史 JWT 型 AT 被业务路由**阻断**（`auth.rs:126-133` `sso:at:` 过渡阻断），不透明 AT 只能调 `/sso/userinfo`
   → 第三方集成想用 AI 数据查询，**唯一通道仍是 PAT**（D4 已闭环，无旁路）；
2. **`[sso]` 配置范式**：vFinal 3-1 的 `[ai]` 已对齐 `[sso]`（enabled 默认 false + 启动强校验），无需再改。

## 10.3 第二批未读落地点核查（F4 / F6–F10）

### F4【P1·幂等修正】幂等中间件主体是 **fail-closed**——头部注释"fail-open"已过时

**亲读 `middleware/idempotency.rs` 主体**：
- 头部注释（`:27`）写"Redis 故障时 fail-open（放行）"；
- **实现（`:162` 区段）**："Redis 故障：**fail-closed 拒绝请求**（与 auth_middleware 保持一致）…返回 503 让客户端重试"。

**注释与行为冲突，以行为为准**（skill FM10-B 的反向实例：注释落后于实现）。
**修正 vFinal-3-6/X7**：
1. fail-closed 下**不会重复执行**（SET 失败未占位，客户端重试重新抢占）→ "结果复用"从"计费必需"**降级为纯 UX 改进**（仍建议做）；
2. **key 卫生范式可直接复用**：长度 ≤128（`IDEMPOTENCY_KEY_MAX_LEN`）+ 字符集白名单（`:48-56`）+ 非 ASCII 400——AI 幂等键照抄；
3. i18n key 范式确认：`error.auth.idempotency_*`（AI 用 `error.ai.*` 对齐）。

### F6【P0·同步点修正】权限键同步是**四处**，不是三处——`initialize` 确有 `sys_menu` 补种

**亲读 `initialize/mod.rs:844-881`**："迁移登记的 sys_menu（页 3560 + 按钮 3561）**不会落到已有库**。此处以等价的**检查-后-插入**补齐"
（先探测表存在 `:849-858`，再 `SELECT COUNT` menu_id=3560，后 `INSERT ... i18n_key ...`）。
**修正 v2-S1 / vFinal 3-14**：权限键落地清单 = **① `PERM_ROUTE_TABLE` ② `migration` 种子 ③ `initialize` 补种 ④ 前端 `v-hasPermi`**（+ 契约测试），
**缺 initialize 补种 = 已有库上菜单永不出现**（与 D1 双写同源，此前三处清单漏了它）。
另：`sys_menu` 有 **`i18n_key` 列**（菜单标题走 key 翻译）——AI 新菜单种子必须带 `i18n_key`，且与前端 i18n 文件同步。

### F7【P0·r2 待核闭环 + 现存缺口候选】PAT scope：前端选项来自用户权限集，**但后端 create 无交集校验**

**亲读两侧**：
- 前端 `patToken.ts:15-18`："我可授予的 scope 选项（**来自当前用户权限集**）"，端点 `/system/user/profile/tokens/scopes`；
- 后端 `create_pat`（`sys_pat_service.rs:140-160`）：格式/数量校验后**直接 `serde_json::to_string(&dto.scopes)` 入库**——**无"scope ⊆ 用户权限集"校验**。

**推论**：
1. **绕过前端直接调 API，可创建 `system:*` / `*:*:*` scope 的 PAT**（端到端，非理论）——**现存缺口候选（与 AI 无关）**，
   直接放大 D4 的 PAT 旁路风险；r2 自检 4 的"待核项"就此闭环，且比预期严重；
2. **处置（遵守铁律，不擅改）**：登记为**待拍板**——收紧为"scope ⊆ 用户当前权限集"是**行为变更**（可能破坏已有合法 PAT）；
   AI 侧补偿不变（via_pat 审计 / per-user 配额 / 响应标识）；
3. 该缺口同时影响 workflow 专题 2-11′ 的前提（其方案假定 scope 可信），**登记进跨专题口径表**。

### F8【P2·0-7 落点精确化】`AppError` 与 `i18n::validate` 的 API 确认

- `common/error.rs` 存在**两组相似构造器**（`:37-65` 与 `:223-272`，`pub struct AppError` 在 `:223`）——0-7 直接用
  **`AppError::bad_request(&crate::tr!(...))`**（`extract.rs:47` 实证可用），不自造错误类型；
- `i18n::validate`（`i18n.rs:133-144`）亲读：约束 `T: garde::Validate<Context = ()>`，zh-CN 走 `garde::i18n::with_i18n(ZhCn, ..)`，
  **闭包内禁止 await（校验是同步纯函数）** → **0-7/0-1 的校验逻辑必须是同步的**（不能在校验里查库/查策略表——
  字符集/长度校验天然满足；`ValidatedQuery` 实现与 `ValidatedJson` 同构）。

### F9【P2·范式】列清单存储：**JSON 数组字符串存 TEXT**

**亲读 `sys_pat_service.rs:152-154`**：`scopes_json = serde_json::to_string(&dto.scopes)` 存 TEXT。
→ **`sys_query_policy` 的 `selectable_columns/filterable_columns/sortable_columns` 照抄：JSON 数组字符串 + TEXT 列**
（避免三方言 JSON 类型差异，与 F1 的类型统一结论一致）。

### F10【P2·落点确认】`load-test/` = `k6-admin-suite.js` + `wrk-auth.lua` + README → 5-9 落点为 **k6 套件加 AI 端点用例**；
`get_config_value_by_key_cached`（`sys_config_service.rs:137-170`）亲读：**fail-open 缓存读（Redis 失败降级 DB）+ None sentinel 防穿透（60s）**
→ 3-1 可行性确认，DoD 补"复用 None sentinel 防穿透"。

## 10.4 r3 优先级修订表（与 §3/§9.3 冲突时以本表为准）

| 编号 | 修订/新增 | 优先级变化 |
|---|---|---|
| **1-1** | DoD 追加三条：① `tenant_id BIGINT NOT NULL DEFAULT 0` 预留列（**照抄 `sys_oauth_client` 范式**，类型统一 BIGINT）；② 列清单字段 = **JSON 数组字符串存 TEXT**（照抄 `scopes_json`）；③ **租户上下文只从鉴权上下文取，绝不进意图 JSON**（F2 硬约束，防提示注入跨租户） | 不变（P0），DoD 扩充 |
| **1-3** | `sys_ai_audit` DDL 同样预留 `tenant_id`（F3）；其保留期**独立于** `sys_l​og.retention_days`（D3/E6 维持） | 不变 |
| **3-14** | 权限键同步从"三处"修正为**四处**：`PERM_ROUTE_TABLE` + `migration` 种子 + **`initialize` 补种**（`:844-881` 范式）+ 前端 `v-hasPermi`；新菜单种子**带 `i18n_key`**（F6） | **升格为 P0 交付清单修正** |
| **3-6** | 幂等中间件实为 **fail-closed**（F4，头部注释过时）→ "结果复用"从计费必需**降级为 UX 改进**（仍建议）；幂等键复用既有 128 长度/字符集白名单 | **降半级**（P1→P2，纯 UX） |
| **3-9** | D4 补强：PAT 越权 scope **端到端可行**（F7）——补偿三项不变；另登记"PAT scope 收紧"为独立拍板项 | 维持 P0 |
| **2-6** | 不变（`Operator` 扩展），补充：PAT 分支 Claims `exp/iat=0` 已在 F8 确认 | 不变 |
| **G1（新增·拍板）** | **PAT scope 收紧为"⊆ 用户当前权限集"**（F7，现存缺口候选，与 AI 无关；影响已有合法 PAT） | **P1·待拍板** |
| **G2（新增）** | 产品口径：SSO/第三方登录自动建号用户**需先授予角色**，AI 才有数据可见（F5） | **P2·登记** |
| **5-9** | 落点确认：k6 套件（`load-test/k6-admin-suite.js`）加 AI 端点用例 | 不变 |
| **3-1** | DoD 补"复用 `get_config_value_by_key_cached` 的 None sentinel 防穿透"（F10） | 不变 |

**批次结构与 P0 总定级不变**。重排后批次 0 不变（0-7→0-1→0-2→0-3→0-6→0-4/0-5）；批次 1 的 1-1/1-3 DoD 扩充；3-6 降为 P2。

## 10.5 r3 自检

| # | 自检 | 结果 |
|---|---|---|
| 1 | "多租户是否被考虑过"的诚实回答 | **部分考虑**：vFinal R8 只做了"tenant_column 前向登记"一句话，**漏了三件事**——① 租户上下文载体（Claims 变更）与 AI 执行器的解耦硬约束（F2）；② 预留列的可照抄范式（F1）；③ 审计表的租户预留（F3）。本轮补齐 |
| 2 | "SSO 是否被考虑过"的诚实回答 | **局部考虑**：vFinal 已对齐 `[sso]` 配置范式与 `CONFIG_ENC_KEY`（X4），但**未核过 SSO AT 阻断对 AI 通道的影响**（本轮确认无旁路）与 **SSO 建号用户的 data_scope 预期**（F5）。补齐 |
| 3 | 未读落地点是否清零？ | 本轮又清 9 个；**剩余低风险未读**：`main.rs` 装配、`utils/ip.rs`、`db/redis.rs`、`utils/captcha.rs`、`sys_msg_service.rs` 全文（仅读过 676-690）——结论均不依赖其内部细节，登记移交 |
| 4 | （当场修正）F7 初稿写"后端无任何 scope 限制"，是否过强？ | **已收敛措辞**：后端限制 = 格式 + 数量上限（`max_per_user`）+ 过期上限；缺的是"scope ⊆ 用户权限集"这一**权限交集**维度——按此表述，不夸大为"无任何限制" |
| 5 | 是否更新文档而非开新文件？ | 是——本节追加于 vFinal 内（对齐 SSO v4"第五轮增补"、本文件 §9 r2 模式）；顶部摘要行同步更新 |
| 6 | skill 是否需要再更新？ | F7 属 FM10-B（轻信注释/前端表现）+ FM2（只查了格式校验就下结论）的复合实例，已有 FM 覆盖；**新增一条实例补充到 FM12-F（PAT scope 端到端）** —— 本轮已完成 |

---

# §11 · 增补轮 r4：未来实体表逐表核查 + 多租户 Phase 2 合流（2026-09-24）

> 动机：福哥质询"深入核查**每个未来需要执行的实体表**，方案是否有遗漏？是否还有优化修复的地方？**是否同时修复了产生影响的地方**？"
> 本轮亲读**范式基准表**（`sys_pat` / `sys_rate_limit` / `sys_oper_log` 实体、`m20260823_000001_sys_pat` / `m20260923_000002_flow_module` 迁移、
> `scheduler/mod.rs` 的 flow job）后逐表定稿。
>
> **⚠️ 本轮最重要的背景变化（并行会话已落地代码，非本方案设想）**：
> ① **多租户 Phase 2 已启动**——`m20260924_000005_user_tenant_id.rs` 给 `sys_user` 加了 `tenant_id BIGINT NOT NULL DEFAULT 0`，
> 且 **`Claims.tid` 已存在**（`jwt/claims.rs:46-49`，"Phase 1 仅打通签发→携带→访问器链路，零行为变更"；
> `generate_token` 已带 `tid` 参数、登录查库带出 `auth_service.rs:853`）、
> **`Operator` 已有 `is_pat()`（`auth.rs:246`）与 `tenant_id()`（`:252-253`）访问器**——
> **vFinal 的 2-6（Operator 扩展）已被并行会话完成**，r3-F2 的"Claims 无 tenant 字段"结论**已过期**；
> ② **workflow 已真实落地**——`m20260923_000002_flow_module.rs` 建了 `sys_flow_task`/`sys_flow_log`（表注释"**永不参与 cleanup_expired_logs**"已实体化）、
> `scheduler` 的 `flow_timeout_scan` 按 **D6 同款范式**落地（`config.flow.timeout_scan_cron`，空=禁用，`mod.rs:458-466`）；
> ③ 迁移注释明言"**Repository 过滤层（按 tid 注入查询条件）仍属 Phase 2 后续（随立项）**"
> → **vFinal 的 `policy::apply` 执行器正是这个过滤层的天然落点，本方案与多租户 Phase 2 在此合流**（见 §11.2）。

## 11.1 未来实体表逐表核查（H1–H7）

### H1【P0·表设计定稿】`sys_query_policy`（策略表）——含一项**关键设计修正**

字段级定稿（模板 = `sys_rate_limit` + `sys_flow_log`，类型对齐三方言）：

```sql
id                BIGINT 主键自增（SQLite INTEGER AUTOINCREMENT / PG BIGSERIAL / MySQL AUTO_INCREMENT）
table_name        VARCHAR(64)  NOT NULL  -- 唯一索引 uk_sys_query_policy_table
display_name      VARCHAR(100) NOT NULL  -- AI 回答/候选列表展示（管理员维护文本）
selectable_columns TEXT       NOT NULL  -- JSON 数组字符串（F9 范式，TEXT 存储避方言差异）
filterable_columns TEXT                  -- JSON 数组字符串
sortable_columns   TEXT                  -- JSON 数组字符串
owner_columns      TEXT                  -- JSON 数组字符串（如 ["dept_id"]，data_scope 行级过滤用）
soft_delete_column VARCHAR(64)           -- NULL=无（启动自检：实体有 del_flag 却未声明 → 拒绝启动）
tenant_column      VARCHAR(64)           -- 预留；多租户开启后必填（照抄 sys_flow_log 的预留列范式）
max_rows           INT          NOT NULL DEFAULT 100
timeout_ms         INT          NOT NULL DEFAULT 5000
mask_policy        TEXT                  -- JSON 数组 [["phonenumber","Phone"],...]（策略引用 utils/redact.rs 的 MaskKind）
allow_subscribe    BOOLEAN      NOT NULL DEFAULT FALSE   -- X1：默认禁止进订阅/定时/webhook
enabled            BOOLEAN      NOT NULL DEFAULT TRUE
description        VARCHAR(500)
tenant_id          BIGINT       NOT NULL DEFAULT 0       -- 预留列（F1 范式）
create_by / create_time / update_by / update_time
```

**关键设计修正（本轮新增，防"策略表自身成为注入源"）**：
> **策略里的 `table_name` 与列名，执行前必须能映射到代码侧注册表与 SeaORM `Column` 枚举**——
> 即维护一张编译期 `TABLE_REGISTRY: table_name → (Entity, Column 解析器, 归属列)`（deny-by-default），
> 策略行只是"数据"，**能力边界由代码注册表决定**；列名无法被该实体的 `Column` 枚举解析 → 加载时拒绝 + 启动自检失败。
> 否则"管理员可配的策略表"就成了第二条注入通路（策略值最终会进查询构造）。

**其余 DoD**：变更失效缓存对齐 `sys_rate_limit`（Redis 删 key + 进程内 10s）；`enabled=false` 行为=该表对所有 AI 查询不可见；
Excel 导出对齐 `sys_rate_limit`（可选）。

### H2【P0·表设计定稿】`sys_ai_audit`（合规审计表）——模板 = `sys_flow_log` + `OperLogRecord`

```sql
audit_id      BIGINT 主键自增
user_id       BIGINT       NOT NULL
via_pat       BOOLEAN      NOT NULL DEFAULT FALSE   -- E8：取 operator.is_pat()（已存在）
nl_hash       CHAR(64)     NOT NULL                 -- SHA-256(原始 NL)，关联意图缓存、不存原文
nl_redacted   VARCHAR(2000)                         -- 脱敏后原文（0-2 的 redact 输出；超长截断）
intent_json   TEXT                                  -- 意图 JSON（≥8KB 无截断；TEXT 三方言均 ≥64KB）
tables_hit    TEXT                                  -- JSON 数组
columns_hit   TEXT                                  -- JSON 数组
rows_returned INT
cost_time     INT
tokens_in     INT            NULL                   -- G 阶段（零 LLM）为 NULL
tokens_out    INT            NULL
decision      VARCHAR(24)   NOT NULL   -- allowed / denied_scope / denied_policy / denied_budget /
                                       -- denied_ratelimit / denied_injection / denied_egress /
                                       -- pending_confirm / confirmed（H 人在回路）
denied_reason VARCHAR(200)
tenant_id     BIGINT        NOT NULL DEFAULT 0       -- F3 预留
create_time   DATETIME/TIMESTAMP
```

索引：`idx(user_id, create_time)`、`idx(decision, create_time)`、`idx(create_time)`（清理扫描用）；无物理外键（对齐全仓范式）。
**保留期（修正 D3——"不纳入"≠"永不清理"）**：
- **不适用** `sys_log.retention_days`（对齐 `sys_flow_log` 的边界注释范式，代码内显式写明"本表不适用 sys_log 域清理"）；
- **自身保留期**：`sys.ai.audit.retention_days`（`sys_config`，默认 365）+ **独立内置清理 job**
  （照抄 D6 范式：`config.ai.audit_cleanup_cron`，**默认给值**每日一次，空=禁用——与 flow_timeout_scan 同款双开关）。
  理由：合规审计量大（V4-E8 已警示备份窗口），"完全不清理"会让 5-3 的备份窗口问题随时间恶化；
  workflow 的 `sys_flow_log` 选"永不清理"是因为它是审批**凭证**（量小），AI 审计是**行为日志**（量大）——两类边界不同，各自注释写明。

### H3【P0·范围缩小】`sys_oper_log` —— **零 DDL**（删除 vFinal 1-3 的"加 extra 列"分支）

**亲读 `entity/sys_oper_log.rs:21-52`**：现有列
`oper_id/title/business_type/method/request_method/operator_type/oper_name/dept_name/oper_url/oper_ip/oper_location/
oper_param/oper_before/oper_diff/json_result/status/error_msg/oper_time/cost_time` ——
**足以承载"常规 AI 查询"审计**（title=AI 模块名、oper_url=`/system/ai/query`、oper_param=脱敏 NL≤2000、json_result=结果摘要、status、cost_time）。
**定案**：常规审计**不新增任何列**（`sys_oper_log` 零侵入）；意图 JSON/命中表列/token/decision → 全进 H2 的 `sys_ai_audit`。
→ **1-3 范围缩小**：删除"oper_log 加 extra/业务类型列"分支；oper_log 侧仅剩 **`MODULE_TITLES`（i18n.rs:149）+ 两份 yml** 的标题分支同步（E3，与 workflow 2-7 同款"同提交"纪律）。

### H4【P1·菜单种子范式更新】`sys_menu` —— 号段与 i18n_key

**亲读 `m20260923_000002_flow_module.rs:12,85-103`**：菜单号段约定"**全新号段（当前最大 XXXX）**"、**`i18n_key` 必填**、
列清单全量写法（menu_id/menu_name/parent_id/order_num/path/component/route_name/menu_type/perms/icon/…/i18n_key）。
**修正 vFinal 3-14/H4**：flow 已占 **3600 段** → **AI 菜单取 3700 段**（新目录 `M` + 子页 `C` + 按钮 `F`，perms=`system:ai:*`）；
G 阶段 Copilot 若为全局面板（无独立页面），则仅按钮 `F` 级 seed 挂既有父菜单——**父菜单选择与号段=小拍板项**（建议 3700 段新目录，对齐 flow）。
**四处同步清单维持**（PERM_ROUTE_TABLE / migration / initialize 补种 / 前端 v-hasPermi），种子行**必须带 `i18n_key`**。

### H5【P2】`sys_config` 行（3-1 运行时开关）——键清单与默认值语义

`sys.ai.enabled`（**代码默认 false**——缺行即关，不得靠"缺行=开"）、`sys.ai.daily_budget_tokens`、
`sys.ai.audit.retention_days`（365）、`sys.ai.alarm.deny_rate_threshold` 等。
`get_config_value_by_key_cached` 的 **None sentinel 防穿透**（60s）已由既有实现覆盖（F10）——AI 键直接受益。

### H6【P2】`sys_rate_limit` 行（3-5）——`route_pattern` 精确匹配一条 `/system/ai/query`（`rate_limit.rs:174` 精确匹配 + `*` 兜底）；
entity 范式 = `id/route_pattern/capacity/refill_per_second/enabled(bool)/description`（`sys_rate_limit.rs:27-54`）。

### H7【P2·建表必读】三方言 DDL 差异清单（AI 建表迁移的 checklist）

| 项 | SQLite | PostgreSQL | MySQL | 范式出处 |
|---|---|---|---|---|
| 自增主键 | `INTEGER PRIMARY KEY AUTOINCREMENT` | `BIGSERIAL` | `BIGINT AUTO_INCREMENT` | `flow_module:358-384` |
| 时间列 | `DATETIME` | `TIMESTAMP` | `DATETIME` | 同上 |
| JSON 列清单 | `TEXT` | `TEXT` | `TEXT` | `scopes_json`（sys_pat）/`redirect_uris`（sso） |
| tenant 预留 | `BIGINT NOT NULL DEFAULT 0` | 同左 | 同左 | `flow_module`/`sso_module`（**统一 BIGINT**，勿重蹈 sso 的 INTEGER/BIGINT 混用） |
| 幂等写 | `INSERT OR IGNORE` | `ON CONFLICT DO NOTHING` | `INSERT IGNORE` | `sys_notice_read.rs:55-62` |
| 迁移骨架 | `is_sqlite(manager)/is_postgres(manager)` 分支 helper | | | `flow_module` 实证 |
| 双写 | `migration` + `initialize`（D1） | | | `sys_pat` 双证据 |

### H8【P2·Redis 键设计】（补此前缺失的键清单）

| 键 | 内容 | TTL | 防 PII 规则 |
|---|---|---|---|
| `ai:intent:{sha256(nl)}` | 意图 JSON | 24h | **仅缓存"无自由文本过滤值"的意图**（含自由值的意图不入缓存——防 Redis 成为 PII 聚集地，与 X8 同理）；键为 hash 不存原文 |
| `ai:budget:{user_id}:{yyyyMMdd}` | token 计数 | 48h | 计数器无 PII |
| `ai:rows:{user_id}:{yyyyMMdd}` | 行数计数（W10） | 48h | 同上 |
| `ai:egress:{yyyy}` | 出境人数累计 | 400d | 计数器 |
对齐既有前缀风格（`config:` / `idempotency:` / `rate_limit:config:` / `blacklist:`）。

## 11.2 两专题合流声明：`policy::apply` = AI 策略执行器 ∩ 多租户 Phase 2 过滤层

迁移注释（`m20260924_000005`）明言"**Repository 过滤层（按 tid 注入查询条件）仍属 Phase 2 后续（随立项）**"。
vFinal 的 `policy::apply(table_key, &mut Select)`（§9-E2 修正后的落点）**恰好就是这个过滤层的实现位置**——
把签名升级为 **`policy::apply(ctx, table_key, &mut Select)`**（`ctx` 含 `operator.tenant_id()`、operator 角色/data_scope 上下文）后：
- **AI 侧**获得：列/行策略、脱敏、软删、租户过滤；
- **多租户侧**获得：Phase 2 的"Repository 过滤层"第一步（对已登记策略的表强制 `tenant_id = ctx.tid`）；
- **workflow 侧**关联：其 2-5 管理视图的手写 data_scope 后续也应接 `ctx.tid`（登记跨专题口径表）。

→ **1-1 的定位从"AI 的前置"升格为"AI ∩ 多租户的共享基础设施"**——这解释了为什么它值得在 AI 立项前做。
**同时新增一条硬约束**（承接 F2）：`ctx.tid` 只来自 `Operator::tenant_id()`（Claims），**永不接受意图/请求参数**。

## 11.3 r4 优先级修订表（与 §3/§9.3/§10.4 冲突时以本表为准）

| 编号 | 修订/新增 | 变化 |
|---|---|---|
| **1-1** | 字段级定稿（H1）+ **TABLE_REGISTRY deny-by-default**（列名必须映射 SeaORM Column）+ 定位升格为"AI ∩ 多租户共享过滤层"（§11.2）+ flag 用 bool（对齐 `sys_rate_limit`） | **P0，定稿** |
| **1-3** | **范围缩小**：`sys_oper_log` **零 DDL**（H3）；结构化字段全进 `sys_ai_audit`（H2）；oper_log 侧仅剩 MODULE_TITLES + yml 同步 | **P0，范围缩小** |
| **1-4（新增）** | `sys_ai_audit` 建表（H2 字段级定稿）+ **独立保留期 job**（`sys.ai.audit.retention_days` 默认 365 + `ai.audit_cleanup_cron` 默认给值）——**修正 D3 的"不纳入=永不清理"歧义** | **P0**（原 1-3 拆分） |
| **2-6** | **状态改为「已被并行会话完成」**：`Operator::is_pat()`（auth.rs:246）与 `tenant_id()`（:252）均已存在 | **DONE** |
| **3-9** | via_pat 判定落点 = 现成的 `operator.is_pat()`（零新增）；PAT 请求 `tid=0`（随用户，PAT 无 tid 列——`auth.rs:197-199`）登记为已知语义 | 维持 P0，落点现成 |
| **3-14** | 菜单号段 **3700 段**（flow 已占 3600）+ 种子行**必带 `i18n_key`**（H4）；父菜单/号段=小拍板 | 维持 P0，细化 |
| **3-7** | 意图缓存防 PII 规则（H8）：**仅缓存无自由文本过滤值的意图** | 维持 P1，DoD 扩充 |
| **5-3** | 备份窗口评估对象明确为 `sys_ai_audit`（H2 保留期 job 落地后复测） | 不变 |
| **跨专题口径表** | 追加：① `policy::apply` = 多租户 Phase 2 过滤层落点（迁移注释"随立项"）；② workflow 2-5 管理视图后续接 `ctx.tid`；③ `sys_flow_log`"永不清理"与 AI 表"独立保留期"**边界不同的理由**已各自注释 | 登记性 |
| **待拍板清单** | 追加第 10 项：AI 菜单号段/父菜单（建议 3700 段新目录，H4） | 累计 10 项 |

## 11.4 r4 自检

| # | 自检 | 结果 |
|---|---|---|
| 1 | "每个未来实体表"是否全覆盖？ | 覆盖：`sys_query_policy`（H1）、`sys_ai_audit`（H2）、`sys_oper_log` 扩展（H3，结论=零 DDL）、`sys_menu` 种子（H4）、`sys_config` 行（H5）、`sys_rate_limit` 行（H6）、Redis 键（H8）；**明确不建表**：意图缓存（Redis）、预算/配额（Redis）、`sys_job`（AI 任务走 config-cron 内置路径，D6） |
| 2 | r3 的 F1/F2 结论是否被本轮推翻？ | **部分推翻并已修正**：F2"Claims 无 tenant 字段"已过期（并行会话已加 `Claims.tid`，Phase 1 打通）——硬约束不变（上下文取自鉴权），但落点从"未来设计"变为"现成 API"；F1 的"预留列范式"被 `sys_flow_log` 进一步实证（它也带 tenant_id） |
| 3 | 并行会话改动是否已被同步进方案？ | 是：2-6 标 DONE、3-9 落点改现成 API、1-1 升格为两专题合流点、D6 范式获 flow 实例佐证 |
| 4 | （当场修正）H2 保留期初稿写"不纳入任何清理"，是否重蹈"无限增长"？ | **是，已修正**：改为"不适用 `sys_log.retention_days` + 自身独立保留期（365 默认）+ 独立清理 job"，并写明与 `sys_flow_log`"永不清理"的**边界差异理由**（凭证 vs 行为日志） |
| 5 | 是否同步修复了受影响文档？ | 是：`architecture-reservation.md` §1.3 上轮已修正 base.rs 结论，本轮其"预留点"部分与 §3.2 的 Claims 描述已由并行会话的 tid 落地**自然满足**（无需再改）；本文件 §11 为本轮全部落盘 |
| 6 | 本轮是否动代码？ | 否——只读范式与写文档；`migration/` 与 `scheduler/` 的活跃改动全部来自并行会话（`m20260924_*` 系列），按冲突纪律只引用不修改 |
