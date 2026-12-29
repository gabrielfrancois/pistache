"""Ce qu'elle sait faire sur Internet, d'un bout à l'autre : ouvrir le vrai site de quelqu'un, montrer des images, visiter plusieurs boutiques et comparer.
L'IA choisit quoi faire. Ici, le programme le fait en entier, sans s'arrêter sur la page de Google."""
import difflib
import json
import re
import time
from urllib.parse import quote, urlparse

from coeur import FAMILLES, _PRIX, _SECRET, a_chercher, est_ordre, grave, nettoie, colle_milliers, norm, phonetique, prix_lisible, score

IMAGES = "https://www.google.com/search?udm=2&q="
_PETITS = set("le la les l un une des du de d en a au aux et ou pour avec sans pas trop chez sur dans moins plus cher chers chere cheres prix petit petite bon marche".split())
_AUTOUR = set("prix actuel actuels solde promo promotion ttc ht a partir de des du le la l eur euros unite piece nouveau notre vente seulement d ancien habituel initial".split())
_BOUTON = re.compile(r"(sauvegarder|enregistrer|ajouter|ajoute|comparer|acheter|decouvrir|filtrer|trier|supprimer|resultats?|on adore|on aime|alimentee?|equipee?|compatible|fonctions?|type|capacite|contenance|voir)\b")
_PAS_UN_PRIX = re.compile(r"\b(livraison|livre|economise[zr]?|remise|cagnotte|cumule[zr]?|par mois|mensualite|mois|port|rembourse\w*|offerte?s?|reduction|bon d achat|eco ?part\w*|des \d+|a partir de \d+ d achat|au lieu de|avant|ancien prix|prix conseille|barre)\b")


def hote(url):
    return (urlparse(url).hostname or "").removeprefix("www.").removeprefix("fr.")


def pres(a, b):
    """De 0 à 1 : ces deux noms sonnent-ils pareil ?"""
    a, b = norm(a).replace(" ", ""), norm(b).replace(" ", "")
    if not a or not b:
        return 0
    return max(difflib.SequenceMatcher(None, a, b).ratio(), difflib.SequenceMatcher(None, phonetique(a), phonetique(b)).ratio())


def choisis(resultats, nom, adresse=lambda e: ""):
    """Le résultat qui porte ce nom, même mal entendu : par l'adresse du site, puis par le début de son titre. Sinon le premier, que le moteur de recherche juge le meilleur."""
    mots = [m for m in norm(nom).split() if m not in _PETITS]

    def points(e):
        h = hote(adresse(e)).rsplit(".", 1)[0]
        if len(mots) > 1 and len(mots[0]) > 3 and pres(h, mots[0]) >= 0.88:  # « Wikipédia sur la dyslexie » : le site nommé, pas une page qui en parle
            return 1.1 + score(e["nom"], nom)
        debut = " ".join(norm(e["nom"]).split()[:max(1, len(norm(nom).split()))])
        return max(1.05 * pres(h, nom), pres(debut, nom), 0.9 * score(e["nom"], nom))
    l = resultats[:8]
    if not l:
        return None
    mieux = max(l, key=points)
    return mieux if points(mieux) >= 0.72 else l[0]


def _resultats(mac, mots):
    l, fin = [], time.time() + 3
    while not l and time.time() < fin:
        l = mac.resultats(mots)
        if not l:
            time.sleep(0.25)
    return l


def _entre(mac, e):
    url = mac.adresse_de(e)
    if url:
        mac.site(url)
    else:
        mac.cliquer(e)
        mac.stabilise()


def va_sur(mac, nom):
    """Le site lui-même, pas la page de résultats. Renvoie son titre, ou "" si rien n'a été trouvé."""
    mac.recherche(nom)
    e = choisis(_resultats(mac, nom), nom, mac.adresse_de)
    if e is None:
        return ""
    _entre(mac, e)
    return mac.regarder()["titre"] or e["nom"]


