# ADR 021–030: イベントシステム・インフラ整備

このディレクトリには、イベント参加フォームシステムの構築、運用自動化、インフラ整備に関する Architecture Decision Record が収録されています。

## 一覧

| No. | タイトル | ステータス | 日付 |
|-----|---------|-----------|------|
| [ADR-021](021-event-form-system.md) | イベント参加フォームシステム | 採用 | 2026-05-24 |
| [ADR-022](022-event-deadline-scheduler-session-toggle.md) | イベント締切自動処理・部制トグルUI | 採用 | 2026-05-25 |
| [ADR-023](023-discord-token-dotenv-migration.md) | Discord Bot トークン管理を token.txt から .env へ移行 | 採用 | 2026-05-28 |
| [ADR-024](024-event-form-guild-bypass-share.md) | イベントフォーム回答側のギルドチェック緩和・回答リンク共有ボタン | 採用 | 2026-06-14 |
| [ADR-025](025-survey-collaborators-response-delete-checkin.md) | スタッフ共同編集 / 回答削除 / 当日モード（チェックイン） | 採用 | 2026-06-14 |
| [ADR-026](026-event-form-guild-nonmember-dashboard-block.md) | ギルド未加入者のダッシュボード流入防止 | 採用 | 2026-06-14 |
| [ADR-027](027-webapp-xss-and-secret-key-hardening.md) | Webダッシュボードの格納型XSS修正とセッション署名鍵の必須化 | 採用 | 2026-07-23 |
| [ADR-028](028-docker-compose-dev-environment.md) | Docker Compose による開発環境の再現 | 採用 | 2026-09-22 |
| [ADR-029](029-production-kernel-update-cve-2026-99999.md) | 本番サーバのカーネル更新（CVE-2026-99999 対応） | 採用（CVE 未解消・追加対応待ち） | 2026-10-28 |
| [ADR-030](030-domain-registrar-transfer-to-cloudflare.md) | awajiempire.net のレジストラをお名前.com から Cloudflare Registrar へ移管 | 採用 | 2026-10-28 |

## 概要

- **ADR-021**: Discord 上でイベント参加フォームを完結させるシステムの設計（フォーム生成・応募受付・管理 UI）。
- **ADR-022**: イベント締切日時の自動処理スケジューラーと、部ごとの参加受付トグル UI の追加。
- **ADR-023**: Bot トークンを平文ファイル管理から `.env` + `python-dotenv` による環境変数管理へ移行し、セキュリティを強化。
- **ADR-024**: イベントフォームの回答フローのみギルド加入チェックを緩和（オフ会集計の取りこぼし防止）し、回答リンク共有ボタンを追加。DM は応募内容の控えとして位置づけ。
- **ADR-025**: スタッフ共同編集（ユーザー名検索でフォーム管理権限を共有）、回答の本人/管理者削除、オフ会当日の受付（チェックイン）モードを追加。
- **ADR-026**: ADR-024 の副作用で生じた、ギルド未加入者がフォーム回答後にダッシュボードへ流入できる不具合を修正。加入状態をセッションに保持し、ダッシュボード側でサーバーガード（403）＋回答完了画面のボタン無効化で対処。
- **ADR-027**: セキュリティレビューで発見した Webダッシュボードの格納型XSS（表示名・称号名を経路とする）を、fetch 由来値の `innerHTML` 描画箇所へ `escapeHtml` を適用して修正。あわせてセッション署名鍵 `SECRET_KEY` のフォールバックを廃し必須化（未設定なら起動失敗）。
- **ADR-028**: 本番と同じ Ubuntu 24.04 ベースで `mariadb` と `app` の 2 サービスを `docker-compose.yml` に定義し、開発環境を再現できるようにした。`database_bridge`・`bot.py`・`webapp.py` は同一コンテナ内で起動し、アプリケーションコードは変更しない。
- **ADR-029**: Linux カーネルの脆弱性 CVE-2026-99999（CVSS 9.3, AV:L）を受けて本番 VM を `apt full-upgrade` と再起動で更新した。ただし Ubuntu 24.04 の修正版（6.8.0-149）はまだ出ておらず、CVE は未解消。
- **ADR-030**: お名前.com を運営する GMO の別サービスでセキュリティインシデントが起きたことを受け、レジストラを Cloudflare に移管して DNS・Tunnel と一元化した。お名前.com のアカウントは削除。

> **Note:** 031 以降は [`031-040/`](../031-040/README.md) を参照してください。
