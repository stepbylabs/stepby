#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQL 方言分支审计：把"只在某一方言成立的裸 SQL 混进多方言代码路径"变成一条可重复门禁。

为什么需要它
------------
后端同一批启动兜底/仓库层 SQL 会在 SQLite、PostgreSQL、MySQL 三种后端上执行，而 sea-orm 的
`Statement::from_string/from_sql_and_values` **不会**翻译方言差异。于是这类写法必然是缺陷：

    INSERT OR IGNORE ...        —— SQLite 专属（PG 报 syntax error at or near "OR"）
    INSERT IGNORE ...           —— MySQL 专属
    ON CONFLICT DO NOTHING      —— PostgreSQL 专属
    datetime('now')             —— SQLite 专属（PG/MySQL 没有这个函数）
    $1 占位符                   —— PG 口径（SQLite/MySQL 用 ?）

批七十五在 PostgreSQL 上首次真实拉起 compose 全栈时命中一个：`ensure_archive_menus` 用了
SQLite 的 `INSERT OR IGNORE`，启动即失败、容器无限重启 —— 而**同一条种子的迁移侧早就按方言
分支过**（m20261012_000001 的注释还写着"INSERT OR IGNORE 为 SQLite 专属"），漏的是镜像的
兜底那一侧。单靠人眼"再检查一遍"防不住这种"改了迁移忘了兜底"的成对失法，所以需要扫描器。

判定口径
--------
命中一个方言专属 token 后，看它**是否落在按 backend 分支的 match 分支里**：
  - 落在 `DatabaseBackend::Sqlite => …` 分支内的 SQLite token ⇒ 合规（本来就只给 SQLite 用）；
  - 落在别的方言分支里、或根本不在任何 backend match 里 ⇒ FINDING。
测试面（`src/integration_tests/**`、`#[cfg(test)]` 模块、`tests/` 目录）只在 SQLite 内存库上跑，
按方言写成 SQLite 专属是**正确**的，归入"豁免"计数而不是静默忽略（豁免数异常增长本身就是信号）。

`--gate` 时任何 FINDING ⇒ 退出码 1。`--selftest` 用一个临时目录证明：合规的不报、该报的三种
（裸 SQLite / 裸 PG / 裸 MySQL 占位符）都报、测试面确实走豁免。
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
import tempfile
import shutil
from pathlib import Path  # noqa: E402  （b257：workspace 成员派生需要 Path）

# b221：cfg(test) 属性判定必须在"剥掉字符串/raw/字符/注释"的视图上做——raw 串里的
# 假 `#[cfg(test)]` 曾被 rfind 当成真属性，把后面整段生产 SQL 判成测试面豁免（假绿）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.rust_lex import rust_mask_noise  # noqa: E402
from prod_face import prod_spans, in_prod  # noqa: E402  （b253：测试区判定单一事实源）
# b257：采集目录从 Cargo.toml workspace 成员派生（与 pgscan 及 rust_hygiene / iflet_ok /
# placeholder_flag / metrics_doc 共用单源），不硬编码三目录——新增成员 crate 静默漏扫。
from prod_face import workspace_crate_roots  # noqa: E402


def enclosing_string_literal(code: str, pos: int) -> tuple[int, int] | None:
    """`pos` 所在字符串字面量（含引号/raw 定界符）的半开区间 `[start, end)`，否则 None。

    b245：SQL marker 的"像不像 SQL"判定原来取命中点前后固定 220 字符窗，长 SQL 的
    `$n`（如几十列的 `UPDATE … SET c0=?,… WHERE id=$1`，`$1` 离 `UPDATE … SET` 可超
    500 字符）落在窗外 ⇒ 被当成"非 SQL 文本里的 $n"放过（端到端合成复现：长 SQL
    findings=0、同形态短 SQL findings=1）。固定窗两头都不对：放大它会让隔壁字符串的
    marker 洗绿本串的 `$n`，按语句界又会串台。故改为**按结构定位到本字符串字面量**：
    marker 与 `$n` 必须在同一串里才算 SQL 上下文，跨串一律不算。这样长 SQL 无论多长
    都整串纳入，短日志文案仍由 LOG_MACRO + "本串无 marker"两道挡住。

    与 `strip_comments`（本文件）及 `lib.rust_lex` 的 raw string 边界口径一致：
    `r"…"` / `r#"…"#` / `br"…"` 整体识别，普通串内 `\\` 转义跳过下一个字符。
    """
    i, n = 0, len(code)
    while i < n:
        j = i
        if code[i] in "rb" and i + 1 < n and code[i + 1] in 'r"':
            j = i + 1
        if code[j] == "r":
            k = j + 1
            hashes = 0
            while k < n and code[k] == "#":
                hashes += 1
                k += 1
            if k < n and code[k] == '"':
                start = i
                m = k + 1
                while m < n:
                    if code[m] == '"':
                        tail = m + 1
                        if all(t < n and code[t] == "#" for t in range(tail, tail + hashes)):
                            end = tail + hashes
                            if start <= pos < end:
                                return (start, end)
                            i = end
                            break
                    m += 1
                else:
                    i = k + 1
                    continue
                continue
        if code[i] == '"':
            start = i
            m = i + 1
            while m < n:
                if code[m] == "\\":
                    m += 2
                    continue
                if code[m] == '"':
                    end = m + 1
                    if start <= pos < end:
                        return (start, end)
                    i = end
                    break
                m += 1
            else:
                i = start + 1
                continue
            continue
        i += 1
    return None


# ---------- 方言专属 token ----------
# 每个 token 配"允许出现在哪些方言分支里"，而不是绑死单一方言 —— 否则会把合法写法判成违规：
#   ON CONFLICT / RETURNING 是 PostgreSQL **和** SQLite 都有（MySQL 8 没有），
#   写在 `DatabaseBackend::Sqlite =>` 分支里完全正确（sys_user_pref.rs 的 upsert 就是这样）。
DIALECT_TOKENS = {
    "Sqlite": [
        (r"INSERT\s+OR\s+IGNORE", "SQLite 专属 INSERT OR IGNORE", {"Sqlite"}),
        (r"INSERT\s+OR\s+REPLACE", "SQLite 专属 INSERT OR REPLACE", {"Sqlite"}),
        (r"datetime\(\s*'now'", "SQLite 专属 datetime('now')", {"Sqlite"}),
        (r"AUTOINCREMENT", "SQLite 专属 AUTOINCREMENT", {"Sqlite"}),
        (r"\bPRAGMA\b", "SQLite 专属 PRAGMA", {"Sqlite"}),
        (r"\bstrftime\(", "SQLite 专属 strftime()", {"Sqlite"}),
    ],
    "MySql": [
        (r"INSERT\s+IGNORE", "MySQL 专属 INSERT IGNORE", {"MySql"}),
        (r"ON\s+DUPLICATE\s+KEY\s+UPDATE", "MySQL 专属 ON DUPLICATE KEY UPDATE", {"MySql"}),
        (r"\bSTRAIGHT_JOIN\b", "MySQL 专属 STRAIGHT_JOIN", {"MySql"}),
        (r"ENGINE\s*=\s*InnoDB", "MySQL 专属 ENGINE=InnoDB 表选项", {"MySql"}),
        (r"\bSQL_CALC_FOUND_ROWS\b", "MySQL 专属 SQL_CALC_FOUND_ROWS（8.0 已废弃）", {"MySql"}),
        (r"\bGROUP_CONCAT\(", "MySQL 专属 GROUP_CONCAT（PG 用 string_agg）", {"MySql"}),
        (r"\bIFNULL\(", "MySQL 专属 IFNULL（PG 用 COALESCE）", {"MySql"}),
    ],
    "Postgres": [
        (r"ON\s+CONFLICT\b", "PostgreSQL/SQLite 才有 ON CONFLICT（MySQL 8 无）", {"Postgres", "Sqlite"}),
        (r"\bILIKE\b", "PostgreSQL 专属 ILIKE", {"Postgres"}),
        (r"::(jsonb|text|int|bigint|uuid)\b", "PostgreSQL 专属 :: 类型转换", {"Postgres"}),
        (r"\bRETURNING\b", "PostgreSQL/SQLite 才有 RETURNING（MySQL 8 无）", {"Postgres", "Sqlite"}),
        (r"\bSERIAL\b", "PostgreSQL 专属 SERIAL", {"Postgres"}),
        (r"\bDISTINCT\s+ON\b", "PostgreSQL 专属 DISTINCT ON", {"Postgres"}),
        # sea-orm 的 SQLite 驱动也接受 $n 形态，所以 SQLite 一并算允许（否则 m2026… 那批
        # `_ => "… $1 …"` 的兜底分支会被误判）。
        (r"\$\d", "PostgreSQL 占位符 $n（MySQL 用 ?）", {"Postgres", "Sqlite"}),
    ],
}

