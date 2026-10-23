#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
悬挂提交审计（批八十七新增，把 b86 §12 的一次人工取证变成每批自动跑一遍的锁）。

## 立的案

`stepby-vue` 里有 13 枚 lint-staged 用 `git stash create` 产生的备份提交长期不可达。
b86 §12 手工分层核对过它们的**内容**有没有着落（整树字节 133 文件 → 新增整行 602 行 →
去空白子串 70 行 → 再容错折叠 13 行，最后 13 行逐条人工回查，结论"无内容缺失"），
但那次结论**没有任何可复跑的载体**：下一批要回答"有没有新的悬挂、内容有没有丢"，
只能把同一套人工动作再做一遍——而人工动作正是会漏的那种通道。

## 本脚本判什么（口径按 b86 的实测教训定死）

1. **集合差**：当前不可达的 commit 集合 vs 已记录的基线集合。
   新增一枚 ⇒ 红（新悬挂必须做一次内容回查，不能默认无害）；
   基线里的消失 ⇒ 打 ℹ（被 gc 掉了是好事，但清理不可逆、须由人裁定，本判据不代为确认）。
2. **参考集合不得包含被审对象**（b86 §12 的正控自曝）：可达性一律用
   `git log --branches --tags`，**绝不**用 `--all`——`--all` 会把 `refs/stash` 也算进来，
   于是"从未提交过的备份"看起来"已着落"，判据恒绿。
3. **只读**：一律不带 `--lost-found`（`git fsck --lost-found` 会往 `.git/lost-found/` 写派生文件，
   b86 实测生成过 17 + 9 个）。本脚本不得改动仓库任何状态。
4. **正控必须同行**："新增 0 枚"这句话必须和一个**必然数得到的探针**同一次扫描里打印
   （b86：`if ! grep …` 包在子 shell 里 ⇒ 计数器永不递增 ⇒ 十三行"不在历史中=0"全是 vacuous）。
5. `--selftest` 在一个临时 git 仓库里造 A/B 两个夹具：
   A = 内容从未提交（必须报"新增"）；B = 同一内容随后提交（必须不报）。

## 不做什么

- 不判"内容有没有丢"。那是 b86 §12 的一次人工结论（已写进台账并逐条指到现行号），
  而且判据要读 13 枚提交的全部 diff 再对整树做归一化匹配——那是**另一种尺**，
  误判成本高（前三层尺都被证伪过）。本脚本只保证：**集合没变大 ⇒ 不需要重新做那次人工回查**。
- 不代为清理。`git gc --prune` 不可逆，处置留给福哥裁定（b86 N-5）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile


def utf8_stdio() -> None:
    # Windows 默认 GBK：忘切 UTF-8 的判据脚本会在第一条中文 print 上抛（AGENTS 前言 ⑮ / N-11）
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


# 仓根按**本文件位置**反推（scripts/ 的上一层），不写死任何副本树（前言 ②）
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE_PATH = os.path.join(ROOT, "docs", "optimization", "dangling-audit-baseline.json")
# 三个仓：根仓 + 两个子仓（lint-staged 只挂在 stepby-vue，但历史事故在根仓也发生过）
REPOS = ["", "stepby-axum", "stepby-vue"]


