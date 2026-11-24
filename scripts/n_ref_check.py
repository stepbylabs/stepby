#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""自述式登记号引用对账：代码/脚本/判据里写下的「N-xxx」必须能在台账里找到登记。

为什么需要这一把（b150 立项）
--------------------------------
b149 的 §6 里挂着一条 **N-149-B**：三处代码注释写「按实登记 **N-146-B**」，而 b146 台账的
N-146-B 讲的是另一件事（Phase 3 remap 列存在性）——**同一编号被用作两件事**，代码声称的
登记实际上不存在。当时靠人工回查抓到，并把"做成锁需要定义同义"挂在 N-149-B 上没动。

本批先量再写，量出来的是**更基础的一半**（存在性），它不需要定义"同义"。**下面两个数都是
立项那一刻的断面，不是现行值**——现行值由 `--gate` 自己打印（前言 72(a)：手抄的条数没有锁，
它漂的时候不报错）：

- 采集面（引用侧）：全部生产/判据源码里的 `N-\d{3}-[A-Z]`；立项实测 **17 个不同编号 / 44 处引用**。
- 采集面（定义侧）：`docs/optimization/*.md` 里"加粗段含编号"或"标题行含编号"或"表格首格就是编号"。
  立项实测 **131 条在册**。
- 那一刻的真实树断面：**1 处引用无载体**——本批自己新写的 `op_recording_replay.rs` 一句
  「见台账 …」指向一个**从未登记**的编号（b147 台账里一个该批条目都没有，`grep -c` 实测）。
  也就是说：这条锁上线第一轮就抓到"注释声称的登记不存在"这一族的**第二次复发**，
  而且抓的是**本批自己刚写下的那句**（已按根改掉引用，见台账 b150）。

刻意不判的两件事（各自都有理由，不是"忘了"）
------------------------------------------------
1. **同义**（编号指向的正文与注释说的是不是同一件事）：判它需要"编号 → 条目正文"的语义
   匹配，而台账条目的证据句是散文。这一半仍按实登记在 b149 N-149-B，本把锁买到的只是
   "引用的编号必须存在"，文案里也这么写，不冒充更强。
2. **台账里在册但从未被引用的编号**：绝大多数 N-x 是"按实登记的残余/待处置"，本来就不该
   有代码锚点。判它等于要求每条挂账都必须有代码引用——前置条件不成立（⑯(c)），
   所以只打 ℹ 计数，不判红。

方向一律 fail-closed：**引用面数出 0 条 ⇒ FATAL**（"没扫到"与"扫了且干净"在报告里同形，
前言 ⑥/㉘），**台账目录读不到 / 定义条数低于下限 ⇒ FATAL**（判据源缺失必须响亮失败，前言 ②）。

用法
----
    python scripts/n_ref_check.py              # 只打印
    python scripts/n_ref_check.py --gate       # 判红（未在册引用 > 0 ⇒ EXIT=1）
    python scripts/n_ref_check.py --selftest   # 合成双向（不读真实树，随时可跑）
