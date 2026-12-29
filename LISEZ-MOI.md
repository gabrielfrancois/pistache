# Pistache 4.2, le guide complet

Assistante vocale locale pour Mac Apple Silicon (macOS 15 ou plus récent). On lui parle normalement : elle répond, clique, écrit, coche et pilote les applications.

## Installer

```bash
curl -fsSL https://raw.githubusercontent.com/gabrielfrancois/pistache/main/install.sh | bash
```

L'installateur fabrique `Pistache.app`, la met dans **/Applications** et retire les versions précédentes. Les modèles déjà téléchargés sont réutilisés. macOS demande ensuite le **micro**, l'**accessibilité**, l'**enregistrement de l'écran** (pour qu'elle voie les images et les boutons sans nom) et l'accès aux **dossiers** : accepte tout.

**Mises à jour :** la même commande. La fenêtre de Pistache affiche sa version sous son nom : vérifie que c'est la bonne. Seul le programme est remplacé, en quelques secondes, et macOS garde les autorisations. Elles ne sont redemandées que si l'application elle-même change (Python, bibliothèques, icône) ; l'installateur le dit à la fin.

Pour qu'elle s'ouvre toute seule : menu Pistache > Ouvrir au démarrage du Mac.

Pour choisir le modèle, depuis une copie du dépôt (`git clone https://github.com/gabrielfrancois/pistache.git`) :

| Commande | Modèle | Pour |
|---|---|---|
| `bash installer.sh` | choix automatique, puis gardé aux mises à jour | tous |
| `--rapide` | Gemma 4 E4B, 6 Go | tous (choix automatique) |
| `--leger` | Gemma 4 E2B, 4 Go | si le Mac manque de mémoire |

Deux petits modèles s'occupent de la voix : Whisper base (74 millions de paramètres) guette « Pistache », Cohere Transcribe 2 (2 Go) écrit la phrase. L'orthographe des noms vient ensuite de tes correspondants, de tes applications et de l'écran. Tous les modèles sont dans `~/.cache/huggingface/hub`.

Le modèle est chargé à l'ouverture et reste en mémoire jusqu'à la fermeture. « Mesure ta vitesse » donne les vrais chiffres de ce Mac.

## L'installer sur un autre Mac

Il faut un Mac Apple Silicon (M1 ou plus récent) sous macOS 27, avec 13 Go libres. Rien d'autre à installer là-bas, et pas besoin d'Internet.

1. **Sur ce Mac**, branche une clé USB ou un disque avec 13 Go libres (au format APFS, Mac OS étendu ou exFAT, pas FAT32), puis lance, avec le nom de ta clé :

```bash
bash copier-pour-un-autre-mac.sh /Volumes/MaCle
```

2. Elle fabrique un seul fichier, **Pistache.dmg** (12 Go environ), qui contient l'application, le moteur et les modèles. Tes souvenirs, ta fiche et tes réglages n'y sont pas. Tu peux aussi le donner par AirDrop.
3. **Sur l'autre Mac**, ouvre Pistache.dmg et double-clique sur **Installer Pistache.command**.
4. Si macOS refuse de l'ouvrir : ouvre l'application Terminal, écris `bash` suivi d'une espace, fais glisser « Installer Pistache.command » dans la fenêtre, puis appuie sur Entrée.
5. Accepte les autorisations : Microphone, Accessibilité, Enregistrement de l'écran, dossiers. C'est la seule étape qui demande des clics, une fois pour toutes.
6. Menu Pistache > Ouvrir au démarrage du Mac, puis dis « Pistache, mesure ta vitesse ».

Pour une mise à jour, refais la même chose : les autorisations sont gardées si l'application elle-même n'a pas changé.

## Quitter, couper le micro, supprimer

- **Masquer la conversation :** la croix rouge, ⌃⌥⌘P (partout sur le Mac), ou « Pistache, cache-toi ». Elle continue d'écouter. Le même raccourci ou « affiche-toi » la remontre.
- **Quitter :** clique sur Quitter, fais ⌘Q, ou dis « Pistache, quitte-toi ». Le micro et le moteur s'arrêtent, et la mémoire est rendue.
- **Couper le micro sans quitter :** bouton de la fenêtre ou icône de la barre des menus. Le point orange de macOS disparaît.
- **Supprimer :** menu Pistache > Désinstaller Pistache… Une case permet de supprimer aussi ses modèles. Mettre l'app à la corbeille marche aussi : il reste alors les modèles et le dossier de Pistache (réglages, et le moteur s'il est venu avec la copie). Le menu Désinstaller, lui, retire tout. Si le moteur a été installé par Homebrew, il se retire à part, avec `brew uninstall omlx`.

