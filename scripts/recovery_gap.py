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
REPO_PATH_EXTS = (r"service|timer|yaml|toml|json|tera|vue|tsx|mjs|cjs|sql|bat|ps1|"
                  r"md|js|ts|py|sh|yml|rs")
# 文档采集前缀 = **根下真实存在且有内容的顶层目录**（不含 SKIP 那一类）。
#
# 为什么不能像原先那样硬编码一支完事：旧表里写着 `.vscode/`，而本仓根**从来没有**这个目录
# （全量文本实测 0 命中）⇒ 那一支永远打不中，"表里有它"读起来却像"这一面被覆盖了"
# （前言 ⑥/㉘ 的同族：恒不命中的采集分支与有效分支在报告里逐字节同形）。
# 反过来，新建一个顶层目录而没人决定"它算不算项目契约面"，就是给下一次漏采集留门。
# 所以两头的漂移一律由 `prefix_health()` 判：**在册的必须真实存在**、
# **真实存在的必须要么在册、要么在排除表里带理由登记**（未命中的登记要报撤销）。
DOC_PREFIXES = ("stepby-axum", "stepby-vue", "scripts", "docs", "deploy", ".github")
# 真实存在但刻意不进文档采集面的顶层目录（逐条自足理由；目录没了 ⇒ 报撤销）
#
# b694：`tests/`、`backups/`、`.screenshots/` 三条原登记在 PREFIX_EXCLUSIONS，但它们都是
# **本机才有的未跟踪目录**（`git ls-files backups tests` 为空、.gitignore 忽略 /backups/ 与
# /.screenshots/；清理克隆的 root 顶层只有 .github/deploy/docs/scripts/两个子仓），
# b694 根仓 CI run 53047432058 的 doc-gates 因此在 recovery_gap.py --selftest 报
# 「真实树前置对账必须 0 条，实际 3：登记未命中」——与 b416 的 `logs/` 是同一个病：
# “只有在有历史的本机才出现的运行产物目录”应进 SKIP 签产物身份，而不是进需要真实存在的
# 排除表（换机器必然报撤销）。`.screenshots`/`backups` 已移入 SKIP_DIRNAME；
# 根级 `tests/` 只进 ROOT_TOP_SKIP（不能把 tests 塞进 SKIP_DIRNAME——那会连
# stepby-vue/tests 一起剪掉，子仓测试树仍需被扫描）。
PREFIX_EXCLUSIONS = {}

SUBREPO_LOCAL_IMPORT_HEADS = ("tests", "public", "src")


def _build_repo_path_re(prefixes: tuple[str, ...]) -> "re.Pattern[str]":
    """由前缀表派生采集正则。**长名在前**由调用方保证；这里做转义与拼接。"""
    alt = "|".join(re.escape(p) for p in sorted(prefixes, key=len, reverse=True))
    return re.compile(
        r"(?<![\w./-])((?:" + alt + r")/[A-Za-z0-9_.\-/]+\.(?:" + REPO_PATH_EXTS + r")(?![\w.]))"
    )


RE_REPO_PATH = _build_repo_path_re(DOC_PREFIXES)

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
                # 同族的第二个目录名 `.workbuddy-ai` 一并登记：只挡一个名字的后果是代理换个
                # 落地点就重新造噪（"已知清单"同样是判据的输入，前言 ⑬ 的镜像）。
                ".workbuddy", ".workbuddy-ai", "_scratch", "_tmp", ".tmp-dbg", "coverage",
                # b472：`_trash/` 是**删除纪律的归档区**（「优先 mv 到 _trash/ 而非 rm」）。
                # 里面的内容是被替换/清理掉的历史产物，**不是项目契约面** ——
                # 对它做引用扫描会把它记着的旧路径（临时批处理脚本里写的
                # `scripts/verify_xxx.py`）当成当前树的悬挂，每归档一次就造一条假"未定性"
                # （b472 实测 2 条）。与 `.release-build/` 同一类：副本/归档树不进扫描面。
                "_trash",
                # 批次跑批日志与脱离启动器的 pid/exit 边车（.gitignore 第 138 行 `/_logs/`）：
                # 与上面 `screenshots` / `_scratch` 同一类"产物目录"，不是项目契约面。
                # 这一支必须同时在 SKIP 里，否则 `prefix_health` 会把"日志输出目录没登记"
                # 报成缺陷，而正确动作是把它的产物身份签下来。
                "_logs",
                # b416：后端 `[log].file_path` 的默认落点就是仓根 `logs/`（tracing_appender
                # 按日轮转出 app.log.YYYY-MM-DD）。它是**运行期产物**、被 .gitignore 的
                # `*.log` 覆盖（实测 0 个跟踪文件），与上面 `_logs` 同一类"产物目录"：
                # 只要有人起过一次后端它就会出现，登记进排除表会被"登记未命中"打红
                # （干净克隆上它不存在）——正确动作是在 SKIP 里签名它的产物身份。
                "logs",
                # b694：本机才有的未跟踪运行产物目录（.gitignore /backups/、/.screenshots/；
                # 清理克隆上不存在）——与 logs 同款进 SKIP 签产物身份，不进需要真实存在的排除表。
                "backups", ".screenshots",
                "playwright-report", "graphify-out"}
