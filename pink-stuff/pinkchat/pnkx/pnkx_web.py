#!/usr/bin/env python3
# |°> PNKX web frontend, pnkx.kacmar.online.
# Jednoduchá stránka: registrácia, prihlásenie menom a tokenom
# a instant chat. Len štandardná knižnica Pythonu 3, žiadne
# externé assety, žiadne sledovanie. Frontend je obyčajný
# PNKX klient: za každého prihláseného návštevníka drží jedno
# TLS spojenie na PNKX server a správy tlačí do prehliadača
# cez server-sent events. Token žije len v pamäti procesu,
# do cookie ide len náhodné ID relácie.
import argparse
import base64
import json
import os
import queue
import secrets
import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

VERSION = "PNKX/1"
MAX_BODY = 16384
SESSION_TTL = 30 * 86400
PENDING_TTL = 300

# Kam sa frontend pripája ako PNKX klient. V produkcii beží
# na tom istom stroji ako server, TLS sa overuje na meno.
PNKX_HOST = os.environ.get("PNKX_WEB_SERVER_HOST", "127.0.0.1")
PNKX_PORT = int(os.environ.get("PNKX_WEB_SERVER_PORT", "7769"))
PNKX_TLS_NAME = os.environ.get("PNKX_WEB_TLS_NAME", "pnkx.kacmar.online")
PNKX_TLS = os.environ.get("PNKX_WEB_NO_TLS", "") != "1"
COOKIE_SECURE = os.environ.get("PNKX_WEB_INSECURE_COOKIE", "") != "1"


def now():
    return int(time.time())


class PnkxConn:
    """Jedno spojenie na PNKX server, rámce ako JSON riadky."""

    def __init__(self, client_ip=""):
        raw = socket.create_connection((PNKX_HOST, PNKX_PORT), timeout=10)
        if PNKX_TLS:
            raw = ssl.create_default_context().wrap_socket(
                raw, server_hostname=PNKX_TLS_NAME)
        self.sock = raw
        self.client_ip = client_ip
        self.buf = b""
        self.send_lock = threading.Lock()

    def send(self, frame):
        frame = dict(frame)
        if self.client_ip:
            frame.setdefault("client_ip", self.client_ip)
        line = (json.dumps(frame, ensure_ascii=False) + "\n").encode()
        with self.send_lock:
            self.sock.sendall(line)

    def recv(self):
        while b"\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                return None
            self.buf += chunk
            if len(self.buf) > 65536:
                raise ValueError("Rámec je príliš veľký.")
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line.decode())

    def close(self):
        # shutdown najprv, inak close z iného vlákna neprebudí
        # čítacie vlákno a server nás ďalej vidí online.
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class Session:
    """Prihlásený návštevník. Vlákno číta rámce zo servera,
    správy idú do inboxu a živým odberateľom cez SSE."""

    def __init__(self, name, conn, welcome):
        self.name = name
        self.conn = conn
        self.online = welcome.get("online", [])
        self.inbox = []
        self.subscribers = []
        self.acks = queue.Queue()
        self.send_lock = threading.Lock()
        self.dead = False
        self.created = now()
        self.last_seen = now()
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._presence, daemon=True).start()

    def _reader(self):
        try:
            while True:
                frame = self.conn.recv()
                if frame is None:
                    break
                kind = frame.get("type")
                if kind == "msg":
                    self._push({"type": "msg", "from": frame.get("from"),
                                "text": frame.get("text"),
                                "ts": frame.get("ts")})
                elif kind == "presence":
                    self.online = frame.get("online", [])
                    self._push({"type": "presence",
                                "online": self.online})
                elif kind in ("ack", "error"):
                    self.acks.put(frame)
                elif kind and kind.startswith("call_"):
                    self._push({"type": "call", "kind": kind,
                                "from": frame.get("from"),
                                "sdp": frame.get("sdp"),
                                "ice": frame.get("ice"),
                                "media": frame.get("media")})
        except (OSError, ValueError, json.JSONDecodeError):
            pass
        self.dead = True
        self._push({"type": "dead"})

    def _presence(self):
        while not self.dead:
            time.sleep(10)
            if self.dead:
                return
            try:
                self.conn.send({"type": "who"})
            except OSError:
                return

    def _push(self, event):
        if event.get("type") == "msg":
            self.inbox.append(event)
            self.inbox = self.inbox[-200:]
        for sub in list(self.subscribers):
            sub.put(event)

    def send_msg(self, to, text):
        return self.send_frame({"type": "msg", "to": to, "text": text})

    def send_frame(self, frame):
        with self.send_lock:
            self.conn.send(frame)
            try:
                reply = self.acks.get(timeout=10)
            except queue.Empty:
                raise RuntimeError("Server neodpovedal, skús znova.")
        if reply.get("type") == "error":
            raise RuntimeError(reply.get("error", "Odoslanie zlyhalo."))
        return bool(reply.get("delivered"))


class State:
    def __init__(self):
        self.sessions = {}
        self.pending = {}
        self.lock = threading.Lock()
        self.rate = {}

    def rate_ok(self, key, limit, window=3600):
        with self.lock:
            log = [t for t in self.rate.get(key, [])
                   if t > now() - window]
            if len(log) >= limit:
                self.rate[key] = log
                return False
            log.append(now())
            self.rate[key] = log
            return True

    def add_session(self, session):
        sid = secrets.token_urlsafe(32)
        with self.lock:
            # Staré a mŕtve relácie priebežne uprac.
            for old_id, old in list(self.sessions.items()):
                if old.dead or now() - old.last_seen > SESSION_TTL:
                    old.conn.close()
                    del self.sessions[old_id]
            self.sessions[sid] = session
        return sid

    def get_session(self, sid):
        with self.lock:
            session = self.sessions.get(sid or "")
        if session and not session.dead:
            session.last_seen = now()
            return session
        return None

    def drop_session(self, sid):
        with self.lock:
            session = self.sessions.pop(sid or "", None)
        if session:
            session.dead = True
            session.conn.close()


