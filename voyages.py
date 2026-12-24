"""Trains : comprendre « les Nantes-Saumur de demain, le plus lent », lire les résultats, trier. Aucune IA, aucun chiffre deviné."""
import datetime as dt
import difflib
import os
import re
from urllib.parse import urlencode

from coeur import colle_milliers, norm, phonetique

_GARES = None
MOIS = "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split()
JOURS = "lundi mardi mercredi jeudi vendredi samedi dimanche".split()
_VIDES = set("""le la les un une des du de d a au aux et ou pour dans sur avec par en est qui que quel quelle quels quelles moi me m tu te il elle on se ne pas plus moins cher chere
train trains tgv ter ouigo billet billets trajet trajets horaire horaires demain matin midi soir apres avant vers entre depuis jusqu prochain prochaine lent lente long longue rapide court courte
premier dernier direct directs cherche trouve affiche montre dis donne regarde prends va vas site trainline sncf connect gare heure heures h aujourd hui fait faire puis ensuite partir part arrive arriver
aller retour semaine jour date prix tarif voir veux voudrais faut lundi mardi mercredi jeudi vendredi samedi dimanche""".split() + MOIS)
CRITERES = (("lent", r"plus (lente?s?|longue?s?)"), ("rapide", r"plus (rapides?|courte?s?|vite)"), ("moins_cher", r"moins cher(e|s|es)?|plus economique|meilleur prix|pas cher"), ("plus_cher", r"plus cher(e|s|es)?"),
            ("premier", r"premiers?|plus tot"), ("dernier", r"derniers?|plus tard(?! que)"))
NOMS = {"lent": "Le plus lent", "rapide": "Le plus rapide", "moins_cher": "Le moins cher", "plus_cher": "Le plus cher", "premier": "Le premier", "dernier": "Le dernier"}


def gares():
    """{nom normalisé: (numéro, nom, grande gare)}"""
    global _GARES
    if _GARES is None:
        _GARES = {}
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gares.tsv"), encoding="utf-8") as f:
            for l in f:
                n, nom, grande = l.rstrip("\n").split("\t")
                cle = norm(nom)
                if cle and (cle not in _GARES or grande == "1" and not _GARES[cle][2]):
                    _GARES[cle] = (n, nom, grande == "1")
    return _GARES


def _exactes(mots):
    """[(début, fin, gare)] : le nom le plus long d'abord, sans chevauchement."""
    g, i, r = gares(), 0, []
    while i < len(mots):
        for n in range(min(6, len(mots) - i), 0, -1):
            cle = " ".join(mots[i:i + n])
            if cle in g and not all(m in _VIDES for m in mots[i:i + n]) and not (n == 1 and len(cle) < 3) and (n > 1 or g[cle][2] or len(cle) > 4):
                r.append((i, i + n, g[cle]))
                i += n
                break
            st = re.sub(r"\bst\b", "saint", re.sub(r"\bste\b", "sainte", cle))
            if st != cle and st in g:
                r.append((i, i + n, g[st]))
                i += n
                break
        else:
            i += 1
    return r


def _proches(mots, pris):
    """Une gare mal transcrite (« Nantes au mur ») : cherchée au son, seulement parmi ce qui n'est pas déjà compris."""
    sons = [(k, phonetique(k), v) for k, v in gares().items() if len(k) > 3]
    mieux = None
    for i in range(len(mots)):
        for n in (1, 2, 3, 4):
            if i + n > len(mots) or any(j in pris for j in range(i, i + n)) or all(m in _VIDES and m not in ("au", "la", "le") for m in mots[i:i + n]):
                continue
            s = phonetique(" ".join(mots[i:i + n]))
            if len(s) < 4:
                continue
            for k, p, v in sons:
                if abs(len(p) - len(s)) <= 1 and len(set(p) & set(s)) >= min(len(set(p)), len(set(s))) - 1:
                    r = difflib.SequenceMatcher(None, s, p).ratio() + (0.05 if v[2] else 0)
                    if r >= 0.87 and (mieux is None or r > mieux[0]):
                        mieux = (r, i, i + n, v)
    return mieux and (mieux[1], mieux[2], mieux[3])


def jour(n, auj=None):
    """La date dite, ou None."""
    auj = auj or dt.date.today()
    if re.search(r"\bapres demain\b", n):
        return auj + dt.timedelta(2)
    if re.search(r"\bdemain\b", n):
        return auj + dt.timedelta(1)
    if re.search(r"\b(aujourd hui|ce (matin|midi|soir)|cet apres midi|tout a l heure)\b", n):
        return auj
    m = re.search(r"\b(\d{1,2}|premier|1er) (" + "|".join(MOIS) + r")( \d{4})?\b", n)
    if m:
        j = 1 if m[1] in ("premier", "1er") else int(m[1])
        try:
            d = dt.date(int(m[3] or auj.year), MOIS.index(m[2]) + 1, j)
            return d if m[3] or d >= auj else d.replace(year=d.year + 1)
        except ValueError:
            return None
    m = re.search(r"\b(" + "|".join(JOURS) + r")\b", n)
    if m:
        return auj + dt.timedelta((JOURS.index(m[1]) - auj.weekday() - 1) % 7 + 1)
    return None


