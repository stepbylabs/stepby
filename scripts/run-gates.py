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
import os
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
    """汇总退出码：任何 fail 或 unrun 都非零。"""
    return EXIT_FAIL if any(gate_state(rc) != "pass" for _, rc, _ in results) else EXIT_PASS


def run_selftest() -> int:
    """退出码分类的自检（合成输入，双向）。"""
    checks = [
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
    ]
    bad = [d for d, ok in checks if not ok]
    if bad:
        print("SYNTH_FAIL:")
        for d in bad:
            print(f"  · {d}")
        return EXIT_FAIL
    print(f"SYNTH_OK 门禁退出码分类 {len(checks)} 条双向（0/1/2 之外的一律 fail，含 101/127/负信号）")
    return EXIT_PASS


# 读**运行库**（`stepby-axum/data/stepby.db`）的门禁：浏览器套件会往同一个库提交夹具，
# 与它们并行跑批时这两把的结论随相位漂移，失败输出里必须把这条口径一并打出来。
# `testdata`（b79）读运行库判"测试自己造出来的数据终态与清理盲区"，同样必须等浏览器套件停。
LIVE_DB_GATES = {"viewreach", "dbstate", "testdata", "endpcov", "operlog"}

# (名字, 工作目录, 命令, 需要的外部可执行文件)
# 命令里的 {py} 会被替换成"能 import yaml 的 python"，{node} 换成 node。
#
# 注意：JS 门禁一律指向**真实 JS 入口**（node_modules/<pkg>/...），不要写
# `node node_modules/.bin/vitest`——Windows 上 `.bin/vitest` 是 sh 垫片（还有同名的
# `.CMD`/`.ps1`），把它交给 node 会当 JS 解析并以 `_load`/`run_main_module` 栈报错，
# 看起来像"门禁红了"其实是调用方式错（b78 实测踩过）。
GATES: list[tuple[str, str, list[str], str | None]] = [
    ("fmt",         AXUM, ["cargo", "fmt", "--check"], "cargo"),
    ("clippy",      AXUM, ["cargo", "clippy", "-j", "4", "--all-targets", "--", "-D", "warnings"], "cargo"),
    ("libtest",     AXUM, ["cargo", "test", "-j", "4", "--lib"], "cargo"),
    ("migtest",     AXUM, ["cargo", "test", "-j", "4", "-p", "migration"], "cargo"),
    ("vitest",      VUE,  ["{node}", "node_modules/vitest/vitest.mjs", "run", "--reporter=dot"], "node"),
    ("vuetsc",      VUE,  ["{node}", "node_modules/vue-tsc/bin/vue-tsc.js", "--noEmit"], "node"),
    ("eslint",      VUE,  ["{node}", "node_modules/eslint/bin/eslint.js", "."], "node"),
    ("mdtable",     REPO, ["{py}", "scripts/md_table_guard.py"], "py"),
    # 文档现行基线对账（§10 N-5）：AGENTS 现行行的数字必须与 current-baselines.json 一致；
    # 自检对每个捕获组做 +1 变异并删行验证"零捕获 ≠ PASS"。两条都是纯静态检查。
    ("docnumsynth", REPO, ["{py}", "scripts/doc_baseline_check.py", "--selftest"], "py"),
    ("docnum",      REPO, ["{py}", "scripts/doc_baseline_check.py", "--gate"], "py"),
    ("dialect",     REPO, ["{py}", "scripts/dialect_audit.py", "--gate"], "py"),
    ("recover",     REPO, ["{py}", "scripts/recovery_gap.py", "--strict-docs"], "py"),
    ("assertscan",  REPO, ["{py}", "scripts/e2e_assertion_scan.py"], "py"),
    # 动作清单的覆盖判据自检（批七十九 R-30a）：纯函数、不启浏览器，
    # 因此可以进常驻门禁——它钉的是"归一消除了假盲区"且"没把没测过的洗成测过"，
    # 一旦有人把 coverageKeys 改宽（例如拆成裸词匹配），这里当场红。
    ("actsynth",    VUE,  ["{node}", "tests/e2e/action-inventory.mjs", "--selftest"], "node"),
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
    # 测试数据态审计的自检（b79）：全部在临时 SQLite 夹具上跑（零外部依赖、不碰运行库），条数由脚本打印。
    # 它钉的形状：清理谓词表与"库里真实存在的命名族"必须双向对账（b78 实测过失效形状——
    # 清理写 `'e2e75-%'`、用例产出 `'e2e75b-doc-…'`，两边手抄各自看着对，残留每轮 +1 却没人报）；
    # 覆盖判定是**集合式**（谓词原文当 CASE WHEN 列一次查出），逐行取样版会被变异证伪打回；
    # 扫描失败 / 扫描截断 / 缺表 / 候选面过小 一律算发现，不得静默当 0。
    # 真正的运行库审计是下面那条 `testdata`（要读运行库 ⇒ 必须排在浏览器套件停止之后）。
    ("testdatasynth", VUE, ["{node}", "tests/e2e/test-data-audit.mjs", "--selftest"], "node"),
    ("viewreach",   REPO, ["{py}", "scripts/view_reachability_scan.py"], "py"),
    # 视图可达性**自证**（b79 接线）：这条此前只存在于 AGENTS 的文字里、没有任何载体执行，
    # 属"写了没接线=没写"。它钉的是两条判据真的会红（孤儿视图 / 活菜单断链 component）
    # **且**软删菜单不得进分母——b79 实测把 SQL 里的 `del_flag='0'` 过滤删掉后本条转红，
    # 还原后 SYNTH_OK，所以这条锁不是虚锁。
    ("viewsynth",   REPO, ["{py}", "scripts/view_reachability_selftest.py"], "py"),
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
    ("sensit",      REPO, ["{py}", "scripts/sensitive_route_audit.py"], "py"),
    ("rusthyg",     REPO, ["{py}", "scripts/rust_hygiene_scan.py"], "py"),
    ("iflet",       REPO, ["{py}", "scripts/iflet_ok_scan.py"], "py"),
    ("cfgstruct",   REPO, ["{py}", "scripts/config_structure_audit.py", "--gate"], "py"),
    ("helmvalues",  REPO, ["{py}", "scripts/helm_values_audit.py", "--gate"], "py"),
    ("helmmatrix",  REPO, ["{py}", "scripts/helm_render_matrix.py"], "py"),
    ("nginx",       REPO, ["{py}", "scripts/helm_nginx_conf_render_check.py"], "py"),
    ("tsexport",    REPO, ["{py}", "scripts/ts_export_audit.py"], "py"),
    ("linkaudit",   REPO, ["{node}", "scripts/verify/link-audit.mjs"], "node"),
    ("tenant",      REPO, ["{node}", "scripts/tenant-audit.mjs", "--full", "--gate"], "node"),
]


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


