#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""手册里的"实测规模数字"必须与代码事实一致（b240）。

## 为什么立这条

`AGENTS.md` 工程硬基线 A.2 长期写着「现 **18 个接线文件 / 23 条接线点**」，
而 b140（看板取数 / 备份下载）、b147（录制回放）、b240（链校验）三次扩员后
代码里是 **21 个接线文件 / 28 条接线点**——手册把"现在有几个闸"说小了一整轮。

这不是排版问题：那段话是**给下一个加资源闸的人看的**。他按 18/23 去核对，
会发现"多出来三行"而怀疑自己改错；反过来，如果他把 `files.len()` 的等式断言
从 21 改成 22 却忘了改手册，下一轮又会看到一份矛盾的事实。b78 已经为
`run-gates` 的 GATES 条数立过同一句话（"条数不在任何注释里手写"），
本脚本把它变成对 `AGENTS.md` 的机械判据。

## 口径（两侧都从**事实**读，不从对方的结论读）

- 代码侧：`stepby-axum/src/common/resource_gate.rs`
  - 接线点数 = `let registry` 段内的 `"HeavyEntry::X",` 条目数（四元组的第二格）
  - 接线文件数 = 该段内 `"src/…​.rs"` 字符串去重后的个数
  - 等式断言 `assert_eq!(files.len(), N)` 里的 N（与上面的文件数互为独立副本）
  - `ENTRY_COUNT`、`HeavyEntry::ALL` 的元素数、`label()` 的分支数
- 文档侧：`AGENTS.md` 的「现 **X 个接线文件 / Y 条接线点**」与「扩到 Z 个」（入口数）

两侧任一读不到 ⇒ `[FATAL]` + EXIT=2：**"扫不到"与"扫了且一致"必须在退出码上可区分**
（AGENTS 门禁前言 ⑥/⑬）。注释必须先剥掉再数——registry 的注释里就引用着
`"HeavyEntry::RecordingReplay"` 这样的字面量，按裸正则数会把注释算成接线点。

用法：
    python scripts/doc_num_guard.py            # 对真实树，不一致 ⇒ EXIT=1
    python scripts/doc_num_guard.py --selftest # 合成夹具双向（不碰真实树）
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
GATE_RS = os.path.join(REPO, "stepby-axum", "src", "common", "resource_gate.rs")
AGENTS_MD = os.path.join(REPO, "AGENTS.md")

#: 手册里的接线规模句。b240 起由本脚本校验；改措辞要连这条正则一起改（`selftest` 会钉住）。
DOC_WIRING_RE = re.compile(r"现\s*\*\*(\d+)\s*个接线文件\s*/\s*(\d+)\s*条接线点\*\*")
#: 入口数句：「b90 扩到 13 个入口，b140/b147/b240 扩到 17 个」——只取最后一个数字。
DOC_ENTRIES_RE = re.compile(r"扩到\s*(\d+)\s*个入口[^\n]*?扩到\s*(\d+)\s*个")
#: 反查表的等式断言
FILES_EQ_RE = re.compile(r"assert_eq!\(\s*files\.len\(\),\s*(\d+)\s*,")
#: 成员数常量
ENTRY_COUNT_RE = re.compile(r"const\s+ENTRY_COUNT:\s*usize\s*=\s*(\d+)\s*;")
#: registry 起点
REGISTRY_START_RE = re.compile(r"let\s+registry\b")
#: 四元组第二格：`"HeavyEntry::X",`
REG_ENTRY_RE = re.compile(r'"HeavyEntry::\w+",')
#: 四元组的文件格
REG_FILE_RE = re.compile(r'"(src/[^"]+\.rs)"')
#: ALL 表内的元素
ALL_ENTRY_RE = re.compile(r"^\s*HeavyEntry::\w+,\s*$", re.MULTILINE)
#: label() 的分支
LABEL_ARM_RE = re.compile(r'HeavyEntry::\w+\s*=>\s*"[\w:.-]+",')


def strip_rust_comments(text: str) -> str:
    """去掉 `//` 与 `/* */` 注释，保留字符串字面量（registry 的条目本身在字符串里）。

    逐字符扫描而不是正则：`"http://x"` 里的 `//` 不是注释，`r#"..."#` 里的 `/*` 也不是。
    这里只需要"别把注释数进去"，所以规则从简：进字符串就照抄到闭合引号（处理 `\\` 转义），
    出字符串才认注释起始。解析不确定时**宁可多留**（多留会多数出条目 ⇒ 更容易红，
    属于 fail-closed 方向；漏剥则会把注释算成事实，那是假绿）。
    """
    out: list[str] = []
    i = 0
    n = len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            # 块注释可能跨行，保留一个换行以免把两行粘成一行
            out.append("\n")
            continue
        out.append(c)
        i += 1
    return "".join(out)


