#!/usr/bin/env python3
"""测试产生数据的**状态审计**（常驻工具，b73 落地）。

用途：e2e / deep-e2e 全量跑完后，对运行库做一次"数据体检"，回答三件事——
1. **测试填写的数据是否合理**：状态位取值是否落在契约域内、时间戳是否自相矛盾；
2. **数据的状态是否正常**：是否存在非终态滞留（running / pending 长期不动）、失败堆积、孤儿引用；
3. **残留是否可接受**：按保留期口径算出"本该被清理却没清"的行，与测试遗留的命名指纹。

与既有工具的关系：`scripts/seed_diff.py` 管"种子 ↔ 运行库结构/初值漂移"，本脚本管
"运行库自身的数据卫生"；`scripts/cleanup-orphan-uploads.mjs` 只针对上传文件，覆盖面更窄。

用法：
    python scripts/db_state_audit.py [db 路径] [--since HH:MM] [--json 输出]

默认 db = `stepby-axum/data/stepby.db`（只读打开，绝不写库）。
退出码：0 = 无严重项；1 = 存在 CRIT 项（供 CI/门禁串接）；2 = 判据源读不了/解析失败（FATAL，本轮不作数）。
"""

from __future__ import annotations

import argparse
import bisect
import datetime as dt
import json
import re
import sqlite3
import sys
import tempfile
import os
from pathlib import Path

# b204：敏感档位解析收敛到 scripts/lib 单一事实源（与 sensitive_route_audit 共用）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 名称里出现这些片段 ⇒ 判定为"测试产生的数据指纹"（用于清点残留，不代表错误）
TEST_FINGERPRINT = re.compile(r"(e2e|playwright|auto[-_ ]test|测试|样例|demo)", re.I)


def load_seed_names() -> set[str]:
    """从迁移文件里提取**种子内置**的字符串字面量（含测试字样的名字）。

    为什么需要：`测试部门`(dept 105) / `渠道测试` / `测试推送` / `测试发送` 都是
    `m20250711_000001_init.rs` 里的种子行——其中 dept 105 还被真实账号 `stepby` 引用。
    只看"名字里有测试"就报残留，等于每轮都让人去确认 5 条永远不该删的行；
    更坏的情况是有人照着提示把它们删了，直接打断权限与部门树。

    判据：**名字在迁移种子中出现过 ⇒ 不是测试残留**。运行时产生的
    `E2E79_*` / `e2e75-*` / `probe-*` 不在迁移里，仍会被正常计入。
    """
    mig = Path(__file__).resolve().parent.parent / "stepby-axum" / "migration" / "src" / "migrations"
    names: set[str] = set()
    if not mig.is_dir():
        return names
    lit = re.compile(r"'([^'\\\n]{1,80})'|\"([^\"\\\n]{1,80})\"")
    for f in mig.glob("*.rs"):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in lit.finditer(text):
            s = m.group(1) or m.group(2)
            if s and TEST_FINGERPRINT.search(s):
                names.add(s)
    return names


SEED_NAMES = load_seed_names()
# 文本列里承载"业务名称"的常见列名
NAME_COLUMNS = (
    "user_name", "nick_name", "dept_name", "post_name", "role_name", "menu_name",
    "config_name", "file_name", "title", "name", "route_pattern", "job_name",
    "url", "user_id",
)
# 日志/流水类表：只做量级与保留期核查，不做"测试数据"计数
LOG_TABLES = (
    "sys_oper_log", "sys_logininfor", "sys_frontend_error", "sys_job_log",
    "sys_audit_change", "sys_msg_send_log", "sys_web_hook_log", "sys_flow_log",
    "ai_chat_history", "sys_backup_log", "sys_webhook_event", "sys_shared_kv",
    "sys_shared_lock", "sys_token_revocation",
)
# 保留期口径（与 service/retention_cleanup 一致，b59 七类接线）
RETENTION_DAYS = {
    "sys_frontend_error": 7,
    "sys_audit_change": 180,
    "sys_msg_send_log": 90,
    "sys_oper_log": 90,
    "sys_logininfor": 90,
    "sys_job_log": 30,
    "sys_web_hook_log": 30,
}
# 时间列可能为多种文本形态，统一按"能否解析"处理
TIME_PATTERNS = (
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%S.%f",
)
# status 类列的**契约域**（只登记"回代码核实过"的列，未登记的列只报分布、不判红）。
# 为什么不 blanket 假设 status ∈ {0,1,2}：b73 首轮就是这么写的，结果把
# `sys_backup_log.status`（running/success/failed 三态）判成"取值越界 CRIT"——
# 假警报会逼人放宽断言消化，比缺检查更糟。口径：**宁可少判，判了就必须是对**。
FLAG_COLUMNS = {
    # 若依口径布尔位：0 正常/启用，1 停用，2 软删
    "del_flag": {"0", "1", "2"},
    "enabled": {"0", "1"},
}
STATUS_WORD_DOMAINS = {
    "sys_backup_log": {"running", "success", "failed"},
    "sys_task": {"pending", "running", "success", "failed", "cancelled", "timeout"},
}
# 只追加写的历史表：其 tenant_id 是"事发时归属"，租户被删后仍须留痕 ⇒ **不得**做孤儿判定
APPEND_ONLY_TENANT_TABLES = frozenset(
    t for t in LOG_TABLES if t not in ("sys_shared_kv", "sys_shared_lock")
)
# 备份子进程超时（与 sys_backup_service::BACKUP_TIMEOUT_SECS 同源）；
# 收敛阈值 = 2×超时 + 60s，超过即判"进程中断"（b73 启动期收敛的真实判据）。
BACKUP_RUNNING_STALE_SECS = 2 * 300 + 60

