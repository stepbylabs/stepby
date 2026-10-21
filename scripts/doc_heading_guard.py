#!/usr/bin/env python3
"""文档章节编号守卫（批八十三新增）：同一份文档内的编号必须唯一。

## 为什么是判据而不是整理

配方文档靠 `§3.66` 这类编号做交叉引用，而 AGENTS《测试门禁全景》里已经立过一条同族纪律：
**引用判据时必须把它自己的定义原文/命令抄过来执行，不按同名直觉重算**（b79 实测把
"记录点总数"按同名直觉重算，算错后还写下"这条对账不成立"）。编号重复正是这个坑的源头：
本批上线第一跑就抓回两处**已经指错**的引用——

- `RUN-RECIPE.md` 里 `### 3.7 轮8…`（第 299 行）与 `## 3.7 分片与视觉回归…`（第 2011 行）同号，
  而 `main.mjs:18408` 那句"分片跑法见 RUN-RECIPE §3.7"指的是后者；
- 同号的还有 `3.6`/`3.8`/`3.50`/`3.68`，`deploy/README.md` 的 `3.4` 也是（第二个应为 `3.5`）。

成因在文档里写得很清楚：编号按"批次顺序"分配、正文按"当时方便"插入，两者一旦分家，
下一个作者取号时只看邻居段落，就取到一个已被远处使用的号。**没有机器判据时这件事不可见**——
两份文档都被读了很多批，没人发现 §3.68 有两个。

## 判据口径（做窄不做宽）

R1：同一文件内，`^#{1,4} <编号>` 形式的编号必须只出现一次；围栏代码块（``` 之间）里的
伪标题**不参与**（那可能是一段示例 markdown，把它算进来就是误报）。
R2（**本批刻意不做**）："引用了不存在的编号"——一条 `§3.4` 可能指本文档、也可能指
`AGENTS.md` / `deploy/README.md` / 某份台账的同名小节，判它必须先解析引用归属；
误报一片的判据会让人去删引用而不是补编号，所以登记为台账 N-31 另立。

## fail-closed

采集面为 0 份文件、或作用域内文件读不到 ⇒ 一律 `[FATAL]` + EXIT=2，
不得输出"没有重复 ✅"（AGENTS《测试门禁全景》②：判据源缺失必须响亮失败）。
"""
from __future__ import annotations

import argparse
import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

HEADING_RE = re.compile(r"^#{1,4}\s+(\d+(?:\.\d+)+)\s")
FENCE_RE = re.compile(r"^\s*```")

#: 现行配方/手册类文档（编号在这里被跨文档引用）。
#: **不含** `docs/optimization/quality-batch-*.md`：历史台账的 `§N-x` / `§3.x` 是批次内部坐标，
#: 台账一经收口即冻结，改它的编号等于改写历史引用链——那些文件里的重复只作历史噪声，不判。
LIVING_DOCS = [
    "AGENTS.md",
    "TESTING.md",
    "CONTRIBUTING.md",
    "deploy/README.md",
    "stepby-vue/tests/e2e/RUN-RECIPE.md",
]
LIVING_DOC_DIRS = ["stepby-axum/docs", "docs"]

MIN_FILES = 6


def living_targets(root: str) -> list[str]:
    out = []
    for rel in LIVING_DOCS:
        p = os.path.join(root, rel.replace("/", os.sep))
        if not os.path.isfile(p):
            # 清单里写了却没有 = 文档改名/移动，判据面已经掉了，不得静默少扫
            raise SystemExit(f"[FATAL] 现行文档缺失：{rel}——采集面不完整，判据不作数")
        out.append(rel)
    for rel_dir in LIVING_DOC_DIRS:
        d = os.path.join(root, rel_dir.replace("/", os.sep))
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if name.endswith(".md") and os.path.isfile(os.path.join(d, name)):
                out.append(f"{rel_dir}/{name}")
    if len(out) < MIN_FILES:
        raise SystemExit(f"[FATAL] 只采到 {len(out)} 份文档（<{MIN_FILES}）——遍历坏了，拒绝出报告")
    return out


