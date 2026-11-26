#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""就绪/存活探针接线判据（b278 AI-2）。

问题：helm deployment.yaml 的 readinessProbe 与 livenessProbe 都指向 `/health`，
而 `/health` 是 liveness/诊断语义（DB DOWN 也返回 200 便于观察细节）——K8s 的
httpGet 探针只看 HTTP code，无法消费 body 里的 `status: DEGRADED`，于是 DB 断连时
坏实例不会被摘流，请求持续打到无法服务请求的实例。

修法：后端提供 `/ready`（DB/共享态任一 DOWN ⇒ 503，实时探测不读 5s 缓存），
helm 的 readinessProbe 指向 `/ready`；livenessProbe/startupProbe 保持 `/health`
（恒 200，避免 DB 抖动触发全副本重启雪崩）。

本判据钉住四件事（缺一即红，fail-closed）：
  ① 后端路由注册 `.route("/ready", get(...))` 且 handler 存在 `pub async fn ready`；
  ② helm deployment.yaml 的 readinessProbe.path = `/ready`；
  ③ livenessProbe.path 与 startupProbe.path 仍为 `/health`（防止有人"顺手"把它们也改成
     `/ready`，那会让 DB 抖动触发全副本重启雪崩）；
  ④ rollback.sh 的 HEALTH_URL **默认值设置行**必须命中 `/ready`、不得是 `/prod-api/health`
     （b281：/health 恒 200，回滚链路用它判恢复 ⇒ DB DOWN 也误报"回滚完成"退出 0）。
     定位精确到"赋值动作那一行"（b280 G1 教训：不用固定字符窗滑进别的函数/注释）。
  ⑤ rollback.sh 里**恢复语义**的 pg_restore（带 --clean，即先 DROP 再建）必须同时带
     `--single-transaction` 与 `--set=ON_ERROR_STOP=1`（b326 B1）：默认逐对象独立事务 +
     遇错继续 + --clean 先 DROP ⇒ 失败留下"部分新表/部分被 DROP 没建回/部分旧表"的混合态；
     此时 backend 已停、tag 已改，且 --db-restore 路径明确不自动退回 ⇒ 生产停机 + DB 混合态。
     只读的 `pg_restore --list`（backup.sh:159）不算恢复语义，不纳入判据。