## Ordre précis ou tâche

- **Ordre précis** (« ouvre », « clique », « coche », « écris »…) : une seule action, celle qui est demandée. Les plus courants ne passent même pas par l'IA. Si elle ne trouve pas ce que tu nommes, elle demande.
- **Tâche** (« va sur … et trouve … », « le moins cher », « remplis … avec … », « … puis … ») : elle enchaîne les étapes jusqu'au résultat et montre où elle en est.
- **Sites :** « va sur le site de la Carpimko » ouvre le vrai site, même si le nom est mal entendu. « Montre-moi à quoi ressemble… » affiche des images.
- **Prix :** « trouve-moi des égouttoirs, le moins cher » visite plusieurs boutiques, relève les prix et laisse la moins chère ouverte. « Compare le Dyson V8 chez Darty et Boulanger » marche aussi. Elle ne voit que les boutiques visitées, pas tout Internet.
- **Si elle s'est trompée,** insiste simplement : « je t'ai demandé d'aller sur le site », « va voir les sites ». Elle reprend ta demande d'avant.
- **« Encore »** répète le dernier geste. **« Affiche la grille »** met des numéros partout sur l'écran : dis un numéro, puis un second pour cliquer à cet endroit précis. Ça marche même dans un logiciel qui ne nomme pas ses boutons.

## Mails et messages

Avec les applications Mail et Messages du Mac :

- « Montre-moi le dernier mail que j'ai reçu », « lis le mail de Paul », « lis mes mails », « résume ce mail ».
- « Lis-moi à voix haute ce que dit Paul dans son dernier mail » : elle parle pour cette fois, même si sa voix est coupée. « Clique sur le mail de Paul » l'ouvre.
- « Montre tous les mails que j'ai envoyés à Paul » : ils sont comptés, les plus récents d'abord. « Montre le mail du cabinet Morel » cherche dans toutes tes boîtes.
- « Écris un mail à paul@exemple.fr pour… » : l'adresse dite est reprise telle quelle.
- « Écris un mail à Paul pour décaler jeudi », « réponds que c'est d'accord », « dis-lui merci ».
- « Affiche la conversation avec Maman », « c'est quoi le dernier message de Maman ? »
- « Ferme ce mail » garde un brouillon. « Supprime ce mail » jette le brouillon affiché, ou met le mail reçu à la corbeille.

**Elle n'envoie jamais.** Chaque clic et chaque touche qu'elle simule passent par un contrôle du programme, que l'IA ne peut pas contourner : un geste qui enverrait est refusé. C'est toi qui cliques sur Envoyer. Une seule limite : un raccourci macOS fabriqué par toi, et que tu lui demandes de lancer, fait ce que tu y as mis.

## Pour l'orthophonie

« Donne-moi cinq mots avec le son ch au début », « … trois syllabes », « des mots qui riment avec bateau », « des paires minimales p et b », puis « encore ». Les mots viennent d'un lexique, pas de l'IA. Et aussi : « mets un minuteur de dix minutes ».

Tu peux lui apprendre des façons de faire dans `~/Library/Application Support/Pistache/savoir-faire.txt`, sur le modèle de `savoir-faire.txt`.

## Mots de passe

« Pistache, connecte-moi » fait tout : elle trouve la page de connexion, remplit et valide.

- **Première connexion à un site :** si Safari propose un identifiant de l'app Mots de passe, elle le choisit. Sinon une petite fenêtre protégée s'ouvre une seule fois pour ce site, et l'identifiant va dans le trousseau de macOS, chiffré, au nom de Pistache.
- **Les fois suivantes :** elle le prend seule dans le trousseau.
- macOS interdit à toute application, Pistache comprise, de lire directement les mots de passe de l'app Mots de passe. D'où cette première saisie. Si macOS demande Touch ID à chaque remplissage, cela se règle dans Réglages Système > Touch ID et mot de passe.
- Un mot de passe n'est jamais donné à l'IA, affiché, dit ni noté. Il n'est rempli que sur le site pour lequel il a été gardé, et seulement si la page est protégée (https).

