#!/usr/bin/env python3
# |°> K.al, kalendár pre pinK.vin z pinK.stuff. Len štandardná knižnica.
# Mesačný pohľad, agenda a detail v 80x25, iCal čítanie, offline cache.
# Farby pinK.vin: námornícka modrá #071A2B, ľadová biela #EEF5F7,
# mätová #7FE0B0, ružová #FF7BAC.
import argparse, base64, calendar, getpass, hashlib, json, os, re, socket, struct, subprocess, sys, textwrap, unicodedata
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

VERSION = "0.5.0"
DAYS_SK = ["pondelok", "utorok", "streda", "štvrtok", "piatok", "sobota", "nedeľa"]
DAYS_SHORT = ["Po", "Ut", "St", "Št", "Pi", "So", "Ne"]
MONTHS_SK = ["január", "február", "marec", "apríl", "máj", "jún", "júl",
             "august", "september", "október", "november", "december"]
MONTHS_GEN = ["januára", "februára", "marca", "apríla", "mája", "júna", "júla",
              "augusta", "septembra", "októbra", "novembra", "decembra"]

class C:
    on = True
    @staticmethod
    def wrap(code, s):
        return f"\033[{code}m{s}\033[0m" if C.on else s
    @classmethod
    def bg(cls, s):    return cls.wrap("48;2;7;26;43;38;2;238;245;247", s)
    @classmethod
    def mint(cls, s):  return cls.wrap("38;2;127;224;176", s)
    @classmethod
    def pink(cls, s):  return cls.wrap("38;2;255;123;172", s)
    @classmethod
    def dim(cls, s):   return cls.wrap("38;2;138;160;175", s)
    @classmethod
    def bold(cls, s):  return cls.wrap("1", s)

def width(s):
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1
               for ch in re.sub(r"\033\[[0-9;]*m", "", s))

def pad(s, n):
    return s + " " * max(0, n - width(s))

def clip(s, n):
    out, w = "", 0
    for ch in s:
        cw = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if w + cw > n:
            break
        out += ch; w += cw
    return out

@dataclass
class Event:
    uid: str = ""
    summary: str = "(bez názvu)"
    start: datetime = None
    end: datetime = None
    all_day: bool = False
    location: str = ""
    description: str = ""
    calendar: str = ""
    status: str = ""
    rrule: str = ""
    exdates: set = field(default_factory=set)
    reminder: str = ""
    reminders: list = field(default_factory=list)
    organizer: str = ""
    organizer_name: str = ""
    attendees: list = field(default_factory=list)
    method: str = ""
    sequence: int = 0
    raw: str = ""
    source_readonly: bool = True
    href: str = ""
    etag: str = ""
    source_kind: str = "ical"
    source_name: str = ""

    def occurs_on(self, d):
        if self.all_day:
            end_d = self.end.date() if self.end else self.start.date() + timedelta(days=1)
            return self.start.date() <= d < end_d
        return self.start.date() <= d <= (self.end or self.start).date()

# ---------- iCal parser ----------
def unfold(text):
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw.strip():
            lines.append(raw.rstrip())
    return lines

def unescape(s):
    return (s.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",")
             .replace("\\;", ";").replace("\\\\", "\\"))

def parse_dt(value, params):
    value = value.strip()
    if re.fullmatch(r"\d{8}", value):
        d = datetime.strptime(value, "%Y%m%d")
        return d.replace(tzinfo=timezone.utc), True
    m = re.fullmatch(r"(\d{8})T(\d{6})(Z)?", value)
    if not m:
        return None, False
    dt = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    tzid = params.get("TZID", "")
    if m.group(3):
        dt = dt.replace(tzinfo=timezone.utc)
    elif tzid:
        try:
            from zoneinfo import ZoneInfo
            dt = dt.replace(tzinfo=ZoneInfo(tzid))
        except Exception:
            dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt.astimezone(), False

def _mailto(value):
    v = value.strip()
    return v[7:] if v.lower().startswith("mailto:") else v

def parse_ical(text, calendar_name="", readonly=True):
    events, cur, alarm, method = [], None, None, ""
    for line in unfold(text):
        if ":" not in line:
            continue
        left, value = line.split(":", 1)
        parts = left.split(";")
        name = parts[0].upper()
        params = {}
        for p in parts[1:]:
            if "=" in p:
                k, v = p.split("=", 1)
                params[k.upper()] = v.strip('"')
        if cur is not None:
            cur.raw += line + "\n"
        if name == "METHOD" and cur is None:
            method = value.strip().upper()
        elif name == "BEGIN" and value.strip().upper() == "VEVENT":
            cur = Event(calendar=calendar_name, source_readonly=readonly,
                        method=method, raw=line + "\n")
            alarm = None
        elif name == "END" and value.strip().upper() == "VEVENT" and cur:
            if cur.start:
                if not cur.end:
                    cur.end = cur.start + (timedelta(days=1) if cur.all_day else timedelta(hours=1))
                events.append(cur)
            cur = None
        elif cur is None:
            continue
        elif name == "BEGIN" and value.strip().upper() == "VALARM":
            alarm = {"trigger": "", "related": "START", "action": "DISPLAY",
                     "description": ""}
        elif name == "END" and value.strip().upper() == "VALARM":
            if alarm and alarm["trigger"]:
                cur.reminders.append(alarm)
                if not cur.reminder:
                    cur.reminder = alarm["trigger"]
            alarm = None
        elif alarm is not None and name == "TRIGGER":
            alarm["trigger"] = value.strip()
            alarm["related"] = params.get("RELATED", "START").upper()
        elif alarm is not None and name == "ACTION":
            alarm["action"] = value.strip().upper()
        elif alarm is not None and name == "DESCRIPTION":
            alarm["description"] = unescape(value.strip())
        elif name == "UID":
            cur.uid = value.strip()
        elif name == "SUMMARY":
            cur.summary = unescape(value.strip()) or cur.summary
        elif name == "LOCATION":
            cur.location = unescape(value.strip())
        elif name == "DESCRIPTION":
            cur.description = unescape(value.strip())
        elif name == "STATUS":
            cur.status = value.strip()
        elif name == "SEQUENCE":
            try:
                cur.sequence = int(value.strip())
            except ValueError:
                pass
        elif name == "ORGANIZER":
            cur.organizer = _mailto(value)
            cur.organizer_name = params.get("CN", "")
        elif name == "ATTENDEE":
            cur.attendees.append({
                "email": _mailto(value), "name": params.get("CN", ""),
                "partstat": params.get("PARTSTAT", "NEEDS-ACTION").upper(),
                "role": params.get("ROLE", "REQ-PARTICIPANT").upper(),
                "rsvp": params.get("RSVP", "").upper() == "TRUE"})
        elif name == "RRULE":
            cur.rrule = value.strip()
        elif name == "DTSTART":
            cur.start, cur.all_day = parse_dt(value, params)
        elif name == "DTEND":
            cur.end, _ = parse_dt(value, params)
        elif name == "EXDATE":
            for v in value.split(","):
                dt, _ = parse_dt(v, params)
                if dt:
                    cur.exdates.add(dt.date())
    return events

# ---------- pripomienky a pozvánky ----------
def parse_trigger(trigger, related, start, end=None):
    """TRIGGER z VALARM na konkrétny čas. Podporuje -PT15M, -P1D,
    RELATED=END aj absolútny DATE-TIME. Nepoznaný tvar vráti None."""
    trigger = (trigger or "").strip()
    if not trigger or start is None:
        return None
    if re.fullmatch(r"\d{8}T\d{6}Z?", trigger):
        dt, _ = parse_dt(trigger, {})
        return dt
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?"
                     r"(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", trigger)
    if not m or not any(m.groups()[1:]):
        return None
    delta = timedelta(weeks=int(m.group(2) or 0), days=int(m.group(3) or 0),
                      hours=int(m.group(4) or 0), minutes=int(m.group(5) or 0),
                      seconds=int(m.group(6) or 0))
    if m.group(1) == "-":
        delta = -delta
    base = end if (related or "").upper() == "END" and end else start
    return base + delta

def reminder_times(ev):
    alarms = ev.reminders or ([{"trigger": ev.reminder, "related": "START"}]
                              if ev.reminder else [])
    out = []
    for alarm in alarms:
        when = parse_trigger(alarm.get("trigger", ""), alarm.get("related", "START"),
                             ev.start, ev.end)
        if when:
            out.append((when, alarm))
    return sorted(out)

def upcoming_reminders(events, now=None, days=7):
    now = now or datetime.now().astimezone()
    out = []
    for ev in expand(events, (now - timedelta(days=2)).date(),
                     (now + timedelta(days=days)).date()):
        for when, alarm in reminder_times(ev):
            if now - timedelta(hours=2) <= when <= now + timedelta(days=days):
                out.append({"when": when, "event": ev, "alarm": alarm})
    return sorted(out, key=lambda r: (r["when"], r["event"].summary))

def human_delta(delta):
    secs = int(delta.total_seconds())
    if secs < 0:
        return "pred " + human_delta(-delta)
    if secs < 90:
        return "teraz"
    mins = round(secs / 60)
    if mins < 60:
        return f"za {mins} min"
    hours = round(mins / 60)
    if hours < 24:
        return f"za {hours} h"
    return f"za {round(hours / 24)} d"

def my_identities(me=""):
    ids = [x.strip().lower() for x in
           (me or os.environ.get("KAL_EMAIL", "")).split(",") if x.strip()]
    if not ids:
        ids = [s["user"].lower() for s in read_sources()
               if s["kind"] == "caldav" and "@" in s.get("user", "")]
    return ids

