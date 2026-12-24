# Documentation technique

Pour reprendre Pistache après des mois, dans cet ordre :

1. [Comprendre](comprendre.md) : le trajet d'une phrase, les fichiers, la mémoire, la fiche.
2. [Modifier](modifier.md) : ajouter un ordre, une action, un savoir-faire, changer la fenêtre ou le modèle.
3. [Sécurité](securite.md) : ce qui est interdit, où, et ce qu'il ne faut pas casser.
4. [Dépanner](depanner.md) : le journal, les pannes connues, mesurer la vitesse.

Le mode d'emploi, pour la personne qui s'en sert, est dans [LISEZ-MOI.md](../LISEZ-MOI.md).

## En cinq minutes

```bash
git clone https://github.com/gabrielfrancois/pistache.git
```
```bash
cd pistache
```
```bash
uv run --no-project --python 3.12 --with pytest --with openpyxl --with numpy python -m pytest -q tests.py
```
```bash
bash installer.sh
```

Les tests ne demandent ni micro, ni modèle, ni autorisation : macOS et l'IA y sont remplacés par des faux. `installer.sh` installe ta version modifiée à la place de l'ancienne, en quelques secondes, sans redemander les autorisations.

## Le principe à garder en tête

Le modèle est petit (4 milliards de paramètres). Il comprend bien et se trompe souvent. Donc :

- **ce que le code sait faire, le code le fait.** L'IA n'est appelée que pour ce qui reste ;
- **ce que l'IA propose, le code le vérifie** : chiffres, adresses, boutons, destinataires ;
- **ce qui est interdit l'est dans le code**, jamais dans une phrase des consignes ;
- **moins on lui en donne à lire, mieux il répond.** Fiche, souvenirs, conversation : seulement ce qui sert à la demande.
