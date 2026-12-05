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
R2（批八十四收口 N-31）："引用了不存在的编号"——**只判引用自己写明目标的**那些：
`RUN-RECIPE.md §3.7` / `见 sub/B.md 的 §9.9`（文件名或路径 + `§`，按 md 索引解析归属）、
`本文档 §4.4` / `本台账 §12`（同文档线索词 + `§`，按本文件编号寻址）。
裸 `§3.4` **不判**：一条裸编号可能指本文档、也可能指 `AGENTS.md` / `deploy/README.md` /
某份台账的同名小节，归属不明就判红必然误报一片，结局是逼人删引用而不是补编号
（"判据做窄不做宽"）。目标文件名有歧义（多份同名）同样不判。
输出必须同时给"已按归属核对 N 处 / 归属不明未判 M 处"——只报"0 处悬空"分辨不出
"都合法"与"一条都没解析出来"（AGENTS《测试门禁全景》②：没跑 ≠ 干净）。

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
# b234：围栏状态机上移为双门禁共享的单一事实源 scripts/md_fence.py。
# md_table_guard 曾持有一份朴素副本（任何围栏行都翻转、不按字符配对），在混合
# ``` / ~~~ 围栏下同时产生假红（块内示例表格被当真表格）与假绿（闭合后真表格被跳过）。
# 两个消费方现共用 fenced_lines，结构上不再能产生第三份漂移副本。
from md_fence import fenced_lines
# R2 寻址用的**宽**口径：`## 7.`、`### 7.29`、`#### 3.60.4` 都是可被引用的编号
# b255 C-2：标题写成 `## §3.7` 时也应可寻址。历史台账里这类写法有 129 处
# （虽按 LIVING_DOCS 口径不参与引用核对），但现行文档将来采用该写法不该变成悬空引用。
ANY_HEADING_RE = re.compile(r"^#{1,4}\s+§?(\d+(?:\.\d+)*)[.\s]")
REF_RE = re.compile(r"§\s*(\d+(?:\.\d+)*)")
# 紧邻 `§` 之前的"最后一个 ASCII 词"（可带路径/扩展名，可后跟 的/里/中/内 一个助词）。
# 不在正则里硬列文档名清单——那是一份会漂移的第二事实源；能不能解析交给 md 索引，
# 解析不到就是"归属不明"，一律不判（N-31 的窄口径正是为此）。
# b255 C-1：`` `RUN-RECIPE.md` 的 §3.7 `` 这类"文件名在行内码里、与 § 隔一个助词"
# 的引用此前 token 后带闭合反引号 ⇒ TRAILING_TOKEN_RE 匹配不到 ⇒ 归属不明不判
# （真树 2 处合法引用沉在未判桶，其中 RUN-RECIPE §3.121 实际存在）。允许 token 后
# 跟一个闭合反引号再接助词，把这类引用纳入判据；文件名解析仍走 md 索引，解析不到
# 依旧不判（窄口径不变，不制造假红）。
TRAILING_TOKEN_RE = re.compile(r"([A-Za-z0-9_][A-Za-z0-9_./\-]{1,})`?(?:\s+(?:的|里|中|内))?\s*$")
#: 同文档线索词：只有引用自己写明"指本文"时才按本文件寻址
SAME_DOC_CUES = ("本台账", "本文档", "本文", "本节", "本小节", "本配方", "本手册", "本文件",
                 "上文", "下文", "如上", "如下", "前述")
MIN_MD_INDEX = 20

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
            # b315 G1b 连带：与 LIVING_DOCS 单文件缺失同口径（上面 raise），整支目录
            # 消失也必须响亮失败。此前 continue 静默跳过，MIN_FILES=6 兜不住（真树 25 份，
            # 丢 stepby-axum/docs 整支 17 份后仍 8≥6 ⇒ 68% 文档脱离判据却全绿）。
            raise SystemExit(f"[FATAL] 现行文档目录缺失：{rel_dir}——采集面不完整，判据不作数")
        for name in sorted(os.listdir(d)):
            if name.endswith(".md") and os.path.isfile(os.path.join(d, name)):
                out.append(f"{rel_dir}/{name}")
    if len(out) < MIN_FILES:
        raise SystemExit(f"[FATAL] 只采到 {len(out)} 份文档（<{MIN_FILES}）——遍历坏了，拒绝出报告")
    return out


