#!/usr/bin/env python3
# |°> muziK.a, hudba pre pinK.vin z pinK.stuff. Len štandardná knižnica.
# YouTube Music v texte 80x25, bez konta, bez reklám, bez coverov.
# Hľadanie cez InnerTube rozhranie music.youtube.com, prehrávanie cez
# yt-dlp a mpv. Farby pinK.vin: námornícka modrá #071A2B, ľadová biela
# #EEF5F7, mätová #7FE0B0, ružová #FF7BAC.
import argparse, json, os, random, re, shlex, shutil, socket, subprocess, sys
import threading, time, unicodedata, urllib.error, urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

VERSION = "0.1.0"
DAYS_SK = ["pondelok", "utorok", "streda", "štvrtok", "piatok", "sobota", "nedeľa"]
# Filtre hľadania InnerTube, rovnaké ako používa webové YouTube Music.
FILTERS = {
    "song": "EgWKAQIIAWoMEA4QChADEAQQCRAF",
    "album": "EgWKAQIYAWoMEA4QChADEAQQCRAF",
    "artist": "EgWKAQIgAWoMEA4QChADEAQQCRAF",
    "playlist": "EgWKAQIoAWoMEA4QChADEAQQCRAF",
}
KIND_SK = {"song": "skladba", "album": "album", "artist": "interpret",
           "playlist": "playlist"}
KIND_ICON = {"song": "♪", "album": "▦", "artist": "◎", "playlist": "≡"}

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
    return "".join(ch for ch in unicodedata.normalize("NFKD", s.lower())
                   if not unicodedata.combining(ch))

def fmt_duration(sec):
    if not sec:
        return "--:--"
    sec = int(round(sec))
    h, rest = divmod(sec, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

def parse_duration(text):
    parts = (text or "").strip().split(":")
    if not parts or not all(p.isdigit() for p in parts):
        return 0
    sec = 0
    for p in parts:
        sec = sec * 60 + int(p)
    return sec

def bar(frac, n):
    frac = max(0.0, min(1.0, frac or 0))
    full = int(round(frac * n))
    return "█" * full + "░" * (n - full)

# ---------- dáta ----------
@dataclass
class Item:
    kind: str = "song"          # song, album, artist, playlist
    title: str = "(bez názvu)"
    artist: str = ""
    album: str = ""
    year: str = ""
    duration: int = 0
    video_id: str = ""          # skladba
    browse_id: str = ""         # album, interpret, playlist
    detail: str = ""            # napríklad 5 skladieb, jazz, trúbka

    @property
    def key(self):
        return self.video_id or self.browse_id or fold(self.title)

    @property
    def subtitle(self):
        bits = [b for b in (self.artist, self.album) if b]
        return ", ".join(bits)

    def cover_description(self):
        """Popis namiesto obalu. Obrázok sa nesťahuje ani nezobrazuje,
        preto si farby ani motív nevymýšľame, povieme len metadáta."""
        bits = []
        if self.album:
            bits.append(f"album {self.album}" + (f" ({self.year})" if self.year else ""))
        elif self.kind == "album":
            bits.append(f"album {self.title}" + (f" ({self.year})" if self.year else ""))
        if self.artist:
            bits.append(self.artist)
        head = ", ".join(bits) or self.title
        return f"{head}. Obrázok sa nesťahuje, stačí názov, interpret a album."

    def to_dict(self):
        return {k: getattr(self, k) for k in
                ("kind", "title", "artist", "album", "year", "duration",
                 "video_id", "browse_id", "detail")}

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: d.get(k, "") if k != "duration" else d.get(k, 0)
                      for k in cls().to_dict()})

DEMO_RESULTS = [
    Item("song", "So What", "Miles Davis", "Kind of Blue", "1959", 562, "demo1"),
    Item("song", "Freddie Freeloader", "Miles Davis", "Kind of Blue", "1959", 586, "demo2"),
    Item("album", "Kind of Blue", "Miles Davis", "", "1959", 0, "", "demo-album", "5 skladieb"),
    Item("song", "Blue in Green", "Miles Davis", "Kind of Blue", "1959", 337, "demo3"),
    Item("artist", "Miles Davis", "", "", "", 0, "", "demo-artist", "jazz, trúbka, 1926-1991"),
    Item("playlist", "Background Jazz", "YouTube Music", "", "", 0, "", "demo-playlist", "50 skladieb"),
    Item("song", "Take Five", "Dave Brubeck", "Time Out", "1959", 324, "demo4"),
]
DEMO_QUEUE = [
    Item("song", "So What", "Miles Davis", "Kind of Blue", "1959", 562, "demo1"),
    Item("song", "Freddie Freeloader", "Miles Davis", "Kind of Blue", "1959", 586, "demo2"),
    Item("song", "Take Five", "Dave Brubeck", "Time Out", "1959", 324, "demo4"),
    Item("song", "My Favorite Things", "John Coltrane", "Atlantic", "", 821, "demo5"),
    Item("song", "Round Midnight", "Thelonious Monk", "Brilliant", "", 404, "demo6"),
    Item("song", "Waltz for Debby", "Bill Evans", "Riverside", "", 417, "demo7"),
    Item("song", "Moanin'", "Art Blakey", "Blue Note", "", 575, "demo8"),
    Item("song", "Cantaloupe Island", "Herbie Hancock", "Empyrean", "", 333, "demo9"),
]

