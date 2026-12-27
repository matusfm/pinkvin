#!/usr/bin/env python3
import io, os, select, subprocess, sys, tempfile, time, unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import podkast

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
<channel>
<title>Testovací podcast</title>
<description>Popis &lt;b&gt;feed&lt;/b&gt;u</description>
<item>
<title>Druhá epizóda</title>
<guid isPermaLink="false">guid-2</guid>
<pubDate>Sat, 26 Dec 2026 06:00:00 +0100</pubDate>
<description>Novšia</description>
<enclosure url="https://example.com/2.mp3" type="audio/mpeg" length="12345"/>
<itunes:duration>1:02:03</itunes:duration>
</item>
<item>
<title>Prvá epizóda</title>
<guid isPermaLink="false">guid-1</guid>
<pubDate>Fri, 25 Dec 2026 06:00:00 +0100</pubDate>
<enclosure url="https://example.com/1.m4a" type="audio/mp4" length="999"/>
<itunes:duration>36:15</itunes:duration>
</item>
<item>
<title>Bez zvuku</title>
<guid>guid-x</guid>
<pubDate>Thu, 24 Dec 2026 06:00:00 +0100</pubDate>
</item>
</channel>
</rss>
"""

FAKE_PLAYER = """#!/usr/bin/env python3
import os, select, sys, time
media, pos, speed = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
duration = pos + 100
paused = False
log = os.environ.get("FAKE_PLAYER_LOG", "")
def note(text):
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(text + "\\n")
note(f"start {media} {pos} {speed}")
pending = ""
lines = []
while True:
    ready, _, _ = select.select([0], [], [], 0.05)
    if ready:
        pending += os.read(0, 4096).decode()
        while "\\n" in pending:
            one, pending = pending.split("\\n", 1)
            lines.append(one.strip())
    while lines:
        line = lines.pop(0)
        note(line)
        if line == "pause":
            paused = not paused
        elif line.startswith("seek "):
            pos = max(0, pos + float(line.split()[1]))
        elif line.startswith("speed "):
            speed = float(line.split()[1])
        elif line == "stop":
            sys.exit(0)
    if not paused:
        pos += speed
    if pos >= duration:
        print("ended", flush=True)
        break
    print(f"pos {pos:.1f} {duration:.1f} {1 if paused else 0}", flush=True)
"""

FAKE_MPV = """#!/usr/bin/env python3
import json, os, select, socket, sys
sock_path = ""
pos, speed, paused, duration = 0.0, 1.0, False, 1000.0
for arg in sys.argv[1:]:
    if arg.startswith("--input-ipc-server="):
        sock_path = arg.split("=", 1)[1]
    elif arg.startswith("--start="):
        pos = float(arg.split("=", 1)[1])
    elif arg.startswith("--speed="):
        speed = float(arg.split("=", 1)[1])
log = os.environ.get("FAKE_MPV_LOG", "")
server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(sock_path)
server.listen(1)
conn, _ = server.accept()
def send(obj):
    conn.sendall((json.dumps(obj) + "\\n").encode())
def prop(name, value):
    send({"event": "property-change", "name": name, "data": value})
prop("duration", duration)
prop("pause", paused)
prop("speed", speed)
pending = b""
while True:
    ready, _, _ = select.select([conn], [], [], 0.05)
    if ready:
        data = conn.recv(65536)
        if not data:
            break
        pending += data
        while b"\\n" in pending:
            line, pending = pending.split(b"\\n", 1)
            command = json.loads(line)["command"]
            if log:
                with open(log, "a", encoding="utf-8") as f:
                    f.write(json.dumps(command) + "\\n")
            if command[0] == "cycle":
                paused = not paused
                prop("pause", paused)
            elif command[0] == "seek":
                pos = max(0, pos + command[1])
            elif command[0] == "set_property" and command[1] == "speed":
                speed = float(command[2])
                prop("speed", speed)
            elif command[0] == "quit":
                sys.exit(0)
    if not paused:
        pos += speed
    prop("time-pos", pos)
