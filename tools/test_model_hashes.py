#!/usr/bin/env python3
"""模型哈希清单回归：有清单时下载必须校验；清单缺失且 REQUIRE=1 时必须失败。

2026-11-30 复审：模型模块是在同源页面里执行的第三方 JS；fetch_models.sh 原有
`grep createAsset` 只证明“像模型”，不能证明“是维护者信任的那份”。本测试用一个
本地 HTTP 源和临时仓库跑通 成功/哈希不符/缺清单 三条路径。
"""
import functools
import http.server
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASH = os.environ.get('CP_BASH') or 'bash'
FAIL = []


def check(label, ok, extra=''):
    print(('PASS  ' if ok else 'FAIL  ') + label + (f' — {extra}' if not ok and extra else ''))
    if not ok:
        FAIL.append(label)


def sha256(path):
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve(directory):
    handler = functools.partial(Handler, directory=str(directory))
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def make_repo(tmp):
    (tmp / 'tools').mkdir(parents=True)
    (tmp / 'js').mkdir()
    shutil.copy2(ROOT / 'tools' / 'fetch_models.sh', tmp / 'tools' / 'fetch_models.sh')
    (tmp / 'js' / 'model-ids.js').write_text("export const IDS = [\n  'farm-test',\n];\n", encoding='utf-8')
    (tmp / 'js' / 'dog.js').write_text('// no dog model here\n', encoding='utf-8')


def run(tmp, dest, manifest, require=False):
    env = dict(os.environ,
               MODEL_CDN=f'http://127.0.0.1:{PORT}/',
               MODEL_HASHES=str(manifest))
    if require:
        env['REQUIRE_MODEL_HASHES'] = '1'
    return subprocess.run([BASH, str(tmp / 'tools' / 'fetch_models.sh'), str(dest)],
                          cwd=str(tmp), env=env, capture_output=True, text=True,
                          encoding='utf-8', errors='replace')


with tempfile.TemporaryDirectory(prefix='cp-modelhash-') as td:
    tmp = pathlib.Path(td)
    make_repo(tmp)
    cdn = tmp / 'cdn'
    cdn.mkdir()
    model = cdn / 'farm-test.mjs'
    model.write_text('export function createAsset() { return { ok: true }; }\n', encoding='utf-8')
    good = sha256(model)
    manifest = tmp / 'tools' / 'models.sha256'
    dest = tmp / 'out'

    srv = serve(cdn)
    PORT = srv.server_address[1]
    try:
        manifest.write_text(f'{good}  farm-test.mjs\n', encoding='utf-8')
        r = run(tmp, dest, manifest)
        got = dest / 'farm-test.js'
        check('正确哈希：下载成功并落盘', r.returncode == 0 and got.exists(),
              f'rc={r.returncode}\n{r.stdout}\n{r.stderr}')
        check('正确哈希：文件内容完整', got.exists() and 'createAsset' in got.read_text(encoding='utf-8'),
              got.read_text(encoding='utf-8') if got.exists() else 'missing')

        manifest.write_text('0' * 64 + '  farm-test.mjs\n', encoding='utf-8')
        shutil.rmtree(dest, ignore_errors=True)
        r = run(tmp, dest, manifest)
        check('错误哈希：拒绝落盘', r.returncode != 0 and not (dest / 'farm-test.js').exists(),
              f'rc={r.returncode}\n{r.stdout}\n{r.stderr}')

        r = run(tmp, dest, tmp / 'tools' / 'missing.sha256', require=True)
        check('缺清单 + REQUIRE=1：直接失败', r.returncode != 0,
              f'rc={r.returncode}\n{r.stdout}\n{r.stderr}')
    finally:
        srv.shutdown()

if FAIL:
    print(f'\n失败 {len(FAIL)} 项：' + '，'.join(FAIL))
    sys.exit(1)
print('\n全部通过')
