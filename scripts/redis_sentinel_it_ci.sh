#!/usr/bin/env bash
# Stepby E3 Redis Sentinel TLS 多主机真实故障切换联调编排（b692）
#
# 用途：用真实 redis:7-alpine 容器拉起 1 主 + 1 从 + 2 哨兵的 TLS 最小生产拓扑，
# 执行 stepby-axum 的 #[ignore] 真实 Sentinel 集成测试（走生产 init_redis ->
# RedisConnection(Sentinel) -> ConnectionLike）：
#   - 正向 1：Sentinel TLS 发现主节点 -> 认证/DB -> 既有连接触发真实 SENTINEL FAILOVER ->
#             旧主降级返回 READONLY -> 既有 RedisConnection 自动刷新到新主并重试写入成功；
#   - 负向 1：不存在的 master_name -> fail-closed 且错误带 [redis.sentinel.discovery_failed]；
# 同时覆盖 Sentinel 认证/TLS（数据节点 requirepass + 全程 rediss + CA 主机名/证书校验）。
#
# 子命令：run（up + test + 退出清理，CI/本地默认）、up（只拉起并等待就绪）、
#         test（复用已拉起容器跑测试）、down（强制清理容器/网络/配置）。
# 依赖：docker（daemon 可用）、openssl、cargo。
# 仅测试环境临时凭据与自签证书，非生产配置。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AXUM="$ROOT/stepby-axum"
WORK="${REDIS_SENTINEL_IT_WORK_DIR:-$ROOT/_logs/redis_sentinel_it_ci}"
PREFIX="${REDIS_SENTINEL_IT_CONTAINER_PREFIX:-stepby-redis-sentinel-it}"
NET="${PREFIX}-net"
MASTER_NAME="${PREFIX}-master"
REPLICA_NAME="${PREFIX}-replica"
SENTINEL1_NAME="${PREFIX}-sentinel1"
SENTINEL2_NAME="${PREFIX}-sentinel2"
SERVICE_NAME="stepby-master"

# 端口全部可覆盖：默认避开生产 6379 / b691 已用的 16479..16481。
MASTER_PORT="${REDIS_SENTINEL_IT_MASTER_PORT:-16482}"
REPLICA_PORT="${REDIS_SENTINEL_IT_REPLICA_PORT:-16483}"
SENTINEL1_PORT="${REDIS_SENTINEL_IT_SENTINEL1_PORT:-16484}"
SENTINEL2_PORT="${REDIS_SENTINEL_IT_SENTINEL2_PORT:-16485}"

# 固定容器内网（哨兵之间经内网直连并做 TLS 主机名校验，证书 SAN 预置这四个静态 IP）。
SUBNET="${REDIS_SENTINEL_IT_SUBNET:-172.30.92.0/24}"
MASTER_IP="${REDIS_SENTINEL_IT_MASTER_IP:-172.30.92.21}"
REPLICA_IP="${REDIS_SENTINEL_IT_REPLICA_IP:-172.30.92.22}"
SENTINEL1_IP="${REDIS_SENTINEL_IT_SENTINEL1_IP:-172.30.92.11}"
SENTINEL2_IP="${REDIS_SENTINEL_IT_SENTINEL2_IP:-172.30.92.12}"

REDIS_IMAGE="${REDIS_SENTINEL_IT_REDIS_IMAGE:-redis:7-alpine}"
# 测试环境临时凭据（仅本地/CI 临时容器，不进生产配置）。
REDIS_PASSWORD="stepby-test-sentinel-password"
TEST_FILTER="db::redis::tests::redis_sentinel_it_real_failover"
FAIL_FAST_MAX_MS="${REDIS_SENTINEL_IT_FAIL_FAST_MAX_MS:-4000}"
# 数据主/从节点向 Sentinel 与应用通告的宿主可达地址：
# - Windows Git Bash / Docker Desktop：127.0.0.1（宿主只有回环可达发布端口，且 Windows
#   解析器不保证把 *.localhost 解析为回环；容器内由 loopback-entrypoint 把
#   127.0.0.1:<宿主发布端口> 转发到 host-gateway，使同一通告地址在宿主与容器两侧都可达）；
# - Linux：自定义网络网关 IP（宿主与容器都可达；发布端口在宿主机全接口监听）。
ANNOUNCE_HOST="${REDIS_SENTINEL_IT_ANNOUNCE_HOST:-}"
LOOPBACK_PROXY=0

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
    echo "redis_sentinel_it_ci: 缺少依赖命令：$1" >&2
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
  # MSYS/Git Bash 会改写形如 /CN=... 的 -subj 参数（原生 Windows openssl 收到
  # C:/Program Files/Git/CN=...，生成空 Subject/Issuer 的证书），仅对 openssl 调用
  # 关闭路径转换（Linux 无副作用）。
  local rc=0
  if [ "$IS_MSYS" = "1" ]; then
    MSYS_NO_PATHCONV=1 openssl "$@" >/dev/null 2>"$WORK/openssl.err" || rc=$?
  else
    openssl "$@" >/dev/null 2>"$WORK/openssl.err" || rc=$?
  fi
  if [ "$rc" -ne 0 ]; then
    echo "redis_sentinel_it_ci: openssl 执行失败（详见 ${WORK}/openssl.err）" >&2
    sed 's/^/  /' "$WORK/openssl.err" >&2 || true
    return 1
  fi
}

