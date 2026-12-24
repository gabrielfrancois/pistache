"""Lire, interroger et compléter un tableau Excel (.xlsx) ou CSV, sans jamais abîmer l'original."""
import csv
import datetime as dt
import io
import os
import re
import shutil
import subprocess
import zipfile
from difflib import SequenceMatcher

from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string, get_column_letter, range_boundaries

from coeur import norm, score

LISIBLES = (".xlsx", ".xlsm", ".csv")


class Souci(Exception):
    """Message à dire tel quel."""


def lisible(v):
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return v.strftime("%d/%m/%Y" if v.time() == dt.time(0) else "%d/%m/%Y %H:%M")
    if isinstance(v, dt.date):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, dt.time):
        return v.strftime("%H:%M")
    if isinstance(v, bool):
        return "oui" if v else "non"
    if isinstance(v, float):
        return f"{round(v, 6):g}".replace(".", ",") if abs(v) < 1e6 else str(v).replace(".", ",")
    return str(v).strip()


def nombre(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[\s\u202f\xa0€]", "", str(v)).replace(",", ".")
    return float(s) if re.fullmatch(r"-?\d+(\.\d+)?", s) else None


def typer(texte):
    """« 72 » devient un nombre, « 22/12/2026 » une date. « 0612… » reste du texte (téléphones, numéros)."""
    t = str(texte).strip()
    if re.fullmatch(r"-?(0|[1-9]\d{0,11})", t):
        return int(t)
    if re.fullmatch(r"-?(0|[1-9]\d{0,11})[.,]\d+", t):
        return float(t.replace(",", "."))
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", t)
    if m:
        try:
            return dt.datetime(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            pass
    return t


class Tableau:
    def __init__(self, chemin, feuille=None):
        self.chemin, self.nom = chemin, os.path.basename(chemin)
        ext = os.path.splitext(chemin)[1].lower()
        if ext not in LISIBLES:
            raise Souci("Je lis seulement les fichiers Excel récents et les CSV.")
        self.csv = ext == ".csv"
        try:
            if self.csv:
                self.feuilles, self.feuille, grille = ["CSV"], "CSV", self._csv()
            else:
                wb = load_workbook(chemin, data_only=True)
                try:
                    noms = [ws.title for ws in wb.worksheets if ws.sheet_state == "visible"] or wb.sheetnames
                    self.feuilles, self.feuille = noms, wb.active.title if wb.active.title in noms else noms[0]
                    if feuille:
                        c = max(noms, key=lambda n: score(n, feuille))
                        if score(c, feuille) < 0.62:
                            raise Souci(f"Je ne trouve pas la feuille {feuille}.")
                        self.feuille = c
                    ws = wb[self.feuille]
                    grille = [list(l) for l in ws.iter_rows(values_only=True, max_row=min(ws.max_row, 20000), max_col=min(ws.max_column, 80))]
                finally:
                    wb.close()
        except Souci:
            raise
        except PermissionError:
            raise Souci("macOS ne m'autorise pas à lire ce dossier.")
        except Exception:
            raise Souci("Je n'arrive pas à lire ce fichier. Il est peut-être protégé par un mot de passe.")
        self._analyse(grille)

    def _csv(self):
        for enc in ("utf-8-sig", "cp1252"):
            try:
                with open(self.chemin, encoding=enc, newline="") as f:
                    debut = f.read(4096)
                    f.seek(0)
                    sep = max(";,\t", key=debut.count)
                    return [[c if c != "" else None for c in l] for l in csv.reader(f, delimiter=sep)]
            except UnicodeDecodeError:
                continue
        raise ValueError

    def _analyse(self, grille):
        """Repère la ligne de titres : la première ligne avec au moins deux textes, suivie de données."""
        self.grille = grille
        pleine = lambda l: [c for c in l if c is not None and str(c).strip()]
        self.entete = 1
        for i, l in enumerate(grille[:20]):
            p = pleine(l)
            if len(p) >= 2 and sum(isinstance(c, str) for c in p) >= len(p) * 0.7:
                self.entete = i + 1
                break
        titres = grille[self.entete - 1] if grille else []
        self.colonnes = {}
        for j, c in enumerate(titres):
            if c is not None and str(c).strip():
                n = base = lisible(c)
                k = 2
                while n in self.colonnes:
                    n, k = f"{base} ({k})", k + 1
                self.colonnes[n] = j + 1
        self.lignes = [(i + 1, l) for i, l in enumerate(grille) if i >= self.entete and pleine(l)]
        self.derniere = self.lignes[-1][0] if self.lignes else self.entete

    # -------------------------------------------------------- lire
    def colonne(self, nom):
        notes = sorted(((score(c, nom), c) for c in self.colonnes), reverse=True)
        if not notes or notes[0][0] < 0.62:
            raise Souci(f"Je ne trouve pas la colonne {nom}. Il y a : {', '.join(list(self.colonnes)[:12])}.")
        if len(notes) > 1 and notes[1][0] >= notes[0][0] - 0.03:
            raise Souci(f"Deux colonnes ressemblent à {nom} : {notes[0][1]} et {notes[1][1]}. Précise laquelle.")
        return notes[0][1]

    def valeur(self, ligne, col):
        j = self.colonnes[col] - 1
        return ligne[j] if j < len(ligne) else None

    def decris(self, ligne):
        n, l = ligne
        return f"ligne {n} : " + ", ".join(f"{c} = {lisible(self.valeur(l, c))}" for c in self.colonnes if lisible(self.valeur(l, c)))[:260]

    def resume(self):
        s = f"Tableau « {self.nom} », feuille « {self.feuille} »"
        if len(self.feuilles) > 1:
            s += f" (autres feuilles : {', '.join(f for f in self.feuilles if f != self.feuille)})"
        s += f", {len(self.lignes)} lignes. Colonnes : {' | '.join(self.colonnes)}"
        return s + "".join("\n  " + self.decris(l) for l in self.lignes[:3])

    def filtre(self, filtres):
        r = self.lignes
        for nom, voulu in (filtres or {}).items():
            c, v = self.colonne(nom), norm(lisible(typer(voulu)))
            exact = [l for l in r if norm(lisible(self.valeur(l[1], c))) == v]
            r = exact or [l for l in r if v and re.search(rf"\b{re.escape(v)}\b", norm(lisible(self.valeur(l[1], c))))]
        return r

    def cherche(self, mots):
        v = norm(mots).split()
        return [l for l in self.lignes if all(m in " " + norm(" ".join(lisible(c) for c in l[1])) for m in v)] if v else self.lignes

    def calcule(self, op, colonne=None, filtres=None):
        """Le calcul est fait ici, jamais par l'IA."""
        lignes = self.filtre(filtres)
        if op == "compte":
            return f"{len(lignes)} lignes"
        c = self.colonne(colonne or "")
        brut = [self.valeur(l, c) for _, l in lignes]
        nb = [n for n in map(nombre, brut) if n is not None]
        ignores = sum(1 for b in brut if lisible(b)) - len(nb)
        if not nb:
            raise Souci(f"Il n'y a pas de nombre dans la colonne {c} pour cette recherche.")
        f = {"somme": sum, "moyenne": lambda x: sum(x) / len(x), "min": min, "max": max}.get(op)
        if not f:
            raise Souci("Je sais faire : somme, moyenne, minimum, maximum et compte.")
        return f"{op} de {c} = {lisible(round(f(nb), 2))} sur {len(nb)} valeurs" + (f" ({ignores} cases ignorées car ce ne sont pas des nombres)" if ignores else "")

    # -------------------------------------------------------- écrire
    def prepare_ligne(self, valeurs):
        return {self.colonne(c): v for c, v in valeurs.items() if str(v).strip()}

    def ajoute(self, valeurs):
        n = self.derniere + 1
        self._ecrit(n, {self.colonnes[c]: v for c, v in valeurs.items()})
        return n

    def modifie(self, n, col, valeur):
        self._ecrit(n, {self.colonnes[col]: valeur})

    def ligne_de(self, qui, colonne=None, demander=None):
        """La ligne de cette personne, même si son nom est un peu déformé. Plusieurs : celle d'aujourd'hui, sinon la seule case vide, sinon on demande."""
        v = [m for m in norm(qui).split() if m not in ("m", "mr", "mme", "mlle", "monsieur", "madame", "mademoiselle", "le", "la", "l", "les", "de", "du", "docteur", "dr")]
        if not v:
            raise Souci("De quelle ligne parles-tu ?")
        def note(l):
            mots = norm(" ".join(lisible(c) for c in l[1])).split()
            return min(max((1.0 if m == x else SequenceMatcher(None, m, x).ratio() if len(m) > 3 and len(x) > 3 else 0 for x in mots), default=0) for m in v)
        notes = [(note(l), l) for l in self.lignes]
        haut = max((n for n, _ in notes), default=0)
        if haut < 0.72:
            raise Souci(f"Je ne trouve pas {qui} dans ce tableau.")
        c = [l for n, l in notes if n >= haut - 0.02]
        if len(c) > 1:
            jour = [l for l in c if any(isinstance(typer(lisible(x)), dt.datetime) and typer(lisible(x)).date() == dt.date.today() for x in l[1])]
            vides = [l for l in c if colonne and not lisible(self.valeur(l[1], colonne))]
            c = jour if len(jour) == 1 else vides if len(vides) == 1 else c
        if len(c) > 1:
            rep = norm(demander(f"Il y a {len(c)} lignes pour {qui}. " + ". ".join(f"{i + 1}, {', '.join(lisible(x) for x in l[1][:4] if lisible(x))}" for i, l in enumerate(c[:5])) + ". Laquelle ?") if demander else "").split()
            rangs = {"un": 1, "une": 1, "premier": 1, "premiere": 1, "deux": 2, "deuxieme": 2, "trois": 3, "troisieme": 3, "quatre": 4, "cinq": 5}
            i = next((int(m) if m.isdigit() else rangs[m] for m in rep if m.isdigit() or m in rangs), 0)
            if not 1 <= i <= len(c[:5]):
                raise Souci("Je n'ai pas compris quelle ligne, alors je n'ai rien écrit.")
            return c[i - 1]
        return c[0]

    def remplit(self, colonne, qui, valeur, demander=None):
        """Écrit dans la case (colonne, personne). Renvoie la phrase à dire."""
        col = self.colonne(colonne)
        n, l = self.ligne_de(qui, col, demander)
        avant = lisible(self.valeur(l, col))
        nom = next((lisible(c) for c in l if lisible(c) and SequenceMatcher(None, norm(lisible(c)), norm(qui)).ratio() > 0.45), qui)
        self.modifie(n, col, valeur)
        return f"{col} de {nom} : {valeur}." + (f" Avant, il y avait {avant[:60]}." if avant and avant != str(valeur) else "")

    @staticmethod
    def _ref(ref):
        m = re.fullmatch(r"([A-Z]{1,2})([1-9]\d{0,4})", ref.upper())
        if not m:
            raise Souci("Je n'ai pas compris la cellule.")
        return column_index_from_string(m[1]), int(m[2])

    def lit_cellule(self, ref):
        j, n = self._ref(ref)
        return lisible(self._case(n, j))

    def _case(self, n, j):
        return self.grille[n - 1][j - 1] if n <= len(self.grille) and j <= len(self.grille[n - 1]) else None

    def ecrit_cellule(self, ref, valeur):
        j, n = self._ref(ref)
        self._ecrit(n, {j: valeur})

    def _ecrit(self, n, valeurs):
        if self.csv:
            raise Souci("Je lis les CSV, mais je n'écris que dans les fichiers Excel.")
        if ouvert_dans_excel(self.chemin):
            for col, v in valeurs.items():
                ecrit_excel(self.nom, self.feuille, f"{get_column_letter(col)}{n}", typer(v))
            enregistre_excel(self.nom)
        else:
            self._ecrit_fichier(n, valeurs)
        self._verifie(Tableau(self.chemin, self.feuille), n, valeurs)

    def _verifie(self, relu, n, valeurs):
        for col, v in valeurs.items():
            if norm(lisible(relu._case(n, col))) != norm(lisible(typer(v))):
                raise Souci("J'ai écrit, mais la relecture ne correspond pas. Vérifie le tableau.")
        self.__dict__.update(relu.__dict__)

    def _ecrit_fichier(self, n, valeurs):
        dossier = os.path.dirname(self.chemin)
        if os.path.exists(os.path.join(dossier, "~$" + self.nom)):
            raise Souci("Ce fichier est ouvert ailleurs. Ferme-le, ou ouvre-le dans Excel sur ce Mac.")
        with zipfile.ZipFile(self.chemin) as z:
            noms = z.namelist()
            fragile = any(re.search(r"drawing|chart|pivot|vbaProject|externalLink|slicer|media/", x) for x in noms)
            formules = any(b"<f" in z.read(x) and re.search(rb"<f[ >]", z.read(x)) for x in noms if x.startswith("xl/worksheets/sheet"))
        if fragile or formules or self.chemin.lower().endswith(".xlsm"):
            raise Souci("Ce tableau contient des formules, des images ou des graphiques. Ouvre-le dans Excel, et j'écrirai dedans sans rien abîmer.")
        wb = load_workbook(self.chemin)
        ws = wb[self.feuille]
        for col, v in valeurs.items():
            c = ws.cell(n, col)
            if n > self.entete + 1 and not c.has_style:
                c._style = ws.cell(n - 1, col)._style
            v = typer(v)
            c.value = v
            if isinstance(v, str):
                c.data_type = "s"  # un texte qui commence par « = » ne devient jamais une formule
            elif isinstance(v, dt.datetime) and not c.is_date:
                c.number_format = "dd/mm/yyyy"
        for t in ws.tables.values():
            a, b, x, y = range_boundaries(t.ref)
            if n == y + 1:
                t.ref = f"{get_column_letter(a)}{b}:{get_column_letter(x)}{n}"
                if t.autoFilter:
                    t.autoFilter.ref = t.ref
        base, ext = os.path.splitext(self.chemin)
        shutil.copy2(self.chemin, f"{base} (copie avant Pistache){ext}")
        tmp = os.path.join(dossier, f".{self.nom}.pistache.xlsx")
        try:
            wb.save(tmp)
            os.replace(tmp, self.chemin)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


def _pour_le_web(v):
    v = str(v).strip()
    return "'" + v if isinstance(typer(v), str) and re.match(r"[=+@0-9-]", v) else v  # garde les zéros des téléphones, et n'écrit jamais de formule


def _pareil(lu, v):
    return lu is not None and (norm(lu) == norm(lisible(typer(v))) or nombre(lu) is not None and nombre(lu) == nombre(v))


def ecrit_cases(page, cases):
    """Plusieurs cases nommées d'un tableau en ligne, même vide : [(texte, « B2 »)]. Écrites une par une, puis relues ensemble."""
    for i, (v, ref) in enumerate(cases):
        if not page.ecrire_cellule(ref, _pour_le_web(v)):
            raise Souci(f"Je n'ai pas réussi à atteindre {ref}." + (f" J'ai rempli jusqu'à {cases[i - 1][1]}." if i else " Je n'ai rien écrit."))
    grille = list(csv.reader(io.StringIO(page.copier_feuille()), delimiter="\t"))
    rates = []
    for v, ref in cases:
        col, n = Tableau._ref(ref)
        lu = grille[n - 1][col - 1] if n <= len(grille) and col <= len(grille[n - 1]) else None
        if not _pareil(lu, v):
            rates.append(ref)
    if rates:
        raise Souci(f"J'ai écrit, mais la relecture ne correspond pas en {', '.join(rates)}. Vérifie le tableau.")


class TableauWeb(Tableau):
    """Google Sheets ou Excel en ligne, dans le navigateur. `page` sait copier la feuille et écrire dans une cellule."""

    def __init__(self, page, titre):
        self.page, self.chemin, self.csv = page, "", False
        self.nom = re.sub(r"\s+[-–]\s+(Google Sheets|Google Chrome|Excel.*)$", "", titre).strip() or "ce tableau"
        self.feuilles, self.feuille = ["affichée"], "affichée"
        self._relit()

    def _relit(self):
        texte = self.page.copier_feuille()
        self._analyse([[c if c.strip() else None for c in l] for l in csv.reader(io.StringIO(texte), delimiter="\t")])

    def _meme_ligne(self, n, valeurs):
        """La ligne n affichée est-elle celle qu'on a lue ? Un filtre cache des lignes à la copie : les numéros se décalent, et la valeur irait à quelqu'un d'autre."""
        ligne = self.grille[n - 1] if n <= len(self.grille) else []
        col = next((j for j, c in enumerate(ligne, 1) if lisible(c) and j not in valeurs), None) or next((j for j, c in enumerate(ligne, 1) if lisible(c)), None)
        attendu = lisible(ligne[col - 1]) if col else ""
        lu = self.page.lire_cellule(f"{get_column_letter(col or min(valeurs))}{n}")
        if lu is None:
            raise Souci("Je n'ai pas réussi à atteindre la bonne cellule. Je n'ai rien écrit dedans.")
        if norm(lu) != norm(attendu):
            raise Souci("Les lignes affichées ne correspondent pas à ce que j'ai lu : ce tableau est peut-être filtré ou vient de changer. Je n'ai rien écrit. Enlève le filtre, puis redemande-moi.")

    def _ecrit(self, n, valeurs):
        self._meme_ligne(n, valeurs)
        for col, v in valeurs.items():
            if not self.page.ecrire_cellule(f"{get_column_letter(col)}{n}", _pour_le_web(v)):
                raise Souci("Je n'ai pas réussi à atteindre la bonne cellule. Je n'ai rien écrit dedans.")
        # Relecture des seules cases écrites : deux fois plus rapide que toute la feuille, et tout aussi sûr.
        while len(self.grille) < n:
            self.grille.append([])
        for col, v in valeurs.items():
            lu = self.page.lire_cellule(f"{get_column_letter(col)}{n}")
            if not _pareil(lu, v):
                raise Souci("J'ai écrit, mais la relecture ne correspond pas. Vérifie le tableau.")
            ligne = self.grille[n - 1]
            ligne += [None] * (col - len(ligne))
            ligne[col - 1] = lu
        self._analyse(self.grille)


# ------------------------------------------------------------ Microsoft Excel, s'il est ouvert
def _osascript(source, *args):
    r = subprocess.run(["/usr/bin/osascript", "-e", source, *args], capture_output=True, text=True, timeout=30)
    if r.returncode:
        if "-1743" in r.stderr:
            raise Souci("macOS ne m'autorise pas à piloter Excel. C'est dans Réglages, Confidentialité, Automatisation.")
        raise Souci("Excel n'a pas répondu comme prévu. Vérifie qu'aucune fenêtre n'attend une réponse.")
    return r.stdout.strip()


def _excel_lance():
    return subprocess.run(["/usr/bin/pgrep", "-x", "Microsoft Excel"], capture_output=True).returncode == 0


def ouvert_dans_excel(chemin):
    if not os.path.exists("/usr/bin/osascript") or not _excel_lance():
        return False
    noms = _osascript('tell application "Microsoft Excel"\nset AppleScript\'s text item delimiters to linefeed\nreturn (name of workbooks) as text\nend tell')
    return os.path.basename(chemin) in noms.splitlines()


def non_enregistre(nom):
    return _osascript('on run a\ntell application "Microsoft Excel" to return saved of workbook (item 1 of a)\nend run', nom) == "false"


def enregistre_excel(nom):
    _osascript('on run a\ntell application "Microsoft Excel" to save workbook (item 1 of a)\nend run', nom)


def ecrit_excel(classeur, feuille, cellule, v):
    if isinstance(v, dt.datetime):
        fmt, val = 'set number format of c to "dd/mm/yyyy"', str((v - dt.datetime(1899, 12, 30)).days)
    elif isinstance(v, (int, float)):
        fmt, val = "", repr(v)
    else:
        fmt, val = 'set number format of c to "@"' if re.match(r"[=+@0-9-]", v) else "", "(item 4 of a)"
    _osascript(f'''on run a
tell application "Microsoft Excel"
set c to range (item 3 of a) of worksheet (item 2 of a) of workbook (item 1 of a)
{fmt}
set value of c to {val}
end tell
end run''', classeur, feuille, cellule, str(v))
