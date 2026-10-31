#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
工作树行尾对账（b140 新增）。

判的是什么
    三仓的 `.gitattributes` 都写着 `* text=auto eol=lf`，仓内 blob 一直是 LF。但**策略没有任何
    载体**，于是工作树可以随意漂成 CRLF 而无人报：本批实测根仓 16 个跟踪文件（含
    `doc_baseline_check.py`、`prod_face.py`、`config_parity_scan.py` 等 8 把判据脚本本体）是
    `i/lf w/crlf`，而 `git status` 因为 `core.autocrlf=true` 的清洗语义**一字不显**。

为什么这不是风格问题
    同一份代码在两台机器上会给出不同结论，而且判据自己就是受害者：本批 `src/api/tool/gen.test.ts`
    用跨行哨兵 `\\n}\\n` 匹配源码，工作树被批量编辑脚本写成 CRLF 后哨兵永不成立 ⇒ 全量 vitest
    一条**假红**（台账 b140 §3.3）。`scripts/*.sh`、`templates/*.tera`（rust-embed 编译期原样嵌入）
    同理 —— stepby-axum/.gitattributes 的注释里就记着一次实测。

判据方向
    豁免通道就是 `.gitattributes` 本身（`*.bat text eol=crlf` 是声明在版本库里、带注释的事实），
    **不再建第二张豁免表** —— 同一件事写两份必然漂。所以这里只判"工作树/索引是否等于**声明的**
    行尾"，而声明本身的正确性由 R5 判（策略行必须在册）。

四条判据（口径闸 R5 与采集面闸排在内容闸之前 —— AGENTS 测试门禁 ⑨）
    R5 仓的 `.gitattributes` 必须含 `* text=auto eol=lf`；缺 ⇒ 判据在判一个不存在的事实。
    R1 工作树行尾必须等于该文件声明的 `eol=`；`w/mixed` 在任何期望下都不合法。
    R2 `-text` / `binary` 声明与 gitlink 不判行尾，但**必须计数并打印** ——
       "一条都没判"与"判了且干净"不得同形（AGENTS ⑥）。
    R3 每个跟踪文件必须有规则命中；git 把未命中报成 **`attr/`（空值，不是字面 unspecified）**，
       而落在 `core.eol`/`core.autocrlf` 上 = 随机器变 ⇒ 红。
    ——
    **曾写下、被盘上证伪后撤掉的一条（负结论也是交付物）**：R4「文本 blob 必须是 `i/lf`」。
    三条探针（/tmp/eolprobe*）实测：含 NUL 的文件无论有没有规则、`core.autocrlf` 开或关，一律报
    `i/-text w/-text`；纯文本在 `autocrlf=true` 下恒 `i/lf` ⇒ `i/crlf` 对文本文件**结构上不可达**，
    唯一能造出它的是显式 `-text` 声明，而那正是"别动我的行尾"的合法意图（`.patch` 夹具之类）。
    留一条永不命中或必然误报的判据是每轮产出噪声的负资产（AGENTS ⑯(c)）⇒ 撤判据，并把这个
    形状签成自检里的一条"不得报"反证（组 B 的 detext.dat）。

退出码
    0 = 干净；1 = 有行尾违规（处置：按声明归一那些文件的字节）；
    2 = UNRUN（git 不可用 / 仓不存在 / 缺 .gitattributes / 采集面低于下限 / 出现读不出的 eol
        取值）—— "没扫到"永远不得读成"没有漂移"。
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

# 路径由脚本位置反推仓根，不写死任何副本树（AGENTS ②）
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPOS = (".", "stepby-axum", "stepby-vue")
POLICY_LINE = "* text=auto eol=lf"

# 采集面下限：远低于现量（根 205 / axum 705 / vue 1074），日常增删文件碰不到它，
# 而"仓定位错了 / git 输出解析坏了 / 路径写歪"一定会跌破 —— 跌破 ⇒ UNRUN，不是"干净"。
MIN_FILES = {".": 100, "stepby-axum": 400, "stepby-vue": 700}

WORK_SHAPES = ("w/lf", "w/crlf", "w/mixed", "w/none", "w/-text")


class InputError(Exception):
    """判据的输入坏了 —— 一律 UNRUN(2)，不得据此得出任何关于仓库的结论。"""


