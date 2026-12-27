#!/usr/bin/env python3
# |°> pinK.chat, komunikátor pre pinK.vin z pinK.stuff. Len štandardná knižnica.
# Kontakty, chat a hovor len zvuk v 80x25, bez GUI a bez myši.
# pinK.chat je multitool. Jami je jeho pôvodný backend a terminálová
# tvár Jami, https://jami.net, ďalšie protokoly majú vlastné backendy.
# Hovor sa nikdy nepredstiera: keď chýba media engine, pomocný program
# alebo zvukové zariadenie, pinK.chat to povie a hovor nevytvorí.
# Farby pinK.vin: námornícka modrá #071A2B, ľadová biela #EEF5F7,
# mätová #7FE0B0, ružová #FF7BAC.
import argparse, base64, codecs, getpass, hashlib, html, json, os, queue, re, select, shutil, socket, ssl, struct, subprocess, sys, threading, time, unicodedata
from collections import deque
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape, quoteattr as xml_quoteattr
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path

VERSION = "0.1.0"
DAYS_SK = ["pondelok", "utorok", "streda", "štvrtok", "piatok", "sobota", "nedeľa"]
JAMI_ID_RE = re.compile(r"^[0-9a-fA-F]{40}$")

class C:
    on = True
    @staticmethod
    def wrap(code, s):
        return f"\033[{code}m{s}\033[0m" if C.on else s
    @classmethod
    def mint(cls, s): return cls.wrap("38;2;127;224;176", s)
    @classmethod
    def pink(cls, s): return cls.wrap("38;2;255;123;172", s)
    @classmethod
    def dim(cls, s):  return cls.wrap("38;2;138;160;175", s)

def width(s):
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1
               for ch in re.sub(r"\033\[[0-9;]*m", "", s))
def pad(s, n): return s + " " * max(0, n - width(s))
def clip(s, n):
    out, w = "", 0
    for ch in s:
        cw = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if w + cw > n: break
        out += ch; w += cw
    return out
def line(s=""): return pad(clip(s, 80), 80)

def valid_jami_id(s): return bool(JAMI_ID_RE.match((s or "").strip()))
def fingerprint(jami_id):
    j = (jami_id or "").lower()
    return " ".join(j[i:i+4] for i in range(0, len(j), 4)) if j else "(bez Jami ID)"

PROTOCOL_LABELS = {
    "pnkx": "PNKX", "jami": "Jami", "signal": "Signal",
    "whatsapp": "WhatsApp", "matrix": "Matrix", "xmpp": "XMPP",
    "mastodon": "Mastodon", "bluesky": "Bluesky",
    "simplex": "SimpleX", "delta": "Delta Chat", "briar": "Briar",
}
PROTOCOL_ORDER = list(PROTOCOL_LABELS)

def protocol_key(value):
    key = (value or "jami").strip().lower().replace(" ", "")
    return {"bsky": "bluesky", "deltachat": "delta",
            "gotosocial": "mastodon"}.get(key, key)

@dataclass
class Contact:
    name: str
    jami_id: str = ""
    status: str = "offline"          # online, offline, nerušiť, nastaviť
    last: str = ""
    unread: int = 0
    conversation_id: str = ""
    protocol: str = "jami"
    address: str = ""
    detail: str = ""
    action: str = ""
    def __post_init__(self):
        self.protocol = protocol_key(self.protocol)
        if self.jami_id and not valid_jami_id(self.jami_id):
            raise ValueError(f"Neplatné Jami ID pre {self.name}: čakám 40 hex znakov.")
        if not self.address and self.jami_id:
            self.address = self.jami_id
    @property
    def key(self):
        return f"{self.protocol}:{(self.address or self.name).lower()}"
    @property
    def label(self):
        return f"{self.name} ({PROTOCOL_LABELS.get(self.protocol, self.protocol)})"

@dataclass
class Message:
    who: str                          # meno kontaktu alebo "ja"
    text: str
    at: str = ""
    state: str = "uložená"            # uložená, vo fronte, odoslaná cez Jami

@dataclass
class CallSession:
    contact: str
    state: str = "zvoní"
    started: float = field(default_factory=time.time)
    connected_at: float = 0.0
    muted: bool = False
    volume: int = 70
    video: bool = False               # pinK.chat je len zvuk, vždy False
    transcript_consent_me: bool = False
    transcript_consent_peer: bool = False
    protocol: str = "jami"
    backend_call_id: str = ""
    peer: str = ""
    direction: str = "odchádzajúci"
    ended_at: float = 0.0
    end_reason: str = ""
    simulation: bool = False
    encryption: str = "nepotvrdené"
    quality: str = ""
    latency_ms: int = 0
    error: str = ""
    def connect(self, now=None):
        if self.ended_at:
            return self
        self.state = "spojené"
        if not self.connected_at:
            self.connected_at = now or time.time()
        return self
    def finish(self, state="ukončené", reason="", now=None):
        if not self.ended_at:
            self.ended_at = now or time.time()
            self.state = state
            self.end_reason = reason or state
        return self
    def hangup(self, now=None):
        return self.finish("ukončené", "zavesené mnou", now)
    def reject(self, now=None):
        return self.finish("odmietnuté", "odmietnuté mnou", now)
    def toggle_mute(self): self.muted = not self.muted; return self.muted
    def set_volume(self, delta):
        self.volume = max(0, min(100, self.volume + delta)); return self.volume
    @property
    def transcript_allowed(self):
        return self.transcript_consent_me and self.transcript_consent_peer
    def duration(self, now=None):
        base = self.connected_at or self.started
        end = self.ended_at or now or time.time()
        sec = max(0, int(end - base))
        return f"{sec // 60:02d}:{sec % 60:02d}"

class BackendUnavailable(Exception): pass
class CallUnsupported(BackendUnavailable): pass

@dataclass(frozen=True)
class CallCapability:
    protocol: str
    label: str
    service: str
    pinkchat: str
    outgoing: str
    incoming: str
    control: str
    reason: str
    requirements: str = ""
    def as_dict(self):
        return asdict(self)

# Stav je vždy o konkrétnom backende v pinK.chat, nie všeobecné
# tvrdenie o službe. Hodnoty: dostupné, čiastočné, chýba pomocník,
# zatiaľ nie, nepodporované.
CALL_CAPABILITIES = {
    "pnkx": CallCapability(
        "pnkx", "PNKX", "áno", "čiastočné", "čiastočné", "čiastočné",
        "pozvánka, prijatie, odmietnutie a zavesenie cez signalizáciu",
        "PNKX nesie len signalizáciu hovoru, zvuk má ísť peer to peer "
        "cez WebRTC pomocníka. Živý zvuk cez PNKX ešte nie je overený.",
        "PNKX konto a WebRTC pomocník"),
    "jami": CallCapability(
        "jami", "Jami", "áno", "čiastočné", "áno", "áno",
        "prijať, odmietnuť, zavesiť, stlmiť",
        "jamid robí signalizáciu aj zvuk, pinK.chat ho ovláda cez D-Bus. "
        "Obsah hlasu treba overiť na stroji s mikrofónom a reproduktorom.",
        "jamid, gdbus a zvukové zariadenia"),
    "signal": CallCapability(
        "signal", "Signal", "áno", "chýba pomocník", "čiastočné",
        "čiastočné", "prijať, odmietnuť, zavesiť, zoznam",
        "signal-cli má call API vrátane subscribeCallEvents, ale "
        "zvuk a RingRTC robí samostatný signal-call-tunnel, ktorý "
        "v oficiálnom balíku chýba a potrebuje PipeWire alebo "
        "PulseAudio na stroji so zvukom.",
        "signal-cli daemon a signal-call-tunnel"),
    "whatsapp": CallCapability(
        "whatsapp", "WhatsApp", "áno", "zatiaľ nie", "nie", "nie",
        "nie",
        "Samotné whatsmeow hovor nevie, vie len ukázať a odmietnuť "
        "prichádzajúci hovor. Open source nadstavba meowcaller zvuk "
        "vie, ale v pinK.chat ešte nie je zapojená a otestovaná, "
        "preto hovor zatiaľ nevytvorím.",
        "meowcaller v Go klientovi a ALSA zvuk"),
    "matrix": CallCapability(
        "matrix", "Matrix", "áno", "čiastočné", "čiastočné",
        "čiastočné", "zavesiť a odmietnuť cez udalosti",
        "Legacy 1 na 1 VoIP signalizácia ide cez m.call udalosti, "
        "zvuk robí voliteľný WebRTC pomocník. MatrixRTC a E2EE hovory "
        "táto cesta nerieši.",
        "Matrix token, miestnosť, WebRTC pomocník, TURN podľa siete"),
    "xmpp": CallCapability(
        "xmpp", "XMPP", "áno", "zatiaľ nie", "nie", "nie", "nie",
        "XMPP hovor potrebuje Jingle, RTP alebo WebRTC a zvyčajne TURN. "
        "Súčasný klient ani Prosody nasadenie to ešte nemajú.",
        "Jingle klient, media engine a TURN"),
    "simplex": CallCapability(
        "simplex", "SimpleX", "áno", "čiastočné", "čiastočné",
        "čiastočné", "pozvánka, odmietnutie a ukončenie",
        "simplex-chat má call signalizáciu, mikrofón, reproduktor "
        "a WebRTC médiá musí dodať samostatný pomocník.",
        "simplex-chat API a WebRTC pomocník"),
    "delta": CallCapability(
        "delta", "Delta Chat", "áno", "čiastočné", "čiastočné",
        "čiastočné", "prijať, odmietnuť a zavesiť",
        "Delta Chat RPC má call signalizáciu a ICE servery, zvuk "
        "robí voliteľný WebRTC pomocník.",
        "deltachat-rpc-server a WebRTC pomocník"),
    "mastodon": CallCapability(
        "mastodon", "Mastodon a GoToSocial", "nie", "nepodporované",
        "nie", "nie", "nie",
        "Natívny hovor v Mastodon ani GoToSocial DM nie je."),
    "bluesky": CallCapability(
        "bluesky", "Bluesky", "nie", "nepodporované", "nie", "nie",
        "nie", "Natívny DM hovor v Bluesky nie je."),
    "briar": CallCapability(
        "briar", "Briar", "nie", "nepodporované", "nie", "nie",
        "nie", "Briar hlasové ani video hovory nemá."),
}

def call_capability(protocol):
    key = (protocol or "").strip().lower()
    aliases = {"deltachat": "delta", "delta-chat": "delta",
               "gotosocial": "mastodon", "bsky": "bluesky"}
    key = aliases.get(key, key)
    if key not in CALL_CAPABILITIES:
        raise CallUnsupported(
            f"Protokol {protocol} pre hovory nepoznám. "
            "Zoznam ukáže pinkchat --call-capabilities.")
    return CALL_CAPABILITIES[key]

def render_call_capabilities(protocol=""):
    rows = [call_capability(protocol)] if protocol else list(
        CALL_CAPABILITIES.values())
    out = []
    for cap in rows:
        out.append(
            f"{cap.label}: služba {cap.service}, pinK.chat {cap.pinkchat}, "
            f"odchádzajúci {cap.outgoing}, prichádzajúci {cap.incoming}, "
            f"ovládanie {cap.control}")
        out.append(f"  {cap.reason}")
        if cap.requirements:
            out.append(f"  Potrebuje: {cap.requirements}.")
    return "\n".join(out)

class LocalBackend:
    """Offline fronta. Správa čaká u odosielateľa, kým sa druhá strana objaví.
    Nie je to doručenie ako Signal a pinK.chat to hovorí nahlas."""
    name = "lokálna fronta"
    def available(self): return True
    def send_message(self, contact, text):
        return Message("ja", text, now_hm(), "vo fronte")
    def place_call(self, contact):
        return CallSession(contact.name, protocol="simulácia",
                           simulation=True,
                           encryption="simulácia bez spojenia")

