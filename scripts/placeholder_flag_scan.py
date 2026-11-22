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
  或 `let xxx_enabled = true|false;`
  —— 名字自称"能力位/状态位"，值却是字面量，那就是没接线。
- **R2 结构体字面量里的能力名常量**：`is_xxx: false,` / `totp_enabled: false,`
  （DTO/Vo 构造点）。计算出来的值（`== Some("1")`、`matches!`、函数调用、取自另一字段）
  一律不算违规。批八十五 项 E 把后缀形 `*_enabled/*_supported/*_required/*_verified/
  *_available/*_active` 并入同一形状源（`CAP_NAME`）：立项形状是 `token_refresh` 用
  `RefreshBinding` 重建 `CodeBinding` 时写 `totp_enabled: false`，而 id_token 的
  `acr`/`amr` 恰按这一位派生——**字段名带状态语义、值却是常量**正是本判据要抓的。
  裸 `enabled` 刻意不收（`impl Default { enabled: false }` 是"默认关闭态即安全态"的
  规范写法，收进来会让每加一个开关都得申请豁免），由 ⑬ 正控钉住这一边界。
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
from pathlib import Path
from typing import Optional, Tuple

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)  # 仓根 = scripts/ 的父目录（判据默认输入必须从脚本位置反推）
AXUM = os.path.join(ROOT, "stepby-axum", "src")
ALLOW_PATH = os.path.join(HERE, "placeholder-flags.allow.json")

# b207 F2：行级"测试专用"截除复用 prod_face 单一事实源，删除本地 break 弱副本。
# 原实现遇 `#[cfg(test)]` 无条件 break，把声明形 `#[cfg(test)] mod x;` 之后的生产码
# 整段吞掉（与 prod_face._shape_after_attr 早已修掉的退化同族），是刀口歪斜的留洞。
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from prod_face import prod_spans, in_prod  # noqa: E402  生产码行区间的唯一来源
# b247 G2：采集面原本只扫 AXUM=`stepby-axum/src`（根 crate），漏掉 workspace 成员 crate
# （governance/migration）。prod_face 的 workspace 单源带成员独立 fail-closed、根 rel 形状不变，
# 与 metrics 门禁同批改接。今天成员 crate 无假能力位，但"目录不在视野里"会在下次静默漏判。
from prod_face import workspace_prod_rust_files  # noqa: E402

# 采集面下限：axum 的 src 下生产码文件数远低于此 = 扫错树（AGENTS 门禁全景②）
MIN_FILES = 300
# R3 的自曝词表（注释里承认"这是占位"的话术）
GIVEAWAY = re.compile(r"当前无|暂无|暂未|尚未|固定为|写死|恒为|占位|未实现")

# 能力名形状 = **单一事实源**（R1/R2 都由它拼出；此前这里另有一个没人使用的 NAME_RE，
# 与两条规则各写一遍前缀，改一边就漂一边——批八十五 项 E 把这一族扩到后缀形时一并收掉）。
# 两个方向都收：
#   前缀形 `is_/has_/can_/should_/show_/need_`（批八十四 立案形状）；
#   后缀形 `*_enabled / *_supported / *_required / *_verified / *_available / *_active`
#   （批八十五 项 E 的实测形状：`RefreshBinding` 重建时写 `totp_enabled: false`，
#    而 id_token 的 acr/amr 就按这一位派生 ⇒ 名字自称状态位、值却是常量）。
# **裸 `enabled` 刻意不收**：`impl Default` 里写 `enabled: false` 是本项目"默认关闭态即
# 安全态"的规范写法（开关规范①），把它算成违规会让每加一个开关都必须申请豁免——
# 判据做窄不做宽，与 click-failure 允许表同一条纪律。由 ⑬ 正控钉住这一边界。
CAP_NAME = (
    r"(?:is|has|can|should|show|need)_[A-Za-z0-9_]+"
    r"|[A-Za-z0-9_]+_(?:enabled|supported|required|verified|available|active)"
)

