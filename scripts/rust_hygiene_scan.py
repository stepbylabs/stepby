#!/usr/bin/env python3
"""Rust 生产码风险面自查工具（b71 落地，常驻）：按 cfg(test) 边界切分 Rust 文件，只报告生产代码里的缺陷模式。

为什么要有脚本：审计代理/历史文档给出的 file:line 存在虚构（不存在的文件、不存在的符号、
已被后续批次改掉的老结论）。**任何"缺陷清单"必须先由本工具机械取证，再逐条人工定性**，
否则会照着假结论改坏真代码（b71 实证：一次审计交付含一个伪造的"跨租户删除"严重缺陷）。

用法：
    python scripts/rust_hygiene_scan.py [crate根] [输出文件]
    # 缺省 crate 根 = 脚本位置反推出的 stepby-axum；缺省输出 = 仓根的 scan_out.txt（已 gitignore）
    # 计数与明细均为 UTF-8 + TAB 分列，便于跨批次比差值
    python scripts/rust_hygiene_scan.py --selftest     # 判据自身的合成双向（前言 ⑥）

六类模式与定性口径（b71 台账 §二 已逐个走过一遍，后续批以此为基线比对增量）：
    unwrap_expect  panic 面：`unreachable!("unknown backend")` 类**穷尽匹配不变量**可保留；
                   每请求重复构造 / 用户可控输入上的 unwrap 必须修
    regex_new      热路径重复编译正则 → LazyLock 表
    std_fs         阻塞 fs/sleep 的**分布**（informational，不再直接当缺陷数用）
    silent_ok      静默吞错（`.ok()??` / `let _ = …await`）→ 区分"噪声"与"Err 当 None"
    silent_iflet   **不在本工具判**（b89 起）：`if let Ok(..) = …await` / `let Ok(..) = …await else`
                   形态的异步吞错由 `scripts/iflet_ok_scan.py` **单源零容忍**判定并给出退出码。
                   原先两把扫描器各有一份同族窗口判据、而松的那一把只打印不判红 ⇒
                   同一缺陷两个严格度，"0 处"读起来来自较弱的那一把（前言：两份实现必漂）。
    tokio_spawn    并发出站（须核对 Semaphore / 超时 / 重试上限 / 失败审计四件）
    n_plus_one     循环体内 DB 点查 → 批查（`is_in` / find_by_ids / 预载 map）

b72 新增三类（**可判真伪的**形状类，目标值 0）：
    fs_outside_blocking  阻塞 fs/sleep 落在 `spawn_blocking` / `block_in_place` **之外**
                         （b71 版把 29 处 spawn_blocking 内的合法阻塞 IO 全报成假阳性——
                         阻塞 IO 本身不是缺陷，"在 async worker 上阻塞"才是）
    regex_outside_lazy   `Regex::new(` 不在 `LazyLock`/`static` 初始化内 = 真的每请求编译
    spawn_unguarded      `tokio::spawn` 闭包体内既无 `timeout(` 又无 `catch_unwind`/
                         `AssertUnwindSafe` = 违反 AGENTS 异步任务统一范式（超时+失败留痕+防击溃 worker）

b89 项 13 的两处结构性订正（都在"判据自己坏了"这一族）：
    1. **采集面与行级刀口改由 `scripts/prod_face.py` 单源**。此前 ① 默认 ROOT 取
       `process.cwd()`，而 `run-gates.py` 用 cwd=**仓根**调用本脚本 ⇒ `rel.startswith("src/…")`
       一条都匹配不上 ⇒ 面 = 0 个文件，报告打"全部 0"、退出码 0，并把这份"全 0"写进
       `scan_out.txt`（b89 实测：`ROOT=.` 面内 0 个，`ROOT=stepby-axum` 面内 251 个）；
       ② 目录清单按名字手抄（11 项），`entity(67)`/`router(50)`/`initialize(10)` 等
       8 个生产目录 + 6 个 `src/*.rs` 散文件从未被扫过（现面 = 394 个，由事实派生）；
       ③ 行级刀口在"声明形"属性（`#[cfg(test)] pub mod x;`，后面没有 `{`）上退化成
       "属性行 → 文件末尾"，`src/handler/mod.rs` 因此有 61/74 行生产声明不在视野内，
       全仓实测 10 个文件 337 行。
    2. **`silent_iflet` 不再在这里判**：两把扫描器各有一份同族窗口判据，而松的那一份
       只打印不判红 ⇒ 同一缺陷两个严格度，报告里读到的"0 处"来自较弱的那一把。
       现在由 `scripts/iflet_ok_scan.py`（零容忍 + `--selftest` 双向）单源判定；
       本工具保留 `unwrap_expect` 等**分布**类计数用于跨批比差值。
    3. 读文件不再 `except Exception: continue`——一个非 UTF-8 的生产文件此前会**静默**
       从采集面消失，而 `open 0` 照常打印。现统一 `errors="replace"`，面由体量下限自证。
"""

import re
import sys
from pathlib import Path

# GBK 控制台下打印中文必须先换 UTF-8（N-11；合规写法二选一：`reconfigure` / `TextIOWrapper`，
# 由 `scripts/py_console_discipline.py` 常驻判）。
if hasattr(sys.stdout, "reconfigure"):
    from lib.stdio_utf8 import setup_stdio
    setup_stdio()

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
from lib.rust_lex import rust_mask_noise  # noqa: E402  （b219：spawn body 隔离关键字的字符串抹除单一源）
from prod_face import (  # noqa: E402  采集面与行级刀口的唯一来源（b89 项 13）
    code_view,
    in_prod,
    prod_rust_files,
    prod_spans,
    require_volume,
    workspace_prod_rust_files,
)

