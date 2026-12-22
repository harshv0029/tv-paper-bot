"""B-2108 (user 2026-12-22: "Make the render dashboard otp based login ... 6 digit ... Max 5 attempts ... cool down of
5 min"): one ASGI middleware in front of every route. A browser without a session gets a page that asks only for the
6-digit Authenticator (TOTP) code; anything else gets a 401 JSON.

- Off until DASHBOARD_TOTP_SECRET is set on the server; until then a browser gets the first-time setup page (QR code,
  test code, Render steps, "Later"). The page cannot save the key: the first stranger to open it could. A set but unusable key keeps the dashboard CLOSED.
- /health (Render's uptime check) and /webhook (own secret) stay open.
- GitHub workflows pass with KOTAK_NEO_API_TOKEN (Bearer, Basic password from ~/.netrc, or the existing ?token=).
- 5 wrong codes from one address = 5 min lock. Addresses can be faked, so GLOBAL_MAX wrong codes from everyone
  together within 5 min also pause new logins for 5 min; browsers already signed in are never affected.
- A code works once. The session cookie is signed with the TOTP key: valid 12 h, survives a restart, and dies when
  the key is changed.
The state is in memory only (no Upstash, no DB). No trading path is touched."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from http.cookies import SimpleCookie
from urllib.parse import parse_qs

import pyotp

OPEN_PATHS = {"/health", "/webhook"}
COOKIE = "dash_session"
LATER_COOKIE = "dash_setup_later"  # "Later" on the first-time setup page: no pop-up for a day
SESSION_SEC = 12 * 3600
MAX_WRONG = 5
LOCK_SEC = 300
GLOBAL_MAX = 30
MAX_ADDRS = 5000
MAX_BODY = 1024

_ALL = "*"  # the everyone-together counter
_FAILS: dict = {}  # address -> {"wrong": [timestamps], "until": lock end}
_LAST_STEP = {"step": -1}


def reset_state() -> None:
    _FAILS.clear()
    _LAST_STEP["step"] = -1


def _key() -> str:
    return "".join(os.environ.get("DASHBOARD_TOTP_SECRET", "").split()).replace("-", "").upper().rstrip("=")


def key_usable(key: str) -> bool:
    try:
        return len(base64.b32decode(key + "=" * (-len(key) % 8))) >= 10
    except Exception:  # noqa: BLE001 - any bad key is simply unusable
        return False


def _sign(key: str, msg: str) -> str:
    return hmac.new(b"dash-session-v1:" + key.encode(), msg.encode(), hashlib.sha256).hexdigest()


def make_cookie(key: str, now: float) -> str:
    msg = f"{int(now) + SESSION_SEC}.{secrets.token_hex(8)}"
    return f"{msg}.{_sign(key, msg)}"


def cookie_ok(key: str, value: str, now: float) -> bool:
    msg, _, sig = (value or "").rpartition(".")
    if not msg or not hmac.compare_digest(sig.encode(), _sign(key, msg).encode()):
        return False
    return now < int(msg.split(".")[0])  # signed by us, so it is well formed


def _token_ok(headers: dict, query: bytes) -> bool:
    want = os.environ.get("KOTAK_NEO_API_TOKEN", "")
    if not want:
        return False
    given = [v for v in parse_qs(query.decode("latin-1")).get("token", [])]
    scheme, _, rest = headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer":
        given.append(rest.strip())
    elif scheme.lower() == "basic":
        try:
            given.append(base64.b64decode(rest).decode().partition(":")[2])
        except Exception:  # noqa: BLE001
            pass
    return any(hmac.compare_digest(g.encode(), want.encode()) for g in given)


def _address(headers: dict, scope) -> str:
    return (headers.get("cf-connecting-ip") or headers.get("true-client-ip")
            or headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (scope.get("client") or ("?",))[0])[:64]


def lock_left(addr: str, now: float) -> int:
    """Whole seconds until this address may try again (0 = may try now)."""
    until = max(_FAILS.get(a, {}).get("until", 0) for a in (addr, _ALL))
    return max(0, int(-(-(until - now) // 1)))


def _record_wrong(addr: str, now: float) -> None:
    if len(_FAILS) > MAX_ADDRS:
        for a in [a for a, f in _FAILS.items() if a != _ALL and f["until"] <= now
                  and (not f["wrong"] or f["wrong"][-1] < now - LOCK_SEC)]:
            del _FAILS[a]
    for a, limit in ((addr, MAX_WRONG), (_ALL, GLOBAL_MAX)):
        f = _FAILS.setdefault(a, {"wrong": [], "until": 0})
        f["wrong"] = [t for t in f["wrong"] if t > now - LOCK_SEC] + [now]
        if len(f["wrong"]) >= limit:
            f["wrong"], f["until"] = [], now + LOCK_SEC


def try_code(key: str, addr: str, code: str, now: float) -> dict:
    """{"ok": True} or {"ok": False, "left": tries left, "wait": seconds locked}."""
    wait = lock_left(addr, now)
    if wait:
        return {"ok": False, "left": 0, "wait": wait}
    step = int(now // 30)
    if len(code) == 6 and code.isascii() and code.isdigit():
        totp = pyotp.TOTP(key)
        for s in (step, step - 1, step + 1):  # +-30 s for a phone clock that is slightly off
            if s > _LAST_STEP["step"] and hmac.compare_digest(totp.generate_otp(s), code):
                _LAST_STEP["step"] = s
                _FAILS.pop(addr, None)
                return {"ok": True}
    _record_wrong(addr, now)
    wait = lock_left(addr, now)
    return {"ok": False, "left": 0 if wait else MAX_WRONG - len(_FAILS[addr]["wrong"]), "wait": wait}


_STYLE = """<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Dashboard login</title><style>
:root{color-scheme:light dark}*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;font:16px system-ui,sans-serif;background:#f4f5f7;color:#16181d}
main{width:min(340px,calc(100vw - 32px));padding:28px;border-radius:14px;background:#fff;box-shadow:0 4px 24px #0002;text-align:center}
h1{font-size:19px;margin:0 0 6px}p{margin:8px 0;color:#5b6270;font-size:14px}
input{width:100%;padding:12px 0;font:600 30px ui-monospace,monospace;letter-spacing:.3em;text-indent:.3em;text-align:center;border:1px solid #b9bfca;border-radius:10px;background:transparent;color:inherit;margin:12px 0}
button,a.b{display:block;width:100%;padding:12px;margin-top:10px;border:0;border-radius:10px;background:#1f5eff;color:#fff;font:600 16px system-ui;text-decoration:none;cursor:pointer}
button:disabled,input:disabled{opacity:.5}#m{min-height:20px;color:#c0262d}#m.ok{color:#16803c}h2{font-size:15px;margin:22px 0 6px}#q svg{width:200px;height:200px;border-radius:10px}#s{margin:24px 0}.g{background:#8883;color:inherit}[hidden]{display:none!important}code{display:block;word-break:break-all;font-size:18px;margin:14px 0}
@media(prefers-color-scheme:dark){body{background:#101216;color:#eceef2}main{background:#1a1d23}p{color:#a2a9b7}#m{color:#ff8087}}
</style>"""

LOGIN_PAGE = "<!doctype html><html lang=en>" + _STYLE + """<main><h1>Dashboard login</h1>
<p>Enter the 6-digit code from your Authenticator app.</p>
<form id=f><input id=c aria-label="6-digit code" inputmode=numeric autocomplete=one-time-code maxlength=6 autofocus>
<button id=b>Log in</button></form><p id=m role=alert></p></main><script>
const c=document.getElementById('c'),b=document.getElementById('b'),m=document.getElementById('m');let busy=0,end=0;
function off(x){c.disabled=b.disabled=!!x}
function tick(){const s=Math.ceil((end-Date.now())/1000);if(s>0){off(1);m.textContent='Too many wrong codes. Try again in '+
Math.floor(s/60)+':'+String(s%60).padStart(2,'0');setTimeout(tick,500)}else{off(0);m.textContent='';c.focus()}}
function lock(s){end=Date.now()+s*1000;tick()}
async function go(){if(busy||c.value.length!=6)return;busy=1;off(1);let t='';try{
const r=await fetch('/login',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({code:c.value})});
const d=await r.json();if(d.ok){try{sessionStorage.removeItem('dash_new_key')}catch(_){}location.reload();return}c.value='';if(d.wait){busy=0;lock(d.wait);return}
t=d.error||('Wrong code. '+d.left+(d.left==1?' try':' tries')+' left.')}catch(e){t='Could not reach the server. Try again.'}
busy=0;off(0);m.textContent=t;c.focus()}
c.oninput=()=>{c.value=c.value.replace(/\\D/g,'');go()};document.getElementById('f').onsubmit=e=>{e.preventDefault();go()};
const w=__WAIT__;if(w)lock(w);</script></html>"""

SETUP_PAGE = "<!doctype html><html lang=en>" + _STYLE + """<main id=s><h1>Set up dashboard login</h1>
<p>First time only. The key is made in this browser and is not sent to the server.</p>
<h2>1. Add the key to your Authenticator app</h2><div id=q></div><a class=b id=o>On this phone: open Authenticator</a>
<p>Or type it in by hand:</p><code id=k></code>
<h2>2. Test it</h2><p>Enter the 6-digit code the app shows now.</p>
<input id=c aria-label="6-digit code" inputmode=numeric autocomplete=one-time-code maxlength=6><p id=m role=alert></p>
<div id=n hidden><h2>3. Save the key in Render</h2>
<p>Render &rarr; this service &rarr; Environment &rarr; add <b>DASHBOARD_TOTP_SECRET</b> with this key as the value, then save.
Render restarts, so do this outside market hours. Never share the key.</p>
<button id=y>Copy key</button><p>After the restart, reload this page: it asks for the 6-digit code.</p></div>
<button id=l class=g>Later</button></main><script src="/static/qrcode.js"></script><script>
const $=x=>document.getElementById(x),A='ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';let k='';
// kept for this tab only, so switching to the Authenticator app and back never swaps the key
try{k=sessionStorage.getItem('dash_new_key')||''}catch(_){}
if(!/^[A-Z2-7]{32}$/.test(k)){k=[...crypto.getRandomValues(new Uint8Array(32))].map(x=>A[x&31]).join('');try{sessionStorage.setItem('dash_new_key',k)}catch(_){}}
const uri='otpauth://totp/TradingBot?secret='+k+'&issuer=TradingBot';
$('k').textContent=k.match(/.{4}/g).join(' ');$('o').href=uri;
try{const q=qrcode(0,'M');q.addData(uri);q.make();$('q').innerHTML=q.createSvgTag({cellSize:4,margin:16,scalable:true})}catch(_){$('q').hidden=true}
async function otp(step){const b=new Uint8Array(20);let v=0,n=0,i=0;for(const ch of k){v=v<<5|A.indexOf(ch);n+=5;if(n>=8){n-=8;b[i++]=v>>n&255}v&=(1<<n)-1}
const d=new DataView(new ArrayBuffer(8));d.setUint32(4,step);
const key=await crypto.subtle.importKey('raw',b,{name:'HMAC',hash:'SHA-1'},false,['sign']);
const h=new DataView(await crypto.subtle.sign('HMAC',key,d.buffer)),o=h.getUint8(19)&15;
return String((h.getUint32(o)&0x7fffffff)%1e6).padStart(6,'0')}
$('c').oninput=async()=>{const c=$('c');c.value=c.value.replace(/\\D/g,'');$('m').textContent='';if(c.value.length!=6)return;
const s=Math.floor(Date.now()/30000);let ok=false;for(const x of [s,s-1,s+1])if(await otp(x)==c.value)ok=true;
$('m').className=ok?'ok':'';$('m').textContent=ok?'The code is right.':'That code does not match. Check the key in the app and the clock on your phone.';
if(ok){c.disabled=true;$('n').hidden=false;$('n').scrollIntoView({behavior:'smooth'})}else c.value=''};
$('y').onclick=async e=>{try{await navigator.clipboard.writeText(k);e.target.textContent='Copied'}catch(_){e.target.textContent='Copy it from step 1'}};
$('l').onclick=()=>{document.cookie='""" + LATER_COOKIE + """=1; Path=/; Max-Age=86400; SameSite=Lax';
if(location.pathname=='/login-setup')location.href='/trade-view';else location.reload()};
</script></html>"""


async def _send(send, status: int, body: str, ctype: str, extra=()):
    raw = body.encode()
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", ctype.encode()), (b"content-length", str(len(raw)).encode()), (b"cache-control", b"no-store"),
        (b"x-frame-options", b"DENY"), (b"referrer-policy", b"no-referrer"), *extra]})
    await send({"type": "http.response.body", "body": raw})


async def _json(send, status: int, obj: dict, extra=()):
    await _send(send, status, json.dumps(obj), "application/json", extra)


async def _read_code(receive) -> str:
    body = b""
    while True:
        msg = await receive()
        body += msg.get("body", b"")
        if msg.get("type") != "http.request" or not msg.get("more_body") or len(body) > MAX_BODY:
            break
    try:
        return str(json.loads(body[:MAX_BODY])["code"]).strip()
    except Exception:  # noqa: BLE001 - a malformed body is a wrong code
        return ""


class DashboardLoginMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        kind = scope.get("type")
        if kind not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path, method, now = scope.get("path", ""), scope.get("method", "GET"), time.time()
        key = _key()
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        allowed = not key or path in OPEN_PATHS or _token_ok(headers, scope.get("query_string", b""))
        try:
            cookies = {k: m.value for k, m in SimpleCookie(headers.get("cookie", "")).items()}
        except Exception:  # noqa: BLE001 - an unreadable cookie header is no session
            cookies = {}
        if not allowed:
            allowed = key_usable(key) and cookie_ok(key, cookies.get(COOKIE, ""), now)
        if kind == "websocket":
            return await (self.app(scope, receive, send) if allowed else send({"type": "websocket.close", "code": 1008}))
        if path == "/login" and method == "POST" and key:
            if not key_usable(key):
                return await _json(send, 503, {"ok": False, "left": MAX_WRONG, "wait": 0,
                                               "error": "The login key saved on the server is not valid."})
            res = try_code(key, _address(headers, scope), await _read_code(receive), now)
            if not res["ok"]:
                return await _json(send, 429 if res["wait"] else 401, res)
            https = scope.get("scheme") == "https" or headers.get("x-forwarded-proto", "").startswith("https")
            cookie = (f"{COOKIE}={make_cookie(key, now)}; Path=/; Max-Age={SESSION_SEC}; HttpOnly; SameSite=Lax"
                      + ("; Secure" if https else ""))
            return await _json(send, 200, res, [(b"set-cookie", cookie.encode())])
        if allowed:
            wants_page = method == "GET" and "text/html" in headers.get("accept", "")
            if (path == "/login-setup" and method == "GET") or (
                    not key and wants_page and path not in OPEN_PATHS and LATER_COOKIE not in cookies):
                return await _send(send, 200, SETUP_PAGE, "text/html; charset=utf-8")
            if path == "/login" and method == "GET":  # opened directly, already signed in
                return await _send(send, 302, "", "text/plain", [(b"location", b"/trade-view")])
            return await self.app(scope, receive, send)
        if method == "GET" and "text/html" in headers.get("accept", ""):
            page = LOGIN_PAGE.replace("__WAIT__", str(lock_left(_address(headers, scope), now)))
            return await _send(send, 401, page, "text/html; charset=utf-8")
        return await _json(send, 401, {"detail": "Login required"})
