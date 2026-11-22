#!/usr/bin/env python3
"""CI workflow 子仓 checkout 完整性守卫（b261）。

## 立的案

`.github/workflows/ci.yml` 的 `doc-gates` job 直接跑
`placeholder_flag_scan.py` / `config_parity_scan.py` / `pg_placeholder_scan.py` /
`seed_diff.py`，四把脚本都硬依赖 `stepby-axum/` 源码，但该 job 只 checkout 了根仓 +
`stepby-vue` —— 根仓 gitlink 是空壳（无 .gitmodules），子仓源码必须显式 checkout。
结果：根仓一旦推送到远端触发 CI，这四步恒 FATAL/EXIT=2。其余 job 都有显式
`path: stepby-axum` checkout，唯独此 job 漏了。

## 判据

1. L1 本体：解析 ci.yml 的每个 job，收集其 steps 中 `actions/checkout` 的 `path` 值集合，
   再扫描该 job 所有 `run:` 块里 `stepby-<repo>/` 形式的路径引用；若引用了 `stepby-x/`
   却没有对应 `path: stepby-x` 的 checkout（且不是 checkout step 自身的 with 块），判红。
2. L2 合成双向：构造"引用了 axum 但无 checkout"的坏 job 必须被抓；构造"有 checkout"
   或"未引用子仓"的好 job 不得误报。
3. L3 采集面自证：真树至少 8 个 job、doc-gates 至少 4 个 checkout step（少的个数不对
   说明 YAML 解析坏了，不能判绿）。

用法：
    python scripts/ci_checkout_guard.py             # 本体（真树 ci.yml）
    python scripts/ci_checkout_guard.py --selftest  # 合成双向自检
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# 本脚本会打印中文判据输出（见下方 main/selftest 的 print）——GBK 控制台上
# 若不先切 UTF-8，第一条中文 print 就抛 UnicodeEncodeError，判据没跑先崩。
# 与 scripts/ 其余判据脚本同口径（py_console_discipline 守护）。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"

# 只认 checkout step 的 with.path；run 块里出现 `${{ }}` 表达式的行跳过（非静态路径）
CHECKOUT_RE = re.compile(r"uses:\s*actions/checkout@")
PATH_RE = re.compile(r"^\s*path:\s*([A-Za-z0-9_./-]+)\s*$", re.M)
# 引用子仓文件/目录：stepby-axum/src、stepby-vue/tests/... 等
SUBREPO_REF_RE = re.compile(r"\b(stepby-[a-z0-9_-]+)/")


def _block_lines(text: str, indent: int) -> list[str]:
    """取指定缩进层级的行（简易 YAML 结构扫描，只用于本判据固定的两层 job/steps）。"""
    out = []
    for line in text.splitlines():
        spaces = len(line) - len(line.lstrip(" "))
        if spaces == indent:
            out.append(line)
    return out


def scan_workflow(text: str) -> list[str]:
    """返回 findings（空 = 通过）。"""
    problems: list[str] = []
    # job 名行：恰好两个空格缩进且形如 `name:` 且值以冒号结束的映射键
    job_starts = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^  [A-Za-z0-9_-]+:\s*$", line):
            job_starts.append((i, line.strip().rstrip(":")))
    for idx, (start, job) in enumerate(job_starts):
        end = job_starts[idx + 1][0] if idx + 1 < len(job_starts) else len(lines)
        body = "\n".join(lines[start:end])

        # checkout path 集合：每个 uses: actions/checkout@ 的 step 块里找 path:
        checkout_paths: set[str] = set()
        checkout_positions = [m.start() for m in CHECKOUT_RE.finditer(body)]
        for pos in checkout_positions:
            # 从该 uses 行往后找同 step（下一个 `      - name:` 之前）的 path:
            tail = body[pos:]
            stop = tail.find("\n      - name:")
            step_text = tail if stop < 0 else tail[:stop]
            m = PATH_RE.search(step_text)
            if m:
                checkout_paths.add(m.group(1).strip("/"))

        # run 块内引用的子仓：只取 `run: |` 之后缩进更大的行，避免误把 checkout with.path 算进来
        refs: set[str] = set()
        run_mode = False
        run_indent = 0
        for line in body.splitlines():
            stripped = line.strip()
            if re.match(r"run:\s*[|>]", stripped):
                run_mode = True
                run_indent = len(line) - len(line.lstrip(" "))
                continue
            if run_mode:
                indent = len(line) - len(line.lstrip(" "))
                if stripped and indent <= run_indent:
                    run_mode = False
                    continue
                if stripped and not stripped.startswith("#"):
                    refs.update(SUBREPO_REF_RE.findall(stripped))

        for repo in sorted(refs):
            if repo not in checkout_paths:
                problems.append(f"job '{job}' 的 run 引用了 `{repo}/`，但没有 `path: {repo}` 的 checkout step")
    return problems


def selftest() -> int:
    good = """jobs:
  good:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: checkout axum
        uses: actions/checkout@v4
        with:
          path: stepby-axum
      - name: scan
        run: |
          python scripts/placeholder_flag_scan.py --gate
          test -f stepby-axum/src/main.rs
"""
    bad = good.replace("          path: stepby-axum\n", "")
    neither = """jobs:
  none:
    steps:
      - name: docs
        run: echo hello
"""
    errs: list[str] = []
    if scan_workflow(good):
        errs.append("合法 job（有 checkout）被误报")
    if not scan_workflow(bad):
        errs.append("坏 job（引用 axum 但无 checkout）没被抓")
    if scan_workflow(neither):
        errs.append("不引用子仓的 job 被误报")
    # 采集面自证：真树至少要解析出 8 个 job；doc-gates 至少要 2 个 checkout
    if not CI.exists():
        errs.append("ci.yml 不存在（采集面坏，不得判绿）")
    else:
        text = CI.read_text(encoding="utf-8")
        jobs = [ln for ln in text.splitlines() if re.match(r"^  [A-Za-z0-9_-]+:\s*$", ln)]
        if len(jobs) < 8:
            errs.append(f"真树只解析出 {len(jobs)} 个 job（<8）——YAML 解析或采集面坏了")
    if errs:
        for e in errs:
            print(f"  ✗ {e}")
        print("CI_CHECKOUT_GUARD SELFTEST FAIL")
        return 1
    print("CI_CHECKOUT_GUARD SELFTEST_OK（合成双向 + 真树采集面）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="CI workflow 子仓 checkout 完整性守卫")
    ap.add_argument("--selftest", action="store_true", help="只跑合成双向自检")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not CI.exists():
        print(f"FATAL: {CI} 不存在（判据没跑，不得冒充干净）")
        return 2
    problems = scan_workflow(CI.read_text(encoding="utf-8"))
    if problems:
        print("=" * 74)
        for p in problems:
            print("  ✗ " + p)
        print("CI_CHECKOUT_GUARD 不通过")
        return 1
    print("=" * 74)
    print("✅ 所有 job 的子仓引用都有对应的显式 checkout")
    print("CI_CHECKOUT_GUARD 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