## Mémoire

- **Conversation :** elle s'en souvient tant qu'elle reste ouverte (quatre heures sans échange au plus). Quand c'est long, elle résume le début pendant un silence, et retrouve mot pour mot ce qui a été dit plus tôt quand tu y reviens. Rien n'est écrit sur le disque.
- **À retenir pour toujours :** « retiens que … ». C'est écrit dans `~/Library/Application Support/Pistache/souvenirs.txt`, sur ce Mac seulement. N'y mets pas de noms de patients.
- **Me présenter :** dis « faisons connaissance » et réponds à six questions (« je passe » en saute une, « stop » arrête), ou raconte tout d'une traite : « je me présente, je m'appelle Camille, je suis orthophoniste à Rodez ». Elle range chaque chose à sa place et te montre ce qu'elle a retenu. « Ouvre ma fiche » montre la fenêtre pour corriger. Elle n'en utilise que ce qui sert à ta demande. Les mots de passe et les codes n'y entrent pas. La fiche est dans `fiche.txt`, au même endroit, sur ce Mac seulement.
- « Qu'est-ce que tu as retenu ? », « oublie que … », « oublie tout ».

## Réponses à lire

Une vraie réponse s'affiche en grand en bas de l'écran et y reste jusqu'à la demande suivante, quatre minutes au plus (douze secondes si elle est courte). « Cache la réponse » la ferme, « remontre ta réponse » la rouvre. Toute la conversation est dans la fenêtre.

## Premiers essais

1. « Pistache, ouvre un nouvel onglet dans Safari. »
2. « Pistache, cherche une recette de crêpes sur Google. »
3. « Pistache, c'est quoi la différence entre dyslexie et dysorthographie ? » Pendant qu'elle répond, dis « stop ».
4. « Pistache, va sur Trainline et affiche le train Paris-Lyon le plus lent demain », puis « Pistache, et le moins cher ? »
5. Dans Notes : « Pistache, mode dictée », une phrase, « remplace … par … », puis « fin de dictée ».
6. « Pistache, quitte-toi. » Le point orange doit disparaître.

## Tester les formulaires et les tableaux

Ces deux fichiers d'essai sont dans le dépôt : https://github.com/gabrielfrancois/pistache. Ouvre `formulaire-test.html` dans son navigateur et dis :

1. « Pistache, mets 72 dans Poids. »
2. « Pistache, coche Fumeur. »
3. « Pistache, mets 165 dans Taille. » Elle remplace 160.
4. « Pistache, clique sur Observations », puis « Pistache, mode dictée ».
5. « Pistache, va tout en bas », puis « Pistache, clique sur Envoyer ». Rien n'est vraiment envoyé, c'est un faux formulaire.
6. « Pistache, mets Camille dans Nom et coche Allergie connue. » Deux ordres d'un coup, sans IA.

Toujours dans ce formulaire :

- « Pistache, coche non pour Douleur. »
- « Pistache, poids 72, date de visite 22/12/2026, vit seul oui, et mets Camille dans Nom. » L'IA doit tout remplir d'un coup.

Puis avec `tournees-test.xlsx`, à laisser dans Téléchargements :

7. « Pistache, ouvre Calendrier. » Elle passe par Spotlight.
8. « Pistache, combien de kilomètres mardi dans le fichier tournées test ? » Réponse attendue : 19,5.
9. « Pistache, dans le fichier tournées test, ajoute Alix, jeudi, 9 kilomètres. » Une copie du fichier d'origine est gardée à côté.
10. Si elle utilise Microsoft Excel : ouvre ce fichier dedans et refais l'essai 9 avec un autre prénom. macOS demande une fois l'autorisation de piloter Excel, à accepter maintenant.

Dans Google Sheets ou Excel en ligne, avec une copie de ce fichier et de fausses données :

