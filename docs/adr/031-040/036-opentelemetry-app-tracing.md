# ADR-036: webapp と database_bridge を OpenTelemetry で計装する（トレース）

- **ステータス**: 提案中（実装済み・本番未投入）
- **作成日**: 2026-12-06
- **作成者**: Wanyaldee
- **ブランチ**: `Wanyaldee/OpenTelemetry-Setup`

---

## 背景 (Context)

[ADR-035](035-opentelemetry-introduction.md) の段階 3（[導入手順](../../monitoring/opentelemetry-setup.md) 9 章）。webapp（Quart）→ database_bridge（axum）→ MariaDB という 1 回のリクエストを、1 本のトレースとして見られるようにしたい。INC-001 のような 502 のとき、どこで止まったかを時刻つきで追うため。

計装前の状態:

- bridge は `tracing` と `tower-http`（`trace` feature）を依存に持ち、`tower_http=debug` のフィルタも書いてあったが、`TraceLayer` はどこにも付いていなかった。
- webapp から bridge への呼び出しは `httpx.AsyncClient` で、`services/bridge_client.py`・`routes/*.py`・`webapp.py` の十数か所でその場で作っている。
- webapp の URL には秘密が入るものがある。`/confirm/<token>`（ログインなしで参加者の確認ページを開く鍵）と、`/callback?code=...&state=...`（OAuth）。bridge にも `/events/participant/by-token/{token}` がある。

決めずに残したこと: トレースの保存先（Tempo・Jaeger など）。16 GB のホストに足せるかを見積もってから決める（手順書 9 章）。アプリ側は OTLP で送るだけなので、保存先が決まらなくても実装はできる。

範囲は webapp と bridge だけ。Bot（discord.py）の Gateway 接続状態のメトリクスは次の PR にする。

## 決定事項 (Decision)

- **送り先を環境変数で決め、無ければ何もしない。** 両方とも、`OTEL_EXPORTER_OTLP_ENDPOINT` が無ければ計装しない。本番に入れても、`.env` に 1 行足すまで挙動は変わらない。想定する値は、アプリ層ゲストの Collector（エージェント）の `http://127.0.0.1:4318`。
- **プロトコルは OTLP/HTTP（protobuf）にそろえる。** 両方の SDK が、この環境変数に `/v1/traces` を付けて送る。
- **bridge**: `src/telemetry.rs` を足し、`main.rs` で `tracing-opentelemetry` のレイヤーと `TraceLayer` を付ける。受け取った `traceparent` を親にする。
- **webapp**: `telemetry.py` を足し、`webapp.py` で `setup_telemetry(app)` を呼ぶ。ASGI ミドルウェアでサーバースパンを作り、`httpx` を全体で計装して、bridge への全リクエストに `traceparent` を付ける。
- **URL に入る秘密をスパンに残さない。** スパン名はルートのテンプレートにし、URL を含む属性は `[redacted]` に置き換える。

## 根拠 (Reason)

### bridge: ルートのテンプレートをスパン名にし、受け取った traceparent を親にする

```rust
pub fn make_span<B>(req: &Request<B>) -> Span {
    let route = req
        .extensions()
        .get::<MatchedPath>()
        .map_or("unmatched", MatchedPath::as_str);
    let span = tracing::info_span!(
        "request",
        otel.name = %format!("{} {}", req.method(), route),
        otel.kind = "server",
        http.request.method = %req.method(),
        http.route = route,
    );
    let parent = global::get_text_map_propagator(|p| p.extract(&HeaderExtractor(req.headers())));
    let _ = span.set_parent(parent);
    span
}
```

- `MatchedPath`（`/events/participant/by-token/{token}`）で、`req.uri().path()` ではない: 生のパスだと、参加者の token やロビーの passcode がスパン名に入り、認証のない保存先に残る。`Router::layer` はルートごとにレイヤーを掛ける（axum 0.8.9 の `routing/mod.rs` の `layer` で `path_router.layer(...)` を確認）ので、レイヤーの中で `MatchedPath` が取れる。どのルートにも当たらない 404 は `"unmatched"` になる。
- `info_span!` で、`TraceLayer` の既定の `DEBUG` ではない: 既存の `EnvFilter` が `database_bridge=info` なので、`DEBUG` のスパンはフィルタで落ちて OTel のレイヤーまで届かない。
- `let _ = span.set_parent(...)`: `traceparent` が無いリクエスト（Bot からの呼び出しや curl）は、そのまま新しいトレースとして扱う。エラーにしない。

