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
  6. `document.querySelector('.x:visible')` —— Playwright 专有伪类写进浏览器原生查询，
     运行时必抛 `SyntaxError`，又被外层 `.catch(() => 默认值)` 咽成"跑了且结果为空"（b79）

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
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # b205 F6：import lib.js_comment
from lib.js_comment import strip_js_comments_keep_lines  # noqa: E402

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", newline="\n")
# `newline="\n"` 是刻意的：本仓 `.gitattributes` 写的是 `* text=auto eol=lf`（检出即 LF），
# 而 `--json` 快照靠 stdout 重定向落盘——Windows 上默认换行翻译会把整份快照写成 CRLF，
# 于是"刷新一次基线"顺带改了整个文件的换行口径（b83 实测）。
# stderr 同口径：本扫描器的两条**硬失败**提示（零目标 / 基线读失败）走 stderr，
# 若仍按 GBK 编码，轻则 mojibake、重则整条信息抛 UnicodeEncodeError——
# 那时"门禁发现问题"会退化成"门禁自己崩了"，读者拿不到判据。
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# 默认扫描目标：**由事实派生**，不再列文件名清单（b83 订正）。
#
# 原形状是"5 个入口 + modules/ 目录全量"。b82 踩的是"用例往 modules/ 迁、扫描面不迁"，
# 当时的修法是**再补一个目录**——那等于把下一次迁移留给下一个人踩：本批实测
# `e2e/run/runner.mjs`、`fieldperm-smoke.mjs`、`mlevel-verify.mjs`、`page-state.mjs`、
# `deep-verdict-diff.mjs` 五个文件里共 28 个记录点仍然不在视野内（把它们补进 --targets
# 复扫是 0 处违规，所以这次不是漏了缺陷，而是**面仍然不完整**）。
# 判据改成问事实："这个文件里有没有记录族调用点？"——有就扫。用例此后迁到任何目录、
# 改名、拆模块都不需要再动本扫描器（面跟着事实走，而不是跟着名字走）。
E2E_REL_DIR = "stepby-vue/tests/e2e"
# 产物/临时/依赖目录不进采集面（`_tmp` 里是探针与备份，`screenshots` 是产物）
SKIP_DIRS = {"node_modules", "_tmp", "_scratch", "_trash", "screenshots", "playwright-report", "test-results"}
RE_RECORD_SITE = re.compile(r"\b(?:record|recordSoft|recordSkip)\s*\(")
# b194：另一套等价记账原语 `check(name, cond, detail)` + passCount/failCount
# （editor-a11y / webauthn / http-status-convention 三文件在用）。判定"是不是断言文件"
# 必须同时看到**记账函数定义**与**passCount 累加**——只看 `check(` 会把普通 helper
# 也误纳；两个条件合起来恰好命中那三枚文件，零误伤（真树实测）。
RE_CHECK_LEDGER_DEF = re.compile(r"\bfunction\s+check\s*\(|\b(?:const|let|var)\s+check\s*=")
RE_CHECK_LEDGER_COUNT = re.compile(r"\bpassCount\s*(?:\+\+|\+=)")


def has_record_site(text: str) -> bool:
    """文件是否含任一记账原语的记录点（record 族或 check 记账族）。"""
    return bool(
        RE_RECORD_SITE.search(text)
        or (RE_CHECK_LEDGER_DEF.search(text) and RE_CHECK_LEDGER_COUNT.search(text))
    )
# 采集面下限：低于此数说明遍历或判据坏了。**"一个都没扫到"与"扫了且干净"必须可区分**
MIN_TARGET_FILES = 6
# 入口必须在册（面掉了通常是遍历/正则坏，而不是真的没人写断言）
MUST_INCLUDE = ("main.mjs", "deep-e2e.mjs", "modules/actionBreadth.mjs", "modules/writeEndpointBreadth.mjs")


def default_targets(root: str) -> list:
    """递归收集 E2E_REL_DIR 下**含记录族调用点**的 .mjs（相对 root 的正斜杠路径）。"""
    base = os.path.join(root, E2E_REL_DIR)
    if not os.path.isdir(base):
        raise SystemExit(
            f"[FATAL] e2e 目录缺失：{E2E_REL_DIR}——扫描面无法建立，判据不作数（先核对 --root 与本仓布局）"
        )
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            if not name.endswith(".mjs") or name.endswith(".test.mjs"):
                continue
            path = os.path.join(dirpath, name)
            try:
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
            except (OSError, UnicodeDecodeError) as err:
                # 读不了就是采集面不完整，不得跳过后照常出"合计 0 处 ✅"
                raise SystemExit(f"[FATAL] 读不到 {path}：{err}——采集面不完整，判据不作数")
            if has_record_site(text):
                found.append(os.path.relpath(path, root).replace("\\", "/"))
    if len(found) < MIN_TARGET_FILES:
        raise SystemExit(
            f"[FATAL] 只扫到 {len(found)} 个含记录点的文件（<{MIN_TARGET_FILES}）——"
            "遍历或判据已坏，拒绝出报告（空集合不得读成“干净”）"
        )
    lost = [m for m in MUST_INCLUDE if not any(f.endswith(m) for f in found)]
    if lost:
        raise SystemExit(
            f"[FATAL] 采集面丢了已知记录点所在文件：{lost}——"
            "要么是遍历坏了，要么这些文件已不含记录点（用例被删空）；两种都必须先查清再谈通过"
        )
    return sorted(found)

# 1) record(..., true, ...) / recordSoft(..., true) —— 字面量真
RE_LITERAL_TRUE = re.compile(
    r"\brecord(?:Soft)?\s*\([^;]*?,\s*true\s*(?:,|\))", re.S
)
# 2) 恒真比较：count()/length/rows 与 0 的">="或"> -1"
# b228 G6 + 同类横查 F3：`0` / `-1` 后必须是比较表达式的结束，否则 `n >= 0.5`
# 会被截断成 `n >= 0` 误判成恒真。负向先行用 `[\w.]` 覆盖：小数点（0.5）、其它进制整
# 字面量（0x10 / 0b10 / 0o7）、BigInt 后缀（0n）——它们都不是"与 0 比较"的形状。
# 与 RE_SUSPECT_TAUTOLOGY 同一判据（恒真比较的 0 后不得接词字符/小数点）。
RE_GE_ZERO = re.compile(r"\b([A-Za-z_$][\w$.]*)\s*(?:>=\s*0|>\s*-1)(?![\w.])")
# 3) 异常路径算通过
RE_CATCH_TRUE_EXPR = re.compile(r"\.catch\s*\(\s*\(\s*\)\s*=>\s*true\s*\)")
RE_CATCH_BLOCK_TRUE = re.compile(r"catch\s*(?:\([^)]*\))?\s*\{[^{}]{0,200}?record(?:Soft)?\s*\([^;]{0,300}?,\s*true\s*,", re.S)
# 4) 逻辑恒真（`|| true` / `|| 任意>0`）
RE_OR_TRUE = re.compile(r"\|\|\s*true\b")
# 5) 记录名与判据无关：record(M,'X', hasAnything || count >= 0)
# b228 同类横查 F2：`>= 0.5` 里 `0\b` 因 `.` 是非词字符仍成立 ⇒ 假红。与 RE_GE_ZERO
# 同判据加 `(?![\d.])`（单一判据：恒真比较的 0 后不得接数字/小数点）。
RE_SUSPECT_TAUTOLOGY = re.compile(r"\|\|\s*[A-Za-z_$][\w$.]*\s*>=\s*0(?![\d.])")
# 6) 综合判断的"按名回读"与被回读记录脱钩（b73 轮20 实测：改名 reloadXdb 用例后，
#    功能19 的 9 项聚合只回读到 8 项 ⇒ 聚合恒判失败，而失败原因看起来像"业务没通过"）
RE_RECORD_CALL = re.compile(r"\brecord(?:Soft)?\s*\(")
RE_READOUT_CALL = re.compile(r"\breadFeatureRecord\s*\(")
# b194：check 记账族的记录点。`check(name, cond, detail)` 判据在**第二参**。
RE_CHECK_CALL = re.compile(r"\bcheck\s*\(")
RE_LABEL_CONST = re.compile(
    r"^[\t ]*(?:const|let|var)[\t ]+([A-Za-z_$][\w$]*)[\t ]*=[\t ]*(['\"`])([^'\"`]*)\2[\t ]*(?://.*)?$"
)
RE_BARE_LITERAL = re.compile(r"^(['\"`])(.*)\1$", re.S)
RE_INT = re.compile(r"^\d+$")

