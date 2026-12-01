#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sensitive_route_audit.py —— 敏感写端点**反向**审计（C.10 的第二半把锁）

为什么需要它：`SENSITIVE_LIMIT_TIERS` 已有的三条形状锁全是正向的——
"登记的档位必须是真实注册的路由模板 / 必须严格紧于全局默认 / 必须用 `{id}` 占位符形态"。
它们能证明"登记的都登记对了"，但没有一条能回答 AGENTS C.10 的强制问句：
**"该登记的都登记了吗？"** 于是 `DELETE /system/user/{id}`（C.10 原文点名"用户删除"）、
PAT 明文签发、`logininfor/unlock`（解爆破的闸门本身）、批量强退、`webHook/{id}/test`
（SSRF 面）、各 `*/clean`（审计销毁面）等敏感写端点长期只靠全局 `*` 档兜底——
而全局档语义是"别把服务打爆"，不是"别把某个凭据/某个目标爆破成功"。

判据：命中 `SENSITIVE_BUCKETS` 任一条目的已注册写路由，必须在 `SENSITIVE_LIMIT_TIERS`
里拥有**自有 route_pattern**（回落 `*` 不算覆盖）。差集非空 ⇒ 退出码 1。

`*` 回落不算覆盖的理由（b72 F71 实证）：共用 (租户,IP) 共享桶时，敏感档打满会饿死全站，
而"没配自有档"的端点走共享桶 ⇒ 爆破它不影响业务，但同样**没人管它被爆破了几次**。
两种形态都有问题，故分桶口径与登记要求必须同时成立。

用法：
    python scripts/sensitive_route_audit.py                 # 审计（默认 axum 仓在 ./stepby-axum）
    python scripts/sensitive_route_audit.py --json          # 机器可读快照（轮间对账）
    python scripts/sensitive_route_audit.py --selftest      # 合成违规必须转红 + 干净仓必须转绿
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# b204：敏感档位解析收敛到单一事实源，与本仓另一把门禁 db_state_audit 共用同一判据。
# 此处不再持有正则副本——F1（无数组体边界误采函数体元组）/ F2（窄字符类漏采特殊路径）
# 都源于两把门禁各写一份而漂移。sys.path 插入是 scripts/ 下脚本的既有惯例（见 md_table_guard 等）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.sensitive_tiers import sensitive_tier_patterns  # noqa: E402
from lib.rust_lex import rust_code_lines, rust_mask_noise  # noqa: E402
from prod_face import prod_mask  # noqa: E402  （b253：item-level cfg 测试区掩码单一事实源）
from prod_face import workspace_prod_rust_files  # noqa: E402  （b279：全 workspace 采集单源）

# Windows 控制台缺省 GBK：本报告用 ✗/⇒ 标记缺口，GBK 不可编码 ⇒ print 直接抛
# UnicodeEncodeError。**注意本文件的自检分支只打印 ASCII，所以崩溃只发生在"真实仓
# 报告"这条路径上**——即 `--selftest` 转绿、正式跑批却崩，属"自检掩盖主路径"的形态。
# 统一按 UTF-8 输出（与同批其它扫描器同口径）。
from lib.stdio_utf8 import setup_stdio
setup_stdio()

# ---------------------------------------------------------------------------
# 敏感面枚举判据：按"未认证/低权者能用它推断或达成什么"分桶，不按代码归属。
# 每条 = (桶名, 理由, 路径正则, HTTP 方法集合)
# ---------------------------------------------------------------------------
# b217 P2：写方法集合**单一事实源**。此前各桶硬写 ("POST","PUT","DELETE")，
# 而 WRITE_METHODS 多了 PATCH ⇒ PATCH 路由过第一关却被每个桶拒绝，永远进不了
# covered/gaps（结构性假绿）。两处口径合一，杜绝再次漂移。
WRITE_METHODS = ("POST", "PUT", "DELETE", "PATCH")

