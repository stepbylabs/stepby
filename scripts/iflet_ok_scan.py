#!/usr/bin/env python3
r"""判据：异步 `Result` 的 **Err 分支不得被静默折叠**（`if let Ok(..)` / `let Ok(..) = … else` / `&& let Ok(..) = …await` 链式）。

# 判的是什么形状

```rust
if let Ok(Some(row)) = db.query_one_raw(…).await { … }      // Err ⇒ 什么都不发生，日志一条没有
let Ok(keys) = store.scan(&pattern, None).await else { return; };  // Err ⇒ 静默返回
if !ids.is_empty()
    && let Ok(rows) = SysUser::find()….all(&self.db).await   // Err ⇒ 整个 if 不执行，同样静默
{ … }
```
三种写法在语义上是同一件事：**把"操作失败"折成"没有值/跳过"**。写路径上等价于唯一性校验
静默通过（SCIM externalId 重复入库），读路径上等价于配置缺失回落到默认值，旁路路径上等价于
"缓存失效失败而运维看不见"。它比 `let _ = …await` 更隐蔽，因为代码**看起来有分支处理**。

判据不是"见到这行就红"：Err 分支里有可观测出口（`tracing::` / `log::` / 造 `Err(…)` 上抛 /
`record_outbound` 指标）就算合法——本仓 `sys_web_hook_service.rs` 的投递闸两处正是这一类
（闸关闭 ⇒ WARN + return，是有意的背压语义）。所以形状规则是

    Err 分支必须**至少有一个**可观测出口；`if let Ok(..) = …await` 且没有 `else` ⇒ 必红。

# 链式支为什么必须单独有刀口（b152 立案）

前两条正则原本都是**行首锚定**（`^\s*if\s+let\s+Ok(` / `^\s*(?:let|else\s+let)\s+Ok(`）。
Rust 2024 的 let-chain 把 `&& let Ok(..) = EXPR` 写在**单独一行**上，于是链式写法
**一行都不匹配**——判据照常打 0 而真实树里**曾**有一个静默折叠的站点
（`src/service/sys_report_board_service.rs` 的看板在线数：一次 DB 故障被读成"这些旧会话
都不在本租户"，在线数静默变短、日志一条没有，静默了三批；b152 已按根修，
读取收回 `repository::sys_user::find_tenant_ids_by_user_ids` 单一事实源并改走
`common::session_owner::LegacyOwnerLookup` 结局类型）。
同批实测生产码 `&& let Ok(` 共 **23 处**，其中条件本体含 `.await` 的 **1 处**（就是那枚缺陷），
其余 22 处是同步 `from_str` / `parse::<i64>()` / `HeaderValue::from_str`——
**"没有 async 故障面"这一维不能靠扩大刀口去抓**：链式支的 `.await` 检查必须**只从链那一行
起算**到 `{` 为止。把整条 `if` 的首行并进来会让 `if let Some(raw) = redis_get(&key).await
&& let Ok(tid) = raw.parse::<i64>()` 这类**同步**写法被邻行的 `.await` 洗成违规（误报一片，
结局是被人放宽——前言 ⑯(c)）。同步 `Err`（解析失败 ⇒ 回落取真值 / 不加头 ⇒ 401）在本仓是
**有意的 fail-closed 方向**，不在本族。

# 为什么这一把此前"恒绿"

四处独立缺陷叠加，每一处都足以让它永远打 0：

1. **默认 ROOT 取 `process.cwd()`**，而 `run-gates.py` 用 cwd=仓根调用
   `python scripts/iflet_ok_scan.py`（不带参数）⇒ `rel.startswith("src/…")` 一条都匹配不上
   ⇒ **面 = 0 个文件**，打印 `TOTAL if-let-Ok-with-await = 0`、退出码 0。b89 实测：
   `ROOT=.` 面内 0 个文件，`ROOT=stepby-axum` 面内 251 个（旧清单口径）。
2. **面按目录名手抄**（11 项），`initialize/`、`router/`、`entity/` 等 8 个生产目录不在面内。
3. **行级刀口在"声明形"属性上退化成"属性行→文件末尾"**：`src/handler/mod.rs` 第 4 行
   `#[cfg(test)] pub mod api_contract_guard;`（后面没有 `{`）把它之后 61 行生产声明全判成测试码。
4. **b152：刀口行首锚定 ⇒ 链式写法一行都不匹配**（前两条正则都以 `^\s*(if|let)` 开头）。
   这一处比前三处更坏：前三处是"整把尺恒 0"，人还能从"0 个文件"的横幅看出来；
   这一处面正常、其余两支照常报红，唯独链式那族**安静**——所以它单独配了
   `⑫–⑰` 六组用例，其中 ⑮ 专门钉"邻行的 `.await` 不得把同步链式洗成违规"，
   ⑯ 把同一批补上的 `} else if let Ok(..)` 行首变体也签在面上。

采集面与行级刀口现在**只有一份实现**：`scripts/prod_face.py`（立案证据、真实文件正控与
体量下限都在那里）。本文件因此从"取证脚本"升级为**零容忍门禁**（退出码 1 = 有静默折叠），
并按前言 ⑥ 配 `--selftest` 双向（含"合法豁免必须不报"的正控，否则退化成"永远放行"）。

用法：
    python scripts/iflet_ok_scan.py [crate根]      # 缺省 = 脚本位置反推的 stepby-axum
    python scripts/iflet_ok_scan.py --selftest
"""

