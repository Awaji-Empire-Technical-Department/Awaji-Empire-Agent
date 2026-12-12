# 機能仕様ドキュメント (Features)

各コア機能の詳細仕様をまとめたディレクトリです。

> この一覧は `docs/mood/contents/features.yaml` から `scripts/build-docs.sh` で生成しています。直接編集しないでください。

| ドキュメント | 概要 |
| :--- | :--- |
{% for feature in this %}
| [{{ feature.file | safe }}](./{{ feature.file | as_url }}) | {{ feature.summary | replace("|", "\\|") | safe }} |
{% endfor %}

> 設計思想の全体像は [../DESIGN_PHILOSOPHY_WEBAPP.md](../DESIGN_PHILOSOPHY_WEBAPP.md)、
> システム構成は [../ARCHITECTURE.md](../ARCHITECTURE.md) を参照してください。
