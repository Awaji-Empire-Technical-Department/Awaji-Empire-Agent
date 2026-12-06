# 教訓集 (Lessons Learned)

開発中に発生したミス・問題とその対策を記録する。二度と同じ過ちを繰り返さないために。

---

## LESSON-001: Jinja2 ネストループでの `loop` 変数スコープ上書き

- **発見日**: 2026-02-23
- **仕様書**: `docs/Specifications/bugfix-form-radio-name.md`
- **修正ブランチ**: `fix/form-radio-name-conflict`

### 何が起きたか

`form.html` のラジオボタンで、外側ループ（質問）の `loop.index0` を
内側ループ（選択肢）の中でそのまま使用していた。
Jinja2 ではネストした `{% for %}` の内側で `loop` 変数が**上書きされる**ため、
内側ループ内の `loop.index0` は「選択肢の番号」を指していた。

```jinja2
{% for q in questions %}          {# loop.index0 = 質問番号 (0,1,2...) #}
  {% for opt in q.options %}      {# loop が上書きされる！ #}
    <input name="q_{{loop.index0}}">  {# ← 実際は選択肢番号 (0,1,2...) #}
  {% endfor %}
{% endfor %}
```

### 影響

- 同じ質問の選択肢が異なる `name` グループに入り、複数同時選択が可能になる
- `checkLogic()` の質問インデックスマッピングが全崩壊 → 条件分岐が一切動かない
- 他の質問を選択すると、別の質問の選択状態が干渉される

### 正しい対処法

**外側ループで変数に保存してから使う**。`{% set %}` は内側ループで上書きされない。

```jinja2
{% for q in questions %}
  {% set q_idx = loop.index0 | string %}   {# ← 外側ループで保存 #}
  {% for opt in q.options %}
    <input name="q_{{q_idx}}">  {# ← q_idx は安全 ✅ #}
  {% endfor %}
{% endfor %}
```

### ルール

> **Jinja2 テンプレートで `{% for %}` をネストするとき、外側ループの `loop.*` は
> 必ず `{% set %}` で変数に保存してから内側ループ内で使用すること。
> `loop.index0` / `loop.index` / `loop.last` 等すべてに該当する。**

---

## LESSON-002: インライン JS/CSS は早期に外部ファイル化する

- **発見日**: 2026-02-23

#### 何が起きたか

`form.html` にインラインで `<script>` ブロックが埋め込まれていた。
バグ調査・修正の際にHTMLとロジックが混在していて可読性が低かった。

#### ルール

> テンプレートファイル内の `<script>` ブロックが**3関数以上 or 30行以上**になったら、
> `static/js/<page_name>.js` として分離すること。
> HTML には `<script src="...">` のみを残す。

---

## LESSON-003: sqlx で nullable カラムは必ず `Option<T>` で受ける

- **発見日**: 2026-02-25
- **ADR**: `docs/adr/005-phase3d-survey-response-fix.md § Phase 3-E`

#### 何が起きたか

`survey_responses.user_id` (BIGINT) を Rust 側で `i64` として定義していた。  
本番 DB に `user_id = NULL` のレコードが混入した際、sqlx がデコードに失敗して  
`GET /surveys/{id}/responses` が 500 エラーを返し、テキスト型回答が全件「回答なし」になった。

```text
error occurred while decoding column "user_id": unexpected null;
try decoding as an 'Option'
```

#### ルール

> **DB スキーマで `NOT NULL` 制約が明示されていないカラムは、  
> Rust 側のモデル型を必ず `Option<T>` で定義すること。**  
> `NOT NULL` が確実なカラムのみ non-Option で受けてよい。

---

## LESSON-004: 外部キー制約(FK Constraints)とデータ同期の不一致

- **発見日**: 2026-02-26
- **ADR**: `docs/adr/008-secure-lobby-system.md`

### 何が起きたか

Rust側で生成する `matchmaking_rooms` テーブルの `host_id` には、`user_networks(discord_id)` への外部キー制約が設定されていた。しかし、Python(Quart)での Discord OAuth ログイン時、DBへのユーザー登録が省略されていたため、初めてアクセスしたユーザーがロビーを作成しようとすると「外部キー制約違反（Error 1452）」で落ちる問題が起きた。

### 正しい対処法

Rustフロント側でロビー作成（`insert_room`）、参加（`upsert_member`）、権限譲渡（`transfer_host`）を行う直前に、`INSERT IGNORE INTO user_networks` で未登録ユーザーの暗黙的追加を行うヘルパー関数 `ensure_user_exists` を呼び出し解決した。

### ルール

> **外部キー制約がかかる処理を実装する場合、元のテーブルへの参照レコードが存在することを保証するライフサイクルを必ず設計・実装すること。事前に暗黙的登録（UPSERTやIGNORE等）で補うのが有効なパターンの一つ。**

