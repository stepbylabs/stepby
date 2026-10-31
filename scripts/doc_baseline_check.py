#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档现行基线对账锁（§10 N-5）。

背景：`AGENTS.md` 测试门禁全景里的"现行数字"每批都靠人手更新，而同一张表里还保留着
b77/b78/b79 的历史数字。人手抄一次就漂一次：deep-e2e 模块数写 86、vitest 写 95/1212、
后端 lib 写 1554——这些历史值都被当成"现行值"引用过。

本判据把**当前行**的数字抽出来，与 `docs/optimization/current-baselines.json` 逐项比对；
JSON 是每批收口时写入的实测值（证据来源写在 `source` 字段）。历史数字留在正文里不参与
比对，因为它们的标签带批次号（`b78 为 1544` 等），本脚本只认行首的现行单元格。
读取的文档是**两份**（b87 起）：`AGENTS.md` 的门禁表现行行 + `TESTING.md` 的门禁表现行值——
同一事实写进两份文档正是本判据要防的形态（实测漂过：工具早已 19 组，TESTING.md 仍写 14 组）。

为什么不是"自动从测试日志抓"：日志路径/格式随套件变化，判据会先坏在解析上；把实测值
收口时写进 JSON 并让脚本校验"文档 == JSON"，至少能保证**引用现行值的人看到的是同一份数**。
`--selftest` 对每个捕获组做 +1 变异并要求转红，防止正则失配后"零捕获也打 PASS"。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile

# Windows 控制台默认 GBK：判据里的 ✅/❌ 会抛 UnicodeEncodeError（本仓已在第三个判据脚本上复发，
# 见 AGENTS §10 N-14 的同一条修法）——新写判据脚本必须显式把 stdio 切到 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENTS = os.path.join(REPO, "AGENTS.md")
TESTING = os.path.join(REPO, "TESTING.md")
BASELINES = os.path.join(REPO, "docs", "optimization", "current-baselines.json")

# (JSON 路径, 人类标签, 正则, 编译旗标, 所在文档)
# 正则必须锚定到"行首表格单元格"或"现行值标签"，不匹配正文里的历史数字。
PATTERNS = [
    ("main.features", "e2e 主套件 features", r"^\| e2e 主套件（main\.mjs） \| (\d+) features", re.M, "AGENTS"),
    ("main.checks", "e2e 主套件断言数", r"= (\d+) 断言 / ❌0 / (\d+) SKIP", re.M, "AGENTS"),
    ("deep.modules", "deep-e2e 模块数", r"^\| deep-e2e（deep-e2e\.mjs） \| \*\*(\d+) 模块 / (\d+)✅", re.M, "AGENTS"),
    ("deep.pass", "deep-e2e 通过数", r"^\| deep-e2e（deep-e2e\.mjs） \| \*\*\d+ 模块 / (\d+)✅", re.M, "AGENTS"),
    ("deep.skip", "deep-e2e SKIP 数", r"^\| deep-e2e（deep-e2e\.mjs） \| \*\*\d+ 模块 / \d+✅ / ❌\d+ / (\d+) SKIP", re.M, "AGENTS"),
    ("a11y.checks", "a11y 检查数", r"^\| a11y 全站（a11y-full\.mjs） \| \*\*(\d+) 检查 / (\d+) FAIL", re.M, "AGENTS"),
    ("a11y.fail", "a11y 失败数", r"^\| a11y 全站（a11y-full\.mjs） \| \*\*\d+ 检查 / (\d+) FAIL", re.M, "AGENTS"),
    ("backend.libPassed", "后端 lib 测试通过数", r"^\| 后端 lib tests \| \*\*(\d+) passed / (\d+) ignored", re.M, "AGENTS"),
    ("backend.ignored", "后端 lib ignored 数", r"^\| 后端 lib tests \| \*\*\d+ passed / (\d+) ignored", re.M, "AGENTS"),
    ("frontend.files", "前端单测文件数", r"^\| 前端单测（vitest） \| \*\*(\d+) 文件 / (\d+) 例", re.M, "AGENTS"),
    ("frontend.cases", "前端单测用例数", r"^\| 前端单测（vitest） \| \*\*\d+ 文件 / (\d+) 例", re.M, "AGENTS"),
    # b87 新增：TESTING.md 的门禁表也抄了"现行组数"，而这类数**只有工具自己打才不会漂**——
    # 实测漂过一回：工具早已是 19 组，TESTING.md 仍写"现 **14 组**"（同一事实两处各写一份）。
    ("gates.freshSynth", "产物新鲜度自检组数（TESTING.md）", r"，现 \*\*(\d+) 组\*\*（b86", re.M, "TESTING"),
    # b89 项 14：**能由工具算出来的数，抄进文档就必须被工具对账**。
    # 门禁条数是每批都会动的一个：AGENTS 前言㉙/悬挂行里写着"电池 65→67→68→70 把"，
    # 而 b89 一次加了 4 把（prodsynth/hygsynth/ifletsynth/hygqualified）——历史行不改（那是事实），
    # 但**现行行**必须由 `run-gates.py --count` 给并且被这一把锁钉住（见 DERIVED）。
    ("gates.countAgents", "门禁电池现行条数（AGENTS.md）",
     r"^\| 门禁电池总条数 \| \*\*(\d+) 把\*\*", re.M, "AGENTS"),
    ("gates.countTesting", "门禁电池现行条数（TESTING.md）",
     r"门禁电池现 (\d+) 把", re.M, "TESTING"),
]

