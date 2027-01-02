# Stepby 管理系统

基于 **Rust (Axum) + Vue 3** 的后台管理系统，提供用户/角色/菜单/部门/字典/岗位/参数/通知/定时任务/代码生成/系统监控等完整功能。

## 功能特性

- **可访问性（a11y）**：全键盘导航、focus trap（模态焦点循环）、ARIA 语义（`role="dialog"`/`aria-modal`/`aria-label`）、skip-link、`:focus-visible` 焦点指示器、Esc 关闭弹层
- **国际化（i18n）**：中英文完整支持，基于 `vue-i18n`，Element Plus locale 联动切换，错误消息/ARIA 文案/alt 文本全量提取
- **性能优化**：大型列表 `shallowRef`（19 个组件）、API 缓存（30s TTL + 并发去重）、重组件懒加载（Monaco Editor / VueCropper `defineAsyncComponent`）
- **安全加固**：Argon2id 密码哈希、JWT + Redis 在线状态、分布式锁 UUID fencing token、WebSocket token 通过 `Sec-WebSocket-Protocol` 头传递、密码复杂度校验 + 弱口令黑名单；**国密/全链路加密**（`[security]`/`ENCRYPTION_ALGORITHM` 切换 `aes256gcm`|`sm4gcm`：SM4-GCM+PBKDF2-HMAC-SM3 的 `enc4` 信封与 `SBEN2` 备份，存量信封启动回填自动迁移；`require_https` 强制除 `/health` `/ready` 外仅放行可信反代 `X-Forwarded-Proto=https`；TLCP/SM2 由外部国密网关终止，应用不伪装握手）
- **可观测性**：tracing 结构化日志（JSON / 按日轮转）、request_id 注入 span、Prometheus `/metrics` 端点、oper_log 审计日志（10 字段脱敏）
- **实时日志监控**：无需登入服务器即可在线查看应用实时日志（文件列表 + 尾部跟踪），支持日志级别/关键字过滤与自动刷新，属顶级后台管理系统常见运维能力
- **导入导出统一封装**：Excel 导出支持字段选择与大数据量流式导出（O(1) 内存）；用户模块提供「下载模板 → 上传 xlsx → 逐行校验 → 错误行号回显」的完整批量导入链路，失败行不中断整批，初始化密码取系统配置
- **代码质量**：前端 ESLint 9 + Prettier + vitest（以 vitest run 输出为准）、后端 clippy `-D warnings` + cargo test（以 cargo test 输出为准，含 ts-rs 类型导出一致性校验）
- **第三方登录 / SSO**：GitHub / Gitee / 企业微信 / 通用 OIDC 提供商配置，登录入口 + OAuth 回调（一次性 state 防 CSRF/重放）+ 账号绑定/解绑，`sys_oauth_provider` + `sys_oauth_user` 建表
- **消息渠道与模板**：邮件/站内信渠道 + 模板变量渲染 + 发送记录与失败重试队列（`sys_msg_channel` / `sys_msg_template` / `sys_msg_send_log`）
- **报表中心与订阅推送**：报表定义（登录/用户/消息统计等类型）保存、快照预览，按 cron 定时计算并通过邮件/站内信订阅推送（复用 job 调度 + mailer），**个人中心消息偏好 + 免打扰**（`sys_user_pref`，投递链路强制生效）
- **在线 HTTP 调试器**：服务端转发代理，双屏障 SSRF 防护（静态 URL 校验 + DNS 重解析校验）、逐跳重定向安全跟随、请求头/方法/超时可控（`tool:httpDebug` 权限）
- **运行监控 / 可观测性面板**：慢请求（慢 SQL）缓冲 + 聚合统计、错误日志聚合（按模块/级别）、Redis 运行指标、Prometheus `/metrics`（token 鉴权）+ 告警规则，request_id 贯通 tracing span；**外部 APM/OTLP 导出**（运行期可选、默认 `off`，`[monitor.otlp]` 或 `OTEL_EXPORTER_OTLP_ENDPOINT` 启用，OTLP/HTTP JSON 同源导出 traces/metrics/logs，鉴权头仅由环境变量注入，失败只计数不阻塞业务）
- **文件存储抽象（F1）**：`StorageBackend` 抽象，`config.toml` / 环境变量（`UPLOAD_BACKEND`、`S3_*`）在本地磁盘与 S3 兼容对象存储间切换，前端零改动
- **PWA 移动端可用**：可安装到桌面/手机主屏（manifest + Workbox Service Worker 离线缓存）、响应式三档布局（1366/820/768）+ 移动端筛选收纳与卡片化列表——**相对小程序的差异化**：零商店审核、离线可用、桌面与移动同码一套部署，开源项目传播零门槛
- **IM 群机器人通知**：企业微信 / 钉钉群机器人渠道（`sys_msg_channel` 加密 config_json 承载 webhookUrl/加签密钥），消息模板渲染后推送到群——审批待办、告警通知直达团队 IM（无需注册小程序或企业主体应用）
- **工程化 / CI**：GitHub Actions 发布级流水线（b669 建 12 job，b690 扩为 13 job，b691 扩为 14 job = pinned gitlink `prepare` / embedded `frontend-dist` / backend fmt+clippy+docgate+test / frontend vite-tsc 活性棘轮+lint+vitest+build / 多库 migration+活库 smoke / tenant-guard / doc-gates / repo-history dangling+graphify / cold-start 真实写链路 / mq-integration 真实 RabbitMQ+NATS+Kafka TLS/SASL 容器联调 / redis-integration 真实 Redis TLS/mTLS 容器联调、启动失败细粒度诊断、1 主 1 从 2 哨兵 TLS 故障切换（b692）与 3 主 3 从 TLS Cluster 分片路由/真实 FAILOVER（b693，现 11 steps） / security 软失败 / `release-gate` 单点聚合；b694 根仓已推送到公共仓 `stepbylabs/stepby` 并在真实 GitHub Actions runner 上执行，逐条修复 Linux runner 专属单测、doc-gates 无 playwright 依赖、Redis Cluster 拓扑竞态、clean-clone `recovery_gap.py` 目录排除未命中、`MarkdownEditor` a11y 单测 jsdom teardown 竞态、gitleaks/RustSec 依赖漏洞与根仓安全流水线配置；另含 k6 / wrk 压测脚本与基线、Helm 图表 + `deploy/docker-compose.prod.yml`、数据权限加深（自定义部门 SQL 白名单化）+ keyset 游标深分页）
- **审批工作流引擎**：流程定义版本化与发布不可变、聚合判定单点收敛、加签/减签/委派自动重新收敛、图驱动单据（flow_graph_doc）、超时扫描与提醒通知（防打扰）
- **AI 助手**：LLM 接入双源配置（`sys.ai.*` 运行时键覆盖 `config.toml [ai]` 热生效）、AI 问数（受控 NL2SQL、默认 10 表白名单不含 `sys_config`/`sys_tenant`、跨租户隔离、敏感列/字段权限隐藏列屏蔽、软删过滤、角色 `data_scope` + `sys_data_rule` 行级数据权限自动叠加）、租户/用户日请求数与 token 估算配额（超限 429 + `Retry-After`，共享态不可用 fail-closed 503）、语义层与准确率增强（独立表 `ai_semantic_config` 管理业务术语/指标口径、few-shot 示例、提示词模板补充与字典映射，注入 schema 注释与字典标签；守卫失败后至多一次受控重写并合并两次 token 用量；空配置关闭增强且提示词逐字不变）、问数历史留痕与管理端用量统计（累计/今日请求、成功率、prompt/completion/total token、平均耗时）、`stepby_ai_requests_total`/`stepby_ai_tokens_total`/`stepby_ai_request_duration_seconds` 指标与 `stepby-ai` 告警规则、多轮会话追问（`conversationId` 复用最近 3 轮成功历史问题/SQL、可开关与显式新对话）、AI 常用问题收藏（落 `sys_user_pref.extra.aiFavorites`，仅本人）、查询结果表格/图表切换（柱状/折线/饼图自动推荐，ECharts 按需懒加载）、SSE 流式问数（`POST /ai/chat/stream` 推送阶段/增量/终态事件，可随时停止并回退非流式 `/ai/chat`，推理并发许可持有到流结束、客户端断开立即归还并中止上游）、多 provider 原生协议（`provider` 受控枚举 fail-closed：`openai`/`custom` OpenAI 兼容、`anthropic` Anthropic Messages API、`gemini` Google Gemini generateContent API；三协议均支持非流式、SSE 流式与非 SSE JSON 回退，连接测试与健康探活按 provider 分派鉴权头且密钥不进 URL；配置页切换 provider 时仅在未自定义时自动填入协议默认 Base URL/模型）
- **报表中心**：受控数据集（preview 权限合并模型）、可视化大屏（布局 JSON schema 校验）、报表订阅推送（cron 定时计算 + 邮件/站内信投递）
- **审计合规**：操作日志差异对比、审计变更留痕、审计日志归档（锚点编排 + 链完整性校验 + 归档下载）、七类日志保留期自动清理（cron 与手动触发同源）
- **细粒度权限**：数据权限规则（挂角色生效、查询期显式注入）、字段级权限矩阵、PAT（Personal Access Token）、OIDC Provider（RS256 / Refresh Token 轮换 / SCIM Group / JWKS）