# ---------- InnerTube, YouTube Music bez konta ----------
class InnerTube:
    """Neoficiálne rozhranie music.youtube.com, rovnaké ako používa Aeri.
    Bez konta a bez reklám, Google ho môže kedykoľvek zlomiť."""
    BASE = "https://music.youtube.com/youtubei/v1/"
    CONTEXT = {"client": {"clientName": "WEB_REMIX",
                          "clientVersion": "1.20241202.01.00",
                          "hl": "sk", "gl": "SK"}}

    def __init__(self, opener=None):
        self.opener = opener or self._post

    def _post(self, endpoint, body):
        req = urllib.request.Request(
            self.BASE + endpoint + "?prettyPrint=false",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json",
                     "User-Agent": "Mozilla/5.0",
                     "Origin": "https://music.youtube.com",
                     "Referer": "https://music.youtube.com/"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)

    def search(self, query, kinds=("song", "album", "artist", "playlist")):
        out, seen = [], set()
        for kind in kinds:
            body = {"context": self.CONTEXT, "query": query,
                    "params": FILTERS[kind]}
            data = self.opener("search", body)
            for item in parse_search(data, kind):
                if item.key not in seen:
                    seen.add(item.key)
                    out.append(item)
        return out

    def browse(self, browse_id):
        body = {"context": self.CONTEXT, "browseId": browse_id}
        return parse_browse(self.opener("browse", body))

def _runs_text(runs):
    return "".join(r.get("text", "") for r in runs or [])

def _flex_text(col):
    return _runs_text((col.get("musicResponsiveListItemFlexColumnRenderer") or {})
                      .get("text", {}).get("runs"))

def _walk(obj, key):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key:
                yield v
            yield from _walk(v, key)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v, key)

def parse_item(renderer, kind_hint="song"):
    cols = [_flex_text(c) for c in renderer.get("flexColumns", [])]
    title = cols[0] if cols else "(bez názvu)"
    rest = cols[1] if len(cols) > 1 else ""
    video_id = browse_id = ""
    for ep in _walk(renderer, "watchEndpoint"):
        if ep.get("videoId"):
            video_id = ep["videoId"]
            break
    # Hlavný odkaz položky je navigationEndpoint renderera. Odkazy vnútri
    # stĺpcov vedú na interpreta a album by sa tváril ako interpret.
    nav = (renderer.get("navigationEndpoint") or {}).get("browseEndpoint") or {}
    browse_id = nav.get("browseId", "")
    page_type = (((nav.get("browseEndpointContextSupportedConfigs") or {})
                  .get("browseEndpointContextMusicConfig") or {})
                 .get("pageType", ""))
    if not browse_id:
        for ep in _walk(renderer, "browseEndpoint"):
            if ep.get("browseId"):
                browse_id = ep["browseId"]
                break
    # Skladba nesie aj browseId kanála interpreta, videoId má prednosť.
    kind = kind_hint
    if video_id:
        kind = "song"
    elif page_type == "MUSIC_PAGE_TYPE_ALBUM":
        kind = "album"
    elif page_type == "MUSIC_PAGE_TYPE_ARTIST":
        kind = "artist"
    elif page_type in ("MUSIC_PAGE_TYPE_PLAYLIST", "MUSIC_PAGE_TYPE_AUDIOBOOK"):
        kind = "playlist"
    elif browse_id.startswith("MPRE"):
        kind = "album"
    elif browse_id.startswith("UC"):
        kind = "artist"
    elif browse_id.startswith(("VL", "PL", "RD")):
        kind = "playlist"
    # Druhý stĺpec býva: Skladba • Interpret • Album • 9:22 a podobne.
    parts = [p.strip() for p in re.split(r"[•·]", rest) if p.strip()]
    duration, year = 0, ""
    detail_bits = []
    for p in parts:
        if re.fullmatch(r"\d+:\d{2}(:\d{2})?", p):
            duration = parse_duration(p)
        elif re.fullmatch(r"(19|20)\d{2}", p):
            year = p
        elif fold(p) in ("skladba", "song", "album", "interpret", "artist",
                         "playlist", "video", "ep", "single", "singel"):
            continue
        else:
            detail_bits.append(p)
    artist = detail_bits[0] if detail_bits else ""
    album = detail_bits[1] if kind == "song" and len(detail_bits) > 1 else ""
    detail = ", ".join(detail_bits[2:] if album else detail_bits[1:])
    if kind != "song" and detail_bits:
        detail = ", ".join(detail_bits[1:]) or detail
    fixed = renderer.get("fixedColumns") or []
    if fixed and not duration:
        txt = _runs_text((fixed[0].get("musicResponsiveListItemFixedColumnRenderer")
                          or {}).get("text", {}).get("runs"))
        duration = parse_duration(txt)
    return Item(kind, title, artist, album, year, duration,
                video_id, browse_id, detail)

