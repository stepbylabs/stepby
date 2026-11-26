#!/usr/bin/env bash
# =============================================================================
# scripts/rollback.sh — 发布回滚（台账 R6-DEPLOY-28）
# =============================================================================
#
# 用途：
#   应用出问题时一条命令退回上一个镜像，并**如实处理数据库**：本项目的迁移工具
#   （stepby-axum/migration/src/main.rs）只实现了 `Migrator::up` —— 没有 downgrade。
#   所以本脚本**不假装**能"回滚 migration"；结构回退只有一条真路：用备份恢复。
#   默认行为 = 只退应用 + 明确打印"库没退"和恢复命令；真要退库必须显式
#   `--db-restore <产物>` + `--confirm`，且脚本会先对当前库备份一份再动手。
#
# 用法：
#   ./scripts/rollback.sh --to stepby-backend:v0.1.9                  # 退回指定镜像
#   ./scripts/rollback.sh --to <image:tag> --dry-run                  # 只打印将做什么
#   ./scripts/rollback.sh --to <image:tag> \
#       --db-restore /backups/stepby_backup_20261018_192612_postgres.dump --confirm
#
#   自定义启动配置（非 ./stepby-axum）的镜像加 --allow-unknown-image 跳过目标镜像预检。
#
#   Kubernetes/Helm 部署不走本脚本：用 `helm -n <ns> rollback stepby <rev>`
#   （chart 的 deployment 已带配置 checksum 注解，见 deploy/helm/stepby/README.md）。
#
# 回滚机制（compose 形态）：
#   deploy/docker-compose.prod.yml 里后端镜像名固定为 `stepby-backend:prod`，容器只认
#   这个名字。所以"退回上一个镜像"= 把目标 tag 重打成 `stepby-backend:prod`，再
#   `up -d --no-build backend`。`--no-build` 是关键：不带它会顺手把 Dockerfile 又构建
#   一遍 ⇒ 回滚当场被"新版本"覆盖。重打前的原镜像按 **image id** 记录（tag 会被覆盖、
#   id 不会）进 backups/rollback-state/，使"回滚的回滚"有据可查。
#
# 就绪判定：
#   换完镜像后轮询 /prod-api/ready（不是"起了进程就宣布成功"，也不是 /health）——
#   /health 是 liveness/诊断语义，DB/共享态 DOWN 时仍恒 200（便于观察细节），拿它做回滚
#   判定会把"库已 DOWN、应用其实起不来"误报成"回滚完成"并退出 0；/ready 在 DB/共享态 DOWN
#   时返回 503（b278 分野），才是真正的可用性信号。超时未就绪 ⇒ 自动把 tag 打回
#   回滚前那个 image id 并重建（回滚过程本身再失败会留下两个坏状态，必须自己收尾）。
#   带 --db-restore 时不做这个自动退回：那时不健康的含义是"退回去的应用与退回的库仍不
#   匹配"，靠换镜像解决不了，继续自动化只会把现场搅得更乱 ⇒ 直接失败并要求人工介入。
#   判定端口取自 compose 用的同一个 .env（WEB_PORT），并在换镜像**之前**先探一次可达性：
#   端口对不上或前端没起时，就绪判定会把环境问题误判成新镜像坏，触发假自动退回。
#   要绕开前端反代直连后端，用 --health-url http://127.0.0.1:8080/ready。
#
# 依赖：docker（必需）、curl；pg_restore / mysql（仅 --db-restore 需要）。
# 退出码：0 回滚成功且应用健康；1 失败（目标镜像不存在 / 回滚后仍不健康 / 参数不完整）。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="${COMPOSE_FILE:-$PROJECT_ROOT/deploy/docker-compose.prod.yml}"
COMPOSE_PROJECT_DIR="${COMPOSE_PROJECT_DIR:-$PROJECT_ROOT/deploy}"
TARGET_IMAGE=""
DB_RESTORE=""
DRY_RUN=0
CONFIRM=0
ALLOW_UNKNOWN_IMAGE=0
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-120}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:${WEB_PORT:-8088}/prod-api/ready}"
HEALTH_URL_EXPLICIT=0
BACKEND_IMAGE_REF="${BACKEND_IMAGE_REF:-stepby-backend:prod}"
BACKEND_CONTAINER="${BACKEND_CONTAINER:-stepby-backend}"
STATE_DIR="${STATE_DIR:-$PROJECT_ROOT/backups/rollback-state}"
PRE_RESTORE_DIR="${PRE_RESTORE_DIR:-$PROJECT_ROOT/backups/rollback-pre-restore}"

