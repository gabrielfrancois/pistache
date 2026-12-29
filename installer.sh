#!/bin/bash
# Installe Pistache. Internet sert uniquement ici, pour télécharger les outils et les modèles.
#   bash installer.sh            installe avec le modèle adapté à ce Mac, ou met à jour en gardant le modèle et les autorisations
#   bash installer.sh --rapide   Gemma 4 E4B (environ 6 Go), choisi d'office : le meilleur dans nos essais
#   bash installer.sh --leger    Gemma 4 E2B (environ 4 Go), le plus léger et le moins fin
set -euo pipefail
cd "$(dirname "$0")"
BASE="$HOME/Library/Application Support/Pistache"
APP="/Applications/Pistache.app"
ACTUEL="$(cat "$BASE/modeles/ia.txt" 2>/dev/null || true)"
CONSEILLE="mlx-community/gemma-4-E4B-it-qat-4bit"
# Les modèles choisis d'office par les versions d'avant sont remplacés par le nouveau.
case "$ACTUEL" in mlx-community/gemma-4-12B-it-4bit|mlx-community/gemma-4-e4b-it-4bit|mlx-community/Qwen3.5-9B-MLX-4bit) ACTUEL="" ;; esac
case "${1:-}" in
  "")      IA="${ACTUEL:-$CONSEILLE}" ;;   # une mise à jour garde le modèle en place
  --rapide) IA="$CONSEILLE" ;;
  --leger) IA="mlx-community/gemma-4-E2B-it-qat-4bit" ;;
  *) echo "Option inconnue : $1"; exit 1 ;;
esac
VOIX="mlx-community/cohere-transcribe-2.0-6bit"   # écrit la phrase : le plus juste de nos essais sur de vraies voix
GUET="mlx-community/whisper-base-mlx"      # guette le mot « Pistache » (74 millions de paramètres)
MOTS="openai/whisper-tiny"                 # seulement son vocabulaire (4 Mo) : le modèle qui guette ne sait pas écrire sans lui
unset HF_HOME HUGGINGFACE_HUB_CACHE HF_HUB_OFFLINE
export HF_HUB_CACHE="$HOME/.cache/huggingface/hub" HF_HUB_DISABLE_TELEMETRY=1   # là où Pistache les cherche

[ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ] || { echo "Il faut un Mac Apple Silicon."; exit 1; }
[ "$(sw_vers -productVersion | cut -d. -f1)" -ge 15 ] || { echo "Il faut macOS 15 ou plus récent."; exit 1; }
xcode-select -p >/dev/null 2>&1 || { echo "Lance d'abord : xcode-select --install"; exit 1; }
BESOIN=20   # modèles, moteur et outils de fabrication
# Moins ce qui est déjà là : sinon, relancer après une coupure réclamerait encore toute la place.
for d in "$HF_HUB_CACHE/models--${IA/\//--}" "$HF_HUB_CACHE/models--${VOIX/\//--}" "$BASE/omlx" /opt/homebrew/Cellar/omlx; do
  if [ -d "$d" ]; then BESOIN=$((BESOIN - $(du -sg "$d" | cut -f1))); fi
done
if [ "$IA" = "$ACTUEL" ] && [ -f "$BASE/modeles/ia/pistache/config.json" ] && [ -f "$BASE/modeles/voix/config.json" ]; then BESOIN=3; fi
[ "$(df -g "$HOME" | awk 'NR==2{print $4}')" -ge "$BESOIN" ] || { echo "Il faut environ $BESOIN Go libres."; exit 1; }
[ -w /Applications ] || { echo "Ce compte ne peut pas écrire dans /Applications. Utilise un compte administrateur."; exit 1; }
export PATH="/opt/homebrew/bin:$PATH"
MOTEUR="$BASE/omlx/bin/omlx"   # moteur livré avec la copie faite par copier-pour-un-autre-mac.sh
if ! command -v brew >/dev/null && { ! command -v uv >/dev/null || [ ! -x "$MOTEUR" ]; }; then
  echo "Il manque Homebrew. Deux solutions :"
  echo "  - le plus simple : sur un Mac où Pistache marche, lance copier-pour-un-autre-mac.sh. La copie s'installe sans rien d'autre ;"
  echo "  - ou installe Homebrew depuis https://brew.sh, puis relance installer.sh."
  exit 1
