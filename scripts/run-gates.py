#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门禁跑批入口：一次跑完全部判据，输出 PASS / FAIL / UNRUN 三态汇总。

为什么要有这个文件：这批门禁此前只存在于每批手写的临时 shell 脚本里
（b78 的 `gates_b78.sh` 就在 `%TEMP%`），意味着
  ① 换个人、换台机器就得重新手抄一遍命令清单，漏一把没人知道；
  ② 解释器靠 `PATH` 决定——实测系统 python 有 PyYAML、托管 python 没有，
     同一份清单会跑出"一个绿两个 ModuleNotFoundError"；
  ③ 退出码只有 0/1，**"判据没跑"与"跑了且干净"不可区分**。

本脚本把三件事钉住：
  - **清单唯一**：GATES 是唯一事实源，增删门禁只改这里；条数不在任何注释里手写
    （b78 台账正文写 23、本文件 docstring 写 25，两处都跟清单无关——运行时打印的
    `共 N 把门禁` 才是事实），改清单不需要同步任何文档数字；
  - **解释器自检**：选一个真正能 `import yaml` 的 python，选不到就整体 UNRUN 而不是让三条门禁裸栈；
  - **三态语义**：`0=PASS`、`1=FAIL`、`2=UNRUN`（缺依赖/缺外部工具）。
    只要出现 FAIL 或 UNRUN，整体退出码非 0——**没跑绝不冒充干净**。

浏览器级套件（main.mjs / deep-e2e / a11y / collect-warnings）刻意**不在**本清单里：
它们要起着的服务与十几分钟到四十分钟的窗口，属于"每批收尾单独跑"的层级，
混进来会让门禁从 4 分钟变成 1 小时，反而没人跑。判据基线走各自的 `--gate`（见 RUN-RECIPE）。

用法：
    python scripts/run-gates.py                # 全部
    python scripts/run-gates.py --only helm    # 名字含 helm 的
    python scripts/run-gates.py --log out.log  # 指定日志路径（默认 %TEMP%/stepby-gates.log）
