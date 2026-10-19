# Stepby 多租户与全链路核查优化方案 v2（2026-10-03）

> **触发**：福哥指令「从实体表逐个往前分析（每个表都要有真实的分析记录）到前端界面的整个链路；从前端界面逐个往后分析（每个界面都要有真实分析记录，细化到操作和功能）到数据库的实体表；分析国内外开源后台管理项目功能与缺口——记录详细信息到新的多租户核查优化方案」。
> **方法**：4 个并行审计（逐表取证 / 逐页面取证 / 15+ 开源项目对标 / 既有方案核查），全部回代码真值取证，禁止文档摘抄式结论。
> **样本**：54 张实体表（真实枚举 sqlite_master）× 317 路由 × 280 前端 API × 130 个 .vue（100 有路由页面 + 30 子组件）。
> **详细记录**（本文引用为正式附件，逐表/逐页明细全量在此）：
> - 附件一：`link-audit-2026-10-03-1-tables.md`（逐表记录 + 问题清单，23KB）
> - 附件二：`link-audit-2026-10-03-2-views.md`（逐页面记录 + 操作级明细，38KB）
> - 附件三：`link-audit-2026-10-03-3-benchmark.md`（对标功能域矩阵 + 缺口清单，13KB）
> - 前版：`TENANT-LINK-AUDIT-2026-09-29.md`（09-29 版结论仍有效：双向零孤儿、零假入口、22 表无前端租户感知系设计如此）

---

## 一、实体表 → 前端链路逐表记录（附件一摘要）

54 表全量逐表记录见附件一。链路整体质量：**级联删除整体质量高**（dept/role/menu/notice/post/oauth-client/scim 均有事务级联或阻断校验），短板集中在 user/tenant/provider 三处跨表清理与日志表索引。

### 1.1 🔴 安全级（本轮必修）

| # | 问题 | 证据 | 影响 |
|---|---|---|---|
| S1 | **被删用户的 PAT 仍可用**：verify_token 不校验属主 del_flag/status，且 delete_user 清理清单无 sys_pat（PAT 可永不过期） | `sys_pat_service.rs:294-314`、`sys_user_service.rs:1793-1802` | 已删用户令牌持续访问 API |

### 1.2 🟠 级联清理缺口（本轮必修）

| # | 问题 | 证据 |
|---|---|---|
| C1 | 用户软删遗留 sys_user_credential（含 passwd 哈希）/sys_user_pref/sys_oauth_user | `sys_user_service.rs:1793-1802` |
| C2 | 租户删除未级联软删 sys_tenant_domain/sys_tenant_menu（域名解析链路可能命中已删租户） | `sys_tenant_service.rs:1683-1760` |
| C3 | OAuth Provider 删除遗留 sys_oauth_user 孤儿绑定（对比 client 删除有级联 `sso_service.rs:2299`） | `sys_oauth_service.rs:558-575` |
| C4 | WebHook 删除日志清理 `let _` 吞错且无事务 | `sys_web_hook_service.rs:638-641` |
| C5 | 报表删除 sub 逐条循环无事务（与 R8-API-008 既有原子事务模式不一致） | `sys_report_service.rs:587-595` |

### 1.3 🟡 索引与性能

| # | 问题 | 证据 |
|---|---|---|
| I1 | flow_demo_doc 恒定 tenant_id 过滤但无 tenant_id 索引 | `repository/flow_demo_doc.rs:72,137` + PRAGMA |
| I2 | sys_web_hook_log 按 status/event_type 过滤无索引（日志表持续增长） | PRAGMA + repository 列引用 |

### 1.4 🔵 增强点（前端承接后端已有能力）

- **排序透传**：后端 24 表已支持动态排序（`common/sort.rs` 白名单），前端仅 4 页透传 → 9 个大数据页需补 sortable（详见 §二.2）。
- **导出补齐**：消息日志/webHook 日志/前端错误/通知/任务等 7 个大表页面缺 Excel 导出。
- **批量能力**：scimGroup 仅单条删除。

---

## 二、前端界面 → 数据库链路逐页面记录（附件二摘要）

130 个 .vue 全量登记，逐页含操作清单→API→handler→表（附件二）。**积极结论：孤儿按钮 0、断链 API 0（250+ URL 三向对账闭合）、权限孤儿 0（135 标识全可授出）、i18n 硬编码 0、删除确认/loading/catch 基线全量合格。**

### 2.1 问题统计（41 条：P1 严重 ×2 + P2 建议 ×39）

| 模块组 | 条数 | 模块组 | 条数 |
|---|---|---|---|
| system 核心（user/role/post/dept/menu） | 8 | monitor | 7 |
| tenant/oauth/scim | 6 | tool/dashboard/全局横向 | 5 |
| dict/config/notice/message/webHook/task/report/flow/file/backup/rateLimit | 15 | | |

### 2.2 P1 严重与高价值建议（TOP）

| # | 问题 | 证据 |
|---|---|---|
| V1 | 排序透传缺口实锤：后端 sort.rs 已接入 20 个 service，前端仅 operlog/logininfor/gen 3 处透传，job/log、msg/log、webHook/log、user、frontendError 等 17+ 列表空挂 | `sort.rs:1-128` + service/ 全量 grep |
| V2 | sys_job_log 无表头排序——膨胀最快日志表，排序收益最大 | `views/monitor/job/log.vue:107` |
| V3 | reloadXdb IP 库更新能力无前端入口，只能手工调 API | `handler/ip_location_handler.rs:293` |
| V4 | 种子含 `monitor:online:batchLogout` 但 UI 无批量强退入口（能力空挂） | migration 种子 vs `views/monitor/online/index.vue` |
| V5 | flow 加签/转办用 el-input-number 手填 userId，应为用户选择器 | `views/system/flow/index.vue:228` |
| V6 | 租户包导出跨模块借用 `system:backup:export` perm，语义易混 | `views/system/tenant/index.vue:187` |
| V7 | msg/log、webHook/log 两类投递日志均无时间范围筛选 | 附件二 §message/webHook |
| V8 | task「查看备份」跳转不带任务上下文，running 进度无自动刷新（useAutoRefresh 基建已存在未接入） | `views/system/task/index.vue:292` |
| V9 | `monitor:operlog:query` 菜单可授但 PERM_ROUTE_TABLE 无实效路由；file:copy/download 后端仅登录门槛 | `middleware/permission.rs` |
| V10 | el-select aria-label 覆盖 0/95（a11y 专项，登记规模） | 附件二 §全局 |

---

## 三、国内外开源/专业后台管理对标（附件三摘要）

