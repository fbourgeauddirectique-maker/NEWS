"""Collecte les flux RSS et range les articles par jour (heure de Paris) dans data/AAAA-MM-JJ.json."""
import html, json, re, sys, unicodedata, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

FI = "https://www.francetvinfo.fr/%s.rss"
F24 = "https://www.france24.com/fr/%srss"
LM = "https://www.lemonde.fr/%s/rss_full.xml"
FIG = "https://www.lefigaro.fr/rss/figaro_%s.xml"
LIB = "https://www.liberation.fr/arc/outboundfeeds/rss-all/%s?outputType=xml"
OF = "https://www.ouest-france.fr/rss/%s"
GG = "https://news.google.com/rss/search?q=%s&hl=fr&gl=FR&ceid=FR:fr"
# média, rubrique, adresse. Les rubriques précises d'abord, « autre » (flux généraux) à la fin.
FLUX = [
    ("Radio Taïwan Int.", "taiwan", "https://www.rti.org.tw/fr/rss"),
    ("Le Monde", "taiwan", LM % "taiwan"),
    # Secours : le site de Radio Taïwan ne répond pas toujours à GitHub, Google Actualités reprend ses articles
    ("Google", "taiwan", GG % "site:rti.org.tw/fr+when:2d"),
    ("Google", "taiwan", GG % "intitle:Ta%C3%AFwan+when:2d"),
    ("Google", "taiwan", GG % "intitle:ta%C3%AFwanais+when:2d"),
    ("RFI", "taiwan", "https://www.rfi.fr/fr/tag/ta%C3%AFwan/rss"),
    ("RFI", "asie", "https://www.rfi.fr/fr/asie-pacifique/rss"),
    ("France 24", "asie", F24 % "asie-pacifique/"),
    ("Le Monde", "asie", LM % "asie-pacifique"),
    ("Libération", "asie", LIB % "category/international/asie-pacifique/"),
    *[("franceinfo", "asie", FI % f"monde/{x}") for x in ("asie", "chine", "japon", "inde", "coree-du-nord")],
    ("Courrier international", "asie", "https://www.courrierinternational.com/feed/rubrique/asie/rss.xml"),
    ("Nippon.com", "asie", "https://www.nippon.com/fr/feed/"),
    ("Yonhap", "asie", "https://fr.yna.co.kr/RSS/news.xml"),
    *[("franceinfo", c, FI % x) for c, x in [("politique", "politique"), ("monde", "monde"), ("economie", "economie"), ("sciences", "sciences"), ("sante", "sante"), ("culture", "culture"), ("sport", "sports")]],
    *[("France 24", c, F24 % x) for c, x in [("sport", "sports/"), ("culture", "culture/")]],
    *[("Le Monde", c, LM % x) for c, x in [("politique", "politique"), ("monde", "international"), ("economie", "economie"), ("planete", "planete"), ("sciences", "sciences"), ("sante", "sante"), ("tech", "pixels"), ("culture", "culture"), ("sport", "sport")]],
    *[("Le Figaro", c, FIG % x) for c, x in [("politique", "politique"), ("monde", "international"), ("economie", "economie"), ("sciences", "sciences"), ("sante", "sante"), ("tech", "secteur_high-tech"), ("culture", "culture"), ("sport", "sport")]],
    *[("Libération", c, LIB % f"category/{x}/") for c, x in [("politique", "politique"), ("monde", "international"), ("economie", "economie"), ("planete", "environnement"), ("sciences", "sciences"), ("culture", "culture"), ("sport", "sports")]],
    ("La Tribune", "economie", "https://www.latribune.fr/rss/rubriques/actualite.html"),
    ("Ouest-France", "monde", OF % "monde"), ("Ouest-France", "sport", OF % "sport"),
    ("franceinfo", "autre", FI % "titres"), ("France 24", "autre", F24 % ""),
    ("Le Monde", "autre", "https://www.lemonde.fr/rss/une.xml"), ("Le Figaro", "autre", FIG % "actualites"),
    ("Libération", "autre", LIB % ""), ("Ouest-France", "autre", OF % "une"),
]
PARIS = ZoneInfo("Europe/Paris")
TAIWAN = re.compile(r"\b(ta[iï]wan\w*|ta[iï]pei)\b", re.I)
ASIE = re.compile(r"\b(asie|asiatiques?|chine|chinoise?s?|p[ée]kin|xi jinping|hong-?\s?kong\w*|tibet\w*|japon|japonaise?s?|tokyo|cor[ée]e|(?:sud|nord)-cor[ée]en\w*|s[ée]oul|pyongyang|inde|new delhi|pakistan\w*|bangladesh\w*|n[ée]pal\w*|sri lanka\w*|birman\w*|tha[iï]land\w*|bangkok|vietnam\w*|cambodg\w*|laos|malaisie|singapour\w*|indon[ée]si\w*|philippin\w*|mongolie)\b", re.I)
# Médias francophones retenus parmi les résultats de Google Actualités
RETENUS = {"La Croix", "Les Echos", "Euronews.com", "Euronews", "TV5MONDE", "TV5MONDE Info", "L'Express", "Le Point", "20 Minutes", "BFM", "BFMTV", "RTBF", "RTS", "rts.ch", "Radio-Canada", "La Presse", "Le Devoir", "Le Soir", "Le Temps", "L'Humanité", "Challenges", "Capital", "TF1 Info", "Le HuffPost", "Asialyst", "RFI", "France 24", "Franceinfo", "franceinfo", "Le Monde", "Le Monde.fr", "Le Figaro", "Libération", "Ouest-France", "Courrier international", "La Tribune", "La Libre.be", "Sud Ouest", "Le Parisien", "L'Orient-Le Jour", "Le Grand Continent", "IRIS", "Yahoo Actualités"}
ALIAS = {"Le Monde.fr": "Le Monde", "Franceinfo": "franceinfo", "Euronews.com": "Euronews", "TV5MONDE Info": "TV5MONDE", "rts.ch": "RTS", "BFM": "BFMTV"}
# Rubrique la plus précise gagnante quand un article paraît dans plusieurs flux
RANG = {"autre": 0, "monde": 1, "asie": 3, "taiwan": 4}
DOSSIER = Path(__file__).resolve().parent / "data"


