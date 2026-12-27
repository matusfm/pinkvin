#!/usr/bin/env python3
# Testy muziK.a, bez siete a bez zvuku.
import json, os, re, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import muzika
from muzika import App, InnerTube, Item, parse_browse, parse_search, render

def renderer(title, rest, video=None, browse=None, fixed=None):
    r = {"flexColumns": [
        {"musicResponsiveListItemFlexColumnRenderer":
            {"text": {"runs": [{"text": title}]}}},
        {"musicResponsiveListItemFlexColumnRenderer":
            {"text": {"runs": [{"text": rest}]}}}]}
    if video:
        r["overlay"] = {"musicPlayButtonRenderer":
                        {"playNavigationEndpoint":
                         {"watchEndpoint": {"videoId": video}}}}
    if browse:
        r["navigationEndpoint"] = {"browseEndpoint": {"browseId": browse}}
    if fixed:
        r["fixedColumns"] = [
            {"musicResponsiveListItemFixedColumnRenderer":
                {"text": {"runs": [{"text": fixed}]}}}]
    return {"musicResponsiveListItemRenderer": r}

def shelf(*items):
    return {"contents": [{"musicShelfRenderer": {"contents": list(items)}}]}

class FakePlayer(muzika.BasePlayer):
    pass

def fake_factory(media, duration=0):
    return FakePlayer(media, duration).start()

class TestParse(unittest.TestCase):
    def test_song(self):
        data = shelf(renderer("So What", "Skladba • Miles Davis • Kind of Blue • 9:22",
                              video="abc123"))
        items = parse_search(data, "song")
        self.assertEqual(len(items), 1)
        i = items[0]
        self.assertEqual((i.kind, i.title, i.artist, i.album, i.duration),
                         ("song", "So What", "Miles Davis", "Kind of Blue", 562))
        self.assertEqual(i.video_id, "abc123")

    def test_album_artist_playlist(self):
        data = shelf(
            renderer("Kind of Blue", "Album • Miles Davis • 1959", browse="MPREb_x"),
            renderer("Miles Davis", "Interpret • jazz", browse="UCxyz"),
            renderer("Background Jazz", "Playlist • YouTube Music • 50 skladieb",
                     browse="VLPLxyz"))
        items = parse_search(data)
        self.assertEqual([i.kind for i in items], ["album", "artist", "playlist"])
        self.assertEqual(items[0].year, "1959")
        self.assertEqual(items[0].artist, "Miles Davis")

    def test_album_nav_wins_over_artist_link(self):
        r = renderer("Kind Of Blue", "Album • Miles Davis • 1959",
                     browse="UCartist")["musicResponsiveListItemRenderer"]
        r["navigationEndpoint"] = {"browseEndpoint": {
            "browseId": "MPREb_album",
            "browseEndpointContextSupportedConfigs": {
                "browseEndpointContextMusicConfig":
                    {"pageType": "MUSIC_PAGE_TYPE_ALBUM"}}}}
        items = parse_search(shelf({"musicResponsiveListItemRenderer": r}), "album")
        self.assertEqual(items[0].kind, "album")
        self.assertEqual(items[0].browse_id, "MPREb_album")

    def test_browse_tracks_fixed_duration(self):
        data = shelf(renderer("Take Five", "Dave Brubeck", video="v1", fixed="5:24"),
                     renderer("Take Five", "Dave Brubeck", video="v1", fixed="5:24"),
                     renderer("Album bez videa", "x", browse="MPREb_y"))
        items = parse_browse(data)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].duration, 324)

    def test_cover_description_no_invented_colors(self):
        i = Item("song", "So What", "Miles Davis", "Kind of Blue", "1959")
        desc = i.cover_description()
        self.assertIn("Kind of Blue (1959)", desc)
        self.assertIn("nesťahuje", desc)
        self.assertNotIn("modr", desc.lower())

    def test_search_uses_filters(self):
        calls = []
        def opener(endpoint, body):
            calls.append((endpoint, body["params"]))
            return shelf(renderer("So What", "Skladba • Miles Davis", video="v"))
        items = InnerTube(opener=opener).search("miles", kinds=("song", "album"))
        self.assertEqual([c[0] for c in calls], ["search", "search"])
        self.assertEqual(len(items), 1)  # duplicitné video sa neopakuje

