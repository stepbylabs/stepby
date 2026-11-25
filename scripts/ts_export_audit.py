#!/usr/bin/env python3
"""ts-rs 导出清单可达性审计（批七十六新增，常驻门禁）。

## 为什么要有它

`stepby-axum/src/bin/export_ts.rs` 的根清单只列「根」类型，靠 `TS::export_all` 递归带出
依赖。文件头注释早就写了"若非既有类型的依赖，必须在此登记一行，否则 `cargo ts` 会静默
漏导"——但**没有任何机械判据**，于是实测漏了 16 个（占 `export_to` 声明总数 20%）：
`cargo ts` 只写 64 个文件，另外 16 个 `.ts` 只能等 `cargo test` 的 derive 兜底才刷新。
后果是真实的两级：

1. 改实体注释/字段后跑 `cargo ts`，类型仍是旧的（本轮 `SysFlowLog.ts` 亲历）；
2. CI/发布链路若只跑 `cargo ts`，前端拿到的就是过期契约——而且**编译与测试都不会报**。

## 判据（四条，全部机械）

- **A 漏导**：`src/**/*.rs` 里 `#[ts(export…)]` 声明的期望 `.ts` 名集合（含"写了
  `export_to`"与"只写 `export`、按类型名/rename 落盘"两种形态）⊄ 实出集合 ⇒ 红；
- **B 陈旧产物**：前端 `src/types/api/generated/` 里存在、但既无声明也不被实出覆盖的
  `.ts` ⇒ 红（类型被删/改名后留下的孤儿，前端可能仍在 import）；
- **C 计数漂移**：信息性输出 `声明/实出/入库/可比对正文` 四个数，便于跨批次比差值；
- **D 内容漂移**（批八十八新增）：新旧两侧**同名**的 `.ts` 正文必须逐字相同（只归一行尾）⇒
  不同即红，并给出"差在第几行、两侧各是什么"。这一腿补的是 A/B 的结构性盲区：
  A/B 只看名字，所以"Rust 结构体加了字段而 `.ts` 没重导"在旧判据下**照常绿**，
  而前端拿旧类型写的代码编译通过、运行期读到 `undefined`——b76 记过这件事（`SysFlowLog.ts`）
  却只留了 A/B 两条，D 那半一直没载体。
  下限闸：两侧同时存在的类型不足 60 个 ⇒ 判"采集面塌陷"（红），不得读成"没有漂移"。
  不做空白折叠的理由见 `normalize_ts` 的注释（与 b85 ⑰ 那条不冲突，两处工具链不同）。

## 用法

    python scripts/ts_export_audit.py                  # 走 `cargo run --bin export_ts`（与 cargo ts 同通道）
    python scripts/ts_export_audit.py --build          # 先 `-j 4` 串行构建再跑（CI 用）
    python scripts/ts_export_audit.py --selftest       # 判据自证伪（必须能抓到人为坏例）

cargo 取不到时**硬退出 2**（"没跑"与"跑了且干净"必须可区分，前言 ②）；
导出目录解析失效、`[env]` 未注入、可比对类型不足 60 个同样硬失败，绝不写成通过。
"""

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
# b337：stderr 同口径（只切 stdout 时诊断走 GBK，父进程按 UTF-8 捕获会整段丢）
sys.stderr.reconfigure(encoding="utf-8")

# b279：全 workspace 生产 Rust 采集面单源（与 sensitive_route_audit / iflet_ok_scan /
# placeholder_flag_scan 同口径）。成员 crate 的 #[ts(export)] 类型此前逃过声明集 ⇒
# 漏导/误判孤儿无人看见。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prod_face import workspace_prod_rust_files  # noqa: E402
from pathlib import Path  # noqa: E402

