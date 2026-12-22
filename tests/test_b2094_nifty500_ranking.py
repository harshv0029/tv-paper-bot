"""B-2094: the Nifty 500 ranking is by average market cap; the next names come in rank order from outside the Nifty 200."""
import datetime as dt
import io
import zipfile

import pytest

from scripts import nifty500_ranking as nr


def _zip(rows):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("MCAP21122026.csv", "Trade Date,Symbol,Series,Security Name,Market Cap(Rs.)\n" + "\n".join(
            f"21 DEC 2026,{s},{ser},x,{v}" for s, ser, v in rows))
    return b.getvalue()


def test_parse_mcap_keeps_main_board_rows_in_crore():
    assert nr.parse_mcap(_zip([("AAA", "EQ", 5e9), ("BBB", "SM", 9e9), ("CCC", "BE", "20000000.00")])) == {"AAA": 500.0, "CCC": 2.0}


def test_rank_is_by_average_cap_and_adds_only_names_outside_the_200():
    n500 = {"AAA": "x", "BBB": "x", "CCC": "x", "NEW": "x", "GONE": "x"}
    r = nr.rank(n500, {"AAA", "OLD"}, [{"AAA": 10, "BBB": 1, "CCC": 5, "NEW": 4}, {"AAA": 10, "BBB": 7, "CCC": 1}],
                [{"BBB": 3.0}, {"BBB": 5.0}], fno={"BBB"})
    assert [(x["rank"], x["symbol"]) for x in r["rows"]] == [(1, "AAA"), (2, "BBB"), (3, "NEW"), (4, "CCC")]
    assert r["next_50"] == ["BBB", "NEW", "CCC"] and r["unranked"] == ["GONE"] and r["nifty200_not_in_nifty500"] == ["OLD"]
    b = r["rows"][1]
    assert b["median_turnover_cr"] == 4.0 and b["fno"] and not b["short_history"] and r["rows"][2]["short_history"]


def test_refuses_to_rank_on_missing_data():
    with pytest.raises(SystemExit):
        nr.collect(get=lambda p: None, today=dt.date(2026, 12, 22))
    lst = ("Company Name,Industry,Symbol,Series,ISIN Code\n" + "\n".join(f"a,b,S{i},EQ,x" for i in range(500))).encode()
    with pytest.raises(SystemExit, match="market-cap"):
        nr.collect(get=lambda p: lst if "nifty500list" in p else None, today=dt.date(2026, 12, 22))
