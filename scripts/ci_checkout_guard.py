#!/usr/bin/env python3
"""CI workflow 子仓 checkout 完整性守卫（b261）。

## 立的案

`.github/workflows/ci.yml` 的 `doc-gates` job 直接跑
`placeholder_flag_scan.py` / `config_parity_scan.py` / `pg_placeholder_scan.py` /
`seed_diff.py`，四把脚本都硬依赖 `stepby-axum/` 源码，但该 job 只 checkout 了根仓 +
`stepby-vue` —— 根仓 gitlink 是空壳（无 .gitmodules），子仓源码必须显式 checkout。
结果：根仓一旦推送到远端触发 CI，这四步恒 FATAL/EXIT=2。其余 job 都有显式
`path: stepby-axum` checkout，唯独此 job 漏了。

## 判据

1. L1 本体：解析 ci.yml 的每个 job，收集其 steps 中 `actions/checkout` 的 `path` 值集合，
   再扫描该 job 所有 `run:` 块里 `stepby-<repo>/` 形式的路径引用；若引用了 `stepby-x/`
   却没有对应 `path: stepby-x` 的 checkout（且不是 checkout step 自身的 with 块），判红。
2. L2 合成双向：构造"引用了 axum 但无 checkout"的坏 job 必须被抓；构造"有 checkout"
   或"未引用子仓"的好 job 不得误报。
3. L3 采集面自证：真树至少 8 个 job（少的个数说明 YAML 解析坏了，不能判绿）。
4. L4（b287）working-directory 层级错位：某 checkout 被放进子目录 `path: X/...`、
   run 的 `working-directory: X`，而 run 又以顶层裸路径 `stepby-<repo>/...` 引用
   checkout 在根部的子仓 ⇒ 实际解析到 `X/stepby-<repo>`（空 gitlink），CI 恒红。
   合成正控覆盖修复前（须抓）/ 修复后（须绿）两态。
5. L5（b295）零容忍静态本体接线：b89 曾以"CI 里没有输入"为由把读 crate 源码的
   `iflet`/`rusthyg`/`hygqualified` 本体只挂本地电池、CI 只跑 selftest 合成夹具。
   b261 已给 doc-gates job 加 axum checkout，三把脚本默认 ROOT 相对自身定位
   （`_HERE.parent/stepby-axum`），CI 中 crate 在场、零外部依赖——旧理由失效后
   这三把零容忍门禁在 CI 全程缺席（CI 绿但真实 crate 一个文件没扫）。L5 要求
   ci.yml 的 run 块出现这三把本体的**非 selftest**调用；合成双向自检覆盖
   "缺任一本体须红 / 三把齐全不误报"。
6. L11（b694）checkout 顺序：同一 job 内根仓 checkout（无 path）必须先于任何带 path 的
   子仓 checkout——actions/checkout 默认 clean 会把先检出的子仓目录清空（compose-config
   首跑原形）。合成双向自检覆盖"先子后根须红 / 根在前须绿"。

用法：
    python scripts/ci_checkout_guard.py             # 本体（真树 ci.yml）
    python scripts/ci_checkout_guard.py --selftest  # 合成双向自检
"""
from __future__ import annotations

import argparse
import posixpath
import re
import sys
from pathlib import Path

# 本脚本会打印中文判据输出（见下方 main/selftest 的 print）——GBK 控制台上
# 若不先切 UTF-8，第一条中文 print 就抛 UnicodeEncodeError，判据没跑先崩。
# 与 scripts/ 其余判据脚本同口径（py_console_discipline 守护）。
if hasattr(sys.stdout, "reconfigure"):
    from lib.stdio_utf8 import setup_stdio
    setup_stdio()

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"

# 只认 checkout step 的 with.path；run 块里出现 `${{ }}` 表达式的行跳过（非静态路径）
CHECKOUT_RE = re.compile(r"uses:\s*actions/checkout@")
PATH_RE = re.compile(r"^\s*path:\s*([A-Za-z0-9_./-]+)\s*$", re.M)
# 引用子仓：stepby-axum/src、working-directory: stepby-axum、cd stepby-vue、"../stepby-vue" 等。
# b275 AI-2：旧判据强制尾随 `/` 且只扫 run: 块 ⇒ `working-directory: stepby-axum`
# （无斜杠、defaults/step 级）、run 内 `cd stepby-axum` 三种真实形态全部逃逸。
# 放宽为"词边界 + 可选尾斜杠"，采集面扩到整个 job body（声明/注释另行排除）。
SUBREPO_REF_RE = re.compile(r"(?<![A-Za-z0-9_-])(stepby-[a-z0-9_-]+)(?![A-Za-z0-9_-])")
# checkout step 的 repository/path 声明行（含 `${{ }}` 表达式）不算"引用"——它们正是
# checkout 本身，若也算引用会自证成"引用了却没 checkout"的假红。
CHECKOUT_DECL_RE = re.compile(
    r"^\s*(?:repository|path|ref|uses|with):|^\s*-\s*(?:name|uses):|^\s*#|^\s*workspaces:|^\s*cache-dependency-path:"
)


def _block_lines(text: str, indent: int) -> list[str]:
    """取指定缩进层级的行（简易 YAML 结构扫描，只用于本判据固定的两层 job/steps）。"""
    out = []
    for line in text.splitlines():
        spaces = len(line) - len(line.lstrip(" "))
        if spaces == indent:
            out.append(line)
    return out