AXUM = "stepby-axum"
VUE = "stepby-vue"
GEN_DIR = os.path.join(VUE, "src", "types", "api", "generated")
TS_BLOCK = re.compile(r"^[ \t]*#\[ts\(([^)]*?)\)\]", re.S | re.M)
EXPORT_TO = re.compile(r'export_to\s*=\s*"([^"]+\.ts)"')
RENAME = re.compile(r'\brename\s*=\s*"([^"]+)"')
DECL = re.compile(r"pub\s+(?:struct|enum|type)\s+([A-Za-z0-9_]+)")


def scan_declarations(src: str, rel: str) -> dict:
    """扫单个源文件里的 `#[ts(export…)]`，返回 {期望 .ts 名: 相对路径}。"""
    out = {}
    for m in TS_BLOCK.finditer(src):
        blk = m.group(1)
        if not re.search(r"\bexport\b", blk):
            continue
        t = EXPORT_TO.search(blk)
        if t:
            out[t.group(1)] = rel
            continue
        decl = DECL.search(src[m.end(): m.end() + 600])
        if not decl:
            raise SystemExit(
                f"[ts_export_audit] {rel} 有一处 `#[ts(export…)]` 后面接不到类型声明，"
                "声明集无法穷举 ⇒ 本次审计不成立（不得当成通过）"
            )
        rn = RENAME.search(blk)
        out[(rn.group(1) if rn else decl.group(1)) + ".ts"] = rel
    return out


def declared_targets(root: str) -> dict:
    """src 里所有 `#[ts(export…)]` 类型的期望 .ts 名 → 源文件（相对路径，便于报错定位）。

    两种落盘形态都算"声明集"，否则第二类漏导永远看不见：
    - 写了 `export_to = "X.ts"`：文件名来自属性（entity 侧一律这种，配 rename 改名）；
    - 只写 `export`：文件名 = `rename` 值或 Rust 类型名。批七十六实测这类有 13 个，
      其中 6 个既不在根清单、也不在 export_to 声明里，只能靠 `cargo test` 刷出来——
      只数 export_to 时它们会被误判成"陈旧孤儿产物"，扩了声明集才归位为"漏导"。

    锚点必须限定行首（`^[ \\t]*#\\[ts\\(`）：`src/bin/export_ts.rs` 的文件头注释里写着
    "新增带 `#[ts(export)]` 的类型"，按裸子串匹配会把这句散文当成一个导出类型。
    """
    # b279：改用全 workspace 生产 Rust 单源。旧实现 `glob(base/"**/*.rs")` 只扫根 crate
    # src，成员 crate（governance/migration）里 `#[ts(export)]` 类型的声明永久不可见——它
    # 漏导不会被 A 腿报，其产物还会被 B 腿误判成"陈旧孤儿"。单源返回的 rel 已带成员前缀，
    # 与既有报告的"相对仓根"口径一致；每个成员的 fail-closed 由单源内部保证。
    out = {}
    axum_root = Path(root) / AXUM
    for rel, path in workspace_prod_rust_files(axum_root):
        try:
            src = path.read_text(encoding="utf-8")
        except OSError as e:  # 读不到输入不得当成通过
            raise SystemExit(f"[ts_export_audit] 读取 {path} 失败: {e}")
        out.update(scan_declarations(src, rel))
    return out


def cargo_env_declarations(root: str) -> dict:
    """读 `.cargo/config.toml` 的 `[env]` 表（只取 `KEY = "value"` 与 `KEY = { value = "…" }`）。

    存在的理由：`[env]` **只有经 cargo 启动子进程时才注入**。批八十八第一次真跑 D 腿就是直接
    `target/debug/export_ts.exe` 起的，于是 `TS_RS_LARGE_INT = "number"` 没生效，72 个类型的
    `i64` 全被导成 `bigint` ⇒ 判据红在**自己的启动方式**上，报的却是"前端契约陈旧"。
    与 b85 ⑰（cargo fmt 折行被当成事实）同族：判据把工具链的注入通道当成了不存在。
    """
    path = os.path.join(root, AXUM, ".cargo", "config.toml")
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        return cargo_env_from_text(fh.read())


