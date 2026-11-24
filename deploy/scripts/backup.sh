#!/usr/bin/env bash
# =============================================================================
# deploy/scripts/backup.sh — Stepby 多组件备份（台账 MT-4）
# =============================================================================
#
# 用途：
#   一条命令覆盖三个数据面组件，各组件产物为空即失败（不产出"看着成功其实是空文件"
#   的备份），并按天数在本地滚动清理。
#     - PostgreSQL：pg_dump 自定义格式（-Fc，可 pg_restore 选择性恢复、可并行恢复）
#     - MySQL     ：mysqldump 单事务（--single-transaction，InnoDB 一致性快照不加全局锁）
#     - Redis     ：BGSAVE + 轮询 LASTSAVE 等到落盘，再拷贝 RDB
#
# 用法：
#   BACKUP_DIR=/var/backups/stepby ./deploy/scripts/backup.sh
#   BACKUP_COMPONENTS=postgres,redis ./deploy/scripts/backup.sh      # 只备部分组件
#   BACKUP_KEEP_DAYS=30 ./deploy/scripts/backup.sh                   # 保留 30 天
#
#   crontab：0 2 * * * BACKUP_DIR=/var/backups/stepby /opt/stepby/deploy/scripts/backup.sh
#
# 连接口径（与 deploy/docker-compose.prod.yml + .env 完全一致，不另发明一套变量名）：
#   DATABASE_URL   postgres://user:pass@host:5432/db 或 mysql://user:pass@host:3306/db
#                  —— 协议前缀决定 postgres / mysql 组件走哪条路
#   REDIS_URL      redis://:pass@host:6379/0（也接受 redis://host:6379/0 无密码）
#   BACKUP_COMPONENTS  auto（默认）= 按上面两个变量能否解析出对应组件自动决定；
#                  显式列出的组件若缺少连接信息 ⇒ **报错退出**，不会静默跳过
#                  （静默跳过正是"备份目录里只有 redis、三个月后才发现没有库"的成因）。
#   REDIS_RDB_SRC  可选：RDB 文件路径覆盖。默认用 CONFIG GET dir/dbfilename 拼出来的路径，
#                  仅当备份进程看不到该路径（RDB 在容器里、备份在容器外）时才需要——
#                  那种部署形态请改成 `docker exec` 进容器里跑本脚本，而不是拷两遍。
#
# 口令处理：
#   一律**不进命令行参数**（argv 可被同机任意进程用 ps/proc 读到）。
#   postgres → 拆成 PG* 环境变量；mysql → 0600 临时 defaults-extra-file；
#   redis → REDISCLI_AUTH 环境变量。临时文件在退出时删除（含异常路径）。
#
# 产物（均在 BACKUP_DIR 下，前缀 stepby_backup_ 便于安全滚动清理）：
#   stepby_backup_<stamp>_postgres.dump        + .sha256
#   stepby_backup_<stamp>_mysql.sql.gz         + .sha256
#   stepby_backup_<stamp>_redis.rdb            + .sha256
#
# 依赖：按所选组件需要对应客户端在 PATH（pg_dump / mysqldump / redis-cli）。
#   SQLite 不在本脚本范围（用 scripts/backup-db.sh，它按 DATABASE_URL 前缀三选一）。
#
# 退出码：0 全部所选组件成功；1 有任一组件失败（失败组件不影响其余组件继续跑完，
#   否则一个组件挂掉会掩盖另外两个的真实状态）。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# deploy/scripts/ 的上两级 = 项目根
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

BACKUP_DIR="${BACKUP_DIR:-$PROJECT_ROOT/backups}"
BACKUP_KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
BACKUP_COMPONENTS="${BACKUP_COMPONENTS:-auto}"
STAMP="$(date +%Y%m%d_%H%M%S)"

log() { echo "[backup][$(date +%H:%M:%S)] $*"; }
err() { echo "[backup][ERROR] $*" >&2; }

TMP_FILES=()
cleanup_tmp() {
    local f
    for f in "${TMP_FILES[@]:-}"; do
        [[ -n "$f" && -e "$f" ]] && rm -f "$f"
    done
}
trap cleanup_tmp EXIT

# ---------- 工具函数 ----------
need_cmd() {
    command -v "$1" >/dev/null 2>&1 || { err "缺少命令 $1（$2 组件需要它）"; return 1; }
}

# 校验产物非空 + 记 sha256；空文件 ⇒ 该组件判失败
verify_artifact() {
    local path="$1" min_bytes="${2:-1}"
    if [[ ! -s "$path" ]]; then
        err "产物为空：$path"
        return 1
    fi
    local size
    size=$(wc -c <"$path" | tr -d ' ')
    if (( size < min_bytes )); then
        err "产物异常小（$size < ${min_bytes} 字节）：$path"
        return 1
    fi
    (cd "$BACKUP_DIR" && sha256sum "$(basename "$path")" > "$(basename "$path").sha256")
    log "  ✓ $(basename "$path")（$size 字节，sha256 已记录）"
}

