"""Login di BlueView: OpenID Connect (qualsiasi provider: Authentik, Keycloak, Entra ID, ...) + account locale di emergenza.

Ruoli: "admin" (può modificare) e "viewer" (solo lettura), presi dai gruppi dell'utente nel provider.
Sessione: cookie firmato (HMAC-SHA256) con utente, ruolo e scadenza; nessuno stato lato server.

Configurazione (variabili d'ambiente, file .env):
  BLUEVIEW_URL            indirizzo pubblico della dashboard, es. https://blueview.example.com (serve per il ritorno dal provider)
  OIDC_ISSUER             es. https://auth.example.com/application/o/blueview/   (vuoto = login OIDC spento)
  OIDC_CLIENT_ID / OIDC_CLIENT_SECRET
  OIDC_NAME               nome mostrato sul pulsante (default "SSO")
  OIDC_SCOPES             default "openid email profile"
  OIDC_GROUPS_CLAIM       nome del claim con i gruppi (default "groups")
  OIDC_ADMIN_GROUPS       gruppi che danno il ruolo admin, separati da virgola (default "blueview-admins")
  OIDC_VIEWER_GROUPS      gruppi che danno il ruolo viewer (default "blueview-viewers"; "*" = qualsiasi utente autenticato)
  OIDC_CA_FILE            certificato della CA del provider, se non è pubblica (facoltativo)
  LOCAL_ADMIN_USER        account locale di emergenza (vuoto = spento); ha sempre il ruolo admin
  LOCAL_ADMIN_PASSWORD_HASH   hash della password: python /app/auth.py hash
  SESSION_HOURS           durata della sessione (default 12)
  SESSION_SECRET          chiave dei cookie (default: generata e salvata in /data/session.key)
"""
import asyncio, base64, hashlib, hmac, json, os, secrets, ssl, sys, time, urllib.parse
import i18n as I
from i18n import _
from aiohttp import web, ClientSession, ClientTimeout, TCPConnector

E = os.environ.get
BASE_URL = (E("BLUEVIEW_URL") or "").rstrip("/")
ISSUER = (E("OIDC_ISSUER") or "").strip()
CLIENT_ID, CLIENT_SECRET = E("OIDC_CLIENT_ID", ""), E("OIDC_CLIENT_SECRET", "")
OIDC_NAME = E("OIDC_NAME") or "SSO"
SCOPES = E("OIDC_SCOPES") or "openid email profile"
GROUPS_CLAIM = E("OIDC_GROUPS_CLAIM") or "groups"
ADMIN_GROUPS = {g.strip() for g in (E("OIDC_ADMIN_GROUPS") or "blueview-admins").split(",") if g.strip()}
VIEWER_GROUPS = {g.strip() for g in (E("OIDC_VIEWER_GROUPS") or "blueview-viewers").split(",") if g.strip()}
CA_FILE = E("OIDC_CA_FILE") or ""
LOCAL_USER, LOCAL_HASH = (E("LOCAL_ADMIN_USER") or "").strip(), (E("LOCAL_ADMIN_PASSWORD_HASH") or "").strip()
SESSION_SECS = int(float(E("SESSION_HOURS") or 12) * 3600)
COOKIE, STATE_COOKIE = "bv_session", "bv_oidc"
EMBED_COOKIE = "bv_embed"           # sessione aperta da un'altra applicazione che mostra BlueView in una cornice (vedi h_embed)
EMBED_MAX_SECS = 300                # durata massima di un biglietto (exp - iat)
EMBED_ACTIONS = {"block"}           # azioni che l'applicazione ospite sa ricevere (messaggio blueview:<azione>, vedi docs)
_embed_used = {}                    # jti -> scadenza: ogni biglietto vale una volta sola
embed_key = lambda fid: ""          # chiave condivisa di un firewall, o elenco di chiavi (la imposta setup)
embed_origins = lambda fid: []      # origini ammesse per le azioni oltre a BLUEVIEW_FRAME_ORIGINS (applicazioni collegate)

OIDC_ON = bool(ISSUER and CLIENT_ID and CLIENT_SECRET and BASE_URL)
LOCAL_ON = bool(LOCAL_USER and LOCAL_HASH)

