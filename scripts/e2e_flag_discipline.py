#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
e2e 判据脚本的"旗标纪律"扫描器（批八十三）。

## 为什么立这条

同一批里连着三次踩到同一个形状（台账 b82 §12 记的 ③、b83 又见到两处）：

* 文档/报错文案里**承诺**了一个旗标，代码里没人读它 —— 用户照着提示加了旗标，什么都没发生；
* `CONFIG.x` 被解析循环**写**进去，但全文件没有一处读它 —— 看着像开关，实际是空气；
* 一个脚本里有**两条** `--selftest` 派发，其中一条永远走不到 —— 改它的人以为改了派发逻辑。

这三类都不是"跑出来错"，而是**静默无效**：判据照常绿，人的注意力照常被骗过去。
和《测试门禁全景》"写了没接线=没写"是同一条纪律，只是此前**没有任何载体**去查它。

## 三条规则

R1  **调用本脚本的那一行**（同一行同时含 `node` 与本文件 basename）所承诺的 `--旗标`，
    必须在这套件的代码里真的有读点
    （`includes('--x')` / `startsWith('--x=')` / `=== '--x'` / `opt('x')` / `arg('x')`）。
    读点没有 ⇒ "承诺了但没人实现"，报。
    限定到"node 本文件"那一行是因为：用法块之外的注释常在**解释别的脚本**的旗标
    （`runner.mjs` 引用入口的 `--feature=`、`auth.mjs` 里出现 `redis-cli --scan --pattern`），
    按"整块顶部注释"判会误报一片。
R2  `CONFIG.<名> =` 形式的写点（对象字面量里的声明不算）必须在**全树**有 ≥1 处读点
    （`. <名>` 且该行不是赋值）。入口脚本常把 `config.x` 传给 `e2e/run/runner.mjs` 消费，
    只在本文件内找读点会把这种正常接线报成死字段。
    没有 ⇒ 死字段，报。
R3  同一文件里 `--selftest` 的派发点不得多于 1 处。
    两处且其一在函数体内 ⇒ 函数体那条永远走不到（文件末尾 `if (...) selftest() else main()`
    才是活的），报。

## 本扫描器**不判**的一类（b83 定性，写下来免得下批重新论证）

"旗标有读点、但那条读点在当前旗标组合下**走不到**"（b82 §11 的 `--accept-new-key` 死代码、
`--retire-stale` 缺 `comparable`、b83 的 `--migrate-baseline` 单用都是这一类）。这不是文本形状，
是控制流可达性——静态判它要么误报一片、要么写成一堆特例。落法是**每个判据脚本自己加组合闸**：
读旗标之前先把"哪些组合下它才有效"写成纯函数，`main()` 里不合规一律 `[FATAL]`+EXIT=2，
并把该函数放进自己的 `--selftest`（含"有效组合必须放行"的正控）。
参考实现：`endpoint-coverage.mjs::migrateChannelCheck` + 其自检 ㉖。
反向的"代码读了但用法没写"**也不判**——那是文档完备性（写法约束），不是无效通道；
按它立闸会让 80 个帮助模块一起红，然后把闸关掉。

## fail-closed

扫描根目录缺失 / 一个 `.mjs` 都没抓到 ⇒ `[FATAL]` + 退出码 2。
"没扫到文件"与"扫到了且没问题"必须可区分（同 §测试门禁 ② 那条）。

用法：
    python scripts/e2e_flag_discipline.py            # 打印发现，有发现⇒退出码 1
    python scripts/e2e_flag_discipline.py --selftest # 合成夹具双向（不碰真实树）
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys

# GBK 控制台下打印中文/箭头必须先换 utf-8（同 §7.11：同一个坑已在三个工具上复发过）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
DEFAULT_SCAN_ROOT = os.path.join(REPO_ROOT, "stepby-vue", "tests", "e2e")
MIN_FILES = 20  # 体量探针：低于这个数说明遍历坏了