# ---------------------------------------------------------------------------
# 列宽违约的**已知存量**（b429）
# ---------------------------------------------------------------------------
# `sys_oper_log.json_result` / `oper_param` 声明 `VARCHAR(2000)`，而 b349 之前的
# `safe_truncate` 先截满 2000 字节再追加 14 字节的 `...(truncated)` 标记 ⇒ 结果最长 2014。
# b349 已把标记预算挪进额度内（结果恒 ≤ max_bytes），**代码不再产生**这类行；
# 但历史上写进去的 17 行仍在库里，且审计日志**不得改写**（删/截断历史审计行等于毁证据）。
# 因此按"已知存量 + 理由"登记：登记的只报 WARN（可见、不挡门禁），
# 未登记的任何列宽违约一律 CRIT——新违约照常硬失败。
KNOWN_WIDTH_OVERFLOWS = {
    ("sys_oper_log", "json_result"): (
        "b349 之前的截断预算 bug（先截满 2000 再追加 14 字节标记）留下的历史审计行；"
        "代码已修，历史行按审计留痕不得改写"
    ),
    ("sys_oper_log", "oper_param"): "同上（b349 前的截断预算 bug）",
}
# 声明式定长/变长文本列：`varchar(N)` / `char(N)`。SQLite 只把它当类型亲和性，
# **不做长度强制** ⇒ 超宽写入在 dev/test 完全静默，只在严格方言（MySQL 1406 / PG 22001）
# 上炸成 500。这是本项目唯一能在 SQLite 上发现"schema 契约被破"的手段。
WIDTH_DECL_RE = re.compile(r"(?i)^(?:var)?char\s*\(\s*(\d+)\s*\)$")



def now_naive_utc() -> dt.datetime:
    """库内时间列的统一基准（b73 订正）。

    后端 `common::datetime::now_naive()` = `Utc::now()` 的 naive 形态 ⇒ create_time /
    update_time 落库都是 **UTC 挂钟**。本工具若拿本机挂钟（UTC+8）做比较，会把
    "还没到期"的行判成超保留期——b73 首轮就是这样多报了 766 行假 WARN。
    """
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _normalize_fraction(text: str) -> str:
    """把小数秒归一到 1–6 位（`%f` 的接受范围）。

    **为什么必须归一（b74 实测的假阴性）**：Python 的 `%f` 只吃 1–6 位，7–9 位会抛
    `ValueError: unconverted data remains: 500`，`parse_time` 随即返回 None。
    而 sea-orm / PostgreSQL 落库的 `NaiveDateTime` 文本**正是 9 位**
    （实测 `sys_data_rule.create_time = '2026-10-17 19:18:12.346944500'`）。
    后果不是报错而是**静默跳过**：所有依赖 parse_time 的判据（未来时间 WARN、
    超期未清、running 卡死）都看不到这些行——b74 实测库里 6 行未来时间戳只报了 1 行
    （唯一那行恰好是 6 位）。"解析不了就返回 None"对未知脏数据是稳妥的 fail-safe，
    但对**本仓自己写入的标准形态**失效，就变成门禁少报。
    """
    m = re.search(r"\.(\d+)$", text)
    if not m:
        return text
    frac = m.group(1)
    if len(frac) <= 6:
        return text
    return text[: m.start()] + "." + frac[:6]


def parse_time(raw: object) -> dt.datetime | None:
    """把库里多种时间文本形态归一成 datetime；解析不了返回 None（不误判为异常）。"""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        # 秒/毫秒时间戳
        ts = float(raw)
        if ts > 1e11:
            ts /= 1000.0
        try:
            return dt.datetime.fromtimestamp(ts)
        except (OverflowError, OSError, ValueError):
            return None
    text = _normalize_fraction(str(raw).strip().replace("Z", ""))
    for pat in TIME_PATTERNS:
        try:
            return dt.datetime.strptime(text, pat)
        except ValueError:
            continue
    return None


def columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]


def count(con: sqlite3.Connection, sql: str, args: tuple = ()) -> int:
    return int(con.execute(sql, args).fetchone()[0])


def sensitive_tier_patterns(src: Path | None = None) -> tuple[str, ...]:
    """从 Rust 单一事实源解析敏感档位（b72 `SENSITIVE_LIMIT_TIERS`）。

    为什么读源码而不是硬编码清单：档位表改了（新增敏感端点）而本工具还按旧清单判，
    就会出现"漏播种检不出来 / 新档位被判成非敏感而免检"。源码即契约。

    b185 fail-open 收口：解析失败（读不了 / 常量改名 / 格式重排致零命中）过去返回空元组，
    让"敏感档是否落库 / 是否严于全局默认"这条**唯一**检查静默跳过——"读不出来"被折叠成
    "没有敏感档"正是前言 ② 禁止的形态。现在一律 `RuntimeError` FATAL（`main()` 转退出码 2），
    并把 `src` 参数化以便 `--selftest` 用临时样例双向证伪三种失败分支。

    b204：判据委托给 `lib.sensitive_tiers`，与 sensitive_route_audit 共用一份解析——
    本函数旧版路径字符类限为 `[a-zA-Z0-9_/{}.-]*`，含 `:` `+` `@` 等合法字符的档位漏采
    （F2）；公共模块改成 `[^"]+` 且加"数组体缺失 FATAL"（F1），两把门禁一次收敛。
    selftest 的 `src` 参数化接口与全部 FATAL 语义保持不变。
    """
    if src is None:
        src = Path(__file__).resolve().parent.parent / "stepby-axum" / "src" / "initialize" / "rate_limit.rs"
    from lib.sensitive_tiers import sensitive_tier_patterns as parse

    return parse(src)


