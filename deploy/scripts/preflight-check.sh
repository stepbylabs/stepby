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
#
# 三种结局（b146 固化，全文一致）：
#   [ OK ]   跑过且干净
#   [WARN]   跑过了，但结论是"要人看一眼"
#   [FAIL]   跑过了且判红，**或"要求查却查不了"**（缺 psql/redis-cli/openssl/node…）
#   [SKIP]   本轮没有跑，且**这件事本身是合法的**（不适用 / 未给目标）——只计数、不算通过
# 分界线：一项检查在**当前部署形态下确实应当执行**（DATABASE_URL 是 postgres 就要查 PG、
# --strict 承诺了"都查过"）而工具缺失时，必须 FAIL 而不是 SKIP；把"没跑成"记成 SKIP
# 再记成"通过"，是本脚本改造前四节静默不跑却汇总 FAIL=0 的成因。
# §3/§4 的目标来自（显式环境变量 > --env 文件里的 REDIS_URL / DATABASE_URL），
# 与后端 settings.rs 的 env 优先级（`DATABASE_URL > REDIS_URL > JWT_SECRET`）同一口径；
# 改造前它们读的是 PG_HOST/MYSQL_HOST/REDIS_HOST 这三个**本仓任何配置里都不存在**的键。
set -uo pipefail

# 仓库根：脚本自己在 deploy/scripts/ 下，默认按自身位置回溯两级，而不是假设"当前目录就是根"。
# 早先的实现假定调用方站在仓库根，从 deploy/ 目录里执行时数据面扫描器一律找不到文件，
# 而调用方拿到的却是"扫描器判红"——把"没跑成"报成"跑坏了"是最坏的一种错。
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DEFAULT="$(cd "$SELF_DIR/../.." && pwd)"
# 自检要**读自己**（切片判形状），所以路径必须在任何 cd 之前定成绝对路径；
# 用相对路径的话，一旦调用方从别的目录进来就会读到"另一份"或干脆读不到，
# 而读不到的 awk 输出空集 ⇒ 所有形状闸恒绿（AGENTS ②「判据源缺失必须响亮失败」）。
THIS_FILE="$SELF_DIR/$(basename "${BASH_SOURCE[0]}")"
[ -f "$THIS_FILE" ] || THIS_FILE="${BASH_SOURCE[0]}"

ENV_FILE=""
DOMAINS=""
PORT=""
STRICT=0
SELFTEST=0
while [ $# -gt 0 ]; do
  case "$1" in
    --env) ENV_FILE="$2"; shift 2 ;;
    --domain) DOMAINS="$DOMAINS $2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --strict) STRICT=1; shift ;;
    --selftest) SELFTEST=1; shift ;;
    *) echo "未知参数: $1"; exit 2 ;;
  esac
done

FAIL=0
WARN=0
# 第三种结局：**本轮没有跑**。它与"跑过且干净"必须可区分（AGENTS 测试门禁②「判据源缺失必须
# 响亮失败，不得返回空集合让 gate 打 OK」）。§7/§8 早就按这个三态写（"没跑成 ≠ 跑坏了"），
# 而 §3/§4/§5 是同一份脚本里最后三处还按"两个条件挤在一个 if 里"的段落——见下面各自的重写。
SKIP=0
ok()   { echo "[ OK ] $1"; }
warn() { echo "[WARN] $1"; WARN=$((WARN+1)); }
fail() { echo "[FAIL] $1"; FAIL=$((FAIL+1)); }
skip() { echo "[SKIP] $1"; SKIP=$((SKIP+1)); }
# 命令存在性判据（批七十四补：此前 §2 证书 / §3 Redis / §4 数据库 / §5 端口全部调用 have，
# 但 have **从未定义** ⇒ `if have xxx` 恒为假 ⇒ 四节检查在任何机器上都一行没跑过，
# 脚本却照样汇总"FAIL=0 通过"。缺失判据必须显式定义，不得靠 command-not-found 的静默假。）
have() { command -v "$1" >/dev/null 2>&1; }

# ---------- §3/§4 的目标取数（b146 补） ----------
# 改造前这三节的开关是 REDIS_HOST / PG_HOST / MYSQL_HOST，而脚本**既不导出、也不从 --env 读**
# 这三个键（§1 只 grep "键名在不在"），README 用法行也没教 ⇒ 在任何真实部署上四节里三节
# "一行没跑"，汇总照样 FAIL=0。现在按显式环境变量 > --env 文件里的 URL > 没有就如实记 SKIP。
env_val() {
  local key="$1"
  [ -n "$ENV_FILE" ] && [ -f "$ENV_FILE" ] || return 0
  grep -E "^${key}=" "$ENV_FILE" | tail -1 | cut -d= -f2- | tr -d '"' | tr -d "'"
}