fi
command -v uv >/dev/null || brew install uv
if [ ! -x "$MOTEUR" ] && [ ! -x /opt/homebrew/bin/omlx ] && [ ! -x /opt/homebrew/opt/omlx/bin/omlx ] && [ ! -x "$HOME/.omlx/bin/omlx" ]; then
  echo "1/4  Moteur oMLX (peut prendre plusieurs minutes)"
  brew tap jundot/omlx https://github.com/jundot/omlx
  # D'abord ses dépendances, sans rien leur donner à lire : l'une d'elles avalait la réponse prévue pour oMLX.
  brew install --only-dependencies jundot/omlx/omlx </dev/null
  # Puis oMLX. Il demande s'il peut se passer de noyaux optionnels, qui exigent Xcode complet et ne concernent pas Gemma.
  printf 'y\n' | brew install jundot/omlx/omlx || true
  if [ ! -x /opt/homebrew/bin/omlx ]; then
    echo "oMLX ne s'est pas installé. Lance cette commande, réponds y à la question, puis relance installer.sh :"
    echo "  brew install jundot/omlx/omlx"
    exit 1
  fi
  VERSION_ATTENDUE="0.8.8"   # version utilisée au développement : un écart est signalé, jamais bloqué
  VERSION_TROUVEE="$(omlx --version 2>/dev/null || /opt/homebrew/bin/omlx --version 2>/dev/null || true)"
  echo "Version d'oMLX détectée : ${VERSION_TROUVEE:-inconnue} (développement : $VERSION_ATTENDUE)"
  case "$VERSION_TROUVEE" in *"$VERSION_ATTENDUE"*) ;; *) echo "Attention : cette version d'oMLX diffère de celle du développement ($VERSION_ATTENDUE). L'installation continue, mais certains réglages peuvent ne pas être pris en charge." ;; esac
fi

mkdir -p "$BASE/modeles"
CODE="actualisation.py assistant.py interface.py oreille.py mac.py coeur.py tableau.py moteur.py reseau.py voyages.py trousseau.py gares.tsv courrier.py mots.py lexique.tsv savoir.py web.py savoir-faire.txt verrou.py gestes.py vue.py fichiers.py menage.py"
# Tout ce qui est scellé dans l'application. Tant que ça ne change pas, on n'y touche pas : macOS garde les autorisations.
EMPREINTE="$(cat requirements.txt lanceur.c Info.plist icone.icns demarre.py | shasum -a 256 | cut -d' ' -f1)"
REFAIRE=1
if [ "$(cat "$BASE/enveloppe" 2>/dev/null || true)" = "$EMPREINTE" ] && "$APP/Contents/Resources/python/bin/python3.12" -B -c "" 2>/dev/null; then REFAIRE=0; fi
CHANTIER="$(mktemp -d)"
trap 'rm -rf "$CHANTIER"' EXIT

if [ "$REFAIRE" = 1 ]; then
NEUVE="$CHANTIER/Pistache.app"
RES="$NEUVE/Contents/Resources"
mkdir -p "$NEUVE/Contents/MacOS" "$RES"

echo "2/4  Fabrication de l'application"
# Python et les bibliothèques vivent dans l'application : la mettre à la corbeille les enlève aussi.
UV_PYTHON_INSTALL_BIN=0 uv python install 3.12 --install-dir "$CHANTIER/py"
for d in "$CHANTIER"/py/cpython-3.12.*; do [ -L "$d" ] || mv "$d" "$RES/python"; done
PY="$RES/python/bin/python3.12"
uv pip install --python "$PY" --break-system-packages --require-hashes --only-binary :all: -r requirements.txt
cp demarre.py icone.icns "$RES/"
cp Info.plist "$NEUVE/Contents/Info.plist"
clang -O2 -I"$RES/python/include/python3.12" -o "$NEUVE/Contents/MacOS/Pistache" lanceur.c
rm -rf "$RES"/python/lib/{tcl*,tk*,libtcl*,libtk*,itcl*,thread*,pkgconfig} "$RES"/python/{share,include} "$RES"/python/lib/python3.12/{test,idlelib,tkinter}
"$PY" -m compileall -q -f -j 0 --invalidation-mode checked-hash "$RES" >/dev/null 2>&1 || true   # ouverture plus rapide

else
  echo "2/4  L'application n'a pas à changer : les autorisations sont gardées"
  PY="$APP/Contents/Resources/python/bin/python3.12"
fi

# Le programme, à côté de l'application. L'ancien reste en place jusqu'au dernier moment.
mkdir -p "$CHANTIER/programme"
cp $CODE "$CHANTIER/programme/"
"$PY" -m compileall -q -f --invalidation-mode checked-hash "$CHANTIER/programme"

# Les bibliothèques ajoutées depuis vivent à côté : l'application scellée ne change pas, ses autorisations non plus.
LIVRES="$(shasum -a 256 bibliotheque.txt | cut -d' ' -f1)"
if [ "$(cat "$BASE/bibliotheque/empreinte" 2>/dev/null || true)" != "$LIVRES" ]; then
  uv pip install --quiet --python "$PY" --target "$CHANTIER/bibliotheque" --no-deps --require-hashes --only-binary :all: -r bibliotheque.txt
  echo "$LIVRES" > "$CHANTIER/bibliotheque/empreinte"
  LIVRE="$CHANTIER/bibliotheque"