def cargo_env_from_text(text: str) -> dict:
    """从 `.cargo/config.toml` 文本解析 `[env]` 表（纯函数，便于 selftest 双向证伪）。

    b217 G2 同类横查：段头 `line == "[env]"` 与 config_parity 的段正则同族——带行尾注释
    （`[env] # 环境变量`）时整段漏识、注入自证失效却报"前端契约陈旧"。这里统一先剥
    引号感知的行尾注释再认段，与 config_parity `_toml_code_line` 同源口径。
    """
    out = {}
    in_env = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # 段头：剥行尾注释后判 `[env]`（值可能是 `{ value = "..." # note }`，此处只判段名）
        if line.startswith("["):
            head = re.sub(r"\s+#.*$", "", line).strip() if not line.startswith('[["') else line
            in_env = head == "[env]"
            continue
        if not in_env or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        m = re.search(r'value\s*=\s*"([^"]*)"', val)
        if m:
            out[key] = m.group(1)
        elif val.startswith('"') and val.endswith('"'):
            out[key] = val[1:-1]
    return out


def assert_export_ran_under_cargo_env(produced: dict, env_decl: dict) -> None:
    """产出侧必须证明"[env] 真的注入了"，否则整条审计的结论都是错的尺（前言 ⑬ 的输入自证）。"""
    large = env_decl.get("TS_RS_LARGE_INT")
    if not large:
        return
    bad = [n for n, t in produced.items() if re.search(r"\bbigint\b", t)]
    if large == "number" and bad:
        raise SystemExit(
            f"[ts_export_audit] 导出结果里出现 bigint，而 .cargo/config.toml 声明 "
            f"TS_RS_LARGE_INT=\"number\"（{len(bad)} 个类型受影响，例如 {bad[0]}）⇒ "
            "导出器不是经 cargo 启动的，`[env]` 未注入。这是**判据自己的输入坏了**，"
            "不得据此判前端契约陈旧；请确认本脚本走的是 `cargo run --bin export_ts`。"
        )


