import tempfile, time, unittest
from pathlib import Path
import pinkchat as pf

class TestPinkchat(unittest.TestCase):
    def test_jami_id(self):
        self.assertTrue(pf.valid_jami_id("a" * 40))
        self.assertFalse(pf.valid_jami_id("xyz"))
        with self.assertRaises(ValueError):
            pf.Contact("Zlý", "kratke")
    def test_screens_80x25(self):
        pf.C.on = False
        s = pf.demo_store()
        for scr in (pf.render_contacts(s), pf.render_chat(s, s.contacts[0]),
                    pf.render_call(pf.CallSession("Otec").connect(time.time() - 65))):
            self.assertEqual(len(scr), 25)
            self.assertTrue(all(pf.width(x) == 80 for x in scr))
    def test_store_roundtrip_and_search(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "store.json"
            s = pf.Store(path)
            s.add_contact("Otec", "b" * 40)
            s.add_message("Otec", pf.Message("ja", "ahoj", "10:00", "vo fronte"))
            s2 = pf.Store(path)
            self.assertEqual(s2.find("otec").last, "ahoj")
            self.assertEqual([c.name for c in s2.search("aho")], ["Otec"])
            with self.assertRaises(ValueError):
                s2.add_contact("Otec")
    def test_call_voice_only_and_consent(self):
        call = pf.CallSession("Otec")
        self.assertFalse(call.video)
        self.assertFalse(call.transcript_allowed)
        call.transcript_consent_me = True
        self.assertFalse(call.transcript_allowed)
        call.transcript_consent_peer = True
        self.assertTrue(call.transcript_allowed)
        call.connect(time.time() - 277)
        self.assertEqual(call.duration(), "04:37")
        self.assertTrue(call.toggle_mute())
        self.assertEqual(call.set_volume(100), 100)
        self.assertEqual(call.set_volume(-200), 0)
        call.hangup(); self.assertEqual(call.state, "ukončené")
    def test_jami_commands(self):
        pf.C.on = False
        backend = pf.JamiBackend(account_id="ucet123")
        c = pf.Contact("Otec", "b" * 40, conversation_id="conv1")
        cmd = backend.send_message_command(c, "ahoj")
        self.assertIn("cx.ring.Ring.ConfigurationManager.sendMessage", cmd)
        self.assertIn("string:conv1", cmd)
        call_cmd = backend.place_call_command(c)
        self.assertIn("cx.ring.Ring.CallManager.placeCallWithMedia", call_cmd)
        with self.assertRaises(pf.BackendUnavailable):
            backend.send_message_command(pf.Contact("Bez", "c" * 40), "ahoj")
    def test_offline_queue_is_honest(self):
        msg = pf.LocalBackend().send_message(pf.Contact("Otec", "b" * 40), "ahoj")
        self.assertEqual(msg.state, "vo fronte")
    def test_cli_demo_and_backend_check(self):
        self.assertEqual(pf.main(["--demo", "--no-color"]), 0)
        self.assertEqual(pf.main(["--backend-check", "--no-color"]), 0)
        self.assertEqual(pf.main(["--demo", "--call", "Otec", "--no-color"]), 0)

class FakeXmppSocket:
    """Falošný socket: server odpovedá zo skriptu, odoslané si pamätá."""
    def __init__(self, incoming):
        self.incoming = incoming.encode("utf-8")
        self.sent = b""
        self.timeout = None
        self.closed = False
    def settimeout(self, value):
        self.timeout = value
    def sendall(self, data):
        self.sent += data
    def recv(self, size):
        if not self.incoming:
            raise pf.socket.timeout("nič ďalšie nepríde")
        chunk, self.incoming = self.incoming[:37], self.incoming[37:]
        return chunk
    def close(self):
        self.closed = True

def fake_xmpp_server(extra=""):
    stream = ("<stream:stream from='xmpp.kacmar.online' id='s1' "
              "xmlns='jabber:client' xmlns:stream='http://etherx.jabber.org/streams' version='1.0'>")
    return (
        stream
        + "<stream:features><starttls xmlns='urn:ietf:params:xml:ns:xmpp-tls'>"
          "<required/></starttls></stream:features>"
        + "<proceed xmlns='urn:ietf:params:xml:ns:xmpp-tls'/>"
        + stream
        + "<stream:features><mechanisms xmlns='urn:ietf:params:xml:ns:xmpp-sasl'>"
          "<mechanism>PLAIN</mechanism></mechanisms></stream:features>"
        + "<success xmlns='urn:ietf:params:xml:ns:xmpp-sasl'/>"
        + stream
        + "<stream:features><bind xmlns='urn:ietf:params:xml:ns:xmpp-bind'/>"
          "<session xmlns='urn:ietf:params:xml:ns:xmpp-session'/></stream:features>"
        + "<iq type='result' id='bind-1'><bind xmlns='urn:ietf:params:xml:ns:xmpp-bind'>"
          "<jid>pinkfon@xmpp.kacmar.online/pinkchat</jid></bind></iq>"
        + "<iq type='result' id='session-2'/>"
        + extra
    )

class TestXmpp(unittest.TestCase):
    def test_jid_and_sasl(self):
        self.assertEqual(pf.xmpp_parse_jid("matus@xmpp.kacmar.online/pinkchat"),
                         ("matus", "xmpp.kacmar.online", "pinkchat"))
        with self.assertRaises(pf.XmppError):
            pf.xmpp_parse_jid("matus bez zavinaca")
        import base64
        self.assertEqual(base64.b64decode(pf.xmpp_sasl_plain("pinkfon", "tajne")),
                         b"\0pinkfon\0tajne")
    def test_build_and_parse_message_escaping(self):
        xml_text = pf.xmpp_build_message("matus@xmpp.kacmar.online",
                                         "ahoj <Matúš> a spol", "m1")
        self.assertIn("&lt;Matúš&gt;", xml_text)
        msg = pf.xmpp_parse_message(
            "<message from='matus@xmpp.kacmar.online/monal' "
            "to='pinkfon@xmpp.kacmar.online/pinkchat' type='chat' id='x1'>"
            "<body>ľščťžýáíé</body></message>")
        self.assertEqual(msg["body"], "ľščťžýáíé")
        self.assertEqual(msg["from"], "matus@xmpp.kacmar.online/monal")
        self.assertIsNone(pf.xmpp_parse_message("<presence from='a@b.sk'/>"))
    def test_extract_element_stream_and_nested(self):
        buf = ("<stream:stream to='xmpp.kacmar.online'>"
               "<message><body>a &gt; b</body></message><presence/>")
        first, buf = pf.xmpp_extract_element(buf)
        self.assertTrue(first.startswith("<stream:stream"))
        second, buf = pf.xmpp_extract_element(buf)
        self.assertIn("<body>", second)
        third, buf = pf.xmpp_extract_element(buf)
        self.assertEqual(third, "<presence/>")
        self.assertEqual(pf.xmpp_extract_element("<message><body>nedokon"),
                         (None, "<message><body>nedokon"))
    def test_parse_mam_result(self):
        xml_text = ("<message from='pinkfon@xmpp.kacmar.online'>"
                    "<result xmlns='urn:xmpp:mam:2' id='mam1'>"
                    "<forwarded xmlns='urn:xmpp:forward:0'>"
                    "<message from='pinkfon@xmpp.kacmar.online' "
                    "to='matus@xmpp.kacmar.online' type='chat'>"
                    "<body>test z archívu</body></message>"
                    "</forwarded></result></message>")
        row = pf.xmpp_parse_mam_result(xml_text)
        self.assertEqual(row["body"], "test z archívu")
        self.assertEqual(row["mam_id"], "mam1")
    def test_client_login_send_and_listen_mock(self):
        incoming = fake_xmpp_server(
            "<message from='matus@xmpp.kacmar.online/monal' type='chat'>"
            "<body>odpoveď z Monalu</body></message>")
        fake = FakeXmppSocket(incoming)
        tls_hosts = []
        def fake_tls(sock, hostname):
            tls_hosts.append(hostname)
            return sock
        client = pf.XmppClient("pinkfon@xmpp.kacmar.online", "tajne",
                               sock=fake, tls_wrap=fake_tls, timeout=5)
        bound = client.connect()
        self.assertEqual(bound, "pinkfon@xmpp.kacmar.online/pinkchat")
        self.assertEqual(tls_hosts, ["xmpp.kacmar.online"])
        msg_id = client.send_message("matus@xmpp.kacmar.online", "ahoj z pinK.chat")
        self.assertTrue(msg_id.startswith("pinkchat-"))
        got = client.listen(2)
        self.assertEqual([m["body"] for m in got], ["odpoveď z Monalu"])
        sent = fake.sent.decode("utf-8")
        self.assertIn("<starttls", sent)
        self.assertIn("mechanism='PLAIN'", sent)
        self.assertIn("<resource>pinkchat</resource>", sent)
        self.assertIn("<presence>", sent)
        self.assertIn("ahoj z pinK.chat", sent)
        self.assertNotIn("tajne", sent)
        client.close()
        self.assertTrue(fake.closed)
    def test_client_rejects_no_starttls(self):
        stream = ("<stream:stream xmlns='jabber:client' "
                  "xmlns:stream='http://etherx.jabber.org/streams'>"
                  "<stream:features><mechanisms "
                  "xmlns='urn:ietf:params:xml:ns:xmpp-sasl'>"
                  "<mechanism>PLAIN</mechanism></mechanisms></stream:features>")
        client = pf.XmppClient("pinkfon@xmpp.kacmar.online", "tajne",
                               sock=FakeXmppSocket(stream), timeout=5)
        with self.assertRaises(pf.XmppError):
            client.connect()

class FakeSocialTransport:
    """Falošné HTTP: odpovede podľa konca URL, volania si pamätá."""
    def __init__(self, routes):
        self.routes = routes
        self.calls = []
    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, dict(headers), body))
        for suffix, status, data in self.routes:
            if suffix in url:
                return status, data
        return 404, {"error": "neznáma cesta " + url}