def invite_state(ev, me=""):
    """Vráti (je pozvánka, čaká na odpoveď, môj účastník alebo None)."""
    if not ev.attendees:
        return False, False, None
    ids = my_identities(me)
    mine = next((a for a in ev.attendees if a["email"].lower() in ids), None)
    organizer_is_me = ev.organizer.lower() in ids
    is_invite = bool(ev.organizer) and not organizer_is_me
    if mine is not None:
        waiting = mine["partstat"] == "NEEDS-ACTION" and is_invite
    elif ids:
        waiting = False
    else:
        waiting = is_invite and any(a["partstat"] == "NEEDS-ACTION"
                                    for a in ev.attendees)
    return is_invite, waiting, mine

def invite_events(events, me="", days=365):
    today = date.today()
    out = [ev for ev in expand(events, today - timedelta(days=1),
                               today + timedelta(days=days))
           if invite_state(ev, me)[0]]
    return sorted(out, key=lambda e: (not invite_state(e, me)[1], e.start))

def tmux_status(events, now=None, within_hours=24):
    """Jeden riadok pre tmux status-right. Prázdny, keď nič nehorí.
    Číta sa z offline cache, sieť ani heslo do status riadku nepatria."""
    now = now or datetime.now().astimezone()
    def clean(s):
        return clip(s.replace("#", "##"), 36)
    for rem in upcoming_reminders(events, now, days=2):
        if rem["when"] <= now + timedelta(minutes=60):
            ev = rem["event"]
            return (f"#[fg=#FF7BAC]K.al {ev.start.strftime('%H:%M')} "
                    f"{clean(ev.summary)} {human_delta(ev.start - now)}#[default]")
    upcoming = [ev for ev in expand(events, now.date(),
                                    (now + timedelta(hours=within_hours)).date())
                if ev.end > now and ev.start <= now + timedelta(hours=within_hours)]
    if upcoming:
        ev = upcoming[0]
        day = "" if ev.start.date() == now.date() else "zajtra "
        when = "celý deň" if ev.all_day else ev.start.strftime("%H:%M")
        return f"#[fg=#7FE0B0]K.al {day}{when} {clean(ev.summary)}#[default]"
    return ""

TMUX_CONF = """# K.al v tmux stavovom riadku. Pozor, status-right prepíše tvoj
# súčasný pravý roh, uprav si ho podľa seba. Pripomienky sa kontrolujú
# pri obnovení statusu a každá sa ukáže len raz, stav drží cache K.al.
set -g status-interval 60
set -g status-right "#(kal --tmux-status --notify-due) %H:%M"
"""

def notify_due(events, now=None, use_tmux=False):
    """Vráti texty splatných pripomienok a zapamätá si ich, aby sa
    tá istá neukazovala každú minútu znova. S use_tmux ich pošle
    aj do tmux display-message, ak tmux beží."""
    now = now or datetime.now().astimezone()
    state_file = cache_dir() / "reminded.json"
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        state = {}
    cutoff = (now - timedelta(days=7)).isoformat()
    state = {k: v for k, v in state.items() if v >= cutoff}
    lines = []
    for rem in upcoming_reminders(events, now, days=1):
        if not (rem["when"] <= now <= rem["when"] + timedelta(hours=2)):
            continue
        ev = rem["event"]
        key = "|".join([ev.uid or ev.summary, ev.start.isoformat(),
                        rem["alarm"].get("trigger", "")])
        if key in state:
            continue
        state[key] = now.isoformat()
        lines.append(f"K.al pripomienka: {ev.start.strftime('%H:%M')} "
                     f"{ev.summary} {human_delta(ev.start - now)}")
    if lines or state:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(state), encoding="utf-8")
    if use_tmux and lines and os.environ.get("TMUX"):
        for line in lines:
            try:
                subprocess.run(["tmux", "display-message", line],
                               timeout=5, check=False)
            except Exception:
                pass
    return lines

def expand(events, lo, hi):
    """Rozbalí opakovania do okna lo..hi (date). Základné RRULE."""
    out = []
    for ev in events:
        if not ev.rrule:
            if ev.start.date() <= hi and (ev.end or ev.start).date() >= lo:
                out.append(ev)
            continue
        rule = dict(p.split("=", 1) for p in ev.rrule.split(";") if "=" in p)
        freq = rule.get("FREQ", "").upper()
        interval = max(1, int(rule.get("INTERVAL", "1") or 1))
        count = int(rule["COUNT"]) if rule.get("COUNT", "").isdigit() else None
        until = None
        if rule.get("UNTIL"):
            u, _ = parse_dt(rule["UNTIL"], {})
            until = u.date() if u else None
        byday = [d.strip()[-2:] for d in rule.get("BYDAY", "").split(",") if d.strip()]
        daymap = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
        dur = (ev.end or ev.start) - ev.start
        made, cur = 0, ev.start
        guard = 0
        while guard < 5000:
            guard += 1
            starts = [cur]
            if freq == "WEEKLY" and byday:
                monday = cur - timedelta(days=cur.weekday())
                starts = [monday + timedelta(days=daymap[d]) for d in byday if d in daymap]
                starts = [s for s in starts if s >= ev.start]
            stop = False
            for s in starts:
                if until and s.date() > until:
                    stop = True; break
                if count is not None and made >= count:
                    stop = True; break
                made += 1
                if lo <= s.date() <= hi and s.date() not in ev.exdates:
                    clone = Event(**{**ev.__dict__, "start": s, "end": s + dur, "rrule": ""})
                    out.append(clone)
            if stop or cur.date() > hi:
                break
            if freq == "DAILY":
                cur += timedelta(days=interval)
            elif freq == "WEEKLY":
                cur += timedelta(weeks=interval)
            elif freq == "MONTHLY":
                y, m = cur.year, cur.month + interval
                y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
                cur = cur.replace(year=y, month=m, day=min(cur.day, calendar.monthrange(y, m)[1]))
            elif freq == "YEARLY":
                try:
                    cur = cur.replace(year=cur.year + interval)
                except ValueError:
                    cur = cur.replace(year=cur.year + interval, day=28)
            else:
                break
    return sorted(out, key=lambda e: (e.start, e.summary))

# ---------- zdroje a offline cache ----------
def config_dir():
    return Path(os.environ.get("KAL_CONFIG", Path.home() / ".config" / "kal"))

def cache_dir():
    return Path(os.environ.get("KAL_CACHE", Path.home() / ".cache" / "kal"))

def local_file():
    return Path(os.environ.get("KAL_LOCAL",
        Path.home() / ".local" / "share" / "kal" / "local.ics"))

def read_sources():
    """sources.txt, jeden zdroj na riadok, # komentár.
    iCal:   názov|URL alebo cesta
    CalDAV: caldav|názov|URL kolekcie|používateľ|ENV_PREMENNA_S_HESLOM
    Heslo nikdy nepatrí do sources.txt. Posledné pole je názov premennej
    prostredia, v ktorej heslo je, predvolene KAL_CALDAV_PASSWORD.
    Bez premennej sa K.al opýta cez getpass, ak je terminál interaktívny."""
    f = config_dir() / "sources.txt"
    sources = []
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [x.strip() for x in line.split("|")]
            if parts[0].lower() == "caldav" and len(parts) >= 4:
                sources.append({"kind": "caldav", "name": parts[1], "loc": parts[2],
                                "user": parts[3],
                                "password_env": parts[4] if len(parts) > 4 and parts[4]
                                else "KAL_CALDAV_PASSWORD"})
            elif len(parts) >= 2:
                sources.append({"kind": "ical", "name": parts[0], "loc": parts[1]})
            else:
                sources.append({"kind": "ical", "name": "kalendár", "loc": line})
    return sources

def caldav_source(name=None):
    for src in read_sources():
        if src["kind"] == "caldav" and (name is None or src["name"] == name):
            return src
    return None

def caldav_password(src):
    # Heslo sa drží len v pamäti procesu, aby sa pri objavovaní kolekcií
    # cez viac PROPFIND požiadaviek nepýtalo opakovane. Nikdy sa neukladá.
    if src.get("_password"):
        return src["_password"]
    pw = os.environ.get(src.get("password_env", "KAL_CALDAV_PASSWORD"), "")
    if not pw and sys.stdin.isatty() and not os.environ.get("KAL_NO_PROMPT"):
        pw = getpass.getpass(f"Heslo CalDAV pre {src['name']} ({src['user']}): ")
    if pw:
        src["_password"] = pw
    return pw

def cache_path(name, loc):
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "kalendar"
    digest = hashlib.sha256(loc.encode()).hexdigest()[:8]
    return cache_dir() / f"{slug}-{digest}.ics"

