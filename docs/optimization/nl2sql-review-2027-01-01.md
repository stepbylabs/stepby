# NL2SQL 现状复核、定位判断与增强优先级（b697，2027-01-01）

> 范围：只做代码/文档证据复核与优先级重排，不改业务代码；结论同步 `message-queue-roadmap-2026-12-25.md`、主台账 §106。核验基线：root `30c6c21`、stepby-axum `52d709b`、stepby-vue `bde055a6`；`cargo test --offline --lib ai::` **44 passed / 0 failed**（`_logs/b697_ai_tests.log`）。

## §1 结论先行

1. **之前确实已经实施过**，而且不是原型：后端 7 个模块、11 个 HTTP 操作、`sys_ai_config` 热配置与密钥密封、租户能力位 `ai.copilot`、角色权限 `ai:chat`/`monitor:aiHistory:list`/`system:aiConfig:edit`、SQL 安全守卫、跨租户隔离、问数历史（本人/管理视图/导出/重放/窗口清理/删除用户清理）、token 用量留痕、并发背压、前端 AI 面板/配置页/历史管理页均已落地，并有 44 条 `ai::` 单元测试与配置/历史/开关集成测试。
2. **路线图把 R6 写成“暂缓/无代码”是陈旧口径**：`all-topics-open-items-2026-09-26.md` §5 记录的“不走 NL2SQL”是 2026-09-26 的时点决定；后续已按 v4.1（`sys.ai.*` 热配置、`ai.copilot`、AI-01/AI-02）实现，README 也早已对外列出“AI 助手/NL2SQL”。2026-10-05 的 `link-audit-2026-10-05.md` 已指出“旧记录称 0 code，实际后端+前端+配置+历史均已完成”，但 MQ 路线图一直沿用旧结论未同步。本轮将该条从“暂缓/未立项”改为“**已实现、默认关闭，待安全硬化与验收**”。
3. **按项目定位不应砍掉，而应保留并增强**：stepby 的定位是“大而全、能力全备、默认安全、开源用户自选配置”。NL2SQL 符合该定位，且当前实现已经做到默认关闭、三层开关、OpenAI 兼容可插拔 provider、受控只读执行与守卫、历史与审计——这正是“平台 config → 租户能力位 → 角色授权”三层收敛的样例。结论是**保留、加固、补验收后再推广**，不是“重新立项从零实施”，也不是删除。
4. **但当前只适合“受信任管理员/极小范围试用”，不宜直接作为普通租户用户的生产级问数能力放量**：审计发现 3 个真实安全缺口——未接入 DP-01 行级数据权限、无敏感列防护（默认白名单含 `sys_user`/`sys_config` 等）、未统一软删过滤；另缺配额/成本治理、语义层准确率增强、多轮/图表等体验增强。建议把 **R6-S 安全硬化列为下一项本机可执行的 P1**，与业务方前置的 E2b 并行推进。

## §2 已落地事实（可核验）

