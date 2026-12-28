"""Ce qu'elle veut dire, d'après le contexte : un onglet, une commande du menu, un texte à recopier ou à composer, une page qui défile. Des règles générales, sans aucun nom de site ni d'application."""
import difflib
import math
import re

from coeur import nettoie, norm, phonetique

_VIDES = set("l le la les un une des de du d mon ma mes ton ta tes son sa ses ce cet cette ces au aux a en et sur dans pour avec moi me onglet onglets page fenetre ouvert ouverte tu peux nouvelle nouveau nouvel qui est".split())


def _mots(t, vides=_VIDES):
    tous = norm(t).split()
    return [m for m in tous if m not in vides] or tous


def pareil(a, b):
    """De 0 à 1 : ces deux mots sont-ils le même, à l'orthographe, au pluriel ou à l'oreille près ?"""
    if a == b:
        return 1.0
    if min(len(a), len(b)) < 3:
        return 0.0
    if a.rstrip("sex") == b.rstrip("sex") and len(a.rstrip("sex")) > 2:
        return 0.96
    r = difflib.SequenceMatcher(None, a, b).ratio()
    pa, pb = phonetique(a), phonetique(b)
    return max(r, 0.9 if pa == pb and len(pa) > 2 else 0)


def titres_proches(dit, titres, seuil=0.8):
    """Les rangs des titres qui contiennent ce qu'elle a dit : « Google Docs sur Boucle » désigne « Boucles - Google Docs »."""
    voulus, notes = _mots(dit), []
    for i, t in enumerate(titres):
        dedans = norm(t).split()
        if voulus and dedans:
            note = sum(max(pareil(v, d) for d in dedans) for v in voulus) / len(voulus)
            entier = [d for d in _mots(t)]
            if all(max(pareil(d, v) for v in voulus) >= 0.9 for d in entier):  # « la mairie de Rodez » pour l'onglet « Rodez »
                note = max(note, 0.85)
            notes.append((note, i))
    haut = max((n for n, _ in notes), default=0)
    return [i for n, i in notes if n >= max(seuil, haut - 0.02)]


def onglet_demande(phrase):
    """« va sur l'onglet Boucles », « ouvre l'onglet Google Docs » -> le nom dit, sinon None."""
    m = re.fullmatch(r"(?:va|vas|passe|bascule|reviens|retourne|ouvre|affiche|montre|mets)(?:[- ]?moi)?\s+(?:sur |à |dans )?(?:l'|mon |cet |un |le |les )?onglet\s+(?:de |du |des |d'|sur |avec |où il y a |qui s'appelle )?(?:la |le |l'|les )?(.{2,80}?)[\s.!?]*", nettoie(phrase).replace("’", "'"), re.I)
    if not m or re.fullmatch(r"(suivant|precedent|d avant|avant|d apres|vide|a (gauche|droite)|prive\w*|(de |en )?navigation privee?)", norm(m[1])):
        return None
    return m[1]


def onglet_a_fermer(phrase):
    """« ferme l'onglet Doctolib » -> « Doctolib », sinon None."""
    m = re.fullmatch(r"(?:ferme|enlève|enleve|quitte|supprime)(?:[- ]?moi)?\s+(?:l'|mon |cet |un |le )?onglet\s+(?:de |du |des |d'|sur |avec |où il y a |qui s'appelle )?(?:la |le |l'|les )?(.{2,80}?)[\s.!?]*", nettoie(phrase).replace("’", "'"), re.I)
    return None if not m or re.match(r"(actuel|en cours|affiche|ouvert|suivant|precedent|d avant|d apres|a (gauche|droite)|la|ici|qui)\b", norm(m[1])) or re.search(r"\b(et|puis)\b", norm(m[1])) else m[1]


# ---------------------------------------------------------------- un fichier ou un dossier de ce Mac
def epelle(phrase):
    """« O-M-E-G-A » ou « O. M. E. G. A. » -> « OMEGA » : un nom dit lettre à lettre."""
    colle = lambda m: re.sub(r"[-. ]", "", m[0]).upper()
    return re.sub(r"\b[A-Z](?: [A-Z]){2,}\b", colle, re.sub(r"\b[A-Za-z](?:(?:-|\.\s?)[A-Za-z]){2,}\b", colle, phrase))


