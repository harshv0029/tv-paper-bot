"""B-1933 (user 2026-12-08): Telegram bot messages for real trades and the :20 / 16:00 status checks.

Trade card (one per real entry attempt that PASSED the View 1 viability gate, i.e. every attempt except
skipped_strategy_not_viable): strategy, symbol, category, entry, exit, SL at, SL type (fixed / trailing + rule),
executed yes/no, and the reason when not executed. When any field changes the card is sent again with a
"Changed:" line naming each field old -> new.

Pure logic here (card fields, diff, text) plus a fire-and-forget sender. main.py `_tg_*` builds the cards from its
tables. Credentials come only from the Render env vars TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (never the repo,
never a log line). Unset = disabled, nothing is sent. No order code: read-only notifications.
"""
from __future__ import annotations

import html
import json
import os
import queue
import threading
import time
import urllib.parse
import urllib.request

FIELDS = (
    ("strategy", "Strategy"),
    ("pfnet", "PFnet"),
    ("hold_days", "Holding days"),
    ("symbol", "Symbol"),
    ("category", "Category"),
    ("entry", "Entry price"),
    ("exit", "Exit price"),
    ("sl", "SL at"),
    ("sl_type", "SL type"),
    ("executed", "Executed"),
    ("reason", "Reason"),
)
# An SL that trails can move every minute: SL-only changes go out at most once per this many seconds per card
# (the latest values win). Executed / exit / reason changes go out at once.
SL_ONLY_MIN_GAP_S = 300
MAX_TEXT = 3900  # Telegram's limit is 4096 characters per message

CATEGORY_LABELS = {
    "buy": "intraday buy", "short_sell": "intraday short", "swing": "swing (long)", "swing_short": "swing short",
    "options": "single-leg option", "options_multi": "multi-leg option", "futures": "futures",
    "bidirectional": "bidirectional", "commodity": "commodity", "currency": "currency", "news": "news",
}


# B-1935 (user 2026-12-09): Reason and Symbol in bold; PFnet + holding days under the strategy; an executed trade's
# whole card marked green. Telegram cannot colour text, so every line of an executed card starts with a green dot.
BOLD_FIELDS = ("symbol", "reason")
GREEN = "\U0001F7E2"  # green circle
# B-1938 (user 2026-12-09): a card whose paper qty was forced to 1 (the B-1507 gateway floor) is "light grey" as a whole:
# Telegram has no text colour, so every line starts with a white circle and is set in italics.
GREY = "\u26AA"  # white circle


# Render env var names, first set one wins (user 2026-12-08 set the _omni0029 names on Render).
TOKEN_ENV = ("TELEGRAM_BOT_TOKEN_omni0029", "TELEGRAM_BOT_TOKEN")
CHAT_ENV = ("TELEGRAM_CHAT_ID_omni0029", "TELEGRAM_CHAT_ID_0029", "TELEGRAM_CHAT_ID")


def _env(names) -> str:
    for n in names:
        v = (os.environ.get(n) or "").strip()
        if v:
            return v
    return ""


def enabled() -> bool:
    return bool(_env(TOKEN_ENV) and _env(CHAT_ENV))


def fmt_price(v) -> str | None:
    try:
        return f"Rs{float(v):,.2f}" if v is not None and float(v) > 0 else None
    except (TypeError, ValueError):
        return None


def fmt_num(v, nd: int) -> str | None:
    try:
        return f"{float(v):.{nd}f}" if v is not None else None
    except (TypeError, ValueError):
        return None


def norm(card: dict) -> dict:
    """The comparable card: every field as display text (None = not known yet)."""
    out = {}
    for k, _ in FIELDS:
        v = card.get(k)
        if k in ("entry", "exit", "sl"):
            v = fmt_price(v)
        elif k in ("pfnet", "hold_days"):
            v = fmt_num(v, 2 if k == "pfnet" else 1)
        elif k == "executed":
            v = None if v is None else ("YES" if v else "NO")
        elif v is not None:
            v = str(v).strip() or None
        out[k] = v
    return out


def diff(old: dict | None, new: dict) -> list:
    """[(field, old, new)] for every field that changed; [] when nothing did. `old` None = a new card."""
    if old is None:
        return []
    # A field the stored card never had (PFnet / holding days, added by B-1935) is not a change: no resend storm.
    return [(k, old.get(k), new.get(k)) for k, _ in FIELDS if k in old and old.get(k) != new.get(k)]