# 只有当字符串里同时出现这些词之一，才认为"这是一段裸 SQL"（避免把普通提示语当 SQL）。
# 幂等 INSERT 的两个方言写法都要求**后面带 INTO**：这样 `tracing::info!("…INSERT OR IGNORE
# 幂等…")` 这类只提语法名的文案不会自己满足 marker；而真正的 `INSERT OR IGNORE INTO t …`
# 一条都不会漏（marker 收紧到不要认裸 "INSERT OR" 时，selftest 的测试面样本直接变成"既不报也
# 不计豁免"的**漏报**——少报比误报危险得多，所以这里以 INTO 为锚而不是砍掉整个形态）。
SQL_MARKERS = re.compile(
    r"\b(INSERT\s+INTO|INSERT\s+OR\s+(?:IGNORE|REPLACE)\s+INTO|INSERT\s+IGNORE\s+INTO|"
    r"UPDATE\s+\w+\s+SET|DELETE\s+FROM|SELECT\s+.+FROM|CREATE\s+(TABLE|INDEX)|ALTER\s+TABLE)\b",
    re.IGNORECASE,
)

# 日志宏里的字符串不是 SQL，永远不判
LOG_MACRO = re.compile(r"\b(?:tracing::)?(?:info|warn|debug|error|trace|println|print|panic|assert)\s*!\s*\(")

# Rust 字符字面量：'x' / '\n' / '\''（生命周期不匹配这个形状）
RE_CHAR_LIT = re.compile(r"'(?:\\.|[^'\\])'")

# 测试面：这些路径下的 SQL 只在 SQLite 内存库上执行，方言写死是设计而非缺陷
TEST_PATH_RE = re.compile(r"(^|/)integration_tests(/|$)|(^|/)tests(/|$)")


def strip_comments(text: str) -> str:
    """把注释替换成等长空格（保住行号），只留代码。

    为什么要单独处理：文档注释里大量出现"INSERT OR IGNORE 为 SQLite 专属"这类**说明性**文字，
    不剥掉就是满屏假阳性。
    """
    out = []
    i = 0
    n = len(text)
    in_str = False
    str_ch = ""
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == str_ch:
                in_str = False
            i += 1
            continue
        # b220：raw string `r"…"` / `r#"…"#` / `r##"…"##` / `br"…"` 必须整体原样保留。
        # 此前不认 raw：raw 里 JSON 的裸 `"` 被当普通字符串起点，随后的 URL `//` 被判行注释，
        # 把同一行后面的真 SQL（`INSERT OR IGNORE INTO …`）一并剥掉 ⇒ 假绿（victim 0 finding，
        # control 把 // 改 XX 就报）。raw 串内注释符不是注释，整体跳过即修复；保留内容以维持
        # 本函数"字符串内容可读（SQL 可检）"的语义——与 lib.rust_lex 的 raw 边界口径一致。
        raw_start = -1
        j = i
        if ch in "rb" and i + 1 < n and text[i + 1] in 'r"#':
            j = i + 2 if text[i + 1] == "r" else i + 1
        elif ch == "r":
            j = i + 1
        if j > i or ch == "r":
            hashes = 0
            while j < n and text[j] == "#":
                hashes += 1
                j += 1
            if j < n and text[j] == '"':
                raw_start = i
        if raw_start >= 0:
            # 找闭合 '"' + 等量 '#'
            k = j + 1
            close = -1
            while k < n:
                if text[k] == '"':
                    tail = k + 1
                    if all(t < n and text[t] == "#" for t in range(tail, tail + hashes)):
                        close = tail + hashes
                        break
                k += 1
            end = close if close >= 0 else n
            out.append(text[i:end])  # 原样保留（含换行，保住行号）
            i = end
            continue
        if ch == "'":
            # Rust 里 `'` 有两种身份：**字符字面量** `'"'` / `'\n'` 与 **生命周期** `'static。
            # 把生命周期当字符串起点会让扫描器从此瞎掉（selftest 抓到过：`-> &'static str`
            # 之后的注释全部没被剥掉 ⇒ 纯注释里的 "INSERT OR IGNORE" 被当成违规）。
            m_lit = RE_CHAR_LIT.match(text, i)
            if m_lit:
                out.append(" " * (m_lit.end() - i))
                i = m_lit.end()
                continue
            out.append(ch)
            i += 1
            continue
        if ch == '"':
            in_str = True
            str_ch = '"'
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            if j == -1:
                out.append(" " * (n - i))
                break
            out.append(" " * (j - i))
            i = j
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            # b214：Rust 块注释可嵌套（/* /* */ */）。此前 find("*/") 遇首个闭合即停，
            # 嵌套内层闭合后的注释文本（含 SQL 关键字）残留到代码面 ⇒ 假红。
            depth, j = 1, i + 2
            while j < n and depth:
                if text[j : j + 2] == "/*":
                    depth += 1
                    j += 2
                elif text[j : j + 2] == "*/":
                    depth -= 1
                    j += 2
                else:
                    j += 1
            out.append("".join(c if c == "\n" else " " for c in text[i:j]))
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def backend_match_ranges(code: str) -> list[tuple[int, int, str]]:
    """找"按方言分支"的代码区间：match 分支 + 兜底 `_ =>` 臂 + 谓词/比较式分支。

    四形态都要认，漏一个就是成片的假阳性（都是实测到的）：
      1) `match backend { DatabaseBackend::Sqlite => …, … }` 的具名臂；
      2) 同一个 match 里的 **`_ =>` 兜底臂**：它覆盖"其余没被点名"的方言（迁移里大量
         `DatabaseBackend::MySql => …, _ => "INSERT IGNORE …"` 之外的兜底写法，以及
         `MySql => 用 ?，_ => 用 $1` 的 sys_dept_service）；
      3) `if backend == DatabaseBackend::X { … }` / `matches!(backend, DatabaseBackend::X)`；
      4) 迁移里的谓词 `if is_sqlite(manager) { … } else if is_postgres(manager) { … }`。
    """
    ranges: list[tuple[int, int, str]] = []
    all_d = ("Sqlite", "MySql", "Postgres")
    # governance crate 用的是自己的 `Dialect` 枚举（Sqlite/Postgres/MySql），语义与 sea-orm 的
    # DatabaseBackend 一一对应，所以两种都当分支 token。
    # `DbBackend` 是 `sea_orm::DatabaseBackend` 的常用别名（`use sea_orm::DatabaseBackend as
    # DbBackend` / 直接 `DbBackend::Postgres`）——不认这个拼写时，分支**内部**的方言 token 会被
    # 报成"不在任何分支里"（b98 在 ai/service.rs 的 $1 上实测）。
    ARM_TOKEN = re.compile(r"(?:DatabaseBackend|DbBackend|Dialect)::(Sqlite|MySql|Postgres)")
    for m in re.finditer(r"\bmatch\s+[^\{]{0,200}?\{", code, re.S):
        body_open = m.end() - 1
        close = _match_brace(code, body_open)
        if close is None:
            continue
        inner_lo, inner_hi = body_open + 1, close
        # 不再要求 match 的头"看起来像 backend"：真实代码里 governance 是 `match self`，
        # 主 crate 有 `match db.get_database_backend()` 换行写法。改为**看臂**：体内没有
        # 任何方言臂就跳过，这样既不漏也不把无关 match 拖进来。
        marks: list[tuple[int, str | None]] = []
        for a in ARM_TOKEN.finditer(code, inner_lo, inner_hi):
            marks.append((a.start(), a.group(1)))
        if not marks:
            continue
        for wm in re.finditer(r"(?<![\w])_\s*=>", code[inner_lo:inner_hi]):
            marks.append((inner_lo + wm.start(), None))
        marks = sorted((p, d) for p, d in marks)
        named = {d for _, d in marks if d}
        for idx, (arm_tok, dialect) in enumerate(marks):
            nxt = marks[idx + 1][0] if idx + 1 < len(marks) else inner_hi
            for cand in _arm_bodies(code, arm_tok, nxt):
                end = _arm_end(code, cand, nxt)
                if dialect is not None:
                    ranges.append((cand, end, dialect))
                else:
                    # `_ =>` 兜底臂：覆盖本 match 未点名的方言（可能多个，逐个登记区间）
                    for d in all_d:
                        if d not in named:
                            ranges.append((cand, end, d))
    # `== / != / matches!(x, …)` 与谓词 is_sqlite(…) 之后的那块
    # b254：`!= X` 的历史 bug——它把 `if backend != Postgres { … }` 整块登记成
    # Postgres 区间，于是"非 PG 分支里的 $n"（本应报错，PG 占位符只能出现在 PG 分支）
    # 拿到了 Postgres 背书被洗绿（假绿）。修法：`==`/`matches!` 仍登记为该方言；
    # `!= X` 登记为**除 X 外所有方言**（与 `_ =>` 兜底臂同语义）——这样 $n 在
    # `!= Postgres` 块里拿不到 Postgres 背书⇒报出；? 仍能拿到 Sqlite/MySql 背书。
    pat = re.compile(r"(==|!=|matches!\([^,]+,\s*)\s*(?:DatabaseBackend|DbBackend|Dialect)::(\w+)|\bis_(sqlite|postgres|mysql)\s*\(")
    for m in pat.finditer(code):
        if m.group(2):
            dialect = {"Sqlite": "Sqlite", "MySql": "MySql", "Postgres": "Postgres"}.get(m.group(2))
            operator = m.group(1)
        else:
            dialect = {"sqlite": "Sqlite", "postgres": "Postgres", "mysql": "MySql"}[m.group(3)]
            operator = "=="
        if dialect is None:
            continue
        brace = code.find("{", m.end())
        if brace == -1:
            continue
        close = _match_brace(code, brace)
        if close is None:
            continue
        if operator == "!=":
            for d in all_d:
                if d != dialect:
                    ranges.append((brace, close + 1, d))
        else:
            ranges.append((brace, close + 1, dialect))
    ranges.extend(_chain_ranges(code))
    return ranges


