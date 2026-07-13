"""Flask + flask-sock dashboard: pushes live footprint-book state to
connected browsers over a real WebSocket as trades/quotes arrive from the
Alpaca stream (run in a background thread, see __main__ below).

flask-sock needs low-level socket hijacking that most production WSGI
servers (waitress, sync gunicorn) don't support — this intentionally runs
on Werkzeug's own threaded dev server rather than waitress, unlike the
other Flask projects in this portfolio. Fine for a demo dashboard; a real
production deployment would front this with gevent/eventlet workers.
"""
import json
import os
import threading

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template_string, request
from flask_sock import Sock

load_dotenv()

import alpaca_stream

DEFAULT_TICKER = os.getenv("DEFAULT_TICKER", "AAPL")

app = Flask(__name__)
sock = Sock(app)

_connections: dict[str, list] = {}
_lock = threading.Lock()


def _register(ticker: str, ws):
    with _lock:
        _connections.setdefault(ticker, []).append(ws)


def _unregister(ticker: str, ws):
    with _lock:
        conns = _connections.get(ticker, [])
        if ws in conns:
            conns.remove(ws)


def build_state_message(ticker: str) -> dict:
    book = alpaca_stream.get_book(ticker)
    return {
        "ticker": ticker,
        "bid": book.latest_bid,
        "ask": book.latest_ask,
        "poc": book.get_poc(),
        "levels": book.get_levels(),
    }


def broadcast_state(ticker: str):
    """The on_update callback wired into alpaca_stream's handlers — called
    from the background stream thread, so this is the only thread that ever
    writes to any given connection (the Flask request thread for that
    connection only reads, to detect disconnects).
    """
    message = json.dumps(build_state_message(ticker))
    with _lock:
        conns = list(_connections.get(ticker, []))
    for ws in conns:
        try:
            ws.send(message)
        except Exception:
            _unregister(ticker, ws)


@sock.route("/ws/<ticker>")
def ws_ticker(ws, ticker):
    ticker = ticker.upper()
    _register(ticker, ws)
    try:
        ws.send(json.dumps(build_state_message(ticker)))
        while True:
            if ws.receive(timeout=30) is None:
                break
    finally:
        _unregister(ticker, ws)


@app.route("/health")
def health():
    return jsonify({"status": "healthy"})


@app.route("/api/state/<ticker>")
def api_state(ticker):
    return jsonify(build_state_message(ticker.upper()))


DASHBOARD_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Order Book Depth — {{ ticker }}</title>
<style>
  body { background:#0a0a0a; color:#ccc; font-family:monospace; padding:20px; }
  h1 { color:#00ffcc; font-size:1.1rem; }
  #quote { margin:12px 0; font-size:.95rem; }
  table { border-collapse:collapse; margin-top:8px; width:100%; max-width:520px; }
  td, th { border:1px solid #333; padding:4px 10px; text-align:right; font-size:.85rem; }
  th { text-align:right; color:#888; text-transform:uppercase; font-size:.7rem; }
  td:first-child, th:first-child { text-align:left; }
  tr.poc { background:#132; }
  .buy { color:#4f8; } .sell { color:#f66; }
</style>
</head>
<body>
<h1>Live Footprint — {{ ticker }}</h1>
<div id="quote">connecting…</div>
<table id="book">
<tr><th>Price</th><th>Buy Vol</th><th>Sell Vol</th><th>Total</th></tr>
</table>
<script>
const ticker = "{{ ticker }}";
const proto = location.protocol === "https:" ? "wss:" : "ws:";
const ws = new WebSocket(proto + "//" + location.host + "/ws/" + ticker);

ws.onmessage = (event) => {
  const state = JSON.parse(event.data);
  document.getElementById("quote").textContent =
    "Bid " + (state.bid ?? "--") + "   Ask " + (state.ask ?? "--") + "   POC " + (state.poc ?? "--");

  const table = document.getElementById("book");
  table.innerHTML = "<tr><th>Price</th><th>Buy Vol</th><th>Sell Vol</th><th>Total</th></tr>";
  for (const lv of state.levels) {
    const row = table.insertRow();
    if (lv.price === state.poc) row.className = "poc";
    row.insertCell().textContent = lv.price.toFixed(2);
    row.insertCell().outerHTML = "<td class='buy'>" + lv.buy_vol + "</td>";
    row.insertCell().outerHTML = "<td class='sell'>" + lv.sell_vol + "</td>";
    row.insertCell().textContent = lv.total_vol;
  }
};
</script>
</body>
</html>"""


@app.route("/")
def dashboard():
    ticker = request.args.get("ticker", DEFAULT_TICKER).upper()
    return render_template_string(DASHBOARD_TEMPLATE, ticker=ticker)


if __name__ == "__main__":
    tickers = os.getenv("WATCHLIST", DEFAULT_TICKER).split(",")
    thread = threading.Thread(
        target=alpaca_stream.run_stream, args=(tickers, broadcast_state), daemon=True
    )
    thread.start()

    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), threaded=True)
