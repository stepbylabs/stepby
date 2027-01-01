# Stepby 部署与运维

本目录提供 Stepby 的全栈生产部署物：

| 路径                              | 说明                                             |
|-----------------------------------|--------------------------------------------------|
| `docker-compose.db.yml`           | **数据库基础设施单一来源**：PostgreSQL 17 + Redis 7（被两个生产编排 `include` 复用，避免版本/配置漂移） |
| `docker-compose.prod.yml`         | Compose 全栈编排：后端 + 前端(nginx) + PostgreSQL + Redis + 一次性迁移 |
| `helm/stepby/`                     | Helm 图表：后端 + 前端（数据库/缓存用托管或另配 subchart）|
| `prometheus/rules.yml`            | Prometheus 告警规则                              |
| `README.md`（本文件）             | 部署与运维说明                                   |

仓库根目录另有 `scripts/backup-db.sh`、`scripts/rollback.sh` 等运维脚本。

> **不想自己构建？** 每个版本在两个子仓的 GitHub Release 上提供预编译产物（后端三平台单文件包 +
> 前端 `dist/` 包 + sha256 校验和）。零配置形态解压即可运行，资产命名与本地打包口径见
> [`docs/RELEASE-PACKAGING.md`](../docs/RELEASE-PACKAGING.md)。本目录的 Compose / Helm 两条路径
> 面向**从源码构建镜像**的部署形态，与预编译产物互补，不是替代关系。

> **数据库收敛说明**：`postgres` / `redis` 服务只定义一次于 `docker-compose.db.yml`，
> 全栈编排（本目录 `docker-compose.prod.yml`）与后端独立编排（`stepby-axum/docker-compose.prod.yml`）
> 均通过 `include` 引用，保证两套编排使用的镜像版本（PG 17 / Redis 7）与配置始终一致，
> 避免出现数据库版本漂移导致的隐性问题。CI 的 `compose-config` job 会对全部编排执行
> `docker compose config --quiet` 校验。

---

## 1. 全栈架构（Compose）

```
Browser
   │  http (WEB_PORT, 默认 8088 → nginx 80)
   ▼
frontend (nginx)      # 托管 SPA + 反向代理
   ├─ 静态资源 ─────────────────────────────────────────┐
   ├─ /prod-api ──▶ backend (axum :8080) ──▶ postgres    │
   ├─ /ws (websocket) ──▶ backend ──▶ redis              │
   └─ /uploads ──▶ backend（local 存储后端时）            │
migrate（一次性，跑完即退）在同一镜像内执行数据库迁移       │
(依赖 postgres healthy，backend 依赖其 service_completed_successfully)
```

- 后端通过环境变量启动（`config.toml` 缺省时服务器走"仅环境变量模式"）。
- 前端构建产物 `VITE_APP_BASE_API=/prod-api`，所有 API 走同源 `/prod-api`，无需 CORS。

---

## 2. 构建镜像

### 后端

```bash
cd stepby-axum
docker build -t stepby-backend:prod .
```

### 前端

```bash
cd stepby-vue
docker build -t stepby-vue:prod .
```

> Compose 的 `up --build` 会依据 `deploy/docker-compose.prod.yml` 的 `build` 上下文
> （`../stepby-axum` / `../stepby-vue`）自动构建，无需手动打 tag。

---

## 3. 使用 docker-compose.prod 部署

### 3.1 环境变量

Compose 从同目录 `.env`（或外部 shell 环境）读取变量，敏感项**只在环境变量/`.env` 中提供，绝不入库**。
必填项（缺省会 fail-fast 启动失败）：

```bash
# 在 deploy/ 目录创建 .env
cd deploy
cat > .env <<'EOF'
## 必填：数据库/缓存/JWT
DATABASE_URL=postgres://stepby:强密码@postgres:5432/stepby      # 注意 host 用服务名 postgres
REDIS_URL=redis://:强Redis口令@redis:6379/0                   # requirepass 已开启，URL 必须带密码
JWT_SECRET=<至少32字符的强随机密钥>
POSTGRES_PASSWORD=<PostgreSQL 密码>
REDIS_PASSWORD=<Redis 访问口令>                                # 与 REDIS_URL 中口令一致；缺省即启动失败

## 可选
POSTGRES_USER=stepby
POSTGRES_DB=stepby
JWT_EXPIRE_HOURS=6
WEB_PORT=8088                     # 对外 HTTP 端口（nginx 内部 80）
# 多租户 / SSO 相关（详见 3.4 与 7.1）
# ⚠ Compose 形态必须在此设置：容器 .dockerignore 排除了 config.toml，容器内只有环境变量可用。
TRUSTED_PROXIES=                  # 反代/网关 IP 段（逗号分隔）；留空 ⇒ 域名链路静默回落平台租户
SSO_ISSUER=                       # SSO_ENABLED=true 时必填（https 绝对地址），否则后端拒绝启动
CONFIG_ENC_KEY_PREVIOUS=          # 密钥轮换过渡期旧密钥（可选）
ENCRYPTION_ALGORITHM=aes256gcm    # b647：aes256gcm（默认）| sm4gcm（SM4-GCM+PBKDF2-HMAC-SM3，需强 CONFIG_ENC_KEY）
REQUIRE_HTTPS=false               # b647：true 时除 /health /ready 外仅放行可信反代 X-Forwarded-Proto=https（TRUSTED_PROXIES 必填）
BACKUP_ENCRYPTION=off             # b647：备份加密 off|aes256gcm|sm4gcm，支持容器纯 env 开启
BACKUP_ENCRYPTION_KEY=            # 开启备份加密时必填（≥32 强随机；与密钥一起异地保管）
BACKUP_ENCRYPTION_KEY_PREVIOUS=   # 备份密钥轮换过渡期旧密钥（可选）
SSO_ACCESS_TOKEN_TTL_SECS=        # SSO 访问令牌有效期（秒，可选）
# CLI 中也可直接用 export，但 .env 更便于版本外管理
EOF
```

> ⚠️ **必须提供 `.env`**：`postgres` / `redis` 的口令使用 `${VAR:?}` 语法，变量缺失时
> `docker compose config` / `up` 会**直接报错**（fail-fast），不会静默回落到弱默认口令。
> `REDIS_PASSWORD` 必须与 `REDIS_URL` 中的口令一致——compose 的 redis 服务已强制
> `requirepass`，后端用「无密码」的 `REDIS_URL` 连接会得到 `NOAUTH` 而无法工作。
> 口令中**不要包含空格**（redis 的 `--requirepass` 以字符串形式传入）。
>
> 本地开发库编排（`stepby-axum/docker-compose.yml`）同口径：`POSTGRES_PASSWORD` /
> `MYSQL_ROOT_PASSWORD` / `MYSQL_PASSWORD` / `REDIS_PASSWORD` 均为必填，变量清单见
> `stepby-axum/.env.example`。

`docker compose` 会自动读取同目录 `.env` 完成插值；也可显式指定：

```bash
docker compose -f docker-compose.prod.yml --env-file .env up -d
```

### 3.2 启动

```bash
cd deploy
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps
```

### 3.3 迁移

首次部署时 `migrate` 一次性服务会自动执行（`/app/migration`，使用 `DATABASE_URL`），
`backend` 只有在其 `service_completed_successfully` 后才启动。以后要单独重跑/查看：

```bash
docker compose -f docker-compose.prod.yml run --rm migrate
```

> **升级公告（批次七十三，2026-10-17）**：新迁移 `m20261017_000001_common_role_grant_erosion` 把平台普通角色
> `common`（`role_id=2`）历史上被误发的**写权限按钮**授权一次性收回（窄撤销：只删违反策略的行，
> 管理员手工勾选的页面/只读按钮授权一律保留）。被回收的 6 项：`monitor:pat:revoke`、
> `system:webhook:test-send`、`system:webhook:event:edit`、`system:scimgroup:edit|remove`、
> `system:audit-change:export`；保留的例外（作用域限本人或受能力位默认 off 封顶）：
> `tool:reportBoard:save` 与 `flow:definition:add|edit|publish|remove` / `report:dataset:edit`。
> 判据单一事实源 = `governance::common_role_grant_where` / `COMMON_ROLE_WRITE_EXCEPTIONS`。
> ⚠️ 采用「存量库启动不跑 `Migrator::up`」形态的部署（裸二进制/本地库）**不会**自动生效，
> 需管理员在「系统管理 → 角色管理 → 普通角色 → 菜单权限」里取消勾选，或手工执行该迁移。

### 3.4 SSO（OIDC Provider）启用条件（v4 加固后）

SSO 默认关闭（`[sso] enabled=false`）。启用前必须满足以下**硬约束**：

```bash
## .env 追加（启用 SSO 时）
SSO_ENABLED=true
SSO_ISSUER=https://sso.example.com   # 必须 https 绝对地址（本机回环豁免），禁止按 Host 推导
CONFIG_ENC_KEY=<至少32字符的强随机主密钥>   # 敏感凭据信封加密主密钥（id_token_secret / TOTP secret / sys.ai.api_key / sys.upload.s3.secret_key 等，v3-P1'-4 + G-14）
CONFIG_ENC_KEY_PREVIOUS=<轮换期旧密钥，可选>   # G-14 密钥轮换过渡期旧密钥：仅用于解密 enc3:k0 存量信封（启动回填会自动把 v1/v2/k0 统一迁移为 enc3:k1；迁移完成后清空此变量重启即可）
SSO_ACCESS_TOKEN_TTL_SECS=3600       # 可选：SSO 访问令牌（不透明）有效期
```

- **同源部署**：SSO authorize 依赖 `Admin-Token` Cookie（SameSite=Lax），本系统与前端
  必须同源部署（Compose 的同源 Nginx 代理即满足）；跨源子域部署需要 SameSite=None 专用改造，当前不支持。
- **Redis ≥ 6.2**：授权码一次性消费依赖 `GETDEL`；不透明令牌绑定（`sso:at:*`）、
  会话索引与黑名单亦存于 Redis，SSO 启用时 Redis 不可用即授权链路不可用。
- **启动自检**：`CONFIG_ENC_KEY` 已配置时，启动会自动把存量明文 `id_token_secret`
  加密回填；存在与平台 JWT 命名空间（`jwt.audience`/`jwt.issuer`）撞名的 client_id 时告警。
- **旧密钥的两个注入通道现在都真的生效**（b85 收口，台账 b85 §4）：`CONFIG_ENC_KEY_PREVIOUS`（环境变量）
  与 `[security].config_enc_key_previous`（配置文件）走**同一个** `crypto::set_runtime_previous_key`
  读取口。改造前只有环境变量那一侧接到：配置文件里的键能被 serde 解析进 `Settings`，但全仓无人读它
  ⇒ 按配置文件配旧密钥的使用者会得到"轮换窗口内 `k0` 信封一律解密失败"，而部署者以为配上了。
  这条"配了不生效"的形状由文本锁 `previous_key_has_exactly_one_read_port` 钉死（新增第二个读取口即红），
  生效性由 `runtime_injected_previous_key_is_consumed_by_the_implicit_path` 双向钉（注入前后各判一次解密结果）。
- **零依赖单文件部署（`[cache].mode = local`）下的共享态回收**：`[cache].gc_interval_secs`（默认 600，
  夹取区间 30..=86400，`0` = 关闭）是**唯一**消费点，由 `main.rs` 仅在该档下建一个
  `tokio::time::interval` 环（`MissedTickBehavior::Delay` + `run_tracked("sharedStoreGc", …)`
  超时/留痕/`bg:sharedStoreGc` 指标，首轮立即执行）。
  b85 之前这个配置键被解析却**没有任何消费者**（承诺写在注释里、循环从未存在）⇒
  local 档的过期行永不删除，只能在读到时被判过期。真实证据：启动后首轮实测
  `kv_deleted=96 lock_deleted=3`（见台账 b85 §5）。redis 档不建此环（键由 Redis TTL 自过期，
  那两张表在 redis 档根本不被写），刻意不给它配第二个"看起来对称"的开关。
- **RP-initiated logout**：`GET|POST /sso/logout`（`id_token_hint` + `post_logout_redirect_uri`），
  hint 验签通过才产生登出副作用与回跳；同源无 hint 的 Cookie 登出受 Sec-Fetch-Site 校验（防登出 CSRF）。

### 3.5 升级 / 停止

```bash
docker compose -f docker-compose.prod.yml up -d --build backend frontend   # 滚动升级
docker compose -f docker-compose.prod.yml down                             # 停止（保留数据卷）
docker compose -f docker-compose.prod.yml down -v                          # 连同数据卷一起删除
```

> 前端 Nginx 默认以 `stepby_prod_net` 内网访问 `backend:8080`；若修改后端上游，请同步
> `stepby-vue/nginx.conf`（默认 `upstream stepby_backend { server backend:8080; }`）。

#### 升级到批次十九+（链感知保留）的存量库注意事项（2026-10-08）

`sys_oper_log` 启用了 HMAC 防篡改链（管理页「链完整性校验」）。**历史背景**：批次十九之前，
保留期清理（`cleanup_expired_logs`，默认 90 天）与手动「按时间范围清理」对日志做物理删除，
会把 verify-chain 打成恒 `valid=false`（该缺陷在批次十九已修复：删除前自动登记清理锚点，
`gap_count > 0` 表示清理缺口且校验通过）。

- **升级前 verify-chain 已经 `valid=false` 的库**：断裂发生在旧版本，锚点无法追溯补录，
  `valid=false` 将持续。处置二选一：① 接受历史包袱（新写入与未来清理均受锚点保护）；
  ② 重置链基线——`DELETE FROM sys_oper_log; DELETE FROM sys_log_archive_anchor;`
  （先停后端执行；基线清空后链从创世重新累积）。
- **升级前 verify-chain 为 `valid=true` 的库**：无需任何操作，首次清理自动产生锚点。
- 归档档位（`[sys_log].retention_mode = "archive"`）的 JSONL 落在出厂存储档
  `uploads/0/audit-archive/`（S3 档为对应对象前缀），平台管理员经
  `GET /monitor/operlog/archive/{anchorId}` 下载。

#### 升级到 b223+：租户报表数据集必须带 `tenant_id = :__scope_tid`（2026-11-20）

**改的是什么**：`report_dataset` 归属某个租户（`tenant_id != 0`）时，它的 SQL 模板现在必须对
**每一张带 `tenant_id` 列的表**加 `tenant_id = :__scope_tid` 过滤（放在 `WHERE`，或该表 `JOIN` 的
`ON` 里）。`__scope_tid` 由后端按数据集归属租户注入，**前端不填、也不显示**（客户端传同名参数会被
覆盖）。判定用的"这张表有没有 `tenant_id`、是表还是视图"取自数据库元数据，不是配置项。

- **为什么要改**：此前模板可由租户作者任意写，`SELECT user_name, password FROM sys_user` 会把
  **所有租户**的行返回给该租户——跨租读。平台数据集（`tenant_id = 0`）不受此限制
  （跨租统计是既有能力，b183/b186/b206 的裁决不变）。
- **升级动作**：升级后，缺谓词的租户数据集在**保存**与**试跑**两处都会返回 400，错误信息点名
  "哪张表缺过滤、谓词该写在哪、有别名要用别名限定"。按提示补谓词即可；不需要改库、不需要迁移。
  带别名时写 `u.tenant_id = :__scope_tid`；`LEFT JOIN` 请把右表的谓词写进该表 `ON`，否则语义
  会从"左连接"退化成"内连接"。
- **同时收紧的两处（同类缺陷）**：模板不允许 `OR`（布尔优先级会让租户谓词只覆盖一个分支，
  且校验器不支持分组括号）；模板不允许自带 `LIMIT`/`OFFSET`（试跑会统一追加
  `LIMIT 100` 硬顶，自带会拼成两条子句 ⇒ 此前"保存成功、试跑 500"）。
- **放开的**：`COUNT(*)` / `SUM(x)` / `COALESCE(a, b)` 等**函数调用**括号现在允许
  （此前一律拒绝，"报表"做不了聚合）；子查询 `IN (SELECT …)` 与分组括号 `(a OR b)` 仍拒绝。
- 台账与判据清单：`docs/optimization/quality-batch-223-2026-11-20.md`；
  集成用例 `integration_tests::report_dataset_scope`。

#### 升级到 b224+：大屏与数据集之间开始校验引用（2026-11-20）

**改的是什么**：`report_dashboard.layout_json.charts[].datasetId` 现在在**保存**时被校验——
图表必须绑定一个**本租户可见、未停用、存在**的数据集，且数据集 `params_schema` 里
`required: true` 的参数必须填齐；否则 400/403 并点名 `chartId`（与缺哪个参数）。
同时 `DELETE /report/dataset/{ids}` 在数据集**仍被大屏引用**时返回 400 并点名看板。

- **为什么要改**：此前保存不校验 ⇒ 可以存出"指向不存在 / 他租 / 已停用数据集"的画布，运行态每张图
  永久报错，作者保存时看不到任何提示；删除也不查引用 ⇒ 删掉被引用的数据集，大屏静默坏掉。
- **升级动作（仅当存量画布已被引用坏时）**：升级后重新保存这类大屏会返回 400，按提示二选一——
  ① 在设计器里把该图换成存在的数据集；② 删除该图。要删除一个仍被引用数据集时，先移除引用它的图表。
  这不会改动任何存量行（校验只在写入路径；读取/渲染路径行为不变：坏引用照旧在图上显示错误横幅）。
- **参数化数据集现在可上大屏**：图表卡片新增 `params` 字段（按 `params_schema` 归型填写），
  设计器属性面板会按 schema 渲染「查询参数」输入；运行态按配置传参取数，参数变化即重新请求。
  升级前这类图表恒以空参数取数（必然 400「缺少必填参数」），补上参数即可用。
- 台账与判据清单：`docs/optimization/quality-batch-224-2026-11-20.md`；
  集成用例 `integration_tests::report_dashboard_integrity`。

---

## 4. 访问与主机名 / Ingress

### Compose 场景

`frontend` 对外映射 `${WEB_PORT:-8088}:80`。若由反向代理（Nginx/Caddy）在最外层做 TLS 与域名绑定，
把 `http://<域名>` 反代到 `http://<宿主IP>:8088`；并保持路径透传（域名根路径 → /）即可，
SPA 兜底与 `/prod-api`、`/oauth2`、`/ws`、`/uploads` 已由前端 Nginx 处理（`/oauth2/` 为 OAuth 默认回调路径，不可落入 SPA 兜底）。

域名见 `.env` 处无需特殊配置（Nginx 容器不校验 Host，`server_name _`）。如要用同一 Nginx 暴露
Swagger，可在最外层加一跳 `/swagger-ui` → `:8088/swagger-ui`。

> 若采用非 80 的宿主端口，注意 CORS：Compose 部署为同源代理，通常不需要 CORS；
> 如需直连 8080 后端，则要在 `CORS_ORIGINS` 显式配置站点 Origin。

### Kubernetes / Ingress（Helm）

```bash
helm upgrade --install stepby deploy/helm/stepby \
  --set ingress.enabled=true \
  --set ingress.host=stepby.example.com \
  --set ingress.className=nginx \
  --set ingress.tlsSecretName=my-tls \
  --set database.url="postgres://..." \
  --set redis.url="redis://..." \
  --set jwt.secret="<强随机密钥>"
```

Ingress 把 `/` 路由到前端 Service，前端 Nginx 再代理 `/prod-api`、`/oauth2`、`/ws`、`/uploads` 到后端 Service。
详见 `deploy/helm/stepby/README.md`。

**b647 全链路 HTTPS / 国密 TLCP 边界**：应用层 `REQUIRE_HTTPS=true` / `[security].require_https=true`
按“可信对端 IP（`TRUSTED_PROXIES`）+ `X-Forwarded-Proto` 链末段为 `https`”判定入站协议，非可信直连或明文
返回 403（`/health`、`/ready` 探活豁免）；反代必须覆盖写 `X-Forwarded-Proto $scheme`，不可透传客户端值，
后端端口仅对可信反代开放。标准 HTTPS 由入口 Nginx/Ingress 终止 TLS；国密 TLCP/SM2 双证书由外部国密网关
或 Tongsuo Nginx 终止后转发（应用内不实现 TLCP 握手与证书体系），数据面可配 `ENCRYPTION_ALGORITHM=sm4gcm`。
`sm4gcm` 与 `SBEN2` 备份不等同商用密码产品认证，正式密评需外部网关/HSM/KMS。
**b649 更新**：数据库/Redis/出站 HTTP/SMTP/Vault 的 TLS 与 mTLS 已纳入应用统一配置（见下段），
本段"不在应用改造范围"仅指 TLCP 握手与硬件密码机；详见 `stepby-axum/docs/deployment.md` 4.1.2 / 4.1.3。