_CHERCHE_F = r"(?:re)?trouve(?:r|s|z)?|(?:re)?cherche(?:r|s|z)?|ouvr(?:e|es|ir)|affiche(?:r|s|z)?|montre(?:r|s|z)?|localise(?:r|s)?|ou (?:est|sont|se trouve|j ai (?:mis|range))|ailles|va|vas|aller|regarde(?:r|s)?|donne(?:r|s)?"
_PLACE = r"(?:tout |tous )?(?:mon |ma |mes |le |l |la |les |ton |tes |cet |ce )?(?:finder|spotlight|mac(?:book)?(?: air| pro)?|ordinateur|ordi|disque(?: dur)?|fichiers|dossiers|documents|telechargements|bureau|icloud(?: drive)?)"
_DEVANT = r"(?:(?:excel|word|pdf) )?(?:(?:qui s appelle(?:nt)?|qui se nomme|nommee?|appelee?|intitulee?|avec le nom|du nom de|sur|de|du|des|d|avec) )*(?:(?:le|la|les|l|mon|ma|mes) )?"
_SUITE_F = r"(?: (?:et|puis|ensuite|pour))+ (?:que |puis |ensuite |tu |de )*(?:(?:me |m |moi )?(?:l |le |la |les )?(?:dis|dises|dire|affiche|affiches|afficher|montre|montres|montrer|ouvre|ouvres|ouvrir|resume|resumes|resumer|lis|lises|lire|explique|expliques|expliquer|voir|voie|sache|savoir)\b.*)"


def note_voulue(phrase):
    """« ouvre mes notes et lis la dernière note que j'ai utilisée », « lis ma dernière note »."""
    n = norm(nettoie(phrase))
    return bool(re.search(r"\b(lis|lises|lire|relis|montre|affiche|ouvre|dis)\b", n) and re.search(r"\b(la|ma) derniere note\b(?! (de|du|d|en|sur|des) )", n)) and not re.search(r"\b(ecris|ajoute|supprime|efface|mail|envoie|classe|eleve)\b", n)


