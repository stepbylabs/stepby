{{/* =============================================================
  stepby chart 命名与标签助手
  注意：`stepby.backendName` / `stepby.frontendName` 是**稳定工作负载名**，
  被 stepby-vue/nginx.conf 的 Helm 变体（templates/configmap-nginx.yaml）当上游域名用，
  也和 compose 服务名保持一致。改这两个 helper 的输出等于改集群 DNS 名，
  必须同步改 configmap-nginx 与 RUN-RECIPE §(4) 的校验步骤。
============================================================= */}}

{{- define "stepby.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "stepby.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "stepby.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "stepby.backendName" -}}
{{- default "backend" .Values.backendName -}}
{{- end -}}

{{- define "stepby.frontendName" -}}
{{- default "frontend" .Values.frontendName -}}
{{- end -}}

{{/* 镜像标签：留空回落 Chart.AppVersion，保证不 --set image.tag 也能渲染出可跑的值 */}}
{{- define "stepby.backendImage" -}}
{{- printf "%s:%s" .Values.image.repository (default .Chart.AppVersion .Values.image.tag) -}}
{{- end -}}

{{- define "stepby.frontendImage" -}}
{{- printf "%s:%s" .Values.frontendImage.repository (default .Chart.AppVersion .Values.frontendImage.tag) -}}
{{- end -}}

{{- define "stepby.labels" -}}
helm.sh/chart: {{ include "stepby.chart" . }}
{{ include "stepby.selectorLabels" . }}
app.kubernetes.io/version: {{ default .Chart.AppVersion .Values.image.tag | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: stepby
{{- end -}}

{{- define "stepby.selectorLabels" -}}
app.kubernetes.io/name: {{ include "stepby.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "stepby.backendSelectorLabels" -}}
{{ include "stepby.selectorLabels" . }}
app.kubernetes.io/component: backend
{{- end -}}

{{- define "stepby.frontendSelectorLabels" -}}
{{ include "stepby.selectorLabels" . }}
app.kubernetes.io/component: frontend
{{- end -}}

{{- define "stepby.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (printf "%s-sa" (include "stepby.fullname" .)) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{/* chart 自建 Secret 的名字（只装 chart 收到的那些值） */}}
{{- define "stepby.chartSecretName" -}}
{{- printf "%s-secret" (include "stepby.fullname" .) -}}
{{- end -}}

{{/* 连接凭据（DATABASE_URL/REDIS_URL/JWT_SECRET/CONFIG_ENC_KEY）的来源：
     operator 给了现成 Secret ⇒ 用它；否则用 chart 自建的那个；两者都没有 ⇒ 渲染失败。
     曾经的做法是"没给也照样渲染"，产物指向一个不存在的 Secret ⇒ `kubectl apply` 全绿、
     Pod 永远卡在 CreateContainerConfigured，那是最坏的"看起来成功了"。 */}}
{{- define "stepby.secretName" -}}
{{- if .Values.database.existingSecret -}}
{{- .Values.database.existingSecret -}}
{{- else if or .Values.database.url .Values.redis.url .Values.jwt.secret .Values.jwt.configEncKey -}}
{{- include "stepby.chartSecretName" . -}}
{{- else -}}
{{- fail "必须提供 database.url（chart 自建 Secret）或 database.existingSecret（引用现成 Secret）之一；都不给时后端会 fail-closed 拒绝启动" -}}
{{- end -}}
{{- end -}}

{{/* 是否需要建 Secret：任一"值型"配置存在就要建（含与连接串无关的邮件口令/指标令牌） */}}
{{- define "stepby.hasChartSecret" -}}
{{- if or .Values.database.url .Values.redis.url .Values.jwt.secret .Values.jwt.configEncKey .Values.mail.password .Values.config.metricsToken -}}true{{- end -}}
{{- end -}}

{{/* =============================================================
  后端环境变量注入块。
  ⚠️ 这里的每一个变量名都必须能在 `stepby-axum/src/config/settings.rs`
  的 `apply_env_overrides()` 里找到对应 `std::env::var("...")`，否则就是个
  看着能调、实则不起作用的假旋钮（首轮重建时就发现 prod compose 设的
  `STEPBY_METRICS_TOKEN` 后端从不读，真实名是 `MONITOR_METRICS_TOKEN`）。
  新增旋钮前先去 settings.rs 确认；新增后由 scripts/helm_values_audit.py
  与 settings.rs 的 env 清单交叉核对。
============================================================= */}}
{{- define "stepby.env" -}}
- name: DATABASE_URL
  valueFrom:
    secretKeyRef:
      name: {{ include "stepby.secretName" . }}
      key: {{ required "database.urlSecretKey 必填" .Values.database.urlSecretKey }}
- name: REDIS_URL
  valueFrom:
    secretKeyRef:
      name: {{ include "stepby.secretName" . }}
      key: {{ .Values.redis.urlSecretKey }}
- name: JWT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ include "stepby.secretName" . }}
      key: {{ .Values.jwt.secretKey }}
- name: CONFIG_ENC_KEY
  valueFrom:
    secretKeyRef:
      name: {{ include "stepby.secretName" . }}
      key: {{ .Values.jwt.configEncKeySecretKey }}
{{- if .Values.jwt.configEncKeyPrevious }}
- name: CONFIG_ENC_KEY_PREVIOUS
  valueFrom:
    secretKeyRef:
      name: {{ include "stepby.secretName" . }}
      key: {{ .Values.jwt.configEncKeyPreviousSecretKey }}
{{- end }}
- name: SERVER_HOST
  value: "0.0.0.0"
- name: SERVER_PORT
  value: {{ .Values.service.port | quote }}
- name: JWT_EXPIRE_HOURS
  value: {{ .Values.config.jwtExpireHours | quote }}
- name: RUST_LOG
  value: {{ .Values.config.rustLog | quote }}
- name: TZ
  value: "Asia/Shanghai"
- name: PERMISSION_DENY_BY_DEFAULT
  value: {{ .Values.config.permissionDenyByDefault | quote }}
- name: DOCS_ENABLED
  value: {{ .Values.config.docsEnabled | quote }}
- name: TRUSTED_PROXIES
  value: {{ join "," .Values.config.trustedProxies | quote }}
# b647：数据加密算法与入站 HTTPS 强约束（默认值分别为 aes256gcm / false，存量零变化）
- name: ENCRYPTION_ALGORITHM
  value: {{ .Values.config.encryptionAlgorithm | quote }}
- name: REQUIRE_HTTPS
  value: {{ .Values.config.requireHttps | quote }}
- name: UPLOAD_BACKEND
  value: {{ .Values.config.uploadBackend | quote }}
- name: CACHE_MODE
  value: {{ .Values.config.sharedStore | quote }}
- name: RATE_LIMIT_MODE
  value: {{ .Values.config.rateLimitMode | quote }}
- name: LOG_RETENTION_DAYS
  value: {{ .Values.config.logRetentionDays | quote }}
- name: SSO_ENABLED
  value: {{ .Values.config.ssoEnabled | quote }}
{{- if .Values.config.ssoIssuer }}
- name: SSO_ISSUER
  value: {{ .Values.config.ssoIssuer | quote }}
{{- end }}
{{- /* b348：SSO 不透明令牌 TTL（与 compose 同形态）；0 = 代码缺省不注入 */}}
{{- if .Values.config.ssoAccessTokenTtlSecs }}
- name: SSO_ACCESS_TOKEN_TTL_SECS
  value: {{ .Values.config.ssoAccessTokenTtlSecs | quote }}
{{- end }}
{{- if .Values.config.corsOrigins }}
- name: CORS_ORIGINS
  value: {{ join "," .Values.config.corsOrigins | quote }}
{{- end }}
{{- if .Values.config.metricsToken }}
- name: MONITOR_METRICS_TOKEN
  valueFrom:
    secretKeyRef:
      name: {{ include "stepby.chartSecretName" . }}
      key: {{ .Values.config.metricsTokenSecretKey }}
{{- else if .Values.config.metricsTokenExistingSecret }}
- name: MONITOR_METRICS_TOKEN
  valueFrom:
    secretKeyRef:
      name: {{ .Values.config.metricsTokenExistingSecret }}
      key: {{ .Values.config.metricsTokenSecretKey }}
{{- end }}
{{- if .Values.mail.password }}
- name: MAIL_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ include "stepby.chartSecretName" . }}
      key: {{ .Values.mail.passwordSecretKey }}
{{- else if .Values.mail.existingSecret }}
{{- /* b315 D1：只给 existingSecret（口令在外部 Secret 里、password 留空）也是合法路径，
        与上面 MONITOR_METRICS_TOKEN 的 if/else if 同口径。此前把整个块包在 if password 里，
        只在 name 处用 existingSecret 作 default ⇒ 单独给 existingSecret 时该分支根本不进，
        MAIL_PASSWORD 不注入、邮件静默认证失败，而 helm get values 仍显示已配置。 */}}
- name: MAIL_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Values.mail.existingSecret }}
      key: {{ .Values.mail.passwordSecretKey }}
{{- end }}
{{- if eq .Values.config.uploadBackend "s3" }}
{{- if not .Values.storageMode.s3.credentialsExistingSecret }}
{{- fail "config.uploadBackend=s3 时必须设置 storageMode.s3.credentialsExistingSecret（S3 凭据只能走 Secret，不能写进 values）" }}
{{- end }}
- name: S3_ACCESS_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.storageMode.s3.credentialsExistingSecret }}
      key: {{ .Values.storageMode.s3.accessKeySecretKey }}