## 技术栈

### 后端（stepby-axum）
- **Web 框架**：Axum 0.8（Tower 中间件生态）
- **ORM**：SeaORM 1.1（多数据库支持）
- **异步运行时**：Tokio（8MB 栈大小）
- **数据库**：PostgreSQL / MySQL / SQLite（任选其一）
- **缓存**：Redis（连接池 + 验证码 / Token / 限流）
- **认证**：JWT（rust_crypto）
- **密码哈希**：Argon2
- **API 文档**：utoipa（OpenAPI 3.0 + Swagger UI CDN）
- **模板引擎**：Tera（代码生成模块）
- **监控**：sysinfo（服务器/进程指标）、/metrics 端点（Prometheus 文本格式）
- **日志**：tracing + tracing-subscriber（结构化日志）

### 前端（stepby-vue）
- **框架**：Vue 3.5 + TypeScript 5.9
- **构建**：Vite 8.1
- **UI**：Element Plus 2.14
- **CSS**：Tailwind CSS 4（原子化 CSS）+ SCSS
- **状态管理**：Pinia 4
- **HTTP**：Axios
- **国际化**：vue-i18n 10（中英文切换 + Element Plus locale 联动）
- **图表**：ECharts 6
- **富文本**：Vue Quill
- **代码编辑器**：Monaco Editor（`defineAsyncComponent` 懒加载）