def run_exporter(root: str, build_first: bool = False) -> dict:
    """把 export_ts 指向一个临时导出目录跑一遍，返回**文件名 → 文件正文**的字典。

    批八十八加第二条腿时把返回值从"文件名集合"改成"正文映射"：只看名字的审计能发现
    "漏导/孤儿"，看不见"同一个名字、内容已经不是这一份"——那正是 b76 记过却没有机械判据的
    那一半（`SysFlowLog.ts`：改了实体注释跑完 `cargo ts`，类型文件仍是旧的）。

    启动方式必须是 `cargo run --bin export_ts`（与开发者用的 `cargo ts` 同一通道）：
    `.cargo/config.toml` 的 `[env]` 只有经 cargo 才注入，直接跑二进制会让 `TS_RS_LARGE_INT`
    缺失、i64 全导成 `bigint`，判据就会红在自己的启动方式上。
    `TS_RS_EXPORT_DIR` 由本函数显式塞进环境：cargo 的 `[env]` 默认 `force = false`，
    **已存在的环境变量优先**，所以临时目录不会被 config 里的正式导出目录覆盖。
    """
    tmp = tempfile.mkdtemp(prefix="ts_export_audit_")
    try:
        env = dict(os.environ)
        env["TS_RS_EXPORT_DIR"] = tmp
        env.setdefault("CARGO_TERM_COLOR", "never")
        if build_first:
            build = subprocess.run(
                ["cargo", "build", "--bin", "export_ts", "-j", "4"],
                cwd=os.path.join(root, AXUM),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if build.returncode != 0:
                tail = (build.stdout + build.stderr).strip().splitlines()[-3:]
                raise SystemExit(f"[ts_export_audit] 构建失败（退出 {build.returncode}）：{' | '.join(tail)}")
        proc = subprocess.run(
            ["cargo", "run", "--quiet", "--bin", "export_ts"],
            cwd=os.path.join(root, AXUM),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
        if proc.returncode != 0:
            raise SystemExit(
                f"[ts_export_audit] export_ts 退出 {proc.returncode}：{' | '.join(tail)}"
            )
        produced = {}
        for f in sorted(os.listdir(tmp)):
            if not f.endswith(".ts"):
                continue
            with open(os.path.join(tmp, f), "r", encoding="utf-8") as fh:
                produced[f] = fh.read()
        # 防御：临时目录里必须真有产物，否则"0 个文件"会被差集判成"全都漏导"这种误导性结论
        if not produced:
            raise SystemExit(
                "[ts_export_audit] export_ts 声称成功但临时导出目录为空 ⇒ 导出目录解析失效，"
                "本次审计不成立（不得当成通过）"
            )
        assert_export_ran_under_cargo_env(produced, cargo_env_declarations(root))
        return produced
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def read_bodies(gen_dir: str) -> dict:
    """读前端库内的 committed 正文（缺目录/读不到即抛，不得返回空集让判据空转）。"""
    out = {}
    for f in sorted(os.listdir(gen_dir)):
        if not f.endswith(".ts"):
            continue
        with open(os.path.join(gen_dir, f), "r", encoding="utf-8") as fh:
            out[f] = fh.read()
    return out


def normalize_ts(text: str) -> str:
    """只归一行尾差异（Windows 检出 core.autocrlf 会把 .ts 变成 CRLF）。

    **刻意不做别的归一**：ts-rs 的正文（含由 Rust 文档注释翻下来的那段）就是契约本身，
    把空白折叠掉就等于把"文档改了但没重导"这一族重新藏起来。与 b85 ⑰ 那条"生成物的陈旧性
    只能判语义"并不冲突：那把锁针对的是**会被 cargo fmt 反复重排**的 Rust 常量，而这里的两侧
    都由同一个 ts-rs 版本产出，唯一的合法动作就是重跑 `cargo ts` 并一并提交。
    """
    return text.replace("\r\n", "\n").rstrip()


def first_diff(a: str, b: str) -> str:
    """给出"差在第几行、两侧各是什么"的一行摘要（只看非空行，报号仍按真实行号）。"""
    la, lb = a.split("\n"), b.split("\n")
    for i in range(max(len(la), len(lb))):
        x = la[i] if i < len(la) else "（此处无内容）"
        y = lb[i] if i < len(lb) else "（此处无内容）"
        if x.strip() != y.strip():
            return f"第 {i + 1} 行 库内=«{x.strip()[:90]}» / 新导=«{y.strip()[:90]}»"
    return "仅尾部空白差异"


def audit(declared: dict, produced, gen_files: set, gen_dir: str, committed: dict = None) -> list:
    """返回 FINDING 文本列表（空 = 通过）。纯函数，selftest 与真实跑共用同一实现。

    `produced` 兼容"文件名集合"与"文件名→正文字典"两种输入：只有拿到正文时才跑 D 腿，
    这样既有的 A/B 夹具不必全部重写，而真实跑一定带正文（漏带会被下面的下限闸抓住）。
    """
    findings = []
    produced_names = set(produced)
    produced_text = produced if isinstance(produced, dict) else {}
    missing = sorted(set(declared) - produced_names)
    if missing:
        findings.append(
            "A 漏导（声明了 export_to 但 export_ts 写不出来 ⇒ 须在 export_ts.rs 根清单登记）:"
        )
        for name in missing:
            findings.append(f"    {name:32} 声明于 {declared.get(name, '?')}")
    stale = sorted(gen_files - set(declared) - produced_names)
    if stale:
        findings.append(
            "B 陈旧产物（前端库里存在，但既无 export_to 声明也不由 export_ts 写出 ⇒ 类型已删/改名）:"
        )
        for name in stale:
            findings.append(f"    {gen_dir}/{name}")
    if committed is None:
        return findings
    # ---- D 内容漂移：同一个名字，两边正文必须一致 ----
    # 这一腿存在的理由（b88 取证）：A/B 只看名字，所以"Rust 结构体加了字段、.ts 没重导"
    # 在旧判据下**照常绿**——而前端拿旧类型写的代码编译通过、运行期读到 undefined。
    both = sorted(set(produced_text) & set(committed))
    if len(both) < 60:
        findings.append(
            f"D 采集面塌陷（新旧两侧同时存在的类型只有 {len(both)} 个，下限 60）⇒ "
            "导出目录/读取面定位失效，本条不成立（不得当成通过）"
        )
        return findings
    drift = []
    for name in both:
        new = normalize_ts(produced_text[name])
        old = normalize_ts(committed[name])
        if new != old:
            drift.append(f"    {gen_dir}/{name} — {first_diff(old, new)}")
    if drift:
        findings.append(
            f"D 内容漂移（{len(drift)} 个类型的库内正文与新导不一致 ⇒ 跑 `cargo ts` 并把 .ts 一并提交；"
            "改 Rust 类型而不同步契约，前端只会读到 undefined，编译与测试都不报）:"
        )
        findings.extend(drift[:20])
        if len(drift) > 20:
            findings.append(f"    …另有 {len(drift) - 20} 个（同一动作一次做完）")
    return findings


def selftest() -> int:
    """判据自证伪：坏例必须被抓到，好例必须放行（防恒真/恒假锁）。"""
    declared = {"SysFlowLog.ts": "src/entity/sys_flow_log.rs", "UserVo.ts": "src/service/x.rs"}
    # ① 人为把 SysFlowLog 从实出集合里拿掉 ⇒ 必须报 A
    findings = audit(declared, {"UserVo.ts"}, {"UserVo.ts"}, "gen")
    assert any(f.startswith("A 漏导") for f in findings), "A 判据失效：漏导没被抓到，门禁是摆设"
    assert any("SysFlowLog.ts" in f for f in findings), "A 判据未点出具体类型"
    # ② 补齐后必须转绿 ⇒ 证明上一条不是恒假
    findings = audit(
        declared, {"UserVo.ts", "SysFlowLog.ts"}, {"UserVo.ts", "SysFlowLog.ts"}, "gen"
    )
    assert findings == [], f"对照组应为绿，实际: {findings}"
    # ③ 库里多一个既无声明也不产出的 .ts ⇒ 必须报 B
    findings = audit(declared, {"UserVo.ts", "SysFlowLog.ts"}, {"UserVo.ts", "Ghost.ts"}, "gen")
    assert any(f.startswith("B 陈旧产物") for f in findings), "B 判据失效：孤儿产物没被抓到"
    # ④ 由 export_ts 产出但没有 export_to 声明（默认文件名形态）不得被误判为孤儿
    findings = audit(
        declared,
        {"UserVo.ts", "SysFlowLog.ts", "ProfileVo.ts"},
        {"ProfileVo.ts"},
        "gen",
    )
    assert findings == [], f"默认名导出被误判为孤儿: {findings}"
    # b217 G2：[env] 段头带行尾注释不得整段漏识（与 config_parity 同族）。
    _env_cfg = '[env] # 环境变量\nTS_RS_LARGE_INT = "number"\nTS_RS_EXPORT_DIR = { value = "../gen", relative = true }\n[alias]\nts = "run"\n'
    assert cargo_env_from_text(_env_cfg) == {
        "TS_RS_LARGE_INT": "number", "TS_RS_EXPORT_DIR": "../gen"
    }, f"[env] 带注释段头解析失败: {cargo_env_from_text(_env_cfg)}"
    assert cargo_env_from_text('[alias]\nts = "run"\n') == {}, "非 [env] 段不得混入"
    # ⑤ 声明集扫描器：两种落盘形态都要收进来
    got = scan_declarations(
        '#[ts(export, rename = "SysFlowLog", export_to = "SysFlowLog.ts")]\npub struct Model {}\n'
        '#[ts(export, rename_all = "camelCase")]\npub struct AiConfigMaskedVo {}\n',
        "x.rs",
    )
    assert set(got) == {"SysFlowLog.ts", "AiConfigMaskedVo.ts"}, f"声明集扫描漏形态: {sorted(got)}"
    # ⑥ 文件头注释里的散文（含 `#[ts(export)]` 字样）不得被当成一个导出类型
    prose = scan_declarations("//! 说明：新增带 `#[ts(export)]` 的类型需在此登记\n", "bin.rs")
    assert prose == {}, f"散文行被当成声明: {prose}"

    # ---- D 内容漂移（b88 第二条腿）：同一名字、正文不同必须被抓 ----
    base = {"UserVo.ts": "export type UserVo = { userId: number, };\n"}
    many = {f"T{i}.ts": f"export type T{i} = {{ a: string, }};\n" for i in range(61)}
    both_names = sorted(many) + ["UserVo.ts"]
    declared_full = {**{n: "src/service/x.rs" for n in both_names}, "SysFlowLog.ts": "src/entity/sys_flow_log.rs"}
    prod_full = {**many, **base}
    comm_full = {**many, **base}
    ok = audit(
        {k: v for k, v in declared_full.items() if k != "SysFlowLog.ts"},
        prod_full,
        set(comm_full),
        "gen",
        comm_full,
    )
    assert ok == [], f"D 对照组应为绿，实际: {ok}"
    # ⑦ 前端库里 UserVo 少一个字段 ⇒ 必须报 D 并点名文件与首个差异行
    drifted = dict(comm_full)
    drifted["UserVo.ts"] = "export type UserVo = { userId: number, userName: string };\n"
    findings = audit(
        {k: v for k, v in declared_full.items() if k != "SysFlowLog.ts"},
        prod_full,
        set(drifted),
        "gen",
        drifted,
    )
    assert any(f.startswith("D 内容漂移") for f in findings), f"D 判据失效：字段差异没被抓到: {findings}"
    assert any("gen/UserVo.ts" in f for f in findings), "D 判据未点名是哪个类型"
    assert any("userName" in f for f in findings), "D 判据未给出首个差异行的两侧内容（只说「不一致」等于没说）"
    # ⑧ 线尾差异不得算漂移（Windows 检出会把 .ts 变成 CRLF）
    crlf = dict(comm_full)
    crlf["UserVo.ts"] = base["UserVo.ts"].replace("\n", "\r\n")
    findings = audit(
        {k: v for k, v in declared_full.items() if k != "SysFlowLog.ts"},
        prod_full,
        set(crlf),
        "gen",
        crlf,
    )
    assert findings == [], f"CRLF 检出差异被当成漂移: {findings}"
    # ⑨ 采集面下限：两侧同时存在的类型不足 60 个 ⇒ 必须判"采集面塌陷"而不是"没有漂移"
    findings = audit(declared, {"UserVo.ts"}, {"UserVo.ts"}, "gen", {"UserVo.ts": base["UserVo.ts"]})
    assert any("D 采集面塌陷" in f for f in findings), f"小采集面被读成通过: {findings}"
    # ⑩ 启动方式自证：`.cargo/config.toml` 声明 TS_RS_LARGE_INT="number" 时，
    #    产出里出现 bigint 必须是**判据自己的输入坏了**（直接跑二进制 ⇒ [env] 未注入），
    #    而不是"前端契约陈旧"。b88 第一次真跑 D 腿就踩在这上面（72 个类型假漂移）。
    env_decl = {"TS_RS_LARGE_INT": "number"}
    try:
        assert_export_ran_under_cargo_env({"UserVo.ts": "export type UserVo = { userId: bigint };\n"}, env_decl)
        raise AssertionError("bigint 未被拦下 ⇒ 启动方式自证是摆设，同一份判据会把人支使去重导前端契约")
    except SystemExit as exc:
        assert "不得据此判前端契约陈旧" in str(exc), f"拦截文案没指对方向: {exc}"
    # 正控：合规产出（number）与"配置根本没声明这一档"两种情形都不得拦
    assert_export_ran_under_cargo_env({"UserVo.ts": "export type UserVo = { userId: number };\n"}, env_decl)
    assert_export_ran_under_cargo_env({"UserVo.ts": "export type UserVo = { userId: bigint };\n"}, {})
    print(
        "TS_EXPORT_SELFTEST OK：A/B/D 三条判据坏例各抓到、对照组各放行、扫描器两形态+散文防误收、"
        "CRLF 不误伤、采集面下限生效、cargo [env] 注入自证双向生效"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="ts-rs 导出清单可达性审计")
    # 缺省仓根由**脚本位置**反推（本文件在 <root>/scripts/ 下），不得取 CWD：
    # 取 CWD 时同一个判据从子目录跑就看不见目标面，而"看不见"很容易被读成"没问题"
    # （AGENTS 门禁表前言 ②）。显式 --root 仍然优先。
    ap.add_argument(
        "--root",
        default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        help="仓库根（默认由脚本位置反推：<root>/scripts/ 的上一层）",
    )
    ap.add_argument("--build", action="store_true", help="先构建 export_ts（debug 档）")
    ap.add_argument("--selftest", action="store_true", help="只跑判据自证伪")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    root = os.path.abspath(args.root)
    declared = declared_targets(root)
    if not declared:
        print("[ts_export_audit] src 里一个 export_to 声明都没找到 ⇒ 扫描失效，判红")
        return 1

    # 启动方式只有一条：`cargo run --bin export_ts`（= 开发者的 `cargo ts`）。
    # 曾经这里是"找 target/debug/export_ts.exe，找不到就要求 --build"——直接跑二进制**绕过了
    # `.cargo/config.toml` 的 `[env]`**，于是 `TS_RS_LARGE_INT="number"` 不生效，D 腿第一轮就
    # 把 72 个类型报成"前端契约陈旧"（真因是判据自己的输入坏了）。`--build` 保留原义：
    # 先串行 `-j 4` 构建再跑（CI 用它，避免构建噪声混进审计输出）。
    try:
        produced = run_exporter(root, build_first=args.build)
    except FileNotFoundError:
        print("[ts_export_audit] 找不到 cargo ⇒ 本条没跑（UNRUN），不得当成通过")
        return 2
    gen_dir = os.path.join(root, GEN_DIR)
    if not os.path.isdir(gen_dir):
        print(f"[ts_export_audit] 生成目录不存在：{gen_dir}")
        return 2
    gen_files = {f for f in os.listdir(gen_dir) if f.endswith(".ts")}
    committed = read_bodies(gen_dir)
    findings = audit(declared, produced, gen_files, GEN_DIR.replace("\\", "/"), committed)

    both = sorted(set(produced) & set(committed))
    print("=" * 74)
    print("ts-rs 导出覆盖审计")
    print(
        f"  声明 export_to {len(declared)} 个   export_ts 实出 {len(produced)} 个   "
        f"前端库内 {len(gen_files)} 个   可比对正文 {len(both)} 个"
    )
    if findings:
        for line in findings:
            print("  " + line)
        print("-" * 74)
        print("TS_EXPORT_AUDIT 不通过")
        return 1
    print("  ✅ 声明集 ⊆ 实出集，库内无孤儿产物，且可比对的正文逐字相同")
    print("-" * 74)
    print("TS_EXPORT_AUDIT 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
