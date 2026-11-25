#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""路径↔内容同源审计：抓"这个路径上的正文不是这个文件"的装配错误。

为什么必须有它
--------------
恢复装配从 7 个证据通道选正文，选错就会把**别的文件（甚至别的项目的文件）**的正文放到这个
路径上。这类错误编译器抓不到（YAML/JSON/markdown 不参与编译），但后果是交付物里的配置根本
不生效。首轮实测在 `deploy/helm/stepby/templates/` 抓到三条：`hpa.yaml` 装的是某外项目的
"Project memory index" markdown、`ingress.yaml` 是 Tauri 测试 JSON、`serviceaccount.yaml`
是 TS 桶文件 —— 三条全靠肉眼看首行才发现。

判据（每条都给可复核的理由，不做"感觉不对"）
--------------------------------------------
1. 结构判据：按扩展名解析（YAML 去 helm 模板占位后再解析；JSON 直解），解析失败或顶层键与
   文件类别不符（compose 必须有 services/include、CI workflow 必须有 jobs、Prometheus 规则
   必须有 groups、K8s 清单必须有 kind）⇒ FINDING。
2. 首行路径头判据：本仓约定源码/配置首行写 `// stepby-axum/src/x.rs` 这类自身路径。头里写的
   路径与实际路径不符 ⇒ FINDING（高信噪比：`migration/src/migrations/main.rs` 的残留副本
   就是靠这条暴露的）。
3. 外项目特征串：正文含其它项目专有标识（memory 索引、tauri 命令、别库的包名/路径）⇒ FINDING。
4. 类型错配：`.md` 里是一整份 JSON/YAML 配置、`.rs` 首行是 markdown 标题、`.vue` 无 template/
   script ⇒ FINDING。

用法
----
    python scripts/config_structure_audit.py [--root <目录>] [--gate] [--selftest]
`--root` 缺省 = 脚本所在仓库根（不再硬编码恢复树路径）。
`--selftest` 往临时副本注入 4 类损坏，断言**每一条都被抓到**且干净树不误报（防虚锁）。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import sys
import tempfile

try:
    import yaml as _yaml
except Exception:  # pyyaml 不是硬依赖：没有它时退化为"只做结构粗判"
    _yaml = None

# b258：Rust 顶层项判定委托 lib.rust_lex 单一事实源（与 prod_face / doc_num_guard / pgscan
# 同口径）——按 Rust 实在词法抹掉注释/字符串后判全文，替掉 `text[:4000]` 固定窗假红。
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from lib.rust_lex import rust_mask_noise  # noqa: E402

SEP = os.sep
SKIP_DIRNAME = {"node_modules", ".git", "dist", "target", "frontend-dist", "uploads", "data",
                "__pycache__", ".pw-browsers", "screenshots", ".cargo", "_cargo_target",
                ".workbuddy", "_scratch", ".tmp-dbg", "coverage", "playwright-report",
                "graphify-out", "backups"}