FLAG_RE = re.compile(r"--[a-z][a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:=)?")
READ_RES = [
    re.compile(r"includes\(\s*['\"](--[a-z0-9-]+)['\"]"),
    re.compile(r"startsWith\(\s*['\"](--[a-z0-9-]+)=?['\"]"),
    re.compile(r"===\s*['\"](--[a-z0-9-]+)['\"]"),
    re.compile(r"(?:opt|arg)\(\s*['\"]([a-z0-9-]+)['\"]"),  # opt('since') ⇒ --since
]
TOP_COMMENT_END_RE = re.compile(r"\n\s*\*/")
CONFIG_WRITE_RE = re.compile(r"\bCONFIG\.([A-Za-z_][A-Za-z0-9_]*)\s*=[^=]")
SELFDISPATCH_RE = re.compile(r"if\s*\([^)]*['\"]--selftest['\"][^)]*\)")


def read_text(path: str) -> str:
    with io.open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def top_usage_block(src: str) -> str:
    """文件开头的 `/** … */` 块（用法说明写在这里）。没有就返回空串。"""
    stripped = src.lstrip()
    if not stripped.startswith("/**"):
        return ""
    head = src[: len(src) - len(stripped)]
    body = stripped[len("/**") :]
    cut = TOP_COMMENT_END_RE.search("\n" + body)
    if cut:
        body = body[: cut.start() + 1]
    return head + "/**" + body


def code_only(src: str) -> str:
    """
    去掉开头的用法块，避免"文档里提到某旗标"被当成"代码里读了它"。
    R1 找读点、R2 找读写点都在这个视图上做；行号仍按原文（只削掉开头一块）。
    """
    usage = top_usage_block(src)
    return src[len(usage):]


def invocation_flags(rel: str, usage: str) -> set[str]:
    """
    只取**调用本文件那一行**上的旗标。

    为什么不能扫整段用法块：实测有三类假阳性都出自别处的旗标被算到本文件头上——
    ① `runner.mjs` 的说明里写的是入口脚本 `deep-e2e.mjs --feature=` 的旗标（它是模块，
    不是入口，本来就自己不吃旗标）；② `skip-ratchet-selftest.mjs` 的正文在**解释别的脚本**
    的 `--update-skip-baseline` 为什么改了；③ `auth.mjs` 注释里出现的是
    `redis-cli --scan --pattern`。把承诺限定在"node 本文件 …"这一行，三条都自动消失，
    而真承诺（`node tests/e2e/oper-log-audit.mjs --since=… --gate`）仍然算数。
    """
    base = os.path.basename(rel)
    out: set[str] = set()
    for line in usage.splitlines():
        if "node" not in line:
            continue
        if base not in line and f"./{base}" not in line:
            continue
        for m in FLAG_RE.finditer(line):
            out.add(m.group(0).rstrip("="))
    return out


def collect_flags(text: str) -> set[str]:
    found: set[str] = set()
    for rx in READ_RES:
        for m in rx.finditer(text):
            name = m.group(1)
            found.add(name if name.startswith("--") else f"--{name}")
    return found


def _strip_js_comments_keep_lines(tree: str) -> str:
    """逐行剥掉 JS 行注释与块注释，**保留换行/行结构**（行数口径不能变）。

    b186：R2 的立目的是抓"写进去没人读的死字段"，但旧 `config_reads` 在含注释的
    `tree_text` 上数读点 ⇒ 一句 `// CONFIG.dead is intentionally set here` 就能给死字段
    背书（实测 `scan_source` 不报）。"注释不得决定刀口"是本仓纪律，读点必须与可执行代码
    同源。这里做成纯函数供 selftest 直接证伪（注入"仅注释提及"必须报死字段）。
    """
    out: list[str] = []
    in_block = False
    for line in tree.splitlines():
        if in_block:
            end = line.find("*/")
            if end < 0:
                out.append("")
                continue
            line = line[end + 2:]
            in_block = False
        # 行注释：截断（考虑字符串中出现的 // 不误判——本判据只数 CONFIG.x 读点，
        # 字符串里的 "CONFIG.x" 是否算读另说，保守起见保留字符串内容，只剥真正的 // 注释）
        res: list[str] = []
        i = 0
        quote = ""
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
                    i = end + 2  # 同行块注释：整段跳过（含闭合符）
                    continue
                in_block = True  # 跨行块注释：本行剩余全丢，后续行由 in_block 分支处理
                break
            res.append(ch)
            i += 1
        out.append("".join(res))
    return "\n".join(out)


