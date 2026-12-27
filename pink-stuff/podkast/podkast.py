#!/usr/bin/env python3
# |°> podK.ast, podcasty pre pinK.vin z pinK.stuff. Len štandardná knižnica.
# RSS odbery, offline cache, sťahovanie a prehrávanie cez mpv v 80x25.
# Farby pinK.vin: námornícka modrá #071A2B, ľadová biela #EEF5F7,
# mätová #7FE0B0, ružová #FF7BAC.
import argparse, hashlib, html, json, os, re, shlex, socket, subprocess, sys
import threading, time, unicodedata, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

VERSION = "0.1.0"
DAYS_SK = ["pondelok", "utorok", "streda", "štvrtok", "piatok", "sobota", "nedeľa"]
SPEEDS = [0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0]
DEFAULT_SUBSCRIPTIONS = [
    ("Nočná pyramída, hosť (STVR)",
     "http://api.stvr.sk/xml/applepodcast_archive.xml?series=11436"),
    ("Dobré ráno (SME)", "https://anchor.fm/s/8a651488/podcast/rss"),
]
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wav", ".flac"}
TYPE_EXTS = {"audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a",
             "audio/ogg": ".ogg", "audio/opus": ".opus", "audio/aac": ".aac",
             "audio/wav": ".wav", "audio/flac": ".flac"}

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

def fold(s):
    """Malé písmená bez diakritiky, na hľadanie a porovnávanie názvov."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", s.lower())
                   if not unicodedata.combining(ch))

def fmt_duration(sec):
    if not sec:
        return "--:--"
    sec = int(round(sec))
    h, rest = divmod(sec, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

def fmt_speed(v):
    return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") + "x"

def fmt_size(n):
    if not n:
        return ""
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.0f} MB".replace(".", ",")
    return f"{n / 1024:.0f} kB"

def relative_date(dt, now=None):
    if dt is None:
        return "bez dátumu"
    now = now or datetime.now().astimezone()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=now.tzinfo)
    local = dt.astimezone(now.tzinfo)
    days = (now.date() - local.date()).days
    if days == 0:
        return "dnes " + local.strftime("%H:%M")
    if days == 1:
        return "včera"
    if 2 <= days <= 6:
        return DAYS_SK[local.weekday()]
    if local.year == now.year:
        return f"{local.day}.{local.month}."
    return f"{local.day}.{local.month}.{local.year}"

def new_label(n):
    if n <= 0:
        return ""
    if n == 1:
        return "1 nová"
    if n <= 4:
        return f"{n} nové"
    return f"{n} nových"

def sanitize(name, limit=90):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return clip(name, limit).strip(" .") or "epizóda"

# ---------- dáta ----------
@dataclass
class Episode:
    podcast: str = ""
    feed_url: str = ""
    title: str = "(bez názvu)"
    guid: str = ""
    url: str = ""
    pubdate: datetime = None
    duration: int = 0
    description: str = ""
    size: int = 0
    media_type: str = ""

    @property
    def key(self):
        raw = self.feed_url + "\n" + (self.guid or self.url or self.title)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

@dataclass
class Podcast:
    name: str = ""
    url: str = ""
    title: str = ""
    description: str = ""
    episodes: list = field(default_factory=list)
    note: str = ""

    @property
    def last_episode(self):
        return self.episodes[0] if self.episodes else None

@dataclass
class Library:
    podcasts: list = field(default_factory=list)
    state: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    demo: bool = False

    def all_episodes(self):
        return [ep for pod in self.podcasts for ep in pod.episodes]

# ---------- cesty ----------
def config_dir():
    return Path(os.environ.get("PODKAST_CONFIG", Path.home() / ".config" / "podkast"))

def cache_dir():
    return Path(os.environ.get("PODKAST_CACHE", Path.home() / ".cache" / "podkast"))

def state_file():
    if os.environ.get("PODKAST_STATE"):
        return Path(os.environ["PODKAST_STATE"])
    base = Path(os.environ.get("PODKAST_DATA", Path.home() / ".local" / "share" / "podkast"))
    return base / "state.json"

def download_dir():
    return Path(os.environ.get("PODKAST_DOWNLOADS", Path.home() / "Podcasty"))

def subscriptions_file():
    return config_dir() / "subscriptions.txt"

# ---------- odbery ----------
def write_subscriptions(subs):
    f = subscriptions_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# podK.ast odbery, formát Názov | RSS URL, # je komentár"]
    lines += [f"{name} | {url}" for name, url in subs]
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")

def read_subscriptions():
    f = subscriptions_file()
    subs = []
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" in line:
                name, url = [x.strip() for x in line.split("|", 1)]
            else:
                name, url = "", line
            if url:
                subs.append((name or url, url))
    return subs

def ensure_subscriptions():
    """Pri prvom spustení zapíše predvolené dva feedy. Vráti zoznam odberov."""
    if not subscriptions_file().exists():
        write_subscriptions(DEFAULT_SUBSCRIPTIONS)
    return read_subscriptions()

def add_subscription(url, name=""):
    """Pridá odber. Vráti (názov, url, vytvorený, správa).
    Názov bez zadania vezme z feedu, pri zlyhaní siete z adresy,
    odber sa zapíše tak či tak a sync to skúsi znova."""
    url = url.strip()
    if not url:
        raise ValueError("prázdna RSS adresa")
    subs = ensure_subscriptions()
    for old_name, old_url in subs:
        if old_url == url:
            return old_name, old_url, False, f"tento feed už odoberáš: {old_name}"
    note = ""
    if not name:
        try:
            name = parse_rss(fetch_bytes(url), url).title
        except Exception as e:
            note = f"feed sa zatiaľ nepodarilo načítať ({type(e).__name__}), sync to skúsi znova"
        if not name:
            host = urllib.parse.urlparse(url).netloc
            name = host or Path(url).stem or "podcast"
    subs.append((name, url))
    write_subscriptions(subs)
    return name, url, True, note or f"pridalo som odber: {name}"

def remove_subscription(url):
    subs = read_subscriptions()
    kept = [(n, u) for n, u in subs if u != url]
    if len(kept) == len(subs):
        return False
    write_subscriptions(kept)
    return True

# ---------- stav ----------
def empty_state():
    return {"episodes": {}, "feeds": {}}

def load_state():
    f = state_file()
    if f.exists():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("episodes", {})
                data.setdefault("feeds", {})
                return data
        except Exception:
            pass
    return empty_state()

def save_state(state):
    f = state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)

def entry(state, ep, create=False):
    eps = state.setdefault("episodes", {})
    if ep.key not in eps and create:
        eps[ep.key] = {"title": ep.title, "podcast": ep.podcast, "url": ep.url,
                       "duration": ep.duration, "position": 0, "played": False,
                       "is_new": False, "downloaded": "", "downloaded_at": ""}
    return eps.get(ep.key, {})

def is_new(state, ep):
    e = entry(state, ep)
    return bool(e.get("is_new")) and not e.get("played") and not e.get("position")

def new_count(state, podcast):
    return sum(1 for ep in podcast.episodes if is_new(state, ep))

def downloaded_count(state, podcast):
    return sum(1 for ep in podcast.episodes if entry(state, ep).get("downloaded"))

def ep_status(state, ep):
    """Hlavný stav epizódy. Stiahnutá sa pridá šípkou, ak nie je hlavný stav."""
    e = entry(state, ep)
    if e.get("played"):
        base = "vypočuté"
    elif e.get("position"):
        base = "rozpočúvané"
    elif e.get("downloaded"):
        base = "stiahnutá"
    elif is_new(state, ep):
        base = "nová"
    else:
        base = "online"
    if e.get("downloaded") and base != "stiahnutá":
        base += " ↓"
    return base

def mark_played(state, ep, played=True):
    e = entry(state, ep, create=True)
    e["played"] = played
    e["is_new"] = False
    if played:
        e["position"] = 0
    e["title"], e["podcast"], e["url"] = ep.title, ep.podcast, ep.url
    return e

def set_position(state, ep, position, duration=0):
    """Uloží pozíciu. Pri konci označí epizódu ako vypočutú."""
    e = entry(state, ep, create=True)
    duration = duration or ep.duration or e.get("duration", 0)
    e["title"], e["podcast"], e["url"] = ep.title, ep.podcast, ep.url
    if duration:
        e["duration"] = int(duration)
    if position and position > 0:
        e["is_new"] = False
    if duration and position >= duration - 3:
        e["played"] = True
        e["position"] = 0
    else:
        e["position"] = max(0, float(position or 0))
        if e["position"] > 0:
            e["played"] = False
    return e

def resume_position(state, ep):
    e = entry(state, ep)
    pos = float(e.get("position") or 0)
    if e.get("played") or pos < 5:
        return 0
    if ep.duration and pos >= ep.duration - 3:
        return 0
    return pos

# ---------- RSS parser, len štandardná knižnica ----------
def _localname(tag):
    return tag.rsplit("}", 1)[-1].lower()

def _child_text(el, names):
    for child in el:
        if _localname(child.tag) in names and child.text and child.text.strip():
            return child.text.strip()
    return ""

def strip_html(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()

def parse_duration(value):
    value = (value or "").strip()
    if not value:
        return 0
    try:
        if ":" in value:
            parts = [float(p) for p in value.split(":")]
            total = 0
            for p in parts:
                total = total * 60 + p
            return int(round(total))
        return int(round(float(value)))
    except ValueError:
        return 0

def parse_pubdate(value):
    value = (value or "").strip()
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        dt = None
    if dt is None:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt

def _episode_from_item(item, podcast_name, feed_url):
    title = _child_text(item, {"title"}) or "(bez názvu)"
    guid = _child_text(item, {"guid", "id"})
    pubdate = parse_pubdate(_child_text(item, {"pubdate", "published", "updated", "date"}))
    description = strip_html(_child_text(item, {"description", "summary", "subtitle"}))
    duration, url, size, media_type = 0, "", 0, ""
    for child in item:
        name = _localname(child.tag)
        if name == "duration":
            duration = parse_duration(child.text or "")
        elif name == "enclosure" and child.get("url"):
            url = child.get("url").strip()
            media_type = (child.get("type") or "").strip()
            try:
                size = int(child.get("length") or 0)
            except ValueError:
                size = 0
        elif name == "link":
            href = (child.get("href") or child.text or "").strip()
            rel = (child.get("rel") or "").strip()
            if href and rel == "enclosure":
                url = href
                media_type = (child.get("type") or media_type).strip()
            elif href and not url and Path(urllib.parse.urlparse(href).path).suffix.lower() in AUDIO_EXTS:
                url = href
    if not url:
        return None
    return Episode(podcast=podcast_name, feed_url=feed_url, title=title, guid=guid,
                   url=url, pubdate=pubdate, duration=duration,
                   description=description, size=size, media_type=media_type)

def parse_rss(data, feed_url="", fallback_name=""):
    """Rozparsuje RSS 2.0 aj základný Atom. Epizódy bez zvukového
    odkazu (enclosure) preskočí, nedajú sa prehrať ani stiahnuť."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    root = ET.fromstring(data.lstrip(b"\xef\xbb\xbf"))
    channel = root
    for el in root.iter():
        if _localname(el.tag) in ("channel", "feed"):
            channel = el
            break
    title = _child_text(channel, {"title"}) or fallback_name
    podcast = Podcast(name=fallback_name or title, url=feed_url, title=title,
                      description=strip_html(_child_text(channel, {"description", "subtitle"})))
    items = [el for el in channel if _localname(el.tag) in ("item", "entry")]
    if not items:
        items = [el for el in root.iter() if _localname(el.tag) in ("item", "entry")]
    for item in items:
        ep = _episode_from_item(item, podcast.name, feed_url)
        if ep:
            podcast.episodes.append(ep)
    podcast.episodes.sort(key=lambda e: e.pubdate or datetime.min.replace(tzinfo=timezone.utc),
                          reverse=True)
    return podcast