用法：python scripts/probe_path_audit.py [--selftest]
"""
import io
import os
import re
import sys

# GBK 控制台上中文 print 会抛 UnicodeEncodeError（与全仓判据脚本同一守卫）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPLOYMENT_REL = "deploy/helm/stepby/templates/deployment.yaml"
PUBLIC_ROUTER_REL = "stepby-axum/src/router/public.rs"
HEALTH_RS_REL = "stepby-axum/src/handler/health.rs"
ROLLBACK_SH_REL = "scripts/rollback.sh"


def _read(rel):
    path = os.path.join(ROOT, rel.replace("/", os.sep))
    if not os.path.isfile(path):
        return None
    return io.open(path, encoding="utf-8").read()


def probe_block(text: str, probe_name: str):
    """取 `<probe_name>:` 之后、下一个同级探针或字段之前的文本块。"""
    m = re.search(r"^\s*%s\s*:" % re.escape(probe_name), text, re.M)
    if not m:
        return None
    # 块起于探针键行，止于下一个同级或更浅缩进的键行（缩进 ≤ 探针键缩进）
    indent = len(text[m.start():]) - len(text[m.start():].lstrip(' \t'))
    tail = text[m.end():]
    lines = tail.splitlines()
    out = []
    for line in lines:
        if not line.strip():
            out.append(line)
            continue
        cur_indent = len(line) - len(line.lstrip(' \t'))
        if cur_indent <= indent:
            break
        out.append(line)
    return "\n".join(out)


def probe_path(text: str, probe_name: str):
    block = probe_block(text, probe_name)
    if block is None:
        return None
    m = re.search(r"^\s*path\s*:\s*/?([A-Za-z0-9_-]+)\s*$", block, re.M)
    return "/" + m.group(1) if m else None


def rust_fn_body(text: str, name: str):
    """从 `fn <name>` 起花括号配平取函数体；找不到/不配平返回 None。

    b280：旧判据用 `re.search(r"pub async fn ready[\\s\\S]{0,600}")` 固定向后窗，
    窗尾会滑进紧邻的下一个函数（`ready_status_code`）的定义名——把 ready 里
    `ready_status_code(&status.db, &status.redis)` 改成 `StatusCode::OK`（恒 200）
    后判据仍绿（端到端复现：违规数 0），是 b279 D2 needle 精度同族的假绿。
    """
    m = re.search(r"\b(?:pub\s+)?(?:async\s+)?fn\s+%s\b" % re.escape(name), text)
    if not m:
        return None
    open_brace = text.find("{", m.end())
    if open_brace == -1:
        return None
    depth = 0
    for i in range(open_brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace : i + 1]
    return None


def audit(deployment: str, public_router: str, health_rs: str):
    """返回违规列表；空列表 = 通过。任一输入为 None ⇒ fail-closed。"""
    out = []
    if not deployment or not public_router or not health_rs:
        return ["<判据源缺失：deployment.yaml / public.rs / health.rs 至少一个读不到 ⇒ 本次不作数>"]

    readiness = probe_path(deployment, "readinessProbe")
    liveness = probe_path(deployment, "livenessProbe")
    startup = probe_path(deployment, "startupProbe")

    if readiness != "/ready":
        out.append(
            "readinessProbe.path=%r，应为 /ready（/health 恒 200，DB 故障时 K8s 不会摘流）"
            % readiness
        )
    if liveness != "/health":
        out.append(
            "livenessProbe.path=%r，应保持 /health（改成 /ready 会让 DB 抖动触发全副本重启雪崩）"
            % liveness
        )
    if startup != "/health":
        out.append(
            "startupProbe.path=%r，应保持 /health（启动期不应因 DB 短暂未就绪反复重启）"
            % startup
        )

    # ① 后端接线：路由 + handler 定义（只判存在，形状由 Rust 单测钉死）
    if not re.search(r'\.route\(\s*"/ready"\s*,\s*get\(\s*handler::ready\s*\)', public_router):
        out.append('public.rs 未注册 .route("/ready", get(handler::ready))')
    if not re.search(r"pub\s+async\s+fn\s+ready\s*\(", health_rs):
        out.append("health.rs 缺少 pub async fn ready")

    # ② ready 必须实时探测、503 语义——由纯函数 ready_status_code 的单测钉死；
    #    这里静态确认 handler 用的是它而非 AjaxResult::success（后者恒 200）
    ready_body = rust_fn_body(health_rs, "ready")
    # b280：函数体定位不到也必须判红（fail-closed）——旧口径 `if ready_fn and ...`
    # 在定位失败时直接跳过，是又一处"没跑成当成干净"。
    if ready_body is None:
        out.append("health.rs 的 ready 函数体定位失败（花括号不配平或改名后未同步）")
    elif "ready_status_code" not in ready_body:
        out.append("ready handler 未用 ready_status_code 判 HTTP code（可能恒 200）")
    return out


def health_url_default_lines(text: str):
    """定位 rollback.sh 里 HEALTH_URL **默认值设置动作那一行**（逐行匹配，不用固定字符窗）。

    只认「行首（允许缩进）是 `HEALTH_URL=` 且带 http(s) 字面量」的赋值：
      - 顶格默认：`HEALTH_URL="${HEALTH_URL:-http://.../prod-api/ready}"`
      - env 文件重算：`    HEALTH_URL="http://.../prod-api/ready"`
    显式覆盖 `HEALTH_URL="$2"`（--health-url）没有 URL 字面量，刻意不算默认值；
    注释行以 # 开头也不会命中。返回 [(行号, 行文本), ...]，空列表 = 定位失败（判据要 fail-closed）。
    """
    if not text:
        return []
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if not re.match(r"^\s*HEALTH_URL\s*=", line):
            continue
        if not re.search(r"https?://", line):
            continue
        out.append((lineno, line.strip()))
    return out


def audit_rollback_health_url(rollback_sh: str):
    """回滚链路就绪端点判据：默认值必须命中 /ready，且不得是 /prod-api/health。"""
    if not rollback_sh:
        return ["<判据源缺失：scripts/rollback.sh 读不到 ⇒ 回滚就绪端点判据没跑成>"]
    lines = health_url_default_lines(rollback_sh)
    if not lines:
        return ["rollback.sh 找不到 HEALTH_URL 默认值设置行（带 URL 字面量的赋值动作）⇒ 判据没跑成"]
    out = []
    for lineno, line in lines:
        if re.search(r"/prod-api/health\b", line):
            out.append(
                "rollback.sh:%d HEALTH_URL 默认值仍是 /prod-api/health（DB DOWN 恒 200 ⇒ 回滚失败被误报成功）"
                % lineno
            )
        if not re.search(r"/(?:prod-api/)?ready\b", line):
            out.append("rollback.sh:%d HEALTH_URL 默认值未命中 /ready（当前行: %s）" % (lineno, line))
    return out


def pg_restore_restore_lines(text: str):
    """定位 rollback.sh 里**恢复语义**的 pg_restore 行（剥注释；只读 --list 不算）。

    命中条件：同一行含 `pg_restore` 与 `--clean`（先 DROP 再建，失败会留混合态）。
    行首注释不算；`pg_restore --list`（只读清单）不算——backup.sh:159 那条是只读枚举，
    把它算进来会误报无关的只读调用（把合规判违禁比漏报更伤门禁可信度）。
    返回 [(行号, 行文本), ...]；空列表 = 定位失败，判据 fail-closed。
    """
    if not text:
        return []
    out = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line.startswith("#"):
            continue
        if "pg_restore" not in line or "--clean" not in line:
            continue
        if re.search(r"pg_restore\s+--list\b", line):
            continue
        out.append((lineno, line))
    return out


def audit_rollback_pg_restore_atomicity(rollback_sh: str):
    """恢复语义的 pg_restore 必须带 --single-transaction + --set=ON_ERROR_STOP=1。"""
    if not rollback_sh:
        return ["<判据源缺失：scripts/rollback.sh 读不到 ⇒ pg_restore 原子性判据没跑成>"]
    lines = pg_restore_restore_lines(rollback_sh)
    if not lines:
        return ["rollback.sh 找不到恢复语义的 pg_restore 行（带 --clean）⇒ 判据没跑成"]
    out = []
    for lineno, line in lines:
        if not re.search(r"--single-transaction\b", line):
            out.append(
                "rollback.sh:%d 恢复语义 pg_restore 缺 --single-transaction"
                "（默认逐对象独立事务 + --clean 先 DROP ⇒ 失败留半恢复混合态）: %s"
                % (lineno, line[:160])
            )
        if not re.search(r"--set\s*=?\s*ON_ERROR_STOP\s*=?\s*1\b", line):
            out.append(
                "rollback.sh:%d 恢复语义 pg_restore 缺 --set=ON_ERROR_STOP=1"
                "（默认遇错继续，DROP 之后不建回也不报错）: %s"
                % (lineno, line[:160])
            )
    return out


def selftest():
    """合成正反用例：正常、三种探针错位、路由漏接、handler 恒 200 都必须被抓。"""
    good_dep = """          startupProbe:
            httpGet:
              path: /health
          livenessProbe:
            httpGet:
              path: /health
          readinessProbe:
            httpGet:
              path: /ready
