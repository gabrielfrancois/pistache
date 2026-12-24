#!/bin/bash
# Installe Pistache sur ce Mac, sans Internet. Rangé dans Pistache.dmg par copier-pour-un-autre-mac.sh.
set -euo pipefail
ICI="$(cd "$(dirname "$0")" && pwd)"
BASE="${HOME:?}/Library/Application Support/Pistache"
HUB="$HOME/.cache/huggingface/hub"
APP="${PISTACHE_APP:-/Applications/Pistache.app}"
[ "$(uname -m)" = "arm64" ] || { echo "Il faut un Mac avec une puce Apple (M1 ou plus récente)."; exit 1; }
[ "$(sw_vers -productVersion | cut -d. -f1)" -ge @MACOS@ ] || { echo "Il faut macOS @MACOS@ ou plus récent. Fais la mise à jour dans Réglages Système > Général > Mise à jour de logiciels, puis recommence."; exit 1; }
[ "$(df -g "$HOME" | awk 'NR==2{print $4}')" -ge 13 ] || { echo "Il faut 13 Go libres."; exit 1; }
[ -w "$(dirname "$APP")" ] || { echo "Ce compte ne peut pas installer d'application. Utilise un compte administrateur."; exit 1; }
echo "Installation de Pistache, quelques minutes…"
mkdir -p "$BASE/modeles/ia" "$HUB"
NEUF="$(mktemp -d "$BASE/neuf.XXXXXX")"   # tout est copié à côté d'abord : si la copie échoue, rien n'a changé
trap 'rm -rf "${NEUF:?}"' EXIT
ditto "$ICI/Pistache.app" "$NEUF/Pistache.app"
for d in programme bibliotheque omlx; do ditto "$ICI/donnees/$d" "$NEUF/$d"; done
poids() { if [ -d "$1" ]; then (cd "$1" && find -L . -type f ! -name '.*' -exec stat -Lf '%N %z' {} + 2>/dev/null | sort); fi; }   # la liste des fichiers et leur taille
touch "$BASE/modeles/liste.txt"
while read -r nom depot version; do   # les modèles vont dans le cache Hugging Face habituel, Pistache n'en garde qu'un lien
  n="${depot#models--}"
  LA="$HUB/$depot/snapshots/$version"
  if [ ! -d "$HUB/$depot" ]; then NOUVEAU=1; else NOUVEAU=0; fi
  if [ -n "$(comm -23 <(poids "$ICI/donnees/modeles/$nom") <(poids "$LA"))" ]; then   # absent, ou téléchargé à moitié
    echo "  modèle : ${n/--//}"
    ditto "$ICI/donnees/modeles/$nom" "$NEUF/modele"
    mkdir -p "$HUB/$depot/snapshots" "$HUB/$depot/refs" "$HUB/$depot/blobs"
    if [ -e "$LA" ]; then mkdir -p "$NEUF/incomplets"; mv "$LA" "$NEUF/incomplets/${depot}"; fi
    mv "$NEUF/modele" "$LA"
    [ -f "$HUB/$depot/refs/main" ] || printf %s "$version" > "$HUB/$depot/refs/main"
  fi
  if [ -L "$BASE/modeles/$nom" ]; then rm "$BASE/modeles/$nom"; fi
  ln -s "$HUB/$depot/snapshots/$version" "$BASE/modeles/$nom"
  # Seulement ceux qui n'étaient pas déjà là : la désinstallation ne retirera pas les modèles d'un autre outil.
  if [ "$NOUVEAU" = 1 ]; then echo "${n/--//}" >> "$BASE/modeles/liste.txt"; fi
done < "$ICI/donnees/modeles/ou.txt"
cp "$ICI/donnees/modeles/ia.txt" "$BASE/modeles/ia.txt"
xattr -cr "$NEUF"   # reçue par AirDrop, macOS la bloquerait
codesign --verify "$NEUF/Pistache.app"
mkdir "$NEUF/ancien"
if [ "$APP" = /Applications/Pistache.app ]; then pkill -x Pistache 2>/dev/null && sleep 3 || true; fi
rm -rf "$BASE/moteur/consignes"   # préparées par l'ancien moteur : refaites à la première ouverture
for d in programme bibliotheque omlx; do
  if [ -e "$BASE/$d" ]; then mv "$BASE/$d" "$NEUF/ancien/"; fi
  mv "$NEUF/$d" "$BASE/$d"
done
if [ ! -d "$APP" ] || [ "$(cat "$BASE/enveloppe" 2>/dev/null || true)" != "$(cat "$ICI/donnees/enveloppe")" ]; then
  if [ -d "$APP" ]; then mv "$APP" "$NEUF/ancien/"; fi
  mv "$NEUF/Pistache.app" "$APP"
  cp "$ICI/donnees/enveloppe" "$BASE/enveloppe"
  if [ "$APP" = /Applications/Pistache.app ]; then tccutil reset All local.pistache >/dev/null 2>&1 || true; fi
  rm -f "$BASE/dossiers-demandes"   # elle redemandera les dossiers et l'écran à la prochaine ouverture
fi
if [ "$APP" = /Applications/Pistache.app ]; then open "$APP"; fi
echo
echo "C'est installé. La première ouverture prend une à deux minutes."
echo "Accepte ce que macOS demande : le micro, l'accessibilité, l'enregistrement de l'écran, les dossiers."
echo "Ensuite, dis « Pistache, tu es là ? »."
