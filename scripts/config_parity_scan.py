#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置面双向对账（批八十四 项 C）：`config.toml.example` ↔ `src/config/settings.rs`。

为什么需要它（取证在先）：
- 模板与结构体此前**没有任何对账判据**，只有若干"逐键 spot check"单测
  （`test_pat_template_matches_default` / `test_tenant_template_matches_default` 等）。
  那种判据只能证明"被点名的几个键"对得上，看不见**整段缺席**——
  实测 `struct ScimConfig` 存在且被 `Settings.scim` 消费，而模板里一个 `[scim]` 都没有
  ⇒ 能力存在但无人能发现（AGENTS 项目定位①"能力齐备 + 使用者自己配置"直接落空）。
- 上一版原型把每个段都报成"未找到对应 struct"（14 个结构体路径 vs 129 个模板键，
  差集 115），根因是它只做**顶层名字匹配**、不展开嵌套结构体。本文件把映射做成
  真正递归的形状：`Settings` 字段 → 段名，段名字段 → 子键，`Option<T>`/`Vec<T>`/
  `BTreeMap` 一律按叶子处理。判据读不到输入时必须 FATAL，不得返回空集让 gate 打 OK。

三条判据（C1 分两腿，实测各抓一类，缺一腿就有一类静默通过）：
- **C1 结构体有 / 模板无** = 能力不可发现 ⇒ 违规（要么补模板，要么显式登记豁免+理由）。
  - 段级腿：代码里有 `a.b.k` ⇒ 模板必须有生效的 `[a.b]` 段。整段缺席时键级口径会把它洗掉
    （`scim.enabled` 的 `enabled` 在别的段被注释提过就算"可发现"）——本仓实测模板里
    一个 `[scim]` 都没有，而 SCIM 2.0 同步是真实能力（v5-D12）。
  - 键级腿：段存在时，键没有生效行但**在注释里被说明过**（`# key = 值` 的本仓惯例、反引号
    标识符，或**环境变量名**——`Settings::from_file` 里 `env::var` 覆盖配置文件，
    密钥类一律只走该通道）⇒ 不报；完全不提的才报。
- **C2 模板有 / 结构体无** = 死键或拼错 ⇒ 违规（配了不生效是最难查的一类"没配成功"）。
- **C3 值对账（尽力而为）**：serde default fn 的函数体是字面量**或纯整数算式**
  （`30 * 24 * 3600` ⇒ 2592000）时，模板里写的值必须等于它；解析不出来的记 `ℹ 不可判定`，
  不判红也不冒充通过（"取不到数"读成"没有退步"是本仓反复立案的形态，这里显式区分三态）。

豁免表 `config-parity.allow.json`：每条必须带 `path` + `direction` + `why`，
方向 ∈ `code-only / template-only / missing-section`；坏形态一律 FATAL，
本轮未命中的条目必须撤销（豁免逐轮对账，不得沉淀成常白名单）。

输出：默认 plain 打印；`--gate` 时违规即 EXIT=1，采集面异常 EXIT=2。

