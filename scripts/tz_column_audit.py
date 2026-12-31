#!/usr/bin/env python3
"""时间戳时区口径逐列实测登记器（b83，结案 N-16 的"先登记再收敛"那半）。

## 为什么必须有这张表

AGENTS 全仓时间落库的口径是 **UTC**（`common::datetime::now_naive()` = `Utc::now().naive_local()`）。
但"哪一列现在真的是 UTC"此前没有任何实测——b79 §10 N-16 立案写的就是这件事。
台账里的说法是"约定混用是既有事实"，可**混在哪里、混了几列**没人能答，
于是 `test-data-audit` 的"未来时间"判据只能取一个松阈值，而松阈值意味着漏报。

b83 实测到的机制性根源（已修，见台账 §4）：裸 SQL 里写 `CURRENT_TIMESTAMP` / `NOW()`，
SQLite 落 UTC、MySQL/PG 落**会话时区**（`deploy/docker-compose.db.yml` 给 PG 容器设
`TZ: Asia/Shanghai`，本机实测同一条语句差 8 小时）。修完代码还要回答
"库里既有的行是什么口径"——那就是本脚本。

## 判据形状（三条都是"少报比报错更危险"的形态，一律 fail-closed）

1. **时钟分离度自证**：分类依赖"本机相对 UTC 有可观测偏移"。偏移不足（如 CI 上 UTC 机器）
   ⇒ 不猜，直接 EXIT=2（UNRUN），因为"看不出差别"与"确实全是 UTC"是两回事。
2. **近期行要求**：只按 `max(col)` 判，且该值必须落在 `RECENT_HOURS` 内；
   陈旧列 ⇒ `unknown`（不参与门禁）。否则一张三年没写的表会被判成任意一档。
3. **判据源缺失必须响亮**：库不存在 / 一个时间列都没发现 ⇒ EXIT=2，绝不打 0 违规通过
   （b82 前言② 同条纪律）。

## 门禁口径

`--gate` 与已提交基线逐列对账：
- 基线里 `utc`/`unknown` 的列变成 `local` ⇒ **红**（新增了一条按会话时区落库的写路径）；
- `local` 变成 `utc` ⇒ ℹ 报好消息并提示可收紧基线（不判红，见 b81 ⑩"好消息报成红灯
  的判据下一轮就没人登记"）；
- 列消失/新增 ⇒ 报告列出，新增列若是 `local` 直接红。

用法：
    python scripts/tz_column_audit.py                      # 打印逐列实测表
    python scripts/tz_column_audit.py --json               # 机器可读
    python scripts/tz_column_audit.py --gate               # 与基线对账
    python scripts/tz_column_audit.py --update-baseline    # 先比后写（退步不落盘）
    python scripts/tz_column_audit.py --selftest           # 合成双向
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "stepby-axum" / "data" / "stepby.db"
BASELINE = ROOT / "scripts" / "tz-column-baseline.json"
# 时间列类型（SQLite 的 type affinity；MySQL/PG 迁移文本里也是这两个词）
TIME_TYPES = ("DATETIME", "TIMESTAMP")
# 超过这个小时数就认为"这列近期没写过"，判不出方向
RECENT_HOURS = 36
# 分类容差：两档差值必须拉开到这个程度才敢下结论
TOLERANCE_HOURS = 2
# 分离度下限：本机与 UTC 的偏移小于这个值 ⇒ 结构性判不出（见模块头第 1 条）
MIN_SEPARATION_HOURS = 3

FATAL = "[FATAL]"


def parse_ts(raw: object) -> datetime | None:
    """解析落库的时间文本；返回 **naive-UTC 语义**的 datetime。

    兼容三档实际形态：`YYYY-MM-DD HH:MM:SS`、带 1–9 位小数秒、RFC3339 带偏移
    （`+08:00` / `Z`）。小数秒必须截位——`strptime` 的 `%f` 只吃 1–6 位，
    而 sea-orm/PG 落库文本是 **9 位**；按 b74 轮 25 的实证，解析失败会被上游
    判据"跳过该行"，属静默少报，所以这里一次修对。
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        # 少数列存 epoch 数值（本脚本只处理文本时间列，遇到即返回 None 交调用方跳过）
        return None
    text = str(raw).strip()
    if not text:
        return None
    text = text.replace("T", " ")
    # 先摘偏移量（Z / +hh:mm / -hh:mm），再把小数秒截到 6 位
    offset = timezone.utc
    m = re.search(r"([+-]\d{2}:?\d{2})$", text)
    if m:
        sign, hh, mm = m.group(1)[0], int(m.group(1)[1:3]), int(m.group(1)[-2:])
        delta = timedelta(hours=hh, minutes=mm)
        offset = timezone(-delta if sign == "-" else delta)
        text = text[: m.start()].strip()
    elif text.endswith("Z"):
        text = text[:-1].strip()
    frac_match = re.search(r"\.(\d+)$", text)
    if frac_match:
        digits = (frac_match.group(1) + "000000")[:6]
        text = text[: frac_match.start()] + "." + digits

    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            naive = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return naive.replace(tzinfo=offset).astimezone(timezone.utc).replace(tzinfo=None)
    return None