CODE_EXT = {".rs", ".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".vue", ".sh", ".ps1", ".bat"}
CFG_EXT = {".yml", ".yaml", ".json", ".toml"}

# 外项目专有标识：命中即"正文不属于本项目"级别的可复核证据
FOREIGN = [
    ("Project memory index", "别的项目的 MEMORY.md 索引头"),
    ("#[tauri::command]", "Tauri 命令宏（本仓无 tauri）"),
    ("client-integration-test", "外库的集成测试 feature"),
    ("pnpm --filter automation-client", "外库的包过滤命令"),
    ("recording_traces", "外库的录制产物目录"),
    ("src-tauri", "外库的 tauri 源码目录"),
    ("tongzi", "外项目名"),
    ("yebot", "外项目名"),
    ("bizbot", "外项目名"),
]

RE_HEADER_PATH = re.compile(
    r"^(?://|#|/\*\*?|<!--|;) ?([A-Za-z0-9_.\-/]+\.(?:rs|py|ts|tsx|js|mjs|cjs|vue|sh|ps1|yml|yaml|toml|json|sql|tera|html|css|bat))(?:[ \t*\-/]*\*/|-->)?\s*$"
)
RE_HOLE = re.compile(r"\{\{.*?\}\}", re.S)
HELM_TEMPLATE_HINT = re.compile(r"^\s*(apiVersion:|kind:|\{\{-|\{\{)")


def _rel(path: str, root: str) -> str:
    return os.path.relpath(path, root).replace(SEP, "/")


def _first_line(text: str) -> str:
    for line in text.split("\n"):
        if line.strip():
            return line.strip()
    return ""


def _yaml_load(text: str):
    """helm 模板里的 {{ ... }} 不是合法 YAML 值，先换成占位标量再解析。"""
    if _yaml is None:
        return "SKIP"
    patched = RE_HOLE.sub("helm_placeholder", text)
    try:
        return _yaml.safe_load(patched)
    except Exception as exc:
        return exc


def _jsonc_ok(text: str) -> bool:
    """按 JSONC 口径试解析：去 // 与 /* */ 注释、去尾逗号。字符串内的斜杠不得误伤。"""
    out, i, n, in_str, esc = [], 0, len(text), False, False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == '/' and i + 1 < n and text[i + 1] == '/':
            while i < n and text[i] != '\n':
                i += 1
            continue
        if c == '/' and i + 1 < n and text[i + 1] == '*':
            j = text.find('*/', i + 2)
            i = n if j < 0 else j + 2
            continue
        out.append(c)
        i += 1
    cleaned = re.sub(r",(\s*[}\]])", r"\1", "".join(out))
    try:
        json.loads(cleaned)
        return True
    except Exception:
        return False


def audit_file(path: str, rel: str, text: str) -> list[tuple[str, str]]:
    """返回 [(类别, 说明)]，空列表 = 该文件自洽。"""
    out: list[tuple[str, str]] = []
    ext = os.path.splitext(rel)[1].lower()
    head = _first_line(text)
    body_head = text.lstrip()

    # 2) 首行路径头
    #    口径：头里要么写"工作区根相对全路径"（stepby-axum/src/x.rs），要么写"子仓相对"
    #    （src/x.rs）。两种都按同一实际文件解，解不上才算不同源。
    #    不能只比 basename —— `migration/src/migrations/main.rs` 里写着
    #    `// stepby-axum/migration/src/main.rs` 的残留副本正是 basename 相同而路径不同，
    #    只比 basename 会把它放过去（它就是这么被发现的）。
    m = RE_HEADER_PATH.match(head)
    if m:
        actual = rel
        claimed = m.group(1).replace("\\", "/").lstrip("./")
        top = claimed.split("/")[0]
        if top in ("stepby-axum", "stepby-vue", "scripts", "docs", "deploy", ".github", ".vscode"):
            ok = claimed == actual or actual.endswith("/" + claimed) or claimed.endswith("/" + actual)
        else:
            ok = actual.endswith("/" + claimed) or claimed == actual
        if not ok:
            out.append(("header-path", f"首行自称 {claimed}，实际是 {actual}"))

    # 3) 外项目特征串——只看正文前 5 行（"这份文件是谁"的身份区）。
    #    扫全文会把合法的历史叙述误判成污染：`middleware/auth.rs` 里"yebot 时代前缀是 ybt_"
    #    是刻意留的迁移说明，`DECOUPLED-ARCHITECTURE.md` 里列的旧库名同理。身份区命中才是
    #    "整份正文来自别的文件"。
    probe = "\n".join([ln for ln in text.split("\n") if ln.strip()][:5])
    for sig, why in FOREIGN:
        if sig in probe:
            out.append(("foreign-project", f"正文开头含 {sig!r}（{why}）"))
            break

    # 1) 结构判据
    if ext in (".yml", ".yaml"):
        if "/templates/" in "/" + rel.replace(os.sep, "/") or rel.startswith("deploy/helm/"):
            # Helm 模板是**带 Go 模板的 YAML 超集**，普通解析器必然在 `{{- if ... }}`
            # 这类控制行上炸（占位替换会把整行变成裸标量）。它们的合法性由更强的两道判据
            # 负责：`helm lint --strict` 与 scripts/helm_render_matrix.py（真渲染 + 产物 YAML 解析）。
            # 这里只做"正文是不是装错了文件"的头部判据（foreign-project / header-path）。
            pass
        else:
            data = _yaml_load(text)
            if isinstance(data, Exception):
                out.append(("yaml-parse", f"YAML 解析失败：{str(data)[:120]}"))
            elif data is not None and data != "SKIP" and not isinstance(data, dict):
                out.append(("yaml-shape", f"顶层是 {type(data).__name__}，不是映射（YAML 配置至少是 map）"))
            elif isinstance(data, dict):
                keys = set(data.keys())
                base = os.path.basename(rel)
                if base.startswith("docker-compose") or base in ("compose.yml", "compose.yaml"):
                    if not (keys & {"services", "include", "volumes", "networks"}):
                        out.append(("yaml-shape", f"compose 编排缺 services/include（实际键：{sorted(keys)[:6]}）"))
                elif "/.github/workflows/" in "/" + rel:
                    if "jobs" not in keys:
                        out.append(("yaml-shape", f"CI workflow 缺 jobs（实际键：{sorted(keys)[:6]}）"))
                elif base in ("rules.yml", "alerts.yml") or "prometheus" in rel:
                    if "groups" not in keys:
                        out.append(("yaml-shape", f"Prometheus 规则缺 groups（实际键：{sorted(keys)[:6]}）"))
    elif ext == ".json":
        # b257：run-gates.py --log 写出的日志用 .json 扩展名但内容是**文本日志**（首行
        # `# interpreter=...` 是其固定自打前缀，见 run-gates.py:1941），且被 .gitignore
        # 的 `/_b[0-9]*` 排除——它们是验证留证，不是 JSON 配置。按**内容事实**识别并跳过
        # （合法 JSON 配置不可能以 `# interpreter=` 开头，零误伤；不按文件名列表补丁）。
        # 若不排除，每轮全量门禁都会因上一轮日志 selftest 假红（b252/b253 日志早已在报）。
        if head.startswith("# interpreter="):
            pass
        elif not head.startswith(("{", "[")):
            out.append(("json-shape", f"JSON 文件首行不是对象/数组：{head[:60]!r}"))
        else:
            try:
                json.loads(text)
            except Exception as exc:
                # tsconfig/eslintrc 一类是 JSONC（允许注释与尾逗号），按 JSONC 再试一次，
                # 仍失败才算真损坏——把"解析器口径"当判据会稳定误报（tsconfig.json 首跑就被冤枉过）
                if _jsonc_ok(text):
                    pass
                else:
                    out.append(("json-parse", f"JSON/JSONC 均解析失败：{str(exc)[:100]}"))
    elif ext == ".md":
        # 文档不可能以裸 `{`/`[` 开头（那是代码围栏外的形态）；一旦这样开头，基本就是
        # "整份 JSON 配置被当成正文写进了 .md"。能完整解析时把解析结果一并报出来。
        if head.startswith(("{", "[")):
            try:
                json.loads(text)
                out.append(("type-mismatch", "整份 JSON 配置被写进 .md（可完整解析）"))
            except Exception:
                out.append(("type-mismatch", f".md 以 JSON 形态开头：{head[:60]!r}"))
    elif ext == ".rs":
        if head.startswith("# ") or head.startswith("["):
            out.append(("type-mismatch", f".rs 首行是 markdown/JSON：{head[:60]!r}"))
        # b258：原判据取 `text[:4000]` 固定窗——带长 `//!` 模块文档 / SPDX 许可头 / 生成代码
        # 大注释的合法 .rs（实测 21KB 文档注释后才出现 pub fn）被稳定假红"找不到顶层项"，
        # 而注释里写了 `fn` 的文件又会假绿。委托 rust_mask_noise 抹掉全部注释与字符串后对
        # **全文**判断：位置无关、且注释不再能冒充顶层项（与 b241/b242/b245/b250 固定窗族
        # 同一收敛方向，本处是最后一个未接单源的脚本）。
        elif not re.search(
            r"\b(fn|impl|struct|enum|trait|mod|use|pub|const|static)\b", rust_mask_noise(text)
        ):
            out.append(("type-mismatch", ".rs 里找不到任何 Rust 顶层项"))
    elif ext == ".vue":
        if "<template" not in text and "<script" not in text:
            out.append(("type-mismatch", ".vue 无 <template>/<script"))

    # 代码文件装了纯 markdown 列表（memory 索引那类形态）
    if ext in CODE_EXT or ext in (".md",):
        if ext in CODE_EXT and head.startswith(("- [", "## ", "# Project")):
            out.append(("type-mismatch", f"代码/脚本文件首行是 markdown：{head[:60]!r}"))
    # 4) 台账类 .md 的"文件名 ↔ 正文标题"一致性（结构判据管不到 markdown）：
    #    quality-batch-73-2026-10-17.md 的正文却写着批次 71 或另一天的日期 ⇒ 正文是别的文件
    #    被装到了这个路径上（MFT 通道尤其容易名字/正文错配，helm 三条就是这么来的）。
    if ext == ".md":
        mb = re.search(r"batch-(\d{2,3})-(\d{4}-\d{2}-\d{2})", os.path.basename(rel))
        if mb:
            bn, bd = mb.group(1), mb.group(2)
            # b258：原判据取前 12 个非空行固定窗——正文标题因前言/长头落到第 13 行之后时
            # 错配假绿（合成实证：正文第 14 行写 `# 批次 71 台账 2026-10-17` ⇒ findings=[]）。
            # 改结构边界：**文档头区**（第一个 `## ` 二级标题之前）内的**标题形态行**
            # （`#{1,4} ` 开头）。批次台账的主标题恒在头区，而正文里的 `### 4.3 …一批 12 把`
            # 在第一个 `##` 之后、且非"批次N"形态，不会被误采。真树 192 份复验零误报。
            head_lines = []
            for ln in text.split("\n"):
                if re.match(r"^##\s", ln):
                    break
                head_lines.append(ln)
            head_titles = [ln for ln in head_lines if re.match(r"^#{1,4}\s", ln)]
            top = "\n".join(head_titles)
            # b217 G3：Python `\w` 含 CJK，`\b` 在 `批次71台账` 的 `1`|`台` 间不成立⇒批次号
            # 采不到、错配漏报（与 n_claim_check 的 N-K 边界同族）。尾部只拒数字连写。
            # b258：批次号前加行首/空白锚定——避免 `一批 12 把` 这类非标题批次表述被采成 12。
            other_batch = re.findall(r"(?:^|\s)批[次]?\s*(\d{2,3})(?![0-9])", top)
            other_date = re.findall(r"20\d{2}-\d{2}-\d{2}", top)
            if other_batch and bn.lstrip("0") not in {b.lstrip("0") for b in other_batch}:
                out.append(("md-title", f"文件名是批次 {bn}，正文标题却是批次 {other_batch[:3]}"))
            if other_date and bd not in other_date and len(other_date) == 1:
                out.append(("md-title", f"文件名日期 {bd}，正文唯一日期却是 {other_date[0]}"))
    return out


def walk(root: str):
    for dp, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRNAME]
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext not in CODE_EXT and ext not in CFG_EXT and ext != ".md":
                continue
            yield os.path.join(dp, f)


