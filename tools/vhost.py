#!/usr/bin/env python3
"""给 cyber-probe 装一个「独立域名的站点」（而不是挂在别人站点的 /chicken/ 子路径下）。

和 nginx_patch.py / caddy_patch.py 的区别：
  · 那两个是**往已有站点里插 location**（路径模式，默认 /chicken/）
  · 这个是**自己写一个完整的 server / site 块**（域名模式，挂在 / 根路径）
    自己写的文件由安装器全权拥有：删文件即卸载，不用去改别人的配置。

用法:
  python3 vhost.py --proxy nginx --domain farm.example.com --webroot /var/www/cyber-probe \
                   --ws-port 28910 --hub-port 28080
  python3 vhost.py --proxy caddy --domain farm.example.com --webroot ... 
  python3 vhost.py --proxy nginx --remove --domain farm.example.com
  python3 vhost.py ... --no-reload        # 只写文件，不做 nginx -t / reload（自测用）

nginx：写 /etc/nginx/conf.d/cyber-probe-<slug>.conf（conf.d/*.conf 自动被 include）
       —— 证书要自己签：写完会打印 certbot 命令，不替你跑（ACME 失败率高，得看得见输出）。
Caddy：写 /etc/caddy/conf.d/cyber-probe-<slug>.caddy，并在 Caddyfile 末尾加一行顶层 import
       —— Caddy 会自己申请证书。
"""
import argparse
import base64
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import datetime

# 中文 Windows 控制台是 GBK：配置注释里有 ⚙ 等字符，打印时兜底（2026-11-30 复审）。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors='replace')
    except Exception:
        pass

# Windows/GitHub Actions: 由 ci.sh 导出 Git Bash 的绝对路径，避免 subprocess 命中 WSL 的 bash。
BASH = os.environ.get('CP_BASH') or 'bash'

NGINX_DIR = '/etc/nginx/conf.d'
CADDY_CONF = '/etc/caddy/Caddyfile'
CADDY_DIR = '/etc/caddy/conf.d'

# certbot --nginx 会往 server 块里追加这些行。重装/update 时如果直接用模板覆盖 vhost，
# 用户的 HTTPS 配置就全没了（2026-11-03 真机复现）。写文件前把旧文件里的
# TLS 行合并回新模板的 server 块末尾。
TLS_LINE = re.compile(
    r'^\s*(listen\s+(?:\[[^\]]+\]|[0-9A-Za-z.*_-]+)?:?443\b|ssl_certificate\b|ssl_certificate_key\b|include\s+/etc/letsencrypt/|'
    r'ssl_dhparam\b|ssl_protocols\b|ssl_ciphers\b|ssl_prefer_server_ciphers\b|'
    r'ssl_session_cache\b|ssl_session_timeout\b|ssl_session_tickets\b|ssl_stapling\b|'
    r'ssl_trusted_certificate\b|ssl_ecdh_curve\b|'
    r'add_header\s+Strict-Transport-Security\b)')


def run(cmd, check=True):
    p = subprocess.run([BASH, '-c', cmd], capture_output=True, text=True)
    out = (p.stdout or '').strip()
    err = (p.stderr or '').strip()
    if check and p.returncode != 0:
        print(err or out, file=sys.stderr)
        sys.exit(p.returncode)
    return p.returncode, out, err


def _nginx_path(p):
    """nginx 的 root/alias 按空白切词：含空格的路径必须加引号（安装器已提前拒绝，这里兜底）。"""
    s = str(p or '')
    return '"%s"' % s if any(ch.isspace() for ch in s) else s


def slug(domain):
    return re.sub(r'[^A-Za-z0-9.-]', '-', domain).strip('-')