STATE = State()


def login(name, token, client_ip):
    conn = PnkxConn(client_ip)
    try:
        conn.send({"type": "hello", "version": VERSION,
                   "name": name, "token": token})
        reply = conn.recv()
    except (OSError, ValueError, json.JSONDecodeError):
        conn.close()
        raise RuntimeError("PNKX server neodpovedá, skús o chvíľu.")
    if not reply or reply.get("type") == "error":
        conn.close()
        raise RuntimeError((reply or {}).get(
            "error", "Prihlásenie zlyhalo."))
    return Session(name, conn, reply)


class Handler(BaseHTTPRequestHandler):
    server_version = "PNKX"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass  # žiadne logy návštev, tokeny sem nepatria

    # -- pomocné -------------------------------------------------
    def client_ip(self):
        peer = self.client_address[0]
        if peer in ("127.0.0.1", "::1"):
            forwarded = self.headers.get("X-Forwarded-For", "")
            if forwarded:
                return forwarded.split(",")[0].strip()
        return peer

    def session_id(self):
        for part in self.headers.get("Cookie", "").split(";"):
            part = part.strip()
            if part.startswith("pnkx_session="):
                return part.split("=", 1)[1]
        return ""

    def send_bytes(self, code, body, content_type, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; "
            "base-uri 'none'; form-action 'self'")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code, data, extra=None):
        self.send_bytes(code, json.dumps(data, ensure_ascii=False)
                        .encode(), "application/json; charset=utf-8",
                        extra)

    def cookie_header(self, sid):
        cookie = ("pnkx_session=%s; Path=/; HttpOnly; SameSite=Lax; "
                  "Max-Age=%d" % (sid, SESSION_TTL))
        if COOKIE_SECURE:
            cookie += "; Secure"
        return {"Set-Cookie": cookie}

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0 or length > MAX_BODY:
            raise ValueError("Zlá požiadavka.")
        origin = self.headers.get("Origin", "")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            raise ValueError("Zlý pôvod požiadavky.")
        return json.loads(self.rfile.read(length).decode())

    # -- GET -----------------------------------------------------
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self.send_bytes(200, HTML.encode(),
                            "text/html; charset=utf-8")
        elif path == "/app.js":
            self.send_bytes(200, JS.encode(),
                            "text/javascript; charset=utf-8")
        elif path == "/style.css":
            self.send_bytes(200, CSS.encode(),
                            "text/css; charset=utf-8")
        elif path == "/manifest.webmanifest":
            self.send_bytes(200, MANIFEST.encode(),
                            "application/manifest+json; charset=utf-8")
        elif path == "/sw.js":
            self.send_bytes(200, SERVICE_WORKER.encode(),
                            "text/javascript; charset=utf-8",
                            {"Service-Worker-Allowed": "/"})
        elif path in ICON_ROUTES:
            self.send_bytes(200, draw_icon(ICON_ROUTES[path]),
                            "image/png",
                            {"Cache-Control": "public, max-age=86400"})
        elif path == "/healthz":
            self.send_json(200, {"ok": True, "service": "pnkx-web"})
        elif path == "/api/me":
            session = STATE.get_session(self.session_id())
            if not session:
                self.send_json(401, {"error": "Neprihlásený."})
            else:
                self.send_json(200, {"name": session.name,
                                     "online": session.online})
        elif path == "/api/events":
            self.events()
        else:
            self.send_json(404, {"error": "Nič tu nie je."})

    def events(self):
        session = STATE.get_session(self.session_id())
        if not session:
            self.send_json(401, {"error": "Neprihlásený."})
            return
        sub = queue.Queue()
        session.subscribers.append(sub)
        try:
            self.send_response(200)
            self.send_header("Content-Type",
                             "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            self.wfile.write(b"retry: 3000\n\n")
            for event in list(session.inbox):
                self.wfile.write(b"data: " + json.dumps(
                    event, ensure_ascii=False).encode() + b"\n\n")
            self.wfile.write(b"data: " + json.dumps(
                {"type": "presence", "online": session.online})
                .encode() + b"\n\n")
            self.wfile.flush()
            while not session.dead:
                try:
                    event = sub.get(timeout=25)
                    self.wfile.write(b"data: " + json.dumps(
                        event, ensure_ascii=False).encode() + b"\n\n")
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (OSError, ValueError):
            pass
        finally:
            if sub in session.subscribers:
                session.subscribers.remove(sub)

    # -- POST ----------------------------------------------------
    def do_POST(self):
        path = urlparse(self.path).path
        try:
            data = self.read_json()
        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"error": "Zlá požiadavka."})
            return
        try:
            if path == "/api/register/challenge":
                self.register_challenge(data)
            elif path == "/api/register/complete":
                self.register_complete(data)
            elif path == "/api/login":
                self.do_login(data)
            elif path == "/api/logout":
                STATE.drop_session(self.session_id())
                self.send_json(200, {"ok": True},
                               self.cookie_header(""))
            elif path == "/api/send":
                self.do_send(data)
            elif path == "/api/call":
                self.do_call(data)
            else:
                self.send_json(404, {"error": "Nič tu nie je."})
        except RuntimeError as exc:
            self.send_json(400, {"error": str(exc)})

    def register_challenge(self, data):
        name = str(data.get("name", "")).strip().lower()
        ip = self.client_ip()
        if not STATE.rate_ok("challenge:" + ip, 20):
            raise RuntimeError("Veľa pokusov, skús o hodinu.")
        conn = PnkxConn(ip)
        try:
            conn.send({"type": "register", "name": name})
            reply = conn.recv()
        except (OSError, ValueError, json.JSONDecodeError):
            conn.close()
            raise RuntimeError("PNKX server neodpovedá, skús o chvíľu.")
        if not reply or reply.get("type") != "register_challenge":
            conn.close()
            raise RuntimeError((reply or {}).get(
                "error", "Registrácia zlyhala."))
        pending_id = secrets.token_urlsafe(24)
        with STATE.lock:
            for old_id, old in list(STATE.pending.items()):
                if now() - old["created"] > PENDING_TTL:
                    old["conn"].close()
                    del STATE.pending[old_id]
            STATE.pending[pending_id] = {
                "conn": conn, "name": name, "challenge": reply,
                "created": now()}
        self.send_json(200, {"pending": pending_id, "name": name,
                             "nonce": reply["nonce"],
                             "bits": reply["bits"]})

    def register_complete(self, data):
        with STATE.lock:
            pending = STATE.pending.pop(str(data.get("pending", "")),
                                        None)
        if not pending or now() - pending["created"] > PENDING_TTL:
            if pending:
                pending["conn"].close()
            raise RuntimeError("Registrácia vypršala, skús znova.")
        conn, name, ch = pending["conn"], pending["name"], \
            pending["challenge"]
        counter = data.get("counter")
        if not isinstance(counter, int) or counter < 0:
            conn.close()
            raise RuntimeError("Ochrana proti spamu nesedí, skús znova.")
        try:
            conn.send({"type": "register", "name": name,
                       "nonce": ch["nonce"], "expires": ch["expires"],
                       "sig": ch["sig"], "counter": counter})
            reply = conn.recv()
        except (OSError, ValueError, json.JSONDecodeError):
            conn.close()
            raise RuntimeError("PNKX server neodpovedá, skús o chvíľu.")
        if not reply or reply.get("type") != "registered":
            conn.close()
            raise RuntimeError((reply or {}).get(
                "error", "Registrácia zlyhala."))
        token = reply["token"]
        # Rovno prihlásiť na tom istom spojení.
        try:
            conn.send({"type": "hello", "version": VERSION,
                       "name": name, "token": token})
            welcome = conn.recv()
            if not welcome or welcome.get("type") == "error":
                raise RuntimeError("Konto vzniklo, prihlás sa tokenom.")
        except (OSError, ValueError, json.JSONDecodeError):
            conn.close()
            self.send_json(200, {"name": name, "token": token,
                                 "logged_in": False})
            return
        session = Session(name, conn, welcome)
        sid = STATE.add_session(session)
        self.send_json(200, {"name": name, "token": token,
                             "logged_in": True,
                             "online": session.online},
                       self.cookie_header(sid))

    def do_login(self, data):
        name = str(data.get("name", "")).strip().lower()
        token = str(data.get("token", "")).strip()
        ip = self.client_ip()
        if not name or not token:
            raise RuntimeError("Zadaj meno aj token.")
        if not STATE.rate_ok("login:" + ip, 30):
            raise RuntimeError("Veľa pokusov, skús o hodinu.")
        session = login(name, token, ip)
        sid = STATE.add_session(session)
        self.send_json(200, {"name": name, "online": session.online},
                       self.cookie_header(sid))

    def do_send(self, data):
        session = STATE.get_session(self.session_id())
        if not session:
            self.send_json(401, {"error": "Neprihlásený."})
            return
        to = str(data.get("to", "")).strip().lower()
        text = str(data.get("text", "")).strip()
        if not to or not text:
            raise RuntimeError("Zadaj príjemcu aj správu.")
        if len(text) > 4000:
            raise RuntimeError("Správa je príliš dlhá.")
        delivered = session.send_msg(to, text)
        self.send_json(200, {"ok": True, "delivered": delivered})

    def do_call(self, data):
        session = STATE.get_session(self.session_id())
        if not session:
            self.send_json(401, {"error": "Neprihlásený."})
            return
        kind = str(data.get("kind", ""))
        to = str(data.get("to", "")).strip().lower()
        if kind not in ("call_invite", "call_accept", "call_reject",
                        "call_hangup", "call_signal") or not to:
            raise RuntimeError("Zlý hovor.")
        frame = {"type": kind, "to": to}
        for field in ("sdp", "ice", "media"):
            value = data.get(field)
            if value is not None:
                if not isinstance(value, str) or len(value) > 60000:
                    raise RuntimeError("Signalizácia hovoru je príliš veľká.")
                frame[field] = value
        delivered = session.send_frame(frame)
        self.send_json(200, {"ok": True, "delivered": delivered})


