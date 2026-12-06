// main.rs
// Why: HTTP サーバーエントリエントリポイント (IPC用)。
//      Phase 3-B では axum を使用してローカルのリクエストを受け付ける。

use database_bridge::{db::connection, telemetry};
use opentelemetry::trace::TracerProvider as _;
use std::net::SocketAddr;
use tower_http::trace::TraceLayer;
use tracing::{error, info};
use tracing_subscriber::{layer::SubscriberExt, util::SubscriberInitExt};

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    // .env 読み込み（OTEL_EXPORTER_OTLP_ENDPOINT を .env に書けるよう、tracing の初期化より前に読む）
    dotenvy::dotenv().ok();

    // トレースの送信（エンドポイント未設定なら None で、何も送らない。ADR-036）
    // 設定の誤りでトレースが作れなくても、bridge は止めない（tracing の初期化前なので eprintln）
    let tracer_provider = telemetry::init_provider().unwrap_or_else(|e| {
        eprintln!("⚠️ OpenTelemetry disabled: {e}");
        None
    });
    let otel_layer = tracer_provider
        .as_ref()
        .map(|p| tracing_opentelemetry::layer().with_tracer(p.tracer(telemetry::SERVICE_NAME)));

    // ロギング初期化（RUST_LOG 環境変数で制御）
    tracing_subscriber::registry()
        .with(
            tracing_subscriber::EnvFilter::from_default_env()
                .add_directive("database_bridge=info".parse()?)
                .add_directive("tower_http=debug".parse()?),
        )
        .with(tracing_subscriber::fmt::layer())
        .with(otel_layer)
        .init();

    info!("🚀 database_bridge starting...");

    // DB接続プールの作成
    let pool = match connection::create_pool().await {
        Ok(p) => p,
        Err(e) => {
            error!("❌ Failed to create DB pool: {}", e);
            std::process::exit(1);
        }
    };

    // 起動時のヘルスチェック
    if connection::health_check(&pool).await {
        info!("✅ Initial DB connection check passed.");
    } else {
        error!("❌ Initial DB health check failed.");
        std::process::exit(1);
    }

    // マイグレーションの自動実行
    info!("🔄 Running database migrations...");
    if let Err(e) = sqlx::migrate!("./migrations").run(&pool).await {
        error!("❌ Failed to run database migrations: {}", e);
        std::process::exit(1);
    }
    info!("✅ Database migrations applied successfully.");

    // ルーターの設定
    // on_request / on_response は () で止める: 既存の tower_http=debug で、リクエストごとのログが
    // journald に増えるのを避ける。5xx の on_failure（ERROR）は残し、スパンのエラーにも使う。
    let app = database_bridge::api::create_router(pool).layer(
        TraceLayer::new_for_http()
            .make_span_with(telemetry::make_span)
            .on_request(())
            .on_response(()),
    );

    // アドレスの設定 (デフォルト 127.0.0.1:7878)
    let addr = SocketAddr::from(([127, 0, 0, 1], 7878));
    info!("📡 Listening on {}", addr);

    let listener = tokio::net::TcpListener::bind(addr).await?;
    axum::serve(listener, app).await?;

    Ok(())
}