#: (标签, JSON 路径, 取数命令, 参数占位) —— **期望值不来自 JSON，而来自工具本身**。
#: 为什么需要第二类：JSON 是"每批人工实测后写进去的断面"，它只对**跑出来的结果**有效；
#: 而"清单里有多少条门禁"这类数是**代码的事实**，把它抄进 JSON 等于再造第二个事实源
#: （改了 GATES 还得记得改 JSON，忘了就是一次"文档与 JSON 一致但与代码不一致"的假绿）。
#: 所以这一类直接执行工具、取它自己打印的数，再与两份文档的现行行对账。
DERIVED = [
    ("门禁电池条数（run-gates.py --count）", "gates.count",
     ["{py}", "scripts/run-gates.py", "--count"]),
]

#: 受派生项管辖的文档行（同一命令可喂多行——"同一事实写两份文档"正是本判据要防的形态）
DERIVED_DOC_ROWS = [p for (p, _l, _r, _f, _d) in PATTERNS
                    if any(p.startswith(dpath) for (_lb, dpath, _c) in DERIVED)]


def dig(doc: dict, dotted: str):
    cur = doc
    for key in dotted.split("."):
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def derived_value(cmd: list[str], py: str) -> tuple[int | None, str]:
    """执行工具并取它打印的那一个数（最后一行非空正文必须是纯数字）。

    取不到 ⇒ `(None, 原因)`，调用方必须 FATAL——**"算不出来"不得读成"没有漂移"**
    （前言 ⑧ 的 `NaN > 容差` 恒 false 同族）。
    """
    import subprocess

    argv = [py if part == "{py}" else part for part in cmd]
    try:
        proc = subprocess.run(argv, cwd=REPO, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"执行 {' '.join(argv)} 失败：{exc}"
    if proc.returncode != 0:
        return None, f"{' '.join(argv)} 退出码 {proc.returncode}（stderr: {proc.stderr[-200:]}）"
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if not lines:
        return None, f"{' '.join(argv)} 没打印任何内容"
    tail = lines[-1]
    if not re.fullmatch(r"\d+", tail):
        return None, f"{' '.join(argv)} 最后一行不是纯数字：{tail!r}"
    return int(tail), ""


def extract(texts: dict) -> tuple[dict, list[str]]:
    """返回 {json 路径: 实测值} 与"没匹配到"的标签列表。每条正则的捕获组 1 就是该行的值。"""
    found: dict[str, int] = {}
    missing: list[str] = []
    for path, label, pattern, flags, doc in PATTERNS:
        m = re.search(pattern, texts[doc], flags)
        if not m:
            missing.append(f"{label}（{doc}）")
            continue
        found[path] = int(m.group(1))
    return found, missing


def derived_prefixes() -> list[str]:
    return [dpath for _label, dpath, _cmd in DERIVED]


#: 连续空格下限。正常文档里代码/表格对齐只有几格（b140 实测现值最长串：AGENTS.md 3、
#: TESTING.md 35）；把表格**按最宽单元格补齐**的格式化器会造出成千上万格。b140 实测
#: AGENTS.md 因此膨胀到 1,277,565 字符（70.3% 是空格、最长行 55,254 字符），11 条 `^\|`
#: 锚定的现行行**全部结构性失配** —— 只报"现行行未匹配"就等于把人支使去改数字，
#: 而那 11 条数字当时一个都没错（AGENTS ⑨「错误提示把人支使去把事实签反」）。
PADDING_RUN = 200


def padding_diagnostic(texts: dict) -> list[str]:
    """这两份文档里出现量级空格膨胀就报（不依赖"是否已经把现行行打失配"——那只是症状之一）。"""
    out = []
    for doc, text in texts.items():
        run = max((len(m.group(0)) for m in re.finditer(r" {2,}", text)), default=0)
        if run >= PADDING_RUN:
            out.append(
                f"{doc} 含 {run} 个连续空格 ⇒ 该文档被 markdown 格式化器按最宽单元格对齐过"
                "（`^\\|` 锚定的现行行会因此结构性失配，diff 也不再可读）——"
                "处置：把空白归一，或从索引恢复该文档后重做编辑"
            )
    return out


def is_derived(path: str) -> bool:
    """这一项的期望值**来自工具**而不是 JSON（JSON 里不该有它，也不该由 compare() 判）。"""
    return any(path == p or path.startswith(p) for p in derived_prefixes())


def compare(found: dict, expected: dict, missing: list[str]) -> list[str]:
    problems = [f"现行行未匹配：{label}" for label in missing]
    for path, _label, _p, _f, _doc in PATTERNS:
        if path not in found or is_derived(path):
            continue
        want = dig(expected, path)
        if not isinstance(want, int):
            problems.append(f"current-baselines.json 缺少数值字段 {path}")
            continue
        if found[path] != want:
            problems.append(f"{path}: 文档={found[path]} / JSON={want}")
    return problems


def derived_problems(found: dict, want: int, prefix: str = "gates.count") -> list[str]:
    """把"能由工具算出来的数"与文档现行行比对（纯函数，自检与 `--gate` 共用一份实现）。

    `DERIVED` 里一条命令可以喂多个文档行（同一事实写两份文档正是本判据要防的形态），
    所以匹配规则按 JSON 路径前缀取（`gates.count*`）。
    """
    out = []
    for path, _label, _p, _f, _doc in PATTERNS:
        if not path.startswith(prefix) or path not in found:
            continue
        if found[path] != want:
            out.append(f"{path}: 文档={found[path]} / 工具(--count)={want}")
    return out


def run_gate() -> int:
    texts = {}
    for doc, p in (("AGENTS", AGENTS), ("TESTING", TESTING)):
        try:
            texts[doc] = open(p, encoding="utf-8").read()
        except OSError as exc:
            print(f"[FATAL] 读不到 {doc} 文档 {p}：{exc}——读不到不等于没有漂移")
            return 2
    try:
        with open(BASELINES, encoding="utf-8") as fh:
            expected = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[FATAL] 读不到 {BASELINES}：{exc}")
        return 2
    if not isinstance(expected, dict) or not expected.get("source"):
        print("[FATAL] current-baselines.json 必须带 source（这批数字从哪轮实测来）")
        return 2
    found, missing = extract(texts)
    problems = compare(found, expected, missing) + padding_diagnostic(texts)
    # 派生项：期望值来自工具，不来自 JSON
    for label, dpath, cmd in DERIVED:
        want, why = derived_value(cmd, sys.executable)
        if want is None:
            print(f"[FATAL] 派生项「{label}」算不出来：{why} ⇒ 本轮不作数（不得读成「没有漂移」）")
            return 2
        problems += derived_problems(found, want, dpath)
    if problems:
        print(f"❌ 文档现行基线漂移 {len(problems)} 处：")
        for p in problems:
            print(f"    · {p}")
        return 1
    print(f"✅ 文档现行基线一致（JSON {len(found) - len(DERIVED_DOC_ROWS)} 项 + "
          f"派生 {len(DERIVED)} 组（覆盖 {len(DERIVED_DOC_ROWS)} 个文档行）；source={expected['source']}）")
    return 0


def run_selftest() -> int:
    texts = {}
    for doc, p in (("AGENTS", AGENTS), ("TESTING", TESTING)):
        try:
            texts[doc] = open(p, encoding="utf-8").read()
        except OSError as exc:
            print(f"SYNTH_FAIL 读不到 {doc} 文档 {p}：{exc}")
            return 1
    found, missing = extract(texts)
    if missing:
        print(f"SYNTH_FAIL 现行行未匹配：{missing}")
        return 1
    if len(found) != len(PATTERNS):
        print(f"SYNTH_FAIL 只解析出 {len(found)}/{len(PATTERNS)} 项")
        return 1
    # 每个捕获组做 +1 变异：任何一条数字被改动都必须被抓到
    for path, label, pattern, flags, doc in PATTERNS:
        text = texts[doc]
        m = re.search(pattern, text, flags)
        if not m:
            print(f"SYNTH_FAIL 无法定位 {label}")
            return 1
        original = int(m.group(1))
        start, end = m.span(1)
        # 组内必须是纯数字，否则我们的 +1 变异会写坏别的内容
        if not m.group(1).isdigit():
            print(f"SYNTH_FAIL {label} 捕获组不是纯数字：{m.group(1)!r}")
            return 1
        mutated = dict(texts)
        mutated[doc] = text[:start] + str(original + 1) + text[end:]
        mutated_found, mutated_missing = extract(mutated)
        if mutated_missing or mutated_found.get(path) == original:
            print(f"SYNTH_FAIL {label} 的 +1 变异没有被解析层抓到")
            return 1
        # 对比式也必须点名这一项（防止"解析变了但 compare 没比"）。
        # 派生项走 derived_problems（它的期望值不来自 JSON，compare() 刻意跳过它）——
        # 这一支如果错用到 compare() 上，自检会红在"没被抓到"，而那恰恰是设计如此（b89 项 14）。
        if is_derived(path):
            want = next((derived_value(cmd, sys.executable)[0] for (lbl, dp, cmd) in DERIVED
                         if path.startswith(dp)), None)
            problems = derived_problems(mutated_found, want, next(
                dp for (lbl, dp, cmd) in DERIVED if path.startswith(dp)))
        else:
            problems = compare(mutated_found, found, [])
        if not any(path in x for x in problems):
            print(f"SYNTH_FAIL {label} 的 +1 变异没有被对比式点名")
            return 1
    # 派生项（b89 项 14）：期望值来自工具，所以它必须**独立**被证伪三件事
    for label, dpath, cmd in DERIVED:
        want, why = derived_value(cmd, sys.executable)
        if want is None:
            print(f"SYNTH_FAIL 派生项「{label}」取不到数：{why}")
            return 1
        rows = [p for p in DERIVED_DOC_ROWS if p.startswith(dpath) and p in found]
        if not rows:
            print(f"SYNTH_FAIL 派生项「{label}」一个文档行都没管到（= 写了没接线）")
            return 1
        if want <= 0:
            print(f"SYNTH_FAIL 派生项「{label}」算出 {want}（非正数说明工具输出坏了，不得据此判一致）")
            return 1
        # ① 两条腿都得管：只改一份文档的现行行必须被抓（同一事实写两份，漏一份就是白写）
        for probe in rows:
            _l, _p, pattern, flags, doc = next(x for x in PATTERNS if x[0] == probe)
            m = re.search(pattern, texts[doc], flags)
            if not m:
                print(f"SYNTH_FAIL 无法定位派生行 {probe}")
                return 1
            start, end = m.span(1)
            one = dict(texts)
            one[doc] = texts[doc][:start] + str(int(texts[doc][start:end]) + 1) + texts[doc][end:]
            got, _ = extract(one)
            hit = derived_problems(got, want, dpath)
            if not any(probe in x for x in hit):
                print(f"SYNTH_FAIL 派生行 {probe} 的 +1 变异没有被 derived_problems 点名")
                return 1
            # ② 这一支的红**不来自** compare()（JSON 里根本没有这个字段）⇒ 两条通道确实分开
            if any(probe in x for x in compare(got, found, [])):
                print(f"SYNTH_FAIL 派生行 {probe} 竟然被 compare() 抓到了（说明 JSON 里混进了派生字段）")
                return 1
        # ③ 取不到数必须走 FATAL 而不是"跳过这一项"：拿一条不存在的命令验证那一支活着
        bogus, why2 = derived_value(["{py}", "scripts/definitely_not_a_real_gate.py", "--count"],
                                    sys.executable)
        if bogus is not None or not why2:
            print("SYNTH_FAIL 派生命令失败时没有回 (None, 原因)（'算不出来'会被读成'没有漂移'）")
            return 1
    # 缺行必须报：删掉 vitest 行后 extract 必须进入 missing
    broken = dict(texts)
    broken["AGENTS"] = texts["AGENTS"].replace("| 前端单测（vitest） |", "| 已删除的旧行 |", 1)
    _, broken_missing = extract(broken)
    if not broken_missing:
        print("SYNTH_FAIL 删掉现行行后仍报全绿（零捕获 = PASS 的形态）")
        return 1
    # 第二条腿：删掉 TESTING.md 的那一行同样必须进入 missing（新增文档不能只挂一条正控）
    broken2 = dict(texts)
    broken2["TESTING"] = re.sub(r"，现 \*\*\d+ 组\*\*（b86", "，现 **?? 组**（b86", texts["TESTING"], count=1)
    _, broken2_missing = extract(broken2)
    if not broken2_missing:
        print("SYNTH_FAIL 破坏 TESTING.md 现行组数行后仍报全绿")
        return 1
    # 空白膨胀诊断（b140）三条腿：干净文档必须一个字都不说（否则下限就成了每轮噪声源），
    # 量级膨胀必须报，而阈值之下必须不报。插入锚点行不存在时自检先红在"夹具没造出来"，
    # 不得退化成"没报 ⇒ 通过"（AGENTS ⑥「否定面必须先证明 X 那行真在采集面里」）。
    pad_now = padding_diagnostic(texts)
    if pad_now:
        print(f"SYNTH_FAIL 现行文档本该没有量级空格膨胀，却报了出来：{pad_now}")
        return 1
    anchor = "| 门禁 | 基线 | 说明 |"
    for total, name in ((PADDING_RUN, "bloated"), (PADDING_RUN - 1, "near")):
        # 锚点前面那个 `| ` 的单空格会和补齐**连成一串**，所以插入量 = 目标 run - 1；
        # 更要紧的是别信算术、信实测：造完直接量最长串，与预期不符就先红在夹具上
        # （第一次写这里就是按"插入 N 格"理解的，实测 199 格那一支被报成膨胀 —— 差的就是那 1 格）
        probe = dict(texts)
        probe["AGENTS"] = texts["AGENTS"].replace(anchor, "| " + " " * (total - 1) + "| 基线 | 说明 |", 1)
        if probe["AGENTS"] == texts["AGENTS"]:
            print(f"SYNTH_FAIL 夹具没往 AGENTS.md 插入空格串（锚点行 {anchor!r} 不在文档里 ⇒ 自检输入坏了）")
            return 1
        made = max((len(m.group(0)) for m in re.finditer(r" {2,}", probe["AGENTS"])), default=0)
        if made != total:
            print(f"SYNTH_FAIL 夹具造出的最长空格串是 {made}，预期 {total} ⇒ 锚点形状变了，这两条用例判的不是设计的那样")
            return 1
        got = [x for x in padding_diagnostic(probe) if "AGENTS" in x]
        if name == "bloated" and not got:
            print(f"SYNTH_FAIL 造出的 {total} 格空格膨胀没被抓到（诊断恒绿的形状）")
            return 1
        if name == "near" and got:
            print(f"SYNTH_FAIL 阈值以下（{total} 格）竟然报了 —— 这条下限会变成每轮噪声")
            return 1
    print(f"SYNTH_OK 文档现行基线锁 {len(PATTERNS)} 项（两份文档），逐项 +1 变异均被抓到，缺行响亮失败，"
          f"空白膨胀双向 {PADDING_RUN}/{PADDING_RUN - 1} 格各归其位")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--gate", action="store_true", help="与 JSON 对账（默认行为）")
    args = parser.parse_args()
    return run_selftest() if args.selftest else run_gate()


if __name__ == "__main__":
    sys.exit(main())