SENSITIVE_BUCKETS: list[tuple[str, str, str, tuple[str, ...]]] = [
    (
        "credential-change",
        "凭据与第二因子面：改密/重置他人密码/匿名化/TOTP 与 Passkey 生命周期",
        r"(/updatePwd|/resetPwd|/anonymize|/totp/(setup|verify|disable)"
        r"|/webauthn/(register|assertion|delete|remove)|/deleteAll)",
        WRITE_METHODS,
    ),
    (
        "secret-issue-rotate-revoke",
        "机密签发/轮换/吊销：PAT 签发与轮换、OAuth client secret 轮换、第三方解绑",
        r"(/profile/tokens|/tokens/|/rotate|/secret|/unbind)",
        WRITE_METHODS,
    ),
    (
        "session-kill",
        "会话面：吊销他人会话/批量强退/解锁被锁账号（解锁本身是爆破闸门）",
        r"(/forceLogout|/batchLogout|/deleteToken|/unlock/|/revoke|/my-session/)",
        WRITE_METHODS,
    ),
    (
        "destructive-bulk",
        "批量销毁面：各模块 clean/purge、用户与租户删除、批量导入覆写",
        r"(/clean|/purge|^/system/user/\{[^}]+\}$|/removeAll|/importData)",
        WRITE_METHODS,
    ),
    (
        "outbound-probe",
        "出站探测面：webhook/消息渠道/存储/AI 配置的 test 与 switchBackend——"
        "每一次调用都会让服务端向**调用者指定的目标**发一次真实请求（SSRF 面 + 中继滥用面）",
        r"(/test$|/test/|/test-|/testConnection|/switchBackend|/synchDb|/genCode)",
        WRITE_METHODS,
    ),
    (
        "restore-and-backup",
        "恢复与导出面：备份恢复、备份自导出、租户恢复/停用（会即时吊销会话）",
        r"(/restore|/self_export|/selfExport|/backup/|/resume|/suspend)",
        WRITE_METHODS,
    ),
    (
        "governance-write",
        "治理写面：限流规则、能力位/套餐、数据权限规则、菜单与角色授权变更、"
        "租户开户与平台参数写入（改这些等于改「谁能做什么」；b102 把"
        "`/system/tenant` 与 `/system/config` 纳入——前者级联建部门/角色/菜单/管理员，"
        "后者可写安全开关与密钥类配置）",
        r"(^/system/rateLimit|/system/tenantPackage|/system/dataRule|/system/role|"
        r"/system/menu|/system/tenant/(domain|nav)|^/system/tenant$|^/system/config$)",
        WRITE_METHODS,
    ),
]


def read(path: str) -> str:
    with io.open(path, encoding="utf-8") as fh:
        return fh.read()