# 只在本机存在、清理克隆的根顶层不存在的目录名（只在 real_top_dirs 的根层过滤用；
# 不能并进 SKIP_DIRNAME，否则会连 stepby-vue/tests 等子仓目录一起剪掉扫描面）。
ROOT_TOP_SKIP = {"tests"}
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
    # b431：`perm_key_audit.py`（b426 新增）的自检里写着 6 条合成样本路径
    # （`migration/src/migrations/m_x.rs`、`views/a.vue`…），用来证伪"撤销清单识别器"
    # 的四条腿。它们是夹具字符串，不是运行时依赖——扫到自己就稳定造出 6 条未定性。
    # 同族判据工具一律走这张表，不逐条塞 allow：夹具会随判据演进增删，
    # 逐条登记等于让每次改自检都要改 allow（下一轮就会有人选择"不跑 --strict-docs"）。
    "scripts/perm_key_audit.py",
    # b664：`ci_gate_coverage_guard.py` 自检用 `scripts/good.py` / `scripts/live.py` 合成夹具
    # 证明"selftest 行不得冒充本体 / 未豁免缺席必报"，不是运行时路径引用；与上面同族走整表豁免。
    "scripts/ci_gate_coverage_guard.py",
}

# 「哪些名字算仓库内路径」在两张表上各写了一遍，就是本模块原先的洞：
# `RE_REPO_PATH` 里硬编码 7 支（含本仓**从不存在**的 `.vscode/`），而这里的 `TOP_DIRS`
# 写着 10 支（含 `.vscode/` 与三个子仓内的局部头）。两张表没有任何一条判据说它们必须
# 对得上，于是"文档采集面"与"裸标识符豁免面"各漂各的（前言 ㉘：同一句纪律写几遍就有
# 几个严格度）。现在 TOP_DIRS **由 DOC_PREFIXES 派生**，方向取"宁可多算成仓库内路径"
# （多算只会多查，少算会把真悬挂藏起来）。
TOP_DIRS = DOC_PREFIXES + SUBREPO_LOCAL_IMPORT_HEADS


def real_top_dirs(root: str) -> tuple[str, ...]:
    """工作树里真实存在的顶层目录（含隐藏目录，排除 SKIP 那一类与 `.git`）。"""
    return tuple(sorted(
        name for name in os.listdir(root)
        if name != ".git" and name not in SKIP_DIRNAME
        and name not in ROOT_TOP_SKIP
        and os.path.isdir(os.path.join(root, name))
    ))