def run(root: str) -> list[dict]:
    findings = []
    for path in walk(root):
        rel = _rel(path, root)
        if rel == "scripts/config_structure_audit.py":
            continue  # 本工具的 FOREIGN 表里就写着那些特征串，自扫必然命中自己的源码
        try:
            text = io.open(path, encoding="utf-8", errors="replace").read()
        except OSError as exc:
            findings.append({"file": rel, "kind": "unreadable", "detail": str(exc)[:80]})
            continue
        for kind, detail in audit_file(path, rel, text):
            findings.append({"file": rel, "kind": kind, "detail": detail})
    return findings


SELFTEST_CASES = [
    # (相对路径, 注入内容, 期望抓到的类别)
    ("deploy/helm/stepby/templates/hpa.yaml", "# Project memory index\n\n- [x](a.md) — 说明\n", "foreign-project"),
    ("deploy/prometheus/bad.yml", "apiVersion: apps/v1\nkind: Deployment\n  bad indent: [\n", "yaml-parse"),
    ("stepby-axum/src/wrong_header.rs", "// stepby-axum/src/other_name.rs\npub fn a() {}\n", "header-path"),
    ("stepby-vue/src/Bad.vue", "export const x = 1\n", "type-mismatch"),
    ("docs/blob.json.md", '{"a": 1, "b": [1,2,3]}' + "\n// 填充长度\n" * 40, "type-mismatch"),
    ("docs/optimization/quality-batch-73-2026-10-17.md",
     "# 批次七十一质量台账（2026-10-15）\n\n正文与文件名不同源。\n", "md-title"),
    # b217 G3：批次号紧邻 CJK（`批次71台账`）必须采到，与带空格排版结论一致
    ("docs/optimization/quality-batch-73-2026-10-18.md",
     "# 批次71台账\n\n此处正文批次号与文件名（73）不符。\n", "md-title"),
    # b258 固定窗假绿：正文主标题落在第 14 行（旧前 12 非空行窗够不到）⇒ 错配必须抓到
    ("docs/optimization/quality-batch-99-2026-10-27.md",
     "# 质量台账 b99\n" + "正文占位行\n" * 12 + "# 批次 71 台账 2026-10-17\n", "md-title"),
    # b258 固定窗假红：长 `//!` 模块文档（21KB）后才出现 pub fn——合法 .rs 不得报
    # 放在 CLEAN 对照；这里放的是"整份文件只有注释、没有任何顶层项"的真损坏正控。
    ("stepby-axum/src/only_comments.rs", "// no item\n" + "//! doc line\n" * 500, "type-mismatch"),
    # b257 负控：确属坏 JSON（首行既非 `{[` 也非门禁日志标记）仍必须报——防止豁免把
    # "所有非 JSON 开头的 .json" 一并放过（那样真损坏配置会假绿）。
    ("config/bad.json", "# just a comment\nnot json at all\n", "json-shape"),
]


