#!/usr/bin/env python3
"""Rust 生产码**采集面**的唯一来源：文件级 + 行级（b89 项 13）。

# 立的案（两处都是实测，不是推断）

## ① 文件级：目录清单按名字手抄，8 个生产目录一个判据都没扫过

`rust_hygiene_scan.py` / `iflet_ok_scan.py` / `b71_scan.py` 三把扫描器各自内联了同一份
`ALLOW = ("src/service/", "src/handler/", ...)` 十一项目录清单——三份文本必然漂移，
而漂移的方向已经发生了：实测 `stepby-axum/src` 下有 20 个目录，清单只覆盖 11 个，
**8 个生产目录 + 7 个 `src/*.rs` 散文件一个判据都没扫过**：

    bin(1) config(4) db(5) entity(67) initialize(10) jwt(2) observability(4) router(50)
    + docs.rs / embedded_assets.rs / lib.rs / logger.rs / main.rs / state.rs

旧面 250 个文件，本模块派生的面 **393** 个（+143）。`entity` 与 `router` 加起来 117 个
文件不在面内不是抽象风险：`iflet_ok_scan` 判的是"`if let Ok(..) = …await` 把故障折成没值"，
而补面后**当场报出 4 处**（其中 3 处在从未被扫过的 `initialize/`、`service/` 深水区）。
测试形状同样**不靠名字识别**：`src/lib.rs:78` 的 `#[cfg(test)]` + `mod integration_tests;`
加 `integration_tests/mod.rs` 的存在，才是"整个子树都是测试码"的事实来源。

## ② 行级：找不到闭合花括号就退化成"属性行 → 文件末尾"

`src/handler/mod.rs` 第 4-5 行写的是

    #[cfg(test)]
    pub mod api_contract_guard;     ← 声明，不是块，后面没有 `{`

旧刀口（三把扫描器同一份代码）从属性行起做花括号配对，找不到闭合 ⇒ 末行取文件末尾
⇒ 该文件 **74 行里 61 行**（全部 `pub mod` / `pub use` 生产声明）从未被任何卫生判据看过。
全仓实测：**10 个文件、337 行生产码**被这样静默剔出判据视野，其中包括
`src/service/acme_service.rs`(78) / `event_outbox_service.rs`(65) /
`initialize/rate_limit.rs`(51) / `common/upload_scan.rs`(43) / `initialize/mod.rs`(10)。
反向还有一处：`"test" in 属性行` 把 `#[cfg(not(test))]`（**生产构建里正好编译这一支**）
也当成测试码。同一批修正 299 行"块闭合行算早了"的误判（`common/datetime.rs` 277 行，
测试块的闭合被字符串里的 `}` 提前撮合）。

这与本仓前言 ⑯(b)「扫描器的目标面必须跟着事实走」、⑬「刀口只能落在代码上，
不得被注释文本决定，且必须有'输入没坏'的实测断言」是同一条纪律——
b82 已经为 e2e 侧改过一次（补 `modules/` 目录），Rust 侧这三把当时没一起收。

# 取向

面**由文件系统派生**：`src/` 下的每个目录都在面内；排除只由**声明**派生。
两个级别的方向是同一条：**宁可多扫（可能误报，人一眼看得出来并改判据），
绝不静默少扫（绿得看不出来）**。另附体量下限：面小到一定程度说明采集本身坏了，
必须响亮失败而不是"没命中"。

用法：

    from prod_face import prod_rust_files, require_volume, prod_spans, in_prod, code_of
    files = prod_rust_files(ROOT)          # [(相对 ROOT 的 posix 路径, Path), ...]
    require_volume(files, minimum=250, what="Rust 生产码采集面")
    spans = prod_spans(text)               # 行级：只剔确定测试专用的块/声明
    for i, line in enumerate(text.splitlines()):
        if in_prod(spans, i): …

自检：`python scripts/prod_face.py --selftest`（合成夹具双向 + 真实文件正控，不读库）。
"""

import os
import re
import sys
from pathlib import Path
from typing import NoReturn

# b214：Rust 块注释词法单一事实源——保证作为脚本直跑与被 import 两种情况下 lib 都可见。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.rust_lex import (  # noqa: E402
    _is_one_char_literal,  # b228 同类横查 F1：字符字面量判据单一事实源
    rust_mask_noise,  # b253 F-C：全文词法掩码（能处理跨行字符串里的花括号）
    selftest as rust_lex_selftest,
)

# GBK 控制台下打印中文必须先换 UTF-8（N-11，`py_console_discipline.py` 常驻判这一条）。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC_DIRNAME = "src"


def fatal(msg: str) -> NoReturn:
    """口径坏了 ⇒ **[FATAL] + EXIT=2（UNRUN）**，不是 FAIL(1)。

    区分是必须的：`EXIT=2` 在 `run-gates.py` 的三态汇总里记 UNRUN 且整体非零，
    语义是"本轮不作数"（判据读不到输入）；`EXIT=1` 的语义是"代码里有缺陷"。
    把"采集面读不到"报成 1，下一批就会去"修代码"——而真正要修的是判据的输入
    （前言 ⑨「错误提示把人支使去把事实签反」在退出码面上的形状）。
    """
    print(f"[FATAL] {msg}", file=sys.stderr)
    raise SystemExit(2)

#: 测试形状**只由声明派生**，不再有名字清单。
#: 原来三把扫描器各抄一份目录名清单（`iflet_ok_scan` 还比另两把多一条 `fuzz_invariants`
#: ——同一族形状在三把刀上给出三种结论，正是"两份实现必漂"的实证），而名字规则永远
#: 落后于事实：本仓两种测试形状（目录形 `src/integration_tests/`、文件形
#: `src/common/fuzz_invariants.rs`）都能从 `#[cfg(test)] mod NAME;` 读出来，
#: 且只有声明文件（`mod.rs`/`lib.rs`/`main.rs`）里的声明才算数。

#: 生产码里合法的 `#[cfg(...)]` 测试模块声明形状（与 `common::prod_scan` 的 Rust 侧刀口同口径：
#: 属性行必须逐字符等于 `#[cfg(test)]`，`#[cfg(all(test, feature = "x"))]` 一律不排除——
#: 方向必须是"宁可多要求一次扫描"，绝不能把真生产文件静默剔出采集面）。
#:
#: **可见性限定符必须一起认**：本仓三种都出现过——`pub mod test_support;`、
#: `pub(crate) mod prod_scan;`、裸 `mod tests;`。b89 第一版只认 `pub? mod`，于是
#: `src/common/prod_scan.rs`（形状锁自己的夹具实现，测试专用）留在采集面里，
#: `rust_hygiene_scan` 当场报出它两条 `fs_outside_blocking` ——
#: **采集面坏了，最先叫的是判据自己**（前言 ⑬"锁的输入非空且形状对"在反方向上的那一面）。
_TEST_MOD_DECL = re.compile(
    r"^\s*(?:pub(?:\s*\([^)]*\))?\s+)?mod\s+([A-Za-z_][A-Za-z0-9_]*)\s*;"
)
_TEST_ATTR = "#[cfg(test)]"


def test_module_map(root: Path):
    """按**声明**派生的测试模块：`{声明所在目录(相对 root 的 posix): {模块名}}`。

    文件系统里有两种测试形状，都必须由声明而非名字推出（b84 实测：只改测试文件的空白，
    按名字排除的规则就落后于事实）：

    - 目录形：`src/lib.rs` 写 `#[cfg(test)] mod integration_tests;` ⇒ 模块 `src/integration_tests/`
    - 文件形：`src/mod_fixture.rs` 写 `#[cfg(test)] mod fixture;` ⇒ 模块 `src/fixture.rs`

    刀口与 Rust 侧 `common::prod_scan::test_only_module_files` 同口径：属性行必须**逐字符**
    等于 `#[cfg(test)]`；`#[cfg(all(test, feature = "x"))]`、`#[cfg(not(test))]` 与**无属性**的
    `mod tests;` 一律不排除——方向必须是"宁可多扫一遍测试码"，
    绝不能把真生产文件静默剔出采集面（那是假绿方向）。
    """
    out = {}
    src = root / SRC_DIRNAME
    if not src.is_dir():
        return out
    for declaring in sorted([p for p in src.rglob("*.rs") if p.name in ("mod.rs", "lib.rs", "main.rs")]):
        dirkey = declaring.parent.relative_to(root).as_posix()
        lines = declaring.read_text(encoding="utf-8", errors="replace").splitlines()
        # b236：判据必须在**代码视图**上做，不能用原始行。此前这里逐行 `line.strip()`，
        # 块注释（含嵌套）/raw string 里独立成行的假 `#[cfg(test)]` 被当真刀：
        # `/*\n#[cfg(test)]\n*/\nmod fixture;` 会把 src/fixture.rs 整文件剔出采集面，
        # 下游 iflet_ok / rust_hygiene 两把零容忍门禁从此看不见它（假绿）。这与 b214 在
        # prod_spans（行级）修的是同一族，只是这里是文件级副本，当时漏网。code_view 是
        # b219 建立的唯一行级代码视图（prod_spans 已用），此处委托它消除双口径。
        codes = code_view(lines)
        for i, line in enumerate(codes):
            if line.strip() != _TEST_ATTR:
                continue
            j = i + 1
            while j < len(codes) and not codes[j].strip():
                j += 1
            if j >= len(codes):
                break
            m = _TEST_MOD_DECL.match(codes[j])
            if m:
                out.setdefault(dirkey, set()).add(m.group(1))
    return out