def scan_workflow(text: str) -> list[str]:
    """返回 findings（空 = 通过）。"""
    problems: list[str] = []
    # job 名行：恰好两个空格缩进且形如 `name:` 且值以冒号结束的映射键
    job_starts = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^  [A-Za-z0-9_-]+:\s*$", line):
            job_starts.append((i, line.strip().rstrip(":")))
    for idx, (start, job) in enumerate(job_starts):
        end = job_starts[idx + 1][0] if idx + 1 < len(job_starts) else len(lines)
        body = "\n".join(lines[start:end])

        # checkout path 集合：每个 uses: actions/checkout@ 的 step 块里找 path:
        checkout_paths: set[str] = set()
        checkout_positions = [m.start() for m in CHECKOUT_RE.finditer(body)]
        ordered_checkouts: list[tuple[str, str]] = []
        for pos in checkout_positions:
            # 从该 uses 行往后找同 step（下一个 `      - name:` 之前）的 path:
            tail = body[pos:]
            stop = tail.find("\n      - name:")
            step_text = tail if stop < 0 else tail[:stop]
            m = PATH_RE.search(step_text)
            if m:
                checkout_paths.add(m.group(1).strip("/"))
                ordered_checkouts.append(("sub", m.group(1).strip("/")))
            elif re.search(r"^\s*path:\s*\S+", step_text, re.M):
                # 动态 path（`path: ${{ matrix.path }}`）：静态判不出落点，按子仓保守处理
                ordered_checkouts.append(("sub", "<dynamic>"))
            else:
                ordered_checkouts.append(("root", ""))

        # L11（b694，E1 远端 CI 首跑实证）：checkout 顺序——根仓 checkout（无 path）必须先于
        # 任何带 path 的子仓 checkout。actions/checkout 默认 clean:true 会 `git clean -ffdx`
        # 清工作区：先检子仓到 stepby-x/、再 checkout 根仓到 $GITHUB_WORKSPACE，后者的 clean
        # 会把刚检出的 stepby-x/ 内容整个清掉（gitlink 目录只剩空壳），后续步骤恒报
        # `stepby-axum/docker-compose.yml: no such file or directory`（compose-config 首跑原形）。
        seen_sub: str | None = None
        for kind, p in ordered_checkouts:
            if kind == "sub" and seen_sub is None:
                seen_sub = p
            elif kind == "root" and seen_sub is not None:
                problems.append(
                    f"job '{job}' 的 checkout 顺序错位（L11）：先检出子仓 `{seen_sub}` 后又 checkout "
                    f"根仓（无 path）——actions/checkout 默认 clean 会把先检出的子仓目录清空；根仓必须排最前"
                )
                break

        # b275 AI-2：采集面从"run: | 块"扩到整个 job body。
        # 需纳入的三种真实形态：
        #   - `working-directory: stepby-axum`（defaults/step 级，无尾斜杠）
        #   - run 内 `cd stepby-axum` / `git -C ../stepby-vue`（无尾斜杠）
        #   - run 内 `stepby-axum/src/...`（原已覆盖）
        # 排除 checkout step 自身的声明行（repository/path/uses/with/- name 等）、
        # 注释行、workspaces/cache-dependency-path（它们是路径提示，不是源码引用）。
        # 逐个 checkout step 的 with 块要整体排除——否则 `repository: stepbylabs/stepby-axum`
        # 会被当作"引用了 axum"而该 checkout 的 path 可能是 ${{ }} 动态值，造成假红。
        refs: set[str] = set()
        in_checkout_with = False
        checkout_with_indent = 0
        in_strategy = False
        strategy_indent = 0
        for line in body.splitlines():
            stripped = line.strip()
            indent = len(line) - len(line.lstrip(" "))
            # strategy.matrix.include 里的 `working-directory: stepby-axum` 是**矩阵取值**，
            # 与同条目的 `path: stepby-axum` 配对，真正 checkout 走 `path: ${{ matrix.path }}`
            # 动态值。整段 strategy 块是声明而非源码引用，跳过以免假红（security job 实证）。
            if re.match(r"strategy:\s*$", stripped) and indent <= 4:
                in_strategy = True
                strategy_indent = indent
                continue
            if in_strategy:
                if stripped and indent <= strategy_indent:
                    in_strategy = False
                else:
                    continue
            # 进入/退出 checkout step 的 with 块：从 `uses: actions/checkout@` 起到下一个
            # 同层（或更浅）step 的 `- ` 之前，整段声明都不计入"源码引用"。
            if CHECKOUT_RE.search(stripped):
                in_checkout_with = True
                checkout_with_indent = indent
                continue
            if in_checkout_with:
                if stripped.startswith("- ") and indent <= checkout_with_indent + 2:
                    in_checkout_with = False
                else:
                    continue
            if not stripped or stripped.startswith("#"):
                continue
            # 跳过纯声明行（含 checkout repository/path 与缓存路径提示）
            if CHECKOUT_DECL_RE.match(line):
                continue
            # b669：prepare job 用 `git ls-tree HEAD -- stepby-axum` 读根仓 gitlink 指针名，
            # 只是读 git 树对象（不需要子仓 checkout）；不是源码引用，排除否则 L1 假红。
            if "git ls-tree" in stripped:
                continue
            # 仅打印不执行的 echo 行不构成源码引用（与 L5/L6 的 echo 伪接线同口径）
            if stripped.startswith("echo "):
                continue
            refs.update(SUBREPO_REF_RE.findall(stripped))

        for repo in sorted(refs):
            if repo not in checkout_paths:
                problems.append(f"job '{job}' 引用了 `{repo}`（working-directory/run/cd），但无 `path: {repo}` 的 checkout step")

        # L4（b287）：working-directory 层级错位。若 job 把某个 checkout 放进子目录
        # `path: X`（如 `root`），并把 run 的 `working-directory: X` 设成该目录，而 run
        # 又以**顶层裸路径** `stepby-<repo>/...` 引用另一个 checkout 在根部
        # （`path: stepby-<repo>`）的子仓，则该裸路径在 X 下解析成 `X/stepby-<repo>/...`，
        # 那是个空 gitlink（子仓实际在 $GITHUB_WORKSPACE/stepby-<repo>）⇒ docker compose/
        # 脚本恒 FATAL。判据只认"wd 本身是 checkout path + 另一个根部子仓 checkout 存在 +
        # run 出现该子仓的裸 `repo/` 引用"三者同时成立，避免误伤 wd 内部的合法命令。
        workdirs = {
            m.group(1).strip().strip("/")
            for m in re.finditer(r"^\s*working-directory:\s*([A-Za-z0-9_./${} -]+?)\s*$", body, re.M)
        }
        workdirs = {w for w in workdirs if w and "${" not in w and w != "."}
        for wd in workdirs:
            if wd not in checkout_paths:
                continue  # wd 不是 checkout 目录，无法构成"在 checkout 目录里裸引用另一根部子仓"
            for repo in refs:
                if repo == wd or repo not in checkout_paths:
                    continue  # wd 自身贡献的 ref / 非 checkout 子仓
                if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(repo)}/", body):
                    problems.append(
                        f"job '{job}' 的 `working-directory: {wd}` 指向 checkout 目录 {wd}，"
                        f"但 run 以顶层裸路径 `{repo}/...` 引用 checkout 在根部的 `{repo}` "
                        f"⇒ 解析到 {wd}/{repo}（空 gitlink），CI 恒红"
                    )
                    break
    return problems


