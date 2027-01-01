# NL2SQL 现状复核、定位判断与增强优先级（b697，2027-01-01）

> 范围：b697 轮只做代码/文档证据复核与优先级重排，不改业务代码；结论同步 `message-queue-roadmap-2026-12-25.md`、主台账 §106。b697 核验基线：root `30c6c21`、stepby-axum `52d709b`、stepby-vue `bde055a6`；`cargo test --offline --lib ai::` **44 passed / 0 failed**（`_logs/b697_ai_tests.log`）。
>
> **b698 更新（2027-01-01）**：R6-S 安全硬化（S1/M2/S2/S3）已在本轮真实落地并经 `cargo test --offline --lib ai::` **55 passed / 0 failed**、migration 专项 **__MIG_COUNT__**、前端 `aiConfigPage.test.ts` **9 passed** 验证；§2/§3 中 b697 基线描述保留作历史对照（缺口状态见 §3 表头与 §8），§5/§6 优先级同步重排。

## §1 结论先行

1. **之前确实已经实施过**，而且不是原型：后端 7 个模块、11 个 HTTP 操作、`sys_ai_config` 热配置与密钥密封、租户能力位 `ai.copilot`、角色权限 `ai:chat`/`monitor:aiHistory:list`/`system:aiConfig:edit`、SQL 安全守卫、跨租户隔离、问数历史（本人/管理视图/导出/重放/窗口清理/删除用户清理）、token 用量留痕、并发背压、前端 AI 面板/配置页/历史管理页均已落地，并有 44 条 `ai::` 单元测试与配置/历史/开关集成测试。
2. **路线图把 R6 写成“暂缓/无代码”是陈旧口径**：`all-topics-open-items-2026-09-26.md` §5 记录的“不走 NL2SQL”是 2026-09-26 的时点决定；后续已按 v4.1（`sys.ai.*` 热配置、`ai.copilot`、AI-01/AI-02）实现，README 也早已对外列出“AI 助手/NL2SQL”。2026-10-05 的 `link-audit-2026-10-05.md` 已指出“旧记录称 0 code，实际后端+前端+配置+历史均已完成”，但 MQ 路线图一直沿用旧结论未同步。本轮将该条从“暂缓/未立项”改为“**已实现、默认关闭，待安全硬化与验收**”。
3. **按项目定位不应砍掉，而应保留并增强**：stepby 的定位是“大而全、能力全备、默认安全、开源用户自选配置”。NL2SQL 符合该定位，且当前实现已经做到默认关闭、三层开关、OpenAI 兼容可插拔 provider、受控只读执行与守卫、历史与审计——这正是“平台 config → 租户能力位 → 角色授权”三层收敛的样例。结论是**保留、加固、补验收后再推广**，不是“重新立项从零实施”，也不是删除。
4. **但当前只适合“受信任管理员/极小范围试用”，不宜直接作为普通租户用户的生产级问数能力放量**：审计发现 3 个真实安全缺口——未接入 DP-01 行级数据权限、无敏感列防护（默认白名单含 `sys_user`/`sys_config` 等）、未统一软删过滤；另缺配额/成本治理、语义层准确率增强、多轮/图表等体验增强。建议把 **R6-S 安全硬化列为下一项本机可执行的 P1**，与业务方前置的 E2b 并行推进。**（b698 已按此执行：G1/G2/G3 三个真实缺口已修复并验证，见 §8；G4–G7 仍为后续增强/验收项。）**

## §2 已落地事实（可核验）

| 能力 | 现状与代码证据 | 验证/边界 |
| --- | --- | --- |
| 后端编排 | `src/ai/{mod,handler,service,provider,sql_guard,config_service,gate}.rs`（b698 新增 `policy.rs`）；`POST /ai/chat`、`GET /ai/tables`、`POST /ai/replay`、`GET/DELETE /system/ai/history*`、`GET/PUT /system/aiConfig`、`POST /system/aiConfig/test` 共 11 个操作（`router/ai_router.rs`、`middleware/permission.rs:390-392,568-588`） | b697：`cargo test --lib ai::` 44 passed；b698 后见 §8（集成测试 `ai_config.rs`、`ai_history_http.rs`、`switch_states.rs`、`switch_modes.rs`、`egress_audit.rs` 覆盖三层开关/历史/租户隔离/外带审计） |
| 三层开关与菜单 | `[ai].enabled=false` 默认关闭；租户能力位 `ai.copilot`；角色权限 `ai:chat`；平台专属配置权限 `system:aiConfig:edit`；菜单 4100「AI助手」`ai/panel/index`，不默认发 `common` 角色；管理历史菜单由 `monitor:aiHistory:list` 管控 | 三层任一层关闭均 fail-closed 403/菜单剪除；配置页平台专属不受 `management` 模式影响 |
| LLM 接入 | `AiProvider` trait + `OpenAiCompatibleProvider`（OpenAI/DeepSeek/Ollama/vLLM 等 OpenAI 兼容端点）；`sys.ai.*` 运行时键热覆盖 `config.toml [ai]`；`api_key` 密封存储、回显掩码；配置页有草稿测试连接 | 仅 OpenAI 兼容协议；未接 Anthropic/Gemini 原生协议（非阻塞） |
| SQL 受控执行 | `sql_guard.rs`（b697 基线）+ b698 安全硬化：仅单条 SELECT、禁 DML/多语句/子查询/UNION/OR/危险函数、表白名单、每表租户谓词、LIMIT 改写、执行超时 + 并发闸；**新增** `policy.rs` 敏感列清单（S1）、按引用表拒绝敏感/隐藏列与受限表通配符、按引用表别名判定隐藏列（M2 字段级权限）、`COALESCE(alias.del_flag,'0')='0'` 软删谓词只注入 `exec_sql`（S3）、`apply_data_rule_scope` 以 `inject_and_predicate` 将角色 `data_scope` 与 `sys_data_rule` 谓词 AND 注入执行 SQL（S2，多角色/规则 OR 合并、读取失败 fail-closed） | b698：结果集按引用表兜底过滤敏感/隐藏列；`sql` 留痕不含运行时谓词，重放时按当次角色/规则重算；单测见 §8 |
| 配置默认值 | `settings.rs`：`enabled=false`、`max_rows=100`、`timeout_secs=30`、`max_concurrency=4`（启动只读）、`history_max_per_user=500`；**b698 起** `allowed_tables` 默认 10 表（`sys_user`/`sys_dept`/`sys_role`/`sys_post`/`sys_dict_type`/`sys_dict_data`/`sys_notice`/`sys_job`/`sys_logininfor`/`sys_oper_log`，移除 `sys_config`/`sys_tenant`，新增 notice/job/logininfor/oper_log 使旧 7 表与 12 表示例都收敛到同一形态） | `governance` 种子、`m20261006_000001` 初装 seed、`config.toml.example`、前端 `aiConfig/index.vue` 候选表五处同源；存量库由 `m20270101_000002_ai_allowed_tables_tighten` + 启动兜底 `tighten_ai_allowed_tables_default` 精确收紧旧默认，管理员自定义值不动 |
| 历史与审计 | `ai_chat_history` 记录问题、SQL、表、列、行数、耗时、成败、错误、prompt/completion/total tokens；每用户滑动窗口 500 条（写入裁剪 + 每日清理存量收敛）；本人分页/删除/重放（重放重新过 guard 且仅本人可见）；管理/平台分页与 Excel 导出（`monitor:aiHistory:list`，受 `EXPORT_MAX_ROWS` 截断提示 + egress 外带审计）；删除用户时 `purge_user_history` 清理 | 历史不存结果集，靠 SQL 重放；管理导出有审计，用户端结果 CSV 为前端内存导出 |
| 前端 | `views/ai/panel/index.vue`（快捷模板、白名单表/列查看、SQL 与表来源展示、结果表、`rowCount`/token 用量、前端 CSV 导出含公式注入转义、本人历史加载/空态/陈旧提示/重放/删除/互斥闸）；`views/system/aiConfig/index.vue`（配置/脱敏回显/草稿测试）；`views/monitor/aiHistory/index.vue`（管理视图） | 已有 `aiConfigPage.test.ts`、`aiHistoryPage.test.ts` 等；本轮未改前端、未重跑 vitest |
| 横切接线 | 敏感限流表含 `/system/ai/history/admin/export`；导出闸/资源闸；出站审计 `AiHistoryExport`；用户注销/删除数据面清理；`tenant.rs` 平台专属前缀 `system:aiConfig:`；操作日志脱敏 | 与既有权限/租户/审计/导出框架同源，不另起一套 |

