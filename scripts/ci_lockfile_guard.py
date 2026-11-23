#!/usr/bin/env python3
"""CI 依赖锁守卫（b289）。

## 立的案

CI 的 cargo 命令全部裸跑（`cargo fetch` / `cargo clippy` / `cargo test --workspace` /
`cargo build`），而前端已统一 `pnpm install --frozen-lockfile`。后果：PR 同时改
Cargo.toml 与源码但漏提交 Cargo.lock 时，CI 会**静默重解析依赖**并用新版本跑测试跑绿，
而仓库里的 Cargo.lock 仍是旧版 —— CI 测的版本与实际交付版本分叉（Cargo.lock 是发布链
的一部分，见 docs/RELEASE-PACKAGING.md:70）。

## 判据

1. L1 本体：扫全部 workflow 的 `run: cargo <SUBCMD> ...` 行，对消费项目 Cargo.lock 的
   子命令（fetch/clippy/test/build/run）断言同一行含 `--locked` 或 `--frozen`。
   - 排除：`cargo install`（工具安装，已各自带 --locked）、`cargo fmt`（不解析依赖）、
     `cargo audit`/`cargo deny`（只读 lock 不改）、`cargo fuzz`（nightly 语境）、
     注释/回显文案（如 "Run 'cargo build' ..."）。
2. L2 合成双向：缺 --locked 的坏 run 必须被抓；带 --locked 的好 run、以及被排除的
   命令（install/fmt/audit/注释）不得误报。
3. L3 采集面自证：真树至少命中 6 条受管 cargo 命令（低于此说明正则/文件读取坏了，
   不能把"没扫到"读成"没问题"）。

用法：
    python scripts/ci_lockfile_guard.py             # 本体（真树 workflows）
    python scripts/ci_lockfile_guard.py --selftest  # 合成双向自检
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))

# 受管子命令：这些会消费/可能改写项目 Cargo.lock。
MANAGED_SUBCMDS = ("fetch", "clippy", "test", "build", "run")
# run: 行（含 | 块内的裸命令另由 CARGO_LINE_RE 覆盖）
RUN_CARGO_RE = re.compile(r"^\s*run:\s*(cargo\s+[a-z+][a-zA-Z0-9+_-]*)\b", re.M)
BARE_CARGO_RE = re.compile(r"^\s+(cargo\s+[a-z+][a-zA-Z0-9+_-]*)\b", re.M)
LOCK_RE = re.compile(r"--(?:locked|frozen)\b")


def _managed(cmd: str) -> bool:
    """cmd 形如 'cargo clippy' / 'cargo +nightly fuzz'。"""
    parts = cmd.split()
    if len(parts) < 2 or parts[0] != "cargo":
        return False
    sub = parts[1]
    # '+nightly' 之类的 toolchain 前缀 → 非项目 lock 语境，排除。
    if sub.startswith("+"):
        return False
    return sub in MANAGED_SUBCMDS


def scan_workflow(text: str) -> tuple[list[str], int]:
    """返回 (问题列表, 受管命令命中数)。"""
    problems: list[str] = []
    managed_hits = 0
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        # 注释 / 回显文案（如 echo "Run 'cargo build' ..."）不算命令。
        if stripped.startswith("#") or "echo " in stripped:
            continue
        m = RUN_CARGO_RE.match(line) or BARE_CARGO_RE.match(line)
        if not m:
            continue
        cmd = m.group(1)
        if not _managed(cmd):
            continue
        managed_hits += 1
        if not LOCK_RE.search(line):
            problems.append(f"第 {lineno} 行 cargo 命令未锁版本：{stripped}（应加 --locked）")
    return problems, managed_hits


def selftest() -> int:
    # 夹具对齐真树形态：run: 独占一行（无 "- " 前缀），与 ci.yml 的 step 写法一致。
    good = """jobs:
  good:
    steps:
      - name: fetch
        run: cargo fetch --locked
      - name: clippy
        run: cargo clippy --locked --workspace --all-targets -- -D warnings
      - name: test
        run: cargo test --locked --workspace
      - name: build
        run: cargo build --locked
      - name: migrate
        run: cargo run --locked -p migration
"""
    bad = good.replace("cargo fetch --locked", "cargo fetch").replace(
        "cargo build --locked", "cargo build"
    )
    excluded = """
      - name: install
        run: cargo install cargo-audit --locked
      - name: fmt
        run: cargo fmt --all -- --check
      - name: audit
        run: cargo audit
      - name: deny
        run: cargo deny check
      - name: fuzz
        run: cargo +nightly fuzz build
      - name: echo
        run: echo "Run 'cargo build' to regenerate"
      # run: cargo build   (注释里的不算)
"""
    errs: list[str] = []
    gp, gh = scan_workflow(good)
    if gp or gh != 5:
        errs.append(f"好夹具被误报或命中数不对：problems={gp} hits={gh}")
    bp, bh = scan_workflow(bad)
    if len(bp) != 2 or bh != 5:
        errs.append(f"坏夹具（2 处缺锁）没被精确抓到：problems={bp} hits={bh}")
    ep, eh = scan_workflow(excluded)
    if ep or eh != 0:
        errs.append(f"排除项被误报：problems={ep} hits={eh}")
    # 真树采集面自证：至少 6 条受管命令才说明扫描面没坏。
    total = 0
    all_problems: list[str] = []
    for wf in WORKFLOWS:
        if not wf.exists():
            errs.append(f"workflow 文件不存在：{wf}")
            continue
        probs, hits = scan_workflow(wf.read_text(encoding="utf-8"))
        all_problems.extend(f"{wf.name}: {p}" for p in probs)
        total += hits
    if total < 6:
        errs.append(f"真树只命中 {total} 条受管 cargo 命令（<6）——采集面坏了，不得判绿")
    if all_problems:
        errs.extend(all_problems)
    if errs:
        for e in errs:
            print(f"  ✗ {e}")
        print("CI_LOCKFILE_GUARD SELFTEST FAIL")
        return 1
    print(f"CI_LOCKFILE_GUARD SELFTEST_OK（合成双向 + 真树采集面 {total} 条）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="CI cargo 依赖锁守卫")
    ap.add_argument("--selftest", action="store_true", help="只跑合成双向自检")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not WORKFLOWS:
        print("FATAL: 找不到任何 workflow（判据没跑，不得冒充干净）")
        return 2
    problems: list[str] = []
    total = 0
    for wf in WORKFLOWS:
        probs, hits = scan_workflow(wf.read_text(encoding="utf-8"))
        problems.extend(f"{wf.name}: {p}" for p in probs)
        total += hits
    if total < 6:
        print(f"FATAL: 真树只命中 {total} 条受管 cargo 命令（<6）——采集面坏了")
        return 2
    if problems:
        print("=" * 74)
        for p in problems:
            print("  ✗ " + p)
        print("CI_LOCKFILE_GUARD 不通过")
        return 1
    print("=" * 74)
    print(f"CI_LOCKFILE_GUARD PASS（{total} 条受管 cargo 命令均已锁版本）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
