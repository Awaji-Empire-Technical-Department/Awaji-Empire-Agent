# ADR {{ id[:3] | safe }}–{{ id[4:] | safe }}: {{ title | safe }}

{{ intro | safe }}

## 一覧

| No. | タイトル | ステータス | 日付 |
|-----|---------|-----------|------|
{% for adr in adrs %}
| [ADR-{{ adr.id | safe }}]({{ adr.file | as_url }}) | {{ adr.title | replace("|", "\\|") | safe }} | {{ adr.status | replace("|", "\\|") | safe }} | {{ adr.date | default("—") | safe }} |
{% endfor %}

## 概要

{{ summary | safe }}