def prod_rust_files(root: Path, src_dirname: str = SRC_DIRNAME):
    """返回 `[(rel_posix, Path), ...]`：`root/src` 下全部**生产** Rust 文件。

    面 = `src/` 下每个目录（**不按目录名手抄清单**，所以新增目录自动进面）；
    排除只有三条，且每一条都是事实来源：① 声明过的**目录形**测试模块的整个子树
    （`#[cfg(test)] mod NAME;` 且存在 `NAME/mod.rs` ⇒ `NAME/` 下全部文件都是测试码）；
    ② 声明过的**文件形**测试模块 `NAME.rs`；③ 目录形模块自身的 `mod.rs`（由 ① 覆盖）。
    `src/*.rs` 散文件（`lib.rs`/`main.rs` 等）全部进面——声明文件本身是生产码。
    """
    src = root / src_dirname
    if not src.is_dir():
        fatal(f"采集面根不存在：{src}（判据源缺失必须响亮失败，不得返回空集打 OK）")
    declared = test_module_map(root)
    test_dirs = set()
    for dirkey, names in declared.items():
        for n in names:
            candidate = root / dirkey / n
            if (candidate / "mod.rs").is_file():
                test_dirs.add(candidate)
    files = []
    for path in sorted(src.rglob("*.rs")):
        rel = path.relative_to(root).as_posix()
        parts = rel.split("/")
        if any(td in path.parents for td in test_dirs):
            continue
        dirkey = path.parent.relative_to(root).as_posix()
        names = declared.get(dirkey, set())
        if path.name == "mod.rs":
            # 目录形测试模块：这个 `mod.rs` 的目录名就是被声明的模块名
            if parts[-2] in names:
                continue
        elif path.stem in names:
            continue
        files.append((rel, path))
    return files


def require_volume(files, minimum: int, what: str) -> None:
    """体量下限：面小到这个程度说明采集坏了，不许读成"没命中"（前言 ⑥/⑯(b)）。"""
    if len(files) < minimum:
        fatal(
            f"{what} 只有 {len(files)} 个文件（下限 {minimum}）⇒ "
            "目录规则或采集通道坏了，不得据此报「干净」（本轮不作数，不是代码有缺陷）"
        )


def workspace_crate_roots(root: Path) -> list[Path]:
    """事实派生 workspace 的**全部** crate 根：根 crate 自身 + `[workspace].members`。

    成员从 `root/Cargo.toml` 用 Python 3.13 内置 `tomllib` 读出，**绝不手抄成员名**
    （b89 的教训：手抄 11 项目录漏 8 项；这里若抄 `["governance","migration"]`，
    下个成员加进来时这条门禁又会静默漏掉它，正是本次要修的 fail-open 本身）。
    - 成员路径可带 glob（`crates/*`）：按 Cargo 语义展开 root 下匹配的目录；
    - `[workspace].exclude` 里的目录不进面（本仓的 `fuzz` 自带独立 `[workspace]`，
      没有 `src`，被 glob 扫进来会误触发 fail-closed）；
    - 显式写出的成员即使目录不在场也照常返回 ⇒ 下游 `prod_rust_files` 会 FATAL
      （声明了成员却读不到源码 = 采集通道坏了，必须 fail-closed，不能静默漏掉）；
    - Cargo.toml 缺失 / 解析成功但无 `[workspace]` 段 ⇒ 退回 `[root]`（合法单 crate）；
    - **Cargo.toml 在场但读不出 / 解析失败 ⇒ FATAL(EXIT=2)**（b197）：
      这与"没有 workspace 段"是两种状态，旧实现把两者都折进 `except → [root]`，
      于是 Cargo.toml 一旦损坏（截断/非法 TOML/不可读），两把零容忍门禁（iflet_ok /
      rust_hygiene）就只扫根 crate、静默放过 governance/migration 两个成员——
      与同函数下游"成员目录消失 ⇒ FATAL"是同一族 fail-open，却口径相反。
      按 AGENTS「范围读失败不得回退成不限制 / Err 与 NULL 必须分三态」：
      读不出来 = 判据失去输入 ⇒ 本轮不作数（UNRUN），不是"扫了且干净"。
    """
    roots: list[Path] = [root]
    cargo = root / "Cargo.toml"
    if not cargo.is_file():
        return roots
    try:
        import tomllib

        raw = cargo.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        fatal(
            f"Cargo.toml 在场但读不出来：{cargo}（{e}）——"
            "workspace 成员面无法派生，本轮不作数，不得退回只扫根 crate"
        )
    try:
        data = tomllib.loads(raw)
    except ValueError as e:
        # tomllib.TOMLDecodeError 是 ValueError 子类。
        fatal(
            f"Cargo.toml 解析失败：{cargo}（{e}）——"
            "workspace 成员面无法派生，本轮不作数，不得退回只扫根 crate"
        )
    ws = data.get("workspace")
    if not isinstance(ws, dict):
        return roots
    excluded: set[Path] = set()
    for ep in ws.get("exclude") or []:
        if isinstance(ep, str):
            excluded.add((root / ep).resolve())
    members = ws.get("members")
    if not isinstance(members, list):
        return roots
    for pat in members:
        if not isinstance(pat, str):
            continue
        if any(ch in pat for ch in "*?["):
            for m in sorted(root.glob(pat)):
                if m.is_dir() and m.resolve() not in excluded:
                    roots.append(m.resolve())
        else:
            m = (root / pat).resolve()
            if m not in excluded:
                roots.append(m)
    # 去重（保持顺序：根 crate 在前，成员按 Cargo.toml 声明顺序 / glob 字典序）
    seen: set[Path] = set()
    out: list[Path] = []
    for r in roots:
        rp = r.resolve()
        if rp not in seen:
            seen.add(rp)
            out.append(r)
    return out


def workspace_prod_rust_files(root: Path) -> list[tuple[str, Path]]:
    """全 workspace 的生产 Rust 文件 `[(rel_posix, Path), ...]`，供两把零容忍门禁共用。

    根 crate 的 rel 保持原样（`src/lib.rs`、`src/service/a.rs`）——这样
    `rust_hygiene_scan.QUALIFIED` 那批 `("src/...", 文本锚点)` 的定性豁免**不失效**，
    报告里熟悉的路径也不变。成员 crate 的 rel 加"相对 root 的目录前缀"
    （`governance/src/lib.rs`、`migration/src/migrations/x.rs`）——既避免与根 crate 的
    `src/lib.rs` 撞名（两把扫描器内部都有以 rel 为键的字典），又让报告直接可读。

    每个成员 crate 单独 fail-closed：`prod_rust_files` 在 src 目录不存在时 FATAL；
    这里在成员的生产码面为空（src 被清空、或整棵只由声明排除的测试码组成）时 FATAL。
    **不能因为"整体面够大"就漏掉某个成员消失**——那是本次修的结构性 fail-open。
    """
    files: list[tuple[str, Path]] = []
    for i, crate in enumerate(workspace_crate_roots(root)):
        crate_files = prod_rust_files(crate)  # src 缺失 ⇒ FATAL（根 crate 与成员同口径）
        try:
            prefix = "" if i == 0 else crate.relative_to(root).as_posix()
        except ValueError:
            # 成员在 root 之外（Cargo 允许 `../sibling`）：退化为目录名，仍不撞名
            prefix = crate.name
        if i > 0 and not crate_files:
            fatal(
                f"workspace 成员 crate 的生产码面为空：{crate}（src 不存在/被清空/全是测试码）⇒ "
                "采集通道坏了，不得因整体面够大而漏掉成员消失；本轮不作数"
            )
        for rel, path in crate_files:
            files.append((f"{prefix}/{rel}" if prefix else rel, path))
    return files


