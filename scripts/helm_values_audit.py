#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Helm values ↔ 模板 ↔ 后端 env 三方同源核对（防"假旋钮"）。

四条判据，方向各不相同：
  U 未被消费：values.yaml 里写了、模板从不读的键 ⇒ 运营照着 README 改了就以为生效，
     实际不起作用（最坏的一类配置：看起来有开关）。
  D 悬空引用：模板里写了 `.Values.a.b` 但 values.yaml 没有 ⇒ Go 模板解成 <no value>/空串，
     渲染照样成功，只是值悄悄没了。
  E 后端不认：chart 给容器设的环境变量名，在 `settings.rs` 的 `apply_env_overrides()` 里
     没有对应 `std::env::var("NAME")` ⇒ 这个旋钮在应用侧根本不存在（首轮实测抓到
     prod compose 设 `STEPBY_METRICS_TOKEN`，而真实名是 `MONITOR_METRICS_TOKEN`）。
  V 值不在档：env 名对了、**值**却是后端不认识的档位 ⇒ 后端静默回落默认档（fail-safe），
     于是"chart 写着 open、应用跑着 closed"，而 E 判据一条都不报（b146 实测：values.yaml
     写 `rateLimitMode: auto` 而后端只有 `local|redis` 两档 ⇒ 默认 2 副本的 chart 被折成
     进程内令牌桶，只剩一句启动 WARN）。V 判据把"档位取值集合"跨语言对账回
     `settings.rs` 的注册常量，**不建第二份清单**（两处实现必漂，AGENTS ㉘）。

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
# env 名 → settings.rs 里"该档位的合法取值"注册常量名。
# 只收**后端已有注册常量**的 env：给没有注册表的键硬抄一份合法值清单，等于造第二事实源
# （前端 EP 图标全集、`sideTheme` 值域都是走"读对方那份常量"的同一条路子）。
VALUE_DOMAIN_ENVS = {
    "CACHE_MODE": "CACHE_MODES",
    "RATE_LIMIT_MODE": "RATE_LIMIT_MODES",
}
# 只认"env 值 = 单个 values.yaml 标量"这一种形状：`join`/`printf`/`include`/`default`/条件块
# 的取值不是标量字面量，判它要么误报一片要么写一堆特例 ⇒ 记为"不可判定"留痕，不冒充核对过。
RE_SCALAR_ENV_VALUE = re.compile(
    r"^[ \t]*- name:\s*([A-Z0-9_]+)\s*\n^[ \t]+value:\s*\{\{-?\s*\.Values\.([A-Za-z0-9_.]+)"
    r"\s*\|\s*quote\s*-?\}\}[ \t]*$",
    re.M,
)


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


def settings_text(root: str):
    """settings.rs 原文；找不到返回 None（E/V 两条判据共用同一条"核对源在哪儿"的规则）。"""
    for base in (root, os.path.dirname(root.rstrip(os.sep))):
        p = os.path.join(base, SETTINGS_REL)
        if os.path.exists(p):
            return io.open(p, encoding="utf-8", errors="replace").read()
    return None


def backend_envs(root: str):
    """settings.rs apply_env_overrides 里真实读取的环境变量名；找不到源文件返回 None。

    返回空集合与返回 None 必须区分：None 表示**没法核对**。早先版本把"找不到"当成空集合，
    于是 E 判据静默退化成"一条不报"——少报比报错危险得多（判据看似在跑，实则已断电）。
    """
    text = settings_text(root)
    if text is None:
        return None
    # b280：b278 把布尔开关收口到 env_bool(...) 单一事实源（大小写/空白不敏感），
    # PERMISSION_DENY_BY_DEFAULT / SSO_ENABLED / SCIM_ENABLED 不再以 `std::env::var`
    # 字面出现，旧正则只认后者 ⇒ 三条真实生效的 env 被误报"后端不认"（假红）。
    # b649：非空字符串开关收口到 env_non_empty(...)（trim 后空串视同未设置，避免容器
    # 空变量覆盖配置文件值），SECRETS_* / VAULT_* / *_TLS_* 走该形态 ⇒ 一并识别。
    # 三种读取形态都只认字面量 env 名（不认变量拼接，保持 fail-closed）。
    return set(re.findall(
        r'(?:std::env::var|env_bool|env_non_empty)\("([A-Z0-9_]+)"\)', text))


