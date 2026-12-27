#!/usr/bin/env python3
# Testy fmK.o. Bežia bez zvuku a bez siete: prehrávač je falošný
# skript cez FMKO_PLAYER_CMD a mpv IPC napodobňuje lokálny socket.
import contextlib, io, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import fmko

FAKE_PLAYER = """\
import sys, time
with open(sys.argv[1], "w", encoding="utf-8") as f:
    f.write("\\n".join(sys.argv[2:]))
time.sleep(30)
"""

FAKE_QUICK = "import sys\nsys.exit(0)\n"

FAKE_MPV = """\
import json, socket, sys
path = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--input-ipc-server=")][0]
state = {"pause": False, "volume": 70, "stream-record": ""}
props = {
    "media-title": "Program zo streamu",
    "metadata": {"icy-title": "Skladba", "artist": "Interpret"},
    "audio-bitrate": 128000,
    "paused-for-cache": False,
    "demuxer-cache-duration": 9.5,
}
server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(path)
server.listen(5)
running = True
while running:
    conn, _ = server.accept()
    f = conn.makefile("r", encoding="utf-8")
    for line in f:
        msg = json.loads(line)
        cmd = msg["command"]
        data = None
        if cmd[0] == "get_property":
            data = state.get(cmd[1], props.get(cmd[1]))
        elif cmd[0] == "set_property":
            state[cmd[1]] = cmd[2]
            if cmd[1] == "stream-record" and cmd[2]:
                open(cmd[2], "wb").close()
        elif cmd[0] == "cycle" and cmd[1] == "pause":
            state["pause"] = not state["pause"]
        elif cmd[0] == "quit":
            running = False
        conn.sendall((json.dumps({"error": "success", "data": data,
                                  "request_id": msg.get("request_id")})
                      + "\\n").encode("utf-8"))
    conn.close()
"""


class FmkoTestCase(unittest.TestCase):
    def setUp(self):
        fmko.C.on = False
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "config"
        self.cfg.mkdir()
        self._env = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        self.tmp.cleanup()

    def write_script(self, name, text):
        path = Path(self.tmp.name) / name
        path.write_text(text, encoding="utf-8")
        return path

    def fake_cmd(self):
        script = self.write_script("fake_player.py", FAKE_PLAYER)
        argv_file = Path(self.tmp.name) / "argv.txt"
        return f"{sys.executable} {script} {argv_file}", argv_file


class TestParser(FmkoTestCase):
    def test_new_format(self):
        stations = fmko.parse_stations(
            "Rádio Devín | kultúra a klasika | 128 kb/s | https://example.sk/devin.mp3\n")
        self.assertEqual(len(stations), 1)
        st = stations[0]
        self.assertEqual((st.name, st.genre, st.bitrate),
                         ("Rádio Devín", "kultúra a klasika", "128 kb/s"))

    def test_old_format(self):
        stations = fmko.parse_stations(
            "# komentár\n\nRádio_FM | https://example.sk/fm.mp3\n")
        self.assertEqual(len(stations), 1)
        self.assertEqual(stations[0].genre, "")
        self.assertEqual(stations[0].bitrate, "")

    def test_three_fields_and_bitrate_norm(self):
        stations = fmko.parse_stations(
            "A | pop | https://example.sk/a.mp3\n"
            "B | 192 | https://example.sk/b.mp3\n"
            "C | rock | 256kbps | https://example.sk/c.mp3\n")
        self.assertEqual(stations[0].genre, "pop")
        self.assertEqual(stations[1].bitrate, "192 kb/s")
        self.assertEqual(stations[2].bitrate, "256 kb/s")

    def test_invalid_and_duplicates_skipped(self):
        stations = fmko.parse_stations(
            "bez url\n"
            "X | nie-url\n"
            "Rádio_FM | https://example.sk/fm.mp3\n"
            "radio_fm | https://example.sk/ine.mp3\n")
        self.assertEqual(len(stations), 1)

    def test_defaults_from_radios(self):
        stations = fmko.default_stations()
        self.assertEqual(len(stations), 18)
        self.assertEqual(stations[0].name, "Rádio Slovensko")
        self.assertEqual(stations[1].url,
                         "https://icecast.stv.livebox.sk/fm_128.mp3")
        self.assertEqual(stations[-1].name, "Rádio Košice")

    def test_config_replaces_defaults_and_empty_falls_back(self):
        (self.cfg / "stations.txt").write_text(
            "Moje rádio | https://example.sk/moje.mp3\n", encoding="utf-8")
        self.assertEqual([s.name for s in fmko.load_stations(self.cfg)],
                         ["Moje rádio"])
        (self.cfg / "stations.txt").write_text("# nič\n", encoding="utf-8")
        self.assertEqual(len(fmko.load_stations(self.cfg)), 18)
        self.assertEqual(len(fmko.load_stations(Path(self.tmp.name) / "nie")), 18)