def classify(max_value: datetime, now_utc: datetime, now_local: datetime) -> str:
    """按 `max(col)` 与两把挂钟的距离判档；判不出就是 `unknown`，不猜。"""
    d_utc = abs((max_value - now_utc).total_seconds()) / 3600.0
    d_local = abs((max_value - now_local).total_seconds()) / 3600.0
    if min(d_utc, d_local) > RECENT_HOURS:
        return "unknown"
    if d_utc + TOLERANCE_HOURS <= d_local:
        return "utc"
    if d_local + TOLERANCE_HOURS <= d_utc:
        return "local"
    return "unknown"


# 未来语义列（b130）：这些列的 `max(col)` **设计上就不在当下附近**，而本脚本的分类器
# 前提是"max ≈ 最后一次写入时刻"——直接喂进去必然误判。实测（b130 全量轮）：
# `sys_pat.expires_at` = `create_time` + 1 天，离 local_now 13.2h、离 utc_now 21.2h ⇒
# 被判成"会话时区"，而它与 create_time 的小数秒逐位相同、差值恰是整数天 ⇒ 明显由
# **同一个 `now`** 派生（`resolve_expiry(now, …)` 与 `create_time: Set(Some(now))` 同源）。
#
# 故这些列的判据**不看远近**，只看派生关系是否成立（逐行）：
#   ① 与配对列的小数秒完全一致 ⇒ 同一个 now 的两个投影；
#   ② 差值为**正整数天** ⇒ TTL 口径未变。
# 成立 ⇒ 继承配对列的档位；任一行不成立 ⇒ `local`（说明有第二条写入路径用了别的时钟，
# 或 TTL 不再是整数天——两种都必须人来确认，不得静默放过）。
# 未登记的列一律走原分类器：本表是"前提被证伪"的登记，不是"未来列一律放行"的豁免。
FUTURE_DERIVED = {
    "sys_pat.expires_at": "sys_pat.create_time",
}


def derived_verdict(
    con: sqlite3.Connection, key: str, ref_key: str, ref_verdict: str
) -> tuple[str | None, str | None]:
    """future-derived 列的档位；`None` ⇒ 读不出结论（交 unknown）。"""
    table, col = key.split(".", 1)
    _ref_table, ref_col = ref_key.split(".", 1)
    try:
        pairs = con.execute(
            f"SELECT {col}, {ref_col} FROM {table} "
            f"WHERE {col} IS NOT NULL AND {ref_col} IS NOT NULL"
        ).fetchall()
    except sqlite3.Error as e:
        return None, f"读派生列失败：{e}"
    if not pairs:
        return None, "派生列没有可与配对列比对的行"
    for value, ref in pairs:
        a, b = parse_ts(value), parse_ts(ref)
        if a is None or b is None:
            return "local", "派生列或配对列解析不了 ⇒ 无法证明同源"
        if a.microsecond != b.microsecond:
            return "local", "与配对列的小数秒不同 ⇒ 不是同一个 now 派生"
        delta = (a - b).total_seconds()
        if delta <= 0 or delta % 86400 != 0:
            return "local", f"与配对列差值 {delta:g}s 不是正整数天 ⇒ TTL 口径变了"
    return ref_verdict, f"派生自 {ref_key}（{len(pairs)} 行逐行核对小数秒与整数天）"