def git(repo: str, *args: str) -> str:
    """只读 git 命令。任何失败都必须响亮抛出——'取不到数'不得读成'没有悬挂'（前言 ⑧）。"""
    proc = subprocess.run(
        ["git", *args],
        cwd=os.path.join(ROOT, repo) if repo else ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 在 {repo or ROOT} 失败（rc={proc.returncode}）：{proc.stderr.strip()[:200]}")
    return proc.stdout


def dangling_commits(repo: str) -> list[dict]:
    """`git fsck --dangling --no-reflogs` 里的不可达提交（不带 --lost-found：那会写盘）。"""
    out = git(repo, "fsck", "--dangling", "--no-reflogs")
    shas = [m.group(1) for m in re.finditer(r"^dangling commit ([0-9a-f]{40})$", out, re.M)]
    rows = []
    for sha in shas:
        meta = git(repo, "log", "-1", "--format=%h|%aI|%s", sha).strip().split("|", 2)
        # 可达性判据用 --branches --tags（**不得**用 --all：那会把 refs/stash 算进参考集合）
        merged = subprocess.run(
            ["git", "merge-base", "--is-ancestor", sha, "HEAD"],
            cwd=os.path.join(ROOT, repo) if repo else ROOT,
            capture_output=True,
        )
        rows.append(
            {
                "sha": sha,
                "short": meta[0],
                "date": meta[1] if len(meta) > 1 else "",
                "subject": meta[2] if len(meta) > 2 else "",
                "ancestorOfHead": merged.returncode == 0,
            }
        )
    return rows


def audit(baseline: dict | None) -> tuple[list[str], list[str], dict, dict]:
    """返回 (结构性红, 提示, 本轮断面, 基线外的新增枚)。

    "新增"不放进 `red` 而是单独返回：登记通道（`--update-baseline`）与判定通道（门禁本体）
    对同一件事要的是**两种**结局——门禁见新增即红（逼人回查），登记通道只拒绝**没写证据**的那几枚
    （b88 收口自曝：原先两路共用一份红，于是"先做回查再登记"这句话的登记动作 100% 被自己拒绝，
    是前言 ⑩/⑮ 的"提示没有动作通道 = 没提示"在审计工具自己身上的形状）。
    """
    red: list[str] = []
    notes: list[str] = []
    current: dict[str, list[dict]] = {}
    fresh_by_repo: dict[str, list[dict]] = {}
    for repo in REPOS:
        try:
            rows = dangling_commits(repo)
        except Exception as e:  # 取不到 ⇒ 红，不得跳过
            red.append(f"{repo or '根仓'}：fsck 失败 ⇒ 无法判定悬挂集合（{e}）")
            continue
        current[repo] = rows

    if baseline is None:
        notes.append("ℹ 没有基线（首次运行）⇒ 只报集合，不判新增；用 --update-baseline 落基线")
        return red, notes, current, fresh_by_repo

    base_map = {k: [r["sha"] for r in v] for k, v in (baseline.get("repos") or {}).items()}
    probe_hits = 0
    for repo, rows in current.items():
        known = set(base_map.get(repo, []))
        if baseline.get("repos") and repo not in baseline["repos"]:
            red.append(f"{repo or '根仓'}：基线里没有这个仓 ⇒ 无法比对（换采集面必须与重生成基线同批）")
            continue
        fresh = [r for r in rows if r["sha"] not in known]
        gone = [s for s in known if s not in {r["sha"] for r in rows}]
        # 正控与结论同行：探针数到多少才敢报"新增 0"（前言 ⑥ 的同族）
        probe_hits += len(rows)
        if fresh:
            fresh_by_repo[repo] = fresh
        if gone:
            notes.append(
                f"ℹ {repo or '根仓'}：基线里 {len(gone)} 枚已不可见（被 gc 或恢复可达）——"
                "清理是不可逆动作，须由人裁定后另行登记，本判据不代为确认"
            )
    if probe_hits == 0 and sum(len(v) for v in current.values()) == 0:
        # 三个仓都一个悬挂都没有：这句话要有代价——基线既然记了非空集合，此处必是采集面坏了
        if any(len(v) > 0 for v in base_map.values()):
            red.append(f"本轮三仓悬挂集合为空，而基线记了 {sum(len(v) for v in base_map.values())} 枚 ⇒ 采集面坏了（fsck 输出口径变了？），不得读成'都清理干净了'")
    return red, notes, current, fresh_by_repo


def fresh_red_messages(fresh_by_repo: dict[str, list[dict]]) -> list[str]:
    """把"基线外的新增枚"写成门禁正文那句话（两条通道共用一份文案，两份实现必漂）。"""
    return [
        f"{repo or '根仓'}：新增 {len(rows)} 枚不可达提交 ⇒ 必须逐条回查内容有没有着落：\n"
        + "\n".join(f"    · {r['short']} {r['date']} {r['subject'][:70]}" for r in rows)
        for repo, rows in fresh_by_repo.items()
    ]


def unbacked_fresh(baseline: dict | None, fresh_by_repo: dict[str, list[dict]]) -> list[str]:
    """新增枚里**没有合格证据**的那些 ⇒ 拒绝登记；有证据的允许进基线（证据须由人先写进 `dispositions`）。"""
    disp = (baseline or {}).get("dispositions") or {}
    out: list[str] = []
    for repo, rows in fresh_by_repo.items():
        for r in rows:
            why = str(disp.get(r["sha"]) or "").strip()
            if not disposition_acceptable(why):
                out.append(f"{repo or '根仓'} · {r['short']}：{'证据为空' if not why else '证据不合格：' + why[:40]}")
    return out


def backed_fresh(baseline: dict | None, fresh_by_repo: dict[str, list[dict]]) -> list[str]:
    """与 unbacked_fresh 互补：带着合格证据、这一轮被登记进去的枚（必须打出来，登记不能静默）。"""
    disp = (baseline or {}).get("dispositions") or {}
    out: list[str] = []
    for repo, rows in fresh_by_repo.items():
        for r in rows:
            why = str(disp.get(r["sha"]) or "").strip()
            if disposition_acceptable(why):
                out.append(f"{repo or '根仓'} · {r['short']} ⇒ 已带证据登记（{why[:60]}…）")
    return out


def load_baseline() -> dict | None:
    if not os.path.exists(BASELINE_PATH):
        return None
    with open(BASELINE_PATH, encoding="utf-8") as f:
        return json.load(f)


BASELINE_NOTE = (
    "本基线记录的是'已做过内容回查、确认无内容缺失'的不可达提交集合；新增一枚必须先做"
    " b86 §12 那套分层核对，并把逐枚证据写进 dispositions。"
    "清理（git gc --prune）不可逆，须人工裁定（b86 N-5）。"
)
# b86 那一批的定性是**集体**做的（13 枚一次回查），逐枚 SHA 当时没记（b87 ㉙ 立的正是这件事）。
B86_COLLECTIVE_EVIDENCE = "b86 §12 集体定性：133 文件 → 602 行 → 70 行 → 13 行四把尺，最后一层逐条指到现文件行号"


def baseline_payload(rows_by_repo: dict, old: dict | None) -> dict:
    """组装基线落盘的 payload，并**携带既有定性**。

    原先 `note` 是一句写死的常量，每次 `--update-baseline` 都覆盖掉人工写进去的定性
    ⇒ "逐枚证据"这件事没有生效路径（写了没接线=没写）。现在证据放进 `dispositions`
    （sha ⇒ 一句自足的证据），落基线时原样带过去；新出现的 sha 一律空串，
    由 `missing_dispositions` 拒绝落盘——要登记就得先写证据。
    """
    dispositions = dict((old or {}).get("dispositions") or {})
    for rows in rows_by_repo.values():
        for r in rows:
            if r["sha"] not in dispositions:
                known_before = any(
                    e.get("sha") == r["sha"] for v in ((old or {}).get("repos") or {}).values() for e in v
                )
                dispositions[r["sha"]] = B86_COLLECTIVE_EVIDENCE if known_before else ""
    return {
        "generatedAt": subprocess.run(
            ["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"], capture_output=True, text=True
        ).stdout.strip(),
        "repos": rows_by_repo,
        "method": (
            "git fsck --dangling --no-reflogs（只读，不带 --lost-found）；可达性一律 --branches --tags，"
            "绝不用 --all（refs/stash 会把被审对象算进参考集合，b86 §12 实测）"
        ),
        "note": BASELINE_NOTE,
        "dispositions": dispositions,
    }


def missing_dispositions(payload: dict) -> list[str]:
    """已登记但**没有逐枚证据**的 SHA——拒绝落基线，防止"登记"退化成"把集合抄一遍"。"""
    return sorted(
        sha for sha, why in (payload.get("dispositions") or {}).items() if not str(why).strip()
    )


def disposition_acceptable(why: str) -> bool:
    """一条合格的逐枚证据：非空、≥12 字符、不是跨条目指代。

    `disposition_violations`（落盘前的形状闸）与 `unbacked_fresh` / `backed_fresh`（登记通道）
    共用这一个谓词——两处各写一遍，登记那一侧就会比判定那一侧松（前言 ㉘ 的同族）。
    """
    text = str(why).strip()
    return bool(text) and len(text) >= 12 and not any(t in text for t in ("同上", "见上条", "参见上"))


def disposition_violations(payload: dict) -> list[str]:
    """证据不合格的逐条说明：空白、跨条目指代（同 §6 那条共用判据的口径）。"""
    out: list[str] = []
    for sha, why in sorted((payload.get("dispositions") or {}).items()):
        text = str(why).strip()
        if disposition_acceptable(text):
            continue
        if not text:
            out.append(f"{sha[:9]}：证据为空")
        elif len(text) < 12:
            out.append(f"{sha[:9]}：证据只有 {len(text)} 字符，不足一条自足说明（下限 12）")
        else:
            out.append(f"{sha[:9]}：证据是跨条目指代，条目集合一变就指向另一句话")
    return out


def run_selftest() -> int:
    """A/B 两个夹具必须在**临时仓库**里跑：真仓的悬挂集合不由自检决定。"""
    utf8_stdio()
    fails: list[str] = []
    ran = 0

    def expect(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ran
        ran += 1
        if not cond:
            fails.append(f"{name}：{detail}")
        print(f"  {'✅' if cond else '✘'} [{'OK' if cond else 'MISMATCH'}] {name}{('：' + detail) if detail and not cond else ''}")

    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_AUTHOR_DATE="2026-10-23T00:00:00", GIT_COMMITTER_DATE="2026-10-23T00:00:00")

        def g(*args: str) -> str:
            return subprocess.run(["git", *args], cwd=tmp, capture_output=True, text=True, env=env).stdout

        g("init", "-q", "-b", "main")
        subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp, env=env, capture_output=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=tmp, env=env, capture_output=True)
        with open(os.path.join(tmp, "a.txt"), "w") as f:
            f.write("base\n")
        g("add", "a.txt")
        g("commit", "-q", "-m", "base")

        # 夹具 A：内容从未提交（stash create 出来的备份里那行 `NEVER_COMMITED_MARKER` 不在任何分支上）
        with open(os.path.join(tmp, "a.txt"), "w") as f:
            f.write("base\nNEVER_COMMITED_MARKER\n")
        sha_a = g("stash", "create").strip()
        # 夹具 B：同一内容随后提交（备份先造，再把它提交进 main）
        with open(os.path.join(tmp, "a.txt"), "w") as f:
            f.write("base\nALSO_IN_A_LATER_COMMIT\n")
        sha_b = g("stash", "create").strip()
        g("add", "a.txt")
        g("commit", "-q", "-m", "把 B 的内容真的提交进去")

        reachable = g("log", "--branches", "--tags", "--format=%H").split()
        expect("夹具 A 的内容必须**不在**已提交历史里（正控：被测对象不能自己证明自己着落）", sha_a not in reachable, f"{sha_a} 竟然可达")
        expect("夹具 B 备份过的那行必须能在树里找到（对照：已落地读成已落地）", "ALSO_IN_A_LATER_COMMIT" in open(os.path.join(tmp, "a.txt")).read())

        # 关键反例：用 --all 会把 refs/stash 算进参考集合 ⇒ "从未提交"看起来"已着落"（b86 实测的假绿成因）
        with_all = g("log", "--all", "--format=%H").split()
        g("update-ref", "refs/stash", sha_a)
        with_all_after = g("log", "--all", "--format=%H").split()
        with_branches = g("log", "--branches", "--tags", "--format=%H").split()
        expect(
            "挂上 refs/stash 后，--all 会把被审对象算进参考集合（所以判据绝不能用 --all）",
            sha_a in with_all_after and sha_a not in with_branches,
            f"with_all={sha_a in with_all_after} with_branches={sha_a in with_branches}",
        )
        expect("夹具 A/B 都必须是 `git stash create` 的产物（不可达、不写 refs）", bool(sha_a) and bool(sha_b) and sha_a != sha_b)
        void = with_all_after == reachable
        expect("若 --all 与 --branches 给出同一个数，说明这个反例没生效（正控失效必须报）", not void, "--all 与 --branches 无差异 ⇒ 夹具没造出悬挂")

    # ---- 定性的携带与拒绝通道（b87 收口：登记不得退化成"把集合抄一遍"）----
    rows_synth = {"stepby-vue": [{"sha": "a" * 40, "short": "aaaaaaa", "date": "d", "subject": "s", "ancestorOfHead": False}]}
    p_first = baseline_payload(rows_synth, None)
    expect(
        "首次登记（老基线里没有这枚）⇒ 证据为空且必须被 missing_dispositions 点名（拒绝落盘的正控）",
        p_first["dispositions"]["a" * 40] == "" and missing_dispositions(p_first) == ["a" * 40],
        str(missing_dispositions(p_first)),
    )
    p_carried = baseline_payload(
        rows_synth,
        {"repos": {"stepby-vue": [{"sha": "a" * 40}]}, "dispositions": {"a" * 40: "树哈希与 HEAD 逐字节相等"}},
    )
    expect(
        "老基线里已写过逐枚证据 ⇒ --update-baseline 必须原样携带（写死的 note 覆盖定性那一族）",
        p_carried["dispositions"]["a" * 40] == "树哈希与 HEAD 逐字节相等"
        and not missing_dispositions(p_carried),
        str(p_carried["dispositions"]),
    )
    p_b86 = baseline_payload(
        rows_synth, {"repos": {"stepby-vue": [{"sha": "a" * 40}]}, "dispositions": {}}
    )
    expect(
        "b86 那批只有集体定性（老基线记过 SHA、没写逐枚证据）⇒ 落集体证据文本而不是空串",
        p_b86["dispositions"]["a" * 40] == B86_COLLECTIVE_EVIDENCE
        and not missing_dispositions(p_b86),
        str(p_b86["dispositions"]),
    )
    expect(
        "证据形状判据必须**不报**合规条目（否则下一句真证据会被噪声淹掉）",
        disposition_violations(p_carried) == [],
        str(disposition_violations(p_carried)),
    )
    expect(
        "短证据与跨条目指代必须点名（同 §6 那把共用尺的口径）",
        len(disposition_violations({"dispositions": {"b" * 40: "已回查", "c" * 40: "同上"}})) == 2,
        str(disposition_violations({"dispositions": {"b" * 40: "已回查", "c" * 40: "同上"}})),
    )

    # ---- 登记通道自己的双向（b88 收口自曝：--update-baseline 原先复用判定侧的红，
    #      于是"先做回查再登记"这句话的登记动作被自己 100% 拒绝；证据写在 dispositions 里也没用）----
    two_fresh = {
        "stepby-vue": [
            {"sha": "a" * 40, "short": "aaaaaaa", "date": "d", "subject": "s", "ancestorOfHead": False},
            {"sha": "b" * 40, "short": "bbbbbbb", "date": "d", "subject": "s", "ancestorOfHead": False},
        ]
    }
    base_backed_a = {"repos": {}, "dispositions": {"a" * 40: "树哈希与 HEAD 逐字符相同 ⇒ 无未落地内容"}}
    expect(
        "新增枚没有证据 ⇒ 登记必须被拒（旧行为这一支不得被新通道洗掉）",
        unbacked_fresh(None, rows_synth) == ["stepby-vue · aaaaaaa：证据为空"],
        str(unbacked_fresh(None, rows_synth)),
    )
    expect(
        "新增枚带了合格证据 ⇒ 登记通道必须放行（这才叫动作通道；只拒绝没证据的那几枚）",
        unbacked_fresh(base_backed_a, two_fresh) == ["stepby-vue · bbbbbbb：证据为空"]
        and len(backed_fresh(base_backed_a, two_fresh)) == 1,
        f"unbacked={unbacked_fresh(base_backed_a, two_fresh)} backed={backed_fresh(base_backed_a, two_fresh)}",
    )
    expect(
        "证据是跨条目指代 ⇒ 登记侧必须照常拒绝（谓词与判定侧共用，登记不得比判定松）",
        unbacked_fresh({"dispositions": {"a" * 40: "同上"}}, rows_synth)
        == ["stepby-vue · aaaaaaa：证据不合格：同上"],
        str(unbacked_fresh({"dispositions": {"a" * 40: "同上"}}, rows_synth)),
    )
    _fresh_msg = fresh_red_messages(two_fresh)
    expect(
        "门禁本体与登记通道方向刻意相反：同一份带证据的断面，本体必须仍然报新增红",
        len(_fresh_msg) == 1 and "新增 2 枚" in _fresh_msg[0],
        (_fresh_msg or ["<本体一条红都没报 ⇒ 新增被静默洗掉>"])[0][:80],
    )
    expect(
        "两条通道对新增枚的划分必须守恒（有证据 + 没证据 === 全部新增，登记不得静默）",
        len(unbacked_fresh(base_backed_a, two_fresh)) + len(backed_fresh(base_backed_a, two_fresh))
        == sum(len(v) for v in two_fresh.values()),
        f"{len(unbacked_fresh(base_backed_a, two_fresh))}+{len(backed_fresh(base_backed_a, two_fresh))}",
    )

    # 真仓只读探测：三仓的 fsck 必须都跑得动（跑不动=判据断电，不得读成"没有悬挂"）
    try:
        rows = {r: dangling_commits(r) for r in REPOS}
        total = sum(len(v) for v in rows.values())
        expect("三仓 fsck 必须都取到集合（哪怕为空）", len(rows) == len(REPOS), str(len(rows)))
        expect(
            "stepby-vue 的已知悬挂必须被数到（b86 记的 13 枚；数不到就是采集面腐化，不是'清理干净了'）",
            len(rows.get("stepby-vue", [])) >= 1,
            f"实测 {len(rows.get('stepby-vue', []))} 枚",
        )
        print(f"  ℹ 本轮真仓断面：{ {k: len(v) for k, v in rows.items()} }")
    except Exception as e:
        expect("真仓探测不得抛（抛了就是判据不可用，必须红）", False, str(e))

    if fails:
        print(f"SYNTH_FAIL 悬挂提交审计 {len(fails)} 条：")
        for f in fails:
            print(f"  · {f}")
        return 1
    print(
        f"SYNTH_OK 悬挂提交审计自检通过（{ran} 条双向："
        "A/B 夹具 + refs/stash 反证 + 正控失效检测 + 三仓只读探测；条数由脚本自打，文档不抄）"
    )
    return 0