"""

from __future__ import annotations

import io
import os
import re
import sys

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SELF = os.path.abspath(__file__)

#: 编号的形状：批次号 3 位 + 批内字母序号。刻意要求**两边都是字面**，`N-1` / `N-abc-D` 不算，
#: 否则台账里"§3.114 的 N-…"这类散文会被采集成引用（实测第一版就误收过一条）。
# b184：后边界用「非 ASCII 字母/数字/连字符」而不是 `\b`。`\b` 是 ASCII 词边界，
# 中文紧邻（`N-155-G条`、`N-146-B的`）时 G 与「条」都算"词字符"⇒ 边界不成立 ⇒ 引用漏采，
# 于是"写法紧贴中文的无载体编号"被当成不存在 = 假绿。改用负向先行断言后中文紧邻能采到，
# 同时 ASCII 延续（`N-155-GXYZ`/`N-155-G9`/`N-155-G-A`）仍不误采。
# 注意：定义侧 DEF_*_RE 刻意**仍用 `\b`**——两侧方向不同：引用侧放宽只会多抓悬挂（安全方向），
# 定义侧放宽会把台账正文顺带提到的编号误当登记（假绿方向），故不统一（㉘ 同一件事写两遍
# 就有两个严格度——这里的"不对称"是有理由的，两侧各自朝 fail-closed 那侧收紧）。
ID_RE = re.compile(r"N-(\d{3}-[A-Z])(?![A-Za-z0-9-])")

#: 引用侧的采集面：源码 / 判据 / 配方 / 非台账文档；**台账正文按目录剔掉**。
#: 台账只当定义侧：若它也进引用侧，一条写在台账里的假编号会被**同一份文件**登记形态自己
#: 满足掉（前言 ㉔「审计内容有没有着落时，参考集合不得包含被审对象自己」——b86 那次
#: `git log --all` 把 `refs/stash` 算进参考集合，是同一形状的假绿）。
#: 代价按实登记：台账**正文里**的交叉引用（`（→ N-1xx-x）`）不在这一把锁的视野里。
REF_FACES = (
    os.path.join("stepby-axum", "src"),
    os.path.join("stepby-axum", "scripts"),
    os.path.join("stepby-vue", "src"),
    os.path.join("stepby-vue", "tests"),
    "scripts",
    "deploy",
    "docs",
)
#: 台账目录在 `docs` 这一支里，按上面的理由从引用侧剔掉（**两侧共用一份路径事实**，
#: 不在两处各写一遍目录名——㉘「同一件事写两遍就有两个严格度」）。
LEDGER_DIR = os.path.join("docs", "optimization")
LEDGER_ABS = os.path.normcase(os.path.join(ROOT, LEDGER_DIR))
REF_EXTS = (".rs", ".ts", ".tsx", ".vue", ".mjs", ".cjs", ".js", ".py", ".md",
            ".sh", ".bat", ".ps1", ".yaml", ".yml", ".toml", ".tera", ".json")
SKIP_DIRS = ("node_modules", "target", "graphify-out", "dist", ".git", "_tmp",
             "_scratch", "__pycache__", "frontend-dist", "playwright-report",
             ".workbuddy-ai", "reports")

#: 定义侧：一条"登记"在台账里的三种真实形态（**由实测语料给出，不是设想**）：
#: ① 加粗段（`**N-110-E**：…` 与 `**遗留（N-114-A）**：…` 两种都算——第一版只认"加粗段
#:    **以编号开头**"，于是 b110 那三条带尾注的、b114 那条前置中文的全都认不出来，
#:    判据红在自己的解析器上并把真登记报成"未在册引用"，前言 ⑯(a) 的又一形态）；
#: ② 标题行（`### 1.2 新立案 N-130-A：…` 是 b130 的登记形态）；
#: ③ 表格首格（`| N-149-B | 说明 | 待处置 |` 是 §6 挂账表的形态）。
#: 刻意**不算**登记的形态：正文/表格非首格里的顺带提及（`（→ N-149-B）`）——
#: 那类是引用而不是定义；把引用也算成定义，本判据就永远无法抓到写错的编号（前言 ㉔：
#: 参考集合不得包含被审对象自己）。
DEF_BOLD_RE = re.compile(r"\*\*[^*]*?\b(N-\d{3}-[A-Z])\b[^*]*?\*\*")
DEF_HEAD_RE = re.compile(r"^#{1,6}\s.*\b(N-\d{3}-[A-Z])\b")
DEF_CELL_RE = re.compile(r"^\s*\|\s*(N-\d{3}-[A-Z])\s*\|")

#: 下限。按**立项断面**（引用 17 / 定义 131）取"一半再低一档"，是为了让**采集面塌陷**
#: （目录改名、扩展名表被改窄、walk 早退）当场响亮失败，而不是安静地少扫（前言 ⑥）。
#: 下限不跟着现行值涨：它的职责是抓"面没了"，不是抓"数字变小了"——后者是内容判定那一层的事。
MIN_REFERENCES = 10
MIN_DEFINITIONS = 60


def collect_references(root: str = ROOT) -> dict[str, list[str]]:
    """引用侧：编号 ⇒ 「文件:行」列表（相对根、正斜杠，便于跨机器对账）。"""
    out: dict[str, list[str]] = {}
    # `normpath` 不可省：LEDGER_DIR 用正斜杠写（跨平台可读），而 Windows 上 os.walk 给的路径
    # 是反斜杠 ⇒ 不折叠的话 `startswith` **结构上永远不成立**，台账照样进引用侧，
    # 而 ① 那条正控会红着告诉我"剔除了"（第一版实测：夹具数出 6 个而不是 5 个，
    # 差价正好是台账自己满足自己的那一条）。
    ledger_abs = os.path.normcase(os.path.normpath(os.path.join(os.path.abspath(root), LEDGER_DIR)))
    for rel in REF_FACES:
        base = os.path.join(root, rel)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                if not name.endswith(REF_EXTS):
                    continue
                path = os.path.abspath(os.path.join(dirpath, name))
                if path == SELF:
                    # 判据自己的源码里有合成编号的**说明文字**时会污染采集面；
                    # 与 `recovery_gap.py::SELF_SOURCE_SKIP` 同一取向：判据不判自己。
                    continue
                if os.path.normcase(path).startswith(ledger_abs + os.sep):
                    # 台账是定义侧；算进引用侧会让"同一份文件自己满足自己"成为可能（前言 ㉔）。
                    continue
                # b184：读失败不得静默跳过——那等于把"这个文件里的悬挂引用"折叠成"没有"。
                # 与 n_claim_check.py::read 同一口径：errors="replace" 宽容解码（替换字符不触发
                # ID_RE），任何编码的文件都能判到；真·读不了（OSError，如权限/IO 错）则 FATAL，
                # 不得降级成"跳过"（前言 ②：判据源坏必须响亮失败）。
                try:
                    text = io.open(path, encoding="utf-8", errors="replace", newline="").read()
                except OSError as exc:
                    raise RuntimeError(
                        f"引用侧源文件读不出来：{path}（{exc}）⇒ 本轮不作数，"
                        f"不得跳过它再把结论读成「没有悬挂引用」（前言 ②/⑥）"
                    ) from exc
                shown = os.path.relpath(path, root).replace(os.sep, "/")
                for lineno, line in enumerate(text.splitlines(), 1):
                    for m in ID_RE.finditer(line):
                        out.setdefault("N-" + m.group(1), []).append(f"{shown}:{lineno}")
    return out


def collect_definitions(root: str = ROOT) -> set[str]:
    """定义侧：台账正文里在册的编号集合。台账目录缺失 ⇒ 抛（不得读成"一个都没登记"）。"""
    docs = os.path.join(root, LEDGER_DIR)
    if not os.path.isdir(docs):
        raise RuntimeError(f"台账目录不存在：{LEDGER_DIR} ⇒ 判据源缺失，本轮不作数（前言 ②）")
    found: set[str] = set()
    for name in sorted(os.listdir(docs)):
        if not name.endswith(".md"):
            continue
        # b184：定义侧同样不得静默跳过——台账文件读不出来却继续，会把"在册编号"少算，
        # 于是合法引用被误报成悬挂（假红），或反过来掩盖定义侧被破坏。对齐引用侧口径。
        doc_path = os.path.join(docs, name)
        try:
            text = io.open(doc_path, encoding="utf-8", errors="replace", newline="").read()
        except OSError as exc:
            raise RuntimeError(
                f"定义侧台账读不出来：{doc_path}（{exc}）⇒ 判据源缺失，本轮不作数（前言 ②）"
            ) from exc
        for line in text.splitlines():
            for rx in (DEF_BOLD_RE, DEF_HEAD_RE):
                for m in rx.finditer(line):
                    found.add(m.group(1))
            m = DEF_CELL_RE.match(line)
            if m:
                found.add(m.group(1))
    return found


def scan(root: str = ROOT, min_refs: int = MIN_REFERENCES,
         min_defs: int = MIN_DEFINITIONS,
         check_faces: bool = False) -> tuple[dict[str, list[str]], set[str], list[str]]:
    """返回 (引用, 定义, 致命口径问题)。口径问题非空时**不得**再判内容（前言 ⑨）。

    两条下限做成**参数**而不是常量：夹具树天生是个位数（真实树是 17 / 131），拿真实树的
    尺去量夹具，① 那条正控会永远红在"面太小"上——而那 exactly 是 `markdown_files(min_files=…)`
    那条纪律的复写（前言 ㉓：夹具的形状必须等于被检对象的形状，包括它该多大）。

    `check_faces`（b315 G1b）：真树 gate 必须确认 REF_FACES 每一支目录都在。此前 collect_references
    对整支目录消失是 `continue` 静默跳过，而全局下限只卡引用**总数**（实测丢掉 tests 支 80 条后
    仍 109≥10）⇒ 目录被改名时里面的悬挂编号永远进不了 refs，门禁反而全绿。夹具树只建个别支，
    故默认 False；只有 main 的真实 gate 调用传 True（与 min_refs/min_defs 同一"夹具不套真尺"纪律）。
    真实树一律走默认值；调用方（包括 `--gate` 本体）不改这两个数。
    """
    refs = collect_references(root)
    defs = collect_definitions(root)
    problems = []
    # b315 G1b：引用面完整性——整支目录消失必须响亮失败，不得静默跳过（与定义侧
    # :158 台账目录缺失 raise 同口径）。只查目录是否存在，不查每支引用数：真树
    # stepby-axum/scripts 与 docs 两支实测 0 条引用，卡数量会假红。
    if check_faces:
        missing = [f for f in REF_FACES if not os.path.isdir(os.path.join(root, f))]
        if missing:
            problems.append(f"引用面整支消失：{', '.join(missing)} ⇒ collect_references 会静默跳过，"
                            f"其中的悬挂编号永远进不了视野，不得读成「没有悬挂引用」（前言 ⑥/②）")
    total_refs = sum(len(v) for v in refs.values())
    if total_refs < min_refs:
        problems.append(f"引用面只数出 {total_refs} 处（下限 {min_refs}）⇒ 采集面坏了，"
                        f"不得读成「没有悬挂引用」（前言 ⑥）")
    if len(defs) < min_defs:
        problems.append(f"台账在册编号只有 {len(defs)} 条（下限 {min_defs}）⇒ 定义面坏了，"
                        f"拿它当尺会把全部引用报成未在册")
    return refs, defs, problems


def main(argv: list[str]) -> int:
    gate = "--gate" in argv
    show = "--show" in argv
    if "--selftest" in argv:
        return selftest()

    try:
        # b315 G1b：真树 gate 打开引用面完整性检查（夹具 selftest 仍走默认 False）。
        refs, defs, problems = scan(check_faces=True)
    except RuntimeError as exc:
        print(f"[FATAL] {exc}")
        return 2

    print("=" * 78)
    print("自述式登记号引用对账（引用侧：源码/判据/配方；定义侧：台账在册条目）")
    print(f"  引用面：{len(refs)} 个不同编号 / {sum(len(v) for v in refs.values())} 处"
          f"    定义面：{len(defs)} 条在册")
    if problems:
        for p in problems:
            print(f"  [FATAL] {p}")
        print("⇒ 本轮不作数（采集面坏了，结论不可信）")
        return 2

    unresolved = {k: v for k, v in sorted(refs.items()) if k not in defs}
    print(f"  未在册引用 {len(unresolved)} 个    在册但本轮未被引用 {len(defs - set(refs))} 条（ℹ，不判）")
    for k, sites in unresolved.items():
        print(f"    ✘ {k}  被引用于 {', '.join(sites[:4])}{' 等' if len(sites) > 4 else ''}")
        print("        ⇒ 台账里没有这条登记。要么改指真实存在的登记/判据，要么把它按实登记；"
              "不得把引用改掉来迁就判据（前言 ⑯(c)）")
    if show:
        for k, sites in sorted(refs.items()):
            if k in defs:
                print(f"    ✔ {k}  ← {', '.join(sites[:3])}")

    if unresolved and gate:
        print("-- 结论：不通过 --")
        return 1
    print("-- 结论：引用侧全部有载体（同义与否不在本把锁的判定面，见 b149 N-149-B）--")
    return 0


# ---------------------------------------------------------------------------
# 自检（合成双向；不读真实树，因此随时可跑）
# ---------------------------------------------------------------------------

def _j(*parts: str) -> str:
    """拼相对路径，**只给自检夹具用**。

    不用字面量：`recovery_gap.py` 的 `RE_REPO_PATH` 会把源码里"目录名 + 斜杠 + 文件名"
    那种字面串采集成仓库路径引用并报"未定性悬挂"——于是自检夹具会让**相邻判据**每轮红一次
    （b89 那条"合成夹具的脚本名不得带目录前缀"的第二断面，74(d) 同族）。
    """
    return "/".join(parts)


def _fake_id(prefix: str, n: int) -> str:
    """运行时拼出编号：判据源码里**不得**出现连续字面的 `N-\\d{3}-[A-Z]`，
    否则引用侧的采集会把判据自己算进去（㉘「反向 needle 不得出现在判据源码里」）；
    本文件的行也一律由 `SELF` 排除双保险。"""
    return f"{prefix}-{n:03d}-Z"


def selftest() -> int:
    import tempfile

    passed, failed = [0], []

    def expect(name: str, ok: bool, detail: str) -> None:
        if ok:
            passed[0] += 1
        else:
            failed.append(f"{name}: {detail}")

    with tempfile.TemporaryDirectory() as tmp:
        # 造一棵最小树：一个"源码"面 + 一个台账面。形状必须等于真实树的形状（前言 ㉓）：
        # 引用侧写在 `.rs` 注释里，定义侧在台账里分别用**加粗条目头**与**表格首格**两种形态。
        src_dir = os.path.join(tmp, "scripts")
        led_dir = os.path.join(tmp, *LEDGER_DIR.split("/"))
        os.makedirs(src_dir, exist_ok=True)
        os.makedirs(led_dir, exist_ok=True)

        live = _fake_id("N", 1)
        dangling = _fake_id("N", 2)
        cell_live = _fake_id("N", 3)
        bold_tail = _fake_id("N", 4)
        prose_only = _fake_id("N", 5)
        head_live = _fake_id("N", 6)

        io.open(os.path.join(led_dir, "quality-batch-901-2026-01-01.md"), "w",
                encoding="utf-8", newline="").write(
            "## §6 挂账\n\n"
            f"- **{live}**：登记在册，并且被代码引用。\n"
            # 带尾注的加粗头——真实台账就是这个形状（b110 三条），漏认它会把在册的报成未在册
            f"- **{bold_tail}（本轮自曝，已处置）**：写法变体也必须认得。\n"
            # 中文前置的加粗头（b114 的 `**遗留（N-114-A）**` 形态）
            f"- **遗留（{head_live}）**：编号在加粗段**中间**也必须认得。\n"
            # 标题行登记形态（b130 的 `### 1.2 新立案 N-130-A：…`）
            f"### 1.2 新立案 {cell_live}：批量重试的静默部分成功\n"
            f"| {bold_tail} | 残余 | 证据 |\n"
            # 编号出现在表格**正文**（非首格、非加粗、非标题）：这不算登记。
            # 若算，任何写在正文里的引用都会自我满足，判据等于关掉。
            f"| 条目 | 说明 |\n| --- | --- |\n| 某条 | 散文里顺带提到 {prose_only}，但它从未登记 |\n"
        )
        io.open(os.path.join(src_dir, "a_probe.py"), "w", encoding="utf-8", newline="").write(
            "# -*- coding: utf-8 -*-\n"
            f'"""引用在册 {live} 与 {head_live} 与 {cell_live}。"""\n'
            "# 另外这里引用了没有登记的 " + dangling + "，必须被抓。\n"
            f"# 还有 {prose_only}，它只在台账正文里被顺带提到，同样必须被抓。\n"
        )

        refs, defs, problems = scan(tmp, min_refs=0, min_defs=0)
        expect("① 采集面必须真数到东西（正控：引用侧恰是源码里那 5 个；台账那 1 处自满足不算）",
               set(refs) == {live, dangling, cell_live, prose_only, head_live}
               and not problems, f"refs={sorted(refs)} problems={problems}")
        # ①b **剔除通道自己也要有反证**：`bold_tail` 只在台账里出现（加粗头 + 表格首格），
        # 源码从不引用它 ⇒ 它必须**不在**引用侧。若台账漏剔，它会出现在这里并当场红。
        expect("①b 只写在台账里的编号不得进引用侧（台账不得自我满足）",
               bold_tail not in refs, f"bold_tail 竟被采集成引用：{refs.get(bold_tail)}")
        expect("② 四种登记形态都必须认得：加粗头 / 加粗段中间 / 标题行 / 表格首格",
               {live, bold_tail, head_live, cell_live} <= defs, f"defs={sorted(defs)}")
        expect("③ 未登记的编号被引用必须点名，且引用站点指到源码那一行（这是本把锁的存在理由）",
               dangling in refs and dangling not in defs
               and any(s.startswith(_j("scripts", "a_probe.py")) for s in refs[dangling]),
               f"dangling 的引用站点={refs.get(dangling)}")
        expect("④ 在册引用不得被报成悬挂（否则每轮噪声，结局是被放宽）",
               all(k in defs for k in (live, bold_tail, cell_live, head_live)),
               "在册的仍不在定义集合里")
        # ⑤ 正文/表格非首格里的编号**不算登记**——它是第二条必须被抓的引用（③ 的正控总量
        #    不靠单一形状撑着，㉖「合成夹具的必须被抓用例数也要有正控总量」）
        expect("⑤ 只在台账正文（非首格）出现过的编号不算在册，被引用时必须点名",
               prose_only in refs and prose_only not in defs,
               f"prose_only 引用={refs.get(prose_only)} 在册={prose_only in defs}")

        # ⑥ 两条下限**各自**都会拦（不是只看"有问题"）：分别把一条下限顶到不可能达到，
        #    另一条留在 0，就必须只报自己那一支（㉖「每条腿单独做改回缺陷形状必须红，且验独立」）。
        _, _, only_refs = scan(tmp, min_refs=9999, min_defs=0)
        expect("⑥a 引用面下限必须单独生效并点名引用面",
               len(only_refs) == 1 and "引用面" in only_refs[0], f"problems={only_refs}")
        _, _, only_defs = scan(tmp, min_refs=0, min_defs=9999)
        expect("⑥b 定义面下限必须单独生效并点名在册编号",
               len(only_defs) == 1 and "在册编号" in only_defs[0], f"problems={only_defs}")

        # ⑥c b184：非 UTF-8 编码文件里的悬挂引用**不得**被静默跳过（这是本批修的假绿）。
        # 旧实现 `except (UnicodeDecodeError, OSError): continue` 会把整份 GBK 文件跳过 ⇒
        # 里面的未登记编号漏报。现用 errors="replace" 宽容解码，GBK 字节被替换但 ASCII 编号
        # 仍可读，必须被抓到。
        gbk_id = _fake_id("N", 7)
        io.open(os.path.join(src_dir, "legacy_gbk.py"), "wb").write(
            ("# 引用未登记的 " + gbk_id + " 中文注释含非 UTF-8 字节\n").encode("gbk"))
        refs_gbk = collect_references(tmp)
        expect("⑥c 非 UTF-8 源文件里的悬挂引用必须被抓（读失败不得静默跳过）",
               gbk_id in refs_gbk,
               f"gbk 编号={gbk_id} 是否被采集={gbk_id in refs_gbk}")
        # 清掉夹具，避免污染 ⑦ 之后的真实树无关的断言（本块内仅 ⑦ 用 rename，不受影响）
        os.remove(os.path.join(src_dir, "legacy_gbk.py"))

        # ⑥c2 b184：编号后紧贴中文（`N-xxx-X条`）必须被采到——`\b` 是 ASCII 词边界会漏采，
        # 让"紧贴中文写的无载体引用"变成假绿。同时 ASCII 延续（`N-xxx-XYZ`）不得误采。
        zh_id = _fake_id("N", 8)
        io.open(os.path.join(src_dir, "zh_probe.py"), "w", encoding="utf-8", newline="").write(
            "# 处理" + zh_id + "条登记，以及" + zh_id + "的处置；" +
            "# 下面这行是更长的 ASCII 标识符，不是编号：" + zh_id + "XYZ\n"
        )
        refs_zh = collect_references(tmp)
        expect("⑥c2 紧邻中文的编号必须被采集（后边界不得用 ASCII \\b）",
               zh_id in refs_zh,
               f"zh 编号={zh_id} 是否被采集={zh_id in refs_zh}")
        expect("⑥c2b ASCII 延续的更长标识符不得误采为编号",
               (zh_id + "XYZ") not in {k for k in refs_zh},
               f"误采的编号={[k for k in refs_zh if 'XYZ' in k]}")
        os.remove(os.path.join(src_dir, "zh_probe.py"))

        # ⑥d b184：源文件真读不了（OSError）必须响亮 FATAL，不得折叠成"跳过=没有悬挂"。
        # 造一个与 .py 同名的**目录**冒充文件：os.walk 把它列在 filenames 外，故改用直接
        # 调用 collect_references 的单函数注入不现实——用 chmod 在 Windows 不可靠，故这里
        # 验证定义侧 OSError 分支（把台账里一个 .md 换成同名目录）。
        led_bad = os.path.join(led_dir, "quality-batch-902-2026-01-01.md")
        os.mkdir(led_bad)
        try:
            collect_definitions(tmp)
            failed.append("⑥d 定义侧文件读不出来（OSError）时竟没抛")
        except RuntimeError as exc:
            expect("⑥d 定义侧 OSError 必须 FATAL 并点名文件（不得静默跳过）",
                   "读不出来" in str(exc), f"抛的是：{exc}")
        os.rmdir(led_bad)

        # ⑦ 定义面塌陷必须 FATAL：把台账目录改名 ⇒ 抛，而不是"数出 0 条然后打结论没问题"
        os.rename(led_dir, os.path.join(tmp, "renamed-optimization"))
        try:
            scan(tmp, min_refs=0, min_defs=0)
            failed.append("⑦ 台账目录缺失时 scan 竟没抛")
        except RuntimeError as exc:
            expect("⑦ 台账目录缺失必须响亮失败并点名目录", "台账目录不存在" in str(exc),
                   f"抛的是：{exc}")

    # ⑧ 真实树正控：这一把锁在当前仓里必须**数得到东西**（下限由常量给，文档不抄数）
    refs2, defs2, problems2 = scan()
    expect("⑧ 真实树采集面必须过两条下限且不 FATAL",
           not problems2 and len(refs2) >= 10 and len(defs2) >= MIN_DEFINITIONS,
           f"refs={len(refs2)} defs={len(defs2)} problems={problems2}")

    # ⑧b（b315 G1b）引用面完整性：真树全在（正控）；空目录 + check_faces 必须点名缺失（反控）。
    # 注意夹具树天生缺大部分支，故 scan 默认 False——这里显式开，验证"开着时缺一即红"。
    _, _, face_ok = scan(check_faces=True)
    expect("⑧b 正控：真树所有引用面均在，check_faces 不误报",
           not any("引用面整支消失" in p for p in face_ok), f"problems={face_ok}")
    with tempfile.TemporaryDirectory() as empty_root:
        # 建台账目录，否则 collect_definitions 先抛"台账源缺失"，测不到引用面这一腿。
        os.makedirs(os.path.join(empty_root, LEDGER_DIR), exist_ok=True)
        _, _, face_bad = scan(empty_root, min_refs=0, min_defs=0, check_faces=True)
        expect("⑧b 反控：引用面整支消失必须点名且不得读成干净",
               any("引用面整支消失" in p for p in face_bad), f"problems={face_bad}")
        _, _, face_off = scan(empty_root, min_refs=0, min_defs=0)
        expect("⑧b 反控：check_faces 关闭时不得误报（夹具兼容）",
               not any("引用面整支消失" in p for p in face_off), f"problems={face_off}")

    # ⑨ 判据自己的源码不得进引用面（否则它写的每一个示例编号都会成为"未定性引用"）
    expect("⑨ 判据自身必须不在采集面里",
           not any("n_ref_check" in s for sites in refs2.values() for s in sites),
           "本文件的行被采集成引用站点")

    # ⑩ 反向：真实树当前的未在册引用必须**可枚举**，且当前断面为 0（本批把唯一那一处
    #    无载体引用改掉了；若哪天又出现，`--gate` 必须能点名，而不是只报一个数）
    unresolved_now = sorted(k for k in refs2 if k not in defs2)
    expect("⑩ 真实树当前必须 0 处未在册引用（不为零时文案必须点名编号与站点）",
           not unresolved_now,
           f"未在册：{[(k, refs2[k][:2]) for k in unresolved_now]}")

    total = passed[0] + len(failed)
    print(f"{'SYNTH_OK' if not failed else 'SYNTH_FAIL'} 登记号引用对账 {total} 条双向（失败 {len(failed)}）")
    for item in failed:
        print(" - " + item)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