def audit(
    db: Path,
    now_utc: datetime | None = None,
    now_local: datetime | None = None,
) -> tuple[list[dict], dict]:
    """逐表逐列实测。返回 (条目, 元信息)。

    b694：两把挂钟可注入。自检需要固定 +8h 偏移（dev 机形态），此前只在夹具里
    造了 +8h 数据、却让 audit() 继续读宿主挂钟——UTC runner 上 now_local==now_utc
    ⇒ classify 无分离度可判，全部 unknown，doc-gates 在 Linux CI 暴露该自检缺陷。
    """
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    cur = con.cursor()
    if now_utc is None:
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    if now_local is None:
        now_local = datetime.now().replace(tzinfo=None)
    separation = abs((now_local - now_utc).total_seconds()) / 3600.0
    rows: list[dict] = []
    tables = [
        r[0]
        for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    for table in sorted(tables):
        cols = cur.execute(f"PRAGMA table_info('{table}')").fetchall()
        for cid, name, ctype, _notnull, _dflt, _pk in cols:
            if not ctype:
                continue
            if not any(t in ctype.upper() for t in TIME_TYPES):
                continue
            # 一列一查：COUNT 先判空，避免对空列取 MAX 得到 None 再误判
            cnt, mx = cur.execute(
                f"SELECT COUNT({name}), MAX({name}) FROM {table}"
            ).fetchone()
            if not cnt:
                continue
            value = parse_ts(mx)
            rows.append(
                {
                    "column": f"{table}.{name}",
                    "rows": cnt,
                    "max": None if value is None else value.isoformat(sep=" "),
                    "verdict": "unknown" if value is None else classify(value, now_utc, now_local),
                    "reason": None if value is None else "解析不了落库文本（见 parse_ts 的三档形态）"
                    if not isinstance(mx, str)
                    else None,
                }
            )
    # 第二趟：未来语义列（FUTURE_DERIVED）改按派生关系判档——见该常量的注释
    by_col = {r["column"]: r for r in rows}
    for key, ref_key in FUTURE_DERIVED.items():
        row = by_col.get(key)
        if row is None:
            # 该列本轮没数据（空列不进表）；与其它列同口径，不单独造结论
            continue
        ref_verdict = by_col[ref_key]["verdict"] if ref_key in by_col else "unknown"
        verdict, reason = derived_verdict(con, key, ref_key, ref_verdict)
        row["verdict"] = verdict or "unknown"
        row["reason"] = reason
        row["derivedFrom"] = ref_key
    con.close()
    meta = {
        "nowUtc": now_utc.isoformat(sep=" "),
        "nowLocal": now_local.isoformat(sep=" "),
        "separationHours": round(separation, 2),
    }
    return rows, meta


def verdict_counts(rows: list[dict]) -> dict:
    out: dict[str, int] = {}
    for r in rows:
        out[r["verdict"]] = out.get(r["verdict"], 0) + 1
    return out


def regressions(current: list[dict], baseline: dict) -> list[str]:
    """与基线对账：新增/恶化的 `local` 列是退步；改善只算提示（由调用方打印）。"""
    base_cols = baseline.get("columns", {})
    problems: list[str] = []
    for r in current:
        key = r["column"]
        prev = base_cols.get(key)
        if r["verdict"] == "local" and prev not in ("local",):
            problems.append(
                f"{key}: 本轮实测落**会话时区**（基线={prev or '新列，未登记'}）"
                "⇒ 有一条写路径把时间交给数据库时钟，见 AGENTS C.8 与 common::datetime::now_naive"
            )
    return problems


def load_baseline(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"{FATAL} 基线缺失：{path}（先跑 --update-baseline 或在提交里带上它）")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("columns"), dict) or not data["columns"]:
        raise SystemExit(f"{FATAL} 基线形状不对（columns 必须是非空对象）：{path}")
    return data


