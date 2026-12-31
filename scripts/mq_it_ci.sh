#!/usr/bin/env bash
# Stepby M4 外部 MQ 驱动真实 broker 联调编排（b690）
#
# 用途：用同一份脚本在 CI（ubuntu-latest）与本地（Git Bash / Linux）拉起
#   RabbitMQ 3-alpine、NATS 2-alpine JetStream、Apache Kafka 3.9.0 多监听器 KRaft
# 并执行 stepby-axum 的 #[ignore] 真实 broker 集成测试：
#   - RabbitMQ：outbox dispatch_once -> confirm -> 独立连接 basic_get/ack
#   - NATS JetStream：Nats-Msg-Id 去重（stream messages==1）+ PullConsumer ack
#   - Kafka：PLAINTEXT / SSL mTLS / SASL_PLAINTEXT(PLAIN, SCRAM-SHA-256) /
#            SASL_SSL(SCRAM-SHA-512 + mTLS) / 错口令 / 错 CA / 缺客户端证书
#
# 子命令：run（up + test + 退出清理，CI 默认）、up（只拉起并等待就绪）、
#         test（复用已拉起 broker 跑测试）、down（强制清理）。
# 依赖：docker（daemon 可用）、openssl、curl、cargo 及 mq-kafka 所需的 C 工具链。
# 仅测试环境临时凭据，非生产配置。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AXUM="$ROOT/stepby-axum"
WORK="${MQ_IT_WORK_DIR:-$ROOT/_logs/mq_it_ci}"
PREFIX="${MQ_IT_CONTAINER_PREFIX:-stepby-mq-it}"
RABBIT_NAME="${PREFIX}-rabbitmq"
NATS_NAME="${PREFIX}-nats"
KAFKA_NAME="${PREFIX}-kafka"
KAFKA_VOLUME="${PREFIX}-kafka-data"

# 端口全部可覆盖：默认避开本机生产容器 5672/6379/4222 与 b689 已停止的 19091..19095 之外的冲突面。
RABBIT_PORT="${MQ_IT_RABBITMQ_PORT:-5673}"
NATS_PORT="${MQ_IT_NATS_PORT:-4223}"
NATS_MONITOR_PORT="${MQ_IT_NATS_MONITOR_PORT:-8223}"
KAFKA_BASE_PORT="${MQ_IT_KAFKA_BASE_PORT:-19090}"
KAFKA_CTRL_PORT=$((KAFKA_BASE_PORT + 1))
KAFKA_PLAINTEXT_PORT=$((KAFKA_BASE_PORT + 2))
KAFKA_SSL_PORT=$((KAFKA_BASE_PORT + 3))
KAFKA_SASL_PLAINTEXT_PORT=$((KAFKA_BASE_PORT + 4))
KAFKA_SASL_SSL_PORT=$((KAFKA_BASE_PORT + 5))

RABBIT_IMAGE="${MQ_IT_RABBITMQ_IMAGE:-rabbitmq:3-alpine}"
NATS_IMAGE="${MQ_IT_NATS_IMAGE:-nats:2-alpine}"
KAFKA_IMAGE="${MQ_IT_KAFKA_IMAGE:-apache/kafka:3.9.0}"

# 测试环境临时凭据（仅本地/CI 临时 broker，不进生产配置）。
PLAIN_USER="stepby"
PLAIN_PASSWORD="stepby-test-plain-password"
SCRAM256_PASSWORD="stepby-test-scram-256-password"
SCRAM512_PASSWORD="stepby-test-scram-512-password"
KEYSTORE_PASSWORD="stepby-test-keystore-pass"

KAFKA_POS_FILTER="service::mq_drivers::tests::mq_driver_it_kafka_outbox_publish_acks_all_and_consume"
KAFKA_NEG_FILTER="service::mq_drivers::tests::mq_driver_it_kafka_security_rejects_bad_credentials"
FEATURES="mq-rabbitmq,mq-kafka,mq-nats"