def find_duplicates(text: str) -> dict[str, list[int]]:
    """返回 {编号: [行号…]}，只含出现两遍及以上的。围栏代码块内的伪标题不参与。"""
    seen: dict[str, list[int]] = {}
    fence = False
    for i, line in enumerate(text.split("\n"), 1):
        if FENCE_RE.match(line):
            fence = not fence
            continue
        if fence:
            continue
        m = HEADING_RE.match(line)
        if m:
            seen.setdefault(m.group(1), []).append(i)
    return {k: v for k, v in seen.items() if len(v) > 1}


def scan_file(path: str, rel: str) -> list[str]:
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    dups = find_duplicates(text)
    lines = text.split("\n")
    msgs = []
    for num, hits in sorted(dups.items()):
        where = "；".join(f"第 {ln} 行「{lines[ln - 1].strip()[:48]}」" for ln in hits)
        msgs.append(f"{rel}：§{num} 出现 {len(hits)} 次 ⇒ 引用该编号时无法确定指向哪一节（{where}）")
    return msgs


def selftest() -> int:
    """双向：重复必须点名（含两处行号），唯一/围栏内的伪标题必须不报。"""
    problems = []
    ok_text = "### 3.1 甲\n正文\n### 3.2 乙\n"
    if find_duplicates(ok_text):
        problems.append("① 唯一编号被误报")
    dup_text = "### 3.6 轮7\n## 3.6 SCIM\n### 3.7 甲\n"
    d = find_duplicates(dup_text)
    if list(d.keys()) != ["3.6"] or d["3.6"] != [1, 2]:
        problems.append(f"② 重复没点名或行号不对：{d}")
    fenced = "### 3.9 真标题\n```md\n### 3.9 示例里的伪标题\n```\n"
    if find_duplicates(fenced):
        problems.append("③ 围栏代码块里的伪标题被误报")
    # ④ 对照组：围栏**之外**再加一个同号标题，必须报（③不得顺手把判据关掉）
    fenced2 = fenced + "### 3.9 又一个\n"
    if not find_duplicates(fenced2):
        problems.append("④ 围栏外的真重复没被抓到")
    # ⑤ 层级不同也算重号（`### 3.6` 与 `## 3.6` 撞在一起正是 RUN-RECIPE 的实测形状）
    if len(find_duplicates("## 3.6 甲\n### 3.6 乙\n")) != 1:
        problems.append("⑤ 不同层级但同编号必须算重复")
    # ⑥ 采集面：清单里的文件缺失必须 FATAL（不得静默少扫）
    import tempfile

    with tempfile.TemporaryDirectory(prefix="heading-") as tmp:
        try:
            living_targets(tmp)
            problems.append("⑥ 缺失现行文档被放行了")
        except SystemExit as err:
            if "现行文档缺失" not in str(err):
                problems.append(f"⑥ 拒绝理由没指向缺失：{err}")
    if problems:
        for p in problems:
            print(f"❌ 章节编号守卫自检失败：{p}")
        return 1
    print("SYNTH_OK 章节编号守卫 6 组双向（唯一正控 / 重号点名带行号 / 围栏内不报 / "
          "围栏外仍报 / 跨层级同编号算重号 / 采集面缺失 FATAL）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="同一文档内的章节编号必须唯一")
    ap.add_argument("--root", default=".", help="仓库根目录")
    ap.add_argument("--selftest", action="store_true", help="合成夹具双向自检")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    targets = living_targets(args.root)
    print(f"采集面：{len(targets)} 份现行文档（历史台账按口径不参与，见文件头 R2/范围说明）")
    msgs: list[str] = []
    for rel in targets:
        msgs.extend(scan_file(os.path.join(args.root, rel.replace("/", os.sep)), rel))
    if msgs:
        for m in msgs:
            print(f"  ❌ {m}")
        print(f"⇒ {len(msgs)} 处编号重复；修法是**取当前最大号 +1 重编号并同步改引用**，"
              "不是给旧号加字母后缀（那让 `§3.6` 与 `§3.6b` 看起来像同一节）")
        return 1
    print("  ✅ 无重号")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