R1 = re.compile(
    rf"^\s*(?:pub\s+)?let(?:\s+mut)?\s+({CAP_NAME})\s*(?::[^=]+)?=\s*(true|false)\s*;"
)
# b208 P2-1：Rust 结构体字面量的**末字段允许省略尾逗号**；旧版 `\s*,` 强制逗号，
# 让末字段上的占位能力位整类逃逸。改为边界前瞻：值后必须是 `,` / `}` / 行尾 / 串尾，
# 既不误收 `falsehood` 这类前缀标识符，也覆盖末字段无逗号形态。
# 注意：字面量里 `""` 以非单词字符结尾，不能用 `\b` 收口——对空串改用纯前瞻。
_LIT = r"(?:false|None|0|\"\")"
R2 = re.compile(rf"\b({CAP_NAME})\s*:\s*(true|false)\b(?=\s*[,}}\]\n]|$)")
R3_VALUE = re.compile(
    rf"=\s*{_LIT}(?=\s*[;)\]}}\n]|$)|\s*:\s*{_LIT}(?=\s*[,}}\]\n]|$)"
)
# 函数头（只在代码面上匹配：注释里的 `// fn default()` 经 strip_comment_line 已成空串）
FN_HEADER = re.compile(
    r"^\s*(?:pub\s+)?(?:async\s+)?(?:const\s+)?(?:unsafe\s+)?fn\s+([A-Za-z0-9_]+)"
)


def strip_comment_line(
    line: str, in_block: bool | int = False, state: Optional[list] = None
) -> Tuple[str, int]:
    """代码面 = 去掉行注释 + **块注释**（含跨行/嵌套）+ **去掉字符串字面量内容**（只留引号对）。

    返回 ``(code, block_depth_next)``：块注释**深度**跨行传递，由 scan_text 逐行接续。
    b214：Rust 块注释可嵌套（`/* /* */ */`），此前单行遇首个 `*/` 即停，嵌套内层闭合后的
    注释文本（`is_fake: true,`）残留到代码面 ⇒ R2 假红。状态从 bool 升为 int depth，
    兼容传入 bool（True→1）。与注释面 comment_text_per_line 共用嵌套口径。

    b215：`state` 是可选的单元素列表 ``[raw_hashes]``（-1=不在 raw 串内，>=0=hash 数），
    由 scan_text 逐行传入并原地更新。Rust raw 串 `r#"…"#` 可跨行；此前按普通字符串逐行
    处理，跨行 raw 续行里的文档示例 `let is_feature = false;` 被当真代码 ⇒ R1 假红
    （与注释面 comment_text_per_line 的 raw 跨行丢失同根）。不传 state 时退化为旧单行行为，
    保持 selftest/外部调用兼容。
    """
    depth = int(in_block)
    out, i = [], 0
    raw_hashes = state[0] if state is not None else -1
    # 跨行 raw 串：本行先找闭合 '"' + 等量 '#';闭合前整行内容不进代码面
    if raw_hashes >= 0:
        close = '"' + "#" * raw_hashes
        end = line.find(close)
        if end < 0:
            if state is not None:
                state[0] = raw_hashes
            return "", depth
        i = end + len(close)
        raw_hashes = -1
        if state is not None:
            state[0] = -1
    while i < len(line):
        ch = line[i]
        nxt = line[i + 1] if i + 1 < len(line) else ""
        if depth:
            if ch == "/" and nxt == "*":
                depth += 1
                i += 2
                continue
            if ch == "*" and nxt == "/":
                depth -= 1
                i += 2
                continue
            i += 1  # 块注释内字符不进代码面
            continue
        if ch == "/" and nxt == "/":
            break  # 行注释及其后内容全部丢弃
        if ch == "/" and nxt == "*":
            depth = 1
            i += 2
            continue
        # raw 串 r#"…"# / r"…"：输出 r + <str> 哨兵，未闭合则把 hash 数带过下一行
        if ch == "r" and (nxt == '"' or nxt == "#"):
            j = i + 1
            hashes = 0
            while j < len(line) and line[j] == "#":
                hashes += 1
                j += 1
            if j < len(line) and line[j] == '"':
                close = '"' + "#" * hashes
                end = line.find(close, j + 1)
                out.append("r")
                out.append("<str>")
                if end < 0:
                    if state is not None:
                        state[0] = hashes
                    break
                i = end + len(close)
                continue
        if ch in ('"', "'"):
            # b228 G3：Rust 生命周期 `'a` / `&'static` 里的 `'` 不是字符串/字符字面量。
            # 旧实现见 `'` 就一路找下一个 `'`，把 `let label: &'static str = "x"; let f = false;`
            # 吞成 `let label: '<str>` —— 同行后面的 `let f = false;` 从代码面消失，R1/R2 假绿。
            # 判据：`'` 只在**字符字面量形态**（紧跟 1 个字符或转义后再跟 `'`）时才当字面量；
            # 双引号无条件是字符串（Rust 里 `"…"` 无歧义）。
            quote = ch
            is_char = quote == "'"
            if is_char:
                j = i + 1
                if j < len(line) and line[j] == "\\":
                    j += 2  # 转义字符 '\n' / '\''
                else:
                    j += 1  # 单字符 'x'
                is_char = j < len(line) and line[j] == "'"
            if quote == "'" and not is_char:
                out.append(ch)  # 生命周期撇号：当普通标点，继续逐字符扫描
                i += 1
                continue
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
    return "".join(out), depth


