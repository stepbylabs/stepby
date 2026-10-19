# 全链路核查优化方案（2026-10-05，实体表⇄前端 + 开源对比 + 旧方案落地核查）

> 三路并行深度分析 + 旧方案落地核查的汇总裁决。详细逐表/逐页/逐项目分析见三份配套报告：
> - `audit-entity-to-frontend-2026-10-05.md`（58 实体表逐表→前端链路）
> - `audit-frontend-to-entity-2026-10-05.md`（48 页组逐页→实体表链路，细化到按钮与 API）
> - `audit-oss-benchmark-2026-10-05.md`（国内外 8 主流开源后台功能对比）

## 一、旧核查优化方案落地核查结论（Phase A）

扫描 `mode-matrix-2026-10-05.md` / `switch-catalog-2026-10-05.md` 全部待办标记：
- mode-matrix：多→单残留（§5.25 已定性"语义正确无需清理"）、showTenantColumn 增强（§5.25 有意不做）——**全部闭环**
- switch-catalog：§5.24 历史标题引用 + 余量段（s3 已 RustFS 跑通 §5.28/§5.29、cluster 已端到端闭环 §5.31）——**全部闭环**
- **结论：§5.15-§5.33 旧方案无未执行项**。本方案（§5.34+）为新增分析轮。

## 二、三路分析汇总统计

| 维度 | 规模 | 链路完整 | 不合理 | 可增强 | 遗漏 |
|---|---|---|---|---|---|
| 实体表→前端 | **58 表**（99 迁移/291 路由/49 API 模块交叉验证） | 53（91.4%） | 2 | 3 | 0 |
| 前端页面→实体表 | **48 页组**（122 .vue→52 API→47 router） | 41（85.4%） | 5 | 2 | 0 |
| 开源对比 | 8 项目（RuoYi 系/JeecgBoot/gin-vue-admin/soybean 等） | 缺口 16 项（P1×2 P2×6 P3×8）+ **本项目领先 12 项** | — | — | — |

**整体健康度**：85-91% 链路完整、零断链遗漏——架构治理（开关规范/三层收敛/fail-closed）成效显著。

## 三、子代理结论核验修正（重要——不盲信 AI 审计）

| 审计发现 | 核验结论 | 依据 |
|---|---|---|
| E-01 `must_change_pwd` 前端零消费 | **不成立** | B4 布场链已闭环：`user.ts:201/213/225` 三处消费（alert/软提示 confirm/过期 confirm），§5.32 e2e 实测弹窗行为 |
| F-T-03 rotate-secret 无显式登记 | **不成立** | `permission.rs:723-732` 已登记 `system:oauth:client:edit`（D9 注释：复用 edit，不新造 perm）——agent 未匹配多行元组格式 |
| F-T-01 notice mark* 口径不一致 | **设计取舍，登记观察** | `permission.rs:496-497` 注释明确"标记本人已读为自助操作，仅登录认证"——自助语义正确 |
| F-T-05 logininfor/stats 权限漏改 | **成立，已修复** | 首页/仪表盘/工作台普通用户 403（要求 `monitor:logininfor:list`）→ 改 `monitor:dashboard:list` 对齐看板口径（m132） |

**教训**：AI 审计报告必须逐条代码核验后采信（三处误报均系格式匹配/上下文缺失）。

## 四、统一问题清单与优先级排序

### P0（已执行，本批）
| 编号 | 问题 | 修复 | 验证 |
|---|---|---|---|
| F-T-05 | `/monitor/logininfor/stats` 要求 `monitor:logininfor:list`，首页/仪表盘/工作台普通用户 403 | permission.rs:541 改 `monitor:dashboard:list`（对齐 m132 看板口径），注释说明 | logininfor 组 9/9 绿；e2e 功能 27 相关链路覆盖 |
| F-T-02 | reportBoard 写操作按钮无 v-hasPermi（后端硬校验 → 无权限用户点按钮才见 403） | 新建/删除/编辑开关加 `['tool:reportBoard:save']`（对齐 permission.rs:618-622 口径） | vue-tsc 绿 |
| F-T-07 | AI 面板提问按钮无 v-hasPermi（深链 fail-safe） | 加 `['ai:chat']`（对齐 ai:chat perm） | vue-tsc 绿 |
| E-02 | `sys_tenant_migration_map` 零消费不显性 | 实体头加状态警示注释（迁移回滚保护预留表，禁无设计读写） | clippy 绿 |