import re
import sys
from pathlib import Path

# Windows 控制台默认 GBK：本判据的输出全是中文 ⇒ 不先切 UTF-8 就会在第一条 print 上抛
# `UnicodeEncodeError`，"门禁发现问题"退化成"门禁自己崩了"（N-11，
# 现由 `scripts/py_console_discipline.py` 常驻判；两种合规写法：`reconfigure` 或 `TextIOWrapper`）。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
from lib.rust_lex import rust_mask_noise  # noqa: E402  （b217：LOUD 判定的字符串抹除单一来源）
from prod_face import (  # noqa: E402  （采集面与行级刀口的唯一来源）
    close_of_block,
    code_view,
    in_prod,
    prod_rust_files,
    prod_spans,
    require_volume,
    workspace_prod_rust_files,
)

#: 默认输入**从脚本位置反推本仓根**（前言 ②：不得写死任何副本树，也不得赌启动目录）。
DEFAULT_ROOT = _HERE.parent / "stepby-axum"
#: 采集面下限 = 250（b312 校正表述）：393 是 b89 当时的断面历史值，不是门禁阈值——
#: 低于 MIN_FACE 才 FATAL（"扫不到文件"不得读成"没有缺陷"）；真树随重构增长（b312 实测 559），
#: 注释不再声称"低于 393 即红"（那与 MIN_FACE=250 的实际判据矛盾，数字漂移）。
MIN_FACE = 250

#: `Ok` 的可选限定形态（b290 立、b311 补全）：Rust 允许 `Ok::<_, E>(v)`（turbofish）与
#: `Result::Ok(v)`（路径限定），两者与裸 `Ok(v)` 语义完全相同——吞掉 Err 的缺陷也完全相同。
#: 旧判据只认裸 `Ok(` ⇒ 合法 Rust 写法整族逃逸。当前真实树 0 处，但与 b152 补链式分支同理：
#: 零容忍门禁不因"今天没有"留洞，留洞的结局是下次有人这么写时照常绿。
#:
#: b311（主审探针实证的漏判）：旧式 `(?:Result::)?Ok(?:::<[^>]*>)?` 只认零或一个 `Result::`
#: 前缀、且 turbofish 只跨一个不含 `>` 的 `<...>`，于是三类合法形态静默假绿：
#:   - `std::result::Result::Ok(v)` / `core::result::Result::Ok(v)`（全路径限定，两段以上）
#:   - `Ok::<_, Vec<AppError>>(v)`（嵌套泛型，"错误类型"是容器时极常见）
#: 统一改为「0+ 段 `Ident::` 前缀 + `Ok` + 0/1 个可嵌套 turbofish」。嵌套深度用两层显式
#: 展开（覆盖 `Vec<E>` / `Result<E, F>`），不引入递归——再深的写法极罕见且需人工评估。
_IDENT_SEG = r"(?:[A-Za-z_]\w*::)*"
_TURBO = r"(?:::<[^<>]*(?:<[^<>]*>[^<>]*)*>)?"
OK_HEAD = rf"(?:{_IDENT_SEG}Ok){_TURBO}"
#: 行首的 `if let Ok(..)`，**以及** `} else if let Ok(..)`（b152 补：后者此前也在刀口之外——
#: 它的 Err 分支同样结构上不存在，而 `\s*if` 的锚定看不见行首那个 `}`）。
IF_LET = re.compile(
    rf"^\s*(?:\}}\s*)?else\s+if\s+let\s+{OK_HEAD}\(|^\s*if\s+let\s+{OK_HEAD}\("
)
LET_OK = re.compile(rf"^\s*(?:let|else\s+let)\s+(?:mut\s+)?{OK_HEAD}\(")
#: 链式支（b152）：`&& let Ok(..)` 写在**单独一行**上 ⇒ 上面两支（行首锚定）一行都匹配不到。
#: 必须用 `search` 而不是 `match`：链的语法位置本来就不在行首。
CHAIN = re.compile(rf"&&\s+let\s+(?:mut\s+)?{OK_HEAD}\(")
#: Err 分支里的**可观测出口**：日志、上抛的错误值、出站指标。
#: b311（主审探针实证的假红）：旧式只认带路径限定的 `tracing::warn!` / `log::warn!`，
#: 但 Rust 常规写法是 `use tracing::{info, warn};` 之后直接 `warn!(...)`（语义完全相同）。
#: 真实树 `handler/ws_handler.rs:26` 就是这种导入式写法。补入 `\b(?:warn|error|... )!`：
#: `rust_mask_noise` 已抹字符串字面量，不会把 `"log:: failed"` 这类文本当出口；
#: `\bname!` 也不会误匹配 `debug_assert!`（`debug` 后跟 `_` 不是 `!`）。
LOUD = re.compile(
    r"tracing::|\blog::|return Err|Err\(AppError|Err\(ServiceError|\bbail!|record_outbound|metrics::"
    r"|\b(?:warn|error|info|debug|trace|event)!"
)