调研 15+ 项目（RuoYi-Vue3 / JeecgBoot / gin-vue-admin / vben / soybean / pure-admin / Ant Design Pro / React-Admin / Refine / Django Admin / Filament / NocoDB / Appsmith / ToolJet + SOC2/等保与租户计费最佳实践）。

**结论**：15 项缺口（高价值 5 / 中 6 / 低 4；体量 S×5 / M×9 / L×1）。认证安全、组织架构、租户、代码生成、消息中心**无缺口**（持平或超出对标基线）。定位外登记不做：SaaS 计费、多数据源管理、AI 应用平台（NL2SQL 维持暂缓）、微前端/SSG。

**高价值缺口 TOP（对标来源 + 体量）**：

| # | 缺口 | 体量 | 本轮处置 |
|---|---|---|---|
| G1 | OpenAPI 文档 + Swagger-UI 内嵌单二进制（utoipa） | M | ✅ **已落地**（订正于 §5.8：docs.rs rust_embed 自托管 static/swagger-ui，无 CDN 依赖；本行原"登记待拍板"为陈旧失真） |
| G2 | 审计命令面板 Cmd+K（导航+快捷操作，纯前端） | S | **本轮执行** |
| G3 | 数据变更留痕 before/after 字段级 diff | M | 登记待拍板 |
| G4 | 审计日志防篡改（append-only+HMAC 链）+ 合规导出 | M | 登记待拍板 |
| G5 | 事件目录 + 订阅过滤 + 测试发送（Webhook 增强） | M | 登记待拍板 |
| G6 | AK/SK 签名开放 API（复用 PAT 扩 HMAC） | M | 登记待拍板 |
| G7 | 跨资源全局搜索（白名单聚合） | M | 登记待拍板 |
| G8 | 告警规则引擎（阈值→消息中心联动） | M | 登记待拍板 |
| G9 | 健康检查面板 + 环境标识横幅 | S | **本轮执行** |
| G10 | 页面水印 + 敏感数据脱敏展示 | S | **本轮执行** |
| G11-15 | 连接池/慢SQL监控、Cron 预览、套餐用量配额展示、字段级权限（L 远期）、大屏设计器（L 远期） | S~L | Cron 预览/配额展示 **本轮执行**，其余登记 |

---

## 四、执行决定

**本轮执行**（见 `admin-console-audit-2026-10-03.md` §三 排序）：S1 + C1-C5（级联清理与事务化）+ I1-I2（索引迁移+幂等兜底）+ V1-V8（排序透传批量/筛选/入口补全）+ A1-A2（1D 核查 A 级）+ G2/G9/G10/G14/G15（S 级功能补充）。
**登记待拍板**：G3-G8（M 级架构项，G1 已于后续落地见 §5.8 订正）、ZERO-DEP v5（整方案）、el-select aria 专项（V10，量大）、G11 连接池监控（M）。

---

## 五、2026-10-04 增量核查与执行记录（v2.1）

> 触发：福哥指令「深入核查方案落地执行情况 → 按推荐方案执行所有剩余项 → 实体表/前端界面双向链路增量分析（每表/每界面真实记录）→ 开源对标缺口更新」。
> 落地核查方法：逐项回代码取证（Explore 子代理全量取证）+ 双向链路 6 张新域表补录（附件一 §五）。

### 5.1 落地核查结论（原执行项 19 项，17 项已落地）

S1 / C1-C5 / I1-I2 / V1-V7 / G2 / G9 / G10 / G15 / A1 / A2 全部 ✅ 已落地（证据链见取证报告）。
仅剩两处非缺陷性收敛项，经评估**维持登记不改造**：
- **V8 ◐**：task 页自动刷新为条件轮询自实现（running 时 5s 轮询、结束自停），与 useAutoRefresh 的固定间隔语义不同——条件启停是更贴场景的实现，非欠账；
- **V1 ◐**：排序透传 14 页手写工作正常，useCrudTable 全局收敛需重构 14 页（风险 > 收益），增量策略登记。

### 5.2 本轮（2026-10-04）新发现与修复（6 张新域表补录 → 全部落地）

6 张表逐表取证见附件一 §五（sys_alert_rule / sys_audit_change / sys_report_board / sys_role_field_perm / sys_token_revocation / sys_webhook_event）。
发现 5 项真实问题，**本轮全部修复**（R-1…R-5 回执见附件一 §5.7）：
1. **sys_token_revocation 过期行无限累积** → 内置调度任务 `tokenRevocationCleanup`（每日 04:30）；
2. **sys_role_field_perm 角色删除孤儿行** → delete_role/delete_roles 事务内级联清理；
3. **sys_alert_rule 无 enabled 索引** → 迁移 m20261004_000001 + 兜底；
4. **sys_alert_rule 导出分页截断** → EXPORT_MAX_ROWS 全量口径；
5. **sys_webhook_event.enabled 死配置** → 菜单 3564 + PUT /enabled 端点 + 订阅/测试发送闸门 + 前端目录开关（语义：停用拒绝新订阅与测试发送，存量 hook 派发不中断）。

登记维持：sys_audit_change 覆盖面按域渐进接入（dept/dict/menu/job/notice/tenant）、report_board 增删改未接审计（随覆盖面推进）、webhook 目录对话框排序透传、订阅下拉远程搜索（16 事件无实害）。

### 5.3 B 级剩余项处置（源自 _audit-4-plan-verify）

| # | 项 | 处置 |
|---|---|---|
| B1 | ZERO-DEP v5 整方案 | 登记待拍板（维持） |
| B2 | gitee remote 明文 token | **登记不动**：push 依赖该 token（git.exe 沙箱受限仅用户终端可执行），改 credential 链路可能破坏既有 push 流程，需福哥拍板后自终端操作 |
| B3 | useTableColumns 全量接入 | **登记维持**：composable 就绪但 0 视图使用属"需求未验证"，强制接入有为接而接之嫌，待真实诉求驱动 |
| B4 | 强制首登改密 | ✅ **本轮落地**（开关式，默认 false = 现有行为零变化）：m20261004_000003（sys_user.must_change_pwd 列 + admin 标记 + sys_config `sys.user.forceFirstLoginChangePwd` 种子）+ is_default_modify_pwd 真实计算（替代历史恒 false 死代码）+ GetInfoVo.mustChangePassword 服务端判定（对齐 showTenantColumn 单点范式）+ update_user_password 清标志 / reset_user_pwd 置回 '1' + 前端 store/路由守卫/强制 alert + i18n 双语。改密成功 → pwd_ver 失效重登 → 标志已清自然放行（闭环） |

