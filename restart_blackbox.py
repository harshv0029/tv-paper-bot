"""B-2114: a small helper process that explains a frozen or dying bot.

22-Dec-2026: at 16:17:19 IST every thread of the bot stopped at the same moment (event loop, watchdog, git push) and the server
answered nothing until Render restarted it at 18:07. Nothing inside a frozen process can record why. This helper lives outside
it: the bot sends it one letter every few seconds, "W" from the watchdog thread and "L" from the event loop. When the letters
stop, or memory comes close to the limit, it asks the bot for the stack of every thread (signal SIGUSR1; Python's faulthandler
answers even when no Python code can run) and stores stacks and the last minutes of memory use in one file on the state-sync
branch. Standard library only, about 12 MB. It reads no trading data and never touches an order.

It also ends a bot that stays frozen for KILL_AFTER_S, so that Render starts it again (owner's yes, 23-Dec-2026). Frozen = neither
the watchdog nor the event loop has sent a letter; one of the two alone is recorded, never ended. 0 = off.
"""
import base64
import collections
import json
import os
import select
import signal
import sys
import time
import urllib.error
import urllib.request

PATH = "docs/tables/restart_blackbox.json"
FROZEN_S = 90
MEM_PCT = 92.0
AGAIN_S = 1800  # one record per reason in this time
KEEP = 12
STACK_CHARS = 9000
KILL_AFTER_S = 300
PAUSE_S = 60  # a longer gap between two of this helper's own rounds = the whole server was paused; only this much of it counts


def ist(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S IST", time.gmtime(ts + 19800))


class State:
    def __init__(self, now, limit_mb):
        self.w = self.l = None  # nothing is "frozen" before its first letter
        self.limit, self.told, self.curve = limit_mb, {}, collections.deque(maxlen=90)
        self.t0 = self.seen = now
        self.silent = 0.0

    def feed(self, data, now):
        if b"W" in data:
            self.w = now
        if b"L" in data:
            self.l = now
        self.silent = 0.0 if data or None in (self.w, self.l) else self.silent + min(now - self.seen, PAUSE_S)
        self.seen = now

    def reason(self, now, rss_mb):
        """The reason to record now, or None."""
        if not self.curve or now - self.curve[-1][0] >= 10:
            self.curve.append((round(now), round(rss_mb)))
        r = None
        if self.w is not None and now - self.w >= FROZEN_S:
            r = "whole_process_frozen"
        elif self.l is not None and now - self.l >= FROZEN_S:
            r = "event_loop_frozen"
        elif rss_mb / self.limit * 100 >= MEM_PCT:
            r = "memory_near_limit"
        if r is None or now - self.told.get(r, -1e18) < AGAIN_S:
            return None
        self.told[r] = now
        return r

    def frozen_for(self):
        """Seconds without any letter, while this helper itself was running. 0 until both letters have come once (start-up)."""
        return self.silent


def rss_mb(pid):
    with open(f"/proc/{pid}/statm") as f:
        return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576


def end(pid, wait=3.0):
    """SIGKILL. The kernel ignores that for a container's first process, so then the bot's own C handler (SIGUSR2 = _exit)."""
    for sig in (signal.SIGKILL, signal.SIGUSR2):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            return
        time.sleep(wait)


def short_stacks(text):
    """The bot's own frames first: library-only threads (idle pools) are dropped when the text is too long."""
    if len(text) <= STACK_CHARS:
        return text
    blocks = text.split("\n\n")
    own = [b for b in blocks if "/main.py" in b or "Current thread" in b]
    return "\n\n".join(own or blocks)[:STACK_CHARS]


def store(entry, opener=urllib.request.urlopen):
    repo, branch = os.environ.get("GITHUB_SYNC_REPO", "harshv0029/tv-paper-bot"), os.environ.get("BLACKBOX_BRANCH", "state-sync")
    url = f"https://api.github.com/repos/{repo}/contents/{PATH}"
    hdr = {"Authorization": f"Bearer {os.environ['GITHUB_SYNC_TOKEN']}", "Accept": "application/vnd.github+json", "User-Agent": "tv-paper-bot"}
    sha, rows = None, []
    try:
        with opener(urllib.request.Request(f"{url}?ref={branch}", headers=hdr), timeout=15) as r:
            cur = json.load(r)
        sha, rows = cur["sha"], json.loads(base64.b64decode(cur["content"])).get("rows") or []
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    body = {"message": "blackbox: " + entry["reason"], "branch": branch,
            "content": base64.b64encode(json.dumps({"rows": (rows + [entry])[-KEEP:]}).encode()).decode(), **({"sha": sha} if sha else {})}
    with opener(urllib.request.Request(url, data=json.dumps(body).encode(), headers=hdr, method="PUT"), timeout=20):
        pass


def read_ready(fd, wait):
    out = b""
    while select.select([fd], [], [], wait)[0]:
        chunk = os.read(fd, 65536)
        if not chunk:
            return out, True  # the bot has ended
        out, wait = out + chunk, 0.3
    return out, False


def main(pid, limit_mb, boot_ts, beat_fd=0, stack_fd=3, save=store):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # Render stops the bot; this process ends when the pipe closes
    st = State(time.time(), limit_mb)
    while True:
        data, ended = read_ready(beat_fd, 5)
        now = time.time()
        st.feed(data, now)
        try:
            rss = rss_mb(pid)
        except OSError:
            return "gone"
        if ended:
            return "ended"
        why = st.reason(now, rss)
        if why:
            try:
                os.kill(pid, signal.SIGUSR1)
                stacks = read_ready(stack_fd, 5)[0].decode("utf-8", "replace")
            except OSError as e:
                stacks = f"not read: {e}"
            entry = {"ts": now, "ist": ist(now), "boot_ts": boot_ts, "reason": why, "rss_mb": round(rss), "limit_mb": limit_mb,
                     "last_watchdog_ist": st.w and ist(st.w), "last_loop_ist": st.l and ist(st.l),
                     "memory_curve": [[time.strftime("%H:%M:%S", time.gmtime(t + 19800)), m] for t, m in st.curve],
                     "stacks": short_stacks(stacks)}
            for i in range(3):
                try:
                    save(entry)
                    break
                except Exception as e:  # noqa: BLE001
                    print(f"[blackbox] not stored ({type(e).__name__}), try {i + 1}", file=sys.stderr)
                    time.sleep(2 * i + 1)
        if KILL_AFTER_S and st.frozen_for() >= KILL_AFTER_S:
            end(pid)
            return "killed"


if __name__ == "__main__":
    main(int(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]))
