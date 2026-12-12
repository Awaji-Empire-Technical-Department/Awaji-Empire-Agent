# ADR-038: ADR・機能仕様の一覧を Another Mood で生成する

- **ステータス**: 提案中
- **作成日**: 2026-12-09
- **作成者**: Wanyaldee
- **ブランチ**: `Wanyaldee/Another-Mood-Rewrite`

---

## 背景 (Context)

Issue #152。ADR と機能仕様の一覧は、各ファイルのメタデータを手で写していた。

- `docs/adr/README.md`（ディレクトリ別インデックス）
- `docs/adr/<NNN-NNN>/README.md`（一覧表と概要）
- `docs/features/README.md`（機能一覧）

写し間違いと更新漏れが溜まっていた。今回、ADR 本文と突き合わせて見つかったものは次のとおり。

- ADR-028 が `021-030/README.md` の一覧表にも概要にも無かった。
- ADR-002〜005・009〜011・013・014・029・034〜036 で、一覧のステータスが本文と違っていた（例: ADR-010 は一覧で「実装済み」、本文で「提案中 (Proposed) / 実装済 (Implemented)」）。
- ADR-004〜006・009・010・022・027・030 で、一覧の題が本文と違っていた。

## 決定事項 (Decision)

[Another Mood](https://github.com/watanabe-kf1983/another-mood)（`mood` CLI、1.2.0）で、YAML のデータから一覧ページを生成する。

1. `docs/mood/` に Another Mood のプロジェクトを置く。
   - `contents/adrs.yaml`: ブロック（10 件ごとのディレクトリ）と ADR のメタデータ（題・ステータス・作成日・ファイル名）。ブロックの概要（README の「## 概要」）もここに置く。
   - `contents/features.yaml`: 機能仕様のファイル名と概要。
   - `definition/templates/`: `index.md`（`docs/adr/README.md`）、`adr_block.md`（各ディレクトリの README）、`features.md`（`docs/features/README.md`）。
2. `scripts/build-docs.sh` で `mood build --strict` を一時ディレクトリに出力し、各 README に書き戻す。
3. ADR 本文と機能仕様の本文は対象外。一覧だけを生成する。
4. CI（`.github/workflows/ci.yml`）に `docs` ジョブを足す。PR で `scripts/build-docs.sh` を実行し、README に差分が出たら失敗させる。master の Ruleset「Master」の必須チェックに `Docs (mood build)` を足し、通らない PR はマージできないようにする。
5. 一覧の値は ADR 本文に揃えた。ただし ADR-013・029 のステータスは本文の欄に Markdown のリンクを含むため、一覧の表記を残した。
6. 既存データの抜き出しは Antigravity（Gemini 4 Neon）が行い、Claude Code がスキーマ・テンプレート・スクリプトを書いて差分を確認した。

### 理由

`mood build` の出力先は `.another-mood/<project>/output/default/` で、ページのパスはデータ上の位置（`/adr_blocks/031-040` → `adr_blocks/031-040.md`）から決まる。README の場所には直接出せないため、スクリプトで書き戻す。

```bash
OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT

cd "$ROOT"
MOOD_OUT_DIR="$OUT/output" MOOD_SITE_DIR="$OUT/site" mood build docs/mood --strict

GEN="$OUT/output/default"
STAGE="$OUT/stage"
# mood が各ページの先頭に置くアンカー行（<a id=...>）は GitHub 上では不要なので落とす
stage() { mkdir -p "$STAGE/$(dirname "$2")"; sed '/^<a id=/d' "$1" > "$STAGE/$2"; }
...
# YAML に書き忘れた ADR・機能仕様は一覧から黙って消えるので、ディスクと突き合わせる
for f in docs/adr/[0-9]*-[0-9]*/[0-9]*.md docs/features/FEATURE_*.md; do
...
[ "$errors" -eq 0 ] || exit 1

# 検査が通ってから書き戻す（途中で止まって一部だけ書き換わるのを防ぐ）
cp -r "$STAGE/docs/." docs/
```

- `mktemp -d` と `MOOD_OUT_DIR`: 既定の `.another-mood/` をリポジトリに作らない。中間出力は書き戻した後に要らない。
- `--strict`: 警告（存在しない参照など）でもビルドを失敗させる。
- `$STAGE` に全部作ってから最後に `cp`: 書き戻しの途中で失敗すると、一部の README だけが新しくなる。`set -e` と合わせて、ビルドか検査が失敗したら README は 1 つも書き換えない。
- `sed '/^<a id=/d'`: `mood` はページ先頭にリンク先用の `<a id>` を出す。README 同士のリンクは手書きの相対パスなので使わない。`grep -v` は残る行が無いと終了コード 1 を返し、`set -e` で止まるため使わない。
- ディスクとの突き合わせ: 手で書いていた頃は、README を再生成して行が消えることは無かった。生成にすると、YAML に書き忘れた ADR が黙って一覧から消える。ディスク上の ADR ファイルがすべて一覧にあるか、YAML の `file` が実在するかを、書き戻す前に検査する。`mood build --strict` はリンク先のファイルの有無を見ない。

一覧表のセルは次のように書く。

```jinja2
| [ADR-{{ adr.id | safe }}]({{ adr.file | as_url }}) | {{ adr.title | replace("|", "\\|") | safe }} | {{ adr.status | replace("|", "\\|") | safe }} | {{ adr.date | default("—") | safe }} |
```

- `| safe`: `mood` は `{{ }}` の出力の ASCII 記号をすべてバックスラッシュでエスケープする。表示は同じだが、README のソースが `2026\-02\-21` のように読みにくくなる。値は自分たちで書いた YAML なので外す。
- `replace("|", "\\|")`: `safe` にすると、値の中の `|` が表の列を分けてしまう。これだけはエスケープする。`in_cell` は `safe` の後でもう一度エスケープするため使わない。
- `default("—")`: ADR-009・010・011・014 は本文に作成日が無い。今までの一覧と同じく「—」を出す。
- ADR ごとの概要は持たず、ブロック単位の Markdown（`summary`）にした。001-010 などの概要は「ADR-001〜004」のようにまとめて書いてあり、ADR ごとに分けると中身を書き換えることになる。

CI の `docs` ジョブは次のとおり。

```yaml
  docs:
    name: Docs (mood build)
    if: github.event_name == 'pull_request'
    ...
      - run: uv tool install another-mood==1.2.0
      - run: scripts/build-docs.sh
      - name: Check generated READMEs are committed
        run: |
          if [ -n "$(git status --porcelain)" ]; then
```

- `if: github.event_name == 'pull_request'`: `ci.yml` は CD（`deploy.yml`）からも `workflow_call` で呼ばれる。master に入るものは PR で検査済みなので、デプロイの前にもう一度動かす意味が無い。一覧の生成し忘れでデプロイが止まることも避ける。
- `another-mood==1.2.0` で固定: `mood` の新しい版で出力の書式が変わると、YAML を触っていない PR まで失敗する。上げるときは `sbdb.yaml` の `minimum_version` と一緒に上げ、README を作り直す。
- `git diff --exit-code` ではなく `git status --porcelain`: 新しいブロック（`041-050/`）の README は未追跡ファイルとして出るので、`git diff` では見えない。
- スクリプト自体の検査（YAML の書き忘れ・リンク切れ）は、`scripts/build-docs.sh` の終了コードでそのまま CI を失敗させる。
- 必須チェックにする: 一覧が古くても Bot の動作には影響しない。ただ、マージを通すと一覧と本文の食い違いがまた溜まり、後から気付いて直す手間が今回のように大きくなる。保守のために、マージの時点で止める。

## 選択肢 (Alternatives Considered)

| 案 | 採らなかった理由 |
|----|----------------|
| ADR 本文の冒頭を読んで一覧を作る自前スクリプト | 本文の書式（ステータスの欄、題の書き方）が ADR ごとに揃っておらず、パーサーが例外だらけになる。データを YAML に出す方が、食い違いが目に見える |
| CI が README を作り直してコミットする | PR のブランチに bot がコミットを積むと、手元のブランチと食い違う。書き込み権限のトークンも要る |
| `mood build` の出力（`.another-mood/`）をそのまま公開し、README は消す | GitHub 上で `docs/adr/` を開いたときに一覧が見えなくなる |
| ADR 本文も Another Mood の prose として `docs/mood/contents/` に移す | 全 ADR のパスとリンクが変わる。今回の目的（一覧の食い違いをなくす）には要らない |

## 影響 (Consequences)

### ポジティブ

- 一覧の値が 1 か所（`docs/mood/contents/*.yaml`）になる。ADR を足すときに直すのは YAML 1 ファイル。
- `mood build --strict` がスキーマ（必須項目・型）を検査する。スクリプトが、YAML の書き忘れとリンク切れを検査する。
- `docs/adr/README.md` のディレクトリ構成のツリーも、YAML のブロックから生成する。

### ネガティブ・トレードオフ

- ADR を書く人は `mood`（Python 3.12 以上）を入れる必要がある。
- README を直接編集しても、次に `scripts/build-docs.sh` を実行すると上書きされる。README 冒頭の運用ルールに書いた。
- YAML と ADR 本文の題・ステータスは、まだ二重に持っている。本文を直したら YAML も直す必要がある。CI が見るのは「YAML と README が合っているか」だけで、YAML と ADR 本文の食い違いは検査しない。
- `docs/adr/README.md` の「最終更新」の行を消した。生成のたびに日付を手で直す運用と合わないため。履歴は git で見る。

## 検証

`mood build docs/mood --strict`（出力先は一時ディレクトリ）:

```
Build successfully completed at 22:48:28.
```

`scripts/build-docs.sh` を 2 回続けて実行し、2 回目で差分が増えないことを確認した。

失敗するはずの入力で検査が働くことを、リポジトリの `docs/` と `scripts/` をコピーした一時ディレクトリで確認した。どちらも README は書き換わらなかった。

ADR-038 を `adrs.yaml` から消した場合:

```
Build successfully completed at 22:51:29.
error: docs/adr/031-040/038-docs-index-another-mood.md が docs/mood/contents/ の YAML にありません
exit=1
```

`features.yaml` の `FEATURE_LOBBY.md` を `FEATURE_LOBBYY.md` にした場合:

```
Build successfully completed at 22:51:30.
error: docs/features/FEATURE_LOBBY.md が docs/mood/contents/ の YAML にありません
error: docs/features/FEATURE_LOBBYY.md がありません（YAML の file を確認）
exit=1
```

- 生成前後の README の差分を 1 行ずつ確認した（変わったのは上の背景に挙げた題・ステータス・ADR-028 と、運用ルールの文だけ）。ADR-028 の概要は本文の決定事項と照らした。
  Verified-by: Claude Opus 5.5 (AI agent), 2026-12-09

- 生成した一覧の全 38 件と機能仕様 8 件を、ADR 本文・ファイル名と照らした。題とファイル名は全件一致。ステータスは ADR-013・029 以外の 36 件が一致（2 件は決定事項 5 のとおり）。日付は ADR-005 だけ本文が「2026-02-25（更新: 2026-02-25）」で、一覧は作成日だけ。
  Verified-by: Antigravity (Gemini 4 Neon, AI agent), 2026-12-09

Reviewed-by: Claude Opus 5.5（ecc:code-reviewer）。書き戻しが途中で止まる問題と、YAML の書き忘れが黙って消える問題の指摘を受けて、上の検査を足した。

- **Operation:** Ruleset「Master」（id 12949665）の必須チェックに `Docs (mood build)` を追加
  **Intent:** 必須チェックが `Python (pytest)`・`Rust (cargo test)`・`Docs (mood build)` の 3 つになり、他のルールは変わらない
  **Target:** GitHub リポジトリ設定（master の Ruleset）
  **Run by:** Claude Opus 5.5 (AI agent), 2026-12-09

  変更前の設定を取得し、`required_status_checks` に 1 件足しただけであることを差分で確かめてから送った。

  ```
  $ gh api -X PUT repos/Awaji-Empire-Technical-Department/Awaji-Empire-Agent/rulesets/12949665 --input ruleset-after.json -q '.rules[] | select(.type=="required_status_checks") | .parameters.required_status_checks[].context'
  Python (pytest)
  Rust (cargo test)
  Docs (mood build)
  ```

  Verified-by: Claude Opus 5.5 (AI agent), 2026-12-09 — 返ってきた Ruleset で必須チェックが上の 3 つになっていることを確認した。戻すときは `Docs (mood build)` の行を消して同じ API で送る。

**検証していないもの**

- GitHub 上での表示。PR のプレビューで確認する。

## 関連ドキュメント

- Issue #152
- [Another Mood](https://github.com/watanabe-kf1983/another-mood)
- [ADR の運用ルール](../README.md)