def _arm_bodies(code: str, start: int, limit: int) -> list[int]:
    """一个 arm 里可能有多个 pattern（`A | B => …`）；只取 `=>` 之后的体起点。"""
    seg = code[start:limit]
    arrow = seg.find("=>")
    if arrow == -1:
        return []
    return [start + arrow + 2]


def _arm_end(code: str, body_start: int, limit: int) -> int:
    """arm 体的终点：若是块 `{ … }` 就配平，否则到 limit。"""
    i = body_start
    while i < limit and code[i] in " \n\r\t":
        i += 1
    if i < limit and code[i] == "{":
        close = _match_brace(code, i)
        if close is not None:
            return close + 1
    return limit


def _match_brace(code: str, open_idx: int) -> int | None:
    depth = 0
    in_str = False
    i = open_idx
    n = len(code)
    while i < n:
        c = code[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def enclosing_call(code: str, idx: int) -> str | None:
    """idx 处所处**最内层函数调用**的被调名（往前扫括号，深度归零后取标识符）。

    为什么不用"往前的 160 字符里有没有 adapt_placeholders("：那是按字符距离判结构，
    实测两头都错 —— 上一条语句的 `));` 会落进窗口（把合法写法判成违规），而下一条语句
    离得够近时又会串台（把没适配的判成已适配）。这里按括号深度找真正的调用栈。
    """
    depth = 0
    i = idx - 1
    while i >= 0:
        c = code[i]
        if c == ')':
            depth += 1
        elif c == '(':
            if depth == 0:
                j = i - 1
                while j >= 0 and (code[j].isalnum() or code[j] in "_:"):
                    j -= 1
                name = code[j + 1:i]
                return name or None
            depth -= 1
        i -= 1
    return None


def function_scope_start(code: str, at_pos: int, fallback_chars: int) -> int:
    """`at_pos` 所在函数的 `fn ` 关键字起点（掩码视图），找不到才退回固定窗。

    b250：`let sql = format!("…长 SQL… $1 … $2");` 的 `let` 到尾部 `$2` 的距离可远超
    旧的 300 字符固定向前窗，按 `pos - 300` 取窗会找不到本函数的 let ⇒ 整条被适配的
    SQL 尾部 `$n` 假红（端到端复现 findings=1）。与 `function_scope_end` 同一口径：
    在 `rust_mask_noise` 等长视图上 `rfind("fn ")` 定位函数起点，让窗覆盖整个函数前缀；
    找不到（宏体/自由语句）才退回固定窗，保持覆盖面。函数起点而非固定窗同时保证
    不会把上一个函数的同名 let 拉进来（b242 同类约束）。
    """
    view = rust_mask_noise(code)
    at = view.rfind("fn ", 0, at_pos)
    return at if at != -1 else max(0, at_pos - fallback_chars)


def function_scope_end(code: str, at_pos: int, fallback_chars: int) -> int:
    """`at_pos` 所在函数体的结束下标（含右花括号），供 `adapt_placeholders` 豁免窗使用。

    b242：`let sql = format!("…$n…")` 的适配口 `adapt_placeholders(backend, &sql)` 只可能在
    **同一个函数**里合法出现。旧判据取 `stripped[pos:pos+1500]` 固定向后窗，跨函数的同名
    变量（`fn a` 里未适配的 `$1` + `fn b` 里的 `&sql`）会落进窗内 ⇒ 洗绿（端到端合成复现：
    近邻 adapt findings=0、拉远/删除 findings=1）。这里改为在 `rust_mask_noise` 等长视图上
    定位函数体边界：从 `at_pos` 往前找最近的 `fn ` 定义，取其后第一个 `{`，`_match_brace`
    配平得函数体结束；找不到（宏体/自由语句等无明确函数边界）才退回固定窗，保持覆盖面。

    用掩码视图而非原文定位，避免字符串/注释里的 `fn ` / `{` 假边界（与 in_cfg_test 同源）。
    """
    view = rust_mask_noise(code)
    head = view[:at_pos]
    fn_at = head.rfind("fn ")
    if fn_at == -1:
        return min(len(code), at_pos + fallback_chars)
    brace = view.find("{", fn_at)
    if brace == -1 or brace > at_pos:
        # 找到 fn 关键字但函数体左花括号在 at_pos 之后（异常形态），退回固定窗
        return min(len(code), at_pos + fallback_chars)
    close = _match_brace(view, brace)
    if close is None or close <= at_pos:
        return min(len(code), at_pos + fallback_chars)
    return close + 1


def format_fed_to_adapt(code: str, quote: int) -> bool:
    """字面量起点 `quote` 是否处在一个被 `adapt_placeholders` 消费的 `format!` 里。

    b245：SQL marker 判定从固定 220 窗改为"本字符串字面量"后，真树
    `m20260801_000002` 的 `adapt_placeholders(backend, format!("…$1…", now).as_str())`
    浮出水面——`$1` 是格式串里的占位符、结果整体喂给适配器，是合法写法，但旧的
    `enclosing_call` 只看最内层调用（`format!`）认不出它（旧窗因 marker 不在窗内
    直接跳过了该 token，属"错有错着"的假绿）。这里补上这一形态的结构化识别：
    在字面量所在**语句**内，`adapt_placeholders(` 出现在本串最近的 `format!(` 之前、
    且两者之间只有 backend 实参，即判为已适配。语句边界 + 实参数集两道约束使
    "别的语句的 adapt" 与 "中间的额外表达式"都不能洗绿。

    仅作 `$1` 的补充豁免路径；直接实参形态仍走 `enclosing_call == adapt_placeholders`。
    """
    stmt_start = code.rfind(";", 0, quote) + 1
    seg = code[stmt_start:quote]
    fmt = seg.rfind("format!(")
    if fmt == -1:
        return False
    before = seg[:fmt]
    ap = before.rfind("adapt_placeholders(")
    if ap == -1:
        return False
    between = before[ap + len("adapt_placeholders("):]
    # adapt 与 format 之间只能是 backend 实参（标识符/逗号/空白/换行）
    return all(ch.isalnum() or ch in "_:, \n\t\r" for ch in between)


def in_cfg_test(code: str, pos: int) -> bool:
    """当前位置是否在 `#[cfg(test)]` 模块里（从 pos 往前找最近的模块属性，配平判断）。

    b221：判据必须在**剥掉字符串/raw/字符字面量/注释**的等长视图上做。调用方传入的
    `code` 已是 `strip_comments`（保留 raw 供 SQL 检出）的结果——raw 里若出现
    `r#"#[cfg(test)]..."#` 这类假属性，旧实现 `head.rfind` 会把它当真属性，随后
    `head.find("{")` 找到 raw 闭合之后**生产函数**的花括号，配平后判定生产 SQL
    "在测试模块内" ⇒ 假绿（victim 0 finding）。`rust_mask_noise` 与 lib.rust_lex
    的其它判据同一单一事实源，抹掉 raw/字符串内容但保持长度与真代码花括号结构，
    真 `#[cfg(test)] mod tests { … }` 判定不变（selftest 双向夹具锁死）。
    """
    # b253 F-A：改消费 prod_face.prod_spans 单一事实源。旧实现 `head.rfind("#[cfg(test)]")`
    # 取**最后一个**属性，遇到 item-level `#[cfg(test)] fn helper()` 会把它后面的真生产模块
    # 误判"在测试内" ⇒ 整段方言 SQL 假绿（真树 common/breaker.rs:292 等命中）。
    # prod_spans 能分辨 block/decl、只剔确定为测试专用的区间，按行判即可。
    # 调用方 code = strip_comments(原文)，已验证与原文等长保行 ⇒ 行号可直接对 pos。
    line = code.count("\n", 0, pos)
    return not in_prod(prod_spans(code), line)


def _cond_dialect(code: str, pos: int) -> tuple[int, str] | None:
    """pos 处是否为"方言条件"（`is_sqlite(` / `== DatabaseBackend::X`），返回 (条件终点, 方言)。

    只认 `if` / `else if` 起头的条件：其它位置的 `is_sqlite(` 不是分支控制流，认了会把无关代码
    划成"已分支"，那是漏报的入口。
    """
    pre = code[:pos].rstrip()
    if not (pre.endswith("if") or pre.endswith("else if")):
        return None
    m = re.match(r"is_(sqlite|postgres|mysql)\s*\(", code[pos:])
    if m:
        d = {"sqlite": "Sqlite", "postgres": "Postgres", "mysql": "MySql"}[m.group(1)]
        return pos + m.end(), d
    # b254：`!= DatabaseBackend::X` 不是"单一方言条件"——它的块覆盖除 X 外所有方言，
    # 塞进单方言的 if/else-if 链模型会把 `!= Postgres` 误认成 Postgres 臂并给块内 $n
    # 错误背书（假绿，与主 pat 的同类 bug 同源）。主 pat 已按"除 X 外所有方言"登记，
    # 这里返回 None 让链逻辑跳过，两者不再冲突（少背书只可能假红，真树 != 计数为 0）。
    if re.match(r"[^\{\n]{0,80}?!=", code[pos:]):
        return None
    m = re.match(r"[^\{\n]{0,80}?DatabaseBackend::(Sqlite|MySql|Postgres)", code[pos:])
    if m:
        return pos + m.end(), m.group(1)
    return None


def _chain_ranges(code: str) -> list[tuple[int, int, str]]:
    """`if 方言A { } else if 方言B { } else { }` 链里，最后的 **else 块覆盖链上没点名的方言**。

    为什么必须有这条：迁移里成片的 `if is_sqlite(…) { INSERT OR IGNORE } else if is_postgres(…)
    { … } else { INSERT IGNORE }` —— 兜底 else 就是 MySQL 分支。不认它，谓词写法的每个迁移都会
    报一条假阳性。selftest 的 predicate_arm 样本就是钉这一点的。
    """
    ranges: list[tuple[int, int, str]] = []
    all_d = ("Sqlite", "MySql", "Postgres")
    for m in re.finditer(r"\bif\s+", code):
        cond_start = m.end()
        cur = _cond_dialect(code, cond_start)
        if cur is None:
            continue
        named: set[str] = set()
        close = None
        while cur is not None:
            cond_end, d = cur
            brace = code.find("{", cond_end)
            close = _match_brace(code, brace) if brace != -1 else None
            if close is None:
                break
            ranges.append((brace, close + 1, d))
            named.add(d)
            m2 = re.match(r"\s*else\s+if\s+", code[close + 1:close + 90])
            if not m2:
                break
            cur = _cond_dialect(code, close + 1 + m2.end())
        if not named or close is None:
            continue
        m3 = re.match(r"\s*else\s+(?!if\b)", code[close + 1:close + 90])
        if not m3:
            continue
        brace2 = code.find("{", close + 1 + m3.end())
        close2 = _match_brace(code, brace2) if brace2 != -1 else None
        if close2 is None:
            continue
        for d in all_d:
            if d not in named:
                ranges.append((brace2, close2 + 1, d))
    return ranges


def audit_file(path: str, rel: str, code: str) -> tuple[list[str], int, int]:
    """返回 (findings, 合规数, 豁免数)。

    同一条线上的同类 token 合并成一条 finding（`$1…$5` 是 5 次命中、1 个问题）：
    否则一条语句会把报告刷成 5 行，看的人分不清是一个还是五个缺陷。
    """
    stripped = strip_comments(code)
    # b256：方言臂区间必须在**掩码视图**上定位，而不是 `strip_comments` 的"剥注释但保留
    # 字符串内容"视图。后者会把字符串字面量里的文本当代码：`let s = "if backend ==
    # DatabaseBackend::Postgres { SELECT … $1 }"` 中的伪臂被 backend_match_ranges 当成真
    # Postgres 臂，区间盖住串内裸 `$1` ⇒ 假绿（合成夹具实测 findings=0，应 1）。
    # 同源函数 pg_placeholder_scan.py:197 早在 b251 就改用 mask_code_noise 视图，本脚本自身
    # 的调用点漏改（"共享工具全部调用方"铁律）；rust_mask_noise 与 mask_code_noise 同为
    # lib.rust_lex 单源的等长视图，ranges 下标可直接用于 stripped 上的 token 位置。
    # token 检出仍用 stripped（SQL 在字符串里，掩码后不可见），只把"臂结构"判定换视图。
    ranges = backend_match_ranges(rust_mask_noise(code))
    exempt = 0
    ok = 0
    hits: dict[tuple[int, str], int] = {}
    hit_pos: dict[tuple[int, str], tuple[int, str]] = {}
    is_test_file = bool(TEST_PATH_RE.search(rel))
    for dialect_tokens in DIALECT_TOKENS.values():
        for rx, why, allowed in dialect_tokens:
            for m in re.finditer(rx, stripped):
                pos = m.start()
                line = stripped.count("\n", 0, pos) + 1
                # 日志宏的字符串不是 SQL：`tracing::info!("…INSERT OR IGNORE 幂等…")`
                # 这种提到语法名的日志文案必须放过（同租户治理路径实测踩过）。
                line_start = stripped.rfind("\n", 0, pos) + 1
                if LOG_MACRO.search(stripped[line_start:pos]):
                    continue
                # 只看像 SQL 的上下文：b245 起按**本字符串字面量**判定，不再用固定 220 窗。
                # 长 SQL 里 `$n` 离 `UPDATE … SET` 可超 500 字符，固定窗会把它洗绿（合成复现
                # 坐实）；marker 与 `$n` 同串才算 SQL，跨串的 marker 不得替本串背书。
                # 落不到任何字面量里的 token（形态异常）退回旧窗，保持覆盖面不缩。
                lit = enclosing_string_literal(stripped, pos)
                if lit is not None:
                    ctx = stripped[lit[0]:lit[1]]
                else:
                    ctx = stripped[max(0, pos - 220):pos + 220]
                if not SQL_MARKERS.search(ctx):
                    continue
                # migration::lib.rs 的 adapt_placeholders(backend, "…$1…") 是**官方适配口**：
                # 它把 $n 改写成 ? （非 PG 后端），所以写 $n 是正确用法而不是方言漏判。
                # 只豁免占位符这一类 token —— ON CONFLICT 之类语义差异它可不管。
                # 窗口取"字面量左引号之前的 160 字符"而不是 pos 之前：真实调用里
                # `adapt_placeholders(backend, "UPDATE … $1 … $2 …")` 的第二个占位符离函数名
                # 远得超过任何合理的 pos 前置窗口，按 pos 判会漏（m20260801/m20260802 实测）。
                if rx == r"\$\d":
                    q = stripped.rfind('"', 0, pos)
                    # 结构化判定：这个字面量本身是不是 adapt_placeholders(…) 的实参
                    adapted = q != -1 and (enclosing_call(stripped, q) or "") == "adapt_placeholders"
                    # b245：字面量是 format!("…$1…") 的一部份、其结果整体喂给
                    # adapt_placeholders(backend, format!(...).as_str()) 的形态。
                    if not adapted and q != -1:
                        adapted = format_fed_to_adapt(stripped, q)
                    if not adapted:
                        # 另一形态（m20260802_000004 实测）：`let sql = format!("… $1 …", now);`
                        # 之后 `adapt_placeholders(backend, &sql)`。要求**同一个变量名**被喂给适配器
                        # 才豁免 —— 只看"附近有没有 adapt_placeholders"会把同函数里另一条没适配的
                        # 语句一起放过，那是漏报。
                        # b242：豁免窗从固定 1500 字符改为**止于 let 所在函数体结束**——
                        # 跨函数的同名 &sql 适配口不得洗绿本函数未适配的 $1。
                        # b250：向前窗从固定 300 字符改为**本函数起点**（function_scope_start），
                        # 长 format! 里距 let 超过 300 字符的 $n 仍能找到本函数的 let，
                        # 消除"整条被适配的 SQL 尾部假红"；函数起点同时排除上一个函数的同名 let。
                        let_from = function_scope_start(stripped, pos, 300)
                        # 取离 pos 最近（窗口内最后一个）的 `let … = format!`：跨函数时
                        # 窗口里可能有上一个函数的同名 let，取第一个会把本函数的 $n
                        # 关联到错误函数体（b242 实测假红）。
                        let_matches = list(re.finditer(
                            r"let\s+(?:mut\s+)?(\w+)\s*=\s*format!\(", stripped[let_from:pos]))
                        mv = let_matches[-1] if let_matches else None
                        if mv:
                            let_abs = let_from + mv.start()
                            scope_end = function_scope_end(stripped, let_abs, 1500)
                            ahead = stripped[pos:scope_end]
                            adapted = bool(re.search(
                                r"adapt_placeholders\([^)]*&" + re.escape(mv.group(1)) + r"\b", ahead))
                    if adapted:
                        ok += 1
                        continue
                guarded = any(s <= pos < e and d in allowed for s, e, d in ranges)
                if guarded:
                    ok += 1
                    continue
                if is_test_file or in_cfg_test(stripped, pos):
                    exempt += 1
                    continue
                key = (line, why)
                hits[key] = hits.get(key, 0) + 1
                if key not in hit_pos:
                    snippet = re.sub(r"\s+", " ", stripped[max(0, pos - 40):pos + 60]).strip()
                    hit_pos[key] = (line, snippet)
    findings: list[str] = []
    for (line, why), n in sorted(hits.items()):
        _, snippet = hit_pos[(line, why)]
        times = "" if n == 1 else f"（本行 {n} 处）"
        findings.append(f"{rel}:{line}: {why}{times}（未在按 backend 分支的 match 分支内）| …{snippet[:110]}…")
    return findings, ok, exempt


def walk(root: str) -> list[str]:
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ("target", "node_modules", ".git", "frontend-dist")]
        for fn in filenames:
            if fn.endswith(".rs"):
                files.append(os.path.join(dirpath, fn))
    return files