# L5（b295 立、b312 扩到四把、b331 扩到六把含两把 CI 结构守卫自身）：必须在 CI run 块出现本体的零容忍静态门禁。
# 每项 = (脚本相对仓库路径, 本体调用必须含的额外参数, 门禁名, 参数互斥说明)。
# 用"脚本路径 + 参数"而非仅脚本名，是为了区分 `--selftest`（合成夹具）与本体；
# 三把 Rust 门禁默认 ROOT = `_HERE.parent/stepby-axum`，b261 后 doc-gates job 已 checkout
# axum 到该路径，故本体可在 CI 直跑；probe 门禁读已 checkout 的 helm/rollback 文件。
# b312：extra=() 的裸本体要求脚本后无其它 flag，防止被同脚本 --gate-qualified 冒充。
CI_REQUIRED_BODIES = (
    ("scripts/iflet_ok_scan.py", (), "iflet", "Err 静默折叠站点必须为 0"),
    ("scripts/rust_hygiene_scan.py", (), "rusthyg", "open 形状全树零命中"),
    ("scripts/rust_hygiene_scan.py", ("--gate-qualified",), "hygqualified", "已定性豁免表仍活着"),
    # b312：probe 零容忍门禁（b278 立）本体此前 CI 全程缺席——只跑 selftest、四个输入
    # 文件一个不扫。输入（deployment.yaml/public.rs/health.rs/rollback.sh）在 doc-gates
    # 的 root checkout 全部在场，与另三把同口径，补本体接线。
    ("scripts/probe_path_audit.py", (), "probe", "readiness=/ready、rollback 默认端点=/ready"),
    # b331（L6）：CI 结构守卫自己必须也在 CI 跑——否则改坏 ci.yml（删子仓 checkout、
    # 去掉 cargo --locked）的 PR 在这两把门禁缺席时 CI 自身全绿合并。守住别人、
    # 没人守它，是前言⑮「写了没接线=没写」的自指盲区。两把本体接线后，CI 删任一步
    # 都会被本 L6 检出（合成双向见 selftest 的 b331 夹具）。
    (
        "scripts/ci_checkout_guard.py",
        (),
        "cicheckout",
        "子仓 checkout 配对 + 零容忍本体接线",
    ),
    ("scripts/ci_lockfile_guard.py", (), "cilock", "受管 cargo 命令带 --locked"),
)


def scan_gate_bodies(text: str) -> list[str]:
    """L5：六把零容忍静态本体必须在 ci.yml 的 run 块以非 selftest 形态出现。

    只收集 `run:` 触发的命令行（含 `run: |` 多行块），跳过注释与 checkout 声明；
    每行去掉引号后按 token 判定：脚本路径命中且不含 `--selftest`、且本体专属参数
    （如 `--gate-qualified`）齐全才算"本体接线存在"。
    """
    problems: list[str] = []
    lines = text.splitlines()
    run_lines: list[str] = []
    in_run_block = False
    run_indent = 0
    for line in lines:
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))
        m = re.match(r"^run:\s*(.*)$", stripped)
        if m:
            inline = m.group(1).strip()
            if inline in ("|", ">", "|-", ">-"):
                in_run_block = True
                run_indent = indent
                continue
            # b334：docstring 承诺"跳过注释"，但旧实现把 `run: # ...` 也收进了 run_lines，
            # 于是把六把本体全部注释掉仍能假绿（gate 判据形同没写）。与 scan_workflow
            # 的注释过滤口径对齐：以 # 开头的行不是命令。
            # b335：echo 行同样不是命令——`echo "python scripts/xxx"` 只打印不执行，
            # 子串判据却会认成"本体已接线"（与 ci_lockfile_guard 的 echo 过滤口径对齐）。
            if inline and not inline.startswith("#") and not inline.startswith("echo "):
                run_lines.append(inline)
            in_run_block = False
            continue
        if in_run_block:
            if not stripped:
                continue
            if indent <= run_indent:
                in_run_block = False
            elif not stripped.startswith("#") and not stripped.startswith("echo "):
                # 注释/echo 行仍在 run 块内（缩进更深），只跳过收集、不结束块。
                run_lines.append(stripped)

    for script, extra, gate, meaning in CI_REQUIRED_BODIES:
        found = False
        for cmd in run_lines:
            if script not in cmd or "--selftest" in cmd:
                continue
            if not all(tok in cmd for tok in extra):
                continue
            # b312：extra=() 的"裸本体"不能被同脚本的 `--gate-qualified` 行冒充——
            # 旧判据 `all(() in cmd)` 恒真，删掉裸 iflet/rusthyg 行、只留 --gate-qualified
            # 时守卫仍绿（声明的"缺任一本体须红"是假锁）。裸本体要求脚本之后无其它 flag。
            if not extra:
                after_script = cmd.split(script, 1)[1]
                if re.search(r"--[\w-]+", after_script):
                    continue
            found = True
            break
        if not found:
            problems.append(
                f"L5：零容忍门禁 `{gate}`（{meaning}）的本体未在 CI run 块接线"
                f"（需非 selftest 调用 `{script}{' ' + ' '.join(extra) if extra else ''}`）——"
                f"CI 只跑合成夹具、真实 crate 零扫描"
            )
    return problems