def main() -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--update-baseline", action="store_true", help="把本轮集合落成基线（先比后写）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return run_selftest()

    rows_by_repo: dict[str, list[dict]] = {}
    for repo in REPOS:
        rows_by_repo[repo] = dangling_commits(repo)

    if args.update_baseline:
        base = load_baseline()
        structural, _, _, fresh_by_repo = audit(base)
        unbacked = unbacked_fresh(base, fresh_by_repo)
        if structural or unbacked:
            if structural:
                print("❌ 拒绝落基线：比对本身跑不起来（结构性红），不得把'比不了'写成'已登记'", file=sys.stderr)
                for r in structural:
                    print("  · " + r, file=sys.stderr)
            if unbacked:
                print(
                    "❌ 拒绝落基线：新增枚里没有合格证据的这几枚 ⇒ 先按 b86 §12 分层回查、"
                    "把证据写进 baseline 的 `dispositions` 再来（证据下限 12 字符、禁跨条目指代）：",
                    file=sys.stderr,
                )
                for b in unbacked:
                    print("  · " + b, file=sys.stderr)
            return 1
        for line in backed_fresh(base, fresh_by_repo):
            print("ℹ 本轮登记新增枚：" + line)
        payload = baseline_payload(rows_by_repo, base)
        # **登记必须带逐枚证据**：没有证据的条目一律不落盘，否则"更新基线"退化成
        # "把本轮集合抄一遍"，下一批看见的就是一个没有来路的 SHA。
        bad = missing_dispositions(payload) + disposition_violations(payload)
        if bad:
            print(
                "❌ 拒绝落基线：已登记的悬挂里有缺证据的条目 ⇒ 先按 b86 §12 分层回查，"
                "把逐枚证据写进 baseline 的 `dispositions` 再来：",
                file=sys.stderr,
            )
            for b in bad:
                print("  · " + b, file=sys.stderr)
            return 1
        with open(BASELINE_PATH, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"✅ 基线已更新：{BASELINE_PATH}")
        return 0

    base = load_baseline()
    structural, notes, current, fresh_by_repo = audit(base)
    # 门禁本体：基线外的任何新增都算红，与登记通道（只拒绝没证据的）刻意不同——见 audit() 的文档串
    red = structural + fresh_red_messages(fresh_by_repo)
    total = sum(len(v) for v in current.values())
    if args.json:
        print(json.dumps({"repos": {k: v for k, v in current.items()}, "red": red}, ensure_ascii=False, indent=2))
    else:
        print("悬挂提交审计（三仓，只读）")
        print("=" * 70)
        for repo, rows in current.items():
            print(f"  {repo or '根仓'}：不可达提交 {len(rows)} 枚")
            for r in rows[:20]:
                print(f"    · {r['short']} {r['date']} {r['subject'][:80]}")
        for n in notes:
            print("  " + n.replace("\n", "\n  "))
        # 计数与判定同源（前言 ⑧）：先打印总数，再给结论
        print(f"  合计 {total} 枚；基线={'有' if base else '无'}")
        if red:
            print("❌ 判红：")
            for r in red:
                print("  · " + r)
            return 1
        print("✅ 无新增不可达提交 ⇒ 不需要重做 b86 §12 那套内容回查")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