# 模板采集面下限：原实现把 _helpers.tpl / deployment.yaml / frontend-deployment.yaml 三个文件名
# 写死，新增模板文件里的 env 站点会被 E 判据整片漏掉（假绿），把站点迁走又会被 V 判据误报
# "已无 env 站点"（假红）。改成全目录遍历后仍须守住"采集面不得比原来更窄"：目录被挪空/改名到
# 只剩 0~2 个文件时宁可报"无法核对"，也不得静默全通过（判据断电比报错危险，同 backend_envs）。
MIN_TEMPLATE_FILES = 3
_TEMPLATE_UNAVAILABLE = object()


class _TemplateUnavailable(Exception):
    """templates/ 采集面不足：调用方必须转成响亮的"无法核对"，不得当成空集合。"""

    def __init__(self, tdir: str, names: list[str]):
        self.tdir = tdir
        self.names = names
        super().__init__(f"模板文件数 {len(names)} < {MIN_TEMPLATE_FILES}: {tdir}")


def template_texts(chart_dir: str):
    """templates/ 全目录文本遍历生成器：sorted(os.listdir(tdir))，读所有文件。

    chart_envs / chart_scalar_values 共用同一条采集面：任何新增模板文件都自动纳入核对，
    不再因为没写进硬编码文件名清单而被漏掉；采集面不足则抛 _TemplateUnavailable，
    由调用方转成"无法核对"哨兵（与 _MISSING 同款风格）。
    """
    tdir = os.path.join(chart_dir, "templates")
    try:
        names = sorted(os.listdir(tdir))
    except OSError as exc:
        raise _TemplateUnavailable(tdir, []) from exc
    if len(names) < MIN_TEMPLATE_FILES:
        raise _TemplateUnavailable(tdir, names)
    for name in names:
        p = os.path.join(tdir, name)
        if not os.path.isfile(p):
            continue
        yield name, io.open(p, encoding="utf-8", errors="replace").read()


def chart_envs(chart_dir: str):
    """chart 注入给容器的 env 名（templates/ 全目录；采集面不足返回哨兵）。"""
    out = set()
    try:
        for _name, text in template_texts(chart_dir):
            out |= set(RE_ENV_SET.findall(text))
    except _TemplateUnavailable:
        return _TEMPLATE_UNAVAILABLE
    return out


def parse_str_const(text: str, name: str):
    """读 `pub const NAME: &[&str] = &["a", "b"];` 的**字面量集合**（语义读，不读字节）。

    跨行 / 折行 / 尾逗号都参与（b85 ⑰ 那条：把工具链的排版决定当成事实，判据每次提交后必红）。
    解析不出任何一项 ⇒ None，由调用方转成"无法核对"哨兵——常量改名后按空集合判"取值不合法"
    会把三条正常档位一起报成缺陷，而按空集合判"全通过"则等于这条腿断电。
    """
    m = re.search(
        r"pub const %s\s*:\s*&\[[^\]]*\]\s*=\s*&\[(.*?)\]\s*;" % re.escape(name),
        text,
        re.S,
    )
    if not m:
        return None
    items = re.findall(r'"([^"]*)"', m.group(1))
    return items or None


def chart_scalar_values(chart_dir: str):
    """env 名 → 它取的 values.yaml 路径（templates/ 全目录；采集面不足返回哨兵）。"""
    out: dict[str, str] = {}
    try:
        for _name, text in template_texts(chart_dir):
            for env, path in RE_SCALAR_ENV_VALUE.findall(text):
                out.setdefault(env, path)
    except _TemplateUnavailable:
        return _TEMPLATE_UNAVAILABLE
    return out


_MISSING = object()


def _values_at(values, dotted: str):
    """按点分路径取值；任一段不存在 ⇒ 哨兵（不得与"值真的是 null"混成一类）。"""
    node = values
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return _MISSING
        node = node[part]
    return node


# 后端解档位一律 `trim().to_ascii_lowercase()`（settings.rs 的 CacheMode/RateLimitMode::resolve），
# 所以判据必须按同一口径比，否则 ` Redis ` 这种合法写法会被判红——
# "顺手把非法值也当合法"和"为安全把合法值也挡掉"都是缺陷。
def _normalize(v) -> str:
    return str(v).strip().lower()


