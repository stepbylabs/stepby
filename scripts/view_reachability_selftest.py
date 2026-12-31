#!/usr/bin/env python3
"""view_reachability_scan.py 的自证脚本（b73 常驻）：证明两条判据**真的会红**，而不是空转。

回归锁最怕"虚锁"——扫描器写错（正则没匹配、路径没解析）时最常见的情形是
"永远输出 0 处问题"，看起来全绿其实什么都没查。本脚本用两个变异样本各打一条判据：
  ① 往 views/ 丢一个无人引用的 .vue → 必须报孤儿；
  ② 往 sys_menu 副本插一条指向不存在文件的 component → 必须报断链；
最后再跑一次干净仓库，要求全绿（防止扫描器把正常仓库也判红）。

b694（根仓 GitHub Actions fresh clone 真实首跑暴露）：CI 的 doc-gates job 没有本地运行库
`stepby-axum/data/stepby.db`（被 gitignore，按设计不入库），旧版一进来就 EXIT=2 把整个 job
拦死。修法是提交一份**fresh 初始化后的活跃菜单 component 快照**
`view_reachability_menu_fixture.json`（64 条 = 本机运行库 63 条含 ParentView 哨兵 + 迁移
m20261230_000002_mq_menu 播种的 monitor/mq/index），自检每次在临时目录用快照建同口径
SQLite 库（与 scan 的 getRouters 过滤 SQL 一致）。这样本机与 fresh clone 跑的是同一套
确定性夹具，不再依赖本机库的迁移进度（本机库未跑到最新迁移是合法状态，由本体
`view_reachability_scan.py --strict` 对真实运行库单独判红/绿）。
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCAN = os.path.join(HERE, "view_reachability_scan.py")
VIEWS = os.path.join(ROOT, "stepby-vue", "src", "views")
DB = os.path.join(ROOT, "stepby-axum", "data", "stepby.db")
FIXTURE = os.path.join(HERE, "view_reachability_menu_fixture.json")
ACTIVE_MENU_SQL = (
    "select component from sys_menu "
    "where component is not null and component <> '' and del_flag = '0' "
    "and menu_type <> 'F' and visible = '0' and status = '0'"
)


def run(args: list[str]) -> tuple[int, str]:
    # b337：子解释器强制 UTF-8 模式（`-X utf8`）。只给父进程 `encoding="utf-8"` 不够：
    # 子进程的 stderr 在管道上仍按 ANSI 码页（GBK）编码，父进程解码时会抛
    # UnicodeDecodeError，两个变异夹具的输出变成空串 ⇒ 断言只看到"未 FATAL"，
    # 真正的失败原因被解码器吃掉（本轮全量实测）。`errors="replace"` 是第二道：
    # 万一还有非 UTF-8 字节，它会变成可见的  而不是空串——判据仍按文本断言，
    # 但失败时人能看见原因（"取不到数不得读成没有"）。
    p = subprocess.run(
        [sys.executable, "-X", "utf8", SCAN] + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def active_components_from_db(path: str) -> list[str]:
    uri = "file:" + os.path.abspath(path).replace("\\", "/") + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        rows = con.execute(ACTIVE_MENU_SQL).fetchall()
    finally:
        con.close()
    return sorted({str(r[0]).strip() for r in rows if r[0] and str(r[0]).strip()})


def load_fixture() -> list[str]:
    with open(FIXTURE, encoding="utf-8") as fh:
        data = json.load(fh)
    comps = data.get("components")
    if not isinstance(comps, list) or not comps:
        raise ValueError("components 缺失或为空")
    if any((not isinstance(c, str)) or (not c.strip()) for c in comps):
        raise ValueError("components 含非字符串/空值")
    return sorted({c.strip() for c in comps})


def build_fixture_db(path: str, comps: list[str]) -> None:
    """在临时目录建与运行库同名同列的最小 SQLite 库（只含自检与 scan 用到的列）。"""
    con = sqlite3.connect(path)
    try:
        con.execute(
            """CREATE TABLE sys_menu (
                menu_id INTEGER PRIMARY KEY,
                menu_name TEXT NOT NULL DEFAULT '',
                parent_id INTEGER DEFAULT 0,
                order_num INTEGER DEFAULT 0,
                path TEXT DEFAULT '',
                component TEXT DEFAULT '',
                menu_type TEXT DEFAULT 'C',
                visible TEXT DEFAULT '0',
                status TEXT DEFAULT '0',
                is_frame TEXT DEFAULT '1',
                is_cache TEXT DEFAULT '0',
                create_by TEXT DEFAULT 'admin',
                del_flag TEXT DEFAULT '0',
                i18n_key TEXT DEFAULT ''
            )"""
        )
        for i, comp in enumerate(comps, 1):
            con.execute(
                "INSERT INTO sys_menu (menu_id, menu_name, parent_id, order_num, path, component,"
                " menu_type, visible, status, is_frame, is_cache, create_by, del_flag)"
                " VALUES (?, ?, 0, 1, ?, ?, 'C', '0', '0', '1', '0', 'admin', '0')",
                (i, f"fixture-{comp}", f"fixture-{i}", comp),
            )
        con.commit()
    finally:
        con.close()


def update_fixture() -> int:
    """从显式指定的 fresh 初始化库导出快照（不默认读本机库，避免把未迁移完的旧库导成快照）。"""
    args = sys.argv[1:]
    if "--update-fixture" not in args:
        return 2
    idx = args.index("--update-fixture")
    if idx + 1 >= len(args):
        print("[ERR] 用法：view_reachability_selftest.py --update-fixture <fresh-initialized-sqlite.db>", file=sys.stderr)
        return 2
    db = args[idx + 1]
    if not os.path.isfile(db):
        print(f"[ERR] 刷新快照需要已初始化的运行库：{db}", file=sys.stderr)
        return 2
    comps = active_components_from_db(db)
    if len(comps) < 30:
        print(f"[ERR] 采到的活跃 component 仅 {len(comps)} 条（<30），疑似采集面塌陷，拒绝写快照", file=sys.stderr)
        return 2
    with open(FIXTURE, encoding="utf-8") as fh:
        data = json.load(fh)
    data["components"] = comps
    with open(FIXTURE, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(f"已从 {db} 刷新 {FIXTURE}：{len(comps)} 条")
    return 0


def main() -> int:
    problems: list[str] = []
    try:
        from lib.stdio_utf8 import setup_stdio
        setup_stdio()
    except Exception:
        pass
    if "--update-fixture" in sys.argv[1:]:
        return update_fixture()

    try:
        fixture_comps = load_fixture()
    except Exception as exc:  # noqa: BLE001
        print(f"[ERR] 菜单快照 {FIXTURE} 不可用：{exc}", file=sys.stderr)
        return 2

    orphan = os.path.join(VIEWS, "__scan_selftest_orphan__.vue")
    tmp_root = tempfile.mkdtemp(prefix="vrscan_")
    tmp_db = os.path.join(tmp_root, "broken.db")
    fixture_db = os.path.join(tmp_root, "clean_fixture.db")
    try:
        # 本机与 fresh clone 统一走快照临时库：自检只验证扫描器判据（变异必红 + 干净正控必绿），
        # 不拿本机可能未迁移到最新版本的 data/stepby.db 当输入（那属 view_reachability_scan 本体）。
        base_db = fixture_db
        build_fixture_db(fixture_db, fixture_comps)

        # ① 孤儿视图变异
        with open(orphan, "w", encoding="utf-8") as fh:
            fh.write("<template><div>selftest</div></template>\n")
        code, out = run(["--db", base_db])
        if "__scan_selftest_orphan__" not in out:
            problems.append("放入无人引用的 .vue 却未报孤儿（判据①失效）")

        # ② 断链 component 变异（在库副本上做，绝不碰真库）
        #    ②b 同一份副本里再插一条**软删**的同型断链行：它不得出现在报告里。
        #    没有 ②b，把 SQL 的 `del_flag='0'` 过滤删掉也能让本自检全绿——那等于给分母口径
        #    开了一个无人看守的口子（软删菜单不再下发路由，见 scan 里 menu_components 的注释）。
        shutil.copyfile(base_db, tmp_db)
        con = sqlite3.connect(tmp_db)
        con.execute(
            "INSERT OR REPLACE INTO sys_menu (menu_id, menu_name, parent_id, order_num, path, component,"
            " menu_type, visible, status, is_frame, is_cache, create_by, del_flag)"
            " VALUES (999999, '自测断链', 0, 1, 'scan-selftest', 'tool/ScanSelftestMissing', 'C', '0', '0', '1', '0', 'admin', '0')"
        )
        con.execute(
            "INSERT OR REPLACE INTO sys_menu (menu_id, menu_name, parent_id, order_num, path, component,"
            " menu_type, visible, status, is_frame, is_cache, create_by, del_flag)"
            " VALUES (999998, '自测软删断链', 0, 1, 'scan-selftest-del', 'tool/ScanSelftestSoftDeleted', 'C',"
            " '0', '0', '1', '0', 'admin', '2')"
        )
        # b279：②b 原先只构造"软删"一种不下发变体——把 SQL 的三个新过滤全删掉也能让
        # 自检全绿（夹具构造的是无关变体）。补 F 按钮 / 隐藏 / 停用三种同样"永不下发"
        # 的形态，任一被算进断链分母即判红。与 getRouters 的 retain 四条件一一对应。
        for mid, comp, mtype, visible, status in (
            (999997, 'tool/ScanSelftestButton', 'F', '0', '0'),
            (999996, 'tool/ScanSelftestHidden', 'C', '1', '0'),
            (999995, 'tool/ScanSelftestDisabled', 'C', '0', '1'),
        ):
            con.execute(
                "INSERT OR REPLACE INTO sys_menu (menu_id, menu_name, parent_id, order_num, path, component,"
                " menu_type, visible, status, is_frame, is_cache, create_by, del_flag)"
                " VALUES (%d, '自测不下发', 0, 1, 'scan-selftest-x', '%s', '%s', '%s', '%s', '1', '0', 'admin', '0')"
                % (mid, comp, mtype, visible, status)
            )
        con.commit()
        con.close()
        code, out = run(["--db", tmp_db, "--strict"])
        if "tool/ScanSelftestMissing" not in out or code == 0:
            problems.append(f"菜单 component 指向不存在的视图却未报断链（判据②失效，exit={code}）")
        for comp, label in (
            ("tool/ScanSelftestSoftDeleted", "软删"),
            ("tool/ScanSelftestButton", "F 按钮"),
            ("tool/ScanSelftestHidden", "隐藏"),
            ("tool/ScanSelftestDisabled", "停用"),
        ):
            if comp in out:
                problems.append(f"{label}菜单（不再下发路由）被算进断链分母（判据②b 失效）")

        # ④ b196 采集面下限 fail-closed：把 --views-root 指到一个几乎空的目录，
        #    面体量 < MIN_VIEWS 时必须 FATAL（exit=2），不得输出"刚净仓库"的绿。
        #    这是"面空/采集腐化 = 假绿"那一路的双向锁：真树正控在 ③，这里打变异面。
        thin_root = os.path.join(tmp_root, "thin_views")
        os.makedirs(thin_root, exist_ok=True)
        with open(os.path.join(thin_root, "only.vue"), "w", encoding="utf-8") as fh:
            fh.write("<template><div>thin</div></template>\n")
        code, out = run(["--views-root", thin_root, "--db", base_db])
        if code != 2 or "视图采集面只有" not in out:
            problems.append(f"视图采集面只剩 1 个文件却未 FATAL（下限失效，exit={code}）：\n{out[-300:]}")

        # ⑤ b197：源文件读不出来（非法 UTF-8）必须 FATAL(EXIT=2)，不得静默丢掉它的 import
        #    边——否则它引用的视图会被误报成孤儿，让人去查一个不存在的死页面。
        #    用一个独立的 src 根（不碰真树），里面放一个非法字节的 .ts 触发 UnicodeDecodeError。
        bad_src = os.path.join(tmp_root, "bad_src")
        bad_views = os.path.join(bad_src, "views")
        os.makedirs(bad_views, exist_ok=True)
        with open(os.path.join(bad_views, "ok.vue"), "w", encoding="utf-8") as fh:
            fh.write("<template><div>ok</div></template>\n")
        with open(os.path.join(bad_src, "unreadable.ts"), "wb") as fh:
            fh.write(b"const x = '\xff\xfe\x80';\n")  # 非法 UTF-8 ⇒ extract_specs 读失败
        code, out = run(["--src-root", bad_src, "--db", base_db])
        if code != 2 or "读取失败" not in out or "判据不完整" not in out:
            problems.append(f"源码根含不可读文件却未 FATAL（放角落失控，exit={code}）：\n{out[-300:]}")

        # ③ 干净仓库必须全绿（防"永远报红"的另一向失效）；与 ①②⑤ 共用临时快照库，
        #    确保正控与变异夹具同一口径，且不依赖本机 gitignored 的 data/stepby.db。
        #    必须先移除 ① 的孤儿夹具再跑正控（finally 里还有一道兜底）。
        if os.path.isfile(orphan):
            os.remove(orphan)
        code, out = run(["--db", base_db, "--strict"])
        if code != 0:
            problems.append(f"干净仓库被判红（exit={code}）：\n{out}")
    finally:
        if os.path.isfile(orphan):
            os.remove(orphan)
        # 库副本可能带 -wal/-journal 残留，整目录删才有意义（temp 目录由本脚本创建，可安全清理）
        shutil.rmtree(tmp_root, ignore_errors=True)

    print(out.strip()[-400:])
    print("SYNTH_FAIL: " + " | ".join(problems) if problems else "SYNTH_OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
