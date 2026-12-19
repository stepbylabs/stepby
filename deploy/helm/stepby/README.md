# stepby Helm Chart

后端（Rust axum）+ 前端（nginx 托管 SPA）的 Kubernetes 部署图表。数据库与 Redis **不**由本 chart
安装：用托管实例，或另行部署 `deploy/docker-compose.db.yml` / 自己的 StatefulSet，再把连接串交给 chart。

> 本目录内容与 `deploy/helm/stepby/templates/*` 的大部分正文是**重建**产物（原文件在工作区误删中
> 丢失，且恢复通道里没有它们的正文），规格来自仓内既有契约：`deploy/README.md` 第 2/3/4/7 节、
> `README.md` 特性段、`stepby-vue/nginx.conf`、`stepby-vue/tests/e2e/RUN-RECIPE.md` §(4)。

## 快速开始

```bash
helm upgrade --install stepby deploy/helm/stepby \
  --set ingress.enabled=true \
  --set ingress.host=stepby.example.com \
  --set ingress.className=nginx \
  --set ingress.tlsSecretName=my-tls \
  --set database.url="postgres://stepby:pass@stepby-postgres:5432/stepby" \
  --set redis.url="redis://:pass@stepby-redis:6379/0" \
  --set jwt.secret="<至少 32 字符的强随机密钥>" \
  --set jwt.configEncKey="<至少 32 字符，参数敏感项/License Key 加密用>"
```

生产更推荐**引用现成 Secret**（`--set` 的值会明文留在 `helm get values` 与 release secret 里）：

```bash
kubectl -n stepby create secret generic stepby-stepby-secret \
  --from-literal=DATABASE_URL='postgres://...' \
  --from-literal=REDIS_URL='redis://...' \
  --from-literal=JWT_SECRET='...' \
  --from-literal=CONFIG_ENC_KEY='...'
helm upgrade --install stepby deploy/helm/stepby --set database.existingSecret=stepby-stepby-secret
```

`database.existingSecret` 指向的 Secret 必须同时含 `DATABASE_URL` / `REDIS_URL` / `JWT_SECRET` /
`CONFIG_ENC_KEY` 四个键（键名可用 `*.urlSecretKey` / `jwt.secretKey` 改）。刻意不做"每个凭据各指
一个 Secret"——四处各指一处时，漏配一处会静默回落到另一个来源。

**外部 Secret 轮转（b294）**：Helm 渲染时看不到集群里既有 Secret 的内容，`checksum/secret` 只覆盖
chart 自建的 `secret.yaml`。用 `database.existingSecret` / `mail.existingSecret` /
`storageMode.s3.credentialsExistingSecret` / `extraEnvFromSecretKeys` 注入凭据时，外部 Secret 里
口令轮换后单跑 `helm upgrade` **不会滚动 Pod**（注解没变），运行中的容器继续用旧 env，旧凭据一旦
被吊销就全线连库失败。轮转时把新内容（或其哈希）传给 `externalSecretsChecksum` 触发滚动：

```bash
helm upgrade --install stepby deploy/helm/stepby \
  --set database.existingSecret=stepby-stepby-secret \
  --set externalSecretsChecksum="$(kubectl get secret stepby-stepby-secret -o json | sha256sum | cut -d' ' -f1)"
```

留空 = 现状（不新增注解），既有部署零行为变化。`scripts/helm_render_matrix.py` 钉住"内容变化 ⇒
注解变化、留空 ⇒ 无注解"，防止该集成点变成写了没接线的假开关。

**外部 APM / OTLP 导出（b646）**：后端默认 `[monitor.otlp] mode="off"`，需要接入时通过 chart 的
`extraEnv` 传 `OTEL_EXPORTER_OTLP_ENDPOINT` / `OTEL_SERVICE_NAME`（设置端点且未显式写 mode 时启动会
自动启用 `otlp-http`），把 `OTEL_EXPORTER_OTLP_HEADERS`（`key=value,...`）及可选按信号头放在外部
Secret 中并用 `extraEnvFromSecretKeys` 注入；鉴权头不进 Settings、不落日志，轮转外部 Secret 时
同样用 `externalSecretsChecksum` 触发滚动。不配置即零出站。

