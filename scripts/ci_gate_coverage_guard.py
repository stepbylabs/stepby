#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CI 静态门禁覆盖守卫（b664）。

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

1. 从 `scripts/run-gates.py` 的 `GATES` 声明里 AST 提取每条门禁的脚本路径与脚本后的
   参数旗标（`--selftest` / `--gate` / `--strict-docs` 等）。
2. 对每条 GATES 门禁，要求 `.github/workflows/ci.yml` 的某一行同时出现该脚本 basename
   与同组全部旗标；无旗标的本体门禁不得被同一脚本的 `--selftest` 行冒充。
3. 只在确实需要运行库 / 浏览器 / 未提交 diff / 外部日志数据的门禁上允许豁免，
   豁免表逐条写理由且必须与 GATES 活性对账（GATES 里删了门禁，豁免仍留着 ⇒ 红）。
4. 断言关键 CI 载体自身仍在：覆盖守卫自检/本体、checkout/lockfile 守卫、
   dangling 审计、graphify、独立写链路探针（冷启动 job 调用 `ci_zero_config_write_smoke.py`）。
5. L3 采集面自证：提取到的 GATES 脚本数必须 ≥ 120（低于此说明 AST 结构变了或清单被删空，
   「没扫到」不得读成「全都在 CI 里」）。

用法：
    python scripts/ci_gate_coverage_guard.py             # 本体（真树 GATES × ci.yml）
    python scripts/ci_gate_coverage_guard.py --selftest  # 合成夹具双向自检
"""
from __future__ import annotations

import argparse
import ast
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
                (i for i, a in enumerate(args) if a.endswith((".py", ".mjs", ".js")) or a == "node_modules/eslint/bin/eslint.js"),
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
    print(f"SYNTH_OK {checks} 条双向（门禁覆盖 / 旗标同现 / 豁免活性 / 关键载体 / 采集面下限）")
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
    problems = scan(CI.read_text(encoding="utf-8"), gates)
    if problems:
        print(f"CI_GATE_COVERAGE FAIL：{len(problems)} 条问题（GATES 脚本门禁 {len(gates)} 条）")
        for p in problems:
            print("  -", p)
        return 1
    print(f"CI_GATE_COVERAGE OK：GATES 脚本门禁 {len(gates)} 条全部有 CI 载体或显式豁免（豁免 {len(EXEMPT)} 条）")
    return 0


if __name__ == "__main__":
    sys.exit(main())