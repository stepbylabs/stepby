#!/usr/bin/env python
"""OpenAPI 文档出口 × 运行路由表 三段链对账（b426）。

为什么需要这把锁
================

`#[utoipa::path(...)]` 是**文档声明**，`.route(...)` 是**运行事实**，而 `docs.rs` 的
`#[openapi(paths(...))]` 是**文档出口**（只有被它引用的 handler 才真的出现在
`/api-docs/openapi.json`）。三者是三条独立的清单，任何一处漏改都会产出"文档说有、
调用 404"的假端点。

实证（b426）：`DELETE /monitor/cache/clearCacheAll` 因 FLUSHDB 风险从路由表移除、
权限映射同步删除，但 handler 连同 `#[utoipa::path]` 留在原地，且仍在 `docs.rs` 的
paths 列表里——于是 OpenAPI 持续声明一个必 404 的端点，而函数注释写着"已改为返回
403"。路由、注释、文档三处口径互不一致，谁都没在管。

判据（全部 fail-closed）
========================

A. 文档出口引用的每个 handler 必须能找到 `#[utoipa::path]` 声明（找不到 = 出口指向
   了不存在的文档项，`docs.rs` 与代码已漂移）。
B. 每条声明的 `(method, path)` 必须能在运行路由表里找到同方法注册。
C. 运行路由表里每个非豁免 path 必须有文档声明（否则第三方集成看不到真实能力）。
D. 每条 `#[utoipa::path]` 声明必须被 `docs.rs` 的 `paths(...)` 导出（否则注解编译通过、
   却永远不会出现在 `/api-docs/openapi.json`；b660 补上 serve_upload 这一条漏导出）。

豁免表必须**逐条活性校验**（登记了但路由已消失 = 假登记，等同腐化）。

采集面
======

- 运行面：`prod_face.workspace_prod_rust_files`（全 workspace 生产 .rs，测试区已抹）
  + 本文件的 `strip_comments`（注释抹空格、偏移不变）。
- 文档出口：`src/docs.rs` 的 `#[openapi(... paths(...) ...)]` 参数列表。
- 声明：`src/handler/**` 各文件的 `#[utoipa::path(...)]` 块。

`--selftest` 用合成文本双向验证（合规必须绿、三类违规必须红），不读仓。
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.stdio_utf8 import setup_stdio  # noqa: E402
from prod_face import prod_mask, workspace_prod_rust_files  # noqa: E402

setup_stdio()

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AXUM = os.path.join(REPO, "stepby-axum")

BS = chr(92)
VERBS = ("get", "post", "put", "delete", "patch")

# 无文档的合法例外：协议端点（SSO/SCIM/OAuth2/开放 API）、框架端点（health/metrics/
# swagger/静态资源）、WebSocket 与前端 SPA 兜底。这些的"文档"是各自的外部规范，
# 不属本仓 OpenAPI 覆盖面。
#
# **必须分成"精确"与"前缀"两张表**：把 `"/"` 放进前缀表会让 `startswith("/")` 恒真，
# 于是 [C]（运行面端点无文档）一条都不会报——本文件的自检第 7 组就是为抓这个而设的
# （b426 首版实测恒绿，判据形同删除）。
UNDOC_EXEMPT_EXACT: tuple[str, ...] = ("/",)
UNDOC_EXEMPT_PREFIXES: tuple[str, ...] = (
    "/.well-known",
    "/oauth2/",
    "/sso/",
    "/scim/",
    "/open/",
    "/swagger-ui",
    "/api-docs/",
    "/metrics",
    "/health",
    "/ready",
    "/uploads/",
    "/static/",
    "/ws",
    "/common/upload/chunk",
    "/common/download/resource",
)

# b675：全部 AjaxResult<Value> 例外已清零。后续若再出现裸 Value 响应，必须先在
# handler 侧定义具名 ToSchema VO（参考 FlowTaskDetailVo / Webauthn*OptionsVo），
# 不得往本表追加。保留该空表 = 让「例外腐化」判据继续生效（F 判据仍可证伪）。
AJAX_VALUE_ALLOWED: dict[str, str] = {}

# b675：协议规范本身为自由 JSON 的端点（OIDC/OAuth2 发现/令牌/内省/用户信息/登出 与
# SCIM 2.0 资源/列表/请求体）。这些端点的响应/请求形状由 RFC 6749/7515/7662/6750/7643
# 与 RFC 7643/7644 定义，客户端生成器无需也不应把它们收窄成仓库私有 schema。
# 判据 G 要求其余 `body = serde_json::Value` / `request_body = serde_json::Value` 必须先
# 具名化；本表逐条活性校验（登记了但代码已不裸 Value ⇒ 腐化必须删掉）。
BARE_JSON_ALLOWED: dict[str, str] = {
    "crate::handler::sso_handler::discovery": "OIDC 发现文档（RFC 8414 / OIDC Discovery）",
    "crate::handler::sso_handler::jwks": "JWKS 公钥集（RFC 7517）",
    "crate::handler::sso_handler::token": "OAuth2 令牌响应（RFC 6749 §5.1）",
    "crate::handler::sso_handler::introspect": "OAuth2 令牌内省（RFC 7662）",
    "crate::handler::sso_handler::userinfo": "OIDC 用户信息 claims（RFC 6750）",
    "crate::handler::sso_handler::logout": "OIDC RP 发起登出完成响应",
    "crate::handler::scim_handler::list_users": "SCIM 2.0 ListResponse（RFC 7644 §3.4.2）",
    "crate::handler::scim_handler::get_user": "SCIM 2.0 User 资源（RFC 7643 §4.1）",
    "crate::handler::scim_handler::create_user": "SCIM 2.0 创建用户请求/User 资源",
    "crate::handler::scim_handler::put_user": "SCIM 2.0 替换用户请求/User 资源",
    "crate::handler::scim_handler::patch_user": "SCIM 2.0 PatchOp 请求/User 资源（RFC 7644 §3.5.2）",
    "crate::handler::scim_handler::list_groups": "SCIM 2.0 Group ListResponse（RFC 7644 §3.4.2）",
    "crate::handler::scim_handler::get_group": "SCIM 2.0 Group 资源（RFC 7643 §4.2）",
    "crate::handler::scim_handler::create_group": "SCIM 2.0 创建组请求/Group 资源",
    "crate::handler::scim_handler::put_group": "SCIM 2.0 替换组请求/Group 资源",
    "crate::handler::scim_handler::patch_group": "SCIM 2.0 PatchOp 请求/Group 资源（RFC 7644 §3.5.2）",
}

# 返回 axum::response::Response（需附加 Cache-Control / Set-Cookie / 302 等响应头）但
# OpenAPI 仍以 AjaxResult<T> 描述 JSON 响应体的合法包装。非该清单内的 AjaxResult 注解
# 必须对应 `Result<AjaxResult<T>, AppError>` 返回类型。
RESPONSE_WRAPPER_ALLOWED: dict[str, str] = {
    "crate::handler::flow_handler::pending_count": "附加 Cache-Control: no-store 响应头",
    "crate::handler::sys_oauth_handler::bind_oauth": "成功后需清除 handoff Cookie",
    "crate::handler::sys_oauth_handler::begin_oauth": "发起授权需附带 state 绑定 HttpOnly Cookie",
}


# ----------------------------------------------------------------------------
# 文本工具
# ----------------------------------------------------------------------------
def strip_comments(src: str) -> str:
    """把 `//` 与 `/* */` 注释替换成空格（**保持偏移与行号不变**）。

    与 link-audit.mjs 的 blankComments 同语义：`.route(` 与路径字面量之间夹注释是
    本仓的合法排版（axum 0.8 参数命名冲突的说明就写在那里），只认"紧邻"的实现会
    静默漏采（b426 实证：`export_gate` 的测试、`sensitive_route_audit.py`、
    `realtime_probe.py` 三处都栽在这一形态上）。
    """
    out = []
    i, n = 0, len(src)
    in_str = False
    while i < n:
        c = src[i]
        if in_str:
            out.append(c)
            if c == BS and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            out.append(" ")
            out.append(" ")
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            if i + 1 < n:
                out.append(" ")
                out.append(" ")
                i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def match_paren(text: str, open_idx: int) -> int:
    """`text[open_idx] == '('`，返回配对右括号下标（跳过字符串），失败 -1。"""
    depth = 0
    i = open_idx
    in_str = False
    while i < len(text):
        c = text[i]
        if in_str:
            if c == BS:
                i += 2
                continue
            if c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    return -1


def norm_path(p: str) -> str:
    p = p.split("?")[0]
    p = re.sub(r"\{[^}]*\}", "*", p)
    p = re.sub(r"//+", "/", p)
    return p.rstrip("/") or "/"


def verbs_in(expr: str) -> set[str]:
    return {
        v for v in VERBS if re.search(rf"(?:^|[^A-Za-z0-9_]){v}\s*\(", expr)
    }


# ----------------------------------------------------------------------------
# 运行路由表
# ----------------------------------------------------------------------------
def literal_flags(code: str) -> bytearray:
    """标记"处于字符串字面量内部"的偏移。

    必要性：本仓多处把 `.route("…")` 当**判据 needle** 写成字符串常量
    （`common/egress_audit.rs`、`prod_scan.rs` 的注释与夹具），不清掉就会把
    "别人写的代码文本"当成路由注册，凭空多出端点。
    """
    flags = bytearray(len(code))
    i, n = 0, len(code)
    while i < n:
        if code[i] == '"':
            j = i + 1
            while j < n:
                if code[j] == BS:
                    j += 2
                    continue
                if code[j] == '"':
                    break
                j += 1
            for k in range(i, min(j + 1, n)):
                flags[k] = 1
            i = j + 1
            continue
        i += 1
    return flags


def parse_routes(texts: dict[str, str]) -> tuple[dict[str, set[str]], list[str]]:
    """`{norm_path: {methods}}` + 无法静态判定的注册点说明。

    方法通过**同文件 `let ident = <初值>;` 绑定**传入的形态（`auth_router` 的
    `login_method`）必须回溯，否则 `/login` 会被记成"无方法"或被默认成 GET。
    """
    routes: dict[str, set[str]] = {}
    skipped: list[str] = []
    for rel, raw in texts.items():
        code = strip_comments(raw)
        flags = literal_flags(code)
        search_from = 0
        while True:
            pos = code.find(".route", search_from)
            if pos < 0:
                break
            search_from = pos + 1
            if flags[pos]:
                continue  # 字符串里的判据 needle，不是注册
            m = re.match(r"\.route\s*\(", code[pos:])
            if not m:
                continue
            open_idx = pos + m.end() - 1
            close = match_paren(code, open_idx)
            if close < 0:
                skipped.append(f"{rel}: 括号失配")
                continue
            body = code[open_idx + 1: close]
            # 空实参是名为 route 的方法调用（`kind.route()` / `self.route()`），不是注册。
            if not body.strip():
                continue
            pm = re.match(r'\s*"((?:[^"\\]|\\.)*)"', body)
            if not pm:
                skipped.append(f"{rel}: 路径非字面量")
                continue
            path = pm.group(1)
            rest = body[pm.end():].lstrip()
            if rest.startswith(","):
                rest = rest[1:]
            verbs = verbs_in(rest)
            if not verbs:
                ident = re.fullmatch(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*", rest)
                if ident:
                    init = let_initializer(code, ident.group(1))
                    if init:
                        verbs = verbs_in(init)
            if not verbs:
                skipped.append(f"{rel}: {path} 方法非字面量")
                # 路径仍登记（方法集为空 ⇒ 只校验存在性，不校验方法）
                routes.setdefault(norm_path(path), set())
                continue
            routes.setdefault(norm_path(path), set()).update(verbs)
    return routes, skipped


def let_initializer(code: str, ident: str) -> str | None:
    m = re.search(rf"\blet\s+(?:mut\s+)?{re.escape(ident)}\s*=[^=>]", code)
    if not m:
        return None
    start = m.end() - 1
    depth = 0
    i = start
    while i < len(code):
        c = code[i]
        if c == '"':
            j = i + 1
            while j < len(code):
                if code[j] == BS:
                    j += 2
                    continue
                if code[j] == '"':
                    break
                j += 1
            i = j + 1
            continue
        if c in "({[":
            depth += 1
        elif c in ")}]":
            if depth == 0:
                break
            depth -= 1
        elif c == ";" and depth == 0:
            break
        i += 1
    return code[start:i]


# ----------------------------------------------------------------------------
# 文档出口与声明
# ----------------------------------------------------------------------------
def parse_openapi_exports(docs_text: str) -> list[tuple[str, str]]:
    """从 `#[openapi(... paths(...) ...)]` 取 `(模块路径, 函数名)` 列表。"""
    code = strip_comments(docs_text)
    idx = code.find("#[openapi")
    if idx < 0:
        return []
    open_idx = code.find("(", idx)
    close = match_paren(code, open_idx)
    if close < 0:
        return []
    block = code[open_idx + 1: close]
    # 定位 paths( ... ) 子块（同一层括号）
    pidx = block.find("paths")
    if pidx < 0:
        return []
    popen = block.find("(", pidx)
    pclose = match_paren(block, popen)
    if pclose < 0:
        return []
    inner = block[popen + 1: pclose]
    out = []
    for m in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*(?:::[A-Za-z_][A-Za-z0-9_]*)+)", inner):
        parts = m.group(1).split("::")
        if len(parts) >= 2:
            out.append(("::".join(parts[:-1]), parts[-1]))
    return out


def parse_annotations(texts: dict[str, str]) -> dict[tuple[str, str], tuple[str, str]]:
    """`{(模块路径, 函数名): (method, path)}`。

    模块路径由文件相对路径派生：`src/handler/x.rs` → `crate::handler::x`；
    `src/handler/x/mod.rs` → `crate::handler::x`。只处理 crate 内相对引用。
    """
    anns: dict[tuple[str, str], tuple[str, str]] = {}
    for rel, raw in texts.items():
        code = strip_comments(raw)
        module = module_of(rel)
        if module is None:
            continue
        for m in re.finditer(r"#\[utoipa::path\s*\(", code):
            open_idx = m.end() - 1
            close = match_paren(code, open_idx)
            if close < 0:
                continue
            block = code[open_idx + 1: close]
            pm = re.search(r'\bpath\s*=\s*"([^"]+)"', block)
            if not pm:
                continue
            path = pm.group(1)
            # 方法：块首的裸 verb，或 `method = get`
            head = block[: pm.start()]
            method = None
            hm = re.search(r"^\s*(get|post|put|delete|patch)\s*,", head)
            if hm:
                method = hm.group(1)
            else:
                mm = re.search(r"\bmethod\s*=\s*(get|post|put|delete|patch)\b", block)
                if mm:
                    method = mm.group(1)
            if not method:
                continue
            # 函数名：注解块之后最近的 `fn`
            after = code[close:]
            fm = re.search(r"\bfn\s+([A-Za-z_][A-Za-z0-9_]*)", after)
            if not fm:
                continue
            anns[(module, fm.group(1))] = (method, path)
    return anns


def _match_angle(text: str, open_idx: int) -> int:
    """`text[open_idx] == '<'`，返回配对 `>` 下标（跳过字符串），失败 -1。"""
    depth = 0
    i = open_idx
    in_str = False
    while i < len(text):
        c = text[i]
        if in_str:
            if c == BS:
                i += 2
                continue
            if c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "<":
                depth += 1
            elif c == ">":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    return -1


def canon_contract_type(s: str) -> str:
    """把响应类型规范化为可比较形态：去空白，限定路径折叠为末段类型名。"""
    s = re.sub(r"\s+", "", s)
    return re.sub(
        r"(?:\b[A-Za-z_][A-Za-z0-9_]*::)+([A-Z][A-Za-z0-9_]*)", r"\1", s
    )


def _extract_ajax_generic(text: str) -> list[str]:
    """提取文本中全部 `AjaxResult<...>` 的泛型实参（支持嵌套尖括号）。"""
    out: list[str] = []
    for m in re.finditer(r"AjaxResult\s*<", text):
        open_idx = m.end() - 1
        close = _match_angle(text, open_idx)
        if close < 0:
            continue
        out.append(text[open_idx + 1: close].strip())
    return out


def _fn_signature(code: str, close_idx: int) -> tuple[str | None, str]:
    """注解块结束位置之后最近函数的 `(函数名, 返回类型文本)`。"""
    after = code[close_idx + 1:]
    fm = re.search(r"\bfn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", after)
    if not fm:
        return None, ""
    pclose = match_paren(after, fm.end() - 1)
    if pclose < 0:
        return fm.group(1), ""
    rest = after[pclose + 1:]
    arrow = rest.find("->")
    if arrow < 0:
        return fm.group(1), ""
    i = arrow + 2
    depth = 0
    buf: list[str] = []
    while i < len(rest):
        c = rest[i]
        if c in "([<":
            depth += 1
        elif c in ")]>":
            depth = max(0, depth - 1)
        elif c == "{" and depth == 0:
            break
        buf.append(c)
        i += 1
    return fm.group(1), "".join(buf).strip()


def _parse_ajax_body_in_annotation(block: str) -> list[str]:
    """取注解里 `body = AjaxResult<...>` 的泛型实参列表（按出现顺序）。"""
    out: list[str] = []
    for m in re.finditer(r"\bbody\s*=\s*AjaxResult\s*<", block):
        open_idx = m.end() - 1
        close = _match_angle(block, open_idx)
        if close < 0:
            continue
        out.append(block[open_idx + 1: close].strip())
    return out


def _parse_bare_json_in_annotation(block: str) -> list[str]:
    """b675：取注解里直接写成 `body = Value` / `request_body = Value`（非 AjaxResult 包裹）的裸 JSON。

    返回原样类型文本列表；AjaxResult<Value> 由 F 判据负责，不在 G 重复登记。
    """
    out: list[str] = []
    for m in re.finditer(r"\bbody\s*=\s*(?!AjaxResult\b)([A-Za-z_][A-Za-z0-9_:<> ]*)", block):
        out.append(m.group(1).strip())
    for m in re.finditer(r"\brequest_body\s*=\s*([A-Za-z_][A-Za-z0-9_:<> ]*)", block):
        out.append(m.group(1).strip())
    return out


def module_of(rel: str) -> str | None:
    rel = rel.replace("\\", "/")
    if not rel.startswith("src/") or not rel.endswith(".rs"):
        return None
    body = rel[len("src/"): -len(".rs")]
    parts = body.split("/")
    if parts[-1] in ("mod", "lib", "main"):
        parts = parts[:-1]
    if not parts:
        return None
    return "crate::" + "::".join(parts)


# ----------------------------------------------------------------------------
# 判据
# ----------------------------------------------------------------------------
def parse_response_contracts(texts: dict[str, str]) -> list[dict]:
    """每条 `#[utoipa::path]` 的响应契约：模块/函数/注解 AjaxResult 实参/返回类型。

    返回列表每项：
      key           `crate::handler::x::fn`
      bodies        注解中 `body = AjaxResult<...>` 的泛型实参列表（原样）
      annot_block   注解块原文（已去注释）
      return_type   handler 返回类型文本（去注释）
    """
    contracts: list[dict] = []
    for rel, raw in texts.items():
        code = strip_comments(raw)
        module = module_of(rel)
        if module is None:
            continue
        for m in re.finditer(r"#\[utoipa::path\s*\(", code):
            open_idx = m.end() - 1
            close = match_paren(code, open_idx)
            if close < 0:
                continue
            block = code[open_idx + 1: close]
            fn, ret = _fn_signature(code, close)
            if not fn:
                continue
            contracts.append(
                {
                    "key": f"{module}::{fn}",
                    "bodies": _parse_ajax_body_in_annotation(block),
                    "bare_json": _parse_bare_json_in_annotation(block),
                    "annot_block": block,
                    "return_type": ret,
                }
            )
    return contracts


def audit(docs_text: str, handler_texts: dict[str, str], route_texts: dict[str, str], exempt_undoc: tuple[str, ...] = UNDOC_EXEMPT_PREFIXES,
          value_allowed: dict[str, str] | None = None, wrappers_allowed: dict[str, str] | None = None,
          bare_json_allowed: dict[str, str] | None = None) -> dict:
    routes, skipped = parse_routes(route_texts)
    anns = parse_annotations(handler_texts)
    exports = parse_openapi_exports(docs_text)
    contracts = parse_response_contracts(handler_texts)
    value_allowed = AJAX_VALUE_ALLOWED if value_allowed is None else value_allowed
    wrappers_allowed = RESPONSE_WRAPPER_ALLOWED if wrappers_allowed is None else wrappers_allowed
    bare_json_allowed = BARE_JSON_ALLOWED if bare_json_allowed is None else bare_json_allowed

    problems: list[str] = []
    documented: set[str] = set()

    # A. 出口必须能落到声明
    for module, func in exports:
        key = (module, func)
        if key not in anns:
            problems.append(
                f"[A] 文档出口引用了没有 `#[utoipa::path]` 声明的 handler：{module}::{func}"
            )
            continue
        method, path = anns[key]
        np = norm_path(path)
        documented.add(np)
        # B. 声明必须存在于运行路由表
        if np not in routes:
            problems.append(
                f"[B] 文档声明 `{method.upper()} {path}`（{module}::{func}）在运行路由表里不存在"
            )
            continue
        methods = routes[np]
        if methods and method not in methods:
            problems.append(
                f"[B] 文档声明 `{method.upper()} {path}`，运行面只有 {sorted(methods)}（{module}::{func}）"
            )

    # C. 运行面非豁免 path 必须有文档
    undoc = []
    for np in sorted(routes):
        if np in documented:
            continue
        if np in UNDOC_EXEMPT_EXACT:
            continue
        if any(np.startswith(p) for p in exempt_undoc):
            continue
        undoc.append((np, sorted(routes[np])))
    for np, ms in undoc:
        problems.append(f"[C] 运行面端点无 OpenAPI 文档：{','.join(ms) or '?'} {np}")

    # D. 已注解的 handler 必须被 docs.rs 导出；否则注解编译通过但永远不出现在
    # /api-docs/openapi.json（b660 实测 480 条声明中 serve_upload 一条漏导出）。
    # 有了 D，A/B 才构成闭环：注解存在 ⇔ 被导出 ⇔ 路由真实存在。
    exported_keys = set(exports)
    for module, func in sorted(anns):
        if (module, func) not in exported_keys:
            problems.append(
                f"[D] `#[utoipa::path]` 声明的 handler 未加入 docs.rs 出口：{module}::{func}"
            )

    # E/F. 响应契约：注解的 AjaxResult<T> 必须与 handler 返回类型一致；禁止裸
    # Value 响应与 AjaxResult<()>（utoipa path 宏遇到 Tuple 会直接 panic）。
    seen_value_allowed: set[str] = set()
    seen_wrappers: set[str] = set()
    value_bad = {"Value", "serde_json::Value"}
    for c in contracts:
        key = c["key"]
        block = c["annot_block"]
        ret = c["return_type"]
        if re.search(r"body\s*=\s*AjaxResult\s*<\s*(?:\(\s*\))?\s*>", block):
            problems.append(f"[F] 注解使用了 AjaxResult<()>（utoipa path 宏会 panic）：{key}")
        bodies = c["bodies"]
        if not bodies:
            continue
        ret_canon = canon_contract_type(ret)
        rm = re.match(r"^Result<AjaxResult<(.*)>,\s*[^<>]+>$", ret_canon)
        direct = re.match(r"^AjaxResult<(.*)>$", ret_canon)
        if rm:
            ret_inner = rm.group(1)
        elif direct:
            ret_inner = direct.group(1)
        elif key in wrappers_allowed:
            seen_wrappers.add(key)
            ret_inner = None
        else:
            problems.append(
                f"[E] 注解声明 AjaxResult 响应但 handler 返回类型不是 Result<AjaxResult<...>, ...>：{key} -> {ret or '?'}"
            )
            continue
        for body in bodies:
            bcanon = canon_contract_type(body)
            if bcanon in value_bad or bcanon == "Value":
                if key not in value_allowed:
                    problems.append(f"[F] 禁止 AjaxResult 裸 Value 响应（须具名 ToSchema VO）：{key} body=AjaxResult<{body}>")
                else:
                    seen_value_allowed.add(key)
                continue
            if bcanon in ("", "()"):
                problems.append(f"[F] 注解使用了 AjaxResult<()>（utoipa path 宏会 panic）：{key}")
                continue
            if ret_inner is not None and bcanon != canon_contract_type(ret_inner):
                problems.append(
                    f"[E] 响应 schema 注解与 handler 返回类型不一致：{key} 注解 AjaxResult<{body}> ≠ 返回 AjaxResult<{ret_inner}>"
                )
    stale_allowed = sorted(set(value_allowed) - seen_value_allowed)
    for key in stale_allowed:
        problems.append(f"[F] AjaxResult<Value> 例外已腐化（代码已不再使用裸 Value）：{key}")
    stale_wrappers = sorted(set(wrappers_allowed) - seen_wrappers)
    for key in stale_wrappers:
        problems.append(f"[E] Response 包装例外已腐化（handler 已不再返回 Response 或已无 AjaxResult 注解）：{key}")

    # G. 禁止新增裸 Value 响应/请求体（b675）：除协议自由 JSON 白名单（OIDC/SCIM）外，
    # 其余 `body = Value` / `request_body = Value` 必须定义为具名 ToSchema VO/DTO。
    seen_bare: set[str] = set()
    for c in contracts:
        bare = [b for b in c["bare_json"] if canon_contract_type(b) == "Value"]
        if not bare:
            continue
        key = c["key"]
        if key not in bare_json_allowed:
            problems.append(
                f"[G] 禁止裸 Value 响应/请求体（须具名 ToSchema；协议端点走白名单）：{key} -> {bare}"
            )
        else:
            seen_bare.add(key)
    stale_bare = sorted(set(bare_json_allowed) - seen_bare)
    for key in stale_bare:
        problems.append(f"[G] 裸 JSON 协议例外已腐化（代码已不裸 Value）：{key}")

    return {
        "routes": routes,
        "annotations": anns,
        "exports": exports,
        "contracts": contracts,
        "documented": documented,
        "undoc": undoc,
        "skipped": skipped,
        "problems": problems,
    }


# ----------------------------------------------------------------------------
# 仓内运行
# ----------------------------------------------------------------------------
def load_repo() -> tuple[str, dict[str, str], dict[str, str]]:
    docs_path = os.path.join(AXUM, "src", "docs.rs")
    with io.open(docs_path, encoding="utf-8") as fh:
        docs_text = fh.read()
    handler_texts: dict[str, str] = {}
    route_texts: dict[str, str] = {}
    files = workspace_prod_rust_files(__import__("pathlib").Path(AXUM))
    if not files:
        raise SystemExit("[openapi_route_audit] 生产面为空 —— 扫描器走偏，不得据此判通过")
    for rel, path_obj in files:
        with io.open(path_obj, encoding="utf-8") as fh:
            raw = fh.read()
        text = prod_mask(raw)
        route_texts[rel] = text
    # `#[utoipa::path]` 声明不限于 `src/handler/`：`src/audit/handler.rs` 也挂文档出口
    # （b426 实测：只扫 handler/ 会让 `crate::audit::handler::*` 三个被误报成 [A] 幽灵）。
    # 交给 `parse_annotations` 按 `module_of()` 自行过滤非 crate 内路径。
    handler_texts = route_texts
    return docs_text, handler_texts, route_texts


def run_gate(update_baseline: bool = False) -> int:
    docs_text, handler_texts, route_texts = load_repo()
    res = audit(docs_text, handler_texts, route_texts)
    print("=" * 74)
    print("OpenAPI 文档出口 × 运行路由表 三段链对账（b426）")
    print("=" * 74)
    print(
        f"文档出口 {len(res['exports'])} 项 / 声明 {len(res['annotations'])} 条 / "
        f"响应契约 {len(res['contracts'])} 条 / 运行面 path {len(res['routes'])} 条"
    )
    if res["skipped"]:
        print(f"无法静态判定的注册点 {len(res['skipped'])} 处（方法集未校验，路径仍进面）：")
        for s in res["skipped"][:10]:
            print(f"  - {s}")

    hard = [
        p
        for p in res["problems"]
        if p.startswith("[A]")
        or p.startswith("[B]")
        or p.startswith("[D]")
        or p.startswith("[E]")
        or p.startswith("[F]")
    ]
    soft = res["undoc"]

    if update_baseline:
        os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
        payload = {
            "_doc": "运行面有路由但缺 OpenAPI 文档的基线（b426 建立；b660 清零后为空）。只许缩小：新增未文档化端点必须补文档，不得往本表追加。",
            "undoc": sorted(np for np, _ in soft),
        }
        with io.open(BASELINE, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(__import__("json").dumps(payload, ensure_ascii=False, indent=2) + "\n")
        print(f"\n已写入基线 {len(soft)} 条 -> {os.path.relpath(BASELINE, REPO)}")
        return 0

    baseline = _load_baseline()
    known = {np for np, _ in soft} & baseline
    new = [(np, ms) for np, ms in soft if np not in baseline]
    stale = sorted(baseline - {np for np, _ in soft})

    if hard:
        print(f"\n✗ {len(hard)} 项硬缺陷（文档声明与运行面不一致）：")
        for p in hard:
            print(f"  {p}")
    if new:
        print(f"\n✗ 新增 {len(new)} 个无文档端点（基线外，必须补 utoipa 声明）：")
        for np, ms in new:
            print(f"  {','.join(ms) or '?'} {np}")
    if stale:
        print(f"\n! 基线里 {len(stale)} 条已消失（补了文档或删了路由）⇒ 请 --update-baseline 缩减：")
        for np in stale[:10]:
            print(f"  {np}")
    print(f"\n基线内无文档端点 {len(known)} 条（历史欠账，不阻塞）")

    if hard or new:
        return 1
    print("✅ 文档声明与运行路由表一致（无文档基线未扩大）")
    return 0


def _load_baseline() -> set[str]:
    import json
    if not os.path.exists(BASELINE):
        return set()
    with io.open(BASELINE, encoding="utf-8") as fh:
        data = json.load(fh)
    return set(data.get("undoc") or [])


BASELINE = os.path.join(REPO, "docs", "optimization", "openapi-undoc-baseline.json")


# ----------------------------------------------------------------------------
# 自检
# ----------------------------------------------------------------------------
SELFTEST_DOCS = """\
#[derive(OpenApi)]
#[openapi(
    info(title = "T", version = "1"),
    paths(
        crate::handler::a::ok_handler,
        crate::handler::a::ghost_handler,
    )
)]
pub struct Api;
"""

SELFTEST_HANDLER_OK = """\
#[utoipa::path(get, path = "/a/ok", responses((status = 200, description = "ok")), tag = "a")]
pub async fn ok_handler() {}

