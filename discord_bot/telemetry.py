# telemetry.py
# Why: webapp -> bridge の 1 回のリクエストを 1 本のトレースとしてつなぐ（ADR-036）。
#      OTEL_EXPORTER_OTLP_ENDPOINT が無ければ何もしない（本番の挙動を変えない）。
#      宛先・プロトコルは OTEL_EXPORTER_OTLP_* の標準の環境変数で決まる。
import logging
import os

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.asgi import OpenTelemetryMiddleware
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from quart import Quart, request

REDACTED = "[redacted]"
logger = logging.getLogger(__name__)


def _redact(span, *parts: str) -> None:
    """URL の一部を含む属性を丸ごと伏せる。

    /confirm/<token> の token や /callback の OAuth code が URL に入るので、
    テレメトリの保存先に残さない。どの属性名に URL が入るかは計装のバージョンと
    semconv の設定で変わるため、名前ではなく値で探す。
    """
    if not span.is_recording():
        return
    parts = tuple(p for p in parts if p and p != "/")
    for key, value in dict(span.attributes or {}).items():
        if isinstance(value, str) and any(p in value for p in parts):
            span.set_attribute(key, REDACTED)


def _server_request_hook(span, scope) -> None:
    # 最初のスパン名は生のパス入り（"GET /confirm/<実際の token>"）。ルートに当たらない 404 などは
    # before_request で付け直されないので、ここでメソッドだけにしておく
    if span.is_recording() and scope.get("type") == "http":
        span.update_name(scope.get("method", "HTTP"))
    _redact(
        span,
        scope.get("path", ""),
        scope.get("raw_path", b"").decode("latin-1"),
        scope.get("query_string", b"").decode("latin-1"),
    )


async def _client_request_hook(span, request_info) -> None:
    url = request_info.url
    _redact(span, url.path, url.raw_path.decode("ascii"), url.query.decode("ascii"))


def setup_telemetry(app: Quart, exporter: SpanExporter | None = None) -> TracerProvider | None:
    """Quart アプリと httpx を計装する。送り先が無ければ None を返して何もしない。"""
    if exporter is None:
        if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip():
            return None
        try:
            exporter = OTLPSpanExporter()
        except Exception:
            # 設定の誤りでトレースが作れなくても、webapp は止めない
            logger.exception("OpenTelemetry disabled: failed to create OTLP exporter")
            return None

    provider = TracerProvider(resource=Resource.create({"service.name": "discord_webapp"}))
    provider.add_span_processor(BatchSpanProcessor(exporter))

    app.asgi_app = OpenTelemetryMiddleware(
        app.asgi_app,
        tracer_provider=provider,
        server_request_hook=_server_request_hook,
        # WebSocket の 1 通ごとにスパンを作らない（/ws/hyouibana は長く張りっぱなし）
        exclude_spans=["receive", "send"],
    )

    @app.before_request
    async def _name_span_by_route() -> None:
        # スパン名は生のパスではなくルートのテンプレート（"GET /confirm/<token>"）にする
        if request.url_rule is not None:
            span = trace.get_current_span()
            span.update_name(f"{request.method} {request.url_rule.rule}")
            span.set_attribute("http.route", request.url_rule.rule)

    # 送信する全リクエストに traceparent を付ける（bridge 側でトレースをつなぐ）
    HTTPXClientInstrumentor().instrument(
        tracer_provider=provider,
        async_request_hook=_client_request_hook,
    )
    return provider
