"""B-2176 (user 2026-12-22): three short Nifty commentary blocks for View 6: the session before, the last session, the next
trading day. READ ONLY, NO TRADE EFFECT: pure functions, inputs in, lines out. Nothing here fetches, writes or trades, and
no trading module imports it (tests/test_b2173_a_nifty_commentary.py).

A "digest" is one session as a small dict (every field optional but day and c; a missing one is named, never guessed):
  day, final, as_of, o, h, l, c, pc (previous close), hl_src, vix, vix_pct, adv, dec
  exp (nearest expiry still alive after this session, YYYY-MM-DD), oi {strike: [CE, PE]}, doi {strike: [CE, PE]}, doi_from
  atm {k, ce: {px, vwap, iv, delta, gamma, theta}, pe: {...}}, fut {last, vwap, oi, oi_chg}
  px {strike: [CE, PE]}, avg {strike: [[average price, contracts] or None, ...]}, cvd / late {strike: [CE, PE]}: CVD (estimate)
  lot (shares per contract); fut also has cvd, cvd_low (since the session low); par = participant figures (participants())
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
LATE_FROM = "14:00"    # "late" CVD = the last hour and a half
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
    def _new(**k):
        return {"vol": None, "pv": 0.0, "v": 0.0, "px": None, "oi0": None, "cvd": 0.0, "late": 0.0, "dir": 0, "n": 0, "back": 0, **k}

    @staticmethod
    def _vw(s, px, vol, late=False):
        """Volume traded since the last sample x the price now; the volume before the first sample has no known price.
        CVD (estimate): the same volume, signed by whether the price rose or fell in that minute (unchanged = as before)."""
        s["n"] += 1
        s["back"] += s["vol"] is not None and vol < s["vol"]
        if s["px"] and px > 0 and px != s["px"]:
            s["dir"] = 1 if px > s["px"] else -1
        if s["vol"] is not None and vol > s["vol"] and px > 0:
            dv = vol - s["vol"]
            s["pv"] += dv * px
            s["v"] += dv
            s["cvd"] += dv * s["dir"]
            s["late"] += dv * s["dir"] if late else 0
        s["vol"] = vol if s["vol"] is None else max(vol, s["vol"])
        s["px"] = px if px > 0 else s["px"]

    def _solid(self, s) -> bool:
        """The leg's minute volume can carry an estimate: on the tape in 80% of the session's minutes, never running backwards."""
        return series_ok(self.series) and s["n"] >= PA_COVER * len(self.series) and s["back"] <= 1 and s["v"] > 0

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
            leg = self.legs.setdefault((w[3], float(w[1]), w[2]), self._new())
            self._vw(leg, float(g("lastPrice") or 0), float(g("numberOfContractsTraded") or 0), minute > LATE_FROM)
            oi = float(g("openInterest") or 0)
            if oi > 0:
                leg["oi0"] = oi if leg["oi0"] is None else leg["oi0"]
                leg["oi"], leg["t"] = oi, minute
            leg["g"] = {k: g(c) for k, c in (("iv", "iv_pct"), ("delta", "delta"), ("gamma", "gamma"), ("theta", "theta_per_day"))}
        if spot0:
            self.series.append((_mins(minute), spot0))
            if self.fut and spot0 <= self.lo:
                self.fut["low"] = self.fut["cvd"]
        self.atm = (p.get("atm") or {}).get(UNDERLYING, self.atm)
        f = (p.get("fut") or {}).get(UNDERLYING)
        if f and f[0]:
            self.fut = self.fut or self._new(oi0=f[2] or None, low=0.0)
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
        oi, doi, more = {}, {}, {"px": {}, "avg": {}, "cvd": {}, "late": {}}
        for (e, k, ot), s in self.legs.items():
            i = 0 if ot == "CE" else 1
            if e == exp and s["px"]:
                ok = self._solid(s)
                for f, v in (("px", s["px"]), ("avg", [round(s["pv"] / s["v"], 2), round(s["v"])] if s["v"] > 0 else None),
                             ("cvd", round(s["cvd"]) if ok else None), ("late", round(s["late"]) if ok else None)):
                    more[f].setdefault(f"{k:g}", [None, None])[i] = v
            if e == exp and s.get("oi"):
                oi.setdefault(f"{k:g}", [None, None])[i] = round(s["oi"])
                doi.setdefault(f"{k:g}", [None, None])[i] = round(s["oi"] - s["oi0"])
        return {"exp": iso, "oi": oi, "doi": doi, "doi_from": self.first, "atm": self._atm(exp), **more}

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
                "oi_chg": f["oi"] - f["oi0"] if f.get("oi") and f["oi0"] else None,
                **({"cvd": round(f["cvd"]), "cvd_low": round(f["cvd"] - f["low"])} if self._solid(f) else {})}


def chain_options(rows, exp_iso, spot, metrics, prev=None) -> dict:
    """The TapeAcc.options() fields from one chain read (the next expiry, on expiry day). OI change = against `prev` (the
    digest of the session before) when it holds the same expiry, else unknown."""
    oi, legs, px = {}, {}, {}
    for r in rows or []:
        k, ot = float(r.get("strikePrice") or 0), str(r.get("optionType") or "").upper()
        ot = {"CALL": "CE", "PUT": "PE"}.get(ot, ot)
        if k <= 0 or ot not in ("CE", "PE"):
            continue
        legs[(k, ot)] = r
        px.setdefault(f"{k:g}", [None, None])[0 if ot == "CE" else 1] = float(r.get("lastPrice") or 0) or None
        if r.get("openInterest"):
            oi.setdefault(f"{k:g}", [None, None])[0 if ot == "CE" else 1] = round(float(r["openInterest"]))
    out = {"exp": exp_iso, "oi": oi, "doi": {}, "atm": None, "px": px, "avg": {}, "cvd": {}, "late": {}}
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


def buyer_or_seller(d) -> tuple | None:
    """B-2191 (user 2026-12-23: buying a CE is the same view as selling a PE): both ways to trade a rise and a fall at the money,
    with where each breaks even at expiry. Returns (line, line on what is dearer or None)."""
    a = d.get("atm") or {}
    ce, pe, k = a.get("ce") or {}, a.get("pe") or {}, a.get("k")
    if not (k and ce.get("px") and pe.get("px")):
        return None
    line = (f"For a rise, buy the {_n(k)} call at {_n(ce['px'])} (needs Nifty above {_n(k + ce['px'])} by expiry) or sell the put at {_n(pe['px'])} "
            f"(keeps money above {_n(k - pe['px'])}); for a fall, buy the put (needs below {_n(k - pe['px'])}) or sell the call (keeps money below "
            f"{_n(k + ce['px'])}), due to a seller earning the time value a buyer pays, with a small fixed gain and a large open loss without a stop.")
    cl = [r[3] for r in d.get("hist") or [] if len(r) > 3 and r[3]]
    if len(cl) < 11 or None in (ce.get("iv"), pe.get("iv")):
        return line, None
    mv = [y / x - 1 for x, y in zip(cl, cl[1:])]
    real, iv = (sum(m * m for m in mv) / len(mv) * 252) ** 0.5 * 100, (ce["iv"] + pe["iv"]) / 2
    side = "sellers are paid well" if iv >= real * 1.1 else "buyers pay little" if iv <= real * 0.9 else "neither buyer nor seller has the edge"
    return line, f"On price alone {side}, due to options pricing {iv:.1f}% a year against {real:.1f}% that Nifty really moved in the last {len(mv)} sessions."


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
    bs = buyer_or_seller(d)
    if bs:
        out.append((3, bs[0]))
        if bs[1]:
            out.append((5, bs[1]))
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
    pf = (d.get("par") or {}).get("fii_fut")
    if pf is not None:
        ch = (d["par"].get("fii_fut_chg") or [None, None])
        ch = "" if None in ch else f" ({ch[0] - ch[1]:+,.0f} on the day)"
        out.append((4, f"Foreign funds (FII) lean {'positive' if pf > 0 else 'negative'}, due to a net {pf:+,.0f} index future contracts{ch}."))
    else:
        miss.append("FII and DII positions")
    return _cap(out, [m for m in miss if m])


def _cap(out, miss):
    n = MAX_LINES - 1 if miss else MAX_LINES
    return _pick(out, n) + ([f"Not available: {', '.join(miss)}."] if miss else [])


# ---------------------------------------------------------------- B-2299 (user 2026-12-31): Buy, Sell or Hold on top of each block
# The bot's own NIFTY rules (market_day.py), each with its PFnet over all backtest days at the traded cost and its score: the share of those trades that
# made money after charges. HOLD_SCORE = how often waiting was right (docs/research/nifty_hold_score_20261231.py: 4,254 days since 2008 with no rule due). Nothing else decides: the page's
# levels were tested as a signal on 2008-2026 days and lose (buy over the upper trigger 0.68, sell under the lower one 0.66).
RULES = {
    "freefall__nifty_down1pct__short__1h__sl0d45_eod__v1": ("SELL", "Nifty was 1% under the last close", 1.74, 54),
    "higherhigh__nifty_b70__long__1h__sl0d9_h3__v1": ("BUY", "Nifty was over the last session's high with 70% of the stocks up", 1.71, 55),
    "niftyvix__bothup3d_nifty__short__1d__sl2d0_sameday__v1": ("SELL", "India VIX had risen three days running while Nifty rose", 1.62, 59),
    "niftyvix__vixdn8_nifty__long__1d__sl4d0_h10__v1": ("BUY", "India VIX had fallen 8% or more the day before", 1.40, 55),
    "ind15__fivevote_nifty__short__15m__sl0d45_eod__v1": ("SELL", "the 15-minute indicator said Sell", 2.60, 66),
    "postholiday__nifty__short__1d__sl0d45_sameday__v1": ("SELL", "it was the first session after a market holiday", 1.50, 41),   # B-2315
    # B-2374 / B-2377: the daily rules of the books, book_index.py
    "book64_idx__turndown_bull_nifty__short__1d__atr1_sameday__v1": ("SELL", "the 10-day average of the daily moves turned down in a rising market", 1.36, 52),
    "book60_idx__falsehigh_bull_nifty__short__1d__atr1_sameday__v1": ("SELL", "a new 10-day high of under 2% failed in a rising market", 1.31, 53),
    "book67_idx__beforenewmoon_bull_nifty__short__1d__atr1d5_sameday__v1": ("SELL", "three to four days before the new moon in a rising market", 1.77, 64),
    "book33_idx__stochdown80_bear_nifty__short__1d__atr1d5_sameday__v1": ("SELL", "stochastic fell through 80 under the 50-day average", 2.15, 68),
    "book68_idx__low2atema_bull_nifty__short__1d__atr1_sameday__v1": ("SELL", "second lower low at a falling 20-day average", 2.45, 67),
    "book58_idx__gapover3dhigh_wed_nifty__short__1d__atr1_sameday__v1": ("SELL", "Tuesday closed up and today opened over the 3-day high", 1.56, 53),
    "book67_idx__beforenewmoon_bear_nifty__long__1d__atr2d5_h3__v1": ("BUY", "three to four days before the new moon in a falling market", 3.64, 64),
    "book66_idx__fall2d5pct_bull_nifty__long__1d__atr4_h10__v1": ("BUY", "fell 2.5% or more in a day in a rising market", 11.95, 74),
    "book46_idx__macddivergence_nifty__long__1d__atr1_h10__v1": ("BUY", "MACD turned up at a higher low while the index made a lower one", 3.96, 57),
    "book33_idx__stochup20_bull_nifty__long__1d__atr2d5_h5__v1": ("BUY", "stochastic rose through 20 over the 50-day average", 3.27, 67),
    "book58_idx__sixdayreversal_nifty__long__1d__atr4_h10__v1": ("BUY", "closed over the last 3 closes within 3 days of a close under the 6-day low", 1.61, 56),
    "book58_idx__rsi8up40_yieldfalling_nifty__long__1d__atr4_h20__v1": ("BUY", "RSI 8 rose through 40 while the US 10-year yield is under its 200-day average", 2.07, 62),
}
HOLD_SCORE = 50
RULES_LIVE_FROM = "2027-01-01"      # the first full session with all the rules and a live Nifty price


def _if_then(close, high, when):
    return f"Sell if Nifty is at or under {_n(0.99 * close)} {when}, buy if it is over {_n(high)} with 70% of the stocks up"


def verdict(day, trades, prev=None, mins=None) -> dict:
    """Buy / Sell / Hold of one session: what the tested rules did. trades = View 8 rows of RULES; prev = the session before; mins = now while live."""
    mine = [t for t in trades if t["day"] == day and t["tag"] in RULES]
    sides = {RULES[t["tag"]][0] for t in mine}
    if len(sides) == 1:
        def one(t):
            r = RULES[t["tag"]]
            res = f"closed {t['net_pct']:+.2f}%" if t["status"] == "closed" and t.get("net_pct") is not None else t["status"]
            return f"{r[1]} (PFnet {r[2]:.2f}, in at {t['at']}, {res})"
        return {"call": sides.pop(), "score": max(RULES[t["tag"]][3] for t in mine), "why": "; ".join(one(t) for t in mine) + "."}
    if sides:
        return {"call": "HOLD", "score": HOLD_SCORE, "why": "the tested rules disagree, one says buy and one says sell."}
    held = [t for t in trades if t["day"] < day and t["tag"] in RULES and (t["status"] == "open" or (t.get("closed_day") or "") > day)]
    why = f"keep the {RULES[held[0]['tag']][0].lower()} of {_day(held[0]['day'])}" if held else "none of the tested Nifty rules has fired" if mins is not None else \
        "none of the tested Nifty rules fired"
    if day < RULES_LIVE_FROM and not held:
        why += " (they were not all live yet)"
    left = [x for x in (615, 675, 735, 795) if mins is not None and x >= mins]
    if left and (prev or {}).get("c") and prev.get("h"):
        why += ". " + _if_then(prev["c"], prev["h"], "at " + _or([f"{x // 60}:{x % 60:02d}" for x in left]))
    return {"call": "HOLD", "score": RULES[held[0]["tag"]][3] if held else HOLD_SCORE, "why": why + "."}


def _or(xs):
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " or " + xs[-1]


def next_verdict(d, trades, live=False, holiday=False) -> dict:
    """Buy / Sell / Hold for the open of the next session, from the finished (or, while live, current) Nifty and VIX closes.
    holiday: the market is closed on a weekday between the last session and the next one."""
    import market_day
    rows = [r for r in (d or {}).get("hist") or [] if len(r) > 4 and r[3] and r[4]][-4:]
    if not d or not rows or rows[-1][0] != d["day"] or len(rows) < 4:
        return {"call": "HOLD", "score": None, "why": "the last four closes of Nifty and India VIX are not all there, so no rule can say more."}
    ev, tail = market_day.events_daily([r[3] for r in rows], [r[4] for r in rows]), " (from prices so far, can change by the close)" if live else ""
    if holiday and "vix_drop" in ev:
        return {"call": "HOLD", "score": HOLD_SCORE, "why": f"the tested rules disagree: sell after a holiday, buy after a fall in India VIX{tail}."}
    if holiday:
        return {"call": "SELL", "score": 41, "why": "from 9:20, out the same day: the first session after a market holiday (PFnet 1.50)."}
    if "both_up3" in ev and "vix_drop" not in ev:
        return {"call": "SELL", "score": 59, "why": f"from 9:20, out the same day: India VIX rose three days running while Nifty rose (PFnet 1.62){tail}."}
    if "vix_drop" in ev and "both_up3" not in ev:
        return {"call": "BUY", "score": 55, "why": f"from 9:20, held up to 10 sessions: India VIX fell 8% or more (PFnet 1.40){tail}."}
    held = [t for t in trades if t["tag"] in RULES and t["status"] == "open" and RULES[t["tag"]][0] == "BUY"]
    why = f"keep the buy of {_day(held[0]['day'])}" if held else f"no rule on the last four closes trades the open{tail}; the book rules are judged at 9:15"
    if d.get("h"):
        why += ". " + _if_then(d["c"], d["h"], "at 10:15, 11:15, 12:15 or 13:15")
    return {"call": "HOLD", "score": RULES[held[0]["tag"]][3] if held else HOLD_SCORE, "why": why + "."}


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


# ---------------------------------------------------------------- participants and the numbers table
WHO = (("fii", "FII"), ("dii", "DII"), ("pro", "Pro"), ("client", "Retail"))


def participants(row, before=None) -> dict:
    """Digest form of one day of fii_dii_flows.json (open contracts at the close): {who}_fut / _call / _put = net,
    {who}_fut_chg = [longs added, shorts added] against `before`, the previous trading day's row. A null stays out."""
    out = {}
    for w, _ in WHO:
        for k, f in (("fut", "fut_idx_net"), ("call", "opt_idx_call_net"), ("put", "opt_idx_put_net")):
            if (row or {}).get(f"{w}_{f}") is not None:
                out[f"{w}_{k}"] = row[f"{w}_{f}"]
        p = [((row or {}).get(f"{w}_fut_idx_{x}"), (before or {}).get(f"{w}_fut_idx_{x}")) for x in ("long", "short")]
        if None not in p[0] + p[1]:
            out[f"{w}_fut_chg"] = [a - b for a, b in p]
    return out


