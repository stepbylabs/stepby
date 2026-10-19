# 后台管理项目对标审计：功能矩阵 + 可实现性 + 缺口清单

> 编号：audit-1c ｜ 日期：2026-10-03 ｜ 定位基线：自托管企业中后台（Rust + Vue 单二进制）

## 0. 调研范围

| 类别 | 项目 | 信息来源 |
|---|---|---|
| 国内开源 | RuoYi-Vue3（若依）、JeecgBoot、gin-vue-admin | 官网/官方功能清单/DeepWiki/阿里云文章 |
| 国内同类 | go-admin、Snowy、naive-ui-admin、Geeker-Admin、Art Design Pro、vue-admin-better | Vue3 模板横向评测 |
| 国际开源 | vue-vben-admin、soybean-admin、vue-pure-admin、Ant Design Pro、React-Admin、Refine、Django Admin、Laravel Filament | 官方对比页/评测 |
| 低代码/数据平台 | NocoDB、Appsmith、ToolJet（含 Budibase、NocoBase 参考） | NocoBase 自托管评测/对比表 |
| 专业能力域 | SOC2/等保审计合规、SaaS 租户计费/用量计量、可观测告警、Webhook/OpenAPI 集成 | yaro-labs、auditpath、viprasol、apipark 等合规与集成最佳实践 |

## 1. 功能域矩阵表

评级说明：差距评级 = 无缺口 / 低价值缺口 / 中价值缺口 / 高价值缺口；可实现性 = 现架构可直接做 / 需中等改造 / 需架构级改造。**定位内**指自托管企业中后台该有的能力。

### 1.1 认证安全

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| RuoYi/JeecgBoot：JWT+RBAC、CAS SSO；gin-vue-admin：多点登录限制、IP 限频；Filament：policy 集成、登录记录；NocoDB：SCIM(企业版) | WebAuthn/TOTP/OAuth2 SSO(provider+client+consent)/SCIM/PAT/限流管理/在线用户强退/登录日志 | **无缺口**（覆盖率超过多数对标项目） | — | 维持；可补 API Key 生命周期（见集成域） |

### 1.2 权限模型

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| RuoYi：菜单/按钮/数据范围；JeecgBoot：行级/列表级/**字段级**数据权限、表单字段禁用隐藏；gin-vue-admin：Casbin API 级权限；Refine：RBAC/ABAC；Django：模型四元组权限 | 角色/菜单/权限字符+v-hasPermi/data_scope 数据权限 | **中价值缺口**：字段级权限（列隐藏/脱敏）、API 端点级授权可视化 | 需中等改造 | 字段级权限可基于已有字典+权限字符扩展，分两期（列隐藏→值脱敏） |

### 1.3 组织架构

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| RuoYi：部门树+岗位；JeecgBoot：我的部门（二级管理员）、通讯录；Filament v5：原生多租户 | 部门/岗位/多租户（租户/域名/套餐/菜单绑定/迁移映射/踢线）/SCIM 组 | **无缺口** | — | 维持 |

### 1.4 消息通知

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| JeecgBoot：消息中心（短信/邮件/微信）+ WebSocket 实时推送；RuoYi：通知公告；Refine：Notification Provider | 通知公告+已读跟踪、消息中心（渠道/模板/发送日志） | **中价值缺口**：站内实时推送（WebSocket/SSE 角标提醒） | 需中等改造 | Rust 侧可用 tokio-tungstenite/SSE 复用现有消息中心渠道表 |

### 1.5 日志审计

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| JeecgBoot：**数据变更快照+版本对比**；Django：LogEntry 全模型变更历史；Filament：audit resource（before/after）；SOC2 实践：append-only+HMAC 链+导出+保留策略+异常告警 | 操作日志/登录日志/审计仪表盘/前端错误监控/IP 归属 | **高价值缺口**：① 字段级变更 diff（before/after）；② 审计日志防篡改（append-only/HMAC 链）；③ 合规导出（CSV/Syslog→SIEM）与保留策略 | 需中等改造 | ① 在 service 层加变更拦截器写 before/after JSON；② audit 表禁 UPDATE/DELETE+链式哈希；③ 复用已有 Excel 导出 |

### 1.6 监控运维

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| RuoYi：服务监控/缓存监控/**连接池监视/SQL 性能分析**；JeecgBoot：请求追踪/SQL 监控；Filament 插件：health widget/**环境标识**；Webhook 最佳实践：阈值告警 | 缓存监控/服务监控/数据库备份/前端错误监控 | **中价值缺口**：① 连接池/慢 SQL 监控；② 健康检查面板+环境标识横幅；③ 告警规则（阈值→消息中心联动） | 现架构可直接做（①②）/需中等改造（③） | ① sqlx pool 指标暴露；② /healthz 聚合页+前端按 env 显示横幅；③ 定时任务+阈值规则+消息中心 |

### 1.7 任务调度

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| RuoYi：定时任务+执行日志+Cron 校验；JeecgBoot：定时任务 | 定时任务（调度+日志） | **低价值缺口**：Cron 表达式可视化预览（下次 5 次执行时间） | 现架构可直接做 | 前端加预览组件，后端复用 cron 解析器 |

### 1.8 数据工具（导入导出/报表/大屏）

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| JeecgBoot：积木报表/打印设计器/**大屏设计器**/仪表盘设计器；React-Admin：CSV 导入导出；Filament：Excel/CSV/PDF 导出插件 | Excel 导入导出 | **低价值缺口**：在线报表/大屏设计器（大投入）；中价值：列表批量操作（Django admin actions 式） | 报表/大屏需架构级改造 | 大屏设计器登记为远期（S 优先级列表格批量操作即可） |