class TestBluesky(unittest.TestCase):
    def transport(self):
        return FakeSocialTransport([
            ("plc.directory", 200,
             {"id": "did:plc:matus",
              "service": [{"id": "#atproto_pds",
                           "type": "AtprotoPersonalDataServer",
                           "serviceEndpoint":
                           "https://pds.example.social"}]}),
            ("com.atproto.server.createSession", 200,
             {"accessJwt": "a1", "refreshJwt": "r1",
              "handle": "kacmar.online", "did": "did:plc:matus"}),
            ("com.atproto.identity.resolveHandle", 200,
             {"did": "did:plc:anna"}),
            ("chat.bsky.convo.getConvoForMembers", 200,
             {"convo": {"id": "convo1", "members": [
                 {"did": "did:plc:matus", "handle": "kacmar.online"},
                 {"did": "did:plc:anna", "handle": "anna.example",
                  "displayName": "Anna"}]}}),
            ("chat.bsky.convo.sendMessage", 200,
             {"id": "m1", "text": "ahoj"}),
            ("chat.bsky.convo.listConvos", 200,
             {"convos": [{"id": "convo1", "unreadCount": 2,
                          "members": [
                              {"did": "did:plc:matus",
                               "handle": "kacmar.online"},
                              {"did": "did:plc:anna",
                               "handle": "anna.example",
                               "displayName": "Anna"}],
                          "lastMessage": {"text": "čau"}}]}),
            ("chat.bsky.convo.getMessages", 200,
             {"messages": [
                 {"$type": "chat.bsky.convo.defs#messageView",
                  "id": "m2", "text": "druhá",
                  "sender": {"did": "did:plc:anna"}},
                 {"$type": "chat.bsky.convo.defs#messageView",
                  "id": "m1", "text": "prvá",
                  "sender": {"did": "did:plc:matus"}}]}),
        ])

    def test_login_send_list_history(self):
        fake = self.transport()
        client = pf.BlueskyClient("kacmar.online", app_password="test-password",
                                  transport=fake)
        me = client.login()
        self.assertEqual(me["handle"], "kacmar.online")
        self.assertEqual(client.session["accessJwt"], "a1")
        # Prihlásenie musí ísť na vlastné PDS z DID dokumentu,
        # nie na bsky.social, inak cudzie PDS heslo odmietne.
        self.assertEqual(client.base, "https://pds.example.social")
        self.assertEqual(client.session["pds"],
                         "https://pds.example.social")
        create = [c[1] for c in fake.calls if "createSession" in c[1]]
        self.assertTrue(create[0].startswith(
            "https://pds.example.social/xrpc/"))
        msg = client.send_message("anna.example", "ahoj")
        self.assertEqual(msg["id"], "m1")
        convos = client.list_convos()
        title, last, unread = pf.bsky_convo_title(convos[0], "did:plc:matus")
        self.assertEqual((title, last, unread), ("Anna", "čau", 2))
        rows = client.history("anna.example")
        self.assertEqual([r["text"] for r in rows], ["prvá", "druhá"])
        chat_calls = [c for c in fake.calls if "chat.bsky.convo" in c[1]]
        self.assertTrue(chat_calls)
        for method, url, headers, body in chat_calls:
            self.assertTrue(url.startswith(
                "https://pds.example.social/xrpc/"))
            self.assertEqual(headers.get("atproto-proxy"),
                             "did:web:api.bsky.chat#bsky_chat")
            self.assertEqual(headers.get("Authorization"), "Bearer a1")
        send_body = [c[3] for c in fake.calls
                     if "sendMessage" in c[1]][0].decode("utf-8")
        self.assertIn('"convoId": "convo1"', send_body)
        self.assertIn('"text": "ahoj"', send_body)

    def test_login_without_password_is_honest(self):
        client = pf.BlueskyClient("kacmar.online",
                                  transport=self.transport())
        with self.assertRaises(pf.SocialError) as ctx:
            client.login()
        self.assertIn("--bsky-setup", str(ctx.exception))

    def test_explicit_pds_skips_discovery(self):
        fake = self.transport()
        client = pf.BlueskyClient("kacmar.online", app_password="test-password",
                                  pds="pds.wsoc.example", transport=fake)
        client.login()
        self.assertEqual(client.base, "https://pds.wsoc.example")
        self.assertFalse([c for c in fake.calls
                          if "plc.directory" in c[1]])
        create = [c[1] for c in fake.calls if "createSession" in c[1]]
        self.assertTrue(create[0].startswith(
            "https://pds.wsoc.example/xrpc/"))

    def test_session_pds_is_reused(self):
        fake = FakeSocialTransport([
            ("com.atproto.server.getSession", 200,
             {"handle": "kacmar.online", "did": "did:plc:matus"})])
        client = pf.BlueskyClient(
            "kacmar.online",
            session={"accessJwt": "a1", "did": "did:plc:matus",
                     "pds": "https://pds.example.social"},
            transport=fake)
        client.login()
        self.assertTrue(fake.calls[0][1].startswith(
            "https://pds.example.social/xrpc/"))

    def test_dm_to_self_is_honest(self):
        # Bluesky DM so sebou samým server odmietne, overené
        # naživo 2026-12-27. Klient to má povedať rovno.
        fake = FakeSocialTransport([
            ("com.atproto.identity.resolveHandle", 200,
             {"did": "did:plc:matus"})])
        client = pf.BlueskyClient(
            "kacmar.online",
            session={"accessJwt": "a1", "did": "did:plc:matus",
                     "pds": "https://pds.example.social"},
            transport=fake)
        with self.assertRaises(pf.SocialError) as ctx:
            client.send_message("kacmar.online", "ahoj")
        self.assertIn("so sebou samým nejde", str(ctx.exception))
        self.assertFalse([c for c in fake.calls
                          if "getConvoForMembers" in c[1]])

