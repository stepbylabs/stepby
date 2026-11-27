#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
判据脚本的**控制台码页**守卫（批八十三 · 台账 b79 §10 N-11 的收口）。

## 为什么立这条

Windows 控制台默认码页是 GBK。判据脚本几乎全部打印中文（✅/❌/箭头/结论行），
于是一旦有人在新脚本里忘了把 stdio 切到 UTF-8，就会在**第一条 print 上抛**
`UnicodeEncodeError`。后果不是"输出难看"，而是判据语义被换掉：

* "门禁发现问题" 退化成 "门禁自己崩了"——读者拿不到那条提示，也就拿不到修复指引；
* 更坏的一次是 b79 实录：连踩三回同一个坑（`run-gates.py` 打 `✘`、两个一次性探针打 `✅`），
  其中"我自己写的临时脚本也连踩两次"说明**这条纪律不能靠记忆，必须有载体**。

b79 当时只修了"已入库的那把"，并把 N-11 挂着；b82/b83 又发现四把门禁脚本仍无守卫
（`iflet_ok_scan` / `rust_hygiene_scan` / `b71_scan` / `_deps.require_yaml`），已补齐。
本脚本就是把这件事变成**常驻判据**：新增一个 `scripts/*.py` 而没带 stdio 守卫，当场红。

## 规则

R1 作用域 = 根 `scripts/*.py` + `deploy/scripts/*.py`（判据与工具的家）。
   子仓里的 `_tmp_*.py` 是未入库的一次性探针，不在采集面内（把未入库的文件判成门禁失败，
   等于让"没提交的东西"决定门禁颜色）。
R2 含**任何非 ASCII 字符**的脚本必须设置 stdio 编码，两种合规写法都认：
   `sys.stdout.reconfigure(encoding="utf-8", …)`（新写法）或
   `sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", …)`（`e2e_assertion_scan.py`
   的既有写法）。纯 ASCII 脚本不要求（它打不出会炸的字符，加守卫只是噪声）。
   **b337：`stderr` 也必须切**（直接 reconfigure / TextIOWrapper / 同一个 for 循环三条流
   任一都算）。只切 stdout 时 FATAL 仍按 GBK 出去，父进程按 UTF-8 捕获会
   `UnicodeDecodeError` 并把整段输出变成空串——判据红在"没看到那句话"，真原因被解码器吃掉
   （本轮 `view_reachability_selftest` 实测：两个变异夹具双双误报）。
R3 豁免表**必须带理由**，且"豁免了但其实已经合规"的文件也要报（否则豁免表会变第二份事实源，
   慢慢和代码脱节）。当前豁免 0 条。

## fail-closed

作用域目录缺失 / 扫到的 `.py` 少于 `MIN_FILES` / **一条非 ASCII 脚本都没找到** ⇒ `[FATAL]` + EXIT=2。
最后一条是关键：R2 的"没有违规"有两种成因——真的都合规，或者那个"识别非 ASCII"的判断坏了；
后者会让本守卫从此恒绿。与 §测试门禁 ⑥（"自检只期望抛错等于没测"）同一条纪律。

用法：
    python scripts/py_console_discipline.py            # 对账真实树，有违规 ⇒ EXIT=1
    python scripts/py_console_discipline.py --selftest # 合成夹具双向（不碰真实树）
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    from lib.stdio_utf8 import setup_stdio
    setup_stdio()

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
SCOPE_DIRS = [
    "scripts",
    os.path.join("deploy", "scripts"),
    # b239：子仓里**已入库**的 Python 工具同属"会打印中文的脚本"这一族——
    # 原作用域只看根仓两处，`stepby-axum/_start_server.py` 与
    # `stepby-axum/scripts/e2e_sso_oidc.py` 两句中文 print 在 GBK 控制台上照样会崩，
    # 而它们一直是"判据看不见 ⇒ 永远合规"。目录级只收 `scripts/`（根级零散 .py 里混着
    # 未入库的一次性探针，把它们判成门禁失败等于让没提交的东西决定门禁颜色）。
    os.path.join("stepby-axum", "scripts"),
    os.path.join("stepby-vue", "scripts"),
]
# 根级零散脚本：只列**已入库**且需要覆盖的少数几个（目录级扫描会带进未跟踪探针）。
# b347：`stepby-axum/_start_server.py` 已正名为 `stepby-axum/scripts/start_server.py`
# （git mv，路径由 scripts/ 目录扫描覆盖，本清单不再单列；根级清单当前为空）。
SCOPE_FILES = []
MIN_FILES = 20

