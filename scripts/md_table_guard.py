#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""md_table_guard.py —— Markdown 表格"单元格内不得出现字面竖线"的常驻守卫

为什么需要：台账/AGENTS/TESTING 里的表格是管道分隔的，单元格内写 `a|b`（正则、Rust 闭包、
枚举串）会**静默撑破列**——渲染出一个空列并把后续单元格整体右移，读者看到的是"内容错位"，
而 diff 里只有 1 个字符变化，人眼几乎发现不了。b73 实测踩到两次：
`(\?|$)`（轮 10 行）与 `.unwrap_or_else(|_| …)`（另一仓同族教训）。

判据：对每个 Markdown 表格，表头行的列数 === 每一数据行的列数（分隔行也参与校验）。
`--selftest` 向临时副本注入一处字面竖线，断言必须转红（证明本守卫不是虚锁）。

用法：
    python scripts/md_table_guard.py [文件…]           # 缺省扫 docs/optimization/*.md + 三个根文档
    python scripts/md_table_guard.py --selftest
退出码：0 = 全部一致；1 = 存在列数不一致的行。
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
import tempfile

# b228 G5：分隔行必须至少含一个 `-`。旧正则 `[\s:|-]+` 允许 `| | |` / `| : | : |`
# 这类"只有空格/冒号"的行冒充分隔行 ⇒ 表头下写一行垃圾就被当成合法表格，后续列数
# 校验照常通过（假绿）。Markdown 表格分隔行的定义就是横线，无横线即无分隔。
SEP_RE = re.compile(r"^\s*\|?[\s:|-]*-[\s:|-]*\|[\s:|-]*$")


def split_row(line: str) -> list[str]:
    """按未转义的 | 切分一行（去掉首尾空单元），转义 \\| 不算分隔。"""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    cells, buf, i = [], "", 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            buf += "|"
            i += 2
            continue
        if ch == "|":
            cells.append(buf)
            buf = ""
            i += 1
            continue
        buf += ch
        i += 1
    cells.append(buf)
    return cells


def fenced(text: str):
    """把代码块标记出来，避免 ``` 内的示例表格被误判。返回逐行是否处于围栏内。"""
    inside = [False] * len(text)
    active = False
    for idx, line in enumerate(text):
        if line.lstrip().startswith("```") or line.lstrip().startswith("~~~"):
            inside[idx] = True  # 围栏行本身不校验
            active = not active
            continue
        inside[idx] = active
    return inside


def _has_unescaped_pipe(line: str) -> bool:
    """行内是否含未转义的 `|`（GFM 表格的分隔符）。转义的 `\\|` 不算，反引号内的按字面仍需计数——
    单元格里写 `a|b` 正是本守卫要抓的缺陷，不能因为它在代码 span 里就跳过。"""
    i = 0
    while i < len(line):
        if line[i] == "\\" and i + 1 < len(line) and line[i + 1] == "|":
            i += 2
            continue
        if line[i] == "|":
            return True
        i += 1
    return False