**b649 密钥外部化与基础设施 TLS / mTLS**：后端支持三档密钥源 `[secrets].provider`
（`env` 默认零 I/O 与存量等价；`file` 从 `SECRETS_FILE_DIR` 读取
`config_enc_key`/`config_enc_key_previous`/`backup_encryption_key`/`backup_encryption_key_previous`，
空文件/空值启动拒绝；`vault` 走 HashiCorp Vault KV v2 `GET /v1/{mount}/data/{path}` +
`X-Vault-Token`，可选 `X-Vault-Namespace`，远程地址必须 https、回环允许 http，禁重定向、
响应 256KiB 上限，失败/空响应/零受管键启动拒绝），启动日志只记录解析到的键名不记录密钥值。
基础设施 TLS 统一走 `url | disable | verify_full`（默认 `url` 零行为变化）：
`DATABASE_TLS_*`、`REDIS_TLS_*`、`EGRESS_TLS_*`（`system | custom_ca | mtls`）可经
`deploy/docker-compose.prod.yml` 透传，或通过 Helm `secrets` / `tls` 值块配置（见
`deploy/helm/stepby/README.md`）；`migrate` 容器与后端共用 `DATABASE_TLS_*` 口径。
file 目录/证书文件必须位于容器内可见路径（挂载卷或 Secret 投影）；KMS/HSM 不直连厂商 SDK，
由 Vault Agent / 云 KMS CSI / external-secrets 写盘为 file 档或由 Vault 托管等价接入。
详见 `stepby-axum/docs/deployment.md` 4.1.3。
**b687 更新**：Redis TLS/mTLS 已用真实 Redis 7 TLS 容器完成握手级联调（`verify_full` 自动升级、
`url`+自定义 CA、强制 mTLS、错 CA/错主机名/缺客户端证书/无 CA 拒绝、`disable` 冲突共 8 场景全过）；
修复了 rustls 依赖图同时含 `aws-lc-rs` 与 `ring` 时 redis-rs 默认 builder 因未安装进程级
CryptoProvider 而 panic 的启动缺陷（启动入口与 `build_redis_client` 均幂等安装 `aws-lc-rs`）。
真实 Redis TLS/mTLS 回归用 `#[ignore]` 测试 `db::redis::tests::redis_tls_it_real_handshake`（环境变量
`STEPBY_REDIS_TLS_IT_*`，见 `stepby-axum/docs/testing-guide.md` b687 附录），生产部署无需新增配置或依赖。
**b691 更新**：`init_redis` 启动期新增单次建连预检 + 错误链归类（`RedisInitFailureKind`）：TLS 证书链
不受信、主机名不符、缺/拒客户端证书、证书过期或无效、握手被拒、认证失败、端口拒绝、DNS 解析失败、
超时分别返回带稳定诊断码的文案（如 `redis.tls.ca_not_trusted`、`redis.tls.hostname_mismatch`、
`redis.tls.client_certificate`、`redis.auth_failed`、`redis.connection_refused`，不泄漏连接串/口令），
确定性失败在 `ConnectionManager` 6 次重试退避前快速失败（原 b687 负向场景约 5s 通用超时 → 亚秒级具体
原因）；真实 Redis TLS/mTLS 矩阵固化为根仓 `scripts/redis_it_ci.sh` 并在 CI `redis-integration` job 阻断运行。
**b692 更新**：新增 `[redis.sentinel]`（`master_name` / `nodes` / `username` / `password`，并支持
`REDIS_SENTINEL_*` 环境变量；`[redis].url` 仅提供认证/DB/TLS 方案，不参与主节点选址）与
`RedisConnection` 统一连接句柄（直连=ConnectionManager，Sentinel=动态主节点多路复用连接，遇
`READONLY`/`MASTERDOWN`/`LOADING`/断连/超时按代际号去重刷新并重试一次；Pub/Sub 与 MQ Redis Stream
共用 `RedisClientProvider` 重新发现当前主节点）；`RedisInitFailureKind` 扩为 12 类（新增
`redis.sentinel.discovery_failed`）。真实 1 主 1 从 2 哨兵 TLS 拓扑故障切换矩阵固化为根仓
`scripts/redis_sentinel_it_ci.sh`（正向 FAILOVER 透明恢复 + 负向未知 master_name fail-fast 2/2）并接入
CI `redis-integration` job（现 11 steps）。
**b693 更新**：新增 `[redis.cluster]`（`nodes` 种子列表，`REDIS_CLUSTER_NODES` 逗号分隔环境变量覆盖，
与 `[redis.sentinel]` 互斥；`[redis].url` 仅提供认证/DB 0/TLS 方案，host:port 不参与选址）；
`RedisConnection` 增加 Cluster 变体（`redis` crate `cluster-async`，按槽路由 + MOVED/ASK 自动重定向，
跨槽只读管道逐条路由保序、SCAN 按 `CLUSTER SLOTS` 全部主节点扇出、INFO 多主归一化为单主文本，
MQ Redis Stream 发布缓存集群连接、失败清缓存重试一次）；`RedisInitFailureKind` 扩为 13 类（新增
`redis.cluster.discovery_failed`）。真实 3 主 3 从 TLS Cluster 拓扑联调矩阵固化为根仓
`scripts/redis_cluster_it_ci.sh`（正向分片路由/跨槽管道/Lua 脚本/SCAN 扇出/Pub/Sub/INFO/真实
FAILOVER 透明恢复 + 负向错口令/不可达种子 3/3）并接入 CI `redis-integration` job（现 11 steps）。
**b694 更新（E1 根仓真实 CI 首跑）**：根仓已推送到公共仓 `stepbylabs/stepby`，`.github/workflows/ci.yml`
（14 job / 18 处子仓 checkout / `release-gate` 12 阻断，`redis-integration` 现 11 steps）与 `security.yml`
在真实 GitHub-hosted Ubuntu runner 连续执行多轮（`53031454048` → `53034338032` → `53042285091` → `53043891254` → `53047432058` → 收敛轮 `53049874314` → `53053225923`（Doc & test-surface gates success）→ 终轮 `53053409693`）并逐条修复：跨仓 checkout 顺序与 frontend 构建前置、Linux runner
专属 lib 单测 10 条（路径分隔符、平台专属前缀迁移 `m20270101_000001_platform_only_mq`、JSON ID 限制登记、
`unreachable!` 带值、构造点标识符边界、Kafka SASL 文本长度字节口径、CORS 测试不依赖本地 config、操作日志
`module.mq` 双语标题、`like_contains` 模糊搜索）、clippy `needless_borrow`、gitleaks 测试夹具 allowlist
（axum/vue/root 三仓，根仓追加报告截断 JWT 占位字面量精确豁免并改写报告）、RustSec 依赖升级（ammonia 4.2.7 / calamine 0.39 / curve25519-dalek 4.1.4 / lettre 0.11.26 / serde_json 1.0.157）、
根仓 `security.yml` cargo-deny 钉 `0.22.3` 与 `pnpm audit --prod --audit-level=high` 阈值对齐、
doc-gates 无 playwright 依赖运行（`runner.mjs`/`action-inventory.mjs` 按需加载、`skip-ratchet-selftest` 基线注入、
`evBad` 判据接线）、fresh-clone 文档门禁（`view_reachability_selftest.py` 改入库 `view_reachability_menu_fixture.json` 64 components 临时 SQLite 夹具库并修负控漏传 `--db`；`e2e_skip_anchor_audit.py` `recordSkip` 优先级评分重标定 24 条 source 并扩 5 组 selftest；vue `main-feature-diff.mjs` `REAL_LOGS` 改入库裁剪真实日志夹具 `tests/e2e/fixtures/main-logs/{b140,b150}_main.log` 1387/1412 判定行 + 汇总，`.gitignore` 增 `!fixtures/main-logs/*.log`）、Redis Cluster 拓扑视图就绪判定（脚本 3 主视角 `CLUSTER NODES` + 测试侧 30s 有界等待）、
clean-clone `scripts/recovery_gap.py` 目录排除修复（`PREFIX_EXCLUSIONS` 清空、`backups`/`.screenshots` 进 `SKIP_DIRNAME`、`tests` 只做根层 `ROOT_TOP_SKIP`，selftest 36 组双向）与 `scripts/recovery_gap_allow.json` 8 条 gitignored 本机运行/临时产物定性（clean 快照 57/57 已定性）与 vue `MarkdownEditor/index.a11y.test.ts` 的 jsdom 收尾等待（600ms 覆盖 md-editor-v3 500ms 渲染定时器）、axum 独立仓 CI 补 checkout 根仓 `docs`/`scripts` 并软链到父目录（修 `matrix_matches_ledger_doc`/`stale_line_matches_the_audit_horizon` 两条 standalone 布局失败）。
`security` 仍为软失败：`ci.yml` security(node) 以 `--audit-level=high` 通过但生产依赖剩余 8 条 low/moderate 告警，
`security.yml` 非 prod pnpm-audit 任务 22 条（含 dev 传递链 cross-spawn/domutils 的 4 high+1 critical）均记入 b694 报告 §5。run 记录与最终结论见
`docs/optimization/admin-console-audit-2026-12-18-b694.md` §4。
**b695 更新（前端依赖告警治理）**：官方 npm registry `pnpm audit` 全量 27 条（5 low / 17 moderate / 4 high / 1 critical）→ **1 条 low**（`quill =2.0.3` 无上游补丁，渲染侧 `sanitizeHtml` 缓解并登记），生产 `--prod` 8 条 → 同 1 条 low，high/critical/moderate 全清零；`axios 1.21.1→1.23.0`，`js-beautify` 保持 `2.0.3`（仅用有界 override 收敛其 `glob@13`/`minimatch` 传递链；首版升 `2.1.0` 使构建块 +3.3KB 触发单仓 CI 性能预算 1952.1>1950KB，回退后 1948.9/1950KB 通过），`pnpm-workspace.yaml` 36 条 override 全部带 major 上界（含新增 `cross-spawn`/`domutils`/`css-what`/`terser`/`minimatch`/`@isaacs/nonrecursive-glob-match`/`glob@11`/`glob@13` 修复），`pnpm-lock.yaml` 重解析并通过 `pnpm install --frozen-lockfile`、`build:prod`、`build:embedded`、`lint`、`typecheck`、`deps:check`、性能预算与全量 vitest 471 文件/4250 例；`deps:check` 新增 override 上界守卫（含负控探针）。`security` job 仍保持 `continue-on-error` 结构与 `--audit-level=high` 阈值（现已无 high/critical 告警）。详见 `docs/optimization/admin-console-audit-2026-12-18-b695.md`（vue CI `53067702981`/Security `53067702919` success；根仓 CI `53068527896` 17 job 全 success、Security `53068527982` success）。
**b696 更新（E2a 真实外部服务联调与 Alertmanager 取消安全/去重键治理）**：使用真实 Ethereal SMTP/IMAP、`httpbin.org/post` WebHook、Duende 官方 demo OIDC 与真实 Alertmanager 0.35.1（goproxy 源码本地构建）在隔离库/端口（18100/19093，主库/8080 未动）完成 E2a 探针 **25/25 PASS**；真实联调复现并修复生产缺陷：Alertmanager 通知 deadline（约 1.3s）早于慢速 SMTP 断开 HTTP 时原 handler 被取消导致发送日志未落但去重键已占、AM 重试 duplicate 200 丢告警；改为 `spawn_tracked_capture` 取消安全执行 `process`（旧 `spawn_tracked -> JoinHandle<()>` 契约保留）+ 复用既有 `IdempotencySlot` RAII 释放去重键 + status='2' 计 queued + `fail_closed_guard` 白名单同步识别 capture 变体，AM 断连后内层任务继续真实送达且 IMAP 收到 `[触发]`/`[已恢复]`（accepted=3/duplicate=1/sent=2、bg ok=3）。E2b 微信/企微/飞书/钉钉企业凭据与试点用户仍为业务方前置（官方测试企业/测试号均需登录/手机号/扫码或明确无沙箱，无匿名公开账号），未冒充完成。详见 `docs/optimization/admin-console-audit-2026-12-18-b696.md` 与主台账 §105。

---

## 5. 数据库备份（PostgreSQL）

### 应用内备份与自动轮转（2026-09-29 新增）

系统内置备份功能（管理面 `/system/backup/*`，能力位 `system:backup:*`，仅平台管理员）：
`POST /system/backup` 创建备份（60 秒防抖，重复提交返回 400「备份操作过于频繁」），
落盘到 `<工作目录>/backups/`，记录写 `sys_backup_log`。

**自动轮转**：每次成功创建整库备份（`manual`/`auto`）后，自动保留最近 **10** 份、
更旧的连同备份文件一并清理（含 canonicalize 路径校验）；`tenant_export` 租户数据包
留档与 `restore` 恢复记录不参与轮转；轮转失败仅告警、不影响备份结果。

**at-rest 加密**（b395 能力位，默认 `off`）：`[backup] encryption = "aes256gcm"`
时 dump 产物整块 AES-256-GCM 加密（SBEN1 自描述格式，文件头内嵌 key_id）；b647 新增
`encryption = "sm4gcm"`（国密 SM4-GCM + PBKDF2-HMAC-SM3，`SBEN2` 魔数）及
`BACKUP_ENCRYPTION`/`BACKUP_ENCRYPTION_KEY`/`BACKUP_ENCRYPTION_KEY_PREVIOUS` 环境变量通道；
`encryption_key` ≥32 随机字符（弱/占位密钥启动期拒绝），轮换走
`encryption_key_previous`（k0/k1 双密钥读取期，与 `CONFIG_ENC_KEY` 同方法论）。
开启态必须真加密：加密失败按备份失败处理并清理明文产物。恢复与下载按**文件头魔数**
就地识别（新旧文件共存无需迁移）：恢复自动解密到临时文件（用后即删）；
下载得到**可用明文**（与既有下载语义一致），密文本体在服务器盘保持加密。

**孤儿临时文件清扫**（b403）：加密中间件（`*.enc_tmp`）、恢复用明文临时文件
（`.enc_tmp_*.plain`）与原子写隐藏中间件（`*.tmp`）在「进程被杀」（发布重启 / OOM /
断电）时语言层清理全部失效——备份目录的三类残留由**启动期形状清扫**兜底
（阈值 2×子进程超时+60s，与「卡 running 收敛」同口径，多副本共库下不误删另一实例
的合法在途文件）；语言内失败路径由 Drop 守卫承担。正常备份文件（`*_*.sql|db` /
租户包 JSON）与三种孤儿形状零重叠，绝无误删面。

> 运维注意：容器部署时 `<工作目录>/backups/` 应挂载持久卷；轮转上限为代码常量
> `RETAIN_SUCCESS_BACKUPS`（如需按部署调整请提 issue）。加密密钥丢失 = 加密备份
> 不可恢复（AES-256-GCM fail-closed，无后门）——密钥请与备份异地分开保管。

### 手动备份

```bash
# 从 Compose 容器内执行 pg_dump
docker compose -f docker-compose.prod.yml exec -T postgres \
  pg_dump -U "${POSTGRES_USER:-stepby}" "${POSTGRES_DB:-stepby}" | gzip > stepby-$(date +%F).sql.gz
```

### 恢复

```bash
gunzip < stepby-2026-08-19.sql.gz | \
  docker compose -f docker-compose.prod.yml exec -T postgres \
  psql -U "${POSTGRES_USER:-stepby}" "${POSTGRES_DB:-stepby}"
```

用 `deploy/scripts/backup.sh` 产出的 `*_postgres.dump`（`pg_dump -Fc` 自定义格式）恢复时，
必须带 `--single-transaction --set=ON_ERROR_STOP=1`：`--clean --if-exists` 先 DROP，而
`pg_restore` 默认**逐对象独立事务且遇错继续**，缺这两项时失败会留下"部分新表 / 部分被
DROP 没建回 / 部分旧表"的混合态。口令走 `PGPASSWORD`，不进 argv：

```bash
PGPASSWORD="<口令>" pg_restore --clean --if-exists --no-owner \
  --single-transaction --set=ON_ERROR_STOP=1 \
  --dbname="postgresql://<user>@<host>:5432/<db>" stepby_backup_*_postgres.dump
```

`scripts/rollback.sh --to <image> --db-restore <产物> --confirm` 已按同一口径执行（先停应用、
备份现库，恢复完成后再起应用并判健康）；带 `--db-restore` 的失败路径不自动退回镜像。

### 推送异地 / 定时

仓库提供 `scripts/backup-db.sh`（可 cron 调度）。建议：
- 异地/对象存储保存，保留 N 天滚动；
- 定时任务（cron）：`0 2 * * *  backup-db.sh`；
- 备份前 CPU/IO 高峰期避开；
- 也可走对象存储 `pg_dump` 到 S3/MinIO（`scripts/backup-db.sh` 见其注释）。

### 多组件备份脚本（MT-4，第二十二批新增）

`deploy/scripts/backup.sh`：一条命令覆盖 **PostgreSQL（pg_dump -Fc）/ MySQL（mysqldump
单事务）/ Redis（BGSAVE + LASTSAVE 等待 + RDB 拷贝）**，凭据走环境变量（与 compose/.env
对齐），空产物 fail、超期本地滚动清理（`BACKUP_KEEP_DAYS` 默认 14）：

```bash
BACKUP_DIR=/var/backups/stepby ./deploy/scripts/backup.sh
# 只备部分组件：BACKUP_COMPONENTS=postgres,redis ./deploy/scripts/backup.sh
# crontab：0 2 * * * BACKUP_DIR=/var/backups/stepby /opt/stepby/deploy/scripts/backup.sh
```

⚠️ 未经验证的备份不算备份：请定期在隔离环境走恢复演练。

### 部署前置检查（WF-2 / MT-5 / MT-6，第二十二批新增）

`deploy/scripts/preflight-check.sh`：发布前一键自检，`--strict` 时任何 FAIL 即非零退出
（可接发布流水线门禁）：

```bash
./deploy/scripts/preflight-check.sh --env /opt/stepby/.env \
  --domain app.example.com --port 8088 --strict
```

覆盖项：`.env` 必填（DATABASE_URL/REDIS_URL/JWT_SECRET）与 JWT_SECRET 弱模式
（deny-list 与后端 `validate_secrets` 逐字对齐）、HTTPS 证书剩余天数（<21 天 WARN、
<7 天 FAIL，WF-2）、Redis 可达 + requirepass（MT-5 多实例共享态前置）、MySQL 版本
≥8 / PostgreSQL `statement_timeout`（MT-6）、端口占用、磁盘水位、
**运行库数据面体检**（批七十四 §7：`scripts/db_state_audit.py` CRIT 必须为 0 +
`scripts/view_reachability_scan.py --strict` 无孤儿视图 / 无断链 `sys_menu.component`；
SQLite 路径自动探测，也可 `SQLITE_DB=/path/stepby.db` 指定；MySQL/PG 部署本项不适用 ⇒ WARN 跳过）。
多副本部署（MT-5）另须确认：`[scheduler].cluster_mode = leader` + `[flow].scan_lock_enabled = true`
（见 `config.toml.example` 注释与 `stepby-axum` README）。
**首次部署（全新库）迁移时序**：`Migrator::up` 无分布式锁——两个副本**同时**对全新库首启会并发建表
（一方建表成功、另一方撞表名显式失败，重试后按存量库跳过，无静默损坏）。多副本 + 全新库请先
**单副本启动完成迁移**，再扩副本；或让副本错峰启动。

> **批七十四订正（发布门禁曾经"全绿但一行没跑"）**：本脚本 §2 证书 / §3 Redis / §4 数据库 / §5 端口
> 四节都写成 `if have redis-cli && …`，但 **`have()` 从未定义** ⇒ bash 报 `command not found`、
> `if` 恒假 ⇒ 五条发布检查在**任何**机器上都没执行过，脚本却照样汇总 `FAIL=0` 并让 `--strict` 返回 0。
> 现补定义 `have()`。同一教训固化成口径：**门禁工具"看不见目标"必须响亮失败**（退出码 2 +
> "校验没有跑"），返回 0 的跳过 / 只打 WARN 的降级一律按缺陷处理。

---

## 6. 切换存储后端 local / s3

后端通过 `UPLOAD_BACKEND`（或 `[upload].backend`）选择存储后端，二者互不影响业务代码与前端。

### local（默认）

```ini
# .env
UPLOAD_BACKEND=local
```

文件写入后端 `/app/uploads`（Compose 映射到 `stepby_prod_uploads` 数据卷；Helm 走 PVC）。
`/uploads/*` 由前端 Nginx 代理到后端静态托管。

### s3（S3 兼容：MinIO / AWS S3 / OSS / COS）

```ini
# .env
UPLOAD_BACKEND=s3
S3_ACCESS_KEY=AKIA...
S3_SECRET_KEY=<secret>
S3_ENDPOINT=https://minio.example.com:9000   # 或 https://s3.cn-north-1.amazonaws.com.cn
S3_REGION=cn-north-1
S3_BUCKET=stepby-assets
S3_PUBLIC_ENDPOINT=https://cdn.example.com   # 可选：CDN/网关公开域名，留空回退 S3_ENDPOINT
```

- 端点/寻址：MinIO/自建/OSS/COS 用路径风格（`path_style=true`，默认即 true）；AWS 虚拟主机风格可保持 `path_style=true` 并把 endpoint 设为 `https://s3.{region}.amazonaws.com`。
- 切换后**无需重建镜像/改前端**；文件以 `uploads/{dir}/{uuid}.{ext}` 前缀写入对象存储，由公开 URL 访问。
- Compose/Helm 中已预留对应环境变量，直接改 `.env` 或 `values.yaml` 的 `storageMode.s3.*` 即可。
- 注意：从 local 切到 s3 时，历史本地文件不会自动迁移，需视需求搬运。

---

## 7. 生产核对清单

- [ ] `.env` 中 `DATABASE_URL`/`REDIS_URL`/`JWT_SECRET`/`POSTGRES_PASSWORD`/`REDIS_PASSWORD` 均已设置为强值（`JWT_SECRET` ≥32 字符，避免弱密钥拒绝启动；`REDIS_URL` 必须携带与 `REDIS_PASSWORD` 一致的口令）。
- [ ] 首次登录后修改默认账号 `admin/admin123`。
- [ ] 反代层启用 TLS（http 非 443 访问，WebSocket 自动降级 ws）；生产建议叠加 `REQUIRE_HTTPS=true`
  并把 `TRUSTED_PROXIES` 精确收敛到反代网段（反代必须覆写 `X-Forwarded-Proto`，否则明文直连后端只能靠网络隔离兜底）。
- [ ] 如启用国密数据面，`ENCRYPTION_ALGORITHM=sm4gcm` 必须配强 `CONFIG_ENC_KEY`（轮换期配 `CONFIG_ENC_KEY_PREVIOUS`）；
  TLCP/SM2 双证书与合规认证由外部国密网关或 Tongsuo 承担，确认网关到后端写入 `X-Forwarded-Proto: https`。
- [ ] 若部署 `docs_enabled`（Swagger），生产请通过 `configTomlOverride` 或配置关闭。
- [ ] `trusted_proxies`（config.toml）按反代网络填写（Compose 场景若要求真实客户端 IP，填前端 Nginx 容器所在网段）。**b349 语义**：仅当反代**重写** X-Forwarded-For（`$remote_addr`）时才可启用——追加式反代（默认 `$proxy_add_x_forwarded_for`）会保留客户端伪造段 ⇒ 限流/锁定/黑名单按伪造身份分键、配额可被每请求换 XFF 绕过（local 档另有 10 万桶硬顶 fail-closed 兜内存攻击）。
- [ ] Prometheus 采集 `/metrics` 并接入 `deploy/prometheus/rules.yml` 告警。

### 7.1 多租户 / SSO / workflow 专项上线检查（台账 MT-4/MT-5/MT-6/WF-2、SSO-6）

- [ ] **多租户域名链路（必做，MT-4）**：`server.trusted_proxies` 必须包含**反代/网关 IP 段**。
      域名链路（`X-Tenant-Code` / Host→租户）**仅**在直连 peer ∈ 白名单时采信 header，
      未配置会**静默失效**（全部回落平台租户、无任何报错）。
      启动期自检 `tenant_host_chain_self_check` 会在"**已存在租户域名绑定但白名单为空**"这一
      确定不一致组合上打 WARN ⇒ **上线后确认日志中无该 WARN**。