### 5.4 开源对标增量（附件三补注）

10-04 新增落地进一步抬高水位：告警规则引擎（G8）、变更留痕+审计链防篡改（G3/G4）、事件目录+订阅过滤（G5）、AK/SK 开放 API（G6）、全局搜索（G7）、大屏看板（v1）、字段级权限（G14）均已超出 15+ 对标项目的中位线。剩余高价值缺口仅 OpenAPI 文档内嵌（G1，登记待拍板——依赖决策）与 Cmd+K 之外的少量 S 级项（已全落地）。**认证安全、组织架构、租户、代码生成、消息中心五域维持"无缺口"结论**。

### 5.5 P0-P2 改进方案执行记录（2026-10-04 晚，接 §5.2 处置复查）

> 触发：福哥指令「分析登记未处理项是否有更好的解决方案 → 按建议执行全部 P0/P1/P2」。逐项再评估后识别出 5 项"比登记不动更优"的方案，全部落地：

| 优先级 | 项 | 更优方案 → 落地 |
|---|---|---|
| **P0** | 审计覆盖面（原"按域渐进"） | **收敛器先行**：`sys_audit_change_service` 新增 `audit_insert/audit_update/audit_delete` 三个快捷入口（一行调用替代 18 行三步样板），接入 **dept/dict_type/job 三域 9 处**（dict add/edit 原无事务 → 补事务包装；dict_type delete 与 job delete/delete 增加 `operator: &str` 参数 + handler 同步；dept delete 同）。端到端单测 `audit_helpers_write_correct_action_semantics`（同一事务三连写 → action 语义/操作人回查/脱敏/diff 全断言）。dict_data 明细行登记渐进 |
| **P1a** | V1 useCrudTable 排序收敛 | **增量收敛**：composable 增加可选 `supportsSort`（默认 false 存量零变化），开启后 sort-change → 透传 orderByColumn/isAsc + 重置第一页；新增页面自动获得排序。5 个新单测。存量 14 页不动 |
| **P1b** | webhook 目录排序透传 | 目录对话框 3 列 `sortable="custom"` + sort-change 透传（对齐手写页样板），后端白名单能力闭合 |
| **P2a** | B3 useTableColumns 0 视图 | **样板页先行**：用户管理页（16 列大表）接入列显隐偏好持久化（pageKey=`system:user`），替换手写恢复/写回；其余页面待样板验证后推广。RightToolbar"至少保留一列"为 composable 设计收紧（行为差异已记录） |
| **P2b** | B2 gitee token 明文 | **一键脚本交付**：`scripts/migrate-gitee-credential.ps1`（读 URL token → git credential approve 入凭据管理器 → 重写 remote URL 去 token → helper 通路验证；原 URL 备份至 .git/gitee-remote-backup.txt），用户终端一行执行完成迁移 |

**维持最优、不执行**（再论证结论）：B1 零依赖 v5（晚拍板期权价值为正）、G1 OpenAPI 内嵌（utoipa 已有，缺的仅是 dist 资产入库决策）、V8 条件轮询改造（倒退）、C4 SSE / C5 PWA / C1 importData / C2·C3·C9 架构池（理由均成立）、C8 el-select aria（推荐路径=全局 AppSelect 封装，需独立评估影响面）。

**验证**：cargo test --lib 全量（--test-threads=4）、clippy -D warnings、vue-tsc、vitest（本轮后全绿，见 admin-console-audit §6.5 终态）。

### 5.6 审计覆盖收官：全业务域接入（2026-10-04 深夜，接 §5.5 P0 渐进项）

- **五域 15 处接入**（收敛器红利：每处一行调用）：dict_data(3)/notice(3)/menu(3，权限敏感最高价值；update_menu_sort 纯排序微调按约定跳过)/post(3)/tenant(3)。**审计覆盖域 7→12，达成全业务域留痕**（业务配置实体全部覆盖）。
- **影响面同步修复**：dict_data 三方法与 notice/menu/post 各 delete 补事务包装或事务内插入；`delete_dict_data/delete_notice/delete_posts/delete_menu` 签名加 `operator: &str` + 4 个 handler 同步（delete_menu 的 handler 补 Operator 提取器）；新增 `SysDictDataRepository::soft_delete_many_conn`；scheduler 调 add_notice 传 `"system/scheduler"`（系统动作留痕语义）。
- **代码真值修正**：tenant 主键为 `tenant_id`（非 id）；tenant edit 原本无事务 → 已补包装；tenant edit 的根部门同步/角色菜单裁剪仍为事务外独立写（预存架构，未越界扩大）。
- **webhook enabled 端到端集成测试**（`test_webhook_event_enabled_chain`）：停用 → 目录 enabled=0 → 新订阅 400（事件键不在目录口径）→ test-send 400 → 启用恢复订阅成功 → 非法值 400/不存在 404 全断言；**测试事实修正**：目录键为新式 `user.created` 系（旧 `login_failure` 系不在目录），4xx 断言须走 `send_raw(auth_json_request(...))` 原始请求模式（post_json 遇非 2xx 直接 panic）。
- **验证**：cargo test --lib **1177/1177**（--test-threads=4）、clippy -D warnings 绿。

### 5.7 B3 推广落地 + e2e 回归补强（2026-10-04 深夜二批）

- **列显隐推广三页**（vue `8917446`，fe-cols-rollout 子代理）：登录日志（9 列）/操作日志（8 列）/定时任务（9 列）接入 useTableColumns（pageKey=`monitor:logininfor|operlog|task`），严格对齐用户管理样板（双 watch 防回写环 + 至少一列守卫）；排序透传/导出/批量/轮询全部未动。typecheck + vitest 885 + eslint 绿。**已知权衡**：新接入页不传 RightToolbar storage-key（单源 userPrefs，避免双写）；样板用户页的 `storage-key="user-list-columns"` 为历史迁移遗留存在双源（登记后续清理）。
- **e2e feature 83**（vue `1dfb7da`）：webhook 目录停用/启用 API 全链路 12 项断言（与后端集成测试同逻辑双环境独立验证），`--feature=83` 单跑 **12/12 PASS**。e2e 运行要点：需 `STEPBY_TEST_USER/PASS` 环境变量；**后端须为最新编译产物**（start-backend.mjs 直接跑 target/debug exe，改代码后必须先 Stop-Process 杀旧进程再 cargo build 再起——exe 被运行进程锁定时 build 会 os error 5）。
- **登记（轻量）**：列显隐 UI 级 e2e（RightToolbar 交互链路）暂缓——存储/恢复逻辑已有 vitest 覆盖（settings.test.ts + 双 watch），UI 交互 e2e 需 RightToolbar 选择器样板侦察，边际价值低，待页面推广稳定后补。（注：该项已于 §5.8 由 feature 84 落地关闭）

