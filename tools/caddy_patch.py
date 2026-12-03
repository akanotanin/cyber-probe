#!/usr/bin/env python3
"""给 Caddy 站点块加/删 cyber-probe 的反代与静态块（幂等；改前自动备份）。

做法：把三块写进一个独立片段文件（默认 /etc/caddy/conf.d/cyber-probe.caddy），
再在站点块的大括号里插一行 `import <片段路径>` —— 卸载时删片段 + 删那一行，其余配置不碰。

片段里：
   /chicken/api/*  → 剥掉 /chicken 前缀后反代 hub（同源，hub 没有 CORS 头，只能这么接）
   /chicken/ws     → 反代联机游戏服（Caddy 的 reverse_proxy 自带 WebSocket 升级）
   /chicken/*      → 静态站（handle_path 会剥掉 /chicken 前缀）
   /chicken        → 301 到 /chicken/

用法:
  python tools/caddy_patch.py --local --conf /etc/caddy/Caddyfile
                                                       # 在本机直接改文件（一键包 install/uninstall 用）
  python tools/caddy_patch.py <ssh别名> --conf /etc/caddy/Caddyfile
                                                       # 从开发机 ssh 过去改（别名用你 ssh config 里的名字）
  python tools/caddy_patch.py <ssh别名> --remove       # 摘掉片段与 import 行（卸载用）
  python tools/caddy_patch.py --no-reload              # 只改文件、不 caddy validate / reload（自测用）
  python tools/caddy_patch.py --local --domain hub.example.com \
      --ws-port 28910 --hub-port 28080 --webroot /var/www/cyber-probe
"""
import base64
import os
import re
import shlex
import shutil
import subprocess
import sys

# 中文 Windows 的控制台是 GBK：脚本会 print 远端/子进程的 UTF-8 输出，
# 不兜底会 UnicodeEncodeError（2026-11-30 复审）。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors='replace')
    except Exception:
        pass
# 子进程 stdout 编码跟随区域设置；显式 UTF-8 才能和「UTF-8 打开的临时输出文件」对齐。
_UTF8_ENV = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
BASH = os.environ.get('CP_BASH') or 'bash'

ARGS = list(sys.argv[1:])
LOCAL = '--local' in ARGS
REMOVE = '--remove' in ARGS
NO_RELOAD = '--no-reload' in ARGS
CONF = '/etc/caddy/Caddyfile'
HOST = os.environ.get('PATCH_HOST') or ''   # ssh 别名（--local 时不用）
if HOST.startswith('-'):
    print('✗ PATCH_HOST 不能以 - 开头（会被 ssh 当成选项）：%r' % HOST, file=sys.stderr)
    sys.exit(2)
DOMAIN = ''                # 空 = 认第一个含 hub 上游的站点块
PREFIX = '/chicken/'       # 对外挂载路径（--path 可改；installer 默认 /chicken/）
WS_PORT = '28910'          # <前缀>ws 反代到的联机服端口
HUB_PORT = '28080'         # /chicken/api/* 反代到的 hub 端口
WEBROOT = '/var/www/cyber-probe'
SNIPPET = '/etc/caddy/conf.d/cyber-probe.caddy'
VALIDATE_CMD = None        # 自检命令；None = 默认（非 --no-reload 时用 `caddy validate --config <CONF>`）

_i = 0
while _i < len(ARGS):
    a = ARGS[_i]
    if a in ('--conf', '--ws-port', '--hub-port', '--webroot', '--snippet', '--domain',
             '--validate', '--path') and _i + 1 < len(ARGS):
        v = ARGS[_i + 1]
        if a == '--conf':
            CONF = v
        elif a == '--ws-port':
            WS_PORT = v
        elif a == '--hub-port':
            HUB_PORT = v
        elif a == '--webroot':
            WEBROOT = v
        elif a == '--snippet':
            SNIPPET = v
        elif a == '--validate':
            VALIDATE_CMD = v
        elif a == '--path':
            PREFIX = v
        else:
            DOMAIN = v
        _i += 2
        continue
    if a in ('--local', '--remove', '--no-reload'):
        _i += 1
        continue
    HOST = a
    if a.startswith('-'):
        # ⚠ HOST 会被塞进 ['ssh', HOST, ...]：`-oProxyCommand=…` 会被 ssh 当成选项在本机执行
        print('✗ ssh 主机名不能以 - 开头（会被 ssh 当成选项）：%r' % a, file=sys.stderr)
        sys.exit(2)
    _i += 1