log() { echo "[rollback][$(date +%H:%M:%S)] $*"; }
err() { echo "[rollback][ERROR] $*" >&2; }
die() { err "$*"; exit 1; }

# 用法 = 本文件头部注释块（单一事实源，避免注释与 --help 两处漂移）
# 从标题行开始打印，遇到下一条 `# ====` 分隔线（块尾）停止；
# 早退出版实测过一次：条件写成 `NR>2` 时第 4 行的块首分隔线就把输出截成只剩标题。
usage() {
    awk 'NR>=3 { if (NR>4 && /^# ={10,}$/) exit; sub(/^# ?/, ""); print }' "${BASH_SOURCE[0]}"
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --to) [[ $# -ge 2 ]] || die "--to 需要一个镜像参数"; TARGET_IMAGE="$2"; shift 2 ;;
        --db-restore) [[ $# -ge 2 ]] || die "--db-restore 需要一个备份产物路径"; DB_RESTORE="$2"; shift 2 ;;
        --dry-run) DRY_RUN=1; shift ;;
        --confirm) CONFIRM=1; shift ;;
        --health-url) [[ $# -ge 2 ]] || die "--health-url 需要一个 URL"; HEALTH_URL="$2"; HEALTH_URL_EXPLICIT=1; shift 2 ;;
        --image-ref) [[ $# -ge 2 ]] || die "--image-ref 需要一个镜像名"; BACKEND_IMAGE_REF="$2"; shift 2 ;;
        --container) [[ $# -ge 2 ]] || die "--container 需要容器名"; BACKEND_CONTAINER="$2"; shift 2 ;;
        --allow-unknown-image) ALLOW_UNKNOWN_IMAGE=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "未知参数：$1（--help 看用法）" ;;
    esac
done

[[ -n "$TARGET_IMAGE" ]] || die "必须用 --to 指定回滚目标镜像（本脚本刻意不「猜上一个版本」：猜错就是在生产装一个未知版本）"
command -v docker >/dev/null 2>&1 || die "找不到 docker 命令"
command -v curl >/dev/null 2>&1 || die "找不到 curl（就绪判定要用它，不能靠「容器起了就是好了」）"

# ---------- 0.2 就绪判定端点：端口要从 compose 用的同一个 env 文件里取 ----------
# 实测坑：drill 部署的 deploy/.env 写的是 WEB_PORT=18088，而 HEALTH_URL 的缺省值是 8088。
# 用错端口的后果不是"报错难看"，而是**回滚明明成功却判不健康 ⇒ 触发自动退回**，
# 把一次正确操作洗成一次失败操作。显式 --health-url 优先，其次 shell 里的 WEB_PORT，最后 env 文件。
COMPOSE_ENV_FILE=""
[[ -f "$COMPOSE_PROJECT_DIR/.env" ]] && COMPOSE_ENV_FILE="$COMPOSE_PROJECT_DIR/.env"
if (( ! HEALTH_URL_EXPLICIT )); then
    if [[ -z "${WEB_PORT:-}" && -n "$COMPOSE_ENV_FILE" ]]; then
        WEB_PORT="$(grep -E '^[[:space:]]*(export[[:space:]]+)?WEB_PORT=' "$COMPOSE_ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"[:space:]')"
    fi
    HEALTH_URL="http://127.0.0.1:${WEB_PORT:-8088}/prod-api/ready"
fi

# ---------- 0.5 退库参数前置校验 ----------
# 必须在**任何变更动作之前**判完：否则"少给 --confirm"会先把生产应用停掉、
# 再报错（现场比报错前更糟）。实测过一次：--db-restore 缺 --confirm 时脚本已经走到停容器。
if [[ -n "$DB_RESTORE" ]]; then
    [[ -f "$DB_RESTORE" ]] || die "--db-restore 产物不存在：$DB_RESTORE"
    (( CONFIRM )) || die "--db-restore 会覆盖运行库数据，必须同时给 --confirm（不可逆动作）"
    [[ -n "${DATABASE_URL:-}" ]] || die "--db-restore 需要 DATABASE_URL（决定恢复到哪个库）"
    case "$DB_RESTORE" in
        *_postgres.dump) command -v pg_restore >/dev/null 2>&1 || die "缺少 pg_restore" ;;
        *_mysql.sql.gz)
            command -v mysql >/dev/null 2>&1 || die "缺少 mysql 客户端"
            [[ -n "${MYSQL_PWD:-}" ]] || die "MySQL 恢复请用 MYSQL_PWD 提供口令（不要把口令写进命令行参数）"
            ;;
        *) die "无法从产物名判断数据库类型（需 *_postgres.dump 或 *_mysql.sql.gz）：$DB_RESTORE" ;;
    esac