def parse_routes(AXUM_ROOT: str) -> tuple[list[tuple[str, str, str]], list[tuple[str, int]]]:
    """从 `src/router/*.rs` + `src/audit/router.rs` 抽取 (method, path, 文件名) 与未判定注册点。

    axum 形态：`.route("/a/b", get(handler::x))`，可能跨行（参数各占一行）。
    用整文件正则 + DOTALL 抓，避免逐行扫描漏掉折行形态（b73 §3.19 同类教训：
    判据只覆盖单行形态 = 一半是盲区）。

    审计变更路由（`/system/audit-change/*`）注册在 `src/audit/router.rs`，由
    `router/mod.rs` 的 `.merge(crate::audit::router::audit_change_routes())` 挂进同一张路由表。
    只扫 `src/router/` 会把这一面整体排除在采集面外（b95 实测：此前只有 GET，
    没有造成缺口；但"今天恰好没有敏感写端点"与"这个文件不在视野里"是两件事，
    后者会在下一次往里加写端点时静默漏判）。该文件缺失 ⇒ fail-closed：
    文件被移走/改名时采集面自行缩小，必须由人改本脚本，不得静默放行。
    """
    routes: list[tuple[str, str, str]] = []
    # 路径非字面量的注册点（`.route(p, …)`）：无法静态判定，必须显式报告。
    skipped: list[tuple[str, int]] = []
    src_root = os.path.join(AXUM_ROOT, "src")
    if not os.path.isdir(src_root):
        raise SystemExit(
            "[sensitive_route_audit] 找不到 src/ —— 采集根不存在，本锁没跑（不是通过）"
        )
    # b246：原实现只扫 `src/router/*.rs` + `src/audit/router.rs` 两份**硬编码清单**。
    # `middleware/ak_sign.rs` 的 `ak_protected_routes()` 里 `.route("/open/v1/profile", get(..))`
    # 就落在清单外——今天它是 GET（非敏感写）故无当前缺口，但与 b95 给 audit/router.rs
    # 立项同一条理由："今天恰好没有敏感写端点"与"这个文件不在视野里"是两件事，后者会在
    # 下次有人往里加写端点时静默漏判。改为**全 src 递归**扫描，任何位置注册路由自动进面。
    # 两个已知载体仍在（router/ 与 audit/router.rs），保留对它们的存在性 fail-closed 检查：
    # 文件被移走/改名说明路由表结构变了，必须由人确认，不得静默缩面。
    for required in (
        os.path.join(src_root, "router"),
        os.path.join(src_root, "audit", "router.rs"),
    ):
        if not os.path.exists(required):
            raise SystemExit(
                f"[sensitive_route_audit] 必需采集点不存在：{required} —— 路由表结构变化，"
                "先修本脚本再跑判据（不得静默缩面）"
            )
    # b279：采集面改用 prod_face.workspace_prod_rust_files 单一事实源（与
    # iflet_ok_scan / metrics_doc_coverage / placeholder_flag_scan 同口径）。旧实现
    # `os.walk(src_root)` 只扫根 crate src，workspace 成员 crate（governance/migration）
    # 里注册的敏感写路由永久逃过这把安全门禁——"今天成员里恰好没有 .route(" 与
    # "这个文件不在视野里"是两件事，下一次有人往成员里加写端点即静默漏判。
    # 单源内对每个成员另有 fail-closed（src 缺失/生产面空 ⇒ FATAL），整体面够大掩盖不了
    # 某个成员整棵消失；上面的 router/ 与 audit/router.rs 存在性检查继续保留。
    files: list[tuple[str, str]] = [
        (str(path), rel) for rel, path in workspace_prod_rust_files(Path(AXUM_ROOT))
    ]
    files.sort(key=lambda x: x[1])
    # b200：原判据 `\.route("p", (get|post|put|delete|patch)\s*\(` 只认"紧跟在第二个参数
    # 首位的裸方法名"，漏掉两种**完全合法**的 axum 写法：
    #   ① 链式组合：`.route("p", get(h).delete(h2))` —— DELETE 是 `.delete(...)`，不在参数首位；
    #   ② 全限定名：`.route("p", axum::routing::delete(h))` —— 方法名前带 `axum::routing::`。
    # 全树实测两种写法共 45 条被漏采，其中 5 条命中敏感面且无自有档位（真实假绿，b200 立项）。
    # 修法：正则只定位 `.route("path", <参数起点>`，随后**括号平衡**抽出第二个参数的完整
    # 表达式段，再在段内逐方法识别 `method(`（可选 `routing::` 前缀）。这样既采全链式/全限定名，
    # 又不会把 handler 名或注释里的 `delete` 误当方法（只在 method-routing 表达式段内找 `method(`）。
    # b246：全树扫描时，测试模块里的 `.route("/ok", get(..))`（middleware 各 guard 的
    # cfg(test) 夹具）与文档注释里的路由示例都会落进采集面。生产形态判据必须在
    # `#[cfg(test)]` 截断 + 掩码视图上做：截断去掉测试夹具，掩码让注释/字符串里的
    # `fn`/`.route(` 不再是假边界（与 pg_placeholder.prod_view / lib.rust_lex 同源）。
    route_open = re.compile(r"\.route\(", re.S)
    path_after_route = re.compile(r'\s*"([^"]+)"\s*,', re.S)
    # b204 F5：除 `method(` 写法外，还要认 axum 的 `.on(MethodFilter::DELETE, h)` 形态——
    # 方法名是大写枚举、后跟 `,`，旧正则漏采 ⇒ 一条完全合法的敏感 DELETE 路由若用它注册，
    # 就不会进 SENSITIVE_BUCKETS 命中集，即使没有自有档位也不报 gap（真实假绿）。
    method_call = re.compile(
        r"(?:[A-Za-z_][A-Za-z0-9_]*::)*(?:routing::)?(get|post|put|delete|patch)\s*\(",
        re.I,
    )
    method_filter = re.compile(r"MethodFilter\s*::\s*(get|post|put|delete|patch)\b", re.I)
    for path, name in files:
        full_text = read(path)
        # b253 F-A：生产视图走 prod_face.prod_mask 单一事实源——item-level
        # `#[cfg(test)] fn helper()` 之后的真路由注册必须继续进面；旧实现 `find` 第一个 cfg
        # 就截断到文末，把该行之后的所有 `.route()` 漏掉（假绿）。
        # prod_mask 等长保行：text 保留原文（读路径字面量），masked 只抹测试区/注释/字符串。
        prod_view = prod_mask(full_text)
        text = full_text  # 路径字面量最终从原文按同偏移读（掩码视图里字符串被抹成空格）
        masked = rust_mask_noise(prod_view)  # 再抹注释/字符串；与测试区掩码正交
        # b426：路径匹配必须在**抹注释但保留字符串**的视图上做。
        # 旧实现 `path_after_route.match(text, …)` 用的是**原文**，`\s*"` 跨不过
        # `.route(` 与路径之间的注释行（本仓为解释 axum 0.8 参数命名冲突而写的合法排版，
        # 见 `router/report_dataset_router.rs` / `router/flow_definition_router.rs`），
        # 于是那两条表达式被静默 `continue` 跳过 —— 采集面缺项而总量下限照样满足，
        # 属于"判据自己漏采"的假绿（与 b245 export_gate 断言恒真同一族）。
        # 三个视图等长同偏移：masked 定注册点（避开字符串里的 `.route(` needle），
        # code_view 匹配路径（注释已抹），原文取字面量值。
        code_view = "\n".join(rust_code_lines(prod_view))
        pos = 0
        while True:
            # 在掩码视图找 `.route(` 左括号（等长，偏移可直接切原文）；路径字面量从原文读
            # （掩码把字符串抹成空格，读不到值），方法表达式仍在掩码视图上判（注释不得洗绿）。
            open_m = route_open.search(masked, pos)
            if not open_m:
                break
            # 空实参是名为 route 的方法调用（`kind.route()`，见 common/egress_audit.rs），
            # 不是 axum 注册，也不该进"未判定"清单。
            if masked[open_m.end():].lstrip().startswith(")"):
                pos = open_m.end()
                continue
            pm = path_after_route.match(code_view, open_m.end())
            if not pm:
                # 路径非字面量（`.route(p, …)` / `.route(path, …)`）：无法静态判定，
                # 必须**显式记账**而不是静默跳过——静默跳过会让"采集面缺项"与
                # "该文件本来就没有敏感路由"逐像素同形。
                skipped.append((name, open_m.start()))
                pos = open_m.end()
                continue
            route_path = text[pm.start(1): pm.end(1)]
            # 从第二个参数首字符起做括号平衡，抽出 method-routing 表达式段（到匹配的 ')'）。
            start = pm.end()
            depth = 1
            j = start
            while j < len(masked) and depth > 0:
                ch = masked[j]
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                j += 1
            expr = masked[start : j - 1]
            found_methods = {mc.group(1).upper() for mc in method_call.finditer(expr)}
            found_methods |= {mf.group(1).upper() for mf in method_filter.finditer(expr)}
            for method in found_methods:
                routes.append((method, route_path, name))
            pos = j
    # nest() 形态存在但当前仓内 nest 只挂静态资源/开放 API 面，不参与敏感判定。
    return routes, skipped


