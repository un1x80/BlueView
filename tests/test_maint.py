"""Firewall muto, aggiornamento del database dei paesi, backup."""
import _env  # noqa: F401
import asyncio, gzip, io, os, sqlite3, tarfile, unittest

import fleet as F
import health as H
import geoupdate as G
import backup as B
import security as S


class Silent(unittest.TestCase):
    def setUp(self):
        H._ep.clear(); self.raised = []
        self.raise_ = lambda kind, sev, t, title, det="", **k: self.raised.append((kind, k["fw"], title)) or len(self.raised)

    def run_check(self, now, last, up=None):
        return H.check(now, 0, lambda fid: last.get(fid), lambda fid: up.get(fid) if up else None, self.raise_)

    def test_logs(self):
        lim = 15 * 60
        self.run_check(lim - 1, {})                                      # appena partito: niente
        self.assertEqual(self.raised, [])
        self.run_check(lim + 1, {"solo": lim})                           # fw1 mai sentito, solo appena sentito
        self.assertEqual([(k, f) for k, f, _ in self.raised], [("fw_silent", "fw1")])   # fw2 ha silent_min 0
        self.run_check(lim + 60, {"solo": lim})                          # stesso episodio: nessun nuovo allarme
        self.assertEqual(len(self.raised), 1)

    def test_recovery_and_new_episode(self):
        aid = S._raise("fw_silent", S.HIGH, 1, "t", "ultimo log", fw="fw1", key_extra="x")
        H._ep[("fw1", "logs")] = {"since": 0, "alert": aid}
        self.run_check(2000, {"fw1": 1990, "solo": 1990})                 # tornato
        self.assertNotIn(("fw1", "logs"), H._ep)
        self.assertIn("ripresi alle", S.db.execute("SELECT detail FROM alerts WHERE id=?", (aid,)).fetchone()[0])
        self.run_check(1990 + 15 * 60 + 1, {"fw1": 1990, "solo": 99999})   # di nuovo muto: nuovo allarme
        self.assertEqual([(k, f) for k, f, _ in self.raised], [("fw_silent", "fw1")])

    def test_metrics(self):
        t0 = 100000
        self.run_check(t0, {"fw1": t0, "solo": t0}, {"fw1": False})        # inizio del guasto
        self.run_check(t0 + 14 * 60, {"fw1": t0, "solo": t0}, {"fw1": False})
        self.assertEqual(self.raised, [])
        self.run_check(t0 + 15 * 60, {"fw1": t0 + 899, "solo": t0 + 899}, {"fw1": False})
        self.assertEqual([(k, f) for k, f, _ in self.raised], [("metrics_silent", "fw1")])
        self.run_check(t0 + 16 * 60, {"fw1": t0 + 950, "solo": t0 + 950}, {"fw1": None})   # target sparito: non è un guasto
        self.assertNotIn(("fw1", "metrics"), H._ep)

    def test_demo_skipped(self):
        F.FWS.append({**F.BY_ID["fw1"], "id": "demo1", "demo": True})
        try:
            self.run_check(10 ** 6, {"fw1": 10 ** 6, "solo": 10 ** 6})
            self.assertEqual(self.raised, [])
        finally:
            F.FWS.pop()


MMDB = b"\x00" * 1_200_000 + G.MARK + b"\x01" * 100


class FakeResp:
    def __init__(self, status, body): self.status, self.body = status, body
    async def __aenter__(self): return self
    async def __aexit__(self, *a): pass
    async def read(self): return self.body


class FakeSession:
    def __init__(self, status, body): self.status, self.body, self.urls = status, body, []
    def get(self, url): self.urls.append(url); return FakeResp(self.status, self.body)


class GeoIP(unittest.TestCase):
    def setUp(self):
        for f in (G.path(), os.path.join(G.DIR, ".version")):
            if os.path.exists(f): os.remove(f)

    def test_valid(self):
        self.assertTrue(G.valid(MMDB)); self.assertFalse(G.valid(b"<html>not found</html>")); self.assertFalse(G.valid(b"\x00" * 2_000_000))

    def test_download_and_skip(self):
        s = FakeSession(200, gzip.compress(MMDB))
        self.assertTrue(asyncio.run(G.update_once(s, now=1765000000)))      # dicembre 2025
        self.assertTrue(s.urls[0].endswith("dbip-country-lite-2025-12.mmdb.gz"))
        self.assertEqual(G.installed_version(), "2025-12")
        with open(G.path(), "rb") as f: self.assertEqual(f.read(), MMDB)
        self.assertFalse(asyncio.run(G.update_once(s, now=1765000000)))     # già aggiornato: non riscarica
        self.assertEqual(len(s.urls), 1)

    def test_not_published_yet(self):
        with open(G.path(), "wb") as f: f.write(MMDB)
        self.assertFalse(asyncio.run(G.update_once(FakeSession(404, b""), now=1765000000)))
        self.assertEqual(G.status["error"], "")                                 # c'è quello vecchio: nessun errore

    def test_invalid_kept_old(self):
        with open(G.path(), "wb") as f: f.write(MMDB)
        self.assertFalse(asyncio.run(G.update_once(FakeSession(200, gzip.compress(b"spazzatura")), now=1765000000)))
        self.assertTrue(G.status["error"])
        with open(G.path(), "rb") as f: self.assertEqual(f.read(), MMDB)


class Backup(unittest.TestCase):
    def test_nightly_rotation(self):
        for i in range(B.KEEP + 3):
            B.nightly_once(now=1765000000 + i * 86400)
        files = sorted(os.listdir(B.DIR))
        self.assertEqual(len(files), B.KEEP)
        db = sqlite3.connect(os.path.join(B.DIR, files[-1]))
        self.assertIn("devices", [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")])

    def test_archive(self):
        tar = tarfile.open(fileobj=io.BytesIO(B.archive()), mode="r:gz")
        names = tar.getnames()
        self.assertEqual(sorted(names), ["blueview-backup/LEGGIMI.txt", "blueview-backup/devices.db", "blueview-backup/firewalls.json"])
        self.assertFalse(any(".env" in n for n in names))


if __name__ == "__main__":
    unittest.main()
