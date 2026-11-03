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
`--selftest` 对每个捕获组做 +Δ 变异并要求转红，防止正则失配后"零捕获也打 PASS"。
Δ 由该行的**期望值**反推（恒取 1，只在"文档恰好落后期望值 1"时取 2）——派生行的期望值来自工具，
而一批改了门禁条数的会话里文档现行行天然落后一格，此时恒 +1 会把变异值做成期望值，
自检就红在"变异没被抓到"，把"文档待刷新"报成"判据坏了"（b150 实测，见 bump 的文档）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections import namedtuple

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
#: 动作清单现行行的**行首锚**（AGENTS 门禁表那一行 / TESTING 的"现行基线（b…）"短语）。
#: 抽成常量而不是在六条正则里各写一遍：同一句锚写六遍，改天文档措辞一动就有五条失配，
#: 报出来是"现行行未匹配"（⑩/㉘：同一件事写几遍就有几个严格度）。
ACT_AGENTS_HEAD = r"^\| 动作清单与行内动作面（action-inventory，b87 扩） \| \*\*b\d+ [^：]{0,120}："
ACT_TESTING_HEAD = r"现行基线（b\d+ 收口[^）]*）："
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
    # b89 项 14：**能由工具算出来的数，抄进文档就必须被工具对账**。
    # 门禁条数是每批都会动的一个：AGENTS 前言㉙/悬挂行里写着"电池 65→67→68→70 把"，
    # 而 b89 一次加了 4 把（prodsynth/hygsynth/ifletsynth/hygqualified）——历史行不改（那是事实），
    # 但**现行行**必须由 `run-gates.py --count` 给并且被这一把锁钉住（见 DERIVED）。
    ("gates.countAgents", "门禁电池现行条数（AGENTS.md）",
     r"^\| 门禁电池总条数 \| \*\*(\d+) 把\*\*", re.M, "AGENTS"),
    ("gates.countTesting", "门禁电池现行条数（TESTING.md）",
     r"门禁电池现 (\d+) 把", re.M, "TESTING"),
    # b149 项 24：TESTING.md 的「后端测试与覆盖率现状」「前端测试与覆盖率现状」两条**现行值**
    # 一直没进这张锁。立项不是"想到就加"：另一条线在 b148 把 JSON 刷到 241 文件 / 2253 例，
    # 而 TESTING.md 第 139 行仍写 **235 / 2204**（b144 的断面）——同一事实两处、只有一处被
    # docnum 对账，另一处就漂了 4 批没人看得见。这一族本表前言 ⑰/㉘ 已经记过两次。
    ("backend.libPassed", "后端 lib 通过数（TESTING.md）",
     r"^- `cargo test --lib` 基线 \*\*(\d+) 通过 / \d+ 失败 / \d+ ignored\*\*", re.M, "TESTING"),
    ("backend.ignored", "后端 lib ignored 数（TESTING.md）",
     r"^- `cargo test --lib` 基线 \*\*\d+ 通过 / \d+ 失败 / (\d+) ignored\*\*", re.M, "TESTING"),
    ("frontend.files", "前端单测文件数（TESTING.md）",
     r"^- 共 \*\*(\d+)\*\* 个测试文件、\*\*\d+\*\* 项测试全部通过", re.M, "TESTING"),
    ("frontend.cases", "前端单测用例数（TESTING.md）",
     r"^- 共 \*\*\d+\*\* 个测试文件、\*\*(\d+)\*\* 项测试全部通过", re.M, "TESTING"),
    # b153 项 3 的收尾：`action-inventory` 的**现行基线三量**（页 / 动作 / backlog）此前抄在
    # 两份文档里而**没有任何判据看过一眼**——实测 TESTING.md 那一行停在 b89 的 `56 页 / 404 动作 /
    # backlog 44`，而 AGENTS 现行行已是 b152 的 58/413/42：同一事实两处、漂了两批没人看得见
    # （72(a)「记下来的数漂的时候不报错」在文档面的断面，前两断面是基线断面与派生条数）。
    # 行首锚 `^\|` + `**b<批次> …：` 的取法刻意不写死批次号，也不写死"增量轮/全量轮"字样：
    # 下一批换轮次标签时必须照常命中，否则就是"改文档 ⇒ 判据瞎"（㉖ 的同族）。
    ("action.pages", "动作清单页面数（AGENTS.md）", ACT_AGENTS_HEAD + r"(\d+) 页 /", re.M, "AGENTS"),
    ("action.actions", "动作清单动作总数（AGENTS.md）", ACT_AGENTS_HEAD + r"\d+ 页 / (\d+) 动作 /", re.M, "AGENTS"),
    ("action.backlog", "动作清单待补队列（AGENTS.md）",
     ACT_AGENTS_HEAD + r"\d+ 页 / \d+ 动作 / 覆盖 \d+（[^）]*）/ 点击证据 \d+（[^）]*）/ backlog (\d+)→",
     re.M, "AGENTS"),
    ("action.pages", "动作清单页面数（TESTING.md）", ACT_TESTING_HEAD + r"(\d+) 页 /", re.M, "TESTING"),
    ("action.actions", "动作清单动作总数（TESTING.md）", ACT_TESTING_HEAD + r"\d+ 页 / (\d+) 动作 /", re.M, "TESTING"),
    ("action.backlog", "动作清单待补队列（TESTING.md）",
     ACT_TESTING_HEAD + r"\d+ 页 / \d+ 动作 / \d+ 覆盖（[^）]*）/ 点击证据 \d+ / `\S*` / backlog (\d+) /",
     re.M, "TESTING"),
]