def code_facts(rs_text: str) -> dict:
    """从 resource_gate.rs 提取四处独立事实；任何一处缺失都抛 ValueError。"""
    code = strip_rust_comments(rs_text)
    m = REGISTRY_START_RE.search(code)
    if not m:
        raise ValueError("找不到 `let registry` ⇒ 采集面无法建立")
    end = code.find("];", m.end())
    if end < 0:
        raise ValueError("registry 段没有 `];` 结尾 ⇒ 解析失败")
    block = code[m.end() : end]
    entries = len(REG_ENTRY_RE.findall(block))
    files = len(set(REG_FILE_RE.findall(block)))
    if entries == 0 or files == 0:
        raise ValueError(f"registry 段解析为空（entries={entries}, files={files}）⇒ 判据不作数")

    m_eq = FILES_EQ_RE.search(code)
    if not m_eq:
        raise ValueError("找不到 `assert_eq!(files.len(), N)` ⇒ 等式断言被删/改名")
    files_eq = int(m_eq.group(1))

    m_cnt = ENTRY_COUNT_RE.search(code)
    if not m_cnt:
        raise ValueError("找不到 `const ENTRY_COUNT`")
    entry_count = int(m_cnt.group(1))

    m_all = re.search(r"pub const ALL:\s*\[HeavyEntry;\s*ENTRY_COUNT\]\s*=\s*\[(.*?)\];", code, re.DOTALL)
    if not m_all:
        raise ValueError("找不到 `ALL` 成员表")
    all_len = len(ALL_ENTRY_RE.findall(m_all.group(1)))

    label_arms = len(LABEL_ARM_RE.findall(code))
    if label_arms == 0:
        raise ValueError("`label()` 分支数为 0 ⇒ 解析失败")
    return {
        "entries": entries,
        "files": files,
        "files_eq": files_eq,
        "entry_count": entry_count,
        "all_len": all_len,
        "label_arms": label_arms,
    }


def doc_facts(md_text: str) -> dict:
    """从 AGENTS.md 提取手册自述的两个规模数字。"""
    m = DOC_WIRING_RE.search(md_text)
    if not m:
        raise ValueError("AGENTS.md 找不到「现 **X 个接线文件 / Y 条接线点**」")
    m2 = DOC_ENTRIES_RE.search(md_text)
    if not m2:
        raise ValueError("AGENTS.md 找不到「扩到 N 个入口…扩到 M 个」")
    return {
        "doc_files": int(m.group(1)),
        "doc_entries": int(m.group(2)),
        "doc_entry_count": int(m2.group(2)),
    }


def compare(code: dict, doc: dict) -> list[str]:
    """返回不一致项；空列表 = 一致。每条都点名两侧的实际值。"""
    problems: list[str] = []
    if doc["doc_files"] != code["files"]:
        problems.append(
            f"AGENTS.md 写 {doc['doc_files']} 个接线文件，代码 registry 实测 {code['files']} 个"
        )
    if doc["doc_entries"] != code["entries"]:
        problems.append(
            f"AGENTS.md 写 {doc['doc_entries']} 条接线点，代码 registry 实测 {code['entries']} 条"
        )
    if code["files_eq"] != code["files"]:
        problems.append(
            f"等式断言 `files.len() == {code['files_eq']}` 与 registry 去重文件数 "
            f"{code['files']} 不一致 ⇒ 反查表被改过但等式没重数"
        )
    if code["entry_count"] != code["all_len"]:
        problems.append(
            f"`ENTRY_COUNT = {code['entry_count']}` 与 `ALL` 元素数 {code['all_len']} 不一致"
        )
    if code["label_arms"] != code["entry_count"]:
        problems.append(
            f"`label()` 分支数 {code['label_arms']} 与 `ENTRY_COUNT = {code['entry_count']}` 不一致"
        )
    if doc["doc_entry_count"] != code["entry_count"]:
        problems.append(
            f"AGENTS.md 写「扩到 {doc['doc_entry_count']} 个」入口，代码 `ENTRY_COUNT = {code['entry_count']}`"
        )
    return problems


def read(path: str) -> str:
    with io.open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


# ---------------------------------------------------------------- selftest

