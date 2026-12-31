#!/usr/bin/env bash
# Stepby E3 Redis Cluster 分片拓扑真实联调编排（b693）
#
# 用途：用真实 redis:7-alpine 容器拉起 3 主 3 从 TLS Redis Cluster（全程 rediss +
# requirepass/masterauth + tls-cluster/tls-replication），经生产 init_redis ->
# RedisConnection(Cluster) 验证按槽路由、跨槽多键/管道/SCAN/脚本/Pub/Sub/INFO 与
# 真实主从切换（CLUSTER FAILOVER）后既有连接透明恢复；并验证错口令/不可达拒绝。
#
# 子命令：run（up + test + 退出清理，CI/本地默认）、up（只拉起并等待就绪）、
#         test（复用已拉起容器跑测试）、down（强制清理容器/网络/配置）。
# 依赖：docker（daemon 可用）、openssl、cargo。
# 仅测试环境临时凭据与自签证书，非生产配置。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AXUM="$ROOT/stepby-axum"
WORK="${REDIS_CLUSTER_IT_WORK_DIR:-$ROOT/_logs/redis_cluster_it_ci}"
PREFIX="${REDIS_CLUSTER_IT_CONTAINER_PREFIX:-stepby-redis-cluster-it}"
NET="${PREFIX}-net"

# 6 节点：node1..node3 为主节点，node4..node6 为各自副本（确定性手工拓扑编排）。
# 容器内 tls-port 与宿主发布端口相同（16500..16505），使 announce 端口在宿主与容器内一致；
# 集群总线端口默认取 tls-port+10000（各容器独立 netns 互不冲突）。
SUBNET="${REDIS_CLUSTER_IT_SUBNET:-172.30.93.0/24}"
IP_PREFIX="${REDIS_CLUSTER_IT_IP_PREFIX:-172.30.93.}"
IP_START="${REDIS_CLUSTER_IT_IP_START:-21}"
BASE_PORT="${REDIS_CLUSTER_IT_BASE_PORT:-16500}"
NODE_COUNT=6

REDIS_IMAGE="${REDIS_CLUSTER_IT_REDIS_IMAGE:-redis:7-alpine}"
# 测试环境临时凭据（仅本地/CI 临时容器，不进生产配置）。
REDIS_PASSWORD="stepby-test-cluster-password"
TEST_FILTER="db::redis::tests::redis_cluster_it_real_sharded_ops"
FAIL_FAST_MAX_MS="${REDIS_CLUSTER_IT_FAIL_FAST_MAX_MS:-4000}"
# 面向客户端的端点类型：Windows Git Bash / Docker Desktop 经宿主回环别名 + 发布端口访问，
# 用 hostname 端点；Linux 宿主可直接访问容器静态 IP，用 ip 端点（避免 *.localhost 依赖）。
ANNOUNCE_HOST="${REDIS_CLUSTER_IT_ANNOUNCE_HOST:-}"

declare -a NODE_NAMES=()
declare -a NODE_IPS=()
declare -a NODE_PORTS=()
for idx in 0 1 2 3 4 5; do
  NODE_NAMES+=("${PREFIX}-node$((idx + 1))")
  NODE_IPS+=("${IP_PREFIX}$((IP_START + idx))")
  NODE_PORTS+=("$((BASE_PORT + idx))")
done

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

# 传给 openssl 的文件路径：MSYS 下 openssl_cmd 关闭了路径转换（避免 -subj 的 /CN= 被改写），
# 因此文件参数必须显式换成 Windows 风格（C:/...）；Linux 原样返回。
winpath() {
  if [ "$IS_MSYS" = "1" ] && command -v cygpath >/dev/null 2>&1; then
    cygpath -m "$1"
    return 0
  fi
  printf '%s\n' "$1"
}

need() {
  type -P "$1" >/dev/null 2>&1 || {
    echo "redis_cluster_it_ci: 缺少依赖命令：$1" >&2
    exit 1
  }
}