def propre(s, n=0):
    s = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(s or "")))
    s = re.sub(r"\s+", " ", s).strip()
    return s if not n or len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


ECHECS = {}


def cle(t):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFD", t.lower()))[:60]


def lire(flux):
    media, rub, url = flux
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; NouvellesDHier/2.0)", "Accept": "application/rss+xml, application/xml, text/xml, */*", "Accept-Language": "fr"})
        racine = ET.fromstring(urllib.request.urlopen(req, timeout=25).read())
    except Exception as e:
        print("ECHEC", url, e)
        ECHECS[url] = f"{type(e).__name__} {getattr(e, 'code', '')}".strip()
        return None
    res = []
    for it in racine.iter("item"):
        try:
            d = parsedate_to_datetime(it.findtext("pubDate").strip()).astimezone(PARIS)
            u = it.findtext("link").strip().split("#")[0]
            u = re.sub(r"[?&](utm_|xtor)[^&]*", "", u)
            t = propre(it.findtext("title"))
        except Exception:
            continue
        nom, resume = media, propre(it.findtext("description"), 200)
        if media == "Google":
            src = (it.findtext("source") or "").strip()
            t = t.removesuffix(" - " + src).strip()
            nom = "Radio Taïwan Int." if src.lower().startswith("rti") else ALIAS.get(src, src)
            if nom != "Radio Taïwan Int." and (src not in RETENUS or not TAIWAN.search(t)):
                continue
            # Pages de rubrique ou d'émission, pas des articles
            if re.search(r"Radio Taiwan International|^#|^Emissions$|^Programme du jour|^Journal de l.actualit", t):
                continue
            resume = ""
        if nom.startswith("Radio Ta"):
            t = re.sub(r"^\[[^\]]*\]\s*", "", t)
        if media == "Yonhap":
            t = re.sub(r"^(\([A-Z0-9 -]+\)\s*)+", "", t)
        c = rub
        if TAIWAN.search(t) and rub in ("autre", "monde", "asie"):
            c = "taiwan"
        elif ASIE.search(t) and rub in ("autre", "monde"):
            c = "asie"
        if not t or not u.startswith("http"):
            continue
        img = next((x.get("url") for x in it.iter() if x.tag.split("}")[-1] in ("content", "thumbnail", "enclosure") and x.get("url")), "")
        res.append({"m": nom, "c": c, "t": t, "d": resume, "u": u, "i": img, "h": d.isoformat(timespec="minutes")})
    return res


def main():
    DOSSIER.mkdir(exist_ok=True)
    auj = datetime.now(PARIS).date()
    with ThreadPoolExecutor(8) as ex:
        lots = list(ex.map(lire, FLUX))
    if not any(lots):
        sys.exit("Aucun flux n'a répondu")
    jours = {}
    for lot in lots:
        for a in lot or []:
            jours.setdefault(a["h"][:10], []).append(a)
    for n in range(4):  # aujourd'hui et les trois jours d'avant
        j = str(auj - timedelta(n))
        f = DOSSIER / f"{j}.json"
        tous = {a["u"]: a for a in (json.loads(f.read_text("utf-8")) if f.exists() else [])}
        for a in jours.get(j, []):
            v = tous.get(a["u"])
            if not v or RANG.get(a["c"], 2) > RANG.get(v["c"], 2):
                tous[a["u"]] = a
        # Un même titre du même média peut arriver par Google et par son propre flux : on garde le lien direct
        directs = {(a["m"], cle(a["t"])): a for a in tous.values() if "news.google.com" not in a["u"]}
        vus = set()
        for a in sorted(tous.values(), key=lambda a: a["u"]):
            if "news.google.com" in a["u"]:
                k = (a["m"], cle(a["t"]))
                if k in directs or k in vus:
                    d = directs.get(k)
                    if d:
                        d["c"] = "taiwan"
                    del tous[a["u"]]
                vus.add(k)
        if tous:
            lignes = ",\n".join(json.dumps(a, ensure_ascii=False) for a in sorted(tous.values(), key=lambda a: (a["h"], a["u"])))
            f.write_text("[\n" + lignes + "\n]\n", "utf-8")
        print(j, len(tous), "articles")
    # Journaux qui n'ont pas répondu, pour comprendre une rubrique vide
    (DOSSIER / "echecs.json").write_text(json.dumps(ECHECS, ensure_ascii=False, indent=1, sort_keys=True) + "\n", "utf-8")
    for f in DOSSIER.glob("????-??-??.json"):
        if f.stem < str(auj - timedelta(60)):
            f.unlink()


main()
