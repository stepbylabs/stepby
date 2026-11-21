"""JS/TS 源码注释剥离的**单一事实源**（b205 F6）。

## 为什么要有这一份

"注释不得决定刀口"是本仓反复确立的纪律：`e2e_flag_discipline.py`（b186）、
`placeholder_flag_scan.py`、`e2e_assertion_scan.py`（b205 F6）都需要在"代码视图"上做判据，
否则一句解释性的行尾注释 `const n = 3; // 找不到时 findIndex 返回 -1` 就能给变量开例外后门。
过去每个脚本各写一份剥注释实现，口径必然漂移——b205 F6 实证：`e2e_assertion_scan` 的
`_negative_capable_names` 把含行尾注释的声明右值送进哨兵正则，注释里"findIndex"四字
被当成赋值语义，恒真断言 `n >= 0` 就此永久逃逸（`--strict` 与 `--baseline` 两道下游闸
因为 finding 在采集层就消失而全绿）。

## 契约

- 只剥注释，不改代码语义；**保留换行与行结构**（行数口径不能变，报告要指到原文件行号）。
- 字符串字面量（`'`/`"`/模板反引号）里的 `//` / `/*` 不是注释——`prod_face.py:390` 踩过
  `line.split("//")[0]` 的坑，这里按引号状态机逐字符判定，转义 `\\` 正确跳过。
- 行注释 `//` 到行尾截断；块注释 `/* … */` 同行整段跳过、跨行续到闭合符，块内换行保留
  （否则后续行号错位）。
- 纯函数、无 IO、无依赖；selftest 内置双向夹具（注释里的伪代码必须被剥掉、真代码必须保留）。

调用方：`e2e_flag_discipline.py`、`e2e_assertion_scan.py`。新增调用方一律 import 本模块，
禁止再写第四份实现。
"""

from __future__ import annotations

# b246：selftest 打印中文，GBK 控制台上首条即 UnicodeEncodeError；本门禁要求所有含非 ASCII 的脚本显式设 UTF-8。
import sys as _pcd_sys
if hasattr(_pcd_sys.stdout, "reconfigure"):
    _pcd_sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _pcd_sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def strip_js_comments_keep_lines(text: str) -> str:
    """逐行剥掉 JS/TS 行注释与块注释，保留换行/行结构（行数口径不变）。

    字符串字面量（含模板串）内的 `//` / `/*` 不剥；转义字符正确跳过。
    """
    out: list[str] = []
    in_block = False
    # b212：`quote` 必须与 `in_block` 一样**跨行保留**——模板反引号可跨行，
    # 每行重置会让跨行模板第二行的 `//` / `/*` 被误当注释（字符串内容被剥），
    # 且闭合行残留的 quote 让真实行尾注释剥不掉。单行模板场景不受影响。
    quote = ""
    for line in text.splitlines():
        if in_block:
            end = line.find("*/")
            if end < 0:
                out.append("")
                continue
            line = line[end + 2:]
            in_block = False
        res: list[str] = []
        i = 0
        while i < len(line):
            ch = line[i]
            if quote:
                res.append(ch)
                if ch == "\\" and i + 1 < len(line):
                    i += 1
                    res.append(line[i])
                elif ch == quote:
                    quote = ""
                i += 1
                continue
            if ch in ("'", '"', "`"):
                quote = ch
                res.append(ch)
                i += 1
                continue
            if ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                break
            if ch == "/" and i + 1 < len(line) and line[i + 1] == "*":
                end = line.find("*/", i + 2)
                if end >= 0:
                    i = end + 2
                    continue
                in_block = True
                break
            res.append(ch)
            i += 1
        out.append("".join(res))
    return "\n".join(out)


def selftest() -> int:
    """双向夹具：注释伪代码必须消失、真代码与字符串内文本必须保留、行数必须不变。"""
    cases: list[tuple[str, str, str]] = [
        # (label, input, expected)
        ("行尾注释截断", "const n = 3; // findIndex() here", "const n = 3; "),
        ("纯注释行", "// findIndex()", ""),
        ("字符串内 // 保留", "const u = 'http://x'; // tail", "const u = 'http://x'; "),
        ("模板串内 // 保留", "const u = `a//b`;", "const u = `a//b`;"),
        # b212：模板串跨行时 quote 必须跨行保留，第二行 `//` 是字符串内容不是注释
        ("跨行模板内 // 保留", "const u = `a\n// record(1,'x',true,'y')\nline3`;",
         "const u = `a\n// record(1,'x',true,'y')\nline3`;"),
        # b212：跨行模板闭合行后的真实行尾注释仍须剥掉（修复前残留 quote 会漏剥）
        ("跨行模板闭合行尾注释", "const u = `a\nb`;\nconst n = 3; // tail",
         "const u = `a\nb`;\nconst n = 3; "),
        ("转义引号", "const s = 'a\\'//b'; // tail", "const s = 'a\\'//b'; "),
        ("同行块注释", "const n = 3; /* findIndex */ const m = 4;", "const n = 3;  const m = 4;"),
        ("跨行块注释保行", "const n = 3; /* start\n findIndex()\n end */ const m = 4;",
         "const n = 3; \n\n const m = 4;"),
        ("indexOf 注释", "const n = 3; // indexOf()", "const n = 3; "),
        ("哨兵注释", "const n = 3; // default: -1", "const n = 3; "),
    ]
    bad: list[str] = []
    for label, src, expected in cases:
        got = strip_js_comments_keep_lines(src)
        if got != expected:
            bad.append(f"{label}: expected {expected!r}, got {got!r}")
        if len(got.split("\n")) != len(src.split("\n")):
            bad.append(f"{label}: 行数变化 {len(src.splitlines())}→{len(got.splitlines())}")
    # 活性正控：真的出现哨兵赋值必须保留（防止"一律剥光"的假修）
    live = strip_js_comments_keep_lines("let hit = -1; // 说明\nrecord(1,'x', hit >= 0, 'y')")
    if "let hit = -1;" not in live or "record(1,'x', hit >= 0, 'y')" not in live:
        bad.append("活性正控失败：真代码被误剥")
    if bad:
        print("[js_comment selftest] FAIL")
        for b in bad:
            print("  -", b)
        return 1
    print(f"[js_comment selftest] PASS {len(cases)} 夹具 + 1 活性正控")
    return 0


if __name__ == "__main__":
    raise SystemExit(selftest())