- [ ] **租户域名证书（MT-5）**：为每个租户域名（或通配符）签发证书；证书属**网关职责**，
      明确不进应用仓（通配符 vs 每域名由运维按域名数量决定）。
      应用侧提供**证书需求输出集成点**（默认关）：`[acme] mode = "webhook"` 时，域名**状态迁移**会
      向 `webhook_url` 推送 `cert.issue` / `cert.remove` 事件（HMAC-SHA256 签名，请求头
      `X-Stepby-Event` / `X-Stepby-Signature`，载荷含 `host` / `tenantCode` / `verifyStatus`），
      由运维侧脚本触发签发/吊销。**三种常见接法的配方**（任选其一，均为运维侧）：
      - **certbot**：webhook 收到 `cert.issue` ⇒ `certbot certonly --webroot -w /var/www/acme -d $host`（或 `--manual --preferred-challenges dns`）；`cert.remove` ⇒ `certbot delete --cert-name $host`，随后 `nginx -s reload`。
      - **acme.sh**：`cert.issue` ⇒ `acme.sh --issue -d $host --nginx` + `acme.sh --install-cert -d $host --key-file ... --fullchain-file ... --reloadcmd "nginx -s reload"`；`cert.remove` ⇒ `acme.sh --remove -d $host`。
      - **Traefik / Ingress**：`cert.issue` ⇒ 由网关按 `Ingress` 注解 `cert-manager.io/cluster-issuer` 自动签发；webhook 仅作**通知/入账**（写入 CMDB 或触发 DNS 预检），`cert.remove` ⇒ 删除对应 `Certificate` 资源。
      - ⚠️ `mode = "webhook"` 但地址非法/为空 ⇒ 启动打 **WARN**（拒绝静默失效）；`off`（默认）无任何副作用。
- [ ] **多租户索引执行计划（MT-6）**：pg / mysql 已按同款倾斜造数实测并**跑成门禁**
      （复现脚本 `scripts/verify/mt6-tenant-index-plan-pg.sql` / `-mysql.sql`，各自带断言，
      计划形态与期望不符即非 0 退出；批七十五实测：pg 10 条探针、mysql 9 条探针全绿）。
      结论（2026-10-18 重测订正，旧版本这里写的"MySQL 小表 + 大占比(60%) 会全表扫"实测**复现
      不出来**，已按测量值改写）：
      - **`idx_{table}_tid_time` = (tenant_id, time) 复合索引**：5.5 万行与 1 千行两档、
        60% / 35% / 5% 三档占比，两方言都命中索引；PostgreSQL 计划恒为
        `Limit → Index Scan Backward`（无 Sort），MySQL 为 `ref` + `Backward index scan`（无 filesort）。
      - **真正的方言差异在"租户独占整表"**（占比≈100%，即单租户/私有化部署）：MySQL 选
        `ALL` + `Using where; Using filesort`，PostgreSQL 仍走索引且无 Sort。
        ⇒ 所以**不要**把"必须命中索引"写成 MySQL 的通用断言（它取决于占比），
        而要把"占比接近 1 时 MySQL 退化成全表扫 + filesort"当作已知形态登记。
      - **只有 `idx_{table}_tid` 单列索引的表（大量真表现状）两方言都必然排序**
        （Sort / Using filesort）⇒ 列表页按时间排序时，`(tenant_id, time)` 复合索引
        **不是优化项而是必需项**；新增此类列表页时要一并登记复合索引。
- [ ] **多实例部署（WF-2）**：后端多副本时**必须**置 `[scheduler].cluster_mode = "leader"`
      （取值为**模式**而非裸 bool：`auto | single | leader | all`，见 `config.toml.example`）。
      - `auto`（默认）= 沿用各任务历史开关 ⇒ **对存量部署零行为变更**：flow 任务跟随
        `[flow].scan_lock_enabled`（默认 `false` = 接受**单实例**假设），mmdb 任务保持加锁；
      - `leader` = 内置任务**整轮**互斥（含 flow 扫描与 mmdb 更新），多副本只允许一个实例执行；
      - `single` / `all` = 显式声明单实例（不加锁）/ 每实例都执行（如无副作用任务）；
      - 合法取值外的配置会**回落 `auto` 并打 WARN**（fail-safe，不会意外开锁或关锁）。
      即便不加锁，正确性由逐任务 `SETNX` 去重 + `sys_flow_task.last_reminded_at` 兜底，
      锁只省**重复扫描**的成本；`sys_job` 逐任务防重入锁不受本开关影响。
      另请**显式声明副本数** `[scheduler].replicas`（默认 `1`）：仅用于启动日志与
      **误配自检** —— `replicas > 1` 且 `cluster_mode = "auto"` 时启动打 **WARN**
      （提示"多副本 + auto 可能重复扫描"），不改变任何调度行为。
- [ ] **cron 时区（b321 新增）**：`[scheduler].timezone`（IANA 名，默认 `utc`）决定
      cron **字段**的墙钟语义——`Job::new_async` 恒按 UTC 解释字段，默认 utc 下
      config/界面注释里写"每日凌晨 3:00"的清理任务实际在**北京时间 11:00** 触发。
      中国部署**必须**显式置 `timezone = "Asia/Shanghai"`（本仓 config.toml 已配）。
      作用面：内置任务注册、`sys_job` 用户任务注册/校验、下次执行时间展示、报表订阅
      到期判定（四口径同源）。非法取值启动回落 `utc` 并打 WARN（fail-safe）。
      **容器部署注意**：镜像不携带 `/usr/share/zoneinfo` 之外的时区库，chrono-tz
      内嵌 tzdata 与容器 TZ 环境变量无关——直接配 IANA 名即可，无需设 `TZ`。
- [ ] **多实例限流（M-8 收口）**：后端多副本时**必须**把 `[rate_limit].mode` 置为 `redis` 或 `auto`
      （或环境变量 `RATE_LIMIT_MODE=redis|auto`）。取值为**模式**而非裸 bool：`local | redis | auto`。
      - `local`（默认 = 现状）= 进程内令牌桶，**单实例**精确；多副本时各实例独立计数，
        攻击者轮询不同副本即可把配额放大 N 倍（这是长期登记的 M-8 限制）；
      - **启动期自检（2026-10-13 新增）**：`[scheduler].replicas > 1` 且裁决结果为 `local`
        时启动打 **WARN**（拒绝静默放大，与 WF-2 同族）——上线后**确认日志中无该 WARN**；
        默认 `replicas = 1` 不触发，对存量单实例部署零行为变更。
      - `redis` = Redis 分布式令牌桶（Lua 原子执行），多副本**共享同一配额**；
        Redis 命令失败时 **fail-closed 返回 503**（限流器不可用却放行 = 攻击者获准）。
      - `auto`（**b146 新增**）= 跟随 `[cache].mode` 的同一裁决（`CacheConfig::resolve_mode`）：
        Redis 配了就用共享桶，没配则回进程内桶。**判档与共享态同源**，所以不会出现
        "共享态在 Redis、限流在进程内"这种两处配置各说各话的组合。
        ⚠ 这一档是 **2026-11-01 才补上的**：Helm chart 的 `values.yaml` 此前就写着
        `rateLimitMode: auto`，而后端只认两档 ⇒ 被静默折成 `local`，当时的 2 副本 chart
        正好把 M-8 的放大问题重新打开（发布面判据 `scripts/helm_values_audit.py` 的 V 判据
        现在会把"chart 写的档位不在后端注册常量里"直接判红，见 §7）。
        **b258 起 chart 默认单副本**（RWO PVC 所限，见 `deploy/helm/stepby/README.md` 第 5 条）；
        显式开多副本时 `auto` 会跟随 Redis 裁决成共享桶，不再放大配额。
      - `key_ttl_secs`（默认 300，夹在 60..=86400）为桶键 TTL；实际生效值还会与
        「桶自然补满秒数 × 2」取大，避免提前过期把限流悄悄放宽。
      - 合法取值外的配置会**回落 `local` 并打 WARN**（fail-safe，不拒绝启动）。
- [ ] **跨副本时钟同步（N-177-C 运维约定，回放孤儿回收）**：回放链把卡在 `running`
      的孤儿行按"启动时刻 + 陈旧线"判失败并回收（`op_recording_replay.rs` 的
      `STALE_RUN_AFTER_SECS = REPLAY_BUDGET_SECS(600s) + 180s = 780s`，周期 5 分钟）。
      陈旧判定用各副本**本地时钟**（未做 NTP 在线校验），跨副本偏差由这 180s 余量吸收。
      - **所有后端副本必须接入同一 NTP 时间源并保持持续同步**，任意两副本间时钟偏差
        应**远小于 180s**（建议控制在 **60s 以内**）：偏差越接近 180s，越可能出现
        "A 副本刚起跑的合法回放被 B 副本误判为孤儿并落 `failed`"。
      - 180s 余量的含义 = 回放整体预算 600s 之外的安全垫，用于吸收
        ① 跨副本时钟偏差、② 落终态/任务收口/进度写库的收尾耗时；它不是可随意调小的
        性能参数。
      - **时钟只可向前校准，禁止大幅回拨**：判定逻辑对"未来时刻"（started_at > now）
        一律按"不陈旧"处理（宁可多拒一次，不误杀可能仍活着的那次运行），因此回拨不会
        误杀，但会让孤儿回收延迟到时钟追平之后。
      - 上线核对：逐副本执行 `chronyc tracking`（或 `ntpq -p`），确认已同步且偏差在上限内；
        不要把副本时钟改成手动固定值。
- [ ] **共享态存储档位（SharedStore 双档，单文件零依赖部署）**：`[cache].mode = "auto"（默认）| local | redis`
      （或环境变量 `CACHE_MODE`）。token/验证码/黑名单/密码版本/租户运行时键/分布式锁/幂等
      等共享态的承载方式：
      - `auto`（默认）：`[redis].url` 有效 → `redis` 档（存量部署升级后行为逐字节不变）；
        未配置/占位符 → `local` 档（**零依赖单文件启动**：SQLite + local 共享态，空目录双击即跑）。
      - `local`：业务同库纯 SQL 承载（`sys_shared_kv` / `sys_shared_lock` /
        `sys_token_revocation` 三表 + `sys_user.password_version` 列）。单机部署推荐：
        少一个 Redis 依赖，共享态随库持久、随备份走；多实例可共享 DB（SQLite 后端
        建议单实例——单写者，`pool` 已锁 `max_connections=1`，多副本启动打 WARN）。
      - `redis`：现状 Redis 命令；**S1 安全态（吊销/密码版本/历史 SSO 阻断）低频写双写
        DB 权威层**，启动期从 DB 幂等回填 Redis ⇒ 配好 `[redis].url` 后**重启即切**，
        与 `local` 档双向切换无缝（无需数据迁移、无需全员重登；S2 短期态
        如在线会话/SSO 登录态随切换自然过期，建议低峰期执行）。
      - 合法取值外的配置会**回落 `auto` 并打 WARN**（fail-safe）；显式 `redis` 但 url
        无效 → **拒绝启动**（fail-closed）。切换矩阵与验证方法见
        `docs/optimization/ZERO-DEPENDENCY-DEPLOYMENT-PLAN-2026-10-01.md` §4.5。
      - ⚠️ `local` 档 + `replicas > 1` 时多实例共享 DB 权威层；但 WS 定向消息仍仅
        本实例可见（`local` 档单进程语义，无跨实例总线）。`redis` 档（b680 起）自动启用
        跨实例 WebSocket 推送总线：每个实例在 `broadcast_to_user` / `broadcast_to_tenant`
        完成本地投递的同时，经有界队列（容量 1024）把最小扇出帧发布到 Redis Pub/Sub 频道
        `stepby:ws:fanout`；其它实例的订阅 worker 收到后只投本机连接，并按帧内 `origin`
        实例标识跳过发布者自己避免重复。覆盖 `siteMessage`（站内信实时提醒）、`notice`
        公告、`flowTodo`/`flowFinished`、`taskProgress`、`forceLogout` 等全部既有定向/租户
        推送入口；`local` 档保持单进程语义（`supports_realtime_bus=false`，不启 worker）。
        总线是 best-effort：队列满或 Redis 不可用时仅丢弃提示帧并 WARN，本机投递与业务请求
        不受影响；`siteMessage` 帧只携带「有新消息」信号（`action=received` + `logId`），
        前端收到后回源走登录态 HTTP 接口读取权威未读数与列表，未收到帧时重进收件箱或展开
        下拉仍可见，不会丢消息。
- [ ] **SSO 指标告警（SSO-6 / 终稿 D7）**：`deploy/prometheus/rules.yml` 的 `stepby-sso` 规则组
      已内置 4 条模板（`StepbySsoTokenFailureRate` 令牌失败率 / `StepbySsoTokenServerError`
      服务端错误 / `StepbySsoAuthorizeRejectedSpike` 授权被拒突增 / `StepbySsoRevocationSilent`
      吊销链路静默），**阈值均为保守默认值**，按业务规模调整后再启用（SSO 未启用时无序列、不触发）。
- [ ] **SLO / SLI 与错误预算（监控；本模板已内置，**目标值由业务定**）**：`deploy/prometheus/rules.yml`
      的 `stepby-slo` 规则组含 **10 条记录规则 + 6 条告警** —— 两个黄金信号的 SLI
      （① 可用性 = `1 − 5xx 占比`；② 延迟 = `耗时 ≤0.5s 占比`）+ 各自的**错误预算燃尽率**。
      默认按**保守模板口径**计算：可用性目标 **99.9% / 30 天**（允许错误率 0.001）、
      延迟目标 **99% / 30 天**（允许错误率 0.010）。燃尽告警用**多窗口**（长窗口 **且** 5m 短窗口）
      抑制瞬时抖动：**快燃尽 `>14.4`**（1 小时烧掉 2% 月预算，`critical`）、
      **慢燃尽 `>6`**（6 小时烧掉 5% 月预算，`warning`），另有 2 条「30 天 SLI 已跌破目标」提示。
      ⚠️ **SLO 目标值与 `0.5s` 延迟阈值都属业务决策**：请按自己的接口画像调整 `expr` 里的分母常量
      （`0.001` / `0.01`）与 `le` 桶（合法桶边界见 `stepby-axum/src/observability/metrics.rs`
      的 `DURATION_BUCKETS_S`）。30 天窗口用 `avg_over_time(...[30d])` 而非 `rate(...[30d])`（内存友好）；
      无流量时 `clamp_min(..., 1)` 保证不产生 `Inf`/`NaN` 误报。
- [ ] **SSO 可选开关（批次 D，三者为独立可选增强，默认 `false` = 现状）**（见 `config.toml.example` 的 `[sso]`）：
      - `introspection_enabled`：启用 RFC 7662 令牌自省端点 `/sso/introspect`（**OFF ⇒ 路由不存在**，
        返回 404）。开启时 `discovery` 会追加 `introspection_endpoint`，RP 可校验**本服务器签发**的
        access_token（仅对签发该令牌的客户端返回 `active: true`，且需 `verify_token_client` 通过）。
      - `audit_authorize_get`：在 `authorize` 成功时写一条操作日志（`client_id` / `redirect_uri` /
        `scope` / peer），用于"谁在何时授权了哪个 RP"的可审计性。写入为 best-effort，失败仅 WARN。
      - `proxy_logo_uri`：consent 页的 RP 图标改为经后端 `/sso/client-logo/{clientId}` **反代**拉取
        （避免浏览器直连外部 `logo_uri` 的隐私/混合内容问题）。SSRF 双校验 + 仅 `image/*` + 限体积 256KB
        + 5s 超时 + **不跟随重定向**；OFF ⇒ 前端仍走 RP 直填的 `logoUri`（= 历史行为）。
      - `userinfo_cache_ttl_secs`（本轮新增，原「D11 定案不修」按准则⑥改判为开关）：`0`（默认）= 不缓存
        = 历史行为；`> 0` = 按 access_token 哈希做**服务端**响应缓存，**硬上限 300 秒**。
        ⚠️ 与「停用即断链 / 吊销即时生效」存在**真实冲突**——开启即接受最多 300 秒的吊销延迟，
        请按「性能 vs 即时性」自行权衡（这也是它默认关闭的原因）。
      - `consent_ticket`（本轮新增，**D9 SSO-3 最后一项**，原「登记为单独专题」按准则⑥改判为开关）：
        `off`（**默认**）= 不签发、不校验同意票 = 历史行为（逐字节等价）；
        `required` = `authorize` 判定需同意时签发**一次性服务端票据**（随机 id 落 Redis，
        票面 = `clientId`/`redirectUri`/`scope`/`state`/`nonce`/`codeChallenge` + 发起用户 `userId`），
        经 `/sso-consent?ticket=...` 交前端回传；`POST /sso/consent` 必须带票且回显参数与票面
        **逐字一致**（`None` 与空串归一后比），否则 400；校验通过即**一次性消费**（批准/拒绝都消费）。
        ⚠️ 票据是**服务端真相**（随机 id + Redis 票面，**不引入新的签名密钥**）；
        Redis 未命中/过期/被篡改/属他人用户 ⇒ 400（fail-closed，错误文案不区分失败原因以防探测）。
        `consent_ticket_ttl_secs`（默认 300，夹取 `60..=1800`）控制票据生命周期。
        ⚠️ 开启会改变同意页契约（前端必须回传 `ticket`）——前端已做兼容：后端不下发则字段缺省。
        **何时开启**：合规要求"同意参数不可被中间人篡改"、或同意页可能被第三方嵌入时；
        若已用同源反代 + 严格 CSP 收敛了浏览器面，可保持默认 `off`。
- [ ] **JWT 密钥轮换（零停机，本轮新增）**：`[jwt].previous_secrets`（或环境变量 `JWT_PREVIOUS_SECRETS`，
      逗号分隔）登记**旧签名密钥**，仅用于**验签回退**，永不用于签发。
      流程：① 生成新密钥 → 把当前密钥移入 `previous_secrets`、`secret` 换成新密钥 → 滚动发布；
      ② 过渡期内新 token 用新密钥签发、旧 token 用旧密钥验签（**用户无感，不被登出**）；
      ③ 待超过 `expire_hours`（最长有效期）后**清空该列表** ⇒ 轮换完成。
      ⚠️ 旧密钥同样受强密钥校验（≥32 字符、不得命中弱模式）——弱旧密钥会**拒绝启动**（fail-closed）；
      过渡期启动日志会打 INFO「JWT 密钥轮换过渡期」；缺省 `[]` = 单密钥（与改造前逐字节等价）。
- [ ] **出站领域事件（`[events]`，webhook 契约）**：默认 `off` = 一个字节都不发。
      `outbound = "webhook"` 时把租户生命周期事件推给 `webhook_url`，由**你自己的接收端**转发到
      MQ / 通知 / 数仓。信封 `{ source, event, occurredAt, data }`；请求头 `X-Stepby-Event`，配置
      `secret` 后追加 `X-Stepby-Signature: sha256=<HMAC-SHA256(body)>`。
      事件：`tenant.created` / `tenant.status_changed` / `tenant.deleted` / `tenant.restored`。
      ⚠️ fire-and-forget（失败只 WARN，不影响租户业务）；`outbound = webhook` 但地址缺失/非 http(s)
      ⇒ 启动打 **WARN** 并按 `off` 处理（拒绝静默失效）。