| 能力 | 现状与代码证据 | 验证/边界 |
| --- | --- | --- |
| 后端编排 | `src/ai/{mod,handler,service,provider,sql_guard,config_service,gate}.rs`；`POST /ai/chat`、`GET /ai/tables`、`POST /ai/replay`、`GET/DELETE /system/ai/history*`、`GET/PUT /system/aiConfig`、`POST /system/aiConfig/test` 共 11 个操作（`router/ai_router.rs`、`middleware/permission.rs:390-392,568-588`） | `cargo test --lib ai::` 44 passed；集成测试 `ai_config.rs`、`ai_history_http.rs`、`switch_states.rs`、`switch_modes.rs`、`egress_audit.rs` 覆盖三层开关/历史/租户隔离/外带审计 |
| 三层开关与菜单 | `[ai].enabled=false` 默认关闭；租户能力位 `ai.copilot`；角色权限 `ai:chat`；平台专属配置权限 `system:aiConfig:edit`；菜单 4100「AI助手」`ai/panel/index`，不默认发 `common` 角色；管理历史菜单由 `monitor:aiHistory:list` 管控 | 三层任一层关闭均 fail-closed 403/菜单剪除；配置页平台专属不受 `management` 模式影响 |
| LLM 接入 | `AiProvider` trait + `OpenAiCompatibleProvider`（OpenAI/DeepSeek/Ollama/vLLM 等 OpenAI 兼容端点）；`sys.ai.*` 运行时键热覆盖 `config.toml [ai]`；`api_key` 密封存储、回显掩码；配置页有草稿测试连接 | 仅 OpenAI 兼容协议；未接 Anthropic/Gemini 原生协议（非阻塞） |
| SQL 受控执行 | `sql_guard.rs`：只允许顶层单条 `SELECT`；禁 DML/DDL/多语句/注释绕过/子查询/UNION/OR/危险函数；FROM/JOIN 每个表必须在 `[ai].allowed_tables`；租户调用者每表必须有独立 `<别名>.tenant_id = 本租户` 谓词；LIMIT 缺省追加、超界改写；`execute_rows` 有 `timeout_secs` 执行预算；`ai/gate.rs` 并发闸满 429 + `Retry-After` | 守卫是文本级、表级，**不做列级/行级数据权限**；详见 §3 |
| 配置默认值 | `settings.rs:5851-5961`：`enabled=false`、`max_rows=100`、`timeout_secs=30`、`max_concurrency=4`（启动只读）、`history_max_per_user=500`、`allowed_tables` 默认 12 表（含 `sys_user`/`sys_dept`/`sys_role`/`sys_post`/`sys_config`/`sys_dict_type`/`sys_dict_data`/`sys_notice`/`sys_job`/`sys_logininfor`/`sys_oper_log`/`sys_tenant`） | 默认表清单包含敏感表，构成 §3 的列泄露面 |
| 历史与审计 | `ai_chat_history` 记录问题、SQL、表、列、行数、耗时、成败、错误、prompt/completion/total tokens；每用户滑动窗口 500 条（写入裁剪 + 每日清理存量收敛）；本人分页/删除/重放（重放重新过 guard 且仅本人可见）；管理/平台分页与 Excel 导出（`monitor:aiHistory:list`，受 `EXPORT_MAX_ROWS` 截断提示 + egress 外带审计）；删除用户时 `purge_user_history` 清理 | 历史不存结果集，靠 SQL 重放；管理导出有审计，用户端结果 CSV 为前端内存导出 |
| 前端 | `views/ai/panel/index.vue`（快捷模板、白名单表/列查看、SQL 与表来源展示、结果表、`rowCount`/token 用量、前端 CSV 导出含公式注入转义、本人历史加载/空态/陈旧提示/重放/删除/互斥闸）；`views/system/aiConfig/index.vue`（配置/脱敏回显/草稿测试）；`views/monitor/aiHistory/index.vue`（管理视图） | 已有 `aiConfigPage.test.ts`、`aiHistoryPage.test.ts` 等；本轮未改前端、未重跑 vitest |
| 横切接线 | 敏感限流表含 `/system/ai/history/admin/export`；导出闸/资源闸；出站审计 `AiHistoryExport`；用户注销/删除数据面清理；`tenant.rs` 平台专属前缀 `system:aiConfig:`；操作日志脱敏 | 与既有权限/租户/审计/导出框架同源，不另起一套 |

## §3 现状缺口与影响面（按风险排序）