def fichier_voulu(phrase):
    """Un fichier ou un dossier de ce Mac, dit de n'importe quelle façon : « va dans mon Finder et trouve le fichier Omega », « affiche le dossier Omega », « O-M-E-G-A, cherche dans mon Mac ».
    Renvoie ("trouve_fichier", nom, "fichier" ou "dossier", "montrer", "ouvrir" ou "lire"), sinon None. Un nom vide veut dire : celui dont on vient de parler."""
    p = nettoie(epelle(phrase).replace("’", "'"))
    mots = re.findall(r"\w+", p)
    plats = [norm(m) or "_" for m in mots]
    n = " ".join(plats)
    if any(" " in m for m in plats) or re.search(r"\b(internet|google|web|sites?|en ligne|mails?|messages?|sms|onglets?|pages?|ecran|application|appli|ce fichier|ce document|ce dossier|cette|telecharge|cree|creer|nouveau|nouvelle|enregistre|supprime|jette|efface|renomme|deplace|"
                                               r"range|copie|ecris|note|remplis|colonne|cellule|ligne|recents?|recentes?|derniere?s?|compare|achete|prix)\b", n):
        return None
    verbe = re.search(rf"\b(?:{_CHERCHE_F})\b", n)
    if not verbe or re.match(r"(comment|pourquoi)\b", n):  # une question, pas un ordre
        return None
    lieu = re.search(rf"\b(?:dans|sur|de|via|avec) {_PLACE}(?= |$)", n)
    genre = re.search(r"(?<!un )(?<!une )(?<!des )\b(fichier|dossier|document|pdf)\b(?! (?:suivant|precedent|vide))", n) or (lieu and re.search(r"\b(fichiers?|dossiers?|documents?|pdf|photos?|images?|excel|word|tableau|presentation|powerpoint|videos?)\b", n[:lieu.start()] + " " * (lieu.end() - lieu.start()) + n[lieu.end():]))
    if not genre and (not lieu or re.search(r"\b(mac(book)?|ordinateur|ordi|disque)\b", lieu[0]) and not re.search(r"\b((re)?(trouve|cherche)\w*|ou j ai)\b", n)):
        return None  # « ouvre Safari sur mon Mac », « regarde la météo sur mon Mac » : pas un fichier
    if genre and lieu and lieu.start() <= genre.start() < lieu.end():
        genre = None
    tete = genre.end() if genre else None
    if tete is None:  # « cherche omega dans mes fichiers », « va dans mon Finder et trouve omega »
        v = re.search(rf"\b(?:{_CHERCHE_F})\b(?: moi)?", n[lieu.end():])
        apres = v and n[lieu.end() + v.end():].strip()
        verbe = re.search(r"\b(?:va|vas|aller|ailles) voir\b", n) or verbe
        tete = lieu.end() + v.end() if apres and not re.match(r"(dans|sur)\b", apres) else verbe.end() + (4 if n[verbe.end():].startswith(" moi") else 0)
    reste = n[tete:]
    debut = tete + (re.match(rf" {_DEVANT}", reste + " ").end() if reste else 0)
    suite = re.search(_SUITE_F, n[debut - 1:]) if debut <= len(n) else None
    fin = debut - 1 + suite.start() if suite else len(n)
    if lieu and lieu.start() >= debut - 1:
        if n[lieu.end():fin].strip():
            return None  # il reste des mots après l'endroit : la phrase dit autre chose
        fin = min(fin, lieu.start())
    rang = lambda i: n[:max(0, i)].count(" ") + (1 if i > 0 and n[i - 1:i] != " " and i >= len(n) else 0)
    nom = " ".join(mots[rang(debut):rang(fin) + (0 if n[fin:fin + 1] != " " or n[fin - 1:fin] == " " else 1)]) if fin > debut else ""
    import coeur
    nom = re.sub(r"\s+qui (est|sont|se trouve)$", "", nom)
    if re.match(r"(que?|qu|qui)\b", norm(nom)) or re.search(rf"\b(?:dans|fichier|dossier|document|{_CHERCHE_F})\b", norm(nom)) or len(nom.split()) > 7 or re.search(rf"\b(?:et|puis)\s+(?:(?:tu|me|m|le|la|les)\s+)*(?:{coeur._TOUS_VERBES})\b", nom, re.I):
        return None
    if not nom or norm(nom) in ("ca", "le", "la", "les", "moi", "y"):
        lettres = [m for m in mots if m.isupper() and len(m) > 2] if epelle(phrase) != phrase else []
        nom = max(lettres, key=len, default="")
        if not nom and not (lieu and re.search(r"finder|spotlight|mac|ordi|disque", lieu[0]) and re.match(r"(?:re)?(cherche|trouve)|regarde|va", verbe[0])):
            return None
        if not nom and len(n.split()) > 9:
            return None
    s = suite[0] if suite else ""
    mode = "lire" if re.search(r"\b(resum\w*|li(?:s|re|ses)|expliqu\w*)\b|\b(ce qu il (?:dit|raconte)|de quoi (?:ca|il) parle|(?:dis|dises|dire)(?: moi)? (?!ou\b|a quoi\b|si\b|ce que c est\b)\w+)\b", s) else \
        "ouvrir" if re.search(r"\bouvr(?:e|es|ir)\b|ce qu il y a dans|\b(?:affiche|montre)\w*\b(?!.*\bfinder\b)", n) else "montrer"
    return ("trouve_fichier", nom, "dossier" if genre and genre[1].startswith("dossier") else "fichier", mode)


