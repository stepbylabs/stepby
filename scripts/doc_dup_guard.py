#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""doc_dup_guard.py —— 文档"整篇被复制"的常驻判据（批一百四十九立）

为什么需要：b149 收口期我用 `str.replace(old, new)` 往 `AGENTS.md` 的一行里插入一段文本，
而替换串里出现了 `$` 紧跟反引号——JS 把它当成 **`$\`` = "匹配点之前的整段原文"** 展开，
于是文档前缀被注入了多份，`AGENTS.md` 从 973 行变成 3896 行（+833,904 字符）。
**既有文档族对这一维的可见性是本批逐把实测的**（用同一形状重建损坏样本后跑各自真实的取数
函数，见台账 b149 §9.1）：`md_table_guard` **0 处**（它只比同一表内列数）；
`doc_heading_guard` **0 处**且 `any_headings(损坏样本) == 0` —— `AGENTS.md` 本来就没有
`§x.y` 式编号标题，这条判据在这个文件上**结构上打不中**（㉜(a)：永远匹配不到的判据与天天
在用的判据在报告里逐字节同形）；`doc_entry_glue_scan` 只报样本**自带**的那条既有粘连，
没把"文档被复制"报出来；而 `docnum` **不是绿、是红在错的方向**——它按 `re.search` 取第一个
现行行，在损坏样本上抽到的是被复制进来的**旧断面**（`门禁电池=85`、`后端 lib=2078`），
提示语读起来像"文档忘了刷新"，照做就是把上一批的数字签回现行行（前言 ⑨ 在文档族上的断面）。
这条判据补的就是那一面：**文档自己不该出现第二份开头**。

判据（两腿，方向都是"重复即红"）：
  D1  文档的**首个非空行**在全文必须恰好出现 1 次 —— 它标记文档开头，前缀型注入必然让它多次出现。
  D2  任意**长度 ≥400 字符的行**在全文出现 >1 次即红 —— 长行是台账/门禁表的主要载体，
      整段被复制时最先露馅的就是它；阈值 400 由实测语料定（158 个文件 0 处违反；采集面 b149 起改用 `md_surface` 派生面，
      从枚举的 127 份宽到 158 份之后阈值仍未被任何真文档触及）。

为什么不加第三条"连续 k 行完全相同"：实测同一语料 k=6 有 3 处**合法**重复
（`docs/optimization/mode-matrix-2026-10-05.md` 的对照表段落），k=10 恰好为 0 ——
一条余量不足的门禁就是给下一批制造误报，而误报的结局是被放宽（AGENTS ⑯(c)）。
已知局限按实登记：**每行都 <400 字符、且文档首行没被复制的第二份正文**不在这一把尺的视野里。

用法：
    python scripts/doc_dup_guard.py                      # 缺省语料同 md_table_guard
    python scripts/doc_dup_guard.py --selftest           # 合成双向（条数由脚本自打）
    python scripts/doc_dup_guard.py --gate               # 判定；语料坏 ⇒ EXIT=2（UNRUN）
