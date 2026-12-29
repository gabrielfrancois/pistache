#!/bin/bash
# Installe ou met à jour Pistache en une commande :
#   curl -fsSL https://raw.githubusercontent.com/gabrielfrancois/pistache/main/install.sh | bash
# Il télécharge une version précise du dépôt, vérifie son empreinte, puis lance installer.sh,
# qui fait tout le reste. La version épinglée ci-dessous est mise à jour à chaque publication :
# elle ne dépend d'aucun fichier du dépôt, donc un téléchargement altéré est toujours détecté.
set -euo pipefail

PUBLICATION="4.2.1"
COMMIT="c3d33b8ecec5c67734ad499e62793c952e42d35a"
SHA256_ATTENDU="ec2c43db1e9999884753ef6cbd5f1828d1e6da2fcb71f608ce5b9f7873b39c7c"

main() {
  [ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ] || { echo "Pistache ne marche que sur un Mac Apple Silicon (M1 ou plus récent)."; exit 1; }
  export PATH="/opt/homebrew/bin:$PATH"
  command -v brew >/dev/null || { echo "Il faut d'abord Homebrew : suis la ligne affichée sur https://brew.sh, puis relance cette commande."; exit 1; }
  DOSSIER="$(mktemp -d)"
  trap 'rm -rf "$DOSSIER"' EXIT
  echo "Pistache : téléchargement du programme"
  ARCHIVE="$DOSSIER/pistache.tar.gz"
  curl -fsSL "https://codeload.github.com/gabrielfrancois/pistache/tar.gz/$COMMIT" -o "$ARCHIVE" || { echo "Téléchargement du programme impossible. Réessaie plus tard."; exit 1; }
  OBTENU="$(shasum -a 256 "$ARCHIVE" | cut -d' ' -f1)"
  [ "$OBTENU" = "$SHA256_ATTENDU" ] || { echo "Vérification du programme échouée : l'empreinte ne correspond pas à la version épinglée. Installation arrêtée."; exit 1; }
  tar -xzf "$ARCHIVE" -C "$DOSSIER" --strip-components 1
  bash "$DOSSIER/installer.sh" "$@" </dev/null
}

main "$@"   # tout en bas : une connexion coupée au milieu ne lance rien à moitié