def config_reads(tree: str, name: str) -> int:
    """`CONFIG.x` / `config.x` 的**读点**数（全树；赋值给它的行不算读）。

    b186：只在剥掉注释后的代码视图上数读点——注释里提到字段不构成"有人读"。
    """
    rx = re.compile(r"\.\s*" + re.escape(name) + r"\b")
    write_rx = re.compile(r"\.\s*" + re.escape(name) + r"\s*=[^=]")
    n = 0
    for line in _strip_js_comments_keep_lines(tree).splitlines():
        if rx.search(line) and not write_rx.search(line):
            n += 1
    return n


def scan_source(rel: str, src: str, tree_text: str, tree_flags: set[str]) -> list[str]:
    """返回该文件的发现列表（人读字符串）。"""
    out: list[str] = []
    usage = top_usage_block(src)
    code = code_only(src)

    # R1：调用本文件的那一行所承诺的旗标，必须在这套件里真的有人读
    promised = invocation_flags(rel, usage)
    for flag in sorted(promised):
        if flag == "--selftest":
            continue  # 派发由 R3 判
        if flag not in tree_flags:
            out.append(f"{rel}: 用法说明承诺了 {flag}，但整套件没有任何读点（静默无效旗标）")

    # R2：CONFIG.x 写点必须在同树内有读点（入口常把它当 `config.x` 传给 runner）
    writes = set(CONFIG_WRITE_RE.findall(code))
    for name in sorted(writes):
        if config_reads(tree_text, name) == 0:
            out.append(f"{rel}: CONFIG.{name} 被写入却全树没有读点（死字段）")

    # b188：R3 也必须在剥注释后的代码视图上数派发——R2 的 config_reads 已于 b186 用
    # _strip_js_comments_keep_lines 剥注释，R3 却仍扫原始 src（含注释里的"旧写法有两条派发"
    # 说明文字）⇒ 把注释当代码判假红，逼人删注释或关判据（方向是假红，终局是判据脱钩）。
    code_view = _strip_js_comments_keep_lines(code)
    dispatches = list(SELFDISPATCH_RE.finditer(code_view))
    if len(dispatches) > 1:
        # 行号必须按剥注释后的同一视图算（_strip 保留行结构但改了每行字节数，
        # 拿 src 的偏移去数会错位——报出的行号指不到真派发点）。
        lines = [code_view[:m.start()].count("\n") + 1 for m in dispatches]
        out.append(
            f"{rel}: --selftest 有 {len(dispatches)} 条派发（第 {lines} 行）——"
            "文件末尾那条是活的，函数体内的那条永远走不到"
        )
    return out


def walk_mjs(root: str) -> list[str]:
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in {"_tmp", "node_modules", "screenshots"}]
        for fn in filenames:
            if fn.endswith(".mjs"):
                files.append(os.path.join(dirpath, fn))
    return sorted(files)


def scan(root: str) -> tuple[list[str], int]:
    if not os.path.isdir(root):
        raise SystemExit(f"[FATAL] 扫描根目录不存在：{root}")
    files = walk_mjs(root)
    if len(files) < MIN_FILES:
        raise SystemExit(
            f"[FATAL] 只抓到 {len(files)} 个 .mjs（下限 {MIN_FILES}）——遍历坏了，不得当成没问题"
        )
    texts = {f: read_text(f) for f in files}
    # 读点必须在**整棵树**上找：入口把 CONFIG 当参数交给 runner 是这套件的常态写法
    # （`config: CONFIG` → runner 里读 `config.headless`）。只看本文件会把 4 个活字段
    # 全报成死字段——假阳性太多的判据，结局一定是被关掉。
    tree_text = "\n".join(texts.values())
    tree_flags: set[str] = set()
    for t in texts.values():
        tree_flags |= collect_flags(code_only(t))
    findings: list[str] = []
    for f in files:
        rel = os.path.relpath(f, REPO_ROOT).replace("\\", "/")
        findings.extend(scan_source(rel, texts[f], tree_text, tree_flags))
    return findings, len(files)