# ---------------------------------------------------------------------------
# 行级刀口：文件内部"这一段是测试码"的判定（与文件级排除同一条方向纪律）
# ---------------------------------------------------------------------------

#: 只有"生产构建里绝不会编译"的属性才允许把整块剔出判据视野：
#: - `#[cfg(test)]` ⇒ 测试专用；
#: - `#[cfg(all(test, feature = "x"))]` ⇒ `all` 的每一项都要成立，生产构建里 `test` 不成立
#:   ⇒ 整块不进产物，同样测试专用。
#: **绝不排除**（方向必须是宁可多扫，少扫=假绿）：
#: - `#[cfg(not(test))]` ⇒ 生产构建里**正好**编译这一支（旧实现用 `"test" in s` 一把抓，
#:   把这类生产兜底块也剔了——b89 实测三把扫描器全都这样）；
#: - `#[cfg(any(test, feature = "x"))]` ⇒ `any` 只要有一项成立就编译，开那个 feature 的生产
#:   构建里这块是真生产码；
#: - `#[cfg(all(feature = "y", test))]`（`test` 不在首位）⇒ 匹配不上 ⇒ 照常扫，属可接受的
#:   多扫；放宽这一支要付出的代价是"任何 `all(` 都算测试"，方向就反了。
_TEST_ONLY_CFG = re.compile(r'^#\[cfg\((?:test|all\(test\s*,.*\))\)\]$')


def is_test_only_attr(stripped_line: str) -> bool:
    return bool(_TEST_ONLY_CFG.match(stripped_line))


def code_view(lines: list[str]) -> list[str]:
    """全文一次推进 raw/块注释 state，产出**唯一**行级代码视图（b219 单源）。

    b215 确立"codes 列表一次推进、所有循环共用"以消除同判据双口径；本函数把它从
    两把门禁上提到共享库：从文件第 0 行起用双格 state（raw_hashes, block_depth）
    逐行调 code_of，块注释/raw 跨行态自然贯通。所有"从某行往下看"的辅助函数
    （_shape_after_attr / close_of_block / iflet 的 _header_and_body_open 等）
    必须消费本函数的输出，而不是各自从目标行重新起算——后者拿不到进入目标行时
    已经累积的块注释深度，正是 b219 候选 2/3 的口径漂移根因。
    """
    state = [-1, 0]
    return [code_of(line, state) for line in lines]


def _shape_after_attr(lines: list[str], attr_idx: int, codes: list[str] | None = None):
    """属性之后**第一个**出现的 `{` 或 `;` 决定这一段是什么形状。

    返回 `("block", 起始行)` / `("decl", 那一行)` / `(None, None)`（读到文件末尾什么都没碰上）。

    为什么必须有 `"decl"` 这一支：`#[cfg(test)] mod tests;` 是**声明**而不是块，属性后面
    根本没有 `{`。旧实现（b71 起三把扫描器同一份代码）在找不到闭合时退化成
    `(attr, 文件末尾)` ⇒ 从这一行起**整个文件的生产码**都不再被判定。
    这不是假想的形状：`src/lib.rs:78` 就写着 `#[cfg(test)] mod integration_tests;`，
    而 `src/initialize/mod.rs:783` 同理——旧刀口把这两个文件声明之后的所有内容判成测试码。
    方向纪律：认不出形状（`(None, None)`）时**不排除**，宁可多扫一遍测试码。

    b219：`codes` 为全文 code_view 输出时直接消费（块注释态已贯通）；不传时退回
    旧行为（逐行 code_of、无跨行块注释态），兼容老调用。
    """
    for j in range(attr_idx, len(lines)):
        for ch in (codes[j] if codes is not None else code_of(lines[j])):
            if ch == "{":
                return ("block", j)
            if ch == ";":
                return ("decl", j)
    return (None, None)


def close_of_block(lines: list[str], start_idx: int, codes: list[str] | None = None) -> int:
    """从 `{` 所在行起做花括号配对，返回闭合行（0 基）。未闭合时到文件末尾。

    `started` 标志不可省：`} else {` 这种"闭合上一个块再开新块"的行是判据最常遇到的一行
    （`iflet_ok_scan` 用它取 else 块），若先数那个 `}` 就把整个 else 块读成"本行即闭合"，
    于是块里的 WARN 永远看不见 ⇒ 合法豁免被判红（b89 自检 ② 实测抓到）。

    b219：`codes` 为全文 code_view 输出时直接消费（块注释/raw 续行的花括号不参与配对）；
    不传时退回旧行为。raw 续行里的 `} else {` 曾破坏配对（b215 候选 3 同源）。
    """
    depth, started, j = 0, False, start_idx
    while j < len(lines):
        for ch in (codes[j] if codes is not None else code_of(lines[j])):
            if ch == "{":
                depth += 1
                started = True
            elif ch == "}" and started:
                depth -= 1
        if started and depth <= 0:
            return j
        j += 1
    return max(len(lines) - 1, start_idx)


def prod_spans(text: str) -> list[tuple[int, int]]:
    """生产代码行区间（闭区间，0 基）：只剔"确定为测试专用"的属性块/声明。

    b214：属性判定走代码视图——块注释（含嵌套）内的行被置空格，独立成行的 `#[cfg(test)]`
    若处在 `/* … */` 里就不再被当真刀（此前只 `line.strip()` 字面匹配，块注释内属性行把
    后续整段生产码剔出视野，下游三把门禁假绿）。
    b220：属性判定与形状/配对判定**统一消费 code_view 这唯一一份视图**。此前属性判定用
    `rust_code_lines`（按语义**保留** raw string 内容），而形状/配对用 `code_view`（raw 跨行
    置空格）——raw 串里独占一行的 `#[cfg(test)]` 文档文本被前者当真属性、后者又看不到它，
    于是把 raw 闭合后的真生产块整段剔出采集面（iflet/rusthyg 双双假绿）。属性是语法结构，
    本就不该在字符串/raw 内判定，统一用剥 raw 的 code_view 即从根上消除双视图口径漂移。
    """
    lines = text.splitlines()
    # b220：唯一代码视图——属性判定 + 形状 + 块配对全部消费这一份，杜绝跨视图口径漂移。
    # b253 F-C：视图由逐行 `code_view` 升级为**全文词法** `rust_mask_noise` 的逐行切片。
    # 逐行 code_view 无法处理跨行字符串字面量（如 local_store.rs:1206-1208 的
    # `"...\n }\n ...\n"`），把串内的 `}` 当真花括号 ⇒ `#[cfg(test)] mod tests` 块在
    # 串中途提前闭合，其后数百行测试夹具被当生产码（b253 F-A 修复后才暴露的假红）。
    # rust_mask_noise 做完整 Rust 词法、跨行字符串整段置空格，等长保偏移，可逐行切片。
    full_mask = rust_mask_noise(text)
    mask_lines = full_mask.splitlines()
    if len(mask_lines) != len(lines):
        fatal(f"rust_mask_noise 不等长保行（{len(mask_lines)} vs {len(lines)}）——视图错位不得静默退回")
    view = mask_lines
    excl: list[tuple[int, int]] = []
    i = 0
    while i < len(lines):
        if is_test_only_attr(view[i].strip()):
            shape, at = _shape_after_attr(lines, i, view)
            if shape == "block":
                excl.append((i, close_of_block(lines, at, view)))
                i = at + 1
                continue
            if shape == "decl":
                excl.append((i, at))
                i = at + 1
                continue
        i += 1
    spans, cur = [], 0
    for a, b in sorted(excl):
        if a > cur:
            spans.append((cur, a - 1))
        cur = max(cur, b + 1)
    if cur <= len(lines) - 1:
        spans.append((cur, len(lines) - 1))
    return spans


def in_prod(spans: list[tuple[int, int]], n: int) -> bool:
    return any(a <= n <= b for a, b in spans)


