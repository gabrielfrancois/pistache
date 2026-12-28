"""Pistache ne peut pas envoyer un mail ni un message. Ce fichier est le seul passage vers macOS pour les clics, les touches et les actions d'accessibilité :
chaque geste simulé est examiné ici, juste avant de partir, quel que soit le code ou l'ordre qui l'a demandé. L'IA n'a aucune prise dessus.
Un geste qui enverrait lève EnvoiRefuse, et la demande s'arrête. Les vrais clics et les vraies touches de l'utilisatrice ne passent pas par ici."""
import re
import time
from collections import deque
from urllib.parse import urlparse

import ApplicationServices as _AS
import Quartz as _Q
from AppKit import NSRunningApplication, NSWorkspace

from coeur import WEBMAILS, norm

REFUS = "Je n'envoie jamais à ta place. Relis, puis clique toi-même sur Envoyer."
MAILS = r"^(com\.apple\.mail|com\.microsoft\.outlook|com\.readdle\..*|org\.mozilla\.thunderbird|it\.bloop\.airmail.*|ch\.protonmail.*|com\.mimestream.*|com\.superhuman.*|com\.canarymail.*|com\.edisonmail.*)$"
CHATS = r"^(com\.openai\.codex|com\.apple\.mobilesms|net\.whatsapp.*|whatsapp|org\.whispersystems.*|ru\.keepcoder\.telegram|com\.tdesktop\.telegram|org\.telegram.*|com\.tinyspeck.*|com\.microsoft\.teams.*|com\.facebook\.archon.*|com\.hnc\.discord|com\.viber.*|com\.skype.*|us\.zoom.*|com\.apple\.facetime|im\.riot.*)$"
NAVIGATEURS = r"safari|chrome|firefox|edge|brave|vivaldi|opera|browser|orion|company\.thebrowser"
WEBCHATS = r"(^|\.)(linkedin|messenger|facebook|instagram|whatsapp|telegram|discord|slack|teams|x|twitter|snapchat|messages\.google|chat\.google|tiktok)\.(com|org|net|microsoft|live)"
ENVOI = re.compile(r"^(envoyer|renvoyer|envoie\b|envoi (differe|immediat)|(programmer|planifier) l envoi|repondre et |send( now| later| message| email| mail)?$|send and |schedule send|resend)")
_VALIDER = re.compile(r"^(valider|soumettre|submit)\b", re.I)  # envoi seulement dans mail/chat ou une page de rédaction, jamais dans ENVOI : mac.clique_vu l'applique sans garde
_COMPOSE = re.compile(r"^(a|to|cc|cci|bcc|objet|sujet|subject|destinataires?|recipients?|(votre |ton |your )?message|(ecri\w+|redige\w*|write|type|tape\w*|saisi\w*|envoy\w+|send) .*message.*|discuter|discussion|repondre( a .*)?|reply( to .*)?)( obligatoire| requis)?$")
_VALIDE = {"AXPress", "AXConfirm", "AXPick", "AXOpen"}
_ENTREES, _ESPACE, _D = (36, 76), 49, 2


class EnvoiRefuse(Exception):
    def __init__(self):
        super().__init__(REFUS)


class SuppressionRefusee(EnvoiRefuse):
    def __init__(self):
        Exception.__init__(self, "Je ne supprime pas de fichiers.")


class CommandeRefusee(EnvoiRefuse):
    """Exécuter une commande : une page piégée pourrait en dicter une. Elle peut l'écrire, jamais la valider."""

    def __init__(self):
        Exception.__init__(self, "Je n'exécute jamais de commande dans un terminal. Relis-la, puis appuie toi-même sur Entrée.")


class GesteRefuse(EnvoiRefuse):
    """Poser une valeur par l'accessibilité hors de la liste permise (mac.py, courrier.py) : refus par défaut."""

    def __init__(self):
        Exception.__init__(self, "Je ne modifie pas l'écran de cette façon.")


GestRefuse = GesteRefuse