def main() -> int:
    # Windows 控制台默认码页是 GBK：汇总行里的 `✘`/`○` 会当场 UnicodeEncodeError，
    # 于是"哪几把红了"这个本脚本存在的意义被一个编码异常吃掉、退出码也变成裸栈的 1
    # （b79 实测：tenant FAIL 后脚本在 print 处崩，日志只剩半份汇总）。
    # 刻意不做"换成 ASCII 标记"的规避——问题不在字符，在于输出通道没声明编码；
    # errors="replace" 兜住其余不可编码字符，保证**判据结果永远打得出来**。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, OSError):
            pass

    ap = argparse.ArgumentParser(description="门禁跑批：PASS / FAIL / UNRUN 三态汇总")
    ap.add_argument("--only", action="append", default=[], help="只跑名字包含该子串的门禁（可重复）")
    ap.add_argument("--log", default=os.path.join(tempfile.gettempdir(), "stepby-gates.log"))
    ap.add_argument("--quiet", action="store_true", help="不打印每个门禁的尾部输出")
    ap.add_argument("--selftest", action="store_true",
                    help="只跑退出码分类的自检（合成输入双向，不执行任何门禁）")
    args = ap.parse_args()
    if args.selftest:
        return run_selftest()

    py = pick_python()
    node = pick_node()
    if py is None:
        print("=" * 78)
        print("❌ 找不到装了 PyYAML 的 python ⇒ helm 三把门禁无法执行（整体 UNRUN，不是 PASS）")
        print("   修复：python -m pip install -r scripts/requirements.txt")
        print("=" * 78)
        return EXIT_UNRUN

    selected = [g for g in GATES if not args.only or any(s in g[0] for s in args.only)]
    print(f"解释器：{py}\nnode  ：{node or '（未找到）'}\n日志  ：{args.log}\n共 {len(selected)} 把门禁\n")

    results: list[tuple[str, int, float]] = []
    log = open(args.log, "w", encoding="utf-8", errors="replace")
    log.write(f"# interpreter={py} node={node}\n")

    for name, cwd, argv, need in selected:
        if need == "node" and node is None:
            print(f"{name:<11} UNRUN  （找不到 node）")
            results.append((name, EXIT_UNRUN, 0.0))
            continue
        cmd = [a.replace("{py}", py).replace("{node}", node or "") for a in argv]
        log.write(f"\n=== {name} ===\n$ {' '.join(cmd)}  (cwd={cwd})\n")
        log.flush()
        t0 = time.time()
        try:
            proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
            rc, out = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
        except FileNotFoundError as exc:
            rc, out = EXIT_UNRUN, f"可执行文件缺失：{exc}"
        dt = time.time() - t0
        log.write(out)
        log.write(f"\n--- {name} EXIT={rc} ({dt:.1f}s) ---\n")
        log.flush()

        state = gate_label(rc)
        print(f"{name:<11} {state} {dt:6.1f}s")
        if rc != 0 and name in LIVE_DB_GATES:
            # 这两把读的是**后端运行库** `stepby-axum/data/stepby.db`：
            # `viewreach` 拿 `sys_menu.component` 与视图文件对账，`dbstate` 拿运行态数据判卫生。
            # 浏览器套件（deep-e2e / main）跑起来会往同一个库提交真实夹具行，
            # 于是同一把门禁的结论随跑批相位变（AGENTS《测试门禁全景》"全量期间零并行编译/测试"）。
            # 失败时把这句口径打出来，免得下一轮有人照着一条"红"去改数据或改判据。
            print("            │ 口径提醒：本把读运行库；与浏览器套件并行跑批时此结论不可信，"
                  "请在库静默后单独复跑再定性")
        if rc != 0 and not args.quiet:
            tail = [ln for ln in out.strip().splitlines() if ln.strip()][-6:]
            for ln in tail:
                print(f"            │ {ln[:150]}")
        results.append((name, rc, dt))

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
    return EXIT_FAIL if (fails or unrun) else EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
