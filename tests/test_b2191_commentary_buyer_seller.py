"""B-2191: the next-day commentary shows both ways to trade a view, as option buyer and as option seller."""
import nifty_commentary as nc
from tests.test_b2173_a_nifty_commentary import D22, _hist


def test_break_evens_are_the_same_level_for_both_sides():
    line, _ = nc.buyer_or_seller(D22)
    k, c, p = D22["atm"]["k"], D22["atm"]["ce"]["px"], D22["atm"]["pe"]["px"]
    assert line.count(nc._n(k + c)) == 2 and line.count(nc._n(k - p)) == 2 and "large open loss without a stop" in line


def test_dear_or_cheap_reads_real_moves():
    calm = [[f"d{i}", 0, 0, 25000 + (i % 2) * 5, 12] for i in range(22)]
    wild = [[f"d{i}", 0, 0, 25000 + (i % 2) * 900, 12] for i in range(22)]
    assert "sellers are paid well" in nc.buyer_or_seller(dict(D22, hist=calm))[1]
    assert "buyers pay little" in nc.buyer_or_seller(dict(D22, hist=wild))[1]
    assert nc.buyer_or_seller(dict(D22, hist=[]))[1] is None


def test_missing_prices_say_nothing_and_the_block_keeps_its_cap():
    assert nc.buyer_or_seller({"atm": {}}) is None
    lines = nc.next_lines(dict(D22, hist=_hist()), "2026-12-23")
    assert len(lines) <= nc.MAX_LINES and any("or sell the put" in x for x in lines)
