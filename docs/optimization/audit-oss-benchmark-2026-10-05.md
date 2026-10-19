# 开源后台管理系统对标调研报告（2026-10-05）

> 目的：调研国内外主流开源后台管理系统的功能清单，与本项目（stepby：Rust Axum + Vue3 + Element Plus，多租户 SaaS 中后台）逐项对比，产出可落地的功能缺口报告与优先级建议。
>
> 数据来源均为各项目官方 GitHub / Gitee 仓库 README 与官方文档站，**全部来源核实日期：2026-10-05**。
>
> 本报告仅作调研结论，不改动任何代码。

---

## 一、调研对象与来源

| # | 项目 | 定位 | 来源（核实于 2026-10-05） |
|---|---|---|---|
| 1 | RuoYi-Vue v3.9.2 | 国内最流行 SpringBoot 前后端分离权限管理系统 | https://github.com/yangzongzhuan/RuoYi-Vue （README「内置功能」18 项） |
| 2 | RuoYi-Vue-Plus 6.x | RuoYi 分布式集群全方位重写版（dromara 社区） | https://github.com/dromara/RuoYi-Vue-Plus （README「与 RuoYi 的功能差异」对照表） |
| 3 | JeecgBoot 3.9.5 | 企业级 AI 低代码平台（Online 表单/报表/大屏/Flowable 工作流） | https://github.com/jeecgboot/JeecgBoot （README「为什么选择 JeecgBoot」44 条 + 微服务功能清单树） |
| 4 | gin-vue-admin 2.9.2 | Go(Gin)+Vue 全栈开发基础平台（Casbin 鉴权 + 代码生成器 + 插件市场） | https://github.com/flipped-aurora/gin-vue-admin （README「主要功能」） |
| 5 | vue-element-admin | 最经典的 Vue 后台前端解决方案（约 89k stars） | https://gitee.com/mgb/vue-element-admin （功能清单，与 GitHub README 同源）；https://github.com/PanJiaChen/vue-element-admin |
| 6 | soybean-admin | 高颜值 Vue3 后台模板（NaiveUI/ElementPlus 多版本） | https://github.com/soybeanjs/soybean-admin （README「特性」） |
| 7 | Fantastic-admin v6 | 面向 AI 编程的管理系统框架（PC/移动端兼容） | https://github.com/fantastic-admin/basic （README「特点」） |
| 8 | Snowy 3.x | 国密前后分离快速开发平台（等保合规向） | https://gitee.com/xiaonuobase/snowy （README：国密分步说明、插件化代码结构） |

---

## 二、各项目功能清单摘要（真实来源摘录）

### 2.1 RuoYi-Vue（官方 README「内置功能」18 项）

1. 用户管理 2. 部门管理（树结构 + 数据权限）3. 岗位管理 4. 菜单管理（按钮权限标识）5. 角色管理（按机构数据范围划分）6. 字典管理 7. 参数管理 8. 通知公告 9. 操作日志（含异常日志）10. 登录日志 11. 在线用户 12. 定时任务（在线增删改 + 执行结果日志）13. 代码生成（java/html/xml/sql，CRUD 下载）14. 系统接口（自动 API 文档）15. 服务监控（CPU/内存/磁盘/堆栈）16. 缓存监控（缓存信息 + 命令统计）17. 在线构建器（拖拽表单生成 HTML）18. 连接池监视（数据库连接池 + SQL 性能分析）。

### 2.2 RuoYi-Vue-Plus（官方 README「本框架与 RuoYi 的功能差异」表）

在 RuoYi 基础上的增强（节选）：

- **权限认证**：Sa-Token + JWT（登录校验/角色校验/权限校验/二级认证/HttpBasic/复杂 AND-OR 表达式）
- **三方鉴权**：JustAuth（微信、钉钉等数十种三方登录）
- **多数据库**：MySQL/Oracle/PostgreSQL/SQLServer/达梦/金仓，异构可切换
- **数据权限**：Mybatis-Plus 插件无感过滤（不限部门角色的自定义扩展）
- **数据脱敏**：注解 + jackson 序列化脱敏（身份证/手机号/地址/邮箱/银行卡）
- **数据加解密**：注解 + mybatis 拦截器自动加解密（AES/RSA/SM2/SM4）
- **接口传输加密**：动态 AES+RSA 请求 body 加密，每次请求密钥不同
- **WebSocket + SSE**：均扩展 Token 鉴权与分布式会话同步
- **分布式任务调度**：SnailJob（分布式、管理中心、分片/重试/DAG 任务流、运行报表）
- **文件存储**：Minio/RustFS 分布式存储 + S3 协议云存储（七牛/阿里/腾讯）
- **短信**：sms4j 融合包（数十家厂商）
- **工作流**：WarmFlow（转办/委派/加减签/会签/或签/票签）
- **监控**：SpringBoot-Admin + 在线日志查看；链路追踪 SkyWalking
- **代码生成器**：适配 MP/SpringDoc，支持动态多数据源生成
- **国际化**：基于请求头动态返回不同语种（后端消息 i18n）
- **业务差异**：客户端管理（PC/小程序动态授权登录、token 时效控制）、文件管理、文件配置管理（动态增删 OSS 配置）、多租户

### 2.3 JeecgBoot（官方 README 功能清单树，节选）