11. « Pistache, combien de kilomètres mardi dans ce tableau ? », puis « Pistache, et mercredi ? »
12. « Pistache, mets 14 en C2. » Elle remplace 12.

Refais-le avec son vrai logiciel, sur un dossier fictif. S'il n'affiche pas ses boutons à l'accessibilité de macOS, Pistache ne les verra pas.

## Ce qu'elle peut dire

| Pour | Dire |
|---|---|
| Discuter | n'importe quelle question ou idée |
| Enchaîner sur le web | va sur Carpimko, défile, ouvre le premier, clique sur mon compte, retourne en arrière |
| Trouver quelqu'un | va sur LinkedIn et trouve-moi …, clique sur son profil, défile doucement |
| Se déplacer | descends, remonte un peu, va tout en bas, retour |
| Laisser défiler | descends doucement, puis **sans dire « Pistache »** : plus vite, moins vite, remonte, « là c'est ça », « là c'est ça, clique dessus » |
| Un onglet déjà ouvert | va sur l'onglet Trainline, ferme l'onglet Trainline |
| Une page précise | ouvre la page Wikipédia sur la dyslexie |
| Fenêtre privée | ouvre une fenêtre privée (Safari, Brave…). Ce qu'elle ouvre ensuite y reste |
| Ce qui est à l'écran | qu'est-ce que tu vois ? c'est quoi cette image ? |
| Google Docs | écris BONJOUR au début sur mon google doc |
| Navigateur | ouvre un nouvel onglet dans Safari, ferme l'onglet, onglet suivant, cherche … sur Google, va sur ameli.fr |
| Fenêtres et son | ferme la fenêtre, plein écran, ferme Mail, baisse le son |
| N'importe quel menu | son nom tel quel : exporter au format PDF |
| Faire rédiger | écris un mail à Claude pour décaler le rendez-vous |
| Corriger un texte | remplace calme par agité, efface la dernière phrase, relis |
| Cliquer | clique sur Suivant, coche Fumeur, décoche Fumeur |
| Remplir | mets 72 dans Poids, champ suivant |
| Dicter une phrase | écris : patient stable |
| Dicter longtemps | mode dictée … fin de dictée |
| Quand un bouton n'a pas de nom | affiche les numéros, puis le numéro |
| Ouvrir une app | ouvre Calendrier, affiche mon terminal |
| Trouver un fichier ou un dossier | trouve le fichier tournées, affiche le dossier Vacances, puis « ouvre-le » |
| Parler de ce qu'elle vient de montrer | t'en penses quoi ? résume ce mail, le mail dont je te parle |
| Notes | ouvre mes notes et lis la dernière note |
| Retrouver un fichier | trouve mes derniers PDF, puis « ouvre le deuxième » ; ouvre mon dernier téléchargement |
| Interroger un Excel | combien de kilomètres mardi dans le fichier tournées ? |
| Compléter un Excel | dans ce tableau, ajoute Alix, jeudi, 9 kilomètres |
| Répondre à une question | coche non pour Douleur |
| Remplir un formulaire web | poids 72, vit seul oui, date de visite 22/12/2026 |
| Tableur | va en B5, mets 12 en B5, mets 8 dans la colonne Séances pour Léa |
| Une case par son contenu | complète la case journée de M. Machin en mettant n'est pas venu |
| Trains | les trains Paris-Lyon demain, affiche le plus lent |
| Prix chez Apple | le prix d'un Mac Studio à 512 Go |
| Calculer | combien font 48 fois 12 |
| Se connecter | connecte-moi |
| Enchaîner | et mercredi ? |
| Lancer un raccourci macOS | lance le raccourci Fin de journée |
| Savoir quel modèle tourne | quel modèle tu utilises ? |
| Corriger | annule |
| Arrêter | stop |
| Ne plus écouter | Pistache, pause … Pistache, reprends |

Il faut toujours dire « Pistache » en premier : une conversation à côté d'elle ne déclenche rien. Quatre exceptions : répondre à une question qu'elle vient de poser, la dictée continue, le défilement, et « stop » pendant qu'elle parle ou travaille. Ce qui n'est pas dans ce tableau est confié à l'IA. On peut aussi lui écrire dans sa fenêtre.