class TestMastodon(unittest.TestCase):
    def transport(self):
        return FakeSocialTransport([
            ("/api/v1/accounts/verify_credentials", 200,
             {"id": "1", "acct": "matus", "username": "matus"}),
            ("/api/v1/accounts/lookup", 200,
             {"id": "2", "acct": "anna@example.social",
              "username": "anna"}),
            ("/api/v1/accounts/search", 200,
             [{"id": "2", "acct": "anna@example.social",
               "username": "anna"}]),
            ("/api/v1/statuses/9/context", 200,
             {"ancestors": [{"id": "8", "created_at": "2026-12-27T09:00:00Z",
                             "account": {"acct": "anna@example.social"},
                             "content": "<p>prvá</p>"}],
              "descendants": []}),
            ("/api/v1/statuses", 200, {"id": "10"}),
            ("/api/v1/conversations", 200,
             [{"id": "c1", "unread": True,
               "accounts": [{"id": "2", "acct": "anna@example.social"}],
               "last_status": {"id": "9",
                               "created_at": "2026-12-27T09:05:00Z",
                               "account": {"acct": "anna@example.social"},
                               "content": "<p>druhá<br>riadok</p>"}}]),
            ("/api/v1/apps", 200,
             {"client_id": "cid", "client_secret": "csecret"}),
            ("/oauth/token", 200, {"access_token": "tok1"}),
        ])

    def test_verify_send_list_history(self):
        fake = self.transport()
        client = pf.MastodonClient("social.kacmar.online", token="tok",
                                   transport=fake)
        self.assertEqual(client.instance, "https://social.kacmar.online")
        self.assertEqual(client.verify()["acct"], "matus")
        status = client.send_message("@anna@example.social", "ahoj")
        self.assertEqual(status["id"], "10")
        send_body = [c[3] for c in fake.calls
                     if c[0] == "POST" and c[1].endswith("/api/v1/statuses")
                     ][0].decode("utf-8")
        self.assertIn('"visibility": "direct"', send_body)
        self.assertIn("@anna@example.social ahoj", send_body)
        self.assertIn('"in_reply_to_id": "9"', send_body)
        convos = client.list_conversations()
        self.assertTrue(convos[0]["unread"])
        rows = client.history("anna@example.social")
        self.assertEqual([pf.mastodon_status_row(r)[1] for r in rows],
                         ["prvá", "druhá\nriadok"])
        for method, url, headers, body in fake.calls:
            self.assertEqual(headers.get("Authorization"), "Bearer tok")

    def test_local_acct_with_domain_lookup(self):
        # Lokálne konto zadané s doménou konta, search vracia
        # prázdno, lookup ho nájde. Živý prípad GoToSocial
        # social.kacmar.online a matus@kacmar.online.
        fake = FakeSocialTransport([
            ("/api/v1/accounts/lookup", 200,
             {"id": "1", "acct": "matus", "username": "matus"}),
            ("/api/v1/accounts/search", 200, []),
        ])
        client = pf.MastodonClient("social.kacmar.online",
                                   token="<redacted>", transport=fake)
        row = client.search_account("matus@kacmar.online")
        self.assertEqual(row["acct"], "matus")
        self.assertFalse([c for c in fake.calls
                          if "/accounts/search" in c[1]])

    def test_oauth_setup_flow(self):
        fake = self.transport()
        client = pf.MastodonClient(transport=fake)
        app = client.register_app()
        url = client.authorize_url(app["client_id"])
        self.assertIn("https://social.kacmar.online/oauth/authorize?", url)
        self.assertIn("response_type=code", url)
        client.exchange_code(app["client_id"], app["client_secret"], "kod")
        self.assertEqual(client.token, "tok1")

    def test_without_token_is_honest(self):
        client = pf.MastodonClient(transport=self.transport())
        with self.assertRaises(pf.SocialError) as ctx:
            client.verify()
        self.assertIn("--mastodon-setup", str(ctx.exception))