#: 默认输入**从脚本位置反推本仓根**（前言 ②）。旧默认是 `process.cwd()`，而 `run-gates.py`
#: 用 cwd=**仓根**调用本脚本 ⇒ `rel.startswith("src/…")` 一条都匹配不上 ⇒ 面 = 0 个文件，
#: 报告打"全部 0"、退出码 0，并把这份"全 0"写进 `scan_out.txt`。
#: b89 实测：`ROOT=.` 面内 0 个，`ROOT=stepby-axum` 面内 251 个（旧目录清单口径）。
DEFAULT_ROOT = _HERE.parent / "stepby-axum"
#: 采集面下限 = 250（b312 校正表述）：394 是 b89 当时的断面历史值，不是门禁阈值——
#: 低于 MIN_FACE 才 FATAL（"扫不到文件"不得读成"没有缺陷"，前言 ⑥）；真树随重构增长
#: （b312 实测 559），注释不再声称"低于 394 即红"（与 MIN_FACE=250 矛盾的数字漂移）。
MIN_FACE = 250
#: 落盘锚脚本位置（前言 ⑯(b)：门禁的 cwd 与开发者手跑的 cwd 可以不同，两份 `scan_out.txt`
#: 各存一处时，下一批比差值就是在比"另一个启动目录的那一轮"）。
DEFAULT_OUT = _HERE.parent / "scan_out.txt"

PATTERNS = [
    ("unwrap_expect", re.compile(r"\.unwrap\(\)|\.expect\(|\bpanic!|\bunreachable!|\btodo!|unimplemented!"),
     "panic 面"),
    ("regex_new", re.compile(r"Regex::new\s*\("), "正则构造点（分布，见 regex_outside_lazy）"),
    ("std_fs", re.compile(r"std::fs::|std::thread::sleep"), "阻塞调用（分布，见 fs_outside_blocking）"),
    ("silent_ok", re.compile(r"\.ok\(\)\?\?|\.await\.ok\(\)\?|let _ = .*\.await"), "静默吞错"),
    ("tokio_spawn", re.compile(r"tokio::spawn"), "并发出站（见 spawn_unguarded）"),
]

LOOP_RX = re.compile(r"^\s*(for|while)\s+.*\{")
DB_RX = re.compile(r"find_by_id\(|\.one\((\s*)(self|conn|txn|db|&self)|find_by_name_like\(|find_active_by_user_name\(")
BLOCKING_RX = re.compile(r"spawn_blocking|block_in_place")
LAZY_RX = re.compile(r"LazyLock|lazy_static|static\s+[A-Z_]")
STD_FS_RX = re.compile(r"std::fs::|std::thread::sleep")
REGEX_RX = re.compile(r"Regex::new\s*\(")
SPAWN_RX = re.compile(r"tokio::spawn\s*\(")
GUARD_RX = re.compile(r"timeout\s*\(|catch_unwind|AssertUnwindSafe|spawn_tracked|run_tracked")