def _job_blocks(text: str) -> list[tuple[str, str]]:
    """按 jobs: 块内两空格缩进键切出 (job, body)。"""
    m = re.search(r"(?m)^jobs:\s*$", text)
    if not m:
        return []
    lines = text[m.end():].splitlines()
    starts = [(i, ln.strip()[:-1].strip()) for i, ln in enumerate(lines) if re.match(r"^  [A-Za-z0-9_-]+:\s*$", ln)]
    out: list[tuple[str, str]] = []
    for idx, (i, name) in enumerate(starts):
        j = starts[idx + 1][0] if idx + 1 < len(starts) else len(lines)
        out.append((name, "\n".join(lines[i:j])))
    return out


def _job_needs(body: str) -> set[str]:
    """解析 job 级 needs（支持内联 `[a, b]` / `a` 与块列表两种 YAML 形态）。"""
    lines = body.splitlines()
    for i, ln in enumerate(lines):
        m = re.match(r"^\s{4}needs:\s*(.*?)\s*$", ln)
        if not m:
            continue
        val = m.group(1)
        if val:
            return {x.strip().strip("'\"") for x in val.strip("[]").split(",") if x.strip()}
        out: set[str] = set()
        for nxt in lines[i + 1:]:
            mm = re.match(r"^\s{6}-\s*([A-Za-z0-9_-]+)\s*$", nxt)
            if not mm:
                break
            out.add(mm.group(1))
        return out
    return set()


def _split_steps(body: str) -> list[str]:
    lines = body.splitlines()
    starts = [i for i, ln in enumerate(lines) if re.match(r"^      - ", ln)]
    return ["\n".join(lines[i:(starts[idx + 1] if idx + 1 < len(starts) else len(lines))]) for idx, i in enumerate(starts)]


def _step_field(block: str, key: str) -> str | None:
    m = re.search(rf"(?m)^\s+(?:{re.escape(key)}):\s*(.+?)\s*$", block)
    return m.group(1).strip().strip("'\"") if m else None


def _job_default_wd(body: str) -> str:
    m = re.search(r"(?m)^    defaults:\n      run:\n        working-directory:\s*(\S+)\s*$", body)
    return m.group(1).strip().strip("'\"") if m else "."


def _command_lines(step: str) -> list[str]:
    """取 step 的 run 命令行（跳过注释与 echo，防止注释/echo 伪造成执行）。"""
    lines = step.splitlines()
    out: list[str] = []
    in_run = False
    run_indent = 0
    for ln in lines:
        stripped = ln.strip()
        indent = len(ln) - len(ln.lstrip(" "))
        if stripped.startswith("run:"):
            rest = stripped[4:].strip()
            if rest in ("|", ">", "|-", ">-"):
                in_run, run_indent = True, indent
                continue
            if rest and not rest.startswith("#") and not rest.startswith("echo "):
                out.append(rest)
            in_run = False
            continue
        if in_run:
            if not stripped:
                continue
            if indent <= run_indent:
                in_run = False
            elif not stripped.startswith("#") and not stripped.startswith("echo "):
                out.append(stripped)
    return out


ROOT_REF_RE = re.compile(r"(?<![\w./-])((?:scripts|docs|deploy|tests|\.github)/[A-Za-z0-9_.\-/]+)")