## 目录结构

```
stepby/
├── stepby-axum/          # Rust 后端
│   ├── src/
│   │   ├── common/        # 通用模块（错误、响应、分页、常量）
│   │   ├── config/        # 配置加载（config.toml）
│   │   ├── db/            # 数据库/Redis 连接池
│   │   ├── entity/        # SeaORM 实体（对应数据库表）
│   │   ├── repository/    # 数据访问层
│   │   ├── service/       # 业务逻辑层
│   │   ├── handler/       # HTTP 处理器（Controller）
│   │   ├── router/        # 路由定义
│   │   ├── middleware/    # 中间件（鉴权、权限、操作日志、限流等）
│   │   ├── jwt/           # JWT Claims 与校验
│   │   ├── scheduler/     # 定时任务调度
│   │   ├── utils/         # 工具（加密、验证码、IP 归属地、树形结构）
│   │   ├── docs.rs        # OpenAPI / Swagger UI
│   │   ├── initialize/         # 应用初始化编排
│   │   ├── state.rs       # 全局 AppState
│   │   └── main.rs        # 入口
│   ├── migration/         # 数据库迁移（sea-orm-migration）
│   ├── templates/gen/     # 代码生成 Tera 模板（外置，8 类产物独立维护）
│   ├── config/            # 配置文件模板
│   ├── Dockerfile         # 多阶段构建
│   ├── rust-toolchain.toml # 固定 Rust 工具链版本
│   └── docker-compose.yml # 容器编排（开发/生产见 .dev.yml / .prod.yml）
├── stepby-vue/              # Vue 3 前端
│   ├── src/
│   │   ├── api/           # 接口请求
│   │   ├── views/         # 页面
│   │   ├── components/    # 组件（CommandPalette/Tour/SkeletonTable 等）
│   │   ├── store/         # Pinia 状态
│   │   ├── router/        # 路由
│   │   ├── i18n/          # 国际化（zh-CN/ 与 en-US/ 按模块目录拆分，index.ts 聚合 + locale 联动）
│   │   ├── types/         # TypeScript 类型（AppRouteRecord/SettingsStorage/UserPrefs/WsMessageData）
│   │   └── utils/         # 工具（apiCache 缓存/request/validate 等）
│   └── vite.config.ts
├── docs/                  # 项目文档
├── scripts/               # 运维脚本（如 harden-production.ps1）
├── tests/                 # 端到端 / 集成测试
├── package.json           # 根级脚本（前后端编排）
├── SECURITY.md            # 安全政策
└── README.md
```

### 后端详细规格文档（`stepby-axum/docs/`）

`stepby-axum/docs/` 目录下按阶段拆分的规格与任务文档：

