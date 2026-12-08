#!/usr/bin/env bash
# 打一个"一键部署包"：dist/cyber-probe-<日期>.run（单文件，含 install/status/restart/logs/test/uninstall/version）
# 用法: bash tools/pack_run.sh
#
# ★ 包里**不带**探针名单：安装器在目标机上就地读 hub 的 SQLite / Komari 的公开 API
#   现场生成 config.js，所以别人装出来的是他自己的探针数据。这里只放一个空占位，
#   保证 install 之前站点也能起。
set -euo pipefail
cd "$(dirname "$0")/.."
# 中文 Windows 下 Python 子进程默认 GBK；统一成 UTF-8，打包日志不再乱码。
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8
# 站长的 tools/common.sh 不进公开库（机器别名/域名/PY 之类的本地设定）→ 必须给兜底，
# 否则 clone / CI / 第三方跑这一行就 "No such file or directory"，发布包不可复现。
if [ -f tools/common.sh ]; then
  # shellcheck disable=SC1091
  . tools/common.sh
else
  PY="${PY:-python3}"
  say() { printf '%s\n' "$*"; }
  die() { printf '✗ %s\n' "$*" >&2; exit 1; }
fi

SKIP_TESTS=0
for a in "$@"; do
  case "$a" in
    --skip-tests) SKIP_TESTS=1 ;;
    -h|--help) say "用法: bash tools/pack_run.sh [--skip-tests]"; exit 0 ;;
    *) die "未知参数：$a（只支持 --skip-tests）" ;;
  esac
done

say "== 0/5 门禁 =="
if [ "$SKIP_TESTS" = 1 ]; then
  say "  ⚠ 已跳过 tools/ci.sh --fast（--skip-tests）"
else
  [ -f js/config.js ] || "$PY" tools/gen_config.py --stub --out js/config.js
  if ! PY="$PY" bash tools/ci.sh --fast; then
    die "门禁失败：先修红灯再打包（确认只是打包环境问题可加 --skip-tests）"
  fi
fi

say "== 1/5 准备载荷 =="
rm -rf build/pack
mkdir -p build/pack/site build/pack/server build/pack/tools build/pack/systemd
cp index.html style.css favicon.svg favicon-32.png apple-touch-icon.png build/pack/site/
# 公开站点是访客能 View Source 的门面：源码里的注释留给维护者，打包副本里剥掉。
"$PY" tools/strip_html_comments.py build/pack/site/index.html
if grep -q '<!--' build/pack/site/index.html; then
  die "发布副本 index.html 仍含 HTML 注释：strip_html_comments.py 没生效？"
fi
cp -r js vendor build/pack/site/
# ⚠ 模型本体不进包（许可不允许再分发）：安装时由 tools/fetch_models.sh 现下到 webroot
rm -rf build/pack/site/vendor/models build/pack/site/vendor/flags
cp server/farm_server.py server/test_server.py build/pack/server/
cp tools/nginx_patch.py tools/caddy_patch.py tools/vhost.py tools/cachebust.py tools/gen_config.py tools/fetch_models.sh tools/fetch_flags.sh build/pack/tools/
# 模型哈希清单必须随包发布：安装时 fetch_models.sh 按它校验 CDN 下载的文件；
# 缺清单时安装器会拒绝下载未校验的第三方 JS。清单由维护者确认模型来源后用
# `bash tools/gen_model_hashes.sh` 生成并提交。
[ -f tools/models.sha256 ] || die "缺 tools/models.sha256：先运行 bash tools/gen_model_hashes.sh 并确认清单与模型源一致"
cp tools/models.sha256 build/pack/tools/models.sha256
# 模型/国旗的默认下载源：以 `-` 开头的隐藏文件，仓库里 .gitignore 掉，只打进发布包载荷。
# 这样第三方装完就有默认源可用，而仓库正文/README/Release 说明里不出现源站名。
# 载荷是 gzip 压缩的 tar，明文 URL 不在包的可见部分（比直接写进脚本头更克制）。
for f in .model-cdn .flag-cdn; do
  if [ -f "tools/$f" ]; then
    cp "tools/$f" "build/pack/tools/$f"
    say "  已打进默认源 tools/$f（$(wc -c < "tools/$f" | tr -d ' ') 字节）"
  else
    say "  ⚠ 没有 tools/$f —— 发布包不带默认源，第三方首装要靠 --model-source 或已有资产"
  fi
