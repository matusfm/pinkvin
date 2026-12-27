#!/usr/bin/env python3
# |°> PNKX/1, interný protokol pinK.chat. Chat aj signalizácia hovoru.
# Jeden riadok JSON na jeden rámec, cez TCP, v produkcii vždy TLS.
# Len štandardná knižnica Pythonu 3. Špecifikácia je v PNKX.md.
# Zvuk hovoru sem nepatrí: PNKX nesie len pozvánku a WebRTC
# signalizáciu (SDP a ICE), zvuk ide peer to peer cez SRTP Opus,
# v pinK.chat cez pinkchat_webrtc.py. Server zvuk nikdy nevidí.
import argparse
import hashlib
import ipaddress
import hmac
import json
import os
import secrets
import socket
import ssl
import sys
import threading
import time
import uuid

VERSION = "PNKX/1"
MAX_FRAME = 65536
MAX_TEXT = 4000
MAX_QUEUE = 200
# Otvorená registrácia bez emailu a telefónu: klient v CLI sám
# vyrieši proof of work, na bežnom počítači asi sekundu, na starom
# pinK.vin hardvéri pár sekúnd. Botovi to predraží každé konto.
POW_BITS = 20
NAME_OK = set("abcdefghijklmnopqrstuvwxyz0123456789_.-")
# Mená, ktoré by sa dali zneužiť na vydávanie sa za prevádzku.
RESERVED = {"admin", "administrator", "root", "system", "support",
            "moderator", "pnkx", "pinkchat", "pinkvin", "tucniak",
            "kacmar", "official", "info", "help", "abuse", "postmaster"}


def now():
    return int(time.time())


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def valid_name(name):
    return (2 <= len(name) <= 32 and name[0].isalpha()
            and name[-1] not in ".-" and ".." not in name
            and all(c in NAME_OK for c in name)
            and name not in RESERVED)


def leading_zero_bits(digest):
    bits = 0
    for byte in digest:
        if byte == 0:
            bits += 8
            continue
        bits += 8 - byte.bit_length()
        break
    return bits


def pow_digest(name, nonce, counter):
    return hashlib.sha256(
        ("%s:%s:%s" % (name, nonce, counter)).encode()).digest()


def solve_pow(name, nonce, bits):
    counter = 0
    while leading_zero_bits(pow_digest(name, nonce, counter)) < bits:
        counter += 1
    return counter