def damaged_anchor_segments(
    anchors: list[tuple[int, int, int]], chained_ids: list[int]
) -> list[tuple[int, int, int]]:
    """筛出「区间 `[first_oper_id, last_oper_id]` 内仍含幸存链行」的锚点。

    纯函数（`--selftest` 直接驱动，判据与库无关，便于双向证伪）。
    锚点语义 = "这段链行已被合法删除"，成立前提是段内**没有**仍在库的链行；前提被踩破时
    verify 不是"少用一条锚点"，而是给幸存行**用错种子**（它只能用上一幸存行的 hash 续接，
    而真实前驱已被删）⇒ 恒报 broken，且 verify 遇错即短路 ⇒ 断点之后的真篡改永久不可见。
    修复前的两条删除路径都会产生这种锚点（租户越权批量删除 / 租户档时间范围清理），
    且**代码修好后存量锚点不会自动消失**——所以运行库必须有这条判据，否则运维会把
    "系统说日志被篡改"当成真警报处理。见 `stepby-axum/src/service/oper_log_chain_seed.rs`。
    """
    ids = sorted(chained_ids)
    bad: list[tuple[int, int, int]] = []
    for anchor_id, first, last in anchors:
        i = bisect.bisect_left(ids, first)
        if i < len(ids) and ids[i] <= last:
            bad.append((anchor_id, first, last))
    return bad