- [ ] **可插拔消息队列（`[mq]`，b682 M1–M3 + b684 M5 + b685 M4）**：默认 `provider = "off"` = 不建连、不启 worker、
      不写 outbox，与单文件零依赖部署等价。显式配置 `provider = "redis_stream"` 后，租户生命周期
      四类事件与业务写**同事务**写 `sys_event_outbox`，后台 dispatcher 按租约经真实 `XADD`
      投递到 Redis Stream（`[mq.redis_stream].stream`，复用 `[redis]` / `[redis.tls]` 配置，
      `MAXLEN ~ max_len`）；至少一次语义，线消息顶层 `id` 为下游幂等键，失败指数退避重试、
      超过 `max_attempts` 进入 `dead` 保留行。**外部 broker（b685 M4）**：`rabbitmq` / `kafka` /
      `nats` 三个 provider 各由独立 Cargo feature 条件编译（默认构建不引入依赖、不编入分支）：
      - RabbitMQ（`--features mq-rabbitmq`）：`[mq.rabbitmq] url/exchange`（URL 可用 `MQ_RABBITMQ_URL`
        或 `[secrets]` `mq_rabbitmq_url` 注入）；懒建连后声明 durable topic exchange、耐久队列
        `{exchange}.queue` 并以 AMQP 通配绑定 `{topic_prefix}.#`（注意 AMQP topic 通配符是 `#`/`*`，
        不是 NATS 的 `>`）绑定；`delivery_mode=2` + publisher confirms，nack/超时视为失败重试。
      - Kafka（`--features mq-kafka`）：`[mq.kafka] brokers/topic`（`MQ_KAFKA_BROKERS` 逗号分隔）；
        `acks=all` + `enable.idempotence=true`；消息 key = `{event_type}:{tenant_id}` 保证同类型同租户
        分区有序。b689 起支持 `security_protocol = plaintext | ssl | sasl_plaintext | sasl_ssl`
        （默认 `plaintext` = b685 现状，升级零行为变化）；SASL 必须显式 `sasl_mechanism = plain |
        scram-sha-256 | scram-sha-512`，并配置 `sasl_username` / `sasl_password`（`MQ_KAFKA_SECURITY_PROTOCOL`、
        `MQ_KAFKA_SASL_MECHANISM`、`MQ_KAFKA_SASL_USERNAME`、`MQ_KAFKA_SASL_PASSWORD` 可覆盖）；TLS 可选
        `ssl_ca_location`（留空用系统信任库）与成对 mTLS `ssl_certificate_location` + `ssl_key_location`
        （可选 `ssl_key_password`，`MQ_KAFKA_SSL_CA_LOCATION` / `MQ_KAFKA_SSL_CERTIFICATE_LOCATION` /
        `MQ_KAFKA_SSL_KEY_LOCATION` / `MQ_KAFKA_SSL_KEY_PASSWORD` 可覆盖）；两个口令支持 `[secrets]` 的
        `mq_kafka_sasl_password` / `mq_kafka_ssl_key_password` 注入，Debug/日志只显示 `<redacted>` 与
        文件名。未启用 SASL/TLS 却配置 `sasl_*`/`ssl_*`、非法枚举、缺机制/凭据、证书私钥不成对或不可读
        ⇒ 启动 fail-closed 拒绝；客户端显式锁定 `ssl.endpoint.identification.algorithm=https` 与
        `enable.ssl.certificate.verification=true`。真实 broker 联调覆盖 PLAINTEXT、SSL(mTLS)、
        SASL_PLAINTEXT(PLAIN/SCRAM-SHA-256)、SASL_SSL(SCRAM-SHA-512+mTLS) 及错口令/错 CA/缺客户端证书
        负向（见 `stepby-axum/docs/testing-guide.md` b689 附录）。**构建前置**：Linux 需
        build-essential / cmake / libssl-dev / libsasl2-dev / pkg-config / autoconf / automake / libtool
        （与 CI `mq-integration` job 安装清单一致；`sasl2-sys` vendored 走 `./configure` + make）；Windows 需
        VS Developer PowerShell（nmake/cl）与 OpenSSL 开发库（`OPENSSL_DIR` 与
        `DEP_OPENSSL_ROOT` 指向同一根目录，测试运行把其 `bin` 加入 PATH 以加载 `libssl-3-x64.dll`/
        `libcrypto-3-x64.dll`）；默认构建不启用 `mq-kafka`，不受影响。
      - NATS JetStream（`--features mq-nats`）：`[mq.nats] url/subject`（URL 可用 `MQ_NATS_URL` 或
        `[secrets]` `mq_nats_url` 注入）；要求 File 存储的持久流（core NATS 不满足持久投递），
        流自动 `get_or_create_stream`，捕获 `{subject}.>`，`Nats-Msg-Id = event_id` 去重；
        `subject` 必须等于 `[mq].topic_prefix`（否则发布主题不被流捕获会静默丢消息，启动校验拒绝）。
      - 未编译对应 feature 的 provider（或非法 provider）启动 fail-closed 拒绝并点名 feature；
        空连接配置/占位符/非法协议/非法主题在 `validate_self` 阶段拒绝启动；三类 broker 均沿用
        同一 outbox/dispatcher/重试/死信/管理面重放/探针/指标链路，broker 暂不可达不阻断启动，
        由 `/metrics` 暴露指标。
      三个外部驱动均通过真实 broker 测试（RabbitMQ 3.13 / Kafka 3.9 / NATS JetStream），见
      `stepby-axum/docs/testing-guide.md` b685 附录与 `src/service/mq_drivers.rs` `#[ignore]` 用例。指标族与动作方向：
      `stepby_mq_events_total{outcome}`（`enqueued` 业务事务已落 outbox / `published` 已投递 /
      `failed` 单次投递失败待重试 / `retry` 已排退避重试 / `dead` 达上限进入死信；任一失败档非零先查
      broker 连通性与 `stepby_mq_dispatch_errors_total`）、`stepby_mq_dispatch_errors_total`
      （dispatcher 轮次级异常计数，上涨先查 DB/Redis 与日志）、`stepby_mq_pending`（当前未投递
      outbox 行数，持续上涨说明消费停摆或 broker 故障）、`stepby_mq_oldest_pending_age_seconds`
      （最老未投递行年龄秒；接近/超过重试窗口即人工介入；`provider=off` 时该族不产生流量）。
      **租户出站能力位 `[features] "mq.outbound"`（b684，默认 `"off"`）**：`provider` 是平台
      总闸，能力位是租户业务事件的第二道开关——`tenant_id = 0` 的平台事件只受 `provider` 约束；
      租户事件（`tenant_id != 0`）须同时满足「平台层 `mq.outbound` 为 on」且「租户所属套餐
      `features` 未显式 off」（套餐缺省跟随平台，`narrowed_by` 语义；租户行不存在 fail-closed
      丢弃，不回落平台层）。**启用顺序**：先 `provider = "redis_stream"`，再把平台
      `mq.outbound = "on"`，需要租户级放行/收窄则在租户套餐 `features` 配 `"mq.outbound"`。
      **切回 off**：关闭 `mq.outbound` 仅停止**新**租户事件入队，已存在 outbox 行仍由
      dispatcher 补投；要完全停投并保留存量行排查，把 `provider` 改回 `"off"`（不建连、不启
      worker，历史行保留在表内供管理面查看/重放）。两项均为 `config.toml` 启动期只读配置，改后重启生效。
      **MQ 管理面与死信重放（b684，平台专属）**：菜单 4220/4221「系统监控 → MQ 监控」
      （`GET /monitor/mq/overview`、`GET /monitor/mq/outbox/list`、`POST /monitor/mq/outbox/replay`，
      权限 `monitor:mq:list` / `monitor:mq:replay`，`monitor:mq:` 在
      `PLATFORM_ONLY_PERM_PREFIXES` 内，租户操作者 403 且路由树剪除；b688 已在真实浏览器 E2E 中
      复核：临时租户管理员侧栏无 MQ 菜单、直达 `/monitor/mq` 落 404 且零 MQ 后端接口请求）。列表/概览 DTO **不含
      payload**；重放仅接受 `dead` 行（批量 1..=100，逐条 `skipped` 幂等），在 30s 共享态写闸内
      单事务逐行 CAS 重置 `status=pending`/`attempts=0`/`next_retry_at`/`lease_*`/`last_error`/
      `published_at` 为空并**保留 `event_id`**，每次真实重置写一条 `sys_audit_change`
      （`table_name=sys_event_outbox`，before/after 仅状态机字段、无 payload），重复提交不再写审计；
      独立敏感限流档位 `/monitor/mq/outbox/replay`（capacity 5，refill 0.05/s）。**死信处置
      runbook**：① `/monitor/mq/overview` 看 `dead` 与 `oldestPendingAgeSeconds`；② 列表筛
      `status=dead` 按 `eventType`/`lastError` 定位根因（broker 连通性、认证或下游拒收）；
      ③ 修复后勾选死信重放并核对逐条结果与 `sys_audit_change`；若 broker 仍不可用，重放后
      `attempts` 归零会按退避再次进入 `dead`，不会丢事件；④ 不确定时直接保留死信行并先修环境。
      **健康探针 `mq`（`[health].external_probes = "basic"`）**：`provider=off` ⇒ `SKIPPED`；
      启用时读 outbox 计数（零出站请求、不读 payload）：`dead > 0` 或最老 pending 年龄超过
      300 秒 ⇒ `DEGRADED`，否则 `UP`；`detail` 仅报 `dead/pending/oldestPendingAgeSeconds` 数字。
      **站内告警指标（b684，`sys_alert_rule.metric`）**：`mq_pending`（pending 行数）、`mq_dead`
      （dead 行数）、`mq_oldest_pending_age_seconds`（最老 pending 秒数），与 `/metrics` 同口径
      （直接读库，重启不清零）；建议规则：`mq_dead >= 1`（静默 5m，死信即告警）、
      `mq_oldest_pending_age_seconds >= 300`（静默 10m，投递停摆/延迟）、`mq_pending >= N`
      （N 取业务峰值积压的 2 倍，防持续堆积）。告警评估走既有每分钟引擎，可在「监控 → 告警规则」
      配置站内信/邮件/WebHook 通知；Prometheus 外部规则可对 `stepby_mq_pending` /
      `stepby_mq_oldest_pending_age_seconds` 配同阈值。
      ⚠ 严格度书面例外：`[events].outbound` 为既有 webhook 契约，非法值仍按历史 fail-safe 回落 `off`
      并 WARN（不改存量部署行为）；`[mq].provider` 是 b682 新契约，非法/未实现值启动拒绝。
      M4 已由 b685 落地（RabbitMQ / Kafka / NATS JetStream 可选 feature），b689 补齐 Kafka TLS/SASL
      （四协议枚举 + PLAIN/SCRAM-SHA-256/512 + CA/mTLS），b690 将三 broker 真实联调固化为
      `scripts/mq_it_ci.sh`（`run|up|test|down`，真实 RabbitMQ 3-alpine / NATS 2-alpine JetStream /
      Kafka 3.9.0 多监听器 KRaft 容器 + 自签证书 + PLAIN/SCRAM 用户，覆盖 5 正向 / 3 负向场景）并接入
      根仓 CI `mq-integration` job（14 job 之一，`release-gate` 阻断项）。回退方式：把 `provider`
      改回 `"off"`（或 `"redis_stream"`）并去掉/保留编译 feature 均可，已存在 outbox 行保留在表内，
      可用 `redis_stream` 或对应外部驱动继续补投或在管理面重放；路线图与剩余边界
      （远端 CI 实跑仍受根仓无 remote 阻塞）见 `docs/optimization/message-queue-roadmap-2026-12-25.md`
      与 b685/b689/b690 报告。
      配置模板见 `stepby-axum/config/config.toml.example` `[mq]` 三段外部驱动配置。
- [ ] **SSO `client_secret` 零停机轮换（SSO D9，本轮由「定案不做」改判为落地）**：
      客户端管理页 每行新增「轮换密钥」与「结束读取期」两个动作
      （`POST` / `DELETE /system/oauth/client/{id}/rotate-secret`，复用 `system:oauth:client:edit` 权限，
      **不新造 perm** ⇒ 不产生假入口）。流程：
      ① 轮换 ⇒ 新密钥**立即生效**、旧密钥摘要进 `previous_client_secret_hash`（**双密钥读取期**），
         明文新密钥**仅响应一次**返回；
      ② RP 换配期间旧密钥仍可通过鉴权（服务端会打 WARN 提示"仍在用旧密钥"，便于收口）；
      ③ 换配完成后「结束读取期」⇒ 旧密钥**立即失效**（幂等）。
      ⚠️ 读取期**只保留一把**旧密钥（连续轮换两次则更早的密钥不再可用）；
      缺省（从未轮换）为 `NULL` = 单密钥，与改造前逐字节等价。
      **替代方案说明**：若 RP 支持双密钥并行配置（多数 SDK 不支持），可跳过读取期直接轮换。
- [ ] **HTTP 状态码约定（P2-33，本轮由「定案跳过」改判为默认关开关）**：
      `[server].http_status_convention = "legacy" | "restful"`。
      - `legacy`（**默认 = 现状**）：已知业务码映射同名真实 HTTP 状态，**未归类业务码回落 200**
        （`body.code` 才是权威业务码）；
      - `restful`：业务失败**绝不返回 200** —— 标准域（400..=599）取该状态，2xx 取 200，
        其余自定义业务码（如 TOTP `1003`）按 `400` 归类。
      ⚠️ 两档**只在未归类业务码**上分叉（已知码完全一致）；若你的网关/监控想直接按 HTTP 状态码
      告警，选 `restful`；若要与 `spec.md`「HTTP 状态码统一 200」逐字对齐或兼容既有前端习惯，
      保持默认 `legacy`。非法值**回落 `legacy` 并打 WARN**（不拒绝启动）。
      前端 `request.ts` 的成功/失败两个分支均已识别 `body.code`（含 1003），切换不会断链。
- [ ] **Passkey / WebAuthn 上线核对（能力位 `auth.webauthn`，默认 `off`）**：
      - **信任锚（配错即认证恒失败）**：`[webauthn].rp_id`（**域名后缀，不含 scheme/端口**，如 `example.com`）
        与 `[webauthn].origin`（**含 scheme**，如 `https://example.com`）必须与用户实际访问的来源一致。
        二者留空时由 `[server].cors_origins` **首个来源推导兜底**，且推导用的是"末两段标签"的保守启发式
        （多级公共后缀如 `a.example.co.uk` 不精确）⇒ **生产必须显式配置**。
      - **必须 HTTPS**（`http://localhost` 例外，仅开发/内网）：WebAuthn 要求安全上下文，否则
        `navigator.credentials` 不可用（前端已做支持性检测并隐藏入口）。
      - **多租户 / 多域注意**：默认只有**单一主入口**（`rp_id` + `origin`）；b671 起可用
        `[[webauthn.bindings]]`（或 `WEBAUTHN_BINDINGS` JSON 数组）追加**多个信任入口**（多 origin /
        多 rp_id）——每条 `origin` 与 `rp_id` 成对校验（`rp_id` 必须等于 origin host 或是其子域），
        开始阶段按浏览器 `Origin` 头选择入口的 `rp.id`、完成阶段按 `clientDataJSON.origin` 匹配入口并
        校验该入口的 rpIdHash；任一非法项/同 origin 绑定不同 rp_id/超过 32 条 ⇒ 整体 503（fail-closed）。
        若租户使用**自定义域名**（`[features] tenant.domain_self_service`），需把该域名加入
        `bindings`（并保证 `rp_id` 与域名的后缀关系），否则该域名下 passkey 不可用；浏览器按 rp_id 隔离
        凭据，使用独立 `rp_id` 的域名下需重新绑定。
      - **登录路径语义**：passkey 是持有 + 用户验证的强因素，但若用户另启 TOTP（b478），
        `login/finish` 仍须同时通过 TOTP 第二因素（`verify_totp_for_webauthn_login`，与密码登录同源）；
        密码登录路径的 TOTP 二次验证不受影响。登录两阶段端点（`/login/webauthn/*`）已挂**限流**；
        对"用户不存在 / 无凭据"返回与密码登录失败**同形**的通用错误（**防用户名枚举**）。
      - **依赖说明（可替换）**：本能力用 **`passkey-server` 0.1.4（纯 Rust，MIT）** 实现——刻意**不**引入
        `webauthn-rs`（其 `webauthn-rs-core` 硬依赖**原生 OpenSSL**，会破坏本仓"无原生 TLS/加密依赖"的构建姿态，
        且本机无 OpenSSL 无法本地验证）。服务层已把库调用收敛在 `webauthn_service` 内，
        **后续若要换库（含 `webauthn-rs`）只需改该文件**，不必动 handler/router/前端契约。
      - 关闭态（默认）⇒ 全部端点 **404**（"能力不存在"），前端登录页入口按浏览器支持性检测隐藏。
- [ ] **SIEM 安全日志导出上线核对（`[siem]` 段，b672，默认 `off`）**：
      - `mode = "off"`（默认）⇒ 不启动 worker、不读 `sys_audit_change`/`sys_logininfor`/`sys_oper_log`、
        不建任何连接、不发一个字节（关闭态即安全态）；`mode = "syslog"` 开启后其余字段全部严格校验，
        枚举/地址/区间任一非法 ⇒ **启动直接拒绝**（不静默回落）。
      - 接收端契约：RFC5424 syslog 头 + 每事件一行换行分帧；`format = "json"`（默认）或 `"cef"`
        （`msg=` 携带完整 JSON）；每条事件带稳定 `eventId`（`<table>:<id>`）与 UTC RFC3339 `occurredAt`，
        SIEM 侧按 `eventId` 去重即可幂等（投递语义 at-least-once）。
      - 首次启用默认 `initial_position = "tail"`（只记录当前最新位置，不导出存量）；需要回填历史改
        `"head"` 并按 `batch_size` 限速。游标持久化在共享态存储
        `siem_export:cursor:<source>:<租户过滤签名>`（无 TTL），游标损坏/读取失败 fail-closed 报错跳过本轮，
        不会按"无游标"误判（避免 tail 漏导 / head 重放）。
      - `payload_mode = "summary"`（默认）不导出 `before_data`/`after_data`/`oper_param`/`json_result`
        等原文；确认合规需要完整快照时才显式改 `"full"`（仍受 `max_message_bytes` 逐级截断并标
        `truncated:true`，报文始终合法 JSON 且不跨行）。
      - `protocol = "tls"`（默认）复用 `[egress_tls]` 三档信任策略（`system`/`custom_ca`/`mtls`），
        主机名按 `ServerName` 严格校验；`tcp` 仅限内网受控链路。多实例部署由 `ClusterLock` 整轮互斥，
        出站指标见 `stepby_outbound_requests_total{component="siem"}` / `stepby_outbound_duration_seconds{component="siem"}`。
      - 多租户：`tenant_ids = []`（默认）导出全部租户并带 `tenantId`；非空最多 64 个非负 ID，只导列出租户；
        改过滤后游标键随签名变化（不沿用旧过滤位置）。配置在 `config.toml` 启动只读（改后需重启），
        无租户可写的开启入口、无入站 API 与前端页面。
- [ ] **出站 webhook 熔断（`[resilience].outbound_breaker`，本轮新增，默认 `off` = 现状）**：
      作用于 `[acme]` 与 `[events]` 共用的出站推送（fire-and-forget POST）。目标端点下线时，
      改造前**每一个事件**都会重新发一次请求 + 一条 WARN；打开熔断后同一目标 URL **连续失败达
      `failure_threshold`（默认 5）次**即"打开" ⇒ `cooldown_secs`（默认 60）内**直接跳过发送**，
      到期放行**一次探测**（半开），探测成功即恢复（连续失败计数清零），失败则重新计时。
      ⚠️ 熔断是**进程内**状态（多副本各自独立判定），只决定"是否发出/记账"，
      **不影响业务结果**（推送本就是 fire-and-forget）。
      ⚠️ 状态迁移打 WARN（打开 / 恢复，URL **只记 host** 脱敏），跳过发送打 DEBUG（避免日志风暴）。
      ⚠️ 非法 `outbound_breaker` 取值回落 `off` 并打 WARN（fail-safe，不拒绝启动）；
      `failure_threshold` 夹在 `1..=1000`、`cooldown_secs` 夹在 `1..=86400`。
      **建议**：接收端有 SLA 时打开；纯人工排查阶段可保持 `off`（日志噪声更易定位）。
      见 `config/config.toml.example` 的 `[resilience]` 段。

### 7.2 能力位矩阵（能力 × 默认值 × 风险 × 开启前置）

> 项目定位：**开源中后台管理系统，能力「大而全」，让使用者自己选择或配置**。
> 高危能力**默认关闭**（关闭态 = 迁移前行为 = 现状），按需**显式开启**。
> 单一事实源：**零依赖共享 crate `stepby-axum/governance`**（`FEATURES` / `CONFIGS`）——
> 由 `stepby-axum`（lib）与 `migration` **共同依赖同一份数据**。此前 `migration` crate 无法依赖
> lib，只能保留一份「同值本地副本」并靠注释约束「修改时必须两处同步」，属结构性漂移风险
> （2026-09-26 的治理静默失效事故即同类形态），现已从物理上消除复制路径。
> 能力位 → 解锁的平台专属权限白名单内联在 `governance::Item::unlocked`（逐条枚举，禁止前缀通配）。

**三层开关（缺任一层均不生效）**：

| 层 | 位置 | 语义 |
|---|---|---|
| ① 平台 | `config.toml` 的 `[features]` 段 | 本实例**能开什么**（天花板） |
| ② 套餐 | `sys_tenant_package.features`（JSON） | 该套餐**能开什么**；**只能收窄平台层**，反向抬高无效 |
| ③ 角色 | `sys_role_menu` + 授权门禁 | 这个人**能用什么** |

> ⚠️ 只在菜单层放开会产生「菜单可见但请求 403」的**假入口**。因此②必须与③联动：
> 套餐开启能力位后，平台专属权限才"可授予"；关闭时**保存即收敛**（回收已下放的菜单授权）。