"""

class PodkastTest(unittest.TestCase):
    def setUp(self):
        podkast.C.on = False
        self.td = tempfile.TemporaryDirectory()
        td = self.td.name
        self.old_env = dict(os.environ)
        os.environ["PODKAST_CONFIG"] = td + "/config"
        os.environ["PODKAST_CACHE"] = td + "/cache"
        os.environ["PODKAST_DATA"] = td + "/data"
        os.environ["PODKAST_DOWNLOADS"] = td + "/Podcasty"
        os.environ.pop("PODKAST_STATE", None)
        os.environ.pop("PODKAST_PLAYER_CMD", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.old_env)
        self.td.cleanup()

    def fake_player_cmd(self):
        script = Path(self.td.name, "fake_player.py")
        script.write_text(FAKE_PLAYER, encoding="utf-8")
        log = Path(self.td.name, "player.log")
        os.environ["FAKE_PLAYER_LOG"] = str(log)
        os.environ["PODKAST_PLAYER_CMD"] = f"{sys.executable} {script}"
        return log

class TestRss(PodkastTest):
    def test_parse_rss(self):
        pod = podkast.parse_rss(RSS, "https://example.com/rss", "fallback")
        self.assertEqual(pod.title, "Testovací podcast")
        self.assertEqual(len(pod.episodes), 2)
        ep = pod.episodes[0]
        self.assertEqual(ep.title, "Druhá epizóda")
        self.assertEqual(ep.guid, "guid-2")
        self.assertEqual(ep.url, "https://example.com/2.mp3")
        self.assertEqual(ep.duration, 3723)
        self.assertEqual(ep.size, 12345)
        self.assertEqual(ep.pubdate.day, 26)
        self.assertEqual(pod.episodes[1].duration, 2175)

    def test_duration_and_pubdate_variants(self):
        self.assertEqual(podkast.parse_duration("48:02"), 2882)
        self.assertEqual(podkast.parse_duration("2882"), 2882)
        self.assertEqual(podkast.parse_duration(""), 0)
        self.assertEqual(podkast.parse_duration("zlý"), 0)
        self.assertIsNotNone(podkast.parse_pubdate("2026-12-26T06:00:00+01:00"))
        self.assertIsNone(podkast.parse_pubdate("nikdy"))

    def test_example_rss(self):
        data = Path(__file__).parent.joinpath("example.rss").read_bytes()
        pod = podkast.parse_rss(data, "https://example.com/podkast/rss")
        self.assertEqual(pod.name, "Technológie po slovensky")
        self.assertEqual(len(pod.episodes), 7)
        self.assertTrue(all(ep.url.endswith(".mp3") for ep in pod.episodes))

class TestSubscriptionsAndSync(PodkastTest):
    def test_defaults_written_once(self):
        subs = podkast.ensure_subscriptions()
        self.assertEqual(subs, podkast.DEFAULT_SUBSCRIPTIONS)
        text = podkast.subscriptions_file().read_text(encoding="utf-8")
        self.assertIn("Nočná pyramída, hosť (STVR) | http://api.stvr.sk", text)
        self.assertIn("Dobré ráno (SME) | https://anchor.fm", text)

    def test_add_and_remove_local_feed(self):
        feed = Path(self.td.name, "feed.rss")
        feed.write_text(RSS, encoding="utf-8")
        podkast.write_subscriptions([])
        name, url, created, _ = podkast.add_subscription(str(feed))
        self.assertTrue(created)
        self.assertEqual(name, "Testovací podcast")
        _, _, created, note = podkast.add_subscription(str(feed))
        self.assertFalse(created)
        self.assertIn("už odoberáš", note)
        self.assertTrue(podkast.remove_subscription(url))
        self.assertEqual(podkast.read_subscriptions(), [])

    def test_sync_new_logic_and_offline_cache(self):
        feed = Path(self.td.name, "feed.rss")
        one = RSS.replace("guid-2", "guid-1").replace("Druhá epizóda", "Prvá epizóda")
        feed.write_text(one, encoding="utf-8")
        podkast.write_subscriptions([("Testovací podcast", str(feed))])
        lib = podkast.load_library(sync=True)
        self.assertEqual(podkast.new_count(lib.state, lib.podcasts[0]), 0)
        feed.write_text(RSS, encoding="utf-8")
        lib = podkast.load_library(sync=True)
        pod = lib.podcasts[0]
        self.assertEqual(len(pod.episodes), 2)
        self.assertEqual(podkast.new_count(lib.state, pod), 1)
        fresh = [ep for ep in pod.episodes if podkast.is_new(lib.state, ep)]
        self.assertEqual(podkast.ep_status(lib.state, fresh[0]), "nová")
        podkast.mark_played(lib.state, fresh[0])
        self.assertEqual(podkast.new_count(lib.state, pod), 0)
        self.assertEqual(podkast.ep_status(lib.state, fresh[0]), "vypočuté")
        podkast.save_state(lib.state)
        feed.unlink()
        lib = podkast.load_library(sync=True)
        self.assertEqual(len(lib.podcasts[0].episodes), 2)
        self.assertTrue(any("cache" in n for n in lib.notes))

class TestState(PodkastTest):
    def episode(self):
        return podkast.Episode(podcast="P", feed_url="https://example.com/rss",
                               title="Epizóda", guid="g1",
                               url="https://example.com/1.mp3", duration=1000)

    def test_position_persistence_and_resume(self):
        ep = self.episode()
        state = podkast.empty_state()
        podkast.set_position(state, ep, 123.5, 1000)
        podkast.save_state(state)
        loaded = podkast.load_state()
        self.assertEqual(podkast.resume_position(loaded, ep), 123.5)
        self.assertEqual(podkast.ep_status(loaded, ep), "rozpočúvané")
        podkast.set_position(loaded, ep, 999, 1000)
        self.assertTrue(podkast.entry(loaded, ep)["played"])
        self.assertEqual(podkast.resume_position(loaded, ep), 0)

    def test_mark_played_toggle(self):
        ep = self.episode()
        state = podkast.empty_state()
        podkast.mark_played(state, ep, True)
        self.assertEqual(podkast.ep_status(state, ep), "vypočuté")
        podkast.mark_played(state, ep, False)
        self.assertEqual(podkast.ep_status(state, ep), "online")

class TestDownload(PodkastTest):
    def test_download_from_file_url_part_and_delete(self):
        source = Path(self.td.name, "zdroj.mp3")
        source.write_bytes(b"ID3" + b"x" * 100000)
        ep = podkast.Episode(
            podcast="Testovací podcast", feed_url="https://example.com/rss",
            title="Epizóda: prvá/časť", guid="g1", url=source.as_uri(),
            pubdate=datetime(2026, 12, 26, tzinfo=timezone.utc), duration=60)
        state = podkast.empty_state()
        progress = []
        dest = podkast.download_episode(
            ep, state, progress=lambda got, total: progress.append((got, total)))
        self.assertTrue(dest.exists())
        self.assertEqual(dest.read_bytes(), source.read_bytes())
        self.assertFalse(dest.with_suffix(".mp3.part").exists())
        self.assertTrue(progress and progress[-1][0] == source.stat().st_size)
        self.assertEqual(podkast.entry(state, ep)["downloaded"], str(dest))
        self.assertEqual(podkast.ep_status(state, ep), "stiahnutá")
        self.assertTrue(podkast.delete_download(state, ep))
        self.assertFalse(dest.exists())
        self.assertEqual(podkast.ep_status(state, ep), "online")

class TestPlayer(PodkastTest):
    def wait_for(self, fn, timeout=3):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if fn():
                return True
            time.sleep(0.02)
        return False

    def test_fake_player_pause_seek_speed(self):
        log = self.fake_player_cmd()
        player = podkast.make_player("https://example.com/1.mp3", 10, 1.0, 1000)
        try:
            self.assertTrue(self.wait_for(lambda: player.poll().position > 10))
            player.seek(15)
            self.assertTrue(self.wait_for(lambda: player.poll().position >= 25))
            player.toggle_pause()
            self.assertTrue(self.wait_for(lambda: player.poll().paused))
            time.sleep(0.2)
            pos = player.poll().position
            time.sleep(0.15)
            self.assertAlmostEqual(player.poll().position, pos, delta=1.5)
            player.set_speed(1.25)
            self.assertEqual(player.poll().speed, 1.25)
        finally:
            player.stop()
        text = log.read_text(encoding="utf-8")
        self.assertIn("start https://example.com/1.mp3 10.0 1.0", text)
        self.assertIn("seek 15", text)
        self.assertIn("pause", text)
        self.assertIn("speed 1.25", text)
        self.assertIn("stop", text)

    def test_mpv_ipc_with_fake_mpv(self):
        bin_dir = Path(self.td.name, "bin")
        bin_dir.mkdir()
        fake = bin_dir / "mpv"
        fake.write_text(FAKE_MPV, encoding="utf-8")
        fake.chmod(0o755)
        log = Path(self.td.name, "mpv.log")
        os.environ["FAKE_MPV_LOG"] = str(log)
        os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ["PATH"]
        player = podkast.make_player("https://example.com/1.mp3", 100, 1.0, 1000)
        try:
            self.assertTrue(self.wait_for(lambda: player.poll().position > 100))
            self.assertEqual(player.poll().duration, 1000)
            player.seek(60)
            self.assertTrue(self.wait_for(lambda: player.poll().position >= 160))
            player.toggle_pause()
            self.assertTrue(self.wait_for(lambda: player.poll().paused))
            player.set_speed(1.5)
            self.assertTrue(self.wait_for(lambda: player.poll().speed == 1.5))
        finally:
            player.stop()
        commands = log.read_text(encoding="utf-8")
        self.assertIn('"observe_property"', commands)
        self.assertIn('["seek", 60, "relative"]', commands)
        self.assertIn('["cycle", "pause"]', commands)
        self.assertIn('["set_property", "speed", 1.5]', commands)
        self.assertIn('["quit"]', commands)

class TestRenderAndKeys(PodkastTest):
    def assert_screen(self, lines):
        self.assertEqual(len(lines), 25)
        for line in lines:
            self.assertLessEqual(podkast.width(line), 80, line)

    def test_render_all_screens_80x25(self):
        app = podkast.App(podkast.demo_library())
        self.assert_screen(app.render())
        app.handle_key("\r")
        self.assertEqual(app.view, "episodes")
        self.assert_screen(app.render())
        app.handle_key("\t")
        self.assertEqual(app.view, "downloaded")
        self.assert_screen(app.render())
        app.handle_key("?")
        self.assert_screen(app.render())
        app.handle_key("esc")
        app.view = "podcasts"
        self.assert_screen(app.render())

    def test_keys_search_mark_speed(self):
        app = podkast.App(podkast.demo_library())
        app.handle_key("j")
        self.assertEqual(app.sel["podcasts"], 1)
        app.handle_key("k")
        app.handle_key("/", prompt=lambda label: "ranné")
        self.assertEqual(len(app.visible_podcasts()), 1)
        app.handle_key("esc")
        self.assertEqual(len(app.visible_podcasts()), 2)
        app.handle_key("\r")
        ep = app.selected_episode()
        app.handle_key("m")
        self.assertTrue(podkast.entry(app.library.state, ep)["played"])
        app.handle_key("+")
        self.assertEqual(podkast.SPEEDS[app.speed_idx], 1.1)
        app.handle_key("-")
        app.handle_key("-")
        self.assertEqual(podkast.SPEEDS[app.speed_idx], 0.9)
        self.assertFalse(app.handle_key("q"))

    def test_demo_statuses(self):
        lib = podkast.demo_library()
        statuses = [podkast.ep_status(lib.state, ep) for ep in lib.podcasts[0].episodes]
        self.assertEqual(statuses, ["rozpočúvané", "nová", "nová", "vypočuté",
                                    "vypočuté", "stiahnutá", "online"])
        self.assertEqual(podkast.new_count(lib.state, lib.podcasts[0]), 2)

class TestCli(PodkastTest):
    def run_main(self, argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = podkast.main(argv)
        return code, out.getvalue()

    def test_version_demo_list_episodes(self):
        code, out = self.run_main(["--version"])
        self.assertEqual((code, out.strip()), (0, "podK.ast 0.1.0"))
        code, out = self.run_main(["--demo", "--list"])
        self.assertEqual(code, 0)
        self.assertIn("Technológie po slovensky  2 nové", out)
        code, out = self.run_main(["--demo", "--episodes", "technológie"])
        self.assertEqual(code, 0)
        self.assertIn("rozpočúvané", out)
        code, _ = self.run_main(["--demo", "--episodes", "neexistuje"])
        self.assertEqual(code, 2)

    def test_add_sync_download_cli(self):
        source = Path(self.td.name, "zvuk.mp3")
        source.write_bytes(b"zvuk" * 1000)
        feed = Path(self.td.name, "feed.rss")
        feed.write_text(RSS.replace("https://example.com/2.mp3", source.as_uri()),
                        encoding="utf-8")
        podkast.write_subscriptions([])
        code, out = self.run_main(["--add", str(feed)])
        self.assertEqual(code, 0)
        self.assertIn("epizód 2", out)
        code, out = self.run_main(["--sync"])
        self.assertEqual(code, 0)
        self.assertIn("spolu epizód: 2", out)
        code, out = self.run_main(["--download", "druhá"])
        self.assertEqual(code, 0)
        self.assertIn("stiahnuté:", out)
        downloaded = list(Path(os.environ["PODKAST_DOWNLOADS"]).rglob("*.mp3"))
        self.assertEqual(len(downloaded), 1)
        self.assertFalse(list(Path(os.environ["PODKAST_DOWNLOADS"]).rglob("*.part")))

class TestInteractivePty(PodkastTest):
    def test_demo_in_pseudoterminal(self):
        try:
            import fcntl, pty, struct, termios
        except ImportError:
            self.skipTest("pty nie je k dispozícii")
        log = self.fake_player_cmd()
        env = dict(os.environ)
        env["NO_COLOR"] = "1"
        env["TERM"] = "xterm"
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 25, 80, 0, 0))
        proc = subprocess.Popen(
            [sys.executable, str(Path(__file__).parent / "podkast.py"), "--demo"],
            stdin=slave, stdout=slave, stderr=slave, env=env, close_fds=True)
        os.close(slave)
        output = b""
        def drain(seconds=0.6):
            nonlocal output
            deadline = time.time() + seconds
            while time.time() < deadline:
                ready, _, _ = select.select([master], [], [], 0.05)
                if ready:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    output += chunk
        try:
            drain()
            for key in [b"\t", b"?", b"\x1b", b"\r", b" ", b"\x1b[C",
                        b"\x1b[1;2C", b"+", b"q"]:
                os.write(master, key)
                drain(0.35)
            proc.wait(timeout=5)
        finally:
            if proc.poll() is None:
                proc.kill()
            os.close(master)
        text = output.decode("utf-8", "replace")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("podK.ast", text)
        self.assertIn("pomoc", text)
        player_log = log.read_text(encoding="utf-8") if log.exists() else ""
        self.assertIn("pause", player_log)
        self.assertIn("seek 15", player_log)
        self.assertIn("seek 60", player_log)
        self.assertIn("speed 1.1", player_log)

if __name__ == "__main__":
    unittest.main(verbosity=2)
