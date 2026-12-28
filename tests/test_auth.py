"""Login: OIDC dall'inizio alla fine contro un provider finto (code flow + PKCE, id_token RS256 verificato con JWKS),
ruoli admin/viewer dai gruppi, protezione delle API, controllo Origin (CSRF), account locale."""
import _env  # noqa: F401
import base64, hashlib, json, os, secrets, time, unittest, urllib.parse
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from aiohttp import web, ClientSession, CookieJar

import auth as A

IDP_PORT, BV_PORT = int(os.environ["TEST_IDP_PORT"]), int(os.environ["TEST_BV_PORT"])
ISSUER = f"http://127.0.0.1:{IDP_PORT}/"
BV = f"http://127.0.0.1:{BV_PORT}"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeIdP:
    """Provider OpenID Connect minimo. groups/tamper decidono cosa mette nel token."""
    def __init__(self):
        self.codes, self.groups, self.tamper = {}, ["bv-admin"], {}
        self.app = web.Application()
        self.app.add_routes([web.get("/.well-known/openid-configuration", self.disc), web.get("/authorize", self.authorize),
                             web.post("/token", self.token), web.get("/jwks", self.jwks)])

    async def disc(self, r):
        b = ISSUER.rstrip("/")
        return web.json_response({"issuer": ISSUER, "authorization_endpoint": b + "/authorize", "token_endpoint": b + "/token",
                                  "jwks_uri": b + "/jwks"})

    async def jwks(self, r):
        k = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())); k.update(kid="k1", use="sig", alg="RS256")
        return web.json_response({"keys": [k]})

    async def authorize(self, r):
        q = r.query
        assert q["response_type"] == "code" and q["client_id"] == "blueview" and q["code_challenge_method"] == "S256"
        code = secrets.token_urlsafe(8)
        self.codes[code] = {"nonce": q["nonce"], "challenge": q["code_challenge"], "redirect": q["redirect_uri"]}
        raise web.HTTPFound(q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": code, "state": q["state"]}))

    async def token(self, r):
        f = await r.post()
        c = self.codes.pop(f.get("code"), None)
        if not c or f.get("client_secret") != "segreto-client" or f.get("redirect_uri") != c["redirect"]:
            return web.json_response({"error": "invalid_grant"}, status=400)
        pk = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        if pk != c["challenge"]: return web.json_response({"error": "invalid_grant", "error_description": "PKCE"}, status=400)
        now = time.time()
        claims = {"iss": ISSUER, "aud": "blueview", "sub": "u1", "iat": now, "exp": now + 300, "nonce": c["nonce"],
                  "preferred_username": "mario", "name": "Mario Prova", "groups": self.groups}
        claims.update(self.tamper)
        return web.json_response({"id_token": jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "k1"}), "access_token": "x"})