TERMINAUX = r"^(com\.apple\.(terminal|scripteditor2|automator)|com\.mitchellh\.ghostty|com\.googlecode\.iterm2|dev\.warp.*|net\.kovidgoyal\.kitty|org\.alacritty|io\.alacritty|com\.github\.wez\.wezterm|co\.zeit\.hyper)$"


_LANCE = re.compile(r"(executer|run|lancer le script)\b")


def _terminal(pid=None):
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else app_devant()
    return app is not None and bool(re.search(TERMINAUX, str(app.bundleIdentifier() or "").lower()))


_JETTE = re.compile(r"(placer|mettre|deplacer).* corbeille|vider la corbeille|supprimer immediatement|effacer (le|les|les donnees)|move to (trash|bin)|empty (trash|bin)|delete immediately")


def _ancetres(el):
    """L'élément, puis ses parents, jusqu'à 4 niveaux comme _bouton_envoi : un clic peut tomber sur un enfant sans nom du bouton."""
    vus = []
    while el is not None and len(vus) < 4 and not any(el is v for v in vus):
        vus.append(el)
        try:
            el = _attr(el, "AXParent")
        except Exception:
            break
    return vus


def _jette_fichier(el):
    """Ce menu ou ce bouton du Finder supprime-t-il un fichier ?"""
    noms = [n for e in _ancetres(el) for n in _nom(e)]
    detruit = any(re.search(r"immediatement|immediately", n) or re.match(r"(tout )?(vider|supprimer|effacer|empty|delete|erase)\b", n) for n in noms)
    if not detruit and not any(_JETTE.search(n) for n in noms):
        return False
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(_pid(el) or 0)
    return str(app.bundleIdentifier() if app is not None else "") == "com.apple.finder"


def _attr(el, nom):
    err, v = _AS.AXUIElementCopyAttributeValue(el, nom, None)
    return v if err == 0 else None


def app_devant():
    """L'application réellement devant. NSWorkspace peut rester figé sur la précédente quand on l'interroge hors du fil principal : on demande d'abord à l'accessibilité."""
    err, el = _AS.AXUIElementCopyAttributeValue(_AS.AXUIElementCreateSystemWide(), "AXFocusedApplication", None)
    pid = _pid(el) if err == 0 and el is not None else None
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else None
    if app is not None:
        return app
    for f in _Q.CGWindowListCopyWindowInfo(_Q.kCGWindowListOptionOnScreenOnly | _Q.kCGWindowListExcludeDesktopElements, 0) or []:  # de l'avant vers l'arrière, toujours à jour
        if f.get("kCGWindowLayer") == 0 and f.get("kCGWindowAlpha", 1) > 0:
            app = NSRunningApplication.runningApplicationWithProcessIdentifier_(f.get("kCGWindowOwnerPID"))
            if app is not None and app.activationPolicy() == 0:
                return app
    ws = NSWorkspace.sharedWorkspace()
    return next((a for a in ws.runningApplications() if a.isActive()), None) or ws.frontmostApplication()


def dernier_geste():
    """L'heure du dernier geste fait au clavier, à la souris ou au pavé tactile."""
    return time.time() - _Q.CGEventSourceSecondsSinceLastEventType(_Q.kCGEventSourceStateHIDSystemState, 0xFFFFFFFF)


def _nom(el):
    """Tous les noms d'un élément, identifiant compris : « send » est le bouton Envoyer de Mail, même sans texte."""
    return [norm(v) for a in ("AXTitle", "AXDescription", "AXIdentifier", "AXHelp", "AXValue") for v in [_attr(el, a)] if isinstance(v, str) and v.strip()]


def _cherche(racine, test, maxi=1500, limite=1.0):
    file, vus, fin = deque([racine]), 0, time.time() + limite
    while file and vus < maxi and time.time() < fin:
        e = file.popleft()
        vus += 1
        if e is None:
            continue
        r = test(e)
        if r:
            return r
        file.extend(_attr(e, "AXChildren") or [])
    return None


def _pid(el):
    err, pid = _AS.AXUIElementGetPid(el, None)
    return pid if err == 0 else None


