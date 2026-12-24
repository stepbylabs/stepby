#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CI 静态门禁覆盖守卫（b664，b669 补盲）。

## 立的案

`scripts/run-gates.py` 的 GATES 是本地门禁电池的唯一事实源，但 `.github/workflows/ci.yml`
此前只手工抄了其中一部分：`helm_values_audit.py` 只跑 selftest 不跑 `--gate` 本体，
`openapi_route_audit.py` / `perm_key_audit.py` / `metrics_doc_coverage.py` /
`doc_num_guard.py` / `recovery_gap.py` / `eol_discipline.py` / `link-audit.mjs` /
`dangling_audit.py` / `helm_render_matrix.py` 等完全缺席；同时 CI 没装
`scripts/requirements.txt` 的 PyYAML，却已经调用依赖它的 helm 门禁。
后果是「本地 `run-gates.py` 全绿」与「CI 全绿」判的不是同一件事，且新增门禁时
只会改 GATES，CI 静默漏跑——与 b481「判据扫不到它要审的东西」同族。

## 判据

1. 从 `scripts/run-gates.py` 的 `GATES` 声明里 AST 提取每条脚本门禁的脚本路径与脚本后的
   参数旗标（`--selftest` / `--gate` / `--strict-docs` 等）。b669 起识别 `.sh` 门禁
   （`preflight-check.sh --selftest` 曾被后缀白名单整体漏掉）。
2. 对每条 GATES 门禁，要求 `.github/workflows/ci.yml` 的某一行同时出现该脚本 basename
   与同组全部旗标；无旗标的本体门禁不得被同一脚本的 `--selftest` 行冒充。
3. b669 起另提取非脚本命令门禁（5 条 cargo: fmt/clippy/docgate/libtest/migtest +
   vitest），按「语义覆盖」校验 CI 载体并容忍 `--locked` / `-j N` 等运行器额外旗标；
   docgate 还必须与 `RUSTDOCFLAGS: "-D warnings"` 同 step 出现；注释行与 echo 行不计入。
4. 只在确实需要运行库 / 浏览器 / 未提交 diff / 外部日志数据的门禁上允许豁免，
   豁免表逐条写理由且必须与 GATES 活性对账（GATES 里删了门禁，豁免仍留着 ⇒ 红）。
5. 断言关键 CI 载体自身仍在：覆盖守卫自检/本体、checkout/lockfile 守卫、
   dangling 审计、graphify、独立写链路探针（冷启动 job 调用 `ci_zero_config_write_smoke.py`）。
6. L3 采集面自证：提取到的 GATES 脚本门禁数必须 ≥ 120（低于此说明 AST 结构变了或清单被删空，
   「没扫到」不得读成「全都在 CI 里」）。

用法：
    python scripts/ci_gate_coverage_guard.py             # 本体（真树 GATES × ci.yml）
    python scripts/ci_gate_coverage_guard.py --selftest  # 合成夹具双向自检
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
from dataclasses import dataclass
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    from lib.stdio_utf8 import setup_stdio

    setup_stdio()

ROOT = Path(__file__).resolve().parent.parent
RUN_GATES = ROOT / "scripts" / "run-gates.py"
CI = ROOT / ".github" / "workflows" / "ci.yml"

#: 真实门禁树的下限（b664 实测 125 条含脚本路径的 GATES 条目）。
MIN_SCRIPT_GATES = 120