- name: S3_SECRET_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.storageMode.s3.credentialsExistingSecret }}
      key: {{ .Values.storageMode.s3.secretKeySecretKey }}
- name: S3_ENDPOINT
  value: {{ required "s3 档必须给 storageMode.s3.endpoint" .Values.storageMode.s3.endpoint | quote }}
- name: S3_REGION
  value: {{ .Values.storageMode.s3.region | quote }}
- name: S3_BUCKET
  value: {{ required "s3 档必须给 storageMode.s3.bucket" .Values.storageMode.s3.bucket | quote }}
- name: S3_PUBLIC_ENDPOINT
  value: {{ .Values.storageMode.s3.publicEndpoint | quote }}
- name: S3_PATH_STYLE
  value: {{ .Values.storageMode.s3.pathStyle | quote }}
{{- end }}
{{- if .Values.webauthn.rpId }}
- name: WEBAUTHN_RP_ID
  value: {{ .Values.webauthn.rpId | quote }}
- name: WEBAUTHN_ORIGIN
  value: {{ required "设置 webauthn.rpId 时必须同时设置 webauthn.origin" .Values.webauthn.origin | quote }}
{{- end }}
{{- range $k, $v := .Values.extraEnv }}
- name: {{ $k | quote }}
  value: {{ $v | quote }}
{{- end }}
{{- range .Values.extraEnvFromSecretKeys }}
- name: {{ .key | quote }}
  valueFrom:
    secretKeyRef:
      name: {{ required "extraEnvFromSecretKeys[].name 必填" .name | quote }}
      key: {{ .key | quote }}
{{- end }}
{{- end -}}