# URL → host / port（支持 `scheme://user:pass@host:port/db?opts`）
url_host() {
  local u="${1#*://}"; u="${u%%\?*}"; u="${u%%/*}"; u="${u##*@}"
  printf '%s' "${u%%:*}"
}
url_port() {
  local u="${1#*://}"; u="${u%%\?*}"; u="${u%%/*}"; u="${u##*@}"
  case "$u" in
    *:*) printf '%s' "${u##*:}" ;;
    *)   printf '%s' "$2" ;;
  esac
}
# URL → userinfo（`user:pass`，无 @ 时输出空串——调用方据此区分"URL 带凭据"与"没带"）
url_userinfo() {
  local u="${1#*://}"
  case "$u" in
    *@*) printf '%s' "${u%%@*}" ;;
    *)   printf '' ;;
  esac
}

# DATABASE_URL 的 scheme → 方言。**抽成函数而不是留在 §4 的 case 里**，是为了让这条
# "按事实派生检查项"的判据可被 --selftest 逐值喂进去（sqlite 与"没给 URL"必须同族、
# 而 `mongodb://` 必须落 unknown 而不是被顺带当成 SQLite——静默当成 SQLite 就等于
# 把"看不懂"记成"不适用"，是 AGENTS ⑯(c)「前置条件不成立的判据」的又一形状）。
db_kind() {
  local k
  case "$1" in
    postgres://*|postgresql://*|pgsql://*) k=pg ;;
    mysql://*|mariadb://*)                 k=mysql ;;
    sqlite://*|file:*|unix:*|memory:*)     k=sqlite ;;
    '')                                    k=sqlite ;;   # 后端零配置回退 = SQLite
    *)                                     k=unknown ;;
  esac
  printf '%s' "$k"
}

# 端口是否在被监听：判据是"文本 → 是/否"的纯函数，好让自检能喂合成样本（真机上
# ss/netstat 的输出格式随语言与版本变，拿真机输出一边看一边改就是"每轮必红"）。
# 两条锚点各自挡一种误报：`:PORT` 后必须是空白或行尾（否则 8080 会命中 80808）；
# netstat 必须先过 LISTEN（一条到本机的 ESTABLISHED 连接同样带 `:8080`）。
ss_has_port()      { printf '%s\n' "$1" | grep -Eq ":$2([[:space:]]|$)"; }
netstat_has_port() { printf '%s\n' "$1" | grep -i listen | grep -Eq "[:.]$2([[:space:]]|$)"; }

# 探测链：$2 指定用哪个工具（自检传 ss/netstat/lsof/none；port_listening 按 PATH 选）。
# "一个工具都没有"必须回 unknown 而不是 no——回 no 就是"空闲"，那正是改造前的假绿：
# `if have ss && ss -ltn | grep …; then warn; else ok "端口空闲"`，没有 ss 的机器
# （Windows Git Bash、精简镜像）恒走 else。
probe_listening() {  # $1=port $2=tool ⇒ yes|no|unknown
  local out
  case "$2" in
    ss)      out="$(ss -ltn 2>/dev/null || true)"; ss_has_port "$out" "$1" && echo yes || echo no ;;
    netstat) out="$(netstat -an 2>/dev/null || true)"; netstat_has_port "$out" "$1" && echo yes || echo no ;;
    lsof)    lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1 && echo yes || echo no ;;
    *)       echo unknown ;;
  esac
}
# 本机有哪些探测工具 / 该用哪一个（**顺序即优先级，与给出的顺序无关**）。
# 抽成纯函数是因为"一个都没有"这一支在真实机器上往往压根碰不到——不抽出来就没法
# 造出"没有 ss"的断面，也就没法证伪改造前那个"看不见就报空闲"的形状（AGENTS ⑥）。
available_probe_tools() {
  local out=""
  have ss && out="$out ss"
  have netstat && out="$out netstat"
  have lsof && out="$out lsof"
  printf '%s' "$out"
}
pick_probe_tool() {  # $1=空格分隔的可用工具 ⇒ ss|netstat|lsof|none
  local t
  for t in ss netstat lsof; do
    case " $1 " in *" $t "*) printf '%s' "$t"; return ;; esac
  done
  printf 'none'
}
port_listening() {
  probe_listening "$1" "$(pick_probe_tool "$(available_probe_tools)")"
}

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