## §3 现状缺口与影响面（按风险排序）

> **状态说明**：下表 G1/G2/G3 是 b697 复核时点的真实缺口；**b698 已全部修复并落地**（实现/验证证据见 §8）。表格保留原始缺口描述作为基线与验收依据；G4–G7 仍为未实施的增强/验收项（R6-Q/R6-U/R6-X/R6-P/真实 LLM 冒烟），不得读作已完成。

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
| R6-Q | 配额与成本治理：租户/用户日配额、token/延迟/失败率指标、告警、历史用量统计 | **P2（✅ b699 已落地，见 §9）** | 复用 SharedStore（`add_with_ttl`）/配置中心；与并发闸叠加 | M | 单元测试（配额键/回退/TTL 桶/聚合/指标渲染）+ 集成测试（429/Retry-After/回滚/隔离/重放只计请求） | 控制 LLM 费用与滥用，补齐运营可观测 |
| R6-U | 语义层与准确率增强：schema 注释/字典/术语/示例、受控一次重试、可配置模板 | **P2（✅ b700 已落地，见 §10）** | 依赖 R6-S 的 schema/策略结构；真实 LLM 冒烟需 OpenAI 兼容端点 | M | 单测（prompt 构建/字典注入/重试边界/受控重写真实本地 HTTP 往返）+ 真实端点冒烟 | 直接提升问数准确率与可解释性，开源用户可配业务术语 |
| E3 | 云托管 Redis CA 真实环境 | P2（外部云凭据） | 需云 Redis 实例/CA | S | 云环境真实联调；本机 Sentinel/Cluster/TLS 已闭环 | 关闭多主机外部环境验证边界 |
| R4 | 云 KMS SDK 原生 provider | P3（外部云凭据） | 云凭据/依赖许可 | M | 云环境真实联调 | 可选密钥托管路径（env/file/vault 已可用） |
| R6-X | 多轮上下文、SSE 流式、结果图表/收藏查询 | P3（体验型） | 需先完成 R6-S/Q，避免在未加固的数据面上扩大使用面 | M–L | 前端 vitest + 真实浏览器 + 流式取消/许可回归 | 提升复杂分析与交互体验 |
| R6-P | Anthropic/Gemini 等原生 provider | P3（按需） | 按用户实际模型供应商需求；OpenAI 兼容已覆盖主流 | S–M | 各 provider 真实端点联调 | 多模型选择 |
| R3 | ABAC/OPA 策略引擎 | P3（需产品立项） | 侵入全鉴权链，当前无明确需求；与 DP-01 是不同层级（R6-S 先复用既有 DP-01，不等同 ABAC） | L | 需策略模型评审 | 长期扩展 |
| R5 | 高级 BPMN / BI 分析子系统 | P3（XL，独立立项） | 全新子系统 | XL | 分阶段立项 | 长期扩展 |

## §6 重排后的综合优先级（替换旧清单）

1. **R6-S**（本机可执行 P1）：先收紧默认白名单/敏感列（S1）与软删过滤（S3），再接 DP-01 数据权限（S2）。理由：这是当前唯一“已实现功能中的真实安全缺口”，默认关闭只降低了暴露面，不消除开启后的越权可能；且风险/改动面小于 E3 云 CA、R4 KMS。
2. **E2b**（业务方外部前置 P1，可并行）：材料到位即执行；未到位不得伪造。
3. **R6-Q**（b699 已落地，见 §9）→ **R6-U**（b700 已落地，见 §10）：安全硬化后补准确率与成本治理；R6-Q 不阻塞 R6-U，真实模型冒烟仍需 OpenAI 兼容端点。
4. **E3 云托管 Redis CA**（外部云凭据 P2）→ **R4 云 KMS**（外部云凭据 P3）→ **R6-X / R6-P**（体验与 provider 扩展 P3；R6-U 完成后本机可执行代码项已清零，下一批本机项为 R6-X/R6-P）。
5. **R3 ABAC/OPA**（需产品立项 P3）→ **R5 BPMN/BI**（XL 独立立项 P3）。
6. **R6 不再是“暂缓/不排期”**：旧口径作废；当前状态为“已实现（默认关闭），安全硬化/配额治理/语义层已分别由 b698/b699/b700 落地，待真实外部端点冒烟与可选 P3 体验扩展”。

按旧列表的变化：原 `E2b → E3 → R4 → R3 → R5 → R6 暂缓` 中，R6 从末位“暂缓”拆成可执行的 R6-S/U/Q/X/P，并把 **R6-S 提前到本机可执行队列第 1 位**；E2b 仍为 P1 但受业务方外部前置可与 R6-S 并行；其余外部凭据/立项项顺延。

## §7 验证与未覆盖边界

- 已复核代码与文档：`stepby-axum/src/ai/*`、`settings.rs`、`router/ai_router.rs`、`middleware/permission.rs`、`initialize/menu.rs`、`initialize/rate_limit.rs`、`common/tenant.rs`、`stepby-vue/src/views/ai/panel/index.vue`、`views/system/aiConfig`、`views/monitor/aiHistory`、`README.md`、`docs/optimization/message-queue-roadmap-2026-12-25.md`、`docs/optimization/link-audit-2026-10-05.md`、`docs/optimization/all-topics-open-items-2026-09-26.md`。
- 实际运行：`cargo test --offline --lib ai::` → **44 passed / 0 failed**（日志 `_logs/b697_ai_tests.log`）；本轮为文档分析轮，未修改业务代码、未重跑后端全量/前端 vitest/真实 LLM 冒烟。
- 未冒充完成：G1–G3 是待 R6-S 修复的真实缺口，G4–G6 是增强项，G7 需真实 provider 凭据或本机 OpenAI 兼容服务后验收；E2b 仍需业务方凭据。

## §8 b698 落地：R6-S 安全硬化（2027-01-01）

> 结论：b697 识别的 G1（DP-01 行级数据权限）、G2（敏感列/默认白名单）、G3（软删过滤）三项真实安全缺口已在 b698 全部落地并经定向测试验证；全部为真实实现，无占位/TODO/假功能/mock。G4–G7 仍为未实施增强/验收项。

### §8.1 S1 敏感列防护 + 默认白名单收紧

- **敏感列清单单一事实源**：新增 `src/ai/policy.rs::is_sensitive_column_name`——精确列名清单（`password`/`passwd`/`pwd`/`salt`/`secret`/`client_secret`/`api_key`/`access_key`/`secret_key`/`private_key`/`encryption_key`/`sign_key`/`session_key`/`access_token`/`refresh_token`/`id_token`/`token_hash`/`token_prefix`/`verify_token`/`lock_token`/`totp_secret`/`two_factor_secret`/`recovery_codes`/`credential(s)`/`config_value`/`oper_param`/`oper_before`/`oper_diff`/`json_result`）+ 子串特征（`password`/`passwd`/`secret`/`api_key`/`apikey`/`private_key`/`access_token`/`refresh_token`/`token_hash`/`credential`）；精确边界避免误伤 `id_token_alg`/`token_url`/`public_key`/`key_id` 等普通列（`ai::policy::tests` 双向覆盖）。
- **三处同判据**：① `AiService::build_schema` 剔除敏感列并在 `TableSchema` 上记 `has_sensitive_columns`（LLM 看不到敏感列）；② `sql_guard::guard` 显式拒绝任何敏感列 token，且被引用表含敏感列时禁止 `SELECT *`/`alias.*`；③ `execute_rows_with_hidden` 结果集兜底按列名过滤敏感列（防止别名/表达式绕过）。`system_prompt` 规则 4/9 同步要求显式列与安全列。
- **默认白名单 12→10 表收紧**：新默认 `sys_user,sys_dept,sys_role,sys_post,sys_dict_type,sys_dict_data,sys_notice,sys_job,sys_logininfor,sys_oper_log`（移除 `sys_config`/`sys_tenant`；`sys_config` 的 `config_value` 即使列级防护也不应默认暴露配置面）。五处副本同源：`src/config/settings.rs::default_ai_allowed_tables`、`governance` 注册表 seed、`m20261006_000001_ai_config_and_history.rs` 初装 seed、`config/config.toml.example`、前端 `aiConfig/index.vue` 候选表（并新增 `ai-config-safety-tip` 安全提示与 zh-CN/en-US 文案）。
- **存量库精确收紧**：新增迁移 `m20270101_000002_ai_allowed_tables_tighten`（`tighten_ai_allowed_tables_default` 泛型 `ConnectionTrait` 单一实现 + `tighten_sql()` 精确 `WHERE config_key='sys.ai.allowed_tables' AND config_value IN (旧7表种子, 旧12表示例)`），`up()` 与启动兜底 `initialize/schema.rs::ensure_shared_store_tables` 共用；只改写旧默认两种形态、幂等、管理员自定义值不动；`initialize/tests.rs` REGISTER 已登记（满足数据迁移启动兜底守卫）。

