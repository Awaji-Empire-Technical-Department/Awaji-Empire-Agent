// telemetry.rs
// Why: webapp -> bridge の 1 回のリクエストを 1 本のトレースとしてつなぐ（ADR-036）。
//      OTEL_EXPORTER_OTLP_ENDPOINT が無ければ何も送らない（本番の挙動を変えない）。

use axum::extract::MatchedPath;
use axum::http::Request;
use opentelemetry::global;
use opentelemetry_http::HeaderExtractor;
use opentelemetry_otlp::SpanExporter;
use opentelemetry_sdk::{propagation::TraceContextPropagator, trace::SdkTracerProvider, Resource};
use tracing::Span;
use tracing_opentelemetry::OpenTelemetrySpanExt;

pub const SERVICE_NAME: &str = "database_bridge";

/// OTLP/HTTP で送る TracerProvider を作る。エンドポイントが未設定なら None。
/// 宛先・プロトコルは OTEL_EXPORTER_OTLP_* の標準の環境変数で決まる。
pub fn init_provider() -> Result<Option<SdkTracerProvider>, opentelemetry_otlp::ExporterBuildError> {
    // 空文字も未設定として扱う（webapp の os.getenv と同じ判定にそろえる）
    if std::env::var("OTEL_EXPORTER_OTLP_ENDPOINT").map_or(true, |v| v.trim().is_empty()) {
        return Ok(None);
    }
    let exporter = SpanExporter::builder().with_http().build()?;
    let provider = SdkTracerProvider::builder()
        .with_resource(Resource::builder().with_service_name(SERVICE_NAME).build())
        .with_batch_exporter(exporter)
        .build();
    global::set_text_map_propagator(TraceContextPropagator::new());
    Ok(Some(provider))
}

/// TraceLayer 用。受け取った traceparent を親にしたサーバースパンを作る。
/// スパン名は生のパスではなくルートのテンプレートを使う（/participant/by-token/{token} の
/// トークンなどを、テレメトリの保存先に残さないため）。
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
    // 親が無い・不正な traceparent なら新しいトレースとして続ける
    let _ = span.set_parent(parent);
    span
}

#[cfg(test)]
mod tests {
    use super::*;
    use opentelemetry::trace::{TraceContextExt, TracerProvider as _};
    use tracing_subscriber::layer::SubscriberExt;

    #[test]
    fn make_span_continues_incoming_traceparent() {
        global::set_text_map_propagator(TraceContextPropagator::new());
        let provider = SdkTracerProvider::builder().build();
        let subscriber = tracing_subscriber::registry()
            .with(tracing_opentelemetry::layer().with_tracer(provider.tracer("test")));

        let req = Request::builder()
            .uri("/lobby/rooms/abc")
            .header("traceparent", "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01")
            .body(())
            .unwrap();

        let trace_id = tracing::subscriber::with_default(subscriber, || {
            make_span(&req).context().span().span_context().trace_id()
        });
        assert_eq!(trace_id.to_string(), "4bf92f3577b34da6a3ce929d0e0e4736");
    }
}
