#!/usr/bin/env python3
"""B-2183: drop exact copies (every field equal, id ignored) from a {"rows": [...]} table file, in place. Keeps the first copy
and the order. usage: dedupe_table_rows.py <file.json>. A file that cannot be read is left untouched; exit 0 always."""
import json
import os
import sys


def dedupe(rows):
    seen, out = set(), []
    for r in rows:
        k = json.dumps({a: b for a, b in r.items() if a != "id"}, sort_keys=True)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def main(path):
    try:
        with open(path) as f:
            d = json.load(f)
        rows = d["rows"]
        out = dedupe(rows)
    except Exception as e:  # noqa: BLE001
        print(f"{path}: not deduplicated ({type(e).__name__}), left as is")
        return 0
    if len(out) != len(rows):
        d["rows"] = out
        if "count" in d:
            d["count"] = len(out)
        with open(path + ".tmp", "w") as f:
            json.dump(d, f)
        os.replace(path + ".tmp", path)
    print(f"{path}: {len(rows)} -> {len(out)} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