class JamiBackend:
    """Tenká vrstva nad jamid cez D-Bus cx.ring.Ring.
    Text 1 na 1 ide cez swarm: ConfigurationManager sendMessage
    účet a conversationId. Staré sendTextMessage bez konverzácie
    nepoužívame, nesynchronizuje sa medzi zariadeniami.
    Hovor ide cez CallManager placeCallWithMedia a acceptWithMedia
    len so zvukom. Video sa v pinK.chat nikdy nežiada. Media zoznam
    je vnorený typ aa{ss}, ktorý dbus-send nevie poslať, preto ho
    posiela gdbus. Jednoduché metódy idú cez dbus-send."""
    name = "Jami (jamid cez D-Bus)"
    AUDIO_MEDIA = ("[{'MEDIA_TYPE': 'MEDIA_TYPE_AUDIO', "
                   "'ENABLED': 'true', 'MUTED': 'false', "
                   "'SOURCE': '', 'LABEL': 'audio_0'}]")
    def __init__(self, account_id="", runner=None):
        self.account_id = account_id or os.environ.get("PINKCHAT_JAMI_ACCOUNT", "")
        self.runner = runner
    @staticmethod
    def jamid_path():
        # Debian balíček jami-daemon dáva jamid do /usr/libexec, nie do PATH.
        # Overené naživo 2026-12-26 s jamid 20261218 na optiplexe.
        return shutil.which("jamid") or ("/usr/libexec/jamid"
            if os.path.exists("/usr/libexec/jamid") else None)
    def available(self):
        return bool(self.jamid_path() and shutil.which("dbus-send"))
    def call_available(self):
        return bool(self.available() and shutil.which("gdbus")
                    and self.account_id)
    def status(self):
        if not self.jamid_path():
            return "jamid nie je nainštalované, Jami spojenie zatiaľ nejde"
        if not shutil.which("dbus-send"):
            return "chýba dbus-send, jamid sa nedá ovládať"
        if not self.account_id:
            return "jamid je tu, chýba ID účtu v PINKCHAT_JAMI_ACCOUNT"
        if not shutil.which("gdbus"):
            return ("jamid a účet sú tu, na hovor len so zvukom "
                    "chýba gdbus z balíka glib")
        return "jamid je tu, účet je nastavený a gdbus je tu"
    def dbus_command(self, interface_method, args):
        return ["dbus-send", "--session", "--print-reply",
                "--dest=cx.ring.Ring", "/cx/ring/Ring/ConfigurationManager",
                f"cx.ring.Ring.ConfigurationManager.{interface_method}"] + args
    def send_message_command(self, contact, text):
        if not contact.conversation_id:
            raise BackendUnavailable("Kontakt nemá conversationId, najprv treba swarm konverzáciu v Jami.")
        # Signatúra sendMessage je (s, s, s, s, i), posledný je flag.
        # Bez neho jamid príkaz odmietne, overené naživo 2026-12-26.
        return self.dbus_command("sendMessage",
            [f"string:{self.account_id}", f"string:{contact.conversation_id}",
             f"string:{text}", "string:", "int32:0"])
    def call_command(self, method, args):
        return ["dbus-send", "--session", "--print-reply",
                "--dest=cx.ring.Ring", "/cx/ring/Ring/CallManager",
                f"cx.ring.Ring.CallManager.{method}"] + args
    def gdbus_call_command(self, method, args):
        return ["gdbus", "call", "--session", "--dest", "cx.ring.Ring",
                "--object-path", "/cx/ring/Ring/CallManager",
                "--method", f"cx.ring.Ring.CallManager.{method}"] + args
    def place_call_command(self, contact):
        if not valid_jami_id(contact.jami_id):
            raise BackendUnavailable("Kontakt nemá platné Jami ID, zavolať sa nedá.")
        return self.gdbus_call_command(
            "placeCallWithMedia",
            [self.account_id, contact.jami_id, self.AUDIO_MEDIA])
    def accept_call_command(self, call_id):
        return self.gdbus_call_command(
            "acceptWithMedia",
            [self.account_id, str(call_id), self.AUDIO_MEDIA])
    def reject_call_command(self, call_id):
        return self.call_command(
            "refuse", [f"string:{self.account_id}",
                       f"string:{call_id}"])
    def hangup_call_command(self, call_id):
        return self.call_command(
            "hangUp", [f"string:{self.account_id}",
                       f"string:{call_id}"])
    def mute_call_command(self, call_id, muted):
        return self.call_command(
            "muteLocalMedia",
            [f"string:{self.account_id}", f"string:{call_id}",
             "string:MEDIA_TYPE_AUDIO",
             "boolean:true" if muted else "boolean:false"])
    def call_list_command(self):
        return self.call_command(
            "getCallList", [f"string:{self.account_id}"])
    def call_details_command(self, call_id):
        return self.call_command(
            "getCallDetails",
            [f"string:{self.account_id}", f"string:{call_id}"])
    @staticmethod
    def parse_gdbus_string(output):
        match = re.search(r"\(\s*'([^']*)'\s*,?\s*\)", output or "")
        if match:
            return match.group(1)
        match = re.search(r'string "([^"]*)"', output or "")
        return match.group(1) if match else ""
    @staticmethod
    def parse_gdbus_bool(output):
        text = (output or "").strip().lower()
        if "true" in text:
            return True
        if "false" in text:
            return False
        return None
    @staticmethod
    def parse_dbus_strings(output):
        return re.findall(r'string "([^"]*)"', output or "")
    @staticmethod
    def parse_call_details(output):
        pairs = re.findall(
            r'dict entry\(\s*string "([^"]*)"\s+string "([^"]*)"\s*\)',
            output or "", flags=re.S)
        return dict(pairs)
    @staticmethod
    def parse_call_event(line):
        """Udalosť z gdbus monitor alebo dbus-monitor ako slovník."""
        text = line or ""
        if "incomingCall" in text:
            strings = re.findall(r"'([^']*)'", text)
            if len(strings) >= 3:
                return {"type": "incoming", "account_id": strings[0],
                        "call_id": strings[1], "peer": strings[2]}
        if "callStateChanged" in text:
            strings = re.findall(r"'([^']*)'", text)
            if len(strings) >= 3:
                return {"type": "state", "account_id": strings[0],
                        "call_id": strings[1], "state": strings[2]}
        return None
    @staticmethod
    def map_call_state(state):
        return {
            "INCOMING": "prichádzajúci",
            "CONNECTING": "spája sa",
            "RINGING": "zvoní",
            "CURRENT": "spojené",
            "HOLD": "podržané",
            "BUSY": "obsadené",
            "FAILURE": "zlyhalo",
            "HUNGUP": "ukončené",
            "OVER": "ukončené",
        }.get((state or "").upper(), "neznámy stav")
    def _run(self, cmd, for_call=False):
        ready = self.call_available() if for_call else (
            self.available() and self.account_id)
        if self.runner is None and not ready:
            raise BackendUnavailable(self.status() + ".")
        if self.runner is not None:
            return self.runner(cmd)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=15)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise BackendUnavailable(f"jamid príkaz zlyhal: {e}")
        if r.returncode != 0:
            raise BackendUnavailable(
                "jamid odmietlo príkaz: "
                + (r.stderr.strip() or r.stdout.strip()))
        return r.stdout
    def send_message(self, contact, text):
        if self.runner is None and (
                not self.available() or not self.account_id):
            raise BackendUnavailable(self.status() + ". Správa zostáva vo fronte.")
        self._run(self.send_message_command(contact, text))
        return Message("ja", text, now_hm(), "odoslaná cez Jami")
    def place_call(self, contact):
        output = self._run(self.place_call_command(contact), for_call=True)
        call_id = self.parse_gdbus_string(output)
        if not call_id:
            raise BackendUnavailable(
                "jamid nevrátilo ID hovoru, hovor sa nepotvrdil: "
                + (output or "").strip()[:200])
        return CallSession(contact.name, protocol="jami",
                           backend_call_id=call_id,
                           peer=contact.jami_id,
                           encryption="Jami koncové šifrovanie")
    def accept_call(self, call_id, contact=""):
        output = self._run(self.accept_call_command(call_id),
                           for_call=True)
        if self.parse_gdbus_bool(output) is False:
            raise BackendUnavailable("jamid hovor neprijalo.")
        return CallSession(contact or str(call_id), state="spája sa",
                           protocol="jami",
                           backend_call_id=str(call_id),
                           direction="prichádzajúci",
                           encryption="Jami koncové šifrovanie")
    def reject_call(self, call_id):
        output = self._run(self.reject_call_command(call_id),
                           for_call=True)
        if "boolean false" in (output or ""):
            raise BackendUnavailable("jamid odmietnutie nepotvrdilo.")
        return True
    def hangup_call(self, call_id):
        output = self._run(self.hangup_call_command(call_id),
                           for_call=True)
        if "boolean false" in (output or ""):
            raise BackendUnavailable("jamid zavesenie nepotvrdilo.")
        return True
    def set_muted(self, call_id, muted):
        output = self._run(self.mute_call_command(call_id, muted),
                           for_call=True)
        if "boolean false" in (output or ""):
            raise BackendUnavailable("jamid stlmenie nepotvrdilo.")
        return bool(muted)
    def call_list(self):
        output = self._run(self.call_list_command(), for_call=True)
        return self.parse_dbus_strings(output)
    def call_details(self, call_id):
        output = self._run(self.call_details_command(call_id),
                           for_call=True)
        return self.parse_call_details(output)
    def listen_events(self, seconds=60):
        """Čaká na Jami call udalosti cez gdbus monitor."""
        if not shutil.which("gdbus"):
            raise BackendUnavailable(
                "Na počúvanie Jami hovorov chýba gdbus z balíka glib.")
        cmd = ["gdbus", "monitor", "--session", "--dest", "cx.ring.Ring",
               "--object-path", "/cx/ring/Ring/CallManager"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        events = []
        deadline = time.time() + max(1, int(seconds))
        try:
            while time.time() < deadline:
                remaining = deadline - time.time()
                proc.stdout.flush()
                import select
                ready, _, _ = select.select([proc.stdout], [], [],
                                            min(1.0, remaining))
                if not ready:
                    continue
                line = proc.stdout.readline()
                if not line:
                    break
                event = self.parse_call_event(line)
                if event:
                    events.append(event)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
        return events

# ---------- XMPP backend, len štandardná knižnica ----------
# Minimálny klient pre vlastný Prosody server: STARTTLS na porte 5222,
# SASL PLAIN, bind resource, session, presence, chat správa tam a späť
# a čítanie MAM archívu. Bez OMEMO, bez MUC, bez súborov a bez hovorov,
# to README hovorí nahlas. Žiadna nová závislosť: socket, ssl a xml
# stačia, lebo XMPP je textový XML stream a TLS robí ssl modul.
# Heslo sem patrí len z getpass alebo z premennej prostredia,
# nikdy do súboru v repozitári a nikdy do logu.

XMPP_DEFAULT_JID = "matus@xmpp.kacmar.online"
XMPP_NS_STREAM = "http://etherx.jabber.org/streams"
XMPP_NS_TLS = "urn:ietf:params:xml:ns:xmpp-tls"
XMPP_NS_SASL = "urn:ietf:params:xml:ns:xmpp-sasl"
XMPP_NS_BIND = "urn:ietf:params:xml:ns:xmpp-bind"
XMPP_NS_SESSION = "urn:ietf:params:xml:ns:xmpp-session"
XMPP_NS_MAM = "urn:xmpp:mam:2"
XMPP_NS_FORWARD = "urn:xmpp:forward:0"
XMPP_NS_DATA = "jabber:x:data"

class XmppError(Exception): pass

def xmpp_local(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag.rsplit(":", 1)[-1]

def xmpp_parse_xml(xml_text):
    """Parsuje stanzu zo streamu. Prefix stream viaže hlavička streamu,
    nie samotná stanza, preto ho sem doplníme, inak ElementTree padne
    na unbound prefix. Prosody takto posiela stream:features naživo."""
    if "stream:" in xml_text and "xmlns:stream" not in xml_text:
        xml_text = re.sub(r"^(<[^\s>]+)", r"\1 xmlns:stream='" + XMPP_NS_STREAM + "'", xml_text, count=1)
    return ET.fromstring(xml_text)


def xmpp_parse_jid(jid):
    """Rozdelí JID na (používateľ, doména, resource). Resource môže chýbať."""
    jid = (jid or "").strip()
    bare, _, resource = jid.partition("/")
    user, at, domain = bare.partition("@")
    if not at or not user or not domain or " " in bare or "." not in domain:
        raise XmppError(f"Neplatné JID: {jid!r}, čakám tvar meno@doména.")
    return user, domain.lower(), resource

def xmpp_sasl_plain(user, password):
    raw = f"\0{user}\0{password}".encode("utf-8")
    return base64.b64encode(raw).decode("ascii")

def xmpp_stream_header(domain):
    return ("<?xml version='1.0'?>"
            f"<stream:stream to={xml_quoteattr(domain)} "
            "xmlns='jabber:client' "
            f"xmlns:stream={xml_quoteattr(XMPP_NS_STREAM)} version='1.0'>")

def xmpp_build_message(to_jid, text, msg_id="pinkchat-1"):
    xmpp_parse_jid(to_jid)
    return (f"<message to={xml_quoteattr(to_jid)} type='chat' "
            f"id={xml_quoteattr(msg_id)}><body>{xml_escape(text)}</body></message>")

def xmpp_parse_message(xml_text):
    """Z jednej stanza vráti slovník, alebo None keď to nie je správa s telom."""
    try:
        root = xmpp_parse_xml(xml_text)
    except ET.ParseError:
        return None
    if xmpp_local(root.tag) != "message":
        return None
    body = None
    for child in root:
        if xmpp_local(child.tag) == "body":
            body = child.text or ""
            break
    if body is None:
        return None
    return {"from": root.get("from", ""), "to": root.get("to", ""),
            "type": root.get("type", ""), "id": root.get("id", ""), "body": body}

def xmpp_parse_mam_result(xml_text):
    """Z MAM výsledku vytiahne vnorenú správu, inak None."""
    try:
        root = xmpp_parse_xml(xml_text)
    except ET.ParseError:
        return None
    if xmpp_local(root.tag) != "message":
        return None
    for el in root.iter():
        if xmpp_local(el.tag) == "result":
            for inner in el.iter():
                if xmpp_local(inner.tag) == "forwarded":
                    for msg in inner:
                        if xmpp_local(msg.tag) == "message":
                            body = ""
                            for child in msg:
                                if xmpp_local(child.tag) == "body":
                                    body = child.text or ""
                            return {"from": msg.get("from", ""), "to": msg.get("to", ""),
                                    "type": msg.get("type", ""), "id": msg.get("id", ""),
                                    "body": body, "mam_id": el.get("id", "")}
    return None

def xmpp_extract_element(buffer):
    """Z bufferu vyberie prvý celý XML element streamu.

    Vráti (element, zvyšok) alebo (None, buffer) keď ešte nie je celý.
    Otvárací stream:stream sa vracia samostatne, lebo stream sa zatvára
    až na konci spojenia a ElementTree by ho sám nezvládlo."""
    s = buffer.lstrip()
    if not s:
        return None, ""
    if s.startswith("<?"):
        end = s.find("?>")
        if end == -1:
            return None, buffer
        return xmpp_extract_element(s[end + 2:])
    if not s.startswith("<"):
        raise XmppError("Server poslal dáta mimo XML streamu.")
    if s.startswith("</stream:stream"):
        end = s.find(">")
        if end == -1:
            return None, buffer
        return s[:end + 1], s[end + 1:]
    depth = 0
    i = 0
    while i < len(s):
        lt = s.find("<", i)
        if lt == -1:
            return None, buffer
        # nájdi koniec tagu, úvodzovky vnútri rešpektuj
        j = lt + 1
        quote = ""
        while j < len(s):
            ch = s[j]
            if quote:
                if ch == quote:
                    quote = ""
            elif ch in "'\"":
                quote = ch
            elif ch == ">":
                break
            j += 1
        if j >= len(s):
            return None, buffer
        tag = s[lt:j + 1]
        if tag.startswith("<!--"):
            end = s.find("-->", lt)
            if end == -1:
                return None, buffer
            i = end + 3
            continue
        if tag.startswith("<![CDATA["):
            end = s.find("]]>", lt)
            if end == -1:
                return None, buffer
            i = end + 3
            continue
        if tag.startswith("<?"):
            i = j + 1
            continue
        if tag.startswith("</"):
            depth -= 1
            if depth == 0:
                return s[:j + 1], s[j + 1:]
            if depth < 0:
                raise XmppError("Server poslal nesúrodý XML stream.")
        elif tag.endswith("/>"):
            if depth == 0:
                return s[:j + 1], s[j + 1:]
        else:
            if depth == 0 and tag.startswith("<stream:stream"):
                return s[:j + 1], s[j + 1:]
            depth += 1
        i = j + 1
    return None, buffer

class XmppClient:
    """Jeden XMPP stream: prihlásenie, presence, správa, počúvanie, MAM."""
    name = "XMPP (Prosody, štandardná knižnica)"
    def __init__(self, jid, password, host=None, port=5222, resource="pinkchat",
                 timeout=15, sock=None, tls_wrap=None):
        self.user, self.domain, jid_resource = xmpp_parse_jid(jid)
        self.jid = f"{self.user}@{self.domain}"
        self.password = password
        self.host = host or self.domain
        self.port = int(port)
        self.resource = resource or jid_resource or "pinkchat"
        self.timeout = timeout
        self.sock = sock
        self.tls_wrap = tls_wrap
        self.buffer = ""
        self.decoder = codecs.getincrementaldecoder("utf-8")()
        self.bound_jid = ""
        self._seq = 0

    def _send(self, text):
        self.sock.sendall(text.encode("utf-8"))

    def _read_element(self, deadline=None):
        while True:
            element, rest = xmpp_extract_element(self.buffer)
            if element is not None:
                self.buffer = rest
                return element
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("Čas na odpoveď servera vypršal.")
                self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout as e:
                raise TimeoutError("Čas na odpoveď servera vypršal.") from e
            if not chunk:
                raise XmppError("Server uzavrel spojenie.")
            self.buffer += self.decoder.decode(chunk)

    def _read_until(self, names, deadline=None):
        """Číta elementy, kým nepríde jeden z mien. Vráti (meno, xml)."""
        while True:
            xml_text = self._read_element(deadline)
            if xml_text.startswith("<stream:stream"):
                continue
            if xml_text.startswith("</stream:stream"):
                raise XmppError("Server uzavrel stream.")
            try:
                root = xmpp_parse_xml(xml_text)
            except ET.ParseError as e:
                raise XmppError(f"Server poslal nečitateľnú stanzu: {e}") from e
            name = xmpp_local(root.tag)
            if name in names:
                return name, xml_text, root
            if name == "error":
                raise XmppError("Server vrátil stream chybu: " + xml_text[:300])
            # iné stanzky počas prihlasovania preskoč, napríklad presence

    def _features(self, deadline=None):
        name, xml_text, root = self._read_until({"features"}, deadline)
        return root

    def connect(self):
        deadline = time.monotonic() + self.timeout
        if self.sock is None:
            try:
                self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            except OSError as e:
                raise XmppError(f"Nepodarilo sa spojiť s {self.host}:{self.port}: {e}") from e
        self.sock.settimeout(self.timeout)
        # 1. stream a STARTTLS, bez TLS heslo nikdy neposielame
        self._send(xmpp_stream_header(self.domain))
        feats = self._features(deadline)
        if not any(xmpp_local(c.tag) == "starttls" for c in feats):
            raise XmppError("Server neponúka STARTTLS, bez šifrovania nepokračujem.")
        self._send(f"<starttls xmlns={xml_quoteattr(XMPP_NS_TLS)}/>")
        name, _, _ = self._read_until({"proceed", "failure"}, deadline)
        if name != "proceed":
            raise XmppError("Server odmietol STARTTLS.")
        if self.tls_wrap is not None:
            self.sock = self.tls_wrap(self.sock, self.domain)
        else:
            ctx = ssl.create_default_context()
            try:
                self.sock = ctx.wrap_socket(self.sock, server_hostname=self.domain)
            except (ssl.SSLError, OSError) as e:
                raise XmppError(f"TLS zlyhalo: {e}") from e
        self.sock.settimeout(self.timeout)
        self.decoder = codecs.getincrementaldecoder("utf-8")()
        # 2. nový stream po TLS a SASL PLAIN
        self._send(xmpp_stream_header(self.domain))
        feats = self._features(deadline)
        mechanisms = []
        for c in feats:
            if xmpp_local(c.tag) == "mechanisms":
                mechanisms = [(m.text or "").strip() for m in c]
        if "PLAIN" not in mechanisms:
            raise XmppError("Server neponúka SASL PLAIN, ponúka: " + ", ".join(mechanisms))
        self._send(f"<auth xmlns={xml_quoteattr(XMPP_NS_SASL)} mechanism='PLAIN'>"
                   f"{xmpp_sasl_plain(self.user, self.password)}</auth>")
        name, xml_text, _ = self._read_until({"success", "failure"}, deadline)
        if name != "success":
            raise XmppError("Prihlásenie zlyhalo, skontroluj JID a heslo. " + xml_text[:200])
        # 3. tretí stream, bind resource a session keď ju server chce
        self._send(xmpp_stream_header(self.domain))
        feats = self._features(deadline)
        feat_names = {xmpp_local(c.tag) for c in feats}
        if "bind" not in feat_names:
            raise XmppError("Server neponúka bind, neviem sa prihlásiť ako zariadenie.")
        self._seq += 1
        self._send(f"<iq type='set' id='bind-{self._seq}'>"
                   f"<bind xmlns={xml_quoteattr(XMPP_NS_BIND)}>"
                   f"<resource>{xml_escape(self.resource)}</resource></bind></iq>")
        while True:
            name, xml_text, root = self._read_until({"iq"}, deadline)
            if root.get("id") == f"bind-{self._seq}":
                break
        if root.get("type") != "result":
            raise XmppError("Bind zlyhal: " + xml_text[:300])
        for el in root.iter():
            if xmpp_local(el.tag) == "jid" and el.text:
                self.bound_jid = el.text.strip()
        if "session" in feat_names:
            self._seq += 1
            self._send(f"<iq type='set' id='session-{self._seq}'>"
                       f"<session xmlns={xml_quoteattr(XMPP_NS_SESSION)}/></iq>")
            while True:
                name, xml_text, root = self._read_until({"iq"}, deadline)
                if root.get("id") == f"session-{self._seq}":
                    break
            if root.get("type") != "result":
                raise XmppError("Session zlyhala: " + xml_text[:300])
        # 4. presence, sme online
        self._send("<presence><show>chat</show><status>pinK.chat</status></presence>")
        return self.bound_jid or f"{self.jid}/{self.resource}"

    def send_message(self, to_jid, text):
        self._seq += 1
        msg_id = f"pinkchat-{int(time.time())}-{self._seq}"
        self._send(xmpp_build_message(to_jid, text, msg_id))
        return msg_id

    def listen(self, seconds=30, on_message=None):
        """Počúva daný čas, vráti zoznam prijatých správ s telom."""
        deadline = time.monotonic() + seconds
        got = []
        while time.monotonic() < deadline:
            try:
                xml_text = self._read_element(deadline)
            except TimeoutError:
                break
            if xml_text.startswith("<stream:stream") or xml_text.startswith("</stream:stream"):
                continue
            msg = xmpp_parse_message(xml_text)
            if msg and msg["body"]:
                got.append(msg)
                if on_message:
                    on_message(msg)
            elif "<iq " in xml_text and "type='get'" in xml_text:
                # ping a podobné otázky servera: odpovedz result, nech stream žije
                try:
                    root = xmpp_parse_xml(xml_text)
                    iq_id = root.get("id", "")
                    iq_from = root.get("from", "")
                    if iq_id:
                        to_attr = f" to={xml_quoteattr(iq_from)}" if iq_from else ""
                        self._send(f"<iq type='result'{to_attr} id={xml_quoteattr(iq_id)}/>")
                except ET.ParseError:
                    pass
        return got

    def mam_query(self, with_jid, seconds=15, limit=20):
        """Prečíta MAM archív konverzácie s daným JID, najstaršie prvé."""
        xmpp_parse_jid(with_jid)
        self._seq += 1
        qid = f"mam-{self._seq}"
        self._send(
            f"<iq type='set' id={xml_quoteattr(qid)}>"
            f"<query xmlns={xml_quoteattr(XMPP_NS_MAM)} queryid={xml_quoteattr(qid)}>"
            f"<x xmlns={xml_quoteattr(XMPP_NS_DATA)} type='submit'>"
            f"<field var='FORM_TYPE' type='hidden'><value>{XMPP_NS_MAM}</value></field>"
            f"<field var='with'><value>{xml_escape(with_jid)}</value></field>"
            f"</x><set xmlns='http://jabber.org/protocol/rsm'><max>{int(limit)}</max></set>"
            "</query></iq>")
        deadline = time.monotonic() + seconds
        out = []
        while time.monotonic() < deadline:
            try:
                xml_text = self._read_element(deadline)
            except TimeoutError:
                break
            if xml_text.startswith("<stream:stream"):
                continue
            mam = xmpp_parse_mam_result(xml_text)
            if mam:
                out.append(mam)
                continue
            try:
                root = xmpp_parse_xml(xml_text)
            except ET.ParseError:
                continue
            if xmpp_local(root.tag) == "iq" and root.get("id") == qid:
                if root.get("type") == "error":
                    raise XmppError("MAM dotaz zlyhal: " + xml_text[:300])
                break
        return out

    def close(self):
        try:
            if self.sock is not None:
                self._send("</stream:stream>")
        except Exception:
            pass
        try:
            if self.sock is not None:
                self.sock.close()
        except Exception:
            pass
        self.sock = None

def xmpp_password():
    pw = os.environ.get("PINKCHAT_XMPP_PASSWORD", "")
    if pw:
        return pw
    return getpass.getpass("Heslo k XMPP kontu (nezobrazí sa): ")

def xmpp_client_from_args(a):
    jid = getattr(a, "xmpp_jid", "") or os.environ.get("PINKCHAT_XMPP_JID", "") or XMPP_DEFAULT_JID
    return XmppClient(jid, xmpp_password(), host=getattr(a, "xmpp_host", "") or None,
                      port=getattr(a, "xmpp_port", 5222) or 5222)

def xmpp_run(a):
    """CLI vetva pre --xmpp-check, --xmpp-send, --xmpp-listen a --xmpp-mam."""
    try:
        client = xmpp_client_from_args(a)
        bound = client.connect()
        try:
            if a.xmpp_check:
                print(f"XMPP prihlásenie funguje: {bound}")
                print(f"Server {client.host}:{client.port}, STARTTLS a SASL PLAIN prešli.")
                return 0
            if a.xmpp_send:
                if not a.to:
                    print("Chýba --to JID, napríklad --to matus@xmpp.kacmar.online.")
                    return 1
                msg_id = client.send_message(a.to, a.xmpp_send)
                print(f"Správa odoslaná na {a.to}, id {msg_id}.")
                return 0
            if a.xmpp_mam:
                if not a.to:
                    print("Chýba --to JID, s kým má byť konverzácia z archívu.")
                    return 1
                rows = client.mam_query(a.to)
                if not rows:
                    print(f"MAM archív s {a.to} je zatiaľ prázdny.")
                for r in rows:
                    print(f"{r['from']} -> {r['to']}: {r['body']}")
                return 0
            if a.xmpp_listen:
                seconds = a.xmpp_timeout or 30
                print(f"Počúvam ako {bound}, {seconds} sekúnd. Koniec cez Ctrl+C.")
                def show(msg):
                    print(f"{msg['from']}: {msg['body']}", flush=True)
                got = client.listen(seconds, on_message=show)
                print(f"Prijatých správ: {len(got)}")
                return 0
        finally:
            client.close()
    except KeyboardInterrupt:
        print("Počúvanie ukončené.")
        return 0
    except (XmppError, TimeoutError) as e:
        print(f"XMPP chyba: {e}")
        return 1
    return 0

# ---------- Bluesky a Mastodon DM backendy, len štandardná knižnica ----------
# Bluesky DM ide cez chat.bsky.convo a hlavičku atproto-proxy na
# did:web:api.bsky.chat#bsky_chat. Prihlásenie je handle a app password,
# ale createSession musí ísť na vlastné PDS konta, nie na bsky.social:
# konto na cudzom PDS, napríklad W Social, tam neexistuje a správne
# heslo vráti Invalid identifier or password. PDS sa preto objaví
# z handle cez DID a DID dokument, položka #atproto_pds. App password
# sa nikam neukladá, uložia sa len tokeny relácie a adresa PDS
# s právami 600 mimo repozitára. Mastodon DM je status s viditeľnosťou direct
# a zmienkou príjemcu, zoznam ide cez conversations. Token vznikne cez
# OAuth kód, ktorý používateľ vloží skryto. Hovor ani jeden nemá,
# hovor zostáva na Jami. Šifrovanie koncové ani jeden nemá.

BSKY_DEFAULT_HANDLE = "kacmar.online"
BSKY_DEFAULT_BASE = "https://bsky.social"
BSKY_PUBLIC_BASE = "https://public.api.bsky.app"
BSKY_PLC_DIRECTORY = "https://plc.directory"
BSKY_CHAT_PROXY = "did:web:api.bsky.chat#bsky_chat"
MASTODON_DEFAULT_INSTANCE = "https://social.kacmar.online"
MASTODON_OOB = "urn:ietf:wg:oauth:2.0:oob"

class SocialError(Exception):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status

def social_session_path(name):
    base = Path(os.environ.get("PINKCHAT_HOME",
                               Path.home() / ".local/share/pinkchat"))
    return base / f"{name}-session.json"

def social_load_session(name):
    path = social_session_path(name)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

def social_save_session(name, data):
    path = social_session_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    os.chmod(path, 0o600)
    return path

def http_json(method, url, payload=None, headers=None, form=None,
              transport=None, timeout=20):
    """Jedno HTTP volanie s JSON odpoveďou. Transport je pre testy:
    funkcia (method, url, headers, body) vracia (status, dáta)."""
    hdrs = {"Accept": "application/json",
            "User-Agent": f"pinK.chat/{VERSION}"}
    hdrs.update(headers or {})
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode("utf-8")
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    elif payload is not None:
        body = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if transport is not None:
        status, data = transport(method, url, hdrs, body)
    else:
        req = urllib.request.Request(url, data=body, method=method,
                                     headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        except OSError as e:
            raise SocialError(f"Spojenie zlyhalo: {e}")
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            data = {"raw": raw.decode("utf-8", "replace")[:300]}
    if status >= 400:
        detail = ""
        if isinstance(data, dict):
            detail = data.get("message") or data.get("error") or ""
        raise SocialError(f"HTTP {status}" + (f": {detail}" if detail else ""),
                          status=status)
    return data

def strip_html(text):
    text = re.sub(r"(?i)<br\s*/?>", "\n", text or "")
    text = re.sub(r"(?i)</p>\s*<p[^>]*>", "\n\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()

def bsky_normalize_base(url):
    url = (url or "").strip().rstrip("/")
    if url and "://" not in url:
        url = "https://" + url
    return url

def bsky_pds_from_did_doc(doc):
    for svc in (doc or {}).get("service", []) or []:
        if not isinstance(svc, dict):
            continue
        if (svc.get("id", "").endswith("#atproto_pds")
                or svc.get("type") == "AtprotoPersonalDataServer"):
            endpoint = svc.get("serviceEndpoint", "")
            if isinstance(endpoint, str) and endpoint:
                return bsky_normalize_base(endpoint)
    return ""

class BlueskyClient:
    name = "Bluesky"
    def __init__(self, handle="", app_password="", session=None,
                 base="", pds="", transport=None):
        self.handle = (handle or BSKY_DEFAULT_HANDLE).lstrip("@")
        self.app_password = app_password
        self.session = dict(session or {})
        # base je starý názov pre ručne zadané PDS. Bez neho sa PDS
        # objaví z handle, lebo predvolené bsky.social platí len
        # pre kontá, ktoré na ňom naozaj bývajú.
        self._pds_explicit = bool(pds or base)
        self.base = bsky_normalize_base(
            pds or base or self.session.get("pds", ""))
        self.transport = transport

    def _headers(self, chat=False, token=""):
        hdrs = {}
        jwt = token or self.session.get("accessJwt", "")
        if jwt:
            hdrs["Authorization"] = f"Bearer {jwt}"
        if chat:
            hdrs["atproto-proxy"] = BSKY_CHAT_PROXY
        return hdrs

    def _call(self, method, nsid, payload=None, params=None, chat=False,
              token=""):
        url = f"{self.base}/xrpc/{nsid}"
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)
        return http_json(method, url, payload=payload,
                         headers=self._headers(chat=chat, token=token),
                         transport=self.transport)

    def _resolve_own_did(self):
        did = self.session.get("did", "")
        if did:
            return did
        if self.handle.startswith("did:"):
            return self.handle
        try:
            data = http_json(
                "GET",
                f"{BSKY_PUBLIC_BASE}/xrpc/"
                "com.atproto.identity.resolveHandle?"
                + urllib.parse.urlencode({"handle": self.handle}),
                transport=self.transport)
            if data.get("did"):
                return data["did"]
        except SocialError:
            pass
        # Záloha pre handle, ktoré verejné API ešte nepozná:
        # https://handle/.well-known/atproto-did vracia holé DID.
        try:
            data = http_json(
                "GET", f"https://{self.handle}/.well-known/atproto-did",
                transport=self.transport)
            did = (data.get("did") or data.get("raw") or "").strip()
            if did.startswith("did:"):
                return did
        except SocialError:
            pass
        raise SocialError(
            f"Handle @{self.handle} sa nepodarilo rozlíšiť na DID, "
            "takže neviem nájsť jeho PDS. Skontroluj handle, alebo "
            "zadaj PDS ručne cez --bsky-pds.")

    def _did_document(self, did):
        if did.startswith("did:plc:"):
            url = f"{BSKY_PLC_DIRECTORY}/{did}"
        elif did.startswith("did:web:"):
            rest = urllib.parse.unquote(did[len("did:web:"):])
            parts = rest.split(":")
            host = parts[0]
            if len(parts) == 1:
                url = f"https://{host}/.well-known/did.json"
            else:
                url = f"https://{host}/" + "/".join(parts[1:]) + "/did.json"
        else:
            raise SocialError(f"Nepoznám DID metódu pre {did}.")
        return http_json("GET", url, transport=self.transport)

    def discover_pds(self):
        """Nájde PDS konta z handle. Bez toho createSession na
        bsky.social pre cudzie PDS vždy zlyhá, aj so správnym heslom."""
        if self.base:
            return self.base
        did = self._resolve_own_did()
        try:
            doc = self._did_document(did)
        except SocialError as e:
            raise SocialError(
                f"DID dokument pre @{self.handle} sa nepodarilo "
                f"načítať: {e}. PDS vieš zadať ručne cez --bsky-pds.")
        pds = bsky_pds_from_did_doc(doc)
        if not pds:
            raise SocialError(
                f"V DID dokumente @{self.handle} chýba #atproto_pds, "
                "PDS vieš zadať ručne cez --bsky-pds.")
        self.base = pds
        self.session["did"] = did
        self.session["pds"] = pds
        return pds

    def login(self):
        if self.session.get("accessJwt"):
            self.discover_pds()
            try:
                me = self._call("GET", "com.atproto.server.getSession")
                self.handle = me.get("handle", self.handle)
                return me
            except SocialError as e:
                if e.status != 401 or not self.session.get("refreshJwt"):
                    if not self.app_password:
                        raise
                else:
                    try:
                        return self.refresh()
                    except SocialError:
                        if not self.app_password:
                            raise
        if not self.app_password:
            raise SocialError(
                "Chýba app password. Spusti pinkchat --bsky-setup, "
                "app password vytvoríš v Bluesky v Nastavenia, "
                "Súkromie a bezpečnosť, App passwords.")
        self.discover_pds()
        data = self._call("POST", "com.atproto.server.createSession",
                          payload={"identifier": self.handle,
                                   "password": self.app_password})
        self.session = {k: data.get(k, "") for k in
                        ("accessJwt", "refreshJwt", "handle", "did")}
        self.session["pds"] = self.base
        self.handle = data.get("handle", self.handle)
        return data

    def refresh(self):
        self.discover_pds()
        data = self._call("POST", "com.atproto.server.refreshSession",
                          token=self.session.get("refreshJwt", ""))
        self.session.update({k: data.get(k, self.session.get(k, ""))
                             for k in ("accessJwt", "refreshJwt",
                                       "handle", "did")})
        self.session["pds"] = self.base
        self.handle = data.get("handle", self.handle)
        return data

    def resolve_did(self, who):
        who = (who or "").strip().lstrip("@")
        if who.startswith("did:"):
            return who
        # Cudzie handle rozlíši verejné API, vlastné PDS ich
        # nemusí poznať.
        data = http_json(
            "GET",
            f"{BSKY_PUBLIC_BASE}/xrpc/com.atproto.identity.resolveHandle?"
            + urllib.parse.urlencode({"handle": who}),
            transport=self.transport)
        did = data.get("did", "")
        if not did:
            raise SocialError(f"Handle {who} sa nepodarilo nájsť.")
        return did

    def list_convos(self, limit=20):
        data = self._call("GET", "chat.bsky.convo.listConvos",
                          params={"limit": limit}, chat=True)
        return data.get("convos", [])

    def convo_for(self, who):
        did = self.resolve_did(who)
        # Bluesky DM so sebou samým neexistuje, server vráti
        # HTTP 400 Convos may only contain two members. Overené
        # naživo 2026-12-27, preto to povieme rovno a po slovensky.
        if did and did == self.session.get("did", ""):
            raise SocialError(
                "Bluesky DM so sebou samým nejde, konverzácia musí "
                "mať dvoch rôznych členov. Na test treba druhé "
                "konto alebo handle niekoho, komu testovacia "
                "správa môže prísť.")
        data = self._call("GET", "chat.bsky.convo.getConvoForMembers",
                          params={"members": [did]}, chat=True)
        convo = data.get("convo", {})
        if not convo.get("id"):
            raise SocialError(f"Konverzáciu s {who} sa nepodarilo otvoriť. "
                              "Príjemca možno DM od cudzích neprijíma.")
        return convo

    def send_message(self, who, text):
        convo = self.convo_for(who)
        data = self._call("POST", "chat.bsky.convo.sendMessage",
                          payload={"convoId": convo["id"],
                                   "message": {"text": text}},
                          chat=True)
        return data

    def history(self, who, limit=30):
        convo = self.convo_for(who)
        data = self._call("GET", "chat.bsky.convo.getMessages",
                          params={"convoId": convo["id"], "limit": limit},
                          chat=True)
        rows = [m for m in data.get("messages", [])
                if m.get("$type", "").endswith("messageView")]
        return list(reversed(rows))

def bsky_convo_title(convo, my_did=""):
    names = []
    for m in convo.get("members", []):
        if my_did and m.get("did") == my_did:
            continue
        names.append(m.get("displayName") or m.get("handle") or m.get("did", ""))
    last = (convo.get("lastMessage") or {}).get("text", "")
    unread = convo.get("unreadCount", 0)
    return ", ".join(names) or "(bez mena)", last, unread

class MastodonClient:
    name = "Mastodon"
    def __init__(self, instance="", token="", transport=None):
        inst = (instance or MASTODON_DEFAULT_INSTANCE).strip().rstrip("/")
        if inst and "://" not in inst:
            inst = "https://" + inst
        self.instance = inst
        self.token = token
        self.transport = transport

    def _call(self, method, path, payload=None, params=None, form=None,
              auth=True):
        url = self.instance + path
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)
        hdrs = {}
        if auth:
            if not self.token:
                raise SocialError(
                    "Chýba Mastodon token. Spusti "
                    "pinkchat --mastodon-setup a vlož OAuth kód skryto.")
            hdrs["Authorization"] = f"Bearer {self.token}"
        return http_json(method, url, payload=payload, form=form,
                         headers=hdrs, transport=self.transport)

    def verify(self):
        return self._call("GET", "/api/v1/accounts/verify_credentials")

    def list_conversations(self, limit=20):
        return self._call("GET", "/api/v1/conversations",
                          params={"limit": limit})

    def search_account(self, who):
        acct = (who or "").strip().lstrip("@")
        if not acct:
            raise SocialError("Chýba príjemca, napríklad --to matus@kacmar.online.")
        # Lookup nájde aj lokálne konto zadané s doménou konta,
        # napríklad matus@kacmar.online na social.kacmar.online,
        # kde search s doménou vracia prázdno. Overené naživo
        # na GoToSocial 2026-12-27.
        try:
            row = self._call("GET", "/api/v1/accounts/lookup",
                             params={"acct": acct})
            if isinstance(row, dict) and row.get("id"):
                return row
        except SocialError:
            pass
        rows = self._call("GET", "/api/v1/accounts/search",
                          params={"q": acct, "limit": 5, "resolve": "true"})
        for row in rows or []:
            if (row.get("acct", "").lower() == acct.lower()
                    or row.get("username", "").lower() == acct.lower()):
                return row
        if rows:
            return rows[0]
        raise SocialError(f"Konto {acct} sa na {self.instance} nenašlo.")

    def send_message(self, who, text):
        account = self.search_account(who)
        acct = account.get("acct", who.lstrip("@"))
        body = text if f"@{acct}" in text else f"@{acct} {text}"
        payload = {"status": body, "visibility": "direct"}
        # Odpoveď naviaž na poslednú správu konverzácie, inak
        # história cez context ukáže len poslednú správu.
        # Zistené naživo 2026-12-27 pri DM teste s Matúšom.
        try:
            for convo in self.list_conversations(limit=40) or []:
                ids = [a.get("id") for a in convo.get("accounts", [])]
                if account.get("id") in ids and convo.get("last_status"):
                    payload["in_reply_to_id"] = convo["last_status"]["id"]
                    break
        except SocialError:
            pass
        return self._call("POST", "/api/v1/statuses", payload=payload)

    def history(self, who, limit=30):
        account = self.search_account(who)
        convos = self.list_conversations(limit=40)
        last = None
        for convo in convos or []:
            ids = [a.get("id") for a in convo.get("accounts", [])]
            if account.get("id") in ids and convo.get("last_status"):
                last = convo["last_status"]
                break
        if not last:
            return []
        ctx = self._call("GET", f"/api/v1/statuses/{last['id']}/context")
        rows = (ctx.get("ancestors", []) + [last]
                + ctx.get("descendants", []))
        rows.sort(key=lambda s: s.get("created_at", ""))
        return rows[-limit:]

    def register_app(self):
        return self._call("POST", "/api/v1/apps", auth=False, form={
            "client_name": "pinK.chat",
            "redirect_uris": MASTODON_OOB,
            "scopes": "read write",
            "website": "https://kacmar.online/pinkvin"})

    def authorize_url(self, client_id):
        q = urllib.parse.urlencode({
            "client_id": client_id, "redirect_uri": MASTODON_OOB,
            "response_type": "code", "scope": "read write"})
        return f"{self.instance}/oauth/authorize?{q}"

    def exchange_code(self, client_id, client_secret, code):
        data = self._call("POST", "/oauth/token", auth=False, form={
            "grant_type": "authorization_code", "code": code,
            "client_id": client_id, "client_secret": client_secret,
            "redirect_uri": MASTODON_OOB, "scope": "read write"})
        self.token = data.get("access_token", "")
        if not self.token:
            raise SocialError("Server nevrátil access token.")
        return data

def mastodon_status_row(status):
    acct = (status.get("account") or {}).get("acct", "")
    return acct, strip_html(status.get("content", ""))

def bsky_client_from_args(a):
    handle = (getattr(a, "bsky_handle", "")
              or os.environ.get("PINKCHAT_BSKY_HANDLE", "")
              or BSKY_DEFAULT_HANDLE)
    session = social_load_session("bsky")
    password = os.environ.get("PINKCHAT_BSKY_APP_PASSWORD", "")
    pds = (getattr(a, "bsky_pds", "")
           or os.environ.get("PINKCHAT_BSKY_PDS", ""))
    return BlueskyClient(handle, app_password=password, session=session,
                         pds=pds)

def mastodon_client_from_args(a):
    session = social_load_session("mastodon")
    instance = (getattr(a, "mastodon_instance", "")
                or os.environ.get("PINKCHAT_MASTODON_INSTANCE", "")
                or session.get("instance", "")
                or MASTODON_DEFAULT_INSTANCE)
    token = (os.environ.get("PINKCHAT_MASTODON_TOKEN", "")
             or session.get("access_token", ""))
    return MastodonClient(instance, token=token)

def bsky_run(a):
    try:
        client = bsky_client_from_args(a)
        if a.bsky_setup:
            handle = input(f"Bluesky handle [{client.handle}]: ").strip()
            if handle:
                client.handle = handle.lstrip("@")
            client.session = {}
            if not client._pds_explicit:
                client.base = ""
            print(f"PDS pre @{client.handle}: {client.discover_pds()}")
            print("App password vytvoríš v Bluesky: Nastavenia, "
                  "Súkromie a bezpečnosť, App passwords, Add App Password.")
            print("Pri vytváraní zapni prístup k priamym správam, "
                  "bez neho DM vrátia Bad token scope.")
            print("Hlavné heslo sem nepatrí a app password sa nikam neukladá.")
            client.app_password = getpass.getpass(
                "App password (nezobrazí sa): ")
        me = client.login()
        path = social_save_session("bsky", client.session)
        if a.bsky_setup or a.bsky_check:
            print(f"Bluesky prihlásenie funguje: @{client.handle} "
                  f"cez PDS {client.base}")
            print(f"Relácia uložená v {path} s právami 600.")
            return 0
        if a.bsky_list:
            convos = client.list_convos()
            if not convos:
                print("Žiadne Bluesky DM konverzácie.")
            for convo in convos:
                title, last, unread = bsky_convo_title(
                    convo, client.session.get("did", ""))
                mark = f" [{unread} neprečítané]" if unread else ""
                print(f"{title}{mark}: {last}")
            return 0
        if a.bsky_send:
            if not a.to:
                print("Chýba --to handle, napríklad --to kacmar.online.")
                return 1
            msg = client.send_message(a.to, a.bsky_send)
            print(f"Bluesky DM odoslaná na @{a.to.lstrip('@')}, "
                  f"id {msg.get('id', '')}.")
            return 0
        if a.bsky_history:
            if not a.to:
                print("Chýba --to handle.")
                return 1
            rows = client.history(a.to)
            if not rows:
                print(f"História s @{a.to.lstrip('@')} je zatiaľ prázdna.")
            my_did = client.session.get("did", "")
            for m in rows:
                who = "ja" if (m.get("sender") or {}).get("did") == my_did \
                    else a.to.lstrip("@")
                print(f"{who}: {m.get('text', '')}")
            return 0
    except (SocialError, TimeoutError) as e:
        print(f"Bluesky chyba: {e}")
        return 1
    return 0

def mastodon_run(a):
    try:
        client = mastodon_client_from_args(a)
        if a.mastodon_setup:
            inst = input(f"Mastodon inštancia [{client.instance}]: ").strip()
            if inst:
                client = MastodonClient(inst, transport=client.transport)
            app = client.register_app()
            print("Otvor túto adresu v prehliadači, prihlás sa a povoľ "
                  "pinK.chat:")
            print(client.authorize_url(app.get("client_id", "")))
            print("Stránka ukáže kód. Vlož ho sem, nezobrazí sa "
                  "a nikam sa neukladá.")
            code = getpass.getpass("OAuth kód (nezobrazí sa): ").strip()
            client.exchange_code(app.get("client_id", ""),
                                 app.get("client_secret", ""), code)
            path = social_save_session("mastodon", {
                "instance": client.instance,
                "access_token": client.token})
            me = client.verify()
            print(f"Mastodon prihlásenie funguje: "
                  f"@{me.get('acct', '')} na {client.instance}")
            print(f"Token uložený v {path} s právami 600.")
            return 0
        me = client.verify()
        if a.mastodon_check:
            print(f"Mastodon prihlásenie funguje: @{me.get('acct', '')} "
                  f"na {client.instance}")
            return 0
        if a.mastodon_list:
            convos = client.list_conversations()
            if not convos:
                print("Žiadne Mastodon DM konverzácie.")
            for convo in convos or []:
                names = ", ".join("@" + x.get("acct", "")
                                   for x in convo.get("accounts", []))
                acct, text = mastodon_status_row(
                    convo.get("last_status") or {})
                unread = " [neprečítané]" if convo.get("unread") else ""
                print(f"{names}{unread}: {text}")
            return 0
        if a.mastodon_send:
            if not a.to:
                print("Chýba --to konto, napríklad --to matus@kacmar.online.")
                return 1
            status = client.send_message(a.to, a.mastodon_send)
            print(f"Mastodon DM odoslaná na @{a.to.lstrip('@')}, "
                  f"id {status.get('id', '')}.")
            return 0
        if a.mastodon_history:
            if not a.to:
                print("Chýba --to konto.")
                return 1
            rows = client.history(a.to)
            if not rows:
                print(f"História s @{a.to.lstrip('@')} je zatiaľ prázdna.")
            for status in rows:
                acct, text = mastodon_status_row(status)
                print(f"@{acct}: {text}")
            return 0
    except (SocialError, TimeoutError) as e:
        print(f"Mastodon chyba: {e}")
        return 1
    return 0


# ---------- SimpleX backend, websocket API simplex-chat ----------
# SimpleX nemá kontá ani identifikátory, identita je profil
# v lokálnej databáze simplex-chat. pinK.chat preto neimplementuje
# protokol, ale hovorí s lokálnym simplex-chat procesom cez jeho
# websocket API na 127.0.0.1:5225, príkazy sú tie isté ako
# v termináli simplex-chat. Websocket klient je tu ručne len
# zo štandardnej knižnice, lebo Python websocket klienta nemá.
# API nemá autentifikáciu, preto smie počúvať len na localhoste.
# Prepojenie: jednorazová pozvánka cez /c sa spojí automaticky,
# dlhodobá adresa cez /ad čaká na prijatie žiadosti cez /ac.
# Hovor cez toto API neriešime, hovor zostáva na Jami.

SIMPLEX_DEFAULT_HOST = "127.0.0.1"
SIMPLEX_DEFAULT_PORT = 5225

class SimplexError(Exception): pass

def simplex_ws_frame(text, mask=None):
    """Jeden maskovaný textový websocket rámec od klienta."""
    data = text.encode("utf-8")
    mask = mask or os.urandom(4)
    head = bytearray([0x81])
    if len(data) < 126:
        head.append(0x80 | len(data))
    elif len(data) < 65536:
        head.append(0x80 | 126)
        head += struct.pack(">H", len(data))
    else:
        head.append(0x80 | 127)
        head += struct.pack(">Q", len(data))
    return bytes(head) + mask + bytes(
        b ^ mask[i % 4] for i, b in enumerate(data))

def simplex_extract_link(resp):
    """Krátky odkaz z odpovede, pozvánka aj adresa ho majú rovnako."""
    found = []
    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "connShortLink" and isinstance(item, str):
                    found.append(item)
                else:
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
    walk(resp or {})
    return found[0] if found else ""

def simplex_contact_rows(resp):
    rows = []
    for contact in (resp or {}).get("contacts", []) or []:
        profile = contact.get("profile") or {}
        name = (contact.get("localDisplayName")
                or profile.get("displayName") or "?")
        rows.append((name, contact.get("contactId", "")))
    return rows

def simplex_event_text(message):
    """Krátky ľudský riadok z udalosti, inak typ udalosti."""
    resp = (message or {}).get("resp") or {}
    kind = resp.get("type", "?")
    if kind == "newChatItems":
        rows = []
        for item in resp.get("chatItems", []) or []:
            chat = item.get("chatInfo") or {}
            contact = chat.get("contact") or {}
            profile = contact.get("profile") or {}
            name = (contact.get("localDisplayName")
                    or profile.get("displayName") or "?")
            content = ((item.get("chatItem") or {}).get("content") or {})
            msg = content.get("msgContent") or {}
            rows.append(f"{name}: {msg.get('text', '')}")
        return rows or [kind]
    if kind in ("contactConnected", "receivedContactRequest",
                "contactRequestAccepted"):
        contact = resp.get("contact") or {}
        profile = contact.get("profile") or {}
        name = (contact.get("localDisplayName")
                or profile.get("displayName") or "?")
        return [f"{kind}: {name}"]
    return [kind]

class SimplexClient:
    name = "SimpleX"
    def __init__(self, host="", port=0, transport=None):
        self.host = host or os.environ.get(
            "PINKCHAT_SIMPLEX_HOST", SIMPLEX_DEFAULT_HOST)
        self.port = int(port or os.environ.get(
            "PINKCHAT_SIMPLEX_PORT", SIMPLEX_DEFAULT_PORT))
        self.transport = transport
        self._sock = None
        self._rest = b""
        self._corr = 0
        self._events = []

    def _connect(self):
        if self._sock is not None:
            return
        try:
            sock = socket.create_connection((self.host, self.port),
                                            timeout=15)
        except OSError as e:
            raise SimplexError(
                f"simplex-chat na {self.host}:{self.port} neodpovedá: {e}. "
                "Najprv ho spusti, napríklad v kontajneri "
                "pinkchat-simplex na optiplexe.")
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        sock.sendall((
            "GET / HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n").encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                raise SimplexError("simplex-chat uzavrelo spojenie "
                                   "pri websocket handshaku.")
            buf += chunk
        head, self._rest = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            sock.close()
            raise SimplexError("simplex-chat odmietlo websocket: "
                               + head.split(b"\r\n", 1)[0].decode(
                                   "utf-8", "replace"))
        self._sock = sock

    def _recv_exact(self, count):
        while len(self._rest) < count:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise SimplexError("simplex-chat uzavrelo spojenie.")
            self._rest += chunk
        out, self._rest = self._rest[:count], self._rest[count:]
        return out

    def _recv_message(self, timeout=None):
        self._connect()
        self._sock.settimeout(timeout)
        payload = b""
        while True:
            head = self._recv_exact(2)
            fin, opcode = head[0] & 0x80, head[0] & 0x0F
            length = head[1] & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._recv_exact(8))[0]
            data = self._recv_exact(length) if length else b""
            if opcode in (9, 10):
                continue
            if opcode == 8:
                raise SimplexError("simplex-chat uzavrelo websocket.")
            payload += data
            if fin:
                return json.loads(payload.decode("utf-8"))

    def command(self, cmd, timeout=30):
        """Príkaz simplex-chat, udalosti bez corrId odloží bokom."""
        if self.transport is not None:
            return self.transport(cmd)
        self._connect()
        self._corr += 1
        corr = str(self._corr)
        self._sock.sendall(simplex_ws_frame(
            json.dumps({"corrId": corr, "cmd": cmd})))
        deadline = time.time() + timeout
        while True:
            left = deadline - time.time()
            if left <= 0:
                raise SimplexError(f"simplex-chat neodpovedalo na {cmd}.")
            try:
                message = self._recv_message(timeout=left)
            except (OSError, ValueError) as e:
                raise SimplexError(f"SimpleX spojenie zlyhalo: {e}")
            if str(message.get("corrId", "")) == corr:
                resp = message.get("resp") or {}
                if resp.get("type") == "chatCmdError":
                    raise SimplexError("simplex-chat vrátilo chybu: "
                                       + json.dumps(resp)[:300])
                return resp
            self._events.append(message)

    def poll_event(self, timeout=0.2):
        if self._events:
            return self._events.pop(0)
        if self.transport is not None:
            return None
        self._connect()
        try:
            return self._recv_message(timeout=timeout)
        except (TimeoutError, socket.timeout):
            return None
        except (OSError, ValueError) as e:
            raise SimplexError(f"SimpleX spojenie zlyhalo: {e}")

    def contact_id(self, target):
        resp = self.contacts()
        rows = []
        def walk(value):
            if isinstance(value, dict):
                if "contactId" in value and "profile" in value:
                    rows.append(value)
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
        walk(resp)
        wanted = str(target).strip().lstrip("@").lower()
        for row in rows:
            profile = row.get("profile") or {}
            names = [str(profile.get("displayName", "")),
                     str(row.get("localAlias", ""))]
            if wanted in [name.lower() for name in names if name]:
                return int(row["contactId"])
        if wanted.isdigit():
            return int(wanted)
        raise SimplexError(f"Kontakt {target} v SimpleX nemám.")

    def call_invite(self, contact_id):
        call_type = {"media": "audio",
                     "capabilities": {"encryption": False}}
        return self.command(
            f"/_call invite @{contact_id} {json.dumps(call_type)}")

    def call_offer(self, contact_id, session):
        payload = {"callType": {"media": "audio",
                                "capabilities": {"encryption": False}},
                   "rtcSession": session}
        return self.command(
            f"/_call offer @{contact_id} {json.dumps(payload)}")

    def call_answer(self, contact_id, session):
        return self.command(
            f"/_call answer @{contact_id} {json.dumps(session)}")

    def call_extra(self, contact_id, candidates):
        payload = {"rtcIceCandidates": lz_compress_base64(
            json.dumps(candidates))}
        return self.command(
            f"/_call extra @{contact_id} {json.dumps(payload)}")

    def call_reject(self, contact_id):
        return self.command(f"/_call reject @{contact_id}")

    def call_end(self, contact_id):
        return self.command(f"/_call end @{contact_id}")

    def call_status(self, contact_id, status):
        return self.command(f"/_call status @{contact_id} {status}")

    def user(self):
        return self.command("/user")

    def contacts(self):
        return self.command("/contacts")

    def address(self):
        resp = self.command("/sa")
        link = simplex_extract_link(resp)
        if not link:
            raise SimplexError("Adresa zatiaľ neexistuje, vytvor ju "
                               "príkazom /ad v simplex-chat.")
        return link

    def invite(self):
        resp = self.command("/c")
        link = simplex_extract_link(resp)
        if not link:
            raise SimplexError("Pozvánka sa nevytvorila: "
                               + json.dumps(resp)[:300])
        return link

    def connect(self, link):
        link = (link or "").strip()
        if not link:
            raise SimplexError("Chýba odkaz na prepojenie.")
        return self.command(f"/c {link}", timeout=60)

    def accept(self, name):
        return self.command(f"/ac {name}", timeout=60)

    def send_message(self, name, text):
        name = (name or "").strip().lstrip("@")
        if not name or not text:
            raise SimplexError("Chýba meno kontaktu alebo text správy.")
        return self.command(f"@{name} {text}", timeout=60)

    def listen(self, seconds=60):
        """Udalosti počas počúvania, ako ľudské riadky."""
        if self.transport is not None:
            return self.transport(f"/listen {seconds}")
        self._connect()
        rows = []
        deadline = time.time() + seconds
        while True:
            left = deadline - time.time()
            if left <= 0:
                return rows
            try:
                message = self._recv_message(timeout=left)
            except (OSError, ValueError):
                return rows
            rows.extend(simplex_event_text(message))

def simplex_run(a):
    client = SimplexClient(host=getattr(a, "simplex_host", ""),
                           port=getattr(a, "simplex_port", 0))
    try:
        if a.simplex_check:
            resp = client.user()
            user = resp.get("user") or {}
            profile = user.get("profile") or {}
            print("SimpleX funguje: profil "
                  + (profile.get("displayName")
                     or user.get("localDisplayName") or "?")
                  + f" cez {client.host}:{client.port}")
            return 0
        if a.simplex_address:
            print(client.address())
            return 0
        if a.simplex_invite:
            print(client.invite())
            print("Jednorazová pozvánka. Druhá strana v SimpleX "
                  "vyberie Connect via link or QR code a odkaz vloží.")
            return 0
        if a.simplex_connect:
            client.connect(a.simplex_connect)
            print("Prepojenie odoslané, spojenie sa dokončí, "
                  "keď budú obe strany online.")
            return 0
        if a.simplex_accept:
            client.accept(a.simplex_accept)
            print(f"Žiadosť kontaktu {a.simplex_accept} prijatá.")
            return 0
        if a.simplex_list:
            rows = simplex_contact_rows(client.contacts())
            if not rows:
                print("Žiadne SimpleX kontakty.")
            for name, contact_id in rows:
                print(f"{name}  id {contact_id}")
            return 0
        if a.simplex_send:
            if not a.to:
                print("Chýba --to MENO kontaktu.")
                return 1
            client.send_message(a.to, a.simplex_send)
            print(f"SimpleX správa odoslaná na {a.to}.")
            return 0
        if a.simplex_listen:
            seconds = a.simplex_timeout or 60
            print(f"Počúvam SimpleX {seconds} sekúnd.")
            for row in client.listen(seconds):
                print(row)
            return 0
    except SimplexError as e:
        print(f"SimpleX chyba: {e}")
        return 1
    return 0


# ---------- Delta Chat backend, deltachat-rpc-server ----------
# Delta Chat beží nad chatmail relayom a správy sú šifrované
# Autocryptom. pinK.chat protokol neimplementuje, hovorí
# s lokálnym deltachat-rpc-server procesom cez JSON-RPC na
# stdin a stdout. Konto vznikne bez telefónneho čísla
# a bez hesla od používateľa cez dcaccount QR relayu,
# predvolene nine.testrun.org. Prepojenie s druhou stranou
# je SecureJoin pozvánka, odkaz https://i.delta.chat/#...
# alebo QR kód z neho, druhá strana ho otvorí v Delta Chat
# appke. Hovor má Delta Chat signalizáciu v RPC, zvuk robí
# voliteľný pinkchat-webrtc pomocník, len zvuk bez videa.
# Údaje konta drží rpc server v DC_ACCOUNTS_PATH, strata
# adresára znamená stratu identity aj histórie.

DELTA_DEFAULT_RELAY = "nine.testrun.org"

class DeltaError(Exception): pass

def delta_chat_rows(chats):
    rows = []
    for chat in chats or []:
        if isinstance(chat, dict):
            rows.append((chat.get("id", ""), chat.get("name") or "?"))
    return rows

def delta_event_text(event):
    """Krátky ľudský riadok z udalosti rpc servera."""
    kind = (event or {}).get("kind") or {}
    if isinstance(kind, dict):
        name = kind.get("type", "?")
        if name == "IncomingMsg":
            return f"IncomingMsg chat {kind.get('chat_id')} správa {kind.get('msg_id')}"
        if name in ("SecurejoinInviterProgress", "SecurejoinJoinerProgress"):
            return f"{name} {kind.get('progress', '')}"
        if name in ("IncomingCall", "OutgoingCallAccepted",
                    "IncomingCallAccepted", "CallEnded"):
            return (f"{name} chat {kind.get('chat_id')} "
                    f"hovor {kind.get('msg_id')}")
        return name
    return str(kind)

class DeltaClient:
    name = "Delta Chat"
    def __init__(self, rpc_path="", accounts_dir="", transport=None):
        self.rpc_path = (rpc_path or os.environ.get(
            "PINKCHAT_DELTA_RPC", "deltachat-rpc-server"))
        self.accounts_dir = (accounts_dir or os.environ.get(
            "PINKCHAT_DELTA_ACCOUNTS",
            str(Path.home() / ".local/share/pinkchat/delta-accounts")))
        self.transport = transport
        self._proc = None
        self._id = 0
        self._accid = None
        self._pending = {}
        self._pending_lock = None
        self._events = None
        self._event_thread = None

    def _start(self):
        if self._proc is not None:
            return
        env = dict(os.environ, DC_ACCOUNTS_PATH=self.accounts_dir)
        try:
            self._proc = subprocess.Popen(
                [self.rpc_path], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, env=env)
        except OSError as e:
            raise DeltaError(
                f"deltachat-rpc-server sa nespustil: {e}. "
                "Nainštaluj ho, napríklad pip install "
                "deltachat-rpc-server, alebo nastav "
                "PINKCHAT_DELTA_RPC.")
        import queue, threading
        self._pending_lock = threading.Lock()
        self._events = queue.Queue()
        def reader():
            while True:
                line = self._proc.stdout.readline()
                if not line:
                    with self._pending_lock:
                        pending = list(self._pending.values())
                        self._pending.clear()
                    for waiter in pending:
                        waiter.put({"error": {
                            "message": "deltachat-rpc-server skončil"}})
                    return
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                with self._pending_lock:
                    waiter = self._pending.pop(data.get("id"), None)
                if waiter is not None:
                    waiter.put(data)
        threading.Thread(target=reader, daemon=True).start()

    def close(self):
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=5)
            except Exception:
                pass
            self._proc = None

    def call(self, method, *params):
        if self.transport is not None:
            return self.transport(method, list(params))
        self._start()
        import queue
        waiter = queue.Queue()
        with self._pending_lock:
            self._id += 1
            request_id = self._id
            self._pending[request_id] = waiter
            self._proc.stdin.write(json.dumps(
                {"jsonrpc": "2.0", "id": request_id, "method": method,
                 "params": list(params)}) + "\n")
            self._proc.stdin.flush()
        data = waiter.get()
        if data.get("error"):
            raise DeltaError("Delta Chat chyba: "
                             + json.dumps(data["error"])[:300])
        return data.get("result")

    def start_event_pump(self):
        """Udalosti do fronty, RPC volania môžu bežať popri nich."""
        accid = self.account_id()
        self.call("start_io", accid)
        if self.transport is not None:
            return self._events
        if self._event_thread is not None:
            return self._events
        import threading
        def pump():
            while True:
                try:
                    event = self.call("get_next_event")
                except Exception:
                    return
                if event:
                    self._events.put(event)
        self._event_thread = threading.Thread(target=pump, daemon=True)
        self._event_thread.start()
        return self._events

    def poll_event(self, timeout=0.2):
        import queue
        events = self.start_event_pump()
        if events is None:
            return None
        try:
            return events.get(timeout=timeout)
        except queue.Empty:
            return None

    def account_id(self, create=False):
        if self._accid is None:
            ids = self.call("get_all_account_ids") or []
            if ids:
                self._accid = ids[0]
            elif create:
                self._accid = self.call("add_account")
            else:
                raise DeltaError("Delta Chat konto zatiaľ nie je, "
                                 "vytvor ho cez --delta-setup.")
        return self._accid

    def setup(self, relay=""):
        accid = self.account_id(create=True)
        if not self.call("is_configured", accid):
            self.call("set_config", accid, "displayname", "pinK.chat")
            self.call("add_transport_from_qr", accid,
                      "dcaccount:" + (relay or DELTA_DEFAULT_RELAY))
        self.call("start_io", accid)
        return accid

    def check(self):
        accid = self.account_id()
        configured = bool(self.call("is_configured", accid))
        self.call("start_io", accid)
        return {"configured": configured,
                "name": self.call("get_config", accid, "displayname"),
                "addr": self.call("get_config", accid, "addr")}

    def invite(self):
        accid = self.account_id()
        self.call("start_io", accid)
        link = self.call("get_chat_securejoin_qr_code", accid, None)
        if not link:
            raise DeltaError("Pozvánka sa nevytvorila, konto "
                             "asi nie je nastavené, skús --delta-setup.")
        return link

    def chats(self):
        accid = self.account_id()
        self.call("start_io", accid)
        entries = self.call("get_chatlist_entries", accid,
                            None, None, None) or []
        rows = []
        for chat_id in entries:
            try:
                info = self.call("get_basic_chat_info", accid, chat_id)
            except DeltaError:
                info = {"id": chat_id, "name": "?"}
            rows.append(info)
        return rows

    def resolve_chat(self, target):
        target = str(target or "").strip()
        if target.isdigit():
            return int(target)
        for chat_id, name in delta_chat_rows(self.chats()):
            if name.lower() == target.lower():
                return chat_id
        raise DeltaError(f"Chat {target} nepoznám, pozri --delta-list.")

    def send_message(self, target, text):
        if not target or not text:
            raise DeltaError("Chýba chat alebo text správy.")
        accid = self.account_id()
        self.call("start_io", accid)
        chat_id = self.resolve_chat(target)
        return self.call("send_msg", accid, chat_id, {"text": text})

    def history(self, target):
        accid = self.account_id()
        self.call("start_io", accid)
        chat_id = self.resolve_chat(target)
        ids = self.call("get_message_ids", accid, chat_id,
                        False, False) or []
        if not ids:
            return []
        messages = self.call("get_messages", accid, ids) or {}
        rows = []
        for msg_id in ids:
            msg = messages.get(str(msg_id)) or {}
            if msg.get("text"):
                sender = msg.get("sender") or {}
                own = msg.get("is_outgoing") or (
                    isinstance(sender, dict) and sender.get("id") == 1)
                who = "ja" if own else "oni"
                rows.append(f"{who}: {msg['text']}")
        return rows

    def ice_servers(self):
        accid = self.account_id()
        self.call("start_io", accid)
        result = self.call("ice_servers", accid)
        if isinstance(result, str):
            try:
                return json.loads(result)
            except ValueError:
                return []
        return result or []

    def place_call(self, target, offer_sdp):
        if not offer_sdp or "m=audio" not in offer_sdp:
            raise DeltaError("Chýba audio SDP offer pre Delta Chat hovor.")
        accid = self.account_id()
        self.call("start_io", accid)
        chat_id = self.resolve_chat(target)
        return self.call("place_outgoing_call", accid, chat_id,
                         offer_sdp, False)

    def accept_call(self, call_id, answer_sdp):
        if not answer_sdp or "m=audio" not in answer_sdp:
            raise DeltaError("Chýba audio SDP answer pre Delta Chat hovor.")
        accid = self.account_id()
        self.call("start_io", accid)
        return self.call("accept_incoming_call", accid, int(call_id),
                         answer_sdp)

    def end_call(self, call_id):
        accid = self.account_id()
        self.call("start_io", accid)
        return self.call("end_call", accid, int(call_id))

    def call_info(self, call_id):
        accid = self.account_id()
        return self.call("call_info", accid, int(call_id))

    def listen(self, seconds=60):
        """Udalosti počas počúvania, ako ľudské riadky."""
        accid = self.account_id()
        self.call("start_io", accid)
        if self.transport is not None:
            event = self.call("get_next_event")
            return [delta_event_text(event)] if event else []
        rows = []
        deadline = time.time() + seconds
        while time.time() < deadline:
            event = self.poll_event(
                timeout=max(0.1, deadline - time.time()))
            if event:
                rows.append(delta_event_text(event))
        return rows

def delta_run(a):
    client = DeltaClient()
    try:
        if a.delta_setup:
            client.setup(relay=getattr(a, "delta_relay", ""))
            info = client.check()
            print("Delta Chat konto je nastavené: "
                  + (info.get("name") or "pinK.chat"))
            print("Pozvánku ukáže --delta-invite.")
            return 0
        if a.delta_check:
            info = client.check()
            print("Delta Chat funguje: "
                  + (info.get("name") or "?")
                  + (f" {info['addr']}" if info.get("addr") else ""))
            return 0
        if a.delta_invite:
            print(client.invite())
            print("Odkaz otvor v Delta Chat appke, alebo z neho "
                  "sprav QR kód a naskenuj ho.")
            return 0
        if a.delta_list:
            rows = delta_chat_rows(client.chats())
            if not rows:
                print("Žiadne Delta Chat chaty.")
            for chat_id, name in rows:
                print(f"{chat_id}  {name}")
            return 0
        if a.delta_send:
            if not a.to:
                print("Chýba --to MENO alebo číslo chatu.")
                return 1
            client.send_message(a.to, a.delta_send)
            print(f"Delta Chat správa odoslaná do chatu {a.to}.")
            return 0
        if a.delta_history:
            if not a.to:
                print("Chýba --to MENO alebo číslo chatu.")
                return 1
            for row in client.history(a.to):
                print(row)
            return 0
        if a.delta_listen:
            seconds = a.delta_timeout or 60
            print(f"Počúvam Delta Chat {seconds} sekúnd.", flush=True)
            for row in client.listen(seconds):
                print(row, flush=True)
            return 0
    except DeltaError as e:
        print(f"Delta Chat chyba: {e}")
        return 1
    finally:
        client.close()
    return 0


# ---------- Briar backend, briar-headless REST API ----------
# Briar je peer to peer bez servera a bez konta, identita je
# kľúč v lokálnej databáze briar-headless procesu. pinK.chat
# protokol neimplementuje, hovorí s lokálnym briar-headless
# cez jeho REST API na 127.0.0.1:7000 a websocket /v1/ws.
# API chráni auth token zo súboru ~/.briar/auth_token,
# token nikdy nepatrí do chatu ani do repozitára.
# Prepojenie: obe strany si vymenia briar:// odkaz mimo
# Briaru, napríklad QR kódom, a každá si druhú pridá cez
# POST /v1/contacts/add/pending. Kontakt je najprv pending,
# kým sa strany nespoja cez Tor, potom je z neho kontakt.
# Hovor Briar nemá, hovor zostáva na Jami.

BRIAR_DEFAULT_HOST = "127.0.0.1"
BRIAR_DEFAULT_PORT = 7000

class BriarError(Exception): pass

def briar_contact_name(contact):
    contact = contact or {}
    author = contact.get("author") or {}
    return contact.get("alias") or author.get("name") or "?"

def briar_contact_rows(contacts):
    rows = []
    for contact in contacts or []:
        if isinstance(contact, dict):
            rows.append((contact.get("contactId", ""),
                         briar_contact_name(contact),
                         bool(contact.get("connected")),
                         contact.get("unreadCount", 0)))
    return rows

def briar_pending_rows(pending):
    rows = []
    for item in pending or []:
        if not isinstance(item, dict):
            continue
        inner = item.get("pendingContact") or item
        rows.append((inner.get("alias") or "?",
                     item.get("state") or "pending"))
    return rows

def briar_event_text(event):
    """Krátky ľudský riadok z websocket udalosti briar-headless."""
    event = event or {}
    name = event.get("name") or "?"
    data = event.get("data") or {}
    if name == "ConversationMessageReceivedEvent" and data.get("text"):
        return f"kontakt {data.get('contactId')}: {data['text']}"
    if name in ("ContactAddedEvent", "ContactConnectedEvent",
                "ContactDisconnectedEvent"):
        return f"{name} kontakt {data.get('contactId')}"
    if name == "PendingContactStateChangedEvent":
        return f"{name} {data.get('state', '')}".strip()
    return name

class BriarClient:
    name = "Briar"
    def __init__(self, host="", port=0, token="", token_file="",
                 transport=None):
        self.host = host or os.environ.get(
            "PINKCHAT_BRIAR_HOST", BRIAR_DEFAULT_HOST)
        self.port = int(port or os.environ.get(
            "PINKCHAT_BRIAR_PORT", BRIAR_DEFAULT_PORT))
        self.token = token or os.environ.get("PINKCHAT_BRIAR_TOKEN", "")
        self.token_file = token_file or os.environ.get(
            "PINKCHAT_BRIAR_TOKEN_FILE",
            str(Path.home() / ".briar" / "auth_token"))
        self.transport = transport

    def _token(self):
        if self.token:
            return self.token
        try:
            self.token = Path(self.token_file).read_text(
                encoding="utf-8").strip()
        except OSError:
            raise BriarError(
                "Auth token briar-headless som nenašlo v "
                f"{self.token_file}. Najprv spusti briar-headless, "
                "token vznikne v jeho data adresári, alebo nastav "
                "PINKCHAT_BRIAR_TOKEN_FILE.")
        if not self.token:
            raise BriarError("Auth token briar-headless je prázdny.")
        return self.token

    def _call(self, method, path, payload=None):
        url = f"http://{self.host}:{self.port}{path}"
        headers = {"Authorization": "Bearer " + self._token()}
        try:
            return http_json(method, url, payload=payload,
                             headers=headers,
                             transport=self.transport, timeout=30)
        except SocialError as e:
            if e.status == 401:
                raise BriarError(
                    "briar-headless odmietlo auth token, "
                    "skontroluj PINKCHAT_BRIAR_TOKEN_FILE.")
            if e.status:
                raise BriarError(f"briar-headless vrátilo {e}.")
            raise BriarError(
                f"briar-headless na {self.host}:{self.port} "
                f"neodpovedá: {e}. Najprv ho spusti, napríklad "
                "v kontajneri pinkchat-briar na optiplexe.")

    def contacts(self):
        data = self._call("GET", "/v1/contacts")
        return data if isinstance(data, list) else []

    def pending(self):
        data = self._call("GET", "/v1/contacts/add/pending")
        return data if isinstance(data, list) else []

    def check(self):
        return {"contacts": len(self.contacts()),
                "pending": len(self.pending())}

    def link(self):
        data = self._call("GET", "/v1/contacts/add/link")
        link = (data or {}).get("link", "")
        if not link:
            raise BriarError("Odkaz na prepojenie sa nevytvoril.")
        return link

    def add_pending(self, link, alias):
        link = (link or "").strip()
        alias = (alias or "").strip()
        if not link.startswith("briar://"):
            raise BriarError("Odkaz musí začínať briar://")
        if not alias:
            raise BriarError("Chýba alias kontaktu, daj --briar-alias.")
        return self._call("POST", "/v1/contacts/add/pending",
                          {"link": link, "alias": alias})

    def resolve_contact(self, target):
        target = str(target or "").strip()
        if target.isdigit():
            return int(target)
        for contact in self.contacts():
            if briar_contact_name(contact).lower() == target.lower():
                return contact.get("contactId")
        raise BriarError(
            f"Kontakt {target} nepoznám, pozri --briar-list. "
            "Pending kontakt ešte nie je kontakt, počkaj na spojenie.")

    def send_message(self, target, text):
        if not target or not text:
            raise BriarError("Chýba kontakt alebo text správy.")
        contact_id = self.resolve_contact(target)
        return self._call("POST", f"/v1/messages/{contact_id}",
                          {"text": text})

    def history(self, target):
        contact_id = self.resolve_contact(target)
        data = self._call("GET", f"/v1/messages/{contact_id}")
        rows = []
        messages = data if isinstance(data, list) else []
        for msg in sorted(messages,
                          key=lambda m: m.get("timestamp", 0)):
            if isinstance(msg, dict) and msg.get("text"):
                who = "ja" if msg.get("local") else "oni"
                rows.append(f"{who}: {msg['text']}")
        return rows

    def listen(self, seconds=60):
        """Websocket udalosti počas počúvania, ako ľudské riadky."""
        if self.transport is not None:
            event = self.transport("listen", [])
            return [briar_event_text(event)] if event else []
        token = self._token()
        try:
            sock = socket.create_connection((self.host, self.port),
                                            timeout=15)
        except OSError as e:
            raise BriarError(
                f"briar-headless na {self.host}:{self.port} "
                f"neodpovedá: {e}.")
        rest = b""
        def recv_exact(count):
            nonlocal rest
            while len(rest) < count:
                chunk = sock.recv(65536)
                if not chunk:
                    raise BriarError("briar-headless uzavrelo websocket.")
                rest += chunk
            out, rest = rest[:count], rest[count:]
            return out
        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            sock.sendall((
                "GET /v1/ws HTTP/1.1\r\n"
                f"Host: {self.host}:{self.port}\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n").encode("ascii"))
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    raise BriarError(
                        "briar-headless uzavrelo spojenie pri handshaku.")
                buf += chunk
            head, rest = buf.split(b"\r\n\r\n", 1)
            if b" 101 " not in head.split(b"\r\n", 1)[0]:
                raise BriarError(
                    "briar-headless odmietlo websocket: "
                    + head.split(b"\r\n", 1)[0].decode("utf-8", "replace"))
            sock.sendall(simplex_ws_frame(token))
            rows = []
            deadline = time.time() + seconds
            while time.time() < deadline:
                sock.settimeout(max(0.1, deadline - time.time()))
                payload = b""
                try:
                    while True:
                        head = recv_exact(2)
                        fin, opcode = head[0] & 0x80, head[0] & 0x0F
                        length = head[1] & 0x7F
                        masked = head[1] & 0x80
                        if length == 126:
                            length = struct.unpack(
                                ">H", recv_exact(2))[0]
                        elif length == 127:
                            length = struct.unpack(
                                ">Q", recv_exact(8))[0]
                        mask = recv_exact(4) if masked else b""
                        data = recv_exact(length) if length else b""
                        if masked:
                            data = bytes(b ^ mask[i % 4]
                                         for i, b in enumerate(data))
                        if opcode in (9, 10):
                            continue
                        if opcode == 8:
                            return rows
                        payload += data
                        if fin:
                            break
                except (OSError, BriarError):
                    return rows
                try:
                    event = json.loads(payload.decode("utf-8"))
                except ValueError:
                    continue
                rows.append(briar_event_text(event))
            return rows
        finally:
            sock.close()

def briar_run(a):
    client = BriarClient(host=getattr(a, "briar_host", ""),
                         port=getattr(a, "briar_port", 0),
                         token_file=getattr(a, "briar_token_file", ""))
    try:
        if a.briar_check:
            info = client.check()
            print(f"Briar funguje cez {client.host}:{client.port}, "
                  f"kontaktov {info['contacts']}, "
                  f"pending {info['pending']}.")
            return 0
        if a.briar_link:
            print(client.link())
            print("Odkaz daj druhej strane mimo Briaru, "
                  "napríklad QR kódom. Ona si ťa pridá a ty si "
                  "pridáš jej odkaz cez --briar-add.")
            return 0
        if a.briar_add:
            client.add_pending(a.briar_add,
                               getattr(a, "briar_alias", "") or a.to or "")
            print("Pending kontakt pridaný, spojenie cez Tor "
                  "môže chvíľu trvať. Stav ukáže --briar-list.")
            return 0
        if a.briar_list:
            rows = briar_contact_rows(client.contacts())
            pending = briar_pending_rows(client.pending())
            if not rows and not pending:
                print("Žiadne Briar kontakty.")
            for contact_id, name, connected, unread in rows:
                stav = "online" if connected else "offline"
                print(f"{contact_id}  {name}  {stav}  "
                      f"neprečítané {unread}")
            for alias, state in pending:
                print(f"pending  {alias}  {state}")
            return 0
        if a.briar_send:
            if not a.to:
                print("Chýba --to MENO alebo číslo kontaktu.")
                return 1
            client.send_message(a.to, a.briar_send)
            print(f"Briar správa odoslaná na {a.to}.")
            return 0
        if a.briar_history:
            if not a.to:
                print("Chýba --to MENO alebo číslo kontaktu.")
                return 1
            for row in client.history(a.to):
                print(row)
            return 0
        if a.briar_listen:
            seconds = a.briar_timeout or 60
            print(f"Počúvam Briar {seconds} sekúnd.", flush=True)
            for row in client.listen(seconds):
                print(row, flush=True)
            return 0
    except BriarError as e:
        print(f"Briar chyba: {e}")
        return 1
    return 0


# ---------- PNKX backend, vlastný protokol pinK.chat ----------
# PNKX/1: jeden riadok JSON na rámec cez TCP s TLS, server
# pnkx.kacmar.online:7769. Registrácia je otvorená z CLI, ochrana
# proti spamu je proof of work riešená klientom. Chat nemá koncové
# šifrovanie, správy vidí server a admin je Matúš. Zvuk hovoru má
# ísť peer to peer, PNKX nesie len signalizáciu.

PNKX_DEFAULT_SERVER = "pnkx.kacmar.online"
PNKX_DEFAULT_PORT = 7769
PNKX_FOUNDER = "matus"

class PnkxError(Exception): pass

def pnkx_config_path():
    base = Path(os.environ.get("PNKX_HOME") or os.environ.get(
        "PINKCHAT_HOME", Path.home() / ".local/share/pinkchat"))
    return base / "pnkx.json"

def pnkx_load_config():
    path = pnkx_config_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

def pnkx_save_config(cfg):
    path = pnkx_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    os.chmod(path, 0o600)
    return path

def pnkx_valid_name(name):
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,31}",
                             (name or "").strip().lower()))