### P1（2026-10-06 深夜批：逐文件审计十项已全部执行；原三项仍待办）
**已执行（十项，2026-10-06）**：
1. ~~S-A-1 sys_tenant restore 非事务~~ **已事务化**：五步恢复（租户行/组织树/角色/域名/自建菜单）包进同一事务，缓存失效移到提交后（sys_tenant_service.rs）
2. ~~S-A-2 sys_role select_all/cancel_all 越权~~ **已补横向越权校验**：签名加 operator_tid + `ensure_user_in_operator_tenant`（跨租户 user_ids 403，平台 tid=0 放行），handler 传 `operator.tenant_id()`
3. ~~S-B-1 sys_oauth 出站零超时~~ **已加** connect_timeout 5s + timeout 30s
4. ~~F-MW-2 rate_limit 未归一化~~ **已改 MatchedPath**（路由模板，嵌入式 /prod-api 前缀不再失配）
5. ~~F-MW-3 oper_log query 污染~~ **已在 extract_record_id 内剥 query**（infer_business_type 用 matched_path 系审计误报）
6. ~~S-ST-1 s3 canonical URI 未编码~~ **已逐段 RFC3986 编码**（/ 保留为分隔符）
7. ~~F-VI-1 generateRoutes 吞异常~~ **已 re-throw**（守卫分类依赖上抛）
8. ~~F-VI-2 multipart header~~ **已删除**（浏览器自动 boundary）
9. ~~F-VI-3 TagsView typo~~ **已统一命名** + Settings focusable ×3
10. ~~F-MW-4 oper_log 快照同步查库~~ **定性为一致性设计**（before 快照须在 handler 前同步读，异步化破坏快照语义）——保留现状，异步化建议登记 P2

**仍待办（原 P1 三项 → 2026-10-06 二次批处置；~~划线~~ = §5.34-§5.35 已全部执行完毕，2026-10-06 复核确认）**：
1. ~~**E-03 `sys_shared_lock` ORM/裸 SQL 双轨**~~ **已定性 + 契约注释落地**（local_store.rs 抢占段头）：双轨是**设计选择**（shared_store 独立基础设施抽象，禁依赖 entity 层避免双向耦合；CAS 抢占需事务内精确语句序）——已写明"表结构演进须双维护"契约（entity 侧 ORM 消费 + local_store 侧裸 SQL 消费均在集成测试覆盖下）
2. ~~**F-T-02 剩余**~~ **已完成**：reportBoard 卡片行内删除按钮 + 空态添加按钮补 `v-hasPermi=['tool:reportBoard:save']`（工具栏/卡片/空态三处权限指令全覆盖）
3. **E-05 `sys_role.custom_sql`** ——**更优方案定性：不做 UI 入口**。角色级任意 SQL 是安全反模式（注入面/横向越权面全开）；数据范围自定义应由既有 `data_scope`（部门 scope）承担。处置：字段标记为预留（勿实现），若未来确有需求须以**结构化规则**（而非自由 SQL）重新设计——安全决策待福哥最终拍板

验证：clippy -D warnings 绿、shared_store 3/3、vue-tsc 绿。

### P2（立项排期，需设计）
4. ~~**E-04 `sys_config` 治理列无前端 UI**~~ **已闭环**（批次十九收尾三，2026-10-08）：列表治理列只读展示早已落地；本轮补编辑对话框治理区块（平台 v-if + Locked 禁用 + 治理变更二次确认）+ governance-locked 端点 + 集成四断言 + e2e F21 三断言——详见 audit-oss-benchmark 后记十六收尾三
5. **E-06**：`/monitor/operlog/stats-by-type`、`compliance-report` 前端未接（后端已就绪——审计大屏或报表页消费）
6. **OSS G-01 通用报表/大屏可视化**（P1 大工程）：JimuReport 对标——已有 echarts+拖拽仪表盘+PDF 导出 70% 基础件
7. **OSS G-02 工作流可视化设计器**（P1 大工程）：WarmFlow/Flowable 对标——flow 基础已有，需 Vue Flow 设计器
8. 沉睡字段激活：`login_ip/login_date`（登录日志页展示）、`expire_time`（租户到期可视化——已有三态部分）、`sys_report_board.enabled`