def comment_text_per_line(lines: list[str]) -> list[str]:
    """逐行返回该行的**注释文本**（`//` 行注释 + `/* … */` 块注释含嵌套跨行）。

    b214：状态必须从**文件首行**逐行推进并缓存，R3 才能取窗口切片。此前
    `extract_comment_text(window)` 每次从 in_block=False 开始，块注释起始行在窗口外时，
    窗口内的自曝续行被当代码跳过 ⇒ R3 唯一检出点消失（可运行假绿，probe1-C）。
    Rust 块注释可嵌套（`/* /* */ */`），用 depth 计数，归零才结束。
    字符串/`r#"…"#` 内的注释符不算注释（与代码面 strip_comment_line 同口径）。

    b215：raw 字符串 `r#"…"#` 也可跨行。此前只在单行内找闭合、找不到就 `break`，
    既不记录"处于 raw 串内"的状态，下一行闭合行上的真实行尾注释（`// 写死为 false`）
    被当 raw 内容跳过 ⇒ 真自曝注释进不了 comments ⇒ R3 假绿（probe_flag_raw2 活体
    对照：同行闭合命中、跨行闭合消失）。现以 `raw_hashes` 跨行携带 hash 数：闭合前
    整段不采集，闭合行余下的 `//` 照常采集。
    """
    out: list[str] = []
    block_depth = 0
    raw_hashes = -1  # -1=不在 raw 串内；>=0=raw 串的 '#' 个数（跨行接续）
    for line in lines:
        parts: list[str] = []
        i = 0
        # 跨行 raw 串：本行先找闭合 '"' + 等量 '#';闭合前不采集任何字符
        if raw_hashes >= 0:
            close = '"' + "#" * raw_hashes
            end = line.find(close)
            if end < 0:
                out.append("")
                continue
            i = end + len(close)
            raw_hashes = -1
        while i < len(line):
            ch = line[i]
            nxt = line[i + 1] if i + 1 < len(line) else ""
            if block_depth:
                if ch == "/" and nxt == "*":
                    block_depth += 1
                    i += 2
                    continue
                if ch == "*" and nxt == "/":
                    block_depth -= 1
                    i += 2
                    continue
                parts.append(ch)
                i += 1
                continue
            # 原始字符串 r#"..."# / r"..."：解析 '#' 数，找闭合
            if ch == "r" and (nxt == '"' or nxt == "#"):
                j = i + 1
                hashes = 0
                while j < len(line) and line[j] == "#":
                    hashes += 1
                    j += 1
                if j < len(line) and line[j] == '"':
                    close = '"' + "#" * hashes
                    end = line.find(close, j + 1)
                    if end < 0:
                        raw_hashes = hashes  # 跨行未闭合，状态带到下一行
                        break
                    i = end + len(close)
                    continue
            if ch in ('"', "'"):
                q = ch
                i += 1
                while i < len(line):
                    if line[i] == "\\":
                        i += 2
                        continue
                    if line[i] == q:
                        i += 1
                        break
                    i += 1
                continue
            if ch == "/" and nxt == "/":
                parts.append(line[i + 2:])
                break
            if ch == "/" and nxt == "*":
                block_depth = 1
                i += 2
                continue
            i += 1
        out.append("".join(parts))
    return out