def pnkx_solve_pow(name, nonce, bits):
    counter = 0
    while True:
        digest = hashlib.sha256(
            f"{name}:{nonce}:{counter}".encode()).digest()
        value = int.from_bytes(digest, "big")
        if value.bit_length() <= 256 - int(bits):
            return counter
        counter += 1

class PnkxClient:
    name = "PNKX"
    def __init__(self, server="", port=0, use_tls=None, sock=None,
                 timeout=10):
        self.server = (server or PNKX_DEFAULT_SERVER).strip()
        self.port = int(port or PNKX_DEFAULT_PORT)
        self.use_tls = (self.server not in ("127.0.0.1", "localhost", "::1")
                        if use_tls is None else use_tls)
        self.timeout = timeout
        self.account = ""
        self.queued = []
        self._buf = b""
        if sock is not None:
            self.sock = sock
        else:
            try:
                raw = socket.create_connection(
                    (self.server, self.port), timeout=timeout)
                self.sock = (ssl.create_default_context().wrap_socket(
                    raw, server_hostname=self.server)
                    if self.use_tls else raw)
            except OSError as e:
                raise PnkxError(
                    f"PNKX server {self.server}:{self.port} "
                    f"neodpovedá: {e}")
        self.sock.settimeout(timeout)

    def send_frame(self, frame):
        self.sock.sendall((json.dumps(frame, ensure_ascii=False)
                           + "\n").encode("utf-8"))

    def _pop_frame(self):
        if b"\n" not in self._buf:
            return None
        line, self._buf = self._buf.split(b"\n", 1)
        try:
            return json.loads(line.decode("utf-8"))
        except ValueError:
            raise PnkxError("PNKX server poslal neplatný rámec.")

    def recv_frame(self, timeout=None):
        self.sock.settimeout(self.timeout if timeout is None else timeout)
        while b"\n" not in self._buf:
            try:
                chunk = self.sock.recv(65536)
            except (OSError, ssl.SSLError) as e:
                raise PnkxError(f"PNKX spojenie zlyhalo: {e}")
            if not chunk:
                raise PnkxError("PNKX server uzavrel spojenie.")
            self._buf += chunk
        return self._pop_frame()

    def _readable(self):
        # TLS môže mať dešifrované dáta vnútri, select by ich nevidel.
        pending = getattr(self.sock, "pending", None)
        if callable(pending):
            try:
                if pending() > 0:
                    return True
            except (OSError, ssl.SSLError):
                pass
        try:
            ready, _, _ = select.select([self.sock], [], [], 0)
            return bool(ready)
        except (OSError, ValueError, TypeError):
            return bool(getattr(self.sock, "incoming", b""))

    def poll_frames(self):
        """Vráti všetky práve dostupné rámce, nikdy neblokuje.

        Toto je srdce instant messagingu: menu a chat držia spojenie
        otvorené a každých 100 ms sa opýtajú, či niečo prišlo.
        """
        frames = []
        while True:
            frame = self._pop_frame()
            if frame is not None:
                frames.append(frame)
                continue
            if not self._readable():
                return frames
            self.sock.settimeout(0.5)
            try:
                chunk = self.sock.recv(65536)
            except (socket.timeout, TimeoutError, BlockingIOError):
                return frames
            except (OSError, ssl.SSLError) as e:
                raise PnkxError(f"PNKX spojenie zlyhalo: {e}")
            finally:
                self.sock.settimeout(self.timeout)
            if not chunk:
                raise PnkxError("PNKX server uzavrel spojenie.")
            self._buf += chunk

    def _reply(self, kinds):
        for i, frame in enumerate(self.queued):
            if frame.get("type") in kinds:
                return self.queued.pop(i)
        while True:
            frame = self.recv_frame()
            if frame.get("type") == "error":
                raise PnkxError(frame.get("error", "PNKX chyba."))
            if frame.get("type") in kinds:
                return frame
            self.queued.append(frame)

    def register(self, name, invite="", on_challenge=None):
        name = (name or "").strip().lower()
        if not pnkx_valid_name(name):
            raise PnkxError(
                "Meno konta: 2 až 32 znakov, malé písmená, čísla, "
                "bodka, pomlčka alebo podčiarkovník.")
        frame = {"type": "register", "name": name, "invite": invite}
        for _ in range(3):
            self.send_frame(frame)
            reply = self.recv_frame()
            if reply.get("type") == "register_challenge":
                if on_challenge:
                    on_challenge(reply)
                frame = {"type": "register", "name": name,
                         "nonce": reply["nonce"],
                         "expires": reply["expires"],
                         "sig": reply["sig"],
                         "counter": pnkx_solve_pow(
                             name, reply["nonce"], reply["bits"])}
                continue
            if reply.get("type") == "error":
                raise PnkxError(reply.get("error", "Registrácia zlyhala."))
            token = reply.get("token", "")
            if not token:
                raise PnkxError("Server nevrátil token konta.")
            self.account = name
            return token
        raise PnkxError("Registrácia sa nepodarila.")

    def hello(self, name, token, collect=0.25):
        name = (name or "").strip().lower()
        if not name or not token:
            raise PnkxError("Chýba meno PNKX konta alebo token.")
        self.send_frame({"type": "hello", "version": "PNKX/1",
                         "name": name, "token": token})
        reply = self._reply({"welcome"})
        self.account = name
        # Offline fronta príde hneď po welcome. Jednorazové príkazy
        # ju krátko pozbierajú, trvalá relácia v menu ju dostane
        # cez poll_frames okamžite, preto collect=0.
        if collect:
            self.sock.settimeout(collect)
            try:
                while True:
                    frame = self.recv_frame(timeout=collect)
                    if frame.get("type") != "error":
                        self.queued.append(frame)
            except PnkxError:
                pass
            finally:
                self.sock.settimeout(self.timeout)
        return reply

    def who(self):
        self.send_frame({"type": "who"})
        return self._reply({"presence"}).get("online", [])

    def send_message(self, to, text):
        to = (to or "").strip().lower().split("@")[0]
        if not to or not text:
            raise PnkxError("Chýba príjemca alebo text správy.")
        self.send_frame({"type": "msg", "to": to, "text": text})
        return self._reply({"ack"})

    def listen(self, seconds=60):
        return list(self.iter_frames(seconds))

    def iter_frames(self, seconds=60):
        """Rámce vydáva hneď, ako prídu, nie až na konci počúvania."""
        deadline = time.time() + seconds
        for frame in self.queued:
            yield frame
        self.queued = []
        while time.time() < deadline:
            try:
                yield self.recv_frame(
                    timeout=max(0.1, deadline - time.time()))
            except PnkxError:
                break

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

