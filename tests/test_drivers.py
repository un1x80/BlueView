"""Driver aggiuntivi in una cartella (drivers.d/<nome>/): caricamento, controllo della versione, traduzioni, agganci."""
import _env  # noqa: F401
import unittest

import drivers as DRV
import i18n as I


class FolderDrivers(unittest.TestCase):
    def test_loaded_with_own_modules(self):
        self.assertIn("prova", DRV.AVAILABLE)
        self.assertEqual(DRV.AVAILABLE["prova"].DEFAULT_WAN_IF, "wan0")          # modulo della cartella importato per nome
        self.assertEqual(DRV.caps("prova")["version"], "1.2.3")
        self.assertTrue(DRV.caps("prova")["installed"])
        self.assertIn("firewallo", DRV.AVAILABLE)                                 # quelli di serie restano

    def test_version_check(self):
        self.assertNotIn("futuro", DRV.AVAILABLE)
        c = DRV.caps("futuro")
        self.assertFalse(c["installed"])
        self.assertIn("99.0.0", c["error"])

    def test_missing_driver(self):
        self.assertEqual(DRV.caps("inesistente"), {"installed": False, "label": "inesistente", "error": ""})

    def test_inspect_hook(self):
        fw = {"type": "prova"}
        self.assertTrue(DRV.inspect(fw, {"log_type": "Prova"}, None, "", 0, lambda ip: True, None))
        self.assertFalse(DRV.inspect(fw, {"log_type": "Firewall"}, None, "", 0, lambda ip: True, None))
        self.assertFalse(DRV.inspect({"type": "firewallo"}, {"log_type": "Prova"}, None, "", 0, lambda ip: True, None))

    def test_driver_translations(self):
        I.load(DRV.lang_files())
        I.lang_var.set("en")
        try: self.assertEqual(I._("Testo del driver di prova"), "Test driver text")
        finally: I.lang_var.set("it")

    def test_api_facoltativa(self):
        import fleet as F
        base = {"api_user": "", "api_pass": "", "api_token": "", "demo": ""}
        self.assertFalse(F.has_api(base))                                   # senza credenziali: niente pagina Configurazione
        self.assertTrue(F.has_api({**base, "api_token": "x"}))               # basta un token
        self.assertTrue(F.has_api({**base, "api_user": "u", "api_pass": "p"}))
        self.assertFalse(F.has_api({**base, "api_user": "u"}))

    def test_demo_per_driver(self):
        import fleet as F
        self.assertIn("prova", DRV.demos())
        self.assertEqual(F.demo_type({"demo": "sede-prova"}), "prova")            # senza type: il driver che ha quel profilo
        self.assertEqual(F.demo_type({"type": "prova", "demo": "altro"}), "prova")
        self.assertIsNone(F.demo_type({"type": "firewallo", "demo": "x"}))         # firewallo non ha una demo

    def test_version_compare(self):
        self.assertLess(DRV._ver("0.2.0"), DRV._ver("0.10.0"))
        self.assertEqual(DRV._ver("1.2"), (1, 2, 0))


if __name__ == "__main__":
    unittest.main()
