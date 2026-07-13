"""Offline tests for alpaca_stream.py's handlers — no real Alpaca connection.
Trade/quote objects are faked as simple namespaces with the same attributes
the alpaca-py SDK models expose (symbol, price/size, bid_price/ask_price).
"""
import asyncio
from types import SimpleNamespace

import pytest

import alpaca_stream


@pytest.fixture(autouse=True)
def clean_books():
    alpaca_stream.books.clear()
    yield
    alpaca_stream.books.clear()


def _run(coro):
    asyncio.run(coro)


def _trade(symbol, price, size):
    return SimpleNamespace(symbol=symbol, price=price, size=size)


def _quote(symbol, bid_price, ask_price):
    return SimpleNamespace(symbol=symbol, bid_price=bid_price, ask_price=ask_price)


def test_get_book_creates_and_reuses_per_ticker():
    book_a = alpaca_stream.get_book("AAPL")
    book_b = alpaca_stream.get_book("AAPL")
    book_c = alpaca_stream.get_book("MSFT")
    assert book_a is book_b
    assert book_a is not book_c


def test_trade_handler_updates_the_right_ticker_book():
    updates = []
    on_trade = alpaca_stream.make_trade_handler(lambda ticker: updates.append(ticker))

    _run(on_trade(_trade("AAPL", 190.05, 100)))

    book = alpaca_stream.get_book("AAPL")
    assert book.get_levels()[0]["total_vol"] == 100
    assert updates == ["AAPL"]
    assert "MSFT" not in alpaca_stream.books


def test_quote_handler_updates_book_bid_ask():
    updates = []
    on_quote = alpaca_stream.make_quote_handler(lambda ticker: updates.append(ticker))

    _run(on_quote(_quote("AAPL", 189.95, 190.05)))

    book = alpaca_stream.get_book("AAPL")
    assert book.latest_bid == 189.95
    assert book.latest_ask == 190.05
    assert updates == ["AAPL"]


def test_quote_then_trade_classifies_using_that_quote():
    on_quote = alpaca_stream.make_quote_handler(lambda ticker: None)
    on_trade = alpaca_stream.make_trade_handler(lambda ticker: None)

    _run(on_quote(_quote("AAPL", 189.95, 190.05)))
    _run(on_trade(_trade("AAPL", 190.05, 50)))  # at the ask -> buy

    levels = {lv["price"]: lv for lv in alpaca_stream.get_book("AAPL").get_levels()}
    assert levels[190.05]["buy_vol"] == 50
