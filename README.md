<div align="center">

# 🐔 cyber-probe

**把探针面板的实时数据，做成一座可玩的 3D 小鸡农场。**

每台服务器一只探针鸡，每个 ping 任务／服务监控一只网站鸡。  
你可以只看数据，也可以走进农场，啄两口。

[![Release](https://img.shields.io/github/v/release/akanotanin/cyber-probe?style=flat-square&color=7ec850)](https://github.com/akanotanin/cyber-probe/releases/latest)
[![CI](https://github.com/akanotanin/cyber-probe/actions/workflows/ci.yml/badge.svg)](https://github.com/akanotanin/cyber-probe/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-MIT-7ec850?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-7ec850?style=flat-square)](#快速开始)

[快速开始](#快速开始) · [玩法](#玩法) · [配置](#配置) · [隐私](#数据与隐私) · [更新日志](https://github.com/akanotanin/cyber-probe/releases)

</div>

<p align="center">
  <img src="preview.jpg" alt="cyber-probe 3D 小鸡农场预览" width="860">
</p>

## 它是什么

cyber-probe 是一个 **自托管的 3D 探针主题**：它不生产监控数据，而是把现有的
**Monitor hub / Komari / 哪吒监控** 数据，变成一座能走进去的小鸡农场。

- **探针鸡** = 一台服务器：国旗、CPU／内存双环、网速、磁盘、负载、在线时长。
- **网站鸡** = 一个 ping 任务或服务监控：平均延迟、最好／最差节点、丢包。
- **暴躁鸡** = CPU／内存超阈值或网络最差的机器，会主动啄人；大白鹅有领地意识。
- **多人同场** = 服务端裁定战斗，客户端算移动；有啄倒榜、在线统计、手机摇杆。
- **四季与光照** = 草色、地面、作物、落叶／南瓜、雪顶／结冰池塘跟着季节走；白天／黄昏两套光照。
- **首屏** = 像素动画里的鸡舍按**真实模型下载进度**一层层搭起来，100% 才揭幕。

安装器会自动识别后端与反代，生成配置、部署静态站和联机服、补 WebSocket 反代并探活。
改过监控任务后，重跑一次 `install` 就能刷新名单。

## 快速开始

**环境要求**：Linux + systemd + `python3` 3.9+，已运行 Monitor hub、Komari 或哪吒，
并且有 nginx / Caddy 反代。

```bash
curl -fsSLO https://github.com/akanotanin/cyber-probe/releases/latest/download/cyber-probe.run
curl -fsSLO https://github.com/akanotanin/cyber-probe/releases/latest/download/cyber-probe.run.sha256
sha256sum -c cyber-probe.run.sha256
sudo bash cyber-probe.run install
```

不带参数运行会进入向导，只问挂载位置、联机服端口和玩法参数。  
批量部署或 CI 用 `sudo bash cyber-probe.run install --yes`（全部使用默认值／上次设置）。

> `update` 也会先校验 `cyber-probe.run.sha256`，校验不过不会执行下载的包。

## 支持的监控后端

| 后端 | 读取方式 | 安装器识别 |
| --- | --- | --- |
| **Monitor hub** | 只读 SQLite 与同源 `/api/*` | 自动找单元／数据库 |
| **[Komari](https://www.komari.wiki/)** | 公开 API：`/api/nodes`、`/api/clients`、`/api/records/*` | 自动认 `komari.service`／容器／`25774` |
| **[哪吒监控](https://nezha.wiki/)** | 游客 API：`/api/v1/ws/server`、`/api/v1/service`、历史／指标 | 自动认单元／容器／`8008` |

Komari 需是公开站点；哪吒需关闭「强制认证」，服务器不能对游客隐藏。
认不到时显式指定，例如：

```bash
sudo bash cyber-probe.run install --source komari --hub-port 25774
sudo bash cyber-probe.run install --source nezha  --hub-port 8008
```

## 玩法

| 操作 | 效果 |
| --- | --- |
| `W A S D` / 方向键 | 移动 |
| `Shift` | 疾跑 |
| `空格` | 跳 |
| 鼠标左键 | 啄 |
| 鼠标右键 | 扇翅（伤害低、带击退） |
| `Tab` | 打开／关闭探针列表 |
| `L` / `M` | 切换光照／静音 |
| `Esc` | 释放鼠标 |

手机端有虚拟摇杆和啄／跳／跑按钮。点任意一只鸡、或按 `Tab` 点卡片，都能看它的详情；
站点有后台时，面板里的 ⚙ 会指向 `/admin`。

## 画面

- **后处理**：HDR 缓冲 → 轻 bloom → ACES → 色彩分级 / 暗角 / 颗粒 → 深度 AO + 风格化描边。
  失败会自动退回直出，不影响可玩性；`?post=0` 可整条关掉。
- **四季**：草色、地面、作物、秋天落叶与南瓜、冬天雪顶与结冰池塘、春天花灌木与花瓣、
  冬天飘雪 / 春天花瓣 / 秋天落叶（减弱动效时静止）。默认「秋」；后台/网址可改：
  - 网址参数：`?season=spring|summer|autumn|winter`（临时覆盖，调试/截图用）；
  - 站点默认：`js/site-options.js` 的 `season`（`autumn` 默认 / `auto` 按访客本地月份 / 四选一）。
- **加载页**：像素农场按真实模型下载进度搭鸡舍（`js/loading.js`，纯 Canvas，先于 three.js 启动）。
- **省流量 / 减弱动效**：`?lite=1`（或浏览器 Save-Data）→ DPR 锁 1、关阴影、跳过纯装饰模型；
  系统开了 `prefers-reduced-motion` → 停掉羽毛/扬尘/鸭子/蝴蝶/鸟/云/风车等装饰动效。
- **模型**：随包不发模型本体，安装时下载到 `vendor/models/`；加载后统一转 Lambert + 暖色 tint，
  和自建道具同一套光照语言；冬天给模型朝上的面盖雪。

## 配置

设置存 `/etc/cyber-probe/farm.conf`；重装、`config`、`update` 都会读它。

| 参数 | 说明 | 默认 |
| --- | --- | --- |
| `--geese N` / `--dogs N` | 大白鹅／看门狗数量 | `2` / `1` |
| `--show-web 0\|1` | 是否出现网站鸡 | `1` |
| `--hot-cpu N` / `--hot-mem N` | 暴躁鸡阈值（%） | `55` / `85` |
| `--hot-max N` | 最多暴躁鸡数（`0` = 不限） | `0` |
| `--path /farm/` | 挂载路径 | `/chicken/` |
| `--mount path\|domain` | 子路径，或独立域名 | `path` |
| `--source monitor\|komari\|nezha` | 强制数据源 | `auto` |
| `--komari-url` / `--nezha-url` | API 根地址 | `http://127.0.0.1:<hub-port>` |
| `--no-geo` | 不查国旗接口（离线／隐私环境） | 关 |
| `--allow-remote-models` | 本地缺模型时允许从模型源加载 | 关 |

完整参数见 `sudo bash cyber-probe.run --help`。  
启用 `--allow-remote-models` 时，还要把模型源域名加入反代模板的 CSP `script-src`（默认 CSP 只允许本站脚本）。

## 升级

```bash
sudo bash cyber-probe.run update      # 下载最新包（先校验 sha256）→ 用现有设置重装
```

`update` 会沿用 `/etc/cyber-probe/farm.conf` 里的全部设置，并**自动沿用站点现有的
`vendor/models`、`vendor/flags`** —— 这两样按模型许可不能随包分发，只能安装时下载。

- 如果你有自建镜像或离线环境，指定下载源（也可写进安装机上 `/opt/cyber-probe/model-cdn`、
  `/opt/cyber-probe/flag-cdn`，之后 `update` 会一直沿用）：
  ```bash
  sudo bash cyber-probe.run install --model-source https://<你的模型源>/ --flag-source https://<你的国旗源>/
  ```
  两个参数都只接受 `http(s)://`；非法值会在动系统前被拒绝，不会写进设置。
- 确实想换一批资产、不要旧的：加 `--no-keep-assets`。**它只对本次 install/update 生效**，
  不会写回 `farm.conf`；下次升级仍默认沿用。
- 同机有多个站点都反代到同一个 hub 端口时，首次安装必须用 `--nginx-conf <本站点配置>`
  明确指定；之后 `update` / 卸载会按 `farm.conf` 里记的路径找回本站点，不会改到别的 vhost。
- 安装结束若仍有模型/国旗没到位，会明确告警并给出补源命令；不会再把缺资产当成成功。
- 安装结束若提示「模型/国旗没有全部到位」，说明有文件没下到，站点会用内置方块道具顶替 —— 
  按提示补源后重跑一次 `install` 即可，不影响已有部署。

## 常用命令

| 命令 | 作用 |
| --- | --- |
| `status` | 单元／端口／站点／API／WS 探活 |
| `config` | 改玩法参数并重启 |
| `update` | 下载最新发布包（先校验 sha256）并升级（沿用设置与既有模型/国旗） |
| `selftest` | 兼容性自测 |
| `restart` / `logs [n]` / `test` | 重启 / 看日志 / 跑服务端自测 |
| `uninstall` | 停服、删单元、备份静态站、摘反代块 |

## 数据与隐私

- **只读**：Monitor 只读 SQLite／API；Komari、哪吒只读公开 API。
- **`js/config.js` 不含**主机名、IP、节点 UUID、`target` 字段。
- **任务名会公开**：如果任务名就是目标域名／URL，它同样会出现在 `config.js` 里，请用中性名称。
- **国旗查询只发公网 IP**：内网／环回／共享地址不会被发给第三方；`--no-geo` 可完全关闭。
- **自托管**：模型／国旗默认只从本站 `vendor/` 加载；只有显式 `--allow-remote-models` 才允许访问模型源。
  发布包自带 `tools/models.sha256`，安装时强制校验下载与沿用的模型（缺清单会拒绝下载），
  可用 `bash tools/gen_model_hashes.sh` 重新生成。
- **同源防护**：反代模板带 CSP、`nosniff`、`Referrer-Policy`、`X-Frame-Options`；联机服只监听回环，
  校验 WebSocket Origin，并按 IP 限制并发和新建连接速率。

## 本地开发

```bash
python3 tools/gen_config.py --stub --out js/config.js
python3 tools/gen_config.py --komari http://127.0.0.1:25774 --out js/config.js
python3 tools/gen_config.py --nezha  http://127.0.0.1:8008  --out js/config.js

MOCK_API=1 python3 mock/serve.py 8899        # 内置 fixtures，不需要真 hub
python3 mock/komari.py 8898                  # 或：Komari mock
python3 mock/nezha.py 8896                   # 或：哪吒 mock
python3 server/farm_server.py --port 28910

bash tools/ci.sh                     # 全量自检
bash tools/ci.sh --with-browser      # 没有 MOCK_UPSTREAM 时用 fixtures 跑浏览器冒烟
```

联机调试：`http://127.0.0.1:8899/chicken/?debug&nomodels&ws=ws://127.0.0.1:28910`。  
`?debug` 会把状态挂到 `window.__farm`。常用调试参数：`?nomodels`（不加载精细模型）、
`?post=0`（关后处理）、`?lite=1`（省流量档）、`?season=spring|summer|autumn|winter`（固定季节）、
`?light=dusk`（直接进黄昏）。

## 目录结构

```text
js/        前端：3D 场景、数据层、HUD、小鸡／鹅／狗／鸭（post.js 后处理、season.js 四季、
           weather.js 季节粒子、prefs.js 省流量/减弱动效、loading.js 像素载入页）
server/    联机服（Python asyncio）与协议自测
tools/     安装器、配置生成、反代补丁、测试门禁
mock/      本地 fixtures 与 Komari／哪吒 mock
vendor/    three.js 与按需下载的模型／国旗（不进库）
```

## 许可

[MIT](LICENSE)。`vendor/` 内是 three.js（MIT）；模型本体许可不允许再分发，由安装时按需下载。
