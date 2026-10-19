#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
e2e 断言质量扫描器（b73 轮 12 固化为常驻工具）

为什么需要它
------------
"前端全绿"只有在**每条断言都可能失败**时才有意义。e2e 脚本里长期存在几类"永远为真"的
断言，它们不会变红，却占据报告里的 ✅ 名额，稀释真实信号（b71/b73 反复踩到）：

  1. `record(M, '…', true, …)`            —— 字面量 true，无条件通过
  2. `record(M, '…', X >= 0, …)`          —— count()/length 恒满足（含 `> -1`）
  3. `.catch(() => true)` / `catch { record(..., true) }` —— 异常路径直接算通过
  4. `if (!ok) record(M,…,false)` 之外的 `record(M, '…', flag || true)` —— 逻辑恒真
  5. `A || B` 其中一项是"存在性恒真式"（如 `count > 0` 与 `>= 0` 并列）

第 3 类最隐蔽：它把"抛异常"洗成"通过"，等价于把断言包在 try/catch 里扔掉。

用法
----
    python scripts/e2e_assertion_scan.py                 # 扫默认目标（两仓 e2e/main.mjs 等）
    python scripts/e2e_assertion_scan.py --json          # 机器可读（轮间对账比差值）
    python scripts/e2e_assertion_scan.py --show 50       # 打印各类别前 50 条明细

判据
----
默认**不**以 nonzero 退出码失败（历史存量需分批消化，见 --strict）；
`--strict` 用于新批次：一旦出现"新增"的 1/2/3 类即退出码 1。
`--baseline <json>` 与上一轮快照比差值，报告 +N / -N，**只允许下降**。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
# stderr 同口径：本扫描器的两条**硬失败**提示（零目标 / 基线读失败）走 stderr，
# 若仍按 GBK 编码，轻则 mojibake、重则整条信息抛 UnicodeEncodeError——
# 那时"门禁发现问题"会退化成"门禁自己崩了"，读者拿不到判据。
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# 默认扫描目标：e2e 脚本（不含 node_modules / 快照目录）
DEFAULT_TARGETS = [
    "stepby-vue/tests/e2e/main.mjs",
    "stepby-vue/tests/e2e/deep-e2e.mjs",
    "stepby-vue/tests/e2e/a11y-full.mjs",
    "stepby-vue/tests/e2e/capture-kit.mjs",
    "stepby-vue/tests/e2e/collect-warnings.mjs",
]

# 1) record(..., true, ...) / recordSoft(..., true) —— 字面量真
RE_LITERAL_TRUE = re.compile(
    r"\brecord(?:Soft)?\s*\([^;]*?,\s*true\s*(?:,|\))", re.S
)
# 2) 恒真比较：count()/length/rows 与 0 的">="或"> -1"
RE_GE_ZERO = re.compile(r"\b([A-Za-z_$][\w$.]*)\s*(?:>=\s*0|>\s*-1)\b")
# 3) 异常路径算通过
RE_CATCH_TRUE_EXPR = re.compile(r"\.catch\s*\(\s*\(\s*\)\s*=>\s*true\s*\)")
RE_CATCH_BLOCK_TRUE = re.compile(r"catch\s*(?:\([^)]*\))?\s*\{[^{}]{0,200}?record(?:Soft)?\s*\([^;]{0,300}?,\s*true\s*,", re.S)
# 4) 逻辑恒真（`|| true` / `|| 任意>0`）
RE_OR_TRUE = re.compile(r"\|\|\s*true\b")
# 5) 记录名与判据无关：record(M,'X', hasAnything || count >= 0)
RE_SUSPECT_TAUTOLOGY = re.compile(r"\|\|\s*[A-Za-z_$][\w$.]*\s*>=\s*0\b")
# 6) 综合判断的"按名回读"与被回读记录脱钩（b73 轮20 实测：改名 reloadXdb 用例后，
#    功能19 的 9 项聚合只回读到 8 项 ⇒ 聚合恒判失败，而失败原因看起来像"业务没通过"）
RE_RECORD_CALL = re.compile(r"\brecord(?:Soft)?\s*\(")
RE_READOUT_CALL = re.compile(r"\breadFeatureRecord\s*\(")
RE_LABEL_CONST = re.compile(
    r"^[\t ]*(?:const|let|var)[\t ]+([A-Za-z_$][\w$]*)[\t ]*=[\t ]*(['\"`])([^'\"`]*)\2[\t ]*(?://.*)?$"
)
RE_BARE_LITERAL = re.compile(r"^(['\"`])(.*)\1$", re.S)
RE_INT = re.compile(r"^\d+$")