cleanup() {
  docker rm -f "$MASTER_NAME" "$REPLICA_NAME" "$SENTINEL1_NAME" "$SENTINEL2_NAME" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
}

exit_guard() {
  local rc=$?
  if [ "${REDIS_SENTINEL_IT_KEEP:-0}" = "1" ] && [ "$rc" -ne 0 ]; then
    echo "redis_sentinel_it_ci: REDIS_SENTINEL_IT_KEEP=1，保留容器与 ${WORK} 供排障" >&2
    return 0
  fi
  if [ "${MODE:-}" = "up" ] && [ "$rc" -eq 0 ]; then
    return 0
  fi
  cleanup
}

resolve_announce_host() {
  if [ -n "$ANNOUNCE_HOST" ]; then
    printf '%s\n' "$ANNOUNCE_HOST"
    return 0
  fi
  if [ "$IS_MSYS" = "1" ]; then
    # Windows Git Bash / Docker Desktop：宿主只有回环 127.0.0.1 能访问发布端口
    # （LAN IP 被防火墙拦截、Docker 网关在宿主侧不可路由），且 Windows 不保证把
    # *.localhost 解析为回环，故直接通告 127.0.0.1；容器侧由 loopback-entrypoint
    # 把 127.0.0.1:<发布端口> 转发到 host-gateway（见 up 的 LOOPBACK_PROXY）。
    printf '%s\n' "127.0.0.1"
    return 0
  fi
  local gw
  gw="$(docker network inspect "$NET" --format '{{range .IPAM.Config}}{{.Gateway}}{{end}}' 2>/dev/null | head -n1 || true)"
  if [ -z "$gw" ]; then
    echo "redis_sentinel_it_ci: 无法从网络 ${NET} 读取网关地址（可用 REDIS_SENTINEL_IT_ANNOUNCE_HOST 显式指定）" >&2
    return 1
  fi
  printf '%s\n' "$gw"
}

gen_certs() {
  local dir="$1"
  mkdir -p "$dir"
  local san="DNS:localhost,DNS:host.docker.internal,IP:127.0.0.1,IP:${MASTER_IP},IP:${REPLICA_IP},IP:${SENTINEL1_IP},IP:${SENTINEL2_IP}"
  if printf '%s' "$ANNOUNCE_HOST" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$'; then
    case ",${san}," in
      *",IP:${ANNOUNCE_HOST},"*) ;;
      *) san="${san},IP:${ANNOUNCE_HOST}" ;;
    esac
  else
    san="${san},DNS:${ANNOUNCE_HOST}"
  fi
  local d
  d="$(winpath "$dir")"
  openssl_cmd req -x509 -newkey rsa:2048 -nodes -keyout "$d/ca.key" -out "$d/ca.pem" \
    -days 2 -subj "/CN=stepby-redis-sentinel-it-ca" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign"
  openssl_cmd req -newkey rsa:2048 -nodes -keyout "$d/server.key" -out "$d/server.csr" \
    -subj "/CN=host.docker.internal"
  cat > "$dir/server.ext" <<EOF