#: 明确不能/不应在 PR CI 里执行的 GATES 门禁：逐条写「为什么」而不是「哪条漏了」。
EXEMPT: dict[str, str] = {
    "docdelta": "依赖未提交工作树 diff；CI clean checkout 天然 UNRUN（docdeltasynth 自检仍在 CI）",
    "viewreach": "LIVE_DB_GATES：读运行库 sys_menu；由 preflight §7 发布预检承载",
    "dbstate": "LIVE_DB_GATES：读运行库；仅 selftest 在 CI，本体由发布预检承载",
    "testdata": "LIVE_DB_GATES：读刚跑完的浏览器测试运行库与 oper_log 写入窗口",
    "tzaudit": "LIVE_DB_GATES：读运行库逐列时间口径",
    "operlog": "需刚跑完的浏览器 deep-e2e 运行日志/库窗口",
    "operlogprobe": "需在线服务与浏览器运行态操作日志",
    "endpcov": "需刚跑完的 deep-e2e 全量数据集与运行库",
    "storm": "需刚跑完的 deep-e2e 全量 reqstats 数据集",
    "clickfail": "需两套浏览器套件落盘的 clickfails 数据集",
    "consolexempt": "需 deep-e2e 全量轮落盘的 console 豁免命中账",
    "backendlog": "需运行态 backend log 文件与浏览器测试数据集",
    "perfthrottle": "需 :8080 在线服务 + 浏览器（弱网/弱设备回归）",
    "actgate": "需 deep-e2e 全量动作清单数据集（selftest 在 CI 常驻）",
    "eslint": "由 frontend job 的 `npm run lint` 执行同一 eslint（守卫额外核对该脚本存在）",
}

#: 关键 CI 载体：不能只在本地 _logs 留痕，必须在 ci.yml 里真实接线。
REQUIRED_SNIPPETS: tuple[tuple[str, str], ...] = (
    ("覆盖守卫自检", "python scripts/ci_gate_coverage_guard.py --selftest"),
    ("覆盖守卫本体", "python scripts/ci_gate_coverage_guard.py"),
    ("CI 结构守卫-自检", "python scripts/ci_checkout_guard.py --selftest"),
    ("CI 锁守卫-自检", "python scripts/ci_lockfile_guard.py --selftest"),
    ("CI 结构守卫-本体", "python scripts/ci_checkout_guard.py"),
    ("CI 锁守卫-本体", "python scripts/ci_lockfile_guard.py"),
    ("PyYAML 依赖安装", "python -m pip install -r scripts/requirements.txt"),
    ("悬挂审计自检", "python scripts/dangling_audit.py --selftest"),
    ("悬挂审计本体", "python scripts/dangling_audit.py"),
    ("Graphify 更新", "graphify update ."),
    ("独立写链路探针", "python scripts/ci_zero_config_write_smoke.py"),
    ("preflight 发布预检自检", "bash deploy/scripts/preflight-check.sh --selftest"),
)


@dataclass(frozen=True)
class Gate:
    name: str
    script: str
    flags: tuple[str, ...]


def extract_gates(source: str) -> list[Gate]:
    """从 run-gates.py 源码提取带脚本路径的 GATES 条目（AST，不执行源码）。"""
    tree = ast.parse(source)
    gates: list[Gate] = []
    for node in tree.body:
        target = None
        value = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target, value = node.target.id, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target, value = node.targets[0].id, node.value
        if target != "GATES" or not isinstance(value, ast.List):
            continue
        for elt in value.elts:
            if not isinstance(elt, ast.Tuple) or len(elt.elts) < 3:
                continue
            name_el, args_el = elt.elts[0], elt.elts[2]
            if not isinstance(name_el, ast.Constant) or not isinstance(name_el.value, str):
                continue
            if not isinstance(args_el, ast.List):
                continue
            args = [x.value for x in args_el.elts if isinstance(x, ast.Constant) and isinstance(x.value, str)]
            idx = next(
                (i for i, a in enumerate(args) if a.endswith((".py", ".mjs", ".js", ".sh")) or a == "node_modules/eslint/bin/eslint.js"),
                None,
            )
            if idx is None:
                continue
            script = args[idx]
            flags = tuple(a for a in args[idx + 1 :] if a.startswith("--"))
            gates.append(Gate(name=name_el.value, script=script, flags=flags))
        break
    return gates


def ci_has_gate(ci_text: str, gate: Gate) -> bool:
    """某一行同时出现脚本 basename 与全部旗标；无旗标本体不得被 --selftest 行冒充。"""
    base = gate.script.rsplit("/", 1)[-1]
    for raw in ci_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if base not in line:
            continue
        if any(flag not in line for flag in gate.flags):
            continue
        if not gate.flags and "--selftest" in line:
            continue
        return True
    return False


@dataclass(frozen=True)
class CommandGate:
    """GATES 中不以脚本后缀开头的命令门禁（cargo / pwsh-vitest）。"""

    name: str
    kind: str
    argv: tuple[str, ...]


