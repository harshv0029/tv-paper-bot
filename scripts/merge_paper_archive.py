#!/usr/bin/env python3
"""B-1940: merge a server paper-trade export into its git archive (union, deduplicated).

usage: merge_paper_archive.py <git_file> <server_export.json> <key_field,...>

The old rule ("server rows < git rows -> keep the git copy") froze both archives after B-1926 removed 1,652 duplicate
View 6 rows on the server (server 1,500 < git 3,080): 08-Dec never reached git. Now: every git row and every server row
is kept once per key (the server's copy wins, it carries the latest status), so a smaller server table can never
shrink the archive and duplicates already in git collapse. Prints one summary line; exit 0 always (a bad export is
reported and the git copy is left untouched)."""
import json
import sys
import time


def _key(r, fields):
    # B-2104: sig_bar_ts is text, so only numbers are rounded
    return tuple(round(float(r[f]), 3) if f.endswith("_ts") and isinstance(r.get(f), (int, float)) else r.get(f)
                 for f in fields)


def merge(git_rows, server_rows, fields):
    out = {}
    for r in git_rows:
        out.setdefault(_key(r, fields), r)
    for r in server_rows:
        k = _key(r, fields)
        old = out.get(k)
        # B-2093: the same source trade re-opened after a restart (later opened_ts, later price) never replaces the first
        if old and float(old.get("opened_ts") or 0) > 0 and float(r.get("opened_ts") or 0) - float(old["opened_ts"]) > 1:
            continue
        out[k] = r
    return sorted(out.values(), key=lambda r: (float(r.get("opened_ts") or 0), str(r.get("tag"))))


def main(argv):
    gf, sf, fields = argv[1], argv[2], argv[3].split(",")
    try:
        server = json.load(open(sf))["rows"]
    except Exception as e:  # noqa: BLE001
        print(f"{gf}: bad server export ({e}), git copy kept")
        return 0
    try:
        git = json.load(open(gf)).get("rows") or []
    except FileNotFoundError:
        git = []
    rows = merge(git, server, fields)
    if json.dumps(rows, sort_keys=True) == json.dumps(git, sort_keys=True):
        print(f"{gf}: no change ({len(rows)} rows)")
        return 0
    json.dump({"rows": rows, "synced_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, open(gf, "w"))
    print(f"{gf}: git {len(git)} + server {len(server)} -> {len(rows)} rows (deduplicated)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