### 5.8 G1 登记失真订正 + e2e feature 84/85（2026-10-04 深夜三批）

- **⚠ G1 登记失真订正**：此前多轮将「OpenAPI 文档内嵌（G1）」登记为"待拍板（dist 资产入库决策）"——**经 docs.rs 源码核验为陈旧失真**：Swagger UI 已完整落地——`/swagger-ui` 页面路由 + `/api-docs/openapi.json` + `rust_embed` 嵌入 `static/swagger-ui/`（swagger-ui-bundle.js 1.5MB / css / preset 三件套，本地自托管**无 CDN 依赖**，单二进制分发一致）。**G1 从登记清单移除（已落地）**，15+ 对标结论修正为"对标缺口清零"。
- **e2e feature 84（UI 级）**（vue `85082e6`，fe-e2e-8485 子代理）：定时任务页列显隐全链路 9/9 PASS——RightToolbar 列设置交互（选择器复用 feature 63 模式）→ 取消勾选列消失 → reload 后仍隐藏（localStorage user-prefs 持久化断言）→ 恢复勾选列回归。B3 推广三页的 UI 回归保障补齐。
- **e2e feature 85（API 级）**：强制首登改密全链路 **17/17 PASS**（测试用户方案，全程未动 admin 密码）——建用户 → resetPwd 置标志 → 开关关闭基线（mustChangePassword=false）→ 开关置 true → 重登 true → updatePwd → 新密码重登 false（标志清除）→ 开关恢复 false + 删测试用户。B4 机制的 e2e 回归保障补齐。
- **环境要点**：8080 嵌入式前端 dist 为 10-02 旧产物时 feature 84 会 FAIL（RightToolbar 不渲染新列设置）——已 `vite build --mode embedded` 重建同步 `frontend-dist/`（debug ServeDir 热生效；该目录两侧 gitignored）。
- **运行注记**：本轮会话出现一次工具输出与所发命令不符（疑似输出污染），已用 Grep/干净命令复核全部关键真值后采信；凡关键结论均回源码取证。

### 5.9 B1 零依赖部署拆解追认 + 冷启动 CI 落地（2026-10-04 晚四批，接登记项再评估）

- **§8 五项"待拍板"全部被实施追认**（回源码核验）：①LocalStore 纯 SQL（local_store.rs 实证）②档位 `auto|local|redis`（resolve_mode 实证）③S1 权威层两档共用（redis_store 双写 + 启动回填实证）④S1 落 DB（password_version/token_revocation 实证）⑤零配置引导（settings.rs 2611-2719：`data/secret.key` 生成复用 + 零配置默认 SQLite+local 实证）。**B1 从"待拍板"改判"已实施"**——方案文档 §8 与代码的时差即失真源。
- **唯一剩余缺口补齐**：§6 验收"不起 redis 的冷启动 CI 流水线"——`ci.yml` 追加 `cold-start` job（空运行目录零 env → debug build → 后台启动 → /captchaImage 探活 → /login 可达 → **data/secret.key 自建断言**）。
- **零配置冷启动本地冒烟实证**：空目录 + 清空 env → **2s 就绪** → captchaImage 200（uuid 36 位）→ `data/secret.key` 与 `data/` 自动生成 ✓——"空目录双击就能运行"核心承诺成立（G4/G5/G6 实测关闭）。
- **tenant edit 附属链路审计收官**：根部门同步由事务外独立写**移入租户事务**（修复"租户行已提交、根部门同步失败"的不一致窗口）+ sys_dept 审计留痕；converge_tenant_role_menus 判定为套餐变更从属动作（sys_tenant UPDATE 留痕已含 packageId），不重复留痕（登记说明）。
- **B1 剩余登记项清零**；本方案仅余"切换专项 e2e 双向各一轮"（部署期验收，随发布执行）。

### 5.10 切换专项双向演练通过 + 演练脚本入库（2026-10-04 深夜五批，B1 验收收官）

- **切换专项双向演练真实执行通过**（B1 验收最后一环，不再等发布）：
  - **redis→local**：改密后旧 token 401（redis 档 pwd_ver）→ 切 local 档后新密码登录 200、local 会话正常、**local 档改密后旧 token 仍 401（S1 两档语义一致）**；
  - **local→redis**：local 档期间的改密在 redis 档**登录 200（DB 权威层跨档保持）**、中间代旧密码仍 401、鉴权守卫 401；
  - config.toml 备份后字节级恢复（Compare 断言 0 差异）、测试用户演练后删除、全程未动 admin 密码。
- **演练脚本入库**（axum `0ca7d13`）：`scripts/switch-drill.ps1`（阶段化 Assert 计数 + config 备份恢复 + 测试用户清理，UTF-8 BOM；凭据走 `STEPBY_TEST_USER/PASS` 环境变量规约）——切换专项可随时重放。
- **storage-key 双源清理**（vue `af8a184`）：用户管理页移除历史 `storage-key="user-list-columns"`（与 userPrefs 双源并存的历史迁移遗留），列显隐持久化单源化。
- **B1 验收状态：全部验收项关闭**（§6 表全绿 + 切换专项双向实测）。ZERO-DEP 方案至此**实施完毕**，仅剩治本路线（P2 短 TTL AT）与不做项维持原判。

### 5.11 C8 订正关闭 + 本会话改动 e2e 回归子集通过（2026-10-04 深夜六批）

- **C8（el-select aria）订正关闭**：源码统计 views 117 文件 aria-label **181 处**（覆盖 105 处 el-select）——admin-console §6.4"48 文件全量补齐 + i18n 双语"属实，**C8 早已执行完毕**，"登记轻量"表述为失真（与本会话 G1 同类：登记态与代码态时差）。AppSelect 全局封装组件方案**取消**（存量已合规，无再封装必要）。
- **本会话改动 e2e 回归子集**：`--feature=6,23,52,65,83`（任务进度/用户角色菜单 CRUD/用户管理全 UI 链/定时任务行操作/webhook 目录开关——覆盖本轮全部改动页面）经 8080 嵌入式前端（最新 dist）真实浏览器执行：**53 条断言 0 FAIL**——storage-key 单源化/列显隐推广/running 轮询/webhook 开关均无回归。
- **本会话累计收官**：审计 12 域全业务、B3 推广+UI e2e、B4 全链、B1 零依赖实施+验收+切换演练、P0-P2 改进方案、G1/C8 订正关闭——**登记台账全部清账**。

