#!/usr/bin/env python3
"""B-2042: per wired MCX cell, the sweep's own average hold (avg_held_hrs, avg_held_bars) from the category-sweep
results JSON. The View 1 max-hold slots fail a missing hold, so without this every MCX cell read not viable.
usage: mcx_cell_holds.py <sweep_results.json> <mcx_intraday_cells.json> <out.json>"""
import json
import sys


def main(res_p, cells_p, out_p):
    res = json.load(open(res_p))
    sweep = res.get("cells") or {}
    wired = json.load(open(cells_p)).get("cells") or []
    pooled = {}  # pooled_key -> [sum(n * hrs), sum(n)]: the hold of the same pooled line the registry PFnet comes from
    for s in sweep.values():
        if s.get("avg_held_hrs") is not None and s.get("n"):
            g = pooled.setdefault(s.get("pooled_key"), [0.0, 0])
            g[0] += float(s["avg_held_hrs"]) * int(s["n"]); g[1] += int(s["n"])
    out, missing = {}, []
    for c in wired:
        s = sweep.get(c["tag"])
        g = pooled.get(s.get("pooled_key")) if s else None
        if not s or not g or not g[1]:
            missing.append(c["tag"])
            continue
        out[c["tag"]] = {"pooled_avg_held_hrs": round(g[0] / g[1], 3), "pooled_n": g[1],
                         "avg_held_hrs": s.get("avg_held_hrs"), "avg_held_bars": s.get("avg_held_bars"),
                         "n": s.get("n"), "pfnet": s.get("pfnet")}
    json.dump({"source": res_p, "holds": out, "missing": missing}, open(out_p, "w"), indent=0, sort_keys=True)
    print(f"holds {len(out)} missing {len(missing)} of {len(wired)}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