SELFTEST_CLEAN = [
    # 对照组：合法形态必须"一条不报"，否则说明判据在造噪（tsconfig 是 JSONC，不是坏 JSON）
    ("stepby-vue/tsconfig.json",
     '{\n  "compilerOptions": {\n    // 严格性\n    "strict": true,\n    "paths": { "@/*": ["src/*"] },\n  }\n}\n'),
    ("deploy/helm/stepby/templates/ok.yaml",
     'apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: {{ include "stepby.fullname" . }}\ndata:\n  a: "1"\n'),
    # b257：run-gates --log 产物（文本日志用 .json 扩展名、被 gitignore 的 /_b[0-9]* 排除）
    # 不得被当坏 JSON 误报——这是起点全量门禁 cfgstruct 唯一 FAIL 的根因。
    ("_b257_baseline.json",
     "# interpreter=C:\\python.exe node=C:\\node.exe\n\n=== gatesynth ===\nSYNTH_OK\n"),
    # b258 固定窗假红回归：>4000 字符的合法 //! 模块文档后才出现顶层项，不得报
    ("stepby-axum/src/long_doc.rs",
     "\n".join("//! 模块文档说明 " + str(i) for i in range(300)) + "\npub fn real_item() {}\n"),
    # b258 md-title 固定窗回归：正文主标题在头区第 14 行、批次号与文件名一致 ⇒ 不得报
    ("docs/optimization/quality-batch-100-2026-11-01.md",
     "# 质量台账 b100\n" + "正文占位行\n" * 12 + "# 批次 100 台账 2026-11-01\n"),
]