def fetch(loc, timeout=10):
    if loc.startswith("webcal://"):
        loc = "https://" + loc[len("webcal://"):]
    if loc.startswith(("http://", "https://")):
        req = urllib.request.Request(loc, headers={"User-Agent": f"K.al/{VERSION} pinK.vin"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    return Path(loc).expanduser().read_text(encoding="utf-8")

# ---------- CalDAV ----------
def _localname(tag):
    return tag.rsplit("}", 1)[-1].lower()

def _digest_authorization(challenge, user, password, method, uri):
    """Digest odpoveď podľa RFC 7616 pre MD5 a SHA-256.
    Vráti hodnotu hlavičky Authorization alebo prázdny reťazec."""
    params = {}
    for m in re.finditer(r'(\w+)\s*=\s*(?:"([^"]*)"|([^,]+))', challenge):
        params[m.group(1).lower()] = (m.group(2) if m.group(2) is not None
                                      else m.group(3).strip())
    realm, nonce = params.get("realm", ""), params.get("nonce", "")
    if not nonce:
        return ""
    algorithm = params.get("algorithm", "MD5").upper()
    if algorithm.startswith("SHA-256"):
        hashfn = hashlib.sha256
    elif algorithm.startswith("MD5"):
        hashfn = hashlib.md5
    else:
        return ""
    def h(text):
        return hashfn(text.encode("utf-8")).hexdigest()
    ha1 = h(f"{user}:{realm}:{password}")
    if algorithm.endswith("-SESS"):
        cnonce = hashlib.sha256(os.urandom(16)).hexdigest()[:16]
        ha1 = h(f"{ha1}:{nonce}:{cnonce}")
    else:
        cnonce = hashlib.sha256(os.urandom(16)).hexdigest()[:16]
    ha2 = h(f"{method}:{uri}")
    qop = ""
    for offered in params.get("qop", "").split(","):
        if offered.strip() == "auth":
            qop = "auth"
            break
    fields = [f'username="{user}"', f'realm="{realm}"', f'nonce="{nonce}"',
              f'uri="{uri}"']
    if qop:
        nc = "00000001"
        response = h(f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}")
        fields += [f"qop={qop}", f"nc={nc}", f'cnonce="{cnonce}"']
    else:
        response = h(f"{ha1}:{nonce}:{ha2}")
    fields.append(f'response="{response}"')
    if params.get("opaque"):
        fields.append(f'opaque="{params["opaque"]}"')
    if params.get("algorithm"):
        fields.append(f"algorithm={params['algorithm']}")
    return "Digest " + ", ".join(fields)

# Basic prihlásenie, ktoré si server sám vypýtal, sa v rámci procesu
# pamätá pre daný origin a používateľa, aby sa 401 neopakovalo pri
# každej požiadavke. Digest sa počíta vždy nanovo z výzvy.
_AUTH_CACHE = {}

def _origin(url):
    parts = urllib.parse.urlsplit(url)
    return (parts.scheme, parts.netloc)

def _caldav_request(src, method, url, body=None, headers=None, timeout=15):
    """Jeden HTTP požiadavok na CalDAV server. Vráti
    (status, hlavičky, telo ako text, finálna URL).
    Nasleduje presmerovania aj pre PROPFIND a REPORT, lebo
    /.well-known/caldav takmer vždy presmeruje a urllib to pre tieto
    metódy sama neurobí. Prihlásenie ide až po výzve servera: Digest
    má prednosť, Basic len keď ho server ponúkne alebo výzvu nedá.
    Tak Basic heslo neodíde serveru, ktorý chcel len Digest.
    HTTP chyby nehádže, volajúci rozhodne."""
    data = body.encode("utf-8") if isinstance(body, str) else body
    password = caldav_password(src)
    basic = "Basic " + base64.b64encode(
        f"{src['user']}:{password}".encode()).decode()
    current_url, current_method, current_data = url, method, data
    cache_key = (_origin(url), src["user"],
                 hashlib.sha256(password.encode()).hexdigest())
    authorization = _AUTH_CACHE.get(cache_key, "")
    auth_tried = bool(authorization)
    for _hop in range(8):
        req = urllib.request.Request(current_url, data=current_data,
                                     method=current_method)
        if authorization:
            req.add_header("Authorization", authorization)
        req.add_header("User-Agent", f"K.al/{VERSION} pinK.vin")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return (r.status, dict(r.headers),
                        r.read().decode("utf-8", "replace"), current_url)
        except urllib.error.HTTPError as e:
            resp_headers = dict(e.headers or {})
            resp_body = e.read().decode("utf-8", "replace")
            location = resp_headers.get("Location", "")
            if e.code in (301, 302, 303, 307, 308) and location:
                target = urllib.parse.urljoin(current_url, location)
                old = urllib.parse.urlsplit(current_url)
                new = urllib.parse.urlsplit(target)
                # Heslo neposielať z https na http. Na iný host sa
                # prihlásenie neprenáša, nový host si ho vypýta výzvou,
                # iCloud takto presmeruje na svoj shard.
                if old.scheme == "https" and new.scheme == "http":
                    return e.code, resp_headers, resp_body, current_url
                if _origin(target) != _origin(current_url):
                    cache_key = (_origin(target), src["user"],
                                 hashlib.sha256(
                                     password.encode()).hexdigest())
                    authorization = _AUTH_CACHE.get(cache_key, "")
                    auth_tried = bool(authorization)
                if e.code == 303 and current_method not in ("GET", "HEAD"):
                    current_method, current_data = "GET", None
                current_url = target
                continue
            if e.code == 401 and not auth_tried:
                auth_tried = True
                challenges = []
                if e.headers is not None:
                    challenges = e.headers.get_all("WWW-Authenticate") or []
                digest_challenge = next(
                    (c for c in challenges
                     if c.lower().startswith("digest")), "")
                if digest_challenge:
                    parts = urllib.parse.urlsplit(current_url)
                    uri = parts.path + (("?" + parts.query)
                                        if parts.query else "")
                    digest = _digest_authorization(
                        digest_challenge, src["user"], password,
                        current_method, uri)
                    if digest:
                        authorization = digest
                        continue
                # Basic len keď ho server ponúka, alebo keď výzvu
                # vôbec nedal a iná cesta nie je.
                if not challenges or any(
                        c.lower().startswith("basic") for c in challenges):
                    authorization = basic
                    _AUTH_CACHE[cache_key] = basic
                    continue
            return e.code, resp_headers, resp_body, current_url
    raise RuntimeError("CalDAV server presmeruje dokola, vzdávam to")

def caldav_request(src, method, url, body=None, headers=None, timeout=15):
    status, resp_headers, resp_body, _final = _caldav_request(
        src, method, url, body, headers, timeout)
    return status, resp_headers, resp_body

REPORT_BODY = """<?xml version="1.0" encoding="utf-8"?>
<C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
  <D:prop><D:getetag/><C:calendar-data/></D:prop>
  <C:filter><C:comp-filter name="VCALENDAR">
    <C:comp-filter name="VEVENT"/>
  </C:comp-filter></C:filter>
</C:calendar-query>"""

def parse_multistatus(xml_text):
    """Z REPORT odpovede vytiahne zoznam dict href, etag, data."""
    items = []
    root = ET.fromstring(xml_text)
    for resp in root.iter():
        if _localname(resp.tag) != "response":
            continue
        item = {"href": "", "etag": "", "data": ""}
        for el in resp.iter():
            name = _localname(el.tag)
            if name == "href" and el.text and not item["href"]:
                item["href"] = el.text.strip()
            elif name == "getetag" and el.text:
                item["etag"] = el.text.strip()
            elif name == "calendar-data" and el.text:
                item["data"] = el.text.strip()
        if item["href"] or item["data"]:
            items.append(item)
    return items

def caldav_fetch(src, timeout=15):
    """REPORT calendar-query na kolekciu. Vráti zoznam položiek.
    Pri chybe hodí RuntimeError s čitateľnou správou."""
    status, _, body = caldav_request(
        src, "REPORT", src["loc"], REPORT_BODY,
        {"Depth": "1", "Content-Type": "application/xml; charset=utf-8"}, timeout)
    if status == 401:
        raise RuntimeError("CalDAV odmietol prihlásenie, skontroluj meno a heslo")
    if status not in (200, 207):
        raise RuntimeError(f"CalDAV REPORT vrátil HTTP {status}")
    return [i for i in parse_multistatus(body) if i["data"]]

def caldav_url(src, href_or_uid, is_href=False):
    if is_href and href_or_uid:
        return urllib.parse.urljoin(src["loc"], href_or_uid)
    base = src["loc"] if src["loc"].endswith("/") else src["loc"] + "/"
    return base + urllib.parse.quote(href_or_uid) + ".ics"

def caldav_put(src, uid, ics_text, href="", etag="", timeout=15):
    """PUT udalosti. Nová má If-None-Match, úprava If-Match s ETagom,
    takže cudzia zmena medzitým sa neprepíše potichu.
    Vráti (status, nový etag)."""
    url = caldav_url(src, href, True) if href else caldav_url(src, uid)
    headers = {"Content-Type": "text/calendar; charset=utf-8"}
    if etag:
        headers["If-Match"] = etag
    elif not href:
        headers["If-None-Match"] = "*"
    status, resp_headers, _ = caldav_request(src, "PUT", url, ics_text, headers, timeout)
    return status, resp_headers.get("ETag", resp_headers.get("Etag", ""))

def caldav_delete(src, href, etag="", timeout=15):
    headers = {"If-Match": etag} if etag else {}
    status, _, _ = caldav_request(src, "DELETE", caldav_url(src, href, True),
                                  None, headers, timeout)
    return status

# ---------- Objavenie kolekcií cez PROPFIND ----------
# RFC 6764 a 4791: /.well-known/caldav vedie na current-user-principal,
# principal na calendar-home-set a v ňom Depth 1 vypíše kolekcie.
PROPFIND_PRINCIPAL_BODY = """<?xml version="1.0" encoding="utf-8"?>
<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
  <D:prop><D:current-user-principal/><C:calendar-home-set/>
  <D:resourcetype/><D:displayname/>
  <C:supported-calendar-component-set/></D:prop>
</D:propfind>"""

PROPFIND_HOME_BODY = """<?xml version="1.0" encoding="utf-8"?>
<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav"
  xmlns:CS="http://calendarserver.org/ns/">
  <D:prop><D:current-user-principal/><C:calendar-home-set/>
  <D:resourcetype/><D:displayname/>
  <C:supported-calendar-component-set/><C:calendar-description/>
  <CS:getctag/><D:current-user-privilege-set/></D:prop>
</D:propfind>"""

PROPFIND_LIST_BODY = """<?xml version="1.0" encoding="utf-8"?>
<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav"
  xmlns:CS="http://calendarserver.org/ns/"
  xmlns:ICAL="http://apple.com/ns/ical/">
  <D:prop><D:resourcetype/><D:displayname/>
  <C:supported-calendar-component-set/><C:calendar-description/>
  <ICAL:calendar-color/><CS:getctag/>
  <D:current-user-privilege-set/></D:prop>
</D:propfind>"""

def parse_propfind(xml_text, base_url):
    """Z PROPFIND multistatus odpovede vytiahne zoznam zdrojov.
    Berie len vlastnosti z propstat so stavom 200, chýbajúce
    vlastnosti server hlási ako 404 a tie sa nesmú tváriť ako dáta."""
    items = []
    root = ET.fromstring(xml_text)
    for resp in root.iter():
        if _localname(resp.tag) != "response":
            continue
        item = {"href": "", "url": "", "displayname": "",
                "resourcetype": set(), "principal": "",
                "calendar_home_set": [], "components": [],
                "description": "", "color": "", "privileges": set()}
        for child in resp:
            if _localname(child.tag) == "href" and child.text:
                item["href"] = child.text.strip()
        for propstat in resp:
            if _localname(propstat.tag) != "propstat":
                continue
            status = ""
            prop = None
            for child in propstat:
                if _localname(child.tag) == "status" and child.text:
                    status = child.text
                elif _localname(child.tag) == "prop":
                    prop = child
            if prop is None or (status and " 200 " not in f" {status} "
                                and not status.rstrip().endswith(" 200 OK")):
                continue
            for el in prop:
                name = _localname(el.tag)
                if name == "displayname" and el.text:
                    item["displayname"] = el.text.strip()
                elif name == "resourcetype":
                    item["resourcetype"] = {_localname(c.tag) for c in el}
                elif name == "current-user-principal":
                    for c in el.iter():
                        if _localname(c.tag) == "href" and c.text:
                            item["principal"] = urllib.parse.urljoin(
                                base_url, c.text.strip())
                elif name == "calendar-home-set":
                    for c in el.iter():
                        if _localname(c.tag) == "href" and c.text:
                            item["calendar_home_set"].append(
                                urllib.parse.urljoin(base_url, c.text.strip()))
                elif name == "supported-calendar-component-set":
                    item["components"] = [
                        c.get("name", "").upper() for c in el
                        if _localname(c.tag) == "comp" and c.get("name")]
                elif name == "calendar-description" and el.text:
                    item["description"] = el.text.strip()
                elif name == "calendar-color" and el.text:
                    item["color"] = el.text.strip()
                elif name == "current-user-privilege-set":
                    item["privileges"] = {_localname(c.tag)
                                          for c in el.iter()} - {
                                              "current-user-privilege-set",
                                              "privilege"}
        if item["href"]:
            item["url"] = urllib.parse.urljoin(base_url, item["href"])
            items.append(item)
    return items

def _propfind(src, url, body, depth, timeout=15):
    status, _headers, resp_body, final_url = _caldav_request(
        src, "PROPFIND", url, body,
        {"Depth": str(depth),
         "Content-Type": "application/xml; charset=utf-8"}, timeout)
    if status == 401:
        raise RuntimeError("CalDAV odmietol prihlásenie, skontroluj meno a heslo")
    if status not in (200, 207):
        return status, [], final_url
    try:
        return status, parse_propfind(resp_body, final_url), final_url
    except ET.ParseError:
        raise RuntimeError(f"CalDAV server na {url} nevrátil platné XML")

def _collection_from(item):
    url = item["url"] if item["url"].endswith("/") else item["url"] + "/"
    name = item["displayname"]
    if not name:
        tail = urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
        name = urllib.parse.unquote(tail) or "kalendár"
    privileges = item["privileges"]
    readonly = bool(privileges) and not any(
        p.startswith("write") or p in ("bind", "unbind", "all")
        for p in privileges)
    return {"name": name, "url": url, "description": item["description"],
            "color": item["color"], "components": item["components"],
            "readonly": readonly}

def _list_collections(src, home_url, timeout=15):
    status, items, _final = _propfind(src, home_url, PROPFIND_LIST_BODY, 1,
                                      timeout)
    if status not in (200, 207):
        return [], f"{home_url} vrátilo HTTP {status}"
    collections, skipped_tasks = [], 0
    for item in items:
        if "calendar" not in item["resourcetype"]:
            continue
        if item["components"] and "VEVENT" not in item["components"]:
            skipped_tasks += 1
            continue
        collections.append(_collection_from(item))
    note = ""
    if skipped_tasks:
        note = f"{skipped_tasks} kolekcia bez udalostí, len úlohy, vynechaná"
    collections.sort(key=lambda c: c["name"].casefold())
    return collections, note

def normalize_server_url(url):
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parts = urllib.parse.urlsplit(url)
    if not parts.path:
        url += "/"
    return url

def _dns_name(msg, off):
    """DNS názov z paketu vrátane kompresných odkazov.
    Vráti (názov, offset za názvom v pôvodnom mieste)."""
    labels, jumped, end = [], False, off
    for _ in range(128):
        ln = msg[off]
        if ln == 0:
            if not jumped:
                end = off + 1
            return ".".join(labels), end
        if ln & 0xC0 == 0xC0:
            ptr = struct.unpack(">H", msg[off:off + 2])[0] & 0x3FFF
            if not jumped:
                end = off + 2
            off, jumped = ptr, True
            continue
        off += 1
        labels.append(msg[off:off + ln].decode("utf-8", "replace"))
        off += ln
    raise ValueError("DNS názov je príliš dlhý")

def _parse_srv_response(msg, qid):
    """SRV odpovede z DNS paketu ako zoznam (port, cieľ),
    zoradené podľa priority a váhy."""
    rid, _flags, qd, an, ns, ar = struct.unpack(">HHHHHH", msg[:12])
    if rid != qid:
        return []
    off = 12
    for _ in range(qd):
        _name, off = _dns_name(msg, off)
        off += 4
    out = []
    for _ in range(an + ns + ar):
        if off >= len(msg):
            break
        _name, off = _dns_name(msg, off)
        rtype, _rclass, _ttl, rdlen = struct.unpack(
            ">HHIH", msg[off:off + 10])
        off += 10
        if rtype == 33 and rdlen >= 7:
            prio, weight, port = struct.unpack(
                ">HHH", msg[off:off + 6])
            target, _end = _dns_name(msg, off + 6)
            if target and target != ".":
                out.append((prio, -weight, port, target))
        off += rdlen
    out.sort()
    return [(port, target) for _prio, _negw, port, target in out]

def _srv_query(name, timeout=3):
    """SRV dotaz cez systémový resolver z /etc/resolv.conf,
    len štandardná knižnica. Pri chybe vráti prázdny zoznam,
    objavenie potom skúsi well-known adresu domény."""
    qid = struct.unpack(">H", os.urandom(2))[0]
    qname = b"".join(
        bytes([len(part)]) + part.encode("idna")
        for part in name.rstrip(".").split(".")) + b"\x00"
    query = (struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)
             + qname + struct.pack(">HH", 33, 1))
    servers = []
    try:
        for line in Path("/etc/resolv.conf").read_text().splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[0] == "nameserver":
                servers.append(fields[1])
    except OSError:
        pass
    for server in servers or ["1.1.1.1"]:
        try:
            fam = socket.AF_INET6 if ":" in server else socket.AF_INET
            with socket.socket(fam, socket.SOCK_DGRAM) as sock:
                sock.settimeout(timeout)
                sock.sendto(query, (server, 53))
                msg, _addr = sock.recvfrom(4096)
            return _parse_srv_response(msg, qid)
        except (OSError, ValueError, struct.error, IndexError):
            continue
    return []

def discover_candidates(server_url):
    """Kandidátske adresy servera na objavenie. Emailová adresa
    ide najprv cez DNS SRV _caldavs._tcp a _caldav._tcp domény
    podľa RFC 6764, potom cez well-known domény. Bežná adresa
    servera alebo kolekcie zostáva sama."""
    text = server_url.strip()
    if "://" not in text and "@" in text:
        domain = text.rsplit("@", 1)[1].strip().rstrip(".")
        if domain:
            candidates = []
            for service, scheme in (("_caldavs._tcp.", "https"),
                                    ("_caldav._tcp.", "http")):
                for port, target in _srv_query(service + domain):
                    host = target.rstrip(".")
                    default = 443 if scheme == "https" else 80
                    netloc = host if port == default else f"{host}:{port}"
                    url = f"{scheme}://{netloc}/"
                    if url not in candidates:
                        candidates.append(url)
            candidates.append(f"https://{domain}/")
            return candidates
    return [normalize_server_url(text)]

def caldav_discover(server_url, user, password_env="KAL_CALDAV_PASSWORD",
                    timeout=15):
    """Objaví kalendárové kolekcie používateľa. Stačí adresa servera,
    napríklad https://cloud.example.com alebo caldav.icloud.com,
    alebo emailová adresa, vtedy sa server hľadá cez DNS SRV
    a well-known domény. Vráti zoznam dict name, url, description,
    color, components, readonly. Kolekcie len s úlohami bez
    udalostí vynechá."""
    errors = []
    for candidate in discover_candidates(server_url):
        try:
            return _discover_from(candidate, user, password_env, timeout)
        except RuntimeError as e:
            if "prihlásenie" in str(e):
                raise
            errors.append(str(e))
    raise RuntimeError("CalDAV kolekcie som nenašlo: " + "; ".join(errors))

def _discover_from(server_url, user, password_env, timeout):
    src = {"kind": "caldav", "name": "objavenie", "loc": server_url,
           "user": user, "password_env": password_env}
    parts = urllib.parse.urlsplit(server_url)
    well_known = urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, "/.well-known/caldav", "", ""))
    # Konkrétna cesta môže byť priamo kolekcia alebo principal, tá má
    # prednosť pred well-known, inak by objavenie vrátilo všetky
    # kolekcie namiesto tej jednej zadanej. Holý host ide cez well-known.
    if parts.path not in ("", "/"):
        starts = [server_url]
        if not parts.path.startswith("/.well-known/caldav"):
            starts.append(well_known)
    else:
        starts = [well_known, server_url]
    errors = []
    for start in starts:
        try:
            status, items, _final = _propfind(
                src, start, PROPFIND_PRINCIPAL_BODY, 0, timeout)
        except RuntimeError as e:
            if "prihlásenie" in str(e):
                raise
            errors.append(str(e))
            continue
        except Exception as e:
            errors.append(f"{start}: {type(e).__name__}")
            continue
        if status not in (200, 207) or not items:
            errors.append(f"{start} vrátilo HTTP {status}")
            continue
        item = items[0]
        if "calendar" in item["resourcetype"]:
            return [_collection_from(item)]
        homes = list(item["calendar_home_set"])
        if not homes and item["principal"]:
            try:
                p_status, p_items, _f = _propfind(
                    src, item["principal"], PROPFIND_HOME_BODY, 0, timeout)
                if p_status in (200, 207) and p_items:
                    homes = list(p_items[0]["calendar_home_set"])
                else:
                    errors.append(
                        f"principal {item['principal']} vrátil HTTP {p_status}")
            except RuntimeError as e:
                if "prihlásenie" in str(e):
                    raise
                errors.append(str(e))
        for home in homes:
            try:
                collections, note = _list_collections(src, home, timeout)
            except RuntimeError as e:
                if "prihlásenie" in str(e):
                    raise
                errors.append(str(e))
                continue
            if collections:
                return collections
            if note:
                errors.append(note)
        if not homes:
            # Zadaná adresa sama môže byť calendar-home-set bez toho,
            # aby to o sebe povedala. Skúsi sa výpis Depth 1.
            try:
                collections, note = _list_collections(src, start, timeout)
            except Exception:
                collections, note = [], ""
            if collections:
                return collections
            if note:
                errors.append(note)
            errors.append(f"{start} neprezradilo principal ani kolekcie")
    raise RuntimeError("CalDAV kolekcie som nenašlo: " + "; ".join(errors))

