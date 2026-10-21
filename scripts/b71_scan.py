#!/usr/bin/env python3
"""b71 自查工具：按 cfg(test) 边界切分 Rust 文件，只报告生产代码里的真实缺陷模式。

为什么要脚本：审计代理给出的 file:line 存在虚构（不存在的文件/符号），必须以机械扫描为准。
用法：python scripts/b71_scan.py stepby-axum   （输出 b71_scan_out.txt，UTF-8）
"""

import re
import sys
from pathlib import Path

# GBK 控制台下打印中文必须先换 UTF-8（N-11；`py_console_discipline.py` 常驻判这一条）。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()

PATTERNS = [
    ("unwrap_expect", re.compile(r"\.unwrap\(\)|\.expect\(|\bpanic!|\bunreachable!|\btodo!|unimplemented!"),
     "panic 面"),
    ("regex_new", re.compile(r"Regex::new\s*\("), "热路径重复编译正则"),
    ("std_fs", re.compile(r"std::fs::|std::thread::sleep"), "async 内阻塞 fs"),
    ("silent_ok", re.compile(r"\.ok\(\)\?\?|\.await\.ok\(\)\?|let _ = .*\.await"), "静默吞错"),
    ("tokio_spawn", re.compile(r"tokio::spawn"), "并发出站（需信号量核对）"),
]

LOOP_RX = re.compile(r"^\s*(for|while)\s+.*\{")
DB_RX = re.compile(r"find_by_id\(|\.one\((\s*)(self|conn|txn|db|&self)|find_by_name_like\(|find_active_by_user_name\(")

ALLOW = ("src/service/", "src/handler/", "src/common/", "src/repository/", "src/middleware/",
         "src/scheduler/", "src/audit/", "src/ai/", "src/storage/", "src/utils/", "src/shared_store/")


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


def main() -> int:
    rows: list[tuple[str, str, int, str]] = []
    for path in sorted(ROOT.rglob("*.rs")):
        rel = path.relative_to(ROOT).as_posix()
        if not rel.startswith(ALLOW) or "integration_tests" in rel:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        lines = text.splitlines()
        spans = prod_spans(text) if "#[cfg(" in text else [(0, max(len(lines) - 1, 0))]
        for idx, raw in enumerate(lines):
            if not in_prod(spans, idx):
                continue
            c = code_of(raw)
            if not c:
                continue
            for name, rx, _ in PATTERNS:
                if rx.search(c):
                    rows.append((name, rel, idx + 1, c[:110]))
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
    out = []
    for name, _ in [("unwrap_expect", 0), ("regex_new", 0), ("std_fs", 0), ("silent_ok", 0),
                    ("tokio_spawn", 0), ("n_plus_one", 0)]:
        out.append(f"## {name}: {sum(1 for r in rows if r[0] == name)}")
    out.append("")
    out += [f"{name}\t{rel}:{ln}\t{sn}" for name, rel, ln, sn in rows]
    Path("b71_scan_out.txt").write_text("\n".join(out), encoding="utf-8")
    print("rows", len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