def value_domain_audit(root: str, settings_root: str | None = None):
    """V 判据：chart 写的档位**取值**必须在后端注册常量里。

    返回 (findings, evidence)；evidence = {"judged": [...], "undecidable": [...]}。
    `judged` 是"这条腿今天真的核对了哪几项"的凭证 ⇒ 采集面为空与结论干净必须可区分
    （AGENTS ⑥：反脆弱必须配期望成功的正控；本仓同款：允许表的"未命中"要打在筛选前的原始集合上）。
    """
    findings: set[str] = set()
    judged: list[str] = []
    undecidable: list[str] = []
    empty = {"judged": judged, "undecidable": undecidable}
    text = settings_text(settings_root or root)
    if text is None:
        return {"<无法核对：找不到 stepby-axum/src/config/settings.rs（V 判据断电）>"}, empty
    chart_dir = os.path.join(root, CHART_REL)
    vp = os.path.join(chart_dir, "values.yaml")
    if not os.path.exists(vp):
        return {"<无法核对：chart 没有 values.yaml（V 判据断电）>"}, empty
    values = _yaml.safe_load(io.open(vp, encoding="utf-8")) or {}
    scalars = chart_scalar_values(chart_dir)
    injected = chart_envs(chart_dir)
    if scalars is _TEMPLATE_UNAVAILABLE or injected is _TEMPLATE_UNAVAILABLE:
        findings.add(
            "<无法核对：chart templates/ 模板文件数不足 %d（或目录不可读）⇒ E/V 判据采集面断电，"
            "不得据此判 chart 档位合法>" % MIN_TEMPLATE_FILES
        )
        return findings, empty
    for env, const_name in sorted(VALUE_DOMAIN_ENVS.items()):
        domain = parse_str_const(text, const_name)
        if domain is None:
            findings.add(
                "<无法核对：settings.rs 里解析不到 `pub const %s` ⇒ %s 的值域对账断电，"
                "不得据此判 chart 取值合法>" % (const_name, env)
            )
            continue
        low = {_normalize(x) for x in domain}
        if env not in injected:
            # 登记了却没有站点 ⇒ 条目腐化：这条判据管的是不存在的旋钮（同"未命中的豁免必须报撤销"）
            findings.add(
                "登记的值域条目 `%s` 在 chart 里已无 env 站点 ⇒ 要么把旋钮补回来，要么撤下这条登记" % env
            )
            continue
        path = scalars.get(env)
        if path is None:
            undecidable.append(
                "%s（取值不是单个 values.yaml 标量：来自 secret / join / default / 条件块"
                " ⇒ V 判据不判）" % env
            )
            continue
        raw = _values_at(values, path)
        if raw is _MISSING:
            # values.yaml 缺这一项由 D 判据（悬空引用）点名，这里不重复报：
            # 同一成因两条红，会把人支使去查已经对的那一条
            undecidable.append("%s（.Values.%s 在 values.yaml 里不存在 ⇒ 由 D 判据点名）" % (env, path))
            continue
        if isinstance(raw, (dict, list)):
            undecidable.append(
                "%s（.Values.%s 是%s、不是档位标量 ⇒ V 判据不判）"
                % (env, path, "表" if isinstance(raw, dict) else "列表")
            )
            continue
        got = _normalize(raw)
        if got not in low:
            findings.add(
                "%s = %r（取自 .Values.%s）不在后端注册档位 %s = %s 内 ⇒ "
                "应用侧 fail-safe 静默回落默认档：chart 显示的开关与实际行为分裂"
                % (env, raw, path, const_name, sorted(domain))
            )
        else:
            judged.append("%s = %s（∈ %s，共 %d 档）" % (env, got, const_name, len(domain)))
    return findings, {"judged": judged, "undecidable": undecidable}


def storage_semantics_audit(values: dict) -> set[str]:
    """RWO PVC × 多副本的结构矛盾（b258）。

    deployment.yaml 所有后端副本挂同一 `claimName: <fullname>-{uploads,backups,data}`，
    不是 per-pod PVC 也不是 StatefulSet。RWO 卷在多节点集群只能被一个节点 attach，
    第 2 副本若被调度到别的节点即永久 Pending —— 开箱即用的 chart 必须默认自洽。

    判据按"生效副本数"与"启用的卷的访问模式"两项内容事实派生，不认 values 文件名/注释：
      · 生效副本数 = autoscaling.enabled ? max(autoscaling.minReplicas, replicaCount) : replicaCount；
      · 任一启用的持久化卷 accessModes 只有 ReadWriteOnce（且非 RWX/MRW）⇒ 矛盾；
      · 若 uploadBackend=s3 且只留 data 卷（SQLite 档才用），须看 data 卷本身是否仍 RWO 多副本。
    任一读不到/类型不对即返回空集（不可判定不冒充矛盾——由默认值收敛与 README 兜底），
    这与本脚本其余判据"读不到即响亮失败"的分工不同：此处是**推理**而非同源核对，
    不可判定时打绿比假红安全（不会拦住合法部署）。
    """
    if not isinstance(values, dict):
        return set()
    try:
        replicas = int(values.get("replicaCount", 1))
        auto = values.get("autoscaling") or {}
        if bool(auto.get("enabled", False)):
            replicas = max(replicas, int(auto.get("minReplicas", 1)))
    except (TypeError, ValueError):
        return set()
    if replicas <= 1:
        return set()
    persistence = values.get("persistence") or {}
    if not isinstance(persistence, dict):
        return set()
    out: set[str] = set()
    for name, cfg in persistence.items():
        if not isinstance(cfg, dict) or not bool(cfg.get("enabled", False)):
            continue
        modes = cfg.get("accessModes") or []
        if isinstance(modes, str):
            modes = [modes]
        modes = {str(m).strip() for m in modes}
        if modes and modes <= {"ReadWriteOnce"}:
            out.add(
                "persistence.%s 是 RWO 且生效副本数=%d（replicaCount/HPA）：多节点第 2 副本 "
                "PVC attach 失败永久 Pending；需切 RWX 或关该卷用 S3 档" % (name, replicas)
            )
    return out


