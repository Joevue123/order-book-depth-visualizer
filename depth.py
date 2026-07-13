"""Trade-derived order-book depth proxy ("footprint"): since Alpaca's
websocket API exposes only best bid/ask (Level 1) and individual trades —
not multi-level order-book depth — this classifies each trade as
buyer- or seller-initiated against the prevailing quote (the standard
"quote rule", a simpler cousin of the Lee-Ready algorithm) and aggregates
volume by price level in real time. That's a genuine, commonly-used
approximation of depth when true L2 data isn't available, not a fake stand-in.
"""
import math

# Binary floats can't represent most decimal tick sizes exactly (0.05, 421.40),
# so a price that's meant to land exactly on a tick boundary can come out a
# hair under it (421.40 / 0.05 == 8427.999999999999, not 8428) and floor to
# the wrong level entirely. This epsilon nudges it back before flooring.
_EPSILON = 1e-9


def bucket_price(price: float, tick_size: float) -> float:
    """Rounds down to the nearest tick boundary. A $421.463 trade with a
    $0.05 tick size buckets to $421.45, so trades a cent apart don't each
    get their own footprint row.
    """
    return round(math.floor(price / tick_size + _EPSILON) * tick_size, 10)


def classify_trade(price: float, bid: float | None, ask: float | None) -> str:
    """Quote rule: at/above the ask -> buyer-initiated (lifted the offer);
    at/below the bid -> seller-initiated (hit the bid); otherwise compare to
    the midpoint. Returns "neutral" if no quote is available yet.
    """
    if bid is None or ask is None:
        return "neutral"
    if price >= ask:
        return "buy"
    if price <= bid:
        return "sell"

    mid = (bid + ask) / 2
    if price > mid:
        return "buy"
    if price < mid:
        return "sell"
    return "neutral"


class FootprintBook:
    """Running volume-at-price aggregation for one ticker, built entirely
    from the trade + quote stream (no book snapshot exists to seed from).
    """

    def __init__(self, tick_size: float = 0.01):
        self.tick_size = tick_size
        self._levels: dict[float, dict[str, float]] = {}
        self.latest_bid: float | None = None
        self.latest_ask: float | None = None

    def update_quote(self, bid: float, ask: float):
        self.latest_bid = bid
        self.latest_ask = ask

    def add_trade(self, price: float, size: float):
        side = classify_trade(price, self.latest_bid, self.latest_ask)
        level = bucket_price(price, self.tick_size)
        row = self._levels.setdefault(level, {"buy_vol": 0.0, "sell_vol": 0.0, "neutral_vol": 0.0})
        row[f"{side}_vol"] += size

    def get_levels(self) -> list[dict]:
        """Price levels sorted highest first, each with total volume — the
        shape a footprint chart renders top-to-bottom.
        """
        return [
            {
                "price": price,
                "buy_vol": row["buy_vol"],
                "sell_vol": row["sell_vol"],
                "neutral_vol": row["neutral_vol"],
                "total_vol": row["buy_vol"] + row["sell_vol"] + row["neutral_vol"],
            }
            for price, row in sorted(self._levels.items(), reverse=True)
        ]

    def get_poc(self) -> float | None:
        """Point of control: the price level with the most total volume."""
        levels = self.get_levels()
        if not levels:
            return None
        return max(levels, key=lambda lv: lv["total_vol"])["price"]