### 1.9 代码工程（生成/部署）

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| RuoYi/JeecgBoot/gva：代码生成（CRUD/树表/一对多）、Swagger；JeecgBoot：4 套模板、建表 SQL+菜单 SQL | 代码生成（导入表/编辑/预览/下载/结构化建表/批量生成） | **无缺口**（结构化建表超出 RuoYi 基线） | — | 可补：生成物菜单 SQL 一并输出（低价值，随缘） |

### 1.10 租户运营（计费/配额/用量）

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| NocoDB/ToolJet：席位/用量计量/配额分档；SOC2：计费处理完整性、租户隔离证明 | 多租户（租户/域名/套餐/菜单绑定/迁移映射/踢线） | **低价值缺口**：套餐配额用量展示（用户数/存储/API 调用计数）；SaaS **计费/计量计费定位外** | 现架构可直接做（用量展示） | 套餐页加用量进度条；计费不做的登记 |

### 1.11 集成开放（OpenAPI/事件/Webhook）

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| JeecgBoot：**AK/SK 签名 OpenAPI**；GitHub/OpenAPI 规范：**事件目录（event types）**、payload schema、重试/幂等/测试发送；apipark：自助订阅门户、payload 校验、版本管理 | WebHook(+日志)、PAT 令牌 | **高价值缺口**：① 事件目录（可订阅事件注册表+过滤+测试发送）；② AK/SK 请求签名开放 API；③ Webhook 重试策略/指数退避确认 | 需中等改造 | ① 事件注册表表+订阅绑定到已有 webhook；② 复用 PAT 体系扩 HMAC 签名中间件；③ 交付日志加重试字段 |

### 1.12 开发者体验（API 文档/调试/沙箱）

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| RuoYi：系统接口（自动 API 文档）；gva/JeecgBoot：Swagger-UI；apipark：沙箱环境/测试事件 | 无系统化 API 文档 | **高价值缺口**：OpenAPI 文档自动生成+Swagger-UI 内嵌（单二进制内嵌静态页） | 现架构可直接做 | Rust 用 utoipa+utoipa-swagger-ui，axum 路由挂载 |

### 1.13 UX 框架（主题/布局/快捷键/命令面板）

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| Refine：KBAR 命令面板；Filament：Spotlight 插件；Shadcn Admin：Cmd+K 全局搜索；soybean/vben：多布局模式/多主题/快捷键 | 暗色模式/i18n/a11y/移动端 | **中价值缺口**：① 命令面板（导航+快捷操作）；② 跨资源全局搜索；③ 快捷键体系 | 现架构可直接做（纯前端） | ① vue-command-palette/kbar 自实现；② 基于已有菜单+常用实体路由聚合 |

### 1.14 数据可视化

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| JeecgBoot：仪表盘设计器；Filament：stat/chart widget+自动刷新轮询 | 审计仪表盘 | **低价值缺口**：仪表盘 widget 化（卡片/图表拼装+轮询刷新） | 需中等改造 | 远期；先把审计仪表盘组件化为可配置布局 |

### 1.15 AI 能力

| 项目实现 | stepby 现状 | 差距 | 可实现性 | 建议 |
|---|---|---|---|---|
| JeecgBoot：AI 知识库/流程编排/MCP；gva：MCP 辅助生成；ToolJet：AI 生成应用 | AI NL2SQL（已声明**暂缓**） | **低价值缺口**（已登记暂缓，维持） | 需架构级改造 | 维持暂缓决定；远期可评估 NL2SQL 复用代码生成链路 |

## 2. 缺口 TOP 清单（按 高价值 × 低改造成本 排序，共 15 项）