```rust
    let app = database_bridge::api::create_router(pool).layer(
        TraceLayer::new_for_http()
            .make_span_with(telemetry::make_span)
            .on_request(())
            .on_response(()),
    );
```

- `on_request(())` と `on_response(())`: 既存のフィルタに `tower_http=debug` があるので、既定のままだと、リクエストごとに 2 行の DEBUG ログが journald に増える。`on_failure` は既定（5xx で ERROR）のまま残す。トレースでエラーのスパンが分かるようにするため。結果として、5xx のときだけ journald に ERROR が 1 行増える。
- `create_router` ではなく `main.rs` で付ける: `create_router` の形を変えない。

```rust
    dotenvy::dotenv().ok();
    let tracer_provider = telemetry::init_provider().unwrap_or_else(|e| {
        eprintln!("⚠️ OpenTelemetry disabled: {e}");
        None
    });
```

- `?` ではなく `unwrap_or_else` で、トレースなしで起動を続ける: トレースは無くても困らない機能で、`OTEL_EXPORTER_OTLP_*` の書き間違いで bridge が止まると、ダッシュボードが全部落ちる。`eprintln!` なのは、この時点では tracing がまだ初期化されていないから（journald には残る）。webapp の `setup_telemetry` も、exporter が作れなければログを出して `None` を返す。
- `init_provider` は、空の値（`OTEL_EXPORTER_OTLP_ENDPOINT=`）も未設定として扱う: webapp の `os.getenv(...).strip()` と判定をそろえ、片方だけが有効になる状態を作らない。

- `.env` を tracing の初期化より**前**に読むように順番を入れ替えた: 前の順番のままだと、手元で `cargo run` したときに `.env` の `OTEL_EXPORTER_OTLP_ENDPOINT` が効かない。本番の unit は `EnvironmentFile=/Awaji-Empire-Agent/discord_bot/.env` で起動前に読むので、順番は関係ない。
- クレートは `opentelemetry` / `opentelemetry_sdk` / `opentelemetry-otlp` 0.33、`tracing-opentelemetry` 0.34、`opentelemetry-http` 0.33。`tracing-opentelemetry` 0.34 は `opentelemetry` 0.33 に依存していて、`cargo tree -i opentelemetry` で 1 つのバージョンにそろっていることを確かめた。どれも `default-features = false` で `trace` だけを有効にし、使わないメトリクスとログの部品を入れない。
- `reqwest-blocking-client`: `opentelemetry_sdk` 0.33 の `BatchSpanProcessor` は専用のスレッドで送るので、tokio のランタイムをブロックしない。

### webapp: URL を含む属性を、名前ではなく値で探して伏せる

```python
def _redact(span, *parts: str) -> None:
    if not span.is_recording():
        return
    parts = tuple(p for p in parts if p and p != "/")
    for key, value in dict(span.attributes or {}).items():
        if isinstance(value, str) and any(p in value for p in parts):
            span.set_attribute(key, REDACTED)
```

- 属性名（`http.url`・`http.target`・`url.full` など）を並べないで、値で探す: どの名前に URL が入るかは、計装のバージョンと `OTEL_SEMCONV_STABILITY_OPT_IN` で変わる。名前を並べると、バージョンを上げたときに漏れ始めても気づけない。
- `p != "/"` で除く: `/` を除かないと、トップページへのリクエストで `/` を含む属性（URL 全部）が伏せられてしまう。トップページの URL に秘密は入らない。
- 伏せるのは属性の値の全体: 一部だけ置き換えると、エンコードの違い（`%2F` など）で残る部分が出る。サーバーのフックには `path`（デコード済み）と `raw_path`（未デコード）の両方を渡している。

```python
    @app.before_request
    async def _name_span_by_route() -> None:
        if request.url_rule is not None:
            span = trace.get_current_span()
            span.update_name(f"{request.method} {request.url_rule.rule}")
            span.set_attribute("http.route", request.url_rule.rule)
```