### §8.2 M2 字段级权限隐藏列接入（同轮增强）

- `AiService` 新增 `hidden_fields: HashMap<String, HashSet<String>>` + `with_hidden_fields` + `hidden_columns_for`；`TableSchema` 新增 `hidden_columns` 并经 `guard_policy()` 进入 `TablePolicy`。
- `handler.rs::load_hidden_fields` 遍历 `FIELD_PERM_TABLES` 调 `state.field_perm_service.hidden_fields(Some(uid), tid, table_key)`（读失败上抛，超管/开关关返回空集沿用服务原语义）；`chat`、`tables`、`replay` 三入口统一加载并注入。
- `sql_guard::guard`：被引用表存在当前角色隐藏列时禁止通配符；显式列按**限定别名**判定——未限定或落在隐藏该列的表别名下拒绝，限定在未隐藏该列的引用表别名（如隐藏 `sys_user.email` 时查询 `d.email` 的 `sys_dept`）放行，避免跨表同名普通列误伤；`build_schema` 同样剔除隐藏列。
- 结果集兜底按引用表收集隐藏列（`execute_rows_for_refs`），不做全局列名过滤——修复"隐藏 `sys_user.email` 误删 `sys_dept.email` 结果"；`execute_rows` 保留给测试/无引用表场景（union 全部 hidden）。`m2_hidden_column_result_fallback_is_table_scoped` 用内存库双表真实查询证明表作用域。

### §8.3 S3 软删过滤

- `TablePolicy.has_del_flag` 来自 schema 真实列探测；`guard` 对每个带 `del_flag` 的引用表生成 `COALESCE(<别名>.del_flag, '0') = '0'`（NULL 视为存活，与回收站 `del_flag IS NULL OR del_flag = '0'` 存活口径一致；`sys_*` 的 `'2'` 与 `flow_*`/`report_dataset` 的 `'1'` 均被 `= '0'` 排除，无需分支枚举）。
- 谓词**只注入 `exec_sql`**，历史留痕/响应的 `Guarded.sql` 不含运行时谓词；重放时重新 guard + 重新求值，不会把旧范围固化。`inject_and_predicate` 把已有 WHERE 整体加括号再 `AND`，并在 GROUP/ORDER/LIMIT 等子句前插入；`COALESCE` 写法不含 `OR`，不会触发租户调用的 OR 拒绝。`s3_soft_delete_*` 与 `inject_and_predicate_preserves_clauses_and_parenthesizes_existing_where` 覆盖。

### §8.4 S2 接入 DP-01 行级数据权限

- `AiService::apply_data_rule_scope(guarded, caller_tid, caller_uid)` 在 guard 之后、执行之前运行；超管 `SUPER_ADMIN_USER_ID` 短路（与管理面一致）；角色读取 `SysRoleRepository::find_by_user_id`、用户部门 `sys_user::Entity::find_by_id`、部门子树 `SysDeptRepository::find_descendant_ids`——任一读取失败上抛（fail-closed）。
- **角色 `data_scope` 与管理面同口径**（`render_data_scope_predicate` 纯函数）：`sys_user`：1 全部 / 2 自定义部门 + `custom_scope::derive_user_custom_conditions` 白名单条件（解析失败拒绝）/ 3 本部门 / 4 本部门及以下（`dept_children`，空集 `1 = 0`）/ 5/未知/无角色 → 仅本人 `user_id = 当前用户`；`sys_dept`：1 全部 / 2 自定义部门 / 4 子树 / 3、5、未知、无角色 → 本部门（无部门 `1 = 0`）；`sys_role`：1 全部 / 其余、未知、无角色 → 仅本人绑定角色（空集 `1 = 0`）；其余表不臆造列语义，交 `sys_data_rule`。多角色取 `common::data_scope::min_data_scope`（最宽松档，与管理面一致）；**无角色不再提前返回（修复首版 fail-open）**，降级到最严档。
- **`sys_data_rule` 规则**：复用 `DataRuleService` 新增 `evaluate_rules_for_table(ctx, table_name, role_ids)`（按表缓存、一次求值；多角色 OR 合并；规则值按字段类型/操作符求值沿用原服务）；规则间 OR 包成一组，再与 scope 谓词 `AND`，表间 `AND`；字段名 `is_valid_identifier` 校验，字符串值按方言转义（MySQL 额外双写反斜杠），不支持的操作符/空操作数拒绝。
- **注入位置**：统一走 `sql_guard::inject_and_predicate` 追加到 `exec_sql`（guard 已先拒绝原始 SQL 的 OR，注入的 OR 不会绕过守卫）；`guarded.sql` 仍保持不含运行时谓词的守卫 SQL。`replay` 同链路：重建当前 schema → 重新 guard → 按当次角色/规则重新注入，不固化旧范围；`chat`/`replay` 均改调 `execute_rows_for_refs`。`system_prompt` 规则 10 说明数据范围与规则由系统自动附加。

### §8.5 同类横向检索（四维）

1. **同判据**：敏感列/软删/租户谓词/数据范围的唯一实现收敛在 `ai/policy.rs` + `ai/sql_guard.rs` + `ai/service.rs::apply_data_rule_scope`；全仓 `sql_guard::guard(` 调用点仅 `ai/service.rs`（chat/replay）与单测，无第二套 AI SQL 守卫。`common/dataset_sql.rs`（报表数据集）经核查是管理员预注册参数化只读模板（走 `report_dataset_service` 的 dataset_scope/报表权限），不经过 LLM 自动生成 SQL，权限模型不同，未套用 AI 敏感列/软删/字段权限，避免改变既有报表语义。`AiConfig::allowed_tables` 默认值副本 5 处（settings/governance/初装迁移/示例/前端）已全部同步，存量由精确迁移+启动兜底统一。
2. **同入口**：`AiService` 的三个查询入口 `chat` / `replay` / `tables` 全部走 `build_schema`（剔除敏感+隐藏列）并 `with_hidden_fields`；`chat`/`replay` 全部走 `guard` → `apply_data_rule_scope` → `execute_rows_for_refs`，无旁路。`execute_rows` 仅用于单测（union 全部 hidden）；生产查询已全部改 `execute_rows_for_refs`。
3. **同渲染分支**：前端白名单候选只在 `views/system/aiConfig/index.vue` 一处硬编码（已同步 10 表），双语文案仅 zh-CN/en-US（已补 `aiConfig.tip.safety` 并更新 `aiPanel.hint`）；`views/ai/panel` 只消费后端 `/ai/tables` 的 schema（后端已剔除敏感/隐藏列），无需另改；`views/monitor/aiHistory` 只展示历史 SQL（不含运行时谓词/敏感列）。`DataRuleService` 中 `evaluate_rule` 原重复不可达的 `current_dept_children` 分支已删除，避免第二套子树语义。
4. **共享工具调用方**：`TableSchema` 初始化点仅 `ai/service.rs` 构造/测试（新增字段已全部补齐）；`is_sensitive_column_name` 仅 `ai/service.rs` 与 `ai/sql_guard.rs` 消费；`inject_and_predicate` 新函数仅 `sql_guard::guard` 与 `apply_data_rule_scope` 使用；`sys_role_field_perm_service::{hidden_fields, FIELD_PERM_TABLES}` 为既有共享接口，未改其语义，AI 三入口只读消费；`DataRuleService::evaluate_rules_for_table` 为新增方法，既有管理面调用方（`sys_user_service` 等）路径未改，无回归面。

### §8.6 验证证据（本会话定向）

