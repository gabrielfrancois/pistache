"""Mise à jour explicite depuis le dépôt officiel, indépendante du moteur et de la conversation."""
import hashlib
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

DEPOT = "gabrielfrancois/pistache"
MANIFESTE = f"https://raw.githubusercontent.com/{DEPOT}/main/install.sh"
PYTHON = "/Applications/Pistache.app/Contents/Resources/python/bin/python3.12"
SCRIPT = os.path.expanduser("~/Library/Application Support/Pistache/programme/actualisation.py")
VERSION = r"\d{1,4}\.\d{1,4}(?:\.\d{1,4})?"


def commande(mode):
    return [PYTHON, "-I", "-S", SCRIPT, mode]


def version(dossier):
    ligne = (Path(dossier) / "assistant.py").read_text(encoding="utf-8")
    return re.search(r'^VERSION = "(' + VERSION + r')"$', ligne, re.M)[1]


def publication(texte):
    def champ(nom, motif):
        valeurs = re.findall("^" + nom + '="(' + motif + ')"$', texte, re.M)
        if len(valeurs) != 1:
            raise ValueError(nom)
        return valeurs[0]
    return champ("PUBLICATION", VERSION), champ("COMMIT", "[a-f0-9]{40}"), champ("SHA256_ATTENDU", "[a-f0-9]{64}")


def charge(url, limite):
    # Aucune configuration curl personnelle, aucune redirection, ni cookie.
    return subprocess.run(["/usr/bin/curl", "-qfsS", "--proto", "=https", "--max-time", "35",
                           "--max-filesize", str(limite), url], capture_output=True, check=True, timeout=40).stdout


def extrait(data, dossier, annonce):
    numero, commit, empreinte = annonce
    if hashlib.sha256(data).hexdigest() != empreinte:
        raise ValueError("archive")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        total = 0
        for membre in archive:
            total += membre.size
            if total > 150_000_000 or not (membre.isfile() or membre.isdir()):
                raise ValueError("contenu")
            archive.extract(membre, dossier, filter="data")
    racine = Path(dossier) / ("pistache-" + commit)
    if version(racine) != numero or not (racine / "installer.sh").is_file():
        raise ValueError("version")
    return racine


def actualise(mode):
    annonce = publication(charge(MANIFESTE, 64000).decode())
    numero, commit, _ = annonce
    if tuple(map(int, numero.split("."))) <= tuple(map(int, version(Path(__file__).parent).split("."))):
        return "ok"
    if mode == "verifier":
        return numero
    if mode != "installer":
        raise ValueError("mode")
    data = charge(f"https://codeload.github.com/{DEPOT}/tar.gz/{commit}", 50000000)
    with tempfile.TemporaryDirectory() as d:
        racine = extrait(data, d, annonce)
        subprocess.run(["/bin/bash", "installer.sh"], cwd=racine, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    return "ok"


if __name__ == "__main__":
    print(actualise(sys.argv[1]))