class Store:
    """Kontá a offline fronta v jednom JSON súbore, práva 600."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.data = {"users": {}, "queue": {}}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        self.data.setdefault("users", {})
        self.data.setdefault("queue", {})
        self.data.setdefault("reg_log", [])
        self.data.setdefault("used_nonces", {})

    def save(self):
        if not self.path:
            return
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def secret(self):
        with self.lock:
            if not self.data.get("secret"):
                self.data["secret"] = secrets.token_hex(32)
                self.save()
            return self.data["secret"]

    def ip_hash(self, ip):
        return hmac.new(self.secret().encode(), (ip or "").encode(),
                        hashlib.sha256).hexdigest()[:32]

    def reg_limit_error(self, ip, per_ip_hour, global_hour):
        """Limity otvorenej registrácie. IP sa ukladá len ako hash
        a záznamy staršie ako deň sa mažú."""
        with self.lock:
            cutoff = now() - 86400
            self.data["reg_log"] = [r for r in self.data["reg_log"]
                                    if r["t"] > cutoff]
            hour = [r for r in self.data["reg_log"] if r["t"] > now() - 3600]
            if len(hour) >= global_hour:
                return ("Server dnes prijal veľa registrácií, "
                        "skús to prosím o hodinu.")
            mine = [r for r in hour if r["ip"] == self.ip_hash(ip)]
            if len(mine) >= per_ip_hour:
                return ("Z tejto adresy vzniklo veľa kont, "
                        "skús to prosím o hodinu.")
            return None

    def nonce_used(self, nonce, expires):
        with self.lock:
            self.data["used_nonces"] = {
                n: e for n, e in self.data["used_nonces"].items()
                if e > now()}
            if nonce in self.data["used_nonces"]:
                return True
            self.data["used_nonces"][nonce] = expires
            self.save()
            return False

    def register(self, name, invite, expected_invite, open_ok=False,
                 ip=""):
        with self.lock:
            if not valid_name(name):
                return None, ("Meno smie mať len malé písmená, čísla, "
                              "bodku, pomlčku a podčiarkovník a nesmie "
                              "byť rezervované.")
            if name in self.data["users"]:
                return None, "Meno je už obsadené."
            # Registrácia je otvorená. Bez pozvánky treba vyriešenú
            # proof of work výzvu, server ju overí pred týmto volaním
            # a nastaví open_ok. Pozvánka je len voliteľná skratka.
            invite_ok = bool(expected_invite) and hmac.compare_digest(
                invite or "", expected_invite)
            if self.data["users"] and not invite_ok and not open_ok:
                return None, "Registrácia potrebuje ochranu proti spamu."
            token = secrets.token_urlsafe(32)
            self.data["users"][name] = {
                "token_hash": token_hash(token), "created": now()}
            if ip:
                self.data["reg_log"].append(
                    {"t": now(), "ip": self.ip_hash(ip)})
            self.save()
            return token, None

    def created_at(self, name):
        user = self.data["users"].get(name) or {}
        return user.get("created", 0)

    def check(self, name, token):
        user = self.data["users"].get(name)
        return bool(user) and hmac.compare_digest(
            user["token_hash"], token_hash(token or ""))

    def exists(self, name):
        return name in self.data["users"]

    def enqueue(self, name, frame):
        with self.lock:
            queue = self.data["queue"].setdefault(name, [])
            if len(queue) >= MAX_QUEUE:
                return False
            queue.append(frame)
            self.save()
            return True

    def drain(self, name):
        with self.lock:
            frames = self.data["queue"].pop(name, [])
            if frames:
                self.save()
            return frames


class Conn:
    def __init__(self, sock, ip=""):
        self.sock = sock
        self.peer_ip = ip
        self.ip = ip
        self.buf = b""
        self.name = None
        self.lock = threading.Lock()

    def set_client_ip(self, frame):
        """Web frontend na localhoste odovzdá skutočnú IP
        návštevníka v poli client_ip, aby limity registrácie
        a prihlásenia platili preňho, nie pre frontend.
        Zvonku sa client_ip ignoruje, inak by si ju útočník
        vymyslel a limity by obišiel."""
        if self.peer_ip not in ("127.0.0.1", "::1"):
            return
        raw = str(frame.get("client_ip", "") or "")
        try:
            self.ip = str(ipaddress.ip_address(raw))
        except ValueError:
            pass

    def send(self, frame):
        line = (json.dumps(frame, ensure_ascii=False) + "\n").encode()
        with self.lock:
            self.sock.sendall(line)

    def recv(self):
        while b"\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                return None
            self.buf += chunk
            if len(self.buf) > MAX_FRAME:
                raise ValueError("Rámec je príliš veľký.")
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line.decode())


class Server:
    def __init__(self, host, port, store, invite="", tls_context=None,
                 pow_bits=POW_BITS, reg_per_ip_hour=5, reg_global_hour=30,
                 msg_per_min=60, new_msg_per_hour=30, call_per_min=10):
        self.host, self.port = host, port
        self.store, self.invite = store, invite
        self.tls_context = tls_context
        self.pow_bits = pow_bits
        self.reg_per_ip_hour = reg_per_ip_hour
        self.reg_global_hour = reg_global_hour
        self.msg_per_min = msg_per_min
        self.new_msg_per_hour = new_msg_per_hour
        self.call_per_min = call_per_min
        self.online = {}
        self.conns_per_ip = {}
        self.challenge_log = {}
        self.failed_hello = {}
        self.send_log = {}
        self.lock = threading.Lock()
        self.sock = None

    def start(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((self.host, self.port))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def _accept(self):
        while True:
            try:
                raw, addr = self.sock.accept()
            except OSError:
                return
            ip = addr[0] if addr else ""
            with self.lock:
                # Localhost je dôveryhodný web frontend, drží
                # spojenie za každého prihláseného návštevníka.
                if ip not in ("127.0.0.1", "::1") and \
                        self.conns_per_ip.get(ip, 0) >= 20:
                    raw.close()
                    continue
                self.conns_per_ip[ip] = self.conns_per_ip.get(ip, 0) + 1
            if self.tls_context:
                try:
                    raw.settimeout(15)
                    raw = self.tls_context.wrap_socket(raw, server_side=True)
                except (ssl.SSLError, OSError):
                    raw.close()
                    with self.lock:
                        self.conns_per_ip[ip] -= 1
                    continue
            # Neprihlásené spojenie nesmie visieť donekonečna.
            raw.settimeout(60)
            threading.Thread(target=self._serve, args=(Conn(raw, ip),),
                             daemon=True).start()

    def _challenge_sig(self, name, ip, nonce, expires):
        msg = "%s|%s|%s|%s|%s" % (name, ip, nonce, expires, self.pow_bits)
        return hmac.new(self.store.secret().encode(), msg.encode(),
                        hashlib.sha256).hexdigest()

    def _issue_challenge(self, conn, name):
        with self.lock:
            log = [t for t in self.challenge_log.get(conn.ip, [])
                   if t > now() - 3600]
            if len(log) >= 20:
                conn.send({"type": "error", "error":
                           "Veľa pokusov o registráciu, skús to o hodinu."})
                return
            log.append(now())
            self.challenge_log[conn.ip] = log
        nonce = secrets.token_hex(16)
        expires = now() + 300
        conn.send({"type": "register_challenge", "name": name,
                   "nonce": nonce, "expires": expires,
                   "bits": self.pow_bits,
                   "sig": self._challenge_sig(name, conn.ip, nonce,
                                              expires)})

    def _verify_pow(self, conn, frame):
        name = frame.get("name", "")
        nonce = str(frame.get("nonce", ""))
        expires = frame.get("expires", 0)
        if not isinstance(expires, int) or expires < now():
            return "Ochrana proti spamu vypršala, skús registráciu znova."
        expected = self._challenge_sig(name, conn.ip, nonce, expires)
        if not hmac.compare_digest(str(frame.get("sig", "")), expected):
            return "Ochrana proti spamu nesedí, skús registráciu znova."
        counter = frame.get("counter")
        if not isinstance(counter, int) or counter < 0:
            return "Ochrana proti spamu nesedí, skús registráciu znova."
        if leading_zero_bits(pow_digest(name, nonce, counter)) < self.pow_bits:
            return "Ochrana proti spamu nesedí, skús registráciu znova."
        if self.store.nonce_used(nonce, expires):
            return "Ochrana proti spamu už bola použitá, skús znova."
        return None

    def _send_allowed(self, conn, kind):
        """Limity správ a hovorov. Nové konto má prvú hodinu
        prísnejší strop, aby čerstvý spam účet hneď nezaplavil ľudí."""
        with self.lock:
            log = [t for t in self.send_log.get(conn.name, [])
                   if t > now() - 3600]
            minute = [t for t in log if t > now() - 60]
            if kind == "msg":
                if len(minute) >= self.msg_per_min:
                    return False
                age = now() - self.store.created_at(conn.name)
                if age < 3600 and len(log) >= self.new_msg_per_hour:
                    return False
            elif len(minute) >= self.call_per_min:
                return False
            log.append(now())
            self.send_log[conn.name] = log
            return True

    def _route(self, sender, frame):
        """Správa aj signalizácia hovoru idú tou istou cestou."""
        to = frame.get("to", "")
        if not self.store.exists(to):
            sender.send({"type": "error", "error": "Kontakt neexistuje: " + to})
            return
        out = dict(frame)
        out["from"] = sender.name
        out.setdefault("id", uuid.uuid4().hex)
        out.setdefault("ts", now())
        with self.lock:
            peer = self.online.get(to)
        if peer:
            peer.send(out)
            delivered = True
        elif frame["type"] == "msg":
            if not self.store.enqueue(to, out):
                sender.send({"type": "error", "error":
                             "Príjemca má plnú offline frontu."})
                return
            delivered = False
        else:
            delivered = False  # hovor offline človeku nezvoní
        sender.send({"type": "ack", "id": out["id"], "to": to,
                     "delivered": delivered})

    def _serve(self, conn):
        try:
            while True:
                frame = conn.recv()
                if frame is None:
                    break
                conn.set_client_ip(frame)
                kind = frame.get("type")
                if kind == "register":
                    name = frame.get("name", "")
                    if not valid_name(name):
                        conn.send({"type": "error", "error":
                                   "Meno je neplatné alebo rezervované."})
                        continue
                    if self.store.exists(name):
                        conn.send({"type": "error",
                                   "error": "Meno je už obsadené."})
                        continue
                    invite_ok = bool(self.invite) and hmac.compare_digest(
                        frame.get("invite", "") or "", self.invite)
                    if not invite_ok and "counter" not in frame:
                        self._issue_challenge(conn, name)
                        continue
                    if not invite_ok:
                        err = self._verify_pow(conn, frame)
                        if err:
                            conn.send({"type": "error", "error": err})
                            continue
                        err = self.store.reg_limit_error(
                            conn.ip, self.reg_per_ip_hour,
                            self.reg_global_hour)
                        if err:
                            conn.send({"type": "error", "error": err})
                            continue
                    token, err = self.store.register(
                        name, frame.get("invite", ""), self.invite,
                        open_ok=not invite_ok, ip=conn.ip)
                    if err:
                        conn.send({"type": "error", "error": err})
                    else:
                        conn.send({"type": "registered",
                                   "name": name, "token": token})
                elif kind == "hello":
                    if frame.get("version") != VERSION:
                        conn.send({"type": "error",
                                   "error": "Server hovorí " + VERSION})
                        break
                    if not self.store.check(frame.get("name", ""),
                                            frame.get("token", "")):
                        with self.lock:
                            log = [t for t in
                                   self.failed_hello.get(conn.ip, [])
                                   if t > now() - 3600]
                            log.append(now())
                            self.failed_hello[conn.ip] = log
                        conn.send({"type": "error",
                                   "error": "Zlé meno alebo token."})
                        break
                    with self.lock:
                        failed = [t for t in
                                  self.failed_hello.get(conn.ip, [])
                                  if t > now() - 3600]
                    if len(failed) >= 20:
                        conn.send({"type": "error", "error":
                                   "Veľa zlých prihlásení, skús o hodinu."})
                        break
                    conn.name = frame["name"]
                    conn.sock.settimeout(None)
                    with self.lock:
                        self.online[conn.name] = conn
                        peers = sorted(self.online)
                    conn.send({"type": "welcome", "name": conn.name,
                               "online": peers})
                    for queued in self.store.drain(conn.name):
                        conn.send(queued)
                elif conn.name is None:
                    conn.send({"type": "error",
                               "error": "Najprv hello alebo register."})
                elif kind in ("msg", "call_invite", "call_accept",
                              "call_reject", "call_hangup", "call_signal"):
                    if kind == "msg" and not str(frame.get("text", "")).strip():
                        conn.send({"type": "error", "error": "Prázdna správa."})
                    elif kind == "msg" and len(str(frame["text"])) > MAX_TEXT:
                        conn.send({"type": "error", "error":
                                   "Správa je príliš dlhá."})
                    elif not self._send_allowed(conn, kind):
                        conn.send({"type": "error", "error":
                                   "Príliš veľa správ, chvíľu počkaj."})
                    else:
                        self._route(conn, frame)
                elif kind == "who":
                    with self.lock:
                        peers = sorted(self.online)
                    conn.send({"type": "presence", "online": peers})
                elif kind == "ping":
                    conn.send({"type": "pong", "ts": now()})
                else:
                    conn.send({"type": "error",
                               "error": "Neznámy rámec: " + str(kind)})
        except (OSError, ValueError, json.JSONDecodeError):
            pass
        finally:
            with self.lock:
                if conn.ip in self.conns_per_ip:
                    self.conns_per_ip[conn.ip] = max(
                        0, self.conns_per_ip[conn.ip] - 1)
                if conn.name and self.online.get(conn.name) is conn:
                    del self.online[conn.name]
            try:
                conn.sock.close()
            except OSError:
                pass


class Client:
    def __init__(self, host, port, use_tls=False):
        raw = socket.create_connection((host, port), timeout=10)
        if use_tls:
            raw = ssl.create_default_context().wrap_socket(
                raw, server_hostname=host)
        self.conn = Conn(raw)
        self.name = None

    def register(self, name, invite="", on_challenge=None):
        frame = {"type": "register", "name": name, "invite": invite}
        for _ in range(3):
            self.conn.send(frame)
            reply = self.conn.recv()
            if reply.get("type") == "register_challenge":
                if on_challenge:
                    on_challenge(reply)
                frame = {"type": "register", "name": name,
                         "nonce": reply["nonce"],
                         "expires": reply["expires"], "sig": reply["sig"],
                         "counter": solve_pow(name, reply["nonce"],
                                              reply["bits"])}
                continue
            if reply.get("type") == "error":
                raise RuntimeError(reply["error"])
            return reply["token"]
        raise RuntimeError("Registrácia sa nepodarila.")

    def hello(self, name, token):
        self.conn.send({"type": "hello", "version": VERSION,
                        "name": name, "token": token})
        reply = self.conn.recv()
        if reply.get("type") == "error":
            raise RuntimeError(reply["error"])
        self.name = name
        return reply

    def send_msg(self, to, text):
        self.conn.send({"type": "msg", "to": to, "text": text})
        return self.conn.recv()  # ack

    def call(self, kind, to, **extra):
        frame = {"type": kind, "to": to}
        frame.update(extra)
        self.conn.send(frame)
        return self.conn.recv()  # ack

    def recv(self):
        return self.conn.recv()

    def close(self):
        self.conn.sock.close()


def config_path():
    base = os.environ.get("PNKX_HOME") or os.path.expanduser(
        "~/.local/share/pinkchat")
    return os.path.join(base, "pnkx.json")


def load_config():
    with open(config_path(), encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg):
    path = config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False)
    os.chmod(path, 0o600)


def main(argv=None):
    p = argparse.ArgumentParser(prog="pnkx", description="PNKX/1 klient a server")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("server")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=7769)
    s.add_argument("--data", default="pnkx-server.json")
    s.add_argument("--invite", default=os.environ.get("PNKX_INVITE", ""))
    s.add_argument("--tls-cert")
    s.add_argument("--tls-key")
    r = sub.add_parser("register")
    r.add_argument("name")
    r.add_argument("--server", default="pnkx.kacmar.online")
    r.add_argument("--port", type=int, default=7769)
    r.add_argument("--invite", default="",
                   help="voliteľná pozvánka, bez nej registrácia "
                        "prejde ochranou proti spamu")
    r.add_argument("--tls", action="store_true",
                   help="TLS aj pre localhost, mimo localhostu je "
                        "TLS predvolené")
    r.add_argument("--no-tls", action="store_true",
                   help="bez TLS, len na lokálny test")
    for name in ("send", "listen", "who", "call"):
        c = sub.add_parser(name)
        if name in ("send", "call"):
            c.add_argument("to")
        if name == "send":
            c.add_argument("text")
    a = p.parse_args(argv)

    if a.cmd == "server":
        ctx = None
        if a.tls_cert:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(a.tls_cert, a.tls_key)
        elif a.host not in ("127.0.0.1", "localhost", "::1"):
            print("Bez TLS server púšťam len na localhost. "
                  "V produkcii daj --tls-cert a --tls-key.", file=sys.stderr)
            return 2
        server = Server(a.host, a.port, Store(a.data), a.invite, ctx).start()
        print("PNKX server beží na %s:%d" % (a.host, server.port), flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        return 0

    if a.cmd == "register":
        use_tls = not a.no_tls and (
            a.tls or a.server not in ("127.0.0.1", "localhost", "::1"))
        client = Client(a.server, a.port, use_tls)
        try:
            token = client.register(
                a.name, a.invite,
                on_challenge=lambda reply: print(
                    "Registrácia je otvorená. Riešim ochranu proti "
                    "spamu, chvíľu to potrvá...", flush=True))
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        save_config({"server": a.server, "port": a.port, "tls": use_tls,
                     "name": a.name, "token": token})
        print("Konto %s@%s je vytvorené, token je uložený s právami 600."
              % (a.name, a.server))
        return 0

    cfg = load_config()
    client = Client(cfg["server"], cfg["port"], cfg.get("tls", False))
    client.hello(cfg["name"], cfg["token"])
    if a.cmd == "send":
        ack = client.send_msg(a.to, a.text)
        print("Doručené." if ack.get("delivered")
              else "Príjemca je offline, správa čaká vo fronte.")
    elif a.cmd == "who":
        client.conn.send({"type": "who"})
        print(", ".join(client.recv().get("online", [])) or "Nikto online.")
    elif a.cmd == "call":
        ack = client.call("call_invite", a.to, media="audio")
        print("Zvoní." if ack.get("delivered")
              else "Príjemca je offline, hovor nezvoní.")
    elif a.cmd == "listen":
        print("Počúvam ako %s, koniec cez Ctrl+C." % cfg["name"])
        try:
            while True:
                frame = client.recv()
                if frame is None:
                    break
                print(json.dumps(frame, ensure_ascii=False), flush=True)
        except KeyboardInterrupt:
            pass
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
