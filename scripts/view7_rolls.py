"""B-1801: append roll numbers for any new View 7 tag to docs/view7_rolls.json (oldest = 1). Never renumbers.
New tags are numbered in fno_multileg.VARIANTS order, after every tag already in the file. Run after adding variants."""
import json
import pathlib
import sys

R = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(R))
import fno_multileg  # noqa: E402

P = R / "docs" / "view7_rolls.json"
d = json.loads(P.read_text()) if P.exists() else {
    "_note": "B-1801: View 7 roll numbers, roll = age (oldest = 1), append-only. Display name <roll>_MULTI_<tag>. "
             "Run scripts/view7_rolls.py after adding a variant; never renumber.", "rolls": {}}
rolls = d["rolls"]
n = max(rolls.values(), default=0)
added = []
for v in fno_multileg.VARIANTS:
    if v["tag"] not in rolls:
        n += 1
        rolls[v["tag"]] = n
        added.append(f"{n}_MULTI_{v['tag']}")
P.write_text(json.dumps(d, indent=1) + "\n")
print(f"{len(added)} added", *added, sep="\n")