def extract_comment_text(lines: list[str]) -> str:
    """一组行的注释文本（薄包装，兼容 selftest/外部调用；状态口径见 comment_text_per_line）。"""
    return "\n".join(comment_text_per_line(lines))


def production_lines(path: str) -> list[str]:
    """生产码视图：`#[cfg(test)]` 测试块/声明整段剔除，其余生产行保留。

    b207 F2：刀口改为复用 `prod_face.prod_spans` + `in_prod`（与 iflet_ok_scan /
    rust_hygiene_scan 同口径的单源）。旧实现遇属性行无条件 `break`，对声明形
    `#[cfg(test)] mod x;`（其后仍可合法跟生产码）会把整段生产码吞掉——`mod.rs`
    族文件普遍命中该形状，只是恰好生产 `pub mod` 行不含占位常量才未暴雷。
    prod_spans 能分辨 block/ decl 两种形状，只剔"确定为测试专用"的区间。
    """
    return production_lines_from_text(io.open(path, encoding="utf-8", errors="replace").read())


def production_lines_from_text(text: str) -> list[str]:
    """可注入文本的生产码视图（selftest 双向夹具用；与 production_lines 同一实现）。"""
    lines = text.splitlines()
    spans = prod_spans(text)
    return [line for i, line in enumerate(lines) if in_prod(spans, i)]


def scan_text(lines: list[str]) -> list[tuple[int, str, str]]:
    """返回 [(行号, 规则, 命中文本)]，行号 1 基。"""
    hits: list[tuple[int, str, str]] = []
    enclosing_fn: Optional[str] = None
    fn_depth = 0  # 进入该函数体**之前**的花括号深度，用于在函数结束时清空
    depth = 0
    block_depth = 0  # b213/b214：块注释**深度**跨行接续（含嵌套，示例字段不得进代码面）
    # b215：代码面 raw 串 hash 数跨行接续（与注释面 comment_text_per_line 同口径）
    raw_state = [-1]
    # b214：注释面文本从文件首行逐行推进并缓存，R3 取窗口切片时不再从窗口首行重置状态
    # （此前块注释起始行在窗口外 ⇒ 窗口内自曝续行被当代码 ⇒ R3 假绿）。
    comments = comment_text_per_line(lines)
    for idx, raw in enumerate(lines):
        code, block_depth = strip_comment_line(raw, block_depth, raw_state)
        m_fn = FN_HEADER.search(code)
        if m_fn:
            enclosing_fn = m_fn.group(1)
            fn_depth = depth
        # 默认值构造点：`impl Default` 的 `fn default` 与无配置文件回退 `fn from_env*`。
        # 这两处的常量**就是**语义本体（"默认关闭态即安全态"，开关规范①），把它们算成
        # 违规会让每加一个开关都得申请一次豁免——判据错误不得洗成白名单条目（b83 纪律），
        # 所以收在规则里而不是豁免表里。R3（注释自曝）**不享受**该排除：
        # 默认值函数里出现"当前无/写死/占位"字样仍然值得人看一眼。
        #
        # 排除范围**止于该函数体**：depth 回到进函数前那一层就清空 enclosing_fn，
        # 否则"文件里出现过 fn default"会把之后所有生产码一起洗白（由 ⑯ 对照组钉住）。
        in_default_fn = enclosing_fn is not None and (
            enclosing_fn == "default" or enclosing_fn.startswith("from_env")
        )
        m = R1.match(code)
        if m and not in_default_fn:
            hits.append((idx + 1, "R1", code.strip()))
        elif not m:
            m2 = R2.search(code)
            if m2 and not in_default_fn:
                hits.append((idx + 1, "R2", code.strip()))
        # R3：字面量 + 上方三行注释里自曝占位（注释只在注释面匹配，代码面不参与）。
        # b212：注释面提取统一走 extract_comment_text——`//` 与 `/* */`（含跨行）一视同仁，
        # 与代码面 strip_comment_line 共用"字符串内不算注释"的同一口径，消除块注释逃逸。
        if R3_VALUE.search(code):
            comment_text = "\n".join(comments[max(0, idx - 3) : idx + 1])
            if comment_text and GIVEAWAY.search(comment_text):
                hits.append((idx + 1, "R3", code.strip()))
        depth += code.count("{") - code.count("}")
        if enclosing_fn is not None and depth <= fn_depth:
            enclosing_fn = None
    return hits