def sl_only(changes) -> bool:
    return bool(changes) and all(k in ("sl", "sl_type") for k, _, _ in changes)


def card_text(card: dict, changes=None, is_new=False) -> str:
    """Telegram HTML (parse_mode=HTML): every value escaped; Symbol and Reason bold; an executed card green."""
    n = norm(card)
    label = dict(FIELDS)
    esc = lambda x: html.escape(x, quote=False)  # noqa: E731
    head = "NEW TRADE" if is_new else "TRADE UPDATE"
    if n.get("exit"):
        head = "TRADE CLOSED" if not is_new else head
    lines = [f"{head} ({card.get('when_ist') or ''} IST)".replace(" ( IST)", "")]
    at = card.get("attempt_ist")  # B-1942: a card sent later than its attempt shows when the attempt really happened
    if at and at != card.get("when_ist"):
        lines.append(f"Attempted at {at} IST")
    if changes:
        lines.append("Changed: " + "; ".join(f"{label[k]} {o or '-'} -> {v or '-'}" for k, o, v in changes))
    lines = [esc(x) for x in lines]
    for k, lab in FIELDS:
        if k == "reason" and n.get("executed") == "YES" and not n.get("reason"):
            continue
        val = esc(n.get(k) or "-")
        lines.append(f"{lab}: <b>{val}</b>" if k in BOLD_FIELDS else f"{lab}: {val}")
    if n.get("executed") == "YES":
        lines = [f"{GREEN} {x}" for x in lines]
    elif card.get("paper_qty_forced"):
        lines = [f"{GREY} <i>{x}</i>" for x in lines]
    return "\n".join(lines)[:MAX_TEXT]


def status_text(title: str, sections) -> str:
    """sections: [(heading, [line, ...])]."""
    out = [title]
    for head, lines in sections:
        out.append("")
        out.append(head)
        out.extend(f"- {x}" for x in lines)
    return "\n".join(out)[:MAX_TEXT]  # plain text: send() escapes it for parse_mode=HTML


# ---------------------------------------------------------------------------------------------------------------
# Sender: a single daemon thread drains a bounded queue so a slow Telegram never blocks the scheduler or an order path.
_Q: "queue.Queue[str]" = queue.Queue(maxsize=200)
_STATE = {"sent": 0, "failed": 0, "dropped": 0, "last_error": None, "last_ok_ts": None}
_THREAD: list = []
_LOCK = threading.Lock()


def _post(text: str) -> None:
    token, chat = _env(TOKEN_ENV), _env(CHAT_ENV)
    data = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data, method="POST")
    with urllib.request.urlopen(req, timeout=15) as r:
        body = json.loads(r.read().decode() or "{}")
    if not body.get("ok"):
        raise RuntimeError(f"telegram not ok: {str(body.get('description'))[:120]}")


def _worker() -> None:
    while True:
        text = _Q.get()
        for attempt in range(3):
            try:
                _post(text)
                _STATE["sent"] += 1
                _STATE["last_ok_ts"] = time.time()
                break
            except Exception as e:  # noqa: BLE001 - the token is in the URL: never log the exception's URL text
                _STATE["last_error"] = type(e).__name__
                time.sleep(2 * (attempt + 1))
        else:
            _STATE["failed"] += 1
        time.sleep(1.1)  # Telegram: about 1 message a second per chat


def send(text: str, html_ready: bool = False) -> bool:
    """Queue one message (sent with parse_mode=HTML). Plain text is escaped here; card_text() output is already HTML
    (html_ready=True). False when disabled or the queue is full (counted as dropped)."""
    if not enabled():
        return False
    if not html_ready:
        text = html.escape(str(text))[:MAX_TEXT]
    with _LOCK:
        if not _THREAD or not _THREAD[0].is_alive():
            t = threading.Thread(target=_worker, name="telegram-send", daemon=True)
            t.start()
            _THREAD[:] = [t]
    try:
        _Q.put_nowait(text)
        return True
    except queue.Full:
        _STATE["dropped"] += 1
        return False


def status() -> dict:
    return {"enabled": enabled(), "queued": _Q.qsize(), **_STATE}