退出码：0 = 干净；1 = 有重复；2 = 输入坏了（语料缺失 / 文件数低于下限 / 文件读不到）。
"""

from __future__ import annotations

import argparse
import io
import os
import sys

# 长行阈值：实测语料（158 个 Markdown，b149 复测）0 处违反，留一条腿的余量而不贴边。
LONG_LINE_MIN = 400
# 语料下限：文件数低于它 ⇒ "扫得少"与"干净"同形，必须响亮失败（AGENTS ②/⑥）。
MIN_CORPUS_FILES = 80


def default_targets(root: str) -> list[str]:
    """语料与 md_table_guard 同源（同一件事写两份必然漂，AGENTS ㉘）。"""
    sys.path.insert(0, os.path.join(root, 'scripts'))
    import md_table_guard  # noqa: E402

    return md_table_guard.default_targets(root)


def read_lines(path: str) -> list[str]:
    with io.open(path, encoding='utf-8', newline='') as f:
        text = f.read()
    return text.replace('\r\n', '\n').replace('\r', '\n').split('\n')


def scan(path: str) -> list[str]:
    """返回该文件的红项文案（空表 = 干净）。"""
    out: list[str] = []
    lines = read_lines(path)
    first = next((l for l in lines if l.strip()), '')
    if first:
        n = lines.count(first)
        if n > 1:
            out.append(f'D1 首行在全文出现 {n} 次（应恰好 1 次）：{first[:60]!r}')
    counts: dict[str, int] = {}
    for l in lines:
        if len(l) >= LONG_LINE_MIN:
            counts[l] = counts.get(l, 0) + 1
    for l, n in counts.items():
        if n > 1:
            out.append(f'D2 长行（{len(l)} 字符）重复 {n} 次：{l[:60]!r}')
    return out


def run(targets: list[str]) -> tuple[int, int, list[str]]:
    bad_files = 0
    findings: list[str] = []
    for f in targets:
        hits = scan(f)
        if hits:
            bad_files += 1
            for h in hits:
                findings.append(f'{os.path.relpath(f, os.getcwd())}: {h}')
    return len(targets), bad_files, findings


def selftest() -> int:
    import tempfile

    ran = 0
    failed: list[str] = []

    def check(name: str, ok: bool, detail: str = '') -> None:
        nonlocal ran
        ran += 1
        if not ok:
            failed.append(f'{name}（{detail}）')

    clean = '# 标题行\n\n正文一段。\n' + ('x' * 500 + '\n') + '尾巴\n'
    dup_head = '# 标题行\n\n正文一段。\n' + ('x' * 500 + '\n') + '# 标题行\n\n正文一段。\n'
    dup_long = '# 标题行\n\n' + ('y' * 500) + '\n中间\n' + ('y' * 500) + '\n'
    # 短行重复**不得**误报（mode-matrix 那类合法对照表就是这一形状）
    short_repeat = '# 标题行\n\n' + ('| a | b |\n' * 30) + '尾巴\n'
    # 首行是空行时，判据取"首个非空行"而不是第一行
    lead_blank = '\n\n# 真实开头\n正文\n' + ('# 真实开头\n正文\n')

    with tempfile.TemporaryDirectory() as d:
        cases = {
            '干净文档必须放行': (clean, 0),
            '首行被复制必须红（本批事故形状）': (dup_head, 1),
            '长行重复必须红': (dup_long, 1),
            '短行整段重复不得误报': (short_repeat, 0),
            '前置空行时取首个非空行': (lead_blank, 1),
        }
        for name, (text, expect) in cases.items():
            p = os.path.join(d, 't.md')
            with io.open(p, 'w', encoding='utf-8', newline='') as f:
                f.write(text)
            got = len(scan(p))
            check(name, got == expect, f'期望红项 {expect}，实际 {got}')

        # 活体正控：真实语料必须**扫得到**且当前为干净（"一条都没扫到"与"干净"不同形）
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        targets = default_targets(root)
        check('真实语料条数不得低于下限', len(targets) >= MIN_CORPUS_FILES, f'实际 {len(targets)}')
        total, bad, findings = run(targets)
        check('真实语料当前必须干净', bad == 0, f'红文件 {bad}：{findings[:2]}')

        # 反证：读不到的文件必须红而不是静默通过（fail-closed）
        missing = os.path.join(d, 'nope.md')
        try:
            scan(missing)
            check('文件读不到必须抛错而不是返回空表', False, '没有抛')
        except OSError:
            check('文件读不到必须抛错而不是返回空表', True)

        # 阈值边界：399 字符的重复行不得报（阈值是"长行"，不是"任何行"）
        edge = '# 标题\n' + ('z' * 399) + '\n中间\n' + ('z' * 399) + '\n'
        pe = os.path.join(d, 'edge.md')
        with io.open(pe, 'w', encoding='utf-8', newline='') as f:
            f.write(edge)
        check('未达阈值的重复行不得报', len(scan(pe)) == 0, f'实际 {len(scan(pe))}')

    if failed:
        print('SYNTH_FAIL 文档整篇重复判据 ' + str(len(failed)) + ' 条：')
        for f in failed:
            print('  · ' + f)
        return 1
    print(f'SYNTH_OK 文档整篇重复判据 {ran} 条双向（D1 首行 / D2 长行 / 短行不误报 / 前置空行 / 阈值边界 / 活体语料正控 / 读不到必抛）')
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('files', nargs='*')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(root)
    targets = args.files or default_targets(root)
    if not targets:
        print('[FATAL] 语料为空 ⇒ 本判据没有跑，不得读成"通过"', file=sys.stderr)
        return 2
    if len(targets) < MIN_CORPUS_FILES and not args.files:
        print(f'[FATAL] 语料只有 {len(targets)} 个文件（下限 {MIN_CORPUS_FILES}）⇒ 采集面坏了，本轮不作数', file=sys.stderr)
        return 2
    total, bad, findings = run(targets)
    if args.json:
        print(f'语料 {total} 个文件 / 红文件 {bad}', file=sys.stderr)
    else:
        print(f'语料 {total} 个文件 / 红文件 {bad}（阈值：长行 ≥{LONG_LINE_MIN} 字符）')
    for f in findings:
        print('  ❌ ' + f)
    if bad:
        if args.gate:
            print('❌ 文档整篇重复判据失败：' + str(bad) + ' 个文件有重复')
            return 1
        print('ℹ 未加 --gate ⇒ 只报告不判定')
        return 0
    print('✅ 文档整篇重复判据通过：首行与长行两腿都没有第二份')
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    # b337：stderr 同口径（FATAL 走 stderr，父进程按 UTF-8 捕获时 GBK 字节会毁掉整段输出）
    sys.stderr.reconfigure(encoding='utf-8')
    sys.exit(main())
