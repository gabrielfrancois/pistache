#!/bin/bash
# Installe ou met à jour Pistache en une commande :
#   curl -fsSL https://raw.githubusercontent.com/gabrielfrancois/pistache/main/install.sh | bash
# Il télécharge une version précise du dépôt, vérifie son empreinte, puis lance installer.sh,
# qui fait tout le reste. La version épinglée ci-dessous est mise à jour à chaque publication :
# elle ne dépend d'aucun fichier du dépôt, donc un téléchargement altéré est toujours détecté.
set -euo pipefail

PUBLICATION="4.3.1"
COMMIT="592fe88fd833132123800ea75f034aac3d915c3b"
SHA256_ATTENDU="7794238ee64a09dd0a48870a7954a8a0a8de88f26d42722df952091f0b9e1306"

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