def selftest(root: str) -> int:
    """损坏样本必须全部被抓到；同时干净树的一条真实文件不得被误判。"""
    tmp = tempfile.mkdtemp(prefix="cfgaudit-selftest-")
    try:
        misses = []
        for rel, content, expect in SELFTEST_CASES:
            # b186：缺 PyYAML 时 yaml-parse 判据**没有跑**，selftest 不得把它当成
            # "工具坏了"而 FAIL（那是环境缺位，不是判据失实）；但必须在 main() 里
            # fail-closed（EXIT=2 UNRUN）。这里显式跳过该类并在结尾注明。
            if expect == "yaml-parse" and _yaml is None:
                continue
            p = os.path.join(tmp, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            io.open(p, "w", encoding="utf-8", newline="\n").write(content)
            got = audit_file(p, rel, content)
            kinds = {k for k, _ in got}
            if expect not in kinds:
                misses.append(f"{rel}: 期望 {expect}，实际 {sorted(kinds) or '一条不报'}")
        for rel, content in SELFTEST_CLEAN:
            bad = audit_file(os.path.join(tmp, *rel.split("/")), rel, content)
            if bad:
                misses.append(f"对照（合法形态）{rel} 被误判：{bad}")
        # 对照组：干净树里取一个已知自洽文件，不得报任何判据
        control = os.path.join(root, "scripts", "recovery_gap.py")
        if os.path.exists(control):
            ctrl = audit_file(control, "scripts/recovery_gap.py",
                              io.open(control, encoding="utf-8", errors="replace").read())
            bad = [f"{k}:{d[:60]}" for k, d in ctrl if k in ("foreign-project", "type-mismatch", "yaml-parse")]
            if bad:
                misses.append("对照组（干净文件）被误判：" + "; ".join(bad))
        # b186：selftest 自身也必须能证明"缺 PyYAML ⇒ yaml-parse 判据确实没跑"
        # （这样 main() 的 EXIT=2 闸才有事实基础，不是凭空 fail-closed）
        yaml_note = ""
        if _yaml is None:
            probe = audit_file(
                os.path.join(tmp, "deploy/prometheus/bad.yml"),
                "deploy/prometheus/bad.yml",
                "jobs: [[[ bad",
            )
            if any(k == "yaml-parse" for k, _ in probe):
                misses.append("缺 PyYAML 时坏 YAML 竟报了 yaml-parse（口径不一致）")
            yaml_note = "（缺 PyYAML：yaml-parse 1 类本轮跳过，main() 走 EXIT=2 fail-closed）"
        if misses:
            print("SELFTEST FAIL（判据不成立 ⇒ 上面的报告不可信）：")
            for m in misses:
                print("   ✘ " + m)
            return 1
        print(f"SELFTEST OK：{len(SELFTEST_CASES)} 类损坏全部被抓到，干净对照不误报{yaml_note}")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="路径↔内容同源审计")
    # 默认审"本仓"：从脚本位置反推仓库根（此前硬编码 C:\stepby-restore\merged，
    # 工作区迁回 D:\Projects\stepby 后会一直审一棵过期树——门禁给出的是假绿）。
    ap.add_argument(
        "--root",
        default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    )
    ap.add_argument("--gate", action="store_true", help="有 FINDING 即退出码 1")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--show", type=int, default=200)
    args = ap.parse_args()

    if args.selftest:
        return selftest(args.root)

    # b186 fail-closed：PyYAML 是 scripts/requirements.txt 声明的硬依赖，缺它时 _yaml_load
    # 返回 "SKIP" ⇒ 所有 .yaml/.yml 的 yaml-parse / yaml-shape / compose 缺 services /
    # CI 缺 jobs / Prometheus 缺 groups 全部静默跳过，报告照打"无 FINDING —— 全部自洽"。
    # "读不出来"被折叠成"没有缺陷"是本仓前言反复禁止的假绿。缺解析器 = 本轮判据没跑，
    # 一律 EXIT=2（UNRUN：本轮不作数），绝不返回 0 冒充通过。selftest 在上方已先行返回，
    # 不受此闸影响（自检夹具自己注入 _yaml）。
    if _yaml is None:
        print(
            "[FATAL] 缺 PyYAML（scripts/requirements.txt 已声明），YAML 结构判据本轮没有跑"
            " ⇒ 本轮不作数（EXIT=2 UNRUN），不是『通过』",
            file=sys.stderr,
        )
        return 2

    # b187 fail-closed（采集面下限）：b186 已堵"缺 PyYAML"，但没堵"walk() 产 0 文件"——
    # --root 指错、或 SKIP_DIRNAME/CFG_EXT/CODE_EXT 被改坏使采集面塌成 0 时，findings 也为空，
    # 报告照打"全部自洽"并返回 0 ⇒ "没扫到"被读成"没有缺陷"（同族假绿）。全树实测 3500+ 文件，
    # 下限取 1000（远低于真实值、足以挡住塌成 0 或个位数；正常增删百来个文件不会误触发）。
    scanned = sum(1 for _ in walk(args.root))
    if scanned < 1000:
        print(
            f"[FATAL] 采集面只有 {scanned} 个文件（下限 1000）——本轮判据没跑够（--root 指错"
            " 或目录/扩展名过滤被改坏），本轮不作数（EXIT=2），不是『全部自洽』",
            file=sys.stderr,
        )
        return 2

    findings = run(args.root)
    by_kind: dict[str, list[dict]] = {}
    for f in findings:
        by_kind.setdefault(f["kind"], []).append(f)
    print("=" * 78)
    print(f"路径↔内容同源审计：{args.root}")
    if not findings:
        print("  无 FINDING —— 全部文件的正文与路径/类型自洽")
        return 0
    for kind in sorted(by_kind):
        rows = by_kind[kind]
        print(f"\n  [{kind}] {len(rows)} 条")
        for r in rows[: args.show]:
            print(f"     - {r['file']}  |  {r['detail']}")
    print("-" * 78)
    print(f"CONFIG_AUDIT FINDING {len(findings)} 条 / {len(set(r['file'] for r in findings))} 个文件")
    return 1 if args.gate else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        # b337：stderr 同口径。只切 stdout 时，FATAL/诊断走 stderr 仍是 GBK，
        # 被父进程按 UTF-8 捕获会 UnicodeDecodeError，整段输出变成空串。
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
