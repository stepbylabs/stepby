#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""恢复完整度对账：把"还有什么是真的丢了、什么能重建"变成一条可重复执行的判据。

为什么需要它
------------
工作区被删之后的恢复靠 7 个证据通道拼接，"拼完了没有"不能靠印象回答。三种失法各有
不同的处置办法，必须先分开：

  A 基线缺失 —— git 基线（最后一次 push 的提交）里有、merged 里没有 ⇒ 纯损失，
     但可以从远端再取（远端 main 与本地基线逐提交相同，已由 ls-remote 实证）；
  B 引用悬挂 —— 树里有人**引用**这个路径（代码 import、文档里的命令、CI 里的 uses），
     而文件不存在 ⇒ 这是"可定位的丢失"：内容多半能按引用处的契约重建，或从通道补回；
  C 无引用的缺失 —— 只有目录清单能证明它存在过（如 LICENSE） ⇒ 无法证明内容，
     只能按项目自述的规范重写，并在台账里标注重写而非恢复。

判据
----
`--gate` 时：A 类非空、或 B 类里"代码级引用"（import/require/fs 路径）非空 ⇒ 退出码 1。
文档级悬挂默认只报不判（文档会写未来计划，硬判会把工具变成噪音源），但 `--strict-docs`
要求每条都在 `scripts/recovery_gap_allow.json` 里带理由定性 —— "只报不判"的清单最终会
长到没人看，把真丢失埋掉（本轮实测从 146 条里才捞出 2 条真缺文件）。定性表里已失效的条目
会反向提示删除，防止白名单腐烂成"永久免检"。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys

SEP = os.sep
# 对账对象 = **当前工作树**（部署目录）。恢复战役期间这里指向 C:\stepby-restore\merged，
# 那棵树现在已经过期：拿它当默认值就等于每次都对一份旧副本发绿，工作树里的真悬挂看不见
# （同一形态已在 config_structure_audit.py / helm_* 上各踩过一次）。
# C:\stepby-restore\remote-axum / remote-vue 仍是"最后 push 的基线"唯一留存副本，
# 需要对照它们时用 --axum-clone / --vue-clone 显式传入。
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 与 post_fix.py 的 BASELINE_INTENTIONAL_DELETIONS 必须逐字一致：一边删、一边要，
# 两个工具就会互相把对方判成失败（工具互相打脸的结果是两边都被忽略）。
INTENTIONAL_DIVERGENCES = {"stepby-axum/migration/src/migrations/main.rs"}

# 代码级引用：真的会被解析/加载的路径（丢了就是跑不起来）。两类必须分开判：
RE_JS_IMPORT = re.compile(
    r"""(?:from|import|require)\s*\(?\s*(['"])([^'"]+\.(?:json|mjs|cjs|tsx|vue|js|ts|css|wasm))(?![\w.])\1"""
)
# 文件系统级：include_str!/readFileSync 的目标是**同目录/仓库内**的文件，没有"裸包名"
# 这种解析方式。早期版本把两类合成一条，用"名字里有点就当包名"过滤，结果把
# `_schema_lock_module.rs:428 include_str!("mod.rs")` 这条真悬挂一起滤掉了（假阴性）。
RE_FILE_READ = re.compile(
    r"""(?:readFileSync|createReadStream|include_str!|include_bytes!)\s*\(?\s*(['"])"""
    r"""([^'"]+\.(?:json|toml|yaml|tera|html|vue|tsx|css|mjs|cjs|sql|bat|ps1|wasm|js|ts|py|sh|rs|md))(?![\w.])\1"""
)
# 裸包名（`element-plus/theme-chalk/el-overlay.css`、`fuse.js`）走 node_modules 解析，
# 不是"仓库里丢了文件"；把它们算进悬挂会让真悬挂被噪音盖掉（首轮实测 21 处里 13 处是这个）。
NODE_BARE_HEADS = ("element-plus", "nprogress", "fuse.js", "md-editor-v3", "html2pdf.js",
                   "vue-cropper", "prismjs", "axios", "pinia", "vue", "echarts", "@")
