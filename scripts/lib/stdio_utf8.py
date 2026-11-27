"""stdio UTF-8 守卫单源（b349 G3）。

立案：scripts/ 下 42 个判据脚本各自内联同一段
`sys.stdout/stderr.reconfigure(encoding="utf-8", errors="replace")`——守卫形状
一旦要升级（补 stdin、py<3.11 回退、errors 策略）要同步 42 处必漏改；漏改的那
个脚本在 GBK 控制台上崩 = 「门禁自己崩冒充判据红」（b83 ⑰ 立案的形态）。

用法（判据脚本入口，先于任何 print）：
    from scripts.lib.stdio_utf8 import setup_stdio
    setup_stdio()

行为与既有内联段逐字节等价：双流 reconfigure(utf-8, errors="replace")；
py<3.11（无 reconfigure）静默跳过（老解释器上 GBK 控制台本来就是兜底形态）。
"""
from __future__ import annotations

import sys


def setup_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                # 已被替换为不支持 reconfigure 的流（pytest capture 等）：守卫降级不阻断
                pass
