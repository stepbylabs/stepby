#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Helm values ↔ 模板 ↔ 后端 env 三方同源核对（防"假旋钮"）。

三条判据，方向各不相同：
  U 未被消费：values.yaml 里写了、模板从不读的键 ⇒ 运营照着 README 改了就以为生效，
     实际不起作用（最坏的一类配置：看起来有开关）。
  D 悬空引用：模板里写了 `.Values.a.b` 但 values.yaml 没有 ⇒ Go 模板解成 <no value>/空串，
     渲染照样成功，只是值悄悄没了。
  E 后端不认：chart 给容器设的环境变量名，在 `settings.rs` 的 `apply_env_overrides()` 里
     没有对应 `std::env::var("NAME")` ⇒ 这个旋钮在应用侧根本不存在（首轮实测抓到
     prod compose 设 `STEPBY_METRICS_TOKEN`，而真实名是 `MONITOR_METRICS_TOKEN`）。

用法：python scripts/helm_values_audit.py [--selftest] [--gate]
"""

from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile

try:
    import yaml as _yaml
except Exception:
    _yaml = None

SEP = os.sep
CHART_REL = "deploy" + SEP + "helm" + SEP + "stepby"
# chart 里合法"不消费"的键：由 helm 自身语义消费
HELM_BUILTIN = {"nameOverride", "fullnameOverride"}
# 后端确实读取、但当前 chart 没用的 env（不作为判据方向，仅供人工参考）
RE_VALUES_REF = re.compile(r"\.Values\.([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)")
RE_ENV_SET = re.compile(r"^- name:\s*([A-Z0-9_]+)\s*$", re.M)


def _leaf_paths(node, prefix=""):
    out = set()
    if isinstance(node, dict):
        for k, v in node.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict) and v:
                out |= _leaf_paths(v, p)
            else:
                out.add(p)
    return out


def template_refs(chart_dir: str) -> set[str]:
    refs = set()
    tdir = os.path.join(chart_dir, "templates")
    for f in sorted(os.listdir(tdir)):
        text = io.open(os.path.join(tdir, f), encoding="utf-8", errors="replace").read()
        refs |= set(RE_VALUES_REF.findall(text))
    return refs


def consumed(refs: set[str], leaves: set[str]) -> set[str]:
    """键 K 被消费 ⇽ 某条引用路径等于 K，或是 K 的祖先（整块 dict 传进 helper 也算消费）。"""
    hit = set()
    for k in leaves:
        parts = k.split(".")
        for i in range(1, len(parts) + 1):
            if ".".join(parts[:i]) in refs:
                hit.add(k)
                break
    return hit


SETTINGS_REL = os.path.join("stepby-axum", "src", "config", "settings.rs")


def backend_envs(root: str):
    """settings.rs apply_env_overrides 里真实读取的环境变量名；找不到源文件返回 None。

    返回空集合与返回 None 必须区分：None 表示**没法核对**。早先版本把"找不到"当成空集合，
    于是 E 判据静默退化成"一条不报"——少报比报错危险得多（判据看似在跑，实则已断电）。
    """
    for base in (root, os.path.dirname(root.rstrip(os.sep))):
        p = os.path.join(base, SETTINGS_REL)
        if os.path.exists(p):
            text = io.open(p, encoding="utf-8", errors="replace").read()
            return set(re.findall(r'std::env::var\("([A-Z0-9_]+)"\)', text))
    return None


def chart_envs(chart_dir: str) -> set[str]:
    """chart 注入给容器的 env 名（_helpers.tpl + deployment/frontend-deployment）。"""
    out = set()
    for name in ("_helpers.tpl", "deployment.yaml", "frontend-deployment.yaml"):
        p = os.path.join(chart_dir, "templates", name)
        if os.path.exists(p):
            out |= set(RE_ENV_SET.findall(io.open(p, encoding="utf-8", errors="replace").read()))
    return out


def audit(root: str, settings_root: str | None = None) -> tuple[set, set, set]:
    chart_dir = os.path.join(root, CHART_REL)
    # 判据源缺失必须**响亮失败**：返回空集合会让 --gate 打印 OK，
    # 与"根本没跑"不可区分（本轮实测踩过的假绿形态，见 b77 台账 §10）。
    if _yaml is None:
        return set(), {"<无法核对：未安装 pyyaml（A/D 判据断电）>"}, set()
    if not os.path.isdir(chart_dir):
        return {"<chart 目录不存在：%s>" % chart_dir}, set(), set()
    values = _yaml.safe_load(io.open(os.path.join(chart_dir, "values.yaml"), encoding="utf-8"))
    leaves = _leaf_paths(values or {})
    refs = template_refs(chart_dir)
    unused = {k for k in leaves - consumed(refs, leaves) if k.split(".")[0] not in HELM_BUILTIN}
    dangling = {r for r in refs if r not in leaves and not any(l.startswith(r + ".") for l in leaves)}
    known = backend_envs(settings_root or root)
    injected = chart_envs(chart_dir)
    bogus_env = set()
    if known is None:
        # 核对源缺失 ⇒ 明确报一条，绝不静默通过
        bogus_env = {"<无法核对：找不到 stepby-axum/src/config/settings.rs（E 判据断电）>"}
    else:
        ignore = {"TZ", "RUST_LOG", "SERVER_HOST", "SERVER_PORT", "PATH", "HOME"}
        bogus_env = {e for e in injected - known if e not in ignore and "_" in e}
    return unused, dangling, bogus_env



def selftest(root: str) -> int:
    if _yaml is None:
        print("✘ SELFTEST 无法执行：未安装 pyyaml（自检不得静默跳过）")
        return 1
    tmp = tempfile.mkdtemp(prefix="helmvalues-")
    try:
        chart_src = os.path.join(root, CHART_REL)
        chart_dst = os.path.join(tmp, *CHART_REL.split(SEP))
        shutil.copytree(chart_src, chart_dst)
        # E 判据的核对源永远是真实仓库（chart 副本被搬到临时目录，旁边没有 settings.rs）
        base_unused, base_dangle, base_bogus = audit(tmp, settings_root=root)
        if base_bogus and all("无法核对" in x for x in base_bogus):
            print("✘ SELFTEST：chart 副本旁边找不到 settings.rs ⇒ E 判据无法自证，测试无效")
            return 1
        if base_unused or base_dangle:
            print("✘ 干净 chart 基线就不自洽：")
            for x in sorted(base_unused)[:8]:
                print("   未消费 " + x)
            for x in sorted(base_dangle)[:8]:
                print("   悬空引用 " + x)
            return 1
        # 注入三类损坏
        vp = os.path.join(chart_dst, "values.yaml")
        io.open(vp, "a", encoding="utf-8").write("\nzz_dead_knob:\n  depth: 1\n")
        tp = os.path.join(chart_dst, "templates", "deployment.yaml")
        t = io.open(tp, encoding="utf-8").read()
        io.open(tp, "w", encoding="utf-8").write(t.replace("imagePullPolicy: {{ .Values.image.pullPolicy }}",
                                                          "imagePullPolicy: {{ .Values.image.pullPolicyTypo }}"))
        hp = os.path.join(chart_dst, "templates", "_helpers.tpl")
        h = io.open(hp, encoding="utf-8").read()
        io.open(hp, "w", encoding="utf-8").write(
            h.replace("- name: LOG_RETENTION_DAYS", "- name: STEPBY_LOG_RETENTION_DAYS"))
        u, d, b = audit(tmp, settings_root=root)
        misses = []
        if "zz_dead_knob.depth" not in u:
            misses.append("未注入未消费键没被抓到")
        if "image.pullPolicyTypo" not in d:
            misses.append("悬空引用没被抓到")
        if not any("LOG_RETENTION" in x for x in b):
            misses.append("后端不认的 env 名没被抓到")
        if misses:
            for m in misses:
                print("✘ SELFTEST：" + m)
            return 1
        print("SELFTEST OK：未消费键 / 悬空引用 / 假 env 名 三类注入全部被抓到，干净基线不误报")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Helm values 同源核对")
    # 默认核对**本仓工作树**；指向恢复证据树会让 gate 对一份旧副本发绿（b77 实测踩坑）。
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest(args.root)
    unused, dangling, bogus = audit(args.root)
    print("=" * 70)
    print("HELM values 同源核对：" + os.path.join(args.root, CHART_REL))
    for label, rows in (("未被模板消费的键", unused), ("模板引用但 values.yaml 没有的键", dangling),
                       ("后端 settings.rs 不读的 env 名", bogus)):
        if rows:
            print(f"  ✘ {label}：{len(rows)} 条")
            for x in sorted(rows):
                print("     - " + x)
        else:
            print(f"  ✔ {label}：0 条")
    bad = bool(unused or dangling or bogus)
    print("-" * 70)
    print("HELM_VALUES_AUDIT " + ("FAIL" if bad else "OK"))
    return 1 if (bad and args.gate) else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