- **列显隐推广三页**（vue `8917446`，fe-cols-rollout 子代理）：登录日志（9 列）/操作日志（8 列）/定时任务（9 列）接入 useTableColumns（pageKey=`monitor:logininfor|operlog|task`），严格对齐用户管理样板（双 watch 防回写环 + 至少一列守卫）；排序透传/导出/批量/轮询全部未动。typecheck + vitest 885 + eslint 绿。**已知权衡**：新接入页不传 RightToolbar storage-key（单源 userPrefs，避免双写）；样板用户页的 `storage-key="user-list-columns"` 为历史迁移遗留存在双源（登记后续清理）。
- **e2e feature 83**（vue `1dfb7da`）：webhook 目录停用/启用 API 全链路 12 项断言（与后端集成测试同逻辑双环境独立验证），`--feature=83` 单跑 **12/12 PASS**。e2e 运行要点：需 `STEPBY_TEST_USER/PASS` 环境变量；**后端须为最新编译产物**（start-backend.mjs 直接跑 target/debug exe，改代码后必须先 Stop-Process 杀旧进程再 cargo build 再起——exe 被运行进程锁定时 build 会 os error 5）。
- **登记（轻量）**：列显隐 UI 级 e2e（RightToolbar 交互链路）暂缓——存储/恢复逻辑已有 vitest 覆盖（settings.test.ts + 双 watch），UI 交互 e2e 需 RightToolbar 选择器样板侦察，边际价值低，待页面推广稳定后补。

### 5.12 P0 gen 域收官 + P1a 升级试点 + P2a label 修复（2026-10-04 深夜七批）

- **P0 gen_table 域接入**（axum 204a35a）：import_tables 事务内逐表 `audit_insert`（列明细随表行快照语义覆盖）/ delete_tables 事务内逐表 `audit_delete`（before 快照）——**审计覆盖 12→13 域**；`update_table`（列先删后插多步写、无事务）登记待结构优化（先事务化才谈审计，超出审计接入范畴）。
- **P1a supportsSort 升级**（vue 01cd0d2）：排序由独立 ref 改为**直接写 queryParams**——syncQueryToUrl 自然同步（刷新不丢）+ resetQuery 自然清空，与存量手写页语义对齐（消除"composable 排序不进 URL"设计缺口）；试点 notice 页改造（手写 sort-change 删除）；role 页核验为手写页（非 useCrudTable 消费页）回退维持手写。
- **P2a label 语言切换修复**（同提交）：useTableColumns 新增可选 labels 工厂 + bindLabels(target)——labelMap 随 locale 重算、仅更新 label、visible 偏好保留；4 个已接入页（user/logininfor/operlog/task）全部接入，修复"label 为 setup 时 t() 快照"的 M1 限制；新增 useTableColumns.test.ts 6 用例。
- **过程修正**：子代理对 role 页误套 useCrudTable 模式（resetQueryBase 臆造）→ 回退；user 页重复声明 → 清理旧调用块。
- **验证**：typecheck EXIT=0、vitest 60 files / 894 tests 全绿、eslint 改动文件绿、cargo test 1177/1177、clippy 绿。

### 5.13 gen 模板租户/权限修复 + SQL 全局拦截架构分析（2026-10-05 凌晨）

- **gen-tenant 修复落地**（三模板 + ctx + 测试）：
  - `service.tera`：**条件化租户过滤**（ctx 注入 `has_tenant_id` = 列清单含 tenant_id）——①查询（get_all/get_by_id）生成 `tenant_scope: Option<i64>` 过滤（None=平台全量，对齐项目范式）②create 租户归属由 **operator_tid 决定**（防 dto 前端伪造跨租户写入）③update/delete 经带过滤的 get_by_id（跨租户行 404 防探测）；
  - `handler.tera`：`tenant_scope_of(&operator)` 提取 helper（tid=0→None 平台全量）+ 五端点接线；
  - `router.tera`：**集成清单注释**——PERM_ROUTE_TABLE 五行权限映射建议 + sys_menu 菜单种子提示 + 租户过滤说明（生成路由的"登录即可访问"权限空洞由人工步骤清单闭合）；
  - 新增产物断言测试（tenant_scope 生成/归属注入/权限清单），gen 测试 9→11。
- **SQL 全局拦截架构分析（结论：不引入，维持显式 tenant_scope + 矩阵治理）**：
  1. **生态不支持可靠实现**：sea-orm 无 MyBatis-Plus TenantLineInnerInterceptor 等价物；Statement 层改写对原生 SQL/子查询/表达式脆弱且损性能；
  2. **三方言架构约束**：Postgres RLS 是唯一可靠行级方案，SQLite/MySQL 不支持——破坏三方言等价；
  3. **语义复杂性**：平台租户 tid=0 合法全量（管理面）+ 审计/日志/监控域合法跨租户 + 看板聚合——拦截器需大量逃生舱，"隐式安全"反成滥用面；
  4. **现有治理已闭环**：显式 tenant_scope 逐查询 + TENANT_FILTER_MATRIX/tier2 矩阵逐表登记 + platform_only_guard + tenant_allowed 校验 + 4 个租户专项集成测试（tenant_scope/data_scope_tenant/webhook_tenant/tenant_binding_guard）+ 本会话 13 域审计与切换演练——**显式范式的可审计性优于隐式拦截**；
  5. **可选补强**（登记不执行）：新表 checklist 增加"tenant_scope 接入声明"必填项；CI 静态扫描新增查询无 tenant 参数告警。

### 5.14 防漏加深挖：方案谱系与 SeaORM 2.0 评估（2026-10-05，回应"是否有更好方案/升级 seaorm2"）

