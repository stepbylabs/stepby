"""Rust 词法屏蔽的**单一事实源**（b214）：块注释（含嵌套）、行注释、字符串字面量。

## 为什么要有这一份

b212/b213 连续给三把门禁补"注释不得决定刀口"，但各写各的：
- `prod_face.prod_spans` 判 `#[cfg(test)]` 只看 `line.strip()`，块注释内独立成行的属性
  被当真刀 ⇒ 下游 iflet_ok / rust_hygiene / placeholder 三把零容忍门禁整段漏扫（b214 候选 1）；
- `pg_placeholder.prod_view` 同样逐行匹配，第二份实现同缺陷（候选 2）；
- `pg_placeholder.mask_code_noise`（b213）块注释遇首个 `*/` 即停，Rust 其实支持嵌套
  `/* /* */ */`，嵌套内的 `DatabaseBackend::Postgres` 残留到代码面 ⇒ S3 假绿（候选 3）。

三处同源、口径已漂。本模块提供两个纯函数，三者一律 import 本模块，禁止再写第四份：

- :func:`rust_code_lines` —— 逐行代码视图：块注释（含嵌套）内的字符置空格（保行/保偏移），
  字符串/字符字面量/raw string 原样保留（它们里的 `#[cfg(test)]` 归各自调用方按词法处理），
  行注释 `//` 截断到行尾。**用于"判某行是不是代码行"的刀口**（prod_spans / prod_view）。
- :func:`rust_mask_noise` —— 等长掩码视图：块注释、行注释、字符串、字符字面量、raw string
  全部置空格（换行保留）。**用于"判据只看代码结构"的窗口**（mask_code_noise）。

## 词法口径（Rust 实在语法，不用正则近似）

- 块注释 `/ * … * /` **可嵌套**：遇 `/*` 深度 +1，`*/` 深度 -1，归零才结束。
- 原始字符串 `r"…"` / `r#"…"#` / `r##"…"##`：内部所有注释符都不是注释。
- 普通字符串 `"…"`（含 `\\` 转义）、字符字面量 `'x'` / `'\\''`；生命周期 `'a` 不是字符字面量
  （无闭合 `'`），按普通字符处理，避免把 `&'a` 后的内容吞掉。
- 行注释 `//` 到行尾；字符串/字符/raw string 内的 `//` 不截断。

纯函数、无 IO、无第三方依赖；selftest 内置双向夹具（含三条 b214 反例）。
"""

from __future__ import annotations

# b246：selftest 打印中文，GBK 控制台上首条即 UnicodeEncodeError；本门禁要求所有含非 ASCII 的脚本显式设 UTF-8。
import sys as _pcd_sys
if hasattr(_pcd_sys.stdout, "reconfigure"):
    _pcd_sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _pcd_sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _blank_range(chars: list[str], start: int, end: int) -> None:
    """把 [start, end) 内置空格，换行保留（保行号/保偏移）。"""
    for j in range(start, end):
        if chars[j] != "\n":
            chars[j] = " "


def _is_one_char_literal(inner: str) -> bool:
    """inner（引号之间、不含两端 `'`）是否恰好是一个 Rust char 字面量内容。

    b222：`'x'` / `'中'`（单字符）、`'\\n'` / `'\\''` / `'\\\\'`（简单转义）、
    `'\\x41'`（两位 hex）、`'\\u{1F600}'`（Unicode 花括号）才是字符字面量。
    `'a>(x: &'` 这类多字符 inner 是生命周期误配，必须返回 False。
    """
    if not inner:
        return False
    if inner[0] != "\\":
        return len(inner) == 1
    if len(inner) == 2:
        return inner[1] in "nrt0\\'\""
    if len(inner) == 4 and inner[1] == "x":
        return all(c in "0123456789abcdefABCDEF" for c in inner[2:])
    # b222 主审修正：inner 是引号内原文，含前导反斜杠（源码 `'\u{1b}'` ⇒ inner=`\u{1b}`）。
    # 半成品误写 startswith("u{")（无前导 `\`）⇒ 合法 Unicode 转义被判为生命周期而不 mask，
    # 在 rust_mask_noise 视图里留下字符字面量内容 ⇒ 取不到当没有的假绿。这里同时校正前缀与切片。
    if inner.startswith("\\u{") and inner.endswith("}") and len(inner) > 4:
        return all(c in "0123456789abcdefABCDEF" for c in inner[3:-1])
    return False


