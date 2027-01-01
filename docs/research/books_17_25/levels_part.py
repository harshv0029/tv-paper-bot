STEP, FAR = 0.001, 0.30      # the index levels are looked for in steps of 0.1%, up to 30% away


def vols(legs, px, spot, t) -> list:
    """Each option's volatility behind its price now (None for a future)."""
    out = []
    for lg, p in zip(legs, px):
        if lg["option_type"] == "FUT":
            out.append(None)
            continue
        lo, hi = 0.02, 3.0
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if P.bs(spot, float(lg["strike"]), t, mid, lg["option_type"]) > p else (mid, hi)
        out.append(hi)
    return out


def leg_at(lg, p, v, spot, t, x) -> float:
    """This leg's price with the index at x now; a future moves with the index."""
    return p * x / spot if v is None else P.bs(x, float(lg["strike"]), t, v, lg["option_type"])


def loss_at(legs, px, vs, spot, t, x) -> float:
    """What the set loses per unit if the index goes to x now, against the prices px."""
    return sum(lg["side"] * (p - leg_at(lg, p, v, spot, t, x)) for lg, p, v in zip(legs, px, vs))


def levels(legs, px, spot, t, budget) -> dict:
    """{"lo", "hi", "worst"}: the nearest index level below and above at which the set loses `budget` a unit (None = not within 30%), and the
    largest loss inside them."""
    vs, out, worst = vols(legs, px, spot, t), {}, 0.0
    for name, d in (("lo", -1), ("hi", 1)):
        out[name] = None
        for i in range(1, int(FAR / STEP) + 1):
            x = spot * (1 + d * i * STEP)
            q = loss_at(legs, px, vs, spot, t, x)
            worst = max(worst, min(q, budget))
            if q >= budget:
                out[name] = round(x, 2)
                break
    return dict(out, worst=worst, vols=vs)