# -- Logo a PWA --------------------------------------------------
# Logo je vybrany terminal navrh: kocka z pismen PN nad KX,
# typograficky natlacene, P ruzove, N biele, K matove, X ruzove,
# rohy v rovnakej farbe ako pismeno pri nich, pri N biely.
# To iste logo je v hlavicke stranky, favicone aj PWA ikonach.
# PNG varianty su vlozene priamo v kode (base64), aby frontend
# zostal jeden subor len so standardnou kniznicou.
LOGO_PNG_B64 = {
    "512": (
        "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"
    ),
    "192": (
        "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"
        "76r3AAAAAElFTkSuQmCC"
    ),
    "180": (
        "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"
        "/9kb2vjUoH2TAAAAAElFTkSuQmCC"
    ),
    "64": (
        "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"
        "gg=="
    ),
    "maskable": (
        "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"
        "t7toSu8AAAAASUVORK5CYII="
    ),
}
ICON_ROUTES = {"/logo.png": "512", "/icon-192.png": "192",
               "/icon-512.png": "512",
               "/icon-maskable-512.png": "maskable",
               "/apple-touch-icon.png": "180",
               "/favicon.png": "64"}


def draw_icon(key):
    """PNG loga pre danu velkost, z vlozenych dat."""
    return base64.b64decode(LOGO_PNG_B64[key])


