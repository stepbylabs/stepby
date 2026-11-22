#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""编号条目标题必须独占一行（粘连即红）。

立项（b149 收口人工发现，先量后写）：`AGENTS.md` 里**条目 69 的 (f) 段**与**条目 70 的标题**
挤在同一行（`…编一条豁免，70. **错误体与…"`）。后果不只是渲染：

1. 条目 70 不再处于行首，任何按行首取数的判据（含本工具自己的面自证）永远看不见它
   —— 与前言 ②「判据源缺失必须响亮失败」、⑬「锁的输入必须实测」同族；
2. 读的人（和模型）拿到的上下文里，那条纪律被吞进上一条的句尾，等于没写。

形状选择（两次实测给出，不是推理）：
- 第一版按 `(\\d+\\. \\*\\*)` 找行中命中，全树 **3 处**全是**散文枚举**（`1. 后端理由…；…
  4. **对照组**：…`、RUN-RECIPE 的 `：9. **API 连发段…**`）——把"这句话里有个编号"
  当成"这里粘了一条纪律"，判据每轮产噪声，结局一定是被人放宽（⑯(c)）。
- 现按**条目头的真实形状**匹配：序号 + `**标题**` + `（YYYY-MM-DD 批…固化…）：`。
  标题内部允许出现 `**`/反引号（真实条目里 `import *`、嵌套加粗都存在，第一版把它们
  误判成"不是条目头"，实测面从 20 掉到 17）。
- 真实树断面：158 份 `.md`、行首条目头 23、粘连 0（b149 复测；采集面改用 `md_surface` 派生面，
  原注释里的"166 份"是枚举时代 walk 面把 gitignored 取证件也算进来时的数——抄了就漂，
  所以现在**由 `--gate` 自己打**，注释只作参照）。