def parse_tiers(AXUM_ROOT: str) -> list[str]:
    """抽取 SENSITIVE_LIMIT_TIERS 的 route_pattern 首列。

    b204：判据委托给 `lib.sensitive_tiers`，与 db_state_audit 共用一份解析——
    旧实现 `body[1]` 扫到文件末尾（无数组体边界）+ 正则只认紧凑元组，正是
    F1（函数体同形元组误采）/ F2（特殊字符路径漏采）的根源。公共模块已用
    `--selftest` 双向锁死这两条，此处不再保留任何正则副本。
    """
    src = Path(AXUM_ROOT) / "src" / "initialize" / "rate_limit.rs"
    try:
        return list(sensitive_tier_patterns(src))
    except RuntimeError as exc:
        # fail-closed：判据源坏 = 本轮不作数，不能折叠成"没有档位"而放行
        raise SystemExit(f"[sensitive_route_audit] {exc}")


def normalize(path: str) -> str:
    """把 `{id}` / `{userId}` 等占位符归一，供路由模板与档位 pattern 对账。"""
    return re.sub(r"\{[^}]+\}", "{}", path)


def audit(AXUM_ROOT: str) -> dict:
    routes, skipped = parse_routes(AXUM_ROOT)
    tiers = {normalize(p) for p in parse_tiers(AXUM_ROOT)}
    buckets = [(n, why, re.compile(rx), methods) for n, why, rx, methods in SENSITIVE_BUCKETS]

    covered: dict[str, list[str]] = {}
    gaps: list[dict] = []
    for method, path, src in routes:
        if method not in WRITE_METHODS:
            continue
        norm = normalize(path)
        for name, why, rx, methods in buckets:
            if method not in methods:
                continue
            if not rx.search(path):
                continue
            covered.setdefault(name, []).append(f"{method} {norm}")
            # 覆盖判据：自有档位 pattern 与路由模板归一后逐字相等（前缀通配不算覆盖，
            # 否则一条 `/system/x` 会把整族洗白——同 b73"禁前缀通配"口径）
            if norm in tiers:
                continue
            gaps.append({"bucket": name, "method": method, "path": norm, "source": src})
    return {
        "routes_total": len(routes),
        "sensitive_total": sum(len(v) for v in covered.values()),
        "by_bucket": {k: sorted(set(v)) for k, v in sorted(covered.items())},
        "tiers_total": len(tiers),
        "gaps": sorted(gaps, key=lambda g: (g["bucket"], g["path"])),
        # b426：路径非字面量的注册点显式上报（不参与判定，但必须可见——
        # 静默跳过会让"采集面缺项"与"本来没有"同形）。
        "skipped": [{"source": src, "offset": off} for src, off in skipped],
    }