def prefix_health(root: str) -> tuple[list[str], list[str]]:
    """前缀表与事实的两头对账。返回（必须修的缺陷，已登记的排除项）。

    方向刻意不对称：
      - **在册但目录不存在** ⇒ 缺陷。这一支永远打不中，而"表里有它"读起来像
        "这一面被覆盖"（`_tmp`/`_scratch` 那类不算，它们本来就在 SKIP 里）；
      - **存在但既不在册也没登记** ⇒ 缺陷。新建顶层目录没决定算不算契约面 = 给
        下一次漏采集留门；
      - **登记了但目录已经没了** ⇒ 撤销（未命中的豁免不产生红，但闸已经不约束
        任何东西了——b144 那条同一取向）。
    """
    problems: list[str] = []
    present = set(real_top_dirs(root))
    for name, why in sorted(PREFIX_EXCLUSIONS.items()):
        if len(why) < 12 or "同上" in why:
            problems.append(f"排除表条目 `{name}` 的理由不自足（{len(why)} 字或跨条目指代）"
                            f"⇒ 条目集合一变，这条理由就在说别的事（前言 ㉘）")

    for p in DOC_PREFIXES:
        if not os.path.isdir(os.path.join(root, p)):
            problems.append(f"死前缀：文档采集表在册的 `{p}/` 在本仓根不存在 ⇒ 这一支永远打不中，"
                            f"报告里的覆盖面是虚的")
    for name in sorted(present):
        if name in DOC_PREFIXES:
            continue
        if name in PREFIX_EXCLUSIONS:
            continue
        problems.append(f"未定性：本仓根新出现的顶层目录 `{name}/` 既不在文档采集表里，"
                        f"也没在排除表里带理由登记 ⇒ 该面从来没被任何判据看过")
    for name in sorted(PREFIX_EXCLUSIONS):
        if name not in present:
            problems.append(f"登记未命中：排除表里的 `{name}/` 本轮在本仓根不存在 ⇒ 撤销这条"
                            f"（留着它只会让下一个同名目录静默免检）")
    for p in DOC_PREFIXES:
        if p not in TOP_DIRS:
            problems.append(f"两张表脱钩：文档采集前缀 `{p}/` 不在 TOP_DIRS 派生结果里")
    return problems, sorted(PREFIX_EXCLUSIONS)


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


def _default_reader(path: str) -> str:
    """待扫描文件的默认读取口径：GBK 等历史字节用 replace 保住 ASCII 引用，真 OSError 上抛。"""
    with io.open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def dangling_refs(merged: str, reader=None, read_failures: list[str] | None = None) -> tuple[list, list, list, list]:
    """返回 (代码级悬挂, 文档/命令级悬挂, 写死的外部绝对路径, 文档口径含糊)。

    b185 fail-open 收口：`reader` 可注入（selftest 证伪读失败分支），`read_failures` 收集
    真正读不出来的相对路径。旧实现 `except OSError: continue` 把读失败折叠成"跳过该文件"，
    令该文件的悬挂引用静默漏报——"读不出来"被当成"没有悬挂"，正是前言反复禁止的形态。
    现在读失败一律登记，调用方在 `--gate`/`--strict-docs` 下据此 fail-closed（本轮不作数），
    不再让它伪装成"扫过且干净"。
    """
    if reader is None:
        reader = _default_reader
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
            text = reader(path)
        except OSError as exc:
            if read_failures is not None:
                read_failures.append(f"{rel_from_root}（{type(exc).__name__}）")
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


def allow_staleness(allow: dict, doc_targets: set[str]) -> list[str]:
    """定性表里本轮不再被报出的条目（= 可退役）。

    抽成纯函数由**判定与自检共用**：两份实现必漂（前言 ㉘），而第一版把这段写在
    `main()` 里，自检只能自己重算一遍差集 ⇒ 删掉 `main()` 里那句比较，自检照样绿
    （反脆弱腿不承重，b89 那条同一课）。
    """
    return sorted(k for k in allow if k not in doc_targets)


def stale_cause(exists: bool, ignored) -> str:
    """一条"本轮没被报出"的定性条目，它为什么没被报出——只有两种成因支持删条目。

    `ignored-artifact` 的"不悬挂"**只在这台机器上成立**（本地构建产物、未提交），换一棵干净
    克隆或 CI 的工作树，路径立刻重新悬挂 ⇒ 条目必须在册。把这一档和"引用已订正"合成一句
    "须删条目"，等于让人按本机状态去永久改掉一个跨机器成立的判据（前言 ④ 判据不得与环境耦合；
    ㉘ 撤销也是会坏的动作）。本批立项实测：`stepby-vue/dist/perf-budget-report.json` 之所以
    本轮没被报出，只是电池里 `perf-budget` 刚在那一刻写出了那份被忽略的报告。
    """
    if not exists:
        return "absent"
    if ignored is None:
        return "unknown"
    return "ignored-artifact" if ignored else "tracked"


def stale_split(cause_of: dict) -> tuple:
    """按成因分三堆：可退役 / 必须在册 / 证不了（一律不动作）。

    方向刻意取"宁可少给一条退役建议"：退役是可执行的提示，误给的代价是把一条跨机器成立的
    定性条目删掉，下一轮在干净树上变成未定性悬挂 ⇒ 红，而且那条理由再也找不回来。
    """
    retirable = sorted(t for t, c in cause_of.items() if c in ("absent", "tracked"))
    keep = sorted(t for t, c in cause_of.items() if c == "ignored-artifact")
    unknown = sorted(t for t, c in cause_of.items() if c == "unknown")
    return retirable, keep, unknown


