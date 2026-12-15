# ADR 031–040: 保守・セキュリティ整備

このディレクトリには、リポジトリの保守・セキュリティ整備に関する Architecture Decision Record が収録されています。

## 一覧

| No. | タイトル | ステータス | 日付 |
|-----|---------|-----------|------|
| [ADR-031](031-remove-token-txt-and-unused-files.md) | token.txt フォールバックの全廃と不要ファイルの削除 | 採用 | 2026-11-01 |
| [ADR-032](032-webapp-oauth-state-ws-auth-cors-bridge-user.md) | Webapp の OAuth state 検証・WebSocket 認証・CORS 撤去と database_bridge の非 root 化 | 採用 | 2026-11-01 |
| [ADR-033](033-production-nginx-update-1-30.md) | 本番 VM の nginx 更新（nginx 1.30.x の脆弱性修正への追随） | 採用 | 2026-11-19 |
| [ADR-034](034-zabbix-monitoring-introduction.md) | Zabbix による監視基盤の導入（構成・DB・公開方法） | 提案中（下書き。導入前） | 2026-11-05 |
| [ADR-035](035-opentelemetry-introduction.md) | OpenTelemetry の導入（Zabbix 8.0 と並行し、役割を分ける） | 提案中（下書き。導入前） | 2026-11-06 |
| [ADR-036](036-opentelemetry-app-tracing.md) | webapp と database_bridge を OpenTelemetry で計装する（トレース） | 提案中（実装済み・本番未投入） | 2026-12-06 |
| [ADR-037](037-ci-cd-split.md) | CI/CD を分ける（PR で CI、マージで CD） | 提案中 | 2026-12-06 |
| [ADR-038](038-docs-index-another-mood.md) | ADR・機能仕様の一覧を Another Mood で生成する | 提案中 | 2026-12-09 |
| [ADR-039](039-stream-comment-off-stream-lock.md) | 配信外の | 提案中 | 2026-12-12 |

## 概要

- **ADR-031**: `routes/lobby.py`・`routes/tournament.py` が `token.txt` のみを読んでいた ADR-023 の移行漏れを修正し、Bot トークンの取得元を `DISCORD_TOKEN` に統一。未使用の `config.py.example`・`main.py`・`db_repair.py` 等を削除し、`.env.example` のギルド ID キーを `DISCORD_GUILD_ID` に修正。
- **ADR-032**: ログイン CSRF 対策として OAuth2 `state` を検証。`/ws/hyouibana` を未ログインなら 401 で拒否。不要な `cors(allow_origin="*")` と `quart-cors` 依存を削除。`database_bridge.service` を `User=devuser` に変更。
- **ADR-033**: nginx 1.30.x の脆弱性修正（1.30.7 など）を受けて本番 VM の nginx を更新した。更新後は nginx.org の `conf.d/` しか読まず、リポジトリの設定（`sites-enabled` 前提）が読み込まれておらず、本番の nginx は経路外だった可能性が高いことが判明（`deploy.sh` との食い違いは未解決）。1.24.0（Ubuntu 標準）から 1.30.7（nginx.org stable）へ配布元ごと切り替えた。
- **ADR-034**（下書き）: INC-001 を受け、「前提の崩れ」を監視するために Zabbix を導入する。Proxmox 上の専用の非特権 LXC に、Zabbix 専用の MariaDB を同居させる。Web UI は LAN 内のみ。エージェントは PSK で暗号化。Grafana は残し、通知は Zabbix に一本化。Zabbix のバージョンは 8.0 LTS（2026-11-06 に決定）。詳細は [docs/monitoring/](../../monitoring/README.md)。
- **ADR-035**（下書き）: Zabbix を置き換えず、OpenTelemetry を並行して入れる。専用の非特権 LXC にコア版 OTel Collector と Prometheus 2.45 を置き、Proxmox VE 9 の Metric Server（OpenTelemetry）から送る（段階 1）。アプリ層ゲストの Collector（段階 2）、アプリの計装・Zabbix 8.0 の APM は後の段階。
- **ADR-036**（下書き）: 段階 3 の一部。webapp（Quart）と database_bridge（axum）をトレースで計装し、`traceparent` で 1 本のトレースにつなぐ。`OTEL_EXPORTER_OTLP_ENDPOINT` が無ければ何もしない。URL の token・OAuth の code はスパンに残さない。保存先と Bot の計装は未定。
- **ADR-037**（下書き）: 形骸化していた `python-package.yml` を削除し、PR で Python（pytest）と Rust（cargo test）を回す `ci.yml` を作る。`deploy.yml`（CD）は `ci.yml` を呼んで、テストが通ったときだけデプロイする。
- **ADR-038**（下書き）: ADR・機能仕様の一覧（各 README）を、Another Mood で `docs/mood/` の YAML から生成する。`scripts/build-docs.sh` で書き戻す。ADR 本文と食い違っていた題・ステータスと、抜けていた ADR-028 を直した。
- **ADR-039**（下書き）: Issue #154 の 1 番。配信者（`TARGET_USER_ID`）が VC にいる間だけ `#配信コメント` に書けるようにし、退室して 5 分たったら自動でロックする。`/stream_comments` で手動開閉。`mass_mute` が `@everyone` の overwrite を丸ごと置き換えてロックを外していたため、`PermissionService` の書き込みを「現在値に期待値を重ねる」形に変えた。
