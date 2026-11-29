#!/usr/bin/env python3
"""给部署到服务器上的 cyber-probe 静态文件做「版本号后缀」处理（cache busting）。

背景：这个站挂在 Cloudflare 橙云后面，CF 的 Browser Cache TTL 默认 4 小时，
会把 nginx 的 `Cache-Control: no-cache` 改写成 `max-age=14400` —— 于是用户浏览器
（和 CF 边缘）会拿着**旧版 JS** 跑半天，表现为「我改的界面没生效」「看不见的鸡在打我」。
没有 CF token 改不了那个设置，所以改用 URL 版本号：index.html 里的入口、
以及每个 js 模块内部相对 import 的路径都带上 ?v=<stamp>，
CF 边缘没见过这个 URL → 一定回源，浏览器也一定拿新文件。

在服务器上跑（幂等：每次都先把旧的 ?v= 去掉再加新的）：
    python3 cachebust.py /var/www/cyber-probe <stamp>
"""
import json
import os
import re
import sys

# 中文 Windows 控制台是 GBK：输出里有中文文件名，兜底避免日志编码失败。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors='replace')
    except Exception:
        pass

ROOT = sys.argv[1] if len(sys.argv) > 1 else '/var/www/cyber-probe'
STAMP = sys.argv[2] if len(sys.argv) > 2 else '1'

# 已经带过的版本号先摘掉，避免 ?v=1?v=2 这种堆积
STRIP = re.compile(r'(\S+?\.(?:js|css|svg|png))\?v=[\w.-]+')

# index.html：src="js/main.js" / href="style.css" / href="./favicon.svg"、"./apple-touch-icon.png"
# （站点图标在 CF 后面同样会被改写成 max-age=14400 —— 它们是稳定文件名，不打版本号就最久 4 小时看不到更新）
HTML_URL = re.compile(r'((?:src|href)="(?:\./)?[\w./-]+\.(?:js|css|svg|png))(")')
# importmap 里的 exact URL（three）也要版本号：three.module.js 是稳定文件名，CF 会缓存 4 小时。
# `three/addons/` 是前缀映射，不能简单加 ?v=；只处理以 .js 结尾的 exact 映射。
IMPORTMAP = re.compile(r'(<script\s+type="importmap"[^>]*>)(.*?)(</script>)', re.S)


def bump_importmap(text: str) -> str:
    def repl(m):
        try:
            data = json.loads(m.group(2))
        except Exception:
            return m.group(0)
        imports = data.get('imports') if isinstance(data, dict) else None
        if not isinstance(imports, dict):
            return m.group(0)
        for k, v in list(imports.items()):
            if isinstance(v, str) and v.startswith('./') and re.search(r'\.js$', v):
                imports[k] = STRIP.sub(r'\1', v) + f'?v={STAMP}'
        return m.group(1) + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + m.group(3)
    return IMPORTMAP.sub(repl, text)


def bump_html(text: str) -> str:
    text = STRIP.sub(r'\1', text)
    text = HTML_URL.sub(lambda m: f'{m.group(1)}?v={STAMP}{m.group(2)}', text)
    return bump_importmap(text)


# js 模块：from './npc.js' / from "./interp.js"
JS_IMPORT = re.compile(r"""(from\s+['"])(\.{1,2}/[\w./-]+\.js)(['"])""")
# 副作用 import：import './util.js';（没有 from，缓存戳漏掉它 = 老模块再吃 4 小时缓存）
# ⚠ 用 re.M + `^[ \t]*` 覆盖「文件第一行的裸 import」：原来的 `(^|\n\s*import…)` 里，
#   `^` 分支要求 `./x.js` 紧贴第 0 字节（首行是 `import` 的 i，永远不成立），而 `\n` 分支
#   又要求前面有换行 → 首行的裸 import 永远不加戳，等于给最该防的那个文件漏了版本号
#   （2026-11-20 复审 #3；当前 js/ 全是 from-import 所以还没出事）。
JS_BARE = re.compile(r"""(?m)^([ \t]*import\s+['"])(\.{1,2}/[\w./-]+\.js)(['"])""")
JS_DYNAMIC = re.compile(r"""(import\(\s*['"])(\.{1,2}/[\w./-]+\.js)(['"]\s*\))""")


def bump_js(text: str) -> str:
    text = STRIP.sub(r'\1', text)
    text = JS_IMPORT.sub(lambda m: f'{m.group(1)}{m.group(2)}?v={STAMP}{m.group(3)}', text)
    text = JS_BARE.sub(lambda m: f'{m.group(1)}{m.group(2)}?v={STAMP}{m.group(3)}', text)
    return JS_DYNAMIC.sub(lambda m: f'{m.group(1)}{m.group(2)}?v={STAMP}{m.group(3)}', text)


changed = []
for dirpath, _dirs, files in os.walk(ROOT):
    for fn in files:
        p = os.path.join(dirpath, fn)
        if fn.endswith('.html'):
            fn_bump = bump_html
        elif fn.endswith('.js'):
            fn_bump = bump_js
        else:
            continue
        try:
            src = open(p, encoding='utf-8').read()
        except (UnicodeDecodeError, OSError):
            continue          # 二进制/第三方大文件（vendor/three.module.js 是单文件，无 import 无需处理）
        out = fn_bump(src)
        if out != src:
            open(p, 'w', encoding='utf-8', newline='\n').write(out)
            changed.append(os.path.relpath(p, ROOT))

print(f'cachebust: {len(changed)} 个文件打上 v={STAMP}')
for c in sorted(changed):
    print('  ', c)