### P3（观察/低优）
9. OSS 其余 P3 八项（分片上传/OSS 动态配置/OTel/国密/移动端/消息模板等）——见 benchmark 报告
10. E-02 邻接：`sys_shared_kv` 内部基础设施表保持不暴露（设计正确）

## 五、本项目已领先能力（对比 8 样本，无对标者）
多租户三层能力收敛、43 项开关治理、审计合规全家桶（快照/大屏/合规 PDF/敏感操作独立限流）、XFF 信任链、Resilience 熔断+event_outbox、零依赖单机部署、TOTP+WebAuthn、SSO/OIDC 全套、IP 风控全家桶、备份恢复+租户自助导出、permission_deny_by_default fail-closed、实时日志+任务进度中心。

## 六、执行记录
- 2026-10-05：P0 四项全部执行完毕（F-T-05/F-T-02/F-T-07/E-02），vue-tsc + clippy + logininfor 组 9/9 绿
- 后续按 P1→P2 顺序滚动执行，每项遵守 AGENTS.md 开关规范七项联动

## 七、逐文件全量审计（§5.35，8 份分片报告覆盖 ~460 文件）

> 逐文件**真实读取**分析（非文件名推断），报告在 `file-audit/` 子目录，全部带行号佐证：

| 分片 | 文件数 | ✅ | ⚠ | 💡 | 报告 |
|---|---|---|---|---|---|
| axum common | 25（9224 行） | 15 | 2 | 8 | fa-common.md |
| axum middleware + logger/main | 16（7163 行） | 10 | 6 | — | fa-middleware.md |
| axum service 前半（user/role/menu/dept/post/config/dict/tenant） | 12（15406 行） | 9 | 3 | — | fa-service-a.md |
| axum service 后半（job/log/msg/oauth/sso/flow/backup/webhook 等） | 30 | 26 | 4 | — | fa-service-b.md |
| axum scheduler/storage/shared_store/config | 12 | 11 | 1 | — | fa-sched-storage.md |
| axum router + initialize + governance | 51（含 5818 行 initialize） | 43 | 6 | — | fa-router-init.md |
| vue api/utils/store/router/i18n | ~130 | 大部分 | 2 | 9 | fa-vue-infra.md |
| vue views/components/layout | 181（119 vue 节） | 160 | 20 | — | fa-vue-views.md |

**覆盖 ~460 文件、零断链遗漏；整体质量分布与三路审计一致（85-91% 健康）。**

### 已修复（本批）
1. **F-MW-1【P0 安全】RBAC 缓存旁路**：response_cache 挂在 permission 外层，白名单接口（dict optionselect）缓存命中直接返回、RBAC 从未执行 → 挂载块移至 permission 内层（执行序 auth→rate→idem→**permission**→oper_log→**cache**）+ menu_perm_contract 回归锁（admin 预热缓存 → DB 直插空白角色用户请求必须 403）
2. E-02 显性化（§5.34）

### P1 登记待办（按报告 Top 问题合并 → **§5.34-§5.35 十项全部执行完毕**，2026-10-06 复核逐项代码确认）
1. ~~**S-A-1 sys_tenant restore 非事务**~~（五步事务化+缓存后置已落地 sys_tenant_service.rs:1899+）
2. ~~**S-A-2 sys_role select_all/cancel_all_auth_users 横向越权**~~（ensure_user_in_operator_tenant 已落地 sys_role_service.rs:1465/1481）
3. ~~**S-B-1 sys_oauth 出站零超时**~~（connect_timeout 5s + timeout 30s 已落地 sys_oauth_service.rs:380-383）
4. ~~**F-MW-2 rate_limit 前缀归一化**~~（MatchedPath 路由模板已落地 rate_limit.rs:300-308）
5. ~~**F-MW-3 oper_log query 污染判定失效**~~（path_and_query 已落地 oper_log.rs:168-173）
6. **F-MW-4 oper_log 快照同步查库**——**定性为一致性设计**（before 快照须在 handler 前同步读，异步化破坏快照语义）——保留现状，异步化建议登记 P2
7. ~~**S-ST-1 s3.rs canonical URI 未 RFC3986 编码**~~（uri_encode + RFC3986 单测已落地 s3.rs:337/516）
8. ~~**F-VI-1 store permission.ts generateRoutes 吞异常**~~（re-throw 分类已落地，permission.test 12/12 绿）
9. ~~**F-VI-2 user.ts 手动 multipart header**~~（已删除）
10. ~~**F-VI-3 TagsView typo×3 + Settings focusable + MobileTabBar aria**~~（已修复）

