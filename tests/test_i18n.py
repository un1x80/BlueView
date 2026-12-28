"""Lingue: ogni testo della pagina e del server ha la traduzione inglese con gli stessi segnaposto,
i testi salvati in italiano (allarmi) si traducono quando si mostrano, l'italiano resta com'è."""
import _env  # noqa: F401
import glob
import json
import os
import re
import unittest
from html.parser import HTMLParser

import i18n as I

APP = _env.APP_DIR
PH = re.compile(r"\{(\w+)\}")
# testi uguali in inglese: non serve una voce nel dizionario
SAME = {"BlueView", "CPU", "RAM", "ICMP", "TCP", "UDP", "IP", "MAC", "NAT", "DHCP", "SSL VPN", "Live", "Firewall", "WAN ↑", "WAN ↓", "Log"}


def code_keys(src):
    """Primo argomento (stringa) di ogni _( ... ) o N_( ... ), anche più stringhe alternative (a ? 'x' : 'y')."""
    out = []
    for m in re.finditer(r"(?<![\w$.])N?_\(", src):
        ls = src.rfind("\n", 0, m.start()) + 1
        if src[ls:m.start()].lstrip().startswith(("//", "#")): continue
        i, depth = m.end(), 0
        while i < len(src):
            ch = src[i]
            if ch in "'\"":
                j, buf = i + 1, []
                while j < len(src) and src[j] != ch:
                    if src[j] == "\\": buf.append(src[j + 1]); j += 2
                    else: buf.append(src[j]); j += 1
                out.append("".join(buf)); i = j + 1; continue
            if ch == "`": raise AssertionError(f"template literal dentro _(): usa una stringa con segnaposto: {src[m.start():m.start() + 80]!r}")
            if ch in "([{": depth += 1
            elif ch in ")]}":
                if depth == 0: break
                depth -= 1
            elif ch == "," and depth == 0: break
            i += 1
    return out


class _Html(HTMLParser):
    """Testi fissi della pagina, come li traduce lo script della pagina (spazi normalizzati)."""
    ATTRS, VOID = ("title", "placeholder", "aria-label", "label"), {"meta", "link", "input", "br", "hr", "img", "source", "wbr"}

    def __init__(self, src):
        super().__init__(convert_charrefs=True); self.src, self.out, self.stack, self.skip = src, [], [], 0

    @staticmethod
    def norm(s): return re.sub(r"\s+", " ", s).strip()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for k in self.ATTRS:
            if a.get(k) and re.search(r"[a-zA-Zàèéìòù]{2}", a[k]): self.out.append(self.norm(a[k]))
        if tag in self.VOID: return
        if "data-i18n" in a and not self.skip:
            line, col = self.getpos(); lines = self.src.split("\n")
            start = self.src.index(">", sum(len(x) + 1 for x in lines[:line - 1]) + col) + 1; depth = 1
            for m in re.finditer(r"<(/?)%s\b[^>]*>" % tag, self.src[start:]):
                depth += -1 if m[1] else 1
                if depth == 0: self.out.append(self.norm(self.src[start:start + m.start()])); break
            self.skip = len(self.stack) + 1
        self.stack.append(tag if tag not in ("script", "style") else "!" + tag)

    def handle_endtag(self, tag):
        if tag in self.VOID: return
        if self.stack: self.stack.pop()
        if self.skip and len(self.stack) < self.skip: self.skip = 0

    def handle_data(self, d):
        if self.skip or any(t.startswith("!") for t in self.stack): return
        t = self.norm(d)
        if t and re.search(r"[a-zA-Zàèéìòù]{2}", t) and "{{" not in t: self.out.append(t)


def read(p):
    with open(p, encoding="utf-8") as f: return f.read()


