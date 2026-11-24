#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""口令不进 argv 守卫（b316 D1/D2 收口）。

## 为什么立这条

同一纪律在仓里被反复立过又反复漏：
- b279 D2 修了 `preflight-check.sh` 的 `redis-cli -a "$PASS"` / `mysql -p"$PASS"`，
  结论写下"全仓口令进 argv 检索 0 残留"——但那只扫了 preflight 自己。
- b316 深审又发现两处同族：`rollback.sh` 的 pg_restore `--dbname="$DATABASE_URL"`
  （完整 conninfo 含明文口令进 argv，dry-run 还打进日志）、两处 compose 的
  redis healthcheck `-a "$$REDIS_PASSWORD"`（容器内 ps 可读）。

根因不是某处忘改，而是**这条纪律没有全仓载体**：preflight 的 E3 锁只扫自己脚本，
backup.sh 的注释写在自己文件里，谁也不知道还有别的入口。本脚本把它变成常驻判据：
任何 shell 脚本 / compose 文件里出现"口令值进命令行参数"的形态，当场红。

## 判据

R1 作用域：`scripts/*.sh`、`deploy/scripts/*.sh`、`scripts/*.py`、
`deploy/docker-compose*.yml`、`stepby-axum/docker-compose*.yml`。
   只判被 git 跟踪的现存文件；目录缺失 ⇒ FATAL（采集面坏，不读成干净）。
R2 违禁形态（逐行、剥注释后判）：
   - `redis-cli` 同一命令行里 `-a <值>`（含 `-a"$PASS"` / `-a "$PASS"` / `-a$PASS`）；
     合规写法是 `REDISCLI_AUTH=<值> redis-cli ...` 或先前 `export REDISCLI_AUTH=`。
   - `mysql` 同一命令行里 `-p<值>`（非纯 `-p` 单独占位）；合规是 `MYSQL_PWD=<值>`。
   - `pg_restore` / `psql` 的 `--dbname="$DATABASE_URL"`（完整 URL 常含口令）；
     合规是拆 URL、`PGPASSWORD=<pass>` + 无口令 conninfo。
R3 白名单：纯注释行、字符串里出现的形态名称（本脚本自身 selftest 夹具以合成串形式
   存在，靠"只扫被跟踪文件 + 合成夹具不落盘到作用域"避开；夹自己在 selftest 内构造）。
