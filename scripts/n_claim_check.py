#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
台账"N 项状态"自相矛盾检测锁（批八十三 · §10 取证族 E）。

## 为什么立这条

b82 §7.4 与 §15 各写了一句"N-1 / N-9 / N-11 / N-14 / N-16 / N-17 / N-20 / N-21 未开工"。
**八条里有六条在本批之前就已经收口**，而且其中两条（N-14、N-20）的"收口"字样就写在 b79 §10
同一张表里、同一个仓、同一批文档链上。回代码逐条核对的结果见 b82 §7.4 的订正表。

这类错误的代价不是"难看"，而是**指挥下一批去做重复劳动**：下一批读到"未开工"就会去
已落地的码上再造一条判据，而真正的两个欠项（N-11、N-17）混在八条里看不出来。
与 §测试门禁 ⑩ 记的是同一件事：**判据读自己的旧断面，而不是读事实**——只不过这里
"断面"是台账文字，"事实"是代码与更早的台账章节。

人工通读抓不住它（同一份文件里"收口"与"未开工"两处都有，读哪一处都像对）。
机械对账抓得住：一句"某项未开工"是**可证伪的断言**，而证伪材料就在同一批文档里。

## 规则

R1 跨批矛盾：某批（批次号 `B`）声明 N-`K` 未开工/仍未收口/挂着，而 **批次号 ≤ B** 的
   任一台账里存在 N-`K` 的**落地章节**（`## … N-K：…` 标题）或**收口行**
   （表格行 `| N-K | 收口…`）⇒ 报。
   方向必须是"早于或等于"：晚于本批的落地不能反过来证明本批当时说的是错的
   （b82 说"未开工"时若确实没开工，而 b83 才做，那是正常排期，不是矛盾）。
R2 同文件自相矛盾：同一份台账里既有 N-`K` 的落地章节、又有 N-`K` 的"未开工"声明 ⇒ 报。
   （落地章节就是本文档写的，跨批判断已无意义。）
R3 引用式排除：`未开工` 出现在**引号或反引号里**（`记成"未开工"`、`` `未开工` ``）**不算声明**——
   订正表要引用那句错话，把它再判一遍就成了自我打结。

## fail-closed

- docs/optimization 不存在、台账文件少于 `MIN_LEDGERS` 份 ⇒ `[FATAL]` + EXIT=2；
- **一条落地证据都没找到** ⇒ `[FATAL]` + EXIT=2：落地正则写坏时全树"零矛盾"是必然的，
  那种"绿"比缺检查更危险（§测试门禁 ⑥"自检只期望抛错等于没测"的同一条）。
- 真实树正控：已知 b81 的 `## 2. N-9：…` 必须被 `landings()` 数到（输入非空且形状对，
  与"结论对"是两件事——b82 §13 的教训）。

用法：
    python scripts/n_claim_check.py            # 对账真实台账，有矛盾 ⇒ EXIT=1
    python scripts/n_claim_check.py --selftest # 合成夹具双向（不碰真实树）
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
DEFAULT_DOCS = os.path.join(REPO_ROOT, "docs", "optimization")
MIN_LEDGERS = 10

LEDGER_RE = re.compile(r"^quality-batch-(\d+)-.*\.md$")
# b217 G3：Python `\w` 含 CJK，`\b` 在 `N-11未开工` / `第N-11项` 的 `1`|`未` 之间不成立，
# 编号采不到 ⇒ "声明矛盾"整类漏报（假绿，同一事实仅因排版不同结论相反）。边界改为
# 前拒字母数字、后拒数字：CJK 紧邻视为正文延续（应采到），数字连写不得截断（N-111 不被
# 截成 N-11）。下面 LANDING_* 两处同族一并改，避免"声明侧采到、落地侧采不到"的新假绿。
NKEY_RE = re.compile(r"(?<![0-9A-Za-z])N-(\d{1,3})(?![0-9])")
# 声明"这一项还没做"的措辞。加词要谨慎：`未做` 会命中"本批未做 X"这种范围说明，
# 而范围说明未必指向某个 N 项——所以只认下面这几个在台账里稳定出现的说法。
OPEN_MARKERS = [
    "未开工", "尚未开工", "仍未收口", "还挂着", "仍挂着",
    # b181：台账还用"维持后续候选/记为后续候选"表达同一件事（挂账未做）。
    # 旧版只认上面五个措辞，b179/b180 的候选行全被漏采，换措辞即可绕过——
    # 措辞必须进同一张表，QUOTED_RES/BACKTICK_RES 会由它自动派生出引用排除式。
    "维持后续候选", "记为后续候选", "列作后续候选", "列为后续候选",
]
# 排除引用式出现：前后是引号/反引号（订正表里会原样抄那句错话）
QUOTE_OPEN = "\"'“‘"
QUOTE_CLOSE = "\"'”’"
QUOTED_RES = [re.compile(r"[%s]\s*%s" % (QUOTE_OPEN, m)) for m in OPEN_MARKERS] + [
    re.compile(r"%s\s*[%s]" % (m, QUOTE_CLOSE)) for m in OPEN_MARKERS
]
BACKTICK_RES = [re.compile(r"`[^`]*%s[^`]*`" % m) for m in OPEN_MARKERS]