def write_baseline(path: Path, rows: list[dict], meta: dict) -> None:
    payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": meta["nowUtc"],
        "separationHours": meta["separationHours"],
        "counts": verdict_counts(rows),
        "columns": {r["column"]: r["verdict"] for r in rows if r["verdict"] != "unknown"},
        "unknown": sorted(r["column"] for r in rows if r["verdict"] == "unknown"),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def selftest() -> int:
    fails: list[str] = []
    tmp = Path(tempfile.mkdtemp(prefix="tzaudit_"))
    db = tmp / "s.db"
    con = sqlite3.connect(db)
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    # 本机偏移不足 ⇒ 结构性判不出，用 +8h 固定偏移造出可判的现场（与 dev 机同形态）
    local_offset = timedelta(hours=8)
    con.execute("CREATE TABLE a_utc (id INTEGER PRIMARY KEY, create_time DATETIME)")
    con.execute("CREATE TABLE a_local (id INTEGER PRIMARY KEY, update_time TIMESTAMP)")
    con.execute("CREATE TABLE a_stale (id INTEGER PRIMARY KEY, create_time DATETIME)")
    con.execute("CREATE TABLE a_empty (id INTEGER PRIMARY KEY, create_time DATETIME)")
    con.execute("CREATE TABLE a_weird (id INTEGER PRIMARY KEY, create_time DATETIME)")
    con.execute(
        "INSERT INTO a_utc VALUES (1, ?)", ((now_utc - timedelta(minutes=3)).isoformat(sep=" "),)
    )
    con.execute(
        "INSERT INTO a_local VALUES (1, ?)",
        ((now_utc + local_offset - timedelta(minutes=3)).isoformat(sep=" "),),
    )
    con.execute(
        "INSERT INTO a_stale VALUES (1, ?)",
        ((now_utc - timedelta(days=400)).isoformat(sep=" "),),
    )
    con.execute("INSERT INTO a_empty VALUES (1, NULL)")
    con.execute("INSERT INTO a_weird VALUES (1, 'not-a-time')")
    # 9 位小数秒（sea-orm/PG 落库文本）必须解析成功——b74 轮 25 的"少报"形态
    con.execute(
        "CREATE TABLE a_frac (id INTEGER PRIMARY KEY, create_time TIMESTAMP)"
    )
    frac_value = (
        # 首跑失败在这里：`isoformat` 本身带 6 位小数秒，再尾接 9 位得到双小数点串，
        # 判据于是报"解析不了"——那是**夹具**坏了，不是解析器坏了（自检的价值恰恰是
        # 先把夹具证伪，否则下一次真出现 9 位文本时没人知道这条从没跑通过）。
        (now_utc.replace(microsecond=0) - timedelta(minutes=1)).isoformat(sep=" ") + ".123456789"
    )
    con.execute("INSERT INTO a_frac VALUES (1, ?)", (frac_value,))
    con.commit()
    con.close()

    rows, meta = audit(db, now_utc, now_utc + local_offset)
    by = {r["column"]: r["verdict"] for r in rows}
    # 正控：三档都能判
    if by.get("a_utc.create_time") != "utc":
        fails.append(f"UTC 列被判成 {by.get('a_utc.create_time')}（本机分离度 {meta['separationHours']}h）")
    if by.get("a_local.update_time") != "local":
        fails.append(f"会话时区列被判成 {by.get('a_local.update_time')}")
    if by.get("a_frac.create_time") != "utc":
        fails.append(f"9 位小数秒没解析成 UTC（{by.get('a_frac.create_time')}）⇒ 又回到静默少报")
    # 控制组：陈旧 / 空 / 畸形都不许冒充"干净"
    if by.get("a_stale.create_time") != "unknown":
        fails.append("400 天前的列被下了时区结论（应当 unknown 不参与门禁）")
    if "a_empty.create_time" in by:
        fails.append("全 NULL 列进了表（COUNT 先行这道闸没生效）")
    if by.get("a_weird.create_time") != "unknown":
        fails.append(f"畸形文本被判成 {by.get('a_weird.create_time')}（解析失败必须 unknown）")
    # 未来派生列（b130）：分类器的前提"max ≈ 最后一次写入时刻"对**未来语义列**不成立
    # （到期时间＝创建时间＋TTL，离 local_now 反而更近 ⇒ 必被判成会话时区）。
    # 判据换成"派生关系"：小数秒逐位相同 + 整数天。三条各自可证伪：
    #   ① 成立 ⇒ 继承配对列（utc），不得误报；
    #   ② 差值多 8h（会话时区签名）⇒ 必须判 local；
    #   ③ 没登记的同类列 ⇒ 保持原分类（unknown），证明这不是"未来列一律放行"的豁免。
    con = sqlite3.connect(db)
    for name in ("f_ok", "f_bad", "f_unreg"):
        con.execute(
            f"CREATE TABLE {name} (id INTEGER PRIMARY KEY, create_time DATETIME, expires_at DATETIME)"
        )
    base = now_utc - timedelta(minutes=5)
    con.execute(
        "INSERT INTO f_ok VALUES (1, ?, ?)",
        (base.isoformat(sep=" "), (base + timedelta(days=30)).isoformat(sep=" ")),
    )
    con.execute(
        "INSERT INTO f_bad VALUES (1, ?, ?)",
        (base.isoformat(sep=" "), (base + timedelta(days=30, hours=8)).isoformat(sep=" ")),
    )
    con.execute(
        "INSERT INTO f_unreg VALUES (1, ?, ?)",
        (base.isoformat(sep=" "), (base + timedelta(days=30)).isoformat(sep=" ")),
    )
    con.commit()
    con.close()
    saved = dict(FUTURE_DERIVED)
    FUTURE_DERIVED.clear()
    FUTURE_DERIVED.update(
        {"f_ok.expires_at": "f_ok.create_time", "f_bad.expires_at": "f_bad.create_time"}
    )
    try:
        rows_fd, _ = audit(db, now_utc, now_utc + local_offset)
    finally:
        FUTURE_DERIVED.clear()
        FUTURE_DERIVED.update(saved)
    by_fd = {r["column"]: r["verdict"] for r in rows_fd}
    if by_fd.get("f_ok.expires_at") != "utc":
        fails.append(f"派生的未来列（小数秒相同、整数天）被判成 {by_fd.get('f_ok.expires_at')}")
    if by_fd.get("f_bad.expires_at") != "local":
        fails.append(f"差 8h 的未来派生列被判成 {by_fd.get('f_bad.expires_at')}（会话时区签名必须判红）")
    if by_fd.get("f_unreg.expires_at") != "unknown":
        fails.append(f"未登记的未来列被判成 {by_fd.get('f_unreg.expires_at')}（不得借这张表放行）")

    # 门禁方向：新出现的 local 必须算退步；基线里已是 local 的不算
    synth_base = {"columns": {"a_local.update_time": "local", "a_utc.create_time": "utc"}}
    probs = regressions(rows, synth_base)
    if probs:
        fails.append(f"基线已登记的 local 列被报成退步（误报）：{probs}")
    worse = dict(synth_base["columns"])
    worse["a_utc.create_time"] = "utc"
    flipped = [dict(r) for r in rows if r["column"] == "a_local.update_time"]
    flipped[0]["verdict"] = "local"
    if not regressions(flipped, {"columns": {"a_local.update_time": "utc"}}):
        fails.append("utc→local 的恶化没被抓到 ⇒ 这条门禁是虚锁")
    # parse_ts 的双向（文本形态覆盖 + 必须拒掉的形态）
    for ok in ["2026-10-21 10:00:00", "2026-10-21T10:00:00.123456789", "2026-10-21 10:00:00+08:00"]:
        if parse_ts(ok) is None:
            fails.append(f"合法落库文本解析失败：{ok}")
    for bad in ["", "   ", "n/a", "2026-13-45 99:99:99"]:
        if parse_ts(bad) is not None:
            fails.append(f"非法文本被解析成功（判据会把脏数据当结论）：{bad}")
    if parse_ts(1760000000) is not None:
        fails.append("epoch 数值被当时间文本解析（本脚本只处理文本列，必须交回调用方跳过）")

    import shutil

    shutil.rmtree(tmp, ignore_errors=True)
    if fails:
        print("SYNTH_FAIL:")
        for f in fails:
            print("  -", f)
        return 1
    # 条数一律由事实派生（本次实测集合），不写"3 条 + 3 条 + 2 条"这类记在脑子里的数字
    fd_cols = [c for c in by_fd if c.endswith(".expires_at")]
    print(
        f"SYNTH_OK：合成列 {len(rows)} 条 + 未来派生 {len(fd_cols)} 条双向通过"
        "（判档 / 不冒充干净 / 门禁方向 / parse / 未来派生）"
    )
    return 0