fi

run() {
    if (( DRY_RUN )); then
        echo "  [dry-run] $*"
    else
        "$@"
    fi
}

# ---------- 0. 目标镜像必须真实存在 ----------
# 不代为 pull：pull 是网络动作，而回滚现场常常正是仓库/网络出问题时；本地有 tag 才谈得上退回。
if ! docker image inspect "$TARGET_IMAGE" >/dev/null 2>&1; then
    die "本地不存在镜像 $TARGET_IMAGE（docker images 可查）。请先 docker pull 或确认 tag 拼写。"
fi
TARGET_ID=$(docker image inspect --format '{{.Id}}' "$TARGET_IMAGE")

# ---------- 0.6 目标镜像得真是本应用（换镜像之前先判，别等 compose 报错）----------
# 判据用镜像自己的启动配置：后端镜像 CMD 是 `./stepby-axum`，migrate 服务还要同镜像里的
# /app/migration。drill 里误把 redis:7-alpine 当回滚目标，compose 的 backend 依赖 migrate
# 一起失败（exit 127）——那种失败发生在"已经重打 tag"之后，现场比回滚前更糟。
# 自定义启动方式的镜像可用 --allow-unknown-image 显式跳过。
if (( ! ALLOW_UNKNOWN_IMAGE )); then
    LAUNCH="$(docker image inspect --format '{{json .Config.Entrypoint}} {{json .Config.Cmd}}' "$TARGET_IMAGE" 2>/dev/null || echo '')"
    case "$LAUNCH" in
        *stepby-axum*) : ;;
        *) die "目标镜像 $TARGET_IMAGE 的启动配置里没有 stepby-axum（Entrypoint/Cmd=${LAUNCH:-无法读取}）—— 它不是后端应用镜像，回滚过去等于把生产换成别的程序。
  确认是误判（例如你自定义了 entrypoint）就加 --allow-unknown-image。" ;;
    esac
    log "目标镜像启动配置预检通过：$LAUNCH"
fi

# ---------- 0.7 判定端点先可达，再动手 ----------
# /prod-api/ready 走前端 nginx 反代：前端没起时这个 URL 本来就不通。若在换完镜像之后
# 才发现，就绪判定会把"没起前端"当成"新镜像坏"⇒ 触发一次假自动退回，把正确操作洗成失败操作。
if (( ! DRY_RUN )) && [[ -z "$DB_RESTORE" ]]; then
    if ! curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
        die "就绪判定端点当前不可达：$HEALTH_URL
  回滚的就绪判定完全依赖它。请先确认前端容器在跑、WEB_PORT 与 ${COMPOSE_ENV_FILE:-当前 shell 环境} 一致，
  或改用 --health-url 直接打后端（如 http://127.0.0.1:8080/ready）。"
    fi
    log "就绪判定端点预检通过：$HEALTH_URL"
