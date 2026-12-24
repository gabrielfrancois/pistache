"""La carte de ses fichiers : où sont ses documents, lesquels servent souvent. Refaite toute seule en arrière-plan, gardée en mémoire vive seulement (un nom de fichier peut être celui d'un patient)."""
import os
import subprocess
import threading
import time

from coeur import norm
from gestes import pareil

_VIDES = set("le la les l de des du d mon ma mes un une fichier fichiers document documents doc pdf word excel tableau dossier photo image nomme appele s appelle qui sur dans mac ordinateur moi me".split())
_GENRES = {"pdf": (".pdf",), "excel": (".xlsx", ".xlsm", ".xls", ".csv", ".numbers"), "word": (".docx", ".doc", ".pages", ".rtf", ".odt"), "tableau": (".xlsx", ".xlsm", ".xls", ".csv", ".numbers"),
           "photo": (".jpg", ".jpeg", ".png", ".heic"), "image": (".jpg", ".jpeg", ".png", ".heic", ".gif", ".webp"), "presentation": (".pptx", ".ppt", ".key")}
UTILES = tuple({e for v in _GENRES.values() for e in v} | {".txt", ".md", ".mp4", ".mov", ".mp3", ".m4a", ".zip", ".html"})
# Ce qu'elle a le droit d'ouvrir. Tout le reste (programmes, scripts, installateurs, fichiers sans extension) est refusé : il vient peut-être d'une page piégée.
DOCUMENTS = UTILES + (".rtfd", ".odp", ".ods", ".tsv", ".epub", ".eml", ".vcf", ".ics", ".tiff", ".tif", ".bmp", ".heif", ".svg", ".avi", ".mkv", ".m4v", ".wav", ".aac", ".flac", ".aiff", ".srt", ".json", ".xml", ".log", ".tex", ".psd", ".band", ".keynote", ".template", ".dotx", ".xltx", ".potx")
_CACHES = {"node_modules", "__pycache__", "venv", "env", "site-packages", "build", "dist", "target", "DerivedData", "Library"}