# 两种合规写法都认，且**不要求接收者写成 `sys.stdout`**：仓里更常见的形状是
# `for stream in (sys.stdout, sys.stderr): stream.reconfigure(encoding="utf-8", …)`；
# 上一版把正则钉成 `sys\.stdout\.reconfigure\(` ⇒ 七把已合规的门禁全部误报（刀口太窄的代价）。
RECONFIGURE_RE = re.compile(r"\.reconfigure\s*\(\s*encoding\s*=")
# b349 G3：单源守卫调用形态（setup_stdio 同时覆盖 stdout/stderr，双流一把）
SETUP_STDIO_RE = re.compile(r"\bsetup_stdio\s*\(\s*\)")
TEXTIOWRAP_RE = re.compile(r"=\s*io\.TextIOWrapper\s*\(")
# b337：**stderr 也必须有守卫**。R2 原来只要求"存在任意 reconfigure"，于是
# `sys.stdout.reconfigure(...)` 就算合规——而 FATAL/诊断几乎全走 stderr：
# 在管道上它仍按 ANSI 码页（GBK）编码，父进程按 UTF-8 捕获时 `UnicodeDecodeError`
# 会把**整段输出变成空串**，断言只能看到"没有那句话"（本轮 view_reachability_selftest
# 实测：两个变异夹具都被误报成"未 FATAL"，真原因被解码器吃掉）。
# 三种合规写法：直接 `sys.stderr.reconfigure(...)`、`sys.stderr = io.TextIOWrapper(...)`、
# 或在同一个 `for` 循环里把两条流都切了（仓里 21 份脚本用的就是这种）。
STDERR_RECONFIGURE_RE = re.compile(r"sys\.stderr\.reconfigure\s*\(")
STDERR_TEXTIO_RE = re.compile(r"sys\.stderr\s*=\s*io\.TextIOWrapper\s*\(")
# 只看会不会**打出**非 ASCII：源码里有中文（注释/文档串）但整份没有 print/emoji 输出，
# 在 GBK 控制台上同样会炸——文档串不算输出，但注释里的中文不会打印。
# 判据取宽（源码含非 ASCII 就要求守卫）而不是取窄：写窄了要精确区分"打印 vs 注释"，
# 那是一个会漏的形状；多要求一个幂等守卫没有副作用。
NON_ASCII_RE = re.compile(r"[^\x00-\x7f]")

# 豁免：文件名 → 理由。当前为空；新增必须带理由，理由不足就先去加守卫（三行）。
EXEMPT = {}


def is_non_ascii(text: str) -> bool:
    return bool(NON_ASCII_RE.search(text))