def find_duplicates(text: str) -> dict[str, list[int]]:
    """返回 {编号: [行号…]}，只含出现两遍及以上的。围栏代码块内的伪标题不参与。"""
    seen: dict[str, list[int]] = {}
    lines = text.split("\n")
    fenced = fenced_lines(text)
    for i, line in enumerate(lines, 1):
        if fenced[i - 1]:
            continue
        m = HEADING_RE.match(line)
        if m:
            seen.setdefault(m.group(1), []).append(i)
    return {k: v for k, v in seen.items() if len(v) > 1}


def scan_file(path: str, rel: str) -> list[str]:
    # b252 G2：与同文件 read_target_texts（b185 的 errors="replace"）口径一致——
    # 两条路径扫的是同一批现行文档，先前这里用严格 utf-8，历史 GBK 文件读到非法字节
    # 直接抛 UnicodeDecodeError 令门禁自身崩溃（假红），而引用核对那条路径却正常。
    # 统一为 replace：ASCII 标题仍可判重，非法字节替换成 U+FFFD 不参与编号匹配。
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    dups = find_duplicates(text)
    lines = text.split("\n")
    msgs = []
    for num, hits in sorted(dups.items()):
        where = "；".join(f"第 {ln} 行「{lines[ln - 1].strip()[:48]}」" for ln in hits)
        msgs.append(f"{rel}：§{num} 出现 {len(hits)} 次 ⇒ 引用该编号时无法确定指向哪一节（{where}）")
    return msgs


def any_headings(text: str) -> set[str]:
    """文档里**被引用可寻址**的编号集合：`^#{1,4} <编号>`（含 `## 7.` / `## 7.29` 两种写法）。

    与 R1 的 `HEADING_RE`（必须带小数点）**刻意不同口径**：R1 只判"跨批次取号"用的多级编号，
    而引用方常写单级号（`deploy/README.md §7`、`§7.29`）。用 R1 的窄口径去寻址会把
    "文档里确实有第 7 节"读成"引用悬空"⇒ 误报一片，正是 N-31 登记时担心的结局。
    围栏代码块内的伪标题同样不参与。
    """
    out: set[str] = set()
    fenced = fenced_lines(text)
    for line, in_fence in zip(text.split("\n"), fenced):
        if in_fence:
            continue
        m = ANY_HEADING_RE.match(line)
        if m:
            out.add(m.group(1))
    return out


