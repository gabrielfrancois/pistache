#!/bin/bash
# Retire Pistache de ce Mac. Le plus simple reste son menu : Pistache > Désinstaller Pistache…
#   bash desinstaller.sh             garde les modèles d'IA, dont d'autres outils peuvent se servir
#   bash desinstaller.sh --modeles   supprime aussi ses modèles du cache Hugging Face
BASE="${HOME:?}/Library/Application Support/Pistache"
pkill -x Pistache 2>/dev/null
pkill -f "Pistache/assistant.py" 2>/dev/null
pkill -f "Pistache/moteur" 2>/dev/null
sleep 2
if [ "${1:-}" = "--modeles" ]; then
  # Par l'outil de Hugging Face : lui seul retire aussi les gros fichiers, rangés à part, sans toucher à ceux des autres modèles.
  "/Applications/Pistache.app/Contents/Resources/python/bin/python3" -B "$BASE/programme/menage.py" "$BASE" || echo "Les modèles n'ont pas pu être retirés du cache Hugging Face."
fi
# Ce qu'elle a retenu, la fiche et les réglages vont à la corbeille : on peut encore les reprendre.
CORBEILLE="$HOME/.Trash/Pistache $(date +%Y-%m-%d-%H%M%S)"
OU="dans la corbeille"
for f in souvenirs.txt fiche.txt savoir-faire.txt config.json; do
  if [ -f "$BASE/$f" ]; then
    # macOS refuse parfois la corbeille au Terminal : alors un dossier bien visible, jamais l'effacement.
    if ! { mkdir -p "$CORBEILLE" && mv "$BASE/$f" "$CORBEILLE/"; } 2>/dev/null; then
      CORBEILLE="$HOME/Souvenirs de Pistache"; OU="dans le dossier « Souvenirs de Pistache » de ton dossier personnel"
      mkdir -p "$CORBEILLE" && mv "$BASE/$f" "$CORBEILLE/" || { echo "Je n'arrive pas à mettre de côté ce qu'elle a retenu. Rien d'autre n'est effacé."; exit 1; }
    fi
  fi
done
# Les identifiants confiés à Pistache, rangés sous son nom dans le trousseau. Ceux de l'app Mots de passe ne sont pas concernés.
for i in $(seq 200); do security delete-internet-password -D Pistache >/dev/null 2>&1 || break; done
rm -f "$HOME/Library/LaunchAgents/local.pistache.plist"
rm -rf "/Applications/Pistache.app" "$HOME/Applications/Pistache.app" "$BASE" "$HOME/Library/Caches/Pistache" "$HOME/Library/Logs/Pistache"
tccutil reset All local.pistache >/dev/null 2>&1
echo "Pistache est désinstallée. Ce qu'elle avait retenu est $OU."
echo "Si elle figure encore dans Réglages Système > Général > Ouverture, retire-la de la liste."
[ ! -x /opt/homebrew/bin/omlx ] || echo "Pour retirer aussi le moteur, si rien d'autre ne s'en sert : brew uninstall omlx && brew autoremove"