def heures(n):
    """(au plus tôt, au plus tard) en minutes."""
    m = re.search(r"\b(apres|a partir de|des|avant|vers|a) (\d{1,2}) ?h(eures?)? ?(\d{2})?\b", n)
    if m:
        t = int(m[2]) * 60 + int(m[4] or 0)
        return {"avant": (0, t), "vers": (max(0, t - 60), t + 90), "a": (max(0, t - 60), t + 90)}.get(m[1], (t, 1440))
    if re.search(r"\bapres midi\b", n):
        return 720, 1080
    if re.search(r"\bmatin(ee)?\b", n):
        return 0, 720
    if re.search(r"\b(soir|soiree)\b", n):
        return 1020, 1440
    return 0, 1440


def criteres(n):
    n = re.sub(r"\bles plus tard\b", "", n)
    return [c for c, motif in CRITERES if re.search(r"\b(" + motif + r")\b", n)]


def comprends(phrase, auj=None):
    """{"depart", "arrivee", "date", "criteres", "de", "a", "direct"} ou None si ce n'est pas une demande de trains."""
    n = norm(phrase)
    parle = bool(re.search(r"\b(trains?|tgv|ter|ouigo|trainline|train line|sncf|billets? de train)\b", n))
    date, crit = jour(n, auj), criteres(n)
    if not parle and not (date and (crit or re.search(r"\b(trajets?|horaires?|billets?)\b", n))):
        return None
    if re.search(r"\b(aller retour|retour le|avion|vols?|bus|voiture|covoiturage|achete|reserve|paye|commande)\b", n):
        return None  # plus riche qu'un aller simple à consulter : l'IA s'en charge
    mots = n.split()
    trouvees = _exactes(mots)
    if len(trouvees) == 1 and (parle or date and crit):
        proche = _proches(mots, set(range(trouvees[0][0], trouvees[0][1])))
        if proche:
            trouvees = sorted([*trouvees, proche], key=lambda x: x[0])
    if len(trouvees) > 2:  # « de X à Y » l'emporte sur un nom de gare qui est aussi un mot courant
        precis = [t for t in trouvees if t[0] and mots[t[0] - 1] in ("de", "d", "a", "entre", "et", "vers", "depuis", "jusqu", "pour")]
        trouvees = precis if len(precis) == 2 else [t for t in trouvees if t[2][2]] or trouvees
    if len(trouvees) != 2 or trouvees[0][2][0] == trouvees[1][2][0]:
        return None
    (d1, _, a), (d2, _, b) = trouvees
    avant = lambda i: mots[i - 1] if i else ""
    if avant(d1) in ("a", "vers", "pour") and avant(d2) in ("de", "d", "depuis"):  # « pour Saumur depuis Nantes »
        a, b = b, a
    de, au = heures(n)
    return {"depart": a, "arrivee": b, "date": date or auj or dt.date.today(), "criteres": crit, "de": de, "a": au, "direct": bool(re.search(r"\bdirects?\b", n))}


def adresse(v):
    """La page de résultats de Trainline, sans passer par son formulaire."""
    h = "00:00" if v["de"] == 0 else f"{v['de'] // 60:02d}:{v['de'] % 60:02d}"
    return "www.thetrainline.com/book/results?" + urlencode({
        "journeySearchType": "single", "origin": f"urn:trainline:generic:loc:{v['depart'][0]}", "destination": f"urn:trainline:generic:loc:{v['arrivee'][0]}",
        "outwardDate": f"{v['date'].isoformat()}T{h}:00", "outwardDateType": "departAfter", "lang": "fr", "transportModes[]": "mixed"})


_HEURE = re.compile(r"\b(\d{1,2})[:h](\d{2})\b")


