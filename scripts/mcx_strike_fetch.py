"""B-2210: move the bot's MCX option looks (/mcx-strike-log) of one or more IST days into OUT_DIR/mcx_strikes__<day>.jsonl.gz,
merged with the copy already on the release (OLD_DIR), so a restart of the bot never shortens a stored day. Reads only looks
newer than the stored copy. usage: mcx_strike_fetch.py <day> [day ...]"""
import gzip
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mcx_strike_log as msl  # noqa: E402

BASE = os.environ.get("BOT_URL", "https://tv-paper-bot-gdan.onrender.com")


def _get(day, after):
    h = {"User-Agent": "mcx-strike-log", "Accept-Encoding": "gzip"}
    if os.environ.get("KOTAK_NEO_API_TOKEN"):
        h["Authorization"] = "Bearer " + os.environ["KOTAK_NEO_API_TOKEN"]
    for attempt in (1, 2, 3):
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    f"{BASE}/mcx-strike-log?day={day}&after={after}", headers=h), timeout=110) as r:
                raw = r.read()
                return json.loads(gzip.decompress(raw) if r.headers.get("Content-Encoding") == "gzip" else raw)["rows"]
        except Exception as e:  # noqa: BLE001
            print(f"{day}: attempt {attempt} failed: {type(e).__name__}", flush=True)
            time.sleep(10)
    return None


def run(day, old_dir, out_dir, get=_get) -> int:
    name = f"mcx_strikes__{day}.jsonl.gz"
    old, p = [], os.path.join(old_dir, name)
    if os.path.exists(p):
        with gzip.open(p, "rt") as f:
            old = [json.loads(x) for x in f if x.strip()]
    new = get(day, 0 if not old else max(r["t"] for r in old))
    if new is None:
        return 1
    print(f"{day}: {len(old)} looks stored, {len(new)} new")
    if new:
        os.makedirs(out_dir, exist_ok=True)
        with gzip.open(os.path.join(out_dir, name), "wt", compresslevel=9) as f:
            for r in msl.merge(old, new):
                f.write(json.dumps(r, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(max([run(d, os.environ["OLD_DIR"], os.environ["OUT_DIR"]) for d in sys.argv[1:]] or [0]))
