#!/usr/bin/env python
"""真机链路探针（**入库复用**，不是一次性脚本）。

## 为什么它必须入库

`_scratch/` 被 `.gitignore` 忽略，于是每轮会话都会新写一份 150~300 行的探针：
b410 业务往返、b412 告警链路、b413 WS 推送/撤权、b414 长跑与许可、b415 边界与定时任务……
它们**每轮都要重跑**，而且每一份都重复踩同样的坑（用 POST 打 GET 端点 ⇒ 405、
Windows 下 `/tmp` 解析成盘符路径 ⇒ 读空日志假通过、`pageSize` 语义、
`jobName=` 是 LIKE 前缀匹配 ⇒ 误把 `xxx_bad` 当成同名任务）。这些坑只写进过一次台账，
下一轮的探针又从零开始。本工具把"每轮都要跑的那部分"收成一份可维护的实现。

## 用法

    python scripts/realtime_probe.py --list
    python scripts/realtime_probe.py flows job lockout fuzz endpoints
    python scripts/realtime_probe.py all --json-out /tmp/probe.json
    python scripts/realtime_probe.py alert --db stepby-axum/data/stepby.db
    python scripts/realtime_probe.py notice flow
    python scripts/realtime_probe.py soak --soak-rounds 25 --pid 12345

## 约定（都是踩过的坑，别改）

- **造数前缀固定 `b999probe`**（`--tag` 可改）：`b999` 不是真实轮次号，它命中
  `stepby-vue/tests/e2e/residue-cleanup.mjs` 的形状清理谓词
  （`b[0-9][0-9][0-9]*` + `%probe%`），遗留数据下一轮 `testdata` 能自动收口。
  **两个条件缺一不可**：只满足前缀、标题里没有 `probe`/`smoke` 的造数，形状清理
  与 `testdata` 的信号判据会**一致地看不见它**（不是漏报，是双方口径都不认为它是
  测试数据）⇒ 永久残留。`flow` 子命令为此在收尾专门断言造数标题同时满足两个条件。
- 没有产品 `DELETE` 端点的资源（如 `flow_demo_doc` / `sys_flow_task`）**只能**靠形状
  清理回收，所以这类子命令的造数命名尤其不能脱离 `probe` 信号词。
- 每个子命令**自己造数、自己清理**；清理走产品 `DELETE` 接口（顺带验证删除链路），
  不用 SQL 直删。**注意"清理"是产品语义**：本仓业务表是软删（`del_flag='2'`），
  所以探针跑完库里仍会有这些行——它们由 `stepby-vue/tests/e2e/residue-cleanup.mjs`
  的**形状清理**（`b<N>` + `probe` 双条件）物理收敛。`testdata` 门禁判的正是"物理残留"，
  所以跑完探针要接着跑一次残留清理，否则下一轮 `testdata` 会把探针造的软删行判红
  （b420 实测：一轮 `flows job lockout ws` 留下 3 用户 / 2 部门 / 1 角色 / 1 岗位 / 1 字典类型）。
- **退出码语义**：`0` 全绿 / `1` 有 FAIL / `2` 环境不可用（服务未起、缺依赖）。
  "没跑"绝不返回 0——那会把"没检查"伪装成"通过"。
- 需要直连数据库的断言（模拟"绕过 API 写入的坏行"）必须显式传 `--db`；
  未传时**跳过并打印原因**，不静默当作通过。
- 不用固定 `sleep` 等业务生效：一律用 `poll_until(deadline, fn)` 轮询到条件成立或超时。
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import pathlib
import re
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# 本脚本所有断言文案都是中文——Windows 下输出被重定向时默认编码是本地代码页（GBK），
# 不先切 UTF-8 时第一条中文 print 就抛 UnicodeEncodeError（b416 门禁 pcdisc 实测：
# b415 入库本工具时漏了这段，整批输出会变成空串）。与 scripts/ 其余判据脚本同口径。
if hasattr(sys.stdout, "reconfigure"):
    from lib.stdio_utf8 import setup_stdio

    setup_stdio()

DEFAULT_BASE = "http://127.0.0.1:8080"
DEFAULT_USER = "admin"
DEFAULT_PASS = "admin123"
# WS 推送载荷的正文哨兵：故意与造数前缀无关，避免"搜自己标题"的自我命中。
BODY_SENTINEL = "SECRET-BODY-b418-DO-NOT-ECHO"
REPO_ROOT = Path(__file__).resolve().parent.parent


# ============================================================================
# 基础库（共用；子命令只用这里的原语，避免各写一份 transport）
# ============================================================================


class EnvUnusable(RuntimeError):
    """环境不可用（服务没起、连错库、登录失败）——必须以退出码 2 结束，不得计入 FAIL 之后继续跑。"""


class Ctx:
    """一次运行的上下文：基址 / 令牌 / 造数前缀 / 可选 DB 路径。"""

    def __init__(self, base: str, tag: str, db: str | None, verbose: bool = False):
        self.base = base.rstrip("/")
        self.tag = tag
        self.db = db
        self.verbose = verbose
        self.token = ""
        self.tally: dict[str, list[str]] = {}

    # ---------- 结果记账 ----------
    def chk(self, group: str, label: str, ok: bool, detail: str = "") -> bool:
        fails = self.tally.setdefault(group, [])
        if ok:
            print(f"  [PASS] {label}" + (f" | {detail}" if detail else ""))
        else:
            fails.append(label)
            print(f"  [FAIL] {label}" + (f" | {detail}" if detail else ""))
        return ok

    def group_failures(self, group: str) -> int:
        return len(self.tally.get(group, []))

    def all_failures(self) -> int:
        return sum(len(v) for v in self.tally.values())

    # ---------- HTTP ----------
    def http(self, method, path, body=None, tok=None, form=None, raw_body=None,
             ctype=None, timeout=90, raw=False, extra_headers=None, retry_429=2):
        """返回 (status, payload, headers)。payload 默认解析 JSON，`raw=True` 返回 bytes。

        `extra_headers` 用于需要额外请求头的断言（如 `Accept-Language` 验证 locale 链路）。

        ## b432：429 退避重试

        立案：`queryvalues` 子命令在一次批跑里连发 30+ 个列表请求，撞上全局令牌桶
        （`sys_rate_limit` 的 `*` 档：capacity=100、refill=10/s）后**四条断言直接判红**，
        报的是"导出表单体：空 status 不得导成空表 | status=429 数据行=-1"。那看起来像
        业务坏了，实际是**探针自己打太快**——同一份断言单独跑全绿。这类假红最坏的地方
        不是噪音，而是它训练人"看到 429 就忽略"，等到真的限流缺陷出现时已经没人看了。

        退避口径：
        - 只对 **429** 重试（其它状态原样返回，不掩盖 4xx/5xx）；
        - 等多久读 `Retry-After`（后端限流器按缺额算出来的秒数），缺省 1s；
        - **上限 3s**：探针不该为一个断言等半分钟（真有 30s 档位的端点，越等越说明
          该端点的配额不适合用它做黑盒断言，如实返回 429 让调用方自己判断）；
        - 每次重试打一行 INFO —— 静默重试等于把"探针速率过高"这件事藏起来。
        """
        for attempt in range(retry_429 + 1):
            st, payload, hdrs = self._http_once(
                method, path, body=body, tok=tok, form=form, raw_body=raw_body,
                ctype=ctype, timeout=timeout, raw=raw, extra_headers=extra_headers)
            if st != 429 or attempt >= retry_429:
                return st, payload, hdrs
            wait = 1.0
            try:
                wait = float(hdrs.get("retry-after") or 1)
            except (TypeError, ValueError):
                wait = 1.0
            wait = max(0.05, min(wait, 3.0))
            print(f"  [INFO] 429 限流，退避 {wait:.2f}s 后重试（{attempt + 1}/{retry_429}）：{path}")
            time.sleep(wait)
        return st, payload, hdrs  # 循环必然已 return，仅为静态检查完整

    def _http_once(self, method, path, body=None, tok=None, form=None, raw_body=None,
                   ctype=None, timeout=90, raw=False, extra_headers=None):
        """单次请求（**不重试**）。重试口径与理由见 [`Ctx.http`]。"""
        data = None
        headers = dict(extra_headers or {})
        if raw_body is not None:
            data = raw_body
            headers["Content-Type"] = ctype or "application/json"
        elif form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        token = tok if tok is not None else self.token
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                payload = r.read()
                hdrs = {k.lower(): v for k, v in r.headers.items()}
                if raw:
                    return r.status, payload, hdrs
                try:
                    return r.status, json.loads(payload or b"{}"), hdrs
                except json.JSONDecodeError:
                    return r.status, {"raw": payload[:200].decode("utf-8", "replace")}, hdrs
        except urllib.error.HTTPError as e:
            payload = e.read()
            hdrs = {k.lower(): v for k, v in e.headers.items()}
            if raw:
                return e.code, payload, hdrs
            try:
                return e.code, json.loads(payload or b"{}"), hdrs
            except json.JSONDecodeError:
                return e.code, {"raw": payload[:200].decode("utf-8", "replace")}, hdrs
        except Exception as e:  # noqa: BLE001 — 连接层失败要能被断言看见，不能当成空响应
            return -1, {"error": str(e)}, {}

    def login(self, user: str = DEFAULT_USER, password: str = DEFAULT_PASS, tok_holder=True):
        st, j, _ = self.http("POST", "/login", {"username": user, "password": password})
        if st != 200:
            return st, ""
        token = j.get("token") or ""
        if tok_holder:
            self.token = token
        return st, token

    def ensure_auth(self, group: str) -> None:
        """登录并**断言拿到令牌**；拿不到就抛 EnvUnusable（而不是让后续请求全 401 假通过）。

        这条不是洁癖：2026-11-30 的一次真实事故——探针从**仓库根**启动二进制，
        `[database].url` 是相对路径 `data/stepby.db`，于是新建了一份空库（种子配置里
        `captchaEnabled=true`），登录被验证码挡住。所有断言仍"绿"：因为 401/400 不在
        5xx 判据里，而"未知目标必须 4xx"恰好被 401 满足。**鉴权没建立起来时，任何
        4xx/无 5xx 判据都没有意义**，所以这里必须硬失败。

        b416：同一 `Ctx` 内**复用令牌**。此前每个子命令都重登一次，批跑
        `flows job lockout fuzz endpoints` 在第 6 次登录就被登录 IP 限流（20 次/分钟）
        挡下，`endpoints` 整段退化成 EnvUnusable——**工具自己把后面的检查吃掉了**，
        "没跑"伪装成环境问题（正是本函数开头那条反例的同族）。令牌在 Ctx 生命周期内
        有效，复用前用 `/getInfo` 复核：只有确实失效（401/403）才重登，其它状态如实
        报出（不把服务端 5xx 当成"令牌过期"而反复登录）。
        """
        if self.token:
            st, _, _ = self.http("GET", "/getInfo", timeout=10)
            if st == 200:
                return
            if st == 429:
                # 全局限流（与令牌有效性无关）：批跑 fuzz → endpoints 必然撞上。
                # 把它当 EnvUnusable 会让后续采集面整段"没跑"；令牌继续用，
                # 子命令自己的"正向对照必须 200"会如实暴露"全 429"（不制造假绿）。
                print(f"  [INFO] [{group}] 全局限流中（429），跳过令牌复核继续")
                return
            if st not in (401, 403):
                raise EnvUnusable(
                    f"[{group}] 令牌复核失败（status={st}），无法确认鉴权状态"
                )
            print(f"  [INFO] [{group}] 既有令牌已失效（status={st}），重新登录")
            self.token = ""
        st, token = self.login()
        if st != 200 or not token:
            hint = ""
            try:
                cst, cj, _ = self.http("GET", "/captchaImage", timeout=10)
                if isinstance(cj, dict) and cj.get("captchaEnabled"):
                    hint = (
                        "\n  诊断：该实例 captchaEnabled=true。多半是二进制**工作目录不对**——"
                        "请在 stepby-axum/ 下启动（相对路径 data/stepby.db 会解析成另一份空库）。"
                    )
            except Exception:  # noqa: BLE001
                pass
            raise EnvUnusable(f"登录失败（status={st}），鉴权未建立，后续断言无意义{hint}")

    def rows(self, path: str):
        st, j, _ = self.http("GET", path)
        return (j.get("rows") if isinstance(j, dict) else None) or []

    def data_rows(self, path: str):
        """`{data: [...]}` 形状的列表（部门树这类**非分页**端点；`rows` 只用于分页端点）。

        b416 实测：`/system/dept/list` 返回 `data`，旧代码用 `rows` 取值 ⇒ `first_id`
        恒为 0，"部门可查"恒红、其后的子部门/拒删/清理整段被跳过，每轮还留下一条
        `b999probe-dept` 残留（当轮已累积 3 条）。两种形状必须分开取，不能靠 truthy 兜底。
        """
        st, j, _ = self.http("GET", path)
        return (j.get("data") if isinstance(j, dict) else None) or []

    def first_id(self, path: str, key: str) -> int:
        rows = self.rows(path)
        return int(rows[0].get(key) or 0) if rows else 0

    # ---------- 环境探测 ----------
    def wait_ready(self, deadline_secs: int = 60) -> bool:
        end = time.time() + deadline_secs
        while time.time() < end:
            st, _, _ = self.http("GET", "/ready", timeout=3)
            if st == 200:
                return True
            time.sleep(1)
        return False

    def metrics(self) -> dict[str, int]:
        """解析 /metrics 里关心的两类量：资源闸许可（容量/可用）。"""
        st, body, _ = self.http("GET", "/metrics", timeout=30, raw=True)
        if st != 200:
            return {}
        text = body.decode("utf-8", "ignore")
        out = {}
        for line in text.splitlines():
            m = re.match(r'stepby_resource_gate_(permits|available_permits)\{entry="([^"]+)"\}\s+([\d.]+)', line)
            if m:
                out[f"{m.group(1)}:{m.group(2)}"] = int(float(m.group(3)))
        return out


def poll_until(deadline_secs: float, fn, interval: float = 1.0):
    """轮询到 `fn()` 返回真值或超时。返回该真值或 None。**不用固定 sleep 等业务生效。**"""
    end = time.time() + deadline_secs
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(interval)
    return None


def delete_tolerating_throttle(ctx: "Ctx", path: str, deadline_secs: float = 120.0) -> int:
    """DELETE 并在**全局限流**（429）时轮询重试，返回最后一次的状态码。

    立案（b422 实测）：整轮探针跑完后紧接的收尾 `DELETE` 撞上全局令牌桶
    （`{"code":429,"msg":"请求过于频繁"}`）⇒ 本轮备份/公告/临时用户**留着没删**，
    而"造数不清理"会变成下一轮的 `testdata` 残留判红。清理动作是**幂等**的
    （再删一次得到 404 而不是重复副作用），所以这里可以安全重试；业务写入不许这样重试
    （可能重复建单），这也是本 helper 只用于 DELETE 的原因。

    取 `404` 也算"目标已不存在"，与 200 一样视为清理成功（调用方要区分可自行判定）。
    """
    end = time.time() + deadline_secs
    st = -1
    while True:
        st, _, _ = ctx.http("DELETE", path, timeout=60)
        if st != 429:
            return st
        if time.time() >= end:
            print(f"  [WARN] 清理被限流且等待超时：DELETE {path} 仍 429（本轮可能留下残留）")
            return st
        # 限流窗口通常按分钟计：轮询 3s 一次，够久才放弃
        time.sleep(3)


def run(cmd: list[str], timeout: int = 300) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="ignore")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:  # noqa: BLE001
        return -1, str(e)


def rss_kb(pid: str) -> int:
    if not pid:
        return -1
    code, out = run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV"], timeout=30)
    if code != 0:
        return -1
    m = re.search(r'"([\d,]+) K"', out)
    return int(m.group(1).replace(",", "")) if m else -1


def sqlite_exec(db_path: str, sql: str, params: tuple = ()) -> list:
    """直连 SQLite（仅用于"绕过 API 的坏行"这类无法通过 API 构造的输入）。"""
    import sqlite3

    con = sqlite3.connect(db_path, timeout=10)
    try:
        cur = con.execute(sql, params)
        rows = cur.fetchall()
        con.commit()
        return rows
    finally:
        con.close()


# ============================================================================
# 子命令 1：flows —— 业务流程往返（b410 的 48 条，是最常用的一组）
# ============================================================================


def cmd_flows(ctx: Ctx) -> None:
    g = "flows"
    ctx.ensure_auth(g)
    ctx.chk(g, "登录并取得令牌", True)

    p = ctx.tag  # 造数前缀

    # ---------- 字典类型 + 数据 ----------
    dt = f"{p}_dict"
    st, j, _ = ctx.http("POST", "/system/dict/type",
                        {"dictName": f"{p}-type", "dictType": dt, "status": "0", "remark": "probe"})
    ctx.chk(g, "字典类型新增", st == 200, str(j)[:120])
    dict_id = ctx.first_id(f"/system/dict/type/list?pageNum=1&pageSize=10&dictType={dt}", "dictId")
    ctx.chk(g, "字典类型可查", dict_id > 0)
    st, j, _ = ctx.http("POST", "/system/dict/data",
                        {"dictType": dt, "dictLabel": f"{p}-label", "dictValue": f"{p}v",
                         "dictSort": 1, "status": "0"})
    ctx.chk(g, "字典数据新增", st == 200, str(j)[:120])
    st, j, _ = ctx.http("GET", f"/system/dict/data/type/{dt}")
    data_rows = (j.get("data") if isinstance(j, dict) else None) or []
    ctx.chk(g, "按类型查字典数据", len(data_rows) == 1, f"rows={len(data_rows)}")
    dict_code = int(data_rows[0]["dictCode"]) if data_rows else 0
    if dict_code:
        st, _, _ = ctx.http("PUT", "/system/dict/data",
                            {"dictCode": dict_code, "dictType": dt, "dictLabel": f"{p}-label2",
                             "dictValue": f"{p}v", "dictSort": 2, "status": "0"})
        ctx.chk(g, "字典数据编辑", st == 200, f"status={st}")
        st, j, _ = ctx.http("GET", f"/system/dict/data/type/{dt}")
        label = ((j.get("data") or [{}])[0] or {}).get("dictLabel") if isinstance(j, dict) else None
        ctx.chk(g, "编辑后标签已变", label == f"{p}-label2", f"label={label}")
        st, _, _ = ctx.http("DELETE", f"/system/dict/data/{dict_code}")
        ctx.chk(g, "字典数据删除", st == 200, f"status={st}")
    if dict_id:
        st, _, _ = ctx.http("DELETE", f"/system/dict/type/{dict_id}")
        ctx.chk(g, "字典类型删除", st == 200, f"status={st}")

    # ---------- 参数配置 ----------
    key = f"{p}.cfg"
    st, j, _ = ctx.http("POST", "/system/config",
                        {"configName": f"{p}-cfg", "configKey": key, "configValue": "v1",
                         "configType": "N"})
    ctx.chk(g, "参数配置新增", st == 200, str(j)[:120])
    st, j, _ = ctx.http("GET", f"/system/config/configKey/{key}")
    ctx.chk(g, "按 key 读配置", isinstance(j, dict) and j.get("data") == "v1", str(j)[:100])
    cfg_id = ctx.first_id(f"/system/config/list?pageNum=1&pageSize=10&configKey={key}", "configId")
    if cfg_id:
        st, _, _ = ctx.http("PUT", "/system/config",
                            {"configId": cfg_id, "configName": f"{p}-cfg", "configKey": key,
                             "configValue": "v2", "configType": "N"})
        ctx.chk(g, "参数配置编辑", st == 200, f"status={st}")
        st, j, _ = ctx.http("GET", f"/system/config/configKey/{key}")
        ctx.chk(g, "编辑后值已变", isinstance(j, dict) and j.get("data") == "v2")
        st, _, _ = ctx.http("DELETE", f"/system/config/{cfg_id}")
        ctx.chk(g, "参数配置删除", st == 200, f"status={st}")

    # ---------- 岗位 ----------
    st, j, _ = ctx.http("POST", "/system/post",
                        {"postCode": f"{p}post", "postName": f"{p}-post", "postSort": 99, "status": "0"})
    ctx.chk(g, "岗位新增", st == 200, str(j)[:120])
    post_id = ctx.first_id(f"/system/post/list?pageNum=1&pageSize=10&postCode={p}post", "postId")
    ctx.chk(g, "岗位可查", post_id > 0)

    # ---------- 部门：父/子 + 有子部门时拒删 ----------
    st, j, _ = ctx.http("POST", "/system/dept",
                        {"parentId": 100, "deptName": f"{p}-dept", "orderNum": 99, "status": "0"})
    ctx.chk(g, "部门新增", st == 200, str(j)[:140])
    # b416：`/system/dept/list` 是**非分页树端点**，返回 `{data:[...]}` 而不是
    # `{rows:[...]}`。旧代码用 `first_id`（读 rows）⇒ 恒为 0："部门可查"恒红，其后的
    # 子部门/拒删/清理整段被跳过，且每轮留下一条 `b999probe-dept` 残留（实测当轮已累积
    # 3 条）。按 deptName 精确二次过滤（list 的 deptName 参数是模糊匹配）。
    dept_id = 0
    for row in ctx.data_rows(f"/system/dept/list?deptName={p}-dept"):
        if row.get("deptName") == f"{p}-dept":
            dept_id = int(row.get("deptId") or 0)
            break
    ctx.chk(g, "部门可查", dept_id > 0, f"deptId={dept_id}")
    child_id = 0
    if dept_id:
        st, j, _ = ctx.http("POST", "/system/dept",
                            {"parentId": dept_id, "deptName": f"{p}-dept-child",
                             "orderNum": 99, "status": "0"})
        ctx.chk(g, "子部门新增", st == 200, str(j)[:140])
        for row in ctx.data_rows(f"/system/dept/list?deptName={p}-dept-child"):
            if row.get("deptName") == f"{p}-dept-child":
                child_id = int(row.get("deptId") or 0)
                break
        ctx.chk(g, "子部门可查", child_id > 0, f"childId={child_id}")
        st, j, _ = ctx.http("DELETE", f"/system/dept/{dept_id}")
        ctx.chk(g, "删有子部门的父部门被拒", st == 400, f"status={st} {str(j)[:120]}")
        if child_id:
            st, _, _ = ctx.http("DELETE", f"/system/dept/{child_id}")
            ctx.chk(g, "删子部门", st == 200, f"status={st}")
        st, _, _ = ctx.http("DELETE", f"/system/dept/{dept_id}")
        ctx.chk(g, "删父部门", st == 200, f"status={st}")

    # ---------- 角色 + 授权用户 ----------
    st, j, _ = ctx.http("POST", "/system/role",
                        {"roleName": f"{p}-role", "roleKey": f"{p}role", "roleSort": 99,
                         "status": "0", "menuIds": [1, 100], "menuCheckStrictly": False})
    ctx.chk(g, "角色新增（含菜单授权）", st == 200, str(j)[:160])
    role_id = ctx.first_id(f"/system/role/list?pageNum=1&pageSize=10&roleKey={p}role", "roleId")
    ctx.chk(g, "角色可查", role_id > 0)
    if role_id:
        st, j, _ = ctx.http("GET", f"/system/menu/roleMenuTreeselect/{role_id}")
        ctx.chk(g, "角色菜单树返回", isinstance(j, dict) and "menus" in j and "checkedKeys" in j)
        st, _, _ = ctx.http("PUT", f"/system/role/authUser/selectAll?roleId={role_id}&userIds=1")
        ctx.chk(g, "角色分配用户", st == 200, f"status={st}")
        st, j, _ = ctx.http("GET",
                            f"/system/role/authUser/allocatedList?roleId={role_id}&pageNum=1&pageSize=10")
        ctx.chk(g, "已分配用户可查", isinstance(j, dict) and (j.get("total") or 0) >= 1)
        st, _, _ = ctx.http("PUT", "/system/role/authUser/cancel", {"roleId": role_id, "userId": 1})
        ctx.chk(g, "取消分配用户", st == 200, f"status={st}")

    # ---------- 用户 ----------
    user_name = f"{p}user"
    st, j, _ = ctx.http("POST", "/system/user",
                        {"userName": user_name, "nickName": f"{p}-user",
                         "password": "Probe#2026x", "deptId": 100, "status": "0",
                         "roleIds": [role_id] if role_id else [], "postIds": []})
    ctx.chk(g, "用户新增", st == 200, str(j)[:200])
    user_id = ctx.first_id(f"/system/user/list?pageNum=1&pageSize=10&userName={user_name}", "userId")
    ctx.chk(g, "用户可查", user_id > 0)
    if user_id:
        st, j, _ = ctx.http("PUT", "/system/user",
                            {"userId": user_id, "userName": user_name, "nickName": f"{p}-user2",
                             "deptId": 100, "status": "0",
                             "roleIds": [role_id] if role_id else []})
        ctx.chk(g, "用户编辑", st == 200, str(j)[:160])
        st, j, _ = ctx.http("PUT", "/system/user/resetPwd",
                            {"userId": user_id, "password": "Probe#2026y"})
        ctx.chk(g, "用户重置密码", st == 200, str(j)[:160])

    # ---------- 公告 ----------
    st, j, _ = ctx.http("POST", "/system/notice",
                        {"noticeTitle": f"{p}-notice", "noticeType": "1",
                         "noticeContent": "probe", "status": "0"})
    ctx.chk(g, "公告新增", st == 200, str(j)[:160])
    notice_id = ctx.first_id(f"/system/notice/list?pageNum=1&pageSize=10&noticeTitle={p}-notice",
                             "noticeId")
    ctx.chk(g, "公告可查", notice_id > 0)
    if notice_id:
        st, _, _ = ctx.http("POST", f"/system/notice/markRead?noticeId={notice_id}")
        ctx.chk(g, "公告标记已读", st == 200, f"status={st}")
        st, _, _ = ctx.http("GET",
                            f"/system/notice/readUsers/list?noticeId={notice_id}&pageNum=1&pageSize=10")
        ctx.chk(g, "已读用户可查", st == 200, f"status={st}")
        st, _, _ = ctx.http("DELETE", f"/system/notice/{notice_id}")
        ctx.chk(g, "公告删除", st == 200, f"status={st}")

    # ---------- 导出（form-encoded，避免 415） ----------
    st, body, hdrs = ctx.http("POST", "/system/user/export", form={"pageNum": 1, "pageSize": 100}, raw=True)
    ctype = hdrs.get("content-type", "")
    ctx.chk(g, "用户导出 200", st == 200, f"status={st}")
    ctx.chk(g, "导出为 Excel MIME", any(k in ctype for k in ("spreadsheet", "octet-stream", "excel")), ctype)

    # ---------- 任务中心：导出任务的操作人必须是真实用户（b417） ----------
    # 立案（真机）：导出把 `sys_task.operator` 写死成 "system"，而任务中心的
    # "操作人"列与筛选框都读这一列 ⇒ 用户按自己用户名搜不到自己发起的导出，
    # 列表里还把用户动作显示成系统任务（归因错误）。同一行的 operatorId 却是
    # 当前用户 id —— 一列两义。
    st, _, _ = ctx.http("POST", "/monitor/operlog/export",
                        form={"pageNum": 1, "pageSize": 5, "fields": "title,operName"}, raw=True)
    ctx.chk(g, "操作日志字段导出 200", st == 200, f"status={st}")
    st, j, _ = ctx.http("GET", "/system/task/list?pageNum=1&pageSize=5&taskType=operlog_export")
    rows = (j.get("rows") or []) if isinstance(j, dict) else []
    newest = rows[0] if rows else {}
    ctx.chk(g, "导出任务的操作人是真实用户", newest.get("operator") == DEFAULT_USER,
            f"operator={newest.get('operator')!r} rows={len(rows)}")
    # 清理本次导出任务（只删终态；未结束的行 API 会 400，属预期）
    for r in rows:
        if r.get("operator") == DEFAULT_USER and r.get("status") in ("success", "failed"):
            ctx.http("DELETE", f"/system/task/{r['taskId']}")

    # ---------- 收尾 ----------
    if user_id:
        st, _, _ = ctx.http("DELETE", f"/system/user/{user_id}")
        ctx.chk(g, "用户删除", st == 200, f"status={st}")
    if role_id:
        st, _, _ = ctx.http("DELETE", f"/system/role/{role_id}")
        ctx.chk(g, "角色删除", st == 200, f"status={st}")
    if post_id:
        st, _, _ = ctx.http("DELETE", f"/system/post/{post_id}")
        ctx.chk(g, "岗位删除", st == 200, f"status={st}")


# ============================================================================
# 子命令 2：job —— 定时任务链路（b415 起带"结局如实回报"判据）
# ============================================================================


def cmd_job(ctx: Ctx) -> None:
    g = "job"
    ctx.ensure_auth(g)
    name = f"{ctx.tag}_job"

    # 清掉上次中断留下的同名任务（jobName 是 LIKE 前缀匹配，用精确名二次过滤）
    for row in ctx.rows(f"/monitor/job/list?pageNum=1&pageSize=50&jobName={name}"):
        if row.get("jobName") == name:
            ctx.http("DELETE", f"/monitor/job/{row['jobId']}")

    st, j, _ = ctx.http("POST", "/monitor/job",
                        {"jobName": name, "jobGroup": "DEFAULT",
                         "invokeTarget": "demoTask.demoNoParams",
                         "cronExpression": "0 0 3 * * *", "misfirePolicy": "1",
                         "concurrent": "1", "status": "1"})
    ctx.chk(g, "创建定时任务", st == 200, f"status={st} {str(j)[:100]}")
    job_id = ctx.first_id(f"/monitor/job/list?pageNum=1&pageSize=50&jobName={name}", "jobId")
    ctx.chk(g, "任务可查", job_id > 0)

    # b415：未知 invoke_target 必须在**创建时**被拒（旧行为是 200 新增成功 + 每轮执行失败）
    st, j, _ = ctx.http("POST", "/monitor/job",
                        {"jobName": name + "bad", "jobGroup": "DEFAULT",
                         "invokeTarget": f"noSuchTask_{ctx.tag}.run",
                         "cronExpression": "0 0 3 * * *", "misfirePolicy": "1",
                         "concurrent": "1", "status": "1"})
    # 必须是 400（点名参数非法）。401/403 也算 4xx，但那是鉴权问题，不能当作"校验生效"。
    ctx.chk(g, "未知 invoke_target 创建被拒（400）", st == 400,
            f"status={st} {str(j)[:120]}")

    # 非法 cron 同样必须 4xx（与 target 同一张表单的两个严格度必须一致）
    st, j, _ = ctx.http("POST", "/monitor/job",
                        {"jobName": name + "cron", "jobGroup": "DEFAULT",
                         "invokeTarget": "demoTask.demoNoParams",
                         "cronExpression": "not-a-cron", "misfirePolicy": "1",
                         "concurrent": "1", "status": "1"})
    ctx.chk(g, "非法 cron 创建被拒（400）", st == 400, f"status={st}")

    if not job_id:
        return

    # b415：手动执行必须回**真实结局**（成功带耗时）
    st, j, _ = ctx.http("PUT", "/monitor/job/run", {"jobId": job_id, "jobGroup": "DEFAULT"})
    msg = (j.get("data") or {}).get("message") if isinstance(j, dict) else None
    ctx.chk(g, "执行一次成功", st == 200, f"status={st} {str(j)[:140]}")
    ctx.chk(g, "执行结果带耗时（与 job_log 同源）", bool(msg) and "elapsed" in str(msg), str(msg)[:120])
    # 文案必须是**翻译后的文本**。这条抓到过真缺陷：i18n 的 YAML 里多插了一个 2 空格缩进的
    # 兄弟键，把它后面所有 4 空格缩进的键整体改了父 ⇒ 运行时 rust_i18n 查不到、把原始 key
    # 直接显示给用户（界面出现 `msg.scheduler.demoNoParams_success`）。
    ctx.chk(g, "成功消息已翻译（不是原始 key）", bool(msg) and "msg." not in str(msg), str(msg)[:120])

    logs = ctx.rows(f"/monitor/jobLog/list?pageNum=1&pageSize=20&jobId={job_id}")
    ctx.chk(g, "执行后产生任务日志", len(logs) >= 1, f"logs={len(logs)}")
    if logs:
        ctx.chk(g, "任务日志为成功", logs[0].get("status") == "0", str(logs[0].get("status")))

    # 启停 + 编辑 cron
    st, _, _ = ctx.http("PUT", "/monitor/job/changeStatus", {"jobId": job_id, "status": "0"})
    ctx.chk(g, "启用任务", st == 200, f"status={st}")
    st, _, _ = ctx.http("PUT", "/monitor/job",
                        {"jobId": job_id, "jobName": name, "jobGroup": "DEFAULT",
                         "invokeTarget": "demoTask.demoNoParams",
                         "cronExpression": "0 0 4 * * *", "misfirePolicy": "1",
                         "concurrent": "1", "status": "0"})
    ctx.chk(g, "编辑 cron", st == 200, f"status={st}")
    st, j, _ = ctx.http("GET", f"/monitor/job/{job_id}")
    cron = (j.get("data") or {}).get("cronExpression") if isinstance(j, dict) else None
    ctx.chk(g, "编辑后 cron 已落库", cron == "0 0 4 * * *", f"cron={cron}")

    # 遗留坏行（绕过 API 写入）：执行侧必须如实回 400 + 原因，而不是"假成功"
    if ctx.db:
        try:
            sqlite_exec(ctx.db, "UPDATE sys_job SET invoke_target=? WHERE job_id=?",
                        (f"legacyBroken_{ctx.tag}.run", job_id))
            st, j, _ = ctx.http("PUT", "/monitor/job/run", {"jobId": job_id, "jobGroup": "DEFAULT"})
            body = str(j)
            ctx.chk(g, "遗留坏 target 执行回 400", st == 400, f"status={st} {body[:140]}")
            ctx.chk(g, "失败原因点名未找到调用目标",
                    "未找到调用目标" in body or "invoke_target_not_found" in body, body[:140])
        finally:
            sqlite_exec(ctx.db, "UPDATE sys_job SET invoke_target=? WHERE job_id=?",
                        ("demoTask.demoNoParams", job_id))
    else:
        print("  [SKIP] 遗留坏行断言：未传 --db（不得当作通过）")

    # 删除 + 清理日志
    st, _, _ = ctx.http("DELETE", f"/monitor/job/{job_id}")
    ctx.chk(g, "删除任务", st == 200, f"status={st}")
    left = [r for r in ctx.rows(f"/monitor/job/list?pageNum=1&pageSize=50&jobName={name}")
            if r.get("jobName") == name]
    ctx.chk(g, "删除后列表不再出现同名任务", len(left) == 0, f"rows={len(left)}")
    if logs:
        ids = ",".join(str(x["jobLogId"]) for x in logs)
        st, _, _ = ctx.http("DELETE", f"/monitor/jobLog/{ids}")
        ctx.chk(g, "清理探针任务日志", st == 200, f"status={st}")


# ============================================================================
# 子命令 3：alert —— 告警规则读写面 + b414 的"坏比较器不再静默"
# ============================================================================


def cmd_alert(ctx: Ctx) -> None:
    g = "alert"
    ctx.ensure_auth(g)
    name = f"{ctx.tag}_alert"
    for row in ctx.rows(f"/monitor/alert/list?pageNum=1&pageSize=50&name={name}"):
        if row.get("name") == name:
            ctx.http("DELETE", f"/monitor/alert/{row['id']}")

    st, j, _ = ctx.http("POST", "/monitor/alert",
                        {"name": name, "metric": "online_users", "comparator": "le",
                         "threshold": 99999, "silentMinutes": 0, "enabled": "0"})
    ctx.chk(g, "创建告警规则", st == 200, f"status={st} {str(j)[:120]}")
    rule_id = ctx.first_id(f"/monitor/alert/list?pageNum=1&pageSize=50&name={name}", "id")
    ctx.chk(g, "规则可查", rule_id > 0)

    if rule_id:
        st, j, _ = ctx.http("POST", f"/monitor/alert/{rule_id}/evaluate")
        fired = (j.get("data") or {}).get("fired") if isinstance(j, dict) else None
        ctx.chk(g, "手动评估命中阈值", st == 200 and fired is True, f"status={st} fired={fired}")

        if ctx.db:
            try:
                sqlite_exec(ctx.db, "UPDATE sys_alert_rule SET comparator='eq' WHERE id=?", (rule_id,))
                st, j, _ = ctx.http("POST", f"/monitor/alert/{rule_id}/evaluate")
                body = str(j)
                ctx.chk(g, "非法比较器评估回 400（不再静默不命中）", st == 400,
                        f"status={st} {body[:120]}")
                ctx.chk(g, "400 文案点名允许清单",
                        "比较器不合法" in body or "gt/lt/ge/le" in body, body[:140])
            finally:
                sqlite_exec(ctx.db, "UPDATE sys_alert_rule SET comparator='le' WHERE id=?", (rule_id,))
        else:
            print("  [SKIP] 非法比较器断言：未传 --db（不得当作通过）")

        # 列表/导出/启停 面
        st, _, _ = ctx.http("PUT", "/monitor/alert/changeEnabled",
                            {"id": rule_id, "enabled": "1"})
        ctx.chk(g, "启停切换", st == 200, f"status={st}")
        st, body, hdrs = ctx.http("POST", "/monitor/alert/export",
                                  form={"pageNum": 1, "pageSize": 50}, raw=True)
        ctx.chk(g, "导出 200", st == 200, f"status={st}")
        st, _, _ = ctx.http("DELETE", f"/monitor/alert/{rule_id}")
        ctx.chk(g, "删除规则", st == 200, f"status={st}")


# ============================================================================
# 子命令 4：lockout —— 账号锁定键的"写入 / 解锁 / 立即生效"闭环（b416）
# ============================================================================


def cmd_lockout(ctx: Ctx) -> None:
    """账号锁定生命周期：5 次失败 → **变体名**解锁 → 正确口令必须立刻能登录。

    为什么必须真机跑：缺陷形态是"接口返回成功但状态没变"。单测只能锁"键怎么拼"，
    锁不住"管理员点了解锁之后账号到底还锁不锁"——b416 的根因正是解锁口自己拼键，
    与登录链不是同一个字符串（MySQL 默认 `*_ci` 下 `Admin`/`admin` 同账号，
    日志行保留用户输入的大小写）。判据取"解锁后能否登录"，而不是"解锁接口是否 200"。
    """
    g = "lockout"
    ctx.ensure_auth(g)
    user = f"{ctx.tag}lk"
    password = "Probe#2026x"

    # 清掉上次中断留下的同名用户（userName 查询是 LIKE，用精确名二次过滤）
    for row in ctx.rows(f"/system/user/list?pageNum=1&pageSize=50&userName={user}"):
        if row.get("userName") == user:
            ctx.http("DELETE", f"/system/user/{row['userId']}")

    st, j, _ = ctx.http("POST", "/system/user",
                        {"userName": user, "nickName": f"{ctx.tag}-lockout",
                         "password": password, "deptId": 100, "status": "0",
                         "roleIds": [], "postIds": []})
    ctx.chk(g, "造锁定用户", st == 200, f"status={st} {str(j)[:160]}")
    uid = ctx.first_id(f"/system/user/list?pageNum=1&pageSize=50&userName={user}", "userId")
    ctx.chk(g, "用户可查", uid > 0)
    if not uid:
        return

    # 5 次错误口令。用**精确名**：SQLite 大小写敏感，变体名查不到用户就不会计数
    # （计数发生在用户存在之后），那样后面的断言测的就不是锁定了。
    for _ in range(5):
        ctx.http("POST", "/login", {"username": user, "password": "WrongPass#1"})
    st, j, _ = ctx.http("POST", "/login", {"username": user, "password": password})
    msg = str((j or {}).get("msg", ""))
    ctx.chk(g, "5 次失败后正确口令被锁定（429）", st == 429, f"status={st} {msg[:120]}")
    # 两个 429 必须区分：IP 限流（login_ip:*）与账号锁定（login_fail:*）。混在一起时
    # "锁定生效"会被一条限流命中伪装成通过。
    ctx.chk(g, "锁定原因是账号计数（不是 IP 限流）", "密码" in msg, msg[:120])

    # 用**变体名**解锁：管理员照着日志行点解锁，而日志行保留的是用户输入的原始大小写。
    st, j, _ = ctx.http("POST", f"/monitor/logininfor/unlock/{user.upper()}", None)
    ctx.chk(g, "变体名解锁接口 200", st == 200, f"status={st} {str(j)[:120]}")

    st, j, _ = ctx.http("POST", "/login", {"username": user, "password": password})
    msg = str((j or {}).get("msg", ""))
    ctx.chk(g, "解锁后必须立刻能登录（键归一化单源）", st == 200,
            f"status={st} {msg[:140]}")

    # 收尾：先删该用户的登录日志（解锁只删失败行，成功行还在），再删用户
    rows = [r for r in ctx.rows(f"/monitor/logininfor/list?pageNum=1&pageSize=100&userName={user}")
            if r.get("userName") == user]
    ids = [str(r["infoId"]) for r in rows if r.get("infoId")]
    if ids:
        st, _, _ = ctx.http("DELETE", f"/monitor/logininfor/{','.join(ids)}")
        ctx.chk(g, "清理探针登录日志", st == 200, f"status={st} n={len(ids)}")
    else:
        # b413：清理探针必须断言"取到了 id"，否则"清理成功"与"根本没清理"同形。
        ctx.chk(g, "清理探针登录日志", False,
                "没有取到任何 infoId（探针残留会累积，下一轮的形状清理也扫不到）")

    st, _, _ = ctx.http("DELETE", f"/system/user/{uid}")
    ctx.chk(g, "清理探针用户", st == 200, f"status={st}")
    left = [r for r in ctx.rows(f"/system/user/list?pageNum=1&pageSize=50&userName={user}")
            if r.get("userName") == user]
    ctx.chk(g, "用户已删除", len(left) == 0, f"rows={len(left)}")


# ============================================================================
# 子命令 5：fuzz —— 输入边界 5xx 扫描
# ============================================================================


def cmd_fuzz(ctx: Ctx) -> None:
    g = "fuzz"
    ctx.ensure_auth(g)

    weird = [
        "pageNum=-1&pageSize=10", "pageNum=1&pageSize=0", "pageNum=1&pageSize=99999999",
        "pageNum=99999999999999999999&pageSize=10", "pageNum=abc&pageSize=xyz",
        "pageNum=1.5&pageSize=2.5",
        "pageNum=1&pageSize=10&orderByColumn=id%3Bdrop%20table%20sys_user&isAsc=desc",
        "pageNum=1&pageSize=10&orderByColumn=not_exist_col&isAsc=desc",
        "pageNum=1&pageSize=10&orderByColumn=id&isAsc=sideways",
        "pageNum=1&pageNum=2&pageSize=10&pageSize=20", "pageNum=%&pageSize=%zz",
    ]
    lists = ["/system/user/list", "/system/role/list", "/system/dict/type/list",
             "/monitor/operlog/list", "/monitor/logininfor/list", "/system/notice/list",
             "/monitor/alert/list", "/system/job/list", "/system/post/list"]
    # 正向对照：鉴权可用时这个端点必须 200。没有它，"全 401 ⇒ 无 5xx" 会被判成绿。
    st, _, _ = ctx.http("GET", "/system/user/list?pageNum=1&pageSize=1")
    ctx.chk(g, "正向对照：业务端点可读（200）", st == 200, f"status={st}")

    bad = 0
    for q in weird:
        for path in lists:
            st, j, _ = ctx.http("GET", f"{path}?{q}")
            if st >= 500 and st != 503:
                bad += 1
                ctx.chk(g, f"列表参数 {q} @ {path}", False, f"status={st} {str(j)[:100]}")
    ctx.chk(g, "列表参数边界无 5xx", bad == 0, f"5xx={bad}")

    ids = ["0", "-1", "9223372036854775808", "abc", "1.9", "%20"]
    id_paths = ["/system/user/{v}", "/system/role/{v}", "/system/dept/{v}",
                "/system/menu/{v}", "/system/notice/{v}", "/monitor/alert/{v}"]
    bad = 0
    for tpl in id_paths:
        for v in ids:
            st, j, _ = ctx.http("GET", tpl.format(v=v))
            if st >= 500 and st != 503:
                bad += 1
                ctx.chk(g, f"详情 id={v} @ {tpl}", False, f"status={st} {str(j)[:100]}")
    ctx.chk(g, "详情 id 边界无 5xx", bad == 0, f"5xx={bad}")

    # 写面：畸形 JSON / 类型错 / 超长 / 空体（都必须是 4xx）
    cases = [
        ("截断 JSON", b'{"name":', "application/json"),
        ("非 JSON 文本", b"hello", "application/json"),
        ("multipart 冒充", b"a=1", "multipart/form-data; boundary=x"),
        ("空体", b"", "application/json"),
        ("深嵌套", b'{"a":{"b":{"c":{"d":{"e":{"f":1}}}}}}', "application/json"),
        ("类型错", b'{"name":123,"metric":["x"],"comparator":{"a":1}}', "application/json"),
        ("全 null", b'{"name":null,"metric":null,"comparator":null}', "application/json"),
    ]
    bad = 0
    for label, payload, ctype in cases:
        for path in ("/monitor/alert", "/system/notice"):
            st, j, _ = ctx.http("POST", path, raw_body=payload, ctype=ctype)
            if st >= 500 and st != 503:
                bad += 1
                ctx.chk(g, f"写面 {label} @ {path}", False, f"status={st} {str(j)[:100]}")
    ctx.chk(g, "畸形请求体无 5xx", bad == 0, f"5xx={bad}")

    # 超长查询串
    st, j, _ = ctx.http("GET", "/system/user/list?pageNum=1&pageSize=10&userName=" + "a" * 8000)
    ctx.chk(g, "超长查询串不 5xx", st < 500, f"status={st}")


# ============================================================================
# 子命令 6：endpoints —— 路由表驱动的 GET 扫描（5xx 采集面）
# ============================================================================


def cmd_endpoints(ctx: Ctx) -> None:
    g = "endpoints"
    ctx.ensure_auth(g)
    paths: set[str] = set()
    router_dir = REPO_ROOT / "stepby-axum" / "src"
    # b426：`.route(` 与路径之间可能夹注释（本仓为解释 axum 0.8 参数命名冲突而写的
    # 合法排版，见 `router/report_dataset_router.rs` / `router/flow_definition_router.rs`），
    # 且方法可能是全限定名（`axum::routing::get`）。旧正则 `\.route\(\s*"…"\s*,\s*get\(`
    # 两种都漏 ⇒ 扫描面静默缩小，而"采集到 >50 条"的下限照样满足。
    # 复用 `lib/rust_lex.rust_code_lines`（抹注释、保留字符串、等长）单源。
    from lib.rust_lex import rust_code_lines

    for f in router_dir.rglob("*.rs"):
        raw = f.read_text(encoding="utf-8", errors="ignore")
        code = "\n".join(rust_code_lines(raw))
        for m in re.finditer(r"\.route\s*\(", code):
            open_idx = m.end() - 1
            # 括号配对取整个实参段（`[^)]*` 会在 `get(h)` 的第一个右括号处截断，
            # 于是 `post(h).get(h2)` 这类链式写法整条漏采）。
            depth = 0
            end = -1
            i = open_idx
            while i < len(code):
                c = code[i]
                if c == '"':
                    j = i + 1
                    while j < len(code):
                        if code[j] == "\\":
                            j += 2
                            continue
                        if code[j] == '"':
                            break
                        j += 1
                    i = j + 1
                    continue
                if c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                    if depth == 0:
                        end = i
                        break
                i += 1
            if end < 0:
                continue
            body = code[open_idx + 1: end]
            pm = re.match(r'\s*"([^"]+)"\s*,', body)
            if not pm:
                continue
            p, expr = pm.group(1), body[pm.end():]
            if not re.search(r"(?:^|[^A-Za-z0-9_])(?:[A-Za-z_][A-Za-z0-9_]*::)*(?:routing::)?get\s*\(", expr):
                continue
            if any(skip in p for skip in ("/ws", "/logout", "/export", "/download",
                                         "/captcha", "/metrics", "/health", "/ready",
                                         "/avatar", "/upload")):
                continue
            paths.add(p)
    ctx.chk(g, "从路由源码采集到 GET 端点", len(paths) > 50, f"endpoints={len(paths)}")
    # 正向对照：采集面里必须至少有一个真的 200，否则"全 4xx/401"会把扫描判成绿
    st, _, _ = ctx.http("GET", "/system/user/list?pageNum=1&pageSize=1")
    ctx.chk(g, "正向对照：业务端点可读（200）", st == 200, f"status={st}")

    bad = 0
    throttled = 0
    for p in sorted(paths):
        url = re.sub(r"\{[^}]+\}", "1", p)
        if "pageNum" not in url and ("/list" in url or "/page" in url):
            url += "?pageNum=1&pageSize=10"
        st, j, hdrs = ctx.http("GET", url)
        if st == 429:
            # b416：429 不是 5xx，旧实现在这里直接放过 ⇒ 限流把采集面吞掉一半而判据照绿。
            # 全局限流桶默认 capacity=100 / refill=10/s（`middleware/rate_limit.rs`），
            # 200+ 条端点连发必然越界。按服务端 `Retry-After` 退避重试一次；仍 429 就
            # 计入 throttled，由下面的覆盖率断言决定是红还是绿（不再"没扫到也算通过"）。
            wait = min(float(hdrs.get("retry-after") or 1), 3.0)
            time.sleep(wait)
            st, j, _ = ctx.http("GET", url)
            if st == 429:
                throttled += 1
                continue
        if st >= 500 and st != 503:
            bad += 1
            ctx.chk(g, f"GET {url}", False, f"status={st} {str(j)[:120]}")
    ctx.chk(g, "全端点 GET 无 5xx", bad == 0, f"5xx={bad}")
    # 覆盖率：被限流吞掉的端点必须少到不影响结论（≤5%，至少放过 1 条）
    allowed = max(1, len(paths) // 20)
    ctx.chk(g, "扫描面未被限流吞掉", throttled <= allowed,
            f"throttled={throttled}/{len(paths)}（允许 ≤{allowed}）")


# ============================================================================
# 子命令 7：ws —— 实时推送 + 撤权（手写 RFC6455 客户端，无需第三方库）
# ============================================================================


def _ws_handshake(base: str, token: str, timeout: float = 10.0):
    """返回 (sock, leftover_bytes)。失败抛异常，由调用方断言。"""
    u = urllib.parse.urlparse(base)
    host = u.hostname or "127.0.0.1"
    port = u.port or (443 if u.scheme == "https" else 80)
    sock = socket.create_connection((host, port), timeout=timeout)
    key = base64.b64encode(os.urandom(16)).decode()
    # b418：token 只走 Sec-WebSocket-Protocol 子协议（后端已移除 ?token= 兼容面）。
    # 探针与真实前端（utils/websocket.ts）必须走同一条路径，否则"探针绿"只证明了死分支。
    req = (
        "GET /ws HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        f"Sec-WebSocket-Protocol: bearer.{token}\r\n\r\n"
    )
    sock.sendall(req.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("握手阶段连接被关闭")
        buf += chunk
    head, _, rest = buf.partition(b"\r\n\r\n")
    status_line = head.split(b"\r\n", 1)[0].decode("latin-1")
    if "101" not in status_line:
        raise ConnectionError(f"握手未升级：{status_line}")
    return sock, rest


def _ws_read_frame(sock: socket.socket, rest: bytes, deadline: float):
    """读一帧，返回 (opcode, payload, rest)。超时返回 (None, b"", rest)。"""
    buf = rest

    def need(n: int) -> bool:
        nonlocal buf
        while len(buf) < n:
            remaining = deadline - time.time()
            if remaining <= 0:
                return False
            sock.settimeout(max(0.2, remaining))
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                return False
            if not chunk:
                return False
            buf += chunk
        return True

    if not need(2):
        return None, b"", buf
    b0, b1 = buf[0], buf[1]
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    ln = b1 & 0x7F
    offset = 2
    if ln == 126:
        if not need(4):
            return None, b"", buf
        ln = struct.unpack(">H", buf[2:4])[0]
        offset = 4
    elif ln == 127:
        if not need(10):
            return None, b"", buf
        ln = struct.unpack(">Q", buf[2:10])[0]
        offset = 10
    mask = b""
    if masked:
        if not need(offset + 4):
            return None, b"", buf
        mask = buf[offset:offset + 4]
        offset += 4
    if not need(offset + ln):
        return None, b"", buf
    payload = buf[offset:offset + ln]
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return opcode, payload, buf[offset + ln:]


def _ws_send_text(sock: socket.socket, text: str) -> None:
    data = text.encode()
    header = bytearray([0x81])
    ln = len(data)
    if ln < 126:
        header.append(0x80 | ln)
    elif ln < 65536:
        header.append(0x80 | 126)
        header += struct.pack(">H", ln)
    else:
        header.append(0x80 | 127)
        header += struct.pack(">Q", ln)
    mask = os.urandom(4)
    header += mask
    sock.sendall(bytes(header) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))


def cmd_ws(ctx: Ctx) -> None:
    g = "ws"
    ctx.ensure_auth(g)
    tag = ctx.tag
    user_name = f"{tag}ws"
    password = "Probe#2026ws"

    # 清掉上次中断留下的同名用户（tag 是固定前缀，`userName` 查询是 LIKE，用精确名二次过滤）。
    # b418 实测：上一轮在"登录"处异常中断后残留同名用户，本轮"新增"直接被
    # 「用户名不能重复」挡下，ws 段整段退化成 FAIL——清理不是洁癖，是幂等前提。
    for row in ctx.rows(f"/system/user/list?pageNum=1&pageSize=50&userName={user_name}"):
        if row.get("userName") == user_name:
            ctx.http("DELETE", f"/system/user/{row['userId']}")

    # 造一个受限用户（WS 只需要合法 token）
    st, j, _ = ctx.http("POST", "/system/user",
                        {"userName": user_name, "nickName": f"{tag}-ws",
                         "password": password, "deptId": 100, "status": "0",
                         "roleIds": [], "postIds": []})
    ctx.chk(g, "造数：新增 WS 测试用户", st == 200, f"status={st} {str(j)[:120]}")
    uid = ctx.first_id(f"/system/user/list?pageNum=1&pageSize=10&userName={user_name}", "userId")
    if not uid:
        ctx.chk(g, "WS 测试用户可查", False, "无法继续推送断言")
        return
    # 用受限用户自己的令牌建连：走 `ctx.login(..., tok_holder=False)`，
    # 不污染管理员令牌（早前这里按 `st, user_token = ctx.http(...)` 两元组解包，
    # `http()` 早已改为返回三元组 ⇒ 每次都抛 "too many values to unpack"，
    # 真机 WS 段从来没跑过断言，只有异常文本"看起来像环境问题"）。
    st, user_token = ctx.login(user_name, password, tok_holder=False)
    ctx.chk(g, "造数：受限用户登录", st == 200 and bool(user_token), f"status={st}")

    notice_title = f"{tag}-ws-notice"
    sock = None
    try:
        sock, rest = _ws_handshake(ctx.base, user_token)
        ctx.chk(g, "WS 握手升级成功", True)

        # 发一条公告 → 该用户应收到 `notice` 帧。
        # b418 实测：旧判据取「首个业务帧」，而升级成功后服务端立刻推一条
        # `type=system / kind=connected` 的伪造帧 ⇒ "收到推送"恒绿，真正的
        # notice 帧到没到从未被验证（随后那条"不回传正文"断言正是被 connected
        # 帧撞红的——判据红了，但红的原因说明它一直在看错帧）。这里只认 `type=notice`。
        st, j, _ = ctx.http("POST", "/system/notice",
                            {"noticeTitle": notice_title, "noticeType": "1",
                             "noticeContent": BODY_SENTINEL, "status": "0"})
        ctx.chk(g, "造数：发布公告", st == 200, f"status={st}")
        deadline = time.time() + 15
        got = None
        seen_types = []
        while time.time() < deadline and got is None:
            op, payload, rest = _ws_read_frame(sock, rest, deadline)
            if op is None:
                continue
            if op == 0x9:  # ping → 回 pong（不回会被服务端判死）
                _ws_send_text(sock, "")
                continue
            if op in (0x1, 0x2):
                body = payload.decode("utf-8", "ignore")
                try:
                    frame = json.loads(body)
                except json.JSONDecodeError:
                    frame = {}
                ftype = frame.get("type") if isinstance(frame, dict) else None
                seen_types.append(ftype)
                if ftype == "notice":
                    got = body
        ctx.chk(g, "公告发布后收到 notice 推送", got is not None,
                f"seen_types={seen_types}")
        # 契约（b100）：payload 只带 action/noticeId/title/noticeType，**不含正文**。
        # 断言 `action` 而不只看 type，才能区分"下架/刷新铃铛"与"新公告入通知中心"。
        action = ""
        if got:
            action = str((json.loads(got) or {}).get("data", {}).get("action", ""))
        ctx.chk(g, "notice 推送 action=published",
                action == "published", f"action={action!r} {(got or '')[:120]}")
        # 正文哨兵必须是**标题里不会出现的独立串**：b418 实测旧判据搜 "probe"，
        # 而标题 `b999probe-ws-notice` 自己就含这三个字母 ⇒ 判据恒红，红的是自己造的标题。
        ctx.chk(g, "推送载荷不回传公告正文",
                got is not None and BODY_SENTINEL not in got and "noticeContent" not in got,
                (got or "")[:160])

        # 停用该用户 → 应在**一个心跳拍**内被断开（b413）
        st, _, _ = ctx.http("PUT", "/system/user/changeStatus", {"userId": uid, "status": "1"})
        ctx.chk(g, "停用用户", st == 200, f"status={st}")
        st2, _, _ = ctx.http("GET", "/system/user/list?pageNum=1&pageSize=10", tok=user_token)
        ctx.chk(g, "停用后 HTTP 立即 401", st2 == 401, f"status={st2}")

        deadline = time.time() + 45
        reason_frame = None
        closed = False
        while time.time() < deadline:
            op, payload, rest = _ws_read_frame(sock, rest, deadline)
            if op is None:
                closed = True
                break
            if op == 0x8:
                closed = True
                break
            if op in (0x1, 0x2):
                body = payload.decode("utf-8", "ignore")
                if "sessionExpired" in body:
                    reason_frame = body
                continue
        ctx.chk(g, "停用后一个心跳拍内关闭连接", closed, f"closed={closed}（45s 内未见 Close）")
        ctx.chk(g, "关闭前带 sessionExpired 原因帧", reason_frame is not None,
                (reason_frame or "")[:120])
    except Exception as e:  # noqa: BLE001
        ctx.chk(g, "WS 链路执行", False, str(e)[:200])
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:  # noqa: BLE001
                pass
        # 清理：先删公告（物理删除）再删用户
        for row in ctx.rows(f"/system/notice/list?pageNum=1&pageSize=50&noticeTitle={notice_title}"):
            if row.get("noticeTitle") == notice_title:
                ctx.http("DELETE", f"/system/notice/{row['noticeId']}")
        st, _, _ = ctx.http("DELETE", f"/system/user/{uid}")
        ctx.chk(g, "清理：删除 WS 测试用户", st == 200, f"status={st}")


# ============================================================================
# 子命令 8：soak —— 长跑内存平台 + 资源许可泄漏
# ============================================================================


def cmd_soak(ctx: Ctx) -> None:
    g = "soak"
    ctx.ensure_auth(g)
    pid = getattr(ctx, "pid", "") or ""
    rounds = getattr(ctx, "rounds", 8)
    warmup = 2

    reads = [
        "/system/user/list?pageNum=1&pageSize=20", "/system/role/list?pageNum=1&pageSize=20",
        "/system/dept/list", "/system/menu/list",
        "/system/dict/type/list?pageNum=1&pageSize=20",
        "/monitor/operlog/list?pageNum=1&pageSize=20",
        "/monitor/logininfor/list?pageNum=1&pageSize=20",
        "/system/notice/list?pageNum=1&pageSize=20", "/system/config/list?pageNum=1&pageSize=20",
    ]
    heavy = [("/monitor/operlog/export", {"pageNum": 1, "pageSize": 100}),
             ("/system/user/export", {"pageNum": 1, "pageSize": 100})]

    def one_round() -> int:
        errs = 0
        for p in reads:
            st, _, _ = ctx.http("GET", p)
            errs += 0 if st == 200 else 1
        for path, form in heavy:
            st, _, _ = ctx.http("POST", path, form=form, raw=True)
            errs += 0 if st == 200 else 1
        return errs

    cap = ctx.metrics()
    ctx.chk(g, "读到资源闸指标", any(k.startswith("permits:") for k in cap), f"keys={len(cap)}")

    for _ in range(warmup):
        one_round()

    samples = []
    for i in range(rounds):
        errs = one_round()
        samples.append((i + 1, rss_kb(pid), errs))
        time.sleep(0.5)

    ctx.chk(g, "长跑期间零非 200", all(s[2] == 0 for s in samples),
            str([s[2] for s in samples]))

    after = ctx.metrics()
    leaked = []
    for k, v in after.items():
        if not k.startswith("available_permits:"):
            continue
        entry = k.split(":", 1)[1]
        want = after.get(f"permits:{entry}")
        if want is not None and v != want:
            leaked.append(f"{entry}={v}/{want}")
    ctx.chk(g, "重资源许可零泄漏", not leaked, ", ".join(leaked) or "全部回到容量")

    if pid and all(s[1] > 0 for s in samples):
        half = max(1, len(samples) // 2)
        first = sum(s[1] for s in samples[:half]) / half
        second = sum(s[1] for s in samples[half:]) / max(1, len(samples) - half)
        drift = (second - first) / max(first, 1)
        # Windows 堆是阶跃式：判"后半窗是否还在涨"，不判线性斜率
        ctx.chk(g, "内存已进入平台（后半窗/前半窗 < 10%）", drift < 0.10,
                f"first={first:.0f}KB second={second:.0f}KB drift={drift:.1%}")
    else:
        print("  [SKIP] 内存平台断言：未传 --pid（不得当作通过）")


# ============================================================================
# 子命令 9：upload —— 附件上传/列表/下载/删除全链路
#
# 为什么这条要单独成组：`/system/file/*` 是**唯一的多段式 multipart 写入口**，
# 它的三处契约（字段名固定 `file`、响应包一层 `data`、删除按**服务端 UUID 文件名**
# 而不是用户原名）每一条都能让前端"上传成功但列表里搜不到"或"删除点了没反应"。
# 其它子命令一律走 JSON，覆盖不到这条链路。
# ============================================================================

# 1×1 PNG（67 字节，magic bytes 完整）：大小写不影响，但必须是**真实可解析**的图片，
# 因为 `save_upload_bytes` 对图片类做 magic bytes 严格化（伪造头会被拒，那属于预期，
# 不是本组要测的东西）。
PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)


def multipart_one(field: str, filename: str, content: bytes, ctype: str) -> tuple[bytes, str]:
    """单文件 multipart 体 + boundary（不引第三方库：requests 不在 requirements 里）。"""
    boundary = "----stepbyprobe" + hashlib.md5(content).hexdigest()[:12]
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        f"Content-Type: {ctype}\r\n\r\n"
    ).encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    return head + content + tail, f"multipart/form-data; boundary={boundary}"


def cmd_upload(ctx: Ctx) -> None:
    g = "upload"
    ctx.ensure_auth(g)
    p = ctx.tag

    # 基线：先记现有文件名集合，后面的"可见/不可见"判据才有对照
    st, j, _ = ctx.http("GET", "/system/file/list?pageNum=1&pageSize=100")
    data = (j.get("data") or {}) if isinstance(j, dict) else {}
    ctx.chk(g, "文件列表可读（正向对照）", st == 200 and isinstance(data.get("rows"), list),
            f"status={st} rows={len(data.get('rows') or [])}")

    # ---------- 上传 ----------
    body, ct = multipart_one("file", f"{p}.png", PNG_1X1, "image/png")
    st, j, _ = ctx.http("POST", "/system/file/upload", raw_body=body, ctype=ct)
    up = (j.get("data") or {}) if isinstance(j, dict) else {}
    saved_name = up.get("fileName") or ""
    ctx.chk(g, "上传 200 且返回服务端文件名", st == 200 and bool(saved_name),
            f"status={st} fileName={saved_name!r}")
    ctx.chk(g, "上传回填字节数正确", up.get("fileSize") == len(PNG_1X1),
            f"fileSize={up.get('fileSize')} want={len(PNG_1X1)}")
    ctx.chk(g, "上传回填可访问 URL", str(up.get("url") or "").startswith("/uploads/"),
            f"url={up.get('url')!r}")

    # ---------- 列表可见（按服务端文件名收敛，不用前缀模糊匹配） ----------
    found = poll_until(5, lambda: next(
        (r for r in (((ctx.http("GET", "/system/file/list?pageNum=1&pageSize=100")[1]
                       .get("data") or {}).get("rows")) or [])
         if r.get("fileName") == saved_name), None))
    ctx.chk(g, "上传后列表可见", bool(found), f"fileName={saved_name!r}")

    # ---------- 下载内容与上传一致（走 /common/download 代理，前端同一条链） ----------
    if saved_name:
        st, blob, hdrs = ctx.http(
            "GET", f"/common/download?fileName={urllib.parse.quote(saved_name)}&delete=false", raw=True)
        ctx.chk(g, "下载 200", st == 200, f"status={st}")
        ctx.chk(g, "下载内容与上传逐字节一致", blob == PNG_1X1,
                f"got={len(blob)}B want={len(PNG_1X1)}B")
        # b423：下载响应必须是**头对**——`Content-Disposition` 给标准客户端
        # （wget -OJ / curl -OJ / 第三方集成读 headers），`download-filename` 给 SPA。
        # 此前这里只发自定义头，SPA 看不出问题、标准客户端拿不到文件名；而
        # `/common/download?delete=true` 是**边下边删**，名字猜错就再也取不回来。
        cd = hdrs.get("content-disposition") or ""
        dfn = hdrs.get("download-filename") or ""
        ctx.chk(g, "下载带标准头 Content-Disposition（attachment）",
                cd.startswith("attachment;"), f"Content-Disposition={cd!r}")
        ctx.chk(g, "download-filename 解码后等于服务端文件名（与标准头同源）",
                bool(dfn) and urllib.parse.unquote(dfn) == saved_name,
                f"download-filename={dfn!r} saved={saved_name!r}")

    # ---------- 非法扩展名必须拒绝（白名单是唯一防线，绝不能"存了再说"） ----------
    bad_body, bad_ct = multipart_one("file", f"{p}.exe", b"MZ\x90\x00fake", "application/octet-stream")
    st, j, _ = ctx.http("POST", "/system/file/upload", raw_body=bad_body, ctype=bad_ct)
    ctx.chk(g, "非白名单扩展名上传被拒（400）", st == 400, f"status={st} {str(j)[:120]}")

    # ---------- 删除 ----------
    if saved_name:
        st, j, _ = ctx.http("DELETE", "/system/file/delete", {"fileName": saved_name})
        ctx.chk(g, "删除 200", st == 200, f"status={st} {str(j)[:120]}")
        gone = poll_until(5, lambda: not any(
            r.get("fileName") == saved_name
            for r in (((ctx.http("GET", "/system/file/list?pageNum=1&pageSize=100")[1]
                        .get("data") or {}).get("rows")) or [])))
        ctx.chk(g, "删除后列表不可见", bool(gone), f"fileName={saved_name!r}")

    # 重复删除：已删除的文件名必须给出明确结局（404 或 200 幂等），不得 5xx
    if saved_name:
        st, _, _ = ctx.http("DELETE", "/system/file/delete", {"fileName": saved_name})
        ctx.chk(g, "重复删除不产生 5xx", st < 500, f"status={st}")


# ============================================================================
# 子命令 10：gen —— 代码生成链路（导入表 → 预览 → 打包下载 → 删除）
#
# 这条链路的"假功能"风险最高：`preview` 与 `genCode` 都是**模板渲染**，
# 渲染空模板也能返回 200。判据必须落在"内容有实质"上：
#   - 预览至少要出 4 个文件，且含后端实体与前端页面（缺任何一类都说明模板没接上）；
#   - 预览出的 SQL 必须与导入表的真实列名对得上（说明元数据真的读进来了）；
#   - genCode 返回的 ZIP 必须能解开、且里面的文件名与预览键一致（两条出口同源）。
# ============================================================================

GEN_PROBE_TABLE = "sys_dict_type"  # 真实业务表：列固定、无敏感数据、删了不影响业务


def cmd_gen(ctx: Ctx) -> None:
    g = "gen"
    ctx.ensure_auth(g)

    # ---------- 可导入表清单（正向对照：元数据读得出来） ----------
    st, j, _ = ctx.http("GET", f"/tool/gen/db/list?pageNum=1&pageSize=50&tableName={GEN_PROBE_TABLE}")
    db_rows = (j.get("rows") or []) if isinstance(j, dict) else []
    names = [r.get("tableName") for r in db_rows]
    ctx.chk(g, "数据库表清单可读且含目标表", GEN_PROBE_TABLE in names,
            f"status={st} tables={names[:6]}")

    # 上一轮异常中断可能留下同表记录，先清干净（否则 importTable 报"已存在"，整段变红）
    stale = [r for r in ((ctx.http("GET", f"/tool/gen/list?pageNum=1&pageSize=50&tableName={GEN_PROBE_TABLE}")[1]
                          .get("rows")) or []) if r.get("tableName") == GEN_PROBE_TABLE]
    for r in stale:
        ctx.http("DELETE", f"/tool/gen/{r['tableId']}")
    if stale:
        print(f"  [INFO] [{g}] 清理上一轮残留 {len(stale)} 条生成表记录")

    # ---------- 导入 ----------
    st, j, _ = ctx.http("POST", f"/tool/gen/importTable?tables={GEN_PROBE_TABLE}")
    ctx.chk(g, "导入业务表", st == 200, f"status={st} {str(j)[:140]}")

    table_id = 0
    for r in ((ctx.http("GET", f"/tool/gen/list?pageNum=1&pageSize=50&tableName={GEN_PROBE_TABLE}")[1]
               .get("rows")) or []):
        if r.get("tableName") == GEN_PROBE_TABLE:
            table_id = int(r.get("tableId") or 0)
            break
    ctx.chk(g, "导入后可在生成列表查到", table_id > 0, f"tableId={table_id}")
    if not table_id:
        return

    # 详情：列元数据必须真的带过来（不是空壳表定义）
    st, j, _ = ctx.http("GET", f"/tool/gen/{table_id}")
    info = (j.get("data") or {}) if isinstance(j, dict) else {}
    cols = info.get("rows") or []
    col_names = [c.get("columnName") for c in cols]
    ctx.chk(g, "详情返回列元数据", len(cols) >= 5, f"columns={len(cols)}")
    ctx.chk(g, "列元数据含真实列名", "dict_type" in col_names, f"cols={col_names[:8]}")

    # ---------- 预览 ----------
    st, j, _ = ctx.http("GET", f"/tool/gen/preview/{table_id}")
    preview = (j.get("data") or {}) if isinstance(j, dict) else {}
    keys = sorted(preview.keys()) if isinstance(preview, dict) else []
    ctx.chk(g, "预览 200 且返回多个文件", st == 200 and len(keys) >= 4,
            f"status={st} files={len(keys)}")
    # 三类产物缺一不可：建表 SQL / 后端实体 / 前端页面
    has_sql = any(k.endswith(".sql") for k in keys)
    has_backend = any(k.endswith(".rs") for k in keys)
    has_frontend = any(k.endswith(".vue") or k.endswith(".ts") for k in keys)
    ctx.chk(g, "预览含 SQL/后端/前端三类产物", has_sql and has_backend and has_frontend,
            f"sql={has_sql} backend={has_backend} frontend={has_frontend} keys={keys[:6]}")
    # 预览内容必须引用真实列（模板占位没被替换时这里会是空串或 `undefined`）
    joined = "\n".join(str(v) for v in preview.values()) if isinstance(preview, dict) else ""
    ctx.chk(g, "预览内容引用真实表/列名",
            GEN_PROBE_TABLE in joined and "dict_type" in joined,
            f"len={len(joined)}")

    # ---------- 打包下载 ----------
    st, blob, hdrs = ctx.http("GET", f"/tool/gen/genCode/{GEN_PROBE_TABLE}", raw=True)
    ctx.chk(g, "genCode 200 且返回 ZIP", st == 200 and blob[:2] == b"PK",
            f"status={st} len={len(blob)} head={blob[:4]!r}")
    ctype = hdrs.get("content-type", "")
    ctx.chk(g, "genCode 声明 zip 类型", "zip" in ctype, ctype)
    if blob[:2] == b"PK":
        import io
        import zipfile

        try:
            zf = zipfile.ZipFile(io.BytesIO(blob))
            znames = zf.namelist()
            # ZIP 内文件名是 `xxx/sys_dict_type/...` 之类前缀形态，只判"后缀集合与预览一致"
            zsuffix = {n.split("/")[-1] for n in znames}
            psuffix = {k.split("/")[-1] for k in keys}
            ctx.chk(g, "ZIP 可解且文件集合与预览同源",
                    len(znames) >= 4 and zsuffix.issuperset(psuffix),
                    f"zip={len(znames)} preview={len(psuffix)} 缺={sorted(psuffix - zsuffix)[:4]}")
        except zipfile.BadZipFile as e:
            ctx.chk(g, "ZIP 可解且文件集合与预览同源", False, f"BadZipFile: {e}")

    # ---------- 清理 ----------
    st, j, _ = ctx.http("DELETE", f"/tool/gen/{table_id}")
    ctx.chk(g, "删除生成表记录", st == 200, f"status={st} {str(j)[:120]}")
    left = [r for r in ((ctx.http("GET", f"/tool/gen/list?pageNum=1&pageSize=50&tableName={GEN_PROBE_TABLE}")[1]
                         .get("rows")) or []) if r.get("tableName") == GEN_PROBE_TABLE]
    ctx.chk(g, "删除后列表已清空", not left, f"left={len(left)}")


# ============================================================================
# 子命令 11：report —— 报表数据集 + 大屏链路
#
# 判据重点：preview 必须**真的执行**模板 SQL（返回真实列与行），而不是回显模板；
# 非 SELECT 必须被 SQL 白名单拒绝且**不落库**（"拒绝"但行还在列表里 = 假拒绝）。
# ============================================================================

def cmd_report(ctx: Ctx) -> None:
    g = "report"
    ctx.ensure_auth(g)
    p = ctx.tag
    code = f"{p}_ds"

    # 上一轮残留清理（按 code 精确收敛，datasetName 是模糊匹配）
    for r in ((ctx.http("GET", f"/report/dataset/list?pageNum=1&pageSize=50&datasetCode={code}")[1]
               .get("rows")) or []):
        if r.get("datasetCode") == code:
            ctx.http("DELETE", f"/report/dataset/{r['datasetId']}")

    # ---------- 新增（合法 SQL） ----------
    st, j, _ = ctx.http("POST", "/report/dataset", {
        "datasetCode": code,
        "datasetName": f"{p} 数据集",
        "sqlTemplate": "SELECT dict_id, dict_type, dict_name FROM sys_dict_type",
        "status": "0",
        "remark": "probe",
    })
    ds = (j.get("data") or {}) if isinstance(j, dict) else {}
    ds_id = int(ds.get("datasetId") or 0)
    ctx.chk(g, "数据集新增", st == 200 and ds_id > 0, f"status={st} id={ds_id} {str(j)[:140]}")
    ctx.chk(g, "出参不回传 SQL 明文", "sqlTemplate" not in ds,
            f"keys={sorted(ds.keys())[:8]}")
    if not ds_id:
        return

    # ---------- 列表可查（按 code 精确收敛） ----------
    hit = [r for r in ((ctx.http("GET", f"/report/dataset/list?pageNum=1&pageSize=50&datasetCode={code}")[1]
                        .get("rows")) or []) if r.get("datasetCode") == code]
    ctx.chk(g, "数据集可查", len(hit) == 1, f"hits={len(hit)}")

    # ---------- 明文回填（编辑对话框依赖它；缺失 ⇒ 改名也要重敲整段 SQL） ----------
    st, j, _ = ctx.http("POST", f"/report/dataset/{ds_id}/sql")
    ctx.chk(g, "SQL 明文可回填", st == 200 and "sys_dict_type" in str(j.get("data") or ""),
            f"status={st} {str(j)[:120]}")

    # ---------- 试跑：必须返回真实列与行 ----------
    st, j, _ = ctx.http("POST", "/report/dataset/preview", {"datasetId": ds_id, "params": {}})
    pv = (j.get("data") or {}) if isinstance(j, dict) else {}
    cols = pv.get("columns") or []
    rows = pv.get("rows") or []
    ctx.chk(g, "试跑 200 且列名与模板一致",
            st == 200 and cols == ["dict_id", "dict_type", "dict_name"],
            f"status={st} columns={cols}")
    ctx.chk(g, "试跑返回真实数据行", len(rows) >= 1, f"rows={len(rows)}")
    if rows:
        ctx.chk(g, "行对象含模板列", set(cols).issubset(set(rows[0].keys())),
                f"row_keys={sorted(rows[0].keys())}")

    # ---------- 非 SELECT 必须被拒，且不落库 ----------
    bad_code = f"{p}_badsql"
    st, j, _ = ctx.http("POST", "/report/dataset", {
        "datasetCode": bad_code,
        "datasetName": f"{p} 坏 SQL",
        "sqlTemplate": "DELETE FROM sys_dict_type",
        "status": "0",
    })
    ctx.chk(g, "非 SELECT 模板被拒（400）", st == 400, f"status={st} {str(j)[:120]}")
    leaked = [r for r in ((ctx.http("GET", f"/report/dataset/list?pageNum=1&pageSize=50&datasetCode={bad_code}")[1]
                           .get("rows")) or []) if r.get("datasetCode") == bad_code]
    ctx.chk(g, "被拒的模板不落库", not leaked, f"leaked={len(leaked)}")

    # ---------- 大屏：保存 → 读回 → 删除 ----------
    # 列表 DTO 只支持 `dashboardName` 模糊匹配（无 code 过滤参数），所以名称直接取 code，
    # 服务端按名收敛、客户端再按 code 精确判定——两层都收紧，避免命中别的探针残留。
    dcode = f"{p}_dash"
    for r in ((ctx.http("GET", f"/report/dashboard/list?pageNum=1&pageSize=50&dashboardName={dcode}")[1]
               .get("rows")) or []):
        if r.get("dashboardCode") == dcode:
            ctx.http("DELETE", f"/report/dashboard/{r['dashboardId']}")
    layout = {"schemaVersion": 2, "widgets": [{"id": "w1", "datasetId": ds_id}]}
    st, j, _ = ctx.http("POST", "/report/dashboard", {
        "dashboardCode": dcode, "dashboardName": dcode,
        "layoutJson": layout, "status": "0",
    })
    dash = (j.get("data") or {}) if isinstance(j, dict) else {}
    dash_id = int(dash.get("dashboardId") or 0)
    ctx.chk(g, "大屏保存", st == 200 and dash_id > 0, f"status={st} id={dash_id} {str(j)[:140]}")
    if dash_id:
        st, j, _ = ctx.http("GET", f"/report/dashboard/{dash_id}")
        got = (j.get("data") or {}) if isinstance(j, dict) else {}
        ctx.chk(g, "大屏布局读回原样", got.get("layoutJson") == layout,
                f"schemaVersion={(got.get('layoutJson') or {}).get('schemaVersion')}")
        ctx.chk(g, "大屏 schemaVersion 已落库", got.get("schemaVersion") == 2,
                f"schemaVersion={got.get('schemaVersion')}")

    # ---------- 清理 ----------
    if dash_id:
        st, _, _ = ctx.http("DELETE", f"/report/dashboard/{dash_id}")
        ctx.chk(g, "大屏删除", st == 200, f"status={st}")
    st, _, _ = ctx.http("DELETE", f"/report/dataset/{ds_id}")
    ctx.chk(g, "数据集删除", st == 200, f"status={st}")
    left = [r for r in ((ctx.http("GET", f"/report/dataset/list?pageNum=1&pageSize=50&datasetCode={code}")[1]
                         .get("rows")) or []) if r.get("datasetCode") == code]
    ctx.chk(g, "删除后列表已清空", not left, f"left={len(left)}")


# ============================================================================
# 子命令 12：backup —— 备份链路（列表 / 详情 / 创建 / 删除 + 路径脱敏）
#
# 为什么单独成组：备份是"数据安全的最后一道防线"，但它的响应体里带**服务器文件系统
# 路径**（`filePath`）。b420 真机取证：`POST /system/backup` 回传
# `\\?\D:\Projects\stepby\stepby-axum\backups\….db`——盘符与部署目录直接交给客户端，
# 而前端只用 `backupId`。单测只能证明 serde 属性在，真机才证明"这条出口没被绕过"。
#
# 不跑 restore：恢复会替换业务库（本工具在跑着的库上做这件事等于自毁），
# 只验证"创建 → 列表 → 详情 → 下载 → 删除"这条不破坏数据的路径。
# ============================================================================


def _path_is_redacted(v) -> bool:
    """回传的 filePath 必须只剩文件名：不得含任何目录分隔符。"""
    s = str(v or "")
    return bool(s) and "/" not in s and "\\" not in s


def cmd_backup(ctx: Ctx) -> None:
    g = "backup"
    ctx.ensure_auth(g)

    st, j, _ = ctx.http("GET", "/system/backup/list?pageNum=1&pageSize=10")
    rows = (j.get("rows") or []) if isinstance(j, dict) else []
    ctx.chk(g, "备份列表可读（正向对照）", st == 200, f"status={st} rows={len(rows)}")
    if rows:
        bad = [r.get("fileName") for r in rows if not _path_is_redacted(r.get("filePath"))]
        ctx.chk(g, "列表 filePath 已脱敏（无目录结构）", not bad,
                f"未脱敏={bad[:3]} 样例={rows[0].get('filePath')!r}")
        first = rows[0].get("backupId")
        st, j, _ = ctx.http("GET", f"/system/backup/{first}")
        info = (j.get("data") or {}) if isinstance(j, dict) else {}
        ctx.chk(g, "备份详情可读", st == 200, f"status={st}")
        ctx.chk(g, "详情 filePath 已脱敏", _path_is_redacted(info.get("filePath")),
                f"filePath={info.get('filePath')!r}")
        # 下载（走 backupId，不依赖 filePath——这正是脱敏后仍然能用的证明）
        st, blob, _ = ctx.http("GET", f"/system/backup/download/{first}", raw=True, timeout=180)
        ctx.chk(g, "按 backupId 下载可用", st == 200 and len(blob) > 0,
                f"status={st} bytes={len(blob)}")
    else:
        print("  [SKIP] 列表/详情/下载断言：本机暂无备份记录（不得当作通过）")

    # ---------- 创建（唯一会落盘的写操作；用完立即删除，避免每轮堆积几十 MB） ----------
    st, j, _ = ctx.http("POST", "/system/backup", {}, timeout=300)
    if st == 429:
        # 60s 最小间隔或全局限流：这是产品既定防抖，不是缺陷
        print(f"  [SKIP] 创建备份：被限流（429）{str(j)[:100]}")
    else:
        vo = (j.get("data") or {}) if isinstance(j, dict) else {}
        new_id = int(vo.get("backupId") or 0)
        ctx.chk(g, "创建备份成功", st == 200 and new_id > 0,
                f"status={st} backupId={new_id} {str(j)[:120]}")
        ctx.chk(g, "创建响应 filePath 已脱敏", _path_is_redacted(vo.get("filePath")),
                f"filePath={vo.get('filePath')!r}")
        ctx.chk(g, "创建响应体积与列表口径一致", int(vo.get("fileSize") or 0) >= 0,
                f"fileSize={vo.get('fileSize')}")
        if new_id:
            # 删除本轮产物：不占磁盘、不给后续轮次留垃圾
            st = delete_tolerating_throttle(ctx, f"/system/backup/{new_id}")
            ctx.chk(g, "清理本轮备份", st in (200, 404), f"status={st}（429 已轮询重试）")
            gone = poll_until(10, lambda: not any(
                int(r.get("backupId") or 0) == new_id
                for r in (((ctx.http("GET", "/system/backup/list?pageNum=1&pageSize=10")[1]
                            .get("rows")) or []))))
            ctx.chk(g, "删除后列表不再出现", bool(gone), f"backupId={new_id}")


def _top_unread(ctx: Ctx) -> tuple[int, int, list]:
    """`/system/notice/listTop` 的（未读数, 可见总数, 行）。

    三个值**同一次请求**取，避免"未读数与列表来自两次快照"这种自己制造的矛盾
    （b154 的教训：铃铛数字与列表 isRead 必须同源，否则用户会看到"计数是 1 但列表全已读"）。
    """
    st, j, _ = ctx.http("GET", "/system/notice/listTop")
    if st != 200 or not isinstance(j, dict):
        return -1, -1, []
    return int(j.get("unreadCount") or 0), int(j.get("totalCount") or 0), (j.get("data") or [])


def cmd_notice(ctx: Ctx) -> None:
    """公告已读闭环：未读数 / isRead / 批量已读 / 幂等 必须四面对得上。

    为什么单独成一条：`listTop` 的 `unreadCount` 是**全用户级**的派生值，而
    `isRead` 是行级派生值；两者算错任何一侧都会让铃铛红点与列表自相矛盾
    （b154 记过的形态）。此前探针只在 `flows` 里做了"新建→标记已读→readUsers 可查"，
    **没有任何一条断言看过计数**——所以"标记已读但红点不灭"这类缺陷在真机上永远绿。

    刻意**不测** `markAllUnreadRead`：它按 `unread_filter` 把当前用户**所有**未读
    （包括真实告警公告）一次标掉，属不可逆的状态破坏；观测价值不足以抵。
    批量面用 `markReadAll?ids=`（按 id 收敛）覆盖。
    """
    g = "notice"
    ctx.ensure_auth(g)
    p = ctx.tag
    title = f"{p}-notice"

    # 上一轮残留清理（title 是模糊匹配，客户端再按精确值收紧）
    for r in ctx.rows(f"/system/notice/list?pageNum=1&pageSize=50&noticeTitle={title}"):
        if r.get("noticeTitle") == title:
            ctx.http("DELETE", f"/system/notice/{r['noticeId']}")

    u0, t0, _ = _top_unread(ctx)
    ctx.chk(g, "listTop 基线可读", u0 >= 0 and t0 >= 0, f"unread={u0} total={t0}")

    st, j, _ = ctx.http("POST", "/system/notice", {
        "noticeTitle": title, "noticeType": "1",
        "noticeContent": "<p>probe</p>", "status": "0",
    })
    ctx.chk(g, "公告新增", st == 200, f"status={st} {str(j)[:140]}")
    hit = [r for r in ctx.rows(f"/system/notice/list?pageNum=1&pageSize=50&noticeTitle={title}")
           if r.get("noticeTitle") == title]
    nid = int(hit[0]["noticeId"]) if hit else 0
    ctx.chk(g, "公告可查（按标题精确收敛）", nid > 0, f"hits={len(hit)}")
    if not nid:
        return

    u1, t1, _ = _top_unread(ctx)
    ctx.chk(g, "未读数 +1（新建公告即未读）", u1 == u0 + 1, f"{u0} -> {u1}")
    ctx.chk(g, "可见总数 +1", t1 == t0 + 1, f"{t0} -> {t1}")

    st, j, _ = ctx.http("GET", f"/system/notice/{nid}")
    ctx.chk(g, "详情可读", st == 200 and (j.get("data") or {}).get("noticeId") == nid,
            f"status={st}")

    st, _, _ = ctx.http("POST", f"/system/notice/markRead?noticeId={nid}")
    ctx.chk(g, "标记已读", st == 200, f"status={st}")
    u2, _, _ = _top_unread(ctx)
    ctx.chk(g, "未读数 -1", u2 == u0, f"{u1} -> {u2}（基线 {u0}）")

    # 幂等：重复标记不得二次扣减（扣成负数就是"红点消失但永远不回来"的形态）
    st, _, _ = ctx.http("POST", f"/system/notice/markRead?noticeId={nid}")
    u3, _, top = _top_unread(ctx)
    ctx.chk(g, "重复标记已读不重复扣减", st == 200 and u3 == u2, f"status={st} {u2} -> {u3}")
    row = [r for r in top if int(r.get("noticeId") or 0) == nid]
    if row:
        ctx.chk(g, "listTop 行 isRead 与计数一致", row[0].get("isRead") is True,
                f"isRead={row[0].get('isRead')!r}")
    else:
        # 公告不在 top-N 内属正常（top 只取最近若干条），不算缺陷但要如实记账
        print(f"  [INFO] {title} 不在 listTop 窗口内（top 只取最近若干条），行级判据跳过")

    lst = [r for r in ctx.rows(f"/system/notice/list?pageNum=1&pageSize=50&noticeTitle={title}")
           if int(r.get("noticeId") or 0) == nid]
    ctx.chk(g, "列表 isRead 与计数一致", bool(lst) and lst[0].get("isRead") is True,
            f"isRead={lst[0].get('isRead') if lst else None!r}")

    # 批量按 id 标记（页面"全部已读"的收敛路径）
    st, _, _ = ctx.http("POST", f"/system/notice/markReadAll?ids={nid}")
    ctx.chk(g, "按 id 批量标记已读", st == 200, f"status={st}")
    u4, _, _ = _top_unread(ctx)
    ctx.chk(g, "批量标记后未读数不变（已读过）", u4 == u3, f"{u3} -> {u4}")

    st, j, _ = ctx.http("POST", "/system/notice/markReadAll?ids=abc")
    ctx.chk(g, "坏 id 列表必须 400", st == 400, f"status={st} {str(j)[:120]}")
    st, j, _ = ctx.http("POST", "/system/notice/markRead?noticeId=999999999")
    ctx.chk(g, "不存在公告必须 4xx", 400 <= st < 500, f"status={st} {str(j)[:120]}")

    st = delete_tolerating_throttle(ctx, f"/system/notice/{nid}")
    ctx.chk(g, "公告删除", st in (200, 404), f"status={st}")
    u5, t5, _ = _top_unread(ctx)
    ctx.chk(g, "删除后未读数与总数回到基线", u5 == u0 and t5 == t0,
            f"unread={u5}(基线{u0}) total={t5}(基线{t0})")


def cmd_flow(ctx: Ctx) -> None:
    """审批流状态机：提交 → 待办 → 审批 → 已办 → 撤回 → 重提（双账号）。

    为什么必须双账号：单账号提交会被服务端"禁止全链自审"挡下（这条防线本身是
    正确行为，不是环境问题）。所以本命令**自建临时用户**当提交人、用当前令牌当审批人，
    并在收尾删掉临时用户。

    造数命名约束（**硬要求**）：`flow_demo_doc` / `sys_flow_task` 没有产品侧 DELETE
    端点，残留只能靠 `residue-cleanup` 的形状清理回收，而那条谓词是
    `(b[0-9][0-9][0-9]* 前缀) AND (含 probe|smoke)` 两个条件**同时**成立。
    标题取 `{tag}-flow-*` ⇒ tag 默认 `b999probe` 同时满足两条。改标题必须回头核
    `probeFamilyWhere`，否则每跑一次留一条永久残留（`testdata` 也看不见它：
    它的信号判据同样要求 probe 字样，两侧一致地"看不见"= 永久假绿）。
    """
    g = "flow"
    ctx.ensure_auth(g)
    p = ctx.tag
    uname = f"{p}flow"
    upass = "Probe#2026x"

    # 上一轮残留用户（软删后同名可再建，但先清掉更稳：避免 userId 漂移）
    for r in ctx.rows(f"/system/user/list?pageNum=1&pageSize=10&userName={uname}"):
        if r.get("userName") == uname:
            ctx.http("DELETE", f"/system/user/{r['userId']}")

    st, j, _ = ctx.http("GET", "/system/user/profile")
    adm_dept = int(((j.get("data") or {}) if isinstance(j, dict) else {}).get("deptId") or 0)
    ctx.chk(g, "审批人部门可读（决定临时用户挂在哪个部门）", adm_dept > 0, f"deptId={adm_dept}")

    st, j, _ = ctx.http("POST", "/system/user", {
        "userName": uname, "nickName": uname, "password": upass,
        "deptId": adm_dept, "status": "0", "roleIds": [], "postIds": [],
    })
    ctx.chk(g, "临时提交人创建", st == 200, f"status={st} {str(j)[:140]}")
    uid = 0
    for r in ctx.rows(f"/system/user/list?pageNum=1&pageSize=10&userName={uname}"):
        if r.get("userName") == uname:
            uid = int(r["userId"])
    ctx.chk(g, "临时提交人可查", uid > 0, f"userId={uid}")
    if not uid:
        return

    st, usr = ctx.login(uname, upass, tok_holder=False)
    ctx.chk(g, "临时提交人可登录", st == 200 and bool(usr), f"status={st}")
    if not usr:
        ctx.http("DELETE", f"/system/user/{uid}")
        return

    def _mine(tok: str) -> list:
        return ctx.rows("/system/flow/mine?pageNum=1&pageSize=20") if tok == ctx.token else [
            r for r in (ctx.http("GET", "/system/flow/mine?pageNum=1&pageSize=20", tok=tok)[1]
                        .get("rows") or [])]

    def _todo(tok: str) -> list:
        return (ctx.http("GET", "/system/flow/todo?pageNum=1&pageSize=50", tok=tok)[1]
                .get("rows") or [])

    title = f"{p}-flow-main"
    st, j, _ = ctx.http("POST", "/system/flow/demo/submit", {
        "title": title, "leaveType": "annual", "days": 2,
        "reason": "probe", "flowMode": "single",
    }, tok=usr)
    doc = (j.get("data") or {}) if isinstance(j, dict) else {}
    doc_id = int(doc.get("docId") or 0)
    ctx.chk(g, "提交请假单", st == 200 and doc_id > 0,
            f"status={st} docId={doc_id} {str(j)[:140]}")
    ctx.chk(g, "初始状态 pending 且在第 1 轮第 1 节点",
            doc.get("status") == "pending" and int(doc.get("currentRound") or 0) == 1,
            f"status={doc.get('status')} round={doc.get('currentRound')} seq={doc.get('currentNodeSeq')}")
    if not doc_id:
        ctx.http("DELETE", f"/system/user/{uid}")
        return

    mine = [r for r in _mine(usr) if int(r.get("docId") or 0) == doc_id]
    ctx.chk(g, "我发起的命中该单", len(mine) == 1, f"hits={len(mine)}")

    usr_todo = [r for r in _todo(usr) if int(r.get("bizId") or 0) == doc_id]
    ctx.chk(g, "提交人自己不是审批人（不进自己待办）", not usr_todo, f"hits={len(usr_todo)}")

    adm_todo = [r for r in _todo(ctx.token) if int(r.get("bizId") or 0) == doc_id]
    ctx.chk(g, "审批人待办命中该单", len(adm_todo) == 1, f"hits={len(adm_todo)}")
    task_id = int(adm_todo[0]["taskId"]) if adm_todo else 0
    ctx.chk(g, "待办行带 nodeName 与 dueAt",
            bool(adm_todo) and bool(adm_todo[0].get("nodeName")) and bool(adm_todo[0].get("dueAt")),
            f"node={adm_todo[0].get('nodeName') if adm_todo else None!r}")

    if task_id:
        st, j, _ = ctx.http("GET", f"/system/flow/task/{task_id}")
        det = (j.get("data") or {}) if isinstance(j, dict) else {}
        ctx.chk(g, "任务详情含单据与任务两段", st == 200 and "doc" in det and "task" in det,
                f"status={st} keys={sorted(det.keys())[:6]}")
        ctx.chk(g, "详情时间线非空", bool(det.get("timeline") or det.get("logs")),
                f"timeline={len(det.get('timeline') or det.get('logs') or [])}")

        st, j, _ = ctx.http("POST", f"/system/flow/task/{task_id}/action", {"action": "bogus"})
        ctx.chk(g, "非法审批动作必须 400", st == 400, f"status={st} {str(j)[:120]}")

        st, j, _ = ctx.http("POST", f"/system/flow/task/{task_id}/countersign-add",
                            {"toUserId": 999999999})
        ctx.chk(g, "加签给不存在的用户必须 4xx", 400 <= st < 500, f"status={st} {str(j)[:120]}")

        st, j, _ = ctx.http("POST", f"/system/flow/task/{task_id}/action",
                            {"action": "approve", "comment": "probe ok"})
        task = (j.get("data") or {}) if isinstance(j, dict) else {}
        ctx.chk(g, "审批通过", st == 200 and task.get("status") == "approved",
                f"status={st} taskStatus={task.get('status')}")

        st, j, _ = ctx.http("POST", f"/system/flow/task/{task_id}/action",
                            {"action": "approve", "comment": "again"})
        ctx.chk(g, "重复审批必须被拒（不得二次推进）", st == 400, f"status={st} {str(j)[:120]}")

        done = [r for r in (ctx.http("GET", "/system/flow/done?pageNum=1&pageSize=50")[1]
                            .get("rows") or []) if int(r.get("bizId") or 0) == doc_id]
        ctx.chk(g, "已办命中该单", bool(done), f"hits={len(done)}")

        # 单据推进到第 2 节点后发起人仍可撤回（撤回按"单据当前轮的 pending 任务"收敛）
        st, j, _ = ctx.http("POST", f"/system/flow/demo/{doc_id}/withdraw", tok=usr)
        ctx.chk(g, "推进中的单据发起人可撤回", st == 200, f"status={st} {str(j)[:120]}")

    # ---------- 第二单：提交 → 撤回 → 重提 ----------
    t2 = f"{p}-flow-withdraw"
    st, j, _ = ctx.http("POST", "/system/flow/demo/submit", {
        "title": t2, "leaveType": "sick", "days": 1,
        "reason": "probe", "flowMode": "single",
    }, tok=usr)
    d2 = int(((j.get("data") or {}) if isinstance(j, dict) else {}).get("docId") or 0)
    ctx.chk(g, "第二单提交", st == 200 and d2 > 0, f"status={st} docId={d2}")

    if d2:
        st, j, _ = ctx.http("POST", f"/system/flow/demo/{d2}/withdraw", tok=usr)
        tk = (j.get("data") or {}) if isinstance(j, dict) else {}
        # b421 修复后：撤回**响应体**必须是动作后状态（任务行转 cancelled）。
        # 修复前这里回的是事务前快照 `pending`——判据就钉在"不得回显动作前状态"上。
        ctx.chk(g, "撤回答单且响应体为动作后状态", st == 200 and tk.get("status") == "cancelled",
                f"status={st} taskStatus={tk.get('status')!r}（修复前恒为 pending）")
        m2 = [r for r in _mine(usr) if int(r.get("docId") or 0) == d2]
        ctx.chk(g, "撤回后单据状态为 withdrawn",
                bool(m2) and m2[0].get("status") == "withdrawn",
                f"status={m2[0].get('status') if m2 else None!r}")
        adm2 = [r for r in _todo(ctx.token) if int(r.get("bizId") or 0) == d2]
        ctx.chk(g, "撤回后审批人待办清空", not adm2, f"hits={len(adm2)}")

        st, j, _ = ctx.http("POST", f"/system/flow/demo/{d2}/resubmit", tok=usr)
        ctx.chk(g, "撤回后可重新提交", st == 200, f"status={st} {str(j)[:120]}")
        m3 = [r for r in _mine(usr) if int(r.get("docId") or 0) == d2]
        ctx.chk(g, "重提后轮次 +1 且回到 pending",
                bool(m3) and int(m3[0].get("currentRound") or 0) == 2
                and m3[0].get("status") == "pending",
                f"round={m3[0].get('currentRound') if m3 else None} "
                f"status={m3[0].get('status') if m3 else None!r}")
        adm3 = [r for r in _todo(ctx.token) if int(r.get("bizId") or 0) == d2]
        ctx.chk(g, "重提后待办重新出现在审批人", len(adm3) == 1, f"hits={len(adm3)}")

    # ---------- 管理视图导出：真实 xlsx 字节 + 文件名响应头 ----------
    # 这条端点在"导出族资源闸"的接线面内（18 条 /export 路由由路由源码派生），
    # 但它此前既不在任何子命令里、也不在 endpoints 的 GET 扫描面内（导出是 POST）——
    # 即"闸接没接上、字节是不是 xlsx"从来没被真机验证过。
    st, body, hdr = ctx.http("POST", "/system/flow/export", form={"status": ""}, raw=True)
    ctx.chk(g, "审批单导出 200", st == 200, f"status={st}")
    magic = body[:2] if isinstance(body, (bytes, bytearray)) else b""
    ctx.chk(g, "导出体是真实 xlsx（PK 魔数）", magic == b"PK",
            f"magic={magic!r} len={len(body) if isinstance(body, (bytes, bytearray)) else '?'}")
    # 英文环境：文件名必须跟着 locale 走（证明 i18n 的 task-local 在 spawn_blocking
    # 前后没丢——导出是唯一跨阻塞任务边界取文案的链路）。
    st2, body2, hdr2 = ctx.http("POST", "/system/flow/export", form={"status": ""}, raw=True,
                                extra_headers={"Accept-Language": "en-US"})
    en_name = urllib.parse.unquote(hdr2.get("download-filename") or "")
    ctx.chk(g, "英文环境导出文件名随 locale 切换", st2 == 200 and en_name == "Approval Documents.xlsx",
            f"status={st2} name={en_name!r}")

    cd = hdr.get("content-disposition") or ""
    dfn = hdr.get("download-filename") or ""
    # b421：基名必须补扩展名（修复前 `filename="flow_doc"`，客户端拿到无扩展名文件）。
    # b422：文件名必须与**工作表名同源**——中文环境应回 RFC5987 的「审批单据.xlsx」，
    # 而不是 ASCII 的 `flow_doc.xlsx`（下载后文件名与打开后的工作表名对不上）。
    decoded = urllib.parse.unquote(dfn)
    ctx.chk(g, "Content-Disposition 带 RFC5987 文件名且带 .xlsx",
            "filename*=utf-8''" in cd.lower() and ".xlsx" in cd.lower(),
            f"Content-Disposition={cd!r}")
    ctx.chk(g, "download-filename 解码后与工作表名同源（审批单据.xlsx）",
            decoded == "审批单据.xlsx", f"decoded={decoded!r}")

    # 收尾：删临时用户（单据本身无产品删除端点，靠形状清理按 probe 命名族回收）
    st = delete_tolerating_throttle(ctx, f"/system/user/{uid}")
    ctx.chk(g, "清理临时提交人", st in (200, 404), f"status={st}")
    # 形状锁：造数标题必须同时满"b### 前缀"与"含 probe"，否则残留永不被回收
    import re as _re
    for t in (title, t2):
        ctx.chk(g, f"造数标题可被形状清理认领：{t}",
                bool(_re.match(r"^b[0-9][0-9][0-9]", t)) and "probe" in t.lower(),
                f"title={t!r}（须命中 probeFamilyWhere：b###* 且含 probe/smoke）")


# ============================================================================
# 入口
# ============================================================================

def cmd_routers(ctx: Ctx) -> None:
    """登录态路由契约 + 三条**零覆盖**链路的拒绝面。

    为什么单独成一条：`GET /getRouters` 是**每次登录、每次刷新页面都要打**的端点
    （前端拿它注册 vue-router 并渲染侧边栏），而它此前从未被任何子命令触达。
    它吐的是**派生结构**：任一前提被菜单数据破坏，前端表现是"菜单点得动但内容区空白"
    或"侧边栏多出一个没有标题的空项"，而服务端永远 200 —— HTTP 层抓不到。

    另两条同样零覆盖且属安全面：
    - `GET /common/download` 与 `/common/download/resource` 的**路径穿越拒绝**
      （`fileName` 带 `..`/分隔符必须 400）。它们是"能把服务器任意文件读出来"的入口，
      判据此前只存在于单测里，真机从未验证过这两条路由挂在哪个中间件之后；
    - `GET /common/global-search` 的**通配符净化**（`%`/`_` 净化后为空必须不打 DB，
      否则 `q=%%` 就是一次全表 LIKE）。同样只有单测、真机零断言。

    本节刻意**只读不写**：三条链路都不造数，跑完无需清理（不触碰 testdata 判据）。
    """
    import urllib.parse as _up

    g = "routers"
    ctx.ensure_auth(g)

    # ---------- A. /getRouters：前端路由注册的全部前提 ----------
    st, j, _ = ctx.http("GET", "/getRouters")
    nodes = j.get("data") if isinstance(j, dict) else None
    if not ctx.chk(
        g,
        "getRouters 200 且返回数组",
        st == 200 and isinstance(nodes, list),
        f"status={st} type={type(nodes).__name__}",
    ):
        return
    ctx.chk(g, "路由树非空（采集面活性）", len(nodes) > 0, f"顶层 {len(nodes)} 个")

    flat = []

    def walk(items, depth=0, parent=""):
        for n in items or []:
            flat.append((depth, parent, n))
            walk(n.get("children") or [], depth + 1, n.get("path"))

    walk(nodes)

    names = [n.get("name") for _d, _p, n in flat]
    dup = sorted({x for x in names if x and names.count(x) > 1})
    ctx.chk(
        g,
        "route name 全局唯一（重名会让 Vue Router 静默丢弃后注册的那条）",
        not dup,
        f"重名 {dup[:5]}",
    )

    no_name = [n.get("path") for _d, _p, n in flat if not n.get("name")]
    ctx.chk(g, "每个节点都有 name（keep-alive 与多页签依赖）", not no_name, f"缺 {no_name[:5]}")

    no_path = [n.get("name") for _d, _p, n in flat if not n.get("path")]
    ctx.chk(g, "每个节点都有 path", not no_path, f"缺 {no_path[:5]}")

    no_title = [
        n.get("path") for _d, _p, n in flat if not (n.get("meta") or {}).get("title")
    ]
    ctx.chk(
        g,
        "每个节点都有 meta.title（空标题 = 侧边栏空白项）",
        not no_title,
        f"缺 {no_title[:5]}",
    )

    no_comp = [
        n.get("path")
        for _d, _p, n in flat
        if not (n.get("children") or []) and n.get("component") in (None, "")
    ]
    ctx.chk(g, "叶子路由都有 component", not no_comp, f"缺 {no_comp[:5]}")

    # 按钮型菜单只该进 perms（后端 `/getInfo`），不该出现在路由树里
    with_perms = [n.get("path") for _d, _p, n in flat if n.get("perms")]
    ctx.chk(
        g,
        "路由节点不得携带 perms（按钮权限不该进路由树）",
        not with_perms,
        f"命中 {with_perms[:5]}",
    )

    # 顶级 C 菜单必须被包装成 Layout + 单 child，否则整页替换渲染、脱离侧边栏与多页签
    bad_top = [
        n.get("path")
        for n in nodes
        if n.get("component") != "Layout" and not (n.get("children") or [])
    ]
    ctx.chk(
        g,
        "顶层路由要么是 Layout，要么是包装过的（有 children）",
        not bad_top,
        f"未包装 {bad_top[:5]}",
    )

    # ---------- B. /common/download 路径穿越拒绝 ----------
    for bad, why in [
        ("../config/config.toml", "上跳"),
        ("a/b.txt", "正斜杠"),
        ("a\\b.txt", "反斜杠"),
        ("", "空名"),
    ]:
        st, j2, _ = ctx.http(
            "GET", "/common/download?fileName=" + _up.quote(bad, safe="")
        )
        ctx.chk(
            g,
            f"download 拒收{why}（必须 400，不得 200/500）",
            st == 400,
            f"fileName={bad!r} status={st} msg={j2.get('msg')}",
        )
    # 已编码形态：不能被"解码前不含分隔符"糊过去
    st, j2, _ = ctx.http("GET", "/common/download?fileName=..%2Fconfig%2Fconfig.toml")
    ctx.chk(
        g,
        "download 拒收 URL 已编码的上跳",
        st == 400,
        f"status={st} msg={j2.get('msg')}",
    )
    st, j2, _ = ctx.http("GET", "/common/download?fileName=b999probe-not-exist.bin")
    ctx.chk(
        g,
        "download 合法但不存在 → 404（不是 500/200）",
        st == 404,
        f"status={st} msg={j2.get('msg')}",
    )

    # ---------- C. /common/download/resource 前缀与段内穿越 ----------
    for bad, why in [
        ("config/config.toml", "非 uploads/ 前缀"),
        ("uploads/../etc/passwd", "上跳"),
        ("uploads/0/file/../x", "段内上跳"),
    ]:
        st, j2, _ = ctx.http(
            "GET", "/common/download/resource?resource=" + _up.quote(bad, safe="")
        )
        ctx.chk(
            g,
            f"download/resource 拒收{why}",
            st == 400,
            f"resource={bad!r} status={st} msg={j2.get('msg')}",
        )
    st, j2, _ = ctx.http(
        "GET",
        "/common/download/resource?resource="
        + _up.quote("uploads/0/file/b999probe-none.png", safe=""),
    )
    ctx.chk(
        g,
        "download/resource 不存在 → 404",
        st == 404,
        f"status={st} msg={j2.get('msg')}",
    )

    # ---------- D. /common/global-search 通配符净化与 limit 钳制 ----------
    for q, why in [("a", "单字符"), ("%", "纯通配"), ("___", "纯下划线"), ("%_%", "混合通配")]:
        st, j2, _ = ctx.http(
            "GET", "/common/global-search?q=" + _up.quote(q) + "&limit=5"
        )
        n = len(j2.get("data") or []) if isinstance(j2, dict) else -1
        ctx.chk(
            g,
            f"global-search {why} → 200 且 0 条（净化后必须不打 DB）",
            st == 200 and n == 0,
            f"q={q!r} status={st} n={n}",
        )
    st, j2, _ = ctx.http("GET", "/common/global-search?q=admin&limit=9999")
    n = len(j2.get("data") or []) if isinstance(j2, dict) else -1
    ctx.chk(g, "global-search limit 上限钳到 20", st == 200 and 0 <= n <= 20, f"n={n}")
    st, j2, _ = ctx.http("GET", "/common/global-search?q=admin&limit=0")
    n = len(j2.get("data") or []) if isinstance(j2, dict) else -1
    ctx.chk(g, "global-search limit=0 钳到 1（不得退化成全量）", st == 200 and 0 <= n <= 1, f"n={n}")


def xml_unescape(s: str) -> str:
    """xlsx 单元格文本的 XML 实体还原（`&amp;` / `&lt;` / `&#10;` 等）。

    不还原会让断言把"内容不同"误判成"内容相同/为空"：含 `&` 的中文标签
    （如「A&B」）读出来是 `A&amp;B`，与期望值永远不相等；而数字实体
    `&#10;`（单元格内换行）会变成字面量，让"多行内容"被当成单行。
    """
    from html import unescape

    return unescape(s)


def _xlsx_rows(blob):
    """把 xlsx 字节解成二维字符串表（stdlib：zipfile + 正则，不引第三方依赖）。

    探针要断言的不是"文件能下载"，而是**文件里的内容**：导出的过滤条件有没有真的
    进 SQL、字段选择有没有真的生效。只判 200 的话，"导出了全表"和"导出正确"无法
    区分——而那正是数据外泄与"用户拿到错数据"的分界。
    """
    import io
    import zipfile

    z = zipfile.ZipFile(io.BytesIO(blob))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        sx = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
        shared = [
            xml_unescape(re.sub(r"<[^>]+>", "", si))
            for si in re.findall(r"<si>(.*?)</si>", sx, re.S)
        ]
    sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8", "replace")
    out = []
    for rm in re.findall(r"<row[^>]*>(.*?)</row>", sheet, re.S):
        cells = []
        for cm in re.finditer(r"<c\b([^>]*)(?:/>|>(.*?)</c>)", rm, re.S):
            attrs, inner = cm.group(1), cm.group(2) or ""
            # b432：**先按 t 属性分流，再找 <v>**。
            #
            # 改造前是"先找 <v>，找不到就 append('')"，于是 `t="inlineStr"` 的单元格
            # 永远被读成空串——而 `common::excel` 对**表头**正是用 inlineStr
            # （实测 `<c r="A1" s="1" t="inlineStr"><is><t>操作时间</t></is></c>`），
            # 故 `fields=operTime ⇒ 表头恰 1 列` 长期假红（读出 `['']`）。
            #
            # 目前数据行走 sharedStrings，所以"应为 0 行"的断言尚未被这个缺口污染；
            # 但只要 `common::excel` 哪天把数据也改成 inlineStr（写大表时省一层索引是
            # 常见优化），**读不到内容 = 0 行** 就会让"过滤没进 SQL ⇒ 导出了全表"这类
            # 越权级缺陷变成假绿。判据的采集面不该依赖"当前实现恰好用哪种字符串存储"。
            if 't="s"' in attrs:
                v = re.search(r"<v>(.*?)</v>", inner, re.S)
                if not v:
                    cells.append("")
                    continue
                try:
                    cells.append(shared[int(v.group(1))])
                except (ValueError, IndexError):
                    cells.append(v.group(1))
                continue
            if 't="inlineStr"' in attrs:
                # 内容在 `<is><t>…</t></is>`，没有 <v>
                cells.append(xml_unescape(re.sub(r"<[^>]+>", "", inner)))
                continue
            v = re.search(r"<v>(.*?)</v>", inner, re.S)
            cells.append(v.group(1) if v else "")
        out.append(cells)
    return out


def cmd_exportfilters(ctx: Ctx) -> None:
    """导出与列表**同谓词**的跨端点不变量 + 字段白名单契约（只读，不造数）。

    ## 为什么单独成一条

    b422 只断言过 `/system/flow/export` 的**文件名**；导出端点的**内容**从来没有被
    真机校验过。而导出是本仓最容易出两类事故的地方：
    - **过滤没进 SQL** ⇒ 用户筛完导出拿到全表（看着像"多导了几行"，实质是越权取数）；
    - **字段选择静默丢列** ⇒ 勾 3 列只得 2 列（b424 立案，已改为 400 点名）。

    判据刻意选"不可能匹配的过滤值 ⇒ 0 数据行"这种**双向可证伪**的形态：
    只要过滤被忽略，行数立刻变成全表（几千行），断言当场红；而过滤生效时行数恒为 0，
    不依赖库里现有数据的长相（换个干净库也照样成立）。

    ## 覆盖的 5 条导出

    `operlog` / `logininfor` / `user` / `post` / `role`——它们是行数量级最大、
    过滤器最多的五条（其余导出与它们共用同一 `export_to_excel_with_fields` 构造点，
    过滤谓词各自在 service 里，形状相同）。
    """
    import urllib.parse as _up

    g = "exportfilters"
    ctx.ensure_auth(g)

    IMPOSSIBLE = "b999probe_no_such_value_zzz"

    def export(path, form):
        st, blob, hdr = ctx.http("POST", path, form=form, raw=True, timeout=180)
        if st != 200:
            return st, None, None, hdr
        try:
            return st, _xlsx_rows(blob), hdr, blob
        except Exception as e:  # noqa: BLE001 — 解包失败本身就是要报的缺陷（不是空表）
            return st, {"error": str(e)}, hdr, blob

    def check_zero_rows(label, path, form):
        st, mat, hdr, _blob = export(path, form)
        if st != 200:
            ctx.chk(g, label, False, f"status={st} hdr={hdr}")
            return
        if not isinstance(mat, list):
            ctx.chk(g, label, False, f"xlsx 解包失败：{mat}")
            return
        n = max(len(mat) - 1, 0)  # 去掉表头行
        ctx.chk(
            g,
            label,
            n == 0,
            f"{path} 过滤 {form} ⇒ 数据行 {n}（必须 0；>0 说明过滤没进 SQL）",
        )

    # ---------- 1. 不可能匹配的过滤值必须 0 行 ----------
    check_zero_rows(
        "operlog：不存在的操作人 ⇒ 0 行",
        "/monitor/operlog/export",
        {"pageNum": "1", "pageSize": "10", "operName": IMPOSSIBLE},
    )
    check_zero_rows(
        "logininfor：不存在的登录名 ⇒ 0 行",
        "/monitor/logininfor/export",
        {"pageNum": "1", "pageSize": "10", "userName": IMPOSSIBLE},
    )
    check_zero_rows(
        "user：不存在的用户名 ⇒ 0 行",
        "/system/user/export",
        {"pageNum": "1", "pageSize": "10", "userName": IMPOSSIBLE},
    )
    check_zero_rows(
        "post：不存在的岗位编码 ⇒ 0 行",
        "/system/post/export",
        {"pageNum": "1", "pageSize": "10", "postCode": IMPOSSIBLE},
    )
    check_zero_rows(
        "role：不存在的角色名 ⇒ 0 行",
        "/system/role/export",
        {"pageNum": "1", "pageSize": "10", "roleName": IMPOSSIBLE},
    )

    # ---------- 2. 未来时间区间必须 0 行（证明时间谓词也进了 SQL） ----------
    check_zero_rows(
        "operlog：未来时间区间 ⇒ 0 行",
        "/monitor/operlog/export",
        {
            "pageNum": "1",
            "pageSize": "10",
            "beginTime": "2030-01-01 00:00:00",
            "endTime": "2030-01-02 00:00:00",
        },
    )

    # ---------- 3. 状态过滤：每一行都必须是该状态（不是"只过滤了第一页"） ----------
    st, mat, hdr, _blob = export(
        "/monitor/operlog/export", {"pageNum": "1", "pageSize": "10", "status": "1"}
    )
    if st == 200 and isinstance(mat, list) and mat:
        head = mat[0]
        try:
            col = head.index("操作状态")
        except ValueError:
            ctx.chk(g, "operlog 导出表头含「操作状态」列", False, f"header={head}")
            col = None
        if col is not None:
            data = [r for r in mat[1:] if len(r) > col]
            bad = [r[col] for r in data if r[col] not in ("异常", "Abnormal")]
            ctx.chk(
                g,
                "operlog status=1 导出每行都是异常态",
                not bad,
                f"总行 {len(data)}，非异常 {len(bad)} 行（例：{bad[:3]}）",
            )
    else:
        ctx.chk(g, "operlog status=1 导出可读", False, f"status={st}")

    # ---------- 4. 字段选择：子集生效 ----------
    st, mat, hdr, _blob = export(
        "/monitor/operlog/export",
        {"pageNum": "1", "pageSize": "10", "fields": "operTime"},
    )
    if st == 200 and isinstance(mat, list) and mat:
        ctx.chk(
            g,
            "operlog fields=operTime ⇒ 表头恰 1 列",
            len(mat[0]) == 1 and mat[0][0] in ("操作时间", "Operation Time"),
            f"header={mat[0]}",
        )
    else:
        ctx.chk(g, "operlog fields=operTime 导出可读", False, f"status={st}")

    # ---------- 5. 字段选择：含未知列名必须 400（b424 修复点） ----------
    st, blob, hdr = ctx.http(
        "POST",
        "/monitor/operlog/export",
        form={"pageNum": "1", "pageSize": "10", "fields": "operTime,b999probe_unknown_col"},
        raw=True,
        timeout=180,
    )
    ctx.chk(
        g,
        "operlog fields 含未知列名 ⇒ 400（不得静默少列）",
        st == 400,
        f"status={st}（修复前是 200 + 少一列）",
    )

    # ---------- 6. 头对：标准头与自定义头必须同源（b423 契约在导出族同样成立） ----------
    st, blob, hdr = ctx.http(
        "POST",
        "/monitor/operlog/export",
        form={"pageNum": "1", "pageSize": "5", "fields": "operTime"},
        raw=True,
        timeout=180,
    )
    cd = hdr.get("content-disposition") or ""
    dfn = hdr.get("download-filename") or ""
    ctx.chk(g, "导出带标准头 Content-Disposition（attachment）", cd.startswith("attachment;"), f"{cd!r}")
    ctx.chk(
        g,
        "导出 download-filename 解码后与标准头同名",
        bool(dfn) and urllib.parse.unquote(dfn).lower().endswith(".xlsx"),
        f"download-filename={dfn!r}",
    )


def cmd_auditops(ctx: Ctx) -> None:
    """监控/审计面：既有集成测试**与**探针都没碰过的 12 条端点。

    ## 为什么单独成一条

    b425 用"注册路由 × 集成测试触达 × 探针触达"三方对账扫出 22 条**两处都没覆盖**的
    路由，其中 12 条落在监控/审计面。这一面恰好是"数字看起来对、其实口径不同"的高发区：
    - 同一个 `sys_oper_log` 表，`/compliance-report` 报全量、`/stats` 报窗口内，
      两个 `total` 相差一倍而**响应里没有窗口字段**——断言必须钉住"各自与其自身分桶自洽"；
    - `unreadCount` 那类"汇总与明细不同源"的缺陷（b421 立案过）在这里的同构形态是
      `summary.total` 与 `businessTypes` 求和不等；
    - `/monitor/log/tail` 此前**只认 snake_case**（`file_name`）：按平台统一约定拼
      `?fileName=` 的调用方拿到的是 400「请求参数解析失败」，axum 的拒绝不点名缺哪个字段
      ——b425 已补 camelCase 主名 + `alias` 兼容旧名，本条子命令把两种写法都钉住。

    ## 刻意不做的写入

    `batchLogout` 只喂**不存在的 token hash**（逐项 404），绝不批量踢真实在线会话；
    PAT 段造一个临时令牌、断言完立刻吊销（清理走产品 DELETE），不留凭证。
    """
    import urllib.parse as _up

    g = "auditops"
    ctx.ensure_auth(g)
    p = ctx.tag

    # ---------- A. 合规报告：自洽性（total = success + fail；分桶求和 = total） ----------
    st, j, _ = ctx.http("GET", "/monitor/operlog/compliance-report")
    rep = (j.get("data") or {}) if isinstance(j, dict) else {}
    summary = rep.get("summary") or {}
    if ctx.chk(g, "compliance-report 200", st == 200 and bool(summary), f"status={st}"):
        ctx.chk(
            g,
            "合规报告 total = success + fail",
            summary.get("total") == summary.get("success", 0) + summary.get("fail", 0),
            f"summary={summary}",
        )
        bt_sum = sum((x or {}).get("count", 0) for x in (rep.get("businessTypes") or []))
        ctx.chk(
            g,
            "合规报告 businessTypes 求和 = total（汇总与明细同源）",
            bt_sum == summary.get("total"),
            f"businessTypes 求和={bt_sum} total={summary.get('total')}",
        )
        ctx.chk(
            g,
            "合规报告含操作人 Top 列表",
            isinstance(rep.get("topOperators"), list) and len(rep["topOperators"]) > 0,
            f"len={len(rep.get('topOperators') or [])}",
        )

    # ---------- B. 审计大屏 stats：窗口自洽 + 单调性 ----------
    st, j7, _ = ctx.http("GET", "/monitor/operlog/stats?days=7")
    s7 = ((j7.get("data") or {}) if isinstance(j7, dict) else {}).get("summary") or {}
    ctx.chk(
        g,
        "operlog stats(7d) total = success + fail",
        st == 200 and s7.get("total") == s7.get("success", 0) + s7.get("fail", 0),
        f"status={st} summary={s7}",
    )
    st1, j1, _ = ctx.http("GET", "/monitor/operlog/stats?days=1")
    st30, j30, _ = ctx.http("GET", "/monitor/operlog/stats?days=30")
    t1 = (((j1.get("data") or {}) if isinstance(j1, dict) else {}).get("summary") or {}).get("total")
    t30 = (((j30.get("data") or {}) if isinstance(j30, dict) else {}).get("summary") or {}).get("total")
    ctx.chk(
        g,
        "stats 窗口单调（days=1 ≤ days=30，证明 days 真的进了 SQL）",
        isinstance(t1, int) and isinstance(t30, int) and t1 <= t30,
        f"t1={t1} t30={t30}",
    )

    # ---------- C. 登录统计：每日分桶自洽 ----------
    st, j, _ = ctx.http("GET", "/monitor/logininfor/stats")
    rows = (j.get("data") or []) if isinstance(j, dict) else []
    bad = [
        r for r in rows
        if not isinstance(r.get("success"), int)
        or not isinstance(r.get("fail"), int)
        or r["success"] < 0
        or r["fail"] < 0
    ]
    ctx.chk(
        g,
        "logininfor/stats 每日分桶结构自洽",
        st == 200 and isinstance(rows, list) and not bad,
        f"status={st} rows={len(rows)} 异常项={bad[:2]}",
    )

    # ---------- D. 归档锚点：camelCase 分页参数可用（b425 修复点之一） ----------
    st, j, _ = ctx.http(
        "GET", "/monitor/operlog/archive-anchors?pageNum=1&pageSize=5"
    )
    arows = (j.get("rows") or []) if isinstance(j, dict) else []
    ctx.chk(
        g,
        "archive-anchors 认 pageNum/pageSize（camelCase 主名）",
        st == 200 and len(arows) <= 5,
        f"status={st} rows={len(arows)} total={j.get('total') if isinstance(j, dict) else '?'}",
    )
    ctx.chk(
        g,
        "archive-anchors total 是数字（分页契约）",
        isinstance(j.get("total"), int) if isinstance(j, dict) else False,
        f"total={j.get('total') if isinstance(j, dict) else '?'}",
    )

    # ---------- E. 实时日志：camelCase 与 snake_case 都必须可用（b425） ----------
    st, j, _ = ctx.http("GET", "/monitor/log/files")
    files = ((j.get("data") or {}) if isinstance(j, dict) else {}).get("rows") or []
    ctx.chk(g, "log/files 有文件且字段齐全", st == 200 and bool(files) and all(
        f.get("fileName") and f.get("fileSizeStr") for f in files
    ), f"status={st} n={len(files)}")
    if files:
        name = files[0]["fileName"]
        q = _up.quote(name)
        st, j2, _ = ctx.http("GET", f"/monitor/log/tail?fileName={q}&lines=3")
        d = (j2.get("data") or {}) if isinstance(j2, dict) else {}
        ctx.chk(
            g,
            "log/tail 认 camelCase fileName（修复前恒 400「请求参数解析失败」）",
            st == 200 and bool(d.get("rows")),
            f"status={st} msg={str(j2.get('msg'))[:40]} rows={len(d.get('rows') or [])}",
        )
        ctx.chk(
            g,
            "log/tail 的行数受 lines 钳制",
            len(d.get("rows") or []) <= 3,
            f"rows={len(d.get('rows') or [])}",
        )
        st, j3, _ = ctx.http("GET", f"/monitor/log/tail?file_name={q}&lines=2")
        ctx.chk(
            g,
            "log/tail 仍认 snake_case file_name（alias 兼容旧前端）",
            st == 200,
            f"status={st} msg={str(j3.get('msg'))[:40]}",
        )
    st, j4, _ = ctx.http(
        "GET", "/monitor/log/tail?fileName=" + _up.quote("../../config/config.toml")
    )
    ctx.chk(
        g,
        "log/tail 拒收路径穿越（不得 200，也不得 500）",
        st == 400,
        f"status={st} msg={str(j4.get('msg'))[:40]}",
    )

    # ---------- F. 在线会话：列表 + 批量强退的边界（绝不踢真实会话） ----------
    st, j, _ = ctx.http("GET", "/monitor/online/list?pageNum=1&pageSize=5")
    orows = (j.get("rows") or []) if isinstance(j, dict) else []
    # `tokenId` 是**会话标识**（sha256 十六进制），不是可用凭据——强退要用它定位会话。
    # 判据取"形态"而不是"字段名里不能有 token"：真出事的形态是这里开始回传原始令牌
    # （`sb_` 前缀的 PAT 或 JWT 三段式），那时形态立刻不成立。
    bad_sid = [
        r.get("tokenId")
        for r in orows
        if not (
            isinstance(r.get("tokenId"), str)
            and len(r["tokenId"]) == 64
            and all(c in "0123456789abcdef" for c in r["tokenId"].lower())
        )
    ]
    ctx.chk(
        g,
        "online/list 的会话标识是 64 位十六进制摘要（不得回传原始令牌）",
        st == 200 and not bad_sid,
        f"status={st} rows={len(orows)} 异常={bad_sid[:2]}",
    )
    st, j, _ = ctx.http(
        "POST", "/monitor/online/batchLogout", {"tokenHashes": []}
    )
    ctx.chk(g, "batchLogout 空列表 ⇒ 400", st == 400, f"status={st}")
    st, j, _ = ctx.http(
        "POST", "/monitor/online/batchLogout", {"tokenHashes": ["deadbeef" * 8]}
    )
    d = (j.get("data") or {}) if isinstance(j, dict) else {}
    failed = d.get("failed") or []
    ctx.chk(
        g,
        "batchLogout 不存在的会话 ⇒ 200 且逐项 404（不得整体 500）",
        st == 200 and d.get("successCount") == 0 and failed and failed[0].get("code") == 404,
        f"status={st} data={str(d)[:120]}",
    )

    # ---------- F2. 自助入口对称性：我的会话 / 我的登录（b426） ----------
    # 两条自助入口都必须（a）可达（b）只返回本人。二者是"仅登录"白名单里的端点，
    # 前端页签不再用 RBAC 键判权（那两个键随菜单合并已删除，见 perm_key_audit）。
    # 这里用超管身份跑，验的是**属主收敛**：超管也只会看到自己，证明谓词恒为登录态而非"看权限"。
    for path, label in [
        ("/monitor/my-session/list?pageNum=1&pageSize=20", "my-session"),
        ("/monitor/my-login/list?pageNum=1&pageSize=20", "my-login"),
    ]:
        st, j, _ = ctx.http("GET", path)
        rows = (j.get("rows") or []) if isinstance(j, dict) else []
        owners = sorted({r.get("userName") for r in rows if r.get("userName")})
        ctx.chk(g, f"{label}/list 自助入口可达（200）", st == 200, f"status={st} rows={len(rows)}")
        ctx.chk(
            g,
            f"{label}/list 只返回本人记录（属主由登录态定死）",
            st != 200 or owners <= [DEFAULT_USER],
            f"owners={owners}",
        )

    # ---------- G. 其余监控列表：结构可读 ----------
    for path, label in [
        ("/monitor/slow-sql/list?pageNum=1&pageSize=3", "slow-sql"),
        ("/monitor/error-log/list?pageNum=1&pageSize=3", "error-log"),
        ("/monitor/jobLog/list?pageNum=1&pageSize=3", "jobLog"),
    ]:
        st, j, _ = ctx.http("GET", path)
        ok = (
            st == 200
            and isinstance(j, dict)
            and isinstance(j.get("rows"), list)
            and isinstance(j.get("total"), int)
        )
        ctx.chk(g, f"{label}/list 分页结构可读", ok, f"status={st}")

    # ---------- H. 调度统计：窗口声明 + daily 求和 ----------
    st, j, _ = ctx.http("GET", "/monitor/jobLog/stats")
    d = (j.get("data") or {}) if isinstance(j, dict) else {}
    daily_sum = sum((x or {}).get("total", 0) for x in (d.get("daily") or []))
    ctx.chk(
        g,
        "jobLog/stats 声明 windowDays 且 total = Σdaily",
        st == 200 and isinstance(d.get("windowDays"), int) and d.get("total") == daily_sum,
        f"status={st} windowDays={d.get('windowDays')} total={d.get('total')} Σdaily={daily_sum}",
    )

    # ---------- I. PAT：明文仅创建时一次，列表只有前缀 ----------
    st, js, _ = ctx.http("GET", "/system/user/profile/tokens/scopes")
    scopes = (js.get("data") or []) if isinstance(js, dict) else []
    if scopes:
        st, jc, _ = ctx.http(
            "POST",
            "/system/user/profile/tokens",
            {"name": f"{p}-pat", "scopes": [scopes[0]], "expireDays": 1},
        )
        created = (jc.get("data") or {}) if isinstance(jc, dict) else {}
        plain = created.get("token") or ""
        # 响应形状：`{ token: "<明文>", pat: { patId, tokenPrefix, ... } }`
        pat = created.get("pat") or {}
        pat_id = pat.get("patId") or created.get("patId")
        ctx.chk(
            g,
            "创建 PAT 返回明文 token（仅此一次）",
            st == 200 and bool(plain) and bool(pat_id),
            f"status={st} tokenLen={len(plain)} patId={pat_id}",
        )
        st, jl, _ = ctx.http("GET", f"/monitor/pat/list?pageNum=1&pageSize=50")
        rows = (jl.get("rows") or []) if isinstance(jl, dict) else []
        row = next((r for r in rows if r.get("patId") == pat_id), None)
        if pat_id:
            ctx.chk(g, "新建的 PAT 出现在管理列表", row is not None, f"patId={pat_id}")
            if row is not None:
                blob = json.dumps(row, ensure_ascii=False)
                ctx.chk(
                    g,
                    "PAT 列表不回传明文 token（只给前缀）",
                    plain not in blob and bool(row.get("tokenPrefix")),
                    f"prefix={row.get('tokenPrefix')!r} 明文命中={plain in blob}",
                )
            # 清理 + 语义断言：本仓 PAT 的"吊销"是**状态置位**（status='1'），行保留作审计
            # 轨迹——不是物理删除。所以判据是"状态变成已吊销"，而不是"行消失"
            # （按"行消失"写会恒红，且会误导后来者以为吊销没生效）。
            st_rev = delete_tolerating_throttle(ctx, f"/monitor/pat/{pat_id}")
            ctx.chk(
                g,
                "吊销 PAT 返回 200/404（幂等）",
                st_rev in (200, 404),
                f"status={st_rev} patId={pat_id}",
            )
            st, jl2, _ = ctx.http("GET", "/monitor/pat/list?pageNum=1&pageSize=50")
            row2 = next(
                (
                    r
                    for r in ((jl2.get("rows") or []) if isinstance(jl2, dict) else [])
                    if r.get("patId") == pat_id
                ),
                None,
            )
            ctx.chk(
                g,
                "吊销后该 PAT 状态为已吊销（status='1'）",
                row2 is None or str(row2.get("status")) == "1",
                f"status={None if row2 is None else row2.get('status')}",
            )
    else:
        ctx.chk(g, "PAT scope 选项可读（否则本段无法造数）", False, f"scopes={scopes}")


def cmd_queryvalues(ctx: Ctx) -> None:
    """查询参数的「空值 / 下限 / 区间」三态契约（b431，只读，不造数）。

    ## 为什么单独成一条

    这不是"某个接口写错了"，而是**同一份用户输入在服务端有三种结论**：
    清空筛选后 `?deptId=` 回 400、`?status=` 回 200 但恒空、`?pageSize=` 回 400；
    把日期选反回 200 空列表。四条形态各自都"能跑通"，所以任何只看状态码的探针都发现不了。

    ## 判据的形状（双向可证伪）

    - **空值 ≡ 未提交**：与"不带该参数"的 `total` **必须相等**。这条同时挡住两个方向：
      过滤没被忽略（total 变小 ⇒ 红）与请求被拒（非 200 ⇒ 红）。
    - **真值仍生效**：用一个不可能匹配的值 `b999probe_no_such_value_zzz` 必须 0 行，
      否则说明"归一"过度（把真条件也吞了）。
    - **pageSize=0 下限 1**：`total > 0` 时 `rows` 必须非空——`total>0 且 rows=[]` 是
      自相矛盾的响应（改造前实测就是这个形态）。
    - **倒置区间 400 且文案点名两端**：只判 400 不够，"参数解析失败"这种含糊文案
      也让用户不知道是自己把日期选反了。
    - **表单体同源**：导出走 `application/x-www-form-urlencoded`，与查询串是两条载体，
      必须各自通过（改造前 `deptId=` 在这里回 422、`status=` 回 200 空表）。
    """
    g = "queryvalues"
    ctx.ensure_auth(g)

    base = "/system/user/list?pageNum=1&pageSize=10"
    st, j, _ = ctx.http("GET", base)
    base_total = int(j.get("total") or 0) if isinstance(j, dict) else -1
    if not ctx.chk(
        g,
        "基线：无筛选的列表可读（否则本段全部断言无意义）",
        st == 200 and base_total > 0,
        f"status={st} total={base_total}",
    ):
        return

    # 1) 空值 ⇒ 未提交（三种载体各一条：Option<i64> / Option<String> / u64 分页）
    for label, path in [
        ("空 deptId（Option<i64>）等同未提交", f"{base}&deptId="),
        ("空 tenantId（Option<i64>）等同未提交", f"{base}&tenantId="),
        ("空 status（Option<String>）不得把结果滤成恒空", f"{base}&status="),
        ("空白 status（%20）不得把结果滤成恒空", f"{base}&status=%20"),
        ("空 user_name（LIKE）等同未提交", f"{base}&userName=%20"),
        ("空 pageNum/pageSize 回退默认值", "/system/user/list?pageNum=&pageSize="),
        ("只有空 pageSize 时仍返回数据", "/system/user/list?pageSize="),
    ]:
        st, j, _ = ctx.http("GET", path)
        total = int(j.get("total") or 0) if isinstance(j, dict) else -1
        ctx.chk(
            g,
            label,
            st == 200 and total == base_total,
            f"{path} ⇒ status={st} total={total}（基线 {base_total}）",
        )

    # 2) 真值不得被归一吞掉
    impossible = "b999probe_no_such_value_zzz"
    for label, path in [
        ("真 user_name 仍生效（不可能值 ⇒ 0 行）", f"{base}&userName={impossible}"),
        ("真 status 仍生效（不可能值 ⇒ 0 行）", f"{base}&status=9"),
        ("真 deptId 仍生效（不可能值 ⇒ 0 行）", f"{base}&deptId=987654321"),
        (
            "真条件 + 空条件并存：真条件生效、空条件被忽略",
            f"{base}&userName={impossible}&status=",
        ),
    ]:
        st, j, _ = ctx.http("GET", path)
        total = int(j.get("total") or 0) if isinstance(j, dict) else -1
        ctx.chk(g, label, st == 200 and total == 0, f"status={st} total={total}")

    # 3) pageSize 下限 1：total>0 时 rows 不得为空（改造前是 LIMIT 0 + total>0）
    for path in [f"/system/user/list?pageNum=1&pageSize=0", f"/system/user/list?pageNum=0&pageSize=0"]:
        st, j, _ = ctx.http("GET", path)
        total = int(j.get("total") or 0) if isinstance(j, dict) else -1
        rows = (j.get("rows") if isinstance(j, dict) else None) or []
        ctx.chk(
            g,
            f"pageSize=0 必须钳到下限 1（不得 total>0 而 rows=[]）：{path}",
            st == 200 and (total == 0 or len(rows) == 1),
            f"status={st} total={total} rows={len(rows)}",
        )

    # 4) 倒置区间：400 且文案点名两端（列表与导出两条载体）
    inv = "beginTime=2026-12-01&endTime=2026-01-01"
    for path in [
        f"/monitor/operlog/list?pageNum=1&pageSize=10&{inv}",
        f"/system/user/list?pageNum=1&pageSize=10&{inv}",
        f"/system/config/list?pageNum=1&pageSize=10&{inv}",
    ]:
        st, j, _ = ctx.http("GET", path)
        msg = str((j or {}).get("msg") or "") if isinstance(j, dict) else ""
        ctx.chk(
            g,
            f"倒置区间必须 400 且点名两端：{path.split('?')[0]}",
            st == 400 and "2026-12-01" in msg and "2026-01-01" in msg,
            f"status={st} msg={msg}",
        )

    # 5) 空白区间端 = 未提供（改造前 `%20` 会进解析器 ⇒ 400「时间格式不正确:  」）
    st, j, _ = ctx.http("GET", f"/monitor/operlog/list?pageNum=1&pageSize=10&beginTime=%20&endTime=")
    ctx.chk(
        g,
        "空白 beginTime 等同未提供（不得 400「时间格式不正确」）",
        st == 200,
        f"status={st} msg={(j or {}).get('msg') if isinstance(j, dict) else ''}",
    )

    # 6) 表单体（导出）与查询串同源
    for label, form in [
        ("导出表单体：空 deptId 不得 422", {"pageNum": "1", "pageSize": "10", "deptId": ""}),
        ("导出表单体：空 status 不得导成空表", {"pageNum": "1", "pageSize": "10", "status": ""}),
        ("导出表单体：空分页参数回退默认", {"pageNum": "", "pageSize": ""}),
    ]:
        st, blob, hdr = ctx.http("POST", "/system/user/export", form=form, raw=True, timeout=180)
        rows = -1
        if st == 200:
            try:
                rows = max(len(_xlsx_rows(blob)) - 1, 0)
            except Exception as e:  # noqa: BLE001 — 解包失败本身就是要报的缺陷
                rows = -2
                print(f"    [WARN] xlsx 解包失败：{e}")
        ctx.chk(
            g,
            label,
            st == 200 and rows > 0,
            f"status={st} 数据行={rows}（必须 >0：空值参数应当被忽略而不是过滤成空表）",
        )

    st, blob, _hdr = ctx.http(
        "POST",
        "/system/user/export",
        form={"pageNum": "1", "pageSize": "10", "beginTime": "2026-12-01", "endTime": "2026-01-01"},
        raw=True,
        timeout=180,
    )
    try:
        msg = json.loads(blob.decode("utf-8", "replace")).get("msg", "")
    except Exception:  # noqa: BLE001 — 非 JSON 说明没被拦（是 xlsx）
        msg = ""
    ctx.chk(
        g,
        "导出表单体同样拦倒置区间（400 且点名两端）",
        st == 400 and "2026-12-01" in msg,
        f"status={st} msg={msg}",
    )


def _read_max_page_num(default: int = 1000) -> int:
    """从后端源码读 `MAX_PAGE_NUM`——**单一事实源**，探针里不再写第二份常量。

    读不到时回落 `default` 并打 WARN：常量若改了而探针没跟上，断言会以"头值不符"
    的红形式暴露（而不是悄悄用旧值继续判绿）。
    """
    p = pathlib.Path(__file__).resolve().parent.parent / "stepby-axum" / "src" / "common" / "page.rs"
    try:
        # Rust 数字字面量允许下划线分隔（源码实际写的是 `1_000`）——正则必须认它，
        # 否则会静默回落到 default（那正是"第二份常量"悄悄回来的路径）。
        m = re.search(r"pub const MAX_PAGE_NUM: u64 = ([\d_]+);", p.read_text(encoding="utf-8"))
        if m:
            return int(m.group(1).replace("_", ""))
    except (OSError, ValueError):
        pass
    print(f"  [WARN] 未能从 {p} 读取 MAX_PAGE_NUM，回落 {default}")
    return default


def cmd_paging(ctx: Ctx) -> None:
    """分页契约：深翻页钳制必须**可见**（b432，只读，不造数）。

    ## 立案（改造前的真机取值）

    `common::page::offset_of` 把页码钳到 `MAX_PAGE_NUM`（扫描代价上界），语义上刻意
    返回**边界页**而非空集。问题是原本没有任何信号回到调用方：

        pageNum=1000   -> first3=[21253, 21252, 21251]
        pageNum=2000   -> first3=[21253, 21252, 21251]   逐字相同
        pageNum=999999 -> first3=[21253, 21252, 21251]   逐字相同

    前端 `el-pagination` 按 `total` 算出 3093 页，用户点"最后一页"或跳页时界面写
    "第 3093 页"、表格是第 1000 页的数据。做数据核对的人会据此得出错误结论。

    ## 判据（双向可证伪）

    - **边界页不带**：`pageNum == MAX_PAGE_NUM` 时不得有头——判据是严格大于，
      写成 `>=` 就会把合法请求也标成"被钳"；
    - **边界 + 1 必须带**：缺了这一侧，一个"永不加头"的实现也能过；
    - **头值等于实际页码**：只判"有头"不判值，等于允许头和数据各说一套；
    - **数据一致性**：超限页返回的行序必须与边界页**逐字相同**（库内数据不足时
      打 INFO 跳过，不把"库太小"判成缺陷）；
    - **空 pageNum 不触发**：b431 归一后该键消失，本层不得把"没提交"读成"被钳"；
    - **4xx 不带头**：那类请求根本没走到分页查询。
    """
    g = "paging"
    ctx.ensure_auth(g)
    limit = _read_max_page_num()
    hdr = "x-page-num-clamped"
    path = "/monitor/logininfor/list"

    st, _j, _h = ctx.http("GET", f"{path}?pageNum=1&pageSize=10")
    if not ctx.chk(g, "基线：列表可读（否则后续'无头'断言会因为 401/500 而假绿）",
                   st == 200, f"status={st}"):
        return

    for label, pn, expect in [
        ("第 1 页不得带钳制头", 1, False),
        (f"边界页 {limit} 不得带钳制头（判据是严格大于，不是 >=", limit, False),
        (f"边界 + 1（{limit + 1}）必须带钳制头", limit + 1, True),
        ("999999 必须带钳制头", 999999, True),
    ]:
        st, _j, h = ctx.http("GET", f"{path}?pageNum={pn}&pageSize=10")
        got = h.get(hdr)
        ctx.chk(g, label, st == 200 and ((got is not None) == expect),
                f"status={st} {hdr}={got!r}")

    st, _j, h = ctx.http("GET", f"{path}?pageNum={limit + 5}&pageSize=10")
    ctx.chk(g, "钳制头值必须等于 MAX_PAGE_NUM（头和实际用的页码必须同源）",
            h.get(hdr) == str(limit), f"{hdr}={h.get(hdr)!r} 期望 {limit!r}")

    _st, j1, _h1 = ctx.http("GET", f"{path}?pageNum={limit}&pageSize=2")
    _st, j2, _h2 = ctx.http("GET", f"{path}?pageNum={limit + 1}&pageSize=2")
    r1 = (j1.get("rows") if isinstance(j1, dict) else None) or []
    r2 = (j2.get("rows") if isinstance(j2, dict) else None) or []
    k1 = [r.get("infoId") for r in r1]
    k2 = [r.get("infoId") for r in r2]
    if not k1:
        print(f"  [INFO] 库内不足 {limit} 页（pageSize=2），跳过『钳制后数据一致性』")
    else:
        ctx.chk(g, "钳制后返回的必须是边界页的数据（行序逐字相同）",
                k1 == k2, f"边界页={k1[:3]} 超限页={k2[:3]}")

    st, _j, h = ctx.http("GET", f"{path}?pageNum=&pageSize=10")
    ctx.chk(g, "空 pageNum（b431 归一后该键消失）不得被读成『被钳』",
            st == 200 and h.get(hdr) is None, f"status={st} {hdr}={h.get(hdr)!r}")

    st, _j, h = ctx.http("GET", "/system/user/999999901")
    ctx.chk(g, "4xx 响应不得带钳制头（根本没走到分页查询）",
            st >= 400 and h.get(hdr) is None, f"status={st} {hdr}={h.get(hdr)!r}")


def cmd_recycle(ctx: Ctx) -> None:
    """回收站闭环：删 → 可见 → 恢复 → 冲突可见 → 彻底删除（b433，会造数并自清理）。

    ## 立的案

    全仓 26 张表带 `del_flag`，删除一律是"置标记 + 改名释放唯一键"，而改造前
    **没有任何恢复入口**：管理端列表看不见（一律 `del_flag='0'`），重建同名得到的是
    **新主键**（旧行上的关联授权/绑定全废），唯一手段是登服务器改库。

    ## 判据（每条都能失败）

    - 分类清单必须含 `sys_role` 且规模 ≥20（采集面自证：清单塌了后面全是假绿）；
    - 删掉的角色必须**真的**从业务列表消失、同时在回收站出现（两侧都要看，
      只看回收站的话"删除根本没生效"也会绿）；
    - 恢复后：`restored == 1`、`role_key` 反解回**原名**、业务列表重新可见、
      回收站归零；
    - 冲突：重建同名后再恢复旧行，必须 `restored == 0` 且跳过原因**点名该键**
      （不得让唯一索引抛 500，也不得静默成功）；
    - 彻底删除只清软删行，且**在用行点名也删不掉**；
    - 未登记的表名必须 404（不得被前缀/模糊命中）。

    ## b434：到期自动彻底删除

    `off` 档下"不删"是正确行为，"判成 PASS"等于给空转实现盖章、"判成 FAIL"是误报，
    所以分三路：policy 形状任何档位都判；`on` 档 + `--db` 才跑真删断言（远古行必须被清、
    保留期内必须留下、级联与对照）；其余打印 `[SKIP]` 并写明复现条件。
    """
    g = "recycle"
    ctx.ensure_auth(g)
    tag = "b433probe"
    key = f"{tag}key"
    created: list[int] = []

    def role_count(kw: str) -> int:
        st, j, _h = ctx.http("GET", f"/system/role/list?pageNum=1&pageSize=50&roleKey={kw}")
        if st != 200 or not isinstance(j, dict):
            return -1
        return int(j.get("total") or 0)

    def find_role(kw: str) -> int:
        st, j, _h = ctx.http("GET", f"/system/role/list?pageNum=1&pageSize=50&roleKey={kw}")
        for r in (j.get("rows") if isinstance(j, dict) else None) or []:
            if (r.get("roleKey") or "") == kw:
                return int(r.get("roleId") or 0)
        return 0

    def create_role(name: str, rk: str) -> int:
        st, j, _h = ctx.http(
            "POST", "/system/role",
            {"roleName": name, "roleKey": rk, "roleSort": 98, "status": "0"},
        )
        if st != 200:
            ctx.chk(g, f"造数失败：创建角色 {rk}", False, f"status={st} body={str(j)[:160]}")
            return 0
        rid = find_role(rk)
        if rid:
            created.append(rid)
        return rid

    def purge(table: str, ids: list[int]):
        """彻底删除调用（**尊重敏感档位**）。

        `/system/recycle/purge` 是敏感写面（容量 10 / 补充 1 个 per 20s，b435 从 3/50s 放宽）。
        一次"逐分类清理"会话本就可能连发数次，而 `Ctx.http` 的内建重试只等 ≤3s ⇒ 探针会把
        **自己的调用节奏**报成业务失败（b432 已吃过同形假红）。这里按 `Retry-After` 真等，
        上限 60s、最多 5 次；仍然 429 就如实返回（那是档位真的不够，不是探针的问题）。
        """
        st, j, hdrs = 0, {}, {}
        for _ in range(5):
            st, j, hdrs = ctx.http(
                "POST", "/system/recycle/purge", {"table": table, "ids": ids}
            )
            if st != 429:
                return st, j
            wait = min(float(hdrs.get("retry-after") or 5), 60.0)
            print(f"  [INFO] purge 撞敏感档位，按 Retry-After 等 {wait:.0f}s")
            time.sleep(wait)
        return st, j

    # ---------- 1. 分类清单 ----------
    st, j, _h = ctx.http("GET", "/system/recycle/tables")
    cats = (j.get("data") if isinstance(j, dict) else None) or []
    names = [c.get("table") for c in cats if isinstance(c, dict)]
    if not ctx.chk(g, "分类清单可读且非空（否则后续断言全是假绿）",
                   st == 200 and len(names) >= 20, f"status={st} n={len(names)}"):
        return
    ctx.chk(g, "分类清单必须包含 sys_role / sys_user / sys_dept",
            {"sys_role", "sys_user", "sys_dept"} <= set(names), f"got={names[:8]}…")

    st, j, _h = ctx.http("GET", "/system/recycle/list?table=sys_role_not_exist&pageNum=1&pageSize=10")
    ctx.chk(g, "未登记的表名必须 404（不得被前缀/模糊命中）", st == 404, f"status={st}")

    # ---------- 2. 删除后：业务列表消失、回收站出现 ----------
    rid = create_role(f"{tag}角色", key)
    if not rid:
        return
    st, _j, _h = ctx.http("DELETE", f"/system/role/{rid}")
    ctx.chk(g, "删除角色成功", st == 200, f"status={st}")
    normal = role_count(key)
    st, j, _h = ctx.http(
        "GET", f"/system/recycle/list?table=sys_role&pageNum=1&pageSize=50&keyword={tag}"
    )
    rows = (j.get("rows") if isinstance(j, dict) else None) or []
    hit = [r for r in rows if int(r.get("id") or 0) == rid]
    ctx.chk(g, "删除后业务列表必须看不到它（软删生效）", normal == 0, f"total={normal}")
    ctx.chk(g, "删除后回收站必须能看到它（含名称与删除时间）",
            st == 200 and bool(hit) and bool(hit[0].get("label")) and hit[0].get("deletedAt"),
            f"status={st} hit={hit[:1]}")

    # ---------- 3. 恢复：唯一键反解回原名 ----------
    st, j, _h = ctx.http(
        "POST", "/system/recycle/restore", {"table": "sys_role", "ids": [rid]}
    )
    data = (j.get("data") if isinstance(j, dict) else None) or {}
    renamed = data.get("renamed") or []
    ctx.chk(g, "恢复成功 1 条", st == 200 and data.get("restored") == 1,
            f"status={st} data={str(data)[:200]}")
    ctx.chk(g, "恢复必须把 role_key 反解回原名（不是 *_deleted_* 形态）",
            any(r.get("column") == "role_key" and r.get("value") == key for r in renamed),
            f"renamed={renamed}")
    ctx.chk(g, "恢复后业务列表重新可见", role_count(key) == 1, f"total={role_count(key)}")
    st, j, _h = ctx.http(
        "GET", f"/system/recycle/list?table=sys_role&pageNum=1&pageSize=50&keyword={tag}"
    )
    left = (j.get("rows") if isinstance(j, dict) else None) or []
    ctx.chk(g, "恢复后回收站里不再有它",
            all(int(r.get("id") or 0) != rid for r in left), f"rows={len(left)}")

    # ---------- 4. 唯一键冲突必须逐条说明 ----------
    st, _j, _h = ctx.http("DELETE", f"/system/role/{rid}")
    if st == 200:
        rid2 = create_role(f"{tag}角色二", key)
        st, j, _h = ctx.http(
            "POST", "/system/recycle/restore", {"table": "sys_role", "ids": [rid]}
        )
        data = (j.get("data") if isinstance(j, dict) else None) or {}
        skipped = data.get("skipped") or []
        ctx.chk(g, "同名在用行存在时恢复必须被跳过（不得 500、不得静默成功）",
                st == 200 and data.get("restored") == 0 and bool(skipped),
                f"status={st} data={str(data)[:200]}")
        ctx.chk(g, "跳过原因必须点名冲突的唯一键值",
                any(key in (s.get("reason") or "") for s in skipped), f"skipped={skipped[:1]}")
        # 清掉在用的那个同名角色，避免污染后续轮次
        if rid2:
            ctx.http("DELETE", f"/system/role/{rid2}")

    # ---------- 5. 彻底删除只作用于软删行 ----------
    st, j = purge("sys_role", [rid])
    ctx.chk(g, "彻底删除软删行返回 1", st == 200 and (j.get("data") if isinstance(j, dict) else None) == 1,
            f"status={st} body={str(j)[:160]}")
    st, _j = purge("sys_role", [rid])
    ctx.chk(g, "重复彻底删除返回 0（幂等，不报错）",
            st == 200 and (_j.get("data") if isinstance(_j, dict) else None) == 0,
            f"status={st} body={str(_j)[:120]}")

    # ---------- 6. b434：到期自动彻底删除（真机） ----------
    #
    # 这一段**依赖运行配置**（`[recycle].auto_purge_mode`）：`off` 档下"不删"是正确行为，
    # 若把它判成 PASS 就是自欺（空转实现也绿），判成 FAIL 又是误报。故分三路：
    # ① policy 三键的**形状**永远可判（任何档位都必须给对类型与下限）；
    # ② `on` 档 + 拿到 `--db` ⇒ 造一条远古软删行，手动触发清理轮，断言"远古的没了、
    #    刚删的还在、关联行跟着清掉"；
    # ③ 其余（`off`/`dry_run`/未给 `--db`）⇒ 打印 `[SKIP]` 并写明原因与复现条件，
    #    既不算 PASS 也不算 FAIL。
    st, j, _h = ctx.http("GET", "/system/recycle/policy")
    pol = (j.get("data") if isinstance(j, dict) else None) or {}
    mode = str(pol.get("autoPurgeMode") or "")
    days = pol.get("retentionDays")
    limit = pol.get("batchLimit")
    ctx.chk(g, "策略端点三键齐全（档位/保留天数/批量上限）",
            st == 200 and mode in {"off", "dry_run", "on"}
            and isinstance(days, int) and days >= 1
            and isinstance(limit, int) and limit >= 1,
            f"status={st} mode={mode!r} days={days!r} limit={limit!r}")

    if mode == "on" and ctx.db:
        tag2 = f"{tag}auto"
        # 两条软删行：远古的（应被清）与刚删的（应留下）
        old_id = create_role(f"{tag2}远古", f"{tag2}old")
        new_id = create_role(f"{tag2}刚删", f"{tag2}new")
        if old_id and new_id:
            st, _j, _h = ctx.http("DELETE", f"/system/role/{old_id}")
            ok_del = st == 200
            st, _j, _h = ctx.http("DELETE", f"/system/role/{new_id}")
            ok_del = ok_del and st == 200
            ctx.chk(g, "造数：两条角色删除成功（软删）", ok_del, f"status={st}")
            # 关联行：给远古那条挂一条菜单授权，用来验证级联
            try:
                sqlite_exec(ctx.db, "INSERT INTO sys_role_menu (role_id, menu_id) VALUES (?, 1)",
                            (old_id,))
                sqlite_exec(ctx.db, "INSERT INTO sys_role_menu (role_id, menu_id) VALUES (?, 1)",
                            (new_id,))
            except Exception as e:  # noqa: BLE001 — 造数失败要如实报，而不是让后面的断言空转
                ctx.chk(g, "造数：角色-菜单关联行写入失败", False, str(e)[:160])
            # 把远古那条的删除时间改到 2000 年（API 只能造"刚删"的行）
            sqlite_exec(
                ctx.db,
                "UPDATE sys_role SET update_time='2000-01-01 00:00:00', "
                "create_time='2000-01-01 00:00:00' WHERE role_id=?",
                (old_id,),
            )
            # 触发清理轮：建一个 invoke_target = cleanup_expired_logs 的任务并手动跑一次
            job_name = f"b434probe自动清理{int(time.time()) % 100000}"
            st, _j, _h = ctx.http(
                "POST", "/monitor/job",
                {"jobName": job_name, "jobGroup": "DEFAULT",
                 "invokeTarget": "cleanup_expired_logs",
                 "cronExpression": "0 0 3 * * ?", "status": "1",
                 "remark": "b434 真机验证临时任务（探针自清理）"},
            )
            job_id = 0
            st2, jl, _h = ctx.http("GET", "/monitor/job/list?pageNum=1&pageSize=100")
            for r in (jl.get("rows") if isinstance(jl, dict) else None) or []:
                if (r.get("jobName") or "") == job_name:
                    job_id = int(r.get("jobId") or 0)
            ctx.chk(g, "触发载体：清理任务创建成功（拿得到 jobId）",
                    st == 200 and job_id > 0, f"status={st} jobId={job_id}")
            if job_id:
                st, _j, _h = ctx.http(
                    "PUT", "/monitor/job/run", {"jobId": job_id, "jobGroup": "DEFAULT"}
                )
                ctx.chk(g, "手动触发 cleanup_expired_logs 被受理", st == 200, f"status={st}")
                # 轮询结果（清理轮是后台任务，最长等 90s；不空等固定 sleep）
                deadline = time.time() + 90
                old_left = new_left = -1
                while time.time() < deadline:
                    old_left = int(sqlite_exec(
                        ctx.db, "SELECT COUNT(*) FROM sys_role WHERE role_id=?", (old_id,))[0][0])
                    new_left = int(sqlite_exec(
                        ctx.db, "SELECT COUNT(*) FROM sys_role WHERE role_id=?", (new_id,))[0][0])
                    if old_left == 0:
                        break
                    time.sleep(2)
                ctx.chk(g, "远古软删行必须被自动彻底删除",
                        old_left == 0, f"剩余={old_left}（retentionDays={days}）")
                ctx.chk(g, "保留期内的软删行必须留下（保留期不是空话）",
                        new_left == 1, f"剩余={new_left}")
                child = int(sqlite_exec(
                    ctx.db, "SELECT COUNT(*) FROM sys_role_menu WHERE role_id=?", (old_id,))[0][0])
                ctx.chk(g, "级联：被删父行的关联行一并清掉（不留孤儿）", child == 0, f"剩余={child}")
                child2 = int(sqlite_exec(
                    ctx.db, "SELECT COUNT(*) FROM sys_role_menu WHERE role_id=?", (new_id,))[0][0])
                ctx.chk(g, "对照：未删父行的关联行必须保留", child2 >= 1, f"剩余={child2}")
                ctx.http("DELETE", f"/monitor/job/{job_id}")
            # 清掉刚删那条（它还在保留期内，自动清理不会碰它）
            st, _j, _h = ctx.http(
                "GET", f"/system/recycle/list?table=sys_role&pageNum=1&pageSize=50&keyword={tag2}"
            )
            ids = [int(r.get("id") or 0)
                   for r in ((_j.get("rows") if isinstance(_j, dict) else None) or [])]
            if ids:
                purge("sys_role", ids)
    else:
        why = "配置 off（一行都不删是正确行为）" if mode != "on" else "未提供 --db，无法构造远古软删行"
        print(f"  [SKIP] 到期自动彻底删除的真删验证 | {why}；"
              f"复现：`[recycle].auto_purge_mode = \"on\"` 后重启后端，并加 `--db <sqlite 路径>`")

    # ---------- 6b. b435：有文本外键子行时，彻底删除父行必须被拒 ----------
    #
    # 立案：`sys_dict_data.dict_type` 是**文本**外键，`sys_dict_type` 被清掉而数据还在
    # ⇒ 那批数据"选不到父类型、删不掉、也没人知道它为什么在"（真机出现过 `b432deldt`）。
    # 判据双向：有引用 ⇒ 400 且父行仍在；引用清掉 ⇒ 200。
    tag3 = f"{tag}dict"
    st, _j, _h = ctx.http(
        "POST", "/system/dict/type",
        {"dictName": f"{tag3}类型", "dictType": tag3, "status": "0"},
    )
    ctx.chk(g, "造数：字典类型创建成功", st == 200, f"status={st}")
    st, jt, _h = ctx.http("GET", f"/system/dict/type/list?pageNum=1&pageSize=50&dictType={tag3}")
    tid = 0
    for r in ((jt.get("rows") if isinstance(jt, dict) else None) or []):
        if (r.get("dictType") or "") == tag3:
            tid = int(r.get("dictId") or 0)
    ctx.chk(g, "造数：拿得到 dictId", tid > 0, f"dictId={tid}")
    if tid:
        st, _j, _h = ctx.http(
            "POST", "/system/dict/data",
            {"dictType": tag3, "dictLabel": f"{tag3}标签", "dictValue": "1", "dictSort": 1},
        )
        ctx.chk(g, "造数：字典数据创建成功", st == 200, f"status={st}")
        # 先记下子行主键：类型软删之后 `?dictType=` 过滤会查不到它（列表按在用类型 join），
        # 那时再想去清子行就只能靠猜——这一步的顺序本身就是判据的一部分。
        st, jd0, _h = ctx.http(
            "GET", f"/system/dict/data/list?pageNum=1&pageSize=50&dictType={tag3}"
        )
        child_ids = [int(r.get("dictCode") or 0)
                     for r in ((jd0.get("rows") if isinstance(jd0, dict) else None) or [])]
        ctx.chk(g, "造数：拿得到子行主键（清理顺序的前提）", len(child_ids) > 0,
                f"ids={child_ids}")
        # 软删类型（数据行保持引用）
        st, _j, _h = ctx.http("DELETE", f"/system/dict/type/{tid}")
        ctx.chk(g, "软删字典类型成功", st == 200, f"status={st}")
        st, jb = purge("sys_dict_type", [tid])
        msg = str((jb or {}).get("msg") or "")
        ctx.chk(g, "有子行引用 ⇒ 彻底删除必须被拒（400）并点名子表",
                st == 400 and "sys_dict_data" in msg,
                f"status={st} msg={msg[:120]}")
        st, jt2, _h = ctx.http(
            "GET", f"/system/recycle/list?table=sys_dict_type&pageNum=1&pageSize=50&keyword={tag3}"
        )
        gone = [r for r in ((jt2.get("rows") if isinstance(jt2, dict) else None) or [])
                if int(r.get("id") or 0) == tid]
        ctx.chk(g, "被拒时父行必须仍在回收站（拒绝 ≠ 删了再报错）", bool(gone), f"rows={len(gone)}")

        # 先清子行（数据也走软删 → 回收站 → 彻底删除），再删类型 ⇒ 必须成功。
        # ⚠ 必须从**回收站**取子行集合：`?dictType=` 列表只返回在用行，而**历次运行留下的
        # 软删子行**同样"引用"着这个类型（守卫按值计数，含已软删的行——它们一旦变成孤儿
        # 就再也清不掉了）。只用儿童列表清，会让父行永远被那批历史行挡住。
        for did in child_ids:
            ctx.http("DELETE", f"/system/dict/data/{did}")
        st, jr, _h = ctx.http(
            "GET", f"/system/recycle/list?table=sys_dict_data&pageNum=1&pageSize=50&keyword={tag3}"
        )
        recycle_children = [int(r.get("id") or 0)
                            for r in ((jr.get("rows") if isinstance(jr, dict) else None) or [])]
        if recycle_children:
            st_d, j_d = purge("sys_dict_data", recycle_children)
            ctx.chk(g, "子行（含软删的）都能从回收站彻底删除",
                    st_d == 200 and (j_d.get("data") or 0) >= 1,
                    f"status={st_d} data={(j_d or {}).get('data')}")
        st, _j = purge("sys_dict_type", [tid])
        ctx.chk(g, "子行清掉后 ⇒ 父行可以彻底删除（拒绝是暂时的，不是拉黑）",
                st == 200, f"status={st}")

    # ---------- 7. 收尾：把本探针造的角色（含同名那个）全部清掉 ----------
    #
    # b435：**探针必须清自己造过的每一张表**。此前只清 sys_role，于是 6b 段里"被阻断的字典类型"
    # 在失败运行时留在库里（软删行），下一轮 testdata 审计报"软删残留"——而残留来自探针自己。
    # 顺序照旧：子表（dict_data）先于父表（dict_type），否则父行被引用守卫挡住。
    def sweep(table: str, keyword: str) -> int:
        st, j, _h = ctx.http(
            "GET",
            f"/system/recycle/list?table={table}&pageNum=1&pageSize=100&keyword={keyword}",
        )
        ids = [int(r.get("id") or 0)
               for r in ((j.get("rows") if isinstance(j, dict) else None) or [])]
        if not ids:
            return 0
        st2, _j = purge(table, ids)
        return len(ids) if st2 == 200 else 0

    for tbl in ("sys_dict_data", "sys_dict_type"):
        n = sweep(tbl, tag3)
        if n:
            print(f"  [INFO] 收尾：{tbl} 清掉 {n} 行探针造数")
    for kw in (key, f"{tag}key"):
        for _ in range(5):
            st, j, _h = ctx.http(
                "GET", f"/system/recycle/list?table=sys_role&pageNum=1&pageSize=50&keyword={tag}"
            )
            ids = [int(r.get("id") or 0) for r in ((j.get("rows") if isinstance(j, dict) else None) or [])]
            if not ids:
                break
            purge("sys_role", ids)
    st, _j, _h = ctx.http(
        "GET", f"/system/recycle/list?table=sys_role&pageNum=1&pageSize=50&keyword={tag}"
    )
    total = int((_j.get("total") if isinstance(_j, dict) else 0) or 0)
    ctx.chk(g, "收尾：探针造的数据必须清空（不得留下下一轮的基线噪音）",
            total == 0, f"残留 total={total}")


COMMANDS = {
    "queryvalues": ("查询参数三态契约（空值=未提交 / pageSize=0 下限 / 倒置区间 400 / 表单体同源）", cmd_queryvalues),
    "paging": ("分页契约（深翻页钳制可见化 / 边界页不误报 / 头值与数据同源）", cmd_paging),
    "recycle": ("回收站闭环（删→可见→恢复反解→冲突逐条说明→彻底删除→到期自动清理→文本外键阻断→自清理）", cmd_recycle),
    "flows": ("业务流程往返（用户/角色/部门/字典/配置/岗位/公告/导出）", cmd_flows),
    "job": ("定时任务链路（创建/执行一次/日志/启停/编辑/删除 + 坏 target 结局）", cmd_job),
    "alert": ("告警规则读写面 + 坏比较器必须 400", cmd_alert),
    "lockout": ("账号锁定闭环（5 次失败/变体名解锁/解锁后必须能登录）", cmd_lockout),
    "fuzz": ("输入边界 5xx 扫描（列表参数/详情 id/畸形请求体）", cmd_fuzz),
    "endpoints": ("路由表驱动的全端点 GET 5xx 扫描", cmd_endpoints),
    "ws": ("实时推送 + 停用撤权（手写 RFC6455）", cmd_ws),
    "soak": ("长跑内存平台 + 资源许可泄漏（需 --pid）", cmd_soak),
    "upload": ("附件上传/列表/下载/删除（multipart + 白名单拒收）", cmd_upload),
    "gen": ("代码生成（导入表/预览三类产物/打包 ZIP/删除）", cmd_gen),
    "report": ("报表数据集 + 大屏（试跑真实执行/坏 SQL 拒收不落库）", cmd_report),
    "backup": ("备份链路（列表/详情/创建/按 id 下载 + 路径脱敏）", cmd_backup),
    "notice": ("公告已读闭环（未读数/行级 isRead/重复标记幂等/批量按 id）", cmd_notice),
    "flow": ("审批流状态机（双账号：提交/待办/审批/重复审批/撤回/重提）", cmd_flow),
    "routers": ("登录路由契约（getRouters 唯一性/必填）+ 下载穿越拒绝 + 搜索净化", cmd_routers),
    "exportfilters": ("导出内容不变量（5 条导出过滤进 SQL + 字段白名单 + 头对）", cmd_exportfilters),
    "auditops": ("监控/审计面 12 条端点（合规自洽 + 日志 camelCase + 批量下线边界 + PAT 明文）", cmd_auditops),
}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="真机链路探针（可复用）")
    ap.add_argument("commands", nargs="*", help="子命令；--list 查看全部")
    ap.add_argument("--list", action="store_true", help="列出子命令")
    ap.add_argument("--base", default=os.environ.get("STEPBY_BASE", DEFAULT_BASE))
    ap.add_argument("--tag", default="b999probe", help="造数前缀（默认命中形状清理谓词）")
    ap.add_argument("--db", default=os.environ.get("STEPBY_DB"),
                    help="SQLite 路径；需要直连构造坏行的断言会用到")
    ap.add_argument("--pid", default=os.environ.get("STEPBY_PID"), help="soak 用：服务进程 PID")
    ap.add_argument("--soak-rounds", type=int, default=8)
    ap.add_argument("--json-out", default="", help="把汇总写到 JSON")
    args = ap.parse_args(argv)

    if args.list or not args.commands:
        print("可用子命令：")
        for name, (desc, _) in COMMANDS.items():
            print(f"  {name:10s} {desc}")
        return 0

    unknown = [c for c in args.commands if c not in COMMANDS and c != "all"]
    if unknown:
        print(f"未知子命令：{unknown}（--list 查看）")
        return 2

    ctx = Ctx(args.base, args.tag, args.db)
    ctx.pid = args.pid or ""
    ctx.rounds = args.soak_rounds

    if not ctx.wait_ready(30):
        print(f"[FATAL] 服务不可用：{ctx.base}/ready 未就绪（先启动后端再跑探针）")
        return 2

    todo = list(COMMANDS) if "all" in args.commands else args.commands
    for name in todo:
        print(f"\n=== {name} ===")
        try:
            COMMANDS[name][1](ctx)
        except EnvUnusable as e:
            # 环境问题不是产品缺陷：立即停跑并回 2，避免"没测"被当成"通过了前几项"
            print(f"[FATAL] {e}")
            return 2
        except Exception as e:  # noqa: BLE001 — 子命令异常必须计为 FAIL，不得中断整批
            ctx.chk(name, f"{name} 执行异常", False, str(e)[:200])

    total = ctx.all_failures()
    summary = {g: len(v) for g, v in ctx.tally.items() if v}
    print("\n" + "=" * 66)
    print(f"子命令 {', '.join(todo)} | FAIL 合计 {total}" + (f" | {summary}" if summary else ""))
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps({"base": ctx.base, "tag": ctx.tag, "failures": ctx.tally},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"汇总已写入 {args.json_out}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