def parse_search(data, kind_hint="song"):
    return [parse_item(r, kind_hint)
            for r in _walk(data, "musicResponsiveListItemRenderer")]

def parse_browse(data):
    """Skladby albumu, playlistu alebo interpreta z browse odpovede."""
    items, seen = [], set()
    for r in _walk(data, "musicResponsiveListItemRenderer"):
        item = parse_item(r, "song")
        if item.video_id and item.video_id not in seen:
            seen.add(item.video_id)
            items.append(item)
    return items

# ---------- stream a prehrávač ----------
def find_ytdlp():
    for cand in (shutil.which("yt-dlp"),
                 str(Path.home() / ".local" / "bin" / "yt-dlp")):
        if cand and os.access(cand, os.X_OK):
            return cand
    return None

def resolve_stream(video_id, runner=None):
    """Priama audio adresa cez yt-dlp. Bez neho sa hrať nedá, povieme to."""
    ytdlp = find_ytdlp()
    if not ytdlp and runner is None:
        raise RuntimeError("yt-dlp som nenašlo, muziK.a ho potrebuje na stream, "
                           "v pinK.stuff sa nainštaluje spolu s ním")
    cmd = [ytdlp or "yt-dlp", "-f", "bestaudio", "--get-url", "--no-playlist",
           f"https://music.youtube.com/watch?v={video_id}"]
    run = runner or (lambda c: subprocess.run(c, capture_output=True,
                                              text=True, timeout=90))
    res = run(cmd)
    url = (res.stdout or "").strip().splitlines()
    if res.returncode != 0 or not url:
        tail = (res.stderr or "").strip().splitlines()
        raise RuntimeError("stream sa nepodarilo získať"
                           + (f": {tail[-1]}" if tail else ""))
    return url[0]

@dataclass
class Snapshot:
    playing: bool = False
    paused: bool = False
    ended: bool = False
    position: float = 0.0
    duration: float = 0.0
    volume: int = 70

class BasePlayer:
    def __init__(self, media, duration=0):
        self.media = media
        self.snap = Snapshot(playing=True, duration=float(duration or 0))
    def start(self):
        return self
    def toggle_pause(self):
        self.snap.paused = not self.snap.paused
    def seek(self, delta):
        self.snap.position = max(0.0, self.snap.position + delta)
    def set_volume(self, volume):
        self.snap.volume = max(0, min(100, volume))
    def poll(self):
        return self.snap
    def stop(self):
        self.snap.playing = False

class MpvPlayer(BasePlayer):
    """mpv bez videa, ovládanie cez IPC unix socket v JSON riadkoch."""
    def __init__(self, media, duration=0):
        super().__init__(media, duration)
        self.proc = None
        self.sock = None
        self.sock_path = ""
        self._lock = threading.Lock()

    def start(self):
        import tempfile
        if not shutil.which("mpv"):
            raise RuntimeError("mpv som nenašlo, v pinK.vin je v základe, "
                               "na tomto stroji ho treba doinštalovať")
        fd, self.sock_path = tempfile.mkstemp(prefix="muzika-mpv-", suffix=".sock")
        os.close(fd)
        os.unlink(self.sock_path)
        cmd = ["mpv", "--no-video", "--really-quiet", "--no-terminal",
               f"--input-ipc-server={self.sock_path}",
               f"--volume={self.snap.volume}", "--", self.media]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
        deadline = time.time() + 8
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("mpv skončilo hneď po štarte, stream asi nehrá")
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
        for i, prop in enumerate(["time-pos", "duration", "pause", "volume"]):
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
            elif name == "volume":
                self.snap.volume = int(float(value))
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
        self.snap.position = max(0.0, self.snap.position + delta)
        self._command(["seek", delta, "relative"])

    def set_volume(self, volume):
        self.snap.volume = max(0, min(100, volume))
        self._command(["set_property", "volume", self.snap.volume])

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
    """Prehrávač z premennej MUZIKA_PLAYER_CMD, na testy bez zvuku a siete."""
    def __init__(self, media, duration=0, cmd=None):
        super().__init__(media, duration)
        self.cmd = cmd or os.environ.get("MUZIKA_PLAYER_CMD", "")
        self.proc = None

    def start(self):
        if self.cmd:
            self.proc = subprocess.Popen(
                shlex.split(self.cmd) + [self.media],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, text=True)
        return self

    def _send(self, line):
        if self.proc and self.proc.stdin:
            try:
                self.proc.stdin.write(line + "\n")
                self.proc.stdin.flush()
            except OSError:
                pass

    def toggle_pause(self):
        super().toggle_pause()
        self._send("pause")

    def seek(self, delta):
        super().seek(delta)
        self._send(f"seek {delta}")

    def set_volume(self, volume):
        super().set_volume(volume)
        self._send(f"volume {self.snap.volume}")

    def stop(self):
        self._send("stop")
        super().stop()
        if self.proc:
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.terminate()

