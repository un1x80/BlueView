"""Regole delle catene: lettura delle regole nft, descrizione in italiano, analisi delle catene di zona e dei blocchi."""
import _env  # noqa: F401
import unittest

import rules as RU

NAMES = {"53": "DNS", "123": "NTP", "443": "HTTPS", "22": "SSH"}


def d(text):
    return RU.describe(RU.parse(text), NAMES)


class Describe(unittest.TestCase):
    def test_ports_and_sets(self):
        x = d('tcp dport { 80, 443, 8000-8100 } log prefix "ACCEPTED tcp lan2wan : " counter accept')
        self.assertEqual((x["what"], x["label"], x["log"], x["prefix"]), ("TCP 80, 443 (HTTPS), 8000–8100", "permesso", True, "ACCEPTED tcp lan2wan :"))

    def test_conditions(self):
        x = d('ip saddr 192.168.10.0/24 ip daddr 0.0.0.0/0 tcp sport 1-65535 tcp dport 9090 counter accept')
        self.assertEqual((x["what"], x["cond"]), ("TCP 9090", ["da 192.168.10.0/24"]))       # 0.0.0.0/0 e 1-65535 = qualsiasi
        x = d('iifname != "lo" udp dport 123 reject with icmp type port-unreachable')
        self.assertEqual((x["what"], x["cond"], x["label"]), ("UDP 123 (NTP)", ["entrando da tutto tranne lo"], "rifiutato"))
        x = d('ip saddr 8.8.8.8 tcp dport 53 limit rate 10/minute log prefix "A :"')
        self.assertEqual((x["cond"], x["label"]), (["da 8.8.8.8", "al massimo 10 al minuto"], "solo registrato nei log"))
        self.assertEqual(d('ip daddr 127.0.0.1 tcp sport 53 counter accept')["what"], "TCP dalla porta 53 (DNS)")

    def test_special(self):
        self.assertEqual(d('ct state established,related counter accept')["what"], "connessioni già aperte (established, related)")
        self.assertIn("flag anomali", d('tcp flags fin,psh,urg / fin,syn,rst,psh,ack,urg log prefix "DROP X:" counter drop')["what"])
        self.assertEqual(d('icmp type echo-request counter accept')["what"], "ICMP echo-request (ping)")
        self.assertEqual(d('counter jump stato')["label"], "→ catena stato")
        x = d('oifname "ppp0" ip saddr 10.50.50.0/24 log prefix "NAT : " counter masquerade')
        self.assertEqual((x["what"], x["cond"], x["label"]), ("tutto il traffico", ["da 10.50.50.0/24", "uscendo da ppp0"], "NAT (masquerade)"))
        self.assertEqual(d('iifname "ppp0" tcp dport 8443 counter dnat to 10.50.50.10:443')["label"], "inoltrato a 10.50.50.10:443")

    def test_allows(self):
        P = RU.parse
        self.assertEqual(RU.allows(P('udp dport 53 counter accept'), "UDP", "53"), "sì")
        self.assertIsNone(RU.allows(P('udp dport 53 counter accept'), "UDP", "123"))
        self.assertIsNone(RU.allows(P('tcp dport 53 counter accept'), "UDP", "53"))
        self.assertEqual(RU.allows(P('tcp dport 8000-8100 counter accept'), "TCP", "8050"), "sì")
        self.assertEqual(RU.allows(P('ip saddr 10.0.0.1 tcp dport 22 accept'), "TCP", "22"), "solo da 10.0.0.1")
        self.assertIsNone(RU.allows(P('udp dport 53 counter drop'), "UDP", "53"))


def R(chain, pos, rule, packets=0.0, table="filter"):
    return {"family": "ip", "table": table, "chain": chain, "pos": str(pos), "handle": str(1000 + pos), "rule": rule, "packets": packets}


CHAINS = [{"table": "filter", "chain": "INPUT", "hook": "input", "policy": "drop"},
          {"table": "filter", "chain": "OUTPUT", "hook": "output", "policy": "drop"},
          {"table": "filter", "chain": "FORWARD", "hook": "forward", "policy": "drop"},
          {"table": "nat", "chain": "POSTROUTING", "hook": "postrouting", "policy": "accept"},
          *({"table": "filter", "chain": c, "hook": "", "policy": ""} for c in ("stato", "lan2wan", "fw2wan", "wan2fw", "lan2fw", "dmz2wan"))]