def _atm_strike(d):
    k = (d.get("atm") or {}).get("k") or d.get("k")
    ks = [float(x) for x in d.get("px") or d.get("oi") or {}]
    return k or (min(ks, key=lambda x: abs(x - d["c"])) if ks and d.get("c") else None)


def _leg_cell(items, ot, fmt) -> str | None:
    """'25,600 CE: 11,524,370; ...' from [(strike, value or None)]."""
    w = [f"{_n(k)} {ot}: {fmt(v)}" for k, v in items if v is not None]
    return "; ".join(w) or None


def option_cells(d, i, week=()) -> dict:
    """The option rows of one session for side i (0 call, 1 put). Open interest and CVD in shares (contracts x lot).
    week = the digests of the same expiry up to and including this session, or () when one of them is missing."""
    ot, lot = ("CE", "PE")[i], d.get("lot")
    at, k = lambda f, s: ((d.get(f) or {}).get(f"{s:g}") or [None, None])[i], _atm_strike(d)  # noqa: E731
    if k is None or not lot:
        return {}
    sh = lambda v: _n(v * lot)  # noqa: E731
    plus = lambda v: f"{v * lot:+,.0f}"  # noqa: E731
    doi = sorted(((v[i], float(s)) for s, v in (d.get("doi") or {}).items() if v[i] and v[i] > 0), reverse=True)[:3]
    ois = [(v[i], float(s)) for s, v in (d.get("oi") or {}).items() if v[i]]
    keys = list(dict.fromkeys([k] + [s for _, s in doi[:2]]))
    avg = at("avg", k)
    out = {"px": _leg_cell([(k, at("px", k))], ot, lambda v: _n(v, 2)), "avg": _leg_cell([(k, avg and avg[0])], ot, lambda v: _n(v, 2)),
           "oi": _leg_cell([(k, at("oi", k))], ot, sh), "add": _leg_cell([(s, v) for v, s in doi], ot, plus),
           "wall": _leg_cell([(max(ois)[1], max(ois)[0])], ot, sh) if ois else None,
           "cvd": _leg_cell([(s, at("cvd", s)) for s in keys], ot, plus), "cvd_late": _leg_cell([(s, at("late", s)) for s in keys], ot, plus)}
    if week:
        g = lambda x, f, s: ((x.get(f) or {}).get(f"{s:g}") or [None, None])[i]  # noqa: E731
        a = [g(x, "avg", k) for x in week]
        if all(a):
            out["wavg"] = _leg_cell([(k, sum(p * v for p, v in a) / sum(v for _, v in a))], ot, lambda v: _n(v, 2))
        out["cvd_week"] = _leg_cell([(s, sum(c) if None not in c else None) for s in keys for c in [[g(x, "cvd", s) for x in week]]], ot, plus)
    return out