批八十五 项 B 追加两个出口（`--emit-schema` / `--check-schema`，后者挂在 `--gate` 上一起跑）：
把 `expand()` 解析出的**路径全集**生成成 Rust 侧的 `src/config/config_schema.rs`，供启动时
把"已知段里拼错的子键"也打成 WARN（此前只有**顶层**条目能被 `#[serde(flatten)]` 收集到，
子键静默失效无人报——台账 N-40）。生成物不是第二事实源：它由同一套结构体解析器产出，
陈旧性由 `--check-schema`（载体 = run-gates 的 `cfgparitygate`）+ Rust 侧的真实模板正控
双向钉住。
"""
from __future__ import annotations

import io
import json
import os
import re
import sys

# b215：Rust 词法单一事实源——本文件的注释/字符串掩码此前是第 5 份手写副本，
# 块注释遇首个 `*/` 即停、不认嵌套（`/* /* */ */`），内层闭合后残留的 `}` 被
# split_structs 当结构体闭合 ⇒ 后续字段整段漏、C1 静默假绿。统一委托 lib.rust_lex。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.rust_lex import rust_code_lines, rust_mask_noise  # noqa: E402

from lib.stdio_utf8 import setup_stdio
setup_stdio()

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SETTINGS = os.path.join(ROOT, "stepby-axum", "src", "config", "settings.rs")
TEMPLATE = os.path.join(ROOT, "stepby-axum", "config", "config.toml.example")
ALLOW_PATH = os.path.join(HERE, "config-parity.allow.json")

# 采集面下限（扫到这个量以下说明解析坏了，不是"配置面变小了"）
MIN_STRUCTS = 20
MIN_TEMPLATE_KEYS = 100
MIN_TEMPLATE_SECTIONS = 20

ALLOW_DIRECTIONS = ("code-only", "template-only", "missing-section", "value-diff")


def fatal(msg: str) -> None:
    """采集面/输入坏了 ⇒ **EXIT=2**（不是 1）。

    三态必须与 `run-gates.py` 的汇总口径同源：0=通过、1=判据判红、2=没跑成/读不到输入。
    写成 `raise SystemExit(str)` 会退 1，"扫不到文件"就被读成"发现有漂移"，
    而漂移与"判据自己坏了"的处置动作完全相反（前者改代码，后者修判据）。
    """
    print(msg, file=sys.stderr)
    raise SystemExit(2)


def load_allow() -> list[dict]:
    """豁免表：缺文件 = 没有豁免；坏 JSON / 缺字段 / 方向拼错 / why 空白 ⇒ FATAL。

    "没登记"与"表坏了"必须可区分（同 endpoint-coverage 那条纪律）：静默吞掉坏条目等于
    把判据关掉还打绿灯。
    """
    if not os.path.exists(ALLOW_PATH):
        return []
    try:
        entries = json.loads(read(ALLOW_PATH)).get("entries", [])
    except ValueError as e:
        fatal(f"[FATAL] 豁免表 JSON 坏了：{e}")
    for i, e in enumerate(entries):
        for f in ("path", "direction", "why"):
            if not isinstance(e.get(f), str) or not e[f].strip():
                fatal(f"[FATAL] 豁免条目 #{i} 缺 {f}（或为空白）：{e}")
        if e["direction"] not in ALLOW_DIRECTIONS:
            fatal(f"[FATAL] 豁免条目 #{i} 方向非法：{e['direction']}（可用 {ALLOW_DIRECTIONS}）")
    return entries

MAP_LEAVES = ("BTreeMap", "HashMap", "HashSet", "IndexMap", "BTreeSet")
NL = chr(10)

# 注释行里的"键位"：行首或分隔符之后的标识符（可带 `段.` 前缀）紧跟 `=`。
# 只认这种形状，是为了不把手写散文里的 `x=` 之类算成"这个旋钮被说明过了"。
KEY_ASSIGN_RE = re.compile(
    r"(?:^|[\s\[(（，。：:;,])([A-Za-z_][A-Za-z0-9_]{1,}(?:\.[A-Za-z_][A-Za-z0-9_]{1,})*)\s*="
)
# 反引号里的标识符（含 `[server].key` / `a.b` 点号形式）一律取末段
BACKTICK_ID_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_]{1,}(?:\.[A-Za-z_][A-Za-z0-9_]{1,})*)`")
# 注释里的环境变量名：大写蛇形且**至少含一个下划线**（`S3_BUCKET`、`UPLOAD__S3__ACCESS_KEY`）。
# 含下划线这一条是判别器：散文里的 `AES`/`S3`/`P0-67` 都不会被算成"这个旋钮有环境变量通道"。
ENV_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9_]{2,}[A-Z0-9])(?![A-Z0-9_])")


def read(path: str) -> str:
    if not os.path.isfile(path):
        fatal(f"[FATAL] 判据源缺失：{path}")
    return io.open(path, encoding="utf-8", errors="replace").read()


def mask_comments_and_strings(text: str, mask_strings: bool = True) -> str:
    """把注释（及可选地字符串字面量）的**内容**替换为空格（保长度/换行/列位），其余原样保留。

    b207 F3：花括号配对必须在"代码视图"上做——doc 注释里的不平衡 `}`（如 `/// 见 } 分支`）
    或字符串里的 `{`/`}` 若被当结构边界，会让 split_structs 提前截断、整个 struct 的字段全漏，
    判据静默假绿。

    b215：本函数原是一份手写 Rust 词法（块注释遇首个 `*/` 即停、不认嵌套），是 b214
    `lib.rust_lex` 单一事实源收口时漏掉的第 5 份副本。嵌套块注释 `/* 外 /* 内 */ 这里有个 } */`
    内层的 `}` 会残留到代码视图、被 split_structs 当闭合花括号 ⇒ 后续字段整段漏（合成反例
    实测 C1 从应 FAIL 变假绿 PASS）。现统一委托 rust_lex：等长掩码、块注释嵌套 depth、
    字符串/字符/raw string 全按 Rust 实在词法处理，与其余门禁逐字节同口径。

    `mask_strings=False` 时只剥注释、保留字符串内容（供 struct_fields 解析默认值用）。
    """
    return rust_mask_noise(text) if mask_strings else "\n".join(rust_code_lines(text))


def split_structs(text: str) -> dict[str, str]:
    """`pub struct Name { ... }` → 花括号配对的体（只取顶层结构体，函数体内嵌套不收）。

    b207 F3：配对在 mask_comments_and_strings 的代码视图上做，避免注释/字符串里的
    不平衡括号提前截断；body 仍从**原文**截取（下游 struct_fields 需要原始字段文本）。
    """
    out: dict[str, str] = {}
    view = mask_comments_and_strings(text)
    for m in re.finditer(r"pub struct ([A-Za-z0-9_]+)\s*\{", view):
        name = m.group(1)
        i = view.index("{", m.start())
        depth = 0
        for j in range(i, len(view)):
            if view[j] == "{":
                depth += 1
            elif view[j] == "}":
                depth -= 1
                if depth == 0:
                    out[name] = text[i + 1 : j]  # 原文截取，保字段文本
                    break
    return out


DEFAULT_WRAPPERS = (
    re.compile(r"^Some\((?P<v>.*)\)$"),
    re.compile(r"^(?P<v>.*)\.to_string\(\)$"),
    re.compile(r"^(?P<v>.*)\.to_owned\(\)$"),
    re.compile(r"^String::from\((?P<v>.*)\)$"),
    re.compile(r"^PathBuf::from\((?P<v>.*)\)$"),
    re.compile(r"^(?P<v>.*)\.into\(\)$"),
)


def unwrap_default_body(body: str) -> str:
    """剥掉 Rust 默认值的常见包装：`Some(x)` / `"x".to_string()` / `String::from("x")`。

    不剥这一层的后果是实测出来的：`default_log_file_path() -> String { "logs".to_string() }`
    取不到默认值 ⇒ C3 直接跳过该键，"模板把 logs 写成 var/log/stepby"这种真漂移**判不红**
    （变异证伪第 ④ 刀第一次就是这么漏的）。"取不到数"必须显式记不可判定，
    但更必须先尽力把数取出来。
    """
    v = body.strip()
    for _ in range(4):
        prev = v
        for rx in DEFAULT_WRAPPERS:
            m = rx.match(v)
            if m:
                v = m.group("v").strip()
        if v == prev:
            break
    return v


def parse_default_fns(text: str) -> dict[str, str]:
    """`fn default_x() -> T { 字面量 }` → {fn 名: 字面量}。

    收三种函数体：**裸字面量**（`8080` / `"stepby"` / `true`）、**纯数字算式**
    （`30 * 24 * 3600` ⇒ 2592000）与**上面两种再套一层常见包装**（`Some(30)`、
    `"logs".to_string()`）。后两支不是可选装饰：本仓 TTL 类默认值普遍写成算式、
    String 类普遍写 `.to_string()`，取不出来就只能记"不可判定"，
    C3 值对账会漏掉整族时长与路径旋钮。
    算式求值走 **ast 白名单解释器**（只允许整数字面量 / 一元负号 / `+ - * / % //` / 括号），
    不用 `eval`：判据脚本读的是仓库文本，任何"把读到的字符串当代码执行"的通道都不该存在。
    """
    out: dict[str, str] = {}
    for m in re.finditer(r"fn\s+(default_\w+)\s*\([^)]*\)\s*(?:->[^{]+)?\{(.*?)\}", text, re.S):
        body = unwrap_default_body(m.group(2))
        if re.fullmatch(r'"[^"]*"|[0-9_]+|true|false|(\d+\.\d+)', body.replace("_", "")):
            out[m.group(1)] = body
            continue
        v = eval_int_expr(body.replace("_", ""))
        if v is not None:
            out[m.group(1)] = str(v)
    return out


def eval_int_expr(expr: str) -> int | None:
    """纯整数算式 → int；不是"只有数字与四则运算"的形状一律返回 None（记不可判定）。"""
    import ast

    if not expr or not re.fullmatch(r"[\d\s+\-*/%().]+", expr):
        return None
    try:
        node = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None

    def ev(n: ast.AST) -> int:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, int):
            return n.value
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            v = ev(n.operand)
            return v if isinstance(n.op, ast.UAdd) else -v
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if isinstance(n.op, (ast.Div, ast.FloorDiv)):
                return a // b if b else 0
            if isinstance(n.op, ast.Mod):
                return a % b if b else 0
        raise SyntaxError("not an integer arithmetic node")

    try:
        return ev(node)
    except Exception:
        return None


def split_items(body: str) -> list[str]:
    """结构体体 → 顶层条目列表（按**深度 0 的逗号**切分，`<>`/`()`/`{}`/字符串内部不切）。

    为什么不按行切：真实 settings.rs 里既有 `pub x: Option<u32>,` 一行到底，
    也有 `pub y: BTreeMap<
    String,
    String,
>,` 与带 `#[serde(...)]` 多行属性。
    按行切会把类型截断成"永远不结算"，上一版就是这么把 30 个结构体解析成 0 个键的
    （判据读不到输入时必须响亮失败，本函数由自检 ② 与⑲ 双向钉住）。
    """
    items: list[str] = []
    buf: list[str] = []
    depth = 0
    in_str: str | None = None
    i = 0
    while i < len(body):
        ch = body[i]
        if in_str:
            buf.append(ch)
            if ch == "\\" and i + 1 < len(body):
                buf.append(body[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            buf.append(ch)
        elif ch in "<([{":
            depth += 1
            buf.append(ch)
        elif ch in ">)]}":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            items.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    if "".join(buf).strip():
        items.append("".join(buf))
    return items


def struct_fields(body: str) -> list[tuple[str, str, list[str]]]:
    """结构体体 → [(字段名, 类型, serde 属性列表)]，按声明顺序。

    条目内先剥注释（`//`、`///`、`/* */`），再取 `#[...]` 属性与 `pub 名: 类型`。
    """
    # b207 F3 同类：注释剥离复用词法视图（只剥注释、保字符串内容供默认值解析）。
    # 原实现只剥整行 `//` + 块注释正则，行尾 `//` 注释会残留并吞掉后续字段；且块注释里的
    # 伪 `*/` 会误截。mask_comments_and_strings(mask_strings=False) 正确处理三种情形。
    cleaned = mask_comments_and_strings(body, mask_strings=False)
    fields: list[tuple[str, str, list[str]]] = []
    for item in split_items(cleaned):
        attrs = re.findall(r"#\[[^\]]*\]", item)
        decl = re.sub(r"#\[[^\]]*\]", "", item).strip()
        m = re.match(r"(?:pub\s+)?([A-Za-z0-9_]+)\s*:\s*(.+)$", decl, re.S)
        if not m:
            continue
        fields.append((m.group(1), " ".join(m.group(2).split()), [a.strip() for a in attrs]))
    return fields


def strip_option(ty: str) -> str:
    ty = ty.strip()
    m = re.match(r"^Option<\s*(.+?)\s*>$", ty)
    return m.group(1) if m else ty


def _toml_value_part(raw: str) -> str:
    """取 TOML 值部分（去掉**字符串外**的行尾注释），保引号原样供 C3 值对账。

    b216：此前用 `raw.split("#")[0]`，违反 TOML 规范——引号字符串里的 `#` 不是注释。
    合法值 `k = "a#b"` / `secret = "p#w#d"` 被裸截成 `"a` / `"p`，C3 随即把"代码默认与
    模板一致"误报成 value-diff（可运行假红，probe_B）。现按引号状态推进：只在 quote=""
    时遇到 `#` 才截断，`\\` 转义正确跳过（与代码侧 lib.rust_lex 的"字符串内符号不算
    分隔符"同口径）。
    """
    quote = ""
    esc = False
    for i, ch in enumerate(raw):
        if quote:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = ""
            continue
        if ch in ('"', "'"):
            quote = ch
            continue
        if ch == "#":
            return raw[:i].strip()
    return raw.strip()


def _toml_code_line(raw: str) -> str:
    """TOML 行的代码部分（引号感知地剥行尾注释）——段头识别的单一事实源。

    b217 G2：`[scim] # identity` 这类带行尾注释的段头，旧正则 `^\\[…\\]$` 要求行尾
    紧邻 `]`，整段漏识 ⇒ 段级 missing-section + 键级 template-only 双假红。与键值的
    `_toml_value_part` 同源地剥注释（不另写正则副本），两侧口径不再漂移。
    """
    stripped = raw.strip()
    if not stripped or stripped.startswith("#"):
        return ""
    return _toml_value_part(stripped).strip()


def toml_template(text: str) -> dict[str, str]:
    """模板 → {"段.键": 原始字面量}；顶层 `key = value` 的段名为 ""。

    只认**未注释**的行：`# key = x` 是"说明该键可选"，不是配置面的一部分
    （把它算进来会让 C2 永远扫不出真的死键，把真的注释建议算成键也是误报源）。
    """
    out: dict[str, str] = {}
    section = ""
    for raw in text.split("\n"):
        line = _toml_code_line(raw)
        if not line:
            continue
        m = re.match(r"^\[\[?([A-Za-z0-9_.\"-]+)\]?\]?$", line)
        if m:
            section = m.group(1).strip('"')
            continue
        m = re.match(r"^([A-Za-z0-9_\"-]+)\s*=\s*(.+)$", line)
        if m:
            key = m.group(1).strip('"')
            path = f"{section}.{key}" if section else key
            out[path] = _toml_value_part(m.group(2))
    return out


def is_map_type(ty: str) -> bool:
    """类型是不是 map/set 形——**含全路径写法**（`std::collections::BTreeMap<…>`）。

    判据取"尖括号前的最后一段标识符"，不取字符串前缀：`settings.rs` 里两种写法都真实存在
    （裸 `HashMap<String, X>` 与 `std::collections::BTreeMap<String, toml::Value>`），
    按 `startswith("BTreeMap<")` 匹配时后者不算 map ⇒ 收集/透传字段被当成一个具名配置键点名
    （b84 实测由 `unknown_keys` 暴露——判据把自己的输入形状想窄了，不是代码有漂移）。
    """
    head = ty.strip().split("<", 1)[0].strip()
    return head.rsplit("::", 1)[-1].strip() in MAP_LEAVES


def serde_items(attrs: list[str]) -> set[str]:
    """`#[serde(default, flatten)]` → `{"default", "flatten"}`（小写、`=` 右侧丢弃）。

    必须**解析参数表**再判成员，不得写 `"serde(flatten)" in attr_text` 这类连续字面匹配：
    同一语义有多种合法写法（`serde(flatten)` / `serde(default, flatten)` /
    `serde(flatten, skip_serializing)`），字面匹配对带逗号的写法**恒不成立**，
    于是"跳过对账"的收集器字段被报成"能力不可发现的键"（b84 实测同一条缺陷的第二半）。
    """
    items: set[str] = set()
    for a in attrs:
        m = re.match(r"#\[serde\(([\s\S]*)\)\]$", a.strip())
        if not m:
            continue
        for part in split_items(m.group(1)):
            p = part.strip().lower()
            if p:
                items.add(p.split("=", 1)[0].strip())
    return items


def expand(
    structs: dict[str, str],
    defaults: dict[str, str],
    tuple_names: set[str],
    root: str = "Settings",
    opens: set[str] | None = None,
) -> dict[str, str]:
    """结构体 → 配置路径全集 {"段.键": 默认值表达式或 ""}。

    `opens`（批八十五 项 B 新增，可选、默认不收集 ⇒ 三条老判据行为逐字节不变）：
    把"键集开放"的路径记下来——map 形字段、`#[serde(transparent)]` 元组新类型、
    以及 flatten 收集器。这些位置**结构上接受任意子键**（`[features]` 的 `nav.l3`），
    运行时的未知键判据必须跳过整支，否则每个能力位都被报成拼错的键。
    """
    out: dict[str, str] = {}
    # b649：`active` 必须按调用路径入栈/出栈（祖先链），不能是全局 `seen`：
    # 同一个共享嵌套结构体（如 `InfraTlsConfig` 同时用于 `[database.tls]` 与
    # `[redis.tls]`）在第二处会被首处的全局 seen 永久截断 ⇒ 第二段的全部子键
    # 既进不了 schema 也被 C2 误报成"模板有、结构体无"死键。
    # 祖先链仍能拦住真正的递归结构体（A→B→A），但允许同类型在不同段各展开一次。
    active: set[str] = set()

    def walk(struct: str, prefix: str) -> None:
        if struct in active or struct not in structs:
            return
        active.add(struct)
        try:
            _walk_fields(struct, prefix)
        finally:
            active.discard(struct)

    def _walk_fields(struct: str, prefix: str) -> None:
        for name, ty, attrs in struct_fields(structs[struct]):
            joined = f"{prefix}.{name}" if prefix else name
            attr_text = " ".join(attrs)
            items = serde_items(attrs)
            inner0 = strip_option(ty)
            if "flatten" in items and opens is not None and is_map_type(inner0):
                # flatten + map：任意键落在**本段**（`alpha` 段里的 `alpha.<任意>`）
                opens.add(prefix or joined)
            if "skip" in items or "flatten" in items:
                continue
            rm = re.search(r'serde\(rename\s*=\s*"([^"]+)"', attr_text)
            path = f"{prefix}.{rm.group(1)}" if (rm and prefix) else (rm.group(1) if rm else joined)
            inner = strip_option(ty)
            if inner in structs:
                # 类型是另一个已知结构体 ⇒ 它是一个段（或段里的子段）
                walk(inner, path)
                continue
            if is_map_type(inner):
                if opens is not None:
                    opens.add(path)
                continue  # map 形（含 `#[serde(transparent)]` 新类型）：键集由各自的注册表锁管
            if inner in tuple_names:
                if opens is not None:
                    opens.add(path)
                continue  # 新类型元组结构体（如 FeaturesConfig）：同上，不是一段具名字段
            dv = ""
            dm = re.search(r'serde\(default\s*=\s*"([^"]+)"\)', attr_text)
            if dm and dm.group(1) in defaults:
                dv = defaults[dm.group(1)]
            out[path] = dv
    walk(root, "")
    return out


def norm_val(v: str) -> str:
    v = v.strip()
    if v.startswith('"') and v.endswith('"'):
        return v[1:-1]
    return v.replace("_", "")


def tuple_structs(text: str) -> set[str]:
    """`pub struct X(...)` 元组/新类型结构体（不是花括号体，expand 里必须单独识别）。"""
    return set(re.findall(r"pub struct ([A-Za-z0-9_]+)\s*\(", text))


def doc_tokens(text: str) -> set[str]:
    """模板**注释行**里被说明过的标识符集合（小写键名 + 大写环境变量名混装，按原样收）。

    本仓模板的既有惯例是用注释行表达"这是个可选旋钮、默认值如此"
    （`# mode = "auto"（**默认**）`、`#   retention_mode = "delete"`、
    `#   frontend_vital_retention_days = 7   前端异常……`）。
    这类键**不是**生效配置行（toml_template 已排除），但能力**是可发现的** ⇒ C1 不该点名。
    环境变量是本项目的一等配置通道（`settings.rs::load` 里 `std::env::var` 覆盖配置文件），
    所以注释里的 `CONFIG_ENC_KEY` / `SCIM_BEARER_TOKEN` 同样算"这个旋钮对外可发现"。
    判据口径：只认注释行里的"键位 `=`"、反引号标识符、大写蛇形环境变量名三种形状，
    不做全文子串匹配——否则 `mode` 会被 `response_mode` 之类的正文洗掉，
    那等于把判据关掉（自检 ⑧/⑨/⑯a-⑯c 双向钉住各支）。

    已知限制（改口径属另立批次）：只看键名末段、不看它属于哪个段的注释块，
    因此"同名键出现在别的段的说明里"会被算成已文档化。由自检 ⑰ 钉住这一行为——
    想收紧它，先让那条用例红。
    """
    out: set[str] = set()
    for raw in text.split(NL):
        line = raw.strip()
        if not line.startswith("#"):
            continue
        body = line.lstrip("#").strip()
        for m in KEY_ASSIGN_RE.finditer(body):
            out.add(m.group(1).split(".")[-1])
        for m in BACKTICK_ID_RE.finditer(body):
            out.add(m.group(1).split(".")[-1])
        for m in ENV_TOKEN_RE.finditer(body):
            if "_" in m.group(1):
                out.add(m.group(1))
    return out


def env_names(path: str) -> set[str]:
    """配置路径 → 该键可能对应的环境变量名集合。

    本仓环境变量命名并不统一（`SCIM_BEARER_TOKEN` 单下划线、`UPLOAD__S3__ACCESS_KEY`
    双下划线分段、`S3_ACCESS_KEY` 只带最近一段），所以按"该键在模板里以任一既有写法被提过"
    来判可发现，而不是挑一种写法。
    ⚠️ 候选**必须以键名结尾**：只由段名拼出来的名字（`UPLOAD__S3`）不算——否则模板里一句
    `--env UPLOAD__S3__*` 的散文就会把该段所有密钥类旋钮一并"洗成已文档化"（自检 ⑯d 钉住）。
    """
    parts = path.split(".")
    ups = [p.upper() for p in parts]
    leaf = ups[-1]
    out = {leaf}
    for i in range(len(ups) - 1):
        seg = ups[i:]
        out.add("_".join(seg))
        out.add("__".join(seg))
    return out


def is_documented(path: str, tokens: set[str]) -> bool:
    return path.split(".")[-1] in tokens or bool(env_names(path) & tokens)


def value_diffs(code: dict[str, str], tmpl: dict[str, str]) -> tuple[list[str], int]:
    """C3 值对账（纯函数，scan 与自检共用同一份口径）：返回[(键, 代码默认, 模板值)…] 与不可判定条数。

    只在两侧都有该键、且代码侧默认值取成了字面量/算式时判；取不出来的记"不可判定"，
    **既不判红也不冒充通过**（"取不到数"被读成"没有失败"是本仓反复立案的形态）。
    """
    out: list[str] = []
    undecidable = 0
    for p, dv in sorted(code.items()):
        if p not in tmpl:
            continue
        if dv == "":
            undecidable += 1
            continue
        if norm_val(dv) != norm_val(tmpl[p]):
            out.append((p, dv, tmpl[p]))
    return out, undecidable


def toml_sections(text: str) -> set[str]:
    """模板里**生效的** `[段]` / `[a.b]` 段名集合（注释里的 `# [x]` 不算）。

    b217 G2：段头带行尾注释（`[scim] # identity`）时，先经 `_toml_code_line` 剥注释
    再认段，与 `toml_template` 同源——两处不再各写一份"行首/行尾"口径。
    """
    out: set[str] = set()
    for raw in text.split(NL):
        line = _toml_code_line(raw)
        if not line:
            continue
        m = re.match(r"^\[([A-Za-z0-9_.\"-]+)\]$", line)
        if m:
            out.add(m.group(1).strip('"'))
    return out


def reconcile(code: dict[str, str], tmpl: dict[str, str], doc: set[str],
              sections: set[str], allow: list[dict]) -> dict:
    """差集 + 值对账 + 豁免对账（纯函数，scan 与自检共用同一份口径）。

    返回 {"missing", "dead", "dead_sections", "value_diff", "undecidable", "unused"}。
    豁免必须打在**筛选前**的原始集合上：命中项会被剔走，若再拿剔完的集合判
    "这条豁免本轮是否命中"，则每条豁免都恒不命中 ⇒ 全部报"必须撤销"
    （豁免表反而变成常红源；自检 ⑱a 钉住这一支）。

    C1 两层口径（缺一不可，本仓实测两者各抓一类）：
    - **段级**：代码里 `a.b.k` 存在 ⇒ 模板必须有生效的 `[a.b]` 段。整段缺席时，
      键级"注释即文档"会把它洗掉——`scim.enabled` 的 `enabled` 在别的段被注释提过
      就算"可发现"，于是**整个 `[scim]` 段没进模板却一条不报**（自检 ⑲a/⑲b 钉住）。
      这正是当初立本判据的理由：spot-check 单测看得见被点名的键，看不见整段缺席。
    - **键级**：段存在时，`段.键` 没有生效行、但键名/环境变量名在注释里被说明过 ⇒ 不报
      （本仓模板惯例用 `# key = 值` 表达可选项；密钥类只走环境变量注入）。

    C3 值漂移同样可豁免（direction=`value-diff`），但那只用于**有意的模板起步值**
    （如 `[cache].mode`：代码缺省 auto、模板刻意取 local 并已写明理由），
    不得用来消化"模板抄错了一个字符串"。
    """
    implied = {p.rsplit(".", 1)[0] for p in code if "." in p}
    raw_sections = sorted(implied - sections)
    raw_missing = sorted(
        p for p in code
        if p not in tmpl and not is_documented(p, doc)
        and (p.rsplit(".", 1)[0] if "." in p else "") not in set(raw_sections)
    )
    raw_dead = sorted(p for p in tmpl if p not in code)
    raw_diff, undecidable = value_diffs(code, tmpl)

    def exempted(path: str, direction: str) -> bool:
        return any(e["path"] == path and e["direction"] == direction for e in allow)

    hit = {
        e["path"] + "|" + e["direction"]
        for e in allow
        if (e["direction"] == "code-only" and e["path"] in raw_missing)
        or (e["direction"] == "template-only" and e["path"] in raw_dead)
        or (e["direction"] == "missing-section" and e["path"] in raw_sections)
        or (e["direction"] == "value-diff" and e["path"] in {t[0] for t in raw_diff})
    }
    return {
        "missing": [p for p in raw_missing if not exempted(p, "code-only")],
        "dead": [p for p in raw_dead if not exempted(p, "template-only")],
        "dead_sections": [s for s in raw_sections if not exempted(s, "missing-section")],
        "value_diff": [t for t in raw_diff if not exempted(t[0], "value-diff")],
        "undecidable": undecidable,
        "unused": [e for e in allow if (e["path"] + "|" + e["direction"]) not in hit],
    }


def scan() -> dict:
    stext = read(SETTINGS)
    ttext = read(TEMPLATE)
    structs = split_structs(stext)
    defaults = parse_default_fns(stext)
    code = expand(structs, defaults, tuple_structs(stext))
    tmpl = toml_template(ttext)
    sections = toml_sections(ttext)
    doc = doc_tokens(ttext)
    if len(structs) < MIN_STRUCTS:
        fatal(f"[FATAL] 只解析到 {len(structs)} 个结构体（下限 {MIN_STRUCTS}）——解析坏了，结论不作数")
    if len(tmpl) < MIN_TEMPLATE_KEYS:
        fatal(f"[FATAL] 模板只解析到 {len(tmpl)} 个键（下限 {MIN_TEMPLATE_KEYS}）——读错文件？")
    if len(sections) < MIN_TEMPLATE_SECTIONS:
        fatal(f"[FATAL] 模板只解析到 {len(sections)} 个段（下限 {MIN_TEMPLATE_SECTIONS}）——段级判据不作数")

    allow = load_allow()
    out = reconcile(code, tmpl, doc, sections, allow)
    out.update({
        "structs": len(structs),
        "code_keys": len(code),
        "template_keys": len(tmpl),
        "template_sections": len(sections),
    })
    return out


# ==================== 生成物：运行时段 schema（批八十五 项 B） ====================

SCHEMA_PATH = os.path.join(ROOT, "stepby-axum", "src", "config", "config_schema.rs")

SCHEMA_HEADER = """// stepby-axum/src/config/config_schema.rs
//
// 生成物，请勿手工编辑：python scripts/config_parity_scan.py --emit-schema
// 唯一事实源 = src/config/settings.rs 的结构体字段（与 --gate 的 C1/C2 共用同一套解析器，
// 所以"手写一份已知键清单"这个 AGENTS 反复禁止的第二事实源在这里不成立）。
//
// 用途：启动时把配置文件里"没有被任何字段消费"的点分路径打成 WARN
// （实现在 config::config_paths，只 WARN、不拒绝、不回落：未知条目一律按忽略处理，
// 与改造前逐字节等价 —— fail-closed 在这里是错的方向，历史遗留键不得让存量部署起不来）。
//
// 陈旧性由两道**独立载体**共同钉住，缺一就可能静默腐化：
//   1) python scripts/config_parity_scan.py --check-schema：与结构体逐条对账
//      （run-gates.py 的 cfgparitygate 与 ci.yml 的 doc-gates 都接了）；
//   2) src/config/config_paths.rs 的真实模板正控：config.toml.example 的每个生效键
//      必须落在本表里 ⇒ 本表漏键时 cargo test 同样报红（跨语言双载体）。
"""


def schema_text(known: dict[str, str], opens: set[str]) -> str:
    """生成 Rust 源文本。排序稳定 ⇒ 同输入同字节（重生成只应产生真实差异）。"""
    lines = [SCHEMA_HEADER.rstrip("\n"), ""]
    lines.append("// 已知配置路径：`段.键`（顶层标量为裸键名），与 config.toml 的点分写法一致。")
    lines.append("pub const KNOWN_CONFIG_PATHS: &[&str] = &[")
    for p in sorted(known):
        lines.append(f'    "{p}",')
    lines.append("];")
    lines.append("")
    lines.append("// 键集**开放**的前缀：这些位置接受任意子键（map 形字段 / serde(transparent) 新类型，")
    lines.append("// 如 `[features]` 的能力位）。运行时判据整支跳过，否则每个能力位都会被报成拼错的键")
    lines.append("// ——那会把真信号淹成噪声（同 b69 oper_log 的教训）。")
    # 形态对齐 rustfmt（b420）：生成物会被 `cargo fmt --check` 扫到，而 rustfmt 对
    # "单行放得下"的数组一律折成一行（`&["features"]`）。旧实现无条件写多行 ⇒
    # 每次 `--emit-schema` 之后 `cargo fmt --check` 必红，下一个人只能再跑一次 fmt，
    # 然后下一次生成又把它写回去（判据与工具互相打脸）。此处按 rustfmt 的同一规则
    # 选择形态：单行长度（含 `pub const … = ` 前缀）不超过 100 列就单行。
    open_items = ", ".join(f'"{p}"' for p in sorted(opens))
    open_one_line = f"pub const OPEN_CONFIG_PREFIXES: &[&str] = &[{open_items}];"
    if len(open_one_line) <= 100:
        lines.append(open_one_line)
    else:
        lines.append("pub const OPEN_CONFIG_PREFIXES: &[&str] = &[")
        for p in sorted(opens):
            lines.append(f'    "{p}",')
        lines.append("];")
    return NL.join(lines) + NL


def real_schema_inputs() -> tuple[dict[str, str], set[str]]:
    stext = read(SETTINGS)
    structs = split_structs(stext)
    if len(structs) < MIN_STRUCTS:
        fatal(f"[FATAL] 只解析到 {len(structs)} 个结构体（下限 {MIN_STRUCTS}）——schema 不作数")
    opens: set[str] = set()
    known = expand(structs, parse_default_fns(stext), tuple_structs(stext), "Settings", opens)
    if len(known) < 60:
        fatal(f"[FATAL] 只解析到 {len(known)} 个配置路径（下限 60）——schema 不作数")
    return known, opens


def emit_schema() -> int:
    known, opens = real_schema_inputs()
    text = schema_text(known, opens)
    io.open(SCHEMA_PATH, "w", encoding="utf-8", newline="\n").write(text)
    print(
        f"EMIT_OK 已生成 {os.path.relpath(SCHEMA_PATH, ROOT).replace(os.sep, '/')}"
        f"：已知路径 {len(known)} 条 / 开放前缀 {len(opens)} 条（{', '.join(sorted(opens)) or '无'}）"
    )
    return 0


def parse_schema_lists(text: str) -> dict[str, list[str]]:
    """把 Rust 生成物读回成 `{常量名: [路径…]}`，**只看内容不看排版**。

    为什么不逐字节比对重算文本：`--emit-schema` 每行一项，而 `cargo fmt` 会把能放进
    100 列的数组折成一行（实测 `OPEN_CONFIG_PREFIXES` 只有 1 项时被折成
    `&["features"];`）⇒ committed 文件与重算文本**永远不等**，`--check-schema` 每次
    提交后必红。判据绑在格式化器上就是判据自己坏了（同 AGENTS ④"不得与环境耦合"），
    照着提示"再 --emit-schema 一次"只会红第二轮。真实要钉的是**键集**。
    """
    out: dict[str, list[str]] = {}
    for m in re.finditer(
        r"pub const (KNOWN_CONFIG_PATHS|OPEN_CONFIG_PREFIXES): &\[&str\] = &\[(.*?)\];",
        text,
        re.S,
    ):
        out[m.group(1)] = re.findall(r'"([^"]*)"', m.group(2))
    return out


def schema_drift(want: dict[str, list[str]], have: dict[str, list[str]]) -> list[str]:
    """把两侧键集归一成"漂移条目"——`--check-schema` 与自检 ㉓ 共用这一份纯函数
    （两处各写一遍比较式必然漂移，同 dataset-window.mjs 那条纪律）。
    返回空列表 = 一致；排版不参与，只有内容与多重性参与。"""
    out: list[str] = []
    for name, items in have.items():
        dups = sorted({p for p in items if items.count(p) > 1})
        if dups:
            out.append(f"{name} 含重复项：{dups}")
    for name, w in want.items():
        h = sorted(have.get(name, []))
        only_file = sorted(set(h) - set(w))
        only_code = sorted(set(w) - set(h))
        if only_file:
            out.append(
                f"{name} 文件里有、结构体没有（结构体已删该键 ⇒ 运行时不再拦拼错）："
                f"{only_file[:12]}"
            )
        if only_code:
            out.append(
                f"{name} 结构体里有、文件里没有（新增键在运行时会被报成拼错的键）："
                f"{only_code[:12]}"
            )
    return out


def check_schema() -> int:
    """committed 生成物的**键集**必须等于当下重算的结果，否则红（漂移=判据读自己的旧断面）。"""
    if not os.path.isfile(SCHEMA_PATH):
        fatal(f"[FATAL] schema 文件不存在：{SCHEMA_PATH}（跑 --emit-schema 生成后提交）")
    known, opens = real_schema_inputs()
    want = {"KNOWN_CONFIG_PATHS": sorted(known), "OPEN_CONFIG_PREFIXES": sorted(opens)}
    have = parse_schema_lists(read(SCHEMA_PATH))
    missing_consts = [k for k in want if k not in have]
    if missing_consts:
        fatal(f"[FATAL] schema 文件里解析不到 {missing_consts}——采集面坏了，结论不作数")
    if len(have["KNOWN_CONFIG_PATHS"]) < 60:
        fatal(
            f"[FATAL] schema 只解析到 {len(have['KNOWN_CONFIG_PATHS'])} 条已知路径（下限 60）"
            "——是解析器读不到内容，不是配置面变小了"
        )
    drift = schema_drift(want, have)
    if not drift:
        print(
            f"✅ 配置 schema 与结构体逐条一致：已知路径 {len(known)} / 开放前缀 {len(opens)}"
        )
        return 0
    print(f"❌ 配置 schema 与结构体已漂移（{len(drift)} 条）：")
    for d in drift[:12]:
        print(f"   {d}")
    print("   ⇒ 处置：python scripts/config_parity_scan.py --emit-schema 重生成后一并提交"
          "（不得手工改本文件——它和结构体是两个事实源）")
    return 1


# ==================== 自检：合成双向 + 真实文件正控 ====================

SYNTH_SETTINGS = '''
pub struct Settings {
    #[serde(default)]
    pub alpha: AlphaConfig,
    #[serde(default = "default_version")]
    pub config_version: u32,
    #[serde(default)]
    pub beta: BetaConfig,
}
fn default_version() -> u32 { 3 }
pub struct AlphaConfig {
    pub host: String,
    #[serde(default = "default_port")]
    pub port: u32,
    #[serde(default = "default_ttl")]
    pub ttl_secs: u64,
    #[serde(default = "default_note")]
    pub note: String,
    #[serde(default = "default_maybe")]
    pub maybe: Option<u32>,
    #[serde(skip)]
    pub internal_only: u32,
    #[serde(rename = "retry_count")]
    pub retries: u32,
    pub list: Vec<String>,
    #[serde(default, flatten)]
    pub collector: String,
    pub qualified: std::collections::BTreeMap<String, u32>,
    #[serde(skip_serializing)]
    pub still_a_key: String,
}
fn default_port() -> u32 { 8080 }
fn default_ttl() -> u64 { 30 * 24 * 3600 }
fn default_note() -> String { "hi".to_string() }
fn default_maybe() -> Option<u32> { Some(7) }
pub struct BetaConfig {
    pub enabled: bool,
}
'''
SYNTH_TEMPLATE = '''
config_version = 3

[alpha]
host = "0.0.0.0"
port = 7070
ttl_secs = 2592000
note = "hi"
maybe = 7
list = ["a"]
still_a_key = "yes"
# retry_count = 3   ← 本仓模板惯例：注释行表达"这是个可选旋钮，默认值如此"
#   （按"注释即文档"口径不得报；自检 ⑨ 另判模板里彻底没提的键）

[beta]
enabled = true

[gamma]
stray = 1
'''


def selftest() -> int:
    bad = 0
    n_synth = 0
    n_real = 0

    def check(name: str, ok: bool, detail: str = "", real: bool = False) -> None:
        # 条数由脚本自打（b83 纪律）：写死数字的那一行在自检里加一条用例时不会报错，
        # 只会让打印出来的"31 条双向"和实际跑掉的用例数悄悄脱钩——文档漂移搬进了工具内部。
        nonlocal bad, n_synth, n_real
        if not ok:
            bad += 1
        if real:
            n_real += 1
        else:
            n_synth += 1
        print(f"  {'✅ [OK]' if ok else '❌ [BAD]'} {name}{'—— ' + detail if detail else ''}")

    structs = split_structs(SYNTH_SETTINGS)
    defaults = parse_default_fns(SYNTH_SETTINGS)
    check("① 结构体解析：三个都要认出来", len(structs) == 3, f"实得 {sorted(structs)}")
    # b207 F3：注释/字符串里的不平衡花括号不得提前截断 struct 体（否则字段全漏判据假绿）。
    f3_src = (
        "pub struct Settings {\n"
        "    /// 见 } 分支（注释里的右括号不是结构体闭合）\n"
        '    pub server: String, // default "prefix{"\n'
        "    pub log_file: String,\n"
        "    pub port: u16,\n"
        "}\n"
    )
    f3_body = split_structs(f3_src).get("Settings", "")
    f3_fields = {n for n, _, _ in struct_fields(f3_body)}
    check("①b F3 注释/字符串内不平衡括号不得截断 struct 体",
          f3_fields == {"server", "log_file", "port"}, f"实得字段 {sorted(f3_fields)}")
    # 反向正控：真闭合括号仍必须被识别（防止"一律扫到文件尾"的假修）。
    f3_two = "pub struct A { pub x: u16, }\npub struct B { pub y: u16, }\n"
    f3_two_structs = split_structs(f3_two)
    check("①c F3 反向正控：两个相邻 struct 仍各自闭合",
          set(f3_two_structs) == {"A", "B"} and "x" in f3_two_structs.get("A", "")
          and "y" not in f3_two_structs.get("A", ""), f"实得 {sorted(f3_two_structs)}")
    # b215：嵌套块注释 `/* 外 /* 内 */ 误导 } */` 的内层闭合后，残留的 `}` 不得被
    # split_structs 当结构体闭合（此前手写 mask 遇首个 */ 即停 ⇒ 字段整段漏 ⇒ C1 假绿）。
    f3_nested = (
        "pub struct Settings {\n"
        "    /* 外层 /* 内层说明 */ 这里有个 } 误导花括号配对 */\n"
        "    pub enabled: bool,\n"
        "    pub base_dn: String,\n"
        "}\n"
    )
    f3_nested_fields = {n for n, _, _ in struct_fields(split_structs(f3_nested).get("Settings", ""))}
    check("①d F3 嵌套块注释内的 } 不得截断 struct 体（b215 单一源收口）",
          f3_nested_fields == {"enabled", "base_dn"}, f"实得字段 {sorted(f3_nested_fields)}")
    # b649：同一共享嵌套结构体被两个段字段复用时，两段都必须展开（全局 seen 会把
    # 第二处永久截断，真实树上 `[redis.tls]` 四个键因此既进不了 schema 又被报死键）。
    shared_src = (
        "pub struct Shared { pub mode: String, }\n"
        "pub struct Db { pub tls: Shared, }\n"
        "pub struct Redis { pub tls: Shared, }\n"
        "pub struct Cycle { pub next: Cycle, pub leaf: String, }\n"
        "pub struct Settings { pub database: Db, pub redis: Redis, pub cycle: Cycle, }\n"
    )
    shared_code = expand(split_structs(shared_src), {}, set())
    check("①e 共享嵌套结构体按路径各展开一次，且真递归结构体仍能终止",
          {"database.tls.mode", "redis.tls.mode", "cycle.leaf"} <= set(shared_code),
          f"实得 {sorted(shared_code)}")
    code = expand(structs, defaults, tuple_structs(SYNTH_SETTINGS))
    tmpl = toml_template(SYNTH_TEMPLATE)
    doc = doc_tokens(SYNTH_TEMPLATE)
    # 键形状：段.键；rename 用模板名；skip 不进面；Vec 是**真键**必须进面
    check("② 嵌套展开：段.键 路径必须存在（上一版原型的致命伤就是这里）",
          "alpha.host" in code and "beta.enabled" in code and "config_version" in code,
          f"实得 {sorted(code)}")
    check("③ serde(rename) 必须按模板名对账", "alpha.retry_count" in code and "alpha.retries" not in code)
    check("④ skip 不进面，但 Vec 是真配置键必须进面（漏了它 = C2 假阳性 7 条的来源）",
          "alpha.internal_only" not in code and "alpha.list" in code)
    # b84 实测：真实 `--gate` 把 `unknown_keys` 报成"能力不可发现的键"，坏的不是代码而是这把判据
    # 自己的两处形状假设——① serde 成员用连续字面匹配（`serde(default, flatten)` 的逗号写法恒不成立）
    # ② map 形用 startswith("BTreeMap<")（`std::collections::BTreeMap<…>` 全路径写法认不出）。
    # 对照组 `still_a_key` 防的是"把规则放宽成含 skip 字样就跳过"——那等于把 skip 规则关掉。
    check("㉒a serde 成员必须解析参数表：`#[serde(default, flatten)]` 的收集器不得进面",
          "alpha.collector" not in code, f"实得 {sorted(code)}")
    check("㉒b map 形必须认全路径写法：`std::collections::BTreeMap<…>` 不是具名配置键",
          "alpha.qualified" not in code, f"实得 {sorted(code)}")
    check("㉒c 反脆弱（对照组真受约束）：`skip_serializing` 不是 `skip`，该键必须照常进面",
          "alpha.still_a_key" in code, f"实得 {sorted(code)}")
    check("⑤ 默认值解析：函数体是字面量的要取到", code.get("alpha.port") == "8080", f"实得 {code.get('alpha.port')!r}")
    check("⑤b 常见包装必须剥掉（`\"x\".to_string()` / `Some(7)`）：取不出值 = C3 整族静默跳过",
          code.get("alpha.note") == '"hi"' and code.get("alpha.maybe") == "7",
          f"实得 note={code.get('alpha.note')!r} maybe={code.get('alpha.maybe')!r}")
    bad_note = dict(tmpl)
    bad_note["alpha.note"] = '"bye"'
    check("⑤c 剥完包装 C3 才真判得动：模板 note 写 bye 而默认 hi ⇒ 必须点名",
          sorted(x[0] for x in value_diffs(code, bad_note)[0]) == ["alpha.note", "alpha.port"],
          f"实得 {sorted(x[0] for x in value_diffs(code, bad_note)[0])}")
    vd_allow = [{"path": "alpha.port", "direction": "value-diff", "why": "合成：有意的模板起步值"}]
    vd_hit = reconcile(code, bad_note, doc, toml_sections(SYNTH_TEMPLATE), vd_allow)
    check("⑤d value-diff 豁免只挡已登记的键、且命中时不得报'撤销'；未命中的条目必须报撤销",
          sorted(x[0] for x in vd_hit["value_diff"]) == ["alpha.note"]
          and vd_hit["unused"] == [], f"实得 {vd_hit['value_diff']} unused={vd_hit['unused']}")
    check("⑥ 默认值是算式时必须算出来（本仓 TTL 类普遍写 30 * 24 * 3600，算不出=C3 漏判整族）",
          code.get("alpha.ttl_secs") == "2592000", f"实得 {code.get('alpha.ttl_secs')!r}")
    check("⑥b 反脆弱：算式求值只吃数字与四则运算，含名字/下标/调用一律 None（判据读仓库文本，不得有执行通道）",
          eval_int_expr("1 + 2*3") == 7 and eval_int_expr("__import__('os')") is None
          and eval_int_expr("(1 + 2") is None and eval_int_expr('format!("x")') is None)
    check("⑦ 模板注释行不得算成生效键", "alpha.retry_count" not in tmpl and "beta.enabled" in tmpl)
    check("⑧ 注释里的键名进'已文档化'集合（本仓模板惯例：# key = 值 表达可选项）",
          "retry_count" in doc and "stray" not in doc, f"实得 {sorted(doc)}")
    # C1 的正控：把某个键从模板里**彻底删掉**（连注释都不留）时必须点名
    #   （走 reconcile 本体而不是自检里重写一遍口径——两处实现必漂，同 dataset-window 那条纪律）
    cut = SYNTH_TEMPLATE.replace('host = "0.0.0.0"' + NL, "")
    c1b = reconcile(code, toml_template(cut), doc_tokens(cut), toml_sections(cut), [])["missing"]
    check("⑨ C1 正控：模板里彻底没有的键必须点名（能力不可发现）",
          c1b == ["alpha.host"], f"实得 {c1b}")
    rec = reconcile(code, tmpl, doc, toml_sections(SYNTH_TEMPLATE), [])
    missing, dead = rec["missing"], rec["dead"]
    check("⑩ C1 方向：结构体有、模板既无生效行也无注释说明 ⇒ 点名",
          missing == [], f"实得 {missing}")
    check("⑪ C2 方向：模板有结构体无 ⇒ 点名（死键/拼错）",
          dead == ["gamma.stray"], f"实得 {dead}")
    diff = [x[0] for x in value_diffs(code, tmpl)[0]]
    check("⑫ C3 值对账：模板写 7070 而默认 8080 ⇒ 必须报这一条", diff == ["alpha.port"], f"实得 {diff}")
    # b216：字符串内的 '#' 不是 TOML 注释，值对账不得把它裸截成假差异（probe_B 假红）。
    hash_tmpl = toml_template('k = "a#b"\nsecret = "p#w#d"\nplain = 1 # 行尾注释\n')
    check("⑫c TOML 值：引号内 # 不截断、字符串外 # 才截（b216 假红修复）",
          hash_tmpl == {"k": '"a#b"', "secret": '"p#w#d"', "plain": "1"},
          f"实得 {hash_tmpl}")
    hash_code = {"k": '"a#b"'}
    check("⑫d C3 正控：代码默认与模板字符串值一致（含 #）不得报差异",
          value_diffs(hash_code, toml_template('k = "a#b"'))[0] == [],
          f"实得 {value_diffs(hash_code, toml_template('k = \"a#b\"'))[0]}")
    bad_tmpl = dict(tmpl)
    bad_tmpl["alpha.ttl_secs"] = "1"
    check("⑫b 算式默认值真进了 C3：模板把 2592000 写成 1 ⇒ 两条一起报",
          sorted(x[0] for x in value_diffs(code, bad_tmpl)[0]) == ["alpha.port", "alpha.ttl_secs"],
          f"实得 {sorted(x[0] for x in value_diffs(code, bad_tmpl)[0])}")
    ud = value_diffs(code, tmpl)[1]
    check("⑬ 反脆弱：默认值取不出来时不得判红、也不得冒充通过（单独记'不可判定'）",
          code.get("beta.enabled", "?") == "" and ud >= 2,
          f"beta.enabled 默认值 = {code.get('beta.enabled')!r}，不可判定 {ud} 条")
    check("⑭ 采集面下限必须拦错树（读不到结构体 = 一切结论作废）",
          len(split_structs("// 空文件\n")) == 0)
    # 元组/新类型结构体不得被当成"段"展开（features 那一型）
    ts = tuple_structs("pub struct FeaturesConfig(pub BTreeMap<String, Bool>);\npub struct X { a: u32 }")
    check("⑮ 元组结构体单独识别：它是 map 新类型，不是一段具名字段",
          ts == {"FeaturesConfig"}, f"实得 {sorted(ts)}")
    # 环境变量是本项目的一等配置通道（settings.rs::load 里 env::var 覆盖文件）⇒ 注释里
    # 出现过 `SCIM_BEARER_TOKEN` 就等于该旋钮可发现；但**散文里提到同名小写词不算**。
    env_doc = doc_tokens("# 生产环境通过环境变量 SCIM_BEARER_TOKEN 注入，不要写入配置文件\n")
    check("⑯a 环境变量写法被提过 ⇒ 该密钥类旋钮算'可发现'（故只补注释、不进模板生效行）",
          is_documented("scim.bearer_token", env_doc) and not is_documented("scim.enabled", env_doc))
    check("⑯b 反脆弱：散文里出现同名小写词不得算成文档（否则 C1 恒绿）",
          not is_documented("alpha.mode", doc_tokens("# 本段控制 response_mode 的取值范围")))
    check("⑯c 嵌套路径的环境变量两种写法都要认（本仓命名不统一：单/双下划线）",
          is_documented("upload.s3.access_key", doc_tokens("# UPLOAD__S3__ACCESS_KEY 注入"))
          and is_documented("upload.s3.access_key", doc_tokens("# S3_ACCESS_KEY 注入")))
    check("⑯d 反脆弱：只由**段名**拼出来的写法不得给整段旋钮发文档合格证"
          "（否则一句 `UPLOAD__S3__*` 就洗掉该段所有密钥）",
          not is_documented("upload.s3.secret_key", doc_tokens("# 亦可用 UPLOAD__S3__* 形式注入")))
    # 已知限制必须"改它必先红"（同 b82 ⑬ first_attribute_wins 那条纪律）：
    # 键名只按末段比对，所以别的段的注释里出现过同名末段 ⇒ 本判据算它"已文档化"。
    lim_doc = doc_tokens("# [gamma]\n# chunk_ttl = 600（别的段的说明）\n")
    lim = reconcile({"alpha.chunk_ttl": "", "alpha.brand_new_knob": "", "alpha.mode": ""},
                    {}, lim_doc, {"alpha"}, [])["missing"]
    check("⑰ 末段同名跨段豁免是本判据的**已知限制**（收紧它必须让这条先红）",
          lim == ["alpha.brand_new_knob", "alpha.mode"], f"实得 {lim}")
    # 豁免对账必须打在筛选前的集合上（写成打在筛选后 ⇒ 每条豁免恒"未命中"、常红）
    r_code = {"alpha.k1": "", "alpha.k2": ""}
    r_allow = [
        {"path": "alpha.k1", "direction": "code-only", "why": "合成：真命中"},
        {"path": "alpha.zz", "direction": "code-only", "why": "合成：本轮已不存在，必须撤销"},
    ]
    rec = reconcile(r_code, {}, set(), {"alpha"}, r_allow)
    m, d, ds, u = rec["missing"], rec["dead"], rec["dead_sections"], rec["unused"]
    check("⑱a 命中的豁免被剔走且不算'未命中'；过期豁免必须点名撤销",
          m == ["alpha.k2"] and d == [] and ds == [] and [e["path"] for e in u] == ["alpha.zz"],
          f"实得 missing={m} dead={d} sections={ds} unused={[e['path'] for e in u]}")
    check("⑱b 反脆弱：豁免方向写错（template-only 用来挡 code-only 缺口）不得生效",
          reconcile(r_code, {}, set(), {"alpha"},
                    [{"path": "alpha.k1", "direction": "template-only", "why": "x"}])["missing"]
          == ["alpha.k1", "alpha.k2"])
    # ⑲ 段级这一腿必须独立生效：真实树上 `[scim]` 整段没进模板，而 `enabled` 这种通用键名
    #    在别的段的注释里出现过 ⇒ 只看键级会**一条不报**（同一形状在 b84 实测里差点上线）。
    sec_text = '[database]' + NL + 'url = "sqlite://x"' + NL
    sec_code = {"database.url": "", "scim.enabled": "", "scim.bearer_token": ""}
    sec_doc = doc_tokens("# enabled = false（这条说明写在别的段里）" + NL)
    rec3 = reconcile(sec_code, toml_template(sec_text), sec_doc, toml_sections(sec_text), [])
    check("⑲a 整段缺席必须由段级点名（本仓实测：模板里一个 [scim] 都没有）",
          rec3["dead_sections"] == ["scim"], f"实得 段={rec3['dead_sections']} 键={rec3['missing']}")
    # b217 G2：段头带行尾注释不得整段漏识（否则段级/键级双假红）。与真实 config.toml.example
    # 里 `[scim] # identity` 同形；正控证明剥注释后段名与键都在。
    sec_cmt = '[database] # 存储' + NL + 'url = "sqlite://x" # 连接串' + NL
    check("⑲c b217 段头带行尾注释必须识别到段（段正则与键值同源剥注释）",
          "database" in toml_sections(sec_cmt)
          and set(toml_template(sec_cmt)) == {"database.url"},
          f"实得 段={toml_sections(sec_cmt)} 键={set(toml_template(sec_cmt))}")
    check("⑲d b217 引号内 # 不得被当作行尾注释误剥（防一律洗绿）",
          toml_template('k = "a#b" # note' + NL) == {"k": '"a#b"'},
          f"实得 {toml_template('k = \"a#b\" # note' + NL)}")
    m4 = reconcile(sec_code, toml_template(sec_text), sec_doc, {"database", "scim"}, [])["missing"]
    check("⑲b 键级口径确实看不见整段：段存在时它只报 bearer_token，enabled 被别处注释洗掉"
          "⇒ 两腿各判各的，谁也不冗余",
          m4 == ["scim.bearer_token"] and "scim.enabled" not in m4, f"实得 {m4}")
    # ⑳ 豁免表坏形态一律 FATAL（"没登记"与"表坏了"必须可区分）
    def allow_fails(payload: str) -> bool:
        import tempfile

        fd, tmp = tempfile.mkstemp(suffix=".json", prefix="cfgparity-allow-probe-")
        os.close(fd)
        with io.open(tmp, "w", encoding="utf-8") as f:
            f.write(payload)
        old = globals()["ALLOW_PATH"]
        try:
            globals()["ALLOW_PATH"] = tmp
            try:
                load_allow()
            except SystemExit:
                return True
            return False
        finally:
            globals()["ALLOW_PATH"] = old
            os.remove(tmp)

    broken = [
        allow_fails('{"entries": [{"path": "a.b", "direction": "code-only"}]}'),             # 缺 why
        allow_fails('{"entries": [{"path": "a.b", "why": "x"}]}'),                            # 缺 direction
        allow_fails('{"entries": [{"path": "a.b", "direction": "nope", "why": "x"}]}'),       # 方向非法
        allow_fails('{"entries": [{"path": "a.b", "direction": "code-only", "why": "  "}]}'),  # why 空白
        allow_fails("{ not json"),                                                            # JSON 坏
    ]
    check("⑳ 豁免表五种坏形态必须 FATAL，合规条目必须放行",
          all(broken) and not allow_fails('{"entries": [{"path": "a.b", "direction": "code-only", "why": "x"}]}'),
          f"实得 {broken}")

    # 真实文件正控：判据必须真能吃下本仓配置面（上面全绿也可能是解析器什么都没解析出来）
    r = scan()
    ok = (
        r["structs"] >= MIN_STRUCTS
        and r["code_keys"] >= 60
        and r["template_keys"] >= MIN_TEMPLATE_KEYS
        and r["template_sections"] >= MIN_TEMPLATE_SECTIONS
    )
    check("㉑ 真实 settings.rs ↔ config.toml.example 解析量自证",
          ok,
          f"结构体 {r['structs']} / 代码键 {r['code_keys']} / 模板键 {r['template_keys']}"
          f" / 模板段 {r['template_sections']}",
          real=True)

    # ---- 项 B：生成物 schema 的四条双向 ----
    feat = (
        "pub struct Settings { #[serde(default)] pub features: FeaturesConfig, "
        "#[serde(default)] pub sso: SsoConfig }" + NL
        + "pub struct FeaturesConfig(pub BTreeMap<String, String>);" + NL
        + "pub struct SsoConfig { pub enabled: bool }" + NL
    )
    ops: set[str] = set()
    kn = expand(split_structs(feat), {}, tuple_structs(feat), "Settings", ops)
    check("㉒a 开放前缀由类型事实派生：transparent 元组新类型进 opens、具名字段进 known",
          set(kn) == {"sso.enabled"} and ops == {"features"},
          f"实得 known={sorted(kn)} opens={sorted(ops)}")
    check("㉒b 反脆弱：opens 不得把具名字段一起吞掉（否则整段配置不再对账）",
          "sso.enabled" not in ops, f"实得 opens={sorted(ops)}")
    check("㉒c 不传 opens 时 expand 与改造前逐字节等价（三条老判据的输入不得被顺手改动）",
          expand(structs, defaults, tuple_structs(SYNTH_SETTINGS))
          == expand(structs, defaults, tuple_structs(SYNTH_SETTINGS), "Settings", set()))
    known_r, opens_r = real_schema_inputs()
    want_r = {
        "KNOWN_CONFIG_PATHS": sorted(known_r),
        "OPEN_CONFIG_PREFIXES": sorted(opens_r),
    }
    check("㉓ committed 生成物的键集必须等于当下重算（陈旧 = 判据读自己的旧断面，同 b82 ⑩）",
          schema_drift(want_r, parse_schema_lists(read(SCHEMA_PATH))) == [],
          f"已知 {len(known_r)} / 开放 {len(opens_r)}",
          real=True)
    # 这一组钉的是"判据不得绑在排版上"。上线第一轮就是这么红的：`--emit-schema` 每行一项，
    # 而 cargo fmt 把短数组折成一行 ⇒ 逐字节比对**永远不等**，照着提示再 emit 一次还是红。
    # 比较抽成 schema_drift 纯函数，自检与 --check-schema 共用同一份判据。
    one_per_line = schema_text({"alpha.host": "x", "alpha.port": "y"}, {"features"})
    folded = one_per_line.replace(
        'pub const KNOWN_CONFIG_PATHS: &[&str] = &[\n    "alpha.host",\n    "alpha.port",\n];',
        'pub const KNOWN_CONFIG_PATHS: &[&str] = &["alpha.host", "alpha.port"];',
    )
    want_s = {
        "KNOWN_CONFIG_PATHS": ["alpha.host", "alpha.port"],
        "OPEN_CONFIG_PREFIXES": ["features"],
    }
    check("㉓b 排版不参与判定：同一键集被 rustfmt 折成一行必须仍判等（否则每次提交后恒红）",
          folded != one_per_line and schema_drift(want_s, parse_schema_lists(folded)) == [],
          f"实得折行解析 {parse_schema_lists(folded)}")
    drop = folded.replace('"alpha.host", ', "", 1)
    drift_c = schema_drift(want_s, parse_schema_lists(drop))
    check("㉓c 反脆弱：折行文本里真少一个键时必须判漂移（防修法退化成'一律判等'）",
          drop != folded and len(drift_c) == 1, f"实得漂移条目 {drift_c}")
    check("㉓d 结构体新增键而生成物没跟上必须点名（这一支正是运行时把新旋钮报成拼错的形态）",
          schema_drift({"KNOWN_CONFIG_PATHS": ["alpha.host", "alpha.port", "alpha.new_knob"],
                        "OPEN_CONFIG_PREFIXES": ["features"]},
                       parse_schema_lists(one_per_line)) != [],
          "新增键必须可见")
    check("㉓e 生成物里的重复项不得放过（只做集合差集会把它洗成一致）",
          len(schema_drift(want_s, {
              "KNOWN_CONFIG_PATHS": ["alpha.host", "alpha.host", "alpha.port"],
              "OPEN_CONFIG_PREFIXES": ["features"]})) == 1,
          "重复项必须单独成条")
    check("㉓f 采集面坏了必须走 FATAL 那一路：解析不到常量时得是空字典，不得返回空集合当真值",
          parse_schema_lists("pub const UNRELATED: &[&str] = &[];") == {},
          "实得空字典")
    tmpl_r = toml_template(read(TEMPLATE))
    unaccounted = [
        p for p in sorted(tmpl_r)
        if p not in known_r
        and not any(p == o or p.startswith(o + ".") for o in opens_r)
    ]
    check("㉔ 真实模板的每个生效键必须被 schema 接住（接不住=运行时把它报成拼错的键）",
          unaccounted == [], f"实得未接住 {unaccounted}", real=True)
    both = sorted(set(known_r) & opens_r)
    check("㉕ 一条路径不得同时是具名键与开放前缀（map 字段被当成叶子=运行时会少一整个支的键）",
          both == [], f"实得交集 {both}", real=True)
    sections_r = toml_sections(read(TEMPLATE))
    phantom = sorted(
        {p.split(".", 1)[0] for p in known_r} - sections_r
        - {p for p in known_r if "." not in p}
    )
    check("㉖ schema 里不得出现模板完全没有的**段名**（段级 C1 会单独点名整段缺席，"
          "这里判的是解析器自己长出不存在的段）",
          phantom == [], f"实得幻影段 {phantom}", real=True)
    if n_real == 0:
        # "一条真实文件正控都没有"必须与"全绿"可区分：只测合成夹具的自检等于没测真实解析路径
        print("❌ SYNTH_FAIL：真实文件正控为 0 条（合成夹具证不了判据读得到真树）")
        return 1
    if bad:
        print(f"❌ SYNTH_FAIL：配置面对账 {bad} 条不符")
        return 1
    print(f"SYNTH_OK 配置面对账 {n_synth + n_real} 条双向（合成 {n_synth} + 真实正控 {n_real}）")
    return 0


def gate() -> int:
    r = scan()
    print(
        f"配置面：结构体 {r['structs']} 个 / 代码侧键 {r['code_keys']} / 模板键 {r['template_keys']}"
        f"（模板段 {r['template_sections']} 个，值不可判定 {r['undecidable']} 条）"
    )
    for s in r["dead_sections"]:
        print(f"   ✗ [C1 整段缺席] 模板里没有 [{s}] 段：该段下所有旋钮都不可发现")
    for p in r["missing"]:
        print(f"   ✗ [C1 能力不可发现] 结构体有、模板既无生效行也无注释/环境变量说明：{p}")
    for p in r["dead"]:
        print(f"   ✗ [C2 死键/拼错] 模板有、结构体无：{p}")
    for p, dv, tv in r["value_diff"]:
        print(f"   ✗ [C3 值漂移] {p}：代码默认 {dv}，模板写 {tv}")
    for e in r["unused"]:
        print(f"   ✗ 豁免条目本轮未命中（必须撤销）：[{e['direction']}] {e['path']} —— {e['why']}")
    n = (len(r["dead_sections"]) + len(r["missing"]) + len(r["dead"])
         + len(r["value_diff"]) + len(r["unused"]))
    # schema 生成物一并核对：`--gate` 是唯一有载体的入口（run-gates 的 cfgparitygate），
    # 单独一个 --check-schema 若无人调用就等于没判（AGENTS ⑮"只打提示没有动作通道=没判"）。
    rc_schema = check_schema() if n == 0 else None
    if rc_schema == 1:
        n += 1
    if n:
        print(f"❌ 配置面漂移 {n} 处待处理")
        return 1
    print("✅ 配置面双向对账零漂移")
    return 0


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return selftest()
    if "--emit-schema" in argv:
        return emit_schema()
    if "--check-schema" in argv:
        return check_schema()
    if "--gate" in argv:
        return gate()
    print(__doc__)
    print("用法：python scripts/config_parity_scan.py --selftest | --gate"
          " | --emit-schema | --check-schema")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