// b426：注释里写 `.route("/fake", get(x))` 与 `#[utoipa::path(get, path = "/nope")]`
// 都不得被采进面——采集器必须先抹注释。
pub async fn unexported() {}
"""

SELFTEST_ROUTES = """\
pub fn r() -> Router {
    let login_method = get(a::spa).post(a::v);

    Router::new()
        .route("/a/ok", get(a::ok))
        // 夹注释的合法排版：路径前的说明注释不得让注册点漏采
        .route(
            // 命名冲突说明
            "/a/commented",
            post(a::c),
        )
        .route("/a/var", login_method)
        .route("/a/other", put(a::o))
}
"""


def _selftest() -> int:
    def selftest_audit(docs: str, handlers: dict[str, str], routes: dict[str, str], **kw) -> dict:
        kw.setdefault("value_allowed", {})
        kw.setdefault("wrappers_allowed", {})
        kw.setdefault("bare_json_allowed", {})
        return audit(docs, handlers, routes, **kw)

    fails = []

    # 1. 合规仓：出口/声明/路由一致 ⇒ 无问题
    routes = {"src/router/r.rs": SELFTEST_ROUTES}
    anns_ok = """\
#[utoipa::path(get, path = "/a/ok")]
pub async fn ok_handler() {}
#[utoipa::path(post, path = "/a/commented")]
pub async fn c() {}
#[utoipa::path(put, path = "/a/other")]
pub async fn o() {}
#[utoipa::path(post, path = "/a/var")]
pub async fn v() {}
"""
    docs_ok = """\
