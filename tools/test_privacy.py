#!/usr/bin/env python3
"""隐私回归：国旗查询只发公网地址；任务名像 URL/域名/IP 时必须能被识别。

2026-11-30 复审：
  · ip-api 是第三方明文接口，内网目标（10/172.16/192.168/环回/link-local）不能发出去；
  · config.js 会公开导出任务名，任务名若是目标域名/URL，安装时应提醒。
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import gen_config  # noqa: E402

FAIL = []


def check(label, ok, extra=''):
    print(('PASS  ' if ok else 'FAIL  ') + label + (f' — {extra}' if extra and not ok else ''))
    if not ok:
        FAIL.append(label)


PRIVATE = ['10.0.0.1', '192.168.1.10', '172.16.0.5', '127.0.0.1', '169.254.1.1',
           '::1', 'fc00::1', 'fe80::1', '0.0.0.0', '100.64.0.1', 'not-an-ip', '']
PUBLIC = ['1.1.1.1', '8.8.8.8', '2606:4700:4700::1111']

for ip in PRIVATE:
    check(f'私有/非法地址不查国旗：{ip!r}', not gen_config._is_public_ip(ip))
for ip in PUBLIC:
    check(f'公网地址可查国旗：{ip}', gen_config._is_public_ip(ip))

# geo_countries 必须过滤掉私有地址，再拼请求体
captured = []


class _Resp:
    def read(self):
        return b'[]'


def _fake_urlopen(req, timeout=0):
    captured.append(json.loads(req.data.decode('utf-8')))
    return _Resp()


_old = gen_config.urllib.request.urlopen
gen_config.urllib.request.urlopen = _fake_urlopen
try:
    gen_config.geo_countries(['10.0.0.1', '1.1.1.1', '192.168.1.10', '::1'])
finally:
    gen_config.urllib.request.urlopen = _old
check('geo_countries 只把公网 IP 发给 ip-api', captured == [['1.1.1.1']], repr(captured))

for name in ('https://example.com', 'example.com', '1.2.3.4', 'monitor.example.cn:443'):
    check(f'任务名命中公开目标：{name!r}', gen_config.looks_public_name(name))
for name in ('东京节点', 'JP-1', '机房 A', ''):
    check(f'普通任务名不误报：{name!r}', not gen_config.looks_public_name(name))

if FAIL:
    print(f'\n失败 {len(FAIL)} 项：' + '，'.join(FAIL))
    sys.exit(1)
print('\n全部通过')
