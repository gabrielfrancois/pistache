"""Tout ce qui touche à macOS : lire l'écran par l'API d'accessibilité, cliquer, écrire."""
import os
import re
import subprocess
import threading
import time
import unicodedata

from AppKit import NSEvent, NSPasteboard, NSScreen, NSWorkspace

from urllib.parse import quote, unquote, urlparse

from coeur import GENRES_CHAMP, norm, quelles_applis, trouve
from fichiers import DOCUMENTS
from verrou import dernier_geste, AS, Q, app_devant, saut_interdit
from tableau import LISIBLES, Souci, Tableau, TableauWeb, enregistre_excel, non_enregistre, ouvert_dans_excel

GENRES = {
    "AXButton": "bouton", "AXPopUpButton": "liste", "AXMenuButton": "menu", "AXLink": "lien",
    "AXCheckBox": "case", "AXRadioButton": "option", "AXSwitch": "case", "AXTextField": "champ",
    "AXSearchField": "champ", "AXTextArea": "zone de texte", "AXComboBox": "champ", "AXMenuItem": "menu",
    "AXTab": "onglet", "AXDisclosureTriangle": "bouton", "AXSlider": "curseur", "AXDateField": "date", "AXDateTimeArea": "date",
}
ATTRS = ["AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXPosition", "AXSize", "AXChildren",
         "AXPlaceholderValue", "AXEnabled", "AXHelp", "AXTitleUIElement"]
TOUCHES = {"entree": 36, "tab": 48, "espace": 49, "echap": 53, "bas": 125, "haut": 126, "gauche": 123, "droite": 124}
MODIFS = {"alt": Q.kCGEventFlagMaskAlternate, "cmd": Q.kCGEventFlagMaskCommand, "maj": Q.kCGEventFlagMaskShift, "ctrl": Q.kCGEventFlagMaskControl}
NAVIGATEURS = r"safari|chrome|firefox|edge|brave|vivaldi|opera|browser|orion|company\.thebrowser"
INTERDITES = {"com.apple.keychainaccess", "com.apple.Passwords"}  # jamais lues : elles affichent des mots de passe
NOMS_FR = {"calendrier": "Calendar", "agenda": "Calendar", "reglages": "System Settings", "reglages systeme": "System Settings",
           "preferences": "System Settings", "apercu": "Preview", "calculatrice": "Calculator", "calculette": "Calculator",
           "rappels": "Reminders", "plans": "Maps", "musique": "Music", "contacts": "Contacts", "horloge": "Clock",
           "dictaphone": "Voice Memos", "textedit": "TextEdit", "chrome": "Google Chrome", "word": "Microsoft Word",
           "excel": "Microsoft Excel", "outlook": "Microsoft Outlook", "teams": "Microsoft Teams"}


def attr(el, nom):
    if el is None:
        return None
    err, v = AS.AXUIElementCopyAttributeValue(el, nom, None)
    return v if err == 0 else None


def _texte(v):
    return v.strip() if isinstance(v, str) else ""


def _point(v, genre):
    try:
        ok, p = AS.AXValueGetValue(v, genre, None)
        if ok:
            return (p.x, p.y) if genre == 1 else (p.width, p.height)
    except Exception:
        pass
    return None


def entre(tout, curseur, ajout, lignes=False):
    """Ce qu'il faut taper pour que l'ajout ne se colle ni au mot d'avant, ni à celui d'après. Une phrase entière posée devant une autre ligne prend la sienne."""
    avant, apres = tout[:curseur[0]], tout[curseur[1]:]
    if avant and not avant[-1].isspace() and ajout[:1] not in ",.;:)\n":
        ajout = " " + ajout
    if apres and not apres[0].isspace() and apres[0] not in ",.;:!?)" and not ajout[-1:].isspace():
        ajout += "\n" if lignes and (not avant or avant[-1] == "\n") and ajout[-1:] in ".!?" else " "
    return ajout


def autre_moteur(url):
    """La même recherche sur DuckDuckGo, ou "" si ce n'est pas une recherche Google."""
    m = re.match(r"https://www\.google\.com/search\?(.*)", url)
    q = re.search(r"(?:^|&)q=([^&]+)", m[1]) if m else None
    return f"https://duckduckgo.com/?q={q[1]}" + ("&iax=images&ia=images" if "udm=2" in m[1] else "") if q else ""