#[openapi(paths(
    crate::handler::a::ok_handler,
    crate::handler::a::c,
    crate::handler::a::o,
    crate::handler::a::v,
))]
pub struct Api;
"""
    res = selftest_audit(docs_ok, {"src/handler/a.rs": anns_ok}, routes)
    if res["problems"]:
        fails.append(f"合规样例误红：{res['problems']}")

    # 2. 夹注释的注册点必须被采到（不是"跳过"，是"算进面"）
    if "/a/commented" not in res["routes"]:
        fails.append("夹注释的 .route() 未被采集（注释盲区复发）")
    elif "post" not in res["routes"]["/a/commented"]:
        fails.append(f"夹注释的 .route() 方法采集错：{res['routes'].get('/a/commented')}")

    # 3. 方法变量回溯：/a/var 必须拿到 let 绑定里的 get+post，而不是默认值
    if res["routes"].get("/a/var") != {"get", "post"}:
        fails.append(f"方法变量未回溯：/a/var -> {res['routes'].get('/a/var')}")

    # 4. 出口指向不存在的声明 ⇒ [A]
    res_a = selftest_audit(SELFTEST_DOCS, {"src/handler/a.rs": SELFTEST_HANDLER_OK}, routes)
    if not any(p.startswith("[A]") and "ghost_handler" in p for p in res_a["problems"]):
        fails.append(f"出口幽灵 handler 未报 [A]：{res_a['problems']}")

    # 5. 声明但运行面无 ⇒ [B]
    docs_b = """\