def render(rep: dict) -> str:
    lines = []
    lines.append("=" * 74)
    lines.append("敏感写端点反向审计（该登记的都登记了吗）")
    lines.append("=" * 74)
    lines.append(
        "已注册路由 %d 条 / 命中敏感面 %d 条 / 已登记档位 %d 条"
        % (rep["routes_total"], rep["sensitive_total"], rep["tiers_total"])
    )
    for bucket, items in rep["by_bucket"].items():
        lines.append("  [%s] %d 条" % (bucket, len(items)))
    if rep.get("skipped"):
        lines.append(
            "  ! 路径非字面量的注册点 %d 处（无法静态判定，不进判定面）：%s"
            % (
                len(rep["skipped"]),
                ", ".join(sorted({s["source"] for s in rep["skipped"]})),
            )
        )
    if rep["gaps"]:
        lines.append("-" * 74)
        lines.append("缺口（敏感写端点无自有档位，回落全局 `*`）：%d 条" % len(rep["gaps"]))
        for g in rep["gaps"]:
            lines.append("   ✗ %-18s %s %s   (%s)" % (g["bucket"], g["method"], g["path"], g["source"]))
        lines.append("处置：在 src/initialize/rate_limit.rs::SENSITIVE_LIMIT_TIERS 增登记一条")
    else:
        lines.append("  ✅ 敏感写端点全部拥有自有档位")
    return "\n".join(lines)