def load_allow() -> list[dict]:
    if not os.path.exists(ALLOW_PATH):
        return []
    data = json.loads(io.open(ALLOW_PATH, encoding="utf-8").read())
    return data.get("entries", [])


def scan_tree(root_dir: str, allow: list[dict], files_iter=None) -> dict:
    """扫描生产 Rust 文件的假能力位。

    `files_iter` 可选：给 `(rel, Path)` 序列时按它扫描（本体走 workspace 单源）；
    不给时维持原 `os.walk(root_dir)` 目录遍历形状（合成夹具 selftest 用）。两条路径共用
    同一段违规判定，避免"采集面换源、判据却分叉"。
    """
    files = 0
    violations: list[dict] = []
    matched_allow: set[str] = set()
    if files_iter is not None:
        entries = [(rel, str(path)) for rel, path in files_iter]
    else:
        entries = []
        for dirpath, dirnames, filenames in os.walk(root_dir):
            dirnames[:] = [d for d in dirnames if d != "integration_tests"]
            for fn in filenames:
                if not fn.endswith(".rs"):
                    continue
                path = os.path.join(dirpath, fn)
                rel = os.path.relpath(path, ROOT).replace("\\", "/")
                entries.append((rel, path))
    for rel, path in entries:
        files += 1
        for line_no, rule, text in scan_text(production_lines(path)):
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
        # b208 P2-1：Rust 结构体末字段允许无尾逗号；旧 `\s*,` 让这类占位能力位整类逃逸。
        "name": "⓪ R2 末字段无尾逗号必须抓（b208 P2-1）",
        "lines": ["    let vo = GetInfoVo {", "        totp_enabled: false", "    };"],
        "expect": {"R2"},
    },
    {
        "name": "⓪b R2 末字段有尾逗号仍要抓 + 前缀标识符不得误收（双向对照）",
        "lines": ["    let vo = GetInfoVo {", "        totp_enabled: false,", "        other: falsehood,", "    };"],
        "expect": {"R2"},
    },
    {
        "name": "⓪c R3 末字段无尾逗号且注释自曝必须抓（b208 P2-1）",
        "lines": ["    // 当前无过期策略", "    let vo = Vo {", "        is_expired: false", "    };"],
        "expect": {"R2", "R3"},
    },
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
        "name": "④e b214：R3 跨行块注释窗口边界——起始行在窗口外、自曝续行在窗口内仍须抓",
        "lines": [
            "/* 注释起始",                 # 0 窗口外（对第 4 行而言 idx-3=1）
            "   当前无过期策略",           # 1 窗口内，自曝词
            "   第三行",                   # 2
            "*/",                          # 3
            "   let done = false;",        # 4 占位（R1/R2 不命中，只有 R3 能抓）
        ],
        "expect": {"R3"},
    },
    {
        "name": "④f b214：嵌套块注释内的自曝词不得漏（Rust 块注释可嵌套）",
        "lines": [
            "/* outer /* inner */ 当前无过期策略 */",
            "   let done = false;",
        ],
        "expect": {"R3"},
    },
    {
        "name": "④g b215：跨行 raw 串闭合行上的自曝注释必须抓（raw 跨行状态）",
        "lines": [
            "   let doc = r#\"第一行",
            "第二行内容",
            "第三行\"#; // 当前无过期策略，写死为 false",
            "   let done = false;",
        ],
        "expect": {"R3"},
    },
    {
        "name": "④h b215 正控：跨行 raw 串内无自曝注释不得误报（防一律报）",
        "lines": [
            "   let doc = r#\"第一行",
            "第二行\"#;",
            "   let done = false;",
        ],
        "expect": set(),
    },
    {
        "name": "④i b215：跨行 raw 串续行里的能力位文本不得进代码面（R1 假红）",
        "lines": [
            "pub fn f() {",
            "  let doc = r#\"开头",
            "    let is_feature = false;",  # raw 串内容，不是代码，不得报 R1
            "  内容\"#;",
            "}",
        ],
        "expect": set(),
    },
    {
        # b228 G3：生命周期 &'a / &'static 里的撇号不是字符字面量；旧实现拿它一路找
        # 下一个 `'`（含注释里的 it's），把同行后续代码整段吞掉 ⇒ R1/R2 假绿。
        "name": "④j-1 b228：Rust 生命周期撇号不得吞掉同行能力位（假绿根治）",
        "lines": [
            "fn f() {",
            "  let x: &'static str = \"v\"; Label { is_feature_enabled: false }",
            "}",
        ],
        "expect": {"R2"},
    },
    {
        "name": "④j b215 正控：跨行 raw 闭合后的真能力位仍须抓（对照组防一律洗白）",
        "lines": [
            "pub fn f() {",
            "  let doc = r#\"开头",
            "  内容\"#;",
            "  let is_feature = false;",  # 真代码，必须报 R1
            "}",
        ],
        "expect": {"R1"},
    },
    {
        "name": "④b R3 块注释自曝必须抓（b212：/* */ 与 // 一视同仁）",
        "lines": ["    /* 当前无过期策略，先用 false 占位 */", "    let done = false;"],
        "expect": {"R3"},
    },
    {
        "name": "④c R3 跨行块注释自曝必须抓（b212）",
        "lines": ["    /* 尚未实现", "       固定为 false */", "    let done = false;"],
        "expect": {"R3"},
    },
    {
        "name": "④d 正控：字符串里的自曝词不得触发 R3（防一律报）",
        "lines": ["    let msg = \"当前无占位\";", "    let done = false;"],
        "expect": set(),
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
        "name": "⑥b b213：块注释里的示例字段不得触发 R1/R2（跨行）",
        "lines": [
            "/* 历史结构体示例（已废弃）：",
            "   is_fake: true,",
            "*/",
            "fn ok() {}",
        ],
        "expect": set(),
    },
    {
        "name": "⑥c b213：单行块注释里的示例字段不得触发 R2",
        "lines": [
            "const X: u8 = 1; /* 旧写法 is_fake: true, x */",
            "fn ok() {}",
        ],
        "expect": set(),
    },
    {
        "name": "⑥c2 b214：单行嵌套块注释内的示例字段不得触发 R2（Rust 块注释可嵌套）",
        "lines": [
            "const X: u8 = 1; /* outer /* inner */ is_fake: true, */",
            "fn ok() {}",
        ],
        "expect": set(),
    },
    {
        "name": "⑥d b213：块注释闭合后的真实代码仍须被抓（变异活性）",
        "lines": [
            "/* 注释 start */ let is_live = false; // tail",
            "fn ok() {}",
        ],
        "expect": {"R1"},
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
    {
        "name": "⑪ R2 必须抓：后缀形状态位常量（批八十五 项 E 的实测形状）",
        "lines": [
            "        let binding = CodeBinding {",
            "            totp_enabled: false,",
            "        };",
        ],
        "expect": {"R2"},
    },
    {
        "name": "⑪b R1 必须抓：后缀形常量赋值",
        "lines": ["    let mfa_supported = true;"],
        "expect": {"R1"},
    },
    {
        "name": "⑫ 正控：取自上一轮绑定的同名字段是**算出来的**，不得报",
        "lines": [
            "            totp_enabled: rt_binding.totp_enabled,",
            "            sso_enabled: self.lookup(client),",
            "            feature_required: !scope.is_empty(),",
        ],
        "expect": set(),
    },
    {
        "name": "⑬ 边界正控：裸 enabled 常量是「默认关闭态」规范写法，刻意不收",
        "lines": ["      impl Default for SsoConfig {", "        enabled: false,"],
        "expect": set(),
    },
    {
        "name": "⑭ 反脆弱：同一形状写进注释/字符串都不得决定刀口",
        "lines": [
            "// 旧写法 totp_enabled: false, 已由 b85 修复",
            'const DOC: &str = "示例 mfa_supported: true, 只是文本";',
            "fn ok() {}",
        ],
        "expect": set(),
    },
    {
        "name": "⑮ 正控：fn default / fn from_env_only 里的开关常量 = 默认安全态，不收",
        "lines": [
            "impl Default for SsoConfig {",
            "    fn default() -> Self {",
            "        Self {",
            "            introspection_enabled: false,",
            "        }",
            "    }",
            "}",
            "fn from_env_only() -> Settings {",
            "    let s = Settings {",
            "        docs_enabled: false,",
            "    };",
            "}",
        ],
        "expect": set(),
    },
    {
        "name": "⑮b 正控：默认值函数**关闭之后**同文件里的生产码仍必须被抓（排除范围止于函数体）",
        "lines": [
            "impl Default for SsoConfig {",
            "    fn default() -> Self {",
            "        Self { introspection_enabled: false, }",
            "    }",
            "}",
            "async fn token_refresh(&self) {",
            "    let binding = CodeBinding { totp_enabled: false, };",
            "}",
        ],
        "expect": {"R2"},
    },
    {
        "name": "⑯ 对照组：本批评案的形状写在请求处理函数里必须抓（排除不得吞掉真缺陷）",
        "lines": [
            "        let binding = CodeBinding {",
            "            totp_enabled: false,",
            "            tid: rt_binding.tid,",
            "        };",
        ],
        "expect": {"R2"},
    },
    {
        "name": "⑰ 对照组：fn default 关闭之后的**模块级构造点**仍必须被抓"
        "（⑮b 由下一个函数头洗白，只有 depth 复位能证明排除止于函数体）",
        "lines": [
            "impl Default for SsoConfig {",
            "    fn default() -> Self {",
            "        Self { introspection_enabled: false, }",
            "    }",
            "}",
            "pub const GATE_VO: CaptchaVo = CaptchaVo {",
            "    captcha_enabled: false,",
            "};",
        ],
        "expect": {"R2"},
    },
]


