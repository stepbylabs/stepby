#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Helm 渲染矩阵校验：每个 values 形态都必须渲染出可被 YAML 解析的对象，且没有 <no value>。

只跑 `helm lint` 不够——lint 只走默认 values，条件分支（HPA 关闭、无 Ingress、S3 档、
引用现成 Secret、探针默认）里的模板错误要渲染到那条路径才暴露。
`<no value>` 是 Helm 拼错变量名的典型产物（渲染成功但值是空），必须显式禁止。
"""
import io
import json
import os
import subprocess
import sys

from _deps import require_yaml

yaml = require_yaml("helm_render_matrix")

from lib.stdio_utf8 import setup_stdio
setup_stdio()
# b337：双流统一 utf-8（原内联守卫收口到 lib/stdio_utf8 单源，b349 G3）
# chart 从**本仓**取（此前硬编码 C:/stepby-restore/merged——恢复树变成过期副本后，
# 这个门禁会在旧文件上跑出"绿"，而工作树里的 chart 从没被验过）
CHART_HOST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          'deploy', 'helm', 'stepby').replace('\\', '/')
HELM = ['docker', 'run', '--rm', '-v', CHART_HOST + ':/chart', 'alpine/helm:3.14.4']

CASES = [
    ('默认值（引用现成 Secret）',
     ['--set', 'database.existingSecret=stepby-external', '--set', 'redis.urlSecretKey=REDIS_URL'], True),
    ('chart 自建 Secret',
     ['--set', 'database.url=postgres://u:p@h:5432/db', '--set', 'redis.url=redis://:p@h:6379/0',
      '--set', 'jwt.secret=0123456789abcdef0123456789abcdef',
      '--set', 'jwt.configEncKey=confkey0123456789abcdef0123456789'], True),
    ('无 HPA / 无 Ingress / 无卷',
     ['--set', 'autoscaling.enabled=false', '--set', 'ingress.enabled=false',
      '--set', 'persistence.uploads.enabled=false', '--set', 'persistence.backups.enabled=false',
      '--set', 'database.existingSecret=stepby-external'], True),
    ('S3 存储档',
     ['--set', 'config.uploadBackend=s3',
      '--set', 'storageMode.s3.endpoint=http://minio:9000', '--set', 'storageMode.s3.bucket=stepby',
      '--set', 'storageMode.s3.credentialsExistingSecret=stepby-s3',
      '--set', 'database.existingSecret=stepby-external'], True),
    ('TLS + 自定义域名 + SQLite 数据卷',
     ['--set', 'ingress.tlsSecretName=my-tls', '--set', 'ingress.host=app.example.com',
      '--set', 'persistence.data.enabled=true', '--set', 'database.existingSecret=stepby-external'], True),
    ('SSO 开启 + 指标令牌 + 邮件口令',
     ['--set', 'config.ssoEnabled=true', '--set', 'config.ssoIssuer=https://app.example.com',
      '--set', 'config.metricsToken=metrics-token', '--set', 'mail.password=smtp-pass',
      '--set', 'database.existingSecret=stepby-external'], True),
    # b315 D1：只给 mail.existingSecret（口令在外部 Secret、password 留空）必须仍渲染出
    # MAIL_PASSWORD env。此前整块被 if password 包住，这一路注入不了，渲染仍成功但 env 缺失。
    ('邮件口令走外部 Secret（password 留空）',
     ['--set', 'mail.existingSecret=my-mail-secret',
      '--set', 'database.existingSecret=stepby-external'], True),
    ('多可信代理网段',
     ['--set', 'config.trustedProxies[0]=10.244.0.0/16', '--set', 'config.trustedProxies[1]=172.17.0.0/16',
      '--set', 'database.existingSecret=stepby-external'], True),
    # 反向用例：必须**渲染失败**（判据要能红，否则是虚锁）
    ('反例：S3 档缺凭据 Secret',
     ['--set', 'config.uploadBackend=s3', '--set', 'storageMode.s3.bucket=b',
      '--set', 'database.existingSecret=stepby-external'], False),
    ('反例：既不给了 database.url 也没有 existingSecret',
     [], False),
    ('反例：只设 webauthn.rpId 不设 origin',
     ['--set', 'webauthn.rpId=example.com', '--set', 'database.existingSecret=stepby-external'], False),
]


def render(extra):
    r = subprocess.run(HELM + ['template', 'stepby', '/chart'] + extra,
                       capture_output=True, text=True, encoding='utf-8', errors='replace',
                       env={**os.environ, 'MSYS_NO_PATHCONV': '1'}, timeout=300)
    return r


def run_matrix() -> int:
    fail = 0
    # b349：docker daemon 缺位 ⇒ 诚实 UNRUN（退出 2 + 写明需要的动作）——
    # 修复前 daemon 停掉时 render 全空 ⇒ 10 条判定行全变 "None=None" 形态，
    # 既骗过 run-gates 的 docker 逐行归因（env_absence 窄路要求失败行带标记），
    # 又把"环境没起来"伪装成"10 条判据全红"——正是 b89 立案的错误签名形态。
    probe = subprocess.run(HELM + ['template', 'stepby', '/chart'] + CASES[0][1],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', env={**os.environ, 'MSYS_NO_PATHCONV': '1'},
                           timeout=300)
    err = (probe.stderr or '')
    if probe.returncode != 0 and 'failed to connect to the docker API' in err:
        print('UNRUN：docker daemon 未运行（Docker Desktop 未启动）——helm 渲染判据需要容器')
        print('动作：启动 Docker Desktop 后重跑 `python scripts/run-gates.py --only helmmatrix`；'
              '自检腿 `helmmatrixsynth` 不依赖容器，可单独验证判据逻辑')
        return 2
    for name, extra, should_ok in CASES:
        r = render(extra)
        out = r.stdout or ''
        if should_ok:
            if r.returncode != 0:
                print('✘ [%s] 渲染失败：%s' % (name, (r.stderr or '')[:220]))
                fail += 1
                continue
            if '<no value>' in out:
                print('✘ [%s] 渲染结果含 <no value>（模板里有拼错的变量名）' % name)
                fail += 1
                continue
            try:
                docs = [d for d in yaml.safe_load_all(out) if d]
            except Exception as exc:
                print('✘ [%s] 渲染产物不是合法 YAML：%s' % (name, str(exc)[:150]))
                fail += 1
                continue
            kinds = sorted({d.get('kind', '?') for d in docs})
            print('✔ [%s] %d 个对象：%s' % (name, len(docs), ', '.join(kinds)))
        else:
            if r.returncode == 0:
                print('✘ [%s] 本应渲染失败却成功了（判据是虚锁）' % name)
                fail += 1
            else:
                msg = (r.stderr or '').strip().splitlines()
                print('✔ [%s] 如期失败：%s' % (name, (msg[-1] if msg else '')[:150]))

    # b294：外部 Secret 凭据指纹必须真的驱动 Pod 滚动——同一 values 只改
    # externalSecretsChecksum，checksum/external-secret 注解必须随之变化；留空则不出注解
    # （已有部署零行为变化）。这条锁钉住 integration point 不是"写了没接线"的假开关。
    def _external_secret_checksum(value):
        extra = ['--set', 'database.existingSecret=stepby-external']
        if value:
            extra += ['--set', 'externalSecretsChecksum=' + value]
        r = render(extra)
        if r.returncode != 0:
            return None
        docs = [d for d in yaml.safe_load_all(r.stdout or '') if d]
        dep = next((d for d in docs if d.get('kind') == 'Deployment'
                    and d.get('metadata', {}).get('name') == 'backend'), None)
        if dep is None:
            return None
        return dep['spec']['template']['metadata']['annotations'].get('checksum/external-secret')


    try:
        c1 = _external_secret_checksum('v1-content')
        c2 = _external_secret_checksum('v2-content')
        c_none = _external_secret_checksum('')
        if not c1 or not c2 or c1 == c2 or c_none is not None:
            print('✘ [外部 Secret 指纹] 内容变化必须驱动注解变化、留空必须无注解：'
                  'v1=%r v2=%r empty=%r' % (c1, c2, c_none))
            fail += 1
        else:
            print('✔ [外部 Secret 指纹] 内容变化驱动 checksum 变化、留空零行为变化')
    except Exception as exc:
        print('✘ [外部 Secret 指纹] 渲染/解析异常：%s' % str(exc)[:150])
        fail += 1

    # b315 D1：只给 mail.existingSecret（mail.password 留空）时，backend Deployment 必须
    # 仍有 MAIL_PASSWORD env，且 secretKeyRef.name 指向那个外部 Secret。旧模板把整块包在
    # `if .Values.mail.password` 里 ⇒ 这一路静默不注入、邮件认证失败且无从排查。
    def _mail_env_from_external_secret():
        r = render(['--set', 'mail.existingSecret=my-mail-secret',
                    '--set', 'database.existingSecret=stepby-external'])
        if r.returncode != 0:
            return None
        docs = [d for d in yaml.safe_load_all(r.stdout or '') if d]
        dep = next((d for d in docs if d.get('kind') == 'Deployment'
                    and d.get('metadata', {}).get('name') == 'backend'), None)
        if dep is None:
            return None
        for c in dep['spec']['template']['spec']['containers']:
            for e in c.get('env', []):
                if e.get('name') == 'MAIL_PASSWORD':
                    return (e.get('valueFrom', {}).get('secretKeyRef', {}) or {}).get('name')
        return None


    try:
        mail_secret = _mail_env_from_external_secret()
        if mail_secret != 'my-mail-secret':
            print('✘ [邮件外部 Secret] 只给 mail.existingSecret 时 MAIL_PASSWORD 必须注入并指向该 Secret：'
                  '实得 %r' % (mail_secret,))
            fail += 1
        else:
            print('✔ [邮件外部 Secret] 单独设置 existingSecret 仍注入 MAIL_PASSWORD')
    except Exception as exc:
        print('✘ [邮件外部 Secret] 渲染/解析异常：%s' % str(exc)[:150])
        fail += 1

    print('-' * 70)
    if fail:
        print('HELM_MATRIX FAIL：%d 条不符' % fail)
        sys.exit(1)
    print('HELM_MATRIX OK：%d 条形态 + 外部 Secret 指纹活性 + 邮件外部 Secret 注入全部符合预期' % len(CASES))
    sys.exit(0)



# ==================== b348：--selftest（不碰 docker/helm 的合成夹具） ====================
# 立案：本脚本是全仓门禁脚本里唯一"本体在册、自检缺失且无豁免登记"的孤例
#（b157 明文"自检与本体成对在册"）。本体依赖 docker+helm，环境缺位时只会 UNRUN；
# 自检验证的是**判据本身的形状与牙齿**：CASES 表形状、chart 路径真实存在、
# <no value> 探针与 YAML 解析的双向可证伪——这些不需要容器。
def selftest() -> int:
    problems: list[str] = []

    # ① CASES 表形状：三元组、第三格是 bool、args 是成对的 --set key=value（或其它 -- 参数）
    ok_cases = fail_cases = 0
    for name, extra, should_ok in CASES:
        if not (isinstance(name, str) and isinstance(extra, list) and isinstance(should_ok, bool)):
            problems.append(f"判据条目形状不合法: {name!r}")
            continue
        if should_ok:
            ok_cases += 1
        else:
            fail_cases += 1
        i = 0
        while i < len(extra):
            a = extra[i]
            if a == '--set':
                if i + 1 >= len(extra):
                    problems.append(f"[{name}] --set 缺 key=value 值对")
                    break
                kv = extra[i + 1]
                if not (isinstance(kv, str) and '=' in kv and not kv.startswith('--')):
                    problems.append(f"[{name}] --set 的值必须形如 key=value: {kv!r}")
                i += 2
            elif isinstance(a, str) and a.startswith('--'):
                i += 1  # 其它 helm flag（本表当前只用 --set，留扩展位）
            else:
                problems.append(f"[{name}] 非法 arg（必须是 -- 开头的 helm 参数）: {a!r}")
                break
    if ok_cases == 0 or fail_cases == 0:
        problems.append("CASES 表必须同时含正例与反例（反例 = 判据的牙齿，缺一即虚锁）")

    # ② chart 路径真实存在（路径漂移会让 docker 渲染的是旧副本或直接失败）
    if not os.path.isdir(CHART_HOST):
        problems.append(f"chart 目录不存在: {CHART_HOST}")
    else:
        for must in ('values.yaml', 'Chart.yaml'):
            if not os.path.isfile(os.path.join(CHART_HOST, must)):
                problems.append(f"chart 缺 {must}: {CHART_HOST}")
        if not os.path.isdir(os.path.join(CHART_HOST, 'templates')):
            problems.append(f"chart 缺 templates/: {CHART_HOST}")

    # ③ 判定逻辑双向（与主循环同一谓词）：干净产物解析为对象；<no value> 必须可探出
    clean = "kind: Deployment\nmetadata:\n  name: backend\n"
    try:
        docs = [d for d in yaml.safe_load_all(clean) if d]
        if not docs or docs[0].get('kind') != 'Deployment':
            problems.append("干净 YAML 夹具解析结果不含 Deployment ⇒ 判定逻辑不可信")
    except Exception as exc:
        problems.append(f"YAML 解析器不可用: {exc}")
    poisoned = "kind: ConfigMap\ndata:\n  a: <no value>\n"
    if '<no value>' not in poisoned:
        problems.append("<no value> 探针失效（拼错变量名的典型产物将漏检）")
    try:
        [d for d in yaml.safe_load_all(poisoned) if d]
    except Exception as exc:
        problems.append(f"含 <no value> 的 YAML 不应解析失败（判负靠显式探针而非解析）: {exc}")

    if problems:
        for p in problems:
            print(f"[SYNTH_FAIL] {p}")
        print(f"❌ helm_render_matrix selftest {len(problems)} 条不通过")
        return 1
    print(f"✅ selftest：CASES 形状 {len(CASES)} 条（正例 {ok_cases}/反例 {fail_cases}）+ "
          f"chart 路径存在 + 判定逻辑双向 全部通过")
    return 0


if __name__ == "__main__":
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    sys.exit(run_matrix())