def pnkx_client_from_config(cfg=None, timeout=10):
    cfg = cfg if cfg is not None else pnkx_load_config()
    if not cfg.get("name") or not cfg.get("token"):
        raise PnkxError(
            "PNKX konto zatiaľ nie je nastavené. "
            "Spusti pinkchat --pnkx-setup.")
    client = PnkxClient(cfg.get("server", ""), cfg.get("port", 0),
                        use_tls=cfg.get("tls"), timeout=timeout)
    client.hello(cfg["name"], cfg["token"])
    return client

class PnkxLive:
    """Trvalé PNKX spojenie počas otvoreného menu a chatu.

    Predtým sa menu pripojilo, stiahlo offline frontu a spojenie
    zavrelo, takže správa počas otvoreného chatu nemala kam prísť
    a ukázala sa až po ďalšom otvorení. To nie je instant
    messaging. Táto relácia drží socket otvorený, poll() sa volá
    každých 100 ms a správa sa zapíše a vykreslí okamžite.
    Pri výpadku sa sama znovu pripojí, offline fronta servera
    medzitým nič nestratí.
    """
    def __init__(self, store, client=None, account="", server=""):
        self.store = store
        self.client = client
        self.cfg = pnkx_load_config() if client is None else {}
        self.account = account or self.cfg.get("name", "")
        self.server = server or self.cfg.get(
            "server", PNKX_DEFAULT_SERVER)
        self.online = []
        self.error = ""
        self.pending_acks = []
        self._next_retry = 0.0
        self._last_ping = time.time()

    @property
    def configured(self):
        return bool(self.client or (self.cfg.get("name")
                                    and self.cfg.get("token")))

    def start(self):
        if self.client is not None:
            return True
        if not self.configured:
            return False
        try:
            client = PnkxClient(self.cfg.get("server", ""),
                                self.cfg.get("port", 0),
                                use_tls=self.cfg.get("tls"), timeout=4)
            client.hello(self.cfg["name"], self.cfg["token"], collect=0)
            client.send_frame({"type": "who"})
            self.client = client
            self.error = ""
            self._last_ping = time.time()
            return True
        except PnkxError as e:
            self.error = str(e)
            self._next_retry = time.time() + 5
            return False

    def close(self):
        if self.client is not None:
            self.client.close()
            self.client = None

    def send(self, contact, text):
        if self.client is None and not self.start():
            raise BackendUnavailable(
                self.error or "PNKX spojenie nie je otvorené.")
        to = (contact.address or contact.name).split("@")[0].lower()
        try:
            self.client.send_frame({"type": "msg", "to": to, "text": text})
        except OSError as e:
            self.close()
            raise BackendUnavailable(f"PNKX spojenie zlyhalo: {e}")
        msg = Message("ja", text, now_hm(), "odosiela sa cez PNKX")
        self.pending_acks.append(msg)
        return msg

    def poll(self):
        """Spracuje dostupné rámce. Vráti zoznam udalostí pre UI:
        ("msg", kontakt), ("presence", online), ("ack", správa),
        ("error", text). Neblokuje."""
        events = []
        if self.client is None:
            if self.configured and time.time() >= self._next_retry:
                if self.start():
                    events.append(("presence", self.online))
                else:
                    events.append(("error", self.error))
            return events
        try:
            frames = list(self.client.queued)
            self.client.queued = []
            frames += self.client.poll_frames()
            if time.time() - self._last_ping > 30:
                self.client.send_frame({"type": "ping"})
                self._last_ping = time.time()
        except (PnkxError, OSError) as e:
            self.close()
            self.error = str(e)
            self._next_retry = time.time() + 5
            return [("error", self.error)]
        for frame in frames:
            kind = frame.get("type")
            if kind == "msg" and frame.get("from"):
                sender = frame["from"]
                contact = self.store.find(sender, "pnkx")
                if not contact:
                    contact = self.store.add_contact(
                        sender, protocol="pnkx",
                        address=f"{sender}@{self.server}")
                self.store.add_message(contact, Message(
                    sender, frame.get("text", ""), now_hm(), "prijatá"))
                contact.unread += 1
                contact.status = "online"
                events.append(("msg", contact))
            elif kind == "presence":
                self.online = frame.get("online", []) or []
                events.append(("presence", self.online))
            elif kind == "ack":
                if self.pending_acks:
                    msg = self.pending_acks.pop(0)
                    msg.state = ("doručená cez PNKX"
                                 if frame.get("delivered")
                                 else "vo fronte na PNKX serveri")
                    self.store.save()
                    events.append(("ack", msg))
            elif kind == "error":
                self.error = frame.get("error", "PNKX chyba.")
                events.append(("error", self.error))
        return events

def pnkx_first_contact(store, account, server):
    other = "snowie" if account == PNKX_FOUNDER else PNKX_FOUNDER
    name = "Snowie" if other == "snowie" else "Matúš"
    if not store.find(name, "pnkx"):
        try:
            store.add_contact(name, protocol="pnkx",
                              address=f"{other}@{server}",
                              detail="zakladateľ pinK.chat"
                              if other == PNKX_FOUNDER else "testovacie konto")
        except ValueError:
            pass

def pnkx_setup(store=None, server="", port=0):
    """Prihlásenie existujúceho konta alebo otvorená registrácia."""
    server = server or PNKX_DEFAULT_SERVER
    print("PNKX je vlastný protokol pinK.chat.")
    print(f"Server: {server}:{port or PNKX_DEFAULT_PORT}, TLS povinné.")
    print("Chat nemá koncové šifrovanie, správy vidí server "
          "a admin je Matúš.")
    choice = input(
        "1 prihlásiť existujúce konto tokenom, "
        "2 registrovať nové konto [1]: ").strip() or "1"
    if choice == "2":
        name = input("Nové meno konta: ").strip().lower()
        client = PnkxClient(server, port)
        try:
            token = client.register(
                name, on_challenge=lambda reply: print(
                    "Registrácia je otvorená. Riešim ochranu proti "
                    "spamu, chvíľu to potrvá...", flush=True))
        finally:
            client.close()
    elif choice == "1":
        name = input(f"Meno konta [{PNKX_FOUNDER}]: ").strip().lower() \
            or PNKX_FOUNDER
        token = getpass.getpass("Token konta (nezobrazí sa): ").strip()
        client = PnkxClient(server, port)
        try:
            client.hello(name, token)
        finally:
            client.close()
    else:
        raise PnkxError("Vyber 1 alebo 2.")
    path = pnkx_save_config({
        "server": server, "port": int(port or PNKX_DEFAULT_PORT),
        "tls": server not in ("127.0.0.1", "localhost", "::1"),
        "name": name, "token": token})
    if store is not None:
        pnkx_first_contact(store, name, server)
    print(f"PNKX konto {name}@{server} je nastavené.")
    print(f"Token je uložený v {path} s právami 600.")
    print("Menu kontaktov otvoríš príkazom pinkchat.")
    return 0

def pnkx_run(a, store=None):
    try:
        if getattr(a, "pnkx_setup", False):
            return pnkx_setup(store, getattr(a, "pnkx_server", ""),
                              getattr(a, "pnkx_port", 0))
        if getattr(a, "pnkx_register", ""):
            server = getattr(a, "pnkx_server", "") or PNKX_DEFAULT_SERVER
            client = PnkxClient(server, getattr(a, "pnkx_port", 0))
            try:
                token = client.register(
                    a.pnkx_register,
                    on_challenge=lambda reply: print(
                        "Registrácia je otvorená. Riešim ochranu proti "
                        "spamu, chvíľu to potrvá...", flush=True))
            finally:
                client.close()
            path = pnkx_save_config({
                "server": server,
                "port": int(getattr(a, "pnkx_port", 0) or PNKX_DEFAULT_PORT),
                "tls": server not in ("127.0.0.1", "localhost", "::1"),
                "name": a.pnkx_register.strip().lower(), "token": token})
            if store is not None:
                pnkx_first_contact(store, a.pnkx_register.strip().lower(),
                                   server)
            print(f"PNKX konto {a.pnkx_register.strip().lower()}@{server} "
                  f"je vytvorené, token je v {path} s právami 600.")
            return 0
        cfg = pnkx_load_config()
        client = pnkx_client_from_config(cfg)
        try:
            if a.pnkx_check:
                print(f"PNKX prihlásenie funguje: "
                      f"{cfg['name']}@{cfg.get('server', PNKX_DEFAULT_SERVER)}")
                return 0
            if a.pnkx_list:
                online = client.who()
                print("Online: " + (", ".join(online) or "nikto"))
                for frame in client.queued:
                    if frame.get("type") == "msg":
                        print(f"{frame.get('from')}: {frame.get('text')}")
                return 0
            if a.pnkx_send:
                if not a.to:
                    print("Chýba --to MENO, napríklad --to matus.")
                    return 1
                ack = client.send_message(a.to, a.pnkx_send)
                print("Doručené." if ack.get("delivered") else
                      "Príjemca je offline, správa čaká vo fronte.")
                return 0
            if a.pnkx_listen:
                print(f"Počúvam ako {cfg['name']}, koniec cez Ctrl+C.",
                      flush=True)
                for frame in client.iter_frames(
                        getattr(a, "pnkx_timeout", 60)):
                    if frame.get("type") == "msg":
                        print(f"{frame.get('from')}: {frame.get('text')}",
                              flush=True)
                    elif frame.get("type") == "presence":
                        print("Online: " + ", ".join(
                            frame.get("online", [])), flush=True)
                return 0
        finally:
            client.close()
    except (PnkxError, KeyboardInterrupt) as e:
        print(f"PNKX chyba: {e}" if str(e) else "PNKX skončilo.")
        return 1
    return 0