"""

from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AXUM = os.path.join(REPO, "stepby-axum")
VUE = os.path.join(REPO, "stepby-vue")

EXIT_PASS, EXIT_FAIL, EXIT_UNRUN = 0, 1, 2


def gate_state(rc: int) -> str:
    """把子进程退出码归成三态。**非 0/2 一律 fail**，包括 101、127、负数（信号）。

    为什么要有这个函数：原来打印用 `{0:"PASS",1:"FAIL",2:"UNRUN"}.get(rc, f"FAIL({rc})")`，
    汇总却按 `rc == EXIT_FAIL` 计数 ⇒ **标签写着 FAIL(101)、计数却把它算进 PASS**，
    整体退出码 1 也只由别的门禁贡献。b79 实测：`cargo clippy` 退出 101（真编译错误），
    汇总打 `PASS 31 / FAIL 2`，被点名的是 fmt 与 mdtable——**clippy 隐身了**。
    "取不到数"不得读成"没有退步"，是同一条纪律的另一面（AGENTS《门禁全景》前言第 ⑤ 条）。
    """
    if rc == EXIT_PASS:
        return "pass"
    if rc == EXIT_UNRUN:
        return "unrun"
    return "fail"


def gate_label(rc: int) -> str:
    """展示标签：PASS / FAIL / UNRUN / FAIL(101)——标签与计数必须同源，不许各写一份。"""
    st = gate_state(rc)
    if st == "pass":
        return "PASS "
    if st == "unrun":
        return "UNRUN"
    return "FAIL " if rc == EXIT_FAIL else f"FAIL({rc})"


def overall_exit(results: list[tuple[str, int, float]]) -> int:
    """汇总退出码：任何 fail 或 unrun 都非零；**一把都没跑 = UNRUN，不是 PASS**。

    `b89 项 11`：原来空列表走 `any(...)` 恒 False ⇒ 返回 0。而"结果为空"恰恰是最需要
    响亮失败的那种输入（筛选拼错、清单被清空），它与"全部通过"在退出码上逐字节同形——
    与前言 ⑧（`NaN > 容差` 恒 false）、⑥（扫不到文件却报绿）是同一条纪律的第四个断面。
    """
    if not results:
        return EXIT_UNRUN
    return EXIT_FAIL if any(gate_state(rc) != "pass" for _, rc, _ in results) else EXIT_PASS


#: 本地依赖缺位的标记串（**只用于归因，不用于放行**）。
#: 形状与前言 ㉒ 一致：并发轮次的日志只能按 `---- <用例> stdout ----` 块归因，
#: 按"整份输出里出现过这句"归因会把别人的失败算成环境的（b88 §13.4 的同一条）。
ENV_ABSENCE_KINDS: dict[str, tuple[tuple[str, ...], str]] = {
    "redis": (
        ("连接测试 Redis 失败（已重试 3 次",),
        "启动本机 Redis（Docker Desktop 起来后 `docker start <dev-redis>`，"
        "或 `docker compose -f deploy/docker-compose.db.yml up -d redis`），再单独复跑本把门禁",
    ),
    "docker": (
        ("failed to connect to the docker API", "Cannot connect to the Docker daemon",
         "Is the docker daemon running"),
        "启动 Docker Desktop 并等守护进程就绪（`docker info` 能返回），再单独复跑本把门禁",
    ),
}

#: 环境缺位的 panic **只能**落在 harness 的装载前置点上。b89 实测的 316 个失败块全部
#: panic 在 `integration_tests` 的装载处（`mod.rs:446:13`）；任何**别处**的 panic 都是真失败，
#: 整把门禁照常红。
#: 为什么不用"出现过 `panicked at src\` 就算真失败"的黑名单：Redis 缺位时 panic 站点
#: **本身**就写在 `src\` 下（b89 第一版正是这样写的，于是这支分类器结构上永远打不中——
#: 前言 ⑯(c)："前置条件在这套代码里根本不成立的判据，是每轮产出噪声的负资产"）。
#: 字面量按段拼出来：`recover` 那把引用悬挂判据会把源码里连续的真实路径当真引用去回查，
#: 而本仓根的 `src/` 不存在（同 b89 §16 附带②"合成夹具的脚本名不得带目录前缀"同族）。
ENV_HARNESS_PANIC_SITE = "/".join(("src", "integration_tests", "mod.rs"))

#: 块内出现这些**内容**形状 ⇒ 真失败（与 panic 站点无关，两条腿互不顶班）。
ENV_ABSENCE_DISQUALIFIERS = ("assertion", "error[E", "unwrap()", "Expect(")

_BLOCK_START = re.compile(r"^---- (\S+) stdout ----\s*$")
_PANIC_AT = re.compile(r"panicked at ([^\s:]+)")
#: 无分块格式的门禁（helm / nginx 渲染脚本）用这一条认"这是一条**逐用例判定行**"。
#: 刻意**不含**裸 FAIL：`HELM_MATRIX FAIL：7/10 条不符` 是对上面 7 条 ✘ 的汇总复述，本身不携带
#: 原因；把它也算成必须被解释的失败行，这支分类器就永远打不中它立项要治的那把门禁（b89 实测
#: 第一版正是这样——红的仍是环境缺位，读出来的却是“无法归因 ⇒ 产品坏了”）。
#: 残留口径按实登记：若某脚本把**唯一的原因**只写在 FAIL 行里，本轮不归因，结局是照常红
#: （多查一轮），而不是把真失败洗成“不作数”——方向安全。
_FAILURE_LINE_RE = re.compile(r"✘|失败：")


def _panics_only_at_harness(block: str) -> bool:
    """块里的 panic 全部落在 harness 装载处，且至少有一条 panic。

    取 `bool(sites) and all(...)` 而不是 `all(...)`：一个**没有** panic 的失败块不是
    本批实测的那种形状，拿它当"环境缺位"证据等于放宽（方向必须是"宁可照常红"）。
    """
    sites = [s.replace("\\", "/") for s in _PANIC_AT.findall(block)]
    return bool(sites) and all(s.endswith(ENV_HARNESS_PANIC_SITE) for s in sites)


def _has_disqualifier(text: str) -> bool:
    """内容黑名单：文本里出现任一"真失败"形状 ⇒ True（环境归因必须先被它否决）。

    抽成单一判定供 blocks 路与 tail 窄路共用（b195）：两处各写一份 `any(dq in ...)`
    必然漂移——blocks 路有、窄路无，正是本批修的假绿。新增 disqualifier 只改这里。
    """
    return any(dq in text for dq in ENV_ABSENCE_DISQUALIFIERS)


def env_absence(out: str) -> tuple[str, str, int] | None:
    """判"这把红是不是本地依赖没起来"，返回 `(种类, 需要的动作, 归因的失败块数)`，否则 None。

    立项证据（b89 收口，第一次 80 把全跑）：Docker Desktop 中途停掉之后，
    `libtest` 以 **316 条 `FAILED`**、每条 panic 都是同一句
    `连接测试 Redis 失败（已重试 3 次，请确认本机 Redis 可达，默认 127.0.0.1:6379）`
    （`stepby-axum/src/integration_tests/mod.rs` 的装载前置），而 `helmmatrix` / `nginx` 两条报的是
    `failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine`。
    三把都算 **FAIL**，而 FAIL 的读法是"产品坏了"——这正是前言 ⑨ 说的"错误提示把人支使去
    把事实签反"的形态（这一次要签成"316 条集成用例同时坏了"）。
    按前言 ⑳/㊱，环境性缺位的诚实结局是**第三种：本轮不作数**（UNRUN，整体仍非零），
    并在文案里写出需要的动作（⑩：只打提示没有动作通道 = 没判）。

    四条不放宽的形状约束：
    ① **逐块归因**：每个 `---- x stdout ----` 块都必须带标记；只要有**一块**不带就整体不认
      （一块真回归混在三百块环境失败里时，必须照常红）。
    ② **内容黑名单全局优先**：任何一块出现断言/编译错误等形状 ⇒ 直接 None，
      哪怕同一块也带着环境标记，也哪怕另一种的标记齐全。
    ③ **panic 站点必须在 harness 装载处**（`_panics_only_at_harness`）：块里提到 Redis 不等于
      装载前置炸了——用例自己 `panic` 在别处、只是消息里引用了这句话，同样是真失败。
    ④ **没有失败块 ⇒ 走窄路**：整份输出的失败行**逐行**带标记，且至少要有一条
      （`_ENV_HELM_MIXED` 那类"混一条真渲染错误"必须 None）；输入为空串/None 同样 None
      （`NaN > 容差` 恒 false 一族：取不到不得读成结论）。
    """
    if not out:
        return None
    blocks: list[str] = []
    cur: list[str] | None = None
    tail: list[str] = []
    for line in out.splitlines():
        if _BLOCK_START.match(line):
            if cur is not None:
                blocks.append("\n".join(cur))
            cur = []
            tail = []
            continue
        if cur is None:
            tail.append(line)
        else:
            cur.append(line)
    if cur is not None:
        blocks.append("\n".join(cur))
    for block in blocks:
        if _has_disqualifier(block):
            return None
    # b195：契约②"内容黑名单全局优先"还有第三条漏路——第一个块**之前**的失败行与
    # 可归因 UNRUN 块共存时，旧实现只在 blocks 路查 disqualifier，而 tail 在首个块边界
    # 被清空（`tail = []`），那条带 assertion/error[E 的 ✘/失败：行被整个丢弃 ⇒ 真失败
    # 被 blocks 路的 UNRUN 结论盖住 = fail-open。前移到两路之前、扫**全文的失败标记行**
    # （不只 tail：tail 有块时恒空），与窄路 bad 同口径只查带标记的行，避免过宽误杀
    # preamble 普通文案；_has_disqualifier 仍是唯一事实源。
    all_failure_lines = [ln for ln in out.splitlines() if _FAILURE_LINE_RE.search(ln)]
    if _has_disqualifier("\n".join(all_failure_lines)):
        return None
    for kind, (markers, action) in ENV_ABSENCE_KINDS.items():
        if blocks:
            if all(
                any(mk in block for mk in markers) and _panics_only_at_harness(block)
                for block in blocks
            ):
                return (kind, action, len(blocks))
            continue
        bad = [ln for ln in tail if _FAILURE_LINE_RE.search(ln)]
        # b195：内容黑名单**全局优先**——窄路（helm/nginx 无分块）也必须先排除真失败。
        # 旧实现只对 blocks 路查 disqualifier，tail 窄路只看标记：一条失败行若同时带
        # docker marker 与 assertion/error[E 形状，会被洗成"环境缺位 ⇒ 本轮不作数"，
        # 真断言失败被误转 UNRUN（与契约②"哪怕同一块也带着环境标记，也直接 None"直接冲突）。
        if _has_disqualifier("\n".join(bad)):
            return None
        if bad and all(any(mk in ln for mk in markers) for ln in bad):
            return (kind, action, len(bad))
    return None


def gate_outcome(rc: int, out: str) -> tuple[int, str, str, int]:
    """`(计入汇总的 rc, 环境种类, 需要的动作, 参与归因的判定行数)`——主循环的折算口径。

    抽成纯函数有两个理由，都是本批实测过的形状：
    ① "红 ⇒ 折成 UNRUN"这一步改的是**汇总**，写在主循环里就只能靠真跑一整轮才能验，
       而 `--selftest` 必须能双向证伪（PASS 不得被改判、UNRUN 不得再折、真红原样保留）；
    ② 折算函数与调用点分离之后，"写了没接线=没写"这一族才有反查的落点（`main_body` 那条）。
    **PASS 一律原样返回**：环境归因只在 fail 分支上跑，绿就是绿。
    """
    if gate_state(rc) != "fail":
        return rc, "", "", 0
    got = env_absence(out)
    if not got:
        return rc, "", "", 0
    kind, action, lines = got
    return EXIT_UNRUN, kind, action, lines


def own_top_level_body(fname: str) -> str:
    """取**本文件**里某个顶层函数的函数体文本（用于"接线反查"）。

    边界取下一个顶格 `def ` / `if __name__`；找不到函数 ⇒ 返回空串（调用方必须把它判成坏，
    不得读成"函数体里没有调用点"——前言 ⑥：否定面的前置是采集面非空）。
    """
    try:
        text = io.open(os.path.abspath(__file__), encoding="utf-8", errors="replace").read()
    except OSError:
        return ""
    start = text.find(f"def {fname}(")
    if start < 0:
        return ""
    rest = text[start + 1:]
    nxt = len(rest)
    for marker in ("\ndef ", "\nif __name__", "\nclass "):
        pos = rest.find(marker)
        if 0 <= pos < nxt:
            nxt = pos
    return rest[:nxt]


# ---- 环境归因的合成夹具（形状照 b89 收口那轮 `libtest` / `helmmatrix` 的真日志抄）----
# panic 站点由常量拼出、不写连续字面量：夹具与判据共用同一个事实源，改了装载处路径时
# 夹具跟着变，不会出现"判据改了、夹具还绿"（前言 ㉓：夹具的形状必须等于真实产出的形状）。
_ENV_SITE = ENV_HARNESS_PANIC_SITE.replace("/", "\\")  # Windows 日志里的实际形状
_ENV_MARK = "连接测试 Redis 失败（已重试 3 次，请确认本机 Redis 可达，默认 127.0.0.1:6379）"


def _env_block(name: str, body: str) -> str:
    return f"---- {name} stdout ----\n{body}\n"


def _env_panic(site: str, msg: str) -> str:
    return (f"thread panicked at {site}:446:13:\n{msg}\n\n"
            "failures:\n    integration_tests::x::y\n\n")


#: 两条都带标记、都 panic 在装载处 ⇒ 归因 redis，块数如实报 2。
_ENV_LIB_ALL = (
    _env_block("integration_tests::a::one", _env_panic(_ENV_SITE, _ENV_MARK))
    + _env_block("integration_tests::b::two", _env_panic(_ENV_SITE, _ENV_MARK))
    + "test result: FAILED. 0 passed; 2 failed\n"
)
#: 一块环境 + 一块真断言 ⇒ 整体照常红（不得连坐成"不作数"）。
_ENV_LIB_MIXED = (
    _env_block("integration_tests::a::one", _env_panic(_ENV_SITE, _ENV_MARK))
    + _env_block("integration_tests::b::two",
                 _env_panic(_ENV_SITE, "assertion failed: `(left == right)`"))
    + "test result: FAILED. 0 passed; 2 failed\n"
)
#: 同一块里既有标记又有 assertion ⇒ 内容黑名单先赢。
_ENV_LIB_ASSERT_SAME_BLOCK = _env_block(
    "integration_tests::a::one",
    _ENV_MARK + "\n" + _env_panic(_ENV_SITE, "assertion failed: 期望 200"),
)
#: 装载处 panic、消息里没有标记 ⇒ 真失败（**标记腿**独立有效性的正控）。
_ENV_LIB_REAL_FAIL = _env_block(
    "integration_tests::a::one", _env_panic(_ENV_SITE, "期望业务码 200，实际 500")
)
#: 有标记、但 panic 落在**产品码**里 ⇒ 真失败（**站点腿**独立有效性的正控：
#: 用例自己抛错、消息里引用了那句文案，不能算成"依赖没起来"）。
_ENV_LIB_OTHER_SITE_PANIC = _env_block(
    "integration_tests::a::one", _env_panic("src\\service\\sys_user.rs", _ENV_MARK),
)
#: 无分块格式（helm 渲染脚本）：每条失败行都带 docker 标记 ⇒ 归因 docker。
_ENV_HELM_ALL = (
    "✘ [默认值（引用现成 Secret）] 渲染失败：failed to connect to the docker API "
    "at npipe:////./pipe/dockerDesktopLinuxEngine\n"
    "✘ [S3 存储档] 渲染失败：failed to connect to the docker API "
    "at npipe:////./pipe/dockerDesktopLinuxEngine\n"
)
#: 失败行里混一条真渲染错误 ⇒ None（窄路同样不得连坐）。
_ENV_HELM_MIXED = _ENV_HELM_ALL + "✘ [卷挂载] 渲染失败：values 里 persistence.size 不能为空\n"
#: b195：单行**同时**带 docker marker 与真断言 disqualifier——旧实现 tail 窄路只看 marker
#: 就归因 docker（假绿），blocks 路的 disqualifier 检查救不到无分块格式。必须 None。
_ENV_HELM_MIXED_SAME_LINE = (
    "✘ [卷挂载] 渲染失败：failed to connect to the docker API "
    "at npipe:////./pipe/dockerDesktopLinuxEngine assertion failed\n"
)
#: nginx 那把的真实形状：整份输出只有一行、没有 ✘，中文部分走 GBK（解码修好之后
#: `失败：` 才是可见文本——见 `_decode` 的立项证据）。
_ENV_NGINX_ALL = (
    "helm template 失败：failed to connect to the docker API "
    "at npipe:////./pipe/dockerDesktopLinuxEngine\n"
)
#: 逐用例判定行都带标记，另有一行**不带原因**的汇总 `FAIL：7/10 条不符` ⇒ 仍归因。
#: 这条不是"放宽"，是把汇总复述排除在对账之外（否则永远打不中，见 `_FAILURE_LINE_RE` 的注释）。
_ENV_HELM_ROLLUP = _ENV_HELM_ALL + "HELM_MATRIX FAIL：7/10 条不符\n"
#: b195 第三路：tail（第一个块之前）一条带 disqualifier 的失败行，与一个**可归因 UNRUN**
#: 的 docker 块共存。旧实现 blocks 路判 UNRUN、tail 失败行无人查 ⇒ 真断言失败被洗成
#: "本轮不作数"（契约②"内容黑名单全局优先"被绕过）。修后必须在 tail 前移检查处 None。
_ENV_TAIL_DISQ_WITH_UNRUN_BLOCK = (
    "✘ 失败：some assertion failed in preamble summary\n"
    "---- libtest stdout ----\n"
    "failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine\n"
    "thread 'tokio-runtime-worker' panicked at src/integration_tests/mod.rs:465:13:\n"
    "连接失败\n"
)


def _decode(raw: bytes) -> str:
    """子进程输出解码：先 UTF-8，失败整段按 GB18030。

    立项证据（b89 收口）：电池原先固定 `encoding="utf-8", errors="replace"`，而
    `helm_nginx_conf_render_check.py` 用 `print()` 走 Windows 控制台码页（GBK）——
    日志里那行是 `helm template ʧܣfailed to connect to the docker API…`，
    中文整段被替换字符吃掉，**包括环境归因要匹配的 `失败：`**。
    `errors="replace"` 把"读不懂"洗成"读到了乱码"（前言 ⑫：证据通道自己也是判据对象；
    与 ⑯(a) "判定读的是全文"同族——这里读的是原文的字节）。
    方向仍然是"读不出就按 UTF-8 替换"，不抛穿：分类器读不到标记只会照常红，不会崩。
    """
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def select_gates(
    gates: list[tuple[str, str, list[str], str]], patterns: list[str]
) -> tuple[list[tuple[str, str, list[str], str]], list[str]]:
    """按 `--only` 子串选门禁，返回 `(被选中的, 一个都没匹配上的模式)`。

    未命中的模式必须**交回调用方判**而不是在这里静默过滤：`--only helml`（多打一个 l）
    过去会得到空集合 ⇒ 一把不跑 ⇒ 汇总 0 ⇒ 看起来"这轮很干净"。
    空 `patterns` = 全跑，那不是错误，所以 unmatched 也一定是空。
    """
    if not patterns:
        return list(gates), []
    selected = [g for g in gates if any(p in g[0] for p in patterns)]
    unmatched = [p for p in patterns if not any(p in g[0] for g in gates)]
    return selected, unmatched


def near_names(pattern: str, gates, limit: int = 6) -> list[str]:
    """给拼错的 `--only` 找最接近的真实门禁名（红要红得能照着改）。

    两级回落：先按相似度取（cutoff 0.3），取不到就**按分数排序取前几个**——
    毫无关系的模式（`--only qqqqq`）也要给出可对照的名单，否则文案只说"没匹配上"，
    读的人还得再翻一遍清单才知道正确写法（"只打提示、没有可照着改的信息"= 没判）。
    """
    import difflib

    names = [g[0] for g in gates]
    hinted = difflib.get_close_matches(pattern, names, n=limit, cutoff=0.3)
    if not hinted:
        hinted = difflib.get_close_matches(pattern, names, n=limit, cutoff=0.0)
    if not hinted:
        hinted = names[:limit]
    return hinted


def _is_selftest_cmd(cmd: list[str]) -> bool:
    """这条命令是**自检通道**吗：显式旗标，或文件本身就是专用自检脚本（`*_selftest.*`）。"""
    return "--selftest" in cmd or any(
        c.endswith("_selftest.py") or c.endswith("-selftest.mjs") for c in cmd
    )


# 清单里一条门禁"是哪个脚本"的识别口径。**b146 实测的洞**：这张表原先只有 `.py`/`.mjs`，
# 于是新增的 `deploy/scripts/preflight-check.sh --selftest` 对三条结构不变式**完全不可见**——
# `has_synth` 收不到它，而 SELFTEST_ONLY 里那条登记反而被规则 ④ 判成"条目腐化"。
# 症状不是"漏判"而是"反着红"，说明不可见的东西不止不参与判据，还会污染别的判据。
# 新增脚本后缀必须同时进这张表，否则那一条门禁等于没登记。
SCRIPT_SUFFIXES = (".py", ".mjs", ".sh")


def _script_of(cmd: list[str]) -> str | None:
    """取命令里的那个脚本路径（清单里每条脚本型门禁恰好一个）。"""
    for c in cmd:
        if c.endswith(SCRIPT_SUFFIXES):
            return c
    return None


# **只有自检通道**的脚本 ⇒ 必须逐条带自足理由登记在这里。
# 立案（b89 项 12 的自曝）：给五把判据接 `--selftest` 时我把**本体那一行改写了**而不是新增一行，
# 于是方言/库状态/敏感档位/配置结构/Helm 值五把本体整轮不跑，而新自检条条绿、电池打 PASS。
# "接线动作本身可以是拆线动作"——只有按脚本把两侧对齐才看得见，所以这条做成结构不变式。
SELFTEST_ONLY: dict[str, str] = {
    "scripts/run-gates.py":
        "电池本体的「本体」就是这次跑批本身——它没有第二条可常驻的结论通道；常驻的是 gatesynth 这条自检，"
        "钉的是退出码三态折算、`--only` 选择语义、清单四条结构不变式与环境缺位归因（条数由它自打）。",
    "scripts/prod_face.py":
        "Rust 生产码采集面的派生模块，自己不出结论；被执行的判据是消费它的 rusthyg / iflet / hygqualified。",
    "scripts/seed_diff.py":
        "本体要第二实例、要占端口、要等初始化把种子写完 ⇒ 按 b87 的设计**故意**不进每批电池（跑法见 RUN-RECIPE ㉚）。",
    "deploy/scripts/preflight-check.sh":
        "本体是**发布前置检查**：要能连通标 Redis/PostgreSQL/MySQL、要占端口探测、要读已初始化的运行库，"
        "每批门禁跑它会把「环境缺位」常态化（AGENTS ㉕ 的取向：拿不到的读数不得冒充结论）。"
        "电池里常驻的是它的 --selftest（纯本地、不触网），钉的是「哪一节该跑」这条派生没坏；"
        "本体按 deploy/README.md 在发布前由人跑 `--strict`，凭证写进发布台账。",
    "scripts/view_reachability_selftest.py":
        "整份文件就是自检（合成夹具双向）；本体是另一支脚本 view_reachability_scan.py，条目名 `viewreach`。",
    "scripts/md_fence.py":
        "b234：纯函数派生模块，自己不出「文档是否合格」的结论；消费它的判据是 mdtable/heading 两把本体门禁。"
        "常驻的 fencesynth 自检钉的是混合 ``` / ~~~ 围栏的配对状态机本身没退化（假绿假红的根因），"
        "本体结论由共享它的两把门禁各自给出。",
    "tests/e2e/build-freshness.mjs":
        "本体不是电池里的一行，而是四个浏览器入口（deep-e2e / main / a11y-full / action-inventory）段首的预检调用——"
        "把它做成独立条目就会拿跑批开始前的瞬时断面判陈旧，与段首预检重复且更松。",
    "tests/e2e/deep-verdict-diff.mjs":
        "本体需要**两份**全量轮日志作为入参，只有收口期人手喂得出来；电池里跑它没有稳定的输入对。",
    "scripts/libtest_diff.py":
        "本体要**两份** `cargo test --lib` 日志（上一批的断面 + 本批的），电池里没有稳定的输入对；"
        "而且它**不判产品**——只把「本批新增的 N 条用例落在哪些模块」这句话取出来，"
        "所以没有可常驻的本体结论。常驻的是 `--selftest`（条数由脚本自打，本注释不抄），钉住四条取数规则："
        "只取第一段 libtest 的名字、采集面下限必须抛在「下限」上、汇总 passed 与名字集合同数、"
        "改名与删除必须靠消失明细区分（总数上两者同形）。"
        "立项原因是这件事每批都做一遍却每批临时写一份（b149 一份、b150 又要写一份）——"
        "一次性取证产物必然被重做，而重做时才会撞在自己的空参考集上（前言 ㉙）。",
    "scripts/exe_diff_regions.py":
        "本体要**同一份源码重建前后**的两枚 exe（旧的那枚必须先在重建前备份出来，重建后就没了），"
        "电池里没有稳定的输入对，而且它不判产品——只把「陈旧判据红在哪一类字节上」这句话取出来。"
        "常驻的 --selftest 钉三条方向：`.text` 有任何差异必须判「生产码变了」（不得被易变表洗白）、"
        "归不进表的位置一律同判（fail-closed）、非 PE / 长度不同 / 头结构不同必须抛而不是返回空集合。"
        "立项原因是同一把尺 b86 §11、b140 §12.3 各临时写过一次（前言 ㉙）。",
    "tests/e2e/run-detached.mjs":
        "本体是脱离启动器自身（跑批配方第一条用它启动/等待），不是可判定的对账；电池里能判的是它的采集面与退出码忠实。",
    "tests/e2e/e2e/run/plan.mjs":
        "分片边界派生的纯函数模块；被执行的那一侧是 `plan`（main.mjs --plan 内部 import 它），另立条目会重复跑同一件事。",
    "tests/e2e/e2e-env-abort.mjs":
        "分类器是纯函数；本体住在跑批进程里（runner 轮末计数 + dataset-window 的 assertFullRun 第四道判据），"
        "电池里再判一次只能拿上一轮的数据集，而那正是 ⑩ 禁止的'读自己的旧断面'。",
    "tests/e2e/skip-ratchet-selftest.mjs":
        "整份文件就是比较式的合成双向；本体是 deep-e2e 的 --update-skip-baseline 通道（在全量轮里执行）。",
    "tests/e2e/page-state-selftest.mjs":
        "整份文件就是合成双向（页面确定态 11 条 + 落定轮询 8 条 + 抛错外传 1 条 + 接线反查 2 条含反证）；"
        "本体不住某一行门禁里，而住在 main.mjs / deep-e2e.mjs 的每条判据调用上——"
        "`judgePageLoaded` 决定上千条断言的成败，`pollToSettle` 决定「网络快慢不得决定结论」这条纪律还在不在，"
        "所以这一条必须有本地载体（此前只有 ci.yml，而根仓无 remote ⇒ 从未执行；b150 接上）。",
    "tests/e2e/main-feature-diff.mjs":
        "本体要**两份 main 全量轮日志**作为入参（上一批的断面 + 本批的），电池里没有稳定的输入对；"
        "而且它不判产品——只把「两轮之间哪些功能多了／少了哪条判据」这句话取出来（条数由它自打，本注释不抄）。"
        "立项是同一件逐功能对账在 b130 ／ b140 ／ b150 各临时手写过一次（前言 ㉙），"
        "而「手抄的条数」正是前言 72(a) 立案的那一类没有锁的抄本。与 `deep-verdict-diff.mjs` 刻意不并轨："
        "那一把判「同一判据两轮结论是否相同」（环境耦合），这一把判「判据面漂移」，输入与结论都不同。",
    "scripts/cleanup-orphan-uploads.mjs":
        "本体是运维删除 CLI：默认 dry-run 只打印命中清单、不出判定结论，`--apply` 会真实删除文件，"
        "两者都不能进每批门禁（把删除动作常态化本身就是风险）。b281 的 fail-closed 判据"
        "（无时间窗 apply 必红 / 带窗正控绿）由 cleanupsynth 常驻自检作证；真正清理由运维按文档手动执行。",
}

# **载体在电池之外**的脚本 ⇒ 必须带「自足理由 + 载体在哪一份文件的哪句话」。
# 这张表存在是因为确实有合法的第三类：既不能进电池，又不是「只有自检」（它有真结论，
# 只是每次跑批由配方执行）。没有这张表，规则 ④ 会把它们报成「什么都没登记」；
# 有了这张表却不核载体，它就变成一条永久豁免——所以**载体文案必须在指定文件里找得到**，
# 找不到就报「该撤下」（与 b85 那张「未命中的豁免必须报撤销」同一取向）。
EXTERNAL_SELFTEST: dict[str, tuple[str, str, str]] = {
    # b231：键与 selftest_face 同口径（相对**仓根**的 posix 路径）。旧写法 `tests/e2e/…`
    # 相对 vue 仓 cwd，与派发面 `stepby-vue/tests/e2e/…` 不同口径，靠 _covers 的后缀近似
    # 才碰巧覆盖；精确归一后必须写全仓根相对路径。
    "stepby-vue/tests/e2e/collect-warnings.mjs": (
        "import 即执行、且 `test-config.mjs` 在 import 期 fail-fast 要凭据 ⇒ 不能进每批电池"
        "（免凭据的判据是「是否需要浏览器」，前言 ⑫ 第二条）。载体是 RUN-RECIPE 的跑批配方。",
        os.path.join("stepby-vue", "tests", "e2e", "RUN-RECIPE.md"),
        "collect-warnings.mjs --selftest",
    ),
    "stepby-vue/tests/e2e/page-loop-probe.mjs": (
        "本体要登录运行中的前后端并驱动浏览器逐页探测，不能进每批电池"
        "（免凭据的判据是「是否需要浏览器」，前言 ⑫ 第二条）；免凭据的 --selftest 校验固定 10 组与 72 路由清单无重无漏，"
        "载体是 RUN-RECIPE 3.148 的十轮跑批配方。",
        os.path.join("stepby-vue", "tests", "e2e", "RUN-RECIPE.md"),
        "page-loop-probe.mjs --selftest",
    ),
}

# 规则 ④ 的采集面是**磁盘上的脚本**，不是清单里的条目——清单自己看不见自己之外新增的东西。
# b206：固定面一律用 posix 分隔符。旧版用 os.path.join 在 Windows 上生成反斜杠，
# 与 derived_face_dirs 归一后的 posix 路径并存 ⇒ 同一目录被扫两遍（实测 19 条重复命中），
# 且 `selftest_face(root, None)` 的"固定面"腿跨平台不可比。os.path.join(root, "a/b") 在
# Windows 同样可用，统一 posix 后两腿口径一致、无重复。
MANIFEST_FACES = ("scripts", "stepby-vue/tests/e2e",
                  "stepby-axum/scripts", "deploy/scripts")
MANIFEST_SKIP_DIRS = {
    "_logs", "_tmp", "_scratch", "_trash", "screenshots", "reports", "node_modules", "dist", "target",
}
# 下限由实测给：真仓当前扫到的派发数远大于 20，而「目录读不到 / 掩码规则被改坏」会把它打到个位数——
# 扫少了与「全部已登记」在报告里逐字节同形（前言 ⑥）。
MIN_SELFTEST_FACE = 20


def _is_code_line(stripped: str) -> bool:
    """这一行是代码还是注释／文档？掩码是这条判据的承重件：`dataset-window.mjs` 与
    `console-allowlist.mjs` 只在**文档注释**里出现过 `--selftest`，写的正是「共享模块不得自带
    argv 派发」这条纪律（前言 ㉓：刀口只能落在代码上，不得被注释文本决定）。
    不剔注释就会每轮产两条假 FATAL——前言 ⑯(c)：前置条件不成立的判据是负资产，不是弱判据。"""
    return not (
        stripped.startswith("#")
        or stripped.startswith("//")
        or stripped.startswith("*")
        or stripped.startswith("/*")
    )


def _new_lex_state() -> list:
    """跨行词法状态：`[py_triple, js_block, js_template]`。可变列表便于逐行原地推进。"""
    return ["", False, False]


def _selftest_line_view(raw: str, name: str, state: list) -> str:
    """本行的**代码视图**，并原地推进 `state` 到行尾——判 `--selftest` 派发的唯一词法实现。

    b217 G1：`_code_before_comment`（b216）逐行重起 quote、且不认反引号/三引号/块注释，
    两类假判（可运行复现 `_b217_probe_g1.py`）：
      A 假 FATAL —— Python `\"\"\"…\"\"\"` docstring 与 JS 反引号模板串的**续行**里写
        `node x --selftest`（用法说明），被当成真派发扫进 face，未登记脚本被 carrier_gaps 点名；
      B 假绿 —— 反引号内的 `//` 被误认行注释（`const base = `http://x`; if (…'--selftest')`），
        同行真派发被截掉。
    本函数按字符推进一个**跨行**状态机，把 docstring / 模板串 / 块注释内部统一折叠为空串
    （其中的 `--selftest` 是文档文本，不是 argv 派发）；单/双引号字符串内容**保留**
    （真派发 `if (args.includes('--selftest'))` 就在里面，剥掉等于一律洗绿）；转义正确跳过。
    `_code_before_comment` 与 `selftest_code_views` 都委托本函数，杜绝第二份实现漂移。

    与 `scripts/lib/js_comment.py::strip_js_comments_keep_lines` 的分工：那份是**通用** JS 注释
    剥离（保留模板串内容、供判据在代码视图上取数）；这份是**派发判定专用**（模板/docstring
    内容必须折叠为空）。两者语义不同，不为"共用"而牺牲任一侧的刀口。
    """
    is_js = name.endswith((".mjs", ".js", ".ts", ".jsx", ".tsx"))
    py_triple, js_block, js_template = state
    view: list[str] = []
    i, n = 0, len(raw)
    quote = ""
    esc = False
    while i < n:
        c = raw[i]
        # ---- 跨行结构内部：整段吞掉（内容不算代码派发），只找闭合符 ----
        if py_triple:
            if raw.startswith(py_triple, i):
                py_triple = ""
                i += 3
            else:
                i += 1
            continue
        if js_block:
            if c == "*" and i + 1 < n and raw[i + 1] == "/":
                js_block = False
                i += 2
            else:
                i += 1
            continue
        if js_template:
            if c == "\\" and i + 1 < n:
                i += 2
            elif c == "`":
                js_template = False
                i += 1
            else:
                i += 1
            continue
        # ---- 单行字符串（含转义）：内容保留，--selftest 必须能留在视图里 ----
        if quote:
            view.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == quote:
                quote = ""
            i += 1
            continue
        # ---- 代码态：识别本行开启的跨行结构 / 行尾注释 ----
        if not is_js and c in ('"', "'") and raw.startswith(c * 3, i):
            py_triple = c * 3
            i += 3
            continue
        if is_js and c == "/" and i + 1 < n and raw[i + 1] == "*":
            js_block = True
            i += 2
            continue
        if is_js and c == "`":
            js_template = True
            i += 1
            continue
        if c in ('"', "'"):
            quote = c
            view.append(c)
            i += 1
            continue
        if is_js and c == "/" and i + 1 < n and raw[i + 1] == "/":
            break
        if not is_js and c == "#":
            break
        view.append(c)
        i += 1
    state[0], state[1], state[2] = py_triple, js_block, js_template
    return "".join(view)


def selftest_code_views(text: str, name: str) -> list[str]:
    """整份源文件 → 每行的代码视图（与 `text.splitlines()` 一一对应，行号口径不变）。"""
    state = _new_lex_state()
    return [_selftest_line_view(raw, name, state) for raw in text.splitlines()]


def _code_before_comment(line: str, suffix: str) -> str:
    """单行视图 = 跨行状态机在初始态下跑一行（b217 G1：不再是第二份逐行实现）。"""
    return _selftest_line_view(line, suffix, _new_lex_state())


def derived_face_dirs(gates: list[tuple[str, str, list[str], str | None]]) -> tuple[str, ...]:
    """b206 P1：从**清单登记脚本的实际所在目录**派生扫描面，并入固定 `MANIFEST_FACES`。

    规则的立意是"扫描面独立于清单"，但 `MANIFEST_FACES` 是一份硬编码白名单——b206 实测它
    漏掉 `stepby-vue/scripts/`，导致住在那里的 `check-vuetsc.mjs` / `check-perf-budget.mjs`
    的 `--selftest` 对规则④完全隐形：删掉 `vuetscsynth`/`perfbudgetsynth` 两条载体后三闸照常全绿
    （真假绿，主审内存探针复现）。

    派生口径的关键：取**所有** GATES 条目（本体 + synth 都算）的脚本目录。这样"删 synth 载体"
    时本体条目仍在 ⇒ 面不缩小 ⇒ 规则④-B 立刻报"有本体无 synth 载体"；若连本体一起删，脚本
    不再被任何门禁引用，但目录仍在固定面里会照常扫到 ⇒ 规则④-A 仍报"有派发未登记"。
    纯函数，不读盘（只算路径），便于自检直接证伪（注入一条新目录的门禁必须派生出该目录）。
    """
    dirs: set[str] = set(MANIFEST_FACES)
    for _name, cwd, cmd, _kind in gates:
        script = _script_of(list(cmd))
        if not script:
            continue
        try:
            abs_path = os.path.normpath(os.path.join(cwd, script))
            rel = os.path.relpath(abs_path, REPO).replace(os.sep, "/")
        except (ValueError, TypeError):
            continue  # 跨盘符登记（夹具/异常），跳过；固定面仍覆盖真实仓
        parent = os.path.dirname(rel)
        if parent and not parent.startswith(".."):
            dirs.add(parent)
    # 折叠被其它面完全包含的子目录（如 `scripts` 已覆盖 `scripts/verify`）：
    # 嵌套面会让同一脚本被扫两遍，命中表出现重复条目、计数膨胀。保留祖先面即可全覆盖。
    collapsed = {
        d for d in dirs
        if not any(d != other and d.startswith(other + "/") for other in dirs)
    }
    return tuple(sorted(collapsed))


def selftest_face(root: str, gates: list[tuple[str, str, list[str], str | None]] | None = None
                  ) -> list[tuple[str, int, str]]:
    """扫出「代码行里出现 `--selftest`」的脚本，返回 `(相对仓根的 posix 路径, 行号, 行文本)`。

    只读；读不到的目录**不抛**——由 `MIN_SELFTEST_FACE` 那条下限把「扫不到」折进问题列表，
    让调用方按「本轮不作数」处理（前言 ②：判据源缺失必须响亮失败，但缺失本身要能归因）。

    **电池本体也参与扫描**（b151 取消旧的"按 basename 跳过自己"）：那句豁免让
    `run-gates.py --selftest` 成了唯一没有派发面的自检——b150 的 ④ 两条断言因此**从没被执行过**
    （结构上是虚锁，见 `carrier_gaps_from`），而"删掉 gatesynth 条目"这件事在旧口径下同样隐身。
    现在它必须像其它脚本一样被清单提及，提及不到就点名（前言 ⑮：写了没接线＝没写）。

    b206：扫描面 = 固定 `MANIFEST_FACES` ∪ `derived_face_dirs(gates)`。传入 `gates` 时按事实派生
    覆盖新目录；不传（`gates=None`）时退化为旧固定面（仅供 selftest 的"固定面仍在"对照腿使用）。
    """
    faces = derived_face_dirs(gates) if gates is not None else MANIFEST_FACES
    found: list[tuple[str, int, str]] = []
    for face in faces:
        base = os.path.join(root, face)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in MANIFEST_SKIP_DIRS]
            for name in sorted(filenames):
                if not name.endswith(SCRIPT_SUFFIXES):
                    continue
                full = os.path.join(dirpath, name)
                try:
                    with open(full, encoding="utf-8", errors="replace") as fh:
                        text = fh.read()
                except OSError:
                    continue
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                # b217 G1：跨行视图一次算好（state 逐行推进），docstring/模板/块注释续行
                # 的内容被折叠为空，行尾注释被剥；单/双引号字符串内的真派发保留。
                views = selftest_code_views(text, name)
                for no, (line, view) in enumerate(zip(text.splitlines(), views), start=1):
                    s = line.strip()
                    # 两道掩码都承重：① `_is_code_line` 排整行注释；② 跨行视图已剥注释/
                    # docstring/模板内容。少任何一道都会让未登记脚本被假 FATAL（probe_A/G1-A）。
                    if _is_code_line(s) and "--selftest" in view:
                        found.append((rel, no, s[:160]))
                        break
    return found


def _norm_repo_path(script: str, cwd: str) -> str:
    """把「登记写法（相对各自 cwd）」归一成相对仓根的 posix 路径，供精确相等比较。

    b231：旧 `_covers` 用 `rel.endswith("/" + p)` 近似，跨仓同名相对路径会假覆盖——
    新增 `stepby-vue/scripts/run-gates.py`（登记里已有根仓 `scripts/run-gates.py`）会被
    误判为"已登记"，④-A/④-B 两道闸照常全绿，真"写了没接线"不产生红。
    cwd 为空串（合成夹具/无 cwd 登记）时按仓根解释；跨盘符归一失败时回退原写法
    （此时精确相等可能判"未覆盖"，fail-closed 方向是报缺口而不是假绿）。
    """
    try:
        base = cwd if cwd else REPO
        abs_path = os.path.normpath(os.path.join(base, script))
        return os.path.relpath(abs_path, REPO).replace(os.sep, "/")
    except (ValueError, TypeError):
        return script.replace("\\", "/")


def _registered_paths(
    gates: list[tuple[str, str, list[str], str | None]],
    selftest_only: dict[str, str],
    external: dict[str, tuple[str, str, str]],
) -> list[str]:
    """清单「提及」过的脚本路径（本体 + 自检 + 两张登记表），**归一到相对仓根的 posix 路径**。

    b231：GATES 的 script 相对各自 cwd，必须连同 cwd 一起归一；两张登记表的键本就相对仓根，
    用仓根作 cwd 归一是恒等。返回归一值后 `_covers` 才能做精确相等，而不是会被跨仓同名
    路径骗过的后缀匹配。
    """
    listed = [
        _norm_repo_path(script, cwd)
        for _n, cwd, cmd, _k in gates
        for script in [_script_of(list(cmd))]
        if script
    ]
    # 两张登记表按仓根归一（键已是相对仓根写法）
    listed += [_norm_repo_path(p, REPO) for p in selftest_only]
    listed += [_norm_repo_path(p, REPO) for p in external]
    return listed


def _covers(registered: list[str], rel: str) -> bool:
    """`registered` 与 `rel` 都是相对仓根的 posix 路径 ⇒ 精确相等。
    旧后缀近似（b231 前）会把跨仓同名相对路径误判为已覆盖，制造门禁假绿。
    """
    return rel in registered


def carrier_gaps_from(
    face: list[tuple[str, int, str]],
    gates: list[tuple[str, str, list[str], str | None]],
    selftest_only: dict[str, str],
    external: dict[str, tuple[str, str, str]],
    carrier_live,
) -> list[str]:
    """规则 ④ 的纯函数部分——真判据与自检的反脆弱腿**共用这一份**（两份实现必漂）。"""
    problems: list[str] = []
    if len(face) < MIN_SELFTEST_FACE:
        problems.append(
            f"`--selftest` 派发面只扫到 {len(face)} 处（下限 {MIN_SELFTEST_FACE}）"
            "⇒ 采集面坏了（目录读不到／掩码规则被改），不得读成「全部已登记」"
        )
    registered = _registered_paths(gates, selftest_only, external)
    for rel, line_no, _text in face:
        if _covers(registered, rel):
            continue
        problems.append(
            f"`{rel}:{line_no}` 自带 `--selftest` 派发，却既不在 GATES、也不在 "
            "SELFTEST_ONLY／EXTERNAL_SELFTEST ⇒ 它的自检永远不会被任何载体执行（写了没接线＝没写）"
        )
    # 「EXTERNAL_SELFTEST 这条登记还对应着一件事吗」的参考集合**只能由派发面给**，不得把
    # 被审对象自己算进去（前言 ㉔：参考集合包含被审对象时，"从未被提及"这类否定面恒不成立）。
    # 旧写法把 `list(external)` 也并进 `registered`，于是这一支**结构上永远打不中**——
    # b150 立这条判据时就是这么写的，而 `run-gates.py --selftest` 当时没有任何载体跑它
    # （电池里没有 gatesynth 条目），所以那条死锁一直活到本批才被发现的。
    face_paths = [rel for rel, _no, _text in face]
    for script, (_why, carrier_file, needle) in external.items():
        # b231：external 键按仓根归一后再精确比较（与 _covers 的新口径一致）
        if not any(_covers([_norm_repo_path(script, REPO)], rel) for rel in face_paths):
            problems.append(
                f"EXTERNAL_SELFTEST 登记的 `{script}` 已不再有 `--selftest` 派发"
                "（派发面扫不到它）⇒ 这条豁免描述的是不存在的事，要么撤下，"
                "要么它的登记路径写错了"
            )
        if not carrier_live(carrier_file, needle):
            problems.append(
                f"`{script}` 声称载体在 `{carrier_file}` 的「{needle}」，但那句话已经找不到了"
                " ⇒ 「电池之外有载体」不再成立，必须把它接回电池或补回配方"
            )
    return problems


def synth_carrier_paths(
    gates: list[tuple[str, str, list[str], str | None]],
    selftest_only: dict[str, str],
    external: dict[str, tuple[str, str, str]],
) -> list[str]:
    """b192：**真正能让自检被电池执行**的载体路径集合——只取自检通道。

    与 `_registered_paths` 的区别是决定性的：后者把**本体**条目也算"提及"，于是
    `linkaudit --gate` 那样只有本体、没有 synth 的脚本，`carrier_gaps_from` 会误判
    "已登记"而全绿（其实它的 30+ 条 selftest 从不被任何载体跑，b150"写了没接线＝没写"）。
    这里只收：GATES 里 `_is_selftest_cmd` 为真的条目 + 两张登记表——它们才真正执行自检。
    """
    paths = [
        _norm_repo_path(script, cwd)
        for _n, cwd, cmd, _k in gates
        if _is_selftest_cmd(list(cmd))
        for script in [_script_of(list(cmd))]
        if script
    ]
    # b231：与 _registered_paths 同一归一口径，两张登记表按仓根归一
    paths += [_norm_repo_path(p, REPO) for p in selftest_only]
    paths += [_norm_repo_path(p, REPO) for p in external]
    return paths


def synth_carrier_gaps_from(
    face: list[tuple[str, int, str]],
    gates: list[tuple[str, str, list[str], str | None]],
    selftest_only: dict[str, str],
    external: dict[str, tuple[str, str, str]],
) -> list[str]:
    """b192 规则④-B：每个 `--selftest` 派发点都必须有**自检通道**覆盖（本体不算）。

    与 `carrier_gaps_from`（规则④-A：派发点必须被清单"提及"）互补：A 查"有没有写"，
    B 查"写了的自检有没有真的被跑"。纯函数，真判据与合成自检共用同一份。
    """
    problems: list[str] = []
    carriers = synth_carrier_paths(gates, selftest_only, external)
    for rel, line_no, _text in face:
        if _covers(carriers, rel):
            continue
        problems.append(
            f"`{rel}:{line_no}` 的 --selftest 有本体条目却无 synth 载体 ⇒ "
            "自检从不被任何载体执行（写了没接线＝没写，b192）"
        )
    return problems


def carrier_gaps(root: str, gates, selftest_only, external) -> list[str]:
    def live(rel_file: str, needle: str) -> bool:
        full = os.path.join(root, rel_file)
        if not os.path.isfile(full):
            return False
        with open(full, encoding="utf-8", errors="replace") as fh:
            return needle in fh.read()

    face = selftest_face(root, gates)  # b206：按 GATES 脚本实际目录派生面，堵白名单盲区
    # 规则④-A（派发点被清单提及）+ ④-B（自检有 synth 载体）合并：缺一都算缺口。
    return (carrier_gaps_from(face, gates, selftest_only, external, live)
            + synth_carrier_gaps_from(face, gates, selftest_only, external))



def manifest_gaps(
    gates: list[tuple[str, str, list[str], str | None]],
    live_db: set[str],
    browser: set[str],
    selftest_only: dict[str, str],
) -> list[str]:
    """清单自身的四条结构不变式。返回问题列表；**空列表才是清单可用**。

    ① 每个脚本要么有本体条目，要么在 `selftest_only` 里带理由登记（缺 ⇒ 判据不跑而电池照常绿）；
    ② 登记过的脚本若又出现了本体条目 ⇒ 豁免该撤（"未命中的豁免必须报撤销"同一条纪律）；
    ③ `LIVE_DB_GATES` / `BROWSER_GATES` 的每个名字必须是真实条目
       （否则"读库的要排在浏览器套件之后""退 2 = 没跑"这两条口径管的是不存在的门禁）；
    ④（b150 新增，实现在 `carrier_gaps_from`，真跑路径与上面三条**同一道闸**合并上报）
       磁盘上自带 `--selftest` 派发的脚本必须被清单提及——①②③ 的采集面取自 `GATES` 自身，
       于是"什么都没进清单"这一型对它们结构性隐身：把面换成磁盘才看得见（前言 ⑬ 的镜像）。
    """
    problems: list[str] = []
    names = {g[0] for g in gates}
    for kind, group in (("LIVE_DB_GATES", live_db), ("BROWSER_GATES", browser)):
        for missing in sorted(set(group) - names):
            problems.append(f"{kind} 里的 `{missing}` 不在 GATES 清单中 ⇒ 那条排序/口径约束管的是不存在的门禁")
    has_body: set[str] = set()
    has_synth: set[str] = set()
    for _name, _cwd, cmd, _kind in gates:
        script = _script_of(list(cmd))
        if not script:
            continue
        (has_synth if _is_selftest_cmd(list(cmd)) else has_body).add(script)
    for script in sorted(has_synth - has_body):
        if script not in selftest_only:
            problems.append(
                f"`{script}` 在电池里只有自检通道、没有本体 ⇒ 判据不跑而电池照常绿"
                f"（若确属无结论的派生模块/纯函数，请进 SELFTEST_ONLY 并写自足理由）"
            )
    for script in sorted(set(selftest_only) & has_body):
        problems.append(f"`{script}` 登记为'只有自检'，但清单里已有本体条目 ⇒ 该豁免必须撤下")
    for script in sorted(set(selftest_only) - has_synth):
        problems.append(f"SELFTEST_ONLY 登记的 `{script}` 在清单里没有任何自检条目 ⇒ 条目腐化，该撤下")
    return problems


def _gate_cmd(gates, name: str) -> list[str]:
    """取一条门禁的命令数组（合成夹具用）；不存在则空数组。"""
    for g in gates:
        if g[0] == name:
            return list(g[2])
    return []


def workspace_scope_flags(gates, ci_lines: list[str]) -> list[str]:
    """b190/b191：核验 Rust 门禁（fmt/clippy/test）是否覆盖整个 workspace，返回缺口列表（空=合格）。

    根 manifest 同时是 [package]+[workspace]（members=governance/migration）；不带
    `--all`/`--workspace` 时 Cargo 只作用于根 crate，两个成员 crate 逃出采集面——
    b190 实测 fmt/clippy 因此漏掉 governance 的 2 个 clippy 错误；b191 发现 libtest
    同为 `cargo test --lib`（漏 governance 24 个单测，而 CI 的 `cargo test --workspace`
    覆盖）——本地门禁跑绿而 CI 抓到回归。此判据把 GATES 与 CI 两处命令形状一起钉住，
    纯函数便于合成正反两面。"""
    problems: list[str] = []
    if "--all" not in _gate_cmd(gates, "fmt"):
        problems.append("run-gates fmt 缺 --all（成员 crate 逃出采集面）")
    if "--workspace" not in _gate_cmd(gates, "clippy"):
        problems.append("run-gates clippy 缺 --workspace（成员 crate 逃出采集面）")
    if "--workspace" not in _gate_cmd(gates, "libtest"):
        problems.append("run-gates libtest 缺 --workspace（governance 单测逃出采集面）")
    ci_fmt = [ln for ln in ci_lines if "cargo fmt" in ln and "run:" in ln]
    ci_clip = [ln for ln in ci_lines if "cargo clippy" in ln and "run:" in ln]
    # CI 里有两类 cargo test：主测试步骤（`cargo test --workspace`）与方言冒烟
    # （`cargo test --lib live_db_smoke -- --ignored`，单 crate 是刻意的）。采集面判据只看
    # 主测试步骤——排除带 --ignored/live_db_smoke 的定向冒烟，否则会把合理特例误报成缺口。
    ci_test = [
        ln for ln in ci_lines
        if "cargo test" in ln and "run:" in ln
        and "--ignored" not in ln and "live_db_smoke" not in ln
    ]
    if not ci_fmt or not all("--all" in ln for ln in ci_fmt):
        problems.append("CI fmt 缺 --all")
    if not ci_clip or not all("--workspace" in ln for ln in ci_clip):
        problems.append("CI clippy 缺 --workspace")
    if not ci_test or not all("--workspace" in ln for ln in ci_test):
        problems.append("CI test 缺 --workspace")
    return problems


def _read_ci_lines() -> list[str]:
    """读 CI yaml 的行（路径拼接，避免整串形如"目录/文件"被悬挂引用判据采集）。"""
    p = os.path.join(REPO, ".github", "workflows", "ci" + ".yml")
    try:
        with open(p, encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


def run_selftest() -> int:
    """退出码分类、选择语义、**清单结构不变式**与**环境归因**的自检（合成输入，双向）。"""
    fake = [("helmrender", "", [], "py"), ("helmvals", "", [], "py"), ("clippy", "", [], "cargo")]
    # ---- 清单结构不变式的合成两面（b89 自曝：接 `--selftest` 时把**本体那一行替换掉了**，
    # 于是五把判据整轮不跑，而新接的五把自检条条绿、电池 PASS 75 / FAIL 0。
    # 这条教训的形状是"接线动作本身可以是拆线动作"，只有结构对账抓得到。----
    script = "x_audit.py"  # 合成夹具：不带目录前缀，免得被 `recover` 的引用悬挂判据当成真实路径
    fake_both = [("xsynth", "", ["{py}", script, "--selftest"], "py"),
                 ("xbody", "", ["{py}", script], "py")]
    fake_replaced = [("xsynth", "", ["{py}", script, "--selftest"], "py")]
    fake_other_present = [("xsynth", "", ["{py}", script, "--selftest"], "py"),
                          ("otherbody", "", ["{py}", "other.py"], "py")]
    # ---- 规则 ④ 的合成两面（b150）：路径**一律运行时拼接**——写成"目录 + 斜杠 + 文件名"的字面串
    # 会被 `recovery_gap.py` 的悬挂引用判据采集成"仓库路径引用"并报"未定性"（b89 立的纪律，
    # 而写那条纪律的说明文字自己也撞过一次；前言 ㉘"反例的字符必须落在掩码序列之外"同族）。----
    def _jp(*parts: str) -> str:
        return "/".join(parts)

    _new_name = "x_new" + ".mjs"  # 拆开写：整串形如"目录/文件"才会被悬挂引用判据采集
    _new_rel = _jp("stepby-vue", "tests", "e2e", _new_name)
    _new_key = _jp("tests", "e2e", _new_name)
    _new_script_hit = (_new_rel, 7, "if (args.includes('--selftest')) process.exit(selftest())")
    # 垫面：MIN_SELFTEST_FACE 条**已登记**的派发。没有它，每条合成用例都会先红在"面低于下限"上，
    # 那红的是夹具而不是判据（前言 ⑥/⑬：反脆弱腿必须承重，输入必须非空且形状对）。
    _pad_face = [
        (_jp("scripts", "pad%d" % i + ".py"), 1, 'if "--selftest" in sys.argv: raise SystemExit(selftest())')
        for i in range(MIN_SELFTEST_FACE)
    ]
    _pad_gates = [
        ("padsynth%d" % i, "", ["{py}", _jp("scripts", "pad%d" % i + ".py"), "--selftest"], "py")
        for i in range(MIN_SELFTEST_FACE)
    ]
    _live_true = lambda *_a: True  # noqa: E731
    _live_false = lambda *_a: False  # noqa: E731
    _real_face = selftest_face(REPO, GATES)  # b206：真树面也按 GATES 事实派生（与本体同口径）
    _c4_unreg = carrier_gaps_from(_pad_face + [_new_script_hit], _pad_gates, {}, {}, _live_true)
    # EXTERNAL_SELFTEST 的三种形状**各有自己的用例**：登记的路径不在派发面（该撤）、
    # 路径在而载体文案没了（不再成立）、两者都对（合规正控）。
    # 旧夹具只造了第三种，而前两支当时的判据写法使它们结构上打不中（见 `carrier_gaps_from`）。
    # b231：EXTERNAL 键与派发面同口径（相对仓根），故合成夹具也用 _new_rel 而非 vue cwd 相对写法
    _ext_reg = {_new_rel: ("理由", _jp("docs", "none" + ".md"), "needle")}
    _c4_ext_ok = carrier_gaps_from(_pad_face + [_new_script_hit], _pad_gates, {}, _ext_reg, _live_true)
    _c4_ext_dead = carrier_gaps_from(_pad_face + [_new_script_hit], _pad_gates, {}, _ext_reg, _live_false)
    _c4_ext_stale = carrier_gaps_from(_pad_face, _pad_gates, {}, _ext_reg, _live_true)
    # docker 归因这条取的是**元组的第一项**，而元组可能根本没有（分类器坏时返回 None）。
    # 直接 `[0]` 会让自检崩在 TypeError：退出码仍是 1，但"红在哪条"丢了——盘上变异
    # （把 `env_absence` 改成恒 None）实测就是这个结局。取"读不到也给名字"的写法，
    # 与 b88 `dangling_audit` 那处 `(... or ["<本体一条红都没报 …>"])[0]` 同形。
    docker_got = env_absence(_ENV_HELM_ALL)
    docker_kind = docker_got[0] if docker_got else "<分类器对 docker 夹具返回 None>"
    nginx_got = env_absence(_ENV_NGINX_ALL)
    nginx_kind = nginx_got[0] if nginx_got else "<分类器对 nginx 单行夹具返回 None>"
    rollup_got = env_absence(_ENV_HELM_ROLLUP)
    rollup_kind = rollup_got[0] if rollup_got else "<分类器对'带汇总行'夹具返回 None>"
    # b315 G1：整体退出码判据的接线锁——selftest 断言的 overall_exit 必须与 main()
    # 真正调用的函数是同一个，防止"测死函数"假绿（b312 G2 同族）。读自身源码，
    # 取 main() 定义体（到下一个顶层 def 或 `if __name__`），钉住汇总 return 必须委托。
    _self_src = io.open(os.path.abspath(__file__), encoding="utf-8", errors="replace").read()
    _main_at = _self_src.find("\ndef main()")
    _main_body = _self_src[_main_at:] if _main_at >= 0 else ""
    # 剥掉纯注释行：本函数上方的说明里引用了旧内联式字面量，不能让"注释提到"算作接线。
    _main_code = "\n".join(ln for ln in _main_body.splitlines() if not ln.lstrip().startswith("#"))
    checks = [
        ("结构：自检与本体并存 ⇒ 清单没有缺口（正控）",
         manifest_gaps(fake_both, set(), set(), {}) == []),
        ("结构：把本体**替换**成自检必须点名（这正是本批踩过的那一步）",
         any("只有自检通道" in p for p in manifest_gaps(fake_replaced, set(), set(), {}))),
        ("结构：同一缺口不因清单里另有别的脚本而消失（不得泛指'电池里有判据'）",
         len(manifest_gaps(fake_other_present, set(), set(), {})) == 1),
        ("结构：确属纯函数/派生模块时，带理由登记必须放行（否则这张表就是摆设）",
         manifest_gaps(fake_replaced, set(), set(), {script: "整份文件是采集面派生，不出结论"}) == []),
        ("结构：登记之后又出现本体条目 ⇒ 豁免该撤（未命中的豁免必须报撤销）",
         any("必须撤下" in p for p in manifest_gaps(fake_both, set(), set(), {script: "旧理由"}))),
        ("结构：登记的脚本在清单里根本没有自检条目 ⇒ 条目腐化必须点名",
         any("没有任何自检条目" in p
             for p in manifest_gaps(fake_both, set(), set(), {"gone.py": "x"}))),
        ("结构：LIVE_DB_GATES 指向不存在的条目必须点名",
         any("ghost" in p for p in manifest_gaps(fake, {"ghost"}, set(), {}))),
        ("结构：BROWSER_GATES 同理（否则'退 2 = 没跑'那句口径管的是不存在的门禁）",
         len(manifest_gaps(fake, set(), {"ghost2"}, {})) == 1),
        # ---- 规则 ④（b150）：清单外的新脚本对 ①②③ 结构性隐身，只有把面换成磁盘才看得见 ----
        # 夹具的垫面由 MIN_SELFTEST_FACE 条**已登记**的派发组成：少了它，每一条合成用例都会先红在
        # "面低于下限"上，那红的是夹具而不是判据（前言 ⑥/⑬：反脆弱腿必须承重，输入必须非空）。
        ("④ 面低于下限必须点名（扫不到不得读成「全部已登记」）",
         any("下限" in p for p in carrier_gaps_from([], _pad_gates, {}, {}, _live_true))),
        ("④ 自带 --selftest 派发却没进清单 ⇒ 必须点名到文件与行号",
         len(_c4_unreg) == 1
         and "写了没接线" in _c4_unreg[0]
         and (_new_name + ":7") in _c4_unreg[0]),
        ("④ 已登记成自检条目 ⇒ 不得报（合规形状）",
         carrier_gaps_from(
             _pad_face + [_new_script_hit],
             _pad_gates + [("xnew", VUE, ["{node}", _new_key, "--selftest"], "node")],
             {}, {}, _live_true) == []),
        ("④ b231 跨仓同名不得假覆盖：根仓登记 scripts/run-gates.py 不能覆盖 vue 仓同名脚本",
         # 旧后缀近似 `rel.endswith("/" + p)` 会把 stepby-vue/scripts/run-gates.py
         # 误判为已被 scripts/run-gates.py 覆盖 ⇒ ④-A/④-B 假绿。精确归一只认同仓同路径。
         (lambda face: any("无 synth 载体" in p for p in synth_carrier_gaps_from(
             face, _pad_gates, {}, {})))(
             _pad_face + [(_jp("stepby-vue", "scripts", "run-gates.py"), 3,
                           'if "--selftest" in sys.argv: pass')])
         and _norm_repo_path(_jp("scripts", "run-gates.py"), REPO)
         != _norm_repo_path(_jp("scripts", "run-gates.py"), VUE)),
        ("④ 只在 SELFTEST_ONLY 带理由登记 ⇒ 同样不得报（第三类合法登记）",
         carrier_gaps_from(
             _pad_face + [_new_script_hit], _pad_gates,
             # b231：SELFTEST_ONLY 键与派发面同口径（仓根相对），不能用 vue cwd 相对写法
             {_new_rel: "本体要两份全量日志，电池里没有稳定输入对"},
             {}, _live_true) == []),
        ("④ 注释／文档行里的 --selftest 不算派发（掩码必须承重）",
         not _is_code_line("# 用法：跑 --selftest")
         and not _is_code_line("* node x.mjs --selftest")
         and not _is_code_line("// 实测 --selftest 打进对方的 SYNTH_OK")
         and _is_code_line("if (args.includes('--selftest')) process.exit(selftest())")),
        ("④-b b216 行尾注释里的 --selftest 不算派发（假红：未登记脚本被判 FATAL）",
         "--selftest" not in _code_before_comment(
             "const x = 1; // 用法：node x.mjs --selftest", "x.mjs")
         and "--selftest" not in _code_before_comment(
             "MIN_HELP_SERIES = 25  # 见 --selftest 的真树正控", "x.py")
         and "--selftest" not in _code_before_comment(
             "echo hi # 跑 --selftest", "x.sh")),
        ("④-c b216 正控：真代码派发与字符串内 // 不得被误剥（防一律洗绿）",
         "--selftest" in _code_before_comment(
             "if (args.includes('--selftest')) process.exit(selftest())", "x.mjs")
         and "--selftest" in _code_before_comment(
             "const s = 'http://x'; run('--selftest')", "x.mjs")
         and _is_code_line("# 用法：跑 --selftest") is False),
        # ---- b217 G1：跨行词法状态机的双向夹具（docstring/模板续行不算派发、反引号真派发不丢）----
        ("④-d b217 docstring 续行里的 --selftest 不算派发（假 FATAL 根治）",
         "--selftest" not in selftest_code_views(
             'def f():\n    """\n    node x --selftest\n    """\n' + "    if '--selftest' in sys.argv: pass\n", "x.py")[2]
         and "--selftest" in selftest_code_views(
             'def f():\n    """\n    node x --selftest\n    """\n' + "    if '--selftest' in sys.argv: pass\n", "x.py")[4]),
        ("④-e b217 跨行模板串续行里的 --selftest 不算派发（假 FATAL 根治）",
         "--selftest" not in selftest_code_views(
             'const u = `\nnode x --selftest\n`;\nif (args.includes("--selftest")) pass\n', "x.mjs")[1]
         and "--selftest" in selftest_code_views(
             'const u = `\nnode x --selftest\n`;\nif (args.includes("--selftest")) pass\n', "x.mjs")[3]),
        ("④-f b217 反引号内 // 不得误剥同行真派发（假绿根治）",
         "--selftest" in _code_before_comment(
             "const base = `http://x`; if (args.includes('--selftest')) run()", "x.mjs")
         and "--selftest" in selftest_code_views(
             "const base = `http://x`; if (args.includes('--selftest')) run()", "x.mjs")[0]),
        ("④-g b217 块注释续行不算派发且闭合后恢复（跨行状态机承重）",
         "--selftest" not in selftest_code_views(
             "/*\n node x --selftest\n*/\nif (a === '--selftest') pass\n", "x.mjs")[1]
         and "--selftest" in selftest_code_views(
             "/*\n node x --selftest\n*/\nif (a === '--selftest') pass\n", "x.mjs")[3]),
        ("④ 真树反证：两份共享实现只在文档注释里提过 --selftest，不得被扫进派发面",
         not any(("dataset-window" in rel) for rel, _n, _t in _real_face)
         and not any(("console-allowlist." in rel) for rel, _n, _t in _real_face)),
        ("④ 真树正控：本批新写的对账尺与电池外的配方项都确实在派发面里（否则上面几条都是空转）",
         any(("main-feature-diff" in rel) for rel, _n, _t in _real_face)
         and any(("collect-warnings" in rel) for rel, _n, _t in _real_face)),
        # ---- b206 P1：派发面必须按 GATES 事实派生，覆盖每个 synth 载体脚本 ----
        ("④ 真树正控：删掉任一 synth 载体后，其脚本必须立刻进④-B缺口（旧白名单漏 vue/scripts 时删了仍全绿=假绿）",
         all(
             needle in " ".join(synth_carrier_gaps_from(
                 selftest_face(REPO, [g for g in GATES if g[0] != name]),
                 [g for g in GATES if g[0] != name], SELFTEST_ONLY, EXTERNAL_SELFTEST))
             for name, needle in (("vuetscsynth", "check-vuetsc.mjs"),
                                  ("perfbudgetsynth", "check-perf-budget.mjs")))),
        ("④ 派生反脆弱：往新目录登记一条门禁，derived_face_dirs 必须派生出那个新目录（堵白名单漂移）",
         "brand/new/gates" in derived_face_dirs(
             [("probe", os.path.join(REPO, "brand", "new", "gates"),
               ["{node}", "probe.mjs", "--selftest"], "node")])),
        ("④ 派生不缩面：删掉 synth 载体但保留本体，派生面仍覆盖该脚本（否则删载体能绕过④-B）",
         any("check-vuetsc" in rel for rel, _n, _t in selftest_face(
             REPO, [g for g in GATES if g[0] == "vuetsc"]))),
        ("④ 派生面去重：固定面与派生面归一到 posix，同一脚本不得被扫两遍（b206 混合分隔符致 19 条重复）",
         (lambda f: len(f) == len({(r, n) for r, n, _t in f}))(_real_face)
         and all("\\" not in d for d in derived_face_dirs(GATES))),
        # ---- b192 规则④-B：有派发但无 synth 载体必须报（本体不算载体）----
        ("④-B 反例：脚本有自检派发+本体条目但无 synth ⇒ 必须报（b192 linkaudit 原形）",
         any("无 synth 载体" in p for p in synth_carrier_gaps_from(
             _pad_face + [_new_script_hit],
             # b231：cwd 显式给 VUE，与派发面 stepby-vue/... 同口径（旧 "" 靠后缀近似碰巧覆盖）
             _pad_gates + [("bodyonly", VUE, ["{node}", _new_key, "--gate"], "node")],
             {}, {}))),
        ("④-B 正控：补上 synth 条目后同一派发点不再报",
         synth_carrier_gaps_from(
             _pad_face + [_new_script_hit],
             _pad_gates + [("new synth", VUE, ["{node}", _new_key, "--selftest"], "node")],
             {}, {}) == []),
        ("④-B 对照：登记进 SELFTEST_ONLY 的同形状也视为有载体",
         synth_carrier_gaps_from(
             _pad_face + [_new_script_hit], _pad_gates,
             # b231：SELFTEST_ONLY 键用仓根相对口径
             {_new_rel: "载体在配方里"}, {}) == []),
        ("④-B 真树正控：link-audit/mdtablesynth 等已补载体的脚本不在缺口里（否则本判据空转）",
         # b231：synth_carrier_gaps_from 返回 list[str]（问题文案），旧代码误当 3 元组解包；
         # 缺口为空时 any 不进循环体而幸免，一旦真有缺口就 ValueError 把门禁自己搞崩。
         not any(("link-audit" in p or "md_table_guard" in p) for p in
                 synth_carrier_gaps_from(_real_face, GATES, SELFTEST_ONLY, EXTERNAL_SELFTEST))),
        # 三条各只命中自己那一支：`不再成立` 只由 carrier_live 决定、`已不再有派发` 只由派发面决定、
        # 正控要求两支同时成立时**一条都不报**（缺正控则"恒报"的退化也能同时满足前两条）。
        ("④ EXTERNAL_SELFTEST 的载体文案在指定文件里找不到 ⇒ 必须且只报「不再成立」",
         len(_c4_ext_dead) == 1 and "不再成立" in _c4_ext_dead[0]
         and _new_name in _c4_ext_dead[0]),
        ("④ EXTERNAL_SELFTEST 登记的路径已不在派发面 ⇒ 必须点名「已不再有派发」并给出撤下动作",
         len(_c4_ext_stale) == 1 and "已不再有" in _c4_ext_stale[0]
         and "要么撤下" in _c4_ext_stale[0]),
        ("④ 登记与载体两支同时成立 ⇒ 不得报（合规形状，防上面一对用例被「恒报」蒙过）",
         _c4_ext_ok == []),
        ("④ 真实清单当前无缺口（本体跑之前这一条必须成立，否则本轮不作数）",
         carrier_gaps(REPO, GATES, SELFTEST_ONLY, EXTERNAL_SELFTEST) == []),
        ("④ 派发面自身非空且过下限（真盘扫描，不是合成夹具）",
         len(_real_face) >= MIN_SELFTEST_FACE),
        # ---- 项 16（b89 收口）：环境性缺位必须是第三种结局，而不得洗成绿 ----
        ("环境：每条失败块都带 Redis 标记 ⇒ 归因 redis 且块数如实",
         env_absence(_ENV_LIB_ALL) == ("redis", ENV_ABSENCE_KINDS["redis"][1], 2)),
        ("环境：一块环境 + 一块真断言 ⇒ 整体照常红（不得连坐成'不作数'）",
         env_absence(_ENV_LIB_MIXED) is None),
        ("环境：块里同时出现标记与 assertion ⇒ 内容黑名单先赢，判 None",
         env_absence(_ENV_LIB_ASSERT_SAME_BLOCK) is None),
        ("环境：装载处 panic 但消息里没有标记 ⇒ None（**标记腿**独立有效）",
         env_absence(_ENV_LIB_REAL_FAIL) is None),
        ("环境：有标记但 panic 落在产品码里 ⇒ None（**站点腿**独立有效）",
         env_absence(_ENV_LIB_OTHER_SITE_PANIC) is None),
        ("环境：日志只是**提到过**这句（没有失败块、失败行里也没有）⇒ 不得归因",
         env_absence("test x ... ok\n连接测试 Redis 失败（已重试 3 次\n") is None),
        ("环境：空输入 ⇒ None（取不到不得读成结论，⑧ 同族）",
         env_absence("") is None),
        ("环境：无分块格式、每条失败行都带 docker 标记 ⇒ 归因 docker",
         docker_kind == "docker"),
        ("环境：失败行里混一条真渲染错误 ⇒ None（窄路同样不得连坐）",
         env_absence(_ENV_HELM_MIXED) is None),
        ("环境：单行同时带 docker marker + assertion ⇒ None（b195 窄路黑名单全局优先）",
         env_absence(_ENV_HELM_MIXED_SAME_LINE) is None),
        ("环境：_has_disqualifier 单一判定两路共用（blocks 与 tail 不能漂移）",
         _has_disqualifier("assertion") and _has_disqualifier("error[E") and not _has_disqualifier("docker API")),
        ("环境：第三路——tail 带 disqualifier 的失败行 + 可归因 UNRUN 块 ⇒ None（不得洗白真失败）",
         env_absence(_ENV_TAIL_DISQ_WITH_UNRUN_BLOCK) is None),
        ("环境：正控——同形状但 tail 失败行无 disqualifier ⇒ 仍归因 docker（不得过宽）",
         env_absence(_ENV_TAIL_DISQ_WITH_UNRUN_BLOCK.replace("some assertion failed", "env warmup")) is not None),
        ("环境：整份只有一行、没有 ✘ 的 nginx 形状 ⇒ 照常归因",
         nginx_kind == "docker"),
        ("环境：不带原因的汇总行不参与对账 ⇒ 仍归因（口径按实登记，不是放宽）",
         rollup_kind == "docker"),
        ("解码：GBK 字节里的 `失败：` 必须还原成可匹配文本（否则归因读的是乱码）",
         "失败：" in _decode("helm template 失败：failed".encode("gb18030"))),
        ("解码：UTF-8 字节不得被误按 GB18030 解（两向都往返）",
         _decode("helm template 失败：failed".encode("utf-8")) == "helm template 失败：failed"),
        # ---- 折算口径与它的接线（b89：判据抽成纯函数之后，"有没有被真的调用"必须有反查）----
        ("折算：FAIL + 环境夹具 ⇒ UNRUN，种类/动作/行数如实",
         gate_outcome(101, _ENV_LIB_ALL) == (EXIT_UNRUN, "redis", ENV_ABSENCE_KINDS["redis"][1], 2)),
        ("折算：PASS 不得被改判（环境分支只活在 fail 上，绿就是绿）",
         gate_outcome(0, _ENV_LIB_ALL) == (0, "", "", 0)),
        ("折算：UNRUN(2) 不得再折一次（没跑成与跑坏了是两件事）",
         gate_outcome(2, _ENV_LIB_ALL) == (2, "", "", 0)),
        ("折算：真红（无环境证据）原码保留（不得把红洗成'没跑'）",
         gate_outcome(101, _ENV_LIB_REAL_FAIL) == (101, "", "", 0)),
        ("接线：主循环必须真的调用折算函数（写了没接线=没写）",
         ("gate_" + "outcome(") in own_top_level_body("main")),
        ("接线反查的采集面非空（取错函数体时上面那条会跟着红，这是正控）",
         "subprocess.run(" in own_top_level_body("main")),
        ("环境：真实清单当前三条不变式都成立（这条红就是本批那次的形状）",
         manifest_gaps(GATES, LIVE_DB_GATES, BROWSER_GATES, SELFTEST_ONLY) == []),
        # 采集面自身的正控（b146）：SELFTEST_ONLY 的键必须**能被 `_script_of` 认出来**——
        # 认不出来时该条目不进 has_synth，规则 ④ 会把这条合法登记判成"条目腐化"，
        # 报的话还是"清单里没有它的自检条目"，把人支使去删登记（而那正是撤掉唯一防线）。
        # 反向也判：真清单里每一条脚本型门禁（带后缀）都得能被识别，否则它对三条不变式隐身。
        ("采集面：SELFTEST_ONLY 每个键都能被 _script_of 认出后缀",
         all(_script_of([k]) == k for k in SELFTEST_ONLY)),
        ("采集面：清单里带后缀的脚本门禁全部对不变式可见（>= 登记数）",
         sum(1 for g in GATES if _script_of(list(g[2]))) >= len(SELFTEST_ONLY)),
        ("0 ⇒ pass", gate_state(0) == "pass"),
        ("1 ⇒ fail", gate_state(1) == "fail"),
        ("2 ⇒ unrun", gate_state(2) == "unrun"),
        ("101（cargo/clippy 编译失败）⇒ fail，不得当 PASS 计入", gate_state(101) == "fail"),
        ("127（命令不存在）⇒ fail", gate_state(127) == "fail"),
        ("-6（被信号杀死）⇒ fail", gate_state(-6) == "fail"),
        ("标签与计数同源：FAIL(101) 的计数必须是 fail",
         gate_label(101).startswith("FAIL") and gate_state(101) == "fail"),
        ("汇总：只有一把 101 时整体必须非零", overall_exit([("clippy", 101, 0.0)]) == EXIT_FAIL),
        ("汇总：unrun 也算没通过（没跑不冒充干净）", overall_exit([("x", 2, 0.0)]) == EXIT_FAIL),
        ("汇总：全 PASS 才返回 0（正控）", overall_exit([("a", 0, 0.0), ("b", 0, 0.0)]) == EXIT_PASS),
        ("汇总：正控不得把 fail 洗成 0（混合输入）",
         overall_exit([("a", 0, 0.0), ("b", 101, 0.0)]) == EXIT_FAIL),
        # ---- 项 11：空选择不得读成"全部通过" ----
        ("汇总：空结果 ⇒ UNRUN（不是 PASS）", overall_exit([]) == EXIT_UNRUN),
        ("选择：没有 --only ⇒ 全跑且无 unmatched",
         select_gates(fake, []) == (fake, [])),
        ("选择：命中的模式必须筛出对应门禁",
         [g[0] for g in select_gates(fake, ["helm"])[0]] == ["helmrender", "helmvals"]),
        ("选择：拼错的模式必须进 unmatched（不得静默空集）",
         select_gates(fake, ["helml"])[1] == ["helml"]),
        ("选择：部分命中时 unmatched 只列没命中的那一个",
         select_gates(fake, ["clippy", "zzz"])[1] == ["zzz"]),
        ("选择：未命中时不得返回非空 selected（否则 FATAL 分支被绕开）",
         select_gates(fake, ["zzz"])[0] == []),
        ("提示：拼错的模式必须给出接近的真实名字（红要能照着改）",
         near_names("helmvals", fake)[:1] == ["helmvals"]),
        ("提示：毫无关系的模式也要给出候选而不是空话",
         len(near_names("qqqqq", fake)) >= 1),
        # ---- 项 12（b190）：Rust 门禁 workspace 采集面，正反两面 ----
        ("b190 正控：当前 GATES + CI 命令都带 workspace 覆盖标志 ⇒ 无缺口",
         workspace_scope_flags(GATES, _read_ci_lines()) == []),
        ("b190 反例：GATES fmt 缺 --all ⇒ 必须报缺口",
         any("run-gates fmt" in p for p in workspace_scope_flags(
             [("fmt", "", ["cargo", "fmt", "--check"], "cargo"),
              ("clippy", "", ["cargo", "clippy", "--workspace"], "cargo")], []))),
        ("b190 反例：GATES clippy 缺 --workspace ⇒ 必须报缺口",
         any("run-gates clippy" in p for p in workspace_scope_flags(
             [("fmt", "", ["cargo", "fmt", "--all"], "cargo"),
              ("clippy", "", ["cargo", "clippy", "--all-targets"], "cargo")], []))),
        ("b190 反例：CI fmt 行缺 --all ⇒ 必须报缺口",
         any("CI fmt" in p for p in workspace_scope_flags(
             GATES, ["  - name: Format", "    run: cargo fmt --check"]))),
        ("b190 反例：CI clippy 行缺 --workspace ⇒ 必须报缺口",
         any("CI clippy" in p for p in workspace_scope_flags(
             GATES, ["  - name: Clippy", "    run: cargo clippy --all-targets -- -D warnings"]))),
        # ---- b191：libtest 的 workspace 覆盖（正反两面，防 governance 单测再次逃出采集面）----
        ("b191 反例：GATES libtest 缺 --workspace ⇒ 必须报 libtest 缺口",
         any("libtest" in p for p in workspace_scope_flags(
             [("fmt", "", ["cargo", "fmt", "--all"], "cargo"),
              ("clippy", "", ["cargo", "clippy", "--workspace"], "cargo"),
              ("libtest", "", ["cargo", "test", "--lib"], "cargo")], []))),
        ("b191 反例：CI test 行缺 --workspace ⇒ 必须报 CI test 缺口",
         any("CI test" in p for p in workspace_scope_flags(
             GATES, ["  - name: Test", "    run: cargo test"]))),
        # ---- b315 G1：整体退出码 selftest 与 main 的接线锁（防"测死函数"假绿）----
        ("b315 G1 正控：main 汇总必须委托 overall_exit(results)",
         "return overall_exit(results)" in _main_code),
        ("b315 G1 反控：main 不得保留内联汇总表达式（与 overall_exit 脱钩）",
         "return EXIT_FAIL if (fails or unrun) else EXIT_PASS" not in _main_code),
    ]
    bad = [d for d, ok in checks if not ok]
    if bad:
        print("SYNTH_FAIL:")
        for d in bad:
            print(f"  · {d}")
        return EXIT_FAIL
    print(f"SYNTH_OK 门禁退出码分类、选择语义、清单结构不变式与环境归因 {len(checks)} 条双向"
          "（0/1/2 之外一律 fail，含 101/127/负信号；空结果与未命中的 --only 一律非零；"
          "自检不得顶掉本体、排序集合不得指向不存在的门禁；"
          "环境缺位只在**每条失败块都带标记且 panic 全在装载处**时才转 UNRUN，"
          "标记腿/站点腿/内容黑名单腿任一不成立都照常红；折算只在 fail 分支生效，且主循环"
          "确实调用了它）")
    return EXIT_PASS


# 读**运行库**（`stepby-axum/data/stepby.db`）的门禁：浏览器套件会往同一个库提交夹具，
# 与它们并行跑批时这两把的结论随相位漂移，失败输出里必须把这条口径一并打出来。
# `testdata`（b79）读运行库判"测试自己造出来的数据终态与清理盲区"，同样必须等浏览器套件停。
LIVE_DB_GATES = {"viewreach", "dbstate", "testdata", "endpcov", "operlog", "operlogprobe", "tzaudit"}

# 需要**在线服务 + 浏览器**的门禁（b85）：这两把的本体判据只有服务起着才跑得动。
# 它们退 2 时含义是"没跑"（预检/探活/launch 失败），不是"结论干净"——汇总已经按三态
# 把它记进 UNRUN 并使整体非零，这里额外打一行口径，免得有人照着 UNRUN 去改判据阈值。
BROWSER_GATES = {"actgate", "perfthrottle"}

# (名字, 工作目录, 命令, 需要的外部可执行文件)
# 命令里的 {py} 会被替换成"能 import yaml 的 python"，{node} 换成 node。
#
# 注意：JS 门禁一律指向**真实 JS 入口**（node_modules/<pkg>/...），不要写
# `node node_modules/.bin/vitest`——Windows 上 `.bin/vitest` 是 sh 垫片（还有同名的
# `.CMD`/`.ps1`），把它交给 node 会当 JS 解析并以 `_load`/`run_main_module` 栈报错，
# 看起来像"门禁红了"其实是调用方式错（b78 实测踩过）。
GATES: list[tuple[str, str, list[str], str | None]] = [
    # **电池自己的清单闸排在最前**（b151，⑨：口径闸先于内容闸——清单坏了时"本轮跑了几把"没有意义）。
    # 立案是实测：`run-gates.py --selftest` 此前在电池里**零条目**，而派发面又按 basename 跳过本体，
    # 于是 b150 写下的 ④ 两条断言从来没被执行过（一条参考集合包含被审对象自己的恒不成立、
    # 一条夹具喂的是恒真 carrier stub）。本批接上载体后立刻红 4 条，逐条按根修。
    ("gatesynth",   REPO, ["{py}", "scripts/run-gates.py", "--selftest"], "py"),
    # b190：根 manifest 同时是 [package]+[workspace]（members=governance/migration）。
    # 不带 --all/--workspace 时只检查根 crate，两个成员 crate 从未被门禁覆盖——
    # 实测 governance 藏着 2 个 --all-targets 错误。采集面必须覆盖整个 workspace。
    ("fmt",         AXUM, ["cargo", "fmt", "--all", "--", "--check"], "cargo"),
    ("clippy",      AXUM, ["cargo", "clippy", "-j", "4", "--workspace", "--all-targets", "--", "-D", "warnings"], "cargo"),
    # 后端文档门禁的**本地载体**（AGENTS《门禁全景》里那行"cargo doc 0 警告"）。
    # b70 把它写成 CI 步骤，可本根仓 `git remote -v` 为空 ⇒ 那条 CI 从未执行，于是这条门禁
    # 长期"写在文档里、没有任何生效路径"：b85 提交后复跑才发现 `shared_store/gc.rs` 里
    # 一个指向 `#[cfg(test)]` 用例的 intra-doc 链接（rustdoc 解析不到私有测试项）恒红，
    # 而台账与 AGENTS 还记着"cargo doc EXIT=0"（见 b85 台账 §19）。
    # RUSTDOCFLAGS 由 GATE_ENV 单独给，不污染其余 cargo 门禁。
    ("docgate",     AXUM, ["cargo", "doc", "--no-deps", "--document-private-items"], "cargo"),
    # b191：libtest 原为 `cargo test --lib`（只根 crate），漏掉 governance 成员 crate 的
    # 24 个单测（CI 的 `cargo test --workspace` 却覆盖）——本地门禁跑绿而 CI 抓到回归。
    # 补 --workspace 与 CI 对齐，三 crate 的 lib 测试一次全覆盖。
    ("libtest",     AXUM, ["cargo", "test", "-j", "4", "--workspace", "--lib"], "cargo"),
    ("migtest",     AXUM, ["cargo", "test", "-j", "4", "-p", "migration"], "cargo"),
    # b272：vitest 补 `--maxWorkers=4`。实测（本轮）：默认并发（=CPU 数）下 321 文件的
    # jsdom 环境构建把内存推到阈值，worker 会被 OOM 打死表现为"reading 'config'"；
    # 收敛到 4 个 worker 后全量稳定 2m30s 内跑完（3003 例）。
    ("vitest",      VUE,  ["{pwsh}", "-NoProfile", "-NonInteractive", "-Command",
               "Set-Location -LiteralPath '{cwd}'; $env:NO_COLOR='1'; & \"{node}\" node_modules/vitest/vitest.mjs run --reporter=dot --maxWorkers=4; exit $LASTEXITCODE"], "pwsh"),
    # b151：`vuetsc` 从"裸跑 vue-tsc"换成**活性 + 棘轮**双判的包装器。
    # 立项是本批实测的结构性失明：`src/types/global.d.ts`（脚本，非模块）里那句
    # `declare module 'vue' { … }` 是**环境模块声明**，整块顶替真实 vue 类型 ⇒
    # `ref()` / `Ref<T>` / pinia store 的 state 全是 any ⇒ 这把门禁自 Initial commit 起
    # 对 Vue 类型面一条都看不见（一直"绿"）。移除遮蔽后同一条命令实测报 **1885** 条，
    # 补四项注册面增强（GlobalDirectives / ComponentCustomProperties / GlobalComponents /
    # ComponentCustomProps，全部由"运行时注册了但类型层不知道"派生）后降到本轮断面。
    # 余量不能在本批清空，所以做成逐文件棘轮；而**棘轮必须先证明尺量得到东西**：
    # 失明时条数会暴跌到 0，"只许降"会把重新致盲读成改进（㉗/⑯(c) 的反面），
    # 因此跑批前写一枚已知必错的活性探针（vue 的 ref + pinia 的 store state 各一条），
    # 探针不亮 ⇒ EXIT=2 UNRUN 并写明最常见成因，不冒充"零错误通过"。
    ("vuetscsynth",  VUE, ["{node}", "scripts/check-vuetsc.mjs", "--selftest"], "node"),
    ("vuetsc",       VUE, ["{node}", "scripts/check-vuetsc.mjs"], "node"),
    ("eslint",      VUE,  ["{node}", "node_modules/eslint/bin/eslint.js", "."], "node"),
    # b192：本体自带 --selftest（:11 注释称"证明本守卫不是虚锁"），但此前只有本体条目，
    # 自检从未被电池执行（CI  carrier 因根仓无 remote 也从不生效）。补 synth 载体。
    ("mdtablesynth", REPO, ["{py}", "scripts/md_table_guard.py", "--selftest"], "py"),
    ("mdtable",     REPO, ["{py}", "scripts/md_table_guard.py"], "py"),
    # b234：md_table_guard 与 doc_heading_guard 的围栏状态机上移为共享单源 scripts/md_fence.py。
    # 单独跑它的合成夹具（混合 ``` / ~~~ 围栏、短闭合符、未闭合），防止共享单源自身漂移。
    ("fencesynth",   REPO, ["{py}", "scripts/md_fence.py", "--selftest"], "py"),
    # 章节编号唯一性（b83 新增）：同一份现行文档里 `§3.68` 出现两次，引用就无法确定指向——
    # 上线第一跑就抓回 6 处（RUN-RECIPE 的 3.6/3.7×2/3.8/3.50/3.68 与 deploy/README 的 3.4），
    # 其中 `main.mjs` 那句"分片跑法见 §3.7"指的其实是第二个 3.7（已重编号并按引用改掉）。
    ("headingsynth", REPO, ["{py}", "scripts/doc_heading_guard.py", "--selftest"], "py"),
    ("heading",      REPO, ["{py}", "scripts/doc_heading_guard.py"], "py"),
    # b149 新增（编号条目粘连）：`AGENTS.md` 里条目 69 的 (f) 段与条目 70 的标题挤在同一行，
    # 于是条目 70 既不是列表项、也不在任何按行首取数的判据视野里——与前言 ②「判据源缺失
    # 必须响亮失败」同族，只是这次坏的是**纪律本身**而不是脚本输入。第一版按 `N. **` 找行中
    # 命中，全树 3 处全是散文枚举（`1. …；4. **对照组**：…`），按 ⑯(c) 收紧到条目头真实形状。
    ("entrygluesynth", REPO, ["{py}", "scripts/doc_entry_glue_scan.py", "--selftest"], "py"),
    ("entryglue",      REPO, ["{py}", "scripts/doc_entry_glue_scan.py", "--gate"], "py"),
    # b149 新增（文档整篇重复）：本批在 node 里用 `String.prototype.replace(锚点, 新文本)` 往 AGENTS.md
    # 插入一段文本，替换串里 `$` 紧跟反引号被当成 **`$\``（= "匹配点之前的整段原文"）** 展开 ⇒ 文档前缀
    # 被注入多份、973 行变 3896 行。既有文档族对这一维的实测结论（用同一形状重建样本逐把跑，
    # 见台账 b149 §9）：mdtable **0 处**（只比同表列数）、heading **0 处**（`any_headings(损坏样本)=0`
    # ⇒ AGENTS.md 本就没有 `§x.y` 式标题，结构上打不中）、entryglue 只报样本自带的既有粘连；
    # 而 docnum **不是绿，是红在错方向**——它按 `re.search` 取第一个现行行，抽到的是被复制进来的
    # 旧断面（85 / 2078），提示语读起来像"文档忘了刷新"，照做就是把上一批的断面签回现行行（前言 ⑨）。
    # 所以这条判据排在 docnum **之前**：先命名"文档有第二份开头"，再谈数字对不对。
    ("dupsynth",       REPO, ["{py}", "scripts/doc_dup_guard.py", "--selftest"], "py"),
    ("dupdoc",         REPO, ["{py}", "scripts/doc_dup_guard.py", "--gate"], "py"),
    # b149 新增（Markdown 采集面单源）：`md_table_guard.default_targets` 原先是一份**枚举**清单
    # （5 份根文档 + `deploy/README.md` + `docs/optimization/*.md` = 127 份），而
    # `doc_entry_glue_scan` 另写了一份 walk + 名字黑名单（161 份）。两份的差集不是理论问题：
    # 34 个文件里 25 个是 `stepby-axum/docs/*.md` 这类真文档，枚举面一个都没扫过，
    # 扩面当天就抓回一处真缺陷（`service-spec.md:62` 未转义的 `|txn|` 把 2 列表格撑成 4 列）；
    # 反向 walk 面又把 gitignored 的取证件（`_scratch/AGENTS.orig.md`、`_tmp_*.md`）算进来，
    # 于是"判现行文档"的锁红在永远不会被提交的文件上（⑯(c)）。现收成一份派生面
    # = `walk ∖ gitignored ∖ 产物目录`，并按**所属仓**分别问 `git check-ignore`——
    # `stepby-axum`/`stepby-vue` 是 submodule，向 root 问它们里面的路径 git 直接 rc=128
    # （第一版探针还把那次 128 读成"未被忽略"，据此写下过一句错的"实测"，见台账 b149 §9.2）。
    # `mdsurfface` 那把是"单源"这件事自身的判据：三把消费者**实际取到**的集合必须逐文件相同
    # （注释里写"同源"不算，前言 ⑮），且差异比对 `face_diff` 由真判据与反脆弱腿共用一份。
    ("mdsurfsynth", REPO, ["{py}", "scripts/md_surface.py", "--selftest"], "py"),
    ("mdsurfface",  REPO, ["{py}", "scripts/md_surface.py", "--consistency"], "py"),
    # b156 新增（文档**差异**守卫，收 N-155-G / N-155-H）：立案事实是 b155 收口期两次 `Edit`
    # 以标题行结尾做锚点、`new_string` 没把标题带回去 ⇒ 吞掉 `### 6.6 悬挂提交审计` 与一段口径正文，
    # 而**文档族 29 把在那份缺标题的字节上全绿**——少一行不是多一行，`mdtable`／`heading`／`docnum`／
    # `dupdoc` 四维都不覆盖（逐把实测见台账 b155 §5.6 与本批 §4）。
    # 先量后写：四条"判语料"的候选形态全部被实测证伪（gap/连续 ⇒ 87 份里 82 份红；
    # 父号必须在 `##` 面里 ⇒ 几乎每份台账都违反；裸 `§N.k` 按本文标题面回查 ⇒ 现行文档 14 处 +
    # 历史台账 74 处误报；抄本与**任一**台账对账 ⇒ 50 处里 24 处找不到读数）。
    # 事故是"**本次写入**"的属性，不是"这份文档"的属性 ⇒ 判据输入只能取本轮相对 HEAD 的差异。
    # 因此本体（`docdelta`）也进电池：主跑批正好处在"文档写完、尚未提交"那一刻，正是事故存在的时刻；
    # 提交之后无对象可判 ⇒ **必须**返回 2（UNRUN）并写明需要的动作（前言 ⑳/⑥：没跑 ≠ 跑干净）。
    ("docdeltasynth", REPO, ["{py}", "scripts/doc_delta_guard.py", "--selftest"], "py"),
    ("docdelta",      REPO, ["{py}", "scripts/doc_delta_guard.py"], "py"),
    # b157 新增（指标 ↔ 文档覆盖对账）：立项是 AGENTS 前言 ⑮"写了没接线＝没写"在**可观测性**上的
    # 断面——一个 `# HELP stepby_*` 有注册点、`/metrics` 里渲染得出来，但没人说明"这个数怎么用眼睛读"，
    # 运维收到的症状就只是"有时候点不动"（b89 §16 那句话在文档面上的同形）。b156 之前这一族完全靠人工
    # 逐条补齐，因此**第一批就量出 27 族无人说明**（45 族里 60%）。
    # 方向取 A（代码里每个序列名必须在 `deploy/README.md` 出现）；方向 B（文档写了代码里不存在的名字）
    # **刻意不做**：本仓的 `stepby_` 前缀同时是 Docker 网络名（`stepby_prod_net`）、Nginx upstream 名
    # （`stepby_backend`）与数据卷名，判它需要先有一张"哪些 `stepby_` 不是指标"的豁免表，而那张表会
    # 吸收掉真信号（⑯(c)：前置条件不成立的判据是每轮产出噪声的负资产）。真要覆盖 B，正确动作是把指标
    # 名收成一份可枚举常量清单（代码侧单一事实源），属另批扩张。
    # 两侧都是纯静态检查；本体（`metricsdoc`）必须与自检（`metricsynth`）**两条都在册**（㉓/b89 的替换教训）。
    ("metricsynth", REPO, ["{py}", "scripts/metrics_doc_coverage.py", "--selftest"], "py"),
    ("metricsdoc",  REPO, ["{py}", "scripts/metrics_doc_coverage.py"], "py"),
    # b157 新增（prettier 合规面棘轮，`stepby-vue/src`）：立的案不是"有 46 个文件没格式化"，而是
    # **这个数字一直是手抄的**——AGENTS 记过"44 个"，本批实测 46，中间没有任何批次看见过它变，
    # 因为没有任何判据读它（72(a)：记下来的数漂的时候不报错）。更坏的是 `stepby-vue` 的 pre-commit
    # 钩子会对 staged 文件跑 `prettier --write`（㊲：钩子改写的不是工作树，是结论），所以"我跑过门禁
    # 的那棵树"与"仓库里落下的那棵树"之间可以差这 46 个文件而无人可证。
    # 方向取**棘轮**（只许降 + 基线外新增即红 + 成员换了而总数相同必须红）而不是一次性清扫：
    # 清完若没有锁就会涨回来，而"46 → 0"这一批要付的代价与它的收益不成比例（AGENTS ㉗ 的取向）。
    # 三条形状约束都由盘上实测给出，不是想到：① 解析器必须认**工具的每一种输出形状**——prettier 在
    # 非 tty 子进程里给 `[warn]` 上 ANSI 色，只认无色的第一版把真树的 46 读成 0（本批真实事故形状）；
    # ② 三个出口（退出码 / 解析集合 / `Code style issues found in N files` 那句汇总）必须互相咬合，
    # 且这道对账**同时挂在 `--gate` 与 `--update-baseline` 两条真实路径**上——落盘那次没跑对账，
    # 才把 46 签成了"零不合规"的承诺（⑩"基线必须与产生它的那一轮同批"的第三个断面）；
    # ③ 采集面按扩展名过滤并带下限（`MIN_TRACKED_FILES`），"扫不到文件"不得读成"全部合规"（⑥）。
    # 自检与本体**两条都在册**（㉓/b89 的替换教训）；本体不启浏览器、不读运行库，故两表均不登记。
    ("prettiersynth", REPO, ["{py}", "scripts/prettier_ratchet.py", "--selftest"], "py"),
    ("prettier",      REPO, ["{py}", "scripts/prettier_ratchet.py"], "py"),
    # 文档现行基线对账（§10 N-5）：AGENTS 现行行的数字必须与 current-baselines.json 一致；
    # 自检对每个捕获组做 +1 变异并删行验证"零捕获 ≠ PASS"。两条都是纯静态检查。
    ("docnumsynth", REPO, ["{py}", "scripts/doc_baseline_check.py", "--selftest"], "py"),
    ("docnum",      REPO, ["{py}", "scripts/doc_baseline_check.py", "--gate"], "py"),
    # ⚠ **b89 自曝并纠正的一处替换**：项 12 给这五把接 `--selftest` 时，我是**改写**了本体那一行
    # 而不是新增一行——于是电池只剩自检、五把本体（方言对账 / 库状态卫生 / 敏感档位 / 配置结构 /
    # Helm 值）一条都不跑，而整轮电池照常全绿（自检是真绿的）。这是前言 ⑮"写了没接线=没写"的
    # **反向形状**：接了自检、把本体挤掉，症状完全相同、方向更坏。现在两条并列，
    # `GATES` 的长度由 `--count` 给，任何一侧再被"替换"都会让条数从 80 掉到 75 并被 `docnum` 拦下。
    ("dialectsynth", REPO, ["{py}", "scripts/dialect_audit.py", "--selftest"], "py"),
    ("dialect",      REPO, ["{py}", "scripts/dialect_audit.py", "--gate"], "py"),
    # b83 补 `--gate`：此前只给 `--strict-docs`，于是 A 类（git HEAD 有、工作树无 = 纯损失面）
    # 与 B 类（代码级 import/readFile 悬挂）**在本地从不判**——实测有一轮"代码级悬挂 7 条"
    # 照样退出 0，标签还打印"不通过"（同一轮里标签与退出码分家，正是 ⑧ 那条）。
    # 加 --gate 后 A/B 都判；收口顺序因此是"先提交再跑全门禁"，未提交的删除会被判红，这是本意。
    ("recoversynth", REPO, ["{py}", "scripts/recovery_gap.py", "--selftest"], "py"),
    ("recover",     REPO, ["{py}", "scripts/recovery_gap.py", "--gate", "--strict-docs"], "py"),
    # b83 补判定旗标：`assertscan` 原先**不带任何旗标**，而本脚本的 plain 模式即使扫到
    # 恒真断言也返回 0（只打印）——于是"断言棘轮 0、只许降"这条只在文档里成立，
    # 本地载体是个纯打印（同 b75 给 `mdtable` 补 --gate、b79 ⑨"只打提示没有动作通道=没判"）。
    # `--strict` 判"有不可证伪断言即红"，`--baseline` 判"比上一轮快照涨了即红"（ kinds 全口径）。
    # b192：本体的 selftest 证明"恒真断言扫描器不是虚锁"——它坏掉的形态正是
    # "所有恒真断言漏报而本体照常绿"，而本体是全仓 e2e 断言质量总闸，必须常驻自检。
    ("assertscansynth", REPO, ["{py}", "scripts/e2e_assertion_scan.py", "--selftest"], "py"),
    ("assertscan",  REPO, ["{py}", "scripts/e2e_assertion_scan.py", "--strict",
                           "--baseline", "scripts/e2e-assertion-baseline.json"], "py"),
    # 占位能力位扫描（b84 项 B）：生产码里"名字自称能力位、值却是字面量"的假功能。
    # 立案原形是 `let is_password_expired = false;` + 注释"当前无密码过期策略"——
    # 接口字段在、文档声称已交付、前端备好分支，而**没有任何判据报红**（三重静默）。
    # 与 `assertscan` 同族但对象相反：那把判 e2e 的恒真断言，这把判生产码的恒假能力位。
    ("placeholder",   REPO, ["{py}", "scripts/placeholder_flag_scan.py", "--selftest"], "py"),
    ("placeholderbg", REPO, ["{py}", "scripts/placeholder_flag_scan.py", "--gate"], "py"),
    # 配置面双向对账（b84 项 C）：`src/config/settings.rs` 的结构体全集 ↔ `config/config.toml.example`。
    # 立案原形：`struct ScimConfig` 真实存在且被 `Settings.scim` 消费，而模板里**一个 `[scim]` 都没有**
    # ⇒ 能力在、文档不写、部署方无从发现（AGENTS 项目定位①"能力齐备 + 使用者自己配置"落空）；
    # 反向的"模板有、结构体无"是配了不生效的死键，最难查。既有判据只有若干逐键 spot-check 单测，
    # 那种判据看不见整段缺席也看不见拼错的键。
    # 三条判据 + 一段豁免表（`config-parity.allow.json`，逐轮对账、未命中即报撤销）。
    ("cfgparity",     REPO, ["{py}", "scripts/config_parity_scan.py", "--selftest"], "py"),
    ("cfgparitygate", REPO, ["{py}", "scripts/config_parity_scan.py", "--gate"], "py"),
    # 种子夹具双闸自检（b87）：`seed_diff.py` 的本体需要第二实例建纯种子库，跑批里没法自动执行，
    # 但它的**两道夹具闸**（b79 的"空库恒得零漂移"、b87 新增的"陈旧夹具报 4 处假漂移"）
    # 全靠合成用例才有效——没有载体就是"写了没接线=没写"，下一个人改 seed_diff 时这两道闸不会响。
    # 立案事实：b87 收口复跑拿到的正是陈旧夹具（121/124 条迁移、sys_user 无 pwd_update_time、
    # 还留着 b86 已退役的 sys.index.skinName），报出漂移 4 / 豁免 85；同一枚 exe 重建夹具后
    # 漂移 0 / 豁免 89 / PENDING 0。假漂移的坏处不是噪声，是**把人支使去把正确的生产码改回去**。
    ("seedsynth",     AXUM, ["{py}", "scripts/seed_diff.py", "--selftest"], "py"),
    # 旗标纪律扫描（b83）：判据脚本的"承诺"必须落到代码上——脚本头注释/文档里写了的旗标，
    # 代码里没有读点就是**假通道**；CONFIG 里写了却没人读就是**死字段**；
    # 同一文件两条 `--selftest` 派发则第二条永远走不到，改的人以为改了派发逻辑。
    # 这一族全部是"照常绿"的形态：跑批的人以为自己在用 `--domain=` 筛业务域，实际那条分支不存在。
    # 本批上线即抓回四处：`deep-e2e --domain=`（注册表只有 id→函数，从未实现）、
    # `main.mjs CONFIG.mergeOnly`（`--merge` 在文件顶部就 return 了，字段是死的）、
    # 两份审计脚本"文档写了 `--gate` 但代码从不读它"、`backend-log-audit` 里第二条不可达派发。
    # 判据口径（扫错方向等于误报一堆）：R1 只看**同一行同时含 `node` 与本文件 basename** 的调用
    # （否则 `runner.mjs` 里引用入口旗标的说明行会被算成它自己承诺了 6 条），
    # R1/R2 的读点集合一律**全树**反查（帮助模块 `includes('--range')` 是真读点）。
    # 自检 9 组双向含 S8（帮助模块引用入口旗标**不得**报）与 S7（[FATAL] 正控）；
    # 采集面下限 `MIN_FILES=20`——只扫到 3 个文件是遍历坏了，不得读成"没有漂移"。
    ("flagsynth",   REPO, ["{py}", "scripts/e2e_flag_discipline.py", "--selftest"], "py"),
    ("flagdisc",    REPO, ["{py}", "scripts/e2e_flag_discipline.py"], "py"),
    # 台账"N 项状态"对账（b83 / §10 取证族 E）：一句"某项未开工"是**可证伪的断言**，
    # 证伪材料就在更早（或同一份）台账里——`## … N-x：` 落地章节或 `| N-x | 收口 |` 行。
    # 上线即抓回 b82 §7.4/§15 的两处：八条里六条早已落地却被记成"未开工"，
    # 其中 N-14/N-20 的"收口"字样就在 b79 §10 同一张表里（同文件自相矛盾）。
    # 判据方向只朝一个：声明未开工 + 更早批次有证据 ⇒ 红；晚于本批的落地不算矛盾（那是排期）。
    ("nclaimsynth", REPO, ["{py}", "scripts/n_claim_check.py", "--selftest"], "py"),
    ("nclaim",      REPO, ["{py}", "scripts/n_claim_check.py"], "py"),
    # 手册"实测规模数字"与代码事实对账（b240）：AGENTS.md 的「X 个接线文件 / Y 条接线点」
    # 长期写着 18/23，而 b140/b147/b240 三次扩员后代码实为 21/28——下一个加闸的人会按错的
    # 规模去核对。判据两侧都从事实读（代码 registry 条目数/去重文件数 vs 手册自述），
    # 注释先剥再数（registry 注释里就引用着 `"HeavyEntry::X",` 字面量）。
    ("manualnumsynth", REPO, ["{py}", "scripts/doc_num_guard.py", "--selftest"], "py"),
    ("manualnum",      REPO, ["{py}", "scripts/doc_num_guard.py"], "py"),
    # 自述式登记号**有没有载体**（b150 新增，收 b149 那条"代码注释自述的登记没有载体"的
    # 可判那一半）：代码/判据/配方里写"按实登记 …"、"见台账 …"的那些编号，必须在台账里以
    # **登记形态**（加粗条目头 / 标题行 / 表格首格）出现过。上一批靠人工回查抓到三处注释指向
    # 同编号不同义；本批上线第一轮就抓回**本批自己刚写的一句**「见台账 + 一个不存在的编号」
    # ——那个编号在对应批次的台账里一个条目都没有（写这条纪律的注释自己也撞了一次，
    # 与 b89「写这条纪律的那句文档自己也撞了一次」同族，处置一律是改写法而不是加豁免）。
    # 只判存在，不判"同义"（那需要语义匹配，仍挂在上一批的待处置项上）；两侧不得同体：
    # 台账只当定义侧，若也进引用侧，一条假编号会被同一份文件自己满足（㉔ 那次的 `--all`
    # 假绿同族）。
    ("ncitesynth",  REPO, ["{py}", "scripts/n_ref_check.py", "--selftest"], "py"),
    ("ncite",       REPO, ["{py}", "scripts/n_ref_check.py", "--gate"], "py"),
    # 「本批后端 +N 条用例」这句话的取数器（b150 常驻化）：此前每批临时写一份一次性脚本，
    # 下一批重做一遍并且没人保证两侧同规则（㉙「一次性取证产物必然被重做，而重做会撞在空参考集上」）。
    # 本体要**两份 libtest 日志**，电池里没有稳定输入对 ⇒ 只常驻 --selftest（理由见 SELFTEST_ONLY）。
    ("libdiffsynth", REPO, ["{py}", "scripts/libtest_diff.py", "--selftest"], "py"),
    # 「陈旧判据红」到底是"只改了测试"还是"生产码变了"的定性尺（㉕ / b86 §11 / b140 §12.3 第三次重做）。
    # 本体要**重建前后两枚 exe**，电池里没有稳定的输入对（重建会把当前 exe 覆盖掉）⇒ 只常驻 --selftest。
    ("exediffsynth", REPO, ["{py}", "scripts/exe_diff_regions.py", "--selftest"], "py"),
    # main 全量轮的**逐功能**判据面对账尺（b150 常驻化，与 libdiffsynth 同一取向）：
    # 本体要**两份 main 全量日志**，电池里没有稳定输入对 ⇒ 只常驻 --selftest（理由见 SELFTEST_ONLY）。
    ("featurediffsynth", VUE, ["{node}", "tests/e2e/main-feature-diff.mjs", "--selftest"], "node"),
    # 判据脚本的控制台码页守卫（b83 / N-11 收口）：Windows 默认 GBK，忘切 UTF-8 的脚本会在
    # **第一条中文 print 上抛** ⇒ "门禁发现问题"退化成"门禁自己崩了"。
    # 这条锁自己第一轮就暴露了刀口太窄：仓里常见写法是 `for stream in (stdout, stderr):
    # stream.reconfigure(...)`，按 `sys.stdout.reconfigure(` 字面匹配会把七把已合规的判成违规。
    # 现在两种写法都认，并保留"一份含非 ASCII 的脚本都扫不到 ⇒ FATAL"这条反脆弱（S8）。
    ("pcdsynth",    REPO, ["{py}", "scripts/py_console_discipline.py", "--selftest"], "py"),
    ("pcdisc",      REPO, ["{py}", "scripts/py_console_discipline.py"], "py"),
    # 工作树行尾对账（b140）：三仓 `.gitattributes` 都写着 `* text=auto eol=lf`，但**策略没有
    # 任何载体** ⇒ 工作树可以漂成 CRLF 而 `git status` 一字不显（blob 一直是 LF，autocrlf 的
    # 清洗语义把差异抹平）。本批实测根仓 16 个文件这么漂着，其中 8 个是判据脚本本体；同批
    # `src/api/tool/gen.test.ts` 的跨行哨兵在 CRLF 工作树上永不成立 ⇒ 全量 vitest 一条假红。
    # 判据只问"工作树/索引是否等于**声明的**行尾"，豁免通道就是 .gitattributes 自己
    # （`*.bat text eol=crlf`），不建第二张表——同一件事写两份必然漂。
    ("eolsynth",    REPO, ["{py}", "scripts/eol_discipline.py", "--selftest"], "py"),
    ("eolcheck",    REPO, ["{py}", "scripts/eol_discipline.py"], "py"),
    # 悬挂提交审计（b87）：b86 §12 那次"13 枚不可达备份有没有落下内容"是**一次人工分层取证**，
    # 没有可复跑的载体 ⇒ 下一批要回答"有没有新悬挂"只能把同一套人工动作再做一遍。
    # 本脚本只判集合差（新增一枚必须重做回查），可达性一律 --branches --tags（用 --all 会把
    # refs/stash 算进参考集合 = 被测对象自己证明自己着落，b86 实测的假绿成因），全程只读。
    ("dangsynth",   REPO, ["{py}", "scripts/dangling_audit.py", "--selftest"], "py"),
    ("dangaudit",   REPO, ["{py}", "scripts/dangling_audit.py"], "py"),
    # 动作清单的覆盖判据自检（批七十九 R-30a）：纯函数、不启浏览器，
    # 因此可以进常驻门禁——它钉的是"归一消除了假盲区"且"没把没测过的洗成测过"，
    # 一旦有人把 coverageKeys 改宽（例如拆成裸词匹配），这里当场红。
    ("actsynth",    VUE,  ["{node}", "tests/e2e/action-inventory.mjs", "--selftest"], "node"),
    # 动作清单棘轮**本体**（b85 接线）。此前 `--gate` 只在收口时靠人手动敲，run-gates 里零条目
    # ⇒ "覆盖率只许升"这条只存在于文档（同 b83 给 `assertscan` 补判定旗标那一族：判据写在代码里、
    # 没有载体执行 = 没判）。前置由脚本自己证：`:8080` 未起时产物预检失败 ⇒ EXIT=2（UNRUN），
    # 不会被读成"覆盖率没退步"。整轮约 3 分钟（b79 实测 09:24:19→09:27:02）。
    ("actgate",     VUE,  ["{node}", "tests/e2e/action-inventory.mjs", "--gate"], "node"),
    # 弱网/弱设备首屏回归（b85 接线）。它读的是与 `check-perf-budget.mjs` 同一份
    # `perf-budget.json`，但比的是 **runtime 段**（build 段那条只有子仓 CI 有载体，而根仓
    # `ci.yml` 从未在任何平台执行过）。本脚本此前在 run-gates 与两份 CI 里**零条目**，
    # `npm run perf:throttle` 也无人调用 ⇒ 越限判红写在代码里却从不执行。
    # 同批修掉它自己的两处口径缺陷：① 预算坏/服务未起/浏览器起不来一律抛栈退 1（说成"越限"），
    # 现按三态退 2；② `fcp === null` 原先判**通过**（`lcp === null` 判失败），属"取不到数被读成
    # 没有退步"（AGENTS 前言 ⑤），现两档一律判不达标并写明"未测得"。
    # 自检 25 条双向（不读预算文件、不连网络、不加载 playwright，故可常驻）；变异证伪三组：
    # 把 FCP 未测得改回放行 ⇒ ⑬/⑬b 红；把 CDP 限速写成 `400 * 1024`（漏除 8，慢网变快网）⇒ ⑰/⑱ 红；
    # 把 `budgetIssues` 写成恒报 ⇒ 两条正控 ①/㉓ 红。
    ("perfthrottlesynth", VUE, ["{node}", "tests/e2e/perf-throttle-check.mjs", "--selftest"], "node"),
    ("perfthrottle", VUE, ["{node}", "tests/e2e/perf-throttle-check.mjs"], "node"),
    # 构建产物体积预算（b120）：分包恢复后"首屏"与"全部 chunk 之和"是两个量 ——
    # 旧口径把单 bundle 的 1800KB 同时当首屏与总量，分包后那条数字既拦不住首屏膨胀、
    # 又会因懒加载 chunk 的必然增长误报。现由 index.html 的入口+静态依赖图实测首屏
    # （initial JS/CSS 两栏），单 chunk 与总量各自成栏；判据本体读 dist/，缺产物或
    # index.html 引用了不存在的文件一律 EXIT=2（"没测到"不得读成"没超限"）。
    # 自检 14 组双向（含每栏"只有它红"的排他断言与预算充足的正控）。
    ("perfbudgetsynth", VUE, ["{node}", "scripts/check-perf-budget.mjs", "--selftest"], "node"),
    ("perfbudget", VUE, ["{node}", "scripts/check-perf-budget.mjs"], "node"),
    # 后端日志判据（b81）：WARN/ERROR 从"人工 grep"升级为"逐条登记 + 未登记即红"。
    # 日志路径由 `STEPBY_BACKEND_LOG` 显式给（与 start-backend.mjs 同源）；未给/文件不存在 ⇒
    # EXIT=2（UNRUN），不得读一份别的轮次日志冒充本轮。判据本身带 13 条双向自检。
    ("backendlogsynth", VUE, ["{node}", "tests/e2e/backend-log-audit.mjs", "--selftest"], "node"),
    ("backendlog",  VUE,  ["{node}", "tests/e2e/backend-log-audit.mjs", "--gate"], "node"),
    # 失败写操作审计（b81）：读 `sys_oper_log.status='1'`，窗口内每条失败都必须对上
    # `oper-log-allowlist.json` 里一条带理由的**期望失败**负路径；未登记 ⇒ EXIT=1。
    # 窗口由 `STEPBY_OPER_SINCE`（UTC，与 oper_time 同口径）显式给，未给 ⇒ EXIT=2（UNRUN）——
    # 不得退化成"不设限"，否则读到上一轮的失败行。读运行库 ⇒ 归入 LIVE_DB_GATES。
    ("operlogsynth", VUE, ["{node}", "tests/e2e/oper-log-audit.mjs", "--selftest"], "node"),
    ("operlog",     VUE,  ["{node}", "tests/e2e/oper-log-audit.mjs", "--gate"], "node"),
    # 操作日志审计口径（b437）：模块归类（104 个写端点曾全落「其他」）+ 业务类型分档
    # （5~9 曾全折进 other；`POST /recycle/purge` 曾记成「新增」）+ 导出列可读性。
    # 三条都只能真机取证：后端兜底分支让"模块列没区分度"恒成功，任何单测都不会红。
    # 用与 `operlog` 同一套凭据（STEPBY_TEST_USER/PASS），缺凭据 ⇒ EXIT=2（UNRUN）。
    ("operlogprobe", VUE, ["{node}", "tests/e2e/operlog-audit-probe.mjs"], "node"),
    # deep-e2e「判据确定性对账」工具的自证（b79 接线）。本批把"同产物两轮全量的逐条 verdict
    # 差集"从一次性 bash 沉淀成工具：两轮 1210 条里唯一翻转的那条就是骨架屏软断言
    # （判据与竞态耦合，已改成用 route 按住响应**构造**加载态，见 RUN-RECIPE §3.60.7）。
    # 工具自身的三条解析前提都是实测逼出来的（detail 可整体缺失 / 竖线只属于凭证 /
    # 内部键用 NUL 分隔），故配 5 类合成用例双向 + 3 条反证。变异证伪实测：
    # 把名字正则换回 `[^|]*`、把无凭证行跳过、把 dups 从判据里摘掉——三种变异本条都转红。
    # 本门禁只跑 --selftest（不需要日志输入）；真正的两轮对账在收口期手工喂两份全量日志。
    ("verdictsynth", VUE, ["{node}", "tests/e2e/deep-verdict-diff.mjs", "--selftest"], "node"),
    # SKIP 棘轮比较式自检（b79）：`--update-skip-baseline` 原先**无条件**回写基线，
    # 一轮"SKIP 变多"的跑批执行收紧就会把天花板抬高，而 `--gate` 下次读的正是被放松的值。
    # 同批修掉的另两个收紧入口（action-inventory / collect-warnings）的比较式自检在各自文件里，
    # 那两个脚本 import 即执行（且 collect-warnings 走 test-config 要凭据），不能被这里引用：
    # `collect-warnings --selftest` 因此挂在 INTERACT 跑批配方的第一条（RUN-RECIPE），不塞进本清单。
    ("skiprsynth",  VUE,  ["{node}", "tests/e2e/skip-ratchet-selftest.mjs"], "node"),
    # 页面确定态 + 落定轮询自检（b74 立，**b150 才接上本地载体**）。
    # 立项自曝：这条自检此前**只有 ci.yml 一步**，而根仓 `git remote -v` 为空 ⇒ 那个 job 从未执行；
    # AGENTS 常驻扫描器行却写着"页状态判据自检 SYNTH_OK"——写了没接线=没写（前言 ⑮），
    # 而 `manifest_gaps()` 只看"出现在 GATES 里的脚本"，从未出现的整条看不见（㊳ 的反面）。
    # b150 把 `pollToSettle`（落定轮询的唯一实现，main F101 与 deep M21 共用）也放进了
    # `page-state.mjs`，于是这条载体同时钉住"两套件不得把落判据改回手写循环"（接线反查 + 2 条反证）。
    ("pagestatesynth", VUE, ["{node}", "tests/e2e/page-state-selftest.mjs"], "node"),
    # 写端点**触达覆盖**判据的自检（b79）。真正的对账要读 `deep-e2e` 全量轮的 reqstats 数据集，
    # 所以本清单只跑 `--selftest`（双向条数由脚本自己打印，本注释不抄数——抄一次就漂一次），
    # 含"路由源损坏 / 非全量数据集 / 零写请求数据集 必须响亮失败"四类反脆弱用例 + 正控条数；
    # 两轮全量收口时再手动跑 `--gate`。
    # 为什么判据取运行期出网路径而不是静态 grep 套件源码：静态法答不了"这一轮到底有没有真出网"，
    # 两种误差都会犯——UI 触发的端点源码里没有路径字面量（假报未覆盖）；而 87.14 里
    # `/monitor/slow-sql/clear` 是**断言"取消后 DELETE 必须 0 次"**才出现的字符串（假报已覆盖）。
    # b79 收口第三轮在这条上又叠了三把闸，各对应一种"比红更糟"的静默形态：
    # ① `assertComparableBaseline`——旧**单源**基线喂给新**两源**判据时 `--gate` 曾静默通过
    #    （拿更低的数字当"覆盖变好"，实际是换了判据）⇒ 现在缺 `sources`/`window`/`full` 一律 EXIT=2，
    #    迁移显式走 `--migrate-baseline` 并把旧值写进 `migratedFrom`；
    # ② `coverageRegressions` 做成**集合式**（新增未触达条目必点名），只看总数会放过"补一条又漏一条"；
    # ③ **未触达理由登记表** `endpoint-coverage-reasons.json`：未登记或 `why` 只有空白 ⇒ 红，
    #    `kind` 表外值 ⇒ 红，"这轮打过了"⇒ 只 ℹ（把好消息报成红灯的判据，下一轮就没人登记），
    #    `kind=todo` 单独计数每轮打印。此前"为什么不补"只写在台账分类表里 ⇒ 新添一条未触达、
    #    只要总数还在降就照样绿（"理由写在文档里不是判据"，同"写了没接线=没写"）。
    #    登记表缺失/JSON 坏 ⇒ `loadReasons()` 抛错，"没登记"与"表坏了"必须可区分。
    ("endpcovsynth", VUE, ["{node}", "tests/e2e/endpoint-coverage.mjs", "--selftest"], "node"),
    # 出站请求**每导航均值**棘轮的自检（b79）：runner 每轮就在落 `deep-e2e-reqstats.json`，
    # 但 count 维度此前**采了不判**——某页改成每次渲染都全量拉列表，套件照样全绿。
    # 13 组双向：聚合与密度口径（求和 / 分母 / 峰值归属 / 最密动作 / `navs=0` 不得为 Infinity）；
    # 五类响亮失败（非 full、缺窗口、空 rows、**行里不带 navs**、坏基线）；容差正反；
    # **"页数变多而密度不变"不得报**（这条是换口径要买到的东西，也是它自己的回归锁）；
    # 新键与"基线记 0"双向；基线非数值 fail-closed；畸形行忽略但不得把整份判空；基线形状闸（1 正控 + 9 坏输入）；
    # **新键登记通道双向**（⑬）：`--accept-new-key=` 吸收过的键不得再报，未登记的新键照旧报——
    # 没有登记通道的纯密度棘轮会把自己锁死（正常加一个接口就永久红，唯一出路变成放宽阈值=换判据）。
    # 变异证伪实测（五组各自转红，还原后 `SYNTH_OK … 13 组双向`）：摘掉 `noNavs` 闸 ⇒ ⑤ 红；
    # 分母去掉 `max(1, …)` ⇒ ① 红（Infinity）；去掉 `metric` 口径闸 ⇒ ⑫ 红；
    # 把比较式从 `cur.density` 改回 `cur.total` ⇒ ⑥⑧ 同时红；
    # 把 `filterAccepted` 写死成"永远返回空集" ⇒ ⑬ 三条同时红（含两条正控，故不是只测拒绝面）。
    ("stormsynth",   VUE, ["{node}", "tests/e2e/request-storm.mjs", "--selftest"], "node"),
    # 前端**产物新鲜度**闸的自检（b82）：立项原因是实测踩到 `:8080` 内嵌服务的 `frontend-dist/`
    # 是 06:37 的构建，而 `src/views/monitor/job/index.vue`、`src/views/system/user/index.vue`
    # 在 **07:27** 才提交——一整套 UI 用例跑在上一轮产物上，台账却记成"本批改动已验证"。
    # 后端早有同族判据（`start-backend.mjs` 比对 :8080 镜像路径，AGENTS《测试门禁全景》①），
    # 前端这一侧此前**没有任何判据**把"src 改了"与"产物重建了"连起来。
    # 8 组双向：干净树正控（不得一律报）/ 陈旧文件点名 / 单测与生成类型**不计入**（否则每次
    # 跑 vitest 都被迫重构建，判据会沦为噪声）/ 产物缺失响亮失败 / 采集面下限（只扫到 3 个
    # 文件=遍历坏了，不得当成"没有改动"）/ 入口 chunk 解析 / **服务即产物**字节对账双向 /
    # 总闸拦陈旧。本体接线在 deep-e2e.mjs、main.mjs、a11y-full.mjs、action-inventory.mjs 的
    # 启动预检里（任何浏览器级验证之前），失败 EXIT=2。
    # 变异证伪实测：把 `job/index.vue` 的 mtime 推到产物之后 ⇒ `[FATAL] 产物陈旧…首推 src\views\monitor\job\index.vue`
    # 且 EXIT=2；还原 ⇒ EXIT=0（两向都由人工核过，不是只测拒绝面）。
    ("freshsynth",   VUE, ["{node}", "tests/e2e/build-freshness.mjs", "--selftest"], "node"),
    # b89 项 15：环境性网络中断的分类器（`net::ERR_NETWORK_IO_SUSPENDED` 一类）。
    # 立的案是 b89 权威轮那条 15720 个错误的 ❌——同一模块隔离复跑 13✅/❌0，红的不是产品。
    # 这一把不判业务，判的是**"本轮不作数"这条通道本身有没有洞**：把三族里的任何一族写成
    # 永远不匹配，下一轮真断网就会被读成"产品缺陷"，然后有人去改代码。
    ("envabortsynth", VUE, ["{node}", "tests/e2e/e2e-env-abort.mjs", "--selftest"], "node"),
    # 脱离启动器自身的自检（b82）：这条锁的是**证据通道**，不是业务判据——立项原因是它自己的采集面坏了
    # 而无人知晓：`supervise` 把 `fs.openSync` 的文件句柄直接当子进程 stdio，MSYS sh 写这种句柄
    # **不报错也写不进去**，于是六段主套件的 `SEG … EXIT=` 凭证一条没落盘，`.exit` 还因为
    # 载荷最后一条 `echo` 写失败而记成 **1**（1263 断言 / ❌0 明明全在）。
    # 12 条双向：pipe 采集（shell 单独 / shell+node 混合 / stderr 同池）、退出码忠实（7 原样、
    # 命令不存在=127）、三条 fail-closed 输入（日志已存在 / 缺 `--` / PID 坏），
    # 外加 `.exit` 非数字 ⇒ 3（"取不到分类"不得读成 0）与一条 `--wait` 正控。
    # 变异证伪实测（还原后 `SYNTH_OK run-detached 12 条双向`）：摘 stdout 落盘 ⇒ ①② 红；
    # 摘 stderr 落盘 ⇒ ④ 红；退出码恒 0 ⇒ ③ 红；换回旧的 fd 直传形态 ⇒ ①①b②③④ 五条同时红，
    # 红出来的形态与 b82 那一轮完全一致（正文空 + `.exit` 没落盘 ⇒ --wait 给 3）。
    ("rdsynth",      VUE, ["{node}", "tests/e2e/run-detached.mjs", "--selftest"], "node"),
    # 方言占位符锁（b83）。根因是一条**写在注释里的库行为**："sea-orm 负责 PG 端 `$n` 转译"
    # ——实测 sea-orm 2.0.4 只在 `Display`（调试打印）里 `inject_parameters`，执行路径把 SQL
    # 原样交给 sqlx；PG 侧 `PREPARE … = ?` 直接 syntax error（本机 postgres:17-alpine 取证，
    # 与 deploy 交付同镜像）。那条注释是 LocalStore 31 条 + 生产码 10 条裸 SQL 的写法来源，
    # 后果是 cache.mode=local + PostgreSQL 部署下整块读写不可用（不是"报错难看"）。
    # 修法：`common::sql_dialect::stmt` 单一事实源 + 三档实测（live_db_smoke 现同时钉
    # "`?` 在 PG 必失败"这条对照，防止判据建立的前提哪天自己变了还全绿）。
    # 自检 7 组双向：S1/S2/S3 三种声明各一条、无占位符与 Rust `?` 误报控制组、
    # cfg(test) 截断与"注释里的 #[cfg(test)] 不得当刀"两条刀口控制组。
    ("pgsynth",      REPO, ["{py}", "scripts/pg_placeholder_scan.py", "--selftest"], "py"),
    ("pgscan",       REPO, ["{py}", "scripts/pg_placeholder_scan.py"], "py"),
    # 时间戳时区口径逐列实测（b83 / N-16 结案）。根因是裸 SQL 把时间交给数据库时钟：
    # SQLite 落 UTC、MySQL/PG 落会话时区（compose 给 PG 设 TZ=Asia/Shanghai，实测差 8 小时）。
    # 代码侧已统一走 `now_naive()`，这把锁回答"库里到底哪一列是什么口径"并钉住退步方向：
    # 基线里 utc/unknown 的列变成 local ⇒ 红。本机分离度不足 3h 时 EXIT=2（UNRUN），
    # 因为"看不出差别"与"确实全是 UTC"是两回事。读运行库 ⇒ 归入 LIVE_DB_GATES。
    ("tzsynth",      REPO, ["{py}", "scripts/tz_column_audit.py", "--selftest"], "py"),
    ("tzaudit",      REPO, ["{py}", "scripts/tz_column_audit.py", "--gate"], "py"),
    # 测试数据态审计的自检（b79）：全部在临时 SQLite 夹具上跑（零外部依赖、不碰运行库），条数由脚本打印。
    # 它钉的形状：清理谓词表与"库里真实存在的命名族"必须双向对账（b78 实测过失效形状——
    # 清理写 `'e2e75-%'`、用例产出 `'e2e75b-doc-…'`，两边手抄各自看着对，残留每轮 +1 却没人报）；
    # 覆盖判定是**集合式**（谓词原文当 CASE WHEN 列一次查出），逐行取样版会被变异证伪打回；
    # 扫描失败 / 扫描截断 / 缺表 / 候选面过小 一律算发现，不得静默当 0。
    # 真正的运行库审计是下面那条 `testdata`（要读运行库 ⇒ 必须排在浏览器套件停止之后）。
    ("testdatasynth", VUE, ["{node}", "tests/e2e/test-data-audit.mjs", "--selftest"], "node"),
    # 点击落地取证判据的自检（b83 · N-8 机制级）。这条锁的是**又一处证据通道**：
    # 两套件里约 200 处 `click(...).catch(() => {})`，每一次吞掉的正是"这次点击落没落地"，
    # 而后续断言常读请求条数/状态未变 ⇒ "按钮失灵"与"闸门生效"两种相反状态能同时判绿
    # （AGENTS 前端归一规范 §3.③ 立的正是这一族）。此前只有禁 `force: true` 的**写法**约束。
    # 现在补丁打在 `_Frame.prototype`（实测 Locator 的点击族全部经它落地，且只此一处——
    # 两处同打会每条记两遍，`check()` 嵌 `click()` 再翻一倍）+ `_ElementHandle.prototype`
    # （实测 handle.click 不经过 Frame，必须单独补），记录后原样 rethrow，现有站点一行不动。
    # 双向用例里最要紧的是三条反脆弱：探针没过/instrumented=false/采集截断
    # 三种"通道自己坏了"的形状必须判 **UNRUN** 而不是"零失败"（数据集里这两种形状逐字节同形）；
    # 另有一条"允许表只差 method 不得匹配"的对照组，防把条目写成一条通配把所有形状吃掉。
    # 条数由脚本自打（含 2 条"登记通道真的收得进条目"的活性对账），文档不抄数。
    # 变异证伪实测（三次各自转红，还原后 `diff -q` 逐字节一致）：
    # 摘探针闸 ⇒ ⑤ 红；摘 method 精确匹配 ⇒ ⑭ 红；把"被救回"也算未救回 ⇒ ④ 红。
    ("clicksynth",   VUE, ["{node}", "tests/e2e/click-failure-audit.mjs", "--selftest"], "node"),
    # 主套件分片口径派生（b84）。立案实证是 b83 自己：六段跑批把第 5 段手抄成
    # `--feature=97-116,118-120`，而 F117 早在 b73 就真实注册 ⇒ 该族 9 条判据**一轮没跑**、
    # 每段照样报绿。配方 §3.57.3 为它立过案，但补救是一段 `node -e` 手工命令——手工命令等于没判据。
    # `plansynth` 跑合成双向（空洞/重复/条数不吻合/采集面下限/找不到注册表头/数组区外同形状文本
    # 不得进集合）+ 一条真实文件正控；`plan` 跑主套件自己的 `--plan` 入口（免凭据、不启浏览器），
    # 这条本体存在的意义是"入口旗标真的接在线路上"——写了没接线=没写。
    ("plansynth",   VUE, ["{node}", "tests/e2e/e2e/run/plan.mjs", "--selftest"], "node"),
    ("plan",        VUE, ["{node}", "tests/e2e/main.mjs", "--plan"], "node"),
    ("viewreach",   REPO, ["{py}", "scripts/view_reachability_scan.py", "--strict"], "py"),
    # 视图可达性**自证**（b79 接线）：这条此前只存在于 AGENTS 的文字里、没有任何载体执行，
    # 属"写了没接线=没写"。它钉的是两条判据真的会红（孤儿视图 / 活菜单断链 component）
    # **且**软删菜单不得进分母——b79 实测把 SQL 里的 `del_flag='0'` 过滤删掉后本条转红，
    # 还原后 SYNTH_OK，所以这条锁不是虚锁。
    ("viewsynth",   REPO, ["{py}", "scripts/view_reachability_selftest.py"], "py"),
    ("dbsynth",     REPO, ["{py}", "scripts/db_state_audit.py", "--selftest"], "py"),
    # 本体（b74 轮 26 起在电池里；上面那条是 b89 项 12 新接的自检，**不是替代**，见本文件
    # `dialectsynth` 处那条自曝）。读库 ⇒ 已登记在 LIVE_DB_GATES，必须排在浏览器套件停止之后。
    ("dbstate",     REPO, ["{py}", "scripts/db_state_audit.py"], "py"),
    # 测试数据态审计（b79）：清理盲区（谓词表来自 residue-cleanup.mjs 的 RESIDUE_STEPS，不手抄）
    # + 软删残留 / 跨表孤儿 / 状态枚举越界 / 未来时间。与 dbstate 不重叠：那条查业务数据卫生与
    # 防篡改锚点，这条查**跑批自己写出来的**那部分。读库 ⇒ 归入 LIVE_DB_GATES。
    # **时序前置由工具自己证**（§10 N-14 收口）：距最近一条 `sys_oper_log` 写入不足 2 分钟 ⇒
    # 打印"以上发现不作数"并 EXIT=2（UNRUN）。所以这条红与这条 UNRUN 含义不同：红=数据真有洞，
    # UNRUN=没人在写库这件事证明不了。报告照常打印，证据不藏，只是不许当结论。
    ("testdata",    VUE, ["{node}", "tests/e2e/test-data-audit.mjs"], "node"),
    # 写端点**触达覆盖**棘轮（b79 收口第二轮接线）。窗口不再由人抄：runner 把本轮起止按
    # `sys_oper_log.oper_time` 的 UTC 口径写进 `deep-e2e-reqstats.json`，本条自己取
    # （人抄窗口踩过一次：本地 UTC+8 上把本地时间当 UTC 传，窗口内一行都没有 ⇒ 误读成"覆盖退化"）。
    # 前置=刚跑过一轮 deep-e2e **全量**：没有全量数据集时本条退出 2（"没跑"与"跑了且干净"必须可区分，
    # 与 §7.19 的 `full` 标记、`tenant-audit.incremental.*` 同口径）。读库 ⇒ 归入 LIVE_DB_GATES。
    # **本体会查登记表**：未触达 ∖ 已签名 ⇒ EXIT=1 并点名缺哪几条（`--update-baseline` 同样拦，
    # 否则"先落基线再补理由"永远排不到）。口径闸排在登记表闸**之前**（§7.26 实测：写反时漏 `--operlog`
    # 会把 25 条"服务端已证明打过"的端点报成"没登记理由"，诱导人去签与事实相反的理由）。
    # 窗口的唯一来源是**数据集自证字段**（那一轮 deep-e2e 全量轮的起止），所以主套件之后写库不会改变
    # 未触达集合（实测写库期间三次 `136/136`、EXIT=0）；需要重生成登记表的时机只有"换一轮新的全量轮"。
    ("endpcov",     VUE, ["{node}", "tests/e2e/endpoint-coverage.mjs", "--gate", "--operlog"], "node"),
    # 出站请求**每导航均值**棘轮（b79）：同一份 reqstats 数据集的**另一个轴**——上面那条判
    # "出没出没"，这条判"每页出几次"。不读运行库，所以不进 LIVE_DB_GATES；前置与 `endpcov` 同一条：
    # 必须有刚跑完的 deep-e2e **全量**数据集（带 window 与 navs），否则退出 2 → 汇总 UNRUN。
    # 为什么判密度而不是总次数（§10 N-13）：总次数同时由"本轮访问了几页"与"机器快慢（轮询类
    # 端点与墙钟时长成正比）"驱动，任何绝对阈值或总数相对增幅都是**与环境耦合**的判据；
    # 换成 `次数 / max(1, 导航数)` 后页数那一半被除掉，容差 25% 只兜住轮询那一半的抖动。
    ("storm",       VUE, ["{node}", "tests/e2e/request-storm.mjs", "--gate"], "node"),
    # 点击落地失败判据本体（b83；自检见上面的 `clicksynth`）。输入是两套件各自落盘的
    # `deep-e2e-clickfails.json` + `main-clickfails.json`（**两路并集**，同 §测试门禁 ⑦ 那条纪律：
    # 主套件天天点的入口 deep-e2e 不点，反之亦然，只并一路就会把另一路的正常点击记成缺口）。
    # 零容忍只判"**未被后续同键成功救回**"那一桶：`realClick()` 的既定流程就是"普通点击失败 →
    # 收引导遮罩 → 再点一次"，第一次失败是设计内且交互最终发生了，把它判红会造出每轮必红
    # 于是被当噪声的判据（同 b79 对软删残留的定性）。没被救回的那一桶才是"点了但没落地、
    # 而断言照样绿"，每条形状必须逐条带 why 登记。
    # 前置=刚跑过两套件的全量轮：数据集缺失/分段轮/通道探针没过，一律 EXIT=2 判 UNRUN，
    # 不得读成"没有失败"。
    ("clickfail",    VUE, ["{node}", "tests/e2e/click-failure-audit.mjs", "--gate"], "node"),
    # console 状态码豁免表（b88 项 N-4）。自检不依赖数据集，装载闸 + 判定夹具双向 27 条；
    # 本体读 deep-e2e 全量轮落盘的 `deep-e2e-console-exemptions.json`，判四件事：
    # 表里有条目本轮零命中（豁免写了却没人用 = 结构性死角，与"没有噪声"同形）、
    # 命中账出现表外 id（数据集与表不是同一批）、ownUrl 主通道零使用而兜底在用
    # （b87 写的"兜底不得变成主通道"当时没有数据能证明，这条把它变成判据）、
    # 条目命中合计 < 被放行消息数（账不平 = 采集面自失效）。
    # 数据集缺失/分段轮/模块没跑全/窗口反向一律 EXIT=2（UNRUN），不读成"通过"。不读库 ⇒ 不进 LIVE_DB_GATES。
    ("consolesynth", VUE, ["{node}", "tests/e2e/console-allowlist-audit.mjs", "--selftest"], "node"),
    ("consolexempt", VUE, ["{node}", "tests/e2e/console-allowlist-audit.mjs", "--gate"], "node"),
    ("senitsynth",  REPO, ["{py}", "scripts/sensitive_route_audit.py", "--selftest"], "py"),
    # 本体（b89 自曝纠正：接自检时曾把这一行**替换**掉，于是敏感档位的三条形状锁整轮不跑）。
    ("sensit",      REPO, ["{py}", "scripts/sensitive_route_audit.py"], "py"),
    # b426：OpenAPI 文档出口（docs.rs 的 #[openapi(paths(...))]）× utoipa 声明 × 运行路由表
    # 三段链对账。立项是 `DELETE /monitor/cache/clearCacheAll` 已从路由移除、权限映射同删，
    # 但 handler + #[utoipa::path] + docs.rs 引用三处全留着 ⇒ 文档持续声明一个必 404 的端点，
    # 而函数注释写着"已改为返回 403"（路由 404 / 注释 403 / 文档可达，三方互不一致）。
    # 自检 9 组双向（含"夹注释的 .route() 必须被采到"与"方法变量回溯"两条采集面形态）。
    ("openapisynth", REPO, ["{py}", "scripts/openapi_route_audit.py", "--selftest"], "py"),
    ("openapiaudit", REPO, ["{py}", "scripts/openapi_route_audit.py"], "py"),
    # b426：前端 v-hasPermi/checkPermi 的权限键 × 后端发放点（sys_menu 种子 / PERM_ROUTE_TABLE
    # / pub const）。立项是「我的会话 / 我的登录」页签引用 `monitor:session:list` /
    # `monitor:mylogin:list`，而这两个键随 m20260802_000003 合并菜单被删除 ⇒ 除超管外恒 false
    # ⇒ 后端两个仅登录端点永久不可见（能力做了、入口没有）。自检 8 组，含"已撤销清单命中"
    # 与"清单活性"（登记但源码里已消失 ⇒ 提示移除，防清单腐化成永久豁免）。
    ("permsynth",   REPO, ["{py}", "scripts/perm_key_audit.py", "--selftest"], "py"),
    ("permaudit",   REPO, ["{py}", "scripts/perm_key_audit.py"], "py"),
    # b89 项 13：Rust 侧**采集面**（哪些文件算生产码）与**行级刀口**（文件内哪几行算生产码）
    # 抽成 `prod_face.py` 一份实现，此前由三把扫描器各抄一遍。两处实测缺陷都属"恒绿"型：
    # ① 两把本体的默认 ROOT 取 `process.cwd()`，而电池用 cwd=仓根调用 ⇒ `rel.startswith("src/…")`
    #    一条都匹配不上 ⇒ 面 = 0 个文件，报告"全部 0"、退出码 0（b89 实测 `ROOT=.` 面内 0 个）；
    # ② 目录清单手抄 11 项，`entity(67)`/`router(50)`/`initialize(10)` 等 8 个生产目录从未被扫；
    # ③ 行级刀口在"声明形"属性上退化成"属性行→文件末尾"，`src/handler/mod.rs` 61/74 行不在视野。
    # 现 `prodsynth` 钉采集面派生（28 条双向），`iflet` 升级为**零容忍门禁**（站点=0 才绿），
    # `hygqualified` 判"已定性豁免表还活着吗"（本轮未命中的锚点必须点名，b89 实测抓到一条
    # 窗口失效的锚点：`fn writable_probe` 与被豁免代码隔了 20 余行 ⇒ 豁免静默死亡）。
    ("prodsynth",   REPO, ["{py}", "scripts/prod_face.py", "--selftest"], "py"),
    ("hygsynth",    REPO, ["{py}", "scripts/rust_hygiene_scan.py", "--selftest"], "py"),
    ("ifletsynth",  REPO, ["{py}", "scripts/iflet_ok_scan.py", "--selftest"], "py"),
    ("hygqualified", REPO, ["{py}", "scripts/rust_hygiene_scan.py", "--gate-qualified"], "py"),
    ("rusthyg",     REPO, ["{py}", "scripts/rust_hygiene_scan.py"], "py"),
    ("iflet",       REPO, ["{py}", "scripts/iflet_ok_scan.py"], "py"),
    # b89 项 12：下面这五把 --selftest 上线后**从未有载体执行**（本体在电池里、自检只写在
    # 用法注释里），于是「判据自己坏了」这件事只能靠人偶然手跑一次才发现——正是前言 ⑮
    # 「写了没接线 = 没写」在自检通道上的形状。自检只跑合成夹具，不读库、不启浏览器，
    # 因此排在各自本体之前，且一律不进 LIVE_DB_GATES。
    ("cfgstructsynth", REPO, ["{py}", "scripts/config_structure_audit.py", "--selftest"], "py"),
    ("cfgstruct",      REPO, ["{py}", "scripts/config_structure_audit.py", "--gate"], "py"),
    ("helmvaluessynth", REPO, ["{py}", "scripts/helm_values_audit.py", "--selftest"], "py"),
    ("helmvalues",     REPO, ["{py}", "scripts/helm_values_audit.py", "--gate"], "py"),
    ("helmmatrixsynth", REPO, ["{py}", "scripts/helm_render_matrix.py", "--selftest"], "py"),
    ("helmmatrix",  REPO, ["{py}", "scripts/helm_render_matrix.py"], "py"),
    # b349：SKIP 基线锚点活性（26/26 曾系统性漂移 44-54 行无人复核——"登记后元数据
    # 静默腐化"的形态锁；selftest 合成夹具不碰 main.mjs）
    ("skipanchor",  REPO, ["{py}", "scripts/e2e_skip_anchor_audit.py"], "py"),
    ("skipanchorsynth", REPO, ["{py}", "scripts/e2e_skip_anchor_audit.py", "--selftest"], "py"),
    # b276：nginx body-limit 判据的 selftest 常驻载体——本体依赖 docker(helm render + nginx -t)，
    # 但 selftest 只用仓内文本做正/反/对照，不启容器。没有载体时「判据自己坏了」无人执行。
    ("nginxsynth",  REPO, ["{py}", "scripts/helm_nginx_conf_render_check.py", "--selftest"], "py"),
    ("nginx",       REPO, ["{py}", "scripts/helm_nginx_conf_render_check.py"], "py"),
    # b278 AI-2：readiness/liveness 探针接线判据（readiness 必须 /ready，liveness/startup 保持
    # /health）——本体纯文本、不依赖 docker；selftest 合成 7 正反用例作常驻载体。
    ("probesynth",  REPO, ["{py}", "scripts/probe_path_audit.py", "--selftest"], "py"),
    ("probe",       REPO, ["{py}", "scripts/probe_path_audit.py"], "py"),
    # b192：两把本体自带的 --selftest 此前都无电池载体（CI carrier 因根仓无 remote 不生效，
    # 规则④又按路径把本体条目算作"已覆盖"⇒假绿）。与下方 tenantsynth 同族，补常驻载体。
    ("tsexportsynth", REPO, ["{py}", "scripts/ts_export_audit.py", "--selftest"], "py"),
    ("tsexport",    REPO, ["{py}", "scripts/ts_export_audit.py"], "py"),
    # link-audit 的 30+ 条自检专防"路由解析器假阴/虚高"（掩码改坏把真注册藏掉）；掩码坏掉的
    # 症状恰是本体照常绿，必须靠自检常驻作证（b150"写了没接线＝没写"同形）。
    ("linkauditsynth", REPO, ["{node}", "scripts/verify/link-audit.mjs", "--selftest"], "node"),
    ("linkaudit",   REPO, ["{node}", "scripts/verify/link-audit.mjs", "--gate"], "node"),
    # 租户隔离门禁自检（b152 补载体）。**立项是"自检有 CI 步骤、但根仓没有 remote"**：
    # `.github/workflows/ci.yml` 的 tenant job 确实跑了 `--selftest`，而 `git remote -v` 在根仓
    # 为空 ⇒ 那个 job 从未在任何平台执行过，全部双向判据（R1/R2/R9/R10 各方向各配合成违规与合规
    # 反例）今天只靠人想起来手动跑一次。与 b85 `docgate` 那条同形：写在 CI 里而 CI 不跑 = 没有生效
    # 路径。R9 是"函数级豁免的补偿锁"，它坏掉的形态恰好是**门禁照常绿**（少一条方向不产生红），
    # 所以只能由自检常驻作证，不能由"本轮 manual 跑过一次"作证——手动跑一次的那批之后仍然会漂。
    ("tenantsynth", REPO, ["{node}", "scripts/tenant-audit.mjs", "--selftest"], "node"),
    ("tenant",      REPO, ["{node}", "scripts/tenant-audit.mjs", "--full", "--gate"], "node"),
    # 发布预检脚本的自检（b146）。立项是这条脚本自己的形状：§2–§5 的四节检查在任何真实部署上
    # **一行都没跑**（开关读的是本仓不存在的 PG_HOST/MYSQL_HOST/REDIS_HOST），而汇总照样打
    # "FAIL=0 通过"。重写后新增 6 个纯函数 + 11 条节内形状闸，它们决定"哪一节该跑"——
    # 派生坏了的症状恰好还是"FAIL=0"，所以自检必须有常驻载体，不能只在发布时靠人想起来跑。
    # 本体（真跑 §1–§8：连 Redis/PG、扫端口、读运行库）仍由人按文档执行，见 SELFTEST_ONLY。
    ("preflightsynth", REPO, ["{bash}", "deploy/scripts/preflight-check.sh", "--selftest"], "bash"),
    # b316 D1/D2：口令不进 argv 全仓守卫（preflight 的 E3 只扫它自己，
    # rollback.sh 的 --dbname="$DATABASE_URL" 与 compose 的 redis-cli -a 都逃过）。
    ("secretargvsynth", REPO, ["{py}", "scripts/secret_argv_guard.py", "--selftest"], "py"),
    ("secretargv",     REPO, ["{py}", "scripts/secret_argv_guard.py"], "py"),
    # b261：CI workflow 子仓 checkout 完整性。立项实锤是 doc-gates job 的 run 块四把脚本
    # 硬依赖 stepby-axum/，却只 checkout 根仓+vue（根仓 gitlink 是空壳）⇒ 一旦推远端 CI
    # 恒 FATAL；其余 7 个 job 都有显式 path: stepby-axum，唯独它漏。合成双向自检 + 真树
    # 采集面自证（≥8 job）保证判据非虚锁，本体对真树逐 job 对账。
    ("cicheckoutsynth", REPO, ["{py}", "scripts/ci_checkout_guard.py", "--selftest"], "py"),
    ("cicheckout",      REPO, ["{py}", "scripts/ci_checkout_guard.py"], "py"),
    # b289：CI 的 cargo 命令裸跑（前端已 --frozen-lockfile）——Cargo.toml 改了漏提
    # Cargo.lock 时 CI 静默重解析、测的版本与交付分叉。守卫扫全部 workflow 的受管
    # cargo 命令（fetch/clippy/test/build/run）必须带 --locked，合成双向 + 真树采集面。
    ("cilocksynth", REPO, ["{py}", "scripts/ci_lockfile_guard.py", "--selftest"], "py"),
    ("cilock",          REPO, ["{py}", "scripts/ci_lockfile_guard.py"], "py"),
    # b664：CI 静态门禁覆盖守卫（GATES 脚本门禁 × ci.yml 逐条对账：脚本 basename + 旗标同现，
    # 仅 live-db/浏览器/未提交 diff 等逐条理由豁免；selftest 合成双向 + 真树本体成对在册）。
    ("cigatecoveragesynth", REPO, ["{py}", "scripts/ci_gate_coverage_guard.py", "--selftest"], "py"),
    ("cigatecoverage",      REPO, ["{py}", "scripts/ci_gate_coverage_guard.py"], "py"),
    # b281：清理脚本的 `--apply` 无时间窗时会无备份删光 uploads/<tenant>/ 真实附件。
    # 自检常驻钉住"无窗必红 / 带窗正控绿"这条 fail-closed 判据没被回退；脚本内新增
    # `--selftest` 却不在这里登记载体 ⇒ carrier_gaps 判 FATAL「自检永远不被执行」。
    ("cleanupsynth", REPO, ["{node}", "scripts/cleanup-orphan-uploads.mjs", "--selftest"], "node"),
]

# 个别门禁需要自己的环境变量（不写进全局，免得把别的门禁带跑）。
# `docgate`：rustdoc 的 `-D warnings` 只能靠 RUSTDOCFLAGS 传（cargo 没有对应的命令行旗标）。
GATE_ENV: dict[str, dict[str, str]] = {
    "docgate": {"RUSTDOCFLAGS": "-D warnings"},
}


def pick_python() -> str | None:
    """挑一个能 import yaml 的解释器（helm 三把门禁的硬依赖）。"""
    candidates = [sys.executable, "python", "python3", r"C:\Python314\python.exe"]
    for cand in candidates:
        if not cand:
            continue
        exe = cand if os.path.isabs(cand) else (shutil.which(cand) or "")
        if not exe or not os.path.exists(exe):
            continue
        probe = subprocess.run([exe, "-c", "import yaml"], capture_output=True, text=True)
        if probe.returncode == 0:
            return exe
    return None


def pick_node() -> str | None:
    return shutil.which("node")


def pick_powershell() -> str | None:
    """vitest 专用通道（b390）。

    vitest 4.1.12 在 python subprocess 的 PIPE stdout 下稳定复现
    "Vitest failed to find the runner/suite"（b380/b387/b390 三轮电池实测同型；
    同命令经 bash 或 pwsh 通道恒绿）——runner 探测与启动环境存在
    版本组合敏感（vitest 4.1.12 × vite 8.4 × pnpm 链接形态）。与 bash 通道
    同一处置哲学：通道是**执行方式**不是判据，通道坏 = UNRUN/换通道，不是 FAIL。
    pwsh 在前（PowerShell 7），回退 Windows 自带 powershell 5.1。
    """
    return shutil.which("pwsh") or shutil.which("powershell")


def pick_bash() -> str | None:
    """发布预检脚本（`deploy/scripts/preflight-check.sh --selftest`）的执行通道。

    与 node 同一处置：找不到就是 **UNRUN**，不是 FAIL——电池跑在一台没有 Git 的机器上时，
    "这条门禁没执行"和"预检脚本有缺陷"是两件必须分开的事（前言 ⑳）。
    Windows 上 `shutil.which("bash")` 解析到 Git 的 `usr/bin/bash.EXE`，从 Git Bash 里
    启动本脚本时恒有；不经 Git Bash 启动（例如计划任务）时才会走到 UNRUN 这一支。
    """
    return shutil.which("bash")


def main() -> int:
    # Windows 控制台默认码页是 GBK：汇总行里的 `✘`/`○` 会当场 UnicodeEncodeError，
    # 于是"哪几把红了"这个本脚本存在的意义被一个编码异常吃掉、退出码也变成裸栈的 1
    # （b79 实测：tenant FAIL 后脚本在 print 处崩，日志只剩半份汇总）。
    # 刻意不做"换成 ASCII 标记"的规避——问题不在字符，在于输出通道没声明编码；
    # errors="replace" 兜住其余不可编码字符，保证**判据结果永远打得出来**。
    for stream in (sys.stdout, sys.stderr):
        try:
            # line_buffering=True 不是风格：电池跑 12 分钟，stdout 接在管道/重定向上时 Python
            # 默认**块缓冲**（8KB），于是"当前跑到哪一把"整轮看不见，只能事后读日志文件。
            # 长任务的观察通道必须是实时的——b140 实测靠读 %TEMP%\stepby-gates.log 才判断
            # 这一把是在跑还是卡住（前言 ⑫ 那条"通知的退出码不是结论"讲的是同一件事的另一半：
            # 拿不到实时进度，就只能拿一个更迟、且不属于这个进程的信号）。
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)  # type: ignore[union-attr]
        except (AttributeError, OSError):
            pass

    ap = argparse.ArgumentParser(description="门禁跑批：PASS / FAIL / UNRUN 三态汇总")
    ap.add_argument("--only", action="append", default=[], help="只跑名字包含该子串的门禁（可重复）")
    ap.add_argument("--log", default=os.path.join(tempfile.gettempdir(), "stepby-gates.log"))
    ap.add_argument("--quiet", action="store_true", help="不打印每个门禁的尾部输出")
    ap.add_argument("--selftest", action="store_true",
                    help="只跑退出码分类的自检（合成输入双向，不执行任何门禁）")
    ap.add_argument("--count", action="store_true",
                    help="只打印门禁条数并退出（给文档对账用，不执行任何门禁）")
    args = ap.parse_args()
    if args.selftest:
        return run_selftest()
    if args.count:
        # 条数只能由清单自己给，不能由人抄：AGENTS 门禁表与台账里那些"电池 N 把"此前是手抄的，
        # b89 实测抄到的 70 与真实值 65 不一致（加完本批五条才是 70）——这正是 line 13
        # 那句"条数不在任何注释里手写"要防的形状，只是当时没给出生成通道。
        # 现由 `docnum` 门禁逐项对账（见 scripts/doc_baseline_check.py 的 gatecount 捕获组）。
        print(len(GATES))
        return EXIT_PASS

    # 口径闸排在**一切执行之前**（AGENTS 前言 ⑨）：先确认"这次到底要跑哪几把"，
    # 再去找解释器——否则一个拼错的 `--only` 会先被"找不到 PyYAML"这类无关原因报出来，
    # 把人支使去装依赖，而真正的问题只是旗标写错了。
    #
    # 第一道闸是**清单自己的结构**（b89 项 12 的自曝）：本批给五把判据接 `--selftest` 时把
    # 本体的那一行**改写**掉了，于是五把判据整轮不跑而电池照打 PASS——"接线动作可以是拆线动作"
    # 只能由"每个脚本两侧都在册"这种对账抓得到，人看不出来（红的是"少跑了"，而少跑不产生红）。
    gaps = manifest_gaps(GATES, LIVE_DB_GATES, BROWSER_GATES, SELFTEST_ONLY)
    gaps += carrier_gaps(REPO, GATES, SELFTEST_ONLY, EXTERNAL_SELFTEST)
    if gaps:
        print("=" * 78)
        print("❌ [FATAL] 门禁清单有结构缺口 ⇒ 本轮不作数（跑完的结论建立在'少跑了判据'的清单上）：")
        for p in gaps:
            print(f"   · {p}")
        print("   处置：本体与自检是两条条目（`--selftest` 不得替换本体行）；"
              "若某脚本确实只出合成夹具不出结论，请进 SELFTEST_ONLY 并写自足理由；"
              "若它的载体在电池之外（跑批配方里那条），请进 EXTERNAL_SELFTEST 并写清是哪句话。")
        print("=" * 78)
        return EXIT_FAIL

    selected, unmatched = select_gates(GATES, args.only)
    if unmatched:
        # 拼错的筛选条件必须**在任何门禁执行之前**拦下：跑了一半再报"其实有一条旗标没用上"，
        # 人只能重来；而按旧行为（空集合 ⇒ 一把不跑 ⇒ 汇总 0）这一轮会被记成"全绿"。
        print("=" * 78)
        print("❌ [FATAL] 以下 --only 模式一个门禁名都没匹配上 ⇒ 本轮不作数（UNRUN，不是 PASS）：")
        for p in unmatched:
            hint = "、".join(near_names(p, GATES)) or "（没有相近的名字）"
            print(f"   · --only {p!r}    最接近的门禁：{hint}")
        print(f"   全部 {len(GATES)} 把门禁的名字可用 --only 的子串匹配；本旗标只做包含判断，不做模糊。")
        print("=" * 78)
        return EXIT_UNRUN
    if not selected:
        print("=" * 78)
        print(f"❌ [FATAL] 门禁清单里一把都没选中（GATES 共 {len(GATES)} 把）⇒ 本轮不作数")
        print("=" * 78)
        return EXIT_UNRUN
    py = pick_python()
    node = pick_node()
    bash = pick_bash()
    pwsh = pick_powershell()
    if py is None:
        print("=" * 78)
        print("❌ 找不到装了 PyYAML 的 python ⇒ helm 三把门禁无法执行（整体 UNRUN，不是 PASS）")
        print("   修复：python -m pip install -r scripts/requirements.txt")
        print("=" * 78)
        return EXIT_UNRUN
    hits = "、".join(f"{p}→{sum(1 for g in GATES if p in g[0])}" for p in args.only)
    print(
        f"解释器：{py}\nnode  ：{node or '（未找到）'}\n日志  ：{args.log}\n"
        f"共 {len(selected)} 把门禁" + (f"（--only 命中数：{hits}）" if args.only else "") + "\n"
    )

    results: list[tuple[str, int, float]] = []
    log = open(args.log, "w", encoding="utf-8", errors="replace")
    log.write(f"# interpreter={py} node={node}\n")

    for name, cwd, argv, need in selected:
        if need == "node" and node is None:
            print(f"{name:<11} UNRUN  （找不到 node）")
            results.append((name, EXIT_UNRUN, 0.0))
            continue
        if need == "bash" and bash is None:
            print(f"{name:<11} UNRUN  （找不到 bash ⇒ 预检脚本无法执行，不是它有缺陷）")
            results.append((name, EXIT_UNRUN, 0.0))
            continue
        if need == "pwsh" and pwsh is None:
            print(f"{name:<11} UNRUN  （找不到 pwsh/powershell ⇒ vitest 无法按稳定通道执行）")
            results.append((name, EXIT_UNRUN, 0.0))
            continue
        cmd = [a.replace("{py}", py).replace("{node}", node or "").replace("{bash}", bash or "")
               .replace("{pwsh}", pwsh or "").replace("{cwd}", str(cwd))
               for a in argv]
        extra_env = GATE_ENV.get(name)
        env = {**os.environ, **extra_env} if extra_env else None
        log.write(f"\n=== {name} ===\n$ {' '.join(cmd)}  (cwd={cwd})\n")
        if extra_env:
            # 门禁自己的环境变量必须留痕：红了之后要能看出"这是带 -D warnings 跑的"，
            # 而不是"cargo doc 恰好没警告"
            log.write(f"  env={extra_env}\n")
        log.flush()
        t0 = time.time()
        try:
            proc = subprocess.run(cmd, cwd=cwd, capture_output=True, env=env)
            rc, out = proc.returncode, _decode(proc.stdout or b"") + _decode(proc.stderr or b"")
        except FileNotFoundError as exc:
            rc, out = EXIT_UNRUN, f"可执行文件缺失：{exc}"
        dt = time.time() - t0
        log.write(out)
        log.write(f"\n--- {name} EXIT={rc} ({dt:.1f}s) ---\n")
        # 环境性缺位 ⇒ 第三种结局（UNRUN），但**原始退出码必须留在凭证行里**：
        # "红了"与"没跑"的区分不能靠改写凭证，只能靠多加一行说明
        # （前言 ⑳/㊱/⑱"留痕不静默"）。折算口径住在 `gate_outcome`，本行只管落盘与展示。
        rc_for_results, env_kind, env_action, env_lines = gate_outcome(rc, out)
        if env_kind:
            log.write(f"ℹ ENV_ABSENT name={name} kind={env_kind} 参与归因的判定行={env_lines} "
                      f"原判据 EXIT={rc} ⇒ 本轮不作数（不是'跑干净了'）\n"
                      f"   需要的动作：{env_action}\n")
        log.flush()

        state = gate_label(rc_for_results)
        print(f"{name:<11} {state} {dt:6.1f}s"
              + (f"   ← 环境缺位（{env_kind}），原判据 EXIT={rc}" if env_kind else ""))
        if env_kind:
            print(f"            │ 需要的动作：{env_action}")
        if rc != 0 and name in LIVE_DB_GATES:
            # 这两把读的是**后端运行库** `stepby-axum/data/stepby.db`：
            # `viewreach` 拿 `sys_menu.component` 与视图文件对账，`dbstate` 拿运行态数据判卫生。
            # 浏览器套件（deep-e2e / main）跑起来会往同一个库提交真实夹具行，
            # 于是同一把门禁的结论随跑批相位变（AGENTS《测试门禁全景》"全量期间零并行编译/测试"）。
            # 失败时把这句口径打出来，免得下一轮有人照着一条"红"去改数据或改判据。
            print("            │ 口径提醒：本把读运行库；与浏览器套件并行跑批时此结论不可信，"
                  "请在库静默后单独复跑再定性")
        if rc_for_results == EXIT_UNRUN and name in BROWSER_GATES and not env_kind:
            print("            │ 口径提醒：本把需要 :8080 在线服务与浏览器；UNRUN = 没跑成，"
                  "不是「这一侧没有回归」")
        if rc != 0 and not args.quiet:
            tail = [ln for ln in out.strip().splitlines() if ln.strip()][-6:]
            for ln in tail:
                print(f"            │ {ln[:150]}")
        results.append((name, rc_for_results, dt))

    log.close()

    fails = [r for r in results if gate_state(r[1]) == "fail"]
    unrun = [r for r in results if gate_state(r[1]) == "unrun"]
    print("\n" + "=" * 78)
    print(f"PASS {len(results) - len(fails) - len(unrun)} / FAIL {len(fails)} / UNRUN {len(unrun)}"
          f"  （共 {len(results)}，{sum(r[2] for r in results):.0f}s）")
    for name, _, _ in fails:
        print(f"  ✘ FAIL  {name}")
    for name, _, _ in unrun:
        print(f"  ○ UNRUN {name}")
    print(f"日志：{args.log}")
    print("=" * 78)
    # b315 G1：汇总口径必须走 overall_exit 单一事实源。此前这里内联
    # `EXIT_FAIL if (fails or unrun) else EXIT_PASS`，当 results 为空（清单被清空 /
    # 全部门禁在更上游被跳过）时 fails=[] unrun=[] ⇒ 误报 0，而 overall_exit([])
    # 明确返回 EXIT_UNRUN（b89 项11 立的"结果为空=响亮失败"不变量）。内联式让那条
    # 不变量在 selftest 里条条绿、主流程却从未接线——死函数假绿（b312 G2 同族）。
    return overall_exit(results)


if __name__ == "__main__":
    sys.exit(main())