### P2/P3 登记
- idempotency 注释矛盾（fail-open 文案 vs fail-closed 实现）、CORS 缺 idempotency-key 头、~~SCIM 公开端点无 rate_limit~~（已修 `scim_router.rs:5`）、~~404 JSON 字面量×2~~（已修 `router/mod.rs:400`）、initialize 双写未收口 + 5818 行拆分建议（10 模块清单见 fa-router-init §4.3）、~~scheduler msg_send_retry/report_sub_due 不在 cluster_mode 治理~~（**已修 2026-10-10 批三十**：三任务纳入 `cluster_mode` 治理 + 本地配置置 `single`；见 admin-console-audit-fixes §7.1）、~~flow/mmdb 闭包 panic 不释放整轮锁~~（**已修 2026-10-10 批三十**：`ClusterLock` 增 `Drop` 兜底，全部内置任务受益；见 §7.2）、oper_log 审计批量路径缺口（fa-service-a Top8）、i18n thread-local RAII、upload.rs 重复逻辑、permission 每请求 DB 查询缓存化、rules 静态 t() 批量（~20+ 例）

### 亮点沉淀（全仓正面范式）
oper_log HMAC 防篡改链（SETNX 链锁+乱序守卫+断点定位）、scheduler JobLockGuard RAII、SigV4 双锚点验证（官方向量+进程内假 S3）、TOCTOU 修复范式（三处）、缓存三件套（sys_dict）、settings 28 段缺省同源零漂移、~240 API 端点与 PERM_ROUTE_TABLE 零漂移、修复注释体系（F 编号可追溯）

## 八、NL2SQL 现状评估与 custom_sql 特殊场景分析（§5.38，福哥七问逐项）

### 1. NL2SQL 与大模型：需要，且后端已完整实现
`src/ai/`（provider.rs / service.rs / sql_guard.rs / handler.rs）——方案锚点 `topic-ai-nl2sql-v4-final-2026-09-23.md`（v4 收敛）。LLM Provider 抽象（`AiProvider` trait，当前实现 OpenAI 兼容协议：OpenAI / DeepSeek / Ollama / vLLM 均可）。**默认关闭**（`[ai].enabled=false`）。

### 2. 接入配置界面：未就绪（真实缺口）→ **【批七十一订正：缺口已闭合】**
- 后端 `[ai]` 段 8 键齐备：enabled / provider / base_url / api_key / model / max_rows(100) / timeout_secs(30) / allowed_tables（白名单表）
- api_key 支持 `AI_API_KEY` 环境变量注入（不落盘）
- **缺口**：**无前端配置界面**（config.toml 手工编辑；对比 ip_location 有完整管理页）。**立项建议（P2）**：AI 助手配置页（provider/base_url/model/allowed_tables 表单化；api_key 走后端信封加密存储同 id_token_secret 模式；配置变更热生效或提示重启）
- **b71 订正（2026-10-16，回代码实证）**：上述立项建议**已落地**——`src/views/system/aiConfig/index.vue` + `src/api/system/aiConfig.ts`
  （`GET/PUT /system/aiConfig` + `POST /system/aiConfig/test` 连通性测试）在线，且 `/system/aiConfig` 已进 e2e 负路径覆盖
  （b70 全量对账中的 400 探针即此端点）。本小节保留原文以存历史判断链，结论以本订正为准。