def extract_command_gates(source: str) -> list[CommandGate]:
    """提取非脚本命令门禁（AST，不执行源码）：cargo fmt/clippy/docgate/libtest/migtest + vitest。"""
    tree = ast.parse(source)
    gates: list[CommandGate] = []
    for node in tree.body:
        target = None
        value = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target, value = node.target.id, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target, value = node.targets[0].id, node.value
        if target != "GATES" or not isinstance(value, ast.List):
            continue
        for elt in value.elts:
            if not isinstance(elt, ast.Tuple) or len(elt.elts) < 3:
                continue
            name_el, args_el = elt.elts[0], elt.elts[2]
            if not isinstance(name_el, ast.Constant) or not isinstance(name_el.value, str):
                continue
            if not isinstance(args_el, ast.List):
                continue
            args = [x.value for x in args_el.elts if isinstance(x, ast.Constant) and isinstance(x.value, str)]
            if not args:
                continue
            name = name_el.value
            if args[0] == "cargo":
                gates.append(CommandGate(name=name, kind="cargo", argv=tuple(args)))
            elif name == "vitest" or any("vitest.mjs" in a for a in args):
                gates.append(CommandGate(name=name, kind="pwsh-vitest", argv=tuple(args)))
        break
    return gates


def _command_line(raw: str) -> str:
    """把 YAML/脚本行归一成可计入的命令行：剥 run: 前缀，排除注释/echo/printf 伪接线。"""
    s = raw.strip()
    if not s or s.startswith("#"):
        return ""
    if s.startswith("run:"):
        s = s[4:].strip()
    if not s or s in ("|", ">", "|-", ">-"):
        return ""
    if s.startswith("echo ") or s.startswith("echo\t") or s == "echo" or s.startswith("printf "):
        return ""
    return s


def _has_cargo_doc_command(ci_text: str) -> bool:
    for raw in ci_text.splitlines():
        cmd = _command_line(raw)
        if cmd and re.search(r"\bcargo\s+doc\b", cmd):
            return True
    return False


def _docgate_has_rustdocflags(ci_text: str) -> bool:
    """docgate 的 `-D warnings` 只能靠 RUSTDOCFLAGS 传（cargo 无对应旗标）；要求同 step 窗口内出现。"""
    raw_lines = ci_text.splitlines()
    for i, raw in enumerate(raw_lines):
        cmd = _command_line(raw)
        if cmd and re.search(r"\bcargo\s+doc\b", cmd):
            window = "\n".join(raw_lines[max(0, i - 10): i + 1])
            # 必须同一行同时出现 RUSTDOCFLAGS 与 -D warnings（防止相邻 clippy 的 -D warnings
            # 或空 RUSTDOCFLAGS: "" 被窗口扫描凑成假绿）。
            for wline in window.splitlines():
                if "RUSTDOCFLAGS" in wline and re.search(r"-D\s+warnings", wline):
                    return True
    return False


