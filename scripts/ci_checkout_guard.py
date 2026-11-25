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

用法：
    python scripts/ci_checkout_guard.py             # 本体（真树 ci.yml）
    python scripts/ci_checkout_guard.py --selftest  # 合成双向自检
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# 本脚本会打印中文判据输出（见下方 main/selftest 的 print）——GBK 控制台上
# 若不先切 UTF-8，第一条中文 print 就抛 UnicodeEncodeError，判据没跑先崩。
# 与 scripts/ 其余判据脚本同口径（py_console_discipline 守护）。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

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
        for pos in checkout_positions:
            # 从该 uses 行往后找同 step（下一个 `      - name:` 之前）的 path:
            tail = body[pos:]
            stop = tail.find("\n      - name:")
            step_text = tail if stop < 0 else tail[:stop]
            m = PATH_RE.search(step_text)
            if m:
                checkout_paths.add(m.group(1).strip("/"))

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
    # 修复后：root checkout 到根（无 path）、无 working-directory ⇒ 裸路径解析到根部 checkout，合法。
    good_wd_alignment = bad_wd_alignment.replace("        with:\n          path: root\n", "").replace(
        "        working-directory: root\n", ""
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
    # 采集面自证：真树至少要解析出 8 个 job；doc-gates 至少要 2 个 checkout
    if not CI.exists():
        errs.append("ci.yml 不存在（采集面坏，不得判绿）")
    else:
        text = CI.read_text(encoding="utf-8")
        jobs = [ln for ln in text.splitlines() if re.match(r"^  [A-Za-z0-9_-]+:\s*$", ln)]
        if len(jobs) < 8:
            errs.append(f"真树只解析出 {len(jobs)} 个 job（<8）——YAML 解析或采集面坏了")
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
    problems = scan_workflow(text) + scan_gate_bodies(text)
    if problems:
        print("=" * 74)
        for p in problems:
            print("  ✗ " + p)
        print("CI_CHECKOUT_GUARD 不通过")
        return 1
    print("=" * 74)
    print("✅ 所有 job 的子仓引用都有对应的显式 checkout")
    print("✅ 六把零容忍静态门禁本体（iflet/rusthyg/hygqualified/probe/cicheckout/cilock）都已在 CI 接线")
    print("CI_CHECKOUT_GUARD 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