# ---------------------------------------------------------------- 自检

SYNTH = [
    {
        "name": "S1 承诺但没人读的旗标必须报",
        "files": {
            "a.mjs": '/**\n * 用法： node a.mjs --gate --frobnicate\n */\nconst args = process.argv.slice(2)\nif (args.includes("--gate")) run()\n',
        },
        "expect": ["--frobnicate"],
    },
    {
        "name": "S2 对照组：都实现了必须不报",
        "files": {
            "a.mjs": '/**\n * 用法： node a.mjs --gate --frobnicate\n */\nconst args = process.argv.slice(2)\nif (args.includes("--gate") || args.includes("--frobnicate")) run()\n',
        },
        "expect_none": ["--frobnicate"],
    },
    {
        "name": "S3 写进去没人读的 CONFIG 字段必须报",
        "files": {"b.mjs": "const CONFIG = { keep: false }\nCONFIG.keep = true\nCONFIG.used = false\nif (CONFIG.used) go()\n"},
        "expect": ["CONFIG.keep"],
        "expect_none": ["CONFIG.used"],
    },
    {
        # b186：注释提及不得给死字段背书（旧实现 config_reads 在含注释全文上数 ⇒ 假绿）
        "name": "S8 仅注释提及的 CONFIG 字段仍是死字段，必须报",
        "files": {
            "b8.mjs": "const CONFIG = {}\nCONFIG.dead = true\n// note: CONFIG.dead is intentionally set here\n/* CONFIG.dead 也可在这里提到 */\n",
        },
        "expect": ["CONFIG.dead"],
    },
    {
        "name": "S8b 真实代码读点不得误报（对照组，防 S8 恒红）",
        "files": {
            "b8b.mjs": "const CONFIG = {}\nCONFIG.live = true\nif (CONFIG.live) go()\n// 同时也有注释提及 CONFIG.live\n",
        },
        "expect_none": ["CONFIG.live"],
    },
    {
        "name": "S4 两条 --selftest 派发必须报",
        "files": {
            "c.mjs": "function main() {\n  if (process.argv.includes('--selftest')) return selftest()\n}\nif (process.argv.includes('--selftest')) selftest()\nelse main()\n",
        },
        "expect": ["--selftest 有 2 条派发"],
    },
    {
        "name": "S5 对照组：只有一条派发必须不报",
        "files": {"d.mjs": "function main() {\n  run()\n}\nif (process.argv.includes('--selftest')) selftest()\nelse main()\n"},
        "expect_none": ["--selftest 有"],
    },
    {
        # b188：R3 必须在剥注释后的视图数派发——注释里解释"旧写法有两条派发"不构成真派发，
        # 否则把注释当代码的假红会逼人删注释/关判据（与 b186 R2 剥注释同口径）。
        "name": "S4b 注释里提到第二条派发不得误报（真实代码仍只有一条）",
        "files": {
            "d2.mjs": "function main() {\n  run()\n}\n// 旧写法：if (process.argv.includes('--selftest')) fake()\n/* if (process.argv.includes('--selftest')) fake2() */\nif (process.argv.includes('--selftest')) selftest()\nelse main()\n",
        },
        "expect_none": ["--selftest 有"],
    },
    {
        "name": "S6 opt('since') 实现的 --since 不得被误报成没人读",
        "files": {
            "e.mjs": '/**\n * 用法： node e.mjs --since=2026-10-01\n */\nconst args = process.argv.slice(2)\nconst opt = (n) => args.find((a) => a.startsWith(`--${n}=`))\nconst since = opt("since")\nif (!since) process.exit(2)\n',
        },
        "expect_none": ["--since"],
    },
    {
        "name": "S7 扫描根目录不存在必须响亮失败",
        "fatal": True,
    },
    {
        # 这一条是**扫描器自己的假阳性**被钉成判据：实测第一版把 6 个活旗标报成了死的，
        # 因为它们出现在 helper 模块的说明里（runner.mjs 讲的是入口 `deep-e2e.mjs` 的用法）。
        # 判据一旦假阳性成串，结局就是被整体关掉——所以把那个形状做成必须不报的用例。
        "name": "S8 对照组：helper 模块转述入口脚本的旗标，不得算成它自己承诺的",
        "files": {
            "entry.mjs": '/**\n * 用法： node entry.mjs --range=1-5\n */\nconst args = process.argv.slice(2)\nif (args.some((a) => a.startsWith("--range="))) go()\n',
            "helper.mjs": "/**\n * 由 entry.mjs 调用；入口支持 `node entry.mjs --range=1-5` 分片。\n */\nexport function run() {}\n",
        },
        "expect_none": ["--range"],
    },
    {
        "name": "S9 入口自己承诺而全树无人读的旗标必须报",
        "files": {
            "entry9.mjs": '/**\n * 用法： node entry9.mjs --frobnicate\n */\nconst args = process.argv.slice(2)\nif (args.includes("--other")) go()\n',
        },
        "expect": ["--frobnicate"],
    },
]


