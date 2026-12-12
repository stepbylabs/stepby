#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""b478 前端守卫的变异验证：把每条修复改坏，判据必须红。

规则（AGENTS）：变异必须**保持可编译**（这里都是 TS/运行期行为，天然可编译），
且判定依据是 **vitest 的失败文案**——只判退出码非 0 不够（语法错误也是非 0，
那时判据一行都没跑，脚本却仍报"红 ✅"）。

还原用**精确反向替换**，不用 `git checkout --`（那是本仓明令禁止的）。
"""
from __future__ import annotations

import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")
# 判据要求两条流都切：只切 stdout 时，stderr 仍是 GBK，父进程按 UTF-8 捕获会
# UnicodeDecodeError ⇒ 整段输出变成空串（断言只看到"没有那句话"）。
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

VUE = r"D:\Projects\stepby\stepby-vue"

# (名字, 文件, 原文片段, 变异后片段, 期望在输出里看到的判据文案片段)
MUTATIONS: list[tuple[str, str, str, str, str]] = [
    (
        "M1 取数不清选择集",
        "src/composables/useCrudTable.ts",
        "    clearSelection()\n    // 排序参数（supportsSort 开启时）已直接写入 queryParams，随请求自然透传",
        "    // 排序参数（supportsSort 开启时）已直接写入 queryParams，随请求自然透传",
        "getList 必须调 clearSelection()",
    ),
    (
        "M2 取消绕过确认",
        "src/views/system/role/index.vue",
        "  void cancelConfirmed()",
        "  open.value = false\n  reset()",
        "cancel() 必须委托给组合子的 cancel",
    ),
    (
        "M3 handleAdd 不判票",
        "src/views/system/role/index.vue",
        "  if (!detailGuard.isCurrent(ticket)) return\n  open.value = true",
        "  open.value = true",
        "await 之后必须判票",
    ),
    (
        "M4 回放 loading 不复位",
        "src/views/tool/recording/index.vue",
        "  replayLoading.value = false\n  viewingHistoryRun.value = false",
        "  viewingHistoryRun.value = false",
        "resetReplay 必须复位 replayLoading",
    ),
    (
        "M5 formConf 直包单例",
        "src/views/tool/build/index.vue",
        "const formConf = ref<BuildFormConf>(JSON.parse(JSON.stringify(formConfData)) as BuildFormConf)",
        "const formConf = ref<BuildFormConf>(formConfData)",
        "formConf 不得直接 ref(formConfData)",
    ),
    (
        "M6 用户详情缺载荷守卫",
        "src/views/system/user/index.vue",
        "      if (!response.data) {",
        "      if (false) {",
        "必须显式判 `!response.data`",
    ),
]

TARGET = "src/views/b478Guards.guard.test.ts"


def run_gate() -> tuple[int, str]:
    r = subprocess.run(
        ["npx", "vitest", "run", TARGET],
        cwd=VUE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=True,
    )
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main() -> int:
    print("=== 基线（未变异时必须绿）===")
    rc, out = run_gate()
    if rc != 0:
        print(out[-1500:])
        print("❌ 基线就红了，变异验证无意义")
        return 1
    print("基线 ✅\n")

    failed: list[str] = []
    for name, rel, old, new, expect_text in MUTATIONS:
        path = f"{VUE}\\{rel.replace('/', chr(92))}"
        with open(path, "rb") as fh:
            raw = fh.read()
        text = raw.decode("utf-8")
        if old not in text:
            print(f"[跳过] {name}：原文片段未找到（判据或代码已变，需人工核对）")
            failed.append(name)
            continue
        mutated = text.replace(old, new, 1)
        with open(path, "wb") as fh:
            fh.write(mutated.encode("utf-8"))
        try:
            rc, out = run_gate()
            fired = rc != 0 and expect_text in out
            print(f"{'✅' if fired else '❌'} {name} → rc={rc} 命中判据文案={expect_text in out}")
            if not fired:
                failed.append(name)
                print("   输出尾段：", out[-600:].replace("\n", " | "))
        finally:
            # 精确反向替换还原（不用 git checkout）
            with open(path, "wb") as fh:
                fh.write(text.encode("utf-8"))

    print("\n=== 还原后复核（必须重新绿）===")
    rc, out = run_gate()
    if rc != 0:
        print(out[-1200:])
        print("❌ 还原后仍红：文件没回到原状")
        return 1
    print("还原 ✅")

    if failed:
        print(f"\n❌ {len(failed)} 条变异未触发判据：{failed}")
        return 1
    print(f"\n✅ {len(MUTATIONS)} 条变异全部当场红，且命中各自判据文案")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
