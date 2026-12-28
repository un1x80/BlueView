"""Posizione delle sedi per il globo degli attacchi: città italiane principali (lat, lon).

In firewalls.json si può mettere "city": "Perugia"; se manca si prova il nome della sede, altrimenti il centro dell'Italia.
Coordinate approssimate al centro città: servono solo a disegnare il punto d'arrivo degli archi.
"""
import unicodedata

ITALY = (42.5, 12.5)
CITIES = {
    "agrigento": (37.31, 13.58), "alessandria": (44.91, 8.61), "ancona": (43.62, 13.52), "aosta": (45.74, 7.32), "arezzo": (43.46, 11.88),
    "ascoli piceno": (42.85, 13.58), "asti": (44.9, 8.21), "avellino": (40.91, 14.79), "bari": (41.12, 16.87), "barletta": (41.32, 16.28),
    "belluno": (46.14, 12.22), "benevento": (41.13, 14.78), "bergamo": (45.7, 9.67), "biella": (45.57, 8.05), "bologna": (44.49, 11.34),
    "bolzano": (46.5, 11.35), "brescia": (45.54, 10.21), "brindisi": (40.64, 17.94), "cagliari": (39.22, 9.12), "caltanissetta": (37.49, 14.06),
    "campobasso": (41.56, 14.66), "caserta": (41.07, 14.33), "catania": (37.5, 15.09), "catanzaro": (38.91, 16.59), "chieti": (42.35, 14.17),
    "como": (45.81, 9.08), "cosenza": (39.3, 16.25), "cremona": (45.13, 10.02), "crotone": (39.08, 17.13), "cuneo": (44.38, 7.54),
    "enna": (37.57, 14.28), "fermo": (43.16, 13.72), "ferrara": (44.84, 11.62), "firenze": (43.77, 11.25), "foggia": (41.46, 15.54),
    "foligno": (42.95, 12.7), "forli": (44.22, 12.04), "frosinone": (41.64, 13.34), "genova": (44.41, 8.93), "gorizia": (45.94, 13.62),
    "grosseto": (42.76, 11.11), "imperia": (43.89, 8.03), "isernia": (41.59, 14.23), "l'aquila": (42.35, 13.4), "la spezia": (44.1, 9.82),
    "latina": (41.47, 12.9), "lecce": (40.35, 18.17), "lecco": (45.86, 9.4), "livorno": (43.55, 10.31), "lodi": (45.31, 9.5),
    "lucca": (43.84, 10.5), "macerata": (43.3, 13.45), "mantova": (45.16, 10.79), "massa": (44.04, 10.14), "matera": (40.67, 16.6),
    "messina": (38.19, 15.55), "milano": (45.46, 9.19), "modena": (44.65, 10.93), "monza": (45.58, 9.27), "napoli": (40.85, 14.27),
    "novara": (45.45, 8.62), "nuoro": (40.32, 9.33), "oristano": (39.9, 8.59), "padova": (45.41, 11.88), "palermo": (38.12, 13.36),
    "parma": (44.8, 10.33), "pavia": (45.19, 9.16), "perugia": (43.11, 12.39), "pesaro": (43.91, 12.91), "pescara": (42.46, 14.21),
    "piacenza": (45.05, 9.69), "pisa": (43.72, 10.4), "pistoia": (43.93, 10.91), "pordenone": (45.96, 12.66), "potenza": (40.64, 15.8),
    "prato": (43.88, 11.1), "ragusa": (36.93, 14.73), "ravenna": (44.42, 12.2), "reggio calabria": (38.11, 15.65), "reggio emilia": (44.7, 10.63),
    "rieti": (42.4, 12.86), "rimini": (44.06, 12.57), "roma": (41.9, 12.5), "rovigo": (45.07, 11.79), "salerno": (40.68, 14.77),
    "sassari": (40.73, 8.56), "savona": (44.31, 8.48), "siena": (43.32, 11.33), "siracusa": (37.08, 15.29), "sondrio": (46.17, 9.87),
    "spoleto": (42.73, 12.74), "taranto": (40.46, 17.25), "teramo": (42.66, 13.7), "terni": (42.56, 12.65), "torino": (45.07, 7.69),
    "trapani": (38.02, 12.51), "trento": (46.07, 11.12), "treviso": (45.67, 12.24), "trieste": (45.65, 13.78), "udine": (46.06, 13.24),
    "varese": (45.82, 8.83), "venezia": (45.44, 12.33), "verbania": (45.92, 8.55), "vercelli": (45.32, 8.42), "verona": (45.44, 10.99),
    "vibo valentia": (38.68, 16.1), "vicenza": (45.55, 11.55), "viterbo": (42.42, 12.11), "citta di castello": (43.46, 12.24),
    "assisi": (43.07, 12.62), "orvieto": (42.72, 12.11), "gubbio": (43.35, 12.58),
}

def _key(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().strip()
    return s

def locate(fw):
    """(lat, lon, preciso?) della sede di un firewall."""
    try:
        if fw.get("lat") is not None and fw.get("lon") is not None: return (float(fw["lat"]), float(fw["lon"]), True)
    except (TypeError, ValueError): pass
    for name in (fw.get("city"), fw.get("site"), fw.get("name")):
        k = _key(name)
        if k in CITIES: return (*CITIES[k], True)
        for c, ll in CITIES.items():          # "Milano · perimetrale", "Sede Perugia"…
            if c in k.replace("·", " ").split() or k.startswith(c + " "): return (*ll, True)
    return (*ITALY, False)
