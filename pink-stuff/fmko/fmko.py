#!/usr/bin/env python3
# |°> fmK.o, internetové rádio pre pinK.vin z pinK.stuff.
# Len štandardná knižnica Pythonu. Prehráva mpv cez IPC socket,
# záloha je mpg123 bez IPC. Obrazovky 80x25 ako MS-DOS aplikácia.
# Farby pinK.vin: námornícka modrá #071A2B, ľadová biela #EEF5F7,
# mätová #7FE0B0, ružová #FF7BAC.
import argparse, json, os, re, shlex, shutil, signal, socket, subprocess
import sys, tempfile, time, unicodedata
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

VERSION = "0.1.0"
DAYS_SK = ["pondelok", "utorok", "streda", "štvrtok", "piatok", "sobota", "nedeľa"]
VIEWS = [("stations", "Stanice"), ("favorites", "Obľúbené"), ("recent", "Nedávne")]
RECENT_LIMIT = 20

# Predvolené slovenské stanice, rovnaké streamy ako config/radios.txt
# v pinK.vin. Žáner je orientačný, bitrate je len tam, kde ho URL
# alebo radios.txt priznáva, inde fmK.o nič nevymýšľa.
DEFAULT_STATIONS_TEXT = """\
Rádio Slovensko | správy a publicistika | 128 kb/s | https://icecast.stv.livebox.sk/slovensko_128.mp3
Rádio_FM | alternatíva a hudba | 128 kb/s | https://icecast.stv.livebox.sk/fm_128.mp3
Rádio Devín | kultúra a klasika | 128 kb/s | https://icecast.stv.livebox.sk/devin_128.mp3
Rádio Litera | literatúra | 128 kb/s | https://icecast.stv.livebox.sk/litera_128.mp3
Rádio Regina Východ | regionálne | 128 kb/s | http://icecast.stv.livebox.sk/regina-ke_128.mp3
Rádio Regina Stred | regionálne | 128 kb/s | http://icecast.stv.livebox.sk/regina-bb_128.mp3
Rádio Regina Západ | regionálne | 128 kb/s | http://icecast.stv.livebox.sk/regina-ba_128.mp3
Rádio Patria | menšiny | 128 kb/s | https://icecast.stv.livebox.sk/patria_128.mp3
Rádio Junior | deti a rodina | 128 kb/s | http://live.slovakradio.sk:8000/Junior_128.mp3
Radio Slovakia International | pre zahraničie | 128 kb/s | http://icecast.stv.livebox.sk/rsi_128.mp3
Rádio Expres | pop a správy | 128 kb/s | https://stream.bauermedia.sk/128.mp3
Europa 2 | pop |  | https://stream.bauermedia.sk/europa2.mp3
Fun rádio | pop | 128 kb/s | http://stream.funradio.sk:8000/fun128.mp3
Rádio Vlna | hudba |  | http://stream.radiovlna.sk/vlna-hi.mp3
Rádio Melody | hudba |  | https://stream.bauermedia.sk/melody-hi.mp3
Rock Radio | rock |  | https://stream.bauermedia.sk/rock-hi.mp3
Rádio Lumen | kresťanské | 128 kb/s | http://audio.lumen.sk:8000/live128.mp3
Rádio Košice | regionálne | 128 kb/s | http://stream.ecce.sk:8000/radiokosice-128.mp3
"""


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
    """Skráti obyčajný text bez ANSI kódov na n stĺpcov."""
    out, w = "", 0
    for ch in s:
        cw = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if w + cw > n:
            break
        out += ch
        w += cw
    return out


def fold(s):
    """Malé písmená bez diakritiky, na hľadanie a porovnávanie názvov."""
    decomposed = unicodedata.normalize("NFKD", s or "")
    return "".join(ch for ch in decomposed
                   if not unicodedata.combining(ch)).lower().strip()


# ---------- stanice a konfigurácia ----------
@dataclass(frozen=True)
class Station:
    name: str
    genre: str = ""
    bitrate: str = ""
    url: str = ""

    @property
    def key(self):
        return fold(self.name)


def _norm_bitrate(value):
    value = (value or "").strip()
    m = re.fullmatch(r"(\d+)\s*(kb/s|kbps|kbit/s)?", value, re.IGNORECASE)
    if m:
        return f"{m.group(1)} kb/s"
    return value


def parse_stations(text):
    """Parser stations.txt. Prijíma nový aj starý formát:
    Názov | žáner | bitrate | URL
    Názov | žáner | URL   alebo   Názov | bitrate | URL
    Názov | URL           starý formát z radios.txt
    Riadky s # a prázdne riadky sa preskakujú, neplatné tiež."""
    stations, seen = [], set()
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "|" not in line:
            continue
        parts = [p.strip() for p in line.split("|")]
        name, url = parts[0], parts[-1]
        if not name or "://" not in url:
            continue
        genre, bitrate = "", ""
        middle = parts[1:-1]
        if len(middle) == 1:
            if re.fullmatch(r"\d+\s*(kb/s|kbps|kbit/s)?", middle[0], re.IGNORECASE):
                bitrate = middle[0]
            else:
                genre = middle[0]
        elif len(middle) >= 2:
            genre = " | ".join(middle[:-1])
            bitrate = middle[-1]
        station = Station(name, genre, _norm_bitrate(bitrate), url)
        if station.key in seen:
            continue
        seen.add(station.key)
        stations.append(station)
    return stations


def default_stations():
    return parse_stations(DEFAULT_STATIONS_TEXT)


def config_dir():
    return Path(os.environ.get("FMKO_CONFIG", Path.home() / ".config" / "fmko"))


def load_stations(cfg=None):
    """Vlastný stations.txt nahrádza predvolený zoznam celý.
    Bez súboru, alebo s prázdnym a neplatným, hrajú predvolené stanice."""
    path = (cfg or config_dir()) / "stations.txt"
    if path.exists():
        try:
            stations = parse_stations(path.read_text(encoding="utf-8"))
        except OSError:
            stations = []
        if stations:
            return stations
    return default_stations()