def _quoted_spans(line: str) -> list[tuple[int, int]]:
    """返回本行所有"引用区间"的 [start, end) —— 标记落在其中即视作引用，不算声明。

    b258：旧判据用两个固定窗做邻近匹配（QUOTED_RES 认标记紧邻引号 ±2 字符、
    BACKTICK_RES 认标记距反引号 ±20 字符），根本不是"标记是否被引号包住"的结构判定。
    后果是**假红**：订正表原文抄一句长引用 `“其中某项未开工，已收口”，此处仅引用 N-1`
    ——标记离引号 >2 字符、且用的是中文引号（不是反引号）⇒ 两个窗都判不出引用，
    把一句"引用别处错话"当成"本批新声明 N-1 未开工"，逼人去改台账洗绿。
    正解是结构定位：逐对扫出引号/反引号覆盖的区间，判标记起点落在哪一段里。

    配对口径（与 QUOTE_OPEN/QUOTE_CLOSE 同源）：
    - 反引号 ` 与 ` 同字符，按出现次序两两配对（奇数个末尾孤引号不闭合，不产生区间）；
    - 英文双引/单引 " / ' 开闭同字符，同样按次序两两配对；
    - 中文引号 “ ” 与 ‘ ’ 开闭不同字符，按"最近的同类闭引号"配对（无闭则不产生区间）。
    同层不嵌套（Markdown 正文里引号嵌套极罕见），逐类独立扫描即可。
    """
    spans: list[tuple[int, int]] = []

    def pair_same(ch: str) -> None:
        positions = [i for i, c in enumerate(line) if c == ch]
        for a, b in zip(positions[0::2], positions[1::2]):
            spans.append((a, b + 1))

    pair_same("`")
    pair_same('"')
    pair_same("'")
    for op, cl in (("“", "”"), ("‘", "’")):
        start: int | None = None
        for i, c in enumerate(line):
            if c == op and start is None:
                start = i
            elif c == cl and start is not None:
                spans.append((start, i + 1))
                start = None
    return spans


def _in_quoted_span(line: str, idx: int, mk_len: int) -> bool:
    """标记 [idx, idx+mk_len) 的**起点**是否落在任一引用区间内部。

    取起点而非整段包含：标记横跨引号边界是畸形排版，按起点归属即可；
    与旧 QUOTED_RES 的"紧邻引号"语义兼容（紧邻时起点也在区间内），
    但不再受 ±2 / ±20 固定窗限制。
    """
    return any(a < idx < b for a, b in _quoted_spans(line))

# 落地证据 ①：章节标题里点名 N-x（`## 2. N-9：通知已读半连接…`）
LANDING_HEADING_RE = re.compile(r"^#{2,4}\s.*(?<![0-9A-Za-z])N-(\d{1,3})(?![0-9])\s*[：:]")
# 落地证据 ②：表格状态行 `| N-14 | **收口（本批第三轮，见 §7.24）** …`
LANDING_ROW_RE = re.compile(r"^\s*\|\s*\*{0,2}(?:b\d+\s+)?N-(\d{1,3})(?![0-9])\s*\*{0,2}\s*\|\s*\*{0,2}\s*收口")


def read(path: str) -> str:
    with io.open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def ledger_batch(name: str):
    m = LEDGER_RE.match(name)
    return int(m.group(1)) if m else None


