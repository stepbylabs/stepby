#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门禁脚本的第三方依赖守卫（PyYAML）。

为什么需要这个文件：`helm_render_matrix.py` / `helm_nginx_conf_render_check.py` /
`helm_values_audit.py` 三把门禁都要解析 YAML，但仓库此前**没有任何依赖声明**，
于是同一台机器上"跑不跑得起来"取决于 `PATH` 上是哪个 python——
实测：系统 `C:\\Python314` 有 `yaml 6.0.3`，托管 `3.13.12` 没有 ⇒ 三把门禁
一个绿两个直接 `ModuleNotFoundError` 裸栈退出。

判据口径（与 AGENTS.md 一致）：**"判据没跑"必须与"跑了且干净"可区分**。
所以这里统一用退出码 **2** 表示"环境缺依赖、判据未执行"，与
`0=PASS` / `1=FAIL` 严格分开；调用方（门禁汇总脚本）据此可以单独报"未执行"。

用法：
    from _deps import require_yaml
    yaml = require_yaml("helm_render_matrix")
"""

from __future__ import annotations

import os
import sys

EXIT_MISSING_DEP = 2


def _requirements_hint() -> str:
    req = os.path.join(os.path.dirname(os.path.abspath(__file__)), "requirements.txt")
    return f'    python -m pip install -r "{req}"'


def require_yaml(gate_name: str):
    """返回 yaml 模块；缺失时打印可执行的修复指引并以退出码 2 结束。"""
    try:
        import yaml  # noqa: F401  (延迟导入：只有用到 YAML 的门禁才付这个代价)
    except ImportError:
        # 这条分支是**最容易在 GBK 控制台上炸掉**的一条：它整屏打印中文，而它炸掉的后果是把
        # "依赖缺失、判据没跑"这条关键提示变成 `UnicodeEncodeError`——读者再也看不到该装什么
        # （N-11 立案的正是这一族"脚本自己炸冒充判据红/绿"）。先切 UTF-8 再打印。
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        print("=" * 70)
        print(f"{gate_name}：❌ 依赖缺失，判据未执行（这不是 FAIL，是没跑）")
        print(f"    当前解释器：{sys.executable}")
        print("    缺少模块  ：PyYAML（import yaml 失败）")
        print("    修复：")
        print(_requirements_hint())
        print("    或换一个已装 PyYAML 的解释器（脚本对 3.11+ 均可）。")
        print("=" * 70)
        sys.exit(EXIT_MISSING_DEP)
    return yaml