def probe_path_state(root: str, target: str, run=subprocess.run) -> tuple:
    """(存在?, 被 git 忽略? | None)。探针**可注入**（与 `build-freshness` 的监听者归因同一条
    纪律：自检不得依赖宿主机的 git，否则"这台机器没装 git"会被读成"所有目标都没被忽略"，
    而那是支持删条目的一档）。

    三个细节各自有理由：**submodule 的路径必须向所属仓问**（父仓直接 rc=128 拒绝，前言 74(c)
    实测把那次 128 读成"嵌套仓没被判忽略"并据此写下过一句错的"实测"）；**git 不可用 / rc>1 一律
    None**（"取不到忽略状态"不得读成"没被忽略"，与 `NaN > 容差` 恒 false 同族）；**不存在即短路，
    一次 git 都不问**（先问再判会把"目录不是仓"的 128 混进判断面，多一个永远说不清的第三态）。
    """
    parts = target.split("/")
    if not os.path.exists(os.path.join(root, *parts)):
        return False, None
    if len(parts) > 1 and os.path.isdir(os.path.join(root, parts[0], ".git")):
        repo, rel = os.path.join(root, parts[0]), "/".join(parts[1:])
    else:
        repo, rel = root, target
    try:
        r = run(["git", "-C", repo, "check-ignore", "--", rel],
                capture_output=True, text=True, timeout=20)
    except Exception:
        return True, None
    if r.returncode == 0:
        return True, True   # 命中忽略规则
    if r.returncode == 1:
        return True, False  # 确实没被忽略
    return True, None       # rc>1 / git 缺失：证不了



