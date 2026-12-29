"""Mails (app Mail) et messages (app Messages) : lire, choisir, préparer. Jamais envoyer : aucune fonction ici ne le fait, et mac.py refuse le geste partout.
Lecture par l'accessibilité, brouillons par un lien « mailto: ». Aucune autorisation de plus, aucun mot de passe, rien sur le disque."""
import difflib
import re
import subprocess
import time
from collections import deque
from urllib.parse import quote, urlsplit

from coeur import nom_expediteur, norm, phonetique, score
from verrou import AS

ENVOI = "C'est prêt. Relis, puis clique sur Envoyer : je n'envoie jamais à ta place."
_CELLULE = "Mail.messageList.cell.view."


class Souci(Exception):
    """Ce qui manque, dit simplement."""


class Inconnu(Exception):
    """Personne de ce nom dans les mails. `args[0]` : les expéditeurs récents, pour que l'IA déduise de qui il s'agit."""


class Plusieurs(Exception):
    """Plusieurs personnes correspondent : (nom, adresse)."""

    def __init__(self, gens):
        super().__init__("plusieurs")
        self.gens = gens


_MOIS = {m: i + 1 for i, m in enumerate("janv fevr mars avr mai juin juil aout sept oct nov dec".split())}


def jour(quand):
    """La date affichée par Mail (« 20:06 », « hier », « 17/12/2026 ») sous une forme qui se compare. None si elle n'est pas comprise."""
    n = norm(quand)
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", quand)
    if m:
        return (int(m[3]) % 100, int(m[2]), int(m[1]))
    m = re.search(r"(\d{1,2}) ([a-z]+) (\d{4})", n)
    if m and _MOIS.get(next((k for k in _MOIS if m[2].startswith(k)), "")):
        return (int(m[3]) % 100, _MOIS[next(k for k in _MOIS if m[2].startswith(k))], int(m[1]))
    ecart = 2 if "avant hier" in n else 1 if n.startswith(("hier", "yesterday")) else 0 if re.match(r"\d{1,2}[:h ]\d{2}", n) else None
    if ecart is None:
        return None
    t = time.localtime(time.time() - 86400 * ecart)
    return (t.tm_year % 100, t.tm_mon, t.tm_mday)


_FORMULE = r"(?:(?:Bien |Très )?[Cc]ordialement|Bien à (?:vous|toi)|(?:Très )?[Bb]onne (?:journée|soirée)|À bientôt|Amicalement|Sincères salutations|Je vous embrasse|Bises)"


def presentable(texte, signature=""):
    """Un mail composé par l'IA : pas de « [Ton nom] » oublié, et des lignes au lieu d'un seul bloc. Les mots ne changent pas."""
    t = re.sub(r"\[[^\]\n]{0,40}\b(?:nom|prénom|prenom|signature|name)\b[^\]\n]{0,40}\]", lambda _: signature, texte, flags=re.I).strip()
    if "\n" not in t:
        t = re.sub(r"^((?:Bonjour|Bonsoir|Coucou|Salut|Chère?|Madame|Monsieur)\b[^,.!?\n]{0,40},)\s+(?=\S)", r"\1\n\n", t)
        t = re.sub(rf"(?<=[.!?])\s+({_FORMULE})\s*([,.!]?)\s*([^.!?\n]{{0,40}})[.\s]*$", lambda m: f"\n\n{m[1]}{m[2] or ','}" + (f"\n{m[3].strip()}" if m[3].strip() else ""), t)
        t = re.sub(r"\n\n([a-zà-ÿ])", lambda m: "\n\n" + m[1].upper(), t, count=1)
    return re.sub(r"[\s,]+$", "", t) if re.search(rf"{_FORMULE}[\s,]*$", t) else t


def meilleur(liste, mots, cle):
    """Les éléments qui correspondent le mieux à ce qu'elle a dit, dans l'ordre de l'écran."""
    notes = [(max(score(t, mots) for t in cle(x) if t), x) for x in liste if any(cle(x))]
    haut = max((n for n, _ in notes), default=0)
    return [x for n, x in notes if n >= max(0.6, haut - 0.03)]


def ressemble(dit, nom):
    """De 0 à 1 : ce nom entendu désigne-t-il cette personne ? « Camille duran » et « DURAND Camille » se ressemblent, l'ordre ne compte pas."""
    d, n = [x for x in norm(dit).split() if len(x) > 1], [x for x in norm(nom).split() if len(x) > 1]
    if not d or not n:
        return 0
    paire = lambda a, b: 1 if a == b else max(difflib.SequenceMatcher(None, a, b).ratio(), difflib.SequenceMatcher(None, phonetique(a), phonetique(b)).ratio() if len(a) > 3 and len(b) > 3 else 0)
    return sum(max(paire(a, b) for b in n) for a in d) / len(d)


_ROBOT = re.compile(r"no.?reply|ne.?pas.?repondre|nepasrepondre|donotreply|notification|newsletter|mailer|bounce|automat", re.I)


def moment(entete):
    """« 21 décembre 2026 à 16:26 » lu dans l'en-tête d'un message -> une date comparable. Sans date lisible : la plus ancienne."""
    n = norm(entete)
    mois = "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split()
    m = re.search(rf"\b(\d{{1,2}}) ({'|'.join(x[:3] for x in mois)})\w* (\d{{4}})\D{{0,6}}(\d{{1,2}}) (\d{{2}})\b", n)
    if m:
        return (int(m[3]), [x[:3] for x in mois].index(m[2]) if m[2] != "jui" else 5 + ("juil" in n[m.start():m.end()]), int(m[1]), int(m[4]), int(m[5]))
    m = re.search(r"\b(aujourd hui|hier)?\D{0,6}(\d{1,2}) (\d{2})\b", n)
    if m and m[1]:
        t = time.localtime(time.time() - 86400 * (m[1] == "hier"))
        return (t.tm_year, t.tm_mon - 1, t.tm_mday, int(m[2]), int(m[3]))
    return (0, 0, 0, 0, 0)


def heure_message(description):
    """Date de l’aperçu macOS. Ne pas interpréter les chiffres du texte du message."""
    date = description.rsplit(",", 1)[-1].strip()
    n = norm(date)
    jours = "lundi mardi mercredi jeudi vendredi samedi dimanche".split()
    if n in jours:
        return (-((time.localtime().tm_wday - jours.index(n)) % 7 or 7), 0)
    if n in ("hier", "yesterday"):
        return (-1, 0)
    h = re.fullmatch(r"(\d{1,2})[:h](\d{2})", date)
    if h:
        return (0, int(h[1])*60 + int(h[2]))
    d = jour(date)
    if d:
        import datetime
        try:
            return ((datetime.date(2000+d[0], d[1], d[2]) - datetime.date.today()).days, 0)
        except ValueError:
            pass
    return None