fi

# ---------- 1. 记录当前状态（"回滚的回滚"依据）----------
mkdir -p "$STATE_DIR"
STAMP="$(date +%Y%m%d_%H%M%S)"
STATE_FILE="$STATE_DIR/${STAMP}_rollback.txt"
CUR_ID=""
CUR_REF=""
if docker container inspect "$BACKEND_CONTAINER" >/dev/null 2>&1; then
    CUR_ID=$(docker container inspect --format '{{.Image}}' "$BACKEND_CONTAINER")
    # 回滚前的"是谁"要记在状态文件里，供"回滚的回滚"看。实测 `image inspect {{.Config.Image}}`
    # 对 --no-build 起来的容器是空的（镜像本身不带创建期 tag 记录），容器的 Config.Image 才有
    # `stepby-backend:prod` ⇒ 先取容器再退回镜像，两头都空才写占位。
    CUR_REF=$(docker container inspect --format '{{.Config.Image}}' "$BACKEND_CONTAINER" 2>/dev/null)
    [[ -n "$CUR_REF" ]] || CUR_REF=$(docker image inspect --format '{{.Config.Image}}' "$CUR_ID" 2>/dev/null || true)
    [[ -n "$CUR_REF" ]] || CUR_REF="(无 tag)"
fi
if [[ -n "$CUR_ID" ]]; then
    log "当前后端容器镜像：$CUR_REF（id=$CUR_ID）"
else
    log "后端容器 $BACKEND_CONTAINER 不存在（首次部署，或 --container 名字不对）"
fi
log "回滚目标：$TARGET_IMAGE（id=$TARGET_ID）"
{
    echo "stamp=$STAMP"
    echo "target=$TARGET_IMAGE"
    echo "target_id=$TARGET_ID"
    echo "previous_ref=${CUR_REF:-none}"
    echo "previous_id=${CUR_ID:-none}"
    echo "db_restore=${DB_RESTORE:-none}"
    echo "health_url=$HEALTH_URL"
} >"$STATE_FILE"
log "状态已记录：$STATE_FILE"

if [[ -n "$CUR_ID" && "$CUR_ID" == "$TARGET_ID" ]]; then
    log "目标与当前运行镜像是同一个 id ⇒ 镜像无需更换（tag 名可不同而内容相同）"
fi

# ---------- 2. compose 参数与复用动作 ----------
# compose 文件用了 ${VAR:?} 必填项：缺 .env 时必须由当前 shell 环境提供，而把 --env-file
# 指到不存在的路径会直接报错 ⇒ 两种情况显式分开判，不做"带上试试看"。
COMPOSE_ARGS=(-f "$COMPOSE_FILE")
if [[ -f "$COMPOSE_PROJECT_DIR/.env" ]]; then
    COMPOSE_ARGS+=(--env-file "$COMPOSE_PROJECT_DIR/.env")
else
    log "提示：$COMPOSE_PROJECT_DIR/.env 不存在，compose 的必填项需由当前 shell 环境提供"
fi

compose_up_backend() { run docker compose "${COMPOSE_ARGS[@]}" up -d --no-build backend; }
compose_stop_backend() { run docker compose "${COMPOSE_ARGS[@]}" stop backend; }

wait_healthy() {
    local waited=0
    while (( waited < HEALTH_TIMEOUT )); do
        if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
            log "/ready 就绪（等待 ${waited}s）：$HEALTH_URL"
            return 0
        fi
        sleep 3; waited=$((waited + 3))
    done
    err "${HEALTH_TIMEOUT}s 内 $HEALTH_URL 未就绪"
    return 1
}