def prod_mask(text: str) -> str:
    """等长生产视图：非生产行（测试专用属性块/声明）整行抹成空格，其余原样保留换行。

    b253 F-A：三把门禁（pg_placeholder_scan / sensitive_route_audit / dialect_audit）
    此前各自用 `text.find("#[cfg(test)]")` 截断或 `rfind` 判测试区，把**第一个 cfg 属性**
    当测试区起点。但 Rust 允许 item-level `#[cfg(test)] fn ...`（测试专用方法/构造器），
    其后仍有大量生产代码——真树 `common/breaker.rs:292`（`has_state` 后 `host_of` 等）、
    `common/dataset_scope.rs:61/70`（两个测试 helper 后 `enforce` 等安全关键路径）都命中，
    三把门禁对这些行之后的全部生产码**完全没扫**（假绿）。

    本函数消费 `prod_spans` 这一唯一事实源（它已能分辨 block/decl、只剔确定为测试专用的
    区间），把非生产行抹空格、等长保留换行 ⇒ 三把门禁可在掩码上继续用字符偏移定位模式、
    并从原文取字面量值，行号与偏移天然对齐。替代"截断到文末"的错误语义。

    与 `rust_mask_noise`（字符串/注释置空格）正交：先 prod_mask 抹测试区、再 rust_mask_noise
    抹注释互不干扰（都是等长空格替换），调用方可叠加。
    """
    spans = prod_spans(text)
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    for i, line in enumerate(lines):
        if in_prod(spans, i):
            out.append(line)
        else:
            # 抹掉行内容但保留换行符，等长空格补齐 ⇒ 字符总数与换行数都不变
            nl = "\n" if line.endswith("\n") else ""
            out.append(" " * (len(line) - len(nl)) + nl)
    return "".join(out)