def code_only(text: str) -> str:
    """把**注释与字符串字面量**抹成空白，只留可执行代码（b239）。

    # 立案的形状

    守卫判定原先是裸正则扫全文：把守卫注释掉（`# sys.stdout.reconfigure(...)`）、
    或把它写进一个字符串（提示文案/日志样例），正则照样命中 ⇒ 判据认为"已合规"，
    而真正的第一行中文 print 仍会在 GBK 控制台上抛 `UnicodeEncodeError`。
    "写了守卫"与"守卫会被执行"是两件事，判据必须打在后者上。

    # 为什么只用于守卫判定，不用于 is_non_ascii

    `is_non_ascii` 取宽（含注释也算非 ASCII）是**有意**的（见上方 NON_ASCII_RE 注释：
    精确区分"打印 vs 注释"是会漏的形状）。本函数只回答"这行守卫会不会执行"，
    在该问题上注释与字符串**必须**排除，方向与前者相反且互不替代。

    b241：tokenize 失败（语法残缺的脚本）必须 **fail-closed** —— 回落到原文是错的：
    原文里被注释掉的 `# sys.stdout.reconfigure(...)` 会被下面的裸正则认成"守卫存在"，
    与本节开头"注释里的守卫不算合规"的声明方向完全相反（实测可复现）。
    解析不出来 ⇒ 无法证明守卫可执行 ⇒ 返回**空视图**（判缺席、要求补三行守卫），
    绝不因解析失败而放宽。真实树当前 0 份 tokenize 失败脚本，故不会引入假红。
    """
    import tokenize

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return ""
    lines = text.splitlines(keepends=True)
    if not lines:
        return text
    # 按行列把待抹区间落成字符下标；同一行可能有多个区间（注释/字符串），从后往前改不串位。
    spans: list[tuple[int, int]] = []
    offset = 0
    line_starts = [0]
    for ln in lines:
        offset += len(ln)
        line_starts.append(offset)

    def pos(row: int, col: int) -> int:
        r = max(0, min(row - 1, len(line_starts) - 2))
        return min(line_starts[r] + col, len(text))

    for tok in tokens:
        if tok.type not in (tokenize.COMMENT, tokenize.STRING):
            continue
        start = pos(*tok.start)
        end = pos(*tok.end)
        if end > start:
            spans.append((start, end))
    if not spans:
        return text
    out = list(text)
    for start, end in spans:
        for i in range(start, end):
            if out[i] not in ("\n", "\r"):
                out[i] = " "
    return "".join(out)


def has_stdout_guard(code: str) -> bool:
    """stdout 是否有可执行的编码守卫（`code` 必须是 `code_only` 视图）。

    b349 G3：合规形态新增第四种——`from lib.stdio_utf8 import setup_stdio` +
    `setup_stdio()`（41 处内联守卫的单源收口）。守卫形状升级时只改 lib 单源，
    本判据同步接受"调用了单源助手"这一形态，否则单源化反而全体判红。
    """
    return bool(
        RECONFIGURE_RE.search(code)
        or TEXTIOWRAP_RE.search(code)
        or SETUP_STDIO_RE.search(code)
    )


def has_stderr_guard(text: str) -> bool:
    """stderr 是否也被切到 UTF-8（入参是**原文**，不是 `code_only` 视图）。

    第三种写法（`for stream in (sys.stdout, sys.stderr): stream.reconfigure(...)`）必须用
    **语法树**判，不能用"循环后 N 个字符内出现 reconfigure"那种窗口：真实文件里 for 与
    调用之间常夹着 5~10 行注释（`run-gates.py` 就是），窗口一大又会把文件末尾无关的
    reconfigure 算进来（两个方向都会误判，本轮先撞的是前者）。

    也别把 `code_only` 的输出喂给 ast：它把字符串字面量抹成空白，`encoding=     ,`
    直接是语法错误（实测：所有 for 写法都被误判成"没有 stderr 守卫"）。AST 天然不看
    注释、也不把字符串里的文本当成调用，正是这里需要的语义。
    """
    if (
        STDERR_RECONFIGURE_RE.search(text)
        or STDERR_TEXTIO_RE.search(text)
        or SETUP_STDIO_RE.search(text)
    ):
        return True
    import ast

    try:
        tree = ast.parse(text)
    except SyntaxError:
        # 语法残缺：守卫的存在性无法证明 ⇒ 判缺席（与 code_only 的 fail-closed 同向）
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.For) or not isinstance(node.iter, ast.Tuple):
            continue
        targets = {
            f"{e.value.id}.{e.attr}"
            for e in node.iter.elts
            if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name)
        }
        if not {"sys.stdout", "sys.stderr"} <= targets:
            continue
        for sub in ast.walk(node):
            if (
                isinstance(sub, ast.Call)
                and isinstance(sub.func, ast.Attribute)
                and sub.func.attr == "reconfigure"
            ):
                return True
    return False