| 编号 | 缺口与证据 | 影响 | 建议方案（供 R6-S/U/Q/X 编号引用） |
| --- | --- | --- | --- |
| G1 | **未接入 DP-01 行级数据权限**：`AiService::chat(question, caller_tid)` 只接收租户 ID，`replay` 只校验 `tenant_id/user_id`；`src/ai` 全模块不引用 `DataRuleService`/`sys_data_rule`/`sys_role_data_rule`。租户调用者 SQL 只被要求带 `tenant_id = 本租户`，同租户内按角色配置的部门/本人/自定义数据范围完全未生效 | 拥有 `ai:chat` 的受限角色可绕过角色数据范围读取同租户全量行（如普通员工问出全公司用户/操作日志），与 admin 列表/导出的数据可见性不一致 | **R6-S2**：`chat/replay` 接收 `Operator` 构造 `DataRuleContext`（tenant/user/dept/dept_children），按表取应用到当前角色的 DP-01 规则（多角色 OR 合并），在生成 SQL 校验/执行前注入或校验等价的布尔谓词；无规则保持 opt-in 现状；用真实多角色/多部门集成测试证明结果集与数据权限一致 |
| G2 | **无敏感列/列级防护**：`build_schema` 返回白名单表的全部列；`sql_guard` 只校验表不校验列；`execute_rows` 原样返回单元格；默认 `allowed_tables` 含 `sys_user`（`password` 列）、`sys_config`（`config_value` 列）、`sys_logininfor`/`sys_oper_log` 等 | 任意有 `ai:chat` 的用户可让 LLM 生成 `SELECT password ... FROM sys_user WHERE tenant_id = ...` 或读取 `sys_config.config_value`（配置明文/敏感值）整批返回，存在凭据/配置泄露风险 | **R6-S1**：敏感列清单单一事实源（列名/模式 + 表级策略）用于 ① schema 构建时剔除或脱敏列描述；② `sql_guard` 拒绝显式引用敏感列/别名/通配 `*`（表含敏感列时要求显式安全列或白名单视图）；③ `execute_rows` 输出前兜底脱敏；同步收紧默认 `allowed_tables`（敏感表移出默认或改为显式配置） |
| G3 | **未统一软删过滤**：守卫与系统提示均不注入/校验 `del_flag = '0'`（`sys_*` 为 `'0'` 有效、`'2'` 软删；`flow_*`/`report_dataset` 为 `'1'`），已软删用户/部门等仍可被查出 | 已删除数据（个人信息、历史记录）通过 NL2SQL 重新暴露，语义上也与后台列表不一致 | **R6-S3**：给白名单表增加表级“默认过滤谓词”元数据（软删条件、租户条件同源），提示词要求并由守卫校验每个表引用带有效谓词；与 G1 的规则注入共用同一条件组合器 |
| G4 | **成本/配额治理只有并发闸与 token 观测**：无每用户/每租户每日请求数或 token 预算，无 Prometheus AI 指标/超限告警；只有进程级 `max_concurrency=4` + 全局限流 | 恶意或误用用户可持续消耗 LLM 费用；租户管理员无法定位用量/失败率 | **R6-Q**：按租户/用户日配额（请求数 + token 估算/实耗）与 429 可读错误；Prometheus `stepby_ai_requests_total{outcome}`、token/latency 指标；配置/租户能力位约束与超限告警；历史页增加用量统计聚合 |
| G5 | **问数准确率缺语义层**：prompt 只有表名/列名/类型，无列注释、字典标签、业务术语、示例问法/SQL；前端只有 3 条 i18n 快捷模板；没有失败后自动修复重试 | 对 status 枚举、业务指标口径、跨表关系容易生成错误 SQL，用户反复重问消耗 token | **R6-U**：从 schema 注释/`sys_dict_data` 自动生成语义描述；支持配置业务术语/指标口径/few-shot 示例（`sys.ai` 配置或白名单表注释）；可选一次“守卫错误反馈给 LLM 重写”的受控重试；模板服务端下发/可配置 |
| G6 | **体验与协议增强**：单轮问答（历史不作为上下文）、无流式输出、无图表联动、无收藏查询/模板管理；仅 OpenAI 兼容协议 | 复杂追问体验一般；对超时敏感场景等待时间长 | **R6-X（P3）**：多轮会话上下文（可选开关、带历史裁剪/显式清空）、SSE 流式（沿用并发许可至结束）、结果图表自动推荐/切换、常用问题收藏；`R6-P`：按需增加 Anthropic/Gemini 原生 provider（保持 trait，OpenAI 兼容已覆盖大多数场景，非急需） |
| G7 | **真实 LLM 端到端验收缺失**：仓库内有 44 条单元测试与大量集成测试，但默认 CI 无真实模型端点，`ai::chat` 的真链路（真实 LLM 返回→提取 SQL→守卫→三库执行→前端渲染）只在测试替身/关闭态路径验证 | “代码可编译、守卫与历史测过”不等于“真实模型输出可用”；上线前仍需一次真实 provider 冒烟 | 列入 R6-S/U 完成后的验收门：用业务方提供或本机真实 OpenAI 兼容端点（如本机 Ollama/vLLM）跑真实问数冒烟；没有凭据时不伪造通过，按 E2b 外部前置登记 |