# 回滚失败的统一收尾：把 :prod 按**回滚前的 image id** 打回去并重建。
# 两条失败路径共用（见第 3、4 步）：目标镜像不健康、以及 compose 重建直接失败。
revert_to_previous() {
    local why="$1"
    if [[ -z "$CUR_ID" ]]; then
        die "$why —— 且回滚前没有容器/镜像记录（首次部署），无法自动恢复；人工介入：$BACKEND_IMAGE_REF 现在指向 $TARGET_IMAGE"
    fi
    err "$why ⇒ 自动退回原镜像 ${CUR_REF:-（无 tag）} id=${CUR_ID}（按 image id 打 tag，不受 tag 覆盖影响）"
    docker tag "$CUR_ID" "$BACKEND_IMAGE_REF"
    docker compose "${COMPOSE_ARGS[@]}" up -d --no-build backend || true
    if wait_healthy; then
        die "已恢复到回滚前的镜像并重新健康；本次回滚失败（目标镜像 $TARGET_IMAGE 自身有问题）"
    fi
    die "回滚与原镜像都不健康 —— 停止自动化，人工介入：docker compose ${COMPOSE_ARGS[*]} logs --tail=200 backend"
}

# ---------- 3. 应用回滚：重打 tag + 重建 ----------
if (( DRY_RUN )); then
    log "[dry-run] 以下操作只打印不执行"
fi
log "把 $TARGET_IMAGE 重打为 $BACKEND_IMAGE_REF"
run docker tag "$TARGET_IMAGE" "$BACKEND_IMAGE_REF"
if [[ -n "$DB_RESTORE" ]]; then
    # 结构回退必须在**没有写入者**时做：边有请求写库边 DROP/建表 ⇒ 恢复出混合态。
    # b279 P1：原实现停在：compose_stop_backend 之后紧跟 `compose_up_backend || true`
    # ⇒ backend 在数据库恢复（第 5 步）**之前**就被重新拉起，连的仍是旧库：启动迁移/
    # 接受请求写入随时发生，第 5 步再 DROP/建表 ⇒ 恢复出"新写入 + 旧结构"的混合态，
    # 与紧邻注释"第 5 步恢复完再一起起"直接矛盾。删掉这次提前拉起：backend 保持停止
    # 直到第 5 步 pg_restore/mysql 恢复完成，末尾唯一的 compose_up_backend 才拉起应用。
    log "需要回退数据库 ⇒ 停 backend 直到第 5 步库恢复完成再起（全程无写入者）"
    compose_stop_backend
elif ! compose_up_backend; then
    # 实测坑（drill：把 redis:7-alpine 当回滚目标）：compose 的 backend 依赖 migrate 服务
    # 同镜像跑 `/app/migration`，目标镜像不是本应用时 `up` 会**直接失败**（exit 127），
    # 根本走不到健康等待。旧实现让 set -e 把脚本在这儿打断 ⇒ :prod 停在坏 tag、
    # 现场比回滚前更糟。所以 compose 失败也必须走同一套自动退回。
    if (( DRY_RUN )); then
        die "compose 重建失败（dry-run 下不该发生，见上面的 compose 命令输出）"
    fi
    revert_to_previous "compose 重建失败（目标镜像连容器都起不来）"
fi

# ---------- 4. 就绪判定（仅"只退应用"路径；退库路径在第 5 步末尾判）----------
if [[ -z "$DB_RESTORE" ]]; then
    if (( DRY_RUN )); then
        log "[dry-run] 跳过健康等待"
    elif ! wait_healthy; then
        if [[ "$CUR_ID" != "$TARGET_ID" ]]; then
            revert_to_previous "回滚后不健康"
        fi
        die "回滚后不健康，且没有可退回的原镜像记录（容器原本不存在）"
    fi
fi