def _load_names(path):
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    names, seen = [], set()
    for line in lines:
        name = line.strip()
        if name and not name.startswith("#") and fold(name) not in seen:
            seen.add(fold(name))
            names.append(name)
    return names


def _save_names(path, names):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(n + "\n" for n in names), encoding="utf-8")


def load_favorites(cfg=None):
    return _load_names((cfg or config_dir()) / "favorites.txt")


def save_favorites(names, cfg=None):
    _save_names((cfg or config_dir()) / "favorites.txt", names)


def toggle_favorite(name, cfg=None):
    """Prepne obľúbenú stanicu v súbore. Vráti True, ak je teraz obľúbená."""
    favorites = load_favorites(cfg)
    if fold(name) in [fold(f) for f in favorites]:
        favorites = [f for f in favorites if fold(f) != fold(name)]
        save_favorites(favorites, cfg)
        return False
    favorites.append(name)
    save_favorites(favorites, cfg)
    return True


def load_recent(cfg=None):
    return _load_names((cfg or config_dir()) / "recent.txt")


def add_recent(name, cfg=None, limit=RECENT_LIMIT):
    """Nedávne stanice, najnovšia prvá, bez duplicít, najviac limit."""
    recent = [n for n in load_recent(cfg) if fold(n) != fold(name)]
    recent.insert(0, name)
    recent = recent[:limit]
    _save_names((cfg or config_dir()) / "recent.txt", recent)
    return recent


def stations_by_names(stations, names):
    """Stanice v poradí mien zo súboru, neznáme mená sa preskočia."""
    by_key = {st.key: st for st in stations}
    return [by_key[fold(n)] for n in names if fold(n) in by_key]


def search_stations(stations, query):
    """Hľadanie bez diakritiky v názve a žánri."""
    q = fold(query)
    if not q:
        return list(stations)
    return [st for st in stations if q in fold(st.name) or q in fold(st.genre)]


def resolve_station(stations, arg):
    """--play argument: číslo od 1, presný názov, alebo jednoznačný
    začiatok či časť názvu bez diakritiky. Vráti (stanica, kandidáti)."""
    arg = (arg or "").strip()
    if arg.isdigit():
        idx = int(arg) - 1
        if 0 <= idx < len(stations):
            return stations[idx], []
        return None, []
    q = fold(arg)
    exact = [st for st in stations if st.key == q]
    if exact:
        return exact[0], []
    matches = [st for st in stations if q in st.key]
    if len(matches) == 1:
        return matches[0], []
    return None, matches


