#!/usr/bin/env python3
"""视图可达性扫描（b73 常驻工具）：找出「前端里存在但没有任何路由能到达的页面」，
以及反向缺陷「菜单种子指向的 component 在前端不存在（点菜单 = 404 兜底）」。

为什么需要它（问题来源）：
  本项目路由 = 静态路由（router/index.ts）+ 后端 sys_menu.component 动态注册
  （store/modules/permission.ts 的 loadView 用 `import.meta.glob('./../../views/**/*.vue')`
  按目录串匹配）。**glob 会把 views 下每个 .vue 都编成独立 chunk**，所以：
    - 一个没人引用的 .vue 不会报错，只会安静地躺在构建产物里腐烂；
      实证：views/system/dict/detail.vue 无菜单、无静态路由、无 import，
      而 deep-e2e 的 M21/M70 长期"访问 /system/dict/detail/1"并在 else 分支记 PASS，
      等于用一个假路径测试一个假页面，双向失真。
    - 反过来，菜单 component 写错（重构后忘了同步种子）会让 loadView 落到 404 兜底
      （permission.ts 里只有一句 DEV console.warn），线上表现为"菜单能点、页面是 404"。
  两类都属于"跑着跑着就烂、但没有任何门禁会红"的债，只能机械对账。

用法：
  python scripts/view_reachability_scan.py [--db stepby-axum/data/stepby.db]
  python scripts/view_reachability_scan.py --json      # 机器可读输出
  python scripts/view_reachability_scan.py --strict    # 有孤儿/断链即退出码 1

判据说明（宁可多报，不可漏报）：
  - 可达 = 静态路由 import('@/views/X.vue') ∪ DB 菜单 component=X ∪ 从这些入口出发的
    **传递 import 闭包**（子组件/抽屉/对话框都算被引用）。
  - `views/**/index.vue` 之类若只被 glob 匹配、不被任何引用触及，才是孤儿。
  - 布局/错误页/登录页等由 router 静态登记，天然可达。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
VUE_SRC = os.path.join(ROOT, "stepby-vue", "src")
VIEWS = os.path.join(VUE_SRC, "views")
DEFAULT_DB = os.path.join(ROOT, "stepby-axum", "data", "stepby.db")

#: b196：视图采集面的 fail-closed 下限。本体真树 147 个 .vue/.ts/.js（2026-11-18 实测），
#: 取 100 留足正常增删余量，但任何"目录消失 / os.walk 采集腐化 / 过滤器误伤整棵子树"
#: 让面掉到 100 以下时立即 FATAL——否则 `views=[]` ⇒ orphans=[] ⇒ 门禁假绿。
#: 注意：菜单 component 的"断链"判据能兜住**整棵 views 消失**（那时所有 component 都断链），
#: 但兜不住"采集器悄悄漏掉一个子目录"——那批视图里的孤儿从此无人看见。下限补的正是这一刀。
MIN_VIEWS = 100

# import 语句抽取：静态 from、副作用 import、动态 import()、export ... from
IMPORT_RE = re.compile(r"""(?:import\s+(?:[\w*\s{},$'"]+?\s+from\s+)?|export\s+(?:\*|\{[^}]*\}\s*)?\s+from\s+)["']([^"']+)["']""")
DYNAMIC_RE = re.compile(r"""import\s*\(\s*["']([^"']+)["']\s*\)""")
GLOB_RE = re.compile(r"""import\.meta\.glob\s*\(\s*["']([^"']+)["']""")

# 非源码依赖（node_modules / element-plus / vue / dayjs 等）一律跳过
BARE_SKIP_RE = re.compile(r"^(?:@?[\w.-]+)(?:/|$)")
SCOPE_OR_NAME = {"vue", "vue-router", "pinia", "axios", "element-plus", "@element-plus", "@vue",
                 "@i18n", "dayjs", "echarts", "vitest", "playwright", "qs", "nprogress", "fuse.js",
                 "vue-i18n", "@tanstack", "crypto-js", "dropzone", "@esbuild", "@babel", "stream", "node:"}


def rel(path: str) -> str:
    try:
        return os.path.relpath(path, ROOT).replace(os.sep, "/")
    except ValueError:
        # --db 指到仓库外（如 /tmp 的副本）时 relpath 在 Windows 上会跨盘符报错
        return path.replace(os.sep, "/")


def view_key(abs_path: str) -> str:
    """views/system/dict/index.vue -> 'system/dict/index'（loadView 的匹配串口径）"""
    k = os.path.relpath(abs_path, VIEWS).replace(os.sep, "/")
    return k[: -len(".vue")] if k.endswith(".vue") else k


def resolve(spec: str, from_file: str) -> str | None:
    """把模块说明符解析成 src 下的绝对文件路径；解析不到（裸包/别名外部）返回 None。"""
    if spec.startswith("."):
        base = os.path.normpath(os.path.join(os.path.dirname(from_file), spec))
    elif spec.startswith("@/"):
        base = os.path.normpath(os.path.join(VUE_SRC, spec[2:]))
    else:
        head = spec.split("/")[0]
        if head.startswith("@") and len(spec.split("/")) > 1:
            head = "/".join(spec.split("/")[:2])
        if head in SCOPE_OR_NAME or not BARE_SKIP_RE.match(spec):
            return None
        return None
    for cand in (
        base if re.search(r"\.(?:ts|tsx|js|vue)$", base) else None,
        base + ".ts", base + ".vue", base + ".tsx", base + ".js",
        os.path.join(base, "index.ts"), os.path.join(base, "index.vue"),
    ):
        if cand and os.path.isfile(cand):
            return cand
    return None


def iter_source_files(root: str):
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            if f.endswith((".vue", ".ts", ".js", ".tsx")) and not f.endswith(
                (".test.ts", ".test.js", ".spec.ts", ".d.ts")
            ):
                yield os.path.join(dirpath, f)


def extract_specs(path: str) -> list[str]:
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        # b197：旧实现读不出来就返回 []（静默丢掉该文件的所有 import）⇒ 它引用的视图
        # 在图里少一条入边，可能被误报成"孤儿"，让人去查一个根本不存在的死页面。
        # 与 view_reachability 的 MIN_VIEWS 下限、prod_face 的缺根 FATAL 同口径：
        # 判据输入读不出来 = 本轮不作数（EXIT=2），不是"读出来是空的"。
        return [f"__UNREADABLE__:{e}"]
    specs = IMPORT_RE.findall(text) + DYNAMIC_RE.findall(text)
    # glob('./../../views/**/*.vue') 不是引用某一条，而是引用全部——单独返回给调用方标记
    globs = GLOB_RE.findall(text)
    if globs:
        specs.append("__GLOB_VIEWS__" if any("views" in g for g in globs) else "__GLOB__")
    return specs


def menu_components(db_path: str) -> tuple[set[str], list[str]]:
    """读 sys_menu 里实际下发的 component 串（C 类菜单，含平台/租户两套种子合并后的真值）。

    **分母必须等于"系统真会下发的菜单"**：`getRouters` 在建路由树时跳过 `del_flag='2'` 的行
    （`src/service/sys_menu_service.rs:324` 与父节点同判的 `:349`），所以软删菜单不构成入口面。
    把它算进"断链"判据的分母，等于拿一条**已经不存在的面**判红——而且这条红会自己消失：
    `residue-cleanup.mjs` 把 e2e 夹具软删的行物理清掉之后复跑就全绿，
    于是"该不该立案"取决于跑批顺序，属 AGENTS《测试门禁全景》里"判据随相位漂移"那一类。
    """
    uri = "file:" + os.path.abspath(db_path).replace("\\", "/") + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        # b279：分母口径与 getRouters 的 retain 严格同源——除 del_flag='0' 外，还须排除
        # F 类按钮（menu_type='F'）、隐藏（visible<>'0'）、停用（status<>'0'）三类永不下发的
        # 菜单。旧 SQL 只过滤 del_flag，把三类"系统根本不注册路由"的 component 算进断链
        # 分母与视图入口集：隐藏/停用/按钮指针向不存在文件 → 假红，指向存在文件 → 让传递
        # 引用的孤儿视图逃过判定 → 假绿。`= '0'` 同时排除 NULL，与 Rust 侧 `as_deref()
        # == Some("0")` 口径一致（sys_menu_service.rs:743-748）。
        rows = con.execute(
            "select component from sys_menu "
            "where component is not null and component <> '' and del_flag = '0' "
            "and menu_type <> 'F' and visible = '0' and status = '0'"
        ).fetchall()
    except sqlite3.Error as e:
        raise SystemExit(f"读取 sys_menu 失败（{db_path}）：{e}")
    finally:
        con.close()
    return {r[0].strip() for r in rows if r[0] and r[0].strip()}, [r[0] for r in rows]


# sys_menu.component 的两个**哨兵值**不是视图路径：permission.ts 在装配路由时对
# 'Layout' / 'ParentView' 做特判换成组件（store/modules/permission.ts 的 filterAsyncRouter），
# 其余值才走 loadView 按 `views/<component>.vue` 匹配。
MENU_COMPONENT_SENTINELS = {"Layout", "ParentView"}


def sentinel_still_handled() -> set[str]:
    """哨兵必须仍然是前端特判出来的——若哪天改成通用解析而没同步本扫描，这里就会红。"""
    try:
        text = open(os.path.join(VUE_SRC, "store", "modules", "permission.ts"), encoding="utf-8").read()
    except OSError:
        return set()
    return {s for s in MENU_COMPONENT_SENTINELS if f"route.component === '{s}'" in text or f"=== '{s}'" in text}


def build_graph() -> tuple[dict[str, set[str]], set[str], list[tuple[str, str]]]:
    """src 内的 import 图（有向：文件 -> 被引文件），"引用了 views glob"的文件集合，
    以及读不出来的源文件 `[(路径, 原因)]`（b197：fail-closed，不得静默丢边）。"""
    graph: dict[str, set[str]] = {}
    glob_users: set[str] = set()
    unreadable: list[tuple[str, str]] = []
    for f in iter_source_files(VUE_SRC):
        deps: set[str] = set()
        for spec in extract_specs(f):
            if spec.startswith("__UNREADABLE__:"):
                unreadable.append((f, spec[len("__UNREADABLE__:") :]))
                continue
            if spec == "__GLOB_VIEWS__":
                glob_users.add(f)
                continue
            r = resolve(spec, f)
            if r:
                deps.add(r)
        graph[f] = deps
    return graph, glob_users, unreadable


def main() -> int:
    global VIEWS, VUE_SRC
    ap = argparse.ArgumentParser(description="前端视图可达性扫描")
    ap.add_argument("--db", default=DEFAULT_DB, help="sys_menu 所在 SQLite 库（默认 stepby-axum/data/stepby.db）")
    ap.add_argument("--views-root", default=None, help="覆盖视图采集根（自检用；生产不得传）")
    ap.add_argument("--src-root", default=None, help="覆盖源码采集根（自检注入不可读文件用；生产不得传）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--strict", action="store_true", help="存在孤儿视图或断链菜单 component 时退出码 1")
    args = ap.parse_args()

    # Windows 控制台默认 GBK，中文报告会糊成一团——统一按 UTF-8 输出（与 CI 日志口径一致）
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        # b337：FATAL 走 stderr，原先只切了 stdout ⇒ 自检按 UTF-8 捕获 stderr 时
        # UnicodeDecodeError，两个变异夹具的输出变成空串、自检误报"未 FATAL"。
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except Exception:
        pass

    if args.views_root:
        VIEWS = os.path.abspath(args.views_root)
    if args.src_root:
        # 自检专用：源码根被覆盖时，views 也跟着落到其下（哨兵常量与 resolve 都以 VUE_SRC 为基准）
        VUE_SRC = os.path.abspath(args.src_root)
        if not args.views_root:
            VIEWS = os.path.join(VUE_SRC, "views")

    if not os.path.isfile(args.db):
        print(f"缺少 SQLite 库：{args.db}\n（本扫描需要已初始化的后端库来做「菜单 component ↔ 视图文件」对账；"
              f"起一次嵌入式栈或用 --db 指定路径）", file=sys.stderr)
        return 2

    graph, glob_users, unreadable = build_graph()
    if unreadable:
        # b197 fail-closed：有源文件读不出来 ⇒ 它的 import 边缺失，孤儿/断链结论不成立。
        # 报 UNRUN(2) 让人修采集输入，绝不能拿不完整的图输出"无孤儿"或误报某个视图。
        detail = "; ".join(f"{p}（{reason}）" for p, reason in unreadable[:5])
        print(
            f"[FATAL] {len(unreadable)} 个源文件读取失败，可达性判据不完整（本轮不作数）：\n"
            f"        {detail}\n"
            "        读不出来的文件其 import 边缺失，可能让被引用的视图被误报成孤儿——"
            "先修文件可读性/编码，再重跑本门禁。",
            file=sys.stderr,
        )
        return 2
    comps, _all = menu_components(args.db)

    # 入口：静态 import('@/views/X.vue') + DB 菜单 component
    entries: set[str] = set()
    for f in list(graph):
        for d in graph[f]:
            if d.startswith(VIEWS + os.sep):
                entries.add(d)
    for c in comps:
        k = os.path.join(VIEWS, *c.split("/")) + ".vue"
        if os.path.isfile(k):
            entries.add(os.path.normpath(k))

    # 传递闭包（从所有入口出发，把子组件/抽屉/对话框也算"被引用"）
    reachable: set[str] = set()
    q = deque(entries)
    while q:
        cur = q.popleft()
        if cur in reachable:
            continue
        reachable.add(cur)
        for nxt in graph.get(cur, ()):
            if nxt not in reachable:
                q.append(nxt)

    views = sorted(f for f in iter_source_files(VIEWS))
    # b196 fail-closed：采集面体量下限。面掉到 MIN_VIEWS 以下说明采集通道坏了
    # （目录消失 / os.walk 腐化 / 过滤器误伤整棵子树），此时 orphans=[] 是假绿，
    # 不得当作"没有孤儿"输出——取不到/取得少必须响亮失败（与 prod_face.require_volume 同口径）。
    if len(views) < MIN_VIEWS:
        print(
            f"[FATAL] 视图采集面只有 {len(views)} 个文件（下限 {MIN_VIEWS}）：{VIEWS}\n"
            f"        views 目录消失 / 采集器腐化 / 过滤器误伤整棵子树时 orphans 恒为空，"
            f"        不得把'面空'读成'没有孤儿'——本轮不作数（判据没有跑，不是通过）。",
            file=sys.stderr,
        )
        return 2
    # glob 本身不算引用者：permission.ts 的 import.meta.glob 只是构建期收集器
    orphans = [v for v in views if v not in reachable]

    # 反向：菜单 component 指到不存在的前端文件
    broken = sorted({c for c in comps if c not in MENU_COMPONENT_SENTINELS
                     and not os.path.isfile(os.path.join(VIEWS, *c.split("/")) + ".vue")})
    # 哨兵失去特判（例如有人重构了 filterAsyncRouter）⇒ 菜单会 loadView 找不到组件而落 404
    lost_sentinels = sorted(MENU_COMPONENT_SENTINELS - sentinel_still_handled())

    report = {
        "views_total": len(views),
        "reachable": len(views) - len(orphans),
        "orphans": [{"file": rel(o), "key": view_key(o)} for o in orphans],
        "broken_menu_components": broken,
        "unhandled_sentinels": lost_sentinels,
        "glob_users": [rel(g) for g in sorted(glob_users)],
        "db": rel(args.db),
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=" * 78)
        print("视图可达性扫描（孤儿视图 / 断链菜单 component）")
        print("=" * 78)
        print(f"views 总数={report['views_total']}  可达={report['reachable']}  "
              f"孤儿={len(orphans)}  断链 component={len(broken)}  哨兵失配={len(lost_sentinels)}"
              f"   （库：{report['db']}）")
        for o in report["orphans"]:
            print(f"  [孤儿] {o['file']}   （loadView 键：{o['key']}）")
        for b in report["broken_menu_components"]:
            print(f"  [断链] sys_menu.component='{b}' → src/views/{b}.vue 不存在（点菜单只会落到 404 兜底）")
        for ls in report["unhandled_sentinels"]:
            print(f"  [哨兵] component='{ls}' 已不再被 permission.ts 特判（会走 loadView 找不到组件）")
        if not orphans and not broken and not lost_sentinels:
            print("  ✅ 无孤儿视图、无断链 component、哨兵特判仍在")

    return 1 if (args.strict and (orphans or broken or lost_sentinels)) else 0


if __name__ == "__main__":
    sys.exit(main())