"""
    good_router = 'Router::new().route("/health", get(handler::health)).route("/ready", get(handler::ready))'
    good_health = """pub async fn ready(State(state): State<Arc<AppState>>) -> impl IntoResponse {
    let status = probe_core_status(&state).await;
    let code = ready_status_code(&status.db, &status.redis);
    (code, Json(status))
}"""
    bad = 0

    def check(label, expected_bad, deployment=good_dep, router=good_router, health=good_health):
        nonlocal bad
        violations = audit(deployment, router, health)
        if expected_bad and not violations:
            print("✘ SELFTEST：%s 应报却没报" % label)
            bad += 1
        elif not expected_bad and violations:
            print("✘ SELFTEST：%s 不应报却报了：%s" % (label, violations))
            bad += 1
        else:
            print("  ✓ %s" % label)

    check("正控：三探针接线正确", False)
    check("反控：readiness 指回 /health", True, good_dep.replace("path: /ready", "path: /health"))
    check("反控：liveness 误改 /ready", True, good_dep.replace("path: /health", "path: /ready"))
    check("反控：缺 startupProbe", True, """          livenessProbe:
            httpGet:
              path: /health
          readinessProbe:
            httpGet:
              path: /ready
""")
    check("反控：路由漏注册", True, router=good_router.replace('.route("/ready", get(handler::ready))', ""))
    check("反控：handler 恒 200", True, health=good_health.replace("ready_status_code(&status.db, &status.redis)", "StatusCode::OK"))
    # b280：真树形状——ready 后紧跟 `fn ready_status_code`，旧 600 字符向后窗会滑进
    # 下一个函数的定义名把恒 200 洗绿（端到端复现违规数 0）；函数体配平判据必须抓到。
    trailing_fn_health = good_health.replace(
        "ready_status_code(&status.db, &status.redis)", "StatusCode::OK"
    ) + """