---

## LESSON-005: Jinja2 内での Python 組み込み関数の使用不可

- **発見日**: 2026-02-26
- **ブランチ**: `feature/secure-lobby`

#### 何が起きたか

HTMLのJinja2テンプレートで型の厳密な比較を行うため `{% if str(m.get('user_id')) == str(user['id']) %}` と記述した結果、`UndefinedError: 'str' is undefined` が発生し `500 Internal Server Error` になった。Jinja2はPythonそのものではなく、組み込みの `str()` は利用できない。

#### 正しい対処法

Jinja2 の組み込みフィルター `|string` を用いて文字列変換を行う。

```jinja2
{% if m.get('user_id')|string == user['id']|string %}
```

#### ルール

> **Jinja2 テンプレートエンジン内で Python 組み込み関数 (`str()`, `int()`, `len()` 等) は使えないと認識せよ。必ずマニュアルで提供される Jinja Filters (`|string`, `|int`, `|length`) を使用すること。**

---

## LESSON-006: Jinja2 で `enumerate()` は使えない → `loop.index` / `loop.first` を使う

- **発見日**: 2026-05-18
- **ブランチ**: `feature/general-tournament`

#### 何が起きたか

`lounge.html` / `tournament.html` で順位表を表示するために `{% for i, s in enumerate(standings) %}` と書いた結果、`UndefinedError: 'enumerate' is undefined` が発生して 500 エラーになった。LESSON-005 と同根だが `enumerate()` は見落としやすいため別途記録する。

```jinja2
{# NG: enumerate はJinja2に存在しない #}
{% for i, s in enumerate(standings) %}
  <td>{{ i + 1 }}位</td>
  <tr class="{{ 'first' if i == 0 }}">
{% endfor %}

{# OK: loop 変数を使う #}
{% for s in standings %}
  <td>{{ loop.index }}位</td>
  <tr class="{{ 'first' if loop.first }}">
{% endfor %}
```

#### よく使うループ変数

| 変数 | 内容 |
|------|------|
| `loop.index` | 1始まりの連番 |
| `loop.index0` | 0始まりの連番 |
| `loop.first` | 最初の要素なら `True` |
| `loop.last` | 最後の要素なら `True` |

#### ルール

> **Jinja2 でインデックス付きループを書くときは `enumerate()` を使わず `loop.index` / `loop.index0` / `loop.first` を使うこと。**

---

## LESSON-007: deploy.yml が database_bridge を restart せず、Rustビルドが反映されない

- **発見日**: 2026-06-14
- **症状**: `Bridge API Error (GET .../surveys/10/collaborators): 404`（新規ルートが 404）
- **修正**: `.github/workflows/deploy.yml` の Restart Services に
  `sudo systemctl restart database_bridge.service` を追加（両ジョブ）

### 何が起きたか

CI/CD は `cargo build --release` で新バイナリを作り rsync するが、
`Restart Services` ステップは `discord_bot` / `discord_webapp` しか restart せず、
`setup-systemd.sh` も copy/enable/daemon-reload のみで restart を行わない。
結果、**動作中の database_bridge プロセスが古いバイナリのまま**となり、
新しく追加した API ルートが 404 を返した。

### 影響

- Rust 側の変更（新ルート・スキーマ対応）は deploy しても無反映。
  手動再起動かサーバ再起動でしか反映されず、長く潜在化していた。

### ルール

> **Rust(`database_bridge`)に変更を入れたら、deploy で必ず `database_bridge.service` を
> restart すること。依存サービス（bot/webapp）より先に bridge を再起動する。**
> sudoers では既に restart が許可済み（`infra/sudoers_deploy`）。ビルド成功＝反映ではない。

---

## LESSON-008: webapp 側 DM が token.txt 依存で送信されない（ADR-023 移行漏れ）

- **発見日**: 2026-06-14
- **症状**: 共同編集者の割り当て時など、webapp からの Discord DM が届かない
- **修正**: `routes/survey.py` / `routes/event.py` のトークン取得を
  `os.getenv('DISCORD_TOKEN')` 優先・`token.txt` フォールバックに変更し、
  `webapp.py` の `load_dotenv()` をブループリント import より前へ移動

### 何が起きたか

ADR-023 で Bot のトークンを `token.txt` から `.env` の `DISCORD_TOKEN` へ移行したが、
**webapp 側の `routes/*.py` は `token.txt` 読み込みのまま**だった。サーバーに token.txt が
存在しないため `DISCORD_BOT_TOKEN = None` となり、`NotificationService.send_dm_raw` が
「Bot token missing」で送信をスキップしていた（例外は出ず静かに失敗）。