def audit(root: str, settings_root: str | None = None):
    """返回 (未消费, 悬空引用, 假 env 名, 值域外, V 侧凭证)。"""
    chart_dir = os.path.join(root, CHART_REL)
    # 判据源缺失必须**响亮失败**：返回空集合会让 --gate 打印 OK，
    # 与"根本没跑"不可区分（本轮实测踩过的假绿形态，见 b77 台账 §10）。
    if _yaml is None:
        return set(), {"<无法核对：未安装 pyyaml（U/D/V 判据断电）>"}, set(), set(), _empty_ev()
    if not os.path.isdir(chart_dir):
        return {"<chart 目录不存在：%s>" % chart_dir}, set(), set(), set(), _empty_ev()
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
    elif injected is _TEMPLATE_UNAVAILABLE:
        # 模板采集面不足 ⇒ 同样响亮失败；不能因为"读到的 env 为空"就判全通过
        bogus_env = {
            "<无法核对：chart templates/ 模板文件数不足 %d（或目录不可读）⇒ E 判据断电>"
            % MIN_TEMPLATE_FILES
        }
    else:
        ignore = {"TZ", "RUST_LOG", "SERVER_HOST", "SERVER_PORT", "PATH", "HOME"}
        bogus_env = {e for e in injected - known if e not in ignore and "_" in e}
    values_bad, v_evidence = value_domain_audit(root, settings_root)
    return unused, dangling, bogus_env, values_bad, v_evidence


def _empty_ev():
    return {"judged": [], "undecidable": []}



def _fresh_chart(tmp: str, name: str, root: str) -> str:
    """独立场景根目录：一份只带本场景那一处损坏的 chart 副本。

    三个以上损坏挤在同一棵树里，A 的副作用会替 B 说话（例如删掉 env 站点之后值域判据
    本来就取不到值，于是"值域外必须被抓"这条其实是空跑）。
    """
    dst_root = os.path.join(tmp, name)
    os.makedirs(dst_root, exist_ok=True)
    shutil.copytree(
        os.path.join(root, CHART_REL), os.path.join(dst_root, *CHART_REL.split(SEP))
    )
    return dst_root


def _write_values_rate_limit(chart_root: str, mode: str) -> bool:
    """把夹具的 `rateLimitMode: auto` 换成指定写法；换不动 ⇒ 返回 False（夹具失效必须响亮，
    不能让"改坏了的夹具"退化成一条恒不匹配的注入 ⇒ 用例空跑还报绿（AGENTS ⑥）。"""
    vp = os.path.join(chart_root, *CHART_REL.split(SEP), "values.yaml")
    text = io.open(vp, encoding="utf-8").read()
    if "rateLimitMode: auto" not in text:
        return False
    io.open(vp, "w", encoding="utf-8").write(text.replace("rateLimitMode: auto", "rateLimitMode: " + mode))
    return True