- **SeaORM 2.0 事实核查**（官方博客 + releases，2026-07-20 stable）：核心相关特性 = **RBAC 引擎 + `RestrictedConnection`**（实现 ConnectionTrait，在**所有 Entity 操作上强制权限**，含复杂 join/insert-select/CTE，#2683）——这正是"SQL 级全局拦截"的**官方基建**；另有强类型列（COLUMN 常量编译期校验）、Entity Loader（N+1 消除）、实体优先工作流、sea-orm-sync 同步版。**1.0 API 在 2.0 保持可用，可渐进迁移**。
- **关键判定：2.0 的 RBAC 是表级权限，不是行级租户过滤**——它解决"能否操作这张表"，不解决"行的 tenant_id=?"。但 `RestrictedConnection` 的 ConnectionTrait 包装机制 = 自建 **TenantConnection**（每查询自动注入租户 filter）的官方基础设施。即：**升级 ≠ 自动解决行级过滤，仍需自建；升级的价值是拦截基建更正规 + RBAC/Loader/强类型列等附加收益**。
- **防漏加方案谱系（L0→L3）**：
  - **L0 现状**：显式 tenant_scope + 矩阵 + 4 专项测试（闭环但"漏加"依赖 review）；
  - **L1 测试兜底（S，立即可做）**：矩阵驱动越权探测自动化——按 TENANT_FILTER_MATRIX 生成探测用例（租户 A token 请求全部 list/get 接口，断言无租户 B 数据），运行时网兜住漏加；
  - **L2 类型化租户连接（M，Rust 独有强项，1.1 上即可做）**：`TenantDb` newtype 包装 ConnectionTrait——高危 repo 方法签名**强制接收 TenantDb**，平台旁路显式 `PlatformDb` 转换（审计可见）——**编译期杜绝漏加**（不传 TenantDb 编译不过；这是 MyBatis 生态做不到的）。分阶段：先包装 + 高风险表迁移，非全量一次性；
  - **L3 SeaORM 2 升级（XL，独立架构演进）**：58 entity 格式迁移 + SeaQuery 1.0/SQLx 0.9 bump + ExprTrait 全仓 import + execute→execute_raw 等 breaking changes + 三方言回归——**与多租户问题解耦**，建议在需要 RBAC/Loader/同步版等 2.0 特性时再立项，届时自建 TenantConnection 用官方基建。
- **结论**：①**不升 seaorm 2 解决本问题**（升级 XL 且不自动获得行级过滤）；②**推荐路径 = L1 立即 + L2 中期**（L2 是比全局拦截更优的 Rust 原生答案：编译期强制 > 运行时拦截 > review 兜底）；③L3 与本问题解耦。

### 5.15 租户管理开关两态差异化（2026-10-05，回应"租户开关的不同状态应有不同处理方式"）

- **配置**：`config.toml` 新增 `[tenant]` 段 `management: bool`，**默认 true**（多租户模式 = 现状零变化）；手工实现 `Default`（derive 会让 bool 默认 false 把存量部署切单机模式），零配置构造与测试 fixture 同步补 `TenantConfig::default()`。
- **false（单机模式）语义**：平台侧租户管理整体停用——`permission_middleware` 对 `/system/tenant*` 硬拒 403（置于 perms 匹配之前，**含超管**），错误码 `error.tenant.management_disabled` 双语（含恢复指引）；存量租户用户业务链路不受影响。
- **单点判定对齐**：开关读取走 `state.config.tenant.management`（进程内静态配置，无缓存失效问题）；与 `[ui].show_tenant_column` / `tenant_filter` 的"服务端算好、前端只消费"范式同源。

### 5.16 菜单树过滤 + 403 拦截范围修复（2026-10-05 二批，关闭"菜单可见但 403"登记项）

- **发现的真 bug（上一批注释与实现矛盾）**：`is_tenant_management_path` 注释声明"不含域名自助与 L3 导航（能力位独立管控）"，但实现 `path.starts_with("/system/tenant")` 把 `/system/tenant/domain/*`（域名自助）与 `/system/tenant/menu/*`（L3 导航）一并 403 了——单机模式会误伤两个有独立能力位闭环（`tenant.domain_self_service` / `nav.l3`）的租户自助功能。**修复**：前缀命中后再排除 `/system/tenant/domain` 与 `/system/tenant/menu` 两个子前缀；补 2 个路径判定单测（管理端点全命中 / 自助端点排除）。
- **菜单树过滤（getRouters 单一出口）**：`[tenant].management = false` 时 `auth_service::get_routers` 在套餐裁剪之前调 `prune_tenant_management_menus` 剪除平台侧「租户管理」菜单（menu_id=3700）——与 API 403 硬拒对称，消除"菜单可见但请求 403"体验瑕疵；超管/普通用户均生效。
- **判定口径（关键设计约束）**：按**节点自身 perms** 判定（`system:tenant:*` 且非 `system:tenant:domain:*`），**不按子树整剪**——3700 子树下挂着域名自助 F 按钮（3800-3804，perms=`system:tenant:domain:*`），整树剪除会误伤按钮 perms 发放；实际 perms 由 `get_permissions_by_user_id` 独立按 `sys_role_menu ∩ sys_menu` 查询，路由树剪除不影响权限集合。`system:tenantMenu:*`（L3 导航 3627）前缀不同天然不命中，3900「我的域名」被 domain 排除保留。
- **空目录清理**：目录子节点全部被剪后目录一并移除（区分"原本有子节点的目录"与"叶子"——叶子必须保留，首轮实现漏此区分被单测抓住后修复）。
- **验证**：新增 6 单测（4 prune 纯函数 + 2 路径判定）全绿；`cargo test` 全量 **1185/1185**（上批 1179 + 本批 6，对账一致）、`clippy -D warnings` 绿。
- **两态终局行为**：`management=true`（默认）零变化；`management=false` = API 403（仅平台侧管理端点）+ 菜单隐藏（仅 3700）+ 域名自助/L3 导航继续由各自能力位独立管控。

### 5.17 全开关四维度盘点 + 假入口专项治理（2026-10-05 三批，规则固化为 AGENTS.md 专节）

- **盘点范围与方法**：对全部开关（config.toml 25 段 / sys_config 治理键 16 项 / 能力位 8 项 / 租户状态三态）做四维度分析：①默认值语义安全性 ②开/关两态差异化 ③API 权限联动 ④前端表现联动（两路并行探索：后端收敛触发点 + 前端消费点）。
- **联动良好（免修）**：captchaEnabled / registerUser / auth.webauthn（登录面+个人中心双重 fail-safe 门控）/ getInfo 既有四布场 / 登录页无租户选择器（不存在残留问题）。
- **发现 5 缺口，全部修复**：
  1. **PAT**：`[pat].enabled=false` 时个人中心 PAT 页签无条件渲染（onMounted 即打 401）→ `GetInfoVo` 新增 `show_pat`（= `config.pat.enabled`），前端页签 `v-if="userStore.showPat"`；
  2. **SSO**：`[sso].enabled=false` 时 ssoGrants 页签同样裸渲染 → 新增 `show_sso_grants`，前端同口径 v-if；
  3. **AI**：`[ai].enabled=false`（进程级）或租户 `ai.copilot=off` 时菜单 4100 仍下发 → getRouters 新增 `prune_capability_gated_menus`（perms=`ai:chat` 按 `ai_enabled && ai_copilot_on` 判定，与 ai handler 三层守卫同口径；`AI_CHAT_PERM` 常量化）；
  4. **能力位 off 的存量授权残留**：平台层 `[features]` on→off 重启后**无任何回收触发点**（收敛只在套餐变更时跑）→ 租户用户 getRouters 按**有效能力集**（平台天花板 ∩ 套餐）经 `is_grantable_perm_with_features`（与授权门禁同源）剪除不可授予菜单（nav.l3 off 的 3627 / domain off 的 3900 / backup off 等全场景覆盖）；平台操作者不受能力位限制（天花板非禁区）。`tenant_features` 单次查询复用（AI 判定与 L3 判定共用，消除原 L3 处的重复查库）；
  5. **字段级权限**：`sys.fieldPerm.enabled=false` 或租户 `role.field_perm=off` 时角色页按钮仅按 perms 显隐（点击 403）→ 新增 `show_field_perm`（与 fieldperm 服务 `ensure_enabled` 开关链**同源同判据**：常量 `FIELD_PERM_ENABLED_CONFIG_KEY`/`FIELD_PERM_FEATURE_KEY` 转 pub 复用），前端按钮 `v-if` 加消费。