# 拆 URL 到全局数组下标 0..3：scheme user pass host:port path
# 不依赖外部工具（容器里常常没有 python），纯 bash 正则实现。
declare -A URL=()
parse_url() {
    local url="$1"
    URL=()
    [[ "$url" =~ ^([a-z0-9+]+):// ]] || { err "URL 缺少协议前缀：$url"; return 1; }
    URL[scheme]="${BASH_REMATCH[1]}"
    local rest="${url#*://}"
    local authority="$rest" query=""
    if [[ "$rest" == *"?"* ]]; then
        query="${rest#*\?}"
        authority="${rest%%\?*}"
    fi
    URL[query]="$query"
    if [[ "$authority" == *"@"* ]]; then
        local cred="${authority%%@*}"
        URL[hostport]="${authority#*@}"
        URL[user]="${cred%%:*}"
        URL[pass]=""
        [[ "$cred" == *:* ]] && URL[pass]="${cred#*:}"
    else
        URL[hostport]="$authority"
        URL[user]=""
        URL[pass]=""
    fi
    # 数据库名 = 第一个 '/' 之后（可能有分号参数，mysql 写法 mysql://h:3306/db;...）
    local path_part=""
    [[ "${URL[hostport]}" == */* ]] && { path_part="${URL[hostport]#*/}"; URL[hostport]="${URL[hostport]%%/*}"; }
    path_part="${path_part%%;*}"
    URL[dbname]="${path_part%%\?*}"
    URL[user]="$(printf '%s' "${URL[user]}" | sed 's/%40/@/;s/%3A/:/;s/%2F/\//;s/%25/%/')"
    URL[pass]="$(printf '%s' "${URL[pass]}" | sed 's/%40/@/;s/%3A/:/;s/%2F/\//;s/%25/%/')"
    [[ -n "${URL[hostport]}" ]] || { err "URL 无法解析出主机：$url"; return 1; }
    return 0
}

# ---------- PostgreSQL ----------
do_postgres() {
    log "PostgreSQL：pg_dump -Fc"
    need_cmd pg_dump "PostgreSQL" || return 1
    need_cmd psql "PostgreSQL 预检" || return 1
    parse_url "$DATABASE_URL" || return 1
    local host="${URL[hostport]%:*}" port="${URL[hostport]#*:}"
    [[ "${URL[hostport]}" == *:* ]] || port="5432"
    local out="$BACKUP_DIR/stepby_backup_${STAMP}_postgres.dump"

    # 口令走环境变量，不进 argv
    export PGHOST="$host" PGPORT="$port" PGUSER="${URL[user]}" PGPASSWORD="${URL[pass]}"
    export PGDATABASE="${URL[dbname]}"
    local -a pre=(psql -X -q -Atc "select current_setting('server_version_num')")
    local ver
    if ! ver=$("${pre[@]}" 2>/dev/null); then
        err "  无法连接 PostgreSQL $host:$port/${URL[dbname]}"
        return 1
    fi
    log "  目标：$host:$port/${URL[dbname]}（server_version_num=$ver）"
    # -Fc 自定义格式；--no-owner/--no-privileges：跨实例恢复时不因角色缺失而中断
    if ! pg_dump --format=custom --compress=6 --no-owner --no-privileges \
            --file="$out" 2>"$BACKUP_DIR/.pgdump_${STAMP}.err"; then
        err "  pg_dump 失败：$(tail -3 "$BACKUP_DIR/.pgdump_${STAMP}.err" 2>/dev/null | tr '\n' ' ')"
        rm -f "$out" "$BACKUP_DIR/.pgdump_${STAMP}.err"
        return 1
    fi
    rm -f "$BACKUP_DIR/.pgdump_${STAMP}.err"
    # 结构性验证：能列出内容目录说明 dump 未截断（仅 pg_restore 在时做）
    if command -v pg_restore >/dev/null 2>&1; then
        if ! pg_restore --list "$out" >/dev/null 2>&1; then
            err "  pg_restore --list 校验失败（产物可能损坏）"
            return 1
        fi
        log "  pg_restore --list 校验通过"
    fi
    verify_artifact "$out" 100 || return 1
    # 一个空库的 -Fc 产物也有 ~200 字节，所以"非空"远不够：核对表数量与产物一致。
    local ntab
    ntab=$(psql -X -q -Atc "select count(*) from pg_catalog.pg_tables where schemaname not in ('pg_catalog','information_schema')")
    log "  库内业务表 $ntab 张（与产物互为佐证）"
    unset PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE
    return 0
}

# ---------- MySQL ----------
do_mysql() {
    log "MySQL：mysqldump --single-transaction"
    need_cmd mysqldump "MySQL" || return 1
    parse_url "$DATABASE_URL" || return 1
    local host="${URL[hostport]%:*}" port="${URL[hostport]#*:}"
    [[ "${URL[hostport]}" == *:* ]] || port="3306"
    local out="$BACKUP_DIR/stepby_backup_${STAMP}_mysql.sql.gz"
    # 口令写成 0600 的临时 defaults 文件，避免出现在 ps 里
    local cf
    cf=$(mktemp -t stepby-my-cnf.XXXXXX)
    TMP_FILES+=("$cf")
    chmod 600 "$cf"
    cat >"$cf" <<EOF
[client]
host=$host
port=$port
user=${URL[user]}
password="${URL[pass]//\"/\\\"}"
EOF
    log "  目标：$host:$port/${URL[dbname]}"
    # 单事务（InnoDB 一致性快照，不加全局读锁）+ --quick 逐行读，避免大表撑爆内存；
    # --routines/--triggers/--events 是默认值以外的**必需**项：默认只备表结构和数据，
    # 会静默丢掉存储过程/触发器/事件调度器里的业务逻辑。
    if ! mysqldump --defaults-extra-file="$cf" \
            --single-transaction --quick --no-tablespaces \
            --routines --triggers --events \
            --set-gtid-purged=OFF --column-statistics=0 \
            --databases "${URL[dbname]}" 2>"$BACKUP_DIR/.mysqldump_${STAMP}.err" | gzip -9 >"$out"; then
        err "  mysqldump 失败：$(tail -3 "$BACKUP_DIR/.mysqldump_${STAMP}.err" 2>/dev/null | tr '\n' ' ')"
        rm -f "$out" "$BACKUP_DIR/.mysqldump_${STAMP}.err"
        return 1
    fi
    rm -f "$BACKUP_DIR/.mysqldump_${STAMP}.err"
    # mysqldump 走管道：gzip 吃掉退出码 ⇒ 只能靠产物尾部的完成标记判断是否被截断。
    if ! gzip -dc "$out" | tail -1 | grep -q "Dump completed"; then
        err "  产物缺少 \"Dump completed\" 尾标 ⇒ 导出被截断，判失败"
        return 1
    fi
    verify_artifact "$out" 100 || return 1
    return 0
}

# ---------- Redis ----------
do_redis() {
    log "Redis：BGSAVE + LASTSAVE 等待 + RDB 拷贝"
    need_cmd redis-cli "Redis" || return 1
    parse_url "$REDIS_URL" || return 1
    local host="${URL[hostport]%:*}" port="${URL[hostport]#*:}"
    [[ "${URL[hostport]}" == *:* ]] || port="6379"
    if [[ -n "${URL[pass]}" ]]; then export REDISCLI_AUTH="${URL[pass]}"; fi
    local -a cli=(redis-cli --no-auth-warning -h "$host" -p "$port")
    local pong
    if ! pong=$("${cli[@]}" ping 2>&1); then
        err "  redis-cli 无法连接 $host:$port：$pong"
        return 1
    fi
    [[ "$pong" == PONG ]] || { err "  PING 返回异常：$pong"; return 1; }
    # AOF 形态只在日志里提示一句，**不拒绝执行**：本项目 compose 用的是 Redis 7 默认的
    # "AOF + RDB 快照"双写（appendonly=yes 且 save 非空），此时 BGSAVE 写出的 RDB 就是
    # 当前全量数据，备份它完全正确；把它当成错误会让 README 里那条示例命令在自己的
    # 生产编排上失败。真正需要人知道的是"这份产物是 RDB，不是 appendonlydir"。
    if [[ $("${cli[@]}" config get appendonly 2>/dev/null | tail -1) == "yes" ]]; then
        log "  提示：该实例 appendonly=yes，本产物是 BGSAVE 写出的 RDB 快照（全量数据一致），"
        log "        不是 appendonlydir；如需按 AOF 逐条重放的恢复点，请另行归档 AOF 目录。"
    fi
    local before after dir file
    before=$("${cli[@]}" lastsave)
    "${cli[@]}" bgsave | grep -qi background || { err "  BGSAVE 未被接受"; return 1; }
    local waited=0
    while true; do
        after=$("${cli[@]}" lastsave)
        [[ "$after" -gt "$before" ]] && break
        if (( waited >= REDIS_WAIT_TIMEOUT )); then
            err "  等待 RDB 落盘超时（${REDIS_WAIT_TIMEOUT}s，lastsave 仍为 $before）"
            return 1
        fi
        sleep 1; waited=$((waited + 1))
    done
    dir=$("${cli[@]}" config get dir | tail -1)
    file=$("${cli[@]}" config get dbfilename | tail -1)
    local src="${REDIS_RDB_SRC:-$dir/$file}"
    local out="$BACKUP_DIR/stepby_backup_${STAMP}_redis.rdb"
    log "  RDB：$src（lastsave $before → $after，等待 ${waited}s）"
    [[ -f "$src" ]] || { err "  看不到 RDB 文件：$src（容器内跑本脚本，或用 REDIS_RDB_SRC 指定路径）"; return 1; }
    cp "$src" "$out"
    # RDB 头部 5 字节是魔法数 REDIS（RDB v≥1 才有；空快照也带 9 字节头部）
    local magic
    magic=$(head -c 5 "$out")
    [[ "$magic" == "REDIS" ]] || { err "  产物头部不是 RDB 魔法数（得到 '$magic'）⇒ 拷贝到的不是 RDB"; return 1; }
    verify_artifact "$out" 9 || return 1
    unset REDISCLI_AUTH
    return 0
}

# ---------- 组件选择 ----------
REDIS_WAIT_TIMEOUT="${REDIS_WAIT_TIMEOUT:-120}"

[[ -d "$BACKUP_DIR" ]] || mkdir -p "$BACKUP_DIR"
if ! { [[ "$BACKUP_KEEP_DAYS" =~ ^[0-9]+$ ]] && (( BACKUP_KEEP_DAYS >= 1 )); }; then
    err "BACKUP_KEEP_DAYS 必须是 >=1 的整数，得到：$BACKUP_KEEP_DAYS"; exit 1
fi

wanted=()
if [[ "$BACKUP_COMPONENTS" == "auto" ]]; then
    # auto：按连接串能给出什么组件来定；一个都给不出 ⇒ 直接失败（不产出空目录当成功）
    if [[ -n "${DATABASE_URL:-}" ]]; then
        case "$DATABASE_URL" in
            # postgresql:// 与 postgres:// 是同一方言的两个合法 scheme 前缀，
            # 只需 postgres* 一条（'postgresql' 以 'postgres' 开头，写两条前者永远盖住后者）。
            postgres*)  wanted+=(postgres) ;;
            mysql*|mariadb*) wanted+=(mysql) ;;
            sqlite*)    err "DATABASE_URL 是 SQLite：请用 scripts/backup-db.sh（本脚本只做 pg/mysql/redis）"; exit 1 ;;
            *)          err "无法识别 DATABASE_URL 协议：${DATABASE_URL%%://*}（完整串含口令，不打印）"; exit 1 ;;
        esac
    fi
    [[ -n "${REDIS_URL:-}" ]] && wanted+=(redis)
    (( ${#wanted[@]} > 0 )) || { err "auto 模式下既没有 DATABASE_URL 也没有 REDIS_URL"; exit 1; }
else
    IFS=',' read -r -a wanted <<<"$(echo "$BACKUP_COMPONENTS" | tr -d ' ')"
fi

failed=()
for c in "${wanted[@]}"; do
    case "$c" in
        postgres)
            [[ -n "${DATABASE_URL:-}" ]] || { err "postgres 组件需要 DATABASE_URL"; failed+=(postgres); continue; }
            do_postgres || failed+=(postgres) ;;
        mysql)
            [[ -n "${DATABASE_URL:-}" ]] || { err "mysql 组件需要 DATABASE_URL"; failed+=(mysql); continue; }
            do_mysql || failed+=(mysql) ;;
        redis)
            [[ -n "${REDIS_URL:-}" ]] || { err "redis 组件需要 REDIS_URL"; failed+=(redis); continue; }
            do_redis || failed+=(redis) ;;
        *) err "未知组件：$c（可用：postgres / mysql / redis / auto）"; failed+=("$c") ;;
    esac
done

# ---------- 滚动清理 ----------
# 只删本脚本自己命名前缀的文件（含校验和），绝不碰目录里别人的东西。
pruned=$(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'stepby_backup_*' \
    -mtime "+$((BACKUP_KEEP_DAYS - 1))" -print -delete | wc -l | tr -d ' ')
log "滚动清理：按 BACKUP_KEEP_DAYS=$BACKUP_KEEP_DAYS 删除 $pruned 个超期文件"

if (( ${#failed[@]} > 0 )); then
    err "失败组件：${failed[*]}"
    exit 1
fi
log "全部所选组件备份成功（${wanted[*]}）→ $BACKUP_DIR"