# 7) Playwright 专有伪类写进**浏览器原生** DOM 查询（b79 P3 同轮立案）
#    `:visible` / `:has-text` / `:text()` / `:nth-match()` / `:contains()` 只有 Playwright 的选择器
#    引擎认，`document.querySelector` 一律抛 `SyntaxError: ... is not a valid selector`
#    （Chrome 151 实测）。这类写法几乎总被 `.catch(() => '')` / `.catch(() => [])` 包住 ⇒
#    表现为"检查跑了，结果为空"，比缺检查更坏：判据与代码彻底脱钩却报绿。
#    真机代价：b79 M87「观测: 清空慢请求必须先确认」红了一条，而确认框当时确实弹着。
PW_PSEUDO = r":visible|:has-text|:text\(|:nth-match|:contains"
RE_PW_PSEUDO_IN_DOM = re.compile(
    r"(?:document\.)?(?:querySelector|querySelectorAll|closest|matches)\s*\(\s*(['\"`])[^'\"`]*(?:"
    + PW_PSEUDO
    + r")"
)

LINE_START = re.compile(r"^\s*")

# 8) "计数 >= 0 恒真"这条判据的**例外来源**（b79 订正）：
#    只有"取值不可能是负数"的计数才恒真。e2e 里正确的写法恰恰是**用 -1 当"没读到"哨兵**
#    （`count().catch(() => -1)`、`findIndex()`、`j?.total ?? -1`、`let hitRow = -1`），
#    这类 `>= 0` 是可假的判据，报成恒真就是误报——误报的代价从来不是"多一行红"，
#    而是逼人改用例去消警，判据就此与代码脱钩（同 §3.59.5 / §3.59.16）。
#    因此先按**同一文件内的赋值来源**收集"可为负"的名字，再决定报不报。
RE_DECL_START = re.compile(r"^[\t ]*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(.*)$", re.M)
# 取值可以是负数的赋值右值特征（-1 哨兵 / 找不到时返回 -1 的 API）
RE_NEG_MARKER = re.compile(
    r"findIndex\s*\(|indexOf\s*\(|\?\?\s*-1|\|\|\s*-1|catch\s*\(\s*\(\s*\)\s*=>\s*-1|:\s*-1(?![\d.])"
)
# 对象字面量里的成员哨兵：`return { status: r.status, total: Number(j?.total ?? -1) }`
RE_NEG_SOURCE_MEMBER = re.compile(
    r"\b([A-Za-z_$][\w$]*)\s*:\s*[^,\n}]*"
    r"(?:findIndex\s*\(|indexOf\s*\(|\?\?\s*-1|\|\|\s*-1|catch\s*\(\s*\(\s*\)\s*=>\s*-1)"
)


def _negative_capable_names(code_text: str) -> set[str]:
    """本文件里"取值可以是 -1"的变量名 / 对象成员名。

    声明右值必须**串起成员链续行**再看哨兵：prettier 会把
    `const before = await page.locator(sel).count().catch(() => -1)`
    折成三行（`.count()` / `.catch(() => -1)` 各自一行），只按单行判会把这类
    可假判据误报成恒真（b79 实测：格式化一次就多报两处）。
    """
    lines = code_text.split("\n")
    names: set[str] = set()
    for i, ln in enumerate(lines):
        m = RE_DECL_START.match(ln)
        if not m:
            continue
        name, rhs = m.group(1), m.group(2)
        j = i + 1
        while j < len(lines) and re.match(r"^[\t ]*\.", lines[j]):
            rhs += " " + lines[j].strip()
            ended = ";" in lines[j]
            j += 1
            if ended:
                break
        # b205 F6：code_text 已是剥注释后的代码视图（调用方用 lib.js_comment 处理原始全文，
        # 绝不能在这里二次剥——两次处理会打乱块注释状态机吞掉真哨兵行，本轮实测回归）。
        # rhs 由多行续行拼接而成，各续行本身已随全文剥过注释，无需再剥；直接判哨兵即可。
        if rhs.strip().startswith("-1") or RE_NEG_MARKER.search(rhs):
            names.add(name)
    # 成员哨兵在剥注释后的代码视图上收集（同一采集面）
    for m in RE_NEG_SOURCE_MEMBER.finditer(code_text):
        names.add(m.group(1))
    return names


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


def _regex_can_start(text: str, slash_idx: int) -> bool:
    """`/` 是否处于"正则字面量开始"位（b208 P2-2）。

    JS 与除号消歧：正则出现在表达式开始处，除号出现在值之后。取 `/` 前最近的
    非空白字符判断——是表达式开始符（`(` `,` `=` `:` `!` `?` `&` `|` `{` `;`）
    或是关键字 `return` / `case` 末尾时判为正则起始；否则（标识符/数字/`)`/`]` 等
    值尾）判为除号。文件起始（无前驱）也视为可开始。
    """
    j = slash_idx - 1
    while j >= 0 and text[j].isspace():
        j -= 1
    if j < 0:
        return True
    prev = text[j]
    if prev in "(,=:!?&|{;[+":
        return True
    # return / case / throw 等关键字：看前面是否为其结尾字母
    for kw in ("return", "case", "throw", "typeof", "instanceof", "in", "of"):
        if text[max(0, j - len(kw) + 1) : j + 1].lower() == kw and (
            j - len(kw) < 0 or not (text[j - len(kw)].isalnum() or text[j - len(kw)] == "_")
        ):
            return True
    return False


