# tests/test_telemetry.py
# telemetry.py のテスト（ADR-036）
# - 送り先が無ければ計装しない
# - webapp のスパンと httpx のスパンが 1 本のトレースにつながる
# - URL の token・クエリがスパンの属性に残らない
import os
import sys

import httpx
import pytest
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from quart import Quart

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from telemetry import REDACTED, setup_telemetry  # noqa: E402

SECRET_TOKEN = 'tok-SECRET-1234'
SECRET_QUERY = 'code=OAUTH-SECRET'


@pytest.fixture
def traced_app():
    app = Quart(__name__)

    @app.route('/confirm/<token>')
    async def confirm(token: str):
        # bridge 呼び出しの代わり。つながらない宛先でも、クライアントのスパンは作られる
        async with httpx.AsyncClient(timeout=1.0) as client:
            try:
                await client.get(f'http://127.0.0.1:9/events/participant/by-token/{token}?{SECRET_QUERY}')
            except httpx.HTTPError:
                pass
        return 'ok'

    exporter = InMemorySpanExporter()
    provider = setup_telemetry(app, exporter=exporter)
    yield app, provider, exporter
    HTTPXClientInstrumentor().uninstrument()


def test_disabled_without_endpoint(monkeypatch):
    monkeypatch.delenv('OTEL_EXPORTER_OTLP_ENDPOINT', raising=False)
    app = Quart(__name__)
    original = app.asgi_app
    assert setup_telemetry(app) is None
    assert app.asgi_app == original


async def test_spans_are_linked_and_redacted(traced_app):
    app, provider, exporter = traced_app

    resp = await app.test_client().get(f'/confirm/{SECRET_TOKEN}?{SECRET_QUERY}')
    assert resp.status_code == 200
    provider.force_flush()

    spans = exporter.get_finished_spans()
    server = next(s for s in spans if s.name == 'GET /confirm/<token>')
    client = next(s for s in spans if s.kind.name == 'CLIENT')

    # 1 本のトレースにつながっている（client は server の子孫）
    assert client.context.trace_id == server.context.trace_id

    # token もクエリも、どのスパンのどの属性にも残っていない
    for span in spans:
        assert SECRET_TOKEN not in span.name
        for key, value in span.attributes.items():
            assert SECRET_TOKEN not in str(value), (span.name, key)
            assert 'OAUTH-SECRET' not in str(value), (span.name, key)
    assert REDACTED in server.attributes.values()


async def test_unmatched_path_does_not_leak_into_span_name(traced_app):
    # ルートに当たらない（before_request で名前が付け直されない）リクエスト
    app, provider, exporter = traced_app

    resp = await app.test_client().get(f'/no-such-route/{SECRET_TOKEN}')
    assert resp.status_code == 404
    provider.force_flush()

    for span in exporter.get_finished_spans():
        assert SECRET_TOKEN not in span.name
        for value in span.attributes.values():
            assert SECRET_TOKEN not in str(value)