def _secret():
    s = E("SESSION_SECRET")
    if s: return s.encode()
    path = "/data/session.key"
    try:
        with open(path, "rb") as f: return f.read()
    except OSError:
        k = secrets.token_bytes(32)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f: f.write(k)
        except OSError as e:
            print("session.key non salvabile, le sessioni non sopravvivono al riavvio:", e)
        return k
SECRET = _secret()

# ---------------- cookie firmati ----------------
def _b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def _unb64(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def sign(obj):
    body = _b64(json.dumps(obj, separators=(",", ":")).encode())
    return body + "." + _b64(hmac.new(SECRET, body.encode(), hashlib.sha256).digest())

def unsign(tok):
    try:
        body, sig = tok.split(".", 1)
        if not hmac.compare_digest(_b64(hmac.new(SECRET, body.encode(), hashlib.sha256).digest()), sig): return None
        obj = json.loads(_unb64(body))
        return obj if obj.get("exp", 0) > time.time() else None
    except (ValueError, TypeError, json.JSONDecodeError):
        return None

def client_ip(request):
    """IP del browser. Dietro Caddy request.remote è il proxy: Caddy scrive l'IP vero in X-Forwarded-For
    (e scarta quello mandato dal client, perché non ha trusted_proxies), quindi ci si può fidare dell'ultimo valore."""
    xff = request.headers.get("X-Forwarded-For", "")
    return xff.split(",")[-1].strip() if xff else (request.remote or "?")

def is_https(request):
    return request.headers.get("X-Forwarded-Proto", request.scheme) == "https"

def set_cookie(resp, request, name, value, max_age):
    resp.set_cookie(name, value, max_age=max_age, httponly=True, samesite="Lax", secure=is_https(request), path="/")

def user_of(request):
    tok = request.cookies.get(COOKIE)
    u = unsign(tok) if tok else None
    if u: return u
    tok = request.cookies.get(EMBED_COOKIE)                 # sessione della cornice: un solo firewall, sola lettura
    u = unsign(tok) if tok else None
    if not (u and u.get("src") == "embed" and u.get("fw") and u.get("r") == "viewer"): return None
    # la chiave con cui è stata aperta deve esistere ancora: scollegando l'applicazione (o cambiando la chiave) la sessione finisce
    return u if u.get("kh") in {_key_hash(k) for k in _embed_keys(u["fw"])} else None

def _embed_keys(fid):
    keys = embed_key(fid)
    return [k for k in ([keys] if isinstance(keys, str) else keys or []) if k]

def _key_hash(k):
    return hashlib.sha256(k.encode()).hexdigest()[:16]

# ---------------- password dell'account locale ----------------
def hash_password(pw):
    salt = secrets.token_bytes(16); n, r, p = 2 ** 15, 8, 1
    h = hashlib.scrypt(pw.encode(), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024)
    return f"scrypt:{n}:{r}:{p}:{salt.hex()}:{h.hex()}"       # niente "$": .env e compose non lo toccano

def check_password(pw, stored):
    try:
        alg, n, r, p, salt, h = stored.split(":")
        if alg != "scrypt": return False
        got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(got, bytes.fromhex(h))
    except (ValueError, TypeError):
        return False

_fails = {}      # ip -> (tentativi falliti, bloccato fino a)

def _blocked(ip):
    n, until = _fails.get(ip, (0, 0))
    return until > time.time()

def _failed(ip):
    n, _ = _fails.get(ip, (0, 0)); n += 1
    _fails[ip] = (n, time.time() + 300 if n >= 5 else 0)      # 5 errori: 5 minuti di blocco
    if len(_fails) > 10000: _fails.clear()

# ---------------- OpenID Connect ----------------
_meta, _jwks = {}, {"t": 0, "keys": None}

def _ssl():
    if not CA_FILE: return None
    ctx = ssl.create_default_context(); ctx.load_verify_locations(CA_FILE)
    return ctx

async def _http():
    return ClientSession(timeout=ClientTimeout(total=10), connector=TCPConnector(ssl=_ssl() if CA_FILE else True))

async def discovery():
    if _meta.get("t", 0) > time.time() - 3600: return _meta["d"]
    async with await _http() as s:
        async with s.get(ISSUER.rstrip("/") + "/.well-known/openid-configuration") as r:
            r.raise_for_status(); d = await r.json(content_type=None)
    if d.get("issuer", "").rstrip("/") != ISSUER.rstrip("/"):
        raise RuntimeError(f"issuer diverso: il provider dice {d.get('issuer')!r}, configurato {ISSUER!r}")
    _meta.update(t=time.time(), d=d)
    return d

async def _keys(force=False):
    import jwt
    if not force and _jwks["keys"] is not None and _jwks["t"] > time.time() - 3600: return _jwks["keys"]
    d = await discovery()
    async with await _http() as s:
        async with s.get(d["jwks_uri"]) as r:
            r.raise_for_status(); data = await r.json(content_type=None)
    _jwks.update(t=time.time(), keys=jwt.PyJWKSet.from_dict(data))
    return _jwks["keys"]

async def verify_id_token(tok, nonce):
    import jwt
    kid = jwt.get_unverified_header(tok).get("kid")
    for force in (False, True):              # chiave nuova (rotazione): ricarica il JWKS una volta
        ks = await _keys(force)
        cand = [k for k in ks.keys if not kid or k.key_id == kid]
        if cand: break
    if not cand: raise RuntimeError("chiave di firma del token sconosciuta")
    d = await discovery()
    claims = jwt.decode(tok, cand[0].key, algorithms=["RS256", "RS384", "RS512", "ES256", "ES384", "PS256"],
                        audience=CLIENT_ID, issuer=d["issuer"], leeway=60, options={"require": ["exp", "iat", "sub"]})
    if claims.get("nonce") != nonce: raise RuntimeError("nonce non valido")
    return claims

def role_for(groups):
    gs = set(groups or [])
    if gs & ADMIN_GROUPS: return "admin"
    if "*" in VIEWER_GROUPS or gs & VIEWER_GROUPS: return "viewer"
    return None

def _next(url):
    """Solo percorsi interni: niente redirect verso altri siti. I browser trattano "\\" come "/" (quindi "/\\sito" = "//sito")
    e ignorano tabulazioni e a capo: si rifiuta tutto ciò che non è un semplice percorso di questo sito."""
    if not isinstance(url, str) or not url.startswith("/") or "\\" in url or any(ord(c) < 32 or ord(c) == 127 for c in url):
        return "/"
    p = urllib.parse.urlsplit(url)
    return url if not url.startswith("//") and not p.scheme and not p.netloc else "/"


def _foreign(request):
    """La richiesta viene da una pagina di un altro sito (header Origin diverso da questo host)."""
    origin = request.headers.get("Origin")
    return bool(origin) and urllib.parse.urlsplit(origin).netloc != request.host

# ---------------- pagine e handler ----------------
LOGIN_HTML = open(os.path.join(os.path.dirname(__file__), "static", "login.html"), encoding="utf-8").read() \
    if os.path.exists(os.path.join(os.path.dirname(__file__), "static", "login.html")) else "<p>login.html mancante</p>"

def login_page(request, error=""):
    cfg = {"oidc": OIDC_ON, "oidc_name": OIDC_NAME, "local": LOCAL_ON, "error": error,
           "next": _next(request.query.get("next", "/")),
           "unconfigured": not (OIDC_ON or LOCAL_ON)}
    html = LOGIN_HTML.replace("/*CFG*/null", json.dumps(cfg).replace("<", "\\u003c")).replace("<!--I18N-->", I.page_script(I.lang())) \
                     .replace('<html lang="it">', f'<html lang="{I.lang()}">')
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

async def h_login(request):
    if request.method == "GET":
        return login_page(request)
    ip = client_ip(request)
    form = await request.post()
    nxt = _next(form.get("next", "/"))
    if not LOCAL_ON: return login_page(request, _("Account locale non attivo."))
    if _blocked(ip): return login_page(request, _("Troppi tentativi sbagliati: riprova tra qualche minuto."))
    user, pw = str(form.get("user", "")), str(form.get("password", ""))
    ok_user = hmac.compare_digest(user.encode(), LOCAL_USER.encode())
    ok_pw = await asyncio.get_running_loop().run_in_executor(None, check_password, pw, LOCAL_HASH)
    if not (ok_user and ok_pw):
        _failed(ip); print(f"login locale fallito da {ip} per {user[:40]!r}")
        await asyncio.sleep(1)
        return login_page(request, _("Utente o password sbagliati."))
    _fails.pop(ip, None)
    print(f"login locale: {user} da {ip}")
    resp = web.HTTPFound(nxt)
    set_cookie(resp, request, COOKIE, sign({"u": user, "n": user, "r": "admin", "src": "local", "exp": time.time() + SESSION_SECS}), SESSION_SECS)
    return resp

async def h_oidc_start(request):
    if not OIDC_ON: return login_page(request, _("Login SSO non configurato."))
    try: d = await discovery()
    except Exception as e:
        print("OIDC discovery:", e); return login_page(request, _("Provider {name} non raggiungibile.", name=OIDC_NAME))
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = _b64(hashlib.sha256(verifier.encode()).digest())
    q = {"response_type": "code", "client_id": CLIENT_ID, "redirect_uri": BASE_URL + "/auth/callback", "scope": SCOPES,
         "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
    resp = web.HTTPFound(d["authorization_endpoint"] + ("&" if "?" in d["authorization_endpoint"] else "?") + urllib.parse.urlencode(q))
    set_cookie(resp, request, STATE_COOKIE, sign({"s": state, "nn": nonce, "v": verifier, "next": _next(request.query.get("next", "/")),
                                                  "exp": time.time() + 600}), 600)
    return resp

async def h_oidc_callback(request):
    st = unsign(request.cookies.get(STATE_COOKIE, ""))
    if request.query.get("error"):
        return login_page(request, _("Il provider ha rifiutato l'accesso: {why}", why=request.query.get('error_description') or request.query['error']))
    if not st or not hmac.compare_digest(st["s"], request.query.get("state", "")):
        return login_page(request, _("Sessione di login scaduta o non valida: riprova."))
    try:
        d = await discovery()
        async with await _http() as s:
            async with s.post(d["token_endpoint"], data={
                    "grant_type": "authorization_code", "code": request.query.get("code", ""), "redirect_uri": BASE_URL + "/auth/callback",
                    "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "code_verifier": st["v"]}) as r:
                tok = await r.json(content_type=None)
                if r.status >= 300 or "id_token" not in tok: raise RuntimeError(f"token endpoint {r.status}: {str(tok)[:200]}")
        claims = await verify_id_token(tok["id_token"], st["nn"])
        groups = claims.get(GROUPS_CLAIM)
        if groups is None and d.get("userinfo_endpoint") and tok.get("access_token"):     # alcuni provider mettono i gruppi solo in userinfo
            async with await _http() as s:
                async with s.get(d["userinfo_endpoint"], headers={"Authorization": "Bearer " + tok["access_token"]}) as r:
                    if r.status < 300: groups = (await r.json(content_type=None)).get(GROUPS_CLAIM)
    except Exception as e:
        print("OIDC callback:", e)
        return login_page(request, _("Login non riuscito: controlla la configurazione del provider (dettagli nei log di flowviz)."))
    if isinstance(groups, str): groups = [groups]
    groups = [g.get("name", "") if isinstance(g, dict) else str(g) for g in (groups or [])]
    role = role_for(groups)
    who = claims.get("preferred_username") or claims.get("email") or claims["sub"]
    if not role:
        print(f"OIDC: {who} autenticato ma senza gruppo BlueView (gruppi: {groups})")
        return login_page(request, _("{who}: accesso non autorizzato. Chiedi di essere aggiunto a un gruppo di BlueView.", who=who))
    print(f"login OIDC: {who} ({role})")
    resp = web.HTTPFound(st.get("next") or "/")
    set_cookie(resp, request, COOKIE, sign({"u": who, "n": claims.get("name") or who, "r": role, "src": "oidc",
                                            "exp": time.time() + SESSION_SECS}), SESSION_SECS)
    resp.del_cookie(STATE_COOKIE, path="/")
    return resp

async def h_logout(request):
    u = user_of(request)
    resp = web.HTTPFound("/login")
    if u and u.get("src") == "oidc" and OIDC_ON:
        try:
            d = await discovery()
            if d.get("end_session_endpoint"):         # esce anche dal provider
                resp = web.HTTPFound(d["end_session_endpoint"] + "?" + urllib.parse.urlencode(
                    {"client_id": CLIENT_ID, "post_logout_redirect_uri": BASE_URL + "/login"}))
        except Exception:
            pass
    resp.del_cookie(COOKIE, path="/")
    return resp

# ---------------- BlueView in una cornice di un'altra applicazione (es. l'interfaccia web del firewall) ----------------
def check_embed(tok, now=None):
    """Biglietto firmato (JWT HS256) dall'applicazione che mostra BlueView in una cornice. Header kid = id del firewall,
    chiave = quella del firewall in firewalls.json (embed_key_env). Claim: fw, iat, exp (al più 5 minuti), jti (uso
    singolo), u = utente dell'altra applicazione, lang facoltativo. Restituisce i claim o solleva ValueError."""
    import jwt
    now = now or time.time()
    try: hdr = jwt.get_unverified_header(tok)
    except jwt.PyJWTError: raise ValueError("biglietto non leggibile")
    fid = str(hdr.get("kid") or "")
    keys = _embed_keys(fid)
    if not keys: raise ValueError("firewall senza chiave per la cornice")
    c, last = None, None
    for key in keys:              # .env e applicazioni collegate (/pair): vale quella che verifica la firma
        try:
            c = jwt.decode(tok, key, algorithms=["HS256"], options={"require": ["exp", "iat", "jti", "fw"]}, leeway=30)
            c["_kh"] = _key_hash(key); break
        except jwt.InvalidSignatureError as e: last = e
        except jwt.PyJWTError as e: raise ValueError(f"biglietto non valido ({type(e).__name__})")
    if c is None: raise ValueError(f"biglietto non valido ({type(last).__name__})")
    if c["fw"] != fid: raise ValueError("biglietto per un altro firewall")
    if c["exp"] - c["iat"] > EMBED_MAX_SECS or c["iat"] > now + 60: raise ValueError("biglietto troppo lungo o dal futuro")
    for k in [k for k, v in _embed_used.items() if v < now]: del _embed_used[k]
    if c["jti"] in _embed_used: raise ValueError("biglietto già usato")
    _embed_used[c["jti"]] = c["exp"] + 60
    return c

async def h_embed(request):
    """Apre la sessione della cornice e va alla pagina del firewall."""
    if not is_https(request):
        return web.Response(status=400, text=_("La cornice funziona solo con BlueView in HTTPS."))
    try: c = check_embed(request.query.get("t", ""))
    except ValueError as e:
        print("cornice rifiutata:", e, "da", client_ip(request))
        return web.Response(status=403, text=_("Accesso dalla cornice non valido: ricarica la pagina. Se non basta, ricollega BlueView dalle impostazioni dell'applicazione (Ricollega)."))
    who = str(c.get("u") or "")[:64]
    print(f"cornice: {who or '?'} apre {c['fw']} da {client_ip(request)}")
    resp = web.HTTPFound(f"/#/{c['fw']}/live")
    # azioni proposte all'applicazione ospite (BlueView non cambia niente: manda un messaggio alla pagina che lo contiene,
    # solo verso l'origine dichiarata nel biglietto e ammessa per questo firewall: BLUEVIEW_FRAME_ORIGINS o un abbinamento)
    allowed = (os.environ.get("BLUEVIEW_FRAME_ORIGINS") or "").split() + list(embed_origins(c["fw"]))
    origin = str(c.get("origin") or "").rstrip("/")
    acts = [a for a in (c.get("actions") or []) if a in EMBED_ACTIONS] if isinstance(c.get("actions"), list) and origin in allowed else []
    # cookie "di terze parti" (la pagina è di un altro sito): SameSite=None + Partitioned, solo HTTPS
    # (scritto a mano: http.cookies di Python 3.13 non conosce ancora l'attributo Partitioned)
    def third_party(name, value, httponly=True):
        resp.headers.add("Set-Cookie", f"{name}={value}; Max-Age={SESSION_SECS}; Path=/; Secure; SameSite=None; Partitioned"
                                       + ("; HttpOnly" if httponly else ""))
    third_party(EMBED_COOKIE, sign({"u": who or "cornice", "n": (who or "?") + " · " + str(c.get("app") or "cornice")[:40], "r": "viewer",
                                    "src": "embed", "fw": c["fw"], "kh": c["_kh"], "exp": time.time() + SESSION_SECS,
                                    "act": acts, "org": origin if acts else "", "app": str(c.get("app") or "")[:40]}))
    if c.get("lang") in I.LANGS: third_party(I.COOKIE, c["lang"], httponly=False)
    return resp

async def h_me(request):
    u = request["user"]
    return web.json_response({"user": u["u"], "name": u.get("n", u["u"]), "role": u["r"], "src": u.get("src", ""), "fw": u.get("fw", ""),
                              "actions": u.get("act", []), "origin": u.get("org", ""), "app": u.get("app", ""),
                              "tz": os.environ.get("TZ", ""),      # fuso orario dell'installazione (BLUEVIEW_TZ)
                              "lang": I.lang(), "default_lang": I.DEFAULT})

# ---------------- middleware ----------------
PUBLIC = {"/login", "/auth/login", "/auth/callback", "/logout", "/embed"}

def setup(app, admin_only, embed_ok=None, key_of=None, origins_of=None):
    """Protegge tutta l'app. admin_only = percorsi riservati agli admin (in più, ogni metodo diverso da GET).
    embed_ok(request, fid) = la sessione della cornice (un solo firewall) può fare questa richiesta; key_of(fid) = chiave
    o elenco di chiavi; origins_of(fid) = origini abbinate a quel firewall (oltre a BLUEVIEW_FRAME_ORIGINS)."""
    global embed_key, embed_origins
    if key_of: embed_key = key_of
    if origins_of: embed_origins = origins_of
    @web.middleware
    async def mw(request, handler):
        I.lang_var.set(I.pick(request.cookies.get(I.COOKIE)))      # lingua di questa richiesta (vale anche per il login)
        if request.path in PUBLIC: return await handler(request)
        u = user_of(request)
        if not u:
            if request.path.startswith(("/api/", "/ws")): return web.json_response({"error": _("login richiesto")}, status=401)
            if request.headers.get("Sec-Fetch-Dest") == "iframe":    # dentro una cornice il login non si vede (frame-ancestors 'none')
                return web.Response(status=403, text=_("Accesso dalla cornice non valido: ricarica la pagina. Se non basta, ricollega BlueView dalle impostazioni dell'applicazione (Ricollega)."))
            raise web.HTTPFound("/login?" + urllib.parse.urlencode({"next": request.path_qs}))
        websocket = request.headers.get("Upgrade", "").lower() == "websocket"
        if (request.method not in ("GET", "HEAD") or websocket) and _foreign(request):   # richieste da un altro sito (CSRF, WebSocket)
            return web.json_response({"error": _("origine non ammessa")}, status=403)
        if request.method not in ("GET", "HEAD"):
            if u["r"] != "admin": return web.json_response({"error": _("serve il ruolo admin")}, status=403)
        if request.path in admin_only and u["r"] != "admin":
            return web.json_response({"error": _("serve il ruolo admin")}, status=403)
        if u.get("src") == "embed" and not (embed_ok and embed_ok(request, u["fw"])):
            return web.json_response({"error": _("non disponibile nella cornice")}, status=403)
        request["user"] = u
        return await handler(request)
    app.middlewares.append(mw)
    app.add_routes([web.get("/login", h_login), web.post("/login", h_login), web.get("/auth/login", h_oidc_start),
                    web.get("/auth/callback", h_oidc_callback), web.get("/logout", h_logout), web.get("/api/me", h_me),
                    web.get("/embed", h_embed)])
    print("login:", ", ".join(filter(None, [f"OIDC ({OIDC_NAME}, {ISSUER})" if OIDC_ON else "", f"account locale {LOCAL_USER}" if LOCAL_ON else ""]))
          or "NESSUN METODO CONFIGURATO: nessuno può entrare (vedi docs/INSTALL-blueview.md)")
    if (ISSUER or CLIENT_ID) and not OIDC_ON: print("OIDC incompleto: servono OIDC_ISSUER, OIDC_CLIENT_ID, OIDC_CLIENT_SECRET e BLUEVIEW_URL")

if __name__ == "__main__" and sys.argv[1:2] == ["hash"]:
    import getpass
    a = getpass.getpass("Password: "); b = getpass.getpass("Ripeti: ")
    if a != b or len(a) < 10: sys.exit("Le password non coincidono o sono più corte di 10 caratteri.")
    print("LOCAL_ADMIN_PASSWORD_HASH=" + hash_password(a))