def discovery_source_lines(collections, user,
                           password_env="KAL_CALDAV_PASSWORD"):
    """Riadky do sources.txt pre objavené kolekcie. Názvy sa očistia
    od oddeľovača a zdvojené názvy dostanú číslo, aby --to vedelo,
    ktorý kalendár myslíš."""
    lines, used = [], set()
    for col in collections:
        name = re.sub(r"[|\r\n]+", "-", col["name"]).strip() or "kalendár"
        base, n = name, 2
        while name.casefold() in used:
            name = f"{base} {n}"
            n += 1
        used.add(name.casefold())
        line = f"caldav|{name}|{col['url']}|{user}"
        if password_env != "KAL_CALDAV_PASSWORD":
            line += f"|{password_env}"
        lines.append(line)
    return lines

def save_discovered_sources(lines):
    """Pripojí nové riadky do sources.txt. Existujúce URL sa
    neduplikujú a nič sa neprepisuje. Vráti (pridané, preskočené)."""
    config_dir().mkdir(parents=True, exist_ok=True)
    f = config_dir() / "sources.txt"
    known_urls = {s["loc"] for s in read_sources() if s["kind"] == "caldav"}
    added, skipped = [], 0
    for line in lines:
        url = line.split("|")[2]
        if url in known_urls:
            skipped += 1
            continue
        added.append(line)
        known_urls.add(url)
    if added:
        existing = f.read_text(encoding="utf-8") if f.exists() else ""
        with f.open("a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write("\n".join(added) + "\n")
        if not existing:
            f.chmod(0o600)
    return added, skipped

def pending_dir():
    return cache_dir() / "pending"

def queue_pending(src_name, uid, ics_text, href="", etag=""):
    """Offline zápis: udalosť čaká v cache a sync ju pošle, keď bude sieť."""
    d = pending_dir()
    d.mkdir(parents=True, exist_ok=True)
    f = d / (hashlib.sha256((src_name + uid).encode()).hexdigest()[:16] + ".json")
    f.write_text(json.dumps({"source": src_name, "uid": uid, "ics": ics_text,
                             "href": href, "etag": etag}), encoding="utf-8")
    return f

def flush_pending(notes):
    d = pending_dir()
    if not d.exists():
        return
    for f in sorted(d.glob("*.json")):
        try:
            item = json.loads(f.read_text(encoding="utf-8"))
            src = caldav_source(item["source"])
            if src is None:
                notes.append(f"čakajúci zápis {item['uid']}: zdroj {item['source']} už nie je v sources.txt")
                continue
            status, _ = caldav_put(src, item["uid"], item["ics"],
                                   item.get("href", ""), item.get("etag", ""))
            if status in (200, 201, 204):
                f.unlink()
                notes.append(f"odoslaný čakajúci zápis do {item['source']}")
            elif status == 412:
                notes.append(f"čakajúci zápis do {item['source']}: konflikt, udalosť sa medzitým zmenila na serveri")
            else:
                notes.append(f"čakajúci zápis do {item['source']}: server vrátil HTTP {status}, čaká ďalej")
        except Exception as e:
            notes.append(f"čakajúci zápis čaká na sieť ({type(e).__name__})")

def load_events(sync=True, demo=False):
    """Vráti (udalosti, správy). Bez siete číta offline cache a čestne to povie."""
    events, notes = [], []
    if demo:
        here = Path(__file__).resolve().parent / "example.ics"
        return parse_ical(here.read_text(encoding="utf-8"), "ukážka"), ["ukážkové dáta"]
    if sync:
        flush_pending(notes)
    sources = read_sources()
    for src in sources:
        name, loc = src["name"], src["loc"]
        cache = cache_path(name, loc)
        sidecar = cache.with_suffix(".json")
        if src["kind"] == "caldav":
            items = None
            if sync:
                try:
                    items = caldav_fetch(src)
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_text("\n".join(i["data"] for i in items), encoding="utf-8")
                    meta = {}
                    for i in items:
                        for ev in parse_ical(i["data"], name, readonly=False):
                            meta[ev.uid] = {"href": i["href"], "etag": i["etag"]}
                    sidecar.write_text(json.dumps(meta), encoding="utf-8")
                except Exception as e:
                    notes.append(f"{name}: {e}, čítam cache")
            if items is not None:
                for i in items:
                    for ev in parse_ical(i["data"], name, readonly=False):
                        ev.href, ev.etag = i["href"], i["etag"]
                        ev.source_kind, ev.source_name = "caldav", name
                        events.append(ev)
                continue
            if cache.exists():
                when = datetime.fromtimestamp(cache.stat().st_mtime).strftime("%d.%m. %H:%M")
                notes.append(f"{name}: offline cache z {when}")
                meta = {}
                if sidecar.exists():
                    try:
                        meta = json.loads(sidecar.read_text(encoding="utf-8"))
                    except Exception:
                        meta = {}
                for ev in parse_ical(cache.read_text(encoding="utf-8"), name, readonly=False):
                    m = meta.get(ev.uid, {})
                    ev.href, ev.etag = m.get("href", ""), m.get("etag", "")
                    ev.source_kind, ev.source_name = "caldav", name
                    events.append(ev)
            else:
                notes.append(f"{name}: žiadne dáta ani cache")
            continue
        text = None
        if sync:
            try:
                text = fetch(loc)
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(text, encoding="utf-8")
            except Exception as e:
                notes.append(f"{name}: sieť zlyhala ({type(e).__name__}), čítam cache")
        if text is None and cache.exists():
            text = cache.read_text(encoding="utf-8")
            when = datetime.fromtimestamp(cache.stat().st_mtime).strftime("%d.%m. %H:%M")
            notes.append(f"{name}: offline cache z {when}")
        if text is None:
            notes.append(f"{name}: žiadne dáta ani cache")
            continue
        events += parse_ical(text, name, readonly=True)
    lf = local_file()
    if lf.exists():
        events += parse_ical(lf.read_text(encoding="utf-8"), "lokálny", readonly=False)
    if not sources and not lf.exists():
        notes.append("žiadny zdroj, pridaj riadok do " + str(config_dir() / "sources.txt"))
    return events, notes

def esc(s):
    return s.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")

def _duration_trigger(minutes):
    minutes = int(minutes)
    if minutes % 1440 == 0:
        return f"-P{minutes // 1440}D"
    if minutes % 60 == 0:
        return f"-PT{minutes // 60}H"
    return f"-PT{minutes}M"

def event_ics(uid, summary, start, end=None, location="", description="",
              rrule="", organizer="", attendees=None, remind_minutes=None):
    fmt = "%Y%m%dT%H%M%S"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//pinK.vin//K.al//SK",
             "BEGIN:VEVENT", f"UID:{uid}",
             f"DTSTAMP:{datetime.now(timezone.utc).strftime(fmt)}Z",
             f"DTSTART:{start.strftime(fmt)}",
             f"DTEND:{(end or start + timedelta(hours=1)).strftime(fmt)}",
             "SUMMARY:" + esc(summary)]
    if location:
        lines.append("LOCATION:" + esc(location))
    if description:
        lines.append("DESCRIPTION:" + esc(description))
    if rrule:
        lines.append("RRULE:" + rrule)
    if organizer:
        lines.append("ORGANIZER:mailto:" + organizer)
    for email in attendees or []:
        lines.append("ATTENDEE;ROLE=REQ-PARTICIPANT;PARTSTAT=NEEDS-ACTION;"
                     "RSVP=TRUE:mailto:" + email)
    for minutes in remind_minutes or []:
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY",
                  "DESCRIPTION:" + esc(summary),
                  "TRIGGER:" + _duration_trigger(minutes), "END:VALARM"]
    lines += ["END:VEVENT", "END:VCALENDAR", ""]
    return "\n".join(lines)

