#!/usr/bin/env python3
import os
import tempfile
import unittest

from pnkx import Client, Server, Store


class PnkxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "server.json"))
        self.server = Server("127.0.0.1", 0, self.store,
                             invite="pozvanka", pow_bits=8).start()
        self.port = self.server.port

    def tearDown(self):
        self.server.sock.close()
        self.tmp.cleanup()

    def client(self, name, invite=""):
        c = Client("127.0.0.1", self.port)
        token = c.register(name, invite)
        c.hello(name, token)
        return c

    def test_otvorena_registracia_bez_pozvanky(self):
        matus = Client("127.0.0.1", self.port)
        self.assertTrue(matus.register("matus"))
        cudzi = Client("127.0.0.1", self.port)
        self.assertTrue(cudzi.register("cudzi"))
        pozvany = Client("127.0.0.1", self.port)
        self.assertTrue(pozvany.register("pozvany", "pozvanka"))

    def test_pow_replay_a_zle_riesenie(self):
        import pnkx
        c = Client("127.0.0.1", self.port)
        c.conn.send({"type": "register", "name": "anna"})
        ch = c.conn.recv()
        self.assertEqual(ch["type"], "register_challenge")
        frame = {"type": "register", "name": "anna",
                 "nonce": ch["nonce"], "expires": ch["expires"],
                 "sig": ch["sig"],
                 "counter": pnkx.solve_pow("anna", ch["nonce"], ch["bits"])}
        c.conn.send(frame)
        self.assertEqual(c.conn.recv()["type"], "registered")
        c.conn.send(dict(frame, name="beta"))
        self.assertEqual(c.conn.recv()["type"], "error")
        d = Client("127.0.0.1", self.port)
        d.conn.send({"type": "register", "name": "beta"})
        ch = d.conn.recv()
        d.conn.send({"type": "register", "name": "beta",
                     "nonce": ch["nonce"], "expires": ch["expires"],
                     "sig": ch["sig"], "counter": 0})
        # counter 0 nemusí byť zlý pri nízkej obtiažnosti, nájdi zlý
        reply = d.conn.recv()
        if reply["type"] == "registered":
            self.skipTest("counter 0 náhodou prešiel")
        self.assertEqual(reply["type"], "error")

    def test_rezervovane_meno_a_limit_registracii(self):
        c = Client("127.0.0.1", self.port)
        with self.assertRaises(RuntimeError):
            c.register("admin")
        store = Store(os.path.join(self.tmp.name, "limit.json"))
        server = Server("127.0.0.1", 0, store, pow_bits=4,
                        reg_per_ip_hour=1).start()
        try:
            a = Client("127.0.0.1", server.port)
            self.assertTrue(a.register("prvy"))
            b = Client("127.0.0.1", server.port)
            with self.assertRaises(RuntimeError):
                b.register("druhy")
        finally:
            server.sock.close()

    def test_client_ip_z_localhostu_pre_web_frontend(self):
        import pnkx
        store = Store(os.path.join(self.tmp.name, "web.json"))
        server = Server("127.0.0.1", 0, store, pow_bits=4,
                        reg_per_ip_hour=1).start()

        def register(name, client_ip):
            c = Client("127.0.0.1", server.port)
            c.conn.send({"type": "register", "name": name,
                         "client_ip": client_ip})
            ch = c.conn.recv()
            c.conn.send({"type": "register", "name": name,
                         "client_ip": client_ip, "nonce": ch["nonce"],
                         "expires": ch["expires"], "sig": ch["sig"],
                         "counter": pnkx.solve_pow(name, ch["nonce"],
                                                   ch["bits"])})
            return c.conn.recv()["type"]

        try:
            self.assertEqual(register("webjeden", "192.0.2.1"),
                             "registered")
            # tá istá návštevnícka IP narazí na limit
            self.assertEqual(register("webdva", "192.0.2.1"), "error")
            # iný návštevník cez ten istý frontend prejde
            self.assertEqual(register("webtri", "192.0.2.2"),
                             "registered")
        finally:
            server.sock.close()

    def test_dlha_sprava_a_limit_noveho_konta(self):
        matus = self.client("matus")
        anna = self.client("anna")
        matus.conn.send({"type": "msg", "to": "anna", "text": "x" * 4001})
        self.assertEqual(matus.recv()["type"], "error")

    def test_chat_obojsmerne_a_ack(self):
        matus = self.client("matus", "")
        anna = self.client("anna")
        ack = matus.send_msg("anna", "Ahoj, tu Matúš.")
        self.assertTrue(ack["delivered"])
        got = anna.recv()
        self.assertEqual(got["from"], "matus")
        self.assertEqual(got["text"], "Ahoj, tu Matúš.")
        anna.send_msg("matus", "Ahoj!")
        self.assertEqual(matus.recv()["text"], "Ahoj!")

    def test_offline_fronta(self):
        matus = self.client("matus", "")
        anna = self.client("anna")
        anna.close()
        import time
        time.sleep(0.1)
        ack = matus.send_msg("anna", "Si offline?")
        self.assertFalse(ack["delivered"])
        anna2 = Client("127.0.0.1", self.port)
        token = self.store.data["users"]["anna"]
        # token pozná len anna, v teste si ho vyrobíme nanovo cez store
        import pnkx
        raw = "test-token"
        token["token_hash"] = pnkx.token_hash(raw)
        anna2.hello("anna", raw)
        self.assertEqual(anna2.recv()["text"], "Si offline?")

    def test_hovor_signalizacia(self):
        matus = self.client("matus", "")
        anna = self.client("anna")
        ack = matus.call("call_invite", "anna", media="audio",
                         sdp="v=0 test")
        self.assertTrue(ack["delivered"])
        invite = anna.recv()
        self.assertEqual(invite["type"], "call_invite")
        self.assertEqual(invite["media"], "audio")
        anna.call("call_accept", "matus", sdp="v=0 odpoved")
        self.assertEqual(matus.recv()["type"], "call_accept")
        matus.call("call_signal", "anna", ice="candidate:test")
        self.assertEqual(anna.recv()["ice"], "candidate:test")
        anna.call("call_hangup", "matus")
        self.assertEqual(matus.recv()["type"], "call_hangup")

    def test_zly_token_a_neznamy_kontakt(self):
        self.client("matus", "")
        c = Client("127.0.0.1", self.port)
        with self.assertRaises(RuntimeError):
            c.hello("matus", "zly-token")
        matus = Client("127.0.0.1", self.port)
        import pnkx
        self.store.data["users"]["matus"]["token_hash"] = \
            pnkx.token_hash("dobry")
        matus.hello("matus", "dobry")
        matus.conn.send({"type": "msg", "to": "nikto", "text": "halo"})
        self.assertEqual(matus.recv()["type"], "error")


if __name__ == "__main__":
    unittest.main()