def _header_and_body_open(lines, start_idx, codes):
    """返回 `(语句头, 顶层 `{` 所在行)`；圆括号深度为 0 时遇到的第一个 `{` 即语句体开头。

    语句头里保留 `&& let …` 守卫与 `else` 文本，判据据此分辨两种形状。
    找不到（文件截断/宏形状）返回 `(None, None)` ⇒ **不报**（认不出形状不得编一条红，
    但也不会把这一族静默吞掉：`--selftest` 钉住了两种已知形状都能被解析）。

    b219：`codes` 是全文一次推进的代码视图（块注释/raw 跨行态贯通）。块注释里的 `//`
    会吞掉语句体的 `{`（假绿），块注释里的整段 if-let 会被当真语句头（假红）——两种
    都只能靠消费贯通态的 code_view 解决，不能在此重新逐行 code_of。
    """
    depth = 0
    parts: list[str] = []
    for j in range(start_idx, min(start_idx + 14, len(lines))):
        cur = []
        for ch in codes[j]:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "{" and depth <= 0:
                parts.append("".join(cur))
                return " ".join(" ".join(parts).split()), j
            cur.append(ch)
        parts.append("".join(cur))
    return None, None


def _block_is_loud(lines, open_idx, codes):
    """`{` 所在行到其配对闭行之间是否有可观测出口。

    b217 P2：旧实现 `LOUD.search(code_of(line))` 里 `code_of` **保留字符串字面量内容**
    （b193 故意如此，避免字符串内 `//` 误截），于是 else 块里只要有一句
    `let m = "log:: failed";` 这样的文本，就会被当成"有可观测出口"放过静默 Err——
    字符串被误当代码。改用 `lib.rust_lex.rust_mask_noise` 把整个块的字符串/字符/
    raw string/注释全置空格后再搜 LOUD，与 config_parity / pg_placeholder 单一事实源。
    """
    end = close_of_block(lines, open_idx, codes)
    block = rust_mask_noise("\n".join(lines[open_idx : end + 1]))
    return bool(LOUD.search(block))


def _first_close(lines, start_idx, codes):
    """成功体的闭合行 + 该行是否又开了一个块（即 `} else {`）。

    必须**逐字符**走到深度归零就返回：`close_of_block` 会把 `} else {` 的 `}` 与 `{`
    算在同一行上继续走，于是返回的是 *else 块* 的闭合行——判据就分不清"有 else 但空着"
    和"根本没有 else"，b89 自检 ② 实测正是这样把合法豁免判成红。

    b219：`codes` 是全文贯通态代码视图。raw 续行里的 `} else {`（raw 文档示例）不得
    被当真 else 块而放过静默 Err（候选 3 假绿）⇒ 必须消费贯通态 codes。
    """
    depth, started = 0, False
    for j in range(start_idx, len(lines)):
        code = codes[j]
        for pos, ch in enumerate(code):
            if ch == "{":
                depth += 1
                started = True
            elif ch == "}" and started:
                depth -= 1
                if depth == 0:
                    return (j, "{" in code[pos + 1:])
    return (max(len(lines) - 1, start_idx), False)