def _genre(pid):
    """"mail", "chat", "web" (page quelconque) ou "" : ce que cette application permet d'envoyer."""
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else app_devant()
    ident = str(app.bundleIdentifier() or "").lower() if app is not None else ""
    if re.search(MAILS, ident):
        return "mail"
    if re.search(CHATS, ident):
        return "chat"
    if not re.search(NAVIGATEURS, ident):
        return ""
    fen = _fenetre(app.processIdentifier())
    url = _cherche(fen, lambda e: _attr(e, "AXURL") if _attr(e, "AXRole") == "AXWebArea" else None, 600) if fen is not None else None
    hote = urlparse(str(url or "")).hostname or ""
    return "chat" if re.search(WEBCHATS, hote) else "mail" if re.search(WEBMAILS, hote) else "web"


def _fenetre(pid):
    ax = _AS.AXUIElementCreateApplication(pid)
    return _attr(ax, "AXFocusedWindow") or _attr(ax, "AXMainWindow")


def _redaction(pid):
    """Cette page web ressemble-t-elle à une fenêtre d'écriture (destinataire, objet, message) ? Pour les messageries que la liste ne connaît pas."""
    fen = _fenetre(pid)
    champ = lambda e: _attr(e, "AXRole") in ("AXTextField", "AXTextArea", "AXComboBox") and any(_COMPOSE.match(n) for n in [*_nom(e), norm(_attr(e, "AXPlaceholderValue") or "")])
    return bool(fen is not None and _cherche(fen, champ, 3000, 1.5))


def _separe_camel(s):
    """sendButton -> send Button, avant la normalisation qui efface les majuscules."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(s))
    return re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)


def _normalise_nom(s):
    return norm(_separe_camel(s))


def _noms_bruts(el):
    """Les attributs bruts, normalisés après séparation camelCase : _nom a déjà perdu les frontières (sendButton -> sendbutton)."""
    r = []
    for a in ("AXTitle", "AXDescription", "AXIdentifier", "AXHelp", "AXValue"):
        try:
            v = _attr(el, a)
        except Exception:
            continue
        if isinstance(v, str) and v.strip():
            t = _normalise_nom(v)
            if t and t not in r:
                r.append(t)
    return r


def _est_envoi_nom(n):
    """Envoi dans un identifiant ou un libellé : sous-chaîne, séparateurs et camelCase compris (send_message_button, btnSend, paperplane, arrow.up)."""
    t = _normalise_nom(n)
    if not t:
        return False
    if ENVOI.search(t):
        return True
    mots = t.split()
    for m in mots:
        if m in ("sender", "senders"):
            continue
        if "send" in m or "envoyer" in m or m in ("envoie", "envoies", "envoyons", "envoyez", "envoient") or "envoi" in m or "paperplane" in m or "arrowup" in m:
            return True
    return any((a, b) in (("paper", "plane"), ("arrow", "up")) for a, b in zip(mots, mots[1:]))


def _est_confirmant(n):
    """Confirmer / OK / Terminer : générique, il ne bloque que dans un contexte de rédaction."""
    t = _normalise_nom(n)
    return t == "ok" or any(m.startswith(("confirm", "termin")) for m in t.split())


def _contexte_redaction(el, pid=None):
    """Champ de rédaction parmi les 4 ancêtres, sinon la page ressemble-t-elle à une fenêtre d'écriture (_redaction) ?"""
    for e in _ancetres(el):
        if e is None:
            continue
        if _attr(e, "AXRole") in ("AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"):
            return True
        if any(_COMPOSE.match(n) for n in [*_nom(e), norm(_attr(e, "AXPlaceholderValue") or "")]):
            return True
    if pid is None:
        return False
    try:
        return bool(_redaction(pid))
    except Exception:
        return False