/// 按 DB/共享态判 503/200 的纯函数（定义名含 ready_status_code，旧固定窗会误命中）
fn ready_status_code(db: &str, shared_store: &str) -> StatusCode {
    if db == "UP" && shared_store == "UP" { StatusCode::OK } else { StatusCode::SERVICE_UNAVAILABLE }
}
"""
    check("反控：恒200且下一函数同名（b280 固定窗假绿）", True, health=trailing_fn_health)
    check("反控：函数体花括号不配平（fail-closed）", True, health=good_health.replace("    (code, Json(status))\n}", ""))
    check("反控：判据源缺失", True, deployment=None)

    # b281：回滚链路 HEALTH_URL 默认值判据（含"换回 /health 必须转红"的反例）。
    good_rb = (
        '# 默认: \nHEALTH_URL="${HEALTH_URL:-http://127.0.0.1:${WEB_PORT:-8088}/prod-api/ready}"\n'
        '# env 文件重算\n    HEALTH_URL="http://127.0.0.1:${WEB_PORT:-8088}/prod-api/ready"\n'
        '        --health-url) HEALTH_URL="$2"; shift 2 ;;  # 显式覆盖不是默认值\n'
    )

    def check_rb(label, expected_bad, text):
        nonlocal bad
        violations = audit_rollback_health_url(text)
        if expected_bad and not violations:
            print("✘ SELFTEST：%s 应报却没报" % label)
            bad += 1
        elif not expected_bad and violations:
            print("✘ SELFTEST：%s 不应报却报了：%s" % (label, violations))
            bad += 1
        else:
            print("  ✓ %s" % label)

    check_rb("正控：rollback 默认端点=/prod-api/ready", False, good_rb)
    check_rb("反控：默认值换回 /prod-api/health 必须转红", True, good_rb.replace("/prod-api/ready", "/prod-api/health"))
    check_rb("反控：默认值换回 /health（直连形态）必须转红", True, good_rb.replace("/prod-api/ready", "/health"))
    # b280 G1 教训的形状：判据只能看"赋值动作那一行"，不能被注释里提到的旧端点带红/带绿。
    rb_with_stale_comment = good_rb.replace(
        "# 默认: ", "# 旧实现曾用 /prod-api/health（仅注释，不应被判红）: "
    )
    check_rb("正控：注释里出现旧端点不误判", False, rb_with_stale_comment)
    check_rb("反控：只改 env 重算那行回 health 也要转红", True,
             good_rb.replace('    HEALTH_URL="http://127.0.0.1:${WEB_PORT:-8088}/prod-api/ready"',
                             '    HEALTH_URL="http://127.0.0.1:${WEB_PORT:-8088}/prod-api/health"'))
    check_rb("反控：找不到默认值设置行（fail-closed）", True, "# 没有 HEALTH_URL 赋值\n")
    check_rb("反控：判据源缺失", True, None)

    # b326 B1：恢复语义 pg_restore 原子性判据（同一把 probe 门禁内追加，不新增 GATES 条目）
    good_rb_restore = (
        "# 注释里的旧口径 pg_restore --clean --if-exists 不应被判\n"
        '    log "pg_restore --clean --if-exists --no-owner --single-transaction --set=ON_ERROR_STOP=1 --dbname=x f.dump"\n'
        '    PGPASSWORD="$p" run pg_restore --clean --if-exists --no-owner --single-transaction --set=ON_ERROR_STOP=1 --dbname="$db" "$f"\n'
        '    pg_restore --list "$f"  # 只读清单，不算恢复\n'
    )

    def check_rb_restore(label, expected_bad, text):
        nonlocal bad
        violations = audit_rollback_pg_restore_atomicity(text)
        if expected_bad and not violations:
            print("✘ SELFTEST：%s 应报却没报" % label)
            bad += 1
        elif not expected_bad and violations:
            print("✘ SELFTEST：%s 不应报却报了：%s" % (label, violations))
            bad += 1
        else:
            print("  ✓ %s" % label)

    # 正探针：好样本必须真被采集到（0 违规也可能是"一行都没扫到"的假绿）
    if not pg_restore_restore_lines(good_rb_restore):
        print("✘ SELFTEST：pg_restore 恢复行正探针为 0（采集面失效，不是通过）")
        bad += 1
    check_rb_restore("正控：恢复行带齐原子+fail-closed、注释/--list 不误判", False, good_rb_restore)
    check_rb_restore(
        "反控：实际恢复行缺 --single-transaction",
        True,
        good_rb_restore.replace(" --single-transaction", ""),
    )
    check_rb_restore(
        "反控：实际恢复行缺 --set=ON_ERROR_STOP=1",
        True,
        good_rb_restore.replace(" --set=ON_ERROR_STOP=1", ""),
    )
    check_rb_restore(
        "反控：只改提示行丢开关也要转红（同一渲染分支）",
        True,
        good_rb_restore.replace(
            'log "pg_restore --clean --if-exists --no-owner --single-transaction --set=ON_ERROR_STOP=1',
            'log "pg_restore --clean --if-exists --no-owner',
        ),
    )
    check_rb_restore("反控：找不到恢复行（fail-closed）", True, "# 只有注释\n")
    check_rb_restore("反控：判据源缺失", True, None)
    return bad


def main():
    if "--selftest" in sys.argv:
        return selftest()
    violations = audit(_read(DEPLOYMENT_REL), _read(PUBLIC_ROUTER_REL), _read(HEALTH_RS_REL))
    # b281：同一把 probe 门禁内追加回滚链路默认值判据（不新增 GATES 条目）
    # b326 B1：同一把门禁内追加恢复语义 pg_restore 原子性判据（仍不新增 GATES 条目）
    rollback_sh = _read(ROLLBACK_SH_REL)
    violations += audit_rollback_health_url(rollback_sh)
    violations += audit_rollback_pg_restore_atomicity(rollback_sh)
    if violations:
        print("❌ 探针接线判据不通过：")
        for v in violations:
            print("  · " + v)
        return 1
    print("✅ 探针接线判据通过：readiness=/ready、liveness/startup=/health、后端 /ready 已接线、rollback 默认端点=/ready、恢复 pg_restore 原子+fail-closed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
