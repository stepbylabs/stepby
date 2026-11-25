#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 RUN-RECIPE §(4) 的手法实测 Helm 变体的 nginx 配置：渲染 ConfigMap → nginx -t → 头字段对比。

为什么必须实测而不只看 YAML 合法：configmap-nginx.yaml 的正体是**一段 nginx 配置**，
YAML 只保证它能被装载进 ConfigMap，语法错要到 nginx 启动才炸。而 RUN-RECIPE 记录的
教训正是"两处规则漂移"（nginx.conf 已去重成单条 Cache-Control，Helm 变体却还是两条头、
且整块缺失 SW 禁缓存）。这里把两条判据都钉住：
  ① `nginx -t` 必须通过；
  ② Helm 变体渲染后与 stepby-vue/nginx.conf **逐行等价**（仅允许上游那两字符的差异）。
"""
import io
import os
import re
import subprocess
import sys
import tempfile

from _deps import require_yaml

yaml = require_yaml("helm_nginx_conf_render_check")

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
# b337：stderr 同口径（FATAL 走 stderr，父进程按 UTF-8 捕获时 GBK 字节会毁掉整段输出）
sys.stderr.reconfigure(encoding='utf-8', errors='replace')
# 输入一律取**本仓**（恢复树 C:\stepby-restore 已成为过期副本，读它等于给工作树发假绿）；
# 渲染产物写系统临时目录，不在仓库里留未跟踪文件。
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHART = os.path.join(REPO, 'deploy', 'helm', 'stepby').replace('\\', '/')
NGINX_CONF = os.path.join(REPO, 'stepby-vue', 'nginx.conf')
AXUM_ROUTER = os.path.join(REPO, 'stepby-axum', 'src', 'router', 'mod.rs')
OUT = os.path.join(tempfile.gettempdir(), 'stepby-rendered-default.conf')
os.makedirs(os.path.dirname(OUT), exist_ok=True)


def expected_body_limit_mb() -> int:
    """从后端 DEFAULT_BODY_LIMIT_BYTES 解析 nginx 应有的人体上值（MiB）。

    单一事实源：nginx 的 client_max_body_size 必须等于后端 body limit，否则
    "后端允许 10m / 反代默认 1m"的错配会把上传挡在 nginx（413）。硬编码 10 会
    在后端调整时漂移，故从源码解析表达式 `N * 1024 * 1024`。
    """
    text = io.open(AXUM_ROUTER, encoding='utf-8').read()
    m = re.search(r'DEFAULT_BODY_LIMIT_BYTES\s*:\s*usize\s*=\s*(\d+)\s*\*\s*1024\s*\*\s*1024', text)
    if not m:
        raise SystemExit('无法从 router/mod.rs 解析 DEFAULT_BODY_LIMIT_BYTES —— 判据拒绝在看不到事实源时放行')
    return int(m.group(1))


def check_body_limit(conf: str, label: str, expected_mb: int) -> str | None:
    """检查配置里 /prod-api/ 块的 client_max_body_size 是否等于期望值。

    返回 None 表示通过，否则返回错误说明。只在该 location 块内找指令——
    server 级全局设一个更大的值虽能放行上传，但会放宽所有静态/健康检查路径，
    与后端"只有 API 路由吃 10m"的口径不一致，故必须落在反代 API 块内。
    """
    block = re.search(r'location\s+/prod-api/\s*\{([^}]*)\}', conf, re.S)
    if not block:
        return f'{label}: 找不到 location /prod-api/ 块'
    hit = re.search(r'client_max_body_size\s+(\d+)\s*([mk])?', block.group(1), re.I)
    if not hit:
        return f'{label}: /prod-api/ 块缺 client_max_body_size（nginx 默认 1m 会挡掉上传，413）'
    value = int(hit.group(1))
    unit = (hit.group(2) or '').lower()
    actual_mb = value if unit == 'm' else (value / 1024 if unit == 'k' else value / (1024 * 1024))
    if actual_mb != expected_mb:
        return (
            f'{label}: /prod-api/ 的 client_max_body_size={hit.group(0).strip()} '
            f'≠ 后端 body limit {expected_mb}m'
        )
    return None


# ── selftest：只用仓内文本做正/反/对照三向，不依赖 docker（无 helm/nginx 镜像也能验刀口）──
if '--selftest' in sys.argv:
    expected = expected_body_limit_mb()
    good = 'location /prod-api/ {\n  proxy_pass http://backend;\n  client_max_body_size %dm;\n}\n' % expected
    missing = 'location /prod-api/ {\n  proxy_pass http://backend;\n}\n'
    wrong = 'location /prod-api/ {\n  client_max_body_size 1m;\n}\n'
    # 等价单位写法：10240k == 10m，不得误报
    wrong_unit = 'location /prod-api/ {\n  client_max_body_size %dk;\n}\n' % (expected * 1024)
    check = lambda conf: check_body_limit(conf, 'selftest', expected)
    errs = []
    if check(good) is not None:
        errs.append('合法配置（值与后端同）被误报')
    if check(missing) is None:
        errs.append('缺 client_max_body_size 没被抓（nginx 默认 1m 挡上传）')
    if check(wrong) is None:
        errs.append('值与后端不符（1m）没被抓')
    if check(wrong_unit) is not None:
        errs.append('等价的 k 单位写法被误报')
    # 真树两份配置必须都过（这才是本门禁要守的实体）
    for label, path in [('nginx.conf', NGINX_CONF), ('helm configmap', os.path.join(
            REPO, 'deploy', 'helm', 'stepby', 'templates', 'configmap-nginx.yaml'))]:
        err = check_body_limit(io.open(path, encoding='utf-8').read(), label, expected)
        if err:
            errs.append(err)
    if errs:
        print('✘ SELFTEST 失败：\n  ' + '\n  '.join(errs))
        sys.exit(1)
    print('SELFTEST_OK：client_max_body_size 判据正/反/对照三向 + 真树两份配置（后端 body limit=%dm）' % expected)
    sys.exit(0)


r = subprocess.run(['docker', 'run', '--rm', '-v', CHART + ':/chart', 'alpine/helm:3.14.4',
                    'template', 'stepby', '/chart', '--set', 'database.existingSecret=x'],
                   capture_output=True, text=True, encoding='utf-8', errors='replace',
                   env={**os.environ, 'MSYS_NO_PATHCONV': '1'}, timeout=300)
if r.returncode != 0:
    raise SystemExit('helm template 失败：' + (r.stderr or '')[:300])

# 用 YAML 自己的多文档解析，别拿正则切 `---`：nginx 配置的注释行 `# ---- 压缩 ----` 末尾
# 就是三个连字符 + 换行，`---` 的正则切分会在配置**中间**把文档剁断（首轮实测就因此
# 拿到半份 default.conf 还以为成功了）。
docs = []
for obj in yaml.safe_load_all(r.stdout):
    if isinstance(obj, dict):
        docs.append(obj)

cm = None
for d in docs:
    if d.get('kind') == 'ConfigMap' and isinstance(d.get('data'), dict) and 'default.conf' in d['data']:
        cm = d
        break
if cm is None:
    raise SystemExit('渲染结果里没有带 default.conf 的 ConfigMap（configmap-nginx.yaml 没产出？）')

rendered = cm['data']['default.conf'].replace('\r\n', '\n').rstrip() + '\n'
if 'try_files $uri $uri/ /index.html' not in rendered or 'Service-Worker-Allowed' not in rendered:
    print('✘ 渲染出的 default.conf 不完整（SPA fallback 或 SW 禁缓存块丢失）')
    sys.exit(1)

# b276：body limit 正向断言。原判据只比"源 vs 渲染"一致性——两份都缺
# client_max_body_size 时也判一致（假绿：nginx 默认 1m 挡掉后端允许的 10m 上传）。
# 这里要求 /prod-api/ 块必须有、且值等于后端 DEFAULT_BODY_LIMIT_BYTES。
expected_mb = expected_body_limit_mb()
src_for_limit = io.open(NGINX_CONF, encoding='utf-8').read()
limit_errs = [
    check_body_limit(src_for_limit, 'stepby-vue/nginx.conf', expected_mb),
    check_body_limit(rendered, 'Helm 渲染的 default.conf', expected_mb),
]
limit_errs = [e for e in limit_errs if e]
if limit_errs:
    print('✘ client_max_body_size 判据（上传边界）失败：')
    for e in limit_errs:
        print('   ' + e)
    sys.exit(1)

# b318 SEC-01：安全头正向断言。源/渲染"逐行一致"在两份都缺安全头时照样判一致（假绿）——
# 必须显式要求 nginx 接管的 SPA shell 路径带齐这些头。后端 axum 的 security_headers
# 中间件只覆盖 /prod-api/ 代理流量，nginx 直出的 index.html / 静态资源 / 错误页此前零头。
# 取 X-Frame-Options / HSTS / X-Content-Type-Options 三类代表（与后端 middleware 的值
# 同口径；刻意不在此处加 CSP——SPA shell 的内联脚本/样式需逐页验证，属另案），缺任一即红。
SECURITY_HEADERS = ('x-frame-options', 'strict-transport-security', 'x-content-type-options')
for label, text in [('stepby-vue/nginx.conf', src_for_limit), ('Helm 渲染的 default.conf', rendered)]:
    for header in SECURITY_HEADERS:
        if not re.search(r'add_header\s+' + re.escape(header) + r'\s+', text, re.I):
            print(f'✘ {label} 缺安全头 {header}（nginx 直出的 SPA/错误页无防护）')
            sys.exit(1)
print('✔ 判据③：两份 nginx 的 /prod-api/ client_max_body_size = 后端 body limit（%dm）' % expected_mb)

# 比对口径：**只比 nginx 指令行**（去掉注释与空行、去空白）。
# 整文件逐字节比对是错的：模板里那句"上游域名改为 {{ include ... }}"的注释渲染后必然变成
# `backend`，那是合法差异，不是漂移。真正要钉住的是指令集合一致（含 SW 禁缓存块、.map deny、
# 单条 Cache-Control 这些历史上漂移过的点）。
def directives(text: str) -> list[str]:
    out = []
    for ln in text.split('\n'):
        s = ln.strip()
        if not s or s.startswith('#'):
            continue
        out.append(re.sub(r"\s+", ' ', s))
    return out


src = io.open(NGINX_CONF, encoding='utf-8', newline='').read().replace('\r\n', '\n')
a, b = directives(src), directives(rendered)
if a != b:
    import difflib
    diff = [d for d in difflib.unified_diff(a, b, 'nginx.conf 指令', 'Helm 渲染指令', lineterm='')]
    print('✘ Helm 变体与 stepby-vue/nginx.conf 的指令集不一致（%d 行差异）：' % len(diff))
    for d in diff[:30]:
        print('   ' + d)
    sys.exit(1)
print('✔ 判据②：两边 nginx 指令集逐条一致（%d 条指令；注释与上游变量解算差异不计）' % len(a))

io.open(OUT, 'w', encoding='utf-8', newline='\n').write(rendered)
print('   渲染产物：%s (%dB)' % (OUT, len(rendered.encode('utf-8'))))

t = subprocess.run(['docker', 'run', '--rm', '--add-host', 'backend:127.0.0.1', '-v',
                    OUT.replace('\\', '/') + ':/etc/nginx/conf.d/default.conf:ro',
                    'nginx:1.27-alpine', 'nginx', '-t'],
                   capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)
tail = (t.stderr or t.stdout or '').strip().splitlines()
if t.returncode != 0:
    print('✘ 判据①：nginx -t 失败')
    for ln in tail[-8:]:
        print('   ' + ln)
    sys.exit(1)
print('✔ 判据①：nginx -t 通过 —— ' + ' / '.join(tail[-2:]))
