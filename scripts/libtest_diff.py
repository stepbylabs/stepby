"""两轮 `cargo test --lib` 日志的**用例名集合差**——把"本批 +N 条"这句话做成可复跑的取数器。

## 为什么必须有这一条

AGENTS 前言 ㉘ 定过「用例数只能由 runner 给」，但**总数之差**只回答"多几条"，不回答
"多在哪"。每一批收口都要回答后者（b149 临时写了一份一次性脚本，b150 又要写第二份——
一次性取证产物的下场必然是"下一批重做一遍，且重做时会撞在自己的空参考集上"，前言 ㉙）。
本脚本把这件事收成常驻工具。

## 四条判据形状，各挡一种"看着像结论"的坏形态

1. **只取第一段** libtest 的 `test … ok` 名字，遇到第一行 `test result:` 即停。
   整串日志（fmt → clippy → libtest → governance → migration → docgate 依次追加）里
   不停在第一个汇总行，就会把 governance / migration 的用例名算进"后端 lib"这一族，
   差集多出来的不是本批新增（⑧「标签与计数同源」）。
2. **采集面下限**：任一侧解析出 `<500` 个名字 ⇒ `[FATAL]` + 退出 1。
   "一条名字都没取到"与"取到了且干净"在报告里逐字节同形（②/⑥）。
3. **汇总行与名字集合同数**：新日志的 `test result: ok. N passed` 必须等于名字集合的大小。
   不等 ⇒ 取的段不对（同一文件里追加了第二轮，或读的是集成测试段）。
   这一条同时挡住"日志属于别的批次"——b149 那次把 governance 的 24 条算进来正是这个形状。
4. **消失的一侧逐条打印**：条数只降不升是常态，但**改名与删除在总数上同形**，
   只有名字集合能区分（b89 那 `-1` 是 `init_clamps_out_of_range_values` 改名，
   不是丢失——当时靠集合差才敢这么写）。

用法：
    python scripts/libtest_diff.py <旧日志> <新日志> [旧标签] [新标签]
    python scripts/libtest_diff.py --selftest        # 双向自检，条数由脚本自打

退出码：0 对账成立；1 输入坏了 / 自检红。**本工具不判产品**——它是尺，不是闸，
所以没有"绿/红"结论，也没有本体门禁条目（见 `run-gates.py` 的 `SELFTEST_ONLY` 登记理由）。
"""

import argparse
import collections
import io
import os
import re
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
# b337：stderr 同口径（只切 stdout 时诊断走 GBK，父进程按 UTF-8 捕获会整段丢）
sys.stderr.reconfigure(encoding="utf-8")

OK_RE = re.compile(r"^test ([\w:]+) \.\.\. ok", re.M)
RESULT_RE = re.compile(r"test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored")
# 采集面下限：本仓后端 lib 用例名在 b149 断面是 2128、b150 是 2136，而**任何一批都不可能低于三位数**。
# 取 500 而不是取"上一批的数"——把历史断面写进代码就是给它发了一张"每轮都要人工核对"的期票（⑰）。
MIN_NAMES = 500


def names(path):
    """取**第一段** libtest 的 ok 名集合（见模块文档判据 1）。"""
    out = set()
    with io.open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("test result:"):
                break
            m = re.match(r"^test ([\w:]+) \.\.\. ok", line)
            if m:
                out.add(m.group(1))
    return out


def summary(path):
    """新日志的 `test result: ok.` 汇总行三元组；取**第一行**（判据 1 同口径）。"""
    with io.open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("test result:"):
                m = RESULT_RE.match(line)
                if not m:
                    return None
                return tuple(int(x) for x in m.groups())
    return None


def reconcile(old_path, new_path, old_tag="旧", new_tag="新"):
    """返回 (是否成立, 打印行列表)。坏了的一侧一律 `(False, …)`，不得静默返回空集。"""
    out = []
    old, new = names(old_path), names(new_path)
    for tag, s in ((old_tag, old), (new_tag, new)):
        if len(s) < MIN_NAMES:
            return False, [
                f"[FATAL] {tag} 只解析出 {len(s)} 个用例名（下限 {MIN_NAMES}）"
                f" ⇒ 输入不是 libtest 段或日志坏了，本次对账不作数"
            ]
    out.append(f"{old_tag} ok 名 = {len(old)}  {new_tag} ok 名 = {len(new)}")
    add, rem = sorted(new - old), sorted(old - new)
    out.append(f"新增 {len(add)} 消失 {len(rem)}")
    face = collections.Counter(n.rsplit("::", 1)[0] for n in add)
    for k, v in sorted(face.items(), key=lambda x: (-x[1], x[0])):
        out.append(f"  +{v} {k}")
    if rem:
        out.append("--- 消失明细（改名还是删除，逐条定性）---")
        for n in rem:
            out.append(f"  - {n}")
    # 同一条 delta 还要能对上"新增数 = 新汇总 passed − 旧汇总 passed"——
    # 只对名字不对汇总，会把"某批删了一条又加了三条"报成 +3（总数其实是 +2）。
    s_new = summary(new_path)
    s_old = summary(old_path)
    if s_new is None:
        return False, out + ["[FATAL] 新日志里没有 `test result: ok.` 汇总行 ⇒ 这一轮没跑完，不得取数"]
    passed, failed, ignored = s_new
    if passed != len(new):
        return False, out + [
            f"[FATAL] 汇总 passed={passed} 与名字集合 {len(new)} 不等"
            f" ⇒ 取的段不对（同一文件里追加了第二轮，或读的是集成测试段）"
        ]
    out.append(f"对账通过：passed={passed} failed={failed} ignored={ignored}（与名字集合同数）")
    if failed:
        out.append(f"⚠ 本轮有 {failed} 条失败 ⇒ 条数差只在「两侧都全绿」时才可读成「净增减」")
    if s_old and s_old[1]:
        out.append(f"⚠ 旧轮有 {s_old[1]} 条失败 ⇒ 同上，旧断面的条数不可用作差的分母")
    return True, out