def _bouton_envoi(el):
    """Cet élément, ou celui qui le contient, est-il un bouton d'envoi dans une messagerie ?"""
    for _ in range(4):
        if el is None or _attr(el, "AXRole") in ("AXWindow", "AXWebArea", "AXApplication", "AXScrollArea"):
            return False
        if _attr(el, "AXRole") in ("AXButton", "AXMenuItem", "AXMenuButton", "AXLink", "AXPopUpButton", "AXImage", "AXGroup", "AXStaticText", "AXCheckBox", "AXUnknown"):
            noms = list(dict.fromkeys([*_nom(el), *_noms_bruts(el)]))
            envoi = any(_est_envoi_nom(n) for n in noms)
            valide = any(_VALIDER.search(n) for n in noms)
            confirmer = any(_est_confirmant(n) for n in noms)
            ouvre = any(re.match(r"envoyer un (nouveau )?message( a .+)?$", n) for n in noms)  # sur un site, ce lien ouvre seulement la fenêtre d'écriture. Dans l'app Messages, ce menu envoie
            muet = not noms and _attr(el, "AXRole") == "AXButton"
            if envoi or muet or valide:
                pid = _pid(el)
                g, app = _genre(pid), NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                site = bool(re.search(NAVIGATEURS, str(app.bundleIdentifier() or "").lower())) if app is not None else False
                if muet and g in ("mail", "chat"):
                    return True  # bouton icône seule : mail ou chat, natif ou web (_genre renvoie déjà "chat"/"mail" pour les sites)
                if (envoi or valide) and not (site and ouvre) and g in ("mail", "chat"):
                    return True
                if (envoi or valide) and not ouvre and g == "web" and _redaction(pid):
                    return True
            if confirmer and _contexte_redaction(el, _pid(el)):
                return True
        el = _attr(el, "AXParent")
    return False


def saut_interdit(pid=None):
    """Dans une conversation, Entrée envoie. Permis seulement dans un champ de recherche ou une barre d'adresse."""
    if _terminal(pid):
        return True
    g = _genre(pid)
    if g == "chat" and pid:
        cible = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if cible is not None and cible.bundleIdentifier() == "com.openai.codex":
            return True
    if g not in ("chat", "web"):
        return False
    app = app_devant()
    f = _attr(_AS.AXUIElementCreateApplication(pid or app.processIdentifier()), "AXFocusedUIElement")
    if f is None:
        return g == "chat"
    noms = " ".join([*_nom(f), norm(_attr(f, "AXPlaceholderValue") or "")])
    if _attr(f, "AXSubrole") == "AXSearchField" or re.search(r"\b(rech|recherch\w*|search|adresse|address)\b", noms):
        return False
    if g == "web":  # un site qui n'est pas dans la liste : s'il y a là de quoi écrire à quelqu'un, Entrée pourrait envoyer
        return _attr(f, "AXRole") in ("AXTextField", "AXTextArea", "AXWebArea") and _redaction(pid or app.processIdentifier())
    cible = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else app
    natif = cible is None or re.search(CHATS, str(cible.bundleIdentifier() or "").lower())
    return bool(natif) or _attr(f, "AXRole") not in ("AXTextField", "AXComboBox", "AXLink", "AXWebArea") or "message" in noms


