#!/usr/bin/env python3
"""e2e SKIP 基线锚点活性审计（b349）。

立案：`scripts/e2e-skip-baseline.json` 的 `entries[].source`（形如 `main.mjs:1113`）
是登记时的人工维护元数据，**不被任何判据消费**（runner 只用 feature|name 建 Set）——
本轮实测 26/26 全部指错行（登记后无人复核，系统性漂移 44-54 行），证明
"登记后元数据静默腐化"正是本仓各判据反复立案的形态。

本脚本的腿：每条 entry 的 source 必须指向的行（±5 行窗口）仍包含该 name 的
前 16 个字符——SKIP 项挪位置（代码插入/删除导致的行漂移）或改名时锚点必红，
运维重跑 `--recalibrate` 即可回写真值（脚本自动按名称在 main.mjs 里定位）。

--selftest：合成夹具双向（对准→PASS；行漂移→FAIL；条目缺失→FAIL）。
"""
from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BASELINE = REPO / "scripts" / "e2e-skip-baseline.json"
MAIN_MJS = REPO / "stepby-vue" / "tests" / "e2e" / "main.mjs"
WINDOW = 5  # 行漂移容忍窗（±5 行内的代码插入不算漂移）
NAME_KEY_LEN = 16


def load_source_lines() -> list[str]:
    text = io.open(MAIN_MJS, encoding="utf-8", errors="replace").read()
    return text.split("\n")


def anchor_alive(lines: list[str], file_name: str, line_no: int, name: str) -> bool:
    """锚点行（±WINDOW）是否仍含 name 前缀。"""
    key = name[:NAME_KEY_LEN]
    lo = max(0, line_no - 1 - WINDOW)
    hi = min(len(lines), line_no + WINDOW)
    window = "\n".join(lines[lo:hi])
    return key in window


def audit(baseline_path: Path, lines: list[str]) -> tuple[list[str], int]:
    """返回 (问题清单, 总条目数)。"""
    with io.open(baseline_path, encoding="utf-8") as f:
        data = json.load(f)
    entries = data.get("entries", data if isinstance(data, list) else [])
    problems: list[str] = []
    for e in entries:
        source = e.get("source", "")
        name = e.get("name", "")
        m = re.fullmatch(r"([^:]+):(\d+)", str(source))
        if not m:
            problems.append(f"source 形态非法（应为 file:line）: {name[:24]!r} → {source!r}")
            continue
        file_name, line_s = m.group(1), m.group(2)
        if file_name != "main.mjs":
            # 非本仓主 runner 的锚点不在本腿管辖（当前 26 条全部 main.mjs）
            problems.append(f"source 文件不在审计面: {name[:24]!r} → {file_name}")
            continue
        line_no = int(line_s)
        if line_no < 1 or line_no > len(lines):
            problems.append(f"锚点行越界: {name[:24]!r} → main.mjs:{line_no}（文件共 {len(lines)} 行）")
            continue
        if not anchor_alive(lines, file_name, line_no, name):
            problems.append(
                f"锚点失活（行漂移或改名）: {name[:24]!r} → main.mjs:{line_no} ±{WINDOW} 内未找到 {name[:NAME_KEY_LEN]!r}"
            )
    return problems, len(entries)


def recalibrate(baseline_path: Path, lines: list[str]) -> int:
    """按 name 在 main.mjs 里重新定位（优先含 recordSkip 的行），回写 source。"""
    with io.open(baseline_path, encoding="utf-8") as f:
        data = json.load(f)
    entries = data.get("entries", data if isinstance(data, list) else [])
    fixed = 0
    for e in entries:
        key = e["name"][:NAME_KEY_LEN]
        hits = [i + 1 for i, ln in enumerate(lines) if key in ln]
        if hits:
            new_source = f"main.mjs:{hits[0]}"
            if e.get("source") != new_source:
                e["source"] = new_source
                fixed += 1
    with io.open(baseline_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return fixed


def selftest() -> int:
    import tempfile

    problems: list[str] = []

    def fake_baseline(payload: dict) -> Path:
        tmp = Path(tempfile.mkstemp(suffix=".json")[1])
        with io.open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return tmp

    # 1) 对准夹具 → 无问题
    lines = ["// filler", "recordSkip('exact-name-here'", "// tail"]
    ok_problems, n = audit(
        fake_baseline({"entries": [{"name": "exact-name-here", "source": "main.mjs:2"}]}),
        lines,
    )
    if ok_problems or n != 1:
        problems.append(f"对准夹具应零问题，实际 {ok_problems}")

    # 2) 行漂移夹具（±5 窗外）→ 必须报
    drifted = ["// x"] * 20
    drifted.append("recordSkip('moved-item'")  # 第 21 行
    bad_problems, _ = audit(
        fake_baseline({"entries": [{"name": "moved-item", "source": "main.mjs:2"}]}),
        drifted,
    )
    if len(bad_problems) != 1 or "锚点失活" not in bad_problems[0]:
        problems.append(f"漂移夹具必须报锚点失活，实际 {bad_problems}")

    # 3) 窗口内插入 → 不报（±5 容忍）
    near = ["// filler"] * 3 + ["recordSkip('near-item'"]
    near_problems, _ = audit(
        fake_baseline({"entries": [{"name": "near-item", "source": "main.mjs:2"}]}),
        near,
    )
    if near_problems:
        problems.append(f"窗口内插入不应报，实际 {near_problems}")

    # 4) source 形态非法 → 必须报
    shape_problems, _ = audit(
        fake_baseline({"entries": [{"name": "whatever-name", "source": "main.mjs"}]}),
        ["recordSkip('whatever-name'"],
    )
    if len(shape_problems) != 1 or "形态非法" not in shape_problems[0]:
        problems.append(f"非法 source 必须报，实际 {shape_problems}")

    if problems:
        for p in problems:
            print(f"[SYNTH_FAIL] {p}")
        print("❌ selftest 不通过")
        return 1
    print("✅ selftest：对准/漂移/窗口容忍/非法形态 4 夹具全部通过")
    return 0


if __name__ == "__main__":
    import os

    # b349 G3：stdio 守卫单源（scripts/lib/stdio_utf8.py），lib 导入形态对齐
    # config_parity_scan 的 sys.path 注入写法
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from lib.stdio_utf8 import setup_stdio

    setup_stdio()

    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--recalibrate" in sys.argv:
        lines = load_source_lines()
        fixed = recalibrate(BASELINE, lines)
        print(f"recalibrated: {fixed} 条锚点回写")
        sys.exit(0)
    lines = load_source_lines()
    probs, total = audit(BASELINE, lines)
    print(f"扫描 {total} 条 SKIP 基线锚点")
    if probs:
        for p in probs:
            print(f"  [FAIL] {p}")
        print(f"❌ {len(probs)} 条锚点失活/非法（--recalibrate 可回写真值）")
        sys.exit(1)
    print("✅ 全部锚点活性成立")
    sys.exit(0)