| 能力位 | 默认值 | 可选模式 | 风险 | 开启前置（缺一不可） |
|---|---|---|---|---|
| `ai.copilot` | `off` | `off` / `on` | **高（数据面）**：开放 AI 助手（NL2SQL）——自然语言生成 SQL 查询业务数据。**多重护栏缺一不可**：① 平台层 `[ai].enabled`（默认 `false`，off 时 `/ai/*` 全部 403）；② SQL 守卫（`ai/sql_guard`：仅 SELECT / 单语句 / 注释剥离 / 表白名单 `[ai].allowed_tables`（默认 10 表，不含 `sys_config`/`sys_tenant`，b698 收紧）/ 关键字与危险函数黑名单）；③ **租户隔离强制**——非平台调用者的 SQL 必须含 `tenant_id = {tid}`（提示词强制 + 守卫兜底校验，v4.1-A3）；④ 行数上限（守卫注入 `LIMIT`，`[ai].max_rows`）；⑤ **S1 敏感列防护**（`ai/policy` 单一清单：`password`/`token`/`secret`/`config_value`/`oper_param` 等从 schema 剔除、守卫拒绝显式引用与通配、结果列名兜底剔除）；⑥ **M2 字段级权限隐藏列**（`sys_user.phonenumber/email` 按当前角色隐藏列从 schema/守卫/结果三层生效，按引用表隔离不误伤同名普通列）；⑦ **S3 软删过滤**（含 `del_flag` 的表在 `exec_sql` 注入 `COALESCE(alias.del_flag, '0') = '0'`，历史展示 SQL 不固化）；⑧ **S2 DP-01 行级数据权限**（当前调用者角色 `data_scope` 对 `sys_user`/`sys_dept`/`sys_role` 同管理面口径 + `sys_data_rule` 规则按表 OR 合并、AND 注入，读失败/非法 custom_sql fail-closed）。PAT 会话一律 403（B2）；LLM 密钥经 `AI_API_KEY` 环境变量注入；R6-U 语义层四项（术语/示例/模板/字典映射）存独立表 `ai_semantic_config`（固定 `id=1` 单行 TEXT，不占 `sys_config.config_value` 的 `varchar(255)`），仅管理端 `/system/aiConfig` 读写并在 chat 时热注入，空串默认关闭零行为变化，强制安全规则始终在补充块之前且守卫失败后至多重写一次 | ① `[ai].enabled = true` 且 `[ai].base_url` / `api_key` / `model` 配置齐备（OpenAI 兼容协议：OpenAI / DeepSeek / Ollama /v1 / vLLM）；② `[features]` 置 `on`；③ 套餐 `features` 置 `on`；④ 授予角色菜单 4100（perms `ai:chat`）；⑤（可选）为受限角色配置 `data_scope` 与 `sys_data_rule` 行级规则、字段级权限隐藏列，白名单加回敏感表也无法绕过 S1/M2 护栏。off / 未配置 ⇒ 403 + 明确降级提示（不暴露内部错误） |
| `tenant.domain_self_service` | `off` | `off` / `full` | 中：租户可自助增删**本租户**域名。服务层按 `tenant_id` 收窄（`DomainScope`），且租户**只能新增自定义域名**（需 DNS TXT 验证）——子域名是平台分配的免验证类型，放给租户等于允许其无验证占用任意主机名（host→tid 劫持），故服务层显式拒绝 | ① `[features]` 置 `full`；② 套餐 `features` 置 `full`；③ 授予租户管理员角色域名菜单（`3900-3904`，平台开启后由启动治理自动回填给 role_id=2 作新建租户模板） |
| `backup.visibility` | `off` | `off` / `view_only` / `full` | 中：租户可读**本租户**的租户数据包（`backup_type='tenant_export'`）列表/详情；`full` 追加**下载**。**恒不含**创建整库备份、恢复（覆盖现库）、删除 | ① `[features]` 非 `off`；② 套餐 `features` 非 `off`；③ **分档解锁**——`view_only` ⇒ 仅 `system:backup:list` / `:query`（菜单 3625 只读面）；`full` ⇒ 追加 `system:backup:download`。服务层行级收窄 `backup_type='tenant_export' AND tenant_id=自己`；请求层 `TENANT_VISIBLE_ROUTES` 按档位放行（`full` 才放行 `/system/backup/download/`） |
| `backup.tenant_self_export` | `off` | `off` / `on` | 中：租户可把**本租户**数据包导出为 JSON（`POST /system/backup/self-export`，**无租户参数** ⇒ 不存在传他租户 id 的越权面） | ① `[features]` 置 `on`；② 套餐 `features` 置 `on`；③ 授予租户角色 `system:backup:export`（菜单 3626）。**平台代导出** `POST /system/backup/tenant-export/{tenantId}` 仍平台专属（能力位不放行该路径） |
| `nav.l3` | `off` | `off` / `view_only` / `full` | 低：租户自建导航**仅视图层重组**（换父 / 排序 / 显隐），不新增 component/perms/节点；加载期钳制 `L3 ⊆ L2 ∩ 角色授权`（只对**已在钳制后菜单树上**的节点生效，`ref_menu_id` 不在树上 ⇒ 整行忽略） | ① `[features]` 非 `off`；② 套餐 `features` 非 `off`；③ **分档解锁**——`view_only` ⇒ 仅 `system:tenantMenu:list`（菜单 3627，只读页）；`full` ⇒ 追加 `system:tenantMenu:add/edit/remove`（菜单 3628-3630）。服务层 `NavScope::allows_write()` 按同档位守卫（`view_only` 下写请求一律 403），故不产生"菜单可见但请求 403"的假入口 |
| `privacy.user_erasure` | `off` | `off` / `precheck` / `full` | **高（不可逆）**：把租户用户的 PII 置换为匿名占位、释放全局唯一登录键、清空密码并停用 + 软删，同时即时吊销其全部会话 / PAT / SSO 令牌。**审计留痕保留**（不物理删除审计）。**仅平台管理员**（`tid=0`）可触发；目标若属平台租户（`tenant_id=0`）或超管（`user_id=1`）一律拒绝 | ① `[features]` 非 `off`（本能力位**不**向租户解锁任何 perm ⇒ 租户侧无入口，也不需要套餐位）；② **档位即能力**——`precheck` ⇒ 仅只读预检端点可用（`GET /system/user/{userId}/anonymize/precheck`），执行端点返回 **404**；`full` ⇒ 执行端点（`POST …/anonymize`）可用。两条路由复用既有 `system:user:remove` 权限（**不新造 perm**，避免假入口）；前端入口按 `getInfo` 下发的 `showUserErasure` 显示（服务端单点判定，非平台/关闭态**不下发入口**） |
| `auth.webauthn` | `off` | `off` / `on` | **高**：开放 **Passkey（WebAuthn/FIDO2）** 注册与**无密码登录**。开启后：已登录用户可在个人中心「通行密钥」绑定/查看/删除凭据；登录页出现「使用通行密钥登录」（免密码；passkey 本身即"持有 + 用户验证"的强多因子，故该路径**不再**要求 TOTP 二次验证）。凭据按用户实名绑定（`sys_user_credential`）；`credential_id` 为**认证面全局唯一键**（登录前无法解析租户）；越权删除 0 行 ⇒ **404**；登录两阶段端点挂**限流** | ① `[features]` 置 `on`（登录面能力，**不**向租户解锁任何 perm）；② **必须显式配置 `[webauthn].rp_id` 与 `.origin`**（WebAuthn 的**信任锚**，配错 ⇒ 认证恒失败；留空时从 `[server].cors_origins` 首个来源推导兜底，**多域名/多租户场景必须显式配置**）；③ **必须 HTTPS**（`http://localhost` 例外，仅开发/内网）；④ off ⇒ 全部端点 **404**（"能力不存在"语义，与 `[sso].introspection_enabled` 同口径） |
| `role.field_perm` | `off` | `off` / `on` | 中：**字段级权限**——按角色隐藏用户列表的敏感列（首期白名单 `sys_user`: phonenumber / email）。**三层开关缺一不可**：① 平台 `sys_config` 键 `sys.fieldPerm.enabled`（热加载，默认 `false`）；② 套餐能力位（`governance` FEATURES `role.field_perm`）；③ 角色授权矩阵（`sys_role_field_perm`，角色管理页「字段权限」按钮 4120/4121 配置）。管理员（user_id=1 / 平台超管角色）恒不受限；隐藏优先于 PII 掩码叠加；**关闭态零行为变化**（可证伪单测锁定）。矩阵读写 API 关闭态一律 403 + `error.fieldperm.disabled`；列表动态隐藏由 `GET /system/user/field-hidden`（仅登录，fail-safe 恒空）驱动 | ① `sys_config` 置 `sys.fieldPerm.enabled=true`（参数设置页热加载即生效）；② 套餐 `features` 置 `on`；③ 授予角色菜单 4120（读）/4121（写）；④ 在角色管理对目标角色勾选隐藏字段 |
| `webhook.events` | `on` | `on` | 低：**webhook 事件目录与订阅收敛**（m20261003_000002/000004）——`sys_webhook_event` 目录（16 种子）+ `subscribed_events` 订阅（NULL/空=全部）+ test-send 真实发送 + 存量 `event_types` 逗号口径自动转换。**租户硬隔离**：事件仅投递同租户 hook（`filter_groups_by_tenant` 单一口径，dispatch/emit 两链一致，2026-10-04 修复跨租户泄漏）。关闭语义：停用对应 hook 即可（事件目录本身只读无风险） | 无需开启（默认随 m20261003_000002/4 迁移就绪）；使用前置：系统工具→回调配置创建 hook 并勾选订阅事件；test-send 验证连通性 |
| `openapi.ak_sk` | `off`（未创建即无暴露面） | 按 PAT 逐个开通 | 中：**AK/SK 签名开放 API**——创建 PAT 时勾选 `withAk` 生成 access_key/secret_key（SK 信封加密存储，明文仅创建/轮换响应返回一次）；`/open/v1/*` 端点走 `X-CA-*` HMAC-SHA256 签名 + nonce 防重放 + 时间戳 ±300s 窗口；轮换/吊销走 `/system/pat/{id}/rotate-ak\|revoke-ak`（敏感操作独立限流 10 次/小时/用户，fail-closed）。PAT Bearer 一律禁止操作 AK（防令牌自签扩权）。组件自带 Prometheus 指标（`ak_*`） | ① 个人中心→API 令牌→新建令牌勾选「同时开通 AK/SK」；② 生产必须配置 `CONFIG_ENC_KEY`（未配置时 SK 明文落库——迁移期行为，与 oauth client_secret 同策略）；③ 客户端按签名规范调用（示例见 `middleware/ak_sign.rs` 模块注释与 `tests/e2e/main.mjs` feature 79） |
| `audit.change`（变更留痕） | `on`（自动） | — | 低：**数据变更留痕审计**（m20261003_000001）——user/role/config/web_hook 等核心写路径在事务内自动记录前后快照 + 字段 diff（敏感列 `***` 打码）；`sys_oper_log.chain_hash` HMAC-SHA256 防篡改链 + `GET /monitor/operlog/verify-chain` 完整性校验。无开关（审计增强，关闭态即"无留痕"的旧行为） | 无需开启；使用前置：授予角色菜单 4000（`system:audit-change:*`，日志管理目录下「变更留痕」页） |
| `口令有效期 + 强改密闸门`（sys_config 热键对，**非** `[features]` 能力位） | `pwdExpireDays=0` / `pwdChangeGate=off`（= 迁移前现状） | `pwdExpireDays`：0 / 1..3650；`pwdChangeGate`：`off` / `deny_write` / `deny_all` | 中：开启后处于"必须改密"状态的账号会被**服务端**拒绝访问业务接口。判据链三段：① `sys.user.pwdExpireDays>0` 且 `sys_user.pwd_update_time` 距今满 N 天 ⇒ `isPasswordExpired=true`（该列为 NULL = 口令由 OAuth/SCIM 随机生成、无人可知 ⇒ 恒不过期，否则用户无法自助解除 = 永久死锁）；② `sys.user.forceFirstLoginChangePwd=true` 是**总闸**（不开则只报事实、不强制）；③ `pwdChangeGate` 决定是否拦、拦多宽（`deny_write` 只拦 POST/PUT/DELETE，`deny_all` 除白名单外全拦）。白名单**复用** `middleware/permission.rs::is_login_only_path`（不抄第二份清单）⇒ 改密出口 `PUT /system/user/profile/updatePwd`、`/getInfo`、`/getRouters`、`/logout` 恒可达。档位/开关读取失败回落 off（不拦人）；口令姿态查库失败 fail-closed（开启闸门后"查不到这个人"不能当放行） | ① 参数设置页置 `sys.user.pwdExpireDays`（热生效）；② 置 `sys.user.forceFirstLoginChangePwd=true`；③ **先让管理员本人脱离"初始口令未改"状态**（迁移会把 admin 标为 `must_change_pwd='1'` 且口令年龄按建号时间回填，直接开 `deny_*` 会把开闸的人自己关在门外——恢复配置的写请求也会 403）；④ 建议先 `deny_write` 观察影响面再收紧 `deny_all`；⑤ 判据：`integration_tests/pwd_expiry.rs`（7 条，含被拦→改密→重登→放行闭环）+ `initialize::tests::pwd_expire_policy_backfill_tests`（5 条，含"改名撞唯一键打死启动"回归锁）+ `deep-e2e` M91（14 条默认态契约） |
| `scim`（IdP 用户/组供给，config.toml `[scim]` 段 + 环境变量） | `enabled=false`（= 无暴露面） | `off` / `on`（bool，启动只读，改后需重启） | **高**：开启后 IdP 可用 Bearer 凭据**创建/更新/删除账号与组**（`/scim/v2/Users`、`/scim/v2/Groups`），属"外部系统直接改用户面"的能力，且落在 `router/public.rs` 的**免用户鉴权**通道上。**关闭态语义**：路由照常注册，但 `handler/scim_handler.rs::check_access` 在**校验凭据之前**短路成 `404 + 空 JSON 体`——不给"带对凭据就换一个响应"的探测 oracle。**开启前置（fail-closed）**：`SCIM_ENABLED=true` 时 `validate_secrets` 要求 `SCIM_BEARER_TOKEN` 非空且 ≥32 字符，否则**拒绝启动**（而不是"开了但任何人都能调"）；凭据比对走 `token_hash` + `constant_time_eq`；`SCIM_TENANT_ID` 决定供给出的用户/组归属哪个租户（0 = 平台层全局供给），读路径按该租户过滤 ⇒ 多租户边界由入参决定而非由调用方声明。**凭据一律只走环境变量**，`config.toml.example` 里只写 `enabled` 与说明、不写生效的凭据行 | ① 无菜单面（服务器对服务器通道，不给人类点）② 无用户入口 ③ 无前端布场（判据：`scim.enabled` 只在服务端消费）⑤ 无缓存面（凭据变更需重启）⑥ `[scim]` 段与三个环境变量已进 `config.toml.example`，并由 `config_parity_scan.py` 的**段级腿**常驻对账（b84 实测：模板原先一个 `[scim]` 都没有）⑦ `integration_tests::scim` / `scim_groups` 既有用例面 ⇒ 默认关（b84 起模板段补齐、启动校验显式化；开启需运维显式注入凭据） |
| `alertmanager` 入站 receiver（`[alertmanager]` 段 + 环境变量，b662/b663） | `enabled=false`（= 无暴露面） | `off` / `on`（bool，启动只读，改后需重启） | **中**：开启后 Prometheus Alertmanager 可用独立 Bearer 调用 `POST /public/alertmanager/webhook`，经可配路由模板（receiver/status/severity/alertname）复用平台消息模板/渠道投递告警与恢复通知。**多路由（b663）**：`[[alertmanager.routes]]` 非空时按声明顺序逐告警取首条命中（最多 32 条，忽略单条 legacy `route`）；为空时回落 `[alertmanager.route]`。命中路由引用的模板/渠道/收件人不可用返回 503 且不回落到后续通配路由（不静默改道）。外部 annotations 是不可信输入（字段数量/长度校验 + HTML 转义）。**关闭态**：在凭据校验前直接 404 不暴露存在性；**开启前置（fail-closed）**：`ALERTMANAGER_ENABLED=true` 时 `ALERTMANAGER_BEARER_TOKEN` 必须 ≥32 字节（仅环境变量注入，刻意不落配置文件），生效路由 `status` 仅 `firing`、`resolved`、`any`，`alertname` 非空且 ≤128 字符（或 `*`），`max_alerts` 1..=1000，`dedup_ttl_secs` ≤86400（0=关闭去重），否则拒绝启动。去重走 SharedStore `set_nx_ex`（键含 receiver、fingerprint、status、channel、template），存储失败 fail-closed 503；发送失败但已落 status='2' 重试日志时保留去重键交由内部重试链兜底，仅发送日志落库失败才删键并 503 | ① 无菜单面（服务器对服务器通道）② 无用户入口 ③ 无前端布场 ④ 路由模板：多路由 `[[alertmanager.routes]]` 或 legacy `[alertmanager.route]`（默认 site + `alertmanager_alert`、`alertmanager_recovered` 种子模板）⑤ 无缓存面（配置启动只读）⑥ `[alertmanager]`、`[[alertmanager.routes]]`、`[alertmanager.route]` 与 `ALERTMANAGER_*` 已进 `config.toml.example` 并由 `config_parity_scan.py` 对账 ⑦ 指标 `stepby_alertmanager_webhook_events_total{outcome}` 固定枚举口径（见 §7 指标说明），默认关 |
| `tool.reportBoard`（报表看板） | `on` | — | 低：**配置化只读报表**（v1，表单配置非拖拽）——个人看板（`sys_report_board`，仅本人可见）+ 图表卡片（line/bar/pie）+ **数据源白名单**（login_trend / login_fail_trend / user_growth / online_count / today_anomaly_ips / msg_delivery，每源独立聚合函数，杜绝任意 SQL/URL 注入面） | 无需开启；使用前置：授予角色菜单 4130（`tool:reportBoard:list`）/4131（`tool:reportBoard:save`）；数据源白名单扩展需后端 `SOURCES` 登记并实现独立聚合函数 |
| `pat.max_per_user` | `50`（env 可覆盖） | 数值 | 低（守卫）：每用户有效 PAT 数上限（超限 400 `error.pat.count_exceeded`）。启动只读（`[pat]` 段），`PAT_MAX_PER_USER` 环境变量可覆盖（须 > 0）；生产建议 20-30 收紧，CI/E2E 用 env 放宽 | 无前置；调整后重启生效（启动时只读配置，C7 口径） |

**`nav.l3` 的档位语义与回退规则（批次 3，`sys_tenant_nav_service` + `auth_service::apply_l3_overrides`）**：

- **档位**：`off`（默认）⇒ 租户操作者访问 5 个 L3 端点一律 **403**（关闭态即现状）；`view_only` ⇒ 仅 `list` / `options`；`full` ⇒ 可读写。平台操作者（`tid=0`）恒可读写全部租户（不受能力位影响，与域名链路同口径）。
- **硬边界（写入时校验）**：`ref_menu_id` 必须存在、`menu_type ∈ {M,C}`、`status='0'`、`perms` 非平台专属前缀、且 ⊆ 套餐白名单（L2）；同租户不得重复挂载；`parent_id` 只能为 0 或本租户另一 L3 行；删除前必须无子节点。
- **加载期回退（保守，宁可不动也不产出畸形导航）**：父级 L3 行不存在 / 其引用节点不在钳制后的树上 / 自父 / 成环 / 深度 > 64 ⇒ 该行**整体忽略**（不移动、不改序、不改显隐），节点留在平台默认位置；L3 行 `status='1'`（停用）同理。
- **`visible='1'` 口径**：落到既有 `menu_to_router` 的 `hidden: status == "1"`，前端渲染无需改动。

**`backup.visibility` 的档位语义与**升级注意（MT-7，批次 A）**：

- **档位**：`off`（默认）⇒ 租户操作者访问 `/system/backup/*` 一律 **403**（关闭态即现状）；`view_only` ⇒ 仅 `list` / 纯数字详情（`GET /system/backup/{backupId}`）；`full` ⇒ 追加下载（`GET /system/backup/download/{backupId}`）。
- **写面恒不可达**：创建备份 / 恢复（覆盖现库）/ 删除**不属任何档位**，即使 `full` 也保持平台专属（`platform_only_guard`）。原因：恢复会覆盖现库，属平台级破坏性操作，下放给租户无安全边界可守。
- **⚠️ 旧键改名（升级必读）**：批次 2 的键名 `backup.readonly_visible`（单档 `off | on`）已在批次 A **更名为 `backup.visibility`**（`off | view_only | full`）。升级时请把 `[features]` 段中的旧键改为新键：旧 `on` ⇒ 新 `view_only`（**保守默认**：不自动升级为可下载）。
  未改名的**旧键会被忽略**（未知 key 不生效）⇒ 表现为「能力位静默回落 off」。启动日志的能力位姿态行（有开启项打 WARN 并列出 `key=mode`）可用于核对是否漏改。
- **档位比较口径**：请求层守卫与启动治理共用 `common::features::mode_reaches(current, required)` 单一事实源（`off < view_only < full`；同档位视为达到），避免"两处各写一套比较"产生的口径漂移。

**能力位的两个"启动治理"动作（`ensure_tenant_role_menu_governance`，每次启动幂等执行）**：

| 动作 | 触发 | 行为 |
|---|---|---|
| ① **剔除** | perms 命中 `PLATFORM_ONLY_PERM_PREFIXES` **且不在**解锁清单内 | 从 role_id=2 与全部非平台租户角色移除这些菜单授权（防"菜单可见但请求 403"的假入口） |
| ①' **回填** | perms **在**解锁清单内 | 重新授予 **role_id=2**（新建租户默认管理员角色的菜单模板），使开启能力位后新建租户自动获得自助页面；**不回填存量租户角色**（避免静默扩权，存量租户按需授予） |

> ⚠️ 两者必须**严格对称**：只有剔除没有回填 ⇒ 能力位每次重启后"授权被收回"；只有回填没有剔除 ⇒ 关闭能力位后假入口残留。
>
> ⚠️ 判定粒度是 **perms 粒度 + 档位阈值**（不是前缀粒度、也不是裸 `is_on`）——清单单一事实源
> `common::features::{unlocked_capability_perms, perms_not_in_clause}`，数据源 `governance::Item::unlocked`
> （`(所需最低档位, perms 清单)` 列表；单测 `test_unlocked_perms_are_perm_granular`
> 锁死"部分解锁前缀不得整前缀放开"，`test_unlocked_perms_respect_mode_threshold` 锁死"档位不足不得解锁"）。
> 原因（perms 粒度）：`system:backup:` 是**部分解锁**前缀（只读 3 条 + 导出 1 条可下放），
> 若按前缀粒度"整前缀免剔 + 整前缀回填"，会把创建备份 / 恢复（**覆盖现库**）/ 删除的菜单
> 一并授予 role_id=2，重造"菜单可见但请求一律 403"的假入口。
> 原因（档位阈值）：三态能力位（`nav.l3 = off | view_only | full`）的只读面与写面必须**分别解锁**，
> 否则 `view_only` 下会把 add/edit/remove 按钮菜单一并授予 role_id=2。
> 默认（能力位全 `off`）时解锁清单为空 ⇒ 剔除清单 = 全量 ⇒ 与改造前逐条等价。

**相关展示层开关（`[ui]` 段，非能力位）**

展示层策略同样按"提供开关"准则做成可配置项；它**不构成服务端安全边界**（数据面隔离始终由服务层 `tenant_scope` 承担），默认值 = 现状。

| 配置项 | 默认值 | 可选模式 | 语义 | 开启影响 |
|---|---|---|---|---|
| `[ui].show_tenant_column` | `auto` | `auto` / `always` / `never` | 业务列表页是否显示「所属租户」归属列。`auto` = **仅平台操作者（`tid=0`）可见**（= 历史行为，即 F-6 原定案"业务页不加"）；`always` = 平台与租户均可见；`never` = 一律隐藏 | `always` 下租户用户也会看到自己的租户号/「平台」标签（其可见数据仍只有本租户，不产生越权）；非法取值回落 `auto` 并告警 |
| `[ui].tenant_filter` | `off` | `off` / `platform` / `always` | 业务列表页「按租户筛选」入口的**可见范围**。`off` = 不提供入口（= 历史行为）；`platform` = 仅平台操作者（`tid=0`）可见；`always` = 平台与租户均可见 | 租户传自己的租户号 = 结果不变；传他人租户号 = **空集**（显式 `tenantId` 与行级 `tenant_scope` **相与**，只收窄不放宽 ⇒ 不构成安全边界）；非法取值回落 `off` 并告警 |

- 判定口径只有一处：服务端在 `getInfo` 时按上表算出布尔（`GetInfoVo.show_tenant_column` 与
  `show_tenant_filter`）下发，前端组件 `TenantColumn` / `TenantFilter` 只消费该布尔，不做二次推断。
- 已接入页面：操作日志、登录日志、前端错误日志、用户管理（两者接入的页面一致）。

**风控 / 上传扫描集成点（`[risk_control]` / `[upload_scan]` 段）**

同属准则⑥（原判"不进本仓"改为"提供集成点/开关"）：本仓**不内置杀毒引擎与风控数据源**，
只提供开关 + 判定内核 + 审计留痕，全部默认 `off`（= 现状，与改造前逐字节等价）。