## §4 对其它模块/链路的影响

- **租户与能力位**：`ai.copilot` 已在 governance 注册与租户菜单剪除中；`system:aiConfig:` 属平台专属前缀；开启 AI 不会自动给 `common` 角色授予 `ai:chat`，需管理员显式授权。R6-S 改动必须继续保证 `tenant_id` 与 `sys_data_rule` 同源。
- **权限与路由**：11 个操作全部登记 `PERM_ROUTE_TABLE` 与 OpenAPI；R6-S/Q 若新增配置项或端点需同步 `PERM_ROUTE_TABLE`、敏感限流表、OpenAPI 文档出口、`config.toml.example`/`config_parity_scan.py`，并跑文档守卫。
- **数据与隐私**：与 `sys_data_rule`（DP-01）、`sys_dict_data`、用户匿名化/清理、回收站软删口径、敏感数据脱敏（`utils/masking`/`common/redact`）交叉；当前 G1–G3 正是这些既有子系统未与 AI 查询面对齐的缺口。修复后需覆盖同租户跨部门、软删行、敏感列不返回、导出文件不带敏感列。
- **审计与合规**：`ai_chat_history` 保存提问与 SQL（可能含人名/订单号/敏感业务语义），已有窗口 500、用户删除清理、管理导出外带审计；若 R6-U 加入术语/示例配置或 R6-X 加入结果缓存，需继续沿用同事务/脱敏/保留期口径，不新增无清理的留存面。
- **资源与稳定性**：`ai/gate.rs` 并发闸按进程级启动只读（对齐 AGENTS A.2/C.7，不与 `sys.ai.*` 热配置混用）；R6-Q 日配额是另一维度，必须与并发闸叠加而非替代；LLM 出站沿用 `common/outbound_client` 超时/错误脱敏与 egress 审计；SSE 若实现，许可需持有到流结束、客户端断开时释放。
- **前端与配置中心**：配置页、AI 面板、历史管理页共用 `request.ts` 拦截器/权限指令/CSV 安全工具与双语文案；增强面板功能需同步 zh-CN/en-US 与权限指令，避免出现未授权可见入口。

## §5 应用与增强落地清单（重排后）

| 编号 | 项目 | 优先级 | 前置/阻塞 | 体量 | 可验证性 | 价值 |
| --- | --- | --- | --- | --- | --- | --- |
| R6-S | NL2SQL 安全硬化：S1 敏感列与默认白名单、S2 接入 DP-01 数据权限、S3 软删过滤 | **P1（下一项本机可执行）** | 无外部凭据；需设计 SQL 谓词注入/校验（可与 G1/G3 共用条件组合器） | M–L | 本地集成测试（多角色/多部门/软删/敏感列）+ 真实 SQLite/MySQL/PG 守卫单测 + 前端回归 | 堵住真实越权与敏感列泄露，使 NL2SQL 从“受信任管理员试用”达到“可对租户授权” |
| E2b | 微信/企微/飞书/钉钉企业租户凭据、真实企业 IdP、5–10 名试点用户验收 | **P1（业务方外部前置）** | 需业务方提供凭据/扫码/开发者后台，禁止 mock/公共 demo 冒充 | L | 凭据到位后按 b696 口径真实联调 | 上线阻塞项 |
| R6-U | 语义层与准确率增强：schema 注释/字典/术语/示例、受控一次重试、可配置模板 | P2 | 依赖 R6-S 的 schema/策略结构；真实 LLM 冒烟需 OpenAI 兼容端点 | M | 单测（prompt 构建/字典注入/重试边界）+ 真实端点冒烟 | 直接提升问数准确率与可解释性，开源用户可配业务术语 |
| R6-Q | 配额与成本治理：租户/用户日配额、token/延迟/失败率指标、告警、历史用量统计 | P2 | 需复用 SharedStore/占位与配置中心；与并发闸叠加 | M | 集成测试（429/配额重置/租户隔离）+ `/metrics` 渲染断言 | 控制 LLM 费用与滥用，补齐运营可观测 |
| E3 | 云托管 Redis CA 真实环境 | P2（外部云凭据） | 需云 Redis 实例/CA | S | 云环境真实联调；本机 Sentinel/Cluster/TLS 已闭环 | 关闭多主机外部环境验证边界 |
| R4 | 云 KMS SDK 原生 provider | P3（外部云凭据） | 云凭据/依赖许可 | M | 云环境真实联调 | 可选密钥托管路径（env/file/vault 已可用） |
| R6-X | 多轮上下文、SSE 流式、结果图表/收藏查询 | P3（体验型） | 需先完成 R6-S/Q，避免在未加固的数据面上扩大使用面 | M–L | 前端 vitest + 真实浏览器 + 流式取消/许可回归 | 提升复杂分析与交互体验 |
| R6-P | Anthropic/Gemini 等原生 provider | P3（按需） | 按用户实际模型供应商需求；OpenAI 兼容已覆盖主流 | S–M | 各 provider 真实端点联调 | 多模型选择 |
| R3 | ABAC/OPA 策略引擎 | P3（需产品立项） | 侵入全鉴权链，当前无明确需求；与 DP-01 是不同层级（R6-S 先复用既有 DP-01，不等同 ABAC） | L | 需策略模型评审 | 长期扩展 |
| R5 | 高级 BPMN / BI 分析子系统 | P3（XL，独立立项） | 全新子系统 | XL | 分阶段立项 | 长期扩展 |