面自证：行首条目头低于 `MIN_HEADS` 或 `.md` 份数低于 `MIN_FILES` ⇒ **EXIT=2**（拒绝判据）。
"扫不到"与"扫了且干净"必须在退出码上可区分（⑥/⑬）。
"""

from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys
import tempfile

# Windows 默认 GBK：忘切 UTF-8 会在第一条中文 print 上抛（"门禁发现问题"退化成"门禁自己崩了"）
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 采集面由 `md_surface` 单源给出（本文件原先自带一份 `os.walk` + 目录名黑名单，实测 161 份，
# 与 `md_table_guard` 那份枚举清单（127 份）差 34 份——两份实现必然漂，前言 ㉘；并源后按
# "会被提交的 .md"取到 158 份，那 3 份差额是 gitignored 的取证残渣与生成报告）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import md_surface  # noqa: E402  （同目录兄弟模块；门禁电池按文件路径直接调用本脚本，无包结构）
from md_fence import fenced_lines  # noqa: E402  （b252：围栏判据单一事实源，与另两家共用）

# 条目头的真实形状。标题段用 `(?:(?!\d{1,3}\. \*\*).)` —— 允许 `**`、反引号、`*`，
# 但不得跨过"下一个条目标题"（否则两个条目写在一行时会被吞成一个长标题而漏判粘连）。
ENTRY_HEAD = re.compile(
    r"\d{1,3}\. \*\*(?:(?!\d{1,3}\. \*\*).){6,}?\*\*"
    r"（20\d\d-\d\d-\d\d 批[^）]*固化[^）]*）："
)
LOOKS_LIKE_ENTRY = re.compile(r"^(?:> )?\d{1,3}\. \*\*")

MIN_HEADS = 15   # 真实树断面 23（b149 复测；上限刻意不跟着抬——合法改文档不该变成红）
MIN_FILES = 100  # 真实树断面 158（b149 复测，改用 `md_surface` 派生面之后）；与 `md_surface.MIN_FILES` 同档


def iter_markdown(root: str, min_files: int = 0):
    """采集面由事实派生：仓内**会被提交**的全部 `.md`。

    下限留给调用方：真实树走 `main()`/自检 ⑧ 自己的 `MIN_FILES`，而自检的临时夹具天生只有
    两三个文件，所以这里默认不启用 `md_surface` 的 100 下限（否则"判据自己的夹具形状
    不等于被检对象形状"会当场把自检崩掉——前言 ㉓ 的又一断面，本批实跑抓到）。
    """
    return md_surface.markdown_files(root, min_files=min_files)


def strip_quote(line: str) -> str:
    """去掉 blockquote 前缀；条目行在 AGENTS 里两种写法都出现过（`51. **…**` 与 `> 66. **…**`）。"""
    return line[2:] if line.startswith("> ") else line


def scan_text(text: str):
    """返回 (行首条目头数, [(行号, 命中的条目头片段)])。围栏代码块内的伪条目不参与。"""
    heads = 0
    glued = []
    # b252 G1：围栏判据收敛到 md_fence.fenced_lines 单一事实源。此前本文件自带一份
    # `^\s*(`{3,}|~{3,})` 私有副本（b231 加的），与单源有两处分歧：
    #   ① 少了 b236 的 BOM 前缀 `\ufeff?` ⇒ 首行 BOM + 首行围栏时状态错位（假绿/假红）；
    #   ② opener 强制截成 3 字符 ⇒ 四反引号开启后三反引号被误判闭合（假绿）。
    # 注释虽写"同源"实为复制粘贴——这正是全局铁律"共享工具全部调用方"要抓的第三份副本。
    # 现在直接消费掩码，结构上不再能漂移。
    fenced = fenced_lines(text)
    for idx, raw in enumerate(text.split("\n"), start=1):
        if fenced[idx - 1]:
            # 围栏行本身与其内文都不检测条目
            continue
        line = strip_quote(raw)
        matches = list(ENTRY_HEAD.finditer(line))
        if not matches:
            continue
        if matches[0].start() == 0:
            heads += 1
            rest = matches[1:]
        else:
            rest = matches
        for m in rest:
            glued.append((idx, m.group(0)[:120]))
    return heads, glued


def scan(root: str = ROOT):
    total_heads = 0
    findings = []
    files = 0
    for path in iter_markdown(root):
        try:
            text = io.open(path, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError) as exc:  # 读不到 = 输入坏了，不得当成"没违规"
            print(f"[FATAL] 读不到 {path}: {exc}")
            sys.exit(2)
        files += 1
        heads, glued = scan_text(text)
        total_heads += heads
        for line_no, snippet in glued:
            findings.append((os.path.relpath(path, root).replace("\\", "/"), line_no, snippet))
    return files, total_heads, findings


def selftest() -> int:
    """合成双向：行首合规 / 粘连必抓 / 散文枚举不误报 / 围栏不参与 / 真实树正控 / 临时目录活性 / gitignored 目录不进面。"""
    passed = 0
    failed = []

    def expect(name, text, want_heads, want_glued, must_names=()):
        nonlocal passed
        heads, glued = scan_text(text)
        problems = []
        if heads != want_heads:
            problems.append(f"行首条目头 {heads}，期望 {want_heads}")
        if len(glued) != want_glued:
            problems.append(f"粘连 {len(glued)} 处，期望 {want_glued} 处：{glued}")
        for needle in must_names:
            if not any(needle in s for _, s in glued):
                problems.append(f"失败文案没点名 `{needle}`")
        if problems:
            failed.append(f"{name}: " + "；".join(problems))
        else:
            passed += 1

    # 夹具里的台账引用一律用**裸文件名**：把仓内目录名拼在假文件名前面（`docs/optimization/` + `x.md`）
    # 会被 `recovery_gap.py` 的引用悬挂判据当成真实路径报"未定性"（b89 §16 ② 的同一条，本批第一次
    # 真跑 `recover` 就在自己新写的自检上复发）。
    head = "5. **测试门禁全景的编号条目**（2026-11-02 批一百四十九固化，台账 `x.md` §1）：\n"
    tail = "上一段正文的收尾句。"

    # ① 行首条目头合规（正控）
    expect("① 行首条目头不报", tail + "\n" + head, 1, 0)
    # ② 粘连必须抓到（缺陷形状 = 本批实测那一条：上一句与条目标题同一行）
    expect(
        "② 粘连必须抓到",
        tail + "70. **错误体与“读不出来”的最后一层**（2026-11-02 批一百四十五固化，台账 `x.md` §1）：",
        0,
        1,
        ["错误体"],
    )
    # ③ blockquote 前缀的条目行同样合规
    expect(
        "③ `> N. **` 同样合规",
        "> 6. **带 blockquote 前缀的条目头**（2026-10-31 批一百四十固化，台账 `x.md` §2）：\n",
        1,
        0,
    )
    # ④ 同一条行上第二个条目头也算粘连（两个条目挤一行）
    expect(
        "④ 同行第二个条目头必抓",
        head.rstrip("\n") + "71. **另一个被粘在后面的条目**（2026-11-02 批一百五十固化，台账 `y.md` §1）：\n",
        1,
        1,
        ["另一个"],
    )
    # ⑤ 散文枚举不得误报（三处真实形状，收紧判据的直接原因）
    expect(
        "⑤ 散文枚举不误报",
        "关键三条：1. 后端理由在提示里且**只一条**；2. 同一条追踪号出现在提示里；"
        "3. 页面未被整页卸载；4. **对照组**：`unroute` 后同一按钮仍能下载。\n"
        "**10 轮循环沉淀**：9. **API 连发段必遇 sys_rate_limit 令牌桶 429**（“请求过于频繁”）\n",
        0,
        0,
    )
    # ⑥ 围栏代码块里的伪条目不参与（防"文档举了个例子就判红"）
    expect(
        "⑥ 围栏内不参与",
        "```md\n收尾句。71. **示例标题**（2026-11-02 批一百五十一固化，台账 `x.md` §1）：\n```\n" + head,
        1,
        0,
    )
    # ⑥b b252 G1：文件首字符 BOM + 首行就是围栏开启 —— 旧私有正则 `^\s*` 不匹配 BOM，
    # 围栏开启行被当普通行、其后"围栏内伪条目"被当真条目 ⇒ 假红；修复后复用单源掩码
    # （FENCE_RE 带 `\ufeff?`）应在围栏内忽略该伪条目，只认围栏外的真条目头。
    expect(
        "⑥b 首行 BOM + 首行围栏内伪条目不参与",
        "\ufeff```md\n收尾句。72. **围栏内伪条目**（2026-11-22 批二百五十二固化，台账 `x.md` §1）：\n```\n" + head,
        1,
        0,
    )
    # ⑥c b252 G1：四反引号开启后三反引号不得闭合（旧副本把 opener 截成 3，误判闭合后
    # 把围栏外伪条目当真条目 ⇒ 假红）。单源记完整开启符长度，要求闭合符 >= 4。
    expect(
        "⑥c 长围栏的三反引号行不闭合",
        "````md\n收尾句。73. **长围栏内伪条目**（2026-11-22 批二百五十二固化，台账 `x.md` §1）：\n```\nstill code\n````\n" + head,
        1,
        0,
    )
    # ⑦ 标题里带嵌套加粗/反引号的真实形状必须认出（第一版把这类误判成"不是条目头"）
    expect(
        "⑦ 标题含星号仍认出",
        "54. **“同一模块实例”是打包器的共享单位：`import *` 与 `**嵌套加粗**` 都在标题里**"
        "（2026-10-29 批一百二十一固化，台账 `b121.md` §1）：\n",
        1,
        0,
    )
    # ⑧ 真实树正控：必须"面非空且干净"（只证结论对，不证输入非空的那一半由条数下限承担）
    files, total_heads, findings = scan(ROOT)
    if findings:
        failed.append("⑧ 真实树粘连 " + str(len(findings)) + " 处：" + "; ".join(f"{p}:{l}" for p, l, _ in findings[:5]))
    elif total_heads < MIN_HEADS:
        failed.append(f"⑧ 真实树行首条目头 {total_heads} < {MIN_HEADS} ⇒ 采集面坏了")
    elif files < MIN_FILES:
        failed.append(f"⑧ 只扫到 {files} 份 .md < {MIN_FILES} ⇒ 采集面坏了")
    else:
        passed += 1

    # ⑨ 临时目录：本体读的是文件而不是常量（干净文件不报、粘连文件恰报一次并点名）
    with tempfile.TemporaryDirectory() as tmp:
        # 夹具必须是**一个仓**：采集面单源之后，"会被提交"这件事由 git 回答（`ignored_paths`
        # 在非仓目录上按设计抛 128）。第一版没 git init，自检直接红在 RuntimeError 上——
        # 那是夹具形状与被检对象不符，不是判据坏（前言 ㉓）。
        subprocess.run(["git", "init", "-q", tmp], check=True)
        bad = os.path.join(tmp, "bad.md")
        io.open(bad, "w", encoding="utf-8", newline="\n").write(tail + "70. **被粘连的条目标题**（2026-11-02 批一百四十九固化，台账 `x.md` §1）：")
        good = os.path.join(tmp, "good.md")
        io.open(good, "w", encoding="utf-8", newline="\n").write(head + tail)
        f2, h2, g2 = scan(tmp)
        if f2 != 2:
            failed.append(f"⑨ 临时目录扫到 {f2} 份，期望 2")
        elif len(g2) != 1 or "bad.md" not in g2[0][0]:
            failed.append(f"⑨ 临时目录粘连 {g2}，期望恰 1 处且在 bad.md")
        elif h2 != 1:
            failed.append(f"⑨ 临时目录行首条目头 {h2}，期望 1（good.md 那条）")
        else:
            passed += 1

    # ⑩ gitignored 工作目录不得进采集面，而 `docs/` 下的真文档必须照常进面（本批实测到的形状：
    # 取证件把 `git show HEAD:AGENTS.md` 的副本落在 `_scratch/`，那份副本带着**上一批**的粘连，
    # 于是 `--gate` 红在一个永远不会被提交的文件上——前言 ⑯(c)。方向仍取"宁可多算"：只按目录名
    # 剔 gitignored 的工作目录，其余一律进面，所以这里同时断"面 == 2"，剪多了也会红。）
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        io.open(os.path.join(tmp, "AGENTS.md"), "w", encoding="utf-8", newline="\n").write(head + tail)
        scratch_dir = os.path.join(tmp, "_scratch")
        docs_dir = os.path.join(tmp, "docs")
        os.makedirs(scratch_dir)
        os.makedirs(docs_dir)
        glued = tail + "70. **被粘连的条目标题**（2026-11-02 批一百四十九固化，台账 `x.md` §1）："
        io.open(os.path.join(scratch_dir, "agents-copy.md"), "w", encoding="utf-8", newline="\n").write(glued)
        io.open(os.path.join(docs_dir, "real.md"), "w", encoding="utf-8", newline="\n").write(glued)
        f3, _h3, g3 = scan(tmp)
        if f3 != 2:
            failed.append(f"⑩ 临时树扫到 {f3} 份，期望 2（`_scratch/` 不得进面）")
        elif len(g3) != 1 or "docs" not in g3[0][0]:
            failed.append(f"⑩ 粘连 {g3}，期望恰 1 处且在 docs 目录下的 real.md（真文档不得被一起剔掉）")
        else:
            passed += 1

    total = passed + len(failed)
    print(f"{'SYNTH_OK' if not failed else 'SYNTH_FAIL'} 判定 {total} 条双向（失败 {len(failed)}）")
    for item in failed:
        print(" - " + item)
    return 0 if not failed else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="编号条目标题粘连扫描")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--gate", action="store_true", help="粘连必须为 0，否则退出 1")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    files, total_heads, findings = scan(ROOT)
    if total_heads < MIN_HEADS or files < MIN_FILES:
        print(
            f"[FATAL] 采集面：{files} 份 .md（下限 {MIN_FILES}）/ 行首条目头 {total_heads}（下限 {MIN_HEADS}）"
            " ⇒ 扫描器自己坏了，本轮不作数"
        )
        return 2
    print(f"== 条目粘连扫描：{files} 份 .md / 行首条目头 {total_heads} ==")
    for path, line_no, snippet in findings:
        print(f"  ✘ {path}:{line_no} 条目标题粘在上一句里：…{snippet}…")
    if args.gate and findings:
        print(f"ENTRY_GLUE FAIL：粘连 {len(findings)} 处 ⇒ 该条目既不是列表项，也不按行首取数")
        return 1
    print(f"ENTRY_GLUE {'FAIL' if findings else 'OK'}：粘连 {len(findings)} 处（未独占一行的条目标题）")
    return 1 if (args.gate and findings) else 0


if __name__ == "__main__":
    sys.exit(main())
