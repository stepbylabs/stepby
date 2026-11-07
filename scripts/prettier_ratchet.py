#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前端 `src` 的 prettier 合规面棘轮（只许降，新增即红）。

立项（b157，先量后写）：每批收口都跑 `prettier --check <改动文件>` 并记 EXIT=0，而
**全 `src` 的不合规文件数从来没有载体**。它因此一直漂且无人看得见：b156 记 44，本批实测
**46**——两批之间没有任何工具对账过这个数（前言 72(a)「记下来的数漂的时候不报错」、⑮
「写了没接线＝没写」在**度量面**上的同一件事）。

为什么本批不做"一次 `--write` 扫成 0"：
1. 清了之后没有锁，它还会涨回来——先上锁、后清零，这把锁才有意义（与 b157 对
   「指标 ↔ 文档」那一族做的事完全同构：先量出 27 条无人说明，再补文档，而不是反过来）。
2. 单批 46 个文件的格式化 diff 会把本批的真实改动淹没在排版噪声里，也让 pre-commit 钩子
   与权威轮的对账（㊲ 树哈希）复杂化；而 4 处守卫/判据按**源码文本形状**匹配（㉘/b128 那次
   `cargo fmt` 折行让锚点失配的教训），一次性重排 46 个文件必然要连带动它们，影响面属另批。
3. 于是"逐步清零"变成每批的自然动作：碰到哪个文件就顺手让它合规，棘轮只许降。

判定做**两件事**而不是只看总数（㉗ 的"分子分母一起缩"在格式面上的同形）：
  · 基线外的新增文件 ⇒ 必须为 0（"新写一个不合规 + 顺手修好一个旧的"在总数上同形）；
  · 总数 ≤ 基线总数（只许降）。
`--update-baseline` **先比后写**（⑤：退出码撤不回已经写出去的文件），且**有新增文件时拒绝落盘**
——否则等于把新写的不合规签成承诺；方向与本体刻意相反（b88 悬挂审计那条"登记通道与判定通道
共用同一份新鲜集合、方向相反"的参考实现）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

# Windows 默认 GBK：忘切 UTF-8 会在第一条中文 print 上抛（AGENTS ⑰/py_console_discipline）
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VUE = os.path.join(REPO, "stepby-vue")
BASELINE = os.path.join(REPO, "docs", "optimization", "prettier-ratchet-baseline.json")

# prettier 真正会消费的扩展名（`git ls-files` 的面里 svg/webp/png 不归它管，计入就是错的尺）
PRETTIER_EXT = {"ts", "tsx", "js", "jsx", "vue", "json", "css", "scss", "less", "html", "md", "yaml", "yml"}

# 受管辖面的下限：真实断面由 --selftest 的真树正控打印；下限取"少一半才算输入坏了"（前言 ⑥）
MIN_TRACKED_FILES = 400