**国密与全链路加密（b647）**：`config.encryptionAlgorithm`（默认 `aes256gcm`，可设 `sm4gcm`）
与 `config.requireHttps`（默认 `false`）分别渲染为 `ENCRYPTION_ALGORITHM` / `REQUIRE_HTTPS`。开启
`sm4gcm` 前须在外部 Secret 配置强 `CONFIG_ENC_KEY`；开启 `requireHttps` 时 `config.trustedProxies`
不能为空，且流量入口必须终止 TLS/TLCP 并把 `X-Forwarded-Proto: https` 传给后端。chart 前端 Nginx
仅监听 80 并在各反代 location 覆写 `X-Forwarded-Proto $scheme`：若 Ingress 终止 TLS 后再以 HTTP
访问前端 Nginx，`$scheme` 仍是 `http`，此时应让入口直接终止于支持国密的前端 Nginx/国密网关，或保持
`requireHttps=false` 并只在网络层隔离后端端口。备份加密可用 `extraEnv` 传
`BACKUP_ENCRYPTION=sm4gcm` 并用 `extraEnvFromSecretKeys` 注入 `BACKUP_ENCRYPTION_KEY`（及轮换期
`BACKUP_ENCRYPTION_KEY_PREVIOUS`），避免明文落 values。SM2/TLCP 证书与握手由外部国密网关承担，
应用内不内置 TLCP 协议栈；`sm4gcm` 需强 `CONFIG_ENC_KEY` 且非法/缺失密钥启动期 fail-closed。

**密钥外部化与基础设施 TLS/KMS（b649）**：`secrets.provider` 三档 `env`（默认，读
`CONFIG_ENC_KEY(_PREVIOUS)` / `BACKUP_ENCRYPTION_KEY(_PREVIOUS)`，与存量等价）| `file`（从
`secrets.fileDir` 挂载目录读 `config_enc_key` / `config_enc_key_previous` /
`backup_encryption_key` / `backup_encryption_key_previous` 四个可选文件，对应 K8s Secret、Vault
Agent 或云 KMS/HSM CSI secret-sync 写盘的等价接入）| `vault`（`secrets.vaultAddr` +
`secrets.vaultTokenExistingSecret` 注入的 `VAULT_TOKEN` 读 HashiCorp Vault KV v2；远程地址必须
https，回环地址允许 http，chart 拒绝把 Vault Token 写进 values）。`provider=file|vault` 时模板
不再注入 `CONFIG_ENC_KEY(_PREVIOUS)`，避免"已切外部源但环境变量仍覆盖"的分裂。`tls.database` /
`tls.redis` 的 `mode` 为 `url`（默认，沿用连接串 sslmode/ssl-mode）| `disable` | `verify_full`，
`tls.egress` 的 `mode` 为 `system`（默认，系统根证书）| `custom_ca`（必填 `caFile`）| `mtls`
（必填 `caFile` + `clientCertFile` + `clientKeyFile`），统一作用于 HTTP 出站、SMTP 与 Vault 客户端；
冲突模式、缺失/不匹配的证书材料或 `system` 档传证书路径均由后端启动期 fail-closed 拒绝。证书与
密钥文件由运维通过卷挂载进容器（chart 不代为创建 Secret），`helm_values_audit.py --gate` 对这
20 个新 env（`VAULT_TOKEN_FILE` 不走 Helm env，Vault Token 统一通过外部 Secret 注入 `VAULT_TOKEN`）与 values/模板做三方对账。

## 装出来的东西

