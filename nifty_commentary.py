"""B-2176 (user 2026-12-22): three short Nifty commentary blocks for View 6: the session before, the last session, the next
trading day. READ ONLY, NO TRADE EFFECT: pure functions, inputs in, lines out. Nothing here fetches, writes or trades, and
no trading module imports it (tests/test_b2173_a_nifty_commentary.py).

A "digest" is one session as a small dict (every field optional but day and c; a missing one is named, never guessed):
  day, final, as_of, o, h, l, c, pc (previous close), hl_src, vix, vix_pct, adv, dec
  exp (nearest expiry still alive after this session, YYYY-MM-DD), oi {strike: [CE, PE]}, doi {strike: [CE, PE]}, doi_from
  atm {k, ce: {px, vwap, iv, delta, gamma, theta}, pe: {...}}, fut {last, vwap, oi, oi_chg}
  traps {"up": trap, "dn": trap}, stall {"r": [level, touches], "s": [level, touches]} (price_action(); absent = unknown)
  hist [[day, h, l, c, vix], ...] oldest first, this session included; proj = projection() for the next trading day
"""
import datetime as dt
from statistics import median

MAX_LINES = 9
CPR_LOOKBACK, CPR_MIN_DAYS = 20, 10
UNDERLYING = "NIFTY"

# Price traps and stall levels. Every distance is a share of the day scale (average true range of the last 14 sessions), so
# a calm and a wild market are judged alike. Chosen by reasoning, not fitted to any day:
TRAP_FALL = 0.35       # a third of a normal day's range given back is more than noise for whoever bought the extreme
TRAP_BREAK = 0.10      # the extreme must be a real push past the open (or past yesterday's extreme), else nobody was lured in
TRAP_MINUTES = 45      # three 15-min bars: a slow drift over hours is a trend, not a trap
SWING_TURN = 0.15      # a rise or fall counts as separate when price turned back by this much
STALL_TOL = 0.06       # two turns this close are "the same price"
PA_MIN_MINUTES, PA_MAX_GAP, PA_COVER = 45, 10, 0.80


# ---------------------------------------------------------------- numbers
def _n(v, d=0):
    return f"{v:,.{d}f}"


def _day(iso):
    return dt.date.fromisoformat(iso).strftime("%d-%b")


def pivots(h, l, c) -> dict:
    p = (h + l + c) / 3.0
    bc = (h + l) / 2.0
    tc = 2 * p - bc
    return {"p": p, "bc": min(bc, tc), "tc": max(bc, tc), "width": abs(tc - bc), "r1": 2 * p - l, "s1": 2 * p - h,
            "r2": p + (h - l), "s2": p - (h - l)}


def vix_move(close, vix) -> float:
    """Points of a normal (one standard deviation) one-day move."""
    return close * vix / 100.0 / 252 ** 0.5


def cpr_kind(hist, width):
    """('narrow' | 'normal' | 'wide', median width) against the last CPR_LOOKBACK sessions, or (None, None)."""
    ws = sorted(pivots(r[1], r[2], r[3])["width"] for r in (hist or [])[-CPR_LOOKBACK:])
    if len(ws) < CPR_MIN_DAYS:
        return None, None
    k = "narrow" if width <= ws[int(0.3 * (len(ws) - 1))] else "wide" if width >= ws[int(0.7 * (len(ws) - 1))] else "normal"
    return k, median(ws)


def close_location(d):
    """0 = at the day's low, 1 = at its high; None without a range."""
    h, l, c = d.get("h"), d.get("l"), d.get("c")
    return min(1.0, max(0.0, (c - l) / (h - l))) if None not in (h, l, c) and h > l else None


def oi_view(d) -> dict | None:
    oi = {float(k): v for k, v in (d.get("oi") or {}).items()}
    ce = {k: v[0] for k, v in oi.items() if v[0]}
    pe = {k: v[1] for k, v in oi.items() if v[1]}
    if not ce or not pe:
        return None
    kc, kp = max(ce, key=ce.get), max(pe, key=pe.get)
    doi = {float(k): v for k, v in (d.get("doi") or {}).items()}
    return {"call": kc, "call_oi": ce[kc], "put": kp, "put_oi": pe[kp], "pcr": sum(pe.values()) / sum(ce.values()),
            "d_call": (doi.get(kc) or [None, None])[0], "d_put": (doi.get(kp) or [None, None])[1]}


