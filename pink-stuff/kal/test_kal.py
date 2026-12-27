#!/usr/bin/env python3
import os, sys, tempfile, unittest
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import kal

ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:1
DTSTART;TZID=Europe/Bratislava:20261228T073000
DTEND;TZID=Europe/Bratislava:20261228T080000
SUMMARY:Schôdzka\\, dôležitá
LOCATION:Košice
DESCRIPTION:Prvý riadok\\nDruhý
END:VEVENT
BEGIN:VEVENT
UID:2
DTSTART;VALUE=DATE:20261226
DTEND;VALUE=DATE:20261227
SUMMARY:Sviatok
END:VEVENT
BEGIN:VEVENT
UID:3
DTSTART:20261207T180000Z
DTEND:20261207T190000Z
RRULE:FREQ=WEEKLY;COUNT=4
EXDATE:20261221T180000Z
SUMMARY:Cvičenie
END:VEVENT
BEGIN:VEVENT
UID:4
DTSTART:20261201T090000
DTEND:20261201T100000
RRULE:FREQ=DAILY;INTERVAL=2;UNTIL=20261207T090000
SUMMARY:Každý druhý deň
END:VEVENT
END:VCALENDAR
"""

class TestKal(unittest.TestCase):
    def setUp(self):
        kal.C.on = False
        self.events = kal.parse_ical(ICS, "test")

    def test_parse(self):
        self.assertEqual(len(self.events), 4)
        e = self.events[0]
        self.assertEqual(e.summary, "Schôdzka, dôležitá")
        self.assertEqual(e.location, "Košice")
        self.assertIn("Druhý", e.description)
        self.assertTrue(self.events[1].all_day)

    def test_rrule_weekly_exdate(self):
        evs = kal.expand(self.events, date(2026, 12, 1), date(2026, 12, 31))
        cv = [e for e in evs if e.summary == "Cvičenie"]
        self.assertEqual(len(cv), 3)  # 4 opakovania mínus 1 EXDATE

    def test_rrule_daily_interval_until(self):
        evs = kal.expand(self.events, date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(len([e for e in evs if "druhý" in e.summary]), 4)

    def test_render_80x25(self):
        today = date(2026, 12, 26)
        for lines in [kal.render_month(self.events, 2026, 12, today, today),
                      kal.render_agenda(self.events, today, today)[0],
                      kal.render_detail(self.events[0], today)]:
            self.assertLessEqual(len(lines), 25)
            for line in lines:
                self.assertLessEqual(kal.width(line), 80, line)

    def test_agenda_search(self):
        evs = kal.agenda_events(self.events, date(2026, 12, 26), 30, "schôdzka")
        self.assertEqual(len(evs), 1)

    def test_offline_cache(self):
        with tempfile.TemporaryDirectory() as td:
            os.environ["KAL_CONFIG"] = td + "/config"
            os.environ["KAL_CACHE"] = td + "/cache"
            os.environ["KAL_LOCAL"] = td + "/local.ics"
            Path(td, "config").mkdir()
            src = Path(td, "src.ics"); src.write_text(ICS, encoding="utf-8")
            Path(td, "config", "sources.txt").write_text(f"test|{src}\n", encoding="utf-8")
            evs, _ = kal.load_events(sync=True)
            self.assertEqual(len(evs), 4)
            src.unlink()  # sieť aj zdroj preč, musí ísť z cache
            evs, notes = kal.load_events(sync=True)
            self.assertEqual(len(evs), 4)
            self.assertTrue(any("cache" in n for n in notes))

    def test_reminders_and_invite_parse(self):
        ics = """BEGIN:VCALENDAR