- Quart は ASGI の scope に `route` を入れないので、ミドルウェアは生のパス入りの名前（`GET /confirm/<実際の token>`）でスパンを作る。そこで `_server_request_hook` でいったん `GET` だけにし、ルーティングが終わった `before_request` で、`/confirm/<token>` のようなテンプレートに付け直す。ルートに当たらない 404 は `before_request` が呼ばれないので、`GET` のまま残る（テスト `test_unmatched_path_does_not_leak_into_span_name`）。属性を伏せても、どのエンドポイントだったかは分かる。

```python
    app.asgi_app = OpenTelemetryMiddleware(
        app.asgi_app,
        tracer_provider=provider,
        server_request_hook=_server_request_hook,
        exclude_spans=["receive", "send"],
    )
```

- `app.asgi_app` を包む: 本番は `app.run()`（Hypercorn）で起動していて、Quart の `__call__` は `asgi_app` を呼ぶので、起動方法を変えずに済む。
- `exclude_spans=["receive", "send"]`: `/ws/hyouibana` は長く張りっぱなしで、既定のままだと WebSocket の 1 通ごとに子スパンができる。
- `tracer_provider` をグローバルに登録しないで渡す: テストで、プロセスに 1 回しか設定できないグローバルを汚さない。

```python
    HTTPXClientInstrumentor().instrument(
        tracer_provider=provider,
        async_request_hook=_client_request_hook,
    )
```

- クライアントごとではなく全体で計装する: `httpx.AsyncClient` を作っている所が十数か所あり、1 つずつ付けると、新しく作った所で付け忘れる。
- 依存は `opentelemetry-sdk` / `opentelemetry-exporter-otlp-proto-http` 1.46.1、`opentelemetry-instrumentation-asgi` / `opentelemetry-instrumentation-httpx` 0.67b1。`pyproject.toml` のほかの依存にそろえて `==` で固定した。gRPC の exporter は `grpcio` が重いので使わない。

## 選択肢 (Alternatives Considered)

| 選択肢 | 採否 | 理由 |
|---|---|---|
| `opentelemetry-instrument` コマンドでの自動計装（Python） | 不採用 | systemd の `ExecStart` を変える必要がある。Quart は自動計装の対象に入っていない |
| `opentelemetry-instrumentation-asgi` の `excluded_urls` で `/confirm` と `/callback` を計装しない | 不採用 | 秘密が入る URL を、ルートを足すたびに手で並べることになる。外したルートは 502 のときに追えない |
| SpanProcessor で書き出す前に属性を消す | 不採用 | Python SDK の `ReadableSpan` の属性は読み取り専用で、内部の属性を書き換えることになる |
| bridge の OTLP を gRPC（`tonic`）で送る | 不採用 | webapp と同じ HTTP にそろえ、Collector の受け口を 4318 だけにする |
| sqlx のクエリを子スパンにする | 後回し | sqlx 0.8 はクエリをイベントとして出し、スパンにはしない。MariaDB の時間は、bridge のスパンの長さに含まれる |

## 影響 (Consequences)

### ポジティブ

- `.env` に `OTEL_EXPORTER_OTLP_ENDPOINT` を 1 行足すだけで、webapp → bridge のトレースが届く。外せば元に戻る。
- 秘密の入った URL をトレースに残さないことを、テストで確かめられる。

### ネガティブ・トレードオフ

- 依存が増える（Rust 5 クレート・Python 4 パッケージと、それぞれの推移的な依存）。
- **プロセスの終了時にスパンを送り切らない。** bridge は `SdkTracerProvider::shutdown` を呼ばない。webapp も同じ。止める直前の数秒分のスパンは失われる。止める直前のトレースが要るようになったら、axum の graceful shutdown と一緒に入れる。
- bridge のスパンの中で、DB の時間とそれ以外を分けられない（sqlx のスパンが無いため）。
- 5xx のとき、bridge の journald に `tower_http` の ERROR が 1 行増える。
- webapp と bridge は同じ `discord_bot/.env` を読むので、`OTEL_EXPORTER_OTLP_ENDPOINT` は 2 つまとめてしか入れ切りできない。サービス名はコードで決めているので、`.env` に `OTEL_SERVICE_NAME` を書かない（書くと両方が同じ名前になるおそれがある）。
- httpx は全体で計装するので、webapp から discord.com への呼び出しにも `traceparent` が付き、trace ID が Discord に渡る。trace ID 自体に秘密は入っていない。Discord へのクライアントスパンの URL の属性も `[redacted]` になる。
- Bot（discord.py）は計装していない。Bot から bridge への呼び出しは、bridge 側に親のないトレースとして出る。

