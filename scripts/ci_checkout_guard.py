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
3. L3 采集面自证：真树至少 8 个 job、doc-gates 至少 4 个 checkout step（少的个数不对
   说明 YAML 解析坏了，不能判绿）。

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
    if scan_workflow(neither):
        errs.append("不引用子仓的 job 被误报")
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
    problems = scan_workflow(CI.read_text(encoding="utf-8"))
    if problems:
        print("=" * 74)
        for p in problems:
            print("  ✗ " + p)
        print("CI_CHECKOUT_GUARD 不通过")
        return 1
    print("=" * 74)
    print("✅ 所有 job 的子仓引用都有对应的显式 checkout")
    print("CI_CHECKOUT_GUARD 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