# 「已定性豁免表」：扫描器只看形状，无法判断"阻塞是否在 spawn_blocking 契约内""投递是否自带超时"。
# 这些判定必须**带证据地显式登记**，否则下一批会把老结论当新缺陷重复处理（b71 假结论教训）。
# 每条 value 里的行号/符号是**取证依据**，改动相关代码后需复核该条是否仍成立。
QUALIFIED: dict[tuple[str, str], str] = {
    # ---- fs_outside_blocking（阻塞调用在"同步函数 + 调用方 spawn_blocking"契约内）----
    ("src/service/sys_alert_service.rs", "std::thread::sleep"):
        "collect_system_metric 是同步函数，文档契约『须在 spawn_blocking 中调用』，"
        "调用方 src/scheduler/mod.rs 已包裹；200ms 双采样是 sysinfo CPU 使用率的必要间隔",
    # b651 退役：xdb_reader 已改为显式 match + WARN（不再有 `.ok()?` 吞错），
    # 旧锚点不再命中。无锚点不登记，避免"已定性表"里留一条恒不命中的假豁免。
    # （保留契约说明：from_file 仍是同步入口，调用方 ip_location_service.rs 在 spawn_blocking 内整读。）
    ("src/service/ip_location_service.rs", "std::fs::metadata(path)"):
        "file_info 的 3 个生产调用点（:284/:287/:344）全部在 spawn_blocking 内",
    # b409 退役：`("src/service/sys_backup_service.rs", "std::fs::create_dir_all(&dir)")` 已删。
    # b402 把建目录收紧为 0700 的实现搬进 `common::atomic_write::ensure_private_dir`，
    # 备份服务的生产码里**一行 `std::fs::create_dir_all(&dir)` 都不剩**（只剩三处测试夹具
    # 的 `.expect("建夹具目录失败")`）。锚点在真码中零命中 ⇒ 条目恒"未命中"报红，且留着等于
    # 给未来同类裸写留后门（与 b326 退役 ws_handler 裸 send 同一条纪律）。
    # 契约本身未变：`ensure_backup_dir` 仍是同步函数，唯一生产调用点是
    # `ensure_backup_dir_async` 里的 `spawn_blocking(ensure_backup_dir)`（sys_backup_service.rs:438）。
    ("src/common/upload.rs", "std::fs::create_dir_all(fallback)"):
        "启动/配置期目录解析（生产调用点仅 initialize 与 resolve_upload_dir），失败已 warn（b72 留痕）",
    ("src/common/log_file.rs", "std::fs::read_dir(&root)"):
        "cleanup_expired_log_files 是同步清理体（b384 引入，b387 修复接线）：生产唯一"
        "调用点 scheduler/mod.rs run_cleanup_expired_logs 第六类已包"
        "spawn_blocking（与 :826 chunk_cleanup 同模式）；目录遍历+逐文件删除"
        "是保留期清理的必要 IO",
    ("src/common/log_file.rs", "std::fs::remove_file(entry.path())"):
        "同上（cleanup_expired_log_files 同步体第二处）：调用方 spawn_blocking 内执行；"
        "单文件失败计数不中断（NotFound 幂等）",
    ("src/handler/health_probes.rs", 'std::fs::write(&path, b"probe")'):
        "writable_probe 是**同步**探针函数，生产唯一调用点在 probe_storage 的 "
        "spawn_blocking(move || writable_probe(&base)) 内；写-删往返是判出『卷挂成只读』"
        "的唯一手段（metadata 只读探查看不出来）。前提由 "
        "blocking_only_fs_helper_is_called_from_blocking_pool 形状锁钉死（b72）。"
        "⚠ 锚点 b89 从 `fn writable_probe` 改到本行：旧锚靠 ±10 行窗口匹配函数名，而该函数在 "
        "b73/b88 之间长到 40 行，探针代码落到第 404 行后**豁免静默失效**，报出来的两条 "
        "fs_outside_blocking 正是它掉出去的痕迹（锚点写在被豁免那一行 = 改文本必然失配报红，"
        "这是要的方向；放宽窗口等于把豁免范围越放越大）",
    ("src/handler/health_probes.rs", "std::fs::remove_file(&path)"):
        "同 writable_probe：写成功但删不掉只留探针文件，函数内已 tracing::warn! 留痕且不判故障；"
        "调用点在 spawn_blocking 内（b89 把上一条的窗口失效同形地补在这里）",
    ("src/utils/dns_txt.rs", 'std::fs::read_to_string("/etc/resolv.conf")'):
        "b72 起由 resolver_cache() 的进程级 LazyLock 一次求值；环境变量与 resolv.conf 不需热更",
    # ---- b89 新采集面（此前 `config/`、`initialize/` 从未被扫过）补的定性 ----
    ("src/config/settings.rs", "std::fs::read_to_string(cand)"):
        "Settings::from_file 是**同步**配置加载，调用点在 `Initialize::initialize` 的最前面"
        "（initialize/mod.rs:61，早于建池、早于 bind 端口、更早于任何请求）；配置文件读取"
        "是启动期一次性的引导 IO，不存在'占住 async worker'的窗口",
    ("src/config/settings.rs", "std::fs::create_dir_all(parent)"):
        "ensure_jwt_secret_file 同步函数（initialize/mod.rs:91 在 serve 之前调用）；"
        "data/ 目录自建是 SQLite/引导密钥的零配置前置，幂等",
    ("src/config/settings.rs", "std::fs::read_to_string(key_path)"):
        "同上：读 data/secret.key 引导密钥，启动期一次；读失败即 anyhow 上抛终止启动"
        "（配置缺失属**必须**响亮失败的场景，不做 best-effort 回落）",
    ("src/config/settings.rs", "std::fs::write(key_path, &secret)"):
        "同上：首次启动生成引导密钥的落盘；写失败上抛终止启动，绝不静默换一把内存态密钥"
        "（否则重启后所有既有 token 失效而无人知）",
    ("src/config/settings.rs", "std::fs::set_permissions(key_path"):
        "同上，且整段在 `#[cfg(unix)]` 内：收紧 0600 必须紧跟写密钥，Windows 无 POSIX 语义故跳过",
    ("src/initialize/mod.rs", 'std::fs::create_dir_all("data")'):
        "零配置引导（SQLite 落盘目录），排在 Settings::from_file 之后、建池与 bind 之前；"
        "失败只 debug 不阻断——真实 IO 随后会报准确错误（同 upload.rs 那条口径）",
    ("src/initialize/schema.rs", "std::fs::create_dir_all(parent)"):
        "ensure_sqlite_parent_dir 是**同步**函数（`pub(crate) fn`），只在启动期解析 "
        "database.url 时调用一次；失败 debug 留痕、交由 sqlx 建池时报真实错误",
    # ---- silent_ok（b89 补：这些 `let _ =` 的"唯一失败原因"必须写清，否则下批当新缺陷重复处理）----
    # b326 退役：ws_handler 的裸 `let _ = sender.send(` 已由 b321 全面改为
    # `send_with_deadline`（写超时 10s，防半开 TCP 永久 pending）——原锚点在真码中
    # 一处都不命中，留着就是"给未来同类裸写留后门"（与 0x 采集面腐化同一纪律）。
    ("src/shared_store/local_store.rs", "let _ = txn.rollback().await"):
        "回滚只在前置操作**已经失败**的分支上执行（真正的错误已在调用点返回/上报），"
        "回滚自身失败没有更高优先级的错误可覆盖它；4 个站点同形",
    ("src/initialize/mod.rs", "let _ = tenant_host_chain_self_check("):
        "该自检的告警与'查询失败'的 WARN 都在函数内部发（b89 项 13 把它从 `if let Ok(..)` "
        "改成 `match`，两种结局现在都可观测），返回值 `Option<i64>` 只服务于测试断言；"
        "启动路径不得因自检失败而中断（同 3.7 SSO 自检口径）",
    # ---- spawn_unguarded（长驻/自带超时与审计的投递任务）----
    # b346：b345 把 16 permits 的出站闸从派发点下沉到 `deliver_body()` 唯一构造点后，
    # 派发点里那行 `let Ok(_permit) = gate.acquire_owned().await else {` 已不存在
    # （豁免锚点一改就静默失效，本脚本的"未命中对账"正是为此）。锚点改到两条派发轨道
    # 各自的投递调用上——它就在 `tokio::spawn` 行的 ±10 行窗口内。
    ("src/service/sys_web_hook_service.rs", ".deliver(&hook, &event_type, &payload, Some(LOG_SOURCE_DISPATCH))"):
        "出站投递（dispatch_event 轨道）：超时由每条回调自身 timeout_secs（clamp "
        "MAX_TIMEOUT_SECS）负责；panic 时 16 permits 的许可随栈展开归还（闸已收敛到 "
        "deliver_body() 构造点）；结局落 web_hook_log + deliver() 内记录组件指标",
    ("src/service/sys_web_hook_service.rs", ".deliver(&hook, &event_key, &payload, Some(LOG_SOURCE_DISPATCH))"):
        "出站投递（事件目录 emit 轨道）：理由同上（同一把闸、同一套审计与指标）",
    ("src/common/background.rs", "tokio::spawn(async move {"):
        "本文件即守卫实现本身（spawn_tracked 的内层派生），不能再要求它自我豁免",
    ("src/scheduler/mod.rs", "let result = AssertUnwindSafe(execute_with_logging("):
        "调度器 job 包装：panic 已隔离；超时由 execute_with_logging 按作业配置内部负责，"
        "外层再套固定超时会截断合法长任务（Rust 形状锁 EXEMPT 同条目）",
    ("src/scheduler/mod.rs", "AssertUnwindSafe(store.lock_renew(&lock_handle, LOCK_TTL_SECS))"):
        "分布式锁续期循环：逐次迭代捕获 panic（否则续期任务整体死亡会让锁提前失效）；"
        "长驻循环不得套外层超时，单次续期超时由 SharedStore 负责（Rust 形状锁 EXEMPT 同条目）",
    ("src/scheduler/cluster.rs", "AssertUnwindSafe(store.lock_renew(&handle, ttl_secs))"):
        "整轮锁续租循环：b483 起逐次迭代隔离 panic（续租任务不能因一次 panic 死亡，"
        "否则锁在 TTL 后过期、长轮次被两个实例并发执行）；长驻循环不得套外层超时，"
        "单次 lock_renew 的存储超时由 SharedStore 负责（Rust 形状锁 EXEMPT 同条目）",
    # b450：MySQL 恢复的写侧任务——它的超时**不在 spawn 内**而在紧随其后的
    # `tokio::time::timeout(BACKUP_TIMEOUT_SECS, child.wait_with_output())` 上，
    # 且超时/子进程异常两条分支都 `writer.abort()`。扫描器只看 spawn 块内部，
    # 结构上看不到这种"兄弟协同超时"形态 ⇒ 必须在此登记，否则每次门禁都报一条
    # 永久红项，真正的无超时 spawn 会淹没在噪声里。
    ("src/service/sys_backup_service.rs", "let writer = tokio::spawn(async move {"):
        "MySQL 恢复写侧任务：panic 已由 catch_unwind 收敛成 io 错误；超时由紧随其后的 "
        "`timeout(BACKUP_TIMEOUT_SECS, child.wait_with_output())` 统一兜住，"
        "超时与子进程异常两条分支都 `writer.abort()`（兄弟协同超时，非块内自持）",
}