openssl_cmd() {
  # MSYS/Git Bash 会改写形如 /CN=... 的 -subj 参数（原生 Windows openssl 收到
  # C:/Program Files/Git/CN=...），仅对 openssl 调用关闭路径转换（Linux 无副作用）。
  local rc=0
  if [ "$IS_MSYS" = "1" ]; then
    MSYS_NO_PATHCONV=1 openssl "$@" >/dev/null 2>"$WORK/openssl.err" || rc=$?
  else
    openssl "$@" >/dev/null 2>"$WORK/openssl.err" || rc=$?
  fi
  if [ "$rc" -ne 0 ]; then
    echo "redis_cluster_it_ci: openssl 执行失败（详见 ${WORK}/openssl.err）" >&2
    sed 's/^/  /' "$WORK/openssl.err" >&2 || true
    return 1
  fi
}

cleanup() {
  local name
  for name in "${NODE_NAMES[@]}"; do
    docker rm -f "$name" >/dev/null 2>&1 || true
  done
  docker network rm "$NET" >/dev/null 2>&1 || true
}

exit_guard() {
  local rc=$?
  if [ "${REDIS_CLUSTER_IT_KEEP:-0}" = "1" ] && [ "$rc" -ne 0 ]; then
    echo "redis_cluster_it_ci: REDIS_CLUSTER_IT_KEEP=1，保留容器与 ${WORK} 供排障" >&2
    return 0
  fi
  if [ "${MODE:-}" = "up" ] && [ "$rc" -eq 0 ]; then
    return 0
  fi
  cleanup
}

resolve_endpoint_mode() {
  if [ -n "${REDIS_CLUSTER_IT_ENDPOINT_TYPE:-}" ]; then
    printf '%s\n' "$REDIS_CLUSTER_IT_ENDPOINT_TYPE"
    return 0
  fi
  if [ "$IS_MSYS" = "1" ]; then
    # 端点类型取 hostname：客户端按 CLUSTER SLOTS 里的 announce-hostname 连接；
    # Windows 下 announce-hostname 固定为 127.0.0.1（见 resolve_announce_host）。
    printf '%s\n' "hostname"
  else
    printf '%s\n' "ip"
  fi
}

resolve_announce_host() {
  if [ -n "$ANNOUNCE_HOST" ]; then
    printf '%s\n' "$ANNOUNCE_HOST"
    return 0
  fi
  if [ "$IS_MSYS" = "1" ]; then
    # Windows Git Bash / Docker Desktop：宿主到发布端口只有回环 127.0.0.1 可达
    # （LAN IP 与 Docker 网关在 Windows 宿主侧均不可达），且 Windows 解析器不保证
    # 把 *.localhost 解析为回环。故直接通告 127.0.0.1：证书 SAN 已含 IP:127.0.0.1，
    # 宿主按 IP SAN 校验通过；容器内集群总线/复制走 cluster-announce-ip（容器静态 IP）
    # 不受影响，只有面向前端客户端的发现地址是 127.0.0.1。
    printf '%s\n' "127.0.0.1"
    return 0
  fi
  printf '%s\n' "localhost"
}

