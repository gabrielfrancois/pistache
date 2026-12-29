# Comprendre

## Le trajet d'une phrase

```
micro → oreille.py          découpe le son en phrases
      → Whisper base        « Pistache » a-t-il été dit ? Sinon, tout est oublié
      → Cohere Transcribe   écrit la phrase
      → assistant.py        boucle(), un_tour(), traiter(), _traiter()
           1. trains, mots par son, recherche sur un site    sans IA
           2. coeur.comprends() : un ordre direct ?          sans IA → executer()
           3. un nom de menu dit tel quel ?                  sans IA
           4. sinon coeur.agent() : regarder → décider → agir → vérifier, en boucle
      → verrou.py           examine chaque clic et chaque touche avant qu'ils partent
      → interface.py        la réponse, dans la conversation et dans la carte
```

Écrire dans la fenêtre suit exactement le même chemin, sans avoir à dire « Pistache ».

### L'écoute

`oreille.Decoupeur` produit quatre sortes d'événements : `guet` et `milieu` (quelqu'un parle, son nom a-t-il été dit ?), `essai` (petite pause : on transcrit d'avance, et un ordre complet part tout de suite), `fin` (vrai silence). C'est ce qui permet de réagir avant la fin de la phrase. `assistant.Oreille` fait tourner les deux modèles.

Elle ne réagit que si on lui parle. Quatre exceptions : la réponse à sa question, la dictée, « stop », et les trente secondes après un défilement.

### Les ordres directs

`coeur.comprends(phrase, applis)` renvoie une liste de `(application, commande)` ou `None`. Une commande est un simple tuple : `("ouvrir", "Safari")`, `("defiler", "bas", 1)`. `Pistache.executer()` les exécute et renvoie la phrase à dire, `""` si le résultat se voit, ou `None` pour passer la main à l'IA.

### L'agent

`coeur.agent()` donne au modèle la conversation, l'écran et la demande. Il répond soit en texte (c'est la réponse), soit par une action JSON. `_faire()` exécute l'action, le résultat revient au modèle, et ainsi de suite jusqu'à vingt tours.

- `nature()` sépare l'ordre simple (une action exactement) de la tâche en plusieurs étapes.
- `contrat()` limite, pour un ordre simple, les actions permises.
- `question_libre()` reconnaît une question de culture générale : réponse de tête, sans regarder l'écran. `suite_de_question()` fait de même pour « un autre ? », « et à l'ombre ? ».
- `mail_a_lire()` fait ouvrir le mail par le code avant que l'IA le résume.
- `reprise()` et `accord()` : elle insiste, ou elle dit oui.
- `_verifie_chiffres()` refuse un chiffre qui n'a été lu nulle part.
- `interdit()` et `_fuite()` : voir [Sécurité](securite.md).

## Les fichiers

| Fichier | Rôle |
|---|---|
| `lanceur.c`, `demarre.py` | L'application macOS elle-même. **Ne pas y toucher** : macOS redemanderait toutes les autorisations |
| `assistant.py` | Micro, voix, boucle principale, exécution des ordres, démarrage et arrêt |
| `coeur.py` | Compréhension, agent, mémoire, fiche, souvenirs. Aucune dépendance à macOS, donc facile à tester |
| `oreille.py` | Découpe du son |
| `moteur.py` | Lance oMLX en privé, lui parle, garde ses consignes en cache |
| `mac.py` | Lire l'écran, cliquer, menus, navigateur, onglets, recherche de fichiers |
| `verrou.py` | Le seul fichier qui agit sur macOS. Refuse les envois, les suppressions et les commandes |
| `interface.py` | Fenêtre, bulles, carte de réponse, réglages, fiche, icône de la barre des menus |
| `courrier.py` | Mail et Messages |
| `web.py` | Préparer la recherche avec Gemma, vérifier les pages et comparer les prix par le code |
| `voyages.py`, `gares.tsv` | Trains |
| `tableau.py` | Excel, Google Sheets |
| `mots.py`, `lexique.tsv` | Mots par son, rimes, paires minimales |
| `gestes.py` | Petites phrases à reconnaître : défilement, onglets, fichiers, dictée précise |
| `fichiers.py` | Carte des fichiers, en mémoire vive |
| `vue.py` | Capture de la fenêtre, lue par le même modèle |
| `savoir.py`, `savoir-faire.txt` | Marches à suivre données à l'IA seulement quand elles servent |
| `trousseau.py` | Identifiants |
| `reseau.py` | Interdit à Pistache de sortir du Mac |
| `menage.py` | Retire ses modèles à la désinstallation, jamais ceux des autres |
| `installer.sh`, `install.sh` | Installer ou mettre à jour, depuis une copie du dépôt ou en une ligne |
| `copier-pour-un-autre-mac.sh`, `installer-la-copie.sh` | Fabriquer `Pistache.dmg` et l'installer ailleurs sans Internet |
| `desinstaller.sh` | Tout retirer |