def ci_has_command_gate(ci_text: str, gate: CommandGate) -> bool:
    lines = [c for c in (_command_line(raw) for raw in ci_text.splitlines()) if c]
    if gate.kind == "pwsh-vitest":
        return any(
            "npm run test:run" in ln
            or "pnpm run test:run" in ln
            or ("vitest" in ln and re.search(r"\bvitest(?:\.mjs)?\s+run\b", ln))
            for ln in lines
        )
    if gate.kind != "cargo":
        return False
    # 已知 cargo 门禁按语义覆盖判定（允许 CI 额外带 --locked / -j N / --workspace 等）：
    # - fmt：必须有 --check（否则只是改写文件）
    # - clippy：必须 --all-targets + -D warnings
    # - docgate：必须 --no-deps + --document-private-items + 同 step RUSTDOCFLAGS
    # - libtest：`--workspace` 是 `--workspace --lib` 的超集（cargo test --workspace 含 lib 测试）
    # - migtest：`-p migration` 或其超集 `--workspace`（migration 是 workspace 成员）
    for ln in lines:
        if gate.name == "fmt":
            if re.search(r"\bcargo\s+fmt\b", ln) and "--check" in ln:
                return True
        elif gate.name == "clippy":
            if re.search(r"\bcargo\s+clippy\b", ln) and "--all-targets" in ln and re.search(r"-D\s+warnings", ln):
                return True
        elif gate.name == "docgate":
            if (
                re.search(r"\bcargo\s+doc\b", ln)
                and "--no-deps" in ln
                and "--document-private-items" in ln
                and _docgate_has_rustdocflags(ci_text)
            ):
                return True
        elif gate.name == "libtest":
            if re.search(r"\bcargo\s+test\b", ln) and "--workspace" in ln:
                return True
        elif gate.name == "migtest":
            if re.search(r"\bcargo\s+test\b", ln) and (
                re.search(r"(?:-p\s+migration\b|--package\s+migration\b)", ln) or "--workspace" in ln
            ):
                return True
        else:
            # 未登记的新 cargo 门禁：保守要求 argv 中 cargo 之后的全部非旗标词同现，
            # 避免"新加门禁但 CI 没跑"被静默放过。
            toks = [a for a in gate.argv[1:] if a and not a.startswith("-")]
            if toks and all(tok in ln for tok in toks):
                return True
    return False


def scan_command_gates(ci_text: str, gates: list[CommandGate]) -> list[str]:
    problems: list[str] = []
    for gate in gates:
        if ci_has_command_gate(ci_text, gate):
            continue
        if gate.name == "docgate" and _has_cargo_doc_command(ci_text):
            problems.append(
                'GATES 命令门禁 `docgate` 的 cargo doc 缺少同 step 的 RUSTDOCFLAGS: "-D warnings"'
                "（rustdoc 警告会被放行，与 GATES 文档门禁不同尺）"
            )
        elif gate.kind == "pwsh-vitest":
            problems.append("GATES 命令门禁 `vitest` 未在 ci.yml 接线（需 `npm run test:run` / `pnpm run test:run`）")
        else:
            problems.append(f"GATES 命令门禁 `{gate.name}` 未在 ci.yml 接线（cargo argv={list(gate.argv[1:])}）")
    return problems


def scan(ci_text: str, gates: list[Gate]) -> list[str]:
    problems: list[str] = []
    names = {g.name for g in gates}
    for gate in gates:
        if gate.name in EXEMPT:
            continue
        if not ci_has_gate(ci_text, gate):
            want = f"{gate.script} {' '.join(gate.flags)}".strip()
            problems.append(f"GATES 门禁 `{gate.name}` 未在 ci.yml 接线：{want}")
    for name, why in sorted(EXEMPT.items()):
        if name not in names:
            problems.append(f"豁免表条目 `{name}` 已不在 GATES 中（腐化豁免）：{why}")
    for label, snippet in REQUIRED_SNIPPETS:
        if snippet not in ci_text:
            problems.append(f"关键 CI 载体缺失（{label}）：`{snippet}`")
    # eslint 豁免必须真的由 frontend `npm run lint` 承载。
    if "eslint" in names and "npm run lint" not in ci_text:
        problems.append("eslint 豁免要求 frontend job 保留 `npm run lint`，但 ci.yml 中未找到")
    return problems


