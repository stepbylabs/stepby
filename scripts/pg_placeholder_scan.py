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
from prod_face import prod_mask  # noqa: E402  （b253：item-level cfg 测试区掩码单一事实源）
# b257：采集根从 Cargo.toml 的 workspace 成员派生（与 rust_hygiene / iflet_ok / placeholder_flag
# / metrics_doc 四把零容忍门禁共用单源），不再硬编码三目录——新增成员 crate 会静默漏扫裸 `?`。
from prod_face import workspace_crate_roots  # noqa: E402
# b250：S3 方言声明的判据改为「调用点落在方言分支 arm 内」（结构化区间），
# 复用 dialect_audit 的成熟实现 backend_match_ranges（纯函数、顶层无副作用），
# 不再用「本函数前缀出现 dialect token」的宽窗——后者让同函数内一条无关的
# 上游 match/ph 洗绿下游独立裸 ? SQL（端到端合成复现 findings=0，应为 1）。
from dialect_audit import backend_match_ranges  # noqa: E402

# 仓库根 = 本脚本位置反推（不得写死任何副本树）
ROOT = Path(__file__).resolve().parents[1]
AXUM = ROOT / "stepby-axum"
# 采集根：后端生产码。相对 `AXUM`，这样合成夹具能复用同一个 scan()。
# b239 起补 `governance/src`；b257 改为从 Cargo.toml workspace 成员派生——硬编码清单在
# 新增成员 crate 时会静默漏扫裸 `?`（"没扫到"被读成"零违规"）。派生结果当前为
# `["src", "governance/src", "migration/src"]`，与原清单逐字符一致（零误伤）；成员 crate
# 的 src 缺失/面空由 workspace_crate_roots 的上游 prod_rust_files 各自 fail-closed。
ROOTS = [
    ("" if c == AXUM else c.relative_to(AXUM).as_posix() + "/") + "src"
    for c in workspace_crate_roots(AXUM)
]
# 判据自己的家必然含被禁形态的示例串（同 prod_scan 的 SCANNER_SELF 纪律）
SELF_EXEMPT = {"src/common/sql_dialect.rs"}
CALL_RE = re.compile(r"from_sql_and_values\s*\(")
DIALECT_BRANCH = re.compile(r"DatabaseBackend::Postgres|DbBackend::Postgres")
# b241：S2 的 `ph(` 必须是**真函数调用**——裸子串会把 `graph(` / `seraph(` 这类
# 无关标识符的尾部当成方言助手，洗绿后接的裸 `?` SQL（真树 flow_graph.rs 里
# `graph(` 有 30+ 处，已具备触发条件）。负向先行断言要求左侧不是标识符字符。
PH_CALL_RE = re.compile(r"(?<![A-Za-z0-9_])ph\s*\(")
# b241/b245 的 S3 判据（函数体宽窗 → rfind("fn ")）在 b250 被"调用落在方言 arm 区间内"
# 的结构化判据取代（见 classify）：宽窗无法区分"上游无关 match"与"包裹调用的 match"，
# 兄弟语句间仍会串味洗绿，同族三次洗绿缺陷在这里收口。区间判据复用 dialect_audit 的
# backend_match_ranges，与方言审计本体单一事实源一致。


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
    # b251：调用边界与方言臂区间都必须在**掩码视图**上定位——原文视图里注释里的
    # `)` 会提前截断 call_close（`f(backend /* ) */, "…?", …)` ⇒ call_text 不含 `?`
    # ⇒ 走 S0 假绿）、注释里的 `if backend == DatabaseBackend::Postgres {` 会被
    # backend_match_ranges 当成真方言臂产生伪区间洗绿下游裸 SQL（端到端复现两者
    # 均 findings=0，应 1）。mask_code_noise 把注释/字符串置空、保留代码括号与
    # 方言 token，且与原串等长（下标通用）。
    masked = mask_code_noise(text)
    open_paren = masked.index("(", m.start())
    close = call_close(masked, open_paren)
    if close < 0:
        return None
    # 字符串字面量判定用原文（掩码把字符串置空，看不到 `?`）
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
    if "sql_dialect::stmt" in code_call:
        return "S1-共享事实源"
    # b250：S2/S3 的方言声明必须与**这条调用**直接关联，不得靠"本函数前缀宽窗"背书。
    # 旧口径 `wide = masked[fn起点 : close]` 里只要出现过 ph( 或 dialect token，
    # 同函数内一条**无关的**上游 match/ph 就把下游独立裸 ? SQL 洗绿——端到端合成复现：
    # 合法 S2 构造 sql1 后紧接一条 "DELETE … ?" 独立 SQL，违规数 0（应为 1）。
    # 这同时是 b241/b242/b245 三次固定窗/跨函数洗绿的同族残留（宽窗从 1500 缩到
    # 函数体，但仍覆盖整个函数前缀，兄弟语句之间仍会串味）。
    #
    # 新口径按声明形态分别收口：
    #  - S2：ph() 必须在调用实参内（`format!("…{}", ph(n))` 直接喂入）。上游构造
    #    SQL 变量的形态（`let sql = format!(…ph(n)); f(backend, sql, …)`）实参是变量、
    #    has_placeholder_literal 为假 ⇒ 早已走 S0 放过，不需要宽窗背书（19 组
    #    selftest + 真树 0 违规证实无形态依赖宽窗）。
    #  - S3：调用起点必须**落在方言分支 arm 的执行区间内**（`DbBackend::MySql => {…}`
    #    包裹住调用），复用 dialect_audit.backend_match_ranges 的成熟区间判据；
    #    这与 dialect_audit 本体的 S3 口径单一事实源一致，两把门禁不再各算一套。
    if PH_CALL_RE.search(code_call):
        return "S2-本地方言助手"
    # b251：用掩码而非原文喂 backend_match_ranges —— 原文里的注释方言臂
    # （`/* if backend == DatabaseBackend::Postgres { */`）会产出伪区间洗绿裸 SQL。
    if any(s <= m.start() < e for s, e, _ in backend_match_ranges(masked)):
        return "S3-方言分支"
    return None