#[openapi(paths(crate::handler::a::gone))]
pub struct Api;
"""
    ann_b = """\
#[utoipa::path(delete, path = "/monitor/cache/clearCacheAll")]
pub async fn gone() {}
"""
    res_b = selftest_audit(docs_b, {"src/handler/a.rs": ann_b}, routes)
    if not any(p.startswith("[B]") and "clearCacheAll" in p for p in res_b["problems"]):
        fails.append(f"声明但无路由未报 [B]：{res_b['problems']}")

    # 6. 方法不符 ⇒ [B]
    docs_m = """\
#[openapi(paths(crate::handler::a::c))]
pub struct Api;
"""
    ann_m = """\
#[utoipa::path(get, path = "/a/commented")]
pub async fn c() {}
"""
    res_m = selftest_audit(docs_m, {"src/handler/a.rs": ann_m}, routes)
    if not any("只有" in p and "[B]" in p for p in res_m["problems"]):
        fails.append(f"方法不符未报 [B]：{res_m['problems']}")

    # 7. 运行面有、文档无（非豁免）⇒ [C]
    docs_c = """\
#[openapi(paths(crate::handler::a::ok_handler))]
pub struct Api;
"""
    res_c = selftest_audit(docs_c, {"src/handler/a.rs": SELFTEST_HANDLER_OK}, routes)
    if not any(p.startswith("[C]") and "/a/other" in p for p in res_c["problems"]):
        fails.append(f"无文档端点未报 [C]：{res_c['problems']}")

    # 8. 注释里的 utoipa 声明与 .route 不得进面
    ann_note = """\