- **前端配套**：`UserInfoResult` 类型 +3 字段；user store state/getInfo 落库/reset 三处 +3；profile 页 PAT、ssoGrants 页签 v-if（注释说明为何用 v-if 非 v-show：EP 渲染即触发 onMounted 请求）；role 页字段权限按钮 v-if + `useUserStore` 引入。
- **验证**：新增 5 单测（AI off 全剪/租户位 off 仅租户剪/平台专属项跟随 grantable/普通与空 perms 保留/空目录清理）全绿；cargo test 全量 1194/1194（1185+9，其中本批 5 prune + 上批 4 补记对账）、clippy -D warnings 绿、vue-tsc 绿。
- **登记待拍板 → 已实施（同日拍板执行）——启动期授权收敛**：平台层 `[features]` 关闭后，存量 `sys_role_menu` 行仍在（展示层已兜底无假入口，但数据不干净）。**落地**：①收敛核心抽为自由函数 `converge_tenant_role_menus_conn(db, tid, package) -> Result<u64, DbErr>`（单一事实源，service 方法薄包装 + 删除>0 时失效 `perm:user:*` 权限缓存——**顺手修既有缺口**：原 `set_package_features` 收敛后不失效缓存，perms 下发有最长 5 分钟旧值窗口）；②`initialize::converge_tenant_grants_on_startup`（4.2b 位置，db+store 就绪后）：遍历全部绑定套餐租户逐个收敛，**幂等**（无收敛面零删除）、单租户失败 WARN continue 不阻断启动、总删除>0 时失效权限缓存 + **WARN 级汇总日志**（授权行删除不可自动回滚，运维必须可见）；③`PERM_CACHE_PREFIX` 收口 `common::constants`（顺手修三处同值复制：menu/role/user service 各一份私有定义）；④集成测试用例⑥（平台层关闭回收 + 幂等零删除）——全组 6/6 绿。
- **项目规则固化**：本批方法论写入根仓 `AGENTS.md` 新专节《开关类能力设计规范（强制）》八条铁律（默认值=现状=安全态 / 模式而非裸 bool / API 守卫是安全边界 / 菜单树联动 / 前端单点判定 / 三层收敛 / perms 发放与展示解耦 / 新增开关七项检查清单）。

### 5.18 配置模板同步 + [sso] 默认值表述漂移订正（2026-10-05 四批，规范第 8 条践行）

- **config.toml.example 同步缺口修复**（上一批新增配置未同步模板）：①补 `[tenant]` 段（management=true 默认 + 单机模式语义 + "只收敛平台侧管理面/自助面不受影响"边界说明）；②`[features]` 段补 `ai.copilot` / `role.field_perm` 两个键的示例与注释（此前注册表 8 键模板只列 6 个）；③`[features]` 头部补**启动期授权收敛**运维提示（on→off 重启会删除不可授予的存量授权行、不可自动回滚、getRouters 展示层同步剪除）。
- **新发现并订正一处表述漂移（W-1"注释与实现矛盾"同款病）——⚠️ 本条结论在 §5.20 被二度订正**：~~"[sso].enabled 默认 true"~~。**正确结论（§5.20 集成测试钳制实证）**：`default_sso_disabled() = false` 就是 `enabled` 的 serde 缺省返回值 ⇒ **[sso].enabled 代码缺省 = false（默认关闭）**，原注释"默认关闭"**本来就是对的**——函数名 `default_sso_disabled`（"disabled"指键的语义方向）曾被误读为"enabled 的反面"。**此前判"矛盾"的真正原因**：本机 `.env` 的 `SSO_ENABLED=true` 环境变量覆盖（> 配置文件），且**集成测试夹具读本机部署态 config.toml**（随部署态漂移，见 §5.20 修复）。上一批 `showSsoGrants` 判定逻辑本身无误（缺省 false ⇒ 页签隐藏 = 默认安全态），模板起步 false 与代码缺省**一致无漂移**。
- **新增回归锁**：`test_tenant_template_matches_default`（[tenant] 模板示例 == TenantConfig::default() 且必须为 true——单机模式属部署方显式决策不入库模板）；`test_ui_entry_flags` 补 showPat/showSsoGrants/showFieldPerm 三字段默认姿态断言（默认值事实源由此测试锁定）。
- **验证**：capability_features 6/6 绿、模板解析测试绿；全量见 §5.17 批次终值。

### 5.19 e2e 真实链路回归（2026-10-05 五批，近 5 批后端改动首过端到端）

- **环境重建（预先存在的问题一并修复）**：本机 `config/config.toml` 缺失（上会话后未恢复）——按模板重建并填本地开发值（sqlite data/stepby.db 全新库自动迁移+种子 / redis `stepby123` / jwt secret）；新增 `tests/e2e/start-frontend.mjs`（**detached 孤儿模式拉 vite dev**，对齐 start-backend.mjs——实证 PowerShell 后台任务 timeout 到点会杀整个进程树：管道绑定的后端/前端在同轮 e2e 中途同时死亡，start-backend 的 detached 方案免疫）。
- **启动收敛真实链路验证**：全新库启动日志 `mod.rs:4312 启动期授权收敛：无绑定套餐的租户，跳过`（幂等路径），Redis 档正常（PING→PONG）。
- **回归子集全绿**：check-routers（路由树完整）；功能 21 核心 CRUD 23/23；功能 23 用户/角色/菜单 17/17；功能 69 多租户管理+越权防护；功能 70 配额/生命周期/回收站；功能 71 域名链路（含租户 403 权限隔离）；fieldperm-smoke 5/5（F1 关闭态 403 与 showFieldPerm=false 同源）；功能 48 PAT 9/9（含**个人中心「API 令牌」页签 v-if=showPat 的 UI 渲染验证**）；getInfo 直查 `showPat=true / showSsoGrants=true / showFieldPerm=false`（默认姿态三字段全部符合 §5.18 锁定的预期）。
- **单机模式端到端首验**（`[tenant].management=false` + 重启）：`getRouters` 无 `/system/tenant` 菜单（prune 生效）+ `/system/tenant/list` **403（含超管）** + `/system/tenant/domain/list` 与 `/system/tenant/menu/list` **200（自助面不受管理开关影响，§5.16 修复的对称验证）**；还原 true 后 tenant/list 200 恢复。两态切换闭环。
- **结论**：近 5 批（§5.15-§5.18）全部改动在真实启动链路 + 真实前端渲染层验证通过，无回归。

