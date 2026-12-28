"""Le moteur d'IA : oMLX, lancé en privé sur ce Mac. Rien n'est écrit sur le disque, rien n'est ouvert au réseau."""
import contextlib
import hashlib
import http.client
import json
import os
import re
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


def memoire_physique():
    """RAM physique en Go (GiB), ou None si `sysctl` échoue ou que sa sortie n'est pas lisible."""
    try:
        r = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize"], capture_output=True, timeout=5, text=True)
        return int(r.stdout.strip()) / 1024 ** 3
    except Exception:
        return None


class Moteur:
    _relance = threading.Lock()

    def __init__(self, base, consignes, omlx=None, port=None, plafond_memoire=None):
        self.port, self.proc, self.base, self.consignes_lues = port or port_libre(), None, base, None
        self._force_plafond_gb = None
        self.dossier = os.path.join(base, "moteur")
        os.makedirs(self.dossier, exist_ok=True)
        self.cle = self._cle()
        self.omlx = omlx or next((p for p in (os.path.join(base, "omlx", "bin", "omlx"), "/opt/homebrew/bin/omlx", "/opt/homebrew/opt/omlx/bin/omlx", os.path.expanduser("~/.omlx/bin/omlx")) if os.path.exists(p)), "omlx")
        self._plafond_memoire = self._plafond_valide(plafond_memoire)
        self.protection = self._calcule_protection()  # avant le premier _lance : la sonde --help n'y est faite qu'une fois
        self._orphelins()
        self.stats = {"attente": 0, "debit": 0, "lus": 0, "cache": 0}
        self.compte = {"appels": 0, "temps": 0.0, "premier": 0.0, "lus": 0, "cache": 0}  # pour une demande entière : des durées, rien d'autre
        self.derniere = time.time()
        self._regle()
        self.modeles = self._modeles()
        self.isole = self._verrou_disponible()
        if not self.isole:  # fail closed : sans verrou sandbox-exec, pas de lancement, même non isolé
            raise RuntimeError("verrou sandbox-exec indisponible : lancement du moteur sans verrou refusé") from None
        self.consignes_lues = self._apprend(consignes)
        self._lance()
        try:
            self.modele = self._attend()
        except RuntimeError:
            if not self.isole:
                raise
            self.fermer()
            self._lance()  # un second lancement, toujours sous le verrou : jamais sans lui
            try:
                self.modele = self._attend()
            except RuntimeError:
                self.fermer()
                queue = self._erreurs_moteur()
                raise RuntimeError("le moteur isolé n'a pas démarré sous le verrou sandbox-exec ; lancement sans verrou refusé" + (f" — {queue}" if queue else "")) from None
        try:
            self._echauffe(consignes)
        except Exception:
            accepte = getattr(self, "_plafond_gb_accepte", None)
            if accepte is None:
                accepte = self._accepte_plafond_gb()
            if not self._est_e4b() or not accepte:
                raise
            self._force_plafond_gb = 9  # plafond dynamique de balanced sous 6,65 Go : relance unique E4B, seconde exception laissée telle quelle
            self.fermer()
            self._lance()
            self.modele = self._attend()
            self._echauffe(consignes)

    def _echauffe(self, consignes):
        # Deux lectures différentes : le moteur garde alors en mémoire les consignes seules, prêtes pour n'importe quelle demande.
        for essai in ("Elle dit : bonjour", "Écran : rien. Elle dit : tu es là ?"):
            try:
                self(consignes, essai, lambda: None, maxi=4)
            except Exception:
                time.sleep(1)  # chargement parallèle des oreilles : pression GPU passagère (HTTP 507), un réessai suffit ; un second échec relance
                self(consignes, essai, lambda: None, maxi=4)

    def _version_moteur(self):
        """Le nom de sa fiche d'installation, qui porte le numéro de version : dans la copie pour un autre Mac, le chemin ne change jamais."""
        import glob
        r = os.path.dirname(os.path.dirname(os.path.realpath(self.omlx)))
        return " ".join(sorted(os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(r), "lib", "python*", "site-packages", "omlx-*.dist-info"))))

    @contextlib.contextmanager
    def _verrou_base(self):
        """Un seul moteur reconstruit à la fois pour cette base, y compris entre processus. Le fichier porte le pid : un verrou dont le détenteur est mort est repris, jamais gardé en cas d'exception."""
        chemin = os.path.join(self.dossier, "verrou-reconstruction")
        fin = time.time() + 300
        while True:
            try:
                fd = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                try:
                    age = time.time() - os.path.getmtime(chemin)
                except OSError:
                    age = 0
                try:
                    with open(chemin) as f:
                        pid = int(f.read().strip() or 0)
                except (OSError, ValueError):
                    pid = 0
                if (pid and pid != os.getpid() and not self._vit(pid)) or (not pid and age > 30):
                    try:
                        os.unlink(chemin)
                    except OSError:
                        pass
                    continue
                if time.time() > fin:
                    raise RuntimeError("reconstruction du moteur déjà en cours pour cette base") from None
                time.sleep(0.05)
                continue
            try:
                reste = str(os.getpid()).encode()
                while reste:
                    nb = os.write(fd, reste)
                    if nb <= 0:
                        raise OSError("écriture du pid du verrou incomplète")
                    reste = reste[nb:]
                os.close(fd)
            except OSError:
                # Le verrou n'est pas pris : on le retire, vide ou partiel, et on retente, plutôt que de laisser un fichier sans pid.
                try:
                    os.close(fd)
                except OSError:
                    pass
                try:
                    os.unlink(chemin)
                except OSError:
                    pass
                if time.time() > fin:
                    raise RuntimeError("reconstruction du moteur déjà en cours pour cette base") from None
                time.sleep(0.05)
                continue
            break
        try:
            yield
        finally:
            try:  # on ne retire que le nôtre : un repreneur après un verrou périmé ne doit pas être débloqué
                with open(chemin) as f:
                    if f.read().strip() == str(os.getpid()):
                        os.unlink(chemin)
            except OSError:
                pass

    def _nettoie_orphelins_consignes(self):
        """Retire, sous verrou, les dossiers laissés par un échange interrompu. Le dossier actif, `consignes`, n'est jamais touché."""
        dossier = os.path.realpath(self.dossier)
        try:
            noms = os.listdir(dossier)
        except OSError:
            return
        for nom in noms:
            if not (nom.startswith("consignes.ancien-") or nom.startswith("consignes.tmp-")):
                continue
            chemin = os.path.join(dossier, nom)
            try:
                if os.path.isdir(chemin) and not os.path.islink(chemin):
                    shutil.rmtree(chemin, ignore_errors=True)
                elif os.path.lexists(chemin):
                    os.unlink(chemin)
            except OSError:
                pass

    def _apprend(self, consignes):
        """Les consignes déjà lues, gardées sur le disque pour ne pas les relire à chaque ouverture. Consignes, modèle ou moteur différents : l'ancien dossier est effacé et refait.
        Le moteur n'y écrit qu'ici, avec deux phrases neutres. Ensuite macOS lui interdit d'y écrire : ni parole ni écran ne peuvent y entrer.
        Construction dans un dossier frère provisoire, puis échange par os.rename() : un plantage ne laisse ni l'ancien ni le nouveau en miettes."""
        with self._verrou_base():
            self._nettoie_orphelins_consignes()
            tout = os.path.join(os.path.realpath(self.dossier), "consignes")
            cle = hashlib.sha256("\0".join((consignes, os.path.realpath(os.path.join(self.base, "modeles", "ia", "pistache")), os.path.realpath(self.omlx), self._version_moteur())).encode()).hexdigest()[:16]
            ici = os.path.join(tout, cle)
            if os.path.exists(os.path.join(ici, "complet")):
                return ici
            provisoire = os.path.join(os.path.realpath(self.dossier), f"consignes.tmp-{os.getpid()}-{secrets.token_hex(4)}")
            ici_temps = os.path.join(provisoire, cle)
            ancien = None
            echange = False
            try:
                os.makedirs(ici_temps, mode=0o700)
                self.consignes_lues = ici_temps
                self._lance(apprend=True)
                self.modele = self._attend()
                self._echauffe(consignes)
                time.sleep(0.5)
                self.fermer()
                open(os.path.join(ici_temps, "complet"), "w").close()
                if os.path.exists(tout):
                    ancien = os.path.join(os.path.realpath(self.dossier), f"consignes.ancien-{os.getpid()}-{secrets.token_hex(4)}")
                    os.rename(tout, ancien)
                try:
                    os.rename(provisoire, tout)
                except BaseException:
                    # Tout type d'exception après le renommage de l'ancien : le restaurer, sans masquer l'exception d'origine.
                    if ancien and not os.path.exists(tout):
                        try:
                            os.rename(ancien, tout)
                        except Exception:
                            pass
                    raise
                echange = True
                if ancien:
                    shutil.rmtree(ancien, ignore_errors=True)
                self.consignes_lues = ici
                return ici
            except BaseException as erreur:
                try:
                    self.fermer()
                except Exception:
                    pass
                shutil.rmtree(provisoire, ignore_errors=True)
                if ancien and not echange and not os.path.exists(tout):
                    try:
                        os.rename(ancien, tout)
                    except Exception:
                        pass
                elif ancien and echange:
                    shutil.rmtree(ancien, ignore_errors=True)
                if isinstance(erreur, (OSError, RuntimeError)):  # tant pis : elles seront lues à chaque ouverture, comme avant ; l'ancien dossier, lui, n'est pas touché
                    return None
                raise

    @staticmethod
    def _pids_chemin_exact(chemin):
        """Pids dont la ligne de commande contient `chemin` comme jeton entier (un argument), pas comme sous-chaîne d'un autre chemin."""
        motif = r"(^|[[:space:]])" + re.sub(r"([.^$*+?()[\]{}|\\])", r"\\\1", chemin) + r"([[:space:]]|$)"
        try:
            r = subprocess.run(["/usr/bin/pgrep", "-f", motif], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return []
        try:
            return [int(x) for x in r.stdout.split() if int(x) != os.getpid()]
        except ValueError:
            return []

    def _orphelins(self):
        """Arrête un moteur oublié par une session précédente. oMLX change de nom une fois lancé : on le reconnaît au journal qu'il tient ouvert, ou à son dossier passé en argument exact."""
        journal = os.path.join(self.dossier, "logs", "crash.log")
        for s in (signal.SIGTERM, signal.SIGKILL):
            pids = self._pids_chemin_exact(self.dossier)
            try:
                pids += [int(x) for x in subprocess.run(["/usr/sbin/lsof", "-t", journal], capture_output=True, text=True, timeout=10).stdout.split() if int(x) != os.getpid()]
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
            pids = list(dict.fromkeys(pids))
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
        Le cache Hugging Face n'est pas touché : ce sont des liens, avec un seul fichier de réglage à elle. Construit dans un dossier frère provisoire, échangé par os.rename() : l'ancien n'est nettoyé qu'après un échange réussi."""
        with self._verrou_base():
            source = os.path.join(self.base, "modeles", "ia", "pistache")
            reglage = os.path.join(source, "processor_config.json")
            if not os.path.exists(reglage):
                return os.path.dirname(source)
            ici = os.path.join(self.dossier, "modeles", "pistache")
            parent = os.path.dirname(ici)
            os.makedirs(parent, exist_ok=True)
            provisoire = os.path.join(parent, f".pistache.tmp-{os.getpid()}-{secrets.token_hex(4)}")
            try:
                os.makedirs(provisoire)
                for f in os.listdir(source):
                    if f != "processor_config.json":
                        os.symlink(os.path.realpath(os.path.join(source, f)), os.path.join(provisoire, f))
                with open(reglage) as f:
                    c = json.load(f)
                c["image_seq_length"] = finesse
                c.setdefault("image_processor", {}).update(max_soft_tokens=finesse, image_seq_length=finesse)
                with open(os.path.join(provisoire, "processor_config.json"), "w") as f:
                    json.dump(c, f)
                ancien = None
                if os.path.exists(ici):
                    ancien = os.path.join(parent, f".pistache.ancien-{os.getpid()}-{secrets.token_hex(4)}")
                    os.rename(ici, ancien)
                try:
                    os.rename(provisoire, ici)
                except OSError:
                    if ancien and not os.path.exists(ici):
                        os.rename(ancien, ici)
                    raise
                if ancien:
                    shutil.rmtree(ancien, ignore_errors=True)
            except BaseException:
                shutil.rmtree(provisoire, ignore_errors=True)
                raise
            return parent

    @staticmethod
    def _verrou_disponible():
        try:
            return subprocess.run(["/usr/bin/sandbox-exec", "-p", PROFIL, "/usr/bin/true"], capture_output=True, timeout=5).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _nom_modele(self):
        """Le nom du modèle choisi, tel que `ia.txt` le donne, ou None s'il est absent."""
        try:
            with open(os.path.join(self.base, "modeles", "ia.txt")) as f:
                return f.read().strip()
        except OSError:
            return None

    def _est_e4b(self):
        nom = self._nom_modele()
        return True if nom is None else "e4b" in nom.lower()  # fichier absent : le défaut de l'installateur est E4B

    @staticmethod
    def _plafond_valide(valeur):
        if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or not 1 <= valeur <= 64:
            return None
        return int(round(valeur))

    def _accepte_plafond_gb(self):
        """Vrai si cet oMLX connaît `--memory-guard-gb`. Toute erreur (binaire absent, délai, sortie vide) vaut faux."""
        try:
            r = subprocess.run([self.omlx, "serve", "--help"], capture_output=True, timeout=10, text=True)
            return "--memory-guard-gb" in (r.stdout or "")
        except Exception:  # binaire absent, délai, sortie vide ou Popen factice : toujours faux, jamais de plantage
            return False

    def _protection_memoire(self):
        """Arguments de protection d'oMLX : jamais `--memory-guard` et `--memory-guard-gb` ensemble. Sans l'option `-gb` dans cet oMLX, toujours `balanced`."""
        plafond = self._plafond_valide(getattr(self, "_plafond_memoire", None))
        accepte = getattr(self, "_plafond_gb_accepte", None)
        if accepte is None:
            accepte = self._accepte_plafond_gb()
            self._plafond_gb_accepte = accepte
        if accepte and getattr(self, "_force_plafond_gb", None) == 9:
            return ["--memory-guard-gb", "9"]
        if accepte and plafond is not None:
            return ["--memory-guard-gb", str(plafond)]
        if accepte:
            if not hasattr(self, "_ram_go"):
                self._ram_go = memoire_physique()
            if self._ram_go is not None and 15.5 <= self._ram_go <= 16.5 and self._est_e4b():
                return ["--memory-guard-gb", "9"]  # validé sur MacBook Air M4 16 Go + E4B seulement, jamais présenté comme universel
        return ["--memory-guard", "balanced"]

    def _calcule_protection(self):
        if not hasattr(self, "_ram_go"):
            self._ram_go = memoire_physique()
        args = self._protection_memoire()
        if args[0] == "--memory-guard-gb":
            mode, plafond_go = "gb", int(args[1])
        else:
            mode, plafond_go = "balanced", None
        self.protection = {"ram_go": self._ram_go, "modele": self._nom_modele(), "version_omlx": self._version_moteur(), "mode": mode, "plafond_go": plafond_go}
        return self.protection

    def _cache(self):
        """Mémoire réservée aux textes déjà lus. Mesuré : avec moins de 2 Go, Gemma 12B oublie ses consignes d'une question à l'autre."""
        nom = self._nom_modele()
        if nom is None:
            return "1GB"
        return "2GB" if "12b" in nom.lower() else "256MB"  # E4B : tout le fil d'une tâche y tient ; réduit pour les Mac de 16 Go

    def _cle(self):
        chemin = os.path.join(self.dossier, "cle")
        for essai in range(5):
            try:
                with open(chemin) as f:
                    cle = f.read().strip()
            except OSError:
                cle = ""  # absente, en cours d'écriture ou illisible : on retente, jamais de clé vide
            if cle:
                return cle
            if os.path.exists(chemin):  # vide ou espaces seulement : un essai interrompu, à remplacer, jamais une clé posée
                try:
                    with open(chemin) as f:
                        if f.read().strip():
                            continue  # posée entre-temps : relue à la prochaine boucle
                except OSError:
                    pass
                try:
                    os.unlink(chemin)
                except OSError:
                    pass
            try:  # O_EXCL : on ne remplace jamais une clé déjà posée par une autre instance
                cle = secrets.token_hex(16)
                fd = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                try:
                    with os.fdopen(fd, "w") as f:
                        f.write(cle)
                except OSError:
                    # Écriture échouée après un O_EXCL réussi : le fichier vide créé par cet essai
                    # serait relu à vide et bloquerait les retries ; on le retire avant de retenter.
                    try:
                        os.close(fd)  # si fdopen a échoué, le descripteur n'est pas encore pris
                    except OSError:
                        pass
                    try:
                        os.unlink(chemin)
                    except OSError:
                        pass
                    raise
                return cle
            except OSError:
                pass  # déjà posée par une autre instance, ou échec d'écriture : on relit, sans écraser
            time.sleep(0.05 * (essai + 1))
        try:
            with open(chemin) as f:
                cle = f.read().strip()
            if cle:
                return cle
        except OSError:
            pass
        raise RuntimeError("clé du moteur indisponible") from None

    @staticmethod
    def _echappe_profil(chemin):
        """Chemin interpolé dans le profil sandbox : barre oblique inversée et guillemet échappés, caractères de contrôle rejetés."""
        if any(ord(c) < 32 or ord(c) == 127 for c in chemin):
            raise ValueError("chemin interdit dans le profil sandbox")
        return chemin.replace("\\", "\\\\").replace('"', '\\"')

    def _lance(self, apprend=False):
        if not self.isole:  # fail closed : jamais de lancement sans le verrou, même si la sonde a réussi avant
            raise RuntimeError("verrou sandbox-exec indisponible : lancement du moteur sans verrou refusé") from None
        garde = self.consignes_lues
        profil = PROFIL + (f'(deny file-write* (subpath "{self._echappe_profil(garde)}") (subpath "{self._echappe_profil(os.path.realpath(self.dossier))}/cache"))' if garde and not apprend else "")
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "OMLX_API_KEY": self.cle,
               "OMLX_HOT_CACHE_ONLY": "false" if garde else "true",  # mémoire de travail en RAM seulement. Avec les consignes gardées, c'est macOS qui interdit d'écrire
               "OMLX_HF_CACHE_ENABLED": "false",   # ne charge que le modèle de Pistache, pas les autres du cache
               "OMLX_USAGE_HISTORY": "false", "OMLX_LOG_LEVEL": "error"}
        # Un petit gardien surveille Pistache : si elle s'arrête, même brutalement, le moteur s'arrête aussi.
        gardien = ('"$@" & p=$!; trap "kill $p 2>/dev/null; exit 0" TERM INT; '
                   'while kill -0 "$PARENT" 2>/dev/null && kill -0 $p 2>/dev/null; do sleep 2; done; kill $p 2>/dev/null; wait $p')
        env["PARENT"] = str(os.getpid())
        self._fichier_erreurs = os.path.join(self.dossier, "moteur-erreurs.log")
        try:  # écrasé à chaque lancement, en 0600 : la queue sert au diagnostic si _attend échoue
            fd = os.open(self._fichier_erreurs, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.chmod(self._fichier_erreurs, 0o600)
            except OSError:
                pass
            erreur = os.fdopen(fd, "wb")
        except OSError:
            erreur = subprocess.DEVNULL
        try:
            self.proc = subprocess.Popen(
                ["/bin/sh", "-c", gardien, "moteur-pistache", "/usr/bin/sandbox-exec", "-p", profil, self.omlx, "serve", "--base-path", self.dossier, "--model-dir", self.modeles,
                 "--host", "127.0.0.1", "--port", str(self.port), "--hot-cache-max-size", self._cache(),
                 "--max-concurrent-requests", "1", *self._protection_memoire(), "--headless",
                 *(["--paged-ssd-cache-dir", garde, "--paged-ssd-cache-max-size", "1GB"] if garde else []), *(["--hot-cache-write-through"] if apprend else [])],  # cache paginé SSD : 1 Go, pour les Mac de 16 Go
                env=env, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=erreur)
        except OSError:
            self.proc = None  # le lancement sous sandbox-exec a échoué : on ne retente jamais sans lui
            raise RuntimeError("lancement du moteur sous sandbox-exec impossible") from None
        finally:
            if erreur is not subprocess.DEVNULL:
                try:
                    erreur.close()  # le moteur garde sa copie du descripteur
                except OSError:
                    pass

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

    def _erreurs_moteur(self):
        """Queue (≤ 2000 caractères) du journal d'erreurs du moteur, sans les lignes portant une clé."""
        try:
            with open(os.path.join(self.dossier, "moteur-erreurs.log"), "rb") as f:
                queue = f.read()[-2000:].decode("utf-8", "replace")
        except (OSError, AttributeError, TypeError):
            return ""
        cle = getattr(self, "cle", "") or ""  # la valeur elle-même, pas seulement les marqueurs Bearer/OMLX_API_KEY
        return "\n".join(l for l in queue.splitlines() if "Bearer" not in l and "OMLX_API_KEY" not in l and not (cle and cle in l)).strip()

    def _attend(self, delai=120):
        fin = time.time() + delai
        while time.time() < fin:
            m = self._modele()
            if m:
                return m
            if self.proc and self.proc.poll() is not None:
                break
            time.sleep(0.5)
        if queue := self._erreurs_moteur():
            raise RuntimeError(f"moteur oMLX indisponible — {queue}")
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
        dernier_texte = time.monotonic()
        try:
            while True:
                veille()
                if time.monotonic() - dernier_texte > 45:
                    raise TimeoutError("moteur silencieux")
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
                if m:
                    dernier_texte = time.monotonic()
                texte += m
                if flux:
                    flux(texte)
                if "}" in m:
                    from coeur import lis_json
                    fait = lis_json(texte)
                    if fait:
                        serie = fait.get("action") in ("ecrire", "cocher") or (isinstance(fait.get("actions"), list) and fait["actions"] and all(x.get("action") in ("ecrire", "cocher") for x in fait["actions"] if isinstance(x, dict)))
                        if ("actions" not in fait and not serie) or (texte.rstrip().endswith("]}") and not serie):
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
