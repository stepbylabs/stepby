#!/usr/bin/env python3
"""PG 占位符形状锁（b83 新增）：裸 SQL 必须**显式声明**它是方言安全的。

## 判据成立的前提（两条都在本机实测，不接受注释声明）

1. **PostgreSQL 不吃 `?` 占位符**。本机 `postgres:17-alpine`（与
   `deploy/docker-compose.db.yml` 交付的镜像同版本）实测：

   ```text
   PREPARE p1 AS SELECT 1 WHERE 1 = ?;   ⇒ ERROR:  syntax error at or near ";"
   PREPARE p2 AS SELECT 1 WHERE 1 = $1;  ⇒ PREPARE
   ```

2. **sea-orm 2.0.4 的执行路径不翻译占位符**。`Statement::from_sql_and_values` 只把 SQL
   原样存下（`statement.rs:56-60`）；`?` → `$n` 的 `inject_parameters` **只**出现在
   `impl fmt::Display for Statement`（`statement.rs:76-95`，调试打印用），执行侧
   `driver/sqlx_postgres.rs:346-351` 是 `sqlx::query_with(AssertSqlSafe(stmt.sql), …)`。
   本仓 `src/shared_store/local_store.rs` 的注释曾长期写着"sea-orm 负责 PG 端 `$n` 转译"，
   那是 41 处裸 SQL（LocalStore 31 + 生产码 10）写法的来源——台账 b83 §3 记这次证伪。

## 判据形状

对每个生产码里的 `…::from_sql_and_values(` 调用，要求它满足**至少一条**方言安全声明：

- `S1` 走本仓唯一事实源 `common::sql_dialect::stmt` / `stmt_vec`（推荐形态）；
- `S2` SQL 实参里有 `ph(` ——按 backend 生成占位符的既有本地助手（8 处副本，登记 b83 N-27）；
- `S3` 调用处在 `… DatabaseBackend::Postgres` 的方言分支视野里（每档各写自己的占位符）。

三者都不满足 ⇒ 违规。`#[cfg(test)]` 之后的内容不算（测试夹具按 dev 库 SQLite 写）；
截断点只认**代码行**——注释里写的 `#[cfg(test)]` 不得当刀（b82 §16 同条纪律，
第 ⑦ 组合成用例专门钉这一点）。

## 为什么不是"数 `?` 的个数"

第一版这么写过，两个后果：把 Rust 的 `.ok()?` 当占位符（56 处"违规"里 45 处是假的），
以及**看不见** `format!` 拼出来、占位符来自另一个变量的 SQL（`ai/service.rs` 的
`{where_sql}` 正是这一类）。改成"必须显式声明"后，漏网的唯一形态是"新增第四种声明"——
那正是评审该拦住的东西。

用法：
    python scripts/pg_placeholder_scan.py            # 列站点（有违规 ⇒ EXIT=1）
    python scripts/pg_placeholder_scan.py --selftest # 合成双向（含两条刀口控制组）
    python scripts/pg_placeholder_scan.py --json     # 机器可读
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

# b214：Rust 块注释词法单一事实源（块注释内属性不得当刀口）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.rust_lex import rust_code_lines, rust_mask_noise  # noqa: E402

# 仓库根 = 本脚本位置反推（不得写死任何副本树）
ROOT = Path(__file__).resolve().parents[1]
AXUM = ROOT / "stepby-axum"
# 采集根：后端生产码。相对 `AXUM`，这样合成夹具能复用同一个 scan()。
# b239：补 `governance/src` —— 同工作区的第二个 crate 里同样会写裸 SQL。
# `dialect_audit.py` 的采集面早已含它（`stepby-axum/governance/src`），两把尺口径不一致时
# 新文件落进哪一边全凭运气：本锁漏扫却报"零违规"，是最难发现的那种假绿。
ROOTS = ["src", "migration/src", "governance/src"]
# 判据自己的家必然含被禁形态的示例串（同 prod_scan 的 SCANNER_SELF 纪律）
SELF_EXEMPT = {"src/common/sql_dialect.rs"}
CALL_RE = re.compile(r"from_sql_and_values\s*\(")
DIALECT_BRANCH = re.compile(r"DatabaseBackend::Postgres|DbBackend::Postgres")
# b241：S2 的 `ph(` 必须是**真函数调用**——裸子串会把 `graph(` / `seraph(` 这类
# 无关标识符的尾部当成方言助手，洗绿后接的裸 `?` SQL（真树 flow_graph.rs 里
# `graph(` 有 30+ 处，已具备触发条件）。负向先行断言要求左侧不是标识符字符。
PH_CALL_RE = re.compile(r"(?<![A-Za-z0-9_])ph\s*\(")
# b241：S3 的方言声明必须在**同一个函数体**内。此前取调用点前固定 1500 字符的
# 宽窗，前一个无关函数里的 `DatabaseBackend::Postgres =>` 就能洗绿后一个函数的
# 裸 `?` SQL（两调用相距 90 字符即可复现）。函数起点在掩码视图上找，避免字符串
# 里的 `fn foo(` 干扰；找不到函数起点时才退回固定窗。
# b245：函数起点判据**不认 `fn name(` 的正则**——它匹配不上泛型/生命周期函数
# `fn foo<T: Clone>(` / `fn bar<'a>(`，于是这类函数里的裸 `?` SQL 找不到本函数起点，
# 回退固定窗后把上一个函数的方言分支当成本函数的声明而洗绿（端到端合成复现：
# 泛型函数的裸 `?` findings=0、改成非泛型同名函数 findings=1）。改为在掩码视图上
# `rfind("fn ")` 直接定位最近的 `fn ` 关键字——与 `dialect_audit.function_scope_end`
# 同一口径：泛型/lifetime/const/async/pub 一视同仁，且字符串/注释已被掩码置空不会干扰。
def fn_scope_start(masked: str, pos: int, fallback_chars: int) -> int:
    """`pos` 所在函数的 `fn ` 关键字起点（掩码视图），找不到才退回固定窗。"""
    at = masked.rfind("fn ", 0, pos)
    return at if at != -1 else max(0, pos - fallback_chars)


WIDE_FALLBACK_CHARS = 1500


def string_spans(text: str) -> list[tuple[int, int]]:
    """所有字符串字面量的半开区间（支持 r"" / b"" 前缀与转义）。"""
    spans: list[tuple[int, int]] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "rb" and i + 1 < n and text[i + 1] == '"':
            i += 1
            c = '"'
        if c == '"':
            start, i = i, i + 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                i += 1
            spans.append((start, i))
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        i += 1
    return spans


def mask_code_noise(text: str) -> str:
    """把字符串/字符/raw string/行注释/块注释（含嵌套）替换为等长空格（保留换行）。

    b213：S1/S2/S3 判据此前打在裸文本窗口上被邻近注释洗绿；b214：本地那份词法又漏了
    Rust 块注释嵌套（`/* /* */ */` 里首个 `*/` 即停 ⇒ 注释内 Postgres 残留 ⇒ S3 假绿）。
    两份实现同根漂移，现统一委托 lib.rust_lex 单一事实源——等长掩码保住偏移，
    call_text / wide 切片下标仍可直接用。判据只应看代码结构。
    """
    return rust_mask_noise(text)


def call_close(text: str, open_paren: int) -> int:
    """返回与 `(` 配对的 `)` 下标（跳过字符串字面量）；找不到返回 -1。"""
    spans = string_spans(text)
    depth, i = 0, open_paren
    while i < len(text):
        skip_end = next((b for a, b in spans if a <= i < b), None)
        if skip_end:
            i = skip_end
            continue
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def has_placeholder_literal(sql_arg: str) -> bool:
    """SQL 实参（可含 format!/变量）里，**字符串字面量内**是否出现 `?`。"""
    return any(sql_arg[a:b].count("?") for (a, b) in string_spans(sql_arg))


def classify(text: str, m: re.Match) -> str | None:
    """返回声明形态（S0/S1/S2/S3）；None = 这条裸 SQL 没有任何方言安全声明。"""
    open_paren = text.index("(", m.start())
    close = call_close(text, open_paren)
    if close < 0:
        return None
    call_text = text[m.start() : close + 1]
    if not has_placeholder_literal(call_text):
        return "S0-无占位符"
    # b213：方言安全声明必须在**代码结构**上成立，不能靠邻近裸文本：
    #  - S1 只认调用实参内出现 sql_dialect::stmt（删掉此前 head 400 字邻近——
    #    一句 `// 参见 common::sql_dialect::stmt` 注释即可洗绿）；
    #  - S2 的 ph( 可能在构造 SQL 的上游语句里（s2_ph_closure：SQL 由 format!+ph 拼出），
    #    故保留有限邻近窗，但改在掩码视图上搜——注释里的 `// ph(...)` 不再能洗绿；
    #  - S3 在剥掉字符串/注释的掩码视图上搜方言 match arm（此前裸文本里
    #    `/* DatabaseBackend::Postgres */` 块注释即可洗绿）。
    code_call = mask_code_noise(call_text)
    # 掩码等长 ⇒ 同一份视图上定位函数起点，下标直接切原文掩码。
    masked = mask_code_noise(text)
    # S3/S2 的"上游视野"必须止于本函数起点：跨函数的方言分支/助手与这条 SQL 无关。
    # b245：起点用掩码视图的 rfind("fn ")（见 fn_scope_start），不用"fn name(" 正则——
    # 后者匹配不上泛型函数，会把上一个函数的方言分支误当本函数声明而洗绿。
    scope_start = fn_scope_start(masked, m.start(), WIDE_FALLBACK_CHARS)
    wide = masked[scope_start : close + 1]
    if "sql_dialect::stmt" in code_call:
        return "S1-共享事实源"
    if PH_CALL_RE.search(code_call) or PH_CALL_RE.search(wide):
        return "S2-本地方言助手"
    if DIALECT_BRANCH.search(wide):
        return "S3-方言分支"
    return None


def prod_view(text: str) -> str:
    """生产视图：在**代码行**上的 `#[cfg(test)]` 处截断（注释里的字面量不得当刀）。

    b214：判据改走 rust_lex 单一事实源——字符串/字符/raw string/行注释/块注释（含嵌套）
    全部在掩码视图里置空格，只有真代码行上的属性才截断。此前逐行 `line.strip()` 匹配，
    块注释内独立成行的 `#[cfg(test)]`（无 `*` 前缀）被当真刀，其后裸 `?` SQL 整段漏报。
    掩码等长保偏移，截断下标直接可在原文 text 上定位。
    """
    mask = rust_mask_noise(text)
    start = 0
    for line in text.splitlines(keepends=True):
        masked_line = mask[start : start + len(line)]
        if "#[cfg(test)]" in masked_line:
            return text[: start + masked_line.find("#[cfg(test)]")]
        start += len(line)
    return text


def scan(base: Path = AXUM, roots: list[str] | None = None) -> list[dict]:
    hits: list[dict] = []
    for r in roots or ROOTS:
        d = base / r
        if not d.is_dir():
            # 采集根缺失必须响亮失败："没跑"与"跑了且干净"必须可区分
            raise SystemExit(f"[FATAL] 采集根不存在：{d}（本锁没有跑，不是通过）")
        for path in sorted(d.rglob("*.rs")):
            rel = path.relative_to(base).as_posix()
            if rel in SELF_EXEMPT or "integration_tests" in rel or rel.endswith("/tests.rs"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            prod = prod_view(text)
            for m in CALL_RE.finditer(prod):
                if classify(prod, m) is None:
                    hits.append(
                        {
                            "file": rel,
                            "line": prod[: m.start()].count("\n") + 1,
                            "snippet": prod[m.start() : m.start() + 88]
                            .replace("\n", " ")
                            .strip(),
                        }
                    )
    return hits


SYNTH: list[tuple[str, str, int]] = [
    (
        "naked_question_mark",
        'let s = Statement::from_sql_and_values(\n    backend,\n    "SELECT * FROM t WHERE a = ?",\n    [v.into()],\n);\n',
        1,
    ),
    (
        "s1_shared_helper",
        'let s = crate::common::sql_dialect::stmt(\n    backend,\n    "SELECT * FROM t WHERE a = ?",\n    [v.into()],\n);\n',
        0,
    ),
    (
        "s2_ph_closure",
        'let ph = |i: usize| -> String { format!("${i}") };\nlet sql = format!("SELECT * FROM t WHERE a = {}", ph(1));\nlet s = Statement::from_sql_and_values(backend, sql, [v.into()]);\n',
        0,
    ),
    (
        "s3_dialect_match",
        'let sql = match backend {\n    DatabaseBackend::Postgres => "UPDATE t SET a = $1",\n    _ => "UPDATE t SET a = ?",\n};\nlet s = Statement::from_sql_and_values(backend, sql, [v.into()]);\n',
        0,
    ),
    (
        "no_placeholder_at_all",
        'let s = Statement::from_sql_and_values(backend, "DELETE FROM t WHERE k = 1", []);\nlet x = opt.ok()?;\nlet y = call::<Option<i32>>()?;\n',
        0,
    ),
    (
        "test_module_is_cut",
        'fn a() { let s = Statement::from_sql_and_values(backend, "SELECT ? ", [v.into()]); }\n#[cfg(test)]\nmod t { fn b() { let s = Statement::from_sql_and_values(backend, "SELECT ? ", [v.into()]); } }\n',
        1,
    ),
    (
        "comment_literal_is_not_a_cut",
        '/// 说明：`#[cfg(test)]` 里的用例不算违规\nfn a() { let s = Statement::from_sql_and_values(backend, "SELECT ?", [v.into()]); }\n',
        1,
    ),
    # b213：方言安全声明必须在代码结构上成立，注释/无关调用不得洗绿
    (
        "s1_helper_comment_cannot_wash_green",
        '// 参见 common::sql_dialect::stmt 的用法\nfn a() { let s = Statement::from_sql_and_values(backend, "SELECT ?", [v.into()]); }\n',
        1,
    ),
    (
        "s1_other_call_cannot_wash_green",
        'let other = crate::common::sql_dialect::stmt(backend, "SELECT 1", []);\nlet s = Statement::from_sql_and_values(backend, "SELECT ?", [v.into()]);\n',
        1,
    ),
    (
        "s3_block_comment_cannot_wash_green",
        '/* 参考 DatabaseBackend::Postgres 分支写法 */\nfn a() { let s = Statement::from_sql_and_values(backend, "SELECT ?", [v.into()]); }\n',
        1,
    ),
    (
        "s3_line_comment_cannot_wash_green",
        '// DatabaseBackend::Postgres 在这里分支\nfn a() { let s = Statement::from_sql_and_values(backend, "SELECT ?", [v.into()]); }\n',
        1,
    ),
    # b214：块注释（含嵌套）内的东西不得决定刀口/洗绿
    (
        "s3_nested_block_comment_cannot_wash_green",
        '/* outer /* inner */ DatabaseBackend::Postgres */\nfn a() { let s = Statement::from_sql_and_values(backend, "SELECT ?", [v.into()]); }\n',
        1,
    ),
    (
        "block_comment_cfg_attr_is_not_a_cut",
        '/*\n#[cfg(test)]\n*/\nfn a() { let s = Statement::from_sql_and_values(backend, "SELECT ?", [v.into()]); }\n',
        1,
    ),
    (
        "nested_block_comment_cfg_attr_is_not_a_cut",
        '/* outer /* inner */ still comment\n#[cfg(test)]\n*/\nfn a() { let s = Statement::from_sql_and_values(backend, "SELECT ?", [v.into()]); }\n',
        1,
    ),
    # b241：无关标识符的尾部 `ph(` 不得洗绿（真树 flow_graph.rs 的 graph( 已具触发条件）
    (
        "s2_graph_suffix_cannot_wash_green",
        'fn a() {\n    let _ = graph(node);\n    let s = Statement::from_sql_and_values(backend, "DELETE FROM u WHERE id = ?", [id.into()]);\n}\n',
        1,
    ),
    (
        "s2_real_ph_call_still_washes_green",
        'fn a() {\n    let sql = format!("DELETE FROM u WHERE id = {}", ph(1));\n    let s = Statement::from_sql_and_values(backend, sql, [v.into()]);\n}\n',
        0,
    ),
    # b241：上一个函数里的方言分支不得洗绿下一个函数的裸 SQL
    (
        "s3_cross_function_cannot_wash_green",
        'fn safe() {\n    let sql = match backend { DatabaseBackend::Postgres => "UPDATE t SET a = $1", _ => "UPDATE t SET a = ?" };\n    let _ = Statement::from_sql_and_values(backend, sql, [v.into()]);\n}\nfn vulnerable() {\n    let s = Statement::from_sql_and_values(backend, "DELETE FROM u WHERE id = ?", [id.into()]);\n}\n',
        1,
    ),
    # b245：泛型/生命周期函数里的裸 ? SQL 不得被上一个函数的方言分支洗绿。
    # 旧 FN_START_RE 要求 `fn name(`，匹配不上 `fn name<T>(` ⇒ 起点回退到上一个函数 ⇒ 假绿。
    (
        "s3_generic_fn_cannot_wash_green",
        'fn safe() {\n    let sql = match backend { DatabaseBackend::Postgres => "UPDATE t SET a = $1", _ => "UPDATE t SET a = ?" };\n    let _ = Statement::from_sql_and_values(backend, sql, [v.into()]);\n}\nfn vulnerable<T: Clone>(x: T) {\n    let s = Statement::from_sql_and_values(backend, "DELETE FROM u WHERE id = ?", [id.into()]);\n}\n',
        1,
    ),
    (
        "s3_lifetime_fn_cannot_wash_green",
        'fn safe() {\n    let sql = match backend { DatabaseBackend::Postgres => "UPDATE t SET a = $1", _ => "UPDATE t SET a = ?" };\n    let _ = Statement::from_sql_and_values(backend, sql, [v.into()]);\n}\nfn vulnerable<\'a>(x: &\'a str) {\n    let s = Statement::from_sql_and_values(backend, "DELETE FROM u WHERE id = ?", [id.into()]);\n}\n',
        1,
    ),
]


def run_selftest() -> int:
    tmp = AXUM / "src" / "_pgsynth_"
    fails: list[str] = []
    try:
        tmp.mkdir(parents=True, exist_ok=True)
        for name, src, _expect in SYNTH:
            (tmp / f"{name}.rs").write_text(src, encoding="utf-8")
        found: dict[str, list[dict]] = {}
        for h in scan(base=AXUM, roots=["src/_pgsynth_"]):
            found.setdefault(Path(h["file"]).stem, []).append(h)
        for name, _src, expect in SYNTH:
            got = len(found.get(name, []))
            if got != expect:
                fails.append(f"{name}: 期望命中 {expect}，实测 {got}")
        # 自检输入探针：夹具必须真的落盘（"扫到 0 条"也可能只是因为文件没写出来）
        missing = [n for n, _, _ in SYNTH if not (tmp / f"{n}.rs").is_file()]
        if missing:
            fails.append(f"合成夹具缺失：{missing}")
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)
    if fails:
        print("SYNTH_FAIL:")
        for f in fails:
            print("  -", f)
        return 1
    live = scan()
    print(
        f"SYNTH_OK：{len(SYNTH)} 组双向通过（S1/S2/S3 各一条、无占位符与 Rust `?` 控制组、"
        f"cfg(test) 截断与注释字面量两条刀口控制组、b213 四条注释/无关调用洗绿反例、"
        f"b214 三条嵌套块注释反例、b245 两条泛型/生命周期函数洗绿反例）；真实仓当前违规 {len(live)} 处"
    )
    return 0


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if "--selftest" in sys.argv:
        return run_selftest()
    try:
        hits = scan()
    except SystemExit as e:
        print(e)
        return 2
    print(
        f"未声明方言安全的裸 SQL 站点：{len(hits)} 处"
        "（口径：S1 common::sql_dialect / S2 ph() / S3 方言 match 分支）"
    )
    for h in hits:
        print(f"  {h['file']}:{h['line']}  {h['snippet']}")
    if "--json" in sys.argv:
        print(json.dumps({"total": len(hits), "hits": hits}, ensure_ascii=False))
    if hits:
        print(
            "[FATAL] PG 部署下这些语句会在第一个 ? 上语法失败 ⇒ 判据红"
            "（修法：改走 common::sql_dialect::stmt）"
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