# ---------- prehrávač ----------
class Player:
    """Jeden bežiaci prehrávač streamu.

    mpv: ovládanie cez IPC socket, pauza, hlasitosť, metadáta,
         nahrávanie cez stream-record.
    mpg123: záloha bez IPC. Hlasitosť, metadáta ani nahrávanie
         nevie a fmK.o to čestne povie. Pauza je len SIGSTOP,
         stream sa po dlhej pauze môže rozpadnúť.
    custom: príkaz z FMKO_PLAYER_CMD, URL sa pridá na koniec,
         alebo sa nahradí zástupný text {url}. Na testy bez
         zvuku a siete, správanie ako mpg123 bez IPC.
    """

    def __init__(self, station, volume=70, cmd=None, kind=None, record_dir=None):
        self.station = station
        self.volume = max(0, min(100, int(volume)))
        self.record_dir = Path(record_dir or os.environ.get(
            "FMKO_RECORD_DIR", Path.home() / "Music" / "fmko"))
        self.proc = None
        self.paused = False
        self.recording_path = None
        self.metadata = {}
        self._ipc_path = None
        self._log_path = None
        self._request_id = 0
        env_cmd = os.environ.get("FMKO_PLAYER_CMD", "").strip()
        if cmd is not None:
            self.cmd = list(cmd)
            self.kind = kind or "custom"
        elif env_cmd:
            self.cmd = shlex.split(env_cmd)
            self.kind = kind or "custom"
        elif shutil.which("mpv"):
            self.cmd = ["mpv"]
            self.kind = kind or "mpv"
        elif shutil.which("mpg123"):
            self.cmd = ["mpg123"]
            self.kind = kind or "mpg123"
        else:
            raise RuntimeError(
                "nenašlo som mpv ani mpg123, nainštaluj mpv "
                "alebo nastav FMKO_PLAYER_CMD")

    @property
    def has_ipc(self):
        return self.kind == "mpv"

    def argv(self):
        url = self.station.url
        if self.kind == "mpv":
            self._ipc_path = str(Path(tempfile.gettempdir()) /
                                 f"fmko-{os.getpid()}-{id(self)}.sock")
            return self.cmd + [
                "--no-video", "--no-terminal", "--no-ytdl", "--cache=yes",
                f"--volume={self.volume}",
                f"--input-ipc-server={self._ipc_path}", url]
        if self.kind == "mpg123":
            return self.cmd + ["-q", url]
        args = [a.replace("{url}", url).replace("{name}", self.station.name)
                for a in self.cmd]
        if not any("{url}" in a for a in self.cmd):
            args.append(url)
        return args

    def start(self):
        argv = self.argv()
        log = tempfile.NamedTemporaryFile(
            prefix="fmko-player-", suffix=".log", delete=False)
        self._log_path = log.name
        try:
            self.proc = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=log)
        except OSError as e:
            log.close()
            raise RuntimeError(f"prehrávač {argv[0]} sa nepodarilo spustiť: {e}")
        log.close()
        if self.has_ipc:
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    break
                if self._ipc_path and os.path.exists(self._ipc_path):
                    if self._ipc([["get_property", "pause"]]) is not None:
                        return self
                time.sleep(0.05)
            if self.proc.poll() is not None:
                raise RuntimeError(
                    f"mpv skončilo hneď po štarte (kód {self.proc.returncode})"
                    + (f": {self.log_tail()}" if self.log_tail() else ""))
        return self

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def log_tail(self):
        try:
            lines = Path(self._log_path).read_text(
                encoding="utf-8", errors="replace").strip().splitlines()
        except (OSError, TypeError):
            return ""
        return lines[-1].strip()[:120] if lines else ""

    # --- mpv IPC ---
    def _ipc(self, commands):
        """Pošle príkazy cez jeden socket, vráti zoznam dát alebo None."""
        if not self.has_ipc or not self._ipc_path:
            return None
        ids = []
        payload = b""
        for command in commands:
            self._request_id += 1
            ids.append(self._request_id)
            payload += (json.dumps({"command": command,
                                     "request_id": self._request_id})
                        + "\n").encode("utf-8")
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(1.0)
                sock.connect(self._ipc_path)
                sock.sendall(payload)
                results = {}
                buf = b""
                while len(results) < len(ids):
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        if not line.strip():
                            continue
                        try:
                            msg = json.loads(line.decode("utf-8", "replace"))
                        except ValueError:
                            continue
                        if msg.get("request_id") in ids:
                            results[msg["request_id"]] = (
                                msg.get("data")
                                if msg.get("error") == "success" else None)
                return [results.get(i) for i in ids]
        except OSError:
            return None

    def poll_metadata(self):
        """Metadáta z mpv, ak ich stream dá. Bez IPC prázdny dict."""
        if not self.has_ipc or not self.alive():
            return self.metadata
        props = ["pause", "volume", "media-title", "metadata",
                 "audio-bitrate", "paused-for-cache", "demuxer-cache-duration"]
        values = self._ipc([["get_property", p] for p in props])
        if values is None:
            return self.metadata
        data = dict(zip(props, values))
        if isinstance(data.get("pause"), bool):
            self.paused = data["pause"]
        if isinstance(data.get("volume"), (int, float)):
            self.volume = int(round(data["volume"]))
        title = data.get("media-title") or ""
        if "://" in str(title):
            title = ""
        meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        icy = ""
        for key in ("icy-title", "title", "Title", "icy-name"):
            if meta.get(key):
                icy = str(meta[key])
                break
        artist = str(meta.get("artist") or meta.get("Artist") or "")
        if artist and icy and artist not in icy:
            icy = f"{artist}, {icy}"
        bitrate = ""
        if isinstance(data.get("audio-bitrate"), (int, float)) \
                and data["audio-bitrate"] > 0:
            bitrate = f"{round(data['audio-bitrate'] / 1000)} kb/s"
        cache = data.get("demuxer-cache-duration")
        self.metadata = {
            "title": str(title).strip(),
            "icy": icy.strip(),
            "bitrate": bitrate,
            "paused_for_cache": bool(data.get("paused-for-cache")),
            "cache_seconds": cache if isinstance(cache, (int, float)) else None,
        }
        return self.metadata

    # --- ovládanie ---
    def pause_toggle(self):
        if not self.alive():
            return self.paused
        if self.has_ipc:
            self._ipc([["cycle", "pause"]])
            values = self._ipc([["get_property", "pause"]])
            if values and isinstance(values[0], bool):
                self.paused = values[0]
            else:
                self.paused = not self.paused
        elif self.paused:
            os.kill(self.proc.pid, signal.SIGCONT)
            self.paused = False
        else:
            os.kill(self.proc.pid, signal.SIGSTOP)
            self.paused = True
        return self.paused

    def set_volume(self, volume):
        """True len pri mpv. Bez IPC hlasitosť fmK.o nepredstiera."""
        volume = max(0, min(100, int(volume)))
        if not self.has_ipc or not self.alive():
            return False
        if self._ipc([["set_property", "volume", volume]]) is None:
            return False
        self.volume = volume
        return True

    def record_toggle(self):
        """Nahrávanie surového streamu cez mpv stream-record.
        Predvolene vypnuté. Vráti cestu, None pri vypnutí,
        False keď prehrávač nahrávanie nevie."""
        if not self.has_ipc or not self.alive():
            return False
        if self.recording_path:
            self._ipc([["set_property", "stream-record", ""]])
            self.recording_path = None
            return None
        self.record_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", fold(self.station.name)).strip("-")
        ext = ".mp3" if self.station.url.lower().split("?")[0].endswith(".mp3") \
            else ".stream"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = self.record_dir / f"{slug or 'radio'}-{stamp}{ext}"
        if self._ipc([["set_property", "stream-record", str(path)]]) is None:
            return False
        self.recording_path = path
        return path

    def stop(self):
        if self.proc is None:
            return
        if self.paused and not self.has_ipc and self.alive():
            try:
                os.kill(self.proc.pid, signal.SIGCONT)
            except OSError:
                pass
            self.paused = False
        if self.alive() and self.has_ipc:
            self._ipc([["quit"]])
            try:
                self.proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
        if self.alive():
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2.0)
        self.recording_path = None
        if self._ipc_path:
            try:
                os.unlink(self._ipc_path)
            except OSError:
                pass
            self._ipc_path = None


# ---------- vykreslenie 80x25 ----------
def header(view, title, counts=None, today=None):
    today = today or date.today()
    clock = datetime.now().strftime("%H:%M")
    right = f"{DAYS_SK[today.weekday()]} {today.day}.{today.month}.  {clock}"
    left = f"|°> fmK.o   {title}"
    line1 = pad(left, 80 - width(right)) + right
    tabs = []
    for key, label in VIEWS:
        text = label
        if counts and key in counts:
            text = f"{label} {counts[key]}"
        tabs.append(f"[ {text} ]" if key == view else f"  {text}  ")
    line3 = " ".join(tabs) + "      / hľadať    ? pomoc    q koniec"
    return [C.mint(clip(line1, 80)), C.dim("─" * 80), clip(line3, 80), ""]


def footer25(lines):
    lines = [clip_plain(line) for line in lines[:25]]
    while len(lines) < 25:
        lines.append("")
    return lines


