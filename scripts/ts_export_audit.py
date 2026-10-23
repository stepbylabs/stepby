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

## 判据（三条，全部机械）

- **A 漏导**：`src/**/*.rs` 里 `#[ts(export…)]` 声明的期望 `.ts` 名集合（含"写了
  `export_to`"与"只写 `export`、按类型名/rename 落盘"两种形态）⊄ 实出集合 ⇒ 红；
- **B 陈旧产物**：前端 `src/types/api/generated/` 里存在、但既无声明也不被实出覆盖的
  `.ts` ⇒ 红（类型被删/改名后留下的孤儿，前端可能仍在 import）；
- **C 计数漂移**：信息性输出 `声明/实出/入库` 三个数，便于跨批次比差值。

## 用法

    python scripts/ts_export_audit.py                  # 用已构建的 export_ts 可执行文件
    python scripts/ts_export_audit.py --build          # 先 cargo build --bin export_ts -j 4
    python scripts/ts_export_audit.py --selftest       # 判据自证伪（必须能抓到人为坏例）

找不到可执行文件时**硬退出 2 并给出构建命令**，绝不把"没跑"写成通过。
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

AXUM = "stepby-axum"
VUE = "stepby-vue"
GEN_DIR = os.path.join(VUE, "src", "types", "api", "generated")
TS_BLOCK = re.compile(r"^[ \t]*#\[ts\(([^)]*?)\)\]", re.S | re.M)
EXPORT_TO = re.compile(r'export_to\s*=\s*"([^"]+\.ts)"')
RENAME = re.compile(r'\brename\s*=\s*"([^"]+)"')
DECL = re.compile(r"pub\s+(?:struct|enum|type)\s+([A-Za-z0-9_]+)")
BIN_NAMES = (
    os.path.join("target", "debug", "export_ts.exe"),
    os.path.join("target", "debug", "export_ts"),
    os.path.join("target", "release", "export_ts.exe"),
    os.path.join("target", "release", "export_ts"),
)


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
    out = {}
    base = os.path.join(root, AXUM, "src")
    for path in glob.glob(os.path.join(base, "**", "*.rs"), recursive=True):
        try:
            src = open(path, encoding="utf-8").read()
        except OSError as e:  # 读不到输入不得当成通过
            raise SystemExit(f"[ts_export_audit] 读取 {path} 失败: {e}")
        rel = os.path.relpath(path, root).replace("\\", "/")
        out.update(scan_declarations(src, rel))
    return out


def run_exporter(root: str, exe: str) -> set:
    """把 export_ts 指向一个临时导出目录跑一遍，返回它真实写出的文件名集合。"""
    tmp = tempfile.mkdtemp(prefix="ts_export_audit_")
    try:
        env = dict(os.environ)
        env["TS_RS_EXPORT_DIR"] = tmp
        env.setdefault("CARGO_TERM_COLOR", "never")
        proc = subprocess.run(
            [os.path.join(root, exe)],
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
        produced = {f for f in os.listdir(tmp) if f.endswith(".ts")}
        # 防御：临时目录里必须真有产物，否则"0 个文件"会被差集判成"全都漏导"这种误导性结论
        if not produced:
            raise SystemExit(
                "[ts_export_audit] export_ts 声称成功但临时导出目录为空 ⇒ 导出目录解析失效，"
                "本次审计不成立（不得当成通过）"
            )
        return produced
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def audit(declared: dict, produced: set, gen_files: set, gen_dir: str) -> list:
    """返回 FINDING 文本列表（空 = 通过）。纯函数，selftest 与真实跑共用同一实现。"""
    findings = []
    missing = sorted(set(declared) - produced)
    if missing:
        findings.append(
            "A 漏导（声明了 export_to 但 export_ts 写不出来 ⇒ 须在 export_ts.rs 根清单登记）:"
        )
        for name in missing:
            findings.append(f"    {name:32} 声明于 {declared.get(name, '?')}")
    stale = sorted(gen_files - set(declared) - produced)
    if stale:
        findings.append(
            "B 陈旧产物（前端库里存在，但既无 export_to 声明也不由 export_ts 写出 ⇒ 类型已删/改名）:"
        )
        for name in stale:
            findings.append(f"    {gen_dir}/{name}")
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
    print("TS_EXPORT_SELFTEST OK：A/B 判据坏例各抓到一次、对照组各放行一次、扫描器两形态+散文防误收")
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

    exe = next(
        (p for p in (os.path.join(AXUM, b) for b in BIN_NAMES) if os.path.isfile(os.path.join(root, p))),
        None,
    )
    if exe is None:
        if args.build:
            cmd = ["cargo", "build", "--bin", "export_ts", "-j", "4"]
            print("[ts_export_audit] 构建：", " ".join(cmd))
            r = subprocess.run(cmd, cwd=os.path.join(root, AXUM))
            if r.returncode != 0:
                print("[ts_export_audit] 构建失败")
                return 1
            exe = os.path.join(AXUM, BIN_NAMES[0])
            if not os.path.isfile(os.path.join(root, exe)):
                print("[ts_export_audit] 构建后仍找不到可执行文件")
                return 1
        else:
            print(
                "[ts_export_audit] 找不到 export_ts 可执行文件。先跑 "
                "`cd stepby-axum && cargo build --bin export_ts -j 4`，或本命令加 --build。"
            )
            return 2

    produced = run_exporter(root, exe)
    gen_dir = os.path.join(root, GEN_DIR)
    if not os.path.isdir(gen_dir):
        print(f"[ts_export_audit] 生成目录不存在：{gen_dir}")
        return 2
    gen_files = {f for f in os.listdir(gen_dir) if f.endswith(".ts")}
    findings = audit(declared, produced, gen_files, GEN_DIR.replace("\\", "/"))

    print("=" * 74)
    print("ts-rs 导出覆盖审计")
    print(
        f"  声明 export_to {len(declared)} 个   export_ts 实出 {len(produced)} 个   "
        f"前端库内 {len(gen_files)} 个"
    )
    if findings:
        for line in findings:
            print("  " + line)
        print("-" * 74)
        print("TS_EXPORT_AUDIT 不通过")
        return 1
    print("  ✅ 声明集 ⊆ 实出集，且库内无孤儿产物")
    print("-" * 74)
    print("TS_EXPORT_AUDIT 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