# ---------- 自检（b146 新增）----------
# 立此自检的原因与 §7/§8 那两把一样："预检说查过了"这句话本身需要有人查。
# 本批重写 §2–§5 时新建了 6 个纯函数（url_* / db_kind / ss_has_port / netstat_has_port /
# pick_probe_tool / available_probe_tools），它们决定"哪一节该跑"——判据派生错了，
# 症状还是"FAIL=0 通过"。所以每个纯函数都有**必须命中**与**不得命中**两侧，
# 另加四条"节内形状闸"钉住改造前的三个静默形状不得回来（AGENTS ⑥「反脆弱必须配正控」）。
#
# 文本 needle 一律在**剔掉注释行的节正文**上匹配，不在整份文件上匹配：
#   · 整份文件匹配 ⇒ 自检自己写下的 needle 会被读成"这节里有"（正向恒真）或
#     "注释里提了一句就算违规"（反向恒红）——AGENTS ㉔/㊴② 在 Rust 侧立过的同一课；
#   · 注释不参与判定 ⇒ 本脚本 §3 那段"原写法 `CONFIG GET requirepass | …`"的说明文字
#     不会把形状闸变成假红（⑬「刀口只能落在代码上」）。
ST_PASS=0
ST_FAIL=0
st_eq() {  # $1=label $2=got $3=want
  if [ "$2" = "$3" ]; then ST_PASS=$((ST_PASS+1));
  else ST_FAIL=$((ST_FAIL+1)); echo "  ✗ $1：得到 [$2] 期望 [$3]"; fi
}
st_yes() {  # $1=label $2=0/1（判据是否成立）$3=期望（yes|no）
  local got=no
  [ "$2" -eq 0 ] && got=yes
  if [ "$got" = "$3" ]; then ST_PASS=$((ST_PASS+1));
  else ST_FAIL=$((ST_FAIL+1)); echo "  ✗ $1：判定 $got（期望 $3）"; fi
}
section_text() {  # $1=编号 ⇒ 该节正文（不含任何 `# ---- n.` 标记行，也不含自检区）
  if [ ! -f "$THIS_FILE" ]; then
    echo "  ✗ 自检读不到脚本自身（THIS_FILE=$THIS_FILE）⇒ 形状闸不作数" >&2
    return 1
  fi
  awk -v n="$1" '
    BEGIN{ st=0 }
    /^# -+ [0-9]+\./ {
      if (st==1) exit
      if ($0 ~ ("^# -+ " n "\\.")) st=1
      next
    }
    st==1 { print }
  ' "$THIS_FILE"
}
code_only() { grep -vE '^[[:space:]]*#' || true; }
shape_has() {     # $1=label $2=节编号 $3=needle（必须出现）
  local txt; txt="$(section_text "$2" | code_only)"
  printf '%s\n' "$txt" | grep -qF -- "$3"; st_yes "$1（§$2 应有此形状）" "$?" yes
}
shape_absent() {  # $1=label $2=节编号 $3=needle（改造前的形状，不得回来）
  local txt; txt="$(section_text "$2" | code_only)"
  printf '%s\n' "$txt" | grep -qF -- "$3"; st_yes "$1（§$2 旧形状不得复活）" "$?" no
}
section_lines() {  # $1=节编号 ⇒ 该节代码正文的行数（只计数，判定交给调用方——
  # 在 `$(…)` 里累加全局计数会算进子 shell、回来就丢，这是一条真实会踩的坑）
  section_text "$1" | code_only | grep -c '' || true
}