def nginx_body(a):
    host = a.domain
    # 实时数据 WebSocket 的 exact location：哪吒与 Komari 的路径不同，按 --source 选。
    # 哪吒的 upgrader 会校验 Origin 与 Host 同源，Host 必须保留访客的域名和端口。
    if getattr(a, 'source', 'monitor') == 'nezha':
        ws_block = f"""    # 哪吒监控的实时状态流走 WebSocket /api/v1/ws/server（monitor/Komari 模式不用这段）。
    location = /api/v1/ws/server {{
        proxy_pass http://127.0.0.1:{a.hub_port}/api/v1/ws/server;
        proxy_http_version 1.1;
        proxy_set_header Upgrade    $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host              $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For   $remote_addr;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_buffering off;
        proxy_read_timeout 1h;
        proxy_send_timeout 1h;
    }}"""
    else:
        ws_block = f"""    # Komari 的实时数据走 WebSocket /api/clients（monitor 模式不用这段，但留着无害）。
    location = /api/clients {{
        proxy_pass http://127.0.0.1:{a.hub_port}/api/clients;
        proxy_http_version 1.1;
        proxy_set_header Upgrade    $http_upgrade;
        proxy_set_header Connection "upgrade";
        # Komari 的 WS 也校验 Origin 与 Host 同源：保留端口，别用 $host。
        proxy_set_header Host              $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For   $remote_addr;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_buffering off;
        proxy_read_timeout 1h;
        proxy_send_timeout 1h;
    }}"""
    return f"""# cyber-probe —— 「{host}」的独立站点（由安装器生成，勿手改）
# 静态站直接由 nginx 发，/api/ 与 /ws 反代到 hub 与联机服。
server {{
    listen 80;
    listen [::]:80;
    server_name {host};

    root {_nginx_path(a.webroot)};
    index index.html;
    charset utf-8;

{ws_block}

    # 探针数据（同源，避免 CORS）：/api/xxx → hub 的 /api/xxx
    location ^~ /api/ {{
        proxy_pass http://127.0.0.1:{a.hub_port}/api/;
        proxy_http_version 1.1;
        proxy_set_header Host              $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For   $remote_addr;
        proxy_set_header X-Real-IP         $remote_addr;
        add_header Cache-Control "no-store" always;
    }}

    # 内置后台（hub 的 /admin）：前台首页那枚 ⚙ 入口指的就是这里。
    # 不想让公网点进后台，就在这个块里加来源白名单（allow ...; deny all;）。
    location ^~ /admin {{
        proxy_pass http://127.0.0.1:{a.hub_port};
        proxy_http_version 1.1;
        proxy_set_header Host              $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For   $remote_addr;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_buffering off;
        proxy_read_timeout 1h;
        proxy_send_timeout 1h;
    }}

    # 联机游戏服（WebSocket）
    location = /ws {{
        proxy_pass http://127.0.0.1:{a.ws_port};
        proxy_http_version 1.1;
        proxy_set_header Upgrade    $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host              $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For   $remote_addr;
        proxy_set_header X-Real-IP         $remote_addr;
        # 访客鸡的国旗 = 访客 IP 所在地（Cloudflare 橙云时会带这个头）
        proxy_set_header CF-IPCountry      $http_cf_ipcountry;
        proxy_buffering off;
        proxy_read_timeout 1h;
        proxy_send_timeout 1h;
    }}

    # 版本化 JS / 模型：长缓存；index.html 与其余静态仍 no-cache。
    location ^~ /js/ {{
        root {_nginx_path(a.webroot)};
        add_header Cache-Control "public, max-age=31536000, immutable" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "no-referrer" always;
        add_header X-Frame-Options "DENY" always;
        add_header Content-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" always;
        gzip on;
        gzip_types application/javascript text/css application/json image/svg+xml;
        gzip_min_length 1024;
        gzip_vary on;
    }}

    location ^~ /vendor/ {{
        root {_nginx_path(a.webroot)};
        add_header Cache-Control "public, max-age=31536000, immutable" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "no-referrer" always;
        add_header X-Frame-Options "DENY" always;
        add_header Content-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" always;
        gzip on;
        gzip_types application/javascript text/css application/json image/svg+xml;
        gzip_min_length 1024;
        gzip_vary on;
    }}

    # 静态资源：带版本号查不到就回 index（单页，没有路由，404 也无所谓）
    location / {{
        try_files $uri $uri/ =404;
        add_header Cache-Control "no-cache" always;
        # 安全响应头：农场与监控后台同源，XSS 的影响会被放大。
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "no-referrer" always;
        add_header X-Frame-Options "DENY" always;
        add_header Content-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" always;
        gzip on;
        gzip_types application/javascript text/css application/json image/svg+xml;
        gzip_min_length 1024;
        gzip_vary on;
    }}
}}
"""