- `cargo fmt --all` → 通过，`cargo fmt --all -- --check` EXIT=0；后端 `cargo clippy --offline --lib --tests -- -D warnings` EXIT=0（`_logs/b698_clippy.log`；首跑暴露 `execute_rows` 生产 impl 中仅测试使用触发 dead_code 与一处 doc list 缩进；doc 空行补齐后把 `execute_rows` 测试便捷入口整体移入 `mod tests`——不在生产 impl 上标 `#[cfg(test)]`，因为 `ai_history_window_trim_is_wired` 形状锁用 `include_str!` 按首个 `#[cfg(test)]` 截断生产视图，会当场判红（实测复现并修正）；再跑 `ai::` 55 passed 与 clippy EXIT=0）；前端改动 4 文件 `npx eslint ... --max-warnings=0` EXIT=0、`npx vue-tsc --noEmit` EXIT=0（`_logs/b698_vue_typecheck.log`）。
- `cargo test --offline -p migration m20270101_000002` → **3 passed / 0 failed**（`_logs/b698_migration_tests.log`；旧 7 表种子+幂等、旧 12 表示例+其它 key 不动、管理员自定义值不动）。
- `cargo test --offline --lib ai::` → **55 passed / 0 failed**（`_logs/b698_ai_tests.log`；原有 44 条 + 新增 `policy` 2、`sql_guard` S1/S3 5、`service` S1/S2/M2 4 等，覆盖敏感列/隐藏列别名、软删注入、DP-01 三表各档位/无角色/自定义解析失败、多规则 OR+scope+租户+软删端到端、结果集表作用域兜底）。
- 前端 `stepby-vue`：`pnpm vitest run src/views/system/aiConfig/aiConfigPage.test.ts` **9 passed**（`_logs/b698_vue_aiConfig_test.log`；新增白名单 10 表候选 + 安全提示用例）。
- **首次推送后 CI 反馈闭环（axum `c35f54c`）**：首次推送的三仓 Security Scan 与 vue CI 均 success；axum CI `53108916975` 的 `Doc check (deny rustdoc warnings)` 报 `src/ai/policy.rs:9` 失效 intra-doc link（`AiService::execute_rows` 已移入 `mod tests`），改为非链接代码文本 `` `AiService::execute_rows_with_hidden` ``（该生产方法为私有，pub 模块文档不能链接私有项，否则 `rustdoc::private-intra-doc-links` 在 `-D warnings` 下报错）；根仓 CI `53108927484` 的 `Doc & test-surface gates` 中 `placeholder_flag_scan.py --gate` 报 `src/ai/service.rs:249-250 [R1] let mut has_del_flag = false; / let mut has_sensitive_columns = false;` 两处占位能力位——`build_schema` 改为先完整解码 `raw_columns`，再用不可变 `.iter().any(...)` 从真实列集合派生两标记（隐藏列优先于敏感列、过滤同源，语义不变），根仓 `Backend (Rust)` 失败与 axum 同源（同一 rustdoc 链接）。本地复验：`RUSTDOCFLAGS="-D warnings" cargo doc --offline --no-deps --document-private-items` EXIT=0、`python scripts/placeholder_flag_scan.py --gate`（648 个生产文件）0 处命中 EXIT=0、`cargo fmt --all -- --check` EXIT=0、`cargo clippy --offline --lib --tests -- -D warnings` EXIT=0、`cargo test --offline --lib ai::` 55 passed / 0 failed（`_logs/b698_docfix_verify.log`）。
- **第二次推送后 CI 反馈闭环（b698 修复 2）**：根仓 CI `53111942810` 与 axum CI `53111426072` 的 `Backend (Rust)` 均以 3777 passed / 2 failed 失败（`Doc & test-surface gates` 已 success；`Release gate` 因 Backend 阻断、`Migration` skipped）：① `integration_tests::ai_config::test_ai_replay_guard_and_ownership` 以无角色 uid=100 重放 `WHERE user_id = 1`，S2 DP-01 的「仅本人」语义使结果为空是正确行为——测试新增超管 uid=1 历史 9004 断言成功返回数据，原 9001 保留为无角色受限对照并断言 `rows.is_empty()`；② `repository::sys_webhook_event::tests::fuzzy_search_must_go_through_like_contains_across_layers` 的 allowlist 因 `RuleOperand::Text` 改存原始子串（通配符由 `build_conditions` 与 AI `render_rule_clause` 各自包装）未命中——恢复 `build_conditions` 的 `field_expr.like(format!("%{v}%"))` 站点并同步 allowlist needle。本地复验（`_logs/b698_fix2_tests.log`、`_logs/b698_fix2_clippy_doc.log`）：fmt EXIT=0、clippy EXIT=0、`cargo doc -D warnings` EXIT=0、形状锁 1 passed、`data_rule_service::tests` 12 passed、`ai::` 56 passed / 0 failed（新增 like `%` 包装与单引号转义判据）；重放集成测试由 CI SQLite 全量验证。最终 CI 全绿：axum CI `53117056071` success（5/5，Backend SQLite 3780 passed / 0 failed / 4 ignored，三库 Migration success）、axum Security `53117056107` success；根仓 CI `53117072889` success（17/17，Backend SQLite 3780 passed / 0 failed / 4 ignored，Release gate success）、根仓 Security `53117072765` success。
- 未覆盖边界（不冒充）：本轮默认只跑本次会话定向测试，未跑全量测试/真实 MySQL/PostgreSQL 运行时数据面联调（新增谓词为标准 SQL + 方言字面量转义，sqlite 端到端已跑；CI 三库迁移 job 由既有流水线覆盖）；G7 真实 LLM 端点冒烟仍缺 OpenAI 兼容端点凭据，未伪造通过。

### §8.7 对其它地方的影响

- 管理面 DP-01（`sys_user_service`/`sys_dept_service`/`sys_role_service`）代码未改，仍以原服务为准；AI 侧按同口径在 SQL 层重放，角色/规则调整立即对下一次 `chat`/`replay` 生效。
- 默认白名单收紧只影响“仍保持旧默认值”的存量库（迁移/启动兜底自动收敛）；管理员已自定义白名单不动，若自定义包含 `sys_config` 仍受敏感列守卫/结果集兜底保护（`config_value` 不可读、禁止 `*`）。
- 历史记录：旧历史中 `SELECT * FROM sys_user` 之类在重放时会因当前守卫拒绝而失败（预期：当前安全策略优先），新历史的 `sql` 不含运行时行级谓词，重放不泄露旧权限。

## §9 b699：R6-Q NL2SQL 日配额/成本治理、可观测告警与历史用量聚合（2027-01-01）

### §9.1 结论

- 按 b697 复核重排，b698 完成 P1 本机可执行首位 R6-S 后，b699 落地 P2 本机可执行首位 **R6-Q**：租户/用户日请求数与 token 估算配额、`SharedStore::add_with_ttl` 原子计数（local CAS + Redis Lua）、429 + `Retry-After` 与 fail-closed 503、AI 请求/token/耗时 Prometheus 指标与 `stepby-ai` 告警组、管理端历史用量聚合、4 个 `sys.ai.*` 配额热键与治理注册、前端配置页配额表单与历史页用量卡片；均为真实实现，无占位/TODO/假功能/mock。R6-U（语义层/准确率）为下一项本机可执行 P2。
- **方案取舍**：配额计数选择扩展 `SharedStore::add_with_ttl`（local 用条件更新 CAS 重试，Redis 用 Lua `ADD_WITH_TTL_SCRIPT` 原子「首写设 TTL、已有保留 TTL、负值/减法删除」），避免在 AI handler 里绕过 SharedStore 直连 Redis，也避免 `get→incr` 两段竞态；token 预检只读、chat 先预检 token 再原子占请求数，replay 不调 LLM 仅查请求配额；任何被拒请求回滚本次已占的租户/用户请求桶，避免「连续被拒把计数推高」；token 扣减/结算失败只 WARN 不 500（LLM 响应已产生，不能因记账失败丢结果）；配额共享态不可用 fail-closed 503 而非放行；4 个 sys_config 种子默认写 `""` 而非 `0`（空串跟随 `config.toml [ai]` 启动缺省，写 `0` 会永久遮蔽运维配置）。

### §9.2 代码落地