| 配置项 | 默认值 | 可选模式 | 语义 | 开启影响 |
|---|---|---|---|---|
| `[risk_control].login_ua_filter` | `off` | `off` / `block` / `strict` | 登录面工具型 UA 处置：`block` = 命中 `login_ua_blocklist`（留空则内置 9 条命令行/抓取工具特征）即 403 + 写失败登录日志，**空 UA 放行**；`strict` = 在 `block` 基础上额外拒绝空 UA | UA 是**弱信号**（可伪造），本档位只挡批量脚本的"顺手尝试"，**不是安全边界**；改个 header 即可绕过。三条登录链路（密码 / WebAuthn / OAuth）共用同一判据 |
| `[risk_control].login_ua_blocklist` | `[]` | 字符串数组 | 自定义特征（**大小写无关子串**）；留空用内置清单 | 若收录 `node` / `axios` / `okhttp` 等合法 SDK 也在用的标识，会误伤使用者自己的服务端集成 |
| `[risk_control].login_geo_alert` | `off` | `off` / `alert` | 与**本租户内**同用户名最近一次**成功**登录的归属地做**粗粒度（国家 + 省份）**比对，不同 ⇒ 打 WARN + 把对比结果写进本次成功登录日志的 `msg`（可审计） | 只告警**不拦截**（IP 库受 VPN / 运营商出口 / 移动网络影响，拦截会把用户锁在门外）；`alert` 档每次成功登录多 1 次单行只读查询；城市/ISP 漂移不会告警 |
| `[risk_control].login_risk_mode` | `off` | `off` / `monitor` / `enforce` | 登录风险自适应认证（b673）：按历史登录行为评分（近期失败 8/次封顶 5 次、IP 变化 20、浏览器 15、OS 10、粗粒度异地 25、异常时段 10，总分封顶 100）。`monitor` 达阈值只打 WARN + 成功登录日志写 `score=/factors=`；`enforce` 达阈值时，密码单因素且未通过 TOTP 的登录返回 403 + 失败登录日志，已通过 TOTP / Passkey / OAuth 强认证放行并留痕 | 开启 `enforce` 前务必让目标用户先在可信环境完成 TOTP 绑定；`off` 档不查历史登录、不评分、零行为变更；三条登录链路（密码 / WebAuthn / OAuth）统一接线，仅密码单因素会被拒绝；历史登录查询失败按不评分降级并打 WARN（不阻断登录） |
| `[risk_control].login_risk_threshold` | `50` | `1..=100`（越界钳制） | 风险评分触发阈值：达到或超过该分值才留痕/要求二次认证 | 阈值越低误报越多；配置 0 会被钳到 1，避免"所有登录都触发" |
| `[risk_control].login_risk_window_minutes` | `30` | `1..=1440`（越界钳制） | 统计本租户内同用户名失败登录次数的回看窗口（分钟） | 窗口越大越容易把历史失败计入当前风险；仅 `login_risk_mode != off` 时查询 `sys_logininfor` |
| `[upload_scan].mode` | `off` | `off` / `http` | `http` = 把上传文件字节 POST 给 `url` 声明的扫描端点，按响应 `{"clean":bool}` 判定是否放行 | 上传主链路**新增一次外部 HTTP 往返**（超时见 `timeout_secs`，默认 10s）；`off` 档**零出站**（不校验地址、不建 HTTP 客户端） |
| `[upload_scan].url` / `[upload_scan].token` | `""` / `""` | HTTP(S) URL / Bearer 令牌 | 扫描端点；地址经 `common::ssrf` 静态 + 动态双重校验 | 指向内网 / 环回 / 链路本地 / 云元数据地址会被判为"扫描器不可用"，**不是**静默放行 |
| `[upload_scan].fail_closed` | `true` | `true` / `false` | 扫描器不可用（地址非法 / DNS 被拒 / 连接失败 / 超时 / 非 2xx / 响应不合约）时：`true` = **503 拒绝上传**；`false` = 记 WARN 后放行 | 默认 **fail-closed**：开启扫描即表示"把它当上传闸门"，若它挂了还放行，则"一挂 = 等同于没扫描"。确需降级放行的部署显式置 `false`（风险自负） |

- 扫描生效的上传入口 **3 处**（均在**落盘之前**）：`/common/upload`、`/system/file/upload`、
  `/system/user/profile/avatar`。
- 请求/响应契约（`Content-Type`、`X-Stepby-Filename` 经 URL 编码防头注入、`detail` 只落日志**不回显**
  以防反射注入）见 `stepby-axum/config/config.toml.example` 的 `[upload_scan]` 段注释。

**可观测与资源档位（`[health]` 段 / `[ai].max_concurrency`，b72）**

同属准则①（默认值 = 现状 = 关闭态即安全态）：`/health` 是 LB 与监控抓取面，**加探活即改变对外行为**，
故默认 `off` 且 off 档响应体与改造前逐字段等价（集成契约锁钉死）。

| 配置项 | 默认值 | 可选模式 | 语义 | 开启影响 |
|---|---|---|---|---|
| `[health].external_probes` | `off` | `off` / `basic` | `basic` = `/health` 聚合六个外部依赖探针（`mail` SMTP handshake（**绝不发信**）/ `ai` `GET {base}/models`（**零 token**）/ `storage` 写-删往返（无残留）/ `webhook` 只数库不投递 / `ip_geo` DNS TXT / `mq` 只数 outbox（`provider=off` ⇒ `SKIPPED`，`dead>0` 或最老 pending>300s ⇒ `DEGRADED`，detail 只报计数无 payload）），响应新增 `external`（数组）与 `externalStatus`（`UP\|DEGRADED\|DOWN`）。可选依赖未配置 ⇒ `SKIPPED`，在聚合中**中性**（不误杀实例） | 每次真实探测构成对外呼：受 `probe_timeout_ms`（clamp 200..=10000）+ `probe_cache_ttl_secs`（clamp 5..=3600）**结果缓存** + **轮次互斥**（同轮并发只跑一次）三重预算约束；`detail` 一律脱敏（URL userinfo 剥离、`password=/token=/secret=/bearer` → `<redacted>`、**文件系统绝对路径折叠为 `<path>`**（b73：`/health` 挂在 `router/public.rs` 是免鉴权端点，带出 `D:\...\uploads\file` 等于把部署目录结构交给未认证访问者；源头 `writable_probe` 亦已改为只报目录名）、200 字符截断）；探活自身计入 `stepby_outbound_*{component="probe:…"}`。**不提供 `full` 档**（真实发信/发回调属攻击面而非健康面）；非法取值回落 `off` 并告警 |
| `[ai].max_concurrency` | `4` | 1..256（越界收敛） | LLM 推理入口（`/ai/chat` 与 `/ai/replay` **共用同一闸**）的进程内并发上限；闸满 ⇒ **立即 429 + `Retry-After` + `error.ai.busy`**，并记 `stepby_outbound_requests_total{component="ai",outcome="rejected"}`。`/ai/replay` 刻意也占一个额度却**不调模型**（`ai/service.rs:308-346`：只把库里存的 SQL 重新过 `sql_guard` 再本地执行，`token_usage: None`）——占额度是因为重放同样打 DB 与结果集，放开它等于给"批量重跑历史"留一条无闸通道 | 与 WebHook 出站闸（不可重放 ⇒ 排队）**刻意相反**：推理是可重来的人类请求，等 60s 不如立即拒。**启动只读**（改后需重启）——刻意不读 `sys.ai.*` 热键，否则"管理端显示 8、实际 4"的行为分裂（AGENTS C.7） |
| `[sys_log].retention_catchup_on_start` | `true` | `true` / `false` | 启动期若 `retention:last_success_at` 标记缺失/不可解析/距今 **≥20 小时** ⇒ 补跑一轮保留期清理（`cleanup_expired_logs` 唯一补偿路径；cron 固定在 03:00，而发布/重启几乎总在凌晨之外 ⇒ 漏跑即整日无补偿，dev 库实测 30529 行超期堆积） | 默认开**不构成新增删除风险**：补跑调用的就是每日那一轮，删除口径仍完全由 `[sys_log].retention_mode` 与各 `*_retention_days` 决定（`keep` 档下补跑为空转跳过）。多副本共库经 `set_nx_ex` 抢占键收敛到**单实例**执行（claim TTL 600s），整体受 `spawn_tracked` 的 600s 超时 + 结局留痕 + `bg:` 指标约束；阈值不变式（`<24h`、标记 TTL `>` 阈值）用**编译期 assert** 钳住。**启动只读**；集成测试基线钳为 `false`（AGENTS 开关规范⑧已登记） |
| `[sys_log].frontend_vital_retention_days` | *未配置*（等价于沿用错误档） | 正整数天（`≤0` 视为非法 ⇒ WARN 后回落） | `sys_frontend_error` 是统一埋点表，其中性能采样（`source=vital`）的**独立**保留期；错误/资源类仍按 `frontend_error_retention_days`。 | 缺省不写 ⇒ 走改造前那一条无条件删除，**存量零行为变化**。两档谓词互斥且并集覆盖全表（`source IN ('vital')` 与 `NOT IN ('vital')`），不存在漏清或重复删。开启的动机是实测采样占表 **99.93%**（101 272 / 101 342，b78）——按错误的 7 天清它，等于每周把性能基线丢掉一次，而回归往往要隔几个月回头对数据。**启动只读**；集成测试基线钳 `None`（开关规范⑧已登记），档位解析由 `settings::tests::sys_log_frontend_vital_retention_bucket_resolution`、分档落库由 `retention_cleanup::it_ret_frontend_vital_split_*` 四把锁钉住 |
| `[sys_log].web_hook_log_retention_days` | `30` | 正整数天（`keep` 模式整轮跳过同样生效） | `sys_web_hook_log`（WebHook 出站投递日志：首次投递一行，b658 起自动重试原地更新该行，人工重试新建子行）的保留期；每日清理轮按 `create_time` 删除超期行（b398 新接入，此前**只有管理端手动"清空"**、无调度清理，活跃租户长期运行无限增长） | **唯一事实源**：每日清理轮与管理端"清空"（`DELETE /monitor/webHook/log/clean`）的保留段共用本键——改造前是 `sys_web_hook_service` 内遮蔽常量 `LOG_RETENTION_DAYS = 30`（与 `common::constants::LOG_RETENTION_DAYS = 90` 同名异值，口径分裂隐患），已删并由形状锁钉住不复活。默认 30 = 改造前语义等价；`sys_flow_log` 是审批凭证（模块头声明永不清理），不在本域。**启动只读**；行为由 `repository::sys_web_hook_log::delete_older_than_tests`（严格 lt 边界 + 租户过滤）与形状锁 `b398_cleanup_round_includes_web_hook_log_branch`（分支 + 配置键 + 失败折叠 + 常量不复活）钉住 |
| `[ai].history_max_per_user` | `500` | `0`（不裁剪）/ 正整数条 | `ai_chat_history`（AI 助手提问原文 + 生成的 SQL，**含人名/订单号等业务语义**）的每用户滑动窗口：`save_history` 写入成功后按 `(tenant_id, user_id)` 分片裁剪、保留最近 N 条（b404 新接入，此前只有用户自删与删除用户 purge、**无任何运行期清理**，高频使用一年数万行无限增长——b397/b398 同族最后一类漏网） | 取**写入后窗口裁剪**而非日期保留期：历史是"个人查询记录"语义，窗口封顶对任何用户都够用且预算可估（500 条 × ~2KB ≈ 1MB/用户）；日期清低频用户历史违背资产预期。裁剪失败仅日志不阻塞响应；并发写幂等收敛（下次写入再裁），无用户不可修复的副作用。**启动只读**（同 `[ai].max_concurrency` 口径，无 `sys.ai.*` 热键）；`0` 是逃生口（保留无限历史现状行为）。判据：行为 2 测（窗口保留最近 + 跨用户/跨租户零误删）+ 形状锁 `ai_history_window_trim_is_wired`（裁剪 SQL 三要素/逃生口/缺省单源） |
| `[recycle].auto_purge_mode` / `auto_purge_retention_days` / `auto_purge_batch_limit` | `off` / `30` / `200` | `off` / `dry_run` / `on`；天数**正整数**（`≤0` 非法 ⇒ WARN 回落 30）；批上限夹取 `1..=1000` | **回收站（软删行）的保留期与到期自动彻底删除**（b434）。`off` = 一行都不删（= 加本段之前的行为）；`dry_run` = 按同一判据统计"本会删多少行"并写日志，不动数据；`on` = 每日 03:00 的清理轮（`cleanup_expired_logs`，与日志保留期同一趟）把 `update_time` 早于 N 天的软删行逐表物理删除（b456：**不再回退 `create_time`**）（含 `purge_children` 级联）。 | **唯一自动物理删除用户数据的能力**，故默认 `off` 且**非法取值回落 `off`**（方向与 `[sys_log].retention_mode` 相反：那边现状是"删"、这边现状是"不删"）。删除实现**单源**：复用 `recycle_service::auto_purge`（与手动彻底删除共用 `purge_one` / `DELETED_AT_EXPR` / 租户谓词），清理轮里不得内联 DELETE；级联只对"真的被删掉的行"生效（批量 `rows_affected` 无法回答删的是哪几行）。`update_time` 为空的行**永不自动删**（b456：回退 `create_time` 会把"刚删的"说成"很久前删的"，真机后果是刚删的行当场被物理删除；宁可留僵尸行）。保留天数 `0` 不是禁用而是"清空全部软删行"，禁用请用 `off`。**作用范围平台级、跨租户**（存储治理，与 `[sys_log]` 保留期同族；租户/角色不参与）。**启动只读**。判据：`recycle_service::tests::auto_purge_*` 4 测（只删超期/演练不删/批上限与最老优先/级联只清真删行）+ `every_recycle_table_has_soft_delete_time_columns` + `purge_cascade_only_touches_rows_it_actually_deleted` + scheduler 臂数锁（14 臂）与"必须早于 `retention_mode=keep` 早退"序锁 + `settings::tests::recycle_*` 3 测 + 模板钉 off |
| *（无新键）录制回放执行记录走 `[sys_log].retention_days`* | `90` | 同主键（`keep` 模式整轮跳过同样生效） | `sys_op_recording_run`（回放运行结论 + 逐步骤 `detail_json`，每次回放一行、单行上界数百 KB）与 `sys_task` 终态行（任务进度中心：replay / operlog_export 等每次任务一行）的保留期；每日清理轮按 `started_at` / `create_time` 删除超期行（b407 新接入，此前**两张表都只有管理端逐条删除、无任何调度清理**——b397/b398/b404 同族延续） | 口径跟随 job_log 先例：运维观测数据价值半衰期一致，**复用主键不新增配置面**；无防篡改链直接删。`sys_task` 只清终态（success/failed）：pending/running 可能还在跑，清理轮无权断言其结局——replay 域孤儿 running 由 b177 周期回收器先落成 failed、下一轮自然可清。run 的 `started_at` 非空、task 的 `create_time` 可空（NULL 恒不匹配 `lt` ⇒ 无时间的行保守不删，fail-safe）。**启动只读**；行为由 `repository::op_recording::tests::delete_runs_older_than_*`（严格 lt 边界 + 租户过滤）与 `repository::sys_task::tests::retention::*`（终态过滤 + 边界 + 租户）共 4 测，加 scheduler 计数锁（12 臂，run 与 task 可独立失败各占 1 处）钉住。录制本体（`sys_op_recording` + 步骤）是用户资产显式管理，**不在**本域；`sys_backup_log` 受备份轮转上限（`RETAIN_SUCCESS_BACKUPS`）约束有界，同样不在本域 |

> **WebHook 自动退避重试与死信治理（b658 运维须知）**：`sys_web_hook_log` 新增
> `retry_count` / `max_retry_count` / `next_retry_time` / `payload_truncated` / `dead_letter`
> 5 列与索引 `idx_webhook_log_retry_due(status, next_retry_time)`（迁移
> `m20261220_000001_webhook_retry_deadletter` + 启动 `ledger` 存量补列兜底，无需手工 DDL）。
> 内置调度任务 `webhook_retry_due` 每分钟批量 20 重试到期失败行，退避 `30/120/600/1800s`
> （第 1/2/3/>3 次），默认上限 3（`[source=test]` 固定 0 不自动重试）；自动重试**原地更新原行**，
> 重试耗尽、载荷截断、回调停用/删除、租户非 Active、卡死 in-flight 收敛均标 `dead_letter=true`
> 停止自动重试。`MAX_PAYLOAD_BYTES=60*1024`（< MySQL `TEXT` 65535 字节）超限落库截断并置
> `payload_truncated=true`，截断载荷禁止自动/人工重试（fail-closed，需人工核对原事件）。
> 管理端「WebHook 推送记录」新增重试/上限、四态重试状态（scheduled/dead/unretryable/stopped）、
> 下次重试时间列与详情字段；人工重试新建子行并继承计数链、成功后清理父行自动排期防双投，
> 超时取回调配置 `timeout_secs`。通知发送日志的收件地址统一掩码（邮箱 `a***@example.com`、
> 手机号 `138****5678`），不再输出原文。保留期清理仍按 `create_time` 沿用本表配置。

> **`[recycle].auto_purge_retention_days` 同一契约（b434）**：同样必须是**正整数天**，
> `≤ 0` ⇒ WARN 点名键名并回落 30。**它没有 `keep` 档**——禁用自动清理的唯一开关是
> `[recycle].auto_purge_mode = "off"`，写 `0` 天等于 cutoff = now ⇒ 下一轮清空全部软删行。
> 与 `[log].file_retention_days = 0`（文件轮显式禁用）语义刻意不同，别互套。

> **彻底删除的引用约束（b435 运维须知）**：回收站清理由两条路——手动 `POST /system/recycle/purge`
> 与到期自动清理——**都可能被"文本外键"挡住**。当前只有一处：`sys_dict_type` 被
> `sys_dict_data.dict_type` 以**字符串**引用（不是主键），按值级联删会毁掉重建后同名类型的数据，
> 所以有引用的父行**不允许被物理删除**：手动删除返回 **400 并点名子表**（整批回滚），
> 自动清理**跳过并在日志里逐表计数**（`跳过 N 行`）。
> 处理顺序：先在「回收站 → 字典数据」里把该类型的子行彻底删除，再删类型。
> 已知语义边界：判断按 **{当前值, 反解原名}** 两个候选值进行——软删会把 `dict_type` 改名成
> `原名_deleted_<id>`，而子行引用的是**原名**，只比当前值会让守卫恒放行（b435 真机踩过）。
> 另外 `sys_tenant_menu`（租户自建菜单，Revive 语义）**不进回收站但参与到期清理**——
> 它的软删行同样会积累，超过保留期后物理删除（此后重建同一 `ref_menu_id` 会插入新行而不是复活旧行）。

> **`[sys_log].*_retention_days` 取值契约（b419）**：必须是**正整数天**。`≤ 0` 视为非法配置，
> 读取时 `WARN` 点名键名并回落到该键文档默认值——`0` 曾被当成"保留 0 天"，即
> `cutoff = now`，每日 03:00 的清理轮会**物理删光整表**（操作日志/登录日志/调度日志/
> 前端异常/变更留痕/消息记录/推送记录/回放记录/终态任务行）。禁用清理的唯一开关是
> `[sys_log].retention_mode = "keep"`（模式而非裸 bool）；同一清理轮里的
> `[log].file_retention_days = 0` 是文件轮的"禁用"，两者语义刻意不同，别互套。

**SIEM 安全日志导出集成点（`[siem]` 段，b672，默认 `off`）**

同属准则⑥（原判"不进本仓"改为"提供集成点/开关"）：本仓**不内置 SIEM、不建入站拉取 API**，
只把 `sys_audit_change` / `sys_logininfor` / `sys_oper_log` 三类安全日志经 TCP/TLS 出站推送到外部
syslog 接收端（Splunk / Elastic / QRadar / rsyslog 等），全部默认关闭。

| 配置项 | 默认值 | 可选模式 / 范围 | 语义 | 开启影响 |
|---|---|---|---|---|
| `[siem].mode` | `off` | `off` / `syslog` | `off` = 不启动 worker、不读日志表、不建连接；`syslog` = 开启后台导出 worker | **启动只读**；关闭态零行为变化；开启后配置非法直接拒绝启动（fail-closed） |
| `[siem].protocol` | `tls` | `tls` / `tcp` | 传输协议；`tls` 复用 `[egress_tls]`（`system`/`custom_ca`/`mtls`）并严格校验 `ServerName` | `tcp` 为明文，仅限内网受控链路；TLS 握手失败不推进游标 |
| `[siem].format` | `json` | `json` / `cef` | 载荷格式：RFC5424 头 + JSON 对象，或 CEF（`msg=` 携带转义后的完整 JSON） | 两种格式共用同一归一化事件映射；CEF 按转义后长度迭代收缩保证单行 ≤ 上限 |
| `[siem].address` | `""` | `host:port` / `[IPv6]:port` | 接收端地址；`mode="syslog"` 时必填，端口 1..=65535，拒绝空白/控制字符与无方括号 IPv6 | 地址非法启动拒绝；运行期不可达返回错误且不推进游标，下轮重试重发 |
| `[siem].facility` | `13` | `0..=23` | RFC5424 facility（13 = log audit） | 越界启动拒绝 |
| `[siem].app_name` / `[siem].hostname` | `stepby` / `stepby` | ASCII 字母数字与 `.` `-` `_`（≤48 / ≤255 字节） | RFC5424 APP-NAME / HOSTNAME | 非 token 字符（含空白/换行）启动拒绝，防 syslog 头注入 |
| `[siem].sources` | `["audit","login","oper"]` | `audit` / `login` / `oper` 的去重非空子集 | 启用数据源（分别读 `sys_audit_change` / `sys_logininfor` / `sys_oper_log`） | 批次按启用源均分配额并轮转起点，避免小 `batch_size` 下某源饿死 |
| `[siem].payload_mode` | `summary` | `summary` / `full` | `summary` 不导出审计 before/after 与操作参数/快照/结果原文；`full` 显式追加 | 默认最小披露；两种模式均受单条 `max_message_bytes` 截断并标 `truncated:true` |
| `[siem].initial_position` | `tail` | `tail` / `head` | 无持久游标时：`tail` 只记录当前最新位置（只导新事件）；`head` 从现存最早一行回填 | 默认避免开启瞬间回灌全量历史；`head` 受 `batch_size` 限速逐轮消费 |
| `[siem].tenant_ids` | `[]` | 空（全部）或最多 64 个非负租户 ID | 非空时三源查询共用同一租户谓词；游标键带过滤签名 | 负值/超限启动拒绝；修改过滤后不沿用旧过滤游标 |
| `[siem].batch_size` / `[siem].poll_seconds` | `200` / `10` | `1..=500` / `1..=300` | 每轮最多发送事件数 / 正常轮询间隔（秒）；失败指数退避至 300 秒 | 越界启动拒绝；单轮网络操作有超时上限，失败不影响业务请求 |
| `[siem].connect_timeout_seconds` / `[siem].io_timeout_seconds` | `5` / `10` | `1..=60` / `1..=60` | DNS+TCP+TLS 连接总预算 / 写发送+flush 超时（秒） | 超时即报错且不推进游标（at-least-once；接收端按 `eventId` 去重） |
| `[siem].max_message_bytes` | `8192` | `1024..=65536` | 单条 syslog 报文最大字节数（含头与载荷，不含换行） | 超限逐级截断字符串并置 `truncated:true`，极端退化最小核心字段，绝不产生半截 JSON/跨行注入 |