class TestFavoritesRecentSearch(FmkoTestCase):
    def test_favorite_toggle_persistence(self):
        self.assertTrue(fmko.toggle_favorite("Rádio_FM", self.cfg))
        self.assertEqual(fmko.load_favorites(self.cfg), ["Rádio_FM"])
        self.assertTrue((self.cfg / "favorites.txt").exists())
        self.assertFalse(fmko.toggle_favorite("radio_fm", self.cfg))
        self.assertEqual(fmko.load_favorites(self.cfg), [])

    def test_recent_order_dedup_limit(self):
        fmko.add_recent("A", self.cfg)
        fmko.add_recent("B", self.cfg)
        recent = fmko.add_recent("A", self.cfg)
        self.assertEqual(recent, ["A", "B"])
        for i in range(30):
            recent = fmko.add_recent(f"S{i}", self.cfg)
        self.assertEqual(len(recent), fmko.RECENT_LIMIT)
        self.assertEqual(recent[0], "S29")
        self.assertEqual(fmko.load_recent(self.cfg), recent)

    def test_search_without_diacritics(self):
        stations = fmko.default_stations()
        self.assertEqual([s.name for s in fmko.search_stations(stations, "devin")],
                         ["Rádio Devín"])
        self.assertEqual([s.name for s in fmko.search_stations(stations, "KOSICE")],
                         ["Rádio Košice"])
        self.assertIn("Rádio Devín",
                      [s.name for s in fmko.search_stations(stations, "klasika")])
        self.assertEqual(len(fmko.search_stations(stations, "")), 18)

    def test_resolve_station(self):
        stations = fmko.default_stations()
        self.assertEqual(fmko.resolve_station(stations, "2")[0].name, "Rádio_FM")
        self.assertEqual(fmko.resolve_station(stations, "radio devin")[0].name,
                         "Rádio Devín")
        self.assertEqual(fmko.resolve_station(stations, "expres")[0].name,
                         "Rádio Expres")
        station, candidates = fmko.resolve_station(stations, "regina")
        self.assertIsNone(station)
        self.assertEqual(len(candidates), 3)
        self.assertIsNone(fmko.resolve_station(stations, "99")[0])


class TestRender(FmkoTestCase):
    def assert_screen(self, lines):
        self.assertEqual(len(lines), 25)
        for line in lines:
            self.assertLessEqual(fmko.width(line), 80, repr(line))

    def test_demo_screens_80x25(self):
        screens = fmko.demo_screens()
        self.assertEqual([t for t, _ in screens],
                         ["stanice", "obľúbené", "nedávne", "prehrávanie", "pomoc"])
        for _, lines in screens:
            self.assert_screen(lines)
        text = "\n".join(screens[0][1])
        self.assertIn("Rádio_FM", text)
        self.assertIn("★", text)
        playing = "\n".join(screens[3][1])
        self.assertTrue(any(ch in playing for ch in "▁▃▅▇█"))
        self.assertIn("hlasitosť", playing)

    def test_other_screens_80x25(self):
        station = fmko.default_stations()[1]
        self.assert_screen(fmko.render_info(station, True, "mpv", self.cfg))
        self.assert_screen(fmko.render_help())
        self.assert_screen(fmko.render_list([], view="favorites"))
        self.assert_screen(fmko.render_list([], view="recent"))
        self.assert_screen(fmko.render_list([], query="xyz"))
        self.assert_screen(fmko.render_playing(
            station, paused=True, player_kind="mpg123",
            recording=None, sleep_remaining=754))
        mpg = "\n".join(fmko.render_playing(station, player_kind="mpg123"))
        self.assertIn("bez IPC", mpg)


class TestFakePlayer(FmkoTestCase):
    def test_start_pause_stop(self):
        cmd, argv_file = self.fake_cmd()
        os.environ["FMKO_PLAYER_CMD"] = cmd
        station = fmko.default_stations()[1]
        player = fmko.Player(station).start()
        try:
            self.assertEqual(player.kind, "custom")
            self.assertTrue(player.alive())
            for _ in range(50):
                if argv_file.exists() and argv_file.read_text():
                    break
                time.sleep(0.05)
            self.assertIn(station.url, argv_file.read_text(encoding="utf-8"))
            self.assertFalse(player.set_volume(10))
            self.assertFalse(player.record_toggle())
            self.assertTrue(player.pause_toggle())
            self.assertTrue(player.paused)
            proc_stat = Path(f"/proc/{player.proc.pid}/stat")
            if proc_stat.exists():
                state = ""
                for _ in range(50):
                    state = proc_stat.read_text().split()[2]
                    if state == "T":
                        break
                    time.sleep(0.02)
                self.assertEqual(state, "T")
            self.assertFalse(player.pause_toggle())
        finally:
            player.stop()
        self.assertFalse(player.alive())

    def test_fake_mpv_ipc(self):
        script = self.write_script("fake_mpv.py", FAKE_MPV)
        station = fmko.default_stations()[1]
        record_dir = Path(self.tmp.name) / "nahravky"
        player = fmko.Player(station, cmd=[sys.executable, str(script)],
                             kind="mpv", record_dir=record_dir).start()
        try:
            self.assertTrue(player.has_ipc)
            meta = player.poll_metadata()
            self.assertEqual(meta["title"], "Program zo streamu")
            self.assertEqual(meta["icy"], "Interpret, Skladba")
            self.assertEqual(meta["bitrate"], "128 kb/s")
            self.assertTrue(player.pause_toggle())
            self.assertFalse(player.pause_toggle())
            self.assertTrue(player.set_volume(55))
            self.assertEqual(player.volume, 55)
            path = player.record_toggle()
            self.assertTrue(path)
            self.assertTrue(Path(path).exists())
            self.assertIsNone(player.record_toggle())
            self.assertIsNone(player.recording_path)
        finally:
            player.stop()
        self.assertFalse(player.alive())