# ---------- selftest ----------
SELFTEST_FILES = {
    # 合规：SQLite token 在 Sqlite 分支里
    "guarded.rs": '''
pub async fn ok(db: &DatabaseConnection) -> Result<(), DbErr> {
    let backend = db.get_database_backend();
    let prefix = match backend {
        DatabaseBackend::Sqlite => "INSERT OR IGNORE INTO ",
        DatabaseBackend::Postgres => "INSERT INTO ",
        DatabaseBackend::MySql => "INSERT IGNORE INTO ",
        _ => "INSERT INTO ",
    };
    let sql = format!("{}sys_menu (a) VALUES (1)", prefix);
    if backend == DatabaseBackend::Postgres {
        return db.execute_unprepared("INSERT INTO t (a) VALUES (1) ON CONFLICT DO NOTHING").await;
    }
    db.execute_unprepared(sql).await
}
''',
    # 违规 1：裸 SQLite INSERT OR IGNORE（就是批七十五在 PG 上撞到的那一类）
    "bare_sqlite.rs": '''
pub async fn bad(db: &DatabaseConnection) -> Result<(), DbErr> {
    db.execute_raw(Statement::from_string(
        db.get_database_backend(),
        "INSERT OR IGNORE INTO sys_menu (menu_id, name) VALUES (4180, 'x')".to_string(),
    ))
    .await
}
''',
    # 违规 2：裸 PG ON CONFLICT（MySQL/SQLite 都会挂）
    "bare_pg.rs": '''
pub async fn bad2(db: &DatabaseConnection) -> Result<(), DbErr> {
    db.execute_unprepared("UPDATE sys_config SET v = '1' WHERE k = 'x' RETURNING id").await
}
''',
    # 违规 3：MySQL 专属占位与函数
    "bare_mysql.rs": '''
pub async fn bad3(db: &DatabaseConnection) -> Result<(), DbErr> {
    db.execute_unprepared("SELECT GROUP_CONCAT(name) FROM sys_menu").await
}
''',
    # 豁免：测试面里写死 SQLite 是设计
    "integration_tests/in_test.rs": '''
pub async fn seed(db: &DatabaseConnection) -> Result<(), DbErr> {
    db.execute_unprepared("INSERT OR IGNORE INTO sys_tenant (tenant_id) VALUES (7)").await
}
''',
    # 噪声控制：只在注释里提到 SQLite 语法 ⇒ 不得报
    "comments_only.rs": '''
// INSERT OR IGNORE 是 SQLite 专属写法，这里只是说明
pub fn note() -> &'static str {
    // 参见迁移 m20261012_000001：INSERT OR IGNORE 为 SQLite 专属
    "文档字符串里没有 SQL"
}
''',
    # 合规：`_ =>` 兜底臂覆盖未点名的方言（迁移里大量这种 MySql 具名 + _ 兜底的写法），
    #       以及 sys_dept_service 的 `MySql => 用 ? / _ => 用 $1`
    "wildcard_arm.rs": '''
pub async fn m(db: &DatabaseConnection) -> Result<(), DbErr> {
    let backend = db.get_database_backend();
    let sql = match backend {
        DatabaseBackend::MySql => "UPDATE sys_dept SET ancestors = REPLACE(ancestors, ?, ?) WHERE x",
        _ => "UPDATE sys_dept SET ancestors = REPLACE(ancestors, $1, $2) WHERE y ILIKE $3",
    };
    db.execute_unprepared(sql).await
}
''',
    # 合规：迁移里的谓词分支 is_sqlite / is_postgres / else
    "predicate_arm.rs": '''
pub async fn p(manager: &SchemaManager) -> Result<(), DbErr> {
    let body = "sys_menu (menu_id) VALUES (1)";
    let sql = if is_sqlite(manager) {
        format!("INSERT OR IGNORE INTO {}", body)
    } else if is_postgres(manager) {
        format!("INSERT INTO {} ON CONFLICT DO NOTHING", body)
    } else {
        format!("INSERT IGNORE INTO {}", body)
    };
    manager.get_connection().execute_unprepared(&sql).await
}
''',
    # 合规：ON CONFLICT 写在 Sqlite 臂里（SQLite 3.24+ 也有 ON CONFLICT DO UPDATE）
    "sqlite_upsert.rs": '''
pub async fn u(db: &DatabaseConnection) -> Result<(), DbErr> {
    let sql = match db.get_database_backend() {
        DatabaseBackend::Sqlite => "INSERT INTO sys_user_pref (user_id) VALUES (?) ON CONFLICT(user_id) DO UPDATE SET x=excluded.x",
        DatabaseBackend::Postgres => "INSERT INTO sys_user_pref (user_id) VALUES ($1) ON CONFLICT(user_id) DO UPDATE SET x=excluded.x",
        DatabaseBackend::MySql => "INSERT INTO sys_user_pref (user_id) VALUES (?) ON DUPLICATE KEY UPDATE x=VALUES(x)",
        _ => unreachable!(),
    };
    db.execute_unprepared(sql).await
}
''',
    # 合规：日志文案里出现 SQLite 语法名，不是 SQL
    "log_text.rs": '''
pub async fn l(db: &DatabaseConnection) -> Result<(), DbErr> {
    let r = db.execute_unprepared("INSERT INTO sys_config (k) VALUES ('a')").await?;
    tracing::info!("治理参数项缺行补齐完成（扫描 {} 项，INSERT OR IGNORE 幂等）", 3);
    Ok(())
}
''',
    # 违规 4：兜底臂用错方向 —— MySQL 专属写法落在只覆盖 Sqlite/Postgres 的 `_` 臂里
    "wildcard_wrong.rs": '''
pub async fn m2(db: &DatabaseConnection) -> Result<(), DbErr> {
    let sql = match db.get_database_backend() {
        DatabaseBackend::MySql => "SELECT name FROM sys_menu",
        _ => "SELECT GROUP_CONCAT(name) FROM sys_menu",
    };
    db.execute_unprepared(sql).await
}
''',
    # 合规：governance crate 自己的 Dialect 枚举分支（与 DatabaseBackend 一一对应）
    "dialect_enum.rs": '''
pub enum Dialect { Sqlite, Postgres, MySql }
impl Dialect {
    fn upsert_tail(self) -> &'static str {
        match self {
            Dialect::Postgres | Dialect::Sqlite => " ON CONFLICT DO NOTHING",
            Dialect::MySql => " ON DUPLICATE KEY UPDATE id = id",
        }
    }
}
''',
    # 违规 5：$n 占位符**没有**经过 adapt_placeholders、也不在任何方言分支里
    #        （对照组：下面 placeholder_adapted 才是正确写法）
    "bare_placeholder.rs": '''
pub async fn bp(db: &DatabaseConnection) -> Result<(), DbErr> {
    db.execute_raw(Statement::from_string(
        DatabaseBackend::MySql,
        "UPDATE sys_menu SET i18n_key = $1 WHERE menu_id = $2".to_string(),
    ))
    .await
}
''',
    # 合规（b245）：adapt_placeholders(backend, format!("…$1…", now).as_str()) ——
    #   字面量是 format! 的一部分、结果整体喂给适配器。SQL marker 按字面量判定后该形态
    #   浮出水面，须由 format_fed_to_adapt 认出，否则整条真迁移被误报。
    "placeholder_inline_format_adapted.rs": '''
pub async fn pifa(db: &DatabaseConnection, backend: DatabaseBackend) -> Result<(), DbErr> {
    let now = "NOW()";
    conn.execute_raw(Statement::from_sql_and_values(
        backend,
        adapt_placeholders(backend, format!("INSERT INTO sys_menu (a) VALUES ($1, {})", now).as_str()),
        vec![],
    )).await
}
''',
    # 合规：官方适配口 adapt_placeholders(backend, "…$1…") 自带方言换算
    "placeholder_adapted.rs": '''
pub async fn pa(conn: &C, backend: DatabaseBackend) -> Result<(), DbErr> {
    conn.execute_raw(Statement::from_sql_and_values(
        backend,
        adapt_placeholders(backend, "UPDATE sys_menu SET i18n_key = $1 WHERE menu_id = $2"),
        ["x".into()],
    ))
    .await
}
''',
    # 合规：`let sql = format!("…$1…")` + 后面 `adapt_placeholders(backend, &sql)`
    "placeholder_via_var.rs": '''
pub async fn pv(db: &DatabaseConnection, backend: DatabaseBackend) -> Result<(), DbErr> {
    let sql = format!("INSERT INTO sys_menu (a, b) VALUES ($1, $2) AND x = {}", "NOW()");
    db.execute_raw(Statement::from_sql_and_values(backend, adapt_placeholders(backend, &sql), vec![])).await
}
''',
    # 合规（b250）：长 `format!` 里的 `$n` 距 `let` 超过旧固定 300 字符窗时，
    #   整条串仍被同一个 `adapt_placeholders(backend, &sql)` 消费，必须全豁免。
    #   旧口径 `let_from = pos - 300` 找不到本函数的 let ⇒ 尾部 `$n` 假红（端到端复现
    #   findings=1）；改按"本函数起点"取窗后整条 let 可见 ⇒ findings=0。
    "placeholder_long_via_var.rs": '''
pub async fn plv(db: &DatabaseConnection, backend: DatabaseBackend) -> Result<(), DbErr> {
    let sql = format!("UPDATE bigtable SET c0 = 0, c1 = 1, c2 = 2, c3 = 3, c4 = 4, c5 = 5, c6 = 6, c7 = 7, c8 = 8, c9 = 9, c10 = 10, c11 = 11, c12 = 12, c13 = 13, c14 = 14, c15 = 15, c16 = 16, c17 = 17, c18 = 18, c19 = 19, c20 = 20, c21 = 21, c22 = 22, c23 = 23, c24 = 24, c25 = 25, c26 = 26, c27 = 27, c28 = 28, c29 = 29, note = 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx', tail = $1 WHERE id = $2");
    db.execute_raw(Statement::from_sql_and_values(backend, adapt_placeholders(backend, &sql), vec![])).await
}
''',
    # 违规 7（b242）：跨函数的同名变量适配口不得洗绿本函数未适配的 `$1`。
    #   `insert_bad` 里的 sql 直接 execute_unprepared（未适配，必须报）；
    #   后面 `insert_ok` 里的同名 sql 虽过了 adapt_placeholders，但那属另一个函数，
    #   旧判据的固定 1500 字符向后窗会把它当成本函数的适配口 ⇒ 洗绿（假绿，findings=0）。
    "placeholder_crossfn.rs": '''
pub async fn insert_bad(db: &DatabaseConnection) -> Result<(), DbErr> {
    let sql = format!("UPDATE sys_menu SET a = $1 WHERE b = 2");
    db.execute_unprepared(&sql).await
}
pub async fn insert_ok(db: &DatabaseConnection, backend: DatabaseBackend) -> Result<(), DbErr> {
    let sql = format!("UPDATE sys_role SET a = $1 WHERE b = 2");
    db.execute_raw(Statement::from_sql_and_values(backend, adapt_placeholders(backend, &sql), vec![])).await
}
''',
    # 违规 6：同一函数里两条语句，**只有第一条**过了适配器 ⇒ 第二条必须仍然报
    #        （对照组：只按"附近有没有 adapt_placeholders"判就会把两条一起放过，那是漏报）
    "placeholder_partial.rs": '''
pub async fn pp(db: &DatabaseConnection, backend: DatabaseBackend) -> Result<(), DbErr> {
    let sql = format!("UPDATE sys_menu SET a = $1 WHERE id = $2");
    db.execute_raw(Statement::from_sql_and_values(backend, adapt_placeholders(backend, &sql), vec![])).await?;
    db.execute_raw(Statement::from_sql_and_values(
        backend,
        "UPDATE sys_role SET b = $1 WHERE id = $2".to_string(),
        vec![],
    )).await
}
''',
    # 违规 8（b245）：长 SQL 里的 `$n` 距 `UPDATE … SET` marker 超过旧固定 220 字符窗 ⇒
    #   旧判据把整条方言漏判洗绿（findings=0）；按"本字符串字面量"判定后整串纳入，
    #   `$1` 必须报。这是与 b241 pgscan 固定窗、b242 adapt 固定窗同族的第三处固定窗漏网。
    "placeholder_long_sql.rs": '''
pub async fn pls(db: &DatabaseConnection) -> Result<(), DbErr> {
    let sql = "UPDATE bigtable SET c0 = 0, c1 = 1, c2 = 2, c3 = 3, c4 = 4, c5 = 5, c6 = 6, c7 = 7, c8 = 8, c9 = 9, c10 = 10, c11 = 11, c12 = 12, c13 = 13, c14 = 14, c15 = 15, c16 = 16, c17 = 17, c18 = 18, c19 = 19, c20 = 20, c21 = 21, c22 = 22, c23 = 23, c24 = 24, c25 = 25, c26 = 26, c27 = 27, c28 = 28, c29 = 29 WHERE id = $1";
    db.execute_unprepared(sql).await
}
''',
    # 合规反证（b245）：marker 在 A 串、`$n` 在 B 串，同函数同语句相邻 ⇒ 不得互相背书。
    #   两处串均无 SQL marker 的那一半不能借隔壁的 marker 洗绿；本夹具两串合起来整体仍应
    #   各自判定——A 串无 `$n` 不计，B 串有 `$n` 但无 marker ⇒ 旧固定 220 窗会借到 A 的
    #   `SELECT … FROM` 而洗绿，新字符串界方案 B 串独立无 marker ⇒ 仍不触发 finding（因
    #   整条被跳过），故此夹具期望 0 用于钉"marker 不跨串洗绿"的结构，不作为违规计数。
    "placeholder_marker_other_literal.rs": '''
pub fn pmol() {
    let _a = "SELECT x FROM t";
    let _b = "cost is $1 each";
}
''',
    # 合规：`DbBackend` 别名下的方言分支（ai/service.rs 的真实写法）。分支识别必须认这个
    #       拼写，否则分支内的 `$n` 会被报成"不在任何分支里"。
    "dbbackend_alias.rs": '''
pub async fn ba(db: &DatabaseConnection) -> Result<(), DbErr> {
    let backend = db.get_database_backend();
    let stmt = match backend {
        DbBackend::Postgres => Statement::from_sql_and_values(
            backend,
            "SELECT column_name FROM information_schema.columns WHERE table_name = $1",
            ["t".into()],
        ),
        DbBackend::Sqlite => Statement::from_string(backend, format!("PRAGMA table_info(t)")),
        DbBackend::MySql => Statement::from_sql_and_values(
            backend,
            "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
            ["t".into()],
        ),
        _ => unreachable!(),
    };
    db.query_all_raw(stmt).await
}
''',
    # 违规 7：同样的 `$n`，不在任何分支里 ⇒ 必须照常报
    #        （别名支持不得退化成"看见 DbBackend 就放行"）
    "dbbackend_bare.rs": '''
pub async fn bb(db: &DatabaseConnection) -> Result<(), DbErr> {
    db.execute_raw(Statement::from_string(
        DbBackend::MySql,
        "UPDATE sys_menu SET i18n_key = $1 WHERE menu_id = $2".to_string(),
    ))
    .await
}
''',
    # b220：raw string 里的 JSON 含 URL（http://）时，// 不得被当行注释把后面的裸 SQL 洗掉。
    # 这是"假绿"——旧 strip_comments 不认 raw，victim 报 0、control（// 改 XX）才报。
    "raw_json_url.rs": '''
pub fn raw_doc() -> &'static str {
    r#"{"url": "http://example.com/doc", "q": "INSERT OR IGNORE INTO t VALUES (1)"}"#
}
''',
    # b221：raw 串里的假 `#[cfg(test)]` 不得把后续生产 SQL 判成测试面豁免（假绿）。
    # 旧 in_cfg_test 在 strip_comments（保留 raw）视图上 rfind 到假属性，再找到生产函数的
    # 花括号配平 ⇒ victim 报 0；修后在 rust_mask_noise 视图上判，假属性被抹 ⇒ 正确报 1。
    "raw_fake_cfg_test.rs": '''
pub fn doc() -> &'static str {
    r#"#[cfg(test)]
fn fake()"#
}
pub fn prod() {
    let sql = "INSERT OR IGNORE INTO t VALUES (1)";
    let _ = sql;
}
''',
    # 对照组：真 `#[cfg(test)] mod tests { … }` 块内的裸 SQL 仍须豁免（防止修法把豁免通道洗掉）。
    "real_cfg_test_still_exempt.rs": '''
pub fn prod() {
    let sql = "INSERT OR IGNORE INTO t VALUES (2)";
    let _ = sql;
}
#[cfg(test)]
mod tests {
    fn t() { let s = "INSERT OR IGNORE INTO t VALUES (3)"; let _ = s; }
}
''',
    # b254：`!= X` 不得把整块登记为 X 方言。非 PG 分支里用 PG 专属 `::jsonb`（allowed
    # 仅 Postgres）本应报出；旧 bug 把整块当 Postgres 区间 ⇒ 洗绿（假绿）。
    "ne_postgres_uses_pg_only.rs": '''
pub fn q(backend: DatabaseBackend) {
    if backend != DatabaseBackend::Postgres {
        let sql = "SELECT data::jsonb FROM t";
        let _ = sql;
    }
}
''',
    # 对照组：`!= Postgres` 块里用 `$1` 是合规的（SQLite 驱动也接受 $n，allowed 含 Sqlite），
    # 修法把块登记为 Sqlite/MySql 后仍须放行，不得因修 `!=` 制造假红。
    "ne_postgres_uses_dollar.rs": '''
pub fn q(backend: DatabaseBackend) {
    if backend != DatabaseBackend::Postgres {
        let sql = "UPDATE t SET a = $1";
        let _ = sql;
    }
}
''',
    # b256 回归（假绿）：字符串字面量里的 `if backend == DatabaseBackend::Postgres { … }`
    # 是**文本内容**不是真代码分支。旧口径在 strip_comments（保留字符串）视图上定位臂，
    # 把串内这段伪臂当成真 Postgres 区间，盖住串内裸 `$1` ⇒ findings=0（应 1）。
    # 修后在 rust_mask_noise 视图定位臂、串内伪臂被抹 ⇒ 报出。
    "string_fake_arm.rs": '''
pub fn q() {
    let sql = "if backend == DatabaseBackend::Postgres { SELECT a FROM t WHERE id = $1 }";
    let _ = sql;
}
''',
}

