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

## Vérifier une navigation

- Pour « trouve-moi une… », `Pistache.executer` passe les résultats à `web.trouve_page`. Cette fonction essaie jusqu’à trois pages HTTPS et vérifie leur contenu. Une recette doit comporter des ingrédients et une préparation. Ce contrôle ne compare pas les avis.
- « Clique sur le lien » vise le lien visible de la page. Pour un mail dans Mail, `Courrier.verifie_signature` en mode `ouvrir_seul` limite le choix aux liens de consultation du corps du message.
- « Lis cette page » appelle `Mac.parcourt`. Le code suit la barre de défilement, ou les positions des éléments et la lecture optique, et relit le contenu à la fin. Il s’arrête si la fenêtre ou l’adresse change, au bout de deux vues immobiles ou après 18 déplacements. Les pages à défilement infini peuvent donc être incomplètes.

## Réveil

`Mac.prepare` lit passivement l’application au premier plan sur un fil distinct. La vue préparée ne sert que si la fenêtre et le processus correspondent toujours. `Pistache.traiter` libère la cible à la fin de chaque demande.

## Pointeur

`Interface._pointe` déplace un panneau transparent aux clics sur le fil principal. `Mac.pointer` conserve une référence pour la demande suivante. `cible_pointee` vérifie la fenêtre, la page, la référence et les attributs avant de remettre la cible au circuit normal de clic. Pour tester, viser deux boutons successifs et vérifier à la fois la position du panneau et le changement obtenu dans la page.

## Changer la fenêtre

Tout est dans `interface.py`, en AppKit, sans fichier de mise en page.

- **Seulement depuis le fil principal**, sinon macOS ferme l'application sans prévenir. Depuis la boucle vocale, n'appelle que les méthodes qui passent par `AppHelper.callAfter` : `message`, `etat`, `reponse`, `progres`, `numeros`, `visible`, `ouvre_fiche`, `ouvre_reglages`. Les autres (`presente`, `montre`, `montre_reglages`, `range_bulles`, et tout ce qui commence par `_`) supposent qu'on y est déjà.
- États, symboles et couleurs : `ETATS`. Idées de départ : `IDEES`.
- Les bulles : `_bulle` les crée, `range_bulles` les place. Elles sont limitées à soixante.
- La carte du bas : `_bandeau` et `_ajuste`. Le bandeau partage `_fond_fenetre` avec la conversation. Le texte reste opaque sur le fond translucide. Un texte trop long renvoie à la conversation.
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

Publier d’abord le commit de la version sur main. Télécharger l’archive codeload de son identifiant complet et calculer son SHA-256. Dans un second commit, renseigner PUBLICATION, COMMIT et SHA256_ATTENDU dans install.sh. Le bouton de mise à jour et l’installation en ligne utilisent cette même publication. Le numéro de version est dans `assistant.py` (`VERSION`) et en tête de `LISEZ-MOI.md`. Après le commit et avant de pousser, relis `git diff origin/main HEAD` : dans les tests et les exemples, seulement des noms inventés.

### Écrire dans une discussion

Dans `coeur.comprends`, une dictée avec destination explicite passe par `ecrire_chat` sans appel au modèle. Pour `rediger_chat`, Pistache prend la fin du texte lu dans la fenêtre et réutilise le préfixe de consignes de Gemma. Elle vérifie l’application, la fenêtre, son titre, l’éditeur et son contenu avant insertion. Deux conversations qui réutilisent le même éditeur vide et le même titre restent difficiles à distinguer.

Dans Mail, `Courrier.repond_mail` relit l’expéditeur, le sujet et le texte du message avant d’ouvrir la réponse. Pendant la frappe, le contrôle du focus interrompt la saisie si le corps du brouillon perd le focus. Une vérification incomplète ne déclenche jamais une seconde insertion.

### Questions sur la fenêtre active

Pour une question visuelle reconnue par `gestes.a_voir`, `Pistache.voir` demande une nouvelle capture de la fenêtre au premier plan et lit aussi son texte avec Vision. La réponse est marquée privée. Pendant deux minutes, « et là ? » reprend la question visuelle précédente avec une image neuve si aucun autre sujet ne s’est intercalé. La prélecture d’accessibilité est invalidée après un geste ou un changement de titre, même si la fenêtre est restée la même. Le cache des consignes du modèle reste indépendant.

« Tu peux lui répondre OK pour le rendez-vous ? » passe par la rédaction dans Mail. « Réponds-lui juste OK » conserve le texte littéral. Une ancienne conversation Messages ne sert plus de destinataire par défaut. Pour une demande de rédaction avec « réponds-lui » dans un terminal reconnu, seule une proposition à relire est affichée.

Dans un terminal reconnu, « demande-lui de… » produit une proposition interrogative à l’écran sans saisie et sans appel au modèle. Le bandeau indique l’attente après trois secondes. Un appel de génération sans nouveau texte pendant 45 secondes est interrompu. Ce délai ne limite pas la durée totale d’une tâche qui progresse.

Pour une recherche du dernier mail reçu, `_mail_voulu` extrait le nom avant le routage vers la recherche générale. `nom_expediteur` retire aussi « que j’ai reçu » à l’entrée de `Courrier.ouvre_mail`. Si l’expéditeur est explicitement demandé, un mot présent seulement dans l’objet ne suffit pas à sélectionner le message.

« Dernier message » ouvre Messages, même si Mail est devant. « Dernier mail » ou « dernier message dans Mail » ouvre Mail. Dans Messages, Pistache compare l’aperçu au texte de la dernière bulle et cherche une bulle reçue. Si la dernière bulle vient de l’utilisateur, elle peut ouvrir jusqu’à huit conversations et comparer les horaires visibles. Cette lecture peut marquer les conversations comme lues. Une pièce jointe est repérée par son heure et indiquée sans l’ouvrir. Le classement reste approximatif si les dates sont incomplètes. Le pointeur indique la bulle demandée. Une sélection multiple est corrigée avant toute rédaction.

Quand les deux extrémités de la liste de Mail portent une heure le même jour, Pistache compare les heures pour reconnaître un tri inversé.