### 3. 大模型接入使用流程（当前实际流程）
1. config.toml 配置 `[ai]` 段（enabled=true + base_url + api_key + model + allowed_tables）
2. 平台层 `[ai].enabled` + 租户能力位 `ai.copilot` + 角色 `ai:chat` 三层放行
3. 前端 AI 面板（views/ai/panel，已就绪）提问 → `POST /ai/chat`（≤500 字）
4. 后端：白名单表 schema 构建（跨三方言读取列信息）→ 提示词强制 `WHERE tenant_id = {caller_tid}` → LLM 生成 SQL → `sql_guard` 四重守卫（只读单条 SELECT/表白名单/租户过滤/LIMIT 注入）→ 受控执行 → 返回 columns+rows+SQL

### 4. NL2SQL 怎么使用（用户视角）
登录 → 左侧菜单"AI 助手"（菜单 4100）→ 面板输入自然语言（如"最近 7 天新增了多少用户"）→ 返回生成的 SQL + 表格结果。**前置**：三层开关放行 + config.toml 已配 LLM + 提问涉及表在 allowed_tables 内。

### 5. 前置条件与前置功能
- **已就绪**：三层开关、PAT 拒绝、sql_guard、租户隔离、白名单 schema 跨三方言、前端面板、菜单/能力位注册、limit/timeout
- **缺口（P2 立项）**：①**配置界面**（上述）②**查询历史持久化**（当前结果不落库，仅 oper_log 记录请求——历史会话/常用问题/审计明细表缺失）③**token 用量观测**（LLM tokens 计费可见性）④**结果导出**（CSV/Excel 复用 operlog 导出模式）

### 6. 多租户：已充分考虑（三层 + SQL 层）
三层开关（平台 `[ai].enabled` → 租户能力位 `ai.copilot` → 角色 `ai:chat`）+ **SQL 层强制租户隔离**（提示词强制 + guard 兜底校验 `tenant_id` 注入，非平台调用者缺租户过滤即拒绝）+ PAT 会话拒绝（非交互 token 不获 AI）。

### 7. 数据保存：未持久化（当前设计如此，建议立项补齐）
执行结果（SQL/rows）**仅返回前端不落库**；审计面靠 oper_log（POST /ai/chat 已记录请求）。**建议 P2**：`ai_chat_history` 表（caller/questions/sql/tables/rows_count/duration/tokens），支持历史回看与审计深化。

### 8. custom_sql 特殊场景评估（主动分析，非甩回）
- **data_scope（部门维度 5 档）表达不了的**：按业务维度授权（如"销售只看自己名下客户"——需业务表关联）、按状态/时间窗条件——**场景真实存在**
- **但最优方案不是 custom_sql（角色级任意 SQL）**：安全反模式无守卫；业界成熟方案 = **结构化数据权限规则引擎**（JeecgBoot"数据权限规则"模式：规则编码+字段+操作符+值，查询改写期注入）
- **与 NL2SQL 关系**：**不同赛道不重复**（NL2SQL=问数输出给用户看；数据权限=框架层过滤一切查询）；但 **sql_guard 模式可复用**——未来若实现结构化数据权限规则，其执行层可参考 sql_guard 的白名单+改写+守卫范式
- **最终定性（2026-10-13 订正）**：custom_sql **已实现为受限白名单解析**（`common/custom_scope.rs`：
  状态机切分 + 载荷显式拒绝 + 列白名单 + 参数化 + fail-closed，14+ 单测；消费面 = `sys_user_service`
  列表/导出），**有意不开放写入入口**（防自由 SQL 反模式）——原"不实现/预留"口径**过时作废**
  （早于 `custom_scope` 白名单落地）。数据权限精细化由 **DP-01 结构化规则引擎**
  （`sys_data_rule` + `sys_role_data_rule`，§5.53 已落地）承担。详见
  `enterprise-delivery-remaining-2026-10-13.md` D-2。

### 9. 本轮新增立项建议（汇总）
| 编号 | 项 | 优先级 | 工程量 |
|---|---|---|---|
| AI-01 | AI 助手配置界面（provider/base_url/model/allowed_tables/api_key 加密存储） | P2 | 中（1-2 天，参照 ip_location 管理页模式） |
| AI-02 | ai_chat_history 查询历史持久化 | P2 | 中（表+service+面板历史页签） |
| DP-01 | 结构化数据权限规则引擎（custom_sql 的最优替代，替代而非实现） | P2 | 大（需独立方案文档） |