R4 双向自检：合成合规串必须过、三种违禁串逐条红；真树当前必须 0 违规。
"""
from __future__ import annotations

import io
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FACE_GLOBS = (
    ("scripts", ".sh"),
    ("deploy/scripts", ".sh"),
    ("scripts", ".py"),
    ("deploy", "docker-compose"),
    ("stepby-axum", "docker-compose"),
)
MIN_FILES = 6

# 剥注释：shell `#`、python `#`、yaml `#`（本判据只判这些语言的注释形态）。
def strip_comment(line: str) -> str:
    at = line.find("#")
    return line if at < 0 else line[:at]


# 三种违禁形态。用函数而不是一条大正则，便于逐条变异实证。
def bad_redis_argv(line: str) -> bool:
    if "redis-cli" not in line:
        return False
    # compose 的 CMD-SHELL 里双引号写成 \\"，故引号/反斜杠都要容许（-a \"$PASS\"）。
    return bool(re.search(r"(?<![\w])-a[\\\"']*\s*[\\\"']*\x24", line))


def bad_mysql_argv(line: str) -> bool:
    if "mysql" not in line or "mysqldump" in line:
        return False
    # -p"$PASS" / -p$PASS / -p'PASS'；纯 `-p`（交互式提示）不算
    return bool(re.search(r"(?<![\w])-p[\"']?\x24", line))


def bad_pg_argv(line: str) -> bool:
    if not any(x in line for x in ("pg_restore", "psql ", "psql\t")):
        return False
    return bool(re.search(r'--dbname=[\"\']?\x24DATABASE_URL', line))


RULES = (
    ("redis-cli -a <口令> 进 argv", bad_redis_argv),
    ("mysql -p<口令> 进 argv", bad_mysql_argv),
    ("pg_restore/psql --dbname=\"$DATABASE_URL\"（含口令）", bad_pg_argv),
)


def collect_files(root: str) -> list[str]:
    out: list[str] = []
    for rel_dir, suffix in FACE_GLOBS:
        d = os.path.join(root, rel_dir)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            p = os.path.join(d, name)
            if not os.path.isfile(p):
                continue
            if suffix == "docker-compose":
                if name.startswith("docker-compose") and name.endswith((".yml", ".yaml")):
                    out.append(p)
            elif name.endswith(suffix):
                out.append(p)
    return out


def scan(root: str) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    files = collect_files(root)
    if len(files) < MIN_FILES:
        return files, [f"口令守卫采集面只数到 {len(files)} 个文件（下限 {MIN_FILES}）⇒ 目录缺失，不得读成干净"]
    missing_dirs = [d for d, _ in FACE_GLOBS if not os.path.isdir(os.path.join(root, d))]
    if missing_dirs:
        return files, [f"口令守卫采集面整支缺失：{missing_dirs} ⇒ 判据不作数"]
    # 本脚本自身含规则说明与 selftest 合成串，不是真实调用——豁免（豁免表只此一项，
    # 且必须是本文件：豁免其它脚本会让"注释掉口令纪律"从根上失效）。
    self_abs = os.path.abspath(__file__)
    for path in files:
        if os.path.abspath(path) == self_abs:
            continue
        try:
            text = io.open(path, encoding="utf-8", errors="replace").read()
        except OSError as exc:
            problems.append(f"读不到 {path}：{exc}")
            continue
        rel = os.path.relpath(path, root).replace("\\", "/")
        for lineno, raw in enumerate(text.splitlines(), 1):
            line = strip_comment(raw)
            for desc, pred in RULES:
                if pred(line):
                    problems.append(f"{rel}:{lineno} {desc}：{raw.strip()[:120]}")
    return files, problems


def selftest() -> int:
    bad = 0
    good = [
        'REDISCLI_AUTH="$PASS" redis-cli --no-auth-warning ping | grep -q PONG',
        'export REDISCLI_AUTH="$PASS"',
        'MYSQL_PWD="$PASS" mysql -h "$HOST" -u "$USER" "$DB"',
        'PGPASSWORD="$pg_pass" pg_restore --dbname="$pg_safe_db" "$FILE"',
    ]
    for line in good:
        if any(pred(strip_comment(line)) for _, pred in RULES):
            print(f"FAIL 合规串被误报：{line}")
            bad += 1
    cases = [
        ('redis-cli --no-auth-warning -a "$$REDIS_PASSWORD" ping', bad_redis_argv),
        ('mysql -p"$PASS" -h h -u u db', bad_mysql_argv),
        ('run pg_restore --clean --dbname="$DATABASE_URL" f.dump', bad_pg_argv),
    ]
    for line, pred in cases:
        if not pred(strip_comment(line)):
            print(f"FAIL 违禁串没抓住：{line}")
            bad += 1
    # 注释行不得判违规
    if any(pred(strip_comment("# redis-cli -a \"$PASS\" ping")) for _, pred in RULES):
        print("FAIL 注释行被误报")
        bad += 1
    if bad:
        print(f"SYNTH_FAIL secret_argv {bad} 条")
        return 1
    print("SYNTH_OK secret_argv：4 合规 + 3 违禁 + 1 注释 双向、逐条可证伪")
    return 0


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    files, problems = scan(REPO)
    if problems:
        print("=" * 78)
        for p in problems:
            print("✘ " + p)
        print(f"⇒ 口令进 argv {len(problems)} 处（采集面 {len(files)} 文件）")
        print("=" * 78)
        return 1
    print(f"✅ 口令不进 argv：{len(files)} 文件 0 违规")
    return 0


if __name__ == "__main__":
    sys.exit(main())
