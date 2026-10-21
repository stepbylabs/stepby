#!/usr/bin/env python3
"""辅助取证：抓 `if let Ok(...) = <expr>.await` 形态的**异步吞错**（Err 被当成 None/无值）。

为什么单独一类：`rust_hygiene_scan.py` 的 silent_ok 口径是 `.ok()??` / `let _ = …await`，
而 `if let Ok(Some(x)) = q.await` 会把**数据库故障**折叠成"没查到"——
写路径上等价于唯一性校验静默通过（SCIM externalId 重复入库）、
读路径上等价于配置缺失回落到默认值。这类比 `let _ =` 更隐蔽，因为代码看起来"有分支处理"。

用法：python scripts/iflet_ok_scan.py stepby-axum
"""

import re
import sys
from pathlib import Path

# Windows 控制台默认 GBK：本扫描器的输出全是中文 ⇒ 不先切 UTF-8 就会在第一条 print 上抛
# `UnicodeEncodeError`，"门禁发现问题"退化成"门禁自己崩了"（N-11 立案的那一族，
# 现由 `scripts/py_console_discipline.py` 常驻判；两种合规写法：`reconfigure` 或 `TextIOWrapper`）。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
HEAD = re.compile(r"^\s*if\s+let\s+Ok\(")
ALLOW = ("src/service/", "src/handler/", "src/common/", "src/repository/", "src/middleware/",
         "src/scheduler/", "src/audit/", "src/ai/", "src/storage/", "src/utils/", "src/shared_store/")


def prod_only(lines):
    keep = [True] * len(lines)
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("#[cfg(") and "test" in s:
            depth, started, j = 0, False, i
            while j < len(lines):
                for ch in lines[j]:
                    if ch == "{":
                        depth += 1
                        started = True
                    elif ch == "}":
                        depth -= 1
                if started and depth <= 0:
                    break
                j += 1
            for k in range(i, min(j, len(lines) - 1) + 1):
                keep[k] = False
            i = j + 1
            continue
        i += 1
    return keep


rows = []
for path in sorted(ROOT.rglob("*.rs")):
    rel = path.relative_to(ROOT).as_posix()
    if not rel.startswith(ALLOW) or "integration_tests" in rel or "fuzz_invariants" in rel:
        continue
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        continue
    keep = prod_only(lines)
    for idx, raw in enumerate(lines):
        if not keep[idx] or not HEAD.match(raw):
            continue
        # 取该 if-let 条件体（向后最多 8 行，直到出现 `) {`）
        chunk = []
        j = idx
        while j < min(idx + 9, len(lines)):
            chunk.append(lines[j])
            if lines[j].rstrip().endswith(") {") or lines[j].rstrip().endswith("){"):
                break
            j += 1
        blob = " ".join(chunk)
        if ".await" in blob:
            rows.append((rel, idx + 1, raw.strip()[:120]))

for rel, ln, sn in rows:
    print(f"{rel}:{ln}\t{sn}")
print(f"TOTAL if-let-Ok-with-await = {len(rows)}")