class Courrier:
    def __init__(self, mac, attr):
        self.mac, self.attr, self.prepare = mac, attr, None
        self.carnet = {}  # nom -> adresse, vus dans les mails. En mémoire vive seulement
        self.signature = lambda: ""  # sa signature, si elle l'a donnée dans « Me présenter »
        self.dernier = ("", 0)  # à qui se rapporte « dis-lui »

    # ------------------------------------------------------------ parcourir
    def _tous(self, racine, *ids, maxi=2500, limite=2.0, un=False):
        """Les éléments portant un de ces identifiants."""
        file, vus, fin, r = deque([racine]), 0, time.time() + limite, []
        while file and vus < maxi and time.time() < fin:
            e = file.popleft()
            vus += 1
            if e is None:
                continue
            if self.attr(e, "AXIdentifier") in ids:
                r.append(e)
                if un:
                    break
                continue
            file.extend(self.attr(e, "AXChildren") or [])
        return r

    def _un(self, racine, *ids, **k):
        return next(iter(self._tous(racine, *ids, un=True, **k)), None)

    def _textes(self, racine, maxi=1500, limite=2.0):
        pile, vus, fin, r = [racine], 0, time.time() + limite, []
        while pile and vus < maxi and time.time() < fin:
            e = pile.pop()
            vus += 1
            if self.attr(e, "AXRole") in ("AXStaticText", "AXTextArea"):
                for l in re.split(r"[\n\u2028]+", str(self.attr(e, "AXValue") or "")):
                    l = " ".join(re.sub(r"[\u200b-\u200f\u2060-\u2069\ufffc\u00ad\u034f]", "", l).split())
                    if l and l not in r[-2:]:
                        r.append(l)
                continue
            pile.extend(reversed(self.attr(e, "AXChildren") or []))
        return r

    def _ouvre(self, nom, *ids):
        """L'application devant, et la fenêtre qui contient cet élément."""
        if not self.mac.ouvrir(nom):
            raise Souci(f"Je ne trouve pas l'application {nom}.")
        fin = time.time() + 8
        while time.time() < fin:
            for f in self.attr(self.mac._racine()[1], "AXWindows") or []:
                e = self._un(f, *ids, limite=0.8)
                if e is not None:
                    return f, e
            time.sleep(0.25)
        raise Souci(f"{nom} est ouverte, mais je n'y vois rien à lire. Le compte est peut-être à configurer.")

    def _leve(self, f):
        """Cette fenêtre passe devant les autres de la même application (un brouillon la cachait)."""
        AS.AXUIElementPerformAction(f, "AXRaise")
        AS.AXUIElementSetAttributeValue(f, "AXMain", True)

    # ------------------------------------------------------------ mails
    def boite(self):
        """La liste des mails reçus devant : ni un brouillon, ni les mails envoyés."""
        self.fenetre, _ = self._ouvre("Mail", "Mail.messageList")
        self._leve(self.fenetre)
        if re.search(r"recherche|search", norm(self.attr(self.fenetre, "AXTitle") or "")):  # une recherche restée affichée, même faite à la main
            self.filtre = True
        if getattr(self, "filtre", False):  # elle cacherait les autres mails
            self._efface_recherche()
        recus = lambda t: re.match(r"(toutes les boites|boites? de reception|reception|all inboxes|inbox)", norm(t))
        if recus(self.attr(self.fenetre, "AXTitle") or ""):
            return
        lignes = self.attr(self._un(self.fenetre, "MailboxesOutlineView"), "AXRows") or []
        nom = lambda l: str(self.attr(self._un(l, "mailbox_title", maxi=30), "AXValue") or "")
        l = next((l for l in lignes[:25] if recus(nom(l))), None)
        if l is not None:
            AS.AXUIElementSetAttributeValue(l, "AXSelected", True)
            self.mac._attend(lambda: recus(self.attr(self.fenetre, "AXTitle") or ""), 2, 0.1)
            time.sleep(0.3)

    def recus(self, maxi=12):
        """Les derniers mails reçus, même si une autre boîte était affichée."""
        self.boite()
        return self.mails(maxi)

    def dans_boite(self, nom, avec="", maxi=60):
        """Les mails d'une boîte de la barre latérale (« envoyés », un compte, un dossier), pour une personne si elle est nommée. Dans les envoyés, le nom affiché est celui du destinataire."""
        import gestes
        if not nom:
            self.boite()
        else:
            self.fenetre, _ = self._ouvre("Mail", "Mail.messageList")
            self._leve(self.fenetre)
            if getattr(self, "filtre", False):
                self._efface_recherche()
            lignes = [l for l in (self.attr(self._un(self.fenetre, "MailboxesOutlineView"), "AXRows") or [])[:80]]
            noms = [str(self.attr(self._un(l, "mailbox_title", maxi=30), "AXValue") or "") for l in lignes]
            rangs = gestes.titres_proches(nom, noms, 0.8) or (gestes.titres_proches("sent", noms, 0.9) if norm(nom).startswith("envoy") else [])
            if not rangs:
                raise Souci(f"Je ne vois pas de boîte « {nom} » dans Mail. Il y a : " + ", ".join(dict.fromkeys(n for n in noms if n))[:300] + ".")
            avant = [m["sujet"] for m in self.mails(3, True)]
            AS.AXUIElementSetAttributeValue(lignes[rangs[0]], "AXSelected", True)
            self.mac._attend(lambda: [m["sujet"] for m in self.mails(3, True)] != avant, 1.5, 0.15)
        if avec and nom and re.match(r"envoye|sent", norm(nom)):
            return self._envoyes_a(avec)
        l = self.mails(maxi, bool(avec))
        if avec:
            siens = [m for m in l if ressemble(avec, m["de"]) >= 0.8] if "@" not in avec else []
            siens = siens or [m for m in self._cherche(avec) if "@" in avec or ressemble(avec, m["de"]) >= 0.8]
            if not siens:
                self._efface_recherche()
                raise Souci(f"Je ne vois pas de mail avec {avec} dans cette boîte.")
            return siens[:15]
        return l[:15]

    def _envoyes_a(self, qui, limite=8.0):
        """Tous les mails envoyés à cette personne, du plus récent au plus ancien : toute la boîte est parcourue, pas seulement ce qui est affiché."""
        self.fenetre, table = self._ouvre("Mail", "Mail.messageList")
        rangees, fin, vus, r, noms = self._rangees(table), time.time() + limite, 0, [], {}
        local = re.sub(r"[\d._+-]+", " ", qui.split("@")[0]) if "@" in qui else ""
        for ligne in rangees:
            if time.time() > fin:
                break
            vus += 1
            e = self._un(ligne, _CELLULE + "addressLabel", maxi=60)
            de = " ".join(str(self.attr(e, "AXValue") or "").split()) if e is not None else ""
            if de not in noms:
                noms[de] = bool(de) and (qui.lower() in de.lower() or norm(self.carnet.get(de, "")) == norm(qui) or len(norm(local)) > 3 and ressemble(local, de) >= 0.85 if local else ressemble(qui, de) >= 0.8)
            if noms[de]:
                r.append(ligne)
        l = self._lit_lignes(r[:15])
        if local and l and qui.lower() not in l[0]["de"].lower() and qui.lower() not in {x.lower() for _, x in self._entete(l[0])}:
            l = []  # même nom, autre adresse
        self.compte = (len(r), vus, len(rangees))
        if not l:
            raise Souci(f"Je ne vois aucun mail envoyé à {qui}" + (f" dans les {vus} plus récents." if vus < len(rangees) else "."))
        return l

    def _sans_brouillon(self):
        """Un brouillon devant n'est pas la boîte de réception."""
        f = self.mac._fenetre()
        return f if f is not None and self._un(f, "Mail.subjectField", limite=0.6) is not None else None

    # ------------------------------------------------------------ retrouver quelqu'un
    def gens(self):
        """Les noms de ses correspondants déjà vus, pour que la transcription les écrive bien."""
        return [n for n in dict.fromkeys([*self.carnet, *getattr(self, "recents", [])]) if re.match(r"[A-ZÀ-Ý][\wà-ÿ'-]+ [A-ZÀ-Ý]", n) and len(n) < 40]
    def _entete(self, ligne):
        """[(nom, adresse)] du mail de cette ligne : l'expéditeur, puis les destinataires."""
        sujet = norm(ligne["sujet"])[:25]
        AS.AXUIElementSetAttributeValue(ligne["ref"], "AXSelected", True)
        lu = lambda: self._un(self.fenetre, "message_header")
        self.mac._attend(lambda: sujet in norm(" ".join(self._textes(lu(), 60))) and self._un(lu(), "message.from.0") is not None, 2.5, 0.1)
        r = []
        for e in self._tous(lu(), "message.from.0", "message.to.0", "message.to.1", "message.to.2", "message.cc.0", "message.cc.1", maxi=120):
            v = re.sub(r"[\u200b-\u200f\u2060-\u2069\ufffc]", "", str(self.attr(e, "AXValue") or ""))
            m = re.search(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", v)
            if m:
                nom = v[:m.start()].strip(' <"\'') or m[0].split("@")[0].replace(".", " ")
                r.append((nom, m[0]))
                if not _ROBOT.search(m[0]):
                    self.carnet.setdefault(nom, m[0])
        return r

    def trouve_adresse(self, qui):
        """Déduit l'adresse de quelqu'un de ses mails. Renvoie [(nom, adresse)] : une seule entrée si c'est clair, plusieurs s'il faut choisir, [] si personne ne correspond."""
        def garde(noms):
            notes = sorted(((ressemble(qui, n), n) for n in noms), reverse=True)
            return [n for s, n in notes if s >= max(0.8, notes[0][0] - 0.04)]
        connus = garde(self.carnet)
        if connus:
            return [(n, self.carnet[n]) for n in connus[:4]]
        self.boite()
        for ou in (25, 110, "recherche"):
            l = self._cherche(qui) if ou == "recherche" else self.mails(ou, True)
            self.recents = list(dict.fromkeys([*getattr(self, "recents", []), *(m["de"] for m in l)]))[:60]
            noms, r = garde({m["de"] for m in l}), {}
            for n in noms[:4]:
                siens = sorted((m for m in l if m["de"] == n), key=lambda m: m["neuf"])  # un mail déjà lu de préférence : l'ouvrir ne change rien
                for nom, adresse in self._entete(siens[0]):
                    if ressemble(qui, nom) >= 0.8 and not _ROBOT.search(adresse):
                        r.setdefault(adresse.lower(), (nom, adresse))
            if not r and ou == "recherche":  # il n'a jamais écrit, mais elle lui a écrit
                for m in l[:3]:
                    for nom, adresse in self._entete(m):
                        if ressemble(qui, nom) >= 0.8 and not _ROBOT.search(adresse):
                            r.setdefault(adresse.lower(), (nom, adresse))
            if r:
                break
        if ou == "recherche":
            self._efface_recherche()
        return list(r.values())[:4]

    def jette(self):
        """Le brouillon affiché est fermé sans être gardé. Sinon, le mail affiché va à la corbeille de Mail, où il reste récupérable."""
        if not self.mac.ouvrir("Mail"):
            raise Souci("Je ne trouve pas l'application Mail.")
        f = self._sans_brouillon()
        if f is not None:
            souci = self.mac.ferme_fenetre(f, garder=False)
            if souci:
                return souci
            self.prepare = None
            return "C'est jeté."
        self.fenetre, table = self._ouvre("Mail", "Mail.messageList")
        choisis = [l for l in (self.attr(table, "AXRows") or [])[:200] if self.attr(l, "AXSelected")]
        vue = self._un(self.fenetre, "message_view", "_MAIL_MESSAGE_CONTENT")
        b = self._un(self.fenetre, "delete")
        if len(choisis) != 1 or vue is None or b is None:
            raise Souci("Ouvre d'abord le mail à supprimer.")
        AS.AXUIElementPerformAction(b, "AXPress")
        return "Il est dans la corbeille. Dis « annule » pour le reprendre."

    def mails(self, maxi=12, vide=False):
        """Les derniers mails affichés : de qui, quand, sujet, lu ou non. Avec vide=True, une boîte vide donne une liste vide au lieu d'arrêter la demande."""
        self.fenetre, table = self._ouvre("Mail", "Mail.messageList")
        r = self._lit_lignes(self._rangees(table)[:maxi])
        if not r and not vide:
            raise Souci("Je ne vois aucun mail dans cette boîte.")
        return r

    def _rangees(self, table):
        """Les lignes de la liste, la plus récente d'abord, même si Mail les trie dans l'autre sens."""
        l = list(self.attr(table, "AXRows") or [])
        if len(l) > 1:
            def date(x):
                valeur = str(self.attr(self._un(x, _CELLULE + "dateLabel", maxi=60), "AXValue") or "")
                d = jour(valeur)
                heure = re.search(r"\b(\d{1,2})\s*[:h]\s*(\d{2})\b", valeur)
                return (*d, int(heure[1]), int(heure[2])) if d and heure else d
            premier, dernier = next((d for d in map(date, l[:3]) if d), None), next((d for d in map(date, l[:-4:-1]) if d), None)
            if premier and dernier and (premier[:3] < dernier[:3] or len(premier) == len(dernier) and premier < dernier):
                l.reverse()
        return l

    def _lit_lignes(self, lignes):
        r, fin = [], time.time() + 3
        for ligne in lignes:
            if time.time() > fin:
                break
            champs = self._tous(ligne, *(_CELLULE + x for x in ("addressLabel", "dateLabel", "subjectLabel", "statusStack")), maxi=60)
            m = {str(self.attr(c, "AXIdentifier") or "")[len(_CELLULE):]: c for c in champs}  # Mail redessine parfois une ligne pendant qu'on la lit
            if "addressLabel" not in m:
                continue
            v = lambda k: " ".join(str(self.attr(m[k], "AXValue") or "").split()) if k in m else ""
            etats = " ".join(str(self.attr(c, "AXDescription") or "") for c in (self.attr(m["statusStack"], "AXChildren") or [])) if "statusStack" in m else ""
            r.append({"de": v("addressLabel"), "quand": v("dateLabel"), "sujet": v("subjectLabel"), "neuf": bool(re.search(r"\bnon lu|unread", etats, re.I)), "ref": ligne})
        return r

    def _champ_recherche(self):
        """Met le curseur dans le champ de recherche de la fenêtre principale. Faux s'il n'y est pas vraiment : on n'écrit pas dans un brouillon resté ouvert."""
        def dedans():
            e = self.attr(self.mac._racine()[1], "AXFocusedUIElement")
            for _ in range(3):  # le curseur est parfois dans l'éditeur du champ, pas dans le champ
                if e is None:
                    return False
                if self.attr(e, "AXSubrole") == "AXSearchField":  # un brouillon a aussi une barre « rechercher »
                    return "messageViewer" in str(self.attr(self.attr(e, "AXWindow"), "AXIdentifier") or "")
                e = self.attr(e, "AXParent")
            return False
        for _ in range(2):
            self._leve(self.fenetre)
            time.sleep(0.15)
            self.mac.raccourci("f", ("cmd", "alt"))
            if self.mac._attend(dedans, 1.2, 0.1):
                return True
        return False

    def _cherche(self, mots):
        """Pas dans les mails affichés : la recherche de Mail."""
        if not self._champ_recherche():
            return []
        self.filtre = True
        cherche = lambda: re.search(r"recherche|search", norm(self.attr(self.fenetre, "AXTitle") or ""))
        champ = self.attr(self.mac._racine()[1], "AXFocusedUIElement")
        lu = lambda: norm(self.attr(champ, "AXValue") or "")
        for essai in range(2):
            AS.AXUIElementSetAttributeValue(champ, "AXValue", mots if essai == 0 else "")
            if essai or not self.mac._attend(lambda: lu() == norm(mots), 0.6, 0.05):  # le champ n'a pas pris le texte : on le tape
                self.mac.saisir(mots)
                self.mac._attend(lambda: lu() == norm(mots), 1, 0.05)
            self.mac._frappe(36, ())
            if self.mac._attend(cherche, 2.5, 0.1):
                break
        else:
            return []  # la liste affichée n'est pas le résultat de cette recherche
        avant, fin = None, time.time() + 6
        while time.time() < fin:  # les résultats arrivent par vagues : on attend qu'il y en ait, et que la liste ne bouge plus
            time.sleep(0.5)
            l = self.mails(25, True)
            vu = [(m["de"], m["sujet"]) for m in l]
            if vu and vu == avant:
                return l
            avant = vu
        return l

    def _efface_recherche(self):
        """Rend à la boîte de réception sa liste habituelle."""
        dedans = self._champ_recherche()
        self.filtre = False
        if not dedans:
            return
        champ = next((e for e in [self.attr(self.mac._racine()[1], "AXFocusedUIElement")] if self.attr(e, "AXSubrole") == "AXSearchField" or self.attr(e, "AXRole") == "AXTextField"), None)
        if champ is not None:
            AS.AXUIElementSetAttributeValue(champ, "AXValue", "")
        # La cible est l'app Mail portée par l'instance Mac reçue au constructeur :
        # sans elle, _frappe refuserait Échap ; avec une cible périmée, il ne partirait
        # pas non plus (premier plan revérifié, puis poste au seul pid de Mail).
        if not self.mac._cible_si_devant(self.mac.appli()):
            self.mac.cible = None
            return
        for _ in range(2):
            self.mac.touche("echap")
            time.sleep(0.15)

    def ouvre_mail(self, mots="", rang=1, par_nom=False):
        """Sélectionne un mail et le lit. Sans précision : le plus récent."""
        # Le modèle peut aussi proposer un expéditeur avec la relative entière.
        mots = nom_expediteur(mots)
        self.boite()
        l = self.mails(12 if not mots else 25, bool(mots))
        if mots:
            cle = lambda m: (m["de"], m["sujet"], f"{m['de']} {m['sujet']}")
            def choix(l):  # « le mail du cabinet Morel » : celui qu'il a écrit, avant un mail qui ne fait que parler de lui
                noms = [m for m in l if ressemble(mots, m["de"]) >= 0.95]
                return noms if par_nom or noms else meilleur(l, mots, cle)
            def expediteur(l):  # pour une conversation, Mail n'affiche qu'un bout du nom : l'en-tête d'un mail déjà lu le donne en entier
                for m in [m for m in l if not m["neuf"] and 0.4 <= ressemble(mots, m["de"]) < 0.95][:3]:
                    nom, adresse = (self._entete(m) or [("", "")])[0]
                    if ressemble(mots, f"{nom} {re.sub(r'[^a-zA-Z]+', ' ', adresse)}") >= 0.95:
                        return [m]
                return []
            l = choix(l)
            if len(l) < rang:
                l = choix(self.mails(110, True)) or l
            if len(l) < rang:
                resultats = self._cherche(mots)
                noms = [m for m in resultats if ressemble(mots, m["de"]) >= 0.95]
                l = noms or expediteur(resultats) or choix(resultats)
            if not l:
                self._efface_recherche()
                raise Souci(f"Je ne trouve pas de mail pour « {mots} ».")
        if not 1 <= rang <= len(l):
            raise Souci(f"Il n'y en a que {len(l)}.")
        m = l[rang - 1]
        if not self._affiche(m):  # Mail redessine sa liste : la même ligne est cherchée une seconde fois
            neuf = next((x for x in self.mails(110, True) if all(x[k] == m[k] for k in ("de", "quand", "sujet"))), None)
            if neuf is None or not self._affiche(neuf):
                raise Souci(f"Mail n'a pas affiché le mail de {m['de']}. Redemande-le-moi.")
            m = neuf
        return self.lit_mail(m)

    def _affiche(self, m):
        """Sélectionne ce mail et vérifie que c'est bien lui qu'on voit : sinon, elle lirait le mail d'un autre, ou lui répondrait."""
        def entete():
            h = self._un(self.fenetre, "message_header")
            return " ".join(self._textes(h, 60)), str(self.attr(self._un(h, "message.from.0"), "AXValue") or "") if h is not None else ""
        deja, avant, debut = self.attr(m["ref"], "AXSelected") in (True, 1), entete(), norm(m["sujet"])[:25]
        if AS.AXUIElementSetAttributeValue(m["ref"], "AXSelected", True) != 0 and not deja:
            return False
        AS.AXUIElementPerformAction(m["ref"], "AXScrollToVisible")

        def bon():
            vu = entete()
            if debut not in norm(vu[0]) or not vu[0].strip():
                return False
            meme_expediteur = ressemble(m["de"], re.sub(r"\s*<.*", "", vu[1])) >= 0.8
            return meme_expediteur or ((deja or vu != avant) and self.attr(m["ref"], "AXSelected") in (True, 1))
        return self.mac._attend(bon, 3, 0.15)

    def _fenetre_lue(self):
        """La fenêtre du mail qu'elle a sous les yeux : la sienne s'il est ouvert à part, sinon celle de la liste."""
        # Le message au premier plan est déjà la bonne fenêtre, y compris
        # lorsque plusieurs fenêtres de Mail sont ouvertes.
        if self.mac.appli().bundleIdentifier() == "com.apple.mail":
            f = self.mac._fenetre()
            if f is not None and self._un(f, "message_view", "_MAIL_MESSAGE_CONTENT", limite=0.5) is not None and self._un(f, "Mail.subjectField", limite=0.2) is None:
                self.fenetre = f
                return
        self._ouvre("Mail", "Mail.messageList", "message_view", "_MAIL_MESSAGE_CONTENT")
        f = self.mac._fenetre()
        if f is not None and self._un(f, "Mail.subjectField", "Mail.messageList", limite=0.6) is None and self._un(f, "message_view", "_MAIL_MESSAGE_CONTENT", limite=0.6) is not None:
            self.fenetre = f
        else:
            self.fenetre, _ = self._ouvre("Mail", "Mail.messageList")

    def lit_mail(self, m=None, avec_liens=False):
        """Le mail affiché : expéditeur, sujet, texte."""
        if m is None:
            self._fenetre_lue()
        vues = self._tous(self.fenetre, "message_view") or [v for v in [self._un(self.fenetre, "_MAIL_MESSAGE_CONTENT")] if v is not None]
        if not vues:
            raise Souci("Aucun mail n'est ouvert.")
        auteur = lambda v: re.sub(r"\s*<.*", "", str(self.attr(self._un(v, "message.from.0"), "AXValue") or "")).strip()
        fil = [(v, auteur(v)) for v in vues[:8]]
        if len(fil) > 1:  # une conversation : plusieurs messages l'un sous l'autre, les siens compris. Celui qu'on lit est le plus récent de la personne nommée
            fil.sort(key=lambda x: moment(" ".join(self._textes(self._un(x[0], "message_header") or x[0], 60, 0.4))), reverse=True)
            if m is None:
                choisi = next((x for x in self.mails(60, True) if self.attr(x["ref"], "AXSelected") in (True, 1)), None) if self._un(self.fenetre, "Mail.messageList", limite=0.6) is not None else None
                m = {**choisi} if choisi else None
            if m:
                fil.sort(key=lambda x: ressemble(m["de"], x[1]) < 0.8)
        vue, de = fil[0]
        corps = self._un(vue, "_MAIL_MESSAGE_BODY")
        self.mac._attend(lambda: bool(self._textes(corps, 200, 0.5)), 2.5, 0.2)
        r = {"de": de or (m["de"] if m else ""), "quand": m["quand"] if m else "", "sujet": m["sujet"] if m else "", "texte": self._corps(corps)}
        if avec_liens:
            r["liens"] = self._liens(corps)
        if len(fil) > 1:
            r["fil"] = "".join(f"\n\nAutre message de la même conversation, écrit par {a} :\n{t[:1200]}" for v, a in fil[1:4] for t in [self._corps(self._un(v, "_MAIL_MESSAGE_BODY"), 1200, 0.6)] if t)
        return r

    def _liens(self, corps):
        """Seulement les liens du corps choisi, jamais la barre d’outils ni le reste du fil."""
        pile, liens, fin = [corps], {}, time.monotonic() + 2
        for _ in range(2500):
            if not pile:
                return list(liens.items())
            if time.monotonic() >= fin:
                break
            e = pile.pop()
            if e is None:
                continue
            if self.attr(e, "AXRole") != "AXLink":
                pile.extend(self.attr(e, "AXChildren") or [])
                continue
            url = str(self.attr(e, "AXURL") or "")
            try:
                u = urlsplit(url)
                if u.scheme != "https" or not u.hostname or u.username is not None:
                    continue
            except ValueError:
                continue
            nom = norm(" ".join(str(self.attr(e, k) or "") for k in ("AXTitle", "AXDescription", "AXValue"))
                       + " " + " ".join(self._textes(e, 40, 0.1)))
            if re.search(r"\b(signer|sign now|confirmer|valider|accepter|envoyer|payer|supprimer|desabonner|unsubscribe)\b", nom):
                continue
            if re.search(r"\b(consulter|voir|afficher|ouvrir|acceder|suivre|view|review|open|statut|status|telecharger)\b", nom):
                liens[url] = e
        return []  # parcours incomplet, impossible de garantir un choix unique

    def verifie_signature(self, sujet=None, phrase="", ouvrir_seul=False):
        """Un seul AXPress, puis lecture seule. Aucun clic par coordonnées en cas d'échec."""
        nomme = re.search(r"\b(?:mail|courriel) (?:de |d |du )(.+?)(?: pour | et | afin |$)", norm(phrase))
        if re.search(r"\b(dernier|premier|deuxieme|autre) (mail|courriel)\b", norm(phrase)):
            return "Affiche d’abord le mail concerné pour que je puisse vérifier son lien."
        m = self.lit_mail(avec_liens=True)
        if nomme and nomme[1] not in norm(m["de"]):
            return "Le nom indiqué ne correspond pas à l’expéditeur. Je n’ai rien ouvert."
        if sujet and sujet.get("genre") == "mail" and sujet.get("texte"):
            if not m["texte"].strip() or not sujet["texte"].startswith(m["texte"][:6000]):
                return "Le mail affiché a changé. Je n’ai ouvert aucun lien."
        if len(m["liens"]) != 1:
            return "Je ne trouve pas de lien de consultation unique dans ce mail. Je n’ai rien ouvert."
        url, ref = m["liens"][0]
        mac = self.mac
        mac._montre({"ref": ref})
        if (self.fenetre != mac._fenetre() or self.attr(ref, "AXRole") != "AXLink"
                or str(self.attr(ref, "AXURL") or "") != url):
            return "Le lien ou la fenêtre a changé. Je n’ai rien ouvert."
        if AS.AXUIElementPerformAction(ref, "AXPress") not in (0, -25204, -25200):
            return "Mail n’a pas pu ouvrir ce lien."

        def page():
            if not mac._navigateur_devant():
                return False
            mac._vise()
            adresse, chargee = mac._page()
            return chargee and adresse == url

        if ouvrir_seul:
            return "" if mac._attend(page, 5, 0.2) else "J’ai activé le lien, mais je ne peux pas confirmer la page d’arrivée."
        if not mac._attend(page, 8, 0.2):
            return "Je ne peux pas confirmer que la bonne page est ouverte. Signature non vérifiée."
        lignes = mac.lire()

        def indices(lignes):
            return [l.strip() for l in lignes if len(l) <= 180 and re.search(
                r"\b(signe[es]*|signature[s]?|a signer|signed|awaiting signature)\b", norm(l))]

        preuves = indices(lignes)
        if not preuves and page():
            vue = mac.voit(0)
            preuves = indices(vue.lignes()) if vue else []
        if not page() or not preuves:
            return "Je n’ai pas pu vérifier ta signature sur cette page."
        citation = "La page indique « " + " » · « ".join(preuves[:4]) + " »."
        if len(preuves) == 1 and re.search(r"\b(vous avez (deja )?signe|votre signature a ete (enregistree|recue)|you have signed)\b", norm(preuves[0])):
            return citation
        return citation + " Je ne peux pas confirmer ta signature personnelle."

    def _corps(self, corps, maxi=3500, limite=2.5):
        """Le texte d'un message, sans l'ancien message cité dessous ni les boutons de Mail."""
        texte, total = [], 0
        for l in self._textes(corps, 2500, limite) if corps is not None else []:
            if re.match(r"(Le .{8,80} a écrit|On .{8,80} wrote|-{3,} ?(Message|Original))", l):
                break
            if re.match(r"(Afficher la suite de|See More from|Voir plus de) \S", l):
                continue
            texte.append(l)
            total += len(l)
            if total > maxi:
                break
        return "\n".join(texte)

    def _brouillon(self, avant):
        """La fenêtre de rédaction qui vient de s'ouvrir."""
        trouve = []

        def la():
            trouve[:] = [f for f in self.attr(self.mac._racine()[1], "AXWindows") or [] if f not in avant and self._un(f, "Mail.subjectField", limite=0.6) is not None]
            return bool(trouve)
        if not self.mac._attend(la, 6, 0.2):
            raise Souci("La fenêtre du nouveau mail ne s'est pas ouverte.")
        return trouve[0]

    def ecrit_mail(self, a, objet, texte, sans_adresse=False):
        """Un brouillon prêt à relire. L'adresse est déduite de ses mails, sinon de ses contacts : Mail la complète, et on dit laquelle."""
        nom = a
        if a and "@" not in a:
            l = self.trouve_adresse(a)
            if len({n for n, _ in l}) > 1:
                raise Plusieurs(l)
            if l:
                nom, a = l[0]
            elif not sans_adresse:
                raise Inconnu(getattr(self, "recents", []))
        self._ouvre("Mail", "Mail.messageList", "Mail.subjectField")
        avant = list(self.attr(self.mac._racine()[1], "AXWindows") or [])
        brut = a.strip()
        adresse = brut if brut.count("@") == 1 and not any(c.isspace() for c in brut) and not any(c in brut for c in "&?#") and re.fullmatch(r"[^\s@&?#]+@[^\s@&?#]+\.\w+", brut) else ""
        subprocess.run(["/usr/bin/open", "-a", "Mail", f"mailto:{quote(adresse, safe='@')}?subject={quote(objet, safe='')}&body={quote(texte.replace(chr(10), chr(13) + chr(10)), safe='')}"], capture_output=True)
        f = self._brouillon(avant)
        if a and not adresse:
            champ = self._un(f, "Mail.toField")
            AS.AXUIElementSetAttributeValue(champ, "AXFocused", True)
            time.sleep(0.2)
            self.mac.saisir(a)
            time.sleep(1.2)  # Mail propose ses contacts
            self.mac.touche("tab")
            time.sleep(0.4)
            adresse = " ".join(re.sub(r"[\u200b-\u206f\ufffc]", "", str(self.attr(champ, "AXValue") or "")).split()) or " ".join(self._textes(champ, 30))
        self.prepare = ("mail", a)
        if not a:
            return "Le mail est écrit. Il manque le destinataire. " + ENVOI
        if "@" not in adresse and norm(a) not in norm(adresse):
            return f"Le mail est écrit, mais je n'ai pas trouvé l'adresse de {a} dans tes contacts : il faut l'ajouter. Ensuite, clique sur Envoyer."
        if nom != adresse:
            return f"Le mail pour {nom} est prêt, à l'adresse {adresse}. Relis, puis clique sur Envoyer : je n'envoie jamais à ta place."
        return f"Le mail pour {re.sub(r' *<.*', '', adresse)} est prêt. Vérifie l'adresse, puis clique sur Envoyer : je n'envoie jamais à ta place."

    def repond_mail(self, texte, attendu=None):
        """Répond au mail affiché, sans envoyer."""
        if attendu is not None:
            actuel = self.lit_mail()
            if not attendu["texte"].strip() or any(actuel[k] != attendu[k] for k in ("de", "sujet", "texte")):
                raise Souci("Le mail a changé. Je n’ai pas ouvert de réponse.")
        else:
            self._fenetre_lue()
        qui = re.sub(r"\s*<.*", "", str(self.attr(self._un(self.fenetre, "message.from.0"), "AXValue") or "")).strip()
        avant = list(self.attr(self.mac._racine()[1], "AXWindows") or [])
        b = self._un(self.fenetre, "reply")
        if b is None or AS.AXUIElementPerformAction(b, "AXPress") not in (0, -25204):
            raise Souci("Ouvre d'abord le mail auquel répondre.")
        f = self._brouillon(avant)
        app, ax = self.mac._racine()
        def corps_actif():
            if not self.mac._cible_si_devant(app) or self.mac._fenetre() != f:
                return False
            actif = self.attr(ax, "AXFocusedUIElement")
            return actif is not None and self.attr(actif, "AXRole") in ("AXWebArea", "AXTextArea", "AXLayoutArea")
        if not self.mac._attend(corps_actif, 1.5, 0.05):
            raise Souci("Le brouillon est ouvert, mais le corps du mail n’est pas actif. Je n’ai rien écrit.")
        self.mac._saisir(texte, corps_actif)
        if not corps_actif() or norm(texte) not in norm(" ".join(self.mac.lire())):
            raise Souci("Le brouillon est ouvert, mais je ne peux pas vérifier toute la réponse. Je ne la répète pas.")
        vers = re.sub(r"[\u200b-\u206f\ufffc]", "", str(self.attr(self._un(f, "Mail.toField"), "AXValue") or ""))  # dans une conversation, le premier message affiché peut être le sien : c'est le brouillon qui dit à qui on répond
        qui = re.sub(r"\s*<.*", "", vers).strip() or qui
        self.prepare = ("mail", "")
        return f"La réponse{f' à {qui}' if qui else ''} est écrite. " + ENVOI.replace("C'est prêt. ", "")

    # ------------------------------------------------------------ messages
    def conversations(self, maxi=10):
        self.fenetre, liste = self._ouvre("Messages", "ConversationList")
        # Une discussion détachée peut masquer la liste même lorsque Messages est devant.
        if self.mac._fenetre() != self.fenetre:
            self._leve(self.fenetre)
            if not self.mac._attend(lambda: self.mac._fenetre() == self.fenetre, 1):
                raise Souci("Je ne peux pas afficher la fenêtre principale de Messages.")
        r = []
        for c in (self.attr(liste, "AXChildren") or [])[:maxi]:
            while self.attr(c, "AXChildren"):
                c = self.attr(c, "AXChildren")[0]
            d = " ".join(str(self.attr(c, "AXDescription") or "").split())
            actions = AS.AXUIElementCopyActionNames(c, None)[1] or []
            qui = next((x[1] for a in actions for x in [re.search(r"Name:(?:Épingler|Désépingler|Pin|Unpin) (.+)", str(a).split("\n")[0])] if x), d.split(",")[0]).strip()
            if d:
                r.append({"qui": qui, "dernier": d.removeprefix(qui).strip(" ,"), "choisie": bool(self.attr(c, "AXSelected")), "neuf": "Marquer comme lu" in str(actions) or "Mark as Read" in str(actions), "ref": c})
        if not r:
            raise Souci("Je ne vois aucune conversation dans Messages.")
        return r

    def _contact(self, qui):
        liste = self.conversations(100)
        l = [x for x in liste if norm(x["qui"]) == norm(qui)] or meilleur(liste, qui, lambda c: (c["qui"],))
        exacts = [c for c in l if norm(c["qui"]) == norm(qui)] or [c for c in l if not re.search(r",| et ", c["qui"])] or l
        if not exacts:
            raise Souci(f"Je ne trouve pas de conversation avec {qui} dans Messages.")
        if len(exacts) > 1:
            raise Souci("J'en vois plusieurs : " + ", ".join(c["qui"] for c in exacts[:4]) + ". Dis-moi laquelle, en entier.")
        return exacts[0]

    def ouvre_conversation(self, qui):
        return self._selection(self._contact(qui))

    def _nom_ouvert(self):
        """La conversation choisie dans la liste. C'est elle qui recevrait le texte : on ne se fie à rien d'autre."""
        selection = [c["qui"] for c in self.conversations(100) if c["choisie"]]
        return selection[0] if len(selection) == 1 else ""

    def _selection(self, c):
        """Vise la ligne elle-même, même quand deux contacts portent le même nom."""
        ref = c["ref"]
        def ouverte():
            return (self.attr(ref, "AXSelected") and
                    self._un(self.fenetre, "TranscriptCollectionView", limite=.3) is not None)
        if not self.attr(ref, "AXSelected"):
            AS.AXUIElementPerformAction(ref, "AXScrollToVisible")
            AS.AXUIElementPerformAction(ref, "AXPress")
        if not self.mac._attend(ouverte, .5, .08):
            # Messages peut garder deux lignes sélectionnées et masquer le fil.
            # Une seconde pression n’est utile que si cette sélection multiple est vérifiée.
            selection = [x["ref"] for x in self.conversations(100) if x["choisie"]]
            if len(selection) > 1 and ref in selection:
                AS.AXUIElementPerformAction(ref, "AXPress")
            if not self.mac._attend(ouverte, 1.5, .08):
                raise Souci("Messages n’a pas affiché la discussion demandée.")
        if [x["ref"] for x in self.conversations(100) if x["choisie"]] != [ref]:
            raise Souci("Je ne peux pas isoler la conversation demandée.")
        self.dernier = (c["qui"], time.time())
        return c["qui"]

    def _bulles(self, nom, maxi):
        """Une ligne horodatée représente un message, y compris les liens et pièces jointes."""
        zone = self._un(self.fenetre, "TranscriptCollectionView")
        cadre = self.mac._cadre(zone) if zone is not None else None
        if not cadre:
            return []
        lignes, pile = [], [zone]
        for _ in range(600):
            if not pile:
                break
            e = pile.pop()
            enfants = self.attr(e, "AXChildren") or []
            if not enfants:
                continue
            d = str(self.attr(e, "AXDescription") or "")
            heure = heure_message(d) if "," in d and re.search(r"\d{1,2}:\d\d\s*$", d) else None
            if not heure or self.attr(e, "AXRole") != "AXGroup":
                pile.extend(enfants)
                continue
            rects = [r for f in enfants if (r := self.mac._cadre(f)) and r[2] > 0]
            if not rects:
                continue
            bord = max(r[0]+r[2] for r in rects)
            texte = self._un(e, "CKBalloonTextView", maxi=30)
            t = str(self.attr(texte, "AXValue") or "").strip() if texte is not None else ""
            if not t and len(enfants) == 1 and self.attr(enfants[0], "AXRole") == "AXGroup" and d.count(",") >= 2:
                t = d.split(",", 1)[1].rsplit(",", 1)[0].strip()
            minutes = heure[1]
            libelle = f"Pièce jointe ou contenu non textuel à {minutes//60} h {minutes%60:02d}"
            lignes.append({"qui": "toi" if bord > cadre[0]+cadre[2]-60 else nom,
                           "texte": t[:600] or libelle,
                           "heure": heure, "ref": e, "media": not t, "y": min(r[1] for r in rects)})
            if len(lignes) >= maxi:
                break
        return sorted(lignes, key=lambda x: x["y"])

    def _lit_fil(self, c, maxi=30):
        change = not self.attr(c["ref"], "AXSelected")
        nom = self._selection(c)
        if change:
            time.sleep(.25)
        extrait = norm(c["dernier"].rsplit(",", 1)[0])
        def lit():
            bulles = self._bulles(nom, maxi)
            if not bulles or not self.attr(c["ref"], "AXSelected"):
                return None
            dernier = norm(bulles[-1]["texte"])
            if bulles[-1]["media"] or (extrait and dernier and (dernier in extrait or extrait in dernier)):
                return bulles
        bulles = lit()
        if not bulles:
            if self.mac._fenetre() != self.fenetre or not self.attr(c["ref"], "AXSelected"):
                raise Souci("La conversation a changé.")
            self.mac.defiler("bas", 12)
            bulles = lit()
        if not bulles:
            raise Souci("Je ne peux pas vérifier la dernière bulle de cette conversation.")
        return bulles

    def lit_messages(self, qui="", maxi=10):
        if qui:
            c = self._contact(qui)
        else:
            selection = [x for x in self.conversations(100) if x["choisie"]]
            if len(selection) != 1:
                raise Souci("Je ne vois pas quelle conversation est ouverte.")
            c = selection[0]
        return c["qui"], self._lit_fil(c, maxi)

    def recus_messages(self, nombre=1, qui="", rang=0):
        """Fusionne les messages entrants, puis replace à l’écran le résultat demandé."""
        fils = [self._contact(qui)] if qui else self.conversations(30)
        candidats = []
        for i, c in enumerate(fils[:8]):
            date = heure_message(c["dernier"])
            if len(candidats) >= nombre and date:
                limite = (date[0], date[1] if date[0] == 0 else 1439)
                if limite < candidats[nombre-1][0]:
                    break
            bulles = self._lit_fil(c)
            jour_fil = date[0] if date else -i
            if len(candidats) >= nombre and date and (jour_fil, bulles[-1]["heure"][1]) < candidats[nombre-1][0]:
                break  # l’heure du dernier élément affine la date de la liste (« hier »)
            minute = 1440
            for j, b in enumerate(reversed(bulles)):
                h = b["heure"][1]
                if h > minute:
                    jour_fil -= 1
                minute = h
                if b["qui"] != "toi":
                    candidats.append(((jour_fil, h), i, j, c, b))
            candidats.sort(key=lambda t: (t[0], -t[1], -t[2]), reverse=True)
            if qui or (len(candidats) >= nombre and candidats[nombre-1][2] == 0):
                break
        if not candidats or rang > len(candidats):
            raise Souci("Je n’ai pas trouvé assez de messages reçus pour afficher celui-là.")
        _, _, j, c, b = candidats[max(0, rang-1)]
        if not self.attr(c["ref"], "AXSelected"):
            nouvelles = self._lit_fil(c)
            if len(nouvelles) <= j or any(nouvelles[-1-j][k] != b[k] for k in ("texte","qui","heure")):
                raise Souci("La conversation a changé pendant la recherche.")
            b = nouvelles[-1-j]
        AS.AXUIElementPerformAction(b["ref"], "AXScrollToVisible")
        if not self.attr(c["ref"], "AXSelected"):
            raise Souci("La conversation a changé.")
        # Indiquer la bulle exacte, sans cliquer sur un lien ou une pièce jointe.
        enfants = self.attr(b["ref"], "AXChildren") or []
        if enfants:
            cible = max(enfants, key=lambda e: (self.mac._cadre(e) or (0, 0, 0, 0))[2])
            self.mac.indique_element(cible)
        return [(x["qui"], x["texte"]) for _, _, _, _, x in candidats[max(0, rang-1):nombre]]

    def dernier_recu(self):
        return self.recus_messages()[0]

    def ecrit_message(self, qui, texte, attendu=None):
        """Pose le texte dans le champ de la bonne conversation. La touche Entrée enverrait : elle n'est jamais utilisée."""
        texte = " ".join(texte.split())
        if qui:
            nom = self.ouvre_conversation(qui)
        else:
            self.fenetre, _ = self._ouvre("Messages", "ConversationList")
            nom = self._nom_ouvert()
        if attendu and nom != attendu:
            raise Souci("La conversation a changé. Je n’ai rien écrit.")
        champ = self._un(self.fenetre, "messageBodyField")
        if champ is None or not nom:
            raise Souci("Je ne vois pas où écrire dans cette conversation.")
        avant = str(self.attr(champ, "AXValue") or "").strip()
        if avant and self.prepare != ("message", norm(avant)):
            raise Souci(f"Il y a déjà un texte commencé pour {nom} : je n'y touche pas.")
        AS.AXUIElementSetAttributeValue(champ, "AXFocused", True)
        if self._nom_ouvert() != nom or self._un(self.fenetre, "messageBodyField") != champ or str(self.attr(champ, "AXValue") or "").strip() != avant:
            raise Souci("La conversation ou le brouillon a changé. Je n’ai rien écrit.")
        AS.AXUIElementSetAttributeValue(champ, "AXValue", texte)
        if not self.mac._attend(lambda: norm(self.attr(champ, "AXValue")) == norm(texte), 1.5, 0.1):
            raise Souci("Le texte ne s'est pas écrit dans Messages.")
        self.prepare = ("message", norm(texte))
        return f"Le message pour {nom} est écrit. " + ENVOI.replace("C'est prêt. ", "")