VERSION:2.0
METHOD:REQUEST
BEGIN:VEVENT
UID:invite-1
DTSTART:20261228T090000Z
DTEND:20261228T100000Z
SUMMARY:Porada
ORGANIZER;CN=Šéf:mailto:sef@example.com
ATTENDEE;CN=Matúš;PARTSTAT=NEEDS-ACTION;RSVP=TRUE:mailto:matus@example.com
ATTENDEE;PARTSTAT=ACCEPTED:mailto:kolega@example.com
SEQUENCE:2
BEGIN:VALARM
ACTION:DISPLAY
TRIGGER:-PT15M
END:VALARM
BEGIN:VALARM
ACTION:DISPLAY
TRIGGER;RELATED=END:PT10M
END:VALARM
END:VEVENT
END:VCALENDAR
"""
        ev = kal.parse_ical(ics, "práca", readonly=False)[0]
        self.assertEqual(ev.method, "REQUEST")
        self.assertEqual(ev.organizer, "sef@example.com")
        self.assertEqual(len(ev.attendees), 2)
        self.assertEqual(ev.sequence, 2)
        times = [w.strftime("%H:%M") for w, _ in kal.reminder_times(ev)]
        # UTC začiatok 09:00, lokálny čas testu sa môže líšiť, rozdiely sedia
        self.assertEqual((kal.reminder_times(ev)[1][0] -
                          kal.reminder_times(ev)[0][0]).total_seconds(), 85 * 60)
        is_invite, waiting, mine = kal.invite_state(ev, "matus@example.com")
        self.assertTrue(is_invite and waiting)
        self.assertEqual(mine["name"], "Matúš")
        changed = kal.modify_ics_partstat(ev, "matus@example.com", "ACCEPTED")
        ev2 = kal.parse_ical(changed, "práca", readonly=False)[0]
        self.assertEqual(ev2.attendees[0]["partstat"], "ACCEPTED")
        self.assertEqual(ev2.attendees[1]["partstat"], "ACCEPTED")
        self.assertEqual(ev2.sequence, 3)
        self.assertEqual(len(ev2.reminders), 2)
        renamed = kal.modify_ics_summary(ev, "Porada, presunutá")
        ev3 = kal.parse_ical(renamed, "práca", readonly=False)[0]
        self.assertEqual(ev3.summary, "Porada, presunutá")
        self.assertEqual(len(ev3.attendees), 2)

    def test_trigger_shapes(self):
        from datetime import datetime, timezone
        start = datetime(2027, 1, 5, 9, 0, tzinfo=timezone.utc)
        end = datetime(2027, 1, 5, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(kal.parse_trigger("-P1D", "START", start, end).day, 4)
        self.assertEqual(kal.parse_trigger("-PT1H30M", "START", start, end).hour, 7)
        self.assertEqual(kal.parse_trigger("PT10M", "END", start, end).minute, 10)
        self.assertIsNotNone(kal.parse_trigger("20270105T080000Z", "START", start, end))
        self.assertIsNone(kal.parse_trigger("niečo", "START", start, end))

    def test_tmux_status_and_notify_once(self):
        from datetime import datetime, timedelta, timezone
        now = datetime(2027, 1, 5, 8, 50, tzinfo=timezone.utc).astimezone()
        ics = kal.event_ics("tmux-1", "Zubár #1", now.replace(tzinfo=None) +
                            timedelta(minutes=10), remind_minutes=[15])
        evs = kal.parse_ical(ics, "osobný", readonly=False)
        status = kal.tmux_status(evs, now=now)
        self.assertIn("#[fg=#FF7BAC]K.al", status)
        self.assertIn("Zubár ##1", status)
        self.assertIn("kal --tmux-status", kal.TMUX_CONF)
        with tempfile.TemporaryDirectory() as td:
            os.environ["KAL_CACHE"] = td + "/cache"
            lines = kal.notify_due(evs, now=now)
            self.assertEqual(len(lines), 1)
            self.assertIn("Zubár", lines[0])
            self.assertEqual(kal.notify_due(evs, now=now), [])

    def test_add_local(self):
        with tempfile.TemporaryDirectory() as td:
            os.environ["KAL_LOCAL"] = td + "/local.ics"
            from datetime import datetime
            kal.add_local("Test, jedna", datetime(2027, 1, 5, 9, 0))
            evs = kal.parse_ical(Path(td, "local.ics").read_text(encoding="utf-8"), "lokálny", False)
            self.assertEqual(evs[0].summary, "Test, jedna")


# ---------- CalDAV testy s falošným serverom ----------
import base64, hashlib, threading
from http.server import BaseHTTPRequestHandler, HTTPServer

class FakeHTTPServer(HTTPServer):
    allow_reuse_address = True
    daemon_threads = True

class FakeCalDAV(BaseHTTPRequestHandler):
    store = {}
    seen_auth = []
    def log_message(self, *a):
        pass
    def _auth_ok(self):
        want = "Basic " + base64.b64encode(b"matus:tajne").decode()
        return self.headers.get("Authorization") == want
    def _send(self, code, body=b"", ctype="text/plain", etag=""):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if etag:
            self.send_header("ETag", etag)
        self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else body.encode())
    def _xml(self, inner):
        self._send(207, '<?xml version="1.0"?>'
                   '<D:multistatus xmlns:D="DAV:" '
                   'xmlns:C="urn:ietf:params:xml:ns:caldav" '
                   'xmlns:ICAL="http://apple.com/ns/ical/">'
                   + inner + "</D:multistatus>", "application/xml")
    def do_PROPFIND(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode()
        assert "propfind" in body
        if self.path == "/.well-known/caldav":
            self.send_response(301)
            self.send_header("Location", "/dav/")
            self.end_headers()
            return
        if self.path == "/digest/":
            auth = self.headers.get("Authorization", "")
            FakeCalDAV.seen_auth.append(auth)
            if not auth.startswith("Digest "):
                self.send_response(401)
                self.send_header("WWW-Authenticate",
                                 'Digest realm="kal-test", nonce="abc123", '
                                 'qop="auth", algorithm=SHA-256')
                self.end_headers()
                return
            def h(t):
                return hashlib.sha256(t.encode()).hexdigest()
            ha1 = h("matus:kal-test:tajne")
            ha2 = h("PROPFIND:/digest/")
            fields = dict(p.strip().split("=", 1)
                          for p in auth[7:].split(", "))
            fields = {k: v.strip('"') for k, v in fields.items()}
            want = h(f"{ha1}:abc123:{fields['nc']}:{fields['cnonce']}"
                     f":auth:{ha2}")
            if fields.get("response") != want:
                return self._send(401)
            return self._xml(
                "<D:response><D:href>/digest/</D:href><D:propstat><D:prop>"
                "<D:current-user-principal><D:href>/principals/matus/</D:href>"
                "</D:current-user-principal></D:prop>"
                "<D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>")
        if not self._auth_ok():
            return self._send(401)
        depth = self.headers.get("Depth")
        if self.path == "/dav/" and depth == "0":
            return self._xml(
                "<D:response><D:href>/dav/</D:href><D:propstat><D:prop>"
                "<D:resourcetype><D:collection/></D:resourcetype>"
                "<D:current-user-principal><D:href>/principals/matus/</D:href>"
                "</D:current-user-principal></D:prop>"
                "<D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>")
        if self.path == "/principals/matus/" and depth == "0":
            assert "calendar-home-set" in body
            return self._xml(
                "<D:response><D:href>/principals/matus/</D:href>"
                "<D:propstat><D:prop>"
                "<C:calendar-home-set><D:href>/calendars/matus/</D:href>"
                "</C:calendar-home-set></D:prop>"
                "<D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>")
        if self.path == "/calendars/matus/personal/" and depth == "0":
            return self._xml(
                "<D:response><D:href>/calendars/matus/personal/</D:href>"
                "<D:propstat><D:prop>"
                "<D:resourcetype><D:collection/><C:calendar/></D:resourcetype>"
                "<D:displayname>Osobný</D:displayname>"
                "<C:supported-calendar-component-set>"
                '<C:comp name="VEVENT"/></C:supported-calendar-component-set>'
                "</D:prop><D:status>HTTP/1.1 200 OK</D:status>"
                "</D:propstat></D:response>")
        if self.path == "/calendars/matus/" and depth == "1":
            def resp(href, rtype, name, comps, privs, extra=""):
                comp_xml = "".join(f'<C:comp name="{c}"/>' for c in comps)
                priv_xml = "".join(
                    f"<D:privilege><D:{p}/></D:privilege>" for p in privs)
                return (f"<D:response><D:href>{href}</D:href>"
                        f"<D:propstat><D:prop>"
                        f"<D:resourcetype>{rtype}</D:resourcetype>"
                        f"<D:displayname>{name}</D:displayname>"
                        f"<C:supported-calendar-component-set>{comp_xml}"
                        f"</C:supported-calendar-component-set>{extra}"
                        f"<D:current-user-privilege-set>{priv_xml}"
                        f"</D:current-user-privilege-set>"
                        f"</D:prop><D:status>HTTP/1.1 200 OK</D:status>"
                        f"</D:propstat></D:response>")
            cal = "<D:collection/><C:calendar/>"
            return self._xml(
                resp("/calendars/matus/", "<D:collection/>", "Domov", [], [])
                + resp("/calendars/matus/personal/", cal, "Osobný",
                       ["VEVENT", "VTODO"], ["read", "write-content"],
                       "<ICAL:calendar-color>#7FE0B0</ICAL:calendar-color>")
                + resp("/calendars/matus/shared/", cal, "Zdieľaný",
                       ["VEVENT"], ["read"])
                + resp("/calendars/matus/tasks/", cal, "Úlohy",
                       ["VTODO"], ["read", "write-content"])
                + resp("/calendars/matus/inbox/",
                       "<D:collection/><C:schedule-inbox/>", "Inbox",
                       ["VEVENT"], ["read"]))
        return self._send(404)
    def do_REPORT(self):
        if not self._auth_ok():
            return self._send(401)
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode()
        assert "calendar-query" in body and self.headers.get("Depth") == "1"
        parts = ['<?xml version="1.0"?><D:multistatus xmlns:D="DAV:" '
                 'xmlns:C="urn:ietf:params:xml:ns:caldav">']
        for href, (etag, data) in sorted(self.store.items()):
            esc = data.replace("&", "&amp;").replace("<", "&lt;")
            parts.append(f"<D:response><D:href>{href}</D:href><D:propstat><D:prop>"
                         f"<D:getetag>{etag}</D:getetag>"
                         f"<C:calendar-data>{esc}</C:calendar-data>"
                         f"</D:prop></D:propstat></D:response>")
        parts.append("</D:multistatus>")
        self._send(207, "".join(parts), "application/xml")
    def do_PUT(self):
        if not self._auth_ok():
            return self._send(401)
        length = int(self.headers.get("Content-Length", 0))
        data = self.rfile.read(length).decode()
        if self.headers.get("If-None-Match") == "*" and self.path in self.store:
            return self._send(412)
        if_match = self.headers.get("If-Match")
        if if_match and self.store.get(self.path, ("", ""))[0] != if_match:
            return self._send(412)
        etag = f'"{abs(hash(data)) % 10**8}"'
        self.store[self.path] = (etag, data)
        self._send(201, b"", etag=etag)
    def do_DELETE(self):
        if not self._auth_ok():
            return self._send(401)
        if_match = self.headers.get("If-Match")
        if if_match and self.store.get(self.path, ("", ""))[0] != if_match:
            return self._send(412)
        self.store.pop(self.path, None)
        self._send(204)

class TestCalDAV(unittest.TestCase):
    def setUp(self):
        kal.C.on = False
        FakeCalDAV.store = {}
        FakeCalDAV.seen_auth = []
        kal._AUTH_CACHE.clear()
        self.server = FakeHTTPServer(("127.0.0.1", 0), FakeCalDAV)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.td = tempfile.TemporaryDirectory()
        td = self.td.name
        os.environ["KAL_CONFIG"] = td + "/config"
        os.environ["KAL_CACHE"] = td + "/cache"
        os.environ["KAL_LOCAL"] = td + "/local.ics"
        os.environ["KAL_CALDAV_PASSWORD"] = "tajne"
        Path(td, "config").mkdir()
        url = f"http://127.0.0.1:{self.server.server_port}/calendars/matus/personal/"
        Path(td, "config", "sources.txt").write_text(
            f"caldav|osobný|{url}|matus\n", encoding="utf-8")
        from datetime import datetime
        self.start = datetime(2027, 1, 5, 9, 0)

    def tearDown(self):
        self.server.shutdown(); self.server.server_close()
        self.td.cleanup()

    def test_add_fetch_update_delete(self):
        uid, msg = kal.add_caldav("Zubár", self.start, source_name="osobný")
        self.assertIn("uložené", msg)
        evs, _ = kal.load_events(sync=True)
        ev = next(e for e in evs if e.uid == uid)
        self.assertEqual(ev.summary, "Zubár")
        self.assertEqual(ev.source_kind, "caldav")
        self.assertTrue(ev.href.endswith(".ics") and ev.etag)
        self.assertIn("upravené", kal.update_caldav(ev, "Zubár, kontrola"))
        evs, _ = kal.load_events(sync=True)
        ev = next(e for e in evs if e.uid == uid)
        self.assertEqual(ev.summary, "Zubár, kontrola")
        self.assertIn("zmazané", kal.delete_caldav(ev))
        evs, _ = kal.load_events(sync=True)
        self.assertFalse([e for e in evs if e.uid == uid])

    def test_write_invite_reminder_and_rsvp(self):
        os.environ["KAL_EMAIL"] = "matus@example.com"
        uid, msg = kal.add_caldav(
            "Porada", self.start, source_name="osobný",
            attendees=["matus@example.com", "kolega@example.com"],
            organizer="sef@example.com", remind_minutes=[15, 1440])
        self.assertIn("uložené", msg)
        evs, _ = kal.load_events(sync=True)
        ev = next(e for e in evs if e.uid == uid)
        self.assertEqual(ev.organizer, "sef@example.com")
        self.assertEqual(len(ev.attendees), 2)
        self.assertEqual(len(ev.reminders), 2)
        self.assertTrue(kal.invite_state(ev)[1])
        self.assertIn("prijaté", kal.rsvp_caldav(ev, "ACCEPTED"))
        evs, _ = kal.load_events(sync=True)
        ev = next(e for e in evs if e.uid == uid)
        mine = next(a for a in ev.attendees
                    if a["email"] == "matus@example.com")
        self.assertEqual(mine["partstat"], "ACCEPTED")
        self.assertEqual(ev.sequence, 1)
        self.assertEqual(len(ev.reminders), 2)
        self.assertIn("zmazané", kal.delete_caldav(ev))
        del os.environ["KAL_EMAIL"]

    def test_wrong_password_and_cache_fallback(self):
        uid, _ = kal.add_caldav("Práca", self.start, source_name="osobný")
        kal.load_events(sync=True)
        os.environ["KAL_CALDAV_PASSWORD"] = "zle"
        evs, notes = kal.load_events(sync=True)
        self.assertTrue([e for e in evs if e.uid == uid])
        self.assertTrue(any("cache" in n for n in notes))
        self.assertTrue(any("prihlásenie" in n for n in notes))

    def test_offline_queue_flush(self):
        port = self.server.server_port
        self.server.shutdown(); self.server.server_close()
        uid, msg = kal.add_caldav("Offline", self.start, source_name="osobný")
        self.assertIn("offline fronte", msg)
        self.assertTrue(list(kal.pending_dir().glob("*.json")))
        self.server = FakeHTTPServer(("127.0.0.1", port), FakeCalDAV)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        evs, notes = kal.load_events(sync=True)
        self.assertTrue([e for e in evs if e.uid == uid])
        self.assertFalse(list(kal.pending_dir().glob("*.json")))

    def test_etag_conflict_not_overwritten(self):
        uid, _ = kal.add_caldav("Pôvodná", self.start, source_name="osobný")
        evs, _ = kal.load_events(sync=True)
        ev = next(e for e in evs if e.uid == uid)
        ev.etag = '"stary"'
        self.assertIn("konflikt", kal.update_caldav(ev, "Prepísaná"))
        evs, _ = kal.load_events(sync=True)
        self.assertEqual(next(e for e in evs if e.uid == uid).summary, "Pôvodná")

    def test_discover_well_known_principal_home(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        cols = kal.caldav_discover(base, "matus")
        self.assertEqual([c["name"] for c in cols], ["Osobný", "Zdieľaný"])
        self.assertTrue(cols[0]["url"].endswith("/calendars/matus/personal/"))
        self.assertEqual(cols[0]["color"], "#7FE0B0")
        self.assertFalse(cols[0]["readonly"])
        self.assertTrue(cols[1]["readonly"])

    def test_discover_direct_collection_and_wrong_password(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        cols = kal.caldav_discover(base + "/calendars/matus/personal/", "matus")
        self.assertEqual([c["name"] for c in cols], ["Osobný"])
        os.environ["KAL_CALDAV_PASSWORD"] = "zle"
        with self.assertRaises(RuntimeError) as ctx:
            kal.caldav_discover(base, "matus")
        self.assertIn("prihlásenie", str(ctx.exception))

    def test_discover_digest_auth(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        cols = kal.caldav_discover(base + "/digest/", "matus")
        self.assertEqual([c["name"] for c in cols], ["Osobný", "Zdieľaný"])

    def test_discover_cli_save_sources_no_duplicates(self):
        import contextlib, io
        base = f"http://127.0.0.1:{self.server.server_port}"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = kal.main(["--discover", base, "--user", "matus",
                           "--save-sources"])
        self.assertEqual(rc, 0)
        self.assertIn("caldav|Osobný|", out.getvalue())
        self.assertIn("pridané: 1", out.getvalue())  # osobný už v sources je
        text = Path(os.environ["KAL_CONFIG"], "sources.txt").read_text(
            encoding="utf-8")
        self.assertEqual(text.count("/calendars/matus/personal/"), 1)
        self.assertEqual(text.count("/calendars/matus/shared/"), 1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            kal.main(["--discover", base, "--user", "matus", "--save-sources"])
        self.assertIn("pridané: 0", out.getvalue())

    def test_parse_propfind_ignores_404_propstat(self):
        xml = ('<D:multistatus xmlns:D="DAV:" '
               'xmlns:C="urn:ietf:params:xml:ns:caldav">'
               "<D:response><D:href>/cal/x/</D:href>"
               "<D:propstat><D:prop><D:displayname>Správny</D:displayname>"
               "</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat>"
               "<D:propstat><D:prop><D:displayname>Nesprávny</D:displayname>"
               "<C:calendar-description>nemá sa vziať</C:calendar-description>"
               "</D:prop><D:status>HTTP/1.1 404 Not Found</D:status>"
               "</D:propstat></D:response></D:multistatus>")
        items = kal.parse_propfind(xml, "https://example.com/dav/")
        self.assertEqual(items[0]["displayname"], "Správny")
        self.assertEqual(items[0]["description"], "")
        self.assertEqual(items[0]["url"], "https://example.com/cal/x/")

    def test_digest_server_never_gets_basic(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        kal.caldav_discover(base + "/digest/", "matus")
        self.assertTrue(FakeCalDAV.seen_auth)
        self.assertFalse(any(a.startswith("Basic ")
                             for a in FakeCalDAV.seen_auth))

    def test_srv_response_parse_and_email_candidates(self):
        import struct as _struct
        def name(text):
            return b"".join(bytes([len(x)]) + x.encode()
                            for x in text.split(".")) + b"\x00"
        qname = name("_caldavs._tcp.example.com")
        target = name("cal.example.com")
        msg = (_struct.pack(">HHHHHH", 7, 0x8180, 1, 1, 0, 0)
               + qname + _struct.pack(">HH", 33, 1)
               + b"\xc0\x0c" + _struct.pack(">HHIH", 33, 1, 3600,
                                             6 + len(target))
               + _struct.pack(">HHH", 10, 5, 8443) + target)
        self.assertEqual(kal._parse_srv_response(msg, 7),
                         [(8443, "cal.example.com")])
        self.assertEqual(kal._parse_srv_response(msg, 8), [])
        orig = kal._srv_query
        kal._srv_query = lambda n, timeout=3: (
            [(8443, "cal.example.com")]
            if n.startswith("_caldavs.") else [])
        try:
            self.assertEqual(
                kal.discover_candidates("matus@example.com"),
                ["https://cal.example.com:8443/", "https://example.com/"])
        finally:
            kal._srv_query = orig
        self.assertEqual(kal.discover_candidates("caldav.icloud.com"),
                         ["https://caldav.icloud.com/"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