gen_certs() {
  local dir="$1"
  mkdir -p "$dir"
  local san="DNS:localhost,DNS:host.docker.internal,IP:127.0.0.1"
  local ip
  for ip in "${NODE_IPS[@]}"; do
    san="${san},IP:${ip}"
  done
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
    -days 2 -subj "/CN=stepby-redis-cluster-it-ca" \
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
  chmod 755 "$dir"
  chmod 644 "$dir"/*.key "$dir"/*.pem
}

write_node_conf() {
  local file="$1" idx="$2" ip="$3" port="$4" endpoint_type="$5"
  {
    cat <<EOF
port 0
tls-port ${port}
tls-cert-file /etc/redis/server.pem
tls-key-file /etc/redis/server.key
tls-ca-cert-file /etc/redis/ca.pem
tls-auth-clients no
tls-replication yes
tls-cluster yes
requirepass ${REDIS_PASSWORD}
masterauth ${REDIS_PASSWORD}
save ""
appendonly no
cluster-enabled yes
cluster-config-file /etc/redis/nodes-${idx}.conf
cluster-node-timeout 5000
cluster-announce-ip ${ip}
cluster-preferred-endpoint-type ${endpoint_type}
EOF
    if [ "$endpoint_type" = "hostname" ]; then
      printf 'cluster-announce-hostname %s\n' "${ANNOUNCE_HOST}"
    fi
  } > "$file"
}

# 节点内 redis-cli 包装：统一 TLS + 认证（只连本容器 127.0.0.1:${port}）。
node_cli() {
  local idx="$1"
  shift
  docker exec "${NODE_NAMES[$idx]}" redis-cli --no-auth-warning --tls \
    --cacert /etc/redis/ca.pem -h 127.0.0.1 -p "${NODE_PORTS[$idx]}" \
    -a "$REDIS_PASSWORD" "$@"
}

# 跨节点命令：用容器 IP 访问（容器网络内互达）。
peer_cli() {
  local idx="$1"
  shift
  docker exec "${NODE_NAMES[0]}" redis-cli --no-auth-warning --tls \
    --cacert /etc/redis/ca.pem -h "${NODE_IPS[$idx]}" -p "${NODE_PORTS[$idx]}" \
    -a "$REDIS_PASSWORD" "$@"
}

wait_node_ready() {
  local idx="$1"
  local i
  for i in $(seq 1 60); do
    if node_cli "$idx" ping 2>/dev/null | grep -q PONG; then
      return 0
    fi
    if [ "$(docker inspect -f '{{.State.Running}}' "${NODE_NAMES[$idx]}" 2>/dev/null || true)" != "true" ]; then
      break
    fi
    sleep 1
  done
  echo "redis_cluster_it_ci: node$((idx + 1)) 在 60s 内未就绪（${NODE_NAMES[$idx]} 端口 ${NODE_PORTS[$idx]}）" >&2
  docker logs --tail 60 "${NODE_NAMES[$idx]}" >&2 || true
  return 1
}

wait_cluster_state_ok() {
  local i
  for i in $(seq 1 60); do
    if peer_cli 0 cluster info 2>/dev/null | grep -q 'cluster_state:ok' \
      && peer_cli 1 cluster info 2>/dev/null | grep -q 'cluster_state:ok' \
      && peer_cli 2 cluster info 2>/dev/null | grep -q 'cluster_state:ok'; then
      return 0
    fi
    sleep 1
  done
  echo "redis_cluster_it_ci: 集群状态在 60s 内未达到 cluster_state:ok" >&2
  for idx in 0 1 2; do
    node_cli "$idx" cluster info >&2 || true
  done
  return 1
}

wait_replicas_ready() {
  local i
  for i in $(seq 1 60); do
    local ok=1 idx
    for idx in 3 4 5; do
      if ! peer_cli "$idx" info replication 2>/dev/null | grep -q 'master_link_status:up'; then
        ok=0
        break
      fi
    done
    if [ "$ok" = "1" ]; then
      return 0
    fi
    sleep 1
  done
  echo "redis_cluster_it_ci: 副本复制链路在 60s 内未就绪" >&2
  for idx in 3 4 5; do
    peer_cli "$idx" info replication >&2 || true
  done
  return 1
}

# b694（root CI 第三轮 Linux 实证）：wait_replicas_ready 只看副本侧
# info replication:master_link_status:up，但"复制链路已连上"不等于"种子节点
# 的 CLUSTER SLOTS/集群视图已把副本挂到对应分片"。Linux runner 上出现过
# 0.15s 后测试读到某分片 replicas 为空（run 2 同脚本通过，属 gossip 传播竞态）。
# 就绪判据必须落到客户端真正读取的拓扑视图：3 个主节点视角下都能看到
# 3 个主 + 每个主至少一个副本，且无 handshake/fail 标记。
wait_cluster_topology_ready() {
  local i idx ok
  for i in $(seq 1 60); do
    ok=1
    for idx in 0 1 2; do
      if ! peer_cli "$idx" cluster nodes 2>/dev/null | awk '
        $3 ~ /handshake|fail/ { next }
        $3 ~ /master/ && $4 == "-" { masters[$1] = 1 }
        $3 ~ /slave|replica/ && $4 != "-" { replicas[$4] = 1 }
        END {
          if (length(masters) != 3) exit 1
          for (m in masters) if (!(m in replicas)) exit 1
          exit 0
        }'; then
        ok=0
        break
      fi
    done
    if [ "$ok" = "1" ]; then
      return 0
    fi
    sleep 1
  done
  echo "redis_cluster_it_ci: 集群拓扑视图在 60s 内未收敛（每个主节点需看到 3 主且各有副本）" >&2
  for idx in 0 1 2; do
    echo "--- node$((idx + 1)) cluster nodes ---" >&2
    peer_cli "$idx" cluster nodes >&2 || true
  done
  return 1
}

up() {
  need docker
  need openssl
  cleanup
  rm -rf "$WORK"
  mkdir -p "$WORK/config"
  docker network create --driver bridge --subnet "$SUBNET" "$NET" >/dev/null
  ANNOUNCE_HOST="$(resolve_announce_host)"
  local endpoint_type
  endpoint_type="$(resolve_endpoint_mode)"
  echo "redis_cluster_it_ci: endpoint=${endpoint_type} announce=${ANNOUNCE_HOST} subnet=${SUBNET}（配置目录 ${WORK}/config）"
  gen_certs "$WORK/config"

  local idx
  for idx in 0 1 2 3 4 5; do
    write_node_conf "$WORK/config/node-$((idx + 1)).conf" "$((idx + 1))" "${NODE_IPS[$idx]}" "${NODE_PORTS[$idx]}" "$endpoint_type"
  done
  # b694（E1 首跑实证，sentinel 脚本同族缺陷）：redis:7-alpine 以非 root（uid 999）运行，
  # 集群节点必须把 cluster-config-file（nodes-N.conf）写进挂载的 /etc/redis 配置目录。
  # Linux 宿主机上 root:root 644/755 的目录对 uid 999 不可写 ⇒ 节点起不来或无法落盘
  # 集群状态。目录给 777、.conf 给 666；证书/私钥保持 644 只读（仅测试环境自签临时证书）。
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
  # b694：不带 --rm——节点异常退出时 wait_node_ready 的 `docker logs` 才能拿到根因；
  # 生命周期统一交给 cleanup()（run/up 模式都有 trap exit_guard 兜底清理）。
  for idx in 0 1 2 3 4 5; do
    docker run -d --name "${NODE_NAMES[$idx]}" --network "$NET" --ip "${NODE_IPS[$idx]}" \
      "${add_hosts[@]}" \
      -p "${NODE_PORTS[$idx]}:${NODE_PORTS[$idx]}" \
      -v "${host_cfg}:/etc/redis" \
      "$REDIS_IMAGE" redis-server "/etc/redis/node-$((idx + 1)).conf" >/dev/null
  done

  for idx in 0 1 2 3 4 5; do
    wait_node_ready "$idx" || return 1
  done

  # 1) 两两 MEET 组网（经容器网络 IP:client-port，集群总线走 announce 静态 IP）。
  local meet_i
  for meet_i in 1 2 3 4 5; do
    peer_cli 0 cluster meet "${NODE_IPS[$meet_i]}" "${NODE_PORTS[$meet_i]}" >/dev/null
  done
  local i joined
  joined=0
  for i in $(seq 1 40); do
    if [ "$(peer_cli 0 cluster nodes 2>/dev/null | grep -c 'master\|slave\|replica' || true)" -ge 6 ]; then
      joined=1
      break
    fi
    sleep 1
  done
  if [ "$joined" != "1" ]; then
    echo "redis_cluster_it_ci: 6 节点未在 40s 内完成 MEET 组网" >&2
    peer_cli 0 cluster nodes >&2 || true
    return 1
  fi

  # 2) 槽位划分：0-5460 / 5461-10922 / 10923-16383（3 主覆盖全槽）。
  peer_cli 0 cluster addslotsrange 0 5460 >/dev/null
  peer_cli 1 cluster addslotsrange 5461 10922 >/dev/null
  peer_cli 2 cluster addslotsrange 10923 16383 >/dev/null
  wait_cluster_state_ok || return 1

  # 3) 副本挂载：node4→node1、node5→node2、node6→node3。
  local m1 m2 m3
  m1="$(peer_cli 0 cluster myid | tr -d '\r\n')"
  m2="$(peer_cli 1 cluster myid | tr -d '\r\n')"
  m3="$(peer_cli 2 cluster myid | tr -d '\r\n')"
  peer_cli 3 cluster replicate "$m1" >/dev/null
  peer_cli 4 cluster replicate "$m2" >/dev/null
  peer_cli 5 cluster replicate "$m3" >/dev/null
  wait_replicas_ready || return 1
  wait_cluster_topology_ready || return 1

  echo "redis_cluster_it_ci: 3 主 3 从 TLS Redis Cluster 拓扑已就绪"
  printf '%s\n' "$ANNOUNCE_HOST" > "$WORK/announce_host"
  printf '%s\n' "$endpoint_type" > "$WORK/endpoint_type"
}

load_env() {
  [ -f "$WORK/config/ca.pem" ] && [ -f "$WORK/announce_host" ] || {
    echo "redis_cluster_it_ci: 缺少运行环境（$WORK），请先执行 redis_cluster_it_ci.sh up 或 run" >&2
    exit 1
  }
  if [ -z "$ANNOUNCE_HOST" ]; then
    ANNOUNCE_HOST="$(cat "$WORK/announce_host")"
  fi
  local endpoint_type
  endpoint_type="$(cat "$WORK/endpoint_type" 2>/dev/null || printf 'ip')"
  local host_cfg
  host_cfg="$(host_path "$WORK/config")"
  ST_CA="$host_cfg/ca.pem"
  ST_URL="rediss://:${REDIS_PASSWORD}@${ANNOUNCE_HOST}:${NODE_PORTS[0]}/0"
  local nodes="" idx host
  for idx in 0 1 2 3 4 5; do
    if [ "$endpoint_type" = "hostname" ]; then
      host="$ANNOUNCE_HOST"
    else
      host="${NODE_IPS[$idx]}"
    fi
    if [ -z "$nodes" ]; then
      nodes="rediss://${host}:${NODE_PORTS[$idx]}"
    else
      nodes="${nodes},rediss://${host}:${NODE_PORTS[$idx]}"
    fi
  done
  ST_NODES="$nodes"
}

run_case() {
  local label="$1" nodes="$2" password="$3" expect="$4" reason="${5:-}" max_ms="${6:-}"
  echo "==> redis_cluster_it_ci: ${label}"
  (
    cd "$AXUM"
    env \
      STEPBY_REDIS_CLUSTER_IT_URL="rediss://:${password}@${ANNOUNCE_HOST}:${NODE_PORTS[0]}/0" \
      STEPBY_REDIS_CLUSTER_IT_NODES="$nodes" \
      STEPBY_REDIS_CLUSTER_IT_CA_FILE="$ST_CA" \
      STEPBY_REDIS_CLUSTER_IT_PASSWORD="$password" \
      STEPBY_REDIS_CLUSTER_IT_EXPECT="$expect" \
      STEPBY_REDIS_CLUSTER_IT_EXPECT_REASON="$reason" \
      STEPBY_REDIS_CLUSTER_IT_EXPECT_MAX_MS="$max_ms" \
      cargo test --locked --lib "$TEST_FILTER" -- --exact --ignored --nocapture --test-threads=1
  )
  echo "PASS [redis-cluster-it] ${label}"
}

run_tests() {
  need cargo
  [ -f "$AXUM/frontend-dist/index.html" ] || {
    echo "redis_cluster_it_ci: 缺少 $AXUM/frontend-dist/index.html（CI 由 frontend-dist artifact 提供；本地先构建嵌入产物）" >&2
    exit 1
  }
  load_env
  # 正向：分片路由 + 跨槽 MGET/管道 + 脚本 + SCAN 扇出 + Pub/Sub + INFO + 真实 FAILOVER 透明恢复。
  run_case "cluster_tls_sharded_ops" "$ST_NODES" "$REDIS_PASSWORD" "ok"
  # 负向 1：错口令必须 fail-closed + 稳定诊断码 + fail-fast。
  run_case "cluster_wrong_password" "$ST_NODES" "wrong-password" "reject" \
    "[redis.auth_failed]" "$FAIL_FAST_MAX_MS"
  # 负向 2：不可达种子节点（连接被拒）必须 fail-closed + fail-fast，诊断码按实际分类断言
  # （全部种子端口无监听 ⇒ redis-rs 聚合错误文本含 connection refused ⇒ [redis.connection_refused]）。
  run_case "cluster_unreachable_seed" \
    "rediss://${ANNOUNCE_HOST}:$((BASE_PORT + 99)),rediss://${ANNOUNCE_HOST}:$((BASE_PORT + 98))" \
    "$REDIS_PASSWORD" "reject" "${REDIS_CLUSTER_IT_UNREACHABLE_REASON:-[redis.connection_refused]}" "$FAIL_FAST_MAX_MS"
  echo "redis_cluster_it_ci: 全部真实 Redis Cluster TLS 场景通过（正向 1 / 负向 2）"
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
