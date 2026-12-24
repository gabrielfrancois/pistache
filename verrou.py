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
CHATS = r"^(com\.apple\.mobilesms|net\.whatsapp.*|whatsapp|org\.whispersystems.*|ru\.keepcoder\.telegram|com\.tdesktop\.telegram|org\.telegram.*|com\.tinyspeck.*|com\.microsoft\.teams.*|com\.facebook\.archon.*|com\.hnc\.discord|com\.viber.*|com\.skype.*|us\.zoom.*|com\.apple\.facetime|im\.riot.*)$"
NAVIGATEURS = r"safari|chrome|firefox|edge|brave|vivaldi|opera|browser|orion|company\.thebrowser"
WEBCHATS = r"(^|\.)(linkedin|messenger|facebook|instagram|whatsapp|telegram|discord|slack|teams|x|twitter|snapchat|messages\.google|chat\.google|tiktok)\.(com|org|net|microsoft|live)"
ENVOI = re.compile(r"^(envoyer|renvoyer|envoie\b|envoi (differe|immediat)|(programmer|planifier) l envoi|repondre et |send( now| later| message| email| mail)?$|send and |schedule send|resend)")
_COMPOSE = re.compile(r"^(a|to|cc|cci|bcc|objet|sujet|subject|destinataires?|recipients?|(votre |ton |your )?message|(ecri\w+|redige\w*|write|type|tape\w*|saisi\w*|envoy\w+|send) .*message.*|discuter|discussion|repondre( a .*)?|reply( to .*)?)( obligatoire| requis)?$")
_VALIDE = {"AXPress", "AXConfirm", "AXPick", "AXOpen"}
_ENTREES, _ESPACE, _D = (36, 76), 49, 2


class EnvoiRefuse(Exception):
    def __init__(self):
        super().__init__(REFUS)


class SuppressionRefusee(EnvoiRefuse):
    """Mettre un fichier à la corbeille : interdit, sauf si le réglage a été activé à la main dans la fenêtre de Pistache."""

    def __init__(self):
        Exception.__init__(self, "Je ne supprime pas de fichiers. Si tu veux que je puisse les mettre à la corbeille, active-le dans mes réglages.")


class CommandeRefusee(EnvoiRefuse):
    """Exécuter une commande : une page piégée pourrait en dicter une. Elle peut l'écrire, jamais la valider."""

    def __init__(self):
        Exception.__init__(self, "Je n'exécute jamais de commande dans un terminal. Relis-la, puis appuie toi-même sur Entrée.")


TERMINAUX = r"^(com\.apple\.(terminal|scripteditor2|automator)|com\.mitchellh\.ghostty|com\.googlecode\.iterm2|dev\.warp.*|net\.kovidgoyal\.kitty|org\.alacritty|io\.alacritty|com\.github\.wez\.wezterm|co\.zeit\.hyper)$"


_LANCE = re.compile(r"(executer|run|lancer le script)\b")


def _terminal(pid=None):
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else app_devant()
    return app is not None and bool(re.search(TERMINAUX, str(app.bundleIdentifier() or "").lower()))


_fichiers = {"permis": False}
_JETTE = re.compile(r"(placer|mettre|deplacer).* corbeille|vider la corbeille|supprimer immediatement|effacer (le|les|les donnees)|move to (trash|bin)|empty (trash|bin)|delete immediately")


def permet_suppression(oui):
    """Appelé seulement par la case des réglages."""
    _fichiers["permis"] = bool(oui)


def _jette_fichier(el):
    """Ce menu ou ce bouton du Finder supprime-t-il un fichier ?"""
    noms = _nom(el)
    detruit = any(re.search(r"immediatement|immediately", n) or re.match(r"(tout )?(vider|supprimer|effacer|empty|delete|erase)\b", n) for n in noms)
    if not detruit and (_fichiers["permis"] or not any(_JETTE.search(n) for n in noms)):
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


def _bouton_envoi(el):
    """Cet élément, ou celui qui le contient, est-il un bouton d'envoi dans une messagerie ?"""
    for _ in range(4):
        if el is None or _attr(el, "AXRole") in ("AXWindow", "AXWebArea", "AXApplication", "AXScrollArea"):
            return False
        if _attr(el, "AXRole") in ("AXButton", "AXMenuItem", "AXMenuButton", "AXLink", "AXPopUpButton", "AXImage", "AXGroup", "AXStaticText", "AXCheckBox", "AXUnknown"):
            noms = _nom(el)
            envoi = any(ENVOI.search(n) or n in ("send", "sendlater", "sendbutton") for n in noms)
            ouvre = any(re.match(r"envoyer un (nouveau )?message( a .+)?$", n) for n in noms)  # sur un site, ce lien ouvre seulement la fenêtre d'écriture. Dans l'app Messages, ce menu envoie
            muet = not noms and _attr(el, "AXRole") == "AXButton"
            if envoi or muet:
                pid = _pid(el)
                g, app = _genre(pid), NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                site = bool(re.search(NAVIGATEURS, str(app.bundleIdentifier() or "").lower())) if app is not None else False
                if g in ("mail", "chat") and (envoi and not (site and ouvre) or muet and g == "chat" and not site):
                    return True
                if envoi and not ouvre and g == "web" and _redaction(pid):
                    return True
        el = _attr(el, "AXParent")
    return False


def saut_interdit(pid=None):
    """Dans une conversation, Entrée envoie. Permis seulement dans un champ de recherche ou une barre d'adresse."""
    if _terminal(pid):
        return True
    g = _genre(pid)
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
    natif = re.search(CHATS, str(app.bundleIdentifier() or "").lower())
    return bool(natif) or _attr(f, "AXRole") not in ("AXTextField", "AXComboBox", "AXLink", "AXWebArea") or "message" in noms


def _touche(ev, pid):
    code = _Q.CGEventGetIntegerValueField(ev, _Q.kCGKeyboardEventKeycode)
    n, texte = _Q.CGEventKeyboardGetUnicodeString(ev, 20, None, None)
    saut = code in _ENTREES or code == 0 and any(c in "\r\n\x03\x0b\x0c\x85\u2028\u2029" for c in (texte or ""))
    if code in (51, 117) and _Q.CGEventGetFlags(ev) & _Q.kCGEventFlagMaskCommand and not _fichiers["permis"]:  # ⌘⌫ dans le Finder
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else app_devant()
        if app is not None and str(app.bundleIdentifier()) == "com.apple.finder":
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
        if err != 0 or el is None:
            return
        if _bouton_envoi(el):
            raise EnvoiRefuse()
        if _jette_fichier(el):
            raise SuppressionRefusee()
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


class _Accessibilite:
    """ApplicationServices, sauf que toute action passe par l'examen."""

    def __getattr__(self, nom):
        return getattr(_AS, nom)

    @staticmethod
    def AXUIElementPerformAction(el, action):
        if (action in _VALIDE or str(action).startswith("Name:")) and _bouton_envoi(el):
            raise EnvoiRefuse()
        if action in _VALIDE and _jette_fichier(el):
            raise SuppressionRefusee()
        if action in _VALIDE and _terminal(_pid(el)) and any(_LANCE.match(n) for n in _nom(el)):
            raise CommandeRefusee()
        return _AS.AXUIElementPerformAction(el, action)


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