def selftest() -> int:
    """判据自身的双向自检：每条"必须报"都配一条"必须不报"，每条恒不报的形状都要有正控。

    条数由本函数自己打印（前言 ⑬/⑮：写死在文档里的条数一旦加用例不改常量，文档从那一刻
    起就是错的且错得安静）。
    """
    import tempfile

    global DOC_PREFIXES

    fails: list[str] = []
    groups = 0

    def expect(needle: str, text: str, label: str) -> None:
        nonlocal groups
        groups += 1
        if needle not in text:
            fails.append(f"{label}：期望文案里出现 `{needle}`，实际：{text[:200]}")

    def forbid(needle: str, text: str, label: str) -> None:
        nonlocal groups
        groups += 1
        if needle in text:
            fails.append(f"{label}：不该出现 `{needle}`，实际：{text[:200]}")

    # ① 真实树正控：本仓的采集面当前必须干净（"没缺陷"这件事也要有能成功的用例，⑥）
    problems, registered = prefix_health(REPO)
    groups += 1
    if problems:
        fails.append(f"真实树前置对账必须 0 条，实际 {len(problems)}：{problems[0]}")

    # ①b b694 清理克隆回归：只有已跟踪的顶层 DOC_PREFIXES 的目录（CI fresh checkout）
    # 不得因本机才有的运行产物目录（tests/backups/.screenshots）报「登记未命中」；
    # 再有这些本地产物目录时也必须被根层 SKIP 静默识别，不得报「未定性」。
    with tempfile.TemporaryDirectory() as td_clean:
        for p in DOC_PREFIXES:
            os.makedirs(os.path.join(td_clean, p), exist_ok=True)
        clean_problems, _ = prefix_health(td_clean)
        groups += 1
        if clean_problems:
            fails.append(f"清理克隆（仅已跟踪前缀）对账必须 0 条，实际 {len(clean_problems)}：{clean_problems[0]}")
        for local_only in (".screenshots", "backups", "tests"):
            os.makedirs(os.path.join(td_clean, local_only), exist_ok=True)
        local_problems, _ = prefix_health(td_clean)
        groups += 1
        if local_problems:
            fails.append(f"本机才有的产物目录不得报未定性/登记未命中，实际 {len(local_problems)}：{local_problems[0]}")

    # ② 死前缀必须点名（这就是 `.vscode/` 此前的形状）
    saved = tuple(DOC_PREFIXES)
    try:
        DOC_PREFIXES = saved + (".vscode",)
        txt = "; ".join(prefix_health(REPO)[0])
        expect("死前缀", txt, "死前缀必须点名")
    finally:
        DOC_PREFIXES = saved

    # ③ 新出现的顶层目录没定性必须点名（`tests/` 此前就是这种"没人决定过"的状态）
    with tempfile.TemporaryDirectory() as td:
        for p in saved:
            os.makedirs(os.path.join(td, p), exist_ok=True)
        os.makedirs(os.path.join(td, "notes"), exist_ok=True)
        txt = "; ".join(prefix_health(td)[0])
        expect("未定性", txt, "未定性的新顶层目录必须点名")
        # ④ 登记了理由 ⇒ 同一目录不再点名（排除通道真的生效，不是只打提示）
        saved_ex = dict(PREFIX_EXCLUSIONS)
        try:
            PREFIX_EXCLUSIONS["notes"] = "这一批刚建的临时目录，内容尚未定型，理由足够长可自足"
            txt2 = "; ".join(prefix_health(td)[0])
            groups += 1
            if "未定性" in txt2:
                fails.append(f"带理由的登记必须让该目录退出未定性，实际：{txt2[:200]}")
            # ⑤ 理由不自足必须点名（登记表逐条自足的同一把尺，㉘）
            PREFIX_EXCLUSIONS["notes"] = "同上"
            txt3 = "; ".join(prefix_health(td)[0])
            expect("理由不自足", txt3, "跨条目指代的理由必须点名")
            # ⑥ 登记了但目录不存在 ⇒ 报撤销（未命中的豁免不得静默留在表里）
            PREFIX_EXCLUSIONS["gone_dir"] = "这条登记指向的目录本轮不存在，理由写得足够长"
            txt4 = "; ".join(prefix_health(td)[0])
            expect("登记未命中", txt4, "失效的排除登记必须报撤销")
        finally:
            PREFIX_EXCLUSIONS.clear()
            PREFIX_EXCLUSIONS.update(saved_ex)

    # ⑦ 采集正则的截断回归：`x.json` 不得被读成 `x.js`（这是本模块实测过的假阳性成因）
    hit = [m.group(1) for m in RE_REPO_PATH.finditer("见 scripts/tenant-audit-allow.json 说明")]
    groups += 1
    if hit != ["scripts/tenant-audit-allow.json"]:
        fails.append(f"长扩展名必须整串命中，实际 {hit}")
    # ⑧ 没登记进采集面的顶层名字不得进面（否则 ④ 的"排除"是空话）
    groups += 1
    if list(RE_REPO_PATH.finditer("node tests/e2e/main.mjs 这条路径")):
        fails.append("未在册的顶层目录名不得进文档采集面（排除通道必须真的生效）")

    # ⑨⑩ 代码级悬挂的刀口：真缺失必报、存在的不报、裸包名不报、注释行不报
    with tempfile.TemporaryDirectory() as td:
        io.open(os.path.join(td, "app.mjs"), "w", encoding="utf-8").write(
            "import { x } from './missing_thing.json';\n"
            "import { y } from './present_thing.json';\n"
            "import 'element-plus/theme-chalk/el-overlay.css';\n"
            "// import { z } from './commented_out.json';\n"
        )
        io.open(os.path.join(td, "present_thing.json"), "w", encoding="utf-8").write("{}")
        code, _doc, _ext, _amb = dangling_refs(td)
        targets = {c["target"] for c in code}
        groups += 1
        if "./missing_thing.json" not in targets:
            fails.append(f"真缺失的 import 必须被点名，实际 {sorted(targets)}")
        for quiet in ("./present_thing.json", "element-plus/theme-chalk/el-overlay.css",
                      "./commented_out.json"):
            groups += 1
            if quiet in targets:
                fails.append(f"`{quiet}` 不得算悬挂（存在/裸包名/注释行三种形状）")

    # ⑬ b185 fail-open 回归：读失败必须被登记（不得静默折叠成"扫过且无悬挂"）。
    # 用注入的 reader 精确制造 OSError，避免依赖本机文件权限（Windows 上不可靠）。
    with tempfile.TemporaryDirectory() as td:
        io.open(os.path.join(td, "a.mjs"), "w", encoding="utf-8").write("import './gone.json';\n")
        io.open(os.path.join(td, "b.mjs"), "w", encoding="utf-8").write("import './gone2.json';\n")

        def _boom(path: str) -> str:
            if path.endswith("a.mjs"):
                raise OSError("simulated unreadable")
            return _default_reader(path)

        # 全部可读：失败清单为空，悬挂照常点名（正控）
        clean: list[str] = []
        code_ok, *_ = dangling_refs(td, read_failures=clean)
        groups += 1
        if clean or not any(c["target"] == "./gone.json" for c in code_ok):
            fails.append(f"可读文件的悬挂必须照常点名且失败清单为空（实际失败={clean}）")
        # a.mjs 读失败：必须登记，且不得因为它漏报而被当成"无悬挂的干净文件"
        failed: list[str] = []
        code_bad, *_ = dangling_refs(td, reader=_boom, read_failures=failed)
        groups += 1
        if not any("a.mjs" in f for f in failed):
            fails.append(f"读失败的文件必须登记进 read_failures（实际={failed}）")
        groups += 1
        if any(c["file"].endswith("a.mjs") for c in code_bad):
            fails.append("读失败的文件不该产出悬挂结论（本轮对它不作数）")
        # b.mjs 仍可读 ⇒ 它的悬挂必须照常出现（读失败不得连坐其它文件）
        groups += 1
        if not any(c["target"] == "./gone2.json" for c in code_bad):
            fails.append("读失败不得连坐：其它可读文件的悬挂仍须点名")

    # ⑪⑫ 陈旧条目比较式（与 main 共用同一实现）：删一条必须进 stale，命中一条必须不进
    saved_targets = {"scripts/a.py", "docs/b.md"}
    groups += 1
    if allow_staleness({"scripts/a.py": {}, "docs/gone.md": {}}, saved_targets) != ["docs/gone.md"]:
        fails.append("本轮没出现的登记必须进退役清单")
    groups += 1
    if allow_staleness({"scripts/a.py": {}}, saved_targets):
        fails.append("本轮仍被报出的登记不得进退役清单（否则真在用的条目会被当成废条目删掉）")

    # ⑬–⑱ 陈旧条目的**成因分档**（本批立项：`stepby-vue/dist/perf-budget-report.json` 本轮
    # 没被报出，只是因为电池里 `perf-budget` 刚写出那份**被 git 忽略**的本机报告；旧文案把
    # 这一档与"引用已订正"合成一句"须删条目" ⇒ 照做会让干净克隆当场多出一条未定性悬挂，
    # 而那条定性理由已被删掉、找不回来）。方向一律取"宁可少给一条退役建议"。
    for name, got, want in (
        ("路径不存在 ⇒ 可退役", stale_cause(False, None), "absent"),
        ("存在且被跟踪 ⇒ 可退役", stale_cause(True, False), "tracked"),
        ("存在但被 git 忽略 ⇒ 必须在册", stale_cause(True, True), "ignored-artifact"),
        ("忽略状态取不到 ⇒ 证不了（不得读成没忽略）", stale_cause(True, None), "unknown"),
    ):
        groups += 1
        if got != want:
            fails.append(f"{name}：期望 {want}，实际 {got}")
    # 夹具**经 stale_cause 产出**而不是手抄成因串：main() 喂给 stale_split 的就是前者的返回值，
    # 手抄等于只测了分档自己，"成因判错 ⇒ 分档跟着错"这条链上没有载体（㉓ 的同一条纪律）。
    mixed = {t: stale_cause(*st) for t, st in (
        ("a.md", (False, None)), ("b.md", (True, False)),
        ("c.md", (True, True)), ("d.md", (True, None)))}
    groups += 1
    if stale_split(mixed) != (["a.md", "b.md"], ["c.md"], ["d.md"]):
        fails.append(f"三堆必须各自只对对应成因，实际 {stale_split(mixed)}")
    groups += 1
    if stale_split({}) != ([], [], []):
        fails.append("空输入 ⇒ 三堆都空（不得凭空造出一条退役建议）")
    # 接线反查：分档必须真被 main() 消费（正向锚点取"调用点形状"，def 行带类型注解，
    # 结构上不可能与它混淆——㉔ 那条"锚点不得由判据自己的字面量供给"在这里的用法：
    # 锚点串**拼出来**，否则这一行自己就会被自己数到（首跑实测计数 2、红在锚点自己身上）。
    groups += 1
    _needle = "stale_split" + "(cause_of)"
    _here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recovery_gap.py")
    _code_lines = [l for l in io.open(_here, encoding="utf-8").read().splitlines()
                   if not l.lstrip().startswith("#")]
    _hits = sum(1 for l in _code_lines if _needle in l)
    if _hits != 1:
        fails.append(f"main() 里按成因分档的调用点必须恰一处（实际 {_hits}）⇒ 分档算了没人用")

    # ⑲–㉕ 探测通道**本体**（探针注入 ⇒ 不依赖宿主机的 git；前言 70(e) 那条"第四种结局必须有
    # 自己的输入"在这里的用法：`unknown` 与 `tracked` 的**动作完全相反**（后者可退役、前者一律不动），
    # 没有这几条输入，"这台机器读不出忽略状态"就会被静默读成"没被忽略"⇒ 支持删条目）。
    class _Res:
        def __init__(self, rc):
            self.returncode = rc

    with tempfile.TemporaryDirectory() as td:
        io.open(os.path.join(td, "gen.txt"), "w", encoding="utf-8").write("{}")
        os.makedirs(os.path.join(td, "nested", ".git"), exist_ok=True)
        io.open(os.path.join(td, "nested", "artifact.txt"), "w", encoding="utf-8").write("{}")
        asked = []

        def _run_rc(rc):
            def _f(cmd, **_kw):
                asked.append(cmd)
                return _Res(rc)
            return _f

        def _run_boom(cmd, **_kw):
            asked.append(cmd)
            raise OSError("git 不在 PATH 上")

        probes = [
            ("存在 + rc=0 ⇒ 判为被忽略", ("gen.txt", _run_rc(0)), (True, True)),
            ("存在 + rc=1 ⇒ 判为没被忽略", ("gen.txt", _run_rc(1)), (True, False)),
            ("存在 + rc=128 ⇒ 证不了", ("gen.txt", _run_rc(128)), (True, None)),
            ("git 抛错 ⇒ 证不了（不得读成没被忽略）", ("gen.txt", _run_boom), (True, None)),
            ("路径不存在 ⇒ 短路成 (False, None)", ("absent.txt", _run_rc(0)), (False, None)),
            ("嵌套仓形状 ⇒ 状态照常取到", ("nested/artifact.txt", _run_rc(0)), (True, True)),
        ]
        for name, (target, runner), want in probes:
            groups += 1
            got = probe_path_state(td, target, runner)
            if got != want:
                fails.append(f"{name}：期望 {want}，实际 {got}")
        # 短路那条**一次 git 都不问**（先问再判会把"目录不是仓"的 128 混进判断面）
        groups += 1
        asked.clear()
        probe_path_state(td, "absent.txt", _run_rc(0))
        if asked:
            fails.append(f"不存在的路径仍去问了 git（{len(asked)} 次）⇒ 多一个说不清的第三态")
        # 向**所属仓**问（74(c) 的那枚 128 就是这么来的）：只断 -C 落点与相对段
        groups += 1
        asked.clear()
        probe_path_state(td, "nested/artifact.txt", _run_rc(0))
        _cmd = asked[-1] if asked else []
        if _cmd[:4] != ["git", "-C", os.path.join(td, "nested"), "check-ignore"] or _cmd[-1] != "artifact.txt":
            fails.append(f"嵌套仓路径没有向所属仓问（实际 {_cmd[1:]}）⇒ 父仓会直接 rc=128")
        # 端到端一条：被忽略的本机产物**不得**进退役清单（这一条才是本批立项的事故形状）
        groups += 1
        _cause = stale_cause(*probe_path_state(td, "gen.txt", _run_rc(0)))
        if stale_split({"gen.txt": _cause})[0]:
            fails.append(f"被忽略的本机产物进了可退役清单（成因 {_cause}）⇒ 干净克隆上立刻重新悬挂")

    print(f"SYNTH_{'FAIL' if fails else 'OK'} {groups} 组双向"
          + ("".join(f"\n  ✘ {f}" for f in fails)))
    return 1 if fails else 0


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
    ap.add_argument("--selftest", action="store_true",
                    help="跑判据自身的双向自检（不读工作树，故无需任何前置条件）")
    args = ap.parse_args()

    # 自检**排在一切副作用之前**（前言 ⑮：入口必须先校参数再动手；这里更要紧的是
    # 自检不依赖 --merged，传错的 merged 不得让自检去扫一棵无关的树）。
    if args.selftest:
        return selftest()

    merged = args.merged
    print("=" * 78)
    # **口径闸排在内容闸之前**（前言 ⑨）：前缀表本身坏了时，下面所有"悬挂/已定性"的
    # 计数都不可信——拿一张写着死前缀的表去宣布"未定性 0"，等于宣布一个不存在的覆盖面干净。
    health, registered_exclusions = prefix_health(merged)
    on_this_tree = os.path.normpath(merged) == os.path.normpath(REPO)
    print("0) 采集面前置对账（在册的必须真实存在 / 真实存在的必须定性）")
    for h in health:
        print(f"     - {'✘' if on_this_tree else 'ℹ'} {h}")
    if not health:
        print(f"     ✔ 文档采集前缀 {len(DOC_PREFIXES)} 支全部真实存在；"
              f"排除表 {len(registered_exclusions)} 条全部仍命中")
    print(f"     采集前缀：{'、'.join(DOC_PREFIXES)}")
    print("A) 基线覆盖（git HEAD 有、merged 无 = 纯损失）")

    total_a = 0
    for sub, clone in (("stepby-axum", args.axum_clone), ("stepby-vue", args.vue_clone)):
        miss = baseline_missing(merged, sub, clone)
        total_a += len(miss)
        print(f"  {sub:<12} 缺失 {len(miss)}")
        for m in miss[: args.show]:
            print(f"     - {m}")

    print("B) 引用悬挂（树里有人引用这个路径，但文件不在）")
    read_failures: list[str] = []
    code, doc, ext, amb = dangling_refs(merged, read_failures=read_failures)
    if read_failures:
        print(f"  ⛔ {len(read_failures)} 份文件读不出来，本轮对它们的悬挂判定不作数"
              f"（不得折叠成'没有悬挂'）：{', '.join(read_failures[:8])}")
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
    stale = allow_staleness(allow, {d["target"] for d in doc})
    retire_ok, keep_in_place, unproven = [], [], []
    print(f"  文档/命令级悬挂 {len(doc)} 个不同路径"
          f"（已定性 {len(doc) - len(unadjudicated)} / 未定性 {len(unadjudicated)}）")
    for d in doc[: args.show]:
        v = allow.get(d["target"])
        tag = ("✔ " + v.get("verdict", "?")) if v else "✘ 未定性"
        print(f"     - [{tag:<22}] {d['target']}  （{'、'.join(d['refs'])}）")
    if len(doc) > args.show:
        print(f"     … 其余 {len(doc) - args.show} 条用 --show 放大")
    if stale:
        cause_of = {t: stale_cause(*probe_path_state(merged, t)) for t in stale}
        retire_ok, keep_in_place, unproven = stale_split(cause_of)
        if retire_ok:
            print(f"  ⚠️ 定性表里 {len(retire_ok)} 条本轮没被报出，且成因支持退役（路径确实不存在，"
                  f"或已被跟踪的目标补齐了），可删条目：{', '.join(retire_ok[:6])}")
        if keep_in_place:
            print(f"  ⛔ 定性表里 {len(keep_in_place)} 条本轮没被报出，**只是因为本机存在被 git 忽略的"
                  f"产物** ⇒ 条目必须在册，不得退役（干净克隆上它立刻重新悬挂）："
                  f"{', '.join(keep_in_place[:6])}")
        if unproven:
            print(f"  ❓ {len(unproven)} 条取不到忽略状态（git 不可用 / 不属于本机）⇒ 不得据此删条目："
                  f"{', '.join(unproven[:6])}")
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
    if (args.gate or args.strict_docs) and health and on_this_tree:
        blockers.append(f"采集面前置对账 {len(health)} 条未清（口径坏了 ⇒ 下面所有计数都不作数）")
    if (args.gate or args.strict_docs) and read_failures:
        blockers.append(f"文件读不出来 {len(read_failures)} 份（本轮判定不作数，不得折叠成'没有悬挂'）")
    if args.gate and (total_a or code):

        blockers.append(f"基线缺失 {total_a} / 代码级悬挂 {len(code)}（--gate）")
    if args.strict_docs and unadjudicated:
        blockers.append(f"文档级悬挂未定性 {len(unadjudicated)} 条（--strict-docs）")
    observations = []
    if not args.gate and (total_a or code):
        observations.append("A/B 两类本次未判（未加 --gate）")
    if args.gate and stale:
        observations.append(f"定性表里 {len(stale)} 条本轮没出现"
                            f"（可退役 {len(retire_ok)} / 本机产物必须在册 {len(keep_in_place)}"
                            f" / 证不了 {len(unproven)}）")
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
        from lib.stdio_utf8 import setup_stdio
        setup_stdio()
    except Exception:
        pass
    raise SystemExit(main())