def selftest() -> int:
    """合成违规必须被报出，干净仓必须无缺口（证明本审计不是虚锁）。"""
    # b204：单一事实源的 F1/F2 双向自检 + 本脚本 F5（MethodFilter）合成正控。
    common_ok = {"v": True}

    def common_check(label: str, cond: bool) -> None:
        print("  %s [sensitive_tiers] %s" % ("OK  " if cond else "FAIL", label))
        if not cond:
            common_ok["v"] = False

    from lib.sensitive_tiers import selftest as tiers_selftest

    tiers_selftest(common_check)

    root = find_root()
    baseline = audit(root)
    tmp = tempfile.mkdtemp(prefix="srs-selftest-")
    try:
        dst = os.path.join(tmp, "stepby-axum")
        os.makedirs(os.path.join(dst, "src", "router"), exist_ok=True)
        os.makedirs(os.path.join(dst, "src", "initialize"), exist_ok=True)
        shutil.copytree(
            os.path.join(root, "src", "router"),
            os.path.join(dst, "src", "router"),
            dirs_exist_ok=True,
        )
        # 采集面的第二条腿：审计变更路由住在 `src/audit/router.rs`
        shutil.copytree(
            os.path.join(root, "src", "audit"),
            os.path.join(dst, "src", "audit"),
            dirs_exist_ok=True,
        )
        io.open(
            os.path.join(dst, "src", "initialize", "rate_limit.rs"),
            "w",
            encoding="utf-8",
        ).write(read(os.path.join(root, "src", "initialize", "rate_limit.rs")))
        # 注入一条合成敏感写路由（爆破类：解锁任意账号）
        synth = os.path.join(dst, "src", "router", "zz_synth_router.rs")
        io.open(synth, "w", encoding="utf-8").write(
            'pub fn synth() {\n'
            '    Router::new()\n'
            '        .route("/zz/synth/unlock/{userName}", delete(h::x))\n'
            "}\n"
        )
        injected = audit(dst)
        hit = [g for g in injected["gaps"] if "zz/synth" in g["path"]]
        os.remove(synth)
        restored = audit(dst)
        ok_synth = len(hit) == 1

        # b200：两种被旧正则漏采的合法写法，各自必须被抓到（否则改回旧正则本自检仍绿）。
        # ① 链式组合——DELETE 藏在 method-routing 链的非首位（get(h).delete(h2)）；
        # ② 全限定名——axum::routing::delete(h)。两条路径与桶匹配都合法，只差"写法形状"。
        synth2 = os.path.join(dst, "src", "router", "zz_synth_forms_router.rs")
        # 路径必须命中一个敏感桶（这里用 `/unlock/` → session-kill），否则即使被采到
        # 也不会进 gaps，断言就成了摆设（b200 变异实证当场抓到第一版写成 lock-chain 不含桶关键词）。
        io.open(synth2, "w", encoding="utf-8").write(
            'pub fn synth_forms() {\n'
            '    Router::new()\n'
            '        .route("/zz/synth/unlock/chain/{id}", get(h::a).delete(h::b))\n'
            '        .route("/zz/synth/unlock/qualified/{id}", axum::routing::delete(h::c))\n'
            "}\n"
        )
        forms_injected = audit(dst)
        chain_hit = [g for g in forms_injected["gaps"] if "zz/synth/unlock/chain" in g["path"]]
        qual_hit = [g for g in forms_injected["gaps"] if "zz/synth/unlock/qualified" in g["path"]]
        os.remove(synth2)
        ok_chain = len(chain_hit) == 1 and chain_hit[0]["method"] == "DELETE"
        ok_qualified = len(qual_hit) == 1 and qual_hit[0]["method"] == "DELETE"

        # b204 F5：`.on(MethodFilter::DELETE, h)` —— axum 合法的枚举写法，方法名大写且后跟 ','，
        # 旧 method_call 正则只认 `method(`，整条漏采 ⇒ 无自有档位的敏感 DELETE 不报 gap。
        synth3 = os.path.join(dst, "src", "router", "zz_synth_methodfilter_router.rs")
        io.open(synth3, "w", encoding="utf-8").write(
            'pub fn synth_mf() {\n'
            '    Router::new()\n'
            '        .route("/zz/synth/unlock/methodfilter/{id}", on(MethodFilter::DELETE, h::d))\n'
            "}\n"
        )
        mf_injected = audit(dst)
        mf_hit = [g for g in mf_injected["gaps"] if "zz/synth/unlock/methodfilter" in g["path"]]
        os.remove(synth3)
        ok_methodfilter = len(mf_hit) == 1 and mf_hit[0]["method"] == "DELETE"

        # b217 P2：PATCH 在 WRITE_METHODS 里，但各桶旧时硬写 ("POST","PUT","DELETE")
        # ⇒ PATCH 敏感写路由过第一关却被每桶拒绝、永远不进 gaps（假绿）。现在桶方法
        # 集合与 WRITE_METHODS 同源，PATCH 写路由必须同样被抓。
        synth4 = os.path.join(dst, "src", "router", "zz_synth_patch_router.rs")
        io.open(synth4, "w", encoding="utf-8").write(
            'pub fn synth_patch() {\n'
            '    Router::new()\n'
            '        .route("/zz/synth/unlock/patch/{id}", patch(h::e))\n'
            "}\n"
        )
        patch_injected = audit(dst)
        patch_hit = [g for g in patch_injected["gaps"] if "zz/synth/unlock/patch" in g["path"]]
        os.remove(synth4)
        ok_patch = len(patch_hit) == 1 and patch_hit[0]["method"] == "PATCH"

        # b426：`.route(` 与路径字面量之间**夹注释**必须仍被采到。本仓为解释 axum 0.8
        # 同位置参数名冲突而把注释写在路径之前（`router/report_dataset_router.rs`、
        # `router/flow_definition_router.rs` 两处真实存在）。旧实现在**原文**上匹配
        # `\s*"`，跨不过注释行 ⇒ 静默 continue ⇒ 采集面缺项，而总量下限照样满足（假绿）。
        synth5 = os.path.join(dst, "src", "router", "zz_synth_comment_router.rs")
        io.open(synth5, "w", encoding="utf-8").write(
            'pub fn synth_comment() {\n'
            '    Router::new()\n'
            '        .route(\n'
            '            // 命名冲突说明（与 report_dataset_router 同形）\n'
            '            "/zz/synth/unlock/commented/{id}",\n'
            '            delete(h::f),\n'
            '        )\n'
            "}\n"
        )
        cm_injected = audit(dst)
        cm_hit = [g for g in cm_injected["gaps"] if "zz/synth/unlock/commented" in g["path"]]
        os.remove(synth5)
        ok_comment = len(cm_hit) == 1 and cm_hit[0]["method"] == "DELETE"

        # 采集面自证：往 **off-router** 的 `src/audit/router.rs` 追加同类写路由，
        # 必须同样被抓到。没有这条，"只扫 src/router 的旧实现"照样通过上面那条合成用例。
        audit_copy = os.path.join(dst, "src", "audit", "router.rs")
        original = read(audit_copy)
        io.open(audit_copy, "w", encoding="utf-8").write(
            original
            + '\n// SYNTH: off-router extraction guard\n'
            + 'async fn zz_synth() {\n'
            + '    Router::new().route("/zz/audit/unlock/{userName}", delete(h::x));\n'
            + "}\n"
        )
        off_injected = audit(dst)
        off_hit = [g for g in off_injected["gaps"] if "zz/audit" in g["path"]]
        io.open(audit_copy, "w", encoding="utf-8").write(original)
        off_restored = audit(dst)
        ok_off = len(off_hit) == 1

        # b246：采集面从两份硬编码文件扩到全 src 后，**任意新目录**里的敏感写路由
        # 都必须被抓。旧实现（只扫 router/ + audit/router.rs）下本夹具永远不可见 ⇒
        # 假绿。用 middleware/ 下一个新文件模拟"未来有人在别处注册路由"。
        os.makedirs(os.path.join(dst, "src", "middleware"), exist_ok=True)
        off_tree = os.path.join(dst, "src", "middleware", "zz_synth_route.rs")
        io.open(off_tree, "w", encoding="utf-8").write(
            'pub fn zz() {\n'
            '    Router::new().route("/zz/middleware/unlock/{id}", delete(h::x));\n'
            '}\n'
            '#[cfg(test)]\n'
            'mod t {\n'
            '    // 测试夹具里的同类路由不得进采集面\n'
            '    fn t() { Router::new().route("/zz/test/unlock/{id}", delete(h::y)); }\n'
            '}\n'
        )
        tree_injected = audit(dst)
        tree_hit = [g for g in tree_injected["gaps"] if "zz/middleware" in g["path"]]
        test_hit = [g for g in tree_injected["gaps"] if "zz/test" in g["path"]]
        os.remove(off_tree)
        ok_tree = len(tree_hit) == 1 and len(test_hit) == 0
        ok_clean = len(off_restored["gaps"]) == len(baseline["gaps"])
        print("合成违规被抓（src/router）: %s (%s)" % (ok_synth, hit[0]["path"] if hit else "无"))
        print("链式写法被抓（get().delete()）: %s" % ok_chain)
        print("全限定名被抓（axum::routing::delete）: %s" % ok_qualified)
        print("F5 MethodFilter 写法被抓（on(MethodFilter::DELETE,h)）: %s" % ok_methodfilter)
        print("b217 PATCH 敏感写路由被抓: %s" % ok_patch)
        print("b426 路径前夹注释的敏感写路由被抓: %s" % ok_comment)
        print(
            "合成违规被抓（src/audit，采集面自证）: %s (%s)"
            % (ok_off, off_hit[0]["path"] if off_hit else "无")
        )
        print(
            "任意新目录敏感写路由被抓 + cfg(test) 夹具不进面（b246 全树采集面）: %s"
            % ok_tree
        )
        print("移除后回归基线: %s" % ok_clean)
        print("真实仓当前缺口数: %d" % len(baseline["gaps"]))
        return (
            0
            if (common_ok["v"] and ok_synth and ok_chain and ok_qualified
                and ok_methodfilter and ok_patch and ok_comment and ok_off and ok_tree and ok_clean)
            else 1
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def find_root() -> str:
    for cand in ("stepby-axum", "../stepby-axum", "."):
        if os.path.isdir(os.path.join(cand, "src", "router")):
            return cand
    raise SystemExit("[sensitive_route_audit] 找不到 stepby-axum/src/router，请在仓根运行或用 --root")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="敏感写端点反向审计")
    ap.add_argument("--root", help="stepby-axum 目录（默认自动定位）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 快照")
    ap.add_argument("--selftest", action="store_true", help="合成违规自检")
    ap.add_argument("--strict", action="store_true", help="存在缺口即退出码 1（默认即 1）")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    root = args.root or find_root()
    # b187 fail-closed（采集面下限）：路由正则产 0 条（--root 指错 / 源码结构改名使
    # parse_routes 失配）时 gaps=[] ⇒ 报告"无缺口"并 EXIT=0——"没扫到"被读成"没有缺口"。
    # 全树实测 390+ 条 .route 注册，下限取 150（正常增删不误触发，塌成 0/个位数必拦）。
    route_count = len(parse_routes(root)[0])
    if route_count < 150:
        print(
            f"[FATAL] 敏感路由采集面只有 {route_count} 条 .route 注册（下限 150）——本轮判据没跑"
            "（--root 指错或路由注册改名），本轮不作数（EXIT=2），不是『无缺口』",
            file=sys.stderr,
        )
        return 2
    rep = audit(root)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(render(rep))
    return 1 if rep["gaps"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