subjectAltName=${san}
extendedKeyUsage=serverAuth,clientAuth
EOF
  openssl_cmd x509 -req -in "$d/server.csr" -CA "$d/ca.pem" -CAkey "$d/ca.key" \
    -CAcreateserial -out "$d/server.pem" -days 2 -extfile "$d/server.ext"
  openssl_cmd req -x509 -newkey rsa:2048 -nodes -keyout "$d/wrong-ca.key" -out "$d/wrong-ca.pem" \
    -days 2 -subj "/CN=stepby-redis-sentinel-it-wrong-ca" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign"
  chmod 755 "$dir"
  chmod 644 "$dir"/*.key "$dir"/*.pem
}

write_redis_conf() {
  local file="$1" port="$2" is_replica="$3"
  cat > "$file" <<EOF
port 0
tls-port 6379
tls-cert-file /etc/redis/server.pem
tls-key-file /etc/redis/server.key
tls-ca-cert-file /etc/redis/ca.pem
tls-auth-clients no
tls-replication yes
requirepass ${REDIS_PASSWORD}
masterauth ${REDIS_PASSWORD}
save ""
appendonly no
replica-announce-ip ${ANNOUNCE_HOST}
replica-announce-port ${port}
EOF
  if [ "$is_replica" = "1" ]; then
    cat >> "$file" <<EOF
replicaof ${ANNOUNCE_HOST} ${MASTER_PORT}
replica-read-only yes
EOF
  fi
}

write_sentinel_conf() {
  local file="$1" announce_ip="$2" announce_hostnames="${3:-yes}"
  cat > "$file" <<EOF
port 0
tls-port 26379
tls-cert-file /etc/redis/server.pem
tls-key-file /etc/redis/server.key
tls-ca-cert-file /etc/redis/ca.pem
tls-auth-clients no
tls-replication yes
sentinel monitor ${SERVICE_NAME} ${ANNOUNCE_HOST} ${MASTER_PORT} 2
sentinel auth-pass ${SERVICE_NAME} ${REDIS_PASSWORD}
sentinel down-after-milliseconds ${SERVICE_NAME} 2000
sentinel failover-timeout ${SERVICE_NAME} 15000
sentinel parallel-syncs ${SERVICE_NAME} 1
sentinel resolve-hostnames yes
sentinel announce-hostnames ${announce_hostnames}
sentinel announce-ip ${announce_ip}
sentinel announce-port 26379
EOF
}

wait_redis_tls() {
  local name="$1" port="$2" label="$3"
  local i
  for i in $(seq 1 60); do
    if docker exec "$name" redis-cli --no-auth-warning --tls --cacert /etc/redis/ca.pem \
      -h localhost -p 6379 -a "$REDIS_PASSWORD" ping 2>/dev/null | grep -q PONG; then
      return 0
    fi
    if [ "$(docker inspect -f '{{.State.Running}}' "$name" 2>/dev/null || true)" != "true" ]; then
      break
    fi
    sleep 1
  done
  echo "redis_sentinel_it_ci: ${label} 在 60s 内未就绪（${name} 宿主端口 ${port}）" >&2
  docker logs --tail 80 "$name" >&2 || true
  return 1
}

wait_sentinel_ready() {
  local i addr replicas
  for i in $(seq 1 90); do
    if docker exec "$SENTINEL1_NAME" redis-cli --tls --cacert /etc/redis/ca.pem \
      -h localhost -p 26379 SENTINEL get-master-addr-by-name "$SERVICE_NAME" 2>/dev/null \
      | grep -q "${MASTER_PORT}"; then
      replicas="$(docker exec "$SENTINEL1_NAME" redis-cli --tls --cacert /etc/redis/ca.pem \
        -h localhost -p 26379 SENTINEL replicas "$SERVICE_NAME" 2>/dev/null || true)"
      if printf '%s' "$replicas" | grep -q "${REPLICA_PORT}" \
        && docker exec "$REPLICA_NAME" redis-cli --no-auth-warning --tls --cacert /etc/redis/ca.pem \
          -h localhost -p 6379 -a "$REDIS_PASSWORD" INFO replication 2>/dev/null \
          | grep -q 'master_link_status:up'; then
        return 0
      fi
    fi
    if [ "$(docker inspect -f '{{.State.Running}}' "$SENTINEL1_NAME" 2>/dev/null || true)" != "true" ] \
      || [ "$(docker inspect -f '{{.State.Running}}' "$SENTINEL2_NAME" 2>/dev/null || true)" != "true" ]; then
      break
    fi
    sleep 1
  done
  echo "redis_sentinel_it_ci: Sentinel 拓扑在 90s 内未就绪（master=${ANNOUNCE_HOST}:${MASTER_PORT}）" >&2
  docker logs --tail 80 "$SENTINEL1_NAME" >&2 || true
  docker logs --tail 80 "$SENTINEL2_NAME" >&2 || true
  docker logs --tail 80 "$REPLICA_NAME" >&2 || true
  return 1
}

write_loopback_helpers() {
  local dir="$1" p
  cat > "$dir/loopback-entrypoint.sh" <<'EOF'
#!/bin/sh
# Windows Docker Desktop：把容器回环上的 Redis 通告端口转发到 host-gateway 同名端口
# （即宿主机发布端口，映射回对应实例），使 ANNOUNCE_HOST=127.0.0.1 在宿主与容器两侧都可达。
set -eu
for port in ${LOOPBACK_FORWARD_PORTS:-}; do
  nc -lk -p "$port" -e "/etc/redis/fwd-${port}.sh" &
done
exec "$@"
EOF
  for p in "$MASTER_PORT" "$REPLICA_PORT"; do
    cat > "$dir/fwd-${p}.sh" <<EOF
#!/bin/sh
gw="\$(awk '\$2=="host.docker.internal" && \$1 ~ /^[0-9]+\\./ {print \$1; exit}' /etc/hosts)"
[ -n "\$gw" ] || exit 1
exec nc "\$gw" ${p}
EOF
  done
  chmod 755 "$dir/loopback-entrypoint.sh" "$dir"/fwd-*.sh
}

up() {
  need docker
  need openssl
  cleanup
  rm -rf "$WORK"
  mkdir -p "$WORK/config"
  docker network create --driver bridge --subnet "$SUBNET" "$NET" >/dev/null
  ANNOUNCE_HOST="$(resolve_announce_host)"
  if [ "$IS_MSYS" = "1" ] && [ "$ANNOUNCE_HOST" = "127.0.0.1" ]; then
    LOOPBACK_PROXY=1
  fi
  echo "redis_sentinel_it_ci: announce=${ANNOUNCE_HOST} loopback_proxy=${LOOPBACK_PROXY} subnet=${SUBNET}（配置目录 ${WORK}/config）"
  gen_certs "$WORK/config"

  write_redis_conf "$WORK/config/master.conf" "$MASTER_PORT" "0"
  write_redis_conf "$WORK/config/replica.conf" "$REPLICA_PORT" "1"
  local sentinel_hostnames="yes"
  if [ "$LOOPBACK_PROXY" = "1" ]; then
    sentinel_hostnames="no"
    write_loopback_helpers "$WORK/config"
  fi
  write_sentinel_conf "$WORK/config/sentinel1.conf" "$SENTINEL1_IP" "$sentinel_hostnames"
  write_sentinel_conf "$WORK/config/sentinel2.conf" "$SENTINEL2_IP" "$sentinel_hostnames"
  # b694（E1 远端 CI 首跑实证）：redis:7-alpine 容器以非 root（uid 999）运行，Sentinel 启动/故障
  # 切换时必须把状态写回自身配置文件（同目录建临时文件再 rename）。Linux 宿主机上 root:root
  # 644/755 的挂载目录对 uid 999 不可写 ⇒ Sentinel 启动即退出（此前还带 --rm 被立刻删掉，
  # wait_sentinel_ready 只看到 "No such container"，根因不可见）。配置目录给 777、.conf 给 666；
  # 证书/私钥保持 644 只读（仅测试环境自签临时证书）。
  chmod 755 "$WORK"
  chmod 777 "$WORK/config"
  chmod 666 "$WORK/config"/*.conf
  chmod 644 "$WORK/config"/*.pem "$WORK/config"/*.key

  local host_cfg
  host_cfg="$(host_path "$WORK/config")"
  local add_hosts=(--add-host host.docker.internal:host-gateway)
  if ! printf '%s' "$ANNOUNCE_HOST" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$'; then
    add_hosts+=(--add-host "${ANNOUNCE_HOST}:host-gateway")
  fi

  local proxy_args=() fwd_master=() fwd_replica=() fwd_sentinel=()
  if [ "$LOOPBACK_PROXY" = "1" ]; then
    proxy_args=(--entrypoint /etc/redis/loopback-entrypoint.sh)
    fwd_master=(-e "LOOPBACK_FORWARD_PORTS=${REPLICA_PORT}")
    fwd_replica=(-e "LOOPBACK_FORWARD_PORTS=${MASTER_PORT}")
    fwd_sentinel=(-e "LOOPBACK_FORWARD_PORTS=${MASTER_PORT} ${REPLICA_PORT}")
  fi

  # b694：不带 --rm——容器异常退出时 wait_sentinel_ready 的 `docker logs` 才能留下根因；
  # 生命周期统一交给 cleanup()（run/up 模式都有 trap exit_guard 兜底清理）。
  docker run -d --name "$MASTER_NAME" --network "$NET" --ip "$MASTER_IP" \
    "${add_hosts[@]}" "${proxy_args[@]}" "${fwd_master[@]}" \
    -p "${MASTER_PORT}:6379" \
    -v "${host_cfg}:/etc/redis" \
    "$REDIS_IMAGE" redis-server /etc/redis/master.conf >/dev/null
  docker run -d --name "$REPLICA_NAME" --network "$NET" --ip "$REPLICA_IP" \
    "${add_hosts[@]}" "${proxy_args[@]}" "${fwd_replica[@]}" \
    -p "${REPLICA_PORT}:6379" \
    -v "${host_cfg}:/etc/redis" \
    "$REDIS_IMAGE" redis-server /etc/redis/replica.conf >/dev/null
  docker run -d --name "$SENTINEL1_NAME" --network "$NET" --ip "$SENTINEL1_IP" \
    "${add_hosts[@]}" "${proxy_args[@]}" "${fwd_sentinel[@]}" \
    -p "${SENTINEL1_PORT}:26379" \
    -v "${host_cfg}:/etc/redis" \
    "$REDIS_IMAGE" redis-server /etc/redis/sentinel1.conf --sentinel >/dev/null
  docker run -d --name "$SENTINEL2_NAME" --network "$NET" --ip "$SENTINEL2_IP" \
    "${add_hosts[@]}" "${proxy_args[@]}" "${fwd_sentinel[@]}" \
    -p "${SENTINEL2_PORT}:26379" \
    -v "${host_cfg}:/etc/redis" \
    "$REDIS_IMAGE" redis-server /etc/redis/sentinel2.conf --sentinel >/dev/null

  wait_redis_tls "$MASTER_NAME" "$MASTER_PORT" "Redis Sentinel master" || return 1
  wait_redis_tls "$REPLICA_NAME" "$REPLICA_PORT" "Redis Sentinel replica" || return 1
  wait_sentinel_ready || return 1
  echo "redis_sentinel_it_ci: 1 主 1 从 2 哨兵 TLS 拓扑已就绪"
  printf '%s\n' "$ANNOUNCE_HOST" > "$WORK/announce_host"
}

load_env() {
  [ -f "$WORK/config/ca.pem" ] && [ -f "$WORK/announce_host" ] || {
    echo "redis_sentinel_it_ci: 缺少运行环境（$WORK），请先执行 redis_sentinel_it_ci.sh up 或 run" >&2
    exit 1
  }
  if [ -z "$ANNOUNCE_HOST" ]; then
    ANNOUNCE_HOST="$(cat "$WORK/announce_host")"
  fi
  local host_cfg
  host_cfg="$(host_path "$WORK/config")"
  ST_CA="$host_cfg/ca.pem"
  ST_URL="rediss://:${REDIS_PASSWORD}@${ANNOUNCE_HOST}:${MASTER_PORT}/0"
  ST_NODES="rediss://${ANNOUNCE_HOST}:${SENTINEL1_PORT},rediss://${ANNOUNCE_HOST}:${SENTINEL2_PORT}"
}

run_case() {
  local label="$1" master_name="$2" expect="$3" reason="${4:-}" max_ms="${5:-}"
  echo "==> redis_sentinel_it_ci: ${label}"
  (
    cd "$AXUM"
    env \
      STEPBY_REDIS_SENTINEL_IT_URL="$ST_URL" \
      STEPBY_REDIS_SENTINEL_IT_MASTER_NAME="$master_name" \
      STEPBY_REDIS_SENTINEL_IT_NODES="$ST_NODES" \
      STEPBY_REDIS_SENTINEL_IT_CA_FILE="$ST_CA" \
      STEPBY_REDIS_SENTINEL_IT_EXPECT="$expect" \
      STEPBY_REDIS_SENTINEL_IT_EXPECT_REASON="$reason" \
      STEPBY_REDIS_SENTINEL_IT_EXPECT_MAX_MS="$max_ms" \
      cargo test --locked --lib "$TEST_FILTER" -- --exact --ignored --nocapture --test-threads=1
  )
  echo "PASS [redis-sentinel-it] ${label}"
}

run_tests() {
  need cargo
  [ -f "$AXUM/frontend-dist/index.html" ] || {
    echo "redis_sentinel_it_ci: 缺少 $AXUM/frontend-dist/index.html（CI 由 frontend-dist artifact 提供；本地先构建嵌入产物）" >&2
    exit 1
  }
  load_env
  # 正向：真实故障切换（既有连接透明刷新）——测试内部会触发 SENTINEL FAILOVER。
  run_case "sentinel_tls_failover_readonly" "$SERVICE_NAME" "ok"
  # 负向：不存在的服务名必须 fail-closed + 稳定诊断码 + fail-fast。
  run_case "sentinel_unknown_master_name" "stepby-no-such-master" "reject" \
    "[redis.sentinel.discovery_failed]" "$FAIL_FAST_MAX_MS"
  echo "redis_sentinel_it_ci: 全部真实 Redis Sentinel TLS 场景通过（正向 1 / 负向 1）"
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