run_selftest() {
  echo "== preflight 自检：URL / 方言 / 端口探测 / 节内形状 =="
  # --- A. URL 拆解（§3/§4 的目标全部由它派生）---
  st_eq "A1 redis URL 的 host" "$(url_host 'redis://:ProbeRedis123456@redis:6379/0')" "redis"
  st_eq "A2 redis URL 的 port" "$(url_port 'redis://:ProbeRedis123456@redis:6379/0' 6379)" "6379"
  st_eq "A3 redis URL 的内嵌密码位（:pass 形态）" "$(url_userinfo 'redis://:ProbeRedis123456@redis:6379/0')" ":ProbeRedis123456"
  st_eq "A4 带 query 的 host 不得被污染" "$(url_host 'mysql://127.0.0.1:3307/db?charset=utf8mb4')" "127.0.0.1"
  st_eq "A5 带 query 的 port 不得被污染" "$(url_port 'mysql://127.0.0.1:3307/db?charset=utf8mb4' 3306)" "3307"
  # 上面那条**不足以**证明 query 剥离是承重的：`.../db?charset=…` 先被 `%%/*` 剪掉了，
  # 去掉 `%%\?*` 照样得 3307（盘上变异 H 首跑因此照常绿）。真正吃到这一支的形状是
  # **"host:port?query" 没有路径段**——少了剥离，port 会变成 `3307?charset=utf8mb4`，
  # 于是 redis-cli -p / psql -p 收到一个带垃圾的端口号，报错还是一句看不懂的连接失败。
  st_eq "A5b 无路径段的 query 必须剥掉（否则 port 里带 ?charset=…）" \
    "$(url_port 'mysql://127.0.0.1:3307?charset=utf8mb4' 3306)" "3307"
  st_eq "A5c 无 host 无路径的 query 同样不得进 port" "$(url_port 'redis://h:6380?db=2' 6379)" "6380"
  st_eq "A6 无端口时取默认值" "$(url_port 'redis://localhost' 6379)" "6379"
  st_eq "A7 user:pass 形态的 userinfo" "$(url_userinfo 'postgres://stepby:Pg123@pg.example.com:5433/stepby')" "stepby:Pg123"
  # 反证：没有 @ 时必须是**空串**。回整串会让调用方把"没带凭据"读成"带了一串怪凭据"，
  # 于是 PGPASSWORD 被塞进 host 部分——与 AGENTS ⑧「取不到不得读成有值」同一族。
  st_eq "A8 无凭据的 URL ⇒ userinfo 为空（不得回显整串）" "$(url_userinfo 'redis://localhost:6379')" ""

  # --- B. 方言派生（决定"哪一节该跑"）---
  st_eq "B1 postgres://" "$(db_kind 'postgres://a@b/c')" "pg"
  st_eq "B2 postgresql://" "$(db_kind 'postgresql://a@b/c')" "pg"
  st_eq "B3 mysql://" "$(db_kind 'mysql://a@b/c')" "mysql"
  st_eq "B4 sqlite://" "$(db_kind 'sqlite://./data/stepby.db')" "sqlite"
  st_eq "B5 空 URL 按后端零配置回退（SQLite）" "$(db_kind '')" "sqlite"
  # 反例：看不懂的 scheme 必须 unknown，不能顺带当成 SQLite——那等于把"我没认出来"
  # 记成"这项不适用"，被跳过的检查永远不会自己说话。
  st_eq "B6 未知 scheme 不得被顺带当成 SQLite" "$(db_kind 'mongodb://h/db')" "unknown"

  # --- C. 端口探测（文本 → 判定，两侧都有）---
  local ss_listen='LISTEN 0  128  0.0.0.0:8080  0.0.0.0:*'
  local ss_other='LISTEN 0  128  0.0.0.0:80808 0.0.0.0:*'
  local ns_listen='  TCP    0.0.0.0:8080           0.0.0.0:0              LISTENING'
  local ns_established='  TCP    127.0.0.1:8080       127.0.0.1:55444        ESTABLISHED'
  ss_has_port "$ss_listen" 8080;      st_yes "C1 监听行必须判在听" "$?" yes
  ss_has_port "$ss_other"  8080;      st_yes "C2 端口 8080 不得命中 80808（右边界锚点）" "$?" no
  netstat_has_port "$ns_listen" 8080; st_yes "C3 netstat LISTENING 必须判在听" "$?" yes
  # 反例：一条到 8080 的**已建立连接**同样含 `:8080`，不先过 LISTEN 就会把"客户端出站"
  # 报成"端口被占用"——部署者据此去杀一个并不存在的监听进程。
  netstat_has_port "$ns_established" 8080; st_yes "C4 非 LISTEN 行不得算占用" "$?" no
  st_eq "C5 优先级由固定顺序给（与可用性的列出顺序无关）" "$(pick_probe_tool ' netstat ss ')" "ss"
  st_eq "C5b 只有 netstat 时用 netstat" "$(pick_probe_tool ' netstat ')" "netstat"
  st_eq "C6 一个探测工具都没有 ⇒ none" "$(pick_probe_tool '')" "none"
  # 这一条就是改造前那条 else 的替身：none ⇒ unknown，而不是 no（=空闲）。
  st_eq "C7 无工具必须 unknown（不得读成空闲）" "$(probe_listening 8080 none)" "unknown"

  # --- D. --env 取值（§3/§4 的目标来源）---
  local tmp; tmp="$(mktemp 2>/dev/null || echo "${TMPDIR:-/tmp}/preflight_synth_$$.env")"
  printf 'KEY_PLAIN=a\nKEY_PLAIN=b\nKEY_QUOTED="with space"\n' > "$tmp"
  local old_env="$ENV_FILE"; ENV_FILE="$tmp"
  st_eq "D1 同名键后写覆盖先写（与 dotenv 同口径）" "$(env_val KEY_PLAIN)" "b"
  st_eq "D2 引号必须剥掉" "$(env_val KEY_QUOTED)" "with space"
  st_eq "D3 不存在的键 ⇒ 空串" "$(env_val KEY_ABSENT)" ""
  ENV_FILE=""
  st_eq "D4 没给 --env 文件 ⇒ 空串（不得报错也不得读到别人的文件）" "$(env_val KEY_PLAIN)" ""
  ENV_FILE="/nonexistent/preflight-synth.env"
  st_eq "D5 文件不存在 ⇒ 空串（§1 另有 FAIL，这里只判取值不炸）" "$(env_val KEY_PLAIN)" ""
  ENV_FILE="$old_env"
  rm -f "$tmp" 2>/dev/null || true

  # --- E. 节内形状闸（钉住改造前的三个静默形状不得回来）---
  local v3 v4 v5
  v3="$(section_lines 3)"
  v4="$(section_lines 4)"
  v5="$(section_lines 5)"
  shape_has  "E1 Redis 目标必须认 REDIS_URL" 3 'REDIS_URL'
  shape_has  "E2 requirepass 必须取**值行**而不是键名行" 3 'sed -n 2p'
  # E3 的 needle 原先只写 `CONFIG GET requirepass`——变异把认证摘掉之后这句话
  # **一字未动地还在**，于是"CONFIG GET 带不带认证"这条判据恒真（盘上变异 B 首跑照常绿
  # 抓出来的）。b279：口令纪律改为 REDISCLI_AUTH 环境变量（不进 argv，防 ps/proc 泄露），
  # 认证由节首 export 统一承载、对所有 redis-cli 调用生效，故 needle 改为
  # "节内必须建立 REDISCLI_AUTH 认证通道" + "CONFIG GET 仍在"，任一被摘即判红。
  # needle 必须精确到 `export REDISCLI_AUTH=`（建立认证通道的那一行）：若只写裸
  # `REDISCLI_AUTH`，节末的 `unset REDISCLI_AUTH` 也会命中 ⇒ 摘掉认证仍能绿（b279 变异实证）。
  shape_has  "E3 Redis 必须经 REDISCLI_AUTH 认证通道" 3 'export REDISCLI_AUTH='
  shape_has  "E3b CONFIG GET requirepass 仍在" 3 'CONFIG GET requirepass'
  shape_absent "E4 只看键名行的恒真判据" 3 "grep -q '^requirepass\$'"
  shape_has  "E5 数据库方言必须由 DATABASE_URL 派生" 4 'DATABASE_URL'
  shape_has  "E6 SQLite 部署必须留 SKIP 而不是静默" 4 'skip '
  shape_absent "E7 只认 PG_HOST 的静默形状" 4 'have psql && [ -n "${PG_HOST:-}" ]'
  shape_absent "E8 只认 MYSQL_HOST 的静默形状" 4 'have mysql && [ -n "${MYSQL_HOST:-}" ]'
  # E9 判的是"§5 必须**按探测结局分三支**"，不是"文件里出现过 unknown 这个词"——
  # 变异 F（把探测链换回 `if have ss …; else ok 空闲`）保留了 `unknown)` 那一支而
  # 只把 case 的**输入**写死成常量，于是旧 E9 照常绿（第三条判据自己的洞）。
  shape_has  "E9 端口必须按探测结局三分支判定" 5 'case "$(port_listening "$PORT")" in'
  shape_absent "E10 没有 ss 就报空闲的假绿形状" 5 'have ss && ss -ltn'
  shape_absent "E10b 未经确认就打印空闲" 5 'ok "端口 $PORT 空闲"'

  # 汇总行必须把 SKIP 打出来（"只打提示没有动作通道=没判"的镜像：只数不打同样不可归因）
  local sum; sum="$(awk '/^echo "== 汇总/{f=1} f{print}' "$THIS_FILE" | code_only)"
  st_yes "E11a 汇总段切片非空" "$([ "$(printf '%s\n' "$sum" | grep -c '' || true)" -ge 3 ] && echo 0 || echo 1)" yes
  printf '%s\n' "$sum" | grep -qF 'SKIP=$SKIP'; st_yes "E11b 汇总必须打印 SKIP 计数" "$?" yes

  # 正控：形状闸自己必须"能红"。上面 E1–E10 全部建立在切片上，切片为空时它们会
  # 一起"通过"而什么都没证明（⑥「一条都没采到」与「零违规」在报告里同形）。
  st_yes "E12 §3 切片够长（$v3 行，地板 8）" "$([ "${v3:-0}" -ge 8 ] && echo 0 || echo 1)" yes
  st_yes "E13 §4 切片够长（$v4 行，地板 12）" "$([ "${v4:-0}" -ge 12 ] && echo 0 || echo 1)" yes
  st_yes "E14 §5 切片够长（$v5 行，地板 5）" "$([ "${v5:-0}" -ge 5 ] && echo 0 || echo 1)" yes
  # 反向证明：三条搜索器各自的"能红"控制——合成旧形状必须被**同一个 needle**搜到，
  # 而新写出的合规行必须**不**被同一个 needle 搜到。没有这两支，E4/E7/E8/E10 只是
  # "我没搜到"（⑲/㉘：否定面必须先证明被审对象真在采集面里，同时证明尺不是通配）。
  local bad3='    if redis-cli -h h CONFIG GET requirepass 2>/dev/null | grep -q '"'"'^requirepass$'"'"'; then'
  local bad5='  if have ss && ss -ltn | grep -q ":${PORT} "; then'
  local clean3='    if printf "%s\n" "$cfg" | head -1 | grep -qx requirepass; then'
  printf '%s\n' "$bad3" | grep -qF "grep -q '^requirepass\$'"
  st_yes "E15 §3 的合成旧形状必须被同一个 needle 搜到" "$?" yes
  printf '%s\n' "$clean3" | grep -qF "grep -q '^requirepass\$'"
  st_yes "E16 合规的 requirepass 判据不得被搜到（否则 needle 是通配）" "$?" no
  printf '%s\n' "$bad5" | grep -qF 'have ss && ss -ltn'
  st_yes "E17 §5 的合成旧形状必须被同一个 needle 搜到" "$?" yes

  # --- F. JWT_SECRET deny-list 与后端 settings.rs::WEAK_PATTERNS 逐条一致（b313 AL-01）---
  # 判据源是后端权威清单（单一事实源）；脚本里那条 grep 模式必须包含每一项。
  # 此前脚本漏 please-set / strong-random-key ⇒ 预检报 OK、后端拒绝启动，部署在预检之后炸。
  local backend_settings="$SELF_DIR/../../stepby-axum/src/config/settings.rs"
  local script_self="$THIS_FILE"
  local jwt_grep_line
  # 精确取判据行本身（行首缩进 + if echo ... | grep -qiE），不取注释里提到的模式名
  jwt_grep_line="$(grep -E '^[[:space:]]*if echo "\$jwt".*grep -qiE' "$script_self" | head -1)"
  if [ -f "$backend_settings" ] && [ -n "$jwt_grep_line" ]; then
    local pattern
    # 只取 WEAK_PATTERNS 数组里引号包住的项（跳过 const 行与注释）
    while IFS= read -r pattern; do
      [ -n "$pattern" ] || continue
      printf '%s\n' "$jwt_grep_line" | grep -qF "$pattern"
      st_yes "F: 脚本 deny-list 含后端弱模式 '$pattern'" "$?" yes
    done < <(sed -n '/const WEAK_PATTERNS/,/\];/p' "$backend_settings" | grep -oE '"[a-z_-]+"' | tr -d '"')
  else
    ST_FAIL=$((ST_FAIL+1))
    echo "  ✗ F: 判据源缺失（settings.rs 或脚本 JWT 判据行读不到）⇒ 本次不作数"
  fi

  local total=$((ST_PASS + ST_FAIL))
  if [ "$total" -eq 0 ]; then
    echo "SYNTH_FAIL 一条判定都没执行 ⇒ 本次不作数"
    return 1
  fi
  if [ "$ST_FAIL" -gt 0 ]; then
    echo "SYNTH_FAIL 判定 $total 条 / 失败 $ST_FAIL 条"
    return 1
  fi
  echo "SYNTH_OK 判定 $total 条双向（失败 0）"
  return 0
}