def selftest() -> int:
    bad = 0
    # b207 F2：声明形 #[cfg(test)] mod x; 之后的生产码不得被截除（旧 break 刀口会吞掉）。
    # 双向：声明之后的生产占位常量必须仍被 scan_text 抓到；测试块内的同名常量必须被剔。
    decl_text = "\n".join([
        "pub struct Early { totp_enabled: false, }",
        "#[cfg(test)]",
        "mod tests;",
        "pub struct Late { email_enabled: false, }",
    ])
    decl_lines = production_lines_from_text(decl_text)
    decl_hits = scan_text(decl_lines)
    decl_rules = {r for _, r, _ in decl_hits}
    if "R2" not in decl_rules or not any("email_enabled" in t for _, _, t in decl_hits):
        bad += 1
        print("  ❌ [BAD] F2 声明形之后的生产占位常量被截除（email_enabled 未命中）")
    else:
        print("  ✅ [OK] F2 声明形 #[cfg(test)] mod x; 之后的生产码仍被扫描")
    block_text = "\n".join([
        "pub struct Early { totp_enabled: false, }",
        "#[cfg(test)]",
        "mod tests {",
        "    pub struct Late { email_enabled: false, }",
        "}",
    ])
    block_lines = production_lines_from_text(block_text)
    block_hits = scan_text(block_lines)
    if any("email_enabled" in t for _, _, t in block_hits):
        bad += 1
        print("  ❌ [BAD] F2 测试块内的占位常量被误当生产码（block 截除失效）")
    else:
        print("  ✅ [OK] F2 测试块内占位常量被正确剔除")
    for c in SYNTH:
        got = {r for _, r, _ in scan_text(c["lines"])}
        ok = got == c["expect"]
        if not ok:
            bad += 1
        print(f"  {'✅ [OK]' if ok else '❌ [BAD]'} {c['name']} —— 命中 {sorted(got) or '∅'}，期望 {sorted(c['expect']) or '∅'}")
    # b247 G2 夹具：成员 crate（不在 root_dir 目录树下）的假能力位，只有 files_iter
    # 口径能扫到；旧 os.walk(root_dir) 看不见——这是"目录不在视野里"的假绿形态。
    import tempfile
    import shutil

    ws_tmp = tempfile.mkdtemp(prefix="placeholder_ws_")
    try:
        root_scan = os.path.join(ws_tmp, "root")  # 旧口径只扫这里（空）
        member_dir = os.path.join(ws_tmp, "member", "src")
        os.makedirs(root_scan, exist_ok=True)
        os.makedirs(member_dir, exist_ok=True)
        fake_rs = os.path.join(member_dir, "fake.rs")
        with io.open(fake_rs, "w", encoding="utf-8") as fh:
            fh.write("pub struct Vo {\n    totp_enabled: false,\n}\n")
        member_rel = "member/src/fake.rs"
        old_r = scan_tree(root_scan, [])
        new_r = scan_tree(root_scan, [], [(member_rel, Path(fake_rs))])
        old_has = any("totp_enabled" in v["text"] for v in old_r["violations"])
        new_has = any("totp_enabled" in v["text"] for v in new_r["violations"])
        if old_has or not new_has:
            bad += 1
            print("  ❌ [BAD] G2 成员 crate 采集面：旧口径应看不见、files_iter 应抓到")
        else:
            print("  ✅ [OK] G2 成员 crate 假能力位只有 workspace 口径能抓到（旧口径假绿）")
    finally:
        shutil.rmtree(ws_tmp, ignore_errors=True)
    # 真实树正控：扫描器必须真能读到本仓生产码（读不到 = 上面全绿也没有意义）
    # b247 G2：走 workspace 单源（根 + 成员 crate），与本体同一采集面（rel 补仓根前缀）。
    _axum_root = Path(AXUM).parent
    _prefix = os.path.basename(os.path.normpath(str(_axum_root)))
    r = scan_tree(
        AXUM,
        load_allow(),
        [(f"{_prefix}/{rel}", path) for rel, path in workspace_prod_rust_files(_axum_root)],
    )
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
    axum_root = Path(AXUM).parent
    if not os.path.isdir(AXUM):
        print(f"[FATAL] 判据源缺失：{AXUM} 不存在（不得把「没扫到」读成「没问题」）")
        return 2
    allow = load_allow()
    # b247 G2：全 workspace 采集（根 + governance/migration 成员），成员 src 缺失/面空由
    # prod_face 逐个 fail-closed。prod_face 返回相对 crate 根的 rel（根 `src/x.rs`、
    # 成员 `member/src/x.rs`），而本脚本 allow 表与旧 os.walk 口径是相对仓根的
    # `stepby-axum/src/x.rs`——这里补上仓根前缀，保持豁免表逐字符不变（不制造假漂移）。
    axum_prefix = os.path.basename(os.path.normpath(str(axum_root)))
    ws_files = [
        (f"{axum_prefix}/{rel}", path) for rel, path in workspace_prod_rust_files(axum_root)
    ]
    r = scan_tree(AXUM, allow, ws_files)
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