def scan_release_contract(text: str) -> list[str]:
    """L7/L8/L9/L10：发布级 CI 新检出可跑性与三仓指针契约（b669）。

    立的案（b669 真机取证）：根仓 ci.yml 在 fresh runner 上有四处必然失败，
    而旧守卫只查「子仓引用有对应 checkout」，一条都抓不到：
      L7 frontend job 只 checkout stepby-vue，却在根目录执行
         `python3 scripts/prettier_ratchet.py`（根仓脚本 + 基线都不在场）；
      L8 所有子仓 checkout 写死 `ref: main`：根仓 gitlink 与 CI 实测组合可以错配；
      L9 backend / migration-matrix / cold-start 都编译根 crate，而 build.rs
         （rust-embed）强制要求 frontend-dist/index.html；该目录被 .gitignore，
         fresh runner 不产出即在构建脚本 panic（b669 干净 worktree 实测 rc=101）；
      L10 无 workflow_dispatch / 最小权限 / timeout-minutes / 聚合 release-gate，
         长挂或部分 job 失败在分支保护上不可区分。
    """
    problems: list[str] = []
    jobs = _job_blocks(text)
    names = {n for n, _ in jobs}
    if "prepare" not in names:
        problems.append("L8：缺少 prepare job（必须从根仓 HEAD gitlink 解析子仓精确 SHA）")
    else:
        body = dict(jobs)["prepare"]
        for needle, why in (
            ("git ls-tree", "未从 git ls-tree 读取 gitlink"),
            ("stepby-axum", "未读取 stepby-axum 指针"),
            ("stepby-vue", "未读取 stepby-vue 指针"),
            ("GITHUB_OUTPUT", "未把解析结果写入 step outputs"),
            ("[0-9a-f]{40}", "缺少 40 位 SHA fail-closed 校验（不得缺指针时回退 main）"),
            (".outputs.axum", "outputs.axum 未绑定 steps 输出"),
            (".outputs.vue", "outputs.vue 未绑定 steps 输出"),
        ):
            if needle not in body:
                problems.append(f"L8：prepare job {why}（缺 `{needle}`）")
    if not re.search(r"(?m)^  workflow_dispatch:\s*$", text):
        problems.append("L10：缺少 workflow_dispatch（发布前无法手动全量复验）")
    if not re.search(r"(?m)^permissions:\s*\n  contents:\s*read\s*$", text):
        problems.append("L10：缺少最小权限 `permissions: contents: read`")
    if "github.event_name == 'pull_request'" not in text:
        problems.append("L10：concurrency.cancel-in-progress 未限定 pull_request（main 提交验证会被取消）")

    for name, body in jobs:
        if not re.search(r"(?m)^    timeout-minutes:\s*[1-9]\d*\s*$", body):
            problems.append(f"L10：job '{name}' 缺少 timeout-minutes（长挂会占满 runner）")
        steps = _split_steps(body)
        job_wd = _job_default_wd(body)
        has_root_checkout = False
        checkouts: list[tuple[str, str]] = []
        for step in steps:
            if not CHECKOUT_RE.search(step):
                continue
            path = _step_field(step, "path") or "."
            repo = _step_field(step, "repository") or ""
            ref = _step_field(step, "ref") or ""
            if path in (".", "./"):
                has_root_checkout = True
            checkouts.append((repo, ref))
        if name != "prepare":
            sub_checkouts = [(r, ref) for r, ref in checkouts if "stepby-" in r or "${{" in r]
            if sub_checkouts and "prepare" not in _job_needs(body):
                problems.append(f"L8：job '{name}' checkout 子仓但 needs 未包含 prepare（无法使用 gitlink 精确 SHA）")
            for repo, ref in sub_checkouts:
                need = []
                if "stepby-axum" in repo:
                    need.append("needs.prepare.outputs.axum")
                if "stepby-vue" in repo:
                    need.append("needs.prepare.outputs.vue")
                if not need:  # 动态 repository（如 security matrix）
                    need = ["needs.prepare.outputs.axum", "needs.prepare.outputs.vue"]
                if not all(tok in ref for tok in need):
                    problems.append(
                        f"L8：job '{name}' 子仓 checkout 未固定到 prepare 输出的 gitlink SHA"
                        f"（repository={repo!r}, ref={ref!r}，需包含 {need}）"
                    )
        # L7：根目录下调用根仓 scripts/docs/deploy/tests，却没有根仓 checkout
        for step in steps:
            if CHECKOUT_RE.search(step):
                continue
            wd = _step_field(step, "working-directory") or job_wd
            if wd not in (".", "./", "", "$GITHUB_WORKSPACE", "${{ github.workspace }}"):
                continue
            hits: set[str] = set()
            for cmd in _command_lines(step):
                hits.update(ROOT_REF_RE.findall(cmd))
            if hits and not has_root_checkout:
                sname = _step_field(step, "name") or "?"
                problems.append(
                    f"L7：job '{name}' 步骤 `{sname}` 在根目录调用 `{sorted(hits)[0]}`，"
                    f"但 job 没有根仓 checkout（fresh runner 上该路径不存在）"
                )
        # L9：编译根 crate 的 job 必须先消费 frontend-dist artifact（build.rs 依赖）
        compiles_root = False
        for step in steps:
            if CHECKOUT_RE.search(step):
                continue
            wd = _step_field(step, "working-directory") or job_wd
            if "stepby-axum" not in wd.replace("\\", "/"):
                continue
            for cmd in _command_lines(step):
                if not re.search(r"\bcargo\s+(?:clippy|test|build)\b", cmd):
                    continue
                # 仅 `cargo test -p migration` 不编译根 crate；其余 workspace/root 命令都会触发 build.rs
                if re.search(r"\bcargo\s+test\b", cmd) and "-p migration" in cmd:
                    continue
                compiles_root = True
        if compiles_root:
            if "frontend-dist" not in _job_needs(body):
                problems.append(f"L9：job '{name}' 编译根 crate 但 needs 未包含 frontend-dist")
            consumes = any(
                "actions/download-artifact" in step
                and "name: frontend-dist" in step
                and "path: stepby-axum/frontend-dist" in step
                for step in steps
            )
            if not consumes:
                problems.append(
                    f"L9：job '{name}' 编译根 crate 但未下载 frontend-dist artifact 到 stepby-axum/frontend-dist"
                    "（fresh runner 缺 build.rs 要求的 index.html）"
                )
            # b669 同类补盲：backend/migration-matrix 的 job defaults 是 working-directory:
            # stepby-axum，此时再写 `test -f stepby-axum/frontend-dist/index.html` 会解析成
            # stepby-axum/stepby-axum/... 必然失败；必须按有效工作目录解析后等于
            # stepby-axum/frontend-dist/index.html 才算真的断言了产物。
            verified_dist = False
            for step in steps:
                if CHECKOUT_RE.search(step):
                    continue
                wd = _step_field(step, "working-directory") or job_wd
                for cmd in _command_lines(step):
                    m = re.search(r"test\s+-f\s+(\S+)", cmd)
                    if not m:
                        continue
                    target = m.group(1).strip("'\"")
                    if wd in (".", "./", "", "$GITHUB_WORKSPACE", "${{ github.workspace }}"):
                        resolved = posixpath.normpath(target)
                    else:
                        resolved = posixpath.normpath(f"{wd}/{target}")
                    if resolved == "stepby-axum/frontend-dist/index.html":
                        verified_dist = True
            if not verified_dist:
                problems.append(
                    f"L9：job '{name}' 未在有效工作目录下断言 frontend-dist/index.html"
                    "（按 step 的 working-directory 或 job defaults 解析后必须等于 stepby-axum/frontend-dist/index.html）"
                )
    if "release-gate" not in names:
        problems.append("L10：缺少聚合 release-gate job（分支保护无单一 required check）")
    else:
        rg_needs = _job_needs(dict(jobs)["release-gate"])
        blocking = {n for n, _ in jobs if n not in ("release-gate", "security")}
        missing = sorted(blocking - rg_needs)
        if missing:
            problems.append(f"L10：release-gate.needs 漏掉阻断 job：{missing}")
        if "if: always()" not in dict(jobs)["release-gate"]:
            problems.append("L10：release-gate 缺 `if: always()`（依赖失败时自身被 skip，无法报告阻塞）")
    return problems