- **配置与治理**：`src/config/settings.rs::AiConfig` 新增 `daily_request_limit`/`daily_token_limit`/`tenant_daily_request_limit`/`tenant_daily_token_limit`（`#[serde(default)]`，默认 0=不限额）；`config/config.toml.example` 同步四键=0 并说明热键口径；`src/config/config_schema.rs` 由 `scripts/config_parity_scan.py --emit-schema` 重生成（新增 4 个 `ai.*` 路径）；`governance/src/lib.rs` 的 `CONFIGS`（Locked，字典序）与 `CONFIG_DEFAULTS` 登记四键（缺省空串，与 `api_key` 同约定；`cargo test -p governance` 27 passed）。
- **配置服务**：`src/ai/config_service.rs` 新增 `effective_u64`（缺失/空白回落启动缺省，非法数值 WARN 后回落）；`get_effective` 填四值；`AiConfigMaskedVo` 增四 `u64`（camelCase）；`AiConfigUpdateDto` 四字段 `Option<u64>`（`#[serde(default)]`、`#[garde(skip)]`），`None` 不写库保留原值、`Some` 追加写入。
- **配额服务 `src/ai/quota.rs`**：`QuotaMetric{Requests,Tokens}`、`QuotaScope{Tenant,User}`、`AiQuotaLimits::from(&AiConfig)`、`local_day_bucket()`（`common::datetime::today_local()`）、`seconds_until_next_local_day`、`retry_after_secs()`、`quota_key`（`ai:quota:{day}:tenant:{tid}:{req|tok}` / `...:user:{tid}:{uid}:{req|tok}`）、`quota_ttl_secs()`（retry+60）；`QuotaBlock{Exceeded{metric,scope,limit,retry_after_secs},Unavailable}`；`AiQuotaService::{check_tokens,reserve_request,charge_tokens,rollback}`。**修复缺陷**：用户级超限/拒绝时同步回滚本次已 +1 的个人桶（首版只回滚租户桶会使连续被拒推高个人计数并与租户口径分裂）；租户桶占位成功而用户桶拒绝时两桶都回滚；被拒请求不消耗请求数。
- **Provider/Service**：`src/ai/provider.rs` 新增 `TokenUsage::effective_total()`（total>0 用之，否则 prompt+completion）与 `estimate_tokens(text)`（CJK 1 token/字，其余 4 字符/token 向上取整，空白跳过）；`src/ai/service.rs` 的 `AiChatOutcome`/`AiChatFailure` 带 `accounted_tokens`：pre_llm 返回 `(schema, answer, token_usage, system_prompt)`，实耗 `effective_total>0` 否则按 system prompt + question + answer 估算；pre_llm 失败与 replay accounted=0；新增 `AiHistoryUsageSummary` 与 `admin_history_scope`/`admin_history_usage`（与列表共用租户范围谓词；SQL 侧聚合 count/成功数/prompt/completion/total tokens/耗时 + 今日请求/token；CAST 按 SQLite INTEGER / PG BIGINT / MySQL SIGNED / 兜底 INTEGER；`success='1'` 为唯一成功口径；耗时分母 `total_requests`）。
- **共享态 `SharedStore::add_with_ttl`**：`shared_store/{mod,local_store,redis_store}.rs` trait 新增 `async fn add_with_ttl(&self, key, delta, ttl_secs) -> Result<i64, StoreError>`；LocalStore 新增 `add_with_ttl` + `try_add_once`（CAS 重试 32 次，首写设 TTL、已有保留 TTL、负/0 不存在不建键、减到 0 收敛、过期行清理）；RedisStore 新增 `ADD_WITH_TTL_SCRIPT` Lua（首写 EXPIRE、保留 TTL、负值 DEL 返回 0、非正不存在不建键）。
- **Handler 与错误契约**：`src/ai/handler.rs` 新增 `AiHistoryUsageVo`、`AiHistoryPageVo.usage: Option`（个人 list 为 `None`，管理 list 为 `Some`）；`quota_block_to_error` 将 `Unavailable` 映射 503 `error.ai.quota_unavailable`，`Exceeded` 映射 429 + 四个 `error.ai.quota_*` 文案（带 `%{limit}` `%{retry_after}`）并设置 `Retry-After`；`enforce_ai_quota` 全 0 时零共享态访问，chat 先 `check_tokens` 再 `reserve_request`，replay 只查请求配额；`settle_ai_tokens` 记录 token 指标并按实耗/估算 `charge_tokens`（失败仅 WARN）；chat/replay 各出口（disabled/pat/capability/busy/hidden/quota/service）补齐 `record_ai_request` outcome；utoipa chat/replay 的 429/503 描述同步。`locales/zh-CN.yml`/`en-US.yml` 新增 5 个 `error.ai.quota_*` 键。
- **指标与告警**：`src/observability/metrics.rs` 新增 `stepby_ai_requests_total{endpoint,outcome}`、`stepby_ai_tokens_total{kind=prompt|completion|total|estimated}`（四 kind 恒输出）、`stepby_ai_request_duration_seconds{endpoint}` 秒级直方图（桶 `[0.1,0.25,0.5,1.0,2.5,5.0,10.0,30.0,60.0]` + +Inf/count/sum），挂载进 `render_prometheus`；`deploy/prometheus/rules.yml` 末尾新增 `stepby-ai` group 4 条规则（`StepbyAiQuotaExceeded`/`StepbyAiQuotaUnavailable`/`StepbyAiFailureRateHigh`/`StepbyAiAverageLatencyHigh`，YAML 解析 6 group/4 rules 通过）。
- **配置种子迁移（测试锁抓出的补漏）**：`initialize::tests::schema_equivalence_lock_tests::schema_equivalence_lock` 发现迁移侧 `sys_config` 无 4 个配额键、兜底侧有（governance 缺行补齐）→ 新增迁移 `migration/src/migrations/m20270101_000003_ai_quota_config_keys.rs`（`AI_QUOTA_CONFIG_SEEDS` 四键固定 config_id 9500..=9503、默认 `""`；`seed_ai_quota_config_keys<C: ConnectionTrait>` 按 SQLite `INSERT OR IGNORE` / PG `ON CONFLICT DO NOTHING` / MySQL `INSERT IGNORE` 幂等写入，不覆盖管理员已改值；`down` 不删保留兼容），在 `migration/src/{migrations/mod.rs,lib.rs}` 登记，并接入 `initialize/schema.rs::ensure_shared_store_tables` 启动兜底（单一事实源，与既有 `init_ai_config_and_history` 同段）。**二次定位**：首版 config_id 用 9036..=9039 被自增种子（`sys.upload.*` 八键不带 id 插入占至 9040+）撞主键，`INSERT OR IGNORE` 静默吞掉整行——新增 full migrator 单测复现后改选 9500..=9503，并把 full migrator 单测保留为回归判据；迁移单测 2 条通过（四键不重复/默认空串/重复执行不覆盖管理员值 + 全量 Migrator 后四键可真插入）。
- **前端**：`stepby-vue/src/api/system/aiConfig.ts` 两接口增四字段；`views/system/aiConfig/index.vue` 增 `el-divider` + `el-alert data-test="ai-config-quota-tip"` + 4 个 `el-input-number`（`data-test` 四键，`v-model` 类型为 `0 as number | undefined`，提交 `?? 0` 归一）；`views/monitor/aiHistory/index.vue` 增 `AiHistoryUsage`/`usage`/`successRate`/`avgDuration` 与管理端 8 张用量卡片（`data-test="ai-history-usage"` 等）；`zh-CN/en-US` `system.ts` 增 `aiHistory.usage.*` 9 键与 `aiConfig.quota.*` 6 键；`types/api/generated/AiConfigMaskedVo.ts` 已同步生成（4 字段与 `dailyRequestLimit` R6-Q JSDoc）。

### §9.3 同类横向检索（四维）

