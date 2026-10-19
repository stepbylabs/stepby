#!/usr/bin/env bash
# =============================================================================
# backup-db.sh — Stepby 数据库备份脚本（P1-13: R8-CONF-012）
# =============================================================================
#
# 用途：
#   根据 DATABASE_URL 协议前缀自动识别数据库类型，执行全量备份。
#   支持 PostgreSQL / MySQL / SQLite 三种数据库。
#
# 用法：
#   ./scripts/backup-db.sh                                  # 从 .env 读取 DATABASE_URL
#   ENV_FILE=./stepby-axum/.env ./scripts/backup-db.sh     # 指定 .env 路径
#   DATABASE_URL=postgres://u:p@h:5432/db ./scripts/backup-db.sh
#
# 备份策略：
#   - PostgreSQL / MySQL：导出为 .sql 文本文件（pg_dump / mysqldump）
#   - SQLite：使用 sqlite3 .backup 生成 .db 二进制一致性快照
#   - 命名规则：backup_YYYYMMDD_HHMMSS.{sql|db}
#   - 存放目录：<项目根>/backups/
#   - 保留最近 14 天的备份，超出自动清理
#
# 与应用内备份的关系：
#   - 系统管理面的 /system/backup 备份到 <后端仓库>/backups/（stepby-axum/backups/），
#     由 sys_backup_service 自动轮转（保留最近 10 份整库备份）；
#   - 本脚本备份到 <项目根>/backups/，命名 backup_* 前缀，两条链路互不影响。
#
# 依赖（按实际数据库类型仅需对应客户端）：
#   - PostgreSQL：pg_dump
#   - MySQL：mysqldump
#   - SQLite：sqlite3
#
# .env 文件查找顺序：
#   1. ENV_FILE 环境变量指定的路径
#   2. 项目根目录下的 .env
#   3. stepby-axum/.env
#   仅用 grep 解析 DATABASE_URL，不依赖 dotenv。
#
# 退出码：0 成功；1 失败（错误信息输出到 stderr）
# =============================================================================
set -euo pipefail

# ---------- 路径与常量 ----------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# 项目根目录 = scripts/ 的父目录
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKUP_DIR="$PROJECT_ROOT/backups"
RETAIN_DAYS=14

# .env 文件所在目录（用于解析 SQLite 相对路径），默认当前工作目录
ENV_FILE_DIR="$PWD"

# ---------- 日志输出 ----------
log() { echo "[backup] $*" >&2; }
err() { echo "[backup][ERROR] $*" >&2; }

# ---------- 读取 DATABASE_URL ----------
# 优先使用已导出的 DATABASE_URL；否则从 .env 文件用 grep 解析
load_database_url() {
    if [[ -n "${DATABASE_URL:-}" ]]; then
        return 0
    fi

    local env_file=""
    local candidates=()
    if [[ -n "${ENV_FILE:-}" ]]; then
        candidates+=("$ENV_FILE")
    fi
    candidates+=("$PROJECT_ROOT/.env")
    candidates+=("$PROJECT_ROOT/stepby-axum/.env")

    for f in "${candidates[@]}"; do
        if [[ -f "$f" ]]; then
            env_file="$f"
            break
        fi
    done

    if [[ -z "$env_file" ]]; then
        err "未找到 .env 文件，请设置 DATABASE_URL 环境变量或通过 ENV_FILE 指定路径"
        return 1
    fi

    log "从 $env_file 读取 DATABASE_URL"
    ENV_FILE_DIR="$(cd "$(dirname "$env_file")" && pwd)"

    # 使用 grep 解析：匹配 DATABASE_URL= 开头的行
    local line
    line=$(grep -E '^[[:space:]]*DATABASE_URL[[:space:]]*=' "$env_file" | head -n1 || true)
    if [[ -z "$line" ]]; then
        err "$env_file 中未找到 DATABASE_URL 配置"
        return 1
    fi

    # 去掉 "DATABASE_URL" 与 "=" 前缀
    local value="${line#*DATABASE_URL}"
    value="${value#*=}"
    # 去除首尾空白与包裹引号
    value="$(echo "$value" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/")"

    if [[ -z "$value" ]]; then
        err "$env_file 中 DATABASE_URL 值为空"
        return 1
    fi
    export DATABASE_URL="$value"
}