MANIFEST = json.dumps({
    "name": "PNKX, pinK.chat",
    "short_name": "PNKX",
    "description": "Vlastný chat pinK.chat. Registrácia bez emailu "
                   "a telefónu, správy aj hlasové hovory.",
    "lang": "sk",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "orientation": "portrait",
    "background_color": "#071A2B",
    "theme_color": "#071A2B",
    "icons": [
        {"src": "/icon-192.png?v=2", "sizes": "192x192",
         "type": "image/png", "purpose": "any"},
        {"src": "/icon-512.png?v=2", "sizes": "512x512",
         "type": "image/png", "purpose": "any"},
        {"src": "/icon-maskable-512.png?v=2", "sizes": "512x512",
         "type": "image/png", "purpose": "maskable"},
    ],
}, ensure_ascii=False)

SERVICE_WORKER = """
const CACHE = "pnkx-v2";
const SHELL = ["/", "/app.js", "/style.css", "/manifest.webmanifest",
  "/logo.png?v=2", "/icon-192.png?v=2", "/icon-512.png?v=2",
  "/apple-touch-icon.png?v=2"];
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL))
    .then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(
    keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  // API a živé správy nikdy z cache, vždy zo siete.
  if (url.pathname.startsWith("/api/")) return;
  if (e.request.mode === "navigate") {
    e.respondWith(fetch(e.request).catch(() => caches.match("/")));
    return;
  }
  e.respondWith(caches.match(e.request).then((hit) =>
    hit || fetch(e.request)));
});
"""


HTML = """<!DOCTYPE html>
<html lang="sk">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#071A2B">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="PNKX">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" type="image/png" href="/favicon.png?v=2">
<link rel="apple-touch-icon" href="/apple-touch-icon.png?v=2">
<title>PNKX, pinK.chat</title>
<meta name="description" content="PNKX, vlastný chat pinK.chat. Registrácia bez emailu a telefónu, priamo v prehliadači alebo z CLI.">
<meta property="og:title" content="PNKX, pinK.chat">
<meta property="og:image" content="https://pnkx.kacmar.online/logo.png?v=2">
<link rel="stylesheet" href="/style.css">
</head>
<body>
<header>
  <img class="logo" src="/logo.png?v=2" alt="PNKX logo" width="88" height="88">
  <div>
    <h1>PNKX</h1>
    <p data-i18n="subtitle">Vlastný chat pinK.chat. Tvorca je tu ako matus@pnkx.kacmar.online, podľa možností stále.</p>
  </div>
  <button id="install" type="button" hidden data-i18n="install">Nainštalovať</button>
  <button id="lang" type="button">EN</button>
</header>

<p id="ios-hint" class="ios-hint" hidden data-i18n="ios_hint">Na iPhone: Zdieľať a potom Pridať na plochu.</p>
<main>
<section id="token-box" class="card" hidden>
      <p><strong data-i18n="token_title">Tvoj token, ulož si ho teraz.</strong></p>
      <p class="hint" data-i18n="token_hint">Ukáže sa len raz. Strata tokenu znamená stratu konta, obnova nie je.</p>
      <input id="token-value" readonly>
      <button id="token-copy" type="button" data-i18n="copy">Kopírovať</button>
  </section>
  <section id="auth" class="card">
    <div class="tabs">
      <button id="tab-register" class="tab active" type="button" data-i18n="register">Registrovať</button>
      <button id="tab-login" class="tab" type="button" data-i18n="login">Prihlásiť</button>
    </div>

    <form id="form-register">
      <label><span data-i18n="name">Meno</span>
        <input id="reg-name" autocomplete="username" maxlength="32"
               pattern="[a-z][a-z0-9_.-]*" required
               placeholder="anna">
      </label>
      <p class="hint" data-i18n="reg_hint">Bez emailu a telefónu. Prehliadač sám vyrieši ochranu proti spamu, chvíľu to potrvá. Dostaneš token, to je celé heslo konta.</p>
      <button class="primary" type="submit" data-i18n="create">Vytvoriť konto</button>
      <p id="reg-status" class="status"></p>
    </form>

    <form id="form-login" hidden>
      <label><span data-i18n="name">Meno</span>
        <input id="login-name" autocomplete="username" maxlength="32" required>
      </label>
      <label>Token
        <input id="login-token" type="password" autocomplete="current-password" required>
      </label>
      <button class="primary" type="submit" data-i18n="login">Prihlásiť</button>
      <p id="login-status" class="status"></p>
    </form>

  </section>

  <section id="chat" class="card" hidden>
    <div class="chat-head">
      <div><strong id="me"></strong> <span class="hint" data-i18n="online">online:</span>
      <span id="online-list"></span></div>
      <button id="logout" type="button" data-i18n="logout">Odhlásiť</button>
    </div>
    <label><span data-i18n="to">Komu</span>
      <span class="to-row">
        <input id="to" value="matus" maxlength="32">
        <button id="call-start" type="button" data-i18n="call_btn">Zavolať</button>
      </span>
    </label>
    <div id="call-box" hidden>
      <strong id="call-title"></strong>
      <span id="call-timer"></span>
      <span class="call-actions">
        <button id="call-accept" type="button" class="primary" hidden data-i18n="accept">Prijať</button>
        <button id="call-mute" type="button" hidden data-i18n="mute">Stlmiť</button>
        <button id="call-hangup" type="button" data-i18n="hangup">Zavesiť</button>
      </span>
      <audio id="remote-audio" autoplay playsinline></audio>
    </div>
    <div id="messages" aria-live="polite"></div>
    <form id="form-send">
      <input id="text" maxlength="4000" autocomplete="off"
             data-i18n-ph="write" placeholder="Napíš správu">
      <button class="primary" type="submit" data-i18n="send">Poslať</button>
    </form>
    <p id="send-status" class="status"></p>
  </section>

  <section class="card info">
    <h2 data-i18n="honest">Čestne</h2>
    <ul>
      <li data-i18n="honest1">Chat zatiaľ nemá koncové šifrovanie. Správy vidí server a jeho admin je Matúš.</li>
      <li data-i18n="honest_call">Hovor je len zvuk, peer to peer cez WebRTC, server nesie len signalizáciu. Bez TURN môže za prísnym NAT zlyhať.</li>
      <li data-i18n="honest2">Token je celé heslo konta. Nikomu ho nedávaj.</li>
      <li data-i18n="honest3">História je len v tomto prehliadači. Server drží offline správy, kým sa neprihlásiš.</li>
      <li><span data-i18n="honest4">Radšej terminál? V pinK.vin stačí</span>
        <code>pinkchat --pnkx-setup</code>
        <span data-i18n="honest5">alebo</span> <code>pnkx register meno</code>.</li>
    </ul>
    <p class="hint"><a href="https://kacmar.online/pinkvin">pinK.vin</a> ·
    <a href="https://kacmar.online">kacmar.online</a></p>
  </section>
</main>
<script src="/app.js"></script>
</body>
</html>
"""