class TestSimplex(unittest.TestCase):
    def transport(self):
        calls = []
        def transport(cmd):
            calls.append(cmd)
            if cmd == "/user":
                return {"type": "activeUser", "user": {
                    "localDisplayName": "pinKchat",
                    "profile": {"displayName": "pinKchat"}}}
            if cmd == "/contacts":
                return {"type": "contactsList", "contacts": [{
                    "contactId": 2, "localDisplayName": "Matus",
                    "profile": {"displayName": "Matus"}}]}
            if cmd in ("/sa", "/c"):
                link = ("https://smp5.simplex.im/a#abc" if cmd == "/sa"
                        else "https://smp4.simplex.im/i#xyz")
                return {"type": "userContactLink", "contactLink": {
                    "connLinkContact": {"connShortLink": link}}}
            return {"type": "cmdOk"}
        transport.calls = calls
        return transport

    def test_frame_masking_and_link_extract(self):
        frame = pf.simplex_ws_frame("ahoj", mask=b"\x01\x02\x03\x04")
        self.assertEqual(frame[0], 0x81)
        self.assertEqual(frame[1], 0x80 | 4)
        self.assertEqual(bytes(b ^ frame[2 + i % 4]
                               for i, b in enumerate(frame[6:])),
                         b"ahoj")
        resp = {"contactLink": {"connLinkInvitation": {
            "connShortLink": "https://smp4.simplex.im/i#xyz"}}}
        self.assertEqual(pf.simplex_extract_link(resp),
                         "https://smp4.simplex.im/i#xyz")
        self.assertEqual(pf.simplex_extract_link({}), "")

    def test_commands_via_transport(self):
        transport = self.transport()
        client = pf.SimplexClient(transport=transport)
        self.assertEqual(client.user()["user"]["localDisplayName"],
                         "pinKchat")
        self.assertEqual(pf.simplex_contact_rows(client.contacts()),
                         [("Matus", 2)])
        self.assertEqual(client.address(),
                         "https://smp5.simplex.im/a#abc")
        self.assertEqual(client.invite(),
                         "https://smp4.simplex.im/i#xyz")
        client.connect("https://smp4.simplex.im/i#xyz")
        client.accept("Matus")
        client.send_message("@Matus", "ahoj")
        self.assertIn("/c https://smp4.simplex.im/i#xyz",
                      transport.calls)
        self.assertIn("/ac Matus", transport.calls)
        self.assertIn("@Matus ahoj", transport.calls)

    def test_event_text_and_honest_errors(self):
        rows = pf.simplex_event_text({"resp": {
            "type": "newChatItems", "chatItems": [{
                "chatInfo": {"contact": {
                    "localDisplayName": "Matus"}},
                "chatItem": {"content": {"msgContent": {
                    "type": "text", "text": "test"}}}}]}})
        self.assertEqual(rows, ["Matus: test"])
        client = pf.SimplexClient(transport=lambda cmd: {"type": "x"})
        with self.assertRaises(pf.SimplexError):
            client.address()
        with self.assertRaises(pf.SimplexError):
            client.connect("")

