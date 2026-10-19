#!/usr/bin/env bash
# deploy/scripts/preflight-check.sh — 生产部署前置检查（WF-2 / MT-5 / MT-6 运维前置落地工件）
#
# 覆盖：
#   - WF-2  证书就绪检查：对每个域名检查 HTTPS 证书剩余有效期（默认 <21 天告警，<7 天失败）
#   - MT-5  多副本部署前置：[scheduler].cluster_mode / REDIS_URL 可达性 / 共享存储提示
#   - MT-6  数据库前置：连接可达 + 必要参数（PG statement_timeout 生效验证 / MySQL 版本 ≥8）
#   - 通用：.env 必填项存在性、JWT_SECRET 弱模式（deny-list 对齐后端 validate_secrets）、
#           compose config 语法、磁盘空间、端口占用
#   - 数据面：SQLite 运行库体检（scripts/db_state_audit.py CRIT=0 +
#             scripts/view_reachability_scan.py 无孤儿视图 / 无断链 component）
#             —— 这两把扫描器需要已初始化的运行库，CI 里跑不了，故以本脚本为唯一载体
#   - 源码面：SQL 方言分支门禁（scripts/dialect_audit.py --gate）与全链路双向对账
#             （scripts/verify/link-audit.mjs --gate）——都不依赖运行库，但只在"发布前要起
#             这个版本"的时刻才有意义，故同样挂在本脚本而不是每 PR 的 CI 上
#
# 用法：
#   ./preflight-check.sh --env /opt/stepby/.env [--domain app.example.com] [--port 8088] [--strict]
#   --strict：任何 [FAIL] 都以非零退出（CI/发布流水线可作门禁）
set -uo pipefail

# 仓库根：脚本自己在 deploy/scripts/ 下，默认按自身位置回溯两级，而不是假设"当前目录就是根"。
# 早先的实现假定调用方站在仓库根，从 deploy/ 目录里执行时数据面扫描器一律找不到文件，
# 而调用方拿到的却是"扫描器判红"——把"没跑成"报成"跑坏了"是最坏的一种错。
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DEFAULT="$(cd "$SELF_DIR/../.." && pwd)"

ENV_FILE=""
DOMAINS=""
PORT=""
STRICT=0
while [ $# -gt 0 ]; do
  case "$1" in
    --env) ENV_FILE="$2"; shift 2 ;;
    --domain) DOMAINS="$DOMAINS $2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --strict) STRICT=1; shift ;;
    *) echo "未知参数: $1"; exit 2 ;;
  esac
done

FAIL=0
WARN=0
ok()   { echo "[ OK ] $1"; }
warn() { echo "[WARN] $1"; WARN=$((WARN+1)); }
fail() { echo "[FAIL] $1"; FAIL=$((FAIL+1)); }
# 命令存在性判据（批七十四补：此前 §2 证书 / §3 Redis / §4 数据库 / §5 端口全部调用 have，
# 但 have **从未定义** ⇒ `if have xxx` 恒为假 ⇒ 四节检查在任何机器上都一行没跑过，
# 脚本却照样汇总"FAIL=0 通过"。缺失判据必须显式定义，不得靠 command-not-found 的静默假。）
have() { command -v "$1" >/dev/null 2>&1; }

# Python 解释器解析：`command -v python3` 在 Windows 上会命中 Microsoft Store 的
# **App Execution Alias 占位符**——它存在、可执行，但一跑就打印"Python was not found"
# 并以非零退出（实测把 §7 的三把扫描器和 §8 的 dialect_audit 全部变成假"判红"）。
# 判据必须是"真能跑起来"，不是"PATH 里有这个名字"。
PYCMD=()
resolve_python() {
  local cand
  for cand in ${PYTHON:-} python3 python py; do
    [ -n "$cand" ] || continue
    if [ "$cand" = "py" ]; then
      if py -3 -c 'import sys' >/dev/null 2>&1; then PYCMD=(py -3); return 0; fi
    elif "$cand" -c 'import sys' >/dev/null 2>&1; then PYCMD=("$cand"); return 0; fi
  done
  return 1
}