def git(dirpath, *args):
    proc = subprocess.run(["git", "-C", dirpath, *args], capture_output=True)
    if proc.returncode != 0:
        raise InputError(f"git {' '.join(args)} 失败：{proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout.decode("utf-8", "replace")


def read_policy(dirpath):
    path = os.path.join(dirpath, ".gitattributes")
    if not os.path.isfile(path):
        raise InputError(f"缺 .gitattributes（{path}）—— 策略不存在，判据无从判起")
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read().splitlines()


def parse_eol_rows(dirpath):
    """`git ls-files --eol` 的行形状：`i/lf    w/lf    attr/text=auto eol=lf \\t path`。

    attr 段本身含空格，所以路径只能按**最后一个制表符**取；取不到就抛，
    不得退化成 `split()[-1]`（路径含空格时会把半截路径当成行尾值读）。
    """
    rows = []
    for line in git(dirpath, "ls-files", "--eol").splitlines():
        if not line.strip():
            continue
        head, sep, path = line.rpartition("\t")
        if not sep:
            raise InputError(f"`git ls-files --eol` 输出没有制表符分隔，形状已变：{line!r}")
        fields = head.split()
        if len(fields) < 3:
            raise InputError(f"行首字段数不足（期望 i/ w/ attr/）：{line!r}")
        attr = " ".join(fields[2:])
        if not attr.startswith("attr/"):
            raise InputError(f"attr 段形状已变（判据要按声明取期望）：{line!r}")
        rows.append({"path": path, "index": fields[0], "work": fields[1], "attr": attr[len("attr/"):]})
    return rows


def audit(dirpath, label, floor):
    """唯一实现：真实仓与合成夹具走同一条码（两份实现必漂）。"""
    reds = []
    stats = {"files": 0, "binary": 0, "gitlink": 0, "none": 0, "crlf_expected": 0}
    if not os.path.isdir(dirpath):
        raise InputError(f"目录不存在：{dirpath}")
    if POLICY_LINE not in read_policy(dirpath):  # R5
        reds.append(f"[R5] {label}：.gitattributes 里没有 `{POLICY_LINE}` 这一行 —— 仓内 blob 全是 LF 的事实失去了策略来源")

    rows = parse_eol_rows(dirpath)
    stats["files"] = len(rows)
    if stats["files"] < floor:
        raise InputError(
            f"{label}：只扫到 {stats['files']} 个跟踪文件（下限 {floor}）—— 扫不全不等于没有漂移，本轮不作数"
        )

    for row in rows:
        path, index_eol, work_eol, attr = row["path"], row["index"], row["work"], row["attr"]
        # R2：显式 `-text` / `binary` 声明与 gitlink 不判行尾，但必须留痕
        if "-text" in attr or work_eol == "w/-text" or index_eol == "i/-text":
            stats["binary"] += 1
            continue
        if work_eol == "w/" or index_eol == "i/":
            stats["gitlink"] += 1
            continue
        expects_crlf = "eol=crlf" in attr
        if expects_crlf:
            stats["crlf_expected"] += 1
        if work_eol == "w/none":  # 单行/空文件：没有行尾可判
            stats["none"] += 1
            continue
        if work_eol not in WORK_SHAPES:
            raise InputError(f"{label}：{path} 的工作树行尾取值 {work_eol!r} 是判据没学过的新形状 —— 不得按'未知即通过'放过")
        if work_eol == "w/mixed":
            reds.append(f"[R1] {label}：{path} 工作树是 mixed（同一文件里混用 LF 与 CRLF）")
        elif expects_crlf and work_eol == "w/lf":
            reds.append(f"[R1] {label}：{path} 声明 eol=crlf，工作树却是 LF")
        elif not expects_crlf and work_eol == "w/crlf":
            reds.append(
                f"[R1] {label}：{path} 声明 eol=lf，工作树却是 CRLF（blob 仍是 LF ⇒ git status 一字不显，只有这里看得见）"
            )
        if attr == "":  # R3 —— git 把"没有规则命中"报成空值，不是字面 unspecified
            reds.append(f"[R3] {label}：{path} 没有任何 .gitattributes 规则命中（attr 为空值）")
    return reds, stats


def repo_dir(repo):
    return ROOT if repo == "." else os.path.join(ROOT, repo)


def run_gate():
    all_reds = []
    for repo in REPOS:
        reds, stats = audit(repo_dir(repo), repo, MIN_FILES[repo])
        skipped = stats["binary"] + stats["gitlink"] + stats["none"]
        print(
            f"  {repo}: 跟踪文件 {stats['files']}（不判行尾 {skipped}：二进制或 -text {stats['binary']} / "
            f"gitlink {stats['gitlink']} / 无行尾 {stats['none']}；声明 eol=crlf {stats['crlf_expected']}）"
        )
        all_reds.extend(reds)
    if all_reds:
        for red in all_reds:
            print(f"  FINDING {red}")
        print(f"[FAIL] 工作树/索引行尾与声明不符：{len(all_reds)} 处 —— 处置：按声明归一该文件的字节")
        return 1
    print("[OK] 三仓工作树/索引行尾全部等于 .gitattributes 声明")
    return 0


# --------------------------------------------------------------------------
# 自检：夹具必须是**真 git 仓**，因为被审对象就是 `git ls-files --eol` 的输出；
# 拿假行尾喂进去只测了自己的解析器，测不到"git 会不会这样报"。
# --------------------------------------------------------------------------

GITATTR_FULL = "* text=auto eol=lf\n*.bat text eol=crlf\n*.png binary\ndetext.dat -text\n"


def make_repo(dirpath, gitattributes):
    os.makedirs(dirpath)
    subprocess.run(["git", "-C", dirpath, "init", "-q"], check=True, capture_output=True)
    # 本机 core.autocrlf=true 会把 checkout 写成 CRLF；夹具必须自己声明，否则组 B 的
    # "声明 crlf 却写 LF"这一支在本机根本造不出来 —— 判据的输入不能由机器决定（AGENTS ④）
    for key, value in (
        ("core.autocrlf", "false"),
        ("core.eol", "lf"),
        ("user.email", "gate@example.invalid"),
        ("user.name", "gate"),
    ):
        subprocess.run(["git", "-C", dirpath, "config", key, value], check=True, capture_output=True)
    with open(os.path.join(dirpath, ".gitattributes"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(gitattributes)


def add_file(dirpath, name, data):
    with open(os.path.join(dirpath, name), "wb") as handle:
        handle.write(data)
    subprocess.run(["git", "-C", dirpath, "add", "-f", "--", name], check=True, capture_output=True)


def hit(reds, name, rule=None):
    """按 `：path ` 精确取条目 —— 不能用裸子串：实测 `crlf.txt` 里就含着 `lf.txt`，
    拿子串当"对照组不得被连坐"的判据会把别人的违规算成对照组红了（本批自检第一次就撞上）。
    """
    return any(f"：{name} " in r and (rule is None or r.startswith(rule)) for r in reds)


def selftest():
    passed = 0
    failed = []

    def expect(name, ok, detail=""):
        nonlocal passed
        if ok:
            passed += 1
        else:
            failed.append(f"{name} ⇒ {detail}")

    work = tempfile.mkdtemp(prefix="stepby_eol_synth_")
    try:
        # ---- 组 A：全部合规的夹具必须 0 红（否则判据会把正确状态判成缺陷） ----
        clean = os.path.join(work, "clean")
        make_repo(clean, GITATTR_FULL)
        add_file(clean, "a.txt", b"one\ntwo\n")             # LF，声明 eol=lf
        add_file(clean, "b.bat", b"@echo off\r\n")          # CRLF 且声明 eol=crlf ⇒ 合法
        add_file(clean, "c.txt", b"no newline")             # 无行尾
        add_file(clean, "d.png", b"\x89PNG\x00\x01binary")  # 二进制
        add_file(clean, "detext.dat", b"x\r\n")             # 显式 -text：CRLF 是它的声明
        reds, stats = audit(clean, "clean", 0)
        expect("A 合规夹具必须 0 红", reds == [], f"实际 {reds}")
        expect("A2 采集面计数等于条目数", stats["files"] == 5, f"实际 {stats['files']}")
        expect("A3 -text 与 binary 都跳过且留痕", stats["binary"] == 2, f"实际 {stats}")
        expect("A4 无行尾被计数且不误报", stats["none"] == 1, f"实际 {stats}")
        expect("A5 声明 eol=crlf 的面被计数", stats["crlf_expected"] == 1, f"实际 {stats}")

        # ---- 组 B：把缺陷形状逐条放进去，每条必须各自被抓，且对照组不得被连坐 ----
        dirty = os.path.join(work, "dirty")
        make_repo(dirty, GITATTR_FULL)
        add_file(dirty, "ok.txt", b"x\n")                   # 对照组：必须不报
        add_file(dirty, "crlf.txt", b"x\r\n")               # R1：声明 lf 却是 CRLF
        add_file(dirty, "mixed.txt", b"x\r\ny\n")           # R1：mixed
        add_file(dirty, "bat_lf.bat", b"@echo off\n")       # R1：声明 crlf 却是 LF
        add_file(dirty, "detext.dat", b"x\r\n")             # 被证伪的 R4 形状：必须不报
        reds, stats = audit(dirty, "dirty", 0)
        joined = " | ".join(reds)
        expect("B1 CRLF 漂移必须被抓", hit(reds, "crlf.txt", "[R1]"), joined)
        expect("B2 mixed 必须被抓", hit(reds, "mixed.txt", "[R1]"), joined)
        expect("B3 声明 crlf 却写 LF 也要被抓（反向）", hit(reds, "bat_lf.bat", "[R1]"), joined)
        expect("B4 合规的那条不得被连坐", not hit(reds, "ok.txt"), joined)
        expect("B5 -text 声明的 CRLF 不得报（撤掉的 R4 正是会误报它的那条）", not hit(reds, "detext.dat"), joined)
        expect("B6 违规数恰为 3（不重复报也不漏报）", len(reds) == 3, f"实际 {len(reds)}：{joined}")

        # ---- 组 C：策略文件本身坏了 ⇒ R5 + R3，且必须点名 ----
        nopolicy = os.path.join(work, "nopolicy")
        make_repo(nopolicy, "*.png binary\n")               # 没有 `* text=auto eol=lf`
        add_file(nopolicy, "a.txt", b"x\n")
        reds, stats = audit(nopolicy, "nopolicy", 0)
        joined = " | ".join(reds)
        expect("C1 缺策略行必须红（R5）", any(r.startswith("[R5]") for r in reds), joined)
        expect("C2 规则未命中必须红（R3，attr 报成空值）", hit(reds, "a.txt", "[R3]"), joined)

        # ---- 组 D：输入坏了 ⇒ 抛 InputError，不得返回空集合当"干净" ----
        empty = os.path.join(work, "empty")
        make_repo(empty, GITATTR_FULL)                      # 一个跟踪文件都没有
        try:
            audit(empty, "empty", 1)
            expect("D1 采集面跌破下限必须抛（不得读成 0 违规）", False, "没抛")
        except InputError as exc:
            expect("D1 采集面跌破下限必须抛（不得读成 0 违规）", "不作数" in str(exc), str(exc))
        try:
            audit(os.path.join(work, "nosuchdir"), "nosuch", 0)
            expect("D2 目录不存在必须抛", False, "没抛")
        except InputError as exc:
            expect("D2 目录不存在必须抛", "不存在" in str(exc), str(exc))
        nogit = os.path.join(work, "nogit")
        os.makedirs(nogit)
        with open(os.path.join(nogit, ".gitattributes"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(GITATTR_FULL)
        try:
            audit(nogit, "nogit", 0)
            expect("D3 非 git 目录必须抛（不得把扫不到读成干净）", False, "没抛")
        except InputError:
            expect("D3 非 git 目录必须抛（不得把扫不到读成干净）", True)

        # ---- 组 E：真实仓正控 —— 判据的输入在真树上非空、形状对、当前干净 ----
        real_reds = []
        for repo in REPOS:
            reds, stats = audit(repo_dir(repo), repo, MIN_FILES[repo])
            expect(f"E{repo} 采集面过下限", stats["files"] >= MIN_FILES[repo], f"实际 {stats['files']}")
            real_reds.extend(reds)
        expect("E9 真实树当前 0 违规（本批已把根仓 16 处归一）", real_reds == [], f"实际 {len(real_reds)} 条")

        # ---- 组 F：接线反查 —— 写了没接线 = 没写 ----
        with open(os.path.join(ROOT, "scripts", "run-gates.py"), encoding="utf-8") as handle:
            gate_src = handle.read()
        expect("F1 本体条目在册", '"scripts/eol_discipline.py"]' in gate_src, "run-gates.py 里没有本体条目")
        expect("F2 自检条目在册", '"scripts/eol_discipline.py", "--selftest"]' in gate_src, "run-gates.py 里没有 --selftest 条目")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print(f"SYNTH_{'OK' if not failed else 'FAIL'} {passed} 条双向" + ("" if not failed else f"；失败 {len(failed)} 条"))
    for item in failed:
        print(f"  SYNTH_FAIL_CASE {item}")
    return 0 if not failed else 1


def main():
    parser = argparse.ArgumentParser(description="工作树/索引行尾与 .gitattributes 声明对账")
    parser.add_argument("--selftest", action="store_true", help="跑合成夹具（临时真仓），并读真实仓做正控")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    try:
        return run_gate()
    except InputError as exc:
        print(f"[FATAL] 本轮不作数：{exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
