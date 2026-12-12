# ADR-037: CI/CD を分ける（PR で CI、マージで CD）

- **ステータス**: 提案中
- **作成日**: 2026-12-06
- **作成者**: Wanyaldee
- **ブランチ**: `Wanyaldee/ci-cd-pr-ci-python-rust-cd`

---

## 背景 (Context)

Issue #149。ワークフローは 2 本あった。

- `python-package.yml`: master への push と PR で `uv sync --locked` → flake8 → pytest。flake8 が `discord_bot/.venv` まで検査して失敗し、pytest まで進んでいなかった。2026-12-06 の時点で全 run が failure で、結果は見られていなかった。
- `deploy.yml`（名前は「CI/CD Deploy」）: master / test への push で、self-hosted runner が Rust のビルド → rsync → `uv sync` → サービスの restart をする。テストは無い。

その結果、Rust の `cargo test` はどこでも動かず、テストを通らないコードがマージで本番に出ていた。

## 決定事項 (Decision)

1. `python-package.yml` を削除し、`.github/workflows/ci.yml`（CI）を作る。
   - トリガーは `pull_request`（→ master）と `workflow_call`。
   - `python` ジョブ: `uv sync --locked` → flake8（構文エラーと未定義名だけ。`--extend-exclude .venv`）→ `uv run pytest`。
   - `rust` ジョブ: `cargo test --locked`。`Swatinem/rust-cache` でビルドをキャッシュする。
   - どちらも GitHub ホストの `ubuntu-latest` で動かし、本番の self-hosted runner は使わない。
2. `deploy.yml` の名前を「CD」にし、最初に `test` ジョブとして `ci.yml` を呼ぶ。`deploy-production`・`deploy-test` は `needs: test` で、テストが落ちたらデプロイしない。
3. `test` ブランチへの push も、master と同じくテストを通してから `02sv-testenv` に出す。
4. master のブランチ保護で、CI の `Python (pytest)` と `Rust (cargo test)` の通過をマージの条件にする（リポジトリ設定。コード外）。

### 理由

- **sqlx の offline モード（`.sqlx/`）は要らない。** `database_bridge` は `query!` / `query_as!` マクロを使っていない（`sqlx::query` の実行時版だけ）。`DATABASE_URL` なしで `cargo test --locked` が通ることをローカルで確かめた。
- **デプロイ前にテストをもう一度通す。** PR で試したのはマージ前の状態で、マージ後の master は他の PR と合わさって違うことがある。テスト（数分）は、壊れたものを本番で restart するより安い。
- **再利用ワークフロー（`workflow_call`）にする。** CI と CD でテストの手順を 2 か所に書くと、片方だけ直してずれる。
- **flake8 は構文エラーと未定義名（E9,F63,F7,F82）だけ残す。** 以前の 2 回目の flake8（`--exit-zero`）は失敗にならず、誰も見ていなかったので削った。

## 選択肢 (Alternatives Considered)

| 選択肢 | 理由 |
|--------|------|
| CD でテストを回さず、PR の CI だけに頼る | マージ後の master の状態は試していない。ブランチ保護で「最新の master に追従」を必須にすれば近づくが、PR ごとに更新の手間が増える |
| CD のテストを self-hosted runner 上で回す | 本番機に CI の負荷とテスト用の依存を載せることになる |
| Python 3.12 以外もマトリクスで試す | 以前の CI も 3.12 だけで、増やす理由が今は無い |
| sqlx の offline モードを入れる | `query!` マクロを使っていないので不要 |

## 影響 (Consequences)

### ポジティブ

- PR で Python と Rust の両方のテストが動き、落ちていればマージできない（ブランチ保護の設定後）。
- テストが落ちた master は本番に出ない。

### ネガティブ・トレードオフ

- マージから本番反映までが、テストの分（数分）遅れる。
- 急ぎの修正でもテストを通す必要がある。
- 今後 `query!` マクロを使い始めたら、CI のビルドに DB か `.sqlx/` が要る。

## 関連ドキュメント

- Issue: #149
- ワークフロー: `.github/workflows/ci.yml`, `.github/workflows/deploy.yml`