if [ "$SELFTEST" -eq 1 ]; then
  run_selftest
  exit $?
fi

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
      # b313 AL-01：deny-list 必须与后端 settings.rs::is_weak_secret 的 WEAK_PATTERNS
      # 逐条一致（8 项）。此前漏了 please-set / strong-random-key ⇒ 预检报 OK 但后端拒绝启动。
      if echo "$jwt" | grep -qiE 'changeme|change_me|test_|stepby_local_test_|example|password|please-set|strong-random-key'; then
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
# 三态（b146）：改造前只有"取回证书 / warn 取不回"两支，于是**本机没装 openssl** 与
# "域名真没上线"在同一句 `无法取回证书` 里同形——前者是预检自己没跑，不是站点的问题。
for d in $DOMAINS; do
  echo "== 证书检查（$d:443）=="
  if ! have openssl; then
    if [ "$STRICT" -eq 1 ]; then
      fail "证书检查本项未执行：缺 openssl（--strict 下不得当作通过）"
    else
      warn "证书检查本项未执行：缺 openssl（不是站点问题，是这台机器测不了）"
    fi
    continue
  fi
  if timeout 10 bash -c "echo | openssl s_client -servername $d -connect $d:443 2>/dev/null | openssl x509 -noout -enddate" > /tmp/.cert_enddate 2>/dev/null; then
    enddate="$(cut -d= -f2 /tmp/.cert_enddate)"
    end_epoch="$(date -d "$enddate" +%s 2>/dev/null || date -j -f "%b %e %H:%M:%S %Y GMT" "$enddate" +%s 2>/dev/null || echo 0)"
    if [ "$end_epoch" = 0 ]; then
      warn "$d 证书日期无法解析（enddate=$enddate）：按未验证处理，不得当成「还有很久」"
    else
      days=$(( (end_epoch - $(date +%s)) / 86400 ))
      if [ "$days" -lt 7 ]; then fail "证书剩余 $days 天（<7 天）：$enddate";
      elif [ "$days" -lt 21 ]; then warn "证书剩余 $days 天（<21 天建议续签）：$enddate";
      else ok "证书剩余 $days 天"; fi
    fi
  else
    warn "$d 无法取回证书（域名未上线或网络不可达）"
  fi