class TestDelta(unittest.TestCase):
    def transport(self):
        calls = []
        def transport(method, params):
            calls.append((method, params))
            if method == "get_basic_chat_info":
                return {"id": params[1],
                        "name": "Matus" if params[1] == 11 else "Device"}
            return {
                "get_all_account_ids": [1],
                "is_configured": True,
                "get_config": "pinK.chat",
                "get_chat_securejoin_qr_code": "https://i.delta.chat/#abc",
                "get_chatlist_entries": [10, 11],
                "send_msg": 42,
                "get_message_ids": [5, 6],
                "get_messages": {"5": {"text": "ahoj",
                                       "sender": {"id": 11}},
                                 "6": {"text": "cau",
                                       "sender": {"id": 1}}},
                "get_next_event": {"kind": {"type": "IncomingMsg", "chat_id": 11, "msg_id": 5}},
            }.get(method)
        transport.calls = calls
        return transport

    def test_setup_invite_and_check(self):
        transport = self.transport()
        client = pf.DeltaClient(transport=transport)
        self.assertEqual(client.setup(), 1)
        self.assertTrue(client.check()["configured"])
        self.assertEqual(client.invite(), "https://i.delta.chat/#abc")
        methods = [m for m, _ in transport.calls]
        self.assertIn("start_io", methods)

    def test_list_send_history(self):
        client = pf.DeltaClient(transport=self.transport())
        self.assertEqual(pf.delta_chat_rows(client.chats()),
                         [(10, "Device"), (11, "Matus")])
        self.assertEqual(client.send_message("Matus", "ahoj"), 42)
        self.assertEqual(client.history("11"), ["oni: ahoj", "ja: cau"])

    def test_event_text_and_errors(self):
        self.assertEqual(pf.delta_event_text(
            {"kind": {"type": "IncomingMsg", "chat_id": 11, "msg_id": 5}}),
            "IncomingMsg chat 11 správa 5")
        client = pf.DeltaClient(transport=lambda m, p: [] if m == "get_all_account_ids" else None)
        with self.assertRaises(pf.DeltaError):
            client.check()


class TestBriar(unittest.TestCase):
    def transport(self):
        calls = []
        def transport(method, url=None, headers=None, body=None):
            calls.append((method, url, headers or {}, body))
            if method == "listen":
                return {"name": "ConversationMessageReceivedEvent",
                        "data": {"contactId": 1, "text": "test"}}
            path = url.split(":7000", 1)[1]
            if path == "/v1/contacts":
                return 200, [{"contactId": 1,
                              "author": {"name": "Matus"},
                              "connected": True, "unreadCount": 2}]
            if path == "/v1/contacts/add/pending" and method == "GET":
                return 200, [{"pendingContact": {"alias": "Otec"},
                              "state": "waiting_for_connection"}]
            if path == "/v1/contacts/add/link":
                return 200, {"link": "briar://abc123"}
            if path == "/v1/contacts/add/pending":
                return 200, {"pendingContactId": "x", "alias": "Matus"}
            if path == "/v1/messages/1" and method == "GET":
                return 200, [
                    {"local": False, "text": "ahoj", "timestamp": 2},
                    {"local": True, "text": "cau", "timestamp": 1},
                    {"local": False, "text": None, "timestamp": 3}]
            if path == "/v1/messages/1":
                return 200, {}
            return 404, {"error": "not found"}
        transport.calls = calls
        return transport

    def test_check_link_list_and_token_header(self):
        transport = self.transport()
        client = pf.BriarClient(token="tajny-token",
                                transport=transport)
        self.assertEqual(client.check(),
                         {"contacts": 1, "pending": 1})
        self.assertEqual(client.link(), "briar://abc123")
        self.assertEqual(pf.briar_contact_rows(client.contacts()),
                         [(1, "Matus", True, 2)])
        self.assertEqual(pf.briar_pending_rows(client.pending()),
                         [("Otec", "waiting_for_connection")])
        self.assertTrue(all(
            c[2].get("Authorization") == "Bearer tajny-token"
            for c in transport.calls))

    def test_add_send_history_listen(self):
        transport = self.transport()
        client = pf.BriarClient(token="t", transport=transport)
        client.add_pending("briar://xyz", "Matus")
        client.send_message("Matus", "ahoj")
        self.assertEqual(client.history("1"), ["ja: cau", "oni: ahoj"])
        self.assertEqual(client.listen(1), ["kontakt 1: test"])
        posts = [(c[1], c[3]) for c in transport.calls
                 if c[0] == "POST"]
        self.assertIn(b'"alias": "Matus"', posts[0][1])
        self.assertIn(b'"text": "ahoj"', posts[1][1])

    def test_honest_errors(self):
        client = pf.BriarClient(token="t", transport=self.transport())
        with self.assertRaises(pf.BriarError):
            client.add_pending("https://example.com", "Matus")
        with self.assertRaises(pf.BriarError):
            client.add_pending("briar://xyz", "")
        with self.assertRaises(pf.BriarError):
            client.send_message("Neznamy", "ahoj")
        self.assertEqual(pf.briar_event_text(
            {"name": "ContactAddedEvent", "data": {"contactId": 3}}),
            "ContactAddedEvent kontakt 3")