def now_hm(): return datetime.now().strftime("%H:%M")

class Store:
    def __init__(self, path=None):
        base = Path(os.environ.get("PINKCHAT_HOME", Path.home() / ".local/share/pinkchat"))
        self.path = Path(path) if path else base / "store.json"
        self.contacts = []; self.messages = {}; self.identity = ""
        self.load()
    def load(self):
        if self.path.exists():
            d = json.loads(self.path.read_text(encoding="utf-8"))
            self.contacts = [Contact(**c) for c in d.get("contacts", [])]
            self.messages = {k: [Message(**m) for m in v] for k, v in d.get("messages", {}).items()}
            self.identity = d.get("identity", "")
    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        d = {"contacts": [asdict(c) for c in self.contacts],
             "messages": {k: [asdict(m) for m in v] for k, v in self.messages.items()},
             "identity": self.identity}
        self.path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    def find(self, name, protocol=""):
        wanted = protocol_key(protocol) if protocol else ""
        for c in self.contacts:
            if wanted and c.protocol != wanted:
                continue
            if c.name.lower() == name.lower() or c.address.lower() == name.lower():
                return c
        return None
    def add_contact(self, name, jami_id="", protocol="jami", address="",
                    detail=""):
        protocol = protocol_key(protocol)
        if protocol not in PROTOCOL_LABELS:
            raise ValueError(
                "Protokol nepoznám: " + ", ".join(PROTOCOL_ORDER))
        if self.find(name, protocol):
            raise ValueError(
                f"Kontakt {name} ({PROTOCOL_LABELS[protocol]}) už existuje.")
        c = Contact(name, jami_id.strip().lower(), protocol=protocol,
                    address=address.strip(), detail=detail)
        self.contacts.append(c); self.save(); return c
    def messages_for(self, contact):
        return (self.messages.get(contact.key)
                or self.messages.get(contact.name, []))
    def add_message(self, contact_name, msg, protocol=""):
        c = (contact_name if isinstance(contact_name, Contact)
             else self.find(contact_name, protocol))
        key = c.key if c else str(contact_name)
        self.messages.setdefault(key, []).append(msg)
        if c: c.last = msg.text
        self.save(); return msg
    def search(self, query, contacts=None):
        q = query.lower()
        return [c for c in (contacts or self.contacts)
                if q in c.label.lower() or q in c.address.lower()
                or q in c.last.lower()]

def demo_store():
    s = Store.__new__(Store); s.path = Path("/tmp/pinkchat-demo.json")
    s.identity = "a" * 40
    s.contacts = [
        Contact("Matúš", status="online", last="tu budem podľa možností",
                unread=1, protocol="pnkx", address="matus@pnkx.kacmar.online"),
        Contact("Otec", "b" * 40, "online", "dobre, zajtra sa ozvem", 2),
        Contact("Anna", status="online", last="ahoj", protocol="signal",
                address="anna.01"),
        Contact("Mama", status="offline", last="poslala som fotky",
                protocol="whatsapp"),
        Contact("Kolega", status="online", last="porada o 10:00",
                protocol="matrix", address="@kolega:matrix.kacmar.online"),
        Contact("Brat", status="online", last="vidíme sa v nedeľu?",
                protocol="xmpp", address="brat@xmpp.kacmar.online"),
        Contact("Matúš", status="online", last="Mastodon DM funguje",
                protocol="mastodon", address="matus@kacmar.online"),
        Contact("Jana", status="offline", last="ozvem sa večer",
                protocol="bluesky", address="jana.example"),
        Contact("Peter", status="online", last="pošli mi ten odkaz",
                protocol="simplex"),
        Contact("Eva", status="offline", last="ďakujem, funguje to",
                protocol="delta"),
        Contact("Tomáš", status="online", last="cez Tor to ide",
                protocol="briar"),
    ]
    s.messages = {s.contacts[1].key: [
        Message("Otec", "Ahoj, rádio hrá a televízor ide.", "18:02"),
        Message("ja", "Super. Zajtra ti zavolám cez pinK.chat.", "18:03"),
        Message("Otec", "Dobre, budem pri počítači.", "18:03"),
        Message("ja", "Stačí mať otvorenú aplikáciu Jami.", "18:04"),
        Message("Otec", "A uvidím ťa aj na obrazovke?", "18:05"),
        Message("ja", "Nie, pinK.chat je len zvuk a text.", "18:05"),
        Message("Otec", "To mi stačí.", "18:06"),
    ]}
    return s

# ---------- hovory: WebRTC pomocník a signalizácia ----------
# Zvuk robí samostatný pinkchat-webrtc (Pion WebRTC, Opus, ALSA).
# Bez neho sa hovor cez Delta Chat, SimpleX ani Matrix nevytvorí.

LZ_BASE64 = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ"
             "abcdefghijklmnopqrstuvwxyz0123456789+/=")

def _lz_compress(text, bits_per_char):
    dictionary, to_create = {}, {}
    w, enlarge_in, dict_size, num_bits = "", 2, 3, 2
    data, data_val, data_pos = [], 0, 0
    def write(value, count):
        nonlocal data_val, data_pos
        for _ in range(count):
            data_val = (data_val << 1) | (value & 1)
            if data_pos == bits_per_char - 1:
                data.append(LZ_BASE64[data_val])
                data_val, data_pos = 0, 0
            else:
                data_pos += 1
            value >>= 1
    def output(word):
        nonlocal enlarge_in, num_bits
        if word in to_create:
            code = ord(word[0])
            if code < 256:
                write(0, num_bits); write(code, 8)
            else:
                write(1, num_bits); write(code, 16)
            enlarge_in -= 1
            if enlarge_in == 0:
                enlarge_in = 1 << num_bits; num_bits += 1
            del to_create[word]
        else:
            write(dictionary[word], num_bits)
    for c in text:
        if c not in dictionary:
            dictionary[c] = dict_size; dict_size += 1
            to_create[c] = True
        wc = w + c
        if wc in dictionary:
            w = wc
        else:
            output(w)
            enlarge_in -= 1
            if enlarge_in == 0:
                enlarge_in = 1 << num_bits; num_bits += 1
            dictionary[wc] = dict_size; dict_size += 1
            w = c
    if w:
        output(w)
    write(2, num_bits)
    while True:
        data_val <<= 1
        if data_pos == bits_per_char - 1:
            data.append(LZ_BASE64[data_val]); break
        data_pos += 1
    return "".join(data)

def lz_compress_base64(text):
    if text is None:
        return ""
    out = _lz_compress(text, 6)
    return out + "=" * ((4 - len(out) % 4) % 4)

def lz_decompress_base64(text):
    if not text:
        return None
    values = {c: i for i, c in enumerate(LZ_BASE64)}
    length, reset = len(text), 32
    dictionary = [0, 1, 2]
    enlarge_in, dict_size, num_bits = 4, 4, 3
    data_val = values.get(text[0], 0)
    data_pos, index = reset, 1
    def read(count):
        nonlocal data_val, data_pos, index
        bits, power, max_power = 0, 1, 1 << count
        while power != max_power:
            if data_val & data_pos:
                bits |= power
            data_pos >>= 1
            if data_pos == 0:
                data_pos = reset
                data_val = values.get(text[index], 0) if index < length else 0
                index += 1
            power <<= 1
        return bits
    code = read(2)
    if code == 0:
        c = chr(read(8))
    elif code == 1:
        c = chr(read(16))
    elif code == 2:
        return ""
    else:
        return None
    dictionary.append(c)
    w, result = c, [c]
    while True:
        if index > length:
            return ""
        code = read(num_bits)
        if code in (0, 1):
            c = chr(read(8 if code == 0 else 16))
            dictionary.append(c); dict_size += 1
            code = dict_size - 1
            enlarge_in -= 1
        elif code == 2:
            return "".join(result)
        if enlarge_in == 0:
            enlarge_in = 1 << num_bits; num_bits += 1
        if code < len(dictionary) and dictionary[code]:
            entry = dictionary[code]
        elif code == dict_size:
            entry = w + w[0]
        else:
            return None
        result.append(entry)
        dictionary.append(w + entry[0]); dict_size += 1
        enlarge_in -= 1
        w = entry
        if enlarge_in == 0:
            enlarge_in = 1 << num_bits; num_bits += 1

def webrtc_helper_path():
    env = os.environ.get("PINKCHAT_WEBRTC_HELPER", "")
    candidates = [env, shutil.which("pinkchat-webrtc") or ""]
    here = Path(__file__).resolve().parent
    candidates += [str(here / "pinkchat-webrtc"),
                   str(here / "webrtc" / "pinkchat-webrtc")]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(
                candidate, os.X_OK):
            return candidate
    return ""

class WebRtcHelper:
    def __init__(self, path=""):
        self.path = path or webrtc_helper_path()
        self._proc = None
        self._events = None
        self.candidates = []
    def start(self, ice_servers=None, data_channels=False):
        if not self.path:
            raise BackendUnavailable(
                "Chýba pinkchat-webrtc pomocník, hovor bez zvuku "
                "nevytvorím. Postav ho z webrtc/main.go alebo nastav "
                "PINKCHAT_WEBRTC_HELPER.")
        import queue, threading
        self._events = queue.Queue()
        try:
            self._proc = subprocess.Popen(
                [self.path], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True)
        except OSError as e:
            raise BackendUnavailable(
                f"pinkchat-webrtc sa nespustil: {e}")
        def reader():
            for line in self._proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if "type" not in event and event.get("event"):
                    event["type"] = event["event"]
                if event.get("type") == "ice" and event.get("candidate"):
                    candidate = event["candidate"]
                    if isinstance(candidate, str):
                        candidate = {
                            "candidate": candidate,
                            "sdpMid": event.get("sdp_mid", "0"),
                            "sdpMLineIndex": event.get("mline", 0)}
                        event["candidate"] = candidate
                    self.candidates.append(candidate)
                self._events.put(event)
            self._events.put({"type": "ended", "reason": "pomocník skončil"})
        threading.Thread(target=reader, daemon=True).start()
        ready = self.wait({"ready", "error"}, timeout=10)
        if not ready or ready.get("type") == "error":
            self.close()
            raise BackendUnavailable(
                "pinkchat-webrtc nie je pripravený: "
                + str((ready or {}).get("error", "bez odpovede")))
        cmd = {"cmd": "offer", "ice_servers": ice_servers or [],
               "data_channels": bool(data_channels)}
        self._pending_start = cmd
        return self
    def begin_offer(self):
        self.send(self._pending_start)
    def begin_answer(self, offer_sdp):
        cmd = dict(self._pending_start)
        cmd.update({"cmd": "answer", "sdp": offer_sdp})
        self.send(cmd)
    def send(self, cmd):
        if self._proc is None or self._proc.poll() is not None:
            raise BackendUnavailable("pinkchat-webrtc už nebeží.")
        wire = dict(cmd)
        if "cmd" in wire:
            wire["op"] = wire.pop("cmd")
        candidate = wire.get("candidate")
        if isinstance(candidate, dict):
            wire["candidate"] = candidate.get("candidate", "")
            if candidate.get("sdpMLineIndex") is not None:
                wire["mline"] = candidate["sdpMLineIndex"]
            if candidate.get("sdpMid"):
                wire["sdp_mid"] = candidate["sdpMid"]
        self._proc.stdin.write(json.dumps(wire) + "\n")
        self._proc.stdin.flush()
    def poll(self, timeout=0.2):
        import queue
        try:
            return self._events.get(timeout=timeout)
        except queue.Empty:
            return None
    def wait(self, types, timeout=30):
        deadline = time.time() + timeout
        stash = []
        while time.time() < deadline:
            event = self.poll(timeout=max(0.05, deadline - time.time()))
            if event is None:
                break
            if event.get("type") in types:
                for item in stash:
                    self._events.put(item)
                return event
            if event.get("type") == "error":
                for item in stash:
                    self._events.put(item)
                return event
            stash.append(event)
        for item in stash:
            self._events.put(item)
        return None
    def close(self):
        if self._proc is not None:
            try:
                if self._proc.poll() is None:
                    self._proc.stdin.write(
                        json.dumps({"op": "hangup"}) + "\n")
                    self._proc.stdin.flush()
                    self._proc.wait(timeout=3)
            except Exception:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
            self._proc = None

def stdin_key(timeout=0.0):
    """Jeden znak zo stdin bez blokovania, pre ovládanie hovoru."""
    import select
    try:
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
    except (OSError, ValueError):
        return ""
    if not ready:
        return ""
    data = os.read(sys.stdin.fileno(), 1)
    return data.decode("utf-8", "ignore") if data else "q"

def call_control_key(helper, muted, volume):
    key = stdin_key()
    if key == "m":
        muted = not muted
        helper.send({"cmd": "mute", "muted": muted})
        print("Mikrofón " + ("stlmený." if muted else "zapnutý."))
    elif key in ("+", "-"):
        volume = max(0, min(100, volume + (5 if key == "+" else -5)))
        helper.send({"cmd": "volume", "volume": volume})
        print(f"Hlasitosť {volume} %.")
    return key, muted, volume

def delta_call_sdp(kind):
    for key in ("place_call_info", "accept_call_info", "call_info",
                "sdp", "payload"):
        value = kind.get(key)
        if isinstance(value, str) and "m=audio" in value:
            return value
    return ""

def delta_call_loop(client, helper, call_id, timeout=120):
    """Spoločný beh Delta hovoru po signalizácii. Vráti dôvod konca."""
    muted, volume, connected = False, 70, False
    deadline = time.time() + timeout if not connected else None
    print("Ovládanie: m stlmiť, + a - hlasitosť, h zavesiť.")
    while True:
        event = client.poll_event(timeout=0.1)
        if event:
            kind = event.get("kind") or {}
            name = kind.get("type") or event.get("type") or ""
            if int(kind.get("msg_id") or 0) == int(call_id):
                if name == "OutgoingCallAccepted":
                    sdp = delta_call_sdp(kind)
                    if sdp:
                        helper.send({"cmd": "remote_answer", "sdp": sdp})
                        print("Druhá strana prijala, spája sa zvuk.")
                elif name == "CallEnded":
                    return "druhá strana zavesila"
        helper_event = helper.poll(timeout=0.05)
        if helper_event:
            etype = helper_event.get("type")
            if etype == "state" and helper_event.get("state") == "connected":
                if not connected:
                    connected = True
                    print("Spojené. Hovor beží, len zvuk.")
            elif etype == "peer_muted":
                print("Druhá strana mikrofón "
                      + ("stlmila." if helper_event.get("muted")
                         else "zapla."))
            elif etype == "error":
                return "chyba zvuku: " + str(helper_event.get("error"))
            elif etype == "ended":
                return str(helper_event.get("reason") or "pomocník skončil")
            elif etype == "state" and helper_event.get("state") in (
                    "failed", "closed", "disconnected"):
                if connected or helper_event.get("state") == "failed":
                    return "spojenie zvuku skončilo: " + helper_event["state"]
        key, muted, volume = call_control_key(helper, muted, volume)
        if key in ("h", "q"):
            try:
                client.end_call(call_id)
            except Exception:
                pass
            return "zavesené mnou"
        if not connected and deadline and time.time() > deadline:
            try:
                client.end_call(call_id)
            except Exception:
                pass
            return "druhá strana neodpovedala včas"

def delta_call_outgoing(a):
    client = DeltaClient()
    helper = WebRtcHelper()
    try:
        helper.start(client.ice_servers(), data_channels=True)
        helper.begin_offer()
        offer = helper.wait({"offer"}, timeout=20)
        if not offer or offer.get("type") == "error":
            print("WebRTC offer nevznikol: "
                  + str((offer or {}).get("error", "bez odpovede")))
            return 1
        client.start_event_pump()
        call_id = client.place_call(a.call_to, offer["sdp"])
        print(f"Volám cez Delta Chat na {a.call_to}, hovor {call_id}.")
        print(delta_call_loop(client, helper, call_id,
                              timeout=a.call_timeout))
        return 0
    except (DeltaError, BackendUnavailable) as e:
        print(str(e)); return 1
    finally:
        helper.close(); client.close()

def delta_call_listen(a):
    client = DeltaClient()
    helper = None
    try:
        client.start_event_pump()
        print("Čakám na Delta Chat hovor. Ctrl+C skončí čakanie.")
        deadline = time.time() + a.call_timeout
        incoming = None
        while time.time() < deadline:
            event = client.poll_event(timeout=0.5)
            if not event:
                continue
            kind = event.get("kind") or {}
            if kind.get("type") == "IncomingCall":
                incoming = kind
                break
        if not incoming:
            print("Hovor neprišiel.")
            return 1
        call_id = incoming.get("msg_id")
        sdp = delta_call_sdp(incoming)
        print(f"Prichádzajúci Delta Chat hovor {call_id} "
              f"z chatu {incoming.get('chat_id')}.")
        if not sdp:
            print("V pozvánke chýba audio SDP, hovor neprijmem.")
            client.end_call(call_id)
            return 1
        if not a.call_accept:
            answer = input("Prijať? a áno, r odmietnuť: ").strip().lower()
            if answer != "a":
                client.end_call(call_id)
                print("Odmietnuté.")
                return 0
        helper = WebRtcHelper()
        helper.start(client.ice_servers(), data_channels=True)
        helper.begin_answer(sdp)
        answer_event = helper.wait({"answer"}, timeout=20)
        if not answer_event or answer_event.get("type") == "error":
            print("WebRTC answer nevznikol: "
                  + str((answer_event or {}).get("error", "bez odpovede")))
            client.end_call(call_id)
            return 1
        client.accept_call(call_id, answer_event["sdp"])
        print("Prijaté, spája sa zvuk.")
        print(delta_call_loop(client, helper, call_id,
                              timeout=a.call_timeout))
        return 0
    except (DeltaError, BackendUnavailable, KeyboardInterrupt) as e:
        print(str(e) or "Čakanie skončilo."); return 1
    finally:
        if helper:
            helper.close()
        client.close()

SIMPLEX_ICE = [
    {"urls": ["stun:stun.simplex.im:443"]},
    {"urls": ["turn:turn.simplex.im:443?transport=udp"],
     "username": "private", "credential": "yleob6AVkiNI87hpR94Z"},
    {"urls": ["turn:turn.simplex.im:443?transport=tcp"],
     "username": "private", "credential": "yleob6AVkiNI87hpR94Z"},
]

def simplex_ice_servers():
    raw = os.environ.get("PINKCHAT_SIMPLEX_ICE", "")
    if raw:
        try:
            return json.loads(raw)
        except ValueError:
            pass
    return SIMPLEX_ICE

def simplex_call_event(message):
    """Nájde call udalosť v odpovedi simplex-chat, ak tam je."""
    found = []
    def walk(value):
        if isinstance(value, dict):
            if value.get("type") in (
                    "callInvitation", "callOffer", "callAnswer",
                    "callExtraInfo", "callEnded", "callInvitations"):
                found.append(value)
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
    walk(message or {})
    return found[0] if found else None

def simplex_session(sdp_type, sdp, candidates):
    return {
        "rtcSession": lz_compress_base64(
            json.dumps({"type": sdp_type, "sdp": sdp})),
        "rtcIceCandidates": lz_compress_base64(json.dumps(candidates)),
    }

def simplex_parse_session(session):
    session = session or {}
    raw = lz_decompress_base64(session.get("rtcSession", ""))
    desc = json.loads(raw) if raw else {}
    raw_candidates = lz_decompress_base64(
        session.get("rtcIceCandidates", ""))
    candidates = json.loads(raw_candidates) if raw_candidates else []
    return desc.get("sdp", ""), candidates

def simplex_call_loop(client, helper, contact_id, timeout=120,
                      connected=False):
    muted, volume = False, 70
    deadline = None if connected else time.time() + timeout
    print("Ovládanie: m stlmiť, + a - hlasitosť, h zavesiť.")
    while True:
        message = client.poll_event(timeout=0.1)
        event = simplex_call_event(message)
        if event:
            if event.get("type") == "callEnded":
                return "druhá strana zavesila"
            if event.get("type") == "callExtraInfo":
                extra = event.get("extraInfo") or event
                raw = lz_decompress_base64(
                    extra.get("rtcIceCandidates", ""))
                for candidate in json.loads(raw) if raw else []:
                    helper.send({"cmd": "ice", "candidate": candidate})
        helper_event = helper.poll(timeout=0.05)
        if helper_event:
            etype = helper_event.get("type")
            if etype == "ice" and helper_event.get("candidate"):
                try:
                    client.call_extra(contact_id,
                                      [helper_event["candidate"]])
                except Exception:
                    pass
            elif etype == "state" and helper_event.get("state") == "connected":
                if not connected:
                    connected = True
                    print("Spojené. Hovor beží, len zvuk.")
                    try:
                        client.call_status(contact_id, "connected")
                    except Exception:
                        pass
            elif etype == "error":
                return "chyba zvuku: " + str(helper_event.get("error"))
            elif etype == "ended":
                return str(helper_event.get("reason") or "pomocník skončil")
            elif etype == "state" and helper_event.get("state") == "failed":
                return "spojenie zvuku zlyhalo"
        key, muted, volume = call_control_key(helper, muted, volume)
        if key in ("h", "q"):
            try:
                client.call_end(contact_id)
            except Exception:
                pass
            return "zavesené mnou"
        if not connected and deadline and time.time() > deadline:
            try:
                client.call_end(contact_id)
            except Exception:
                pass
            return "druhá strana neodpovedala včas"