# 仓库根相对路径（文档与脚本注释里的"命令级"引用）
# 扩展名表必须"长名在前 + 后视断言"：`md|...|js|ts|...|json` 这种顺序会把 `x.json`
# 截成 `x.js`，于是 `scripts/tenant-audit-allow.json`（实际存在）被报成"缺失"——
# 假阳性淹没真缺陷的正是这类截断（同时 `stepby-vue/perf-budget.json` 也被误报）。
RE_REPO_PATH = re.compile(
    r"(?<![\w./-])((?:stepby-axum|stepby-vue|scripts|docs|deploy|\.github|\.vscode)/"
    r"[A-Za-z0-9_.\-/]+\.(?:service|timer|yaml|toml|json|tera|vue|tsx|mjs|cjs|sql|bat|ps1|md|js|ts|py|sh|yml|rs)"
    r"(?![\w.]))"
)
# 只出现在"应当存在"语义里的根级文件（无引用可查，只能按清单点验）
# ⚠️ 这份清单在 2026-10-19 之前是"按常规猜的期望"，已被 $MFT 证据证伪一半：根层从来没有
#    package.json / pnpm-lock.yaml / pnpm-workspace.yaml / .editorconfig / .nvmrc ——
#    它们的 MFT 记录都在 `stepby-vue\` 下。把猜测当判据的代价是报告里永远挂着 5 个消不掉的
#    假缺失，真缺失反而被淹。现在改为：凡 $MFT 索引能佐证的以索引为准，索引里没有的
#    标成"根层无此文件（MFT 佐证）"，不再算缺失。
ROOT_CHECKLIST = [
    "package.json",
    "pnpm-lock.yaml",
    "pnpm-workspace.yaml",
    ".gitattributes",
    ".gitignore",
    ".editorconfig",
    ".nvmrc",
    "LICENSE",
    "CHANGELOG.md",
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "README.md",
    "AGENTS.md",
    "TESTING.md",
]
SKIP_DIRNAME = {"node_modules", ".git", "dist", "target", "frontend-dist", "uploads", "data",
                "__pycache__", ".pw-browsers", "screenshots", ".cargo", "_cargo_target",
                # scripts/package-release.ps1 的本地打包产物：`.release-build/` 是从 tag 检出的
                # **整棵副本树**，对它做引用扫描会把副本里的文档路径当成当前树的悬挂
                # （b81 实测：`.release-build/scripts/config_structure_audit.py` 让
                # `stepby-axum/src/other_name.rs` 变成"未定性"）。同 .gitignore 132-134 行。
                ".release-build", ".release-target", "release-assets",
                # 代理自己的落地点（.gitignore 第 82 行就忽略了 .workbuddy/）不是项目契约，
                # 它的 memory 笔记里写着的脚本路径是"当时那个会话的临时文件名"，算悬挂只会造噪。
                # `_tmp` 是 e2e 侧的临时探针目录（.gitignore 第 93 行），与上面 _scratch 同一类：
                # 里面的 `readFileSync('tests/e2e/deep-e2e.mjs')` 按 cwd 解析，静态扫按仓根解析，
                # 于是每轮都造两条假"代码级悬挂"（b83 实测）。e2eSuiteScanKit 的 EXCLUDED_DIRS 同口径。
                ".workbuddy", "_scratch", "_tmp", ".tmp-dbg", "coverage", "playwright-report",
                "graphify-out"}
TEXT_EXT = {".md", ".mjs", ".cjs", ".js", ".ts", ".vue", ".rs", ".py", ".sh", ".yml", ".yaml",
            ".toml", ".json", ".tera", ".html", ".css", ".ps1", ".bat"}