def make_player(media, duration=0):
    if os.environ.get("MUZIKA_PLAYER_CMD"):
        return CommandPlayer(media, duration).start()
    return MpvPlayer(media, duration).start()

# ---------- stav, obľúbené a história ----------
def state_path():
    base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    return base / "muzika" / "state.json"

def load_state(path=None):
    path = path or state_path()
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"favorites": [], "history": [], "volume": 70}

def save_state(state, path=None):
    path = Path(path or state_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(path)

# ---------- aplikácia ----------
class App:
    VIEWS = ["search", "queue", "playing"]

    def __init__(self, client=None, demo=False, state=None, resolver=None,
                 player_factory=None):
        self.client = client or InnerTube()
        self.demo = demo
        self.state = state if state is not None else load_state()
        self.resolver = resolver or resolve_stream
        self.player_factory = player_factory or make_player
        self.view = "search"
        self.query = "miles davis" if demo else ""
        self.results = list(DEMO_RESULTS) if demo else []
        self.queue = list(DEMO_QUEUE) if demo else []
        self.sel = 0
        self.qsel = 0
        self.current = -1
        self.player = None
        self.shuffle = False
        self.repeat = False
        self.message = ""
        self.help = False
        self.searching = False
        self.search_buf = ""
        self.volume = int(self.state.get("volume", 70))

    # ----- dáta -----
    def favorites(self):
        return [Item.from_dict(d) for d in self.state.get("favorites", [])]

    def is_favorite(self, item):
        return any(d.get("video_id") == item.video_id and item.video_id
                   for d in self.state.get("favorites", []))

    def toggle_favorite(self, item):
        if item.kind != "song" or not item.video_id:
            self.message = "obľúbené sú len skladby"
            return
        favs = self.state.setdefault("favorites", [])
        if self.is_favorite(item):
            self.state["favorites"] = [d for d in favs
                                        if d.get("video_id") != item.video_id]
            self.message = f"odobraté z obľúbených: {item.title}"
        else:
            favs.append(item.to_dict())
            self.message = f"obľúbené: {item.title}"
        self.persist()

    def persist(self):
        if not self.demo:
            self.state["volume"] = self.volume
            try:
                save_state(self.state)
            except OSError:
                pass

    def do_search(self, query):
        self.query = query.strip()
        if not self.query:
            return
        if self.demo:
            self.results = list(DEMO_RESULTS)
            self.message = "ukážkové dáta bez siete"
        else:
            try:
                self.results = self.client.search(self.query)
                self.message = f"{len(self.results)} výsledkov pre {self.query}"
            except Exception as e:
                self.results = []
                self.message = f"hľadanie zlyhalo: {e}"
        self.sel = 0
        self.view = "search"

    def open_item(self, item):
        """Enter na výsledku. Skladba hrá, album a playlist naplnia frontu,
        interpret ukáže svoje skladby vo fronte."""
        if item.kind == "song":
            if item not in self.queue:
                self.queue.append(item)
            self.play_index(self.queue.index(item))
            return
        if self.demo:
            self.queue = list(DEMO_QUEUE)
            self.qsel = 0
            self.view = "queue"
            self.message = f"{item.title}: {len(self.queue)} skladieb vo fronte"
            return
        try:
            tracks = self.client.browse(item.browse_id)
        except Exception as e:
            self.message = f"otvorenie zlyhalo: {e}"
            return
        if not tracks:
            self.message = f"{item.title}: žiadne skladby som nenašlo"
            return
        for t in tracks:
            if not t.artist and item.kind == "artist":
                t.artist = item.title
            if not t.album and item.kind == "album":
                t.album = item.title
                t.year = t.year or item.year
        self.queue = tracks
        self.qsel = 0
        self.view = "queue"
        self.message = f"{item.title}: {len(tracks)} skladieb vo fronte"

    def add_to_queue(self, item):
        if item.kind != "song":
            self.open_item(item)
            return
        if item in self.queue:
            self.message = f"už vo fronte: {item.title}"
            return
        self.queue.append(item)
        self.message = f"pridané do fronty: {item.title}"

    # ----- prehrávanie -----
    def play_index(self, index):
        if not (0 <= index < len(self.queue)):
            return
        item = self.queue[index]
        self.stop_player()
        try:
            media = item.video_id if self.demo else self.resolver(item.video_id)
            self.player = self.player_factory(media, item.duration)
            self.player.set_volume(self.volume)
        except Exception as e:
            self.player = None
            self.message = f"prehrávanie zlyhalo: {e}"
            return
        self.current = index
        self.qsel = index
        self.view = "playing"
        self.message = f"hrá {item.title}, {item.artist}"
        hist = self.state.setdefault("history", [])
        hist.insert(0, item.to_dict())
        self.state["history"] = hist[:50]
        self.persist()

    def stop_player(self):
        if self.player:
            self.player.stop()
            self.player = None

    def snapshot(self):
        if self.player:
            return self.player.poll()
        return Snapshot(volume=self.volume)

    def current_item(self):
        if 0 <= self.current < len(self.queue):
            return self.queue[self.current]
        return None

    def next_index(self, step=1):
        if not self.queue:
            return -1
        if self.shuffle and len(self.queue) > 1:
            choices = [i for i in range(len(self.queue)) if i != self.current]
            return random.choice(choices)
        nxt = self.current + step
        if nxt >= len(self.queue):
            return 0 if self.repeat else -1
        if nxt < 0:
            return len(self.queue) - 1 if self.repeat else 0
        return nxt

    def play_next(self, step=1):
        nxt = self.next_index(step)
        if nxt < 0:
            self.stop_player()
            self.message = "koniec fronty"
            return
        self.play_index(nxt)

    def tick(self):
        """Po skončení skladby posunie frontu ďalej."""
        if self.player and self.player.poll().ended:
            self.player = None
            if self.repeat and self.current >= 0 and not self.shuffle:
                self.play_index(self.current)
            else:
                self.play_next(1)

    # ----- klávesy -----
    def handle_key(self, key):
        if self.searching:
            if key in ("\r", "\n"):
                self.searching = False
                self.do_search(self.search_buf)
            elif key == "\x1b":
                self.searching = False
            elif key in ("\x7f", "\x08"):
                self.search_buf = self.search_buf[:-1]
            elif len(key) == 1 and key.isprintable():
                self.search_buf += key
            return True
        if self.help:
            self.help = False
            return True
        if key == "q":
            self.stop_player()
            return False
        if key == "?":
            self.help = True
        elif key == "/":
            self.searching = True
            self.search_buf = ""
        elif key == "\t":
            i = self.VIEWS.index(self.view)
            self.view = self.VIEWS[(i + 1) % len(self.VIEWS)]
        elif key in ("j", "DOWN"):
            self.move(1)
        elif key in ("k", "UP"):
            self.move(-1)
        elif key in ("\r", "\n"):
            self.enter()
        elif key == "a":
            item = self.selected()
            if item:
                self.add_to_queue(item)
        elif key == " ":
            if self.player:
                self.player.toggle_pause()
        elif key == "n":
            self.play_next(1)
        elif key == "p":
            self.play_next(-1)
        elif key == "s":
            self.shuffle = not self.shuffle
            self.message = "náhodné poradie " + ("zapnuté" if self.shuffle else "vypnuté")
        elif key == "r":
            self.repeat = not self.repeat
            self.message = "opakovanie " + ("zapnuté" if self.repeat else "vypnuté")
        elif key == "f":
            item = self.selected() or self.current_item()
            if item:
                self.toggle_favorite(item)
        elif key == "x" and self.view == "queue" and self.queue:
            gone = self.queue.pop(self.qsel)
            if self.current == self.qsel:
                self.stop_player()
                self.current = -1
            elif self.current > self.qsel:
                self.current -= 1
            self.qsel = max(0, min(self.qsel, len(self.queue) - 1))
            self.message = f"odstránené z fronty: {gone.title}"
        elif key in ("+", "="):
            self.volume = min(100, self.volume + 5)
            if self.player:
                self.player.set_volume(self.volume)
            self.persist()
        elif key == "-":
            self.volume = max(0, self.volume - 5)
            if self.player:
                self.player.set_volume(self.volume)
            self.persist()
        elif key == "RIGHT" and self.player:
            self.player.seek(15)
        elif key == "LEFT" and self.player:
            self.player.seek(-15)
        elif key == "\x1b":
            if self.view == "playing":
                self.view = "queue"
            elif self.view == "queue":
                self.view = "search"
        return True

    def move(self, delta):
        if self.view == "search" and self.results:
            self.sel = max(0, min(len(self.results) - 1, self.sel + delta))
        elif self.view == "queue" and self.queue:
            self.qsel = max(0, min(len(self.queue) - 1, self.qsel + delta))

    def selected(self):
        if self.view == "search" and self.results:
            return self.results[self.sel]
        if self.view == "queue" and self.queue:
            return self.queue[self.qsel]
        return self.current_item()

    def enter(self):
        if self.view == "search" and self.results:
            self.open_item(self.results[self.sel])
        elif self.view == "queue" and self.queue:
            self.play_index(self.qsel)

# ---------- vykreslenie 80x25 ----------
def header(app, now=None):
    now = now or datetime.now()
    stamp = f"{DAYS_SK[now.weekday()]} {now.day}.{now.month}.  {now:%H:%M}"
    left = C.pink("|") + C.mint("°") + C.pink(">") + " muziK.a   YouTube Music v texte"
    lines = [pad(left, 80 - width(stamp)) + C.dim(stamp), "─" * 80]
    tabs = []
    for view, label in (("search", "Hľadanie"), ("queue", "Playlist"),
                        ("playing", "Prehrávanie")):
        tabs.append(f"[ {label} ]" if app.view == view else f"  {label}  ")
    lines.append("  " + "  ".join(
        C.mint(t) if t.startswith("[") else C.dim(t) for t in tabs)
        + C.dim("      / hľadať   ? pomoc   q koniec"))
    lines.append("")
    return lines

def footer(app, text):
    lines = [""]
    if app.message:
        lines.append(C.mint(clip(app.message, 80)))
    else:
        lines.append("")
    lines.append(C.dim(clip(text, 80)))
    return lines

def finish(lines):
    lines = [pad(clip(l, 80), 80) for l in lines[:25]]
    while len(lines) < 25:
        lines.append(" " * 80)
    return lines

def render_search(app, now=None):
    lines = header(app, now)
    query = app.search_buf if app.searching else app.query
    cursor = "▌" if app.searching else ""
    lines.append("  ┌─ hľadať " + "─" * 67 + "┐")
    lines.append("  │ " + pad(clip(f"{query}{cursor}", 38), 38)
                 + C.dim("skladby, albumy, interpreti, playlisty   bez konta") + " │")
    lines.append("  └" + "─" * 76 + "┘")
    lines.append("")
    lines.append(C.dim("     typ       názov                         interpret / album        dĺžka"))
    lines.append("  " + "─" * 74)
    if not app.results:
        lines.append(C.dim("  Nič tu nie je. Stlač / a napíš, čo hľadáš."))
    start = max(0, min(app.sel - 3, max(0, len(app.results) - 8)))
    for i, item in enumerate(app.results[start:start + 8], start):
        mark = "▶" if i == app.sel else " "
        fav = "★" if app.is_favorite(item) else " "
        dur = fmt_duration(item.duration) if item.duration else item.detail
        row = (f"{mark} {KIND_ICON[item.kind]}{fav} {pad(KIND_SK[item.kind], 9)} "
               f"{pad(clip(item.title, 29), 29)} {pad(clip(item.subtitle, 24), 24)} "
               f"{dur:>6}")
        lines.append(C.pink(row) if i == app.sel else row)
    while len(lines) < 17:
        lines.append("")
    item = app.selected()
    lines.append("  ┌─ popis namiesto obalu " + "─" * 52 + "┐")
    desc = item.cover_description() if item else "Vyber výsledok, popis bude tu."
    lines.append("  │ " + pad(clip(desc, 74), 74) + " │")
    lines.append("  │ " + pad(C.dim("Obrázok sa nesťahuje. Stačí názov, interpret, album a rok."), 74) + " │")
    lines.append("  └" + "─" * 76 + "┘")
    lines += footer(app, "j/k alebo ↑↓ pohyb   Enter hrať   a pridať do fronty   Tab pohľad")
    lines.append(C.dim("/ nové hľadanie   f obľúbené   Esc späť   q koniec"))
    return finish(lines)

def render_queue(app, now=None):
    lines = header(app, now)
    total = sum(i.duration for i in app.queue)
    lines.append(f"  Fronta        {len(app.queue)} skladieb   {fmt_duration(total)}")
    lines.append(C.dim(f"  bez konta   bez reklám   poradie: "
                       f"{'náhodné' if app.shuffle else 'pôvodné'}   opakovanie: "
                       f"{'zapnuté' if app.repeat else 'vypnuté'}"))
    lines.append("  " + "─" * 74)
    lines.append(C.dim("  #   názov                         interpret                album      dĺžka"))
    lines.append("  " + "─" * 74)
    if not app.queue:
        lines.append(C.dim("  Fronta je prázdna. V hľadaní stlač a alebo Enter na albume."))
    start = max(0, min(app.qsel - 3, max(0, len(app.queue) - 10)))
    for i, item in enumerate(app.queue[start:start + 10], start):
        mark = "▶" if i == app.current else ("›" if i == app.qsel else " ")
        fav = "★" if app.is_favorite(item) else " "
        row = (f"{mark} {i + 1:<3}{fav} {pad(clip(item.title, 29), 29)} "
               f"{pad(clip(item.artist, 24), 24)} {pad(clip(item.album, 10), 10)} "
               f"{fmt_duration(item.duration):>6}")
        if i == app.current:
            lines.append(C.pink(row))
        elif i == app.qsel:
            lines.append(C.mint(row))
        else:
            lines.append(row)
    while len(lines) < 19:
        lines.append("")
    snap, cur = app.snapshot(), app.current_item()
    lines.append("  ┌─ teraz hrá " + "─" * 63 + "┐")
    if cur:
        frac = snap.position / snap.duration if snap.duration else 0
        state = "⏸" if snap.paused else "▶"
        lines.append("  │ " + pad(clip(
            f"{state} {cur.title}, {cur.artist}   {bar(frac, 22)}  "
            f"{fmt_duration(snap.position)} / {fmt_duration(snap.duration)}", 74), 74) + " │")
    else:
        lines.append("  │ " + pad(C.dim("nič nehrá, Enter na skladbe ju spustí"), 74) + " │")
    lines.append("  └" + "─" * 76 + "┘")
    lines += footer(app, "medzera pauza   n/p ďalšia a predchádzajúca   s náhodné poradie")
    lines.append(C.dim("r opakovanie   a pridať skladbu   x odstrániť z fronty   q koniec"))
    return finish(lines)

def render_playing(app, now=None):
    lines = header(app, now)
    snap, cur = app.snapshot(), app.current_item()
    if not cur:
        lines += ["", C.dim("  Nič nehrá. V hľadaní alebo fronte stlač Enter na skladbe.")]
        lines += footer(app, "Tab pohľad   / hľadať   q koniec")
        return finish(lines)
    def center(s):
        return " " * max(0, (80 - width(s)) // 2) + s
    lines.append(center(C.bold(clip(cur.title, 70))))
    lines.append(center(clip(cur.artist, 70)))
    sub = ", ".join(b for b in (cur.album + (f" ({cur.year})" if cur.year else "")
                                if cur.album else "", cur.detail) if b)
    lines.append(center(C.dim(clip(sub, 70))))
    lines.append("")
    lines.append(center("┌─ obal len ako popis ───────────────────────┐"))
    lines.append(center("│  " + pad(clip("♪   " + cur.cover_description(), 42), 42) + "│"))
    lines.append(center("│  " + pad(C.dim("obrázok sa v CLI nezobrazuje"), 42) + "│"))
    lines.append(center("└────────────────────────────────────────────┘"))
    lines.append("")
    eq = "▁ ▃ ▅ ▇ █ ▇ ▅ ▃ ▁ ▃ ▅ ▇ █ ▇ ▅ ▃ ▁ ▃ ▅ ▇ ▅"
    lines.append(center(C.mint(eq) if not snap.paused else C.dim(eq)))
    lines.append("")
    frac = snap.position / snap.duration if snap.duration else 0
    left = max(0, snap.duration - snap.position)
    state = "⏸ pauza" if snap.paused else "▶ hrá"
    lines.append(f"        {state}   {C.mint(bar(frac, 30))}  "
                 f"{fmt_duration(snap.position)} / {fmt_duration(snap.duration)}"
                 f"   -{fmt_duration(left)}")
    lines.append(f"        hlasitosť  {bar(app.volume / 100, 20)}  {app.volume} %"
                 + C.dim("     kvalita okolo 128 kb/s bez konta"))
    nxt = app.queue[app.next_index(1)] if app.next_index(1) >= 0 else None
    lines.append("        ďalej:  " + (f"{nxt.title}, {nxt.artist}" if nxt else "koniec fronty"))
    lines.append("  ┌─ fronta " + "─" * 66 + "┐")
    front = "   ".join(f"{i + 1} {it.title}" + (" (hrá)" if i == app.current else "")
                        for i, it in enumerate(app.queue[:5]))
    lines.append("  │ " + pad(clip(front, 74), 74) + " │")
    lines.append("  └" + "─" * 76 + "┘")
    lines += footer(app, "medzera pauza   ←/→ posun 15 s   n/p ďalšia a predchádzajúca")
    lines.append(C.dim("+/- hlasitosť   f obľúbené   Esc playlist   q koniec"))
    return finish(lines)

def render_help(app, now=None):
    lines = header(app, now)
    lines += [
        C.bold("  Pomoc"),
        "",
        "  / hľadať skladby, albumy, interpretov a playlisty",
        "  j/k alebo šípky pohyb, Enter hrať alebo otvoriť album",
        "  a pridať skladbu do fronty, x odstrániť z fronty",
        "  medzera pauza, n/p ďalšia a predchádzajúca skladba",
        "  ←/→ posun o 15 sekúnd, +/- hlasitosť",
        "  s náhodné poradie, r opakovanie, f obľúbené",
        "  Tab prepína Hľadanie, Playlist a Prehrávanie",
        "  Esc späť, q koniec",
        "",
        C.dim("  Bez konta a bez reklám cez neoficiálne rozhranie YouTube Music."),
        C.dim("  Google ho môže kedykoľvek zlomiť, rovnako ako pri Aeri."),
        C.dim("  Covery sa nesťahujú, namiesto obalu je len popis z metadát."),
    ]
    lines += footer(app, "ľubovoľná klávesa zavrie pomoc")
    return finish(lines)

def render(app, now=None):
    if app.help:
        lines = render_help(app, now)
    elif app.view == "queue":
        lines = render_queue(app, now)
    elif app.view == "playing":
        lines = render_playing(app, now)
    else:
        lines = render_search(app, now)
    return [C.bg(l) for l in lines]

# ---------- interaktívny režim ----------
def read_key(fd):
    import select
    ch = os.read(fd, 1)
    if not ch:
        return "q"
    if ch == b"\x1b":
        ready, _, _ = select.select([fd], [], [], 0.05)
        if not ready:
            return "\x1b"
        seq = os.read(fd, 2)
        return {b"[A": "UP", b"[B": "DOWN", b"[C": "RIGHT",
                b"[D": "LEFT"}.get(seq, "\x1b")
    return ch.decode("utf-8", "ignore")

def interactive(app):
    import select, termios, tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    out = sys.stdout
    try:
        tty.setraw(fd)
        out.write("\033[?25l\033[2J")
        while True:
            app.tick()
            frame = "\r\n".join(render(app))
            out.write("\033[H" + frame)
            out.flush()
            ready, _, _ = select.select([fd], [], [], 0.5)
            if ready and not app.handle_key(read_key(fd)):
                break
    finally:
        app.stop_player()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        out.write("\033[?25h\033[2J\033[H")
        out.flush()
    return 0

# ---------- CLI ----------
def main(argv=None):
    p = argparse.ArgumentParser(
        prog="muzika",
        description="muziK.a, YouTube Music v texte pre pinK.vin, bez konta")
    p.add_argument("--demo", action="store_true", help="ukážkové dáta bez siete")
    p.add_argument("--search", metavar="DOTAZ", help="hľadaj a vypíš výsledky")
    p.add_argument("--play", metavar="DOTAZ",
                   help="hľadaj skladbu a hraj ju, Ctrl+C koniec")
    p.add_argument("--favorites", action="store_true", help="vypíš obľúbené")
    p.add_argument("--version", action="store_true", help="verzia")
    args = p.parse_args(argv)
    if args.version:
        print(f"muziK.a {VERSION}")
        return 0
    app = App(demo=args.demo)
    if args.favorites:
        favs = app.favorites()
        if not favs:
            print("Žiadne obľúbené skladby. V appke ich pridáš klávesom f.")
        for i, item in enumerate(favs, 1):
            print(f"{i:>3}  {item.title}  {item.subtitle}  "
                  f"{fmt_duration(item.duration)}")
        return 0
    if args.search or args.play:
        query = args.search or args.play
        if args.demo:
            app.do_search(query)
        else:
            try:
                app.results = app.client.search(
                    query, kinds=("song",) if args.play else
                    ("song", "album", "artist", "playlist"))
            except Exception as e:
                print(f"Hľadanie zlyhalo: {e}", file=sys.stderr)
                return 1
        if not app.results:
            print(f"Nič som nenašlo pre {query}.")
            return 1
        for i, item in enumerate(app.results[:20], 1):
            dur = fmt_duration(item.duration) if item.duration else item.detail
            print(f"{i:>3}  {KIND_ICON[item.kind]} {KIND_SK[item.kind]:<9} "
                  f"{item.title}  {item.subtitle}  {dur}")
        if args.play:
            song = next((i for i in app.results if i.kind == "song"), None)
            if not song:
                print("Žiadna skladba na prehranie.", file=sys.stderr)
                return 1
            app.queue = [song]
            app.play_index(0)
            if not app.player:
                print(app.message, file=sys.stderr)
                return 1
            print(app.message + ", Ctrl+C koniec")
            try:
                while app.player and not app.player.poll().ended:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
            app.stop_player()
        return 0
    if not sys.stdin.isatty():
        C.on = False
        print("\n".join(render(app)))
        return 0
    return interactive(app)

if __name__ == "__main__":
    raise SystemExit(main())
