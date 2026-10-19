#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门禁跑批入口：一次跑完全部判据，输出 PASS / FAIL / UNRUN 三态汇总。

为什么要有这个文件：25 把门禁此前只存在于每批手写的临时 shell 脚本里
（b78 的 `gates_b78.sh` 就在 `%TEMP%`），意味着
  ① 换个人、换台机器就得重新手抄一遍命令清单，漏一把没人知道；
  ② 解释器靠 `PATH` 决定——实测系统 python 有 PyYAML、托管 python 没有，
     同一份清单会跑出"一个绿两个 ModuleNotFoundError"；
  ③ 退出码只有 0/1，**"判据没跑"与"跑了且干净"不可区分**。

本脚本把三件事钉住：
  - **清单唯一**：GATES 是唯一事实源，增删门禁只改这里；
  - **解释器自检**：选一个真正能 `import yaml` 的 python，选不到就整体 UNRUN 而不是让三条门禁裸栈；
  - **三态语义**：`0=PASS`、`1=FAIL`、`2=UNRUN`（缺依赖/缺外部工具）。
    只要出现 FAIL 或 UNRUN，整体退出码非 0——**没跑绝不冒充干净**。

用法：
    python scripts/run-gates.py                # 全部
    python scripts/run-gates.py --only helm    # 名字含 helm 的
    python scripts/run-gates.py --skip-e2e     # 预留：跳过最慢的一组（当前无 e2e 门禁）
    python scripts/run-gates.py --log out.log  # 指定日志路径（默认 %TEMP%/stepby-gates.log）
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AXUM = os.path.join(REPO, "stepby-axum")
VUE = os.path.join(REPO, "stepby-vue")

EXIT_PASS, EXIT_FAIL, EXIT_UNRUN = 0, 1, 2

# (名字, 工作目录, 命令, 需要的外部可执行文件)
# 命令里的 {py} 会被替换成"能 import yaml 的 python"，{node} 换成 node。
#
# 注意：JS 门禁一律指向**真实 JS 入口**（node_modules/<pkg>/...），不要写
# `node node_modules/.bin/vitest`——Windows 上 `.bin/vitest` 是 sh 垫片（还有同名的
# `.CMD`/`.ps1`），把它交给 node 会当 JS 解析并以 `_load`/`run_main_module` 栈报错，
# 看起来像"门禁红了"其实是调用方式错（b78 实测踩过）。
GATES: list[tuple[str, str, list[str], str | None]] = [
    ("fmt",         AXUM, ["cargo", "fmt", "--check"], "cargo"),
    ("clippy",      AXUM, ["cargo", "clippy", "-j", "4", "--all-targets", "--", "-D", "warnings"], "cargo"),
    ("libtest",     AXUM, ["cargo", "test", "-j", "4", "--lib"], "cargo"),
    ("migtest",     AXUM, ["cargo", "test", "-j", "4", "-p", "migration"], "cargo"),
    ("vitest",      VUE,  ["{node}", "node_modules/vitest/vitest.mjs", "run", "--reporter=dot"], "node"),
    ("vuetsc",      VUE,  ["{node}", "node_modules/vue-tsc/bin/vue-tsc.js", "--noEmit"], "node"),
    ("eslint",      VUE,  ["{node}", "node_modules/eslint/bin/eslint.js", "."], "node"),
    ("mdtable",     REPO, ["{py}", "scripts/md_table_guard.py"], "py"),
    ("dialect",     REPO, ["{py}", "scripts/dialect_audit.py", "--gate"], "py"),
    ("recover",     REPO, ["{py}", "scripts/recovery_gap.py", "--strict-docs"], "py"),
    ("assertscan",  REPO, ["{py}", "scripts/e2e_assertion_scan.py"], "py"),
    ("viewreach",   REPO, ["{py}", "scripts/view_reachability_scan.py"], "py"),
    ("dbstate",     REPO, ["{py}", "scripts/db_state_audit.py"], "py"),
    ("sensit",      REPO, ["{py}", "scripts/sensitive_route_audit.py"], "py"),
    ("rusthyg",     REPO, ["{py}", "scripts/rust_hygiene_scan.py"], "py"),
    ("iflet",       REPO, ["{py}", "scripts/iflet_ok_scan.py"], "py"),
    ("cfgstruct",   REPO, ["{py}", "scripts/config_structure_audit.py", "--gate"], "py"),
    ("helmvalues",  REPO, ["{py}", "scripts/helm_values_audit.py", "--gate"], "py"),
    ("helmmatrix",  REPO, ["{py}", "scripts/helm_render_matrix.py"], "py"),
    ("nginx",       REPO, ["{py}", "scripts/helm_nginx_conf_render_check.py"], "py"),
    ("tsexport",    REPO, ["{py}", "scripts/ts_export_audit.py"], "py"),
    ("linkaudit",   REPO, ["{node}", "scripts/verify/link-audit.mjs"], "node"),
    ("tenant",      REPO, ["{node}", "scripts/tenant-audit.mjs", "--full", "--gate"], "node"),
]