class TestSocialSession(unittest.TestCase):
    def test_session_file_permissions(self):
        import os, stat
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("PINKCHAT_HOME")
            os.environ["PINKCHAT_HOME"] = d
            try:
                path = pf.social_save_session("bsky", {"accessJwt": "x"})
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(pf.social_load_session("bsky"),
                                 {"accessJwt": "x"})
            finally:
                if old is None:
                    os.environ.pop("PINKCHAT_HOME", None)
                else:
                    os.environ["PINKCHAT_HOME"] = old


class TestCalls(unittest.TestCase):
    def test_capabilities_honest(self):
        self.assertEqual(pf.call_capability("delta").pinkchat, "čiastočné")
        self.assertEqual(pf.call_capability("whatsapp").outgoing, "nie")
        self.assertEqual(pf.call_capability("briar").service, "nie")
        with self.assertRaises(pf.CallUnsupported):
            pf.call_capability("telegram")
        text = pf.render_call_capabilities()
        self.assertIn("signal-call-tunnel", text)
        self.assertIn("whatsmeow", text)

    def test_session_duration_stops_and_no_revive(self):
        call = pf.CallSession("Matus", started=100)
        call.connect(now=110)
        call.hangup(now=160)
        self.assertEqual(call.duration(now=9999), "00:50")
        call.connect(now=200)
        self.assertEqual(call.state, "ukončené")

    def test_render_call_no_fake_quality(self):
        text = "\n".join(pf.render_call(pf.CallSession("Matus")))
        self.assertIn("nemeraná", text)
        self.assertIn("nemerané", text)
        self.assertNotIn("84 ms", text)

    def test_lz_string_roundtrip(self):
        for text in ("a", "Hello, world!",
                     '{"type":"offer","sdp":"v=0 m=audio"}' * 30):
            self.assertEqual(
                pf.lz_decompress_base64(pf.lz_compress_base64(text)),
                text)
        session = pf.simplex_session(
            "offer", "v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\n",
            [{"candidate": "candidate:1 1 udp 1 127.0.0.1 9 typ host",
              "sdpMid": "0", "sdpMLineIndex": 0}])
        sdp, candidates = pf.simplex_parse_session(session)
        self.assertIn("m=audio", sdp)
        self.assertEqual(candidates[0]["sdpMid"], "0")

    def test_delta_call_rpc(self):
        calls = []
        def transport(method, params):
            calls.append((method, params))
            return {"get_all_account_ids": [7],
                    "ice_servers": '[{"urls":["stun:x"]}]',
                    "place_outgoing_call": 42}.get(method)
        client = pf.DeltaClient(transport=transport)
        self.assertEqual(client.ice_servers(), [{"urls": ["stun:x"]}])
        client.resolve_chat = lambda target: 5
        self.assertEqual(
            client.place_call("Matus", "v=0 m=audio"), 42)
        client.accept_call(42, "v=0 m=audio")
        client.end_call(42)
        methods = [c[0] for c in calls]
        self.assertIn("place_outgoing_call", methods)
        self.assertIn("accept_incoming_call", methods)
        self.assertIn("end_call", methods)
        place = [c for c in calls if c[0] == "place_outgoing_call"][0]
        self.assertEqual(place[1], [7, 5, "v=0 m=audio", False])
        with self.assertRaises(pf.DeltaError):
            client.place_call("Matus", "bez audia")

    def test_simplex_call_commands(self):
        sent = []
        def transport(cmd):
            sent.append(cmd)
            if cmd == "/contacts":
                return {"type": "contacts", "contacts": [
                    {"contactId": 3,
                     "profile": {"displayName": "Matus_FM"}}]}
            return {"type": "cmdOk"}
        client = pf.SimplexClient(transport=transport)
        self.assertEqual(client.contact_id("Matus_FM"), 3)
        client.call_invite(3)
        self.assertIn("/_call invite @3", sent[-1])
        self.assertIn('"media": "audio"', sent[-1])
        self.assertIn('"encryption": false', sent[-1])
        client.call_reject(3)
        self.assertEqual(sent[-1], "/_call reject @3")
        client.call_end(3)
        self.assertEqual(sent[-1], "/_call end @3")
        event = pf.simplex_call_event(
            {"resp": {"type": "callInvitation",
                      "callInvitation": {"contact": {"contactId": 3}}}})
        self.assertEqual(event["type"], "callInvitation")

    def test_matrix_call_events_and_turn(self):
        def transport(method, path, payload, params):
            if path.endswith("turnServer"):
                return {"uris": ["turn:x"], "username": "u",
                        "password": "p"}
            return {}
        client = pf.MatrixCallClient(token="x", transport=transport)
        self.assertEqual(client.turn_servers(),
                         [{"urls": ["turn:x"], "username": "u",
                           "credential": "p"}])
        events = [
            {"type": "m.call.invite", "_room_id": "!r:x",
             "content": {"call_id": "c1"}},
            {"type": "m.room.message", "_room_id": "!r:x",
             "content": {"call_id": "c1"}},
            {"type": "m.call.hangup", "_room_id": "!r:x",
             "content": {"call_id": "c2"}},
        ]
        found = pf.matrix_call_events(events, "c1", "!r:x")
        self.assertEqual([e["type"] for e in found], ["m.call.invite"])

    def test_helper_missing_is_honest(self):
        helper = pf.WebRtcHelper(path="")
        helper.path = ""
        with self.assertRaises(pf.BackendUnavailable):
            helper.start([])


