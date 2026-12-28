"""Elenco firewall, normalizzazione dei log, filtri porta/zona, driver firewallo, firewall che non è un dispositivo, allarmi."""
import _env  # noqa: F401  (prima di tutto)
import unittest
from aiohttp import web

import fleet as F
import app as A
import devices as D
import security as S
import zones as Z
import drivers.firewallo as FWL


class Fleet(unittest.TestCase):
    def test_load(self):
        self.assertEqual([f["id"] for f in F.FWS], ["fw1", "fw2", "solo"])        # id non valido ignorato
        fw1 = F.BY_ID["fw1"]
        self.assertEqual(fw1["type"], "firewallo")
        self.assertEqual(fw1["wan_ifs"], ["ppp0", "eth1"])
        self.assertEqual(fw1["senders"], ["10.0.0.1"])                             # syslog_from di default = host
        self.assertEqual(F.BY_ID["fw2"]["senders"], ["192.0.2.2"])
        self.assertEqual(F.BY_ID["fw2"]["silent_min"], 0)

    def test_fw_of(self):
        self.assertEqual(F.fw_of({"sender": "10.0.0.1"}), "fw1")
        self.assertEqual(F.fw_of({"device_serial_id": "SER-2", "sender": "1.2.3.4"}), "fw2")   # il seriale vince sul mittente
        self.assertIsNone(F.fw_of({"sender": "203.0.113.9"}, 100))
        self.assertIn("203.0.113.9", F.unknown)

    def test_sel(self):
        s = F.sel(F.BY_ID["fw2"], ', log_subtype="Denied"')
        self.assertTrue(s.startswith('{job="firewallo", log_subtype="Denied", fwkey=~`(SER\\-2|192\\.0\\.2\\.2)?`}'), s)
        self.assertIn('"(sender|device_serial_id)":"(', s)


class Normalize(unittest.TestCase):
    def ev(self, **k):
        e = {"log_type": "Firewall", "log_subtype": "Allowed", "src_ip": "192.168.1.10", "dst_ip": "8.8.8.8", "dst_port": "443", "protocol": "TCP"}
        e.update(k); return e

    def test_direction(self):
        self.assertEqual(A.normalize(self.ev())["dir"], "out")
        f = A.normalize(self.ev(src_ip="203.0.113.5", dst_ip="192.168.1.10"))
        self.assertEqual((f["dir"], f["host"], f["remote"]), ("in", "192.168.1.10", "203.0.113.5"))
        self.assertEqual(A.normalize(self.ev(dst_ip="192.168.2.20"))["dir"], "lan")
        self.assertEqual(A.normalize(self.ev(src_ip="203.0.113.5", dst_ip="198.51.100.1"))["dir"], "fw")
        self.assertIsNone(A.normalize(self.ev(dst_ip="")))

    def test_denied(self):
        for sub in ("Denied", "drop", "REJECT"):
            self.assertTrue(A.normalize(self.ev(log_subtype=sub))["denied"], sub)
        self.assertFalse(A.normalize(self.ev())["denied"])

    def test_cumulative_bytes(self):
        """Byte cumulativi per con_id (senza bytes_delta) -> si conta solo la differenza; Stop chiude la connessione."""
        st = {}
        a = A.normalize(self.ev(con_id="7", con_event="Start", bytes_sent="100", bytes_received="1000"), 1, st)
        b = A.normalize(self.ev(con_id="7", con_event="Interim", bytes_sent="150", bytes_received="4000"), 2, st)
        c = A.normalize(self.ev(con_id="7", con_event="Stop", bytes_sent="150", bytes_received="5000"), 3, st)
        self.assertEqual([(x["up"], x["down"]) for x in (a, b, c)], [(100, 1000), (50, 3000), (0, 1000)])
        self.assertNotIn("7", st)
        self.assertTrue(a["new"]); self.assertFalse(b["new"])

    def test_delta_bytes(self):
        """firewallo: bytes_delta="1" = byte già non cumulativi."""
        st = {}
        for _ in range(2):
            f = A.normalize(self.ev(con_id="9", bytes_delta="1", bytes_sent="10", bytes_received="20"), 1, st)
            self.assertEqual((f["up"], f["down"]), (10, 20))