# ---------- 5. 数据库（默认不回退，显式才做）----------
if [[ -z "$DB_RESTORE" ]]; then
    log "数据库：**未回退**。迁移工具只有 Migrator::up（无 downgrade），结构回退只能靠备份恢复。"
    log "  若新版本已写入与旧版本不兼容的数据，用备份恢复："
    log "    1) 产物由 deploy/scripts/backup.sh 生成；先核对校验和："
    log "       (cd <BACKUP_DIR> && sha256sum -c <产物>.sha256)"
    log "    2) PostgreSQL：口令走 PGPASSWORD 环境变量，pg_restore --clean --if-exists --no-owner --single-transaction --set=ON_ERROR_STOP=1 --dbname=<无口令 conninfo> <产物>.dump"
    log "       （--single-transaction + --set=ON_ERROR_STOP=1 必带：pg_restore 默认逐对象独立事务且遇错继续，"
    log "         配合 --clean 先 DROP 会把失败现场留成「部分新表/部分被 DROP 没建回/部分旧表」的混合态）"
    log "    3) MySQL     ：gzip -dc <产物>.sql.gz | mysql -h <host> -u <user> <db>"
    log "  要本脚本代劳（自动停应用 → 备份现库 → 恢复 → 起应用 → 判健康）："
    log "    $0 --to <image> --db-restore <产物> --confirm"
    log "回滚完成（应用）。"
    exit 0
fi

# 产物存在性 / --confirm / DATABASE_URL / 客户端可用性都已在第 0.5 步判完（那一步在任何
# 变更动作之前），这里不再重复判 —— 重复判的那几条一旦只在后面判，就会"先停生产再报错"。

# 恢复前的最后一道保险：先把当前库备一份。选错产物时这是唯一的回头路。
# pipefail 下 `A | sed` 会把 A 的失败传出来 ⇒ 用 if ! 接住，好让自解释的错误可见。
mkdir -p "$PRE_RESTORE_DIR"
if (( DRY_RUN )); then
    echo "  [dry-run] BACKUP_DIR=$PRE_RESTORE_DIR deploy/scripts/backup.sh"
else
    log "恢复前先备份当前库（保险，产物进 $PRE_RESTORE_DIR）"
    # 用"产物条数是否变多"判定新备份落地，而不是只看退出码：backup.sh 成功但一个组件
    # 都没产出（BACKUP_COMPONENTS 选空等）是真实存在的失法。
    n_before=$(find "$PRE_RESTORE_DIR" -maxdepth 1 -type f -name 'stepby_backup_*' 2>/dev/null | wc -l | tr -d ' ')
    if ! BACKUP_DIR="$PRE_RESTORE_DIR" "$PROJECT_ROOT/deploy/scripts/backup.sh" 2>&1 | sed 's/^/[pre-backup] /'; then
        die "恢复前备份失败 —— 拒绝在没有兜底备份的情况下覆盖运行库"
    fi
    n_after=$(find "$PRE_RESTORE_DIR" -maxdepth 1 -type f -name 'stepby_backup_*' 2>/dev/null | wc -l | tr -d ' ')
    if (( n_after <= n_before )); then
        die "恢复前备份没有产出新文件（$PRE_RESTORE_DIR 仍为 $n_after 个）—— 仍拒绝覆盖运行库"
    fi
fi

