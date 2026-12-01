#!/usr/bin/env python
"""前端权限键 × 后端权限键 存在性对账（b426）。

问题形态
========

前端 `v-hasPermi="['a:b:c']"` / `checkPermi(['a:b:c'])` 引用的是**字符串**，编译期
不校验。一旦该键在 `sys_menu.perms` 种子与 `PERM_ROUTE_TABLE` 里都不存在，判据恒为
false（超管 `*:*:*` 除外）⇒ **按钮/页签永久不可见**，用户看到的是"功能没做"。

b426 实证：`/monitor/online` 与 `/monitor/logininfor` 的「我的会话 / 我的登录」页签
引用了 `monitor:session:list` / `monitor:mylogin:list`，而这两个键随
`m20260802_000003_merge_session_login_menus` 把 menu 126/123 合并进管理员菜单
**一起被删除了**。两页的后端自助端点（`/monitor/my-session/list`、
`/monitor/my-login/list`）只要求登录 ⇒ **能力存在、入口永久隐藏**，且没人会发现
（超管有 `*:*:*`，测试常用超管）。

判据
====

前端每个权限键必须能在**后端生产源**里找到，源面三类：
1. `sys_menu` 种子（迁移 SQL 与 `src/initialize/` 的 INSERT 语句块）
2. `PERM_ROUTE_TABLE`（`middleware/permission.rs` 的三元组第三列）
3. 专项常量（`pub const X: &str = "a:b"`，如 `op_recording::RECORD_PERM`）

两侧都必须**先抹注释**：文档示例里写着 `v-hasPermi="['system:user:add']"`（本仓
`directive/permission/hasPermi.ts` 的 JSDoc 就有），注释里的键既不该算前端引用，
也不该算后端存在——否则一条注释就能让判据恒绿。

`--selftest` 用合成文本双向验证（合规绿 / 前端幽灵键红 / 注释假阳不算 / 迁移单引号算）。
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.rust_lex import rust_code_lines  # noqa: E402
from lib.stdio_utf8 import setup_stdio  # noqa: E402

setup_stdio()

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VUE = os.path.join(REPO, "stepby-vue", "src")
AXUM = os.path.join(REPO, "stepby-axum")

# 合法权限键字符集（与 `stepby-axum/src/common/perm_format.rs::is_well_formed_perm` 同源）
PERM_RE = re.compile(r"[a-z][A-Za-z0-9_-]*(?::[A-Za-z0-9_*.-]+)+")


# ----------------------------------------------------------------------------
# 前端：抹注释后取键
# ----------------------------------------------------------------------------
def strip_vue_comments(text: str) -> str:
    """抹 `//`、`/* */`、`<!-- -->` 注释（保留字符串与模板表达式），等长保行。"""
    out = []
    i, n = 0, len(text)
    q = None
    while i < n:
        c = text[i]
        if q:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == q:
                q = None
            i += 1
            continue
        if c in "'\"`":
            q = c
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            out.append(" ")
            out.append(" ")
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                out.append("\n" if text[i] == "\n" else " ")
                i += 1
            if i + 1 < n:
                out.append(" ")
                out.append(" ")
                i += 2
            continue
        if text.startswith("<!--", i):
            end = text.find("-->", i)
            end = n if end < 0 else end + 3
            for k in range(i, end):
                out.append("\n" if text[k] == "\n" else " ")
            i = end
            continue
        out.append(c)
        i += 1
    return "".join(out)


def single_quote_flags(text: str) -> bytearray:
    """标记处于 `'…'` / `` `…` `` 内部的偏移（双引号除外）。

    为什么要区分引号种类：`.vue` 模板里的 `v-hasPermi="['a:b']"` 用的是**双引号**属性，
    而 JS 字符串常用单引号/反引号。只标记后者，就能让模板声明照常进面、同时排掉
    `console.warn('… v-hasPermi="[…]" …')` 这类**提示文案**（b426 实测：
    `directive/permission/hasPermi.ts` 的告警文案会被当成真实声明，报出一个幽灵键）。
    """
    flags = bytearray(len(text))
    i, n = 0, len(text)
    while i < n:
        if text[i] in "'`":
            q = text[i]
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == q:
                    break
                j += 1
            for k in range(i, min(j + 1, n)):
                flags[k] = 1
            i = j + 1
            continue
        i += 1
    return flags


def collect_frontend_keys(files: list[tuple[str, str]]) -> dict[str, list[str]]:
    keys: dict[str, list[str]] = {}
    for rel, raw in files:
        if rel.endswith(".test.ts") or rel.endswith(".spec.ts"):
            continue
        code = strip_vue_comments(raw)
        flags = single_quote_flags(code)
        offset = 0
        for lineno, line in enumerate(code.splitlines(), 1):
            line_start = offset
            offset += len(line) + 1
            for m in re.finditer(r"v-hasPermi=\"\[([^\]]*)\]\"", line):
                if flags[line_start + m.start()]:
                    continue  # 字符串里的提示文案，不是声明
                for k in re.findall(r"'([^']+)'", m.group(1)):
                    keys.setdefault(k, []).append(f"{rel}:{lineno}")
            for m in re.finditer(r"\b(?:checkPermi|hasPermi)\s*\(\s*\[([^\]]*)\]", line):
                if flags[line_start + m.start()]:
                    continue
                for k in re.findall(r"'([^']+)'", m.group(1)):
                    keys.setdefault(k, []).append(f"{rel}:{lineno}")
    return keys


# ----------------------------------------------------------------------------
# 后端：抹注释后取键
# ----------------------------------------------------------------------------
SQL_PERM_RE = re.compile(r"'([a-z][A-Za-z0-9_-]*(?::[A-Za-z0-9_*.-]+)+)'")
RUST_STR_PERM_RE = re.compile(r'"([a-z][A-Za-z0-9_-]*(?::[A-Za-z0-9_*.-]+)+)"')


def collect_backend_keys(files: list[tuple[str, str]]) -> dict[str, str]:
    """`{key: 首个出现位置}`。源面 = 全仓 Rust 生产码（含 migration），注释已抹。"""
    keys: dict[str, str] = {}
    for rel, raw in files:
        code = "\n".join(rust_code_lines(raw))
        for rex in (SQL_PERM_RE, RUST_STR_PERM_RE):
            for m in rex.finditer(code):
                k = m.group(1)
                if not PERM_RE.fullmatch(k):
                    continue
                keys.setdefault(k, rel)
    return keys


# ----------------------------------------------------------------------------
# 已知撤销的权限键（人工登记 + 活性校验）
# ----------------------------------------------------------------------------
#
# 只做"键是否在某处出现过"是不够的：本仓有**合并/下线菜单**的迁移，它们
# `DELETE FROM sys_menu WHERE menu_id IN (...)`，而被删菜单的 perms 字符串仍留在更早
# 那份 INSERT 里 ⇒ 静态"出现过"为真、运行时 `sys_menu.perms` 里却没有。
#
# b426 实证：`monitor:session:list`（menu 126）与 `monitor:mylogin:list`（menu 123）
# 随 `m20260802_000003_merge_session_login_menus` 把两个菜单合并进管理员菜单而删除，
# 前端仍用它们做页签判据 ⇒ 除超管外恒 false ⇒ 自助端点永久不可见。
#
# 为什么不用"静态重放迁移生命周期"自动推导：实测误报一片（菜单 id 复用、
# 同 perms 换 id 重建、INSERT OR IGNORE 的结局依赖运行时），判据会退化成噪声。
# 采用**人工登记 + 活性校验**：清单只登记确认已撤销的键；每条必须仍能在后端源码里
# 找到（说明它确实是"历史残留"），否则提示可从清单移除（防止清单腐化成永久豁免）。
REVOKED_PERM_KEYS: dict[str, str] = {
    "monitor:session:list": "menu 126 随 m20260802_000003 合并进「在线会话」菜单（自助面改走 /monitor/my-session/list，仅登录）",
    "monitor:mylogin:list": "menu 123 随 m20260802_000003 合并进「登录日志」菜单（自助面改走 /monitor/my-login/list，仅登录）",
}


def rust_files(root: str) -> list[tuple[str, str]]:
    out = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ("target", "node_modules", ".git", "dist")]
        for n in names:
            if not n.endswith(".rs"):
                continue
            p = os.path.join(base, n)
            rel = os.path.relpath(p, REPO).replace("\\", "/")
            with io.open(p, encoding="utf-8", errors="ignore") as fh:
                out.append((rel, fh.read()))
    return out


def vue_files(root: str) -> list[tuple[str, str]]:
    out = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "dist")]
        for n in names:
            if not (n.endswith(".vue") or n.endswith(".ts")):
                continue
            p = os.path.join(base, n)
            rel = os.path.relpath(p, REPO).replace("\\", "/")
            with io.open(p, encoding="utf-8", errors="ignore") as fh:
                out.append((rel, fh.read()))
    return out


def audit(fe_files: list[tuple[str, str]], be_files: list[tuple[str, str]], min_fe: int = 100) -> dict:
    fe = collect_frontend_keys(fe_files)
    be = collect_backend_keys(be_files)
    missing = {k: v for k, v in fe.items() if k not in be}
    # 清单里登记"已撤销"，前端引用同样算缺陷；未登记但存在于源码的不受影响。
    dead = {k: v for k, v in fe.items() if k in REVOKED_PERM_KEYS}
    # 清单活性：登记的键必须仍能在后端源码里找到（否则它已彻底消失，该从清单移除）
    stale_registry = sorted(k for k in REVOKED_PERM_KEYS if k not in be)
    return {
        "fe_total": len(fe),
        "fe_refs": sum(len(v) for v in fe.values()),
        "be_total": len(be),
        "missing": missing,
        "dead": dead,
        "stale_registry": stale_registry,
        "revoked_total": len(REVOKED_PERM_KEYS),
        "min_fe": min_fe,
    }


def run_gate() -> int:
    fe = vue_files(VUE)
    be = rust_files(AXUM)
    res = audit(fe, be)
    print("=" * 74)
    print("前端权限键 × 后端权限键 存在性对账（b426）")
    print("=" * 74)
    print(
        f"前端键 {res['fe_total']} 个（引用点 {res['fe_refs']}）/ 后端键 {res['be_total']} 个"
        f" / 已撤销菜单键 {res['revoked_total']} 个"
    )
    if res["fe_total"] < res["min_fe"]:
        print(
            f"\n[FATAL] 前端只采到 {res['fe_total']} 个权限键（下限 {res['min_fe']}）——"
            "采集面走偏（v-hasPermi/checkPermi 写法改名？），本轮不作数"
        )
        return 2
    if res["missing"]:
        print(f"\n✗ {len(res['missing'])} 个前端权限键在后端不存在（按钮/页签将永久不可见）：")
        for k in sorted(res["missing"]):
            print(f"  {k}")
            for loc in res["missing"][k][:3]:
                print(f"       {loc}")
    if res["dead"]:
        print(
            f"\n✗ {len(res['dead'])} 个前端权限键所属菜单已被后续迁移删除"
            "（键字面量还在早期迁移里，运行时 sys_menu.perms 已无此项）："
        )
        for k in sorted(res["dead"]):
            print(f"  {k}  ← {res['dead'][k][0]}")
            for loc in res["missing"].get(k, [])[:2]:
                print(f"       {loc}")
    if res["missing"] or res["dead"]:
        print(
            "\n处置：要么在后端种子/路由表里发放该键，要么把前端判据改成与后端同源的依据"
            "（如后端为「仅登录」就不该再加 RBAC 门）。"
        )
        return 1
    print("\n✅ 前端引用的权限键全部能在后端找到**当前有效**的发放点")
    return 0


# ----------------------------------------------------------------------------
# 自检
# ----------------------------------------------------------------------------
def _selftest() -> int:
    fails = []

    be = [
        (
            "stepby-axum/migration/src/migrations/m_x.rs",
            "'INSERT INTO sys_menu (menu_id, perms) VALUES (1, 'system:user:list')'\n",
        ),
        (
            "stepby-axum/src/middleware/permission.rs",
            '("GET", "/x", "monitor:online:list"),\n'
            "// 注释里提到的已删除键 monitor:session:list 不得算后端存在\n",
        ),
        (
            "stepby-axum/src/middleware/op_recording.rs",
            'pub const RECORD_PERM: &str = "tool:recording:record";\n',
        ),
    ]
    fe_ok = [
        (
            "stepby-vue/src/views/a.vue",
            '<el-button v-hasPermi="[\'system:user:list\']" />\n'
            "const p = computed(() => checkPermi(['monitor:online:list']))\n",
        ),
    ]
    res_ok = audit(fe_ok, be, min_fe=1)
    if res_ok["missing"]:
        fails.append(f"合规样例误红：{res_ok['missing']}")

    # 前端幽灵键 ⇒ 必须红
    fe_bad = fe_ok + [
        ("stepby-vue/src/views/b.vue", "<el-tab-pane v-if=\"checkPermi(['no:such:key'])\" />\n"),
    ]
    res_bad = audit(fe_bad, be, min_fe=1)
    if "no:such:key" not in res_bad["missing"]:
        fails.append(f"前端幽灵键未被报出：{res_bad['missing']}")

    # 只在后端**注释**里出现 ⇒ 仍算不存在（注释不得洗绿）
    fe_cmt = [
        ("stepby-vue/src/views/c.vue", "<el-tab-pane v-if=\"checkPermi(['monitor:session:list'])\" />\n"),
    ]
    res_cmt = audit(fe_cmt, be, min_fe=1)
    if "monitor:session:list" not in res_cmt["missing"]:
        fails.append("后端注释里的键被算成存在（注释洗绿）")

    # 已撤销清单命中 ⇒ 必须红（b426 的真实缺陷形态：键字面量在早期迁移里，菜单已删）
    fe_revoked = [
        ("stepby-vue/src/views/monitor/online/index.vue", "checkPermi(['monitor:session:list'])\n"),
    ]
    res_rev = audit(fe_revoked, be, min_fe=0)
    if "monitor:session:list" not in res_rev["dead"]:
        fails.append(f"已撤销清单里的键被引用时未报出：{res_rev['dead']}")

    # 清单活性：登记的键若在后端源码里彻底消失，必须提示从清单移除（防清单腐化）
    res_stale = audit([], [("stepby-axum/src/x.rs", "fn f() {}\n")], min_fe=0)
    if not res_stale["stale_registry"]:
        fails.append("撤销清单腐化未被发现（键已不存在于源码时应当提示移除）")

    # 前端**注释**里的键不算引用（否则文档示例会制造幽灵红）
    fe_doc = [
        (
            "stepby-vue/src/directive/permission/hasPermi.ts",
            "/**\n * 示例：v-hasPermi=\"['system:user:add']\"\n */\nexport const x = 1\n",
        ),
    ]
    res_doc = audit(fe_doc, be, min_fe=0)
    if res_doc["missing"]:
        fails.append(f"前端注释里的键被当成引用：{res_doc['missing']}")

    # 迁移里的**单引号** SQL 键必须算后端存在
    fe_sql = [("stepby-vue/src/views/d.vue", "checkPermi(['system:user:list'])\n")]
    if audit(fe_sql, be, min_fe=1)["missing"]:
        fails.append("迁移 SQL 单引号键未被采到")

    # 专项常量（pub const）必须算后端存在
    fe_const = [("stepby-vue/src/views/e.vue", "checkPermi(['tool:recording:record'])\n")]
    if audit(fe_const, be, min_fe=1)["missing"]:
        fails.append("pub const 常量键未被采到")

    if fails:
        print("SELFTEST FAILED")
        for f in fails:
            print("  ✗", f)
        return 1
    print(
        "SELFTEST OK（8 组：合规绿 / 幽灵键红 / 注释不洗绿 / 已撤销清单命中 / 清单活性 / "
        "前端注释不算引用 / SQL 单引号 / 常量）"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    return run_gate()


if __name__ == "__main__":
    raise SystemExit(main())