def menu_proche(dit, titres, seuil=0.62):
    """La commande de menu qu'elle désigne : « une fenêtre privée » -> « Nouvelle fenêtre de navigation privée ». Les mots rares du menu comptent plus que les courants."""
    vides = _VIDES - {"onglet", "onglets", "page", "fenetre"}
    voulus = [m for m in norm(dit).split() if m not in vides]
    if not voulus or len(voulus) > 6:
        return None
    mots = {t: norm(t).split() for t in titres}
    present = lambda v, t: max((pareil(v, d) for d in mots[t]), default=0)
    poids = {v: math.log(1 + len(titres) / (1 + sum(present(v, t) >= 0.85 for t in titres))) for v in voulus}
    total, notes = sum(poids.values()) or 1, []
    for t in titres:
        vus = {v: present(v, t) for v in voulus}
        touche = [v for v in voulus if vus[v] >= 0.85]
        if not touche or len(voulus) == 1 and len([d for d in mots[t] if d not in _VIDES]) > 3:
            continue
        en_trop = sum(1 for d in mots[t] if d not in _VIDES and not any(pareil(v, d) >= 0.85 for v in voulus))
        notes.append((sum(poids[v] for v in touche) / total - 0.06 * en_trop, -len(t), t))
    note, _, t = max(notes, default=(0, 0, None))
    return t if note >= seuil else None


_CASSE = r"(?:tout\s+)?en\s+(?:lettres?\s+)?(majuscules?|minuscules?|capitales?)"
_OU = r"(?:tout\s+)?(?:au\s+(?:tout\s+)?(début|haut)|(?:à\s+la\s+(?:toute\s+)?|à\s+)(fin)|en\s+(haut|bas))(\s+(?:du|de\s+la|de\s+mon|de\s+ce)\s+(?:document|texte|page|fichier|mail|message))?"


def dictee_precise(texte):
    """« Bonjour en majuscule au tout début ? » -> ("BONJOUR", "debut"). Le contenu d'un côté, la manière de l'autre. Endroit : "", "debut" ou "fin"."""
    t, casse, ou, n = texte.strip(), "", "", len(texte.split())
    if re.match(r"\s*[«\"“]", t):  # entre guillemets : c'est du contenu, tel quel
        return t.strip(" «»\"“”"), "", ""
    phrase = bool(re.match(r"(je|j|tu|il|elle|on|nous|vous|ils|elles|c|ca)\b", norm(t)))  # « il écrit en majuscules » est une phrase à noter, pas une consigne
    for _ in range(4):
        avant = t
        for bord in (rf"^{_CASSE}\s*[:,]?\s+(?P<r>.+)$", rf"^(?P<r>.+?)[\s,]+{_CASSE}[\s.!?]*$"):
            m = re.match(bord, t, re.I | re.S)
            if m and n <= 14 and not phrase:
                casse = "min" if any(re.match("minu", str(x), re.I) for x in m.groups()) and "minu" in norm(t.replace(m["r"], " ", 1)) else "maj"
                t = m["r"]
        for bord in (rf"^{_OU}\s*[:,]?\s+(?P<r>.+)$", rf"^(?P<r>.+?)[\s,]+{_OU}[\s.!?]*$"):
            m = re.match(bord, t, re.I | re.S)
            if not m:
                continue
            dit = norm(t.replace(m["r"], " ", 1))
            if re.search(r"\b(du|de)\b", dit) or not phrase and (len(m["r"].split()) <= 3 or "tout" in dit and n <= 14):
                ou, t = "debut" if re.search(r"\b(debut|haut)\b", dit) else "fin", m["r"]
        if t == avant:
            break
    if casse or ou:
        t = re.sub(r"^(?:juste|simplement|seulement)?\s*(?:le\s+mot|les\s+mots|le\s+titre|le\s+texte)\s+", "", t.strip(" ?"), flags=re.I)
    return (t.upper() if casse == "maj" else t.lower() if casse == "min" else t), casse, ou