CONSIGNE_RECHERCHE = """Décompose la demande en JSON, sans commentaire, avec ces champs dans cet ordre.
but : prix pour un produit à comparer ou à acheter avec un budget, page pour un contenu public à consulter, autre pour une personne, du privé, une action ou une demande ambiguë.
criteres : préférences subjectives, jugement de qualité et budget. Cette partie reste locale.
mots : un seul sujet concret avec ses caractéristiques objectives et références. Utilise uniquement les mots de la demande, corrige leur orthographe. Si la personne se reprend, garde la formulation finale. Ne répète ni le sujet ni les critères dans mots.
site : nom du site imposé ou chaîne vide. N'invente pas d'adresse.
Exemples :
une valise légère à petit prix → {"but":"prix","criteres":"à petit prix","mots":"valise légère","site":""}
trouve un excellent tutoriel de dessin → {"but":"page","criteres":"excellent","mots":"tutoriel dessin","site":""}
sur le site de Lunoria cherche la rubrique garanties → {"but":"page","criteres":"","mots":"garanties","site":"Lunoria"}
des skis, des skis de fond fiables sous 150 euros → {"but":"prix","criteres":"fiables sous 150 euros","mots":"skis de fond","site":""}
mon dossier → {"but":"autre"}"""


def budget(phrase):
    """Plafond en euros et borne stricte. Ne pas confondre une référence et un prix."""
    m = re.search(r"\b(moins de|sous|jusqu['’]à|au maximum|maximum de|budget de)\s+(\d+(?:[,.]\d{1,2})?)\s*(?:€|euros?\b)", phrase, re.I)
    if m:
        return float(m[2].replace(",", ".")), norm(m[1]) in ("moins de", "sous")


def demande_recherche(phrase, ordres):
    """Une recherche explicite et une recherche dans un navigateur nommé suivent le même parcours."""
    sujet, navigateur, explicite = phrase, None, False
    if ordres and ordres[-1][1][0] in ("recherche", "chercher_ou"):
        app, cmd = ordres[-1]
        if len(ordres) == 2 and ordres[0][1][0] == "ouvrir" and ordres[0][1][1] == app:
            ordres = ordres[-1:]
        if len(ordres) == 1 and (not app or app in FAMILLES["navigateur"]):
            explicite = bool(app or cmd[0] == "recherche")
            if app or (explicite and not a_chercher(phrase)):
                sujet, navigateur = cmd[1], app
                ordres = None
    if sujet_public(sujet, ordres, explicite):
        return sujet, navigateur


def sujet_public(phrase, ordres=None, explicite=False):
    """Limiter le planificateur aux recherches simples. Les fichiers, messages et tâches gardent leur parcours."""
    p = nettoie(phrase).strip(" .!?")
    n = norm(p)
    if ordres and any(app or cmd[0] not in ("chercher_ou", "recherche", "site", "site_de") for app, cmd in ordres):
        return False
    if (len(p) > 160 or _SECRET.search(n) or "@" in p or re.search(r"\d(?:[ .-]?\d){7}", p) or
            re.search(r"\b(?:mes|mon|ma|nos|moi meme|sms|textos?|imessages?|courriels?|contacts?|conversations?|patiente?s?|adresses?|dossiers?|documents?|fichiers?|mails?|messages?|photos?|images?|ici|cet ecran|cette page|puis|ensuite)\b", n)):
        return False
    if re.search(r"\b(?:sur|dans) le site (?:de|d|du)\b", n):
        return bool(re.match(r"(?:va|sur|dans|cherche|trouve|recherche)\b", n) and re.search(r"\b(?:cherche|trouve|recherche)\b", n))
    if re.search(r"\b(?:chez|dans|sur le site|un peu|une autre|un autre)\b", n):
        return False
    if explicite:
        return True
    if budget(p) and a_chercher("trouve un " + p):
        return bool(re.match(r"^(?:cherche|trouve|recherche)\b", n) or
                    (not est_ordre(phrase) and not re.match(r"^(?:a|lui|leur|que|si)\b", n)))
    return bool(a_chercher(p) or (re.match(r"^(?:une?|des) ", n) and a_chercher("trouve " + p)))


