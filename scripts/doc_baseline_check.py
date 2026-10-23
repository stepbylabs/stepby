#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档现行基线对账锁（§10 N-5）。

背景：`AGENTS.md` 测试门禁全景里的"现行数字"每批都靠人手更新，而同一张表里还保留着
b77/b78/b79 的历史数字。人手抄一次就漂一次：deep-e2e 模块数写 86、vitest 写 95/1212、
后端 lib 写 1554——这些历史值都被当成"现行值"引用过。

本判据把**当前行**的数字抽出来，与 `docs/optimization/current-baselines.json` 逐项比对；
JSON 是每批收口时写入的实测值（证据来源写在 `source` 字段）。历史数字留在正文里不参与
比对，因为它们的标签带批次号（`b78 为 1544` 等），本脚本只认行首的现行单元格。
读取的文档是**两份**（b87 起）：`AGENTS.md` 的门禁表现行行 + `TESTING.md` 的门禁表现行值——
同一事实写进两份文档正是本判据要防的形态（实测漂过：工具早已 19 组，TESTING.md 仍写 14 组）。

为什么不是"自动从测试日志抓"：日志路径/格式随套件变化，判据会先坏在解析上；把实测值
收口时写进 JSON 并让脚本校验"文档 == JSON"，至少能保证**引用现行值的人看到的是同一份数**。
`--selftest` 对每个捕获组做 +1 变异并要求转红，防止正则失配后"零捕获也打 PASS"。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile

# Windows 控制台默认 GBK：判据里的 ✅/❌ 会抛 UnicodeEncodeError（本仓已在第三个判据脚本上复发，
# 见 AGENTS §10 N-14 的同一条修法）——新写判据脚本必须显式把 stdio 切到 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENTS = os.path.join(REPO, "AGENTS.md")
TESTING = os.path.join(REPO, "TESTING.md")
BASELINES = os.path.join(REPO, "docs", "optimization", "current-baselines.json")

# (JSON 路径, 人类标签, 正则, 编译旗标, 所在文档)
# 正则必须锚定到"行首表格单元格"或"现行值标签"，不匹配正文里的历史数字。
PATTERNS = [
    ("main.features", "e2e 主套件 features", r"^\| e2e 主套件（main\.mjs） \| (\d+) features", re.M, "AGENTS"),
    ("main.checks", "e2e 主套件断言数", r"= (\d+) 断言 / ❌0 / (\d+) SKIP", re.M, "AGENTS"),
    ("deep.modules", "deep-e2e 模块数", r"^\| deep-e2e（deep-e2e\.mjs） \| \*\*(\d+) 模块 / (\d+)✅", re.M, "AGENTS"),
    ("deep.pass", "deep-e2e 通过数", r"^\| deep-e2e（deep-e2e\.mjs） \| \*\*\d+ 模块 / (\d+)✅", re.M, "AGENTS"),
    ("deep.skip", "deep-e2e SKIP 数", r"^\| deep-e2e（deep-e2e\.mjs） \| \*\*\d+ 模块 / \d+✅ / ❌\d+ / (\d+) SKIP", re.M, "AGENTS"),
    ("a11y.checks", "a11y 检查数", r"^\| a11y 全站（a11y-full\.mjs） \| \*\*(\d+) 检查 / (\d+) FAIL", re.M, "AGENTS"),
    ("a11y.fail", "a11y 失败数", r"^\| a11y 全站（a11y-full\.mjs） \| \*\*\d+ 检查 / (\d+) FAIL", re.M, "AGENTS"),
    ("backend.libPassed", "后端 lib 测试通过数", r"^\| 后端 lib tests \| \*\*(\d+) passed / (\d+) ignored", re.M, "AGENTS"),
    ("backend.ignored", "后端 lib ignored 数", r"^\| 后端 lib tests \| \*\*\d+ passed / (\d+) ignored", re.M, "AGENTS"),
    ("frontend.files", "前端单测文件数", r"^\| 前端单测（vitest） \| \*\*(\d+) 文件 / (\d+) 例", re.M, "AGENTS"),
    ("frontend.cases", "前端单测用例数", r"^\| 前端单测（vitest） \| \*\*\d+ 文件 / (\d+) 例", re.M, "AGENTS"),
    # b87 新增：TESTING.md 的门禁表也抄了"现行组数"，而这类数**只有工具自己打才不会漂**——
    # 实测漂过一回：工具早已是 19 组，TESTING.md 仍写"现 **14 组**"（同一事实两处各写一份）。
    ("gates.freshSynth", "产物新鲜度自检组数（TESTING.md）", r"，现 \*\*(\d+) 组\*\*（b86", re.M, "TESTING"),
]