TABLE = (  # (group, key, param); keys ending in "*" are shown only when a dated heard value exists for a day on the page
    ("Price", "open", "Open"), ("Price", "high", "Day high"), ("Price", "low", "Day low"), ("Price", "close", "Close"),
    ("Price", "fall", "Fall from the high in one 15-minute bar, or within 45 minutes (points)"),
    ("Price", "rise", "Rise from the low in one 15-minute bar, or within 45 minutes (points)"),
    ("Price", "recovery", "Recovery from the low to the close (points)"), ("Price", "vix", "India VIX"),
    ("Levels", "range", "Normal range (from VIX)"), ("Levels", "up", "Upper trigger"), ("Levels", "up_to", "Upper target"),
    ("Levels", "dn", "Lower trigger"), ("Levels", "dn_to", "Lower target"), ("Levels", "sideways", "Sideways zone"),
    ("Levels", "stall_r", "Price stopped twice above"), ("Levels", "stall_s", "Price stopped twice below"),
    ("Levels", "p", "Pivot"), ("Levels", "cpr", "CPR"), ("Levels", "r1", "Resistance 1 (R1)"), ("Levels", "s1", "Support 1 (S1)"),
    ("Levels", "video_r1*", "Resistance 1 (video's own formula)"), ("Levels", "video_s1*", "Support 1 (video's own formula)"),
    ("Future", "fut_close", "Close"), ("Future", "fut_vwap", "Average price of the day"), ("Future", "fut_doi", "New open interest (shares)"),
    ("Future", "fut_cvd", "CVD (estimate), day"), ("Future", "fut_cvd_low", "CVD (estimate), since the day low"),
    *((g, f"{c}_{k}", t) for g, c in (("Calls", "call"), ("Puts", "put")) for k, t in (
        ("px", "Price at the money"), ("avg", "Average price of the day"), ("wavg", "Average price, this expiry"),
        ("trig", "Trigger price (average price of the day before)"), ("oi", "Open interest at the money"),
        ("wall", "Biggest open interest"), ("add", "Biggest new open interest"), ("cvd", "CVD (estimate), day"),
        ("cvd_late", "CVD (estimate), after 14:00"), ("cvd_week", "CVD (estimate), this expiry"))),
    *(("Participants", f"{w}_{k}", f"{n}: {t}") for w, n in WHO for k, t in (
        ("fut", "net index futures"), ("fut_chg", "index futures added today"), ("call", "net calls"), ("put", "net puts"))),
    ("Participants", "video_score*", "Market score out of 10 (video's own formula)"),
)