def clip_plain(line):
    return line if width(line) <= 80 else clip(re.sub(r"\033\[[0-9;]*m", "", line), 80)


def bar(value, total=100, cells=20):
    filled = 0 if total <= 0 else round(cells * max(0, min(total, value)) / total)
    return "█" * filled + "░" * (cells - filled)


EQ_BLOCKS = "▁▂▃▄▅▆▇█"


def equalizer(tick=0, seed="", paused=False, cells=21):
    """Dekoratívny ekvalizér z blokových znakov. Nie je to analýza
    zvuku, mpv IPC úrovne signálu jednoducho nedáva. Pri pauze stojí."""
    if paused:
        return " ".join("▁" for _ in range(cells))
    base = sum(ord(ch) for ch in seed)
    out = []
    for i in range(cells):
        level = (base + tick * 3 + i * 5 + (i * i + tick) % 7) % len(EQ_BLOCKS)
        # stred vyššie ako kraje, nech to vyzerá ako hudba a nie šum
        level = max(0, min(7, level - abs(i - cells // 2) // 4))
        out.append(EQ_BLOCKS[level])
    return " ".join(out)


def _box(title, body_lines):
    top = "┌─ " + title + " " + "─" * max(0, 75 - width(title)) + "┐"
    lines = [clip(top, 80)]
    for body in body_lines:
        lines.append("│ " + pad(clip_plain(body), 76) + " │")
    lines.append("└" + "─" * 78 + "┘")
    return lines


def _sleep_text(sleep_remaining):
    if sleep_remaining is None:
        return "vypnutý"
    seconds = max(0, int(sleep_remaining))
    return f"o {seconds // 60}:{seconds % 60:02d}"


def render_list(stations, view="stations", selected=0, favorites=(),
                playing=None, paused=False, volume=70, query="",
                message="", prompt=None, player_kind="",
                sleep_remaining=None, tick=0, counts=None, today=None):
    fav_keys = {fold(f) for f in favorites}
    title = "internetové rádio" + (f"   /{query}" if query and prompt is None else "")
    lines = header(view, title, counts, today)
    lines.append(C.dim("     názov stanice                  žáner                  stream     stav"))
    lines.append(C.dim("  " + "─" * 76))
    visible_rows = 12
    start = 0
    if selected >= visible_rows:
        start = min(selected - visible_rows + 1,
                    max(0, len(stations) - visible_rows))
    rows = []
    for idx in range(start, min(len(stations), start + visible_rows)):
        st = stations[idx]
        is_playing = playing is not None and st.key == playing.key
        mark = "▶" if is_playing and not paused else ("‖" if is_playing else " ")
        star = "★" if st.key in fav_keys else " "
        state = "hrá" if is_playing and not paused else ("pauza" if is_playing else "")
        row = (f"{mark} {star}  {pad(clip(st.name, 31), 31)}  "
               f"{pad(clip(st.genre or '-', 22), 22)}  "
               f"{pad(clip(st.bitrate or '-', 9), 9)}  {state}")
        if idx == selected:
            row = C.pink(row)
        elif is_playing:
            row = C.mint(row)
        rows.append(row)
    if not stations:
        if view == "favorites":
            rows.append("  Žiadne obľúbené. Stlač f na stanici a pribudne sem.")
        elif view == "recent":
            rows.append("  Zatiaľ nič nehralo. Enter spustí stanicu zo zoznamu.")
        elif query:
            rows.append(f"  Pre /{query} som nič nenašlo. Esc hľadanie zruší.")
        else:
            rows.append("  Žiadne stanice. Skontroluj stations.txt.")
    while len(rows) < visible_rows:
        rows.append("")
    lines += rows[:visible_rows]
    lines.append("")
    if playing is not None:
        eq = equalizer(tick, playing.name, paused, cells=13)
        state = "pauza" if paused else "hrá"
        if player_kind == "mpv":
            right = f"hlasitosť {bar(volume, 100, 10)} {volume} %"
        elif player_kind:
            right = f"prehrávač {player_kind}, bez IPC"
        else:
            right = ""
        body = f"{state}: {playing.name}   {eq}   {right}"
        lines += _box("teraz hrá", [body])
    else:
        lines += _box("teraz hrá", ["nič nehrá, Enter spustí vybranú stanicu"])
    lines.append(C.pink(clip(prompt, 80)) if prompt else C.dim(clip(message, 80)))
    lines.append(C.dim("j/k alebo ↑↓ pohyb   Enter hrať   medzera pauza   f obľúbená   / hľadať"))
    lines.append(C.dim("+/- hlasitosť   n/p obľúbené   s časovač spánku   Tab pohľad   q koniec"))
    return footer25(lines)


def render_playing(station, paused=False, volume=70, metadata=None,
                   player_kind="mpv", sleep_remaining=None, recording=None,
                   message="", prompt=None, is_favorite=False, tick=0,
                   today=None):
    metadata = metadata or {}
    lines = header(None, "prehrávanie", None, today)
    lines.append("")
    name = station.name + ("  ★" if is_favorite else "")
    lines.append(C.bold(C.pink(pad("", (80 - width(name)) // 2) + name)))
    detail = "   ".join(x for x in [station.genre,
                                    metadata.get("bitrate") or station.bitrate]
                        if x)
    lines.append(C.dim(pad("", max(0, (80 - width(detail)) // 2)) + detail))
    lines.append("")
    for row_tick in (tick, tick + 2):
        eq = equalizer(row_tick, station.name, paused, cells=21)
        lines.append(C.mint(pad("", max(0, (80 - width(eq)) // 2)) + eq))
    lines.append("")
    now = metadata.get("icy") or metadata.get("title") or "živé vysielanie"
    lines.append("        teraz:    " + clip(now, 58))
    if metadata.get("title") and metadata.get("icy") \
            and metadata["title"] != metadata["icy"]:
        lines.append("        program:  " + clip(metadata["title"], 58))
    else:
        lines.append("        program:  " + clip(station.genre or "-", 58))
    lines.append(C.dim("        stream:   " + clip(station.url, 58)))
    lines.append("")
    if player_kind == "mpv":
        lines.append(f"        hlasitosť  {bar(volume, 100, 20)}  {volume} %")
        if metadata.get("paused_for_cache"):
            buffer_text = "načítava sa, stream čaká na dáta"
        elif metadata.get("cache_seconds") is not None:
            buffer_text = f"{metadata['cache_seconds']:.0f} s v zásobe"
        else:
            buffer_text = "mpv ho zatiaľ nehlási"
        lines.append(f"        buffer     {buffer_text}")
    else:
        lines.append(f"        prehrávač  {player_kind} bez IPC, hlasitosť "
                     "a metadáta fmK.o nepozná")
        lines.append("        pauza      cez SIGSTOP, dlhá pauza môže stream rozbiť")
    lines.append(f"        časovač    {_sleep_text(sleep_remaining)}"
                 f"        nahrávanie: {recording or 'vypnuté'}")
    lines.append("")
    state = "‖ pauza" if paused else "▶ hrá"
    lines += _box("prehrávač", [f"{state}   {station.name}        medzera pauza    "
                       "n ďalšia obľúbená    f obľúbená"])
    lines.append(C.pink(clip(prompt, 80)) if prompt else C.dim(clip(message, 80)))
    lines.append(C.dim("medzera pauza   +/- hlasitosť   n/p ďalšia a predchádzajúca   Esc zoznam"))
    lines.append(C.dim("s časovač spánku   r nahrať do súboru   i informácie   q koniec"))
    return footer25(lines)


def render_help(today=None):
    lines = header(None, "pomoc", None, today)
    pairs = [
        ("j/k, ↑↓", "pohyb v zozname"),
        ("Enter", "hrať vybranú stanicu"),
        ("medzera", "pauza a pokračovanie"),
        ("Tab, ←→", "pohľad Stanice, Obľúbené, Nedávne"),
        ("/", "hľadať, aj bez diakritiky, Esc zruší"),
        ("f", "obľúbená stanica zapnúť a vypnúť"),
        ("n / p", "ďalšia a predchádzajúca obľúbená"),
        ("+ / -", "hlasitosť, len cez mpv IPC"),
        ("s", "časovač spánku v minútach, 0 vypne"),
        ("r", "nahrávanie streamu, len mpv, predvolene vypnuté"),
        ("i", "informácie o stanici a prehrávači"),
        ("x", "zastaviť prehrávanie"),
        ("Esc", "späť na zoznam, zrušiť hľadanie"),
        ("q", "koniec, prehrávanie sa zastaví"),
    ]
    for key, text in pairs:
        lines.append(f"    {pad(key, 14)} {text}")
    lines.append("")
    lines.append(C.dim("    Stanice: ~/.config/fmko/stations.txt"))
    lines.append(C.dim("    Formát: Názov | žáner | bitrate | URL, starý Názov | URL tiež platí."))
    lines.append(C.dim("    Bez mpv hrá mpg123 bez IPC: bez hlasitosti, metadát a nahrávania."))
    lines.append(C.dim("    Ekvalizér je ozdoba, nie meranie zvuku."))
    lines.append("")
    lines.append(C.dim("Esc späť   ? pomoc   q koniec"))
    return footer25(lines)


def render_info(station, is_favorite=False, player_kind="", cfg=None,
                today=None):
    cfg = cfg or config_dir()
    lines = header(None, "informácie o stanici", None, today)
    rows = [
        ("Názov", station.name + ("  ★ obľúbená" if is_favorite else "")),
        ("Žáner", station.genre or "-"),
        ("Stream", station.bitrate or "bitrate stanica nehlási"),
        ("URL", station.url),
        ("Prehrávač", player_kind or "zatiaľ nič nehrá"),
        ("Stanice", str(cfg / "stations.txt") + "  (bez súboru predvolené)"),
        ("Obľúbené", str(cfg / "favorites.txt")),
        ("Nedávne", str(cfg / "recent.txt")),
        ("Nahrávky", str(Path(os.environ.get(
            "FMKO_RECORD_DIR", Path.home() / "Music" / "fmko")))),
    ]
    lines.append("┌" + "─" * 78 + "┐")
    for label, value in rows:
        lines.append("│  " + pad(label, 12) + pad(clip(str(value), 62), 62) + "│")
    lines.append("│" + " " * 78 + "│")
    notes = [
        "Vlastný stations.txt nahrádza predvolený zoznam celý.",
        "Formát: Názov | žáner | bitrate | URL, starý Názov | URL tiež platí.",
        "mpv cez IPC vie pauzu, hlasitosť, metadáta a nahrávanie.",
        "mpg123 bez IPC nevie hlasitosť, metadáta ani nahrávanie.",
        "Nahrávanie je predvolene vypnuté, zapína ho r pri hraní.",
    ]
    for note in notes:
        lines.append("│  " + pad(C.dim(note), 76) + "│")
    lines.append("└" + "─" * 78 + "┘")
    lines.append("")
    lines.append(C.dim("Esc späť   Enter hrať   f obľúbená   q koniec"))
    return footer25(lines)


def show(lines):
    out = []
    for line in lines[:25]:
        plain = pad(clip_plain(line), 80)
        out.append(C.bg(plain) if C.on else plain)
    sys.stdout.write("\n".join(out) + "\n")


# ---------- aplikácia ----------
class App:
    def __init__(self, stations=None, cfg=None, player_cmd=None):
        self.cfg = cfg or config_dir()
        self.stations = stations if stations is not None else load_stations(self.cfg)
        self.favorites = load_favorites(self.cfg)
        self.recent = load_recent(self.cfg)
        self.player_cmd = player_cmd
        self.view = "stations"
        self.screen = "list"          # list, playing, help, info
        self.prev_screen = "list"
        self.selected = 0
        self.query = ""
        self.mode = None              # None, search, sleep
        self.input_text = ""
        self.message = ""
        self.player = None
        self.current = None
        self.volume = 70
        self.sleep_deadline = None
        self.tick = 0
        self.info_station = None

    # --- zoznamy ---
    def view_stations(self, view=None):
        view = view or self.view
        if view == "favorites":
            base = stations_by_names(self.stations, self.favorites)
        elif view == "recent":
            base = stations_by_names(self.stations, self.recent)
        else:
            base = list(self.stations)
        return search_stations(base, self.query)

    def counts(self):
        return {key: len(self.view_stations(key)) for key, _ in VIEWS}

    def selected_station(self):
        visible = self.view_stations()
        if not visible:
            return None
        self.selected = max(0, min(self.selected, len(visible) - 1))
        return visible[self.selected]

    def is_favorite(self, station):
        return station is not None and \
            station.key in {fold(f) for f in self.favorites}

    def sleep_remaining(self):
        if self.sleep_deadline is None:
            return None
        return max(0.0, self.sleep_deadline - time.monotonic())

    # --- prehrávanie ---
    def play_station(self, station):
        if station is None:
            self.message = "žiadna stanica na prehrávanie"
            return False
        self.stop_player()
        try:
            cmd = shlex.split(self.player_cmd) if self.player_cmd else None
            self.player = Player(station, volume=self.volume, cmd=cmd).start()
        except RuntimeError as e:
            self.player = None
            self.current = None
            self.message = str(e)
            self.screen = "list"
            return False
        self.current = station
        self.screen = "playing"
        self.recent = add_recent(station.name, self.cfg)
        if self.player.has_ipc:
            self.player.poll_metadata()
            self.message = f"hrá {station.name} cez mpv"
        else:
            self.message = (f"hrá {station.name} cez {self.player.kind} bez IPC, "
                            "hlasitosť a metadáta nepoznám")
        return True

    def stop_player(self):
        if self.player is not None:
            self.player.stop()
            self.player = None
        self.current = None
        self.sleep_deadline = None

    def toggle_pause(self):
        if self.player is None or not self.player.alive():
            station = self.selected_station() if self.screen == "list" else self.current
            return self.play_station(station)
        paused = self.player.pause_toggle()
        self.message = "pauza" if paused else "hrá ďalej"
        if paused and not self.player.has_ipc:
            self.message = "pauza cez SIGSTOP, dlhá pauza môže stream rozbiť"
        return True

    def change_volume(self, delta):
        if self.player is None:
            self.volume = max(0, min(100, self.volume + delta))
            self.message = f"hlasitosť pri štarte {self.volume} %"
            return
        target = max(0, min(100, self.player.volume + delta))
        if self.player.set_volume(target):
            self.volume = self.player.volume
            self.message = f"hlasitosť {self.volume} %"
        else:
            self.message = (f"{self.player.kind} nemá IPC, hlasitosť "
                            "fmK.o nevie zmeniť")

    def next_favorite(self, step=1):
        favorites = stations_by_names(self.stations, self.favorites)
        if not favorites:
            self.message = "žiadne obľúbené, stlač f na stanici"
            return False
        keys = [st.key for st in favorites]
        if self.current is not None and self.current.key in keys:
            idx = (keys.index(self.current.key) + step) % len(favorites)
        else:
            idx = 0 if step > 0 else len(favorites) - 1
        return self.play_station(favorites[idx])

    def toggle_favorite(self, station):
        if station is None:
            return
        now = toggle_favorite(station.name, self.cfg)
        self.favorites = load_favorites(self.cfg)
        self.message = (f"{station.name} je v obľúbených" if now
                        else f"{station.name} už nie je v obľúbených")

    def set_sleep(self, minutes):
        if minutes <= 0:
            self.sleep_deadline = None
            self.message = "časovač spánku vypnutý"
        else:
            self.sleep_deadline = time.monotonic() + minutes * 60
            self.message = f"časovač spánku o {minutes} min zastaví prehrávanie"

    def check_timers(self):
        """Časovač spánku a mŕtvy prehrávač. Volá sa v hlavnej slučke."""
        if self.sleep_deadline is not None \
                and time.monotonic() >= self.sleep_deadline:
            self.stop_player()
            self.screen = "list"
            self.message = "časovač spánku zastavil prehrávanie"
            return
        if self.player is not None and not self.player.alive():
            code = self.player.proc.returncode if self.player.proc else "?"
            tail = self.player.log_tail()
            name = self.current.name if self.current else "stanica"
            self.player = None
            self.current = None
            self.sleep_deadline = None
            if self.screen == "playing":
                self.screen = "list"
            self.message = (f"prehrávač skončil (kód {code}), {name} nehrá"
                            + (f": {tail}" if tail else
                               ", stream je možno nedostupný"))

    # --- vstup ---
    def prompt_line(self):
        if self.mode == "search":
            return f"/{self.input_text}▌   Enter hotovo, Esc zrušiť"
        if self.mode == "sleep":
            return (f"časovač spánku, minúty (0 vypne): {self.input_text}▌"
                    "   Enter nastaviť, Esc zrušiť")
        return None

    def handle_key(self, key):
        """Vráti False, keď má aplikácia skončiť."""
        if key in ("\x03",):
            return False
        if self.mode == "search":
            if key in ("\r", "\n"):
                self.mode = None
                self.message = (f"hľadám /{self.query}" if self.query
                                else "hľadanie prázdne")
            elif key == "esc":
                self.mode = None
                self.query = ""
                self.selected = 0
                self.message = "hľadanie zrušené"
            elif key in ("\x7f", "\x08", "backspace"):
                self.input_text = self.input_text[:-1]
                self.query = self.input_text
                self.selected = 0
            elif len(key) == 1 and key >= " ":
                self.input_text += key
                self.query = self.input_text
                self.selected = 0
            return True
        if self.mode == "sleep":
            if key in ("\r", "\n"):
                self.mode = None
                try:
                    self.set_sleep(int(self.input_text or "0"))
                except ValueError:
                    self.message = "minúty musia byť celé číslo, časovač sa nezmenil"
            elif key == "esc":
                self.mode = None
                self.message = "časovač sa nezmenil"
            elif key in ("\x7f", "\x08", "backspace"):
                self.input_text = self.input_text[:-1]
            elif len(key) == 1 and key.isdigit() and len(self.input_text) < 4:
                self.input_text += key
            return True

        if key == "q":
            return False
        if key == "?":
            if self.screen != "help":
                self.prev_screen = self.screen
                self.screen = "help"
            return True
        if key == "/":
            self.screen = "list"
            self.mode = "search"
            self.input_text = self.query
            return True
        if key == "esc":
            if self.screen in ("help", "info", "playing"):
                self.screen = self.prev_screen if self.screen != "playing" else "list"
            elif self.query:
                self.query = ""
                self.selected = 0
                self.message = "hľadanie zrušené"
            return True
        if key in ("\t", "right", "left", "shift-tab"):
            step = -1 if key in ("left", "shift-tab") else 1
            keys = [k for k, _ in VIEWS]
            self.view = keys[(keys.index(self.view) + step) % len(keys)]
            self.screen = "list"
            self.selected = 0
            return True
        if key == " ":
            self.toggle_pause()
            return True
        if key in ("+", "="):
            self.change_volume(5)
            return True
        if key in ("-", "_"):
            self.change_volume(-5)
            return True
        if key == "n":
            self.next_favorite(1)
            return True
        if key == "p":
            self.next_favorite(-1)
            return True
        if key == "s":
            if self.player is None:
                self.message = "časovač má zmysel len keď niečo hrá"
            else:
                self.mode = "sleep"
                self.input_text = ""
            return True
        if key == "r":
            if self.player is None:
                self.message = "nahrávanie má zmysel len keď niečo hrá"
            else:
                result = self.player.record_toggle()
                if result is False:
                    self.message = (f"{self.player.kind} nemá IPC, nahrávanie "
                                    "vie len mpv cez stream-record")
                elif result is None:
                    self.message = "nahrávanie zastavené"
                else:
                    self.message = f"nahrávam do {result}"
            return True
        if key == "x":
            if self.player is not None:
                self.stop_player()
                self.screen = "list"
                self.message = "prehrávanie zastavené"
            return True
        if key == "f":
            station = self.current if self.screen in ("playing", "info") \
                and self.current is not None else self.selected_station()
            self.toggle_favorite(station)
            return True
        if key == "i":
            station = self.current if self.screen == "playing" \
                and self.current is not None else self.selected_station()
            if station is not None:
                self.info_station = station
                self.prev_screen = self.screen
                self.screen = "info"
            return True
        if self.screen == "list":
            visible = self.view_stations()
            if key in ("down", "j"):
                self.selected = min(self.selected + 1, max(0, len(visible) - 1))
            elif key in ("up", "k"):
                self.selected = max(0, self.selected - 1)
            elif key == "pgdn":
                self.selected = min(self.selected + 10, max(0, len(visible) - 1))
            elif key == "pgup":
                self.selected = max(0, self.selected - 10)
            elif key == "g":
                self.selected = 0
            elif key == "G":
                self.selected = max(0, len(visible) - 1)
            elif key in ("\r", "\n"):
                self.play_station(self.selected_station())
        elif self.screen == "info" and key in ("\r", "\n"):
            self.play_station(getattr(self, "info_station", None))
        return True

    def render(self):
        prompt = self.prompt_line()
        if self.screen == "help":
            return render_help()
        if self.screen == "info":
            station = getattr(self, "info_station", None) or self.selected_station()
            if station is not None:
                return render_info(
                    station, self.is_favorite(station),
                    self.player.kind if self.player else "", self.cfg)
            self.screen = "list"
        if self.screen == "playing" and self.current is not None \
                and self.player is not None:
            recording = (str(self.player.recording_path)
                         if self.player.recording_path else None)
            return render_playing(
                self.current, paused=self.player.paused,
                volume=self.player.volume, metadata=self.player.metadata,
                player_kind=self.player.kind,
                sleep_remaining=self.sleep_remaining(),
                recording=recording, message=self.message, prompt=prompt,
                is_favorite=self.is_favorite(self.current), tick=self.tick)
        return render_list(
            self.view_stations(), view=self.view, selected=self.selected,
            favorites=self.favorites, playing=self.current,
            paused=self.player.paused if self.player else False,
            volume=self.player.volume if self.player else self.volume,
            query=self.query, message=self.message, prompt=prompt,
            player_kind=self.player.kind if self.player else "",
            sleep_remaining=self.sleep_remaining(), tick=self.tick,
            counts=self.counts())


class KeyReader:
    """Číta klávesy z raw terminálu, aj šípky a slovenské písmená."""

    def __init__(self, fd=0):
        self.fd = fd
        self.queue = deque()

    def read(self, timeout=0.25):
        if self.queue:
            return self.queue.popleft()
        import select
        if not select.select([self.fd], [], [], timeout)[0]:
            return None
        data = os.read(self.fd, 64)
        if not data:
            return "q"
        if data in (b"\x1b", b"\x1b[") and \
                select.select([self.fd], [], [], 0.05)[0]:
            data += os.read(self.fd, 64)
        text = data.decode("utf-8", "replace")
        i = 0
        while i < len(text):
            if text[i] == "\x1b":
                seq = text[i:i + 3]
                mapping = {"\x1b[A": "up", "\x1b[B": "down", "\x1b[C": "right",
                           "\x1b[D": "left", "\x1b[Z": "shift-tab",
                           "\x1b[H": "g", "\x1b[F": "G"}
                if seq in mapping:
                    self.queue.append(mapping[seq])
                    i += 3
                elif text[i:i + 4] in ("\x1b[5~", "\x1b[6~"):
                    self.queue.append("pgup" if text[i + 2] == "5" else "pgdn")
                    i += 4
                else:
                    self.queue.append("esc")
                    i += 1
            else:
                self.queue.append(text[i])
                i += 1
        return self.queue.popleft() if self.queue else None


def interactive(app):
    import termios, tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    reader = KeyReader(fd)
    poll_counter = 0
    try:
        tty.setraw(fd)
        sys.stdout.write("\033[?1049h\033[?25l")
        while True:
            app.check_timers()
            frame = []
            for line in app.render():
                plain = pad(clip_plain(line), 80)
                frame.append(C.bg(plain) if C.on else plain)
            sys.stdout.write("\033[H" + "\r\n".join(frame))
            sys.stdout.flush()
            key = reader.read(timeout=0.25)
            if key is None:
                app.tick += 1
                poll_counter += 1
                if poll_counter >= 8:      # metadáta asi každé 2 sekundy
                    poll_counter = 0
                    if app.player is not None and app.player.has_ipc:
                        app.player.poll_metadata()
                continue
            if not app.handle_key(key):
                break
    except KeyboardInterrupt:
        pass
    finally:
        app.stop_player()
        sys.stdout.write("\033[?25h\033[?1049l")
        sys.stdout.flush()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    return 0


# ---------- ukážka a príkazový riadok ----------
def demo_screens():
    """Obrazovky bez siete a bez prehrávania, len predvolené stanice."""
    stations = default_stations()
    favorites = [st.name for st in stations[:4]]
    recent = [stations[1].name, stations[0].name, stations[10].name]
    playing = stations[1]
    counts = {"stations": len(stations), "favorites": len(favorites),
              "recent": len(recent)}
    fav_stations = stations_by_names(stations, favorites)
    recent_stations = stations_by_names(stations, recent)
    return [
        ("stanice", render_list(
            stations, "stations", selected=1, favorites=favorites,
            playing=playing, volume=70, player_kind="mpv", tick=3,
            counts=counts, message="ukážka bez siete a bez prehrávania")),
        ("obľúbené", render_list(
            fav_stations, "favorites", selected=1, favorites=favorites,
            playing=playing, volume=70, player_kind="mpv", tick=3,
            counts=counts)),
        ("nedávne", render_list(
            recent_stations, "recent", selected=0, favorites=favorites,
            playing=playing, volume=70, player_kind="mpv", tick=3,
            counts=counts)),
        ("prehrávanie", render_playing(
            playing, volume=70, tick=3, is_favorite=True,
            metadata={"icy": "ukážka metadát zo streamu",
                      "title": "živé vysielanie", "bitrate": "128 kb/s",
                      "cache_seconds": 12.0},
            message="ukážka bez siete a bez prehrávania")),
        ("pomoc", render_help()),
    ]


def format_station_line(index, station, favorites=()):
    star = "★" if station.key in {fold(f) for f in favorites} else " "
    return (f"{index:3d}. {star} {pad(clip(station.name, 30), 30)} "
            f"{pad(clip(station.genre or '-', 24), 24)} "
            f"{pad(station.bitrate or '-', 9)} {station.url}")


def play_foreground(station, cfg):
    """--play mimo interaktívneho terminálu: hrá a čaká na koniec."""
    try:
        player = Player(station).start()
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    add_recent(station.name, cfg)
    note = "cez mpv IPC" if player.has_ipc else \
        f"cez {player.kind} bez IPC, hlasitosť a metadáta nepoznám"
    print(f"Hrá: {station.name} {note}. Ctrl+C koniec.")
    try:
        while player.alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nKoniec.")
        player.stop()
        return 0
    code = player.proc.returncode if player.proc else 0
    if code:
        tail = player.log_tail()
        print(f"prehrávač skončil s kódom {code}"
              + (f": {tail}" if tail else ""), file=sys.stderr)
        return 1
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="fmko", description="fmK.o, internetové rádio pre pinK.vin")
    p.add_argument("--list", action="store_true",
                   help="vypíše stanice s číslami a skončí")
    p.add_argument("--search", metavar="TEXT",
                   help="vypíše stanice, ktoré sedia na TEXT, aj bez diakritiky")
    p.add_argument("--play", metavar="NÁZOV_ALEBO_ČÍSLO",
                   help="hrá stanicu podľa čísla z --list alebo názvu")
    p.add_argument("--demo", action="store_true",
                   help="vypíše obrazovky bez siete a bez prehrávania")
    p.add_argument("--no-color", action="store_true", help="bez farieb")
    p.add_argument("--version", action="store_true", help="verzia a koniec")
    a = p.parse_args(argv)
    if a.version:
        print(f"fmK.o {VERSION}")
        return 0
    C.on = not a.no_color and "NO_COLOR" not in os.environ and sys.stdout.isatty()
    if a.demo:
        for title, lines in demo_screens():
            print(f"--- fmK.o ukážka: {title} ---")
            show(lines)
            print()
        return 0
    cfg = config_dir()
    stations = load_stations(cfg)
    favorites = load_favorites(cfg)
    if a.search is not None:
        matches = [(i + 1, st) for i, st in enumerate(stations)
                   if st in search_stations(stations, a.search)]
        if not matches:
            print(f"pre /{a.search} som nič nenašlo")
            return 1
        for index, station in matches:
            print(format_station_line(index, station, favorites))
        return 0
    if a.list:
        for index, station in enumerate(stations, 1):
            print(format_station_line(index, station, favorites))
        return 0
    if a.play:
        station, candidates = resolve_station(stations, a.play)
        if station is None:
            if candidates:
                print(f"názov {a.play} nie je jednoznačný, sedia:")
                for cand in candidates:
                    print("  " + cand.name)
            else:
                print(f"stanicu {a.play} som nenašlo, pozri fmko --list",
                      file=sys.stderr)
            return 2
        if sys.stdin.isatty() and sys.stdout.isatty():
            app = App(stations, cfg)
            app.play_station(station)
            return interactive(app)
        return play_foreground(station, cfg)
    if sys.stdin.isatty() and sys.stdout.isatty():
        return interactive(App(stations, cfg))
    app = App(stations, cfg)
    show(app.render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
