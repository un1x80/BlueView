"""Pagina Gestione: aggiungere un firewall scrive firewalls.json (con copia di sicurezza) e lo rende attivo subito."""
import _env  # noqa: F401  (prima di tutto)
import json, os, shutil, unittest
import fleet as F
import manage as M
import app as A


class Aggiungi(unittest.TestCase):
    def setUp(self):
        self.orig = F.PATH
        F.PATH = os.path.join(os.environ["BV_TEST_TMP"], "firewalls.gestione.json")
        shutil.copy(self.orig, F.PATH)
        F.reload()

    def tearDown(self):
        F.PATH = self.orig
        F.reload()

    def test_errori(self):
        _r, err = M.build({"name": "", "site": "", "host": "non valido!", "wan_if": "eth0; rm", "api_token_env": "minuscolo"})
        self.assertEqual(set(err) >= {"name", "site", "host", "wan_if"}, True)
        _r, err = M.build({"name": "X", "site": "S", "host": "10.0.0.1"})          # i log da 10.0.0.1 sono già di fw1
        self.assertIn("syslog_from", err)
        _r, err = M.build({"name": "X", "site": "S", "host": "10.5.5.5", "type": "inesistente"})
        self.assertIn("type", err)
        _r, err = M.build({"name": "<script>", "site": "S", "host": "10.5.5.5"})
        self.assertIn("name", err)

    def test_aggiunge_e_attiva(self):
        F.unknown["10.5.5.5"] = {"first": 1, "last": 2, "serial": "", "name": "", "model": "", "vendor": "firewallo", "n": 3}
        r, err = M.add({"name": "Firewall Perugia è", "tenant": "Nuovo cliente", "site": "Perugia", "city": "Perugia",
                        "host": "10.5.5.5", "wan_if": "ppp0  eth1", "api_token_env": "NON_USATA"})
        self.assertEqual(err, {})
        self.assertEqual(r["id"], "firewall-perugia-e")
        self.assertNotIn("api_token_env", r)                       # firewallo non ha API: il campo non si scrive
        self.assertEqual(r["wan_if"], "ppp0 eth1")
        self.assertIn("firewall-perugia-e", F.BY_ID)                 # attivo senza riavviare
        self.assertEqual(F.fw_of({"sender": "10.5.5.5"}), "firewall-perugia-e")
        self.assertNotIn("10.5.5.5", F.unknown)                      # non è più in attesa
        self.assertIn("bad id!", [x.get("id") for x in F.read_raw()])  # le altre voci restano com'erano
        self.assertTrue(any(n.startswith("firewalls-") for n in os.listdir(F.BACKUP_DIR)))
        A.live["firewall-perugia-e"]                                  # lo stato dal vivo nasce al primo uso
        r2, _e = M.add({"name": "Firewall Perugia è", "site": "Perugia", "host": "10.5.5.6"})
        self.assertEqual(r2["id"], "firewall-perugia-e-2")
        with open(F.PATH) as f:
            self.assertIsInstance(json.load(f), dict)
        self.assertIn({"tenant": "Nuovo cliente", "sites": [{"site": "Perugia", "city": "Perugia",
                       "fws": [{"id": "firewall-perugia-e", "name": "Firewall Perugia è", "type": "firewallo", "host": "10.5.5.5", "demo": False}]}]},
                      M.tree())

    def test_modifica_sposta_elimina(self):
        r, _e = M.add({"name": "Uno", "tenant": "Cliente A", "site": "Roma", "city": "Roma", "host": "10.6.6.1", "wan_if": "ppp0"})
        raw = F.read_raw(); raw[-1]["embed_key_env"] = "UNO_EMBED"; raw[-1]["silent_min"] = 5; F.save_raw(raw); F.reload()
        f = M.form_of(r["id"])
        self.assertEqual((f["host"], f["wan_if"], f["tenant"]), ("10.6.6.1", "ppp0", "Cliente A"))
        n, err = M.update(r["id"], {**f, "name": "Uno bis", "site": "Milano", "city": "Milano", "syslog_from": "10.6.6.1 10.6.6.2"})
        self.assertEqual(err, {})
        x = next(x for x in F.read_raw() if x["id"] == r["id"])
        self.assertEqual((x["name"], x["site"], x["syslog_from"], x["embed_key_env"], x["silent_min"]),
                         ("Uno bis", "Milano", ["10.6.6.1", "10.6.6.2"], "UNO_EMBED", 5))   # il resto della voce resta
        self.assertEqual(F.fw_of({"sender": "10.6.6.2"}), r["id"])
        _n, err = M.update(r["id"], {**f, "host": "10.0.0.1", "syslog_from": ""})            # log già di fw1
        self.assertIn("syslog_from", err)
        k, err = M.rename_group({"tenant": "Cliente A", "new": "Cliente B"})
        self.assertEqual((k, err), (1, {}))
        k, err = M.rename_group({"tenant": "Cliente B", "site": "Milano", "new": "Torino", "new_tenant": "Cliente C", "city": "Torino"})
        self.assertEqual((k, err), (1, {}))
        self.assertEqual((F.BY_ID[r["id"]]["tenant"], F.BY_ID[r["id"]]["site"], F.BY_ID[r["id"]]["city"]), ("Cliente C", "Torino", "Torino"))
        _k, err = M.rename_group({"tenant": "Cliente C", "site": "Torino", "new": "<b>"})
        self.assertIn("new", err)
        ok, err = M.remove(r["id"])
        self.assertTrue(ok)
        self.assertNotIn(r["id"], F.BY_ID)
        self.assertIsNone(F.fw_of({"sender": "10.6.6.2"}))
        self.assertIn("bad id!", [x.get("id") for x in F.read_raw()])
        self.assertEqual(M.remove(r["id"])[0], False)

    def test_passi(self):
        s = M.setup_steps({"type": "firewallo", "host": "10.5.5.5"}, "192.0.2.108")
        self.assertIn('target="192.0.2.108"', s[0]["code"])
        self.assertIn("--web.listen-address=10.5.5.5:9100", s[1]["code"])


if __name__ == "__main__":
    unittest.main()
