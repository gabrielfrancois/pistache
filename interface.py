"""La fenêtre de Pistache, son icône du Dock et de la barre des menus, le bandeau et les pastilles numérotées."""
import ctypes
import os
import subprocess
import threading

import objc
from AppKit import (NSAlert, NSApplication, NSBackingStoreBuffered, NSButton, NSColor, NSFont, NSFontAttributeName, NSForegroundColorAttributeName,
                    NSBox, NSImage, NSImageSymbolConfiguration, NSMakeRange, NSMakeRect, NSMenu, NSMenuItem, NSPanel, NSScreen, NSScrollView, NSSecureTextField, NSStatusBar, NSTextField, NSTextView,
                    NSVariableStatusItemLength, NSView, NSVisualEffectView, NSWindow, NSWorkspace)
from Foundation import NSURL, NSAttributedString, NSBundle, NSFileManager, NSObject
from PyObjCTools import AppHelper

from mac import hauteur_principale

ETATS = {  # texte affiché, symbole de la barre des menus, couleur du point
    "demarrage": ("Je me réveille…", "hourglass", "gris"), "veille": ("Dis « Pistache »", "mic", "vert"), "ecoute": ("Je t'écoute", "mic.fill", "vert"),
    "question": ("J'attends ta réponse", "questionmark.circle.fill", "orange"), "reflechit": ("Je réfléchis…", "ellipsis.circle", "bleu"),
    "agit": ("Je m'en occupe…", "hand.tap.fill", "bleu"), "parle": ("Je parle. Dis « stop » pour couper", "speaker.wave.2.fill", "bleu"),
    "dictee": ("Dictée. Dis « fin de dictée »", "text.cursor", "orange"), "pause": ("En pause. Dis « Pistache, reprends »", "pause.circle", "gris"),
    "coupe": ("Micro coupé", "mic.slash.fill", "rouge"), "autorisation": ("Il me manque une autorisation", "exclamationmark.triangle.fill", "orange"),
    "erreur": ("Je n'ai pas pu démarrer", "exclamationmark.triangle.fill", "rouge"),
}
COULEURS = {"gris": "systemGrayColor", "vert": "systemGreenColor", "bleu": "systemBlueColor", "orange": "systemOrangeColor", "rouge": "systemRedColor"}
DISCRETS = {"veille", "coupe", "pause", "demarrage"}  # pas de bandeau par-dessus son travail


class Delegue(NSObject):
    """Reçoit les clics et les menus."""

    def applicationShouldTerminate_(self, app):
        self.ui.quitter("macOS ou menu du Dock")
        return 2  # NSTerminateLater : quitter() termine le programme lui-même

    def applicationShouldTerminateAfterLastWindowClosed_(self, app):
        return False

    def applicationShouldHandleReopen_hasVisibleWindows_(self, app, visibles):
        self.ui.montre()
        return True

    def windowShouldClose_(self, fenetre):
        self.ui.masque()  # la croix masque la conversation. Pistache reste dans la barre des menus, et « Quitter » ferme tout
        return False

    def quitter_(self, x):
        self.ui.quitter("bouton ou menu Quitter")

    def montrer_(self, x):
        self.ui.montre()

    def micro_(self, x):
        self.ui.bascule_micro(not self.ui.micro_actif)

    def voix_(self, x):
        self.ui.bascule_voix()

    def connexion_(self, x):
        self.ui.bascule_connexion()

    def envoyer_(self, champ):
        texte = str(champ.stringValue()).strip()
        champ.setStringValue_("")
        champ.window().makeFirstResponder_(champ)  # prêt pour la phrase suivante
        if texte:
            self.ui.a_texte(texte)

    def devant_(self, n):
        a = n.userInfo()["NSWorkspaceApplicationKey"]
        if a.processIdentifier() != os.getpid():
            self.ui.avant = a

    def masquer_(self, x):
        self.ui.masque()

    def fermerCarte_(self, x):
        self.ui.reponse(False)

    def presenter_(self, x):
        self.ui.presente()

    def reglages_(self, x):
        self.ui.montre_reglages()

    def garderReglages_(self, x):
        self.ui.garde_reglages()

    def relireReglages_(self, x):
        self.ui.relit_reglages()

    def oublier_(self, x):
        self.ui.oublie_conversation()
        self.ui._efface()
        self.ui.texte_conversation.setString_("Rien pour l'instant.")  # ses corrections en cours, juste au-dessus, restent

    def fichiers_(self, x):
        self.ui.bascule_fichiers()

    def garderFiche_(self, x):
        self.ui.garde_fiche()

    def desinstaller_(self, x):
        self.ui.desinstaller()