def brace_spans(lines: list[str], start_idx: int, codes: list[str] | None = None) -> tuple[int, int]:
    """从 start_idx 起做花括号配对，返回 (首行, 末行) 闭区间（行号 0 基）。

    b219：`codes` 为全文贯通态代码视图时消费它数括号——raw 续行/块注释/字符串里的
    `{` `}` 不参与配对（否则 `let s = "{";` 使配对提前/延后，闭包边界读错 ⇒ spawn
    隔离判据扫错范围）。不传时退回原始行逐字符口径（兼容老调用）。
    """
    depth, j = 0, start_idx
    while j < len(lines):
        for ch in (codes[j] if codes is not None else lines[j]):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
        if depth <= 0 and j >= start_idx:
            return (start_idx, j)
        j += 1
    return (start_idx, len(lines) - 1)


def masked_spans(text: str, marker_re: re.Pattern, codes: list[str] | None = None) -> list[tuple[int, int]]:
    """marker 出现处起、到其所在闭包/块结束的行区间（用于 spawn_blocking / LazyLock 豁免）。"""
    lines = text.splitlines()
    spans = []
    # b219：codes 由调用方一次推进产出（raw + 块注释跨行态贯通），不再在此另算一份
    if codes is None:
        codes = code_view(lines)
    for idx, raw in enumerate(lines):
        c = codes[idx]
        if c and marker_re.search(c):
            spans.append(brace_spans(lines, idx, codes))
    return spans


def covering(spans: list[tuple[int, int]], n: int) -> bool:
    return any(a <= n <= b for a, b in spans)





def qualified_reason(rel: str, ln: int, snippet: str, lines: list[str],
                     hit_keys: set[tuple[str, str]] | None = None) -> str | None:
    """命中「已定性豁免表」则返回理由，并把命中的键记进 `hit_keys`（供未命中对账）。

    匹配窗口取报告行 ±10 行：`tokio::spawn` 的豁免理由常写在**下一行**的注释/守卫里，
    而 fs 类的锚点就是该行本身。窗口而非全文匹配，避免"同文件别处出现过该串"被误豁免。
    ⚠ 窗口只有 10 行，**被豁免的代码一旦长过窗口，豁免就静默失效**（b89 实测
    `health_probes.rs` 正是这一族）——所以锚点应优先写在被豁免的那一行文本上。
    """
    # b264：window 必须用**代码视图**（剥注释/保留字符串），不能用原始行。
    # 原实现 `lines[...]` 含注释 ⇒ 在真违规行的 ±10 行内写一行注释
    # `// std::fs::write(&path, b"probe")` 就能把任意真违规洗绿（端到端复现坐实）。
    # code_view 与 scan_text 全文共用同一份行级刀口（本文件顶部导入），注释行掩码成空，
    # 真实代码行（含 b"probe" 这类字符串字面量）原样保留 ⇒ 真豁免不失效、假锚点不生效。
    code_lines = code_view(lines)
    window = "\n".join(code_lines[max(0, ln - 11):ln + 10])
    first: str | None = None
    for (f, needle), reason in QUALIFIED.items():
        if f == rel and (needle in snippet or needle in window):
            # **每条命中的键都要记**：一行代码同时落在两条锚点上是常态（锚点写函数名 +
            # 锚点写该行文本），只记第一条会让第二条读成"本轮未命中 ⇒ 撤销"，
            # 而撤销一条真在用的豁免比不撤销危险（前言：错误提示把人支使去把事实签反）。
            if hit_keys is not None:
                hit_keys.add((f, needle))
            if first is None:
                first = reason
    return first