def lis(lignes):
    """Les trains affichés. Pendant le chargement, Trainline cache de faux trains (11:30 → 11:30, 85 €) : ils sont écartés."""
    trains, t = [], None
    for l in lignes:
        l = colle_milliers(l).replace("\u00a0", " ").replace("\u202f", " ")
        m = re.match(r"\s*Départ à (\d{1,2}):(\d{2})", l)
        if m:
            t = {"depart": int(m[1]) * 60 + int(m[2]), "arrivee": None, "duree": None, "changements": None, "prix": None}
            trains.append(t)
        if t is None:
            continue
        m = re.search(r"Arrivée à (\d{1,2}):(\d{2})", l)
        if m and t["arrivee"] is None:
            t["arrivee"] = int(m[1]) * 60 + int(m[2])
        m = re.search(r"\b(?:(\d+) ?h(?:eures?)?\b)? ?(?:(\d+) ?m(?:in(?:utes?)?)?\b)?(?=\s*(?:,|$))", re.sub(r"\d{1,2}:\d{2}", "", l).strip())
        m = m if m and (m[1] or m[2]) else re.search(r"\b(\d+) heures?(?: (\d+) minutes?)?|\b()(\d+) minutes?", l)
        if m and m.re.groups > 2 and m[4]:
            m = {1: None, 2: m[4]}
        if m and (m[1] or m[2]) and t["duree"] is None and t["arrivee"] is not None:
            t["duree"] = int(m[1] or 0) * 60 + int(m[2] or 0)
        m = re.search(r"(\d+) corresp", l)
        if m and t["changements"] is None:
            t["changements"] = int(m[1])
        m = re.search(r"(\d+(?:[.,]\d{1,2})?) ?€", l)
        if m and t["changements"] is not None:
            p = float(m[1].replace(",", "."))
            t["prix"] = p if t["prix"] is None else min(t["prix"], p)
        if re.match(r"\s*(Plus tard|Votre sélection|Informations sur nos résultats)", l):
            t = None
    bons, vus = [], set()
    for x in trains:
        cle = (x["depart"], x["arrivee"], x["duree"], x["changements"])
        if x["arrivee"] is None or not x["duree"] or x["depart"] == x["arrivee"] or cle in vus:
            continue
        vus.add(cle)
        bons.append(x)
    return bons


def choisis(trains, v, critere=None):
    """Le train demandé, choisi par le calcul. None s'il n'y en a aucun."""
    l = [t for t in trains if v["de"] <= t["depart"] <= v["a"] and (not v["direct"] or not t["changements"])]
    if critere in ("moins_cher", "plus_cher"):
        l = [t for t in l if t["prix"] is not None]
    if not l:
        return None
    cle = {"lent": lambda t: (-t["duree"], t["depart"]), "rapide": lambda t: (t["duree"], t["depart"]), "moins_cher": lambda t: (t["prix"], t["duree"]), "plus_cher": lambda t: (-t["prix"], t["duree"]),
           "premier": lambda t: t["depart"], "dernier": lambda t: -t["depart"]}[critere or "premier"]
    return min(l, key=cle)


def _h(m):
    return f"{m // 60 % 24} h {m % 60:02d}" if m % 60 else f"{m // 60 % 24} h"


def _d(m):
    return f"{m // 60} h {m % 60:02d}" if m >= 60 else f"{m} minutes"


def _p(p):
    return (f"{p:.2f}".replace(".", ",") if p % 1 else f"{p:.0f}") + " euros"


def dis(t):
    c = t["changements"]
    return (f"part à {_h(t['depart'])} et arrive à {_h(t['arrivee'])}, soit {_d(t['duree'])}, " + ("direct" if not c else "une correspondance" if c == 1 else f"{c} correspondances")
            + (f", à {_p(t['prix'])}" if t["prix"] is not None else ", sans prix affiché"))


def reponse(trains, v):
    """(phrase à dire, train à montrer)"""
    quand = f"{JOURS[v['date'].weekday()]} {v['date'].day} {MOIS[v['date'].month - 1].replace('fevrier', 'février').replace('aout', 'août').replace('decembre', 'décembre')}"
    titre = f"{v['depart'][1]} – {v['arrivee'][1]}, {quand}."
    l = [t for t in trains if v["de"] <= t["depart"] <= v["a"] and (not v["direct"] or not t["changements"])]
    if not l:
        return f"{titre} Je ne vois aucun train {'direct ' if v['direct'] else ''}à ces horaires.", None
    choix = [(c, choisis(trains, v, c)) for c in v["criteres"]]
    choix = [(c, t) for c, t in choix if t]
    if choix:
        return titre + " " + " ".join(f"{NOMS[c]} {dis(t)}." for c, t in choix), choix[0][1]
    eco, vite = choisis(trains, v, "moins_cher"), choisis(trains, v, "rapide")
    n = f"{len(l)} trains" if len(l) > 1 else "un seul train"
    return f"{titre} J'en vois {n}. Le premier part à {_h(min(t['depart'] for t in l))}, le dernier à {_h(max(t['depart'] for t in l))}." + (f" Le moins cher {dis(eco)}." if eco else "") + ("" if vite is eco else f" Le plus rapide {dis(vite)}."), eco or vite