| 文档 | 说明 |
|------|------|
| [`spec.md`](stepby-axum/docs/spec.md) | 工程脚手架与基础框架规格（目录结构、依赖清单、通用能力设计） |
| [`testing-guide.md`](stepby-axum/docs/testing-guide.md) | 测试指南（单元测试 / 集成测试 / E2E 测试策略） |
| [`deployment.md`](stepby-axum/docs/deployment.md) | 部署指南（Docker 镜像构建、环境变量、生产配置） |
| [`auth-spec.md`](stepby-axum/docs/auth-spec.md) | 鉴权模块规格（JWT、登录、权限校验、TOTP 多因子） |
| [`db-spec.md`](stepby-axum/docs/db-spec.md) | 数据库表结构规格（sys_user / sys_role / sys_menu 等） |
| [`service-spec.md`](stepby-axum/docs/service-spec.md) | Service 业务层规格（用户/角色/菜单/部门等模块业务逻辑） |
| [`job-spec.md`](stepby-axum/docs/job-spec.md) | 定时任务模块规格（tokio-cron-scheduler 调度内核） |

> 此外每个模块还配有 `*-tasks.md`（任务分解）与 `*-checklist.md`（校验清单），便于跟踪实现进度。

## 快速开始

### 环境要求
- **Rust** ≥ 1.96（推荐 stable 最新版）
- **Node.js** ≥ 22.13（与 `stepby-vue/package.json` 的 `engines.node` 一致；CI 用 22/24）
- **pnpm** ≥ 11（仓库只有 `pnpm-lock.yaml`，CI 用 `pnpm install --frozen-lockfile`；**不要用 npm install**，会忽略锁文件装出与 CI 不同的依赖树）
- **PostgreSQL 14+ / MySQL 8.0+ / SQLite**（任选其一）
- **Redis** 6+

### 后端

1. 准备配置文件：
   ```bash
   cd stepby-axum
   cp config/config.toml.example config/config.toml
   ```
   编辑 `config/config.toml`，填入真实的数据库、Redis、JWT 密钥等信息。

2. （可选）使用 Docker 启动开发数据库：
   ```bash
   docker compose up -d            # 启动 PostgreSQL + MySQL
   # PostgreSQL: postgres://stepby:stepby123@127.0.0.1:5432/stepby
   # MySQL:      mysql://stepby:stepby123@127.0.0.1:3306/stepby
   ```

3. 执行数据库迁移：
   ```bash
   cargo run -p migration
   ```

4. 启动后端服务：
   ```bash
   cargo run
   # 默认监听 http://0.0.0.0:8080
   ```

5. 验证：
   - 健康检查：`GET http://localhost:8080/health`
   - 监控指标：`GET http://localhost:8080/metrics`
   - Swagger 文档：`http://localhost:8080/swagger-ui`

### 前端

1. 安装依赖（必须用 pnpm——仓库只有 `pnpm-lock.yaml`，用 npm 会忽略锁文件导致依赖树与 CI 分叉）：
   ```bash
   cd stepby-vue
   pnpm install --frozen-lockfile
   ```

2. 配置后端地址（按需修改 `.env.development`）：
   - `VITE_APP_BASE_API`：前端请求基址**前缀**（开发环境为 `/dev-api`，由 vite 代理转发到后端，**不要**填完整 URL）。
   - `VITE_PROXY_TARGET`：开发/预览代理转发的后端地址，默认 `http://localhost:8080`；后端在其他主机/端口时改此项。

3. 启动开发服务器：
   ```bash
   npm run dev
   # 默认 http://localhost:5173
   ```

4. 构建生产包：
   ```bash
   npm run build:prod
   ```

## 配置说明

后端配置文件位于 `stepby-axum/config/config.toml`（已 gitignore，不入库）。模板见 `config.toml.example`。

### 主要配置项