def prod_view(text: str) -> str:
    """生产视图：把测试专用区间整行抹空格，其余生产码原样**等长保留**。

    b214 原实现在**第一个**真代码行 `#[cfg(test)]` 处截断到文末——但 Rust 允许 item-level
    `#[cfg(test)] fn helper()`（仅测试用的方法/构造器），其后仍有大量生产代码。真树
    `common/breaker.rs:292`、`common/dataset_scope.rs:61/70` 都命中，导致这些行之后的
    裸 `?` SQL 整段**从未被扫**（假绿，b253 F-A）。

    b253：改用 `prod_face.prod_mask` 单一事实源——它消费 `prod_spans`（能分辨 block/decl、
    只剔确定为测试专用的区间），等长保行地把测试区抹空格。这样：
    - item-level cfg 之后的生产码继续进扫描面（假绿修复）；
    - 真 `#[cfg(test)] mod tests {}` 块内测试码仍被抹（防一律放行）；
    - 等长 ⇒ 下游 `prod[:m.start()].count("\n")` 行号与原文对齐。
    classify 内部对 call_text 再叠 `mask_code_noise` 处理字符串/注释，二者正交。
    """
    return prod_mask(text)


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
    # b250：同函数内"上游无关声明洗绿下游独立裸 ? SQL"——宽窗口径下这两条都是假绿
    # （findings=0），新口径按"声明必须与本调用直接关联"判定，两条都应报违规。
    (
        "s2_sibling_ph_cannot_wash_green",
        'fn a() {\n    let ph = |i: usize| -> String { format!("${i}") };\n    let sql1 = format!("SELECT a FROM t WHERE id = {}", ph(1));\n    let _ = Statement::from_sql_and_values(backend, sql1, [v.into()]);\n    let s2 = Statement::from_sql_and_values(backend, "DELETE FROM u WHERE id = ?", [id.into()]);\n}\n',
        1,
    ),
    (
        "s3_sibling_match_cannot_wash_green",
        'fn a() {\n    let sql = match backend { DatabaseBackend::Postgres => "UPDATE t SET a = $1", _ => "UPDATE t SET a = ?" };\n    let _ = Statement::from_sql_and_values(backend, sql, [v.into()]);\n    let s2 = Statement::from_sql_and_values(backend, "DELETE FROM u WHERE id = ?", [id.into()]);\n}\n',
        1,
    ),
    # b251：注释里的方言臂/右括号不得当刀——原文视图下二者分别产出伪 S3 区间、
    # 截断 call_text 洗绿裸 ? SQL（均 findings=0 假绿）；掩码视图下正确报违规。
    (
        "s3_comment_dialect_arm_cannot_wash_green",
        'fn a(backend: DatabaseBackend) {\n    /* if backend == DatabaseBackend::Postgres { */\n    let s = Statement::from_sql_and_values(backend, "DELETE FROM u WHERE id = ?", [id.into()]);\n    /* } */\n    let _ = s;\n}\n',
        1,
    ),
    (
        "s0_comment_paren_cannot_truncate_call",
        'fn a(backend: DatabaseBackend) {\n    let s = Statement::from_sql_and_values(backend /* ) */, "DELETE FROM u WHERE id = ?", [id.into()]);\n    let _ = s;\n}\n',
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
        f"b214 三条嵌套块注释反例、b245 两条泛型/生命周期函数洗绿反例、"
        f"b250 两条同函数兄弟语句 ph/match 洗绿反例、b251 两条注释方言臂/右括号洗绿反例）；真实仓当前违规 {len(live)} 处"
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
