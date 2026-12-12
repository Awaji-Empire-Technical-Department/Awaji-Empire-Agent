# Architecture Decision Records (ADR)

このディレクトリは、Awaji Empire Agent プロジェクトにおける重要なアーキテクチャ上の意思決定を記録します。

## ディレクトリ構成

```
docs/adr/
├── README.md          ← このファイル（インデックス・運用ルール）
├── TEMPLATE.md        ← 新規 ADR 作成用テンプレート
{% for block in adr_blocks %}
{% if loop.last %}└{% else %}├{% endif %}── {{ block.id | safe }}/           ← ADR-{{ block.id[:3] | safe }}〜{{ block.id[4:] | safe }}: {{ block.title | safe }}
{% if loop.last %} {% else %}│{% endif %}   └── README.md
{% endfor %}
```

## 運用ルール

### 1. 番号付けとディレクトリ

- ADR 番号は **連番** で採番する（例: ADR-024, ADR-025, …）
- **10件ごと**にディレクトリを切る
  - ADR-001〜010 → `001-010/`
  - ADR-011〜020 → `011-020/`
  - ADR-021〜030 → `021-030/`
  - ADR-031〜040 → `031-040/`（ADR-031 が発生したときに作成）
- 新しい 10件ブロックに入った際は、`docs/mood/contents/adrs.yaml` にブロックを足してから `scripts/build-docs.sh` を実行する（ディレクトリの `README.md` が作られる）

> 一覧（この README と各ディレクトリの `README.md`）は [Another Mood](https://github.com/watanabe-kf1983/another-mood) で `docs/mood/` から生成している。README を直接編集せず、`docs/mood/` を直して `scripts/build-docs.sh` を実行する。

### 2. 新規 ADR の作成手順

1. 次の番号を確認する（最新のディレクトリ内の最大番号 + 1）
2. `TEMPLATE.md` をコピーして `NNN-kebab-case-title.md` にリネーム
3. 対応するディレクトリ（`021-030/` など）に配置
4. `docs/mood/contents/adrs.yaml` に番号・題・ステータス・作成日・ファイル名と概要を追記する
5. `scripts/build-docs.sh` を実行して、一覧（この README と各ディレクトリの README）を作り直す

### 3. ステータスの種類

| ステータス | 意味 |
|-----------|------|
| 提案中 (Proposed) | 議論中・未確定 |
| 採用 (Accepted) | 採用が確定し実装済みまたは実装予定 |
| 承認済み (Approved) | レビュー・承認を経た確定済み |
| 廃止 (Deprecated) | 後続の ADR により置き換えられた |

### 4. ADR を書くタイミング

以下のような意思決定を行った際に記録する。

- アーキテクチャの新規採用・変更
- 技術スタックの選定・移行
- セキュリティ・運用上の重要な方針変更
- 既存設計の大幅な修正や廃止

### 5. ベストプラクティス

- **コンテキスト**: 「なぜこの決定が必要か」を明確に
- **根拠**: 他の選択肢と比較した理由
- **影響**: 後方互換性・パフォーマンス・メンテナンス性への影響を明記
- **関連 ADR**: 他の ADR との依存・関連性をリンク（`[ADR-XXX](../XXX-NNN/NNN-title.md)`）
- **図解**: 複雑なアーキテクチャは mermaid で図示
- **コード例**: 主要な実装ポイントを最小限のコード例で示す

### 6. 審査と承認フロー

1. **ドラフト作成**: ステータス = 「提案」
2. **ピアレビュー**: GitHub PR で技術的なフィードバック
3. **承認**: ステータス = 「承認済み」に変更
4. **実装**: 実装完了時にステータス = 「実装中 → 承認済み」に更新

---

## ディレクトリ別インデックス

| ディレクトリ | 範囲 | 概要 |
|------------|------|------|
{% for block in adr_blocks %}
{{- block | render("adr_block.md") -}}
| [{{ block.id | safe }}/]({{ (block.id ~ "/README.md") | as_url }}) | ADR-{{ block.id[:3] | safe }}〜{{ block.id[4:] | safe }} | {{ block.overview | replace("|", "\\|") | safe }} |
{% endfor %}
{{- features | render("features.md") }}
## 参考資料

- [ADR (Architecture Decision Record)](https://adr.github.io/) — 公式ガイド
- [Michael Nygard's ADR](https://github.com/adr/madr) — Markdown ADR フォーマット
- [本プロジェクト ADR 001](001-010/001-phase2-architecture-refactoring.md) — 最初の ADR 参照

---

**メンテナー**: Awaji Empire Technical Department