class Login(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.idp = FakeIdP()
        bv = web.Application()

        async def ok(r): return web.json_response({"ok": True})
        bv.add_routes([web.get("/", ok), web.get("/api/data", ok), web.post("/api/data", ok), web.get("/api/admin", ok)])
        A.setup(bv, admin_only={"/api/admin"})
        self.runners = []
        for app, port in ((self.idp.app, IDP_PORT), (bv, BV_PORT)):
            r = web.AppRunner(app, access_log=None); await r.setup(); await web.TCPSite(r, "127.0.0.1", port).start(); self.runners.append(r)
        A._meta.clear(); A._jwks.update(t=0, keys=None); A._fails.clear()
        self.s = ClientSession(cookie_jar=CookieJar(unsafe=True))

    async def asyncTearDown(self):
        await self.s.close()
        for r in self.runners: await r.cleanup()

    async def sso(self, state=None):
        """Percorre il login: BlueView -> provider -> callback. Restituisce la risposta finale del callback."""
        r = await self.s.get(BV + "/auth/login?next=/pagina", allow_redirects=False)
        self.assertEqual(r.status, 302, await r.text()); self.assertTrue(r.headers["Location"].startswith(ISSUER.rstrip("/") + "/authorize"))
        r = await self.s.get(r.headers["Location"], allow_redirects=False)
        cb = r.headers["Location"]
        if state: cb = cb.split("&state=")[0] + "&state=" + state
        return await self.s.get(cb, allow_redirects=False)

    async def me(self):
        r = await self.s.get(BV + "/api/me"); return (await r.json()) if r.status == 200 else r.status

    async def test_admin(self):
        r = await self.sso()
        self.assertEqual((r.status, r.headers["Location"]), (302, "/pagina"))
        me = await self.me()
        self.assertEqual((me["user"], me["name"], me["role"], me["src"]), ("mario", "Mario Prova", "admin", "oidc"))
        self.assertEqual((await self.s.post(BV + "/api/data", headers={"Origin": BV})).status, 200)
        self.assertEqual((await self.s.post(BV + "/api/data", headers={"Origin": "https://sito-cattivo.example"})).status, 403)
        self.assertEqual((await self.s.get(BV + "/api/admin")).status, 200)

    async def test_viewer(self):
        self.idp.groups = ["altro", "bv-viewer"]
        await self.sso()
        self.assertEqual((await self.me())["role"], "viewer")
        self.assertEqual((await self.s.get(BV + "/api/data")).status, 200)
        self.assertEqual((await self.s.post(BV + "/api/data", headers={"Origin": BV})).status, 403)
        self.assertEqual((await self.s.get(BV + "/api/admin")).status, 403)

    async def test_no_group(self):
        self.idp.groups = ["contabilità"]
        r = await self.sso()
        self.assertEqual(r.status, 200); self.assertIn("accesso non autorizzato", await r.text())
        self.assertEqual(await self.me(), 401)

    async def test_bad_tokens(self):
        for tamper in ({"nonce": "altro"}, {"aud": "altra-app"}, {"iss": "https://falso.example/"}, {"exp": time.time() - 3600}):
            self.idp.tamper = tamper
            r = await self.sso()
            self.assertEqual(r.status, 200, tamper); self.assertIn("Login non riuscito", await r.text(), tamper)
            self.assertEqual(await self.me(), 401, tamper)

    async def test_wrong_state(self):
        r = await self.sso(state="manomesso")
        self.assertIn("scaduta o non valida", await r.text())
        self.assertEqual(await self.me(), 401)

    async def test_unauthenticated(self):
        self.assertEqual((await self.s.get(BV + "/api/data")).status, 401)
        r = await self.s.get(BV + "/", allow_redirects=False)
        loc = urllib.parse.urlsplit(r.headers["Location"])
        self.assertEqual((r.status, loc.path, urllib.parse.parse_qs(loc.query)), (302, "/login", {"next": ["/"]}))
        self.s.cookie_jar.update_cookies({A.COOKIE: A.sign({"u": "x", "r": "admin", "exp": time.time() - 1})})   # sessione scaduta
        self.assertEqual((await self.s.get(BV + "/api/data")).status, 401)
        self.s.cookie_jar.update_cookies({A.COOKIE: A.sign({"u": "x", "r": "admin", "exp": time.time() + 60})[:-3] + "AAA"})  # firma falsa
        self.assertEqual((await self.s.get(BV + "/api/data")).status, 401)

    async def test_local(self):
        r = await self.s.post(BV + "/login", data={"user": "admin", "password": "sbagliata", "next": "/"}, allow_redirects=False)
        self.assertIn("sbagliati", await r.text())
        r = await self.s.post(BV + "/login", data={"user": "admin", "password": "password-di-prova", "next": "//sito-cattivo.example"},
                              allow_redirects=False)
        self.assertEqual((r.status, r.headers["Location"]), (302, "/"))          # niente redirect verso altri siti
        me = await self.me(); self.assertEqual((me["role"], me["src"]), ("admin", "local"))

    def test_next_only_internal(self):
        for bad in ("//sito.example", "/\\sito.example", "/\\/sito.example", "\\\\sito.example", "https://sito.example/",
                    "/\t/sito.example", "/\n/sito.example", "javascript:alert(1)", "", None, 5):
            self.assertEqual(A._next(bad), "/", repr(bad))
        for ok in ("/", "/#/casa/live", "/pagina?x=1&y=//z"):
            self.assertEqual(A._next(ok), ok)

    async def test_websocket_origin(self):
        await self.sso()
        hdr = {"Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}
        r = await self.s.get(BV + "/api/data", headers={**hdr, "Origin": "https://sito-cattivo.example"})
        self.assertEqual(r.status, 403)                                         # WebSocket aperto da un altro sito
        r = await self.s.get(BV + "/api/data", headers={**hdr, "Origin": BV})
        self.assertNotEqual(r.status, 403)

    async def test_local_lockout(self):
        A._fails["127.0.0.1"] = (5, time.time() + 300)
        r = await self.s.post(BV + "/login", data={"user": "admin", "password": "password-di-prova"}, allow_redirects=False)
        self.assertIn("Troppi tentativi", await r.text())


class Embed(unittest.IsolatedAsyncioTestCase):
    """BlueView in una cornice di un'altra applicazione: biglietto firmato, uso singolo, un firewall, sola lettura."""
    KEYS = {"fw1": "k" * 40}

    async def asyncSetUp(self):
        bv = web.Application()
        async def ok(r): return web.json_response({"ok": True})
        bv.add_routes([web.get("/", ok), web.get("/api/data", ok), web.post("/api/data", ok)])
        A.setup(bv, admin_only=set(), embed_ok=lambda r, fid: r.path in ("/", "/api/me") or r.query.get("fw") == fid,
                key_of=lambda fid: self.KEYS.get(fid, ""))
        self.r = web.AppRunner(bv, access_log=None); await self.r.setup(); await web.TCPSite(self.r, "127.0.0.1", BV_PORT).start()
        self.s = ClientSession(cookie_jar=CookieJar(unsafe=True)); A._embed_used.clear()

    async def asyncTearDown(self):
        await self.s.close(); await self.r.cleanup()

    def ticket(self, fw="fw1", key=None, kid=None, life=60, **extra):
        now = time.time()
        c = {"fw": fw, "iat": now, "exp": now + life, "jti": secrets.token_hex(8), "u": "mario", "app": "Prova", **extra}
        return jwt.encode(c, key or self.KEYS["fw1"], algorithm="HS256", headers={"kid": kid or fw})

    async def open(self, t, https=True):
        return await self.s.get(BV + "/embed?t=" + t, allow_redirects=False, headers={"X-Forwarded-Proto": "https"} if https else {})

    async def test_valid_ticket(self):
        t = self.ticket(lang="en")
        r = await self.open(t)
        self.assertEqual(r.status, 302); self.assertEqual(r.headers["Location"], "/#/fw1/live")
        sc = [h for h in r.headers.getall("Set-Cookie") if h.startswith(A.EMBED_COOKIE + "=")][0]
        for attr in ("HttpOnly", "Partitioned", "Secure", "SameSite=None"): self.assertIn(attr.lower(), sc.lower())
        cookie = {"Cookie": sc.split(";")[0]}
        self.assertEqual((await self.s.get(BV + "/api/data?fw=fw1", headers=cookie)).status, 200)
        self.assertEqual((await self.s.get(BV + "/api/data?fw=fw2", headers=cookie)).status, 403)     # un altro firewall
        self.assertEqual((await self.s.post(BV + "/api/data?fw=fw1", headers=cookie)).status, 403)    # sola lettura
        me = await (await self.s.get(BV + "/api/me", headers=cookie)).json()
        self.assertEqual((me["role"], me["fw"], me["src"]), ("viewer", "fw1", "embed"))
        self.assertEqual((await self.open(t)).status, 403)                                             # usato una volta sola

    async def test_more_keys_and_unlink(self):
        """Chiavi di .env e delle applicazioni collegate: vale quella che verifica la firma; tolta la chiave, la sessione finisce."""
        self.KEYS["fw1"] = ["k" * 40, "p" * 43]
        try:
            r = await self.open(self.ticket(key="p" * 43))
            self.assertEqual(r.status, 302)
            cookie = {"Cookie": [h for h in r.headers.getall("Set-Cookie") if h.startswith(A.EMBED_COOKIE + "=")][0].split(";")[0]}
            self.assertEqual((await self.s.get(BV + "/api/data?fw=fw1", headers=cookie)).status, 200)
            self.assertEqual((await self.open(self.ticket(key="x" * 43))).status, 403)        # chiave sconosciuta
            self.KEYS["fw1"] = ["k" * 40]                                                     # scollegata
            self.assertEqual((await self.s.get(BV + "/api/data?fw=fw1", headers=cookie)).status, 401)
        finally:
            self.KEYS["fw1"] = "k" * 40

    async def test_actions_only_for_allowed_origin(self):
        os.environ["BLUEVIEW_FRAME_ORIGINS"] = "https://ospite.example"
        try:
            async def me(**claims):
                r = await self.open(self.ticket(**claims))
                sc = [h for h in r.headers.getall("Set-Cookie") if h.startswith(A.EMBED_COOKIE + "=")][0]
                return await (await self.s.get(BV + "/api/me", headers={"Cookie": sc.split(";")[0]})).json()
            m = await me(actions=["block", "format_disk"], origin="https://ospite.example")
            self.assertEqual((m["actions"], m["origin"], m["app"]), (["block"], "https://ospite.example", "Prova"))   # solo azioni note
            m = await me(actions=["block"], origin="https://altro.example")
            self.assertEqual((m["actions"], m["origin"]), ([], ""))              # origine non ammessa: nessun messaggio
        finally:
            del os.environ["BLUEVIEW_FRAME_ORIGINS"]

    async def test_rejected(self):
        self.assertEqual((await self.open(self.ticket(key="x" * 40))).status, 403)                    # chiave sbagliata
        self.assertEqual((await self.open(self.ticket(life=-120))).status, 403)                       # scaduto
        self.assertEqual((await self.open(self.ticket(life=3600))).status, 403)                       # troppo lungo
        self.assertEqual((await self.open(self.ticket(fw="fw2", kid="fw1"))).status, 403)             # firewall diverso dal kid
        self.assertEqual((await self.open(self.ticket(fw="fw2"))).status, 403)                        # firewall senza chiave
        self.assertEqual((await self.open(self.ticket(), https=False)).status, 400)                   # solo HTTPS
        r = await self.s.get(BV + "/api/data?fw=fw1", headers={"Cookie": A.EMBED_COOKIE + "=" + A.sign(
            {"u": "x", "r": "admin", "src": "embed", "fw": "fw1", "exp": time.time() + 60})})
        self.assertEqual(r.status, 401)                                                                # cookie della cornice mai admin


if __name__ == "__main__":
    unittest.main()