def plan_recherche(phrase, reponse):
    """Ne laisser sortir que des termes de la demande, jamais une URL proposée par le modèle."""
    try:
        plan, _ = json.JSONDecoder().raw_decode(reponse[reponse.index("{"):])
    except ValueError:
        return None
    if not isinstance(plan, dict) or plan.get("but") not in ("page", "prix"):
        return None
    mots, site = plan.get("mots"), plan.get("site") or ""
    if not isinstance(mots, str) or not isinstance(site, str):
        return None
    mots, site = mots.strip(), site.strip()
    if not _cles(mots) or not re.fullmatch(r"[\w ’'-]{2,100}", mots) or "_" in mots:
        return None
    dits = norm(phrase).split()
    if bool(site) != bool(re.search(r"\b(?:sur|dans) le site (?:de|d|du)\b", norm(phrase))):
        return None
    if site and (not re.fullmatch(r"[\w -]{2,40}", site) or not re.search(
            r"\ble site (?:de|d|du) " + re.escape(norm(site)) + r"\b", norm(phrase))):
        return None
    for mot in norm(mots).split():
        if mot in dits or mot in _PETITS:
            continue
        if not (mot.isalpha() and len(mot) >= 5 and any(d.isalpha() and pres(mot, d) >= .87 for d in dits)):
            return None
    return plan["but"], mots, site


def sur_site(mac, site, mots, veille, suivi):
    """Partir de la page officielle puis suivre un lien de navigation du même domaine."""
    suivi("Je cherche le site de " + site)
    if not va_sur(mac, site):
        return "Je n’ai pas identifié ce site."
    url, chargee = mac._page()
    domaine = hote(url)
    if not chargee or not url.startswith("https://") or pres(domaine.split(".")[0], site) < .8:
        return "Je ne peux pas confirmer que c’est le bon site."
    cles = [k for k in _cles(mots) if k not in {"rubrique", "page", "section", "onglet"}]
    liens = []
    for titre, lien in mac.liens():
        if not lien.startswith("https://") or hote(lien) != domaine or lien.split("#")[0] == url.split("#")[0]:
            continue
        if not titre or grave(titre+" "+lien, "") or urlparse(lien).username:
            continue
        if re.search(r"\b(?:acheter|ajouter|commander|payer|supprimer|deconnexion|panier|checkout|logout|delete|subscribe)\b", norm(titre+" "+lien)):
            continue
        points = sum(k in norm(titre) for k in cles)
        if points:
            liens.append((points, titre, lien))
    for _, titre, lien in sorted(liens, key=lambda x: -x[0])[:2]:
        veille()
        suivi("Je consulte " + titre[:60])
        mac.site(lien)
        arrivee, ok = mac._page()
        if ok and hote(arrivee) == domaine and not mac.page_absente():
            texte = norm(" ".join(mac.lire()))
            if arrivee.split("#")[0] != url.split("#")[0] and texte and all(k in texte for k in cles):
                return f"J’ai ouvert « {titre} » sur {domaine}."
    return "Je n’ai pas trouvé la rubrique demandée sur ce site."


def recherche_guidee(mac, plan, veille, suivi, limite=None):
    but, mots, site = plan
    if site:
        return sur_site(mac, site, mots, veille, suivi)
    if but == "prix" or limite:
        offres, vues = compare(mac, mots, suivi=suivi, visites=2, plafond=4, veille=veille, delai=1.8)
        if limite:
            plafond, strict = limite
            offres = [o for o in offres if o[2].endswith("€") or "euro" in o[2].lower()]
            offres = [o for o in offres if o[0] < plafond or (not strict and o[0] == plafond)]
        for valeur, nom, prix, boutique, url in offres[:3]:
            veille()
            if mac._page()[0] != url:
                mac.site(url)
            destination, chargee = mac._page()
            if not chargee or hote(destination) != boutique or mac.page_absente():
                continue
            if any(v == valeur and n == nom and complet for v, n, _, complet in _prix_affiches(mac, mots)):
                mac.montre_texte(nom)
                return conclusion([(valeur, nom, prix, boutique, url)], vues)
        if limite:
            return "Je n’ai pas pu vérifier d’offre respectant ton budget."
        return "Je n’ai pas pu vérifier de prix pour ce produit."
    suivi("Je cherche " + mots)
    mac.recherche(mots)
    return trouve_page(mac, mots, veille, suivi)