class Audit:
    def __init__(self, db: Path, since: dt.datetime | None) -> None:
        self.db = db
        self.since = since
        self.con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        self.crit: list[str] = []
        self.warn: list[str] = []
        self.info: list[str] = []
        self.rows: dict[str, dict[str, object]] = {}

    def note(self, level: str, msg: str) -> None:
        getattr(self, {"CRIT": "crit", "WARN": "warn", "INFO": "info"}[level]).append(msg)

    def tables(self) -> list[str]:
        return [
            r[0]
            for r in self.con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]

    def check_table(self, t: str) -> None:
        cols = columns(self.con, t)
        total = count(self.con, f' SELECT COUNT(*) FROM "{t}"')
        rec: dict[str, object] = {"rows": total}

        # 1) 时间自相矛盾：update_time 早于 create_time（写坏了就是真缺陷）
        if "create_time" in cols and "update_time" in cols:
            bad = 0
            for ct, ut in self.con.execute(
                f'SELECT create_time, update_time FROM "{t}" WHERE create_time IS NOT NULL AND update_time IS NOT NULL'
            ):
                a, b = parse_time(ct), parse_time(ut)
                if a and b and b < a:
                    bad += 1
            rec["update_before_create"] = bad
            if bad:
                self.note("CRIT", f"{t}: {bad} 行 update_time 早于 create_time（时间戳写坏）")

        # 2) 未来时间（时钟/写入口径异常，会让保留期与排序逻辑失真）
        now = now_naive_utc()
        for col in ("create_time", "update_time", "login_date", "last_used_at"):
            if col in cols:
                fut = 0
                for (raw,) in self.con.execute(f'SELECT "{col}" FROM "{t}" WHERE "{col}" IS NOT NULL'):
                    v = parse_time(raw)
                    if v and v > now + dt.timedelta(minutes=5):
                        fut += 1
                if fut:
                    self.note("WARN", f"{t}.{col}: {fut} 行时间戳在未来（时钟或写入口径异常）")

        # 3) 状态位越界（仅对**已登记契约域**的列判定；未登记的只报分布，见常量注释）
        domains: dict[str, set[str]] = {
            col: dom for col, dom in FLAG_COLUMNS.items() if col in cols
        }
        if "status" in cols:
            word_domain = STATUS_WORD_DOMAINS.get(t)
            if word_domain:
                domains["status"] = word_domain
        for col, domain in domains.items():
            dist: dict[str, int] = {}
            for val, n in self.con.execute(
                f'SELECT CAST("{col}" AS TEXT) v, COUNT(*) FROM "{t}" GROUP BY v'
            ):
                dist[str(val)] = n
            rec[f"{col}_dist"] = dist
            illegal = {v: n for v, n in dist.items() if v not in domain and v != "None"}
            if illegal:
                self.note("CRIT", f"{t}.{col}: 取值越界 {illegal}（契约域 {sorted(domain)}）")
        if "status" in cols and "status" not in domains:
            # 未登记 ⇒ 只列分布供人工判读，不产 CRIT（假警报的代价是"大家都开始忽略这个门禁"）
            dist = {
                str(v): n
                for v, n in self.con.execute(
                    f'SELECT CAST("status" AS TEXT), COUNT(*) FROM "{t}" GROUP BY 1'
                )
            }
            rec["status_dist_unregistered"] = dist

        # 4) 日志类：保留期是否真的在生效 + 量级
        if t in LOG_TABLES and "create_time" in cols:
            limit = RETENTION_DAYS.get(t)
            if limit:
                # 两条分级（b73 定案）：
                # · 刚过界几小时的行**必然存在**（清理是每日快照比较，跑完后新写的行几小时后就越界）
                #   ⇒ 只报 INFO，否则每次审计都有一条与缺陷无关的噪声；
                # · 超过界限 **一天以上**仍在库 ⇒ 说明至少错过一整轮调度 ⇒ WARN（本次 frontend_error
                #   30529 行积压就是这个形态：连续两日 03:00 没跑，而旧审计完全看不见）。
                cutoff = now_naive_utc() - dt.timedelta(days=limit)
                day_late = cutoff - dt.timedelta(days=1)
                expired = 0
                really_missed = 0
                for (raw,) in self.con.execute(f'SELECT create_time FROM "{t}"'):
                    v = parse_time(raw)
                    if v and v < cutoff:
                        expired += 1
                        if v < day_late:
                            really_missed += 1
                rec["past_retention"] = expired
                if really_missed:
                    self.note(
                        "WARN",
                        f"{t}: {really_missed} 行超保留期 {limit} 天**一天以上**仍在库"
                        f"（至少错过一轮调度；另有 {expired} 行为边界正常积压）",
                    )
                elif expired:
                    self.note(
                        "INFO",
                        f"{t}: {expired} 行刚过 {limit} 天保留期（清理为每日快照，属边界正常积压）",
                    )

        # 5) 测试数据指纹 + 本轮新增（--since）
        name_col = next((c for c in NAME_COLUMNS if c in cols and c != "route_pattern"), None)
        if name_col and t not in LOG_TABLES:
            fp = 0
            seed_hits = 0
            for (raw,) in self.con.execute(
                f'SELECT "{name_col}" FROM "{t}" WHERE "{name_col}" IS NOT NULL'
            ):
                if raw and TEST_FINGERPRINT.search(str(raw)):
                    if str(raw) in SEED_NAMES:
                        seed_hits += 1  # 迁移种子内置（如 dept 105「测试部门」），不算残留
                        continue
                    fp += 1
            rec["test_fingerprint"] = fp
            rec["seed_named"] = seed_hits
            if fp:
                self.note("INFO", f"{t}.{name_col}: {fp} 行命中测试命名指纹（需确认是否该清理）")
            if seed_hits:
                self.note(
                    "INFO",
                    f"{t}.{name_col}: {seed_hits} 行名字含测试字样但**是迁移种子**（不计残留，勿删）",
                )

        # 6) 本轮新增行数（测试是否留下未清理的行）
        if self.since and "create_time" in cols:
            new = 0
            for (raw,) in self.con.execute(f'SELECT create_time FROM "{t}"'):
                v = parse_time(raw)
                if v and v >= self.since:
                    new += 1
            rec["created_this_round"] = new

        self.rows[t] = rec

    def check_relations(self) -> None:
        """跨表孤儿引用（按列存在性动态启用，schema 漂移不炸）。"""
        checks = [
            ("sys_user_role", "user_id", "sys_user", "user_id"),
            ("sys_user_role", "role_id", "sys_role", "role_id"),
            ("sys_role_menu", "role_id", "sys_role", "role_id"),
            ("sys_role_menu", "menu_id", "sys_menu", "menu_id"),
            ("sys_user_dept", "user_id", "sys_user", "user_id"),
            ("sys_user_post", "user_id", "sys_user", "user_id"),
            ("sys_user", "dept_id", "sys_dept", "dept_id"),
            ("sys_menu", "parent_id", "sys_menu", "menu_id"),
            ("sys_dept", "parent_id", "sys_dept", "dept_id"),
            ("sys_scim_group_member", "group_id", "sys_scim_group", "id"),
            ("sys_msg_send_log", "channel_id", "sys_msg_channel", "id"),
            ("sys_web_hook_log", "web_hook_id", "sys_web_hook", "id"),
        ]
        for child, ccol, parent, pcol in checks:
            if child not in self.rows or parent not in self.rows:
                continue
            ccols, pcols = columns(self.con, child), columns(self.con, parent)
            if ccol not in ccols or pcol not in pcols:
                continue
            sql = (
                f'SELECT COUNT(*) FROM "{child}" c LEFT JOIN "{parent}" p '
                f'ON c."{ccol}" = p."{pcol}" '
                f'WHERE c."{ccol}" IS NOT NULL AND c."{ccol}" <> 0 AND p."{pcol}" IS NULL'
            )
            orphan = count(self.con, sql)
            self.rows[child][f"orphan_{ccol}"] = orphan
            if orphan:
                self.note("CRIT", f"{child}.{ccol} 指向不存在的 {parent}.{pcol}：{orphan} 行（删除链路漏收口）")

        # 租户归属：业务表 tenant_id 必须 ⊆ sys_tenant（0 = 平台，允许）。
        # 两条**必须跳过**的情形（b73 首轮各产生过一条假 CRIT）：
        # ① sys_tenant 为空 = 本部署未启用多租户（单租户平台态，全部 tid=0），
        #    此时任何非 0 值都来自历史/测试，判红毫无意义；
        # ② 只追加写的历史表（oper_log/logininfor/audit_change/…）：tenant_id 是
        #    "事发时归属"，租户被删后**必须**留痕，孤儿引用是正确语义而非缺陷 ⇒ 降级 INFO。
        tenant_ids = {r[0] for r in self.con.execute("SELECT tenant_id FROM sys_tenant")}
        tenant_zero_k = bool(tenant_ids)
        tenant_ids.add(0)
        if not tenant_zero_k:
            self.note("INFO", "sys_tenant 为空（未启用多租户部署态）⇒ 跳过租户孤儿判定")
        for t in self.tables():
            if t in ("sys_tenant", "sys_tenant_package", "sys_tenant_domain", "sys_tenant_menu",
                     "sys_tenant_migration_map", "seaql_migrations"):
                continue
            if not tenant_zero_k:
                continue
            cols = columns(self.con, t)
            if "tenant_id" not in cols:
                continue
            bad = count(
                self.con,
                f'SELECT COUNT(*) FROM "{t}" WHERE tenant_id NOT IN ({",".join("?" * len(tenant_ids))})',
                tuple(tenant_ids),
            )
            if not bad:
                continue
            if t in APPEND_ONLY_TENANT_TABLES:
                vals = [
                    str(r[0])
                    for r in self.con.execute(
                        f'SELECT DISTINCT tenant_id FROM "{t}" WHERE tenant_id NOT IN '
                        f'({",".join("?" * len(tenant_ids))}) ORDER BY 1 LIMIT 6',
                        tuple(tenant_ids),
                    )
                ]
                self.note(
                    "INFO",
                    f"{t}: {bad} 行 tenant_id 指向已删租户（历史留痕语义，正常；样本 {vals}）",
                )
            else:
                self.note("CRIT", f"{t}.tenant_id 有 {bad} 行指向不存在租户（多租户归属破损）")

    def check_chain_anchors(self) -> None:
        """防篡改链锚点段完整性（批七十四 B5 的存量核查面）。

        为什么运行库需要这一条：修复前的两条删除路径会把"部分删除"登记成
        "整段 `[first..last]` 已删"（租户越权批量删除 / 租户档时间范围清理），
        这种锚点**留在库里**——代码修好了也不会自动消失，而 verify-chain 遇到它
        恒报 broken，运维看到的现象是"系统说日志被篡改了"。没有这条判据，
        误报就会被当成真警报处理。
        """
        if "sys_log_archive_anchor" not in self.rows or "sys_oper_log" not in self.rows:
            return
        acols = set(columns(self.con, "sys_log_archive_anchor"))
        if not {"anchor_id", "first_oper_id", "last_oper_id"} <= acols:
            return
        if "chain_hash" not in columns(self.con, "sys_oper_log"):
            return
        anchors = list(
            self.con.execute(
                "SELECT anchor_id, first_oper_id, last_oper_id FROM sys_log_archive_anchor"
            )
        )
        chained = [
            r[0]
            for r in self.con.execute(
                "SELECT oper_id FROM sys_oper_log WHERE chain_hash IS NOT NULL"
            )
        ]
        bad = damaged_anchor_segments(anchors, chained)
        self.rows["sys_log_archive_anchor"]["anchors_total"] = len(anchors)
        self.rows["sys_log_archive_anchor"]["damaged_segments"] = len(bad)
        if bad:
            self.note(
                "WARN",
                f"sys_log_archive_anchor: {len(anchors)} 条锚点中 {len(bad)} 条区间内含**幸存链行**"
                f"（样本 {bad[:5]}）⇒ verify-chain 必然在区间内首个幸存行报 broken，"
                "属批七十四 B5 修复前的登记形态，不是篡改",
            )

    def check_column_widths(self) -> None:
        """声明的列宽是否被数据破（b429）。

        为什么需要这一条：SQLite 把 `varchar(N)` 只当**类型亲和性**，写入超长串一声不吭。
        于是"DTO 没校验长度 / 写入方自己拼串"这类缺陷在本仓的默认部署形态上**完全不可见**，
        等到 MySQL/PG 部署才以 1406 / 22001 炸成 500——而且发生在**内容最长的那些请求**上，
        正好是审计与排障最需要的数据。真机取证（本轮）：`sys_user.email` 声明 50，
        一次 63 字邮箱的 `POST /system/user` 返回 200 并完整落库。

        判据：对每张表每个 `varchar(N)`/`char(N)` 列统计 `length(col) > N` 的行数。
        `length()` 在 SQLite 对 TEXT 返回**字符数**（不是字节），与 DDL 的 VARCHAR 语义一致。
        登记的已知存量（见 `KNOWN_WIDTH_OVERFLOWS`）报 WARN；未登记的一律 CRIT。
        """
        overflows: dict[str, int] = {}
        for t in self.tables():
            try:
                info = list(self.con.execute(f'PRAGMA table_info("{t}")'))
            except sqlite3.DatabaseError:
                continue
            for _cid, name, decl, *_rest in info:
                m = WIDTH_DECL_RE.match(str(decl or "").strip())
                if not m:
                    continue
                width = int(m.group(1))
                try:
                    n = count(
                        self.con,
                        f'SELECT COUNT(*) FROM "{t}" WHERE length("{name}") > ?',
                        (width,),
                    )
                except sqlite3.DatabaseError as e:
                    self.note("WARN", f"{t}.{name}: 列宽判据查询失败（{e}）")
                    continue
                if not n:
                    continue
                overflows[f"{t}.{name}"] = n
                if (t, name) in KNOWN_WIDTH_OVERFLOWS:
                    self.note(
                        "WARN",
                        f"{t}.{name}: {n} 行长度超声明列宽 {width}（已知存量："
                        f"{KNOWN_WIDTH_OVERFLOWS[(t, name)]}）",
                    )
                else:
                    self.note(
                        "CRIT",
                        f"{t}.{name}: {n} 行长度超声明列宽 {width} ⇒ 写入路径没校验长度。"
                        f"SQLite 不拦（本仓默认部署看不见），MySQL 1406 / PG 22001 会 500",
                    )
        self.rows.setdefault("__width__", {})["overflows"] = overflows

    def check_runtime_state(self) -> None:
        """非终态滞留与失败堆积（这些是"链路跑没跑通"的直接证据）。"""
        if "sys_task" in self.rows:
            cols = columns(self.con, "sys_task")
            sc = next((c for c in ("status", "state", "task_status") if c in cols), None)
            if sc:
                dist = {
                    str(v): n
                    for v, n in self.con.execute(f'SELECT CAST("{sc}" AS TEXT), COUNT(*) FROM sys_task GROUP BY 1')
                }
                self.rows["sys_task"][f"{sc}_dist"] = dist
                # 长期非终态（>30 分钟仍 running/processing）= 任务结局无人认领
                if "create_time" in cols:
                    stale = 0
                    horizon = now_naive_utc() - dt.timedelta(minutes=30)
                    for st, raw in self.con.execute(f'SELECT "{sc}", create_time FROM sys_task'):
                        v = parse_time(raw)
                        if str(st).lower() in {"0", "running", "processing", "pending", "queued"} and v and v < horizon:
                            stale += 1
                    if stale:
                        # b418 起：非 replay 类型的孤儿行由 SysTaskService::reconcile_stale_open_tasks
                        # （启动期 + 每 5 分钟）收敛成 failed；这条 WARN 仍在说明"回收器没跑到/收不动"，
                        # 不是"没有回收通道"。陈旧线 30 分钟与本处判据同源（改一处必须改另一处）。
                        self.note("WARN", f"sys_task: {stale} 行非终态滞留超 30 分钟（孤儿收敛器未生效或回收失败）")
        if "sys_web_hook_log" in self.rows:
            cols = columns(self.con, "sys_web_hook_log")
            if "status" in cols:
                failed = count(self.con, "SELECT COUNT(*) FROM sys_web_hook_log WHERE status='1'")
                self.rows["sys_web_hook_log"]["failed"] = failed
                if failed:
                    self.note("INFO", f"sys_web_hook_log: {failed} 行投递失败（确认重试链是否已耗尽）")
        if "sys_job_log" in self.rows:
            cols = columns(self.con, "sys_job_log")
            if "status" in cols:
                failed = count(self.con, "SELECT COUNT(*) FROM sys_job_log WHERE status='1'")
                self.rows["sys_job_log"]["failed"] = failed
                if failed:
                    self.note("WARN", f"sys_job_log: {failed} 行任务失败（调度链需归因）")
        if "sys_frontend_error" in self.rows:
            cols = columns(self.con, "sys_frontend_error")
            if "message" in cols:
                unres = count(
                    self.con,
                    "SELECT COUNT(*) FROM sys_frontend_error WHERE resolved IS NULL OR resolved NOT IN ('1','2')",
                ) if "resolved" in cols else 0
                if unres:
                    self.rows["sys_frontend_error"]["unresolved"] = unres
        # 备份：卡在 running 的行（b73 实测 dev 库有 3 条挂 6 天的）——非终态 = 结局无人认领
        if "sys_backup_log" in self.rows:
            cols = columns(self.con, "sys_backup_log")
            if {"status", "create_time"} <= set(cols):
                horizon = (
                    now_naive_utc() - dt.timedelta(seconds=BACKUP_RUNNING_STALE_SECS)
                ).strftime("%Y-%m-%d %H:%M:%S")
                stuck = count(
                    self.con,
                    "SELECT COUNT(*) FROM sys_backup_log WHERE status='running' AND create_time < ?",
                    (horizon,),
                )
                self.rows["sys_backup_log"]["stuck_running"] = stuck
                if stuck:
                    self.note(
                        "CRIT",
                        f"sys_backup_log: {stuck} 行超 2×备份超时仍为 running（进程被杀导致结局未知；"
                        f"启动期收敛 reconcile_interrupted_backups 应已处理——检查其是否接线/阈值）",
                    )
        # 限流档位：只要求 **b72 敏感档**严于全局默认（SSO 分档刻意更松是设计——
        # RP 每次调用都打 /sso/userinfo，按"必须严于全局"判会得到假 CRIT）
        if "sys_rate_limit" in self.rows:
            sensitive = sensitive_tier_patterns()
            rows = list(self.con.execute(
                "SELECT route_pattern, capacity, refill_per_second, enabled FROM sys_rate_limit"
            ))
            glob = next((r for r in rows if r[0] == "*"), None)
            if glob:
                missing = [p for p in sensitive if p not in {r[0] for r in rows}]
                if missing:
                    self.note("CRIT", f"敏感档位未落库（播种未生效/被删）：{missing[:5]}")
                looser = [
                    f"{r[0]}(cap={r[1]})"
                    for r in rows
                    if r[0] in sensitive and (r[1] or 0) >= (glob[1] or 0)
                ]
                if looser:
                    self.note("CRIT", f"敏感档位不严于全局默认：{looser[:5]}（保护形同虚设）")
                self.rows["sys_rate_limit"]["sensitive_tiers"] = len(sensitive)

    def run(self) -> dict[str, object]:
        for t in self.tables():
            if t == "seaql_migrations":
                continue
            self.check_table(t)
        self.check_relations()
        self.check_chain_anchors()
        self.check_column_widths()
        self.check_runtime_state()
        return {
            "db": str(self.db),
            "since": self.since.isoformat(timespec="seconds") if self.since else None,
            "crit": self.crit,
            "warn": self.warn,
            "info": self.info,
            "tables": self.rows,
        }