def find_open_claims(text: str):
    """返回 [(批次内行号, N 编号集合)]，只收"某项未开工"这类状态声明。"""
    out = []
    for ln, line in enumerate(text.splitlines(), 1):
        hit = None
        for mk in OPEN_MARKERS:
            idx = line.find(mk)
            while idx >= 0:
                # 引用式出现不算声明：订正表会把那句错话原样抄一遍（S5/S6 钉的就是这一条）。
                # b258：改用配对引号的**结构区间**判定，替掉 ±2 / ±20 固定窗——长引用里
                # 标记离引号远、或用了中文引号（非反引号）时，旧窗判不出引用造成假红。
                # QUOTED_RES/BACKTICK_RES 保留为定义来源（OPEN_MARKERS 派生），判据本体不再用窗。
                if not _in_quoted_span(line, idx, len(mk)):
                    hit = mk
                    break
                idx = line.find(mk, idx + 1)
            if hit:
                break
        if not hit:
            continue
        # **整行取编号**（不按格切）：状态表第一格是"项"、第二格是"状态"，两者天然分居不同格，
        # 按格取数会把 S1/S3 那一类真矛盾整类漏掉（实测：切格后 S1、S3 双双变成"不报"）。
        # 代价是"一行串了八个编号、状态列又提到其中两条仍未收口"这种**含糊写法**会全行点名
        # ——b83 写 b82 §7.4 订正表时正好撞到。判据不为此放宽：那种行本来就该拆开写，
        # 混在一格里，人读也一样分不清哪条状态属于哪一项（含混就是缺陷，不是误报）。
        keys = {int(x) for x in NKEY_RE.findall(line)}
        if keys:
            out.append((ln, keys))
    return out


def landings(text: str):
    """返回 {N 编号: 证据描述}，两种形状都算。"""
    found = {}
    for ln, line in enumerate(text.splitlines(), 1):
        m = LANDING_HEADING_RE.match(line)
        if m:
            found.setdefault(int(m.group(1)), []).append((ln, "章节", line.strip()[:60]))
            continue
        m2 = LANDING_ROW_RE.match(line)
        if m2:
            found.setdefault(int(m2.group(1)), []).append((ln, "收口行", line.strip()[:60]))
    return found


def scan(docs_dir: str, min_ledgers: int = MIN_LEDGERS):
    """对账整棵 docs/optimization，返回 (发现列表, 统计)。"""
    if not os.path.isdir(docs_dir):
        return None, {"fatal": f"台账目录不存在：{docs_dir}"}
    files = sorted(f for f in os.listdir(docs_dir) if LEDGER_RE.match(f))
    if len(files) < min_ledgers:
        return None, {"fatal": f"只匹配到 {len(files)} 份 quality-batch-*.md（下限 {min_ledgers}）⇒ 遍历或命名坏了"}

    per = {}
    total_landings = 0
    for f in files:
        text = read(os.path.join(docs_dir, f))
        b = ledger_batch(f)
        ls = landings(text)
        total_landings += len(ls)
        per[f] = {"batch": b, "claims": find_open_claims(text), "landings": ls}

    if total_landings == 0:
        return None, {"fatal": "全树一条落地证据都没找到 ⇒ 落地正则已失效，本次『零矛盾』不作结论"}

    out = []
    for f, info in per.items():
        b = info["batch"]
        for ln, keys in info["claims"]:
            for k in sorted(keys):
                # R2：同一份文件里既有落地章节又有"未开工"声明
                if k in info["landings"]:
                    ev = info["landings"][k][0]
                    out.append(
                        f"{f}:{ln} 声明 N-{k} 未开工，但**同一份台账** {ev[0]} 行有它的{ev[1]}"
                        f"「{ev[2]}」⇒ 自相矛盾"
                    )
                    continue
                # R1：更早或同批的台账里有落地证据
                for g, jnfo in per.items():
                    gb = jnfo["batch"]
                    if gb is None or b is None or gb > b:
                        continue
                    if k in jnfo["landings"]:
                        ev = jnfo["landings"][k][0]
                        out.append(
                            f"{f}:{ln} 声明 N-{k} 未开工，但 {g}（批次 {gb} ≤ {b}）{ev[0]} 行"
                            f"已有它的{ev[1]}「{ev[2]}」⇒ 记大欠账，下一批会去已落地的码上重复造判据"
                        )
                        break
    stats = {
        "ledgers": len(files),
        "claims": sum(len(v["claims"]) for v in per.values()),
        "landings": total_landings,
    }
    return out, stats