else
  LIVRE="$BASE/bibliotheque"
fi

lien() { readlink "$BASE/modeles/$1" 2>/dev/null || true; }
nom() { echo "models--${1/\//--}/"; }
if [ "$IA" = "$ACTUEL" ] && [ -f "$BASE/modeles/ia/pistache/config.json" ] && [ -f "$BASE/modeles/voix/config.json" ] && [ -f "$BASE/modeles/guet/config.json" ] && [ -f "$BASE/modeles/mots/tokenizer.json" ] \
   && [[ "$(lien ia/pistache)" == *"$(nom "$IA")"* && "$(lien voix)" == *"$(nom "$VOIX")"* && "$(lien guet)" == *"$(nom "$GUET")"* ]]; then
  echo "3/4  Modèles déjà là"
else
echo "3/4  Modèles (plusieurs Go, une seule fois)"
"$PY" -B - "$BASE/modeles" "$IA" "$VOIX" "$GUET" "$MOTS" <<'PY'
import os, shutil, sys
from huggingface_hub import snapshot_download
base, ia, voix, guet, mots = sys.argv[1:]

def relie(source, lien):
    """Le modèle reste dans le cache Hugging Face habituel. Pistache n'en garde qu'un lien."""
    if os.path.islink(lien):
        os.remove(lien)
    os.symlink(source, lien)

from huggingface_hub.constants import HF_HUB_CACHE
# Révisions épinglées : celles du cache local au développement (snapshots/<hash> = refs/main).
# Un modèle absent d'ici (E2B, modèle conservé d'une version d'avant) n'est pas épinglé.
REVISIONS = {
    "mlx-community/gemma-4-E4B-it-qat-4bit": "0f35c6f6d386f7f74e628bd7c6526ce531212300",
    "mlx-community/cohere-transcribe-2.0-6bit": "5084d9c8cb806833dbd92568fb333dfb12a4c49a",
    "mlx-community/whisper-base-mlx": "1e3e249fb8d01c655324bd6841b1deadffd6d04c",
    "openai/whisper-tiny": "169d4a4341b33bc18d8881c4b69c2e104e1cc0af",
}
def telecharge(m, **kw):
    if m in REVISIONS:
        kw["revision"] = REVISIONS[m]
    return snapshot_download(m, **kw)
la = lambda m: os.path.isdir(os.path.join(HF_HUB_CACHE, "models--" + m.replace("/", "--")))
liste = os.path.join(base, "liste.txt")  # tout ce que Pistache a téléchargé un jour, pour que la désinstallation n'oublie rien
connus = open(liste).read().split() if os.path.exists(liste) else []
# Noté avant de télécharger : après une coupure, un modèle à moitié là passerait pour celui d'un autre outil. Ceux déjà là avant Pistache n'y sont pas.
with open(liste, "w") as f:
    f.write("\n".join(dict.fromkeys([*connus, *(m for m in (ia, voix, guet, mots) if not la(m))])) + "\n")

# Tout est téléchargé d'abord : si la connexion coupe, la Pistache en place marche encore.
chemin = telecharge(ia, allow_patterns=["*.json", "*.safetensors", "*.jinja", "*.txt"])
autres = [(telecharge(m, allow_patterns=["*.json", "*.safetensors", "*.jinja", "*.txt", "*.npz"]), nom) for m, nom in ((voix, "voix"), (guet, "guet"))]
autres.append((telecharge(mots, allow_patterns=["*.json", "*.txt"]), "mots"))
for ancien in ("ia", "voix", "guet"):  # copies faites par les versions précédentes de Pistache
    p = os.path.join(base, ancien)
    if os.path.isdir(p) and not os.path.islink(p):
        shutil.rmtree(p)
os.makedirs(os.path.join(base, "ia"), exist_ok=True)
relie(chemin, os.path.join(base, "ia", "pistache"))
for source, nom in autres:
    relie(source, os.path.join(base, nom))
avant = open(os.path.join(base, "ia.txt")).read().strip() if os.path.exists(os.path.join(base, "ia.txt")) else ""
if avant and avant != ia:
    print("L'ancien modèle reste dans le cache Hugging Face :", avant)
with open(os.path.join(base, "ia.txt"), "w") as f:
    f.write(ia)
print("Modèle :", chemin)
PY
fi

echo "4/4  Mise en place dans Applications"
"$PY" -B -c "import sys; sys.path.insert(0, '$CHANTIER/programme'); sys.path.append('$LIVRE'); import objc, AppKit, Quartz, ApplicationServices, sounddevice, mlx.core, silero_vad_lite, mlx_audio.stt, interface, mac, voyages, trousseau" \
  || { echo "Une bibliothèque ne se charge pas. L'ancienne version, s'il y en a une, n'a pas été touchée."; exit 1; }