def selftest() -> int:
    """`--selftest`：判据必须**双向**成立（该解析的解析、该拒的拒、该报的报）。

    覆盖 18 条：列宽违约 4 条（b429：未登记超宽 ⇒ CRIT / 已登记存量 ⇒ 只 WARN / 未超宽不得报 /
    无宽度声明的 TEXT 列不进判据）+ 时间归一 8 条（9 位/6 位/整秒/RFC3339 必须解析、脏值必须拒、未来±1h）
    + 锚点段完整性 6 条（该报/不该报/端点/逐条定位/无序输入）。

    为什么本工具也欠这一块：b74 抓到的 `%f` 9 位小数秒缺陷属**静默少报**——
    报告照常输出、退出码照常 0，只是行数不对。这种形态只有合成样本能证伪：
    拿本仓真实落库形态（9 位）喂进去，断言它必须被解析成功。
    """
    ok = True

    def check(label: str, cond: bool) -> None:
        nonlocal ok
        print(f"  {'OK  ' if cond else 'FAIL'} {label}")
        if not cond:
            ok = False

    # ① 本仓真实落库形态：9 位小数秒必须解析（曾返回 None ⇒ 未来时间/超期判据全看不到）
    nine = parse_time("2026-10-17 19:18:12.346944500")
    check("9 位小数秒必须解析（b74 假阴性回归）", nine == dt.datetime(2026, 10, 17, 19, 18, 12, 346944))
    # ② 6 位 / 无小数位照常解析（不得因归一逻辑引入回归）
    check("6 位小数秒解析", parse_time("2026-10-17 21:34:08.722448") is not None)
    check("整秒解析", parse_time("2026-10-17 21:34:08") is not None)
    check("RFC3339 带 Z 解析", parse_time("2026-10-17T21:34:08Z") is not None)
    # ③ 真正的脏数据仍须拒（fail-safe 不得退化成"什么都当时间"）
    check("非法串返回 None（不误判）", parse_time("not-a-time") is None)
    check("空串返回 None", parse_time("") is None)
    # ④ 未来时间判据本身要成立：现在 +1h 必须算未来，-1h 必须不算
    now = now_naive_utc()
    check(
        "未来 1 小时被判为未来",
        (v := parse_time((now + dt.timedelta(hours=1)).isoformat(sep=" ", timespec="milliseconds")))
        is not None
        and v > now + dt.timedelta(minutes=5),
    )
    check(
        "过去 1 小时不被误判为未来",
        (v2 := parse_time((now - dt.timedelta(hours=1)).isoformat(sep=" ", timespec="milliseconds")))
        is not None
        and not (v2 > now + dt.timedelta(minutes=5)),
    )
    _selftest_anchors(check)
    _selftest_sensitive_tiers(check)
    _selftest_column_widths(check)
    print("SYNTH_OK" if ok else "SYNTH_FAIL")
    return 0 if ok else 1