def _wrap_event(raw):
    return ("BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//pinK.vin//K.al//SK\n"
            + raw.strip() + "\nEND:VCALENDAR\n")

def _bump_sequence(lines):
    fmt = "%Y%m%dT%H%M%S"
    out, seen_seq, seen_stamp = [], False, False
    for line in lines:
        if line.upper().startswith("SEQUENCE:"):
            try:
                line = f"SEQUENCE:{int(line.split(':', 1)[1]) + 1}"
            except ValueError:
                line = "SEQUENCE:1"
            seen_seq = True
        elif line.upper().startswith("DTSTAMP:"):
            line = f"DTSTAMP:{datetime.now(timezone.utc).strftime(fmt)}Z"
            seen_stamp = True
        out.append(line)
    insert = []
    if not seen_stamp:
        insert.append(f"DTSTAMP:{datetime.now(timezone.utc).strftime(fmt)}Z")
    if not seen_seq:
        insert.append("SEQUENCE:1")
    if insert:
        idx = next((i for i, l in enumerate(out)
                    if l.upper().startswith("UID:")), 0)
        out[idx + 1:idx + 1] = insert
    return out

def modify_ics_summary(ev, summary):
    """Upraví názov v pôvodnom VEVENT, ostatné polia vrátane účastníkov,
    pripomienok a cudzích rozšírení zostanú. Bez raw padne na prestavbu."""
    if not ev.raw:
        return event_ics(ev.uid, summary, ev.start.replace(tzinfo=None),
                         ev.end.replace(tzinfo=None) if ev.end else None,
                         ev.location, ev.description, ev.rrule,
                         ev.organizer, [a["email"] for a in ev.attendees])
    lines = []
    for line in ev.raw.strip().splitlines():
        if line.upper().startswith("SUMMARY:") or \
                line.upper().startswith("SUMMARY;"):
            line = "SUMMARY:" + esc(summary)
        lines.append(line)
    return _wrap_event("\n".join(_bump_sequence(lines)))