def scan_text(rel: str, text: str) -> tuple[list[tuple[str, str, int, str]], list[str]]:
    """单文件判定。合成夹具与真实树**必须走同一条路径**（自检另写一份判定 = 没自检）。"""
    rows: list[tuple[str, str, int, str]] = []
    lines = text.splitlines()
    # b215→b219：全文一次推进 raw + 块注释跨行状态，产出唯一的行级代码视图；
    # 下面所有循环与辅助函数共用这一份，消除口径漂移（raw 续行文档示例假红、
    # 块注释内代码假红、块注释内 // 吞掉结构假绿）。
    codes = code_view(lines)
    # 读不动的文件不得静默跳过：旧写法 `except Exception: continue` 会让一个非 UTF-8 的
    # 生产文件从采集面消失，而 `open 0` 照常打印、退出码照常 0（errors="replace" 由调用方给）
    spans = prod_spans(text) if "#[cfg(" in text else [(0, max(len(lines) - 1, 0))]
    blocking = masked_spans(text, BLOCKING_RX, codes)
    lazyish = masked_spans(text, LAZY_RX, codes)
    for idx, raw in enumerate(lines):
        if not in_prod(spans, idx):
            continue
        c = codes[idx]
        if not c:
            continue
        for name, rx, _ in PATTERNS:
            if rx.search(c):
                rows.append((name, rel, idx + 1, c[:110]))
        if STD_FS_RX.search(c) and not covering(blocking, idx):
            rows.append(("fs_outside_blocking", rel, idx + 1, c[:110]))
        if REGEX_RX.search(c) and not covering(lazyish, idx):
            rows.append(("regex_outside_lazy", rel, idx + 1, c[:110]))
    # spawn_unguarded：tokio::spawn 闭包体既无 timeout 又无 catch_unwind
    for idx, raw in enumerate(lines):
        if not in_prod(spans, idx) or not SPAWN_RX.search(codes[idx]):
            continue
        a, b = brace_spans(lines, idx, codes)
        # b219（候选 4）：body 里的隔离关键字必须是**代码**，不是字符串/注释文本。
        # codes 保留字符串字面量（b193 故意），直接搜会让 `let m = "catch_unwind(";`
        # 骗过判据（spawn 无任何隔离却被洗绿）。与 b217 iflet 的 LOUD 判定同口径，
        # 统一用 lib.rust_lex.rust_mask_noise 掩码后再搜（单一事实源）。
        body = rust_mask_noise(" ".join(codes[x] for x in range(a, b + 1)))
        # 与 Rust 形状锁 background_spawn_tasks_are_guarded_or_explicitly_exempted **同口径**：
        # 必须"panic 隔离"与"超时"**同时**具备（走 spawn_tracked/run_tracked 视为已具备超时）。
        # 只要其一：脚本与门禁就会各报一半，跨批次差值失去意义。
        panic_ok = "catch_unwind" in body or "AssertUnwindSafe" in body
        time_ok = "timeout(" in body or "timeout (" in body
        # 走 background helper 即视为"两项齐备"：超时与 panic 隔离都发生在 helper 内部，
        # 调用点文本里看不到 catch_unwind，但它确实是同一件事（否则脚本会误报调用点）
        via_helper = "run_tracked(" in body or "spawn_tracked(" in body
        if not (via_helper or (panic_ok and time_ok)):
            rows.append(("spawn_unguarded", rel, idx + 1,
                         f"panic隔离={panic_ok} 超时={time_ok} helper={via_helper} :: {codes[idx][:70]}"))
    # N+1：循环体内点查
    for idx, raw in enumerate(lines):
        if not in_prod(spans, idx) or not LOOP_RX.match(raw):
            continue
        depth, j, hits = 0, idx, []
        while j < len(lines):
            # b219：与 brace_spans 同口径，用贯通态 code_view 数括号（字符串/注释里的
            # 花括号不破坏循环体边界判定）
            for ch in codes[j]:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
            body = codes[j]
            if j > idx and depth > 0 and body and DB_RX.search(body):
                hits.append((j + 1, body[:100]))
            if depth <= 0:
                break
            j += 1
        rows.extend(("n_plus_one", rel, ln, sn) for ln, sn in hits[:3])
    return rows, lines


def scan_crate(root: Path) -> tuple[list[tuple[str, str, int, str]], dict[str, list[str]], int]:
    """返回 `(命中行, 每文件行集, 面大小)`。面由 `prod_face` 派生，不在此按目录名手抄。

    b191：采集面 = 根 crate + Cargo.toml 派生的全部 workspace 成员。根 crate 的 rel 保持
    `src/...`，所以上面 QUALIFIED 表的 `("src/...", 锚点)` 豁免**不失效**；成员 crate 的
    rel 带 `governance/`/`migration/` 前缀，既不与根 crate 的 `src/lib.rs` 撞进 `all_lines`
    字典，报告也直接可读。成员 src 缺失/面空由 workspace_prod_rust_files 逐个 FATAL。
    """
    # 根 crate 单独保留 MIN_FACE=250 下限；每个成员 crate 由 workspace_prod_rust_files
    # 逐个 fail-closed（src 缺失/面空 ⇒ FATAL）——不能因"整体面够大"就漏掉某个成员消失。
    require_volume(prod_rust_files(root), MIN_FACE, "Rust 生产码采集面（根 crate，rust_hygiene）")
    files = workspace_prod_rust_files(root)
    rows: list[tuple[str, str, int, str]] = []
    all_lines: dict[str, list[str]] = {}
    for rel, path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        one, one_lines = scan_text(rel, text)
        rows.extend(one)
        all_lines[rel] = one_lines
    return rows, all_lines, len(files)