- 游标键 `siem_export:cursor:<source>:<sig>`（共享态存储无 TTL：local 档 `sys_shared_kv.expire_at=NULL`，
  redis 档裸 `SET`）；**只在发送成功后推进**，发送/游标持久化失败返回错误并下轮重发；游标损坏或读取失败
  fail-closed（不按缺失处理）；源表清空/重建（最新主键回退或同主键时间戳变化）自动游标归零重扫。
- 多实例由 `ClusterLock`（沿用 `scheduler.cluster_mode`）整轮互斥；worker 带停机信号与指数退避，
  出站指标 `stepby_outbound_requests_total{component="siem"}` 与 `stepby_outbound_duration_seconds{component="siem"}`。
- 集成测试基线已在 `integration_tests/mod.rs` 钳制 `settings.siem = SiemConfig::default()`（开关规范⑧）。

**重资源入口的进程内闸门（代码级，b89 项 E2 / b90 扩员，无配置键）**

上表之后补一条**不属于配置矩阵**的容量约束，因为它**故意没有开关**：17 个重资源入口的并发上限写在（b348 与 `HeavyEntry::ALL` 17 项对账）
`stepby-axum/src/common/resource_gate.rs` 的 `HeavyEntry::permits()`（`backup:create` **1** /
`backup:export` **2** / `operlog:compliance-report` **2** / `operlog:archive-download` **2** /
`user:import` **4** / `report:snapshot` **2** / `alert:evaluate` **2** / `tool:http-debug` **2** /
`export:excel` **8** / `db:bulk-delete` **4** / `cache:maintenance` **2** / `gen:batch-code` **1** /
`msg:outbound` **1** / `backup:download` **2**（b140，与 archive-download 同成本级）/
`report:board-source` **8**（b140，看板首屏扇出 = 白名单源数，< 源数必假 429）/
`tool:recording-replay` **2**（b147，一次回放连出网 ≤200 次）/
`operlog:chain-verify` **4**（b240，审计链校验）。取向与 AGENTS A.2 一致：**默认安全态由代码保证，而不是由运维记得去开**；
闸满 ⇒ **立即 429 + `Retry-After: 30` + 明确错误键**（fail-closed，不排队、不静默降速），
理由同 `[ai].max_concurrency` 那一行——这一族单次耗时在 10 秒～数分钟，是可重来的人类请求；
拒绝文案为 `error.common.resource_busy`，**逐条点名是哪个入口**（`rejection_shape_is_429_with_retry_after_naming_the_entry` 锁）。
运维护侧必须**看得见**背压（否则症状是"备份有时候点不动"），每个入口三条指标以 `HeavyEntry::ALL`
为**采集面**渲染：`stepby_resource_gate_available_permits{entry}`（事实：还剩几个）、
`stepby_resource_gate_permits{entry}`（承诺：上限，用于算占用率）、
`stepby_resource_gate_decisions_total{entry,outcome}`（`admitted|rejected`）。
**新增入口不改渲染代码就被覆盖**（`ALL` 少一项 ⇒ `gate_metrics_cover_every_entry` 红），
接线由 `heavy_entries_are_wired_into_handlers_before_their_work` 反查（`try_enter` 必须排在真实工作之前）。

b90 扩员的三个口径值得单独说明：

- **`export:excel` 收口在唯一构造点**：16 条导出端点全部经 `common::excel::export_to_excel_with_fields`，
  逐个 handler 接线会留下 16 个可漏点（新加导出端点默认无闸）。闸门保护的是 xlsx 构建/内存峰值与
  阻塞线程池；DB 读取仍受 `EXPORT_MAX_ROWS=50000` 与连接池约束。
- **`export:excel` 取 8、`db:bulk-delete` 取 4 是刻意不取 1~2**：并行集成测试里四条导出链/四条清理链会同时跑，
  取 1~2 会让门禁绿红由并行度决定（AGENTS ㉒）；一个会假红的闸最后一定被人放宽，等于没闸。
- **`alert:evaluate` 只闸 HTTP 手点入口**：调度器的全表评估本身就是单实例序列（`evaluate_all`），
  与手点共用同一份 `claim_fire` 去重；给调度器再套一道"闸满就跳过"会静默漏评估。

> ⚠ 按实登记（b89 N-B）：这一族的上限**目前不可配置**。是否要走 `[heavy].*` 配置段，
> 取决于"有没有真实部署因 1/2/4 的档位被打爆"——先观测 `decisions_total{outcome="rejected"}`，
> 有证据再立项；不得先建一个没人调的配置段充数（占位开关 = 假功能）。

**共享态与加密列的结局指标（b149）**——这两族补的是同一件事：**"依赖坏了"与"一切正常"必须可区分**。

- `stepby_shared_store_read_total{site,outcome}`（`outcome ∈ hit|miss|unavailable`）：
  `unavailable` 是**唯一**能看见"Redis 抖动过"的通道。`miss` 是正常态，`unavailable` 不是——
  把两者并成一档（或折成 `miss`）后，症状会变成"SLO Logo 偶发不显示，但没有任何数前进"。
  采集面 = `Site::ALL`（`src/common/store_outcome.rs`），**新增站点不改渲染代码就被覆盖**；
  接线由 `every_site_variant_is_wired_in_production_code` 反查生产码里确有 `Site::<变体>` 的调用点
  （注意：指标标签是 `label()`，而源码写的是**枚举变体**——拿 label 当锚点结构上永远打不中）。
- `stepby_shared_store_window_total{site,outcome}`（`acquired|contended|unavailable`）：
  跨实例互斥窗（流程提醒/升级提醒）。`contended` = 别的实例做了（正常），
  `unavailable` = **没人做且没人知道**；调度器在非零时留一条 WARN（`scheduler/mod.rs`）。
- `stepby_shared_store_write_total{site,outcome}`（`done|failed`）：尽力写键的结局，
  `failed` 非零即"这条双写曾经丢过"的可归因证据（此前是 `let _: Result<..> = ..` 静默丢弃）。
- `stepby_field_seal_total{outcome}` / `stepby_field_unseal_total{outcome}`：敏感列（`EncryptedString`）
  写侧 5 档 / 读侧 4 档。运维真正要看的是两个**具体档**：
  `seal{outcome="no_master_key"}` ⇒ 配 `CONFIG_ENC_KEY` 后重启，启动回填会补上这些行；
  `seal{outcome="degraded_plaintext"}` ⇒ **加密失败但降级继续写**（明文可能永久落库），
  两档各自留一条首告 WARN（**每一档只告一次**，`SEAL_WARNED` 按结局分档记忆），文案点名整改动作而不是点名失败。
  读侧看 `unseal{outcome="undecryptable"}` ⇒ 换过密钥或有坏行；此时**保存不受影响**，
  清空走显式入口（不会因一次无关保存把还能救的密文冲掉）。
- ⚠ 这两族的计数器数组**必须是 `static` 而不是 `const`**：`const` 在每个使用点各生成一份新值，
  `fetch_add` 落在临时副本上、渲染读的是另一份全零副本 ⇒ 指标恒 0，而"每站点只告警一次"
  退化成"每次调用都告警"（日志洪水）。这一条由 clippy `-D warnings` 的
  `declare_interior_mutable_const` 逼出，并由 `counters_accumulate_across_calls` /
  `counters_are_shared_across_calls` / `warn_once_remembers_that_it_already_spoke` 三条运行时锁钉住
  （判"同一档连记两次必须严格前进"，不判"总量前后差"——后者在并行用例下可被别人的写入满足）。
- **AI 助手观测（R6-Q，`src/observability/metrics.rs` + `src/ai/handler.rs`）**：
  - `stepby_ai_requests_total{endpoint,outcome}`：`endpoint ∈ chat|replay|other`，`outcome ∈ success|failed|rejected_disabled|rejected_pat|rejected_capability|rejected_busy|rejected_quota_requests|rejected_quota_tokens|rejected_quota_unavailable`（非枚举值折叠 `other`，防租户/用户高基数）。`rejected_quota_requests` / `rejected_quota_tokens` 非零且持续 ⇒ 触达日配额（看 AI 配置页与 `sys.ai.*` 四个配额热键）；`rejected_quota_unavailable` 非零 ⇒ 共享态（Redis/Local/SQL）不可用，配额按 fail-closed 拒绝。
  - `stepby_ai_tokens_total{kind}`：`kind ∈ prompt|completion|total|estimated`（四档每次渲染恒输出，无样本为 0）；`estimated` 为 provider 未上报 `usage` 时按字符保守估算的扣减量（CJK 1 token/字、其余 4 字符/token 向上取整），**不得与实耗 `total` 相加**，两者是互斥来源。
  - `stepby_ai_request_duration_seconds{endpoint}`：AI 专用秒级直方图桶（0.1/0.25/0.5/1/2.5/5/10/30/60s），含被拒绝请求的入口耗时；不要拿它和全局 1s 上限的 HTTP 直方图混算 P95。对应告警见 `deploy/prometheus/rules.yml` 的 `stepby-ai` 组（`StepbyAiQuotaExceeded` / `StepbyAiQuotaUnavailable` / `StepbyAiFailureRateHigh` / `StepbyAiAverageLatencyHigh`）。
- 挂载点：`src/handler/health.rs` 的 `metrics()` 内逐段 `push_str(&…::render_prometheus())`。
  今天在册的段（**清单以代码为准**，核对用
  `grep -n 'push_str(&.*render_prometheus' stepby-axum/src/handler/health.rs` 现打，本行不抄条数——72(a)：
  记下来的数漂的时候不报错）：`observability.metrics` / `resource_gate` / `encrypted_value` /
  `store_outcome` / `raw_cell` / `ws_queue` / `dashboard_outcome` / `token_binding` / `config_policy`。
  摘掉任何一段都有对应锁红（写了没接线 = 没写）：多数族各有一条
  `metrics_endpoint_mounts_the_*_family`，`resource_gate` 由 `gate_metrics_cover_every_entry`、
  `ws_queue` 由 `src/handler/ws_handler.rs` 的渲染段反查承担。

**"读不出来"与"没有"分档的结局指标（b154–b157）**——这一族的每一支都存在同一个理由：**两种失败（或失败
与空）在界面与日志上同形，只有分档计数能把它们分开**（AGENTS 69(a)「"读不出来"被折叠成"没有这件事"」
在观测面上的落地）。取向与上面两族一致：采集面由**枚举派生**，新增档位不改渲染代码就被覆盖；
漏一支 = `/metrics` 出一行恒 0 的档，看着像"有观测"（b149）。

- `stepby_raw_cell_total{outcome}`（`hit|null|unreadable`，`src/common/raw_cell.rs`）：裸 SQL 单元格的
  类型阶梯结局。"报表某一格是空的"这一症状下，"这列真的是 NULL"与"驱动解不出这个列型"逐像素同形，
  分家之后才知道该查数据还是该查方言。配套 `stepby_raw_cell_warned_columns`（去重列数，gauge）与它
  **一起看方向才唯一**：列数大而 `unreadable` 累计小 ⇒ 一批列都解不出；列数小而累计大 ⇒ 同一列被反复扫。
- `stepby_dashboard_read_total{item,outcome}`（`outcome ∈ read|failed`，采集面 `Item::ALL × Outcome::ALL`
  派生，`src/common/dashboard_outcome.rs`）：首页与用户统计的各读点。`read` **含 0 与空集合**——
  "读到了 0"是正常结局，`failed` 才是"这一刻取不到"，后者非零时界面那一格必须写"取不到"而不是留空
  （b109 那条 UI 判据的后端配对）。
- `stepby_ws_queue_capacity` / `stepby_ws_queue_live_connections` /
  `stepby_ws_queue_min_remaining_frames` +
  `stepby_ws_queue_total{scope,outcome}`（`scope ∈ user|tenant`、`outcome ∈ delivered|dropped_full|closed`，
  `src/common/ws_queue.rs`）：定向投递的"承诺 / 事实 / 结局"三件套，与 b89 资源闸同形。
  `stepby_ws_queue_min_remaining_frames` **取 min 不取均值**（均值会把"一条队列已经满"平均掉）；
  无在册连接时这一条**不渲染**而不是渲染 0——0 会被读成"有一条全满的队列"。
  `dropped_full` 非零 ⇒ 有提示被丢弃；`closed` 是正常收场，两者不得并档。
  （三个全名各写一次是**刻意的**：`scripts/metrics_doc_coverage.py` 按序列名全文检索说明书，
  缩写形式 `_live_connections` 让"已经写了"读成"没写"——⑯(a) 在文档侧的断面。）
- `stepby_ws_realtime_queue_capacity` / `stepby_ws_realtime_queue_depth` /
  `stepby_ws_realtime_queue_total{outcome}` + `stepby_ws_realtime_publish_total{scope,outcome}` /
  `stepby_ws_realtime_publish_subscribers` + `stepby_ws_realtime_subscribe_total{outcome}` /
  `stepby_ws_realtime_reconnects_total{reason}` / `stepby_ws_realtime_active_subscriptions` +
  `stepby_ws_realtime_remote_frames_total{outcome}` /
  `stepby_ws_realtime_remote_deliveries_total{scope,outcome}`（`src/common/ws_realtime_metrics.rs`，
  b683/R2）：跨实例 WS 总线（b680）的发布队列/发布/订阅/远端投递指标。`queue_capacity=0`
  表示本实例未启用跨实例总线（local 档单进程正常）；`queue_depth` 持续逼近容量先查发布 worker/Redis；
  `queue_total{outcome}` 三档 `enqueued` 正常 / `dropped_full` 队列满已丢帧（提示通道，客户端回源刷新）/
  `closed` 发布 worker 已停止；`publish_total{scope,outcome}` 五档 `published` / `failed`（查 Redis 连通性）/
  `serialize_failed`、`too_large`（本地拦截，查帧载荷与大小上限）/ `panic`（查 ERROR 日志）；
  `publish_subscribers` 是最近一次成功发布收到的订阅端数——**多实例部署长期为 0 说明没有实例在订阅、
  跨实例推送静默失效，单实例 0 正常**；`subscribe_total{outcome}` 六档 `connected` / `connect_failed`、
  `connect_panic`（查 Redis 与日志）/ `disconnected` / `idle_timeout`（120s 空闲主动重建探测半开连接，
  正常维护）/ `frame_panic`；`reconnects_total{reason}` 只数将进入退避重连的四档原因（`connect_failed` /
  `connect_panic` / `disconnected` / `idle_timeout`），持续增长查网络/broker；`active_subscriptions`
  是当前活跃订阅数（启用总线的实例应约等于副本数×1，掉 0 查订阅 worker）；`remote_frames_total{outcome}`
  三档 `applied` / `loopback_skipped`（同源回环去重，正常）/ `rejected`（坏 JSON、超长或字段非法，
  非零查消息来源）；`remote_deliveries_total{scope,outcome}` 按每条目标连接计 `delivered` /
  `dropped_full` / `closed`，与本地全部投递的 `stepby_ws_queue_total` 分账，避免远端链路与本地慢连接互相背锅。
- `stepby_token_binding_total{site,verdict}`（`verdict ∈ absent|not_target|target|unreadable|read_failed`，
  `src/common/token_binding.rs`）：SSO 吊销与租户踢线的**归属判定**结局。`absent` = 令牌本就已过期，
  **不是漏吊销**；`unreadable` / `read_failed` 才是"这次吊销可能不完整"。改造前这两支被
  `.ok().unwrap_or(false)` 折进 `not_target` ⇒ 漏吊销既不计数量也不留痕（动作完全不同：前者查密钥存储，
  后者什么都不用做）。
- `stepby_config_policy_read_total{outcome}`（`set|absent|unavailable`）/
  `stepby_config_policy_fallback_total{kind}`（`stale_snapshot|never_read`）/
  `stepby_config_policy_warned_slots`（去重的 `(键, 结局, held)` 槽位数，gauge，`src/common/config_policy.rs`）：
  策略类热键的三态读通道。`unavailable` 非零 ⇒ **这一刻该策略没有生效路径**；两个 `kind` 的动作相反：
  `stale_snapshot` = 策略继续沿用上一次成功值（这一刻读不到，别动配置），`never_read` = 本进程从未读成功、
  落回代码默认档（该查存储连通性）。WARN 按 `(键, 结局, held)` 首告去重——闸门跑在每个请求上，
  逐条 WARN 会把真实信号刷成流水（AGENTS C.9 / b69）；留痕只报哪个键、不带租户与用户标识。

**运行时与协议层的基础读数（b157 补齐覆盖）**——这一组一直存在，却从没进过这份说明书：
`scripts/metrics_doc_coverage.py` 上线第一次真跑就报出 **27** 条"注册了但没人说明怎么读"。
补写时逐族回读注册点取值，**不写没核实过的档位**。

- 进程与依赖（`src/handler/health.rs`）：
  `stepby_uptime_seconds`（进程运行时长；由 `build_app()` 打点——b72 F135 的回归锁：曾在首次渲染时才
  初始化，于是**第一次抓取恒为 0**，而 0 与"刚重启"在图上同形）；
  `stepby_process_info{version}`（后端版本自述，滚动升级后**先看它**再谈其余曲线是否可比）；
  `stepby_process_resident_memory_bytes` / `stepby_process_virtual_memory_bytes`（RSS / VSZ 事实量）；
  `stepby_db_backend{backend}`（`sqlite|mysql|postgres`，取值只有一个来源）；
  `stepby_db_connected{backend}`（`1` / `0`——它不是 `/health` 的判定结果，别把它当探针）；
  `stepby_db_pool_size{backend}` / `stepby_db_pool_idle{backend}` / `stepby_db_pool_busy{backend}`
  （`busy = size - idle`，与 `/monitor/db-pool` 共用取数逻辑。**busy 长期贴着 size ⇒ DB 在排队**，
  这是"某些接口偶发 503/超时"最省事的归因入口，别先去翻应用日志）。
- 共享态档位（`src/handler/health.rs`）：`stepby_shared_store_kind{kind}`（当前生效档位打 `1`，
  其余档不出现——所以它是**配置态核对**而不是性能量）与 `stepby_shared_store_kv_entries`
  （`sys_shared_kv` 行数；`local` 档下它是"内存里到底装了多少键"的唯一外部读数）。
- 协议层：`stepby_http_requests_total{method,status,path}` 与
  `stepby_http_request_duration_seconds{path}`（业务 HTTP 面，与上面所有"结局计数"互补：
  前者回答"慢在哪条路径"，后者回答"这一条为什么慢"）。**总量查询另走异名族**
  `stepby_http_requests_all_total`（无标签 counter）：b285 前它曾以同名 `stepby_http_requests_total {}`
  输出，被 `rules.yml` 的 `sum(rate(stepby_http_requests_total[1h]))` 连明细带聚合一起相加，
  SLO 分母翻倍、错误率减半、可用性告警永不触发；改名后同名族每行都带 method/status/path，
  `sum()` 只加明细、全局总数能力保留在异名族（守卫 `test_no_unlabeled_sample_in_labeled_http_counter_family`）。
- 凭据校验（`src/observability/metrics.rs`，批七十四 B6）：`stepby_credential_verify_total{algorithm,outcome}`
  （`algorithm ∈ argon2id|md5-legacy|unknown`；`outcome` 含 `empty_hash` / `malformed_hash` 这类
  **哈希本身坏了**的档）与 `stepby_credential_verify_duration_seconds{algorithm}`。
  单独成族的理由是 HTTP 桶把"查库 + 限流 + Argon2"揉在一个耗时里，**Argon2 参数漂移看不出来**
  （登录 120ms→300ms 会被当成"数据库慢了"）；`md5-legacy` 的占比就是存量升级进度。
- AK 开放 API（`src/middleware/ak_sign.rs`）：`stepby_ak_requests_total{path,outcome}`、
  `stepby_ak_verify_failures_total{reason}`（`reason` = `error.ak.*` 去掉前缀，`ok` **不累计**）、
  `stepby_ak_request_duration_seconds{path}`（桶边界复用全局 `DURATION_BUCKETS_S`）。
- 定时任务：`stepby_job_executions_total{job_name,status}`（`status` 取 `sys_job_log.status` 口径
  `0`=成功 / `1`=失败，**白名单外的值一律忽略**——否则任何脏状态都会把标签基数撑开）与
  `stepby_job_duration_seconds{job_name}`（由 `scheduler::execute_with_logging` 每次执行后记一次）。
- SSO 协议事件：`stepby_sso_events_total{event,outcome}`（`event` 如 `authorize` / `token_issued` /
  `token_revoked` / `logout`，`outcome` 混合协议语义与错误码）——授权码流程的失败先看这一族，
  HTTP 状态码在 `redirect_uri` 出错时不携带协议原因。
- 操作录制：`stepby_recording_events_total{phase,outcome}`——`phase` 今天**只有 `capture` 一档**
  （由 `src/middleware/op_recording.rs` 在每次采集尝试处记），`outcome` 是拒绝原因
  （`unauthenticated` / `forbidden` / `cross_tenant` / `perm_unavailable` / `malformed_subject` /
  `recording_not_found` / `bad_recording_id` / `error`）。**按实测写**：回放与导入路径目前不记这一族，
  所以"录制链只有采集段可观测"是现状而不是文档遗漏（要补属另批的功能面扩张，不是改这段文案）。
- 出站耗时的另一半：`stepby_outbound_requests_total{component,outcome}` 只在上面写了计数，
  配套的 `stepby_outbound_duration_seconds{component}` 才是"慢"的证据源；两族共用 `component` 命名，
  `probe:` 前缀属 `/health` 探活（增速应≈缓存档位下的轮次速率，不是 QPS）。
- SIEM 安全日志出站（`src/service/siem_export_service.rs`，b672）：每次发送尝试都经
  `OutboundGuard::start("siem")` ⇒ `stepby_outbound_requests_total{component="siem",outcome}` 与
  `stepby_outbound_duration_seconds{component="siem"}`；`outcome="error"` 持续上升时先查
  `stepby_outbound_*` 与 worker ERROR 日志（DNS/TCP/TLS 握手/写超时/游标持久化失败均不推进游标，
  下轮重发；`mode="off"` 时该族为 0）。
- 前端体验：`stepby_frontend_vital_seconds{name,device}`（Web Vitals 分布，秒）与
  `stepby_frontend_cls{device}`（CLS 是**最新累计值**的 gauge，不是直方图——把它当分布求分位会得到
  无意义数字）。二者都来自机器遥测通道，按 b69 的纪律不写 `oper_log`，所以这里是它们的第二个消费面。