| 配置段 | 字段 | 说明 |
|--------|------|------|
| `[server]` | `host` / `port` | 监听地址与端口（默认 `0.0.0.0:8080`） |
| | `cors_origins` | CORS 允许的 Origin 白名单 |
| | `trusted_proxies` | 可信代理 IP 白名单（XFF 链校验） |
| | `docs_enabled` | 是否启用 Swagger 文档 |
| `[database]` | `url` | 数据库连接串（见下方多数据库支持） |
| | `max_connections` / `min_connections` | 连接池最大/最小连接数 |
| | `connect_timeout` / `idle_timeout` | 连接超时 / 空闲回收时间（秒） |
| `[redis]` | `url` | Redis 连接串 |
| `[jwt]` | `secret` | JWT 签名密钥（≥ 32 字符，生产环境用环境变量注入） |
| | `expire_hours` | Token 过期小时数（默认 24） |
| | `issuer` | JWT 签发方标识 |
| `[log]` | `level` | 日志级别（trace/debug/info/warn/error） |
| | `sql_logging` | 是否打印 SQL（生产建议 false） |
| `[upload]` | `backend` | 存储后端类型：`local`（本地文件系统，默认）或 `s3`（S3 兼容对象存储，如 MinIO / AWS S3 / 阿里云 OSS / 腾讯 COS） |
| | `avatar_dir` / `avatar_url_prefix` | 头像存储目录 / 访问 URL 前缀 |
| | `avatar_allowed_exts` / `avatar_max_size` | 头像允许扩展名 / 最大字节数 |
| | `common_dir` / `common_url_prefix` | 通用上传存储目录 / 访问 URL 前缀 |
| | `common_allowed_exts` / `common_max_size` | 通用上传允许扩展名 / 最大字节数 |
| `[upload.s3]` | `access_key` / `secret_key` | S3 AccessKey / SecretKey（生产建议用环境变量注入） |
| | `endpoint` / `region` | 对象存储端点 / 区域 |
| | `bucket` | 存储桶名称 |
| | `path_style` | 是否路径风格寻址（MinIO/自建必须 `true`；AWS S3 可 `false`） |
| | `public_endpoint` | 对外公开访问 URL 前缀（可为 CDN/网关，留空回退到 `endpoint`） |
| `[ip_location]` | `mmdb_path` | MaxMindDB 离线库路径（可选） |
| `[mail]` | `enabled` | 是否启用邮件（未启用时仅 sys_notice 入库） |
| | `host` / `port` | SMTP 服务器主机 / 端口 |
| | `username` / `password` | SMTP 登录用户名 / 密码（密码建议用 `MAIL_PASSWORD` 环境变量注入） |
| | `from_email` / `from_name` | 发件人邮箱 / 显示名称 |
| | `starttls` | 是否使用 STARTTLS（587 端口通常为 true，465 SSL 直连为 false） |

> **文件存储抽象（F1）**：后端将上传写入、读取、删除、列举统一抽象为 `StorageBackend` trait，
> `local` 后端把文件写到本地 `upload_root` 并挂载 `/uploads/*` 静态目录；`s3` 后端经自研 AWS SigV4
> 签名写入对象存储，并使用路径风格寻址，前端无感知（`save` 返回对象存储公开 URL）。切换 `backend`
> 无需改动业务代码与前端。

### 环境变量覆盖

生产环境推荐通过环境变量注入敏感配置（优先级高于配置文件）：

| 环境变量 | 说明 |
|----------|------|
| `DATABASE_URL` | 数据库连接串 |
| `REDIS_URL` | Redis 连接串 |
| `JWT_SECRET` | JWT 签名密钥（至少 32 字符） |
| `JWT_EXPIRE_HOURS` | JWT 过期小时数（默认 24） |
| `SERVER_HOST` / `SERVER_PORT` | 监听地址与端口 |
| `CORS_ORIGINS` | CORS 允许 Origin（逗号分隔，覆盖 `cors_origins`） |
| `MAIL_PASSWORD` | 邮件 SMTP 密码/授权码（覆盖 `[mail].password`） |
| `CONFIG_ENC_KEY` | 配置敏感字段加解密密钥（如启用加密配置） |
| `UPLOAD_BACKEND` | 存储后端类型：`local` / `s3`（覆盖 `[upload].backend`） |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` | S3 访问密钥 / 密钥（覆盖 `[upload.s3]`，避免敏感字段入库） |
| `S3_ENDPOINT` / `S3_REGION` | S3 端点 / 区域（覆盖 `[upload.s3]`） |
| `S3_BUCKET` / `S3_PUBLIC_ENDPOINT` | S3 存储桶 / 公开访问前缀（覆盖 `[upload.s3]`） |
| `RUST_LOG` | 日志过滤指令（默认 `info`） |

## 默认账号

| 用户名 | 密码 | 说明 |
|--------|------|------|
| `admin` | `admin123`（首次登录强制修改） | 超级管理员（拥有全部权限） |

> **安全警示**：生产环境严禁弱口令，请务必在首次部署时初始化并修改默认凭据，避免使用明文/常用弱口令。

> **演示模式**：若在迁移时置 `SEED_DEMO=1`，会额外写入一套演示账号（`demo_zhang` 等，ID 段 9000+，密码同初始化策略）。演示数据默认**不**写入（生产安全），详见 `docs/` 迁移文档。演示账号仅供试用，同样请勿在生产使用弱口令。

## 多数据库支持

后端支持三种数据库，通过 `DATABASE_URL` 连接串自动识别后端：

| 数据库 | 连接串格式 | 说明 |
|--------|-----------|------|
| **MySQL** | `mysql://user:pass@host:3306/dbname` | 推荐生产使用 |
| **PostgreSQL** | `postgres://user:pass@host:5432/dbname` | 推荐生产使用 |
| **SQLite** | `sqlite://./data/stepby.db?mode=rwc` | 适合开发/演示 |

