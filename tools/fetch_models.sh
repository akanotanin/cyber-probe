#!/usr/bin/env bash
# 把 模型库的模块下载到本地（默认 vendor/models），让站点运行时不再访问第三方 CDN。
#
# 为什么是"安装时下载"而不是"放进仓库"：
#   模型库的许可允许在作品里用（可商用、免署名），但不允许再分发模型本体 ——
#   把文件提交进仓库、或让别人从你的仓库/发布包里拿，都算再分发。
#   所以仓库里只有脚本与 id 清单，下载发生在安装/构建这一步，产物只在你这台机器上。
#
# 用法：
#   bash tools/fetch_models.sh                # 下到 vendor/models（已存在且完整就跳过）
#   bash tools/fetch_models.sh /path/to/dir   # 指定目录（安装器用它往 webroot 里灌）
#   FORCE=1 bash tools/fetch_models.sh        # 重新下载
#   bash tools/fetch_models.sh --check        # 只检查不下载（退出码 0=齐了）
#   MODEL_HASHES=tools/models.sha256 bash tools/fetch_models.sh
#                                             # 按清单校验（有清单时默认就会校验）
#   REQUIRE_MODEL_HASHES=1 ...                # 清单缺失直接失败（发布/高安全环境用）
#
# 哈希清单格式与 sha256sum 一致：`<sha256>  <id>.mjs`。生成：bash tools/gen_model_hashes.sh
#
# 落盘用 .js 而不是 .mjs：不少服务器（nginx 默认 mime.types、部分 CDN）没有 .mjs 的 MIME 映射，
# 会按 application/octet-stream 返回，配合 nosniff 浏览器直接拒绝把模块执行掉 —— 整站就只剩自建道具。
#
# 失败不致命：拿不到的模型会被 js/world.js 的自建道具顶替，站点照常能玩。

set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | awk '{print $1}';
  elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | awk '{print $1}';
  else return 1; fi
}
hash_ok() {   # hash_ok <file> <id>：没有清单时视为通过（兼容旧部署）
  local file="$1" mid="$2" want got
  [ -f "$HASHES" ] || return 0
  want="$(awk -v n="$mid.mjs" '{ sub(/\r$/, ""); if ($2==n || $2=="*"n) {print $1; exit} }' "$HASHES")"
  [ -n "$want" ] || return 1
  got="$(sha256_of "$file")" || return 1
  [ "$want" = "$got" ]
}
# 模型源地址不写死在代码里：用环境变量 MODEL_CDN，或本机文件 tools/.model-cdn（不进库）。
# 没配置就跳过（站点会退回自建道具），不会把安装搞失败。
#
# ⚠⚠ 顺序要求（2026-12-03 修）：**先解析参数、再判断有没有源**。
#   反过来的话「无源」分支读的是包内默认目录 $ROOT/vendor/models，而安装器真正要
#   填充的是它传进来的 $stage/vendor/models —— 明明沿用好了也会被判成「空目录」。
FORCE="${FORCE:-0}"
CHECK_ONLY=0
DEST="$ROOT/vendor/models"
REQUIRE_HASHES="${REQUIRE_MODEL_HASHES:-0}"
HASHES="${MODEL_HASHES:-$ROOT/tools/models.sha256}"
for a in "$@"; do
  case "$a" in
    --check) CHECK_ONLY=1 ;;
    --require-hashes) REQUIRE_HASHES=1 ;;
    --hashes=*) HASHES="${a#--hashes=}" ;;
    -*) echo "未知参数：$a" >&2; exit 2 ;;
    *) DEST="$a" ;;
  esac
done

CDN="${MODEL_CDN:-}"
if [ -z "$CDN" ] && [ -f "$ROOT/tools/.model-cdn" ]; then
  CDN="$(head -1 "$ROOT/tools/.model-cdn" | tr -d '\r\n ')"
fi
if [ -z "$CDN" ]; then
  # ⚠ 没有源不等于成功：目标目录里已经齐了才算 OK。以前这里无条件 exit 0，
  #   安装器据此以为「资产到位」，升级完模型全丢却一声不吭（2026-12-02 实测）。
  have="$(ls -A "$DEST" 2>/dev/null | wc -l | tr -d ' ')"
  if [ "${have:-0}" != 0 ]; then
    echo "· 未配置模型源 → 沿用 $DEST 里已有的 $have 个文件（不重新下载）" >&2
    exit 0
  fi
  echo "✗ 未配置模型源（--model-source / MODEL_CDN / .model-cdn），且 $DEST 是空目录" >&2
  echo "  → 这次一个模型都没有，站点会用内置方块道具。补源后重跑 install 即可。" >&2
  exit 3