加えて `webapp.py` では `from routes.survey import ...` が `load_dotenv()` より前にあり、
モジュール読込時の `os.getenv` が .env 反映前に評価される順序問題もあった
（systemd の EnvironmentFile があるため本番では顕在化しにくいが、ローカルで壊れる）。

### ルール

> **トークン等のシークレットは `.env`(DISCORD_TOKEN) を唯一の正とし、Bot だけでなく
> webapp の routes/services も同じ取得経路にすること。`token.txt` 依存を残さない。**
> モジュール読込時に env を参照するなら `load_dotenv()` を import より前に置く。

---

## LESSON-009: nginx.org 版への入れ替えで sites-enabled が読まれず、dashboard が nginx を通っていなかった

- **発見日**: 2026-12-06
- **症状**: 表面上の不具合はない。`infra/nginx-awaji.conf` で決めた /static/ 配信・/ws/ のタイムアウト延長が本番で効いていなかった
- **修正**: 設定を conf.d へシンボリックリンクで有効化し、Quart の待ち受けを 127.0.0.1 に変更。Tunnel のトークンを環境変数化

### 何が起きたか

nginx を nginx.org のリポジトリ版（1.30.x）へ入れ替えた時に、`/etc/nginx/nginx.conf` が nginx.org 版に置き換わった（たぶん 2026-11-19 の更新時）。
nginx.org 版の nginx.conf は `include /etc/nginx/conf.d/*.conf;` だけで、Debian 系の `sites-enabled/*` を読まない。
その結果、:80 で有効なのは `conf.d/default.conf`（初期ページ）だけになっていた。

一方で Cloudflare Tunnel（トークン方式、ingress はダッシュボード管理）は
`dashboard.awajiempire.net` → `http://192.168.50.68:5000` に向いていたため、nginx を通らず Quart に直接届いていた。
そのため画面は普通に動き、誰も気付かなかった。

確認に使ったコマンド:

```bash
grep -n include /etc/nginx/nginx.conf            # conf.d しか読んでいない
curl -sI -H 'Host: dashboard.awajiempire.net' http://127.0.0.1/   # 200, "Welcome to nginx!"
curl -sI http://127.0.0.1:5000/                  # 302 /login, server: hypercorn-h11
journalctl -u cloudflared | grep "Updated to new configuration"  # トークン方式でも ingress がログに出る
```

あわせて次の2点も見つかった。

- Quart が `0.0.0.0:5000` で待ち受けており、LAN から nginx を通さずに届く
- `cloudflared ... --token <トークン>` がコマンドライン引数にあり、`ps` や `systemctl status` で誰でも読める

### 対応

1. `/etc/nginx/conf.d/awaji-empire.conf` → `/Awaji-Empire-Agent/infra/nginx-awaji.conf` のシンボリックリンクを作成し、nginx を restart（実行中が 1.30.7、パッケージが 1.30.8 とずれていたため）。名前順で default.conf より先に読まれるので、:80 の既定サーバーになる
2. Tunnel のトークンを `/etc/default/cloudflared`（root:root 600）の `TUNNEL_TOKEN` に移し、unit の ExecStart から `--token` を外した。元の unit は `/root/cloudflared.service.bak`（600）
3. `webapp.py` の待ち受けを `WEBAPP_HOST`（既定 127.0.0.1）に変更。Docker はポート公開のため `docker-compose.yml` で 0.0.0.0 を渡す
4. Cloudflare ダッシュボードで dashboard の service を `http://192.168.50.68:80` に変更（3 のデプロイより先に行う）。
   最初は `http://localhost:80` にしたが、外からは 502 になり、リクエストはこのサーバーの cloudflared に届いていなかった。
   原因は、同じ Tunnel の connector が Proxmox ホストでも動いていたこと。リクエストがそちらへ回ると、
   localhost はそのホスト自身を指すため 502 になる。LAN の IP にしたら通った。
   **ingress の service に localhost を書くのは、connector がそのホストにしかないと確かめてからにする**
5. トークンは作業中に平文で表示されたため、ダッシュボードの Rotate token で作り直し、`/etc/default/cloudflared` を差し替えた。
   Proxmox ホストの connector も同じトークンで動いていたので、そちらも差し替えた。
   `cloudflared service install <TOKEN>` を使うと unit の引数に `--token` が戻るので使わない

### ルール

> **nginx のパッケージを入れ替えたら、`grep include /etc/nginx/nginx.conf` で読み込み先を確かめる。
> 設定ファイルは置いただけで有効とは限らない。`curl -H 'Host: <本番ドメイン>' http://127.0.0.1/` で、
> 実際にどの server が応えているかを確かめる。**
> Tunnel の ingress はトークン方式だとサーバーに設定ファイルがないので、
> `journalctl -u cloudflared | grep "Updated to new configuration"` で読む。
