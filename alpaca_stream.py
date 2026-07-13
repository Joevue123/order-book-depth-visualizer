"""Wraps Alpaca's StockDataStream (trades + Level 1 quotes — the only two
subscriptions it offers for equities; no order-book-depth subscription
exists) and feeds every message into a per-ticker FootprintBook.
"""
import os
from typing import Callable

from depth import FootprintBook

ALPACA_API_KEY = os.getenv("ALPACA_API_KEY", "")
ALPACA_SECRET_KEY = os.getenv("ALPACA_SECRET_KEY", "")
TICK_SIZE = float(os.getenv("TICK_SIZE", "0.01"))

books: dict[str, FootprintBook] = {}


def get_book(ticker: str) -> FootprintBook:
    if ticker not in books:
        books[ticker] = FootprintBook(tick_size=TICK_SIZE)
    return books[ticker]


def make_trade_handler(on_update: Callable[[str], None]):
    """on_update(ticker) is called after every trade so the caller (the Flask
    websocket layer) can broadcast the new state — kept as a plain callback
    rather than importing Flask/broadcast logic into this module.
    """
    async def on_trade(trade):
        book = get_book(trade.symbol)
        book.add_trade(float(trade.price), float(trade.size))
        on_update(trade.symbol)
    return on_trade


def make_quote_handler(on_update: Callable[[str], None]):
    async def on_quote(quote):
        book = get_book(quote.symbol)
        book.update_quote(float(quote.bid_price), float(quote.ask_price))
        on_update(quote.symbol)
    return on_quote


def run_stream(tickers: list[str], on_update: Callable[[str], None]):
    """Blocking call — run this in a background thread, not the main one
    Flask serves requests on.
    """
    from alpaca.data.live import StockDataStream

    stream = StockDataStream(ALPACA_API_KEY, ALPACA_SECRET_KEY)
    stream.subscribe_trades(make_trade_handler(on_update), *tickers)
    stream.subscribe_quotes(make_quote_handler(on_update), *tickers)
    stream.run()