切换数据库时，需修改 `DATABASE_URL` 并重新执行 `cargo run -p migration` 完成建表。

## 部署说明（Docker）

后端提供多阶段构建的 `Dockerfile`：

```bash
cd stepby-axum

# 构建镜像
docker build -t stepby-backend .

# 运行容器（通过环境变量注入敏感配置）
docker run -d \
  --name stepby-backend \
  -p 8080:8080 \
  -e DATABASE_URL=postgres://stepby:stepby123@db:5432/stepby \
  -e REDIS_URL=redis://redis:6379/0 \
  -e JWT_SECRET=your_strong_secret_key_at_least_32_chars \
  -v $(pwd)/uploads:/app/uploads \
  stepby-backend
```

镜像特性：
- 多阶段构建，运行镜像基于 `debian:bookworm-slim`，体积小
- 使用 rustls，无需 OpenSSL 运行时依赖
- 时区默认 `Asia/Shanghai`
- 同时包含 `stepby-axum`（主服务）与 `migration`（迁移工具）两个二进制

> 生产环境建议配合 Nginx 反向代理，并将 `trusted_proxies` 配置为 Nginx 的 IP。

## 监控、告警与持续压测

- **Prometheus 指标**：`GET /metrics` 暴露进程运行时长/内存/数据库连通性等指标。生产可配合 `deploy/prometheus/rules.yml` 告警规则（实例宕机、数据库断开、内存过高、疑似重启循环）。
- **Kubernetes/Helm 部署**：完整后端 Helm 图表位于 `deploy/helm/stepby/`（Deployment/Service/ConfigMap/PVC/HPA/Ingress），可 `helm install stepby deploy/helm/stepby`（生产务必用 Secret 注入 `DATABASE_URL`/`REDIS_URL`/`JWT_SECRET`）。
- **压测基线**：`scripts/bench/wrk-smoke.sh`（wrk 快速冒烟，只读接口）与 `scripts/bench/k6-smoke.js`（k6 分阶段负载，含阈值断言，`k6 run scripts/bench/k6-smoke.js`）。
  两者都不在主机上找二进制——容器里跑，直接打 compose 网络内的后端（绕开 nginx 反代，量的是应用）：

  ```bash
  # wrk（alpine 3.20 的 community 仓库有 wrk，脚本本身要 bash + curl）
  docker run --rm --network deploy_stepby_prod_net -v "$PWD:/w" -w /w alpine:3.20 \
    sh -c 'apk add --no-cache bash curl wrk >/dev/null && BASE_URL=http://backend:8080 bash scripts/bench/wrk-smoke.sh'
  # k6
  docker run --rm --network deploy_stepby_prod_net -v "$PWD:/w" -w /w \
    -e BASE_URL=http://backend:8080 grafana/k6 run --quiet scripts/bench/k6-smoke.js
  ```

  **实测数值（2026-10-19，backend 镜像 e08c9260690a + PostgreSQL 17 + Redis 7，Docker/WSL2 单机）**：

  | 目标 | 工具与压力 | 结果 |
  |---|---|---|
  | `/health` | wrk 4 线程 / 50 连接 / 10s | **31 190 req/s**，311 958 请求，非 2xx=0，socket errors=0；avg 19.02ms、p50 1.42ms、p90 2.61ms、**p99 758ms**、max 1.17s |
  | `/captchaImage` | 同上 | 29 162 req/s；**294 342/294 542 是 429**（限流按设计生效）；avg 4.34ms、p99 103ms |
  | `/health` + `/captchaImage` | k6 ramping-vus，max 20 VU（10s 升 / 20s 平台 / 5s 降） | 2 631 请求、10 002 checks **全通过**；health p95 2.02ms、p99 2.36ms、失败率 0.00%；captcha p95 8.05ms、p99 9.41ms、429 计数 631（17.9/s） |

  两条结论必须一起读，不能只挑好看的：**同一台机器上 20 VU 的 p99 是 2.4ms，50 连接打满 3.1 万 RPS 时 p99 变 758ms** —— `/health` 有 5s TTL 结果缓存
  （`probe_cache_ttl_secs`，见 §可观测性），低并发基本免费，饱和时尾部来自 CPU 争抢而非依赖探测放大。因此判红口径分开定：
  wrk 只判"非 2xx 与 socket errors 必须为 0"（长尾不判红，`/health` 那条 hard 判的是错误数），尾部延迟交给 k6 的
  `p(95)<150 / p(99)<400`（health）与 `p(95)<400 / p(99)<1200`（captcha）阈值；`/captchaImage` 在 wrk 下是 soft 目标，
  因为 429 是正确行为而不是故障。带鉴权的 `/getInfo` 需 `TOKEN=<有效 JWT>` 才启用（hard 判 2xx + `code=200`）。