def modify_ics_partstat(ev, email, partstat):
    """Nastaví PARTSTAT účastníka v pôvodnom VEVENT a zvýši SEQUENCE.
    Vráti nové ICS, alebo None, keď účastník v udalosti nie je."""
    partstat = partstat.upper()
    if partstat not in ("ACCEPTED", "DECLINED", "TENTATIVE", "NEEDS-ACTION"):
        raise ValueError(f"neznámy PARTSTAT {partstat}")
    if not ev.raw:
        return None
    lines, found = [], False
    for line in ev.raw.strip().splitlines():
        if line.upper().startswith("ATTENDEE") and ":" in line:
            left, value = line.split(":", 1)
            if _mailto(value).lower() == email.lower():
                params = [p for p in left.split(";")[1:]
                          if not p.upper().startswith("PARTSTAT=")]
                line = ";".join(["ATTENDEE"] + params +
                                [f"PARTSTAT={partstat}"]) + ":" + value
                found = True
        lines.append(line)
    if not found:
        return None
    return _wrap_event("\n".join(_bump_sequence(lines)))

def add_caldav(summary, start, end=None, location="", source_name=None,
               attendees=None, organizer="", remind_minutes=None):
    """Pridá udalosť na CalDAV server cez PUT. Bez siete ju zaradí
    do offline fronty a sync ju odošle neskôr. Vráti (uid, správa).
    Pozvánku hosťom posiela server podľa svojho scheduling nastavenia,
    K.al samo email neposiela."""
    src = caldav_source(source_name)
    if src is None:
        raise RuntimeError("žiadny CalDAV zdroj v sources.txt")
    uid = "kal-" + hashlib.sha256(
        f"{summary}{start.isoformat()}{datetime.now().isoformat()}".encode()
    ).hexdigest()[:16] + "@pinkvin"
    if attendees and not organizer:
        organizer = (my_identities() or [src.get("user", "")])[0]
    ics = event_ics(uid, summary, start, end, location, organizer=organizer,
                    attendees=attendees, remind_minutes=remind_minutes)
    try:
        status, _ = caldav_put(src, uid, ics)
    except Exception as e:
        queue_pending(src["name"], uid, ics)
        return uid, f"bez siete ({type(e).__name__}), zápis čaká v offline fronte"
    if status in (200, 201, 204):
        return uid, f"uložené na CalDAV {src['name']}"
    if status == 401:
        raise RuntimeError("CalDAV odmietol prihlásenie, skontroluj meno a heslo")
    queue_pending(src["name"], uid, ics)
    return uid, f"server vrátil HTTP {status}, zápis čaká v offline fronte"

def update_caldav(ev, summary):
    src = caldav_source(ev.source_name)
    if src is None or not ev.href:
        raise RuntimeError("udalosti chýba CalDAV zdroj alebo href")
    ics = modify_ics_summary(ev, summary)
    try:
        status, _ = caldav_put(src, ev.uid, ics, ev.href, ev.etag)
    except Exception as e:
        queue_pending(src["name"], ev.uid, ics, ev.href, ev.etag)
        return f"bez siete ({type(e).__name__}), úprava čaká v offline fronte"
    if status in (200, 201, 204):
        return "upravené na CalDAV serveri"
    if status == 412:
        return "konflikt, udalosť sa medzitým zmenila na serveri, nič sa neprepísalo"
    return f"server vrátil HTTP {status}, nič sa neuložilo"

def rsvp_caldav(ev, partstat, me=""):
    """Odpovie na pozvánku: prepíše vlastný PARTSTAT cez PUT s ETagom.
    Odpoveď organizátorovi posiela server, ak má scheduling zapnutý."""
    src = caldav_source(ev.source_name)
    if src is None or not ev.href:
        raise RuntimeError("udalosti chýba CalDAV zdroj alebo href")
    ids = my_identities(me)
    mine = [a for a in ev.attendees if a["email"].lower() in ids]
    if not mine:
        raise RuntimeError("tvoj email nie je medzi účastníkmi, "
                           "nastav KAL_EMAIL alebo použi --me")
    email = mine[0]["email"]
    ics = modify_ics_partstat(ev, email, partstat)
    if ics is None:
        raise RuntimeError("účastníka sa v udalosti nepodarilo nájsť")
    try:
        status, _ = caldav_put(src, ev.uid, ics, ev.href, ev.etag)
    except Exception as e:
        queue_pending(src["name"], ev.uid, ics, ev.href, ev.etag)
        return f"bez siete ({type(e).__name__}), odpoveď čaká v offline fronte"
    labels = {"ACCEPTED": "prijaté", "DECLINED": "odmietnuté",
              "TENTATIVE": "možno", "NEEDS-ACTION": "bez odpovede"}
    if status in (200, 201, 204):
        return f"odpoveď uložená na CalDAV serveri: {labels[partstat.upper()]}"
    if status == 412:
        return "konflikt, udalosť sa medzitým zmenila na serveri, nič sa neprepísalo"
    return f"server vrátil HTTP {status}, nič sa neuložilo"

def delete_caldav(ev):
    src = caldav_source(ev.source_name)
    if src is None or not ev.href:
        raise RuntimeError("udalosti chýba CalDAV zdroj alebo href")
    status = caldav_delete(src, ev.href, ev.etag)
    if status in (200, 204, 404):
        return "zmazané z CalDAV servera"
    if status == 412:
        return "konflikt, udalosť sa medzitým zmenila na serveri, nič sa nezmazalo"
    return f"server vrátil HTTP {status}, nič sa nezmazalo"

def add_local(summary, start, end=None, location="", attendees=None,
              organizer="", remind_minutes=None):
    lf = local_file()
    lf.parent.mkdir(parents=True, exist_ok=True)
    uid = hashlib.sha256(f"{summary}{start.isoformat()}".encode()).hexdigest()[:16]
    if attendees and not organizer:
        organizer = (my_identities() or [""])[0]
    block = event_ics(f"kal-{uid}@pinkvin", summary, start, end, location,
                      organizer=organizer, attendees=attendees,
                      remind_minutes=remind_minutes).splitlines()[3:-1]
    if lf.exists() and "BEGIN:VCALENDAR" in lf.read_text(encoding="utf-8"):
        text = lf.read_text(encoding="utf-8").replace("END:VCALENDAR",
               "\n".join(block) + "\nEND:VCALENDAR")
    else:
        text = ("BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//pinK.vin//K.al//SK\n"
                + "\n".join(block) + "\nEND:VCALENDAR\n")
    lf.write_text(text, encoding="utf-8")
    return uid

# ---------- vykreslenie 80x25 ----------
def header(view, title, today):
    clock = datetime.now().strftime("%H:%M")
    right = f"{DAYS_SK[today.weekday()]} {today.day}.{today.month}.  {clock}"
    line1 = pad(f"|°> K.al          {title}", 80 - width(right)) + right
    tabs = []
    for v, label in [("month", "Mesiac"), ("agenda", "Agenda")]:
        tabs.append(f"[ {label} ]" if v == view else f"  {label}  ")
    line3 = " ".join(tabs) + "        / hľadať   n nová   s sync   ? pomoc   q koniec"
    return [C.mint(clip(line1, 80)), C.dim("─" * 80), clip(line3, 80), ""]

def footer(lines):
    lines = lines[:23]
    while len(lines) < 23:
        lines.append("")
    return lines

def render_month(events, year, month, selected, today):
    title = f"{MONTHS_SK[month-1]} {year}"
    lines = header("month", title, today)
    lines.append("   " + "".join(pad(d, 11) for d in DAYS_SHORT).rstrip())
    weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(year, month)
    by_day = {}
    for ev in expand(events, weeks[0][0], weeks[-1][-1]):
        d = ev.start.date()
        while d <= (ev.end.date() - timedelta(days=1) if ev.all_day else ev.end.date()):
            by_day.setdefault(d, []).append(ev)
            d += timedelta(days=1)
            if d > weeks[-1][-1]:
                break
    border = lambda l, m, r: l + m.join("─" * 10 for _ in range(7)) + r
    lines.append(border("┌", "┬", "┐"))
    for wi, week in enumerate(weeks[:5]):
        row1, row2 = [], []
        for d in week:
            num = f"[{d.day}]" if d == selected else str(d.day)
            if d == today:
                num = C.pink(num)
            elif d.month != month:
                num = C.dim(num)
            row1.append(pad(" " + num, 10))
            evs = by_day.get(d, [])
            marks = ""
            for ev in evs[:4]:
                marks += "●"
            if len(evs) > 4:
                marks += "+"
            row2.append(pad(" " + (C.mint(marks) if marks else ""), 10))
        lines.append("│" + "│".join(row1) + "│")
        lines.append("│" + "│".join(row2) + "│")
        lines.append(border("├", "┼", "┤") if wi < min(5, len(weeks)) - 1 else border("└", "┴", "┘"))
    sel_evs = by_day.get(selected, [])
    info = f"▸ {DAYS_SK[selected.weekday()]} {selected.day}.{selected.month}."
    if sel_evs:
        info += "  " + ", ".join(clip(e.summary, 24) for e in sel_evs[:2])
    else:
        info += "  nič"
    lines.append(clip(info, 80))
    lines.append(C.dim("←→↑↓ deň   PgUp/PgDn mesiac   Enter agenda dňa   t dnes   Tab pohľad"))
    return footer(lines)