# ---------------------------------------------------------------- price action inside one session (spot sampled each minute)
def day_scale(hist, n=14):
    """Average true range of the last n sessions in points; None with fewer than CPR_MIN_DAYS."""
    rows = (hist or [])[-(n + 1):]
    tr = [max(b[1], a[3]) - min(b[2], a[3]) for a, b in zip(rows, rows[1:])]
    return sum(tr) / len(tr) if len(tr) >= CPR_MIN_DAYS else None


def _mins(hhmm):
    return int(hhmm[:2]) * 60 + int(hhmm[3:5])


def bars(series, minutes) -> list:
    """[[start minute of day, o, h, l, c]] from [(minute of day, price)]; clock-aligned to 09:15."""
    out = []
    for m, p in series:
        b = m - (m - 555) % minutes
        if not out or out[-1][0] != b:
            out.append([b, p, p, p, p])
        else:
            x = out[-1]
            x[2], x[3], x[4] = max(x[2], p), min(x[3], p), p
    return out


def series_ok(series) -> bool:
    """Enough of the session is on the tape: from the open, at least 45 minutes, no hole over 10 minutes, 80% covered."""
    if len(series) < PA_MIN_MINUTES or series[0][0] > 560:
        return False
    gap = max(b[0] - a[0] for a, b in zip(series, series[1:]))
    return gap <= PA_MAX_GAP and len(series) >= PA_COVER * (series[-1][0] - series[0][0] + 1)