LINE_START = re.compile(r"^\s*")


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _snippet(lines: list[str], ln: int, width: int = 160) -> str:
    raw = lines[ln - 1] if 0 < ln <= len(lines) else ""
    s = LINE_START.sub("", raw)
    return s[:width]


def _is_comment(lines: list[str], ln: int) -> bool:
    """该行是否为纯注释行（// 、块注释的 * 续行、/* 起始）。

    扫描器要在"文档里引用旧写法"与"代码里真的这么写"之间划线：不划线的话，
    注释里解释性出现的 `.catch(() => true)` 会被记一处，等于惩罚写清楚为什么改的人。
    """
    if ln < 1 or ln > len(lines):
        return False
    s = lines[ln - 1].strip()
    return s.startswith("//") or s.startswith("*") or s.startswith("/*")


def _call_args(text: str, open_paren: int) -> tuple[list[str], bool]:
    """按**括号平衡**取出 `record(` 的顶层实参列表（从函数体内左括号的下标开始）。

    为什么不能用"本行 + 两行续写"的窗口配 `re.S`（旧实现）：`[^;]*?` 会跨过本调用的右括号
    摸到**下一条** record 的 `, true`，于是上一条（哪怕写的是 `, false,` 的失败分支）被误记
    一处 literal-true。工具误报的代价是把"修工具"变成"改用例"——判据就此与真实代码脱钩，
    与 §3.59.5"断言工具自身的缺陷必须自曝"同源，故此处按**实参粒度**判定第三个参数是否字面 true。

    字符串/模板串内部不参与括号与逗号计数：模板里的 `${f(x)}` 按"跳到配对反引号"处理
    （这些脚本的模板插值都是简单式，不含裸反引号）。
    返回 (args, ok)；ok=False 表示括号不平衡（截断/异常写法），调用方据实跳过而非猜。
    """
    depth = 0
    args: list[str] = []
    cur: list[str] = []
    i = open_paren
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in "\"'`":
            quote = ch
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == quote:
                    break
                j += 1
            cur.append(text[i : min(j, n - 1) + 1])
            i = j + 1
            continue
        if ch == "(":
            depth += 1
            if depth > 1:
                cur.append(ch)
            i += 1
            continue
        if ch == ")":
            depth -= 1
            if depth == 0:
                args.append("".join(cur))
                return args, True
            cur.append(ch)
            i += 1
            continue
        if ch == "," and depth == 1:
            args.append("".join(cur))
            cur = []
            i += 1
            continue
        if ch == "," and depth == 0:
            break
        cur.append(ch)
        i += 1
    return args, False


def _literal_true_arg(text: str, open_paren: int) -> bool:
    """record/recordSoft 的**第三个顶层实参**是否为字面 `true`（判据位置）。"""
    args, ok = _call_args(text, open_paren)
    if not ok or len(args) < 3:
        return False
    return args[2].strip() == "true"


def _label_consts(text: str) -> dict[str, str]:
    """`const NAME = '字面量'` 形式的用例名绑定（改名保护写法）。带 `${}` 的不收。"""
    out: dict[str, str] = {}
    for line in text.split("\n"):
        m = RE_LABEL_CONST.match(line)
        if m and "${" not in m.group(3):
            out[m.group(1)] = m.group(3)
    return out


def _resolve_label(expr: str, consts: dict[str, str]) -> tuple[str | None, bool]:
    """实参表达式 → (用例名, 是否能静态判定)。

    静态判不了（模板插值、跨文件传入的变量）返回 `resolved=False`：调用方**不得**当成
    "匹配不上"，否则判据会退化成"鼓励把名字写死"。判不了的地方单独计一类，看得见。
    """
    e = expr.strip()
    m = RE_BARE_LITERAL.match(e)
    if m:
        v = m.group(2)
        return (v, True) if "${" not in v else (None, False)
    if e in consts:
        return consts[e], True
    return None, False