done

# ---------- 3. Redis 可达 + 密码（MT-5 前置：多实例共享态依赖 Redis）----------
# 目标解析顺序：显式 REDIS_HOST/REDIS_PORT > REDIS_URL（进程环境 > --env 文件）。
# 改造前只读显式 REDIS_HOST，而脚本既不导出也不从 --env 读它（§1 只 grep 键名在不在），
# REDIS_URL 才是本仓真实用的键（deploy/.env 第一组、后端 settings.rs 的 env 优先级
# `DATABASE_URL > REDIS_URL > JWT_SECRET`）⇒ 这一节在任何真实部署上**一行没跑**，
# 汇总照样 FAIL=0。
REDIS_TARGET_HOST="${REDIS_HOST:-}"
REDIS_TARGET_PORT="${REDIS_PORT:-}"
REDIS_TARGET_PASS="${REDIS_PASSWORD:-}"
R_URL="${REDIS_URL:-$(env_val REDIS_URL)}"
if [ -n "$R_URL" ]; then
  [ -z "$REDIS_TARGET_HOST" ] && REDIS_TARGET_HOST="$(url_host "$R_URL")"
  [ -z "$REDIS_TARGET_PORT" ] && REDIS_TARGET_PORT="$(url_port "$R_URL" 6379)"
  # URL 内嵌凭据（`redis://:pass@host:port/db`）是 compose 的写法；只在 userinfo 是
  # `:xxx` 形态（无用户名）时取，避免把 `user:pass` 整串当成密码传给 -a。
  if [ -z "$REDIS_TARGET_PASS" ]; then
    r_ui="$(url_userinfo "$R_URL")"
    case "$r_ui" in :?*) REDIS_TARGET_PASS="${r_ui#:}" ;; esac
  fi