## §5.47-§5.49 追加记录（2026-10-06，开关×三模式核查与 AI-02 重放）

- §5.47 AI-01/02 交叉矩阵：`ai_config.rs::test_ai_config_across_deployment_modes`（单机/服务器/多租户租户面/热关闭四场景）
- §5.48 全量开关正交性实证：`switch_modes.rs` 六用例（单机模式 management=false 下 PAT/AI/注册/docs/metrics 关闭态 + 能力位平台面 backup 200 + 租户语义对照 403）——实证 switch-catalog"租户域联动、其余正交"声明
- §5.49 AI-02 重放补全：POST /ai/replay（本人行校验+SQL 重过 sql_guard+受控执行+失败留痕拒重放）+ 前端历史区重放按钮 + C 菜单 4116 管理视图（monitor/aiHistory，平台跨租户筛选）
- 验证：ai_config 7/7、switch_modes 6/6、menu_perm 2/2、capability 7/7、i18n 55/55、vue-tsc/clippy 绿

## §5.54-§5.55 追加记录（2026-10-06 晚，sea-orm 2.0 与 SQL 迁移边界）

### DP-02 sea-orm 2.0 升级（§5.52，axum 3ad0855）
- sea-orm/migration 1.1→2.0、sqlx 0.8→0.9；~250 处调用点适配（raw 变体/InsertManyResult/non_exhaustive/SqlSafeStr 审计）
- **架构收益**：类型化 SeaQuery 语句与裸 SQL 分层——全局 SQL 拦截（DP-01 深化）从字符串解析变为安全 AST 操作

### DP-01 数据权限规则引擎（§5.53，axum 594b050/0897e32）
- 迁移 m20261006_000002（sys_data_rule + sys_role_data_rule + 菜单 4117-4122）
- DataRuleService：5 值类型 × 8 操作符、多规则 OR 合并、Option<Condition>（None=不注入——规避空 Condition::any() 恒假陷阱）、fixed 值类型感知绑定（规避 SQLite/PG TEXT vs INTEGER 排序陷阱）
- 业务接入：sys_user 列表/导出双入口（P0-1 同口径）；管理面三端点 + 前端管理页
- 存量库兜底：ensure_data_rule_tables（幂等建两表+菜单种子）
- HTTP 冒烟 6/6（存量库兜底实证 + camelCase 契约修复实证）

### SQL→ORM 迁移边界归档（§5.55，全仓 221 处生产 raw SQL 盘点）
**必须保留（~200 处，全部有架构/性能/安全理由）**：
1. initialize/mod.rs 149 处——存量库兜底（DDL/幂等 seed/方言动态 SQL，启动兜底本质）
2. shared_store/local_store.rs 30 处——local 档纯 SQL 承载（架构设计：shared_store 禁依赖 entity 层）
3. ai/service.rs 10 处——NL2SQL 受控执行（动态 SQL 是功能本质，sql_guard 四重守卫是安全边界）
4. gen_table.rs 2 处——PRAGMA/information_schema 元数据查询（方言特定）
5. count_unread 1 处——DB-13 性能决策（子查询合并往返减半），参数化已安全
6. update_children_ancestors_conn 1 处——DB-12 性能决策（REPLACE 批量 O(1)），方言 REPLACE 函数 + 参数化
7. find_read_users_page 1 处——三表 JOIN + 动态排序 VO（参数化 + like_escape，注入面已消除）
8. redis_store 3 处——shared_store 组成部分

**已迁移（3 处，§5.55）**：
- sys_notice_read mark_read/mark_read_batch：三份手写方言 UPSERT → sea-query OnConflict 生成
- **实证教训**：insert_many 路径的无目标 on_conflict_do_nothing() 对 SQLite 未注入 ON CONFLICT 子句（UNIQUE 冲突上抛）——必须用带目标列的 on_conflict_do_nothing_on([cols])；TryInsertResult::Conflicted 是正常路径不得上抛
- 余量 ~15 处散点经逐一复核为误命中（ORM 调用/DTO/注释）

### E-06 复核（20:33）
stats-by-type（audit-dashboard index.vue:341）与 compliance-report（api/monitor/operlog.ts:30）**前端均已接入**——原登记过时，关闭。