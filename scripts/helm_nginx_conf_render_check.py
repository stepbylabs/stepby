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
# 输入一律取**本仓**（恢复树 C:\stepby-restore 已成为过期副本，读它等于给工作树发假绿）；
# 渲染产物写系统临时目录，不在仓库里留未跟踪文件。
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHART = os.path.join(REPO, 'deploy', 'helm', 'stepby').replace('\\', '/')
NGINX_CONF = os.path.join(REPO, 'stepby-vue', 'nginx.conf')
OUT = os.path.join(tempfile.gettempdir(), 'stepby-rendered-default.conf')
os.makedirs(os.path.dirname(OUT), exist_ok=True)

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