def agenda_events(events, start, days=30, query=""):
    evs = expand(events, start, start + timedelta(days=days))
    evs = [e for e in evs if e.end.date() >= start]
    if query:
        q = query.lower()
        evs = [e for e in evs if q in e.summary.lower() or q in e.location.lower()
               or q in e.description.lower() or q in e.organizer.lower()
               or any(q in a["email"].lower() or q in a["name"].lower()
                      for a in e.attendees)]
    return evs

def render_agenda(events, start, today, selected_idx=0, query=""):
    lines = header("agenda", "agenda" + (f"  /{query}" if query else ""), today)
    evs = agenda_events(events, start, 60, query)
    if not evs:
        lines += ["", "  Žiadne udalosti. Skontroluj zdroje alebo stlač s na synchronizáciu."]
    shown, last_day = 0, None
    for i, ev in enumerate(evs):
        d = ev.start.date()
        if d != last_day:
            if shown >= 14:
                break
            label = ("DNES  " if d == today else "") + \
                    f"{DAYS_SK[d.weekday()].upper()} {d.day}.{d.month}." + \
                    (f"{d.year}" if d.year != today.year else "")
            lines.append(C.mint(clip(label + " " + "─" * 80, 80)))
            last_day = d
        if shown >= 14:
            break
        when = "celý deň" if ev.all_day else ev.start.strftime("%H:%M")
        mark = "▸" if i == selected_idx else " "
        cal = C.dim(clip(ev.calendar, 14))
        title = ev.summary + (" [pozvánka]" if invite_state(ev)[1] else "")
        row = f"{mark} {pad(when, 9)} {pad(clip(title, 44), 44)} {cal}"
        lines.append(C.pink(row) if i == selected_idx else row)
        shown += 1
    lines.append(C.dim("j/k alebo ↑↓ pohyb   Enter detail   / hľadať   t dnes   Tab pohľad"))
    return footer(lines), evs

def render_detail(ev, today):
    lines = header("agenda", "detail udalosti", today)
    def row(label, value):
        return "│  " + pad(label, 12) + pad(clip(str(value), 62), 62) + "│"
    if ev.all_day:
        when = f"{DAYS_SK[ev.start.weekday()]} {ev.start.day}. {MONTHS_GEN[ev.start.month-1]} {ev.start.year}, celý deň"
    else:
        when = (f"{DAYS_SK[ev.start.weekday()]} {ev.start.day}. {MONTHS_GEN[ev.start.month-1]} "
                f"{ev.start.year}, {ev.start.strftime('%H:%M')} až {ev.end.strftime('%H:%M')}")
    lines.append("┌" + "─" * 78 + "┐")
    lines.append("│  " + pad(C.bold(clip(ev.summary, 74)), 76) + "│")
    lines.append("│  " + "─" * 74 + "  │")
    lines.append(row("Kedy", when))
    lines.append(row("Kalendár", ev.calendar or "-"))
    lines.append(row("Miesto", ev.location or "-"))
    lines.append(row("Opakovanie", ev.rrule or "žiadne"))
    rems = reminder_times(ev)
    lines.append(row("Pripomienka", ", ".join(
        f"{when.strftime('%d.%m. %H:%M')} ({alarm['trigger']})"
        for when, alarm in rems) or "-"))
    lines.append(row("Stav", ev.status or "-"))
    if ev.organizer:
        lines.append(row("Organizátor",
                         ev.organizer_name or ev.organizer))
    if ev.attendees:
        labels = {"ACCEPTED": "prijal", "DECLINED": "odmietol",
                  "TENTATIVE": "možno", "NEEDS-ACTION": "čaká"}
        people = ", ".join(
            f"{a['name'] or a['email']} ({labels.get(a['partstat'], a['partstat'].lower())})"
            for a in ev.attendees)
        wrapped = textwrap.wrap(people, 62) or ["-"]
        lines.append(row("Účastníci", wrapped[0]))
        for part in wrapped[1:2]:
            lines.append(row("", part))
    lines.append("│" + " " * 78 + "│")
    lines.append(row("Poznámka", ""))
    for part in textwrap.wrap(ev.description or "-", 72)[:2 if ev.attendees else 4]:
        lines.append("│  " + pad(part, 76) + "│")
    lines.append("│" + " " * 78 + "│")
    if ev.source_kind == "caldav":
        src = "CalDAV kalendár, e upraví názov, d zmaže, zápis ide cez PUT."
    elif ev.source_readonly:
        src = "Zdroj len na čítanie. Úpravu K.al odmietne a povie prečo."
    else:
        src = "Lokálny kalendár, zápis je možný."
    lines.append("│  " + pad(C.dim(src), 76) + "│")
    lines.append("└" + "─" * 78 + "┘")
    lines.append("")
    if invite_state(ev)[0] and ev.source_kind == "caldav":
        lines.append(C.dim("a prijať   m možno   x odmietnuť   Esc späť   q koniec"))
    else:
        lines.append(C.dim("Esc späť na agendu   q koniec"))
    lines.append(C.dim("Heslo CalDAV je v premennej prostredia alebo ho K.al vypýta, v texte nie je."))
    return footer(lines)

def show(lines):
    out = []
    for line in lines[:25]:
        out.append(C.bg(pad(clip(line, 80), 80)) if C.on else pad(clip(line, 80), 80))
    sys.stdout.write("\n".join(out) + "\n")

# ---------- interaktívny režim ----------
def read_key():
    import termios, tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            import select
            if not select.select([fd], [], [], 0.05)[0]:
                return "esc"
            seq = sys.stdin.read(2)
            if seq == "[A": return "up"
            if seq == "[B": return "down"
            if seq == "[C": return "right"
            if seq == "[D": return "left"
            if seq in ("[5", "[6"):
                sys.stdin.read(1)
                return "pgup" if seq == "[5" else "pgdn"
            return "esc"
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)

def prompt_text(label):
    sys.stdout.write("\033[25;1H" + C.bg(pad(label, 80)) + "\033[25;" + str(width(label) + 1) + "H")
    sys.stdout.flush()
    return sys.stdin.readline().strip()

def interactive(events, notes, today):
    view, selected, idx, query, detail = "month", today, 0, "", None
    while True:
        sys.stdout.write("\033[H\033[2J")
        if detail is not None:
            lines = render_detail(detail, today)
        elif view == "month":
            lines = render_month(events, selected.year, selected.month, selected, today)
        else:
            lines, evs = render_agenda(events, selected, today, idx, query)
        if notes:
            lines[22] = C.dim(clip("  ".join(notes), 80))
        show(lines)
        key = read_key()
        if key in ("q", "\x03"):
            break
        if detail is not None:
            if key in ("esc", "\r", "\n"):
                detail = None
            elif key == "d" and detail.source_kind == "caldav":
                if prompt_text("naozaj zmazať? a/n: ").lower().startswith("a"):
                    try:
                        notes = [delete_caldav(detail)]
                    except Exception as e:
                        notes = [str(e)]
                    detail = None
                    events, more = load_events(sync=True)
                    notes += more
            elif key in ("a", "m", "x") and detail.source_kind == "caldav" \
                    and invite_state(detail)[0]:
                partstat = {"a": "ACCEPTED", "m": "TENTATIVE",
                            "x": "DECLINED"}[key]
                label = {"a": "prijať", "m": "možno", "x": "odmietnuť"}[key]
                if prompt_text(f"odpovedať {label}? a/n: ").lower().startswith("a"):
                    try:
                        notes = [rsvp_caldav(detail, partstat)]
                    except Exception as e:
                        notes = [str(e)]
                    detail = None
                    events, more = load_events(sync=True)
                    notes += more
            elif key == "e" and detail.source_kind == "caldav":
                title = prompt_text("nový názov: ")
                if title:
                    try:
                        notes = [update_caldav(detail, title)]
                    except Exception as e:
                        notes = [str(e)]
                    detail = None
                    events, more = load_events(sync=True)
                    notes += more
            continue
        if key == "\t":
            view = "agenda" if view == "month" else "month"
        elif key == "t":
            selected, idx = today, 0
        elif key == "s":
            events, notes = load_events(sync=True)
        elif key == "/":
            query = prompt_text("hľadať: ")
            view, idx = "agenda", 0
        elif key == "n":
            title = prompt_text("názov udalosti: ")
            when = prompt_text("kedy RRRR-MM-DD HH:MM: ")
            caldav_names = [s["name"] for s in read_sources() if s["kind"] == "caldav"]
            where = prompt_text("kam, prázdne lokálny" +
                                (f", CalDAV: {', '.join(caldav_names)}" if caldav_names else "") + ": ")
            try:
                start = datetime.strptime(when, "%Y-%m-%d %H:%M")
                if where and where in caldav_names:
                    _, msg = add_caldav(title, start, source_name=where)
                    events, more = load_events(sync=True)
                    notes = [msg] + more
                elif where:
                    notes = [f"kalendár {where} nepoznám, nič sa neuložilo"]
                else:
                    add_local(title, start)
                    events, notes = load_events(sync=False)
                    notes = ["uložené do lokálneho kalendára"]
            except ValueError:
                notes = ["zlý formát dátumu, nič sa neuložilo"]
            except Exception as e:
                notes = [str(e)]
        elif key == "?":
            notes = ["šípky a j/k pohyb, Enter detail, Tab pohľad, / hľadať, n nová, s sync, q koniec"]
        elif view == "month":
            step = {"left": -1, "right": 1, "up": -7, "down": 7,
                    "h": -1, "l": 1, "k": -7, "j": 7}.get(key)
            if step:
                selected += timedelta(days=step)
            elif key in ("pgup", "pgdn"):
                m = selected.month + (1 if key == "pgdn" else -1)
                y = selected.year + (m - 1) // 12
                m = (m - 1) % 12 + 1
                selected = selected.replace(year=y, month=m,
                    day=min(selected.day, calendar.monthrange(y, m)[1]))
            elif key in ("\r", "\n"):
                view, idx = "agenda", 0
        else:
            evs = agenda_events(events, selected, 60, query)
            if key in ("down", "j"):
                idx = min(idx + 1, max(0, len(evs) - 1))
            elif key in ("up", "k"):
                idx = max(0, idx - 1)
            elif key in ("\r", "\n") and evs:
                detail = evs[idx]
    sys.stdout.write("\033[H\033[2J")