def _touche(ev, pid):
    code = _Q.CGEventGetIntegerValueField(ev, _Q.kCGKeyboardEventKeycode)
    n, texte = _Q.CGEventKeyboardGetUnicodeString(ev, 20, None, None)
    saut = code in _ENTREES or code == 0 and any(c in "\r\n\x03\x0b\x0c\x85\u2028\u2029" for c in (texte or ""))
    if code in (51, 117) and _Q.CGEventGetFlags(ev) & _Q.kCGEventFlagMaskCommand:  # ⌘⌫ dans le Finder
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else app_devant()
        if app is None or str(app.bundleIdentifier()) == "com.apple.finder":
            raise SuppressionRefusee()
    if (saut or code not in (8, 48) and _Q.CGEventGetFlags(ev) & _Q.kCGEventFlagMaskControl or code == 15 and _Q.CGEventGetFlags(ev) & _Q.kCGEventFlagMaskCommand) and _terminal(pid):  # Entrée, ⌘R, et ctrl avec n'importe quelle lettre : selon le clavier, ctrl M ou ctrl J valide. Restent ctrl C et ctrl Tab
        raise CommandeRefusee()
    if saut or code == _ESPACE:  # dans le Finder, valider une question « vider la corbeille ? »
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else app_devant()
        if app is not None and str(app.bundleIdentifier()) == "com.apple.finder":
            f = _fenetre(app.processIdentifier())
            sur = _attr(_AS.AXUIElementCreateApplication(app.processIdentifier()), "AXFocusedUIElement")
            feuilles = [x for x in (_attr(f, "AXChildren") or []) if _attr(x, "AXRole") == "AXSheet"] if f is not None else []
            if any(b is not None and _jette_fichier(b) for b in (sur, *(_attr(x, "AXDefaultButton") for x in (f, *feuilles) if x is not None))):
                raise SuppressionRefusee()
    if not (saut or code in (_ESPACE, _D)):
        return
    mods = _Q.CGEventGetFlags(ev)
    cmd, maj = bool(mods & _Q.kCGEventFlagMaskCommand), bool(mods & _Q.kCGEventFlagMaskShift)
    if code == _D and not cmd or code == _ESPACE and cmd:
        return
    g = _genre(pid)
    if not g:
        return
    if code == _D:
        if cmd and maj and g == "mail":
            raise EnvoiRefuse()
        return
    if saut and (cmd and g in ("mail", "chat") or saut_interdit(pid)):
        raise EnvoiRefuse()
    p = pid or app_devant().processIdentifier()
    f = _attr(_AS.AXUIElementCreateApplication(p), "AXFocusedUIElement")
    if f is not None and _attr(f, "AXRole") not in ("AXTextField", "AXTextArea", "AXComboBox", "AXWebArea") and _bouton_envoi(f):
        raise EnvoiRefuse()


def _examine(ev, pid=None):
    genre = _Q.CGEventGetType(ev)
    if genre == _Q.kCGEventKeyDown:
        _touche(ev, pid)
    elif genre == _Q.kCGEventLeftMouseDown:
        p = _Q.CGEventGetLocation(ev)
        err, el = _AS.AXUIElementCopyElementAtPosition(_AS.AXUIElementCreateSystemWide(), p.x, p.y, None)
        if err != 0 or el is None or not _pid(el):
            raise GesteRefuse()
        if _bouton_envoi(el):
            raise EnvoiRefuse()
        if _jette_fichier(el):
            raise SuppressionRefusee()
        # Un clic brut peut tomber ailleurs après la capture. Dans ces apps,
        # seules les actions sur une référence d’accessibilité sont permises.
        cible = _pid(el)
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(cible)
        if app is None or str(app.bundleIdentifier()) == "com.apple.finder":
            raise GesteRefuse()
        genre_app = _genre(cible)
        if genre_app in ("mail", "chat") or genre_app == "web" and _redaction(cible):
            raise GesteRefuse()
        if not noms_du_bouton(el) and _attr(el, "AXRole") not in ("AXTextField", "AXTextArea", "AXComboBox"):
            raise GesteRefuse()
        if _terminal(_pid(el)) and any(_LANCE.match(n) for n in _nom(el)):
            raise CommandeRefusee()


def au_point(x, y):
    """Les noms de ce qui se trouve vraiment à cet endroit de l'écran : l'élément, et le bouton ou le lien qui le contient."""
    err, el = _AS.AXUIElementCopyElementAtPosition(_AS.AXUIElementCreateSystemWide(), x, y, None)
    return noms_du_bouton(el) if err == 0 else []


def noms_du_bouton(el):
    r = []
    for i in range(4):
        if el is None or _attr(el, "AXRole") in ("AXWindow", "AXWebArea", "AXApplication", "AXScrollArea"):
            break
        if i == 0 and _attr(el, "AXRole") not in ("AXTextArea", "AXTextField") or _attr(el, "AXRole") in ("AXButton", "AXMenuItem", "AXMenuButton", "AXLink"):
            r += _nom(el)
        el = _attr(el, "AXParent")
    return list(dict.fromkeys(r))


