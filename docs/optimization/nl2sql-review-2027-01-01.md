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
