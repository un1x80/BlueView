"""Applicazioni collegate (/pair): controlli della richiesta, chiavi salvate (600), origini ammesse per la cornice."""
import _env  # noqa: F401  (prima di tutto)
import os, stat, unittest
import pairing as P
import app as A

FWS = [{"id": "fw1", "host": "10.0.0.1", "senders": ["10.0.0.1"]}, {"id": "fw2", "host": "10.0.0.2", "senders": ["192.0.2.2"]}]
OK = {"v": "1", "app": "Firewebbo", "origin": "http://127.0.0.1:8090", "back": "http://127.0.0.1:8090/blueview/ritorno",
      "state": "s" * 24, "host": "192.0.2.2"}


class Richiesta(unittest.TestCase):
    def test_valida(self):
        d, err = P.check(OK, FWS)
        self.assertEqual(err, [])
        self.assertEqual((d["origin"], d["match"], d["plain_http"]), ("http://127.0.0.1:8090", "fw2", False))

    def test_rifiutate(self):
        for k, v in (("back", "http://altro.example/x"), ("back", "http://127.0.0.1:8091/x"), ("origin", "javascript:alert(1)"),
                     ("origin", "http://u:p@127.0.0.1:8090"), ("origin", "http://127.0.0.1:8090/percorso"), ("state", "corto"),
                     ("v", "2"), ("app", ""), ("back", "http://127.0.0.1:8090/x#frammento")):
            _d, err = P.check({**OK, k: v}, FWS)
            self.assertTrue(err, f"{k}={v} doveva essere rifiutato")

    def test_http_non_locale(self):
        d, err = P.check({**OK, "origin": "http://fw.example", "back": "http://fw.example/r"}, FWS)
        self.assertEqual((err, d["plain_http"]), ([], True))


class Chiavi(unittest.TestCase):
    def tearDown(self):
        for p in P.public(): P.remove(p["fw"], p["origin"])

    def test_aggiungi_e_togli(self):
        k1 = P.add("fw1", "http://127.0.0.1:8090", "Firewebbo", "admin")
        k2 = P.add("fw1", "http://localhost:8090", "Firewebbo", "admin")      # un'altra origine: si aggiunge
        self.assertGreaterEqual(len(k1), 43)
        self.assertEqual(sorted(P.keys_for("fw1")), sorted([k1, k2]))
        self.assertEqual(stat.S_IMODE(os.stat(P.PATH).st_mode), 0o600)
        self.assertNotIn("key", P.public()[0])
        self.assertIn("http://localhost:8090", A.frame_origins())
        k3 = P.add("fw1", "http://127.0.0.1:8090", "Firewebbo")                # stessa coppia: sostituisce
        self.assertEqual(sorted(P.keys_for("fw1")), sorted([k2, k3]))
        self.assertTrue(P.remove("fw1", "http://localhost:8090"))
        self.assertEqual(P.keys_for("fw1"), [k3])
        self.assertTrue(P.redirect("http://h/r", "s" * 20, id="fw1", key=k3).startswith("http://h/r#v=1&state="))


if __name__ == "__main__":
    unittest.main()
