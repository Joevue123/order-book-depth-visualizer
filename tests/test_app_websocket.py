"""Full-flow test: a real Flask app (with flask-sock) running in a
background thread, a real WebSocket client connecting over loopback, and
simulated Alpaca trade/quote handlers (no real Alpaca connection — that's
the one piece mocked, same as every other project in this portfolio that
depends on a paid external feed). Everything else — the WS transport, the
broadcast fan-out, the JSON message shape — is exercised for real.
"""
import json
import threading
import time
from types import SimpleNamespace

import pytest
import requests
from werkzeug.serving import make_server

import alpaca_stream
import app as app_module

PORT = 5099
BASE_URL = f"http://127.0.0.1:{PORT}"
WS_URL = f"ws://127.0.0.1:{PORT}"


@pytest.fixture(scope="module", autouse=True)
def running_server():
    server = make_server("127.0.0.1", PORT, app_module.app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    for _ in range(50):
        try:
            if requests.get(f"{BASE_URL}/health", timeout=1).status_code == 200:
                break
        except requests.ConnectionError:
            pass
        time.sleep(0.1)
    else:
        raise RuntimeError("test server did not start in time")

    yield
    server.shutdown()


@pytest.fixture(autouse=True)
def clean_state():
    alpaca_stream.books.clear()
    with app_module._lock:
        app_module._connections.clear()
    yield


def test_health_endpoint():
    resp = requests.get(f"{BASE_URL}/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"


def test_websocket_receives_initial_snapshot():
    from websockets.sync.client import connect

    with connect(f"{WS_URL}/ws/AAPL") as ws:
        initial = json.loads(ws.recv(timeout=5))
        assert initial["ticker"] == "AAPL"
        assert initial["levels"] == []
        assert initial["bid"] is None


def test_websocket_receives_broadcast_after_simulated_trade():
    from websockets.sync.client import connect

    with connect(f"{WS_URL}/ws/MSFT") as ws:
        json.loads(ws.recv(timeout=5))  # discard initial snapshot

        on_quote = alpaca_stream.make_quote_handler(app_module.broadcast_state)
        on_trade = alpaca_stream.make_trade_handler(app_module.broadcast_state)

        import asyncio
        asyncio.run(on_quote(SimpleNamespace(symbol="MSFT", bid_price=399.95, ask_price=400.05)))
        asyncio.run(on_trade(SimpleNamespace(symbol="MSFT", price=400.05, size=75)))

        quote_update = json.loads(ws.recv(timeout=5))
        trade_update = json.loads(ws.recv(timeout=5))

        assert quote_update["bid"] == 399.95
        assert trade_update["levels"][0]["buy_vol"] == 75


def test_two_clients_on_different_tickers_are_isolated():
    from websockets.sync.client import connect

    with connect(f"{WS_URL}/ws/AAPL") as ws_aapl, connect(f"{WS_URL}/ws/MSFT") as ws_msft:
        json.loads(ws_aapl.recv(timeout=5))
        json.loads(ws_msft.recv(timeout=5))

        on_trade = alpaca_stream.make_trade_handler(app_module.broadcast_state)
        import asyncio
        asyncio.run(on_trade(SimpleNamespace(symbol="AAPL", price=190.00, size=10)))

        aapl_update = json.loads(ws_aapl.recv(timeout=5))
        assert aapl_update["ticker"] == "AAPL"
        assert aapl_update["levels"][0]["total_vol"] == 10

        with pytest.raises(TimeoutError):
            ws_msft.recv(timeout=0.5)


def test_api_state_endpoint(monkeypatch):
    on_trade = alpaca_stream.make_trade_handler(app_module.broadcast_state)
    import asyncio
    asyncio.run(on_trade(SimpleNamespace(symbol="NVDA", price=120.00, size=200)))

    resp = requests.get(f"{BASE_URL}/api/state/NVDA")
    assert resp.status_code == 200
    data = resp.json()
    assert data["levels"][0]["total_vol"] == 200
