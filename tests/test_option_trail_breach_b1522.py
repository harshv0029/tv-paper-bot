"""B-1522: the replay of "price already under the new stop": sell now, or keep the older stop."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import option_trail_breach_replay as R  # noqa: E402

#        up to 110, closes at 105 = under 110 x 0.99: the stop cannot rest
BARS = [(100, 110, 99, 105), (105, 106, 104, 104), (104, 120, 104, 120)]


def test_the_two_rules_differ_only_where_the_stop_cannot_rest():
    r, j, needed = R.trade(BARS, 0, "market")
    assert (round(r, 4), j, needed) == (0.05, 0, True)
    r, j, needed = R.trade(BARS, 0, "keep")
    assert (round(r, 4), j, needed) == (0.2, 2, True)  # the older stop at 97 stays, the leg runs on
    calm = [(100, 100.5, 99.5, 100.2), (100.2, 100.4, 96, 96.5)]
    assert R.trade(calm, 0, "market") == R.trade(calm, 0, "keep") and round(R.trade(calm, 0, "keep")[0], 4) == -0.03


def test_a_gap_under_the_stop_fills_at_the_open():
    assert round(R.trade([(100, 100, 100, 100), (90, 91, 89, 90)], 0, "keep")[0], 4) == -0.1


def test_only_live_stretches_count():
    ok = [(300 * i, 10, 10, 10, 10, 9) for i in range(6)]
    assert [len(x) for x in R.stretches(ok)] == [5]
    assert R.stretches([(t, o, h, lo, c, 1) for t, o, h, lo, c, _ in ok]) == []  # one old tick a bar
    late = ok + [(300 * 20 + 300 * i, 10, 10, 10, 10, 9) for i in range(4)]
    assert [len(x) for x in R.stretches(late)] == [5, 3]
    jump = ok + [(300 * (6 + i), 20, 20, 20, 20, 9) for i in range(4)]
    assert [len(x) for x in R.stretches(jump)] == [5, 3]