def _scan(text: str, *, mask_strings: bool) -> str:
    """统一词法状态机。mask_strings=True → rust_mask_noise；False → rust_code_lines 的逐行基础。"""
    out = list(text)
    n = len(text)
    i = 0
    block_depth = 0
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""

        # --- 块注释（含嵌套）：无论 mask_strings 与否都屏蔽 ---
        if block_depth:
            if ch == "/" and nxt == "*":
                _blank_range(out, i, i + 2)
                block_depth += 1
                i += 2
                continue
            if ch == "*" and nxt == "/":
                _blank_range(out, i, i + 2)
                block_depth -= 1
                i += 2
                continue
            _blank_range(out, i, i + 1)
            i += 1
            continue

        # --- raw string：r"…" / r#"…"# / r##"…"## / br"…" ---
        raw_start = -1
        j = i
        if ch in "rb" and nxt in 'r"#':
            if nxt == "r":
                # br"..." / rb"..."：前缀两字母
                j = i + 2
            else:
                j = i + 1
            hashes = 0
            while j < n and text[j] == "#":
                hashes += 1
                j += 1
            if j < n and text[j] == '"':
                raw_start = i
        elif ch == "r":
            j = i + 1
            hashes = 0
            while j < n and text[j] == "#":
                hashes += 1
                j += 1
            if j < n and text[j] == '"':
                raw_start = i
        if raw_start >= 0:
            # 找闭合 '"' + 等量 '#'
            k = j + 1
            closed = -1
            while k < n:
                if text[k] == '"':
                    tail = k + 1
                    if all(t < n and text[t] == "#" for t in range(tail, tail + hashes)):
                        closed = tail + hashes
                        break
                k += 1
            end = closed if closed >= 0 else n
            if mask_strings:
                _blank_range(out, raw_start, end)
            i = end
            continue

        # --- 普通字符串 "…" ---
        if ch == '"':
            k = i + 1
            while k < n:
                if text[k] == "\\":
                    k += 2
                    continue
                if text[k] == '"':
                    k += 1
                    break
                k += 1
            if mask_strings:
                _blank_range(out, i, k)
            i = k
            continue

        # --- 字符字面量 'x' / '\'' ---
        # b222：找到闭合 `'` 后必须验证引号内**恰好一个逻辑字符**。旧实现见到任意闭合
        # 就当字符字面量吞，于是 `&'a str, b: &'a str` 从首个 `'` 到第二个 `'` 的
        # `<'a str, b: &` 被整段吞成空格（生命周期误配）——判据关键字若落在其间即假绿。
        # 验证后：`'a` 这种多字符 inner 判为生命周期，首个 `'` 当普通字符发射继续扫描。
        if ch == "'":
            k = i + 1
            closed = -1
            while k < n:
                if text[k] == "\\":
                    k += 2
                    continue
                if text[k] == "'":
                    closed = k
                    break
                if text[k] == "\n":
                    break
                k += 1
            if closed >= 0 and _is_one_char_literal(text[i + 1 : closed]):
                end = closed + 1
                if mask_strings:
                    _blank_range(out, i, end)
                i = end
                continue
            # 否则（无闭合 / inner 非单字符）按普通字符继续，让后续词法正常推进

        # --- 行注释 // ---
        if ch == "/" and nxt == "/":
            k = i
            while k < n and text[k] != "\n":
                k += 1
            _blank_range(out, i, k)
            i = k
            continue

        # --- 块注释起 ---
        if ch == "/" and nxt == "*":
            _blank_range(out, i, i + 2)
            block_depth = 1
            i += 2
            continue

        i += 1
    return "".join(out)


def rust_mask_noise(text: str) -> str:
    """等长掩码：字符串、字符字面量、raw string、行注释、块注释（含嵌套）全置空格。"""
    return _scan(text, mask_strings=True)


def rust_code_lines(text: str) -> list[str]:
    """逐行代码视图：块注释（含嵌套）与行注释置空格、字符串原样保留。行数与原文一致。"""
    masked = _scan(text, mask_strings=False)
    return masked.split("\n")


