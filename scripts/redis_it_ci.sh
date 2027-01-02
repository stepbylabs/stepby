#!/usr/bin/env bash
# Stepby E3 Redis TLS/mTLS 真实握手联调编排（b691）
#
# 用途：用同一份脚本在 CI（ubuntu-latest）与本地（Git Bash / Linux）拉起
#   redis:7-alpine 三台真实容器（普通 TLS / 强制 mTLS / 错主机名证书），执行
#   stepby-axum 的 #[ignore] 真实 TLS 集成测试（走生产 build_redis_client -> init_redis）：
#   - 正向 3：verify_full 自动升级、url 模式 rediss+CA、verify_full mTLS
#   - 负向 6：错 CA / 未配置 CA / 主机名不符 / 缺客户端证书 / 错口令 / 端口拒绝连接
#   负向场景同时断言稳定诊断码与 fail-fast 时延（b691：细粒度启动诊断 + 单次预检）。
#
# 子命令：run（up + test + 退出清理，CI 默认）、up（只拉起并等待就绪）、
#         test（复用已拉起容器跑测试）、down（强制清理）。
# 依赖：docker（daemon 可用）、openssl、cargo。
# 仅测试环境临时凭据，非生产配置。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AXUM="$ROOT/stepby-axum"
WORK="${REDIS_IT_WORK_DIR:-$ROOT/_logs/redis_it_ci}"
PREFIX="${REDIS_IT_CONTAINER_PREFIX:-stepby-redis-it}"
TLS_NAME="${PREFIX}-tls"
MTLS_NAME="${PREFIX}-mtls"
BADHOST_NAME="${PREFIX}-badhost"

# 端口全部可覆盖：默认避开本机生产 Redis 6379 与 b687 已清理的 16379..16381。
TLS_PORT="${REDIS_IT_TLS_PORT:-16479}"
MTLS_PORT="${REDIS_IT_MTLS_PORT:-16480}"
BADHOST_PORT="${REDIS_IT_BADHOST_PORT:-16481}"
# 用于「端口拒绝连接」负向场景：固定高位端口且确保本脚本不会启动监听。
REFUSED_PORT="${REDIS_IT_REFUSED_PORT:-16499}"

REDIS_IMAGE="${REDIS_IT_REDIS_IMAGE:-redis:7-alpine}"
# 测试环境临时凭据（仅本地/CI 临时 Redis 容器，不进生产配置）。
REDIS_PASSWORD="stepby-test-redis-password"
WRONG_PASSWORD="stepby-test-redis-wrong-password"

TEST_FILTER="db::redis::tests::redis_tls_it_real_handshake"
FAIL_FAST_MAX_MS="${REDIS_IT_FAIL_FAST_MAX_MS:-3500}"

# Git Bash / MSYS：仅对 docker 调用关闭 MSYS 参数路径转换；宿主挂载路径走 host_path()。
IS_MSYS=0
case "$(uname -s 2>/dev/null || true)" in
  MINGW*|MSYS*|CYGWIN*) IS_MSYS=1 ;;
esac

docker() {
  if [ "$IS_MSYS" = "1" ]; then
    MSYS_NO_PATHCONV=1 command docker "$@"
  else
    command docker "$@"
  fi
}

host_path() {
  if command -v cygpath >/dev/null 2>&1; then
    case "$(uname -s 2>/dev/null || true)" in
      MINGW*|MSYS*|CYGWIN*) cygpath -m "$1"; return 0 ;;
    esac
  fi
  printf '%s\n' "$1"
}

need() {
  type -P "$1" >/dev/null 2>&1 || {
    echo "redis_it_ci: 缺少依赖命令：$1" >&2
    exit 1
  }
}

# 传给 openssl 的文件路径：MSYS 下 openssl_cmd 关闭了路径转换（避免 -subj 的 /CN= 被改写），
# 因此文件参数必须显式换成 Windows 风格（C:/...）；Linux 原样返回。
winpath() {
  if [ "$IS_MSYS" = "1" ] && command -v cygpath >/dev/null 2>&1; then
    cygpath -m "$1"
    return 0
  fi
  printf '%s\n' "$1"
}