def caddy_body(a):
    host = a.domain
    # ⚠ /api 不能 strip：hub 自己就伺服在 /api/xxx 下（nginx 分支与 mock 都是直接透传整条路径）。
    #   以前这里写了 `uri strip_prefix /api`，GET /api/nodes 到 hub 变成 GET /nodes → 面板接口全 404。
    return f"""# cyber-probe —— 「{host}」的独立站点（由安装器生成，勿手改）
{host} {{
\thandle /api/* {{
\t\treverse_proxy 127.0.0.1:{a.hub_port}
\t}}
\thandle /admin* {{
\t\treverse_proxy 127.0.0.1:{a.hub_port}
\t}}
\thandle /ws {{
\t\treverse_proxy 127.0.0.1:{a.ws_port} {{
\t\t\t# Caddy 默认原样透传入站头（只对 X-Forwarded-* 防伪）：不覆盖 X-Real-IP 的话，
\t\t\t# 访客自带一个 X-Real-IP 就能绕过游戏服的每 IP 并发上限
\t\t\theader_up X-Real-IP {{remote_host}}
\t\t}}
\t}}
\thandle /js/* {{
\t\troot * {a.webroot}
\t\tfile_server
\t\theader {{
\t\t\tCache-Control "public, max-age=31536000, immutable"
\t\t\tX-Content-Type-Options "nosniff"
\t\t\tReferrer-Policy "no-referrer"
\t\t\tX-Frame-Options "DENY"
\t\t\tContent-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
\t\t}}
\t\tencode zstd gzip
\t}}
\thandle /vendor/* {{
\t\troot * {a.webroot}
\t\tfile_server
\t\theader {{
\t\t\tCache-Control "public, max-age=31536000, immutable"
\t\t\tX-Content-Type-Options "nosniff"
\t\t\tReferrer-Policy "no-referrer"
\t\t\tX-Frame-Options "DENY"
\t\t\tContent-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
\t\t}}
\t\tencode zstd gzip
\t}}
\thandle {{
\t\troot * {a.webroot}
\t\tfile_server
\t\theader {{
\t\t\tCache-Control "no-cache"
\t\t\tX-Content-Type-Options "nosniff"
\t\t\tReferrer-Policy "no-referrer"
\t\t\tX-Frame-Options "DENY"
\t\t\tContent-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
\t\t}}
\t\tencode zstd gzip
\t}}
}}
"""