EXPECT = {
    "bare_sqlite.rs": 1,
    "bare_pg.rs": 1,
    "bare_mysql.rs": 1,
    "guarded.rs": 0,
    "comments_only.rs": 0,
    "integration_tests/in_test.rs": 0,
    "wildcard_arm.rs": 0,
    "predicate_arm.rs": 0,
    "sqlite_upsert.rs": 0,
    "log_text.rs": 0,
    "wildcard_wrong.rs": 1,
    "dialect_enum.rs": 0,
    "bare_placeholder.rs": 1,
    "placeholder_inline_format_adapted.rs": 0,
    "placeholder_adapted.rs": 0,
    "placeholder_via_var.rs": 0,
    "placeholder_long_via_var.rs": 0,
    "placeholder_crossfn.rs": 1,
    "placeholder_partial.rs": 1,
    "placeholder_long_sql.rs": 1,
    "placeholder_marker_other_literal.rs": 0,
    "dbbackend_alias.rs": 0,
    "dbbackend_bare.rs": 1,
    "raw_json_url.rs": 1,
    "raw_fake_cfg_test.rs": 1,
    "real_cfg_test_still_exempt.rs": 1,
    "ne_postgres_uses_pg_only.rs": 1,
    "ne_postgres_uses_dollar.rs": 0,
    "string_fake_arm.rs": 1,
}


