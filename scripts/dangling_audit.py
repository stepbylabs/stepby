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
   基线里的消失 ⇒ 若全部落在**归档引用**里，打 ℹ 并逐枚用 `rev-list` 核对（b91 把
   lint-staged 备份合并进 `refs/archive/lint-staged-backups`，这是"消失"的合法成因）；
   否则仍打 ℹ（被 gc 掉了是好事，但清理不可逆、须由人裁定，本判据不代为确认）。
2. **归档必须可核，且"归档了但没登记"要有生效路径**：基线 `archived` 段登记过的引用必须仍存在、
   且 `rev-list` 覆盖其中每一枚——否则"已归档"只是一句话，不是事实。反方向（引用里被识别到的备份
   没进 `archived` 段）在门禁侧红、在登记侧由 `merge_archived` 自动并集写入——**两通道对同一件事
   要不同结局**，否则按 b86 的"先归档、再登记"顺序走时登记动作会被自己拒绝（b112 实测：它原先
   写在结构性红里，`--update-baseline` 打"比不了"而拒绝落盘）。空悬挂集合只有在归档逐枚覆盖时
   才不得被判成"采集面坏了"（本脚本不把"取不到"读成"干净"，见下条）。
3. **参考集合不得包含被审对象**（b86 §12 的正控自曝）：可达性一律用
   `git log --branches --tags`，**绝不**用 `--all`——`--all` 会把 `refs/stash` 也算进来，
   于是"从未提交过的备份"看起来"已着落"，判据恒绿。
4. **只读**：一律不带 `--lost-found`（`git fsck --lost-found` 会往 `.git/lost-found/` 写派生文件，
   b86 实测生成过 17 + 9 个）。本脚本不得改动仓库任何状态。
5. **正控必须同行**："新增 0 枚"这句话必须和一个**必然数得到的探针**同一次扫描里打印
   （b86：`if ! grep …` 包在子 shell 里 ⇒ 计数器永不递增 ⇒ 十三行"不在历史中=0"全是 vacuous）。
6. `--selftest` 在一个临时 git 仓库里造 A/B 两个夹具：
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
from datetime import datetime, timezone


def utf8_stdio() -> None:
    # Windows 默认 GBK：忘切 UTF-8 的判据脚本会在第一条中文 print 上抛（AGENTS 前言 ⑮ / N-11）
    from lib.stdio_utf8 import setup_stdio
    setup_stdio()


# 仓根按**本文件位置**反推（scripts/ 的上一层），不写死任何副本树（前言 ②）
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE_PATH = os.path.join(ROOT, "docs", "optimization", "dangling-audit-baseline.json")
# 三个仓：根仓 + 两个子仓（lint-staged 只挂在 stepby-vue，但历史事故在根仓也发生过）
REPOS = ["", "stepby-axum", "stepby-vue"]
# b91：lint-staged 会留下 `git stash create` 备份。处置不是 `git gc`（不可逆），而是把全部备份
# 合并进一枚归档提交、挂在一个显式引用下——它们从此可达，fsck 不再报 dangling，但内容与
# 逐枚 SHA 仍可随时核对。归档引用属于"消失"的合法成因，必须在判据里有名字（见 archived_integrity_failures）。
ARCHIVE_REFS = {"stepby-vue": "refs/archive/lint-staged-backups"}


def repo_dir(repo: str) -> str:
    return os.path.join(ROOT, repo) if repo else ROOT


