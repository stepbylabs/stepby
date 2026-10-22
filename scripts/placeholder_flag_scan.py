#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""占位能力位扫描器（批八十四 项 B）：抓"字段存在但恒真/恒假"的假功能。

立案动因（不是风格洁癖）：批八十四取证时实测发现 `auth_service::get_info` 里
`let is_password_expired = false;` 配一句注释"当前无密码过期策略"，而
`docs/auth-spec.md` 早已把"密码过期"当交付能力写进文档、前端也备好了弹框分支。
这一族的代价是**三重静默**：接口字段在、文档不说谎、没有任何判据报红——
用户改不掉过期口令，运维以为策略已生效。同类形态在配置面（死键）、e2e（恒真断言）
都已立过案，唯独**生产码里的占位常量**此前没有任何扫描器。

三条判据（各自都要合成双向 + 真实树正控，否则"扫不到"会被读成"没有问题"）：

- **R1 能力名常量赋值**：`let (is|has|can|should|show|need)_xxx = true|false;`
  —— 名字自称"能力位/状态位"，值却是字面量，那就是没接线。
- **R2 结构体字面量里的能力名常量**：`is_xxx: false,`（DTO/Vo 构造点）。
  计算出来的值（`== Some("1")`、`matches!`、函数调用）一律不算违规。
- **R3 注释自曝**：任何字面量 `false / None / 0 / ""` 赋值或字段，**上方三行内**
  出现"当前无 / 暂无 / 暂未 / 尚未 / 固定为 / 写死 / 恒为 / 占位 / 未实现"——
  注释自己承认这是占位，就必须要么实现、要么在文档里明说不是能力。