if [ "$REFAIRE" = 1 ]; then
xattr -cr "$NEUVE"
codesign --force --sign - --identifier local.pistache "$NEUVE"
codesign --verify "$NEUVE"
fi
# Vérifie pour de vrai que l'IA ne pourra pas sortir de ce Mac : on essaie, et macOS doit refuser.
PROFIL="$("$PY" -B -c "import sys; sys.path.insert(0, '$CHANTIER/programme'); import reseau; print(reseau.PROFIL)")"
VERDICT="$(/usr/bin/sandbox-exec -p "$PROFIL" "$PY" -B -c "
import socket
try:
    socket.create_connection(('1.1.1.1', 443), 4)
    print('ouvert')
except PermissionError:
    print('verrouille')
except OSError:
    print('incertain')" 2>/dev/null || echo indisponible)"
# Arrête et retire toute version précédente.
# Depuis le bouton de mise à jour, Pistache est un ancêtre de pkill.
pkill -a -x Pistache 2>/dev/null || true
pkill -f "Pistache/assistant.py" 2>/dev/null || true
pkill -f "Pistache/moteur" 2>/dev/null || true
sleep 2
pkill -9 -a -x Pistache 2>/dev/null || true
pkill -9 -f "Pistache/assistant.py" 2>/dev/null || true
rm -rf "$HOME/Applications/Pistache.app" "$BASE/env" "$BASE"/*.py "$BASE/__pycache__"
rm -f "$HOME/Library/LaunchAgents/local.pistache.plist"
# Échange par renommage : l'ancienne version part dans une sauvegarde voisine, la nouvelle prend sa place,
# et la sauvegarde n'est retirée qu'après le nouvel emplacement en place. Un plantage ne laisse jamais zéro version.
ANCIEN_PROG="$BASE/programme.ancien-$$"
rm -rf "$ANCIEN_PROG"
if [ -e "$BASE/programme" ]; then mv "$BASE/programme" "$ANCIEN_PROG"; fi
mv "$CHANTIER/programme" "$BASE/programme" || { [ -e "$ANCIEN_PROG" ] && mv "$ANCIEN_PROG" "$BASE/programme"; exit 1; }
rm -rf "$ANCIEN_PROG"
if [ "$LIVRE" != "$BASE/bibliotheque" ]; then
  ANCIEN_LIVRE="$BASE/bibliotheque.ancien-$$"
  rm -rf "$ANCIEN_LIVRE"
  if [ -e "$BASE/bibliotheque" ]; then mv "$BASE/bibliotheque" "$ANCIEN_LIVRE"; fi
  mv "$LIVRE" "$BASE/bibliotheque" || { [ -e "$ANCIEN_LIVRE" ] && mv "$ANCIEN_LIVRE" "$BASE/bibliotheque"; exit 1; }
  rm -rf "$ANCIEN_LIVRE"
fi
if [ "$REFAIRE" = 1 ]; then
ANCIEN_APP="$(dirname "$APP")/Pistache.ancien-$$.app"
rm -rf "$ANCIEN_APP"
if [ -d "$APP" ]; then mv "$APP" "$ANCIEN_APP"; fi
mv "$NEUVE" "$APP" || { [ -e "$ANCIEN_APP" ] && mv "$ANCIEN_APP" "$APP"; exit 1; }
rm -rf "$ANCIEN_APP"
echo "$EMPREINTE" > "$BASE/enveloppe"
# L'application a changé : macOS doit redemander ses autorisations, sinon les anciennes restent cochées sans agir.
tccutil reset All local.pistache >/dev/null 2>&1 || true
rm -f "$BASE/dossiers-demandes"   # elle redemandera les dossiers et l'écran à la prochaine ouverture
fi
open "$APP"
echo
if [ "$REFAIRE" = 1 ]; then
  echo "Terminé. Pistache est dans Applications, et sa fenêtre s'ouvre."
  echo "Accepte le micro, l'accessibilité, l'enregistrement de l'écran (pour qu'elle voie) et l'accès aux dossiers quand macOS le demande."
else
  echo "Mise à jour terminée. Aucune autorisation à redonner."
fi
case "$VERDICT" in
  verrouille) echo "Vérifié : macOS interdit Internet à l'IA de Pistache. Tout reste sur ce Mac." ;;
  *) echo "Attention : le verrou réseau de macOS n'a pas pu être confirmé ($VERDICT). L'IA reste réglée hors ligne." ;;
esac
echo "Version installée : $(sed -n 's/^VERSION = "\(.*\)"/\1/p' assistant.py), depuis $(pwd)"
echo "Modèle : $IA"
echo "Pour la quitter : bouton Quitter de sa fenêtre, ou dis « Pistache, quitte-toi »."