1. **同判据**：AI 配额判定只在 `ai/quota.rs` + `ai/handler.rs::{enforce_ai_quota,settle_ai_tokens}` 实施，无第二套配额逻辑；`SharedStore` trait 的全部实现（LocalStore/RedisStore）均已实现 `add_with_ttl` 且语义对齐（首写 TTL、已有保 TTL、非正不存在不建键、减法到 0 收敛/负值删除）；`effective_u64` 非法值均 WARN 回落而非 fail-open 明文/无限制硬编码；`sys.ai.*` 四键在 governance `CONFIGS`/`CONFIG_DEFAULTS`、迁移种子 `AI_QUOTA_CONFIG_SEEDS`、fallback `seed_ai_quota_config_keys`、`config.toml.example`、`config_schema.rs` 五处同源（空串默认；测试夹具把四键复位为 `'0'` 避免被 `sys.ai.%` 钳制写成 `'false'` 引发 WARN）。
2. **同入口**：`chat` 与 `replay` 两个 LLM 入口均接入 `record_ai_request` 全出口指标与 `admit_inference` 闸（形状锁 `ai::gate::tests::both_inference_entries_admit_through_gate` 由钉 `?` 字面量改为守行为不变式 `admit_inference(&state)` 计数=2，避免修复后误报）；replay 只查请求配额、不查 token 配额、不扣 token（replay 不调 LLM）；`tables` 接口不消耗配额也不统计 LLM 请求；`AiHistoryPageVo.usage` 仅管理端列表注入，个人历史列表不泄露全租户聚合；管理聚合与列表共用 `admin_history_scope`（租户管理员传其它 `tenant_filter` 仍强制本租户）。
3. **同渲染分支**：配置页配额输入与回显只在 `views/system/aiConfig/index.vue` 一处实现，`aiConfig.ts` 类型与生成 TS 绑定同步；管理历史用量卡片只在 `views/monitor/aiHistory/index.vue`（按 `isAdmin`/`usage` 渲染），个人历史页不请求管理接口；i18n 仅 zh-CN/en-US 两套同步；Prometheus 指标文档（`deploy/README.md` §7）与 `metrics_doc_coverage.py` 覆盖新 3 族指标，`placeholder_flag_scan --gate` 0 命中。
4. **共享工具全部调用方**：`SharedStore` 新方法 `add_with_ttl` 仅由 `AiQuotaService` 调用（local_store 29 条测试全通过含 TTL/收敛/并发；Redis Lua 由 `ai_quota_http` 5 条真实 Redis 集成测试覆盖）；`record_ai_request`/`record_ai_tokens` 仅 AI handler 调用，既有 ak/outbound/history metrics 调用方未受影响（`observability::metrics::tests` 15 passed）；`admin_history_usage` 复用 `admin_history_scope` 未改列表查询语义；`AiConfig` 新字段加 `#[serde(default)]` 保证旧 `config.toml` 反序列化兼容，`config_parity_scan` 重生成 schema 无漂移。

### §9.4 验证证据（本会话定向）

- **后端**：`cargo fmt --all -- --check` EXIT=0；`cargo check --offline --lib --tests` EXIT=0（`_logs/b699_check3.log`）；`cargo test --offline --lib ai:: -- --test-threads=1` → **62 passed / 0 failed**（首跑 61 passed / 1 failed 是既有形状锁 `both_inference_entries_admit_through_gate` 钉 `admit_inference(&state)?` 字面量，按行为不变式修改后重建复跑通过，`_logs/b699_ai_all_tests2.log`，10.73s）；定向直跑测试二进制：`observability::metrics::tests` **15 passed**（`_logs/b699_metrics_tests.log`）、`shared_store::local_store::tests` **29 passed**（`_logs/b699_local_store_tests.log`）、`service::sys_config_service::tests` **13 passed**（`_logs/b699_sys_config_tests.log`）；`initialize::tests` 首跑 **48 passed / 1 failed** 暴露迁移侧缺 4 配额种子（`schema_equivalence_lock`，`_logs/b699_initialize_tests.log`），补 `m20270101_000003` 并修正主键冲突后重建复跑 **49 passed / 0 failed**（`_logs/b699_initialize_tests2.log`，含 `schema_equivalence_lock` 通过，`_logs/b699_schema_lock_tests2.log`；直跑最新测试二进制 `ai::` 复验 **62 passed / 0 failed**，`_logs/b699_ai_tests3.log`）；`cargo test --offline -p migration m20270101_000003` → **2 passed / 0 failed**（`_logs/b699_migration_quota_tests4.log`，四键幂等/默认空串/管理员值不被覆盖 + full migrator 四键真实落库；clippy migration EXIT=0，`_logs/b699_migration_clippy.log`）；`cargo test --offline -p governance` → **27 passed / 0 failed**（`_logs/b699_governance_tests.log`）。
- **最终 lint/文档/复验（clippy 修复后）**：`cargo clippy --offline --lib --tests -- -D warnings` 首跑（`_logs/b699_clippy2.log`）报 3 条：`src/ai/handler.rs` 多余 `&tr!(...)`/`&msg`（`needless_borrows_for_generic_args`）、嵌套 `if`（`collapsible_if`，edition 2024 改 let-chain）、`src/ai/quota.rs::charge_tokens` 返回 `Result<(), ()>`（`result_unit_err`，新增 `pub struct QuotaChargeError` 并改签名）；修复后 `cargo fmt --all -- --check` EXIT=0、clippy 复跑 **EXIT=0**（9m34s，`_logs/b699_clippy3.log`）、`RUSTDOCFLAGS="-D warnings" cargo doc --offline --no-deps --document-private-items` **EXIT=0**（4m13s，`_logs/b699_doc.log`）；最终源码重建后 `cargo test --offline --lib ai:: -- --test-threads=1` **62 passed / 0 failed**（10.00s，`_logs/b699_ai_tests_final.log`）；临时 Redis 容器重建复跑 `integration_tests::ai_quota_http` **5 passed / 0 failed**（24.84s，`_logs/b699_quota_http_it3.log`，跑完即移除容器）。根仓 18 项守卫最终复跑 **18/18 EXIT=0**（`_logs/b699_doc_guards.log`，含 eol/config_parity/dangling_audit），`metrics_doc_coverage.py` EXIT=0（71 族）、`placeholder_flag_scan.py --gate` EXIT=0（650 个生产文件 0 命中，`_logs/b699_placeholder_scan.log`）。
- **真实 Redis HTTP 集成**：独立临时容器 `b699-redis-it`（redis:7-alpine，127.0.0.1:6379）+ `$env:REDIS_PASSWORD=''`（覆盖 `stepby-axum/.env` 中注入的 REDIS_PASSWORD）跑 `cargo test --offline --lib integration_tests::ai_quota_http:: -- --test-threads=1` → **5 passed / 0 failed**（13.18s，`_logs/b699_quota_http_it2.log`）：用户请求 429（文案/limit/Retry-After 1..=86400/不落历史/用户桶回滚停在 1/其他用户无串桶）、租户请求 429（不提前写个人桶）、token 预检 429（不消耗请求数）、replay 仅查请求配额（token 桶耗尽仍可重放、二次 429）、配置往返与省略字段不清零。首次失败原因是 `.env` 的 `REDIS_PASSWORD` 注入导致测试 Redis AUTH 失败（`_logs/b699_quota_http_it.log`），清空环境变量后通过；测试结束移除临时容器。
- **前端**：`npx vitest run src/views/system/aiConfig/aiConfigPage.test.ts src/views/monitor/aiHistory/aiHistoryPage.test.ts` → **2 files / 16 tests passed**（`_logs/b699_vue_tests2.log`：配置页 9 + 历史页 7）；`npx eslint --max-warnings=0` 7 个改动源码文件 EXIT=0（`_logs/b699_eslint3.log`）；`npx vue-tsc --noEmit` EXIT=0（`_logs/b699_vuetsc2.log`）。
- **文档/根仓守卫**：`python scripts/metrics_doc_coverage.py` EXIT=0（71 族覆盖，新 3 个 AI 指标进文档）；`python scripts/placeholder_flag_scan.py --gate` EXIT=0（650 生产文件 0 命中，`_logs/b699_placeholder_scan.log`）；根仓 18 项文档/CI/恢复守卫最终复跑 **18/18 EXIT=0**（`_logs/b699_doc_guards.log`，其中 `config_parity_scan.py --gate` 与 `dangling_audit.py` 均 0）；`python scripts/ts_export_audit.py` EXIT=0（声明 89 / 实出 89 / 库内 89 / 正文可比对 89 全一致，`_logs/b699_ts_audit.log`）。
- **首次推送后 CI 反馈闭环与既有问题修复**：① **RUSTSEC-2026-0756（2026-12-31 新披露，预存依赖）**：首次推送 axum Security 与根仓 Security 的 cargo-audit / cargo-deny 均报 `ammonia 4.2.7`「Panic via deeply nested CSS in the `style` attribute」（低危 3.7，修复版本 >=4.2.9）；`cargo update -p ammonia --precise 4.2.9`（4.2.9 同时含 4.2.8 的 `ping`/`background` 与 CSS `image-set` URL 净化两处低危修复）后 `Cargo.lock` 仅 ammonia 版本/校验和与一条传递依赖解析行变化；`cargo fetch --locked` 下载 4.2.9、`cargo check --offline --lib` EXIT=0（4m20s，`_logs/b699_ammonia_check.log`），`utils::sanitize::tests` 定向单测 **17 passed / 0 failed**（`_logs/b699_sanitize_tests.log`）；独立提交 `0b39a40`，根仓 gitlink 同步提交 `dbf7482`。② **前端性能预算（预存紧余量 + 新功能增量）**：vue CI 首次运行（`53138219766`）`R102-PERF-006` 报全部 JS 1950.6/1950KB 超 0.6KB；compare/重构两页重复模板为 `v-for`（`aiHistory` 8 张卡片 1 个循环、`aiConfig` 4 个配额字段 1 个循环）后实测 1950.5/1950KB，实测只省 0.1KB（`_logs/b699_vue_build2.log`、`_logs/b699_perf_budget2.log`），按 `perf-budget.json` 自身声明的新功能例外经评审上调 `jsTotalGzipKb 1950→1965`（余量 14.5KB）并在主台账 §108 登记；重构后 `vitest` 2 文件 **16 passed**（`_logs/b699_vue_tests3.log`）、`vue-tsc --noEmit` EXIT=0（`_logs/b699_vuetsc3.log`）、`eslint --max-warnings=0` EXIT=0、`npm run build:prod` EXIT=0 与 `check-perf-budget.mjs` **EXIT=0**（`_logs/b699_perf_budget3.log`：首屏 JS 450.9/480、CSS 36.8/40、全部 JS 1950.5/1965、单 chunk 258.1/300、CSS 116.2/120）；vue 修复提交 `d7988d86`。③ 两次 vue lint-staged 自动备份已归档进 `refs/archive/lint-staged-backups` 并登记基线（合计 17 枚基线无新增，`_logs/b699_dangling_post.log`、`_logs/b699_dangling_post2.log`）。④ **配额字段脱敏误判（真实全量测试失败，axum CI `53138213781` 3792 passed / 1 failed / 4 ignored 唯此项）**：`middleware::oper_log::tests::every_sensitive_dto_field_is_in_the_flat_list` 报 `src/ai/config_service.rs: dailyTokenLimit` / `tenantDailyTokenLimit` 被判敏感却不在 `SENSITIVE_FLAT_KEYS`；根因 `src/middleware/oper_log.rs::classify_sensitive_key` 以 `lower.contains("token")` 判凭据，把 R6-Q 日 token 配额阈值误当 token 材料。按 AGENTS C.9「安全参数必须保持可读」在 `NON_SECRET_EXACT_NAMES` 精确豁免 `dailytokenlimit`/`tenantdailytokenlimit`/`daily_token_limit`/`tenant_daily_token_limit`（`accessToken`/`refresh_token` 等继续整值抹掉），新增 `quota_token_limits_are_readable_while_token_credentials_stay_masked` 行为锁；**同类横向检索**发现 `SysConfigService::is_sensitive_key` 同样 `contains("token")`，会把 `sys.ai.daily_token_limit`/`sys.ai.tenant_daily_token_limit` 在参数列表/详情/导出掩成 `***`（运维看不到配额值），同步按完整键名精确豁免并把四配额键加入既有 `policy_keys_are_not_masked` 对照组；验证 `middleware::oper_log::tests` **57 passed / 0 failed**（`_logs/b699_oper_log_tests.log`）、`service::sys_config_service::tests` **13 passed / 0 failed**（`_logs/b699_sys_config_tests2.log`）、`utils::sanitize::tests` **17 passed / 0 failed**（`_logs/b699_sanitize_tests.log`）。三仓最终 CI 结果见主台账 §108 收尾记录。
- **边界（不冒充）**：默认只跑本次会话定向测试（用户规则），未跑全量测试/真实 MySQL/PostgreSQL 运行时数据面；真实 LLM 端点冒烟（G7）仍缺 OpenAI 兼容端点凭据，未伪造通过；E2b（企业租户凭据与试点用户）、E3 云托管 Redis CA、R4 云 KMS 仍外部阻塞；R6-U 语义层/准确率未在本轮开始。