## Autonomie

Elle agit sans demander la permission : ouvrir, chercher, écrire, remplacer, valider, refuser les cookies. Pour les réglages protégés, macOS demande lui-même Touch ID ou le mot de passe.

Elle ne pose une question que dans ces cas :
- l'IA s'apprête à envoyer, payer, supprimer, signer ou publier alors que tu ne l'as pas demandé ;
- plusieurs boutons portent le même nom, ou aucun ne correspond à ce que tu dis ;
- chercher un nom propre sur Internet, car ça peut être un patient ;
- couper son micro, car il faudrait un clic pour le rallumer ;
- effacer ce qu'elle a retenu, mettre un fichier à la corbeille, enregistrer un tableau modifié.

Un nombre que personne n'a dit et qui n'est affiché nulle part n'est jamais écrit.

## Ce qu'elle ne peut pas faire, même si une page le lui demande

Une page web ou un mail peut contenir des ordres cachés pour piéger une IA. Ces limites sont dans le programme, l'IA ne peut pas les lever :

- **Aucun fichier supprimé.** Ni corbeille, ni « supprimer immédiatement ». Vider la corbeille reste impossible.
- **Aucune commande** lancée dans un Terminal, aucun mot de passe d'administrateur, aucun programme ni installateur ouvert.
- **Aucun envoi** de mail ou de message.
- Ce qu'elle a lu dans tes mails, tes messages ou tes documents n'est pas glissé dans une adresse ou une recherche. Cette dernière barrière reconnaît les mots tels quels : un texte codé pourrait lui échapper.
- Si Google demande « je ne suis pas un robot », elle n'y touche pas : elle cherche sur DuckDuckGo pendant une demi-heure.

## Excel

- **Google Sheets et Excel en ligne :** Pistache reste locale, mais ces tableaux sont chez Google ou Microsoft. N'y mets pas de données de patients sans l'accord de l'employeur.
- En ligne, elle copie la feuille un instant dans le presse-papiers, puis l'efface. Coupe Handoff (Réglages Système > Général > AirDrop et Handoff) pour que ce presse-papiers ne soit pas partagé avec l'iPhone. Elle vérifie la cellule avant d'écrire.
- Elle lit les `.xlsx`, `.xlsm` et `.csv` enregistrés sur le Mac. Elle écrit dans les `.xlsx`, et aussi dans les `.xlsm` ouverts dans Excel.
- Les totaux et moyennes sont calculés par le programme, pas par l'IA. Un chiffre absent des résultats n'est pas annoncé.
- Fichier ouvert dans Microsoft Excel : elle écrit dans Excel, puis enregistre le classeur.
- Fichier fermé : elle garde d'abord une « copie avant Pistache » à côté. S'il contient des formules, images ou graphiques, elle refuse et demande de l'ouvrir dans Excel.

## Confidentialité

- **Verrou :** macOS interdit Internet au moteur d'IA, et l'installateur le vérifie en essayant. Le reste de Pistache refuse aussi toute connexion vers l'extérieur. La fenêtre affiche « 100 % sur ce Mac » si le verrou est actif. On peut le lui demander : « est-ce que tout reste sur mon ordinateur ? »
- La voix, l'IA et la lecture de l'écran tournent sur le Mac. Une recherche ou un site demandé s'ouvre dans le navigateur, donc sur Internet : n'y dicte pas de nom de patient. Le programme ne parle qu'à son moteur oMLX, sur ce Mac (127.0.0.1), avec une clé privée.
- Le cache d'oMLX reste en mémoire vive : seules les instructions de Pistache, sans rien de personnel, sont gardées sur le disque pour ouvrir plus vite, et macOS interdit au moteur d'y écrire ensuite. La conversation reste en mémoire vive et disparaît à la fermeture. Seul ce qu'elle demande de retenir est écrit sur le Mac. La fenêtre garde les soixante derniers messages jusqu'à la fermeture, en mémoire vive.
- Les raccourcis macOS font ce que tu y as mis : certains peuvent utiliser Internet.
- Le son et les phrases ne sont pas enregistrés. La dictée et les formulaires n'utilisent pas le presse-papiers.
- Le micro reste ouvert, même en pause, pour entendre « Pistache ». Ce qui ne la concerne pas est oublié. Pour le fermer vraiment : « Couper le micro » ou « Quitter ».
- Elle répond par écrit, sans parler. « Pistache, parle à voix haute » lui rend la voix, « ne parle plus » la coupe. Le réglage est aussi dans son menu.
- « Écris un mail à Paul » : elle retrouve l'adresse dans tes mails, même avec le prénom seul. « Trouve l'adresse de Paul dans mes mails » marche aussi.
- Pour une garantie de plus, bloque « Pistache » dans un pare-feu comme LuLu après l'installation.

