"""Pistache : assistante vocale locale pour macOS. Aucune connexion Internet n'est utilisée ici."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["HF_HUB_OFFLINE"] = "1"  # interdit tout téléchargement pendant l'utilisation
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["NUMBA_CACHE_DIR"] = os.path.expanduser("~/Library/Caches/Pistache")  # rien ne s'écrit jamais dans l'application signée

import faulthandler
import json
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
import traceback
from collections import deque

import numpy as np
import sounddevice as sd
import ApplicationServices as AS

import reseau
import coeur
import courrier
import gestes
import mots
import savoir
import tableau
import verrou
import vue
import web
import voyages
from coeur import Interrompu, norm
from interface import Interface, lance_application
from mac import Mac, attr
from moteur import Moteur
from oreille import FENETRE, TRAME, Decoupeur
from tableau import Souci
from verrou import EnvoiRefuse

DONNEES = os.environ.get("PISTACHE_DONNEES") or os.path.expanduser("~/Library/Application Support/Pistache")
VERSION = "4.3.1"
CONF = {"nom": "Pistache", "voix": False, "pointeur": True, "silence": 0.6, "corrections": {}, "memoire_gb": None, "version": 6}
REPONSE = 10  # secondes laissées pour parler après « Pistache » tout seul


def charge_config():
    try:
        with open(os.path.join(DONNEES, "config.json"), encoding="utf-8") as f:
            lu = json.load(f)
        if lu.get("version") != 6:  # réglages d'une version précédente : on ne garde que ses mots à elle
            lu = {k: lu[k] for k in ("corrections",) if k in lu}
        lu.pop("fichiers", None)
        CONF.update(lu)
    except (FileNotFoundError, ValueError):
        pass


def sauve_config():
    os.makedirs(DONNEES, exist_ok=True)
    with open(os.path.join(DONNEES, "config.json"), "w", encoding="utf-8") as f:
        json.dump(CONF, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- micro et transcription
class Oreille:
    """Deux oreilles. La petite (Whisper base, 74 millions de paramètres) guette « Pistache » et « stop ». Tant qu'elle n'a rien reconnu, la grande ne transcrit rien.
    La grande (Cohere Transcribe 2) écrit la phrase. L'orthographe des noms propres vient ensuite de ses applications, de ses correspondants et de l'écran."""

    def __init__(self, applis, noms=lambda: ()):
        from silero_vad_lite import SileroVAD
        import mlx.core as mx
        sys.path.append(os.path.join(DONNEES, "bibliotheque"))  # après les bibliothèques scellées dans l'application, qui restent prioritaires
        from mlx_audio.stt.utils import load_model
        self.mx, self.applis, self.noms, self.a_l_avance, self.appelle = mx, applis, noms, lambda: None, lambda bruit: None
        self.eveil, self.attendue = None, 0  # (phrase, trame, son nom est au milieu du bruit)
        self.guet, self.modele = load_model(os.path.join(DONNEES, "modeles", "guet")), load_model(os.path.join(DONNEES, "modeles", "voix"))
        self.vad = SileroVAD(16000)
        self.trames, self.evenements = queue.Queue(), queue.Queue()
        self.verrou, self.coupe_ = threading.Lock(), Decoupeur(silence=CONF["silence"])
        self.sourde, self.actif, self.flux, self.muet, self.brouillon = False, True, None, 0, (None, "")
        self.recentes, self.prise = deque(maxlen=62), threading.RLock()  # deux secondes de son, pour entendre « stop » pendant qu'elle parle
        blanc = [np.zeros(TRAME, "float32")] * 32
        self._guette(blanc)
        self._texte(blanc)  # premier calcul à blanc : la première phrase sera aussi rapide que les autres
        threading.Thread(target=self._decoupe, daemon=True).start()
        self._reouvre()

    def _ouvre(self):
        def rappel(donnees, n, t, statut):
            if not self.sourde:
                self.trames.put(donnees[:, 0].copy())
        self.flux = sd.InputStream(samplerate=16000, channels=1, dtype="float32", blocksize=TRAME, callback=rappel)
        self.flux.start()

    def _ferme(self):
        flux, self.flux = self.flux, None
        if flux:
            try:
                flux.abort()
                flux.close()
            except Exception:
                pass

    def micro(self, actif):
        """Éteint vraiment le micro : le point orange de macOS disparaît."""
        with self.prise:
            self.actif = actif
            self._ferme()
            self.muet = 0
            self.recentes.clear()
            self.vider()
            if actif:
                self._reouvre()

    def _reouvre(self):
        """Casque débranché, réveil du Mac : on reprend le micro disponible."""
        with self.prise:
            if not self.actif:
                return
            self._ferme()
            try:
                sd._terminate()
                sd._initialize()
                self._ouvre()
            except Exception:
                self.flux = None

    def _decoupe(self):
        while True:
            try:
                t = self.trames.get(timeout=2)
            except queue.Empty:
                with self.verrou:
                    self.coupe_.vide()
                if self.actif and not self.sourde:
                    self.muet += 62  # aucun micro : au bout de dix secondes, elle le dit
                if self.actif and not self.sourde:  # deux secondes sans une seule trame : le micro est mort, même s'il se dit ouvert
                    self._reouvre()
                continue
            if len(t) != TRAME:
                continue
            self.muet = 0 if np.any(t) else self.muet + 1
            self.recentes.append(t)
            if self.muet and self.muet % 100 == 0:
                self._reouvre()  # l'autorisation du micro vient peut-être d'être donnée
            score = self.vad.process(t.tobytes())
            with self.verrou:
                evt = self.coupe_.avance(t, score > self.coupe_.seuil())
            if evt:
                self.evenements.put(evt)

    def vider(self):
        for q in (self.trames, self.evenements):
            while not q.empty():
                try:
                    q.get_nowait()
                except queue.Empty:
                    break
        with self.verrou:
            self.coupe_.vide()

    def _guette(self, trames):
        """Transcription légère, seulement pour reconnaître son nom ou « stop »."""
        r = self.guet.generate(np.concatenate(trames), language="fr", temperature=0.0, condition_on_previous_text=False, initial_prompt=f"{CONF['nom']}, ouvre Safari.", verbose=None, sample_len=40)
        return r.text.strip()

    def _texte(self, trames):
        connus = list(self.noms())
        r = self.modele.generate(np.concatenate(trames), language="fr", max_tokens=min(400, 40 + len(trames) // 4)).text.strip()
        if coeur.radote(r):  # un souffle ou un bruit : le modèle répète le même mot
            return ""
        return coeur.corrige(coeur.noms_propres(r, connus), CONF["corrections"])

    def par_dessus(self):
        """Ce qui vient d'être entendu pendant qu'elle parle."""
        trames = list(self.recentes)
        return self._guette(trames) if len(trames) > 15 else ""

    def _reveillee(self, numero, debut, milieu=False):
        """Son nom vient d'être dit. L'écran le montre et la page est lue pendant qu'elle finit sa phrase."""
        self.eveil = (numero, debut, milieu)
        with self.verrou:
            self.coupe_.eveille(numero, debut)
        self.a_l_avance()
        self.appelle(debut > 0)

    def appelee(self):
        """Son nom a été entendu par-dessus sa propre voix : la phrase en cours est pour elle, même si elle ne commence pas par « Pistache »."""
        with self.verrou:
            n = len(self.coupe_.phrase)
            if n:
                self.eveil = (self.coupe_.numero, max(0, n - len(self.recentes)), True)
                self.coupe_.eveille(*self.eveil[:2])
        if not n:
            self.attendue = time.time()

    def _entend(self, trames, libre, ou=(0, [0])):
        """La phrase, ou "" si personne ne s'adresse à elle. `libre` : elle vient de poser une question, ou c'est une dictée."""
        if libre:
            return self._texte(trames)
        numero, debuts = ou
        if time.time() - self.attendue < 4:
            self.eveil, self.attendue = (numero, 0, True), 0
        if not self.eveil or self.eveil[0] != numero:
            for d in debuts[-4:]:
                t = self._guette(trames[d:d + FENETRE])
                if coeur.est_stop(t) and d == debuts[-1]:
                    return t
                if coeur.reveil(t, CONF["nom"])[0]:
                    self._reveillee(numero, d)
                    break
            else:
                return ""
        _, d, milieu = self.eveil
        t = self._texte(trames[d:])
        if milieu:
            return f"{CONF['nom']}, {coeur.apres_nom(t, CONF['nom'])}"
        if t and not coeur.reveil(t, CONF["nom"])[0]:  # la grande a écorché son nom (« Prise sache, ouvre… ») : on remet le bon
            t = f"{CONF['nom']}, {coeur.sans_nom_ecorche(t, CONF['nom'])}"
        return t or CONF["nom"]

    def phrase(self, delai=None, dictee=False, libre=False):
        """Attend une phrase qui lui est adressée. Si elle s'arrête au milieu (« …et regarde les ») ou juste après son nom, attend la suite."""
        texte = self._phrase(delai, dictee, libre)
        for _ in range(3):
            seul = not norm(coeur.reveil(texte, CONF["nom"])[1]) and not libre
            if not texte or dictee or not (seul or coeur.en_suspens(texte)):
                break
            limite = time.time() + (0.9 if seul else 2.2)
            while time.time() < limite and self.evenements.empty() and not self.coupe_.phrase:
                time.sleep(0.03)
            suite = self._phrase(12 if self.coupe_.phrase or not self.evenements.empty() else 0, dictee, True)
            if not suite:
                break
            texte = re.sub(r"[\s.…]+$", "", texte) + " " + suite[:1].lower() + suite[1:]
        return texte

    def _phrase(self, delai=None, dictee=False, libre=False):
        """Un ordre simple et complet est rendu dès la première petite pause."""
        fin = None if delai is None else time.time() + delai
        while True:
            try:
                reste = None if fin is None else max(0, fin - time.time())
                genre, version, trames, ou = self.evenements.get(timeout=reste) if reste != 0 else self.evenements.get_nowait()
            except queue.Empty:
                return ""
            if genre in ("guet", "milieu"):
                if not (libre or dictee) and self.evenements.qsize() < 3 and (not self.eveil or self.eveil[0] != ou[0]):
                    t = self._guette(trames)
                    if (coeur.reveil(t, CONF["nom"])[0] if genre == "guet" else coeur.appel_au_milieu(t, CONF["nom"])):
                        self._reveillee(*ou, genre == "milieu")
                continue
            if genre == "essai":
                if not self.evenements.empty():
                    continue  # déjà dépassé
                texte = self._entend(trames, libre or dictee, ou)
                self.brouillon = (version, texte)
                if not dictee and texte and coeur.est_rapide(texte, self.applis()):
                    with self.verrou:
                        if self.coupe_.accepte(version):
                            return texte
                continue
            texte = self.brouillon[1] if self.brouillon[0] == version else self._entend(trames, libre or dictee, ou)
            if texte or fin is None or time.time() >= fin:
                return texte  # sinon ça ne la concernait pas : elle continue d'attendre


# ---------------------------------------------------------------- voix
class Voix:
    """Parle phrase par phrase, et se tait dès qu'on le lui demande."""
    forcee = False

    def __init__(self):
        self.file, self.proc, self.voix, self.occupee, self.dit = queue.Queue(), None, self._francaise(), threading.Event(), ""
        threading.Thread(target=self._parle, daemon=True).start()

    @staticmethod
    def _francaise():
        try:
            lignes = subprocess.run(["/usr/bin/say", "-v", "?"], capture_output=True, text=True, timeout=10).stdout.splitlines()
        except (OSError, subprocess.TimeoutExpired):
            return None
        fr = [l.split("fr_FR")[0].strip() for l in lignes if "fr_FR" in l]
        rang = lambda v: (0 if re.search("premium", v, re.I) else 1 if re.search("enhanced|optimis|amélior", v, re.I) else 2,
                          next((i for i, n in enumerate(("Audrey", "Aurélie", "Marie", "Thomas")) if v.startswith(n)), 9))
        return min(fr, key=rang) if fr else None

    def ajoute(self, texte):
        if (CONF["voix"] or self.forcee) and texte.strip():
            self.dit = (self.dit if self.occupee.is_set() else "") + " " + texte
            self.occupee.set()
            self.file.put(texte.strip())

    def _parle(self):
        while True:
            texte = self.file.get()
            try:
                self.proc = subprocess.Popen(["/usr/bin/say", *(["-v", self.voix] if self.voix else []), "-r", "190", "--", texte])
                self.proc.wait(timeout=90)
            except Exception:
                pass
            if self.file.empty():
                self.occupee.clear()

    def tais_toi(self):
        while not self.file.empty():
            try:
                self.file.get_nowait()
            except queue.Empty:
                break
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.occupee.clear()


class Texte(str):
    dite = False


class Tape(str):
    """Phrase écrite dans la fenêtre : toujours pour elle, sans dire son nom."""