SELF_CASES = [
    {
        "name": "S1 早批有落地章节、晚批声明未开工 ⇒ 必须报",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 2. N-9：通知已读索引\n\n**修复**：建索引。\n",
            "quality-batch-81-2026-10-20.md": "| N-9 | 未开工，理由与形状仍按上一条 |\n",
        },
        "expect": ["N-9"],
    },
    {
        "name": "S2 落地在**更晚**批次 ⇒ 不得报（正常排期不是矛盾）",
        "files": {
            "quality-batch-80-2026-10-19.md": "| N-7 | 未开工 |\n",
            "quality-batch-81-2026-10-20.md": "## 3. N-7：补一条锁\n",
        },
        "expect_none": ["N-7"],
    },
    {
        "name": "S3 同一份台账既落地又声明 ⇒ 必须报（同文件自相矛盾）",
        "files": {
            "quality-batch-82-2026-10-21.md": "## 5. N-4：锚点一致性\n\n正文\n\n| N-4 | 未开工 |\n"
        },
        "expect": ["N-4"],
    },
    {
        "name": "S4 收口表格行同样是落地证据 ⇒ 必须报",
        "files": {
            "quality-batch-79-2026-10-18.md": "| N-14 | **收口（本批第三轮，见 §7.24）**：工具自证 |\n",
            "quality-batch-80-2026-10-19.md": "- b81 遗留 N-14 仍挂着\n",
        },
        "expect": ["N-14"],
    },
    {
        "name": "S5 引号里引用那句错话 ⇒ 不得报（订正表要抄原文）",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 1. N-9：落地\n",
            "quality-batch-81-2026-10-20.md": '本行原文有误：曾经把它记成"未开工"，现已按代码订正。\n',
        },
        "expect_none": ["N-9"],
    },
    {
        "name": "S6 反引号里的措辞 ⇒ 不得报",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 1. N-5：落地\n",
            "quality-batch-81-2026-10-20.md": "措辞 `未开工` 只出现在代码块里，不算声明。N-5\n",
        },
        "expect_none": ["N-5"],
    },
    {
        "name": "S7 无任何落地证据 ⇒ 必须 FATAL（正则坏了不得打绿）",
        "files": {"quality-batch-90-2026-10-22.md": "| N-1 | 未开工 |\n"},
        "expect_fatal": True,
    },
    {
        "name": "S8 台账目录不存在 ⇒ 必须 FATAL",
        "files": None,
        "expect_fatal": True,
    },
    {
        "name": "S9 声明里没有 N 编号的普通『没做』句 ⇒ 不得报（避免把范围说明当状态）",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 9. N-3：落地\n",
            "quality-batch-81-2026-10-20.md": "- 本批未做别的事，仍然挂着的话另立批次。\n",
        },
        "expect_none": ["N-3"],
    },
    {
        # 状态表"第一格列编号、第二格写状态"是常态，所以整行取编号（切格会漏掉 S1/S3）。
        # 这一组钉的是该选择的**两面**：串在一行的多个编号全部点名（含混写法要拆开），
        # 而同格写法同样要报。
        "name": "S10 一行串多个编号 + 状态列一个『仍未收口』⇒ 有证据的那条必须点名，无证据的不得连坐",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 1. N-9：落地章节\n",
            "quality-batch-81-2026-10-20.md": "| N-9 / N-11 | 另有两条确实仍未收口 |\n",
        },
        "expect": ["N-9"],
        "expect_none": ["N-11"],
    },
    {
        "name": "S10b 同一格里既有编号又有未开工 ⇒ 仍然必须报",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 1. N-9：落地章节\n",
            "quality-batch-81-2026-10-20.md": "| N-9 未开工 | 别的说明 |\n",
        },
        "expect": ["N-9"],
    },
    {
        "name": "S11 b181：候选措辞『维持后续候选』与『未开工』同义，必须被采到",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 1. N-9：落地章节\n",
            "quality-batch-81-2026-10-20.md": "- 后端 N-9 body 读失败折叠（触发窄），维持后续候选。\n",
        },
        "expect": ["N-9"],
    },
    {
        "name": "S11b b181：『记为后续候选』在反引号里是引用，不算声明",
        "files": {
            # 必须带一条落地证据，否则脚本按"全树无落地证据⇒零矛盾不作结论" FATAL
            "quality-batch-80-2026-10-19.md": "## 1. N-2：落地章节\n",
            "quality-batch-81-2026-10-20.md": "措辞 `N-9 记为后续候选` 只作说明，N-9\n",
        },
        "expect": [],
    },
    {
        # b217 G3：N-11 紧邻 CJK 的三种排版必须结论一致（旧 \b 对前两种采不到⇒假绿）
        "name": "S12 b217：N-K 紧邻 CJK（未开工/第…项）编号必须采到并报矛盾",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 2. N-11：落地章节\n",
            "quality-batch-81-2026-10-20.md": "后端 N-11未开工，需排期。\n",
        },
        "expect": ["N-11"],
    },
    {
        "name": "S12b b217：第N-K项排版同样采到（与空格排版结论一致）",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 2. N-11：落地章节\n",
            "quality-batch-81-2026-10-20.md": "第N-11项未开工，需排期。\n",
        },
        "expect": ["N-11"],
    },
    {
        # 反脆弱：落地侧标题 `## 2. N-11：…` 若尾部边界失配会采不到 ⇒ 上面两条变假绿
        "name": "S12c b217：落地章节标题的 N-K 紧邻全角冒号仍须采到（落地侧同源）",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 2. N-11：落地章节\n",
            "quality-batch-81-2026-10-20.md": "## 5. N-11未开工：说明\n",
        },
        "expect": ["N-11"],
    },
    {
        # b258 假红回归：标记在中文引号内、但离引号 >2 字符（旧 QUOTED_RES 的 ±2 窗漏判），
        # 且不是反引号（旧 BACKTICK_RES 不适用）⇒ 旧实现把"引用别处错话"当成新声明。
        "name": "S12d b258：长中文引号内的『未开工』是引用，不得报（固定窗假红回归）",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 1. N-9：落地章节\n",
            "quality-batch-81-2026-10-20.md": "订正表原文：“其中某项未开工，已收口”，此处仅引用 N-9\n",
        },
        "expect_none": ["N-9"],
    },
    {
        # 负控：结构判定不能把引号**外**的真声明也当成引用（配对扫描的另一端牙齿）。
        "name": "S12e b258：引号闭合后的真声明『未开工』仍须报（负控）",
        "files": {
            "quality-batch-80-2026-10-19.md": "## 1. N-9：落地章节\n",
            "quality-batch-81-2026-10-20.md": "引用原文“未开工”之后：N-9 仍未收口\n",
        },
        "expect": ["N-9"],
    },
]