def _levels(p) -> dict:
    if not p:
        return {}
    f = lambda k: _n(p[k], 2) if p.get(k) is not None else None  # noqa: E731
    pair = lambda a, b: f"{_n(p[a])} - {_n(p[b])}" if p.get(a) is not None and p.get(b) is not None else None  # noqa: E731
    return {"range": pair("lo", "hi"), "up": f("up"), "up_to": f("up_to"), "dn": f("dn"), "dn_to": f("dn_to"), "sideways": pair("dn", "up"),
            "p": f("p"), "cpr": pair("bc", "tc"), "r1": f("r1"), "s1": f("s1")}


def _trigger_cells(d) -> dict:
    """The day's average price of the ATM legs: the price to watch on the next day (only while that expiry is alive)."""
    k = _atm_strike(d or {}) if (d or {}).get("exp") else None
    if k is None:
        return {}
    v = ((d.get("avg") or {}).get(f"{k:g}") or [None, None])
    return {f"{c}_trig": _leg_cell([(k, v[i] and v[i][0])], ("CE", "PE")[i], lambda x: _n(x, 2)) for i, c in enumerate(("call", "put"))}


def day_cells(d, plan=None, before=None, week=()) -> dict:
    """{row key: text} of one session: what happened, plus the levels planned for it (`plan`, made the day before)."""
    if not d:
        return {}
    f = lambda k: _n(d[k], 2) if d.get(k) is not None else None  # noqa: E731
    out = {"open": f("o"), "high": f("h"), "low": f("l"), "close": f("c"), "vix": f("vix"), **_levels(plan), **_trigger_cells(before)}
    if None not in (d.get("l"), d.get("c")):
        out["recovery"] = _n(d["c"] - d["l"], 2)
    for k, t in (("fall", "up"), ("rise", "dn")):
        x = (d.get("traps") or {}).get(t)
        out[k] = f"at least {_n(x['pts'])}" + (" (one bar)" if x["same_bar"] else "") if x else "no sharp turn" if "traps" in d else None
    if "stall" in d:
        for k in ("r", "s"):
            x = d["stall"].get(k)
            out[f"stall_{k}"] = f"{_n(x[0], 2)} ({_times(x[1])})" if x else "none"
    fu, lot = d.get("fut") or {}, d.get("lot")
    out.update(fut_close=_n(fu["last"], 2) if fu.get("last") else None, fut_vwap=_n(fu["vwap"], 2) if fu.get("vwap") else None,
               fut_doi=f"{fu['oi_chg'] * lot:+,.0f}" if fu.get("oi_chg") is not None and lot else None,
               fut_cvd=f"{fu['cvd'] * lot:+,.0f}" if fu.get("cvd") is not None and lot else None,
               fut_cvd_low=f"{fu['cvd_low'] * lot:+,.0f}" if fu.get("cvd_low") is not None and lot else None)
    for i, c in enumerate(("call", "put")):
        out.update({f"{c}_{k}": v for k, v in option_cells(d, i, week).items()})
    for k, v in (d.get("par") or {}).items():
        out[k] = f"longs {v[0]:+,.0f}, shorts {v[1]:+,.0f}" if k.endswith("_chg") else f"{v:+,.0f}"
    return out