### §9.5 对其它地方的影响

- `config/config.toml.example` 增四键为可选缺省，旧配置无 `[ai]` 新字段时 serde 默认 0 保持不限额（向后兼容）；`sys_config` 四新键默认空串确保运维在 `config.toml [ai]` 的配置不被遮蔽；管理端配置页保存时 `None` 不覆盖已有值，避免部分更新清零配额。
- `SharedStore` trait 新增方法不影响既有实现之外的调用者；local/Redis 两个实现新增 TTL 语义只供配额键使用，未改变既有键行为。
- 管理历史聚合只对租户管理员/平台管理员可见，个人历史列表 `usage=None`；历史列表与聚合共用租户范围谓词，不引入跨租户泄漏。
- 新增 Prometheus 指标与告警组挂载在现有 `/metrics` 渲染末端，未改动既有 ak/outbound/resource 指标；`deploy/README.md` §7 与告警规则文档同步。
- 迁移 `m20270101_000003` 仅幂等补 4 行配置种子，不改既有行；管理员自定义值保留；启动兜底与迁移共用实现，老库两种路径都会补齐。

## §10 b700（R6-U）语义层与准确率增强落地（2027-01-01）

### §10.1 结论

R6-U 已按“更好方案”落地为**独立语义配置表 + 受控提示词注入 + 守卫失败一次重写**，全部真实实现、无占位/TODO/mock；空配置时提示词逐字不变（零行为变化）。首版方案把四项自由文本塞进 `sys_config.config_value`，复核发现该列在初始 schema 中是 `varchar(255)`，SQLite 不校验长度掩盖问题，**MySQL/PostgreSQL 保存长文本会直接失败**——因此改为独立表 `ai_semantic_config`，这是本轮最关键的设计修正。

### §10.2 落地清单