def report(rows, all_lines, dst: Path) -> tuple[int, int, list[str]]:
    """分类汇总并落盘。

    **分布**类（`unwrap_expect` / `std_fs` / `regex_new` / `tokio_spawn` / `silent_ok`）
    的判定另有其面（Rust 形状锁 + `iflet_ok_scan` 零容忍），本工具只给数供跨批比差值，
    所以普通跑批的退出码恒 0。但有一件事**必须**判红：

    **「已定性豁免表」里本轮一条都没命中的条目**（`--gate-qualified`）。
    理由与 `backend-log-audit` / `click-failure-audit` 的"允许表未命中必须报撤销"同源：
    条目按 `(文件, 文本锚点)` 匹配，代码一改锚点就可能永远打不中——而"打不中的豁免"与
    "真被用到的豁免"在源码里逐字节同形，下一批读到 `已定性豁免 21 条` 会以为它们都活着。
    b89 实测这一支不是假想：`("src/handler/health_probes.rs", "fn writable_probe")` 的
    取证窗口是 ±10 行，而该函数在 b73/b88 之间长到 40 行，探针的 `std::fs::write`
    落到了第 **404** 行——锚点还在，豁免**已失效**，报出来的 `fs_outside_blocking` 两条
    正是它掉出去之后留下的。修法是把锚点改到被豁免的那一行本身（改文本必然失配 ⇒ 报红，
    这正是要的效果），而不是把窗口放宽。
    """
    classes = ["unwrap_expect", "regex_new", "regex_outside_lazy", "std_fs", "fs_outside_blocking",
               "silent_ok", "tokio_spawn", "spawn_unguarded", "n_plus_one"]
    open_rows, qualified_rows = [], []
    hit_keys: set[tuple[str, str]] = set()
    for name, rel, ln, sn in sorted(rows):
        reason = qualified_reason(rel, ln, sn, all_lines.get(rel, []), hit_keys)
        (qualified_rows if reason else open_rows).append((name, rel, ln, sn, reason or ""))
    unused = sorted(f"{f} :: {needle}" for (f, needle) in QUALIFIED if (f, needle) not in hit_keys)

    out = [f"## {name}: {sum(1 for r in open_rows if r[0] == name)}" for name in classes]
    out.append("")
    out += [f"{name}\t{rel}:{ln}\t{sn}" for name, rel, ln, sn, _ in open_rows]
    out.append("")
    out.append(f"## 已定性豁免 {len(qualified_rows)} 条 / 登记 {len(QUALIFIED)} 条"
               f"（理由即取证依据，改动相关代码后须复核该条是否仍成立）")
    out += [f"[Q] {name}\t{rel}:{ln}\t{reason[:150]}" for name, rel, ln, _sn, reason in qualified_rows]
    out.append("")
    out.append(f"## 未命中的已定性豁免 {len(unused)} 条（锚点已被代码改掉 ⇒ 必须逐条复核后改锚点或删除）")
    out += [f"[U] {u}" for u in unused]
    dst.write_text("\n".join(out), encoding="utf-8")
    return len(open_rows), len(qualified_rows), unused


#: `silent_iflet` 这一类**不在这里判**（b89 项 13 前后对照）：原先两把扫描器各有一份
#: "`if let Ok(..) = …await`"的窗口判据，而松的那一份只打印不判红 ⇒ 同一族缺陷有两个
#: 严格度，报告里读到的"0 处"来自较弱的那把。现在由 `iflet_ok_scan.py` 单源零容忍判定。
#: 口径差异见该文件顶部（含"Err 分支必须有可观测出口"的豁免形状）。