def main(argv=None):
    p = argparse.ArgumentParser(prog="kal", description="K.al, kalendár pre pinK.vin")
    p.add_argument("--demo", action="store_true", help="ukážkové dáta")
    p.add_argument("--offline", action="store_true", help="len offline cache, bez siete")
    p.add_argument("--sync", action="store_true", help="synchronizovať a skončiť")
    p.add_argument("--month", help="mesiac RRRR-MM, vypíše a skončí")
    p.add_argument("--agenda", action="store_true", help="vypíše agendu a skončí")
    p.add_argument("--detail", type=int, help="detail N-tej udalosti z agendy")
    p.add_argument("--date", help="dátum RRRR-MM-DD")
    p.add_argument("--search", default="", help="hľadať v agende")
    p.add_argument("--add", help="pridať udalosť: názov, kam určí --to")
    p.add_argument("--to", help="názov CalDAV kalendára zo sources.txt, bez neho lokálny")
    p.add_argument("--delete-uid", help="zmazať CalDAV udalosť podľa UID")
    p.add_argument("--edit-uid", help="upraviť názov CalDAV udalosti podľa UID")
    p.add_argument("--summary", help="nový názov pre --edit-uid")
    p.add_argument("--when", help="kedy RRRR-MM-DD HH:MM")
    p.add_argument("--discover", metavar="URL",
                   help="objaviť CalDAV kolekcie zo servera cez PROPFIND")
    p.add_argument("--user", help="používateľ pre --discover")
    p.add_argument("--password-env", default="KAL_CALDAV_PASSWORD",
                   help="premenná prostredia s heslom pre --discover")
    p.add_argument("--save-sources", action="store_true",
                   help="objavené kolekcie pripojiť do sources.txt")
    p.add_argument("--reminders", action="store_true",
                   help="vypíše pripomienky na najbližších 7 dní")
    p.add_argument("--tmux-status", action="store_true",
                   help="jeden riadok pre tmux status-right, len z cache")
    p.add_argument("--tmux-conf", action="store_true",
                   help="vypíše nastavenie do tmux.conf")
    p.add_argument("--notify-due", action="store_true",
                   help="splatné pripomienky raz, s --tmux-status aj do tmux")
    p.add_argument("--invites", action="store_true",
                   help="vypíše pozvánky, čakajúce na odpoveď prvé")
    p.add_argument("--me", default="",
                   help="tvoj email pre pozvánky, inak KAL_EMAIL alebo zdroj")
    p.add_argument("--rsvp", metavar="UID",
                   help="odpovedať na pozvánku podľa UID")
    p.add_argument("--partstat",
                   choices=["accepted", "declined", "tentative", "needs-action"],
                   help="odpoveď pre --rsvp")
    p.add_argument("--invite", action="append", default=[], metavar="EMAIL",
                   help="pozvať účastníka pri --add, dá sa opakovať")
    p.add_argument("--organizer", default="",
                   help="organizátor pri --add s --invite")
    p.add_argument("--remind", action="append", type=int, default=[],
                   metavar="MINUT",
                   help="pripomienka minút pred začiatkom pri --add")
    p.add_argument("--no-color", action="store_true")
    p.add_argument("--version", action="store_true")
    a = p.parse_args(argv)
    if a.version:
        print(f"K.al {VERSION}"); return 0
    if a.tmux_conf:
        print(TMUX_CONF, end=""); return 0
    C.on = not a.no_color and "NO_COLOR" not in os.environ and sys.stdout.isatty()
    today = date.today()
    selected = datetime.strptime(a.date, "%Y-%m-%d").date() if a.date else today
    if a.discover:
        server, user = a.discover, a.user
        known = caldav_source(server)
        if known is not None:
            server, user = known["loc"], user or known["user"]
        if not user and "@" in server and "://" not in server:
            user = server
        if not user:
            print("chýba --user používateľ", file=sys.stderr); return 2
        try:
            collections = caldav_discover(server, user, a.password_env)
        except Exception as e:
            print(str(e), file=sys.stderr); return 2
        for col in collections:
            marks = []
            if col["readonly"]:
                marks.append("len na čítanie")
            if col["components"] and col["components"] != ["VEVENT"]:
                marks.append(", ".join(col["components"]))
            print(col["name"] + (f" ({'; '.join(marks)})" if marks else ""))
            print(f"  {col['url']}")
            if col["description"]:
                print(f"  {col['description']}")
        lines = discovery_source_lines(collections, user, a.password_env)
        print()
        print("Riadky do " + str(config_dir() / "sources.txt") + ":")
        for line in lines:
            print(line)
        if a.save_sources:
            added, skipped = save_discovered_sources(lines)
            print(f"pridané: {len(added)}, už tam bolo: {skipped}")
        return 0
    if a.add:
        if not a.when:
            print("chýba --when RRRR-MM-DD HH:MM", file=sys.stderr); return 2
        start = datetime.strptime(a.when, "%Y-%m-%d %H:%M")
        if a.to:
            try:
                uid, msg = add_caldav(a.add, start, source_name=a.to,
                                      attendees=a.invite,
                                      organizer=a.organizer or a.me,
                                      remind_minutes=a.remind)
            except RuntimeError as e:
                print(str(e), file=sys.stderr); return 2
            print(msg); print(uid); return 0
        add_local(a.add, start, attendees=a.invite,
                  organizer=a.organizer or a.me, remind_minutes=a.remind)
        print("uložené do lokálneho kalendára"); return 0
    if a.tmux_status:
        events, _ = load_events(sync=a.sync, demo=a.demo)
        if a.notify_due:
            notify_due(events, use_tmux=True)
        status = tmux_status(events)
        if status:
            print(status)
        return 0
    if a.delete_uid or a.edit_uid or a.rsvp:
        events, notes = load_events(sync=not a.offline, demo=a.demo)
        uid = a.delete_uid or a.edit_uid or a.rsvp
        ev = next((e for e in events if e.uid == uid and e.source_kind == "caldav"), None)
        if ev is None:
            print("CalDAV udalosť s týmto UID som nenašlo", file=sys.stderr); return 2
        try:
            if a.delete_uid:
                print(delete_caldav(ev))
            elif a.rsvp:
                if not a.partstat:
                    print("chýba --partstat", file=sys.stderr); return 2
                partstat = {"accepted": "ACCEPTED", "declined": "DECLINED",
                            "tentative": "TENTATIVE",
                            "needs-action": "NEEDS-ACTION"}[a.partstat]
                print(rsvp_caldav(ev, partstat, me=a.me))
            elif a.summary:
                print(update_caldav(ev, a.summary))
            else:
                print("chýba --summary", file=sys.stderr); return 2
        except Exception as e:
            print(str(e), file=sys.stderr); return 2
        return 0
    events, notes = load_events(sync=not a.offline, demo=a.demo)
    if a.notify_due:
        for line in notify_due(events, use_tmux=True):
            print(line)
        return 0
    if a.reminders:
        rems = upcoming_reminders(events, days=7)
        if not rems:
            print("žiadne pripomienky na najbližších 7 dní")
        for rem in rems:
            ev = rem["event"]
            print(f"{rem['when'].strftime('%d.%m. %H:%M')}  "
                  f"{ev.start.strftime('%d.%m. %H:%M')}  {ev.summary}  "
                  f"({ev.calendar})")
        return 0
    if a.invites:
        invs = invite_events(events, me=a.me)
        if not invs:
            print("žiadne pozvánky")
        for ev in invs:
            _, waiting, mine = invite_state(ev, a.me)
            state = "čaká na odpoveď" if waiting else \
                (mine["partstat"].lower() if mine else "pozvánka")
            print(f"{ev.start.strftime('%d.%m.%Y %H:%M')}  {ev.summary}  "
                  f"od {ev.organizer_name or ev.organizer}  [{state}]")
            print(f"  UID: {ev.uid}")
        return 0
    if a.sync:
        print("\n".join(notes) or "synchronizované")
        print(f"udalostí: {len(events)}"); return 0
    if a.month:
        y, m = [int(x) for x in a.month.split("-")]
        show(render_month(events, y, m, selected, today)); return 0
    if a.detail is not None:
        evs = agenda_events(events, selected, 60, a.search)
        if not (0 <= a.detail < len(evs)):
            print("taká udalosť v agende nie je", file=sys.stderr); return 2
        show(render_detail(evs[a.detail], today)); return 0
    if a.agenda or not sys.stdout.isatty():
        lines, _ = render_agenda(events, selected, today, 0, a.search)
        if notes:
            lines[22] = clip("  ".join(notes), 80)
        show(lines); return 0
    interactive(events, notes, today)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
