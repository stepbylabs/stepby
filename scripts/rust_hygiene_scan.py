#!/usr/bin/env python3
"""Rust 生产码风险面自查工具（b71 落地，常驻）：按 cfg(test) 边界切分 Rust 文件，只报告生产代码里的缺陷模式。

为什么要有脚本：审计代理/历史文档给出的 file:line 存在虚构（不存在的文件、不存在的符号、
已被后续批次改掉的老结论）。**任何"缺陷清单"必须先由本工具机械取证，再逐条人工定性**，
否则会照着假结论改坏真代码（b71 实证：一次审计交付含一个伪造的"跨租户删除"严重缺陷）。

用法：
    python scripts/rust_hygiene_scan.py stepby-axum [输出文件]
    # 缺省输出 scan_out.txt；计数与明细均为 UTF-8 + TAB 分列，便于跨批次比差值

六类模式与定性口径（b71 台账 §二 已逐个走过一遍，后续批以此为基线比对增量）：
    unwrap_expect  panic 面：`unreachable!("unknown backend")` 类**穷尽匹配不变量**可保留；
                   每请求重复构造 / 用户可控输入上的 unwrap 必须修
    regex_new      热路径重复编译正则 → LazyLock 表
    std_fs         阻塞 fs/sleep 的**分布**（informational，不再直接当缺陷数用）
    silent_ok      静默吞错（`.ok()??` / `let _ = …await`）→ 区分"噪声"与"Err 当 None"
    silent_iflet   `if let Ok(..) = …await` 形态的异步吞错（b71 补：比 `let _ =` 更隐蔽，
                   代码"看起来有分支处理"，实际把 DB 故障折叠成"没查到"——守卫 fail-open、
                   唯一性校验静默通过、JWKS 发布空文档都长这样）
    tokio_spawn    并发出站（须核对 Semaphore / 超时 / 重试上限 / 失败审计四件）
    n_plus_one     循环体内 DB 点查 → 批查（`is_in` / find_by_ids / 预载 map）

b72 新增三类（**可判真伪的**形状类，目标值 0）：
    fs_outside_blocking  阻塞 fs/sleep 落在 `spawn_blocking` / `block_in_place` **之外**
                         （b71 版把 29 处 spawn_blocking 内的合法阻塞 IO 全报成假阳性——
                         阻塞 IO 本身不是缺陷，"在 async worker 上阻塞"才是）
    regex_outside_lazy   `Regex::new(` 不在 `LazyLock`/`static` 初始化内 = 真的每请求编译
    spawn_unguarded      `tokio::spawn` 闭包体内既无 `timeout(` 又无 `catch_unwind`/
                         `AssertUnwindSafe` = 违反 AGENTS 异步任务统一范式（超时+失败留痕+防击溃 worker）
"""

import re
import sys
from pathlib import Path

# GBK 控制台下打印中文必须先换 UTF-8（N-11；合规写法二选一：`reconfigure` / `TextIOWrapper`，
# 由 `scripts/py_console_discipline.py` 常驻判）。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()

PATTERNS = [
    ("unwrap_expect", re.compile(r"\.unwrap\(\)|\.expect\(|\bpanic!|\bunreachable!|\btodo!|unimplemented!"),
     "panic 面"),
    ("regex_new", re.compile(r"Regex::new\s*\("), "正则构造点（分布，见 regex_outside_lazy）"),
    ("std_fs", re.compile(r"std::fs::|std::thread::sleep"), "阻塞调用（分布，见 fs_outside_blocking）"),
    ("silent_ok", re.compile(r"\.ok\(\)\?\?|\.await\.ok\(\)\?|let _ = .*\.await"), "静默吞错"),
    ("tokio_spawn", re.compile(r"tokio::spawn"), "并发出站（见 spawn_unguarded）"),
]