def _readout_scan(text: str, path: str, lines: list[str]) -> list[dict]:
    """按名回读（`readFeatureRecord(F, 'X')`）必须能在同文件里找到 `record(F, 'X', …)`。

    为什么值得静态查：这类回读是聚合用例的输入。名字对不上时运行期只会打一行
    `⚠️ 聚合回读缺失…（本项按未通过计）`，然后**整条聚合判失败**——报告里的红点写着
    "9 项检查通过 8/9"，看起来像业务缺陷，实际是用例改了名而聚合没跟上。
    更要紧的反面是：若聚合写成 `.passed || true` 之类的宽松形态，改名会把聚合变成恒绿。
    两边都靠"两处字面量碰巧一致"维系，编译器与运行时都不兜底 ⇒ 只能静态对账。

    配对键是 `(功能号, 用例名)`：同名不同功能号必须算失配（跨功能串读比读不到更糟）。
    """
    consts = _label_consts(text)
    writes: set[tuple[int, str]] = set()
    for m in RE_RECORD_CALL.finditer(text):
        ln = _line_of(text, m.start())
        if _is_comment(lines, ln):
            continue
        args, ok = _call_args(text, m.end() - 1)
        if not ok or len(args) < 2:
            continue
        feat = args[0].strip()
        if not RE_INT.match(feat):  # `function record(feature, name, …)` 定义本身
            continue
        label, resolved = _resolve_label(args[1], consts)
        if resolved:
            writes.add((int(feat), label))

    out: list[dict] = []
    for m in RE_READOUT_CALL.finditer(text):
        ln = _line_of(text, m.start())
        if _is_comment(lines, ln):
            continue
        args, ok = _call_args(text, m.end() - 1)
        if not ok or len(args) < 2:
            continue
        feat = args[0].strip()
        if not RE_INT.match(feat):  # readFeatureRecord 自己的定义/包装
            continue
        label, resolved = _resolve_label(args[1], consts)
        if not resolved:
            out.append(
                {
                    "kind": "readout-dynamic",
                    "file": path.replace(os.sep, "/"),
                    "line": ln,
                    "text": _snippet(lines, ln),
                    "note": "回读名静态判不了（模板插值/外部变量）：本判据对它是空白",
                }
            )
            continue
        if (int(feat), label) not in writes:
            out.append(
                {
                    "kind": "readout-orphan",
                    "file": path.replace(os.sep, "/"),
                    "line": ln,
                    "text": _snippet(lines, ln),
                    "note": f"功能{feat} 没有名为「{label}」的记录写入（聚合会按未通过计）",
                }
            )
    return out


def scan_file(path: str) -> dict:
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    return scan_text(text, path)


def scan_text(text: str, path: str = "<synthetic>") -> dict:
    lines = text.split("\n")
    findings: list[dict] = []

    # 字面量 true：逐处定位 record 调用，再按括号平衡取实参判定第三参（见 _call_args 文档）
    for i, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("*"):
            continue
        m = re.search(r"\brecord(?:Soft)?\s*\(", line)
        if not m:
            continue
        # 偏移必须按**未 strip 的原始行**换算（旧写法拿 stripped 的相对位置加行首偏移，
        # 缩进行会整体左移，取到的实参属于别处）
        offset = sum(len(x) + 1 for x in lines[: i - 1]) + m.start()
        if _literal_true_arg(text, text.index("(", offset)):
            findings.append(
                {
                    "kind": "literal-true",
                    "file": path.replace(os.sep, "/"),
                    "line": i,
                    "text": _snippet(lines, i),
                    "note": "",
                }
            )
        if RE_OR_TRUE.search(stripped):
            findings.append(
                {
                    "kind": "or-true",
                    "file": path.replace(os.sep, "/"),
                    "line": i,
                    "text": _snippet(lines, i),
                    "note": "",
                }
            )
        if RE_SUSPECT_TAUTOLOGY.search(stripped):
            findings.append(
                {
                    "kind": "or-ge-zero",
                    "file": path.replace(os.sep, "/"),
                    "line": i,
                    "text": _snippet(lines, i),
                    "note": "",
                }
            )
        for m2 in RE_GE_ZERO.finditer(stripped):
            # 只报出现在 record 判定位置（同行有 record 或属于 `passed` 变量）的恒真比较
            if "record" in stripped or "ok" in m2.group(1).lower() or "pass" in m2.group(1).lower():
                findings.append(
                    {
                        "kind": "ge-zero",
                        "file": path.replace(os.sep, "/"),
                        "line": i,
                        "text": _snippet(lines, i),
                        "note": m2.group(1),
                    }
                )
                break

    for m3 in RE_CATCH_TRUE_EXPR.finditer(text):
        ln = _line_of(text, m3.start())
        # 注释行里出现的 `.catch(() => true)` 是**文档引用**（说明旧写法为什么错），不是现场代码；
        # 不跳过会让"写清楚为什么改"反而被罚，久而久之没人敢写注释。
        if _is_comment(lines, ln):
            continue
        findings.append(
            {
                "kind": "catch-true",
                "file": path.replace(os.sep, "/"),
                "line": ln,
                "text": _snippet(lines, ln),
                "note": ".catch(() => true)",
            }
        )
    for m4 in RE_CATCH_BLOCK_TRUE.finditer(text):
        ln = _line_of(text, m4.start())
        if _is_comment(lines, ln):
            continue
        findings.append(
            {
                "kind": "catch-records-true",
                "file": path.replace(os.sep, "/"),
                "line": ln,
                "text": _snippet(lines, ln),
                "note": "catch 分支直接记通过",
            }
        )

    # 去重（同类同行只留一条）
    uniq: dict[tuple, dict] = {}
    for f in findings + _readout_scan(text, path, lines):
        uniq.setdefault((f["kind"], f["file"], f["line"]), f)
    findings = sorted(uniq.values(), key=lambda x: (x["file"], x["line"]))

    by_kind: dict[str, int] = {}
    for f in findings:
        by_kind[f["kind"]] = by_kind.get(f["kind"], 0) + 1
    return {"path": path.replace(os.sep, "/"), "total": len(findings), "by_kind": by_kind, "findings": findings}