SELF_SOURCE_SKIP = {
    "scripts/recovery_gap.py",
    "scripts/config_structure_audit.py",
    "scripts/helm_values_audit.py",
    "scripts/helm_render_matrix.py",
    "scripts/e2e_assertion_scan.py",
    "scripts/db_state_audit.py",
    # b83 新增的两把：源码里成片写着合成夹具路径与假 import（自检要用），扫到自己就稳定造出假悬挂。
    # 实测 `py_console_discipline.py` 的 `scripts/a.py` 两条"未定性"、
    # `e2eBrowserBoundary.guard.test.ts` 的 `./capture-kit.mjs` 等五条"代码级悬挂"——全是夹具字符串，
    # 不是运行时依赖（同一理由见上面五把）。测试文件里真断掉的 import 由 vitest 当场失败，不靠这一路。
    "scripts/py_console_discipline.py",
    "stepby-vue/src/utils/e2eBrowserBoundary.guard.test.ts",
}

TOP_DIRS = ("stepby-axum", "stepby-vue", "scripts", "docs", "deploy", ".github", ".vscode",
            "tests", "public", "src")

MFT_INDEX = r"C:\stepby-restore" + os.sep + "_mft" + os.sep + "_mft_index.tsv"


def mft_root_files() -> dict[str, tuple[str, str]]:
    """$MFT 索引里"曾经位于仓库根"的文件 → (size, 簇串或 'resident')。

    空簇串 = 数据常驻在记录里（删除后仍可直读正文）；非空 = 还要那些簇没被复用。
    没有索引文件时返回空表 ⇒ 调用方退回"按清单点验"，并如实说明证据缺失。
    """
    out: dict[str, tuple[str, str]] = {}
    if not os.path.isfile(MFT_INDEX):
        return out
    root = "Projects" + os.sep + "stepby" + os.sep
    with open(MFT_INDEX, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 9 or f[0] == "ref":
                continue
            path = f[1]
            if not path.startswith(root):
                continue
            rest = path[len(root):]
            if os.sep in rest or "/" in rest:
                continue
            out.setdefault(rest, (f[3], (f[5].strip() or "resident")))
    return out


def _walk(root: str):
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRNAME]
        for f in files:
            if os.path.splitext(f)[1].lower() in TEXT_EXT:
                yield os.path.join(d, f)


def _rel(path: str, base: str) -> str:
    return os.path.relpath(path, base).replace(SEP, "/")


def baseline_missing(merged: str, repo_sub: str, clone: str) -> list[str]:
    """git 基线里有、merged 里没有的文件（纯损失面）。"""
    if not os.path.isdir(clone):
        return [f"<克隆不存在: {clone}>"]
    out = subprocess.run(["git", "-C", clone, "ls-tree", "-r", "--name-only", "-z", "HEAD"],
                         capture_output=True, text=True, timeout=180)
    if out.returncode != 0:
        return [f"<git ls-tree 失败: {out.stderr.strip()[:120]}>"]
    miss = []
    dst_root = os.path.join(merged, repo_sub)
    for line in out.stdout.split("\0"):
        if not line:
            continue
        if f"{repo_sub}/{line}" in INTENTIONAL_DIVERGENCES:
            continue
        if not os.path.exists(os.path.join(dst_root, *line.split("/"))):
            miss.append(f"{repo_sub}/{line}")
    return miss


def _check_ref(bucket, seen, path, rel_from_root, ln, line, merged, p):
    """相对解析：先按所在文件目录，再按仓库根；两处都不存在才算悬挂。"""
    cand = os.path.normpath(os.path.join(os.path.dirname(path), p))
    if os.path.exists(cand):
        return
    if os.path.exists(os.path.join(merged, *p.split("/"))):
        return
    key = (rel_from_root, p)
    if key in seen:
        return
    seen.add(key)
    bucket.append({"file": rel_from_root, "line": ln, "target": p,
                   "text": line.strip()[:140]})