def pick_python() -> str | None:
    """挑一个能 import yaml 的解释器（helm 三把门禁的硬依赖）。"""
    candidates = [sys.executable, "python", "python3", r"C:\Python314\python.exe"]
    for cand in candidates:
        if not cand:
            continue
        exe = cand if os.path.isabs(cand) else (shutil.which(cand) or "")
        if not exe or not os.path.exists(exe):
            continue
        probe = subprocess.run([exe, "-c", "import yaml"], capture_output=True, text=True)
        if probe.returncode == 0:
            return exe
    return None


def pick_node() -> str | None:
    return shutil.which("node")


def main() -> int:
    ap = argparse.ArgumentParser(description="门禁跑批：PASS / FAIL / UNRUN 三态汇总")
    ap.add_argument("--only", action="append", default=[], help="只跑名字包含该子串的门禁（可重复）")
    ap.add_argument("--log", default=os.path.join(tempfile.gettempdir(), "stepby-gates.log"))
    ap.add_argument("--quiet", action="store_true", help="不打印每个门禁的尾部输出")
    args = ap.parse_args()

    py = pick_python()
    node = pick_node()
    if py is None:
        print("=" * 78)
        print("❌ 找不到装了 PyYAML 的 python ⇒ helm 三把门禁无法执行（整体 UNRUN，不是 PASS）")
        print("   修复：python -m pip install -r scripts/requirements.txt")
        print("=" * 78)
        return EXIT_UNRUN

    selected = [g for g in GATES if not args.only or any(s in g[0] for s in args.only)]
    print(f"解释器：{py}\nnode  ：{node or '（未找到）'}\n日志  ：{args.log}\n共 {len(selected)} 把门禁\n")

    results: list[tuple[str, int, float]] = []
    log = open(args.log, "w", encoding="utf-8", errors="replace")
    log.write(f"# interpreter={py} node={node}\n")

    for name, cwd, argv, need in selected:
        if need == "node" and node is None:
            print(f"{name:<11} UNRUN  （找不到 node）")
            results.append((name, EXIT_UNRUN, 0.0))
            continue
        cmd = [a.replace("{py}", py).replace("{node}", node or "") for a in argv]
        log.write(f"\n=== {name} ===\n$ {' '.join(cmd)}  (cwd={cwd})\n")
        log.flush()
        t0 = time.time()
        try:
            proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
            rc, out = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
        except FileNotFoundError as exc:
            rc, out = EXIT_UNRUN, f"可执行文件缺失：{exc}"
        dt = time.time() - t0
        log.write(out)
        log.write(f"\n--- {name} EXIT={rc} ({dt:.1f}s) ---\n")
        log.flush()

        state = {0: "PASS ", 1: "FAIL ", 2: "UNRUN"}.get(rc, f"FAIL({rc})")
        print(f"{name:<11} {state} {dt:6.1f}s")
        if rc != 0 and not args.quiet:
            tail = [ln for ln in out.strip().splitlines() if ln.strip()][-6:]
            for ln in tail:
                print(f"            │ {ln[:150]}")
        results.append((name, rc, dt))

    log.close()

    fails = [r for r in results if r[1] == EXIT_FAIL]
    unrun = [r for r in results if r[1] == EXIT_UNRUN]
    print("\n" + "=" * 78)
    print(f"PASS {len(results) - len(fails) - len(unrun)} / FAIL {len(fails)} / UNRUN {len(unrun)}"
          f"  （共 {len(results)}，{sum(r[2] for r in results):.0f}s）")
    for name, _, _ in fails:
        print(f"  ✘ FAIL  {name}")
    for name, _, _ in unrun:
        print(f"  ○ UNRUN {name}")
    print(f"日志：{args.log}")
    print("=" * 78)
    return EXIT_FAIL if (fails or unrun) else EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