// #[utoipa::path(get, path = "/ghost/in/comment")]
// .route("/ghost/route", get(x))
#[utoipa::path(get, path = "/a/ok")]
pub async fn ok_handler() {}
"""
    docs_note = """\
#[openapi(paths(crate::handler::a::ok_handler))]
pub struct Api;
"""
    res_n = selftest_audit(docs_note, {"src/handler/a.rs": ann_note}, {})
    if any("ghost" in p for p in res_n["problems"]):
        fails.append(f"注释里的声明进面（假端点）：{res_n['problems']}")

    # 9. 豁免前缀生效（/sso/* 无文档不报 [C]）
    routes_sso = {"src/router/r.rs": 'Router::new().route("/sso/token", post(h))'}
    res_s = selftest_audit("#[openapi(paths())]\npub struct Api;", {}, routes_sso)
    if any(p.startswith("[C]") for p in res_s["problems"]):
        fails.append(f"豁免前缀失效：{res_s['problems']}")

    # 10. 已注解但未加入 docs.rs 出口 ⇒ [D]（b660 新增闭环：注解存在 ≠ 文档出口）
    docs_d = """\
#[openapi(paths(crate::handler::a::ok_handler))]
pub struct Api;
"""
    res_d = selftest_audit(docs_d, {"src/handler/a.rs": anns_ok}, routes)
    if not any(p.startswith("[D]") and "c" in p for p in res_d["problems"]):
        fails.append(f"注解未导出未报 [D]：{res_d['problems']}")

    # 11. 响应 schema 注解必须与 handler 返回类型一致（b665 E）
    routes_e = {"src/router/r.rs": 'Router::new().route("/a/e", get(h))'}
    docs_e = "#[openapi(paths(crate::handler::a::h))]\npub struct Api;"
    ann_e_bad = """\
