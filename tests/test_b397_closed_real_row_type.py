"""B-397: a closed real option or future was listed as "Equity" in the View 4 trade log. Display only."""
import os
import re
import shutil
import subprocess

import pytest

HTML = open(os.path.join(os.path.dirname(__file__), "..", "static", "trade-view.html"), encoding="utf-8").read()


def test_closed_real_rows_use_the_symbol():
    rows = HTML[HTML.index("const realRows = (realTrades || [])"):][:600]
    assert 'realTradeType(t.symbol || "")' in rows and '<td class="log-type">Equity</td>' not in rows


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize("sym,kind", [("CUPID-EQ", "Equity"), ("RELIANCE-EQ", "Equity"), ("NIFTY26DEC25500CE", "CALL"), ("YESBANK26DEC20PE", "PUT"),
                                      ("YESBANK26DECFUT", "Future"), ("NATGASMINI26DEC330CE", "CALL"), ("", "Equity")])
def test_type(sym, kind):
    line = re.search(r"const realTradeType = .*", HTML).group(0)
    out = subprocess.run(["node", "-e", f"{line}\nconsole.log(realTradeType({sym!r}))"], capture_output=True, text=True, check=True).stdout
    assert out.strip() == kind