# Git Bash / MSYS：仅对 docker 调用关闭 MSYS 参数路径转换（否则容器内 POSIX 路径会被改写成
# Windows 路径），宿主挂载路径统一经 host_path() 转成 Docker Desktop 可识别的形态；
# openssl 调用改为 MSYS_NO_PATHCONV + winpath() 显式 Windows 路径（单斜杠 -subj 不再被改写，
# 旧 `//CN=...` 写法在 OpenSSL 3.5 下会产出空 Subject/Issuer）。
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
    echo "mq_it_ci: 缺少依赖命令：$1" >&2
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
    echo "mq_it_ci: openssl 执行失败（详见 ${WORK}/openssl.err）" >&2
    sed 's/^/  /' "$WORK/openssl.err" >&2 || true
    return 1
  fi
}

cleanup() {
  docker rm -f "$RABBIT_NAME" "$NATS_NAME" "$KAFKA_NAME" >/dev/null 2>&1 || true
  docker volume rm -f "$KAFKA_VOLUME" >/dev/null 2>&1 || true
}

exit_guard() {
  local rc=$?
  if [ "${MQ_IT_KEEP:-0}" = "1" ] && [ "$rc" -ne 0 ]; then
    echo "mq_it_ci: MQ_IT_KEEP=1，保留容器（${RABBIT_NAME} / ${NATS_NAME} / ${KAFKA_NAME}）与 ${WORK} 供排障" >&2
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
  # 自签 CA + 服务端证书（SAN 同时覆盖 DNS:localhost 与 IP:127.0.0.1）+ 客户端证书 + 另一不受信 CA。
  openssl_cmd req -x509 -newkey rsa:2048 -nodes -keyout "$d/ca.key" -out "$d/ca.crt" \
    -days 2 -subj "/CN=stepby-mq-it-ca" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign"
  openssl_cmd req -newkey rsa:2048 -nodes -keyout "$d/server.key" -out "$d/server.csr" \
    -subj "/CN=localhost"
  cat > "$dir/server.ext" <<'EOF'
subjectAltName=DNS:localhost,IP:127.0.0.1
extendedKeyUsage=serverAuth
EOF
  openssl_cmd x509 -req -in "$d/server.csr" -CA "$d/ca.crt" -CAkey "$d/ca.key" \
    -CAcreateserial -out "$d/server.crt" -days 2 -extfile "$d/server.ext"
  openssl_cmd req -newkey rsa:2048 -nodes -keyout "$d/client.key" -out "$d/client.csr" \
    -subj "/CN=stepby-mq-it-client"
  cat > "$dir/client.ext" <<'EOF'
extendedKeyUsage=clientAuth
EOF
  openssl_cmd x509 -req -in "$d/client.csr" -CA "$d/ca.crt" -CAkey "$d/ca.key" \
    -CAserial "$d/ca.srl" -out "$d/client.crt" -days 2 -extfile "$d/client.ext"
  openssl_cmd pkcs12 -export -out "$d/server.p12" -inkey "$d/server.key" -in "$d/server.crt" \
    -certfile "$d/ca.crt" -name kafka-server -passout "pass:${KEYSTORE_PASSWORD}"
  openssl_cmd req -x509 -newkey rsa:2048 -nodes -keyout "$d/wrong-ca.key" -out "$d/wrong-ca.crt" \
    -days 2 -subj "/CN=stepby-mq-it-wrong-ca" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign"
  # Linux runner 上容器内 Kafka 以非 root 用户运行，bind mount 保留宿主 0600 私钥权限会 EACCES。
  # 这些是仅用于临时测试 broker 的自签材料（不含任何生产密钥），统一放宽为可读。
  chmod 644 "$dir"/*.key "$dir"/*.crt "$dir"/*.p12
}

write_kafka_conf() {
  mkdir -p "$WORK/conf"
  cat > "$WORK/conf/server.properties" <<EOF
process.roles=broker,controller
node.id=1
controller.quorum.voters=1@127.0.0.1:${KAFKA_CTRL_PORT}
listeners=CONTROLLER://127.0.0.1:${KAFKA_CTRL_PORT},PLAINTEXT://0.0.0.0:${KAFKA_PLAINTEXT_PORT},SSL://0.0.0.0:${KAFKA_SSL_PORT},SASL_PLAINTEXT://0.0.0.0:${KAFKA_SASL_PLAINTEXT_PORT},SASL_SSL://0.0.0.0:${KAFKA_SASL_SSL_PORT}
advertised.listeners=PLAINTEXT://127.0.0.1:${KAFKA_PLAINTEXT_PORT},SSL://127.0.0.1:${KAFKA_SSL_PORT},SASL_PLAINTEXT://127.0.0.1:${KAFKA_SASL_PLAINTEXT_PORT},SASL_SSL://127.0.0.1:${KAFKA_SASL_SSL_PORT}
listener.security.protocol.map=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT,SSL:SSL,SASL_PLAINTEXT:SASL_PLAINTEXT,SASL_SSL:SASL_SSL
controller.listener.names=CONTROLLER
inter.broker.listener.name=PLAINTEXT
log.dirs=/var/lib/kafka/data
num.partitions=1
offsets.topic.replication.factor=1
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
auto.create.topics.enable=true
group.initial.rebalance.delay.ms=0
ssl.keystore.type=PKCS12
ssl.keystore.location=/etc/kafka/certs/server.p12
ssl.keystore.password=${KEYSTORE_PASSWORD}
ssl.key.password=${KEYSTORE_PASSWORD}
# 信任库直接用 PEM CA：openssl pkcs12 -export -nokeys 生成的是证书袋而非 Java 认可的
# trustedCertEntry，broker 校验客户端证书时会报 “trustAnchors parameter must be non-empty”。
ssl.truststore.type=PEM
ssl.truststore.location=/etc/kafka/certs/ca.crt
ssl.client.auth=required
sasl.enabled.mechanisms=PLAIN,SCRAM-SHA-256,SCRAM-SHA-512
listener.name.sasl_plaintext.plain.sasl.jaas.config=org.apache.kafka.common.security.plain.PlainLoginModule required username="admin" password="admin-secret" user_admin="admin-secret" user_${PLAIN_USER}="${PLAIN_PASSWORD}";
listener.name.sasl_ssl.plain.sasl.jaas.config=org.apache.kafka.common.security.plain.PlainLoginModule required username="admin" password="admin-secret" user_admin="admin-secret" user_${PLAIN_USER}="${PLAIN_PASSWORD}";
listener.name.sasl_plaintext.scram-sha-256.sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required;
listener.name.sasl_plaintext.scram-sha-512.sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required;
listener.name.sasl_ssl.scram-sha-256.sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required;
listener.name.sasl_ssl.scram-sha-512.sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required;
EOF
  cat > "$WORK/conf/start-kafka.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
CONF=/etc/kafka/conf/server.properties
CLUSTER_ID=$(/opt/kafka/bin/kafka-storage.sh random-uuid)
/opt/kafka/bin/kafka-storage.sh format -t "$CLUSTER_ID" \
  --add-scram "SCRAM-SHA-256=[name=${PLAIN_USER},password=${SCRAM256_PASSWORD}]" \
  --add-scram "SCRAM-SHA-512=[name=${PLAIN_USER},password=${SCRAM512_PASSWORD}]" \
  -c "$CONF" --ignore-formatted
exec /opt/kafka/bin/kafka-server-start.sh "$CONF"
EOF
}

retry() {
  local label="$1" max="$2"
  shift 2
  local i
  for i in $(seq 1 "$max"); do
    if "$@" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "mq_it_ci: ${label} 在 ${max}s 内未就绪" >&2
  return 1
}

wait_rabbit() {
  retry "RabbitMQ" 90 docker exec "$RABBIT_NAME" rabbitmq-diagnostics -q ping
}

wait_nats() {
  retry "NATS JetStream" 60 curl -fsS "http://127.0.0.1:${NATS_MONITOR_PORT}/healthz"
}

wait_kafka() {
  local i
  for i in $(seq 1 120); do
    # 不用 grep -q：pipefail 下 grep 提前退出会让 docker logs 收到 SIGPIPE 返回 141，误判未就绪。
    if docker logs "$KAFKA_NAME" 2>&1 | grep "Kafka Server started" >/dev/null 2>&1; then
      return 0
    fi
    if [ "$(docker inspect -f '{{.State.Running}}' "$KAFKA_NAME" 2>/dev/null || true)" != "true" ]; then
      break
    fi
    sleep 1
  done
  echo "mq_it_ci: Kafka 在 120s 内未就绪" >&2
  docker logs --tail 80 "$KAFKA_NAME" >&2 || true
  return 1
}

up() {
  need docker
  need openssl
  need curl
  cleanup
  rm -rf "$WORK"
  mkdir -p "$WORK/certs" "$WORK/conf"
  echo "mq_it_ci: 生成自签证书与 Kafka 多监听器配置（${WORK}）"
  gen_certs "$WORK/certs"
  write_kafka_conf
  chmod +x "$WORK/conf/start-kafka.sh"

  local host_work host_certs
  host_work="$(host_path "$WORK")"
  host_certs="$(host_path "$WORK/certs")"

  echo "mq_it_ci: 启动 RabbitMQ (127.0.0.1:${RABBIT_PORT}) / NATS JetStream (127.0.0.1:${NATS_PORT}) / Kafka (127.0.0.1:${KAFKA_PLAINTEXT_PORT}..${KAFKA_SASL_SSL_PORT})"
  # b694（redis_*_it_ci.sh 同族加固）：不带 --rm——broker 异常退出时 wait_* 失败分支的
  # `docker logs` 才能拿到根因；生命周期统一交给 cleanup()（run/up 模式都有 trap exit_guard 兜底）。
  docker run -d --name "$RABBIT_NAME" \
    -p "127.0.0.1:${RABBIT_PORT}:5672" \
    "$RABBIT_IMAGE" >/dev/null
  docker run -d --name "$NATS_NAME" \
    -p "127.0.0.1:${NATS_PORT}:4222" \
    -p "127.0.0.1:${NATS_MONITOR_PORT}:8222" \
    "$NATS_IMAGE" -js -m 8222 >/dev/null
  docker volume rm -f "$KAFKA_VOLUME" >/dev/null 2>&1 || true
  docker volume create "$KAFKA_VOLUME" >/dev/null
  docker run -d --name "$KAFKA_NAME" \
    -p "127.0.0.1:${KAFKA_PLAINTEXT_PORT}:${KAFKA_PLAINTEXT_PORT}" \
    -p "127.0.0.1:${KAFKA_SSL_PORT}:${KAFKA_SSL_PORT}" \
    -p "127.0.0.1:${KAFKA_SASL_PLAINTEXT_PORT}:${KAFKA_SASL_PLAINTEXT_PORT}" \
    -p "127.0.0.1:${KAFKA_SASL_SSL_PORT}:${KAFKA_SASL_SSL_PORT}" \
    -v "${host_certs}:/etc/kafka/certs:ro" \
    -v "${host_work}/conf:/etc/kafka/conf:ro" \
    -v "${KAFKA_VOLUME}:/var/lib/kafka/data" \
    -e "PLAIN_USER=${PLAIN_USER}" \
    -e "SCRAM256_PASSWORD=${SCRAM256_PASSWORD}" \
    -e "SCRAM512_PASSWORD=${SCRAM512_PASSWORD}" \
    --entrypoint bash "$KAFKA_IMAGE" /etc/kafka/conf/start-kafka.sh >/dev/null

  if ! wait_rabbit; then
    docker logs --tail 50 "$RABBIT_NAME" >&2 || true
    return 1
  fi
  if ! wait_nats; then
    docker logs --tail 50 "$NATS_NAME" >&2 || true
    return 1
  fi
  if ! wait_kafka; then
    return 1
  fi
  echo "mq_it_ci: 三个真实 broker 已就绪"
}

unset_kafka_env() {
  unset MQ_IT_KAFKA_BROKERS \
    MQ_IT_KAFKA_SECURITY_PROTOCOL MQ_IT_KAFKA_SASL_MECHANISM \
    MQ_IT_KAFKA_SASL_USERNAME MQ_IT_KAFKA_SASL_PASSWORD \
    MQ_IT_KAFKA_SSL_CA_LOCATION MQ_IT_KAFKA_SSL_CERTIFICATE_LOCATION \
    MQ_IT_KAFKA_SSL_KEY_LOCATION MQ_IT_KAFKA_SSL_KEY_PASSWORD \
    MQ_IT_KAFKA_NEGATIVE_MODE MQ_IT_KAFKA_WRONG_CA_LOCATION
}

run_test() {
  local label="$1"
  shift
  echo "==> mq_it_ci: ${label}"
  (
    cd "$AXUM"
    cargo test --locked --features "$FEATURES" --lib "$@"
  )
  echo "PASS [mq-it] ${label}"
}

set_ssl_mtls_env() {
  export MQ_IT_KAFKA_BROKERS="127.0.0.1:${KAFKA_SSL_PORT}"
  export MQ_IT_KAFKA_SECURITY_PROTOCOL="ssl"
  export MQ_IT_KAFKA_SSL_CA_LOCATION="${HOST_CERTS}/ca.crt"
  export MQ_IT_KAFKA_SSL_CERTIFICATE_LOCATION="${HOST_CERTS}/client.crt"
  export MQ_IT_KAFKA_SSL_KEY_LOCATION="${HOST_CERTS}/client.key"
}

run_tests() {
  need cargo
  [ -f "$AXUM/frontend-dist/index.html" ] || {
    echo "mq_it_ci: 缺少 $AXUM/frontend-dist/index.html（CI 由 frontend-dist artifact 提供；本地先构建嵌入产物）" >&2
    exit 1
  }
  HOST_CERTS="$(host_path "$WORK/certs")"
  [ -f "$WORK/certs/ca.crt" ] || {
    echo "mq_it_ci: 缺少证书（$WORK/certs），请先执行 mq_it_ci.sh up 或 run" >&2
    exit 1
  }

  # b694（E1 远端 CI 首跑实证）：Ubuntu 26.04 的 GCC 15 默认 -std=gnu23，把 K&R 空括号
  # 函数声明当作 `(void)` 参数表 ⇒ vendored cyrus-sasl（sasl2-sys 0.1.22）md5.c 报
  # "too many arguments to function 'MD5_memset'; expected 0, have 3"，mq-kafka 编译失败。
  # 非 MSYS（Linux/CI）固定 -std=gnu17 规避；Windows 侧用 MSVC（cl 不认该旗标）不加。
  if [ "$IS_MSYS" != "1" ]; then
    case " ${CFLAGS:-} " in
      *" -std=gnu17 "*) ;;
      *) export CFLAGS="${CFLAGS:+$CFLAGS }-std=gnu17" ;;
    esac
  fi

  # 1) RabbitMQ + Kafka PLAINTEXT + NATS JetStream（一条过滤跑三驱动，跳过负向测试）
  unset_kafka_env
  export MQ_IT_RABBITMQ_URL="amqp://guest:guest@127.0.0.1:${RABBIT_PORT}/%2f"
  export MQ_IT_NATS_URL="nats://127.0.0.1:${NATS_PORT}"
  export MQ_IT_KAFKA_BROKERS="127.0.0.1:${KAFKA_PLAINTEXT_PORT}"
  run_test "rabbitmq + kafka plaintext + nats jetstream" \
    "service::mq_drivers::tests::mq_driver_it_" -- \
    --ignored --skip mq_driver_it_kafka_security_rejects_bad_credentials \
    --nocapture --test-threads=1

  # 2) Kafka SSL mTLS
  unset_kafka_env
  set_ssl_mtls_env
  run_test "kafka ssl mtls" "$KAFKA_POS_FILTER" -- --exact --ignored --nocapture --test-threads=1

  # 3) Kafka SASL_PLAINTEXT PLAIN
  unset_kafka_env
  export MQ_IT_KAFKA_BROKERS="127.0.0.1:${KAFKA_SASL_PLAINTEXT_PORT}"
  export MQ_IT_KAFKA_SECURITY_PROTOCOL="sasl_plaintext"
  export MQ_IT_KAFKA_SASL_MECHANISM="plain"
  export MQ_IT_KAFKA_SASL_USERNAME="${PLAIN_USER}"
  export MQ_IT_KAFKA_SASL_PASSWORD="${PLAIN_PASSWORD}"
  run_test "kafka sasl_plaintext plain" "$KAFKA_POS_FILTER" -- --exact --ignored --nocapture --test-threads=1

  # 4) Kafka SASL_PLAINTEXT SCRAM-SHA-256
  unset_kafka_env
  export MQ_IT_KAFKA_BROKERS="127.0.0.1:${KAFKA_SASL_PLAINTEXT_PORT}"
  export MQ_IT_KAFKA_SECURITY_PROTOCOL="sasl_plaintext"
  export MQ_IT_KAFKA_SASL_MECHANISM="scram-sha-256"
  export MQ_IT_KAFKA_SASL_USERNAME="${PLAIN_USER}"
  export MQ_IT_KAFKA_SASL_PASSWORD="${SCRAM256_PASSWORD}"
  run_test "kafka sasl_plaintext scram-sha-256" "$KAFKA_POS_FILTER" -- --exact --ignored --nocapture --test-threads=1

  # 5) Kafka SASL_SSL SCRAM-SHA-512 + mTLS
  unset_kafka_env
  export MQ_IT_KAFKA_BROKERS="127.0.0.1:${KAFKA_SASL_SSL_PORT}"
  export MQ_IT_KAFKA_SECURITY_PROTOCOL="sasl_ssl"
  export MQ_IT_KAFKA_SASL_MECHANISM="scram-sha-512"
  export MQ_IT_KAFKA_SASL_USERNAME="${PLAIN_USER}"
  export MQ_IT_KAFKA_SASL_PASSWORD="${SCRAM512_PASSWORD}"
  export MQ_IT_KAFKA_SSL_CA_LOCATION="${HOST_CERTS}/ca.crt"
  export MQ_IT_KAFKA_SSL_CERTIFICATE_LOCATION="${HOST_CERTS}/client.crt"
  export MQ_IT_KAFKA_SSL_KEY_LOCATION="${HOST_CERTS}/client.key"
  run_test "kafka sasl_ssl scram-sha-512 mtls" "$KAFKA_POS_FILTER" -- --exact --ignored --nocapture --test-threads=1

  # 6) 负向：SASL 错口令
  unset_kafka_env
  export MQ_IT_KAFKA_BROKERS="127.0.0.1:${KAFKA_SASL_PLAINTEXT_PORT}"
  export MQ_IT_KAFKA_SECURITY_PROTOCOL="sasl_plaintext"
  export MQ_IT_KAFKA_SASL_MECHANISM="plain"
  export MQ_IT_KAFKA_SASL_USERNAME="${PLAIN_USER}"
  export MQ_IT_KAFKA_SASL_PASSWORD="${PLAIN_PASSWORD}"
  export MQ_IT_KAFKA_NEGATIVE_MODE="wrong_password"
  run_test "kafka negative wrong_password" "$KAFKA_NEG_FILTER" -- --exact --ignored --nocapture --test-threads=1

  # 7) 负向：不受信 CA（保留 client cert/key，证明失败在服务端证书校验）
  unset_kafka_env
  set_ssl_mtls_env
  export MQ_IT_KAFKA_NEGATIVE_MODE="wrong_ca"
  export MQ_IT_KAFKA_WRONG_CA_LOCATION="${HOST_CERTS}/wrong-ca.crt"
  run_test "kafka negative wrong_ca" "$KAFKA_NEG_FILTER" -- --exact --ignored --nocapture --test-threads=1

  # 8) 负向：缺 mTLS 客户端证书（正配置先带 cert/key 供夹具断言，再由测试清空）
  unset_kafka_env
  set_ssl_mtls_env
  export MQ_IT_KAFKA_NEGATIVE_MODE="missing_client_cert"
  run_test "kafka negative missing_client_cert" "$KAFKA_NEG_FILTER" -- --exact --ignored --nocapture --test-threads=1

  echo "mq_it_ci: 全部真实 broker 场景通过（rabbitmq + nats + kafka 5 正向 / 3 负向）"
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
    echo "mq_it_ci: 已清理 ${RABBIT_NAME} / ${NATS_NAME} / ${KAFKA_NAME} 与 ${KAFKA_VOLUME}"
    ;;
  *)
    echo "用法：$0 [run|up|test|down]" >&2
    exit 2
    ;;
esac