class Filters(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(A.parse_flt({"port": "443,8000-8100,ssh", "proto": "tcp"}), (((443, 443), (8000, 8100), (22, 22)), "TCP", ""))
        self.assertIsNone(A.parse_flt({}))
        for bad in ({"port": "70000"}, {"port": "abc"}, {"zone": "LAN; drop"}):
            with self.assertRaises(web.HTTPBadRequest): A.parse_flt(bad)
        self.assertEqual(A.parse_flt({"zone": "lan2wan"}), ((), "", "lan2wan"))

    def test_only_some_firewalls(self):
        self.assertIsNone(A.parse_flt({"port": "22", "pffws": "fw2"}, "fw1"))           # il filtro vale solo per fw2
        self.assertIsNotNone(A.parse_flt({"port": "22", "pffws": "fw2"}, "fw2"))

    def test_match(self):
        flt = A.parse_flt({"port": "443", "proto": "tcp"})
        self.assertTrue(A.flt_match(flt, {"dport": "443", "proto": "TCP"}))
        self.assertFalse(A.flt_match(flt, {"dport": "80", "proto": "TCP"}))
        self.assertFalse(A.flt_match(flt, {"dport": "443", "proto": "UDP"}))
        z = A.parse_flt({"zone": "lan2wan"})
        self.assertTrue(A.flt_match(z, {"chain": "lan2wan"})); self.assertFalse(A.flt_match(z, {"chain": "wan2lan"}))
        z = A.parse_flt({"zone": "dmz/eth2"})
        self.assertTrue(A.flt_match(z, {"hz": "dmz", "hd": "eth2"})); self.assertFalse(A.flt_match(z, {"hz": "dmz", "hd": "eth3"}))

    def test_logql(self):
        self.assertEqual(A.flt_logql(None), "")
        self.assertEqual(A.flt_logql(A.parse_flt({"zone": "lan2wan"})), ' | chain="lan2wan"')
        q = A.flt_logql(A.parse_flt({"port": "8000-8100", "proto": "udp"}))
        self.assertIn('(fport>=8000 and fport<=8100)', q); self.assertIn('fproto=~"(?i)UDP"', q); self.assertTrue(q.endswith('| __error__=""'))


class DriverFirewallo(unittest.TestCase):
    def test_wan_mac(self):
        ev = {"src_mac_if": "ppp0"}; FWL.prepare(ev, F.BY_ID["fw1"]); self.assertEqual(ev.get("src_zone_type"), "WAN")
        ev = {"src_mac_if": "eth0"}; FWL.prepare(ev, F.BY_ID["fw1"]); self.assertNotIn("src_zone_type", ev)

    def test_queries(self):
        q = FWL.queries(F.BY_ID["fw1"], 'instance="10.0.0.1"')
        for k in ("cpu", "mem", "wan_in", "wan_out", "up", "if_in"): self.assertIn(k, q)
        self.assertIn('device=~"ppp0|eth1"', q["wan_in"])
        name, entry = FWL.prom_target(F.BY_ID["fw1"])
        self.assertEqual((name, entry["targets"], entry["labels"]["instance"]), ("node.json", ["10.0.0.1:9100"], "10.0.0.1"))


class SelfNotDevice(unittest.TestCase):
    """Il traffico del firewall stesso (es. aggiornamenti, DNS) non deve creare un 'dispositivo'."""
    def test_management_ip(self):
        self.assertTrue(A.is_self("fw1", "10.0.0.1"))
        self.assertTrue(A.is_self("fw2", "192.0.2.2"))
        self.assertFalse(A.is_self("fw1", "10.0.0.50"))

    def test_zone_map_ip(self):
        Z._nets["fw1"] = []; Z._own["fw1"] = {"10.63.30.69": "ppp0"}; Z._cache.clear()
        try: self.assertTrue(A.is_self("fw1", "10.63.30.69"))
        finally: Z._nets.pop("fw1"); Z._own.pop("fw1"); Z._cache.clear()

    def test_process_skips_self(self):
        D.flush()
        ev = {"sender": "10.0.0.1", "log_type": "Firewall", "log_subtype": "Allowed", "src_ip": "10.0.0.1", "dst_ip": "1.1.1.1",
              "dst_port": "53", "protocol": "UDP", "bytes_delta": "1", "bytes_sent": "60", "bytes_received": "120"}
        A.process([ev, dict(ev, src_ip="10.0.0.77")], 1000.0)
        keys = {k[0] for k in D.pend_usage}
        self.assertNotIn(D.pkey("fw1", "10.0.0.1"), keys)
        self.assertIn(D.pkey("fw1", "10.0.0.77"), keys)
        D.flush()


    def test_own_blocked_packets_are_not_attacks(self):
        """NTP del firewall verso internet bloccato dalle sue regole: non è un attacco (Globo, Attacchi)."""
        Z._nets["fw1"] = []; Z._own["fw1"] = {"203.0.113.44": "ppp0"}; Z._cache.clear()
        try:
            base = {"sender": "10.0.0.1", "log_type": "Firewall", "log_subtype": "Denied", "dst_port": "123", "protocol": "UDP", "bytes_delta": "1"}
            n = len(A.live["fw1"].attacks)
            A.process([dict(base, src_ip="203.0.113.44", dst_ip="198.51.100.34"),          # il firewall stesso
                       dict(base, src_ip="198.51.100.212", dst_ip="203.0.113.44", dst_port="23")], 2000.0)   # attacco vero
            self.assertEqual([a["ip"] for a in list(A.live["fw1"].attacks)[n:]], ["198.51.100.212"])
            q = A.from_outside(F.BY_ID["fw1"])
            self.assertIn('sz!="fw"', q); self.assertIn("203\\.0\\.113\\.44", q); self.assertIn("10\\.0\\.0\\.1", q)
        finally:
            Z._nets.pop("fw1"); Z._own.pop("fw1"); Z._cache.clear()


class LearnHostname(unittest.TestCase):
    def test_hostname_from_traffic(self):
        ev = {"log_type": "Firewall", "src_ip": "10.9.9.9", "src_mac": "02:00:00:00:09:09", "src_hostname": "PC-UFFICIO"}
        D.learn(ev, 1000.0, F.DEFAULT)
        self.assertEqual(D.dev["02:00:00:00:09:09"]["hostname"], "PC-UFFICIO")
        D.learn(dict(ev, src_hostname="unknown"), 1001.0, F.DEFAULT)      # i valori vuoti non cancellano il nome
        self.assertEqual(D.dev["02:00:00:00:09:09"]["hostname"], "PC-UFFICIO")
        D.learn(dict(ev, src_mac="02:00:00:00:09:0a", src_zone_type="WAN"), 1002.0, F.DEFAULT)   # MAC su una WAN: non è un dispositivo
        self.assertNotIn("02:00:00:00:09:0a", D.dev)


class EmbedScope(unittest.TestCase):
    def test_only_its_firewall(self):
        import app
        from aiohttp.test_utils import make_mocked_request as R
        ok = lambda url: app.embed_ok(R("GET", url), "fw1")
        self.assertTrue(ok("/api/status?fw=fw1")); self.assertTrue(ok("/api/alerts?fws=fw1")); self.assertTrue(ok("/api/firewalls"))
        self.assertTrue(ok("/static/app.css")); self.assertTrue(ok("/ws?fw=fw1"))
        self.assertFalse(ok("/api/status?fw=fw2")); self.assertFalse(ok("/api/alerts?fws=fw1,fw2"))
        self.assertFalse(ok("/api/alerts?tenant=Cliente")); self.assertFalse(ok("/api/status"))        # senza fw: varrebbe il primo
        self.assertFalse(ok("/api/tenant?t=Cliente")); self.assertFalse(ok("/api/backup")); self.assertFalse(ok("/api/maint"))


class ServiceMap(unittest.TestCase):
    def test_aggregation(self):
        import app
        R = lambda n, **m: {"metric": m, "value": [0, str(n)]}
        out = app.services_map([
            R(10, s="shop/web", sz="shop", d="shop/db", dz="shop", p="5432", sub="Allowed"),
            R(3, s="shop/web", sz="shop", d="shop/db", dz="shop", p="5432", sub="Denied", r="POLICY_DENIED"),
            R(5, s="mkt/report", sz="mkt", d="shop/db", dz="shop", p="5432", sub="Denied", r="POLICY_DENIED"),
            R(2, s="shop/web", sz="shop", d="internet", dz="WAN", p="443", sub="Allowed"),
            R(1, s="x", sz="", d="x", dz="", p="1", sub="Allowed"),             # verso se stesso: ignorato
        ])
        nodes = {n["id"]: n for n in out["nodes"]}
        self.assertEqual(set(nodes), {"shop/web", "shop/db", "mkt/report", "internet"})
        self.assertEqual(nodes["internet"]["group"], "internet")
        self.assertEqual((nodes["shop/db"]["in"], nodes["shop/db"]["denied_in"]), (10, 8))
        e = next(e for e in out["edges"] if e["src"] == "shop/web" and e["dst"] == "shop/db")
        self.assertEqual((e["allowed"], e["denied"], e["ports"][0]["port"], e["rules"][0]["rule"]), (10, 3, "5432", "POLICY_DENIED"))
        order = [(e["src"], e["dst"]) for e in out["edges"]]
        self.assertLess(order.index(("mkt/report", "shop/db")), order.index(("shop/web", "internet")))    # i blocchi pesano di più


class Alerts(unittest.TestCase):
    def test_dedup_and_id(self):
        a = S._raise("prova", S.LOW, 5000, "titolo", "d1", ip="10.0.0.5", fw="fw1")
        b = S._raise("prova", S.LOW, 5100, "titolo", "d2", ip="10.0.0.5", fw="fw1")
        c = S._raise("prova", S.LOW, 5100, "titolo", "", ip="10.0.0.6", fw="fw1")
        self.assertEqual(a, b); self.assertNotEqual(a, c)
        self.assertEqual(S.db.execute("SELECT count, detail FROM alerts WHERE id=?", (a,)).fetchone(), (2, "d2"))

    def test_firewall_alert_name(self):
        S._raise("prova_fw", S.HIGH, 6000, "firewall giù", fw="fw2")
        al = [x for x in S.list_alerts(0, ["fw2"]) if x["kind"] == "prova_fw"]
        self.assertEqual(al[0]["name"], "firewall Secondo")

    def test_ti_lookup(self):
        old = S._ranges, S._starts
        try:
            S._ranges = [(int.from_bytes(bytes([198, 51, 100, 0]), "big"), int.from_bytes(bytes([198, 51, 100, 255]), "big"), "feodo")]
            S._starts = [r[0] for r in S._ranges]
            self.assertEqual(S.ti_lookup("198.51.100.7"), [])            # IP di documentazione: mai una minaccia
            S._ranges = [(int.from_bytes(bytes([45, 1, 2, 0]), "big"), int.from_bytes(bytes([45, 1, 2, 255]), "big"), "feodo")]
            S._starts = [r[0] for r in S._ranges]
            self.assertEqual(S.ti_lookup("45.1.2.3"), ["feodo"]); self.assertEqual(S.ti_lookup("45.1.3.3"), [])
        finally:
            S._ranges, S._starts = old


if __name__ == "__main__":
    unittest.main()