PREFIX = '/' + PREFIX.strip('/') + '/'
if PREFIX == '//':
    print('✗ --path / 表示「独立域名挂在根」，请用 installer 的 domain 模式', file=sys.stderr)
    sys.exit(2)
PREFIX_NS = PREFIX.rstrip('/')

# 这些值会原样进 Caddyfile；直接调用本工具（root）时也必须挡住指令注入。
for _label, _v in (('--ws-port', WS_PORT), ('--hub-port', HUB_PORT)):
    if not re.fullmatch(r'\d{1,5}', str(_v)) or not (1 <= int(_v) <= 65535):
        print(f'✗ {_label} 只接受 1-65535 的整数（现在：{_v!r}）', file=sys.stderr)
        sys.exit(2)
if not re.fullmatch(r'/[A-Za-z0-9._~/-]*', PREFIX) or '..' in PREFIX:
    print(f'✗ --path 不合法（现在：{PREFIX!r}）', file=sys.stderr)
    sys.exit(2)
if not re.fullmatch(r'(?:[A-Za-z]:)?[\\/][^\s;{}#"\']*', str(WEBROOT)) or '..' in str(WEBROOT):
    print(f'✗ --webroot 不合法（现在：{WEBROOT!r}）', file=sys.stderr)
    sys.exit(2)
if DOMAIN and (not re.fullmatch(r'[A-Za-z0-9.-]+', DOMAIN) or '..' in DOMAIN):
    print(f'✗ --domain 不合法（现在：{DOMAIN!r}）', file=sys.stderr)
    sys.exit(2)

def have_local(cmd):
    return bool(shutil.which(cmd))


