#!/usr/bin/env bash
# =============================================================================
# scripts/bench/wrk-smoke.sh — 发布后吞吐冒烟（wrk）
# =============================================================================
#
# 定位（与 README.md「压测基线」一节一致）：
#   **粗吞吐冒烟**，不是基准测试。发布完打 10 秒，确认"服务在负载下还活着、没有 5xx、
#   没有连接错误"。要分阶段负载和阈值断言请用同目录的 k6-smoke.js（那个才带 checks）。
#
# 用法：
#   ./scripts/bench/wrk-smoke.sh
#   BASE_URL=http://10.0.0.5:8080 THREADS=8 CONNECTIONS=200 DURATION=30s ./scripts/bench/wrk-smoke.sh
#   TOKEN=<bearer> ./scripts/bench/wrk-smoke.sh          # 追加打鉴权只读接口 /getInfo
#
# 打哪些接口（全部只读）：
#   /health        —— 公开、无限流；**唯一参与判红**的目标（non-2xx 或 socket error 即失败）
#   /captchaImage  —— 公开；**只测吞吐、不参与判红**：该路由挂了限流中间件（见
#                     stepby-axum/src/middleware/rate_limit.rs 第 45 行注释），50 并发下
#                     返回 429 是限流器的**正确行为**，而 wrk 的汇总只有
#                     "Non-2xx or 3xx responses: N" 一个数，分不清 429 与 500 ⇒ 拿它判红
#                     会把"防护生效"报成"服务坏了"。要按状态码分类请用 k6-smoke.js。
#   /getInfo       —— 仅在给 TOKEN 时打（鉴权只读，返回当前用户与权限）。
#
# 退出码：0 = 参与判红的目标全部干净；1 = 判红目标出现 non-2xx / socket error / 前置不满足。
# =============================================================================
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8080}"
THREADS="${THREADS:-4}"
CONNECTIONS="${CONNECTIONS:-50}"
DURATION="${DURATION:-10s}"
LATENCY="$([ -n "${NO_LATENCY:-}" ] && echo "" || echo "--latency")"
TOKEN="${TOKEN:-}"

command -v wrk >/dev/null 2>&1 || {
    echo "[FATAL] 找不到 wrk。安装：apt install wrk / brew install wrk，或 docker run --rm wikimedia/wrk" >&2
    exit 1
}
for spec in "THREADS=$THREADS" "CONNECTIONS=$CONNECTIONS"; do
    name="${spec%%=*}"
    value="${spec#*=}"
    if ! [[ "$value" =~ ^[0-9]+$ ]] || (( value < 1 )); then
        echo "[FATAL] $name 需为 >=1 整数：$value" >&2
        exit 1
    fi
done
if ! [[ "$DURATION" =~ ^[0-9]+(ms|s|m)$ ]]; then
    echo "[FATAL] DURATION 需形如 1500ms / 10s / 2m：$DURATION" >&2
    exit 1
fi

# 先确认服务在（否则 wrk 只会报一堆 connect errors，看不出真正原因）
if ! curl -fsS --max-time 5 "$BASE_URL/health" >/dev/null 2>&1; then
    echo "[FATAL] $BASE_URL/health 不可达 —— 先确认服务已起、端口对（BASE_URL 可覆盖）" >&2
    exit 1
fi

WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

# 带 Authorization 的脚本只在给了 TOKEN 时生成；令牌走 0600 临时文件，不落日志、不进 argv
# （wrk 的 lua 文件路径会出现在 ps 里，但内容不出现）。
if [[ -n "$TOKEN" ]]; then
    LUA="$WORKDIR/auth.lua"
    umask 077
    cat >"$LUA" <<EOF
wrk.method = "GET"
wrk.headers["Authorization"] = "$TOKEN"
wrk.headers["Accept"] = "application/json"
EOF
fi

FAILED=()

# run_target <路径> <判红?（hard|soft）> [lua]
run_target() {
    local path="$1" mode="$2" lua="${3:-}"
    local out
    out="$WORKDIR/out_$(echo "$path" | tr -dc 'a-zA-Z0-9').txt"
    echo "----------------------------------------------------------------"
    echo "▶ $BASE_URL$path  （threads=$THREADS connections=$CONNECTIONS duration=$DURATION，判红=$mode）"
    local -a cmd=(wrk "-t$THREADS" "-c$CONNECTIONS" "-d$DURATION")
    [[ -n "$LATENCY" ]] && cmd+=("$LATENCY")
    [[ -n "$lua" ]] && cmd+=("-s" "$lua")
    cmd+=("$BASE_URL$path")
    if ! "${cmd[@]}" >"$out" 2>&1; then
        echo "  wrk 本体执行失败："
        sed 's/^/    /' "$out"
        FAILED+=("$path（wrk 退出码非 0）")
        return 0
    fi
    sed 's/^/    /' "$out"
    local non2xx sock
    non2xx=$(grep -Eo 'Non-2xx or 3xx responses: [0-9]+' "$out" | grep -Eo '[0-9]+$' || true)
    sock=$(grep -Eo 'Socket errors: .*' "$out" || true)
    if [[ -n "$non2xx" && "$non2xx" != "0" ]]; then
        if [[ "$mode" == "hard" ]]; then
            echo "  ✗ non-2xx = $non2xx ⇒ 判红"
            FAILED+=("$path（non-2xx $non2xx）")
        else
            echo "  ! non-2xx = $non2xx（限流/防护类响应也可能计入，此目标不判红）"
        fi
    fi
    if [[ -n "$sock" && "$sock" != "Socket errors: connect 0, read 0, write 0, timeout 0" ]]; then
        echo "  ✗ 连接层错误：$sock"
        FAILED+=("$path（$sock）")
    fi
    return 0
}

run_target "/health" hard
run_target "/captchaImage" soft
[[ -n "$TOKEN" ]] && run_target "/getInfo" hard "${LUA:-}"

echo "================================================================"
if (( ${#FAILED[@]} > 0 )); then
    echo "WRK SMOKE FAIL：${FAILED[*]}"
    exit 1
fi
echo "WRK SMOKE PASS（$BASE_URL，threads=$THREADS connections=$CONNECTIONS duration=$DURATION）"