def reunit(vus, corriges, actuels):
    """Ce qu'elle a corrigé, plus ce qui a été retenu à la voix pendant que la fenêtre était ouverte."""
    lignes = lambda t: [l.strip() for l in t.split("\n") if l.strip()]
    siens = lignes(corriges)
    return "\n".join(siens + [l for l in lignes(actuels) if l not in lignes(vus) and l not in siens])


class Interface:
    def __init__(self, conf, sauve):
        self.conf, self.sauve = conf, sauve
        self.a_micro = self.a_texte = self.a_desinstaller = lambda *_: None
        self.a_la_fin = lambda: None
        self.avant = None  # l'application utilisée avant d'ouvrir la conversation
        self.lit_fiche, self.ecrit_fiche = lambda: "", lambda t: None
        self.lit_souvenirs, self.ecrit_souvenirs, self.lit_conversation, self.oublie_conversation = lambda: "", lambda t: None, lambda: "", lambda: None
        self.micro_actif, self.fini, self.pastilles, self.messages, self.etat_ = True, False, [], [], "demarrage"
        self.a_lire, self.numero = False, 0
        self.app = NSApplication.sharedApplication()
        self.app.setActivationPolicy_(0)  # une vraie app : icône dans le Dock, menus, ⌘Q
        self.cible = Delegue.alloc().init()
        self.cible.ui = self
        self.app.setDelegate_(self.cible)
        self._menus()
        self._fenetre()
        self._bandeau()
        self._raccourci()
        NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(self.cible, "devant:", "NSWorkspaceDidActivateApplicationNotification", None)
        self._etat("demarrage")
        self.montre()

    # ------------------------------------------------------------ construction
    def _entree(self, menu, titre, action, touche="", cible=True):
        e = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(titre, action, touche)
        if cible:
            e.setTarget_(self.cible)
        menu.addItem_(e)
        return e

    def _menus(self):
        barre, self.reglages = NSMenu.alloc().init(), {"micro": [], "voix": [], "connexion": []}

        def sous_menu(titre):
            porte, menu = NSMenuItem.alloc().init(), NSMenu.alloc().initWithTitle_(titre)
            porte.setSubmenu_(menu)
            barre.addItem_(porte)
            return menu

        def reglages(menu):
            self.reglages["micro"].append(self._entree(menu, "Couper le micro", "micro:"))
            self.reglages["voix"].append(self._entree(menu, "Réponses à voix haute", "voix:"))
            self.reglages["connexion"].append(self._entree(menu, "Ouvrir au démarrage du Mac", "connexion:"))

        m = sous_menu("Pistache")
        self._entree(m, "Réglages…", "reglages:", ",")
        m.addItem_(NSMenuItem.separatorItem())
        reglages(m)
        m.addItem_(NSMenuItem.separatorItem())
        self._entree(m, "Désinstaller Pistache…", "desinstaller:")
        m.addItem_(NSMenuItem.separatorItem())
        self._entree(m, "Me présenter…", "presenter:")
        self._entree(m, "Masquer la conversation   ⌃⌥⌘P", "masquer:")
        self._entree(m, "Quitter Pistache", "quitter:", "q")
        m = sous_menu("Édition")
        for titre, action, touche in (("Annuler", "undo:", "z"), ("Couper", "cut:", "x"), ("Copier", "copy:", "c"), ("Coller", "paste:", "v"), ("Tout sélectionner", "selectAll:", "a")):
            self._entree(m, titre, action, touche, cible=False)
        self.app.setMainMenu_(barre)

        self.barre = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        m = NSMenu.alloc().init()
        self._entree(m, "Afficher la conversation   ⌃⌥⌘P", "montrer:")
        self._entree(m, "Réglages et mémoire…", "reglages:")
        self._entree(m, "Me présenter…", "presenter:")
        reglages(m)
        m.addItem_(NSMenuItem.separatorItem())
        self._entree(m, "Quitter Pistache", "quitter:", "q")
        self.barre.setMenu_(m)
        self._coche_reglages()

    def _coche_reglages(self):
        for e in self.reglages["micro"]:
            e.setTitle_("Couper le micro" if self.micro_actif else "Rallumer le micro")
        for e in self.reglages["voix"]:
            e.setState_(1 if self.conf["voix"] else 0)
        actif = self._connexion_active()
        for e in self.reglages["connexion"]:
            e.setState_(1 if actif else 0)
        for nom, oui in (("voix", self.conf["voix"]), ("fichiers", self.conf.get("fichiers")), ("connexion", actif)):
            if getattr(self, "cases", {}).get(nom) is not None:
                self.cases[nom].setState_(1 if oui else 0)

    def _bouton(self, cadre, titre, action, bords):
        b = NSButton.alloc().initWithFrame_(cadre)
        b.setTitle_(titre)
        b.setBezelStyle_(1)
        b.setTarget_(self.cible)
        b.setAction_(action)
        b.setAutoresizingMask_(bords)
        try:
            objc.lookUpClass("NSGlassEffectView")
            b.setBezelStyle_(16)  # bouton de verre, à partir de macOS 26
        except objc.error:
            pass
        return b

    def _champ(self, cadre, taille, couleur=None, graisse=0.0):
        t = NSTextField.alloc().initWithFrame_(cadre)
        t.setEditable_(False)
        t.setSelectable_(False)
        t.setBezeled_(False)
        t.setDrawsBackground_(False)
        t.setTextColor_(couleur or NSColor.labelColor())
        t.setFont_(NSFont.systemFontOfSize_weight_(taille, graisse))
        return t

    @staticmethod
    def _verre(cadre, rayon, teinte=0.12):
        """Le fond Liquid Glass de macOS, un peu teinté pour que le texte reste lisible sur n'importe quoi. Avant macOS 26, un flou classique."""
        try:
            v = objc.lookUpClass("NSGlassEffectView").alloc().initWithFrame_(cadre)
            v.setCornerRadius_(rayon)
            v.setTintColor_(NSColor.windowBackgroundColor().colorWithAlphaComponent_(teinte))
        except (objc.error, AttributeError):
            v = NSVisualEffectView.alloc().initWithFrame_(cadre)
            v.setMaterial_(6)
            v.setBlendingMode_(0)  # laisse voir ce qui est derrière la fenêtre
            v.setState_(1)
            v.setWantsLayer_(True)
            v.layer().setCornerRadius_(rayon)
            v.layer().setMasksToBounds_(True)
        v.setAutoresizingMask_(2 | 16)
        return v

    def _fenetre(self):
        l, h = 460, 560
        # 1 titre, 2 fermer, 4 réduire, 8 redimensionner, 32768 : le verre passe aussi sous la barre de titre
        f = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, l, h + 40), 1 | 2 | 4 | 8 | 32768, NSBackingStoreBuffered, False)
        f.setTitlebarAppearsTransparent_(True)
        f.setOpaque_(False)
        f.setBackgroundColor_(NSColor.clearColor())
        f.setMovableByWindowBackground_(True)
        f.setTitle_("Pistache")
        f.setReleasedWhenClosed_(False)
        f.setDelegate_(self.cible)
        f.setMinSize_((400, 360))
        v = f.contentView()
        v.addSubview_(self._verre(NSMakeRect(0, 0, l, h + 40), 26))
        # masques : 2 largeur variable, 16 hauteur variable, 1 marge gauche variable, 8 marge basse variable, 32 marge haute variable
        self.point = self._champ(NSMakeRect(18, h - 49, 24, 28), 20)
        self.point.setStringValue_("●")
        self.point.setAutoresizingMask_(8)
        self.titre = self._champ(NSMakeRect(44, h - 48, l - 64, 26), 18, graisse=0.3)
        self.titre.setAutoresizingMask_(2 | 8)
        defile = NSScrollView.alloc().initWithFrame_(NSMakeRect(18, 100, l - 36, h - 166))
        defile.setAutoresizingMask_(2 | 16)
        defile.setHasVerticalScroller_(True)
        defile.setAutohidesScrollers_(True)
        defile.setDrawsBackground_(False)
        self.fil = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, l - 36, h - 166))
        self.fil.setEditable_(False)
        self.fil.setDrawsBackground_(False)
        self.fil.setAutoresizingMask_(2)
        self.fil.setVerticallyResizable_(True)
        self.fil.setMaxSize_((1e7, 1e7))
        self.fil.textContainer().setWidthTracksTextView_(True)
        defile.setDocumentView_(self.fil)
        pilule = self._verre(NSMakeRect(14, 54, l - 28, 36), 18, 0.25)  # le champ est une pastille de verre
        pilule.setAutoresizingMask_(2 | 32)
        self.saisie = NSTextField.alloc().initWithFrame_(NSMakeRect(28, 62, l - 56, 20))
        self.saisie.setBordered_(False)
        self.saisie.setBezeled_(False)
        self.saisie.setDrawsBackground_(False)
        self.saisie.setFocusRingType_(1)
        self.saisie.setPlaceholderString_("Tu peux aussi écrire ici, puis Entrée")
        self.saisie.setFont_(NSFont.systemFontOfSize_(14))
        self.saisie.setAutoresizingMask_(2 | 32)
        self.saisie.setTarget_(self.cible)
        self.saisie.setAction_("envoyer:")
        self.saisie.cell().setSendsActionOnEndEditing_(False)
        self.bouton_micro = self._bouton(NSMakeRect(12, 14, 172, 32), "Couper le micro", "micro:", 32)
        fiche = self._bouton(NSMakeRect(190, 14, 132, 32), "Réglages…", "reglages:", 32)
        quitter = self._bouton(NSMakeRect(l - 132, 14, 120, 32), "Quitter", "quitter:", 1 | 32)
        for x in (self.point, self.titre, defile, pilule, self.saisie, self.bouton_micro, fiche, quitter):
            v.addSubview_(x)
        f.setInitialFirstResponder_(self.saisie)  # on ouvre la fenêtre, on tape : pas de clic
        f.makeFirstResponder_(self.saisie)
        f.center()
        f.setFrameAutosaveName_("Conversation")
        self.fen = f

    def _panneau(self, cadre, couleur):
        p = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(cadre, 128, NSBackingStoreBuffered, False)  # 128 : ne prend jamais la main
        p.setLevel_(25)
        p.setOpaque_(False)
        p.setHidesOnDeactivate_(False)
        p.setReleasedWhenClosed_(False)
        p.setIgnoresMouseEvents_(True)
        p.setBackgroundColor_(NSColor.clearColor())
        p.setCollectionBehavior_(1 | 256)  # sur tous les bureaux et par-dessus le plein écran
        p.contentView().setWantsLayer_(True)
        p.contentView().layer().setBackgroundColor_(couleur.CGColor())
        return p

    def _bandeau(self):
        self.bandeau = self._panneau(NSMakeRect(0, 0, 700, 64), NSColor.clearColor())
        self.bandeau.contentView().addSubview_(self._verre(NSMakeRect(0, 0, 700, 64), 22, 0.5))
        voile = NSBox.alloc().initWithFrame_(NSMakeRect(0, 0, 700, 64))  # le verre seul est trop clair sur des photos
        voile.setBoxType_(4)
        voile.setBorderWidth_(0)
        voile.setCornerRadius_(22)
        voile.setFillColor_(NSColor.windowBackgroundColor().colorWithAlphaComponent_(0.4))
        voile.setAutoresizingMask_(2 | 16)
        self.bandeau.contentView().addSubview_(voile)
        self.croix = self._panneau(NSMakeRect(0, 0, 30, 30), NSColor.clearColor())  # à part : la carte laisse passer les clics, la croix les reçoit
        self.croix.setIgnoresMouseEvents_(False)
        b = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, 30, 30))
        b.setBordered_(False)
        b.setImage_(NSImage.imageWithSystemSymbolName_accessibilityDescription_("xmark.circle.fill", "Fermer la réponse"))
        b.setSymbolConfiguration_(NSImageSymbolConfiguration.configurationWithPointSize_weight_(19, 0.2))
        b.setContentTintColor_(NSColor.secondaryLabelColor())
        b.setTarget_(self.cible)
        b.setAction_("fermerCarte:")
        self.croix.contentView().addSubview_(b)
        self.bandeau_etat = self._champ(NSMakeRect(22, 40, 650, 18), 12, NSColor.systemGreenColor(), 0.3)
        self.bandeau_texte = self._champ(NSMakeRect(22, 10, 650, 24), 19, NSColor.labelColor(), 0.2)
        self.bandeau_texte.setUsesSingleLineMode_(False)
        self.bandeau_texte.cell().setWraps_(True)
        self.bandeau_texte.cell().setLineBreakMode_(0)  # à la ligne entre les mots
        for t in (self.bandeau_etat, self.bandeau_texte):
            self.bandeau.contentView().addSubview_(t)
        self._ajuste("")

    def _ajuste(self, texte):
        """La carte grandit avec la réponse, jusqu'aux deux tiers de l'écran. Les très longs textes sont écrits plus petit."""
        e = NSScreen.mainScreen().visibleFrame()
        l, maxi = min(760, e.size.width - 80), e.size.height * 0.66
        self.bandeau_texte.setStringValue_(texte)
        for taille in (19, 17, 15, 13):
            self.bandeau_texte.setFont_(NSFont.systemFontOfSize_weight_(taille, 0.1))
            h = self.bandeau_texte.cell().cellSizeForBounds_(NSMakeRect(0, 0, l - 44, 100000)).height + 4 if texte else 0
            if h <= maxi - 48:
                break
        h = min(h, maxi - 48)
        self.bandeau.setFrame_display_(NSMakeRect(e.origin.x + (e.size.width - l) / 2, e.origin.y + 16, l, h + (48 if texte else 34)), True)
        self.bandeau_texte.setFrame_(NSMakeRect(22, 12, l - 44, h))
        self.bandeau_etat.setFrame_(NSMakeRect(22, h + (22 if texte else 8), l - 88, 18))
        c = self.bandeau.frame()
        self.croix.setFrameOrigin_((c.origin.x + c.size.width - 38, c.origin.y + c.size.height - 36))
        self.croix.orderFrontRegardless() if self.a_lire and self.bandeau.isVisible() else self.croix.orderOut_(None)

    # ------------------------------------------------------------ ce que l'assistante affiche (depuis n'importe quel fil)
    def etat(self, nom):
        if nom != self.etat_:
            self.etat_ = nom
            AppHelper.callAfter(self._etat, nom)

    def _etat(self, nom):
        if not self.micro_actif and nom in ("ecoute", "veille", "coupe"):
            nom = "coupe"
        texte, symbole, couleur = ETATS[nom]
        if nom == "parle" and not self.micro_actif:
            texte = "Je parle"
        c = getattr(NSColor, COULEURS[couleur])()
        self.titre.setStringValue_(texte)
        self.point.setTextColor_(c)
        self.bandeau_etat.setStringValue_(texte + ("   ·   « cache la réponse » pour fermer" if self.a_lire and nom in DISCRETS | {"ecoute"} else ""))
        self.bandeau_etat.setTextColor_(c)
        image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbole, "Pistache : " + texte)
        if image is not None:
            self.barre.button().setImage_(image)
        else:
            self.barre.button().setTitle_("Pistache")
        if nom in DISCRETS and not self.a_lire:
            self.bandeau.orderOut_(None)
            self.croix.orderOut_(None)
        else:
            self.bandeau.orderFrontRegardless()
            self.croix.orderFrontRegardless() if self.a_lire else self.croix.orderOut_(None)

    def message(self, texte, elle_repond, en_cours=False):
        AppHelper.callAfter(self._message, str(texte), bool(elle_repond), bool(en_cours))

    def _message(self, texte, reponse, en_cours):
        if reponse and self.messages and self.messages[-1][2]:  # la suite, ou la version définitive, de ce qui s'écrivait
            self.messages[-1] = (texte, reponse, en_cours)
        else:
            self.messages.append((texte, reponse, en_cours))
        self.messages = self.messages[-40:]  # en mémoire vive seulement
        self.a_lire = reponse and len(texte) > 80  # une vraie réponse reste affichée jusqu'à la demande suivante
        self.numero += 1
        self._ajuste(texte)
        if self.a_lire:
            AppHelper.callLater(240, self._oubli_reponse, self.numero)
        fond = self.fil.textStorage()
        fond.deleteCharactersInRange_(NSMakeRange(0, fond.length()))
        for t, r, _ in self.messages:
            fond.appendAttributedString_(NSAttributedString.alloc().initWithString_attributes_(
                ("Pistache\n" if r else "Toi\n"), {NSFontAttributeName: NSFont.systemFontOfSize_weight_(11, 0.3), NSForegroundColorAttributeName: NSColor.secondaryLabelColor()}))
            fond.appendAttributedString_(NSAttributedString.alloc().initWithString_attributes_(
                t + "\n\n", {NSFontAttributeName: NSFont.systemFontOfSize_(15), NSForegroundColorAttributeName: NSColor.labelColor()}))
        self.fil.scrollRangeToVisible_(NSMakeRange(fond.length(), 0))

    def _oubli_reponse(self, numero):
        if numero == self.numero:
            self._reponse(False)

    def reponse(self, montre):
        AppHelper.callAfter(self._reponse, montre)

    def _reponse(self, montre):
        derniere = next((t for t, r, _ in reversed(self.messages) if r), "")
        self.a_lire = bool(montre and derniere)
        self._ajuste(derniere if self.a_lire else "")
        self.numero += 1
        self._etat(self.etat_)

    def demande_identifiants(self, site):
        """Une seule fois par site, quand macOS n'a rien : (identifiant, mot de passe) tapés dans une fenêtre protégée, ou None. À appeler hors du fil principal."""
        boite, pret = [], threading.Event()

        def montre():
            try:
                a = NSAlert.alloc().init()
                a.setMessageText_(f"Me connecter à {site}")
                a.setInformativeText_("Je le garde dans le trousseau de ce Mac et je le remplirai toute seule les prochaines fois. Il n'est jamais lu à voix haute ni montré à l'IA.")
                a.addButtonWithTitle_("Garder et me connecter")
                a.addButtonWithTitle_("Annuler")
                vue = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 320, 64))
                nom = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 36, 320, 26))
                nom.setPlaceholderString_("Identifiant ou adresse mail")
                mdp = NSSecureTextField.alloc().initWithFrame_(NSMakeRect(0, 2, 320, 26))
                mdp.setPlaceholderString_("Mot de passe")
                nom.setNextKeyView_(mdp)
                vue.addSubview_(nom)
                vue.addSubview_(mdp)
                a.setAccessoryView_(vue)
                a.window().setInitialFirstResponder_(nom)
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
                if a.runModal() == 1000 and mdp.stringValue():
                    boite.append((str(nom.stringValue()).strip(), str(mdp.stringValue())))
                mdp.setStringValue_("")
            finally:
                pret.set()
        AppHelper.callAfter(montre)
        pret.wait(180)
        return boite[0] if boite else None

    def isole(self, oui, version=""):
        """Écrit sous le titre de la fenêtre si l'IA est coupée d'Internet par macOS."""
        AppHelper.callAfter(self.fen.setSubtitle_, f"Version {version} · " + ("100 % sur ce Mac" if oui else "hors ligne, sans verrou macOS"))

    def progres(self, texte):
        """Étape en cours d'une longue demande, dans la carte seulement."""
        if texte:
            AppHelper.callAfter(self._ajuste, str(texte) + "…")

    def efface(self):
        AppHelper.callAfter(self._efface)

    def _efface(self):
        self.messages, self.a_lire = [], False
        self.fil.setString_("")
        self._ajuste("")

    def numeros(self, elements):
        AppHelper.callAfter(self._numeros, [(e["id"], e["pos"]) for e in elements if e.get("pos")])

    def _numeros(self, liste):
        for p in self.pastilles:
            p.orderOut_(None)
        self.pastilles = []
        haut = hauteur_principale()
        for n, (x, y) in liste[:200]:
            l = 14 + 9 * len(str(n))
            p = self._panneau(NSMakeRect(x - 4, haut - y - 16, l, 20), NSColor.colorWithCalibratedRed_green_blue_alpha_(0.05, 0.3, 0.75, 0.95))
            p.contentView().layer().setCornerRadius_(6)
            t = self._champ(NSMakeRect(3, 0, l, 19), 13, NSColor.whiteColor(), 0.3)
            t.setStringValue_(str(n))
            p.contentView().addSubview_(t)
            p.orderFrontRegardless()
            self.pastilles.append(p)

    # ------------------------------------------------------------ réglages
    def montre(self):
        self.fen.makeKeyAndOrderFront_(None)
        self.fen.makeFirstResponder_(self.saisie)
        self.app.activateIgnoringOtherApps_(True)

    def masque(self):
        """Range la conversation et la carte. Pistache écoute toujours : le point orange de macOS et l'icône du haut le montrent."""
        self.fen.orderOut_(None)
        self._reponse(False)
        if self.avant is not None and self.app.isActive():
            self.avant.activateWithOptions_(0)  # rend la main à ce qu'elle faisait

    def visible(self, oui=None):
        """Montre, masque, ou bascule. Depuis n'importe quel fil."""
        AppHelper.callAfter(lambda: self.montre() if (oui if oui is not None else not self.fen.isVisible()) else self.masque())

    def _raccourci(self):
        """⌃⌥⌘P partout dans macOS, même Pistache masquée. Enregistré auprès de macOS : elle ne reçoit que ce raccourci-là, jamais les autres touches."""
        try:
            c = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")

            class Quoi(ctypes.Structure):
                _fields_ = [("classe", ctypes.c_uint32), ("genre", ctypes.c_uint32)]
            Rappel = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
            self._rappel = Rappel(lambda *_: (self.visible(), 0)[1])
            c.GetApplicationEventTarget.restype = ctypes.c_void_p
            c.InstallEventHandler.argtypes = [ctypes.c_void_p, Rappel, ctypes.c_ulong, ctypes.POINTER(Quoi), ctypes.c_void_p, ctypes.c_void_p]
            c.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, Quoi, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
            cible, self._cle = c.GetApplicationEventTarget(), ctypes.c_void_p()
            c.InstallEventHandler(cible, self._rappel, 1, ctypes.byref(Quoi(0x6B657962, 5)), None, None)  # clavier, raccourci enfoncé
            return c.RegisterEventHotKey(35, 0x0100 | 0x0800 | 0x1000, Quoi(0x50495354, 1), cible, 0, ctypes.byref(self._cle)) == 0
        except (OSError, AttributeError):
            return False

    def montre_reglages(self):
        """Une seule fenêtre : trois cases, et ce dont elle se souvient, à lire ou à corriger."""
        if getattr(self, "fen_reglages", None) is None:
            l, h = 500, 560
            f = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, l, h), 1 | 2 | 8, NSBackingStoreBuffered, False)
            f.setTitle_("Réglages de Pistache")
            f.setReleasedWhenClosed_(False)
            f.setMinSize_((440, 480))
            v, self.cases = f.contentView(), {}
            for i, (nom, titre, action) in enumerate((("voix", "Me répondre à voix haute", "voix:"), ("connexion", "S'ouvrir au démarrage du Mac", "connexion:"),
                                                      ("fichiers", "Mettre des fichiers à la corbeille, en demandant avant", "fichiers:"))):
                c = NSButton.alloc().initWithFrame_(NSMakeRect(20, h - 44 - 28 * i, l - 40, 22))
                c.setButtonType_(3)  # case à cocher
                c.setTitle_(titre)
                c.setFont_(NSFont.systemFontOfSize_(14))
                c.setTarget_(self.cible)
                c.setAction_(action)
                c.setAutoresizingMask_(2 | 8)
                self.cases[nom] = c
                v.addSubview_(c)

            def zone(titre, y, haut, modifiable, bords):
                t = self._champ(NSMakeRect(20, y + haut + 4, l - 40, 20), 13, graisse=0.3)
                t.setStringValue_(titre)
                t.setAutoresizingMask_(2 | 8 if bords & 16 else 2 | 32)
                d = NSScrollView.alloc().initWithFrame_(NSMakeRect(20, y, l - 40, haut))
                d.setAutoresizingMask_(bords)
                d.setHasVerticalScroller_(True)
                d.setBorderType_(1)
                x = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, l - 40, haut))
                x.setFont_(NSFont.systemFontOfSize_(14))
                x.setRichText_(False)
                x.setEditable_(modifiable)
                x.setAutoresizingMask_(2)
                x.setVerticallyResizable_(True)
                x.setMaxSize_((1e7, 1e7))
                x.setTextContainerInset_((6, 6))
                x.setAccessibilityLabel_(titre)
                d.setDocumentView_(x)
                v.addSubview_(t)
                v.addSubview_(d)
                return x
            self.texte_souvenirs = zone("Ce dont je me souviens (une chose par ligne, tu peux corriger)", 262, 160, True, 2 | 16)
            self.texte_conversation = zone("Notre conversation (oubliée quand Pistache se ferme)", 62, 166, False, 2 | 32)
            for x, larg, titre, action, bords in ((14, 112, "Me présenter…", "presenter:", 32), (128, 104, "Actualiser", "relireReglages:", 32), (234, 134, "Oublier l'échange", "oublier:", 32), (l - 128, 114, "Enregistrer", "garderReglages:", 1 | 32)):
                v.addSubview_(self._bouton(NSMakeRect(x, 14, larg, 32), titre, action, bords))
            f.center()
            self.fen_reglages = f
        self.relit_reglages()
        self.fen_reglages.makeKeyAndOrderFront_(None)
        self.app.activateIgnoringOtherApps_(True)

    def relit_reglages(self):
        if getattr(self, "fen_reglages", None) is None:
            return
        self._coche_reglages()
        self.souvenirs_vus = self.lit_souvenirs()
        self.texte_souvenirs.setString_(self.souvenirs_vus)
        self.texte_conversation.setString_(self.lit_conversation() or "Rien pour l'instant.")

    def garde_reglages(self):
        self.ecrit_souvenirs(reunit(self.souvenirs_vus, str(self.texte_souvenirs.string()), self.lit_souvenirs()))
        self.fen_reglages.orderOut_(None)

    def ouvre_reglages(self):
        AppHelper.callAfter(self.montre_reglages)

    def bascule_fichiers(self):
        from verrou import permet_suppression
        self.conf["fichiers"] = not self.conf.get("fichiers")
        permet_suppression(self.conf["fichiers"])
        self.sauve()
        self._coche_reglages()

    # ------------------------------------------------------------ se présenter
    def presente(self):
        """Une petite fiche à remplir une fois. Elle reste sur ce Mac."""
        if getattr(self, "fiche", None) is None:
            l, h = 480, 420
            f = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, l, h), 1 | 2 | 8, NSBackingStoreBuffered, False)
            f.setTitle_("Me présenter à Pistache")
            f.setReleasedWhenClosed_(False)
            f.setMinSize_((400, 320))
            v = f.contentView()
            aide = self._champ(NSMakeRect(20, h - 66, l - 40, 50), 13, NSColor.secondaryLabelColor())
            aide.setUsesSingleLineMode_(False)
            aide.cell().setWraps_(True)
            aide.setStringValue_("Pistache s'en sert pour mieux t'aider. Remplis ce que tu veux. Ça reste sur ce Mac. N'y mets pas de noms de patients ni de mots de passe.")
            aide.setAutoresizingMask_(2 | 8)
            d = NSScrollView.alloc().initWithFrame_(NSMakeRect(20, 60, l - 40, h - 136))
            d.setAutoresizingMask_(2 | 16)
            d.setHasVerticalScroller_(True)
            d.setBorderType_(1)
            t = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, l - 40, h - 136))
            t.setFont_(NSFont.systemFontOfSize_(15))
            t.setRichText_(False)
            t.setAutoresizingMask_(2)
            t.setVerticallyResizable_(True)
            t.setMaxSize_((1e7, 1e7))
            t.setTextContainerInset_((6, 8))
            d.setDocumentView_(t)
            b = self._bouton(NSMakeRect(l - 150, 14, 134, 32), "Enregistrer", "garderFiche:", 1 | 32)
            b.setKeyEquivalent_("s")
            b.setKeyEquivalentModifierMask_(1 << 20)
            for x in (aide, d, b):
                v.addSubview_(x)
            f.center()
            self.fiche, self.fiche_texte = f, t
        self.fiche_texte.setString_(self.lit_fiche())
        self.fiche.makeKeyAndOrderFront_(None)
        self.app.activateIgnoringOtherApps_(True)

    def ouvre_fiche(self):
        AppHelper.callAfter(self.presente)

    def garde_fiche(self):
        self.ecrit_fiche(str(self.fiche_texte.string()))
        self.fiche.orderOut_(None)

    def bascule_micro(self, actif):
        self.micro_actif = actif

        def fait():
            self.a_micro(actif)
            AppHelper.callAfter(affiche)

        def affiche():
            self.bouton_micro.setTitle_("Couper le micro" if actif else "Rallumer le micro")
            self._coche_reglages()
            self.etat_ = "veille" if actif else "coupe"
            self._etat(self.etat_)

        threading.Thread(target=fait, daemon=True).start()

    def bascule_voix(self):
        self.conf["voix"] = not self.conf["voix"]
        self.sauve()
        AppHelper.callAfter(self._coche_reglages)

    @staticmethod
    def _service():
        try:
            objc.loadBundle("ServiceManagement", {}, bundle_path="/System/Library/Frameworks/ServiceManagement.framework")
            return objc.lookUpClass("SMAppService").mainAppService()
        except Exception:
            return None

    def _connexion_active(self):
        s = self._service()
        return s is not None and s.status() == 1

    def bascule_connexion(self):
        s, actif = self._service(), self._connexion_active()
        if s is not None:
            try:
                s.unregisterAndReturnError_(None) if actif else s.registerAndReturnError_(None)
            except Exception:
                pass
        self._coche_reglages()
        if self._connexion_active() == actif:
            self._message("macOS n'a pas accepté ce réglage. Tu peux le faire dans Réglages Système, Général, Ouverture.", True, False)

    # ------------------------------------------------------------ partir
    def quitter(self, raison="", apres=None):
        """Ferme le micro et le moteur, puis termine le programme. Rien ne peut l'en empêcher plus de quatre secondes."""
        if self.fini:
            return
        self.fini, self.raison = True, raison

        def fin():
            t = threading.Thread(target=self.a_la_fin, daemon=True)
            t.start()
            t.join(4)
            if apres:
                try:
                    apres()
                except Exception:
                    pass
            os._exit(0)

        AppHelper.callAfter(self._cache_tout)
        threading.Thread(target=fin, daemon=False).start()

    def _cache_tout(self):
        self._numeros([])
        self.bandeau.orderOut_(None)
        self.croix.orderOut_(None)
        self.fen.orderOut_(None)
        NSStatusBar.systemStatusBar().removeStatusItem_(self.barre)

    def desinstaller(self):
        a = NSAlert.alloc().init()
        a.setMessageText_("Désinstaller Pistache ?")
        a.setInformativeText_("L'application et ce qu'elle a retenu vont dans la corbeille. Ses autorisations sont effacées.")
        a.addButtonWithTitle_("Désinstaller")
        a.addButtonWithTitle_("Annuler")
        a.setShowsSuppressionButton_(True)
        a.suppressionButton().setTitle_("Supprimer aussi ses modèles d'IA du cache Hugging Face")
        if a.runModal() != 1000:
            return
        avec_modeles = a.suppressionButton().state() == 1

        def apres():
            if self._connexion_active():
                self._service().unregisterAndReturnError_(None)
            self.a_desinstaller(avec_modeles)
            subprocess.run(["/usr/bin/tccutil", "reset", "All", "local.pistache"], capture_output=True, timeout=10)
            chemin = NSBundle.mainBundle().bundlePath()
            if str(chemin).endswith("Pistache.app"):
                NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(NSURL.fileURLWithPath_(chemin), None, None)

        self.quitter("désinstallation", apres)


def lance_application():
    NSApplication.sharedApplication().run()