fi
[ -z "$REDIS_TARGET_PORT" ] && REDIS_TARGET_PORT=6379

if [ -z "$REDIS_TARGET_HOST" ]; then
  # 本仓默认档就是 local（`[cache].mode = auto` 且 REDIS_URL 为空 ⇒ Local）——
  # 单副本零依赖部署**不需要** Redis，所以这是"不适用"，不是漏跑。
  skip "Redis 检查未执行：未给 REDIS_HOST/REDIS_URL（零配置 local 档本就不依赖 Redis；多副本部署必须给）"
elif ! have redis-cli; then
  if [ "$STRICT" -eq 1 ]; then
    fail "Redis 本项未执行：缺 redis-cli（--strict 下不得当作通过）"
  else
    warn "Redis 本项未执行：缺 redis-cli（本机测不了，不是 Redis 坏了）"
  fi
else
  echo "== Redis 前置（$REDIS_TARGET_HOST:$REDIS_TARGET_PORT）=="
  # b279：口令纪律与 backup.sh 对齐——经 REDISCLI_AUTH 环境变量传递，不进 argv
  # （argv 可被同机任意进程用 ps / /proc/<pid>/cmdline 读到）。--no-auth-warning 仅
  # 抑制 "Using a password with '-a'" 告警，改用环境变量后该告警不再出现，保留无害。
  # 节末 unset 避免口令泄漏给后续子进程。
  if [ -n "$REDIS_TARGET_PASS" ]; then export REDISCLI_AUTH="$REDIS_TARGET_PASS"; fi
  if redis-cli --no-auth-warning -h "$REDIS_TARGET_HOST" -p "$REDIS_TARGET_PORT" PING 2>/dev/null | grep -q PONG; then
    ok "Redis 可达（$REDIS_TARGET_HOST:$REDIS_TARGET_PORT）"
    # requirepass 判据（b146 重写两处假绿）：
    #   ① 原写法 `CONFIG GET requirepass | grep -q '^requirepass$'` 只看**键名行**，
    #      而 Redis 未设密码时同样回两行（`requirepass` + 空值）⇒ 判据恒真，
    #      "未设 requirepass"这条 warn 在生产上永远不会出现。现在取值非空才算启用。
    #   ② 原写法这条 CONFIG GET **没带认证参数** ⇒ 设了密码的 Redis 回 `NOAUTH`，
    #      于是所有已加固的部署都被报成"未设 requirepass"（提示反过来把人往错方向支使）。
    cfg="$(redis-cli --no-auth-warning -h "$REDIS_TARGET_HOST" -p "$REDIS_TARGET_PORT" CONFIG GET requirepass 2>/dev/null | tr -d '\r')"
    if printf '%s\n' "$cfg" | head -1 | grep -qx requirepass; then
      if [ -n "$(printf '%s\n' "$cfg" | sed -n 2p)" ]; then
        ok "Redis 已启用 requirepass"
      else
        warn "Redis 未设 requirepass（生产必须，compose 已强制 --requirepass）"
      fi
    else
      warn "Redis requirepass 无法确认（NOAUTH / 被保护模式拦截 / CONFIG 不可用）：需人工核对，本项按未验证处理"
    fi
  else
    fail "Redis 不可达（$REDIS_TARGET_HOST:$REDIS_TARGET_PORT）——若这是 compose 内部服务名（如 redis），请在容器内跑本脚本或改指宿主端口"
  fi
  # b279：口令只在本节存活，节末即清，避免泄漏给后续数据库探测等子进程。
  unset REDISCLI_AUTH
fi

# ---------- 4. 数据库前置（MT-6）----------
# 方言**由 DATABASE_URL 的 scheme 派生**而不是各读各的 PG_HOST/MYSQL_HOST：
# 那两个键在本仓任何配置文件里都不存在（deploy/.env 只有 DATABASE_URL），
# 所以改造前 §4 两段与 §3 同一形状——一次都没跑过。
DB_URL="${DATABASE_URL:-$(env_val DATABASE_URL)}"
DB_KIND="$(db_kind "$DB_URL")"

if [ "$DB_KIND" = pg ]; then
  PG_TARGET_HOST="${PG_HOST:-$(url_host "$DB_URL")}"
  PG_TARGET_PORT="${PG_PORT:-$(url_port "$DB_URL" 5432)}"
  pg_ui="$(url_userinfo "$DB_URL")"
  PG_TARGET_USER="${PG_USER:-${pg_ui%%:*}}"
  PG_TARGET_PASS="${PG_PASSWORD:-${pg_ui#*:}}"
  pg_path="${DB_URL#*://}"; pg_path="${pg_path#*@}"; pg_path="${pg_path#*/}"; pg_path="${pg_path%%\?*}"
  PG_TARGET_DB="${PG_DB:-${pg_path%%/*}}"
  PG_TARGET_DB="${PG_TARGET_DB:-stepby}"
  echo "== PostgreSQL 前置（$PG_TARGET_HOST:$PG_TARGET_PORT/$PG_TARGET_DB）=="
  if ! have psql; then
    if [ "$STRICT" -eq 1 ]; then
      fail "PostgreSQL 本项未执行：缺 psql（--strict 下不得当作通过）"
    else
      warn "PostgreSQL 本项未执行：缺 psql"
    fi
  else
    pg_out="$(PGPASSWORD="$PG_TARGET_PASS" psql -h "$PG_TARGET_HOST" -p "$PG_TARGET_PORT" \
      -U "$PG_TARGET_USER" -d "$PG_TARGET_DB" -tAc 'SHOW statement_timeout;' 2>/dev/null || true)"
    if [ -n "$pg_out" ]; then
      ok "PostgreSQL 可达，statement_timeout = $(printf '%s' "$pg_out" | tr -d ' \r\n')"
    else
      warn "PostgreSQL 不可达或 statement_timeout 不可查（连接参数方式设置时服务端 SHOW 为默认值属正常；若为 compose 内部主机名请改在容器内跑）"
    fi
  fi