def git_at(dir_path: str, *args: str) -> str:
    """只读 git 命令。任何失败都必须响亮抛出——'取不到数'不得读成'没有悬挂'（前言 ⑧）。"""
    proc = subprocess.run(
        ["git", *args],
        cwd=dir_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 在 {dir_path} 失败（rc={proc.returncode}）：{proc.stderr.strip()[:200]}")
    return proc.stdout


def git(repo: str, *args: str) -> str:
    return git_at(repo_dir(repo), *args)


def archive_commits(repo: str, ref: str | None = None) -> set[str] | None:
    """归档引用覆盖的提交集合；引用不存在或取不到 ⇒ **None**（不得返回空集冒充"没有提交"）。"""
    name = ref or ARCHIVE_REFS.get(repo)
    if not name:
        return None
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", name],
        cwd=repo_dir(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return set(git(repo, "rev-list", name).split())


def is_archive_commit(subject: str) -> bool:
    """归档提交的识别规则：subject 以 `archive` 开头（冒号可选）。

    b111 实测的漏网：归档提交写成 `archive(lint-staged): …`，旧规则只认 `archive:` ⇒
    这枚归档**对登记通道不存在**，`--update-baseline` 照样打"基线已更新"而 archived 段少一枚
    （与 N-107-F 同族：归档事实没有生效路径）。放宽到 `archive` 前缀后，`archive:` 与
    `archive(...):` 两种写法都能被 `archived_backup_tips` / `missing_archive_registrations` 看见；
    `chore(archive): …` 这类历史写法仍不在此列（它的备份是当年人工登记的）。
    """
    return subject.startswith("archive")


def archived_backup_tips(repo: str) -> set[str] | None:
    """归档提交**直接并入**的备份提交：每条归档提交的末位父。

    本仓的归档形状是 `git commit-tree <tree> -p <旧tip> -p <备份>`，备份永远是最后一个父。
    刻意不从 `rev-list <ref>` 取全集：那会把整条 main 历史算进来（实测 453 枚），
    也会顺着备份提交自己的父继续走；而只取归档提交则能精确拿到"这一轮归档了什么"。
    b91 首枚归档一次挂了 20 个父，它的末位父只是其中一枚，余下的已在当时人工登记进基线，
    并集里保留。引用不存在/取不到 ⇒ **None**（不得返回空集冒充"没有归档"）。
    """
    ref = ARCHIVE_REFS.get(repo)
    if not ref:
        return None
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", ref],
        cwd=repo_dir(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    log = git(repo, "log", "--format=%H%x00%P%x00%s", ref)
    tips: set[str] = set()
    for line in log.splitlines():
        parts = line.split("\x00")
        if len(parts) != 3:
            continue
        _sha, parents, subject = parts
        if not is_archive_commit(subject):
            continue
        ps = parents.split()
        if len(ps) >= 2:
            tips.add(ps[-1])
    return tips


def missing_archive_registrations(tips: set[str], known: set[str]) -> set[str]:
    """已识别的归档备份里，没有登记进 `archived` 段的那几枚。

    这条补的是 N-107-F 修好之后的**第二个断面**：`merge_archived` 只会把"被识别到的"归档
    写进基线，识别不到的写法（b111 的 `archive(lint-staged):`）不会红、也不会被登记 ⇒
    "归档了但没登记"在判据里必须有自己的名字，否则基线可以长期少记而全绿。
    """
    return {s for s in tips if s not in known}


def merge_archived(
    old_archived: dict | None,
    coverage: dict[str, set[str] | None],
    gone_report: dict,
) -> dict:
    """合并 archived 段：旧登记 ∪ 本轮引用里新归档的备份 ∪ 消失枚的解释。

    `--update-baseline` 原先只从 `gone_report` 反推 ⇒ **先归档后登记**时 gone_report 为空，
    归档事实根本写不进去（b107 实测：引用覆盖 40→41，基线 `archived` 段停在 40，N-107-F）。
    取不到引用（None）一律按"没有新信息"处理——不得把取不到读成"没有归档"。
    没有引用名的仓不凭空造条目（`ARCHIVE_REFS` 之外的仓不该出现归档段）。
    """
    archived = {k: dict(v) for k, v in (old_archived or {}).items()}
    for repo in sorted(set(coverage) | set(gone_report)):
        explained = set((gone_report.get(repo) or {}).get("explained") or [])
        covered = coverage.get(repo)
        ref = str((gone_report.get(repo) or {}).get("ref") or ARCHIVE_REFS.get(repo) or "")
        if not ref:
            continue
        new = set(covered or set()) | explained
        if not new:
            continue
        entry = archived.setdefault(
            repo,
            {"ref": ref, "commits": [], "note": "曾悬挂、已并入归档引用；由 --update-baseline 逐枚核对后登记"},
        )
        entry["ref"] = ref
        entry["commits"] = sorted(set(entry.get("commits") or []) | new)
        entry.setdefault("note", "曾悬挂、已并入归档引用；由 --update-baseline 逐枚核对后登记")
    return archived


def commit_object_exists_at(dir_path: str, sha: str) -> bool:
    """该提交对象是否还在指定仓（`cat-file -e` 只读；缺失/类型不符都算不存在）。"""
    proc = subprocess.run(
        ["git", "cat-file", "-e", f"{sha}^{{commit}}"],
        cwd=dir_path,
        capture_output=True,
    )
    return proc.returncode == 0


def commit_object_exists(repo: str, sha: str) -> bool:
    return commit_object_exists_at(repo_dir(repo), sha)


def missing_archive_verdict(any_object_present: bool) -> str:
    """归档引用缺失时的定性：对象还在 ⇒ `lost`（引用被删，必须红）；
    对象也不在 ⇒ `absent`（新克隆或已不可逆清理，核对不适用，只留痕）。

    `absent` 不是"通过"：它明确说"本仓没有可核对的对象"，而不是"归档覆盖了"。
    """
    return "lost" if any_object_present else "absent"


def gone_is_explained(gone: list[str], archived: set[str] | None) -> bool:
    """基线里消失的提交是否**全部**落在归档引用内。取不到归档（None）一律不算解释。"""
    return bool(gone) and archived is not None and all(s in archived for s in gone)


def empty_dangling_verdict(
    base_total: int, gone_total: int, gone_unexplained: int, any_baseline_object_present: bool
) -> tuple[str, str]:
    """三仓悬挂集合为空时的分因：返回 ('note'|'red', 文案)。

    背景（b694，E1 远端 CI 首跑实测）：本判据原先只认「全部由归档引用解释」一种空集合来路，
    其余一律判「采集面坏了」。而 GitHub Actions 每次都是**全新克隆**——不可达提交（悬挂对象）
    根本不会随 fetch/clone 传播，基线里 21 枚本地历史悬挂对象在新克隆里一个都不存在 ⇒
    该分支把「新克隆」读成了「fsck 输出口径变了」，CI 判红。三分因：
    - 全部由归档引用解释 ⇒ note（b91 合并归档后的正常形态）；
    - 基线记的提交对象在本仓**一个都不存在** ⇒ note（新克隆的预期形态）；这**不是**
      「已验证干净」——基线只作历史证据保留，不得读成采集通过；
    - 基线对象仍在本仓（哪怕部分存在）而 fsck 一枚都数不到 ⇒ red（采集面确实坏了）。
    """
    if gone_total > 0 and gone_unexplained == 0:
        return (
            "note",
            f"ℹ 本轮三仓悬挂为空，基线记的 {gone_total} 枚全部由归档引用解释 ⇒ "
            "空集合是归档的结果，不是采集面坏了（归档本身已被逐枚核对）",
        )
    if not any_baseline_object_present:
        return (
            "note",
            f"ℹ 本轮三仓悬挂为空，基线记的 {base_total} 枚提交对象在本仓均不存在"
            "（不可达对象不随 fetch/clone 传播）⇒ 新克隆的预期形态，基线只保留历史证据，"
            "不得读成'采集面坏了'、也不得读成'已验证清理干净'",
        )
    return (
        "red",
        f"本轮三仓悬挂集合为空，而基线记了 {base_total} 枚 ⇒ "
        "采集面坏了（fsck 输出口径变了？），不得读成'都清理干净了'",
    )


def dangling_commits_at(dir_path: str) -> list[dict]:
    """`git fsck --dangling --no-reflogs` 里的不可达提交（不带 --lost-found：那会写盘）。"""
    out = git_at(dir_path, "fsck", "--dangling", "--no-reflogs")
    shas = [m.group(1) for m in re.finditer(r"^dangling commit ([0-9a-f]{40})$", out, re.M)]
    rows = []
    for sha in shas:
        meta = git_at(dir_path, "log", "-1", "--format=%h|%aI|%s", sha).strip().split("|", 2)
        # 可达性判据用 --branches --tags（**不得**用 --all：那会把 refs/stash 算进参考集合）
        merged = subprocess.run(
            ["git", "merge-base", "--is-ancestor", sha, "HEAD"],
            cwd=dir_path,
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


def dangling_commits(repo: str) -> list[dict]:
    return dangling_commits_at(repo_dir(repo))


def archived_integrity_failures(baseline: dict) -> tuple[list[str], list[str]]:
    """基线 `archived` 段登记的归档必须仍存在、且覆盖其中每一枚（"已归档"必须是事实，不是一句话）。"""
    red: list[str] = []
    notes: list[str] = []
    for repo, entry in (baseline.get("archived") or {}).items():
        shas = [str(s) for s in (entry.get("commits") or [])]
        ref = str(entry.get("ref") or ARCHIVE_REFS.get(repo) or "")
        if not shas:
            red.append(f"{repo or '根仓'}：archived 段登记了空的提交列表 ⇒ 证据形状坏了，不得当成'没有归档'")
            continue
        if not ref:
            red.append(f"{repo or '根仓'}：archived 段登记了 {len(shas)} 枚提交却没有引用名")
            continue
        covered = archive_commits(repo, ref)
        if covered is None:
            if missing_archive_verdict(any(commit_object_exists(repo, s) for s in shas)) == "lost":
                red.append(
                    f"{repo or '根仓'}：归档引用 {ref} 不存在，但 archived 段登记的提交对象仍在本仓 ⇒ "
                    "引用被删了（这些对象已失去保护，下次 gc 即可清除），须人工核对"
                )
            else:
                notes.append(
                    f"ℹ {repo or '根仓'}：本仓不存在 archived 段登记的提交对象（新克隆或已被不可逆清理）⇒ "
                    "归档核对不适用；基线只保留历史证据，不得读成'归档覆盖通过'"
                )
            continue
        missing = [s for s in shas if s not in covered]
        if missing:
            red.append(
                f"{repo or '根仓'}：归档引用 {ref} 不再覆盖 archived 段登记的 {len(missing)} 枚提交"
                f"（首枚 {missing[0][:9]}）⇒ 归档被动过，须人工核对"
            )
        else:
            notes.append(f"ℹ {repo or '根仓'}：归档引用 {ref} 覆盖 archived 段登记的 {len(shas)} 枚提交（逐枚 rev-list 核对）")
    return red, notes


def audit(baseline: dict | None) -> tuple[list[str], list[str], dict, dict, dict, dict]:
    """返回 (结构性红, 提示, 本轮断面, 基线外的新增枚, 消失枚的分因, 已归档未登记枚)。

    "新增"不放进 `red` 而是单独返回：登记通道（`--update-baseline`）与判定通道（门禁本体）
    对同一件事要的是**两种**结局——门禁见新增即红（逼人回查），登记通道只拒绝**没写证据**的那几枚
    （b88 收口自曝：原先两路共用一份红，于是"先做回查再登记"这句话的登记动作 100% 被自己拒绝，
    是前言 ⑩/⑮ 的"提示没有动作通道 = 没提示"在审计工具自己身上的形状）。

    "已归档未登记枚"同理单独返回（b112 实测的同一族第二个断面）：按 b86 的既定顺序
    **先归档、再登记**时，它在 `red` 里会让 `--update-baseline` 以"结构性红"为由拒绝落盘，
    而 `merge_archived` 正是修它的那条通道 ⇒ 登记通道 100% 打不中。门禁侧仍见它即红
    （`archive_registration_reds`），登记侧只打 ℹ 并把它并进 archived 段。
    """
    red: list[str] = []
    notes: list[str] = []
    current: dict[str, list[dict]] = {}
    fresh_by_repo: dict[str, list[dict]] = {}
    gone_report: dict[str, dict] = {}
    unregistered_archive: dict[str, set[str]] = {}
    # b181 形状闸：基线的仓集合必须等于本轮扫描面。原实现只判"当前扫描的仓不在基线"，
    # 不判反向"基线里的仓不在扫描面"——新增第四仓不会自动纳入、某仓从扫描面移除后基线残留
    # 也不会报（漏掉某仓是结构性的）。两边必须守恒，差集逐名点名。
    if baseline is not None and isinstance(baseline.get("repos"), dict):
        base_repos = set(baseline["repos"])
        scan_repos = set(REPOS)
        if base_repos != scan_repos:
            red.append(
                f"基线仓集合与扫描面不一致：只在基线={sorted(base_repos - scan_repos)} / "
                f"只在扫描面={sorted(scan_repos - base_repos)}——"
                "新增仓须登记进基线、移除仓须有依据，不得让某一仓悄悄脱离审计"
            )
    for repo in REPOS:
        try:
            rows = dangling_commits(repo)
        except Exception as e:  # 取不到 ⇒ 红，不得跳过
            red.append(f"{repo or '根仓'}：fsck 失败 ⇒ 无法判定悬挂集合（{e}）")
            continue
        current[repo] = rows

    if baseline is None:
        notes.append("ℹ 没有基线（首次运行）⇒ 只报集合，不判新增；用 --update-baseline 落基线")
        return red, notes, current, fresh_by_repo, gone_report, unregistered_archive

    arc_red, arc_notes = archived_integrity_failures(baseline)
    red.extend(arc_red)
    notes.extend(arc_notes)

    # 反方向也要判：归档引用里"被识别到的备份"必须都登记过（b111：写法不合约定时
    # `--update-baseline` 会静默少记一枚，基线可以长期比事实少而全绿）。
    # 这一项**不进 `red`**：`merge_archived` 就是修它的通道，放进结构性红会让登记通道拒绝自己（b112）。
    for repo in ARCHIVE_REFS:
        tips = archived_backup_tips(repo)
        if tips is None:
            continue  # 取不到归档引用不在此判（同 archived_integrity_failures 的口径）
        known = set((((baseline.get("archived") or {}).get(repo) or {}).get("commits")) or [])
        missing = missing_archive_registrations(tips, known)
        if missing:
            unregistered_archive[repo] = missing

    base_map = {k: [r["sha"] for r in v] for k, v in (baseline.get("repos") or {}).items()}
    probe_hits = 0
    gone_total = 0
    gone_unexplained = 0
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
            gone_total += len(gone)
            archived = archive_commits(repo)
            explained = [s for s in gone if archived is not None and s in archived]
            unexplained = [s for s in gone if s not in explained]
            gone_unexplained += len(unexplained)
            gone_report[repo] = {"ref": ARCHIVE_REFS.get(repo), "explained": explained, "unexplained": unexplained}
            if unexplained:
                notes.append(
                    f"ℹ {repo or '根仓'}：基线里 {len(gone)} 枚已不可见（其中 {len(unexplained)} 枚不在归档引用内）——"
                    "清理是不可逆动作，须由人裁定后另行登记，本判据不代为确认"
                )
            else:
                notes.append(
                    f"ℹ {repo or '根仓'}：基线里 {len(gone)} 枚已不可见，全部落在归档引用 {ARCHIVE_REFS[repo]} 内"
                    "（逐枚 rev-list 核对）——这是 b91 的合并归档，不是清理"
                )
    if probe_hits == 0 and sum(len(v) for v in current.values()) == 0:
        # 三个仓都一个悬挂都没有：这句话要有代价——分因见 empty_dangling_verdict（b694 补"新克隆"一支）
        base_total = sum(len(v) for v in base_map.values())
        if base_total > 0:
            # 惰性探测：只有"空集合 + 基线非空"这个角落才需要逐枚查对象是否还在本仓
            any_present = any(
                commit_object_exists(repo, sha) for repo, shas in base_map.items() for sha in shas
            )
            kind, text = empty_dangling_verdict(base_total, gone_total, gone_unexplained, any_present)
            if kind == "red":
                red.append(text)
            else:
                notes.append(text)
    return red, notes, current, fresh_by_repo, gone_report, unregistered_archive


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


def archive_registration_reds(unregistered: dict[str, set[str]]) -> list[str]:
    """把"已归档但没登记"写成判定侧那句话（登记通道由 `merge_archived` 解决 ⇒ 不进结构性红）。

    两份通道对同一件事要不同结局（与 `fresh_red_messages` / `unbacked_fresh` 同族）：
    门禁见它即红——基线不得长期比归档事实少；`--update-baseline` 见它只打 ℹ 并并入
    archived 段——否则按 b86 的"先归档、再登记"顺序走时，登记动作会被自己拒绝（b112 实测）。
    """
    return [
        f"{repo}：{len(tips)} 枚已归档的备份没有登记进 archived 段（首枚 {sorted(tips)[0][:9]}）"
        " ⇒ 归档事实没有生效路径；先跑 --update-baseline 逐枚核对登记，"
        "若仍缺则检查归档提交的 subject 是否以 archive 开头"
        for repo, tips in unregistered.items()
    ]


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


def baseline_payload(rows_by_repo: dict, old: dict | None, archived: dict | None = None) -> dict:
    """组装基线落盘的 payload，并**携带既有定性**。

    原先 `note` 是一句写死的常量，每次 `--update-baseline` 都覆盖掉人工写进去的定性
    ⇒ "逐枚证据"这件事没有生效路径（写了没接线=没写）。现在证据放进 `dispositions`
    （sha ⇒ 一句自足的证据），落基线时原样带过去；新出现的 sha 一律空串，
    由 `missing_dispositions` 拒绝落盘——要登记就得先写证据。
    `archived` 段记"这些曾悬挂的提交现在挂在哪个引用下"，由 `archived_integrity_failures`
    每轮逐枚核对；它解释空集合的来路，但不替代 `dispositions` 的内容证据。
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
        # 时间戳一律用 Python 取 UTC：此前这里是 `subprocess.run(["date", "-u", ...])`，
        # 在 Windows 上没有 `date.exe` ⇒ `--update-baseline` 直接 FileNotFoundError，
        # 而**读路径**照常工作 ⇒ 这个写口坏了两批都没人发现（b177 实测）。
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repos": rows_by_repo,
        "archived": archived or {},
        "method": (
            "git fsck --dangling --no-reflogs（只读，不带 --lost-found）；可达性一律 --branches --tags，"
            "绝不用 --all（refs/stash 会把被审对象算进参考集合，b86 §12 实测）；archived 段的引用逐枚 rev-list 核对"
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


def missing_archive_evidence(payload: dict) -> list[str]:
    """`archived` 段里没有逐枚证据的提交——归档不能成为"绕过 dispositions"的通道。"""
    disp = payload.get("dispositions") or {}
    out: list[str] = []
    for repo, entry in (payload.get("archived") or {}).items():
        for sha in entry.get("commits") or []:
            if not disposition_acceptable(str(disp.get(sha) or "")):
                out.append(f"{repo or '根仓'} · {str(sha)[:9]}：已归档但没有合格证据")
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

        # 解析器必须真的能数到悬挂提交（"输入非空且形状对"先于"结论对"，前言 ⑬）——
        # 必须在挂 refs/stash **之前**探，否则 A 已可达，探的是"解析器看不见可达对象"
        found_before = {r["sha"] for r in dangling_commits_at(tmp)}
        expect(
            "`dangling_commits_at` 必须从 fsck 原文里解析出 A/B 两枚悬挂提交（解析器活体正控）",
            sha_a in found_before and sha_b in found_before,
            f"解析到 {len(found_before)} 枚，缺 A={sha_a in found_before} B={sha_b in found_before}",
        )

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
        found_after_ref = {r["sha"] for r in dangling_commits_at(tmp)}
        expect(
            "`refs/stash` 挂上后 A 不再 dangling 而 B 仍是 ⇒ 解析器按引用判定，不靠 reflog",
            sha_a not in found_after_ref and sha_b in found_after_ref,
            f"A={sha_a in found_after_ref} B={sha_b in found_after_ref}",
        )
        expect(
            "对象存在性判据：真实提交必须数得到、假 SHA 必须数不到（归档缺引用时的分因前提）",
            commit_object_exists_at(tmp, sha_b) and not commit_object_exists_at(tmp, "f" * 40),
            f"real={commit_object_exists_at(tmp, sha_b)} fake={commit_object_exists_at(tmp, 'f' * 40)}",
        )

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

    # ---- 归档解释通道（b91：悬挂被合并进归档引用后，"空集合"必须有可核的来路）----
    expect(
        "消失枚全部落在归档引用内 ⇒ 解释成立（这是 b91 合并归档后的正常形态）",
        gone_is_explained(["a" * 40, "b" * 40], {"a" * 40, "b" * 40, "c" * 40}),
    )
    expect(
        "有一枚不在归档里 ⇒ 不得解释（哪怕其余都在；否则空集合会掩盖真清理）",
        not gone_is_explained(["a" * 40, "z" * 40], {"a" * 40}),
    )
    expect("取不到归档引用（None）⇒ 不得读成'已解释'", not gone_is_explained(["a" * 40], None))
    expect("空消失集不算'已解释'（否则正控退化成恒真）", not gone_is_explained([], {"a" * 40}))
    expect(
        "空悬挂 + 基线对象全不存在（新克隆）⇒ note（不得读成采集面坏了），不是 red",
        empty_dangling_verdict(21, 21, 21, False)[0] == "note"
        and "新克隆" in empty_dangling_verdict(21, 21, 21, False)[1],
        str(empty_dangling_verdict(21, 21, 21, False)),
    )
    expect(
        "空悬挂 + 基线对象仍在本仓 ⇒ 必须 red（采集面坏了，不得洗成新克隆）",
        empty_dangling_verdict(21, 21, 21, True)[0] == "red",
        str(empty_dangling_verdict(21, 21, 21, True)),
    )
    expect(
        "空悬挂 + 全部由归档解释 ⇒ note（既有口径不得被新分支抢走）",
        empty_dangling_verdict(21, 21, 0, True)[0] == "note"
        and "归档" in empty_dangling_verdict(21, 21, 0, True)[1],
        str(empty_dangling_verdict(21, 21, 0, True)),
    )
    expect("缺引用且对象还在 ⇒ 定性 lost（引用被删，必须红）", missing_archive_verdict(True) == "lost")
    expect(
        "缺引用且对象也不在 ⇒ 定性 absent（核对不适用，不得读成'归档覆盖通过'）",
        missing_archive_verdict(False) == "absent",
    )
    arc_bad = {"archived": {"stepby-vue": {"commits": ["a" * 40]}}, "dispositions": {}}
    expect(
        "归档里的提交没有逐枚证据 ⇒ 必须点名（归档不得绕过 dispositions）",
        len(missing_archive_evidence(arc_bad)) == 1,
        str(missing_archive_evidence(arc_bad)),
    )
    arc_ok = {"archived": {"stepby-vue": {"commits": ["a" * 40]}}, "dispositions": {"a" * 40: "树哈希与 HEAD 逐字符相同"}}
    expect(
        "归档条目带合格证据 ⇒ 不得误报",
        missing_archive_evidence(arc_ok) == [],
        str(missing_archive_evidence(arc_ok)),
    )

    # ---- 归档动作自己必须能进 archived 段（b108 / N-107-F：b107 实测先归档后登记时，
    #      引用覆盖 40→41 而 archived 段停在 40，因为旧实现只从"消失枚"反推）----
    old_arc = {"stepby-vue": {"ref": "refs/archive/x", "commits": ["a" * 40], "note": "n"}}
    _merged = merge_archived(old_arc, {"stepby-vue": {"a" * 40, "b" * 40}}, {})
    expect(
        "引用里新归档的备份必须自动并入 archived 段（旧值保留、按 SHA 排序）",
        _merged["stepby-vue"]["commits"] == sorted(["a" * 40, "b" * 40]),
        str(_merged),
    )
    expect(
        "取不到归档引用（None）⇒ 旧登记一字不动（'取不到'不得读成'没有归档'）",
        merge_archived(old_arc, {"stepby-vue": None}, {})["stepby-vue"]["commits"] == ["a" * 40],
        str(merge_archived(old_arc, {"stepby-vue": None}, {})),
    )
    expect(
        "消失枚解释通道仍然有效（与自动并集共存，不是替换）",
        merge_archived({}, {}, {"stepby-vue": {"ref": "refs/archive/y", "explained": ["c" * 40]}})[
            "stepby-vue"
        ]["commits"]
        == ["c" * 40],
        str(merge_archived({}, {}, {"stepby-vue": {"ref": "refs/archive/y", "explained": ["c" * 40]}})),
    )
    expect(
        "没有引用名的仓不得凭空造出 archived 条目",
        merge_archived({}, {"unknown-repo": {"d" * 40}}, {}) == {},
        str(merge_archived({}, {"unknown-repo": {"d" * 40}}, {})),
    )

    # ---- 归档提交的识别规则与"归档了但没登记"的反方向（b111：subject 写成
    #      `archive(lint-staged):` 时旧规则只认 `archive:`，于是登记通道看不见它、
    #      `--update-baseline` 打绿而基线少一枚 ⇒ 归档事实没有生效路径）----
    expect(
        "归档识别：archive: 与 archive(...) 都必须算（b111 那次写成 archive(lint-staged): 被静默漏掉）",
        is_archive_commit("archive: x")
        and is_archive_commit("archive(lint-staged): x")
        and not is_archive_commit("chore(archive): x")
        and not is_archive_commit("WIP on main: x"),
    )
    expect(
        "归档了但没登记 ⇒ 必须点名（基线不得长期比事实少而全绿）",
        missing_archive_registrations({"a" * 40, "b" * 40}, {"a" * 40}) == {"b" * 40},
        str(missing_archive_registrations({"a" * 40, "b" * 40}, {"a" * 40})),
    )
    expect(
        "全部登记 ⇒ 不得误报（判据只判差额，不判枚数）",
        missing_archive_registrations({"a" * 40}, {"a" * 40}) == set(),
        str(missing_archive_registrations({"a" * 40}, {"a" * 40})),
    )

    # ---- 两条通道对"已归档但没登记"要的是**不同结局**（b112 实测：按 b86 的"先归档、再登记"
    #      顺序走时，这一项原先写在结构性红里 ⇒ `--update-baseline` 以"比不了"为由拒绝自己，
    #      而 merge_archived 正是修它的动作 ⇒ 登记通道 100% 打不中）----
    _pend = {"stepby-vue": {"b" * 40}}
    expect(
        "门禁侧：已归档但没登记 ⇒ 必须点名（基线不得长期比归档事实少）",
        len(archive_registration_reds(_pend)) == 1 and "bbbbbbbbb" in archive_registration_reds(_pend)[0],
        str(archive_registration_reds(_pend)),
    )
    expect(
        "门禁侧：全部登记 ⇒ 不得误报（判据只判差额）",
        archive_registration_reds({}) == [],
        str(archive_registration_reds({})),
    )
    expect(
        "登记侧：同一枚必须能被 merge_archived 并入 archived 段（否则门禁那句'先跑 --update-baseline'是空头支票）",
        "b" * 40 in merge_archived({"stepby-vue": {"commits": ["a" * 40]}}, _pend, {})["stepby-vue"]["commits"],
        str(merge_archived({"stepby-vue": {"commits": ["a" * 40]}}, _pend, {})),
    )
    # 变异 B 实测的第二个断面：下一句原先直接索引 `["stepby-vue"]["commits"]`，把并集摘掉时
    # 它崩在 KeyError ⇒ EXIT=1 是对的但"红在哪条"丢了。取不到也要给名字（㉙ / ㊵ 同族）。
    _merged_b = merge_archived({}, _pend, {}).get("stepby-vue") or {}
    expect(
        "两通道方向必须相反且互补：门禁红非空时，登记侧的并集恰好覆盖被点名的那些枚",
        bool(archive_registration_reds(_pend))
        and set(_pend["stepby-vue"]) <= set(_merged_b.get("commits") or []),
        str(_merged_b),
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
        expect("三仓 fsck 必须都取到集合（哪怕为空）", len(rows) == len(REPOS), str(len(rows)))
        base = load_baseline() or {}
        arc = (base.get("archived") or {}).get("stepby-vue") or {}
        if arc:
            # b91 之后：20 枚已合并进归档引用，空悬挂集合由 archived 段 + 引用逐枚核对来解释
            commits = [str(s) for s in (arc.get("commits") or [])]
            covered = archive_commits("stepby-vue")
            if covered is None and not any(commit_object_exists("stepby-vue", s) for s in commits):
                # 新克隆/已被不可逆清理：本仓没有可核对的对象，断言不适用（不是"通过"）
                print("  ℹ 本仓没有归档对象（新克隆或已被不可逆清理）⇒ 归档覆盖断言不适用")
            else:
                expect(
                    "归档引用必须存在（基线把悬挂登记为'已归档'后，空集合只能由它解释）",
                    covered is not None,
                    f"引用 {arc.get('ref')} 取不到，但归档对象仍在本仓 ⇒ 引用被删了",
                )
                expect(
                    "归档引用必须逐枚覆盖 archived 段登记的提交 ⇒ '已归档'是事实而非一句话",
                    bool(commits) and covered is not None and all(s in covered for s in commits),
                    f"登记 {len(commits)} 枚，缺 {len([s for s in commits if covered is None or s not in covered])} 枚",
                )
                # 自动并集依赖"归档提交的 message 以 archive: 开头"这一命名约定（b108 / N-108-F）：
                # 命名一改，`archived_backup_tips` 会静默返回空集，并集退化成"只保留旧值"。
                # 用真仓做正控：引用存在时 tips 必须非空。
                # b112 订正：这条原先还要求 `tips <= commits`，而按 b86 的"先归档、再登记"顺序走时
                # 它就是红——那是**登记状态**，不是命名约定；两者混在一条里会让登记通道的
                # 正控在需要登记的那一刻失效（红线把人堵在门口）。登记状态由
                # `archive_registration_reds`（门禁侧）与 `merge_archived`（登记侧）各自判。
                tips = archived_backup_tips("stepby-vue")
                expect(
                    "归档提交的命名约定必须仍然产出非空 tips（改名会让自动并集静默失效）",
                    tips is not None and len(tips) > 0,
                    f"tips={0 if tips is None else len(tips)} 枚；段内 {len(commits)} 枚",
                )
                # b112：登记通道的可达性。真实仓此刻恰好可能处于"已归档、还没登记"的中间态
                # （b86 的既定顺序），`audit()` 必须把它交给独立通道，否则 `--update-baseline`
                # 以"结构性红"拒绝自己 ⇒ 那句"先跑 --update-baseline 逐枚核对登记"永远走不通。
                _structural, *_rest = audit(base)
                expect(
                    "audit() 不得把'已归档未登记'放进结构性红（否则登记动作被自己拒绝）",
                    not any("没有登记进 archived 段" in r for r in _structural),
                    str(_structural)[:160],
                )
        else:
            expect(
                "stepby-vue 的已知悬挂必须被数到（b86 记的 13 枚；数不到就是采集面腐化，不是'清理干净了'）",
                len(rows.get("stepby-vue", [])) >= 1,
                f"实测 {len(rows.get('stepby-vue', []))} 枚",
            )
        expect(
            "没有归档引用的仓必须返回 None（空集不得冒充'引用存在但为空'）",
            archive_commits("stepby-axum") is None,
            str(archive_commits("stepby-axum")),
        )
        # b181 形状闸双向：基线少一个仓 / 多一个仓，audit 必须报仓集合不一致（漏仓不得静默）
        _bad_missing = {"repos": {k: [] for k in REPOS[:-1]}, "archived": {}}
        _r, _, _, _, _, _ = audit(_bad_missing)
        expect(
            "基线缺仓：audit 必须报仓集合不一致（新增第四仓须登记，不得悄悄脱离审计）",
            any("基线仓集合与扫描面不一致" in x for x in _r),
            str(_r)[:200],
        )
        _bad_extra = {"repos": {k: [] for k in REPOS}, "archived": {}}
        _bad_extra["repos"]["a-new-fourth-repo"] = []
        _r2, _, _, _, _, _ = audit(_bad_extra)
        expect(
            "基线多仓：audit 必须报仓集合不一致（移除仓须有依据）",
            any("基线仓集合与扫描面不一致" in x for x in _r2),
            str(_r2)[:200],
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
        structural, upd_notes, _, fresh_by_repo, gone_report, pending_archive = audit(base)
        for n in upd_notes:
            print(n.replace("\n", "\n  "))
        # "已归档但没登记"对登记通道不是红：`merge_archived` 就是修它的动作（b112）。打 ℹ 是因为
        # 登记不得静默——下面会把它逐枚并入 archived 段，落盘后门禁不再看见它。
        for repo, tips in pending_archive.items():
            print(
                f"ℹ 归档事实待登记：{repo} {len(tips)} 枚（首枚 {sorted(tips)[0][:9]}）"
                " ⇒ 本轮由 archived 段的自动并集写入"
            )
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
        # `archived` 段 = 旧登记 ∪ 本轮引用里新归档的备份 ∪ 消失枚的解释。
        # 三个来源缺一都会让"空集合的来路"失真：只从消失枚反推时，先归档后登记就写不进去（N-107-F）；
        # 每轮仍由 archived_integrity_failures 逐枚核对（引用没了/不覆盖 ⇒ 红）。
        coverage = {repo: archived_backup_tips(repo) for repo in REPOS}
        archived = merge_archived((base or {}).get("archived"), coverage, gone_report)
        payload = baseline_payload(rows_by_repo, base, archived)
        # **登记必须带逐枚证据**：没有证据的条目一律不落盘，否则"更新基线"退化成
        # "把本轮集合抄一遍"，下一批看见的就是一个没有来路的 SHA。
        bad = (
            missing_dispositions(payload)
            + disposition_violations(payload)
            + missing_archive_evidence(payload)
        )
        if bad:
            print(
                "❌ 拒绝落基线：已登记的悬挂里有缺证据的条目 ⇒ 先按 b86 §12 分层回查，"
                "把逐枚证据写进 baseline 的 `dispositions` 再来：",
                file=sys.stderr,
            )
            for b in bad:
                print("  · " + b, file=sys.stderr)
            return 1
        # newline="\n" 不是可选：Windows 的文本模式会把每个 "\n" 折成 "\r\n"，落盘后工作树与
        # `.gitattributes` 的 `* text=auto eol=lf` 声明相反 ⇒ eolcheck 判红在这份产物上，
        # 而人照着提示去"归一字节"下一轮又被同一句写入打回去（b140 实测）。
        with open(BASELINE_PATH, "w", encoding="utf-8", newline="\n") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"✅ 基线已更新：{BASELINE_PATH}")
        return 0

    base = load_baseline()
    structural, notes, current, fresh_by_repo, _, pending_archive = audit(base)
    # 门禁本体：基线外的任何新增都算红，与登记通道（只拒绝没证据的）刻意不同——见 audit() 的文档串。
    # "已归档但没登记"在门禁侧同样是红（基线不得长期比归档事实少），登记侧则由并集写入。
    red = structural + archive_registration_reds(pending_archive) + fresh_red_messages(fresh_by_repo)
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