def selftest(root: str) -> int:
    if _yaml is None:
        print("✘ SELFTEST 无法执行：未安装 pyyaml（自检不得静默跳过）")
        return 1
    tmp = tempfile.mkdtemp(prefix="helmvalues-")
    misses: list[str] = []
    v_scen = 0
    try:
        base_root = _fresh_chart(tmp, "baseline", root)
        chart_dst = os.path.join(base_root, *CHART_REL.split(SEP))
        # E/V 判据的核对源永远是真实仓库（chart 副本被搬到临时目录，旁边没有 settings.rs）
        base_unused, base_dangle, base_bogus, base_values, base_ev = audit(base_root, settings_root=root)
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
        # 正控：值域这条腿必须**真的核对过**登记的每一项，"一条都没取到"不得读成"干净"
        if base_values or len(base_ev["judged"]) != len(VALUE_DOMAIN_ENVS):
            misses.append(
                "干净基线的值域对账没跑满采集面：判 %d/%d 项，红 %d 条（%s）"
                % (
                    len(base_ev["judged"]),
                    len(VALUE_DOMAIN_ENVS),
                    len(base_values),
                    "；".join(sorted(base_values))[:160],
                )
            )
        # 注入三类损坏（同一棵树：这三族的判据方向互不相干）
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
        u, d, b, _vb, _ev = audit(base_root, settings_root=root)
        if "zz_dead_knob.depth" not in u:
            misses.append("未注入未消费键没被抓到")
        if "image.pullPolicyTypo" not in d:
            misses.append("悬空引用没被抓到")
        if not any("LOG_RETENTION" in x for x in b):
            misses.append("后端不认的 env 名没被抓到")

        # ---- b281 G-1：模板遍历必须覆盖新增文件，且采集面不足要响亮失败 ----
        # (a) 反例：新建模板文件（不在原硬编码三文件名清单里）写入未知 env ⇒ E 判据必命中。
        #     旧实现用文件名白名单会一条不报（假绿），这正是本轮立项的缺陷形状。
        s6 = _fresh_chart(tmp, "new_template", root)
        tdir6 = os.path.join(s6, *CHART_REL.split(SEP), "templates")
        io.open(os.path.join(tdir6, "zz_worker_deployment.yaml"), "w", encoding="utf-8").write(
            "containers:\n  - name: worker\n    env:\n"
            "- name: ZZ_WORKER_BOGUS_ENV\n  value: 'x'\n"
        )
        _u6, _d6, b6, _vb6, _ev6 = audit(s6, settings_root=root)
        if not any("ZZ_WORKER_BOGUS_ENV" in x for x in b6):
            misses.append("G-1(a)：新增模板文件里的 bogus env 没被 E 判据抓到（硬编码文件名清单假绿）")

        # (b) 正例：把 RATE_LIMIT_MODE 的 env 站点整段搬到新模板文件 ⇒ V 判据不得误报"已无 env 站点"。
        #     旧实现只读三文件名会误判站点消失（假红），连带 judged 采集面也塌掉。
        s7 = _fresh_chart(tmp, "moved_site", root)
        tdir7 = os.path.join(s7, *CHART_REL.split(SEP), "templates")
        hp7 = os.path.join(tdir7, "_helpers.tpl")
        h7 = io.open(hp7, encoding="utf-8").read()
        site7 = "- name: RATE_LIMIT_MODE\n  value: {{ .Values.config.rateLimitMode | quote }}\n"
        if site7 not in h7:
            misses.append("G-1(b)夹具失效：_helpers.tpl 里找不到完整的 RATE_LIMIT_MODE 站点")
        else:
            io.open(hp7, "w", encoding="utf-8").write(h7.replace(site7, ""))
            io.open(os.path.join(tdir7, "zz_rate_limit.yaml"), "w", encoding="utf-8").write(
                "# 从 _helpers.tpl 迁来的 env 站点\n" + site7
            )
            v7, ev7 = value_domain_audit(s7, settings_root=root)
            if any("RATE_LIMIT_MODE" in x and "已无 env 站点" in x for x in v7):
                misses.append("G-1(b)：env 站点迁到新模板文件后被误报'已无 env 站点'（假红，Red=%s）" % sorted(v7)[:2])
            if not any("RATE_LIMIT_MODE" in x for x in ev7["judged"]):
                misses.append("G-1(b)：站点迁移后 RATE_LIMIT_MODE 仍应照常核对并落进 judged")

        # (c) fail-closed：模板文件数低于下限（0~2 个）⇒ E/V 两条都必须报"无法核对"，
        #     不得把"读到的 env 为空"当成"全通过"（判据静默断电比报错危险）。
        s8 = _fresh_chart(tmp, "too_few_templates", root)
        tdir8 = os.path.join(s8, *CHART_REL.split(SEP), "templates")
        for f in sorted(os.listdir(tdir8)):
            os.remove(os.path.join(tdir8, f))
        for f in ("_helpers.tpl", "deployment.yaml"):
            io.open(os.path.join(tdir8, f), "w", encoding="utf-8").write("# stub\n")
        _u8, _d8, b8, v8, _ev8 = audit(s8, settings_root=root)
        if not any("无法核对" in x and "模板" in x for x in b8):
            misses.append("G-1(c)：模板文件数不足下限，E 判据未报'无法核对'（静默全通过）")
        if not any("无法核对" in x and "模板" in x for x in v8):
            misses.append("G-1(c)：模板文件数不足下限，V 判据未报'无法核对'（静默全通过）")

        # ---- V 判据五条独立场景（分开建树：一处损坏会顶掉另一处的输入）----
        # ① 非法档位必须被抓（这正是 b146 立项形状：chart 写 auto、后端只认 local|redis）
        s1 = _fresh_chart(tmp, "illegal", root)
        if not _write_values_rate_limit(s1, "cluster"):
            misses.append("值域①夹具失效：values.yaml 里没有 `rateLimitMode: auto` 可改")
        else:
            v1, _ev1 = value_domain_audit(s1, settings_root=root)
            if not any("RATE_LIMIT_MODE" in x and "cluster" in x for x in v1):
                misses.append("值域①：chart 写非法档位 cluster 没被抓到（红=%s）" % sorted(v1)[:2])
            v_scen += 1

        # ② 大小写 / 首尾空格是后端 resolve 里就吃掉的合法写法 ⇒ 不得判红
        #    （"为安全把合法值也挡掉"同样是缺陷：红了之后人的动作是放宽判据）
        s2 = _fresh_chart(tmp, "normalized", root)
        if not _write_values_rate_limit(s2, '" REDIS "'):
            misses.append("值域②夹具失效：values.yaml 里没有 `rateLimitMode: auto` 可改")
        else:
            v2, ev2 = value_domain_audit(s2, settings_root=root)
            if any("RATE_LIMIT_MODE" in x for x in v2):
                misses.append("值域②：合法值 ' REDIS ' 被误判红（后端 trim+lowercase 后 = redis）："
                              "%s" % sorted(v2)[:1])
            if not any("RATE_LIMIT_MODE" in x for x in ev2["judged"]):
                misses.append("值域②：归一化通过的取值没有落进凭证（judged=%s）" % ev2["judged"])
            v_scen += 1

        # ③ 常量读不到 ⇒ 响亮"无法核对"，而且不得连带把另一条登记的判据洗成空跑
        s3 = _fresh_chart(tmp, "noconst", root)
        fake = os.path.join(tmp, "fake_repo")
        real_settings = os.path.join(root, SETTINGS_REL)
        if not os.path.exists(real_settings):
            misses.append("值域③夹具失效：读不到 %s" % real_settings)
        else:
            broken = io.open(real_settings, encoding="utf-8").read().replace(
                "pub const RATE_LIMIT_MODES", "pub const RATE_LIMIT_MODES_RENAMED"
            )
            if "RATE_LIMIT_MODES_RENAMED" not in broken:
                misses.append("值域③夹具失效：改不动 `pub const RATE_LIMIT_MODES` 这个名字")
            else:
                fake_settings = os.path.join(fake, SETTINGS_REL)
                os.makedirs(os.path.dirname(fake_settings), exist_ok=True)
                io.open(fake_settings, "w", encoding="utf-8").write(broken)
                v3, ev3 = value_domain_audit(s3, settings_root=fake)
                if not any("无法核对" in x and "RATE_LIMIT_MODES" in x for x in v3):
                    misses.append("值域③：解析不到注册常量时没有报'无法核对'（红=%s）" % sorted(v3)[:2])
                if not any("CACHE_MODE" in x for x in ev3["judged"]):
                    misses.append("值域③：一条登记断电，另一条仍应照常核对（judged=%s）" % ev3["judged"])
                v_scen += 1

        # ④ 登记了但 chart 已无站点 ⇒ 条目腐化必须点名（否则这条判据管的是不存在的旋钮）
        s4 = _fresh_chart(tmp, "rotten", root)
        hp4 = os.path.join(s4, *CHART_REL.split(SEP), "templates", "_helpers.tpl")
        h4 = io.open(hp4, encoding="utf-8").read()
        if "- name: RATE_LIMIT_MODE" not in h4:
            misses.append("值域④夹具失效：chart 里没有 `- name: RATE_LIMIT_MODE` 站点")
        else:
            # 换成一个别的名字：站点没了、值也读不到，只有"条目腐化"这一支该报
            io.open(hp4, "w", encoding="utf-8").write(
                h4.replace("- name: RATE_LIMIT_MODE", "- name: RATE_LIMIT_BACKEND")
            )
            v4, _ev4 = value_domain_audit(s4, settings_root=root)
            if not any("RATE_LIMIT_MODE" in x and "已无 env 站点" in x for x in v4):
                misses.append("值域④：登记条目失去站点后没有被报'条目腐化'（红=%s）" % sorted(v4)[:2])
            v_scen += 1

        # ⑤ 取值形状不是"单个标量"时**必须落进不可判定并留痕**，既不判红也不冒充核对过。
        #    这一支原先没有任何用例输入（"第四种结局必须有自己的输入"）：摘掉标量判据
        #    退化成一堆特例时，只有这条会红。
        s5 = _fresh_chart(tmp, "wrapped", root)
        hp5 = os.path.join(s5, *CHART_REL.split(SEP), "templates", "_helpers.tpl")
        h5 = io.open(hp5, encoding="utf-8").read()
        if "value: {{ .Values.config.rateLimitMode | quote }}" not in h5:
            misses.append("值域⑤夹具失效：RATE_LIMIT_MODE 的取值行不是 `| quote` 标量形状")
        else:
            io.open(hp5, "w", encoding="utf-8").write(
                h5.replace("value: {{ .Values.config.rateLimitMode | quote }}",
                           'value: {{ .Values.config.rateLimitMode | default "cluster" | quote }}')
            )
            v5, ev5 = value_domain_audit(s5, settings_root=root)
            if any("RATE_LIMIT_MODE" in x for x in v5):
                misses.append("值域⑤：非直接标量的取值被硬判红（应记不可判定）：%s" % sorted(v5)[:1])
            if not any("RATE_LIMIT_MODE" in x for x in ev5["undecidable"]):
                misses.append("值域⑤：跳过判定却没留痕（undecidable=%s）——'没判'与'判了且干净'必须可区分"
                              % ev5["undecidable"])
            if not any("CACHE_MODE" in x for x in ev5["judged"]):
                misses.append("值域⑤：另一条登记仍应照常核对（judged=%s）" % ev5["judged"])
            v_scen += 1

        # b258 RWO × 多副本结构判据：正控（RWO + 多副本必须报）+ 三个负控
        # （单副本 / RWX / 关卷各自不得报——判据不能把合法部署一并拦下）。
        rwo_multi = {
            "replicaCount": 2,
            "autoscaling": {"enabled": False, "minReplicas": 1},
            "persistence": {"uploads": {"enabled": True, "accessModes": ["ReadWriteOnce"]}},
        }
        if not storage_semantics_audit(rwo_multi):
            misses.append("RWO 判据正控：RWO + 2 副本没有报结构矛盾（虚锁）")
        if storage_semantics_audit({**rwo_multi, "replicaCount": 1}):
            misses.append("RWO 判据负控①：单副本挂 RWO 合法，不得报")
        if storage_semantics_audit({
            "replicaCount": 2, "autoscaling": {"enabled": False},
            "persistence": {"uploads": {"enabled": True, "accessModes": ["ReadWriteMany"]}},
        }):
            misses.append("RWO 判据负控②：RWX 卷多副本合法，不得报")
        if storage_semantics_audit({
            "replicaCount": 3, "autoscaling": {"enabled": True, "minReplicas": 3},
            "persistence": {"uploads": {"enabled": False, "accessModes": ["ReadWriteOnce"]}},
        }):
            misses.append("RWO 判据负控③：卷已关闭，不得报")
        # 生效副本数取 HPA 与 replicaCount 的较大者（绕过 replicaCount=1 的假单副本）
        hpa_multi = {
            "replicaCount": 1,
            "autoscaling": {"enabled": True, "minReplicas": 2},
            "persistence": {"backups": {"enabled": True, "accessModes": ["ReadWriteOnce"]}},
        }
        if not storage_semantics_audit(hpa_multi):
            misses.append("RWO 判据：HPA minReplicas=2 绕过 replicaCount=1 的多副本未抓到")

        # ---- b280：后端 env 读取形态必须认全（env_bool 是 b278 引入的布尔开关单源）----
        probe_root = os.path.join(tmp, "env_shape_probe")
        os.makedirs(os.path.join(probe_root, *os.path.dirname(SETTINGS_REL).split("/")), exist_ok=True)
        probe_settings = os.path.join(probe_root, *SETTINGS_REL.split("/"))
        io.open(probe_settings, "w", encoding="utf-8").write(
            'fn apply_env_overrides() {\n'
            '    let a = std::env::var("PLAIN_ENV").ok();\n'
            '    let b = env_bool("BOOL_ENV");\n'
            '    let c = env_bool("PERMISSION_DENY_BY_DEFAULT");\n'
            '    let d = env_non_empty("NONEMPTY_ENV");\n'
            '}\n'
        )
        probe_envs = backend_envs(probe_root)
        if probe_envs is None or not {"PLAIN_ENV", "BOOL_ENV", "PERMISSION_DENY_BY_DEFAULT", "NONEMPTY_ENV"} <= probe_envs:
            misses.append(f"后端 env 形态漏识：std::env::var + env_bool + env_non_empty 都应识别，实得 {probe_envs}")
        # 退化夹具：若只认 std::env::var，env_bool/env_non_empty 会被误判为"后端不认"（本锁要抓这个）

        # b315 D1：mail.existingSecret 单独设置必须仍是合法注入路径。静态钉住
        # _helpers.tpl 的 MAIL_PASSWORD 块有 else-if existingSecret 分支（与 metricsToken
        # 同口径）；旧模板整块包在 if password 里，只给外部 Secret 时 env 静默缺失。
        helpers = io.open(os.path.join(root, CHART_REL, "templates", "_helpers.tpl"),
                          encoding="utf-8").read()
        mp_at = helpers.find("name: MAIL_PASSWORD")
        mp_window = helpers[mp_at:mp_at + 260] if mp_at >= 0 else ""
        # 判据必须命中 "else if .Values.mail.existingSecret" 这一整串——仅在 name: 里
        # 用 existingSecret 作 default（旧形状）不算：那一版 password 留空时整块不进。
        if mp_at < 0 or "{{- else if .Values.mail.existingSecret }}" not in mp_window:
            misses.append("MAIL_PASSWORD 注入块缺少 existingSecret 单独分支（b315 D1 假旋钮回归）")

        if misses:
            for m in misses:
                print("✘ SELFTEST：" + m)
            return 1
        print(
            "SELFTEST OK：未消费键 / 悬空引用 / 假 env 名 / 档位值域 四类注入全部按预期；"
            "值域独立场景 %d 条（非法值被抓、归一化不误报、常量缺失响亮失败、"
            "登记条目腐化点名、非标的量记不可判定）；干净基线值域核对 %d/%d 项；"
            "RWO×多副本结构判据 5 组（正控 + 单副本/RWX/关卷/HPA 绕过四路）；"
            "G-1 模板遍历夹具 3 组（新文件 bogus env 命中 / 站点迁移不误报 / 采集面不足响亮失败）"
            % (v_scen, len(base_ev["judged"]), len(VALUE_DOMAIN_ENVS))
        )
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
    unused, dangling, bogus, values_bad, ev = audit(args.root)
    # b258：RWO × 多副本结构判据（独立于 U/D/E/V 同源核对，只读 values.yaml）
    values_path = os.path.join(args.root, CHART_REL, "values.yaml")
    try:
        parsed = _yaml.safe_load(io.open(values_path, encoding="utf-8")) if _yaml else None
    except Exception:
        parsed = None
    storage_bad = storage_semantics_audit(parsed or {}) if parsed is not None else set()
    print("=" * 70)
    print("HELM values 同源核对：" + os.path.join(args.root, CHART_REL))
    for label, rows in (("未被模板消费的键", unused), ("模板引用但 values.yaml 没有的键", dangling),
                       ("后端 settings.rs 不读的 env 名", bogus),
                       ("chart 档位取值不在后端注册值域内", values_bad),
                       ("RWO 卷 × 多副本结构矛盾", storage_bad)):
        if rows:
            print(f"  ✘ {label}：{len(rows)} 条")
            for x in sorted(rows):
                print("     - " + x)
        else:
            print(f"  ✔ {label}：0 条")
    # 凭证行：判了多少、判不了多少，两条都打——只打"0 条"就把"没取到值"洗成"没问题"
    print("  ℹ 值域已核对 %d 项：%s" % (len(ev["judged"]), "；".join(ev["judged"]) or "无"))
    if ev["undecidable"]:
        print("  ℹ 值域不可判定 %d 项：%s" % (len(ev["undecidable"]), "；".join(ev["undecidable"])))
    bad = bool(unused or dangling or bogus or values_bad or storage_bad)
    print("-" * 70)
    print("HELM_VALUES_AUDIT " + ("FAIL" if bad else "OK"))
    return 1 if (bad and args.gate) else 0


if __name__ == "__main__":
    try:
        from lib.stdio_utf8 import setup_stdio
        setup_stdio()
    except Exception:
        pass
    raise SystemExit(main())