class FakePnkxSocket:
    def __init__(self, frames):
        self.incoming = b"".join(
            (pf.json.dumps(f) + "\n").encode() for f in frames)
        self.sent = []
        self.timeout = None
    def settimeout(self, value):
        self.timeout = value
    def sendall(self, data):
        self.sent.append(pf.json.loads(data.decode()))
    def recv(self, size):
        if not self.incoming:
            raise pf.socket.timeout("nič ďalšie")
        chunk, self.incoming = self.incoming[:size], self.incoming[size:]
        return chunk
    def close(self):
        pass

class TestMenuAndPnkx(unittest.TestCase):
    def test_menu_all_protocols_without_accounts(self):
        import os
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("PINKCHAT_HOME")
            os.environ["PINKCHAT_HOME"] = d
            try:
                store = pf.Store(Path(d) / "store.json")
                rows = pf.menu_contacts(store, live=False)
            finally:
                if old is None:
                    os.environ.pop("PINKCHAT_HOME", None)
                else:
                    os.environ["PINKCHAT_HOME"] = old
            self.assertEqual([c.protocol for c in rows],
                             pf.PROTOCOL_ORDER)
            self.assertEqual(rows[0].label, "Matúš (PNKX)")
            self.assertEqual(rows[0].action, "setup:pnkx")
            screen = pf.render_contacts(store, contacts=rows)
            self.assertEqual(len(screen), 25)
            self.assertTrue(all(pf.width(x) == 80 for x in screen))

    def test_store_protocol_contacts_same_name(self):
        with tempfile.TemporaryDirectory() as d:
            store = pf.Store(Path(d) / "store.json")
            store.add_contact("Matúš", protocol="pnkx",
                              address="matus@pnkx.kacmar.online")
            store.add_contact("Matúš", protocol="mastodon",
                              address="matus@kacmar.online")
            self.assertEqual(store.find("Matúš", "pnkx").label,
                             "Matúš (PNKX)")
            store.add_message(store.find("Matúš", "pnkx"),
                              pf.Message("ja", "ahoj", "10:00", "doručená"))
            again = pf.Store(Path(d) / "store.json")
            self.assertEqual(
                again.messages_for(again.find("Matúš", "pnkx"))[0].text,
                "ahoj")

    def test_pnkx_register_pow_and_hello_queue(self):
        sock = FakePnkxSocket([
            {"type": "register_challenge", "nonce": "n1",
             "expires": 9999999999, "sig": "sig", "bits": 8},
            {"type": "registered", "token": "tok123"},
        ])
        client = pf.PnkxClient(sock=sock)
        self.assertEqual(client.register("anna"), "tok123")
        counter = sock.sent[1]["counter"]
        digest = pf.hashlib.sha256(f"anna:n1:{counter}".encode()).digest()
        self.assertLessEqual(int.from_bytes(digest, "big").bit_length(),
                             256 - 8)
        sock2 = FakePnkxSocket([
            {"type": "welcome", "name": "matus"},
            {"type": "msg", "from": "snowie", "text": "ahoj"},
            {"type": "presence", "online": ["matus", "snowie"]},
            {"type": "ack", "delivered": True},
        ])
        client2 = pf.PnkxClient(sock=sock2)
        client2.hello("matus", "tok")
        self.assertEqual(client2.queued[0]["text"], "ahoj")
        self.assertEqual(client2.who(), ["matus", "snowie"])
        self.assertTrue(client2.send_message("snowie", "čau")["delivered"])

    def test_pnkx_poll_frames_instant_and_live_session(self):
        # Správa počas otvoreného chatu musí prísť okamžite cez
        # trvalé spojenie, nie až po ďalšom otvorení menu.
        sock = FakePnkxSocket([
            {"type": "welcome", "name": "matus"},
        ])
        client = pf.PnkxClient(sock=sock)
        client.hello("matus", "tok", collect=0)
        self.assertEqual(client.poll_frames(), [])
        sock.incoming += pf.json.dumps(
            {"type": "msg", "from": "snowie", "text": "okamžite"}
        ).encode() + b"\n"
        frames = client.poll_frames()
        self.assertEqual(frames[0]["text"], "okamžite")
        with tempfile.TemporaryDirectory() as d:
            store = pf.Store(Path(d) / "store.json")
            store.add_contact("Snowie", protocol="pnkx",
                              address="snowie@pnkx.kacmar.online")
            live = pf.PnkxLive(store, client=client, account="matus",
                               server="pnkx.kacmar.online")
            sock.incoming += pf.json.dumps(
                {"type": "presence", "online": ["matus", "snowie"]}
            ).encode() + b"\n"
            sock.incoming += pf.json.dumps(
                {"type": "msg", "from": "snowie", "text": "ahoj hneď"}
            ).encode() + b"\n"
            events = live.poll()
            self.assertIn("presence", [k for k, _ in events])
            self.assertIn("msg", [k for k, _ in events])
            contact = store.find("snowie", "pnkx")
            self.assertEqual(contact.unread, 1)
            self.assertEqual(
                store.messages_for(contact)[-1].text, "ahoj hneď")
            # Odoslanie cez tú istú reláciu, ack aktualizuje stav.
            msg = live.send(contact, "odpoveď")
            store.add_message(contact, msg)
            self.assertEqual(sock.sent[-1]["type"], "msg")
            sock.incoming += pf.json.dumps(
                {"type": "ack", "delivered": True}).encode() + b"\n"
            live.poll()
            self.assertEqual(msg.state, "doručená cez PNKX")


