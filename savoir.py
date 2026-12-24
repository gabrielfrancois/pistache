"""Savoir-faire : de courtes marches à suivre, données à l'IA seulement quand la demande ou la page s'y prête. Et la recherche directe sur les sites courants, sans IA."""
import os
import re
from urllib.parse import quote_plus

from coeur import nettoie, norm

RECHERCHES = {  # « cherche Y sur X » : l'adresse des résultats
    "linkedin": "https://www.linkedin.com/search/results/people/?keywords={}", "youtube": "https://www.youtube.com/results?search_query={}",
    "leboncoin": "https://www.leboncoin.fr/recherche?text={}", "le bon coin": "https://www.leboncoin.fr/recherche?text={}", "amazon": "https://www.amazon.fr/s?k={}",
    "fnac": "https://www.fnac.com/SearchResult/ResultList.aspx?Search={}", "la fnac": "https://www.fnac.com/SearchResult/ResultList.aspx?Search={}",
    "wikipedia": "https://fr.wikipedia.org/w/index.php?search={}", "google maps": "https://www.google.com/maps/search/{}", "maps": "https://www.google.com/maps/search/{}",
    "google images": "https://www.google.com/search?udm=2&q={}", "google actualites": "https://news.google.com/search?hl=fr&gl=FR&ceid=FR:fr&q={}",
    "pages jaunes": "https://www.pagesjaunes.fr/annuaire/chercherlespros?quoiqui={}", "les pages jaunes": "https://www.pagesjaunes.fr/annuaire/chercherlespros?quoiqui={}",
    "marmiton": "https://www.marmiton.org/recettes/recherche.aspx?aqt={}", "vidal": "https://www.vidal.fr/recherche.html?query={}", "le vidal": "https://www.vidal.fr/recherche.html?query={}",
    "pubmed": "https://pubmed.ncbi.nlm.nih.gov/?term={}", "pontt": "https://www.pontt.com/recherche?q={}", "larousse": "https://www.larousse.fr/dictionnaires/francais/{}", "le larousse": "https://www.larousse.fr/dictionnaires/francais/{}",
}
_SITE = "|".join(sorted(RECHERCHES, key=len, reverse=True))
_CHERCHE = r"(?:re)?(?:cherche|chercher|trouve|trouver)(?:[- ]?moi)?"
_GENS = re.compile(r"^(?:le |la |les |un |une )?(?:profil|page|compte|vid[ée]os?|cha[iî]ne|article|recette|définition|fiche)s? (?:de |d'|du |des |sur )(?:la |le |l')?|^(?:quelqu'un|une personne|une dame|un monsieur|une femme|un homme)(?: qui s'appelle| du nom de| nommée?)? ?", re.I)
_VAGUE = {"", "quelqu un", "une personne", "quelque chose", "un profil", "une video", "un truc", "quelqu un pour moi"}


def recherche(phrase):
    """(site, mots, suite) pour « va sur LinkedIn et cherche-moi Y », ou None. `suite` : il reste quelque chose à faire après les résultats."""
    p = re.sub(r"\blinked ?in\b|\blink(?:e|ed|ed'?)? ?ine?\b", "LinkedIn", nettoie(phrase), flags=re.I).strip(" .!?")
    p = re.sub(r"[éè]", lambda m: m[0], p)
    s = _SITE.replace("wikipedia", "wikip[ée]dia").replace("actualites", "actualit[ée]s")
    m = (re.match(rf"(?:va|vas|aller|ouvre|retourne)\s+(?:sur|dans)?\s*(?:le site (?:de )?)?(?P<s>{s})[\s,]*(?:et|puis|pour)?\s*(?:tu\s+)?(?:me |m')?{_CHERCHE}\s*(?P<q>.*)$", p, re.I)
         or re.match(rf"{_CHERCHE}\s+(?P<q>.+?)\s+(?:sur|dans)\s+(?P<s>{s})(?P<r>[\s,].*)?$", p, re.I)
         or re.match(rf"{_CHERCHE}\s+(?:sur|dans)\s+(?P<s>{s})\s+(?P<q>.+)$", p, re.I))
    if not m:
        return None
    q, reste = m["q"].strip(), (m.groupdict().get("r") or "").strip(" ,")
    coupe = re.search(r"[\s,]+(?:et|puis|ensuite)\s+(?:tu\s+)?(?:me |m')?(?:dis|donne|ouvre|montre|affiche|lis|résume|compare|clique|prends|regarde|mets|lance)\b", q, re.I)
    if coupe:
        q, reste = q[:coupe.start()], q[coupe.start():]
    q = _GENS.sub("", q).strip(" ,.")
    return norm(m["s"]), "" if norm(q) in _VAGUE else q, bool(reste) or bool(re.search(r"\b(le|la|les) (plus|moins)\b", norm(phrase)))


def adresse(site, mots):
    return RECHERCHES[site].format(quote_plus(mots))


def charge(*chemins):
    """[(déclencheurs, texte)] lus dans les fichiers de savoir-faire. Ceux de l'utilisatrice passent devant."""
    r = []
    for c in chemins:
        try:
            with open(c, encoding="utf-8") as f:
                t = re.sub(r"(?m)^#.*\n?", "", f.read())
        except OSError:
            continue
        for bloc in re.split(r"(?m)^(?=\[)", t):
            m = re.match(r"\[([^\]]+)\]\s*(.+)", bloc, re.S)
            if m:
                r.append(([norm(x) for x in m[1].split(",") if norm(x)], " ".join(m[2].split())[:700]))
    return r


FICHES = charge(os.path.expanduser("~/Library/Application Support/Pistache/savoir-faire.txt"), os.path.join(os.path.dirname(os.path.abspath(__file__)), "savoir-faire.txt"))


def utiles(demande, url="", deja=(), maxi=2):
    """Les savoir-faire qui servent ici : un mot de la demande d'abord, sinon le site affiché."""
    n, hote = f" {norm(demande)} ", norm(re.sub(r"^https?://(www\.)?|/.*$", "", url or ""))
    notes = []
    for mots, texte in FICHES:
        dits = [m for m in mots if f" {m} " in n]
        note = max((len(m) + 10 for m in dits), default=0) or max((1 for m in mots if len(m) > 4 and m.replace(" ", "") in hote.replace(" ", "")), default=0)
        if note and texte not in deja:
            notes.append((note, texte))
    return [t for _, t in sorted(notes, key=lambda x: -x[0])[:maxi]]