豁免表 `scripts/placeholder-flags.allow.json`：每条必须带 `why`；
表里有条目但本轮扫不到 ⇒ **判红**（豁免是本轮对账，不是永久白名单）。
"""
from __future__ import annotations

import io
import json
import os
import re
import sys

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)  # 仓根 = scripts/ 的父目录（判据默认输入必须从脚本位置反推）
AXUM = os.path.join(ROOT, "stepby-axum", "src")
ALLOW_PATH = os.path.join(HERE, "placeholder-flags.allow.json")

# 采集面下限：axum 的 src 下生产码文件数远低于此 = 扫错树（AGENTS 门禁全景②）
MIN_FILES = 300
# R3 的自曝词表（注释里承认"这是占位"的话术）
GIVEAWAY = re.compile(r"当前无|暂无|暂未|尚未|固定为|写死|恒为|占位|未实现")
NAME_RE = re.compile(r"\b(is|has|can|should|show|need)_[a-z0-9_]+$")

R1 = re.compile(
    r"^\s*(?:pub\s+)?let(?:\s+mut)?\s+((?:is|has|can|should|show|need)_\w+)\s*(?::[^=]+)?=\s*(true|false)\s*;"
)
R2 = re.compile(r"\b((?:is|has|can|should|show|need)_\w+)\s*:\s*(true|false)\s*,")
# R3 的字面量面：赋值或结构体字段，取最简形状
R3_VALUE = re.compile(r"=\s*(false|None|0|\"\")\s*[;]|:\s*(false|None|0|\"\")\s*,")


def strip_comment_line(line: str) -> str:
    """代码面 = 去掉行注释 + **去掉字符串字面量内容**（只留引号对）。

    两件事缺一不可：注释里的示例代码（`// 写 is_x: false`）与字符串里的同形状文本
    都不是注册点。自检 ⑥⑦ 一对一钉住这两支（少一支就是"刀口被文本决定"的老形态）。
    """
    out, i = [], 0
    while i < len(line):
        ch = line[i]
        if ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
            break  # 行注释及其后内容全部丢弃
        if ch in ('"', "'"):
            quote = ch
            out.append(quote)
            out.append("<str>")  # 哨兵：不能抹成空串，否则 `= "***"` 会被 R3 读成"空串占位"
            i += 1
            while i < len(line):
                if line[i] == "\\":  # 转义：跳过下一个字符
                    i += 2
                    continue
                if line[i] == quote:
                    out.append(quote)
                    i += 1
                    break
                i += 1  # 字符串内容整段丢弃
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def production_lines(path: str) -> list[str]:
    """生产码视图：`#[cfg(test)]` 之后整段截除（与 common/prod_scan.rs 的刀口同方向）。

    只取"属性行本身不算注释"这一条最简口径：逐行推进，遇到 trim 后以 `#[cfg(test)]`
    开头的行即停——注释里讲解该属性的字面量不得决定刀口（b82 第十三条事故形态）。
    """
    text = io.open(path, encoding="utf-8", errors="replace").read()
    out: list[str] = []
    for line in text.split("\n"):
        if line.lstrip().startswith("#[cfg(test)]"):
            break
        out.append(line)
    return out


def scan_text(lines: list[str]) -> list[tuple[int, str, str]]:
    """返回 [(行号, 规则, 命中文本)]，行号 1 基。"""
    hits: list[tuple[int, str, str]] = []
    for idx, raw in enumerate(lines):
        code = strip_comment_line(raw)
        m = R1.match(code)
        if m:
            hits.append((idx + 1, "R1", code.strip()))
        else:
            m2 = R2.search(code)
            if m2:
                hits.append((idx + 1, "R2", code.strip()))
        # R3：字面量 + 上方三行注释里自曝占位（注释只在注释面匹配，代码面不参与）
        if R3_VALUE.search(code):
            window = "\n".join(lines[max(0, idx - 3) : idx + 1])
            comment_only = "\n".join(
                l for l in window.split("\n") if l.lstrip().startswith("//")
            )
            if comment_only and GIVEAWAY.search(comment_only):
                hits.append((idx + 1, "R3", code.strip()))
    return hits


def load_allow() -> list[dict]:
    if not os.path.exists(ALLOW_PATH):
        return []
    data = json.loads(io.open(ALLOW_PATH, encoding="utf-8").read())
    return data.get("entries", [])


def scan_tree(root_dir: str, allow: list[dict]) -> dict:
    files = 0
    violations: list[dict] = []
    matched_allow: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root_dir):
        dirnames[:] = [d for d in dirnames if d != "integration_tests"]
        for fn in filenames:
            if not fn.endswith(".rs"):
                continue
            files += 1
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, ROOT).replace("\\", "/")
            for line_no, rule, text in scan_text(production_lines(path)):
                key = f"{rel}:{line_no}"
                hit = None
                for e in allow:
                    if e["file"] != rel:
                        continue
                    if e.get("line") not in (None, line_no):
                        continue
                    if e["rule"] != rule:
                        continue
                    if text and not re.search(e["pattern"], text):
                        continue
                    hit = e
                    break
                if hit:
                    matched_allow.add(hit["file"] + "|" + hit["rule"] + "|" + hit["pattern"])
                    continue
                violations.append(
                    {"file": rel, "line": line_no, "rule": rule, "text": text[:120]}
                )
    unused = [
        e
        for e in allow
        if (e["file"] + "|" + e["rule"] + "|" + e["pattern"]) not in matched_allow
    ]
    return {"files": files, "violations": violations, "unused_allow": unused}


# ==================== 自检：三条规则各自的双向 ====================

SYNTH = [
    {
        "name": "① R1 必须抓：能力名字面量赋值（本批立案的原形）",
        "lines": ["fn f() {", "    let is_password_expired = false;", "}"],
        "expect": {"R1"},
    },
    {
        "name": "② R1 必须抓：带类型标注也逃不掉",
        "lines": ["let has_feature: bool = true;"],
        "expect": {"R1"},
    },
    {
        "name": "③ R2 必须抓：构造点里的能力位常量",
        "lines": ["    let vo = GetInfoVo {", "        is_default_modify_pwd: false,", "    };"],
        "expect": {"R2"},
    },
    {
        "name": "④ R3 必须抓：注释自曝『当前无…』+ 字面量",
        "lines": ["    // 当前无过期策略", "    let flags = Vec::new();", "    let done = false;"],
        "expect": {"R3"},
    },
    {
        "name": "⑤ 正控：真算出来的能力位不得报",
        "lines": [
            "    let is_default_modify_pwd = user.must_change_pwd.as_deref() == Some(\"1\");",
            "    let has_role = roles.iter().any(|r| r == \"admin\");",
            "    let can_write = mode.allows_write();",
        ],
        "expect": set(),
    },
    {
        "name": "⑥ 正控：注释里的示例代码不得触发 R1/R2（刀口只能落在代码上）",
        "lines": [
            "// 历史写法：let is_password_expired = false; 已修复",
            "// 结构体里写 is_fake: true 只是讲解",
            "fn ok() {}",
        ],
        "expect": set(),
    },
    {
        "name": "⑦ 正控：字符串里的同形状文本不得触发",
        "lines": ["const DOC: &str = \"示例 is_valid: false, 只是文本\";"],
        "expect": set(),
    },
    {
        "name": "⑧ 反脆弱：空输入不得读出『干净』（采集面由 --gate 的下限守住）",
        "lines": [],
        "expect": set(),
    },
    {
        "name": "⑨ cfg(test) 之后的夹具常量不得算生产违规（刀口按属性行，不按注释文本）",
        "lines": [
            "fn real() {}",
            "#[cfg(test)]",
            "mod tests {",
            "    fn t() { let is_fixture = false; }",
            "}",
        ],
        "expect": set(),
    },
]


def selftest() -> int:
    bad = 0
    for c in SYNTH:
        got = {r for _, r, _ in scan_text(c["lines"])}
        ok = got == c["expect"]
        if not ok:
            bad += 1
        print(f"  {'✅ [OK]' if ok else '❌ [BAD]'} {c['name']} —— 命中 {sorted(got) or '∅'}，期望 {sorted(c['expect']) or '∅'}")
    # 真实树正控：扫描器必须真能读到本仓生产码（读不到 = 上面全绿也没有意义）
    r = scan_tree(AXUM, load_allow())
    real_ok = r["files"] >= MIN_FILES
    print(
        f"  {'✅ [OK]' if real_ok else '❌ [BAD]'} ⑩ 采集面自证：扫到 {r['files']} 个生产文件（下限 {MIN_FILES}）"
    )
    if not real_ok:
        bad += 1
    if bad:
        print(f"❌ SYNTH_FAIL：占位能力位扫描器 {bad} 条不符")
        return 1
    print(f"SYNTH_OK 占位能力位扫描 {len(SYNTH) + 1} 条双向")
    return 0


def gate() -> int:
    if not os.path.isdir(AXUM):
        print(f"[FATAL] 判据源缺失：{AXUM} 不存在（不得把「没扫到」读成「没问题」）")
        return 2
    allow = load_allow()
    r = scan_tree(AXUM, allow)
    if r["files"] < MIN_FILES:
        print(f"[FATAL] 采集面只有 {r['files']} 个文件（下限 {MIN_FILES}）——扫错树，结论不作数")
        return 2
    print(f"采集面：{r['files']} 个生产文件；豁免表 {len(allow)} 条")
    for v in r["violations"]:
        print(f"   ✗ {v['file']}:{v['line']} [{v['rule']}] {v['text']}")
    for e in r["unused_allow"]:
        print(f"   ✗ 豁免条目本轮未命中（必须撤销，不得留成永久白名单）：{e['file']} [{e['rule']}] {e['pattern']} —— {e['why']}")
    n = len(r["violations"]) + len(r["unused_allow"])
    if n:
        print(f"❌ 占位能力位 {n} 处待处理（R1/R2/R3 任一为假功能都要么实现、要么改文档别声称是能力）")
        return 1
    print("✅ 占位能力位 0 处、未命中豁免 0 条")
    return 0


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return selftest()
    if "--gate" in argv:
        return gate()
    print(__doc__)
    print("用法：python scripts/placeholder_flag_scan.py --selftest | --gate")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