# 解析 DATABASE_URL，提取协议 / 用户 / 密码 / 主机 / 端口 / 库名 / 路径
parse_database_url() {
    local url="$DATABASE_URL"
    DB_PROTOCOL="${url%%://*}"
    local rest="${url#*://}"

    case "$DB_PROTOCOL" in
        postgres|postgresql)
            DB_PROTOCOL="postgres"
            parse_authority "$rest"
            ;;
        mysql)
            parse_authority "$rest"
            ;;
        sqlite)
            # 形如 path/to/db.sqlite?mode=rwc 或 /abs/path/db.sqlite?params
            DB_PATH="${rest%%\?*}"
            DB_USER=""; DB_PASS=""; DB_HOST=""; DB_PORT=""; DB_NAME=""
            # 相对路径以 .env 所在目录为基准解析，避免依赖运行时 CWD
            if [[ "$DB_PATH" != /* ]]; then
                DB_PATH="$ENV_FILE_DIR/$DB_PATH"
            fi
            ;;
        *)
            err "不支持的数据库协议: $DB_PROTOCOL（支持 postgres / mysql / sqlite）"
            return 1
            ;;
    esac
}

# 解析 user:pass@host:port/dbname?params 形式
parse_authority() {
    local rest="$1"
    local auth_and_path authority hostport path userinfo
    # 去掉 query string
    auth_and_path="${rest%%\?*}"
    # authority 与 path 用第一个 / 分隔
    if [[ "$auth_and_path" == */* ]]; then
        authority="${auth_and_path%%/*}"
        path="${auth_and_path#*/}"
    else
        authority="$auth_and_path"
        path=""
    fi
    DB_NAME="$path"

    # authority 形如 user:pass@host:port
    if [[ "$authority" == *@* ]]; then
        userinfo="${authority%%@*}"
        hostport="${authority#*@}"
        DB_USER="${userinfo%%:*}"
        if [[ "$userinfo" == *:* ]]; then
            DB_PASS="${userinfo#*:}"
        else
            DB_PASS=""
        fi
    else
        DB_USER=""
        DB_PASS=""
        hostport="$authority"
    fi

    # host:port
    if [[ "$hostport" == *:* ]]; then
        DB_HOST="${hostport%:*}"
        DB_PORT="${hostport##*:}"
    else
        DB_HOST="$hostport"
        DB_PORT=""
    fi

    # 端口默认值
    if [[ -z "$DB_PORT" ]]; then
        case "$DB_PROTOCOL" in
            postgres) DB_PORT="5432" ;;
            mysql)    DB_PORT="3306" ;;
        esac
    fi
}

# ---------- 备份执行 ----------
backup_postgres() {
    command -v pg_dump >/dev/null 2>&1 || { err "未找到 pg_dump，请安装 PostgreSQL 客户端"; return 1; }
    [[ -n "$DB_NAME" ]] || { err "PostgreSQL URL 缺少数据库名"; return 1; }
    local out="$BACKUP_DIR/$BACKUP_FILENAME.sql"
    log "PostgreSQL: 备份 $DB_HOST:$DB_PORT/$DB_NAME → $out"
    # PGPASSWORD 传递密码，避免命令行暴露
    if ! PGPASSWORD="$DB_PASS" pg_dump \
        -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
        --no-owner --no-privileges -f "$out" 2>>"$LOG_FILE"; then
        err "pg_dump 失败，详见 $LOG_FILE"
        return 1
    fi
    BACKUP_OUTPUT="$out"
}

