#!/usr/bin/env bash
# 从本机已下载的 vendor/models/*.js 生成模型哈希清单（tools/models.sha256）。
#
# 模型本体许可不允许随仓库/发布包分发，所以清单只记录哈希；安装时 fetch_models.sh
# 按清单校验 CDN 下载的文件。维护者在确认模型来源可信后运行本脚本，把生成的清单提交。
#
# 用法：
#   bash tools/gen_model_hashes.sh [模型目录]
#   bash tools/gen_model_hashes.sh --check    # 只检查清单是否覆盖全部本地模型
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/vendor/models"
OUT="$ROOT/tools/models.sha256"
CHECK=0
for a in "$@"; do
  case "$a" in
    --check) CHECK=1 ;;
    -*) echo "未知参数：$a" >&2; exit 2 ;;
    *) SRC="$a" ;;
  esac
done
[ -d "$SRC" ] || { echo "✗ 模型目录不存在：$SRC" >&2; exit 1; }
sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | awk '{print $1}';
  elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | awk '{print $1}';
  else echo "✗ 找不到 sha256sum/shasum" >&2; exit 1; fi
}
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
n=0
for f in "$SRC"/*.js; do
  [ -f "$f" ] || continue
  id="$(basename "$f" .js)"
  printf '%s  %s.mjs\n' "$(sha256_of "$f")" "$id" >> "$tmp"
  n=$((n + 1))
done
sort -k2 "$tmp" -o "$tmp"
if [ "$n" = 0 ]; then
  echo "✗ $SRC 下没有 .js 模型；先生成/下载模型再跑" >&2
  exit 1
fi
if [ "$CHECK" = 1 ]; then
  if diff -q "$OUT" "$tmp" >/dev/null 2>&1; then
    echo "✓ 清单与 $SRC 一致（$n 个）"
    exit 0
  fi
  echo "✗ 清单与 $SRC 不一致：请重跑 bash tools/gen_model_hashes.sh" >&2
  diff "$OUT" "$tmp" | head -10 >&2 || true
  exit 1
fi
cp "$tmp" "$OUT"
echo "✓ 写入 $OUT（$n 个模型）"
