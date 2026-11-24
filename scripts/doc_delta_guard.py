#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档差异守卫（批第一百五十六新增，收 N-155-G / N-155-H 两条按实登记）。

## 立的案（两件事同一个形状：**写文档的那只手**能在门禁全绿的情况下毁掉文档）

* **N-155-G**：b155 收口期两次 `Edit` 把 `old_string` 以标题行结尾、`new_string` 没把它带回去，
  吞掉了 `### 6.6 悬挂提交审计` 与一段口径正文。事后实测：**文档族 29 把在那份缺标题的字节上全绿**
  （`mdtable` 只比同表列数、`heading` 判同一文档内 `§编号` 唯一、`docnum` 只读基线行数字、
  `dupdoc` 判"第二份开头 / 整行级粘贴块"——这里是**少**一行，不是多）。
* **N-155-H**：常驻文档里手抄的"某个 e2e 功能有几条判据"（`F162 … 11 条`）没有任何锁看过；
  72(a) 当年立的"现行值今后由工具给"这一半没有落成载体。

## 为什么做成"判 diff"而不是"判语料"

本批把四条候选形态都**量过**才动手（探针 `_scratch/b156_doc_face_probe{1,2,3,4}.py`，只读）：

* 「`## N` / `### N.k` 序号连续」⇒ 91 份台账里 **82 份红**（各批小节数与措辞天然不同）。
* 「子号的父号必须在 `##` 面里」⇒ 几乎每份台账都违反（父节写成 `## 一、` 或根本没有 `## N`）。
* 「裸 `§N.k` 引用按**本文标题面**回查」⇒ 现行文档面 14 处、历史台账面 74 处误报：
  本仓的裸引用绝大多数指**别处**（RUN-RECIPE / deploy/README / 别的台账）。它确实能抓事故
  （把 §6.6 标题删掉 ⇒ 点名 5 处），但代价是每轮产 14 条假红 ⇒ ⑯(c) 禁的负资产。
* 「抄本数与**任一**台账对账」⇒ 50 处抄本里 24 处在历史台账中根本找不到该功能的读数。

共同结论：**事故是"本次写入"的属性，不是"这份文档"的属性**。只有把判据的输入限定在
"本轮相对 HEAD 的差异"上，才能既抓得住形状、又不给下一批造噪声。
本体因此进电池（`docdelta`）——电池的主跑批正好处在"文档已写完、尚未提交"的那一刻，
那正是这一族事故存在的时刻；提交之后差异消失，那一刻它**必须**交回 UNRUN(2) 并写明
需要的动作（"本判据要在提交前跑"），不得把"没东西可判"读成"判过了"（前言 ⑳/⑥）。
常驻的还有 `--selftest`（条数由脚本自打），钉两条判据、三条结局的方向、取数通道，
并且**以真实 argv 把 `main()` 也跑一遍**——只跑函数级用例时，入口里少传一个实参
会让本体崩在 `TypeError` 而自检照常绿（崩栈退出码同样是 1，所以那两条腿同时判
"码对"与"正文里没有 Traceback"）。

## 判什么

* **R1 标题不得静默消失**：差异里被删掉的 markdown 标题行（`##`～`####` + 数字编号），
  要么在**同一文件的新增行**里原样回来（改名/重写），要么在**本批台账的新增行**里被点名
  （写明为什么删）。两者都取不到 ⇒ 红，并打印被删的那一行原文。
* **R2 抄本必须有出处**：`AGENTS.md` / `TESTING.md` 里**相对 HEAD 新出现的**每一句
  `FNNN … N 条`（取 `(功能, 数)` 的**集合差**，而不是扫新增行——表行动辄两万字，改一个字
  git 就把整行算成新增，按行扫会把 6 句存量抄本报成本批新写，那是每轮产噪声的负资产），
  必须能在出处池里找到该功能的逐功能读数且数值对得上；出处池 = **本批台账的新增行** ∪
  工作树上全部在册台账正文（复述上一批的断面不该逼人把别人的读数抄进本批台账）。
  取不到读数 ⇒ 红（先去台账把这一行写下）；取到了但数不对 ⇒ 红并打印两侧数值。
  集合差这一维**只放宽"整行重发"这一种形状**：同一句抄本里改了数（`7` → `9`）仍然必须红——
  那正是 N-155-H 立的事故形状，自检 ⑮ 钉住它。

## 不做什么