#: 合成夹具：与真实文件同形，但数字自洽（用作"应该绿"的正控）。
FIXTURE_RS_OK = """
impl HeavyEntry {
    pub const fn label(self) -> &'static str {
        match self {
            HeavyEntry::A => "a:one",
            HeavyEntry::B => "b:two",
        }
    }
}
const ENTRY_COUNT: usize = 2;
pub const ALL: [HeavyEntry; ENTRY_COUNT] = [
    HeavyEntry::A,
    HeavyEntry::B,
];
#[test]
fn wiring() {
    let registry = [
        (
            // 注释里引用了 "HeavyEntry::B", 这一行不得被数成接线点
            "a:one",
            "HeavyEntry::A",
            "src/handler/a.rs",
            "work_a(",
        ),
        (
            "b:two",
            "HeavyEntry::B",
            "src/handler/b.rs",
            "work_b(",
        ),
        (
            "b:two",
            "HeavyEntry::B",
            "src/handler/c.rs",
            "work_c(",
        ),
    ];
    assert_eq!(files.len(), 3, "反查必须覆盖全部 3 个接线文件");
}
"""

FIXTURE_MD_OK = """
**新增入口的三步不可少**：处理器 `try_enter` 接线（现 **3 个接线文件 / 3 条接线点**，
同一入口可有多处）。**b90 扩到 1 个入口，b240 扩到 2 个**。
"""


def selftest() -> int:
    """双向夹具：正控必须全绿、每个错数字必须被点名（缺一条就是判据没牙齿）。"""
    cases: list[tuple[str, str, str, str]] = []
    code = code_facts(FIXTURE_RS_OK)
    doc = doc_facts(FIXTURE_MD_OK)
    cases.append(("正控：同形自洽夹具", code, doc, ""))

    # 负控 1：注释里的 `"HeavyEntry::B",` 被数进去 ⇒ 接线点 3→4（剥注释失效）
    no_strip = FIXTURE_RS_OK.replace(
        '// 注释里引用了 "HeavyEntry::B", 这一行不得被数成接线点',
        '"HeavyEntry::B",',
    )
    cases.append(
        (
            "负控：注释剥离无效时接线点数漂",
            code_facts(no_strip),
            doc,
            "条接线点",
        )
    )
    # 负控 2：手册写错文件数
    bad_md = FIXTURE_MD_OK.replace("3 个接线文件", "4 个接线文件")
    cases.append(("负控：手册文件数写错", code, doc_facts(bad_md), "个接线文件"))
    # 负控 3：等式断言没重数
    bad_eq = FIXTURE_RS_OK.replace("files.len(), 3", "files.len(), 2")
    cases.append(
        ("负控：等式断言与 registry 不一致", code_facts(bad_eq), doc, "等式断言")
    )
    # 负控 4：入口数与代码不一致
    bad_md2 = FIXTURE_MD_OK.replace("扩到 2 个", "扩到 3 个")
    cases.append(("负控：入口数写错", code, doc_facts(bad_md2), "个」入口"))

    failures: list[str] = []
    for name, c, d, needle in cases:
        problems = compare(c, d)
        if needle == "":
            if problems:
                failures.append(f"{name}: 期望全绿，实际报 {problems}")
        elif not any(needle in p for p in problems):
            failures.append(f"{name}: 期望点名含「{needle}」，实际 {problems}")

    # 解析失败必须抛（而不是静默返回 0 条）
    for name, fn, arg in (
        ("负控：registry 缺失", code_facts, FIXTURE_RS_OK.replace("let registry", "let reg")),
        ("负控：AGENTS 缺口径句", doc_facts, "没有那句话"),
    ):
        try:
            fn(arg)
        except ValueError:
            pass
        else:
            failures.append(f"{name}: 期望 ValueError，实际没抛")

    if failures:
        for f in failures:
            print(f"[SYNTH_FAIL] {f}")
        print(f"❌ selftest {len(failures)} 条不通过")
        return 1
    print(f"✅ selftest {len(cases)} 条双向 + 2 条解析失败夹具全部通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true", help="跑合成夹具（不碰真实树）")
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    try:
        code = code_facts(read(GATE_RS))
        doc = doc_facts(read(AGENTS_MD))
    except (OSError, ValueError) as err:
        print(f"[FATAL] 采集面无法建立：{err} ⇒ 判据不作数（不是「干净」）", file=sys.stderr)
        return 2

    problems = compare(code, doc)
    print(
        f"代码事实：{code['files']} 个接线文件 / {code['entries']} 条接线点 / "
        f"ENTRY_COUNT={code['entry_count']} / ALL={code['all_len']} / label 分支={code['label_arms']}"
    )
    print(
        f"手册自述：{doc['doc_files']} 个接线文件 / {doc['doc_entries']} 条接线点 / "
        f"入口 {doc['doc_entry_count']} 个"
    )
    if problems:
        for p in problems:
            print(f"[FAIL] {p}")
        print(f"❌ {len(problems)} 处手册数字与代码事实不一致")
        return 1
    print("✅ 手册数字与代码事实一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
