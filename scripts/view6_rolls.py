"""B-1800: append roll numbers for any new View 6 tag to docs/view6_rolls.json (oldest = 1). Never renumbers.
New tags are numbered in FNO_MOMO_ALL_VARIANTS order, after every tag already in the file. Run after adding variants."""
import json
import pathlib
import sys

R = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(R))
import main  # noqa: E402

P = R / "docs" / "view6_rolls.json"
d = json.loads(P.read_text())
rolls = d["rolls"]
n = max(rolls.values(), default=0)
added = []
for v in main.FNO_MOMO_ALL_VARIANTS:
    if v["tag"] not in rolls:
        n += 1
        rolls[v["tag"]] = n
        added.append(f"{n}_SINGLE_{v['tag']}")
P.write_text(json.dumps(d, indent=1) + "\n")
print(f"{len(added)} added", *added, sep="\n")