def selftest() -> int:
    base_src = '''GATES: list = [
    ("good_synth", REPO, ["{py}", "scripts/good.py", "--selftest"], "py"),
    ("good_body",  REPO, ["{py}", "scripts/good.py"], "py"),
    ("live_body",  REPO, ["{py}", "scripts/live.py"], "py"),
]
'''
    gates = extract_gates(base_src)
    checks = 0

    def check(label: str, cond: bool) -> None:
        nonlocal checks
        checks += 1
        if not cond:
            raise AssertionError(f"selftest failed: {label}")

    check("提取 selftest/本体/无旗标", [(g.name, g.flags) for g in gates] == [("good_synth", ("--selftest",)), ("good_body", ()), ("live_body", ())])

    ci_good = "python scripts/good.py --selftest\npython scripts/good.py\n"
    check("selftest 与本体都在 → 通过", not [p for p in scan(ci_good, gates) if "good" in p and "关键" not in p])
    ci_only_synth = "python scripts/good.py --selftest\n"
    bad = scan(ci_only_synth, gates)
    check("只有 selftest、缺本体 → 必报", any("good_body" in p for p in bad))
    ci_only_body = "python scripts/good.py\n"
    bad = scan(ci_only_body, gates)
    check("只有本体、缺 selftest → 必报", any("good_synth" in p for p in bad))
    check("无旗标本体不得被 --selftest 行冒充", not ci_has_gate("python scripts/good.py --selftest", Gate("b", "scripts/good.py", ())))
    check("有旗标必须同现", ci_has_gate("python scripts/good.py --selftest", Gate("s", "scripts/good.py", ("--selftest",))))
    bad = scan("python scripts/good.py --selftest\npython scripts/good.py\n", gates)
    check("live_body 未豁免且缺席 → 必报", any("live_body" in p for p in bad))
    exempt_before = dict(EXEMPT)
    EXEMPT["live_body"] = "selftest fixture"
    try:
        bad = scan("python scripts/good.py --selftest\npython scripts/good.py\n", gates)
        check("豁免表命中则不再报 live_body", not any("live_body" in p for p in bad))
        EXEMPT["ghost_gate"] = "stale"
        bad = scan(ci_good, gates)
        check("腐化豁免（GATES 已无此名）→ 必报", any("ghost_gate" in p for p in bad))
        del EXEMPT["ghost_gate"]
    finally:
        EXEMPT.clear()
        EXEMPT.update(exempt_before)
    check("关键载体缺失 → 必报", any("关键 CI 载体缺失" in p for p in scan("echo none\n", gates)))
    check("采集面塌陷 → 空源码提取 0 条", len(extract_gates("GATES = []\n")) == 0)

    # ---- b669: .sh 脚本门禁（preflightsynth 曾经整体漏在提取面之外） ----
    sh_src = '''GATES: list = [
    ("preflightsynth", REPO, ["{bash}", "deploy/scripts/preflight-check.sh", "--selftest"], "bash"),
]
'''
    sh_gates = extract_gates(sh_src)
    check(
        "b669 提取 .sh 门禁（脚本 + 旗标）",
        [(g.name, g.script, g.flags) for g in sh_gates]
        == [("preflightsynth", "deploy/scripts/preflight-check.sh", ("--selftest",))],
    )
    check(
        "b669 preflightsynth 有 CI 载体 → 不报 preflightsynth",
        not any("preflightsynth" in p for p in scan("bash deploy/scripts/preflight-check.sh --selftest\n", sh_gates)),
    )
    bad = scan("bash deploy/scripts/preflight-check.sh\n", sh_gates)
    check("b669 preflightsynth 缺 --selftest 旗标 → 必报", any("preflightsynth" in p for p in bad))

    # ---- b669: 5 条 cargo + vitest 非脚本门禁 ----
    cmd_src = '''GATES: list = [
    ("fmt", AXUM, ["cargo", "fmt", "--all", "--", "--check"], "cargo"),
    ("clippy", AXUM, ["cargo", "clippy", "-j", "4", "--workspace", "--all-targets", "--", "-D", "warnings"], "cargo"),
    ("docgate", AXUM, ["cargo", "doc", "--no-deps", "--document-private-items"], "cargo"),
    ("libtest", AXUM, ["cargo", "test", "-j", "4", "--workspace", "--lib"], "cargo"),
    ("migtest", AXUM, ["cargo", "test", "-j", "4", "-p", "migration"], "cargo"),
    ("vitest", VUE, ["{pwsh}", "-NoProfile", "-Command", "node node_modules/vitest/vitest.mjs run --reporter=dot --maxWorkers=4"], "pwsh"),
]
'''
    cmd_gates = extract_command_gates(cmd_src)
    check(
        "b669 提取 6 条非脚本门禁（5 cargo + vitest）",
        [g.name for g in cmd_gates] == ["fmt", "clippy", "docgate", "libtest", "migtest", "vitest"]
        and [g.kind for g in cmd_gates].count("cargo") == 5,
    )
    ci_cmd_good = """      - name: fmt
        run: cargo fmt --all -- --check
      - name: clippy
        run: cargo clippy --locked --workspace --all-targets -- -D warnings
      - name: doc
        env:
          RUSTDOCFLAGS: "-D warnings"
        run: cargo doc --locked --no-deps --document-private-items
      - name: test
        run: cargo test --locked -j 2 --workspace
      - name: vitest
        run: npm run test:run
"""
    check("b669 cargo/vitest 门禁全部语义覆盖（容忍 --locked/-j/workspace 超集）→ 不报", not scan_command_gates(ci_cmd_good, cmd_gates))
    ci_no_doc = ci_cmd_good.replace(
        "run: cargo doc --locked --no-deps --document-private-items",
        "run: true",
    )
    check("b669 缺 docgate 的 cargo doc → 必报", any("docgate" in p for p in scan_command_gates(ci_no_doc, cmd_gates)))
    ci_no_env = ci_cmd_good.replace('RUSTDOCFLAGS: "-D warnings"', 'RUSTDOCFLAGS: ""')
    bad = scan_command_gates(ci_no_env, cmd_gates)
    check("b669 docgate 缺 RUSTDOCFLAGS=-D warnings → 必报", any("docgate" in p and "RUSTDOCFLAGS" in p for p in bad))
    ci_doc_echo = ci_cmd_good.replace(
        "run: cargo doc --locked --no-deps --document-private-items",
        "run: echo cargo doc --locked --no-deps --document-private-items",
    )
    check("b669 echo 冒充 cargo doc → 必报", any("docgate" in p for p in scan_command_gates(ci_doc_echo, cmd_gates)))
    ci_doc_comment = ci_cmd_good.replace(
        "run: cargo doc --locked --no-deps --document-private-items",
        "# cargo doc --locked --no-deps --document-private-items",
    )
    check("b669 注释冒充 cargo doc → 必报", any("docgate" in p for p in scan_command_gates(ci_doc_comment, cmd_gates)))
    ci_no_workspace = ci_cmd_good.replace(
        "run: cargo test --locked -j 2 --workspace",
        "run: cargo test --locked --lib",
    )
    check(
        "b669 只用 cargo test --lib（非 workspace 超集）→ libtest 必报",
        any("libtest" in p for p in scan_command_gates(ci_no_workspace, cmd_gates)),
    )
    ci_no_vitest = ci_cmd_good.replace("run: npm run test:run", "run: echo vitest run")
    check("b669 缺 vitest 载体 → 必报", any("vitest" in p for p in scan_command_gates(ci_no_vitest, cmd_gates)))

    print(f"SYNTH_OK {checks} 条双向（门禁覆盖 / .sh 与 cargo/vitest 命令门禁 / 注释 echo 防伪 / 旗标同现 / 豁免活性 / 关键载体 / 采集面下限）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="CI 静态门禁覆盖守卫（GATES × ci.yml）")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    gates = extract_gates(RUN_GATES.read_text(encoding="utf-8"))
    if len(gates) < MIN_SCRIPT_GATES:
        print(f"FATAL 采集面塌陷：只从 GATES 提取到 {len(gates)} 条脚本门禁（< {MIN_SCRIPT_GATES}）")
        return 2
    cmd_gates = extract_command_gates(RUN_GATES.read_text(encoding="utf-8"))
    if len(cmd_gates) < 6:
        print(f"FATAL 采集面塌陷：只从 GATES 提取到 {len(cmd_gates)} 条非脚本命令门禁（< 6：fmt/clippy/docgate/libtest/migtest/vitest）")
        return 2
    ci_text = CI.read_text(encoding="utf-8")
    problems = scan(ci_text, gates) + scan_command_gates(ci_text, cmd_gates)
    if problems:
        print(f"CI_GATE_COVERAGE FAIL：{len(problems)} 条问题（GATES 脚本门禁 {len(gates)} 条 + 命令门禁 {len(cmd_gates)} 条）")
        for p in problems:
            print("  -", p)
        return 1
    print(
        f"CI_GATE_COVERAGE OK：GATES 脚本门禁 {len(gates)} 条 + 非脚本命令门禁 {len(cmd_gates)} 条"
        f"全部有 CI 载体或显式豁免（豁免 {len(EXEMPT)} 条）"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())