def trouve_page(mac, mots, veille, suivi):
    """Sélectionne un résultat pertinent puis vérifie la destination et son contenu."""
    recette = bool(re.search(r"\brecettes?\b", norm(mots)))
    ignores = _PETITS | {"bonne", "bonnes", "meilleure", "meilleur", "recette", "recettes", "facile"}
    cles = {m for m in norm(mots).split() if len(m) > 2 and m not in ignores}
    candidats = {}
    for e in _resultats(mac, mots):
        url = mac.adresse_de(e)
        if not url.startswith("https://") or not hote(url) or re.search(r"google\.[^/]+/|duckduckgo\.com/|/aclk\?", url):
            continue
        titre = norm(e["nom"])
        points = sum(m in titre for m in cles)
        if cles and not points:
            continue
        candidats.setdefault(url, points + int(recette and "recette" in titre))
    for url in sorted(candidats, key=candidats.get, reverse=True)[:3]:
        veille()
        suivi("Je consulte " + hote(url))
        mac.site(url)
        destination, chargee = mac._page()
        if not chargee or hote(destination) != hote(url) or mac.page_absente():
            continue
        lignes = mac.lire()
        texte = norm(" ".join(lignes))
        if not texte or sum(m in texte for m in cles) < (2 * len(cles) + 2) // 3:
            continue
        if recette:
            ingredients = next((l for l in lignes if re.match(r"^ingredients?\b", norm(l))), None)
            if not ingredients or not re.search(r"\b(preparation|etapes?|instructions|realisation)\b", texte):
                continue
            mac.montre_texte(ingredients)
            return f"J’ai ouvert la recette sur {hote(destination)}. J’y ai trouvé les ingrédients et la préparation."
        return f"J’ai ouvert la page sur {hote(destination)}."
    return "Je n’ai pas pu vérifier de page pertinente parmi les résultats."


def images(mac, quoi):
    return mac.site(IMAGES + quote(quoi))


def _cles(produit):
    return [m[:-1] if len(m) > 4 and m[-1] in "sx" else m for m in norm(produit).split() if m not in _PETITS and len(m) > 1]


def articles(lignes, produit, titre=""):
    """[(prix, nom, « prix affiché », tous les mots demandés y sont)] : les produits vendus sur cette page. Un prix sans le nom du produit juste à côté ne compte pas."""
    cles, r = _cles(produit), {}
    if not cles:
        return []
    # La page contient souvent l’orthographe corrigée par le moteur de recherche.
    vocabulaire = set(norm(" ".join(lignes)).split())
    for i, mot in enumerate(cles):
        if len(mot) >= 6 and mot.isalpha() and mot not in vocabulaire:
            proches = {x for x in vocabulaire if x.startswith(mot[:3]) and abs(len(x)-len(mot)) <= 1
                       and phonetique(x) == phonetique(mot) and difflib.SequenceMatcher(None, mot, x).ratio() >= .9}
            if proches:
                cles[i] = min(proches, key=lambda x: (len(x), x))
    lignes = [prix_lisible(l) for l in lignes]
    for i, l in enumerate(lignes):
        m = _PRIX.search(l) if len(l) < 160 else None
        if not m or _PAS_UN_PRIX.search(norm(l)):
            continue
        autour = set(norm(_PRIX.sub(" ", l)).split()) - _AUTOUR
        if autour and cles[0] not in norm(l):  # « 10€ remboursés » n'est pas le prix du produit
            continue
        proches = [l[:m.start()].strip(" -–:·|")]
        for x in reversed(lignes[max(0, i - 16):i]):  # au-dessus, sans dépasser le produit d'avant
            autre = _PRIX.search(x)
            if autre and autre[1] != m[1] and not _PAS_UN_PRIX.search(norm(x)):
                break
            proches.append(x)
        nom = next((x for x in proches if 4 < len(x) < 140 and cles[0] in norm(x) and not _BOUTON.match(norm(x))), None)
        v = float(colle_milliers(m[1]).replace(",", "."))
        if nom and v > 0.5 and (nom not in r or v < r[nom][0]):
            r[nom] = (v, nom, m[0].strip(), all(k in norm(nom) for k in cles))
    accessoire = re.compile(rf"\b(pour|pr|avec|de|d|sous|support|bac|tapis|housse|filtre|piece)s? (\w+ )?{re.escape(cles[0])}")
    vrais = [x for x in r.values() if not accessoire.search(norm(x[1]))]  # « support pour égouttoir » n'est pas un égouttoir
    if len(r) < 2 and cles[0] in norm(titre):  # le rayon lui-même : « Samsung Jet 60 » chez les aspirateurs, sans que le mot soit répété
        for i, l in enumerate(lignes):
            m = _PRIX.search(l) if len(l) < 160 else None
            if not m or _PAS_UN_PRIX.search(norm(l)) or set(norm(_PRIX.sub(" ", l)).split()) - _AUTOUR:
                continue
            nom = next((x for x in reversed(lignes[max(0, i - 4):i]) if 5 < len(x) < 90 and len(norm(x).split()) > 1 and re.search(r"[a-z]{3}", norm(x)) and not _PRIX.search(x) and not _BOUTON.match(norm(x)) and not _PAS_UN_PRIX.search(norm(x))), None)
            if nom and nom not in r:
                r[nom] = (float(colle_milliers(m[1]).replace(",", ".")), nom, m[0].strip(), len(cles) == 1)
        vrais = [x for x in r.values() if not accessoire.search(norm(x[1]))]
    return sorted(vrais, key=lambda x: x[0])