backup_mysql() {
    command -v mysqldump >/dev/null 2>&1 || { err "未找到 mysqldump，请安装 MySQL 客户端"; return 1; }
    [[ -n "$DB_NAME" ]] || { err "MySQL URL 缺少数据库名"; return 1; }
    local out="$BACKUP_DIR/$BACKUP_FILENAME.sql"
    log "MySQL: 备份 $DB_HOST:$DB_PORT/$DB_NAME → $out"
    # MYSQL_PWD 传递密码，避免 -p 暴露在进程列表
    if ! MYSQL_PWD="$DB_PASS" mysqldump \
        -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" \
        --single-transaction --quick --routines --triggers --events \
        "$DB_NAME" > "$out" 2>>"$LOG_FILE"; then
        err "mysqldump 失败，详见 $LOG_FILE"
        return 1
    fi
    BACKUP_OUTPUT="$out"
}

backup_sqlite() {
    command -v sqlite3 >/dev/null 2>&1 || { err "未找到 sqlite3，请安装 SQLite 客户端"; return 1; }
    [[ -n "$DB_PATH" ]] || { err "SQLite URL 缺少数据库路径"; return 1; }
    [[ -f "$DB_PATH" ]] || { err "SQLite 数据库文件不存在: $DB_PATH"; return 1; }
    local out="$BACKUP_DIR/$BACKUP_FILENAME.db"
    log "SQLite: 备份 $DB_PATH → $out"
    # .backup 生成一致性二进制快照（正确处理 WAL，优于直接 cp）
    if ! sqlite3 "$DB_PATH" ".backup '$out'" 2>>"$LOG_FILE"; then
        err "sqlite3 .backup 失败，详见 $LOG_FILE"
        return 1
    fi
    BACKUP_OUTPUT="$out"
}

# ---------- 清理过期备份 ----------
cleanup_old_backups() {
    log "清理 ${RETAIN_DAYS} 天前的备份..."
    local deleted=0 now age mtime bn file
    now=$(date +%s)
    while IFS= read -r -d '' file; do
        bn="$(basename "$file")"
        case "$bn" in
            backup_*.sql|backup_*.db) ;;
            *) continue ;;
        esac
        # 兼容 GNU（-c %Y）与 BSD（-f %m）stat
        mtime=$(stat -c %Y "$file" 2>/dev/null || stat -f %m "$file" 2>/dev/null || echo 0)
        age=$(( (now - mtime) / 86400 ))
        if (( age > RETAIN_DAYS )); then
            rm -f "$file"
            log "删除过期备份: $bn（${age} 天前）"
            deleted=$((deleted + 1))
        fi
    done < <(find "$BACKUP_DIR" -type f -print0 2>/dev/null)
    log "清理完成，删除 $deleted 个过期备份"
}

# ---------- 主流程 ----------
main() {
    load_database_url || return 1
    parse_database_url || return 1

    mkdir -p "$BACKUP_DIR"
    LOG_FILE="$BACKUP_DIR/backup.log"

    local ts
    ts=$(date +%Y%m%d_%H%M%S)
    BACKUP_FILENAME="backup_$ts"

    BACKUP_OUTPUT=""
    case "$DB_PROTOCOL" in
        postgres) backup_postgres || return 1 ;;
        mysql)    backup_mysql    || return 1 ;;
        sqlite)   backup_sqlite   || return 1 ;;
    esac

    if [[ -z "$BACKUP_OUTPUT" ]] || [[ ! -f "$BACKUP_OUTPUT" ]]; then
        err "备份文件未生成"
        return 1
    fi

    local size
    size=$(du -h "$BACKUP_OUTPUT" | cut -f1)
    log "备份成功: $BACKUP_OUTPUT ($size)"

    cleanup_old_backups || log "警告: 清理过期备份时出现异常，已忽略"
    return 0
}

main "$@" || { err "数据库备份失败"; exit 1; }