class Mac:
    _lecture = threading.local()

    def __init__(self):
        """À créer sur le fil principal : la lecture du clavier l'exige."""
        self.codes, self.prepares = {}, set()
        for code in range(51):
            for maj, drapeau in ((False, 0), (True, Q.kCGEventFlagMaskShift)):
                ev = Q.CGEventCreateKeyboardEvent(None, code, True)
                Q.CGEventSetFlags(ev, drapeau)
                try:
                    c = NSEvent.eventWithCGEvent_(ev).characters()
                except Exception:
                    c = None
                if c and len(c) == 1 and c not in self.codes:
                    self.codes[c] = (code, maj)

    # ------------------------------------------------------------ voir
    @property
    def carte(self):
        if getattr(self, "_carte", None) is None:
            from fichiers import Carte
            self._carte = Carte()
        return self._carte

    def voit(self, frais=1.0):
        """Une image de la fenêtre de devant et son texte, ou None sans l'autorisation. Gardée une seconde, en mémoire vive."""
        import vue
        app = self.appli()
        if app is None or app.bundleIdentifier() in INTERDITES:
            return None
        r = getattr(self, "_regard", None)
        if r is None or r[0] != app.processIdentifier() or time.time() - r[1].quand > frais:
            neuf = vue.regarde(app.processIdentifier())
            self._regard = r = (app.processIdentifier(), neuf) if neuf is not None else None
        return r[1] if r else None

    def noms_au_point(self, centre):
        """Ce qui est vraiment à cet endroit, d'après macOS et d'après le texte affiché : c'est ça qui sera cliqué, quel que soit le nom qu'on lui a donné."""
        from verrou import au_point
        yeux = getattr(self, "_regard", None)
        return [*au_point(*centre), *(yeux[1].sous(centre) if yeux else [])]

    def validerait(self, touche):
        """Les boutons qu'Entrée ou Espace presserait : celui qui est actif, celui par défaut de la fenêtre, et sur une page, ceux du formulaire où est le curseur."""
        from verrou import noms_du_bouton
        fen, f = self._fenetre(), attr(AS.AXUIElementCreateApplication(self.appli().processIdentifier()), "AXFocusedUIElement")
        role = attr(f, "AXRole") if f is not None else None
        champ = role in ("AXTextField", "AXTextArea", "AXComboBox", "AXSearchField", "AXWebArea")
        noms = noms_du_bouton(f) if f is not None and not champ else []
        if touche == "entree":
            defaut = attr(fen, "AXDefaultButton") if fen is not None else None
            noms += noms_du_bouton(defaut) if defaut is not None else []
            cherche = attr(f, "AXSubrole") == "AXSearchField" or re.search(r"\b(rech|recherch\w*|search|adresse)\b", norm(f"{attr(f, 'AXTitle')} {attr(f, 'AXDescription')} {attr(f, 'AXPlaceholderValue')}")) if f is not None else False
            if champ and not cherche and self._navigateur() and self._dans_page(f):
                noms += [e["nom"] for e in self.regarder()["elements"] if e.get("page") and e["genre"] == "bouton"]
        return noms

    def trace(self):
        """Où elle écrit et ce qui s'y trouve : pour n'annuler plus tard que son propre texte."""
        app = self.appli()
        f = attr(AS.AXUIElementCreateApplication(app.processIdentifier()), "AXFocusedUIElement")
        v = attr(f, "AXValue") if f is not None else None
        return app.processIdentifier(), str(attr(self._fenetre(), "AXTitle") or ""), v if isinstance(v, str) else None

    def clique_vu(self, centre, *noms):
        """Clique à un endroit vu dans l'image, quand l'application ne nomme pas ses boutons. Le verrou d'envoi vaut ici aussi."""
        from verrou import ENVOI, EnvoiRefuse
        if any(ENVOI.search(norm(n)) for n in noms):
            raise EnvoiRefuse()
        # Une cible repérée visuellement peut être le texte enfant d’un vrai bouton.
        # Utiliser sa référence vérifiée plutôt qu’un clic brut sur le pixel.
        cible = self.element_au_point(*centre)
        if cible and cible["genre"] in ("lien", "bouton", "case", "option") and cible["nom"]:
            if norm(cible["nom"]) in [norm(n) for n in noms]:
                return self.cliquer(cible)
        self._clic = time.time()
        self._regard = None
        self._souris(*centre)
        time.sleep(0.2)
        return "clic envoyé"

    # ------------------------------------------------------------ lire l'écran
    def _ferme_bulle(self):
        """« Enregistrer le mot de passe ? » bloque toute la page : « Décider plus tard », donc rien n'est enregistré ni refusé pour toujours."""
        fen = self._fenetre()
        f = attr(AS.AXUIElementCreateApplication(self.appli().processIdentifier()), "AXFocusedUIElement")
        for b in [f, *list(attr(fen, "AXChildren") or [])] if fen is not None else []:
            if b is None or attr(b, "AXRole") != "AXSheet":
                continue
            enfants = list(attr(b, "AXChildren") or [])
            if any(re.search(r"mot de passe|password", norm(f"{attr(x, 'AXValue')}")) for x in enfants):
                for x in enfants:
                    if attr(x, "AXRole") == "AXButton" and re.fullmatch(r"decider plus tard|pas maintenant|plus tard|not now", norm(attr(x, "AXTitle"))):
                        AS.AXUIElementPerformAction(x, "AXPress")
                        time.sleep(0.35)
                        return True
        return False

    def _ferme_menu(self):
        """Un menu resté ouvert capte tous les clics : on le referme avant de commencer."""
        app = self.appli()
        if app is None:
            return
        if not self._cible_si_devant(app):  # borné navigateur par nouvelle_demande : Échap ne part qu'ici, et seulement si cette app est devant
            self.cible = None
            return
        ax = AS.AXUIElementCreateApplication(app.processIdentifier())
        f = attr(ax, "AXFocusedUIElement")
        if attr(f, "AXRole") in ("AXMenu", "AXMenuItem") if f is not None else False:
            self._frappe(TOUCHES["echap"], ())

    def nouvelle_demande(self):
        self.cible, self._travail, self._depart, self._deja = None, None, None, False
        if self._navigateur_devant():
            self._ferme_menu()
            self._ferme_bulle()
            self._depart, self._depart_fenetre = self.onglets() or None, self._fenetre()

    def _vise(self):
        """Verrouille la suite de la demande sur l'application qui vient de passer devant."""
        app = app_devant()
        if app is not None and app.processIdentifier() != os.getpid():
            self.cible = self.derniere = app

    def _cible_si_devant(self, app_ou_pid):
        """Fixe `cible` sur l'application au premier plan, seulement si c'est bien celle visée. False sinon : Échap ne partira pas."""
        pid = app_ou_pid if isinstance(app_ou_pid, int) else app_ou_pid.processIdentifier() if app_ou_pid is not None else None
        devant = app_devant()
        if pid is None or devant is None or pid == os.getpid() or devant.processIdentifier() != pid:
            self.cible = None  # pas de cible périmée : _frappe refusera Échap tant qu'aucune app n'a été revalidée
            return False
        self.cible = self.derniere = devant
        return True

    def suit(self):
        """Retient la dernière application utilisée, pour y revenir quand la fenêtre de Pistache est devant."""
        app = app_devant()
        if app is not None and app.processIdentifier() != os.getpid():
            self.derniere = app
            pid = app.processIdentifier()
            if pid != getattr(self, "_suivi", None):  # ses menus sont lus d'avance, pendant qu'elle parle encore
                self._suivi = pid
                threading.Thread(target=self.menus, args=(app,), daemon=True).start()

    def appli(self):
        """L'application sur laquelle on travaille : jamais Pistache elle-même."""
        # Le fil de prélecture ne doit jamais activer une fenêtre, même si
        # une autre demande possède encore une cible verrouillée.
        if getattr(self._lecture, "app", None) is not None:
            return self._lecture.app
        ws = NSWorkspace.sharedWorkspace()
        app, cible = app_devant(), getattr(self, "cible", None)
        if cible is not None and not cible.isTerminated():  # une demande est en cours dans cette application
            pid = app.processIdentifier() if app is not None else None
            if pid == cible.processIdentifier():
                return cible
            if pid not in (None, os.getpid()) and time.time() - (clic := getattr(self, "_clic", 0)) < 3 and dernier_geste() < clic + 0.4:
                self.cible = app  # c'est notre clic qui a ouvert une autre application, et personne n'a touché au clavier ni à la souris depuis
                return app
            app = cible  # quelqu'un a changé de fenêtre : on revient à la bonne, on n'écrit pas ailleurs
        elif app is not None and app.processIdentifier() != os.getpid():
            self.derniere = app
            return app
        else:
            app = getattr(self, "derniere", None)
        if app is None or app.isTerminated():
            app = next((x for x in ws.runningApplications() if x.activationPolicy() == 0 and x.processIdentifier() != os.getpid()
                        and x.bundleIdentifier() == "com.apple.finder"), None)
        if app is not None:
            devant = lambda: app_devant().processIdentifier() == app.processIdentifier()
            app.activateWithOptions_(3)
            if not self._attend(devant, 0.5) and app.bundleURL() is not None:
                subprocess.run(["/usr/bin/open", str(app.bundleURL().path())], capture_output=True)
                self._attend(devant, 1.0)
        return app or app_devant()

    @staticmethod
    def _attend(condition, delai=1.0, pas=0.03):
        """Attend juste ce qu'il faut, au lieu d'une pause fixe."""
        fin = time.time() + delai
        while time.time() < fin:
            if condition():
                return True
            time.sleep(pas)
        return False

    def _racine(self):
        app = self.appli()
        pid = app.processIdentifier()
        ax = AS.AXUIElementCreateApplication(pid)
        AS.AXUIElementSetMessagingTimeout(ax, 1.5)
        if pid not in self.prepares:  # Chrome, Edge et Electron ne montrent leurs pages qu'à la demande
            AS.AXUIElementSetAttributeValue(ax, "AXManualAccessibility", True)
            self.prepares.add(pid)
            if re.search(r"chrom|edge|brave|vivaldi|opera|electron|slack|teams|arc|com\.openai\.codex", (app.bundleIdentifier() or "") + (app.localizedName() or ""), re.I):
                AS.AXUIElementSetAttributeValue(ax, "AXEnhancedUserInterface", True)
                if app.bundleIdentifier() != "com.openai.codex" or attr(attr(ax, "AXFocusedUIElement"), "AXRole") != "AXTextArea":
                    time.sleep(0.8)
        return app, ax

    def prepare(self):
        """Lit l'écran d'avance, pendant qu'elle finit sa phrase."""
        app = app_devant()
        if app is None or app.processIdentifier() == os.getpid():
            self._avance = None
            return
        ancienne = getattr(self, "_avance", None)
        if ancienne and ancienne["pid"] == app.processIdentifier() and ancienne["fil"].is_alive():
            return
        boite = {"quand": time.time(), "pid": app.processIdentifier()}

        def lit():
            self._lecture.app = app
            try:
                boite["fen"] = self._fenetre()
                boite["titre"] = attr(boite["fen"], "AXTitle")
                boite["vue"] = self._regarde()
            except Exception:
                pass
            finally:
                del self._lecture.app
        boite["fil"] = threading.Thread(target=lit, daemon=True)
        self._avance = boite
        boite["fil"].start()

    def _meme_vue(self, boite):
        app = app_devant()
        if app is None or app.processIdentifier() != boite["pid"] or time.time() - boite["quand"] >= 4:
            return False
        geste = dernier_geste()
        if isinstance(geste, (int, float)) and geste > boite["quand"]:
            return False
        if boite.get("fen") is None or attr(boite["fen"], "AXTitle") != boite.get("titre"):
            return False
        ax = AS.AXUIElementCreateApplication(boite["pid"])
        return boite.get("fen") is not None and boite["fen"] == (attr(ax, "AXFocusedWindow") or attr(ax, "AXMainWindow"))

    def noms_affiches(self):
        """Les noms propres visibles à l'écran (un patient dans un tableau, un contact) : la transcription les écrira bien. En mémoire vive seulement."""
        boite = getattr(self, "_avance", None)
        if not boite:
            return []
        boite["fil"].join(0.25)
        if not self._meme_vue(boite):
            return []
        vue = boite.get("vue") or {}
        textes = [*vue.get("textes", []), *[str(e["valeur"] or e["nom"]) for e in vue.get("elements", []) if e["visible"] and not e.get("secret")]]
        noms = [m for t in textes[:400] for m in re.findall(r"\b[A-ZÀ-Ý][a-zà-ÿ]{2,}(?:[ -][A-ZÀ-Ý][a-zà-ÿ]{2,})+", t[:200])]
        return list(dict.fromkeys(noms))[:20]

    temps_ecran = 0.0  # pour le journal : des durées, jamais ce qui est lu

    def regarder(self):
        boite, self._avance = getattr(self, "_avance", None), None  # ne sert qu'une fois : après une action, l'écran a changé
        debut = time.time()
        try:
            if boite and self._meme_vue(boite):
                boite["fil"].join(1.7)
                if boite.get("vue") and self._meme_vue(boite):
                    return boite["vue"]
            return self._regarde()
        finally:
            self.temps_ecran += time.time() - debut

    def elements_clic(self):
        """Un clic nommé ne nécessite ni inventaire des menus ni OCR préalable."""
        if getattr(self, "_avance", None) and self._meme_vue(self._avance):
            return self.regarder()["elements"]
        return self._regarde(clic=True)["elements"]

    def _regarde(self, limite=1.6, maxi=2500, clic=False):
        app, ax = self._racine()
        vue = {"app": app.localizedName() or "", "titre": "", "focus": "", "elements": [], "textes": [], "cadre": None, "menus": []}
        if app.bundleIdentifier() in INTERDITES:
            vue["titre"] = "application protégée"
            return vue
        fen = attr(ax, "AXFocusedWindow") or attr(ax, "AXMainWindow")
        if fen is None:
            return vue
        vue["titre"] = _texte(attr(fen, "AXTitle"))
        doc = attr(fen, "AXDocument")
        if isinstance(doc, str) and doc:
            u = urlparse(doc)
            vue["document"] = unquote(u.path) if u.scheme == "file" else doc
        pos, taille = _point(attr(fen, "AXPosition"), 1), _point(attr(fen, "AXSize"), 2)
        if pos and taille:
            vue["cadre"] = (*pos, *taille)
        focus = attr(ax, "AXFocusedUIElement")
        if focus is not None:
            vue["selection"] = _texte(attr(focus, "AXSelectedText"))[:400]
        if not clic:
            vue["menus"] = list(self.menus())
        zone = self._zone_web() if re.search(NAVIGATEURS, app.bundleIdentifier() or "", re.I) else None
        fin, pile, vus = time.time() + limite, [(fen, "")] + ([(zone, "")] if zone is not None else []), 0  # la page d'abord, la barre du navigateur ensuite
        dans_page = zone is not None
        dernier = None  # dernier texte lu : sert de nom aux champs sans étiquette
        while pile and vus < maxi and time.time() < fin:
            el, groupe = pile.pop()
            vus += 1
            if dans_page and not pile and el == fen:
                dans_page = False
            elif not dans_page and zone is not None and el == zone:
                continue  # déjà lue
            err, v = AS.AXUIElementCopyMultipleAttributeValues(el, ATTRS, 0, None)
            if err != 0 or v is None:
                continue
            d = dict(zip(ATTRS, v))
            role, sous = _texte(d["AXRole"]), _texte(d["AXSubrole"])
            enfants = d["AXChildren"]
            if role == "AXWebArea" and not vue.get("url"):
                vue["url"] = str(attr(el, "AXURL") or "")
            if role in ("AXGroup", "AXRadioGroup"):  # la question à laquelle répondent « Oui » et « Non »
                titre = _texte(d["AXTitle"]) or _texte(d["AXDescription"])
                groupe = titre if 0 < len(titre) <= 120 else groupe
            if role in ("AXDateField", "AXDateTimeArea"):
                enfants = ()
            if isinstance(enfants, (list, tuple)) or hasattr(enfants, "objectAtIndex_"):
                pile.extend((x, groupe) for x in reversed(list(enfants)))
            p, t = _point(d["AXPosition"], 1), _point(d["AXSize"], 2)
            visible = True
            if p and t and vue["cadre"]:
                x, y, l, h = vue["cadre"]
                visible = t[0] > 1 and t[1] > 1 and p[0] < x + l and p[0] + t[0] > x and p[1] < y + h and p[1] + t[1] > y
            if role == "AXStaticText":
                s = _texte(d["AXValue"]) or _texte(d["AXTitle"])
                if s:
                    if visible and p and (dans_page or zone is None):
                        vue["textes"].append(s)
                    dernier = (s, p)
                continue
            genre = GENRES.get(role)
            if sous == "AXTabButton":
                genre = "onglet"
            if not genre or d["AXEnabled"] is False or d["AXEnabled"] == 0:
                continue
            secret = sous == "AXSecureTextField"
            if not secret and role in ("AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"):
                try:
                    ident = attr(el, "AXIdentifier")
                except Exception:
                    ident = None
                secret = bool(re.search(r"password|mot de passe|mdp", " ".join(str(x or "") for x in (d.get("AXDescription"), d.get("AXHelp"), d.get("AXTitle"), d.get("AXPlaceholderValue"), ident)), re.I))
            nom = _texte(d["AXTitle"]) or _texte(d["AXDescription"])
            if not nom and not isinstance(d["AXTitleUIElement"], (str, int, float)):
                try:
                    etiq = attr(d["AXTitleUIElement"], "AXValue") or attr(d["AXTitleUIElement"], "AXTitle")
                    nom = _texte(etiq)
                except Exception:
                    pass
            nom = nom or _texte(d["AXPlaceholderValue"])
            if not nom and genre in GENRES_CHAMP | {"case", "option"} and dernier and dernier[1] and p:
                dx, dy = abs(p[0] - dernier[1][0]), p[1] - dernier[1][1]
                if -12 <= dy <= 60 and dx <= 420:
                    nom = dernier[0].rstrip(" :*")
            nom = nom or _texte(d["AXHelp"])
            if not nom and genre in ("lien", "bouton"):
                nom = self._texte_interieur(enfants)
            val = d["AXValue"]
            if genre in ("case", "option", "onglet"):
                val = bool(val) if isinstance(val, (int, float, bool)) else False
            elif secret:
                val = ""
            else:
                val = _texte(val) if isinstance(val, str) else (val if isinstance(val, (int, float)) else "")
            if genre == "bouton" and not nom and isinstance(val, str):
                nom = val
            e = {"id": len(vue["elements"]) + 1, "genre": genre, "nom": nom, "valeur": val, "visible": visible,
                 "ref": el, "role": role, "secret": secret, "pos": p, "taille": t,
                 "groupe": groupe if genre in ("case", "option") and norm(groupe) != norm(nom) else "", "page": dans_page}
            vue["elements"].append(e)
            if focus is not None and el == focus:
                vue["focus"] = nom or genre
        if re.match(r"https://docs\.google\.com/spreadsheets/", vue.get("url", "")):
            vue["en_ligne"] = "Google Sheets"
        elif re.search(r"sharepoint\.com|onedrive\.live\.com|excel\.cloud\.microsoft|officeapps\.live\.com|office\.com", vue.get("url", "")) \
                and re.search(r"\.xls|excel", vue["titre"] + vue.get("url", ""), re.I):
            vue["en_ligne"] = "Excel en ligne"
        if not clic and not vue.get("en_ligne") and sum(map(len, vue["textes"])) + sum(len(e["nom"]) for e in vue["elements"] if e["page"]) < 200 and (vue.get("url") or not vue["elements"]):
            yeux = self.voit()  # la page ne donne presque rien à lire (document dessiné, PDF scanné, image) : on lit l'image
            if yeux is not None:
                vue["textes"] += [l for l in yeux.lignes() if l not in vue["textes"]][:80]
        return vue

    def _texte_interieur(self, enfants, profondeur=3):
        try:
            for c in list(enfants or [])[:6]:
                s = _texte(attr(c, "AXValue")) or _texte(attr(c, "AXTitle")) or _texte(attr(c, "AXDescription"))
                if not s and profondeur:
                    s = self._texte_interieur(attr(c, "AXChildren"), profondeur - 1)
                if s:
                    return s
        except Exception:
            pass
        return ""

    # ------------------------------------------------------------ agir
    def _montre(self, e):
        if not e.get("visible"):
            AS.AXUIElementPerformAction(e["ref"], "AXScrollToVisible")
            time.sleep(0.15)
        return self._centre(e["ref"])

    @staticmethod
    def _centre(ref):
        p, t = _point(attr(ref, "AXPosition"), 1), _point(attr(ref, "AXSize"), 2)
        return (p[0] + t[0] / 2, p[1] + t[1] / 2) if p and t else None

    def indique_element(self, ref):
        centre = self._centre(ref)
        if centre:
            self.pointe(*centre)

    def pointe(self, x, y):
        """Sans interface graphique (tests). L’interface installe son indicateur au démarrage."""

    def _souris(self, x, y):
        self.pointe(x, y)
        for genre in (Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
            Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, genre, (x, y), Q.kCGMouseButtonLeft))
            time.sleep(0.04)

    def clic_point(self, x, y, genre="simple"):
        """Clic à un endroit précis : simple, double ou droit."""
        self.pointe(x, y)
        if genre == "droit":
            suite, bouton, nombres = (Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp), Q.kCGMouseButtonRight, (1,)
        else:
            suite, bouton, nombres = (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp), Q.kCGMouseButtonLeft, (1, 2) if genre == "double" else (1,)
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, (x, y), bouton))
        time.sleep(0.04)
        for n in nombres:
            for t in suite:
                ev = Q.CGEventCreateMouseEvent(None, t, (x, y), bouton)
                Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventClickState, n)
                Q.CGEventPost(Q.kCGHIDEventTap, ev)
                time.sleep(0.03)
        time.sleep(0.2)
        return "clic envoyé"

    def clic_special(self, e, genre):
        centre = self._montre(e)
        return self.clic_point(*centre, genre) if centre else "clic impossible"

    @staticmethod
    def ecran():
        """(x, y, largeur, hauteur) de l'écran principal, origine en haut à gauche."""
        b = Q.CGDisplayBounds(Q.CGMainDisplayID())
        return b.origin.x, b.origin.y, b.size.width, b.size.height

    # ------------------------------------------------------------ se connecter
    def _champs_connexion(self):
        """(champ identifiant ou None, champ mot de passe ou None)"""
        els = self.regarder()["elements"]
        i = next((i for i, e in enumerate(els) if e.get("secret") and e["visible"]), None)
        i = i if i is not None else next((i for i, e in enumerate(els) if e.get("secret")), None)
        motif = r"identifiant|e mail|email|adresse mail|courriel|utilisateur|user|login|numero de securite|telephone"
        page = [e for e in els if e["genre"] in GENRES_CHAMP and not e.get("secret") and str(attr(e["ref"], "AXIdentifier") or "") != "WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD"]
        if i is None:
            return next((e for e in page if re.search(motif, norm(e["nom"]))), None), None
        avant = [e for e in page if e["id"] < els[i]["id"]]
        return next((e for e in reversed(avant) if re.search(motif, norm(e["nom"]))), avant[-1] if avant else None), els[i]

    @staticmethod
    def _rempli(e):
        """Vrai si le champ contient quelque chose. Ce qu'il contient n'est ni gardé ni regardé."""
        return e is not None and bool(attr(e["ref"], "AXValue") or attr(e["ref"], "AXNumberOfCharacters"))

    def _bouton_connexion(self, ouvre=False):
        motif = r"(se connecter|connexion|me connecter|je me connecte|s identifier|m identifier|connectez vous|log ?in|sign in|mon compte|mon espace)" if ouvre else \
                r"(se connecter|connexion|me connecter|je me connecte|s identifier|m identifier|connectez vous|valider|continuer|suivant|log ?in|sign in|next|continue)"
        c = [e for e in self.regarder()["elements"] if e["genre"] in ("bouton", "lien") and re.fullmatch(motif + r"( .{0,14})?", norm(e["nom"])) and not re.search(r"google|apple|facebook|microsoft|franceconnect", norm(e["nom"]))]
        return next((e for e in c if e["genre"] == "bouton" and e["visible"]), c[0] if c else None)

    def _remplissage_safari(self, champs):
        """Demande à Safari de remplir avec l'app Mots de passe : la première proposition est choisie. macOS peut demander Touch ID."""
        for e in champs:
            if e is None:
                continue
            centre = self._montre(e)
            if not centre:
                continue
            self._souris(*centre)
            if not self._attend(self._proposition, 1.2, 0.1):
                continue
            self._frappe(TOUCHES["bas"], ())
            self.touche("entree")
            return True
        return False

    def _proposition(self):
        """La petite liste de Safari « identifiant, mot de passe pour ce site » est-elle affichée ?"""
        ax = AS.AXUIElementCreateApplication(self.appli().processIdentifier())
        for f in list(attr(ax, "AXWindows") or []) + list(attr(ax, "AXChildren") or []):
            if attr(f, "AXSubrole") == "AXStandardWindow" or attr(f, "AXRole") == "AXMenuBar":
                continue
            pile, vus = [f], 0
            while pile and vus < 60:
                el = pile.pop()
                vus += 1
                if re.search(r"mot de passe|password|cle d acces|passkey", norm(" ".join(str(attr(el, a) or "") for a in ("AXTitle", "AXDescription", "AXValue")))):
                    return True
                pile += list(attr(el, "AXChildren") or [])
        return False

    def identifier(self, demander_secret=None, valide=True):
        """Connecte toute seule : app Mots de passe par Safari, sinon les identifiants gardés dans le trousseau. Rien n'est lu à voix haute ni montré à l'IA."""
        import trousseau
        demander_secret = demander_secret or getattr(self, "demande_secret", None)
        ident, secret = self._champs_connexion()
        if ident is None and secret is None:
            b = self._bouton_connexion(ouvre=True)
            if b is None:
                return "Je ne vois pas de quoi se connecter sur cette page."
            self.cliquer(b)
            self.stabilise()
            self._attend(lambda: any(self._champs_connexion()), 4, 0.4)
            ident, secret = self._champs_connexion()
            if ident is None and secret is None:
                return "Je ne trouve pas les champs pour se connecter."
        page = urlparse(self._page()[0])
        hote = (page.hostname or "") + (f":{page.port}" if page.port else "")
        if page.scheme != "https" and page.hostname not in ("localhost", "127.0.0.1"):
            return "Cette page n'est pas protégée, alors je n'y mets pas de mot de passe."
        trouve_ = trousseau.cherche(hote)
        if not trouve_ and self._remplissage_safari((secret, ident)):
            if self._attend(lambda: self._rempli(secret or ident), 25, 0.3):
                return self._valide_connexion() if valide else "C'est rempli."
            return "Safari propose tes identifiants. Pose ton doigt sur Touch ID, puis redis « connecte-moi »."
        if not trouve_ and demander_secret:
            saisi = demander_secret(trousseau.domaine(hote))
            if not saisi:
                return "D'accord, on laisse la connexion."
            if not trousseau.garde(hote, *saisi):
                return "Le trousseau de macOS a refusé d'enregistrer. Je n'ai rien gardé."
            trouve_ = saisi
        if not trouve_:
            return "Je n'ai pas d'identifiant enregistré pour ce site."
        if ident is not None and not self._remplit(ident, trouve_[0]):
            return "Je n'ai pas réussi à remplir l'identifiant."
        if secret is None:  # connexion en deux pages : l'identifiant d'abord
            b = self._bouton_connexion()
            self.cliquer(b) if b else self.touche("entree")
            self._attend(lambda: self._champs_connexion()[1] is not None, 8, 0.4)
            secret = self._champs_connexion()[1]
            maintenant = urlparse(self._page()[0])
            if secret is None or not trousseau.convient(trousseau.domaine(hote), (maintenant.hostname or "") + (f":{maintenant.port}" if maintenant.port else "")):
                return "L'identifiant est rempli, mais je ne vois pas où mettre le mot de passe."
        ici = urlparse(self._page()[0])  # la page a pu changer depuis le début : on revérifie juste avant d'écrire
        if ici.scheme != "https" and ici.hostname not in ("localhost", "127.0.0.1") or not trousseau.convient(trousseau.domaine(hote), (ici.hostname or "") + (f":{ici.port}" if ici.port else "")):
            return "La page a changé et n'est pas protégée, alors je n'y mets pas de mot de passe."
        if not self._remplit(secret, trouve_[1]):
            return "Je n'ai pas réussi à remplir le mot de passe."
        return self._valide_connexion() if valide else "C'est rempli."

    def _remplit(self, e, texte):
        """Écrit dans ce champ précis et vérifie seulement la longueur."""
        if not self._focus(e):
            return False
        if self._rempli(e):
            self.raccourci("a")
        self._saisir(texte)
        return self._attend(lambda: self._rempli(e), 0.8)

    def _valide_connexion(self):
        b, avant = self._bouton_connexion(), self._page()[0]
        self.cliquer(b) if b else self.touche("entree")
        self._attend(lambda: self._page()[0] != avant or self._champs_connexion()[1] is None, 8, 0.4)
        self._attend(self._ferme_bulle, 1.2, 0.2)
        self.stabilise()
        return "Tu es connectée." if self._champs_connexion()[1] is None else "J'ai rempli et validé, mais la page demande encore quelque chose. Regarde l'écran."

    def cliquer(self, e):
        """Clique. Si la page ouvre un onglet de plus, il compte parmi les siens."""
        avant = self.onglets() if e["genre"] == "lien" and getattr(self, "_depart", None) and self._navigateur_devant() else None
        r = self._clique(e)
        if avant:
            self._siens = [*getattr(self, "_siens", []), *(o for o in self.onglets() if o not in avant)][-12:]
        return r

    def _clique(self, e):
        self._clic = time.time()
        centre = self._montre(e)
        if e["genre"] in GENRES_CHAMP - {"liste"}:
            if centre:
                self.pointe(*centre)
            return "curseur placé" if self._focus(e) else "je n'ai pas réussi à placer le curseur"
        err, actions = AS.AXUIElementCopyActionNames(e["ref"], None)
        actions = list(actions or []) if err == 0 else []
        for a in ("AXPress", "AXShowMenu") if e["genre"] in ("menu", "liste") else ("AXPress",):  # sur un lien, AXShowMenu ouvrirait le menu du clic droit, qui bloque tout
            if a not in actions:
                continue
            resultat = AS.AXUIElementPerformAction(e["ref"], a)
            # Une case peut déjà avoir basculé malgré kAXErrorFailure.
            # Ne jamais doubler cet appui par un clic aux coordonnées.
            if resultat == -25200:
                return "Je ne peux pas confirmer le clic. Je ne le répète pas."
            if resultat in (0, -25204):
                time.sleep(0.25)
                return "clic envoyé"
        if centre:
            self._souris(*centre)
            time.sleep(0.25)
            return "clic envoyé"
        return "clic impossible"

    def _coche(self, e):
        v = attr(e["ref"], "AXValue")
        return bool(v) if isinstance(v, (int, float, bool)) else None

    def cocher(self, e, etat):
        if e["genre"] not in ("case", "option"):
            return self.cliquer(e)
        if self._coche(e) == etat:
            return "déjà " + ("coché" if etat else "décoché")
        self.cliquer(e)
        self._attend(lambda: self._coche(e) == etat, 0.8)
        apres = self._coche(e)
        if apres is None:
            return "clic envoyé, résultat non vérifié"
        return ("coché" if etat else "décoché") if apres == etat else "la case n'a pas changé"

    def _focus(self, e):
        def dedans():
            f = attr(AS.AXUIElementCreateApplication(self.appli().processIdentifier()), "AXFocusedUIElement")
            return f is not None and f == e["ref"]
        AS.AXUIElementSetAttributeValue(e["ref"], "AXFocused", True)
        time.sleep(0.15)
        if dedans():
            return True
        centre = self._montre(e)
        if centre:
            self._souris(*centre)
            time.sleep(0.2)
        return dedans()

    def saisir(self, texte):
        self._saisir(texte)

    def _saisir(self, texte, controle=None):
        """Frappe directe : rien ne passe par le presse-papiers (qui se synchronise avec l'iPhone)."""
        texte = re.sub(r"\r\n?|[\u2028\u2029\x03\x0b\x0c\x85]", "\n", texte)
        pid = self.appli().processIdentifier()  # chaque lettre est adressée à cette application, même si une autre passe devant
        for ligne_n, ligne in enumerate(texte.split("\n")):
            if ligne_n and controle and not controle():
                return
            if ligne_n and saut_interdit(pid):
                ligne = " " + ligne  # ici, aller à la ligne enverrait le message
            elif ligne_n:
                self.touche("entree", ())
            for i in range(0, len(ligne), 12):
                if controle and not controle():
                    return
                bout = ligne[i:i + 12]
                for bas in (True, False):
                    ev = Q.CGEventCreateKeyboardEvent(None, 0, bas)
                    Q.CGEventSetFlags(ev, 0)
                    Q.CGEventKeyboardSetUnicodeString(ev, len(bout.encode("utf-16-le")) // 2, bout)
                    Q.CGEventPostToPid(pid, ev)
                time.sleep(0.012)
        time.sleep(0.12)

    def _saisir_lent(self, texte):
        """Lettre par lettre, avec la vraie touche quand elle existe : les éditeurs dessinés par un site (Google Docs) perdent les lettres envoyées par paquets."""
        pid = self.appli().processIdentifier()
        for c in texte:
            if c == "\n":
                self._saisir("\n")
                continue
            code, maj = self.codes.get(c, (0, False))
            for bas in (True, False):
                ev = Q.CGEventCreateKeyboardEvent(None, code, bas)
                Q.CGEventSetFlags(ev, Q.kCGEventFlagMaskShift if maj else 0)
                Q.CGEventKeyboardSetUnicodeString(ev, len(c.encode("utf-16-le")) // 2, c)
                Q.CGEventPostToPid(pid, ev)
                time.sleep(0.003)
            time.sleep(0.004)
        time.sleep(0.2)

    def champ_discussion(self):
        """Un seul éditeur visible, jamais le champ de recherche ni une zone secrète."""
        from verrou import CHATS
        app, ax = self._racine()
        if not re.search(CHATS, str(app.bundleIdentifier()).lower()) and not self._navigateur():
            return None
        fen = self._fenetre()
        cadre = self._cadre(fen) if fen is not None else None
        if not cadre:
            return None
        x, y, l, h = cadre
        def admissible(e):
            if e is None or attr(e, "AXRole") != "AXTextArea" or attr(e, "AXEnabled") == 0:
                return False
            if attr(e, "AXSubrole") in ("AXSearchField", "AXSecureTextField") or not self._modifiable(e):
                return False
            c = self._cadre(e)
            return c and c[2] > 40 and c[3] > 10 and x <= c[0]+c[2]/2 < x+l and y <= c[1]+c[3]/2 < y+h

        actif = attr(ax, "AXFocusedUIElement")
        if admissible(actif):
            return actif
        pile, choix, fin = [fen], [], time.monotonic() + 1.5
        while pile and time.monotonic() < fin:
            e = pile.pop()
            if admissible(e):
                choix.append(e)
                if len(choix) > 1:
                    return None
            else:
                pile.extend(attr(e, "AXChildren") or [])
        if pile or not choix or fen != self._fenetre():
            return None
        ref = choix[0]
        self.indique_element(ref)
        AS.AXUIElementSetAttributeValue(ref, "AXFocused", True)
        if self._attend(lambda: attr(ax, "AXFocusedUIElement") == ref, 0.35):
            return ref
        return None

    def ecrire_chat(self, texte, attendu_champ=None):
        """La frappe vise seulement l’éditeur validé et ne produit jamais de touche Entrée."""
        app = self.appli()
        pid = app.processIdentifier()
        fen = self._fenetre()
        f = self.champ_discussion()
        if f is None:
            return "Je ne trouve pas de zone de discussion unique dans cette fenêtre."
        ax = AS.AXUIElementCreateApplication(pid)
        def ici():
            devant = app_devant()
            return (devant is not None and devant.processIdentifier() == pid and self._fenetre() == fen
                    and attr(ax, "AXFocusedUIElement") == f)
        avant = attr(f, "AXValue")
        if attendu_champ and attendu_champ != (f, avant, attr(fen, "AXTitle") or ""):
            return "La discussion a changé. Je n’ai rien écrit."
        if not isinstance(avant, str) or not ici() or attr(f, "AXSelectedText"):
            return "Je ne peux pas écrire ici sans risquer de remplacer du texte."
        if avant.strip():
            texte = entre(avant, self._curseur(f, avant), texte, False)
        attendu = norm(texte)
        def insere():
            lu = attr(f, "AXValue")
            return isinstance(lu, str) and lu != avant and (attendu in norm(lu) if attendu else texte in lu)
        if not ici():
            return "La discussion a changé. Je n’ai rien écrit."
        # Electron peut accepter AXSelectedText sans mettre à jour le brouillon.
        # Une seule méthode par insertion, même si la relecture échoue.
        if app.bundleIdentifier() == "com.openai.codex" or self._navigateur():
            self._saisir(" ".join(texte.splitlines()), ici)
        else:
            AS.AXUIElementSetAttributeValue(f, "AXSelectedText", texte)
        if self._attend(insere, 0.7) and ici():
            return "Noté."
        return "Je ne peux pas vérifier l’insertion. Je ne la répète pas."

    def _zone_ecriture(self):
        """Là où elle écrit : le curseur s'il est dans un texte, sinon le plus grand champ de texte de la fenêtre. None s'il n'y en a pas."""
        app = self.appli()
        f = attr(AS.AXUIElementCreateApplication(app.processIdentifier()), "AXFocusedUIElement")
        role = attr(f, "AXRole") if f is not None else None
        if role in ("AXTextField", "AXTextArea", "AXComboBox", "AXSearchField", "AXLayoutArea") or role == "AXWebArea" and self._modifiable(f):
            barre = role in ("AXTextField", "AXComboBox", "AXSearchField") and self._navigateur() and not self._dans_page(f)
            if not barre:  # la barre d'adresse n'est pas un endroit où rédiger
                return f
        pile, vus, zones, fin = [self._zone_web() if self._navigateur() else self._fenetre()], 0, [], time.time() + 1.2
        while pile and vus < 2500 and time.time() < fin:
            e = pile.pop()
            vus += 1
            if e is None:
                continue
            if attr(e, "AXRole") == "AXTextArea" and attr(e, "AXEnabled") is not False and self._modifiable(e):
                t = _point(attr(e, "AXSize"), 2) or (0, 0)
                zones.append((t[0] * t[1], len(zones), e))
                continue
            pile.extend(reversed(list(attr(e, "AXChildren") or [])))
        if not zones:
            return None
        e = max(zones)[2]
        self.indique_element(e)
        AS.AXUIElementSetAttributeValue(e, "AXFocused", True)
        ax = AS.AXUIElementCreateApplication(app.processIdentifier())
        return e if self._attend(lambda: attr(ax, "AXFocusedUIElement") == e, 0.4) else None

    @staticmethod
    def _dans_page(e):
        for _ in range(40):
            if e is None:
                return False
            if attr(e, "AXRole") == "AXWebArea":
                return True
            e = attr(e, "AXParent")
        return False

    def ecrire(self, e, texte):
        if e.get("secret"):
            return "échec : c'est un mot de passe, utilise l'action identifier"
        if e["genre"] == "liste":
            return self.choisir(e, texte)
        if e["genre"] == "date":
            return self._date(e, texte)
        if not self._focus(e):
            return "je n'ai pas réussi à placer le curseur, rien n'est écrit"
        if e["genre"] == "zone de texte":
            if attr(e["ref"], "AXValue"):
                self.touche("bas", ("cmd",))
                texte = " " + texte
        else:
            texte = texte.replace("\n", " ")
            if attr(e["ref"], "AXValue"):
                self.raccourci("a")
        self._saisir(texte)
        self._attend(lambda: norm(texte) in norm(attr(e["ref"], "AXValue")), 0.8)
        lu = attr(e["ref"], "AXValue")
        if isinstance(lu, str) and norm(texte) in norm(lu):
            return "écrit et vérifié"
        return "écrit, mais je n'ai pas pu vérifier"

    def _date(self, e, texte):
        """Champ date d'un site : on tape jour, mois, année dans l'ordre."""
        d = re.fullmatch(r"\s*(\d{1,2})[/. -](\d{1,2})[/. -](\d{4})\s*", texte)
        p = _point(attr(e["ref"], "AXPosition"), 1)
        if not d or not p:
            return "échec : il faut une date comme 22/12/2026"
        t = _point(attr(e["ref"], "AXSize"), 2)
        AS.AXUIElementPerformAction(e["ref"], "AXScrollToVisible")
        p = _point(attr(e["ref"], "AXPosition"), 1) or p
        self._souris(p[0] + 14, p[1] + t[1] / 2)
        for c in f"{int(d[1]):02d}{int(d[2]):02d}{d[3]}":  # chiffre par chiffre : un champ date ne lit que le premier d'un groupe
            self._saisir(c)
        voulu = [int(x) for x in d.groups()]
        cases = self._cases_date(e["ref"])
        if len(cases) == 3:  # jour, mois, année se relisent un par un : c'est la seule vérification sûre
            if [n for _, n in cases] != voulu:
                for (ref, _), v, l in zip(cases, voulu, (2, 2, 4)):
                    AS.AXUIElementSetAttributeValue(ref, "AXFocused", True)
                    time.sleep(0.1)
                    for c in f"{v:0{l}d}":
                        self._saisir(c)
            return "écrit et vérifié" if [n for _, n in self._cases_date(e["ref"])] == voulu else "échec : la date affichée n'est pas la bonne"
        lu = norm(str(attr(e["ref"], "AXValue") or ""))
        return "écrit et vérifié" if re.search(rf"\b0?{voulu[0]} 0?{voulu[1]} {voulu[2]}\b", lu) else "date tapée, mais je n'ai pas pu vérifier. Regarde l'écran."

    @staticmethod
    def _cases_date(ref):
        """[(case, valeur)] dans l'ordre jour, mois, année."""
        pile, r = [ref], {}
        while pile and len(r) < 3:
            el = pile.pop(0)
            nom = norm(attr(el, "AXDescription"))
            if attr(el, "AXRole") == "AXIncrementor" and nom in ("jour", "mois", "annee", "day", "month", "year"):
                try:
                    r[{"jour": 0, "day": 0, "mois": 1, "month": 1}.get(nom, 2)] = (el, int(float(attr(el, "AXValue") or 0)))
                except (TypeError, ValueError):
                    r[{"jour": 0, "day": 0, "mois": 1, "month": 1}.get(nom, 2)] = (el, 0)
            pile += list(attr(el, "AXChildren") or [])
        return [r[k] for k in sorted(r)]

    def choisir(self, e, option):
        self.cliquer(e)
        time.sleep(0.3)
        pile, items = [e["ref"]], []
        ns_app = self.appli()
        echap_ok = self._cible_si_devant(ns_app)  # Échap ci-dessous ne part que si cette app est toujours devant
        if not echap_ok:
            self.cible = None
        app = AS.AXUIElementCreateApplication(ns_app.processIdentifier())
        f = attr(app, "AXFocusedUIElement")
        if f is not None:
            pile.append(f)
        while pile and len(items) < 300:
            el = pile.pop()
            if attr(el, "AXRole") in ("AXMenuItem", "AXStaticText", "AXMenuItemRadio"):
                items.append({"id": len(items), "genre": "menu", "nom": _texte(attr(el, "AXTitle")) or _texte(attr(el, "AXValue")), "ref": el})
            pile.extend(list(attr(el, "AXChildren") or []))
        c = trouve(items, option, seuil=0.75)
        if not c:  # listes dessinées par le site : les choix apparaissent ailleurs dans la page
            c = trouve([x for x in self.regarder()["elements"] if x["genre"] in ("menu", "option", "lien", "bouton") and x["visible"]], option, seuil=0.85)
        if len(c) != 1:
            if echap_ok:  # _frappe revérifie le premier plan avant de poster au pid de la cible
                self.touche("echap", ())
            return "je n'ai pas trouvé ce choix dans la liste"
        AS.AXUIElementPerformAction(c[0]["ref"], "AXPress")
        time.sleep(0.4)
        lu = attr(e["ref"], "AXValue")
        return "choisi et vérifié" if isinstance(lu, str) and norm(option) in norm(lu) else "choisi, mais je n'ai pas pu vérifier"

    def dicter(self, texte, ou=""):
        """Écrit à l'endroit du curseur, ou au début, ou à la fin (`ou`) de ce qu'elle a devant elle."""
        app = self.appli()
        if app.bundleIdentifier() in INTERDITES:
            return "Je n'écris pas dans cette application."
        if app.bundleIdentifier() == "com.openai.codex" and not ou:
            return self.ecrire_chat(texte)
        f = self._zone_ecriture()
        if f is None and app.bundleIdentifier() in ("com.apple.TextEdit", "com.apple.Notes", "com.apple.iWork.Pages"):  # l'application est là, sans document ouvert : on lui en ouvre un
            self.commande("nouveau")
            self._attend(lambda: self._zone_ecriture() is not None, 3, 0.2)
            f = self._zone_ecriture()
        role = attr(f, "AXRole") if f is not None else None
        if f is None:
            return "Je ne vois pas où écrire. Dis-moi dans quel champ, par exemple : clique sur Observations."
        if attr(f, "AXSubrole") == "AXSecureTextField":
            return "C'est un mot de passe : dis plutôt « connecte-moi », je le remplis toute seule."
        if role in ("AXTextField", "AXComboBox", "AXSearchField"):
            texte = texte.replace("\n", " ")
        avant = attr(f, "AXValue")
        t = _point(attr(f, "AXSize"), 2)
        if self._navigateur() and (role in ("AXWebArea", "AXLayoutArea") or t is not None and t[0] * t[1] < 4000 and role == "AXTextArea"):
            avant = None  # un champ minuscule caché derrière un document dessiné : ce qu'il contient n'est pas le document
        if ou:
            if not self._selectionne(f, 0 if ou == "debut" else utf16(avant if isinstance(avant, str) else ""), 0) or not isinstance(avant, str) or self._navigateur():
                self.touche("haut" if ou == "debut" else "bas", ("cmd",))
                time.sleep(0.15)
            if ou == "debut":
                texte += "\n" if role == "AXTextArea" and (not isinstance(avant, str) or avant.strip()) else ""
            elif avant is None or isinstance(avant, str) and avant.strip() and not avant[-1:].isspace():
                texte = ("\n" if avant is None and re.search(r"[.!?]$", texte) else " ") + texte
        elif isinstance(avant, str) and avant:
            texte = entre(avant, self._curseur(f, avant), texte, role == "AXTextArea")
        # Applications du Mac : le texte entier est posé d'un coup dans ce champ précis. Les sites ont besoin de vraies frappes.
        web = self._navigateur() or not isinstance(avant, str)
        if web or AS.AXUIElementSetAttributeValue(f, "AXSelectedText", texte) != 0 or not self._attend(lambda: norm(texte) in norm(attr(f, "AXValue")), 0.6):
            if not web and attr(f, "AXValue") != avant:
                return "J'ai écrit, mais je n'ai pas pu vérifier. Regarde l'écran."
            (self._saisir_lent if web else self._saisir)(texte)  # un site ne prend parfois qu'une lettre par frappe (Google Docs)
        self._attend(lambda: norm(texte) in norm(attr(f, "AXValue")), 0.8)
        apres = attr(f, "AXValue")
        if isinstance(apres, str) and norm(texte) in norm(apres):
            return "Noté."
        yeux = self.voit(0)  # la page ne dit pas ce qu'elle contient : on regarde
        if yeux is not None:
            if yeux.contient(texte):
                return "Noté."
            time.sleep(0.5)
            yeux = self.voit(0)
            if yeux is not None and yeux.contient(texte):
                return "Noté."
            return "J'ai essayé d'écrire, mais je ne vois pas ce texte à l'écran : quelque chose le cache peut-être. Sinon, clique à l'endroit voulu."
        return "J'ai écrit, mais je n'ai pas pu vérifier. Regarde l'écran."

    @staticmethod
    def _curseur(f, texte):
        """(début, fin) de la sélection, comptés en caractères. La fin du texte si le champ ne le dit pas."""
        try:
            ok, p = AS.AXValueGetValue(attr(f, "AXSelectedTextRange"), 4, None)
            i, n = (p.location, p.length) if hasattr(p, "location") else p
            if ok:
                b = texte.encode("utf-16-le")
                return len(b[:2 * i].decode("utf-16-le", "ignore")), len(b[:2 * (i + n)].decode("utf-16-le", "ignore"))
        except Exception:
            pass
        return len(texte), len(texte)

    def touche(self, nom, modifs=()):
        return "touche envoyée" if self._frappe(TOUCHES[nom], modifs) is not False else "touche non envoyée : l'application visée n'est pas devant"

    def raccourci(self, lettre, modifs=("cmd",)):
        if lettre.isupper():
            lettre, modifs = lettre.lower(), (*modifs, "maj")
        if lettre not in self.codes:
            return "raccourci indisponible sur ce clavier"
        code, maj = self.codes[lettre]
        self._frappe(code, (*modifs, "maj") if maj and "maj" not in modifs else modifs)
        return "fait"

    def _frappe(self, code, modifs):
        if code == TOUCHES["echap"]:
            # Échap : adressé au seul pid de la cible via CGEventPostToPid, jamais au tap HID
            # global — une autre app devant (Claude Code…) l'attraperait et quitterait sa
            # session. Sans appli(), et seulement si la cible est vivante et au premier plan.
            # PostToPid indisponible ou en échec : refus, aucun repli global.
            cible = getattr(self, "cible", None)
            if cible is None:
                try:
                    if not self._cible_si_devant(app_devant()):
                        return False
                except Exception:
                    return False
                cible = getattr(self, "cible", None)
                if cible is None:
                    return False
            try:
                pid = cible.processIdentifier()
                devant = app_devant()
                if pid is None or pid == os.getpid() or cible.isTerminated() or devant is None or devant.processIdentifier() != pid:
                    return False
            except Exception:
                return False
            drapeaux = 0
            for m in modifs:
                drapeaux |= MODIFS[m]
            try:
                poster = Q.CGEventPostToPid
                for bas in (True, False):  # frappe puis relâche, code 53 réel : pas de chaîne Unicode
                    ev = Q.CGEventCreateKeyboardEvent(None, code, bas)
                    Q.CGEventSetFlags(ev, drapeaux)
                    poster(pid, ev)
                    time.sleep(0.015)
            except Exception:
                return False
            time.sleep(0.08)
            return True
        self.appli()  # remet la bonne application devant si besoin
        drapeaux = 0
        for m in modifs:
            drapeaux |= MODIFS[m]
        for bas in (True, False):
            ev = Q.CGEventCreateKeyboardEvent(None, code, bas)
            Q.CGEventSetFlags(ev, drapeaux)
            Q.CGEventPost(Q.kCGHIDEventTap, ev)
            time.sleep(0.015)
        time.sleep(0.08)
        return True

    def _position_page(self):
        """Le curseur de la barre de défilement, sinon la hauteur d’un repère dans la page."""
        zone = self._zone_web()
        el = zone
        for _ in range(5):
            if el is None:
                break
            barre = attr(el, "AXVerticalScrollBar")
            if barre is not None:
                valeur = attr(barre, "AXValue")
                if isinstance(valeur, (int, float)):
                    return ("barre", float(valeur))
            el = attr(el, "AXParent")
        if zone is not None:
            positions = [_point(attr(e, "AXPosition"), 1) for e in list(attr(zone, "AXChildren") or [])[:12]]
            return ("repères", tuple(round(p[1]) for p in positions if p))
        return None

    def parcourt(self, veille, maximum=18):
        """Suit le déplacement réel. Deux vues immobiles ou une autre page arrêtent la lecture."""
        adresse = self._page()[0]
        fenetre = self._fenetre()

        def meme_page():
            return self._navigateur_devant() and self._fenetre() == fenetre and self._page()[0] == adresse

        if not adresse or not meme_page():
            return "Je ne trouve pas la page à lire."
        lignes = self.lire()
        precedent, immobile = None, 0
        for tour in range(maximum + 1):
            veille()
            if not meme_page():
                return "La page a changé, j’ai arrêté la lecture."
            position = self._position_page()
            vue = self.voit(0)
            visibles = vue.lignes() if vue else self._regarde()["textes"]
            etat = (position, visibles)
            immobile = immobile + 1 if etat == precedent else 0
            precedent = etat
            if immobile >= 2 or position == ("barre", 1.0) or tour == maximum:
                break
            if not meme_page():
                return "La page a changé, j’ai arrêté la lecture."
            self.defiler("bas", 0.80)
        if not meme_page():
            return "La page a changé, j’ai arrêté la lecture."
        # Relire les blocs chargés en chemin sans recopier la barre du navigateur.
        suite = self.lire()
        deja = set(lignes)
        lignes.extend(l for l in suite if l not in deja)
        if tour == maximum:
            lignes.append("La page est longue. Je me suis arrêtée ici.")
        return "\n".join(lignes) or "Je n’ai pas trouvé de texte lisible."

    def defiler(self, sens, pages=1):
        _, ax = self._racine()
        fen = attr(ax, "AXFocusedWindow") or attr(ax, "AXMainWindow")
        p, t = (_point(attr(fen, "AXPosition"), 1), _point(attr(fen, "AXSize"), 2)) if fen is not None else (None, None)
        if not p or not t:
            return "pas de fenêtre à faire défiler"
        centre = (p[0] + t[0] / 2, p[1] + t[1] * 0.6)
        Q.CGWarpMouseCursorPosition(centre)
        time.sleep(0.05)
        reste, signe = int(t[1] * 0.75 * pages), 1 if sens == "haut" else -1
        while reste > 0:
            pas = min(reste, 120 if pages < 5 else 900)
            ev = Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitPixel, 1, signe * pas)
            Q.CGEventSetLocation(ev, centre)
            Q.CGEventPost(Q.kCGHIDEventTap, ev)
            reste -= pas
            time.sleep(0.015)
        time.sleep(0.3)
        return "page défilée"

    def defile_doucement(self, veille, secondes=90, allure=None):
        """Fait défiler au rythme de la lecture. `allure` : {"x": vitesse, négative pour remonter, 0 en attente ; "fin": arrêt}, changée pendant que la page bouge."""
        allure = allure if allure is not None else {"x": 1.0, "fin": False}
        f = self._fenetre()
        p, t = (_point(attr(f, "AXPosition"), 1), _point(attr(f, "AXSize"), 2)) if f is not None else (None, None)
        if not p or not t:
            return "pas de fenêtre à faire défiler"
        centre, fin, tours = (p[0] + t[0] / 2, p[1] + t[1] * 0.6), time.time() + secondes, 0
        Q.CGWarpMouseCursorPosition(centre)
        app = self.appli()
        fraction = 0.0
        while time.time() < fin and not allure["fin"]:
            if tours % 8 == 0 and (not self._cible_si_devant(app) or self._fenetre() != f):
                break
            if not allure["x"]:
                tours += 1
                time.sleep(0.02)
                veille()
                continue
            # Environ une ligne par seconde, avec un reste pour les très faibles vitesses.
            fraction -= .72 * allure["x"]
            pas = int(fraction)
            fraction -= pas
            if pas:
                ev = Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitPixel, 1, pas)
                Q.CGEventSetLocation(ev, centre)
                Q.CGEventPost(Q.kCGHIDEventTap, ev)
            time.sleep(0.03)
            tours += 1
            if tours % 8 == 0:
                veille()
        return ""

    def retour(self):
        if self.appli().bundleIdentifier() == "com.apple.Safari":
            # ⌘← déplace le curseur quand un champ vient d’être rempli.
            barre = attr(self._racine()[1], "AXMenuBar")
            for item in attr(barre, "AXChildren") or []:
                if norm(attr(item, "AXTitle")) not in ("historique", "history"):
                    continue
                for menu in attr(item, "AXChildren") or []:
                    for action in (attr(menu, "AXChildren") or [])[:6]:
                        if norm(attr(action, "AXTitle")) in ("precedent", "page precedente", "retour", "back"):
                            if not attr(action, "AXEnabled"):
                                return "échec : aucune page précédente."
                            AS.AXUIElementPerformAction(action, "AXPress")
                            return "fait"
        c = trouve(self.regarder()["elements"], "Retour", {"bouton", "menu"}, 0.95) or \
            trouve(self.regarder()["elements"], "Précédent", {"bouton", "menu"}, 0.95) or \
            trouve(self.regarder()["elements"], "Back", {"bouton", "menu"}, 0.95)
        return self.cliquer(c[0]) if c else self.touche("gauche", ("cmd",))

    # ------------------------------------------------------------ applis et sites
    def _spotlight(self, requete, dossier=None, attribut=None):
        """Interroge l'index de Spotlight, sans ouvrir sa fenêtre."""
        cmd = ["/usr/bin/mdfind"] + (["-onlyin", dossier] if dossier else []) + (["-attr", attribut] if attribut else []) + [requete]
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=8).stdout.splitlines()
        except subprocess.TimeoutExpired:
            return []

    def noms_applis(self):
        """Noms des apps installées, gardés en mémoire cinq minutes."""
        return self._applis()[1]

    def _applis(self, neuf=False):
        quand, liste, noms = getattr(self, "_noms", (0, [], []))
        if neuf or time.time() - quand > 300:
            liste = self.applis()
            noms = sorted({n for n, _ in liste} | {k.capitalize() for k in NOMS_FR})
            self._noms = (time.time(), liste, noms)
        return liste, noms

    def applis(self):
        """Toutes les apps, avec leur nom affiché en français (Calendrier, Aperçu, Réglages Système)."""
        liste = []
        for l in self._spotlight("kMDItemContentTypeTree == 'com.apple.application-bundle'", attribut="kMDItemDisplayName"):
            chemin, _, nom = l.partition(" kMDItemDisplayName = ")
            chemin, nom = chemin.strip(), nom.strip()
            if not chemin.startswith(("/Applications/", "/System/", os.path.expanduser("~/Applications/"))):  # jamais une application restée dans les téléchargements
                continue
            if not chemin.endswith(".app") or ".app/" in chemin or "/Library/" in chemin.replace("/System/Library/CoreServices/Finder", ""):
                continue
            base = os.path.basename(chemin)[:-4]
            for n in {base, nom[:-4] if nom.endswith(".app") else nom} - {"", "(null)"}:
                liste.append((n, chemin))
        for d in ("/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
                  os.path.expanduser("~/Applications")):  # si Spotlight est désactivé
            if os.path.isdir(d):
                liste += [(f[:-4], os.path.join(d, f)) for f in os.listdir(d) if f.endswith(".app")]
        return liste

    def _preferee(self, choix):
        """Entre plusieurs applications possibles : celle qui est ouverte, puis la dernière utilisée."""
        ouvertes = {os.path.basename(str(a.bundleURL().path())) for a in NSWorkspace.sharedWorkspace().runningApplications() if a.bundleURL() is not None and a.activationPolicy() == 0}

        def rang(e):
            dates = subprocess.run(["/usr/bin/mdls", "-raw", "-name", "kMDItemLastUsedDate", e[1]], capture_output=True, text=True).stdout.strip()
            return os.path.basename(e[1]) in ouvertes, dates if dates[:1].isdigit() else ""
        return max(choix, key=rang)

    def ouvrir(self, nom):
        """N'importe quelle application installée : nom exact, partie du nom, famille (« mon terminal »), ou nom mal entendu."""
        for neuf in (False, True):
            liste = self._applis(neuf)[0]
            noms = [n for n, _ in liste]
            c = quelles_applis(NOMS_FR.get(norm(nom), nom), noms) or quelles_applis(nom, noms)
            if c:
                break
        else:
            return ""
        chemins = {}
        for n, p in liste:
            if n in c:
                chemins.setdefault(p, n)
        premiers = [(n, p) for p, n in chemins.items() if n == c[0]]
        from coeur import FAMILLES, nom_appli
        n, chemin = self._preferee([(n, p) for p, n in chemins.items()]) if nom_appli(nom) in FAMILLES and len(chemins) > 1 else \
            min(premiers, key=lambda e: not e[1].startswith(("/Applications", "/System/Applications")))
        ok = subprocess.run(["/usr/bin/open", chemin], capture_output=True).returncode == 0
        ws, base = NSWorkspace.sharedWorkspace(), norm(os.path.basename(chemin))
        devant = lambda: norm(os.path.basename(str(getattr(app_devant().bundleURL(), "path", lambda: "")()))) == base
        self._attend(devant, 4.0)
        self._attend(lambda: attr(AS.AXUIElementCreateApplication(app_devant().processIdentifier()), "AXFocusedWindow") is not None, 0.8)
        self.cible = None
        if devant():
            self._vise()
        joli = next((x for x, p in reversed(liste) if p == chemin and norm(x) == norm(nom)), n)  # « Calendrier », pas « Calendar »
        return f"{joli} est ouvert" if ok else ""

    # ------------------------------------------------------------ fichiers et tableaux
    def fichiers(self, nom, extensions=None, contenu=False):
        """Fichiers dont le nom contient les mots dits, les plus récents d'abord. `contenu` : à défaut, ceux qui en parlent. Seulement si elle a demandé un fichier."""
        vides = {"le", "la", "les", "de", "des", "du", "mon", "ma", "mes", "un", "une", "d", "l", "fichier", "excel", "tableau", "document", "pdf"}
        mots = [m for m in norm(nom).split() if m not in vides]
        if not mots:
            return []
        if not self.carte.quand:  # première demande de fichier : c'est là, et pas au lancement, que macOS demande l'accès aux dossiers
            self.carte.refait()
        r = self.carte.cherche(nom, extensions)  # tolère un nom mal entendu et connaît les dossiers
        if r:
            return r
        requete = " && ".join(f"kMDItemFSName == '*{m}*'cd" for m in mots)
        r = []
        for p in self._spotlight(requete, os.path.expanduser("~")):
            f = os.path.basename(p)
            if "/Library/" in p or f.startswith(("~$", ".")) or "copie avant Pistache" in f or not os.path.isfile(p):
                continue
            if extensions and not f.lower().endswith(tuple(extensions)):
                continue
            r.append(p)
        return sorted(r, key=lambda p: -os.path.getmtime(p))[:5] or (self.carte.dans_le_texte(nom) if contenu else [])

    def cherche_partout(self, nom, genre="", maxi=6):
        """Fichiers et dossiers de tout le Mac qui portent ce nom, même à peu près : Spotlight, plus la carte en mémoire. Les plus probables d'abord. Rien n'est ouvert."""
        from gestes import pareil
        from fichiers import UTILES, _CACHES
        vides = {"le", "la", "les", "de", "des", "du", "mon", "ma", "mes", "un", "une", "d", "l", "et", "pour", "sur"}
        voulus = [m for m in norm(nom).split() if m not in vides]
        if not voulus:
            return []
        if not self.carte.quand:
            self.carte.refait()
        maison = os.path.expanduser("~")
        l = self._spotlight(" && ".join(f"kMDItemFSName == '*{m}*'cd" for m in voulus), maison)[:4000]  # norm() ne laisse que des lettres et des chiffres
        l += self.carte.cherche(nom) + [d for d in self.carte.dossiers if any(pareil(v, x) >= 0.8 for v in voulus for x in norm(os.path.basename(d)).split())]
        notes = {}
        for p in l:
            suite = p[len(maison) + 1:] if p.startswith(maison + "/") else p
            morceaux = suite.replace("Library/Mobile Documents/com~apple~CloudDocs", "iCloud").split("/")
            if p in notes or any(m.startswith((".", "~$")) or m in _CACHES or m.endswith((".app", ".photoslibrary", ".framework", ".bundle")) for m in morceaux) or "copie avant Pistache" in p:
                continue
            base = norm(os.path.splitext(morceaux[-1])[0])
            dans = [max([pareil(v, x) for x in base.split()] + [0.85 if len(v) > 3 and v in base.replace(" ", "") else 0]) for v in voulus]
            if sum(x if x >= 0.8 else 0 for x in dans) / len(dans) < 0.7 or not os.path.exists(p):
                continue
            est_dossier = os.path.isdir(p)
            notes[p] = (sum(dans) / len(dans) + (0.3 if base == " ".join(voulus) or base == norm(nom) else 0) + (0.25 if est_dossier == (genre == "dossier") else 0)
                        - (0 if est_dossier or p.lower().endswith(UTILES) else 0.3) + (0.2 if morceaux[0] in ("Documents", "Desktop", "Downloads") or morceaux[0] == "iCloud" else 0) - 0.03 * len(morceaux) + min(0.1, 0.05 * self.carte.ouverts.get(p, 0)))
        self.notes_fichiers = notes

        def date(p):
            try:
                return os.path.getmtime(p)
            except OSError:
                return 0
        r, vus = [], set()
        for p in sorted(notes, key=lambda p: (-round(notes[p], 2), -date(p))):
            if os.path.realpath(p) not in vus:
                vus.add(os.path.realpath(p))
                r.append(p)
        return r[:maxi]

    def montre_fichier(self, p):
        """Le montre dans le Finder, sélectionné, sans l'ouvrir."""
        self.cible = None
        subprocess.run(["/usr/bin/open", "-R", p], capture_output=True)
        self._attend(lambda: app_devant().bundleIdentifier() == "com.apple.finder", 1.5, 0.05)
        self._vise()

    def derniere_note(self):
        """Ouvre Notes et rend le texte de la note affichée : la dernière utilisée. "" si elle n'en a pas."""
        if not self.ouvrir("Notes"):
            return None
        lu = []

        def la():
            f = self._fenetre()
            pile, vus = [f] if f is not None else [], 0
            while pile and vus < 1500:
                e = pile.pop()
                vus += 1
                if attr(e, "AXRole") == "AXTextArea":
                    lu.append(str(attr(e, "AXValue") or ""))
                    return True
                pile.extend(reversed(attr(e, "AXChildren") or []))
            return False
        self._attend(la, 4, 0.25)
        return lu[-1].strip() if lu else ""

    def choisir_fichier(self, nom, extensions, demander):
        r = self.fichiers(nom, extensions, contenu=True)
        if not r:
            raise Souci(f"Je ne trouve pas de fichier {nom}.")
        if len(r) == 1:
            return r[0]
        rep = norm(demander("J'en trouve plusieurs. " + ". ".join(
            f"{i + 1}, {os.path.splitext(os.path.basename(p))[0]}, dans {os.path.basename(os.path.dirname(p))}" for i, p in enumerate(r)) + ". Lequel ?"))
        mots = {"un": 1, "premier": 1, "premiere": 1, "deux": 2, "deuxieme": 2, "trois": 3, "troisieme": 3, "quatre": 4, "quatrieme": 4, "cinq": 5, "cinquieme": 5}
        for m in rep.split():
            i = int(m) if m.isdigit() else mots.get(m, 0)
            if 1 <= i <= len(r):
                return r[i - 1]
        raise Souci("Je n'ai pas compris lequel.")

    def ouvrir_fichier(self, nom, demander):
        # un fichier qui s'exécute ne s'ouvre pas : il vient peut-être d'une page piégée
        dossier = self.carte.cherche_dossier(nom) if re.search(r"\bdossier\b", norm(nom)) else ""
        if dossier:
            return self.ouvre_chemin(dossier)
        try:
            return self.ouvre_chemin(self.choisir_fichier(nom, None, demander))
        except Souci:
            l = self.cherche_partout(nom)  # un dossier, ou un fichier rangé ailleurs que dans Documents
            if not l:
                raise
            return self.ouvre_chemin(l[0])

    def ouvre_chemin(self, p):
        p = os.path.realpath(p)  # un raccourci « facture.pdf » peut mener à un programme
        dossier = os.path.isdir(p) and not re.search(r"\.[a-z][\w-]*$", p, re.I) and NSWorkspace.sharedWorkspace().isFilePackageAtPath_(p) is not True  # « 1. Bilans » est un dossier. Une application peut se déguiser en dossier sans extension : macOS, lui, la reconnaît
        if not p.lower().endswith(DOCUMENTS) and not dossier:
            return "Ce fichier n'est pas un document ordinaire, il pourrait lancer un programme : je ne l'ouvre pas. Fais-le toi-même si tu lui fais confiance."
        self.carte.ouvert(p)
        avant = app_devant().processIdentifier()
        self.cible = None
        subprocess.run(["/usr/bin/open", p], capture_output=True)
        self._attend(lambda: app_devant().processIdentifier() != avant, 1.5, 0.05)
        self._vise()
        return f"J'ouvre {os.path.splitext(os.path.basename(p))[0]}."

    def tableau(self, nom, feuille, vue, demander, confirmer):
        if nom:
            p = self.choisir_fichier(nom, LISIBLES, demander)
        elif vue.get("en_ligne"):
            return TableauWeb(self, vue["titre"])
        else:
            p = vue.get("document") or ""
            if p.startswith("http"):
                raise Souci("Ce tableau est en ligne. Enregistre-le sur le Mac pour que je le lise.")
            if not p.lower().endswith(LISIBLES):
                raise Souci("Je ne vois pas de fichier Excel ouvert. Donne-moi son nom.")
        if ouvert_dans_excel(p) and non_enregistre(os.path.basename(p)):
            if not confirmer("Ce tableau a des changements non enregistrés. Je l'enregistre pour le lire ?"):
                raise Souci("Je ne peux pas lire les changements non enregistrés.")
            enregistre_excel(os.path.basename(p))
        return Tableau(p, feuille)

    # Tableurs en ligne : la grille n'est pas lisible par l'accessibilité, on passe par la « zone Nom » et la copie.
    def _zone_nom(self):
        z = getattr(self, "_zone", None)  # la retrouver à chaque cellule serait lent
        if z and z[0] == self.appli().processIdentifier() and isinstance(attr(z[1]["ref"], "AXValue"), str):
            return z[1]
        for e in self.regarder()["elements"]:
            # Google Sheets ne nomme pas ce champ dans Safari : on le reconnaît à son identifiant, ou à la cellule qu'il affiche
            if e["genre"] == "champ" and (re.search(r"\bzone (de )?nom\b|\bname box\b", norm(e["nom"])) or "name-box" in str(attr(e["ref"], "AXDOMIdentifier") or "")
                                          or not e["nom"] and re.fullmatch(r"[A-Z]{1,3}\d{1,6}(:[A-Z]{1,3}\d{1,6})?", str(e.get("valeur") or ""))):
                self._zone = (self.appli().processIdentifier(), e)
                return e
        return None

    def aller_cellule(self, ref):
        """Va dans une cellule et vérifie qu'on y est vraiment."""
        z = self._zone_nom()
        if z is None:
            return False
        zone = getattr(self, "_zone", None)
        envoyer = True
        if zone:
            envoyer = self._cible_si_devant(zone[0])  # la zone Nom vient d'être lue dans cette app : elle est la cible
            if not envoyer:
                self.cible = None  # Échap ne part pas ; la suite reste gardée par la relecture de la zone Nom avant Entrée
        if envoyer:
            self._frappe(TOUCHES["echap"], ())  # quitte une cellule ouverte en édition, sans rien y changer
        if not self._focus(z):
            return False
        lu = lambda: norm(attr(z["ref"], "AXValue"))
        self.raccourci("a")
        self._saisir(ref)
        if not self._attend(lambda: lu() == norm(ref), 0.8, 0.05):  # tapé ailleurs que dans la zone Nom : surtout pas Entrée
            self._frappe(TOUCHES["echap"], ())
            return False
        self.touche("entree")
        time.sleep(0.25)
        # Vu en vrai : Entrée peut aussi ouvrir la cellule, et la suite écraserait son contenu. Échap referme sans modifier.
        self._frappe(TOUCHES["echap"], ())
        time.sleep(0.15)
        return lu() == norm(ref)

    def ecrire_cellule(self, ref, texte):
        if not self.aller_cellule(ref):
            return False
        self._saisir(texte.replace("\n", " ").replace("\t", " "))
        self.touche("entree")
        z = self._zone_nom()
        self._attend(lambda: z is not None and norm(attr(z["ref"], "AXValue")) != norm(ref), 0.6, 0.04)  # la sélection descend d'une ligne : la case est enregistrée
        time.sleep(0.08)
        return True

    def va_au_tableau(self):
        """Le tableau est affiché, ou dans un autre onglet du navigateur, ou ouvert dans Excel : on y va. Faux s'il n'y en a pas."""
        def devant():
            v = self.regarder()
            return bool(v.get("en_ligne") or str(v.get("document") or "").lower().endswith((".xlsx", ".xlsm")))
        if devant():
            return True
        if not self._navigateur_devant():
            nav = next((a for a in NSWorkspace.sharedWorkspace().runningApplications() if re.search(NAVIGATEURS, a.bundleIdentifier() or "", re.I) and a.activationPolicy() == 0), None)
            if nav is None:
                return False
            self.cible = None
            subprocess.run(["/usr/bin/open", "-b", nav.bundleIdentifier()], capture_output=True)
            if not self._attend(self._navigateur_devant, 2):
                return False
            self._vise()
            if devant():
                return True
        for o in self.onglets():
            if re.search(r"google sheets|\.xlsx|excel", norm(f"{attr(o, 'AXTitle')} {attr(o, 'AXDescription')}").replace("  ", " ")):
                AS.AXUIElementPerformAction(o, "AXPress")
                self.stabilise()
                return self._attend(devant, 5, 0.3)
        return False

    def _copie(self):
        """Ce que « Copier » donne ici, en remettant ensuite le presse-papiers comme il était."""
        pp = NSPasteboard.generalPasteboard()
        ancien, compte = pp.stringForType_("public.utf8-plain-text"), pp.changeCount()
        self.raccourci("c")
        self._attend(lambda: pp.changeCount() != compte, 4, 0.04)
        time.sleep(0.1)
        copie = pp.changeCount() != compte
        texte = pp.stringForType_("public.utf8-plain-text") if copie else ""
        pp.clearContents()  # le tableau ne reste pas dans le presse-papiers
        if ancien:
            pp.setString_forType_(ancien, "public.utf8-plain-text")
        zone = getattr(self, "_zone", None)
        envoyer = True
        if zone:
            envoyer = self._cible_si_devant(zone[0])
            if not envoyer:
                self.cible = None  # Échap ne part pas : l'app visée n'est plus devant
        if envoyer:
            self._frappe(TOUCHES["echap"], ())
        self.copie_faite = copie
        return str(texte or "")

    def lire_cellule(self, ref):
        """Le contenu d'une cellule, ou None si on n'a pas pu y aller."""
        return self._copie().strip("\n") if self.aller_cellule(ref) else None

    def copier_feuille(self):
        if not self.aller_cellule("A1"):
            raise Souci("Je ne trouve pas la zone Nom de ce tableau. Attends qu'il soit chargé.")
        z = self._zone_nom()
        plage = lambda: ":" in str(attr(z["ref"], "AXValue") or "")
        self.raccourci("a")
        if not self._attend(plage, 0.8, 0.05):  # la sélection n'a pas bougé : on est dans une cellule, pas sur la grille
            self._frappe(TOUCHES["echap"], ())
            raise Souci("Je n'arrive pas à lire ce tableau sans risque, alors je n'y touche pas.")
        self.raccourci("a")  # un premier appui prend le bloc autour de la cellule, le second toute la feuille
        texte = self._copie()
        self._menus = {}
        if not self.copie_faite:  # une feuille vide se copie aussi : ici, rien n'a été copié du tout
            raise Souci("Je n'arrive pas à lire ce tableau en ligne. Clique d'abord sur une cellule.")
        return "\n".join(l.rstrip("\t") for l in str(texte or "").split("\n")).rstrip("\n")

    def raccourci_macos(self, nom):
        """Lance un raccourci créé dans l'app Raccourcis."""
        noms = subprocess.run(["/usr/bin/shortcuts", "list"], capture_output=True, text=True, timeout=10).stdout.splitlines()
        c = trouve([{"id": i, "genre": "r", "nom": n} for i, n in enumerate(noms)], nom, seuil=0.78)
        if len(c) != 1:
            return "", ""
        return c[0]["nom"], lambda: subprocess.run(["/usr/bin/shortcuts", "run", c[0]["nom"]], capture_output=True, timeout=60).returncode == 0

    def _navigateur_choisi(self):
        """Le navigateur devant, sinon celui de ce Mac par défaut."""
        app = self.appli()
        if re.search(NAVIGATEURS, app.bundleIdentifier() or "", re.I):
            return app.localizedName()
        from Foundation import NSURL
        u = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("https://example.com"))
        return os.path.basename(str(u.path()))[:-4] if u is not None else "Safari"

    def onglets(self, fen=None):
        """Les onglets de la fenêtre du navigateur, dans l'ordre. Le contenu des pages n'est pas parcouru."""
        fen = fen if fen is not None else self._fenetre()
        pile, vus, r = [fen], 0, []
        while pile and vus < 500:
            el = pile.pop(0)
            vus += 1
            if el is None or attr(el, "AXRole") == "AXWebArea":
                continue
            if attr(el, "AXSubrole") == "AXTabButton":
                r.append(el)
                continue
            pile += list(attr(el, "AXChildren") or [])
        return r

    @staticmethod
    def _actif(onglet):
        return bool(attr(onglet, "AXValue")) or "isActive=true" in str(attr(onglet, "AXIdentifier") or "")

    def _ferme_onglet(self, onglet):
        err, actions = AS.AXUIElementCopyActionNames(onglet, None)
        a = next((x for x in list(actions or []) if re.match(r"Name:\s*(fermer|close)", str(x), re.I)), None) if err == 0 else None
        if a:
            return AS.AXUIElementPerformAction(onglet, a) == 0
        for c in list(attr(onglet, "AXChildren") or []):  # Chrome, Brave, Edge : un petit bouton dans l'onglet
            if attr(c, "AXRole") == "AXButton":
                return AS.AXUIElementPerformAction(c, "AXPress") == 0
        return False

    def _verrouillee(self, w):
        """Une fenêtre privée que Safari a verrouillée : un cadenas à la place de la page, rien à y montrer."""
        file, cadenas = [w], False
        for _ in range(60):
            if not file:
                break
            e = file.pop(0)
            role = attr(e, "AXRole")
            if role in ("AXToolbar", "AXWebArea"):
                return False
            cadenas = cadenas or role == "AXImage" and bool(re.match(r"(verrou|cadenas|lock)", norm(_texte(attr(e, "AXTitle")) or _texte(attr(e, "AXDescription")) or "")))
            file.extend(attr(e, "AXChildren") or [])
        return cadenas

    def va_onglet(self, nom, seul=False):
        """Affiche l'onglet dont le titre correspond, dans la fenêtre de devant, puis dans les autres fenêtres et les autres navigateurs. Renvoie son titre, "" si aucun."""
        import gestes
        ws, devant = NSWorkspace.sharedWorkspace(), self.appli()
        apps = [a for a in ws.runningApplications() if a.activationPolicy() == 0 and re.search(NAVIGATEURS, a.bundleIdentifier() or "", re.I)]
        apps.sort(key=lambda a: a.processIdentifier() != devant.processIdentifier())
        tout = []
        for a in apps:
            ax = AS.AXUIElementCreateApplication(a.processIdentifier())
            AS.AXUIElementSetMessagingTimeout(ax, 1.5)
            fens = [w for w in list(attr(ax, "AXWindows") or []) if attr(w, "AXSubrole") == "AXStandardWindow" and not self._verrouillee(w)]
            for w in fens:
                for o in self.onglets(w):
                    titre = _texte(attr(o, "AXTitle")) or _texte(attr(o, "AXDescription"))
                    if titre:
                        tout.append((titre, o, w, a))
            if tout and gestes.titres_proches(nom, [t for t, *_ in tout], 0.95):
                break
        rangs = gestes.titres_proches(nom, [t for t, *_ in tout])
        if not rangs:
            return ""
        if seul and len(rangs) > 1:
            affiches = [k for k in rangs if self._actif(tout[k][1])]
            if len(affiches) != 1:  # plusieurs onglets conviennent et aucun n'est celui qu'on voit : la liste, sans rien changer
                return [tout[k][0] for k in rangs]
            rangs = affiches
        i = next((k for k in rangs if tout[k][3].processIdentifier() == devant.processIdentifier()), rangs[0])
        titre, o, w, a = tout[i]
        if a.processIdentifier() != devant.processIdentifier() and a.bundleURL() is not None:
            self.cible = None
            subprocess.run(["/usr/bin/open", str(a.bundleURL().path())], capture_output=True)
            self._attend(lambda: app_devant().processIdentifier() == a.processIdentifier(), 2)
        AS.AXUIElementPerformAction(w, "AXRaise")
        AS.AXUIElementPerformAction(o, "AXPress")
        self._vise()
        self._travail = None
        self._attend(lambda: self._actif(o), 1.0, 0.05)
        return titre

    def titres_onglets(self):
        return [_texte(attr(o, "AXTitle")) or _texte(attr(o, "AXDescription")) for o in self.onglets()] if self._navigateur_devant() else []

    def _fenetre_privee(self):
        """Le navigateur l'écrit dans le titre de la fenêtre ou dans sa barre."""
        fen = self._fenetre()
        prive = lambda t: bool(re.search(r"navigation privee|fenetre privee|private (window|browsing)|incognito|inprivate", norm(t or "")))
        if prive(_texte(attr(fen, "AXTitle"))):  # au pire, une page qui porte ce titre : le nouvel onglet s'ouvre dans sa fenêtre, sans conséquence
            return True
        pile, vus = list(attr(fen, "AXChildren") or []) if fen is not None else [], 0
        while pile and vus < 120:
            e = pile.pop(0)
            vus += 1
            if attr(e, "AXRole") in ("AXWebArea", "AXTabGroup", "AXMenuBar") or attr(e, "AXSubrole") == "AXTabButton":
                continue
            if any(prive(_texte(attr(e, a))) for a in ("AXTitle", "AXDescription", "AXValue", "AXHelp")):
                return True
            pile += list(attr(e, "AXChildren") or [])
        return False

    def _barre_adresse(self):
        fen = self._fenetre()
        pile, vus = [fen], 0
        while pile and vus < 400:
            el = pile.pop(0)
            vus += 1
            role = attr(el, "AXRole") if el is not None else None
            if role in (None, "AXWebArea") or attr(el, "AXSubrole") == "AXTabButton":
                continue
            if role in ("AXTextField", "AXComboBox") and (attr(el, "AXIdentifier") == "WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD" or re.search(r"adresse|address|recherche", norm(attr(el, "AXDescription")))):
                return el
            pile += list(attr(el, "AXChildren") or [])
        return None

    def _va_ici(self, url):
        """Change l'adresse de l'onglet affiché, sans en ouvrir un autre."""
        barre = self._barre_adresse()
        if barre is None:
            return False
        AS.AXUIElementSetAttributeValue(barre, "AXFocused", True)
        if AS.AXUIElementSetAttributeValue(barre, "AXValue", url) != 0 or str(attr(barre, "AXValue") or "").rstrip("/") != url.rstrip("/"):
            f = attr(self._racine()[1], "AXFocusedUIElement")
            if f is None or attr(f, "AXRole") not in ("AXTextField", "AXComboBox"):  # le curseur est resté dans la page : on n'y écrit pas
                return False
            self.raccourci("a")
            self._saisir(url)
            self._frappe(117, ())  # efface ce que le navigateur a complété tout seul
        avant = self._page()[0]
        parti = lambda: not attr(barre, "AXFocused") or self._page()[0] != avant
        if AS.AXUIElementPerformAction(barre, "AXConfirm") != 0 or not self._attend(parti, 0.5, 0.05):  # Brave et Chrome acceptent « valider » sans rien faire
            self.touche("entree")
        return True

    def site(self, url):
        """Ouvre une page. Une demande n'utilise qu'un seul onglet : le sien, jamais celui que tu lisais."""
        if not re.match(r"https?://", url):
            url = "https://" + url
        if time.time() < getattr(self, "_google_bloque", 0):
            url = autre_moteur(url) or url
        nav, devant = self._navigateur_choisi(), self._navigateur()
        if not devant and getattr(self, "_siens", None):  # elle a déjà un onglet à elle dans ce navigateur : on y retourne au lieu d'en ajouter un
            self.cible = None
            subprocess.run(["/usr/bin/open", "-a", nav], capture_output=True)
            devant = self._attend(self._navigateur_devant, 2)
            if devant:
                self._vise()
        hote = (urlparse(url).hostname or "").removeprefix("www.")
        siens = getattr(self, "_siens", [])
        reprend = False
        if devant:
            liste = self.onglets()
            if getattr(self, "_depart", None) is None:
                self._depart, self._depart_fenetre = liste or None, self._fenetre()
            actif = next((o for o in liste if self._actif(o)), None)
            self._attend(lambda: self._page()[0], 0.8, 0.1)
            page = self._page()[0]
            vide = not page and actif is not None and norm(_texte(attr(actif, "AXTitle")) or _texte(attr(actif, "AXDescription"))) in ("", "nouvel onglet", "new tab", "page de demarrage", "start page", "favoris", "sans titre", "untitled")
            travail = getattr(self, "_travail", None) or (next((o for o in reversed(siens) if o in liste), None) if actif not in siens else actif)
            if travail is not None and travail in liste and actif != travail:
                AS.AXUIElementPerformAction(travail, "AXPress")
                time.sleep(0.2)
                actif = travail
            reprend = vide or page.startswith(("favorites:", "about:", "topsites:", "chrome://newtab")) or actif is not None and (actif == travail or actif in siens) or not liste and getattr(self, "_deja", False)
        avant = self._page()[0] if devant else ""
        privee = bool(devant) and self._fenetre_privee()
        if privee and not reprend:  # macOS ouvrirait la page dans une fenêtre ordinaire, avec son historique : on ajoute l'onglet ici
            n = len(self.onglets())
            self.raccourci("t")
            reprend = self._attend(lambda: len(self.onglets()) > max(n, 1) or not self._page()[0].startswith("http"), 2, 0.1)
        if not (reprend and self._va_ici(url)):
            if privee:
                return "échec : je n'arrive pas à ouvrir la page dans cette fenêtre privée, et je ne l'ouvre pas ailleurs"
            self.cible = None  # le navigateur va passer devant
            subprocess.run(["/usr/bin/open", "-a", nav, url], capture_output=True)
        self._deja = True
        debut = time.time()

        def arrivee():
            """La page demandée est là, ou au moins une autre que celle d'avant (redirection). Ni un onglet encore vide, ni l'ancienne page du même site."""
            u = self._page()[0] if self._navigateur_devant() else ""
            if u.startswith("safari-resource:"):
                return hote in " ".join(self.lire(1.0, 300)[:4])
            return u.startswith(("http", "file:")) and (u != avant or hote in u and (u.rstrip("/") == url.rstrip("/") or time.time() - debut > 1.5))
        self._attend(arrivee, 8, 0.12)
        if self._navigateur_devant():
            self._vise()
            neuf = next((o for o in self.onglets() if self._actif(o)), None)
            if neuf is not None:
                self._travail = neuf
                self._siens = [*[o for o in siens if o != neuf][-10:], neuf]
        self.stabilise()
        if not self.page_absente():
            self._attend(lambda: len(self.lire(1.0, 500)) > 5, 2, 0.2)  # chargée ne veut pas dire affichée
        if autre_moteur(url) and re.search(r"google\.[a-z.]+/sorry", self._page()[0]):  # Google demande de prouver qu'on n'est pas un robot : on n'y touche pas, on cherche ailleurs pendant une demi-heure
            self._google_bloque = time.time() + 1800
            return self.site(url)
        return "site ouvert"

    def range_onglets(self):
        """À la fin d'une demande : ferme les onglets apparus en chemin, garde celui du résultat et tous ceux d'avant.
        Au moindre doute, elle n'en ferme aucun : un onglet de trop n'est rien, un onglet perdu est grave."""
        depart, fen = getattr(self, "_depart", None), getattr(self, "_depart_fenetre", None)
        if not depart or not self._navigateur_devant() or fen is None or self._fenetre() != fen:
            return 0
        ici = self.onglets()
        if any(o not in ici for o in depart):  # un onglet de départ n'est plus reconnu : on ne sait plus lesquels sont à elle
            return 0
        nouveaux = [o for o in ici if o not in depart and o in getattr(self, "_siens", []) and not self._actif(o)]  # ceux qu'elle a ouverts, pas ceux que tu ouvres pendant ce temps
        if len(nouveaux) > 6:
            return 0
        n = 0
        for o in nouveaux:
            if self._ferme_onglet(o):
                n += 1
                time.sleep(0.1)
        return n

    def _fenetre(self):
        """La vraie fenêtre de l'application : ni un menu resté ouvert, ni la bulle « Enregistrer le mot de passe ? »."""
        ax = AS.AXUIElementCreateApplication(self.appli().processIdentifier())
        f, p = attr(ax, "AXFocusedWindow"), attr(ax, "AXMainWindow")
        if f is not None and attr(f, "AXSubrole") in ("AXStandardWindow", "AXDialog"):
            return f
        return next((w for w in ([p] if p is not None else []) + list(attr(ax, "AXWindows") or []) if attr(w, "AXSubrole") == "AXStandardWindow"), f)

    def _zone_web(self):
        """Le contenu de la page affichée, sans la barre, les favoris ni les titres des autres onglets."""
        pile, vus = [self._fenetre()], 0
        while pile and vus < 400:
            el = pile.pop(0)
            vus += 1
            if el is None or attr(el, "AXSubrole") == "AXTabButton":
                continue
            if attr(el, "AXRole") == "AXWebArea":
                return el
            pile += list(attr(el, "AXChildren") or [])
        return None

    def _page(self):
        """(adresse, chargée) de la page web affichée."""
        pile, vus, charge = [self._fenetre()], 0, True
        while pile and vus < 400:
            el = pile.pop(0)
            vus += 1
            if el is None:
                continue
            if attr(el, "AXRole") == "AXWebArea":
                return str(attr(el, "AXURL") or ""), charge and attr(el, "AXLoaded") is not False and attr(el, "AXLoaded") != 0
            if attr(el, "AXSubrole") == "AXTabButton":
                continue
            ident = str(attr(el, "AXIdentifier") or "")
            if ident.startswith("BrowserView?"):
                charge = "IsPageLoaded=false" not in ident
            pile += list(attr(el, "AXChildren") or [])
        return "", True

    def stabilise(self, maxi=6):
        """Attend la fin du chargement d'une page, juste le temps qu'il faut."""
        if self._navigateur():
            time.sleep(0.25)
            self._attend(lambda: self._page()[1], maxi, 0.12)
            self.ecarte_bandeau()

    def ecarte_bandeau(self):
        """Refuse les cookies tout seul : ces bandeaux cachent la page et bloquent les tâches."""
        page = self._page()[0]
        if not page or page in getattr(self, "_sans_bandeau", set()):
            return
        self._sans_bandeau = {*list(getattr(self, "_sans_bandeau", set()))[-30:], page}
        for e in self._regarde(1.0, 1500)["elements"]:
            if e["genre"] in ("bouton", "lien") and re.fullmatch(r"(tout refuser|refuser tout|refuser|refuser et fermer|refuser et continuer|refuser les cookies|refuser tous les cookies|je refuse|continuer sans accepter|poursuivre sans accepter|sans accepter|fermer et refuser|"
                                                                 r"reject all|decline all|decline|only necessary|uniquement les (cookies )?necessaires|necessaires uniquement)( .{0,12})?", norm(e["nom"])):
                self.cliquer(e)
                time.sleep(0.3)
                return

    def lire(self, limite=4.0, maxi=7000):
        """Tout le texte de la page ou du document, dans l'ordre, même hors écran."""
        app, ax = self._racine()
        if app.bundleIdentifier() in INTERDITES:
            return []
        fen = self._fenetre() or attr(ax, "AXFocusedWindow")
        choisi = _texte(attr(attr(ax, "AXFocusedUIElement"), "AXSelectedText")) if attr(ax, "AXFocusedUIElement") is not None else ""
        lignes, web = [], []
        zone = self._zone_web() if re.search(NAVIGATEURS, app.bundleIdentifier() or "", re.I) else None
        fin, pile, vus = time.time() + limite, [(fen, False) if zone is None else (zone, True)], 0
        while pile and vus < maxi and time.time() < fin:
            el, dans_page = pile.pop()
            vus += 1
            if el is None:
                continue
            err, v = AS.AXUIElementCopyMultipleAttributeValues(el, ["AXRole", "AXSubrole", "AXValue", "AXTitle", "AXDescription", "AXChildren"], 0, None)
            if err != 0 or v is None:
                continue
            role, sous = _texte(v[0]), _texte(v[1])
            if sous == "AXSecureTextField" or role in ("AXMenuBar", "AXToolbar") and not dans_page or sous == "AXTabButton":
                continue
            dans_page = dans_page or role == "AXWebArea"
            t = ""
            if role in ("AXStaticText", "AXTextArea", "AXTextField"):
                t = _texte(v[2]) if isinstance(v[2], str) else ""
            elif role in ("AXLink", "AXButton", "AXRadioButton", "AXCheckBox", "AXImage", "AXCell"):
                t = _texte(v[3]) or _texte(v[4])
            for ligne in re.split(r"\n+", t):
                ligne = " ".join(ligne.split())
                cible = web if dans_page else lignes
                if ligne and norm(ligne) not in map(norm, cible[-3:]):
                    cible.append(ligne)
            enfants = v[5]
            if isinstance(enfants, (list, tuple)) or hasattr(enfants, "objectAtIndex_"):
                pile.extend((x, dans_page) for x in reversed(list(enfants)))
        sortie = web or lignes
        if sum(map(len, sortie)) < 250 and (zone is not None or not sortie):  # page dessinée (Google Docs), PDF scanné, image : on lit ce qui se voit
            yeux = self.voit()
            if yeux is not None:
                sortie = sortie + [l for l in yeux.lignes() if l not in sortie]
        return (["Texte qu'elle a sélectionné : " + choisi] if choisi else []) + sortie

    def montre_texte(self, *textes):
        """Amène à l'écran le premier élément de la page dont le nom ou le texte contient tout cela."""
        pile, vus, fin = [self._zone_web()], 0, time.time() + 3
        while pile and vus < 7000 and time.time() < fin:
            el = pile.pop()
            vus += 1
            if el is None:
                continue
            t = " ".join(str(attr(el, a) or "") for a in ("AXTitle", "AXDescription", "AXValue"))
            if all(x in t for x in textes):
                AS.AXUIElementPerformAction(el, "AXScrollToVisible")
                return True
            pile.extend(reversed(list(attr(el, "AXChildren") or [])))
        return False

    def liens(self, maxi=5000, delai=2.5):
        """[(texte, adresse)] de tous les liens de la page, même hors écran ou dans un menu replié."""
        r, pile, vus, fin = {}, [self._zone_web()], 0, time.time() + delai
        while pile and vus < maxi and time.time() < fin:
            e = pile.pop()
            vus += 1
            if e is None:
                continue
            enfants = list(attr(e, "AXChildren") or [])
            if attr(e, "AXRole") == "AXLink":
                u = self.adresse_de({"ref": e})
                t = " ".join((_texte(attr(e, "AXTitle")) or _texte(attr(e, "AXDescription")) or " ".join(_texte(attr(x, "AXValue")) for x in enfants)).split())
                if u and len(t) > len(r.get(u, "")):
                    r[u] = t[:160]
            else:
                pile.extend(reversed(enfants))
        return [(t, u) for u, t in r.items()]

    def resultats(self, mots=""):
        """Les résultats d'une page de recherche, dans l'ordre, sans les annonces : les liens qui portent un titre, sinon ceux qui contiennent ce qu'elle cherche."""
        titres, noms, pub, pile, vus, fin = [], [], False, [self._zone_web()], 0, time.time() + 2.5
        voulus = [x for x in norm(mots).split() if len(x) > 2]
        nom = lambda e: " ".join((_texte(attr(e, "AXTitle")) or _texte(attr(e, "AXDescription")) or _texte(attr(e, "AXValue"))).split())
        while pile and vus < 4000 and time.time() < fin:
            e = pile.pop()
            vus += 1
            if e is None:
                continue
            role, enfants = attr(e, "AXRole"), list(attr(e, "AXChildren") or [])
            if role == "AXHeading":
                t, lien = nom(e), next((x for x in enfants if attr(x, "AXRole") == "AXLink"), None)
                if lien is None and attr(attr(e, "AXParent"), "AXRole") == "AXLink":
                    lien = attr(e, "AXParent")
                if re.search(r"^(sponsoris|annonce|publicite|resultats? sponsoris)", norm(t)):
                    pub = True
                elif lien is None and re.search(r"^(resultats?|autres|video)", norm(t)):
                    pub = False
                elif lien is not None and t and not pub and norm(t) not in ("suivant", "precedent") and "duckduckgo.com/y.js" not in str(attr(lien, "AXURL") or ""):
                    titres.append({"genre": "lien", "nom": t[:120], "ref": lien, "visible": True})
            elif role == "AXLink" and voulus:
                t = nom(e) or " ".join(_texte(attr(x, "AXValue")) for x in enfants)
                if t and all(v in norm(t) for v in voulus):
                    noms.append({"genre": "lien", "nom": t[:120], "ref": e, "visible": True})
            pile.extend(reversed(enfants))
        l, deja = [], set()
        for x in titres if len(titres) > 2 or not noms else noms:
            if norm(x["nom"])[:60] not in deja:
                deja.add(norm(x["nom"])[:60])
                l.append(x)
        return l

    def adresse_de(self, e):
        """L'adresse où mène un lien, sans le détour par Google. "" si ce n'est pas un lien."""
        u = str(attr(e["ref"], "AXURL") or "") if e.get("ref") is not None else ""
        m = re.search(r"google\.[a-z.]+/url\?.*?\b(?:q|url)=(https?[^&]+)", u)
        m = m or re.search(r"duckduckgo\.com/l/\?.*?\buddg=(https?[^&]+)", u)
        u = unquote(m[1]) if m else u
        return u if u.startswith("http") and not re.match(r"https?://([\w.]*google\.[a-z.]+/(search|aclk|imgres)|duckduckgo\.com/)", u) else ""

    def pointer(self, e):
        centre = self._montre(e)
        if not centre:
            return False
        self.pointe(*centre)
        self.repere = (e["ref"], centre, self._fenetre(), self._page()[0] if self._navigateur_devant() else None,
                       attr(e["ref"], "AXTitle"), attr(e["ref"], "AXDescription"), str(attr(e["ref"], "AXURL") or ""))
        return True

    def cible_pointee(self):
        ref, centre, fen, url, titre, description, lien = self.repere
        self.repere = None
        if self._fenetre() != fen or url is not None and (not self._navigateur_devant() or self._page()[0] != url):
            return None
        e = self.element_au_point(*centre)
        if (e and e["ref"] == ref and attr(ref, "AXTitle") == titre and attr(ref, "AXDescription") == description
                and str(attr(ref, "AXURL") or "") == lien and attr(ref, "AXEnabled") != 0):
            return e
        return None

    def sous_souris(self):
        """Ce que montre le pointeur : le lien ou le bouton qui est dessous, ou None."""
        p = Q.CGEventGetLocation(Q.CGEventCreate(None))
        return self.element_au_point(p.x, p.y)

    def element_au_point(self, x, y):
        err, e = AS.AXUIElementCopyElementAtPosition(AS.AXUIElementCreateApplication(self.appli().processIdentifier()), x, y, None)
        for _ in range(6):
            if err != 0 or e is None:
                return None
            role = attr(e, "AXRole")
            if role in GENRES:
                return {"genre": GENRES[role], "nom": _texte(attr(e, "AXTitle")) or _texte(attr(e, "AXDescription")), "ref": e, "visible": True}
            e = attr(e, "AXParent")
        return None

    def page_absente(self):
        """Le navigateur affiche sa page d'erreur : cette adresse n'existe pas."""
        return self._navigateur_devant() and (self._page()[0].startswith("safari-resource:") or bool(re.search(r"ERR_NAME_NOT_RESOLVED|DNS_PROBE", " ".join(self.lire()[:15]))))

    def recherche(self, mots):
        r = self.site("https://www.google.com/search?q=" + quote(mots))
        return r if r.startswith("échec") else "échec : la page ne s'ouvre pas, Internet est peut-être coupé" if self._page()[0].startswith(("safari-resource:", "chrome-error:")) else "résultats affichés"

    def _navigateur_devant(self):
        app = app_devant()
        return bool(app is not None and re.search(NAVIGATEURS, app.bundleIdentifier() or "", re.I))

    def _navigateur(self):
        return bool(re.search(NAVIGATEURS, self.appli().bundleIdentifier() or "", re.I))

    # ------------------------------------------------------------ menus : tout ce que l'application sait faire
    def menus(self, app=None):
        """{titre: élément} des commandes de menu de l'application au premier plan."""
        app = app or self.appli()
        pid = app.processIdentifier()
        cache = getattr(self, "_menus", {})
        quand, m = cache.get(pid, (0, {}))
        if time.time() - quand < 45:
            return m
        m, fin = {}, time.time() + 1.2
        barre = attr(AS.AXUIElementCreateApplication(pid), "AXMenuBar")
        pile = [(x, 0) for x in list(attr(barre, "AXChildren") or [])[1:]] if barre is not None else []
        if re.search(NAVIGATEURS, app.bundleIdentifier() or "", re.I):  # l'historique et les signets sont privés, et ne sont pas des commandes
            pile = [(x, n) for x, n in pile if not re.match(r"historique|signets|favoris|fenetre|history|bookmarks|window|profil|onglet", norm(attr(x, "AXTitle")))]
        while pile and time.time() < fin and len(m) < 500:
            el, niveau = pile.pop(0)
            role = attr(el, "AXRole")
            if role == "AXMenuItem":
                titre = _texte(attr(el, "AXTitle"))
                sous = list(attr(el, "AXChildren") or [])
                if titre and not sous:
                    m.setdefault(titre, el)
                if titre in ("Services", "Ouvrir l’élément récent", "Open Recent"):
                    continue
                pile += [(x, niveau + 1) for x in sous] if niveau < 5 else []
            else:
                pile += [(x, niveau + 1) for x in list(attr(el, "AXChildren") or [])] if niveau < 5 else []
        self._menus = {**{k: v for k, v in cache.items() if time.time() - v[0] < 45}, pid: (time.time(), m)}
        return m

    def trouve_menu(self, nom, seuil=0.86):
        items = [{"id": i, "genre": "menu", "nom": re.sub(r"[….]+$", "", t), "titre": t} for i, t in enumerate(self.menus())]
        c = trouve(items, nom, seuil=seuil)
        exacts = [x for x in c if norm(x["nom"]) == norm(nom)]
        c = exacts or c
        if c:
            return min(c, key=lambda x: len(x["titre"]))["titre"]
        import gestes
        return gestes.menu_proche(nom, list(self.menus())) if seuil < 0.9 else None

    def menu(self, titre):
        el = self.menus().get(titre)
        if el is None:
            return "échec : menu introuvable"
        if attr(el, "AXEnabled") is False:
            self._menus = {}
            return f"échec : « {titre} » est grisé, donc indisponible en ce moment"
        self._clic = time.time()
        err = AS.AXUIElementPerformAction(el, "AXPress")
        time.sleep(0.1)
        # -25204 : l'application est occupée à exécuter la commande. Réessayer la ferait deux fois.
        return f"« {titre} » lancé" if err in (0, -25204) else "échec : le menu n'a pas répondu"

    COMMANDES = {  # noms de menu possibles, puis raccourci de secours
        "nouvel_onglet": (("Nouvel onglet", "New Tab"), "t", ("cmd",)), "fermer_onglet": (("Fermer l’onglet", "Fermer l'onglet", "Close Tab"), "w", ("cmd",)),
        "rouvrir_onglet": (("Rouvrir le dernier onglet fermé", "Rouvrir l’onglet fermé", "Reopen Closed Tab"), "t", ("cmd", "maj")),
        "nouvelle_fenetre": (("Nouvelle fenêtre", "New Window"), "n", ("cmd",)), "nouveau": ((), "n", ("cmd",)),
        "onglet_suivant": (("Afficher l’onglet suivant", "Sélectionner l’onglet suivant", "Show Next Tab"), "\t", ("ctrl",)),
        "onglet_precedent": (("Afficher l’onglet précédent", "Sélectionner l’onglet précédent", "Show Previous Tab"), "\t", ("ctrl", "maj")),
        "annuler": ((), "z", ("cmd",)), "retablir": ((), "z", ("cmd", "maj")), "tout_selectionner": (("Tout sélectionner", "Select All"), "a", ("cmd",)),
        "copier": (("Copier", "Copy"), "c", ("cmd",)), "coller": (("Coller", "Paste"), "v", ("cmd",)), "couper": (("Couper", "Cut"), "x", ("cmd",)),
        "actualiser": (("Recharger la page", "Actualiser la page", "Reload Page"), "r", ("cmd",)), "enregistrer": (("Enregistrer", "Save"), "s", ("cmd",)),
        "imprimer": (("Imprimer", "Print"), "p", ("cmd",)), "zoom_plus": (("Agrandir", "Zoom avant", "Zoom In"), "+", ("cmd",)),
        "zoom_moins": (("Réduire", "Zoom arrière", "Zoom Out"), "-", ("cmd",)), "gras": (("Gras", "Bold"), "b", ("cmd",)),
        "italique": (("Italique", "Italic"), "i", ("cmd",)), "souligner": (("Souligné", "Souligner", "Underline"), "u", ("cmd",)),
        "repondre": (("Répondre", "Reply"), "r", ("cmd",)), "transferer": (("Transférer", "Réexpédier", "Forward"), "f", ("cmd", "maj")),
        "rechercher_page": ((), "f", ("cmd",)),
    }

    def commande(self, nom):
        """Passe par le menu de l'application, puis par le raccourci clavier si le menu manque."""
        titres, lettre, mods = self.COMMANDES[nom]
        if nom == "zoom_plus" or nom == "zoom_moins":
            titres = titres if self._navigateur() is False else titres[1:]
        lus = getattr(self, "_menus", {}).get(self.appli().processIdentifier(), (0, {}))[1]
        for t in titres:  # menus pas encore lus : le raccourci part tout de suite
            for connu in lus:
                if norm(connu) == norm(t):
                    r = self.menu(connu)
                    if not r.startswith("échec"):
                        return "fait"
        if lettre == "\t":
            self.touche("tab", mods)
            return "fait"
        return self.raccourci(lettre, mods)

    # ------------------------------------------------------------ fenêtres, applications, son
    def ferme_fenetre(self, f, garder=True):
        """Ferme. Si l'application demande quoi faire du texte : un brouillon de mail est gardé dans Brouillons, le reste est laissé à elle."""
        b = attr(f, "AXCloseButton")
        feuille = lambda: next((x for x in attr(f, "AXChildren") or [] if attr(x, "AXRole") == "AXSheet"), None)
        if feuille() is None and (b is None or AS.AXUIElementPerformAction(b, "AXPress") != 0):
            return "Cette fenêtre ne me laisse pas faire."
        partie = lambda: attr(f, "AXRole") is None or f not in (attr(self._racine()[1], "AXWindows") or [])
        self._attend(lambda: feuille() is not None or partie(), 2.5, 0.05)
        s = feuille()
        if s is None:
            return "" if partie() else "La fenêtre est encore ouverte."
        boutons, noms, textes, pile = {}, [], [], [s]
        while pile:
            e = pile.pop()
            t = _texte(attr(e, "AXTitle")) or _texte(attr(e, "AXDescription"))
            if attr(e, "AXRole") == "AXButton" and t:
                boutons[norm(t)] = e
                noms.append(t)
            elif attr(e, "AXRole") == "AXStaticText":
                textes.append(" ".join(_texte(attr(e, "AXValue")).split()))
            pile.extend(reversed(attr(e, "AXChildren") or []))
        mail = str(self.appli().bundleIdentifier()) == "com.apple.mail"
        voulus = ("ne pas enregistrer", "supprimer", "don t save", "delete") if not garder else ("enregistrer", "save") if mail else ()
        b = next((boutons[v] for v in voulus if v in boutons), None)
        if b is None:
            question = next((t for t in textes if t.endswith("?")), next((t for t in textes if t), "Cette fenêtre pose une question."))
            return f"{question[:160]} Dis-moi sur quoi cliquer : {', '.join(noms[:4])}."
        AS.AXUIElementPerformAction(b, "AXPress")
        self._attend(lambda: attr(f, "AXRole") is None, 1.5, 0.05)
        return "C'est fermé. Je l'ai gardé dans tes brouillons." if garder else ""

    def fenetre(self, quoi):
        f = self._fenetre()
        if f is None:
            return "Je ne vois pas de fenêtre."
        if quoi == "fermer":
            return self.ferme_fenetre(f)
        elif quoi == "agrandir":
            b = attr(f, "AXZoomButton") or attr(f, "AXFullScreenButton")
            ok = b is not None and AS.AXUIElementPerformAction(b, "AXPress") == 0
        elif quoi == "suivante":
            autres = [w for w in list(attr(AS.AXUIElementCreateApplication(self.appli().processIdentifier()), "AXWindows") or []) if w != f]
            if not autres:
                return "Il n'y a pas d'autre fenêtre dans cette application."
            ok = AS.AXUIElementPerformAction(autres[-1], "AXRaise") == 0
        elif quoi == "reduire":
            ok = AS.AXUIElementSetAttributeValue(f, "AXMinimized", True) == 0
        else:
            ok = AS.AXUIElementSetAttributeValue(f, "AXFullScreen", not bool(attr(f, "AXFullScreen"))) == 0
        return "" if ok else "Cette fenêtre ne me laisse pas faire."

    def quitter_appli(self, nom):
        apps = [x for x in NSWorkspace.sharedWorkspace().runningApplications() if x.activationPolicy() == 0 and x.processIdentifier() != os.getpid()]
        voulu = NOMS_FR.get(norm(nom), nom)
        c = trouve([{"id": i, "genre": "app", "nom": x.localizedName() or ""} for i, x in enumerate(apps)], nom, seuil=0.78) or \
            trouve([{"id": i, "genre": "app", "nom": x.localizedName() or ""} for i, x in enumerate(apps)], voulu, seuil=0.78)
        if not c:
            return ""
        apps[c[0]["id"]].terminate()  # demande polie : l'app propose d'enregistrer s'il le faut
        return f"Je ferme {c[0]['nom']}."

    def silence(self, oui):
        """Coupe le son du Mac le temps de l'écouter, puis le remet. Un son déjà coupé par elle le reste."""
        if oui:
            r = subprocess.run(["/usr/bin/osascript", "-e", "output muted of (get volume settings)"], capture_output=True, text=True, timeout=5)
            self._muet_par_moi = r.stdout.strip() == "false"
        if getattr(self, "_muet_par_moi", False):
            self.volume("muet" if oui else "actif")
            self._muet_par_moi = bool(oui)

    @staticmethod
    def _cadre(el):
        p, t = _point(attr(el, "AXPosition"), 1), _point(attr(el, "AXSize"), 2)
        return (*p, *t) if p and t else None

    @property
    def courrier(self):
        if getattr(self, "_courrier", None) is None:
            from courrier import Courrier
            self._courrier = Courrier(self, attr)
        return self._courrier

    def volume(self, quoi):
        script = {"plus": "set volume output volume ((output volume of (get volume settings)) + 12)", "moins": "set volume output volume ((output volume of (get volume settings)) - 12)",
                  "muet": "set volume with output muted", "actif": "set volume without output muted"}[quoi]
        subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, timeout=5)
        return ""

    # ------------------------------------------------------------ corriger un texte à la voix
    def _champ_actif(self):
        app = self.appli()
        if app.bundleIdentifier() in INTERDITES:
            return None, ""
        f = attr(AS.AXUIElementCreateApplication(app.processIdentifier()), "AXFocusedUIElement")
        v = attr(f, "AXValue") if f is not None else None
        if not isinstance(v, str) or attr(f, "AXSubrole") == "AXSecureTextField":
            return None, ""
        return f, v

    def _modifiable(self, f):
        err, ok = AS.AXUIElementIsAttributeSettable(f, "AXValue", None)
        return err == 0 and bool(ok)

    def _selectionne(self, f, debut, longueur):
        try:
            plage = AS.AXValueCreate(4, (debut, longueur))  # 4 : intervalle de texte
        except Exception:
            return False
        return plage is not None and AS.AXUIElementSetAttributeValue(f, "AXSelectedTextRange", plage) == 0

    def remplacer(self, ancien, nouveau):
        f, texte = self._champ_actif()
        if f is None:
            return "échec : je ne vois pas de texte où est le curseur"
        place = cherche_texte(texte, ancien)
        if place is None:
            return f"échec : je ne trouve pas « {ancien} » dans ce texte"
        i, n = place
        avant = utf16(texte[:i])
        if not self._selectionne(f, avant, utf16(texte[i:i + n])) or norm(attr(f, "AXSelectedText")) != norm(texte[i:i + n]):
            return "échec : cette application ne me laisse pas sélectionner le texte"
        if nouveau:
            self._saisir(nouveau)
        else:
            self._frappe(51, ())
        attendu = texte[:i] + nouveau + texte[i + n:]
        ok = self._attend(lambda: norm(attr(f, "AXValue")) == norm(attendu), 1.0)
        fin = utf16(attr(f, "AXValue") or "")
        self._selectionne(f, fin, 0)  # le curseur revient à la fin, prêt pour la suite
        return "remplacé et vérifié" if ok else "remplacé, mais je n'ai pas pu vérifier"

    def selectionne_texte(self, voulu):
        f, texte = self._champ_actif()
        place = cherche_texte(texte, voulu) if f is not None else None
        if place is None:
            return f"Je ne trouve pas « {voulu} » dans ce texte."
        i, n = place
        return "" if self._selectionne(f, utf16(texte[:i]), utf16(texte[i:i + n])) else "Cette application ne me laisse pas sélectionner le texte."

    def curseur(self, ou):
        self.touche("haut" if ou == "debut" else "bas", ("cmd",))
        return ""

    def efface_selection(self):
        """Vrai si un texte sélectionné a été effacé."""
        f, _ = self._champ_actif()
        if f is None or not attr(f, "AXSelectedText"):
            return False
        self._frappe(51, ())
        return True

    def efface_tout(self):
        """Tout le texte du champ où est le curseur. Jamais ailleurs : dans une liste de mails ou de photos, les mêmes touches effaceraient tout."""
        f, texte = self._champ_actif()
        doc = f is None and re.match(r"https://docs\.google\.com/document/", self._page()[0] if self._navigateur_devant() else "")
        if not doc and (f is None or attr(f, "AXRole") not in ("AXTextArea", "AXTextField", "AXComboBox") or not self._modifiable(f)):
            return "Je ne vois pas de texte à effacer là où est le curseur."
        self.raccourci("a")
        self._frappe(51, ())
        return ""

    def ferme_onglet_affiche(self):
        """Ferme l'onglet qu'on voit, et vérifie. Sans insister : un deuxième essai pourrait en fermer un autre."""
        fen, avant = self._fenetre(), self.onglets()
        self.commande("fermer_onglet")
        parti = self._attend(lambda: self._fenetre() != fen or len(self.onglets()) < len(avant) or len(avant) < 2, 2.5, 0.1)
        return "" if parti else "L'onglet ne s'est pas fermé. Regarde si la page pose une question, ou redis-le."

    def dossier(self, nom):
        subprocess.run(["/usr/bin/open", os.path.expanduser(f"~/{nom}")], capture_output=True)
        return ""

    def verrouiller(self):
        self.raccourci("q", ("ctrl", "cmd"))

    def supprime_texte(self, quoi):
        f, texte = self._champ_actif()
        if f is None or not texte.strip():
            return "Je ne vois pas de texte à effacer."
        t = texte.rstrip()
        m = re.search(r"\S+$", t) if quoi == "mot" else re.search(r"[^.!?\n]+[.!?]*$", t)
        r = self.remplacer(t[m.start():].strip(), "") if m else "échec"
        return "" if "échec" not in r else r.removeprefix("échec : ").capitalize() + "."

    def relis(self):
        f, texte = self._champ_actif()
        return texte.strip()[-1500:] or "C'est vide." if f is not None else "Je ne vois pas de texte où est le curseur."


def utf16(s):
    return len(s.encode("utf-16-le")) // 2


def cherche_texte(texte, voulu):
    """Dernière apparition de `voulu`, sans tenir compte des accents ni des majuscules : (début, longueur)."""
    mots = [re.escape(m) for m in re.findall(r"\w+", voulu)]
    if not mots:
        return None
    plat = "".join(sans_accent(c) for c in texte)
    motif = r"(?<!\w)" + r"\W{1,3}".join(sans_accent_mot(m) for m in mots) + r"(?!\w)" + (re.escape(voulu.strip()[-1]) + "?" if voulu.strip()[-1] in ".!?" else "")
    trouves = list(re.finditer(motif, plat, re.I))
    return (trouves[-1].start(), trouves[-1].end() - trouves[-1].start()) if trouves else None


def sans_accent(c):
    d = unicodedata.normalize("NFD", c)
    return d[0] if len(d) > 1 and len(d[0]) == 1 else c


def sans_accent_mot(m):
    return "".join(sans_accent(c) for c in m)


def hauteur_principale():
    return NSScreen.screens()[0].frame().size.height