def selftest() -> int:
    """双向夹具：b214 三条反例必须被剥掉，正控代码必须保留，行数/偏移必须不变。"""
    cases: list[tuple[str, str, str, str]] = [
        # (label, input, expected_code_view_first_line_contains/excludes, mode)
        # 嵌套块注释内的属性行：code 视图必须为空、不能触发刀口
        ("nested_block_attr", "/*\n#[cfg(test)]\n*/\npub fn prod() {}", "block", "code"),
        # 单行块注释 + 真生产属性：必须保留
        ("real_attr", "/* lead */\n#[cfg(test)]\nmod t;", "attr", "code"),
        # 嵌套块注释内的 Postgres：mask 视图必须不含
        ("nested_postgres", '/* outer /* inner */ DatabaseBackend::Postgres */\nlet s = f("?");',
         "no_postgres", "mask"),
        # 字符串内的属性字样不得进代码视图判定（code 视图保留字符串，但块注释判定不受其干扰）
        ("string_attr_not_comment", 'let u = "r#/* not comment */";\npub fn prod() {}',
         "keeps_string", "code"),
        # raw string 内有 /* 不得开启块注释
        ("raw_string", 'let r = r##"a /* b"##;\npub fn prod() {}',
         "keeps_prod", "code"),
        # 字符字面量 '/' 不得当注释起
        ("char_slash", "let c = '/'; // tail\npub fn prod() {}", "keeps_char", "code"),
        # 行注释截断
        ("line_comment", "let x = 1; // #[cfg(test)]\npub fn prod() {}", "keeps_prod", "code"),
        # b222：生命周期标注不得被误当字符字面量吞掉（假绿入口）。
        # old: 首个 ' 到下一个 ' 之间的 `'a, 'b>(a: &` 被吞成空格；new: 原样保留。
        ("lifetime_between_code",
         "fn f<'a, 'b>(a: &'a str, b: &'b str) { tokio::spawn(work()); }",
         "keeps_lifetimes", "mask"),
        # 对照组：合法字符字面量仍须被 mask 吞（新验证不得把它们误判成生命周期而保留）。
        # b222 主审补 `\x41` / `\u{1b}` / `\u{1F600}`：半成品的 unicode 前缀判据漏前导反斜杠，
        # 会让这类字面量残留到掩码视图（假绿），夹具必须钉死它们也被吞。
        ("char_escape_still_masked",
         "fn f() { let a = '\\n'; let b = '\\\\'; let c = '\\''; let d = '\\x41'; "
         "let e = '\\u{1b}'; let g = '\\u{1F600}'; }",
         "no_char_lit", "mask"),
    ]
    bad: list[str] = []
    for label, src, want, mode in cases:
        got_lines = rust_code_lines(src)
        got_mask = rust_mask_noise(src)
        if len(got_lines) != len(src.split("\n")):
            bad.append(f"{label}: 行数变了 {len(src.splitlines())}→{len(got_lines)}")
        if len(got_mask) != len(src):
            bad.append(f"{label}: 掩码长度变了 {len(src)}→{len(got_mask)}")
        joined = "\n".join(got_lines)
        if want == "block" and "#[cfg(test)]" in joined:
            bad.append(f"{label}: 块注释内属性残留到代码视图")
        if want == "attr" and "#[cfg(test)]" not in joined:
            bad.append(f"{label}: 真属性被误剥")
        if want == "no_postgres" and "DatabaseBackend::Postgres" in got_mask:
            bad.append(f"{label}: 嵌套注释内 Postgres 残留到掩码视图")
        if want == "keeps_string" and "r#/* not comment */" not in joined:
            bad.append(f"{label}: 字符串内容被 code 视图误剥")
        if want == "keeps_prod" and "pub fn prod() {}" not in joined:
            bad.append(f"{label}: 真生产码被误剥")
        if want == "keeps_char" and "'/'" not in joined:
            bad.append(f"{label}: 字符字面量被误剥")
        if want == "keeps_lifetimes" and "'a, 'b" not in got_mask:
            bad.append(f"{label}: 生命周期标注被误当字符字面量吞掉（假绿入口，中间真代码随lost）")
        if want == "no_char_lit" and any(
            lit in got_mask for lit in ("'\\n'", "'\\\\'", "'\\''", "'\\x41'", "'\\u{1b}'", "'\\u{1F600}'")
        ):
            bad.append(f"{label}: 合法转义字符字面量未被 mask（新验证误判成生命周期）")
    # 嵌套深度活性：三个 /* 配三个 */ 后生产码必须回来
    deep = "/* a /* b /* c */ d */ e */\n#[cfg(test)]\nmod t;\npub fn ok() {}"
    deep_code = "\n".join(rust_code_lines(deep))
    if "mod t;" not in deep_code or "#[cfg(test)]" not in deep_code:
        bad.append("嵌套深度归零后真属性/声明未恢复（深度计数错）")
    if bad:
        print("[rust_lex selftest] FAIL")
        for b in bad:
            print("  -", b)
        return 1
    print(f"[rust_lex selftest] PASS {len(cases)} 夹具 + 嵌套深度活性")
    return 0


if __name__ == "__main__":
    raise SystemExit(selftest())