fi
case "$CDN" in */) ;; *) CDN="$CDN/" ;; esac

if [ "$REQUIRE_HASHES" = 1 ] && [ ! -f "$HASHES" ]; then
  echo "✗ 要求模型哈希校验，但找不到清单：$HASHES" >&2
  exit 1
fi
if [ -f "$HASHES" ]; then
  echo "· 模型哈希清单：$HASHES" >&2
else
  echo "· 未配置模型哈希清单（$HASHES）→ 只做 createAsset 检查" >&2
fi

# id 清单只认两处：js/model-ids.js（道具）与 js/dog.js（看门狗）。
# 安装包里的目录布局是 <包>/site/js/...，仓库里是 <仓>/js/...，两个都认。
SRC="$ROOT"
[ -f "$SRC/js/model-ids.js" ] || SRC="$ROOT/site"
if [ ! -f "$SRC/js/model-ids.js" ]; then
  echo "✗ 找不到 js/model-ids.js（$ROOT 与 $ROOT/site 下都没有）" >&2; exit 1
fi
ids="$(grep -oE "^[[:space:]]*'[a-z0-9-]+'," "$SRC/js/model-ids.js" | tr -d " ',\t")"
dog="$(grep -oE "farm-dog-[a-z0-9]+" "$SRC/js/dog.js" | head -1)"
[ -n "$dog" ] && ids="$ids
$dog"
ids="$(printf '%s\n' "$ids" | sed '/^$/d' | sort -u)"
total="$(printf '%s\n' "$ids" | wc -l | tr -d ' ')"

[ -d "$DEST" ] || mkdir -p "$DEST" || { echo "✗ 建不了目录 $DEST" >&2; exit 1; }

ok=0; skip=0; fail=0; failed=""
# ⚠ curl 是原生二进制：Windows 上不认 MSYS 的 /c/... 绝对路径，所以先 cd 进目标目录、只用相对文件名
cd "$DEST" || { echo "✗ 进不了 $DEST" >&2; exit 1; }
for id in $ids; do
  f="$id.js"
  if [ "$FORCE" != "1" ] && [ -s "$f" ] && grep -q 'createAsset' "$f" 2>/dev/null; then
    if [ -f "$HASHES" ] && ! hash_ok "$f" "$id"; then
      rm -f "$f"          # 旧文件与清单不符：删掉重下，别把可疑文件留在站点里
    else
      skip=$((skip+1)); ok=$((ok+1)); continue
    fi
  fi
  [ "$CHECK_ONLY" = "1" ] && { fail=$((fail+1)); failed="$failed $id"; continue; }
  if curl -fsS --max-time 40 --retry 2 -A 'cyber-probe/1.x (self-hosted farm)' -o "$f.part" "$CDN$id.mjs" 2>/dev/null \
     && [ -s "$f.part" ] && grep -q 'createAsset' "$f.part"; then
    if [ -f "$HASHES" ] && ! hash_ok "$f.part" "$id"; then
      echo "  ✗ $id 哈希与清单不符（$HASHES）" >&2
      rm -f "$f.part"; fail=$((fail+1)); failed="$failed $id"; continue
    fi
    mv "$f.part" "$f"; ok=$((ok+1))
  else
    rm -f "$f.part"; fail=$((fail+1)); failed="$failed $id"
  fi
done

if [ "$CHECK_ONLY" = "1" ]; then
  if [ "$fail" -eq 0 ]; then echo "✓ 模型齐了（$total 个，$DEST）"; exit 0; fi
  echo "✗ 缺 $fail/$total 个：$failed" >&2; exit 1
fi

echo "模型：$ok/$total 就位（新下载 $((ok-skip))，已存在 $skip，失败 $fail）→ $DEST"
if [ "$fail" -gt 0 ]; then
  echo "  失败的：$failed" >&2
  echo "  （不影响可玩性：这些道具会退回自建模型；联网后重跑本脚本即可补上）" >&2
  exit 1
fi