LOOP_RX = re.compile(r"^\s*(for|while)\s+.*\{")
IFCAP_RX = re.compile(r"^\s*(\} else )?if\s+let\s+Ok\(")
DB_RX = re.compile(r"find_by_id\(|\.one\((\s*)(self|conn|txn|db|&self)|find_by_name_like\(|find_active_by_user_name\(")
BLOCKING_RX = re.compile(r"spawn_blocking|block_in_place")
LAZY_RX = re.compile(r"LazyLock|lazy_static|static\s+[A-Z_]")
STD_FS_RX = re.compile(r"std::fs::|std::thread::sleep")
REGEX_RX = re.compile(r"Regex::new\s*\(")
SPAWN_RX = re.compile(r"tokio::spawn\s*\(")
GUARD_RX = re.compile(r"timeout\s*\(|catch_unwind|AssertUnwindSafe|spawn_tracked|run_tracked")

# 「已定性豁免表」：扫描器只看形状，无法判断"阻塞是否在 spawn_blocking 契约内""投递是否自带超时"。
# 这些判定必须**带证据地显式登记**，否则下一批会把老结论当新缺陷重复处理（b71 假结论教训）。
# 每条 value 里的行号/符号是**取证依据**，改动相关代码后需复核该条是否仍成立。
QUALIFIED: dict[tuple[str, str], str] = {
    # ---- fs_outside_blocking（阻塞调用在"同步函数 + 调用方 spawn_blocking"契约内）----
    ("src/service/sys_alert_service.rs", "std::thread::sleep"):
        "collect_system_metric 是同步函数，文档契约『须在 spawn_blocking 中调用』，"
        "调用方 src/scheduler/mod.rs 已包裹；200ms 双采样是 sysinfo CPU 使用率的必要间隔",
    ("src/utils/xdb_reader.rs", "std::fs::read(path).ok()?"):
        "from_file 为同步加载入口；ip_location_service.rs:310 起明确在 spawn_blocking 内整读 xdb",
    ("src/service/ip_location_service.rs", "std::fs::metadata(path)"):
        "file_info 的 3 个生产调用点（:284/:287/:344）全部在 spawn_blocking 内",
    ("src/service/sys_backup_service.rs", "std::fs::create_dir_all(&dir)"):
        "ensure_backup_dir 同步 + ensure_backup_dir_async 以 spawn_blocking(ensure_backup_dir) 包裹",
    ("src/common/upload.rs", "std::fs::create_dir_all(fallback)"):
        "启动/配置期目录解析（生产调用点仅 initialize 与 resolve_upload_dir），失败已 warn（b72 留痕）",
    ("src/handler/health_probes.rs", "fn writable_probe"):
        "同步 fs 探针函数，生产唯一调用点在 probe_storage 的 "
        "spawn_blocking(move || writable_probe(&base)) 内；写-删往返是判出『卷挂成只读』"
        "的唯一手段（metadata 只读探查看不出来）。前提由 "
        "blocking_only_fs_helper_is_called_from_blocking_pool 形状锁钉死（b72）",
    ("src/utils/dns_txt.rs", 'std::fs::read_to_string("/etc/resolv.conf")'):
        "b72 起由 resolver_cache() 的进程级 LazyLock 一次求值；环境变量与 resolv.conf 不需热更",
    # ---- spawn_unguarded（长驻/自带超时与审计的投递任务）----
    ("src/service/sys_web_hook_service.rs", "let Ok(_permit) = gate.acquire_owned().await else {"):
        "出站投递：超时由每条回调自身 timeout_secs（clamp MAX_TIMEOUT_SECS）负责，"
        "panic 时 SemaphorePermit 随栈展开归还，结局落 web_hook_log + deliver() 内记录组件指标"
        "（豁免注释见同文件 dispatch_event/emit 内层 spawn 上方）",
    ("src/common/background.rs", "tokio::spawn(async move {"):
        "本文件即守卫实现本身（spawn_tracked 的内层派生），不能再要求它自我豁免",
    ("src/scheduler/mod.rs", "let result = AssertUnwindSafe(execute_with_logging("):
        "调度器 job 包装：panic 已隔离；超时由 execute_with_logging 按作业配置内部负责，"
        "外层再套固定超时会截断合法长任务（Rust 形状锁 EXEMPT 同条目）",
    ("src/scheduler/mod.rs", "AssertUnwindSafe(store.lock_renew(&lock_handle, LOCK_TTL_SECS))"):
        "分布式锁续期循环：逐次迭代捕获 panic（否则续期任务整体死亡会让锁提前失效）；"
        "长驻循环不得套外层超时，单次续期超时由 SharedStore 负责（Rust 形状锁 EXEMPT 同条目）",
}