def _trap(series, sign, scale, extreme, prev_extreme, open_=None):
    """The trap at the session high (sign 1) or low (sign -1), or None. Prices are sampled, so points are "at least"."""
    pts = [(m, sign * p) for m, p in series]
    top = max(p for _, p in pts)
    at = next(m for m, p in pts if p == top)
    ext = sign * extreme if extreme is not None else top
    if not top <= ext <= top + 2 * STALL_TOL * scale:
        ext = top  # the exchange's extreme belongs to a move the samples did not see
    lured = ext - (pts[0][1] if open_ is None else sign * open_) >= TRAP_BREAK * scale or (prev_extreme is not None and ext > sign * prev_extreme)
    after = [(m, p) for m, p in pts if at < m <= at + TRAP_MINUTES]
    if not lured or not after:
        return None
    back = ext - min(p for _, p in after)
    if back < TRAP_FALL * scale or ext - pts[-1][1] < TRAP_FALL * scale / 2:
        return None  # not sharp enough, or price is back near the extreme and nobody is stuck any more
    bar = at - (at - 555) % 15
    in_bar = max((ext - p for m, p in after if m < bar + 15), default=0.0)
    same = in_bar >= TRAP_FALL * scale
    edge = ext - STALL_TOL * scale
    return {"at": sign * round(ext, 2), "pts": int(in_bar if same else back), "same_bar": same, "time": f"{at // 60:02d}:{at % 60:02d}",
            "edge": sign * (int(edge // 10) * 10 if sign > 0 else -int(-edge // 10 + (1 if -edge % 10 else 0)) * 10)}


def swings(series, turn) -> tuple:
    """(swing highs, swing lows): each extreme from which price then turned back by at least `turn` points."""
    hi, lo, up = [], [], None
    top = bot = series[0][1]
    for _, p in series:
        top, bot = max(top, p), min(bot, p)
        if up is not False and top - p >= turn:  # was rising (or undecided) and turned down
            hi += [top] if up or top != series[0][1] else []  # the opening price itself is not a turn
            up, bot = False, p
            top = p
        elif up is not True and p - bot >= turn:
            lo += [bot] if up is False or bot != series[0][1] else []
            up, top = True, p
            bot = p
    return hi, lo


def _stall(levels, tol, last, sign):
    """[level, touches] of the nearest group of 2+ turns within `tol`, beyond the last price on side `sign`; else None."""
    best = None
    ls = sorted(levels)
    for i, a in enumerate(ls):
        g = [x for x in ls[i:] if x - a <= tol]
        lv = sum(g) / len(g)
        if len(g) >= 2 and sign * (lv - last) > 0 and (best is None or len(g) > best[1] or abs(lv - last) < abs(best[0] - last) - tol):
            best = [round(lv, 2), len(g)]
    return best


def price_action(series, scale, h=None, l=None, prev_h=None, prev_l=None, o=None) -> dict:
    """{"traps", "stall"} from [(minute of day, price)]; {} when the tape has holes or no scale exists (= not available)."""
    if not scale or not series_ok(series):
        return {}
    traps = {k: t for k, t in (("up", _trap(series, 1, scale, h, prev_h, o)), ("dn", _trap(series, -1, scale, l, prev_l, o))) if t}
    sh, sl = swings(series, SWING_TURN * scale)
    last = series[-1][1]
    stall = {k: v for k, v in (("r", _stall(sh, STALL_TOL * scale, last, 1)), ("s", _stall(sl, STALL_TOL * scale, last, -1))) if v}
    return {"traps": traps, "stall": stall}


def projection(d) -> dict | None:
    """The levels for the next trading day: `up` / `dn` are the if/then triggers, one per side: the stall level when there
    is one (`up_by` / `dn_by` = "stall"), else the outer edge of pivot level and day range. None without a full day range."""
    h, l, c = d.get("h"), d.get("l"), d.get("c")
    if None in (h, l, c):
        return None
    v = pivots(h, l, c)
    out = {"p": v["p"], "bc": v["bc"], "tc": v["tc"], "r1": v["r1"], "s1": v["s1"], "r2": v["r2"], "s2": v["s2"],
           "up": max(v["r1"], h), "dn": min(v["s1"], l), "h": h, "l": l}
    if d.get("vix"):
        m = vix_move(c, d["vix"])
        out.update(lo=c - m, hi=c + m)
    st, tol = d.get("stall") or {}, STALL_TOL * (day_scale(d.get("hist")) or 0)
    out.update(up_to=v["r2"], dn_to=v["s2"])
    st = {k: x for k, x in st.items() if (x[0] - c) * (1 if k == "r" else -1) > 0}  # still on its side of the close
    if st.get("r"):
        out["up"] = st["r"][0]
        out["up_to"] = next(x for x in (h, v["r1"], v["r2"], out["up"] + (h - l)) if x > out["up"] + tol)
    if st.get("s"):
        out["dn"] = st["s"][0]
        out["dn_to"] = next(x for x in (l, v["s1"], v["s2"], out["dn"] - (h - l)) if x < out["dn"] - tol)
    out = {k: round(x, 2) for k, x in out.items()}
    out.update(up_by="stall" if st.get("r") else "range", dn_by="stall" if st.get("s") else "range")
    return out


def outcome(proj, d) -> dict | None:
    """How a session went against the levels projected for it (scoring; nothing is stored beyond proj and the OHLC)."""
    if not proj or d.get("c") is None:
        return None
    r = {"zone": "above" if d["c"] > proj["up"] else "below" if d["c"] < proj["dn"] else "between"}
    if "lo" in proj and None not in (d.get("h"), d.get("l")):
        r["inside_range"] = proj["lo"] <= d["l"] and d["h"] <= proj["hi"]
    return r


# ---------------------------------------------------------------- the per-minute tape (View 6), read once per minute
class TapeAcc:
    """Running totals of one session's tape: add(minute, payload) each minute once, in time order."""

    def __init__(self, day):
        self.day, self.last, self.first = day, "", ""
        self.legs, self.spot, self.fut, self.vix, self.pct = {}, None, None, None, None
        self.hi = self.lo = self.atm = None
        self.series = []  # [(minute of day, spot)]

    @staticmethod
    def _vw(s, px, vol):
        """Volume traded since the last sample x the price now; the volume before the first sample has no known price."""
        if s["vol"] is not None and vol > s["vol"] and px > 0:
            s["pv"] += (vol - s["vol"]) * px
            s["v"] += vol - s["vol"]
        s["vol"] = vol if s["vol"] is None else max(vol, s["vol"])
        s["px"] = px if px > 0 else s["px"]

    def add(self, minute, p):
        if minute <= self.last:
            return
        self.first, self.last = self.first or minute, minute
        v = (p.get("vix") or {}).get("last")
        self.vix = (float(v), (p.get("vix") or {}).get("pct")) if v else self.vix
        self.pct = (p.get("index_pct") or {}).get(UNDERLYING, self.pct)
        cols, spot0 = p.get("cols") or [], None
        ix = {c: i for i, c in enumerate(cols)}
        for r in (p.get("rows") or {}).get(UNDERLYING) or []:
            g = lambda c: r[ix[c]] if c in ix and ix[c] < len(r) else None  # noqa: E731
            s = g("underlyingValue")
            if s:
                self.spot = spot0 = float(s)
                self.hi, self.lo = max(self.hi or s, s), min(self.lo or s, s)
            if (p.get("src") or {}).get(UNDERLYING) != "atm_chain":
                continue
            w = str(g("contract") or "").split()
            if len(w) < 4 or w[2] not in ("CE", "PE"):
                continue
            leg = self.legs.setdefault((w[3], float(w[1]), w[2]), {"vol": None, "pv": 0.0, "v": 0.0, "px": None, "oi0": None})
            self._vw(leg, float(g("lastPrice") or 0), float(g("numberOfContractsTraded") or 0))
            oi = float(g("openInterest") or 0)
            if oi > 0:
                leg["oi0"] = oi if leg["oi0"] is None else leg["oi0"]
                leg["oi"], leg["t"] = oi, minute
            leg["g"] = {k: g(c) for k, c in (("iv", "iv_pct"), ("delta", "delta"), ("gamma", "gamma"), ("theta", "theta_per_day"))}
        if spot0:
            self.series.append((_mins(minute), spot0))
        self.atm = (p.get("atm") or {}).get(UNDERLYING, self.atm)
        f = (p.get("fut") or {}).get(UNDERLYING)
        if f and f[0]:
            self.fut = self.fut or {"vol": None, "pv": 0.0, "v": 0.0, "px": None, "oi0": f[2] or None}
            self._vw(self.fut, float(f[0]), float(f[1] or 0))
            self.fut["oi"] = f[2] or self.fut.get("oi")

    def options(self, today_iso, session_over):
        """{exp, oi, doi, doi_from, atm} of the expiry on the tape; {} when that expiry is dead once this session ends."""
        exps = {k[0] for k in self.legs}
        if not exps:
            return {}
        exp = min(exps, key=lambda e: dt.datetime.strptime(e, "%d-%b-%Y"))
        iso = dt.datetime.strptime(exp, "%d-%b-%Y").date().isoformat()
        if iso <= today_iso:
            return {}
        oi, doi = {}, {}
        for (e, k, ot), s in self.legs.items():
            if e == exp and s.get("oi"):
                i = 0 if ot == "CE" else 1
                oi.setdefault(f"{k:g}", [None, None])[i] = round(s["oi"])
                doi.setdefault(f"{k:g}", [None, None])[i] = round(s["oi"] - s["oi0"])
        return {"exp": iso, "oi": oi, "doi": doi, "doi_from": self.first, "atm": self._atm(exp)}

    def _atm(self, exp):
        if self.atm is None:
            return None
        out = {"k": float(self.atm)}
        for ot in ("CE", "PE"):
            s = self.legs.get((exp, float(self.atm), ot))
            if not s or not s["px"]:
                return None
            out[ot.lower()] = {"px": s["px"], "vwap": round(s["pv"] / s["v"], 2) if s["v"] > 0 else None, **(s.get("g") or {})}
        return out

    def future(self):
        f = self.fut
        if not f or not f["px"]:
            return None
        return {"last": f["px"], "vwap": round(f["pv"] / f["v"], 2) if f["v"] > 0 else None, "oi": f.get("oi"),
                "oi_chg": f["oi"] - f["oi0"] if f.get("oi") and f["oi0"] else None}


def chain_options(rows, exp_iso, spot, metrics, prev=None) -> dict:
    """The TapeAcc.options() fields from one chain read (the next expiry, on expiry day). OI change = against `prev` (the
    digest of the session before) when it holds the same expiry, else unknown."""
    oi, legs = {}, {}
    for r in rows or []:
        k, ot = float(r.get("strikePrice") or 0), str(r.get("optionType") or "").upper()
        ot = {"CALL": "CE", "PUT": "PE"}.get(ot, ot)
        if k <= 0 or ot not in ("CE", "PE"):
            continue
        legs[(k, ot)] = r
        if r.get("openInterest"):
            oi.setdefault(f"{k:g}", [None, None])[0 if ot == "CE" else 1] = round(float(r["openInterest"]))
    out = {"exp": exp_iso, "oi": oi, "doi": {}, "atm": None}
    if prev and prev.get("exp") == exp_iso:
        for k, v in oi.items():
            o = (prev.get("oi") or {}).get(k) or [None, None]
            out["doi"][k] = [None if v[i] is None or o[i] is None else v[i] - o[i] for i in (0, 1)]
        out["doi_from"] = "the session before"
    both = [k for k, ot in legs if ot == "CE" and (k, "PE") in legs]
    if both and spot:
        k = min(both, key=lambda x: abs(x - spot))
        out["atm"] = {"k": k}
        for ot in ("CE", "PE"):
            m = metrics(legs[(k, ot)]) or {}
            out["atm"][ot.lower()] = {"px": float(legs[(k, ot)].get("lastPrice") or 0), "vwap": None, "iv": m.get("iv_pct"),
                                      "delta": m.get("delta"), "gamma": m.get("gamma"), "theta": m.get("theta_per_day")}
    return out


def merge_hist(*sources, upto=None, keep=22) -> list:
    """[[day, h, l, c, vix]] oldest first, one row per day; an earlier source wins, a later one only fills its gaps."""
    by = {}
    for src in sources:
        for r in src or []:
            r = (list(r) + [None] * 5)[:5]
            if None in r[:4] or (upto and r[0] > upto):
                continue
            by[r[0]] = [a if a is not None else b for a, b in zip(by[r[0]], r)] if r[0] in by else r
    return [by[k] for k in sorted(by)][-keep:]


# ---------------------------------------------------------------- lines
def _options_line(d):
    o = oi_view(d)
    if not o:
        return None
    ch = lambda x: "" if x is None else f" ({x:+,.0f} today)"  # noqa: E731
    return (f"Option sellers were heaviest at the {_n(o['call'])} call with {_n(o['call_oi'])} contracts{ch(o['d_call'])} and the "
            f"{_n(o['put'])} put with {_n(o['put_oi'])}{ch(o['d_put'])}.")


def trapped(d):
    """(line, reason) from the ATM call and put against their own average traded price, or None when neither side is clear."""
    a = d.get("atm") or {}
    ce, pe = a.get("ce") or {}, a.get("pe") or {}
    if not (ce.get("vwap") and pe.get("vwap") and ce.get("px") and pe.get("px")):
        return None
    k, c_down, p_down = _n(a["k"]), ce["px"] < ce["vwap"], pe["px"] < pe["vwap"]
    nums = f"the {k} call at {_n(ce['px'], 1)} against its average {_n(ce['vwap'], 1)} and the put at {_n(pe['px'], 1)} against {_n(pe['vwap'], 1)}"
    if c_down and not p_down:
        return "Call buyers are trapped, so a rise may meet selling near " + k, nums
    if p_down and not c_down:
        return "Put buyers are trapped, so a fall may meet buying near " + k, nums
    if c_down and p_down:
        return "Buyers of both calls and puts are losing, which favours a slow day", nums
    return "Option sellers on both sides are losing, which favours a bigger move", nums


def _trap_facts(d, k):
    t = (d.get("traps") or {}).get(k)
    if not t:
        return None
    return (f"{'a fall' if k == 'up' else 'a rise'} of at least {_n(t['pts'])} points from the {'high' if k == 'up' else 'low'} of {_n(t['at'])} "
            f"{'inside the same 15 minutes' if t['same_bar'] else f'within {TRAP_MINUTES} minutes'}")


def price_trap(d):
    """(who is trapped, what follows, reason) from price alone, or None. An inference from price, so always "likely"."""
    tr = d.get("traps") or {}
    up, dn = tr.get("up"), tr.get("dn")
    if up and dn:
        return (f"Buyers above {_n(up['edge'])} and sellers below {_n(dn['edge'])} are both likely trapped",
                "and both may close near those prices", f"{_trap_facts(d, 'up')} and {_trap_facts(d, 'dn')}")
    if up:
        return f"Buyers above {_n(up['edge'])} are likely trapped", "and may sell if price comes back there", _trap_facts(d, "up")
    if dn:
        return f"Sellers below {_n(dn['edge'])} are likely trapped", "and may buy if price comes back there", _trap_facts(d, "dn")
    return None


def _times(n):
    return {2: "twice", 3: "three times"}.get(n, f"{n} times")


def _pick(lines, n) -> list:
    """The n most useful lines, in their own order. lines = [(rank, text)], rank 1 = never dropped first."""
    keep = sorted(sorted(range(len(lines)), key=lambda i: (lines[i][0], i))[:n])
    return [lines[i][1] for i in keep]


def session_lines(d, proj=None, live=False) -> list:
    """The block of one session. `proj` = what was projected for it. live = the session is still running."""
    c, pc, out, miss = d["c"], d.get("pc"), [], []
    ch = "" if not pc else f", {'up' if c >= pc else 'down'} {_n(abs(c - pc), 2)} points ({abs(c / pc - 1) * 100:.2f}%)"
    rng = "" if None in (d.get("h"), d.get("l")) else (
        f", {'after moving' if not live else 'moving'} between {_n(d['l'], 2)} and {_n(d['h'], 2)}")
    out.append((1, f"Nifty {'is at' if live else 'closed at'} {_n(c, 2)}{ch}{rng}."))
    loc = close_location(d)
    if loc is None:
        miss.append("day high and low")
    else:
        part = "top" if loc >= 2 / 3 else "bottom" if loc <= 1 / 3 else "middle"
        who = {"top": "buyers had", "bottom": "sellers had", "middle": "neither side had"}[part]
        if live:
            who = who.replace("had", "has" if part == "middle" else "have")
        out.append((5, f"The {'price is' if live else 'close was'} in the {part} third of the day's range, so {who} control."))
    if d.get("vix"):
        vp = d.get("vix_pct")
        out.append((4, f"India VIX {'is' if live else 'closed at'} {d['vix']:.2f}" + (
            "" if vp is None else f", {'up' if vp >= 0 else 'down'} {abs(vp):.1f}%, so traders paid {'more' if vp >= 0 else 'less'} for protection") + "."))
    else:
        miss.append("India VIX")
    if d.get("adv") or d.get("dec"):
        a, b = d.get("adv") or 0, d.get("dec") or 0
        out.append((6, f"{_n(a)} Nifty 50 stocks rose and {_n(b)} fell, so the move was {'broad' if max(a, b) >= 32 else 'mixed'}."))
    else:
        miss.append("Nifty 50 rising and falling stocks")
    o = _options_line(d)
    out.append((5, o)) if o else miss.append("option open interest")
    f = d.get("fut") or {}
    if f.get("last") and f.get("vwap"):
        oc = f.get("oi_chg")
        out.append((7, f"The future {'is' if live else 'ended'} {'above' if f['last'] >= f['vwap'] else 'below'} its average price of "
                   f"{_n(f['vwap'], 1)}" + ("" if oc is None else f", and its open interest {'rose' if oc >= 0 else 'fell'} by {_n(abs(oc))}") + "."))
    else:
        miss.append("future against its average price")
    if "traps" in d:
        for k in ("up", "dn"):
            p1 = price_trap({"traps": {k: d["traps"][k]}}) if k in d["traps"] else None
            if p1:
                out.append((2, f"{p1[0]}, after {p1[2]}."))
        st = d.get("stall") or {}
        w = [f"{a} stalled {_times(st[k][1])} near {_n(st[k][0])}" for k, a in (("r", "Rises"), ("s", "Falls")) if k in st]
        if w:
            out.append((2, f"{w[0]}{', and ' + w[1][0].lower() + w[1][1:] if len(w) > 1 else ''}."))
    else:
        miss.append("price traps and stall levels")
    t = None if d.get("traps") else trapped(d)  # the price trap is the stronger sign; the option prices speak only without one
    if t:
        out.append((3, f"{t[0]}: {t[1]}."))
    r = outcome(proj, d)
    if r:
        z = {"above": f"above {_n(proj['up'])}: buyers took control", "below": f"below {_n(proj['dn'])}: sellers took control",
             "between": f"between {_n(proj['dn'])} and {_n(proj['up'])}: sideways, no trigger"}[r["zone"]]
        out.append((3, f"Against the plan for this day, it {'is' if live else 'closed'} {z}."))
    return _cap(out, miss)


def next_lines(d, next_day, proj=None) -> list:
    """The projection block for `next_day`, from session d. Every line but the last "Not available" one ends with its reason."""
    p, out, miss = proj or projection(d), [], []
    c, exp = d["c"], d.get("exp")
    if p and "lo" in p:
        vp = d.get("vix_pct")
        out.append((1, f"The normal range is about {_n(p['lo'])} to {_n(p['hi'])}, due to India VIX at {d['vix']:.2f}"
                   + ("" if vp is None else f" ({vp:+.1f}% on the day)") + f", which means a one-day move of about {_n((p['hi'] - p['lo']) / 2)} points."))
    else:
        miss.append("VIX range")
    if p:
        s = sorted({round(p["s1"]), round(p["l"])}, reverse=True)
        r = sorted({round(p["r1"]), round(p["h"])})
        out.append((3, f"Support is {', then '.join(_n(x) for x in s)}, and resistance is {', then '.join(_n(x) for x in r)}, due to the day's "
                   "low and high and the pivot levels S1 and R1."))
        st = d.get("stall") or {}
        if "stall" in (p.get("up_by"), p.get("dn_by")):
            why = {"up": f"rises having stalled there {_times(st['r'][1])}" if p["up_by"] == "stall" else "that being the upper edge of the day and pivot levels",
                   "dn": f"falls having stalled there {_times(st['s'][1])}" if p["dn_by"] == "stall" else "that being the lower edge of the day and pivot levels"}
            out.append((1, f"A 15-minute close above {_n(p['up'])} targets {_n(p['up_to'])}, due to {why['up']}."))
            out.append((1, f"A 15-minute close below {_n(p['dn'])} targets {_n(p['dn_to'])}, and between the two wait, due to {why['dn']}."))
        else:
            out.append((1, f"Above {_n(p['up'])} buyers take control and {_n(p['r2'])} is next, below {_n(p['dn'])} sellers take control and "
                           f"{_n(p['s2'])} is next, and in between expect a sideways day, due to those being the outer edges of the last session."))
        kind, med = cpr_kind(d.get("hist"), p["tc"] - p["bc"])
        side = "above" if c > p["tc"] else "below" if c < p["bc"] else "inside"
        lean = {"above": "slightly positive", "below": "slightly negative", "inside": "neutral"}[side]
        size = {"narrow": " and a bigger move is more likely", "wide": " and a slow day is more likely"}.get(kind, "")
        w = f"a width of {_n(p['tc'] - p['bc'], 1)} points" + (f" ({kind}, 20-day middle value {_n(med, 1)})" if kind else "")
        out.append((4, f"The start is {lean}{size}, due to the close being {side} the CPR of {_n(p['bc'])} to {_n(p['tc'])} (pivot {_n(p['p'])}) with {w}."))
        if not kind:
            miss.append("20-day CPR comparison")
    else:
        miss.append("support, resistance and CPR (no day high and low)")
    o = oi_view(d)
    if o:
        ch = lambda x: "" if x is None else f", {x:+,.0f} today"  # noqa: E731
        lean = ("option sellers lean positive" if o["pcr"] >= 1.2 else "option sellers lean negative" if o["pcr"] <= 0.8
                else "option sellers show no clear side")
        out.append((3, f"Rises may slow near {_n(o['call'])}, falls may slow near {_n(o['put'])}, and {lean}, due to the largest call "
                   f"({_n(o['call_oi'])}{ch(o['d_call'])}) and put ({_n(o['put_oi'])}{ch(o['d_put'])}) open interest there and a put/call ratio of {o['pcr']:.2f}."))
        if o["d_call"] is None:
            miss.append("open interest change")
    else:
        miss.append("open interest by strike and put/call ratio")
    a = d.get("atm") or {}
    ce, pe = a.get("ce") or {}, a.get("pe") or {}
    if ce.get("px") and pe.get("px") and None not in (ce.get("theta"), pe.get("theta"), ce.get("delta"), pe.get("delta")):
        cost = ce["px"] + pe["px"]
        sk = None if None in (ce.get("iv"), pe.get("iv")) else pe["iv"] - ce["iv"]
        gam = "" if ce.get("gamma") is None else f", gamma {ce['gamma']:.4f}"
        leg = f"{_day(exp)} {_n(a['k'])}" if exp else _n(a["k"])
        out.append((5, f"An option buyer needs a fast move, due to the {leg} call and put together costing {_n(cost)} points and losing about "
                   f"{_n(abs(ce['theta'] + pe['theta']), 1)} a day (delta {ce['delta']:.2f} / {pe['delta']:.2f}{gam})."))
        if sk is not None:
            say = ("Traders fear a fall more than a rise" if sk >= 1 else "Traders chase a rise more than they fear a fall" if sk <= -1
                   else "Traders fear neither side more")
            out.append((6, f"{say}, due to put IV {pe['iv']:.1f}% against call IV {ce['iv']:.1f}% at the money."))
    else:
        miss.append("ATM delta, gamma, theta and IV skew")
    if "traps" not in d:
        miss.append("price traps and stall levels")
    pt = price_trap(d)
    t = None if pt else trapped(d)
    if pt:
        out.append((2, f"{pt[0]} {pt[1]}, due to {pt[2]}."))
    elif t:
        out.append((4, f"{t[0]}, due to {t[1]}."))
    f = d.get("fut") or {}
    if f.get("vwap"):
        up = f["last"] >= f["vwap"]
        out.append((7, f"{'Buyers' if up else 'Sellers'} hold the short-term edge, due to the future ending {'above' if up else 'below'} its "
                       f"average price of {_n(f['vwap'], 1)}."))
    else:
        miss.append("future against its average price")
    if exp == next_day:
        out.append((2, "It is expiry day, so option prices can swing sharply late in the day, due to the contracts ending that afternoon."))
    elif exp:
        out.append((8, f"It is not an expiry day, due to the next Nifty expiry being {_day(exp)}."))
    else:
        miss.append("next expiry")
    miss.append("FII and DII flow" if d.get("fii_dii") is None else "")
    return _cap(out, [m for m in miss if m])


def _cap(out, miss):
    n = MAX_LINES - 1 if miss else MAX_LINES
    return _pick(out, n) + ([f"Not available: {', '.join(miss)}."] if miss else [])


def blocks(prev, last, next_day, live=False, prev_proj=None) -> list:
    """The three blocks. prev / last = digests (prev may be None); prev_proj = the plan that was made for `prev`."""
    out = []
    if prev:
        out.append({"key": "yesterday", "title": f"Yesterday ({_day(prev['day'])})", "state": "final",
                    "lines": session_lines(prev, prev_proj)})
    else:
        out.append({"key": "yesterday", "title": "Yesterday", "state": "not available", "lines": ["Not available: no record of that session."]})
    if last:
        state = f"so far, {last.get('as_of') or '?'} IST" if live else "final"
        proj = (prev or {}).get("proj") or (projection(prev) if prev else None)
        out.append({"key": "today", "title": f"Today ({_day(last['day'])})", "state": state, "lines": session_lines(last, proj, live)})
        out.append({"key": "next", "title": f"Next day ({_day(next_day)})", "state": "from prices so far" if live else "projection",
                    "lines": next_lines(last, next_day)})
    else:
        for k, t in (("today", "Today"), ("next", f"Next day ({_day(next_day)})")):
            out.append({"key": k, "title": t, "state": "not available", "lines": ["Not available: no record of the last session yet."]})
    return out
