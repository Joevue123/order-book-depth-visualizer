"""Offline tests for depth.py — no network or database needed."""
import pytest

import depth


# --- bucket_price ---

def test_bucket_price_rounds_down_to_tick():
    assert depth.bucket_price(421.463, 0.05) == pytest.approx(421.45)


def test_bucket_price_exact_tick_unchanged():
    assert depth.bucket_price(421.40, 0.05) == pytest.approx(421.40)


def test_bucket_price_penny_tick():
    assert depth.bucket_price(421.467, 0.01) == pytest.approx(421.46)


def test_bucket_price_many_exact_tick_boundaries_survive_float_noise():
    # 421.40 / 0.05 == 8427.999999999999 in binary float, not 8428 — a naive
    # floor division silently buckets this one tick too low.
    for price in [100.05, 200.10, 300.15, 421.40, 500.00]:
        assert depth.bucket_price(price, 0.05) == pytest.approx(price)


# --- classify_trade ---

def test_classify_trade_at_or_above_ask_is_buy():
    assert depth.classify_trade(100.05, bid=99.95, ask=100.05) == "buy"
    assert depth.classify_trade(100.10, bid=99.95, ask=100.05) == "buy"


def test_classify_trade_at_or_below_bid_is_sell():
    assert depth.classify_trade(99.95, bid=99.95, ask=100.05) == "sell"
    assert depth.classify_trade(99.90, bid=99.95, ask=100.05) == "sell"


def test_classify_trade_above_midpoint_is_buy():
    assert depth.classify_trade(100.02, bid=99.95, ask=100.05) == "buy"


def test_classify_trade_below_midpoint_is_sell():
    assert depth.classify_trade(99.98, bid=99.95, ask=100.05) == "sell"


def test_classify_trade_at_midpoint_is_neutral():
    assert depth.classify_trade(100.00, bid=99.95, ask=100.05) == "neutral"


def test_classify_trade_without_quote_is_neutral():
    assert depth.classify_trade(100.00, bid=None, ask=None) == "neutral"


# --- FootprintBook ---

def test_footprint_book_aggregates_by_price_level():
    book = depth.FootprintBook(tick_size=0.05)
    book.update_quote(bid=99.95, ask=100.05)
    book.add_trade(100.06, size=100)   # buy, buckets to 100.05
    book.add_trade(100.07, size=50)    # buy, same bucket
    book.add_trade(99.90, size=200)    # sell, buckets to 99.90

    levels = {lv["price"]: lv for lv in book.get_levels()}
    assert levels[100.05]["buy_vol"] == 150
    assert levels[99.90]["sell_vol"] == 200


def test_footprint_book_levels_sorted_highest_first():
    book = depth.FootprintBook(tick_size=1.0)
    book.update_quote(bid=99, ask=101)
    book.add_trade(98, size=1)
    book.add_trade(102, size=1)
    book.add_trade(100, size=1)

    prices = [lv["price"] for lv in book.get_levels()]
    assert prices == sorted(prices, reverse=True)


def test_footprint_book_poc_is_highest_volume_level():
    book = depth.FootprintBook(tick_size=1.0)
    book.update_quote(bid=99, ask=101)
    book.add_trade(100, size=10)
    book.add_trade(105, size=500)
    book.add_trade(95, size=20)

    assert book.get_poc() == 105


def test_footprint_book_poc_none_when_empty():
    book = depth.FootprintBook()
    assert book.get_poc() is None


def test_footprint_book_uses_quote_prevailing_at_trade_time():
    book = depth.FootprintBook(tick_size=1.0)
    book.update_quote(bid=99, ask=101)
    book.add_trade(101, size=10)   # buy under first quote

    book.update_quote(bid=104, ask=106)
    book.add_trade(101, size=10)   # now a sell — price is below the new bid

    levels = {lv["price"]: lv for lv in book.get_levels()}
    assert levels[101.0]["buy_vol"] == 10
    assert levels[101.0]["sell_vol"] == 10
