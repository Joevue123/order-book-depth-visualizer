# Real-Time Order Book Depth Visualizer

Streams Alpaca's live trades and Level 1 quotes over WebSocket and pushes a real-time
volume-at-price "footprint" to a browser dashboard over its own WebSocket connection — updating
as fast as trades print, not on a polling interval.

## Why this isn't literally an order book

Alpaca's `StockDataStream` exposes exactly three subscriptions for equities: trades, Level 1
quotes (best bid/ask only), and bars. There's no order-book-depth subscription — and more broadly,
true multi-level Level 2 depth for US equities isn't available through retail-tier APIs at any
price; it requires direct exchange feeds. So "depth" here means a **trade-derived footprint**:
every trade is classified as buyer- or seller-initiated using the standard **quote rule** (at/above
the ask → buy, at/below the bid → sell, otherwise compare to the midpoint — a simpler cousin of the
Lee-Ready algorithm used when only trades + NBBO are available), then aggregated by price level.
That's a real, standard technique professional tools fall back on when true L2 isn't available —
not a fake stand-in for it.

## Setup

```bash
cp .env.example .env   # fill in ALPACA_API_KEY, ALPACA_SECRET_KEY
pip install -r requirements-dev.txt
```

## Usage

```bash
docker build -t order-book-depth-visualizer .
docker run --rm -p 5000:5000 --env-file .env order-book-depth-visualizer
```

Open `http://localhost:5000/?ticker=AAPL` — the page connects to `/ws/AAPL` and the footprint
table updates live as trades and quotes arrive. `/api/state/<ticker>` returns the same snapshot as
JSON for scripting; `/health` is a bare liveness check.

## How it works

1. **`depth.py`** — `classify_trade()` (the quote rule), `bucket_price()` (rounds to a tick size),
   and `FootprintBook` (per-ticker running aggregation: buy/sell/neutral volume per price level,
   plus point-of-control — the highest-volume level)
2. **`alpaca_stream.py`** — wraps `alpaca.data.live.StockDataStream`; trade and quote handlers feed
   straight into a `FootprintBook` per ticker and call an `on_update(ticker)` callback
3. **`app.py`** — Flask + `flask-sock`. The Alpaca stream runs in a background thread; its
   `on_update` callback is `broadcast_state()`, which pushes the current footprint/quote state as
   JSON to every browser connected to that ticker's `/ws/<ticker>` route. Only the background
   stream thread ever writes to a given WebSocket connection — the Flask thread serving that
   connection only reads, to detect disconnects — so there's no write/write race to guard against.

`flask-sock` needs low-level socket hijacking that most production WSGI servers (waitress, sync
gunicorn — used elsewhere in this portfolio) don't support, so this runs on Werkzeug's own
threaded dev server instead. Fine for a demo dashboard; a real production deployment would front
this with gevent/eventlet workers.

## Tests

```bash
pytest tests/ -v
```

- `test_depth.py` — pure logic, no network: quote-rule classification at every boundary (ask,
  bid, midpoint, no-quote-yet), price bucketing, footprint aggregation, and point-of-control.
- `test_alpaca_stream.py` — trade/quote handlers exercised with fake trade/quote objects (same
  attributes the alpaca-py SDK models expose), no real Alpaca connection.
- `test_app_websocket.py` — full flow with a **real** Flask app running in a background thread and
  a **real** WebSocket client connecting over loopback (`websockets.sync.client`), simulating
  trades/quotes by calling the handlers directly. Only the paid Alpaca connection itself is
  mocked — the WebSocket transport, broadcast fan-out, and per-ticker client isolation are all
  exercised for real.

Two real bugs surfaced during testing, neither in the trade/quote logic itself:

- **Floating-point tick bucketing**: `421.40 // 0.05` evaluates to `8427.999999999999` in binary
  float, not `8428` — a naive floor silently bucketed a price one tick too low. Fixed with an
  epsilon-corrected floor in `bucket_price()`; a test iterating several "exact" tick-boundary
  prices in cents and nickels catches any regression.
- Nothing else broke on the first pass of the WebSocket integration test, which was the bigger
  risk in this project (real sockets, background threads, cross-thread callbacks) — the
  single-writer-thread design held up as intended.

## Notes

- `TICK_SIZE` (default `$0.01`) controls footprint granularity — a low-priced, high-volume name
  might want a coarser bucket to keep the table readable.
- The quote rule is an approximation: a trade printed exactly at the midpoint (no lean either way)
  is recorded as `neutral_vol`, not forced into a side.