ALLOW = ("src/service/", "src/handler/", "src/common/", "src/repository/", "src/middleware/",
         "src/scheduler/", "src/audit/", "src/ai/", "src/storage/", "src/utils/", "src/shared_store/")


def brace_spans(lines: list[str], start_idx: int) -> tuple[int, int]:
    """从 start_idx 起做花括号配对，返回 (首行, 末行) 闭区间（行号 0 基）。"""
    depth, j = 0, start_idx
    while j < len(lines):
        for ch in lines[j]:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
        if depth <= 0 and j >= start_idx:
            return (start_idx, j)
        j += 1
    return (start_idx, len(lines) - 1)


def masked_spans(text: str, marker_re: re.Pattern) -> list[tuple[int, int]]:
    """marker 出现处起、到其所在闭包/块结束的行区间（用于 spawn_blocking / LazyLock 豁免）。"""
    lines = text.splitlines()
    spans = []
    for idx, raw in enumerate(lines):
        c = code_of(raw)
        if c and marker_re.search(c):
            spans.append(brace_spans(lines, idx))
    return spans


def covering(spans: list[tuple[int, int]], n: int) -> bool:
    return any(a <= n <= b for a, b in spans)



def prod_spans(text: str) -> list[tuple[int, int]]:
    """生产代码行区间：排除 #[cfg(...test...)] 属性所辖的整个花括号块。"""
    lines = text.splitlines()
    excl: list[tuple[int, int]] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("#[cfg(") and "test" in s:
            depth, started, j = 0, False, i
            while j < len(lines):
                for ch in lines[j]:
                    if ch == "{":
                        depth += 1
                        started = True
                    elif ch == "}":
                        depth -= 1
                if started and depth <= 0:
                    break
                j += 1
            excl.append((i, min(j, len(lines) - 1)))
            i = j + 1
            continue
        i += 1
    spans, cur = [], 0
    for a, b in sorted(excl):
        if a > cur:
            spans.append((cur, a - 1))
        cur = max(cur, b + 1)
    if cur < len(lines) - 1:
        spans.append((cur, len(lines) - 1))
    return spans


def in_prod(spans: list[tuple[int, int]], n: int) -> bool:
    return any(a <= n <= b for a, b in spans)


def code_of(line: str) -> str:
    body = line.split("//")[0].strip()
    return "" if body.startswith("///") or body.startswith("#[doc") else body


def qualified_reason(rel: str, ln: int, snippet: str, lines: list[str]) -> str | None:
    """命中「已定性豁免表」则返回理由。

    匹配窗口取报告行 ±10 行：`tokio::spawn` 的豁免理由常写在**下一行**的注释/守卫里，
    而 fs 类的锚点就是该行本身。窗口而非全文匹配，避免"同文件别处出现过该串"被误豁免。
    """
    window = "\n".join(lines[max(0, ln - 11):ln + 10])
    for (f, needle), reason in QUALIFIED.items():
        if f == rel and (needle in snippet or needle in window):
            return reason
    return None