CSS = """
* { box-sizing: border-box; }
body { margin: 0; background: #071A2B; color: #EEF5F7;
  font-family: system-ui, sans-serif; line-height: 1.5; }
header { display: flex; gap: 1rem; align-items: center;
  max-width: 760px; margin: 0 auto; padding: 1.2rem 1rem 0; }
.logo { width: 88px; height: 88px; border-radius: 14px;
  flex: 0 0 auto; }
@media (max-width: 560px) { .logo { width: 64px; height: 64px; } }
h1 { margin: 0; letter-spacing: .12em; }
header p { margin: .2rem 0 0; color: #b9cdd6; }
#lang { margin-left: auto; }
main { max-width: 760px; margin: 0 auto; padding: 1rem;
  display: grid; gap: 1rem; }
.card { background: #12314d; border: 1px solid #1e4568;
  border-radius: 12px; padding: 1rem; }
.tabs { display: flex; gap: .5rem; margin-bottom: 1rem; }
.tab.active { background: #FF7BAC; color: #071A2B; border-color: #FF7BAC; }
label { display: grid; gap: .3rem; margin-bottom: .8rem; }
input { width: 100%; padding: .65rem; border-radius: 8px;
  border: 1px solid #2b587d; background: #071A2B; color: #EEF5F7;
  font: inherit; }
button { padding: .6rem 1rem; border-radius: 8px; cursor: pointer;
  border: 1px solid #2b587d; background: #071A2B; color: #EEF5F7;
  font: inherit; }
button.primary { background: #7FE0B0; color: #071A2B;
  border-color: #7FE0B0; font-weight: 700; }
button:disabled { opacity: .55; cursor: wait; }
.hint { color: #b9cdd6; font-size: .92rem; }
.status { min-height: 1.4em; color: #FF7BAC; }
#token-box { margin-top: 1rem; border: 1px solid #FF7BAC;
  border-radius: 8px; padding: .8rem; }
#token-value { font-family: ui-monospace, monospace; margin-bottom: .6rem; }
.chat-head { display: flex; justify-content: space-between;
  gap: 1rem; align-items: center; margin-bottom: .8rem; }
#online-list button { padding: .15rem .5rem; margin: .1rem;
  border-radius: 999px; }
#messages { min-height: 220px; max-height: 46vh; overflow-y: auto;
  display: grid; gap: .45rem; align-content: start;
  background: #071A2B; border: 1px solid #1e4568;
  border-radius: 8px; padding: .8rem; margin-bottom: .8rem; }
.msg { max-width: 85%; padding: .45rem .7rem; border-radius: 10px;
  background: #12314d; overflow-wrap: anywhere; white-space: pre-wrap; }
.msg.mine { justify-self: end; background: #14532d; }
.msg .who { display: block; font-size: .78rem; color: #7FE0B0; }
#form-send { display: flex; gap: .5rem; }
#form-send input { flex: 1; }
.info ul { margin: .4rem 0; padding-left: 1.2rem; }
code { color: #7FE0B0; }
a { color: #7FE0B0; }
body { padding-bottom: env(safe-area-inset-bottom); }
header { padding-top: calc(1.2rem + env(safe-area-inset-top)); }
.ios-hint { max-width: 760px; margin: .6rem auto 0; padding: 0 1rem;
  color: #7FE0B0; }
.to-row { display: flex; gap: .5rem; }
.to-row input { flex: 1; }
#call-box { display: flex; flex-wrap: wrap; gap: .6rem;
  align-items: center; border: 1px solid #FF7BAC; border-radius: 8px;
  padding: .7rem; margin-bottom: .8rem; }
#call-box[hidden] { display: none; }
.call-actions { display: flex; gap: .5rem; margin-left: auto; }
#call-hangup { background: #FF7BAC; color: #071A2B;
  border-color: #FF7BAC; font-weight: 700; }
"""