def _prix_affiches(mac, produit, delai=3):
    """Les prix d'une boutique arrivent souvent après le reste de la page : on attend qu'ils soient là, puis que leur nombre ne bouge plus."""
    avant, fin = [], time.time() + delai
    titre = mac.regarder()["titre"]
    while True:
        lignes = mac.lire()
        a = articles(lignes, produit, titre)
        if not a and time.time() > fin - delai / 2 and not any("€" in x for x in lignes):
            return []
        if a and len(a) == len(avant) or time.time() > fin:
            return a or avant
        avant = a
        time.sleep(0.35)


def compare(mac, produit, chez=(), suivi=lambda t: None, visites=4, plafond=7, veille=lambda: None, delai=3):
    """Visite les boutiques une par une et relève les prix. Renvoie ([(prix, nom, « prix affiché », boutique, adresse)] du moins cher au plus cher, boutiques vues)."""
    trouves, vues, essais = [], [], 0
    demandes = [f"{produit} {x}" for x in chez] if chez else [f"{produit} prix"]
    pages = []
    for q, magasin in zip(demandes, chez or [""]):
        mac.recherche(q)
        l = [(mac.adresse_de(e), e["nom"]) for e in _resultats(mac, produit)]
        l = [(u, t) for u, t in l if u]
        if magasin:
            l = sorted(l, key=lambda x: -pres(hote(x[0]).rsplit(".", 1)[0], magasin))[:2]  # la première page n'est pas toujours une liste de produits
        pages += l
    fait = set()
    for url, _ in pages:
        h = hote(url)
        if not h or not url.startswith("https://") or urlparse(url).username:
            continue
        if h in fait or len(vues) >= max(visites, len(chez)) or essais >= plafond:
            continue
        if not chez:
            fait.add(h)
        essais += 1
        veille()
        suivi(f"Je regarde sur {h}")
        mac.site(url)
        if hote(mac._page()[0]) != h or mac.page_absente():
            continue
        a = _prix_affiches(mac, produit, delai=delai)
        if a:
            vues.append(h)
            fait.add(h)
            trouves += [(v, nom, p, h, url, tout) for v, nom, p, tout in a]
    if any(x[5] for x in trouves):  # « en inox » : seulement ceux qui le sont
        trouves = [x for x in trouves if x[5]]
    return sorted((x[:5] for x in trouves), key=lambda x: x[0]), vues


def rapport(trouves, vues, maxi=12):
    """Ce que l'IA reçoit : les prix relevés, déjà triés."""
    if not trouves:
        return ""
    un = {}
    for x in trouves:
        un.setdefault(x[3], x)
    return ("Boutiques visitées : " + ", ".join(vues) + ".\nPrix relevés, du moins cher au plus cher :\n" + "\n".join(f"- {n[:90]} : {p} chez {h}" for _, n, p, h, _ in trouves[:maxi])
            + "\nLe moins cher de chaque boutique : " + " ; ".join(f"{h} {x[2]} ({x[1][:50]})" for h, x in un.items()))


