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
import re
import sys
from pathlib import Path

# 仓库根 = 本脚本位置反推（不得写死任何副本树）
ROOT = Path(__file__).resolve().parents[1]
AXUM = ROOT / "stepby-axum"
# 采集根：后端生产码。相对 `AXUM`，这样合成夹具能复用同一个 scan()。
ROOTS = ["src", "migration/src"]
# 判据自己的家必然含被禁形态的示例串（同 prod_scan 的 SCANNER_SELF 纪律）
SELF_EXEMPT = {"src/common/sql_dialect.rs"}
CALL_RE = re.compile(r"from_sql_and_values\s*\(")
DIALECT_BRANCH = re.compile(r"DatabaseBackend::Postgres|DbBackend::Postgres")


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
    head = text[max(0, m.start() - 400) : m.start()]
    wide = text[max(0, m.start() - 1500) : close + 1]
    if "sql_dialect::stmt" in head or "sql_dialect::stmt" in call_text:
        return "S1-共享事实源"
    if "ph(" in call_text or "ph(" in wide[-700:]:
        return "S2-本地方言助手"
    if DIALECT_BRANCH.search(wide):
        return "S3-方言分支"
    return None


def prod_view(text: str) -> str:
    """生产视图：在**代码行**上的 `#[cfg(test)]` 处截断（注释里的字面量不得当刀）。"""
    start = 0
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith(("//", "/*", "*")):
            start += len(line)
            continue
        if "#[cfg(test)]" in stripped:
            return text[: start + line.find("#[cfg(test)]")]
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
        f"cfg(test) 截断与注释字面量两条刀口控制组）；真实仓当前违规 {len(live)} 处"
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