_ACTE = r"(?:ecris|redige|compose|prepare|fais|mets|note)"
_ECRIT = r"(?:mot|texte|reponse|message|phrase|paragraphe|courrier|lettre|avis|commentaire|introduction|conclusion|resume|suite|compte rendu|recette|recettes)"
_COMPOSE = re.compile(rf"(?:repond|reponds|repondez)(?: lui| leur)?(?: au? (?:mail|message|sms|texto)| a (?:ce|cette|son|sa) \w+)? (?:que|qu|oui|non|ok|d accord|pour|en disant|en lui|gentiment|poliment|positivement|favorablement|de)\b"
                      rf"|(?:reponds|repond)(?: lui| leur| a (?:ce|son) (?:mail|message))$"
                      rf"|(?:dis|ecris)(?: lui| leur) (?:que|qu|de|pour|si)\b|(?:remercie|excuse moi aupres d|felicite|previens)(?: le| la| les| l)?\b"
                      rf"|{_ACTE}(?: moi)?(?: lui| leur)?(?: juste)? (?:un|une)(?: petite?| courte?| rapide| bref| breve| belle?| jolie?)* {_ECRIT}\b(?! en (?:gras|italique|rouge|majuscules?|minuscules?|couleur))"
                      rf"|(?:redige|compose|prepare)(?: moi)?(?: lui| leur)? (?:la|le|sa|ma|mon|son) {_ECRIT}\b"
                      rf"|(?:ecris|fais)(?: moi)?(?: lui| leur)? (?:la|le|sa|ma|mon|son) (?:{_ECRIT}(?:$| (?:pour|qui|de|du|a|au) )|(?:introduction|conclusion|suite)\b)"  # « écris la réponse est non » se recopie
                      rf"|(?:continue|complete|termine|poursuis|developpe|reformule|ameliore|raccourcis|allonge) (?:le|la|mon|ma|ce|cette|l) ?(?:texte|phrase|paragraphe|mail|message|reponse|lettre)\b"
                      rf"|ecris (?:que|qu)\b")
_AILLEURS = re.compile(r"\b(a|au|aux) (?!(ce|cet|cette|son|sa|ses|la fin|un|une|mon|ma|mes|leur|leurs|l |la |le |cause|partir|condition|propos|l heure|nouveau|temps|la)\b)[a-z]+( [a-z]+)? (que|qu|pour|disant|en|et)\b")


_INFINITIF = r"(?:(?:ne pas|me|te|se|le|la|les|lui|leur|nous|vous|l|s|y|en|m) )*(?!(?:maire|notaire|secretaire|frere|mere|pere|libraire)\b)\w+(?:er|ir|oir|dre|tre|ire|aire)\b"
_VERS = re.compile(r"\b(?:mot|texte|reponse|message|phrase|courrier|lettre|avis|commentaire)s?(?: \w+){0,2}? (?:(?:a|au|aux) (?!(?:ce|cette|cet|lui|leur|propos|la (?:fin|suite|main)|partir|cause|condition|l oral|la place|sa place|mon sujet)\b)|chez |a l attention d"
                   rf"|pour (?!(?:que|qu|ca|cela|lui|leur|elle|eux|demain|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|ce|cette|{_INFINITIF})(?: |$)|{_INFINITIF}))")


def _vers_quelqu_un(n):
    """Le destinataire est-il nommé ? « à la maman de Léa », « au mail de Marie », « préviens l'école » : ce n'est pas forcément la personne affichée, l'IA doit la chercher."""
    if re.match(r"(repond|reponds|repondez)\b", n) and re.search(r"\b(?:mail|message|sms|texto|courriel|lettre) (?:de|d|du) (?!(?:confirmation|relance|tout a l heure|ce matin|hier)\b)", n):
        return True
    if re.match(r"(remercie|previens|felicite)\b", n):
        return not re.match(r"\w+ (?:le|la|les)(?: (?:que|qu|de|d|pour|et|si|gentiment|poliment|chaleureusement|beaucoup|bien)\b|$)", n)
    if re.match(r"excuse moi aupres\b", n):
        return not re.match(r"excuse moi aupres (?:d elles?|d eux|de lui)\b", n)
    return bool(_VERS.search(" ".join(n.split()[:14])))