def conclusion(trouves, vues, chez=()):
    v, nom, p, h, _ = trouves[0]
    autre = next((x for x in trouves if x[3] != h), None)
    return (f"Le moins cher que j'ai trouvé : {nom.rstrip('.')}, {p} chez {h}." + (f" Ensuite {autre[1].rstrip('.')}, {autre[2]} chez {autre[3]}." if autre else "")
            + f" J'ai regardé {len(vues)} boutique{'s' if len(vues) > 1 else ''} : {', '.join(vues)}."
            + "".join(f" Je n'ai pas pu lire de prix chez {x}." for x in chez if not any(pres(h.rsplit('.', 1)[0], x) >= 0.6 for h in vues)))


_VIDES = set("""trouve trouver cherche chercher site page pour leur leurs quel quelle quels quelles combien comment dans avec entre chez sur moi dis donne montre affiche compare comparer est ce que qui les des une
numero va vas aller ouvre puis ensuite faut fait faire elle son ses mon mes""".split())
_SANS_INTERET = re.compile(r"\b(mentions? legales?|cookies?|confidentialite|cgv|cgu|conditions|connexion|connecter|inscription|panier|facebook|instagram|linkedin|youtube|twitter|newsletter|accessibilite|accueil|aller au|passer au|langue|english)\b")


def _racines(mots):
    """« déclarer un arrêt » -> {decla, arret} : assez pour reconnaître « déclaration d'arrêt »."""
    return {m[:5] for m in norm(mots).split() if (len(m) > 3 or any(c.isdigit() for c in m) and len(m) > 1) and m not in _VIDES}


def explore(mac, mots, suivi=lambda t: None, place=2800, plafond=45):
    """Fouille le site affiché : ouvre d'abord les rubriques dont le nom ressemble à ce qu'on cherche, et relève les lignes qui en parlent. Renvoie du texte, ou "".
    Pas de nombre de pages fixé : elle continue tant que les pages apprennent quelque chose et que ce qu'elle a relevé tient dans `place` (ce que l'IA lira), et s'arrête dès qu'une page dit tout ou que trois de suite n'ont rien donné."""
    depart = mac.regarder()
    site = hote(depart.get("url") or "")
    cles = _racines(mots) - _racines(site.replace(".", " "))
    if not site or not cles:
        return ""
    bonus = {"conta", "coord", "horai", "acces"} if re.search(r"\b(telephone|adresse|horaires?|mail|joindre|contacter|ouvert\w*|ferme)\b", norm(mots)) else set()
    vues, file, notes, au_hasard = {(depart.get("url") or "").split("#")[0].rstrip("/")}, {}, [], 0

    def range_(vue):
        for t, u in mac.liens():
            u = u.split("#")[0]
            if u and hote(u) == site and u.rstrip("/") not in vues and u not in file and not _SANS_INTERET.search(norm(t)) and not re.search(r"\.(pdf|docx?|xlsx?|zip|jpe?g|png|ics)($|\?)|[?&=]https?(:|%3a)", u, re.I):
                plan = 1.5 if re.fullmatch(r"plan (du|de ce) site|sitemap", norm(t)) else 0  # il liste toutes les rubriques, même celles que le menu cache
                file[u] = (plan or len(cles & (_racines(t) | _racines(re.sub(r"\W+|_", " ", urlparse(u).path)))) + bool(bonus & _racines(t)), -len(file), t)

    def releve(titre, url):
        lignes, pris = [l for l in mac.lire() if len(l) < 600], []
        points = [len(cles & _racines(l)) for l in lignes]
        tete = len(cles & _racines(titre))
        for i in sorted((i for i, p in enumerate(points) if p), key=lambda i: (-points[i], i))[:5]:
            pris += [j for j in (i, i + 1) if j < len(lignes) and j not in pris]
        if tete:  # la page porte sur le sujet : son début compte, même sans répéter les mots
            debut = max((j for j, l in enumerate(lignes) if norm(l)[:25] and norm(l)[:25] == norm(titre)[:25]), default=0)  # après les menus
            pris += [j for j in range(debut, min(debut + 10, len(lignes))) if j not in pris]
        if pris:
            texte = " | ".join(lignes[j][:220] for j in sorted(pris))
            neuf = {l[:80] for l in texte.split(" | ")} - deja
            deja.update(neuf)
            notes.append((2 * tete + max(points, default=0), url, f"Page « {titre[:70]} » : {texte[:700]}"))
            return max(points, default=0) if neuf else 0
        return 0
    range_(depart)
    racine = "https://" + (urlparse(depart["url"]).hostname or "") + "/"
    if racine.rstrip("/") not in vues:
        file[racine] = (0, 1, "accueil")  # toutes les rubriques partent de là
    fin, deja, vide, bonnes = time.time() + plafond, set(), 0, 0
    termes = " ".join(m for m in re.sub(r"[^\w'’-]+", " ", mots).split() if (len(norm(m)) > 3 or any(x.isdigit() for x in m)) and norm(m) not in _VIDES and norm(m) not in norm(site))
    mac.recherche(f"site:{site} {termes}")  # le moteur connaît les pages profondes que le menu cache
    for e in _resultats(mac, termes)[:6]:
        u = mac.adresse_de(e).split("#")[0]
        if u and hote(u) == site and u.rstrip("/") not in vues and not re.search(r"\.(pdf|docx?|xlsx?|zip)($|\?)", u, re.I) and sum(f[0] >= 9 for f in file.values()) < 2:
            file[u] = (9 + len(cles & _racines(e["nom"])), -len(file), e["nom"])
    while file and time.time() < fin and vide < 3 and bonnes < 2 and sum(len(n[2]) for n in notes) < 1.5 * place:
        url = max(file, key=lambda u: file[u][:2])
        note, _, nom = file.pop(url)
        if not note:
            au_hasard += 1
            if au_hasard > 3:
                break
        suivi(f"Je regarde la rubrique {nom[:40]}")
        vues.add(url.rstrip("/"))
        mac.site(url)
        vue = mac.regarder()
        appris = releve(vue["titre"], url)
        vide = 0 if appris else vide + 1
        bonnes += appris >= len(cles)  # une même ligne parle de tout ce qu'elle cherche
        range_(vue)
    if not notes:
        return ""
    notes.sort(key=lambda x: -x[0])
    mac.site(notes[0][1])  # la page la plus utile reste affichée
    return "\n".join(n[2] for n in notes[:4])


