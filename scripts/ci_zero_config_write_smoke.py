#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CI/本地通用的零配置冷启动独立写链路探针（b664）。

流程（全部真实进程 + 真实 HTTP，不 mock、不触碰主库或 :8080）：
1. 在临时目录以零配置启动 `stepby-axum`（无 config.toml / DATABASE_URL / REDIS_URL），
   等待 `/captchaImage` 就绪后停止——完成 SQLite schema 与初始化种子落盘；
2. 仅在该临时库中关闭登录验证码（与 b653 探针同一口径：sys_config + 本地共享态
   `sys_shared_kv` 缓存键），不修改任何安全配置默认值源码/部署模板；
3. 重启同一临时库的实例（独立端口，默认 18083），执行已入库的
   `stepby-axum/scripts/verify_b652_write_smoke.py`（54 项真实 HTTP 写链路 + 租户隔离）；
4. 断言进程退出码 0 且 SUMMARY passed==total，finally 停止进程并清理临时目录。

环境变量：
- STEPBY_BIN：后端可执行文件路径（默认 stepby-axum/target/debug/stepby-axum[.exe]）
- STEPBY_SMOKE_PORT：探针端口（默认 18083）
- STEPBY_SMOKE_TAG：唯一业务键标签（默认 ci<时分秒>）
- STEPBY_SMOKE_OUT：可选，b652 脚本 JSON 输出路径
- STEPBY_KEEP_RUN_DIR=1：失败时保留临时目录便于排障（默认始终清理）
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    from lib.stdio_utf8 import setup_stdio

    setup_stdio()

ROOT = Path(__file__).resolve().parent.parent
B652 = ROOT / "stepby-axum" / "scripts" / "verify_b652_write_smoke.py"


def default_bin() -> Path:
    env = os.environ.get("STEPBY_BIN")
    if env:
        return Path(env)
    base = ROOT / "stepby-axum" / "target" / "debug" / "stepby-axum"
    if os.name == "nt":
        return base.with_suffix(".exe")
    return base


def tail(path: Path, limit: int = 2500) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-limit:]
    except OSError:
        return "<no log>"


def wait_ready(proc: subprocess.Popen, port: int, log_path: Path, timeout: float = 90.0) -> None:
    deadline = time.time() + timeout
    url = f"http://127.0.0.1:{port}/captchaImage"
    while time.time() < deadline:
        rc = proc.poll()
        if rc is not None:
            raise RuntimeError(f"后端提前退出 rc={rc}\n{tail(log_path)}")
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(1.0)
    raise RuntimeError(f"后端 {timeout:.0f}s 内未就绪：{url}\n{tail(log_path)}")


def start_server(exe: Path, run_dir: Path, port: int, tag: str) -> tuple[subprocess.Popen, object, Path]:
    log_path = run_dir / f"backend-{tag}.log"
    env = os.environ.copy()
    # 零配置语义：不允许宿主机残余配置把探针引到主库/外置 Redis/JWT。
    for key in ("DATABASE_URL", "REDIS_URL", "JWT_SECRET"):
        env.pop(key, None)
    env["SERVER_PORT"] = str(port)
    env["STEPBY_BACKEND_LOG"] = str(run_dir / f"stepby-{tag}.log")
    f = open(log_path, "wb")
    proc = subprocess.Popen([str(exe)], cwd=str(run_dir), env=env, stdout=f, stderr=subprocess.STDOUT)
    try:
        wait_ready(proc, port, log_path)
    except Exception:
        stop_server(proc, f)
        raise
    return proc, f, log_path


def stop_server(proc: subprocess.Popen, f: object) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    try:
        f.close()  # type: ignore[attr-defined]
    except Exception:
        pass


def disable_captcha_on_fresh_db(db: Path) -> None:
    if not db.exists():
        raise RuntimeError(f"零配置初始化后未生成数据库：{db}")
    con = sqlite3.connect(str(db))
    try:
        c = con.cursor()
        c.execute("update sys_config set config_value='false' where config_key='sys.account.captchaEnabled'")
        if c.rowcount != 1:
            raise RuntimeError(f"预期更新 1 行验证码开关，实际 rowcount={c.rowcount}")
        # 本地共享态会缓存 sys_config，b653 探针 prep 同口径同步清理。
        try:
            c.execute(
                "update sys_shared_kv set kv_value='false' where kv_key='config:def:sys.account.captchaEnabled'"
            )
        except sqlite3.Error as e:
            print(f"shared_kv 同步跳过（表/键缺失）：{e}")
        con.commit()
    finally:
        con.close()


def main() -> int:
    exe = default_bin()
    port = int(os.environ.get("STEPBY_SMOKE_PORT", "18083"))
    tag = os.environ.get("STEPBY_SMOKE_TAG") or ("ci" + time.strftime("%H%M%S"))
    run_dir = Path(tempfile.mkdtemp(prefix="stepby-ci-write-smoke-"))
    print(f"RUN_DIR={run_dir} EXE={exe} PORT={port} TAG={tag}")
    proc = None
    f = None
    rc = 1
    try:
        if not exe.exists():
            raise RuntimeError(f"后端可执行文件不存在：{exe}（先 cargo build --locked）")
        if not B652.exists():
            raise RuntimeError(f"写链路探针脚本不存在：{B652}")

        # 1) 首次零配置启动：建库 + 初始化种子
        p, fh, _ = start_server(exe, run_dir, port, "init")
        stop_server(p, fh)
        disable_captcha_on_fresh_db(run_dir / "data" / "stepby.db")

        # 2) 重启后跑真实 HTTP 写链路探针
        proc, f, log_path = start_server(exe, run_dir, port, "run")
        env = os.environ.copy()
        env["STEPBY_SMOKE_BASE"] = f"http://127.0.0.1:{port}"
        env["STEPBY_SMOKE_ADMIN_USER"] = "admin"
        env["STEPBY_SMOKE_ADMIN_PASSWORD"] = "admin123"
        env["STEPBY_SMOKE_TAG"] = tag
        if os.environ.get("STEPBY_SMOKE_OUT"):
            env["STEPBY_SMOKE_OUT"] = os.environ["STEPBY_SMOKE_OUT"]
        r = subprocess.run(
            [sys.executable, str(B652)],
            cwd=str(run_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
        )
        out = (r.stdout or "") + (r.stderr or "")
        print(out)
        summary = re.search(r"SUMMARY passed=(\d+)/(\d+)", out)
        if r.returncode != 0:
            print(f"FAIL b652 写链路探针退出码 {r.returncode}\n后端日志尾部：\n{tail(log_path)}")
            rc = 1
        elif not summary:
            print("FAIL b652 输出缺少 SUMMARY passed=N/N 汇总行")
            rc = 1
        elif int(summary.group(1)) != int(summary.group(2)) or int(summary.group(2)) < 54:
            print(f"FAIL b652 结果不完整：{summary.group(0)}")
            rc = 1
        else:
            print(f"WRITE_SMOKE_PASS {summary.group(0)}（隔离临时库 + 真实 HTTP，主库/8080 零触碰）")
            rc = 0
    except Exception as e:
        print(f"FAIL {e}")
        rc = 1
    finally:
        if proc is not None and f is not None:
            stop_server(proc, f)
        if os.environ.get("STEPBY_KEEP_RUN_DIR") == "1" and rc != 0:
            print(f"保留现场目录：{run_dir}")
        else:
            shutil.rmtree(run_dir, ignore_errors=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())