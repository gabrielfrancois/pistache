#!/bin/bash
# Installe ou met à jour Pistache en une commande :
#   curl -fsSL https://raw.githubusercontent.com/gabrielfrancois/pistache/main/install.sh | bash
# Il télécharge le dépôt dans un dossier temporaire, puis lance installer.sh, qui fait tout le reste.
set -euo pipefail

main() {
  [ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ] || { echo "Pistache ne marche que sur un Mac Apple Silicon (M1 ou plus récent)."; exit 1; }
  export PATH="/opt/homebrew/bin:$PATH"
  command -v brew >/dev/null || { echo "Il faut d'abord Homebrew : suis la ligne affichée sur https://brew.sh, puis relance cette commande."; exit 1; }
  DOSSIER="$(mktemp -d)"
  trap 'rm -rf "$DOSSIER"' EXIT
  echo "Pistache : téléchargement du programme"
  curl -fsSL https://codeload.github.com/gabrielfrancois/pistache/tar.gz/refs/heads/main | tar -xz -C "$DOSSIER" --strip-components 1
  bash "$DOSSIER/installer.sh" "$@" </dev/null
}

main "$@"   # tout en bas : une connexion coupée au milieu ne lance rien à moitié
