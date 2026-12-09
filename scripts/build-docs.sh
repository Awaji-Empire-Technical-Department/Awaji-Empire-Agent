#!/bin/bash
# build-docs.sh
# ADR・機能仕様の一覧（README）を Another Mood で docs/mood/ から生成する
#
# 使い方（リポジトリのどこからでも可）:
#   bash scripts/build-docs.sh
#
# 前提: mood（`uv tool install another-mood`、1.2.0 以上）
#
# 書き換えるファイル:
#   docs/adr/README.md、docs/adr/<NNN-NNN>/README.md、docs/features/README.md

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT

cd "$ROOT"
MOOD_OUT_DIR="$OUT/output" MOOD_SITE_DIR="$OUT/site" mood build docs/mood --strict

GEN="$OUT/output/default"
STAGE="$OUT/stage"
# mood が各ページの先頭に置くアンカー行（<a id=...>）は GitHub 上では不要なので落とす
stage() { mkdir -p "$STAGE/$(dirname "$2")"; sed '/^<a id=/d' "$1" > "$STAGE/$2"; }

stage "$GEN/index.md" docs/adr/README.md
for page in "$GEN"/adr_blocks/*.md; do
    stage "$page" "docs/adr/$(basename "$page" .md)/README.md"
done
stage "$GEN/features.md" docs/features/README.md

# YAML に書き忘れた ADR・機能仕様は一覧から黙って消えるので、ディスクと突き合わせる
errors=0
for f in docs/adr/[0-9]*-[0-9]*/[0-9]*.md docs/features/FEATURE_*.md; do
    if ! grep -qF "]($(basename "$f"))" "$STAGE/$(dirname "$f")/README.md" 2>/dev/null \
        && ! grep -qF "](./$(basename "$f"))" "$STAGE/$(dirname "$f")/README.md" 2>/dev/null; then
        echo "error: $f が docs/mood/contents/ の YAML にありません" >&2
        errors=1
    fi
done
# YAML の file が実在するか（リンク切れ）
while IFS=: read -r readme target; do
    dir="$(dirname "${readme#"$STAGE"/}")"
    if [ ! -e "$dir/${target#./}" ]; then
        echo "error: $dir/${target#./} がありません（YAML の file を確認）" >&2
        errors=1
    fi
done < <(grep -oE '\]\((\./)?[A-Za-z0-9_-]+\.md\)' -r "$STAGE" | sed -E 's/\]\((.*)\)$/\1/')
[ "$errors" -eq 0 ] || exit 1

# 検査が通ってから書き戻す（途中で止まって一部だけ書き換わるのを防ぐ）
cp -r "$STAGE/docs/." docs/

echo "updated: docs/adr/README.md docs/adr/*/README.md docs/features/README.md"