_CHAMPS_TEXTE = frozenset(("AXTextField", "AXTextArea", "AXComboBox", "AXSearchField", "AXLayoutArea", "AXWebArea"))
_LIGNES = frozenset(("AXRow", "AXOutlineRow", "AXTableRow", "AXCell", "AXListItem", "AXGroup", "AXOutline", "AXTable", "AXList", "AXTree", "AXTreeItem", "AXUnknown"))
# (attribut, rôles) réellement posés par mac.py et courrier.py, refus par défaut. AXFocused : rôle quelconque,
# mettre le curseur ne presse rien (Entrée reste examinée par _touche). AXSelected : ligne à sélectionner,
# rôle inconnu toléré (les AXRows de Mail), jamais sur un bouton.
_ATTRIBUTS_PERMIS = {
    "AXValue": frozenset(("AXTextField", "AXTextArea", "AXComboBox", "AXSearchField")),  # mac.py:1469 barre d'adresse, courrier.py:370/397 recherche, :627 messageBodyField
    "AXSelectedText": _CHAMPS_TEXTE,  # mac.py:838
    "AXSelectedTextRange": _CHAMPS_TEXTE,  # mac.py:1964
    "AXFocused": None,  # mac.py:626/698/753/1468, courrier.py:527/626
    "AXSelected": _LIGNES,  # courrier.py:173/198/247/442
    "AXMain": frozenset(("AXWindow",)),  # courrier.py:155
    "AXMinimized": frozenset(("AXWindow",)),  # mac.py:1902
    "AXFullScreen": frozenset(("AXWindow",)),  # mac.py:1904
    "AXManualAccessibility": frozenset(("AXApplication",)),  # mac.py:254
    "AXEnhancedUserInterface": frozenset(("AXApplication",)),  # mac.py:257
}


def _pose_attribut_autorisee(el, nom):
    if nom not in _ATTRIBUTS_PERMIS or el is None:
        return False
    try:
        role = _attr(el, "AXRole")
    except Exception:
        return False
    # Champ secret : jamais de valeur posée directement (mot de passe = frappes, mac.py:_remplit).
    if nom in ("AXValue", "AXSelectedText", "AXSelectedTextRange"):
        if role == "AXSecureTextField":
            return False
        try:
            if _attr(el, "AXSubrole") == "AXSecureTextField":
                return False
        except Exception:
            pass  # _attr réel ne lève pas : sous-rôle inconnu, le rôle a déjà décidé
    roles = _ATTRIBUTS_PERMIS[nom]
    return roles is None or role in roles or (nom == "AXSelected" and role is None)


class _Accessibilite:
    """ApplicationServices, sauf que toute action passe par l'examen."""

    def __getattr__(self, nom):
        return getattr(_AS, nom)

    indique = None

    def AXUIElementPerformAction(self, el, action):
        if str(action).startswith("Name:"):
            nom = norm(str(action)[5:].splitlines()[0] if str(action)[5:] else "")
            if _est_envoi_nom(nom):
                raise EnvoiRefuse()
            if _JETTE.search(nom) or re.match(r"(delete|supprimer|effacer|erase)\b", nom):
                raise SuppressionRefusee()
        if (action in _VALIDE or str(action).startswith("Name:")) and _bouton_envoi(el):
            raise EnvoiRefuse()
        if (action in _VALIDE or str(action).startswith("Name:")) and _jette_fichier(el):
            raise SuppressionRefusee()
        if action in _VALIDE and _terminal(_pid(el)) and any(_LANCE.match(n) for n in _nom(el)):
            raise CommandeRefusee()
        if self.indique and action in ("AXPress", "AXPick", "AXShowMenu", "AXOpen"):
            self.indique(el)
        return _AS.AXUIElementPerformAction(el, action)

    @staticmethod
    def AXUIElementSetAttributeValue(el, nom, valeur):
        if not _pose_attribut_autorisee(el, nom):
            raise GesteRefuse()
        return _AS.AXUIElementSetAttributeValue(el, nom, valeur)


class _Evenements:
    """Quartz, sauf que toute touche et tout clic passent par l'examen."""

    def __getattr__(self, nom):
        return getattr(_Q, nom)

    @staticmethod
    def CGEventPost(ou, ev):
        _examine(ev)
        return _Q.CGEventPost(ou, ev)

    @staticmethod
    def CGEventPostToPid(pid, ev):
        _examine(ev, pid)
        return _Q.CGEventPostToPid(pid, ev)


AS, Q = _Accessibilite(), _Evenements()
