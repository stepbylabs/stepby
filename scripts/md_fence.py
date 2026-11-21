#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Markdown 代码围栏的**单一事实源**（b234）。

为什么单源：b231 修 doc_heading_guard 的围栏配对时，md_table_guard 里还留着一份
朴素副本 `fenced()`——它把任何 ``` 或 ~~~ 行都当成翻转开关，且不按字符配对。
后果在两个方向同时失真：

* 假红：` ``` ` 代码块内出现一行 `~~~`，朴素实现提前关闭围栏，块内的示例表格
  被当真表格校验（列数不一致即 FATAL）；
* 假绿：真正的 ` ``` ` 闭合前若夹了一个 `~~~`，闭合行被当"再次翻开的围栏"，
  其后真实表格被判在围栏内而整段跳过。

CommonMark 规则：围栏按**开启字符**配对——``` 只能由 ``` 闭合、~~~ 只能由 ~~~
闭合，且闭合符长度不得短于开启符。本模块把这套判据收敛成唯一实现，两个消费方
(doc_heading_guard / md_table_guard) 各自 import，结构上不再能产生第三份副本。

纯函数、零依赖，便于 --selftest 合成夹具双向验证。
"""

from __future__ import annotations

import re

#: 围栏起始行：行首可有缩进，``` / ~~~ 均为合法围栏（CommonMark），长度 >= 3。
#:
#: b236：首行允许一个 UTF-8 BOM（U+FEFF）。消费方 md_table_guard / doc_heading_guard
#: 用 `encoding="utf-8"`（非 utf-8-sig）读文件，BOM 会留在文本首字符；若围栏恰好在
#: 文件第一行（文档开头就是代码块），`^\s*` 不匹配 BOM ⇒ 开启行被当普通文本，其后
#: 围栏内的表格被当真表格校验（假红）或围栏状态整段错位（假绿）。b203 已在 Vue SFC
#: 扫描侧修过同一 BOM 维，这里 b234 建单源时漏收，本轮按"修一类"补上。BOM 只在文本
#: 最前出现一次（BOM 定义即文件首字符），故用 `\ufeff?` 而非逐行 strip。
FENCE_RE = re.compile(r"^\ufeff?\s*(`{3,}|~{3,})")


def fenced_lines(text: str) -> list[bool]:
    """逐行是否处于围栏代码块内（**含围栏行本身**）。

    按开启字符配对：``` 只由 ``` 闭合、~~~ 只由 ~~~ 闭合，闭合符长度须 >= 开启符。
    未闭合的围栏延续到文末（与 CommonMark 一致）。
    """
    out: list[bool] = []
    opener: str | None = None
    for line in text.split("\n"):
        m = FENCE_RE.match(line)
        if opener is None:
            if m:
                opener = m.group(1)  # 记完整开启符（字符 + 实际长度）
                out.append(True)
                continue
            out.append(False)
        else:
            if m and m.group(1)[0] == opener[0] and len(m.group(1)) >= len(opener):
                opener = None
            out.append(True)
    return out


def _selftest() -> int:
    """合成双向夹具：混合围栏、短闭合符、未闭合、四种组合都必须判对。"""
    cases: list[tuple[str, list[bool]]] = [
        ("a\n```\nb\n```\nc", [False, True, True, True, False]),
        ("a\n~~~\nb\n~~~\nc", [False, True, True, True, False]),
        # 代码块内的 ~~~ 不得关闭 ``` 围栏（b234 假绿/假红根因）。
        # 6 行：``` / hello~~~ / ~~~ / |x|y| / ``` / |real|t|
        ("```\nhello ~~~ world\n~~~\n| x | y |\n```\n| real | t |",
         [True, True, True, True, True, False]),
        # ```` 开启后，``` 闭合符长度 3 < 开启符 4，不得闭合；真正的 ```` 才闭合，
        # 其后 after 在围栏外（CommonMark：闭合符长度须 >= 开启符）。
        ("````\ncode\n```\nstill code\n````\nafter",
         [True, True, True, True, True, False]),
        # 未闭合围栏延续到文末。
        ("a\n```\nb\nc", [False, True, True, True]),
        # b236：文件首行 BOM + 首行就是围栏（消费方以 utf-8 读取，BOM 留在文本首字符）。
        # 旧 FENCE_RE `^\s*` 不匹配 BOM ⇒ 开启行被当普通文本，其后整段围栏状态错位。
        ("\ufeff```\n| a | b |\n```\nafter", [True, True, True, False]),
        # 对照：BOM 后是普通文本行，不得被误判为围栏。
        ("\ufeff# Title\n```\ncode\n```", [False, True, True, True]),
    ]
    for i, (doc, expect) in enumerate(cases):
        got = fenced_lines(doc)
        if got != expect:
            print(f"[FATAL] md_fence selftest case {i}: got={got} expect={expect}")
            return 1
    print(f"md_fence selftest OK ({len(cases)} cases)")
    return 0


if __name__ == "__main__":
    # b237：本模块注释含中文（BOM 判据说明），GBK 控制台上 selftest 的中文 FATAL 行会
    # UnicodeEncodeError；与 scripts/config_structure_audit.py 等同族脚本同口径设置 stdio。
    import sys

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(_selftest())
