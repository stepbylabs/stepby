"""敏感档位 `SENSITIVE_LIMIT_TIERS` 解析的**单一事实源**（b204）。

## 为什么要抽公共模块

`db_state_audit.py`（查落库/严于全局）与 `sensitive_route_audit.py`（查路由是否有档位）
过去各写一份对同一常量的解析，判据漂移造成两个**真实假绿**（b204 变异实证）：

- F1：`sensitive_route_audit::parse_tiers` 从常量名第一次出现扫到**文件末尾**，没有
  数组体边界 ⇒ 函数体里任何 `("/system/x", 5, 0.05, "…")` 同形元组都被当成"已登记档位"，
  真正缺档的敏感写路由因此逃过 gaps 报告。
- F2：`db_state_audit::sensitive_tier_patterns` 路径字符类限为 `[a-zA-Z0-9_/{}.-]*`，
  含 `:` `+` `@` 等合法路径字符的档位**漏采** ⇒ 逃过"是否落库/是否严于全局"核验。

两处修法必须在**同一个函数**里，否则下次改一处又漂。本模块把判据收敛为一份：
**限定数组体 + 宽字符类 + 两种合法元组格式 + 0 命中 FATAL**。两把门禁只管 import，
不再各自持有正则副本（同 b89 `prod_face` / b202 `external_id_owner` 单源化先例）。

## 判据

1. 采集面严格限定在常量数组体 `&[` … `];`——数组体外的同形元组一律不算档位（F1）。
2. 路径字符类 `[^"]+`——档位路径的字符是 Rust 字符串字面量里任意非引号内容，
   不能替它预设字符白名单（F2）。
3. 两种合法 Rust 元组写法都认：多行第一列 `"path",` + 单行紧凑 `("path", n, f, "why")`。
4. fail-closed：读不出 / 常量改名 / 数组体找不到 / 解析出 0 条 ⇒ `RuntimeError`，
   由调用方转 EXIT=2，绝不能折叠成"没有敏感档位"而跳过检查（前言 ②）。
"""

from __future__ import annotations

# b246：本库脚本纳入控制台码页守卫的递归采集面；含非 ASCII 文案即需显式 UTF-8 输出。
import sys as _pcd_sys
if hasattr(_pcd_sys.stdout, "reconfigure"):
    _pcd_sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _pcd_sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import re
from pathlib import Path

CONST_NAME = "SENSITIVE_LIMIT_TIERS"
# F2：放宽字符类以容纳 `:` `+` `@` 等合法路径字符，但**保留 `/` 前缀锚定**——
# 档位路径一定是绝对路径。若直接用 [^"]+，多行元组的理由行（如 `"修改密码",`）
# 会被误采为路径（实测读数 67→133，含全部理由字符串）；`/` 前缀既挡住理由行，
# 又不牺牲 F2 的特殊字符覆盖。用 [^"]+ 而非 [^"]* 让空路径不合法。
_PATH = r'(/[^"]+)'


def sensitive_tier_patterns(src: Path) -> tuple[str, ...]:
    """解析 `src` 里 `SENSITIVE_LIMIT_TIERS` 数组体的档位路径首列（去重保序）。

    `src` 必须显式传入——调用方各自定位它们要审的 `rate_limit.rs`
    （真实仓路径 / selftest 临时夹具），事实源位置不在本模块里硬编码，
    这样 selftest 能把同一判据喂给合成样本双向证伪。
    """
    try:
        text = src.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise RuntimeError(
            f"敏感档位单一事实源读不出来：{src}（{exc}）⇒ 本轮不作数，"
            f"不得折叠成『没有敏感档位』而跳过检查（前言 ②）"
        ) from exc
    body = text.split(CONST_NAME, 1)
    if len(body) != 2:
        raise RuntimeError(
            f"敏感档位常量 {CONST_NAME} 在 {src} 中找不到（改名/被删）⇒ 本轮不作数"
        )
    tail = body[1]
    arr_start = tail.find("&[")
    arr_end = tail.find("];", arr_start + 2) if arr_start >= 0 else -1
    if arr_start < 0 or arr_end <= arr_start:
        raise RuntimeError(
            f"敏感档位常量数组体 &[ … ]; 在 {src} 中找不到（格式重排）⇒ 本轮不作数"
        )
    array_body = tail[arr_start + 2 : arr_end]
    # ① 多行 / 旧格式：路径独占一行 `        "/path",`
    multiline = re.findall(rf'^\s*"{_PATH}"\s*,', array_body, re.M)
    # ② 单行紧凑：`    ("/path", 10, 0.1, "理由"),`
    compact = re.findall(rf'\(\s*"{_PATH}"\s*,\s*\d+\s*,\s*[0-9.]+', array_body)
    found = tuple(dict.fromkeys([*multiline, *compact]))
    if not found:
        raise RuntimeError(
            f"敏感档位常量存在但解析出 0 条（{src}：缩进/元组格式变动？）⇒ "
            f"不得折叠成『没有敏感档位』而跳过检查（前言 ②）"
        )
    return found