def scan_text(rel: str, text: str) -> list[tuple[str, int, str]]:
    """返回 `(文件, 行号, 片段)`：Err 被静默折叠的站点。"""
    lines = text.splitlines()
    spans = prod_spans(text)
    # b215→b219：一次按行推进 raw + 块注释跨行状态，产出**唯一** code view，
    # 主判据与三个辅助函数（_header_and_body_open / _first_close / _block_is_loud）
    # 全部消费这一份，消除"同一行 code_of 调多次、state 各算各的"口径漂移。
    # raw 续行文档示例不进代码面（假红），块注释里的 // 与整段代码也不进（假绿/假红）。
    codes = code_view(lines)
    rows = []
    #: 同一条语句只报一次（见下面的 `continue` 注释）
    reported_open: set[int] = set()
    for idx, raw in enumerate(lines):
        if not in_prod(spans, idx):
            continue
        code = codes[idx]
        is_if_let = bool(IF_LET.match(code))
        is_let_ok = bool(LET_OK.match(code))
        # 链式必须在前两支都没命中时才判：`if let Ok(..) = a.await && let Ok(..) = b.await`
        # 写在同一行时，语句头已经包含两处 `Ok` 匹配与 `.await`，报一次就够。
        is_chain = (not is_if_let) and (not is_let_ok) and bool(CHAIN.search(code))
        if not (is_if_let or is_let_ok or is_chain):
            continue
        header, body_open = _header_and_body_open(lines, idx, codes)
        if header is None or body_open is None:
            continue
        if body_open in reported_open:
            # 同一条语句里的第二个 `Ok` 匹配折进的是**同一个不存在的分支** ⇒ 只报一处，
            # 行号取语句首行（人照着提示改的是这一条语句，不是它的第二个条件）。
            continue
        if is_let_ok:
            # `let Ok(..) = EXPR else { BLOCK }`：只判**驱动匹配的表达式**里有没有 await，
            # 否则 `let Ok(x) = Handle::try_current()` 这类同步 Result（无 async 故障面）会被牵连。
            head = header.split(" else ")[0]
            if ".await" not in head:
                continue
            if not _block_is_loud(lines, body_open, codes):
                reported_open.add(body_open)
                rows.append((rel, idx + 1, code[:120]))
            continue
        # `if let Ok(..) = EXPR [&& 守卫] { BODY } [else { ERR_BLOCK }]`
        # 与链式 `&& let Ok(..) = EXPR { … }` **共用这一把尺**（同一句纪律写两遍就有两个
        # 严格度，前言 ㉘）：两者都没有 Err 分支的语法位置。
        # 唯一的差别是**起算点**：链式从 `&&` 那一行起算到 `{` 为止，于是
        # `if let Some(raw) = redis_get(&key).await` + `&& let Ok(tid) = raw.parse::<i64>()`
        # 这种**同步**链式不会被邻行的 `.await` 洗成违规（误报一片的判据结局是被放宽，⑯(c)）。
        if ".await" not in header:
            continue
        close_line, has_else_block = _first_close(lines, body_open, codes)
        if not has_else_block:
            # 没有 else ⇒ Err 分支结构上不存在，必红（这正是本判据立案的形状）
            reported_open.add(body_open)
            rows.append((rel, idx + 1, code[:120]))
            continue
        # `} else {` 同一行 ⇒ 从该行起算 else 块；块里没有可观测出口才算静默
        if not _block_is_loud(lines, close_line, codes):
            reported_open.add(body_open)
            rows.append((rel, idx + 1, code[:120]))
    return rows