class TestLiveHub(unittest.TestCase):
    def test_live_parsers_all_protocols(self):
        signal = pf.live_parse_signal(pf.json.dumps({"envelope": {
            "sourceName": "Anna", "source": "anna.01",
            "dataMessage": {"message": "ahoj hneď"}}}))
        self.assertEqual(signal["text"], "ahoj hneď")
        wa = pf.live_parse_whatsapp(
            "2026-12-27T12:00:00+01:00 od=421900@s.whatsapp.net "
            "chat=421900@s.whatsapp.net vlastna=false text=čau")
        self.assertEqual(wa["text"], "čau")
        matrix = pf.live_parse_matrix(
            {"type": "m.room.message", "sender": "@matus:matrix.example",
             "_room_id": "!room:example",
             "content": {"msgtype": "m.text", "body": "matrix hneď"}},
            own="@pinkchat:example")
        self.assertEqual(matrix["address"], "!room:example")
        self.assertIsNotNone(pf.live_parse_jami(
            "/cx/ring/Ring/ConfigurationManager swarmMessageReceived "
            "('ucet', 'conv1', {})"))
        simplex = pf.live_parse_simplex({"resp": {
            "type": "newChatItems", "chatItems": [{
                "chatInfo": {"contact": {"profile": {
                    "displayName": "Matus_FM"}}},
                "chatItem": {"chatDir": {"type": "directRcv"},
                             "content": {"msgContent": {
                                 "text": "simplex hneď"}}}}]}})
        self.assertEqual(simplex[0]["text"], "simplex hneď")

    def test_live_hub_mastodon_instant_without_refresh(self):
        class FakeMastodon:
            instance = "https://social.example"
            def __init__(self):
                self.calls = 0
            def verify(self):
                return {"acct": "matus"}
            def list_conversations(self, limit=20):
                self.calls += 1
                text = "prvá" if self.calls == 1 else "okamžite nová"
                return [{"accounts": [{"acct": "anna@example"}],
                         "unread": True,
                         "last_status": {
                             "id": str(self.calls),
                             "account": {"acct": "anna@example"},
                             "content": f"<p>{text}</p>"}}]
        import os
        with tempfile.TemporaryDirectory() as d:
            old = {k: os.environ.get(k) for k in (
                "PINKCHAT_HOME", "PINKCHAT_DELTA_ACCOUNTS",
                "PINKCHAT_BRIAR_TOKEN_FILE", "PINKCHAT_XMPP_PASSWORD",
                "PINKCHAT_MATRIX_TOKEN", "PINKCHAT_SIGNAL_ACCOUNT",
                "PINKCHAT_WHATSAPP_LOG", "PINKCHAT_SIMPLEX_HOST")}
            os.environ.update({
                "PINKCHAT_HOME": d,
                "PINKCHAT_DELTA_ACCOUNTS": str(Path(d) / "delta"),
                "PINKCHAT_BRIAR_TOKEN_FILE": str(Path(d) / "briar"),
                "PINKCHAT_XMPP_PASSWORD": "",
                "PINKCHAT_MATRIX_TOKEN": "",
                "PINKCHAT_SIGNAL_ACCOUNT": "",
                "PINKCHAT_WHATSAPP_LOG": "",
                "PINKCHAT_SIMPLEX_HOST": ""})
            try:
                store = pf.Store(Path(d) / "store.json")
                hub = pf.LiveHub(store, poll_interval=0.05,
                                 clients={"mastodon": FakeMastodon()})
                hub.start()
                try:
                    self.assertEqual(set(hub.status),
                                     set(pf.PROTOCOL_ORDER))
                    self.assertIn("počúva", hub.status["mastodon"])
                    deadline = time.time() + 3
                    events = []
                    while time.time() < deadline and not events:
                        events = [e for e in hub.poll()
                                  if e.get("text") == "okamžite nová"]
                        time.sleep(0.02)
                    self.assertTrue(events)
                    self.assertEqual(events[0]["protocol"], "mastodon")
                finally:
                    hub.close()
            finally:
                for k, v in old.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

if __name__ == "__main__":
    unittest.main()