def selftest(check) -> None:
    """判据双向自检，供两把门禁共用（F1/F2 变异实证永久钉在单一事实源上）。

    `check(label, cond)` 由调用方提供——两把门禁各自的 selftest 打印口径不同，
    但判据只有这一份，避免"自检各写一份又漂"重蹈 F1/F2 的覆辙。
    """
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)

        # ① 正控：数组体内多行 + 紧凑两种格式都要采到（不得因宽字符类引入回归）
        good = d / "good.rs"
        good.write_text(
            f'pub const {CONST_NAME}: &[(&str, i32, f64, &str)] = &[\n'
            '    (\n        "/system/user/resetPwd",\n        10,\n        0.1,\n        "重置密码",\n    ),\n'
            '    ("/system/role/export", 10, 0.1, "角色导出"),\n'
            '];\n',
            encoding="utf-8",
        )
        check("两种元组格式都解析（正控）", sensitive_tier_patterns(good)
              == ("/system/user/resetPwd", "/system/role/export"))

        # ② F1 反控：数组体外的函数体同形元组**不得**误采。
        # 旧 sensitive_route_audit::parse_tiers 扫 body[1] 到文件末尾 ⇒ 会把它当档位。
        outside = d / "outside.rs"
        outside.write_text(
            f'pub const {CONST_NAME}: &[(&str, i32, f64, &str)] = &[\n'
            '    ("/system/real", 10, 0.1, "真条目"),\n];\n'
            'fn other() { let x = ("/system/not_a_tier", 5, 0.05, "别的"); }\n',
            encoding="utf-8",
        )
        check("F1 数组体外同形元组不误采", sensitive_tier_patterns(outside) == ("/system/real",))

        # ③ F2 反控：特殊字符路径（`:` `+` `@`）必须采到。
        # 旧 db_state_audit 字符类 [a-zA-Z0-9_/{}.-]* ⇒ 漏采 ⇒ 逃过落库核验。
        special = d / "special.rs"
        special.write_text(
            f'const {CONST_NAME}: &[(&str, i32, f64, &str)] = &[\n'
            '    ("/system/foo:bar/x+y@z", 5, 0.05, "特殊字符路径"),\n];\n',
            encoding="utf-8",
        )
        check("F2 特殊字符路径被采到", sensitive_tier_patterns(special)
              == ("/system/foo:bar/x+y@z",))

        # ④ fail-closed：数组体缺失必须 FATAL（不得回落扫全文 = 复活 F1）
        no_array = d / "no_array.rs"
        no_array.write_text(f'const {CONST_NAME}: &str = "nothing";\n', encoding="utf-8")
        try:
            sensitive_tier_patterns(no_array)
            check("数组体缺失 FATAL", False)
        except RuntimeError as exc:
            check("数组体缺失 FATAL", "数组体" in str(exc))

        # ⑤ fail-closed：常量改名必须 FATAL
        renamed = d / "renamed.rs"
        renamed.write_text('const OTHER_THING: &[&str] = &["/x"];\n', encoding="utf-8")
        try:
            sensitive_tier_patterns(renamed)
            check("常量改名 FATAL", False)
        except RuntimeError as exc:
            check("常量改名 FATAL", "找不到" in str(exc))