#[utoipa::path(get, path = "/a/e", responses((status = 200, body = AjaxResult<Bar>)))]
pub async fn h() -> Result<AjaxResult<crate::x::Foo>, AppError> {}
"""
    res_e = selftest_audit(docs_e, {"src/handler/a.rs": ann_e_bad}, routes_e)
    if not any(p.startswith("[E]") and "不一致" in p for p in res_e["problems"]):
        fails.append(f"响应 schema 与返回类型不一致未报 [E]：{res_e['problems']}")
    ann_e_ok = """\
#[utoipa::path(get, path = "/a/e", responses((status = 200, body = AjaxResult<Foo>)))]
pub async fn h() -> Result<AjaxResult<crate::x::Foo>, AppError> {}
"""
    res_e_ok = selftest_audit(docs_e, {"src/handler/a.rs": ann_e_ok}, routes_e)
    if any(p.startswith("[E]") for p in res_e_ok["problems"]):
        fails.append(f"响应 schema 一致的合规样例误报 [E]：{res_e_ok['problems']}")

    # 12. 禁止裸 Value 响应与 AjaxResult<()>（b665 F）
    ann_val = """\
#[utoipa::path(get, path = "/a/e", responses((status = 200, body = AjaxResult<serde_json::Value>)))]
pub async fn h() -> Result<AjaxResult<Value>, AppError> {}
"""
    res_f = selftest_audit(docs_e, {"src/handler/a.rs": ann_val}, routes_e)
    if not any(p.startswith("[F]") and "裸 Value" in p for p in res_f["problems"]):
        fails.append(f"裸 Value 响应未报 [F]：{res_f['problems']}")
    res_f_ok = selftest_audit(
        docs_e,
        {"src/handler/a.rs": ann_val.replace("handler::a", "handler::a")},
        routes_e,
        value_allowed={"crate::handler::a::h": "协议自由 JSON"},
    )
    if any(p.startswith("[F]") for p in res_f_ok["problems"]):
        fails.append(f"已登记 Value 例外误报 [F]：{res_f_ok['problems']}")
    ann_unit = """\