def _pos_in_string(text: str, pos: int) -> bool:
    """`pos` 处是否落在字符串/模板字面量内部（b214 候选 5；b215 扩全文）。

    `text` 是已剥注释的 **code 视图全文**（不是单行），`pos` 是全文绝对偏移。逐字符推进
    维护 quote 状态、转义 `\\` 正确跳过。用全文而非单行是 b215 的关键：JS 模板反引号可
    跨行（形如 const h = 反引号包裹的多行文本），若调用方传单行 + 行内偏移，跨行模板
    第二行行首 quote="" ⇒ 串内的 record(...,true) 示例被当判据现场假红。全文口径与 lib.js_comment 的跨行
    剥注释状态机对齐。用于过滤"字符串文本里完整写着 record/check(...,true) 示例"的文档。
    """
    quote = ""
    i = 0
    while i < pos and i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'`":
            quote = ch
        i += 1
    return bool(quote)


def _call_args(text: str, open_paren: int) -> tuple[list[str], bool]:
    """按**括号平衡**取出 `record(` 的顶层实参列表（从函数体内左括号的下标开始）。

    为什么不能用"本行 + 两行续写"的窗口配 `re.S`（旧实现）：`[^;]*?` 会跨过本调用的右括号
    摸到**下一条** record 的 `, true`，于是上一条（哪怕写的是 `, false,` 的失败分支）被误记
    一处 literal-true。工具误报的代价是把"修工具"变成"改用例"——判据就此与真实代码脱钩，
    与 §3.59.5"断言工具自身的缺陷必须自曝"同源，故此处按**实参粒度**判定第三个参数是否字面 true。

    字符串/模板串内部不参与括号与逗号计数：模板里的 `${f(x)}` 按"跳到配对反引号"处理
    （这些脚本的模板插值都是简单式，不含裸反引号）。
    b208 P2-2：正则字面量 `/.../` 里的 `,` `)` 同样不得参与参数切分——否则
    `record(1,'t', /a,b/.test(s) >= 0, 'x')` 的判据实参被切成 ' /a'，恒真断言永久假绿。
    用前驱字符判据区分"正则起始"与"除号"：正则出现在表达式开始位（`(` `,` `=` `:` `!`
    `&&` `||` `?` `return` 之后），除号出现在值之后。保守起见只在能找到同行闭合 `/`
    时跳过，宁可少跳（漏跳至多退回旧行为）不可多跳（误跳会吞真代码）。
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
        if ch == "/" and _regex_can_start(text, i):
            # 找同行闭合的未转义 '/'（字符类 [...] 内的 '/' 不算闭合）
            j = i + 1
            in_class = False
            end = -1
            while j < n and text[j] not in "\n\r":
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "[":
                    in_class = True
                elif text[j] == "]":
                    in_class = False
                elif text[j] == "/" and not in_class:
                    end = j
                    break
                j += 1
            if end > i:
                # 跳过 flag 后缀（gimsuyd 等字母）
                k = end + 1
                while k < n and text[k].isalpha():
                    k += 1
                cur.append(" " * (k - i))  # 保长度占位，避免拼出的实参错位
                i = k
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


# b248 P2：record 族存在两种真实签名——
#   `record(module, name, passed, detail)`（main/deep-e2e/a11y 等，判据位 index 2）
#   `record(name, ok/passed, detail)`（fieldperm-smoke/mlevel-verify，判据位 index 1）
# 旧实现硬编码 index 2 ⇒ 后者的 `record('M7-x', true)` 恒真断言整族逃逸（mlevel-verify
# 真树 6 处）。按 b194「判据位由函数定义事实派生，不按文件名单点补丁」的哲学，这里从
# `function record(形参…)` 的形参名派生判据位：第二参是判定名（passed/ok/cond/…）⇒ 1，
# 否则维持 2。新签名/改名自动适配，无需再补名单。
_JUDGE_PARAM_NAMES = {"passed", "ok", "cond", "result", "success"}
_RE_RECORD_DEF = re.compile(r"\bfunction\s+(record(?:Soft|Skip)?)\s*\(")


def _judge_arg_indices(code_text: str) -> dict[str, int]:
    """按函数定义派生各 record 族函数的判据实参位（0-based）。"""
    out: dict[str, int] = {}
    for m in _RE_RECORD_DEF.finditer(code_text):
        op = code_text.index("(", m.start(1))
        params, ok = _call_args(code_text, op)
        if not ok or len(params) < 2:
            continue
        # 第二参名去掉默认值（如 `passed = false` → `passed`）
        second = params[1].strip().split("=", 1)[0].strip()
        if second.lower() in _JUDGE_PARAM_NAMES:
            out[m.group(1)] = 1
    return out


def _literal_true_arg(text: str, open_paren: int, judge_index: int = 2) -> bool:
    """record/recordSoft 的**判据位实参**是否为字面 `true`（判据位置按定义派生）。"""
    args, ok = _call_args(text, open_paren)
    if not ok or len(args) <= judge_index:
        return False
    return args[judge_index].strip() == "true"


def _skip_fake_200(text: str, open_paren: int) -> bool:
    """b187：recordSkip 的**第四参 apiOk** 是否为字面 `true`。

    recordSkip 的契约是 `apiOk=null` 表示"本分支确无 API 可兜底"。传字面 `true` 会在
    明细里打印"兜底 API=200 ✓"——一次从未发出的请求被写成通过证据（SKIP 冒充 PASS）。
    `record(?:Soft)?` 正则打不中 `recordSkip`（后者 `record` 后紧跟 `Skip`），且判据位
    在第四参而非第三参，两处叠加使这类伪证过去对 assertscan 完全隐身。
    """
    args, ok = _call_args(text, open_paren)
    if not ok or len(args) < 4:
        return False
    return args[3].strip() == "true"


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
    # 先收集"可为负"的名字（判据的例外来源），注释不得参与——否则行尾注释 `// findIndex()`
    # 能给变量开后门让恒真断言永久逃逸（b205 F6）。用 lib.js_comment 对**原始全文**一次剥注释：
    # 它保行结构、纯注释行变空行、行尾注释截断、字符串内 // 不误伤。绝不能再叠加旧的
    # "按行过滤 // 与 * 开头"——两次处理会打乱块注释状态机，把真哨兵行一起吞掉（本轮实测回归）。
    code_only = strip_js_comments_keep_lines(text)
    neg_names = _negative_capable_names(code_only)
    # b213 F6 补齐：code_only 此前**只**喂给 neg_names，其余判据仍打原始 text ⇒
    # 注释能造假绿（`true /* keep */`）也能造假红（`// ... || true`、块注释里的 record）。
    # 判据一律走 code 视图（保行结构，行号与原始 lines 对齐）；报告 snippet 仍取原文。
    code_lines = code_only.split("\n")
    # strip_js_comments_keep_lines 用 splitlines() 重建，末尾 \n 不产生空元素；
    # 这里按原始 lines 数补齐，保证两者行号严格一一对应（否则末尾行 i 会越界）。
    while len(code_lines) < len(lines):
        code_lines.append("")
    code_text = code_only

    # 字面量 true：每行可能有**多处** record 调用（prettier 未拆行时合法，如
    # `if(x) record(1,...,true); else record(2,...,true)`）。旧实现每行只 re.search 一次且
    # recordSkip 优先，行内第一处之后的调用全逃逸（b188）。改为 finditer 逐处按各自偏移解析。
    CALL_RE = re.compile(r"\brecord(?:Soft|Skip)?\s*\(")
    # b248：判据位按本文件的 record 函数定义派生（两参签名 index 1 / 四参签名 index 2）
    judge_idx = _judge_arg_indices(code_text)
    for i in range(1, len(lines) + 1):
        stripped = code_lines[i - 1].strip()
        # 纯注释行一律跳过（双保险）：code 视图里未闭合的跨行模板串可能让文档注释行
        # 以字符串身份残留（b213 真树 deep-e2e.mjs 5 处即此形态），它们不是判据现场。
        if stripped.startswith("//") or stripped.startswith("*"):
            continue
        if not CALL_RE.search(code_lines[i - 1]):
            continue
        if RE_OR_TRUE.search(stripped):
            findings.append({"kind": "or-true", "file": path.replace(os.sep, "/"), "line": i,
                             "text": _snippet(lines, i), "note": ""})
        if RE_SUSPECT_TAUTOLOGY.search(stripped):
            findings.append({"kind": "or-ge-zero", "file": path.replace(os.sep, "/"), "line": i,
                             "text": _snippet(lines, i), "note": ""})
        line_base = sum(len(x) + 1 for x in code_lines[: i - 1])
        for hit in CALL_RE.finditer(code_lines[i - 1]):
            # b214：字符串文本里完整写着的 record(...,true) 是文档，不是判据现场（假红）。
            # b215：须用**全文 + 绝对偏移**判——JS 模板反引号可跨行，逐行重起 quote 状态时
            # 跨行模板第二行必判"不在串内"⇒ 文档里的 record(...,true) 被当判据现场假红。
            if _pos_in_string(code_text, line_base + hit.start()):
                continue
            is_skip = hit.group(0).startswith("recordSkip")
            offset = line_base + hit.start()
            open_paren = code_text.index("(", offset)
            if is_skip:
                if _skip_fake_200(code_text, open_paren):
                    findings.append({"kind": "skip-fake-200", "file": path.replace(os.sep, "/"),
                                     "line": i, "text": _snippet(lines, i), "note": ""})
                continue  # recordSkip 第三参是 reason，不走 record 判据
            # b248：record 族判据位由本文件函数定义派生（两参签名 1 / 四参签名 2）
            fname = re.match(r"\b(record(?:Soft|Skip)?)", hit.group(0)).group(1)
            ji = judge_idx.get(fname, 2)
            if _literal_true_arg(code_text, open_paren, ji):
                findings.append({"kind": "literal-true", "file": path.replace(os.sep, "/"),
                                 "line": i, "text": _snippet(lines, i), "note": f"{fname} 第{ji+1}参"})
            # 恒真比较只按**判定实参**判（b79 订正）：detail 参数里 `rowCount >= 0 ? ', rows=' : ''`
            # 是显示三元（rowCount 用 -1 表示"读取失败"，本身可假），报成恒真会逼人改用例消警。
            args_ge, ok_ge = _call_args(code_text, open_paren)
            judge_ge = (
                args_ge[ji]
                if ok_ge and len(args_ge) > ji
                else stripped
            )
            for m2 in RE_GE_ZERO.finditer(judge_ge):
                name = m2.group(1)
                leaf = name.rsplit(".", 1)[-1]
                if name in neg_names or leaf in neg_names:
                    continue
                findings.append({"kind": "ge-zero", "file": path.replace(os.sep, "/"),
                                 "line": i, "text": _snippet(lines, i), "note": m2.group(1)})
                break

    # b194：check 记账族（第二参是判据）。真树三文件当前 0 处违规；这里把判据补上，
    # 否则这三年一旦有人写 check('x', foo || true) 会永久逃过本门禁。
    for i in range(1, len(lines) + 1):
        stripped = code_lines[i - 1].strip()
        if stripped.startswith("//") or stripped.startswith("*"):
            continue
        if not RE_CHECK_CALL.search(code_lines[i - 1]):
            continue
        line_base = sum(len(x) + 1 for x in code_lines[: i - 1])
        for hit in RE_CHECK_CALL.finditer(code_lines[i - 1]):
            # b214：字符串文本里的 check(...,true) 示例是文档，不是判据现场（假红）。
            # b215：同 record 族，改全文 + 绝对偏移以覆盖跨行模板（见 record 调用点注释）。
            if _pos_in_string(code_text, line_base + hit.start()):
                continue
            # 跳过 `function check(` / `const check =(` 定义：实参是形参，不是判据现场
            prefix = code_lines[i - 1][: hit.start()]
            if re.search(r"\bfunction\s+$|\b(?:const|let|var)\s+$", prefix):
                continue
            open_paren = code_text.index("(", line_base + hit.start())
            args, ok = _call_args(code_text, open_paren)
            if not ok or len(args) < 2:
                continue
            judge = args[1].strip()
            # 第二参字面 true
            if judge == "true":
                findings.append({"kind": "literal-true", "file": path.replace(os.sep, "/"),
                                 "line": i, "text": _snippet(lines, i), "note": "check 第二参"})
                continue
            # 第二参 || true / >= 0（复用既有正则，作用于判据位而非整行）
            if RE_OR_TRUE.search(judge):
                findings.append({"kind": "or-true", "file": path.replace(os.sep, "/"),
                                 "line": i, "text": _snippet(lines, i), "note": "check 第二参"})
                continue
            ge = RE_GE_ZERO.search(judge)
            if ge:
                name = ge.group(1)
                leaf = name.rsplit(".", 1)[-1]
                if name not in neg_names and leaf not in neg_names:
                    findings.append({"kind": "ge-zero", "file": path.replace(os.sep, "/"),
                                     "line": i, "text": _snippet(lines, i), "note": ge.group(1)})

    for m3 in RE_CATCH_TRUE_EXPR.finditer(code_text):
        ln = _line_of(code_text, m3.start())
        # code 视图里注释已被剥成空串，finditer 不再命中文档引用；保留 _is_comment 作双保险。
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
    for m4 in RE_CATCH_BLOCK_TRUE.finditer(code_text):
        ln = _line_of(code_text, m4.start())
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

    # Playwright 专有伪类出现在原生 DOM 查询里 ⇒ 运行时必抛 SyntaxError
    for m5 in RE_PW_PSEUDO_IN_DOM.finditer(code_text):
        ln = _line_of(code_text, m5.start())
        if _is_comment(lines, ln):
            continue
        findings.append(
            {
                "kind": "pw-pseudo-in-dom",
                "file": path.replace(os.sep, "/"),
                "line": ln,
                "text": _snippet(lines, ln),
                "note": "原生 querySelector 不认 Playwright 伪类，必抛 SyntaxError",
            }
        )

    # 去重（同类同行只留一条）
    uniq: dict[tuple, dict] = {}
    for f in findings + _readout_scan(code_text, path, lines):
        uniq.setdefault((f["kind"], f["file"], f["line"]), f)
    findings = sorted(uniq.values(), key=lambda x: (x["file"], x["line"]))

    by_kind: dict[str, int] = {}
    for f in findings:
        by_kind[f["kind"]] = by_kind.get(f["kind"], 0) + 1
    return {"path": path.replace(os.sep, "/"), "total": len(findings), "by_kind": by_kind, "findings": findings}


#: --strict 不可证伪判定覆盖的 kind。b195：pw-pseudo-in-dom（在 DOM querySelector 里用
#: Playwright 伪类 `:visible` 等，永远不会匹配 = 恒失败断言）此前能产出却不在 bad 元组，
#: 即使写进夹具 selftest 也不进 strict 判据面——把它纳入，与 literal-true 等同一零容忍口径。
STRICT_BAD_KINDS = (
    "literal-true", "ge-zero", "catch-true", "catch-records-true", "or-true",
    "or-ge-zero", "readout-orphan", "skip-fake-200", "pw-pseudo-in-dom",
)


def normalize_surface_path(path: str) -> str:
    """把快照里的文件路径归一到可移植的 `stepby-vue/tests/e2e/...` 尾巴。

    历史 baseline 用 `--root .` 生成 ⇒ 键形如 `./stepby-vue/tests/e2e/main.mjs`；
    新脚本由位置反推 root（绝对路径）⇒ 键形如 `D:/repo/stepby-vue/tests/e2e/main.mjs`。
    两种形状指向同一文件，判据必须认得出来，否则"文件仍在面里"会被前缀差异误报成消失。
    锚点取 E2E_REL_DIR：它右边的尾巴才是文件的身份，左边的盘符/相对前缀都不算。
    """
    p = path.replace("\\", "/")
    anchor = E2E_REL_DIR + "/"
    idx = p.find(anchor)
    return p[idx:] if idx >= 0 else p.lstrip("./")


def baseline_problems(
    base: dict,
    cur_kinds: dict[str, int],
    cur_total: int,
    cur_files: set[str] | None = None,
) -> list[str]:
    """基线棘轮对账：total 或**任一 kind**上升都判红；baseline 登记的记账文件消失也判红。

    b195：旧实现只比 `total`，于是"一处受管控恒真被修掉（literal-true -1）+ 同时新增
    一处 pw-pseudo-in-dom（+1）"能让 total 不变 ⇒ delta=0 假绿；再叠加该 kind 不在
    strict bad 元组，双重漏检。逐 kind 对账让"用一种坏换另一种坏"同样被钉住——与
    by_kind 字段存在的初衷（分类可解释）一致，不比 total 只是少做了一步。
    基线缺 by_kind 字段的老快照：退化为只比 total（不虚构逐类归零抬高门槛）。

    b198：`files` 段此前是**死数据**——生成后从不被判据读取。于是删掉一个含记录点的
    记账文件（连带它内部的恒真断言一起消失）能把 total 洗低、门禁照常绿，等于"用删文件
    绕过棘轮"。激活为**登记型**判据：baseline 登记的每个文件必须仍在当前采集面。只判
    "登记文件消失"，不判"文件数下降/新增"（b194 扩面 14→23 是合法演进，硬卡数量会假红）；
    新增文件自然由 total/by_kind 棘轮与 strict 面约束。cur_files=None 时跳过这一维
    （保留旧调用签名，老快照无 files 段亦不虚构判据）。
    """
    problems: list[str] = []
    delta = cur_total - int(base.get("total", 0))
    if delta > 0:
        problems.append(
            f"恒真断言总数上升（基线 {base.get('total')} → 当前 {cur_total}，+{delta}）"
        )
    base_kinds = base.get("by_kind")
    if isinstance(base_kinds, dict):
        for kind, cur_n in sorted(cur_kinds.items()):
            base_n = int(base_kinds.get(kind, 0))
            if cur_n > base_n:
                problems.append(
                    f"[{kind}] 分类数量上升（基线 {base_n} → 当前 {cur_n}）"
                )
    base_files = base.get("files")
    if isinstance(base_files, dict) and cur_files is not None:
        cur_norm = {normalize_surface_path(p) for p in cur_files}
        lost = sorted(
            normalize_surface_path(p)
            for p in base_files
            if normalize_surface_path(p) not in cur_norm
        )
        if lost:
            problems.append(
                f"基线登记的记账文件已从采集面消失 {lost}——"
                "删文件会把其内恒真断言一起洗掉（绕过棘轮），须查清是误删还是判定退化"
            )
    return problems


def strict_bad_count(kinds: dict[str, int]) -> int:
    """--strict 的不可证伪计数：单一事实源，main 与 selftest 共用（b195）。"""
    return sum(kinds.get(k, 0) for k in STRICT_BAD_KINDS)


def surface_selftest() -> list:
    """`default_targets()` 的采集面双向自检（合成临时树，不碰真实仓）。

    为什么必须有这一组：`default_targets` 现在是"递归 + 按事实过滤"，它坏掉的形态
    不是报错而是**少收文件**（遍历条件写错、正则漏一种调用名、目录名进了 SKIP_DIRS），
    少收之后的报告照样打"合计 0 处 ✅"。同 §测试门禁 ⑥"反脆弱用例必须配正控"、
    ②"判据源缺失必须响亮失败"。
    """
    out: list[str] = []
    rec = "record(1, 'x', ok)\n"
    noRec = "const helper = 1\n"  # 无记录点的工具文件：不得进面
    with tempfile.TemporaryDirectory(prefix="assertscan-") as tmp:
        base = os.path.join(tmp, *E2E_REL_DIR.split("/"))
        files = {
            "main.mjs": rec,
            "deep-e2e.mjs": rec,
            "modules/actionBreadth.mjs": rec,
            "modules/writeEndpointBreadth.mjs": rec,
            "e2e/run/runner.mjs": rec,  # 嵌套 harness（真实树里确实有这一层）
            # 关键一条：用例迁到**任何没在清单里出现过的目录**也必须照样进面
            "nested/newHome.mjs": rec,
            "tool.mjs": noRec,
            "_tmp/probe.mjs": rec,  # 临时/探针目录：不进面
            "unit.test.mjs": rec,  # 单测：不进面
            "screenshots/shot.mjs": rec,  # 产物目录：不进面
        }
        for rel, body in files.items():
            p = os.path.join(base, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(body)
        got = default_targets(tmp)
        want = sorted(
            f"{E2E_REL_DIR}/{r}" for r, b in files.items() if b == rec and not r.startswith(("_tmp/", "screenshots/")) and not r.endswith(".test.mjs")
        )
        if got != want:
            out.append(f"采集面双向：期望 {want}，实得 {got}")

    # 三条"必须响亮失败"的反脆弱面（每条都只期望抛 SystemExit，另配一条正控证明不是"一律抛"）
    def expect_fatal(build, needle, label):
        with tempfile.TemporaryDirectory(prefix="assertscan-") as t2:
            build(os.path.join(t2, *E2E_REL_DIR.split("/")), t2)
            try:
                default_targets(t2)
                out.append(f"采集面 {label}：应当拒绝却照常出报告")
            except SystemExit as err:
                if needle not in str(err):
                    out.append(f"采集面 {label}：拒绝理由没指向根因，实得 {err}")

    def build_thin(base, _root):
        os.makedirs(base, exist_ok=True)
        for n in ("main.mjs", "deep-e2e.mjs"):
            with open(os.path.join(base, n), "w", encoding="utf-8") as fh:
                fh.write(rec)

    def build_missing_e2e(_base, root):
        os.makedirs(os.path.join(root, "elsewhere"), exist_ok=True)

    def build_lost_entry(base, _root):
        os.makedirs(os.path.join(base, "d1"), exist_ok=True)
        for n in ("main.mjs", "deep-e2e.mjs"):
            with open(os.path.join(base, n), "w", encoding="utf-8") as fh:
                fh.write(rec)
        for n in ("a.mjs", "b.mjs", "c.mjs", "d.mjs"):
            with open(os.path.join(base, "d1", n), "w", encoding="utf-8") as fh:
                fh.write(rec)

    expect_fatal(build_thin, "只扫到", "下限（遍历坏不得读成“没有恒真断言”）")
    expect_fatal(build_missing_e2e, "e2e 目录缺失", "目录缺失")
    expect_fatal(build_lost_entry, "采集面丢了", "已知记录点文件消失")
    return out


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
            # —— b79 第 6 类：Playwright 伪类写进原生 DOM 查询 ——
            "await page.locator('.el-message-box:visible button').count()",  # Playwright 选择器：合法，不得报
            "const t = document.querySelector('.el-message-box:visible')",  # 必抛 SyntaxError：必须报
            "const cls = el.closest('.el-dialog:visible')",  # closest 同判据：必须报
            "// document.querySelector('.x:visible') 只是注释里的反例",  # 注释：不得报
            "const n = document.querySelectorAll('.el-message-box').length",  # 裸类名（正确写法）：不得报
            "record(12, 'z', rows.length >= 0, 'x')",  # 判定实参里的恒真比较：必须报
            "record(13, 'w', listOk, `HTTP ${s}${rowCount >= 0 ? `, rows=${rowCount}` : ''}`)",  # detail 显示三元：不得报
            "const cnt14 = await page.locator('a').count()",  # 无哨兵：取值不可能为负
            "record(14, 'q', cnt14 >= 0, 'x')",  # 真恒真：必须报
            "const idx15 = texts.findIndex((x) => x)",
            "record(15, 'r', idx15 >= 0, 'x')",  # findIndex 可为 -1 ⇒ 可假，不得报
            "const c16 = await x.count().catch(() => -1)",
            "record(16, 's', c16 >= 0, 'x')",  # 读取失败落 -1 ⇒ 可假，不得报
            "const o17 = { total: Number(j?.total ?? -1) }",
            "record(17, 't', o17.total >= 0, 'x')",  # 对象成员带哨兵 ⇒ 不得报
            "let hit18 = -1",
            "record(18, 'u', hit18 >= 0, 'x')",  # 哨兵初始化 ⇒ 不得报
            "    const c19 = await y.count().catch(() => -1)",  # **缩进**声明（真实脚本都在函数体里）
            "  record(19, 'v', c19 >= 0, 'x')",  # 同上：不得因缩进漏判例外
            "const c20 = await page",  # prettier 折行的成员链……
            "  .locator('.x')",
            "  .count()",
            "  .catch(() => -1)",  # ……哨兵在第四行，仍须认得
            "record(20, 'w', c20 >= 0, 'x')",  # 不得报（可假判据）
            # —— b187：recordSkip 第四参 apiOk 字面 true = 伪造兜底 200 ——
            "recordSkip(30, 'no data', '环境无数据行', true)",  # 必报 skip-fake-200
            "recordSkip(31, 'no data', '环境无数据行', null)",  # not报：b110 明示"无 API"口径
            "recordSkip(32, 'no data', '环境无数据行', apiOk)",  # not报：变量判据，可假
            "recordSkip(33, 'no data', 'reason 里 recordSkip(x,true) 是文档引用', null)",  # not报：注释在字符串里
            "// recordSkip(34, 'doc', 'x', true) 注释里的反例：不得报",  # not报：注释行
            # —— b188：同一行多处调用，第二处也必须被判（旧 finditer 缺失时只查第一处）——
            "if (x) record(35, 'a', true); else record(36, 'b', true)",  # 两处都 literal-true
            "recordSkip(37, 'a', '无数据', null); recordSkip(38, 'b', '无数据', true)",  # 第二处 skip-fake-200
            # —— b214：整条 record 调用写在字符串里是文档，不是判据现场（假红）——
            'const doc40 = "示例 record(1,\'x\',true) 仅用于说明"',  # not报：双引号
            "const doc41 = '示例 record(1,\"x\",true) 仅用于说明'",  # not报：单引号
            "const doc42 = `示例 record(1,'x',true) 仅用于说明`",  # not报：模板串
            "",
        ]
    )
    rep = scan_text(text, "<synthetic>")
    lt_lines = sorted(f["line"] for f in rep["findings"] if f["kind"] == "literal-true")
    # 1-based：2=`record(1,'b',true)`、4=模板含括号的真恒真、6=跨行 recordSoft 的第三参 true；
    # 1（失败分支 false + 模板）、3（变量判据）、5（缩进变量判据）、11（注释里的文档引用）都不得报
    # b188：55（同行两处 record(...,true)，旧单行单次 search 漏掉整行）必须报
    expect_lt = [2, 4, 6, 55]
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
    # Playwright 伪类：27（querySelector）、28（closest）必须报；
    # 26（page.locator 合法用法）、29（注释）、30（裸类名正确写法）都不得报
    pw_lines = sorted(f["line"] for f in rep["findings"] if f["kind"] == "pw-pseudo-in-dom")
    if pw_lines != [27, 28]:
        problems.append(f"pw-pseudo-in-dom 命中行应为 [27, 28]，实得 {pw_lines}")
    # 恒真比较按实参粒度判：31（判定实参 `rows.length >= 0`）必须报；
    # 32（detail 模板里的显示三元）不得报——误报会逼人改用例消警
    # 恒真比较按实参粒度 + 赋值来源判：31（`rows.length`）、34（`count()` 无哨兵）必须报；
    # 32（detail 显示三元）、36（findIndex）、38（catch(() => -1)）、40（成员带 ?? -1）、
    # 42（= -1 初始化）都是**可假**判据，报出去就是误报——误报会逼人改用例消警
    ge_lines = sorted(f["line"] for f in rep["findings"] if f["kind"] == "ge-zero")
    if ge_lines != [31, 34]:
        problems.append(f"ge-zero 命中行应为 [31, 34]，实得 {ge_lines}")
    # b187：recordSkip 第四参字面 true = 伪证兜底 200；50 必报，
    # 51（null=无 API）、52（变量可假）、53（字符串里提到）、54（注释行）都不得报
    skip_lines = sorted(f["line"] for f in rep["findings"] if f["kind"] == "skip-fake-200")
    # 56（同行第二处 recordSkip(...,true)，旧 m_skip 取第一处 null 后整行漏检）必须报
    if skip_lines != [50, 56]:
        problems.append(f"skip-fake-200 命中行应为 [50, 56]，实得 {skip_lines}")

    # —— b194 check 记账族：判据第二参 + 采集面双管，防止换一个记账名就永久隐身 ——
    check_text = "\n".join([
        "function check(name, cond, detail = '') { if (cond) passCount += 1 }",  # 定义行：不得报（真树实际写法 += 1，不是 ++）
        "check('a', ok)",  # 变量判据：不得报
        "check('b', true)",  # 字面 true：必报（第 2 行）
        "check('c', foo || true)",  # 或真：必报（第 3 行）
        "check('d', rows.length >= 0)",  # 恒真比较：必报（第 4 行）
        "check('e', cond, 'detail >= 0')",  # detail 里的比较不算判据：不得报
    ])
    chk = scan_text(check_text, "<check-synth>")
    chk_true = sorted(f["line"] for f in chk["findings"] if f["kind"] == "literal-true")
    chk_or = sorted(f["line"] for f in chk["findings"] if f["kind"] == "or-true")
    chk_ge = sorted(f["line"] for f in chk["findings"] if f["kind"] == "ge-zero")
    if chk_true != [3]:
        problems.append(f"check 字面 true 命中行应为 [3]，实得 {chk_true}")
    if chk_or != [4]:
        problems.append(f"check 或真命中行应为 [4]，实得 {chk_or}")
    if chk_ge != [5]:
        problems.append(f"check 恒真比较命中行应为 [5]，实得 {chk_ge}")
    # 采集面：记账式 check 文件必须进面，普通 check helper 不得进面
    if not has_record_site("function check(name, cond) { passCount += 1 }"):
        problems.append("记账式 check 文件未被识别为断言面（采集面漏 check 族）")
    if has_record_site("function check(x) { return x }"):
        problems.append("普通 check helper 被误当断言面（采集面过宽）")

    # —— b248：record 两参签名（name, passed, detail）判据位在第二参，由定义派生 ——
    # mlevel-verify.mjs 真树 6 处 record('M7-x', true) 因旧实现硬编码第三参而整族逃逸。
    two_arg_text = "\n".join([
        "function record(name, passed, detail = '') { results.push({ name, passed }) }",  # 定义：不报
        "record('a', ok, 'detail')",  # 变量判据：不报
        "record('b', true)",  # 字面 true 在第二参：必报（第 2 行）
        "record('c', rows.length >= 0)",  # 恒真比较在第二参：必报 ge-zero（第 3 行）
        "record('d', passed, 'detail >= 0')",  # detail 里比较不算判据：不报
    ])
    two_arg = scan_text(two_arg_text, "<two-arg-record-synth>")
    ta_true = sorted(f["line"] for f in two_arg["findings"] if f["kind"] == "literal-true")
    ta_ge = sorted(f["line"] for f in two_arg["findings"] if f["kind"] == "ge-zero")
    if ta_true != [3]:
        problems.append(f"两参 record 字面 true 命中行应为 [3]，实得 {ta_true}（判据位派生失效）")
    if ta_ge != [4]:
        problems.append(f"两参 record 恒真比较命中行应为 [4]，实得 {ta_ge}")

    # —— b215：跨行模板里的示例 record/check 是文档，不是判据现场（假红）——
    # 逐行重起 quote 状态时，模板第二行行首必判"不在串内" ⇒ 文档里的 record(...,true)
    # 被当 literal-true 假红；全文 + 绝对偏移的 _pos_in_string 才能正确识别跨行串。
    multi_text = "\n".join([
        "const help = `",  # 第 1 行：模板起
        "用法: record(1,'x',true,'y') 表示强制通过",  # 第 2 行：串内 document，不得报
        "用法: check('doc', true) 仅示例",  # 第 3 行：串内 check 文档，不得报
        "`;",  # 第 4 行：模板闭合
        "record(2, 'real', true, 'x')",  # 第 5 行：真判据现场，必须报
    ])
    multi = scan_text(multi_text, "<multi-template-synth>")
    multi_lt = sorted(f["line"] for f in multi["findings"] if f["kind"] == "literal-true")
    if multi_lt != [5]:
        problems.append(f"跨行模板后的字面 true 命中行应为 [5]，实得 {multi_lt}"
                        "（跨行模板内的 document 被误判或真判据被漏判）")

    # —— b195 基线逐 kind 对账 + strict 面：防"用一种坏换另一种坏"的双重假绿 ——
    # total 不变但 kind 结构恶化（literal-true 修掉 1、pw-pseudo-in-dom 新增 1）也必须红。
    swap_base = {"total": 1, "by_kind": {"literal-true": 1}}
    swap_problems = baseline_problems(swap_base, {"pw-pseudo-in-dom": 1}, 1)
    if not any("pw-pseudo-in-dom" in p for p in swap_problems):
        problems.append("基线对账只比 total：kind 结构恶化（total 不变）未判红")
    # 正控：完全清零不得红；同 kind 下降不得红
    if baseline_problems({"total": 2, "by_kind": {"literal-true": 2}}, {}, 0):
        problems.append("基线全清零被误判红（棘轮只允许上升判红）")
    if baseline_problems({"total": 2, "by_kind": {"literal-true": 2}},
                         {"literal-true": 1}, 1):
        problems.append("同 kind 下降被误判红")

    # —— b198 登记型 files 对账：baseline 登记的记账文件消失必须判红 ——
    rel_a = f"{E2E_REL_DIR}/main.mjs"
    rel_b = f"{E2E_REL_DIR}/deep-e2e.mjs"
    # 老快照形状（./ 前缀）与新快照形状（绝对路径尾巴）都必须归一到同一身份
    reg_base = {
        "total": 0,
        "files": {
            "./" + rel_a: {"total": 0, "by_kind": {}},
            "D:/any/repo/" + rel_b: {"total": 0, "by_kind": {}},
        },
    }
    # 负控 1：登记文件被删（当前面缺 a）⇒ 判红且点名
    lost = baseline_problems(reg_base, {}, 0, {rel_b})
    if not any(rel_a in p and "消失" in p for p in lost):
        problems.append(f"登记文件消失未判红（删文件绕过棘轮）：{lost}")
    # 负控 2：两文件都在（含两种路径形状）⇒ 不得红（归一化正确）
    if baseline_problems(reg_base, {}, 0, {rel_a, rel_b}):
        problems.append("登记文件都在（相对/绝对两种形状）被误判红——路径归一化坏了")
    # 正控 1：新增文件（当前面多一个）不得红（b194 扩面 14→23 是合法演进）
    if baseline_problems(reg_base, {}, 0, {rel_a, rel_b, f"{E2E_REL_DIR}/new.mjs"}):
        problems.append("新增记账文件被误判红（登记型只禁删、不禁增）")
    # 正控 2：cur_files=None（老调用/无 files 段）时跳过这一维，不虚构判据
    if baseline_problems(reg_base, {}, 0, None):
        problems.append("cur_files=None 时不应做文件登记对账，却判红了")
    # strict 面必须含 pw-pseudo-in-dom：单一事实源两条腿都覆盖
    if strict_bad_count({"pw-pseudo-in-dom": 3}) != 3:
        problems.append("pw-pseudo-in-dom 未纳入 --strict bad 面（strict_bad_count 漏计）")
    if strict_bad_count({"literal-true": 2, "pw-pseudo-in-dom": 1}) != 3:
        problems.append("strict_bad_count 混合计数错误")

    # —— b205 F6：行尾注释不得给"可为负"例外集开后门 ——
    # 三种注释形态（findIndex / indexOf / default:-1）各配一条恒真断言，都必须报 ge-zero；
    # 正控 1：无注释的同形代码也必须报（防止"一律不报"的假修）；
    # 正控 2：真哨兵（findIndex 在**代码**里）即便带行尾注释仍须豁免，防止"一律报"的反向假修。
    f6_cases: list[tuple[str, str, int]] = [
        ("行尾 findIndex 注释", "const n = 3; // locate via findIndex()\nrecord(1,'t', n >= 0, 'x')", 1),
        ("行尾 indexOf 注释", "const n = 3; // see indexOf()\nrecord(1,'t', n >= 0, 'x')", 1),
        ("行尾 default:-1 注释", "const n = 3; // default: -1 fallback\nrecord(1,'t', n >= 0, 'x')", 1),
        ("无注释正控", "const n = 3;\nrecord(1,'t', n >= 0, 'x')", 1),
        ("真哨兵带注释仍豁免", "const n = texts.findIndex((x) => x) // scan\nrecord(1,'t', n >= 0, 'x')", 0),
        ("跨行块注释里 findIndex", "const n = 3; /* findIndex\n still comment */\nrecord(1,'t', n >= 0, 'x')", 1),
        # b208 P2-2：正则字面量里的 ,/) 曾把判据实参切碎，让恒真断言永久假绿。
        ("正则实参含逗号不得切碎判据",
         "record(1,'t', /a,b/.test(s) && count >= 0, 'x')", 1),
        ("正则实参含右括号不得切碎判据",
         "record(2,'t', /a)b/.test(s) && count >= 0, 'x')", 1),
        # 反向正控：除号 / 不得被误当正则起始吞掉真代码（否则 count>=0 判据消失）。
        ("除号表达式不得误当正则跳过",
         "record(3,'t', total / count >= 0, 'x')", 1),
        # b228 同类横查 F3：`0.5` / `0x10` / `0n` 后接词字符/小数点，不是"与 0 比较"，
        # 旧 `0\b` / `(?![\d.])` 会把它们截断成恒真 ⇒ 假红。must not report。
        ("小数比较不得截成恒真",
         "record(4,'t', rate >= 0.5, 'x')", 0),
        ("十六进制整数字面量不得截成恒真",
         "record(5,'t', mask >= 0x10, 'x')", 0),
        ("BigInt 字面量不得截成恒真",
         "record(6,'t', big >= 0n, 'x')", 0),
        ("正控：与 0 比较仍须报（防一律洗白）",
         "record(7,'t', rows.length >= 0, 'x')", 1),
        ("正控：与 -1 比较仍须报",
         "record(8,'t', idx > -1, 'x')", 1),
    ]
    for label, src, want in f6_cases:
        got = sum(1 for f in scan_text(src, "<f6-synth>")["findings"] if f["kind"] == "ge-zero")
        if got != want:
            problems.append(f"F6/F1/b208/b228 夹具「{label}」：ge-zero 应为 {want}，实得 {got}")

    # —— b228 同类横查 F2：RE_SUSPECT_TAUTOLOGY 的 `|| x >= 0` 同样不得被 `>= 0.5` 假红 ——
    f2_cases: list[tuple[str, str, int]] = [
        ("or-ge-zero 小数不得误报", "record(1,'t', hasAny || rate >= 0.5, 'x')", 0),
        ("or-ge-zero 正控仍须报", "record(2,'t', hasAny || count >= 0, 'x')", 1),
    ]
    for label, src, want in f2_cases:
        got = sum(
            1 for f in scan_text(src, "<f2-synth>")["findings"] if f["kind"] == "or-ge-zero"
        )
        if got != want:
            problems.append(f"b228 F2 夹具「{label}」：or-ge-zero 应为 {want}，实得 {got}")

    # —— 采集面自证（b83）：面必须跟着**事实**（有没有记录点）走，不跟着名字/目录走。
    # 只判"报告里 0 处"是不够的：面掉了一个目录时报告同样是 0 处，且比红更难看红。
    problems += surface_selftest()

    if problems:
        for p in problems:
            print(f"❌ 扫描器自检失败：{p}")
        return 1
    print(f"SYNTH_OK：literal-true {len(lt_lines)} 处 / catch-true {len(catch_lines)} 处 / "
          f"readout-orphan {len(orphan_lines)} 处 / readout-dynamic {len(dynamic_lines)} 处 / "
          f"pw-pseudo-in-dom {len(pw_lines)} 处 / ge-zero {len(ge_lines)} 处 / "
          f"skip-fake-200 {len(skip_lines)} 处，"
          "注释行、失败分支、跨行写入、常量绑定、detail 显示三元、Playwright 合法用法与 recordSkip(null) 均未误报")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="e2e 断言质量扫描（恒真/异常即通过）")
    # 缺省仓根由**脚本位置**反推（本文件在 <root>/scripts/ 下），不得取 CWD：
    # 取 CWD 时同一个判据从子目录跑就看不见目标面，而"看不见"很容易被读成"没问题"
    # （AGENTS 门禁表前言 ②）。显式 --root 仍然优先。
    ap.add_argument(
        "--root",
        default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        help="仓库根（默认由脚本位置反推：<root>/scripts/ 的上一层）",
    )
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

    targets = args.targets or default_targets(args.root)
    # 文件数由脚本自己打印，文档不抄数（抄一次就漂移一次）——扫描面不完整时，
    # "合计 0 处 ✅"读起来和"扫了 8 个文件 0 处"一模一样。
    # `--json` 时横幅改走 stderr：基线快照是 `… --json > scripts/e2e-assertion-baseline.json`
    # 重定向出来的，stdout 里多一行正文就等于把快照写成坏 JSON（棘轮的下一次刷新会当场红）。
    banner = sys.stderr if args.json else sys.stdout
    if args.targets:
        print(f"扫描面：{len(targets)} 个文件（--targets 显式指定，绕过“由事实派生”的采集面）", file=banner)
    else:
        print(f"扫描面：{len(targets)} 个含记录点的 .mjs（递归 {E2E_REL_DIR}，"
              f"跳过 {sorted(SKIP_DIRS)} / *.test.mjs）", file=banner)
    reports = []
    report_paths: list[tuple[str, dict]] = []
    missing = []
    for t in targets:
        p = os.path.join(args.root, t)
        if not os.path.isfile(p):
            missing.append(t)
            continue
        reports.append(scan_file(p))
        report_paths.append((p, reports[-1]))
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

    # b198：快照 keys 用**相对 root 的正斜杠路径**（与 default_targets 同形状），
    # 不再把生成机器的绝对路径（D:/...）写进基线——否则换台机器/换个目录重生成时
    # files 段整段漂移，登记型对账会把每个文件都误报成"消失"。
    snapshot = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "total": total,
        "by_kind": kinds,
        "files": {
            normalize_surface_path(os.path.relpath(p, args.root)): {
                "total": r["total"], "by_kind": r["by_kind"]
            }
            for p, r in report_paths
        },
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
            problems = baseline_problems(base, kinds, total, {t for t in targets})
            if problems:
                for p in problems:
                    print(f"❌ {p}——新增用例必须在写的时候就可证伪")
                return 1

    if args.strict:
        bad = strict_bad_count(kinds)
        if bad:
            print(f"❌ --strict：仍有 {bad} 处不可证伪断言（含 pw-pseudo-in-dom）")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