* 不判"文档结构应该有哪些节"（那是手抄清单，b155 已按实登记为另一条负资产）。
* 不判存量语料的编号连续性/引用归属（上面四条实测都证伪了）。
* 不写文件、不改 git 状态：全程只读 `git diff` / `git ls-files --others`。
"""

from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys
import tempfile

#: 标题行：`##`~`####` 后跟标题文本。
#:
#: b239：此前是 `^\s*#{2,4}\s+(\d+(?:\.\d+)*)\s+(.*)$`，只认"数字 + 空格 + 文本"一种形态，
#: 于是手册里**最要紧的那些标题**全在采集面之外——`## 1. 后端（stepby-axum）`（数字后带点）、
#: `### A. 架构与资源（…）`、`## 全局铁律（…）`、`### 更多后端命令` 一个都匹配不上。
#: 删掉「全局铁律」整节也照样绿：守卫看不见的标题等于没有守卫。
#: 现在把编号改成**可选**（`1.` / `1.2` 都吸收掉，标题文本仍是不含编号的那一段），
#: 无编号标题按整段文本做键。
HEADING_RE = re.compile(r"^\s*#{2,4}\s+(?:(\d+(?:\.\d+)*)[.、]?\s+)?(\S.*?)\s*$")
#: 抄本形状：`F162 … 11 条`。中间不得越过 `F\d`／换行／竖线／句号，否则会把一句话里的
#: 两个不相干数字粘成一条假抄本（正则口径与 §测试门禁 里"匹配读全文、显示才截断"同源）。
CITE_RE = re.compile(r"F(\d{1,3})((?:(?!F\d|[。\n|])[\s\S]){0,40}?)(\d+)\s*条")
#: 台账里的三种读数写法：`162:11`（逐功能表）、`功能162=11`、`F162 的 11 条`。
#: `162:11` 这一种**只认带"逐功能"标记的行**：台账里同样长得像 `a:b` 的是时刻
#: （`22:08:10` / `窗口 08:02 → 08:40`），不加这一维就会凭空多出几十个假出处
#: （出处集合变宽 ⇒ "抄本有出处"会被一条时间戳满足，判据红在自己身上）。
ATT_PAIR_RE = re.compile(r"(?<![\d:.])(\d{1,3}):(\d{1,3})(?![\d:.])")
ATT_PAIR_LINE_RE = re.compile(r"逐功能|功能\s*\d")
ATT_FUNC_RE = re.compile(r"功能\s*(\d{1,3})\s*[=为:]\s*(\d+)")
ATT_F_RE = re.compile(r"F(\d{1,3})[^\n|]{0,24}?(\d+)\s*条")
LEDGER_DIR = os.path.join("docs", "optimization")
#: 抄本只可能常驻在这两份文档里（第三处一旦出现就要改这张表，改表由判据红出来提醒）。
DOC_FACES = ("AGENTS.md", "TESTING.md")


def utf8_stdio() -> None:
    # Windows 默认 GBK：忘切 UTF-8 的判据脚本会在第一条中文 print 上抛（前言 ⑮ / N-11）。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def git(root: str, *args: str) -> tuple[int, str, str]:
    """跑一条 git 并返回 (退出码, stdout, stderr)。取不到就交回非零码，由调用方决定结局——
    **不得**把"git 报错"折叠成"没有差异"（`NaN > 容差` 恒 false 同族）。"""
    res = subprocess.run(
        ["git", "-C", root, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return res.returncode, res.stdout or "", res.stderr or ""


def parse_diff(text: str) -> tuple[list[str], list[str]]:
    """unified diff ⇒ (新增行, 删除行)，不含 `---`/`+++`/`@@` 与上下文行。"""
    added: list[str] = []
    removed: list[str] = []
    for line in text.split("\n"):
        if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
            continue
        if line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])
    return added, removed


def collect_face(root: str) -> dict[str, dict[str, list[str]]]:
    """本轮差异的采集面：`{相对路径: {"added": […], "removed": […]}}`。

    未跟踪的 `.md`（**本批新建的台账正是这种**）整份算新增行——不这么处理，
    "抄本必须有出处"在新台账第一次提交之前永远找不到出处，判据就会红在自己身上。
    """
    face: dict[str, dict[str, list[str]]] = {}
    rc, out, err = git(root, "diff", "--no-color", "--unified=0", "HEAD", "--", "*.md")
    if rc != 0:
        raise SystemExit(f"[FATAL] `git diff HEAD` 失败（rc={rc}）：{(out + err).strip()[:200]}")
    current = None
    for line in out.split("\n"):
        if line.startswith("+++ b/"):
            current = line[6:].strip()
            face.setdefault(current, {"added": [], "removed": []})
            continue
        if current is None:
            continue
        if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
            continue
        if line.startswith("+"):
            face[current]["added"].append(line[1:])
        elif line.startswith("-"):
            face[current]["removed"].append(line[1:])
    rc, others, err = git(root, "ls-files", "--others", "--exclude-standard", "--", "*.md")
    if rc != 0:
        raise SystemExit(f"[FATAL] `git ls-files --others` 失败（rc={rc}）：{(others + err).strip()[:200]}")
    for rel in others.split("\n"):
        rel = rel.strip()
        if not rel:
            continue
        path = os.path.join(root, rel.replace("/", os.sep))
        try:
            with io.open(path, encoding="utf-8", errors="replace") as fh:
                face.setdefault(rel, {"added": [], "removed": []})["added"].extend(
                    fh.read().split("\n")
                )
        except OSError as e:
            # 列出来却读不到 ⇒ 差异正在被改，本轮不作数（不得按"没有新增行"继续判）
            raise SystemExit(f"[FATAL] 未跟踪文档读不到：{rel}（{e}）")
    return face


def is_ledger(rel: str) -> bool:
    # b315 G3：路径从 LEDGER_DIR 单一事实源派生。此前这里另写一份 "docs/optimization/"
    # 字面量，与 :86 的 LEDGER_DIR 各写一遍——改一处（如迁到 docs/quality-ledger）另一处
    # 仍认旧路径：采集源搬了、分类却说"不是台账"，r1_lost_headings / attestations 静默漏算。
    return rel.replace("\\", "/").startswith(LEDGER_DIR.replace("\\", "/") + "/")


def norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def r1_lost_headings(face: dict[str, dict[str, list[str]]]) -> list[str]:
    """被删标题必须要么在同一文件的新增行里回来，要么在本批台账里被点名。"""
    ledger_added = "\n".join(
        "\n".join(rows["added"]) for rel, rows in face.items() if is_ledger(rel)
    )
    ledger_norm = norm(ledger_added)
    msgs: list[str] = []
    for rel, rows in face.items():
        added_norm = {norm(x) for x in rows["added"]}
        for line in rows["removed"]:
            m = HEADING_RE.match(line)
            if not m:
                continue
            title = m.group(2).strip()
            if norm(line) in added_norm:
                continue  # 原样回来（重写/移动位置），不是消失
            if title and norm(title) in ledger_norm:
                continue  # 本批台账里点名了这条标题 ⇒ 人工交代过
            msgs.append(
                f"{rel}：标题行被删且无人交代 ⇒ 原行 `{line.strip()}`"
                f"（动作：按原样恢复，或在本批台账的新增行里写出「{title}」并说明为什么删）"
            )
    return msgs


def _pair_hits(line: str) -> list[tuple[str, str]]:
    hits: list[tuple[str, str]] = []
    for regex in (ATT_FUNC_RE, ATT_F_RE):
        for m in regex.finditer(line):
            hits.append((m.group(1), m.group(2)))
    if ATT_PAIR_LINE_RE.search(line):
        for m in ATT_PAIR_RE.finditer(line):
            hits.append((m.group(1), m.group(2)))
    return hits


def attestations(root: str, face: dict[str, dict[str, list[str]]]) -> dict[str, set[str]]:
    """能当出处的逐功能读数：`{"162": {"11"}}`（一个功能可能有多个断面，全收）。

    池子取 **本批台账新增行 ∪ 全部在册台账正文**。只取本批新增行会产出一类假红：
    本批在 AGENTS 里**复述**上一批的断面（`F162 的 11 条`确实是 b155 跑出来的），
    而 b156 的台账里没有这一行——判据就会要人把别人的断面抄进本批台账，
    那等于让人为了过闸写一句与本批实测无关的话（前言 ⑯(c)：照提示做就是把事实签反）。
    放宽的只是**出处池**，不是判据方向：仍然只判"本批新引入的 (功能, 数) 对"，
    所以"抄本改了数而任何台账都没这个数"这一族照样红。
    """
    out: dict[str, set[str]] = {}

    def add(line: str) -> None:
        for func, num in _pair_hits(line):
            out.setdefault(func, set()).add(num)

    for rel, rows in face.items():
        if is_ledger(rel):
            for line in rows["added"]:
                add(line)
    ledger_dir = os.path.join(root, LEDGER_DIR)
    try:
        names = sorted(os.listdir(ledger_dir))
    except OSError as e:
        raise SystemExit(f"[FATAL] 台账目录读不到：{ledger_dir}（{e}）——出处池空跑不得读成没有出处")
    seen = {os.path.basename(rel) for rel in face if is_ledger(rel)}
    for name in names:
        if not name.endswith(".md") or name in seen:
            continue
        with io.open(os.path.join(ledger_dir, name), encoding="utf-8", errors="replace") as fh:
            for line in fh.read().split("\n"):
                add(line)
    return out


def claims_in(text: str) -> dict[str, set[str]]:
    """一句 `FNNN … N 条` ⇒ `{功能号: {声称的条数}}`（同一功能可能声称多个数，全收）。"""
    out: dict[str, set[str]] = {}
    for m in CITE_RE.finditer(text):
        out.setdefault(m.group(1), set()).add(m.group(3))
    return out


def head_text(root: str, rel: str) -> str:
    """HEAD 里这份文档的正文；文件在 HEAD 不存在（本批新建）⇒ 空串。
    git 本身报错**不得**折成"HEAD 里没有"（那会把全部抄本读成新增，判据红在自己身上）。"""
    rc, out, err = git(root, "show", f"HEAD:{rel}")
    if rc != 0:
        joined = (out + err).lower()
        if "does not exist" in joined or "pathspec" in joined or "exists on disk" in joined:
            return ""
        raise SystemExit(f"[FATAL] `git show HEAD:{rel}` 失败（rc={rc}）：{(out + err).strip()[:200]}")
    return out


def r2_unattested_claims(root: str, face: dict[str, dict[str, list[str]]]) -> list[str]:
    """本批**新写进**常驻文档的 `FNNN … N 条` 必须有台账读数作证。

    两侧都必须按**语义集合**取，不能按"新增行"取（前言 ⑰：陈旧性只能判语义，不能判字节）：
    本仓的 AGENTS/TESTING 表行动辄两万字，改其中一个字 = 整行重发 ⇒ 行内历史抄本
    （`F149 … 8 条`、`F0 … 1 条`…）会被当成"本批新写的抄本"，实测首跑就产出 **6 条**
    与本次写入无关的假红 ⇒ 按 ⑯(c) 这不是"弱判据"而是每轮产噪声的负资产。
    取 `现在 − HEAD` 的**集合差**之后：原样搬动的抄本不报，**改了数字**的抄本报
    （那是这一族真正要抓的形状：台账断面 11、文档抄成 8）。
    """
    known = attestations(root, face)
    msgs: list[str] = []
    for rel, rows in face.items():
        if os.path.basename(rel) not in DOC_FACES:
            continue
        present = claims_in("\n".join(rows["added"]))
        before = claims_in(head_text(root, rel))
        for func, nums in sorted(present.items()):
            for claimed in sorted(nums - before.get(func, set())):
                got = known.get(func)
                if not got:
                    msgs.append(
                        f"{rel}：本批新抄入 F{func} 的 {claimed} 条，但本批台账里没有 F{func} 的逐功能读数"
                        f"（动作：把 `… {func}:{claimed}` 写进台账的逐功能表，或删掉这句抄本）"
                    )
                elif claimed not in got:
                    msgs.append(
                        f"{rel}：本批新抄入 F{func} 的 {claimed} 条，台账的读数是 {sorted(got)}"
                        f"（两侧必须同数；要么台账是别的断面 ⇒ 改抄本，要么漏写 ⇒ 补台账）"
                    )
    return msgs


def judge(root: str, face: dict[str, dict[str, list[str]]]) -> tuple[list[str], list[str]]:
    return r1_lost_headings(face), r2_unattested_claims(root, face)


def outcome_code(r1: list[str], r2: list[str], face: dict[str, dict[str, list[str]]]) -> int:
    """三条结局的**唯一**来源（打印与判定共用一份，前言 ⑧"标签与计数同源"）。"""
    if r1 or r2:
        return 1
    return 2 if not face else 0


def report(root: str, face: dict[str, dict[str, list[str]]]) -> int:
    touched = sorted(face)
    print(
        f"采集面：本轮未提交差异里 {len(touched)} 份 .md"
        f"（新增 {sum(len(r['added']) for r in face.values())} 行 / "
        f"删除 {sum(len(r['removed']) for r in face.values())} 行）"
    )
    if not touched:
        print(
            "ℹ 没有未提交的 .md 差异 ⇒ **无可判对象**：本判据要在"
            "`git commit` 之前跑（提交之后差异不存在，跑一次等于没跑）"
        )
        return outcome_code([], [], face)
    r1, r2 = judge(root, face)
    for msg in r1:
        print(f"  ❌ [R1 标题静默消失] {msg}")
    for msg in r2:
        print(f"  ❌ [R2 抄本无出处] {msg}")
    print(f"R1 缺失标题 {len(r1)} 处；R2 无出处抄本 {len(r2)} 处")
    code = outcome_code(r1, r2, face)
    if code == 1:
        print("[FATAL] 文档差异里有未被交代的内容消失 ⇒ 先恢复或在台账写明，再提交")
    else:
        print("✅ 差异里没有被静默删掉的标题，抄本逐条有出处")
    return code


# ==================== 自检 ====================


def _git(root: str, *args: str) -> None:
    res = subprocess.run(
        ["git", "-C", root, *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败：{res.stdout}{res.stderr}")


def _make_repo() -> str:
    root = tempfile.mkdtemp(prefix="b156_docdelta_")
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "synth")
    _git(root, "config", "user.email", "synth@example.test")
    os.makedirs(os.path.join(root, LEDGER_DIR), exist_ok=True)
    with io.open(os.path.join(root, "AGENTS.md"), "w", encoding="utf-8") as fh:
        # 基线里就带一条**存量抄本**：它同时是 ⑭/⑮ 两条用例的输入——
        # 同一行后面追加文字（整行重发）不得追溯，改这条抄本的数必须报。
        fh.write("# 手册\n\n旧句一句。F120 的 7 条判据已在册。\n")
    with io.open(os.path.join(root, "guide.md"), "w", encoding="utf-8") as fh:
        fh.write("# 指南\n\n## 6 读数\n\n### 6.6 悬挂提交审计\n\n正文一句。\n")
    with io.open(os.path.join(root, LEDGER_DIR, "quality-batch-999-2000-01-01.md"), "w", encoding="utf-8") as fh:
        fh.write("# 历史台账\n\n## 6 权威读数\n\n旧行。\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    return root


def _write(root: str, rel: str, text: str) -> None:
    with io.open(os.path.join(root, rel.replace("/", os.sep)), "w", encoding="utf-8") as fh:
        fh.write(text)


#: 自检结论行的**接线锚点**：拆成两段写，否则这个字面串就出现在本文件里，
#: `count` 会因为自己的定义行而恒 ≥1（前言 ㉔：正向锚点不得由判据自己的字面量供给）。
_LABEL_CALL_ANCHOR = "print(synth" + "_label("


def synth_label(total: int, failed: list[str], legs: list[tuple[str, bool]]) -> str:
    """自检结论行——**标签由失败清单给**，条数由 legs 自打（前言 ⑧/72(a)）。"""
    group = sum(1 for name, _ in legs if "R1" in name)
    group2 = sum(1 for name, _ in legs if "R2" in name)
    return (
        f"SYNTH_{'FAIL' if failed else 'OK'} 文档差异守卫 {total} 条双向"
        f"（R1 {group} 条 / R2 {group2} 条 / 结局与通道 {total - group - group2} 条）"
    )


def _run_entry(root: str) -> tuple[int, str]:
    """以**真实 argv** 走一遍本体（`--root` 指到合成仓），返回 (退出码, 合并正文)。

    入口必须被跑到而不是只跑到函数：本批把 `root` 一路 thread 进 `report()` 之后，
    `main()` 里那句调用没跟着改，于是函数级用例全绿而本体崩在 `TypeError`。
    Python 崩栈的退出码同样是 1——所以判"红"的方向时必须一起看正文里有没有 Traceback，
    否则"判出违规"与"判据自己崩了"在退出码上逐字节同形（前言 ⑩ 的第三个断面）。
    """
    proc = subprocess.run(
        [sys.executable, os.path.abspath(__file__), "--root", root],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def selftest() -> int:
    legs: list[tuple[str, bool]] = []

    def expect(name: str, failed: bool, msg: str) -> None:
        legs.append((name, failed))
        if failed:
            print(f"  ❌ {name}：{msg}")

    ledger_new = f"{os.path.join(LEDGER_DIR, 'quality-batch-156-2026-11-05.md').replace(os.sep, '/')}"

    # ①–② R1：删标题必须点名；原样恢复必须放行（真实 git 通道，含 diff 解析）
    root = _make_repo()
    _write(root, "guide.md", "# 指南\n\n## 6 读数\n\n正文一句。\n")
    face = collect_face(root)
    r1, _r2 = judge(root, face)
    expect("R1 删标题必须点名", len(r1) != 1, f"实得 {len(r1)} 条：{r1}")
    expect("R1 点名内容含被删行原文", not any("悬挂提交审计" in m for m in r1), f"文案不含标题：{r1}")
    _write(root, "guide.md", "# 指南\n\n## 6 读数\n\n### 6.6 悬挂提交审计\n\n正文一句。\n")
    r1, _r2 = judge(root, collect_face(root))
    expect("R1 恢复后必须放行", bool(r1), f"仍有 {len(r1)} 条：{r1}")

    # ③ R1：改名（旧行删 + 新行加）⇒ 同一文件新增行里"标题文本"没回来，必须点名
    _write(root, "guide.md", "# 指南\n\n## 6 读数\n\n### 6.6 悬挂审计（改名）\n\n正文一句。\n")
    r1, _r2 = judge(root, collect_face(root))
    expect("R1 改名也必须点名（要人在台账交代）", len(r1) != 1, f"实得 {len(r1)} 条：{r1}")

    # ③-bis b239：**无编号标题**与**数字后带点**的标题都必须进采集面。
    # 旧正则只认"数字 + 空格 + 文本"，`## 1. 后端（…）`（编号带点）、`## 全局铁律（…）`
    # （无编号）全在面外 ⇒ 删掉手册里最要紧的一节也照样绿。
    root_h = _make_repo()
    _write(
        root_h,
        "AGENTS.md",
        "# 手册\n\n## 全局铁律（最高优先级）\n\n正文。\n\n## 1. 后端（stepby-axum）\n\n正文。\n",
    )
    _git(root_h, "add", "-A")
    _git(root_h, "commit", "-q", "-m", "headings")
    _write(root_h, "AGENTS.md", "# 手册\n\n正文。\n")
    r1, _r2 = judge(root_h, collect_face(root_h))
    expect(
        "R1 无编号/带点标题被删也必须点名（b239）",
        not (
            len(r1) == 2
            and any("全局铁律" in m for m in r1)
            and any("后端（stepby-axum）" in m for m in r1)
        ),
        f"实得 {len(r1)} 条：{r1}",
    )

    # ④ R1：在**未跟踪的本批台账**里点名 ⇒ 放行（未跟踪整份算新增行，这条腿是承重的）
    _write(root, ledger_new, "# 本批台账\n\n## 6 权威读数\n\n本次把 `悬挂提交审计` 一节并入 §6.5。\n")
    r1, _r2 = judge(root, collect_face(root))
    expect("R1 台账点名后必须放行（未跟踪台账要进采集面）", bool(r1), f"仍有 {len(r1)} 条：{r1}")

    # ⑤–⑦ R2：抄本无出处 ⇒ 红；有出处且同数 ⇒ 放行；有出处但数不对 ⇒ 红
    _write(root, "AGENTS.md", "# 手册\n\n新增 F161 的 8 条判据。\n")
    face = collect_face(root)
    _r1, r2 = judge(root, face)
    expect("R2 台账没写该功能读数时必须红", len(r2) != 1, f"实得 {len(r2)} 条：{r2}")
    _write(root, ledger_new, "# 本批台账\n\n## 6 权威读数\n\n逐功能：161:8\n")
    _r1, r2 = judge(root, collect_face(root))
    expect("R2 出处同数时必须放行", bool(r2), f"仍有 {len(r2)} 条：{r2}")
    _write(root, "AGENTS.md", "# 手册\n\n新增 F161 的 9 条判据。\n")
    _r1, r2 = judge(root, collect_face(root))
    expect(
        "R2 两侧不同数必须红且打印两值",
        not (len(r2) == 1 and "9" in r2[0] and "8" in r2[0]),
        f"实得 {r2}",
    )

    # ⑧ 存量抄本不被追溯：只改台账、AGENTS 一字未动 ⇒ 无判对象
    root2 = _make_repo()
    _write(root2, ledger_new, "# 本批台账\n\n逐功能：161:8\n")
    face2 = collect_face(root2)
    _r1, r2 = judge(root2, face2)
    expect("R2 只判新增行（存量抄本不得追溯）", bool(r2), f"实得 {r2}")

    # ⑨ 采集面必须"没东西可判"与"判过且干净"可区分：空差异要走到那条 ℹ 分支
    root3 = _make_repo()
    face3 = collect_face(root3)
    expect("空差异 ⇒ 采集面为空（不得冒充判过）", bool(face3), f"实得 {sorted(face3)}")

    # ⑩ fail-closed：不是 git 仓 ⇒ 响亮失败，不得返回空集合
    plain = tempfile.mkdtemp(prefix="b156_docdelta_plain_")
    rc = 0
    try:
        collect_face(plain)
        rc = 0
    except SystemExit as e:
        rc = 1
        expect("非 git 仓必须 FATAL 且写明原因", "git diff" not in str(e), f"实得 {e}")
    expect("非 git 仓不得静默返回空采集面", rc != 1, "collect_face 在没有 git 的目录里没抛错")

    # ⑪ 掩码/边界反证：删除行里的 `## 6` 与新增行里的 `## 6` 同处一份文件 ⇒ 移动位置不算消失
    root4 = _make_repo()
    _write(
        root4,
        "guide.md",
        "# 指南\n\n### 6.6 悬挂提交审计\n\n## 6 读数\n\n正文一句。\n",
    )
    r1, _r2 = judge(root4, collect_face(root4))
    expect("标题换位置（同文本回来）不得判红", bool(r1), f"实得 {r1}")

    # ⑫ 三条结局必须互相可区分（⑳/⑥：没跑、跑干净、跑出东西是三种事实）
    code_empty = outcome_code([], [], {})
    expect("空采集面 ⇒ UNRUN(2)，不得读成判过", code_empty != 2, f"实得 {code_empty}")
    code_clean = outcome_code([], [], {"a.md": {"added": ["x"], "removed": []}})
    expect("有差异且判干净 ⇒ 0", code_clean != 0, f"实得 {code_clean}")
    code_red = outcome_code(["x"], [], {"a.md": {"added": ["x"], "removed": []}})
    expect("有违规 ⇒ 1（且优先于'无可判对象'）", code_red != 1, f"实得 {code_red}")
    # 同一枚空采集面走完整条 `report()`：打印与判定必须同一个码（⑧）
    buf = io.StringIO()
    _old, sys.stdout = sys.stdout, buf
    try:
        printed = report(root3, {})
    finally:
        sys.stdout = _old
    expect(
        "report() 在空采集面必须返回 2 且写明需要的动作",
        printed != 2 or "git commit" not in buf.getvalue(),
        f"码={printed} 正文={buf.getvalue()[:80]!r}",
    )

    # ⑬ 出处只能由"逐功能"那一族给：时间串不得顶替读数（否则 F22 会被 22:08 满足）
    root5 = _make_repo()
    _write(root5, "AGENTS.md", "# 手册\n\n新增 F22 的 8 条判据。\n")
    _write(
        root5,
        ledger_new,
        "# 本批台账\n\n22:08:10 起跑，窗口 22:22 → 22:30，另有 22:8 这种写法。\n",
    )
    _r1, r2 = judge(root5, collect_face(root5))
    expect("时间串不得当逐功能读数（无出处必须红）", len(r2) != 1, f"实得 {r2}")
    _write(root5, ledger_new, "# 本批台账\n\n逐功能 22:8\n")
    _r1, r2 = judge(root5, collect_face(root5))
    expect("带'逐功能'标记的读数必须被认作出处（正控）", bool(r2), f"实得 {r2}")

    # ⑭ 存量抄本不得因为"整行重发"被追溯：本仓 AGENTS/TESTING 的表行动辄两万字，
    # 改一个字 = git 把整行算成新增 ⇒ 行里的历史读数若按"新增行"取就会每轮产一堆假红
    # （本批首跑在真树上就产了 6 条：F149/F145/F0…）。取 (功能,数) 的**集合差**才是这条判据的本意。
    root6 = _make_repo()
    _write(root6, "AGENTS.md", "# 手册\n\n旧句一句。F120 的 7 条判据已在册。本批在同一行后面补了一句说明。\n")
    _r1, r2 = judge(root6, collect_face(root6))
    expect("同行追加文字不得把存量抄本变成新抄本（整行重发不是新写）", bool(r2), f"实得 {r2}")

    # ⑮ 同一行里**改了数**必须报：那正是 N-155-H 立的形状（台账断面 7，文档抄成 9）
    _write(root6, "AGENTS.md", "# 手册\n\n旧句一句。F120 的 9 条判据已在册。本批在同一行后面补了一句说明。\n")
    _r1, r2 = judge(root6, collect_face(root6))
    expect(
        "同一条抄本改了数必须红且点名两个数",
        not (len(r2) == 1 and "120" in r2[0] and "9" in r2[0]),
        f"实得 {r2}",
    )

    # ⑯ 复述上一批的断面必须有出处池兜着：历史台账里**已提交**的读数当得出出处。
    # 这条用 F161 而不是 F120——F120 在 HEAD 的 AGENTS 里已经有抄本，(功能,数) 集合差
    # 会先把它消化掉，于是"出处池"这一维**根本不承重**（本批盘上变异 N6 首跑 RC=0 抓出来的）。
    root7 = _make_repo()
    _write(root7, f"{LEDGER_DIR}/quality-batch-999-2000-01-01.md", "# 历史台账\n\n逐功能 161:8\n")
    _git(root7, "add", "-A")
    _git(root7, "commit", "-q", "-m", "history attests 161:8")
    _write(root7, "AGENTS.md", "# 手册\n\n旧句一句。本批新抄一句 F161 的 8 条判据（复述上一批断面）。\n")
    _r1, r2 = judge(root7, collect_face(root7))
    expect("历史台账（已提交、不在差异里）在册的读数当得出处（复述不得判红）", bool(r2), f"实得 {r2}")

    # ⑯b 同一份池子的**反方向**：复述成一个池里没有的数必须红
    # （只证"放行"的腿等于没判这条通道——前言 ⑥：反脆弱必须配正控，两个方向都要）。
    _write(
        root7,
        "AGENTS.md",
        "# 手册\n\n旧句一句。本批新抄一句 F161 的 9 条判据（抄错了）。\n",
    )
    _r1, r2 = judge(root7, collect_face(root7))
    expect(
        "复述成池子里没有的数必须红且点名 161",
        not (len(r2) == 1 and "161" in r2[0]),
        f"实得 {r2}",
    )

    # ⑲ 标签与判定**同源**（前言 ⑧/⑥）。本批第一版把结论行排在失败清单**之前**，
    # 于是七支盘上变异每一支都同时打 `SYNTH_OK` 与 `SYNTH_FAIL`——判绿的通道读哪个词，
    # 决定这把自检是不是恒绿。修法是把标签取法抽成纯函数，两个方向各钉一条，
    # 再钉"自检正文必须经由它"（绕开函数=退回无条件 SYNTH_OK，那条腿必须红）。
    ok_label = synth_label(3, [], [("R1 a", False), ("R1 b", False), ("结局 c", False)])
    fail_label = synth_label(3, ["R1 a"], [("R1 a", True), ("R2 b", False), ("结局 c", False)])
    expect(
        "零失败时标签必须是 SYNTH_OK 且含自打条数",
        not (ok_label.startswith("SYNTH_OK") and "3 条双向" in ok_label),
        f"实得 {ok_label!r}",
    )
    expect(
        "有失败时标签必须是 SYNTH_FAIL（不得先打 OK 再补 FAIL）",
        not fail_label.startswith("SYNTH_FAIL"),
        f"实得 {fail_label!r}",
    )
    with io.open(os.path.abspath(__file__), encoding="utf-8") as fh:
        own = fh.read()
    calls = own.count(_LABEL_CALL_ANCHOR)
    expect(
        "自检结论行必须由 synth_label 给（绕开它=退回无条件 SYNTH_OK）",
        calls != 1,
        f"实得 {calls} 处调用",
    )

    # ⑳ 入口通道自己必须被跑到（前言 ⑩/㉘：函数级用例全绿不等于本体跑得通）。
    # 无未提交差异 ⇒ 2（UNRUN），被吞标题 ⇒ 1 且**不是**崩栈出来的 1。
    root8 = _make_repo()
    rc_clean, out_clean = _run_entry(root8)
    expect(
        "入口在无未提交差异时必须返回 2 而不是崩栈",
        rc_clean != 2 or "Traceback" in out_clean,
        f"码={rc_clean} 正文={out_clean[:120]!r}",
    )
    _write(root8, "guide.md", "# 指南\n\n## 6 读数\n\n正文一句。\n")
    rc_red, out_red = _run_entry(root8)
    expect(
        "入口在被吞标题上必须返回 1（判出来的红，不是自己的栈）",
        rc_red != 1 or "Traceback" in out_red or "悬挂提交审计" not in out_red,
        f"码={rc_red} 正文={out_red[:160]!r}",
    )

    # ㉑ 正控总量：上面的用例数必须真的落进 legs（全写 0 期望的用例行同样打印 SYNTH_OK，前言 ㉖）。
    # 这里是**下限**而不是现行条数——条数一律由末行自打（72(a)：记下来的数漂的时候不报错），
    # 而下限只问一件事："有没有哪条用例算完了却没进 legs"。
    expect(
        "用例总数必须 ≥ 29（含本条；少于此即有用例没落进 legs）",
        len(legs) + 1 < 29,
        f"实得 {len(legs) + 1} 条",
    )
    # ㉒（b315 G3）：is_ledger 必须由 LEDGER_DIR 派生，不得另写路径字面量。
    # 改 LEDGER_DIR 后 is_ledger 对新路径必须认、对旧路径必须不认——这条一旦退化成
    # 写死字面量就会红（正是本轮修的那处漂移）。
    _orig_ledger = LEDGER_DIR
    try:
        globals()["LEDGER_DIR"] = os.path.join("docs", "quality-ledger")
        expect(
            "b315 G3：is_ledger 随 LEDGER_DIR 单一事实源迁移（新路径认/旧路径不认）",
            not is_ledger("docs/quality-ledger/x.md") or is_ledger("docs/optimization/x.md"),
            "is_ledger 写死了旧路径字面量，没有跟随 LEDGER_DIR",
        )
    finally:
        globals()["LEDGER_DIR"] = _orig_ledger

    failed = [n for n, bad in legs if bad]
    print(synth_label(len(legs), failed, legs))
    if failed:
        print(f"SYNTH_FAIL：{failed}")
        return 1
    return 0


def main() -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(description="文档差异守卫（判未提交的 .md 差异）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--root", default=None, help="仓库根（默认由脚本位置反推，不得依赖启动目录）")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    root = args.root or os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    return report(root, collect_face(root))


if __name__ == "__main__":
    raise SystemExit(main())