def selftest() -> int:
    good = """jobs:
  good:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: checkout axum
        uses: actions/checkout@v4
        with:
          path: stepby-axum
      - name: scan
        run: |
          python scripts/placeholder_flag_scan.py --gate
          test -f stepby-axum/src/main.rs
"""
    bad = good.replace("          path: stepby-axum\n", "")
    neither = """jobs:
  none:
    steps:
      - name: docs
        run: echo hello
"""
    # b275 AI-2：两种真实逃逸形态必须被抓——旧判据对这两者均放行。
    bad_working_dir = """jobs:
  wd:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: stepby-axum
    steps:
      - uses: actions/checkout@v4
      - name: test
        run: cargo test
"""
    bad_cd = """jobs:
  cd:
    steps:
      - name: test
        run: |
          cd stepby-vue
          pnpm test
"""
    # 好夹具：checkout step 的 repository 声明含 `stepby-axum` 字样但 path 正确，
    # 不得因"声明里出现子仓名"而自证成假红。
    checkout_decl_ok = """jobs:
  decl:
    steps:
      - name: Checkout axum
        uses: actions/checkout@v4
        with:
          repository: stepbylabs/stepby-axum
          path: stepby-axum
      - name: test
        run: cargo test
"""
    # b287 L4：修复前的 compose-config 形态——root checkout 进 root/ 子目录、
    # working-directory=root、run 里以顶层裸路径引用 checkout 在根部的 stepby-axum。
    bad_wd_alignment = """jobs:
  compose:
    steps:
      - name: Checkout axum
        uses: actions/checkout@v4
        with:
          repository: stepbylabs/stepby-axum
          path: stepby-axum
      - name: Checkout root
        uses: actions/checkout@v4
        with:
          path: root
      - name: Validate
        working-directory: root
        run: |
          docker compose -f stepby-axum/docker-compose.yml config --quiet
"""
    # 修复后（b694 起含 L11 顺序修正：根仓在最前）：root checkout 到根（无 path）、无
    # working-directory ⇒ 裸路径解析到根部 checkout，合法。
    good_wd_alignment = """jobs:
  compose:
    steps:
      - name: Checkout root
        uses: actions/checkout@v4
      - name: Checkout axum
        uses: actions/checkout@v4
        with:
          repository: stepbylabs/stepby-axum
          path: stepby-axum
      - name: Validate
        run: |
          docker compose -f stepby-axum/docker-compose.yml config --quiet
"""

    # b694 L11：checkout 顺序——首跑原形（先子仓 axum、后根仓）必须被抓；根仓在前必须放行。
    bad_checkout_order = """jobs:
  compose:
    steps:
      - name: Checkout axum
        uses: actions/checkout@v4
        with:
          repository: stepbylabs/stepby-axum
          path: stepby-axum
      - name: Checkout root
        uses: actions/checkout@v4
      - name: Validate
        run: docker compose -f stepby-axum/docker-compose.yml config --quiet
"""
    good_checkout_order = bad_checkout_order.replace(
        """      - name: Checkout axum
        uses: actions/checkout@v4
        with:
          repository: stepbylabs/stepby-axum
          path: stepby-axum
      - name: Checkout root
        uses: actions/checkout@v4
""",
        """      - name: Checkout root
        uses: actions/checkout@v4
      - name: Checkout axum
        uses: actions/checkout@v4
        with:
          repository: stepbylabs/stepby-axum
          path: stepby-axum
""",
    )

    # L5（b295）合成双向：三把本体齐全须绿；缺任一 / 只有 selftest / 参数被换掉须红。
    bodies_ok = """jobs:
  doc-gates:
    steps:
      - name: selftests
        run: |
          python scripts/iflet_ok_scan.py --selftest
          python scripts/rust_hygiene_scan.py --selftest
      - name: bodies
        run: |
          python scripts/iflet_ok_scan.py
          python scripts/rust_hygiene_scan.py
          python scripts/rust_hygiene_scan.py --gate-qualified
          python scripts/probe_path_audit.py
          python scripts/ci_checkout_guard.py
          python scripts/ci_lockfile_guard.py
"""
    # b334 立案原形：六把本体全写成 run 块内注释（缩进合法、脚本名齐全），旧实现
    # 把注释行当命令收集 ⇒ 判绿；修复后必须逐把抓出缺失。
    bodies_all_commented = "\n".join(
        [
            "jobs:",
            "  doc-gates:",
            "    steps:",
            "      - name: bodies",
            "        run: |",
            *[
                f"          # python scripts/{script} {' '.join(extra)}".rstrip()
                for script, extra, _gate, _meaning in CI_REQUIRED_BODIES
            ],
            "",
        ]
    )
    # b335 立案原形：把六把本体全写成 echo（只打印不执行），子串判据会认成已接线。
    bodies_all_echo = "\n".join(
        [
            "jobs:",
            "  doc-gates:",
            "    steps:",
            "      - name: bodies",
            "        run: |",
            *[
                f'          echo "python scripts/{script} {" ".join(extra)}"'.rstrip()
                for script, extra, _gate, _meaning in CI_REQUIRED_BODIES
            ],
            "",
        ]
    )

    # 立案原形：CI 只跑 selftest 合成夹具，四把真实 crate/文件零扫描。
    bodies_selftest_only = """jobs:
  doc-gates:
    steps:
      - name: selftests
        run: |
          python scripts/iflet_ok_scan.py --selftest
          python scripts/rust_hygiene_scan.py --selftest
"""
    bodies_missing_qualified = bodies_ok.replace(
        "          python scripts/rust_hygiene_scan.py --gate-qualified\n", ""
    )
    # 参数被换掉：hygqualified 本体写成裸调用，不得被当成接线存在。
    bodies_wrong_arg = bodies_ok.replace(
        "python scripts/rust_hygiene_scan.py --gate-qualified",
        "python scripts/rust_hygiene_scan.py --selftest",
    )
    # b312 G1：缺 probe 本体须红（此前 CI 的真实形态）。
    bodies_missing_probe = bodies_ok.replace("          python scripts/probe_path_audit.py\n", "")
    # b331 L6：缺任一 CI 结构守卫自身（cicheckout/cilock）须红——这是本轮立案原形：
    # 两把守卫只活在 run-gates.py 电池里，CI 的 doc-gates job 全程缺席。
    bodies_missing_cicheckout = bodies_ok.replace(
        "          python scripts/ci_checkout_guard.py\n", ""
    )
    bodies_missing_cilock = bodies_ok.replace(
        "          python scripts/ci_lockfile_guard.py\n", ""
    )
    # b312 G2 变异实证：删掉裸 rusthyg 行、只留 --gate-qualified —— 旧判据的假锁。
    # 注意只删裸行（不含 --gate-qualified 的那行），用逐行过滤避免误删。
    bodies_rusthyg_qualified_only = "\n".join(
        ln
        for ln in bodies_ok.splitlines()
        if not (
            "scripts/rust_hygiene_scan.py" in ln
            and "--gate-qualified" not in ln
            and "--selftest" not in ln
        )
    ) + "\n"

    # b669 发布级 release contract 夹具（L7 根仓 checkout / L8 gitlink pin /
    # L9 frontend-dist 前置 / L10 workflow 契约），正反双向。
    release_good = """name: CI
on:
  workflow_dispatch:
permissions:
  contents: read
concurrency:
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
jobs:
  prepare:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    outputs:
      axum: ${{ steps.pins.outputs.axum }}
      vue: ${{ steps.pins.outputs.vue }}
    steps:
      - name: pins
        run: |
          AXUM=$(git ls-tree HEAD -- stepby-axum | awk '{print $3}')
          VUE=$(git ls-tree HEAD -- stepby-vue | awk '{print $3}')
          if ! [[ "$AXUM" =~ ^[0-9a-f]{40}$ ]]; then exit 1; fi
          echo "axum=$AXUM" >> "$GITHUB_OUTPUT"
          echo "vue=$VUE" >> "$GITHUB_OUTPUT"
  frontend-dist:
    runs-on: ubuntu-latest
    needs: prepare
    timeout-minutes: 20
    steps:
      - name: Checkout vue
        uses: actions/checkout@v4
        with:
          repository: stepbylabs/stepby-vue
          ref: ${{ needs.prepare.outputs.vue }}
          path: stepby-vue
  backend:
    runs-on: ubuntu-latest
    needs: [prepare, frontend-dist]
    timeout-minutes: 60
    defaults:
      run:
        working-directory: stepby-axum
    steps:
      - name: Checkout root
        uses: actions/checkout@v4
      - name: Checkout axum
        uses: actions/checkout@v4
        with:
          repository: stepbylabs/stepby-axum
          ref: ${{ needs.prepare.outputs.axum }}
          path: stepby-axum
      - name: Download embedded frontend dist
        uses: actions/download-artifact@v4
        with:
          name: frontend-dist
          path: stepby-axum/frontend-dist
      - name: Verify dist
        run: test -f frontend-dist/index.html
      - name: Clippy
        run: cargo clippy --locked --workspace --all-targets -- -D warnings
  frontend:
    runs-on: ubuntu-latest
    needs: prepare
    timeout-minutes: 30
    steps:
      - name: Checkout (root for prettier)
        uses: actions/checkout@v4
      - name: Checkout vue
        uses: actions/checkout@v4
        with:
          repository: stepbylabs/stepby-vue
          ref: ${{ needs.prepare.outputs.vue }}
          path: stepby-vue
      - name: Prettier ratchet
        working-directory: .
        run: python3 scripts/prettier_ratchet.py
  release-gate:
    if: always()
    needs:
      - prepare
      - frontend-dist
      - backend
      - frontend
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - name: Gate
        run: echo release gate
"""
    release_no_root = release_good.replace(
        "      - name: Checkout (root for prettier)\n        uses: actions/checkout@v4\n", ""
    )
    release_bad_ref = release_good.replace("ref: ${{ needs.prepare.outputs.axum }}", "ref: main")
    release_no_dist = release_good.replace(
        """      - name: Download embedded frontend dist
        uses: actions/download-artifact@v4
        with:
          name: frontend-dist
          path: stepby-axum/frontend-dist
""",
        "",
    )
    release_bad_gate = release_good.replace("      - backend\n", "")
    release_bad_verify_path = release_good.replace(
        "run: test -f frontend-dist/index.html",
        "run: test -f stepby-axum/frontend-dist/index.html",
    )
    release_no_timeout = release_good.replace("    timeout-minutes: 5\n", "", 1)

    errs: list[str] = []
    if scan_workflow(good):
        errs.append("合法 job（有 checkout）被误报")
    if not scan_workflow(bad):
        errs.append("坏 job（run 引用 axum 但无 checkout）没被抓")
    if not scan_workflow(bad_working_dir):
        errs.append("b275 AI-2：working-directory: stepby-axum（无斜杠、defaults 级）逃逸未被抓")
    if not scan_workflow(bad_cd):
        errs.append("b275 AI-2：run 内 cd stepby-vue（无斜杠）逃逸未被抓")
    if scan_workflow(checkout_decl_ok):
        errs.append("checkout 自身 repository 声明里的子仓名被误报为源码引用")
    if not scan_workflow(bad_wd_alignment):
        errs.append("b287 L4：working-directory 层级错位（root/ + 顶层裸路径引用 axum）逃逸未被抓")
    if scan_workflow(good_wd_alignment):
        errs.append("b287 L4：修复后形态（root checkout 到根、无 working-directory）被误报")
    if not any("L11" in p and "顺序错位" in p for p in scan_workflow(bad_checkout_order)):
        errs.append("b694 L11：先子仓后根仓的 checkout 顺序（首跑原形）未被抓")
    if scan_workflow(good_checkout_order):
        errs.append(f"b694 L11：根仓在前的合法顺序被误报：{scan_workflow(good_checkout_order)[:1]}")
    if scan_workflow(neither):
        errs.append("不引用子仓的 job 被误报")
    # L5 双向
    if scan_gate_bodies(bodies_ok):
        errs.append("L5：四把本体齐全的好夹具被误报")
    if len(scan_gate_bodies(bodies_selftest_only)) != 6:
        errs.append("L5：只跑 selftest 的坏夹具（b295 立案原形）应抓出 6 把缺失")
    b334_commented = scan_gate_bodies(bodies_all_commented)
    if len(b334_commented) != len(CI_REQUIRED_BODIES):
        errs.append(
            f"b334：六把本体全注释（伪接线）应抓出 {len(CI_REQUIRED_BODIES)} 把缺失，"
            f"实际 {len(b334_commented)}（注释行冒充本体假绿）"
        )
    b335_echo = scan_gate_bodies(bodies_all_echo)
    if len(b335_echo) != len(CI_REQUIRED_BODIES):
        errs.append(
            f"b335：六把本体全 echo（只打印不执行）应抓出 {len(CI_REQUIRED_BODIES)} 把缺失，"
            f"实际 {len(b335_echo)}（echo 子串冒充本体假绿）"
        )
    if not any("cicheckout" in p for p in scan_gate_bodies(bodies_missing_cicheckout)):
        errs.append("L6：缺 ci_checkout_guard 本体（b331 立案原形）没被抓")
    if not any("cilock" in p for p in scan_gate_bodies(bodies_missing_cilock)):
        errs.append("L6：缺 ci_lockfile_guard 本体（b331 立案原形）没被抓")
    if not any("hygqualified" in p for p in scan_gate_bodies(bodies_missing_qualified)):
        errs.append("L5：缺 hygqualified 本体的坏夹具没被抓")
    if not any("hygqualified" in p for p in scan_gate_bodies(bodies_wrong_arg)):
        errs.append("L5：--gate-qualified 被换成 --selftest 的坏夹具没被抓")
    # b312 G1：缺 probe 本体须红
    if not any("probe" in p for p in scan_gate_bodies(bodies_missing_probe)):
        errs.append("L5：缺 probe 本体（b312 立案原形：CI 全程缺席）的坏夹具没被抓")
    # b312 G2 变异实证：裸 rusthyg 被 --gate-qualified 冒充的旧假锁，现在必须抓出 rusthyg 缺失
    if not any("rusthyg" in p for p in scan_gate_bodies(bodies_rusthyg_qualified_only)):
        errs.append("L5：裸 rusthyg 本体被 --gate-qualified 冒充（旧假锁）的坏夹具没被抓")
    # b669 release contract 双向自检
    if scan_release_contract(release_good):
        errs.append(f"b669：合法 release 夹具被误报：{scan_release_contract(release_good)[:2]}")
    if not any("L7" in p and "prettier_ratchet" in p for p in scan_release_contract(release_no_root)):
        errs.append("b669 L7：根目录调用 root 脚本但缺根仓 checkout 未被抓")
    if not any("L8" in p and "未固定" in p for p in scan_release_contract(release_bad_ref)):
        errs.append("b669 L8：子仓 checkout 写死 ref: main 未被抓")
    if not any("L9" in p and "frontend-dist" in p for p in scan_release_contract(release_no_dist)):
        errs.append("b669 L9：编译根 crate 却未消费 frontend-dist artifact 未被抓")
    if not any("L9" in p and "有效工作目录" in p for p in scan_release_contract(release_bad_verify_path)):
        errs.append("b669 L9：job defaults 下 double-prefix index.html 校验路径未被抓")
    if not any("L10" in p and "release-gate" in p for p in scan_release_contract(release_bad_gate)):
        errs.append("b669 L10：release-gate.needs 漏阻断 job 未被抓")
    if not any("L10" in p and "timeout-minutes" in p for p in scan_release_contract(release_no_timeout)):
        errs.append("b669 L10：job 缺 timeout-minutes 未被抓")
    # 采集面自证：真树至少要解析出 12 个 job（prepare/frontend-dist/.../release-gate）；
    # 旧口径按全文件扫会连 on.push 一起数，改用 _job_blocks 只数 jobs: 块内条目。
    if not CI.exists():
        errs.append("ci.yml 不存在（采集面坏，不得判绿）")
    else:
        text = CI.read_text(encoding="utf-8")
        jobs = _job_blocks(text)
        if len(jobs) < 12:
            errs.append(f"真树只解析出 {len(jobs)} 个 job（<12）——YAML 解析或采集面坏了")
    if errs:
        for e in errs:
            print(f"  ✗ {e}")
        print("CI_CHECKOUT_GUARD SELFTEST FAIL")
        return 1
    print("CI_CHECKOUT_GUARD SELFTEST_OK（合成双向 + 真树采集面）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="CI workflow 子仓 checkout 完整性守卫")
    ap.add_argument("--selftest", action="store_true", help="只跑合成双向自检")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not CI.exists():
        print(f"FATAL: {CI} 不存在（判据没跑，不得冒充干净）")
        return 2
    text = CI.read_text(encoding="utf-8")
    problems = scan_workflow(text) + scan_gate_bodies(text) + scan_release_contract(text)
    if problems:
        print("=" * 74)
        for p in problems:
            print("  ✗ " + p)
        print("CI_CHECKOUT_GUARD 不通过")
        return 1
    print("=" * 74)
    print("✅ 所有 job 的子仓引用都有对应的显式 checkout")
    print("✅ 六把零容忍静态门禁本体（iflet/rusthyg/hygqualified/probe/cicheckout/cilock）都已在 CI 接线")
    print("✅ b669 release contract：根仓 checkout / prepare gitlink 精确 SHA / frontend-dist 前置 / timeout+release-gate 全部成立")
    print("CI_CHECKOUT_GUARD 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