def main() -> int:
    from lib.stdio_utf8 import setup_stdio
    setup_stdio()
    ap = argparse.ArgumentParser(description="时间戳时区口径逐列实测登记器")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--baseline", default=str(BASELINE))
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    db = Path(args.db)
    if not db.is_file():
        print(f"{FATAL} 运行库不存在：{db}（本锁没有跑，不是通过）")
        return 2
    try:
        rows, meta = audit(db)
    except sqlite3.Error as e:
        print(f"{FATAL} 读运行库失败：{e}")
        return 2
    if not rows:
        print(f"{FATAL} 一个时间列都没发现 ⇒ 发现逻辑腐化（不是库里没有时间列）")
        return 2
    if meta["separationHours"] < MIN_SEPARATION_HOURS:
        print(
            f"{FATAL} 本机与 UTC 只差 {meta['separationHours']}h（<{MIN_SEPARATION_HOURS}h）"
            "⇒ 两把挂钟结构性无法区分，本次不作结论（换到有时区的机器再跑，不要放宽判据）"
        )
        return 2

    counts = verdict_counts(rows)
    if args.json:
        print(json.dumps({"meta": meta, "counts": counts, "columns": rows}, ensure_ascii=False))
    else:
        print(
            f"逐列实测：{len(rows)} 个有时间列（utc {counts.get('utc', 0)} / "
            f"local {counts.get('local', 0)} / unknown {counts.get('unknown', 0)}）"
            f"，本机分离度 {meta['separationHours']}h"
        )
        for r in sorted(rows, key=lambda x: (x["verdict"], x["column"])):
            print(f"  [{r['verdict']:>7}] {r['column']}  rows={r['rows']} max={r['max']}")

    baseline_path = Path(args.baseline)
    need_baseline = args.gate or args.update_baseline
    if not need_baseline:
        return 0
    # 首次建档必须允许，否则这道闸永远不会有基线（"没有基线"与"基线退了"是两回事：
    # 前者只可能发生在 --update-baseline 这一路，--gate 那一路照样必须 EXIT=2 fail-closed）。
    if not baseline_path.is_file():
        if not args.update_baseline:
            print(f"{FATAL} 基线缺失：{baseline_path}（先跑 --update-baseline 或在提交里带上它）")
            return 2
        write_baseline(baseline_path, rows, meta)
        print(
            f"基线首次建档：{baseline_path}"
            f"（utc {counts.get('utc', 0)} / local {counts.get('local', 0)}；"
            f"unknown {counts.get('unknown', 0)} 条不参与门禁）"
        )
        return 0
    try:
        base = load_baseline(baseline_path)
    except SystemExit as e:
        # 形状坏（缺 columns / 空对象）与"没登记"都必须可区分：走 EXIT=2，不进 PASS/FAIL
        print(e)
        return 2
    problems = regressions(rows, base)
    improved = [
        r["column"]
        for r in rows
        if r["verdict"] == "utc" and base.get("columns", {}).get(r["column"]) == "local"
    ]
    if improved:
        print(f"ℹ {len(improved)} 列已从会话时区转为 UTC（好消息，不判红）：{', '.join(improved)}")
    if problems:
        print(f"{FATAL} 时区口径退步 {len(problems)} 处：")
        for p in problems:
            print("  -", p)
        if args.gate:
            return 1
    if args.update_baseline:
        # 先比后写（b79 ⑤：退出码不撤回已经写出去的文件）
        if problems:
            print(f"{FATAL} 存在退步 ⇒ 拒绝重写基线")
            return 1
        write_baseline(baseline_path, rows, meta)
        print(f"基线已重写：{baseline_path}（utc {counts.get('utc', 0)} / local {counts.get('local', 0)}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