def dig(doc: dict, dotted: str):
    cur = doc
    for key in dotted.split("."):
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def extract(texts: dict) -> tuple[dict, list[str]]:
    """返回 {json 路径: 实测值} 与"没匹配到"的标签列表。每条正则的捕获组 1 就是该行的值。"""
    found: dict[str, int] = {}
    missing: list[str] = []
    for path, label, pattern, flags, doc in PATTERNS:
        m = re.search(pattern, texts[doc], flags)
        if not m:
            missing.append(f"{label}（{doc}）")
            continue
        found[path] = int(m.group(1))
    return found, missing


def compare(found: dict, expected: dict, missing: list[str]) -> list[str]:
    problems = [f"现行行未匹配：{label}" for label in missing]
    for path, _label, _p, _f, _doc in PATTERNS:
        if path not in found:
            continue
        want = dig(expected, path)
        if not isinstance(want, int):
            problems.append(f"current-baselines.json 缺少数值字段 {path}")
            continue
        if found[path] != want:
            problems.append(f"{path}: 文档={found[path]} / JSON={want}")
    return problems


def run_gate() -> int:
    texts = {}
    for doc, p in (("AGENTS", AGENTS), ("TESTING", TESTING)):
        try:
            texts[doc] = open(p, encoding="utf-8").read()
        except OSError as exc:
            print(f"[FATAL] 读不到 {doc} 文档 {p}：{exc}——读不到不等于没有漂移")
            return 2
    try:
        with open(BASELINES, encoding="utf-8") as fh:
            expected = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[FATAL] 读不到 {BASELINES}：{exc}")
        return 2
    if not isinstance(expected, dict) or not expected.get("source"):
        print("[FATAL] current-baselines.json 必须带 source（这批数字从哪轮实测来）")
        return 2
    found, missing = extract(texts)
    problems = compare(found, expected, missing)
    if problems:
        print(f"❌ 文档现行基线漂移 {len(problems)} 处：")
        for p in problems:
            print(f"    · {p}")
        return 1
    print(f"✅ 文档现行基线一致（{len(found)} 项；source={expected['source']}）")
    return 0


def run_selftest() -> int:
    texts = {}
    for doc, p in (("AGENTS", AGENTS), ("TESTING", TESTING)):
        try:
            texts[doc] = open(p, encoding="utf-8").read()
        except OSError as exc:
            print(f"SYNTH_FAIL 读不到 {doc} 文档 {p}：{exc}")
            return 1
    found, missing = extract(texts)
    if missing:
        print(f"SYNTH_FAIL 现行行未匹配：{missing}")
        return 1
    if len(found) != len(PATTERNS):
        print(f"SYNTH_FAIL 只解析出 {len(found)}/{len(PATTERNS)} 项")
        return 1
    # 每个捕获组做 +1 变异：任何一条数字被改动都必须被抓到
    for path, label, pattern, flags, doc in PATTERNS:
        text = texts[doc]
        m = re.search(pattern, text, flags)
        if not m:
            print(f"SYNTH_FAIL 无法定位 {label}")
            return 1
        original = int(m.group(1))
        start, end = m.span(1)
        # 组内必须是纯数字，否则我们的 +1 变异会写坏别的内容
        if not m.group(1).isdigit():
            print(f"SYNTH_FAIL {label} 捕获组不是纯数字：{m.group(1)!r}")
            return 1
        mutated = dict(texts)
        mutated[doc] = text[:start] + str(original + 1) + text[end:]
        mutated_found, mutated_missing = extract(mutated)
        if mutated_missing or mutated_found.get(path) == original:
            print(f"SYNTH_FAIL {label} 的 +1 变异没有被解析层抓到")
            return 1
        # 对比式也必须点名这一项（防止"解析变了但 compare 没比"）
        problems = compare(mutated_found, found, [])
        if not any(path in p for p in problems):
            print(f"SYNTH_FAIL {label} 的 +1 变异没有被对比式点名")
            return 1
    # 缺行必须报：删掉 vitest 行后 extract 必须进入 missing
    broken = dict(texts)
    broken["AGENTS"] = texts["AGENTS"].replace("| 前端单测（vitest） |", "| 已删除的旧行 |", 1)
    _, broken_missing = extract(broken)
    if not broken_missing:
        print("SYNTH_FAIL 删掉现行行后仍报全绿（零捕获 = PASS 的形态）")
        return 1
    # 第二条腿：删掉 TESTING.md 的那一行同样必须进入 missing（新增文档不能只挂一条正控）
    broken2 = dict(texts)
    broken2["TESTING"] = re.sub(r"，现 \*\*\d+ 组\*\*（b86", "，现 **?? 组**（b86", texts["TESTING"], count=1)
    _, broken2_missing = extract(broken2)
    if not broken2_missing:
        print("SYNTH_FAIL 破坏 TESTING.md 现行组数行后仍报全绿")
        return 1
    print(f"SYNTH_OK 文档现行基线锁 {len(PATTERNS)} 项（两份文档），逐项 +1 变异均被抓到，缺行响亮失败")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--gate", action="store_true", help="与 JSON 对账（默认行为）")
    args = parser.parse_args()
    return run_selftest() if args.selftest else run_gate()


if __name__ == "__main__":
    sys.exit(main())