| # | 功能 | 对标来源 | 实现要点（前后端落点） | 体量 | 定位 |
|---|---|---|---|---|---|
| 1 | OpenAPI 文档+Swagger-UI 内嵌 | RuoYi 系统接口、gva/JeecgBoot Swagger | 后端 utoipa 注解+utoipa-swagger-ui 静态资源挂 axum 路由；前端"系统接口"菜单外链 | M | 内 |
| 2 | 审计命令面板（Cmd+K） | Refine KBAR、Filament Spotlight、Shadcn Admin | 前端新全局组件：菜单/页面跳转+快捷动作（强退/清缓存/新建用户）；无需后端 | S | 内 |
| 3 | 数据变更留痕（before/after diff） | JeecgBoot 快照对比、Django LogEntry、Filament audit | 后端 service/middleware 变更拦截器写 audit_change 表（表名/主键/字段/前后值）；前端变更记录页+行展开 diff 视图 | M | 内 |
| 4 | 审计日志防篡改+合规导出 | SOC2 实践（append-only/HMAC 链/12 月保留） | 后端 audit 表 REVOKE UPDATE/DELETE、payload+chain HMAC 字段、CSV 导出接口；前端导出入口+保留策略配置页 | M | 内 |
| 5 | 事件目录+订阅过滤+测试发送 | GitHub Webhooks、OpenAPI webhooks、apipark | 后端 event registry 表（事件类型/描述/payload schema）、webhook 绑定事件、手动触发接口；前端事件目录页+订阅编辑+发送测试按钮 | M | 内 |
| 6 | AK/SK 签名开放 API | JeecgBoot OpenAPI AK/SK、SOC2 API key 生命周期 | 后端复用 PAT 扩 access_key/secret_key+HMAC 签名中间件+轮换/吊销；前端 AK 管理页 | M | 内 |
| 7 | 跨资源全局搜索 | Filament Global Search、Shadcn Admin | 前端复用命令面板扩展搜索模式；后端聚合接口（用户/部门/租户/任务等白名单实体 LIKE/索引） | M | 内 |
| 8 | 告警规则（阈值→消息中心） | Webhook 可观测最佳实践、SIEM 告警 | 后端告警规则表（指标/比较符/阈值/静默期）+定时任务评估+调用现有消息中心渠道；前端规则 CRUD 页 | M | 内 |
| 9 | 健康检查面板+环境标识 | Filament Spatie Health、Environment Indicator | 后端 /healthz 聚合（DB/缓存/磁盘/任务队列）；前端系统监控子页+按 env 顶部横幅 | S | 内 |
| 10 | 连接池/慢 SQL 监控 | RuoYi 连接池监视、JeecgBoot SQL 监控 | 后端 sqlx PoolOptions 指标暴露+慢查询日志表；前端监控页卡片 | M | 内 |
| 11 | 页面水印+敏感数据脱敏 | 企业中后台通行实践、JeecgBoot 表单权限 | 前端全局水印组件（登录人+时间）+工具函数掩码（手机/邮箱/证件）；后端列表接口按权限字符决定脱敏字段 | S | 内 |
| 12 | Cron 可视化预览 | RuoYi 定时任务 | 前端 cron 校验+下次 5 次执行时间预览（复用后端 cron 解析接口） | S | 内 |
| 13 | 套餐用量配额展示 | NocoDB/ToolJet 用量计量（非计费） | 后端按租户统计用户数/存储/登录次数；前端套餐详情页进度条 | S | 内 |
| 14 | 字段级权限（列隐藏/值脱敏） | JeecgBoot 字段权限、表单权限 | 后端角色字段权限表+序列化时过滤；前端动态列渲染 | L | 内（远期） |
| 15 | 数据大屏/报表设计器 | JeecgBoot 大屏设计器、积木报表 | 前端拖拽画布+组件库+数据集绑定；后端数据集 API | L | 内（远期，可降级为只读报表） |

> **【2026-10-03 路线改写】**#15 正式定案：**自研拖拽画布不做**，路线改为
> **配置化只读报表**（基于现有 ECharts 体系做图表卡片配置页，dashboard 雏形扩展，体量 M）；
> 开源集成（DataRoom 等 MIT 项目）视用户需求评估。依据：`registered-items-analysis-2026-10-03.md` §三。

**定位外（登记不做）**：SaaS 计费/账单/支付处理（SOC2 processing integrity 域）、多数据源在线管理、AI 应用平台/知识库/RAG（NL2SQL 已声明暂缓）、移动 APP 框架、微前端(qiankun)/SSG、GraphQL 网关、门户设计器。

## 3. 结论速览

- 调研 15+ 项目；stepby 基线在认证安全、组织架构、租户、代码生成、消息中心上**持平或超出** RuoYi/gva 基线。
- 全部 15 项缺口中：S 体量 5 项、M 体量 9 项、L 体量 1 项（另 1 项 L 远期）；无一项需架构级改造（大屏设计器除外）。
- 最高杠杆组合：#1+#2+#12 一个迭代（文档+命令面板+Cron 预览，低风险高感知）；#3+#4 一个迭代（审计合规从"有日志"升级为"可取证"）；#5+#6+#8 构成"集成开放"域闭环。