openssl_cmd() {
  # MSYS/Git Bash 会改写形如 /CN=... 的 -subj 参数（子进程收到 C:/Program Files/Git/CN=...）；
  # 旧写法 `//CN=...` 在本机 OpenSSL 3.5 下会产出空 Subject/Issuer 的非合规证书。
  # 这里仅对 openssl 调用关闭路径转换并显式传 Windows 风格文件路径（Linux 无副作用）。
  local rc=0
  if [ "$IS_MSYS" = "1" ]; then
    MSYS_NO_PATHCONV=1 openssl "$@" >/dev/null 2>"$WORK/openssl.err" || rc=$?
  else
    openssl "$@" >/dev/null 2>"$WORK/openssl.err" || rc=$?
  fi
  if [ "$rc" -ne 0 ]; then
    echo "redis_it_ci: openssl 执行失败（详见 ${WORK}/openssl.err）" >&2
    sed 's/^/  /' "$WORK/openssl.err" >&2 || true
    return 1
  fi
}

cleanup() {
  docker rm -f "$TLS_NAME" "$MTLS_NAME" "$BADHOST_NAME" >/dev/null 2>&1 || true
}

exit_guard() {
  local rc=$?
  if [ "${REDIS_IT_KEEP:-0}" = "1" ] && [ "$rc" -ne 0 ]; then
    echo "redis_it_ci: REDIS_IT_KEEP=1，保留容器（${TLS_NAME} / ${MTLS_NAME} / ${BADHOST_NAME}）与 ${WORK} 供排障" >&2
    return 0
  fi
  if [ "${MODE:-}" = "up" ] && [ "$rc" -eq 0 ]; then
    return 0
  fi
  cleanup
}