def _selftest() -> int:
    """判据自身的合成双向（前言 ⑥：反脆弱必须配真能转红的正控）。

    每类给**一对**"必须报 / 必须不报"，且夹具与真实树走同一条 `scan_text` 路径。
    本工具是**取证**工具（退出码对分布类判定恒 0），所以这一支自检是唯一能证明
    "六类刀口还活着"的载体——`rusthyg` 那一把门禁判的是"采集面没坏"，不是"码是干净的"。
    """
    checks = []

    def classes(src: str) -> set[str]:
        rows, _lines = scan_text("m.rs", src)
        return {r[0] for r in rows}

    # ① spawn_unguarded：三项（panic 隔离 / 超时 / helper）齐备与否
    got = classes("pub fn a() {\n    tokio::spawn(async move {\n        work().await;\n    });\n}\n")
    checks.append(("裸 tokio::spawn（无超时又无 panic 隔离）必须报 spawn_unguarded",
                   "spawn_unguarded" in got))
    checks.append(("同一条形状必须也进 tokio_spawn 分布面（否则差值失去分母）",
                   "tokio_spawn" in got))
    got = classes("pub fn a() {\n    spawn_tracked(label, budget, metrics, async move {\n"
                  "        work().await;\n    });\n}\n")
    checks.append(("走 spawn_tracked 的调用点不得报（超时与隔离发生在 helper 内）",
                   "spawn_unguarded" not in got))
    got = classes("pub fn a() {\n    tokio::spawn(async move {\n"
                  "        let r = AssertUnwindSafe(work()).catch_unwind().await;\n"
                  "        timeout(SECS, r).await;\n    });\n}\n")
    checks.append(("panic 隔离**与**超时齐备不得报（判据取'与'，与 Rust 形状锁同口径）",
                   "spawn_unguarded" not in got))
    got = classes("pub fn a() {\n    tokio::spawn(async move {\n        timeout(SECS, work()).await;\n    });\n}\n")
    checks.append(("只有超时、没有 panic 隔离 ⇒ 仍须报（只查其一就会各报一半）",
                   "spawn_unguarded" in got))
    # ② regex_outside_lazy
    got = classes('pub fn h() -> Regex {\n    Regex::new(r"^a").unwrap()\n}\n')
    checks.append(("Regex::new 不在 LazyLock/static 内必须报 regex_outside_lazy",
                   "regex_outside_lazy" in got))
    got = classes('static RX: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^a").unwrap());\n')
    checks.append(("LazyLock 内的 Regex::new 不得报（那是一次编译，不是每请求）",
                   "regex_outside_lazy" not in got))
    # ③ fs_outside_blocking
    got = classes('pub async fn h() {\n    let b = std::fs::read("x").unwrap();\n}\n')
    checks.append(("async 里裸 std::fs::read 必须报 fs_outside_blocking",
                   "fs_outside_blocking" in got))
    got = classes('pub async fn h() {\n'
                  '    let b = spawn_blocking(|| std::fs::read("x")).await.unwrap();\n}\n')
    checks.append(("spawn_blocking 内的 fs 不得报（阻塞不是缺陷，在 worker 上阻塞才是）",
                   "fs_outside_blocking" not in got))
    # ④ silent_ok
    got = classes("pub async fn h() {\n    let _ = flush().await;\n}\n")
    checks.append(("`let _ = …await` 必须报 silent_ok", "silent_ok" in got))
    # ⑤ n_plus_one
    got = classes("pub fn h(items: &[Id]) {\n    for it in items {\n        let one = find_by_id(it).await;\n    }\n}\n")
    checks.append(("循环体内的 find_by_id 必须报 n_plus_one", "n_plus_one" in got))
    got = classes("pub fn h(items: &[Id]) {\n    let all = find_by_ids(ids).await;\n"
                  "    for it in items { use(it); }\n}\n")
    checks.append(("批查后遍历不得报（否则真优化被算成缺陷）", "n_plus_one" not in got))
    # ⑥ 行级刀口三个方向（与 prod_face 的自检互补：这里判的是"分布类刀口会不会被注释/测试块骗"）
    got = classes("pub fn prod() {}\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn t() {\n"
                  "        let x: u8 = 1;\n        x.unwrap();\n    }\n}\n")
    checks.append(("`#[cfg(test)]` 块内的 unwrap 不得算生产缺陷", "unwrap_expect" not in got))
    got = classes("#[cfg(test)]\npub mod guard;\npub fn prod() {\n    let x = 1;\n    x.unwrap();\n}\n")
    checks.append(("声明形 `#[cfg(test)] mod x;` **之后**的生产码必须照判（b89 立案那一族）",
                   "unwrap_expect" in got))
    got = classes("// 反例长这样：tokio::spawn(async move { work().await; });\npub fn ok() {}\n")
    checks.append(("注释里的形状不得决定刀口（前言 ⑬）", not got))
    # ⑦ 已定性豁免表：锚点形状 + 生效路径 + 未命中对账（b89 新增，起因是窗口豁免静默失效）
    hp_file, hp_needle = ("src/handler/health_probes.rs", 'std::fs::write(&path, b"probe")')
    checks.append(("QUALIFIED 表必须以**被豁免那一行的文本**为锚点（函数名锚点 = 窗口一失效就静默放过）",
                   (hp_file, hp_needle) in QUALIFIED))
    near = "fn writable_probe(base: &Path) {\n" + f"    {hp_needle}\n" + "        .map_err(|e| e)?;\n}\n"
    rows_q, lines_q = scan_text(hp_file, near)
    hit_fs = [r for r in rows_q if r[0] == "fs_outside_blocking"]
    checks.append(("夹具必须真的产出 fs_outside_blocking 命中（否则下面两条是空跑）", bool(hit_fs)))
    reason = qualified_reason(hp_file, hit_fs[0][2], hit_fs[0][3], lines_q) if hit_fs else None
    checks.append(("锚点命中时该行必须被定性（豁免通道有生效路径）", bool(reason)))
    bogus = qualified_reason("src/service/no_such_service.rs", 1, "std::fs::read(p)", [])
    checks.append(("表外文件不得被误定性", bogus is None))
    # b264 反例：豁免锚点只出现在【注释】里时不得洗绿真违规（原实现用原始行 window，
    # 注释里的锚点串能给任意真违规背书，端到端复现坐实）。真违规行本身不含锚点。
    comment_anchored = (
        "fn writable_probe(base: &Path) {\n"
        f"    // 这里举例说明：{hp_needle} 是合法形态\n"
        "    // 注释里的锚点串不应给下面这条真违规背书\n"
        "    let p = base.join(\"x\");\n"
        "    std::fs::write(&p, b\"real-violation\").map_err(|e| e)?;\n"
        "}\n"
    )
    rows_ca, lines_ca = scan_text(hp_file, comment_anchored)
    hit_ca = [r for r in rows_ca if r[0] == "fs_outside_blocking"]
    checks.append(("注释锚点夹具必须真产出违规命中（否则下一条空跑）", bool(hit_ca)))
    checks.append((
        "注释里的豁免锚点不得洗绿真违规（window 必须走代码视图，b264）",
        bool(hit_ca) and qualified_reason(hp_file, hit_ca[0][2], hit_ca[0][3], lines_ca) is None,
    ))
    # **窗口失效**那一族（b89 真事故）：原先的锚点是 `fn writable_probe`（函数签名行），
    # 而被豁免的代码在 20 行之后 ⇒ 匹配不上 ⇒ 豁免**静默死亡**，掉出来的两条看起来像新缺陷。
    # 这里临时挂一条同款"窗口型"锚点，用两个距离把"窗口内豁免 / 窗口外必须报红"钉住；
    # 跑完必须还原（finally），否则 QUALIFIED 表被自检污染，下一轮的真树判定就多一条废条目。
    probe_key = ("src/handler/health_probes.rs", "fn writable_probe")
    QUALIFIED[probe_key] = "夹具：窗口型锚点，只在签名行 ±10 行内生效"
    try:
        far = ("fn writable_probe(base: &Path) {\n" + ("    let _ = 1u8;\n" * 24)
               + "    std::fs::write(&p, b\"probe\")\n        .map_err(|e| e)?;\n}\n")
        rows_far, lines_far = scan_text(hp_file, far)
        hit_far = [r for r in rows_far if r[0] == "fs_outside_blocking"]
        checks.append(("反证夹具必须真产出远端命中（否则下一条是空跑）", bool(hit_far)))
        checks.append(("窗口型锚点在 25 行之外时**不得**豁免（失效方向必须是报红，不是放过）",
                       qualified_reason(hp_file, hit_far[0][2], hit_far[0][3], lines_far) is None))
        close = ("fn writable_probe(base: &Path) {\n    let _ = 1u8;\n"
                 "    std::fs::write(&p, b\"probe\")\n        .map_err(|e| e)?;\n}\n")
        rows_close, lines_close = scan_text(hp_file, close)
        hit_close = [r for r in rows_close if r[0] == "fs_outside_blocking"]
        checks.append(("同一条锚点在窗口内时必须豁免（证明上一条红的是距离，不是形状）",
                       bool(hit_close)
                       and qualified_reason(hp_file, hit_close[0][2], hit_close[0][3], lines_close) is not None))
        # 未命中对账通道：窗口外的锚点必须被点名（事故当时缺的就是这句话）
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            _o, _q, unused_far = report(rows_far, {hp_file: lines_far}, Path(td) / "o.txt")
            checks.append(("窗口失效的锚点必须进「本轮未命中」清单",
                           f"{probe_key[0]} :: {probe_key[1]}" in unused_far))
            _o2, _q2, unused_none = report([], {}, Path(td) / "o2.txt")
            checks.append(("正控：一条都没命中时全部登记条目都要点名（不得回空集打 OK）",
                           len(unused_none) == len(QUALIFIED)))
    finally:
        del QUALIFIED[probe_key]
    checks.append(("夹具必须还原（QUALIFIED 表不得被自检污染）", probe_key not in QUALIFIED))

    # ⑧ 端到端回归锁（b191）：workspace 成员 crate 里的裸 spawn 必须被 `scan_crate` 抓到。
    #    这是"缺陷形态"的变异证据：把 scan_crate 改回 `prod_rust_files(root)`，
    #    成员 victim 立即逃过采集面，本条转红（单源面仍 ≥250，体量下限不会先 FATAL）。
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        (ws / "src").mkdir()
        (ws / "Cargo.toml").write_text('[workspace]\nmembers = ["member"]\n', encoding="utf-8")
        (ws / "src" / "lib.rs").write_text("pub mod f0;\n", encoding="utf-8")
        for n in range(249):  # 根 crate 补满 250 个文件，确保测的是"成员是否进面"而非体量下限
            (ws / "src" / f"f{n}.rs").write_text("fn f() {}\n", encoding="utf-8")
        (ws / "member" / "src").mkdir(parents=True)
        (ws / "member" / "src" / "lib.rs").write_text(
            "pub fn bad() {\n"
            "    tokio::spawn(async move { work().await; });\n"
            "}\n", encoding="utf-8")
        rows, _lines, face = scan_crate(ws)
        checks.append(("端到端：workspace 成员 crate 里的裸 spawn 必须被 scan_crate 抓到",
                       any(r[1] == "member/src/lib.rs" and r[0] == "spawn_unguarded" for r in rows)))
        checks.append(("端到端：成员文件必须计入面大小（根 250 + 成员 1 = 251）", face == 251))

    # b215：跨行 raw 串续行里的文档示例不是代码（code_of 的 raw 跨行状态）。
    # 此前 code_of 逐行词法把 raw 续行的 tokio::spawn 当真代码 ⇒ spawn_unguarded 假红。
    raw_doc = (
        "pub fn a() {\n"
        "    let doc = r#\"示例开始\n"
        "    tokio::spawn(async { risky() }) 无守卫\n"
        "    结束\"#;\n"
        "}\n"
    )
    checks.append(("b215 跨行 raw 串续行里的 spawn 文档不得当真代码（假红）",
                   "spawn_unguarded" not in classes(raw_doc)))
    checks.append(("b215 正控：真裸 spawn 仍须报（防一律洗白）",
                   "spawn_unguarded" in classes(
                       "pub fn a() {\n    tokio::spawn(async { risky() });\n}\n")))

    # b219 候选 4（假绿）：spawn 闭包里只有字符串形式的 `catch_unwind(` / `timeout(`，
    # 不得被当成真隔离而洗绿（字符串文本不是代码）。
    checks.append(("b219：字符串里的 catch_unwind/timeout 不得骗过隔离判据（裸 spawn 必报）",
                   "spawn_unguarded" in classes(
                       'pub fn f() {\n    tokio::spawn(async move {\n'
                       '        let a = "catch_unwind(";\n        let b = "timeout(";\n'
                       '        do_work();\n    });\n}\n')))
    # b219 正控：真隔离仍须不报（方向不能反）
    checks.append(("b219 正控：真 catch_unwind + timeout 仍须不报",
                   "spawn_unguarded" not in classes(
                       'pub fn f() {\n    tokio::spawn(async move {\n'
                       '        let r = AssertUnwindSafe(work()).catch_unwind().await;\n'
                       '        timeout(SECS, r).await;\n    });\n}\n')))

    bad = [d for d, ok in checks if not ok]
    if bad:
        print("HYG_SYNTH_FAIL:")
        for d in bad:
            print(f"  · {d}")
        return 1
    print(f"HYG_SYNTH_OK {len(checks)} 条双向（四类形状各有'必报/不报'一对，"
          "刀口的注释/测试块/声明形三个方向都钉住，QUALIFIED 通道正反查各一条）")
    return 0


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return _selftest()
    positional = [a for a in argv if not a.startswith("-")]
    root = Path(positional[0]).resolve() if positional else DEFAULT_ROOT
    dst = Path(positional[1]).resolve() if len(positional) > 1 else DEFAULT_OUT
    rows, all_lines, face = scan_crate(root)
    open_n, qual_n, unused = report(rows, all_lines, dst)
    print(f"面 {face} 个文件（下限 {MIN_FACE}）/ open {open_n} / qualified {qual_n} -> {dst}")
    if unused:
        print(f"⚠ 已定性豁免表 {len(QUALIFIED)} 条里有 {len(unused)} 条本轮**一条都没命中**"
              "（锚点已被代码改掉；条目与「真在用的豁免」在源码里逐字节同形，"
              "只有对账能区分）：")
        for u in unused:
            print(f"  · {u}")
    if "--gate-qualified" in argv:
        # 这一把判的是"豁免表还活着吗"，不是"码干净吗"——后者由 iflet_ok_scan 与 Rust 形状锁判。
        return 1 if unused else 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