# ---------------------------------------------------------------- l'assistante
class Pistache:
    cherche_ = ""  # dernière recherche : « ouvre le premier »
    coupe_son, charge, mots_, lexique, minuterie = False, {}, None, None, None

    dernier_defil = ("bas", 1)
    defile_fin = 0  # la page défile : jusqu'à cette heure, « remonte », « là c'est ça » se disent sans « Pistache »

    def __init__(self, ecran, mac):
        self.ecran, self.mac = ecran, mac
        self.vue_numeros, self.dictee, self.pause, self.en_attente = None, False, False, ""
        self.derniere, self.grille, self.pose = None, None, None
        self.voyage = (0, [], None)  # derniers trains lus : « et le moins cher ? » répond aussitôt
        self.memoire, self.ia, self.oreille = coeur.Memoire(), None, None
        self.souvenirs = coeur.Souvenirs(os.path.join(DONNEES, "souvenirs.txt"))
        self.fiche = coeur.Fiche(os.path.join(DONNEES, "fiche.txt"))
        mac.courrier.signature = self.fiche.signature
        ecran.lit_fiche, ecran.ecrit_fiche = self.fiche.champs, self.fiche.fusionne
        ecran.lit_souvenirs = lambda: "\n".join(self.souvenirs.liste)
        ecran.ecrit_souvenirs = self._range_souvenirs
        ecran.lit_conversation = lambda: "\n\n".join(f"Toi : {q}\nPistache : {r}" for q, r in self.memoire.anciens + self.memoire.echanges)
        ecran.oublie_conversation = self.memoire.oublie
        mac.oeil = lambda yeux, question, maxi=220: str(self.ia(vue.CONSIGNES, vue.message(yeux.image, question), self.veille, maxi=maxi)).strip()
        self.voix, self.tapees = Voix(), queue.Queue()
        self.vu, self.coupee_par_nom = 0, 0

    def _range_souvenirs(self, texte):
        """Ce qu'elle a corrigé elle-même dans les réglages."""
        self.souvenirs.liste = [" ".join(l.split())[:400] for l in texte.split("\n") if l.strip()]
        self.souvenirs._ecrit()

    # ------------------------------------------------------------ voir, rédiger, faire défiler
    def voir(self, question):
        self.memoire.sensible = True
        yeux = self.mac.voit(0)
        if yeux is None:
            if not vue.permise():
                vue.demande_permission()
                return "Pour voir l'écran, il me faut une autorisation de macOS : Réglages Système, Confidentialité et sécurité, Enregistrement de l'écran, puis active Pistache. L'image reste sur ce Mac, et je ne la garde pas."
            return "Je ne vois pas de fenêtre devant."
        self.ecran.etat("reflechit")
        lignes = " | ".join(yeux.lignes())
        lu = lignes if len(lignes) <= 2000 else lignes[:950] + " … " + lignes[-1050:]
        return self.mac.oeil(yeux, f"Application devant : {self.mac.appli().localizedName()}.\nTexte lu exactement par macOS dans cette image : {lu}\n\nElle demande : {question}")

    def rediger(self, consigne, chat=False):
        """Compose un texte à sa place, d'après ce qu'elle a devant elle, et le pose là où elle travaille. Rien n'est jamais envoyé."""
        m, c = self.mac, self.mac.courrier
        app = m.appli()
        devant = str(app.bundleIdentifier())
        self.memoire.sensible = True
        fenetre = m._fenetre()
        pose, source, reponse = m.dicter, "", bool(re.match(r"(repond|dis|ecris) ?(lui|leur|s)?\b", norm(consigne)))
        titre = attr(fenetre, "AXTitle") or ""
        if re.match(r"^reponds? (?:lui|leur)\b", norm(consigne)):
            reponse = True
            if re.search(verrou.TERMINAUX, devant.lower()):
                requete = coeur.requete_destinataire(consigne)
                if requete:
                    return "« " + requete + " »"
                proposition = self.voir("Rédige uniquement le message adressé par l’utilisateur à son interlocuteur. Ne joue pas le rôle de cet interlocuteur. Consigne : " + consigne)
                return "Je n’ai rien saisi dans le terminal. " + proposition
            chat = chat or (devant != "com.apple.MobileSMS" and bool(re.search(verrou.CHATS, devant.lower())))
            if not chat and devant not in ("com.apple.mail", "com.apple.MobileSMS"):
                return "Affiche le mail ou la discussion à laquelle répondre."
            if devant == "com.apple.mail" and c._sans_brouillon() is not None:
                return "Un brouillon est déjà ouvert. Affiche le message reçu pour que je prépare sa réponse."
        if chat:
            champ = m.champ_discussion()
            if champ is None:
                return "Je ne trouve pas la zone de discussion."
            initial = attr(champ, "AXValue")
            reponse = reponse or "reponse" in norm(consigne).split()
            pose = lambda t: m.ecrire_chat(t, (champ, initial, titre))
        elif devant == "com.apple.mail":
            if c._sans_brouillon() is None:
                l = c.lit_mail()
                source = f"Mail reçu de {l['de']}, sujet : {l['sujet']}\n{l['texte'][:3000]}"
                reponse = True
                pose = lambda t: c.repond_mail(t, l)
        elif devant == "com.apple.MobileSMS":
            qui, l = c.lit_messages("")
            source = f"Conversation avec {qui} :\n" + "\n".join(f"{'Elle (la personne que tu aides)' if x['qui'] == 'toi' else x['qui']} : {x['texte']}" for x in l)
            pose = lambda t: c.ecrit_message("", t, attendu=qui)
        if not source:
            lignes = m.lire()
            source = f"{titre}\n" + ("\n".join(lignes)[-3000:] if chat else coeur.extrait(lignes, consigne, 3000))
        elle = self.fiche.texte("mail signature " + consigne)
        message = (f"{elle}\n\n" if elle else "") + (f"Ce qu'elle a devant elle ({app.localizedName()}) :\n{source}\n\n" if source.strip() else "") + \
            (f"Nous sommes {coeur.quand()}.\nElle dit : {consigne}\n\nÉcris ce texte à sa place, à la première personne, prêt à être relu. "
             + ("C'est une réponse à ce qui est devant elle : adresse-toi à cette personne, sur le même ton qu'elle (tu ou vous), et reprends seulement les faits utiles. " if reponse else "Tiens compte de ce qui est déjà écrit. ")
             + "Dis tout ce qu'elle demande, et rien de plus : n'invente ni excuse, ni date, ni promesse. "
             + ("Une ou deux phrases, sans formule de politesse. " if devant == "com.apple.MobileSMS" else "")
             + "Réponds SEULEMENT par le texte à écrire, sans action JSON, sans commentaire, sans guillemets.")
        requete = coeur.requete_destinataire(consigne)
        if requete:
            message += "\nDemande au destinataire de faire ce travail, sans promettre de le faire toi-même. Sens à conserver : " + requete
        self.ecran.progres("J'écris")
        self.ecran.etat("reflechit")
        for essai in range(2):
            t = str(self.ia(coeur.CONSIGNES, message, self.veille, maxi=600)).strip()
            a = coeur.lis_json(t)
            t = str((a or {}).get("texte") or "") if a else re.sub(r"^\s*[«\"“]\s*|\s*[»\"”]\s*$", "", re.sub(r"[*#`_]{1,3}", "", t))
            if t and not coeur.chiffre_invente(t, message):
                break
            message += "\n(Ta réponse contenait un chiffre que personne n'a donné, ou rien. Recommence sans.)"
        else:
            return "Je n'arrive pas à l'écrire sans inventer. Dis-moi ce qu'il faut y mettre."
        if devant == "com.apple.mail":
            t = courrier.presentable(t, c.signature())
        if not m._cible_si_devant(app) or m._fenetre() != fenetre or (attr(fenetre, "AXTitle") or "") != titre:
            return "La fenêtre a changé. Je n’ai rien écrit."
        r = pose(t)
        return "C'est écrit. Relis-le." if r == "Noté." else r

    def defile(self, x=1.0):
        """La page descend toute seule, et elle parle librement : « plus vite », « remonte », « là c'est ça ». Dès qu'elle ouvre la bouche, la page s'arrête, pour ne pas dépasser ce qu'elle regarde."""
        allure = {"x": x, "fin": False}
        fil = threading.Thread(target=self.mac.defile_doucement, args=(lambda: None, 120, allure), daemon=True)
        self.ecran.etat("ecoute")
        self.ecran.progres("Dis : plus vite, remonte, ou « là c'est ça »")
        self.oreille.vider()
        fil.start()
        rep, calme = "", 0
        try:
            while fil.is_alive():
                time.sleep(0.03)
                if not self.tapees.empty():
                    break
                parle = self.oreille.coupe_.parole >= 7
                allure["x"] = 0 if parle or time.time() < calme else x
                if parle:
                    calme = time.time() + 0.5
                if self.oreille.evenements.empty():
                    continue
                t = self.oreille.phrase(0, libre=True)
                appelee, reste = coeur.reveil(t, CONF["nom"])
                g = gestes.pendant_defilement(reste if appelee else t) if t else None
                if g is None:
                    if appelee and norm(reste) and not coeur.parle_d_elle(reste):
                        self.en_attente = f"{CONF['nom']}, {reste}"
                        break
                    calme = 0  # ça ne s'adressait pas à la page : elle reprend
                elif g[0] == "vitesse":
                    x, calme = max(0.35, min(6, abs(x) * g[1])) * (1 if x > 0 else -1), 0
                elif g[0] == "sens":
                    x, calme = abs(x) * (1 if g[1] == "bas" else -1), 0
                else:
                    if g[1]:
                        self.en_attente = f"{CONF['nom']}, {g[1]}"
                    rep = "Je m'arrête là."
                    break
        finally:
            allure["fin"] = True
            fil.join(1)
        self.defile_fin = time.time() + 30
        return "" if self.en_attente else rep

    # ------------------------------------------------------------ parler et écouter
    def dire(self, texte, etat="veille"):
        """Parle en restant à l'écoute de « stop » et de son nom."""
        if texte:
            self.ecran.message(texte, True)
            for p in coeur.phrases(texte):
                self.voix.ajoute(p)
            self.attend_la_fin()
        self.ecran.etat("pause" if self.pause else "dictee" if self.dictee else etat)

    def attend_la_fin(self):
        parlait = self.voix.occupee.is_set()
        while self.voix.occupee.is_set():
            self.ecran.etat("parle")
            if self._interruption():
                return
            time.sleep(0.03)
        if parlait:
            time.sleep(0.12)
            if coeur.entendu_par_dessus(self.oreille.par_dessus(), self.voix.dit, CONF["nom"]) == "nom":  # on l'a appelée pendant ses derniers mots
                self.coupee_par_nom = time.time()
                return self.oreille.appelee()
            self.oreille.vider()  # oublie sa propre voix

    def _interruption(self):
        """« stop », « Pistache, … » ou un message tapé : elle se tait aussitôt. Renvoie "stop", "nom" ou None."""
        if not self.tapees.empty():
            self.voix.tais_toi()
            return "nom"
        if self.voix.occupee.is_set():
            if time.time() - self.vu < 0.35:
                return None
            self.vu = time.time()
            r = coeur.entendu_par_dessus(self.oreille.par_dessus(), self.voix.dit, CONF["nom"])
            if r:
                self.voix.tais_toi()
                if r == "stop":
                    self.oreille.recentes.clear()
                    self.oreille.vider()
                else:
                    self.coupee_par_nom = time.time()  # la suite de sa phrase arrive : on n'efface rien
                    self.oreille.appelee()
            return r
        if self.oreille.evenements.empty():
            return None
        t = self.oreille.phrase(0)
        appelee, reste = coeur.reveil(t, CONF["nom"])
        if t and coeur.est_stop(t):
            return "stop"
        if appelee and not coeur.parle_d_elle(reste):  # nouvelle demande : elle remplace l'ancienne
            self.en_attente = f"{CONF['nom']}, {reste}"
            return "nom"
        return None

    def ecoute(self, delai=None, dictee=False, libre=False):
        """Une phrase dite, ou tapée dans la fenêtre."""
        fin = None if delai is None else time.time() + delai
        while fin is None or time.time() < fin:
            if self.en_attente:
                t, self.en_attente = self.en_attente, ""
                return t
            try:
                return Tape(self.tapees.get_nowait())
            except queue.Empty:
                pass
            t = self.oreille.phrase(0.25, dictee, libre)
            if t and time.time() - self.coupee_par_nom < 20:
                self.coupee_par_nom = 0
                t = f"{CONF['nom']}, {coeur.apres_nom(t, CONF['nom'])}"
            if t:
                return t
        return ""

    def _appelee(self, bruit):
        """« Pistache » vient d'être dit : l'écran répond tout de suite. S'il y a une vidéo ou de la musique, le son se coupe le temps d'écouter."""
        self.ecran.etat("ecoute")
        if self.ia and time.time() - getattr(self.ia, "derniere", time.time()) > 90:  # après une longue pause, macOS a pu compresser le modèle : il se réveille pendant qu'elle parle
            threading.Thread(target=self._reveille_ia, daemon=True).start()
        if bruit and not self.coupe_son:
            self.coupe_son = True
            self.fil_son = threading.Thread(target=self.mac.silence, args=(True,), daemon=True)
            self.fil_son.start()
            threading.Timer(20, self._remet_son).start()

    def _reveille_ia(self):
        try:
            self.ia(coeur.CONSIGNES, coeur.prefixe(self.memoire) or "Elle dit :", lambda: None, maxi=1)
        except Exception:
            pass  # la vraie demande dira ce qui ne va pas

    def _remet_son(self):
        if self.coupe_son:
            self.coupe_son = False
            self.fil_son.join(5)
            self.mac.silence(False)

    def veille(self):
        """Pendant que l'IA travaille : « stop » ou une nouvelle demande arrête tout."""
        if self._interruption():
            raise Interrompu

    def reflechit(self, consignes, message, libre=True):
        """Appelle l'IA. Une réponse de conversation est prononcée dès la première phrase écrite."""
        dites = 0

        def flux(texte):
            nonlocal dites
            if not libre or not texte.strip() or texte.lstrip()[0] in "{[`":
                return
            entieres = coeur.phrases(re.sub(r"[*#`_]+", "", texte), finies=True)
            for p in entieres[dites:]:
                self.voix.ajoute(p)
            if len(entieres) > dites:
                self.ecran.message(" ".join(entieres), True, en_cours=True)
            dites = max(dites, len(entieres))

        self.ecran.etat("reflechit")
        brut = Texte(self.ia(consignes, message, self.veille, flux=flux))
        if dites:
            propre = re.sub(r"[*#`_]+", "", brut)
            for p in coeur.phrases(propre)[dites:]:
                self.voix.ajoute(p)
            self.ecran.message(propre.strip(), True, en_cours=True)
            brut.dite = True
        return brut

    def _autre_demande(self, rep):
        """« Pistache, retourne en arrière » pendant une question : ce n'est pas la réponse, c'est un nouvel ordre. La question est oubliée."""
        appelee, reste = coeur.reveil(rep, CONF["nom"])
        if (appelee or isinstance(rep, Tape)) and len(reste.split()) > 1 and coeur.est_ordre(reste):
            self.en_attente = f"{CONF['nom']}, {reste}"
            raise Interrompu

    def demander(self, question, ordre=True):
        """`ordre` : une réponse qui ressemble à un ordre en est un. Faux quand on lui demande comment elle veut qu'on lui parle (« va droit au but »)."""
        self.dire(question, "question")
        rep = self.ecoute(15, libre=True)
        if coeur.est_stop(rep):
            raise Interrompu
        if ordre:
            self._autre_demande(rep)
        if rep:
            self.ecran.message(rep, False)
        return coeur.reveil(rep, CONF["nom"])[1]

    def confirmer(self, question):
        for essai in range(2):
            self.dire(question if essai == 0 else "Oui ou non ?", "question")
            rep = self.ecoute(12, libre=True)
            r = coeur.oui_non(rep)
            if r is None:
                self._autre_demande(rep)
            if rep:
                self.ecran.message(rep, False)
            if r is not None:
                return r
        return False

    # ------------------------------------------------------------ ordres directs
    def choisir(self, candidats, demande):
        """Un seul élément, ou une question avec des numéros affichés."""
        if len(candidats) <= 1:
            return candidats[0] if candidats else None
        for i, e in enumerate(candidats):
            e["id"] = i + 1
        self.ecran.numeros(candidats)
        try:
            rep = self.demander(f"J'en vois {len(candidats)} pour {demande}. Lequel ? Dis le numéro.")
        finally:
            self.ecran.numeros([])
        mots = {"un": 1, "une": 1, "premier": 1, "premiere": 1, "deux": 2, "deuxieme": 2, "trois": 3, "troisieme": 3, "quatre": 4, "cinq": 5,
                "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10}
        for m in norm(rep).split():
            n = int(m) if m.isdigit() else mots.get(m)
            for e in candidats:
                if e["id"] == n:
                    return e
        return None

    def cliquer(self, e, phrase=""):
        r = coeur.grave(e["nom"], phrase or e["nom"])
        if r and not self.confirmer(f"Je clique sur {e['nom'] or 'ce bouton sans nom'} ?"):
            return "D'accord, je ne clique pas."
        res = self.mac.cliquer(e)
        return "" if res in ("clic envoyé", "curseur placé") else res

    def montre_grille(self, zone, colonnes=8, lignes=6):
        """Des numéros partout sur l'écran, pour viser même ce que l'application ne nomme pas."""
        if zone is None:
            self.grille = None
            self.ecran.numeros([])
            return ""
        x, y, l, h = zone
        self.fin_grille = time.time() + 20
        self.grille = [(x + l * (i % colonnes) / colonnes, y + h * (i // colonnes) / lignes, l / colonnes, h / lignes) for i in range(colonnes * lignes)]
        self.ecran.numeros([{"id": i + 1, "pos": (cx + cl / 2, cy + ch / 2)} for i, (cx, cy, cl, ch) in enumerate(self.grille)])
        return ""

    def choisit_case(self, n):
        if not 1 <= n <= len(self.grille):
            return "Ce numéro n'est pas affiché."
        x, y, l, h = self.grille[n - 1]
        if len(self.grille) > 9:  # première visée : on zoome sur la case
            return self.montre_grille((x, y, l, h), 3, 3)
        self.montre_grille(None)
        time.sleep(0.15)  # les numéros disparaissent avant le clic
        self.mac.clic_point(x + l / 2, y + h / 2)
        return ""

    def vitesse(self):
        """Mesure réelle, sur ce Mac, avec un écran ordinaire. Rien n'est gardé, sauf des durées."""
        self.ecran.etat("reflechit")
        self.ia(coeur.CONSIGNES, f"Écran :\n{coeur.resume(self.mac.regarder(), 'vitesse', 28, 14)}\n\nElle dit : compte de un à trente en toutes lettres. ({time.time():.0f})", self.veille, maxi=80)
        s = self.ia.stats
        return (f"Je commence à répondre en {s['attente']:.1f} secondes, puis j'écris environ {s['debit'] * 0.7:.0f} mots par seconde. "
                f"{s['cache']} sur {s['lus']} étaient déjà en mémoire.").replace(".", ",", 1)

    def executer(self, cmd, phrase):
        """Renvoie la phrase à dire ("" si le résultat se voit), ou None pour confier la demande à l'IA."""
        quoi, *a = cmd
        m = self.mac
        if quoi == "encore":
            if not self.derniere:
                return "Encore quoi ?"
            quoi, *a = self.derniere
        elif quoi in ("defiler", "touche", "volume", "ponctue") or cmd[0] == "commande" and a[0] in ("annuler", "retablir", "onglet_suivant", "onglet_precedent", "zoom_plus", "zoom_moins", "nouvel_onglet"):
            self.derniere = cmd
        if quoi not in ("numero", "grille"):
            self.grille = None
        if quoi in ("chercher_ou", "recherche") and str(m.appli().bundleIdentifier()) == "com.apple.finder" and m._fenetre() is not None and not re.search(r"\b(internet|google|web|site|une?|des)\b", norm(phrase)):
            rep = self.trouve_fichier(a[0], "", "montrer")  # elle est dans le Finder : c'est là qu'elle cherche
            if self.trouves[1]:
                return rep
        if quoi == "ouvre_ca":
            quand, l = self.trouves
            if l and time.time() - quand < 600:
                return m.ouvre_chemin(l[0])
            if not re.search(r"\bouvre (ca|la)$", norm(coeur.nettoie(phrase))):
                return None
            quoi = "ici"  # rien de trouvé avant : ce qui est sous la souris
        if quoi not in ("resultat", "derniers_fichiers", "defiler", "trouve_fichier"):
            self.trouves = (0, [])
        if quoi == "grille":
            return self.montre_grille(m.ecran() if a[0] else None)
        if quoi == "numero" and self.grille:
            return self.choisit_case(a[0])
        if quoi == "identifier":
            return m.identifier()
        if quoi == "clic_special":
            c = coeur.trouve(m.regarder()["elements"], a[1])
            if not c:
                return f"Je ne vois pas « {a[1]} » à l'écran. Dis « affiche la grille » pour viser un endroit précis."
            e = self.choisir(c, a[1])
            if not e:
                return "Je n'ai pas compris lequel, alors je ne fais rien."
            r = m.clic_special(e, a[0])
            return r if coeur.rate(r) else ""
        if quoi in ("selectionne_texte", "curseur", "dossier"):
            return getattr(m, quoi)(a[0])
        if quoi == "ponctue":
            m.saisir(a[0])
            return ""
        if quoi == "efface_selection":
            return "" if m.efface_selection() else "Je n'ai rien de sélectionné. Dis : efface le dernier mot, la dernière phrase, ou tout."
        if quoi == "efface_tout":
            return m.efface_tout()
        if quoi == "efface_dictee":  # seulement ce qu'elle a écrit elle-même, là où c'est encore
            if m.appli().bundleIdentifier() == "com.apple.mail" and m.courrier._sans_brouillon() is not None:
                return m.courrier.jette()
            if not self._mon_texte_est_la():
                return "Je ne suis plus sûre de l'endroit où j'ai écrit, alors je n'efface rien. Sélectionne le texte, puis dis : efface."
            m.commande("annuler")
            return ""
        if quoi == "ferme_onglet":
            t = m.va_onglet(a[0], seul=True)
            if not t:
                return f"Je ne vois pas d'onglet « {a[0]} ». Je n'ai rien fermé."
            if isinstance(t, list):
                return "Il y en a plusieurs : " + " ; ".join(x[:50] for x in t[:5]) + ". Dis-moi lequel fermer."
            return m.ferme_onglet_affiche()
        if quoi == "commande" and a[0] == "fermer_onglet" and m._navigateur_devant():
            return m.ferme_onglet_affiche()
        if quoi == "verrouiller":
            m.verrouiller()
            return ""
        if quoi == "passage":
            if not m._navigateur_devant():
                return "Affiche la page dans ton navigateur."
            self.memoire.sensible = True
            self.ecran.progres("Je cherche dans la page")
            return web.passage(m, a[0], self.veille)
        if quoi == "lecture_page":
            if not m._navigateur_devant():
                return None
            self.memoire.sensible = True
            self.ecran.progres("Je lis la page")
            return m.parcourt(self.veille)
        if quoi == "lien_courant" and getattr(m, "repere", None) and "ce lien" in norm(phrase):
            quoi = "ici"
        if quoi == "lien_courant":
            if m.appli().bundleIdentifier() == "com.apple.mail" or re.search(r"\b(mail|courriel)\b", norm(phrase)):
                if m._navigateur_devant() and m._fenetre_privee():
                    return "Je ne peux pas garantir une ouverture privée depuis Mail."
                try:
                    return m.courrier.verifie_signature(self.memoire.sujet_de(phrase), phrase, ouvrir_seul=True)
                except courrier.Souci as err:
                    return str(err)
            navigateur = m._navigateur_devant()
            liens = [e for e in m.elements_clic() if e["genre"] == "lien" and e.get("visible")
                     and (not navigateur or e.get("page"))]
            if not liens:
                return "Je ne vois aucun lien identifiable dans cette fenêtre."
            if len(liens) > 10:
                return "Je vois plusieurs liens. Quel est le texte du lien ?"
            choix = self.choisir(liens, "le lien")
            return self.cliquer(choix, phrase) if choix else "Je n’ai pas identifié le lien."
        if quoi == "page_suivante":
            c = [e for e in coeur.trouve(m.regarder()["elements"], "page suivante", {"lien", "bouton"}, 0.8) or coeur.trouve(m.regarder()["elements"], "suivant", {"lien", "bouton"}, 0.9)]
            if c:
                return self.cliquer(c[0])
            r = m.defiler("bas", 1)
            return r if coeur.rate(r) else ""
        if quoi == "chercher_ou":
            trouves = m.fichiers(a[0])
            if trouves:
                quoi = "ouvrir_fichier"
            elif len(a[0].split()) <= 3 and all(x[:1].isupper() for x in a[0].split()[-1:]) and not self.confirmer(f"Je n'ai pas de fichier {a[0]}. Je cherche ce nom sur Internet ?"):
                return "D'accord."  # un nom propre peut être celui d'un patient : il ne part pas chez Google sans son accord
            else:
                quoi = "recherche"
        if quoi == "vitesse":
            return self.vitesse()
        if quoi == "confidentialite":
            return ("Oui. Ta voix, l'écran et mes réponses restent sur ce Mac. " + ("macOS interdit Internet à mon intelligence artificielle. " if self.ia.isole else
                    "Mon intelligence artificielle est réglée hors ligne, mais macOS n'a pas pu la verrouiller. ")
                    + "Seuls les sites et les recherches que tu demandes passent par ton navigateur.")
        if quoi == "mode_dictee":
            self.dictee = True
            return "Je note. Dis « fin de dictée » pour arrêter."
        if quoi == "pause":
            self.pause = True
            return "Je me mets en pause. Dis « Pistache, reprends » pour me réveiller."
        if quoi == "reprends":
            return "Je suis là."
        if quoi == "quitter":
            self.dire("À bientôt !")
            self.ecran.quitter("voix")
            return ""
        if quoi == "couper_micro":
            if not self.confirmer("Si je coupe le micro, il faudra cliquer sur mon icône pour me rallumer. Je le coupe ?"):
                return "D'accord, je reste à l'écoute."
            self.ecran.bascule_micro(False)
            return ""
        if quoi == "reponse":
            self.ecran.reponse(a[0])
            return ""
        if quoi == "retenir":
            premier = not self.souvenirs.liste
            self.souvenirs.ajoute(a[0])
            return "C'est retenu." + (" Je l'écris sur ce Mac, alors évite d'y mettre des noms de patients." if premier else "")
        if quoi == "souvenirs":
            l = [*self.fiche.lignes(), *self.souvenirs.liste]
            return "Voilà ce que tu m'as demandé de retenir. " + ". ".join(x.rstrip(".") for x in l) + "." if l else "Tu ne m'as encore rien demandé de retenir."
        if quoi == "oublier":
            c = self.souvenirs.cherche(a[0])
            if not c:
                return "Je n'avais rien retenu là-dessus."
            if not self.confirmer("J'oublie : " + " ; ".join(c) + " ?"):
                return "D'accord, je le garde."
            self.souvenirs.retire(c)
            return "C'est oublié."
        if quoi == "oublier_conversation":
            self.memoire.oublie()
            self.ecran.efface()
            n = len(self.souvenirs.liste)
            if n and self.confirmer(f"La conversation est oubliée. J'efface aussi {'la chose' if n == 1 else f'les {n} choses'} que tu m'as demandé de retenir ?"):
                self.souvenirs.retire(list(self.souvenirs.liste))
                return "Tout est effacé."
            return "On repart de zéro."
        if quoi == "aide":
            return ("Commence par « Pistache », puis parle normalement. Par exemple :\n· lis mon dernier mail\n· réponds que c'est d'accord\n· trouve le fichier bilan mars\n"
                    "· va sur le site de la mairie\n· descends doucement\n· mode dictée\nOu pose-moi une question. Dis « stop » pour m'arrêter, « annule » pour défaire.")
        if quoi == "modele":
            try:
                with open(os.path.join(DONNEES, "modeles", "ia.txt")) as f:
                    ia = re.sub(r"-(MLX-)?(it-)?4bit", "", f.read().split("/")[-1]).replace("-", " ")
            except OSError:
                ia = "un modèle inconnu"
            return f"J'utilise {ia} avec le moteur oMLX pour réfléchir, Whisper pour guetter mon nom et Cohere Transcribe pour t'écouter. Tout reste sur ce Mac."
        if quoi == "visible":
            self.ecran.visible(a[0])
            return ""
        if quoi == "reglages":
            self.ecran.ouvre_reglages()
            return ""
        if quoi == "presente":
            self.memoire.sensible = True
            if not a[0]:
                return self.fait_connaissance()
            self.ecran.etat("reflechit")
            appris, secret = self.fiche.apprend(a[0], lambda message: self.ia(coeur.CONSIGNES, message, self.veille, maxi=400))
            rep = "C'est retenu, sur ce Mac seulement :\n" + "\n".join("· " + x for x in appris) + "\nPour corriger, redis-le-moi, ou ouvre « Me présenter »." if appris else "" if secret else "Je n'ai rien trouvé à retenir. Dis par exemple : je m'appelle Camille et j'habite à Rodez."
            return (rep + ("\n" if rep else "") + "Je n'ai pas gardé le code ou le mot de passe : ça ne va jamais dans la fiche.") if secret else rep
        if quoi == "fiche":
            self.ecran.ouvre_fiche()
            return ""
        if quoi == "ma_fiche":
            l = [*self.fiche.lignes(), *self.souvenirs.liste]
            return ". ".join(x.rstrip(".") for x in l) + "." if l else "Pas encore grand-chose. Dis : je me présente, puis parle-moi de toi, ou clique sur « Me présenter »."
        if quoi == "parle":
            if CONF["voix"] != a[0]:
                self.voix.tais_toi()
                self.ecran.bascule_voix()
            return "Je parle de nouveau à voix haute." if a[0] else "D'accord, je réponds seulement par écrit."
        if quoi == "refus_envoi":
            raise EnvoiRefuse()
        if quoi == "defile_doucement":
            return self.defile()
        if quoi == "voir":
            return self.voir(a[0])
        if quoi in ("ecrire_chat", "rediger_chat"):
            if not a[0]:
                return "Que veux-tu que j’écrive dans le chat ?"
            if a[1] and m.appli().bundleIdentifier() != "com.openai.codex":
                if not m.ouvrir("Codex") or m.appli().bundleIdentifier() != "com.openai.codex":
                    return "Je ne trouve pas la fenêtre de Codex."
            self.memoire.sensible = True
            if quoi == "rediger_chat":
                return self.rediger("Rédige " + a[0], chat=True)
            r = m.ecrire_chat(a[0])
            return "" if r == "Noté." else r
        if quoi in ("rediger", "reponse_mail"):
            if quoi == "reponse_mail" and m.appli().bundleIdentifier() != "com.apple.mail":
                if not m.ouvrir("Mail") or m.appli().bundleIdentifier() != "com.apple.mail":
                    return "Je ne trouve pas Mail."
            try:
                return self.rediger(a[0])
            except Exception as e:
                if type(e).__name__ != "Souci":
                    raise
                return str(e)
        if quoi == "onglet":
            if m.va_onglet(a[0]):
                return ""
            return "" if coeur.quelles_applis(a[0], m.noms_applis()) and m.ouvrir(a[0]) else self.aller(a[0])
        if quoi == "jette_fichier":
            raise verrou.SuppressionRefusee()
        if quoi == "profil":
            nom = re.split(r",|\s(?:qui|professeure?|prof|à|chez|directeur|directrice|médecin|orthophoniste)\s", a[0])[0].strip()
            if a[0]:
                url = m.regarder().get("url") or "" if m._navigateur_devant() else ""
                if "linkedin" not in url or norm(a[0]) not in norm(self.cherche_):
                    self.cherche_ = a[0]
                    self.ecran.progres(f"Je cherche {a[0]}")
                    m.site(savoir.adresse("linkedin", a[0]))
            return self.ouvre_profil(nom or self.cherche_, phrase)
        if quoi == "resultat":
            quand, l = getattr(self, "trouves", (0, []))
            if time.time() - quand < 180:  # la liste de fichiers qu'elle vient d'afficher
                return m.ouvre_chemin(l[a[0] - 1]) if a[0] <= len(l) else f"Je n'en vois que {len(l)}."
            l = []
            if m._navigateur_devant():  # la page finit peut-être de se charger
                m._attend(lambda: bool(l) or bool(l.extend(m.resultats(self.cherche_))) or bool(l), 2.5, 0.25)
            if not l:
                return None
            if a[0] > len(l):
                return f"Je n'en vois que {len(l)}."
            m._vise()
            r = self.cliquer(l[a[0] - 1], phrase)
            m.stabilise()
            return r
        if quoi == "cache_pointeur":
            m.repere = None
            self.ecran.cache_pointeur()
            return ""
        if quoi == "pointer":
            m.repere = None
            if not CONF.get("pointeur", True):
                return "Le pointeur est désactivé dans mes réglages."
            elements = [e for e in m.regarder()["elements"] if e["genre"] in ("bouton", "lien", "case", "option", "champ", "onglet")]
            choix = self.choisir(coeur.trouve(elements, a[0], seuil=0.78), a[0])
            return "" if choix and m.pointer(choix) else "Je ne trouve pas cette cible."
        if quoi == "ici":
            if getattr(m, "repere", None) and norm(coeur.nettoie(phrase)) not in ("clique ici", "clique la"):
                e = m.cible_pointee()
                if not e or not CONF.get("pointeur", True):
                    return "La cible a changé, je n’ai pas cliqué."
                return self.cliquer(e, phrase)
            m.repere = None
            e = m.sous_souris()
            if e is None:
                vus = [x for x in m.regarder()["elements"] if x["visible"]][:60]
                e = self.choisir(vus, "ça") if vus else None
            return self.cliquer(e, phrase) if e else "Je ne sais pas de quoi tu parles. Dis-moi son nom, ou passe le pointeur dessus."
        if quoi == "images":
            web.images(m, a[0])
            return f"Voilà à quoi ça ressemble : {a[0]}."
        if quoi == "site_de":
            return self.aller(a[0], True)
        if quoi == "minuteur":
            return self.minuteur(a[0])
        if quoi in ("recents_messages", "recents_mail", "dernier_message", "envoyes", "mails", "mail", "mail_ouvert", "conversations", "messages", "conversation", "boite", "jette_mail", "dis_lui", "adresse_de"):
            try:
                par_nom = quoi == "mail" and bool(a[0]) and bool(re.search(r"\b(?:mail|courriel|message) (?:que j ai recu |recu |que je viens de recevoir )?(?:de|d|du|par)\b", norm(phrase)))
                return self.courrier(quoi, *a, par_nom=par_nom)
            except Exception as e:
                if type(e).__name__ != "Souci":
                    raise
                return str(e)
        if quoi == "dire":
            return a[0]
        if quoi in ("heure", "date"):
            t = time.localtime()
            jours, mois = "lundi mardi mercredi jeudi vendredi samedi dimanche".split(), "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
            return f"Il est {t.tm_hour} heures {t.tm_min or ''}.".replace(" .", ".") if quoi == "heure" else f"On est {jours[t.tm_wday]} {t.tm_mday} {mois[t.tm_mon - 1]}."
        if quoi == "numeros":
            self.vue_numeros = [e for e in m.regarder()["elements"] if e["visible"]] if a[0] else None
            self.ecran.numeros(self.vue_numeros or [])
            return ""
        if quoi == "numero":
            e = next((e for e in self.vue_numeros or [] if e["id"] == a[0]), None)
            if e is None:
                return "Dis d'abord : affiche les numéros."
            self.vue_numeros = None
            self.ecran.numeros([])
            return self.cliquer(e)
        if quoi == "commande":
            r = m.commande(a[0])
            return "" if r == "fait" else r
        if quoi == "defiler":
            self.defile_fin, self.dernier_defil = time.time() + 30, a
        if quoi in ("defiler", "touche", "retour", "volume"):
            r = getattr(m, quoi)(*a)
            return r if coeur.rate(r) else ""
        if quoi == "fenetre":
            return m.fenetre(a[0])
        if quoi == "recherche":
            self.cherche_ = a[0]
            resultat = m.recherche(a[0])
            if coeur.rate(resultat):
                return resultat
            if coeur.a_chercher(phrase) or re.search(r"\brecettes?\b", norm(a[0])):
                return web.trouve_page(m, a[0], self.veille, self.ecran.progres)
            return ""
        if quoi == "cherche_page":
            m.commande("rechercher_page")
            time.sleep(0.25)
            m.saisir(a[0])
            m.touche("entree")
            return ""
        if quoi == "relis":
            return m.relis()
        if quoi == "supprime_texte":
            return m.supprime_texte(a[0])
        if quoi == "remplace":
            r = m.remplacer(a[0], a[1])
            return r.removeprefix("échec : ").capitalize() + "." if coeur.rate(r) else "C'est corrigé."
        if quoi == "quitter_appli":
            return m.quitter_appli(a[0]) or None
        if quoi == "site":
            m.site(a[0])
            return ""
        if quoi == "ouvrir":
            if m.ouvrir(a[0]):
                return ""
            n = norm(a[0])
            if re.search(r"\b(privee?s?|incognito)\b", n) and not m._navigateur():  # ça n'existe que dans un navigateur
                m.ouvrir(m._navigateur_choisi())
            titre = gestes.menu_proche("fenêtre privée" if re.search(r"\bonglets? (en navigation )?prive", n) else a[0], list(m.menus()))
            if titre and not coeur.grave(titre, phrase):
                r = m.menu(titre)
                return "" if not coeur.rate(r) else r.removeprefix("échec : ").capitalize() + "."
            page = re.match(r"(?:page|site|article|fiche)(?: web| internet)? (?!\d|suivant|precedent)(?=\S+ (?:sur|de|du|des|d|pour|a propos)\b)", n)
            if page:  # « ouvre la page Wikipédia sur l'orthophonie » : une page à trouver, pas une application
                nom = a[0].split(" ", len(page.group().split()))[-1]
                cles = {x for x in norm(nom).split() if len(x) > 3}
                deja = next((t for t in m.titres_onglets() if cles <= set(norm(t).split())), "")  # tous les mots, à la lettre : la dyslexie n'est pas la dyspraxie
                return "" if deja and m.va_onglet(deja) else self.aller(nom)
            if m.va_onglet(a[0]):
                return ""
            if len(a[0].split()) > 3 or re.match(r"(mes|mon|ma|tes|ton|ta) ", norm(a[0])):
                return None
            return m.ouvrir_fichier(a[0], self.demander) if m.fichiers(a[0]) else self.aller(a[0])
        if quoi in ("derniers_fichiers", "ouvrir_fichier", "dicter"):
            self.memoire.sensible = True  # un nom de fichier, une phrase dictée peuvent parler d'un patient
        if quoi == "derniers_fichiers":
            if not m.carte.quand:
                self.ecran.progres("Je regarde tes fichiers")
                m.carte.refait()
            l = m.carte.derniers(a[0], 1 if a[1] else 5)
            if not l:
                return "Je n'en trouve pas dans tes dossiers." if m.carte.accord else "macOS ne me laisse pas lire tes dossiers. Ouvre Réglages Système, Confidentialité et sécurité, Fichiers et dossiers, puis active Pistache."
            if a[1]:
                return m.ouvre_chemin(l[0])
            self.trouves = (time.time(), l)
            return "Les plus récents :\n" + "\n".join(f"{i + 1}. {os.path.basename(p)}, dans {coeur.NOMS_DOSSIERS.get(os.path.basename(os.path.dirname(p)), os.path.basename(os.path.dirname(p)))}" for i, p in enumerate(l)) + "\nDis : ouvre le premier."
        if quoi == "ouvrir_fichier":
            try:
                return m.ouvrir_fichier(a[0], self.demander)
            except Souci as e:
                return str(e)
        if quoi == "trouve_fichier":
            rep = self.trouve_fichier(*a)
            return None if a[2] == "lire" and self.trouves[1] else rep  # ouvert : l'IA lit et répond
        if quoi == "derniere_note":
            t = m.derniere_note()
            if t is None:
                return "Je ne trouve pas l'application Notes."
            if not t:
                return "Notes est ouverte, mais la note affichée est vide."
            self.memoire.sensible = True
            self.memoire.parle_de("fichier", "Sa note, affichée dans Notes", t, str(m.appli().localizedName()))
            t = " ".join(t.split())
            return t if len(t) <= 900 else t[:t.rfind(" ", 0, 900)] + "… Elle continue. Dis « résume-la » si tu veux l'essentiel."
        if quoi == "raccourci_macos":
            nom, lancer = m.raccourci_macos(a[0])
            if not nom:
                return f"Je ne trouve pas le raccourci {a[0]}."
            return "C'est fait." if lancer() else "Le raccourci a échoué."
        if quoi == "dicter":
            if len(a) > 2 and a[2] and not re.search(r"docs\.google\.com/document|google docs", f"{m._page()[0]} {m.regarder().get('titre') or ''}", re.I):
                t = m.va_onglet("google docs", seul=True)  # le document est peut-être dans un autre onglet
                if isinstance(t, list):
                    return f"Plusieurs documents Google sont ouverts : {', '.join(re.sub(r'[\W_]+Google Docs.*$', '', x) for x in t[:4])}. Dis-moi lequel afficher."
                if not t:
                    return "Je ne vois pas de document Google ouvert. Ouvre-le, puis redemande-moi."
                m.stabilise()
            r = m.dicter(a[0], a[1]) if len(a) > 1 and a[1] else m.dicter(coeur.mise_en_forme(a[0]))
            self.pose = (time.time(), m.trace()) if r == "Noté." else None
            return "" if r == "Noté." else r
        if quoi == "case_tableau":
            try:
                if not m.va_au_tableau():
                    return None
                return m.tableau("", None, m.regarder(), self.demander, self.confirmer).remplit(*a, self.demander)
            except Souci as e:
                return str(e)
        if quoi in ("cellules", "ecrire_cellule"):
            cases = a[0] if quoi == "cellules" else [(a[0], a[1])]
            try:
                vue = m.regarder()
                if not vue.get("en_ligne") and not str(vue.get("document") or "").lower().endswith((".xlsx", ".xlsm")):
                    return None if quoi == "ecrire_cellule" or not m.va_au_tableau() else self.executer(cmd, phrase)
                if vue.get("en_ligne"):
                    tableau.ecrit_cases(m, cases)
                else:
                    tab = m.tableau("", None, vue, self.demander, self.confirmer)
                    for texte, ref in cases:
                        tab.ecrit_cellule(ref, texte)
                return f"{cases[0][1]} : {cases[0][0][:80]}." if len(cases) == 1 else f"C'est écrit dans {len(cases)} cases."
            except Souci as e:
                return str(e)
        if quoi == "cellule":
            return "" if m.regarder().get("en_ligne") and m.aller_cellule(a[0]) else "Je n'ai pas pu aller dans cette cellule."
        els = m.elements_clic() if quoi == "cliquer" and hasattr(m, "elements_clic") else m.regarder()["elements"]
        if quoi == "repondre":
            c = [e for e in els if e["genre"] in ("case", "option") and coeur.score(e["nom"], a[0]) >= 0.8 and coeur.score(e.get("groupe"), a[1]) >= 0.62]
            if len(c) != 1:
                return None
            return f"{c[0]['groupe']}, {c[0]['nom']} : {m.cocher(c[0], True)}."
        if quoi == "cliquer":
            va = bool(re.match(r"(va|vas) sur ", norm(coeur.nettoie(phrase))))  # « va sur Carpimko » : un bouton de ce nom, sinon une application, sinon le web
            lien = re.search(r"\b(lien|hyperlien)\b", norm(phrase))
            c = coeur.trouve(els, a[0], {"lien"}) if lien else []
            if not c:
                c = coeur.trouve(els, a[0], None, 0.9) if va else coeur.trouve(els, a[0])
            c = c or next((x for s in coeur.SYNONYMES.get(norm(a[0]), ()) for x in [coeur.trouve(els, s, None, 0.85)] if x), [])
            if len(c or ()) != 1 and "/search" in (m._page()[0] if hasattr(m, "_page") else m.regarder().get("url") or ""):  # sur une page de résultats : celui qui sonne comme ce nom
                l = m.resultats(a[0])
                e = web.choisis(l, a[0], m.adresse_de)
                if e and (web.pres(web.hote(m.adresse_de(e)).rsplit(".", 1)[0], a[0]) >= 0.7 or coeur.score(e["nom"], a[0]) >= 0.7):
                    m._vise()
                    r = self.cliquer(e, phrase)
                    m.stabilise()
                    return r
            if not c and va and (len(a[0].split()) > 5 or re.search(r"\b(et|puis|mes|mon|ma|tu|me)\b", norm(a[0]))):
                return None  # toute une demande, pas un nom de site
            if not c and va:
                return "" if coeur.quelles_applis(a[0], m.noms_applis()) and m.ouvrir(a[0]) else self.aller(a[0])
            if not c:
                titre = m.trouve_menu(a[0], 0.95) or gestes.menu_proche(a[0], list(m.menus()), 0.8)
                if titre and not coeur.grave(titre, phrase):
                    return "" if not coeur.rate(m.menu(titre)) else None
                yeux = m.voit(0)  # l'application ne nomme pas ce bouton : il est peut-être écrit, ou dessiné
                vus = yeux.cherche(a[0]) if yeux is not None else []
                centre = vus[0]["centre"] if len(vus) == 1 else yeux.situe(a[0], m.oeil) if yeux is not None else None
                if centre is None:
                    return None
                noms = [a[0], *(v["nom"] for v in vus[:1] if len(vus) == 1), *m.noms_au_point(centre)]
                risque = next((n for n in noms if coeur.grave(n, phrase)), "")
                if risque and not self.confirmer(f"Je clique sur {risque[:60]} ?"):
                    return "D'accord, je ne clique pas."
                m.clique_vu(centre, *noms)
                return ""
            if len(c) > 1 and re.search(r"\b(lien|site)\b", norm(phrase)) and web.pres(web.hote(m.regarder().get("url") or "").rsplit(".", 1)[0], a[0]) >= 0.8:
                return f"On est déjà sur le site de {a[0]}."
            e = self.choisir(c, a[0])
            return self.cliquer(e, phrase) if e else "Je n'ai pas compris lequel, alors je ne fais rien."
        if quoi == "cocher":
            c = coeur.trouve(els, a[0], {"case", "option"})
            if not c:
                return None
            e = self.choisir(c, a[0])
            return f"{e['nom']}, {m.cocher(e, a[1])}." if e else "Je n'ai pas compris laquelle, alors je ne fais rien."
        if quoi == "ecrire":
            texte, champ, entier = a
            c = coeur.trouve(els, champ, coeur.GENRES_CHAMP, 0.7)
            if not c:  # « il a mal dans le dos » : ce n'était pas un champ
                if norm(coeur.nettoie(phrase)).startswith("met"):
                    return None
                r = m.dicter(coeur.mise_en_forme(entier))
                return "" if r == "Noté." else r
            e = self.choisir(c, champ)
            if not e:
                return "Je n'ai pas compris quel champ, alors je n'écris rien."
            res = m.ecrire(e, texte)
            return f"{e['nom']} : {texte[:80]}." if "et vérifié" in res else res
        return None

    def noms_connus(self):
        """Les noms propres à reconnaître : sites, ses applications, ce qu'elle a demandé de retenir, puis ce qui est affiché."""
        return coeur.vocabulaire(self.mac.noms_applis(), CONF["corrections"].values(), [" " + x for x in self.fiche.lignes()] + self.souvenirs.liste, self.mac.noms_affiches(), self.mac.courrier.gens())

    # ------------------------------------------------------------ trains
    def trains(self, v):
        """Ouvre les résultats, attend les vrais trains, parcourt la journée et choisit par le calcul. Renvoie None si le site résiste : l'IA prend le relais."""
        m = self.mac
        self.ecran.etat("agit")
        self.ecran.progres(f"Je cherche les trains {v['depart'][1]} – {v['arrivee'][1]}")
        m.site(voyages.adresse(v))
        l, fin = [], time.time() + 25
        while time.time() < fin and not l:
            self.veille()
            m.ecarte_bandeau()
            l = voyages.lis(m.lire(2.0))
            if not l:
                time.sleep(0.3)
        if not l:
            return None
        for _ in range(8):  # la page ne montre que quelques trains : « Plus tard » jusqu'à la fin de la journée
            self.veille()
            if l[-1]["depart"] >= v["a"] or "premier" in v["criteres"] and len(v["criteres"]) == 1 or any(b["depart"] < a["depart"] for a, b in zip(l, l[1:])):
                break
            b = next((e for e in m.regarder()["elements"] if e["genre"] in ("bouton", "lien") and re.search(r"\bplus tard$", norm(e["nom"])) and not e["nom"].startswith("Départ")), None)
            if b is None:
                break
            avant, jusqu = len(l), time.time() + 6
            m.cliquer(b)
            while time.time() < jusqu and len(l) <= avant:
                time.sleep(0.25)
                l = voyages.lis(m.lire(2.0)) or l
            if len(l) <= avant:
                break
        saut = next((i for i, (a, b) in enumerate(zip(l, l[1:])) if b["depart"] < a["depart"]), None)
        l = l if saut is None else l[:saut + 1]  # au-delà, ce sont les trains du lendemain
        self.voyage = (time.time(), l, v)
        return self.montre_train(l, v)

    def montre_train(self, l, v):
        rep, t = voyages.reponse(l, v)
        if t:
            self.mac.montre_texte(f"{t['depart'] // 60:02d}:{t['depart'] % 60:02d}", f"{t['arrivee'] // 60:02d}:{t['arrivee'] % 60:02d}")
        return rep

    def traite_trains(self, phrase):
        """La réponse pour une demande de trains, ou pour sa suite (« et le moins cher ? »). None si ce n'en est pas une."""
        v = voyages.comprends(phrase)
        if v:
            return self.trains(v)
        quand, l, avant = self.voyage
        n = norm(coeur.nettoie(phrase))
        c = voyages.criteres(n)
        if l and c and time.time() - quand < 900 and len(n.split()) <= 9 and re.match(r"(et |alors |maintenant |affiche |montre |dis |donne |trouve |c est |quel|le |la |les )", n):
            return self.montre_train(l, {**avant, "criteres": c})
        return None

    # ------------------------------------------------------------ mots pour les séances, recherche directe sur un site
    def traite_mots(self, phrase):
        """« Dix mots avec le son ch au début », puis « encore » ou « d'autres ». None si ce n'est pas ça."""
        c = mots.comprends(phrase)
        if not c and self.mots_ and time.time() - self.mots_[0] < 900 and re.fullmatch(r"(donne( m en| moi( en)?)? )?(encore|d autres|encore d autres|la suite|d autres mots|d autres paires|encore \w+)", norm(coeur.nettoie(phrase))):
            c = self.mots_[1]
        if not c:
            return None
        if self.lexique is None:
            self.lexique = mots.Lexique()
        self.mots_ = (time.time(), c)
        return self.lexique.reponse(c)

    def cherche_sur(self, phrase):
        """« Va sur LinkedIn et cherche-moi … » : la page de résultats s'ouvre directement. Renvoie (réponse, reste à faire) ou None."""
        r = savoir.recherche(phrase)
        if not r:
            return None
        site, quoi, suite = r
        if not quoi:
            quoi = coeur.nettoie(self.demander("Oui. Qui ou quoi exactement ?")).strip(" .")
            if not quoi:
                return "D'accord, on laisse ça.", False
        self.ecran.etat("agit")
        self.ecran.progres(f"Je cherche {quoi}")
        self.cherche_ = quoi
        self.mac.site(savoir.adresse(site, quoi))
        if re.search(r"login|signin|authwall|checkpoint", self.mac.regarder().get("url") or ""):
            return f"{site.capitalize()} demande de te connecter d'abord. Dis : Pistache, connecte-moi.", False
        if suite and re.search(r"\b(son|le|ce) profil\b|\b(sur|ouvre) (le )?premier\b|\bclique\w* dessus\b", norm(phrase)) and not re.search(r"\b(dis|donne|resume|lis|combien|compare)\b", norm(phrase)):
            return self.ouvre_profil(quoi if site == "linkedin" else "", phrase) or "", False
        return f"Voilà les résultats pour {quoi}.", suite

    def aller(self, nom, entrer=False):
        """Un nom qui n'est ni à l'écran ni une application : la recherche, puis le site lui-même si elle a dit « le site de »."""
        self.ecran.etat("agit")
        self.cherche_ = nom
        titre = web.va_sur(self.mac, nom)
        if titre:
            titre = re.sub(r"\s+[–—-]\s+(Brave|Google Chrome|Chromium|Microsoft\W*Edge|Vivaldi|Opera|Mozilla Firefox)( \([^)]*\))?$", "", titre)  # le nom du navigateur n'apprend rien
            return f"Je suis sur {titre[:80]}."
        return f"Voilà les résultats pour {nom}. Dis par exemple : ouvre le premier."

    def ouvre_profil(self, nom, phrase):
        """Le premier résultat qui porte ce nom."""
        m = self.mac
        bons = []

        def la():
            l = m.resultats(nom)
            bons[:] = [x for x in l if coeur.score(x["nom"], nom) >= 0.6] if nom else l
            return bool(bons)
        if not m._attend(la, 2, 0.2) and nom and norm(nom) != norm(self.cherche_) and "linkedin" in (m.regarder().get("url") or ""):
            self.cherche_ = nom  # trop de précisions pour LinkedIn : le nom seul
            m.site(savoir.adresse("linkedin", nom))
            m._attend(la, 4, 0.25)
        if not bons:
            return f"Je ne vois pas {nom} dans les résultats." if nom else None
        m._vise()
        r = self.cliquer(bons[0], phrase)
        m.stabilise()
        return r

    def minuteur(self, secondes):
        if self.minuterie:
            self.minuterie.cancel()
            self.minuterie = None
        elif not secondes:
            return "Il n'y a pas de minuteur en cours."
        if not secondes:
            return "Minuteur arrêté."

        def sonne():
            self.minuterie = None
            subprocess.Popen(["/usr/bin/afplay", "/System/Library/Sounds/Glass.aiff"])
            self.ecran.message("Le temps est écoulé.", True)
            self.voix.ajoute("Le temps est écoulé.")
            for _ in range(3):  # muette ou non, un minuteur doit s'entendre
                subprocess.run(["/usr/bin/afplay", "/System/Library/Sounds/Glass.aiff"])
        self.minuterie = threading.Timer(secondes, sonne)
        self.minuterie.daemon = True
        self.minuterie.start()
        m, s = divmod(secondes, 60)
        return "C'est parti pour " + " ".join(x for x in (f"{m} minute{'s' if m > 1 else ''}" if m else "", f"{s} secondes" if s else "") if x) + "."

    def fait_connaissance(self):
        """Six questions courtes, à la voix. Chaque réponse va droit dans son champ. « Je passe » saute, « stop » arrête, et ce qui est déjà dit reste gardé."""
        sues, retenu, muettes = self.fiche.champs()[0], [], 0
        questions = [(k, q) for k, q in coeur.Fiche.QUESTIONS if k not in sues] or list(coeur.Fiche.QUESTIONS)
        for i, (champ, question) in enumerate(questions):
            dit = self.demander(("On fait connaissance. Tu peux dire « je passe » ou « stop » à tout moment.\n" if i == 0 else "") + question, ordre=champ != "Comment me parler")
            if re.fullmatch(r"(ca suffit|on arrete( la)?|laisse tomber|j ai pas envie|plus tard|une autre fois)", norm(dit)):
                break
            muettes = 0 if dit else muettes + 1
            if muettes == 2:
                break
            v = self.fiche.repond(champ, dit) if dit else ""
            if v:
                retenu.append(v)
        if not retenu:
            return "D'accord, une autre fois. Tu peux aussi l'écrire : bouton « Me présenter » dans les réglages."
        return "Merci, c'est retenu sur ce Mac : " + ", ".join(retenu) + ". Tu peux tout corriger dans « Me présenter »."

    trouves = (0, [])  # les fichiers qu'elle vient d'afficher
    dernier_nom = ""  # le fichier cherché en dernier : « cherche dans mon Finder »

    def trouve_fichier(self, nom, genre, mode):
        """Cherche partout sur le Mac, sans IA, et montre ce qu'elle a trouvé."""
        m = self.mac
        nom = nom or self.dernier_nom
        if not nom:
            nom = coeur.nettoie(self.demander("Quel fichier ?")).strip(" .")
            if not nom:
                return "D'accord, on laisse ça."
        self.dernier_nom, self.trouves = nom, (0, [])
        self.ecran.etat("agit")
        self.ecran.progres(f"Je cherche {nom} sur ton Mac")
        l = m.cherche_partout(nom, genre)
        ou = lambda p: coeur.NOMS_DOSSIERS.get(os.path.basename(os.path.dirname(p)), os.path.basename(os.path.dirname(p)))
        if not l:
            l = m.carte.dans_le_texte(nom)
            if not l:
                return f"Je n'ai rien trouvé qui s'appelle « {nom} » sur ce Mac. Donne-moi un autre mot du nom, ou épelle-le."
            tete = f"Aucun nom ne correspond à « {nom} », mais ces documents en parlent :"
        else:
            tete = ""
        self.trouves = (time.time(), l)
        self.memoire.sensible = True
        p, notes = l[0], getattr(m, "notes_fichiers", {})
        clair = not tete and (len(l) == 1 or notes.get(p, 0) - notes.get(l[1], 0) >= 0.2)
        if clair or tete == "" and os.path.isdir(p) and genre == "dossier" or mode == "lire":
            if os.path.isdir(p) or mode != "montrer":
                rep = m.ouvre_chemin(p)
                if mode == "lire" and rep.startswith("Ce fichier"):
                    self.trouves = (0, [])  # refusé : rien à lire
                    return rep
            else:
                m.montre_fichier(p)
                rep = ""
            self.memoire.parle_de("fichier", f"{os.path.basename(p)}, dans {ou(p)}", "")  # son texte n'a pas été lu
            if rep.startswith("Ce fichier"):
                return rep
            autres = [x for x in l[1:4]] if not clair else []
            return self.decrit(p) + (" Dis « ouvre-le » pour l'ouvrir." if not rep else "") + ("\nIl y a aussi :\n" + "\n".join(f"{i + 2}. {os.path.basename(x)}, dans {ou(x)}" for i, x in enumerate(autres)) if autres else "")
        m.montre_fichier(p)
        return (tete or f"J'en ai trouvé {len(l)} :") + "\n" + "\n".join(f"{i + 1}. {os.path.basename(x)}{' (dossier)' if os.path.isdir(x) else ''}, dans {ou(x)}" for i, x in enumerate(l)) + "\nDis : ouvre le premier."

    @staticmethod
    def decrit(p):
        """« OMEGA, un dossier de 12 éléments dans Documents. » Rien n'est inventé : ce que le disque en dit."""
        ou = coeur.NOMS_DOSSIERS.get(os.path.basename(os.path.dirname(p)), os.path.basename(os.path.dirname(p)))
        nom = os.path.basename(p)
        if os.path.isdir(p):
            try:
                dedans = sorted(x for x in os.listdir(p) if not x.startswith("."))
            except OSError:
                return f"{nom}, un dossier rangé dans {ou}."
            n = len(dedans)
            return f"{nom}, un dossier rangé dans {ou}. " + (f"Il contient {n} élément{'s' if n > 1 else ''} : {', '.join(dedans[:5])}{'…' if n > 5 else ''}." if n else "Il est vide.")
        try:
            t = time.localtime(os.path.getmtime(p))
            date = f", modifié le {t.tm_mday:02d}/{t.tm_mon:02d}/{t.tm_year}"
        except OSError:
            date = ""
        return f"{nom}, rangé dans {ou}{date}."

    def courrier(self, quoi, *a, par_nom=False):
        """Lire mails et messages sans IA."""
        self.memoire.sensible = True
        c = self.mac.courrier
        if quoi == "mails":
            return coeur.dis_mails(c.recus())
        if quoi == "envoyes":
            l = c.dans_boite("envoyés", a[0])
            n, vus, total = c.compte if a[0] else (0, 0, 0)
            if len({m["de"] for m in l}) == 1 and "@" not in (a[0] or "@"):
                a = (l[0]["de"],)
            tete = f"{n} mail{'s' if n > 1 else ''} envoyé{'s' if n > 1 else ''} à {a[0]}" + (f", parmi les {vus} plus récents" if vus < total else "") + (", les derniers : " if n > 8 else " : ")
            return (tete if a[0] else "Tes derniers mails envoyés : ") + " ".join(f"{'' if a[0] else m['de'] + ', '}{m['quand']} : {m['sujet'].rstrip('.') or 'sans objet'}." for m in l[:8])
        if quoi == "dis_lui":
            texte, devant = a[0][:1].upper() + a[0][1:], str(self.mac.appli().bundleIdentifier())
            if devant == "com.apple.mail":
                return c.repond_mail(texte)
            if devant == "com.apple.MobileSMS":
                return c.ecrit_message("", texte)
            if re.search(verrou.CHATS, devant.lower()):
                return self.mac.ecrire_chat(texte)
            return "Je ne vois pas la conversation à laquelle répondre. Affiche-la pour que je prépare le brouillon."
        if quoi == "adresse_de":
            l = c.trouve_adresse(a[0])
            return " ; ".join(f"{n} : {x}" for n, x in l) + "." if l else f"Je ne trouve pas {a[0]} dans tes mails."
        if quoi == "boite":
            c.boite()
            return ""
        if quoi == "jette_mail":
            return c.jette()
        if quoi in ("mail", "mail_ouvert"):
            m = c.ouvre_mail(*a[:2], par_nom=par_nom) if quoi == "mail" else c.lit_mail()
            self.memoire.parle_de("mail", f"Mail de {m['de']}, {m['quand']}, sujet : {m['sujet']}", m["texte"] + m.get("fil", ""), str(self.mac.appli().localizedName()))
            if quoi == "mail" and a[2]:  # « montre-moi » : il est à l'écran, inutile de tout lire à voix haute
                return f"Voilà. De {m['de']}, {m['quand']} : {m['sujet'].rstrip('.')}. Dis « lis ce mail » pour l'écouter."
            t = " ".join(m["texte"].split("\n"))
            court = t if len(t) <= 900 else t[:t.rfind(" ", 0, 900)] + "… Il continue. Dis « résume ce mail » si tu veux l'essentiel."
            return (f"De {m['de']}. {m['sujet'].rstrip('.')}. " if m["de"] else "") + (court or "Il ne contient pas de texte, seulement des images.")
        if quoi == "recents_mail":
            qui, nb = a
            mails = c.recus(110 if qui else nb)
            if qui:
                mails = [x for x in mails if courrier.ressemble(qui, x["de"]) >= .95][:nb]
            return "\n".join(f"{x['de']}, {x['quand']} : {x['sujet']}" for x in mails) or "Aucun mail correspondant."
        if quoi in ("dernier_message", "recents_messages") or (quoi == "messages" and len(a) > 1):
            qui, nb, rang = a if quoi == "recents_messages" else (a[0] if a else "", 1, 1)
            recus = c.recus_messages(nb, qui, rang)
            texte = "\n".join(f"{nom} : {t}" for nom, t in recus)
            self.memoire.parle_de("messages", f"Conversation avec {recus[0][0]}", texte, "Messages")
            return texte
        if quoi == "conversation":
            return f"Voilà la conversation avec {c.ouvre_conversation(a[0])}."
        if quoi == "conversations":
            l = c.conversations(8)
            neufs = [x for x in l if x["neuf"]]
            return (f"{len(neufs)} conversation{'s' if len(neufs) > 1 else ''} non lue{'s' if len(neufs) > 1 else ''}. " if neufs else "Rien de nouveau. Les dernières : ") + " ".join(f"{x['qui']} : {x['dernier'][:140].rstrip('.')}." for x in (neufs or l[:3])[:4])
        qui, l = c.lit_messages(a[0], maxi=12)
        self.memoire.parle_de("messages", f"Conversation avec {qui}", "\n".join(f"{'Elle (la personne que tu aides)' if x['qui'] == 'toi' else x['qui']} : {x['texte']}" for x in l), str(self.mac.appli().localizedName()))
        siens = [x for x in l if x["qui"] != "toi"][-(a[1] if len(a) > 1 else 3):]
        return f"{qui} : " + " ".join(x["texte"].rstrip(".") + "." for x in siens) if siens else f"Je ne vois pas de texte récent de {qui}, peut-être des images ou des messages vocaux."

    def _garde_la_carte(self):
        """macOS vient de donner accès aux dossiers : la carte des fichiers se tient désormais à jour toute seule, et se prépare dès l'ouverture."""
        if not CONF.get("dossiers") and self.mac.carte.accord is True:
            CONF["dossiers"] = True
            sauve_config()
            threading.Thread(target=self.mac.carte.tient_a_jour, daemon=True).start()

    def traiter(self, phrase):
        """Une demande, du début à la fin. Le journal n'en garde que des durées."""
        debut, compte = time.time(), getattr(self.ia, "compte", None)
        if compte is not None:
            compte.update(appels=0, temps=0.0, premier=0.0, lus=0, cache=0)
        self.mac.temps_ecran = 0.0
        try:
            self._une_demande(phrase)
        finally:
            self.mac.cible = None
            c = compte or {}
            if c.get("appels"):
                note(f"demande : {time.time() - debut:.1f} s, écran {self.mac.temps_ecran:.1f}, IA {c['appels']} fois {c['temps']:.1f}, premier mot {c['premier']:.2f}, lus {c['lus']} dont {c['cache']} déjà en mémoire")
            else:
                note(f"demande : {time.time() - debut:.1f} s, écran {self.mac.temps_ecran:.1f}, sans IA")

    def _une_demande(self, phrase):
        self.mac.nouvelle_demande()
        self.memoire.rafraichit()  # le lendemain, « recommence » ne rejoue pas la veille
        self.memoire.sensible = False
        self.voix.forcee = bool(re.search(r"(?<!pas a )(?<!pas )voix haute", norm(phrase)))  # muette par défaut, sauf si elle le demande pour cette fois
        try:
            self._traiter(phrase)
        except EnvoiRefuse as e:  # verrou d'envoi : la demande s'arrête là, sans chercher un autre chemin
            self.memoire.retiens(phrase, str(e))
            self.dire(str(e))
        finally:
            self.mac.range_onglets()
            self._garde_la_carte()
            self.voix.forcee = False
            self.a_chauffer = True

    def _mon_texte_est_la(self):
        """La dernière dictée a-t-elle vraiment écrit, et rien n'a-t-il changé depuis ? Sinon « annuler » effacerait son travail à elle."""
        if not self.pose:
            return False
        quand, avant = self.pose
        return self.mac.trace() == avant and (avant[2] is not None or time.time() - quand < 60)

    def _traiter(self, phrase):
        # Une désignation ne vaut que pour la demande de clic qui suit.
        if getattr(self.mac, "repere", None):
            suite = coeur.comprends(phrase)
            if suite != [(None, ("ici",))] and not (suite == [(None, ("lien_courant",))] and "ce lien" in norm(phrase)):
                self.mac.repere = None
        local = coeur.lecture_privee(phrase)
        if local:
            self.memoire.sensible = True
            if local[0] == "interprete_messages":
                try:
                    choix = self.ia(coeur.LECTURE_MESSAGES, phrase, self.veille, maxi=12)
                except (RuntimeError, TimeoutError):
                    choix = ""
                local = coeur.choix_message(phrase, choix)
            if not local:
                rep = "Je n’ai pas identifié le message. Dis « ouvre mon dernier SMS » ou précise le contact."
            else:
                rep = self.executer(local, phrase)
            self.memoire.retiens(phrase, rep)
            return self.dire(rep)
        if coeur.verification_signature(phrase):
            self.ecran.progres("Je vérifie le lien du mail")
            self.memoire.sensible = True
            try:
                sujet = self.memoire.sujet_de(phrase)
                recent = self.memoire.sujet
                if not sujet and recent and recent["genre"] == "mail" and self.memoire.tours - recent["tour"] <= 1:
                    sujet = recent
                if self.mac._navigateur_devant() and self.mac._fenetre_privee():
                    rep = "Je ne peux pas garantir que Mail ouvrira le lien dans cette fenêtre privée."
                elif (not sujet or sujet["genre"] != "mail") and self.mac.appli().bundleIdentifier() != "com.apple.mail" and not re.search(r"\b(mail|courriel)\b", norm(phrase)):
                    rep = "Je ne sais pas de quel lien il s’agit. Affiche le mail concerné."
                else:
                    rep = self.mac.courrier.verifie_signature(sujet, phrase)
            except courrier.Souci as err:
                rep = str(err)
            self.memoire.retiens(phrase, rep)
            return self.dire(rep)
        if gestes.suite_visuelle(phrase) and self.memoire.horloge() - self.memoire.quand < 120:
            for precedente, _ in reversed(self.memoire.echanges):
                if gestes.a_voir(precedente):
                    rep = self.voir("Regarde la nouvelle image. " + precedente + " " + phrase)
                    self.memoire.retiens(phrase, rep)
                    return self.dire(rep)
                if not gestes.suite_visuelle(precedente):
                    break
        rep = self.traite_trains(phrase) or self.traite_mots(phrase)
        if rep:
            self.memoire.rafraichit()
            self.memoire.retiens(phrase, rep)
            return self.dire(rep)
        trouve = self.cherche_sur(phrase)
        if trouve and not trouve[1]:
            self.memoire.rafraichit()
            self.memoire.retiens(phrase, trouve[0])
            return self.dire(trouve[0])
        ordres = coeur.comprends(phrase, self.mac.noms_applis()) if not trouve else None
        recherche = web.demande_recherche(phrase, ordres) if not trouve else None
        if recherche:
            sujet, navigateur = recherche
            try:
                reponse = self.ia(web.CONSIGNE_RECHERCHE, sujet, self.veille, maxi=100)
                plan = web.plan_recherche(sujet, reponse)
            except (RuntimeError, TimeoutError):
                plan = None
            if not plan:
                return self.dire("Je n’ai pas identifié ce que tu veux chercher sur Internet.")
            if navigateur and norm(self.mac.appli().localizedName()) != norm(navigateur):
                self.mac.ouvrir(navigateur)
            self.cherche_ = plan[1]
            rep = web.recherche_guidee(self.mac, plan, self.veille, self.ecran.progres, web.budget(sujet))
            self.memoire.retiens(phrase, rep)
            return self.dire(rep)
        origine = coeur.reprise(phrase, self.memoire)
        if origine and not ordres:  # elle insiste : si sa première demande était un ordre direct, on le refait
            avant = coeur.comprends(origine, self.mac.noms_applis())
            ordres = avant if avant and len(avant) == 1 and avant[0][1][0] in ("site_de", "mail", "images", "conversation", "onglet", "dicter", "ouvrir", "trouve_fichier") and not self.memoire.sujet_de(origine) else None
            if ordres and ordres[0][1][0] == "dicter" and self._mon_texte_est_la():
                self.mac.commande("annuler")  # ce qui a été mal écrit s'en va d'abord
        dits = []
        for i, (appli, cmd) in enumerate(ordres or []):
            if appli and norm(self.mac.appli().localizedName()) != norm(appli):
                self.mac.ouvrir(appli)
            rep = self.executer(cmd, phrase)
            if rep is None:  # l'IA reprend, en sachant ce qui est déjà fait
                ordres = None
                if i:
                    phrase += f" (déjà fait : les {i} premières actions)"
                break
            if rep:
                dits.append(rep)
        if ordres:
            rep = " ".join(dits)
            if any(c[0] == "presente" for _, c in ordres) and coeur._SECRET.search(norm(phrase)):
                phrase = "je me présente"  # le secret ne reste ni dans la conversation, ni dans ce que lit l'IA
            if any(c[0] in ("oublier_conversation", "oublier") for _, c in ordres):
                return self.dire(rep)
            self.memoire.rafraichit()
            self.memoire.retiens(phrase, rep)
            return self.dire(rep)
        deja = ["site de recherche ouvert, les résultats sont affichés"] if trouve else []
        if ordres is None and not trouve and not coeur.objectif_lien(phrase) and " (déjà fait" not in phrase and coeur.nature(phrase) == "etapes" and not coeur.depart(phrase):
            for appli, cmd in coeur.debut_direct(phrase, self.mac.noms_applis()):  # le début évident n'attend pas l'IA
                if appli and norm(self.mac.appli().localizedName()) != norm(appli):
                    self.mac.ouvrir(appli)
                if self.executer(cmd, phrase) is None:
                    break
                deja.append(" ".join(str(x) for x in cmd))
            if not deja:
                self.voix.ajoute("Je m'en occupe.")
        # Un nom de commande de l'application, dit tel quel : inutile de réfléchir.
        titre = self.mac.trouve_menu(coeur.nettoie(phrase), 0.95) if ordres is None and len(phrase.split()) <= 7 else None
        if titre and not coeur.grave(titre, phrase) and not coeur.rate(self.mac.menu(titre)):
            self.memoire.retiens(phrase, f"« {titre} » lancé")
            return self.dire("")
        voulu = coeur.mail_a_lire(phrase) if not deja and not self.memoire.sujet_de(phrase) else None
        if voulu is not None:  # l'IA résumerait sinon le titre vu dans la liste, sans ouvrir le mail
            self.ecran.etat("agit")
            self.ecran.progres("J'ouvre le mail")
            try:
                m = self.mac.courrier.ouvre_mail(*voulu) if voulu else self.mac.courrier.lit_mail()
                self.memoire.parle_de("mail", f"Mail de {m['de']}, {m['quand']}, sujet : {m['sujet']}", m["texte"] + m.get("fil", ""), str(self.mac.appli().localizedName()))
                if m["texte"]:
                    self.memoire.sujet["impose"] = True
            except Souci as err:
                if voulu:
                    self.memoire.retiens(phrase, str(err))
                    return self.dire(str(err))
        debut_agent = time.monotonic()
        rep = coeur.agent(phrase, self.mac, self.reflechit, self.demander, self.confirmer, memoire=self.memoire, souvenirs=self.souvenirs, suivi=self.ecran.progres, deja=deja, fiche=self.fiche)
        if not str(rep or "").strip() and time.monotonic() - debut_agent >= 4:
            rep = "Je n’ai pas pu vérifier le résultat. Regarde où j’en suis avant de recommencer."
        if getattr(rep, "dite", False):
            self.ecran.message(str(rep), True)  # version définitive : le message suivant ne la remplacera pas
            self.attend_la_fin()
            self.ecran.etat("veille")
        else:
            self.dire(rep)

    def dicter_en_continu(self, phrase):
        n = norm(coeur.reveil(phrase, CONF["nom"])[1])
        if re.fullmatch(r"((fin|termine|arrete|stop)( de)?( la)? dictee|stop|arrete( toi| d ecrire| de noter)?)( (s il te plait|merci))?", n) or coeur.est_stop(phrase):
            self.dictee = False
            return self.dire("C'est noté.")
        cmd = coeur.interprete(coeur.nettoie(phrase))
        if cmd and cmd[0] in ("supprime_texte", "remplace") or cmd == ("commande", "annuler"):
            rep = self.executer(cmd, phrase)
            return self.dire(rep if rep != "C'est corrigé." else "", "dictee")
        coupe = re.search(r"(?:(?:^|[.,;!?…])\s*fin de (?:la )?dictée|[\s,.]*(?<!en )(?<!la )(?<!chaque )\bfin de dictée)(?:[\s,.]+(?:merci|voilà|pistache|s'il te pla[iî]t))*[\s.!?…]*$", phrase, re.I)  # « fatigué à la fin de la dictée » est du texte
        if coupe:
            phrase, self.dictee = phrase[:coupe.start()], False
        r = self.mac.dicter(coeur.mise_en_forme(phrase)) if phrase.strip() else "Noté."
        if r != "Noté.":
            self.dictee = False
            return self.dire(r)
        self.ecran.message(phrase, False)
        self.dire("C'est noté.") if coupe else self.ecran.etat("dictee")

    # ------------------------------------------------------------ boucle principale
    def boucle(self):
        try:
            self.ecran.etat("demarrage")
            charge, debut = self.charge, time.time()

            def moteur():  # le moteur et les oreilles se chargent en même temps
                try:
                    charge["ia"] = Moteur(DONNEES, coeur.CONSIGNES, plafond_memoire=CONF.get("memoire_gb"))
                    p = getattr(charge["ia"], "protection", None)
                    if p:  # diagnostic seulement : RAM, modèle, version, mode et plafond — jamais de secret ni de conversation
                        note(f"moteur : RAM {p.get('ram_go')} Go, modèle {p.get('modele') or 'défaut E4B'}, oMLX {p.get('version_omlx') or 'version inconnue'}, protection {p.get('mode')}" + (f", plafond {p.get('plafond_go')} Go" if p.get('mode') == "gb" else ", sans plafond"))
                    note(f"moteur prêt en {time.time() - debut:.1f} s")
                except Exception as e:
                    charge["erreur"] = e
            fil = threading.Thread(target=moteur, daemon=True)
            fil.start()
            self.oreille = Oreille(self.mac.noms_applis, self.noms_connus)
            note(f"oreilles prêtes en {time.time() - debut:.1f} s")
            self.ecran.a_micro = self.oreille.micro
            if not self.ecran.micro_actif:  # coupé pendant le démarrage
                self.oreille.micro(False)
            self.oreille.a_l_avance, self.oreille.appelle = self.mac.prepare, self._appelee
            self.mac.noms_applis()  # liste des apps préparée d'avance
            if CONF.get("dossiers"):  # accès déjà donné : la carte des fichiers se prépare d'avance, sans rien demander
                threading.Thread(target=self.mac.carte.tient_a_jour, daemon=True).start()
            threading.Thread(target=vue.echauffe, daemon=True).start()
            fil.join()
            if "erreur" in charge:
                raise charge["erreur"]
            self.ia = charge["ia"]
            self.ecran.isole(self.ia.isole, VERSION)
        except Exception as e:
            print(traceback.format_exc(), file=sys.stderr, flush=True)
            self.ecran.message(f"Je n'ai pas réussi à démarrer ({type(e).__name__}). Relance l'installation, ou regarde la partie « En cas de problème » du LISEZ-MOI.", True)
            return self.ecran.etat("erreur")
        if not AS.AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": True}):
            self.ecran.etat("autorisation")
            self.ecran.message("Il me manque une autorisation. Ouvre Réglages Système, Confidentialité et sécurité, Accessibilité, puis active Pistache. Je continue toute seule ensuite.", True)
            while not AS.AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": False}):
                time.sleep(1)
        marque = os.path.join(DONNEES, "dossiers-demandes")  # retirée par l'installateur quand macOS doit tout redemander
        if not os.path.exists(marque):  # une seule fois : macOS demande l'accès aux dossiers dès l'installation
            for d in ("Documents", "Desktop", "Downloads"):
                try:
                    os.listdir(os.path.expanduser(f"~/{d}"))
                except OSError:
                    pass
            if not vue.permise():
                vue.demande_permission()  # posée pendant l'installation, plutôt qu'à la première question sur l'écran
            open(marque, "w").close()
        note("prête")
        self.dire("Je suis prête.")
        while True:
            try:
                self.un_tour()
            except Interrompu:
                self.voix.tais_toi()
                self.memoire.retiens("(elle t'a interrompue)", "")
                self.dire("" if self.en_attente or self.coupee_par_nom or not self.tapees.empty() else "D'accord, j'arrête.")
            except Exception as e:  # jamais ce qui a été dit : seulement le type d'erreur et sa ligne
                ou = [f"{os.path.basename(f.filename)}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)][-3:]
                print(time.strftime("%H:%M:%S"), type(e).__name__, ou, file=sys.stderr, flush=True)
                self.dictee = False
                self.dire("Quelque chose a coincé. Jette un œil à l'écran, et redemande-moi.")

    def compresse(self):
        """Pendant un silence : résume le début de la conversation. Sa voix passe avant."""
        try:
            self.memoire.compresse(lambda message: self.ia(coeur.CONSIGNES, message, self.veille))
        except Interrompu:
            pass
        except RuntimeError:
            self.memoire.compresse(lambda message: "")

    a_chauffer = False

    def chauffe(self):
        """Pendant un silence : le moteur relit la conversation d'avance. La prochaine demande n'a plus qu'à lire ce qui est nouveau. Sa voix passe avant."""
        d = coeur.prefixe(self.memoire)
        if len(d) < 400:
            return
        try:
            self.ia(coeur.CONSIGNES, d, self.veille, maxi=1)
        except (Interrompu, RuntimeError):
            pass

    def un_tour(self):
        self.mac.suit()
        if self.oreille.muet > 250 and self.oreille.actif:
            self.ecran.message("Je n'entends rien. Vérifie que Pistache est autorisée dans Réglages Système, Confidentialité et sécurité, Microphone.", True)
            self.oreille.muet = -10 ** 6
        phrase = self.ecoute(1, self.dictee, *([True] if time.time() < self.defile_fin else []))
        self._remet_son()
        tapee = isinstance(phrase, Tape)
        if not phrase:
            if self.dictee:
                return  # ses phrases passent avant : un calcul en cours les avalerait
            if self.memoire.a_compresser():
                self.compresse()
                self.a_chauffer = True
            elif self.a_chauffer:
                self.a_chauffer = False
                self.chauffe()
            return
        if self.dictee and (not tapee or re.fullmatch(r"(fin|termine|arrete|stop)( de)?( la)? dictee", norm(phrase))):
            return self.dicter_en_continu(phrase)
        appelee, reste = coeur.reveil(phrase, CONF["nom"])
        if self.pause:
            if not tapee and self.dictee:
                self.dictee = False
            if tapee or appelee and re.match(r"(reprends|reveille toi|ecoute|tu es la)", norm(reste)):
                self.pause = False
                self.dire("Je suis là.")
            return
        if not appelee and getattr(self, "grille", None) and time.time() < self.fin_grille and (coeur.interprete(phrase) or [""])[0] == "numero":
            appelee, reste = True, phrase  # la grille affichée demande un numéro : c'est une question, seul un numéro y répond
        if (appelee or tapee) and time.time() < self.defile_fin:  # la même chose, écrite ou dite avec son nom
            g = gestes.pendant_defilement(reste if appelee else phrase)
            if g and g[0] == "vitesse":
                self.mac.nouvelle_demande()
                return self.dire(self.defile(g[1]))
            if g and g[0] == "la":
                if not g[1]:
                    return self.ecran.etat("veille")
                reste = g[1]
        if not (appelee or tapee) and time.time() < self.defile_fin:  # elle vient de faire défiler : la suite se dit sans son nom
            g = gestes.pendant_defilement(phrase)
            if g and g[0] == "sens":
                self.defile_fin = time.time() + 30
                self.mac.nouvelle_demande()
                self.mac.defiler(*(self.dernier_defil if norm(phrase) in ("encore", "continue") else (g[1], 1)))
                return self.ecran.etat("veille")
            if g and g[0] == "la" and g[1]:
                appelee, reste = True, g[1]
            elif not g:
                c = coeur.comprends(phrase, self.mac.noms_applis())
                if c and len(c) == 1 and coeur.est_ordre(phrase) and (c[0][1][0] in ("resultat", "ici", "retour", "defiler", "defile_doucement") or
                                                                      c[0][1][0] == "cliquer" and re.match(r"clique\b", norm(phrase)) and coeur.trouve(self.mac.regarder()["elements"], c[0][1][1])):  # « va chercher le pain » n'est pas pour elle
                    appelee, reste = True, phrase
        if not (appelee or tapee):
            return  # personne n'a dit « Pistache » : ça ne la concerne pas, c'est oublié aussitôt
        reste = coeur.repare(reste)
        if not tapee and coeur.parle_d_elle(reste):
            return self.ecran.etat("veille")  # « Pistache, parce qu'il faut… » : on parle d'elle, pas à elle
        if coeur.est_stop(phrase):
            if self.dictee:  # « stop » écrit, ou le bouton d'arrêt, pendant une dictée
                self.dictee = False
                return self.dire("C'est noté.")
            return self.ecran.etat("veille")
        if not norm(reste):
            self.ecran.etat("ecoute")  # un petit son, pas de « Oui ? » : elle peut continuer sa phrase sans attendre, rien n'est perdu
            if CONF["voix"]:
                subprocess.Popen(["/usr/bin/afplay", "-v", "0.5", "/System/Library/Sounds/Tink.aiff"])
            suite = self.ecoute(REPONSE, libre=True)
            if not suite or not isinstance(suite, Tape) and coeur.parle_d_elle(suite):
                return self.ecran.etat("veille")
            reste = coeur.reveil(suite, CONF["nom"])[1]
        self.ecran.message(reste, False)
        self.ecran.etat("agit")
        self.traiter(reste)


# ---------------------------------------------------------------- démarrage et arrêt
def desinstalle(avec_modeles):
    """Met l'application à la corbeille et efface ce qu'elle a créé."""
    if avec_modeles:
        try:
            import menage
            menage.retire(DONNEES)
        except Exception as e:
            note(f"modèles non retirés : {type(e).__name__}")
    corbeille = os.path.expanduser("~/.Trash/Pistache " + time.strftime("%Y-%m-%d-%H%M%S"))
    for f in ("souvenirs.txt", "fiche.txt", "savoir-faire.txt", "config.json"):  # récupérables, comme l'application
        if os.path.exists(os.path.join(DONNEES, f)):
            for ou in (corbeille, os.path.expanduser("~/Souvenirs de Pistache")):  # si macOS refuse la corbeille : un dossier visible, jamais l'effacement
                try:
                    os.makedirs(ou, exist_ok=True)
                    shutil.move(os.path.join(DONNEES, f), os.path.join(ou, f))
                    break
                except OSError:
                    continue
            else:
                raise OSError("souvenirs non mis de côté")
    try:  # les identifiants qu'elle a rangés sous son nom, et seulement ceux-là
        import trousseau
        for site, _ in trousseau.sites():
            trousseau.oublie(site)
    except Exception:
        pass
    shutil.rmtree(DONNEES, ignore_errors=True)
    for d in ("Caches", "Logs"):
        shutil.rmtree(os.path.expanduser(f"~/Library/{d}/Pistache"), ignore_errors=True)


def note(texte):
    """Journal technique : des heures et des événements, jamais ce qui a été dit."""
    print(time.strftime("%H:%M:%S"), texte, file=sys.stderr, flush=True)


def ouvre_journal():
    dossier = os.path.expanduser("~/Library/Logs/Pistache")
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, "journal.txt")
    try:
        os.replace(chemin, os.path.join(dossier, "journal-precedent.txt"))  # garde la session d'avant, utile si elle s'est fermée seule
    except OSError:
        pass
    sys.stderr = open(chemin, "w", buffering=1)
    faulthandler.enable(sys.stderr)
    faulthandler.register(signal.SIGTERM, sys.stderr, chain=True)
    threading.excepthook = lambda x: note(f"fil arrêté : {x.exc_type.__name__} " + " ".join(f"{os.path.basename(f.filename)}:{f.lineno}" for f in traceback.extract_tb(x.exc_traceback)[-4:]))


def principal():
    os.makedirs(DONNEES, exist_ok=True)
    reseau.verrouille()
    ouvre_journal()
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)  # sinon une connexion coupée avec le moteur ferme l'application sans un mot
    note(f"version {VERSION}")
    charge_config()
    ecran = Interface(CONF, sauve_config)
    p = Pistache(ecran, Mac())
    p.mac.pointe = ecran.pointe
    verrou.AS.indique = p.mac.indique_element
    ecran.a_texte = p.tapees.put
    p.mac.demande_secret = ecran.demande_identifiants
    ecran.a_desinstaller = desinstalle

    def fin():
        note(f"fermeture demandée : {ecran.raison}")
        p.voix.tais_toi()
        p._remet_son()
        if p.oreille:
            p.oreille.micro(False)
        if p.ia or p.charge.get("ia"):
            (p.ia or p.charge["ia"]).fermer()

    ecran.a_la_fin = fin
    threading.Thread(target=p.boucle, daemon=True).start()
    lance_application()


if __name__ == "__main__":
    principal()