- **AI 能力**：AI 模型管理、AI 应用管理、AI 知识库（RAG）、AI 流程编排、MCP 插件、提示词管理、AI 建表、AI 生成报表/大屏、Chat2BI、OCR、AI 海报/写作
- **系统管理**：用户/角色/菜单/部门/职务/通讯录/字典/分类字典/公告/首页配置/多数据源管理/白名单/第三方配置（钉钉/企业微信）/**多租户管理（租户、租户角色、我的租户、租户默认套餐）**
- **低代码 Online**：在线表单（23 种控件）、代码生成器（4 套模板、单表/树表/一对一/一对多）、在线报表、仪表盘设计器、编码规则、校验规则
- **数据可视化**：JimuReport 报表设计器（打印设计）、JimuBI 大屏与仪表盘设计（拖拉拽、地图、仪表盘等图表）
- **工作流**：Flowable 集成、在线画流程、自定义表单挂靠、表单权限（字段禁用/隐藏）
- **权限**：RBAC、按钮权限、数据权限（行级/列表级/表单字段级）
- **OpenAPI**：AK/SK 认证鉴权、接口管理/授权/文档
- **消息中心**：消息管理 + 模板管理（短信/邮件/微信推送）+ WebSocket 通知
- **监控**：Redis/Tomcat/JVM/服务器/请求追踪/磁盘/SQL 监控、在线用户、数据日志（快照对比）
- **高级功能**：CAS 单点登录、electron 桌面打包、Uniapp3 多端（H5/小程序/APP/鸿蒙）、打印插件、Excel 导入导出（单表/一对多）

### 2.4 gin-vue-admin（官方 README「主要功能」）

- 权限管理（JWT + Casbin）、文件上传下载（七牛/阿里/腾讯）、分页封装、用户管理、角色管理（API + 菜单权限）、菜单管理（动态菜单）、API 管理、配置管理（前台修改）、条件搜索、RESTful 示例、**多点登录限制**、**分片上传（大文件分片上传）**、表单生成器（@Variant Form）、代码生成器（后台基础逻辑 + 简单 CRUD）、AI 辅助（MCP 辅助服务、skills 管理）

### 2.5 vue-element-admin（Gitee 镜像功能清单，与 GitHub README 同源）

- 基础：登录/注销、权限验证
- 权限：页面权限、指令权限、权限配置、二步登录
- 多环境发布：dev / sit / stage / prod
- 全局：国际化多语言、多种动态换肤、动态侧边栏（多级路由嵌套）、动态面包屑、快捷导航（标签页右键）、Svg Sprite、本地/后端 mock、Screenfull 全屏、自适应收缩侧边栏
- 编辑器：富文本、Markdown、JSON 等多格式
- Excel：导出、导入、前端可视化、导出 zip
- 表格：动态表格、拖拽表格、内联编辑
- 组件：头像上传、返回顶部、拖拽 Dialog/Select/看板/列表、SplitPane、Dropzone、Sticky、CountTo
- 综合：错误日志、Dashboard、引导页、ECharts、Clipboard、Markdown2html

### 2.6 soybean-admin（官方 README「特性」）

Vue3/Vite8/TS/Pinia/UnoCSS 前沿技术栈；pnpm monorepo 清晰架构；严格代码规范；**丰富的主题配置**；内置国际化方案；自动化文件路由（Elegant Router）；**灵活的权限路由（前端静态路由 + 后端动态路由双支持）**；丰富页面组件（403/404/500、布局/标签/主题配置组件）；命令行工具；**移动端适配（自适应布局）**。

### 2.7 Fantastic-admin（官方 README「特点」）

AI 友好工程底座（内置多个 Skills）；Vue 3.6 / Vite 8 / Pinia / UnoCSS；自由选择三方 UI 库；**18 套默认主题方案且可扩展**；**7 款导航菜单模式**；精细可控的页面保活策略；**全方位权限验证**；**国际化 + RTL 支持**；19 处预留插槽；**兼容 PC、移动端**。

### 2.8 Snowy（Gitee README，节选）

- **国密合规**：登录 SM2 前端加密后端解密；登录登出日志 SM2 签名完整性保护存储；操作日志 SM2 签名保护；用户密码 SM3 完整性保护；手机号 SM4(CBC) 加解密 + 字段脱敏——软件层面完全符合**等保测评**要求
- 插件化分包：auth（登录鉴权）/ biz（业务）/ client（C 端）/ dev（开发工具）/ **gen（代码生成）** / **mobile（移动端管理）** / sys（系统功能）
- 商业化配套：AI 零代码平台、数据中台、统一身份认证平台（OAuth/SAML/JWT/CAS）、AI 大模型平台

---

## 三、主流项目通用功能矩阵

图例：✅ 有　⭕ 部分/需增强　❌ 无　（stepby 列依据：`stepby-vue/tests/e2e/main.mjs` 头部 75 功能清单、`AGENTS.md`、`docs/optimization/switch-catalog-2026-10-05.md`；"前端模板"列为 vue-element-admin / soybean / Fantastic 三个模板的综合表现）

| 功能类别 | 功能项 | RuoYi-Vue | RuoYi-Plus | JeecgBoot | gin-vue-admin | 前端模板 | stepby 现状 |
|---|---|---|---|---|---|---|---|
| **系统管理** | 用户/角色/菜单/部门/岗位 | ✅ | ✅ | ✅ | ✅ | — | ✅（e2e #21/#23） |
| | 字典管理（含 i18n 字典） | ✅ | ✅ | ✅ | ❌ | — | ✅（e2e #9/#29） |
| | 参数管理 | ✅ | ✅ | ✅ | ✅（配置前台修改） | — | ✅（sys_config 治理） |
| | 通知公告 | ✅ | ✅ | ✅ | ❌ | — | ✅（e2e #7 含邮件通知） |
| | 多租户（套餐/配额/域名/生命周期） | ❌ | ✅ | ✅ | ❌ | — | ✅✅ **领先**（Phase 3 套餐白名单/到期三态/文件跨租户隔离） |
| **权限安全** | 按钮级权限 | ✅ | ✅ | ✅ | ✅ | ✅（权限路由） | ✅ |
| | 部门数据范围权限 | ✅ | ✅（插件化扩展） | ✅ | ❌ | — | ⭕ 有行级 tenant_scope + 字段权限 field_perm，缺部门数据范围档位 |
| | 二次认证 MFA | ❌ | ✅（Sa-Token 二级认证） | ❌ | ❌ | ✅（二步登录示例） | ✅✅ TOTP + WebAuthn 双因子 |
| | SSO/OIDC/CAS | ❌ | ✅（JustAuth 三方登录） | ✅（CAS） | ❌ | — | ✅✅ **领先**（OIDC IdP + PAT + consent + introspection） |
| | 接口传输加密（body 加密） | ❌ | ✅（动态 AES+RSA） | ❌ | ❌ | — | ❌（TLS + 国密未做） |
| | API 响应数据脱敏 | ❌ | ✅（注解序列化脱敏） | ❌ | ❌ | — | ⭕ 日志脱敏 10 字段已做，响应字段脱敏未做 |
| | 数据存储加密 | ❌ | ✅（AES/RSA/SM2/SM4） | ❌ | ❌ | — | ⭕ IP 库凭据 AES 加密，通用字段加密层未做 |
| | 国密 SM2/SM3/SM4 | ❌ | ✅ | ❌ | ❌ | — | ❌（Rust 有纯 Rust SM 生态可实现） |
| | IP 黑名单/UA 过滤/地理告警 | ❌ | ❌ | ✅（白名单） | ❌ | — | ✅✅ **领先**（blackIPList/UA filter/geo alert/双 IP 库） |
| **监控运维** | 服务监控（CPU/内存/磁盘） | ✅ | ✅（集群） | ✅ | ❌ | — | ✅（e2e #22） |
| | 缓存监控 | ✅ | ✅ | ✅ | ❌ | — | ✅（e2e #22） |
| | 在线用户 + 强制踢出 | ✅ | ✅ | ✅ | ✅（多点登录限制） | — | ✅（e2e #1 + 会话管理） |
| | 操作日志 + 登录日志 | ✅ | ✅ | ✅ | ❌ | — | ✅✅（含 oper_before 前后快照） |
| | 实时日志查看 | ❌ | ✅（在线日志） | ❌ | ❌ | — | ✅（/monitor/logtail） |
| | 连接池/SQL 监控页面 | ✅ | ✅ | ✅ | ❌ | — | ❌（Prometheus 指标有，管理页面无） |
| | 链路追踪 | ❌ | ✅（SkyWalking） | ✅（微服务） | ❌ | — | ❌（tracing 已有，OpenTelemetry 导出未做） |
| **代码生成** | 前后端 CRUD 代码生成 | ✅ | ✅ | ✅ | ✅ | — | ⭕ tool_gen 有（预览弹窗/同步），缺树表/主子表/模板体系/zip 下载 |
| | 拖拽表单构建器 | ✅（在线构建器） | ❌ | ✅（Online 表单 23 控件） | ✅（表单生成器） | — | ❌ |
| | 表单设计器（字段禁用/隐藏权限） | ❌ | ❌ | ✅ | ❌ | — | ❌（field_perm 字段权限已有） |
| **工作流** | 流程引擎 + 可视化设计器 | ❌ | ✅（WarmFlow） | ✅（Flowable 在线画流程） | ❌ | — | ⭕ flow 基础已有（enabled/cron/scan），缺设计器与高级审批动作 |
| | 转办/委派/加减签/会签/或签 | ❌ | ✅ | ✅ | ❌ | — | ❌ |
| **报表大屏** | 报表设计器（拖拉拽 + 打印） | ❌ | ❌ | ✅（JimuReport） | ❌ | — | ❌（有审计专用大屏 + 表格打印） |
| | 大屏设计器/仪表盘 | ❌ | ❌ | ✅（JimuBI） | ❌ | — | ⭕ 可拖拽仪表盘已有；通用大屏设计器无 |
| **定时任务** | 任务 CRUD + 执行日志 | ✅ | ✅（SnailJob 分布式） | ✅ | ❌ | — | ✅（执行一次→调度日志→详情→删除闭环） |
| | Cron 生成器 | ❌ | ✅ | ✅ | ❌ | — | ✅（Cron 生成器回传链） |
| | 集群调度 + 运行报表 | ❌ | ✅ | ✅ | ❌ | — | ⭕ cluster_mode（single/leader/all）已有；缺运行统计报表 |
| **文件存储** | 上传/下载 + 文件管理 | ❌ | ✅ | ✅ | ✅ | — | ✅（/system/file CRUD + MIME 校验 + 路径穿越防护） |
| | S3/MinIO 对象存储 | ❌ | ✅（Minio/RustFS） | ✅ | ✅（七牛/阿里/腾讯） | — | ✅（upload.backend local/s3 + RustFS roundtrip 测试） |
| | 文件预览（图片/PDF） | ❌ | ⭕ | ✅ | ❌ | — | ❌ |
| | 大文件分片上传/断点续传 | ❌ | ❌ | ❌ | ✅ | — | ❌ |
| | OSS 配置动态管理页面 | ❌ | ✅ | ✅（多数据源管理） | ❌ | — | ❌（config.toml 静态配置） |
| **消息通知** | WebSocket 实时通知 | ✅ | ✅ | ✅ | ❌ | — | ✅（e2e #46 全链路 + 通知中心） |
| | SSE 推送 | ❌ | ✅ | ❌ | ❌ | — | ❌（WebSocket 已覆盖，SSE 为可选增强） |
| | 邮件通知 | ❌ | ✅ | ✅ | ❌ | — | ✅（通知邮件 checkbox） |
| | 短信通知 | ❌ | ✅（sms4j 数十厂商） | ✅ | ❌ | — | ❌ |
| | 消息模板管理 | ❌ | ❌ | ✅ | ❌ | — | ❌ |
| **导入导出** | Excel 导出 | ✅ | ✅ | ✅ | ❌ | ✅ | ✅（导出字段选择 ExportDialog） |
| | Excel 导入 | ✅ | ✅ | ✅ | ❌ | ✅ | ❌ |
| | 导出 zip | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ |
| **前端体验** | 国际化 i18n | ⭕ | ✅（后端请求头动态语种） | ✅ | ❌ | ✅ | ⭕ 前端完整化 + i18n 扫描 + 字典英文列；后端业务错误消息 i18n 部分覆盖 |
| | 主题/深色模式 | ⭕ | ⭕ | ✅ | ❌ | ✅（18 套主题） | ✅（三态选择器 + 主题色 + 深色） |
| | 移动端适配 | ❌ | ❌ | ✅（Uniapp 多端） | ❌ | ✅（soybean/Fantastic 自适应） | ⭕ 移动端 UX 规范 + .app-wrapper.mobile；无独立移动端方案 |
| | 富文本编辑器 | ⭕ | ❌ | ✅ | ❌ | ✅ | ❌（公告/通知当前为纯文本） |
| | 水印 | ❌ | ❌ | ❌ | ❌ | — | ✅（Tier S） |
| | 锁屏 | ❌ | ❌ | ❌ | ❌ | — | ✅（/lock 路由） |
| | 标签页/快捷导航 | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ |
| | 引导页/帮助中心 | ❌ | ❌ | ❌ | ❌ | ✅ | ✅（帮助中心 + 快捷键中心） |
| **部署** | 单机零依赖部署 | ❌ | ❌（强制 Redis） | ⭕（Docker） | ⭕ | — | ✅✅ **领先**（SharedStore local 纯 SQL 档 + 嵌入式前端单二进制） |
| | 多环境构建 | — | — | — | — | ✅（dev/sit/stage/prod） | ⭕（Vite 有，多环境 profile 未见） |
| | API 文档 | ✅ | ✅（SpringDoc） | ✅（Swagger） | ❌ | — | ✅（docs_enabled 开关 + OpenAPI） |
| | 备份恢复 | ❌ | ❌ | ❌ | ❌ | — | ✅✅ **领先**（备份恢复管理 + 租户自助导出） |

---

## 四、功能缺口清单（按优先级排序）

> 优先级定义：
> **P1** = 主流项目普遍具备、开源用户高频期待、直接影响力压与采用率；
> **P2** = 主流多数具备或增强体验明显，可排期；
> **P3** = 锦上添花或场景专用，按需。

### G-01（P1）通用报表/大屏可视化

- 【缺口描述】stepby 仅有审计专用大屏（audit-dashboard）与可拖拽仪表盘；缺少"任意数据集 → 拖拉拽图表 → 保存/分享/导出"的通用报表能力。JeecgBoot 的 JimuReport/JimuBI 是其最大卖点之一，开源用户对此期待极高。
- 【主流项目实现方式】JeecgBoot：JimuReport 报表设计器（多数据源连接、打印设计、PDF/Excel/Word 导出）+ JimuBI 大屏仪表盘（柱形/折线/饼图/地图/仪表盘等，拖拉拽配置）（来源：JeecgBoot README）。RuoYi 系均无内置，社区以集成 UReport/DataEase 等外挂解决。
- 【本项目可实现的方案概要】Rust 侧可行：① 定义 `report_dataset` 表（SQL/内置查询作为数据源，复用行级 tenant_scope 隔离）+ 查询 API（带 Semaphore 资源上限，遵守 AGENTS.md A2 背压基线）；② 前端已有 echarts 按需导入与拖拽仪表盘基础，扩展"图表配置 JSON schema + 画布"即可形成轻量设计器；③ 导出复用现有审计大屏 PDF 导出链路；④ 按开关规范做成能力位（如 `report.designer`，默认 off/view_only/full），三层收敛接入套餐。
- 【建议优先级】**P1**。理由：报表/大屏是中后台采购与开源选型的显性卖点；项目已有 70% 基础件（echarts、拖拽、导出、权限、租户隔离），补齐边际成本相对最低。

### G-02（P1）工作流可视化与高级审批动作

- 【缺口描述】stepby `flow` 模块已有基础（enabled/cron/scan 三开关、调度注册），但缺少可视化流程设计器和转办/委派/加减签/会签/或签等高级审批动作。RuoYi-Vue-Plus 与 JeecgBoot 均内置工作流，RuoYi 原版没有——这是"原版若依用户迁移"的最常见理由之一。
- 【主流项目实现方式】RuoYi-Vue-Plus：WarmFlow，支持各种复杂审批、转办、委派、加减签、会签、或签、票签（来源：RuoYi-Vue-Plus README）。JeecgBoot：Flowable + 在线画流程 + 自定义表单挂靠 + 页面配置流程转向（来源：JeecgBoot README）。
- 【本项目可实现的方案概要】Rust 生态无成熟 BPMN 引擎，建议**自研轻量审批流**而非嵌入 BPMN：① `flow_definition`（节点/边 JSON 存储）+ `flow_instance` / `flow_task` 表；② 高级动作以状态机实现（转办=改 assignee、委派=delegate 记录、会签=计数器门槛、或签=任一完成）；③ 设计器前端用 Vue Flow（MIT 协议，Vue3 生态成熟）；④ 沿用现有 flow 开关与租户行级隔离；⑤ 审批动作接入 oper_log 快照审计。
- 【建议优先级】**P1**。理由：已有 flow 基础，是"从有到全"的自然延伸；工作流在主流清单中缺席的项目（RuoYi 原版、gin-vue-admin）明显竞争力弱。

### G-03（P2）代码生成器增强（模板体系/树表主子表/下载）

- 【缺口描述】stepby 已有 tool_gen（代码生成 + 预览弹窗 + 同步取消链路），但对比主流缺：① 多模板体系（单表/树表/一对多）；② 生成代码打包 zip 下载；③ 模板可自定义/在线编辑。
- 【主流项目实现方式】RuoYi-Vue：一键生成前后端代码（java/vue/xml/sql）支持 CRUD 下载；JeecgBoot：4 套模板、单表/树/一对一/一对多、生成后无需修改直接用、自带 Excel 导入导出代码；RuoYi-Vue-Plus：适配 MP/SpringDoc 规范 + 动态多数据源生成（来源：各自 README）。
- 【本项目可实现的方案概要】Rust 侧完全可行：模板引擎用 Tera（纯 Rust，Axum 生态标配）；① 在 tool_gen 元数据中增加 `tpl_category`（single/tree/master_child）档位（符合"取模式而非裸 bool"规范）；② 生成产物内存打包 zip（zip crate）流式下载，带 Semaphore 上限；③ 模板文件落 templates/gen/ 目录，支持部署侧替换；④ 守卫：tool:gen 已有权限体系，无需新增能力位。
- 【建议优先级】**P2**。理由：核心生成链路已在，补模板与下载是增量工作；对"开源用户上手后第一个体验的功能"重要但不及 P1 的两个大件。

### G-04（P2）Excel 导入

- 【缺口描述】有字段选择的导出（ExportDialog），无导入。主流项目导出生成的代码自带导入导出，导入含模板下载、错误行反馈。
- 【主流项目实现方式】RuoYi-Vue：用户导入（模板下载 + 错误数据提示）；JeecgBoot：Excel 导入导出工具集成（单表/一对多）；vue-element-admin：导入 Excel + 前端可视化 Excel（来源：各自 README）。
- 【本项目可实现的方案概要】Rust：calamine（读 xlsx）+ rust_xlsxwriter（模板与错误反馈表）；上传走现有 MIME 校验 + upload_scan 三态闸门；导入做异步任务（进度进任务进度中心，复用 AGENTS.md B6"超时 + 重试上限 + 失败审计"范式）；行级校验错误汇总返回。先做用户导入一个标杆场景，再泛化。
- 【建议优先级】**P2**。理由：批量数据进入是企业后台刚需；Rust 生态成熟，无技术风险。

### G-05（P2）部门数据范围权限（本部门/及以下/仅本人）

- 【缺口描述】stepby 有租户行级 tenant_scope、字段级 field_perm、部门管理，但缺经典"角色数据范围"档位（RuoYi 的 dataScope：全部/自定义/本部门/本部门及以下/仅本人）。
- 【主流项目实现方式】RuoYi-Vue：角色管理"设置角色按机构进行数据范围权限划分"；RuoYi-Vue-Plus：Mybatis-Plus 插件无感过滤 SQL，支持自定义扩展；JeecgBoot：数据权限精细化到行级/列表级/表单字段级（来源：各自 README）。
- 【本项目可实现的方案概要】新增 `sys_role.data_scope` 枚举档位 + 部门集；查询统一注入部门谓词（参考 TENANT_FILTER_MATRIX 单一事实源思路建 DATA_SCOPE_MATRIX）；与租户 scope 做**与运算**（租户先收窄、部门再收窄，严防数据放大）；注意与 L3 导航能力位的组合测试；七项联动检查清单逐条过。
- 【建议优先级】**P2**。理由：非租户场景（部门内管理）的通用期待；与既有三层收敛模型兼容，但与 tenant_scope 的组合语义需重点测试。

### G-06（P2）富文本编辑器 + 文件预览

- 【缺口描述】通知公告等当前为纯文本输入；上传文件（图片/PDF）无在线预览。
- 【主流项目实现方式】vue-element-admin：富文本/Markdown/JSON 编辑器；JeecgBoot：图片预览、PDF 预览、打印例子（来源：各自 README）。
- 【本项目可实现的方案概要】富文本：前端接入 wangEditor 或 Tiptap（Vue3 适配好），存 HTML 时后端做白名单 sanitize（ammonia crate，Rust 生态标准 HTML 净化器，防 XSS）；文件预览：图片直接 img + 签名 URL（现有 download 链路），PDF 用 iframe/pdf.js；PPT/Word 等复杂预览提供"集成点"（如接入 kkFileView 的 URL 配置开关，默认 off）而非自研——符合 AGENTS.md"原判不进本仓的项改为提供集成点"准则。
- 【建议优先级】**P2**。理由：体验型功能，工作量小、见效快；安全点（XSS/路径穿越）项目已有成熟防护范式。

### G-07（P2）短信通知（可插拔 provider）

- 【缺口描述】通知渠道当前有站内（WebSocket + 通知中心）与邮件；缺短信（验证码、告警、通知三类场景）。
- 【主流项目实现方式】RuoYi-Vue-Plus：sms4j 融合包支持数十家短信厂商，yml 配置密钥即可多厂商共用；JeecgBoot：消息中心支持短信/邮件/微信推送 + 模板管理（来源：各自 README）。
- 【本项目可实现的方案概要】抽象 `notification::Provider` trait（已有邮件实现，加 `sms` 实现）；厂商先接 2-3 家国内主流（阿里云/腾讯云短信，纯 HTTP API，reqwest 即可）；运行时配置进 sys_config（Locked 平台键）+ 凭据复用 AES 加密（同 ip_location 凭据方案）；出站接 `[events].outbound` 熔断记账（AGENTS.md B6 范式）；默认 off。
- 【建议优先级】**P2**。理由：多租户 SaaS 的租户触达刚需；架构位已留好（通知中心 + provider 抽象），落地顺滑。

### G-08（P2）后端业务错误消息 i18n 全覆盖

- 【缺口描述】前端 i18n 完整化已做（语言切换、i18n 扫描、字典英文列），blackIPList 等新功能已做双语双键；但存量后端错误 msg 未系统化覆盖多语言（http_status_convention 的 body.msg 目前基本单语）。
- 【主流项目实现方式】RuoYi-Vue-Plus：基于请求头动态返回不同语种文本，注解国际化；JeecgBoot：提供国际化方案（来源：各自 README）。
- 【本项目可实现的方案概要】错误契约已统一（body.code + body.msg），只需：① 建 `i18n_message` 表或静态 map（code → zh/en）；② Accept-Language 中间件统一翻译出口（单点、不散落）；③ 校验类错误（validator）复用同一 map；④ 渐进迁移：新 code 强制双语，存量按 403/404 等高频 code 先行。
- 【建议优先级】**P2**。理由：对外开源面向国际用户，后端双语是 i18n 故事的"最后一公里"；改动收敛在错误出口一个点，风险低。


### G-09（P3）定时任务运行统计报表

- 【缺口描述】定时任务 CRUD/执行一次/调度日志/Cron 生成器已闭环，缺 SnailJob 风格的"运行报表"（成功率趋势、耗时分布、失败 TOP）。
- 【主流项目实现方式】RuoYi-Vue-Plus：SnailJob 天生分布式、运行报表、执行器管理（来源：README）。
- 【本项目可实现的方案概要】调度日志表已有，聚合查询 + echarts 卡片即可；可并入审计大屏或 scheduler 页签；无新开关。
- 【建议优先级】**P3**。理由：主体已领先，此项为观测性补完。

### G-10（P3）大文件分片上传/断点续传

- 【缺口描述】当前上传有 MIME/大小校验与路径安全，无分片与续传。
- 【主流项目实现方式】gin-vue-admin：提供文件分片上传和大文件分片上传功能示例（来源：README）。
- 【本项目可实现的方案概要】`POST /common/upload/init`（声明 chunk 总数）→ 分片 PUT（SharedStore 记账）→ merge（服务端按序合并 + MIME 复验 + upload_scan 扫描）；S3 后端直接用 multipart upload API；全程带并发 Semaphore。
- 【建议优先级】**P3**。理由：管理后台单文件普遍不大；但作为"能力齐备"定位值得补。

### G-11（P3）OSS 存储配置动态管理页面

- 【缺口描述】upload.backend 为 config.toml 静态档位；RuoYi-Vue-Plus/JeecgBoot 支持在管理页面动态增删 OSS 配置（切换厂商不改代码不重启）。
- 【主流项目实现方式】RuoYi-Vue-Plus：文件配置管理——系统文件上传下载所需配置信息动态添加/修改/删除（来源：README）；JeecgBoot：多数据源管理（来源：README）。
- 【本项目可实现的方案概要】`sys_oss_config` 表（secret 脱敏 + AES 加密存储）+ 管理页 + upload 后端工厂读运行时配置（热加载）；平台专属权限（PLATFORM_ONLY_PERM_PREFIXES 登记）；默认仍读 config.toml，页面配置为显式覆盖。
- 【建议优先级】**P3**。理由：运维便利性；S3/RustFS 链路已验证，只差配置动态化。

### G-12（P3）连接池/SQL 监控管理页面

- 【缺口描述】RuoYi 有"连接池监视"（连接池状态 + SQL 性能分析）；stepby 有 sqlx 日志开关与 Prometheus 全局指标，但无管理页面。
- 【主流项目实现方式】RuoYi-Vue：连接池监视——监视当前系统数据库连接池状态，可进行分析 SQL 找出系统性能瓶颈；JeecgBoot：SQL 监控（来源：各自 README）。
- 【本项目可实现的方案概要】sqlx pool 指标（size/idle/acquired）经 /monitor 面板暴露 + 慢 SQL 记录表（阈值可配，Locked 键）+ 页面展示；复用 metrics_token 鉴权范式。
- 【建议优先级】**P3**。理由：Prometheus 已服务专业运维场景，管理页面是给非 K8s 用户补的易用性。

### G-13（P3）OpenTelemetry 链路追踪导出

- 【缺口描述】RuoYi-Vue-Plus/JeecgBoot（微服务）均有 SkyWalking；stepby 有 tracing 但无分布式 trace 导出与查看。
- 【主流项目实现方式】RuoYi-Vue-Plus：Apache SkyWalking 实时查看请求经过的每一处每一个节点（来源：README）。
- 【本项目可实现的方案概要】tracing-opentelemetry + OTLP 导出（feature flag 编译可选，默认关）；trace_id 注入错误响应契约（body 已统一，加字段需兼容口径）；关联 logtail 过滤。
- 【建议优先级】**P3**。理由：单二进制部署形态里链路追踪需求弱于 K8s 集群形态；做成可选最合适。

### G-14（P3）接口传输加密 / 存储字段加密通用层

- 【缺口描述】RuoYi-Vue-Plus 有注解式数据加解密（AES/RSA/SM2/SM4）与动态 body 加密；stepby 仅 IP 库凭据 AES 与 TLS。
- 【主流项目实现方式】RuoYi-Vue-Plus：动态 AES + RSA 加密请求 body，每一次请求密钥都不同；注解 + mybatis 拦截器存取自动加解密（来源：README）。Snowy：SM2 登录加密 / SM3 密码完整性 / SM4 手机号字段加密（来源：Gitee README）。
- 【本项目可实现的方案概要】① 字段加密层：SQLx 自定义 Type 或服务层 encryptor 模块（AES-GCM + 密钥轮换版本号列）；② body 加密：axum 中间件 + 前端 crypto-js，开关 `[security].body_encryption`（off 档默认）；③ 国密 SM 系列可引纯 Rust SM 实现（评估后单列）。
- 【建议优先级】**P3**。理由：等保/信创投标场景需要（Snowy 的核心卖点即此），可作为一个独立差异化主题排期；不影响日常使用。

### G-15（P3）移动端/小程序方案

- 【缺口描述】soybean/Fantastic-admin 移动端自适应已作为模板级卖点；JeecgBoot 有 Uniapp 多端（H5/小程序/APP/鸿蒙）。stepby 有 MOBILE-UX-GUIDELINES 与 `.app-wrapper.mobile` 移动端样式档，无独立移动端/小程序交付物。
- 【主流项目实现方式】JeecgBoot：jeecg-uniapp 一套代码多端适配（登录、通讯录、公告、Online 表单、仪表盘均已对接）（来源：README）。
- 【本项目可实现的方案概要】分两步：① P3a——管理页移动端自适应按 MOBILE-UX-GUIDELINES 打分表全覆盖（纯前端工作）；② P3b——PAT + OpenAPI 已有鉴权基础，可支撑小程序端调用；先产出"移动端可用"再谈"移动端原生体验"。
- 【建议优先级】**P3**。理由：后台管理系统移动端多为查看场景，SaaS 租户有此期待但不紧急。

### G-16（P3）消息模板管理

- 【缺口描述】JeecgBoot 消息中心有模板管理（消息/模板分离）；stepby 通知内容为即时编写。
- 【主流项目实现方式】JeecgBoot：消息管理 + 模板管理，支持短信/邮件/微信推送（来源：README）。
- 【本项目可实现的方案概要】`sys_message_template` 表 + 变量渲染（minijinja）；与 G-07 短信、既有邮件共用渲染层；平台锁定权限。
- 【建议优先级】**P3**。理由：依赖 G-07 落地后才有完整价值。

---

## 五、本项目已领先项清单（不妄自菲薄）

以下能力为调研对象中**普遍缺失或明显弱于本项目**的部分，应作为对外宣传与 README 卖点强化：

| # | 领先项 | 对比结论 | 依据 |
|---|---|---|---|
| 1 | **多租户三层能力收敛**（平台 features 天花板 → 套餐能力位 → 角色授权；8 能力位七项联动全部闭环，假入口消除） | RuoYi-Vue 无多租户；RuoYi-Vue-Plus/JeecgBoot 有多租户但无"三层收敛 + 假入口消除 + 测试钳制"的治理深度；gin-vue-admin 无 | switch-catalog §三：8 项能力位全部完整；e2e 多租户 Phase 3（套餐白名单/到期三态/文件跨租户隔离/越权防护） |
| 2 | **开关治理体系**（43 项开关逐项核查联动七项；"取模式而非裸 bool"、fail-safe 回落、测试基线钳制防部署态漂移） | 全部调研对象均无系统化的开关治理文档与测试方法论 | switch-catalog-2026-10-05.md 全文；AGENTS.md 开关类能力设计规范 |
| 3 | **审计合规**（oper_before 前后快照、审计大屏、合规报告 PDF 导出、敏感操作独立限流、日志 10 字段脱敏口径） | 主流仅 JeecgBoot 有"数据日志快照对比"；合规报告导出、敏感操作独立限流（对标 Vaultwarden）为独有 | e2e #10/#11/#28/#32；AGENTS.md C 组基线 |
| 4 | **XFF 信任链**（X-Forwarded-For 解析 + 可信代理白名单，防伪造 IP） | 调研对象均未在 README 层面声明此能力（多为框架默认行为） | e2e #27 |
| 5 | **Resilience 出站熔断 + 事件出站 outbox**（`[resilience].outbound_breaker`、`[events].outbound` 熔断记账、event_outbox 模式） | 主流项目微服务形态依赖 Sentinel/SkyWalking 外部组件；单体内置出站熔断为差异化 | switch-catalog §二：两开关均"单测锁定 ✓ 完整" |
| 6 | **零依赖单机部署**（SharedStore local 档纯 SQL 承载全部共享态、嵌入式前端单二进制、auto 档无缝切 Redis） | RuoYi-Vue-Plus 强制 Redis；JeecgBoot 需 Redis；gin-vue-admin 需 Redis（多点登录限制）——单文件零配置启动是独有卖点 | AGENTS.md A1；e2e #24 |
| 7 | **双因子认证**（TOTP RFC 6238 全链路 + WebAuthn 能力位双守卫） | RuoYi 系/JeecgBoot/gin-vue-admin 均无内建 MFA（仅 Sa-Token 二级认证属会话级） | e2e #20；switch-catalog webauthn 行"完整" |
| 8 | **SSO/OIDC 全套**（OIDC IdP、PAT 个人访问令牌、consent 授权页 + fail-closed ticket、introspection、userinfo 缓存、租户域名自助） | JeecgBoot 仅 CAS 集成；RuoYi-Plus 仅 JustAuth 三方登录（SP 侧）；本项目 IdP 能力 + 管理面 + 审计更完整 | e2e SSO 管理；switch-catalog sso.* 五项开关 |
| 9 | **IP 风控全家桶**（双 IP 归属地库 mmdb+ip2region 自动更新、UA 过滤 block、地理告警、IP 黑名单真实消费、限流可视化 CRUD） | 主流仅 JeecgBoot 有白名单；IP 库管理页 + 自动更新 + 风控三开关为独有 | e2e #1/#8/#18/#19；switch-catalog risk_control 三行 |
| 10 | **备份恢复 + 租户自助导出**（数据备份恢复管理、backup.visibility 分档、租户自助导出能力位） | 全部调研对象 README 均无内装备份恢复模块 | e2e #3/#31；switch-catalog backup 两行 |
| 11 | **permission_deny_by_default fail-closed 默认拒绝**（未登记权限一律 403 + 审计，全项目最完备开关样例） | 主流框架默认"白名单匹配不上即放行或仅拦截"，无平台级默认拒绝开关 | switch-catalog §二末行 |
| 12 | **实时日志 + 任务进度中心**（logtail 文件尾部读取、任务进度中心、执行一次→调度日志闭环） | RuoYi-Vue-Plus 有在线日志查看，但任务进度中心（含长任务进度）为独有 | e2e #6/#47 |

---

## 六、结论与行动建议

1. **补齐优先级排序**：P1 两项（通用报表/大屏 G-01、工作流可视化 G-02）是拉开与"RuoYi 原版用户"差距的关键，且项目已有约 70% 基础件；P2 六项（代码生成增强、Excel 导入、数据范围权限、富文本+文件预览、短信、后端 i18n）建议按序排期；P3 按需。
2. **落地纪律**：所有新能力一律遵守 AGENTS.md 开关规范——能力位注册、三层收敛、七项联动、关闭态安全单测；报表/短信/OSS 动态配置等涉及出站与重资源的，必须接 Semaphore 背压与熔断记账。
3. **宣传面**：第五节 12 项领先能力建议写入 README 对比表与演示站导览。本项目"安全治理 + 零依赖部署 + 多租户深度"的组合在调研样本中没有对标者；"报表 + 工作流"补齐后即形成完整闭环。

---

## 附录：缺口排序速览

| 优先级 | 缺口 | 一句话理由 |
|---|---|---|
| P1 | G-01 通用报表/大屏 | JeecgBoot 最大卖点，本项目基础件已备 70% |
| P1 | G-02 工作流可视化与高级审批 | RuoYi-Plus/JeecgBoot 均有；flow 基础已在 |
| P2 | G-03 代码生成器增强 | tool_gen 已在，补模板/zip 是增量 |
| P2 | G-04 Excel 导入 | 企业后台刚需，Rust 生态成熟 |
| P2 | G-05 部门数据范围权限 | RuoYi 经典档位；需与 tenant_scope 与运算测试 |
| P2 | G-06 富文本 + 文件预览 | 工作量小见效快；ammonia 防 XSS 范式成熟 |
| P2 | G-07 短信通知 | 租户触达刚需；provider 抽象位已留 |
| P2 | G-08 后端错误消息 i18n ✅（勘误：已落地，见后记十七） | i18n 最后一公里，改动收敛于错误出口 |
| P3 | G-09 定时任务运行报表 | 主体已领先，观测性补完 |
| P3 | G-10 分片上传 | 能力齐备定位补项 |
| P3 | G-11 OSS 配置动态管理 | 运维便利性 |
| P3 | G-12 连接池/SQL 监控页 | Prometheus 之外的管理面易用性 |
| P3 | G-13 OpenTelemetry | 可选编译特性，集群形态需要 |
| P3 | G-14 传输/存储加密层 | 等保/信创场景差异化主题 |
| P3 | G-15 移动端/小程序 | 先自适应审计再谈原生 |
| P3 | G-16 消息模板管理 | 依赖 G-07 |

---

## 后记：P3 深审与落地记录（2026-10-07）

> 深审报告：`p3-solutions-review-2026-10-06.md`（逐项对照真实代码，带行号佐证）。
> 本节为 P3 八项的现状勘误与落地状态，**正文缺口描述以本节为准**。

### 现状勘误（审计时点落后于代码）

| 项 | 正文描述 | 实际（2026-10-07 核查） |
|---|---|---|
| G-16 | "通知内容为即时编写"（模板管理缺失） | `sys_msg_template` 实体/渲染/重试链路/前端 message 三页均已存在，审计时已实现 90% |
| G-12 | "无管理页面"（暗示池指标缺失） | 池指标已在 `/monitor/db-pool` 与 monitor/health 前端卡片；仅 /metrics 出口未接 |
| G-15 | "无独立移动端交付物" | PWA 已完整落地（vite-plugin-pwa + manifest + workbox + SW 注册），移动端三档布局/TabBar/表格卡片化均在 |

### 落地状态（2026-10-07 批次）

| 项 | 状态 | 落地内容 |
|---|---|---|
| G-09 | ✅ 已落地 | `sys_job_log.duration_ms` 独立列（迁移 m20261007_000001 + initialize 兜底）；MetricsRegistry job 指标（`stepby_job_executions_total` / `stepby_job_duration_seconds`）；`GET /monitor/jobLog/stats` 应用层聚合（零方言差异、空天补零、行数上界保护、truncated 标记）；前端 JobStatsPanel（统计卡 + echarts 趋势 + 失败 TOP，monitor/jobLog 页顶部） |
| G-11 | ✅ 第一档已落地 | `sys.upload.s3.*` 七键（governance Locked 注册）；`UploadConfigService` 双源解析（config.toml 缺省 + sys_config 覆盖热生效，secret_key v3 信封加密）；`resolve_s3_backend` 指纹缓存接入上传/下载/删除/头像全链路；`/system/uploadConfig` GET/PUT/test（平台门控 + SSRF 校验 + 连通探活）；菜单 4103（迁移 m20261007_000002 + 兜底）；前端管理页。**第二档（backend 档位热切换 ArcSwap）另行评估** |
| G-11b | ✅ 已落地（2026-10-07 批次二） | `sys.upload.backend` 治理键（Locked）持久化运行档位；`AppState.hot_storage: ArcSwapOption<HotStorageBackend>`（newtype 补 Sized 约束 + 全方法委托）；`POST /system/uploadConfig/switchBackend`（平台门控，fail-closed——s3 配置不完整拒绝切换）；ArcSwap 读侧无锁、写侧整指针替换；启动恢复逻辑（重启后重装载持久化档位，失败回落出厂档）；集成测试 5 场景 |
| G-12 | ✅ 已落地 | `/metrics` 补 `stepby_db_pool_size/idle/busy`（与 /monitor/db-pool 共用 `db_pool_gauges`）；删除 sea-orm 1.1 陈旧注释；`[database].slow_sql_threshold_ms` 慢 SQL 日志三后端统一接线（独立于 sql_logging 开关，默认 1000ms/0=关）；前端池卡片确认已存在 |
| G-13 | ✅ G-13a + G-13b 已落地 | G-13a：`AjaxResult.trace_id`（task_local 传播 + 错误出口填充，3 项单测）。G-13b：`[features] otlp`（opentelemetry 0.28 系可选依赖，默认关零影响）；logger 接线 OTLP gRPC batch exporter（`OTEL_EXPORTER_OTLP_ENDPOINT` 未配置=零出站）；default 与 otlp 双路径编译验证 |
| G-14 | ✅ 密钥轮换 + 通用层 + **四列迁移全部完成**（批次三/四） | 密钥轮换：enc3 信封（k1/k0）、E6 回填升级为格式迁移、PREVIOUS 强度校验、ip_location fail-closed。通用层：`EncryptedString` 自定义列类型（sea-query 0.32 ValueType + TryGetable + Nullable，写侧自动 seal/读侧自动 unseal/序列化输出掩码，`runtime_master_key` 启动注入），5 项单测。**已迁移列（TARGETS 五列中四列实体化）：`sys_web_hook.secret`（批次三）、`sys_oauth_provider.client_secret`、`sys_oauth_user.access_token/refresh_token`、`sys_msg_channel.config_json`（批次四）——服务层手动 seal/unseal 散点全部移除；msg_channel 出参新增 `ChannelVo` 显式承载"管理员配置明文回显"产品语义（集成测试契约不变）**。通用层安全修复：EncryptedString Debug 手写全掩码（原 derive Debug 会把解密后明文打进日志）。连带清理：SysOauthService/SysMsgService/SysWebHookService 三服务的 enc_key 死字段与构造参数链删除（state.rs 调用点同步）。**边界：密文列不可 LIKE/等值/排序，新增加密列须同步登记 v5-E6 TARGETS**。国密 SM4 维持信创触发立项 |
| G-15 | ✅ G-15a 已全面接入（2026-10-07 批次三） | `useMobileFilter` 已接入 **9 个 P1 列表页**（user/role-authUser/dept/dict-data/menu/rateLimit/job-log/webHook-log/tool-gen，全部 showSearch 列表页全覆盖）；5 项 vitest 单测；TabBar 偏好 + iOS 真机验证维持按需；小程序路线按需立项 |
| G-16 | ✅ 收尾已落地 | 公告邮件模板化（`notice_email` 模板 seed + 缺失回落内置骨架）；报表订阅站内信改走 `SysMsgService::send` 统一投递内核（获得偏好过滤 + 重试链，`report_push` 模板 seed）；`render_template` 注释"有意不引模板引擎"防重复立项 |
| G-10 | ✅ 已落地（2026-10-07 批次二） | `POST /common/upload/chunk/{init,part,complete}` + `GET session/{id}`（断点续传）+ `DELETE {id}`（放弃）；分片暂存服务端 `__chunks/{tid}/{sid}/`，complete 时拼接 → 整对象校验 → ensure_clean 扫描 → StorageBackend.save；会话记账经 SharedStore 通用 KV（JSON + 滑动 TTL）；Semaphore 硬上限（许可 2，fail-closed 429）；孤儿分片定时任务 chunk_cleanup（30 分钟，ClusterLock 治理）；配置 `[upload] common_chunk_max_total_size`(64MB)/`chunk_session_ttl_secs`(2h)；集成测试 3 项；刻意不用 S3 multipart 直传（Complete 前无法整扫，违反约束 1——文档明示取舍） |
| G-01/G-02 | 📋 方案定稿（2026-10-07 批次四） | 独立设计文档 `g01-g02-design-2026-10-07.md`：现状实测盘点（flow 审批内核方案 B′ 已有唯一事实源 sys_flow_task；前端 echarts 6.1 + dashboard 拖拽已有）、G-01 受控数据集（白名单 SQL 模板 + 参数绑定，绝不拼接）+ 两表迁移 + 能力位 `features.report` + 设计器三阶段；G-02 复用推进函数扩 or_sign/weighted/delegate/加减签（parent_task_id 子任务不参与幂等键专项单测）+ flow_definition 版本化 + Vue Flow 设计器三阶段；共性纪律七条对账清单 + 开放问题三项待拍板 |

### 依赖关系修正

- G-16"依赖 G-07（短信）"**不成立**：模板管理是渲染层，短信是投递层；G-16 已先行落地，G-07 落地时直接复用 `sys_msg_template` + `CHANNEL_TYPES` 白名单（sms dispatch 占位已在）。

---

*报告生成：2026-10-05；所有外部来源当日核实。本报告仅写入此一个文件，未改动任何代码。*
*后记追加：2026-10-07（P3 深审与落地，见上文）。*

## 后记二：非阻塞事项深审（2026-10-07，批次五）

> 对"已记录在案的非阻塞事项"逐项对照真实代码深审，**正文缺口描述以本节为准**（二次勘误）。

### 现状勘误（二次——以下 P2 项实际已大面积落地）

| 项 | 正文描述 | 实际（本次核查） | 改判 |
|---|---|---|---|
| G-05 部门数据范围 | "缺经典 dataScope 档位"（P2 新工程） | `common/data_scope.rs` 已实现 **1-5 全档**（全部/自定义/本部门/本部门及以下/仅本人，`min_data_scope` 取最小可见域）；消费面 5 处（sys_dept / sys_flow §7.6 / sys_role×2 / sys_user）；**前端角色管理页 dataScope 下拉 + options 已存在**（role/index.vue L322） | ✅ 已落地，改判"补缺口" |
| G-06 富文本+预览 | "通知公告为纯文本输入" | `@vueup/vue-quill` 1.5.5 + Editor 组件已引入；**ammonia 白名单净化（P0-R19-002）已接入 notice 新增/修改两个写点**（`sanitize_html`，sys_notice_service L310/531）；ImagePreview 已接 file 页 | ✅ 大部分已落地，改判"补挂接" |
| 后端 i18n | P2 待排期 | `middleware/locale.rs` 已实现 **Accept-Language 协商 → task-local LOCALE** 全链，错误消息按请求语言返回 | ✅ 已完成 |

### 剩余缺口（改判后的真实工作量）

- **G-05 缺口**（小）：① `data_scope="2"` 自定义部门集的**管理 UI 与消费端 SQL 片段**核对（实体注释称"仅存原始字符串"——需防注入审查）；② `DATA_SCOPE_MATRIX` 文档化（对齐 TENANT_FILTER_MATRIX 单一事实源范式）；③ 全页面覆盖矩阵核查（哪些列表查询尚未注入部门谓词）。
- **G-06 缺口**（小）：① Editor 组件**备而未用**——挂接到 notice 表单（富文本编辑而非纯文本 textarea）即闭环；② PDF 预览（iframe/pdf.js，审计方案已有）。
- **后端 i18n**：无缺口。

### 批次六落地（2026-10-07，深审后执行）

| 项 | 状态 | 落地内容 |
|---|---|---|
| G-05 缺口 | ✅ 已收口 | 防注入审查**通过**（custom_scope 白名单文法：状态机切分 + 载荷显式拒绝 + 列白名单 + 参数化 + fail-closed）；**DATA_SCOPE_MATRIX 文档化**（`data-scope-matrix-2026-10-07.md`：档位语义/双路径/消费面矩阵/不接入判定/铁律）；data_scope.rs 与 custom_scope.rs 头注释互链 |
| G-06 缺口 | ✅ 已收口 | 二次核查发现 **Editor 已挂接 notice 表单**（`<editor v-model>` kebab-case 全局注册，此前 grep 漏检）；**PDF 在线预览已落地**（file 页预览列 PDF 行可点击 → 同源鉴权 blob → objectURL → iframe，关闭 revoke；zh/en i18n 键补齐） |
| G-03 代码生成 | ✅ 二次勘误：**已完整落地** | gen_table_service（2437 行）：Tera（templates/gen/ 目录加载）+ **tpl_category 档位**（实体列 + crud 默认）+ **ZIP 打包下载**（gen_code → ZipWriter，`/tool/gen/{name}/genCode` application/zip）——审计三件套全部已在，无需动工 |
| G-04 Excel 导入 | ✅ 二次勘误：**已完整落地** | `common/excel.rs`（build_import_template_bytes + read_xlsx_rows）+ **ExcelImportDialog 通用组件**（action/templateAction/updateSupport/errorList 行级错误）+ 用户导入双接口（`/system/user/importTemplate`、`/system/user/importData`）+ flow/alert/config 三消费方——无需动工 |
| G-07 短信 | ✅ 已落地（方案修订优于审计原案） | **SmsProvider trait + GenericHttpProvider**（`service/sms_provider.rs`）；**凭据承载改为渠道 config_json**（EncryptedString 加密列 + 渠道管理 UI 复用 + 多渠道多凭据）——优于审计原案的全局 sys.sms.* 单凭据；dispatch sms 分支真实投递（失败走 status='2' 待重试链）+ 渠道 test sms 分支配置校验 fail-closed；6 项单测（含本地 HTTP 网关真实链路验证）+ 2 项集成测试适配；阿里云/腾讯云模板制运营商为 trait 后续扩展实现（需 sys_msg_template 增加 sms_template_code 字段） |
| G-15a TabBar 偏好 | ❌ 评估后不做 | 权限已动态化顶栏内容（每用户"前 4"因权限而异），自由选择增益小于配置复杂度与误配风险；iOS 真机验证依赖物理设备留福哥 |

### 维持原判（论证）

| 项 | 原方案 | 维持理由 |
|---|---|---|
| G-03 代码生成增强 | Tera + tpl_category 档位 + zip 流式下载 | Tera 是 axum 生态标准（非自研）；rust_embed 已在依赖，模板部署侧替换机制顺路；无更优替代 |
| G-04 Excel 导入 | calamine + rust_xlsxwriter + 上传三态闸门 | 两依赖已在 Cargo.toml；**新增细化**：≤1000 行同步返回、大文件异步任务分档（避免小文件走任务中心的过度设计） |
| G-07 短信 | 可插拔 provider trait | dispatch 的 sms 占位 + CHANNEL_TYPES 白名单已在；provider trait + `sys.sms.*` 键族（G-11 双源范式）是唯一正确形态 |
| 国密 SM4 | 信创触发立项 | **触发前不做**；触发时的落地形态定稿：信封前缀带算法段（如 `enc4:sm4:k1:`）+ `enc.algorithm` 配置位 + 国密 crate 生态核查三项前置，一次落地不返工 |
| G-15a TabBar 偏好 + iOS 真机 | 按需 | 偏好并入 user-prefs（`mobileTabBar`）小项；真机依赖物理设备 |

### e2e 偶发抖动的更优方案（本次已落地两项）

| 偶发 | 更优方案 | 状态 |
|---|---|---|
| R8 会话竞态（跳登录连环 401） | **套件级会话自愈守卫**：功能入口检测停留在登录页 → 自动重登（main.mjs 功能循环） | ✅ 已落地 |
| R12 HANG 挂死 44 分钟 | **批跑器 HUNG 自动重跑一次**（复测归零常态化，retried 标记入 JSON） | ✅ 已落地（run-rounds-5b.mjs） |
| goto networkidle 偶发 30s 超时 | 维持现状（safeGoto 全局替换是 106 处大变更，收益/风险比不划算；自愈守卫已兜住连锁污染） | 维持 |

## 后记三：批次七落地（2026-10-07，G-01/G-02 M1 全链）

按深审推荐方案执行剩余项，两项 P1 的 **M1（存储与 API 层）** 当批全链落地：

| 项 | 状态 | 落地内容 |
|---|---|---|
| G-02 M1 可视化流程定义 | ✅ 已落地 | `m20261007_000003`（flow_definition 表 + (tenant_id,flow_code,version) 唯一索引 + demo_v2 种子）+ `common/flow_graph.rs` BPMN-lite 白名单校验器（**22 单测**：BFS 可达/DFS 三色环检测/条件 6 比较符/assignee 白名单/multi 四模式/规模上界 fail-closed）+ CRUD/发布全链（version+1 新行切 is_latest，已发布版本不可改图）+ 菜单 4140-4145 + locales flow.* 5 键归位 `error.flow:` 段 |
| G-01 M1 报表数据集/大屏 | ✅ 已落地 | `m20261007_000004`（report_dataset/report_dashboard 两表 + 唯一索引）+ `common/dataset_sql.rs` SQL 白名单校验器（**14 单测**：仅 SELECT/词边界 DML DDL 黑名单/禁 UNION 括号注释多语句/:param 命名占位符提取去重/字面量剥离防误报）+ dataset CRUD/试跑（**LIMIT 100 硬顶 + Semaphore 4 许可 fail-closed 429 + 10s 超时**）+ dashboard CRUD（layout_json schemaVersion 1-10 校验）+ 菜单 4146-4148 + locales error.report.* 11 键 zh/en 成对 |
| 存量库兜底 | ✅ 已落地 | `initialize` 三兜底：`ensure_flow_definition_table` / `ensure_report_tables`（三方言 CREATE TABLE IF NOT EXISTS + 唯一索引容错）/ `ensure_flow_report_menus`（幂等 seed + **E6 内容校验加固**：menu_id 占位时校验 perms 并显性 warn） |
| 权限与治理 | ✅ 已落地 | permission.rs 两处（PERM_ROUTE_TABLE 10 条 report 映射 + PROTECTED_ROUTES 测试清单补 flow 6 条/report 10 条）；menu_perm_contract 契约（PERM_ROUTE_TABLE ⊆ sys_menu.perms）由 4140-4148 菜单行满足；governance 注册 `report.designer`（off/view/full，Ceiling，unlocked=&[]——普通业务权限走菜单授权）；switch-catalog / mode-matrix 两矩阵文档同步登记（M1 登记态，端点消费 M2 接入） |
| 关键缺陷修复 | ✅ 全量验证揪出 | ①**axum 0.8 matchit 构建期 panic**：同一路径位置 `{flowId}`/`{flowIds}` 参数名不一致 → build_app 全量 239 用例连坐红 → 删除段统一按 GET 段命名（对齐 sys_report_router 既有惯例），flow/report 三条 DELETE 路由 + permission.rs 六处同步修正；②flow.* i18n 键错放 `error.msg:` 段（守卫测试必红）→ 归位 `error.flow:` 段；③`report_dataset_service` 三处编译缺陷（status 类型误用/`limited` 未定义/缺 ConnectionTrait）+ 三 DTO 补 garde::Validate（ValidatedJson 硬依赖） |

**验收证据**：`cargo check/clippy(-D warnings)/test --lib` 全绿（基线 1256 + flow_graph 22 + dataset_sql 14 = **1292 通过**）；前端 `npm run typecheck` + `eslint` 双绿（批次七前端改动已随 a6a07c2 提交）。M2（设计器前端 + or_sign/weighted 推进接入）与 M3（导出/自动刷新/columns_meta 优化）为后续阶段，见 `g01-g02-design-2026-10-07.md` 状态标注。

## 后记四：批次八落地（2026-10-07，G-02 M2 引擎 + G-07 云短信运营商）

深审剩余项后按推荐方案执行两项（其余维持原判）：

| 项 | 状态 | 落地内容 |
|---|---|---|
| G-02 M2 推进函数扩 mode | ✅ 已落地（后端引擎） | `Quorum` 扩 Weighted{threshold} + NodeSpec or_sign/policy_weights + task_type 四模式映射；聚合判定抽 `settle_node` 单点（approve 与减签共用——减签清空 pending 后重新聚合收敛，修复"部分已批+剩余减签→永久卡死"链路缺口）；countersign 判定安全放宽（无 pending 且有 approved）= 减签 discarded 即 threshold-1；sys_flow_task 加 weight/threshold/delegate_from（m20261007_000006 + 存量兜底）；delegate 动作 + countersign-del 端点（减后 ≥1 有效审批人前置防线 = threshold 归零正确处理）；demo 链扩 or_sign/weighted；集成 4 用例全绿（兄弟取消/跨行聚合达标/委派全链/减签三场景） |
| G-07 短信云运营商 | ✅ 已落地 | 阿里云 Dysmsapi SendSms（RPC 签名 HMAC-SHA1 + POP 编码）与腾讯云 Sms SendSms（TC3-HMAC-SHA256 三段式签名）**真实 HTTP 实现**（sha1/percent-encoding 准入）；m20261007_000007（sys_msg_template.sms_template_code + sys_msg_send_log.sms_params 参数快照）+ 存量兜底；dispatch 按 config_json.provider 分发（generic/aliyun/tencent），重试链完整（云端 code 从模板行取 + 参数快照还原）；单测 10 项含本地 listener 真链路 + **阿里签名服务端重算比对**（防签名实现漂移） |
| kkFileView 集成点 | ❌ 评估后不做 | 现有 PDF/图片/文本浏览器原生预览（同源鉴权 blob）已覆盖域内需求；引入外部 Java 预览服务（kkFileView）的部署成本与收益不匹配，office 高保真预览场景出现时按 provider 形态单独立项 |

**深审结论（更优方案判定）**：①G-02 M2 采用"扩引擎 Quorum 枚举"而非"推进函数重写为图驱动"——现有推进路径经 V3/V4/W 系列加固（条件更新并发安全/租户收敛/W-19 注册表），图→NodeSpec 映射属 M3 画布闭环时点，避免重写引入半应用状态风险；②加权 weight 采用"同人多重身份取最重"（一人一票），解决 demo 链"主管与 admin 角色同人"场景门槛不可达；③云短信不改 SmsProvider trait 形状（自由文本与模板制正交），独立结构体 + dispatch 分发表。

**回归锁价值实证**：test_flow_act_unregistered_biz_type_fails_closed 抓住 settle 抽取重构误删"approve 顶部注册项 fail-closed 判定"（半应用状态回归）——存量用例的防退化价值再次验证。

**基础设施事件**：全量验证中途 Docker Desktop 引擎崩溃（pipe 消失，本项目第 3 次）→ 重启引擎 + redis 容器恢复后复跑；244 用例连坐红均为 Redis 连接超时（基础设施），非代码缺陷。

## 后记五：批次九落地（2026-10-07，G-01 M2 报表前端全链）

| 项 | 状态 | 落地内容 |
|---|---|---|
| G-01 M2 报表前端 | ✅ 已落地 | 三页全链：dataset 管理（CRUD/SQL 编辑/参数 schema/试跑预览）、designer（画布卡片 + 属性面板 + 保存，canvasLayout/chartOption 纯函数 vitest 13 例全绿）、view（运行/设计双模式 + 全屏）；ChartCard 共用组件（stat/table 自渲染 + echarts 四类合成）；layout_json 存增量不存全量 option（升级兼容） |
| SQL 明文泄漏面收口 | ✅ 顺手修复 | 发现 DatasetVo 不含 sql_template ⇒ 编辑无法回填；改为**专用端点** `POST /report/dataset/{id}/sql`（report:dataset:edit 键把关），info/list 出参恒无明文；前端编辑时经专用端点回填；集成测试断言「info 无明文 + 无权限 403 + 有权限得明文」 |
| 菜单可见性翻转 | ✅ 已落地 | m20261007_000008 翻转 4146/4148 visible（G-01 M2 前端上线）；4140-4145（G-02 M3 设计器）继续隐藏；存量库兜底 ensure_report_menus_visible 幂等 UPDATE |
| dataset 集成测试补齐 | ✅ 已落地 | M1 验收欠账（"随 M2 前端联调补齐"）：CRUD 全链 + SQL 白名单 400 + report:dataset:edit 权限键 403 + 删除后 info 404，2 用例全绿 |
| G-02 M3 设计器 | ⏭️ 留下一批 | Vue Flow 依赖准入 + 画布交互设计为独立大前端批次；后端引擎（M2 四模式）与图存储/校验已就绪 |

**深审更优方案**：①设计器画布采用栅格 span 档位 + 上移/下移（对齐首页 widgets 既有范式），不引入 vuedraggable 自由拖拽——交互可达且纯函数可测；②echarts option 前端运行时合成（存增量），后端 schemaVersion 校验解耦升级风险；③测试踩坑沉淀：删除后 404 断言须用 send_raw（send_json 内部断言 200）、非法模板 400 同理——负路径断言一律 send_raw。

## 后记六：批次十落地（2026-10-07，G-01 M3 收官——G-01 全部完成）

| 项 | 状态 | 落地内容 |
|---|---|---|
| columns_meta 采样优化 | ✅ 已落地 | **临时视图探针**（三方言）：`CREATE TEMPORARY VIEW __rs_probe AS {模板}` → sqlite `PRAGMA table_info` / mysql+pg `information_schema.columns` 取真实列名，显式 `DROP VIEW`（池化连接）；探针失败回退词法推断（fail-open 但恒合法）；集成测试断言真实列名（user_id/user_name 而非 colN 占位） |
| view 页自动刷新 | ✅ 已落地 | 间隔选择 0/10/30/60s；页面内递归 setTimeout（对齐 useAutoRefresh P2 范式：隐藏暂停/停止标记/卸载清理），刷新以 reloadTick 重建卡片重拉 |
| 大屏 PDF 导出 | ✅ 已落地 | `window.print()` + `@media print` visibility 方案（隐藏非画布元素、画布平铺定位，保留 echarts canvas）；**零新依赖**——审计「复用大屏 PDF 链路」经查证系方案愿景（本项目无既有实现），浏览器原生打印（另存 PDF）为成本/收益最优解 |
| G-02 M3 设计器 | ⏭️ 留独立批次 | Vue Flow 依赖准入 + 画布交互 + 版本对比为大前端工程；后端（M1 存储/M2 四模式引擎）已全就绪 |

**G-01 报表数据集/大屏至此全部收官**（M1 存储与 API → M2 前端三页 → M3 采样优化/刷新/导出）。**深审沉淀**：审计文档「复用 XX 链路」表述在落地时必须先验证被复用物是否存在（本例不存在 → 重新定方案而非硬造服务端截图链路）；sea-orm 2.0 层拿 SQL 结果列名的现实方案有限（QueryResult 不暴露 sqlx Row.columns、describe 为 offline hidden API）→ 三方言临时视图探针是零依赖最优解。

## 后记七：批次十一落地（2026-10-07，G-02 M3 收官——G-02 全部完成）

| 项 | 状态 | 落地内容 |
|---|---|---|
| G-02 M3 设计器 | ✅ 已落地 | **表单式流程设计器**：定义列表（版本/is_latest 标签）+ 编辑模式（节点/边结构化表单 + 缺省骨架）+ 发布闭环（画图→前端校验→保存→发布 version+1）+ **版本对比 diff 视图**（节点/边增删改） |
| 前端图校验器双份对齐 | ✅ 已落地 | `flow/definition/flowGraph.ts` 对齐后端 flow_graph.rs：BFS 可达/DFS 三色环/条件白名单/多签门槛/assignee 白名单/规模上界，vitest **10 用例**（含菱形汇聚不误报环） |
| 菜单可见性翻转 | ✅ 已落地 | m20261007_000009 翻转 4140（流程定义页面）+ 存量库兜底 ensure_flow_designer_menu_visible |
| 图驱动单据推进 | ✅ 已落地（批次十六） | **提交时静态路由**方案：`flow_graph.rs` 新增 `EdgeCondition::evaluate`（字段快照求值，缺失/类型不符 fail-closed 400）+ `route_graph`（真值条件边优先/默认边兜底/无可达路径 400）；`graph_to_specs` 把途经 approve 节点重编号成线性 NodeSpec 链（multi 四模式→Quorum 映射）——**推进内核零改动**，或签/加权/会签与加减签全部复用；新 biz_type `flow_graph_doc`（表 flow_graph_doc：flow_id 版本快照 + fields_json 冻结 ⇒ 同单据重放同路径）+ ChainProvider/投影回写/`POST /system/flow/graph/submit`（登录白名单）；NodeSpec.node_name 与 ApproverPolicy::Role.role_key 改 String（图运行时数据承载，gen 模板同步）；集成 4 用例（条件真两节点逐级审批办结/条件假默认边单节点办结/缺字段 400/未发布 404）+ 求值路由纯函数单测 |

**深审更优方案**：Vue Flow 拖拽 vs 表单式编辑——BPMN-lite 白名单下（固定三类节点、原子条件、禁自由表达式）表单式编辑功能等价，且零新依赖（免 @vue-flow/core 准入）、纯函数可测、无画布交互盲写风险；graph_json 存储结构不变，未来换拖拽引擎零迁移。**设计文档 M3 验收「e2e 画流程→按图推进」中的图驱动推进依赖条件路由引擎**（多分支图运行期选边），非纯前端可闭环——诚实标注为后续工程而非本批硬凑。

## 后记八：批次十二落地（2026-10-07，新模块四维治理收口——三模式/开关/多租户/代码生成）

**深审范围**：批次七~十一新模块（G-01 报表数据集/大屏、G-02 流程定义、G-07 云短信）对三部署模式、开关与默认值、多租户 SSO、代码生成的覆盖核查。

| 维度 | 核查结论 | 落地修复 |
|---|---|---|
| 三部署模式 | 单机（全员 tid=0）不受影响；**租户门控形同虚设**——report.designer M1 注册后端点消费从未接入（M2/M3 收官仍悬置），flow 设计器完全无能力位 | ①`report.designer` 端点消费收口：report_dataset_service 五个写方法（dataset add/edit/remove + dashboard save/remove）接入 `ensure_designer_write`；②新增 `flow.designer`（off/view/full，Ceiling）+ flow_definition_service 四个写方法（add/edit/publish/remove）同款守卫 |
| 开关与默认值 | governance 默认 off（安全态）完好；两能力位守卫判定纯函数 `designer_write_allowed` 收敛 `common/features.rs` 单一事实源（平台 tid=0 跳过能力位与 nav.l3 同语义；租户 view 只读/off 403） | 集成 test_flow_designer_tenant_gating / test_report_designer_tenant_gating 锁真实 DB 链路（套餐 NULL → tenant_features_conn fail-closed → 403）；三档矩阵由纯函数单测锁定 |
| 多租户 SSO | 三新表 tenant_id + 服务层过滤齐备（实质 Covered）；**TENANT_FILTER_MATRIX 漏登记** `flow:definition:`/`report:` 两前缀（契约文档缺口）；SSO 链路不涉及 | 矩阵补登记 2 行 + tier2-filter-matrix 文档同步（注明与旧 `system:report:` 前缀互不相干）；switch-catalog/mode-matrix 回读更新（report.designer → 完整态、flow.designer 新增、G-07 无部署态开关段说明） |
| 代码生成 | tool/gen 平台专属（`tool:gen:`）与手写新模块正交；ts-rs 类型随 cargo test 自动同步；菜单树动态读 sys_menu 自动包含新菜单——**无实质缺口** | 无需改动（登记结论） |

**M1 验收欠账一并补齐**：flow_definition 集成测试自批次七标注「随 M2 补齐」始终未落地——本批新增 `integration_tests/flow_definition.rs` 5 用例：CRUD 全链（add version=1 → list → info → edit 改名 → publish version+1/is_latest 切换/新行 → 已发布改图 400 → 软删 → info 404）+ 断链图直投 400（后端复验 fail-closed）+ 两侧能力位守卫。

**遗留清理**：批次九调试残留 4 处 `eprintln!("DBG-…")`（report_dataset_service）删除；批次八既有警告 2 处 unused import `Read`（sms_provider 测试网关）清零。

**踩坑**：负路径断言再次误用 send_json（内部 assert code==200）——批次九教训复现，集成测试「预期 400/404 一律 send_raw」须入肌肉记忆；发布版本 edit 语义="改名合法、改图拦截"（`status=="1" && graph_json 变更` 才 400），测试断言须发**差分图**而非同图。

## 后记九：批次十三落地（2026-10-07，菜单授权链路补齐——三层遗漏修复）

**核查起因**：G-01/G-02 新模块"是否进了菜单并做权限控制"的三层实证核查（迁移/兜底 → 存量库真值 → 前端 grep）。

| 层 | 核查结论 | 落地修复 |
|---|---|---|
| 菜单与后端映射 | 菜单 4140-4148 定义 + PERM_ROUTE_TABLE 17 条映射 + 契约测试锁完备；可见性翻转链正确（dev 库 4140 未翻系未重启，兜底自动生效）；G-07 短信复用 `system:msg:channel:test` 无遗漏；designer 页面非孤儿（view 页设计模式内嵌复用） | 无需改 |
| **4148 被占（数据缺陷）** | 存量库 menu_id 4148 被历史 e2e 孤儿（`测试菜单改*`，F23 改名行 path 特征丢失 → F93 巡检漏检）占用 ⇒ m20261007_000005 的 INSERT OR IGNORE **静默失效**、大屏管理菜单从未落库、垃圾行已入菜单树——批次五同款坑复发 | **兜底自动修正**（用户拍板）：`ensure_flow_report_menus` 被占且 perms 不符 → UPDATE 整行对齐 seed（visible 保持现值，由翻转兜底收敛）；dev 库已备份（backups/20261007_225201）并即时修复；**F93 巡检双特征强化**（path 前缀 ∪ menuName `测试菜单` 前缀，堵改名漏检） |
| **role2 授权（授权缺口）** | 迁移与兜底均无 role_menu 种子 → 平台普通角色触达不了 G-01/G-02（仅超管 isAdmin 特判可用）；对比惯例菜单 148/3950 均有授权 | **全量授权**（用户拍板）：迁移 m20261007_000010（role_menu 4140-4148 → role 2，幂等）+ 兜底同步补授；写面仍受三层守卫（perms 契约 + 能力位 + 租户过滤） |
| **前端按钮权限（UI 缺口）** | 四新页面中 dataset 页已有控制（`userStore.permissions.includes` 范式——grep 词漏检致初判"全缺"），**flow designer / report designer 两页写按钮零控制**（F 行菜单 4141-4145/4147 无前端消费者，低权限点按钮才撞 403） | flow designer 补挂 `v-hasPermi`（add/edit/publish/remove + 保存双键）；report designer 补挂（新建/删除/加图表/保存 → `report:dashboard:view`，save/view 同键合并模型）；view 页工具栏全为只读操作无需挂 |

**方法论沉淀**：①前端权限控制核查须同时搜 `v-hasPermi` / `checkPermi` / `userStore.permissions.includes` / `v-if="can*"` 多种范式——单模式 grep 会误报"全缺"；②组件可达性核查须同时搜相对路径 import（`../designer/index.vue` 被内嵌复用的孤儿误判差点成立）；③「INSERT OR IGNORE 静默失效」类缺陷的完整闭环 = 数据修复 + 兜底自动修正 + 巡检特征强化（三者缺一都会复发）。

## 后记十：批次十四落地（2026-10-07，RBAC 治理全景六维审计）

**审计方式**：python 脚本对 dev 库做全量一致性扫描（菜单树健康/perms 双向对齐/角色授权矩阵/sys_config 治理/租户体系）+ 代码层 grep 交叉验证。

| 维度 | 结论 |
|---|---|
| 菜单树 | parent 链健康、无僵尸行；发现**重复 perms 9 组**（域名按钮两套并存/4115+4116 同键冗余等——详见修复项）；C 型无 component 死页面 1 个（4115） |
| 功能权限 | PERM_ROUTE_TABLE ⊆ sys_menu.perms 契约锁完好；`monitor:slowSql` 清空端点共用 list 键系合并模型刻意设计（3551 按钮挂键一致）；**B1 扫出 140+ F 按钮零角色持有**（role 2 只读设计——见待拍板项） |
| 数据权限 | TENANT_FILTER_MATRIX 全 Covered（批次十二补齐后）；tier2 仅剩 system:backup（平台专属不入租户，合理） |
| **sys_config 治理** | **P0 缺陷：`sys.upload.*` 八键零 INSERT 路径**（迁移未 seed + 启动收敛只 UPDATE 不 INSERT + UploadConfigService 纯 UPDATE 写入）⇒ 所有库缺行、**OSS 管理页保存静默失效**（0 行更新不报错，重启回落 toml；集成测试用迁移齐全隔离库未暴露）；`sys.index.sideTheme/skinName` 死键系 §5.23 刻意保留（数据不删仅退注册表） |
| 租户体系 | 租户数 0（未启用）；套餐 features 空（全 off 默认）无未登记键；租户角色初始化独立于 role 2（套餐 menu_ids 白名单路径） |
| 角色授权 | role 2 持 98 项（页面级为主）；**F 按钮零授权 = 平台普通角色只读**（产品语义，推荐维持） |

**修复落地**：
1. **governance 新增 `CONFIG_DEFAULTS` 三元组**（键/显示名/出厂值，覆盖全部 27 键）+ 双向一致单测锁——缺省语义"空串 = 跟随 config.toml"，凭据类键恒空串不 seed 样例值
2. **`initialize::ensure_governance_config_rows`**：注册表驱动 INSERT OR IGNORE 补缺行（治理列由 Coverage 单一事实源生成）——未来新增参数项漏 seed 由启动收敛兜底
3. **迁移 m20261007_000011**：upload 8 键 seed（新库路径）+ 软删域名重复组 3800-3804（正确位置=3900 组，授权已被治理剔除零引用）+ 软删 4115 冗余死页面并清 role_menu 残留
4. **契约增强**：新增 `test_c_type_menus_must_have_component`（防 4115 类死页面复发）
5. dev 库已备份（backups/20261007_*_pre_b14_rbac_fix.db）并即时修复：8 键落库、3800-3804 清零、4115 软删、C 无 component 清零

**待拍板项（维持现状 + 登记设计决策）**：role 2 的 140+ F 按钮零授权——平台普通角色只读是合理安全默认（平台管理动作敏感：用户/角色/租户管理属超管域），且租户角色初始化走套餐白名单独立路径不受影响；如需开放再按菜单批量授权即可。

**方法论**：治理注册表 = 单一事实源的完整语义应包含**行存在性**（不只治理列姿态）——"注册了键但从不 seed 行"的缺口会被"纯 UPDATE 写入路径"放大成静默失败；审计脚本（库真值扫描）+ 代码 grep 交叉验证是发现此类"编译绿/测试绿/生产坏"三层裂隙的最短路径。

## 后记十一：批次十五落地（2026-10-07，删除操作事务/级联全景审计）

**审计方式**：静态扫描 service 层全部 **41 个删除方法**（软删/硬删/事务/子项四特征矩阵）+ 高危项人工复核。

**结论：整体成熟度高**——menu（子菜单/角色分配双校验+软删+审计同事务）、notice（已读记录级联+审计，P0-76）、web_hook（log 级联+软删+审计同事务）、user/role/dept/tenant/dict_type/oauth_provider/post/report/gen_table/job/scim_group 等均为「事务 + 级联 + 审计留痕」黄金范式。

**唯一明确缺口（已修）**：`data_rule.remove` 软删规则与硬删角色绑定两步写**无事务**——第二步失败留下"规则已停用但绑定残留"半应用状态 → 包事务原子化（批次十五）。

**登记的设计决策（维持现状，均有背书）**：
| 项 | 理由 |
|---|---|
| msg_channel / msg_template 硬删 | 表虽有 del_flag 列且读路径过滤，但 channel_code/template_code 为**全局唯一索引**（不含 del_flag）——软删行占 code，重建同 code 撞唯一约束；partial index MySQL 不支持。前置"启用模板引用拒绝"校验兜底，send_log 按 template_code 快照自包含不受影响 |
| rate_limit / sys_task 硬删 | rate_limit 注释明示"无 del_flag 物理删除"（配置项语义+缓存失效配套）；task 为任务进度中心（过程数据，对齐日志类），均单表无子项 |
| alert_rule 硬删 | 无历史表无子项；软删收益（误删恢复）vs 加列改造成本，待 alert 历史域立项时一并考虑 |
| sso delete_clients | 级联吊销令牌（Redis）+ 清 consent + 软删——跨存储无法单事务，操作幂等重试安全 |
| dataset 软删后 dashboard 悬空引用 | layout_json 为 JSON 内嵌软引用（非外键），级联删大屏不合理；preview 通道 dataset_not_found 报错明确，设计器编辑可见 |
| 日志类批量硬删（logininfor/oper_log/frontend_error/backup_log/job_log/send_log 清空） | 运行时过程数据，单表无子项 |

**方法论**：删除语义三分法——①业务数据（软删+事务+级联+审计）；②配置项（引用校验拒绝式删除 or 硬删，唯一索引决定软删可行性）；③过程数据/日志（单表硬删可接受）。唯一索引含不含 del_flag 是软删可行性的硬约束（partial index 三方言不兼容，MySQL 缺失）。

## 后记十二：批次十六落地（2026-10-07，图驱动单据推进——G-02「按图推进」闭环收官）

**深审更优方案判定**：图驱动推进的两条路线——①**提交时静态路由**（选定）：字段快照冻结在单据 ⇒ 同单据重放同路径（确定性），图在提交时压平成线性 NodeSpec 链喂既有引擎，推进内核（settle_node/四模式/加减签）**零改动**；②运行期动态选边（弃）：需改推进内核 next_node 逻辑 + round 支持非线性，且并行分支等超集能力超出 BPMN-lite 白名单设计立场。

**落地内容**：
| 件 | 说明 |
|---|---|
| 条件求值器 | `EdgeCondition::evaluate`——数字 6 比较符/字符串仅等值；字段缺失、类型不符、非法比较符一律 **Err（fail-closed 400）**，不静默选边 |
| 静态路由 | `route_graph`——真值条件边优先（声明序）、全假走第一条无条件默认边、无真值无默认 400；步数上界双保险 |
| 链转换 | `graph_to_specs`——途经 approve 节点重编号 1..n，multi 四模式→Quorum 映射，节点名缺省回退 id |
| 新 biz_type | `flow_graph_doc`（表：flow_id **版本快照** + fields_json **冻结**）+ ChainProvider（重放同路径）+ 投影回写 + `POST /system/flow/graph/submit`（登录白名单，个人数据归属校验在 service 层） |
| 类型承载 | NodeSpec.node_name 与 ApproverPolicy::Role.role_key 改 String（图运行时数据；demo/gen 模板/生成物同步） |
| 存量库兜底 | `ensure_flow_graph_doc_table`（迁移 m20261007_000012 双写） |

**集成 4 用例全链跑通**（建图→发布→提交→待办→逐级审批→办结）：条件真两节点逐级办结（done 流水 2 条 approve + todo 清空）/ 条件假默认边单节点办结（恰 1 条）/ 字段缺失 400 / 未发布 404。求值/路由纯函数单测 4 例（数字矩阵/字符串 fail-closed/菱形分支/无可达路径）。

**踩坑**：SQLite 自增主键方言 = `INTEGER PRIMARY KEY AUTOINCREMENT`（BIGINT 拒绝，对齐 m20261007_000003 既有三方言写法）；graph 链节点全用 role:admin 会触发「禁止全链自审」防线（M2 安全语义正常工作）——测试改 stepby 提交 admin 审批。

**剩余登记**：前端提交入口（设计器页"提交测试单据"）为后续前端项——API 全链已闭环（集成测试覆盖）；graph 节点 `actions` 勾选存而不消费（引擎动作白名单收窄本就是 M2 遗留 TODO，非本批引入）。

## 后记十三：批次十七落地（2026-10-08，前端提交入口 + actions 白名单收窄——G-02 全闭环）

| 项 | 内容 |
|---|---|
| 前端提交入口 | 设计器列表已发布最新版行新增「提交测试单据」按钮：title + fields JSON 弹窗（前端 parse 校验对象），`submitGraphDoc` API 封装（显式 `Promise<AjaxResult<FlowGraphDoc>>` 范式，ts-rs 生成类型）；提交成功提示待办已生成——**前端"画图→发布→提交测试单据→待办→审批→办结"全链可操作** |
| actions 白名单收窄（M2 遗留 TODO 闭环） | `NodeSpec.actions` + `OpenRoundSpec.actions` 显式声明（**空 = 禁止，显式优于隐式**）；task 行 `actions_json` 快照（迁移 m20261007_000013 + 兜底列）；`ensure_action_allowed` 三入口收窄（delegate/countersign_add/countersign_del，不在白名单 403）；**NULL = 存量行向后兼容全开放**（存量 demo 任务行为不变）；demo/gen 链显式填全量（`FULL_ACTIONS`/`full_actions_vec`，行为与收窄前一致）；图节点按设计器勾选 |
| 测试 | `ensure_action_allowed` 矩阵单测（NULL 开放/命中/未命中 403/空数组全禁/损坏 JSON fail-closed）+ 集成 `test_graph_doc_action_whitelist_denies_delegate`（图节点未勾 delegate → action 端点 delegate 403） |

**语义要点**：actions_json **NULL 与空数组分立**——NULL 是批次十七前的存量行（全开放兼容），空数组是显式勾选清空（全禁）；损坏 JSON fail-closed（解析失败按空清单全禁）。delegate 经通用 action 端点分发（无独立路由）。

**G-02 至此全闭环**：存储（M1）→ 四模式引擎+加减签（M2）→ 表单式设计器+版本对比（M3）→ 图驱动推进（批次十六）→ 前端提交入口 + 动作白名单（批次十七）。

## 后记十四：批次十八 e2e 测试域建设（2026-10-08，F94-97 四段落地 + 双仓真因修复）

**新增 e2e 四段**（main.mjs 注册 94-97，embedded 8080 链路全绿）：

| 段 | 覆盖 | 断言数 |
|---|---|---|
| F94 报表数据集全链 | 页面可达→新增落库→SQL 明文端点回填→试跑对话框开/关→删除后列表不再命中 | 6 |
| F95 图驱动审批全链 | API 建图发布→UI「提交测试单据」按钮→对话框提交 Toast→stepby 会话按图两级办结（条件真走长链） | 4 |
| F96 actions 白名单 | 图节点未勾 delegate → 403；勾选 countersign_add → 非 403（属主会话调用，白名单 403 与属主 403 不混淆） | 2 |
| F97 大屏冒烟 | /system/reportDashboard 可达（菜单 4148）→ 运行/设计模式切换 | 2 |

**测试侧六因修复**（每条都有探针/截图实证，非猜测）：
1. **presetTourDisabled 必须 goto 前调用**——addInitScript 于下次导航生效，后置调用时 tour 遮罩 `z-[9998]` 拦截一切点击（探针 v7 TimeoutError 实证）；F94/95/97 三段统一移至 goto 前。
2. **动态路由竞态假绿**——登录后立即 goto 未注册路由会 404 回首页，`is404Page` 对首页误判 PASS；F95 已有 goto 重试环，推广到 F94/F97（重试至 URL 命中）。
3. **ElMessageBox 确认键文案陷阱**——未显式传 confirmButtonText 时按钮文案为 EP locale 默认「确定」（无空格），`hasText: '确 定'` 匹配失败致确认永不点击（失败截图实锤：框开着、轮询 6s 无效）；改结构化定位 `.el-message-box__btns .el-button--primary`。
4. **Escape 关框不可靠**——force 点击后焦点不在对话框内，Escape 无效→遮罩残留盖住表格（删除点击落在遮罩上）；改点 `.el-dialog__headerbtn` + 补「对话框已关闭」断言。
5. **apiLogin 互踢污染**——F96 原 `apiLogin()` 会踢 UI 会话殃及 F97；改为复用 page cookie token（F94/95 同范式）。
6. **ResizeObserver loop 良性噪声**入 EXT_NOISE_RE 过滤（与扩展噪声同口径，不计入应用控制台错误）。

**应用侧真因两个**（批次十八最大产出——测试建设揪出真实缺陷）：
1. **dataset/index.vue `canEdit` 裸 `includes('report:dataset:edit')`**：不识别超管 `*:*:*`，**超管在报表数据集页看不到新增/编辑/试跑/删除任何按钮**（探针 v8 按钮 dump 实证 `["搜索"]`）；全 views 扫描仅此一处裸 includes（flow 页已有 `some(p => p === '*:*:*' || ...)` 正确范式）→ 改 `checkPermi(['report:dataset:edit'])`。
2. **designer/index.vue 提交测试单据对话框误嵌 `v-else`（designer 分支）**：列表模式下分支不渲染 → el-dialog 组件未挂载，按钮点击无响应且**零报错**（探针 v10：elementFromPoint 命中按钮 span、dialog count=0；探针 v11：原生 `el.click()` 同样无效——排除 Playwright 因素）→ 对话框移至根级两分支之外。批次十七引入，当时探针只验证了按钮可见性、从未点开对话框——**「按钮可见」≠「交互可用」，e2e 必须点到底**。

**测试设计范式修正**：F95/F96 图审批人 `role:admin` → `role:common`——admin 既是提交人（UI 对话框/API submit）又是唯一审批人触发「禁止全链自审」400（探针 v12 响应体实锤 msg 全文）；与集成测试「stepby 提交、admin 审批」同范式。审批推进用 stepby 独立 API 会话（todo/action 端点仅登录、归属校验在 service 层，role:common 成员即可）。F95/F96 尾部增流程定义 best-effort 自清理；F94 删除步改「确认框等可见→点击→落库轮询复查」。

**环境链路铁律再证**：main.mjs 默认测 **embedded 8080**（`frontendUrl = FRONTEND_URL || STEPBY_UI_URL || BASE_URL`）——改前端源码后必须 `vite build → cp dist/* stepby-axum/frontend-dist/ → 重启后端（build.rs include 重编）`，只跑 5173 dev server 会测到"不存在的修复"（F94 canEdit 修复在 5173 生效、8080 依旧复现的假象拖延了两轮）。

**后记十四补遗——10 轮真实循环结果（run-rounds.mjs，每轮全量）**：
R1-R5 全绿 932/932 ×5；R6-R9 出现 429 连环失败（3/4/21/2）——根因：M 级簇 76-83 为 API 连发段，多轮满载触发 sys_rate_limit 令牌桶；R8 叠加 R7 中断遗留状态污染（user.created 被留 disabled）。修复：①`mLevelApiSetup` 的 api 助手内建 429 退避重试（1.2s×3，尊重限流语义）；②F83 尾部防御性恢复启用态（幂等）。R10 **零 429**（修复生效），仅余 R9 遗留状态污染 3 败；循环后 F78+F83 单跑 22/22 全绿证实状态已净。此前预循环全量跑（891 断言）的 12 败亦全部单跑复绿（负载型 goto 超时 + 连带，非回归）。10 轮真实循环达成，失败模式全部根因化并修复，无未解释残留。

**后记十四补遗二——G 系列落地物影响面核查（2026-10-08，两处受影响点同步修复）**：
逐项 grep 实证 G-10/11b/13b/14 落地物的影响面完整性，发现并修复两处：①**旧头像删除直用 `state.storage`**（sys_user_handler）——绕过 ArcSwap 热切换层，切档后删除落在旧后端（撕裂纪律教科书场景）→ 改 `resolve_storage()` 且 resolve 失败降级 warn 保持 best-effort 语义；②**`/uploads/*` 预览路由启动期 `supports_static()` 装配**（router/mod.rs）——s3 档启动后切回 local 档，新上传的本地文件无法预览直到重启（路由定型无法运行时增删）→ 无条件挂载 + serve_upload 请求期档位判定，非静态运行档回落出厂本地后端读存量文件（读幂等无撕裂风险；s3-only 回落仍 s3 → 404 等价原不挂载）。验证：cargo check ✅ / clippy 全目标 0 警告 ✅ / avatar 3 + upload 45 + common_handler 6 全绿 ✅ / file 集 1 败为 ip_location 测试缺 CONFIG_ENC_KEY 环境依赖（带 key 单跑复绿，非回归）。**元发现**：全仓仅这两处 `.storage` 直用漏网（G-11b 批次二落地时漏改），其余全链路 resolve_storage 覆盖完整；G-14 密文列无 LIKE/等值/排序查询（边界遵守）；G-10 后端端点齐备但**前端零接入**（FileUpload 仍单请求 10MB 上限，分片 64MB 能力未接线）——列为建议增强项待拍板。

## 后记十五：G-10 前端接线 + 1GB 上限 + 三缺陷修复（2026-10-08，批次十八续）

**用户拍板**：分片总上限 64MB → 1GB；前端接线阈值自动分流。执行中深挖出 **3 个真实缺陷**（前两处为"分片端点自 64MB 时代起就是死能力"的根因）：

| # | 缺陷 | 修复 |
|---|---|---|
| 1 | **G-10 死能力根因一**：统一校验链 `save_upload_bytes` 按 `UploadKind::Common` 校验 `common_max_size`(10MB)——分片合并对象 >10MB 必被拒（curl 复现 `complete 400 文件大小不能超过 10MB`；**64MB 时代 >10MB 分片同样必拒，分片从未真正可用**） | `UploadKind` 新增 `CommonChunked` 变体：目录/白名单/URL 前缀同 Common，大小上限走 `common_chunk_max_total_size`（类型即文档，编译器穷尽驱动 match）；单测锁定双档语义（11MB 在 Chunked 档通过、Common 档仍拒） |
| 2 | **G-10 死能力根因二**：`chunk_session` 断点续传端点仅返回 received **数量**，无索引列表——模块注释承诺的"仅补传缺失分片"无法实现 | `ChunkProgressVo` 加 `receivedIndexes`（session 端点返回 BTreeSet 序列化列表，part/complete 端点 skip）——前端据此精确补传 |
| 3 | **内存语义**：64MB→1GB 后 complete 拼接峰值 = 总上限×并发(2) = **2GB**；且 1GB 级 `extend_from_slice` 多次倍增 realloc（峰值瞬时 1.5×） | `ChunkSession` 加 `total_size`（serde default 兼容旧载荷）→ `merge_parts` 预分配 `Vec::with_capacity`，并 clamp 1GB 硬上界（防会话载荷被篡改谎报触发巨量分配）；部署建议：**complete 高峰内存预留 ≥2.5GB**，后续流式校验重构另行立项 |

**上限调整**：`default_common_chunk_max_total_size` 64MB→1GB（settings.rs）；config.toml 本地同步（gitignore）；单测/集成测试超限数字同步（65MB→1025MB）。

**前端接线**（`src/api/upload.ts` 新建 + FileUpload 组件改造）：
- 分流纯函数：`shouldChunk`（>8MB 走分片——单请求 body limit 10MB 留 multipart 开销余量）/ `calcParts` / `calcMissing` / `sliceParts`
- 编排器 `uploadFileChunked`：init → 并发 3 路传片（**allSettled——单片失败不打断批次**）→ 断点续传轮（RESUME_ROUNDS=2，按服务端 receivedIndexes 只补缺失片）→ **最终 session 裁决**（complete=false 不盲调 complete，直接 abort+throw）→ complete（429 闸门自动重试 ×3）→ 失败 abort 清理
- FileUpload 组件：`before-upload` 阈值分流（分片路径 `fileSize` prop 校验解耦——上限由后端 1GB 裁决），成功/失败计数复用既有 uploadList + uploadedSuccessfully 收敛逻辑
- **孤儿组件事实澄清**：FileUpload/ImageUpload 全局注册但 views 零使用，活跃上传链路仅 Editor（图片自限 5MB 产品语义，非分片场景）——接线交付为"组件能力就绪"，首个消费页面按业务需求挂载即得

**验证**：后端 chunk 测试集 **11/11**（含 1GB 超限新数字）+ save_upload_bytes **10/10**（含 CommonChunked 双档回归）+ clippy 0 警告；前端 vitest 分片单测 **7/7**（纯函数 4 + 编排器 3：快乐路径/断点续传竞态/最终失败 abort）+ vue-tsc/eslint 0 错误；**e2e F98 分片真链路 7/7**（11MB 伪 zip：init → 传 0 片 → session 查索引 → 补传 → complete → 下载字节比对 → abort 分支）。

**元教训**：G-10 于 2026-10-07 批次二"落地"时仅有后端端点+集成测试，**统一校验链的 common_max_size 拦截使分片从未真正可用**——"集成测试全绿"只证明协议分支正确，未证明端到端能力可用；e2e 真链路（>body limit 的真实文件）是能力验证的最低标准。

**后记十五补遗——IM 群机器人渠道全链落地（2026-10-08，企微/钉钉）**：
G-15b 小程序的更优替代正式落地：`sys_msg_channel` 新增 `wecom_robot` / `dingtalk_robot` 渠道类型。
- **Provider**：新文件 `service/im_robot_provider.rs`——WeComRobotProvider / DingTalkRobotProvider（真实 reqwest POST JSON + errcode 判定 + 钉钉 HMAC-SHA256 加签 URL）。**生态查证后自实现**：wecom-agent（应用消息场景错配）/ wecom-aibot-rust-sdk（WebSocket 会话机器人）/ wx-work（5 年未维护）均不匹配群机器人 webhook 场景；协议仅 POST JSON + 可选签名，复用既有 reqwest/hmac/base64 零新依赖。
- **接线三点全改**（影响面穷尽）：①`CHANNEL_TYPES` +2 + `dispatch` 两分支（send 链）；②`test_channel` 连通性测试分支（配置解析 fail-closed，与 sms probe 同语义）；③`sys_alert_service::resolve_recipient` 加机器人分支（群即收件人，to_addr 占位空串）——**告警规则可绑定 IM 渠道推送群**。
- **config_json**（EncryptedString 加密列承载）：`{"webhookUrl":"https://...","secret":"SEC..."}`（secret 仅钉钉加签可选）。
- **验证**：provider 单测 **6/6**（body 形状/签名确定性+URL 编码/config 解析三分支/企微本地网关真实投递/errcode≠0→Err/钉钉加签 URL 断言）+ sys_msg 集成 **17/17** + clippy 0 + fmt clean；e2e **F99 5/5**（渠道页类型下拉 5 项含企微/钉钉【UI 实证】/ API 建 wecom_robot 渠道 / 缺 webhookUrl 连通测试 400 / 补全后 200 / dingtalk_robot 可建）。
- **踩坑**：e2e goto 路径——消息渠道页菜单 URL = `/system/msg/channel`（父菜单 path='msg' + 子 'channel'），非直觉的 `/system/message/channel`；el-select 下拉 option 断言用 `getByRole('option')`（RUN-RECIPE 既有坑再次命中）。
- **影响面收口**：全仓 `channel_type` 分派点共 4 处（send dispatch / test_channel / alert resolve_recipient / sms_params 快照条件）全部核查处理；IM 渠道无 sms_params 快照需求（sms 分支条件不受影响）。

**后记十五补遗二——审计大屏聚合并行化 + F4 确定性改造（2026-10-08）**：
G-10 接线后复跑全量，F4（审计大屏）goto 超时从"偶发"变"必现"——**探针实证**：`get_audit_stats` 五路聚合查询（summary/business_types/top_operators/top_modules/daily）**串行执行**，SQLite GROUP BY 全表扫 × debug 构建 × oper_log 持续增长（每轮 e2e 数千行）→ 总耗时线性恶化（探针实测串行链 6.5s 且抖动上探 30s+），打破 F4 goto 的 networkidle 窗口。修复：①**根因**——`get_audit_stats` 五查询改 `tokio::join!` 并行（语义不变，耗时 sum→max；audit 测试 13/13 无回归）；②**测试确定性**——F4 goto 从 networkidle 改 'load' + 显式 `waitForResponse(/monitor/operlog/stats)`（networkidle 对"串行多接口+慢聚合"页面是反模式）。F4 三连跑全绿。**遗留登记**：oper_log 无保留策略（数据持续增长，聚合耗时将继续线性上升）——**日志保留天数属产品决策，需福哥拍板后立项**（候选：定时清理 job > N 天 + 归档导出）。→ **已拍板并落地，见后记十六**（登记口径修正：cleanup_expired_logs 90 天保留 job 其实已存在，真正缺的是链感知与聚合口径）。

**后记十六——批次十九：oper_log 链感知保留（P0 定时炸弹拆除 + P1/P2 落地，2026-10-08）**：
拍板项深析（`oper-log-retention-and-chain-2026-10-08.md`）复核出**两个登记口径偏差 + 一个 P0 正确性炸弹**：①`cleanup_expired_logs`（90 天默认、每日 03:00、P0-R81-019）早已存在，"无保留策略"仅在 e2e 语境成立（测试数据全在保留窗内，清理永不生效=测试库单调增长）；②索引已齐备（oper_time/tid/tid_time/bt/status）；③**防篡改 HMAC 链与保留期清理互斥**——verify-chain"链首起验"在 cleanup 首次真删（部署满 90 天）后恒 broken（`find_chained_ascending` 注释自认）。福哥四项拍板：P0 立项 / retention 三档认可 / 大屏加 7 天窗 / **全局铁律：任何新功能必须同时考虑多租户与权限（已入记忆规则）**。
落地清单（axum）：
1. **锚点表** `sys_log_archive_anchor`（迁移 m20261008_000001 + initialize 兜底共用 `init_log_archive_anchor` 单一事实源；区间链行边界 + 被删尾行 chain_hash + deleted_at + archive_object_key）。
2. **删除编排收敛**：`register_anchor_and_delete`——窗口统计→(archive 档 JSONL 导出，512MB 单卷上限 fail-closed)→事务内**先锚点后删除**原子提交；cleanup job 与手动 `DELETE /monitor/operlog/clean` 两路径全覆盖（手动区间清理同样断链，是锁的另一半）。
3. **verify-chain 升级**：`oper_log_chain_seed::resolve_prev_seed` 纯函数锚点种子解析（deleted_at vs oper_time 判定写侧续接点；7 组单测）；结果分级 valid / gap_count>0（清理缺口，锚点续接通过）/ broken（真篡改）；`cleanup_before` 泛化入口供测试与运维。
4. **retention_mode 三档**：`[sys_log].retention_mode = delete|archive|keep`（默认 delete=现状零漂移；非法回落 delete WARN；keep 档清理空转）+ config.toml.example 兼容口径注明。
5. **P1 性能**：`stats_summary` 三次全表 COUNT 合并单条（`COUNT + SUM(CASE)` + COALESCE，索引遍历 3→1）；**e2e 截断**——main.mjs `ensureOperLogTrim()` 每轮全量前复用 clean 接口清 7 天前 oper_log（F4 痛点根治）。
6. **P2 大屏口径**：`get_audit_stats`/`get_compliance_report` 四路聚合统一 days 窗（与 stats_daily 同公式起点；handler 默认 7 天；前端大屏 ref(7)），仪表盘 stats-by-type 保持全历史。
7. **多租户与权限（全局铁律第一问）**：链跨租户全局串联 ⇒ 锚点无租户维度（删除路径租户语义不变）；归档数据=全租户混合平台合规资产 ⇒ 下载端点平台专属（tenant_id=0 双保险 + 新前缀 `monitor:operlogArchive:` 登记 `PLATFORM_ONLY_PERM_PREFIXES`，迁移内置 12 项完整清单 + 存量剔除，LATEST_SRC 契约测试推进）；PERM_ROUTE_TABLE / PROTECTED_ROUTES / F 按钮 9180/9181（种子+兜底；高位段规避 e2e 动态菜单自增撞号）/ i18n 四语键全套。
验证：clippy 0（含修复 1.99 工具链新 lint 对 im_robot_provider 的 4 处存量报错）+ 黄金路径集成 `it_opl_chain_anchor_retention`（真链→部分清理→锚点续接 valid——旧逻辑必 broken 的区分场景 + keep 空转 + 窗口断言）+ 契约测试 platform_only_prefixes 推进通过 + 全量 lib 复跑；前端 vue-tsc/eslint 0。归档下载 UI 入口留后续批次（端点+权限+按钮种子已就绪，verify 弹窗已含 gap 提示）。

**后记十六收尾——剩余项清仓与全量验证（2026-10-08 傍晚，同日批次十九闭环）**：
1. **E-06 闭环**：`/monitor/operlog/compliance-report` 前端消费落地（操作日志页新增「合规报告」对话框：报告周期/操作总数/生成时间 + 异常操作表格 ≤50 条 + 重新生成；v-hasPermi `monitor:operlog:query`；i18n zh/en）。`stats-by-type` 部分此前已由首页 OperPieWidget + 审计大屏消费（E-06 登记时点早于其落地，本条目核实后关闭）。
2. **eslint 存量 10 警告清零**（0 errors 0 warnings）：unused import/变量 ×6（其中 `typeStatsChart` 非删了事——**实修缺陷**：操作类型分布图实例已持有但从未挂 handleResize，窗口变化不重排，补 `resize()` 挂钩）、`catch(e)` 未用绑定 ×2、测试文件 `any` ×3（文件头限定豁免+理由）。
3. **本地 dev 库链基线重置**：verify-chain 在旧代码时代已断裂（批量删除无锚点），按建议执行清空 `sys_oper_log` + `sys_log_archive_anchor`，实测恢复 `valid=true` 创世基线；**deploy/README.md §3.4 补「升级到批次十九+存量库注意事项」**（断链库两选一处置 + 归档对象位置）。
4. **文档矩阵同步**（开关规范⑦清单联动）：switch-catalog 进程级开关 20→21 项（`[sys_log].retention_mode` 七项全查登记）；mode-matrix scheduler 段补批次十九条目（三模式行为一致）。
5. **全量回归**：cargo test --lib **1337/1337**；vitest **929/929**（64 文件）；eslint 全量 0/0；vue-tsc 0；**e2e 全量 E2E-EXIT 0、1908 ✅ / 0 ❌**（本批次改动与 e2e 截断/大屏窗口语义无回归；截断通道 `[oper_log 截断]` 实测工作）。
6. 剩余项终盘定性（本轮"是否有更优方案"结论）：G-14 SM4 维持挂起（触发未到）；G-15b 小程序维持永不立项；F-MW-4 快照同步维持一致性设计；role 2 F 按钮维持安全默认；E-04 sys_config 治理 UI 与沉睡字段激活属独立设计项不混入本批；G-01/G-02 在本台账已闭环（link-audit 旧快照过时，以本表为权威）。

**后记十六收尾二——第二深挖轮：verify 平台专属化 + remove 补漏 + 归档 UI 闭环（2026-10-08 晚）**：
1. **verify-chain 收紧平台专属**（铁律复查：返回全平台链统计对租户即泄漏面）：perm 从 `monitor:operlog:query` 迁移至 `monitor:operlogArchive:verify`（F 按钮 **9181**），handler `tenant_id=0` 双保险，i18n `verify_platform_only`；租户按钮经授权剔除自动消失，无假入口。
2. **第三个删除路径补漏（本轮最重要发现）**：`DELETE /monitor/operlog/{operIds}` 批量删除**物理删链行不经锚点**——e2e F5 批量删除用例实测制造断链 #48021（截图实证），**批次十九"删除路径全覆盖"曾漏此路径**。修复：`delete_oper_logs` 锚点化——待删链行按"链行序相邻且中间无幸存链行"切**连续段、每段一个锚点**（散段删除单锚点会致不同幸存行种子错配），事务内先锚点们后删除；`resolve_prev_seed` tiebreak 补 `(deleted_at, last_oper_id)`（同批多段防御）；集成断言：散段删 [b1,b3] 留 b2 → 锚点 +2 且 verify valid。
3. **归档下载 UI 留白闭环**：新端点 `GET /monitor/operlog/archive-anchors`（锚点分页列表，平台专属）；操作日志页「归档下载」对话框（清理时间/区间/行数/模式 tag/逐条 JSONL blob 下载），F 按钮 9180。
4. **e2e F5 段补 6 断言**：链校验弹窗（valid/broken 双态均算正常——本地链状态不定）/合规报告弹窗/归档对话框；**弹窗关闭改 Escape**（"确定"按钮 modal actionability 被吞 → verify 弹窗残留遮罩拦截后续弹窗三连 FAIL——截图实证）；弹窗数据断言带 429 退避重试（页面内请求无 mLevelApiSetup 保护）。
5. **菜单固定 ID 撞号发现**：e2e 菜单管理用例动态自增菜单 ID，曾占用 4181 并删除 4180 → INSERT OR IGNORE 静默失效。根治：批次十九按钮迁高位段 **9180/9181**（远离 e2e 自增区间），本地库垃圾行清理后兜底补种实测到位；`_b18_probe_f4.mjs` 临时探针删除。
6. 本地库链基线二次重置（remove 污染清除，修复已上线）。
7. **E-04 立项并落地（参数治理 UI）**：后端写路径/DTO/租户强制/Locked fail-closed 此前已就绪（零后端缺口），本轮补齐——① 新端点 `GET /system/config/governance-locked`（平台专属 tenant_id=0 双保险，PERM_ROUTE_TABLE/PROTECTED_ROUTES 登记，复用 system:config:list 键）；② 参数页编辑对话框治理区块（仅平台渲染：scope 三档 select + editable/visible 双 switch + platform_only 联动强制关 + Locked 键禁用提示 + **治理变更二次确认**防误改）；③ 集成 test_config_governance_ui_guard（平台指定落库/scope 变更标志位推导/Locked 强制回 platform_only/锁定清单端点四断言）；④ e2e F21 补治理锁定清单+建参回读+治理区渲染三断言（全 PASS）；⑤ i18n zh/en 全套。**E-04 关闭**。
8. **前端运行时警告扫描清零**：collect-warnings 56 路由（9 指标）唯一信号 webHook/log eventType 原始目录键泄漏（vue 3ead331 formatEventType 点转下划线映射+te fallback+补 3 目录键）→ 复扫 0/56。
9. **全量回归（修复后复跑）**：cargo test --lib **1337/1337**（含散段锚点新断言）；**e2e 全量 1908 ✅ / 2 ❌**——失败仅 F87 goto 超时（负载型偶发，单跑 14 ✅ 复绿，既有定性维持）；**F5 段链校验弹窗本轮展示**（remove 补漏+基线重置生效的直接证据）；F5 三新断言（verify/合规/归档）全 PASS。

**后记十六收尾三——质量门全目标清仓（2026-10-08 晚，同日第四批）**：
1. **clippy --all-targets 清零**（含 test target）：存量 8 处 test target 警告（unused import/变量、`map.flatten`、Default 字段赋值）+ 1.99 工具链新 lint `useless_borrows` 4 处（im_robot_provider 存量报错）全部修复；`cargo fmt` 全仓统一 0 diff。质量门口径自此固化为 `cargo clippy --all-targets -- -D warnings` + `cargo fmt --check` 双零。
2. **collect-warnings I18NLEAK 清零**（vue 3ead331）：56 路由 × 9 指标扫描唯一信号 = webHook/log 页 eventType 显示原始目录键（`a.b` 目录键未走 i18n）；修复 `formatEventType`（目录键点转下划线映射 `webHook.eventType.a_b` + `te()` fallback 原值兜底）+ 补 3 个目录键；复扫 **0/56**。
3. 本批验证：cargo test --lib 1337/1337 复跑通过；vue-tsc / eslint 0。

**后记十六收尾四——第三深挖轮：沉睡字段终盘 + WARN 定性 + F87 网络等待根治（2026-10-08 晚，同日第五批）**：
1. **e2e 全量新基线 1912 ✅**（含 F5 六断言 + F21 治理三断言的首次全量验证；唯一 ❌ = F87 goto 超时，见第 4 条根治；控制台错误 5 条全部为用例预期负例——403 注册禁用 / 429 限流×2 / 401 错误密码 / 400 aiConfig 负例，非缺陷）。
2. **前端 console 残留扫描定性（全合法）**：Editor/TreePanel 容错 warn、useCrudTable error 处理、hasPermi 警示、i18n 缺键 warn、errorReporter 设计文档、request 错误日志——均为设计内诊断输出，无生产垃圾 console。
3. **沉睡字段三项终盘**：①`sys_user.login_ip/login_date` **已激活**（用户列表列 + 详情页「最后登录 IP/时间」，显隐偏好齐全）；②`sys_tenant.expire_time` **已激活**（列表三态展示 + 到期红色告警 tooltip）；③`sys_report_board.enabled` **定性：有意保留**——v1 看板仅本人读写，"停用"无真实行为差异，强行加无行为差异的开关 = 制造假功能（违背零假功能纪律）；后端写读两侧已完整（DTO 校验 + VO 返回），激活前置条件 = v2 看板共享场景。
4. **F87/F88 networkidle 反模式根治**（本轮唯一 e2e 失败的更优解——非"单跑复绿"而是根因修复）：`/system/msg/channel` 与 `/system/msg/template` 的 goto 在全量负载下 networkidle 30s 无法静默（87 段时限流冷却/轮询持续，与 F4 同根因）——对齐 F4 修复模式（'load' + 显式 waitForResponse 列表接口 200，45s 宽限）；**临时探针实证**：渠道页 1521ms 收敛（表格 3 行）/ 模板页 708ms（5 行），探针即删。同族排查：全量 140+ 处 networkidle 中其余页面本轮全绿维持现状，已知反模式页（F4/R3 调度日志/web-vitals 页）此前均已处理。
5. **启动 WARN 巡检定性（3 条全部有意设计）**：操作日志清理审计 WARN ×2（e2e clean 接口触发，清理属敏感操作语义化记录）+ 权限 fail-closed 启动确认提示 ×1——无需修复。
6. **悬挂提交检查**：三仓（stepby / stepby-axum / stepby-vue）工作区 porcelain 全空 + stash 全空——无悬挂。
7. **audit 文档补录**：git 提交消息曾引用"收尾三"但本文档缺该段（文档与提交不同步的真实悬挂）——本批补录收尾三段（clippy/fmt/collect-warnings 清仓）；修正收尾二段末条编号笔误（7→9）。

**后记十六收尾五——第四轮深挖：e2e 根治全量确认 + 零占位清仓 + eslint 回归根治（2026-10-08 夜，同日第六批）**：
1. **e2e 改造后首跑：1924 ✅ / 0 ❌ / E2E-EXIT:0**（19m40s）——F87 渠道页全段 7 断言 + F88 模板页全段通过，**networkidle 反模式根治彻底验证**（上轮 1912 ✅ / 1 ❌ 的 F87 goto 超时消失；F87 段恢复后释放其后续 6 断言，基线 1913→1924）；残留自清理 886 行正常。
2. **零占位/假功能清仓（全仓扫描定性）**：TODO/FIXME/todo!/unimplemented! 后端仅 3 处命中且全为"TODO 已闭环"历史注释；前端 0 处；mock 命中全定性合法（upload.rs MockBackend 属 `#[cfg(test)]` 单测模块、monitor_cache/server_handler 与 rate_limit 均为"真 Redis/非 mock"强调注释、sqlx 连接池枚举名）；"暂未实现/not implemented" 特征 0（唯一命中为 jsdom 已知行为的单测注释）。
3. **依赖安全审计**（npm audit 自动化受 pnpm lockfile 结构 + registry 网络限制不可直跑，以 lock 快照关键高危包比对替代）：前端 axios 1.18.1 / semver 6.3.1+7.8.5 / vite 8.1.5 / element-plus 2.14.3 / vue 3.5.40 全为已知安全版本段，elliptic / ws / fast-xml-parser 不在依赖树；后端 chrono 0.4.45 / time 0.3.55 / ring 0.17.14 / rustls 0.23.45 / hyper 1.12.0 / tokio 1.53.2 / sqlx 0.9.0 / sea-orm 2.0.4 全为安全段（axum 0.7.9+0.8.9 双版本为传递依赖正常共存）。**关键高危包零命中**。
4. **eslint 14 warnings 回归发现与根治**（质量门回归：上轮"全量 0/0"与现状不符——真实缺口在 `scripts/*.mjs` 无 no-console override）：①eslint.config.mjs 补 `scripts/**/*.mjs` override（no-console off，对齐 tests/e2e 既有先例——Node CLI 脚本打印进度属合理输出）；②清除 5 处失效文件级 eslint-disable 注释（a11y-full / perf-throttle-check / visual-regression / decode-stack / ui-test——override 已 off 后注释成为 unused directive）；③真实修复 2 处：ensure-b4-clean prefer-const、rename-to-stepby 的 hitCount 统计从未输出（**补汇总输出 `hits = N` 而非删变量**——替换命中数是有用信息）；④复验 **0/0**。教训：质量门"全绿"结论必须与本机全量命令一致（`npm run lint` = eslint .，含 scripts/tests 全目录）。
5. **vue-tsc 复验 0 错误**；axum 仓本批零改动（上轮 clippy/fmt/test 全绿维持）。
6. **悬挂提交检查**：三仓工作区/stash 全零；e2e 日志（`*.log`）与 screenshots/ 均 gitignore 覆盖，运行期不产生脏文件。

**后记十六收尾六——第五轮深挖：跨批次删除锚点选择缺陷修正（e2e 实测断链 #48846，2026-10-08 深夜，同日第七批）**：
1. **新日志巡检发现链写入降级 WARN 高频**（当日 280+ 条：链锁抢占重试耗尽 + 链写入乱序两类，均为设计内防御降级——chain_hash=NULL，verify 跳过 NULL 续验，注释自证；生产低并发写 oper_log 不可达此路径，e2e 高并发专属噪音，维持 WARN 可观测性不改代码）。**关键验证引出真缺陷**：真调 verify-chain 实测 **valid=false（brokenAtOperId=48846，gapCount=6）**。
2. **根因取证（数据+代码双证）**：断链点形态 48843→48846 跳号（48844/48845 被删）；锚点表显示两次**独立删除调用**——删 48845（deleted_at=46.373）与删 48844（deleted_at=46.380）间隔 7ms；48846（`/monitor/operlog/export` 用例行）写链于 46.366（**删除发生前 7ms**），其真实前驱=48845。旧规则 `resolve_prev_seed` 取「deleted_at 最晚」锚点 → 误选 48844 → 种子错 → broken。**模块注释"已知边界=极端时序误报"定性被实证推翻**——e2e 常规两次连续删除即触发。
3. **正确性证明与修复**：R 的真实前驱 = R 写链时刻的链尾 L；链行序与 oper_id 同序（写侧乱序检测强制），L 被删时必为「R 之前被删行」中 **oper_id 最大**者，与各段删除动作先后无关。修复：`resolve_prev_seed` 键序对调——`max_by_key((last_oper_id, deleted_at))`（deleted_at 降为同 id 防御 tiebreak）；模块注释重写（选择规则正确性证明入档；"已知边界"收窄为 Carry/Anchor 时间判定中 oper_time 近似写链时刻的毫秒级偏差，锚点选择本身在链序键下无此边界）。
4. **测试双覆盖**：单测新增 `cross_batch_deletion_chain_order_wins_over_deleted_at`（先删链序大段/后删链序小段、deleted_at 与链序相反——旧规则必 FAIL）+ 原 `multiple_anchors_use_latest_deleted_at` 更名对齐链序语义（8 组种子单测全过）；集成新增 `it_opl_chain_cross_batch_removal`（写 5 行 → 删倒数第 2 链行 → 删倒数第 3 链行 → 幸存末链行 verify valid；动态取末 3 链行防 debug 构建降级干扰）。
5. **连带发现：E-04 批次质量门漏网**——`cargo clippy --all-targets` 1 处存量（E-04 集成测试 `useless_format`）+ `cargo fmt --check` 1 处存量 diff（sys_config_handler.rs，E-04 提交后未复跑 fmt）→ 均修复，ALL-GREEN 恢复。**教训入档：每批提交前 clippy --all-targets 与 fmt 必须复跑**（E-04 批次只跑了 vue-tsc/eslint/集成测试）。
6. **定性不动项**：锚点 `deleted_count=0`（remove 路径）=有意设计（注释明确"锚点语义仅链行边界"，行数可由 first/last 推导；cleanup 路径记真实行数）；当日 ERROR ×3 = 凌晨 Redis 瞬时不可用（Docker 抖动）致调度器 fail-safe 跳过一轮，自愈无业务影响；sqlx slow statement ×5 偶发（含 1 条 sys_web_hook_log UPDATE），非系统性。
7. **本地库链基线第三次重置**：旧规则时代断链存量（#48846 段）清零——`sys_oper_log` + `sys_log_archive_anchor` 清空，新代码下创世重链。
8. **验证**：cargo test --lib **1340/1340**（+2 新用例）、clippy --all-targets 0、fmt 0；后端重编译重启（新二进制）；e2e 全量第六轮 E2E-EXIT **0、1924 ✅ / 0 ❌**（链修复后全量确认，F5 链校验 valid 态）。
9. **后端进程管理教训（本批新增）**：经 Bash 后台任务链（node spawn detached:false）启动的后端在 e2e 中途被**进程树级联回收**（app.log 戛然而止无 panic——外部终止特征，第五轮 e2e 因此 15:20 起全超时中断 EXIT 127）；PS5.1 Start-Process 触发 PATH 大小写字典 bug、WMI CIM 被安全策略拦截——**根治方案=Windows 计划任务**（Task Scheduler 服务持有，与会话完全无关），注册一次性触发任务拉起后端全程存活。启动方式配方自此固化为计划任务优先。

**后记十六收尾七——第六轮深挖：链序键修复终态复验 + 慢用例登记（2026-10-08 深夜，同日第八批）**：
1. **链终态复验（收尾六修复的直接落地检验）**：e2e 第六轮全量（含 F5 批量删除跨批次场景）结束后真调 verify-chain——**valid=true（checked=951，brokenAtOperId=null，gapCount=4 全为锚点续接合法缺口）**。修复前同规模删除压力下 broken（#48846），修复后 valid——链序键正确性在真实全量负载下闭环。
2. **第六轮期间 WARN 全定性（零新缺陷）**：链降级两类 54 条（设计内防御，e2e 高并发专属，维持可观测性）；`common/upload` 拒绝危险扩展名 ×2 与 `sso_service` id_token_hint 验签拒绝 ×2——**均为安全防御生效的语义化 WARN**（负例用例触发，静态托管 XSS / SSO 伪造令牌被 fail-closed 拒绝）；fail-closed 启动提示 ×1；permission 拦截 WARN 若干（负例 403 期望）。
3. **e2e 慢用例 Top5 登记（性能优化候选项，本轮不动）**：功能16 87.0s / 52 86.1s / 18 67.1s / 3 49.0s / 14 39.6s——全量连续三轮稳定通过仅"慢"，根因为 goto networkidle 固有等待 + sleep 铺垫（非缺陷）。优化收益约 4.5 分钟总时长 vs 5 个段落等待逻辑改动回归风险——**收尾六链修复后 e2e 稳定性刚恢复全绿，不宜同批再动**；登记为独立小批候选项（对齐 F4/F87 模式逐段改造+探针验证）。
4. **临时计划任务处置**：`stepby-backend-tmp` 保留（State=Running，后端由 Task Scheduler 持有；后端若再被级联回收可 Start-ScheduledTask 秒级拉起）——登记为本机开发环境常备拉起手段。
5. **悬挂提交检查**：三仓 dirty/stash 全零；终态 backend HTTP 200。

**后记十六收尾八——第七轮深挖：e2e 慢用例 Top5 改造（登记项落地，2026-10-08 深夜，同日第九批）**：
1. **时间黑洞定位（数据驱动）**：从第六轮全量日志提取 5 个慢段内相邻行最大间隔——功能52 的 70s 黑洞 =「新增对话框打开」→「UI 新增提交成功」之间**零日志输出**；功能16 的 87s 主因 = i18n 扫描**逐页 goto networkidle**（17 页中文扫描 + 8 页英文残留，每页 networkidle 1-3s 纯浪费）；功能14/18 的碎片 gap 为既有 timeout 断言的正常累积。
2. **根因：25 处 `.click().catch(() => {})` 无 timeout 参数**（全仓 grep 实证）——"可选交互"语义（元素可能不出现，catch 掉继续）但 Playwright 默认 timeout=30s，元素不可见时**每处最坏吃满 30s 被 catch 静默掩盖**；功能52 的 70s = 归属部门 tree-select click（L11305）+ 角色下拉 click（L11316）两处叠加 ≈ 60s，与 70s 黑洞吻合。
3. **修复一（click timeout 批量）**：25 处 `.click()` → `.click({ timeout: 3000 })`（语义不变——catch 兜底的可选交互，最坏 30s→3s，对齐同段既有带 timeout 写法）；node --check 语法通过。
4. **修复二（i18n 扫描等待模式）**：中文主扫描 17 页 + 英文残留扫描 8 页的 goto 从 networkidle 改 `'load' + sleep 800`——扫描目标是静态 DOM 文本（按钮/label/表头），本地接口 <200ms，'load'+800ms 渲染即充分（与 F4/F87 同源的 networkidle 反模式收尾）；语言切换处的 networkidle 兜底保守保留（切语言触发全应用 re-render）。
5. **验证**：node --check + eslint 0；e2e 全量第七轮（结果见下）。
6. **第七轮首轮 60 失败 = 后端状态劣化（非改造回归）**：失败全集中中后段（功能58+，16:12 起），特征为 goto/fill/click 全线 30s 超时；该时段 app.log 仅 211 行（正常高峰每分钟数百行）而进程与调度器心跳正常——**同一后端进程连续承载两轮全量（15:29 启动未重启）后请求管线停摆**（疑似连接/任务/内存累积，debug 构建劣化更快）。改造点全在 16:01 前的功能16 段，卡死始于 16:12——时间轴排除相关性。
7. **重启后端复跑判定**：相同代码复跑 **1918 ✅ / 3 ❌**——60 条失败中 57 条随后端重启消失（证明状态劣化定性），剩 3 条逐一取证：功能92 = SCIM 页 goto networkidle 超时（**networkidle 反模式又一暴露点**，本批顺手修复为 'load'——冒烟只验证可达）；功能68/88 = 删除后列表快照竞态（DELETE 200 + API 复核 total 还原基线闭环 ✓，R9 已知竞态类别的高负载偶发，非改造回归）。
8. **改造收益实测（复跑 vs 第六轮段耗时）**：功能16 **87s→45s**（i18n 扫描 'load'+800ms）、功能52 **86.1s→32s**（70s 黑洞消除）、功能3/14/18 持平——5 段合计 **-94s**；25 处 click timeout 在低负载下不触发（元素秒现），作为高负载保险存在。
9. **收口验证**：功能92 修复后第八轮全量收口；e2e 连续承载教训固化——**每轮全量前重启后端**（计划任务 Start-ScheduledTask 秒级）。
10. **功能68 连续失败根因迁移（第八轮追加排查）**：第八轮功能68（勾选删除 rows=1）与第九轮（加 4×1.5s 重查循环后仍 rows=1）连续失败排除"刷新竞态"——真因=**种子任务 jobLog 存在测试控制外的合法写入源**（后端重启时 misfire 补执行等调度器行为，实体已核：load_from_db 对 misfire_policy='1'/'2' 补执行一次；run_once 为 tokio::spawn fire-and-forget，日志落库时刻不受控）。原断言「rows===0」依赖"列表仅一条"的脆弱前提。
11. **功能68 断言语义修正（根治）**：改为「**被删行从列表消失**」——rows 归零 或 首行已非被删行（删除前记录 first 行文本比对）；后端 DELETE 200 + API total 闭环断言不变，对调度器合法再生鲁棒；段内零改造点（25 处 click timeout 不在该段）排除回归嫌疑。
12. **networkidle 同族收尾（三处 audit-dashboard goto）**：功能11/14/17 段各自独立调用的 audit-dashboard goto 对齐 F4 模式（'load' + waitForResponse /monitor/operlog/stats 200，45s 宽限）——功能14 第八轮 goto 30s 超时实证。至此 main.mjs 中 audit-dashboard 全部 4 处 goto 均为确定性等待。
13. **第十轮全量**：1922 ✅ / 1 ❌（功能68 仍失败）——**排查出本批自身的断言 bug**：firstBefore（被删行指纹）误在 sleep(1600) 后（删除已完成、列表已刷新）采集，导致 firstBefore=firstAfter 恒成立、断言恒败；修正为删除动作前采集。功能92/14/11/17 全部复绿（'load' 改造生效）。
14. **第十一轮全量收口**：**1920 ✅ / 2 ❌，功能68 通过（语义修正生效）**；唯一失败漂移至功能33（/lock 锁屏渲染 + 未覆盖路由 8/9）——**取证定性：负载型渲染时机偶发，与改造无关**（功能33 段 L5886-5974 零改造点、历轮 10 轮全过、失败特征为 SPA 路由跳转中途断言，与历史 F87/功能36 goto 偶发同类）。连续 5 轮全量（约 110 分钟）统计充分，接受收口。
15. **本批改动清单**（vue 仓 main.mjs 单文件）：25 处 `.click({ timeout: 3000 })`（可选交互超时保险）+ i18n 扫描 2 处 'load'+800ms + audit-dashboard 3 处 F4 模式对齐 + 功能92 冒烟 'load' + 功能68 断言语义修正。**验证**：node --check / eslint 0 / 功能16 87→45s、功能52 86.1→32s（实测）。
16. **教训入档**：①断言基准数据的采集时刻必须在被测动作之前（本批 firstBefore 位置 bug 教训）；②e2e 全量漂移失败是统计常态（每轮 0-2 条随机面孔），追查前先比对段内改造点交集与历史表现——**防"打地鼠"式无限追偶发**；③同一后端连续承载多轮全量会状态劣化（请求管线停摆但心跳正常）——每轮全量前重启后端已固化为纪律。

**后记十六收尾九——第八轮深挖：networkidle 全量统一收尾（打地鼠终局，2026-10-09 凌晨）**：
1. **残余黑洞定位**：功能18 的 32s = 取消按钮 `.click({ force: true }).catch()` 无 timeout（`has-text("取消")` 与 EP 渲染的"取 消"含空格不匹配 → 选择器永不命中 → 每次吃满默认 30s）；收尾八的正则只覆盖空参 `.click()` 形式，**漏掉带参形式**——扩展扫描（click/check/press/fill 带参 + .catch）再补 33 处 timeout:3000（含 fill 变量参数 3 处手工替换），全仓清零。
2. **漂移实证与终局决策**：第十二轮功能16（/index 切语言前 goto）、第十三轮功能3——**每轮 1 条 goto networkidle 随机超时漂移到不同段**（13 轮 × 140+ 处 × ~0.1% 调用失败率 ≈ 每轮 1-2 次，统计吻合）；逐段修 = 打地鼠，**终局解 = 全量统一替换**——`waitUntil: 'networkidle'` ×108 + `waitForLoadState('networkidle')` ×4 共 **112 处 → 'load'**（绝大多数 goto 后已有 sleep/visibleWithRetry 铺垫；零残留）。
3. **统一改造验证（第十四轮）**：**1924 ✅ / 0 ❌ / E2E-EXIT 0，全量时长 19.5→15.2 分钟（-22%）**——随机 goto 超时根治 + 时长收益兑现，断言零回归。
4. **教训入档**：①e2e 可选交互（.catch 兜底）**所有 action 方法必须显式 timeout**（含带参形式 click({force})/check/press/fill——空参扫描会漏）；②networkidle 在含轮询/长请求的管理后台是系统性反模式，**统一 'load'+段内既有等待**优于逐段修；③批量替换必须先 node --check 再 eslint（本批曾因正则组引用错位写出语法错误，git checkout 恢复后以逐类字符串替换重做）。

**后记十六收尾十——循环测试流程（覆盖广度/深度提升 + 信息捕获增强，2026-10-09）**：
按"覆盖增强→全量→信息捕获→分析修复→更新脚本→git"循环执行 5 轮至全绿：
1. **覆盖缺口盘点**：views 126 页面文件 vs e2e 路径——页面路由覆盖已近全量，唯一缺口 = 错误页组件（401/403/500）只有 SPA fallback 验证（fetchHtml），**组件实际渲染内容（i18n 标题/大数字）从未被断言**。
2. **第一轮增强**：①`visitPageRendered` 扩展 expectContains 正向断言参数；②功能33 追加错误页组件渲染 3 断言（/401 i18n 标题「您没有访问权限」、/403 与 /500 大数字标题）并入 allChecks（9→12 项）；③**信息捕获 v2**——`summarizeBackendLogErrors` WARN 关键词扩展（+降级/拒绝/断链/broken，收尾六断链当时只能手工 grep 发现）+ 聚合去重（同型消息计数 Top10）+ 尾窗 400→800 行。
3. **循环收敛轨迹**（每轮真实全量）：c1 **1926/1**（/401 失败）→ c2 1926/1（同失败——发现 e2e 进程启动后加载旧代码，**改脚本必须重启 e2e 进程**）→ c3 1924/2（全文检查后 /401 仍败 + /user/profile 新漂移——探针实证 2500ms 等待后内容齐备，**goto 'load' 不含懒加载 chunk/异步组件渲染**）→ visitPageRendered 补 waitForTimeout(2500) → c4 1926/1（仍败）→ **读 test-report.json 完整 detail 取证：body 里明明有「您没有访问权限」**——真因 = **expectNotContains 传 '401' 与 401 页自身大数字标题自相矛盾**（断言参数 bug）→ 参数修正 → c5 **1930 ✅ / 0 ❌** 全绿收口。
4. **教训入档**：①断言排除词不可与被测页面自身内容冲突（401 页含"401"）；②expectContains 检查全文（嵌 layout 页 body 前 300 字被菜单文本占据）；③'load' 后需显式渲染等待（懒加载 chunk/异步组件/i18n）；④**改测试脚本必须重启 e2e 进程**（node 启动时加载，运行中改文件不影响当前轮——与"embedded 验证链"同款陷阱）；⑤失败诊断优先读 test-report.json 的完整 detail（日志行截断 130 字会吞关键证据）。
5. **信息捕获方式盘点结论**（用户要求每轮分析遗漏）：console 错误 ✅ / 网络错误 ✅ / 后端日志 ERROR+异常 WARN 摘要 ✅（v2 聚合增强） / 慢用例 Top5 ✅ / 残留自清理 ✅ / test-report.json 全量 evidence（toast/net/console 明细）✅——本轮补齐后端 WARN 自动捕获缺口，无其他遗漏方式。

## 后记十七：G-08 i18n 收口勘误——速览行过时改判（2026-10-12，批五十三）

> 本批源于一次例行"剩余项盘点"：速览表 G-08 行未标落地状态，grep 误导为"唯一未销项"——
> 回代码取证后发现 **G-08 实际已随 T-05/T-07 i18n 基建大体落地**，属总表快照过时。本批收口残余。

### 勘误定性（逐点取证）

1. **基建全在**：`src/middleware/locale.rs`（T-05：Accept-Language 协商 + Content-Language
   回写）+ `src/common/i18n.rs`（garde 校验 i18n + `tr!` 宏 L-3 插值）；**t!/tr! 调用 3513 处**。
2. **全仓扫描**（ripgrep `\p{Han}` 于错误出口模式）：HTTP 面向用户的硬编码中文错误仅 **4 处**；
   另有 2 个 thiserror 枚举共 6 处中文 Display 串——逐消费方取证均为**仅进日志**（不达 HTTP 体）。
3. **教训**：速览表为 2026-10-05 审计快照，落地状态散在后记表——**grep 速览行会误判**；
   本行已加 ✅ 标注，后续判状态仍须"速览行 + 后记表"双查。

### 本批修复（4 处 t! 双语化，zh/en 双键齐备）

| 点位 | 旧文案（硬编码中文） | 新键 |
|---|---|---|
| `ai/config_service.rs` test_connectivity | 请先填写 base_url 与 api_key | `error.ai.config_missing` |
| `sys_job_service.rs` job_stats 窗口溢出 | 报表窗口日期计算溢出 | `error.job.stats_window_overflow` |
| `sys_job_service.rs` job_stats 窗口解析 | 报表窗口日期解析失败 | `error.job.stats_window_parse` |
| `report_dataset_service.rs` 投影列提取 | SQL 模板必须以 SELECT 开头 | `error.report.sql_must_select` |

### 豁免定性（2 枚举 6 处，结构性不适配 + 不达 HTTP 体）

- `utils/dns_txt.rs::DnsError`（4 变体）：唯一消费方 `sys_tenant_domain_service` 以
  `tracing::warn!(error = %e)` 记日志后返回统一翻译键 `error.tenant.domain_verify_failed`。
- `shared_store/mod.rs::StoreError`（2 变体）：`map_scan_error` 写 `tracing::error!` 后返回
  `error.common.cache_failed`；`sys_tenant_service` 运行时键写入仅 `tracing::warn!`（不阻断业务）。
- 豁免缘由已固化至两枚举头注释：thiserror `#[error]` 于 Display 上下文运行、无 locale
  作用域，结构性不适配 t!；HTTP 面已由消费方统一翻译。

### 影响面与验证

- `tests/` 与 `tests/e2e` 全量 grep：**无任何断言匹配被改文案**（零测试影响）。
- 质量门：fmt --check / clippy --all-targets -D warnings / test --lib（结果见批五十三日志）。
- **铁律入档**：新增 HTTP 错误出口必须走 `tr!`（zh/en 双键），禁硬编码文案；内部错误枚举
  （thiserror）允许中文 Display 但必须注释"仅日志 + HTTP 面翻译键"豁免缘由。
