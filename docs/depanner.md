# Dépanner

## Le journal

```bash
tail -30 ~/Library/Logs/Pistache/journal.txt
```

Celui de la session d'avant est à côté, `journal-precedent.txt`. Il ne contient jamais ce qui a été dit. Une demande y laisse une ligne :

```
01:15:20 demande : 1.5 s, écran 0.0, IA 1 fois 1.5, premier mot 0.20, lus 3442 dont 3202 déjà en mémoire
```

| À lire | Ce que ça veut dire |
|---|---|
| `écran` élevé | l'application devant est lente à décrire ses boutons |
| `IA 6 fois` | elle a cherché son chemin : la demande mérite peut-être un ordre direct |
| `premier mot` élevé, peu `déjà en mémoire` | le cache ne sert pas : quelque chose qui change a été placé avant la conversation |
| `sans IA` | ordre direct |

Une erreur donne son type et les trois dernières lignes de code, par exemple `KeyError ['coeur.py:2210', …]`.

## Pannes courantes

| Signe | Cause probable |
|---|---|
| Elle n'entend rien | Autorisation Microphone, ou micro coupé dans la fenêtre |
| Elle entend mais ne clique pas | Autorisation Accessibilité. Après un changement de l'application scellée, retire Pistache de la liste puis remets-la |
| « Je n'ai pas réussi à démarrer » | Voir le journal. Souvent le moteur ou un modèle manquant : relance `bash installer.sh` |
| L'application se ferme seule | Presque toujours un appel à AppKit hors du fil principal. Voir la fin de `journal-precedent.txt` |
| Une correction n'a pas d'effet | L'installation précompile le programme. Passe par `installer.sh` plutôt que de modifier un fichier installé |
| Google montre un contrôle anti-robot | Normal après beaucoup d'essais. Elle passe à DuckDuckGo |
| Très lent sur 16 Go | La mémoire est pleine. Ferme les grosses applications, ou installe avec `--leger` |

## Mémoire sur un Mac de 16 Go

Le moteur est lancé avec une protection mémoire choisie par le code, jamais les deux options ensemble :

- RAM détectée entre 15,5 et 16,5 Go **et** modèle E4B, si cet oMLX connaît `--memory-guard-gb` : `--memory-guard-gb 9`.
- Sinon : `--memory-guard balanced` (comportement d'origine).
- Si l'option `--memory-guard-gb` est absente de `omlx serve --help` (ancienne version), le repli est `balanced`, même sur 16 Go avec E4B. Le démarrage ne plante pas pour cela.

Le plafond de 9 Go a été validé sur un MacBook Air M4 16 Go avec Gemma 4 E4B QAT 4bit (6,65 Go) uniquement : ce n'est pas une valeur universelle pour d'autres Mac ou d'autres modèles.

Si `balanced` refuse le modèle (plafond dynamique sous 6,65 Go), Pistache relance une fois E4B avec `--memory-guard-gb 9` ; autres modèles inchangés.

Pour forcer un autre plafond, ajoute dans `~/Library/Application Support/Pistache/config.json` (version 6, clé absente = automatique) :

```json
"memoire_gb": 7
```

Un nombre entre 1 et 64 (décimal arrondi à l'entier) est accepté ; toute autre valeur (0, texte, `true`, plus de 64) est ignorée et le choix automatique reprend. Relance Pistache après modification.

Le journal de démarrage donne le diagnostic, par exemple `moteur : RAM 16.0 Go, modèle …, oMLX …, protection gb, plafond 9 Go`. Si le moteur ne démarre pas, son erreur inclut la queue de `~/Library/Application Support/Pistache/moteur/moteur-erreurs.log` filtrée des clés, ce qui rend visible une cause mémoire (`memory`, `guard`, `limit`).

## Mesurer

« Pistache, mesure ta vitesse » donne le temps avant le premier mot et le débit, sur ce Mac.

## Essayer sans risque

- Écris dans la fenêtre : même chemin que la voix.
- `formulaire-test.html` et `tournees-test.xlsx` sont là pour ça.
- N'essaie pas en pilotant tout l'écran avec un autre outil : Pistache appuie parfois sur Échap.
- Elle n'envoie jamais rien, mais elle prépare de vrais brouillons : jette-les après.

## Repartir de zéro

Menu Pistache > Désinstaller Pistache…, puis la commande d'installation. Souvenirs et fiche vont à la corbeille, donc récupérables. Les identifiants confiés à Pistache sont retirés du trousseau pour de bon : il faudra les ressaisir une fois par site. Ceux de l'app Mots de passe ne sont pas touchés.