def check_file(path: str) -> list[str]:
    lines = io.open(path, encoding="utf-8", errors="replace").read().splitlines()
    fenced_mask = fenced(lines)
    problems: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        # b231：GFM 允许省略行首/行尾竖线（`A | B` / `--- | ---`）。旧采集门
        # `startswith("|")` 把这类合法表格整段跳过 ⇒ 单元格里的字面竖线撑破列却不报（假绿）。
        # 放宽为"含未转义竖线"，再由下一行是否分隔行确认是表格——普通文本行不会误判。
        if fenced_mask[i] or not _has_unescaped_pipe(line):
            i += 1
            continue
        # 确认是表格块，二选一：① 下一行是分隔行（覆盖无前导竖线的 GFM 表格）；
        # ② 两行都以 `|` 开头（保留"缺分隔行/坏分隔行"的检测——它们第二行本就不是分隔行，
        #    若强制要求 SEP_RE 就永远走不到报错分支，判据自相矛盾）。
        # 普通 prose 里两行都含 `|` 但既非分隔行、又都不以 `|` 开头 ⇒ 跳过，不误报。
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        is_table = (
            nxt is not None
            and not fenced_mask[i + 1]
            and (SEP_RE.match(nxt) or (line.lstrip().startswith("|") and nxt.lstrip().startswith("|")))
        )
        if not is_table:
            i += 1
            continue
        # 收集连续表格行（同样放宽到"含未转义竖线"，覆盖无前导竖线的后续行）
        block = []
        while i < len(lines) and _has_unescaped_pipe(lines[i]) and not fenced_mask[i]:
            block.append((i + 1, lines[i]))
            i += 1
        if len(block) < 2:
            continue
        header_no, header = block[0]
        ncols = len(split_row(header))
        # 分隔行必须存在且列数一致
        sep_no, sep = block[1]
        if not SEP_RE.match(sep):
            problems.append(f"{path}:{sep_no}: 表头下缺少分隔行（或分隔行本身被写坏）")
        elif len(split_row(sep)) != ncols:
            problems.append(
                f"{path}:{sep_no}: 分隔行列数 {len(split_row(sep))} ≠ 表头 {ncols}（表头在第 {header_no} 行）"
            )
        for no, row in block[2:]:
            n = len(split_row(row))
            if n != ncols:
                why = ""
                # 定位可疑的字面竖线：出现在反引号片段里的 a|b
                m = re.search(r"`[^`]*\|[^`]*`", row)
                if m:
                    why = f"；疑似单元格内含字面竖线：{m.group(0)[:60]!r}"
                problems.append(
                    f"{path}:{no}: 该行 {n} 列 ≠ 表头 {ncols} 列{why}\n    {_clip(row)}"
                )
    return problems


def _clip(row: str, n: int = 110) -> str:
    r = row.strip()
    return r if len(r) <= n else r[:n] + "…"


def default_targets(root: str) -> list[str]:
    """采集面 = 仓内**会被提交**的全部 `.md`（`md_surface` 单源，b149 起）。

    原先这是一份**枚举**清单（5 份根文档 + `deploy/README.md` + `docs/optimization/*.md`
    = 断面 127 份）。b149 把它换成派生面，是量出来的而不是想出来的：与 `doc_entry_glue_scan`
    那份 walk 面差 **34** 个文件，其中 **25** 个是 `stepby-axum/docs/*.md` 这类真文档，
    而枚举面一个都没扫过——其中 `stepby-axum/docs/service-spec.md:62` 就带着一处真缺陷
    （2 列表格里未转义的 `|txn|` 把该行撑成 4 列）。这是 b81"扩面当天就抓回缺陷"的复发形状。
    反向的差集也要处理：walk 面会把 gitignored 的取证件（`_scratch/AGENTS.orig.md`、
    `_tmp_*.md`）算进来，于是"判现行文档"的锁红在永远不会被提交的文件上（⑯(c)）。
    """
    sys.path.insert(0, os.path.join(root, "scripts"))
    import md_surface  # noqa: E402

    return md_surface.markdown_files(root)


