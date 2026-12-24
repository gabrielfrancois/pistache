"""Le moteur d'IA : oMLX, lancé en privé sur ce Mac. Rien n'est écrit sur le disque, rien n'est ouvert au réseau."""
import hashlib
import http.client
import json
import os
import queue
import secrets
import shutil
import signal
import socket
import subprocess
import threading
import time

from reseau import PROFIL


def port_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Moteur:
    _relance = threading.Lock()

    def __init__(self, base, consignes, omlx=None, port=None):
        self.port, self.proc, self.base, self.consignes_lues = port or port_libre(), None, base, None
        self.dossier = os.path.join(base, "moteur")
        os.makedirs(self.dossier, exist_ok=True)
        self.cle = self._cle()
        self.omlx = omlx or next((p for p in (os.path.join(base, "omlx", "bin", "omlx"), "/opt/homebrew/bin/omlx", os.path.expanduser("~/.omlx/bin/omlx")) if os.path.exists(p)), "omlx")
        self._orphelins()
        self.stats = {"attente": 0, "debit": 0, "lus": 0, "cache": 0}
        self.compte = {"appels": 0, "temps": 0.0, "premier": 0.0, "lus": 0, "cache": 0}  # pour une demande entière : des durées, rien d'autre
        self.derniere = time.time()
        self._regle()
        self.modeles = self._modeles()
        self.isole = self._verrou_disponible()
        self.consignes_lues = self._apprend(consignes) if self.isole else None
        self._lance()
        try:
            self.modele = self._attend()
        except RuntimeError:
            if not self.isole:
                raise
            self.isole, self.consignes_lues = False, None  # ce Mac refuse le verrou : le moteur reste hors ligne par réglage, et l'écran le dit
            self.fermer()
            self._lance()
            self.modele = self._attend()
        self._echauffe(consignes)

    def _echauffe(self, consignes):
        # Deux lectures différentes : le moteur garde alors en mémoire les consignes seules, prêtes pour n'importe quelle demande.
        for essai in ("Elle dit : bonjour", "Écran : rien. Elle dit : tu es là ?"):
            self(consignes, essai, lambda: None, maxi=4)

    def _version_moteur(self):
        """Le nom de sa fiche d'installation, qui porte le numéro de version : dans la copie pour un autre Mac, le chemin ne change jamais."""
        import glob
        r = os.path.dirname(os.path.dirname(os.path.realpath(self.omlx)))
        return " ".join(sorted(os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(r), "lib", "python*", "site-packages", "omlx-*.dist-info"))))

    def _apprend(self, consignes):
        """Les consignes déjà lues, gardées sur le disque pour ne pas les relire à chaque ouverture. Consignes, modèle ou moteur différents : l'ancien dossier est effacé et refait.
        Le moteur n'y écrit qu'ici, avec deux phrases neutres. Ensuite macOS lui interdit d'y écrire : ni parole ni écran ne peuvent y entrer."""
        tout = os.path.join(os.path.realpath(self.dossier), "consignes")
        cle = hashlib.sha256("\0".join((consignes, os.path.realpath(os.path.join(self.base, "modeles", "ia", "pistache")), os.path.realpath(self.omlx), self._version_moteur())).encode()).hexdigest()[:16]
        ici = os.path.join(tout, cle)
        if os.path.exists(os.path.join(ici, "complet")):
            return ici
        shutil.rmtree(tout, ignore_errors=True)
        try:
            os.makedirs(ici, mode=0o700)
            self.consignes_lues = ici
            self._lance(apprend=True)
            self.modele = self._attend()
            self._echauffe(consignes)
            time.sleep(0.5)
            self.fermer()
            open(os.path.join(ici, "complet"), "w").close()
            return ici
        except (OSError, RuntimeError):  # tant pis : elles seront lues à chaque ouverture, comme avant
            self.fermer()
            shutil.rmtree(tout, ignore_errors=True)
            return None

    def _orphelins(self):
        """Arrête un moteur oublié par une session précédente. oMLX change de nom une fois lancé : on le reconnaît au journal qu'il tient ouvert."""
        subprocess.run(["pkill", "-f", self.dossier], capture_output=True)
        journal = os.path.join(self.dossier, "logs", "crash.log")
        for s in (signal.SIGTERM, signal.SIGKILL):
            try:
                pids = [int(x) for x in subprocess.run(["/usr/sbin/lsof", "-t", journal], capture_output=True, text=True, timeout=10).stdout.split() if int(x) != os.getpid()]
            except (OSError, ValueError, subprocess.TimeoutExpired):
                return
            if not pids:
                return
            for pid in pids:
                try:
                    os.kill(pid, s)
                except OSError:
                    pass
            fin = time.time() + 4
            while time.time() < fin and any(self._vit(p) for p in pids):
                time.sleep(0.1)

    @staticmethod
    def _vit(pid):
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def _regle(self):
        """Le modèle est épinglé : chargé au lancement, jamais retiré de la mémoire tant que Pistache est ouverte. Il voit aussi les images."""
        with open(os.path.join(self.dossier, "model_settings.json"), "w") as f:
            json.dump({"version": 4, "models": {"pistache": {"is_pinned": True, "is_default": True, "enable_thinking": False}}}, f)

    def _modeles(self, finesse=560):
        """Le même modèle, réglé pour voir deux fois plus fin : à 280 morceaux par image il lisait « SATA » pour « BONJOUR », à 560 tout est juste, à 1120 c'est deux fois plus lent sans rien gagner.
        Le cache Hugging Face n'est pas touché : ce sont des liens, avec un seul fichier de réglage à elle."""
        source = os.path.join(self.base, "modeles", "ia", "pistache")
        reglage = os.path.join(source, "processor_config.json")
        if not os.path.exists(reglage):
            return os.path.dirname(source)
        ici = os.path.join(self.dossier, "modeles", "pistache")
        shutil.rmtree(os.path.dirname(ici), ignore_errors=True)
        os.makedirs(ici)
        for f in os.listdir(source):
            if f != "processor_config.json":
                os.symlink(os.path.realpath(os.path.join(source, f)), os.path.join(ici, f))
        with open(reglage) as f:
            c = json.load(f)
        c["image_seq_length"] = finesse
        c.setdefault("image_processor", {}).update(max_soft_tokens=finesse, image_seq_length=finesse)
        with open(os.path.join(ici, "processor_config.json"), "w") as f:
            json.dump(c, f)
        return os.path.dirname(ici)

    @staticmethod
    def _verrou_disponible():
        try:
            return subprocess.run(["/usr/bin/sandbox-exec", "-p", PROFIL, "/usr/bin/true"], capture_output=True, timeout=5).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _cache(self):
        """Mémoire réservée aux textes déjà lus. Mesuré : avec moins de 2 Go, Gemma 12B oublie ses consignes d'une question à l'autre."""
        try:
            with open(os.path.join(self.base, "modeles", "ia.txt")) as f:
                return "2GB" if "12b" in f.read().lower() else "512MB"  # E4B : mesuré, tout le fil d'une tâche y tient
        except OSError:
            return "1GB"

    def _cle(self):
        chemin = os.path.join(self.dossier, "cle")
        try:
            with open(chemin) as f:
                return f.read().strip()
        except FileNotFoundError:
            cle = secrets.token_hex(16)
            with os.fdopen(os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                f.write(cle)
            return cle

    def _lance(self, apprend=False):
        garde = self.consignes_lues
        profil = PROFIL + (f'(deny file-write* (subpath "{garde}") (subpath "{os.path.realpath(self.dossier)}/cache"))' if garde and not apprend else "")
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "OMLX_API_KEY": self.cle,
               "OMLX_HOT_CACHE_ONLY": "false" if garde else "true",  # mémoire de travail en RAM seulement. Avec les consignes gardées, c'est macOS qui interdit d'écrire
               "OMLX_HF_CACHE_ENABLED": "false",   # ne charge que le modèle de Pistache, pas les autres du cache
               "OMLX_USAGE_HISTORY": "false", "OMLX_LOG_LEVEL": "error"}
        # Un petit gardien surveille Pistache : si elle s'arrête, même brutalement, le moteur s'arrête aussi.
        gardien = ('"$@" & p=$!; trap "kill $p 2>/dev/null; exit 0" TERM INT; '
                   'while kill -0 "$PARENT" 2>/dev/null && kill -0 $p 2>/dev/null; do sleep 2; done; kill $p 2>/dev/null; wait $p')
        env["PARENT"] = str(os.getpid())
        self.proc = subprocess.Popen(
            ["/bin/sh", "-c", gardien, "moteur-pistache", *(["/usr/bin/sandbox-exec", "-p", profil] if self.isole else []), self.omlx, "serve", "--base-path", self.dossier, "--model-dir", self.modeles,
             "--host", "127.0.0.1", "--port", str(self.port), "--hot-cache-max-size", self._cache(),
             "--max-concurrent-requests", "1", "--memory-guard", "balanced", "--headless",
             *(["--paged-ssd-cache-dir", garde, "--paged-ssd-cache-max-size", "2GB"] if garde else []), *(["--hot-cache-write-through"] if apprend else [])],
            env=env, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _requete(self, methode, chemin, corps=None, delai=5, prise=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=delai)
        c.request(methode, chemin, json.dumps(corps) if corps else None,
                  {"Authorization": f"Bearer {self.cle}", "Content-Type": "application/json"})
        if prise is not None:
            prise["s"] = c.sock  # gardée dès maintenant : on peut couper pendant la lecture de la demande
        return c, c.getresponse()

    def _modele(self):
        try:
            c, r = self._requete("GET", "/v1/models")
            try:
                if r.status == 200:
                    return next(m["id"] for m in json.loads(r.read())["data"] if m["id"] == "pistache")
            finally:
                c.close()
        except (OSError, ValueError, StopIteration, LookupError, http.client.HTTPException):
            pass
        return None

    def _attend(self, delai=120):
        fin = time.time() + delai
        while time.time() < fin:
            m = self._modele()
            if m:
                return m
            if self.proc and self.proc.poll() is not None:
                break
            time.sleep(0.5)
        raise RuntimeError("moteur oMLX indisponible")

    def __call__(self, consignes, message, veille, maxi=600, flux=None):
        """Renvoie le texte produit. `veille` est appelée sans arrêt : si elle lève une exception, le calcul est coupé."""
        with self._relance:  # un seul fil le relance, l'autre attend qu'il soit prêt
            if self.proc and self.proc.poll() is not None:
                self._lance()
                self.modele = self._attend()
        corps = {"model": self.modele, "stream": True, "stream_options": {"include_usage": True}, "max_tokens": maxi, "temperature": 0.3,
                 "chat_template_kwargs": {"enable_thinking": False},
                 "messages": [{"role": "system", "content": consignes}, *(message if isinstance(message, list) else [{"role": "user", "content": message}])]}
        depart, premier, morceaux = time.time(), None, 0
        file, conn = queue.Queue(), {}

        def lit():
            try:
                c, r = self._requete("POST", "/v1/chat/completions", corps, 180, conn)
                if r.status != 200:
                    return file.put(RuntimeError(f"moteur : {r.status}"))
                for ligne in r:
                    if ligne.startswith(b"data:"):
                        d = ligne[5:].strip()
                        if d == b"[DONE]":
                            break
                        recu = json.loads(d)
                        if recu.get("usage"):
                            u = recu["usage"]
                            self.stats.update(sortis=u.get("completion_tokens") or 0, lus=u.get("prompt_tokens") or 0, cache=(u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
                        choix = recu.get("choices") or [{}]
                        file.put((choix[0].get("delta") or {}).get("content") or "")
                file.put(None)
            except Exception as e:
                file.put(e)

        threading.Thread(target=lit, daemon=True).start()
        texte = ""
        try:
            while True:
                veille()
                try:
                    m = file.get(timeout=0.1)
                except queue.Empty:
                    continue
                if m and premier is None:
                    premier = time.time()
                morceaux += bool(m)
                if m is None:
                    return texte
                if isinstance(m, Exception):
                    raise RuntimeError("moteur") from None
                texte += m
                if flux:
                    flux(texte)
                if "}" in m:
                    from coeur import lis_json
                    fait = lis_json(texte)
                    if fait and "actions" not in fait and fait.get("action") not in ("ecrire", "cocher") or texte.rstrip().endswith("]}") and fait:
                        return texte  # après un champ écrit, d'autres peuvent suivre : on laisse finir
        finally:
            self.derniere = time.time()
            if maxi > 1:
                k = self.compte
                k.update(appels=k["appels"] + 1, temps=k["temps"] + time.time() - depart, premier=k["premier"] or (premier or time.time()) - depart, lus=k["lus"] + self.stats["lus"], cache=k["cache"] + self.stats["cache"])
            if premier:
                self.stats.update(attente=premier - depart, debit=max(self.stats.pop("sortis", 0), morceaux) / max(time.time() - premier, 0.01))
            if conn.get("s"):
                try:
                    conn["s"].shutdown(2)  # oMLX arrête le calcul dès que la connexion se ferme
                except OSError:
                    pass

    def fermer(self):
        """Arrête le moteur et rend la mémoire. Tout son groupe de processus part avec lui."""
        if self.proc and self.proc.poll() is None:
            for s in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.proc.pid, s)
                    self.proc.wait(1.5)
                except (subprocess.TimeoutExpired, ProcessLookupError, PermissionError):
                    continue