def code_of(line: str, state: list | None = None) -> str:
    """去掉行内注释后的代码部分；纯文档注释/`#[doc]` 返回空串（判据不得被注释文本决定，前言 ⑬）。

    b193：`//` 只在该行**字符串字面量之外**才是注释起点。原实现 `line.split("//")[0]`
    把字符串里的 `//` 也当注释（如 `let u = "http://x"; if let Ok(v) = f() {}` 会被截成
    `let u = "http:`），使同一行后面的被扫模式逃过 `iflet_ok_scan` / `rust_hygiene_scan`
    两把零容忍门禁——采集刀口失真（与"字符串形状锁看不见 format! 模板"同族）。
    现网扫描未发现"字符串内 // + 同行被扫模式"的生产 victim，但 fail-closed 门禁的
    采集面必须按语义剥离，不能依赖"恰好没人这么写"。这里实现最小 Rust 词法：
    识别 `"…"`（含 `\\"` 转义）、`r#"…"#` / `r##"…"##` 原始字符串、`c`/`'x'` 字符字面量，
    只在字符串外的 `//` 处截断。宁可"少剥"（把可疑行多留一点给门禁判）也不"多剥漏扫"。

    b215：`state` 是可选单元素列表 ``[raw_hashes]``（-1=不在 raw 串，>=0=hash 数），由
    rust_hygiene_scan / iflet_ok_scan 的逐行循环传入并原地更新。Rust raw 串 `r#"…"#`
    可跨行；此前 code_of 按单行词法处理，raw 续行里的文档示例（`tokio::spawn(...)`、
    `let is_x = false;`）被当真代码 ⇒ 零容忍门禁假红。不传 state 时退化为旧单行行为。

    b219：`state` 扩为 ``[raw_hashes, block_depth]``（第二格 -1 表示"旧调用方未启用块
    注释态"，>=0 为嵌套深度）。此前 code_of **只剥行注释、不剥块注释**，与单源
    `lib.rust_lex` 语义分裂：块注释里的 `//` 被当行注释起点（`/* see http://x */` 把
    语句体的 `{` 吞掉 ⇒ iflet 假绿），块注释内的整段代码被当真判据（iflet 假红）。
    现在逐行推进块注释深度（含嵌套 `/* /* */ */`），块内字符一律不进代码面；保持
    "保留字符串字面量内容"的 b193 语义（分布类判据依赖它），仅块注释置空。
    第二格缺省 -1 时退化为旧行为（仅行注释/raw 单行态），兼容不传 state 的老调用；
    贯通 state 的调用方需显式初始化 ``[-1, 0]``。
    """
    out: list[str] = []
    i = 0
    n = len(line)
    raw_hashes = state[0] if state is not None else -1
    # b219：第二格 = 块注释深度；缺省 -1 = 老调用（不启用块注释态）
    block_depth = state[1] if (state is not None and len(state) > 1) else -1
    # 跨行 raw 串：本行先找闭合 '"' + 等量 '#';闭合前整行不进代码面
    if raw_hashes >= 0:
        close = '"' + "#" * raw_hashes
        end = line.find(close)
        if end < 0:
            if state is not None:
                state[0] = raw_hashes
            return ""
        i = end + len(close)
        raw_hashes = -1
        if state is not None:
            state[0] = -1
    while i < n:
        ch = line[i]
        # b219：块注释（含嵌套）——块内字符不进代码面；深度跨行由 state[1] 携带
        if block_depth >= 0:
            if block_depth > 0:
                if ch == "/" and i + 1 < n and line[i + 1] == "*":
                    block_depth += 1
                    i += 2
                    continue
                if ch == "*" and i + 1 < n and line[i + 1] == "/":
                    block_depth -= 1
                    i += 2
                    continue
                i += 1
                continue
            if ch == "/" and i + 1 < n and line[i + 1] == "*":
                block_depth += 1
                i += 2
                continue
        # 原始字符串 r#"..."# / r"..." —— 找 closing quote + 等量的 '#'
        if ch == 'r' and (i + 1 < n and (line[i + 1] == '"' or line[i + 1] == '#')):
            j = i + 1
            hashes = 0
            while j < n and line[j] == '#':
                hashes += 1
                j += 1
            if j < n and line[j] == '"':
                # 找 '"' + hashes 个 '#'
                k = j + 1
                closed = False
                while k < n:
                    if line[k] == '"':
                        tail = k + 1
                        if all(t < n and line[t] == '#' for t in range(tail, tail + hashes)):
                            k = tail + hashes
                            closed = True
                            break
                    k += 1
                end = k if closed else n
                out.append(line[i:end])
                i = end
                if not closed and state is not None:
                    state[0] = hashes  # raw 串跨行未闭合，把 hash 数带到下一行
                continue
        if ch == '"':
            # 普通字符串：处理反斜杠转义，遇未转义 '"' 结束
            out.append(ch)
            i += 1
            while i < n:
                out.append(line[i])
                if line[i] == '\\' and i + 1 < n:
                    out.append(line[i + 1])
                    i += 2
                    continue
                if line[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        # b228 G2：行注释必须**先于**字符字面量解析。旧顺序里 `&'a str = v; // it's …`
        # 的生命周期 `'` 会一路找到注释里 `it's` 的 `'`，把整段（含 `//`）当字符字面量吞掉，
        # 注释里的 `.unwrap()` / `tokio::spawn` 于是进了代码视图 ⇒ rust_hygiene_scan /
        # iflet_ok_scan 两把零容忍门禁假红。合法字符字面量不含 `//`（`'/'` 只有一个 `/`），
        # 故在字符串/raw/块注释态之外见到 `//` 立即截断是正确词法优先级；selftest 的
        # `let c = '/'; // tail` 不受影响。
        if ch == '/' and i + 1 < n and line[i + 1] == '/':
            break
        if ch == "'":
            # 字符字面量（含转义 / Unicode）：`'/'` 里的 '/' 不得触发注释。
            # b228 G2：收尾 `'` 的查找**不得跨越代码态的 `//`**。旧实现让 `&'a str = v; // it's`
            # 的生命周期 `'` 一路找到注释里 `it's` 的 `'`，把整段当字符字面量吞掉 ⇒ 注释里的
            # `.unwrap()`/`tokio::spawn` 泄漏进代码视图，两把零容忍门禁假红。
            j = i + 1
            closed = False
            while j < n:
                if line[j] == '\\':
                    j += 2
                    continue
                if line[j] == '/' and j + 1 < n and line[j + 1] == '/':
                    break  # 行注释起点：字符字面量不可能跨越它
                # b228 同类横查 F1：块注释 `/* ... */` 同理——`&'a str; /* it's */` 的
                # 生命周期 `'` 不得跨过 `/*` 找到注释里的撇号，否则注释内容泄漏进代码视图。
                if line[j] == '/' and j + 1 < n and line[j + 1] == '*':
                    break
                if line[j] == "'":
                    closed = True
                    break
                if line[j] == '\n':
                    break
                j += 1
            # b228 同类横查 F1：找到收尾 `'` 后，必须用共享单源验证引号内确实是一个
            # 合法 char 字面量（'x' / '\n' / '\u{…}' / '中'），否则 `&'a str; v = 'b';`
            # 的生命周期 `'` 会把 `'a str; v = '` 整段当 char 吞掉 ⇒ 中间真代码丢失假绿。
            # 与 lib.rust_lex、placeholder_flag_scan 共用 `_is_one_char_literal` 判据。
            if closed and not _is_one_char_literal(line[i + 1:j]):
                closed = False
            if closed:
                out.append(line[i:j + 1])
                i = j + 1
                continue
        out.append(ch)
        i += 1
    # b219：把本行推进后的块注释深度写回 state，供下一行续用（含嵌套）
    if state is not None and len(state) > 1:
        state[1] = block_depth
    body = "".join(out).strip()
    return "" if body.startswith("///") or body.startswith("#[doc") else body


# ---------------------------------------------------------------------------
# 自检（`--selftest`）：面必须真的由事实派生，且两个级别的排除方向都必须是"少排而不是少扫"
# ---------------------------------------------------------------------------

def _selftest() -> int:
    import tempfile

    checks = []
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        src = root / "src"
        (src / "service").mkdir(parents=True)
        (src / "brand_new_dir").mkdir()          # 新增目录必须自动进面（名字规则落后于事实那一族）
        (src / "integration_tests").mkdir()      # 测试目录必须被剔
        (src / "router").mkdir()
        (src / "lib.rs").write_text("pub mod service;\n#[cfg(test)]\nmod integration_tests;\n", encoding="utf-8")
        # 文件形测试模块：crate 根的**另一个**声明文件 `main.rs` 写 `#[cfg(test)] mod fixture;`
        # ⇒ 同名 `src/fixture.rs` 整文件不算生产码（声明只可能出现在 mod.rs/lib.rs/main.rs，
        #   这是 Rust 的模块系统事实，不是本模块自己定的规矩）
        (src / "main.rs").write_text("#[cfg(test)]\nmod fixture;\n", encoding="utf-8")
        (src / "fixture.rs").write_text("fn fixture() {}", encoding="utf-8")
        (src / "service" / "a.rs").write_text("fn a() {}", encoding="utf-8")
        # 目录里的文件形测试模块：`service/mod.rs` 声明 `#[cfg(test)] mod tests;`
        # ⇒ `service/tests.rs` 不是生产码；而 `service/helper.rs` 必须照常进面
        (src / "service" / "mod.rs").write_text("#[cfg(test)]\nmod tests;\npub mod inner;\n", encoding="utf-8")
        (src / "service" / "tests.rs").write_text("#[test] fn t() {}", encoding="utf-8")
        (src / "service" / "helper.rs").write_text("fn h() {}", encoding="utf-8")
        (src / "brand_new_dir" / "b.rs").write_text("fn b() {}", encoding="utf-8")
        (src / "router" / "c.rs").write_text("fn c() {}", encoding="utf-8")
        # 带**可见性限定符**的声明必须同样识别（本仓真实形状：`pub(crate) mod prod_scan;`）
        (src / "gateway").mkdir()
        (src / "gateway" / "mod.rs").write_text("#[cfg(test)]\npub(crate) mod probe_fixture;\n", encoding="utf-8")
        (src / "gateway" / "probe_fixture.rs").write_text("fn probe() {}", encoding="utf-8")
        # 目录形测试模块**必须整棵子树**都不算生产码：`mod.rs` 的存在是"这是那个模块"的事实
        (src / "integration_tests" / "mod.rs").write_text("mod inner;", encoding="utf-8")
        (src / "integration_tests" / "d.rs").write_text("fn d() {}", encoding="utf-8")
        # 反证：**没被任何声明指向**、名字看着像测试的目录必须照常进面（名字规则不是判据）
        (src / "test_helpers").mkdir()
        (src / "test_helpers" / "e.rs").write_text("fn e() {}", encoding="utf-8")

        rels = [r for r, _ in prod_rust_files(root)]
        checks.append(("真生产目录必须进面", all(x in rels for x in (
            "src/lib.rs", "src/service/a.rs", "src/router/c.rs"))))
        checks.append(("**新增目录**必须自动进面（不靠人往清单里加名字）",
                       "src/brand_new_dir/b.rs" in rels))
        checks.append(("声明过的整文件测试模块不得算生产码", "src/fixture.rs" not in rels))
        checks.append(("目录里声明的 `mod tests;` 对应文件不得算生产码",
                       "src/service/tests.rs" not in rels))
        checks.append(("同目录里没被声明为测试的文件必须照常进面",
                       "src/service/helper.rs" in rels))
        checks.append(("目录形测试模块必须**整棵子树**都不算生产码（含 mod.rs）",
                       "src/integration_tests/d.rs" not in rels
                       and "src/integration_tests/mod.rs" not in rels))
        checks.append(("名字像测试但没有任何声明指向的目录必须照常进面（排除只由声明派生）",
                       "src/test_helpers/e.rs" in rels))
        checks.append(("带可见性限定符的声明（`pub(crate) mod x;`）必须同样识别",
                       "src/gateway/probe_fixture.rs" not in rels))
        checks.append(("正控：只**声明**测试子模块的文件本身仍是生产码",
                       "src/gateway/mod.rs" in rels))
        # 反证 ①：**非声明文件**里的属性不得产生排除。
        # Rust 的模块声明只可能出现在 `mod.rs`/`lib.rs`/`main.rs`，所以 `src/not_decl.rs` 里写
        # `#[cfg(test)] mod ghost;` 对模块树毫无作用——若实现改成 rglob 全部 `.rs` 找声明，
        # `src/ghost.rs`（真生产码）会被静默剔出采集面，那正是"少扫"方向。
        (src / "not_decl.rs").write_text("#[cfg(test)]\nmod ghost;\n", encoding="utf-8")
        (src / "ghost.rs").write_text("fn ghost() {}", encoding="utf-8")
        rels_nd = [r for r, _ in prod_rust_files(root)]
        checks.append(("只有声明文件能产生排除：非声明文件里的属性不得剔掉真生产码",
                       "src/ghost.rs" in rels_nd))
        # 反证 ①b（b236）：块注释（含嵌套）内**独立成行**的假 `#[cfg(test)]` 不得产生排除。
        # 旧实现逐行 `line.strip()`，把块注释里的假属性当真刀 ⇒ src/fixture_block.rs
        # 整文件被剔出采集面，下游 iflet_ok / rust_hygiene 两把零容忍门禁从此看不见它（假绿）。
        # 与 b214 在 prod_spans 修的是同一族，这里是文件级副本。
        (src / "edge").mkdir()
        (src / "edge" / "mod.rs").write_text(
            "/*\n#[cfg(test)]\n*/\nmod fixture_block;\n", encoding="utf-8"
        )
        (src / "edge" / "fixture_block.rs").write_text("fn f() {}", encoding="utf-8")
        rels_cb = [r for r, _ in prod_rust_files(root)]
        checks.append(("块注释内假 #[cfg(test)] 不得剔掉真生产文件（b236，文件级采集面副本）",
                       "src/edge/fixture_block.rs" in rels_cb))
        # 嵌套块注释同族：首个 */ 后仍在块内，其间的假属性同样不得当刀
        (src / "edge" / "mod.rs").write_text(
            "/* outer /* inner */ #[cfg(test)]\nstill comment */\n"
            "pub(crate) mod fixture_nested;\n", encoding="utf-8"
        )
        (src / "edge" / "fixture_nested.rs").write_text("fn f() {}", encoding="utf-8")
        rels_cn = [r for r, _ in prod_rust_files(root)]
        checks.append(("嵌套块注释内假 #[cfg(test)] 不得剔掉真生产文件（b236）",
                       "src/edge/fixture_nested.rs" in rels_cn))
        # 正控：块注释之外的真 `#[cfg(test)] mod x;` 仍必须排除（防止修法把排除通道整个洗掉）
        (src / "edge" / "mod.rs").write_text(
            "#[cfg(test)]\nmod really_test_only;\n", encoding="utf-8"
        )
        (src / "edge" / "really_test_only.rs").write_text("fn f() {}", encoding="utf-8")
        rels_ctrl = [r for r, _ in prod_rust_files(root)]
        checks.append(("正控：块注释之外的真 `#[cfg(test)] mod x;` 仍排除该文件",
                       "src/edge/really_test_only.rs" not in rels_ctrl))
        # 反证 ②：同一形状把**声明文件**的属性行改成 `#[cfg(all(test, feature = "x"))]`
        # 必须**照常算生产码**（刀口取逐字符相等，见本模块 docstring 的取向）。
        decl_before = (src / "main.rs").read_text(encoding="utf-8")
        (src / "main.rs").write_text('#[cfg(all(test, feature = "x"))]\nmod fixture;\n', encoding="utf-8")
        decl_after = (src / "main.rs").read_text(encoding="utf-8")
        # 变异必须真的落盘（前言 ㉖：还原变异要先确认改动确实写进去了，否则"绿"测的是自己的算术）
        checks.append(("变异确实写入声明文件（否则下面两条的红/绿都不作数）",
                       decl_before != decl_after
                       and "#[cfg(all(test, feature = \"x\"))]" in decl_after))
        rels2 = [r for r, _ in prod_rust_files(root)]
        checks.append(("属性不是逐字 `#[cfg(test)]` 时不得排除（方向必须是宁可多扫）",
                       "src/fixture.rs" in rels2))
        # 还原后必须回到排除态 ⇒ 证明这一支的开关在属性文本上，而不是别处
        (src / "main.rs").write_text(decl_before, encoding="utf-8")
        rels3 = [r for r, _ in prod_rust_files(root)]
        checks.append(("正控：还原变异后 `src/fixture.rs` 必须重新被排除（排除通道确实活着）",
                       "src/fixture.rs" not in rels3))
        # 反证：采集根不存在必须响亮失败，而不是返回空集；**且退出码必须是 2（UNRUN）不是 1**
        # ——1 的语义是"代码有缺陷"，会把人支使去改生产码，而真正坏的是判据的输入。
        code_root = None
        try:
            prod_rust_files(Path(td) / "nope")
        except SystemExit as e:
            code_root = e.code
        checks.append(("采集根缺失必须 FATAL 且 EXIT=2（空集 ≠ 干净，也不得读成'码有缺陷'）",
                       code_root == 2))
        # 反证：体量下限必须能在面变小时抓住（同样必须 UNRUN）
        code_vol = None
        try:
            require_volume([("a", Path("a"))], 2, what="夹具面")
        except SystemExit as e:
            code_vol = e.code
        checks.append(("面低于下限必须 FATAL 且 EXIT=2", code_vol == 2))
        ok = require_volume([("a", Path("a")), ("b", Path("b"))], 2, what="夹具面")
        checks.append(("正控：达到下限的 require_volume 必须放行且返回 None", ok is None))

        # 已登记的**局限**（与前言 ⑬ 那条 `first_attribute_wins_limitation_is_pinned` 同族）：
        # 属性与声明写在**同一行**（`#[cfg(test)] mod x;`）时不识别 ⇒ 不排除 = 多扫。
        # 真实树实测这种写法 0 处（b89 grep `^ *#\[cfg\(test\)\] mod .*;`），所以今天既不少扫
        # 也不多扫任何文件；写成断言是为了"改成支持同一行"时先红，而不是让人顺手放宽方向。
        with tempfile.TemporaryDirectory() as td2:
            root2 = Path(td2)
            src2 = root2 / "src"
            src2.mkdir()
            (src2 / "lib.rs").write_text("#[cfg(test)] mod oneline;\n", encoding="utf-8")
            (src2 / "oneline.rs").write_text("#[test] fn t() {}\n", encoding="utf-8")
            rels2 = [r for r, _ in prod_rust_files(root2)]
        checks.append(("局限钉死：同一行写的声明今天**不**排除（支持它必须先改这一条断言）",
                       "src/oneline.rs" in rels2))

    # ---------------- workspace 派生（b191：成员 crate 从未进两把门禁的采集面） ----------------
    # 缺陷形状：`prod_rust_files(root)` 只 `rglob(root/"src")`，而 stepby-axum 是 workspace，
    # 两个成员 crate 的源码在 governance/src 与 migration/src ——从未被 iflet_ok_scan /
    # rust_hygiene_scan 扫过，`require_volume(250)` 看根 crate 523 文件远超下限所以不会 FATAL
    # ⇒ 结构性 fail-open。下面用合成夹具把"成员必须由 Cargo.toml 派生"钉死（不手抄目录名）。
    with tempfile.TemporaryDirectory() as td3:
        ws = Path(td3)
        (ws / "src").mkdir()
        (ws / "src" / "lib.rs").write_text("pub mod api;\n", encoding="utf-8")
        (ws / "src" / "api.rs").write_text("fn api() {}\n", encoding="utf-8")
        (ws / "Cargo.toml").write_text(
            '[workspace]\nmembers = ["member_a", "crates/*"]\nexclude = ["crates/skipme"]\n',
            encoding="utf-8",
        )
        (ws / "member_a" / "src").mkdir(parents=True)
        (ws / "member_a" / "src" / "lib.rs").write_text("fn a() {}\n", encoding="utf-8")
        (ws / "crates" / "one" / "src").mkdir(parents=True)
        (ws / "crates" / "one" / "src" / "lib.rs").write_text("fn one() {}\n", encoding="utf-8")
        (ws / "crates" / "skipme" / "src").mkdir(parents=True)
        (ws / "crates" / "skipme" / "src" / "lib.rs").write_text("fn skip() {}\n", encoding="utf-8")

        roots = workspace_crate_roots(ws)
        checks.append(("workspace 成员必须由 Cargo.toml 派生（显式 + glob），不是手抄清单",
                       [r.name for r in roots[1:]] == ["member_a", "one"]))
        wrels = {r for r, _ in workspace_prod_rust_files(ws)}
        checks.append(("成员 crate 文件必须带目录前缀进面（避免与根 crate 的 src/lib.rs 撞名）",
                       "member_a/src/lib.rs" in wrels and "crates/one/src/lib.rs" in wrels))
        checks.append(("根 crate 文件保持 src/... 原相对路径（既有 file:line 定性豁免不得失效）",
                       "src/lib.rs" in wrels and "src/api.rs" in wrels))
        checks.append(("exclude 掉的目录不得进面（fuzz 自带 workspace、没有 src）",
                       "crates/skipme/src/lib.rs" not in wrels))

        # b197：Cargo.toml 解析失败 ⇒ FATAL(EXIT=2)，不得退回 [root]（那会让成员 crate
        # 逃出两把零容忍门禁）；"解析成功但无 workspace 段"才是合法单 crate。
        cargo_path = ws / "Cargo.toml"
        original = cargo_path.read_text(encoding="utf-8")
        for bad_text, label in (
            ("[workspace members = [broken\n", "非法 TOML"),
            ("[workspace]\nmembers = [\n", "截断 TOML"),
        ):
            try:
                cargo_path.write_text(bad_text, encoding="utf-8")
                code_bad = None
                try:
                    workspace_crate_roots(ws)
                except SystemExit as e:
                    code_bad = e.code
            finally:
                cargo_path.write_text(original, encoding="utf-8")
            checks.append((f"Cargo.toml {label}必须 FATAL 且 EXIT=2（读不出成员面 ≠ 干净）",
                           code_bad == 2))
        try:
            cargo_path.write_text('[package]\nname = "solo"\n', encoding="utf-8")
            roots_solo = workspace_crate_roots(ws)
        finally:
            cargo_path.write_text(original, encoding="utf-8")
        checks.append(("解析成功但无 [workspace] 段必须退回单 crate（正控：合法单 crate 不受影响）",
                       len(roots_solo) == 1 and roots_solo[0] == ws))
        # 正控：损坏文本被还原后 workspace 派生必须照常工作（上面的 FATAL 不是把函数弄废了）
        checks.append(("正控：还原 Cargo.toml 后成员必须照常派生",
                       [r.name for r in workspace_crate_roots(ws)[1:]] == ["member_a", "one"]))

        # 成员消失 / 被清空 ⇒ FATAL 且 EXIT=2，不得被整体面够大掩盖。
        (ws / "member_a" / "src" / "lib.rs").unlink()
        code_empty = None
        try:
            workspace_prod_rust_files(ws)
        except SystemExit as e:
            code_empty = e.code
        checks.append(("成员 crate 的 src 被清空必须 FATAL 且 EXIT=2（空面 ≠ 干净）",
                       code_empty == 2))
        import shutil
        shutil.rmtree(ws / "member_a")
        code_gone = None
        try:
            workspace_prod_rust_files(ws)
        except SystemExit as e:
            code_gone = e.code
        checks.append(("Cargo.toml 声明的成员目录整个消失必须 FATAL 且 EXIT=2",
                       code_gone == 2))

    # ---------------- 行级刀口：文件内部"这段是测试码"的判定 ----------------
    # 立案形状是本仓实测：`src/handler/mod.rs` 第 4 行写 `#[cfg(test)] pub mod
    # api_contract_guard;`（**声明**，不是块），旧刀口找不到闭合花括号就退化成
    # "属性行 → 文件末尾" ⇒ 该文件 74 行里 61 行 `pub mod`/`pub use` 生产声明
    # 从未被任何卫生判据看过一眼。
    decl_src = "\n".join([
        "pub mod first_handler;",                      # 0  声明之前的生产码
        "#[cfg(test)]",                               # 1  属性
        "pub mod api_contract_guard;",                # 2  声明（无花括号）
        "pub mod second_handler;",                    # 3  声明之后的生产码——旧刀口在这里全丢
        "pub use health::{health, metrics};",         # 4  含花括号，必须仍在面内
        "fn tail() {}",                               # 5
    ])
    sp = prod_spans(decl_src)
    checks.append(("声明形 `#[cfg(test)] mod NAME;` 只许排除那两行，之后的生产码必须照常进判据视野",
                   all(in_prod(sp, i) for i in (0, 3, 4, 5))
                   and not any(in_prod(sp, i) for i in (1, 2))))
    checks.append(("反证：旧退化形状（属性→文件末尾）必须被抓出——末行不得判成测试码",
                   in_prod(sp, 5)))

    block_src = "\n".join([
        "pub fn prod_a() {}",                          # 0
        "#[cfg(test)]",                               # 1
        "mod tests {",                                # 2
        "    #[test]",                                # 3
        "    fn t() { assert!(x); }",                 # 4
        "}",                                          # 5
        "pub fn prod_b() {}",                          # 6
    ])
    bp = prod_spans(block_src)
    checks.append(("块形 `#[cfg(test)] mod x { … }` 必须整块排除",
                   in_prod(bp, 0) and not any(in_prod(bp, i) for i in (1, 2, 3, 4, 5))
                   and in_prod(bp, 6)))

    checks.append(("#[cfg(not(test))] 是**生产构建**里编译的那一支，绝不排除",
                   in_prod(prod_spans("#[cfg(not(test))]\nmod compat {\n fn f() {}\n}\n"), 2)))
    checks.append(("#[cfg(any(test, feature = \"x\"))] 在生产开着该 feature 时会编译，绝不排除",
                   in_prod(prod_spans('#[cfg(any(test, feature = "x"))]\nmod maybe {\n fn f() {}\n}\n'), 2)))
    checks.append(("#[cfg(all(test, feature = \"x\"))] 生产构建里 test 不成立 ⇒ 整块排除",
                   not in_prod(prod_spans('#[cfg(all(test, feature = "x"))]\nmod t {\n fn f() {}\n}\n'), 2)))
    # 前言 ⑬ 在行级的同一课：注释/字符串里的属性字面量不得决定刀口
    comment_src = "\n".join([
        '/// 这里解释 `#[cfg(test)]` 的用法',                  # 0 文档注释
        'let needle = "#[cfg(test)]";',                       # 1 字符串字面量
        'pub fn real_prod() {}',                               # 2
    ])
    cp = prod_spans(comment_src)
    checks.append(("注释与字符串里的 `#[cfg(test)]` 字面量不得决定刀口（前言 ⑬ 的行级形状）",
                   all(in_prod(cp, i) for i in (0, 1, 2))))

    # b214：块注释（含嵌套）内**独立成行**的属性不得决定刀口。此前只 line.strip() 字面匹配，
    # `/* \n #[cfg(test)] \n */` 里的属性被当真刀，后续整段生产码被剔出三把门禁视野（假绿）。
    block_attr_src = "\n".join([
        "/*",                              # 0
        "#[cfg(test)]",                    # 1 块注释内属性（无 * 前缀）
        "*/",                              # 2
        "pub async fn prod() {",           # 3 生产码
        "    if let Ok(v) = f().await {}", # 4
        "}",                               # 5
    ])
    bp2 = prod_spans(block_attr_src)
    checks.append(("块注释内独立成行的 #[cfg(test)] 不得决定刀口（b214，下游三门禁同此源）",
                   all(in_prod(bp2, i) for i in range(6))))
    nested_attr_src = "\n".join([
        "/* outer /* inner */ still comment",  # 0 嵌套：首个 */ 后仍在块内
        "#[cfg(test)]",                        # 1 仍在嵌套块注释内
        "*/",                                  # 2 归零
        "pub fn prod() {}",                    # 3
    ])
    np = prod_spans(nested_attr_src)
    checks.append(("嵌套块注释内的 #[cfg(test)] 不得决定刀口（b214 Rust 块注释可嵌套）",
                   all(in_prod(np, i) for i in range(4))))

    # 真实文件正控（⑬ 的同一条课：**"锁的输入非空且形状对"与"锁的结论对"是两件事**）：
    # 这两行都在"声明形属性"之后，旧刀口把它们连同整段文件尾部一起判成测试码。
    #
    # ⚠ crate 不在场时必须**写在结论里**而不是静默少跑几条：`stepby-axum` 是独立仓，
    # 根仓的工作树里没有它的文件（`git ls-files | grep -c ^stepby-axum/` = 0），
    # 所以一份根仓克隆里这些正控结构上跑不了。本地电池永远有 crate ⇒ 拿到全套；
    # CI 那一侧拿到的是"合成面 N 条 + 真实树正控 0 条"这一行不同的结论，看得见。
    axum = Path(__file__).resolve().parents[1] / "stepby-axum"
    real_checks = 0
    if (axum / "src").is_dir():
        for rel_path, needle in (
            # b280：b278 给 /ready 加了 `pub use health::{health, metrics, ready};`，
            # 写死到 `};` 的正控 needle 会假红（导出清单每加一项就要改判据）。
            # 锚定到花括号内第一项即可容忍后续新增导出，仍证明"这条公共导入在生产视野内"。
            ("src/handler/mod.rs", "pub use health::{health, metrics"),
            ("src/initialize/mod.rs", "pub(crate) use tenant::*;"),
        ):
            f = axum / rel_path
            if not f.is_file():
                fatal(f"行级刀口的真实正控文件缺失：{f}（正控不得静默跳过）")
            text = f.read_text(encoding="utf-8", errors="replace")
            spans = prod_spans(text)
            hit = [i for i, l in enumerate(text.splitlines()) if needle in l]
            checks.append((f"真实文件正控：{rel_path} 的 `{needle}` 必须在生产视野内",
                           bool(hit) and all(in_prod(spans, i) for i in hit)))
            real_checks += 1
        # 面大小必须由事实自证：真实树采集面低于下限 ⇒ 采集通道坏了（不得读成"没有缺陷"）
        face = prod_rust_files(axum)
        rels_real = {r for r, _ in face}
        checks.append((f"真实树采集面必须达到体量下限（本轮实测 {len(face)}）", len(face) >= 250))
        checks.append(("真实树正控：`src/common/prod_scan.rs` 由 `#[cfg(test)] pub(crate) mod` 声明，"
                       "不得算生产码（b89 第一版就是漏在这一支上，判据随后报了自己两条）",
                       "src/common/prod_scan.rs" not in rels_real))
        real_checks += 2
        # b191 真实树正控：成员 crate 必须从 Cargo.toml 派生进面（旧单源 = 0 命中，全绿是假绿）
        wface = workspace_prod_rust_files(axum)
        wrels = {r for r, _ in wface}
        checks.append(("真实 workspace：`governance/src/lib.rs` 必须进两把门禁的采集面",
                       "governance/src/lib.rs" in wrels))
        checks.append(("真实 workspace：`migration/src/main.rs` 必须进两把门禁的采集面",
                       "migration/src/main.rs" in wrels))
        checks.append((f"真实 workspace 面必须严格大于单源面（本轮 {len(wface)} vs {len(face)}）",
                       len(wface) > len(face)))
        real_checks += 3
    else:
        print(f"⚠ crate 根不在场（{axum}）⇒ 真实树正控 0 条，本轮只跑合成面")

    # b193：`code_of` 的 `//` 必须是字符串**外**的注释起点（两把零容忍门禁共用此刀口）。
    checks.extend([
        ("真注释照常截断", code_of("let x = 1; // if let Ok(v) = f() {}") == "let x = 1;"),
        ("字符串内 `//`（URL）不得截断同行后续代码",
         code_of('let u = "http://x"; if let Ok(v) = f() {}') == 'let u = "http://x"; if let Ok(v) = f() {}'),
        ("r#\"…\"# 原始字符串内的 `//` 不得截断",
         code_of('let u = r#"http://x"#; tokio::spawn(run());') == 'let u = r#"http://x"#; tokio::spawn(run());'),
        ("转义引号后的 `//` 仍在字符串内",
         code_of(r'let s = "a\"//b"; f();') == r'let s = "a\"//b"; f();'),
        ("字符字面量 `'/'` 后跟真注释仍正确截断",
         code_of("let c = '/'; // tail") == "let c = '/';"),
        # b228 G2：注释里的英文撇号不得让生命周期 `'` 跨过 `//` 吞整行（真红防护）
        ("b228 生命周期撇号 + 注释内 it's：注释必须照常截断",
         code_of("let x: &'a str = v; // it's then .unwrap() and tokio::spawn(z)")
         == "let x: &'a str = v;"),
        ("b228 正控：只含正常注释的行仍返回纯代码（防一律洗绿）",
         code_of("let n = 3; // check if let Ok(x) = f()") == "let n = 3;"),
        # b228 同类横查 F1：块注释里的撇号不得让生命周期 `'` 跨过 `/*` 吞整行
        ("b228 F1 生命周期撇号 + 块注释内 it's：块注释照常剥离、代码保留",
         code_of("let x: &'a str = v; /* it's here */ if let Ok(y) = g() {}", [-1, 0])
         == "let x: &'a str = v;  if let Ok(y) = g() {}"),
        # b228 同类横查 F1：生命周期 `'` 不得把后续真字符字面量整段吞掉（复用单源校验）
        ("b228 F1 生命周期撇号不得吞掉后面的真字符字面量",
         code_of("let a: &'b str = x; let c = 'z'; if let Ok(k) = f() {}")
         == "let a: &'b str = x; let c = 'z'; if let Ok(k) = f() {}"),
        ("纯文档注释仍返回空串", code_of("/// doc // with slashes") == ""),
        # b219：块注释不得被当代码/行注释起点（state 第二格启用块注释态）。
        ("块注释内的 `//` 不得吞掉同行语句体的 `{`",
         code_of("if let Ok(x) = f().await /* see http://docs */ {", [-1, 0])
         == "if let Ok(x) = f().await  {"),
        ("块注释内的整段代码不进代码面（单行）",
         code_of("/* if let Ok(x) = f().await { } */ pub fn prod() {}", [-1, 0])
         == "pub fn prod() {}"),
        ("跨行块注释深度贯通：续行不进代码面，闭合后生产码恢复",
         (lambda: (lambda st: [
             code_of("/* start", st),
             code_of("if let Ok(x) = f().await { }", st),
             code_of("*/ pub fn prod() {}", st),
         ])([-1, 0]))() == ["", "", "pub fn prod() {}"]),
        ("嵌套块注释 `/* /* */ */` 深度归零后才恢复",
         (lambda: (lambda st: [
             code_of("/* outer /* inner */ still comment */ pub fn ok() {}", st),
         ])([-1, 0]))() == ["pub fn ok() {}"]),
        ("不传 state 时退化为旧单行行为（兼容老调用）",
         code_of("/* if let Ok(x) = f() { } */ pub fn prod() {}")
         == "/* if let Ok(x) = f() { } */ pub fn prod() {}"),
    ])
    # b220：prod_spans 级双向夹具（此前 selftest 只测 code_of 单函数，是"自我循环论证"盲区）。
    # raw 串里独占一行的 `#[cfg(test)]` 是文档文本，不得把 raw 闭合后的生产码剔出采集面。
    raw_attr_src = (
        "fn doc() -> &'static str {\n"
        "    r#\"\n#[cfg(test)]\n\"#\n}\n"
        "fn prod() {\n"
        "    let x = 1;\n"
    )
    raw_attr_spans = prod_spans(raw_attr_src)
    checks.append(("b220：raw 串内独占行的 `#[cfg(test)]` 不得吞掉 raw 后的生产码（假绿）",
                   in_prod(raw_attr_spans, 4) and in_prod(raw_attr_spans, 5)))
    real_test_block = "fn doc() {}\n#[cfg(test)]\nmod tests {\n    fn t() {}\n}\nfn kept() {}\n"
    real_test_spans = prod_spans(real_test_block)
    checks.append(("b220 对照：真 `#[cfg(test)] mod tests{}` 块内的测试码须被剔除、块外生产码保留（防一律放行）",
                   not in_prod(real_test_spans, 3) and in_prod(real_test_spans, 5)))

    # b253 F-A：prod_mask 等长掩码——item-level cfg 只抹该测试项，其后生产码必须保留。
    item_src = (
        "pub fn before() {}\n"
        "    #[cfg(test)]\n"
        "    fn helper() {}\n"
        "pub fn after() {}\n"
    )
    item_mask = prod_mask(item_src)
    checks.append(("b253：prod_mask 等长保行",
                   len(item_mask) == len(item_src)
                   and item_mask.count("\n") == item_src.count("\n")))
    checks.append(("b253：item-level cfg 测试项被抹空格",
                   item_mask.splitlines()[1].strip() == ""
                   and item_mask.splitlines()[2].strip() == ""))
    checks.append(("b253：item-level cfg 之后的生产函数不得被截断（假绿根因）",
                   "pub fn before()" in item_mask and "pub fn after()" in item_mask))
    block_mask = prod_mask(real_test_block)
    checks.append(("b253 对照：真 mod tests 块内的测试码必须被抹（防一律放行）",
                   "fn t()" not in block_mask and "fn kept()" in block_mask))

    # b253 F-C：跨行字符串里的花括号不得提前闭合测试块（prod_spans 视图升级的取证夹具）。
    # 旧逐行 code_view 把串内 `}` 当真括号 ⇒ 测试块在串中途闭合、其后测试夹具被当生产码。
    xline_test = (
        "pub fn prod() {}\n"
        "#[cfg(test)]\n"
        "mod tests {\n"
        "    let s = \"line\\n }\n more\";\n"
        "    fn t() {}\n"
        "}\n"
    )
    xline_spans = prod_spans(xline_test)
    checks.append(("b253：跨行字符串里的 `}` 不得提前闭合 mod tests 测试块",
                   not in_prod(xline_spans, 3)
                   and not in_prod(xline_spans, 4)
                   and not in_prod(xline_spans, 5)))
    checks.append(("b253 对照：测试块之前的真生产函数仍在采集面（防一律剔除）",
                   in_prod(xline_spans, 0)))

    bad = [d for d, ok in checks if not ok]
    if bad:
        print("PRODFACE_SYNTH_FAIL:")
        for d in bad:
            print(f"  · {d}")
        return 1
    print(f"PRODFACE_SYNTH_OK 采集面 {len(checks)} 条双向"
          f"（文件级由声明派生 + 行级排除方向为'宁可多扫' + 缺根/缺量必 FATAL；"
          f"其中真实树正控 {real_checks} 条）")
    # b214：共享词法库的 selftest 挂在本门禁的 selftest 链上（prodsynth 在电池里），
    # 否则 rust_lex 的夹具只能手动跑 ⇒ "写了没接线"的假绿隐患。门禁数不变。
    return rust_lex_selftest()


if __name__ == "__main__":
    if "--selftest" not in sys.argv[1:]:
        print("用法：python scripts/prod_face.py --selftest\n"
              "本模块是三把 Rust 扫描器（rust_hygiene_scan / iflet_ok_scan）共用的采集面库；"
              "自检只跑合成夹具，不读真实树。", file=sys.stderr)
        sys.exit(2)
    sys.exit(_selftest())