## Sa fenêtre

Tes phrases sont à droite, ses réponses à gauche. On peut aussi écrire : Entrée ou le bouton rond envoie. Pendant qu'elle travaille, ce bouton l'arrête. La croix range la fenêtre sans quitter, ⌃⌥⌘P la rouvre.

## Réglages

Le bouton **Réglages** de sa fenêtre (ou « ouvre tes réglages ») permet de :

- voir, corriger ou effacer ce dont elle se souvient, et relire votre échange en cours ;
- la faire répondre à voix haute (coupé au départ) ;
- l'ouvrir au démarrage du Mac ;
- afficher ou masquer le pointeur vert de Pistache.

Dis « Pistache, place ton curseur sur le bouton Continuer », puis « Pistache, clique dessus ». Elle vérifie que le même bouton est toujours sous sa flèche. « Clique ici » utilise la souris du Mac. La flèche verte disparaît automatiquement 1,25 seconde après le dernier geste. La cible désignée reste disponible pour la demande suivante.

Les mots mal entendus se corrigent dans `~/Library/Application Support/Pistache/config.json` (fichier créé dès qu'un réglage change, ou à créer) : `{"version": 6, "corrections": {"cardégique": "Kardégic"}}`. On peut aussi y mettre `silence` (0.6 seconde pour finir une phrase). Relance-la ensuite.

## En cas de problème

- **Elle n'entend rien ou ne clique pas :** Réglages Système > Confidentialité et sécurité, vérifie Microphone et Accessibilité, puis relance-la.
- **« Je n'ai pas réussi à démarrer » :** la raison est dans `~/Library/Logs/Pistache/journal.txt`. Ce fichier ne contient que des erreurs techniques, jamais ce qui a été dit. Si tu l'as installée par Internet, relance la même commande ; si elle vient de Pistache.dmg, relance « Installer Pistache.command » : rien n'est perdu.
- **« stop » mal entendu pendant qu'elle parle :** baisse un peu le son, ou utilise un casque.
- **Mac lent :** `curl -fsSL https://raw.githubusercontent.com/gabrielfrancois/pistache/main/install.sh | bash -s -- --leger`.

Licences : oMLX, Gemma 4 et Cohere Transcribe 2 sous Apache 2.0, Whisper sous MIT. Liste des gares (`gares.tsv`) : trainline-eu/stations, sous licence ODbL. Mots (`lexique.tsv`) : tirés de Lexique 3.83 (lexique.org), sous licence CC BY-SA 4.0. Le code de Pistache peut être utilisé et modifié librement.

### Écrire sans envoyer

- « Pistache, écris dans le chat de Codex : Bonjour » place « Bonjour » dans le champ de discussion.
- Dans Mail, affiche le message reçu puis dis « Pistache, écris un mail de réponse pour dire que je suis disponible mardi ». Relis le brouillon avant de l’envoyer toi-même.

### Retrouver un message et lire une page

- « Pistache, montre-moi l’avant-dernier message reçu » ouvre Messages. « Montre-moi les trois derniers mails » utilise Mail.
- « Pistache, fais défiler la page lentement ». Dis ensuite « plus vite », « moins vite », « remonte » ou « stop ».
- « Pistache, trouve les horaires du guichet dans cette page » cherche dans le texte accessible et montre le passage.

### Mettre à jour

Dans Réglages, clique sur **Vérifier les mises à jour**. Si une version plus récente est publiée sur GitHub, le bouton propose de l’installer. Termine ta dictée avant de lancer l’installation. Pistache redémarre et oublie la conversation en cours. Les paramètres et les modèles sont conservés.