def used_keys():
    keys = set()
    for p in glob.glob(f"{APP}/static/js/*.js") + [f"{APP}/static/login.html"]:
        keys |= set(code_keys(read(p)))
    for p in (f"{APP}/static/index.html", f"{APP}/static/login.html"):
        h = _Html(read(p)); h.feed(read(p)); keys |= set(h.out)
    for p in glob.glob(f"{APP}/*.py") + glob.glob(f"{APP}/drivers/*.py"):
        keys |= set(code_keys(read(p)))
    return keys


class Dictionary(unittest.TestCase):
    def test_every_text_translated(self):
        en = {}
        for p in sorted(glob.glob(f"{APP}/lang/en*.json")): en.update(json.loads(read(p)))    # anche i dizionari dei driver installati
        missing = sorted(k for k in used_keys() if k not in en and k not in SAME)
        self.assertEqual(missing, [], "testi senza traduzione inglese in lang/en.json")

    def test_placeholders_match(self):
        for p in glob.glob(f"{APP}/lang/*.json"):
            for k, v in json.loads(read(p)).items():
                self.assertEqual(set(PH.findall(k)), set(PH.findall(v)), f"{os.path.basename(p)}: {k!r}")


class Translate(unittest.TestCase):
    def tearDown(self): I.lang_var.set("it")

    def test_italian_unchanged(self):
        I.lang_var.set("it")
        self.assertEqual(I._("porta non valida: {x}", x="abc"), "porta non valida: abc")
        self.assertEqual(I.tr("Possibile scansione di porte"), "Possibile scansione di porte")

    def test_forward(self):
        I.lang_var.set("en")
        self.assertEqual(I._("porta non valida: {x}", x="abc"), "invalid port: abc")
        self.assertEqual(I._("testo che non esiste"), "testo che non esiste")

    def test_stored_alerts(self):
        I.lang_var.set("en")
        cases = {
            "Il firewall fwallo non manda log da 2 h 10 min": "Firewall fwallo has sent no logs for 2 h 10 min",
            "ultimo log alle 21/12 23:07 · controlla che il firewall sia acceso e raggiungibile e che mandi i log a BlueView · ripresi alle 21/12 23:26 dopo 19 minuti":
                "last log at 21/12 23:07 · check that the firewall is on and reachable and that it sends its logs to BlueView · back at 21/12 23:26 after 19 minutes",
            "Connessione verso server di controllo di botnet (abuse.ch Feodo) — bloccata": "Connection to botnet command-and-control server (abuse.ch Feodo) — blocked",
            "Porta rischiosa verso internet: 3389": "Risky port towards the internet: 3389",
            "Desktop remoto (RDP)": "Remote desktop (RDP)",
            "MAC privato (casuale) — aa:bb:cc:dd:ee:ff: segnalato dalla dashboard": "Private MAC (random) — aa:bb:cc:dd:ee:ff: marked from the dashboard",
            "↓ 12.3 ↑ 0.4 Mbit/s · YouTube su 14.8 Mbit/s totali": "↓ 12.3 ↑ 0.4 Mbit/s · YouTube out of 14.8 Mbit/s in total",
            "30 blocchi in 10 minuti, soprattutto: 8.8.8.8:53 (20), dns.google (10)": "30 blocks in 10 minutes, mostly: 8.8.8.8:53 (20), dns.google (10)",
        }
        for it, en in cases.items(): self.assertEqual(I.tr(it), en)

    def test_rules_in_english(self):
        import rules as RU
        I.lang_var.set("en")
        x = RU.describe(RU.parse('iifname != "lo" udp dport 123 reject with icmp type port-unreachable'), {"123": "NTP"})
        self.assertEqual((x["what"], x["cond"], x["label"]), ("UDP 123 (NTP)", ["coming in on anything except lo"], "rejected"))

    def test_pick(self):
        self.assertEqual(I.pick("en"), "en")
        self.assertEqual(I.pick("xx"), I.DEFAULT)
        self.assertIn("window.I18N=", I.page_script("en"))
        self.assertNotIn("</script><", I.page_script("en")[:-9])


if __name__ == "__main__":
    unittest.main()