def _write_log(dirpath, name, cases, passed=None, extra_failed=0):
    """造一份最小 libtest 日志：cases 是 `mod::t` 名字列表，末尾追加汇总行。

    passed 默认等于 len(cases)；`extra_failed` 会加进汇总行的 failed，
    用于造"名字集合与汇总同数 / 不同数"这一对相反形状。
    """
    p = os.path.join(dirpath, name)
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write("running 1000 tests\n")
        for c in cases:
            f.write(f"test {c} ... ok\n")
        # 第二段：governance 的用例名——**必须不被取到**（判据 1 的靶子）
        f.write(f"test result: ok. {passed if passed is not None else len(cases)} passed; "
                f"{extra_failed} failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.00s\n")
        for i in range(5):
            f.write(f"test governance::outsider_{i} ... ok\n")
        f.write("test result: ok. 5 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.00s\n")
    return p


def run_selftest() -> int:
    """双向自检：正控必须成立、每条反脆弱必须响亮失败、且**第二段的名字不得混进集合**。"""
    checks = []
    base = ["a::t1", "a::t2", "b::t3"] + [f"c::m{i}" for i in range(497)]
    with tempfile.TemporaryDirectory() as d:
        old = _write_log(d, "old.log", base)
        new = _write_log(d, "new.log", base + ["b::t3_new", "b::t4_new"])

        # ① 正控：纯新增必须对上"新增 2 / 消失 0 / +2 b"
        ok, lines = reconcile(old, new, "旧", "新")
        checks.append(("正控：新增两条必须成立且按模块归组",
                       ok and any("新增 2 消失 0" in x for x in lines) and any("+2 b" in x for x in lines)))

        # ② 第二段（governance）不得混进集合——否则总数会被别的门禁的账污染
        checks.append(("采集面只取第一段（governance 的 5 条不得进集合）",
                       len(names(new)) == len(base) + 2))

        # ③ 改名与删除在总数上同形，必须靠"消失明细"区分
        moved = [n for n in base if n != "a::t1"] + ["a::t1_renamed"]
        moved_p = _write_log(d, "moved.log", moved)
        ok3, lines3 = reconcile(old, moved_p, "旧", "新")
        checks.append(("改名必须报出消失明细（不能只报 +1）",
                       ok3 and any("消失明细" in x for x in lines3) and any("- a::t1" in x for x in lines3)))

        # ④ 名字集合与汇总不同数 ⇒ FATAL（同一条日志里追加了第二轮的形状）
        dup = _write_log(d, "dup.log", base, passed=len(base) + 3)
        ok4, lines4 = reconcile(old, dup, "旧", "新")
        checks.append(("汇总 passed 与名字集合不等必须拒绝取数",
                       (not ok4) and any("与名字集合" in x for x in lines4)))

        # ⑤ 输入根本不是 libtest 段 ⇒ FATAL，不得报成"消失 2136 条"
        junk = os.path.join(d, "junk.log")
        with io.open(junk, "w", encoding="utf-8", newline="") as f:
            f.write("Compiling stepby-axum v0.3.0\nwarning: unused import\n")
        ok5, lines5 = reconcile(old, junk, "旧", "新")
        checks.append(("非 libtest 输入必须响亮失败（不得把空集当成'全删了'）",
                       (not ok5) and any("不作数" in x for x in lines5)))

        # ⑥ 汇总行不是 `ok.`（整轮 failed）⇒ 取不到汇总 ⇒ FATAL
        failed_all = os.path.join(d, "failed.log")
        with io.open(failed_all, "w", encoding="utf-8", newline="") as f:
            f.write("test a::t1 ... FAILED\n\ntest result: FAILED. 0 passed; 1 failed; 0 ignored\n")
        checks.append(("全轮失败时没有 `test result: ok.` ⇒ 拒绝取数", summary(failed_all) is None))

        # ⑦ 下限必须抛**且必须抛在"下限"上**（防它退化成"随便什么 FATAL 都算过"）
        tiny = _write_log(d, "tiny.log", ["x::1", "x::2"], passed=2)
        ok7, lines7 = reconcile(old, tiny, "旧", "新")
        checks.append(("新侧低于下限必须 FATAL 且文案点名下限",
                       (not ok7) and any(f"下限 {MIN_NAMES}" in x for x in lines7)))

        # ⑧ 有失败的一侧必须留痕（条数差不可当"净增减"读）
        with_failed = _write_log(d, "wf.log", base, extra_failed=2)
        ok8, lines8 = reconcile(with_failed, new, "旧", "新")
        checks.append(("旧轮有失败必须打警示行（分母不可用）",
                       ok8 and any("不可用作差的分母" in x for x in lines8)))

    failed = [name for name, passed_ in checks if not passed_]
    if failed:
        print("SYNTH_FAIL:")
        for name in failed:
            print(f"  · {name}")
        return 1
    print(f"SYNTH_OK libtest 用例名对账 {len(checks)} 条双向通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("old", nargs="?")
    ap.add_argument("new", nargs="?")
    ap.add_argument("old_tag", nargs="?", default="旧")
    ap.add_argument("new_tag", nargs="?", default="新")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return run_selftest()
    if not a.old or not a.new:
        print("[FATAL] 需要两个日志路径（旧 新）；自检走 --selftest")
        return 1
    ok, lines = reconcile(a.old, a.new, a.old_tag, a.new_tag)
    for x in lines:
        print(x)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