def selftest() -> int:
    tmp = tempfile.mkdtemp(prefix="dialect_selftest_")
    try:
        for rel, text in SELFTEST_FILES.items():
            p = os.path.join(tmp, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            io.open(p, "w", encoding="utf-8").write(text)
        total_bad = 0
        for rel in sorted(SELFTEST_FILES):
            code = io.open(os.path.join(tmp, rel), encoding="utf-8").read()
            findings, ok, exempt = audit_file(os.path.join(tmp, rel), rel, code)
            exp = EXPECT[rel]
            got = len(findings)
            tag = "OK " if got == exp else "BAD"
            if got != exp:
                total_bad += 1
            print(f"  [{tag}] {rel}: findings={got} 期望={exp} 合规分支={ok} 豁免={exempt}")
            for f in findings:
                print(f"        → {f}")
        # 豁免通道必须真的在起作用（否则"测试面写死方言"会被误报）
        code = io.open(os.path.join(tmp, "integration_tests/in_test.rs"), encoding="utf-8").read()
        _, _, ex = audit_file(os.path.join(tmp, "integration_tests/in_test.rs"), "integration_tests/in_test.rs", code)
        if ex == 0:
            print("  [BAD] 测试面豁免计数为 0 ⇒ 豁免通道没生效")
            total_bad += 1
        else:
            print(f"  [OK ] 测试面豁免通道生效：豁免 {ex} 条")
        if total_bad:
            print(f"DIALECT_AUDIT SELFTEST FAIL：{total_bad} 项不符")
            return 1
        print(f"DIALECT_AUDIT SELFTEST OK：{len(SELFTEST_FILES)} 类样本 + 豁免通道全部符合预期")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        # b337：stderr 同口径（只切 stdout 会让 FATAL 以 GBK 出去，父进程按 UTF-8 捕获即崩）
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="SQL 方言分支审计")
    ap.add_argument("--root", default=None, help="扫描根（默认脚本所在仓库根）")
    ap.add_argument("--gate", action="store_true", help="有 FINDING 时退出码 1")
    ap.add_argument("--selftest", action="store_true", help="跑内置样本回归")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    here = os.path.dirname(os.path.abspath(__file__))
    root = args.root or os.path.dirname(here)
    targets = []
    # b257：workspace 成员从 Cargo.toml 派生（根目录不存在时 workspace_crate_roots 自行
    # fail-closed）。派生的 src 目录当前恰为原硬编码三目录，逐字符兼容；新增成员自动进面。
    axum_dir = os.path.join(root, "stepby-axum")
    for crate_root in workspace_crate_roots(Path(axum_dir)):
        d = os.path.join(str(crate_root), "src")
        if os.path.isdir(d):
            targets.extend(walk(d))

    # b187 fail-closed（采集面下限）：三目录全不在（--root 指错/被改名）时 targets=[]，
    # 报告照打"所有方言 SQL 都在按 backend 分支的位置"并 EXIT=0——"没扫到"被读成"没有缺陷"。
    # 全树实测 650+ 个 .rs，下限取 200（正常增删不会误触发，塌成 0/个位数必拦）。
    if len(targets) < 200:
        print(
            f"[FATAL] SQL 方言采集面只有 {len(targets)} 个 .rs 文件（下限 200）——三个源目录"
            " 不在或未扫到，本轮判据没跑（EXIT=2），不是『全部合规』",
            file=sys.stderr,
        )
        return 2

    findings: list[str] = []
    tot_ok = tot_exempt = 0
    for path in sorted(targets):
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            code = io.open(path, encoding="utf-8").read()
        except Exception as e:  # 读不到就是问题，不能静默跳过（少报比误报更危险）
            findings.append(f"{rel}:0: 无法读取（{e}）")
            continue
        f, ok, ex = audit_file(path, rel, code)
        findings.extend(f)
        tot_ok += ok
        tot_exempt += ex

    print("=" * 78)
    print(f"SQL 方言分支审计：{len(targets)} 个 .rs 文件")
    print(f"  按方言分支的合规 token：{tot_ok} 条   测试面豁免：{tot_exempt} 条")
    if findings:
        print(f"  FINDING {len(findings)} 条：")
        for x in findings:
            print("   ✗ " + x)
    else:
        print("  无 FINDING —— 所有方言专属 SQL 都在按 backend 分支的位置")
    if args.gate and findings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