class TestApp(unittest.TestCase):
    def make(self):
        return App(demo=True, state={"favorites": [], "history": [], "volume": 70},
                   resolver=lambda vid: "fake://" + vid,
                   player_factory=fake_factory)

    def test_render_80x25_all_views(self):
        app = self.make()
        for view in ("search", "queue", "playing"):
            app.view = view
            if view == "playing":
                app.play_index(0)
            lines = render(app)
            self.assertEqual(len(lines), 25)
            for line in lines:
                plain = re.sub(r"\033\[[0-9;]*m", "", line)
                self.assertEqual(muzika.width(plain), 80, plain)

    def test_play_pause_next_shuffle_repeat(self):
        app = self.make()
        app.play_index(0)
        self.assertEqual(app.current_item().title, "So What")
        app.handle_key(" ")
        self.assertTrue(app.snapshot().paused)
        app.handle_key("n")
        self.assertEqual(app.current_item().title, "Freddie Freeloader")
        app.handle_key("p")
        self.assertEqual(app.current_item().title, "So What")
        app.handle_key("s")
        self.assertTrue(app.shuffle)
        self.assertNotEqual(app.next_index(1), app.current)
        app.handle_key("s")
        app.current = len(app.queue) - 1
        self.assertEqual(app.next_index(1), -1)
        app.handle_key("r")
        self.assertEqual(app.next_index(1), 0)

    def test_queue_add_remove_favorite(self):
        app = self.make()
        app.queue = []
        app.view = "search"
        app.sel = 0
        app.handle_key("a")
        self.assertEqual(len(app.queue), 1)
        app.handle_key("a")
        self.assertEqual(len(app.queue), 1)  # duplicita sa nepridá
        app.handle_key("f")
        self.assertTrue(app.is_favorite(app.results[0]))
        app.handle_key("f")
        self.assertFalse(app.is_favorite(app.results[0]))
        app.view = "queue"
        app.handle_key("x")
        self.assertEqual(app.queue, [])

    def test_open_album_fills_queue(self):
        app = self.make()
        album = next(i for i in app.results if i.kind == "album")
        app.open_item(album)
        self.assertEqual(app.view, "queue")
        self.assertGreater(len(app.queue), 1)

    def test_search_typing(self):
        app = self.make()
        app.handle_key("/")
        for ch in "jazz":
            app.handle_key(ch)
        app.handle_key("\r")
        self.assertEqual(app.query, "jazz")
        self.assertFalse(app.searching)

    def test_tick_advances_after_end(self):
        app = self.make()
        app.play_index(0)
        app.player.snap.ended = True
        app.player.snap.playing = False
        app.tick()
        self.assertEqual(app.current_item().title, "Freddie Freeloader")

    def test_volume_and_seek_keys(self):
        app = self.make()
        app.play_index(0)
        app.handle_key("+")
        self.assertEqual(app.volume, 75)
        app.handle_key("RIGHT")
        self.assertEqual(app.snapshot().position, 15)

class TestStreamAndState(unittest.TestCase):
    def test_resolve_stream(self):
        class Res:
            returncode = 0
            stdout = "https://example.invalid/audio\n"
            stderr = ""
        url = muzika.resolve_stream("abc", runner=lambda cmd: Res())
        self.assertEqual(url, "https://example.invalid/audio")

    def test_resolve_stream_failure_is_honest(self):
        class Res:
            returncode = 1
            stdout = ""
            stderr = "ERROR: Video unavailable"
        with self.assertRaises(RuntimeError):
            muzika.resolve_stream("abc", runner=lambda cmd: Res())

    def test_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            state = {"favorites": [Item("song", "So What", video_id="v").to_dict()],
                     "history": [], "volume": 55}
            muzika.save_state(state, path)
            loaded = muzika.load_state(path)
            self.assertEqual(loaded["volume"], 55)
            self.assertEqual(Item.from_dict(loaded["favorites"][0]).title, "So What")

    def test_cli_demo_and_version(self):
        self.assertEqual(muzika.main(["--version"]), 0)
        self.assertEqual(muzika.main(["--demo", "--search", "jazz"]), 0)

if __name__ == "__main__":
    unittest.main()