def _resolve_doc(p: str, path: str, merged: str) -> str:
    """仓库根相对写法的解析口径。返回 root / 子仓名（表示"根相对简写其实指子仓"）/ '' (哪都不在)。

    必须按"引用方所在仓"再解一次：`stepby-axum/docs/db-checklist.md` 里写 `docs/spec.md`，
    说的是子仓自己的 `stepby-axum/docs/spec.md`。早先版本只用第一条命中者的判定分桶，
    于是同一目标在不同文件里的口径互相覆盖，真丢失和口径含糊混成一锅。
    """
    if os.path.exists(os.path.join(merged, *p.split("/"))):
        return "root"
    head = p.split("/")[0]
    if head in ("stepby-axum", "stepby-vue"):
        return ""  # 已是根相对全路径，子仓口径也救不了
    own = _rel(path, merged).split("/")[0]
    if own in ("stepby-axum", "stepby-vue") and os.path.exists(
            os.path.join(merged, own, *p.split("/"))):
        return own
    return ""


def dangling_refs(merged: str) -> tuple[list, list, list, list]:
    """返回 (代码级悬挂, 文档/命令级悬挂, 写死的外部绝对路径, 文档口径含糊)。"""
    code, ext = [], []
    amb, doc = [], []
    seen_code, seen_ext = set(), set()
    docrefs: dict[str, dict] = {}
    for path in _walk(merged):
        rel_from_root = _rel(path, merged)
        if rel_from_root in SELF_SOURCE_SKIP:
            continue  # 判据工具自己的源码里写着"合成样本路径"（自检要用），扫到自己就会
                      # 稳定造出一批假悬挂（本轮实测：bad.yaml / x.rs / Bad.vue 五条）。
                      # 注释里的路径是说明，不构成运行时依赖。
        is_doc = rel_from_root.endswith(".md")
        try:
            text = io.open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for ln, line in enumerate(text.split("\n"), 1):
            t = line.strip()
            code_comment = t.startswith("//") or t.startswith("#") or t.startswith("*") \
                or t.startswith("///") or t.startswith("//!")
            # .md 里不查 import 语法（文档写的 `tests.rs:897` 是叙述不是解析指令），
            # 代码文件的注释行同理：注释里的路径是说明，不构成运行时依赖。
            if is_doc or code_comment:
                for m in RE_REPO_PATH.finditer(line):
                    rec = docrefs.setdefault(m.group(1), {"refs": [], "via": set()})
                    rec["via"].add(_resolve_doc(m.group(1), path, merged))
                    if len(rec["refs"]) < 3:
                        rec["refs"].append(f"{rel_from_root}:{ln}")
                continue
            for m in RE_JS_IMPORT.finditer(line):
                p = m.group(2)
                if p.startswith(("http", "node:", "@", "~")):
                    continue
                head = p.split("/")[0]
                if head in NODE_BARE_HEADS:
                    continue  # node_modules 裸包名：由依赖解析，不是"仓库里丢了文件"
                if not p.startswith((".", "/")) and "." in head and head not in TOP_DIRS:
                    continue  # 其余裸标识符（fuse.js / element-plus 之类）同理
                _check_ref(code, seen_code, path, rel_from_root, ln, line, merged, p)
            for m in RE_FILE_READ.finditer(line):
                p = m.group(2)
                if p.startswith(("http", "node:")):
                    continue
                if re.match(r"^[A-Za-z]:[\\/]", p) or p.startswith(("/", "\\")):
                    key = (rel_from_root, p)
                    if key not in seen_ext:
                        seen_ext.add(key)
                        ext.append({"file": rel_from_root, "line": ln, "target": p,
                                    "text": line.strip()[:140]})
                    continue
                _check_ref(code, seen_code, path, rel_from_root, ln, line, merged, p)
            for m in RE_REPO_PATH.finditer(line):
                rec = docrefs.setdefault(m.group(1), {"refs": [], "via": set()})
                rec["via"].add(_resolve_doc(m.group(1), path, merged))
                if len(rec["refs"]) < 3:
                    rec["refs"].append(f"{rel_from_root}:{ln}")
    for target in sorted(docrefs):
        rec = docrefs[target]
        via = {v for v in rec["via"] if v}
        if "root" in via:
            continue  # 根口径能解析 ⇒ 不是问题
        if via:
            amb.append({"file": rec["refs"][0], "target": target, "text": sorted(via)[0]})
        else:
            doc.append({"file": rec["refs"][0], "line": 0, "target": target,
                        "refs": rec["refs"]})
    return code, doc, ext, amb