def py_files(base: str, rel_dir: str) -> list:
    d = os.path.join(base, rel_dir)
    if not os.path.isdir(d):
        return []
    # b246：原实现 `os.listdir(d)` 只看一层，`scripts/lib/*.py`（rust_lex / js_comment /
    # sensitive_tiers / __init__）整族不在采集面——它们的 selftest 打印中文、却没有编码守卫，
    # 在 GBK 控制台上第一条中文 print 就会抛 UnicodeEncodeError，而判据一直看不见。
    # 改为递归遍历，排除 `__pycache__` / `.git` 等虚拟环境目录（与全仓其它门禁的采集面
    # 同口径）；仍然只收 `.py`，且报告路径一律正斜杠（Windows 上 os.path.join 产出
    # `scripts\lib\a.py`，与判据文案/自检期望的 `scripts/lib/a.py` 对不上）。
    out: list[str] = []
    for dp, dirs, files in os.walk(d):
        dirs[:] = sorted(x for x in dirs if x not in {"__pycache__", ".git", ".venv", "venv", "node_modules"})
        for f in files:
            if f.endswith(".py"):
                rel = os.path.relpath(os.path.join(dp, f), base)
                out.append(rel.replace(os.sep, "/"))
    return sorted(out)


def scan(root: str, min_files: int = MIN_FILES):
    """返回 (发现列表, 统计)。目录缺失 ⇒ (None, {fatal})。"""
    found_any_dir = False
    files = []
    for rel_dir in SCOPE_DIRS:
        # 子仓作用域允许缺省（根仓单检出时没有 stepby-axum/）：至少要有根仓那两处之一。
        d = os.path.join(root, rel_dir)
        if os.path.isdir(d):
            found_any_dir = True
        files.extend(py_files(root, rel_dir))
    for rel in SCOPE_FILES:
        p = os.path.join(root, rel.replace("/", os.sep))
        if os.path.isfile(p):
            files.append(rel.replace(os.sep, "/"))
    files = sorted(set(files))
    if not found_any_dir:
        return None, {"fatal": f"作用域目录一个都不存在：{[os.path.join(root, s) for s in SCOPE_DIRS]}"}
    if len(files) < min_files:
        return None, {"fatal": f"只扫到 {len(files)} 个 .py（下限 {min_files}）⇒ 遍历或命名坏了"}

    out = []
    cjk_count = 0
    # b337：`with_non_ascii` 必须**总是**统计。原来只在"零违规"时补算，
    # 有违规时 stats 里没有这个键 ⇒ 自检拿 None 去比下限，把"真实违规"淹没成
    # "采集面可疑"（两种失败只报出一种，且报错了方向）。
    with_ascii = 0
    for rel in files:
        name = os.path.basename(rel)
        with io.open(os.path.join(root, rel), "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        has_cjk = is_non_ascii(text)
        if has_cjk:
            with_ascii += 1
        code = code_only(text)
        guarded = has_stdout_guard(code)
        stderr_guarded = has_stderr_guard(text)
        if name in EXEMPT:
            if (guarded and stderr_guarded) or not has_cjk:
                out.append(f"{rel}: 登记了豁免，但它现在{'已带守卫' if guarded else '纯 ASCII'} ⇒ 豁免应删除（豁免表不得成为第二份事实源）")
            continue
        if has_cjk and not guarded:
            cjk_count += 1
            out.append(
                f"{rel}: 源码含非 ASCII 却没有设置 stdio 编码 ⇒ GBK 控制台上第一条中文 print 会抛 "
                "UnicodeEncodeError。加 `sys.stdout.reconfigure(encoding='utf-8', errors='replace')`"
                "（stderr 同口径）"
            )
        elif is_non_ascii(text) and not stderr_guarded:
            cjk_count += 1
            out.append(
                f"{rel}: 只切了 stdout，stderr 仍是 GBK ⇒ FATAL/诊断被父进程按 UTF-8 捕获时"
                "UnicodeDecodeError，整段输出变成空串（断言只看到'没有那句话'）。"
                "补 `sys.stderr.reconfigure(encoding='utf-8', errors='replace')`，"
                "或在同一个 for 循环里同时切两条流"
            )
    stats = {"files": len(files), "non_ascii_unguarded": cjk_count, "with_non_ascii": with_ascii}
    if cjk_count == 0:
        # 正控：一条"含非 ASCII 且没守卫"都没找到，可能是判据自己坏了。
        # 用**总非 ASCII 文件数**做区分——真有中文脚本却全带守卫是合法的好结果，
        # 一份中文脚本都扫不到才是采集面坏了。
        if with_ascii == 0:
            return None, {"fatal": f"{len(files)} 个脚本里一个含非 ASCII 的都没有 ⇒ 非 ASCII 识别已失效，本条『零违规』不作结论"}
    return out, stats


# 夹具必须落在 `scripts/` 下：本判据的**作用域**就是 `SCOPE_DIRS = [scripts, deploy/scripts]`，
# 换目录名等于把夹具扫不到（S8 会撞"作用域目录一个都不存在"那条 FATAL）。
# 副作用由 `recovery_gap.py` 负责认账：它把形如 `scripts/a.py` 的仓库根相对路径当"仓内引用"
# 去点验存在性，于是本文件的 S1-S4 会被报成悬挂——走它既有的 SELF_SOURCE_SKIP 通道
# （判据工具自己写着合成样本路径，与 config_structure_audit / db_state_audit 等五把同一口径），
# 不是给旧号加豁免表条目：那等于把"这条引用是真的"签下来。
FIXTURES = [
    {
        # b241：tokenize 失败时若回落到原文，注释里的守卫会被裸正则认成"已合规"，
        # fail-open 与本判据声明方向相反。语法残缺的脚本必须判缺席（要求补真守卫）。
        "name": "S0b tokenize 失败 + 注释里的守卫 ⇒ 必须报（fail-closed）",
        "files": {
            "scripts/a.py": (
                'import sys\n'
                '# sys.stdout.reconfigure(encoding="utf-8")\n'
                'print("判据通过 ✅")\n'
                'x = """未闭合的三引号 -> TokenError\n'
            )
        },
        "expect": ["scripts/a.py"],
        "min_files": 1,
    },
    {
        "name": "S1 含中文且无守卫 ⇒ 必须报",
        "files": {"scripts/a.py": 'import sys\nprint("判据通过 ✅")\n'},
        "expect": ["scripts/a.py"],
        "min_files": 1,
    },
    {
        # b246：子目录 .py 必须进采集面。旧 os.listdir 只看一层，scripts/lib/x.py 这类
        # 嵌套脚本里的中文 print 永远看不见 ⇒ 假绿。这里把违规放在子目录，旧实现本夹具
        # 会漏报（expect 不命中），新实现递归后必须报。
        "name": "S1b 子目录里含中文且无守卫 ⇒ 必须报（递归采集面）",
        "files": {"scripts/lib/nested.py": 'import sys\nprint("判据通过 ✅")\n'},
        "expect": ["scripts/lib/nested.py"],
        "min_files": 1,
    },
    {
        # b337：只切 stdout 是最常见的"半个守卫"——FATAL 走 stderr 仍按 GBK 出去，
        # 父进程按 UTF-8 捕获时整段输出变空串。必须与"完全没守卫"分开点名。
        "name": "S2 只切 stdout ⇒ 必须报（stderr 仍是 GBK）",
        "files": {
            "scripts/a.py": (
                'import sys\n'
                'sys.stdout.reconfigure(encoding="utf-8", errors="replace")\n'
                'print("判据通过 ✅")\n'
            )
        },
        "expect": ["a.py", "stderr"],
        "min_files": 1,
    },
    {
        "name": "S2b stdout + stderr 都切 ⇒ 不得报（正控）",
        "files": {
            "scripts/a.py": (
                'import sys\n'
                'sys.stdout.reconfigure(encoding="utf-8", errors="replace")\n'
                'sys.stderr.reconfigure(encoding="utf-8", errors="replace")\n'
                'print("判据通过 ✅")\n'
            )
        },
        "expect_none": ["scripts/a.py"],
        "min_files": 1,
    },
    {
        "name": "S2c for 循环同时切两条流 ⇒ 不得报（仓里 21 份脚本的既有写法）",
        "files": {
            "scripts/a.py": (
                'import sys\n'
                'for _stream in (sys.stdout, sys.stderr):\n'
                '    if hasattr(_stream, "reconfigure"):\n'
                '        _stream.reconfigure(encoding="utf-8", errors="replace")\n'
                'print("判据通过 ✅")\n'
            )
        },
        "expect_none": ["scripts/a.py"],
        "min_files": 1,
    },
    {
        "name": "S3 TextIOWrapper 写法同样合规（历史写法不得判死）",
        "files": {
            "scripts/a.py": (
                "import io, sys\n"
                "sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding=\"utf-8\", errors=\"replace\")\n"
                "sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding=\"utf-8\", errors=\"replace\")\n"
                "print(\"判据 ✅\")\n"
            )
        },
        "expect_none": ["scripts/a.py"],
        "min_files": 1,
    },
    {
        # 纯 ASCII 不要求守卫；但夹具里必须**另有一份含中文的脚本**，
        # 否则会先撞上"采集面为空"那道 FATAL（那是另一条判据，S8 单独钉）。
        "name": "S4 纯 ASCII 脚本不要求守卫（不得把规则写成一律加）",
        "files": {
            "scripts/a.py": "print('ok')\n",
            "scripts/b.py": (
                'import sys\n'
                'sys.stdout.reconfigure(encoding="utf-8")\n'
                'sys.stderr.reconfigure(encoding="utf-8")\n'
                'print("判据 ✅")\n'
            ),
        },
        "expect_none": ["scripts/a.py", "scripts/b.py"],
        "min_files": 1,
    },
    {
        "name": "S5 豁免表里挂着一条其实已合规的 ⇒ 必须报（豁免不得脱节）",
        "files": {"scripts/a.py": "import sys\nprint('判据 ✅')\n"},
        # 该文件登记了豁免**且确实需要**（非 ASCII 且无守卫）⇒ 不报
        "expect_none": ["豁免"],
        "min_files": 1,
        "exempt": {"a.py": "已带守卫却还挂着豁免，本条应报"},
    },
    {
        "name": "S5b 豁免已失效（文件其实带守卫）⇒ 必须报该豁免应删除",
        "files": {"scripts/a.py": "import sys\nsys.stdout.reconfigure(encoding='utf-8')\nsys.stderr.reconfigure(encoding='utf-8')\nprint('判据 ✅')\n"},
        "expect": ["豁免应删除"],
        "min_files": 1,
        "exempt": {"a.py": "以前需要，现在不需要了"},
    },
    {
        "name": "S6 作用域目录都不存在 ⇒ 必须 FATAL",
        "files": {},
        "expect_fatal": True,
        "min_files": 1,
    },
    {
        "name": "S7 文件数低于下限 ⇒ 必须 FATAL（遍历坏了不得读成干净）",
        "files": {"scripts/a.py": "import sys\nprint('判据 ✅')\n"},
        "expect_fatal": True,
        "min_files": 99,
    },
    {
        "name": "S9 守卫被注释掉 ⇒ 必须报（b239：注释里的守卫不会执行）",
        "files": {
            "scripts/a.py": (
                "import sys\n"
                '# sys.stdout.reconfigure(encoding="utf-8", errors="replace")\n'
                'print("判据通过 ✅")\n'
            )
        },
        "expect": ["scripts/a.py"],
        "min_files": 1,
    },
    {
        "name": "S10 守卫只出现在字符串里 ⇒ 必须报（文案里的守卫同样不执行）",
        "files": {
            "scripts/a.py": (
                "import sys\n"
                'hint = "# sys.stdout.reconfigure(encoding=utf-8)"\n'
                'print("判据通过 ✅")\n'
            )
        },
        "expect": ["scripts/a.py"],
        "min_files": 1,
    },
    {
        # 本守卫最重要的一条反脆弱：全部脚本都是 ASCII 时，"零违规"是假的——
        # 那是"非 ASCII 识别坏了"，不是"大家都合规"。
        "name": "S8 一份含非 ASCII 的脚本都扫不到 ⇒ 必须 FATAL（不得把空采集面读成干净）",
        "files": {"scripts/a.py": "print('ok')\n", "scripts/b.py": "print('done')\n"},
        "expect_fatal": True,
        "expect_fatal_reason": "非 ASCII 识别已失效",
        "min_files": 1,
    },
]


def selftest() -> int:
    import tempfile
    import shutil

    fails = []
    global EXEMPT, MIN_FILES
    saved_exempt, saved_min = EXEMPT, MIN_FILES
    try:
        for case in FIXTURES:
            d = tempfile.mkdtemp(prefix="pyconsole-")
            try:
                for rel, body in case["files"].items():
                    abs_p = os.path.join(d, rel)
                    os.makedirs(os.path.dirname(abs_p), exist_ok=True)
                    with io.open(abs_p, "w", encoding="utf-8") as fh:
                        fh.write(body)
                EXEMPT = case.get("exempt", {})
                findings, stats = scan(d, min_files=case["min_files"])
                if case.get("expect_fatal"):
                    if findings is not None:
                        fails.append(f'{case["name"]}：应当 FATAL，实际 {stats}')
                    elif case.get("expect_fatal_reason") and case["expect_fatal_reason"] not in str(stats):
                        fails.append(
                            f'{case["name"]}：FATAL 的理由不是那一条（实际 {stats.get("fatal")}）'
                        )
                    continue
                if findings is None:
                    fails.append(f'{case["name"]}：不该 FATAL，实际 {stats.get("fatal")}')
                    continue
                for k in case.get("expect", []):
                    if not any(k in f for f in findings):
                        fails.append(f'{case["name"]}：期望点名 {k}，实际 {findings}')
                for k in case.get("expect_none", []):
                    if any(k in f for f in findings):
                        fails.append(f'{case["name"]}：不得报 {k}，实际 {[f for f in findings if k in f]}')
            finally:
                EXEMPT = saved_exempt
                shutil.rmtree(d, ignore_errors=True)

        # 真实树输入自证：必须真的扫到含非 ASCII 的脚本（否则本守卫恒绿）
        findings, stats = scan(REPO_ROOT)
        if findings is None:
            fails.append(f"真实树 FATAL：{stats.get('fatal')}")
        else:
            if stats.get("with_non_ascii", 0) < 10:
                fails.append(f'真实树含非 ASCII 的脚本只有 {stats.get("with_non_ascii")} 份 ⇒ 采集面可疑')
            if findings:
                fails.append(f"真实树当前应零违规，实际 {findings}")
    finally:
        EXEMPT, MIN_FILES = saved_exempt, saved_min

    if fails:
        print("SYNTH_FAIL py_console_discipline:")
        for f in fails:
            print(f"  · {f}")
        return 1
    print(
        f"SYNTH_OK py_console_discipline {len(FIXTURES) + 2} 条双向"
        f"（合成 {len(FIXTURES)} 组：stdout+stderr 双流三种合规写法 + 只切 stdout 必报 + 纯 ASCII 不要求 + 注释/字符串里的守卫不算合规 + "
        f"豁免需保留/豁免脱节两向 + 3 类 FATAL 正控；另 2 条真实树自证：含非 ASCII 的脚本数下限、当前零违规）"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=REPO_ROOT)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    findings, stats = scan(args.root)
    if findings is None:
        print(f"[FATAL] {stats.get('fatal')}")
        return 2
    extra = f" + 根级 {len(SCOPE_FILES)} 个" if SCOPE_FILES else ""
    print(f"控制台码页守卫：作用域 {stats['files']} 个 .py（{', '.join(SCOPE_DIRS)}{extra}）")
    if findings:
        print("❌ 判据脚本缺 stdio 编码守卫：")
        for f in findings:
            print(f"  · {f}")
        return 1
    print("⇒ 每个会打印非 ASCII 的判据脚本都设置了 stdio 编码（或纯 ASCII 不需要）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