#: (标签, JSON 路径, 取数命令, 参数占位) —— **期望值不来自 JSON，而来自工具本身**。
#: 为什么需要第二类：JSON 是"每批人工实测后写进去的断面"，它只对**跑出来的结果**有效；
#: 而"清单里有多少条门禁"这类数是**代码的事实**，把它抄进 JSON 等于再造第二个事实源
#: （改了 GATES 还得记得改 JSON，忘了就是一次"文档与 JSON 一致但与代码不一致"的假绿）。
#: 所以这一类直接执行工具、取它自己打印的数，再与两份文档的现行行对账。
DERIVED = [
    ("门禁电池条数（run-gates.py --count）", "gates.count",
     ["{py}", "scripts/run-gates.py", "--count"]),
]

#: 受派生项管辖的文档**路径**（同一路径可由多行供给——见 Row 的注释）
DERIVED_DOC_PATHS = [p for (p, _l, _r, _f, _d) in PATTERNS
                     if any(p.startswith(dpath) for (_lb, dpath, _c) in DERIVED)]


#: 一行文档 = 一条 (PATTERNS 下标, JSON 路径, 标签, 所在文档, 实测值)。
#: **按行而不是按路径建集合**：同一个 JSON 路径现在由 AGENTS 与 TESTING 两行供给，
#: 而按路径建字典会让后一行静默覆盖前一行——于是"两份文档抄同一个数、只改对其中一份"
#: 在 compare 里**结构性打不中**（b149 项 24 立项：加进 TESTING 的四行当时一条都没被判）。
Row = namedtuple("Row", "idx path label doc value")


def row_key(row: Row) -> str:
    """问题文案里的行身份：路径 + 所在文档（只写路径会把另一份文档的同一项算成它的账）。"""
    return f"{row.path}（{row.doc}）"