- **CI / 依赖安全**：`.github/workflows/ci.yml`（b669 建 12 job，b690 扩为 13 job，b691 扩为 14 job = `prepare` 解析根仓 gitlink 精确 SHA → `frontend-dist` embedded 产物 → backend fmt+clippy+docgate+test / frontend typecheck 活性棘轮+lint+prettier 棘轮+vitest+build / 多库 migration+文件 SQLite 活库 smoke / 租户隔离门禁 / 文档与测试面守卫 / 悬挂+graphify / 冷启动真实写链路 / `mq-integration` 用 `scripts/mq_it_ci.sh` 拉起 RabbitMQ 3-alpine、NATS 2-alpine JetStream、Kafka 3.9 多监听器（TLS/SASL）真实 broker 容器并联调三驱动 / `redis-integration` 用 `scripts/redis_it_ci.sh` 拉起 Redis 7 TLS、mTLS、错误主机名三容器并验证启动失败细粒度诊断与 fail-fast；b692 追加 `scripts/redis_sentinel_it_ci.sh` 拉起 1 主 1 从 2 哨兵 TLS 拓扑验证真实 FAILOVER 透明刷新与未知 master fail-fast；b693 追加 `scripts/redis_cluster_it_ci.sh` 拉起 3 主 3 从 TLS Cluster 拓扑验证分片路由/跨槽 MGET 与只读管道/Lua 脚本/SCAN 扇出/Pub/Sub/INFO/真实 CLUSTER FAILOVER 透明恢复（现 11 steps）/ 软失败 security / `release-gate` 单点聚合）与 `security.yml`（cargo-audit / pnpm audit / gitleaks /
  cargo-deny）已在仓库内。**当前生效状态（b694 机械核实）**：根仓已推送到公共仓 [`stepbylabs/stepby`](https://github.com/stepbylabs/stepby)
  （remote `github`），`ci.yml` 与 `security.yml` 已在真实 GitHub-hosted `ubuntu-latest` runner 上连续执行多轮
  （run `53031454048` → `53034338032` → `53042285091` → `53043891254` → `53047432058` → 收敛轮 `53049874314`（doc-gates view selftest 失败）→ `53053225923`（Doc & test-surface gates success）→ 终轮 `53053409693`），暴露并修复了跨仓 checkout 顺序、
  frontend 构建前置、Linux runner 专属 lib 单测、clippy、doc-gates 无 playwright 依赖、Redis Cluster 拓扑就绪竞态、
  clean-clone `recovery_gap.py` 目录排除未命中与 8 条 gitignored 产物定性、fresh-clone `view_reachability_selftest.py` 缺夹具 SQLite 库与负控漏传 `--db`、`e2e_skip_anchor_audit.py` 锚点评分漂移、`main-feature-diff.mjs --selftest` 依赖 gitignored 本机日志（改入库裁剪真实日志夹具）、前端 `MarkdownEditor` a11y 单测 jsdom teardown 竞态、
  根仓 gitleaks 占位误报（含报告截断 JWT 占位值）与报告脱敏/cargo-deny 解析器版本/pnpm audit 阈值、两仓 gitleaks 测试夹具误报、RustSec 依赖漏洞、axum 独立仓 CI 缺父仓 `docs`/`scripts` 契约文件（checkout 根仓并软链父目录）等问题
  （详见 `docs/optimization/admin-console-audit-2026-12-18-b694.md` §4）。
  两个子仓（`stepbylabs/stepby-axum`、`stepbylabs/stepby-vue`）保留各自远端；根仓 `prepare` 按根仓 HEAD gitlink
  固定两个子仓 SHA，子仓对应提交必须先推送到远端再推根仓。`security` job 为软失败
  （不纳入 `release-gate` 阻断）：`gitleaks` 与 Rust `cargo-audit`/`cargo-deny` 已按测试夹具 allowlist 与依赖升级处理，
  根仓 `ci.yml` security(node) 以 `pnpm audit --prod --audit-level=high` 为门限；**b695 依赖告警治理后**官方源 `pnpm audit` 全量 27 条（5 low/17 moderate/4 high/1 critical）→ **1 条 low**、生产 8 条 low/moderate → **同 1 条 low**（仅余 `quill =2.0.3` 无上游补丁，渲染侧 `sanitizeHtml` 缓解并登记），high/critical/moderate 全清零；`pnpm-workspace.yaml` 36 条 override 全部带 major 上界并由扩展后的 `deps:check` 守卫（`js-beautify` 保持 `2.0.3` 仅收敛其 `glob@13`/`minimatch` 传递链，避免 `2.1.0` 使构建块 +3.3KB 触发 CI 性能预算 1952.1>1950KB；最终 1948.9/1950KB 通过），详见 `docs/optimization/admin-console-audit-2026-12-18-b695.md` §4。**b696 E2a 真实外部服务联调**：以真实 Ethereal SMTP/IMAP、httpbin WebHook、Duende 官方 demo OIDC 与真实 Alertmanager 0.35.1 完成 25/25 探针（隔离库/端口 18100/19093，主库未动），并修复真实复现的 Alertmanager 超时断连导致去重键泄漏/告警邮件丢失缺陷（`spawn_tracked_capture` 取消安全 + 既有 `IdempotencySlot` RAII + status='2' 计 queued；形状锁同步识别 capture 变体），详见 `docs/optimization/admin-console-audit-2026-12-18-b696.md`；E2b 微信/企微/飞书/钉钉企业凭据与试点用户仍需业务方提供（官方测试企业/测试号无匿名公开账号），未冒充完成。跨仓扫描器（`scripts/tenant-audit.mjs`、
  `scripts/*_scan.py`、`scripts/md_table_guard.py`）的**当下载体**仍是发布预检
  `deploy/scripts/preflight-check.sh`（§7）+ 每批次收尾的本地门禁清单（见 `TESTING.md` "扫描器"表），
  二者跑绿并在台账留凭证；远端 CI 是额外独立证据，不得以"CI 会管"代替本地门禁。
  本地复现 M4 真实 broker 联调：`bash scripts/mq_it_ci.sh run`（`run|up|test|down`，自带三容器拉起/健康轮询/测试/退出清理；需本机 Docker、openssl、curl 与 `mq-kafka` 的 C 构建依赖；默认端口/镜像/工作目录可用 `MQ_IT_*` 覆盖，详见 `stepby-axum/docs/testing-guide.md` b690 附录）。
  本地复现 E3 Redis TLS/mTLS 与启动诊断联调：`bash scripts/redis_it_ci.sh run`（`run|up|test|down`，三台 `redis:7-alpine` 容器：普通 TLS / 强制 mTLS / 错主机名证书，正向 3 + 负向 6 场景；需本机 Docker、openssl、cargo；默认端口/镜像/工作目录可用 `REDIS_IT_*` 覆盖，详见 `stepby-axum/docs/testing-guide.md` b691 附录）。
  本地复现 E3 Redis Sentinel 多主机故障切换联调：`bash scripts/redis_sentinel_it_ci.sh run`（`run|up|test|down`，真实 `redis:7-alpine` 1 主 1 从 2 哨兵 TLS 拓扑：正向真实 FAILOVER 后既有连接 READONLY 透明刷新、负向未知 master_name fail-closed + 诊断码 + fail-fast；需本机 Docker、openssl、cargo；`REDIS_SENTINEL_IT_*` 可覆盖端口/镜像/工作目录，详见 `stepby-axum/docs/testing-guide.md` b692 附录）。
本地复现 E3 Redis Cluster 分片拓扑联调：`bash scripts/redis_cluster_it_ci.sh run`（`run|up|test|down`，真实 `redis:7-alpine` 3 主 3 从 TLS 拓扑：正向分片路由/跨槽 MGET 与只读管道/Lua 脚本 EVALSHA/SCAN 扇出/Pub/Sub/INFO 归一/真实 CLUSTER FAILOVER 后既有连接透明恢复、负向错口令与不可达种子 fail-closed + 稳定诊断码 + fail-fast；需本机 Docker、openssl、cargo；`REDIS_CLUSTER_IT_*` 可覆盖端口/镜像/工作目录，详见 `stepby-axum/docs/testing-guide.md` b693 附录）。

## 版本

当前版本 **v0.3.0**（2026-10-20）。变更历史见 [CHANGELOG.md](CHANGELOG.md)
（后端与前端仓库各自维护同源副本）。

### 发布产物

预编译包挂在两个子仓的 GitHub Release 上（后端三平台 tar.gz + 前端 dist tar.gz + `checksums.txt`）。
构建口径与资产命名见 [docs/RELEASE-PACKAGING.md](docs/RELEASE-PACKAGING.md)；
当 GitHub Actions 额度不可用时，用 [`scripts/package-release.ps1`](scripts/package-release.ps1)
在本机产出同一资产集（含 Linux x86_64 / aarch64 的 Docker 交叉构建），再用 `gh release upload` 挂载。

发布前必须跑 `deploy/scripts/preflight-check.sh --strict` 并按 [deploy/README.md](deploy/README.md) §7 核对清单。

## License

MIT