def tracked_prettier_files(vue_root: str) -> list[str]:
    """由 git 派生"prettier 管辖得到哪些文件"——面自证的输入，不是本轮判定。

    必须按**所属仓**问 git：`stepby-vue` 是 root 仓的 submodule，向父仓问它里面的路径
    git 直接 rc=128（前言 74(c) 那枚被读成产品结论的 128）。
    """
    r = subprocess.run(
        ["git", "ls-files", "--", "src"],
        cwd=vue_root, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if r.returncode != 0:
        raise RuntimeError(f"git ls-files 失败（rc={r.returncode}）⇒ 采集面坏了，不得据此判合规")
    out = []
    for line in r.stdout.splitlines():
        line = line.strip().replace("\\", "/")
        if not line:
            continue
        ext = line.rsplit(".", 1)[-1].lower() if "." in line else ""
        if ext in PRETTIER_EXT:
            out.append(line)
    return sorted(out)


RE_WARN = re.compile(r"^\[warn\]\s+(\S+)\s*$")
RE_ISSUED = re.compile(r"Code style issues found in (\d+) files")
# prettier 的 warn 前缀经 chalk 上色：子进程里实测是 `ESC[33mwarn ESC[39m]`，
# 交互式终端下才是纯 `[warn]`。只认后者的解析器会得到**空集合**，而空集合在棘轮里
# 长得和"全部合规"一模一样（前言 ⑥/⑧），且第一版连 `--update-baseline` 都照样落盘。
RE_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def strip_ansi(text: str) -> str:
    return RE_ANSI.sub("", text or "")


def parse_warn_lines(raw_text: str) -> list[str]:
    """纯解析：从（已剥色的）prettier 输出里取不合规文件集合。

    单独成函数是为了让"带 ANSI 的原文必须解析出同样的路径"这条能**不跑 prettier** 就证伪——
    本批的根因正是解析器只认无色的那一半，而它坏的时候集合是空的、看起来像"全部合规"。
    剥色放在这里（而不是调用点），run_check 与自检因此共用同一份实现（㉘）。
    """
    files = []
    for line in strip_ansi(raw_text).splitlines():
        m = RE_WARN.match(line.strip())
        if m:
            files.append(m.group(1).replace("\\", "/"))
    return sorted(set(files))


def check_consistency(rc: int, current: list[str], raw_text: str) -> list[str]:
    """prettier 的三个出口必须互相咬合；任一不成立就是**判据的输入坏了**，不是"零不合规"。

    三条都免费、都不必多跑一遍工具：
      · 退出码语义（`1` ⇔ 有不合规）：rc=1 而集合为空 ⇒ 解析器漏了形状；rc=0 而集合非空 ⇒ 反方向；
      · 汇总行那句数字必须等于解析出的条数——这条原先只写在自检里，而事故恰恰发生在
        `--update-baseline` 这条**没有跑自检**的路径上（㉓：把对账提到所有真实路径共用一份实现）；
      · 集合非空却没有汇总行 ⇒ 输出形状换了（升级或包装层吃掉），解析面不可信。
    """
    bad = []
    if rc not in (0, 1):
        bad.append(f"prettier 退出码 {rc} 既不是 0（合规）也不是 1（有不合规）⇒ 检查没跑成")
    if rc == 1 and not current:
        bad.append("退出码 1（有不合规）而解析出的文件集合为空 ⇒ 解析器没吃到输出形状，"
                   "不得据此判'全部合规'，更不得据此落基线")
    if rc == 0 and current:
        bad.append(f"退出码 0（全部合规）却解析出 {len(current)} 个文件 ⇒ 两个出口互相矛盾")
    if current:
        m = RE_ISSUED.search(strip_ansi(raw_text))
        if m is None:
            bad.append("解析出不合规文件却没有'Code style issues found in N files'那句汇总"
                       " ⇒ 输出形状换了，解析面不可信")
        elif int(m.group(1)) != len(current):
            bad.append(f"汇总数 {m.group(1)} ≠ 解析集合数 {len(current)} ⇒ 有形状的 warn 行没被吃到")
    return bad


def run_check(vue_root: str) -> tuple[int, list[str], str]:
    """跑 `prettier --check src`，返回 (退出码, 不合规文件集合, 剥色后的原文)。

    剥 ANSI 与给 `NO_COLOR=1` **不是重复**：环境变量是工具自己支持的通道，可能被外层包装吞掉；
    剥码是判据侧不依赖对方行为的兜底。原文一并返回，因为 `check_consistency` 要用那句汇总数。
    """
    env = dict(os.environ, NO_COLOR="1", FORCE_COLOR="0")
    r = subprocess.run(
        ["node", "node_modules/prettier/bin/prettier.cjs", "--check", "src"],
        cwd=vue_root, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )
    raw = (r.stdout or "") + "\n" + (r.stderr or "")
    return r.returncode, parse_warn_lines(raw), raw


def load_baseline(path: str) -> dict | None:
    """读基线；读不到/坏/缺键一律返回 None（由调用方走 UNRUN，不判红）。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if not isinstance(data.get("count"), int) or not isinstance(data.get("files"), list):
        return None
    return data


def verdict(baseline: dict | None, current: list[str]) -> tuple[int, list[str], list[str]]:
    """纯判定：返回 (退出码, 新增文件, 观察行)。

    方向刻意不对称：
      · 基线外的新增文件 ⇒ **1**（有东西在变坏，且能点名到文件）；
      · 总数上升但无新增（基线记少了）⇒ **1**（基线坏了，给动作而不是替它解释）；
      · 总数下降且成员是基线子集 ⇒ **0** + 观察行（修好了，提示可收紧基线）；
      · 基线取不到 ⇒ **2**（UNRUN："证不了"与"合规"是两件事）。
    """
    cur = set(current)
    if baseline is None:
        return 2, [], ["基线读不到或形状坏了 ⇒ 本轮不作数；需要的动作："
                      "先跑 `--update-baseline`（它会先比后写，且拒绝在有新增文件时落盘）"]
    base = set(baseline["files"])
    added = sorted(cur - base)
    notes: list[str] = []
    if added:
        return 1, added, notes
    if len(cur) > int(baseline["count"]):
        return 1, [], [
            f"总数 {len(cur)} 高于基线 count={baseline['count']} 而成员未新增 ⇒ 基线记少了（写入者"
            "不是这把尺）；需要的动作：复跑 `--update-baseline` 让基线等于当前集合"]
    if len(cur) < int(baseline["count"]):
        notes.append(f"ℹ 已降 {baseline['count']} → {len(cur)}（修好了）⇒ 建议 `--update-baseline` 收紧基线")
    return 0, [], notes


def face_gaps(tracked: list[str]) -> list[str]:
    """采集面自证：扫不到文件与"扫了且干净"必须在退出码上可区分（前言 ⑥）。"""
    gaps = []
    if len(tracked) < MIN_TRACKED_FILES:
        gaps.append(
            f"受 prettier 管辖的跟踪文件只有 {len(tracked)} 个（<{MIN_TRACKED_FILES}）"
            "⇒ 采集面坏了，不得读成零不合规")
    return gaps


def emit_baseline(current: list[str], path: str) -> None:
    payload = {
        "count": len(current),
        "files": sorted(current),
        "source": "python scripts/prettier_ratchet.py --update-baseline",
        "note": "stepby-vue/src 里 prettier --check 不合规的文件集合；只许降（见本工具 docstring 与台账 b157）",
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def gate(vue_root: str, baseline_path: str) -> int:
    tracked = tracked_prettier_files(vue_root)
    gaps = face_gaps(tracked)
    if gaps:  # ⑨ 口径闸排在内容闸之前
        for g in gaps:
            print(f"[FATAL] {g}")
        return 2
    rc, current, raw = run_check(vue_root)
    bad = check_consistency(rc, current, raw)
    if bad:  # 同样是口径闸：判据的输入坏了不是"合规"，也不得据此落基线
        for g in bad:
            print(f"[FATAL] {g}")
        return 2
    print(f"采集面自证：git 跟踪且归 prettier 管辖 {len(tracked)} 个文件 / 不合规 {len(current)} 个"
          f"（rc={rc}，与集合数互证）")
    base = load_baseline(baseline_path)
    code, added, notes = verdict(base, current)
    for n in notes:
        print(n)
    if code == 1:
        if added:
            print(f"❌ 基线外的新增不合规文件 {len(added)} 个（只许降，新增即红）⇒ 把它们改掉，不要登记进基线")
            for f in added:
                print(f"    · {f}")
        else:
            print(f"❌ 不合规 {len(current)} 个而基线 count={base['count']} ⇒ 基线与集合不一致（动作见上一行）")
        return 1
    if code == 2:
        return 2
    ref = base["count"] if base else len(current)
    print(f"✅ {len(current)} 个不合规文件，未超过基线 {ref}（成员无新增）")
    return 0


def selftest() -> int:
    """合成双向 + 真树正控；条数由本脚本自打（前言 72(a)：文档不抄数）。"""
    failed: list[str] = []
    n = 0

    def expect(name: str, cond: bool, msg: str) -> None:
        nonlocal n
        n += 1
        if not cond:
            failed.append(f"{name}: {msg}")

    def bl(files: list[str]) -> dict:
        return {"count": len(files), "files": sorted(files), "source": "synth"}

    cur = ["src/a.ts", "src/b.vue", "src/c.ts"]

    # ① 成员相同且数相同 ⇒ 必须放行（正控：不是"永远红"的实现）
    code, added, _ = verdict(bl(cur), list(cur))
    expect("① 同集合必须放行", code == 0 and not added, f"实得 code={code} added={added}")

    # ② 新增一枚 ⇒ 必须点名（本体最贵的那一维：只看总数会放过它）
    code, added, _ = verdict(bl(cur), sorted(cur + ["src/new.ts"]))
    expect("② 基线外新增必须点名", code == 1 and added == ["src/new.ts"], f"实得 code={code} added={added}")

    # ③ 总数相同而成员换了 ⇒ 必须红（㉗ 的"总数口径下同形"在格式面上的断面）
    code, added, _ = verdict(bl(cur), ["src/a.ts", "src/b.vue", "src/z.ts"])
    expect("③ 成员换了而总数相同必须红", code == 1 and added == ["src/z.ts"], f"实得 code={code} added={added}")

    # ④ 修好一个（子集且更少）⇒ 不得红，但必须给收紧提示（⑩ 只打提示不算判）
    code, added, notes = verdict(bl(cur), ["src/a.ts", "src/b.vue"])
    expect("④ 降了必须放行并提示收紧",
           code == 0 and not added and any("已降" in x for x in notes),
           f"实得 code={code} notes={notes}")

    # ⑤ 基线读不到 ⇒ UNRUN(2)，不得读成"没有不合规"（⑥/⑳ 第三种结局）
    code, added, notes = verdict(None, cur)
    expect("⑤ 缺基线必须 UNRUN", code == 2 and not added and any("--update-baseline" in x for x in notes),
           f"实得 code={code} notes={notes}")
    # ⑤b 基线形状坏了（缺 files 键）同样走 None ⇒ 与"没基线"同动作，不得判红
    expect("⑤b 坏基线必须读成取不到", load_baseline_from_dict({"count": 3}) is None, "缺 files 键仍被当成可用基线")

    # ⑥ 总数高于基线而成员无新增 ⇒ 基线记少了，动作是重落基线而不是放宽判据
    #     夹具必须忠实于这一支的**可达形状**：current 是基线 files 的子集（否则先被 ② 的
    #     "新增"分支吃掉，测的就不是 count 与集合不一致这一维了——㉓ 的反面：拿用例的想象定义实现的形状）。
    code, added, notes = verdict(
        {"count": 1, "files": sorted(cur + ["src/d.ts", "src/e.ts"]), "source": "synth"}, cur)
    expect("⑥ 基线记少了必须红并给动作", code == 1 and not added and any("基线记少了" in x for x in notes),
           f"实得 code={code} added={added} notes={notes}")

    # ⑦ 面自证：低于下限必须拒绝判据（"扫不到"与"干净"在退出码上分开）
    expect("⑦ 采集面低于下限必须报缺口", len(face_gaps(["src/a.ts"])) == 1, "面坏了却没报")
    expect("⑦b 采集面达标必须无缺口", face_gaps(["src/x.ts"] * (MIN_TRACKED_FILES + 1)) == [], "达标却报缺口")

    # ⑧ 扩展名过滤：svg/webp 不得进受管辖面（把它们算进去会虚报"面很大"）
    with tempfile.TemporaryDirectory() as td:
        _probe_ext_filter(td)
        expect("⑧ 非 prettier 扩展名不进面", _EXT_FILTER_OK == "pass", f"实得 {_EXT_FILTER_OK}")

    # ⑨ RE_WARN 必须只吃整行只有路径的形状，不吃带正文的行（防把提示语读成文件名）
    ok = bool(RE_WARN.match("[warn] src/a.ts")) and not RE_WARN.match(
        "[warn] Code style issues found in 46 files. Run Prettier with --write to fix.")
    expect("⑨ 汇总行不得被当成文件名", ok, "正则把汇总行也匹配成了文件")

    # ⑩ 真树正控：git 派生的面必须远大于下限，且不合规集合必须是它的孩子集
    tracked = tracked_prettier_files(VUE)
    expect("⑩a 真树采集面 ≥ 下限", len(tracked) >= MIN_TRACKED_FILES, f"实得 {len(tracked)}")
    rc, current, raw = run_check(VUE)
    expect("⑩b 真树上三个出口必须互相咬合", check_consistency(rc, current, raw) == [],
           f"实得 {check_consistency(rc, current, raw)}")
    trk = set(tracked)
    expect("⑩c 不合规文件必须都在跟踪面里", all(f in trk for f in current),
           f"不在面里：{[f for f in current if f not in trk][:3]}")
    # ⑩d 真树断面必须**为空**（b161 清零后翻转，原文本见 git）：这条曾经是本把锁存在的
    #     理由（断面非空 ⇒ 解析器吃得到），b161 全量清零后按原用例自带的指引改成
    #     "必须为空"——否则清零本身就是红的，棘轮会逼人把格式改坏回来。
    #     反向守卫不丢：⑩b 的三出口咬合 + ⑫a 的合成事故形状仍在，解析器坏了照样红。
    expect("⑩e 真树全合规（b161 清零后本条=必须为空；若再出现不合规文件，先修文件再翻转本条）",
           len(current) == 0,
           f"实得 {len(current)}：{current[:3]}")

    # ⑫ 三出口对账的合成双向（本批根因的那一族；⑥：每条"必须报"都要有一条"必须不报"）
    good_raw = "[warn] src/a.ts\n[warn] src/b.ts\nCode style issues found in 2 files. Run Prettier with --write to fix.\n"
    expect("⑫a rc=1 而集合为空必须报（本批真实事故形状）",
           any("解析器没吃到输出形状" in x for x in check_consistency(1, [], good_raw)),
           "退出码 1 + 空集合却没被判成输入坏了")
    expect("⑫b rc=0 而集合非空必须报（反方向同样不可信）",
           any("互相矛盾" in x for x in check_consistency(0, ["src/a.ts"], good_raw)),
           "没报")
    expect("⑫c rc=2（prettier 自己没跑成）必须报",
           any("检查没跑成" in x for x in check_consistency(2, [], "boom")), "没报")
    expect("⑫d 一致形状必须不报（否则每轮必红，结局是被放宽）",
           check_consistency(1, ["src/a.ts", "src/b.ts"], good_raw) == [],
           f"实得 {check_consistency(1, ['src/a.ts', 'src/b.ts'], good_raw)}")
    expect("⑫e 集合非空而缺汇总行必须报",
           any("输出形状换了" in x for x in check_consistency(1, ["src/a.ts"], "[warn] src/a.ts\n")), "没报")
    expect("⑫f 汇总数与集合数不等必须报",
           any("≠ 解析集合数" in x for x in check_consistency(
               1, ["src/a.ts"], "Code style issues found in 9 files.")), "没报")
    # ⑫g **带 ANSI 的原文必须解析出同样的路径**——本批根因的直接证伪，也是抽纯函数的收益
    colored = ("\x1b[33m[warn\x1b[39m] src/api/flow.ts\n"
               "\x1b[33m[warn\x1b[39m] src/api/sso.ts\n"
               "Checking formatting...\n")
    expect("⑫g 带色 warn 行必须与无色解析出同一集合",
           parse_warn_lines(colored) == ["src/api/flow.ts", "src/api/sso.ts"],
           f"实得 {parse_warn_lines(colored)}")
    expect("⑫h 无色原文照常解析（两条通道共用一份实现）",
           parse_warn_lines("[warn] src/api/flow.ts\n") == ["src/api/flow.ts"],
           f"实得 {parse_warn_lines('[warn] src/api/flow.ts')}")
    # ⑫i 全合规时的输出（只有 "Checking formatting..."）必须解析成空集合而不是报错
    expect("⑫i 合规输出必须解析成空集合", parse_warn_lines("Checking formatting...\n") == [],
           f"实得 {parse_warn_lines('Checking formatting...')}")

    # ⑪ 已提交基线（若有）必须自足：count === len(files) 且集合有序无重复
    base = load_baseline(BASELINE)
    if base is None:
        expect("⑪ 基线在册（本批必须已落盘）", False, f"基线读不到：{BASELINE}")
    else:
        expect("⑪a 基线 count 与集合同数", base["count"] == len(base["files"]),
               f"count={base['count']} files={len(base['files'])}")
        expect("⑪b 基线 files 有序且无重复",
               base["files"] == sorted(set(base["files"])), "集合未排序或有重复")

    print(f"SYNTH_{'FAIL' if failed else 'OK'} {n} 条双向")
    for f in failed:
        print("  ✗ " + f)
    return 1 if failed else 0


def load_baseline_from_dict(data: dict) -> dict | None:
    """把 load_baseline 的**形状闸**单独暴露出来供合成用例喂坏字典。

    不这么做的话 ⑤b 那条只能靠临时文件，而临时文件测的是 OSError 支、不是缺键支——
    两支的成因不同（前言 ㉓：夹具必须忠实于被测的那一条分支）。
    """
    if not isinstance(data, dict):
        return None
    if not isinstance(data.get("count"), int) or not isinstance(data.get("files"), list):
        return None
    return data


_EXT_FILTER_OK = "unset"


def _probe_ext_filter(tmpdir: str) -> None:
    """⑧ 的活体对照：在临时仓里 git add 三种扩展名，只有 prettier 管辖的那两种应进面。"""
    global _EXT_FILTER_OK
    import subprocess as sp
    paths = {"src/a.ts": "x", "src/b.vue": "y", "src/icon.svg": "z", "src/keep.png": "q"}
    for rel, body in paths.items():
        p = os.path.join(tmpdir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
    for cmd in (["git", "init", "-q"], ["git", "add", "-A"]):
        r = sp.run(cmd, cwd=tmpdir, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            _EXT_FILTER_OK = f"git 不可用（rc={r.returncode}）⇒ 本条未受力"
            return
    got = tracked_prettier_files(tmpdir)
    _EXT_FILTER_OK = "pass" if got == ["src/a.ts", "src/b.vue"] else f"实得 {got}"


def main() -> int:
    ap = argparse.ArgumentParser(description="stepby-vue/src 的 prettier 合规面棘轮（只许降，新增即红）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--update-baseline", action="store_true", help="先比后写；有基线外新增文件时拒绝落盘")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if args.update_baseline:
        tracked = tracked_prettier_files(VUE)
        if face_gaps(tracked):
            print("[FATAL] 采集面低于下限 ⇒ 拒绝落基线（会把坏面签成承诺）")
            return 2
        rc, current, raw = run_check(VUE)
        # 落盘这条路径**必须**跑同一份对账：本批第一次落基线时就是因为这里只判了 rc，
        # 于是解析出的空集合被直接签成"零不合规"的承诺（而真树是 46）。
        bad = check_consistency(rc, current, raw)
        if bad:
            for g in bad:
                print(f"[FATAL] {g}")
            return 2
        base = load_baseline(BASELINE)
        code, added, _ = verdict(base, current)
        if added:
            print("❌ 有基线外的新增不合规文件 ⇒ 登记它们等于把新写的坏形状签成承诺。先修再落：")
            for f in added:
                print(f"    · {f}")
            return 1
        emit_baseline(current, BASELINE)
        print(f"✅ 基线已落盘：{len(current)} 个文件 → {os.path.relpath(BASELINE, REPO)}")
        return 0
    return gate(VUE, BASELINE)


if __name__ == "__main__":
    sys.exit(main())