def dig(doc: dict, dotted: str):
    cur = doc
    for key in dotted.split("."):
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def derived_value(cmd: list[str], py: str) -> tuple[int | None, str]:
    """执行工具并取它打印的那一个数（最后一行非空正文必须是纯数字）。

    取不到 ⇒ `(None, 原因)`，调用方必须 FATAL——**"算不出来"不得读成"没有漂移"**
    （前言 ⑧ 的 `NaN > 容差` 恒 false 同族）。
    """
    import subprocess

    argv = [py if part == "{py}" else part for part in cmd]
    try:
        proc = subprocess.run(argv, cwd=REPO, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"执行 {' '.join(argv)} 失败：{exc}"
    if proc.returncode != 0:
        return None, f"{' '.join(argv)} 退出码 {proc.returncode}（stderr: {proc.stderr[-200:]}）"
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if not lines:
        return None, f"{' '.join(argv)} 没打印任何内容"
    tail = lines[-1]
    if not re.fullmatch(r"\d+", tail):
        return None, f"{' '.join(argv)} 最后一行不是纯数字：{tail!r}"
    return int(tail), ""


def extract(texts: dict) -> tuple[list[Row], list[str]]:
    """按**行**返回 (rows, 没匹配到的标签)。每条正则的捕获组 1 就是该行的值。"""
    rows: list[Row] = []
    missing: list[str] = []
    for idx, (path, label, pattern, flags, doc) in enumerate(PATTERNS):
        m = re.search(pattern, texts[doc], flags)
        if not m:
            missing.append(f"{label}（{doc}）")
            continue
        rows.append(Row(idx, path, label, doc, int(m.group(1))))
    return rows, missing


def row_of(rows: list[Row], idx: int) -> Row | None:
    return next((r for r in rows if r.idx == idx), None)


def derived_prefixes() -> list[str]:
    return [dpath for _label, dpath, _cmd in DERIVED]


#: 连续空格下限。正常文档里代码/表格对齐只有几格（b140 实测现值最长串：AGENTS.md 3、
#: TESTING.md 35）；把表格**按最宽单元格补齐**的格式化器会造出成千上万格。b140 实测
#: AGENTS.md 因此膨胀到 1,277,565 字符（70.3% 是空格、最长行 55,254 字符），11 条 `^\|`
#: 锚定的现行行**全部结构性失配** —— 只报"现行行未匹配"就等于把人支使去改数字，
#: 而那 11 条数字当时一个都没错（AGENTS ⑨「错误提示把人支使去把事实签反」）。
PADDING_RUN = 200


def padding_diagnostic(texts: dict) -> list[str]:
    """这两份文档里出现量级空格膨胀就报（不依赖"是否已经把现行行打失配"——那只是症状之一）。"""
    out = []
    for doc, text in texts.items():
        run = max((len(m.group(0)) for m in re.finditer(r" {2,}", text)), default=0)
        if run >= PADDING_RUN:
            out.append(
                f"{doc} 含 {run} 个连续空格 ⇒ 该文档被 markdown 格式化器按最宽单元格对齐过"
                "（`^\\|` 锚定的现行行会因此结构性失配，diff 也不再可读）——"
                "处置：把空白归一，或从索引恢复该文档后重做编辑"
            )
    return out


def is_derived(path: str) -> bool:
    """这一项的期望值**来自工具**而不是 JSON（JSON 里不该有它，也不该由 compare() 判）。"""
    return any(path == p or path.startswith(p) for p in derived_prefixes())


def compare(rows: list[Row], want_of, missing: list[str], source: str = "JSON") -> list[str]:
    """逐**行**判：每行都取自己的期望值，另一份文档的同路径行不得替它顶账。"""
    problems = [f"现行行未匹配：{label}" for label in missing]
    for row in rows:
        if is_derived(row.path):
            continue
        want, why = want_of(row)
        if want is None:
            problems.append(why)
            continue
        if row.value != want:
            problems.append(f"{row_key(row)}: 文档={row.value} / {source}={want}")
    return problems


def want_from_json(js: dict):
    """期望值来自 current-baselines.json（取不到数值 ⇒ 该行必须响亮失败，不得跳过）。"""
    def _get(row: Row):
        v = dig(js, row.path)
        if not isinstance(v, int):
            return None, f"current-baselines.json 缺少数值字段 {row.path}"
        return v, ""
    return _get


def want_from_rows(rows: list[Row]):
    """自检用：期望值 = 未变异的同一批行（按行下标取，所以变异只会点名它自己那一行）。"""
    by_idx = {r.idx: r.value for r in rows}
    def _get(row: Row):
        return by_idx.get(row.idx), ""
    return _get


def derived_want(dpath: str | None) -> int | None:
    """取派生路径当前的工具值（取不到 ⇒ None，调用方按"算不出来"另行处理）。

    自检需要它来反推变异步长（见 bump），`--gate` 与派生项自检另有各自的取数入口，
    三者共用这一条查询而不是各写一份 `next(...)`（同一件事写两遍就有两个严格度）。
    """
    if not dpath:
        return None
    for _lbl, dp, cmd in DERIVED:
        if dp == dpath:
            return derived_value(cmd, sys.executable)[0]
    return None


def derived_problems(rows: list[Row], want: int, prefix: str = "gates.count") -> list[str]:
    """把"能由工具算出来的数"与文档现行行比对（纯函数，自检与 `--gate` 共用一份实现）。

    `DERIVED` 里一条命令可以喂多个文档行（同一事实写两份文档正是本判据要防的形态），
    所以匹配规则按 JSON 路径前缀取（`gates.count*`），并且**逐行都判**。
    """
    out = []
    for row in rows:
        if not row.path.startswith(prefix):
            continue
        if row.value != want:
            out.append(f"{row_key(row)}: 文档={row.value} / 工具(--count)={want}")
    return out


def leaf_paths(doc: dict, pre: str = "") -> list[str]:
    """把 JSON 摊成叶子路径清单（嵌套字典按 `a.b` 记）。"""
    out: list[str] = []
    for k, v in doc.items():
        p = f"{pre}{k}"
        if isinstance(v, dict):
            out += leaf_paths(v, p + ".")
        else:
            out.append(p)
    return out


#: 不落在 PATTERNS 里、但**确实有载体**的键 —— 逐条带理由，与 `SELFTEST_ONLY` 同一取向。
#: 加一条之前先问"谁读它"；答不出就该删键，而不是登记在这里（登记等于承认"基线里可以
#: 放没人消费的数"，而那些数正是本表 72(a) 立的那条纪律要消灭的形状：它漂的时候不报错）。
KEY_CARRIERS = {
    # `source` 由本工具自己打进结论行（每批的断面从这里读得出），且 run_gate 把它缺失当 FATAL。
    "source": "由 --gate 的结论行原样打印，是人看的『这批数字从哪轮来』",
    # `generatedAt` 是落盘时刻，不是测量值；它随每批刷新。
    "generatedAt": "落盘时刻（易变量，不是断面数字）",
}


def unpinned_keys(js: dict) -> list[str]:
    """基线里的每个叶子键必须有**消费它的判据**；没有就是"没有生效路径的数字"。

    立项（b149）：`gates.selftestCount` 与 `gates.batteryPassed` 抄在 JSON 里，而全仓
    （`docnum` 的 PATTERNS、两份文档、所有脚本）对它们**零引用**——实测 selftestCount 停在 47
    而工具早已打 49，batteryPassed 停在 84 而电池是 91。这种数不会让任何门禁变红，
    只会让下一批把它当成现行断面抄进文档（72(a)「批次正文里手抄的条数」的第三个断面，
    前两个是基线断面与派生条数）。
    """
    pinned = {p for (p, _l, _r, _f, _d) in PATTERNS}
    out: list[str] = []
    for path in leaf_paths(js):
        if path in pinned:
            continue
        if path in KEY_CARRIERS:
            continue
        out.append(f"基线键 `{path}` 没有任何判据消费它（既不在 PATTERNS，也不在带理由的例外表里）"
                   f"⇒ 要么给它加一条文档现行行，要么删掉这个键；留着就是下一批的假断面")
    return out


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
    rows, missing = extract(texts)
    # 口径闸排在内容比对之前（⑨）：基线自己少了载体，先命名这件事，
    # 否则报出来的"漂移 N 处"里混着几条永远无法通过的键，人照着提示去改文档数字就是把事实签反。
    shape = unpinned_keys(expected)
    if shape:
        print(f"❌ 基线形状问题 {len(shape)} 处（先修这些，再看内容漂移）：")
        for s in shape:
            print(f"    · {s}")
    problems = shape + compare(rows, want_from_json(expected), missing) + padding_diagnostic(texts)
    # 派生项：期望值来自工具，不来自 JSON
    for label, dpath, cmd in DERIVED:
        want, why = derived_value(cmd, sys.executable)
        if want is None:
            print(f"[FATAL] 派生项「{label}」算不出来：{why} ⇒ 本轮不作数（不得读成「没有漂移」）")
            return 2
        problems += derived_problems(rows, want, dpath)
    if problems:
        print(f"❌ 文档现行基线漂移 {len(problems)} 处：")
        for p in problems:
            print(f"    · {p}")
        return 1
    print(f"✅ 文档现行基线一致（JSON {len([r for r in rows if not is_derived(r.path)])} 项 + "
          f"派生 {len(DERIVED)} 组（覆盖 {len([r for r in rows if is_derived(r.path)])} 个文档行）；"
          f"source={expected['source']}）")
    return 0


def nest(path: str, value: int) -> dict:
    """把一条 `a.b` 路径摊成嵌套字典（自检里造"像 current-baselines.json 的期望值"用）。"""
    keys = path.split(".")
    cur: dict = {}
    out: dict = cur
    for k in keys[:-1]:
        cur[k] = {}
        cur = cur[k]
    cur[keys[-1]] = value
    return out


def merge(*dicts: dict) -> dict:
    out: dict = {}
    for d in dicts:
        for k, v in d.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = merge(out[k], v)
            else:
                out[k] = v
    return out


def bump(texts: dict, idx: int, avoid: int | None = None) -> tuple[dict, int]:
    """对 PATTERNS[idx] 这一行做 +Δ 变异（Δ 由期望值反推，所以变异值永不等于期望值）。

    原先恒取 +1，而**派生行**的期望值来自工具本身（`--count` 现打）。一批改了门禁条数的
    会话里，文档现行行天然落后工具值（b150 实测 文档=94 / 工具=95），+1 恰好把变异值做成
    期望值 ⇒ 对比式无从点名 ⇒ 自检红在「变异没被抓到」，把「文档待刷新」报成「判据坏了」
    ——错误提示把人支使去改判据（前言 ⑨），而那一批真正要做的只是把两行文档改对。
    改法不是放宽判定而是让 Δ 绕开期望值：变异值仍然必须与期望值不同、仍然必须被抓，
    严格度一字未降。
    """
    _path, _label, pattern, flags, doc = PATTERNS[idx]
    text = texts[doc]
    m = re.search(pattern, text, flags)
    if not m or not m.group(1).isdigit():
        raise AssertionError(f"无法对 PATTERNS[{idx}] 做 +Δ 变异（正则失配或捕获组非数字）")
    start, end = m.span(1)
    original = int(m.group(1))
    delta = 2 if avoid is not None and original + 1 == avoid else 1
    one = dict(texts)
    one[doc] = text[:start] + str(original + delta) + text[end:]
    return one, original


def run_selftest() -> int:
    texts = {}
    for doc, p in (("AGENTS", AGENTS), ("TESTING", TESTING)):
        try:
            texts[doc] = open(p, encoding="utf-8").read()
        except OSError as exc:
            print(f"SYNTH_FAIL 读不到 {doc} 文档 {p}：{exc}")
            return 1
    rows, missing = extract(texts)
    if missing:
        print(f"SYNTH_FAIL 现行行未匹配：{missing}")
        return 1
    if len(rows) != len(PATTERNS):
        print(f"SYNTH_FAIL 只解析出 {len(rows)}/{len(PATTERNS)} 行")
        return 1
    base_want = want_from_rows(rows)
    # 每个捕获组做 +Δ 变异：任何一条数字被改动都必须被抓到
    for row in rows:
        _path, label, pattern, flags, doc = PATTERNS[row.idx]
        # 派生行的期望值来自工具，必须**先**取到它，Δ 才绕得开（见 bump 的文档）
        dpath = next((dp for (lbl, dp, cmd) in DERIVED if row.path.startswith(dp)), None)
        want = derived_want(dpath) if dpath else None
        try:
            mutated, original = bump(texts, row.idx, avoid=want)
        except AssertionError as exc:
            print(f"SYNTH_FAIL {exc}")
            return 1
        mutated_rows, mutated_missing = extract(mutated)
        got = row_of(mutated_rows, row.idx)
        if mutated_missing or got is None or got.value == original:
            print(f"SYNTH_FAIL {label} 的 +Δ 变异没有被解析层抓到")
            return 1
        # 对比式也必须点名**这一行**（防止"解析变了但 compare 没比"），而且必须带着文档名——
        # 只点名路径会把另一份文档的同一项算成它的账（b149 项 24 的洞就长在这里）。
        # 派生项走 derived_problems（它的期望值不来自 JSON，compare() 刻意跳过它）——
        # 这一支如果错用到 compare() 上，自检会红在"没被抓到"，而那恰恰是设计如此（b89 项 14）。
        if is_derived(row.path):
            problems = derived_problems(mutated_rows, want, dpath)
        else:
            problems = compare(mutated_rows, base_want, [], source="未变异基准")
        if not any(row_key(row) in x for x in problems):
            print(f"SYNTH_FAIL {label} 的 +Δ 变异没有被对比式点名到行（身份 = {row_key(row)}）")
            return 1
    # 采集面自证：同一路径由几行供给、是不是**两份文档各一行**（这一改的全部意义在这里）
    by_path: dict[str, list[Row]] = {}
    for r in rows:
        by_path.setdefault(r.path, []).append(r)
    dup_paths = sorted(p for p, lst in by_path.items() if len(lst) >= 2 and not is_derived(p))
    if not dup_paths:
        print("SYNTH_FAIL 采集面里没有一条「同一路径由两行供给」的样例 ⇒ "
              "按行判与按路径判没有区别，这一改没有载体（不得读成通过）")
        return 1
    # 只改**前一行**（PATTERNS 里 AGENTS 在前、TESTING 在后）必须照样被抓：
    # 旧的 `found[path] = …` 写法下，后一行覆盖前一行 ⇒ 这一支**结构性打不中**，
    # 于是"给 TESTING.md 加进四行"等于什么都没判（b149 项 24 立项时的实测形状）。
    victim_path = dup_paths[0]
    victim = by_path[victim_path][0]
    if victim.doc != "AGENTS":
        print(f"SYNTH_FAIL {victim_path} 的第一行不在 AGENTS（实际 {victim.doc}）⇒ "
              "夹具的「前一行会被后一行覆盖」这一前提变了，这条用例判的不再是那件事")
        return 1
    js_like = merge(*[nest(r.path, r.value) for r in rows])
    pre = compare(rows, want_from_json(js_like), [])
    if any(row_key(victim) in x for x in pre):
        print(f"SYNTH_FAIL 夹具的期望值本身就和 {row_key(victim)} 不一致 ⇒ "
              f"这条用例分不出'变异被抓'与'文档本来就漂'（已有问题：{pre}）")
        return 1
    mutated2, _ = bump(texts, victim.idx)
    rows2, missing2 = extract(mutated2)
    if missing2:
        print(f"SYNTH_FAIL 只改 {row_key(victim)} 却打失配了别行：{missing2}")
        return 1
    problems2 = compare(rows2, want_from_json(js_like), [])
    # 只允许**新增**一条，且新增的那一条必须是被动过的这一行；同路径的另一行（另一份文档）
    # 一字未改，绝不能被算进账（那正是旧的按路径建字典会做的事）。
    new_only = [x for x in problems2 if x not in pre]
    if len(new_only) != 1 or row_key(victim) not in new_only[0]:
        print(f"SYNTH_FAIL 同一路径两行时只改前一行必须**新增**点名它自己那一行，"
              f"实测新增={new_only}（另有既存问题 {len(pre)} 条不参与本判据）")
        return 1
    for other in by_path[victim_path][1:]:
        if any(row_key(other) in x for x in problems2):
            print(f"SYNTH_FAIL 没动过的 {row_key(other)} 被算进了 {row_key(victim)} 的账")
            return 1
    # 派生项（b89 项 14）：期望值来自工具，所以它必须**独立**被证伪三件事
    for label, dpath, cmd in DERIVED:
        want, why = derived_value(cmd, sys.executable)
        if want is None:
            print(f"SYNTH_FAIL 派生项「{label}」取不到数：{why}")
            return 1
        managed = [r for r in rows if is_derived(r.path) and r.path.startswith(dpath)]
        if not managed:
            print(f"SYNTH_FAIL 派生项「{label}」一个文档行都没管到（= 写了没接线）")
            return 1
        if want <= 0:
            print(f"SYNTH_FAIL 派生项「{label}」算出 {want}（非正数说明工具输出坏了，不得据此判一致）")
            return 1
        # ① 两条腿都得管：只改一份文档的现行行必须被抓（同一事实写两份，漏一份就是白写）
        for probe in managed:
            one, _ = bump(texts, probe.idx, avoid=want)
            got_rows, _ = extract(one)
            hit = derived_problems(got_rows, want, dpath)
            if not any(row_key(probe) in x for x in hit):
                print(f"SYNTH_FAIL 派生行 {row_key(probe)} 的 +Δ 变异没有被 derived_problems 点名")
                return 1
            # ② 这一支的红**不来自** compare()（JSON 里根本没有这个字段）⇒ 两条通道确实分开
            if any(row_key(probe) in x for x in compare(got_rows, base_want, [])):
                print(f"SYNTH_FAIL 派生行 {row_key(probe)} 竟然被 compare() 抓到了（说明 JSON 里混进了派生字段）")
                return 1
        # ③ b150 立的新腿：**强制造出**「文档行恰好落后工具值 1」的形状（不依赖当前文档漂着），
        #    新口径必须照常点名，而旧口径（恒 +1）必须**抓不到**——两侧都对，才证明 Δ 这一步是承重的
        #    （前言 ⑥：反脆弱用例要配一条期望成功的正控；这里两条方向相反的用例同判一件事）。
        probe = managed[0]
        _p, _l, pattern, flags, doc = PATTERNS[probe.idx]
        base_text = texts[doc]
        m0 = re.search(pattern, base_text, flags)
        if not m0 or not m0.group(1).isdigit():
            print(f"SYNTH_FAIL 造不出落后一格的夹具：{dpath} 的现行行在 {doc} 里解析不出数字")
            return 1
        s0, e0 = m0.span(1)
        stale_texts = dict(texts)
        stale_texts[doc] = base_text[:s0] + str(want - 1) + base_text[e0:]
        stale_rows, stale_missing = extract(stale_texts)
        stale_probe = row_of(stale_rows, probe.idx)
        if stale_missing or stale_probe is None or stale_probe.value != want - 1:
            print(f"SYNTH_FAIL 落后一格的夹具没造出来（实得 "
                  f"{stale_probe.value if stale_probe else '解析失败'}，期望 {want - 1}）")
            return 1
        one_new, _ = bump(stale_texts, probe.idx, avoid=want)
        got_rows, _ = extract(one_new)
        if not any(row_key(probe) in x for x in derived_problems(got_rows, want, dpath)):
            print(f"SYNTH_FAIL 「文档落后工具值 1」时新口径没点名 {row_key(probe)}（Δ 没绕开期望值）")
            return 1
        one_old, _ = bump(stale_texts, probe.idx, avoid=None)
        got_rows_old, _ = extract(one_old)
        if any(row_key(probe) in x for x in derived_problems(got_rows_old, want, dpath)):
            print(f"SYNTH_FAIL 旧口径（恒 +1）在落后一格的形状下竟然抓到了 {row_key(probe)} "
                  f"⇒ 这条腿没有载体，新加的 Δ 是在防一件不会发生的事")
            return 1
        # ④ 取不到数必须走 FATAL 而不是"跳过这一项"：拿一条不存在的命令验证那一支活着
        bogus, why2 = derived_value(["{py}", "scripts/definitely_not_a_real_gate.py", "--count"],
                                    sys.executable)
        if bogus is not None or not why2:
            print("SYNTH_FAIL 派生命令失败时没有回 (None, 原因)（'算不出来'会被读成'没有漂移'）")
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
    # 空白膨胀诊断（b140）三条腿：干净文档必须一个字都不说（否则下限就成了每轮噪声源），
    # 量级膨胀必须报，而阈值之下必须不报。插入锚点行不存在时自检先红在"夹具没造出来"，
    # 不得退化成"没报 ⇒ 通过"（AGENTS ⑥「否定面必须先证明 X 那行真在采集面里」）。
    pad_now = padding_diagnostic(texts)
    if pad_now:
        print(f"SYNTH_FAIL 现行文档本该没有量级空格膨胀，却报了出来：{pad_now}")
        return 1
    anchor = "| 门禁 | 基线 | 说明 |"
    for total, name in ((PADDING_RUN, "bloated"), (PADDING_RUN - 1, "near")):
        # 锚点前面那个 `| ` 的单空格会和补齐**连成一串**，所以插入量 = 目标 run - 1；
        # 更要紧的是别信算术、信实测：造完直接量最长串，与预期不符就先红在夹具上
        # （第一次写这里就是按"插入 N 格"理解的，实测 199 格那一支被报成膨胀 —— 差的就是那 1 格）
        probe = dict(texts)
        probe["AGENTS"] = texts["AGENTS"].replace(anchor, "| " + " " * (total - 1) + "| 基线 | 说明 |", 1)
        if probe["AGENTS"] == texts["AGENTS"]:
            print(f"SYNTH_FAIL 夹具没往 AGENTS.md 插入空格串（锚点行 {anchor!r} 不在文档里 ⇒ 自检输入坏了）")
            return 1
        made = max((len(m.group(0)) for m in re.finditer(r" {2,}", probe["AGENTS"])), default=0)
        if made != total:
            print(f"SYNTH_FAIL 夹具造出的最长空格串是 {made}，预期 {total} ⇒ 锚点形状变了，这两条用例判的不是设计的那样")
            return 1
        got = [x for x in padding_diagnostic(probe) if "AGENTS" in x]
        if name == "bloated" and not got:
            print(f"SYNTH_FAIL 造出的 {total} 格空格膨胀没被抓到（诊断恒绿的形状）")
            return 1
        if name == "near" and got:
            print(f"SYNTH_FAIL 阈值以下（{total} 格）竟然报了 —— 这条下限会变成每轮噪声")
            return 1
    # 基线键必须有载体（b149 项 31）三条腿：真实 JSON 当前必须 0 条（否则每轮噪声）、
    # 注入一个未在册的键必须被点名、而**已在册的键与带理由的例外键不得被顺带报出**
    # （后一条防"unpinned 退化成报所有键"——那样它就是把判据关掉的那条腿的反面：恒红）。
    shape_now = unpinned_keys(json.load(open(BASELINES, encoding="utf-8")))
    if shape_now:
        print(f"SYNTH_FAIL 现行基线本该 0 条无载体键，却报了出来：{shape_now}")
        return 1
    probe_keys = merge(nest("main.features", 1), nest("gates.not_a_real_reading", 1))
    shape_hit = unpinned_keys(probe_keys)
    if not any("gates.not_a_real_reading" in x for x in shape_hit):
        print(f"SYNTH_FAIL 注入的无载体键没被点名（实得 {shape_hit}）")
        return 1
    if any("main.features" in x for x in shape_hit):
        print("SYNTH_FAIL 已在册的键被报成无载体（判据退化成'报所有键'）")
        return 1
    if any("source" in x for x in unpinned_keys({"source": "x", "generatedAt": "y", "main": {"zzz": 1}})):
        print("SYNTH_FAIL 带理由的例外键被报出（例外表没生效）")
        return 1
    print(f"SYNTH_OK 文档现行基线锁 {len(PATTERNS)} 项（两份文档），逐项 +Δ 变异（Δ 由期望值反推，恒不等于期望值）均被抓到，缺行响亮失败，"
          f"空白膨胀双向 {PADDING_RUN}/{PADDING_RUN - 1} 格各归其位，"
          f"基线键载体对账双向（未在册必点名 / 在册与例外不报）")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--gate", action="store_true", help="与 JSON 对账（默认行为）")
    args = parser.parse_args()
    return run_selftest() if args.selftest else run_gate()


if __name__ == "__main__":
    sys.exit(main())