def _selftest_column_widths(check) -> None:
    """列宽违约判据的双向自检（b429）：该报的报、不该报的不报、登记项降级。

    合成库三张表钉住三条腿：超宽未登记 ⇒ CRIT；超宽且已登记 ⇒ 只 WARN 不 CRIT；
    未超宽 ⇒ 两条都不出。少任一条则判据要么恒绿（漏报）要么恒红（噪声）。
    """
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "w.db"
        con = sqlite3.connect(db)
        con.executescript(
            """
            CREATE TABLE w_bad (id INTEGER PRIMARY KEY, note VARCHAR(5));
            CREATE TABLE w_known (id INTEGER PRIMARY KEY, json_result VARCHAR(5));
            CREATE TABLE w_ok (id INTEGER PRIMARY KEY, note VARCHAR(50));
            CREATE TABLE w_free (id INTEGER PRIMARY KEY, body TEXT);
            """
        )
        con.execute("INSERT INTO w_bad (note) VALUES ('0123456789')")
        con.execute("INSERT INTO w_known (json_result) VALUES ('0123456789')")
        con.execute("INSERT INTO w_ok (note) VALUES ('0123456789')")
        # TEXT 列没有宽度声明 ⇒ 多长都不进判据（避免把无契约列判红）
        con.execute("INSERT INTO w_free (body) VALUES ('" + "x" * 500 + "')")
        con.commit()
        con.close()

        saved = dict(KNOWN_WIDTH_OVERFLOWS)
        KNOWN_WIDTH_OVERFLOWS[("w_known", "json_result")] = "自检用已登记项"
        try:
            a = Audit(db, None)
            a.check_column_widths()
            crit = " ".join(a.crit)
            warn = " ".join(a.warn)
            check("列宽：未登记的超宽列必须 CRIT", "w_bad.note" in crit)
            check("列宽：已登记存量的超宽列只 WARN 不 CRIT", "w_known.json_result" in warn and "w_known" not in crit)
            check("列宽：未超宽的列不得报", "w_ok" not in crit and "w_ok" not in warn)
            check("列宽：无宽度声明（TEXT）的列不进判据", "w_free" not in crit and "w_free" not in warn)
            a.con.close()
        finally:
            KNOWN_WIDTH_OVERFLOWS.clear()
            KNOWN_WIDTH_OVERFLOWS.update(saved)