case "$DB_RESTORE" in
    *_postgres.dump)
        log "pg_restore --clean --if-exists --single-transaction --set=ON_ERROR_STOP=1 恢复到目标库（失败整体回滚，不留半恢复混合态）"
        # b316 D1：口令必须走 PGPASSWORD 环境变量，不进 argv（同机 ps /
        # /proc/<pid>/cmdline 可读）。此前整条 DATABASE_URL（含明文口令）直接塞进
        # --dbname，既进 argv，dry-run 时又被 run() 打印进日志。与同仓 backup.sh
        # 的 PG* 环境变量纪律、本脚本 mysql 分支的 MYSQL_PWD 纪律同源。
        # 拆 URL：postgresql://user:pass@host:port/db?query ⇒ 无口令 conninfo + PGPASSWORD。
        pg_rest="${DATABASE_URL#*://}"
        pg_cred="${pg_rest%%@*}"
        pg_hostdb="${pg_rest#*@}"
        [[ "$pg_rest" == *@* ]] || die "DATABASE_URL 缺少凭据段（user:pass@host/db），无法安全传给 pg_restore"
        pg_user="${pg_cred%%:*}"
        pg_pass="${pg_cred#*:}"
        [[ "$pg_cred" == *:* ]] || die "DATABASE_URL 缺少口令段（user:pass@host/db）"
        pg_query=""
        [[ "$pg_hostdb" == *\?* ]] && { pg_query="${pg_hostdb#*\?}"; pg_hostdb="${pg_hostdb%%\?*}"; }
        pg_db="${pg_hostdb#*/}"
        [[ "$pg_hostdb" == */* ]] || die "DATABASE_URL 缺少数据库名（…/db）"
        # 口令/用户名做百分号解码（与 backup.sh parse_url 同口径）
        pg_user="$(printf '%s' "$pg_user" | sed 's/%40/@/g;s/%3A/:/g;s/%2F/\//g;s/%25/%/g')"
        pg_pass="$(printf '%s' "$pg_pass" | sed 's/%40/@/g;s/%3A/:/g;s/%2F/\//g;s/%25/%/g')"
        # 无口令 conninfo：host:port/dbname + 原 query（ssl 等）；口令只经环境变量。
        pg_safe_db="postgresql://${pg_user}@${pg_hostdb}"
        [[ -n "$pg_query" ]] && pg_safe_db="${pg_safe_db}?${pg_query}"
        # --clean --if-exists：先 DROP 再建，避免"旧对象还在 ⇒ 恢复半成功"的混合结构。
        # b326 B1：必须再带 --single-transaction + --set=ON_ERROR_STOP=1。默认 pg_restore
        # 逐对象独立事务、遇错继续；配合 --clean 先 DROP，任何一步失败都会留下"部分表已换
        # 新结构、部分表被 DROP 没建回、部分表还是旧结构"的混合态。此时 backend 已在第 3 步
        # 停掉、:prod tag 已改，而本路径明确不做自动退回 ⇒ 生产停机 + DB 混合态。
        # 两项开关与 --clean/--if-exists 兼容，且与应用层 sys_backup_service.rs::pg_restore_args()
        # 的原子+fail-closed 契约同口径（形状锁在 scripts/probe_path_audit.py）。
        PGPASSWORD="$pg_pass" run pg_restore --clean --if-exists --no-owner --single-transaction --set=ON_ERROR_STOP=1 --dbname="$pg_safe_db" "$DB_RESTORE"
        ;;
    *_mysql.sql.gz)
        rest="${DATABASE_URL#mysql://}"
        cred="${rest%%@*}"; hostdb="${rest#*@}"
        host="${hostdb%%/*}"; dbname="${hostdb#*/}"; dbname="${dbname%%\?*}"
        dbhost="${host%%:*}"; dbport="${host#*:}"
        [[ "$host" == *:* ]] || dbport="3306"
        dbuser="${cred%%:*}"
        if (( DRY_RUN )); then
            echo "  [dry-run] gzip -dc $DB_RESTORE | mysql -h $dbhost -P $dbport -u $dbuser $dbname"
        else
            gzip -dc "$DB_RESTORE" | mysql -h "$dbhost" -P "$dbport" -u "$dbuser" "$dbname"
        fi
        ;;
    *)
        die "无法从产物名判断数据库类型（需 *_postgres.dump 或 *_mysql.sql.gz）：$DB_RESTORE"
        ;;
esac

log "库已回退到产物时间点；起应用并再判一次健康（结构变旧后新版本可能直接起不来）"
compose_up_backend
if (( DRY_RUN )); then
    log "[dry-run] 跳过健康等待"
elif ! wait_healthy; then
    die "回退库之后应用不健康 —— 人工确认应用版本与库结构是否匹配（本脚本不自动再动库）"
fi
log "回滚完成（应用 + 数据库）。"