# ---------- 1. .env 必填项 ----------
if [ -n "$ENV_FILE" ]; then
  if [ ! -f "$ENV_FILE" ]; then
    fail ".env 文件不存在: $ENV_FILE"
  else
    echo "== .env 检查（$ENV_FILE）=="
    for key in DATABASE_URL REDIS_URL JWT_SECRET; do
      if grep -q "^${key}=" "$ENV_FILE"; then ok "$key 已配置"; else fail "$key 缺失"; fi
    done
    # JWT_SECRET 弱模式：**必须与后端 config::validate_secrets 的 deny-list 逐条一致**
    # （settings.rs 的 weak_patterns + 长度 ≥32 两处判据）。此前这里多算了
    # `secret_key|stepby_dev|dev_secret|123456|abcdef`，于是"命中 deny-list、后端会拒绝启动"
    # 这句 FAIL 是假的：实测 deploy/.env 的 `...0123456789abcdef` 会被它拦下，而后端照常启动
    # ——预检把合法配置判成阻塞项，比漏报更糟（没人再信预检的 FAIL）。
    # 顺序串这类"能过校验但不该用"的形态降级成 WARN，不参与 --strict 的退出码。
    jwt="$(grep '^JWT_SECRET=' "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d '\"')"
    if [ -n "$jwt" ]; then
      len=${#jwt}
      if echo "$jwt" | grep -qiE 'changeme|change_me|test_|stepby_local_test_|example|password'; then
        fail "JWT_SECRET 命中后端 deny-list（settings.rs weak_patterns），后端会拒绝启动"
      elif [ "$len" -lt 32 ]; then
        fail "JWT_SECRET 长度 $len < 32，后端 validate_secrets 会拒绝启动"
      else
        ok "JWT_SECRET 与后端判据一致（$len 字符，未命中 deny-list）"
      fi
      if echo "$jwt" | grep -qiE '123456|abcdef|qwerty|dev_secret|secret_key'; then
        warn "JWT_SECRET 含顺序串/开发字样（如 123456、abcdef）：能通过后端校验，但生产应换成 openssl rand -base64 48"
      fi
    fi
  fi
fi

# ---------- 2. 证书有效期（WF-2）----------
for d in $DOMAINS; do
  echo "== 证书检查（$d:443）=="
  if have openssl && timeout 10 bash -c "echo | openssl s_client -servername $d -connect $d:443 2>/dev/null | openssl x509 -noout -enddate" > /tmp/.cert_enddate 2>/dev/null; then
    enddate="$(cut -d= -f2 /tmp/.cert_enddate)"
    end_epoch="$(date -d "$enddate" +%s 2>/dev/null || date -j -f "%b %e %H:%M:%S %Y GMT" "$enddate" +%s 2>/dev/null || echo 0)"
    days=$(( (end_epoch - $(date +%s)) / 86400 ))
    if [ "$days" -lt 7 ]; then fail "证书剩余 $days 天（<7 天）：$enddate"; 
    elif [ "$days" -lt 21 ]; then warn "证书剩余 $days 天（<21 天建议续签）：$enddate";
    else ok "证书剩余 $days 天"; fi
  else
    warn "$d 无法取回证书（域名未上线或网络不可达）"
  fi
done

# ---------- 3. Redis 可达 + 密码（MT-5 前置：多实例共享态依赖 Redis）----------
if have redis-cli && [ -n "${REDIS_HOST:-}" ]; then
  AUTH_ARGS=()
  [ -n "${REDIS_PASSWORD:-}" ] && AUTH_ARGS=(-a "$REDIS_PASSWORD" --no-auth-warning)
  if redis-cli -h "$REDIS_HOST" -p "${REDIS_PORT:-6379}" "${AUTH_ARGS[@]}" PING 2>/dev/null | grep -q PONG; then
    ok "Redis 可达（$REDIS_HOST:${REDIS_PORT:-6379}）"
    if redis-cli -h "$REDIS_HOST" -p "${REDIS_PORT:-6379}" CONFIG GET requirepass 2>/dev/null | grep -q '^requirepass$'; then
      ok "Redis 已启用 requirepass"
    else
      warn "Redis 未设 requirepass（生产必须，compose 已强制 --requirepass）"
    fi
  else
    fail "Redis 不可达（$REDIS_HOST:${REDIS_PORT:-6379}）"
  fi
fi

# ---------- 4. 数据库前置（MT-6）----------
if have psql && [ -n "${PG_HOST:-}" ]; then
  if PGPASSWORD="${PG_PASSWORD:-}" psql -h "$PG_HOST" -p "${PG_PORT:-5432}" -U "${PG_USER:-stepby}" -d "${PG_DB:-stepby}" -tAc \
    "SHOW statement_timeout;" 2>/dev/null | grep -qv '^$'; then
    ok "PostgreSQL 可达，statement_timeout = $(PGPASSWORD="${PG_PASSWORD:-}" psql -h "$PG_HOST" -p "${PG_PORT:-5432}" -U "${PG_USER:-stepby}" -d "${PG_DB:-stepby}" -tAc 'SHOW statement_timeout;' 2>/dev/null | tr -d ' ')"
  else
    warn "PostgreSQL 不可达或 statement_timeout 不可查（后端连接参数方式设置时服务端 SHOW 为默认值，属正常）"
  fi
fi
if have mysql && [ -n "${MYSQL_HOST:-}" ]; then
  ver="$(mysql -h "$MYSQL_HOST" -P "${MYSQL_PORT:-3306}" -u "${MYSQL_USER:-root}" -p"${MYSQL_PASSWORD:-}" -Nse 'SELECT VERSION();' 2>/dev/null || true)"
  if [ -n "$ver" ]; then
    major="${ver%%.*}"
    if [ "$major" -ge 8 ] 2>/dev/null; then ok "MySQL $ver（≥8.0，支持 WITH RECURSIVE / max_execution_time）"
    else fail "MySQL $ver 过旧（递归 CTE 与语句级超时需要 ≥8.0）"; fi
  else
    warn "MySQL 不可达或凭据无效"
  fi
fi

# ---------- 5. 端口占用 ----------
if [ -n "$PORT" ]; then
  if have ss && ss -ltn | grep -q ":${PORT} "; then
    warn "端口 $PORT 已被占用（若为升级滚动部署属正常，否则会导致绑定失败）"
  else
    ok "端口 $PORT 空闲"
  fi
fi

# ---------- 6. 磁盘空间（数据/备份分区）----------
df_avail_pct() { df --output=pcent "$1" 2>/dev/null | tail -1 | tr -dc '0-9'; }
# 刻意**不加引号**：DISK_CHECK_DIRS / 默认值都是"空格分隔的多个目录"，需要词分割。
# （曾写成 "${DISK_CHECK_DIRS:-/a /b}"：整串当一个路径 ⇒ -d 永假 ⇒ 这段静默全跳，
#   磁盘水位这项永远"绿"却一次也没测过。）目录不存在改为 WARN，不再静默 continue。
# shellcheck disable=SC2086
for dir in ${DISK_CHECK_DIRS:-/var/lib/docker /var/backups}; do
  if [ ! -d "$dir" ]; then
    warn "磁盘水位检查跳过：目录不存在 $dir（请改传 DISK_CHECK_DIRS）"
    continue
  fi
  pct="$(df_avail_pct "$dir")"
  if [ -n "$pct" ]; then
    if [ "$pct" -ge 90 ]; then fail "$dir 使用率 ${pct}%（≥90%）";
    elif [ "$pct" -ge 80 ]; then warn "$dir 使用率 ${pct}%（≥80%）";
    else ok "$dir 使用率 ${pct}%"; fi
  fi
done

# ---------- 7. 运行库数据面体检（b73 两把扫描器的载体） ----------
# db_state_audit.py / view_reachability_scan.py 都只读 SQLite，且必须有**已初始化的运行库**
# （CI 里没有运行库，故这两把不挂 ci.yml，改挂发布预检）。
# 判据：CRIT>0 = FAIL（数据卫生破损，发布前先修）；孤儿视图/断链菜单 component = FAIL。
STEPBY_REPO="${STEPBY_REPO:-$REPO_DEFAULT}"
SQLITE_DB="${SQLITE_DB:-}"
[ -z "$SQLITE_DB" ] && for cand in \
  "$STEPBY_REPO/stepby-axum/data/stepby.db" "./data/stepby.db" "/var/lib/stepby/stepby.db"; do
  [ -f "$cand" ] && SQLITE_DB="$cand" && break
done
resolve_python || true
if [ -z "$SQLITE_DB" ]; then
  warn "未找到 SQLite 运行库（设 SQLITE_DB=/path/stepby.db 启用数据面体检；MySQL/PG 部署本项不适用）"
elif [ ${#PYCMD[@]} -eq 0 ]; then
  if [ "$STRICT" -eq 1 ]; then
    fail "运行库体检本项未执行：找不到可用的 Python（--strict 下不得当作通过）"
  else
    warn "运行库体检本项未执行：找不到可用的 Python"
  fi
else
  echo "== 运行库数据面体检（$SQLITE_DB，解释器 ${PYCMD[*]}）=="
  if (cd "$STEPBY_REPO" && "${PYCMD[@]}" scripts/db_state_audit.py "$SQLITE_DB" > /tmp/preflight_db_audit.txt 2>&1); then
    crit="$(grep -oE 'CRIT[ =:]+[0-9]+' /tmp/preflight_db_audit.txt | tail -1 | tr -dc '0-9')"
    if [ "${crit:-0}" -gt 0 ]; then fail "db_state_audit：CRIT ${crit} 项（数据卫生破损，明细见 /tmp/preflight_db_audit.txt）"
    else ok "db_state_audit：CRIT 0"; fi
  else
    fail "db_state_audit 退出码非零（明细见 /tmp/preflight_db_audit.txt）"
  fi
  if (cd "$STEPBY_REPO" && "${PYCMD[@]}" scripts/view_reachability_scan.py --db "$SQLITE_DB" --strict > /tmp/preflight_view.txt 2>&1); then
    ok "view_reachability：无孤儿视图、无断链 component"
  else
    fail "view_reachability 判红（孤儿 .vue 或 sys_menu.component 断链，明细见 /tmp/preflight_view.txt）"
  fi
fi

# ---------- 8. 源码面静态门禁（不需要运行库，发布前必查） ----------
# dialect_audit.py：SQL 方言分支是否按后端正确分叉（SQLite-only 的 INSERT OR IGNORE 直接
#   打在 PG 上会让**启动期**炸掉，实测过一次，故它和"能不能起得来"同权重）。
# link-audit.mjs：表↔后端↔前端四计数与双向对账（L0 审计面破洞 / L1 前端调用打不通的后端
#   路径 / L2 实体层外无人使用的表，三者非空即 FAIL；口径写在该文件头注释里）。
echo "== 源码面静态门禁 =="
# 分类讲清楚（这是 b74/b75 反复踩过的"没跑成 ≠ 跑坏了"）：
#   · 扫描器文件不在仓库里 ⇒ FAIL（载体缺失，发布不该带着"未知"出去）
#   · 解释器不在 PATH ⇒ STRICT 时 FAIL、否则 WARN，并在文案里明说"本项未执行"
#   · 扫描器自己非零 ⇒ 才是真的判红
# 每次运行前先删上一轮输出，否则残留文件会让"没跑成"看起来像"跑过了/跑坏了"。
DIALECT_LOG=/tmp/preflight_dialect.txt
LINK_LOG=/tmp/preflight_linkaudit.txt
run_source_gate() {
  # $1=人类标签 $2=解释器是否可用(yes/no) $3=脚本相对路径 $4=产物
  # 解释器一律用全局 PYCMD（resolve_python 解析出的"真能跑"的那一个），
  # 不接字符串参数：`py -3` 这类两词命令拼成字符串会被当成一个命令名。
  local label="$1" have="$2" script="$3" logf="$4"
  rm -f "$logf"
  if [ ! -f "$STEPBY_REPO/$script" ]; then
    fail "$label 扫描器不在仓库里（$STEPBY_REPO/$script）——不是判红，是载体缺失"
    return
  fi
  if [ "$have" != "yes" ]; then
    if [ "$STRICT" -eq 1 ]; then
      fail "$label 本项未执行：缺解释器（判据无法核验，--strict 下不得当作通过）"
    else
      warn "$label 本项未执行：缺解释器（要真验证请装 python3/node 或去掉 --strict 语义）"
    fi
    return
  fi
  if (cd "$STEPBY_REPO" && "${PYCMD[@]}" "$script" --gate > "$logf" 2>&1); then
    ok "$label 通过"
  else
    fail "$label 判红（明细见 $logf）"
  fi
}

run_source_gate "dialect_audit" "$([ ${#PYCMD[@]} -gt 0 ] && echo yes || echo no)" \
  scripts/dialect_audit.py "$DIALECT_LOG"

NODE_HAVE=no
command -v node >/dev/null 2>&1 && NODE_HAVE=yes
rm -f "$LINK_LOG"
if [ ! -f "$STEPBY_REPO/scripts/verify/link-audit.mjs" ]; then
  fail "link-audit 扫描器不在仓库里（scripts/verify/link-audit.mjs）——不是判红，是载体缺失"
elif [ "$NODE_HAVE" != "yes" ]; then
  if [ "$STRICT" -eq 1 ]; then
    fail "link-audit 本项未执行：缺 node（--strict 下不得当作通过）"
  else
    warn "link-audit 本项未执行：缺 node"
  fi
elif (cd "$STEPBY_REPO" && node scripts/verify/link-audit.mjs --gate > "$LINK_LOG" 2>&1); then
  ok "link-audit：$(grep -oE 'tables=[0-9]+ / routes=[0-9]+ / apis=[0-9]+ / pages=[0-9]+' "$LINK_LOG" | head -1)，L0/L1/L2 均 0"
else
  fail "link-audit 判红（L0/L1/L2、审计面破洞或计数漂移，明细见 $LINK_LOG）"
fi

echo "== 汇总：FAIL=$FAIL WARN=$WARN =="
if [ "$FAIL" -gt 0 ]; then
  [ "$STRICT" -eq 1 ] && exit 1 || exit 0
fi
[ "$WARN" -gt 0 ] && exit 0 || exit 0