def selftest() -> int:
    """扫描器自检：判据必须**既能抓真缺陷、又不误报**。

    为什么要有这一把（与 `view_reachability_selftest.py` 同族）：棘轮基线"只允许下降"，
    如果扫描器本身误报，人们就会去改用例来"消警"——判据与真实代码就此脱钩。
    b73 实测旧实现确有此缺陷：`[^;]*?` + `re.S` 的两行窗口会跨过本调用的右括号，
    把下一条 record 的 `, true` 记到上一条 `, false,` 的失败分支上（多计一处）。
    """
    text = "\n".join(
        [
            "record(1, 'a', false, `x=${y}`)",  # 失败分支：不得误报
            "record(1, 'b', true)",  # 真恒假断言：必须报
            "record(2, 'c', ok)",  # 变量判据：不得报
            "record(3, 'd', true, `parens ${f(x)} tail`)",  # 模板含括号：必须报且不串位
            "  record(4, 'e', cond, `s=${v}`)",  # 缩进行：不得报（同时验证偏移换算）
            "recordSoft(5, 'f',",  # 跨行调用第三参为 true：必须报在本行
            "  true,",
            "  'pass'",
            ")",
            "await p.catch(() => true)",  # 异常即通过：必须报
            "// 旧写法 record(6, 'doc', true) 只是文档引用：不得报",
            "record(7, 'alpha', ok)",  # 回读对账的控制组：写入在册
            "readFeatureRecord(7, 'alpha')",  # 名字对得上 ⇒ 不得报
            "record(",  # 跨行调用：写入用第 2 个实参，判据必须按括号平衡取
            "  8,",
            "  'beta',",
            "  ok,",
            ")",
            "readFeatureRecord(8, 'beta')",  # 跨行写入也要能对上 ⇒ 不得报
            "const NAME9 = 'gamma'",
            "record(9, NAME9, ok)",  # 名字绑在常量上（改名保护写法）
            "readFeatureRecord(9, NAME9)",  # 两侧同常量 ⇒ 不得报
            "readFeatureRecord(7, 'alph')",  # 拼错 ⇒ 必须报 orphan
            "readFeatureRecord(11, 'gamma')",  # 功能号对不上 ⇒ 必须报 orphan（防跨功能串读）
            "readFeatureRecord(10, `x${y}`)",  # 静态判不了 ⇒ 必须报 dynamic 而不是 orphan
            "",
        ]
    )
    rep = scan_text(text, "<synthetic>")
    lt_lines = sorted(f["line"] for f in rep["findings"] if f["kind"] == "literal-true")
    # 1-based：2=`record(1,'b',true)`、4=模板含括号的真恒真、6=跨行 recordSoft 的第三参 true；
    # 1（失败分支 false + 模板）、3（变量判据）、5（缩进变量判据）、11（注释里的文档引用）都不得报
    expect_lt = [2, 4, 6]
    catch_lines = sorted(f["line"] for f in rep["findings"] if f["kind"] == "catch-true")
    problems = []
    if lt_lines != expect_lt:
        problems.append(f"literal-true 命中行应为 {expect_lt}，实得 {lt_lines}")
    if catch_lines != [10]:
        problems.append(f"catch-true 命中行应为 [10]，实得 {catch_lines}")
    # 回读对账：13（同名）、19（跨行写入）、22（两侧同常量）都不得报；
    # 23（名字少一个字母）与 24（功能号不同）必须报；25（模板插值名）只能报 dynamic
    orphan_lines = sorted(f["line"] for f in rep["findings"] if f["kind"] == "readout-orphan")
    dynamic_lines = sorted(f["line"] for f in rep["findings"] if f["kind"] == "readout-dynamic")
    if orphan_lines != [23, 24]:
        problems.append(f"readout-orphan 命中行应为 [23, 24]，实得 {orphan_lines}")
    if dynamic_lines != [25]:
        problems.append(f"readout-dynamic 命中行应为 [25]，实得 {dynamic_lines}")
    if problems:
        for p in problems:
            print(f"❌ 扫描器自检失败：{p}")
        return 1
    print(f"SYNTH_OK：literal-true {len(lt_lines)} 处 / catch-true {len(catch_lines)} 处 / "
          f"readout-orphan {len(orphan_lines)} 处 / readout-dynamic {len(dynamic_lines)} 处，"
          f"注释行、失败分支、跨行写入与常量绑定均未误报")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="e2e 断言质量扫描（恒真/异常即通过）")
    ap.add_argument("--root", default=".", help="仓库根目录（默认当前目录）")
    ap.add_argument("--targets", nargs="*", default=None, help="显式文件列表（相对 root）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 快照（轮间对账）")
    ap.add_argument("--show", type=int, default=0, help="打印每类前 N 条明细")
    ap.add_argument("--strict", action="store_true", help="存在 literal-true / ge-zero / catch-true 即退出码 1")
    ap.add_argument("--baseline", default=None, help="上一轮 JSON 快照路径，比对差值（只允许下降）")
    ap.add_argument(
        "--selftest",
        action="store_true",
        help="对合成样本跑判据自检（证明扫描器本身不是虚锁/不误报），通过则退出码 0",
    )
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    targets = args.targets or DEFAULT_TARGETS
    reports = []
    missing = []
    for t in targets:
        p = os.path.join(args.root, t)
        if not os.path.isfile(p):
            missing.append(t)
            continue
        reports.append(scan_file(p))
    # 目标缺失必须响亮失败：静默 continue 会让"扫不到文件"输出成"合计 0 处 ✅"，
    # CI 里等于**一个文件都没扫却报绿**（b74 同族教训见 tenant-audit R4 路径腐化）。
    if missing:
        print(f"❌ 扫描目标缺失 {len(missing)} 个：{missing}\n"
              f"   （本判据只统计 e2e 源文件；目标不在 ⇒ 校验没有跑，不是通过）", file=sys.stderr)
        return 2

    total = sum(r["total"] for r in reports)
    kinds: dict[str, int] = {}
    for r in reports:
        for k, v in r["by_kind"].items():
            kinds[k] = kinds.get(k, 0) + v

    snapshot = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "total": total,
        "by_kind": kinds,
        "files": {r["path"]: {"total": r["total"], "by_kind": r["by_kind"]} for r in reports},
    }

    if args.json:
        print(json.dumps(snapshot, ensure_ascii=False, indent=2))
    else:
        print("=" * 78)
        print("e2e 断言质量扫描（恒真断言 / 异常即通过）")
        print("=" * 78)
        for r in reports:
            if not r["total"]:
                print(f"  ✅ {r['path']}：0 处")
                continue
            detail = " / ".join(f"{k}×{v}" for k, v in sorted(r["by_kind"].items()))
            print(f"  {r['path']}：{r['total']} 处（{detail}）")
        print("-" * 78)
        print(f"合计 {total} 处：" + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())))
        if args.show:
            for r in reports:
                for f in r["findings"][: args.show]:
                    print(f"    [{f['kind']}] {f['file']}:{f['line']} {f['text']}")

    if args.baseline:
        try:
            with open(args.baseline, encoding="utf-8") as fh:
                base = json.load(fh)
        except Exception as exc:  # noqa: BLE001
            print(f"❌ 基线读取失败（{exc}）：{args.baseline}\n"
                  f"   棘轮判据的输入缺失 ⇒ **对账没有跑**，不得降级成「跳过对账」后继续报绿", file=sys.stderr)
            return 2
        else:
            delta = total - int(base.get("total", 0))
            print(f"对账基线 {base.get('total')} → 当前 {total}：**{'-' if delta < 0 else '+'}{abs(delta)}**")
            if delta > 0:
                print("❌ 恒真断言数量上升——新增用例必须在写的时候就可证伪")
                return 1

    if args.strict:
        bad = sum(kinds.get(k, 0) for k in ("literal-true", "ge-zero", "catch-true",
                                            "catch-records-true", "or-true", "or-ge-zero",
                                            "readout-orphan"))
        if bad:
            print(f"❌ --strict：仍有 {bad} 处不可证伪断言")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