### 5.20 单机模式租户语义面全收敛 + 测试基建部署态解耦（2026-10-05 六批，福哥拍板"单机模式肯定没有租户的相关功能"）

- **租户语义面全量盘点**：TenantColumn 组件（operlog / logininfor / frontendError / **system/user** / **system/auditChange** 五页面）+ TenantFilter 组件（前三 + user 四页面）全部经组件消费 `showTenantColumn/showTenantFilter` 布场 ⇒ **getInfo 单点门控全链路生效，五页面零改动**；唯一硬编码遗漏 = **在线用户页租户列**（`v-if="isPlatform"` 不受布场控制）。
- **修复**：①`get_info` 两布场加 `self.config.tenant.management &&` 门控（单机模式强制 false，优先级高于 `[ui]` 档位）；②在线用户页租户列 `v-if="isPlatform && userStore.showTenantColumn"`（与 TenantColumn 同一布场，租户列可见性全站单一口径）；租户管理页/域名面板等已随菜单剪除不可达（§5.15）；PAT/SSO/域名/L3 自助面维持独立管控不受影响（§5.16 定案）。
- **e2e 实测闭环**：`management=false` 重启 → `showTenantColumn=false / showTenantFilter=false / getRouters 无租户管理菜单`；还原 true → `showTenantColumn=true` 恢复。⚠️ 过程中曾误判"门控未生效"——**实为运行中 exe 是门控改动前 build 的旧产物**（start-backend.mjs 不触发编译）——e2e 验证前置纪律：**先 cargo build 再 start-backend**。
- **测试基建部署态解耦（重要基建修复，W-1 环境漂移实证）**：本机切单机模式期间跑全量测试，2 用例失败——**根因**：`build_isolated_state_with` 直接 `Settings::from_file("config/config.toml")`（**部署态文件**）作测试基底，本机部署态漂移直接污染测试语义。**修复**：夹具显式钳制开关语义段为代码内建默认（`tenant/sso/pat/ui` 四段 = Default()，configure 闭包在其后执行 ⇒ 用例仍可翻档）；新增部署态开关段必须在此登记钳制（AGENTS.md 规范第 8 条呼应）。基础设施段（database/redis/log）不钳制，按测试需要显式覆写。
- **§5.18 结论二度订正**：钳制 Default 后 `showSsoGrants=false` 实证 ⇒ **[sso].enabled 代码缺省 = false（默认关闭），§5.18 原注释"默认关闭"本来就是对的**——`default_sso_disabled` 曾被误读为"enabled 的反面"（它就是 enabled 的 serde 缺省函数）；此前判"矛盾"的真正原因 = 本机 `.env SSO_ENABLED=true` 覆盖 + 测试夹具读部署态文件。settings.rs 注释/config.toml.example 注释/测试断言三处已按正确结论修正。
- **回归锁**：新用例⑦ `test_standalone_mode_hides_all_tenant_surfaces`（单机模式：两布场 false + getRouters 无租户管理菜单 + 平台侧租户 API 403 含超管）；capability_features 全组 7/7 绿。
- **钳制连带修复（sso 组）**：夹具钳 `sso = Default()`（enabled=false）后 SSO 集成测试组全红（21 个）——根因：`sso_ctx()` 靠**进程级 `set_var("SSO_ENABLED")` + from_file 环境覆盖**，被钳制中和。**修复 = 测试自声明前置**：`sso_ctx()` 与 consent_ticket 用例改实例级 configure（`s.sso.enabled=true + issuer`），**顺带消除 set_var 的进程级污染**（env 覆盖会串到并行测试的 from_file，原注释"对并行测试无副作用"不成立）。SSO 组 21/21 绿。
- **验证**：全量 + clippy 见批次终值；前端 vue-tsc 绿；8080 嵌入式前端重建同步（online 页改动）。

### 5.21 单机模式语义升级：租户语义面全收敛（2026-10-05 七批，福哥拍板"单机模式肯定没有租户的相关功能"）

- **语义演进（推翻 §5.16 的"自助面不受影响"定案）**：域名绑定（`/system/tenant/domain/*`）与 L3 自建导航（`/system/tenant/menu/*`）都**绑定 tenant_id**——多租户模式下"由能力位独立管控"成立；**单机模式下没有租户 → 二者无意义 → 随 management 一并收敛**。"由能力位独立管控"与"单机模式全收敛"不冲突：`is_tenant_management_path` 仅在 management=false 分支被调用，多租户模式下自助面仍走能力位。
- **实现（极简回归）**：①`is_tenant_management_path` 恢复 `/system/tenant` **全前缀**判定（不再排除 domain/menu 子前缀）；②`is_tenant_management_menu` 判定扩展为 `perms.starts_with("system:tenant")`（一个前缀涵盖 tenant:/tenantMenu:/tenant:domain:——3700/3900/3627 及全部按钮）；③getRouters 剪除 3900/3627 + API 403 全前缀；④租户列/筛选布场（§5.20 已做）不受影响。
- **边界澄清（写入模板注释）**：单机模式收敛的是**租户语义面**；ACME/webhook 证书、AI、SSO Provider、备份等**部署级**能力有各自独立开关体系，不随 management 联动（单一职责）。
- **e2e 实测**（待跑）：management=false → domain/list 与 menu/list 403 + getRouters 无 domain 页面；还原后恢复。
- **回归锁更新**：permission 路径判定单测语义反转（domain/menu 也命中）；prune 单测改名 `cuts_all_tenant_surfaces_in_standalone_mode`（3900/3627 一并剪）；集成用例⑦扩至三条 403（tenant/domain/menu）+ routers 双 component 断言。
