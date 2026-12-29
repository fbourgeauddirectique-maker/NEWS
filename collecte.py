"""Collecte les flux RSS et range les articles par jour (heure de Paris) dans data/AAAA-MM-JJ.json."""
import html, json, re, sys, urllib.request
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
# média, rubrique, adresse. Les rubriques précises d'abord, « autre » (flux généraux) à la fin.
FLUX = [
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
DOSSIER = Path(__file__).resolve().parent / "data"


def propre(s, n=0):
    s = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(s or "")))
    s = re.sub(r"\s+", " ", s).strip()
    return s if not n or len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


def lire(flux):
    media, rub, url = flux
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; NouvellesDHier/2.0)"})
        racine = ET.fromstring(urllib.request.urlopen(req, timeout=25).read())
    except Exception as e:
        print("ECHEC", url, e)
        return None
    res = []
    for it in racine.iter("item"):
        try:
            d = parsedate_to_datetime(it.findtext("pubDate").strip()).astimezone(PARIS)
            u = it.findtext("link").strip().split("#")[0].split("?")[0]
            t = propre(it.findtext("title"))
        except Exception:
            continue
        if not t or not u.startswith("http"):
            continue
        img = next((x.get("url") for x in it.iter() if x.tag.split("}")[-1] in ("content", "thumbnail", "enclosure") and x.get("url")), "")
        res.append({"m": media, "c": rub, "t": t, "d": propre(it.findtext("description"), 200), "u": u, "i": img, "h": d.isoformat(timespec="minutes")})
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
            if not v or (v["c"] == "autre" and a["c"] != "autre"):
                tous[a["u"]] = a
        if tous:
            lignes = ",\n".join(json.dumps(a, ensure_ascii=False) for a in sorted(tous.values(), key=lambda a: (a["h"], a["u"])))
            f.write_text("[\n" + lignes + "\n]\n", "utf-8")
        print(j, len(tous), "articles")
    for f in DOSSIER.glob("????-??-??.json"):
        if f.stem < str(auj - timedelta(60)):
            f.unlink()


main()
