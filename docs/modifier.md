# Modifier

La boucle de travail :

1. écris d'abord la phrase dans `tests.py`, avec ce qui devrait se passer ;
2. corrige ;
3. lance toute la suite ;
4. `bash installer.sh`, puis essaie en écrivant dans la fenêtre.

## Une phrase est mal comprise

Regarde ce qu'elle devient :

```bash
python3 -c "import coeur; print(coeur.comprends('ouvre ma fiche', ['Safari']))"
```

- `None` : elle part à l'IA. Si c'est un ordre simple et fréquent, ajoute un motif dans `coeur._interprete`. Le texte y est déjà passé par `norm()` : minuscules, sans accent, sans ponctuation.
- Un mauvais ordre : un motif trop large l'attrape. Resserre-le, et vérifie que les phrases voisines passent toujours.

N'ajoute pas de liste de marques ou de mots mal entendus. Le moteur de recherche corrige les noms, et une liste n'est jamais finie.

## Ajouter un ordre direct

1. `coeur._interprete` : reconnaître la phrase et renvoyer un tuple, par exemple `("minuteur", 600)` pour dix minutes. Cherche « minuteur » dans les deux fichiers pour voir un ordre complet.
2. `Pistache.executer` dans `assistant.py` : `if quoi == "minuteur": …`. Renvoie la phrase à dire, `""` si le résultat se voit, `None` pour laisser l'IA faire.
3. Un test. `monte(...)` fait tourner la vraie boucle avec un faux Mac et renvoie les gestes, les phrases dites et l'assistante.

## Ajouter une action pour l'IA

1. Une ligne dans `CONSIGNES`, dans `coeur.py`. Courte : chaque mot est relu, et un petit modèle suit mal une longue liste.
2. Son exécution dans `coeur._faire`. Le résultat est une phrase claire. S'il contient « échec » ou « impossible », l'agent essaie autrement.
3. Si elle peut sortir quelque chose du Mac, la faire passer par `interdit()` et `_fuite()`.
4. Un test, dont un avec une page piégée.

Changer `CONSIGNES` fait relire les consignes une fois, à l'ouverture suivante (quelques secondes).

## Lui apprendre une façon de faire

Sans toucher au code, dans `savoir-faire.txt` :

```
[ameli, arrêt de travail]
Ouvre « Mes démarches », puis « Arrêt de travail ».
```

Entre crochets, les mots de la demande ou le site qui déclenchent. Deux fiches au plus sont données à l'IA. Pour la personne elle-même, le même fichier dans `~/Library/Application Support/Pistache` n'est jamais remplacé par une mise à jour.

## Changer la fenêtre

Tout est dans `interface.py`, en AppKit, sans fichier de mise en page.

- **Seulement depuis le fil principal**, sinon macOS ferme l'application sans prévenir. Depuis la boucle vocale, n'appelle que les méthodes qui passent par `AppHelper.callAfter` : `message`, `etat`, `reponse`, `progres`, `numeros`, `visible`, `ouvre_fiche`, `ouvre_reglages`. Les autres (`presente`, `montre`, `montre_reglages`, `range_bulles`, et tout ce qui commence par `_`) supposent qu'on y est déjà.
- États, symboles et couleurs : `ETATS`. Idées de départ : `IDEES`.
- Les bulles : `_bulle` les crée, `range_bulles` les place. Elles sont limitées à soixante.
- La carte du bas : `_bandeau` et `_ajuste`. Un texte trop long renvoie à la conversation.
- Les couleurs viennent de macOS (`labelColor`, `controlAccentColor`), donc le mode sombre suit tout seul.
- Grands boutons, et tout doit pouvoir se faire à la voix : on vise d'une seule main.

## Ajouter un fichier Python

Ajoute son nom à la liste `CODE` de `installer.sh`, sinon il ne sera pas installé.

## Changer de modèle

`moteur.py` charge ce que pointe `~/Library/Application Support/Pistache/modeles/ia/pistache`. Les choix sont en haut de `installer.sh`. Compare toujours avec les mêmes consignes et le même code. Aux derniers essais, Gemma 4 E4B était nettement devant les autres modèles de cette taille pour enchaîner des actions.

## Ce qui fait redemander les autorisations

`lanceur.c`, `demarre.py`, `Info.plist`, `icone.icns`, `requirements.txt`. Une bibliothèque de plus s'écrit dans `bibliotheque.in`. `bibliotheque.txt` liste les paquets et leurs empreintes, **sans ceux que l'application scellée contient déjà** (`requirements.txt`). Pour le refaire, demande la liste complète :

```bash
uv pip compile --generate-hashes --python-version 3.12 bibliotheque.in -o /tmp/bibliotheque.txt
```

Puis recopie dans `bibliotheque.txt` seulement les paquets absents de `requirements.txt`, avec leurs empreintes.

## Publier

`git push` sur `main` suffit : `install.sh` télécharge cette branche. Le numéro de version est dans `assistant.py` (`VERSION`) et en tête de `LISEZ-MOI.md`. Après le commit et avant de pousser, relis `git diff origin/main HEAD` : dans les tests et les exemples, seulement des noms inventés.