RULES = [
    R("OUTPUT", 1, 'oifname "lo" counter accept', 3), R("OUTPUT", 2, "counter jump stato", 6797),
    R("OUTPUT", 3, 'oifname "ppp0" counter jump fw2wan', 56), R("OUTPUT", 4, 'oifname "ens19" counter jump fw2wan', 3),
    R("OUTPUT", 5, 'log prefix "OUTPUT_DROP : " flags all', float("nan")),
    R("INPUT", 1, "counter jump stato", 100), R("INPUT", 2, 'iifname "ppp0" counter jump wan2fw', 412), R("INPUT", 3, 'iifname "ens18" counter jump lan2fw', 456),
    R("FORWARD", 1, "counter jump stato", 0), R("FORWARD", 2, 'iifname "ens18" oifname "ppp0" counter jump lan2wan', 0),
    R("stato", 1, "ct state established,related counter accept", 12998),
    R("fw2wan", 1, 'tcp dport 53 log prefix "ACCEPTED tcp 53 fw2wan : " counter accept', 0),
    R("fw2wan", 2, 'udp dport 53 log prefix "ACCEPTED udp 53 fw2wan : " counter accept', 50),
    R("lan2fw", 1, "ip saddr 192.168.10.5 tcp dport 9100 counter accept", 1), R("lan2fw", 2, "tcp dport 22 counter accept", 16),
    R("lan2wan", 1, "tcp dport 443 counter accept", 0), R("lan2wan", 2, "counter drop", 0),
    R("POSTROUTING", 1, 'oifname "ppp0" ip saddr 192.168.10.0/24 counter masquerade', 7, "nat"),
]
BLOCKS = [{"chain": "fw2wan", "proto": "UDP", "port": "123", "n": 40}, {"chain": "wan2fw", "proto": "TCP", "port": "23", "n": 12},
          {"chain": "lan2fw", "proto": "TCP", "port": "22", "n": 3}, {"chain": "lan2fw", "proto": "TCP", "port": "9100", "n": 2}]


class Analyze(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = RU.analyze(CHAINS, RULES, {("filter", "fw2wan", "1002"): 9}, BLOCKS, NAMES)

    def test_entry_and_end(self):
        z = self.a["zones"]["fw2wan"]
        self.assertEqual((z["from"], z["to"], z["via"], z["entered"]), ([], ["ppp0", "ens19"], ["OUTPUT"], 59))
        self.assertEqual(z["ends"], "tutto il resto: bloccato (torna in OUTPUT, politica DROP, registrato nei log)")
        self.assertEqual(self.a["zones"]["lan2wan"]["ends"], "tutto il resto: bloccato dall'ultima regola della catena")
        self.assertEqual(self.a["zones"]["dmz2wan"]["ends"], "catena non usata: nessuna regola ci salta dentro")

    def test_rules_and_counters(self):
        z = self.a["zones"]["fw2wan"]
        self.assertEqual([(r["what"], r["packets"], r["hits24"]) for r in z["rules"]], [("TCP 53 (DNS)", 0, None), ("UDP 53 (DNS)", 50, 9)])
        self.assertEqual(z["unused"], 1)

    def test_blocks_explained(self):
        b = self.a["zones"]["fw2wan"]["blocks"][0]
        self.assertEqual((b["port"], b["name"], b["why"]), ("123", "NTP", "nessuna regola lo permette"))
        self.assertIn("NTP", b["hint"]); self.assertEqual(self.a["zones"]["fw2wan"]["warn"], [b["hint"]])
        self.assertEqual(self.a["zones"]["wan2fw"]["blocks"][0]["hint"], "")        # tentativi da internet: normale, nessun avviso
        why = {b["port"]: b["why"] for b in self.a["zones"]["lan2fw"]["blocks"]}
        self.assertTrue(why["22"].startswith("una regola lo permette"))
        self.assertEqual(why["9100"], "permesso solo da 192.168.10.5")

    def test_common_and_nat(self):
        self.assertEqual([c["chain"] for c in self.a["common"]], ["stato"])
        self.assertEqual([(n["label"], n["cond"]) for n in self.a["nat"]], [("NAT (masquerade)", ["da 192.168.10.0/24", "uscendo da ppp0"])])
        self.assertEqual(self.a["total_rules"], len(RULES))


if __name__ == "__main__":
    unittest.main()