JS = r"""
"use strict";
const $ = (id) => document.getElementById(id);
let me = null, events = null, lang = localStorage.getItem("pnkx-lang") || "sk";

const I18N = {
  sk: { subtitle: "Vlastný chat pinK.chat. Tvorca je tu ako matus@pnkx.kacmar.online, podľa možností stále.",
    register: "Registrovať", login: "Prihlásiť", name: "Meno",
    reg_hint: "Bez emailu a telefónu. Prehliadač sám vyrieši ochranu proti spamu, chvíľu to potrvá. Dostaneš token, to je celé heslo konta.",
    create: "Vytvoriť konto", token_title: "Tvoj token, ulož si ho teraz.",
    token_hint: "Ukáže sa len raz. Strata tokenu znamená stratu konta, obnova nie je.",
    copy: "Kopírovať", online: "online:", logout: "Odhlásiť", to: "Komu",
    write: "Napíš správu", send: "Poslať", honest: "Čestne",
    honest1: "Chat zatiaľ nemá koncové šifrovanie. Správy vidí server a jeho admin je Matúš.",
    honest2: "Token je celé heslo konta. Nikomu ho nedávaj.",
    honest3: "História je len v tomto prehliadači. Server drží offline správy, kým sa neprihlásiš.",
    honest4: "Radšej terminál? V pinK.vin stačí", honest5: "alebo",
    solving: "Riešim ochranu proti spamu", delivered: "Doručené.",
    queued: "Príjemca je offline, správa čaká vo fronte.",
    copied: "Skopírované.", install: "Nainštalovať",
    ios_hint: "Na iPhone: Zdieľať a potom Pridať na plochu.",
    call_btn: "Zavolať", accept: "Prijať", mute: "Stlmiť",
    unmute: "Zrušiť stlmenie", hangup: "Zavesiť", reject: "Odmietnuť",
    calling: "Volám", incoming: "Volá ti", in_call: "Hovor s",
    call_ended: "Hovor skončil.", call_rejected: "Hovor odmietnutý.",
    call_offline: "Príjemca je offline, hovor nezvoní.",
    mic_denied: "Mikrofón nie je povolený, hovor bez neho nejde.",
    honest_call: "Hovor je len zvuk, peer to peer cez WebRTC, server nesie len signalizáciu. Bez TURN môže za prísnym NAT zlyhať." },
  en: { subtitle: "The own chat of pinK.chat. The creator is here as matus@pnkx.kacmar.online, as much as possible.",
    register: "Register", login: "Log in", name: "Name",
    reg_hint: "No email, no phone. Your browser solves the anti-spam proof of work itself, it takes a moment. You get a token, it is the whole account password.",
    create: "Create account", token_title: "Your token, save it now.",
    token_hint: "Shown only once. Losing the token means losing the account, there is no recovery.",
    copy: "Copy", online: "online:", logout: "Log out", to: "To",
    write: "Write a message", send: "Send", honest: "Honestly",
    honest1: "Chat has no end-to-end encryption yet. The server sees messages and its admin is Matúš.",
    honest2: "The token is the whole account password. Give it to nobody.",
    honest3: "History lives only in this browser. The server holds offline messages until you log in.",
    honest4: "Prefer a terminal? In pinK.vin just run", honest5: "or",
    solving: "Solving anti-spam proof of work", delivered: "Delivered.",
    queued: "Recipient is offline, the message waits in the queue.",
    copied: "Copied.", install: "Install",
    ios_hint: "On iPhone: Share, then Add to Home Screen.",
    call_btn: "Call", accept: "Accept", mute: "Mute",
    unmute: "Unmute", hangup: "Hang up", reject: "Reject",
    calling: "Calling", incoming: "Incoming call from", in_call: "Call with",
    call_ended: "Call ended.", call_rejected: "Call rejected.",
    call_offline: "Recipient is offline, the call does not ring.",
    mic_denied: "Microphone is not allowed, a call needs it.",
    honest_call: "Calls are audio only, peer to peer over WebRTC, the server carries signalling only. Without TURN a strict NAT may break it." }
};
function applyLang() {
  document.documentElement.lang = lang;
  $("lang").textContent = lang === "sk" ? "EN" : "SK";
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const v = I18N[lang][el.dataset.i18n]; if (v) el.textContent = v;
  });
  document.querySelectorAll("[data-i18n-ph]").forEach((el) => {
    const v = I18N[lang][el.dataset.i18nPh]; if (v) el.placeholder = v;
  });
}
$("lang").onclick = () => {
  lang = lang === "sk" ? "en" : "sk";
  localStorage.setItem("pnkx-lang", lang); applyLang();
};
applyLang();

async function api(path, data) {
  const r = await fetch(path, { method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data || {}) });
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(out.error || ("HTTP " + r.status));
  return out;
}

/* SHA-256 v čistom JS, vstup je krátky ASCII reťazec.
   Proof of work: hľadá sa counter, aby SHA-256 z
   meno:nonce:counter začínalo daným počtom nulových bitov. */
const K256 = [0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
function sha256Words(ascii) {
  const rr = (v, a) => (v >>> a) | (v << (32 - a));
  const words = [], bitLen = ascii.length * 8;
  for (let i = 0; i < ascii.length; i++)
    words[i >> 2] |= ascii.charCodeAt(i) << (24 - (i % 4) * 8);
  words[bitLen >> 5] |= 0x80 << (24 - bitLen % 32);
  words[((bitLen + 64) >> 9 << 4) + 15] = bitLen;
  let h = [0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19];
  const w = new Array(64);
  for (let block = 0; block < words.length; block += 16) {
    for (let i = 0; i < 16; i++) w[i] = words[block + i] | 0;
    for (let i = 16; i < 64; i++) {
      const s0 = rr(w[i-15],7) ^ rr(w[i-15],18) ^ (w[i-15] >>> 3);
      const s1 = rr(w[i-2],17) ^ rr(w[i-2],19) ^ (w[i-2] >>> 10);
      w[i] = (w[i-16] + s0 + w[i-7] + s1) | 0;
    }
    let [a,b,c,d,e,f,g,hh] = h;
    for (let i = 0; i < 64; i++) {
      const S1 = rr(e,6) ^ rr(e,11) ^ rr(e,25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (hh + S1 + ch + K256[i] + w[i]) | 0;
      const S0 = rr(a,2) ^ rr(a,13) ^ rr(a,22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) | 0;
      hh = g; g = f; f = e; e = (d + t1) | 0;
      d = c; c = b; b = a; a = (t1 + t2) | 0;
    }
    h = [(h[0]+a)|0,(h[1]+b)|0,(h[2]+c)|0,(h[3]+d)|0,
         (h[4]+e)|0,(h[5]+f)|0,(h[6]+g)|0,(h[7]+hh)|0];
  }
  return h;
}
function leadingZeroBits(words) {
  let bits = 0;
  for (const word of words) {
    if (word === 0) { bits += 32; continue; }
    bits += Math.clz32(word); break;
  }
  return bits;
}
async function solvePow(name, nonce, bits, onProgress) {
  let counter = 0;
  while (true) {
    for (let i = 0; i < 20000; i++, counter++) {
      if (leadingZeroBits(sha256Words(name + ":" + nonce + ":" + counter)) >= bits)
        return counter;
    }
    onProgress(counter);
    await new Promise((r) => setTimeout(r, 0));
  }
}

function showTab(which) {
  $("form-register").hidden = which !== "register";
  $("form-login").hidden = which !== "login";
  $("tab-register").classList.toggle("active", which === "register");
  $("tab-login").classList.toggle("active", which === "login");
}
$("tab-register").onclick = () => showTab("register");
$("tab-login").onclick = () => showTab("login");

function historyKey() { return "pnkx-history-" + me; }
function loadHistory() {
  try { return JSON.parse(localStorage.getItem(historyKey()) || "[]"); }
  catch (e) { return []; }
}
function saveHistory(list) {
  localStorage.setItem(historyKey(), JSON.stringify(list.slice(-300)));
}
function renderMessage(m) {
  const div = document.createElement("div");
  div.className = "msg" + (m.mine ? " mine" : "");
  const who = document.createElement("span");
  who.className = "who"; who.textContent = m.mine ? me : m.from;
  div.append(who, document.createTextNode(m.text));
  $("messages").append(div);
  $("messages").scrollTop = $("messages").scrollHeight;
}
function addMessage(m, save) {
  renderMessage(m);
  if (save) { const h = loadHistory(); h.push(m); saveHistory(h); }
}
function renderOnline(list) {
  const box = $("online-list"); box.textContent = "";
  (list || []).forEach((name) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = name;
    b.onclick = () => { $("to").value = name; $("text").focus(); };
    box.append(b);
  });
  if (!list || !list.length) box.textContent = "-";
}
function enterChat(name, online) {
  me = name;
  $("auth").hidden = true; $("chat").hidden = false;
  $("me").textContent = name + "@pnkx.kacmar.online";
  renderOnline(online);
  $("messages").textContent = "";
  loadHistory().forEach(renderMessage);
  if (events) events.close();
  events = new EventSource("/api/events");
  events.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.type === "msg") {
      const h = loadHistory();
      const dup = h.some((x) => !x.mine && x.from === m.from &&
        x.text === m.text && x.ts === m.ts);
      if (!dup) addMessage({ from: m.from, text: m.text, ts: m.ts }, true);
    } else if (m.type === "presence") renderOnline(m.online);
    else if (m.type === "call") onCallFrame(m);
    else if (m.type === "dead") location.reload();
  };
}

$("form-register").onsubmit = async (ev) => {
  ev.preventDefault();
  const btn = ev.target.querySelector("button");
  btn.disabled = true; $("reg-status").textContent = "";
  try {
    const name = $("reg-name").value.trim().toLowerCase();
    const ch = await api("/api/register/challenge", { name });
    const counter = await solvePow(ch.name, ch.nonce, ch.bits, (n) => {
      $("reg-status").textContent =
        I18N[lang].solving + " (" + n.toLocaleString() + ")";
    });
    const out = await api("/api/register/complete",
      { pending: ch.pending, counter });
    $("token-value").value = out.token;
    $("token-box").hidden = false;
    if (out.logged_in) enterChat(out.name, out.online);
    else showTab("login");
  } catch (e) { $("reg-status").textContent = e.message; }
  btn.disabled = false;
};
$("token-copy").onclick = async () => {
  await navigator.clipboard.writeText($("token-value").value);
  $("reg-status").textContent = I18N[lang].copied;
};
$("form-login").onsubmit = async (ev) => {
  ev.preventDefault();
  $("login-status").textContent = "";
  try {
    const out = await api("/api/login", {
      name: $("login-name").value.trim().toLowerCase(),
      token: $("login-token").value.trim() });
    enterChat(out.name, out.online);
  } catch (e) { $("login-status").textContent = e.message; }
};
$("logout").onclick = async () => {
  await api("/api/logout", {}).catch(() => {});
  location.reload();
};
$("form-send").onsubmit = async (ev) => {
  ev.preventDefault();
  const to = $("to").value.trim().toLowerCase();
  const text = $("text").value.trim();
  if (!to || !text) return;
  $("send-status").textContent = "";
  try {
    const out = await api("/api/send", { to, text });
    addMessage({ from: me, to, text, ts: Math.floor(Date.now() / 1000),
                 mine: true }, true);
    $("text").value = "";
    $("send-status").textContent =
      out.delivered ? I18N[lang].delivered : I18N[lang].queued;
  } catch (e) { $("send-status").textContent = e.message; }
};

/* PWA: inštalácia na plochu Android aj iOS */
if ("serviceWorker" in navigator)
  navigator.serviceWorker.register("/sw.js").catch(() => {});
let installPrompt = null;
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault(); installPrompt = e; $("install").hidden = false;
});
$("install").onclick = async () => {
  if (!installPrompt) return;
  installPrompt.prompt();
  await installPrompt.userChoice.catch(() => {});
  installPrompt = null; $("install").hidden = true;
};
const isIos = /iPad|iPhone|iPod/.test(navigator.userAgent);
const standalone = window.matchMedia("(display-mode: standalone)").matches
  || navigator.standalone === true;
if (isIos && !standalone) $("ios-hint").hidden = false;

/* Hlasové hovory: WebRTC zvuk peer to peer, PNKX nesie
   len pozvánku a signalizáciu SDP a ICE. Len zvuk, nikdy video. */
const ICE_SERVERS = [{ urls: ["stun:stun.l.google.com:19302",
                              "stun:stun1.l.google.com:19302"] }];
let pc = null, localStream = null, callPeer = null, callOffer = null;
let pendingIce = [], callTimer = null, callStarted = 0, muted = false;

function callStatus(text) { $("send-status").textContent = text; }
function showCallBox(title, accept) {
  $("call-box").hidden = false;
  $("call-title").textContent = title;
  $("call-accept").hidden = !accept;
  $("call-mute").hidden = accept;
  $("call-hangup").textContent =
    accept ? I18N[lang].reject : I18N[lang].hangup;
}
function hideCallBox() {
  $("call-box").hidden = true; $("call-timer").textContent = "";
  clearInterval(callTimer); callTimer = null;
}
function startTimer() {
  callStarted = Date.now();
  clearInterval(callTimer);
  callTimer = setInterval(() => {
    const s = Math.floor((Date.now() - callStarted) / 1000);
    $("call-timer").textContent =
      Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  }, 500);
}
async function callApi(kind, to, extra) {
  return api("/api/call", Object.assign({ kind, to }, extra || {}));
}
async function makePc(peer) {
  localStream = await navigator.mediaDevices
    .getUserMedia({ audio: true, video: false });
  pc = new RTCPeerConnection({ iceServers: ICE_SERVERS });
  localStream.getTracks().forEach((t) => pc.addTrack(t, localStream));
  pc.ontrack = (e) => { $("remote-audio").srcObject = e.streams[0]; };
  pc.onicecandidate = (e) => {
    if (e.candidate)
      callApi("call_signal", peer,
              { ice: JSON.stringify(e.candidate) }).catch(() => {});
  };
  pc.onconnectionstatechange = () => {
    if (pc && (pc.connectionState === "failed"
        || pc.connectionState === "disconnected"
        || pc.connectionState === "closed"))
      endCall(false, I18N[lang].call_ended);
  };
  return pc;
}
async function flushIce() {
  const queued = pendingIce; pendingIce = [];
  for (const ice of queued)
    await pc.addIceCandidate(JSON.parse(ice)).catch(() => {});
}
function cleanupCall() {
  if (pc) { pc.onconnectionstatechange = null; pc.close(); pc = null; }
  if (localStream) {
    localStream.getTracks().forEach((t) => t.stop());
    localStream = null;
  }
  $("remote-audio").srcObject = null;
  callPeer = null; callOffer = null; pendingIce = []; muted = false;
  $("call-mute").textContent = I18N[lang].mute;
  hideCallBox();
}
function endCall(notify, status) {
  const peer = callPeer;
  cleanupCall();
  if (notify && peer)
    callApi("call_hangup", peer).catch(() => {});
  if (status) callStatus(status);
}
$("call-start").onclick = async () => {
  const to = $("to").value.trim().toLowerCase();
  if (!to || pc || callPeer) return;
  callPeer = to;
  showCallBox(I18N[lang].calling + " " + to + "...", false);
  try {
    await makePc(to);
    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    const out = await callApi("call_invite", to,
      { media: "audio", sdp: offer.sdp });
    if (!out.delivered) endCall(false, I18N[lang].call_offline);
  } catch (e) {
    endCall(false, e.name === "NotAllowedError"
      ? I18N[lang].mic_denied : e.message);
  }
};
$("call-accept").onclick = async () => {
  if (!callPeer || !callOffer) return;
  const peer = callPeer;
  try {
    await makePc(peer);
    await pc.setRemoteDescription({ type: "offer", sdp: callOffer });
    await flushIce();
    const answer = await pc.createAnswer();
    await pc.setLocalDescription(answer);
    await callApi("call_accept", peer, { sdp: answer.sdp });
    showCallBox(I18N[lang].in_call + " " + peer, false);
    startTimer();
  } catch (e) {
    endCall(true, e.name === "NotAllowedError"
      ? I18N[lang].mic_denied : e.message);
  }
};
$("call-hangup").onclick = () => {
  if (callOffer && !pc && callPeer) {
    const peer = callPeer; cleanupCall();
    callApi("call_reject", peer).catch(() => {});
    callStatus(I18N[lang].call_rejected);
  } else endCall(true, I18N[lang].call_ended);
};
$("call-mute").onclick = () => {
  if (!localStream) return;
  muted = !muted;
  localStream.getAudioTracks().forEach((t) => { t.enabled = !muted; });
  $("call-mute").textContent =
    muted ? I18N[lang].unmute : I18N[lang].mute;
};
async function onCallFrame(m) {
  if (m.kind === "call_invite") {
    if (pc || callPeer) {
      callApi("call_reject", m.from).catch(() => {}); return;
    }
    callPeer = m.from; callOffer = m.sdp;
    showCallBox(I18N[lang].incoming + " " + m.from, true);
    if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
  } else if (m.kind === "call_accept") {
    if (!pc || m.from !== callPeer) return;
    await pc.setRemoteDescription({ type: "answer", sdp: m.sdp })
      .catch(() => {});
    await flushIce();
    showCallBox(I18N[lang].in_call + " " + callPeer, false);
    startTimer();
  } else if (m.kind === "call_signal") {
    if (m.from !== callPeer || !m.ice) return;
    if (pc && pc.remoteDescription)
      await pc.addIceCandidate(JSON.parse(m.ice)).catch(() => {});
    else pendingIce.push(m.ice);
  } else if (m.kind === "call_reject") {
    if (m.from === callPeer) endCall(false, I18N[lang].call_rejected);
  } else if (m.kind === "call_hangup") {
    if (m.from === callPeer) endCall(false, I18N[lang].call_ended);
  }
}

fetch("/api/me").then(async (r) => {
  if (r.ok) { const out = await r.json(); enterChat(out.name, out.online); }
}).catch(() => {});
"""


def main():
    parser = argparse.ArgumentParser(prog="pnkx-web",
                                     description="PNKX web frontend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7768)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print("PNKX web beží na %s:%d" % (args.host, args.port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