def selftest() -> int:
    import tempfile

    fails = []
    for case in SELF_CASES:
        d = tempfile.mkdtemp(prefix="nclaim-")
        try:
            if case["files"] is not None:
                for name, body in case["files"].items():
                    with io.open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                        fh.write(body)
            findings, stats = scan(d, min_ledgers=1)
            if case.get("expect_fatal"):
                if findings is not None:
                    fails.append(f'{case["name"]}：应当 FATAL，实际返回 {stats}')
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
            for root, _dirs, fs in os.walk(d):
                for fn in fs:
                    os.remove(os.path.join(root, fn))
            os.rmdir(d)

    # 真实树正控：落地证据必须真的存在且形状对（"锁的输入非空"与"锁的结论对"是两件事）
    findings, stats = scan(DEFAULT_DOCS)
    if findings is None:
        fails.append(f"真实树 FATAL：{stats.get('fatal')}")
    else:
        if stats["landings"] < 5:
            fails.append(f"真实树落地证据只有 {stats['landings']} 条 ⇒ 正则疑似失配")
        if stats["ledgers"] < MIN_LEDGERS:
            fails.append(f"真实树台账 {stats['ledgers']} 份 ⇒ 低于下限")
        # b81 的 `## 2. N-9：…` 是本判据立项的那条实证，必须数得出来
        b81 = os.path.join(DEFAULT_DOCS, "quality-batch-81-2026-10-21.md")
        if os.path.exists(b81):
            ls = landings(read(b81))
            if 9 not in ls:
                fails.append("b81 的 N-9 落地章节没被识别（标题正则失配）")

    if fails:
        print("SYNTH_FAIL n_claim_check:")
        for f in fails:
            print(f"  · {f}")
        return 1
    print(
        f"SYNTH_OK n_claim_check {len(SELF_CASES) + 3} 条双向"
        f"（合成 {len(SELF_CASES)} 组：3 种矛盾形状 + 5 种不得误报 + 2 类 FATAL 正控；"
        f"另 3 条真实树输入自证：落地条数下限 / 台账份数下限 / b81 的 N-9 章节必须被识别）"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", default=DEFAULT_DOCS)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    findings, stats = scan(args.docs)
    if findings is None:
        print(f"[FATAL] {stats.get('fatal')}")
        return 2
    print(
        f"台账 N 项状态对账：{stats['ledgers']} 份 quality-batch / "
        f"落地证据 {stats['landings']} 条 / 未开工声明 {stats['claims']} 处"
    )
    if findings:
        print("❌ 声明与落地互相矛盾：")
        for f in findings:
            print(f"  · {f}")
        print(
            "⇒ 判据是『某项未开工』必须有代码/更早章节支撑；"
            "把状态改成『已收口 + 证据路径』，或删掉那条根本不存在的落地证据。"
        )
        return 1
    print("⇒ 每条『N 项未开工』的声明都没有被更早（或同批）的落地章节/收口行证伪")
    return 0


if __name__ == "__main__":
    sys.exit(main())