def scan_crate(root: Path) -> tuple[list[tuple[str, int, str]], int]:
    # 采集面 = 根 crate + Cargo.toml 派生的全部 workspace 成员（b191）。
    # 旧实现 `prod_rust_files(root)` 只扫 root/src，成员 crate 的 if-let-Ok 永久逃过这把
    # 零容忍门禁；workspace_prod_rust_files 内对每个成员另有 fail-closed 校验
    # （src 缺失/面空 ⇒ FATAL），所以"整体面够大"掩盖不了某个成员整棵消失。
    # 根 crate 单独保留 MIN_FACE=250 下限；每个成员 crate 由 workspace_prod_rust_files
    # 逐个 fail-closed（src 缺失/面空 ⇒ FATAL）——不能因"整体面够大"就漏掉某个成员消失。
    require_volume(prod_rust_files(root), MIN_FACE, "Rust 生产码采集面（根 crate，iflet）")
    files = workspace_prod_rust_files(root)
    rows = []
    for rel, path in files:
        rows.extend(scan_text(rel, path.read_text(encoding="utf-8", errors="replace")))
    return rows, len(files)


# ---------------------------------------------------------------------------
# 自检：两种形状必须被抓、豁免形状必须不报（前言 ⑥：反脆弱必须配真能转红的正控）
# ---------------------------------------------------------------------------

