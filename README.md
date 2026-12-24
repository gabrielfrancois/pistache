<div align="center">

# 🌰 Pistache

**L'assistante vocale qui pilote ton Mac, sans qu'un mot n'en sorte.**

« Pistache, trouve le fichier des impôts. » « Pistache, réponds que c'est d'accord. » « Pistache, le train le moins cher demain. »

macOS 15+ · Apple Silicon · 100 % local · en français

</div>

---

Pistache est faite pour quelqu'un qui ne peut pas, ou pas facilement, se servir de ses mains. On lui parle normalement : elle ouvre, cherche, clique, écrit, remplit, et montre la réponse en grand à l'écran. L'écoute, l'intelligence et la lecture de l'écran tournent sur le Mac.

## Installer

Il faut un Mac M1 ou plus récent, 16 Go de mémoire, 20 Go libres et [Homebrew](https://brew.sh). Puis, dans le Terminal :

```bash
curl -fsSL https://raw.githubusercontent.com/gabrielfrancois/pistache/main/install.sh | bash
```

C'est tout. La commande installe le moteur, télécharge les modèles (environ 8 Go, une seule fois, dans `~/.cache/huggingface/hub`), fabrique l'application et l'ouvre. Accepte ensuite ce que macOS demande : **micro**, **accessibilité**, **enregistrement de l'écran** et **dossiers**.

**Mettre à jour :** la même commande. Les autorisations sont gardées tant que l'application elle-même ne change pas.

**Retirer :** menu Pistache > Désinstaller Pistache…

<details>
<summary>Lire le code avant de l'exécuter, ou installer sans Internet</summary>

```bash
git clone https://github.com/gabrielfrancois/pistache.git
```
```bash
bash pistache/installer.sh
```

Pour un Mac sans Homebrew ni Internet, `copier-pour-un-autre-mac.sh` fabrique un fichier `Pistache.dmg` qui contient tout. Les étapes sont dans [LISEZ-MOI.md](LISEZ-MOI.md).
</details>

## Ce qu'on peut lui dire

Commence par « Pistache », et enchaîne d'une traite.

| | |
|---|---|
| 📁 **Fichiers** | « trouve le fichier bilan mars », « affiche le dossier Vacances », « mes derniers PDF », puis « ouvre le deuxième » |
| ✉️ **Mails et messages** | « lis le dernier mail de Paul », « t'en penses quoi ? », « réponds que c'est d'accord » |
| 🌍 **Internet** | « va sur le site de la mairie », « compare les prix de cet aspirateur », « les trains Paris-Lyon demain » |
| 🖱️ **À l'écran** | « clique sur Suivant », « descends doucement », « remplis le formulaire », « c'est quoi cette image ? » |
| ✍️ **Écrire** | « mode dictée », « remplace calme par agité », « écris un mot pour l'école » |
| 📊 **Tableaux** | « combien de kilomètres mardi ? », « mets 12 en B5 » (Excel, Google Sheets) |
| 🗣️ **Orthophonie** | « dix mots avec le son ch », « des paires minimales p et b » |
| 💬 **Discuter** | n'importe quelle question, puis « résume », « et demain ? », « pourquoi ? » |

Elle suit la conversation : « ce mail », « ouvre-le », « le fichier dont je te parle » désignent ce qu'elle vient de montrer. La liste complète est dans [LISEZ-MOI.md](LISEZ-MOI.md).

## Ce qu'elle ne fera jamais

Un petit modèle peut se tromper, et une page web peut essayer de le piéger. Les limites sont donc **dans le programme**, pas dans les consignes données à l'IA :

- 🚫 **Aucun envoi.** Elle prépare mails et messages, c'est toi qui cliques sur Envoyer.
- 🚫 **Aucun fichier supprimé.** Une case des réglages, coupée au départ, autorise la corbeille, en demandant à chaque fois.
- 🚫 **Aucune commande** dans un terminal, aucun mot de passe administrateur, aucun programme téléchargé ouvert.
- 🔑 Les mots de passe restent dans le trousseau de macOS. L'IA ne les voit pas.

## Vie privée

- macOS lui-même interdit Internet au moteur d'IA. L'installateur essaie d'en sortir, et vérifie que c'est refusé.
- Rien de ce que tu dis n'est enregistré. La conversation vit en mémoire vive et disparaît à la fermeture. Seul ce que tu lui demandes de retenir est écrit, sur ton Mac.
- Un site ou une recherche s'ouvre dans ton navigateur, donc sur Internet, comme si tu l'avais tapé.

## Sous le capot

| Rôle | Modèle | Mémoire |
|---|---|---|
| Entendre « Pistache » | Whisper base | 0,1 Go |
| Écrire la phrase | Cohere Transcribe 2 | 2 Go |
| Comprendre, agir, voir | Gemma 4 E4B, par [oMLX](https://github.com/jundot/omlx) | 6 Go |

Les ordres courants (ouvrir, chercher un fichier, lire un mail, les trains, les prix) sont exécutés par du code, sans passer par l'IA : c'est plus rapide et plus sûr. Le modèle garde ses consignes et la conversation en cache, et ne relit que ce qui est nouveau.

Lancer les tests :

```bash
uv run --no-project --python 3.12 --with pytest --with openpyxl --with numpy python -m pytest -q tests.py
```

**Pour modifier Pistache**, tout est expliqué dans [docs/](docs/README.md) : le trajet d'une phrase, les fichiers, comment ajouter un ordre, la sécurité, les pannes.

## Limites

- C'est un modèle de 4 milliards de paramètres. Il réussit bien les demandes simples et moyennes, et se perd sur un site inconnu au-delà de cinq ou six étapes.
- Sur un sujet pointu, médical par exemple, elle peut se tromper avec aplomb. Demande-lui de chercher, et vérifie.
- Elle ne parle que français.
- Mise au point sur un M4 Max. Un Mac de base avec 16 Go sera plus lent : « Pistache, mesure ta vitesse » donne les vrais chiffres.

## Crédits

[Gemma 4](https://ai.google.dev/gemma), [Cohere Transcribe](https://huggingface.co/mlx-community/cohere-transcribe-2.0-6bit) et [oMLX](https://github.com/jundot/omlx) (Apache 2.0), [Whisper](https://github.com/openai/whisper) (MIT). Mots : [Lexique 3.83](http://www.lexique.org), New et Pallier, CC BY-SA 4.0. Gares : [trainline-eu/stations](https://github.com/trainline-eu/stations), ODbL.