def load_allow(path: str) -> dict:
    """已定性的文档级悬挂：target → {verdict, reason}。定性不等于放过——每条必须写理由。"""
    if not os.path.exists(path):
        return {}
    try:
        return json.load(io.open(path, encoding="utf-8"))
    except Exception as exc:  # 判据工具读不懂自己的配置必须炸，不能当成"白名单为空"
        raise SystemExit(f"❌ {path} 解析失败：{exc}")


def main() -> int:
    ap = argparse.ArgumentParser(description="恢复完整度对账")
    ap.add_argument("--merged", default=REPO,
                    help="对账的工作树（默认本仓根；恢复证据树请显式传）")
    ap.add_argument("--axum-clone", default=os.path.join(REPO, "stepby-axum"),
                    help="stepby-axum 的 git 基线来源（可为 C:\\stepby-restore\\remote-axum）")
    ap.add_argument("--vue-clone", default=os.path.join(REPO, "stepby-vue"),
                    help="stepby-vue 的 git 基线来源（可为 C:\\stepby-restore\\remote-vue）")
    ap.add_argument("--gate", action="store_true", help="基线缺失或代码级悬挂 ⇒ 退出码 1")
    ap.add_argument("--strict-docs", action="store_true",
                    help="文档级悬挂必须逐条在 allow 里定性，否则退出码 1")
    ap.add_argument("--allow", default=None, help="文档级悬挂定性表（默认 scripts/recovery_gap_allow.json）")
    ap.add_argument("--show", type=int, default=25, help="每类明细打印条数")
    args = ap.parse_args()

    merged = args.merged
    print("=" * 78)
    print("A) 基线覆盖（git HEAD 有、merged 无 = 纯损失）")
    total_a = 0
    for sub, clone in (("stepby-axum", args.axum_clone), ("stepby-vue", args.vue_clone)):
        miss = baseline_missing(merged, sub, clone)
        total_a += len(miss)
        print(f"  {sub:<12} 缺失 {len(miss)}")
        for m in miss[: args.show]:
            print(f"     - {m}")

    print("B) 引用悬挂（树里有人引用这个路径，但文件不在）")
    code, doc, ext, amb = dangling_refs(merged)
    print(f"  代码级（import/readFile/include_str）悬挂 {len(code)} 处")
    for c in code[: args.show]:
        print(f"     - {c['file']}:{c['line']} -> {c['target']}   | {c['text']}")
    print(f"  写死的外部绝对路径 {len(ext)} 处（换机器/换盘符即失效，属可修缺陷而非丢失）")
    for c in ext[: args.show]:
        print(f"     - {c['file']}:{c['line']} -> {c['target']}   | {c['text']}")
    allow_path = args.allow or os.path.join(merged, "scripts", "recovery_gap_allow.json")
    allow = load_allow(allow_path)
    if not allow:
        print(f"  定性表：{allow_path}（空/不存在 ⇒ 文档级悬挂一律算未定性）")
    unadjudicated = [d for d in doc if d["target"] not in allow]
    stale = [k for k in allow if k not in {d["target"] for d in doc}]
    print(f"  文档/命令级悬挂 {len(doc)} 个不同路径"
          f"（已定性 {len(doc) - len(unadjudicated)} / 未定性 {len(unadjudicated)}）")
    for d in doc[: args.show]:
        v = allow.get(d["target"])
        tag = ("✔ " + v.get("verdict", "?")) if v else "✘ 未定性"
        print(f"     - [{tag:<22}] {d['target']}  （{'、'.join(d['refs'])}）")
    if len(doc) > args.show:
        print(f"     … 其余 {len(doc) - args.show} 条用 --show 放大")
    if stale:
        print(f"  ⚠️ 定性表里 {len(stale)} 条已不再被报出（目标已补齐或引用已订正），须删条目："
              f"{', '.join(sorted(stale)[:6])}")
    print(f"  文档口径含糊（正文在子仓同名路径里，不是丢失）{len(amb)} 个")
    for a in amb[: args.show]:
        print(f"     ~ {a['target']}  → 实为 {a['text']}/{a['target']}  （{a['file']}）")

    print("C) 根级清单点验（以 $MFT 索引为准：记录里有没有、正文靠不靠得住）")
    mft = mft_root_files()
    if not mft:
        print("     （$MFT 索引缺失 ⇒ 只能按清单点验，证据不足以下'从未存在'的结论）")
    for name in ROOT_CHECKLIST:
        here = os.path.exists(os.path.join(merged, name))
        rec = mft.get(name)
        if here:
            mark = "有"
        elif not mft:
            mark = "缺?"
        elif rec is None:
            mark = "无(根层从来没有)"
        else:
            size, runs = rec
            mark = "缺(曾存在 %sB, %s)" % (size, "常驻可直读" if runs == "resident" else "簇 %s" % runs)
        print(f"     [{mark:<24}] {name}")

    # **标签与退出码必须同源**（AGENTS《测试门禁全景》⑧：同一轮里"写着不通过、退出码 0"
    # 与"写着 FAIL(101)、汇总算进 PASS"是同一件事的两副面孔）。旧写法用
    # `bad = total_a or code or (strict_docs and unadjudicated)` 决定打印，却用两条**带旗标条件**的
    # return 决定退出码 ⇒ 只给 `--strict-docs` 的本地载体在"基线缺失 2 / 代码级悬挂 7"时
    # 打印"不通过"却返回 0（b83 实测），读起来像判据在撒谎。
    # 现在：阻断项只由**当前旗标真的会判**的条件构成，未纳入判定的发现另记为观察项。
    blockers = []
    if args.gate and (total_a or code):
        blockers.append(f"基线缺失 {total_a} / 代码级悬挂 {len(code)}（--gate）")
    if args.strict_docs and unadjudicated:
        blockers.append(f"文档级悬挂未定性 {len(unadjudicated)} 条（--strict-docs）")
    observations = []
    if not args.gate and (total_a or code):
        observations.append("A/B 两类本次未判（未加 --gate）")
    if args.gate and stale:
        observations.append(f"定性表里 {len(stale)} 条本轮没出现（可退役）")
    print("-" * 78)
    # 措辞口径：--strict-docs 要求的是"**未定性**为 0"，不是"文档级悬挂为 0"。
    # 原文写成"文档级悬挂 N（未定性 0，--strict-docs 下必须为 0）"会被读成"悬挂必须清零"，
    # 与实现（32 条已定性 ⇒ 通过）矛盾——判据文字自相矛盾时，人会开始怀疑判据而不是读它。
    print(f"RECOVERY_GAP {'不通过' if blockers else '通过'}"
          f"（阻断 {len(blockers)} 项{'：' + '；'.join(blockers) if blockers else ''}）"
          f"｜基线缺失 {total_a} / 代码级悬挂 {len(code)} / "
          f"文档级悬挂 {len(doc)}（已定性 {len(doc) - len(unadjudicated)} / "
          f"未定性 {len(unadjudicated)}；--strict-docs 只要求**未定性**为 0）"
          f"{'' if not observations else '｜观察：' + '；'.join(observations)}")
    return 1 if blockers else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