done
# 安装器侧的另一条保险：即便包内没带默认源、用户也没给 --model-source，
# 换站点目录前也会沿用已有的 vendor/models、vendor/flags（见 run_header.sh 的 install_site）。
cp systemd/cyber-probe.service build/pack/systemd/
$PY tools/gen_config.py --stub --out build/pack/site/js/config.js

# 隐私约定：config.js 里不许出现域名/IP（这个站是公开的，装完在目标机上重生成也是同一约定）
if grep -Eq '[a-z0-9-]+\.(com|net|org|cn|io|xyz|top|de)\b|[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' build/pack/site/js/config.js; then
  grep -En '[a-z0-9-]+\.(com|net|org|cn|io|xyz|top|de)\b|[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' build/pack/site/js/config.js | head -3
  die "config.js 里出现了疑似域名/IP —— 隐私约定是「不落盘」，先查清楚再打包"
fi
say "  站点 $(find build/pack/site -type f | wc -l) 个文件；config.js 是空占位（安装时在目标机上重生成）"
VERSION="$(date +%Y%m%d%H%M)-$(git rev-parse --short HEAD 2>/dev/null || echo nogit)"
printf '%s\n' "$VERSION" > build/pack/VERSION

say "== 2/5 打 tar 载荷 =="
( cd build/pack && find . -type f | sort | tar czf ../payload.tgz -T - )
du -h build/payload.tgz | sed 's/^/  /'

say "== 3/5 拼出单文件包 =="
STAMP="$(date +%Y%m%d-%H%M%S)"    # 带秒：同一分钟连打两次不会静默覆盖（发布资产同名但内容不同最容易看错）
mkdir -p dist
OUT="dist/cyber-probe-$STAMP.run"
cat tools/run_header.sh build/payload.tgz > "$OUT"
chmod +x "$OUT"
# 再留一份稳定名字的副本：README 里的 `releases/latest/download/cyber-probe.run` 靠它
cp -f "$OUT" dist/cyber-probe.run
chmod +x dist/cyber-probe.run

say "== 4/5 自检 =="
# 头里必须有项目名（对外发布口径：这个项目叫 cyber-probe）
if ! grep -q 'cyber-probe' tools/run_header.sh; then
  die "run_header.sh 里没有项目名（对外口径：cyber-probe）"
fi
if ! bash "$OUT" --help >/dev/null 2>&1; then
  die "包自检失败：bash $OUT --help 退出码非 0"
fi
# --help 在解包之前就 exit 0，测不到内嵌脚本；再跑一遍不碰系统的 selftest
if ! bash "$OUT" selftest >/tmp/cyber-probe-pack-selftest.log 2>&1; then
  tail -30 /tmp/cyber-probe-pack-selftest.log >&2 || true
  die "包自检失败：bash $OUT selftest 退出码非 0"
fi
bash "$OUT" --help | head -3 | sed 's/^/  /'
say "  产出 $OUT（$(du -h "$OUT" | cut -f1)）  版本 $VERSION"

say "== 5/5 生成 sha256 =="
# 发布资产必须带校验和：README/do_update 会在执行前校验。
# 稳定名 cyber-probe.run 是 releases/latest 用的，时间戳名也一并留一份。
if command -v sha256sum >/dev/null 2>&1; then
  ( cd dist && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256" && sha256sum cyber-probe.run > cyber-probe.run.sha256 )
elif command -v shasum >/dev/null 2>&1; then
  ( cd dist && shasum -a 256 "$(basename "$OUT")" > "$(basename "$OUT").sha256" && shasum -a 256 cyber-probe.run > cyber-probe.run.sha256 )
else
  die "找不到 sha256sum/shasum，无法生成校验和"
fi
say "  dist/cyber-probe.run.sha256"
say "  在服务器上: sudo bash $OUT install --yes"