gen_certs() {
  local dir="$1"
  mkdir -p "$dir"
  local d
  d="$(winpath "$dir")"
  # 服务端证书 SAN 同时覆盖 DNS:localhost 与 IP:127.0.0.1，供普通 TLS 与 mTLS 正向使用。
  openssl_cmd req -x509 -newkey rsa:2048 -nodes -keyout "$d/ca.key" -out "$d/ca.pem" \
    -days 2 -subj "/CN=stepby-redis-it-ca" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "subjectKeyIdentifier=hash"
  openssl_cmd req -newkey rsa:2048 -nodes -keyout "$d/server.key" -out "$d/server.csr" \
    -subj "/CN=localhost"
  cat > "$dir/server.ext" <<'EOF'
subjectAltName=DNS:localhost,IP:127.0.0.1
extendedKeyUsage=serverAuth
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF
  openssl_cmd x509 -req -in "$d/server.csr" -CA "$d/ca.pem" -CAkey "$d/ca.key" \
    -CAcreateserial -out "$d/server.pem" -days 2 -extfile "$d/server.ext"

  openssl_cmd req -newkey rsa:2048 -nodes -keyout "$d/client.key" -out "$d/client.csr" \
    -subj "/CN=stepby-redis-it-client"
  cat > "$dir/client.ext" <<'EOF'
extendedKeyUsage=clientAuth
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF
  openssl_cmd x509 -req -in "$d/client.csr" -CA "$d/ca.pem" -CAkey "$d/ca.key" \
    -CAserial "$d/ca.srl" -out "$d/client.pem" -days 2 -extfile "$d/client.ext"

  # 错主机名证书：只签 DNS:localhost（容器就绪探针用 localhost 可连），
  # 测试用 127.0.0.1 连接即触发 hostname mismatch（差分只变连接主机名）。
  openssl_cmd req -newkey rsa:2048 -nodes -keyout "$d/badhost.key" -out "$d/badhost.csr" \
    -subj "/CN=localhost"
  cat > "$dir/badhost.ext" <<'EOF'
subjectAltName=DNS:localhost
extendedKeyUsage=serverAuth
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF
  openssl_cmd x509 -req -in "$d/badhost.csr" -CA "$d/ca.pem" -CAkey "$d/ca.key" \
    -CAserial "$d/ca.srl" -out "$d/badhost.pem" -days 2 -extfile "$d/badhost.ext"

  openssl_cmd req -x509 -newkey rsa:2048 -nodes -keyout "$d/wrong-ca.key" -out "$d/wrong-ca.pem" \
    -days 2 -subj "/CN=stepby-redis-it-wrong-ca" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign"
  # 仅临时测试 broker 的自签材料（不含任何生产密钥）；Linux 容器内 redis 用户需可读。
  chmod 755 "$dir"
  chmod 644 "$dir"/*.key "$dir"/*.pem
}

wait_redis_tls() {
  local name="$1" port="$2" extra="$3" label="$4"
  local i
  for i in $(seq 1 60); do
    # shellcheck disable=SC2086
    if docker exec "$name" redis-cli --no-auth-warning --tls --cacert /tls/ca.pem $extra \
      -h localhost -p 6379 -a "$REDIS_PASSWORD" ping 2>/dev/null | grep -q PONG; then
      return 0
    fi
    if [ "$(docker inspect -f '{{.State.Running}}' "$name" 2>/dev/null || true)" != "true" ]; then
      break
    fi
    sleep 1
  done
  echo "redis_it_ci: ${label} 在 60s 内未就绪（127.0.0.1:${port}）" >&2
  docker logs --tail 60 "$name" >&2 || true
  return 1
}

up() {
  need docker
  need openssl
  cleanup
  rm -rf "$WORK"
  mkdir -p "$WORK/certs"
  echo "redis_it_ci: 生成自签 CA / 服务端 / 客户端 / 错主机名 / 错 CA 证书（${WORK}）"
  gen_certs "$WORK/certs"

  local host_certs
  host_certs="$(host_path "$WORK/certs")"

  echo "redis_it_ci: 启动 Redis TLS (127.0.0.1:${TLS_PORT}) / mTLS (${MTLS_PORT}) / badhost (${BADHOST_PORT})"
  # b694（sentinel/cluster 脚本同族加固）：不带 --rm——容器异常退出时 wait_redis_tls 的
  # `docker logs` 才能拿到根因；生命周期统一交给 cleanup()（run/up 模式都有 trap exit_guard 兜底）。
  docker run -d --name "$TLS_NAME" \
    -p "127.0.0.1:${TLS_PORT}:6379" \
    -v "${host_certs}:/tls:ro" \
    "$REDIS_IMAGE" redis-server --port 0 --tls-port 6379 \
    --tls-cert-file /tls/server.pem --tls-key-file /tls/server.key \
    --tls-ca-cert-file /tls/ca.pem --tls-auth-clients no \
    --requirepass "$REDIS_PASSWORD" --save '' --appendonly no >/dev/null
  docker run -d --name "$MTLS_NAME" \
    -p "127.0.0.1:${MTLS_PORT}:6379" \
    -v "${host_certs}:/tls:ro" \
    "$REDIS_IMAGE" redis-server --port 0 --tls-port 6379 \
    --tls-cert-file /tls/server.pem --tls-key-file /tls/server.key \
    --tls-ca-cert-file /tls/ca.pem --tls-auth-clients yes \
    --requirepass "$REDIS_PASSWORD" --save '' --appendonly no >/dev/null
  docker run -d --name "$BADHOST_NAME" \
    -p "127.0.0.1:${BADHOST_PORT}:6379" \
    -v "${host_certs}:/tls:ro" \
    "$REDIS_IMAGE" redis-server --port 0 --tls-port 6379 \
    --tls-cert-file /tls/badhost.pem --tls-key-file /tls/badhost.key \
    --tls-ca-cert-file /tls/ca.pem --tls-auth-clients no \
    --requirepass "$REDIS_PASSWORD" --save '' --appendonly no >/dev/null

  wait_redis_tls "$TLS_NAME" "$TLS_PORT" "" "Redis TLS" || return 1
  wait_redis_tls "$MTLS_NAME" "$MTLS_PORT" "--cert /tls/client.pem --key /tls/client.key" "Redis mTLS" || return 1
  wait_redis_tls "$BADHOST_NAME" "$BADHOST_PORT" "" "Redis badhost" || return 1
  echo "redis_it_ci: 三台真实 Redis TLS 容器已就绪"
}

run_case() {
  local label="$1" url="$2" mode="$3" ca="$4" cert="$5" key="$6" expect="$7"
  local reason="${8:-}" max_ms="${9:-}"
  echo "==> redis_it_ci: ${label}"
  (
    cd "$AXUM"
    env \
      STEPBY_REDIS_TLS_IT_URL="$url" \
      STEPBY_REDIS_TLS_IT_MODE="$mode" \
      STEPBY_REDIS_TLS_IT_CA_FILE="$ca" \
      STEPBY_REDIS_TLS_IT_CERT_FILE="$cert" \
      STEPBY_REDIS_TLS_IT_KEY_FILE="$key" \
      STEPBY_REDIS_TLS_IT_EXPECT="$expect" \
      STEPBY_REDIS_TLS_IT_EXPECT_REASON="$reason" \
      STEPBY_REDIS_TLS_IT_EXPECT_MAX_MS="$max_ms" \
      cargo test --locked --lib "$TEST_FILTER" -- --exact --ignored --nocapture --test-threads=1
  )
  echo "PASS [redis-it] ${label}"
}

run_tests() {
  need cargo
  [ -f "$AXUM/frontend-dist/index.html" ] || {
    echo "redis_it_ci: 缺少 $AXUM/frontend-dist/index.html（CI 由 frontend-dist artifact 提供；本地先构建嵌入产物）" >&2
    exit 1
  }
  local host_certs
  host_certs="$(host_path "$WORK/certs")"
  [ -f "$WORK/certs/ca.pem" ] || {
    echo "redis_it_ci: 缺少证书（$WORK/certs），请先执行 redis_it_ci.sh up 或 run" >&2
    exit 1
  }
  local ca="$host_certs/ca.pem" client="$host_certs/client.pem" client_key="$host_certs/client.key"
  local wrong_ca="$host_certs/wrong-ca.pem"
  local base_tls="rediss://:${REDIS_PASSWORD}@127.0.0.1:${TLS_PORT}/0"
  local base_mtls="rediss://:${REDIS_PASSWORD}@127.0.0.1:${MTLS_PORT}/0"
  local base_badhost="rediss://:${REDIS_PASSWORD}@127.0.0.1:${BADHOST_PORT}/0"

  # ---- 正向 3 场景：真实 build_redis_client -> init_redis -> PING/SET/GET/DEL ----
  run_case "verify_full_upgrade" "redis://:${REDIS_PASSWORD}@127.0.0.1:${TLS_PORT}/0" \
    "verify_full" "$ca" "" "" "ok"
  run_case "url_rediss_ca" "$base_tls" "url" "$ca" "" "" "ok"
  run_case "mtls_ok" "$base_mtls" "verify_full" "$ca" "$client" "$client_key" "ok"

  # ---- 负向 6 场景：断言稳定诊断码 + fail-fast（单次预检，不再被 6 次重试掩成 5s 通用超时）----
  run_case "wrong_ca" "$base_tls" "verify_full" "$wrong_ca" "" "" \
    "reject" "[redis.tls.ca_not_trusted]" "$FAIL_FAST_MAX_MS"
  run_case "url_without_ca" "$base_tls" "url" "" "" "" \
    "reject" "[redis.tls.ca_not_trusted]" "$FAIL_FAST_MAX_MS"
  run_case "hostname_mismatch" "$base_badhost" "verify_full" "$ca" "" "" \
    "reject" "[redis.tls.hostname_mismatch]" "$FAIL_FAST_MAX_MS"
  run_case "mtls_missing_client_cert" "$base_mtls" "verify_full" "$ca" "" "" \
    "reject" "[redis.tls.client_certificate]" "$FAIL_FAST_MAX_MS"
  run_case "wrong_password" \
    "rediss://:${WRONG_PASSWORD}@127.0.0.1:${TLS_PORT}/0" "verify_full" "$ca" "" "" \
    "reject" "[redis.auth_failed]" "$FAIL_FAST_MAX_MS"
  run_case "connection_refused" \
    "redis://:${REDIS_PASSWORD}@127.0.0.1:${REFUSED_PORT}/0" "url" "" "" "" \
    "reject" "[redis.connection_refused]" "$FAIL_FAST_MAX_MS"

  echo "redis_it_ci: 全部真实 Redis TLS 场景通过（正向 3 / 负向 6，均含细粒度诊断码与 fail-fast 校验）"
}

MODE="${1:-run}"
case "$MODE" in
  run)
    trap exit_guard EXIT
    up
    run_tests
    ;;
  up)
    trap exit_guard EXIT
    up
    ;;
  test)
    run_tests
    ;;
  down)
    cleanup
    ;;
  *)
    echo "用法：$0 [run|up|test|down]" >&2
    exit 2
    ;;
esac