- 外部 OTLP 导出（`src/observability/otlp.rs`）：`stepby_otlp_exports_total{signal,outcome}`
  （`signal ∈ traces|metrics|logs`，`outcome ∈ ok|error|dropped|sampled_out`）。`ok` 上升表示外部
  APM/Collector 接收正常；`error` 持续上升时先查 Collector/APM 端连通性与鉴权、核对
  `[monitor.otlp].endpoint` / `OTEL_EXPORTER_OTLP_ENDPOINT`、传输模式与编码
  `[monitor.otlp].mode` / `[monitor.otlp].protocol` / `OTEL_EXPORTER_OTLP_PROTOCOL`
  （`otlp-http` 支持 `http-json`/`http-protobuf`；`otlp-grpc` 或环境变量 `grpc` 走标准 gRPC：
  endpoint 用 `http://collector:4317`/`https://collector:4317` 且不得带路径，HTTP/2 + 5 字节 gRPC 成帧，
  `application/grpc` + `te: trailers`，并校验 `grpc-status` 与 protobuf `partial_success`；TLS 强制 ALPN `h2`
  并复用 `[egress_tls]` 同一信任策略（`system`/`custom_ca`/`mtls`））
  及 60s 限频 WARN 里的 HTTP 状态码/gRPC status/`partial_success` 拒绝原因（HTTP 200 但 Collector 部分拒绝、
  gRPC `grpc-status != 0` 也会计入 error）；
  `dropped` 上升说明导出队列被打满（默认 2048），应上调 `queue_capacity` / `batch_size` 或
  缩短 `interval_secs`，并排查下游 Collector 响应变慢；`sampled_out` 是 b650 采样策略下
  `trace_sample_ratio < 1` 时根 trace 被预期丢弃的计数（不是失败，不触发 `otlp_export_errors_5m` 告警，
  默认比例 1.0 时为 0）；OTLP metrics 的 `stepby_http_requests_total` 与
  `stepby_http_request_duration_seconds` dataPoint 可携带 Exemplar（traceId/spanId 关联已采样 trace），
  当前请求 trace 被采样丢弃时不会写入 Exemplar；`mode="off"`（默认）时该族为 0。
- 租户运行时门禁判定（`src/common/tenant.rs` + `src/service/sys_tenant_service.rs`，b657）：
  `stepby_tenant_runtime_gate_decisions_total{channel,decision,reason}` 记录绕过 HTTP 鉴权中间件的
  后台/旁路通道（`channel` ∈ `report_subscription|scheduler_job|msg_retry|flow_timeout_scan|
  webhook_retry|async_export|async_import|export_preset|export_notify|oauth_callback|scim_access|
  public_download`）对租户运行时三态的判定。`decision` ∈ `allowed|skipped|rejected`（后台循环跳过记
  `skipped`，人工/公开/回调拒绝记 `rejected`）；`reason` ∈ `active|grace|disabled|missing|read_error`。
  三个标签都来自编译期固定枚举，**不含租户 id、用户名、邮箱或错误原文**，基数有界（12×3×5）。
  `read_error` 上升表示租户事实读取失败并按 fail-closed 拒绝（动作是查 DB/共享存储，不是放宽门禁）；
  `skipped/grace|disabled` 上升表示后台批处理正在保护性跳过停用/宽限租户（恢复租户后应回落为
  `allowed/active`）。本族**独立于** `stepby_outbound_requests_total`：门禁跳过是业务保护而不是
  出站依赖故障，混入会让出站故障率失真。
- 通知渠道健康与失败告警（`src/observability/metrics.rs` + `mailer_service.rs` +
  `sys_msg_service.rs` + `sys_web_hook_service.rs`，b659）：
  - `stepby_notify_channel_deliveries_total{channel_type,outcome}`：业务侧通知投递结局计数，
    `channel_type` 固定白名单 `email|sms|site|wecom_robot|dingtalk_robot|webhook|other`
    （未知/异常输入统一归 `other`，**不含渠道编码、收件人、URL 或错误原文**），`outcome ∈ ok|failed`；
  - `stepby_notify_channel_health{channel_type}`：最近一次投递健康状态（1=成功，0=失败，按通道类型聚合）；
  - `stepby_notify_channel_consecutive_failures{channel_type}`：连续失败次数（成功归零）；
  - `stepby_notify_channel_dead_letters_total{channel_type}`：终态死信/重试耗尽计数
    （WebHook `dead_letter` 与消息重试达上限终态；不含租户门禁跳过或“未启用”状态）。
  - 记账边界：`email` 在 `MailerService::send` 统一记录（覆盖消息中心、通知公告、报表订阅、
    告警邮件；`Off` 不记失败，`Broken` 与真实投递失败记 `failed`，消息中心前置拦截 `Broken`
    另行补记一次）；其余消息渠道在 `SysMsgService::dispatch` 每次投递记一次；WebHook 在
    `record_webhook_outcome` 记录。与 `stepby_outbound_requests_total` 互补：出站族衡量外部依赖
    请求，本族衡量“渠道是否送达”（含收件人/配置校验失败）。
  - 告警规则见 `deploy/prometheus/rules.yml` 的 `stepby-notify` 组：
    `StepbyNotifyChannelConsecutiveFailures`（连续失败 ≥3，5m）、
    `StepbyNotifyChannelFailureRate`（10m 失败率 >20% 且流量 >0.05/s）、
    `StepbyNotifyChannelDeadLetter`（15m 新增死信）。health 为 0 但无流量时不虚报；
    低流量失败率由 >0.05/s 门槛过滤，排障先看 `/health`、`stepby_outbound_requests_total`
    与对应渠道配置/凭据/网络。
  - **站内告警规则联动（b667，“自动重试 → 死信 → 告警”闭环）**：`sys_alert_rule.metric`
    新增 3 项（进程内口径，重启清零），与上列通知渠道族同源、可在「监控 → 告警规则」直接配置：
    - `notify_failed_5m`：近 5 分钟通知渠道投递失败次数（`record_notify_channel_delivery(_, false)`
      单点写近期事件窗口，覆盖 SMTP/短信/IM/WebHook 全部渠道）；
    - `notify_dead_letter_5m`：近 5 分钟通知渠道死信/重试耗尽终态次数（WebHook 死信 +
      消息重试达上限 `status='1'`；口径与 `stepby_notify_channel_dead_letters_total` 一致，
      不含租户门禁跳过 / “未启用”停重试）；
    - `notify_consecutive_failures`：当前全部通知渠道中的**最大**连续失败次数（单渠道成功只归零该渠道）。
    - 推荐规则组合：死信 `notify_dead_letter_5m gt 0`（静默 30m，挂站内信/邮件渠道与告警模板）——
      失败自动重试耗尽即记死信事件，下一轮告警评估（每分钟）claim-fire → 站内信/邮件通知 +
      `alert.triggered` WebHook 事件（payload 含 `metric`/`value`/`threshold`/`notifyStatus`）；
      渠道持续失败 `notify_consecutive_failures ge 3`（静默 10m）；失败量 `notify_failed_5m gt 5`（静默 10m）。
      静默期内重复评估返回 `fired=false` 且不重复通知；重启后窗口归零，持续失败会重新累积并再次触发。
      与 Prometheus 规则互补：PromQL 规则面向外部监控栈，本组面向站内告警规则/站内信/`alert.triggered` 事件。
- Alertmanager 入站 webhook（`src/service/alertmanager_service.rs`，b662/b663）：
  `stepby_alertmanager_webhook_events_total{outcome}` 记录入站 receiver 结局，`outcome` 为固定枚举
  `accepted|sent|duplicate|ignored|queued|send_failed|rejected|store_error|misconfigured|other`
  （**不含 receiver 名、告警指纹、alertname 或错误原文**，基数有界）。b663 起同一 payload 内逐告警按
  生效路由顺序取首条命中并复用该路由的模板/渠道（种子模板：告警 `alertmanager_alert`、恢复通知
  `alertmanager_recovered`）；命中路由解析失败只计 `misconfigured` 并 503，不回落到后续通配路由。
  `rejected` 上升表示鉴权/
  payload 校验拒绝；`misconfigured` 表示路由引用的模板/渠道/收件人不可用（修配置，不要放宽路由）；
  `store_error`/`send_failed` 表示去重存储或发送日志落库失败并在 fail-closed 返回 503；`queued`
  表示发送失败但已落 status='2' 待消息重试链兜底（不会让 Alertmanager 重复投递）。
- 入站 HTTPS 强约束（`src/middleware/https_enforcement.rs` + `src/observability/metrics.rs`，b648）：
  `stepby_https_rejections_total`（无标签 counter）只在 `[security].require_https=true` 且请求不满足
  「可信对端 + `X-Forwarded-Proto` 链末段 `https`」时递增，`/health`、`/ready` 豁免不计。
  该值上升不是性能问题而是**链路配置/绕过探测信号**：先核对前置代理是否补齐
  `X-Forwarded-Proto $scheme` 与 `[security].trusted_proxies` 是否覆盖实际代理出口 IP，
  再看拒绝日志中的来源与协议判定；若为外部明文扫描，可结合告警规则
  `https_rejected_5m`（5 分钟窗口进程内计数，重启清零）与 IP 封禁处置。
  ⚠ 拒绝请求不进入业务监控与操作日志（在 `monitoring` 层之前拦截），因此本族是观察该拒绝面的唯一指标。

> ⚠ 按实登记（b157）：**指标 ↔ 文档**今天由 `scripts/metrics_doc_coverage.py` 判**方向 A**
> （代码里每个 `# HELP stepby_*` 序列名必须在本文出现）。载体是 `run-gates.py` 的**两条**条目
> `metricsynth`（`--selftest`，12 条合成双向 + 真树正控）与 `metricsdoc`（本体判定）——自检与本体
> **成对在册**，因为"只接自检、把本体挤掉"的替换在 b89 发生过一次，症状同样是照常全绿（㉓）。
> 这一把上线第一次真跑报出 **27** 条"有指标、没人说明怎么读"，本批逐族回读注册点补写后复跑为
> **未说明 0 条 / 45 族全覆盖**；从此新增一条指标而不写读法，门禁会直接点名它。
> **方向 B**（文档写了一个代码里不存在的指标名）**刻意不做**：本仓的 `stepby_` 前缀同时是 Docker 网络名
> （`stepby_prod_net`）、Nginx upstream 名（`stepby_backend`）与数据卷名，判方向 B 需要一张"哪些
> `stepby_` 不是指标"的豁免表，而那张表会吸收掉真信号——与"给不可能发生的分支编理由"同一族（⑯(c)）。
> 真要覆盖它，正确动作是把指标名收进一个可枚举的常量清单（代码侧单一事实源），属另批扩张。


**上线核对**：

- [ ] 启动日志确认能力位姿态：全关时打 1 行 INFO「能力位：平台层全部关闭」；
      有开启项时打 **WARN** 并逐条列出 `key=mode` ⇒ **无预期外 WARN**。
- [ ] 每一项开启的能力位，其**服务层已按 `tenant_id` 收窄**（核对
      注册表 `governance::Item::unlocked` 的守卫要求），并运行
      `node scripts/tenant-audit.mjs --full --gate`（PASS）。
      **`--gate` 必须与 `--full` 成对**（批七十四固化）：增量模式一个文件都不扫 ⇒ R1/R2/R9 天然 0 候选
      ⇒ "PASS（基线键 0 → 0）"只说明扫描器这轮什么也没看见；CI 与本清单都以 `--full` 为准，
      且基线 `tenant-audit.json` 必须带 `full: true`，否则门禁直接拒绝比对。
      配套判据自检：`node scripts/tenant-audit.mjs --selftest`（SYNTH_OK）。
- [ ] 关闭能力位后确认「角色菜单授权已同步回收」（保存接口返回成功，且
      原已授权的平台专属菜单从 `sys_role_menu` 移除）。
- [ ] 若开启 `[upload_scan].mode = "http"`：**先用真实样本验证闸门真的生效** ——
      传一个会被判恶意的文件确认返回 400（而非放行）；再停掉扫描端点确认 `fail_closed = true` 时返回 **503**
      （若此时上传仍成功，说明扫描根本没接上，属静默失效）。
- [ ] 若开启 `[risk_control].login_ua_filter`：用 `curl` 直接 POST `/login` 验证被拒（403 + 登录日志留痕）；
      再**用浏览器正常登录一次**验证不误伤日常用户（`strict` 档需额外确认"无 UA 客户端被拒"符合预期）。
- [ ] **敏感操作独立限流（b72，AGENTS C.10）生效后必须双向验证**：① 爆破侧——连续请求
      `/system/user/profile/updatePwd` 至桶满，确认返回 **429 + `Retry-After`**；② 业务侧——打满之后
      `GET /system/user/list` **仍须正常放行**（跨档饿死是 b72 修掉的真实缺陷：桶键曾按 (租户,IP) 全规则共用）；
      ③ 播种侧——`SELECT route_pattern, capacity, refill_per_second FROM sys_rate_limit` 应有 **80** 条敏感档（与代码 `SENSITIVE_LIMIT_TIERS` 常量双向对账，`doc_num_guard.py` 钉住；
      且**管理员调过的配额不被重启覆盖**（`ensure_sensitive_rate_limit_tiers` 只补缺失键）。
- [ ] 若开启 `[health].external_probes = "basic"`：先确认 `/health` 里 `external[]` 的每个 `name` 都有终态
      （不得长期 `SKIPPED` 掩盖"其实没配"），再确认 `externalStatus` 与自身依赖事实相符；
      **压测或让 LB 高频抓取前先看 `probe_cache_ttl_secs`**（缓存 + 轮次互斥失效时探活会放大成对依赖的攻击流量），
      并核对 `stepby_outbound_requests_total{component="probe:…"}` 增速 ≈ 缓存档位下的轮次速率，而非 QPS。

**发布级 CI 门禁（b664，b669 补强，b690 扩为 13 job，b691 扩为 14 job）**：`.github/workflows/ci.yml` 现固定包含 **14 个 job**（prepare / frontend-dist / backend / frontend / compose-config / migration-matrix / tenant-guard / doc-gates / repo-history / security / cold-start / mq-integration / redis-integration / release-gate）：

- `prepare` 从根仓 HEAD 的 `git ls-tree` 解析 `stepby-axum` / `stepby-vue` 精确 gitlink SHA（40 位校验失败即红，**不回退 main**），所有 18 处子仓 checkout 的 `ref` 必须取 `needs.prepare.outputs.axum|vue`；根仓是纯导航仓（无 `.gitmodules`），这样 CI 验证的组合与根仓记录的指针一致。
- `frontend-dist` 按 pinned `stepby-vue` 构建 `pnpm run build:embedded` 并上传 `frontend-dist` artifact（`stepby-vue/dist`，缺失即失败）；`backend`、`migration-matrix`、`cold-start`、`mq-integration`、`redis-integration` 均 `needs` 它并下载到 `stepby-axum/frontend-dist` 后断言 `index.html`——`build.rs`（rust-embed）在 fresh runner 缺此目录会直接 panic（b669 干净 worktree 实测 `cargo check` rc=101）。
- `backend` 运行 `cargo fmt --all -- --check`、`cargo clippy --locked --workspace --all-targets -- -D warnings`、`RUSTDOCFLAGS="-D warnings" cargo doc --locked --no-deps --document-private-items`（docgate 与 GATES 同尺）、`cargo test --locked --workspace`（`RUST_TEST_THREADS=4` 防 2 核 runner 写后读偶发），并检出 pinned `stepby-vue` 验证生成 TS 类型未漂移（另 checkout 根仓 `stepbylabs/stepby` 到 `stepby-root` 并软链父目录 `../docs`/`../scripts`，供 standalone 仓库的跨仓契约单测读取）；`frontend` 先检根仓再检 pinned `stepby-vue`，以 `stepby-vue/scripts/check-vuetsc.mjs`（活性探针 + 逐文件棘轮）代替裸 `vue-tsc`、运行 `scripts/prettier_ratchet.py`、vitest/构建/性能预算；`migration-matrix` 的 SQLite 活库 smoke 使用文件库 `sqlite://target/ci-smoke.db?mode=rwc`（`sqlite::memory:` 在连接池下每连接空库），PostgreSQL 17 / MySQL 8.0 仍走 service 容器；`doc-gates` 安装 `scripts/requirements.txt` 后运行静态矩阵 39 节/文档/手工守卫/Helm 渲染与 nginx 模板校验 + `bash deploy/scripts/preflight-check.sh --selftest`；`repo-history` 以三仓 `fetch-depth: 0` 运行 `dangling_audit.py --selftest`+本体与 `graphifyy[all]==0.9.131` 的 `graphify update .`；`cold-start` 运行 `scripts/ci_zero_config_write_smoke.py`（临时独立 SQLite + 真实 HTTP b652 54 项写链路）；`mq-integration`（b690）安装 Linux 构建依赖（`build-essential cmake libssl-dev libsasl2-dev pkg-config autoconf automake libtool`）后执行 `bash scripts/mq_it_ci.sh run`，拉起真实 RabbitMQ 3-alpine / NATS 2-alpine JetStream / Kafka 3.9.0 多监听器 KRaft 容器并跑 5 正向 + 3 负向真实 broker 联调（timeout 60 分钟）；`redis-integration`（b691）执行 `bash scripts/redis_it_ci.sh run`，拉起真实 `redis:7-alpine` 普通 TLS / 强制 mTLS / 错主机名证书三容器，经生产 `build_redis_client -> init_redis` 跑 3 正向 + 6 负向真实握手与稳定诊断码/fail-fast 断言，随后串行执行 `bash scripts/redis_sentinel_it_ci.sh run`（b692，1 主 1 从 2 哨兵 TLS 真实 FAILOVER 透明刷新 + 未知 master_name fail-fast）与 `bash scripts/redis_cluster_it_ci.sh run`（b693，3 主 3 从 TLS Cluster 分片路由/跨槽管道/SCAN 扇出/Pub/Sub/INFO/真实 FAILOVER，现 11 steps，timeout 45 分钟）；`security` 为显式 `continue-on-error` 软失败（cargo-audit / pnpm audit），不纳入阻断。
- `release-gate`（`if: always()`）聚合除 `security` 外全部阻断 job（现 12 个：prepare / frontend-dist / backend / frontend / compose-config / migration-matrix / tenant-guard / doc-gates / repo-history / cold-start / mq-integration / redis-integration）的 `result`，为分支保护提供单一 required check；全部 job 均带 `timeout-minutes`，`permissions: contents: read`，`concurrency.cancel-in-progress` 仅对 PR 生效（main 提交保留完整验证），并支持 `workflow_dispatch` 手动全量复验。子仓 `stepby-axum` CI 同步给 `backend` 上传 `frontend-dist` artifact 供 `migration-matrix` 消费（补齐其潜在 build.rs panic），`stepby-vue` CI 同步改用 `check-vuetsc.mjs` 并补齐 `workflow_dispatch`/最小权限/timeout。
- `scripts/ci_gate_coverage_guard.py` 按 `run-gates.py` GATES（现 134 把 = **128 条脚本门禁**（含 `.sh` 的 `preflight-check.sh --selftest`）+ **6 条非脚本命令门禁** fmt/clippy/docgate/libtest/migtest/vitest）逐条对账 CI 载体：脚本门禁要求 basename + 全部旗标同现；cargo 命令按语义覆盖（容忍 `--locked`/`-j N`/`--workspace` 超集，`docgate` 必须同 step 有 `RUSTDOCFLAGS: "-D warnings"`）；15 条依赖 live DB/浏览器运行态/未提交 diff/外部日志的门禁带逐条理由豁免；新增门禁若未接 CI 且未豁免会当场判红。`scripts/ci_checkout_guard.py`（b669 扩 L7-L10）同时守卫根仓脚本调用的根 checkout、子仓 checkout 必绑 prepare 输出、编译根 crate 的 job 必消费 `frontend-dist`、以及 workflow_dispatch/最小权限/timeout/PR-only 取消/`release-gate` 聚合契约。
- 本地可复现验证：`python -c "import yaml; d=yaml.safe_load(open('.github/workflows/ci.yml')); ..."`（b693 实测 14 job / redis-integration 11 steps / release-gate needs 12）、`python scripts/ci_checkout_guard.py --selftest`/本体、`ci_gate_coverage_guard.py --selftest`/本体、`ci_lockfile_guard.py --selftest`/本体均 EXIT=0（`_logs/b693_guards.log`）；M4 真实 broker 联调本地执行 `bash scripts/mq_it_ci.sh run`（`run|up|test|down`，b690 本机全流程 8/8 PASS，见 `stepby-axum/docs/testing-guide.md` b690 附录）；E3 Redis TLS/mTLS 与启动诊断联调本地执行 `bash scripts/redis_it_ci.sh run`（`run|up|test|down`，b691 本机全流程 9/9 PASS，见 `stepby-axum/docs/testing-guide.md` b691 附录）；E3 Redis Sentinel 多主机故障切换本地执行 `bash scripts/redis_sentinel_it_ci.sh run`（`run|up|test|down`，b692 本机全流程 2/2 PASS，b693 回环代理模式复验 2/2 PASS，见 b692/b693 附录）；E3 Redis Cluster 分片拓扑本地执行 `bash scripts/redis_cluster_it_ci.sh run`（`run|up|test|down`，b693 本机全流程 3/3 PASS，见 b693 附录）。根仓已于 b694 推送到公共仓 `stepbylabs/stepby` 并在真实 GitHub Actions 上连续执行多轮（首轮 run `53031454048` → `53034338032` → `53042285091` → `53043891254` → `53047432058` → 收敛轮 `53049874314` → `53053225923`（Doc & test-surface gates success）→ 终轮 `53053409693`，Linux runner 专属失败、clean-clone `recovery_gap.py`、fresh-clone `view_reachability_selftest.py`/`e2e_skip_anchor_audit.py`/`main-feature-diff.mjs` 夹具化、`MarkdownEditor` teardown 竞态、根仓安全流水线、截断 JWT 占位豁免与依赖安全扫描逐条修复，详见 `docs/optimization/admin-console-audit-2026-12-18-b694.md` §4）；`security` 为软失败（`ci.yml` security(node) 以 `--audit-level=high` 通过、生产依赖剩余 8 条 low/moderate 告警，`security.yml` 非 prod pnpm-audit 22 条均记入 b694 §5）。live DB/浏览器运行态/真实外部服务不在 PR CI 内 mock，须在受控运行态环境实测。