def have_target(cmd):
    """目标机上有没有这条命令（ssh 模式 = 远端，--local = 本机）。

    ⚠ 不能用 shutil.which()：ssh 模式下配置校验/reload 都在远端，探本机永远是 false
      → 「校验不过就回滚」与 admin-API reload 兜底被静默跳过（2026-11-20 复审 #1）。
    """
    if LOCAL:
        return have_local(cmd)
    if not HOST:
        return False        # 没给目标机：交给后面的「请给出 ssh 别名」报错，别拿空串去跑 ssh
    r = subprocess.run(['ssh', HOST, 'command -v %s' % cmd],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    return r.returncode == 0 and bool((r.stdout or '').strip())


if VALIDATE_CMD is None and (LOCAL or HOST):
    # ⚠ 先确认有目标机再探：「没给 ssh 别名」时要直接报那条错，别先打一条误导的 WARN
    if NO_RELOAD:
        VALIDATE_CMD = ''
    elif have_target('caddy'):
        VALIDATE_CMD = 'caddy validate --config ' + shlex.quote(CONF)
    else:
        # caddy 二进制已卸掉、只剩 Caddyfile/片段时，卸载仍要能摘干净；跳过自检并告警
        print('WARN  目标机上找不到 caddy 命令，跳过 caddy validate（配置仍会写）', file=sys.stderr)
        VALIDATE_CMD = ''

# 站点块里的三块。注意 handle 是「按书写顺序、互斥」的，api 必须排在静态前面。
SNIPPET_BODY = """# cyber-probe—— 由安装器生成，请勿手改。
# 卸载：跑 cyber-probe-*.run uninstall（会删掉本文件与 Caddyfile 里对应的 import 行）。
handle __PREFIX__api/* {
\turi strip_prefix __PREFIX_NS__
\treverse_proxy 127.0.0.1:__HUB_PORT__
}
handle __PREFIX__ws {
\treverse_proxy 127.0.0.1:__WS_PORT__ {
\t\t# Caddy 默认把入站请求头原样透传（只对 X-Forwarded-* 做防伪）→ 不覆盖 X-Real-IP 的话，
\t\t# 访客自带一个 X-Real-IP 就能骗过游戏服的「每 IP 并发上限」。这里由代理写成真实对端地址。
\t\theader_up X-Real-IP {remote_host}
\t}
}
handle_path __PREFIX__js/* {
\troot * __WEBROOT__
\tfile_server
\theader {
\t\tCache-Control "public, max-age=31536000, immutable"
\t\tX-Content-Type-Options "nosniff"
\t\tReferrer-Policy "no-referrer"
\t\tX-Frame-Options "DENY"
\t\tContent-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
\t}
\tencode zstd gzip
}
handle_path __PREFIX__vendor/* {
\troot * __WEBROOT__
\tfile_server
\theader {
\t\tCache-Control "public, max-age=31536000, immutable"
\t\tX-Content-Type-Options "nosniff"
\t\tReferrer-Policy "no-referrer"
\t\tX-Frame-Options "DENY"
\t\tContent-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
\t}
\tencode zstd gzip
}
handle_path __PREFIX__* {
\troot * __WEBROOT__
\tfile_server
\theader {
\t\tCache-Control "no-cache"
\t\tX-Content-Type-Options "nosniff"
\t\tReferrer-Policy "no-referrer"
\t\tX-Frame-Options "DENY"
\t\tContent-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
\t}
\tencode zstd gzip
}
handle __PREFIX_NS__ {
\t# ⚠ 必须显式写 `*` 当 matcher：`redir /chicken/ 301` 会被 Caddy 解析成
\t#   「匹配 /chicken/、跳到字面量 301」→ /chicken（无斜杠）没人处理，返回 200 空页。
\t#   真 caddy 2.6 复现（2026-11-03）。
\tredir * __PREFIX__ 301
}
"""
SNIPPET_BODY = (SNIPPET_BODY.replace('__HUB_PORT__', HUB_PORT)
                           .replace('__WS_PORT__', WS_PORT)
                           .replace('__WEBROOT__', WEBROOT)
                           .replace('__PREFIX_NS__', PREFIX_NS)
                           .replace('__PREFIX__', PREFIX))

IMPORT_LINE = 'import ' + SNIPPET

REMOTE_ADD = r'''
import sys, os, shutil, datetime, pathlib, base64, re
BASH = os.environ.get('CP_BASH') or 'bash'
conf = pathlib.Path(os.path.realpath(sys.argv[1]))
snippet_path = pathlib.Path(sys.argv[2])
body = base64.b64decode(sys.argv[3]).decode()
import_line = sys.argv[4]
domain = sys.argv[5]
hub_port = sys.argv[6]
# Caddy 的站点地址可能写 127.0.0.1 / localhost / [::1]（与安装器的探测口径一致）
hub_hosts = ("127.0.0.1", "localhost", "[::1]")


def has_hub_up(line):
    return any(h + ":" + hub_port in line for h in hub_hosts)


def code_of(line):
    """一行 Caddyfile 的「代码部分」：去掉 # 注释（引号内的 # 不算注释）。

    ⚠ 花括号深度必须按去掉注释后的代码算：注释里一个不成对的 `{`（`# TODO { …`）
      会把深度带偏 → 扫描越过真实块尾、在下一个站点里看到 hub 上游，import 就插进了
      不含 hub 的那个 vhost（装完报成功、农场域名 404）。run_header.sh 的 awk 版一直有
      `sub(/#.*/, "", code)`，这里漏了（2026-11-20 复审 #8）。
    """
    out = []
    quote = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < len(line):     # 转义：下一个字符原样带上
                out.append(line[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'`":
            quote = ch
            out.append(ch)
        elif ch == "#":
            break
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def site_addresses(head):
    """站点地址行 → 地址集合（支持多地址、scheme、端口、IPv6 方括号）。"""
    out = []
    for tok in re.split(r"[,\s]+", (head or "").strip()):
        if not tok:
            continue
        tok = re.sub(r"^[a-z][a-z0-9+.-]*://", "", tok, flags=re.I)
        tok = tok.split("/", 1)[0]
        if tok.startswith("["):
            j = tok.find("]")
            if j >= 0:
                tok = tok[1:j]
        elif tok.count(":") == 1:
            tok = tok.split(":", 1)[0]
        out.append(tok.strip().rstrip(".").lower())
    return out


def site_matches(head, want):
    # ⚠ 不能用 `domain in head`：example.com 会命中前面的 www.example.com /
    #   notexample.com，import 插进别的 vhost（安装报成功、农场域名却 404）。
    want = (want or "").strip().rstrip(".").lower()
    return bool(want) and want in site_addresses(head)


def write_text_atomic(path, text):
    """同目录临时文件 + os.replace：崩溃/磁盘满不会留下半截 Caddyfile（截断直写会让
    caddy 下次启动直接起不来）。newline="" 不翻译换行（3.9 也有）。"""
    tmp = path.with_name(path.name + ".tmp-cyberprobe")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(str(tmp), str(path))

# 自检命令：显式用 --validate=<cmd> 传。
# ⚠⚠ 以前是按位置取 argv[6]，而 argv[6] 其实是 hub 端口 → `bash -c "28080"` → command not found
#    → 每次都「补完就回滚」，Caddy 路径的一键安装从来没成功过（2026-09-27 在测试机上抓到）。
#    纯数字一律当作用户传错了，当场报错 —— 宁可失败也不要静默回滚。
validate = ''
for _a in sys.argv[1:]:
    if _a.startswith('--validate='):
        validate = _a.split('=', 1)[1]
        break
if validate.strip().isdigit():
    print("ERR  自检命令像是个端口号（%s）—— 参数按位置传错了，未改动任何文件" % validate, file=sys.stderr)
    sys.exit(5)
with open(conf, encoding="utf-8", newline="") as _f:      # 保留 CRLF（与 write_text_atomic 的 newline="" 对称）
    src = _f.read()
notes = []

if not snippet_path.parent.exists():
    snippet_path.parent.mkdir(parents=True, exist_ok=True)
    if not snippet_path.parent.exists():
        print("ERR  建不出目录：%s" % snippet_path.parent, file=sys.stderr); sys.exit(2)

# 自愈：早期版本把 import 行连引号一起写进去了（本地执行时 argv 不该带引号），
# 那种行 Caddy 会报 unrecognized directive。见到就清掉。
bad_lines = {"'" + import_line + "'", '"' + import_line + '"'}
lines = src.splitlines(keepends=True)
cleaned = [ln for ln in lines if ln.strip() not in bad_lines]
if len(cleaned) != len(lines):
    notes.append("清掉 %d 行带引号的坏 import" % (len(lines) - len(cleaned)))
    lines = cleaned
    src = "".join(lines)

def has_import(text):
    """Caddyfile 里是否已有指向本片段的 import（允许引号/行尾注释，避免重复插）。"""
    for ln in text.splitlines():
        s = ln.strip()
        if not s.startswith("import "):
            continue
        arg = s[len("import "):].strip().split("#", 1)[0].strip()
        if arg.strip("\"'").strip() == sys.argv[2]:
            return True
    return False


if not has_import(src):
    # 找站点块：优先「地址里含 --domain」，其次「块里出现 hub 上游」
    candidates = []
    for i, ln in enumerate(lines):
        code = code_of(ln).strip()          # ⚠ 按剥掉注释的代码判断（见 code_of）
        if not code:
            continue
        if code.endswith("{"):
            head = code[:-1].strip()
            if not head:
                # 地址单独一行、`{` 另起一行（Caddyfile 允许）→ 回看上一个非空非注释行
                for k in range(i - 1, -1, -1):
                    prev = code_of(lines[k]).strip()
                    if prev:
                        head = prev
                        break
            if head:
                candidates.append((i, head))
    pick = None
    for i, head in candidates:
        if site_matches(head, domain):
            pick = i; break
    if pick is None:
        for i, _head in candidates:
            depth = 0
            for j in range(i, len(lines)):
                code = code_of(lines[j])       # 深度只数代码里的花括号
                depth += code.count("{") - code.count("}")
                if depth > 0 and has_hub_up(code):
                    pick = i; break
                if depth <= 0:
                    break       # 这个块已经结束：别越界到后面那个 vhost 里找 hub 上游
            if pick is not None:
                break
    if pick is None:
        print("ERR  在 %s 里找不到站点块（试过按域名 %r 与按 hub 上游 127.0.0.1:%s 匹配）。\n"
              "     请手动在这一行所属的大括号里加一行：%s" % (conf, domain, hub_port, import_line), file=sys.stderr)
        sys.exit(3)
    lines.insert(pick + 1, "\t" + import_line + "\n")
    src = "".join(lines)
    notes.append("插入 import 行（站点块第 %d 行）" % (pick + 1))

if snippet_path.exists():
    with open(snippet_path, encoding="utf-8", newline="") as _f:
        snippet_now = _f.read()
else:
    snippet_now = None
if snippet_now == body and not notes:
    print("SKIP  Caddyfile 与片段都已是目标状态，未改动")
    sys.exit(0)
had_snip = snippet_path.exists()
# 备份名带动作后缀：install 与 uninstall 若落在同一秒（脚本化验证就是这样），
# 秒级时间戳会让「卸载前备份」把「安装前的原件备份」覆盖掉 —— 那份才是保命的。
stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-add"
bak_conf = conf.with_name(conf.name + ".bak-" + stamp)
bak_snip = snippet_path.with_name(snippet_path.name + ".bak-" + stamp)
shutil.copy2(conf, bak_conf)
if had_snip:
    shutil.copy2(snippet_path, bak_snip)
write_text_atomic(snippet_path, body)
write_text_atomic(conf, src)
# 备份只留最近 8 份（Caddyfile 与片段各算各的）
try:
    for base in (conf, snippet_path):
        olds = sorted(base.parent.glob(base.name + ".bak-*"))
        for f in olds[:-8]:
            f.unlink()
except Exception:
    pass
print("PATCHED  " + ("；".join(notes) if notes else "只刷新片段") + "  片段 -> " + str(snippet_path))

# 写完先自检：不过就**回滚**（Caddyfile 坏了会让整站起不来，绝不能留着）
if validate:
    import subprocess
    p = subprocess.run([BASH, '-c', validate], capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    if p.returncode != 0:
        shutil.copy2(bak_conf, conf)
        if had_snip and bak_snip.exists():
            shutil.copy2(bak_snip, snippet_path)
        elif not had_snip and snippet_path.exists():
            snippet_path.unlink()      # 本来没这个片段 → 回滚也得把它删掉，别留孤儿文件
        print((p.stderr or p.stdout or '').strip()[:900], file=sys.stderr)
        print("ERR  「%s」没过 → 已回滚到改动前（%s 保持原样）" % (validate, conf), file=sys.stderr)
        sys.exit(4)
    print("    自检通过：" + validate)
'''

REMOTE_REMOVE = r'''
import sys, os, shutil, datetime, pathlib, subprocess
BASH = os.environ.get('CP_BASH') or 'bash'
conf = pathlib.Path(os.path.realpath(sys.argv[1]))
snippet_path = pathlib.Path(sys.argv[2])
import_line = sys.argv[3]
validate = ''
for _a in sys.argv[4:]:
    if _a.startswith('--validate='):
        validate = _a.split('=', 1)[1]
with open(conf, encoding="utf-8", newline="") as _f:      # 保留 CRLF
    src = _f.read()
notes = []


def write_text_atomic(path, text):
    tmp = path.with_name(path.name + ".tmp-cyberprobe")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(str(tmp), str(path))

snippet_arg = sys.argv[2]


def is_import(ln):
    """匹配 import 行：允许前导空白、引号、行尾 `# 注释`。"""
    s = ln.strip()
    if not s.startswith("import "):
        return False
    arg = s[len("import "):].strip().split("#", 1)[0].strip()
    return arg.strip("\"'").strip() == snippet_arg


lines = src.splitlines(keepends=True)
cleaned = [ln for ln in lines if not is_import(ln)]
if len(cleaned) != len(lines):
    src = "".join(cleaned)
    notes.append("删掉 import 行 ×%d" % (len(lines) - len(cleaned)))
snippet_missing = not snippet_path.exists()
if snippet_missing and not notes:
    print("SKIP  配置里没有 cyber-probe 的片段与 import 行，无需移除")
    sys.exit(0)

stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
bak_conf = conf.with_name(conf.name + ".bak-" + stamp + "-rm")
shutil.copy2(conf, bak_conf)
# 备份只留最近 8 份（Caddyfile 与片段各算各的）：卸载路径以前没轮换，会无限增长
try:
    for base in (conf, snippet_path):
        olds = sorted(base.parent.glob(base.name + ".bak-*"))
        for f in olds[:-8]:
            f.unlink()
except Exception:
    pass
# 片段**只删自己那一个文件**：以前用 glob(snippet + "*")，把 .bak-<stamp>-add 一起删了；
# 而且删除发生在 validate 之前 —— 卸载把配置改坏时，现场连备份都不剩（2026-11-03 修）。
# 做法：先挪到 .rm-<stamp>，validate 过了才真删，没过就挪回来。
# ⚠ 片段已经不在（BUG-03 那种残留 import）时也要走同一条备份+校验+回滚路径：
#   以前那个分支只 write 就 exit，既不备份也不校验，写坏了没有退路。
tmp_snip = None
if not snippet_missing:
    tmp_snip = snippet_path.with_name(snippet_path.name + ".rm-" + stamp)
    os.replace(str(snippet_path), str(tmp_snip))
    notes.append("删除 " + snippet_path.name)
else:
    notes.append("片段本就不存在，只清 import 行")

write_text_atomic(conf, src)
print("REMOVED  " + "；".join(notes) + "  备份 -> " + str(bak_conf))

# 卸载也要「自检不过就回滚」：以前只校验不回滚（Caddyfile 坏了 caddy 直接起不来）
if validate:
    p = subprocess.run([BASH, '-c', validate], capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    if p.returncode != 0:
        shutil.copy2(bak_conf, conf)
        if tmp_snip is not None and tmp_snip.exists():
            os.replace(str(tmp_snip), str(snippet_path))
        print((p.stderr or p.stdout or '').strip()[:900], file=sys.stderr)
        print("ERR  「%s」没过 → 已回滚（配置恢复成卸载前）" % validate, file=sys.stderr)
        sys.exit(4)
    print("    自检通过：" + validate)
if tmp_snip is not None and tmp_snip.exists():
    tmp_snip.unlink()
'''


def run_py(script_text, extra):
    """把一段 python 喂给远端（或本机）的 python3 执行；返回 stdout 供调用方判断实际做了什么。

    ⚠ 本机执行走 argv 列表、远端执行拼 shell 字符串 —— 两种情况下参数**都不能自带引号**：
      早期版本为了迁就 ssh 分支给参数套了单引号，结果本机执行时那对引号被原样写进
      Caddyfile（`unrecognized directive: 'import`）。远端分支改由 shlex.quote 负责转义。
    """
    if LOCAL:
        # 本机执行走「临时脚本文件 + 临时输出文件」而不是 stdin/stdout 管道：
        # 部分 Windows 沙箱会拒绝 CreatePipe（WinError 5），Linux 上行为一致。
        import tempfile
        fd, spath = tempfile.mkstemp(prefix='cyber-probe-caddy-', suffix='.py')
        os.close(fd)
        fo_fd, opath = tempfile.mkstemp(prefix='cyber-probe-caddy-out-', suffix='.txt')
        os.close(fo_fd)
        fe_fd, epath = tempfile.mkstemp(prefix='cyber-probe-caddy-err-', suffix='.txt')
        os.close(fe_fd)
        try:
            with open(spath, 'w', encoding='utf-8') as f:
                f.write(script_text)
            with open(opath, 'w', encoding='utf-8', newline='') as fo, \
                 open(epath, 'w', encoding='utf-8', newline='') as fe:
                r = subprocess.run([sys.executable or 'python3', spath] + extra,
                                   stdout=fo, stderr=fe, env=_UTF8_ENV)
            out = open(opath, encoding='utf-8', errors='replace').read()
            err = open(epath, encoding='utf-8', errors='replace').read()
        finally:
            for p in (spath, opath, epath):
                try:
                    os.unlink(p)
                except OSError:
                    pass
    else:
        cmd = ['ssh', HOST, 'python3 - ' + ' '.join(shlex.quote(x) for x in extra)]
        r = subprocess.run(cmd, input=script_text, capture_output=True, text=True,
                           encoding='utf-8', errors='replace')
        out = r.stdout or ''
        err = r.stderr or ''
    print(out.strip())
    if r.returncode != 0:
        print(err.strip(), file=sys.stderr)
        sys.exit(r.returncode)
    return out


def run_cmd(cmd, ignore_fail=False):
    if LOCAL:
        r = subprocess.run([BASH, '-c', cmd], capture_output=True, text=True,
                           encoding='utf-8', errors='replace')
    else:
        r = subprocess.run(['ssh', HOST, cmd], capture_output=True, text=True,
                           encoding='utf-8', errors='replace')
    print((r.stdout or '').strip())
    if r.returncode != 0:
        print((r.stderr or '').strip(), file=sys.stderr)
        if not ignore_fail:
            sys.exit(r.returncode)


b64 = lambda s: base64.b64encode(s.encode()).decode()
where = '本机' if LOCAL else HOST

if not LOCAL and not HOST:
    print('✗ 请给出 ssh 别名（或用 --local 在本机改文件；也可设环境变量 PATCH_HOST）', file=sys.stderr)
    sys.exit(2)

if REMOVE:
    args = [CONF, SNIPPET, IMPORT_LINE]
    if VALIDATE_CMD:
        args.append('--validate=' + VALIDATE_CMD)
    out = run_py(REMOTE_REMOVE, args)
    if 'REMOVED' not in out:
        # 本来就没片段/import 行（内层已打印 SKIP）：别去碰服务，也别报"已移除"
        print('（Caddyfile 里本来没有 cyber-probe 的片段与 import 行，未动服务）')
    elif not NO_RELOAD:
        # ⚠ 卸载不许把本来停着的 caddy 拉起来（reload 在停着的单元上会失败，
        #   后面的 restart 就等于启动它 —— 在验证机上真发生过）。
        if have_target('caddy'):
            run_cmd('caddy validate --config %s && { systemctl is-active --quiet caddy && systemctl reload caddy || echo "（caddy 没在跑，配置已改好，下次启动生效）"; }' % shlex.quote(CONF))
        else:
            print('（找不到 caddy 命令，跳过 reload；配置已改好）')
        print('Caddy 配置已改好（已移除 cyber-probe 的片段与 import 行）')
else:
    args = [CONF, SNIPPET, b64(SNIPPET_BODY), IMPORT_LINE, DOMAIN, HUB_PORT]
    # ⚠ 自检命令一律用 `--validate=<命令>` 传：以前它是位置参数 argv[6]，
    #   而位置 6 早被 hub 端口占了 → 每次都拿 "28080" 去 bash -c（详见 REMOTE_ADD 里的注释）
    if VALIDATE_CMD:
        args.append('--validate=' + VALIDATE_CMD)
    out = run_py(REMOTE_ADD, args)
    patched = 'PATCHED' in out
    if not NO_RELOAD:
        # 优先 systemd；没有 caddy.service 但进程是手工 `caddy run` 的，用 Caddy 自己的
        # admin API reload（否则装完配置只落盘不生效，站点一直 404）。
        if have_target('caddy'):
            run_cmd('(systemctl is-active --quiet caddy && systemctl reload caddy) || '
                    '{ caddy reload --config %s --adapter caddyfile --force; } || '
                    '{ systemctl restart caddy && echo "（caddy 本来没在跑，已启动以让配置生效）"; } || '
                    'echo "（没有可用的 caddy.service，配置已改好，手动启动后生效）"' % shlex.quote(CONF))
        else:
            run_cmd('(systemctl is-active --quiet caddy && systemctl reload caddy) || '
                    '{ systemctl restart caddy && echo "（caddy 本来没在跑，已启动以让配置生效）"; } || '
                    'echo "（没有可用的 caddy.service，配置已改好，手动启动后生效）"')
        print('Caddy 配置已生效' if patched else 'Caddyfile 本来就是目标状态（文件未改动，已 reload 一次确认生效）')
print(f'（目标：{where} {CONF}，片段 {SNIPPET}）')