## 検証 (Verification)

`cargo build`（`database_bridge/`。`src/main.rs` と `src/lib.rs` を touch してから実行）:

```
   Compiling database_bridge v0.3.0 (/home/subgo/orca/workspaces/Awaji-Empire-Agent/OpenTelemetry-Setup/database_bridge)
    Finished `dev` profile [unoptimized + debuginfo] target(s) in 1.85s
```

`cargo test`（`database_bridge/`）:

```
   Compiling database_bridge v0.3.0 (/home/subgo/orca/workspaces/Awaji-Empire-Agent/OpenTelemetry-Setup/database_bridge)
    Finished `test` profile [unoptimized + debuginfo] target(s) in 1.18s
     Running unittests src/lib.rs (target/debug/deps/database_bridge-f171c6146f6eaaf3)
running 8 tests
test db::models::tests::test_parse_questions_types ... ok
test db::models::tests::test_question_count_empty ... ok
test db::models::tests::test_question_count_invalid_json_returns_zero ... ok
test db::models::tests::test_survey_response_parse_answers ... ok
test db::models::tests::test_question_count_valid ... ok
test lobby::game_link::tests::test_format_invalid_ip ... ok
test lobby::game_link::tests::test_format_valid_ip ... ok
test telemetry::tests::make_span_continues_incoming_traceparent ... ok
test result: ok. 8 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
     Running unittests src/main.rs (target/debug/deps/database_bridge-9b689da4f3120ecd)
running 0 tests
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
   Doc-tests database_bridge
running 0 tests
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
```

`uv run pytest -q`（`discord_bot/`）:

```
.............................................                            [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/discord/player.py:30
  /home/subgo/orca/workspaces/Awaji-Empire-Agent/OpenTelemetry-Setup/discord_bot/.venv/lib/python3.12/site-packages/discord/player.py:30: DeprecationWarning: 'audioop' is deprecated and slated for removal in Python 3.13
    import audioop

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
45 passed, 1 warning in 1.79s
```

`audioop` の警告は discord.py のもので、この変更の前からある。

`tests/test_telemetry.py` が伏せる処理を見ていることの確認（`_redact` を何もしない関数に差し替えて実行）:

```
E               AssertionError: ('GET', 'http.url')
tests/test_telemetry.py:69: AssertionError
1 failed, 1 passed, 1 warning in 1.09s
```

伏せなければ、httpx のクライアントスパンの `http.url` に token が残る。

`test_unmatched_path_does_not_leak_into_span_name` が名前の付け直しを見ていることの確認（`_server_request_hook` を `_redact` だけにして実行）:

```
        assert resp.status_code == 404
>           assert SECRET_TOKEN not in span.name
E           AssertionError: assert 'tok-SECRET-1234' not in 'GET /no-suc...-SECRET-1234'
```

Reviewed-by: ecc:code-reviewer（Claude のサブエージェント）, 2026-12-06。CRITICAL・HIGH なし。MEDIUM 3 件（トレースの設定誤りで bridge・webapp が起動しない、空の環境変数の判定の食い違い、ルートに当たらないパスがスパン名に残る）は上のとおり直した。

### 未検証

- **webapp と bridge を別のプロセスで動かし、`traceparent` がヘッダーで渡って 1 本のトレースになること。** テストは、webapp の中（サーバースパンと httpx のスパン）と、bridge の中（`traceparent` からの親の取り出し）を別々に見ているだけ。bridge は MariaDB が無いと起動しないため、手元では通していない。アプリ層ゲストに Collector（手順 7）を入れたあと、`debug` exporter の出力で、両方のスパンの trace ID がそろうことを確かめる。
- Collector に実際に届くこと（OTLP/HTTP の送信そのもの）。
- 本番の負荷での CPU・メモリの増え方。

## 関連ドキュメント

- [ADR-035](035-opentelemetry-introduction.md): OpenTelemetry の導入
- [導入手順](../../monitoring/opentelemetry-setup.md) 9 章
