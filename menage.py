"""Retire du cache Hugging Face les modèles téléchargés pour Pistache, et seulement ceux-là."""
import os
import shutil
import sys


def modeles(base):
    """Leurs noms : ceux notés à l'installation, qui n'étaient pas là avant elle. Les vieilles installations n'ont rien noté : ceux vers lesquels pointent les liens."""
    noms = []
    try:
        with open(os.path.join(base, "modeles", "liste.txt")) as f:
            return list(dict.fromkeys(f.read().split()))
    except OSError:
        pass
    for lien in ("ia/pistache", "voix", "guet", "mots"):
        p = os.path.realpath(os.path.join(base, "modeles", lien))
        if os.path.basename(p) == "snapshots":  # lien vers le dossier snapshots lui-même, sans haché
            depot = os.path.basename(os.path.dirname(p))
        elif os.path.basename(os.path.dirname(p)) == "snapshots":  # lien vers snapshots/<haché>
            depot = os.path.basename(os.path.dirname(os.path.dirname(p)))
        else:
            continue
        if depot.startswith("models--"):
            noms.append(depot[8:].replace("--", "/", 1))
    return list(dict.fromkeys(noms))


def _racine_hub(p):
    """Le dossier hub, parent d'un « models--… » : monter jusqu'au dossier « snapshots » (le chemin se termine au haché ou au dossier snapshots), puis deux niveaux au-dessus, sans compter les dirname à l'aveugle."""
    while True:
        if os.path.basename(p) == "snapshots":
            return os.path.dirname(os.path.dirname(p))
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


def retire(base):
    voulus = modeles(base)
    try:
        from huggingface_hub import scan_cache_dir
    except ImportError:  # à défaut, au moins leurs dossiers : le hub se retrouve par n'importe quel lien présent, pas seulement celui de l'IA
        hub = None
        for lien in ("ia/pistache", "guet", "voix", "mots"):
            hub = _racine_hub(os.path.realpath(os.path.join(base, "modeles", lien)))
            if hub:
                break
        siens = list(dict.fromkeys(os.path.join(hub, "models--" + v.removeprefix("models--").replace("/", "--")) for v in voulus)) if hub else []
        for d in siens:
            shutil.rmtree(d, ignore_errors=True)
        return len(siens)
    cache = scan_cache_dir(os.path.expanduser("~/.cache/huggingface/hub"))  # là où l'installateur les met, même si HF_HOME désigne un autre dossier
    rev = [r.commit_hash for d in cache.repos if d.repo_type == "model" and d.repo_id in voulus for r in d.revisions]
    if rev:
        cache.delete_revisions(*rev).execute()
    return len(rev)


if __name__ == "__main__":
    print(retire(sys.argv[1]), "modèles retirés")