def selftest() -> int:
    import tempfile

    failures: list[str] = []
    for case in SYNTH:
        if case.get("fatal"):
            try:
                scan(os.path.join(tempfile.gettempdir(), "no-such-scan-root-xyz"))
                failures.append(f"{case['name']}: 没有抛错")
            except SystemExit as exc:
                if "[FATAL]" not in str(exc):
                    failures.append(f"{case['name']}: 抛了但不是 FATAL（{exc}）")
            continue
        with tempfile.TemporaryDirectory() as td:
            bodies: dict[str, str] = {}
            for name, body in case["files"].items():
                with io.open(os.path.join(td, name), "w", encoding="utf-8") as fh:
                    fh.write(body)
                bodies[name] = body
            # 下限探针靠真实树满足；合成夹具只有几个文件，直接走单文件判据函数，
            # 但**必须喂同一份"全树"上下文**，否则测的就不是生产路径上的判据。
            tree_text = "\n".join(bodies.values())
            tree_flags: set[str] = set()
            for b in bodies.values():
                tree_flags |= collect_flags(code_only(b))
            findings: list[str] = []
            for name in case["files"]:
                findings.extend(scan_source(name, bodies[name], tree_text, tree_flags))
            text = "\n".join(findings)
            for want in case.get("expect", []):
                if want not in text:
                    failures.append(f"{case['name']}: 应报 {want}，实际 {text!r}")
            for ban in case.get("expect_none", []):
                if ban in text:
                    failures.append(f"{case['name']}: 不得报 {ban}，实际 {text!r}")
    total = len(SYNTH)
    if failures:
        print(f"SYNTH_FAIL e2e_flag_discipline {total} 组：{len(failures)} 条不符")
        for f in failures:
            print(f"  ✗ {f}")
        return 1
    print(f"SYNTH_OK e2e_flag_discipline {total} 组双向（3 条规则各有正反对照 + 一条 FATAL 正控）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=DEFAULT_SCAN_ROOT)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    findings, n = scan(args.root)
    print(f"e2e 旗标纪律扫描：{n} 个 .mjs（根目录 {os.path.relpath(args.root, REPO_ROOT).replace(chr(92), '/')}）")
    for f in findings:
        print(f"  ❌ {f}")
    if findings:
        print(f"⇒ {len(findings)} 处静默无效/重复派发")
        return 1
    print("⇒ 每条承诺的旗标都有读点、每个 CONFIG 写点都有读处、每脚本至多一条 --selftest 派发")
    return 0


if __name__ == "__main__":
    sys.exit(main())