def _selftest() -> int:
    checks = []

    def judge(src: str) -> int:
        return len(scan_text("m.rs", src))

    # ① `if let Ok(..) = …await` 无 else ⇒ 必红
    checks.append(("if-let Ok + await 且无 else 必须被抓", judge(
        "async fn f(db: &Db) {\n"
        "    if let Ok(Some(row)) = db.query_one_raw(sql).await {\n"
        "        use(row);\n"
        "    }\n"
        "}\n") == 1))
    # ② 有 else 且 else 里打日志 ⇒ 不得报（合法豁免由**结构**保证，不是靠清单）
    checks.append(("if-let Ok + else 分支里有 tracing ⇒ 不得报", judge(
        "async fn f(db: &Db) {\n"
        "    if let Ok(row) = db.query_one_raw(sql).await {\n"
        "        use(row);\n"
        "    } else {\n"
        "        tracing::warn!(\"查询失败\");\n"
        "    }\n"
        "}\n") == 0))
    # ③ 有 else 但 else 是空的 ⇒ 必须报（"写了 else"不等于"看得见"）
    checks.append(("if-let Ok + 空 else 必须被抓", judge(
        "async fn f(db: &Db) {\n"
        "    if let Ok(row) = db.query_one_raw(sql).await {\n"
        "        use(row);\n"
        "    } else {\n"
        "    }\n"
        "}\n") == 1))
    # ④ `let Ok(..) = …await else { return; }` ⇒ 必红（本仓实测的三处 perm cache 形状）
    checks.append(("let Ok + await + 静默 return 必须被抓", judge(
        "pub async fn invalidate(&self) {\n"
        "    let Ok(keys) = self.store.scan(&pattern, None).await else {\n"
        "        return;\n"
        "    };\n"
        "}\n") == 1))
    # ⑤ 同一形状但 else 里 WARN（sys_web_hook_service 的投递闸）⇒ 不得报
    checks.append(("let Ok + else 里有 WARN 不得报（背压是有意的）", judge(
        "pub async fn dispatch(&self) {\n"
        "    let Ok(_permit) = gate.acquire_owned().await else {\n"
        "        tracing::warn!(\"投递闸已关闭，跳过本次出站投递\");\n"
        "        return;\n"
        "    };\n"
        "}\n") == 0))
    # ⑥ 非 async 的 `let Ok(..) = 同步 Result else` 不在本族（无 async 故障面）⇒ 不得报
    checks.append(("let Ok + 无 await 不得报（判据不得扩成'见到 Ok 匹配就红'）", judge(
        "pub fn f() {\n"
        "    let Ok(rt) = tokio::runtime::Handle::try_current() else {\n"
        "        return;\n"
        "    };\n"
        "    use(rt);\n"
        "}\n") == 0))
    # ⑦ `if let Err(e) = …await` 是**显式分流**，正是本判据推荐的写法 ⇒ 不得报
    checks.append(("if let Err + await（显式分流）不得报", judge(
        "pub async fn f(&self) {\n"
        "    if let Err(e) = self.store.del(&keys).await {\n"
        "        tracing::warn!(\"删除失败: {e}\");\n"
        "    }\n"
        "}\n") == 0))
    # ⑧ 条件体跨多行（`.await` 与 `{` 不在同一行）也必须被抓——旧实现靠"行尾 `) {`"截窗口，
    #    真实缺陷 `src/initialize/oauth_sso.rs:267` 正是跨行写法
    checks.append(("跨行形状（await 在条件末尾、`{` 单独一行）必须被抓", judge(
        "async fn f(db: &Db) {\n"
        "    if let Ok(Some(row)) = db\n"
        "        .query_one_raw(Statement::from_string(backend, sql))\n"
        "        .await\n"
        "    {\n"
        "        use(row);\n"
        "    }\n"
        "}\n") == 1))
    # ⑨ 注释里的形状不得决定刀口（前言 ⑬）
    checks.append(("注释里的同款文本不得算成缺陷", judge(
        "// 旧写法：`if let Ok(row) = db.query(sql).await { … }` 会把 Err 折成没值\n"
        "pub fn g() {}\n") == 0))
    # ⑩ `#[cfg(test)]` 块内的同样形状不算生产缺陷（测试码允许偷懒）
    checks.append(("测试块内的形状不得算生产缺陷", judge(
        "pub fn prod() {}\n"
        "#[cfg(test)]\n"
        "mod tests {\n"
        "    #[tokio::test]\n"
        "    async fn t() {\n"
        "        if let Ok(x) = db.query(sql).await { use(x); }\n"
        "    }\n"
        "}\n") == 0))
    # ⑪ 声明形之后的生产码必须仍在视野内（b89 立案的 handler/mod.rs 那一族的联动正控）
    checks.append(("声明形 `#[cfg(test)] mod x;` 之后的违规必须被抓", judge(
        "#[cfg(test)]\n"
        "pub mod guard;\n"
        "pub async fn prod(db: &Db) {\n"
        "    if let Ok(row) = db.query(sql).await { use(row); }\n"
        "}\n") == 1))
    # ⑫ 链式 + await（b152 立案形状，逐行照抄被修掉的看板在线数）⇒ 必须被抓。
    #     这一条是整把尺"补了没有"的唯一证据：①–⑪ 全绿而链式看不见，就是静默三批的成因。
    checks.append(("链式 && let Ok + 跨行 await 必须被抓（b152 立案形状）", judge(
        "async fn f(&self, ids: &[i64]) {\n"
        "    if !ids.is_empty()\n"
        "        && let Ok(rows) = SysUser::find()\n"
        "            .filter(UserColumn::UserId.is_in(ids))\n"
        "            .all(&self.db)\n"
        "            .await\n"
        "    {\n"
        "        use(rows);\n"
        "    }\n"
        "}\n") == 1))
    # ⑬ 链式 + await 且 else 里 WARN ⇒ 不得报（Err 分支有可观测出口，与 ② 同一取向）
    checks.append(("链式 && let Ok + else 分支留痕 不得报", judge(
        "async fn f(&self) {\n"
        "    if self.enabled\n"
        "        && let Ok(rows) = q.all(&self.db).await\n"
        "    {\n"
        "        use(rows);\n"
        "    } else {\n"
        "        tracing::warn!(\"回查失败\");\n"
        "    }\n"
        "}\n") == 0))
    # ⑭ 链式 + await 但 else 空着 ⇒ 必须报（与 ③ 同一条：写了 else 不等于看得见）
    checks.append(("链式 && let Ok + 空 else 必须被抓", judge(
        "async fn f(&self) {\n"
        "    if self.enabled && let Ok(rows) = q.all(&self.db).await {\n"
        "        use(rows);\n"
        "    } else {\n"
        "    }\n"
        "}\n") == 1))
    # ⑮ **同步**链式不得被邻行的 `.await` 牵连（真实树 23 处链式里有 22 处是这个形状）。
    #     `.await` 必须只从链那一行起算——把整条 `if` 的首行并进来就是误报一片，
    #     而误报一片的判据最后被人放宽（前言 ⑯(c)）。这一条是链式支唯一的"不得误报"闸。
    checks.append(("同步链式（parse/from_str）不得被上一行的 await 洗成违规", judge(
        "pub async fn f(&self) {\n"
        "    if let Some(raw) = self.redis_get(&key).await\n"
        "        && let Ok(tid) = raw.parse::<i64>()\n"
        "    {\n"
        "        return Some(tid);\n"
        "    }\n"
        "    None\n"
        "}\n") == 0))
    # ⑯ `} else if let Ok(..) = …await` 的行首变体同样必须被抓（b152 补的第二个刀口洞）
    checks.append(("} else if let Ok + await 必须被抓", judge(
        "async fn f(&self) {\n"
        "    if self.enabled {\n"
        "        x();\n"
        "    } else if let Ok(rows) = q.all(&self.db).await {\n"
        "        use(rows);\n"
        "    }\n"
        "}\n") == 1))
    # ⑰ 链式写在同一行（rustfmt 对短条件就这么排）也必须被抓
    checks.append(("同行链式（if 守卫 && let Ok + await）必须被抓", judge(
        "async fn f(&self) {\n"
        "    if self.enabled && let Ok(rows) = q.all(&self.db).await {\n"
        "        use(rows);\n"
        "    }\n"
        "}\n") == 1))
    # b290：`Ok::<_, E>(..)` turbofish 与 `Result::Ok(..)` 路径限定与裸 Ok 同义，
    # Err 静默折叠的缺陷也完全相同——旧判据漏这两族合法 Rust 写法，必须各自有正控。
    checks.append(("b290：turbofish if let Ok::<_, E> + await 必须被抓", judge(
        "async fn f(&self) {\n"
        "    if let Ok::<_, AppError>(rows) = q.all(&self.db).await {\n"
        "        use(rows);\n"
        "    }\n"
        "}\n") == 1))
    checks.append(("b290：路径限定 if let Result::Ok + await 必须被抓", judge(
        "async fn f(&self) {\n"
        "    if let Result::Ok(rows) = q.all(&self.db).await {\n"
        "        use(rows);\n"
        "    }\n"
        "}\n") == 1))
    checks.append(("b290：链式 turbofish && let Ok::<_, E> 必须被抓", judge(
        "async fn f(&self) {\n"
        "    if self.enabled && let Ok::<_, AppError>(rows) = q.all(&self.db).await {\n"
        "        use(rows);\n"
        "    }\n"
        "}\n") == 1))
    # b311：全路径限定（std/core::result::Result::Ok）与嵌套 turbofish（Vec<E>）都是
    # 合法 Rust、与裸 Ok 同义——旧 OK_HEAD 漏这两族（主审探针实测假绿），必须各有正控。
    checks.append(("b311：全路径 std::result::Result::Ok 必须被抓", judge(
        "async fn f(&self) {\n"
        "    if let std::result::Result::Ok(rows) = q.all(&self.db).await {\n"
        "        use(rows);\n"
        "    }\n"
        "}\n") == 1))
    checks.append(("b311：全路径 core::result::Result::Ok 必须被抓", judge(
        "async fn f(&self) {\n"
        "    if let core::result::Result::Ok(rows) = q.all(&self.db).await {\n"
        "        use(rows);\n"
        "    }\n"
        "}\n") == 1))
    checks.append(("b311：嵌套 turbofish Ok::<_, Vec<E>> 必须被抓", judge(
        "async fn f(&self) {\n"
        "    if let Ok::<_, Vec<AppError>>(rows) = q.all(&self.db).await {\n"
        "        use(rows);\n"
        "    }\n"
        "}\n") == 1))
    # b311：导入式日志宏（`use tracing::{warn};` 后直接 `warn!()`）是合法可观测出口，
    # 与 `tracing::warn!()` 同义——旧 LOUD 只认带路径的，误报静默折叠（假红），不得报。
    checks.append(("b311：导入式 warn! 仍算合法出口（不得误报）", len(scan_text("m.rs",
        "use tracing::{warn};\n"
        "async fn f() {\n"
        "    if let Ok(v) = g().await { use(v); } else {\n"
        "        warn!(x);\n"
        "    }\n"
        "}\n")) == 0))
    checks.append(("b311：导入式 error! 仍算合法出口（不得误报）", len(scan_text("m.rs",
        "use tracing::{error};\n"
        "async fn f() {\n"
        "    if let Ok(v) = g().await { use(v); } else {\n"
        "        error!(x);\n"
        "    }\n"
        "}\n")) == 0))

    # b217 P2：LOUD 判据不得被字符串字面量骗过（"log:: failed" 是文本，不是可观测出口）。
    # ① 反控：else 块里只有含 `log::` / `tracing::` / `metrics::` 的字符串 ⇒ 静默折叠仍必红。
    silent_with_string = [
        "pub async fn f() {",
        "    if let Ok(v) = g().await { use(v); } else {",
        '        let m = "log:: failed tracing:: metrics:: return Err";',
        "    }",
        "}",
    ]
    silent_rows = scan_text("synth/iflet_string_noise.rs", "\n".join(silent_with_string))
    checks.append(("b217：字符串里的 log::/tracing::/metrics:: 不算可观测出口（静默 Err 必报）",
                   len(silent_rows) == 1))
    # ② 正控：else 块里真有 tracing::warn!() ⇒ 合法出口，必须不报（方向不能反）。
    loud_real = [
        "pub async fn f() {",
        "    if let Ok(v) = g().await { use(v); } else {",
        '        tracing::warn!("failed");',
        "    }",
        "}",
    ]
    loud_rows = scan_text("synth/iflet_real_log.rs", "\n".join(loud_real))
    checks.append(("b217：else 块真 tracing::warn! 仍算合法出口（不得误报）",
                   len(loud_rows) == 0))

    # ⑱ 端到端回归锁（b191）：workspace 成员 crate 里的静默折叠必须被 `scan_crate` 抓到。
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
            "pub async fn bad(db: &Db) {\n"
            "    if let Ok(row) = db.query(sql).await { use(row); }\n"
            "}\n", encoding="utf-8")
        rows, face = scan_crate(ws)
        checks.append(("端到端：workspace 成员 crate 里的静默折叠必须被 scan_crate 抓到",
                       any(r[0] == "member/src/lib.rs" for r in rows)))
        checks.append(("端到端：成员文件必须计入面大小（根 250 + 成员 1 = 251）", face == 251))

    # b215：跨行 raw 串续行里的文档示例不是代码（code_of 的 raw 跨行状态）。
    raw_doc = (
        "pub fn a() {\n"
        "    let doc = r#\"示例开始\n"
        "    if let Ok(x) = f().await { }\n"
        "    结束\"#;\n"
        "}\n"
    )
    checks.append(("b215 跨行 raw 串续行里的 if-let 文档不得当真代码（假红）",
                   not scan_text("m.rs", raw_doc)))
    checks.append(("b215 正控：真静默折叠 if-let 仍须报（防一律洗白）",
                   bool(scan_text("m.rs",
                       "pub fn a() {\n    if let Ok(x) = f().await { work(); }\n}\n"))))

    # b219 候选 1（假绿）：块注释里的 `//`（URL）吞掉语句体的 `{`，静默 Err 逃过判据。
    checks.append(("b219：块注释内 `//` 不得吞掉 `{`（静默 Err 必报）",
                   len(scan_text("m.rs",
                       "pub async fn f() {\n"
                       "    if let Ok(x) = f().await /* see http://docs */ {\n"
                       "        do(x);\n    }\n}\n")) == 1))
    # b219 候选 2（假红）：块注释内的整段 if-let 文档示例不是生产代码。
    checks.append(("b219：块注释内的 if-let 示例不得当真代码（假红）",
                   not scan_text("m.rs",
                       "/*\nif let Ok(x) = f().await {\n    do_something();\n}\n*/\n"
                       "pub fn prod() {}")))
    # b219 候选 3（假绿）：raw 续行里的 `} else {` 文档示例被当真 else 块而放过静默 Err。
    checks.append(("b219：raw 续行里的 `} else {` 不得当真 else 块（静默 Err 必报）",
                   len(scan_text("m.rs",
                       'pub async fn f() {\n    if let Ok(x) = f().await {\n'
                       '        let doc = r#"\n} else {\n    tracing::info!("seen");\n"#;\n'
                       '    }\n}')) == 1))

    bad = [d for d, ok in checks if not ok]
    if bad:
        print("IFLET_SYNTH_FAIL:")
        for d in bad:
            print(f"  · {d}")
        return 1
    print(f"IFLET_SYNTH_OK {len(checks)} 条双向（折叠形状 if-let / let-else / 链式 / else-if 各自必抓、"
          "四类合法形状（留痕 else、显式 Err 分流、同步 Result、同步链式）各自不报、"
          "跨行/注释/测试块/声明形四种刀口形状各自有正控）")
    return 0


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return _selftest()
    positional = [a for a in argv if not a.startswith("-")]
    root = Path(positional[0]).resolve() if positional else DEFAULT_ROOT
    rows, face = scan_crate(root)
    for rel, ln, sn in rows:
        print(f"{rel}:{ln}\t{sn}")
    print(f"面 {face} 个文件 / Err 静默折叠站点 = {len(rows)}")
    if rows:
        print("↑ 每个 async Result 的 Err 分支必须有一个可观测出口（tracing/log/上抛/指标），"
              "或改成 `match`/`if let Err(e) = …` 显式分流")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
