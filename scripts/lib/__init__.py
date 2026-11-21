"""scripts 公共门禁库（跨门禁复用同一判据，杜绝副本漂移）。"""

# b246：本库脚本纳入控制台码页守卫的递归采集面；含非 ASCII 文案即需显式 UTF-8 输出。
import sys as _pcd_sys
if hasattr(_pcd_sys.stdout, "reconfigure"):
    _pcd_sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _pcd_sys.stderr.reconfigure(encoding="utf-8", errors="replace")