- **存储与迁移**：新增 `ai_semantic_config`（固定 `id=1` 单行；`semantic_notes`/`few_shot_examples`/`prompt_template`/`dict_mappings` 可空 TEXT，`update_by varchar(64)`、`update_time datetime` 可空）。迁移 `m20270101_000004_ai_semantic_config` 与启动兜底 `initialize::schema::ensure_shared_store_tables` 共用 `ensure_ai_semantic_config_table`（幂等建表 + 三方言种子行：SQLite `INSERT OR IGNORE` / PG `ON CONFLICT DO NOTHING` / MySQL `INSERT IGNORE`，不覆盖管理员已改值）；`integration_tests` 夹具每条测试基线显式复位四列为空串。
- **后端配置服务**：`/system/aiConfig` 的 `AiConfigMaskedVo`（GET 回显四项全量）与 `AiConfigUpdateDto`（PUT 四项 `Option<String>`，缺省/`None` 保留旧值，空串=清空关闭）。`AiConfigService::update` 写库前校验四项字符上限（notes 4000 / examples 8000 / template 3000 / dict 原始 8000），超限 400 且不产生半写入；`SysConfigService::set_platform_values_with_stmt` 让 `sys.ai.*` 与 `UPDATE ai_semantic_config ... WHERE id = 1` 走**同一事务与写闸**，附加语句 `rows_affected == 0` 视为行缺失并整体回滚（单测已证伪：删除种子行后 `sys.ai.model` 保持旧值）。
- **语义纯函数模块 `src/ai/semantic.rs`**：`AiSemanticConfig::bounded`（四字段上限、字典原始串截断）、`parse_dict_mappings`（每行 `table.column=dict_type`，非法标识符丢弃、去重排序后截 50 条）、`sanitize_comment` / `truncate_chars`（多字节安全，单条注释≤200 字）、`render_dict_values`（值/label 折叠空白与截断、按值排序去重、单列≤60 条）、补充块总长 `MAX_SEMANTIC_CONTEXT_CHARS = 24_000` 字符上限防大字典撑爆上下文。
- **schema 注释与字典标签**：`AiService::build_schema` 扩展 `TableSchema`（表/列注释）。PostgreSQL 查询 `pg_description`（列 `objsubid=attnum`、表 `objsubid=0`，均带 `pgd.classoid = 'pg_class'::regclass` 防跨 catalog objoid 碰撞），MySQL 取 `information_schema.columns.column_comment` / `tables.table_comment`，SQLite 无注释返回空；只保留当前可见列注释并经 `sanitize_comment` 截 200 字。`build_semantic_context` 仅在当前可见 schema 列上渲染字典映射：先读 `tenant_id=0` 平台字典行，再读 `caller_tid` 租户行（同 `(dict_type,value)` 租户覆盖平台），过滤 `status != 0`，读字典失败 WARN 并整段跳过；字典段追加在业务术语/示例/模板之后。
- **提示词安全顺序**：语义补充块**只能追加在强制安全规则与白名单 schema 之后**；`prompt_template` 为空时系统提示词逐字不变（已有回归测试断言必含安全约束与白名单）。模板可配置但不覆盖租户过滤/白名单/只读/敏感列规则，SQL 守卫仍在 LLM 之后强制执行。
- **受控一次重写**：`AiService::chat` 仅对“SQL 提取失败 / 守卫校验失败”做至多一次重写；重写用户提示词包含原问题、上一次输出（截 1500 字）与守卫错误（截 500 字），仍受同一份强制规则系统提示词与守卫约束；`merge_token_usage` 合并两次 provider 用量（若 provider 实耗缺失则按两轮文本估算），`accounted_tokens` 实耗优先；最终仍失败返回 `AiChatFailure`（携带首次输出/重写错误与合并用量）。`handler::chat` 在 `load_hidden_fields` 后读取 `semantic_config()`，读失败记失败请求指标并返回错误；`tables` 与 `replay` 不读语义配置、不调用 LLM。
- **前端**：`views/system/aiConfig/index.vue` 新增“语义层与准确率增强”分节（四个 textarea：notes 4000 / examples 8000 / template 3000 / dict 8000，带 `show-word-limit` 与 `data-test`），GET 回显缺省 `?? ''`，保存/测试连接 payload 同时携带四字段；`api/system/aiConfig.ts`、`types/api/generated/AiConfigMaskedVo.ts`、zh-CN/en-US i18n 同步；`aiConfigPage.test.ts` 增语义层回显/提交断言。
- **同类横向检索（四维）**：
  1. 同一判据（配置长度/存储列宽）：检索 `sys_config.config_value` 与 `string_len(255)` 的所有 AI 配置写入点——R6-Q 四配额键值均为短数字/空串，保留 `sys_config` 无问题；R6-U 长文本改独立表，**无其它长文本字段误塞 `sys_config`**.
  2. 同一入口（`/system/aiConfig` 读写与测试连接）：`config_service.rs` 的 `masked/update/test_connectivity` 三入口均覆盖四字段（测试连接不落库，符合草稿语义）；`handler` GET/PUT/测试连接共用同一服务；未发现其它更新入口绕过 `AiConfigService::update`。
  3. 同一渲染分支（配置页与生成类型）：vue 配置页、TS 生成类型、i18n 双语键同步；检查其它 `AiConfigVo` 消费点（AI 面板/历史页）不依赖这四个管理字段，无回归。
  4. 共享工具调用方：`SysConfigService::set_platform_values` 原调用方全部委托 `set_platform_values_with_stmt(..., None)`（行为不变）；新增 `extra` 仅 `AiConfigService::update` 一处使用；`truncate_chars/sanitize_comment` 新函数仅语义层/字典渲染使用；`build_schema` 调用方（`pre_llm`/`tables`）均兼容新增注释字段。

### §10.3 验证证据（本会话定向）

- **后端**：`cargo test --offline --lib ai:: -- --test-threads=1` → **70 passed / 0 failed**（11.54s，`_logs/b700_ai_tests_final5.log`）——含 `semantic` 4 条、`config_service::semantic_config_round_trips_with_long_text_and_update_is_atomic`（>255 字文本往返/None 保留/超限 400 不半写/删种子行回滚 `sys.ai.model`）、`service::semantic_context_injects_notes_examples_template_and_tenant_dict_override`、`service::retry_helpers_bound_prompt_and_merge_usage`、`service::chat_rewrites_once_after_guard_failure_and_merges_usage`（本地 axum OpenAI 兼容桩真实 HTTP 往返，调用恰 2 次、两次 usage 15+15=30、重写提示含原问题/上次输出/守卫错误）。首跑 68/1 失败为测试 helper 的 `.example` 保留域名被 SSRF 拦（改 `https://api.openai.com/v1`）；二次 69/1 为新增 bounded 测试断言“四字段上限和 23000 > 总上限 24000”写反（总上限还覆盖段头与渲染字典；改为字段和 ≤ 总上限 + 直接验证 `truncate_chars` 在 24000 精确截断），修正后 70 passed。
- **迁移/初始化/治理**：`cargo test --offline --lib initialize::tests -- --test-threads=1` → **49 passed / 0 failed**（121.09s，`_logs/b700_initialize_tests2.log`，含 `schema_equivalence_lock`）；`cargo test --offline -p migration m20270101_000004 -- --test-threads=1` → **2 passed / 0 failed**（`_logs/b700_migration_tests2.log`，含 full Migrator up 种子行；首跑失败为测试 SELECT 未取 `update_by` 列却断言其值，补列后通过）；`cargo test --offline -p governance` → **27 passed / 0 failed**（`_logs/b700_governance_tests.log`）。
- **静态与文档**：`cargo fmt --all -- --check` EXIT=0（`_logs/b700_fmt_check.log`）；`cargo clippy --offline --lib --tests -- -D warnings` **EXIT=0**（15m47s，`_logs/b700_clippy.log`；仅 cargo 增量目录 GC 内部 warning，非代码告警）；`cargo clippy --offline -p migration --tests -- -D warnings` EXIT=0（11.61s，`_logs/b700_migration_clippy.log`）；`RUSTDOCFLAGS="-D warnings" cargo doc --offline --no-deps --document-private-items` EXIT=0（3m55s，`_logs/b700_doc.log`）。
- **前端**：`npx vitest run src/views/system/aiConfig/aiConfigPage.test.ts` → **9 passed**（`_logs/b700_vue_aiConfig_test.log`）；`npx eslint --max-warnings=0` 改动 5 源码文件 EXIT=0（`_logs/b700_eslint.log`）；`npx vue-tsc --noEmit` EXIT=0（`_logs/b700_vuetsc.log`）；`npm run build:prod` EXIT=0 且 `node scripts/check-perf-budget.mjs` EXIT=0（`_logs/b700_vue_build.log`、`_logs/b700_vue_perf.log`：首屏 JS 451.3/480、首屏 CSS 36.8/40、全部 JS 1951.9/1965、单 chunk 258.1/300、CSS 116.2/120）。
- **根仓守卫与三仓收尾**：`placeholder_flag_scan.py --gate` EXIT=0（652 生产文件 0 占位，`_logs/b700_placeholder_scan.log`）；`config_parity_scan.py --gate` EXIT=0（257 键零漂移，`_logs/b700_config_parity.log`）；其余 18 项守卫、ts 导出审计与三仓提交/CI 结果见主台账 §109 收尾记录。

### §10.4 对其它地方的影响与边界

- **向后兼容**：`/system/aiConfig` GET 增加四字段（旧前端忽略），PUT 四字段 `Option` 缺省/None 保留原值（旧客户端不会清空语义层）；`AiConfig` 结构体无新增配置字段（`config.toml`/`config_schema`/`governance` 无漂移）；`sys.ai.*` 四配额键与 `set_platform_values` 既有调用方行为不变；`tables`/`replay` 不读语义配置、不触达新表；新表迁移与启动兜底幂等且不改既有行。
- **成本与安全**：守卫失败至多重写一次（总 LLM 调用 ≤2），两次 usage 合并后由 handler 统一计费/扣 token 配额（失败路径同样扣减合并用量）；提示词模板追加在强制安全规则之后且 SQL 守卫仍在 LLM 之后执行，不可通过模板绕过租户/白名单/敏感列/软删/DP-01；字典读失败/行缺失降级不阻断主流程；补充块总长 24,000 字符防超大字典撑爆上下文。
- **边界（不冒充）**：真实 LLM 端点冒烟（G7）仍缺 OpenAI 兼容端点凭据（本地 axum 桩仅验证协议/守卫/重写链路，不等于真实模型质量）；本机无 MySQL/PostgreSQL 实例，schema 注释 SQL 与 TEXT 长文本存储由 CI 三库 Migration job 和代码审查覆盖（SQLite 已实测 >255 字可存）；E2b 企业凭据、E3 云 Redis CA、R4 云 KMS 仍外部阻塞；默认只跑本次会话定向测试（全量每 10 轮一次）。R6-U 完成后本机可执行代码项为 P3 R6-X/R6-P。
