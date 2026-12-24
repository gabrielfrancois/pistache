#!/bin/bash
# Prépare UN fichier, « Pistache.dmg », à donner à un autre Mac Apple Silicon : l'application, le programme, le moteur et les modèles.
# Là-bas, rien d'autre à installer : ni Homebrew, ni Xcode, ni Internet. Aucun souvenir, aucune fiche, aucun réglage de ce Mac n'est copié.
#   bash copier-pour-un-autre-mac.sh /Volumes/MaCle      (clé USB ou disque avec 13 Go libres, au format APFS, Mac OS étendu ou exFAT)
set -euo pipefail
cd "$(dirname "$0")"
OU="${1:-}"
[ -d "$OU" ] || { echo "Dis où mettre la copie, par exemple : bash $(basename "$0") /Volumes/MaCle"; exit 1; }
BASE="${HOME:?}/Library/Application Support/Pistache"
APP="/Applications/Pistache.app"
[ -d "$APP" ] && [ -f "$BASE/modeles/ia/pistache/config.json" ] || { echo "Installe d'abord Pistache ici : bash installer.sh"; exit 1; }
[ "$(df -g "$OU" | awk 'NR==2{print $4}')" -ge 13 ] || { echo "Il faut 13 Go libres à cet endroit."; exit 1; }
[ ! -e "$OU/Pistache.dmg" ] || { echo "Il y a déjà un Pistache.dmg à cet endroit. Mets-le d'abord à la corbeille."; exit 1; }
export PATH="/opt/homebrew/bin:$PATH"
CHANTIER="$(mktemp -d "$BASE/copie.XXXXXX")"   # même disque que les modèles : les copies sont instantanées et ne prennent pas de place
trap 'rm -rf "${CHANTIER:?}"' EXIT
D="$CHANTIER/Pistache"
mkdir -p "$D/donnees/modeles/ia"

echo "1/3  L'application et le programme"
cp -Rc "$APP" "$D/"
cp -Rc "$BASE/programme" "$BASE/bibliotheque" "$BASE/enveloppe" "$D/donnees/"
cp "$BASE/modeles/ia.txt" "$D/donnees/modeles/"

echo "2/3  Le moteur et les modèles"
if [ -x "$BASE/omlx/bin/omlx" ]; then
  cp -Rc "$BASE/omlx" "$D/donnees/"
else
  O="$(brew --prefix omlx)/libexec"
  V="$(sed -n 's/^version = \([0-9]*\.[0-9]*\).*/\1/p' "$O/pyvenv.cfg")"
  UV_PYTHON_INSTALL_BIN=0 uv python install "$V" --install-dir "$CHANTIER/py"
  for d in "$CHANTIER"/py/cpython-"$V".*; do [ -L "$d" ] || mv "$d" "$D/donnees/omlx"; done
  cp -Rc "$O/lib/python$V/site-packages/." "$D/donnees/omlx/lib/python$V/site-packages/"
  cat > "$D/donnees/omlx/bin/omlx" <<LANCE
#!/bin/sh
exec "\$(dirname "\$0")/python$V" -E -s -B -c "import sys; from omlx.cli import main; sys.argv[0] = 'omlx'; main()" "\$@"
LANCE
  chmod +x "$D/donnees/omlx/bin/omlx"
fi
env -i HOME="$CHANTIER" PATH=/usr/bin:/bin "$D/donnees/omlx/bin/omlx" --version >/dev/null || { echo "Le moteur ne marche pas une fois copié."; exit 1; }
[ -f "$BASE/modeles/mots/tokenizer.json" ] || { echo "Mets d'abord Pistache à jour ici : bash installer.sh"; exit 1; }
for m in ia/pistache voix guet mots; do
  s="$(readlink -f "$BASE/modeles/$m")"
  cp -RLc "$s" "$D/donnees/modeles/$m"
  echo "$m $(basename "$(dirname "$(dirname "$s")")") $(basename "$s")" >> "$D/donnees/modeles/ou.txt"
done
# La version de macOS qu'il faut là-bas : la plus haute que réclament l'application et le moteur.
MACOS="$( { find "$D" -path '*/mlx/*' \( -name '*.so' -o -name '*.dylib' \) -print0; printf '%s\0' "$D/Pistache.app/Contents/MacOS/Pistache"; } | xargs -0 otool -l | awk '/minos/{print int($2)}' | sort -n | tail -1)"
sed "s/@MACOS@/$MACOS/g" installer-la-copie.sh > "$D/Installer Pistache.command"
chmod +x "$D/Installer Pistache.command"
cp LISEZ-MOI.md desinstaller.sh "$D/"

echo "3/3  Le fichier à donner (quelques minutes)"
hdiutil create -quiet -volname Pistache -srcfolder "$D" -fs APFS -format UDRO "$OU/Pistache.dmg"
echo
echo "Prêt : $OU/Pistache.dmg ($(du -h "$OU/Pistache.dmg" | cut -f1)). Il faut macOS $MACOS ou plus récent sur l'autre Mac."
