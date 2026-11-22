#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""指标序列必须有说明书：代码里 `# HELP` 注册的每一族，`deploy/README.md` 都得写明怎么读。

立项（b157，先量后写）：本批新增 `stepby_config_policy_*` / `stepby_token_binding_total`
两支，加上 b154/b156 的 `stepby_raw_cell_*` / `stepby_dashboard_read_total` / `stepby_ws_queue_*`
一共五族落进 `/metrics`，而 `deploy/README.md` 的指标族清单**一条都没有**（实测：
文档里 `stepby_` 只有资源闸、共享态、加密列三族 + 出站两族）。后果不是"少一段话"：
这些档位的设计取舍全在**方向**上——`min_remaining_frames` 取 min 不取均值、
`unreadable` 与 `null` 的动作相反、`stale_snapshot` 与 `never_read` 一个"别动配置"一个"查连通性"。
运维看见一个数却不知道它指向哪个动作，就等于没有观测面（AGENTS B.4 / A.2 的同一句话）。

口径（三条都实测过，不是设计出来的）：
- **采集面 = 代码侧的 `# HELP stepby_*` 行**（Prometheus 文本格式的权威注册点），
  而不是"人记得的族名清单"——清单会漂（72(a)），注册点不会：新增一族必然要写 HELP，
  否则 `/metrics` 自己就不合规。
- **只判方向 A**（有指标、没文档）。方向 B（文档写了代码里不存在的指标名）**刻意不做**：
  本仓的 `stepby_` 前缀同时是 Docker 网络名（`stepby_prod_net`）、Nginx upstream 名
  （`stepby_backend`）与数据卷名，判它需要一张"哪些 `stepby_` 不是指标"的豁免表，
  而那张表会吸收掉真信号——给一个结构上说不清的形状编豁免，正是 ⑯(c) 立过案的负资产。
- 文档侧只取 `deploy/README.md` 一份：这一份是"对外说明书"（部署者读的那本），
  `docs/` 下的设计文档不参与——把它们并进来会让"任何一句顺带提到指标名的散文"
  变成覆盖证据，判据随即失去牙齿。

面自证：HELP 序列数低于 `MIN_HELP_SERIES`、或 README 的 `stepby_` token 数低于
`MIN_DOC_TOKENS`、或两侧任一根读不到 ⇒ **EXIT=2**（拒绝判据）。
"扫不到"与"扫了且干净"必须在退出码上可区分（⑥/⑬）。
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
from pathlib import Path

# Windows 默认 GBK：忘切 UTF-8 会在第一条中文 print 上抛（"门禁发现问题"退化成"门禁自己崩了"）
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(ROOT, "stepby-axum", "src")
# b247 G1：代码侧采集面原本只扫根 crate 的 `stepby-axum/src`，漏掉 workspace 成员 crate
# （governance/migration）——而 Cargo.toml `[workspace] members` 明确含两者，且 dialect_audit /
# rust_hygiene_scan / iflet_ok_scan 早已按 workspace 全量取面。今天成员 crate 里没有 `# HELP`，
# 但"目录不在视野里"会在下一次把指标注册放进成员 crate 时静默漏判（同 b191/b246 判例）。
# 复用 prod_face 的 workspace 采集单源（带成员 crate 独立 fail-closed），根 crate rel 形状不变。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prod_face import workspace_prod_rust_files  # noqa: E402

AXUM_ROOT = os.path.join(ROOT, "stepby-axum")
DOC_REL = "deploy/README.md"

# HELP 注册点：`# HELP stepby_x …`。渲染代码里它在字符串里（`"# HELP stepby_x …"`），
# 所以这里**按文本匹配**而不是解析 Rust——解析器坏了会让判据恒绿（⑬ 的反面）。
RE_HELP = re.compile(r"# HELP (stepby_[a-z0-9_]+)")
RE_DOC_TOKEN = re.compile(r"stepby_[a-z0-9_]+")

SKIP_DIRS = {"integration_tests", "target", "node_modules"}
MIN_HELP_SERIES = 25  # 真实断面见 --selftest 的真树正控；下限取"少一半才算输入坏了"
MIN_DOC_TOKENS = 20


