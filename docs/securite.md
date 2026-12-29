# Sécurité

Deux dangers : le modèle se trompe, ou une page, un mail, un document contient des ordres cachés pour le piéger. Dans les deux cas on suppose que **le modèle peut proposer n'importe quoi**. Les barrières sont donc dans le code, après lui.

| Interdit | Où |
|---|---|
| Envoyer un mail ou un message | `verrou.py` : chaque clic, touche ou action est examiné. Un geste qui enverrait lève `EnvoiRefuse` |
| Supprimer un fichier | `verrou.py`, `SuppressionRefusee`. La corbeille reste interdite même après une mise à jour depuis une version qui la permettait |
| Lancer une commande dans un terminal | `verrou.py`, `CommandeRefusee` |
| Ouvrir un programme ou un installateur | `fichiers.DOCUMENTS` : seulement des documents |
| Faire sortir quelque chose de privé dans une adresse ou une recherche | `coeur._fuite` compare avec `etat["prive"]` |
| Annoncer un chiffre inventé | `coeur._verifie_chiffres` |
| Remplir un mot de passe ailleurs que sur son site | `mac.identifier`, `trousseau.convient` : https, et le même domaine ou un de ses sous-domaines (`exemple.fr` sert sur `pro.exemple.fr`, jamais sur `exemple.fr.autre.com`) |
| Sortir du Mac | `reseau.verrouille` pour Python, `reseau.PROFIL` (bac à sable de macOS) pour le moteur |

## À ne pas casser

- **`verrou.py` est le seul fichier qui importe Quartz et agit par l'accessibilité.** Un test vérifie qu'aucun autre ne le contourne.
- **Rien de ce qui est dit n'est écrit sur le disque.** Ni phrase, ni texte dicté, ni titre de fenêtre dans le journal : seulement des durées, des types d'erreur et des numéros de ligne. Les seuls textes gardés sont `souvenirs.txt` et `fiche.txt`, à sa demande.
- **Un mot de passe n'est jamais donné à l'IA**, ni affiché, dit ou noté.
- **Quitter ferme le micro et le moteur, toujours.** Un petit gardien arrête aussi le moteur si Pistache s'arrête brutalement.
- **Le contrôle « je ne suis pas un robot » n'est jamais touché.** Pistache cherche ailleurs pendant une demi-heure.
- **Les onglets de l'utilisatrice ne sont jamais fermés.** Seulement ceux ouverts pendant la demande, et aucun au moindre doute (`Mac.range_onglets`).
- **Peu de confirmations.** Pour ce que l'IA veut faire, une seule : `coeur.grave` (envoyer, payer, supprimer, signer ou publier sans que ce soit demandé). Le programme demande aussi avant de chercher un nom propre sur Internet, couper le micro, effacer des souvenirs, enregistrer un tableau modifié, ou cliquer quand le nom ne correspond pas. En ajouter d'autres apprendrait à dire oui sans lire.

## Ce qui est privé

`etat["prive"]` rassemble ce qui ne doit pas sortir : fiche, souvenirs, mails, messages et documents lus, tableaux. `Memoire.sensible` marque une réponse qui en a repris quelque chose, pour que la conversation la garde privée ensuite. Quand tu ajoutes une source, ajoute-la à `etat["prive"]`.

Seuls les mots qu'elle a prononcés elle-même dans la demande peuvent partir dans une recherche.

## Limites connues

- `_fuite` reconnaît les mots tels quels. Un texte codé ou reformulé pourrait lui échapper.
- Un raccourci macOS fabriqué par la personne, et lancé à sa demande, fait ce qu'il contient.
- Une signature locale (« ad hoc ») : l'application n'est pas notariée par Apple.

## Le dépôt est public

`.gitignore` écarte fiche, souvenirs, réglages, journaux et notes de travail. Avant chaque publication :

```bash
git diff origin/main HEAD | grep -E '^\+' | grep -nE '[[:alnum:]._-]+@|/Users/|([0-9][ .-]?){10}'
```

Cette commande trouve adresses, chemins et numéros. Les noms de personnes, eux, ne se trouvent qu'en relisant.

### Pointeur et vérification de signature

Le pointeur de Pistache est un panneau AppKit qui ignore les clics. Il indique une cible sans octroyer de droits. Les clics gauches par coordonnées sont refusés si macOS ne trouve pas la cible, dans le Finder, dans les messageries reconnues et sur les pages de rédaction détectées. Les actions d’accessibilité restent contrôlées par `verrou.py`. La détection repose sur les informations fournies par les applications, qui peuvent être incomplètes.

« Clique sur le lien du mail pour vérifier si j’ai signé » utilise le message affiché dans Mail. `Courrier.verifie_signature` cherche un unique lien HTTPS de consultation et limite l’action à une activation par accessibilité. Le navigateur doit afficher l’adresse attendue. La réponse cite les mentions de signature de la page ou de sa lecture optique locale. Elle ne constitue pas une preuve d’identité. Le programme ne peut pas garantir les effets d’une ouverture sur le serveur distant.

### Mise à jour à la demande

Seul le bouton des réglages lance le programme séparé actualisation.py avec deux modes fixes. Le moteur reste isolé. Le programme lit les références publiques dans install.sh sur GitHub, télécharge une archive identifiée par son commit et compare son SHA-256 avant extraction. Il vérifie aussi la version avant de lancer l’installation. Il ne transmet ni conversation ni réglages. La confiance repose sur GitHub et la sécurité du dépôt. L’empreinte du même dépôt ne constitue pas une signature indépendante.