class TestApp(FmkoTestCase):
    def test_keys_with_fake_player(self):
        cmd, _ = self.fake_cmd()
        stations = fmko.default_stations()[:4]
        app = fmko.App(stations, self.cfg, player_cmd=cmd)
        try:
            self.assertTrue(app.handle_key("f"))
            self.assertEqual(fmko.load_favorites(self.cfg), ["Rádio Slovensko"])
            app.handle_key("\t")
            self.assertEqual(app.view, "favorites")
            self.assertEqual(len(app.view_stations()), 1)
            app.handle_key("\t")
            app.handle_key("\t")
            self.assertEqual(app.view, "stations")
            app.handle_key("/")
            for ch in "devin":
                app.handle_key(ch)
            self.assertEqual([s.name for s in app.view_stations()],
                             ["Rádio Devín"])
            app.handle_key("\r")
            app.handle_key("esc")
            self.assertEqual(app.query, "")
            app.handle_key("j")
            self.assertEqual(app.selected_station().name, "Rádio_FM")
            app.handle_key("\r")
            self.assertEqual(app.screen, "playing")
            self.assertEqual(app.current.name, "Rádio_FM")
            self.assertEqual(fmko.load_recent(self.cfg)[0], "Rádio_FM")
            app.handle_key(" ")
            self.assertTrue(app.player.paused)
            app.handle_key(" ")
            self.assertFalse(app.player.paused)
            app.handle_key("+")
            self.assertIn("nemá IPC", app.message)
            app.handle_key("n")
            self.assertEqual(app.current.name, "Rádio Slovensko")
            app.handle_key("s")
            app.handle_key("3")
            app.handle_key("\r")
            self.assertIsNotNone(app.sleep_deadline)
            app.sleep_deadline = time.monotonic() - 1
            app.check_timers()
            self.assertIsNone(app.player)
            self.assertIn("časovač", app.message)
            app.handle_key("?")
            self.assertEqual(app.screen, "help")
            app.handle_key("esc")
            self.assertEqual(app.screen, "list")
            self.assertFalse(app.handle_key("q"))
        finally:
            app.stop_player()

    def test_render_from_app(self):
        app = fmko.App(fmko.default_stations(), self.cfg)
        lines = app.render()
        self.assertEqual(len(lines), 25)
        self.assertTrue(all(fmko.width(line) <= 80 for line in lines))


class TestCli(FmkoTestCase):
    def run_main(self, args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fmko.main(args)
        return code, out.getvalue()

    def test_version_list_search_demo(self):
        os.environ["FMKO_CONFIG"] = str(self.cfg)
        code, out = self.run_main(["--version"])
        self.assertEqual((code, out.strip()), (0, "fmK.o 0.1.0"))
        code, out = self.run_main(["--list"])
        self.assertEqual(code, 0)
        self.assertIn("Rádio_FM", out)
        self.assertEqual(len(out.strip().splitlines()), 18)
        code, out = self.run_main(["--search", "devin"])
        self.assertEqual(code, 0)
        self.assertIn("Rádio Devín", out)
        code, out = self.run_main(["--search", "neexistuje123"])
        self.assertEqual(code, 1)
        code, out = self.run_main(["--demo"])
        self.assertEqual(code, 0)
        self.assertIn("ukážka: prehrávanie", out)
        self.assertIn("Rádio_FM", out)

    def test_play_with_quick_fake(self):
        os.environ["FMKO_CONFIG"] = str(self.cfg)
        script = self.write_script("quick.py", FAKE_QUICK)
        os.environ["FMKO_PLAYER_CMD"] = f"{sys.executable} {script}"
        code, out = self.run_main(["--play", "2"])
        self.assertEqual(code, 0)
        self.assertIn("Rádio_FM", out)
        self.assertEqual(fmko.load_recent(self.cfg), ["Rádio_FM"])
        code, _ = self.run_main(["--play", "regina"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
