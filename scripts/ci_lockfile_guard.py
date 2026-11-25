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
LOCK_RE = re.compile(r"--(?:locked|frozen)\b")
#: `run:` 的两种写法：行内命令（`run: cargo …` / `- run: …`）与块标量（`run: |`）。
RUN_INLINE_RE = re.compile(r"^(\s*)(?:-\s+)?run:\s*(.*)$")
#: 块标量指示符（`run: |` / `run: >-` …）：后续缩进行才是命令。
BLOCK_SCALAR = {"|", ">", "|-", ">-", "|+", ">+"}
#: 一条 shell 行里的命令分隔符。只用于**按命令判定** `--locked`：整行只出现一次
#: `--locked` 时，`cargo fetch --locked && cargo build` 的第二条实际是裸跑的，
#: 按整行判定会漏（b336 立案）。
SEGMENT_SPLIT_RE = re.compile(r"&&|\|\||;")


def _command_segments(raw: str) -> list[str]:
    """把 shell 行切成单条命令。

    刻意不处理引号内的 `&&`：真实 workflow 没有这种形态，而一个简单切分会把
    "注释掉的命令" 与 "回显文案" 都留在判定面里（它们另有前缀过滤）。
    """
    return [seg.strip() for seg in SEGMENT_SPLIT_RE.split(raw) if seg.strip()]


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
    """返回 (问题列表, 受管命令命中数)。

    b336 采集面修两处：
    1. **行内前置命令逃逸**：旧实现只认 `run: cargo …` 与缩进裸 `cargo …` 两种形态，
       `run: cd stepby-axum && cargo clippy` 整行逃过判据（生产 workflow 暂无此形态，
       但这是"判据没覆盖"而不是"没缺陷"）。
    2. **整行 `--locked` 冒充逐条**：`cargo fetch --locked && cargo build` 里第二条裸跑，
       旧实现按整行 `LOCK_RE.search` 判定 ⇒ 漏报。改为按 `&&`/`||`/`;` 切段逐条判。

    采集面语义：`run:` 行内的 shell 片段与 `run: |` 块的缩进行都是命令；注释行与
    `echo …` 回显不是命令（它们只是文案）。
    """
    problems: list[str] = []
    managed_hits = 0
    in_run = False
    run_indent = 0
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        candidates: list[str] = []
        m = RUN_INLINE_RE.match(line)
        if m:
            indent = len(m.group(1))
            value = m.group(2).strip()
            if value in BLOCK_SCALAR:
                in_run = True
                run_indent = indent
                continue
            candidates = [value]
        elif in_run:
            indent = len(line) - len(line.lstrip(" "))
            if stripped and indent <= run_indent:
                in_run = False
            else:
                candidates = [stripped]
        if not candidates:
            continue
        for raw in candidates:
            # 注释 / 回显文案（如 echo "Run 'cargo build' ..."）不算命令。
            if not raw or raw.startswith("#") or raw.startswith("echo "):
                continue
            for seg in _command_segments(raw):
                if seg.startswith("#"):
                    continue
                if not _managed(seg):
                    continue
                managed_hits += 1
                if not LOCK_RE.search(seg):
                    problems.append(
                        f"第 {lineno} 行 cargo 命令未锁版本：{seg}（应加 --locked）"
                    )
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

    # b336 立案原形 ①：`run:` 行内的前置命令（cd … && cargo …）不得再逃出采集面。
    inline = """jobs:
  build:
    steps:
      - name: clippy
        run: cd stepby-axum && cargo clippy --all-targets
"""
    ip, ih = scan_workflow(inline)
    if len(ip) != 1 or ih != 1:
        errs.append(f"b336：行内前置命令未锁版本应被精确抓到：problems={ip} hits={ih}")

    # b336 立案原形 ②：整行只出现一次 --locked 时，第二条裸跑命令也要被抓。
    chained = """jobs:
  build:
    steps:
      - name: fetch-and-build
        run: cargo fetch --locked && cargo build
"""
    cp, ch = scan_workflow(chained)
    if len(cp) != 1 or ch != 2:
        errs.append(f"b336：链式命令的第二条裸跑应被抓到：problems={cp} hits={ch}")

    # b336 立案原形 ③：`run: |` 块内的前置命令同样在采集面内。
    block = """jobs:
  build:
    steps:
      - name: block
        run: |
          cd stepby-axum
          cargo test --workspace
"""
    kp, kh = scan_workflow(block)
    if len(kp) != 1 or kh != 1:
        errs.append(f"b336：块内裸 cargo 应被抓到：problems={kp} hits={kh}")

    # 排除项的双向控制：块内的 echo/注释/install 不得被误判。
    block_clean = """jobs:
  build:
    steps:
      - name: block
        run: |
          echo "cargo build 只打印"
          # cargo build 注释
          cargo install cargo-audit --locked
          cargo +nightly fuzz build
"""
    np_, nh = scan_workflow(block_clean)
    if np_ or nh != 0:
        errs.append(f"b336：块内回显/注释/install/fuzz 被误报：problems={np_} hits={nh}")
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