class Carte:
    def __init__(self, racines=None):
        maison = os.path.expanduser("~")
        self.racines = racines or [os.path.join(maison, d) for d in ("Documents", "Desktop", "Downloads", "Pictures", "Movies", "Library/Mobile Documents/com~apple~CloudDocs")]
        self.fichiers, self.dossiers, self.ouverts, self.quand = [], [], {}, 0
        self._prise, self.accord = threading.Lock(), False  # accord : macOS laisse lire Documents, Bureau ou Téléchargements

    def refait(self, maxi=40000, limite=25):
        """Parcourt ses dossiers sans gêner : une courte pause tous les cent dossiers."""
        if not self._prise.acquire(blocking=False):
            return
        try:
            fichiers, dossiers, fin, n = [], [], time.time() + limite, 0
            for racine in self.racines:
                for ici, sous, noms in os.walk(racine):
                    sous[:] = [d for d in sous if not d.startswith(".") and d not in _CACHES and not d.endswith((".app", ".photoslibrary", ".bundle", ".framework"))]
                    n += 1
                    if n % 100 == 0:
                        time.sleep(0.01)
                    if time.time() > fin or len(fichiers) > maxi:
                        break
                    dossiers += [os.path.join(ici, d) for d in sous]
                    for f in noms:
                        if f.lower().endswith(UTILES) and not f.startswith(("~$", ".")) and "copie avant Pistache" not in f:
                            fichiers.append((os.path.join(ici, f), norm(os.path.splitext(f)[0]).split(), norm(os.path.basename(ici)).split()))
            self.fichiers, self.dossiers, self.quand = fichiers, dossiers, time.time()
            self.accord = any(p.startswith(r + "/") for p in dossiers + [f[0] for f in fichiers[:2000]] for r in self.racines[:3])
        finally:
            self._prise.release()

    def tient_a_jour(self, toutes=900):
        """À lancer sur un fil à part, pour toute la durée de Pistache."""
        while True:
            try:
                self.refait()
            except OSError:
                pass
            time.sleep(toutes)

    def ouvert(self, chemin):
        """Un fichier ouvert une fois passera devant la prochaine fois."""
        self.ouverts[chemin] = self.ouverts.get(chemin, 0) + 1

    def cherche(self, dit, extensions=None, maxi=5):
        """Les fichiers qui correspondent à ce qu'elle dit, même mal entendu : le nom d'abord, le dossier ensuite, puis les plus utilisés et les plus récents."""
        n = norm(dit).split()
        voulus = [m for m in n if m not in _VIDES] or [m for m in n if len(m) > 3]
        genre = next((_GENRES[m.rstrip("s")] for m in n if m.rstrip("s") in _GENRES), None)
        if not voulus:
            return []
        notes = []
        for chemin, nom, dossier in self.fichiers:
            if extensions and not chemin.lower().endswith(tuple(extensions)):
                continue
            note = 0
            for v in voulus:
                a = max((pareil(v, x) for x in nom), default=0)
                b = max((pareil(v, x) for x in dossier), default=0)
                note += max(a if a >= 0.8 else 0, 0.8 * b if b >= 0.85 else 0)
            note /= len(voulus)
            if note < 0.6:
                continue
            notes.append((note + (0.15 if genre and chemin.lower().endswith(genre) else 0) + min(0.1, 0.05 * self.ouverts.get(chemin, 0)), chemin))
        if not notes:
            return []
        haut = max(x for x, _ in notes)

        def date(p):
            try:
                return os.path.getmtime(p)
            except OSError:
                return 0
        return [p for _, p in sorted(((round(x, 2), p) for x, p in notes if x >= haut - 0.12 and os.path.exists(p)), key=lambda e: (-e[0], -date(e[1])))[:maxi]]

    def derniers(self, dit, maxi=5):
        """« mes derniers PDF », « mes derniers téléchargements » : les plus récents du genre et du dossier dits."""
        n = norm(dit).split()
        genre = next((_GENRES[m.rstrip("s")] for m in n if m.rstrip("s") in _GENRES), None)
        racine = next((r for m, r in (("telecharg", "Downloads"), ("bureau", "Desktop"), ("documents mac", "Documents")) if m in " ".join(n)), "")

        def date(p):
            try:
                s = os.stat(p)
                return max(s.st_mtime, getattr(s, "st_birthtime", 0))  # un fichier téléchargé garde parfois sa vieille date de modification
            except OSError:
                return 0
        connus = {p for p, _, _ in self.fichiers}
        for r in self.racines[:3]:  # la carte a jusqu'à un quart d'heure : ce qui vient d'arriver est relu maintenant
            try:
                with os.scandir(r) as d:
                    connus |= {x.path for x in d if x.name.lower().endswith(UTILES) and not x.name.startswith(("~$", ".")) and "copie avant Pistache" not in x.name}
            except OSError:
                pass
        l = [(date(p), p) for p in connus if (not genre or p.lower().endswith(genre)) and (not racine or f"/{racine}/" in p)]
        return [p for d, p in sorted(l, reverse=True)[:maxi] if d]

    def cherche_dossier(self, dit):
        voulus = [m for m in norm(dit).split() if m not in _VIDES]
        r = [(sum(max((pareil(v, x) for x in norm(os.path.basename(d)).split()), default=0) for v in voulus) / len(voulus), -d.count("/"), d) for d in self.dossiers] if voulus else []
        note, _, d = max(r, default=(0, 0, ""))
        return d if note >= 0.88 else ""

    def dans_le_texte(self, dit, maxi=5):
        """Aucun nom ne correspond : Spotlight cherche dans le contenu des documents."""
        mots = [m for m in norm(dit).split() if m not in _VIDES and len(m) > 2]
        if not mots:
            return []
        q = " && ".join(f"kMDItemTextContent == '{m}*'cd" for m in mots[:5])
        try:
            l = subprocess.run(["/usr/bin/mdfind", "-onlyin", os.path.expanduser("~"), q], capture_output=True, text=True, timeout=5).stdout.splitlines()
        except subprocess.TimeoutExpired:
            return []
        l = [p for p in l if "/Library/" not in p.replace("Library/Mobile Documents", "") and p.lower().endswith(UTILES) and not any(f"/{c}/" in p for c in _CACHES)]
        return sorted(l, key=lambda p: -os.path.getmtime(p) if os.path.exists(p) else 0)[:maxi]