def passage(mac, demande, veille):
    """Cherche dans le document entier et cite uniquement les lignes réellement lues."""
    url = mac._page()[0]
    fen = mac._fenetre()
    def ici():
        return mac._navigateur_devant() and mac._fenetre() == fen and mac._page()[0] == url
    if not url or not ici():
        return "Je ne vois pas la page à parcourir."
    mots_vides = set("les des une cette cet sur dans par pour avec quelle quelles quels quel combien quand trouve trouvee trouvees est sont dit indique indiques mentionne affiche passage section partie concernant propos parle sujet moi page".split())
    def termes(t):
        return {x for x in norm(t).split() if (len(x) > 2 or x.isdigit()) and x not in mots_vides}
    cles = termes(demande)
    if not cles:
        return "Quel passage veux-tu retrouver ?"
    lignes = mac.lire(limite=8, maxi=30000)
    veille()
    candidats = []
    for i, ligne in enumerate(lignes):
        if ligne.startswith("Texte qu'elle a sélectionné"):
            continue
        commun = termes(ligne) & cles
        if not commun:
            continue
        voisins = " ".join(lignes[i:i+3])
        couverture = len(cles & termes(voisins))
        if couverture >= max(1, (len(cles)*2+2)//3):
            candidats.append((couverture, len(commun), int(bool(re.search(r"\d", ligne))), -i))
    if not ici():
        return "La page a changé pendant la recherche."
    if not candidats:
        return "Je n’ai pas trouvé ce passage dans le texte accessible de la page."
    i = -max(candidats)[-1]
    ligne = lignes[i]
    veille()
    if not ici():
        return "La page a changé pendant la recherche."
    mac.montre_texte(ligne[:160])
    extrait = ligne
    if len(ligne) < 70 and i+1 < len(lignes):
        extrait += "\n" + lignes[i+1]
    if len(extrait) > 700:
        pos = max((extrait.lower().find(m) for m in cles), default=0)
        debut = max(0, pos-200)
        extrait = ("…" if debut else "") + extrait[debut:debut+660] + "…"
    return extrait