## Où sont les choses sur le Mac

| Quoi | Où |
|---|---|
| Application scellée (Python, bibliothèques) | `/Applications/Pistache.app` |
| Programme, remplacé à chaque mise à jour | `~/Library/Application Support/Pistache/programme` |
| Réglages, souvenirs, fiche | `config.json`, `souvenirs.txt`, `fiche.txt`, dans `~/Library/Application Support/Pistache` |
| Modèles | `~/.cache/huggingface/hub`, reliés depuis `Pistache/modeles` |
| Journal technique | `~/Library/Logs/Pistache/journal.txt` |

## Ce qu'elle retient

Quatre mémoires, de la plus courte à la plus longue :

1. **Le sujet** (`Memoire.sujet`) : le mail, la conversation ou le fichier qu'elle vient de montrer. Une demi-heure. C'est ce qui donne un sens à « t'en penses quoi ? ».
2. **La conversation** (`Memoire.echanges`) : quatre heures sans échange au plus, en mémoire vive. Au-delà de 3 500 caractères, le début est résumé pendant un silence. Les échanges résumés restent aussi mot pour mot dans `Memoire.anciens`, et `Memoire.rappel()` ressort ceux qui touchent à la demande. On ne résume jamais un résumé : aux essais, un âge et un prénom disparaissaient à la troisième fois.
3. **Les souvenirs** (`souvenirs.txt`) : « retiens que… ».
4. **La fiche** (`fiche.txt`) : « Me présenter ».

### La fiche

Sept champs fixes et des lignes libres, dans un fichier texte lisible : `Prénom : Camille`, `À savoir : …`. On la remplit de trois façons :

- la fenêtre « Me présenter » (`Interface.presente`). Si elle a parlé pendant que la fenêtre était ouverte, `Fiche.fusionne` garde les deux ;
- « Faisons connaissance » : six questions, et chaque réponse va droit dans son champ, sans IA (`Fiche.repond`) ;
- « je me présente, … » d'une traite (`Fiche.apprend`). L'IA range, puis le code vérifie : un mot qu'elle n'a pas dit n'entre pas, et ce que l'IA a oublié est gardé tel quel. Mots de passe, codes et numéros de carte sont écartés.

`Fiche.texte(demande)` choisit ce que l'IA reçoit : toujours le prénom et la façon de parler, le reste seulement s'il touche à la demande (`_FICHE_QUAND`). Avec la fiche entière, le modèle ne trouvait plus « chez moi » dans la liste. Avec les seules lignes utiles, si.

## Pourquoi c'est rapide

- Les ordres courants ne passent pas par l'IA.
- L'écran est lu pendant qu'elle finit sa phrase (`Mac.prepare`).
- Les consignes sont déjà lues, sur le disque (`Moteur._apprend`), puis en mémoire vive.
- La conversation est placée **au début** de chaque demande, toujours à la même place (`coeur.prefixe`), et relue d'avance pendant un silence (`Pistache.chauffe`). Mesuré sur M4 Max avec une longue conversation : 0,32 s d'attente au lieu de 0,65 s.
- Après une longue pause, le modèle se réveille dès qu'on dit « Pistache » (`_reveille_ia`).
- Pendant qu'une réponse s'écrit, seule la dernière bulle est redessinée.

Tout ce qui change d'une demande à l'autre doit donc rester **après** la conversation, jamais avant.

### Lecture des SMS récents

Pistache traite ces demandes avant les recherches et les questions sur la fenêtre active. Pour les formulations libres, Gemma reçoit uniquement la demande et peut désigner le dernier message, l’avant-dernier ou aucun des deux. En cas de doute, la demande s’arrête sans recherche Web. La lecture utilise la fenêtre principale de Messages, même si une discussion est ouverte séparément. Ouvrir un fil peut le marquer comme lu.


### Recherches Web simples

Pour une recherche publique, y compris dans un navigateur nommé, Gemma reçoit uniquement la demande de recherche. Elle sépare les préférences du sujet concret et propose un objectif et éventuellement le nom du site demandé. Les mots de la requête sont choisis par le modèle, sans liste d’adjectifs à supprimer. Le programme contrôle ces termes, puis ouvre dans le navigateur des liens réellement trouvés. Sur un site nommé, il cherche la rubrique dans les liens du même domaine. Les commandes de courrier, de fichiers et de rédaction conservent leurs propres parcours.

Pour un achat économique, la recherche guidée vise deux boutiques avec des prix lisibles, dans la limite de quatre pages de résultats marchands. Pistache trie les montants relevés et vérifie à nouveau le nom et le prix sur la page retenue. Un plafond explicite en euros est lu dans la demande initiale et appliqué aux offres en euros, même si le modèle omet le montant dans la recherche. « Moins de » exclut le plafond lui-même. La comparaison porte uniquement sur les offres qu’elle a pu lire. Une page inaccessible ou une offre qui disparaît peut empêcher de conclure.