def simplex_wait_event(client, types, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        message = client.poll_event(
            timeout=max(0.05, deadline - time.time()))
        event = simplex_call_event(message)
        if event and event.get("type") in types:
            return event
    return None

def simplex_call_outgoing(a):
    client = SimplexClient(a.simplex_host, a.simplex_port)
    helper = WebRtcHelper()
    try:
        contact_id = client.contact_id(a.call_to)
        helper.start(simplex_ice_servers())
        client.call_invite(contact_id)
        print(f"Volám cez SimpleX na {a.call_to}. Čakám na prijatie.")
        print("SimpleX extra šifrovanie rámcov pinK.chat zatiaľ nerobí, "
              "zvuk ide cez WebRTC DTLS a SRTP.")
        event = simplex_wait_event(
            client, {"callOffer", "callEnded"}, a.call_timeout)
        if not event:
            client.call_end(contact_id)
            print("Druhá strana neodpovedala včas.")
            return 1
        if event.get("type") == "callEnded":
            print("Druhá strana odmietla alebo zavesila.")
            return 0
        offer = event.get("offer") or {}
        sdp, candidates = simplex_parse_session(offer)
        if not sdp:
            print("V SimpleX offer chýba SDP.")
            client.call_end(contact_id)
            return 1
        helper.begin_answer(sdp)
        for candidate in candidates:
            helper.send({"cmd": "ice", "candidate": candidate})
        answer = helper.wait({"answer"}, timeout=20)
        if not answer or answer.get("type") == "error":
            print("WebRTC answer nevznikol: "
                  + str((answer or {}).get("error", "bez odpovede")))
            client.call_end(contact_id)
            return 1
        client.call_answer(contact_id, simplex_session(
            "answer", answer["sdp"], helper.candidates))
        print(simplex_call_loop(client, helper, contact_id,
                                timeout=a.call_timeout))
        return 0
    except (SimplexError, BackendUnavailable, ValueError) as e:
        print(str(e)); return 1
    finally:
        helper.close()

def simplex_call_listen(a):
    client = SimplexClient(a.simplex_host, a.simplex_port)
    helper = WebRtcHelper()
    try:
        print("Čakám na SimpleX hovor. Ctrl+C skončí čakanie.")
        event = simplex_wait_event(client, {"callInvitation"},
                                   a.call_timeout)
        if not event:
            print("Hovor neprišiel.")
            return 1
        invitation = event.get("callInvitation") or event
        contact = invitation.get("contact") or {}
        contact_id = contact.get("contactId") or event.get("contactId")
        profile = contact.get("profile") or {}
        name = profile.get("displayName") or contact_id
        print(f"Prichádzajúci SimpleX hovor od {name}.")
        if not contact_id:
            print("V pozvánke chýba kontakt, hovor neprijmem.")
            return 1
        if not a.call_accept:
            answer = input("Prijať? a áno, r odmietnuť: ").strip().lower()
            if answer != "a":
                client.call_reject(contact_id)
                print("Odmietnuté.")
                return 0
        helper.start(simplex_ice_servers())
        helper.begin_offer()
        offer = helper.wait({"offer"}, timeout=20)
        if not offer or offer.get("type") == "error":
            print("WebRTC offer nevznikol: "
                  + str((offer or {}).get("error", "bez odpovede")))
            client.call_reject(contact_id)
            return 1
        client.call_offer(contact_id, simplex_session(
            "offer", offer["sdp"], helper.candidates))
        print("Prijaté, čakám na answer druhej strany.")
        event = simplex_wait_event(
            client, {"callAnswer", "callEnded"}, a.call_timeout)
        if not event or event.get("type") == "callEnded":
            print("Hovor skončil pred spojením zvuku.")
            return 1
        sdp, candidates = simplex_parse_session(event.get("answer") or {})
        if not sdp:
            print("V SimpleX answer chýba SDP.")
            client.call_end(contact_id)
            return 1
        helper.send({"cmd": "remote_answer", "sdp": sdp})
        for candidate in candidates:
            helper.send({"cmd": "ice", "candidate": candidate})
        print(simplex_call_loop(client, helper, contact_id,
                                timeout=a.call_timeout))
        return 0
    except (SimplexError, BackendUnavailable, ValueError,
            KeyboardInterrupt) as e:
        print(str(e) or "Čakanie skončilo."); return 1
    finally:
        helper.close()

class MatrixError(Exception): pass

class MatrixCallClient:
    """Legacy 1 na 1 Matrix VoIP, m.call udalosti verzie 1.
    Token len z prostredia alebo súboru, nikdy z argumentu."""
    def __init__(self, homeserver="", token="", transport=None):
        self.base = (homeserver or os.environ.get(
            "PINKCHAT_MATRIX_HOMESERVER",
            "https://matrix.kacmar.online:8448")).rstrip("/")
        self.token = token or os.environ.get("PINKCHAT_MATRIX_TOKEN", "")
        if not self.token:
            token_file = os.environ.get("PINKCHAT_MATRIX_TOKEN_FILE", "")
            if token_file and os.path.isfile(token_file):
                self.token = Path(token_file).read_text().strip()
        self.transport = transport
        self.party_id = "pinkchat-" + base64.urlsafe_b64encode(
            os.urandom(9)).decode().rstrip("=")
        self._txn = 0
        self._since = ""
    def request(self, method, path, payload=None, params=None):
        if self.transport is not None:
            return self.transport(method, path, payload, params or {})
        if not self.token:
            raise MatrixError(
                "Chýba Matrix token. Nastav PINKCHAT_MATRIX_TOKEN "
                "alebo PINKCHAT_MATRIX_TOKEN_FILE.")
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(
            url, data=data, method=method,
            headers={"Authorization": "Bearer " + self.token,
                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=35) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            raise MatrixError(f"Matrix HTTP {e.code} pri {path}.")
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise MatrixError(f"Matrix spojenie zlyhalo: {e}")
    def whoami(self):
        return self.request("GET", "/_matrix/client/v3/account/whoami")
    def turn_servers(self):
        data = self.request("GET", "/_matrix/client/v3/voip/turnServer")
        uris = data.get("uris") or []
        if not uris:
            return []
        server = {"urls": uris}
        if data.get("username"):
            server["username"] = data["username"]
        if data.get("password"):
            server["credential"] = data["password"]
        return [server]
    def send_event(self, room_id, event_type, content):
        self._txn += 1
        room = urllib.parse.quote(room_id, safe="")
        etype = urllib.parse.quote(event_type, safe="")
        return self.request(
            "PUT",
            f"/_matrix/client/v3/rooms/{room}/send/{etype}/{self._txn}",
            content)
    def sync_once(self, timeout_ms=1000):
        params = {"timeout": timeout_ms}
        if self._since:
            params["since"] = self._since
        data = self.request("GET", "/_matrix/client/v3/sync",
                            params=params)
        self._since = data.get("next_batch", self._since)
        events = []
        rooms = ((data.get("rooms") or {}).get("join") or {})
        for room_id, room in rooms.items():
            timeline = (room.get("timeline") or {}).get("events") or []
            for event in timeline:
                event = dict(event)
                event["_room_id"] = room_id
                events.append(event)
        return events
    def prime_sync(self):
        self.sync_once(timeout_ms=0)

def matrix_call_events(events, call_id="", room_id=""):
    out = []
    for event in events:
        if not str(event.get("type", "")).startswith("m.call."):
            continue
        content = event.get("content") or {}
        if call_id and content.get("call_id") != call_id:
            continue
        if room_id and event.get("_room_id") != room_id:
            continue
        out.append(event)
    return out

def matrix_call_loop(client, helper, room_id, call_id, timeout=120,
                     connected=False):
    muted, volume = False, 70
    deadline = None if connected else time.time() + timeout
    print("Ovládanie: m stlmiť, + a - hlasitosť, h zavesiť.")
    while True:
        for event in matrix_call_events(client.sync_once(500),
                                        call_id, room_id):
            content = event.get("content") or {}
            if content.get("party_id") == client.party_id:
                continue
            etype = event.get("type")
            if etype == "m.call.answer":
                sdp = (content.get("answer") or {}).get("sdp", "")
                if sdp:
                    helper.send({"cmd": "remote_answer", "sdp": sdp})
                    client.send_event(room_id, "m.call.select_answer", {
                        "call_id": call_id, "party_id": client.party_id,
                        "version": 1,
                        "selected_party_id": content.get("party_id", "")})
                    print("Druhá strana prijala, spája sa zvuk.")
            elif etype == "m.call.candidates":
                for candidate in content.get("candidates") or []:
                    helper.send({"cmd": "ice", "candidate": candidate})
            elif etype in ("m.call.hangup", "m.call.reject"):
                return "druhá strana zavesila alebo odmietla"
        helper_event = helper.poll(timeout=0.05)
        if helper_event:
            etype = helper_event.get("type")
            if etype == "ice" and helper_event.get("candidate"):
                client.send_event(room_id, "m.call.candidates", {
                    "call_id": call_id, "party_id": client.party_id,
                    "version": 1,
                    "candidates": [helper_event["candidate"]]})
            elif etype == "state" and helper_event.get("state") == "connected":
                if not connected:
                    connected = True
                    print("Spojené. Hovor beží, len zvuk.")
            elif etype == "error":
                return "chyba zvuku: " + str(helper_event.get("error"))
            elif etype == "ended":
                return str(helper_event.get("reason") or "pomocník skončil")
            elif etype == "state" and helper_event.get("state") == "failed":
                return "spojenie zvuku zlyhalo"
        key, muted, volume = call_control_key(helper, muted, volume)
        if key in ("h", "q"):
            client.send_event(room_id, "m.call.hangup", {
                "call_id": call_id, "party_id": client.party_id,
                "version": 1, "reason": "user_hangup"})
            return "zavesené mnou"
        if not connected and deadline and time.time() > deadline:
            client.send_event(room_id, "m.call.hangup", {
                "call_id": call_id, "party_id": client.party_id,
                "version": 1, "reason": "invite_timeout"})
            return "druhá strana neodpovedala včas"

def matrix_room(a):
    room = a.call_room or os.environ.get("PINKCHAT_MATRIX_ROOM", "")
    if not room:
        raise MatrixError(
            "Chýba Matrix miestnosť. Zadaj --call-room '!id:server' "
            "alebo PINKCHAT_MATRIX_ROOM.")
    return room

def matrix_call_outgoing(a):
    client = MatrixCallClient(a.matrix_homeserver)
    helper = WebRtcHelper()
    try:
        room_id = matrix_room(a)
        client.prime_sync()
        helper.start(client.turn_servers())
        helper.begin_offer()
        offer = helper.wait({"offer"}, timeout=20)
        if not offer or offer.get("type") == "error":
            print("WebRTC offer nevznikol: "
                  + str((offer or {}).get("error", "bez odpovede")))
            return 1
        call_id = "pinkchat-" + base64.urlsafe_b64encode(
            os.urandom(9)).decode().rstrip("=")
        invite = {
            "call_id": call_id, "party_id": client.party_id,
            "version": 1, "lifetime": a.call_timeout * 1000,
            "offer": {"type": "offer", "sdp": offer["sdp"]},
            "capabilities": {"m.call.transferee": False,
                             "m.call.dtmf": False}}
        if str(a.call_to).startswith("@"):
            invite["invitee"] = a.call_to
        client.send_event(room_id, "m.call.invite", invite)
        print(f"Volám cez Matrix v miestnosti {room_id}.")
        print("Legacy Matrix hovor, bez E2EE a bez MatrixRTC.")
        print(matrix_call_loop(client, helper, room_id, call_id,
                               timeout=a.call_timeout))
        return 0
    except (MatrixError, BackendUnavailable) as e:
        print(str(e)); return 1
    finally:
        helper.close()

def matrix_call_listen(a):
    client = MatrixCallClient(a.matrix_homeserver)
    helper = WebRtcHelper()
    try:
        room_id = matrix_room(a)
        client.prime_sync()
        print(f"Čakám na Matrix hovor v miestnosti {room_id}.")
        deadline = time.time() + a.call_timeout
        invite = None
        while time.time() < deadline and not invite:
            for event in matrix_call_events(client.sync_once(1000),
                                            room_id=room_id):
                content = event.get("content") or {}
                if (event.get("type") == "m.call.invite"
                        and content.get("party_id") != client.party_id):
                    invite = event
                    break
        if not invite:
            print("Hovor neprišiel.")
            return 1
        content = invite.get("content") or {}
        call_id = content.get("call_id", "")
        sdp = (content.get("offer") or {}).get("sdp", "")
        print(f"Prichádzajúci Matrix hovor od {invite.get('sender')}.")
        if not sdp or "m=audio" not in sdp:
            print("V pozvánke chýba audio SDP, hovor neprijmem.")
            client.send_event(room_id, "m.call.reject", {
                "call_id": call_id, "party_id": client.party_id,
                "version": 1})
            return 1
        if not a.call_accept:
            answer = input("Prijať? a áno, r odmietnuť: ").strip().lower()
            if answer != "a":
                client.send_event(room_id, "m.call.reject", {
                    "call_id": call_id, "party_id": client.party_id,
                    "version": 1})
                print("Odmietnuté.")
                return 0
        helper.start(client.turn_servers())
        helper.begin_answer(sdp)
        answer_event = helper.wait({"answer"}, timeout=20)
        if not answer_event or answer_event.get("type") == "error":
            print("WebRTC answer nevznikol: "
                  + str((answer_event or {}).get("error", "bez odpovede")))
            client.send_event(room_id, "m.call.reject", {
                "call_id": call_id, "party_id": client.party_id,
                "version": 1})
            return 1
        client.send_event(room_id, "m.call.answer", {
            "call_id": call_id, "party_id": client.party_id,
            "version": 1,
            "answer": {"type": "answer", "sdp": answer_event["sdp"]},
            "capabilities": {"m.call.transferee": False,
                             "m.call.dtmf": False}})
        print("Prijaté, spája sa zvuk.")
        print(matrix_call_loop(client, helper, room_id, call_id,
                               timeout=a.call_timeout))
        return 0
    except (MatrixError, BackendUnavailable, KeyboardInterrupt) as e:
        print(str(e) or "Čakanie skončilo."); return 1
    finally:
        helper.close()

def jami_call_run(a):
    backend = JamiBackend()
    try:
        if a.call_list:
            calls = backend.call_list()
            if not calls:
                print("Žiadne Jami hovory.")
            for call_id in calls:
                details = backend.call_details(call_id)
                print(f"{call_id}  {details.get('PEER_NUMBER', '')}  "
                      f"{details.get('CALL_STATE', '')}")
            return 0
        if a.call_listen:
            print("Čakám na Jami hovor. Ctrl+C skončí čakanie.")
            call = None
            deadline = time.time() + a.call_timeout
            while time.time() < deadline and not call:
                for event in backend.listen_events(
                        seconds=min(10, deadline - time.time())):
                    if event.get("type") == "incoming":
                        call = CallSession(
                            event.get("peer", ""), state="zvoní",
                            protocol="jami",
                            backend_call_id=event.get("call_id", ""),
                            direction="prichádzajúci")
                        break
            if not call:
                print("Hovor neprišiel.")
                return 1
            print(f"Prichádzajúci Jami hovor od {call.contact}, "
                  f"ID {call.backend_call_id}.")
            if not a.call_accept:
                answer = input(
                    "Prijať? a áno, r odmietnuť: ").strip().lower()
                if answer != "a":
                    backend.reject_call(call.backend_call_id)
                    print("Odmietnuté.")
                    return 0
            call = backend.accept_call(call.backend_call_id)
            print("Prijaté, spája sa zvuk cez jamid.")
            return jami_call_loop(backend, call, a.call_timeout)
        if a.call_accept_id:
            call = backend.accept_call(a.call_accept_id)
            print("Prijaté, spája sa zvuk cez jamid.")
            return jami_call_loop(backend, call, a.call_timeout)
        if a.call_reject_id:
            backend.reject_call(a.call_reject_id)
            print("Odmietnuté.")
            return 0
        if a.call_hangup_id:
            backend.hangup_call(a.call_hangup_id)
            print("Zavesené.")
            return 0
        if a.call_mute_id or a.call_unmute_id:
            backend.set_muted(a.call_mute_id or a.call_unmute_id,
                              bool(a.call_mute_id))
            print("Mikrofón " + ("stlmený." if a.call_mute_id
                                 else "zapnutý."))
            return 0
        contact = Contact(a.call_to, a.call_to
                          if valid_jami_id(a.call_to) else "")
        call = backend.place_call(contact)
        print(f"Volám cez Jami na {a.call_to}, ID {call.backend_call_id}.")
        return jami_call_loop(backend, call, a.call_timeout)
    except (BackendUnavailable, ValueError, KeyboardInterrupt) as e:
        print(str(e) or "Čakanie skončilo."); return 1

def jami_call_loop(backend, call, timeout=120):
    muted, connected = False, call.state == "spojené"
    deadline = None if connected else time.time() + timeout
    print("Ovládanie: m stlmiť, h zavesiť.")
    while True:
        details = backend.call_details(call.backend_call_id)
        state = str(details.get("CALL_STATE", "")).upper()
        if state in ("CURRENT", "CONNECTED") and not connected:
            connected = True
            print("Spojené. Hovor beží, len zvuk.")
        if state in ("OVER", "FAILURE", "BUSY", "PEER_BUSY",
                     "HUNGUP", "INACTIVE"):
            print(f"Hovor skončil, stav jamid {state}.")
            return 0
        key = stdin_key(timeout=0.5)
        if key == "m":
            muted = not muted
            backend.set_muted(call.backend_call_id, muted)
            print("Mikrofón " + ("stlmený." if muted else "zapnutý."))
        elif key in ("h", "q"):
            backend.hangup_call(call.backend_call_id)
            print("Zavesené.")
            return 0
        if not connected and deadline and time.time() > deadline:
            backend.hangup_call(call.backend_call_id)
            print("Druhá strana neodpovedala včas, zavesené.")
            return 1

def call_run(a):
    if a.call_capabilities:
        try:
            if a.call_json:
                rows = [call_capability(a.protocol)] if a.protocol else list(
                    CALL_CAPABILITIES.values())
                print(json.dumps([row.as_dict() for row in rows],
                                 ensure_ascii=False, indent=2))
            else:
                print(render_call_capabilities(a.protocol))
            return 0
        except CallUnsupported as e:
            print(str(e)); return 1
    try:
        cap = call_capability(a.protocol or "jami")
    except CallUnsupported as e:
        print(str(e)); return 1
    if a.call_list and cap.protocol != "jami":
        print(f"{cap.label}: zoznam hovorov pinK.chat nemá. {cap.reason}")
        return 1
    control_ids = [a.call_accept_id, a.call_reject_id, a.call_hangup_id,
                   a.call_mute_id, a.call_unmute_id]
    if any(control_ids) and cap.protocol != "jami":
        print(f"{cap.label}: ovládanie podľa ID má len Jami, ostatné "
              "protokoly sa ovládajú v bežiacom hovore klávesami m a h.")
        return 1
    if cap.protocol == "jami":
        return jami_call_run(a)
    if cap.protocol == "delta":
        return delta_call_listen(a) if a.call_listen else delta_call_outgoing(a)
    if cap.protocol == "simplex":
        return (simplex_call_listen(a) if a.call_listen
                else simplex_call_outgoing(a))
    if cap.protocol == "matrix":
        return (matrix_call_listen(a) if a.call_listen
                else matrix_call_outgoing(a))
    print(f"{cap.label}: hovor v pinK.chat zatiaľ nejde. {cap.reason}")
    if cap.requirements:
        print(f"Potrebuje: {cap.requirements}.")
    return 1

# ---------- jednotné menu všetkých protokolov ----------
# Jeden zoznam kontaktov, protokol vždy v zátvorke za menom. Kde konto
# alebo backend na tomto stroji ešte nie je, menu ukáže riadok
# nastavenia s presnou akciou na Enter. Nič sa nepredstiera: kontakt
# z cudzieho backendu na optiplexe sa vo virtuálke nevymýšľa.

SETUP_ROWS = {
    "jami": ("Jami účet", "jamid vo virtuálke zatiaľ nie je",
             "Enter: návod a pridanie Jami kontaktu"),
    "signal": ("Signal účet", "prepojené zariadenie beží na optiplexe",
               "Enter: návod na prepojenie cez QR"),
    "whatsapp": ("WhatsApp účet", "prepojené zariadenie beží na optiplexe",
                 "Enter: návod na prepojenie cez QR"),
    "matrix": ("Matrix účet", "konto zatiaľ nie je nastavené",
               "Enter: návod, gomuks alebo token"),
    "xmpp": ("XMPP účet", "heslo sa neukladá, zadáva sa skryto",
             "Enter: prihlásiť a pridať kontakt"),
    "mastodon": ("Mastodon účet", "konto zatiaľ nie je nastavené",
                 "Enter: OAuth nastavenie"),
    "bluesky": ("Bluesky účet", "konto zatiaľ nie je nastavené",
                "Enter: app password nastavenie"),
    "simplex": ("SimpleX profil", "simplex-chat tu zatiaľ nebeží",
                "Enter: návod na pozvánku cez QR"),
    "delta": ("Delta Chat účet", "konto tu zatiaľ nie je",
              "Enter: vytvoriť konto a pozvánku"),
    "briar": ("Briar účet", "briar-headless tu zatiaľ nebeží",
              "Enter: návod na prepojenie cez QR"),
}

def _setup_contact(protocol):
    name, status, last = SETUP_ROWS[protocol]
    return Contact(name, status="nastaviť", last=last, protocol=protocol,
                   detail=status, action=f"setup:{protocol}")

def _dedupe_contacts(rows):
    seen, out = set(), []
    for c in rows:
        if c.key in seen:
            continue
        seen.add(c.key)
        out.append(c)
    return out

# ---------- trvalé počúvanie všetkých protokolov ----------
# Instant messaging znamená, že správa príde do otvoreného menu
# alebo chatu sama, bez klávesy r a bez znovuotvorenia. Každý
# nastavený protokol preto drží vlastné vlákno: trvalé spojenie,
# kde ho protokol vie (PNKX, XMPP, Matrix sync, SimpleX, Delta
# Chat, Jami, Signal), a krátke opakovanie dotazu tam, kde stream
# nie je (Mastodon, Bluesky, Briar, WhatsApp log). Vlákna nikdy
# nepíšu do Store, udalosti idú cez frontu a hlavné vlákno ich
# zapíše a vykreslí do 100 ms. Protokol bez konta na tomto stroji
# nepočúva a menu to hovorí nahlas riadkom nastavenia, nič sa
# nepredstiera.

def live_parse_signal(line):
    """Riadok JSON zo signal-cli receive na udalosť, inak None."""
    try:
        data = json.loads(line)
    except (ValueError, TypeError):
        return None
    env = data.get("envelope") or data
    source = (env.get("sourceName") or env.get("sourceUsername")
              or env.get("source") or "")
    msg = env.get("dataMessage") or {}
    sync = (env.get("syncMessage") or {}).get("sentMessage") or {}
    text = msg.get("message") or sync.get("message") or ""
    if not text:
        return None
    return {"protocol": "signal", "name": source or "Signal",
            "address": env.get("source") or source, "text": text,
            "own": bool(sync and not msg)}

def live_parse_whatsapp(line):
    """Riadok z messages.log whatsmeow klienta na udalosť."""
    match = re.search(r"od=(\S+) chat=(\S+) vlastna=(\w+) text=(.*)$",
                      line or "")
    if not match:
        return None
    sender, chat, own, text = match.groups()
    return {"protocol": "whatsapp", "name": sender.split("@")[0],
            "address": chat, "text": text, "own": own == "true"}

def live_parse_matrix(event, own=""):
    if (event or {}).get("type") != "m.room.message":
        return None
    content = event.get("content") or {}
    text = content.get("body") or ""
    sender = event.get("sender") or ""
    if not text or content.get("msgtype") not in ("m.text", "m.notice",
                                                   None):
        return None
    return {"protocol": "matrix",
            "name": sender.lstrip("@").split(":")[0] or "Matrix",
            "address": event.get("_room_id") or sender,
            "text": text, "own": bool(own and sender == own)}

def live_parse_jami(line):
    """Udalosť z gdbus monitor ConfigurationManager."""
    text = line or ""
    if "swarmMessageReceived" not in text and "messageReceived" not in text:
        return None
    strings = re.findall(r"'([^']*)'", text)
    conversation = strings[1] if len(strings) > 1 else ""
    return {"protocol": "jami", "name": "Jami",
            "address": conversation, "text": "nová správa cez Jami",
            "own": False, "notice_only": True}

def live_parse_simplex(message):
    resp = (message or {}).get("resp") or {}
    if resp.get("type") != "newChatItems":
        return []
    out = []
    for item in resp.get("chatItems", []) or []:
        chat = item.get("chatInfo") or {}
        contact = chat.get("contact") or {}
        profile = contact.get("profile") or {}
        name = (contact.get("localDisplayName")
                or profile.get("displayName") or "SimpleX")
        chat_item = item.get("chatItem") or {}
        direction = (chat_item.get("chatDir") or {}).get("type", "")
        content = chat_item.get("content") or {}
        text = (content.get("msgContent") or {}).get("text", "")
        if text and direction != "directSnd":
            out.append({"protocol": "simplex", "name": name,
                        "address": name, "text": text, "own": False})
    return out

class LiveHub:
    """Trvalé počúvanie všetkých nastavených protokolov naraz."""
    def __init__(self, store, pnkx_live=None, poll_interval=3.0,
                 clients=None):
        self.store = store
        self.pnkx_live = pnkx_live
        self.poll_interval = poll_interval
        self.overrides = clients or {}
        self.clients = {}
        self.rows = {}
        self.status = {}
        self._queue = queue.Queue()
        self._stop = threading.Event()
        self._threads = []
        self._procs = []
        self._seen = {}
        self._own = {}

    # -- pomocné --
    def _emit(self, event):
        if event:
            self._queue.put(event)
    def _error(self, protocol, text):
        self.status[protocol] = "chyba: " + str(text)[:70]
        self._queue.put({"protocol": protocol, "error": str(text)})
    def _thread(self, protocol, fn):
        thread = threading.Thread(target=self._guard, args=(protocol, fn),
                                  daemon=True, name=f"pinkchat-{protocol}")
        thread.start()
        self._threads.append(thread)
    def _guard(self, protocol, fn):
        try:
            fn()
        except Exception as e:
            if not self._stop.is_set():
                self._error(protocol, e)
    def _wait(self, seconds=None):
        return self._stop.wait(
            self.poll_interval if seconds is None else seconds)
    def poll(self):
        events = []
        while True:
            try:
                events.append(self._queue.get_nowait())
            except queue.Empty:
                return events
    def status_lines(self):
        return [f"{PROTOCOL_LABELS[p]}: {self.status.get(p, 'neznámy stav')}"
                for p in PROTOCOL_ORDER]
    def close(self):
        self._stop.set()
        for proc in self._procs:
            try:
                proc.terminate()
            except Exception:
                pass
        for client in self.clients.values():
            close = getattr(client, "close", None)
            if close:
                try:
                    close()
                except Exception:
                    pass

    # -- štart podľa toho, čo je na tomto stroji nastavené --
    def start(self):
        self._start_pnkx()
        self._start_jami()
        self._start_signal()
        self._start_whatsapp()
        self._start_matrix()
        self._start_xmpp()
        self._start_mastodon()
        self._start_bluesky()
        self._start_simplex()
        self._start_delta()
        self._start_briar()
        return self

    def _start_pnkx(self):
        live = self.pnkx_live
        if live is not None and live.configured:
            self.status["pnkx"] = "počúva, trvalé spojenie"
        else:
            self.status["pnkx"] = "čaká na nastavenie konta"

    def _start_jami(self):
        backend = self.overrides.get("jami") or JamiBackend()
        if backend.available() and backend.account_id \
                and shutil.which("gdbus"):
            self.clients["jami"] = backend
            self.status["jami"] = "počúva, gdbus monitor"
            self._thread("jami", lambda: self._jami_loop(backend))
        else:
            self.status["jami"] = "čaká: " + backend.status()
    def _jami_loop(self, backend):
        cmd = ["gdbus", "monitor", "--session", "--dest", "cx.ring.Ring",
               "--object-path", "/cx/ring/Ring/ConfigurationManager"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        self._procs.append(proc)
        for line in proc.stdout:
            if self._stop.is_set():
                break
            self._emit(live_parse_jami(line))

    def _start_signal(self):
        account = os.environ.get("PINKCHAT_SIGNAL_ACCOUNT", "")
        cli = shutil.which(os.environ.get("PINKCHAT_SIGNAL_CLI",
                                          "signal-cli"))
        if cli and account:
            self.status["signal"] = "počúva, signal-cli receive"
            self._thread("signal", lambda: self._signal_loop(cli, account))
        else:
            self.status["signal"] = ("čaká na signal-cli a "
                                     "PINKCHAT_SIGNAL_ACCOUNT")
    def _signal_loop(self, cli, account):
        while not self._stop.is_set():
            proc = subprocess.Popen(
                [cli, "-a", account, "-o", "json", "receive",
                 "--timeout", "-1"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True)
            self._procs.append(proc)
            for line in proc.stdout:
                if self._stop.is_set():
                    break
                self._emit(live_parse_signal(line))
            if not self._stop.is_set():
                self._wait(5)

    def _start_whatsapp(self):
        log = os.environ.get("PINKCHAT_WHATSAPP_LOG", "")
        if log and Path(log).exists():
            self.status["whatsapp"] = "počúva, whatsmeow log"
            self._thread("whatsapp", lambda: self._whatsapp_loop(log))
        else:
            self.status["whatsapp"] = ("čaká na whatsmeow klienta a "
                                       "PINKCHAT_WHATSAPP_LOG")
    def _whatsapp_loop(self, log):
        with open(log, encoding="utf-8", errors="ignore") as f:
            f.seek(0, os.SEEK_END)
            while not self._stop.is_set():
                line = f.readline()
                if line:
                    self._emit(live_parse_whatsapp(line.strip()))
                else:
                    self._wait(0.5)

    def _start_matrix(self):
        client = self.overrides.get("matrix") or MatrixCallClient()
        if getattr(client, "token", ""):
            self.clients["matrix"] = client
            self.status["matrix"] = "počúva, Matrix sync"
            self._thread("matrix", lambda: self._matrix_loop(client))
        else:
            self.status["matrix"] = "čaká na Matrix token"
    def _matrix_loop(self, client):
        try:
            self._own["matrix"] = client.whoami().get("user_id", "")
        except Exception:
            pass
        client.prime_sync()
        while not self._stop.is_set():
            for event in client.sync_once(25000):
                self._emit(live_parse_matrix(event,
                                             self._own.get("matrix", "")))

    def _start_xmpp(self):
        password = os.environ.get("PINKCHAT_XMPP_PASSWORD", "") \
            or _xmpp_password_cache
        if password:
            self.status["xmpp"] = "počúva, trvalý XMPP stream"
            self._thread("xmpp", lambda: self._xmpp_loop(password))
        else:
            self.status["xmpp"] = "čaká na heslo, Enter na riadku XMPP"
    def _xmpp_loop(self, password):
        jid = os.environ.get("PINKCHAT_XMPP_JID", XMPP_DEFAULT_JID)
        while not self._stop.is_set():
            client = XmppClient(jid, password)
            try:
                client.connect()
                self.clients["xmpp"] = client
                def show(msg):
                    sender = (msg.get("from") or "").split("/")[0]
                    self._emit({"protocol": "xmpp",
                                "name": sender.split("@")[0] or "XMPP",
                                "address": sender,
                                "text": msg.get("body", ""),
                                "own": sender == client.jid})
                client.listen(3600, on_message=show)
            except Exception as e:
                if not self._stop.is_set():
                    self._error("xmpp", e)
                    self._wait(10)
            finally:
                client.close()

    def _mastodon_rows(self, client, convos):
        rows = []
        for convo in convos or []:
            _, text = mastodon_status_row(convo.get("last_status") or {})
            for account in convo.get("accounts", []):
                acct = account.get("acct", "")
                if acct:
                    rows.append(Contact(
                        acct.split("@")[0], status="online", last=text,
                        unread=1 if convo.get("unread") else 0,
                        protocol="mastodon", address=acct,
                        detail=client.instance))
        return _dedupe_contacts(rows)
    def _mastodon_statuses(self, client, convos):
        """Všetky statusy konverzácií vrátane kontextu vlákna.
        GoToSocial v zozname konverzácií ukazuje starý last_status,
        nová správa je až medzi descendants, overené naživo
        2026-12-27. Bez kontextu by instant test neprešiel."""
        out = []
        for convo in (convos or [])[:10]:
            accounts = convo.get("accounts", [])
            address = accounts[0].get("acct", "") if accounts else ""
            last = convo.get("last_status") or {}
            rows = [last] if last else []
            if last.get("id"):
                try:
                    ctx = client._call(
                        "GET", f"/api/v1/statuses/{last['id']}/context")
                    rows += (ctx.get("ancestors", [])
                             + ctx.get("descendants", []))
                except Exception:
                    pass
            for status in rows:
                if status.get("id"):
                    out.append((status, address))
        return out
    def _start_mastodon(self):
        client = self.overrides.get("mastodon")
        if client is None and social_load_session(
                "mastodon").get("access_token"):
            client = mastodon_client_from_args(
                type("A", (), {"mastodon_instance": ""})())
        if not client:
            self.status["mastodon"] = "čaká na nastavenie konta"
            return
        self.clients["mastodon"] = client
        try:
            self._own["mastodon"] = client.verify().get("acct", "")
            convos = client.list_conversations(limit=20)
            self.rows["mastodon"] = self._mastodon_rows(client, convos)
            self._seen["mastodon"] = {
                status.get("id")
                for status, _a in self._mastodon_statuses(client, convos)}
            if not self.rows["mastodon"]:
                self.rows["mastodon"] = [Contact(
                    "Môj účet", status="prihlásený",
                    last="žiadne DM, Enter: napísať na konto",
                    protocol="mastodon", detail=client.instance,
                    action="new:mastodon")]
            self.status["mastodon"] = "počúva, kontrola každé 3 s"
        except Exception as e:
            self.status["mastodon"] = "chyba: " + str(e)[:70]
            self.rows.setdefault("mastodon", [])
        self._thread("mastodon", lambda: self._mastodon_loop(client))
    def _mastodon_loop(self, client):
        while not self._wait():
            try:
                convos = client.list_conversations(limit=20)
            except Exception as e:
                self._error("mastodon", e)
                continue
            self.status["mastodon"] = "počúva, kontrola každé 3 s"
            self.rows["mastodon"] = self._mastodon_rows(client, convos) \
                or self.rows.get("mastodon", [])
            seen = self._seen.setdefault("mastodon", set())
            for status, address in self._mastodon_statuses(client, convos):
                sid = status.get("id")
                if not sid or sid in seen:
                    continue
                seen.add(sid)
                acct, text = mastodon_status_row(status)
                address = address or acct
                if text:
                    self._emit({
                        "protocol": "mastodon",
                        "name": address.split("@")[0],
                        "address": address, "text": text,
                        "own": acct == self._own.get("mastodon")})

    def _bsky_rows(self, client, convos):
        rows = []
        for convo in convos or []:
            title, last, unread = bsky_convo_title(
                convo, client.session.get("did", ""))
            handle = ""
            for member in convo.get("members", []):
                if member.get("did") != client.session.get("did"):
                    handle = member.get("handle", "")
            rows.append(Contact(title, status="online", last=last,
                                unread=unread, protocol="bluesky",
                                address=handle, detail=client.base))
        return rows
    def _start_bluesky(self):
        client = self.overrides.get("bluesky")
        if client is None and social_load_session("bsky").get("accessJwt"):
            client = bsky_client_from_args(type("A", (), {
                "bsky_handle": "", "bsky_pds": ""})())
        if not client:
            self.status["bluesky"] = "čaká na nastavenie konta"
            return
        self.clients["bluesky"] = client
        try:
            client.login()
            social_save_session("bsky", client.session)
            convos = client.list_convos()
            self.rows["bluesky"] = self._bsky_rows(client, convos)
            self._seen["bluesky"] = {
                ((c.get("lastMessage") or {}).get("id")
                 or (c.get("lastMessage") or {}).get("rev"))
                for c in convos or []}
            if not self.rows["bluesky"]:
                self.rows["bluesky"] = [Contact(
                    "Môj účet", status="prihlásený",
                    last="žiadne DM, Enter: napísať na handle",
                    protocol="bluesky", address=client.handle,
                    detail=client.base, action="new:bluesky")]
            self.status["bluesky"] = "počúva, kontrola každé 3 s"
        except Exception as e:
            self.status["bluesky"] = "chyba: " + str(e)[:70]
            self.rows.setdefault("bluesky", [])
        self._thread("bluesky", lambda: self._bluesky_loop(client))
    def _bluesky_loop(self, client):
        while not self._wait():
            try:
                convos = client.list_convos()
            except Exception as e:
                self._error("bluesky", e)
                continue
            self.status["bluesky"] = "počúva, kontrola každé 3 s"
            self.rows["bluesky"] = self._bsky_rows(client, convos) \
                or self.rows.get("bluesky", [])
            seen = self._seen.setdefault("bluesky", set())
            my_did = client.session.get("did", "")
            for convo in convos or []:
                last = convo.get("lastMessage") or {}
                mid = last.get("id") or last.get("rev")
                if not mid or mid in seen:
                    continue
                seen.add(mid)
                title, text, _ = bsky_convo_title(convo, my_did)
                handle = ""
                for member in convo.get("members", []):
                    if member.get("did") != my_did:
                        handle = member.get("handle", "")
                if text:
                    self._emit({
                        "protocol": "bluesky", "name": title,
                        "address": handle, "text": text,
                        "own": (last.get("sender") or {}).get("did")
                        == my_did})

    def _start_simplex(self):
        client = self.overrides.get("simplex")
        if client is None and (os.environ.get("PINKCHAT_SIMPLEX_HOST")
                               or _local_port_open(SIMPLEX_DEFAULT_PORT)):
            client = SimplexClient()
        if not client:
            self.status["simplex"] = "čaká na simplex-chat na tomto stroji"
            return
        self.clients["simplex"] = client
        try:
            self.rows["simplex"] = [
                Contact(name, status="online", last="SimpleX kontakt",
                        protocol="simplex", address=name)
                for name, _cid in simplex_contact_rows(client.contacts())]
            self.status["simplex"] = "počúva, websocket udalosti"
        except Exception as e:
            self.status["simplex"] = "chyba: " + str(e)[:70]
            self.rows.setdefault("simplex", [])
        self._thread("simplex", lambda: self._simplex_loop(client))
    def _simplex_loop(self, client):
        while not self._stop.is_set():
            try:
                message = client.poll_event(timeout=1.0)
            except Exception as e:
                self._error("simplex", e)
                self._wait(5)
                continue
            for event in live_parse_simplex(message):
                self._emit(event)

    def _start_delta(self):
        client = self.overrides.get("delta")
        if client is None:
            accounts = Path(os.environ.get(
                "PINKCHAT_DELTA_ACCOUNTS",
                Path.home() / ".local/share/pinkchat/delta-accounts"))
            if accounts.exists() and shutil.which(os.environ.get(
                    "PINKCHAT_DELTA_RPC", "deltachat-rpc-server")):
                client = DeltaClient()
        if not client:
            self.status["delta"] = "čaká na Delta Chat konto na tomto stroji"
            return
        self.clients["delta"] = client
        try:
            self.rows["delta"] = [
                Contact(name, status="online", last="Delta Chat",
                        protocol="delta", address=name)
                for _cid, name in delta_chat_rows(client.chats())
                if name not in ("Device messages", "Saved messages")]
            client.start_event_pump()
            self.status["delta"] = "počúva, RPC udalosti"
        except Exception as e:
            self.status["delta"] = "chyba: " + str(e)[:70]
            self.rows.setdefault("delta", [])
        self._thread("delta", lambda: self._delta_loop(client))
    def _delta_loop(self, client):
        while not self._stop.is_set():
            try:
                event = client.poll_event(timeout=1.0)
            except Exception as e:
                self._error("delta", e)
                self._wait(5)
                continue
            kind = (event or {}).get("kind") or {}
            if not isinstance(kind, dict) \
                    or kind.get("type") != "IncomingMsg":
                continue
            try:
                accid = client.account_id()
                msgs = client.call("get_messages", accid,
                                   [kind.get("msg_id")]) or {}
                msg = msgs.get(str(kind.get("msg_id"))) or {}
                info = client.call("get_basic_chat_info", accid,
                                   kind.get("chat_id")) or {}
                name = info.get("name") or "Delta Chat"
                if msg.get("text"):
                    self._emit({"protocol": "delta", "name": name,
                                "address": name, "text": msg["text"],
                                "own": False})
            except Exception as e:
                self._error("delta", e)

    def _start_briar(self):
        client = self.overrides.get("briar")
        if client is None:
            token = Path(os.environ.get(
                "PINKCHAT_BRIAR_TOKEN_FILE",
                Path.home() / ".briar/auth_token"))
            if token.exists():
                client = BriarClient()
        if not client:
            self.status["briar"] = "čaká na briar-headless na tomto stroji"
            return
        self.clients["briar"] = client
        try:
            self.rows["briar"] = [
                Contact(name, status="online" if connected else "offline",
                        last="Briar kontakt", unread=unread,
                        protocol="briar", address=name)
                for _cid, name, connected, unread
                in briar_contact_rows(client.contacts())]
            self._seen["briar"] = {
                name: len(client.history(name))
                for _cid, name, _c, _u
                in briar_contact_rows(client.contacts())}
            self.status["briar"] = "počúva, kontrola každé 3 s"
        except Exception as e:
            self.status["briar"] = "chyba: " + str(e)[:70]
            self.rows.setdefault("briar", [])
        self._thread("briar", lambda: self._briar_loop(client))
    def _briar_loop(self, client):
        while not self._wait():
            try:
                contacts = briar_contact_rows(client.contacts())
                self.rows["briar"] = [
                    Contact(name,
                            status="online" if connected else "offline",
                            last="Briar kontakt", unread=unread,
                            protocol="briar", address=name)
                    for _cid, name, connected, unread in contacts]
                seen = self._seen.setdefault("briar", {})
                for _cid, name, _connected, _unread in contacts:
                    history = client.history(name)
                    old = seen.get(name, len(history))
                    for row in history[old:]:
                        if row.startswith("oni: "):
                            self._emit({"protocol": "briar", "name": name,
                                        "address": name,
                                        "text": row[5:], "own": False})
                    seen[name] = len(history)
                self.status["briar"] = "počúva, kontrola každé 3 s"
            except Exception as e:
                self._error("briar", e)


def menu_contacts(store, live=True, pnkx_live=None, live_hub=None):
    """Kontakty do menu: lokálne, živé z nastavených kont a riadky
    nastavenia pre protokoly bez konta na tomto stroji.
    Keď beží trvalá PNKX relácia, menu sa nesmie pripojiť druhýkrát,
    druhé spojenie by prvé odpojilo od správ."""
    by_protocol = {key: [] for key in PROTOCOL_ORDER}
    for c in store.contacts:
        by_protocol.setdefault(c.protocol, []).append(c)

    # PNKX: zakladateľ je vždy v menu. Bez konta Enter nastaví účet,
    # s kontom sa ukáže prítomnosť a offline správy prídu do histórie.
    cfg = pnkx_load_config()
    if cfg.get("name") and cfg.get("token"):
        server = cfg.get("server", PNKX_DEFAULT_SERVER)
        try:
            if pnkx_live is not None:
                # Trvalá relácia drží spojenie, správy aj prítomnosť
                # prichádzajú cez jej poll, tu sa nič nesťahuje.
                online = list(pnkx_live.online)
                queued = []
            else:
                client = (pnkx_client_from_config(cfg, timeout=4)
                          if live else None)
                online = client.who() if client else []
                queued = list(client.queued) if client else []
                if client:
                    client.close()
            for frame in queued:
                if frame.get("type") == "msg" and frame.get("from"):
                    sender = frame["from"]
                    contact = store.find(sender, "pnkx")
                    if not contact:
                        contact = store.add_contact(
                            sender, protocol="pnkx",
                            address=f"{sender}@{server}")
                        by_protocol["pnkx"].append(contact)
                    store.add_message(contact, Message(
                        sender, frame.get("text", ""), now_hm(), "prijatá"))
                    contact.unread += 1
            known = {c.address.split("@")[0].lower()
                     for c in by_protocol["pnkx"]}
            for name in online:
                if name != cfg["name"] and name.lower() not in known:
                    by_protocol["pnkx"].append(Contact(
                        name, status="online", last="online na PNKX",
                        protocol="pnkx", address=f"{name}@{server}"))
            for c in by_protocol["pnkx"]:
                other = c.address.split("@")[0].lower()
                c.status = "online" if other in online else "offline"
                if not c.last:
                    c.last = f"účet {cfg['name']}@{server}"
            if not by_protocol["pnkx"]:
                pnkx_first_contact(store, cfg["name"], server)
                by_protocol["pnkx"] = [c for c in store.contacts
                                       if c.protocol == "pnkx"]
        except PnkxError as e:
            by_protocol["pnkx"].append(Contact(
                "PNKX účet", status="chyba", last=str(e)[:60],
                protocol="pnkx", detail=str(e), action="setup:pnkx"))
    else:
        by_protocol["pnkx"].append(Contact(
            "Matúš", status="nastaviť",
            last="Enter: prihlásiť tokenom alebo registrovať",
            protocol="pnkx", address=f"{PNKX_FOUNDER}@{PNKX_DEFAULT_SERVER}",
            detail="zakladateľ pinK.chat, účet zatiaľ nie je nastavený",
            action="setup:pnkx"))

    # Mastodon a Bluesky: len keď je relácia na tomto stroji.
    # Keď beží LiveHub, riadky drží on a menu sa nepýta druhýkrát.
    if live_hub is not None:
        for protocol in ("mastodon", "bluesky", "simplex", "delta",
                         "briar"):
            by_protocol[protocol].extend(live_hub.rows.get(protocol, []))
    if live_hub is None and social_load_session("mastodon").get("access_token"):
        try:
            client = mastodon_client_from_args(
                type("A", (), {"mastodon_instance": ""})())
            rows = []
            if live:
                for convo in client.list_conversations(limit=20) or []:
                    _, text = mastodon_status_row(
                        convo.get("last_status") or {})
                    for account in convo.get("accounts", []):
                        acct = account.get("acct", "")
                        if acct:
                            rows.append(Contact(
                                acct.split("@")[0], status="online",
                                last=text, unread=1 if convo.get("unread") else 0,
                                protocol="mastodon", address=acct,
                                detail=client.instance))
            by_protocol["mastodon"].extend(_dedupe_contacts(rows))
            if not by_protocol["mastodon"]:
                by_protocol["mastodon"].append(Contact(
                    "Môj účet", status="prihlásený",
                    last="žiadne DM, Enter: napísať na konto",
                    protocol="mastodon", detail=client.instance,
                    action="new:mastodon"))
        except Exception as e:
            by_protocol["mastodon"].append(Contact(
                "Mastodon účet", status="chyba", last=str(e)[:60],
                protocol="mastodon", detail=str(e), action="setup:mastodon"))

    if live_hub is None and social_load_session("bsky").get("accessJwt"):
        try:
            client = bsky_client_from_args(type("A", (), {
                "bsky_handle": "", "bsky_pds": ""})())
            rows = []
            if live:
                client.login()
                social_save_session("bsky", client.session)
                for convo in client.list_convos():
                    title, last, unread = bsky_convo_title(
                        convo, client.session.get("did", ""))
                    handle = ""
                    for member in convo.get("members", []):
                        if member.get("did") != client.session.get("did"):
                            handle = member.get("handle", "")
                    rows.append(Contact(
                        title, status="online", last=last, unread=unread,
                        protocol="bluesky", address=handle,
                        detail=client.base))
            by_protocol["bluesky"].extend(rows)
            if not by_protocol["bluesky"]:
                by_protocol["bluesky"].append(Contact(
                    "Môj účet", status="prihlásený",
                    last="žiadne DM, Enter: napísať na handle",
                    protocol="bluesky",
                    address=client.handle, detail=client.base,
                    action="new:bluesky"))
        except Exception as e:
            by_protocol["bluesky"].append(Contact(
                "Bluesky účet", status="chyba", last=str(e)[:60],
                protocol="bluesky", detail=str(e), action="setup:bluesky"))

    # SimpleX, Delta a Briar len keď ich lokálny backend naozaj beží.
    if live_hub is None and live and (os.environ.get("PINKCHAT_SIMPLEX_HOST")
                 or _local_port_open(SIMPLEX_DEFAULT_PORT)):
        try:
            client = SimplexClient()
            rows = [Contact(name, status="online", last="SimpleX kontakt",
                            protocol="simplex", address=name)
                    for name, _cid in simplex_contact_rows(client.contacts())]
            by_protocol["simplex"].extend(rows)
        except Exception:
            pass
    delta_accounts = Path(os.environ.get(
        "PINKCHAT_DELTA_ACCOUNTS",
        Path.home() / ".local/share/pinkchat/delta-accounts"))
    if live_hub is None and live and delta_accounts.exists() and shutil.which(
            os.environ.get("PINKCHAT_DELTA_RPC", "deltachat-rpc-server")):
        try:
            client = DeltaClient()
            try:
                rows = [Contact(name, status="online", last="Delta Chat",
                                protocol="delta", address=name)
                        for _cid, name in delta_chat_rows(client.chats())
                        if name not in ("Device messages", "Saved messages")]
                by_protocol["delta"].extend(rows)
            finally:
                client.close()
        except Exception:
            pass
    briar_token = Path(os.environ.get(
        "PINKCHAT_BRIAR_TOKEN_FILE", Path.home() / ".briar/auth_token"))
    if live_hub is None and live and briar_token.exists():
        try:
            client = BriarClient()
            rows = [Contact(name, status="online" if connected else "offline",
                            last="Briar kontakt", unread=unread,
                            protocol="briar", address=name)
                    for _cid, name, connected, unread
                    in briar_contact_rows(client.contacts())]
            by_protocol["briar"].extend(rows)
        except Exception:
            pass

    out = []
    for protocol in PROTOCOL_ORDER:
        rows = _dedupe_contacts(by_protocol.get(protocol, []))
        if rows:
            out.extend(rows)
        elif protocol != "pnkx":
            out.append(_setup_contact(protocol))
    return out

def _local_port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False

_xmpp_password_cache = ""

def send_menu_message(store, contact, text, jami_backend=None, live_hub=None):
    """Odošle správu podľa protokolu kontaktu. Bez backendu čestná
    chyba, žiadna vymyslená fronta okrem Jami lokálnej fronty."""
    global _xmpp_password_cache
    protocol = contact.protocol
    try:
        if protocol == "pnkx":
            if contact.action:
                raise BackendUnavailable(
                    "Najprv nastav PNKX účet cez Enter na kontakte "
                    "Matúš (PNKX), alebo pinkchat --pnkx-setup.")
            client = pnkx_client_from_config(timeout=6)
            try:
                ack = client.send_message(contact.address or contact.name,
                                          text)
            finally:
                client.close()
            state = ("doručená cez PNKX" if ack.get("delivered")
                     else "vo fronte na PNKX serveri")
            return Message("ja", text, now_hm(), state)
        if protocol == "mastodon":
            client = mastodon_client_from_args(
                type("A", (), {"mastodon_instance": ""})())
            client.send_message(contact.address or contact.name, text)
            return Message("ja", text, now_hm(), "odoslaná cez Mastodon DM")
        if protocol == "bluesky":
            client = bsky_client_from_args(type("A", (), {
                "bsky_handle": "", "bsky_pds": ""})())
            client.login()
            social_save_session("bsky", client.session)
            client.send_message(contact.address or contact.name, text)
            return Message("ja", text, now_hm(), "odoslaná cez Bluesky DM")
        if protocol == "xmpp":
            hub_client = (live_hub.clients.get("xmpp")
                          if live_hub else None)
            if hub_client is not None:
                hub_client.send_message(contact.address, text)
                return Message("ja", text, now_hm(), "odoslaná cez XMPP")
            if not _xmpp_password_cache:
                _xmpp_password_cache = xmpp_password()
            client = XmppClient(
                os.environ.get("PINKCHAT_XMPP_JID", XMPP_DEFAULT_JID),
                _xmpp_password_cache)
            client.connect()
            try:
                client.send_message(contact.address, text)
            finally:
                client.close()
            return Message("ja", text, now_hm(), "odoslaná cez XMPP")
        if protocol == "simplex":
            client = (live_hub.clients.get("simplex") if live_hub
                      else None) or SimplexClient()
            client.send_message(contact.address or contact.name, text)
            return Message("ja", text, now_hm(), "odoslaná cez SimpleX")
        if protocol == "delta":
            hub_client = (live_hub.clients.get("delta")
                          if live_hub else None)
            if hub_client is not None:
                hub_client.send_message(contact.address or contact.name,
                                        text)
            else:
                client = DeltaClient()
                try:
                    client.send_message(contact.address or contact.name,
                                        text)
                finally:
                    client.close()
            return Message("ja", text, now_hm(), "odoslaná cez Delta Chat")
        if protocol == "briar":
            client = (live_hub.clients.get("briar") if live_hub
                      else None) or BriarClient()
            client.send_message(contact.address or contact.name, text)
            return Message("ja", text, now_hm(), "odoslaná cez Briar")
        if protocol == "signal":
            account = os.environ.get("PINKCHAT_SIGNAL_ACCOUNT", "")
            cli = shutil.which(os.environ.get("PINKCHAT_SIGNAL_CLI",
                                              "signal-cli"))
            if not cli or not account:
                raise BackendUnavailable(
                    "Signal backend na tomto stroji zatiaľ nie je, "
                    "chýba signal-cli alebo PINKCHAT_SIGNAL_ACCOUNT.")
            target = contact.address or contact.name
            args = [cli, "-a", account, "send", "-m", text]
            args += (["-u", target] if not target.startswith("+")
                     else [target])
            result = subprocess.run(args, capture_output=True,
                                    text=True, timeout=60)
            if result.returncode != 0:
                raise BackendUnavailable(
                    "signal-cli odmietlo správu: "
                    + (result.stderr.strip() or result.stdout.strip()))
            return Message("ja", text, now_hm(), "odoslaná cez Signal")
        if protocol == "matrix":
            client = (live_hub.clients.get("matrix") if live_hub
                      else None) or MatrixCallClient()
            if not getattr(client, "token", ""):
                raise BackendUnavailable(
                    "Matrix token zatiaľ nie je nastavený, "
                    "PINKCHAT_MATRIX_TOKEN alebo súbor s tokenom.")
            room = contact.address or ""
            if not room.startswith("!"):
                raise BackendUnavailable(
                    "Matrix kontakt nemá ID miestnosti, správa "
                    "z menu zatiaľ nejde.")
            client.send_event(room, "m.room.message",
                              {"msgtype": "m.text", "body": text})
            return Message("ja", text, now_hm(), "odoslaná cez Matrix")
        if protocol == "jami":
            backend = jami_backend or JamiBackend()
            try:
                return backend.send_message(contact, text)
            except BackendUnavailable as e:
                msg = LocalBackend().send_message(contact, text)
                msg.state = "vo fronte, " + str(e)
                return msg
    except BackendUnavailable:
        raise
    except Exception as e:
        raise BackendUnavailable(str(e))
    raise BackendUnavailable(
        f"{PROTOCOL_LABELS.get(protocol, protocol)} backend na tomto "
        "stroji zatiaľ nie je. Kontakt je v menu, odoslanie "
        "z virtuálky ešte nejde, pozri návod cez Enter na riadku "
        "nastavenia.")

def menu_setup_action(store, contact):
    """Akcia na Enter pre riadok nastavenia. Beží mimo raw režimu."""
    action = contact.action or ""
    protocol = contact.protocol
    try:
        if action == "setup:pnkx":
            return pnkx_setup(store)
        if action == "setup:mastodon":
            return mastodon_run(type("A", (), {
                "mastodon_setup": True, "mastodon_check": False,
                "mastodon_list": False, "mastodon_send": None,
                "mastodon_history": False, "mastodon_instance": "",
                "to": None})())
        if action == "setup:bluesky":
            return bsky_run(type("A", (), {
                "bsky_setup": True, "bsky_check": False,
                "bsky_list": False, "bsky_send": None,
                "bsky_history": False, "bsky_handle": "",
                "bsky_pds": "", "to": None})())
        if action == "new:mastodon":
            who = input("Komu napísať, konto@inštancia: ").strip()
            if who:
                store.add_contact(who.split("@")[0], protocol="mastodon",
                                  address=who)
            return 0
        if action == "new:bluesky":
            who = input("Komu napísať, Bluesky handle: ").strip().lstrip("@")
            if who:
                store.add_contact(who, protocol="bluesky", address=who)
            return 0
        if action == "setup:xmpp":
            global _xmpp_password_cache
            jid = input(f"Tvoje XMPP JID [{XMPP_DEFAULT_JID}]: ").strip() \
                or XMPP_DEFAULT_JID
            _xmpp_password_cache = getpass.getpass(
                "Heslo k XMPP kontu (nezobrazí sa, neukladá sa): ")
            client = XmppClient(jid, _xmpp_password_cache)
            bound = client.connect()
            client.close()
            print(f"XMPP prihlásenie funguje: {bound}")
            who = input("Prvý kontakt, JID: ").strip()
            if who:
                store.add_contact(who.split("@")[0], protocol="xmpp",
                                  address=who)
            return 0
        if action == "setup:delta":
            return delta_run(type("A", (), {
                "delta_setup": True, "delta_check": False,
                "delta_invite": False, "delta_list": False,
                "delta_send": None, "delta_history": False,
                "delta_listen": False, "delta_relay": "",
                "delta_timeout": 60, "to": None})())
    except Exception as e:
        print(f"Nastavenie zlyhalo: {e}")
        return 1
    hints = {
        "jami": "Jami: jamid vo virtuálke zatiaľ nie je, Alpine balíček "
                "jami-daemon neexistuje. Kontakt pridáš cez a v menu, "
                "alebo pinkchat --add-contact Otec --jami-id <40 hex>. "
                "Odoslanie beží cez jamid na optiplexe.",
        "signal": "Signal: prepojenie je cez QR kód v mobile, "
                  "Nastavenia, Prepojené zariadenia. Backend signal-cli "
                  "beží na optiplexe, vo virtuálke zatiaľ nie je.",
        "whatsapp": "WhatsApp: prepojenie je cez QR kód v mobile, "
                    "Nastavenia, Prepojené zariadenia. Backend whatsmeow "
                    "beží na optiplexe, vo virtuálke zatiaľ nie je. "
                    "Je to neoficiálny klient, riziko obmedzenia konta "
                    "existuje.",
        "matrix": "Matrix: vo virtuálke je gomuks, príkaz gomuks. "
                  "Homeserver https://matrix.kacmar.online:8448 vrátane "
                  "portu. pinK.chat hovor potrebuje token v "
                  "PINKCHAT_MATRIX_TOKEN.",
        "simplex": "SimpleX: pozvánku vytvorí pinkchat --simplex-invite "
                   "tam, kde beží simplex-chat, teraz na optiplexe. "
                   "Druhá strana len naskenuje QR kód.",
        "briar": "Briar: obe strany si vymenia briar:// odkaz cez QR "
                 "kód. briar-headless beží na optiplexe, na Alpine "
                 "a 256 MB RAM zatiaľ nepatrí.",
    }
    print(hints.get(protocol, contact.detail or "Zatiaľ bez návodu."))
    return 0


# ---------- obrazovky 80x25 ----------
def header(view, title):
    now = datetime.now()
    right = f"{DAYS_SK[now.weekday()]} {now.day}.{now.month}.  {now:%H:%M}"
    tabs = {"kontakty": "[ Kontakty ]   Chat    Hovor",
            "chat": "  Kontakty   [ Chat ]    Hovor",
            "hovor": "  Kontakty    Chat    [ Hovor ]"}[view]
    return [line(pad(f"|°> pinK.chat   {title}", 80 - len(right)) + right),
            line("─" * 80),
            line(f"{tabs}        / hľadať    ? pomoc    q koniec"), line()]

def footer(lines, foot):
    out = [line(x) for x in lines]
    while len(out) < 23: out.append(line())
    return out[:23] + [line(foot[0]), line(foot[1] if len(foot) > 1 else "")]

def render_contacts(store, selected=0, contacts=None):
    rows = contacts if contacts is not None else getattr(
        store, "menu_rows", store.contacts)
    body = header("kontakty", "kontakty všetkých protokolov")
    body += [line("     meno (protokol)         stav       posledná správa"),
             line("  " + "─" * 74)]
    start = 0
    if len(rows) > 13:
        start = min(max(0, selected - 6), len(rows) - 13)
    for i, c in enumerate(rows[start:start + 13], start=start):
        mark = "▶" if i == selected else " "
        dot = "●" if c.status in ("online", "nerušiť", "prihlásený") else "○"
        unread = f" {c.unread}" if c.unread else ""
        row = (f"{mark} {dot} {pad(clip(c.label, 26), 26)} "
               f"{pad(clip(c.status, 10), 10)} {clip(c.last, 32)}{unread}")
        body.append(line(C.pink(row) if i == selected else row))
    if rows:
        c = rows[min(selected, len(rows) - 1)]
        detail = c.detail or c.address or fingerprint(c.jami_id)
        body += box("vybraný kontakt", [
            f"{c.label}   {c.status}   {detail}",
            "Enter chat alebo nastavenie, c hovor, f filter protokolu."])
    return footer(body, ["j/k pohyb   Enter chat/nastavenie   c hovor   a pridať   f filter",
                         "/ hľadať   r obnoviť   ? pomoc   q koniec"])

def render_chat(store, contact, draft=""):
    body = header("chat", f"chat s {contact.label}")
    body += [line(f"  {contact.label}   "
                  f"{'●' if contact.status == 'online' else '○'} "
                  f"{contact.status}   {contact.address or contact.detail}"),
             line("  " + "─" * 74)]
    messages = store.messages_for(contact)
    if not messages and contact.last and not contact.action:
        body.append(line(f"  posledná: {clip(contact.last, 68)}"))
    for m in messages[-10:]:
        body.append(line(f"  {m.at}  {pad(m.who + ':', 6)} {clip(m.text, 62)}"))
    notice = getattr(store, "notice", "")
    if notice:
        body.append(line("  " + clip(notice, 76)))
    body += [line()] + box("správa", [
        "> " + (draft[-70:] + "▌" if draft
                else "Napíš správu a stlač Enter")])
    return footer(body, ["Enter poslať   Esc kontakty   správy chodia okamžite",
                         "počúvanie všetkých protokolov beží, kým je pinkchat spustený"])

def render_call(call, quality="", latency_ms=0):
    eq = "▁ ▃ ▅ ▇ █ ▇ ▅ ▃ ▁ ▃ ▅ ▇ █ ▇ ▅ ▃ ▁"
    quality = quality or call.quality or "nemeraná"
    latency = latency_ms or call.latency_ms
    latency_text = f"{latency} ms" if latency else "nemerané"
    body = header("hovor", "hovor")
    body += [line(), line(" " * 30 + call.contact),
             line(f"                    ● {call.state}   {call.protocol}   {call.duration()}"),
             line(f"                    šifrovanie: {call.encryption}"),
             line(), line("              " + C.mint(eq)), line("              " + C.mint(eq[::-1])),
             line(),
             line(f"        mikrofón     {'stlmený' if call.muted else 'zapnutý'}        reproduktor   {call.volume} %"),
             line(f"        kvalita      {quality}           oneskorenie   {latency_text}"),
             line("        video        nie, pinK.chat je len zvuk"),
             line("        prepis       " + ("zapnutý so súhlasom oboch" if call.transcript_allowed
                                            else "vypnutý, zapne sa len so súhlasom oboch")),
             line()] + box("hovor prebieha", ["m stlmiť    +/- hlasitosť    t prepis    h zavesiť"])
    return footer(body, ["m stlmiť   +/- hlasitosť   t prepis so súhlasom   h zavesiť",
                         "Esc späť do chatu, hovor beží ďalej   q koniec po zavesení"])

def box(title, rows):
    head = f"┌─ {title} "
    out = [line(head + "─" * (79 - width(head)) + "┐")]
    for r in rows:
        out.append(line("│ " + pad(clip(r, 76), 76) + " │"))
    out.append(line("└" + "─" * 78 + "┘"))
    return out

def print_screen(lines):
    for x in lines: print(x)

def interactive(store, backend, contacts=None, demo=False):
    # Trvalé počúvanie všetkých protokolov: PNKX drží socket
    # a LiveHub drží vlákno pre každý ďalší nastavený protokol.
    # Správa príde do otvoreného menu aj chatu sama, bez klávesy
    # r a bez znovuotvorenia. To je instant messaging.
    live = PnkxLive(store)
    if not demo:
        live.start()
    hub = None if demo else LiveHub(store, pnkx_live=live).start()
    rows = contacts if contacts is not None else menu_contacts(
        store, pnkx_live=live, live_hub=hub)
    store.menu_rows = rows
    if not sys.stdin.isatty():
        print_screen(render_contacts(store, contacts=rows))
        if hub:
            hub.close()
        live.close()
        return 0
    import termios, tty
    fd = sys.stdin.fileno(); old = termios.tcgetattr(fd)
    sel, view, call = 0, "kontakty", None
    protocol_filter = ""
    draft = ""
    keys = deque()
    dirty = True
    def visible():
        if not protocol_filter:
            return rows
        return [c for c in rows if c.protocol == protocol_filter]
    def fill_keys():
        # Číta celé dostupné bajty naraz, inak by sa slovenská
        # diakritika v UTF-8 rozpadla na jednotlivé bajty.
        data = os.read(fd, 256).decode("utf-8", errors="ignore")
        i = 0
        while i < len(data):
            ch = data[i]
            if ch == "\x1b":
                rest = data[i + 1:i + 3]
                if rest == "[A":
                    keys.append("up"); i += 3
                elif rest == "[B":
                    keys.append("down"); i += 3
                elif rest.startswith("["):
                    i += 3
                else:
                    keys.append("esc"); i += 1
            elif ch in ("\r", "\n"):
                keys.append("enter"); i += 1
            elif ch in ("\x7f", "\x08"):
                keys.append("backspace"); i += 1
            elif ch == "\x03":
                keys.append("ctrl-c"); i += 1
            elif ch == "\t":
                keys.append("tab"); i += 1
            else:
                keys.append(ch); i += 1
    def cooked(fn):
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        try:
            result = fn()
            input("\nEnter späť do menu: ")
            return result
        finally:
            tty.setraw(fd)
    def refresh():
        nonlocal rows, sel
        rows = menu_contacts(store, pnkx_live=live, live_hub=hub)
        store.menu_rows = rows
        sel = min(sel, max(0, len(visible()) - 1))
    def apply_live_events():
        nonlocal dirty, sel
        for kind, payload in live.poll():
            dirty = True
            if kind == "msg":
                contact = payload
                if contact not in rows:
                    rows.insert(0, contact)
                    sel = min(sel + 1, len(visible()) - 1)
                current = visible()
                if (view == "chat" and current
                        and current[sel] is contact):
                    contact.unread = 0
                else:
                    sys.stdout.write("\a"); sys.stdout.flush()
            elif kind == "presence":
                for c in rows:
                    if c.protocol == "pnkx" and not c.action:
                        other = (c.address or c.name).split("@")[0].lower()
                        c.status = ("online" if other in payload
                                    else "offline")
            elif kind == "ack":
                store.notice = "Správa: " + payload.state
            elif kind == "error":
                store.notice = "PNKX: " + str(payload)
        for event in (hub.poll() if hub else []):
            dirty = True
            protocol = event.get("protocol", "")
            label = PROTOCOL_LABELS.get(protocol, protocol)
            if event.get("error"):
                store.notice = f"{label}: {event['error']}"
                continue
            name = event.get("name") or label
            address = event.get("address") or name
            contact = None
            for c in rows:
                if c.protocol == protocol and not c.action and (
                        c.address.lower() == address.lower()
                        or c.name.lower() == name.lower()):
                    contact = c
                    break
            if contact is None:
                contact = store.find(name, protocol) or store.find(
                    address, protocol)
            if contact is None:
                try:
                    contact = store.add_contact(
                        name, protocol=protocol, address=address)
                except ValueError:
                    contact = Contact(name, status="online",
                                      protocol=protocol, address=address)
            if contact not in rows:
                rows.insert(0, contact)
                sel = min(sel + 1, max(0, len(visible()) - 1))
            if event.get("notice_only"):
                store.notice = f"{label}: {event.get('text', '')}"
                contact.unread += 1
                sys.stdout.write("\a"); sys.stdout.flush()
                continue
            who = "ja" if event.get("own") else name
            store.add_message(contact, Message(
                who, event.get("text", ""), now_hm(),
                f"prijatá cez {label}"))
            contact.status = "online"
            current = visible()
            if view == "chat" and current and current[sel] is contact:
                contact.unread = 0
            elif not event.get("own"):
                contact.unread += 1
                sys.stdout.write("\a"); sys.stdout.flush()
    try:
        tty.setraw(fd)
        while True:
            apply_live_events()
            current = visible()
            if dirty:
                if view == "kontakty":
                    scr = render_contacts(store, sel, current)
                elif view == "chat":
                    scr = render_chat(store, current[sel], draft)
                else:
                    scr = render_call(call)
                sys.stdout.write("\033[H\033[2J" + "\r\n".join(scr)
                                 + "\r\n")
                sys.stdout.flush()
                dirty = False
            if not keys:
                ready, _, _ = select.select([fd], [], [], 0.1)
                if not ready:
                    continue
                fill_keys()
                if not keys:
                    continue
            k = keys.popleft()
            dirty = True
            if k == "ctrl-c" and view != "hovor":
                break
            if k == "q" and view == "kontakty":
                break
            if view == "kontakty":
                if k in ("j", "down"):
                    sel = min(sel + 1, len(current) - 1)
                elif k in ("k", "up"):
                    sel = max(sel - 1, 0)
                elif k == "f":
                    order = [""] + PROTOCOL_ORDER
                    protocol_filter = order[
                        (order.index(protocol_filter) + 1) % len(order)]
                    sel = 0
                elif k == "r":
                    refresh()
                elif k == "/":
                    def search():
                        query = input("Hľadať: ").strip()
                        for c in store.search(query, rows):
                            print(c.label, c.status, c.last)
                    cooked(search)
                elif k == "a":
                    def add():
                        print("Protokoly: " + ", ".join(PROTOCOL_ORDER))
                        protocol = protocol_key(
                            input("Protokol: ").strip() or "pnkx")
                        name = input("Meno kontaktu: ").strip()
                        address = input("Adresa kontaktu: ").strip()
                        jami_id = address if protocol == "jami" else ""
                        try:
                            c = store.add_contact(
                                name, jami_id, protocol=protocol,
                                address=address)
                            print("Pridaný " + c.label)
                        except ValueError as e:
                            print(e)
                    cooked(add)
                    refresh()
                elif k == "?":
                    cooked(lambda: print(
                        "Jeden zoznam kontaktov, protokol je v zátvorke.\n"
                        "Enter na kontakte otvorí chat, Enter na riadku\n"
                        "nastavenia nastaví konto. c hovor, f filter,\n"
                        "a pridať kontakt, r obnoviť, q koniec.\n"
                        "Správy zo všetkých nastavených protokolov chodia "
                        "okamžite,\npočúvanie beží, kým je pinkchat spustený."))
                elif k == "enter" and current:
                    contact = current[sel]
                    if contact.action:
                        cooked(lambda: menu_setup_action(store, contact))
                        live.cfg = pnkx_load_config()
                        live.account = live.cfg.get("name", "")
                        live.start()
                        if hub:
                            hub.close()
                            hub = LiveHub(store, pnkx_live=live).start()
                        refresh()
                    else:
                        view = "chat"
                        draft = ""
                        contact.unread = 0
                        store.notice = ""
                elif k == "c" and current:
                    contact = current[sel]
                    if contact.protocol == "jami" and not contact.action:
                        try:
                            call = backend.place_call(contact)
                            view = "hovor"
                        except BackendUnavailable as e:
                            store.notice = str(e)
                            cooked(lambda: print(store.notice))
                    else:
                        try:
                            cap = call_capability(contact.protocol)
                            text = (f"{cap.label} hovor: {cap.pinkchat}. "
                                    f"{cap.reason}")
                        except CallUnsupported as e:
                            text = str(e)
                        cooked(lambda: print(text))
            elif view == "chat":
                contact = current[sel]
                if k == "esc":
                    view = "kontakty"
                    draft = ""
                elif k == "backspace":
                    draft = draft[:-1]
                elif k == "enter":
                    text = draft.strip()
                    draft = ""
                    if text:
                        try:
                            if contact.protocol == "pnkx":
                                msg = live.send(contact, text)
                            else:
                                msg = send_menu_message(
                                    store, contact, text, backend,
                                    live_hub=hub)
                            store.add_message(contact, msg)
                            contact.last = text
                            store.notice = "Správa: " + msg.state
                        except BackendUnavailable as e:
                            store.notice = str(e)
                elif len(k) == 1 and k.isprintable():
                    draft += k
            else:
                if k == "m":
                    call.toggle_mute()
                    if call.backend_call_id and hasattr(backend, "set_muted"):
                        try:
                            backend.set_muted(call.backend_call_id,
                                              call.muted)
                        except BackendUnavailable:
                            call.toggle_mute()
                elif k == "+":
                    call.set_volume(5)
                elif k == "-":
                    call.set_volume(-5)
                elif k == "t":
                    call.transcript_consent_me = \
                        not call.transcript_consent_me
                elif k == "h":
                    if call.backend_call_id and hasattr(
                            backend, "hangup_call"):
                        try:
                            backend.hangup_call(call.backend_call_id)
                        except BackendUnavailable:
                            pass
                    call.hangup(); view = "chat"
                elif k == "esc":
                    view = "chat"
    finally:
        if hub:
            hub.close()
        live.close()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    return 0

def main(argv=None):
    p = argparse.ArgumentParser(prog="pinkchat", description="pinK.chat, multitool komunikátor pre pinK.vin")
    p.add_argument("--version", action="store_true")
    p.add_argument("--demo", action="store_true", help="ukážkové dáta, nič sa neukladá")
    p.add_argument("--contacts", action="store_true")
    p.add_argument("--chat", metavar="MENO")
    p.add_argument("--call", metavar="MENO")
    p.add_argument("--simulate", action="store_true", help="hovor len ukázať, nevolať cez Jami")
    p.add_argument("--add-contact", metavar="MENO")
    p.add_argument("--jami-id", default="")
    p.add_argument("--address", default="", help="adresa kontaktu pre --add-contact")
    p.add_argument("--menu", action="store_true", help="menu kontaktov všetkých protokolov")
    p.add_argument("--send", metavar="TEXT")
    p.add_argument("--to", metavar="MENO")
    p.add_argument("--search", metavar="TEXT")
    p.add_argument("--identity", action="store_true")
    p.add_argument("--backend-check", action="store_true")
    p.add_argument("--live-check", action="store_true",
                   help="ktoré protokoly práve počúvajú okamžite")
    p.add_argument("--xmpp-check", action="store_true", help="overiť XMPP prihlásenie a skončiť")
    p.add_argument("--xmpp-send", metavar="TEXT", help="poslať XMPP správu na --to JID")
    p.add_argument("--xmpp-listen", action="store_true", help="počúvať XMPP správy")
    p.add_argument("--xmpp-mam", action="store_true", help="ukázať MAM archív s --to JID")
    p.add_argument("--xmpp-jid", default="", help="moje JID, predvolene matus@xmpp.kacmar.online")
    p.add_argument("--xmpp-host", default="", help="server, predvolene doména z JID")
    p.add_argument("--xmpp-port", type=int, default=5222)
    p.add_argument("--xmpp-timeout", type=int, default=30, help="sekundy počúvania")
    p.add_argument("--bsky-setup", action="store_true", help="nastaviť Bluesky app password skryto")
    p.add_argument("--bsky-check", action="store_true", help="overiť Bluesky prihlásenie")
    p.add_argument("--bsky-list", action="store_true", help="zoznam Bluesky DM konverzácií")
    p.add_argument("--bsky-send", metavar="TEXT", help="poslať Bluesky DM na --to handle")
    p.add_argument("--bsky-history", action="store_true", help="história Bluesky DM s --to handle")
    p.add_argument("--bsky-handle", default="", help="moje Bluesky handle, predvolene kacmar.online")
    p.add_argument("--bsky-pds", default="", help="adresa vlastného PDS, inak sa objaví z handle")
    p.add_argument("--mastodon-setup", action="store_true", help="nastaviť Mastodon cez OAuth kód skryto")
    p.add_argument("--mastodon-check", action="store_true", help="overiť Mastodon prihlásenie")
    p.add_argument("--mastodon-list", action="store_true", help="zoznam Mastodon DM konverzácií")
    p.add_argument("--mastodon-send", metavar="TEXT", help="poslať Mastodon DM na --to konto")
    p.add_argument("--mastodon-history", action="store_true", help="história Mastodon DM s --to konto")
    p.add_argument("--mastodon-instance", default="", help="inštancia, predvolene https://social.kacmar.online")
    p.add_argument("--simplex-check", action="store_true", help="overiť SimpleX profil cez simplex-chat API")
    p.add_argument("--simplex-address", action="store_true", help="ukázať dlhodobú SimpleX adresu")
    p.add_argument("--simplex-invite", action="store_true", help="vytvoriť jednorazovú SimpleX pozvánku")
    p.add_argument("--simplex-connect", metavar="ODKAZ", help="prepojiť sa cez SimpleX odkaz")
    p.add_argument("--simplex-accept", metavar="MENO", help="prijať SimpleX žiadosť kontaktu")
    p.add_argument("--simplex-list", action="store_true", help="zoznam SimpleX kontaktov")
    p.add_argument("--simplex-send", metavar="TEXT", help="poslať SimpleX správu na --to MENO")
    p.add_argument("--simplex-listen", action="store_true", help="počúvať SimpleX udalosti")
    p.add_argument("--simplex-host", default="", help="simplex-chat API host, predvolene 127.0.0.1")
    p.add_argument("--simplex-port", type=int, default=0, help="simplex-chat API port, predvolene 5225")
    p.add_argument("--simplex-timeout", type=int, default=60, help="sekundy počúvania")
    p.add_argument("--delta-setup", action="store_true", help="vytvoriť Delta Chat konto na chatmail relayi")
    p.add_argument("--delta-check", action="store_true", help="overiť Delta Chat konto")
    p.add_argument("--delta-invite", action="store_true", help="ukázať SecureJoin pozvánku")
    p.add_argument("--delta-list", action="store_true", help="zoznam Delta Chat chatov")
    p.add_argument("--delta-send", metavar="TEXT", help="poslať Delta Chat správu na --to chat")
    p.add_argument("--delta-history", action="store_true", help="história Delta Chat chatu --to")
    p.add_argument("--delta-listen", action="store_true", help="počúvať Delta Chat udalosti")
    p.add_argument("--delta-relay", default="", help="chatmail relay, predvolene nine.testrun.org")
    p.add_argument("--delta-timeout", type=int, default=60, help="sekundy počúvania")
    p.add_argument("--briar-check", action="store_true", help="overiť briar-headless API")
    p.add_argument("--briar-link", action="store_true", help="ukázať môj briar:// odkaz na prepojenie")
    p.add_argument("--briar-add", metavar="ODKAZ", help="pridať pending kontakt z briar:// odkazu")
    p.add_argument("--briar-alias", default="", help="alias pre --briar-add")
    p.add_argument("--briar-list", action="store_true", help="zoznam Briar kontaktov a pending")
    p.add_argument("--briar-send", metavar="TEXT", help="poslať Briar správu na --to kontakt")
    p.add_argument("--briar-history", action="store_true", help="história Briar chatu s --to kontaktom")
    p.add_argument("--briar-listen", action="store_true", help="počúvať Briar udalosti")
    p.add_argument("--briar-host", default="", help="briar-headless API host, predvolene 127.0.0.1")
    p.add_argument("--briar-port", type=int, default=0, help="briar-headless API port, predvolene 7000")
    p.add_argument("--briar-token-file", default="", help="súbor s auth tokenom, predvolene ~/.briar/auth_token")
    p.add_argument("--briar-timeout", type=int, default=60, help="sekundy počúvania")
    p.add_argument("--pnkx-setup", action="store_true",
                   help="prihlásiť PNKX konto tokenom alebo registrovať nové")
    p.add_argument("--pnkx-register", metavar="MENO", default="",
                   help="otvorená registrácia PNKX konta z CLI")
    p.add_argument("--pnkx-check", action="store_true",
                   help="overiť PNKX prihlásenie")
    p.add_argument("--pnkx-list", action="store_true",
                   help="kto je online na PNKX a čakajúce správy")
    p.add_argument("--pnkx-send", metavar="TEXT",
                   help="poslať PNKX správu na --to MENO")
    p.add_argument("--pnkx-listen", action="store_true",
                   help="počúvať PNKX správy")
    p.add_argument("--pnkx-server", default="",
                   help="PNKX server, predvolene pnkx.kacmar.online")
    p.add_argument("--pnkx-port", type=int, default=0,
                   help="PNKX port, predvolene 7769")
    p.add_argument("--pnkx-timeout", type=int, default=60,
                   help="sekundy počúvania PNKX")
    p.add_argument("--call-capabilities", action="store_true",
                   help="čo hovory v pinK.chat vedia, protokol po protokole")
    p.add_argument("--call-json", action="store_true",
                   help="schopnosti hovorov ako JSON")
    p.add_argument("--protocol", default="",
                   help="pnkx, jami, signal, whatsapp, matrix, xmpp, mastodon, bluesky, simplex, delta, briar")
    p.add_argument("--call-to", default="",
                   help="komu volať, meno kontaktu, chat alebo Jami ID")
    p.add_argument("--call-listen", action="store_true",
                   help="čakať na prichádzajúci hovor")
    p.add_argument("--call-accept", action="store_true",
                   help="prichádzajúci hovor prijať bez opýtania")
    p.add_argument("--call-accept-id", default="",
                   help="prijať Jami hovor podľa ID")
    p.add_argument("--call-reject-id", default="",
                   help="odmietnuť Jami hovor podľa ID")
    p.add_argument("--call-hangup-id", default="",
                   help="zavesiť Jami hovor podľa ID")
    p.add_argument("--call-mute-id", default="",
                   help="stlmiť Jami hovor podľa ID")
    p.add_argument("--call-unmute-id", default="",
                   help="zapnúť mikrofón Jami hovoru podľa ID")
    p.add_argument("--call-list", action="store_true",
                   help="zoznam Jami hovorov")
    p.add_argument("--call-room", default="",
                   help="Matrix miestnosť hovoru, tvar !id:server")
    p.add_argument("--call-timeout", type=int, default=120,
                   help="sekundy čakania na spojenie hovoru")
    p.add_argument("--matrix-homeserver", default="",
                   help="Matrix homeserver, predvolene https://matrix.kacmar.online:8448")
    p.add_argument("--no-color", action="store_true")
    a = p.parse_args(argv)
    if a.no_color or not sys.stdout.isatty(): C.on = False
    if a.version: print(f"pinK.chat {VERSION}"); return 0
    if (a.call_capabilities or a.call_to or a.call_listen or a.call_list
            or a.call_accept_id or a.call_reject_id or a.call_hangup_id
            or a.call_mute_id or a.call_unmute_id):
        return call_run(a)
    if a.xmpp_check or a.xmpp_send or a.xmpp_listen or a.xmpp_mam:
        return xmpp_run(a)
    if a.bsky_setup or a.bsky_check or a.bsky_list or a.bsky_send or a.bsky_history:
        return bsky_run(a)
    if (a.mastodon_setup or a.mastodon_check or a.mastodon_list
            or a.mastodon_send or a.mastodon_history):
        return mastodon_run(a)
    if (a.simplex_check or a.simplex_address or a.simplex_invite
            or a.simplex_connect or a.simplex_accept or a.simplex_list
            or a.simplex_send or a.simplex_listen):
        return simplex_run(a)
    if (a.delta_setup or a.delta_check or a.delta_invite
            or a.delta_list or a.delta_send or a.delta_history
            or a.delta_listen):
        return delta_run(a)
    if (a.briar_check or a.briar_link or a.briar_add or a.briar_list
            or a.briar_send or a.briar_history or a.briar_listen):
        return briar_run(a)
    store = demo_store() if a.demo else Store()
    jami = JamiBackend()
    if (a.pnkx_setup or a.pnkx_register or a.pnkx_check or a.pnkx_list
            or a.pnkx_send or a.pnkx_listen):
        return pnkx_run(a, store)
    if a.backend_check:
        cfg = pnkx_load_config()
        print("PNKX: " + (f"konto {cfg['name']}@{cfg.get('server', PNKX_DEFAULT_SERVER)}"
                          if cfg.get("name") else
                          "konto nenastavené, pinkchat --pnkx-setup"))
        print(f"Jami backend: {jami.status()}")
        print("Signal a WhatsApp: prepojené zariadenia bežia na optiplexe, vo virtuálke zatiaľ nie sú.")
        print("Matrix: gomuks vo virtuálke, homeserver https://matrix.kacmar.online:8448.")
        print("XMPP backend: pinkchat --xmpp-check, heslo cez getpass alebo PINKCHAT_XMPP_PASSWORD.")
        print("Bluesky DM: pinkchat --bsky-setup, potom --bsky-list a --bsky-send.")
        print("Mastodon DM: pinkchat --mastodon-setup, potom --mastodon-list a --mastodon-send.")
        print("SimpleX: pinkchat --simplex-check, pozvánka --simplex-invite, adresa --simplex-address.")
        print("Delta Chat: pinkchat --delta-setup, pozvánka --delta-invite, chaty --delta-list.")
        print("Briar: pinkchat --briar-check, odkaz --briar-link, kontakty --briar-list.")
        print("Menu všetkých protokolov: pinkchat")
        return 0
    if a.identity:
        print("Moja identita je kľúč na tomto zariadení, bez telefónneho čísla.")
        print("Jami ID:", fingerprint(store.identity) if store.identity else "zatiaľ nevytvorená, vytvorí ju jamid")
        cfg = pnkx_load_config()
        print("PNKX:", f"{cfg['name']}@{cfg.get('server', PNKX_DEFAULT_SERVER)}"
              if cfg.get("name") else "konto nenastavené, pinkchat --pnkx-setup")
        return 0
    if a.add_contact:
        protocol = protocol_key(a.protocol or "jami")
        address = a.address or a.jami_id
        try:
            c = store.add_contact(a.add_contact, a.jami_id,
                                  protocol=protocol, address=address)
        except ValueError as e:
            print(e); return 1
        print(f"Pridaný kontakt {c.label}, adresa {c.address}")
        return 0
    if a.live_check:
        live = PnkxLive(store)
        live.start()
        hub = LiveHub(store, pnkx_live=live).start()
        try:
            time.sleep(1)
            for line in hub.status_lines():
                print(line)
            print("Počúvajúce protokoly doručia správu do otvoreného "
                  "menu aj chatu okamžite, bez klávesy r.")
        finally:
            hub.close()
            live.close()
        return 0
    rows = store.contacts if a.demo else menu_contacts(store)
    store.menu_rows = rows
    def find_row(name):
        wanted = protocol_key(a.protocol) if a.protocol else ""
        for c in rows:
            if wanted and c.protocol != wanted:
                continue
            if c.name.lower() == name.lower() or c.address.lower() == name.lower():
                return c
        return None
    if a.search:
        for c in store.search(a.search, rows):
            print(f"{c.label}  {c.status}  {c.last}")
        return 0
    if a.send:
        if not a.to: print("Chýba --to MENO."); return 1
        c = find_row(a.to)
        if not c: print(f"Kontakt {a.to} nepoznám."); return 1
        try:
            msg = send_menu_message(store, c, a.send, jami)
        except BackendUnavailable as e:
            print(str(e)); return 1
        store.add_message(c, msg)
        print(f"Správa pre {c.label}: {msg.state}"); return 0
    if a.chat:
        c = find_row(a.chat)
        if not c: print(f"Kontakt {a.chat} nepoznám."); return 1
        print_screen(render_chat(store, c)); return 0
    if a.call:
        c = find_row(a.call)
        if not c: print(f"Kontakt {a.call} nepoznám."); return 1
        if a.simulate or a.demo:
            call = CallSession(c.label, protocol=c.protocol).connect(
                time.time() - 277)
        elif c.protocol == "jami":
            try: call = jami.place_call(c)
            except BackendUnavailable as e: print(str(e)); return 1
        else:
            try:
                cap = call_capability(c.protocol)
                print(f"{cap.label} hovor: {cap.pinkchat}. {cap.reason}")
            except CallUnsupported as e:
                print(str(e))
            return 1
        print_screen(render_call(call)); return 0
    if a.contacts or a.demo or a.menu:
        print_screen(render_contacts(store, contacts=rows)); return 0
    return interactive(store, jami, None if not a.demo else rows, demo=a.demo)

if __name__ == "__main__":
    raise SystemExit(main())