elif [ "$DB_KIND" = mysql ]; then
  MY_TARGET_HOST="${MYSQL_HOST:-$(url_host "$DB_URL")}"
  MY_TARGET_PORT="${MYSQL_PORT:-$(url_port "$DB_URL" 3306)}"
  my_ui="$(url_userinfo "$DB_URL")"
  MY_TARGET_USER="${MYSQL_USER:-${my_ui%%:*}}"
  MY_TARGET_PASS="${MYSQL_PASSWORD:-${my_ui#*:}}"
  MY_TARGET_USER="${MY_TARGET_USER:-root}"
  echo "== MySQL 前置（$MY_TARGET_HOST:$MY_TARGET_PORT）=="
  if ! have mysql; then
    if [ "$STRICT" -eq 1 ]; then
      fail "MySQL 本项未执行：缺 mysql 客户端（--strict 下不得当作通过）"
    else
      warn "MySQL 本项未执行：缺 mysql 客户端"
    fi
  else
    # b279：口令经 MYSQL_PWD 环境变量传递（与 backup-db.sh/rollback.sh 同口径），
    # 不用 -p<pass>，避免明文口令进 argv 被同机 ps/proc 读到。
    ver="$(MYSQL_PWD="$MY_TARGET_PASS" mysql -h "$MY_TARGET_HOST" -P "$MY_TARGET_PORT" -u "$MY_TARGET_USER" \
      -Nse 'SELECT VERSION();' 2>/dev/null || true)"
    if [ -n "$ver" ]; then
      major="${ver%%.*}"
      if [ "$major" -ge 8 ] 2>/dev/null; then ok "MySQL $ver（≥8.0，支持 WITH RECURSIVE / max_execution_time）"
      else fail "MySQL $ver 过旧（递归 CTE 与语句级超时需要 ≥8.0）"; fi
    else
      warn "MySQL 不可达或凭据无效（compose 内部主机名需在容器内跑）"
    fi
  fi
elif [ "$DB_KIND" = sqlite ]; then
  skip "数据库服务端前置不适用：DATABASE_URL 为 SQLite（单文件部署无 statement_timeout / 版本可查）"
else
  if [ "$STRICT" -eq 1 ]; then
    fail "数据库前置本项未执行：DATABASE_URL 未给或方言无法识别（首段=${DB_URL%%://*}）——--strict 下不得当作通过"
  else
    warn "数据库前置本项未执行：DATABASE_URL 未给或方言无法识别（首段=${DB_URL%%://*}）"
  fi
fi

# ---------- 5. 端口占用 ----------
# 探测链 ss → netstat → 未探测（三个纯函数在文件头部，可被 --selftest 逐支喂合成样本）。
# 改造前的形状是"有 ss 才查，否则直接报空闲"⇒ 没有 ss 的机器（Windows Git Bash、精简
# 镜像）恒打「空闲」：**探测不了**被写成**探到且没有**，正是本批要消除的那一族。
if [ -n "$PORT" ]; then
  echo "== 端口 $PORT =="
  case "$(port_listening "$PORT")" in
    yes)     warn "端口 $PORT 已被占用（若为升级滚动部署属正常，否则会导致绑定失败）" ;;
    no)      ok  "端口 $PORT 空闲（ss/netstat/lsof 任一确认）" ;;
    unknown) if [ "$STRICT" -eq 1 ]; then
               fail "端口 $PORT 本项未执行：ss/netstat/lsof 均不可用（--strict 下不得当作空闲）"
             else
               skip "端口 $PORT 未探测：ss/netstat/lsof 均不可用（不得读成空闲）"
             fi ;;
  esac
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

echo "== 汇总：FAIL=$FAIL WARN=$WARN SKIP=$SKIP =="
if [ "$SKIP" -gt 0 ]; then
  echo "  说明：SKIP 是「本轮没有跑」的项（不适用或未给目标），**不等于通过**。"
  echo "  「要求查但工具/URL 缺失」一律计入 FAIL（--strict 下非零退出），不留 SKIP 通道。"
fi
if [ "$FAIL" -gt 0 ]; then
  [ "$STRICT" -eq 1 ] && exit 1 || exit 0
fi
[ "$WARN" -gt 0 ] && exit 0 || exit 0