## §6 重排后的综合优先级（替换旧清单）

1. **R6-S**（本机可执行 P1）：先收紧默认白名单/敏感列（S1）与软删过滤（S3），再接 DP-01 数据权限（S2）。理由：这是当前唯一“已实现功能中的真实安全缺口”，默认关闭只降低了暴露面，不消除开启后的越权可能；且风险/改动面小于 E3 云 CA、R4 KMS。
2. **E2b**（业务方外部前置 P1，可并行）：材料到位即执行；未到位不得伪造。
3. **R6-U + R6-Q**（P2，本机可执行，可并行）：安全硬化后补准确率与成本治理；两者互不阻塞，建议同批或相邻轮次。
4. **E3 云托管 Redis CA**（外部云凭据 P2）→ **R4 云 KMS**（外部云凭据 P3）→ **R6-X / R6-P**（体验与 provider 扩展 P3）。
5. **R3 ABAC/OPA**（需产品立项 P3）→ **R5 BPMN/BI**（XL 独立立项 P3）。
6. **R6 不再是“暂缓/不排期”**：旧口径作废；当前状态改为“已实现（默认关闭）/ 安全硬化与验收进行中”。

按旧列表的变化：原 `E2b → E3 → R4 → R3 → R5 → R6 暂缓` 中，R6 从末位“暂缓”拆成可执行的 R6-S/U/Q/X/P，并把 **R6-S 提前到本机可执行队列第 1 位**；E2b 仍为 P1 但受业务方外部前置可与 R6-S 并行；其余外部凭据/立项项顺延。

## §7 验证与未覆盖边界

- 已复核代码与文档：`stepby-axum/src/ai/*`、`settings.rs`、`router/ai_router.rs`、`middleware/permission.rs`、`initialize/menu.rs`、`initialize/rate_limit.rs`、`common/tenant.rs`、`stepby-vue/src/views/ai/panel/index.vue`、`views/system/aiConfig`、`views/monitor/aiHistory`、`README.md`、`docs/optimization/message-queue-roadmap-2026-12-25.md`、`docs/optimization/link-audit-2026-10-05.md`、`docs/optimization/all-topics-open-items-2026-09-26.md`。
- 实际运行：`cargo test --offline --lib ai::` → **44 passed / 0 failed**（日志 `_logs/b697_ai_tests.log`）；本轮为文档分析轮，未修改业务代码、未重跑后端全量/前端 vitest/真实 LLM 冒烟。
- 未冒充完成：G1–G3 是待 R6-S 修复的真实缺口，G4–G6 是增强项，G7 需真实 provider 凭据或本机 OpenAI 兼容服务后验收；E2b 仍需业务方凭据。