def a_rediger(phrase):
    """Elle demande de composer un texte là où elle travaille (« réponds que c'est d'accord »), au lieu de dicter mot à mot. Vers quelqu'un d'autre, nommé, c'est une autre demande."""
    p = nettoie(phrase, False).replace("’", "'")
    if re.match(r"[^:]{0,40}:\s*\S", p) and not re.match(r"(réponds?|rédige)", p, re.I):
        return False  # « écris : … » : mot pour mot
    n = norm(p)
    if not _COMPOSE.match(n) or re.search(r"\b(oui|non) (pour|a la question)\b", n):
        return False
    if _vers_quelqu_un(n):
        return False
    if re.match(r"(fais|donne|prepare)\b.*\bresume\b", n) or re.search(r"\bresume (de|du|d) (ce |cet |cette |la |l |mon |ma |mes |ces )?(mail|message|page|document|article|texte|fichier|conversation|pdf|courrier)", n) and not re.match(r"(ecris|redige|mets|note)\b", n):
        return False  # elle veut le lire, pas l'écrire quelque part
    tete = " ".join(n.split()[:9])
    return not (_AILLEURS.search(tete) and not re.match(r"(repond|reponds)( lui)? (que|qu)\b", n)) and not re.match(r"\w+( moi)?( un| une)? (mail|courriel|sms)\b", n)


_VA = {"plus vite": ("vitesse", 1.6), "accelere": ("vitesse", 1.6), "va plus vite": ("vitesse", 1.6), "un peu plus vite": ("vitesse", 1.3), "moins vite": ("vitesse", 0.6), "plus lentement": ("vitesse", 0.6), "plus doucement": ("vitesse", 0.6),
       "ralentis": ("vitesse", 0.6), "doucement": ("vitesse", 0.6), "trop vite": ("vitesse", 0.6), "c est trop vite": ("vitesse", 0.6), "trop lent": ("vitesse", 1.6),
       "continue": ("sens", "bas"), "encore": ("sens", "bas"), "descends": ("sens", "bas"), "descend": ("sens", "bas"), "plus bas": ("sens", "bas"), "vas y": ("sens", "bas"), "suite": ("sens", "bas"), "la suite": ("sens", "bas"), "suivant": ("sens", "bas"),
       "remonte": ("sens", "haut"), "monte": ("sens", "haut"), "plus haut": ("sens", "haut"), "reviens": ("sens", "haut"), "trop loin": ("sens", "haut"), "c est trop loin": ("sens", "haut"), "un peu plus haut": ("sens", "haut")}
_LA = re.compile(r"(?:(?:oui|ok|ah|voila|hop|bon|non|attends|et|euh) )*(?:(?:la )?c est (?:ca|celui|celle) que (?:je|j) (?:veux|voulais|cherche|cherchais|voudrais|voulait)|(?:la |oui |voila )?c est (?:ca|la|celui la|celui ci|celle la|celle ci|lui|elle|ici)(?: la)?|la c est bon|celui la|celle la|stop|stoppe|arrete(?: toi)?(?: la)?|attends|pause|la|ici|voila|parfait|c est bon|ca y est)(?= |$)")


def pendant_defilement(phrase):
    """La page défile et elle parle sans dire « Pistache » : ("la", suite), ("vitesse", x), ("sens", "haut") ou None si ça ne s'adresse pas à la page."""
    n = re.sub(r"\b(stop|la|encore|remonte|descends|continue|voila)( \1)+\b", r"\1", norm(nettoie(phrase)))
    n = re.sub(r"( s il te plait| merci)$", "", n)
    if n in _VA:
        return _VA[n]
    court = re.sub(r"^((non|oui|ok|allez|euh|et|encore|un peu) )+|( (encore|un peu|la page|un petit peu))+$", "", n)
    if court in _VA:
        return _VA[court]
    m = _LA.match(n)
    if not m or len(n.split()) > 16:
        return None
    suite = n[m.end():].strip()
    suite = re.sub(r"^(et|alors|tu|maintenant|bah|ben)\s+", "", suite)
    if not suite:
        return "la", ""
    # « là c'est ça, clique dessus » : la suite est un ordre. « là c'est pas mal hein » : elle parle à quelqu'un.
    # « attends, ouvre la porte » aussi : seul ce qui se rapporte à la page est un ordre.
    ordre = re.fullmatch(r"clique\b.{0,60}|(?:appuie|ouvre|lis|prends|montre|agrandis|zoome|resume|copie|explique)(?: moi)?(?: sur)?(?: (?:dessus|ici|ca|la|le|les|cela|celui la|celui ci|celle la|celle ci|(?:ce|cette|ces|cet) (?:lien|page|article|photo|image|texte|titre|passage|paragraphe|produit|resultat|bouton|video)|(?:le|la|l) ?(?:lien|page|article|photo|image|texte|titre|passage|paragraphe|produit|resultat|bouton|premiere?|deuxieme|troisieme|derniere?)))?"
                         r"|(?:c est )?(?:combien|quoi)(?: ca| le prix)?|qu est ce que c est(?: que ca)?|remonte.{0,20}|descends.{0,20}", suite)
    if ordre:
        return "la", suite
    return ("la", "") if re.match(r"((non|ok|bon|la) )*(stop|stoppe|arrete)\b", n) and len(n.split()) <= 6 else None  # « stop, là c'est bon », « arrête de défiler »