#[utoipa::path(get, path = "/a/e", responses((status = 200, body = AjaxResult<()>)))]
pub async fn h() -> Result<AjaxResult<NoData>, AppError> {}
"""
    res_unit = selftest_audit(docs_e, {"src/handler/a.rs": ann_unit}, routes_e)
    if not any(p.startswith("[F]") and "AjaxResult<()>" in p for p in res_unit["problems"]):
        fails.append(f"AjaxResult<()> 未报 [F]：{res_unit['problems']}")
    ann_stale = ann_e_ok
    res_stale = selftest_audit(
        docs_e,
        {"src/handler/a.rs": ann_stale},
        routes_e,
        value_allowed={"crate::handler::a::h": "协议自由 JSON"},
    )
    if not any(p.startswith("[F]") and "腐化" in p for p in res_stale["problems"]):
        fails.append(f"已失效 Value 例外未报复核 [F]：{res_stale['problems']}")

    # 13. 禁止新增裸 Value 响应/请求体（b675 G）
    ann_g = """\
#[utoipa::path(get, path = "/a/e", responses((status = 200, body = serde_json::Value)))]
pub async fn h() -> Response {}
"""
    res_g = selftest_audit(docs_e, {"src/handler/a.rs": ann_g}, routes_e)
    if not any(p.startswith("[G]") and "裸 Value" in p for p in res_g["problems"]):
        fails.append(f"未登记裸 Value 响应未报 [G]：{res_g['problems']}")
    res_g_ok = selftest_audit(
        docs_e,
        {"src/handler/a.rs": ann_g},
        routes_e,
        bare_json_allowed={"crate::handler::a::h": "协议自由 JSON"},
    )
    if any(p.startswith("[G]") for p in res_g_ok["problems"]):
        fails.append(f"已登记协议裸 JSON 误报 [G]：{res_g_ok['problems']}")
    res_g_stale = selftest_audit(
        docs_e,
        {"src/handler/a.rs": ann_e_ok},
        routes_e,
        bare_json_allowed={"crate::handler::a::h": "协议自由 JSON"},
    )
    if not any(p.startswith("[G]") and "腐化" in p for p in res_g_stale["problems"]):
        fails.append(f"已失效裸 JSON 例外未报复核 [G]：{res_g_stale['problems']}")
    ann_g_req = """\
#[utoipa::path(post, path = "/a/e", request_body = serde_json::Value, responses((status = 200, body = AjaxResult<Foo>)))]
pub async fn h() -> Result<AjaxResult<crate::x::Foo>, AppError> {}
"""
    routes_g_req = {"src/router/r.rs": 'Router::new().route("/a/e", post(h))'}
    res_g_req = selftest_audit(docs_e, {"src/handler/a.rs": ann_g_req}, routes_g_req)
    if not any(p.startswith("[G]") and "裸 Value" in p for p in res_g_req["problems"]):
        fails.append(f"未登记裸 Value 请求体未报 [G]：{res_g_req['problems']}")

    if fails:
        print("SELFTEST FAILED")
        for f in fails:
            print("  ✗", f)
        return 1
    print(
        f"SELFTEST OK（{17} 组判据：合规绿 / 夹注释采集 / 方法回溯 / A / B×2 / C / "
        "注释假阳 / 豁免 / D / E×2 / F×3 / G×4）"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--update-baseline", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    return run_gate(update_baseline=args.update_baseline)


if __name__ == "__main__":
    raise SystemExit(main())