def atomic_write(path, text):
    """同目录临时文件 + os.replace：崩溃/磁盘满不会留下半截配置。newline='' 不翻译换行。"""
    tmp = path + '.tmp-cyberprobe'
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument('--proxy', choices=['nginx', 'caddy'], required=True)
    ap.add_argument('--domain', required=True)
    ap.add_argument('--webroot', default='/var/www/cyber-probe')
    ap.add_argument('--ws-port', default='28910')
    ap.add_argument('--hub-port', default='28080')
    ap.add_argument('--source', choices=['monitor', 'komari', 'nezha'], default='monitor',
                    help='数据源（决定 /api 下哪个 WebSocket 需要单独透传 Upgrade；默认 monitor）')
    ap.add_argument('--conf', default='')          # nginx: conf.d 目录；caddy: Caddyfile
    ap.add_argument('--remove', action='store_true')
    ap.add_argument('--no-reload', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()

    if not re.fullmatch(r'[A-Za-z0-9.-]+', a.domain) or '..' in a.domain:
        print(f'✗ 域名不合法：{a.domain!r}', file=sys.stderr)
        return 2
    # 端口/目录会原样进 vhost 模板：直接调用本工具（root）时也挡住指令注入。
    for _label, _v in (('--ws-port', a.ws_port), ('--hub-port', a.hub_port)):
        if not re.fullmatch(r'\d{1,5}', str(_v)) or not (1 <= int(_v) <= 65535):
            print(f'✗ {_label} 只接受 1-65535 的整数（现在：{_v!r}）', file=sys.stderr)
            return 2
    if not re.fullmatch(r'(?:[A-Za-z]:)?[\\/][^\s;{}#"\']*', str(a.webroot)) or '..' in str(a.webroot):
        print(f'✗ --webroot 不合法（现在：{a.webroot!r}）', file=sys.stderr)
        return 2
    tag = f'cyber-probe-{slug(a.domain)}'

    if a.proxy == 'nginx':
        d = a.conf or NGINX_DIR
        path = os.path.join(d, tag + '.conf')
        body = nginx_body(a)
        # 机器上已经没有 nginx 时（卸载残留 vhost）没法自检，但不能因此拒绝摘文件；
        # 安装场景仍保留校验命令，让它明确失败（安装器也会在 check_proxy_conf 提前挡住）。
        if shutil.which('nginx'):
            validate = 'nginx -t'
        elif a.remove:
            validate = ''
            print('WARN  找不到 nginx 命令，跳过配置校验（文件仍会摘）', file=sys.stderr)
        else:
            validate = 'nginx -t'
        reload_cmd = 'systemctl is-active --quiet nginx && systemctl reload nginx || echo "（nginx 没在跑，配置已写好，下次启动生效）"'
    else:
        # --conf 的语义按帮助来：Caddy 这边给的是 **Caddyfile 路径**（不是目录）。
        # 兼容旧用法：给一个已存在的目录时仍当目录（片段写进去，顶层 Caddyfile 用默认）。
        caddy_conf = CADDY_CONF
        if a.conf and not os.path.isdir(a.conf):
            caddy_conf = a.conf
        d = os.path.dirname(caddy_conf) if a.conf and not os.path.isdir(a.conf) else (a.conf or CADDY_DIR)
        path = os.path.join(d, tag + '.caddy')
        body = caddy_body(a)
        if shutil.which('caddy'):
            validate = 'caddy validate --config ' + shlex.quote(caddy_conf)
        elif a.remove:
            validate = ''
            print('WARN  找不到 caddy 命令，跳过配置校验（文件仍会摘）', file=sys.stderr)
        else:
            # 安装时没有 caddy 必须明确失败（不能静默写一份没校验的 vhost）
            validate = 'caddy validate --config ' + shlex.quote(caddy_conf)
        # 手工 `caddy run` 没有 systemd 时用 caddy reload，否则装完只落盘不生效
        reload_cmd = ('(systemctl is-active --quiet caddy && systemctl reload caddy) || '
                      '{ caddy reload --config %s --adapter caddyfile --force; } || '
                      'echo "（caddy 没在跑，配置已写好，下次启动生效）"' % shlex.quote(caddy_conf))

    print(f'· 目标文件 {path}')
    if a.dry_run:
        print(body)
        print('（--dry-run：没有落盘）')
        return 0

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')

    if a.remove:
        removed, tmp_moved, caddy_bak = [], None, None
        if os.path.exists(path):
            # 先挪到 .rm-<stamp>：校验不过就挪回来。以前是直接 unlink —— 卸载把配置改坏了
            # 连站点文件都没了（2026-11-03 修）。
            tmp_moved = path + '.rm-' + stamp
            os.replace(path, tmp_moved)
            removed.append(path)
        if a.proxy == 'caddy' and os.path.exists(caddy_conf):
            with open(caddy_conf, encoding='utf-8', newline='') as f:
                src = f.read()
            line = 'import ' + path
            marker = f'# cyber-probe 独立站点（{a.domain}）'
            # 行尾带 `# 注释` 也要认（用户手工加过注释时，只认整行会让 import 残留）
            def is_import(ln):
                return ln.strip().split('#', 1)[0].strip() == line

            if any(is_import(ln) for ln in src.splitlines()):
                caddy_bak = caddy_conf + '.bak-' + stamp + '-rm'     # 卸载前先备份 Caddyfile
                shutil.copy2(caddy_conf, caddy_bak)
                # 逐行摘：import 行（允许前导空白）+ 紧贴其上的本站标记行，再吃掉
                # 加 import 时补的那一个空行。以前只 replace import 行，把
                # `# cyber-probe 独立站点（域名）` 和空行永久留在用户 Caddyfile 里。
                out_lines, i = [], 0
                lines = src.splitlines(keepends=True)
                while i < len(lines):
                    ln = lines[i]
                    if is_import(ln):
                        if out_lines and out_lines[-1].strip() == marker:
                            out_lines.pop()
                            if out_lines and out_lines[-1].strip() == '':
                                out_lines.pop()
                        i += 1
                        continue
                    out_lines.append(ln)
                    i += 1
                src = ''.join(out_lines)
                atomic_write(caddy_conf, src)
                removed.append(caddy_conf + ' 的 import 行')
        if not removed:
            print('SKIP  没有找到这个域名的站点文件（可能本来就没装）')
            return 0
        print('REMOVED  ' + '；'.join(removed))
        if not a.no_reload:
            code, out, err = run(validate, check=False)
            if code != 0:
                # 卸载同样要回滚：绝不把别人的 web 服务留在坏配置上
                if caddy_bak:
                    shutil.copy2(caddy_bak, caddy_conf)
                if tmp_moved:
                    os.replace(tmp_moved, path)
                print((out + '\n' + err).strip(), file=sys.stderr)
                print('✗ 配置校验没过 → 已取消卸载并回滚', file=sys.stderr)
                return 4
            run(reload_cmd, check=False)
        if tmp_moved:
            os.unlink(tmp_moved)
        for f in os.listdir(d) if os.path.isdir(d) else []:      # 校验通过后才清自己留的备份
            if f.startswith(tag + '.') and '.bak-' in f:
                os.unlink(os.path.join(d, f))
        print('已移除（TLS 证书不删，需要的话自己 certbot delete）')
        return 0

    os.makedirs(d, exist_ok=True)
    bak = None
    if os.path.exists(path):
        bak = path + '.bak-' + stamp
        shutil.copy2(path, bak)

    # 保留旧 vhost 里的 TLS 行（certbot --nginx 加的 listen 443 / ssl_*）。
    # 只对 nginx 做：Caddy 自己管证书；也不动我们的模板行（模板里本来没有这些）。
    if a.proxy == 'nginx' and os.path.exists(path):
        try:
            old = open(path, encoding='utf-8').read()
        except OSError:
            old = ''
        tls, seen = [], set()
        for ln in old.splitlines():
            if TLS_LINE.match(ln) and ln.strip() not in seen:
                seen.add(ln.strip())
                tls.append(ln)
        if tls:
            cut = body.rstrip().rfind('}')
            if cut > 0:
                # certbot --nginx 通常还会另建一个 80 端口 server 块做 HTTP→HTTPS 跳转。
                # 我们整文件重写会把它丢掉；只要旧文件里仍有 443，就在主 server 块里补一条
                # 等价的 scheme 跳转（否则重装后 HTTP 不再跳 HTTPS，HSTS 也形同虚设）。
                redirect = ''
                if any(re.match(r'\s*listen\s+.*\b443\b', ln) for ln in tls):
                    redirect = '    if ($scheme != "https") { return 301 https://$host$request_uri; }\n'
                body = body[:cut] + '\n'.join(tls) + '\n' + redirect + body[cut:]
                print(f'  保留原 vhost 里的 {len(tls)} 行 TLS 配置（listen 443 / ssl_*）')
                if redirect:
                    print('  旧 vhost 有 443：补回 HTTP→HTTPS 跳转')

    atomic_write(path, body)
    print('  写好站点文件')

    # Caddy 的 import 行改的是**另一份文件**（Caddyfile）：校验失败时必须连它一起回滚，
    # 否则会留下「import 指向已被删掉的片段」—— caddy 下次启动/重载直接失败，而工具还报
    # 「已回滚」。caddy_patch.py 的 add 路径一直是连 Caddyfile 一起恢复的（2026-11-03 复审修）。
    sbak = None
    if a.proxy == 'caddy' and os.path.exists(caddy_conf):
        with open(caddy_conf, encoding='utf-8', newline='') as f:
            src = f.read()
        line = 'import ' + path
        # 逐行判断：注释掉的 `# import ...` 不能让重装误以为已经加过（caddy_patch 同款）
        def has_import(text):
            return any(ln.strip().split('#', 1)[0].strip() == line for ln in text.splitlines())

        if not has_import(src):
            if not src.endswith('\n'):
                src += '\n'
            src += f'\n# cyber-probe 独立站点（{a.domain}）\n{line}\n'
            sbak = caddy_conf + '.bak-' + stamp
            shutil.copy2(caddy_conf, sbak)
            atomic_write(caddy_conf, src)
            print(f'  Caddyfile 加了一行顶层 import（备份 {sbak}）')
        else:
            print('  Caddyfile 已有 import 行（幂等）')

    if a.no_reload:
        print('（--no-reload：没有做语法检查，也没 reload）')
        return 0
    code, out, err = run(validate, check=False)
    print((out + '\n' + err).strip())
    if code != 0:
        # 校验失败 → 回滚，绝不把别人的 web 服务留在坏配置上
        if sbak and os.path.exists(sbak):
            shutil.copy2(sbak, caddy_conf)      # 先摘掉刚加进 Caddyfile 的 import 行
        if bak and os.path.exists(bak):
            shutil.copy2(bak, path)
        else:
            os.unlink(path)
        print('✗ 配置校验没过 → 已回滚', file=sys.stderr)
        return 4
    run(reload_cmd, check=False)
    print('  配置已生效')
    if a.proxy == 'nginx':
        print('\n下一步（给这个域名签证书，二选一）：')
        print(f'  certbot --nginx -d {a.domain}          # 已有 certbot')
        print(f'  # 或者在 Cloudflare 开橙云，源站用 CF 的 15 年证书')
    return 0


if __name__ == '__main__':
    sys.exit(main())