def next_cells(d, plan=None) -> dict:
    """Projections only: levels, triggers, targets, range. Nothing observed (open interest, flows, CVD) is carried over."""
    out = {**_levels(plan), **_trigger_cells(d)}
    for k in ("r", "s"):
        x = ((d or {}).get("stall") or {}).get(k)
        if x and plan and plan.get("up_by" if k == "r" else "dn_by") == "stall":
            out[f"stall_{k}"] = _n(x[0], 2)
    return out


def table(columns, heard=None) -> dict:
    """columns = [(ISO date, {row key: text}, is_next)] x 3. One row per parameter; a cell is {"t", "s"} with s = own | heard |
    none. The bot's own value always wins; a heard one shows only in the column of its own date, and never on a next day
    except the video's own levels, which were said about that day."""
    out = []
    for g, key, name in TABLE:
        only, k, cells = key.endswith("*"), key.rstrip("*"), []
        for day, vals, nxt in columns:
            h = ((heard or {}).get(day) or {}).get(k) if not nxt or (only and g == "Levels") else None
            v = None if only else vals.get(k)
            cells.append({"t": v, "s": "own"} if v else {"t": h, "s": "heard"} if h else {"t": "\u2013" if nxt or only else "Not available", "s": "none"})
        if not only or any(c["s"] == "heard" for c in cells):
            out.append({"g": g, "p": name, "k": k, "c": cells})
    return {"cols": [{"h": h, "d": dt.date.fromisoformat(c[0]).strftime("%d-%b-%Y")} for h, c in
                     zip(("Previous market day", "Today", "Next day"), columns)], "rows": out}