def _selftest_sensitive_tiers(check) -> None:
    """敏感档位解析判据的双向自检（b185）：读不出 / 改名 / 格式重排必须 FATAL，正控必须解析出条目。"""
    # ① 正控：真实单一事实源必须解析出非空清单（下限而非定值，档位会随功能增加）
    real = sensitive_tier_patterns()
    check(f"真实源码解析出敏感档位（={len(real)}，必须 >0）", len(real) > 0)

    with tempfile.TemporaryDirectory() as td:
        # ② 读不出来（路径不存在）必须 FATAL，不得折叠成"没有敏感档位"
        missing = Path(td) / "does-not-exist.rs"
        try:
            sensitive_tier_patterns(missing)
            check("源文件读不出来必须 FATAL（不得静默跳过检查）", False)
        except RuntimeError as exc:
            check("源文件读不出来必须 FATAL（不得静默跳过检查）", "读不出来" in str(exc))

        # ③ 常量被改名/删除必须 FATAL
        renamed = Path(td) / "renamed.rs"
        renamed.write_text("pub const OTHER_THING: &[&str] = &[];\n", encoding="utf-8")
        try:
            sensitive_tier_patterns(renamed)
            check("常量改名必须 FATAL", False)
        except RuntimeError as exc:
            check("常量改名必须 FATAL", "找不到" in str(exc))

        # ④ 常量在但格式重排致 0 命中必须 FATAL（旧实现在这里静默返回 ()，是本批修的假绿）
        malformed = Path(td) / "malformed.rs"
        malformed.write_text(
            'pub const SENSITIVE_LIMIT_TIERS: &[&str] = &["/all-on-one-line"];\n',
            encoding="utf-8",
        )
        try:
            sensitive_tier_patterns(malformed)
            check("格式重排解析出 0 条必须 FATAL（旧版静默跳过）", False)
        except RuntimeError as exc:
            check("格式重排解析出 0 条必须 FATAL（旧版静默跳过）", "0 条" in str(exc))

        # ⑤ 合法多行样例必须解析成功（证明 FATAL 不是"什么都拒"的假阳性）
        good = Path(td) / "good.rs"
        good.write_text(
            'pub const SENSITIVE_LIMIT_TIERS: &[(&str, i32, f64, &str)] = &[\n'
            '    (\n'
            '        "/system/user/profile/updatePwd",\n'
            '        10,\n'
            '        0.1,\n'
            '        "修改密码",\n'
            '    ),\n'
            '    (\n'
            '        "/system/user/resetPwd",\n'
            '        10,\n'
            '        0.1,\n'
            '        "重置密码",\n'
            '    ),\n'
            '];\n',
            encoding="utf-8",
        )
        check("合法多行格式解析出 2 条（FATAL 不得误伤正常格式）", len(sensitive_tier_patterns(good)) == 2)

        # ⑥ b202：单行紧凑格式必须解析出（修复前旧正则只认多行第一列 ⇒ 漏采 ⇒ 假绿）
        compact = Path(td) / "compact.rs"
        compact.write_text(
            'pub const SENSITIVE_LIMIT_TIERS: &[(&str, i32, f64, &str)] = &[\n'
            '    (\n'
            '        "/system/role/dataScope",\n'
            '        20,\n'
            '        0.3,\n'
            '        "角色数据范围",\n'
            '    ),\n'
            '    ("/system/role/export", 10, 0.1, "角色导出"),\n'
            '];\n',
            encoding="utf-8",
        )
        compact_found = sensitive_tier_patterns(compact)
        check(
            "单行紧凑条目必须被解析（b202 假绿回归锁）",
            "/system/role/export" in compact_found,
        )
        check(
            "多行+紧凑混合格式解析出 2 条且不错配",
            len(compact_found) == 2 and "/system/role/dataScope" in compact_found,
        )

        # ⑦ 数组体之外的函数体元组不得误采（采集面限定在 &[ .. ];）
        out_of_array = Path(td) / "out_of_array.rs"
        out_of_array.write_text(
            'pub const SENSITIVE_LIMIT_TIERS: &[(&str, i32, f64, &str)] = &[\n'
            '    ("/system/real", 10, 0.1, "真条目"),\n'
            '];\n'
            'fn other() { let x = ("/system/not_a_tier", 5, 0.05, "别的"); }\n',
            encoding="utf-8",
        )
        ooa = sensitive_tier_patterns(out_of_array)
        check(
            "数组体外的同形元组不得误采（采集面事实界定）",
            ooa == ("/system/real",),
        )

        # ⑧ b204：F1/F2 判据已委托 lib.sensitive_tiers 单一事实源，与 sensitive_route_audit
        # 共用同一份。这里把公共 selftest 也接进来——两把门禁的 F1/F2 双向断言只维护一份，
        # 避免又出现"各写一份自检而漂移"（F2 窄字符类当年正是因此长期存活）。
        from lib.sensitive_tiers import selftest as tiers_selftest

        tiers_selftest(check)


