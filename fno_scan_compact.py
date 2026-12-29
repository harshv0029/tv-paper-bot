#!/usr/bin/env python3
"""B-2248: the per-contract "checked" list of one View 6 paper scan, grouped by skip reason with a count.
29-Dec-2026: fno_momo_scan_log reached 121 MB in git (30 contracts written out for each of ~11,000 scans a day), over GitHub's
100 MB file limit, so the push of ALL git-tier tables was refused. Counts per reason are all any reader uses.
Used by main._fno_momo_scan_log and, as a command, by table-git-sync.yml on the exported table.
usage: fno_scan_compact.py <table.json>. A file that cannot be read is left untouched; exit 0 always."""
import json
import os
import sys


def compact(checked):
    """[{contract, skip}, ...] -> [{skip, n, contract: first one}, ...]. An entry with any other field is kept as it is."""
    out, groups = [], {}
    for c in checked or []:
        if not isinstance(c, dict) or set(c) != {"contract", "skip"}:
            out.append(c)
            continue
        g = groups.get(c["skip"])
        if g is None:
            g = groups[c["skip"]] = {"skip": c["skip"], "n": 0, "contract": c["contract"]}
            out.append(g)
        g["n"] += 1
    return out


def main(path):
    try:
        with open(path) as f:
            d = json.load(f)
        for r in d["rows"]:
            if str(r.get("checked") or "").startswith("["):
                r["checked"] = json.dumps(compact(json.loads(r["checked"])), separators=(",", ":"))
    except Exception as e:  # noqa: BLE001
        print(f"{path}: not compacted ({type(e).__name__}), left as is")
        return 0
    before = os.path.getsize(path)
    with open(path + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(path + ".tmp", path)
    print(f"{path}: {before / 1e6:.1f} MB -> {os.path.getsize(path) / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