def main() -> int:
    rows: list[tuple[str, str, int, str]] = []
    all_lines: dict[str, list[str]] = {}
    for path in sorted(ROOT.rglob("*.rs")):
        rel = path.relative_to(ROOT).as_posix()
        if not rel.startswith(ALLOW) or "integration_tests" in rel:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        lines = text.splitlines()
        all_lines[rel] = lines
        spans = prod_spans(text) if "#[cfg(" in text else [(0, max(len(lines) - 1, 0))]
        blocking = masked_spans(text, BLOCKING_RX)
        lazyish = masked_spans(text, LAZY_RX)
        for idx, raw in enumerate(lines):
            if not in_prod(spans, idx):
                continue
            c = code_of(raw)
            if not c:
                continue
            for name, rx, _ in PATTERNS:
                if rx.search(c):
                    rows.append((name, rel, idx + 1, c[:110]))
            if STD_FS_RX.search(c) and not covering(blocking, idx):
                rows.append(("fs_outside_blocking", rel, idx + 1, c[:110]))
            if REGEX_RX.search(c) and not covering(lazyish, idx):
                rows.append(("regex_outside_lazy", rel, idx + 1, c[:110]))
        # spawn_unguarded：tokio::spawn 闭包体既无 timeout 又无 catch_unwind
        for idx, raw in enumerate(lines):
            if not in_prod(spans, idx) or not SPAWN_RX.search(code_of(raw)):
                continue
            a, b = brace_spans(lines, idx)
            body = " ".join(code_of(x) for x in lines[a:b + 1])
            # 与 Rust 形状锁 background_spawn_tasks_are_guarded_or_explicitly_exempted **同口径**：
            # 必须"panic 隔离"与"超时"**同时**具备（走 spawn_tracked/run_tracked 视为已具备超时）。
            # 只要其一：脚本与门禁就会各报一半，跨批次差值失去意义。
            panic_ok = "catch_unwind" in body or "AssertUnwindSafe" in body
            time_ok = "timeout(" in body or "timeout (" in body
            # 走 background helper 即视为"两项齐备"：超时与 panic 隔离都发生在 helper 内部，
            # 调用点文本里看不到 catch_unwind，但它确实是同一件事（否则脚本会误报调用点）
            via_helper = "run_tracked(" in body or "spawn_tracked(" in body
            if not (via_helper or (panic_ok and time_ok)):
                rows.append(("spawn_unguarded", rel, idx + 1,
                             f"panic隔离={panic_ok} 超时={time_ok} helper={via_helper} :: {code_of(raw)[:70]}"))
        # silent_iflet：`if let Ok(..) = …await`（条件体跨行，向后窗口找 `.await`）
        for idx, raw in enumerate(lines):
            if not in_prod(spans, idx) or not IFCAP_RX.match(raw):
                continue
            window = " ".join(code_of(x) for x in lines[idx:min(idx + 9, len(lines))])
            tail = window[: window.find(") {") + 3] if ") {" in window else window
            if ".await" in tail:
                rows.append(("silent_iflet", rel, idx + 1, code_of(raw)[:110]))
        # N+1：循环体内点查
        for idx, raw in enumerate(lines):
            if not in_prod(spans, idx) or not LOOP_RX.match(raw):
                continue
            depth, j, hits = 0, idx, []
            while j < len(lines):
                for ch in lines[j]:
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                body = code_of(lines[j])
                if j > idx and depth > 0 and body and DB_RX.search(body):
                    hits.append((j + 1, body[:100]))
                if depth <= 0:
                    break
                j += 1
            rows.extend(("n_plus_one", rel, ln, sn) for ln, sn in hits[:3])
    classes = ["unwrap_expect", "regex_new", "regex_outside_lazy", "std_fs", "fs_outside_blocking",
               "silent_ok", "silent_iflet", "tokio_spawn", "spawn_unguarded", "n_plus_one"]
    open_rows, qualified_rows = [], []
    for name, rel, ln, sn in sorted(rows):
        reason = qualified_reason(rel, ln, sn, all_lines.get(rel, []))
        (qualified_rows if reason else open_rows).append((name, rel, ln, sn, reason or ""))

    out = [f"## {name}: {sum(1 for r in open_rows if r[0] == name)}" for name in classes]
    out.append("")
    out += [f"{name}\t{rel}:{ln}\t{sn}" for name, rel, ln, sn, _ in open_rows]
    out.append("")
    out.append(f"## 已定性豁免 {len(qualified_rows)} 条（理由即取证依据，改动相关代码后须复核该条是否仍成立）")
    out += [f"[Q] {name}\t{rel}:{ln}\t{reason[:150]}" for name, rel, ln, _sn, reason in qualified_rows]
    dst = Path(sys.argv[2] if len(sys.argv) > 2 else "scan_out.txt")
    dst.write_text("\n".join(out), encoding="utf-8")
    print(f"open {len(open_rows)} / qualified {len(qualified_rows)} -> {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
