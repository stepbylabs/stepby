#!/usr/bin/env python3
"""b71 契约审计：在"零前端调用端点"的各自注册处补对账注释（router/mod.rs 清单承诺的双向登记）。

锚点一律用 ASCII 路由路径，避免中文匹配歧义；已存在 `b71 契约审计` 的行不重复插入（幂等）。
"""

from pathlib import Path

ROOT = Path("stepby-axum/src/router")

# (文件, 路由路径锚点, 注释文本)
ITEMS = [
    ("sys_backup_router.rs", '"/system/backup/{backupId}"',
     "b71 契约审计：GET 详情零前端调用（同路径 DELETE 在用），保留 REST 完整性 → router/mod.rs 清单 ①"),
    ("sys_task_router.rs", '"/system/task/{taskId}"',
     "b71 契约审计：GET 详情零前端调用（同路径 DELETE 在用），保留 REST 完整性 → router/mod.rs 清单 ①"),
    ("sys_frontend_error_router.rs", '"/monitor/frontendError/{id}"',
     "b71 契约审计：GET 详情零前端调用（同路径 DELETE 在用），保留 REST 完整性 → router/mod.rs 清单 ①"),
    ("sys_report_board_router.rs", '"/tool/report-board/{boardId}"',
     "b71 契约审计：GET 详情零前端调用（同路径 PUT/DELETE 在用），保留 REST 完整性 → router/mod.rs 清单 ①"),
    ("sys_web_hook_router.rs", '"/monitor/webHook/log/{id}"',
     "b71 契约审计：GET 详情零前端调用（同路径 DELETE/retry 在用），保留 REST 完整性 → router/mod.rs 清单 ①"),
    ("sys_audit_change_router.rs", '"/system/audit-change/{id}"',
     "b71 契约审计：GET 详情零前端调用（前端只有 list/export），保留 REST 完整性 → router/mod.rs 清单 ①"),
    ("sys_dept_router.rs", '"/system/dept/treeselect"',
     "b71 契约审计：RuoYi 兼容面，零前端调用（前端用 /system/dept/list 自行组树）→ router/mod.rs 清单 ②"),
    ("sys_msg_router.rs", '"/system/msg/send"',
     "b71 契约审计：编排预留，零前端调用（UI 走模板发送面）→ router/mod.rs 清单 ③"),
    ("sys_msg_router.rs", '"/system/msg/log/retryPending/{batch}"',
     "b71 契约审计：编排预留，零前端调用 → router/mod.rs 清单 ③"),
    ("sys_msg_router.rs", '"/system/msg/log/markPending/{logIds}"',
     "b71 契约审计：编排预留，零前端调用 → router/mod.rs 清单 ③"),
    ("sys_config_router.rs", '"/system/uploadConfig/switchBackend"',
     "b71 契约审计：编排预留，零前端调用（存储后端切换走 API）→ router/mod.rs 清单 ③"),
    ("flow_router.rs", '"/system/flow/task/{taskId}/countersign-del"',
     "b71 契约审计：编排预留，零前端调用（加签有 UI，减签暂走 API）→ router/mod.rs 清单 ③"),
    ("report_dataset_router.rs", '"/report/dataset/{datasetId}/sql"',
     "b71 契约审计：编辑专用 SQL 预检，零前端调用 → router/mod.rs 清单 ③"),
]

MARK = "b71 契约审计"
added, skipped, missing = [], [], []

for fname, anchor, note in ITEMS:
    path = ROOT / fname
    if not path.exists():
        missing.append(f"{fname} (文件不存在)")
        continue
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    hit = [i for i, l in enumerate(lines) if anchor in l]
    if not hit:
        missing.append(f"{fname}: 锚点 {anchor} 未命中")
        continue
    i = hit[0]
    # 往上回溯 `.route(` 行作为插入点（多行式 .route( 换行写法）
    ins = i
    while ins > 0 and ".route(" not in lines[ins]:
        ins -= 1
    indent = lines[ins][: len(lines[ins]) - len(lines[ins].lstrip())]
    window = "".join(lines[max(0, ins - 3):ins + 3])
    if MARK in window:
        skipped.append(f"{fname}: {anchor} 已登记")
        continue
    lines.insert(ins, f"{indent}// {note}\n")
    path.write_text("".join(lines), encoding="utf-8")
    added.append(f"{fname}: {anchor}")

print(f"ADDED {len(added)}")
for a in added:
    print("  +", a)
print(f"SKIPPED {len(skipped)}")
for s in skipped:
    print("  =", s)
print(f"MISSING {len(missing)}")
for m in missing:
    print("  !", m)