| 对象 | 名称 | 说明 |
|---|---|---|
| Deployment | `backend` | 镜像 `stepby-backend:<AppVersion>`，`/health` 三段探针（startup/liveness/readiness） |
| Deployment | `frontend` | 镜像 `stepby-vue:<AppVersion>`，挂 `default.conf` ConfigMap 覆写镜像内 nginx 配置 |
| Service | `backend:8080`、`frontend:80` | 固定名，前端 nginx 的上游就是 `backend:{{ .Values.service.port }}` |
| ConfigMap | `<fullname>-nginx` | nginx 站点规则（`/prod-api`、`/oauth2`、`/ws`、`/uploads`、SPA 兜底、SW 禁缓存、`.map` deny） |
| Secret | `<fullname>-secret` | 仅在 values 里直接给了明面值时创建 |
| PVC | `<fullname>-uploads` / `-backups` / `-data` | 分别对应 `persistence.{uploads,backups,data}` |
| HPA | `backend` | `autoscaling.enabled`，CPU/内存双指标 |
| Ingress | `<fullname>` | `ingress.{enabled,className,host,tlsSecretName}` |
| ServiceAccount | `<fullname>-sa` | 不挂任何 RBAC，`automountServiceAccountToken=false` |

## 必须知道的几个口径

1. **`backend` / `frontend` 是固定名**（`backendName` / `frontendName`）。集群内 DNS、
   `stepby-vue/nginx.conf` 的上游、compose 服务名三者一致。改它必须同步改
   `templates/configmap-nginx.yaml` 与 `RUN-RECIPE.md` §(4) 的校验步骤。
2. **`config.trustedProxies` 是上线硬要求**（MT-4）。留空时后端不采信 `X-Forwarded-For` /
   `X-Tenant-Code` / Host→租户映射，多租户域名链路会**静默**回落平台租户。chart 把它渲染成
   `TRUSTED_PROXIES` 环境变量（逗号分隔 CIDR）。
3. **环境变量名以 `stepby-axum/src/config/settings.rs` 的 `apply_env_overrides()` 为单一事实源**。
   `scripts/helm_values_audit.py` 的 E 判据会核对：chart 设了而 settings.rs 不读的名字 ⇒ 判缺陷
   （历史上 `STEPBY_METRICS_TOKEN` 就是这种假旋钮，真实名是 `MONITOR_METRICS_TOKEN`）。
4. **`values.yaml` 里每个键都必须被消费**，模板里每个 `.Values.x.y` 都必须存在——两个方向都由
   `scripts/helm_values_audit.py` 检查，`--selftest` 负责证明这三条判据真的会红。
5. **默认单副本**（`replicaCount: 1` + `autoscaling.enabled: false`）：后端有状态（WS 长连接 +
   内置定时任务），uploads/backups 是 RWO PVC、所有副本挂同一 claimName，多节点集群下第 2
   副本会永久 Pending。要多副本必须**同时**做三件事：① 显式调 `replicaCount` / HPA
   `minReplicas`；② 上传/备份卷切 RWX（NFS/CephFS）或关 PVC 改 S3 档（`config.uploadBackend=s3`
   + `storageMode.s3.*`，凭据只走 `credentialsExistingSecret`）；③ 后端置
   `[scheduler].cluster_mode=leader` + `[rate_limit].mode=redis`（见 `deploy/README.md`）。
   `scripts/helm_values_audit.py` 的 **RWO × 多副本结构判据**会拦住只做 ① 不做 ② 的自相矛盾配置。
6. 应用内备份（`/system/backup`）写 `<工作目录>/backups/` 并按 `RETAIN_SUCCESS_BACKUPS` 轮转，
   容器形态必须挂 `persistence.backups`，否则 Pod 重建即丢备份。

## 校验（本 chart 的交付判据，全部可复跑）

```bash
# 1) lint（默认 values + 严格模式）
docker run --rm -v "$PWD/deploy/helm/stepby:/chart" alpine/helm:3.14.4 lint /chart --strict

# 2) 渲染矩阵：7 个正向形态 + 3 个必须失败的反例，产物逐份 YAML 解析并禁止 <no value>
python scripts/helm_render_matrix.py

# 3) values ↔ 模板 ↔ 后端 env 三方同源核对（含判据自检）
python scripts/helm_values_audit.py --selftest
python scripts/helm_values_audit.py --gate

# 4) Helm 变体的 nginx 配置：渲染出的 default.conf 必须 nginx -t 通过，
#    且与 stepby-vue/nginx.conf 的指令集逐条一致
python scripts/helm_nginx_conf_render_check.py
```
