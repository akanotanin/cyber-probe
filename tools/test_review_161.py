#!/usr/bin/env python3
"""2026-12-03 第三方审查修复的回归：模型清单、源校验、KEEP 一次性、多站点优先、握手限流。

只做静态/离线断言 + 一条本地 fetch_flags 失败用例；不碰系统服务、不联网。
"""
import os
import pathlib
import re
import shutil
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASH = os.environ.get('CP_BASH') or 'bash'
FAIL = []


def check(label, ok, extra=''):
    print(('PASS  ' if ok else 'FAIL  ') + label + (f' — {extra}' if not ok and extra else ''))
    if not ok:
        FAIL.append(label)


def text(path):
    return (ROOT / path).read_text(encoding='utf-8')


# ---- 1) 模型哈希清单必须覆盖 js/model-ids.js + 看门狗 ----
manifest = ROOT / 'tools' / 'models.sha256'
check('tools/models.sha256 存在', manifest.is_file())
if manifest.is_file():
    lines = [ln for ln in manifest.read_text(encoding='utf-8').splitlines() if ln.strip()]
    names = {ln.split()[1] for ln in lines if len(ln.split()) >= 2}
    ids = set(re.findall(r"'([a-z0-9-]+)'", text('js/model-ids.js')))
    dog = re.search(r'farm-dog-[a-z0-9]+', text('js/dog.js'))
    if dog:
        ids.add(dog.group(0))
    missing = sorted(i for i in ids if f'{i}.mjs' not in names)
    check('清单覆盖全部模型 id', not missing, f'缺 {missing}')
    check('清单行格式为 sha256 + id.mjs', all(re.fullmatch(r'[0-9a-f]{64}  [a-z0-9-]+\.mjs', ln) for ln in lines))

# ---- 2) 安装器关键修复的静态锚点 ----
hdr = text('tools/run_header.sh')
check('保存的 NGINX_CONF 会优先使用', 'NGINX_CONF) f_nginx_conf="$v"' in hdr and 'NGINX_CONF="$v"' in hdr)
check('多站点探测有歧义标记', 'PROXY_CONF_AMBIGUOUS=1' in hdr and '无法确定要改哪一个' in hdr)
check('源地址有 http(s) 校验', 'valid_source()' in hdr and '--model-source 只接受 http(s)://' in hdr)
check('模型下载强制哈希校验', 'REQUIRE_MODEL_HASHES=1' in hdr)
check('KEEP_ASSETS 不写回设置（一次性）', 'KEEP_ASSETS=1\nEOF' in hdr
      and 'KEEP_ASSETS) : ;;' in hdr)
check('update 把一次性开关/源转发给子 install', 'sub+=(--no-keep-assets)' in hdr
      and 'sub+=(--model-source "$MODEL_SRC")' in hdr)
check('Caddy 摘除前检查文件存在', 'if [ -f "${CADDYFILE:-}" ]; then' in hdr)
# 修复引入的两处边角回归（2026-12-03 真机测试发现）：
check('CLI --nginx-conf 不会被「不再反代」校验丢弃',
      '[ "${CLI_NGINX_CONF:-0}" != 1 ] && [ -n "$NGINX_CONF" ]' in hdr)
check('nginx 卸载也会轮换备份（不会无限堆积）', "'-rm'" in text('tools/nginx_patch.py')
      and 'bak.parent.glob(conf.name + ".bak-*")' in text('tools/nginx_patch.py'))
check('caddy 卸载也会轮换备份', text('tools/caddy_patch.py').count('base.name + ".bak-*"') >= 2)

# ---- 3) 服务端握手独立限流 ----
srv = text('server/farm_server.py')
check('服务端有握手独立限流', 'PRE_HANDSHAKE_MAX' in srv and '_admit_pre' in srv and 'pre_slots' in srv)
check('已连接玩家仍按 MAX_CLIENTS 限制', 'len(self.clients) >= MAX_CLIENTS' in srv)

# ---- 4) 前端 ?ws= 同源校验 + roster 上限 ----
js = text('js/main.js')
check('?ws= 有同源校验', 'function wsTarget()' in js and '忽略非同源 ws 参数' in js)
check('远端 roster 有硬上限', 'REMOTE_MAX' in js and 'roster 超过上限' in js)

# ---- 5) gen_config：公开文件不带 DB 路径；空名单也落盘 ----
gc = text('tools/gen_config.py')
check('config.js 注释不再写 DB 路径', "本机监控库" in gc and "f'本机 {a.db}'" not in gc)
check('空 NPC 名单也写入（fail-closed）', 'if not path:\n        return 0' in gc and '空列表也写' in gc)

# ---- 6) fetch_flags 失败必须返回非 0 ----
# Windows 上 Python 的临时目录 ACL 与 CI 的 bash 不一致；这条在 Linux/CI 上跑。
if os.name != 'nt':
    tmpdir = ROOT / 'build' / 'review-test'
    tmpdir.mkdir(parents=True, exist_ok=True)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='cp-flags-fail-', dir=tmpdir))
    try:
        dest = tmp / 'flags'
        dest.mkdir()
        env = dict(os.environ, FLAG_CDN='http://127.0.0.1:9/')
        r = subprocess.run([BASH, str(ROOT / 'tools' / 'fetch_flags.sh'), str(dest)],
                           env=env, capture_output=True, text=True, timeout=60,
                           encoding='utf-8', errors='replace')
        check('国旗源失败时 fetch_flags 返回非 0', r.returncode != 0, f'rc={r.returncode}')
        check('国旗源失败时目录保持为空', not any(dest.iterdir()))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

print()
if FAIL:
    print(f'FAILED {len(FAIL)} 项：' + ', '.join(FAIL))
    raise SystemExit(1)
print('OK 审查修复回归全绿')