_VOIR = re.compile(r"(?:qu est ce que (?:tu vois|c est (?:que )?(?:ca|cette \w+|ce \w+))|(?:que|quoi) vois tu|tu vois quoi|dis moi ce que tu vois|(?:decris|explique|regarde|commente)(?: moi)? (?:(?:ce qu il y a|ce qui est|ce que tu vois)(?: (?:a|sur) l ecran)?|(?:l |la |cette |ce |cet |les |ces )(?:image|photo|ecran|dessin|graphique|schema|illustration|video|picto\w*)s?)"
                   r"|c est quoi (?:ca|cette (?:image|photo|icone)|ce (?:dessin|graphique|schema|logo|symbole|bouton|picto\w*))|(?:qu est ce qu il y a|il y a quoi|y a quoi) (?:sur|dans) (?:l |la |cette |mon )?(?:ecran|image|photo)|de quelle couleur .+|qui est (?:sur|dans) (?:la|cette|l) ?(?:photo|image))\b.*")


def a_voir(phrase):
    """Une question sur ce qui se voit : il faut l'image, pas seulement le texte."""
    n = norm(nettoie(phrase))
    if re.search(r"\b(?:et|puis|ensuite) (?:tu |de )?(?:clique|ouvre|ecris|tape|cherche|remplis|envoie|reponds|descends|monte)\w*\b", n):
        return False
    if _VOIR.fullmatch(n) or _VOIR.fullmatch(norm(phrase)):
        return True
    cible = r"(?:l |mon |ton |cet |ce |la |le |cette |ma |une? )?(?:ecran|fenetre|application|appli|chat|conversation|discussion|onglet|page|bouton|image|photo|icone|message|erreur|texte|tableau|document|formulaire|lien|champ)s?"
    if re.fullmatch(rf"(?:(?:est ce que )?(?:tu )?(?:vois|vois tu|arrives a voir|peux voir)|regarde|decris)(?: bien| la| maintenant)? (?:{cible}\b.*|ce que (?:je vois|j ai|je fais|je regarde).*|ca|quelque chose)", n):
        return True
    return bool(re.match(r"^(?:qu |que |quoi |quel|ou |comment |pourquoi |c est |il y a |y a |lis |regarde |explique |decris |dis moi |tu vois |vois |je suis ou|je fais quoi)", n)
                and re.search(r"\b(?:(?:a|sur|dans) (?:l |mon |cette |la )?(?:ecran|fenetre)|devant moi|ce que je vois|affichee? (?:ici|la|en ce moment)|sous les yeux)\b", n))


def suite_visuelle(phrase):
    """Seulement après une question visuelle, sur une nouvelle image."""
    return bool(re.fullmatch(r"(?:et )?(?:la|maintenant|ici|cette fois|en haut|en bas|a droite|a gauche|tu vois|tu le vois|tu la vois|regarde encore|regarde mieux|celui la|celle la)(?: maintenant)?", norm(phrase)))