def md_index(root: str, floor: int = MIN_MD_INDEX) -> dict[str, list[str]]:
    """{文件名或相对路径 → 实际相对路径列表}：引用只写文件名时按 basename 反查。

    采集面为空 ⇒ FATAL（"索引里一个 md 都没有"不得读成"所有引用都合法"）。
    ⚠️ 凡**点开头的目录**（`.release-build/`、`.qoder/`…）一律不进索引：那是发布/工具自己
    拷出来的镜像树，同名文件会在索引里变成"两份"⇒ `resolve_target` 按"归属不明"处理，
    于是 `RUN-RECIPE §3.60.4` 这类**本来能核对**的引用静默退出核对面
    （本批实测：155 条 § 引用里只有 7 条被真正核对过，根因就是 `.release-build` 的副本）。
    """
    skip = {"node_modules", "target", ".git", "frontend-dist", "dist", "graphify-out",
            "_scratch", "_trash", "_tmp"}
    out: dict[str, list[str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
        for name in filenames:
            if not name.endswith(".md"):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            # 三种写法都能查到：相对路径 / 裸文件名 / 去 .md 的名字。
            # ⚠️ **必须去重**：根目录下的文档 `rel == name`，不去重就把同一个路径塞两遍
            # ⇒ `resolve_target` 按"同名多份、归属不明"退出 ⇒ 全仓引用 `AGENTS.md §…`
            # 这一类**结构性不可核对**（自检 ⑰ 钉住；本批实测就是这样漏掉了根文档）。
            for key in (rel, name, name[:-3]):
                bucket = out.setdefault(key, [])
                if rel not in bucket:
                    bucket.append(rel)
    if len(out) < floor:
        raise SystemExit(f"[FATAL] md 索引只有 {len(out)} 项（<{floor}）——遍历坏了，引用归属判不了")
    return out


def resolve_target(token: str, index: dict[str, list[str]]) -> str | None:
    """引用里的文件名 token ⇒ 真实相对路径；解析不到 ⇒ None（**归属不明一律不判**）。

    这是 N-31 的核心取舍：只判"引用自己说清了目标"的那些（`RUN-RECIPE §3.7`、
    `deploy/README.md §3.4`、`本台账 §12`），裸 `§3.4` 不判。窄判据的代价是漏，
    宽判据的代价是误报一片 ⇒ 逼人删引用（同"判据做窄不做宽"）。
    """
    t = token.strip("`").strip()
    hits = index.get(t) or index.get(t.lstrip("./"))
    if not hits:
        return None
    return hits[0] if len(hits) == 1 else None  # 同名多份 ⇒ 归属又不确定，不判


def read_target_texts(root: str, index: dict[str, list[str]]) -> dict[str, str]:
    """读取所有被引用目标的正文，供 any_headings 解析（b185）。

    抽成纯函数是为了让 `--selftest` 能直接喂 GBK / 不可读夹具双向证伪：
    `errors="replace"` 让 GBK 历史文件的 ASCII 标题仍可判（与 n_ref_check 同口径），
    真·OSError 一律 FATAL——旧版 `UnicodeDecodeError/OSError: continue` 会把 rel 留在
    md_index 却漏出 headings，令合法引用被误报"该文档里没有这个编号"（假红）。
    """
    texts: dict[str, str] = {}
    for rel in sorted({r for hits in index.values() for r in hits}):
        p = os.path.join(root, rel.replace("/", os.sep))
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                texts[rel] = fh.read()
        except OSError as exc:
            raise SystemExit(f"[FATAL] 引用目标读不出来：{p}（{exc}）⇒ 本轮不作数（b185）") from exc
    return texts


def broken_refs(text: str, current_rel: str, index: dict[str, list[str]],
                headings: dict[str, set[str]]) -> tuple[list[tuple[int, str]], int, int]:
    """R2：编号引用必须能寻址。返回 ([(行号, 说明)], 已按归属核对的引用数, 归属不明未判的引用数)。

    计数与结论**同源**：只报"0 处悬空"而不说"本轮实际核对了多少条"，就分辨不出
    "引用都合法"与"一条都没解析出来"（AGENTS《测试门禁全景》②/⑧：没跑 ≠ 干净）。
    围栏内与归属不明的引用不参与。
    """
    msgs: list[tuple[int, str]] = []
    judged = 0
    skipped = 0
    fenced = fenced_lines(text)
    for i, line in enumerate(text.split("\n"), 1):
        if fenced[i - 1]:
            continue
        for m in REF_RE.finditer(line):
            num = m.group(1)
            before = line[max(0, m.start() - 80):m.start()]
            tm = TRAILING_TOKEN_RE.search(before)
            if tm:
                target = resolve_target(tm.group(1), index)
                if target is None:
                    skipped += 1
                    continue
                judged += 1
                if num not in headings.get(target, set()):
                    msgs.append((i, f"§{num} 指向 {target}，但该文档里没有这个编号"
                                    f"（引用写作「{tm.group(1)} §{num}」）"))
                continue
            if any(cue in before for cue in SAME_DOC_CUES):
                judged += 1
                if num not in headings.get(current_rel, set()):
                    msgs.append((i, f"§{num} 按同文档线索引用，但本文档（{current_rel}）里没有这个编号"))
                continue
            skipped += 1
    return msgs, judged, skipped


def selftest() -> int:
    """双向：重复必须点名（含两处行号），唯一/围栏内的伪标题必须不报。"""
    problems = []
    # 组数由脚本自打（b84 收口）：原先那句 "SYNTH_OK … 18 组双向" 是手写常量，
    # 而它自己枚举出来的只有 6 + 11 = 17 条 ⇒ 增删用例时数字不动，标签与计数必然脱钩
    # （同 b83 "自检条数由脚本自打" 与 run-gates "标签与计数同源" 两条纪律）。
    legs = {"R1": 0, "R2": 0, "R3": 0}

    def expect(leg: str, failed: bool, msg: str) -> None:
        legs[leg] += 1
        if failed:
            problems.append(msg)

    ok_text = "### 3.1 甲\n正文\n### 3.2 乙\n"
    expect("R1", bool(find_duplicates(ok_text)), "① 唯一编号被误报")
    dup_text = "### 3.6 轮7\n## 3.6 SCIM\n### 3.7 甲\n"
    d = find_duplicates(dup_text)
    expect("R1", list(d.keys()) != ["3.6"] or d["3.6"] != [1, 2], f"② 重复没点名或行号不对：{d}")
    fenced = "### 3.9 真标题\n```md\n### 3.9 示例里的伪标题\n```\n"
    expect("R1", bool(find_duplicates(fenced)), "③ 围栏代码块里的伪标题被误报")
    # ④ 对照组：围栏**之外**再加一个同号标题，必须报（③不得顺手把判据关掉）
    fenced2 = fenced + "### 3.9 又一个\n"
    expect("R1", not find_duplicates(fenced2), "④ 围栏外的真重复没被抓到")
    # ⑤ 层级不同也算重号（`### 3.6` 与 `## 3.6` 撞在一起正是 RUN-RECIPE 的实测形状）
    expect("R1", len(find_duplicates("## 3.6 甲\n### 3.6 乙\n")) != 1, "⑤ 不同层级但同编号必须算重复")
    # ⑥ 采集面：清单里的文件缺失必须 FATAL（不得静默少扫）
    import tempfile

    with tempfile.TemporaryDirectory(prefix="heading-") as tmp:
        try:
            living_targets(tmp)
            missing_rejected = False
            reason_ok = True
        except SystemExit as err:
            missing_rejected = True
            reason_ok = "现行文档缺失" in str(err)
    expect("R1", not missing_rejected or not reason_ok, "⑥ 缺失现行文档被放行了（或拒绝理由没指向缺失）")
    # ⑥b（b315 G1b 连带）：文件都齐、但整支 LIVING_DOC_DIRS 目录消失 ⇒ 必须 FATAL。
    # ⑥ 的空 tmp 先撞"文件缺失"，测不到这一腿；MIN_FILES=6 也兜不住（真树丢 17 份仍 8≥6）。
    with tempfile.TemporaryDirectory(prefix="heading-dir-") as tmp:
        for rel in LIVING_DOCS:
            p = os.path.join(tmp, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            io.open(p, "w", encoding="utf-8").write("# 甲\n\n正文一句。\n")
        os.makedirs(os.path.join(tmp, "docs"), exist_ok=True)  # 只建一支，缺 stepby-axum/docs
        dir_rejected = False
        dir_reason_ok = False
        try:
            living_targets(tmp)
        except SystemExit as err:
            dir_rejected = True
            dir_reason_ok = "文档目录缺失" in str(err) and "stepby-axum/docs" in str(err)
    expect("R1", not (dir_rejected and dir_reason_ok),
           "⑥b 整支文档目录消失被 continue 静默跳过（或理由没点名缺失目录）")
    # ⑦–⑰ R2 引用归属（N-31 收口）：只判"引用自己写明目标"的那些。
    #   双向：合法引用必须放行（⑦⑨⑩⑬），悬空引用必须点名（⑧⑪），归属不明一律不判（⑩⑫）。
    with tempfile.TemporaryDirectory(prefix="refs-") as tmp:
        os.makedirs(os.path.join(tmp, "sub"))
        os.makedirs(os.path.join(tmp, "x"))
        os.makedirs(os.path.join(tmp, "y"))
        files = {
            "A.md": "## 1 甲\n\n### 3.7 丙\n\n正文\n",
            os.path.join("sub", "B.md"): "## 3.7 丁\n",
            os.path.join("x", "C.md"): "## 2.1 戊\n",
            os.path.join("y", "C.md"): "## 2.1 己\n",
        }
        for rel, body in files.items():
            with io.open(os.path.join(tmp, rel), "w", encoding="utf-8") as fh:
                fh.write(body)
        idx = md_index(tmp, floor=1)
        heads = {rel: any_headings(body) for rel, body in files.items()}
        heads.update({rel.replace(os.sep, "/"): any_headings(body) for rel, body in files.items()})

        def hits(text: str) -> list[str]:
            return broken_refs(text, "A.md", idx, heads)[0]

        expect("R2", bool(hits("见 sub/B.md §3.7 的写法\n")), "⑦ 指向真实存在编号的跨文档引用被误报")
        expect("R2", not hits("见 sub/B.md §9.9\n"), "⑧ 指向不存在编号的跨文档引用没点名")
        expect("R2", bool(hits("见 Nope.md §1.1\n")), "⑨ 目标文档解析不到时应当**不判**（归属不明不得判红）")
        expect("R2", bool(hits("本文档 §3.7 已说明\n")), "⑩ 同文档线索 + 编号存在 ⇒ 必须放行")
        expect("R2", not hits("如本文档 §4.4 所示\n"), "⑪ 同文档线索但编号不存在 ⇒ 必须点名")
        expect("R2", bool(hits("见 C.md §2.1\n")),
               "⑫ 同名文档有两份（sub/ 与 x/、y/）⇒ 归属再次不明，不得判红")
        expect("R2", bool(hits("```\n见 sub/B.md §9.9\n```\n")), "⑬ 围栏代码块里的示例引用不得参与")
        # ⑭ 助词形状（`B.md 的 §9.9`）也要认——否则同一句换个写法就漏，判据形状敏感
        expect("R2", not hits("详见 B.md 的 §9.9\n"), "⑭ 「文件 + 的 + §编号」形状未被解析")
        # ⑮ 计数与结论同源：`0 处悬空`必须能区分"都合法"与"一条都没解析出来"
        _msg, judged, skipped = broken_refs(
            "见 sub/B.md §3.7\n见 Nope.md §1.1\n裸引用 §3.7\n本文档 §1 开局\n", "A.md", idx, heads)
        expect("R2", (judged, skipped) != (2, 2),
               f"⑮ 计数不对（已核对应为 2、归属不明 2）：实得 judged={judged} skipped={skipped}")
        # ⑯ 点开头的镜像目录（`.release-build/` 这类发布拷贝）**不得**进索引：
        # 否则同名文件变两份 ⇒ resolve_target 按"归属不明"退出 ⇒ 本可核对的引用静默失守
        # （本批实测 155 条引用只有 7 条被核对，根因正是这个）。
        os.makedirs(os.path.join(tmp, ".mirror"))
        with io.open(os.path.join(tmp, ".mirror", "A.md"), "w", encoding="utf-8") as fh:
            fh.write("## 9 镜像里的同名文档\n")
        idx2 = md_index(tmp, floor=1)
        heads2 = dict(heads)
        heads2[".mirror/A.md"] = {"9"}
        _m2, j2, _s2 = broken_refs("见 A.md §3.7\n", "A.md", idx2, heads2)
        expect("R2", j2 != 1, f"⑯ 镜像目录副本让 `A.md` 变成归属不明（judged 应为 1）：实得 {j2}")
        # ⑰ 根目录文档按**裸文件名**必须解析得到（`rel == name`，索引若不去重就当"多份同名"退出
        # ⇒ 全仓 `AGENTS.md §…` 这类引用会结构性不可核对，而报告看上去只是"没问题"）
        expect("R2", resolve_target("A.md", idx2) != "A.md",
               f"⑰ 根目录文档裸文件名解析失败：实得 {resolve_target('A.md', idx2)!r}"
               f" 索引={idx2.get('A.md')!r}")
        # ㉑ b255 C-1：行内码包住文件名、与 § 隔一个助词（`RUN-RECIPE.md` 的 §3.7）必须
        # 纳入判据——旧 TRAILING_TOKEN_RE 被闭合反引号挡住 ⇒ 61 条真树合法引用沉在未判桶。
        # 合法编号要放行、悬空编号要点名，双向钉死（不能靠"一律判红"凑覆盖）。
        expect("R2", bool(hits("见 `sub/B.md` 的 §3.7\n")),
               "㉑ 反引号+助词形状的合法引用被误报（C-1 回归）")
        expect("R2", not hits("见 `sub/B.md` 的 §9.9\n"),
               "㉑ 反引号+助词形状的悬空引用没点名（C-1 回归）")
        # ㉒ b255 C-2：`## §3.7` 标题必须可被寻址（ANY_HEADING_RE 接受可选 § 前缀）。
        expect("R2", "3.7" not in any_headings("## §3.7 标题\n"),
               "㉒ `## §N` 标题未被识别为可寻址编号（C-2 回归）")
    # ⑱–⑳ R3 读取口径（b185）：GBK 宽容解码必须保住 ASCII 标题；真 OSError 必须 FATAL
    # （旧版 UnicodeDecodeError: continue 让 rel 留在索引却漏出 headings ⇒ 合法引用误报悬空）。
    with tempfile.TemporaryDirectory(prefix="read-") as tmp:
        idx3 = {"A.md": ["A.md"]}
        # 正控：UTF-8 文档标题可读
        with io.open(os.path.join(tmp, "A.md"), "w", encoding="utf-8") as fh:
            fh.write("## 3.7 合法标题\n")
        expect("R3", not ("3.7" in any_headings(read_target_texts(tmp, idx3)["A.md"])),
               "⑱ UTF-8 目标标题必须可解析")
        # 负向正控：GBK 编码但含 ASCII 标题 ⇒ errors=replace 仍须解析出 3.7（旧版直接跳过误报悬空）
        with io.open(os.path.join(tmp, "A.md"), "wb") as fh:
            fh.write("## 3.7 中文标题\n".encode("gbk"))
        texts_gbk = read_target_texts(tmp, idx3)
        expect("R3", not ("3.7" in any_headings(texts_gbk.get("A.md", ""))),
               "⑲ GBK 目标的 ASCII 标题必须可解析（不得因解码失败跳过→误报悬空）")
        # ㉑ b252 G2：scan_file 必须与 read_target_texts 同口径容忍 GBK —— 旧版严格 utf-8
        # 直接抛 UnicodeDecodeError 令门禁崩溃（假红），而同一文档走引用核对那条路却正常。
        # 这里用"GBK 含两个相同 ASCII 编号标题"验证：scan_file 不抛且能抓到重号。
        with io.open(os.path.join(tmp, "A.md"), "wb") as fh:
            fh.write("## 3.7 中文标题一\n正文。\n## 3.7 中文标题二\n".encode("gbk"))
        try:
            gbk_msgs = scan_file(os.path.join(tmp, "A.md"), "A.md")
            expect("R3", not any("3.7" in m and "2 次" in m for m in gbk_msgs),
                   f"㉑ GBK 文档 scan_file 应容忍解码并抓到重号：实得 {gbk_msgs}")
        except UnicodeDecodeError as err:
            expect("R3", True, f"㉑ scan_file 不得因 GBK 解码崩溃（假红）：{err}")
        # 真 OSError： rel 指向不存在的目标 ⇒ 必须 FATAL（不得折叠成"跳过"）
        idx4 = {"Gone.md": ["Gone.md"]}
        try:
            read_target_texts(tmp, idx4)
            fatal_ok = False
        except SystemExit as err:
            fatal_ok = "读不出来" in str(err)
        expect("R3", not fatal_ok, "⑳ 目标文件真读不出来必须 FATAL（不得静默跳过）")
    if problems:
        for p in problems:
            print(f"❌ 章节编号守卫自检失败：{p}")
        return 1
    print(f"SYNTH_OK 章节编号守卫 {sum(legs.values())} 组双向"
          f"（R1 {legs['R1']} 条：唯一正控 / 重号点名带行号 / 围栏内不报 / "
          "围栏外仍报 / 跨层级同编号算重号 / 采集面缺失 FATAL；"
          f"R2 {legs['R2']} 条：合法跨文档引用放行 / 悬空点名 / 目标解析不到不判 / 同文档正控 / "
          "同文档悬空点名 / 同名多份不判 / 围栏内不判 / 助词形状仍抓 / 核对计数与结论同源 / 镜像目录不得进索引 / 根文档裸文件名可解析；"
          f"R3 {legs['R3']} 条：UTF-8 正控 / GBK 宽容解码保住 ASCII 标题 / scan_file 同口径容忍 GBK / 真 OSError 必须 FATAL）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="同一文档内的章节编号必须唯一")
    # 缺省仓根由**脚本位置**反推（本文件在 <root>/scripts/ 下），不得取 CWD：
    # 取 CWD 时同一个判据从子目录跑就看不见目标面，而"看不见"很容易被读成"没问题"
    # （AGENTS 门禁表前言 ②）。显式 --root 仍然优先。
    ap.add_argument(
        "--root",
        default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        help="仓库根（默认由脚本位置反推：<root>/scripts/ 的上一层）",
    )
    ap.add_argument("--selftest", action="store_true", help="合成夹具双向自检")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    targets = living_targets(args.root)
    index = md_index(args.root)
    texts = read_target_texts(args.root, index)
    headings = {rel: any_headings(t) for rel, t in texts.items()}
    print(f"采集面：{len(targets)} 份现行文档（历史台账按口径不参与，见文件头 R2/范围说明）"
          f"；可解析的引用目标 {len(texts)} 份")
    msgs: list[str] = []
    broken: list[str] = []
    judged = skipped = 0
    for rel in targets:
        path = os.path.join(args.root, rel.replace("/", os.sep))
        msgs.extend(scan_file(path, rel))
        hits, j, s = broken_refs(texts.get(rel, ""), rel, index, headings)
        judged += j
        skipped += s
        for ln, why in hits:
            broken.append(f"{rel} 第 {ln} 行：{why}")
    print(f"R2 引用核对：已按归属核对 {judged} 处；归属不明未判 {skipped} 处"
          f"（窄口径，见文件头 R2 取舍）")
    if msgs:
        for m in msgs:
            print(f"  ❌ {m}")
    for b in broken:
        print(f"  ❌ [R2 引用悬空] {b}")
    if msgs or broken:
        if msgs:
            print(f"⇒ {len(msgs)} 处编号重复；修法是**取当前最大号 +1 重编号并同步改引用**，"
                  "不是给旧号加字母后缀（那让 `§3.6` 与 `§3.6b` 看起来像同一节）")
        if broken:
            print(f"⇒ {len(broken)} 处引用悬空；修法是**把引用改成真实存在的编号**"
                  "（或在目标文档补该小节），不得删引用")
        return 1
    print("  ✅ 无重号、无悬空引用")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