def help_series(src_dir: str, root: str) -> list[tuple[str, int, str]]:
    """代码侧采集面：全 `.rs` 的 `# HELP` 行 ⇒ (序列名, 相对路径, 行号) 三元组。

    返回逐条而不是集合：报告要点名"去哪本说明书的哪一页补"，而行号来自具体文件。
    `root` 必填、不取模块常量：合成夹具落在系统临时目录（Windows 上跨盘，
    `os.path.relpath(tmp_file, ROOT)` 直接抛 `ValueError` —— 本批第一次真跑自检就撞在它上面）。
    方向取"由调用方各给一次"而不是"捕获异常回落到绝对路径"：后者会让真树报告与夹具报告
    打出不一样形状的路径，而报告文案是要被自检断言的（⑯(a) 的产出侧）。
    """
    rows: list[tuple[str, int, str]] = []
    for base, dirs, files in os.walk(src_dir):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in sorted(files):
            if not name.endswith(".rs"):
                continue
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            with io.open(path, "r", encoding="utf-8", errors="replace") as fh:
                for i, line in enumerate(fh, 1):
                    for m in RE_HELP.finditer(line):
                        rows.append((m.group(1), rel, i))
    return rows


def help_series_workspace(axum_root: str) -> list[tuple[str, int, str]]:
    """本体代码侧采集面：全 workspace（根 + 成员 crate）生产 `.rs` 的 `# HELP` 行。

    与 `help_series` 共用 `RE_HELP` 与 rel 形状口径（`prod_face` 保证根 crate rel 以 `src/`
    开头、成员 crate 加目录前缀），只是文件来源从"单目录 os.walk"换成 workspace 单源。
    唯一判据仍是 RE_HELP——合成夹具继续走 `help_series`，不改其形状。
    """
    rows: list[tuple[str, int, str]] = []
    # 前缀由调用方给的 axum_root 派生，不硬编码 'stepby-axum'——合成夹具的 workspace
    # 根是临时目录名，写死会让真树对、夹具错（与 ②b『根由调用方给』同一条纪律）。
    prefix = os.path.basename(os.path.normpath(axum_root))
    for rel, path in workspace_prod_rust_files(Path(axum_root)):
        with io.open(path, "r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh, 1):
                for m in RE_HELP.finditer(line):
                    rows.append((m.group(1), f"{prefix}/{rel}", i))
    return rows


def doc_series(doc_path: str) -> set[str]:
    """文档侧采集面：README 里出现过的全部 `stepby_*` token（去重）。"""
    with io.open(doc_path, "r", encoding="utf-8", errors="replace") as fh:
        return set(RE_DOC_TOKEN.findall(fh.read()))


def coverage_missing(series: list[tuple[str, int, str]], documented: set[str]) -> list[str]:
    """方向 A 的纯判定：注册了却没说明书的族 ⇒ 逐条点名（每条带首个注册点）。

    抽成纯函数的理由与前言 ㉘ 同一条：本体、真树正控与合成用例必须共用同一份口径。
    """
    seen: dict[str, str] = {}
    for name, rel, line in series:
        if name not in documented and name not in seen:
            seen[name] = f"{name}（注册于 {rel}:{line}）⇒ deploy/README.md 未说明档位与动作方向"
    return sorted(seen.values())


def face_gaps(series: list[tuple[str, int, str]], documented: set[str]) -> list[str]:
    """两侧采集面的自证：扫少了不得读成"全部覆盖"。"""
    gaps = []
    names = {name for name, _rel, _line in series}
    if len(names) < MIN_HELP_SERIES:
        gaps.append(
            f"代码侧只取到 {len(names)} 族 `# HELP`（下限 {MIN_HELP_SERIES}）"
            "⇒ 采集面坏了，不得据此判文档缺失"
        )
    if len(documented) < MIN_DOC_TOKENS:
        gaps.append(
            f"`{DOC_REL}` 只取到 {len(documented)} 个 `stepby_` token（下限 {MIN_DOC_TOKENS}）"
            "⇒ 说明书面坏了（文件被截断或改名）"
        )
    return gaps


def run_real() -> int:
    if not os.path.isdir(AXUM_ROOT):
        print(f"[FATAL] workspace 根不存在：{AXUM_ROOT} ⇒ 本次不作数")
        return 2
    doc_path = os.path.join(ROOT, DOC_REL.replace("/", os.sep))
    if not os.path.isfile(doc_path):
        print(f"[FATAL] 说明书不存在：{DOC_REL} ⇒ 没有比对对象，本次不作数")
        return 2
    series = help_series_workspace(AXUM_ROOT)
    documented = doc_series(doc_path)
    names = sorted({name for name, _rel, _line in series})
    gaps = face_gaps(series, documented)
    if gaps:
        for g in gaps:
            print(f"[FATAL] {g}")
        return 2
    missing = coverage_missing(series, documented)
    print(
        f"采集面自证：代码侧 {len(names)} 族 `# HELP` / "
        f"说明书 {len(documented)} 个 `stepby_` token"
    )
    if missing:
        print(f"未说明的指标族 {len(missing)} 条：")
        for row in missing:
            print(f"  - {row}")
        print(
            f"\n[FAIL] 注册进 /metrics 却在 deploy/README.md 里没有档位与动作方向的族 = {len(missing)} 条"
            "⇒ 补文档（写明每档指向什么动作），**不是**把这一族从判据里去掉"
        )
        return 1
    print(f"✅ {len(names)} 族全部在 {DOC_REL} 里说明了怎么读")
    return 0


# ---------------------------------------------------------------- selftest

def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def synth_cases() -> tuple[int, list[str]]:
    import tempfile

    failed: list[str] = []
    n = 0

    def check(ok: bool, msg: str) -> None:
        nonlocal n
        n += 1
        if not ok:
            failed.append(f"{n:02d} {msg}")

    tmp = tempfile.mkdtemp(prefix="metricsdoc_synth_")
    src = os.path.join(tmp, "src")
    doc = os.path.join(tmp, "README.md")

    # 夹具必须达到面自证下限，否则测的是"输入坏了"而不是"文档缺一条"
    big = "\n".join(
        f'// line {i}\n// "# HELP stepby_synth_{i:03d} 说明"\n' for i in range(MIN_HELP_SERIES)
    )
    _write(os.path.join(src, "a.rs"), big)
    _write(
        doc,
        "\n".join([f"`stepby_synth_{i:03d}`" for i in range(MIN_HELP_SERIES)])
        + "\n" + "`stepby_prod_net` `stepby_backend` " * 3,
    )
    series = help_series(src, tmp)
    documented = doc_series(doc)

    check(len({s for s, _r, _l in series}) == MIN_HELP_SERIES, "正控：HELP 注册点必须逐行取到（取不到=解析器坏了）")
    check(face_gaps(series, documented) == [], f"正控：两侧采集面必须过下限，实得 {face_gaps(series, documented)}")
    check(coverage_missing(series, documented) == [], "全覆盖的夹具必须判干净（判红=比较式反了）")

    # ① 抽掉一族：只补一行说明不算"整族在册"的反证在下一条做
    drop = "stepby_synth_007"
    body = open(doc, encoding="utf-8").read().replace(f"`{drop}`", "`stepby_synth_pad`")
    _write(doc, body)
    missing = coverage_missing(series, doc_series(doc))
    check(
        len(missing) == 1 and drop in missing[0] and "a.rs" in missing[0],
        f"缺说明必须恰点名该族并给出注册点，实得 {missing}",
    )

    # ② 只写族名、整段被删（模拟"文档里提过一次但段落被摘"）——同一比较式，方向不变
    _write(doc, "`stepby_synth_pad`\n" + "x" * 100)
    missing2 = coverage_missing(series, doc_series(doc))
    check(
        len(missing2) == MIN_HELP_SERIES,
        f"说明书被清空必须报出全部 {MIN_HELP_SERIES} 族，实得 {len(missing2)}",
    )

    # ②b 路径必须相对**给定根**：夹具在系统临时目录（Windows 上与仓根跨盘），
    #     早先按模块常量算 relpath 时这里直接抛 ValueError —— 报错的是判据自己，
    #     而它的形状看起来像"用例失败"。这条把"根由调用方给"签成断言而不是靠跑通作证。
    rels = [rel for _n, rel, _l in series]
    check(
        all(rel.startswith("a.rs") or not os.path.isabs(rel) for rel in rels)
        and any(tmp.lower() not in rel.lower() for rel in rels),
        f"注册点路径必须是相对给定根的短路径，实得 {rels[:2]}",
    )

    # ③ 方向 B 的反证：文档多写一个代码里不存在的名字**必须不报**
    _write(
        doc,
        "\n".join(f"`stepby_synth_{i:03d}`" for i in range(MIN_HELP_SERIES)) + "\n`stepby_ghost_metric`",
    )
    ghost_doc = doc_series(doc)
    check(
        coverage_missing(series, ghost_doc) == [],
        "文档写了代码里不存在的名字必须**不判**（方向 B 刻意不做，判它等于逼出一张豁免表）",
    )
    check("stepby_ghost_metric" in ghost_doc, "正控：③ 的幽灵名字确实进了文档采集面（否则 ③ 是空跑）")

    # ④ 代码侧扫空 ⇒ 拒绝判据（"没扫到"与"扫了且干净"必须在退出码上分开）
    empty_src = os.path.join(tmp, "empty_src")
    os.makedirs(empty_src, exist_ok=True)
    _write(os.path.join(empty_src, "z.rs"), "// 没有任何 HELP\n")
    gaps = face_gaps(help_series(empty_src, tmp), ghost_doc)
    check(
        any("代码侧" in g for g in gaps),
        f"代码侧扫空必须拒绝判据并点名代码侧，实得 {gaps}",
    )

    # ⑤ 说明书面坏了 ⇒ 同样拒绝判据，且文案点名是文档那一侧坏了（不是代码）
    tiny_doc = os.path.join(tmp, "tiny.md")
    _write(tiny_doc, "`stepby_only_one`\n")
    gaps = face_gaps(series, doc_series(tiny_doc))
    check(
        any("deploy/README.md" in g for g in gaps) and not any("代码侧" in g for g in gaps),
        f"说明书截短必须只点说明书这一侧，实得 {gaps}",
    )

    # ⑥ 注释里的 HELP 也算注册点：这是刻意的（渲染代码里 HELP 本来就在字符串里，
    #    把它剔掉会让真族名从采集面上消失 = 判据恒绿的方向）
    note_src = os.path.join(tmp, "note_src")
    _write(
        os.path.join(note_src, "n.rs"),
        "// 说明文字里提到 `# HELP stepby_from_note 一次`\n" + big,
    )
    n_names = {s for s, _r, _l in help_series(note_src, tmp)}
    check(
        "stepby_from_note" in n_names,
        "注释里的 HELP 也进面（方向必须取『宁可多要求一条文档』，而不是按注释剔掉）",
    )

    # ⑦ b247 G1：workspace 成员 crate 里的 HELP 必须进面，而旧的单目录口径看不见。
    #    造一棵最小 workspace（根 crate src + 一个成员 crate），成员里放一个独有 HELP：
    #    - 单目录 help_series(root_src) 必须抓不到（旧判据=假绿）；
    #    - help_series_workspace 必须抓到（新判据生效），且 rel 带成员目录前缀。
    ws = os.path.join(tmp, "ws")
    ws_src = os.path.join(ws, "src")
    member_src = os.path.join(ws, "member", "src")
    os.makedirs(ws_src, exist_ok=True)
    os.makedirs(member_src, exist_ok=True)
    _write(os.path.join(ws, "Cargo.toml"), '[workspace]\nmembers = ["member"]\n')
    _write(os.path.join(ws_src, "lib.rs"), "// root\n")
    _write(os.path.join(member_src, "metrics.rs"), '// "# HELP stepby_from_member 说明"\n')
    old_names = {s for s, _r, _l in help_series(ws_src, ws)}
    new_rows = help_series_workspace(ws)
    new_names = {s for s, _r, _l in new_rows}
    check(
        "stepby_from_member" not in old_names,
        "反证：旧单目录口径看不见成员 crate 的 HELP（这正是 b247 G1 的假绿形态）",
    )
    check(
        "stepby_from_member" in new_names
        and any("/member/src/" in rel for _n, rel, _l in new_rows),
        f"workspace 口径必须抓到成员 crate 的 HELP 且 rel 带成员前缀，实得 {new_rows}",
    )

    import shutil

    shutil.rmtree(tmp, ignore_errors=True)
    return n, failed


def run_selftest() -> int:
    # 先跑合成，再跑真树正控：少了后者，"当前文档齐全"这句话没有任何东西作证（⑥）
    n, failed = synth_cases()
    real_series = help_series_workspace(AXUM_ROOT)
    real_doc = doc_series(os.path.join(ROOT, DOC_REL.replace("/", os.sep)))
    n += 1
    real_missing = coverage_missing(real_series, real_doc)
    if failed:
        for row in failed:
            print(f"SYNTH_FAIL: {row}")
        print(f"SYNTH_FAIL（{len(failed)}/{n} 条）")
        return 1
    if face_gaps(real_series, real_doc):
        print(f"SYNTH_FAIL: 真树采集面自证未过：{face_gaps(real_series, real_doc)}")
        return 1
    print(
        f"SYNTH_OK {n} 条双向；真树断面 {len({s for s, _r, _l in real_series})} 族 / "
        f"未说明 {len(real_missing)} 条（本体那一把负责判红，这里只证『取到了东西』）"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true", help="合成双向 + 真树正控；不带旗标即本体判定")
    args = ap.parse_args()
    return run_selftest() if args.selftest else run_real()


if __name__ == "__main__":
    sys.exit(main())