def selftest() -> int:
    """注入一处单元格内字面竖线 ⇒ 必须被抓；干净样本 ⇒ 必须不报。"""
    good = "| A | B |\n|---|---|\n| `x` | `y` |\n"
    bad = "| A | B |\n|---|---|\n| `a` | 正则 `(\\?|$)` 改 |\n"
    tmp = tempfile.mkdtemp(prefix="mdtab-")
    gp, bp = os.path.join(tmp, "good.md"), os.path.join(tmp, "bad.md")
    io.open(gp, "w", encoding="utf-8").write(good)
    io.open(bp, "w", encoding="utf-8").write(bad)
    hit = check_file(bp)
    clean = check_file(gp)
    # 第二项自检：表头下缺分隔行也必须被抓（防"只数列数"的单一判据）
    bad2 = os.path.join(tmp, "bad2.md")
    io.open(bad2, "w", encoding="utf-8").write("| A | B |\n| x | y |\n| p | q |\n")
    hit2 = check_file(bad2)
    # b228 G5：只有空格/冒号的"分隔行"不得冒充分隔行（旧 SEP_RE 假绿）
    bad3 = os.path.join(tmp, "bad3.md")
    io.open(bad3, "w", encoding="utf-8").write("| A | B |\n| | |\n| x | y |\n")
    hit3 = check_file(bad3)
    # b231：无前导竖线的 GFM 表格——坏表（单元格字面竖线撑破列）必须被抓，
    # 好表（列数一致）不得误报。旧采集门 startswith("|") 对这两者整段跳过（假绿）。
    bad4 = os.path.join(tmp, "bad4.md")
    io.open(bad4, "w", encoding="utf-8").write(
        "A | B\n--- | ---\n`(\\?|$)` | 正则改\n"  # 第一行表头 2 列，数据行因 `(\?|$)` 变 3 列
    )
    hit4 = check_file(bad4)
    good2 = os.path.join(tmp, "good2.md")
    io.open(good2, "w", encoding="utf-8").write("A | B\n--- | ---\nx | y\np | q\n")
    clean2 = check_file(good2)
    print("合成违规被抓（单元格内字面竖线）: %s" % (len(hit) == 1))
    print("干净样本零误报: %s" % (len(clean) == 0))
    print("缺分隔行被抓: %s" % (len(hit2) >= 1))
    print("b228 空分隔行被抓（无横线不得冒充分隔行）: %s" % (len(hit3) >= 1))
    print("b231 无前导竖线坏表被抓: %s" % (len(hit4) >= 1))
    print("b231 无前导竖线好表零误报: %s" % (len(clean2) == 0))
    ok = (len(hit) == 1 and len(clean) == 0 and len(hit2) >= 1 and len(hit3) >= 1
          and len(hit4) >= 1 and len(clean2) == 0)
    print("SYNTH_OK" if ok else "SYNTH_FAIL")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    # Windows 控制台缺省 GBK：✅/✗ 属 GBK 不可编码字符，会让"全部通过"分支直接抛
    # UnicodeEncodeError（b74 实测：门禁的结论变成一个 traceback，退出码非 0）。
    # 门禁崩溃不等于失败，但等于**没有结论**——统一按 UTF-8 输出（与同批扫描器一致）。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Markdown 表格列一致性守卫")
    ap.add_argument("files", nargs="*", help="待检文件（缺省扫 docs 与根文档）")
    # 缺省仓根由**脚本位置**反推（本文件在 <root>/scripts/ 下），不得取 CWD：
    # 取 CWD 时同一个判据从子目录跑就看不见目标面，而"看不见"很容易被读成"没问题"
    # （AGENTS 门禁表前言 ②）。显式 --root 仍然优先。
    ap.add_argument(
        "--root",
        default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        help="仓库根（默认由脚本位置反推：<root>/scripts/ 的上一层）",
    )
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    targets = args.files or default_targets(args.root)
    # 零目标必须响亮失败：否则"docs 目录不在 / 跑错 cwd"会输出"扫描文件：0 个 ✅"，
    # 与真正全绿不可区分（同批教训：e2e_assertion_scan 的目标缺失、tenant-audit R4 的路径腐化）。
    if not targets:
        print(f"[ERR] 没有任何待检文件（root={args.root}）⇒ 守卫**没有跑**，不是通过。"
              f"请在仓库根执行，或显式传文件参数。", file=sys.stderr)
        return 2
    all_probs: list[str] = []
    for f in targets:
        all_probs.extend(check_file(f))
    print("=" * 74)
    print("Markdown 表格守卫（单元格内不得有字面竖线 / 列数必须一致）")
    print("=" * 74)
    print("扫描文件：%d 个" % len(targets))
    if all_probs:
        for p in all_probs:
            print("  ✗ " + p)
        print("\n合计 %d 处列数不一致" % len(all_probs))
        return 1
    print("  ✅ 全部表格列数一致，无单元格内字面竖线")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