# ---------- sieť a offline cache ----------
def fetch_bytes(loc, timeout=15):
    if loc.startswith(("http://", "https://")):
        req = urllib.request.Request(loc, headers={"User-Agent": f"podK.ast/{VERSION} pinK.vin"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    if loc.startswith("file://"):
        return Path(urllib.request.url2pathname(urllib.parse.urlparse(loc).path)).read_bytes()
    return Path(loc).expanduser().read_bytes()

def cache_path(name, url):
    slug = re.sub(r"[^a-z0-9]+", "-", fold(name)).strip("-") or "podcast"
    digest = hashlib.sha256(url.encode()).hexdigest()[:8]
    return cache_dir() / f"{slug}-{digest}.rss"

def _register_episodes(state, podcast, first_sync):
    """Nové epizódy označí len pri ďalších syncoch. Pri prvom odbere
    by bol celý archív nový a počet nových by nič nehovoril."""
    for ep in podcast.episodes:
        known = ep.key in state.setdefault("episodes", {})
        e = entry(state, ep, create=True)
        if not known and not first_sync:
            e["is_new"] = True
        e["title"], e["podcast"], e["url"] = ep.title, ep.podcast, ep.url
        if ep.duration:
            e["duration"] = ep.duration

def sync_feed(name, url, state):
    """Stiahne feed do cache a vráti Podcast. Pri chybe číta cache
    a čestne to povie v poznámke podcastu."""
    cache = cache_path(name, url)
    try:
        data = fetch_bytes(url)
        podcast = parse_rss(data, url, fallback_name=name)
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".rss.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, cache)
        first_sync = url not in state.setdefault("feeds", {})
        _register_episodes(state, podcast, first_sync)
        state["feeds"][url] = {"name": name,
                               "last_sync": datetime.now().astimezone().isoformat()}
        return podcast
    except Exception as e:
        if cache.exists():
            podcast = parse_rss(cache.read_bytes(), url, fallback_name=name)
            when = datetime.fromtimestamp(cache.stat().st_mtime).strftime("%d.%m. %H:%M")
            podcast.note = f"{name}: sieť zlyhala ({type(e).__name__}), offline cache z {when}"
            return podcast
        return Podcast(name=name, url=url, title=name,
                       note=f"{name}: feed sa nepodarilo načítať ({type(e).__name__}) a cache ešte nie je")

def load_library(sync=False, offline=False):
    """Načíta odbery z cache. Chýbajúcu cache pri prvom spustení
    dosynchronizuje, ak nie je offline. sync=True obnoví všetky feedy."""
    subs = ensure_subscriptions()
    state = load_state()
    podcasts, notes = [], []
    for name, url in subs:
        cache = cache_path(name, url)
        if sync and not offline:
            podcast = sync_feed(name, url, state)
        elif cache.exists():
            try:
                podcast = parse_rss(cache.read_bytes(), url, fallback_name=name)
                if offline:
                    when = datetime.fromtimestamp(cache.stat().st_mtime).strftime("%d.%m. %H:%M")
                    podcast.note = f"{name}: offline cache z {when}"
            except Exception as e:
                podcast = Podcast(name=name, url=url, title=name,
                                  note=f"{name}: cache sa nedá prečítať ({type(e).__name__}), skús sync")
        elif offline:
            podcast = Podcast(name=name, url=url, title=name,
                              note=f"{name}: žiadna offline cache, sync ju vytvorí")
        else:
            podcast = sync_feed(name, url, state)
        podcasts.append(podcast)
        if podcast.note:
            notes.append(podcast.note)
    changed = _prune_downloaded(state)
    if sync or changed:
        save_state(state)
    return Library(podcasts=podcasts, state=state, notes=notes)

def _prune_downloaded(state):
    """Stiahnutý súbor zmazaný mimo podK.astu už nie je stiahnutý."""
    changed = False
    for e in state.get("episodes", {}).values():
        path = e.get("downloaded", "")
        if path and not Path(path).exists():
            e["downloaded"] = ""
            changed = True
    return changed

def demo_library():
    """Ukážkové dáta bez siete z example.rss a druhého vymysleného feedu.
    Dátumy posunie k dnešku, aby ukážka vyzerala živo aj o rok."""
    here = Path(__file__).resolve().parent / "example.rss"
    podcast = parse_rss(here.read_bytes(), "https://example.com/podkast/rss")
    now = datetime.now().astimezone().replace(hour=6, minute=0, second=0, microsecond=0)
    for i, ep in enumerate(podcast.episodes):
        ep.pubdate = now - timedelta(days=i)
    state = empty_state()
    eps = podcast.episodes
    if len(eps) >= 7:
        set_position(state, eps[0], 23 * 60 + 14, eps[0].duration)
        entry(state, eps[1], create=True)["is_new"] = True
        entry(state, eps[2], create=True)["is_new"] = True
        mark_played(state, eps[3])
        mark_played(state, eps[4])
        e = entry(state, eps[5], create=True)
        e["downloaded"] = str(download_dir() / podcast.name / "ukážka.mp3")
        e["downloaded_at"] = now.isoformat()
    second = Podcast(name="Ranné správy a rozhovory", title="Ranné správy a rozhovory",
                     url="https://example.com/rano/rss")
    for i, (title, dur) in enumerate([("Správy do nového dňa", 18 * 60 + 20),
                                      ("Rozhovor o počasí a úrode", 32 * 60 + 5),
                                      ("Kultúra na víkend", 25 * 60 + 41)]):
        second.episodes.append(Episode(
            podcast=second.name, feed_url=second.url, title=title,
            guid=f"rano-ukazka-{i + 1}", url=f"https://example.com/rano/{i + 1}.mp3",
            pubdate=now.replace(hour=5, minute=30) - timedelta(days=i), duration=dur))
    entry(state, second.episodes[0], create=True)["is_new"] = True
    mark_played(state, second.episodes[2])
    return Library(podcasts=[podcast, second], state=state,
                   notes=["ukážkové dáta bez siete, zmeny sa nikam neukladajú"], demo=True)

# ---------- hľadanie a sťahovanie ----------
def find_podcast(library, query):
    q = fold(query.strip())
    for pod in library.podcasts:
        if fold(pod.name) == q or fold(pod.title) == q:
            return pod
    for pod in library.podcasts:
        if q in fold(pod.name) or q in fold(pod.title):
            return pod
    return None

def find_episode(library, query):
    q = fold(query.strip())
    eps = library.all_episodes()
    for ep in eps:
        if fold(ep.title) == q:
            return ep
    matches = [ep for ep in eps if q in fold(ep.title)]
    if not matches:
        return None
    matches.sort(key=lambda e: e.pubdate or datetime.min.replace(tzinfo=timezone.utc),
                 reverse=True)
    return matches[0]

def download_target(ep, dest_dir=None):
    base = Path(dest_dir) if dest_dir else download_dir()
    ext = Path(urllib.parse.urlparse(ep.url).path).suffix.lower()
    if ext not in AUDIO_EXTS:
        ext = TYPE_EXTS.get(ep.media_type, ".mp3")
    stamp = ep.pubdate.strftime("%Y-%m-%d ") if ep.pubdate else ""
    return base / sanitize(ep.podcast, 60) / (stamp + sanitize(ep.title) + ext)

def download_episode(ep, state, dest_dir=None, progress=None, save=True):
    """Stiahne epizódu do ~/Podcasty. Najprv súbor .part, po dokončení
    premenovanie na konečný názov, takže polovičný súbor nikdy
    nevyzerá ako hotový. Pri chybe .part zostane a ďalšie stiahnutie
    začne odznova."""
    dest = download_target(ep, dest_dir)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        _record_download(state, ep, dest, save)
        return dest
    part = dest.with_suffix(dest.suffix + ".part")
    done, total = 0, ep.size or 0
    if ep.url.startswith(("http://", "https://")):
        req = urllib.request.Request(ep.url, headers={"User-Agent": f"podK.ast/{VERSION} pinK.vin"})
        source = urllib.request.urlopen(req, timeout=30)
        total = int(source.headers.get("Content-Length") or total or 0)
    elif ep.url.startswith("file://"):
        source = open(urllib.request.url2pathname(urllib.parse.urlparse(ep.url).path), "rb")
    else:
        source = open(Path(ep.url).expanduser(), "rb")
    try:
        if not total:
            try:
                total = os.fstat(source.fileno()).st_size
            except (OSError, AttributeError):
                total = 0
        with open(part, "wb") as out:
            while True:
                chunk = source.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    finally:
        source.close()
    os.replace(part, dest)
    _record_download(state, ep, dest, save)
    return dest

def _record_download(state, ep, dest, save):
    e = entry(state, ep, create=True)
    e["downloaded"] = str(dest)
    e["downloaded_at"] = datetime.now().astimezone().isoformat()
    e["title"], e["podcast"], e["url"] = ep.title, ep.podcast, ep.url
    if save:
        save_state(state)

def delete_download(state, ep, save=True):
    e = entry(state, ep, create=True)
    path = e.get("downloaded", "")
    removed = False
    if path and Path(path).exists():
        Path(path).unlink()
        removed = True
    e["downloaded"] = ""
    e["downloaded_at"] = ""
    if save:
        save_state(state)
    return removed

# ---------- prehrávač ----------
@dataclass
class Snapshot:
    title: str = ""
    podcast: str = ""
    position: float = 0
    duration: float = 0
    paused: bool = False
    speed: float = 1.0
    playing: bool = False
    ended: bool = False
    error: str = ""

class BasePlayer:
    """Spoločné rozhranie prehrávača. poll() vracia Snapshot."""
    def __init__(self, media, start_pos=0, speed=1.0, duration=0):
        self.media = media
        self.snap = Snapshot(position=float(start_pos or 0), duration=float(duration or 0),
                             speed=speed, playing=True)
    def start(self):
        raise NotImplementedError
    def toggle_pause(self):
        raise NotImplementedError
    def seek(self, delta):
        raise NotImplementedError
    def set_speed(self, speed):
        self.snap.speed = speed
    def poll(self):
        return self.snap
    def stop(self):
        self.snap.playing = False

class MpvPlayer(BasePlayer):
    """mpv bez videa, ovládanie cez IPC unix socket v JSON riadkoch."""
    def __init__(self, media, start_pos=0, speed=1.0, duration=0):
        super().__init__(media, start_pos, speed, duration)
        self.proc = None
        self.sock = None
        self.sock_path = ""
        self._lock = threading.Lock()

    def start(self):
        import shutil, tempfile
        if not shutil.which("mpv"):
            raise RuntimeError("mpv som nenašlo, v pinK.vin je v základe, "
                               "na tomto stroji ho treba doinštalovať")
        fd, self.sock_path = tempfile.mkstemp(prefix="podkast-mpv-", suffix=".sock")
        os.close(fd)
        os.unlink(self.sock_path)
        cmd = ["mpv", "--no-video", "--really-quiet", "--no-terminal",
               f"--input-ipc-server={self.sock_path}",
               f"--start={self.snap.position:.1f}",
               f"--speed={self.snap.speed}", "--", self.media]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 5
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("mpv skončilo hneď po štarte, skontroluj adresu epizódy")
            try:
                self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self.sock.connect(self.sock_path)
                break
            except OSError:
                if self.sock:
                    self.sock.close()
                self.sock = None
                time.sleep(0.05)
        if self.sock is None:
            self.stop()
            raise RuntimeError("mpv IPC socket sa nepodarilo otvoriť")
        threading.Thread(target=self._reader, daemon=True).start()
        for i, prop in enumerate(["time-pos", "duration", "pause", "speed"]):
            self._command(["observe_property", i + 1, prop])
        return self

    def _reader(self):
        buf = b""
        try:
            while True:
                chunk = self.sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    self._handle(line)
        except OSError:
            pass
        if self.snap.playing:
            self.snap.ended = True
            self.snap.playing = False

    def _handle(self, line):
        try:
            msg = json.loads(line.decode("utf-8", "replace"))
        except ValueError:
            return
        if msg.get("event") == "property-change":
            name, value = msg.get("name"), msg.get("data")
            if value is None:
                return
            if name == "time-pos":
                self.snap.position = float(value)
            elif name == "duration":
                self.snap.duration = float(value)
            elif name == "pause":
                self.snap.paused = bool(value)
            elif name == "speed":
                self.snap.speed = float(value)
        elif msg.get("event") == "end-file":
            self.snap.ended = True
            self.snap.playing = False

    def _command(self, command):
        if not self.sock:
            return
        with self._lock:
            try:
                self.sock.sendall((json.dumps({"command": command}) + "\n").encode())
            except OSError:
                self.snap.ended = True
                self.snap.playing = False

    def toggle_pause(self):
        self.snap.paused = not self.snap.paused
        self._command(["cycle", "pause"])

    def seek(self, delta):
        self.snap.position = max(0, self.snap.position + delta)
        self._command(["seek", delta, "relative"])

    def set_speed(self, speed):
        self.snap.speed = speed
        self._command(["set_property", "speed", speed])

    def poll(self):
        if self.proc and self.proc.poll() is not None and self.snap.playing:
            self.snap.ended = True
            self.snap.playing = False
        return self.snap

    def stop(self):
        self.snap.playing = False
        self._command(["quit"])
        if self.proc:
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        if self.sock_path:
            try:
                os.unlink(self.sock_path)
            except OSError:
                pass

class CommandPlayer(BasePlayer):
    """Prehrávač z premennej PODKAST_PLAYER_CMD, na testy bez zvuku a siete.
    Príkaz dostane argumenty médiá, štartovacia pozícia a rýchlosť.
    Na stdin mu idú riadky pause, seek N, speed X a stop.
    Na stdout píše riadky pos POZÍCIA TRVANIE PAUZA a na konci ended."""
    def __init__(self, command, media, start_pos=0, speed=1.0, duration=0):
        super().__init__(media, start_pos, speed, duration)
        self.command = command
        self.proc = None

    def start(self):
        argv = shlex.split(self.command) + [self.media, f"{self.snap.position:.1f}",
                                            str(self.snap.speed)]
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1)
        threading.Thread(target=self._reader, daemon=True).start()
        return self

    def _reader(self):
        try:
            for line in self.proc.stdout:
                parts = line.split()
                if not parts:
                    continue
                if parts[0] == "pos" and len(parts) >= 4:
                    self.snap.position = float(parts[1])
                    self.snap.duration = float(parts[2]) or self.snap.duration
                    self.snap.paused = parts[3] == "1"
                elif parts[0] == "ended":
                    self.snap.ended = True
                    self.snap.playing = False
                elif parts[0] == "error":
                    self.snap.error = " ".join(parts[1:])
                    self.snap.ended = True
                    self.snap.playing = False
        except (OSError, ValueError):
            pass
        if self.snap.playing and self.proc.poll() is not None:
            self.snap.ended = True
            self.snap.playing = False

    def _send(self, line):
        if self.proc and self.proc.stdin:
            try:
                self.proc.stdin.write(line + "\n")
                self.proc.stdin.flush()
            except OSError:
                pass

    def toggle_pause(self):
        self.snap.paused = not self.snap.paused
        self._send("pause")

    def seek(self, delta):
        self.snap.position = max(0, self.snap.position + delta)
        self._send(f"seek {delta}")

    def set_speed(self, speed):
        self.snap.speed = speed
        self._send(f"speed {speed}")

    def poll(self):
        if self.proc and self.proc.poll() is not None and self.snap.playing:
            self.snap.ended = True
            self.snap.playing = False
        return self.snap

    def stop(self):
        self.snap.playing = False
        self._send("stop")
        if self.proc:
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
            for stream in (self.proc.stdin, self.proc.stdout):
                try:
                    stream.close()
                except OSError:
                    pass

def make_player(media, start_pos=0, speed=1.0, duration=0):
    command = os.environ.get("PODKAST_PLAYER_CMD", "").strip()
    if command:
        return CommandPlayer(command, media, start_pos, speed, duration).start()
    return MpvPlayer(media, start_pos, speed, duration).start()

# ---------- vykreslenie 80x25 ----------
VIEWS = [("podcasts", "Podcasty"), ("episodes", "Epizódy"), ("downloaded", "Stiahnuté")]

def header(view, title, now):
    right = f"{DAYS_SK[now.weekday()]} {now.day}.{now.month}.  {now.strftime('%H:%M')}"
    line1 = pad(f"|°> podK.ast   {title}", 80 - width(right)) + right
    tabs = []
    for v, label in VIEWS:
        tabs.append(f"[ {label} ]" if v == view else f"  {label}  ")
    line3 = " ".join(tabs) + "      / hľadať   ? pomoc   q koniec"
    return [C.mint(clip(line1, 80)), C.dim("─" * 80), clip(line3, 80), ""]

def box(label, content):
    top = "┌─ " + label + " " + "─" * max(0, 74 - width(label)) + "┐"
    lines = [C.dim(clip(top, 80))]
    for text in (content + ["", ""])[:2]:
        lines.append("│ " + pad(clip(text, 76), 76) + " │")
    lines.append(C.dim("└" + "─" * 78 + "┘"))
    return lines

def frame(view, title, body, box_lines, keys, status, now):
    lines = header(view, title, now)
    lines += (body + [""] * 13)[:13]
    lines += box_lines
    lines.append("")
    lines += [C.dim(clip(k, 80)) for k in (keys + ["", ""])[:2]]
    lines.append(C.pink(clip(status, 80)) if status else "")
    assert len(lines) == 25, len(lines)
    return lines

def window(items, selected, size=11):
    if len(items) <= size:
        return 0, items
    start = min(max(0, selected - size // 2), len(items) - size)
    if selected >= start + size:
        start = selected - size + 1
    return start, items[start:start + size]

def player_box(app):
    snap = app.snapshot()
    if not snap or not app.current_ep:
        return box("prehrávač", ["nič nehrá", "Enter spustí vybranú epizódu, medzera pauzuje."])
    mark = "❚❚" if snap.paused else "▶"
    line1 = f"{mark} {clip(snap.title, 62)}"
    line1 = pad(line1, 70) + pad(fmt_speed(snap.speed), 6)
    total = snap.duration or app.current_ep.duration or 0
    frac = min(1.0, snap.position / total) if total else 0
    bar = "█" * int(frac * 38) + "░" * (38 - int(frac * 38))
    remain = fmt_duration(max(0, total - snap.position)) if total else "--:--"
    line2 = f"{bar}  {fmt_duration(snap.position)} / {fmt_duration(total)}   -{remain}"
    return box("prehrávač", [line1, line2])

def ep_marker(app, ep):
    if app.current_ep is not None and ep.key == app.current_ep.key and app.player:
        return "▶"
    e = entry(app.library.state, ep)
    if e.get("played") or e.get("downloaded"):
        return "✓"
    if e.get("position"):
        return "◐"
    if is_new(app.library.state, ep):
        return "●"
    return " "

def episode_row(app, ep, selected, now, with_podcast=False):
    mark = "▶" if selected else " "
    title_w = 25 if with_podcast else 38
    row = f"{mark} {ep_marker(app, ep)} {pad(clip(ep.title, title_w), title_w)}"
    if with_podcast:
        row += " " + pad(clip(ep.podcast, 15), 15)
    row += (f" {pad(relative_date(ep.pubdate, now), 11)}"
            f" {pad(fmt_duration(ep.duration), 7)}"
            f" {clip(ep_status(app.library.state, ep), 14)}")
    return C.pink(clip(row, 80)) if selected else clip(row, 80)

def render_podcasts(app, now=None):
    now = now or datetime.now().astimezone()
    state = app.library.state
    pods = app.visible_podcasts()
    sel = app.sel["podcasts"]
    body = ["     " + pad("názov podcastu", 33) + pad("nové", 10) + "posledná epizóda",
            C.dim("  " + "─" * 74)]
    if not pods:
        body += ["", "  Žiadny podcast. Kláves a pridá RSS, s synchronizuje."]
    start, shown = window(pods, sel)
    for i, pod in enumerate(shown, start=start):
        mark = "▶" if i == sel else " "
        last = pod.last_episode
        last_text = ""
        if last:
            last_text = f"{relative_date(last.pubdate, now)}  {last.title}"
        elif pod.note:
            last_text = "bez dát, skús s"
        row = (f"{mark} {pad(clip(pod.name, 33), 33)}"
               f"{pad(new_label(new_count(state, pod)), 10)}"
               f"{clip(last_text, 33)}")
        body.append(C.pink(clip(row, 80)) if i == sel else clip(row, 80))
    pod = pods[sel] if pods else None
    if pod:
        last = pod.last_episode
        content = [f"{pod.name}   {new_label(new_count(state, pod)) or 'nič nové'}"
                   f"   epizód {len(pod.episodes)}   stiahnutých {downloaded_count(state, pod)}",
                   "Enter otvorí epizódy, d stiahne nové, u zruší odber."
                   if not last else f"posledná: {clip(last.title, 62)}"]
    else:
        content = ["žiadny vybraný podcast", "a pridá RSS odber."]
    title = "podcasty" + (f"  /{app.queries['podcasts']}" if app.queries["podcasts"] else "")
    return frame("podcasts", title, body, box("vybraný podcast", content),
                 ["j/k alebo ↑↓ pohyb   Enter epizódy   a pridať RSS   d stiahnuť nové",
                  "/ hľadať   u zrušiť odber   s sync   Tab pohľad   q koniec"],
                 app.status, now)

def render_episodes(app, now=None):
    now = now or datetime.now().astimezone()
    state = app.library.state
    pod = app.current_podcast()
    eps = app.visible_episodes()
    sel = app.sel["episodes"]
    if pod:
        head = (f"  {pad(clip(pod.name, 38), 38)} odber RSS   "
                f"{new_label(new_count(state, pod)) or 'nič nové'}   "
                f"stiahnuté {downloaded_count(state, pod)}")
    else:
        head = "  žiadny podcast"
    body = [clip(head, 80), C.dim("  " + "─" * 74)]
    if not eps:
        body += ["", "  Žiadne epizódy. Skús s na synchronizáciu alebo Esc späť."]
    start, shown = window(eps, sel)
    for i, ep in enumerate(shown, start=start):
        body.append(episode_row(app, ep, i == sel, now))
    title = "epizódy" + (f"  /{app.queries['episodes']}" if app.queries["episodes"] else "")
    return frame("episodes", title, body, player_box(app),
                 ["medzera pauza   ←/→ posun 15 s   Shift+←/→ posun 60 s   +/- rýchlosť",
                  "Enter hrať   d stiahnuť   x zmazať stiahnuté   m vypočuté   Esc späť"],
                 app.status, now)

def render_downloaded(app, now=None):
    now = now or datetime.now().astimezone()
    eps = app.visible_downloaded()
    sel = app.sel["downloaded"]
    body = ["     " + pad("epizóda", 25) + " " + pad("podcast", 15)
            + " " + pad("dátum", 11) + " " + pad("dĺžka", 7) + " stav",
            C.dim("  " + "─" * 74)]
    if not eps:
        body += ["", "  Nič stiahnuté. V epizódach stiahne kláves d."]
    start, shown = window(eps, sel)
    for i, ep in enumerate(shown, start=start):
        body.append(episode_row(app, ep, i == sel, now, with_podcast=True))
    title = "stiahnuté" + (f"  /{app.queries['downloaded']}" if app.queries["downloaded"] else "")
    return frame("downloaded", title, body, player_box(app),
                 ["medzera pauza   ←/→ posun 15 s   Shift+←/→ posun 60 s   +/- rýchlosť",
                  "Enter hrať   x zmazať stiahnuté   m vypočuté   / hľadať   Esc späť"],
                 app.status, now)

def render_help(app, now=None):
    now = now or datetime.now().astimezone()
    body = [
        "  j/k alebo ↑↓   pohyb v zozname        Tab      pohľad ďalej",
        "  Enter          otvoriť alebo hrať     Esc      späť, zruší hľadanie",
        "  medzera        pauza a pokračovanie   q        koniec, pozícia sa uloží",
        "  ←/→            posun o 15 sekúnd      Shift+←/→ posun o 60 sekúnd",
        "  + a -          rýchlosť 0,8x až 2,0x  /        hľadať",
        "  a              pridať RSS odber      u        zrušiť odber",
        "  s              synchronizovať feedy   d        stiahnuť epizódu",
        "  x              zmazať stiahnutú       m        označiť vypočuté",
        "  g a G          začiatok a koniec      ?        táto pomoc",
        "",
        "  ● nová   ◐ rozpočúvané   ✓ vypočuté alebo stiahnutá   ↓ stiahnutá",
        "  Pozícia sa ukladá sama a prehrávanie pokračuje, kde si skončil.",
    ]
    return frame(app.view, "pomoc", body,
                 box("podK.ast", [f"verzia {VERSION}, podcasty pre pinK.vin v texte 80x25.",
                                  "Odbery, cache a stav sú v domovskom adresári, pozri README."]),
                 ["Esc alebo ? späť   q koniec"], app.status, now)

def show(lines):
    out = []
    for line in lines[:25]:
        out.append(C.bg(pad(clip(line, 80), 80)) if C.on else pad(clip(line, 80), 80))
    sys.stdout.write("\n".join(out) + "\n")

# ---------- aplikácia ----------
class App:
    def __init__(self, library):
        self.library = library
        self.view = "podcasts"
        self.sel = {"podcasts": 0, "episodes": 0, "downloaded": 0}
        self.queries = {"podcasts": "", "episodes": "", "downloaded": ""}
        self.current_podcast_url = library.podcasts[0].url if library.podcasts else ""
        self.help = False
        self.status = "  ".join(library.notes[:2])
        self.player = None
        self.current_ep = None
        self.speed_idx = SPEEDS.index(1.0)
        self.download_thread = None
        self.download_status = ""
        self._last_save = 0.0

    # zoznamy podľa pohľadu a hľadania
    def visible_podcasts(self):
        q = fold(self.queries["podcasts"])
        pods = self.library.podcasts
        return [p for p in pods if q in fold(p.name)] if q else list(pods)

    def current_podcast(self):
        for pod in self.library.podcasts:
            if pod.url == self.current_podcast_url:
                return pod
        return self.library.podcasts[0] if self.library.podcasts else None

    def visible_episodes(self):
        pod = self.current_podcast()
        eps = pod.episodes if pod else []
        q = fold(self.queries["episodes"])
        return [e for e in eps if q in fold(e.title)] if q else list(eps)

    def visible_downloaded(self):
        eps = [ep for ep in self.library.all_episodes()
               if entry(self.library.state, ep).get("downloaded")]
        eps.sort(key=lambda e: entry(self.library.state, e).get("downloaded_at", ""),
                 reverse=True)
        q = fold(self.queries["downloaded"])
        if q:
            eps = [e for e in eps if q in fold(e.title) or q in fold(e.podcast)]
        return eps

    def visible_items(self):
        return {"podcasts": self.visible_podcasts(),
                "episodes": self.visible_episodes(),
                "downloaded": self.visible_downloaded()}[self.view]

    def selected_podcast(self):
        pods = self.visible_podcasts()
        return pods[self.sel["podcasts"]] if pods else None

    def selected_episode(self):
        if self.view == "episodes":
            eps = self.visible_episodes()
            return eps[self.sel["episodes"]] if eps else None
        if self.view == "downloaded":
            eps = self.visible_downloaded()
            return eps[self.sel["downloaded"]] if eps else None
        return None

    def clamp(self):
        for view in self.sel:
            count = len({"podcasts": self.visible_podcasts(),
                         "episodes": self.visible_episodes(),
                         "downloaded": self.visible_downloaded()}[view])
            self.sel[view] = min(max(0, self.sel[view]), max(0, count - 1))

    def render(self, now=None):
        self.clamp()
        if self.help:
            return render_help(self, now)
        return {"podcasts": render_podcasts, "episodes": render_episodes,
                "downloaded": render_downloaded}[self.view](self, now)

    def save(self):
        if not self.library.demo:
            save_state(self.library.state)

    # prehrávanie
    def snapshot(self):
        if not self.player:
            return None
        snap = self.player.poll()
        if self.current_ep:
            snap.title = self.current_ep.title
            snap.podcast = self.current_ep.podcast
        return snap

    def play(self, ep):
        if self.player and self.current_ep and ep.key == self.current_ep.key:
            self.player.toggle_pause()
            return
        self.stop_player()
        e = entry(self.library.state, ep)
        media = e.get("downloaded") or ep.url
        start = resume_position(self.library.state, ep)
        try:
            self.player = make_player(media, start, SPEEDS[self.speed_idx], ep.duration)
        except Exception as ex:
            self.player = None
            self.status = str(ex)
            return
        self.current_ep = ep
        self._last_save = time.monotonic()
        self.status = (f"hrám od {fmt_duration(start)}: {ep.title}" if start
                       else f"hrám: {ep.title}")

    def stop_player(self):
        if self.player and self.current_ep:
            snap = self.player.poll()
            set_position(self.library.state, self.current_ep,
                         snap.position, snap.duration)
            self.save()
        if self.player:
            self.player.stop()
        self.player = None

    def poll(self):
        """Volá sa v slučke, ukladá pozíciu a sleduje koniec a sťahovanie."""
        if self.download_thread and not self.download_thread.is_alive():
            self.download_thread = None
            self.status = self.download_status or self.status
            self.download_status = ""
            self.save()
        elif self.download_thread and self.download_status:
            self.status = self.download_status
        if not self.player or not self.current_ep:
            return
        snap = self.player.poll()
        if snap.ended:
            ep = self.current_ep
            if snap.error:
                self.status = f"prehrávač skončil s chybou: {snap.error}"
                set_position(self.library.state, ep, snap.position, snap.duration)
            else:
                mark_played(self.library.state, ep)
                self.status = f"vypočuté: {ep.title}"
            self.player.stop()
            self.player = None
            self.save()
            return
        if time.monotonic() - self._last_save >= 5:
            set_position(self.library.state, self.current_ep,
                         snap.position, snap.duration)
            self.save()
            self._last_save = time.monotonic()

    def change_speed(self, step):
        self.speed_idx = min(len(SPEEDS) - 1, max(0, self.speed_idx + step))
        speed = SPEEDS[self.speed_idx]
        if self.player:
            self.player.set_speed(speed)
        self.status = f"rýchlosť {fmt_speed(speed)}"

    # sťahovanie na pozadí, aby zoznam nezamrzol
    def start_download(self, episodes):
        if self.library.demo:
            self.status = "ukážka bez siete, sťahovanie je vypnuté"
            return
        if self.download_thread:
            self.status = "sťahovanie už beží, počkaj na koniec"
            return
        todo = [ep for ep in episodes
                if not entry(self.library.state, ep).get("downloaded")]
        if not todo:
            self.status = "nič na stiahnutie, všetko vybrané už je stiahnuté"
            return
        self.download_status = f"sťahujem {len(todo)} epizód..."
        self.status = self.download_status

        def work():
            done, failed = 0, []
            for ep in todo:
                def progress(got, total, title=ep.title):
                    pct = f" {got * 100 // total} %" if total else ""
                    self.download_status = f"sťahujem{pct}: {title}"
                try:
                    download_episode(ep, self.library.state,
                                     progress=progress, save=False)
                    done += 1
                except Exception as ex:
                    failed.append(f"{ep.title} ({type(ex).__name__})")
            self.download_status = f"stiahnuté {done} z {len(todo)} do {download_dir()}"
            if failed:
                self.download_status += ", zlyhalo: " + ", ".join(failed[:2])

        self.download_thread = threading.Thread(target=work, daemon=True)
        self.download_thread.start()

    def sync(self):
        if self.library.demo:
            self.status = "ukážka bez siete, sync je vypnutý"
            return
        self.library = load_library(sync=True)
        total_new = sum(new_count(self.library.state, p) for p in self.library.podcasts)
        notes = "  ".join(self.library.notes[:1])
        self.status = (f"synchronizované, {new_label(total_new) or 'nič nové'}"
                       + (f"  {notes}" if notes else ""))
        self.clamp()

    # klávesy, prompt je funkcia label -> text, kvôli testom
    def handle_key(self, key, prompt=lambda label: ""):
        """Vráti False, keď má aplikácia skončiť."""
        if self.help:
            if key in ("esc", "?", "\r", "\n"):
                self.help = False
            elif key in ("q", "\x03"):
                return False
            return True
        items = self.visible_items()
        if key in ("q", "\x03"):
            self.stop_player()
            self.save()
            return False
        elif key == "?":
            self.help = True
        elif key == "\t":
            order = [v for v, _ in VIEWS]
            nxt = order[(order.index(self.view) + 1) % len(order)]
            if nxt == "episodes" and self.view == "podcasts" and self.selected_podcast():
                self.current_podcast_url = self.selected_podcast().url
            self.view = nxt
        elif key == "shift-tab":
            order = [v for v, _ in VIEWS]
            self.view = order[(order.index(self.view) - 1) % len(order)]
        elif key in ("down", "j"):
            self.sel[self.view] = min(self.sel[self.view] + 1, max(0, len(items) - 1))
        elif key in ("up", "k"):
            self.sel[self.view] = max(0, self.sel[self.view] - 1)
        elif key in ("pgdn",):
            self.sel[self.view] = min(self.sel[self.view] + 10, max(0, len(items) - 1))
        elif key in ("pgup",):
            self.sel[self.view] = max(0, self.sel[self.view] - 10)
        elif key == "g":
            self.sel[self.view] = 0
        elif key == "G":
            self.sel[self.view] = max(0, len(items) - 1)
        elif key == "esc":
            if self.queries[self.view]:
                self.queries[self.view] = ""
                self.sel[self.view] = 0
            elif self.view != "podcasts":
                self.view = "podcasts"
        elif key == "/":
            self.queries[self.view] = prompt("hľadať: ")
            self.sel[self.view] = 0
        elif key in ("\r", "\n"):
            if self.view == "podcasts":
                pod = self.selected_podcast()
                if pod:
                    self.current_podcast_url = pod.url
                    self.view = "episodes"
                    self.sel["episodes"] = 0
            else:
                ep = self.selected_episode()
                if ep:
                    self.play(ep)
        elif key == " ":
            if self.player:
                self.player.toggle_pause()
                snap = self.player.poll()
                if self.current_ep:
                    set_position(self.library.state, self.current_ep,
                                 snap.position, snap.duration)
                    self.save()
                self.status = "pauza" if snap.paused else "hrám ďalej"
            elif self.selected_episode():
                self.play(self.selected_episode())
            else:
                self.status = "najprv vyber epizódu a stlač Enter"
        elif key in ("left", "right", "shift-left", "shift-right"):
            if self.player:
                delta = {"left": -15, "right": 15,
                         "shift-left": -60, "shift-right": 60}[key]
                self.player.seek(delta)
                snap = self.player.poll()
                if self.current_ep:
                    set_position(self.library.state, self.current_ep,
                                 snap.position, snap.duration)
                    self.save()
                self.status = f"posun {delta:+d} s, pozícia {fmt_duration(snap.position)}"
            else:
                self.status = "nič nehrá, posun nemá čo posunúť"
        elif key in ("+", "="):
            self.change_speed(1)
        elif key in ("-", "_"):
            self.change_speed(-1)
        elif key == "s":
            self.sync()
        elif key == "a":
            if self.library.demo:
                self.status = "ukážka bez siete, pridávanie je vypnuté"
            else:
                url = prompt("RSS adresa nového podcastu: ")
                if url:
                    name = prompt("názov, prázdne vezme z feedu: ")
                    try:
                        added_name, added_url, created, note = add_subscription(url, name)
                        podcast = sync_feed(added_name, added_url, self.library.state)
                        self.save()
                        self.library = load_library()
                        self.status = note
                        if podcast.note:
                            self.status = podcast.note
                        elif created:
                            self.status = (f"pridalo som odber {added_name}, "
                                           f"epizód {len(podcast.episodes)}")
                        self.current_podcast_url = added_url
                    except Exception as ex:
                        self.status = str(ex)
        elif key == "u":
            pod = self.selected_podcast() if self.view == "podcasts" else None
            if self.library.demo:
                self.status = "ukážka bez siete, rušenie odberu je vypnuté"
            elif pod:
                if prompt(f"zrušiť odber {pod.name}? a/n: ").lower().startswith("a"):
                    remove_subscription(pod.url)
                    self.library = load_library()
                    self.status = (f"odber zrušený: {pod.name}, "
                                   "stiahnuté epizódy a stav zostávajú")
                    self.clamp()
            else:
                self.status = "odber sa ruší v pohľade Podcasty klávesom u"
        elif key == "d":
            if self.view == "podcasts":
                pod = self.selected_podcast()
                if pod:
                    fresh = [ep for ep in pod.episodes if is_new(self.library.state, ep)]
                    self.start_download(fresh or pod.episodes[:1])
            else:
                ep = self.selected_episode()
                if ep:
                    self.start_download([ep])
        elif key == "x":
            ep = self.selected_episode()
            if self.library.demo:
                self.status = "ukážka bez siete, mazanie je vypnuté"
            elif ep and entry(self.library.state, ep).get("downloaded"):
                if prompt(f"zmazať stiahnutú epizódu {ep.title}? a/n: ").lower().startswith("a"):
                    delete_download(self.library.state, ep, save=False)
                    self.save()
                    self.status = f"zmazalo som stiahnutú epizódu: {ep.title}"
                    self.clamp()
            else:
                self.status = "vybraná epizóda nie je stiahnutá"
        elif key == "m":
            ep = self.selected_episode()
            if ep:
                played = not entry(self.library.state, ep).get("played")
                mark_played(self.library.state, ep, played)
                self.save()
                self.status = (f"označilo som ako vypočuté: {ep.title}" if played
                               else f"označilo som ako nevypočuté: {ep.title}")
            else:
                self.status = "vypočuté sa označuje na epizóde klávesom m"
        self.clamp()
        return True

# ---------- interaktívny režim ----------
def read_key(timeout=None):
    """Jeden kláves z raw terminálu. None pri vypršaní timeoutu.
    Shift+šípky prídu ako CSI 1;2C a podobne, ak ich terminál pošle."""
    import select, termios, tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)

    def read_char():
        # os.read, nie sys.stdin.read: bufferovaný sys.stdin by si
        # zvyšok šípkovej sekvencie schoval a select by ho nevidel.
        data = os.read(fd, 1)
        if not data:
            return ""
        while True:
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError:
                more = os.read(fd, 1)
                if not more:
                    return ""
                data += more

    try:
        # TCSANOW, nie predvolené TCSAFLUSH: flush by zahodil kláves,
        # ktorý prišiel počas prekreslenia obrazovky.
        tty.setraw(fd, termios.TCSANOW)
        ready, _, _ = select.select([fd], [], [], timeout)
        if not ready:
            return None
        ch = read_char()
        if ch != "\x1b":
            return ch
        if not select.select([fd], [], [], 0.05)[0]:
            return "esc"
        seq = read_char()
        if seq == "O":
            return {"A": "up", "B": "down", "C": "right", "D": "left"}.get(
                read_char(), "esc")
        if seq != "[":
            return "esc"
        params = ""
        while True:
            ch = read_char()
            if ch.isalpha() or ch == "~":
                break
            params += ch
            if len(params) > 8:
                break
        shift = ";2" in params or ";4" in params or ";6" in params
        if ch == "A":
            return "up"
        if ch == "B":
            return "down"
        if ch == "C":
            return "shift-right" if shift else "right"
        if ch == "D":
            return "shift-left" if shift else "left"
        if ch == "Z":
            return "shift-tab"
        if ch == "~" and params.startswith("5"):
            return "pgup"
        if ch == "~" and params.startswith("6"):
            return "pgdn"
        if ch == "H":
            return "g"
        if ch == "F":
            return "G"
        return "esc"
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)

def prompt_text(label):
    sys.stdout.write("\033[25;1H" + (C.bg(pad(label, 80)) if C.on else pad(label, 80))
                     + f"\033[25;{width(label) + 1}H")
    sys.stdout.flush()
    try:
        return sys.stdin.readline().strip()
    except (EOFError, KeyboardInterrupt):
        return ""

def interactive(library):
    app = App(library)
    try:
        while True:
            app.poll()
            sys.stdout.write("\033[H\033[2J")
            show(app.render())
            sys.stdout.flush()
            busy = bool(app.player or app.download_thread)
            key = read_key(timeout=0.25 if busy else None)
            if key is None:
                continue
            if key == "s" and not app.help:
                app.status = "synchronizujem feedy..."
                sys.stdout.write("\033[H\033[2J")
                show(app.render())
                sys.stdout.flush()
            if not app.handle_key(key, prompt_text):
                break
    finally:
        app.stop_player()
        app.save()
        sys.stdout.write("\033[H\033[2J")
        sys.stdout.flush()
    return 0

# ---------- príkazový riadok ----------
def print_list(library, now=None):
    now = now or datetime.now().astimezone()
    for pod in library.podcasts:
        last = pod.last_episode
        last_text = (f"posledná {relative_date(last.pubdate, now)}: {last.title}"
                     if last else "bez epizód, skús --sync")
        print(f"{pod.name}  {new_label(new_count(library.state, pod)) or 'nič nové'}"
              f"  epizód {len(pod.episodes)}  {last_text}")
    for note in library.notes:
        print(note)

def print_episodes(library, podcast, now=None):
    now = now or datetime.now().astimezone()
    print(f"{podcast.name}  epizód {len(podcast.episodes)}"
          f"  {new_label(new_count(library.state, podcast)) or 'nič nové'}")
    for ep in podcast.episodes:
        print(f"{relative_date(ep.pubdate, now):>12}  {fmt_duration(ep.duration):>7}"
              f"  {ep_status(library.state, ep):<14}  {ep.title}")

def main(argv=None):
    p = argparse.ArgumentParser(prog="podkast",
                                description="podK.ast, podcasty pre pinK.vin")
    p.add_argument("--list", action="store_true", help="vypíše podcasty a skončí")
    p.add_argument("--episodes", metavar="NÁZOV", help="vypíše epizódy podcastu")
    p.add_argument("--add", metavar="URL", help="pridá RSS odber a synchronizuje ho")
    p.add_argument("--name", help="názov pre --add, bez neho sa vezme z feedu")
    p.add_argument("--sync", action="store_true", help="synchronizuje feedy a skončí")
    p.add_argument("--download", metavar="NÁZOV_EPIZÓDY",
                   help="stiahne epizódu podľa názvu do ~/Podcasty")
    p.add_argument("--demo", action="store_true", help="ukážkové dáta bez siete")
    p.add_argument("--offline", action="store_true", help="len offline cache, bez siete")
    p.add_argument("--no-color", action="store_true", help="bez farieb")
    p.add_argument("--version", action="store_true", help="vypíše verziu")
    a = p.parse_args(argv)
    if a.version:
        print(f"podK.ast {VERSION}")
        return 0
    C.on = not a.no_color and "NO_COLOR" not in os.environ and sys.stdout.isatty()

    if a.add:
        if a.demo:
            print("ukážka bez siete, pridávanie je vypnuté", file=sys.stderr)
            return 2
        try:
            name, url, created, note = add_subscription(a.add, a.name or "")
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
        state = load_state()
        podcast = sync_feed(name, url, state)
        save_state(state)
        print(note)
        if podcast.note:
            print(podcast.note)
        else:
            print(f"{name}: epizód {len(podcast.episodes)}, "
                  f"{new_label(new_count(state, podcast)) or 'nič nové'}")
        return 0

    library = demo_library() if a.demo else load_library(sync=a.sync, offline=a.offline)

    if a.sync and not a.demo:
        print_list(library)
        total = sum(len(pod.episodes) for pod in library.podcasts)
        print(f"spolu epizód: {total}")
        return 0
    if a.list:
        print_list(library)
        return 0
    if a.episodes:
        podcast = find_podcast(library, a.episodes)
        if podcast is None:
            names = ", ".join(pod.name for pod in library.podcasts) or "žiadne"
            print(f"podcast {a.episodes} som nenašlo, odoberáš: {names}", file=sys.stderr)
            return 2
        print_episodes(library, podcast)
        return 0
    if a.download:
        if a.demo:
            print("ukážka bez siete, sťahovanie je vypnuté", file=sys.stderr)
            return 2
        ep = find_episode(library, a.download)
        if ep is None:
            print(f"epizódu {a.download} som nenašlo, skús najprv --sync", file=sys.stderr)
            return 2
        print(f"sťahujem: {ep.podcast}, {ep.title}")
        try:
            dest = download_episode(ep, library.state)
        except Exception as e:
            print(f"sťahovanie zlyhalo ({type(e).__name__}: {e}), "
                  "nedokončený súbor .part zostáva", file=sys.stderr)
            return 1
        print(f"stiahnuté: {dest}")
        return 0
    if not sys.stdout.isatty() or not sys.stdin.isatty():
        app = App(library)
        show(app.render())
        return 0
    return interactive(library)

if __name__ == "__main__":
    raise SystemExit(main())