def _selftest_anchors(check) -> None:
    """锚点段完整性判据的双向自检（b74 B5）。

    该报的必须报（区间内有幸存链行），不该报的一条都不能报——否则这条 WARN
    会变成"每次审计都有、大家都忽略"的噪声，正是 b73 定案里要避免的形态。
    """
    # ① 该报：单锚点覆盖 1..5，而 2/4 仍在库（修复前租户档清理的真实产物形态）
    check(
        "锚点区间内含幸存链行必须报",
        damaged_anchor_segments([(7, 1, 5)], [2, 4]) == [(7, 1, 5)],
    )
    # ② 不该报：整段确实被删（区间内零链行）——平台保留期清理的典型形态
    check("区间内无幸存链行不报（整段已删）", damaged_anchor_segments([(7, 1, 5)], []) == [])
    # ③ 不该报：幸存链行在区间之外（更早/更晚的段）
    check("链行落在区间外不报", damaged_anchor_segments([(7, 10, 20)], [5, 30]) == [])
    # ④ 边界含端点：区间首/尾本身仍是链行 ⇒ 该报（锚点声称连端点都被删了）
    check("区间端点自身幸存必须报", damaged_anchor_segments([(7, 10, 20)], [20]) == [(7, 10, 20)])
    # ⑤ 逐条定位：多条锚点只报受损的那条，不得整批连坐
    check(
        "多条锚点只报受损条目",
        damaged_anchor_segments([(1, 1, 5), (2, 6, 9), (3, 20, 25)], [3, 7, 30])
        == [(1, 1, 5), (2, 6, 9)],
    )
    # ⑥ 输入无序也要成立（库内 SELECT 不保证序）
    check(
        "链行输入无序仍判定正确",
        damaged_anchor_segments([(9, 100, 120)], [150, 110, 50]) == [(9, 100, 120)],
    )


def main() -> int:
    # Windows 控制台缺省 GBK：中文报告会变 mojibake（b73 首轮实证），统一按 UTF-8 输出
    from lib.stdio_utf8 import setup_stdio
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("db", nargs="?", default="stepby-axum/data/stepby.db")
    ap.add_argument("--since", help="本轮起点 HH:MM（清点本轮新增行）")
    ap.add_argument("--json", help="把结果写入 JSON 文件")
    ap.add_argument("--selftest", action="store_true", help="判据双向自检（合成样本必须该报则报）")
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    since = None
    if args.since:
        h, m = args.since.split(":")
        # `--since` 由人按本机挂钟输入，而库内时间列是 naive UTC ⇒ 必须换算，
        # 否则"本轮新增行数"会整体偏移一个时区（UTC+8 下会多算/少算 8 小时）。
        local = dt.datetime.now().astimezone().replace(
            hour=int(h), minute=int(m), second=0, microsecond=0
        )
        since = local.astimezone(dt.timezone.utc).replace(tzinfo=None)

    db = Path(args.db)
    if not db.exists():
        print(f"[ERR] 库不存在：{db}", file=sys.stderr)
        return 2

    audit = Audit(db, since)
    try:
        result = audit.run()
    except RuntimeError as exc:
        # 判据源坏（敏感档位读不了/改名/格式重排）= 本轮不作数，不能折叠成"没有 CRIT"放行。
        print(f"[FATAL] {exc}", file=sys.stderr)
        return 2

    for msg in result["crit"]:
        print(f"CRIT {msg}")
    for msg in result["warn"]:
        print(f"WARN {msg}")
    for msg in result["info"][:40]:
        print(f"INFO {msg}")
    print(
        f"\n合计：CRIT {len(result['crit'])} / WARN {len(result['warn'])} / INFO {len(result['info'])}"
        f"（表 {len(result['tables'])}）"
    )
    top = sorted(
        ((t, r.get("rows", 0)) for t, r in result["tables"].items()),
        key=lambda x: -x[1],
    )[:15]
    print("行数 Top15：" + ", ".join(f"{t}={n}" for t, n in top))
    if args.json:
        Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON 已写入 {args.json}")
    return 1 if result["crit"] else 0


if __name__ == "__main__":
    sys.exit(main())
