"""Des mots pour les séances : par son, place du son, nombre de syllabes, rime, paires minimales. Tirés du lexique, jamais inventés par l'IA."""
import os
import random
import re

from coeur import nettoie, norm

SONS = {"ch": "S", "j": "Z", "ge": "Z", "gu": "g", "gue": "g", "g": "g", "s": "s", "ss": "s", "se": "s", "z": "z", "ze": "z", "f": "f", "fe": "f", "ph": "f", "v": "v", "ve": "v", "k": "k", "c": "k", "q": "k", "que": "k", "t": "t", "te": "t",
        "d": "d", "de": "d", "p": "p", "pe": "p", "b": "b", "be": "b", "m": "m", "me": "m", "n": "n", "ne": "n", "l": "l", "le": "l", "r": "R", "re": "R", "gn": "N", "a": "a", "i": "i", "ou": "u", "u": "y", "o": "[oO]", "au": "[oO]",
        "é": "e", "è": "E", "ai": "E", "eu": "[29]", "an": "@", "en": "@", "on": "§", "in": "[51]", "un": "[15]", "oi": "wa", "oin": "w5", "ui": "8i", "ill": "j", "ille": "j", "y": "j", "eil": "Ej", "ail": "aj", "euil": "9j", "ouil": "uj", "ion": "j§", "ien": "j5", "x": "ks", "che": "S", "je": "Z", "gne": "N"}
NOMBRES = {m: i for i, m in enumerate("zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split())} | {"une": 1, "vingt": 20, "trente": 30, "quelques": 8, "des": 10, "d'autres": 10}
_NATURE = {"noms": "N", "verbes": "V", "adjectifs": "A"}


def son(dit):
    """« tr », « ch », « ou » -> ses sons. Les groupes de consonnes sont composés lettre à lettre."""
    d = dit.lower().strip(" .,»«\"'")
    if d in SONS:
        return SONS[d]
    return "".join(SONS[x] for x in d) if re.fullmatch(r"[bcdfgkpstvzjlmr]{2,3}", d) else None


def comprends(phrase):
    """Ce qu'elle cherche, ou None si ce n'est pas une demande de mots."""
    p = nettoie(phrase).lower().strip(" .!?")
    c = {"n": 10}
    m = re.match(r"(?:donne|trouve|cherche|dis|propose|fais|fabrique|prépare)?(?:[- ]?moi)?\s*(?:une? (?:petite )?(?:liste|série)s? (?:de |d'|des ))?(?:(\d+|" + "|".join(NOMBRES) + r")\s+)?(?:autres\s+)?(mots|noms|verbes|adjectifs|paires minimales|rimes)\b(.*)", p)
    if not m:
        return None
    c["n"] = min(30, int(m[1]) if (m[1] or "").isdigit() else NOMBRES.get(m[1], 10))
    genre, reste = m[2], m[3]
    c["nature"] = _NATURE.get(genre, "")
    if genre == "paires minimales":
        q = re.search(r"\b([a-zéè]{1,3})\b\s*(?:/|et|ou|,|contre|-)\s*\b([a-zéè]{1,3})\b", re.sub(r"\b(pour|entre|avec|sur|les|des?|sons?|le|la)\b", " ", reste))
        c["paire"] = (son(q[1]), son(q[2])) if q else None
        return c if q and all(c["paire"]) else None
    m = re.search(r"\b(\d|" + "|".join(NOMBRES) + r")\s+syllabes?", reste)
    if m:
        c["syllabes"] = int(m[1]) if m[1].isdigit() else NOMBRES[m[1]]
    m = re.search(r"(?:qui riment? avec|en rime avec|rimes? (?:avec|en))\s+(?:le mot\s+)?([a-zà-ÿœ]+)", reste) or (re.search(r"(?:avec|en|pour)\s+([a-zà-ÿœ]+)", reste) if genre == "rimes" else None)
    if m:
        c["rime"] = m[1]
    m = re.search(r"sans (?:le |les |de )?(?:son |sons )?([a-zéè]{1,4})\b", reste)
    if m:
        c["sans"] = son(m[1])
        reste = reste[:m.start()] + reste[m.end():]
    m = re.search(r"(?:sons?|phonèmes?)\s+(?:en\s+)?([a-zéè]{1,4})\b", reste) or re.search(r"(commen\w+ par|débutent par|finissent par|terminent par|contiennent|avec|en)\s+(?:(?:un|une|le|la|du)\s+)?([a-zéè]{1,4})\b(?!\s+syllabe)", reste)
    if m:
        dit = m[m.lastindex]
        c["son"] = son(dit)
        c["dit"] = dit
        c["place"] = "debut" if re.search(r"commen|début|initial", reste) else "fin" if re.search(r"fini|termin|\bfin\b|finale?", reste) else "milieu" if re.search(r"milieu|médiane?|intérieur", reste) else ""
    if c.get("son") is None and "dit" in c:
        return None
    return c if {"syllabes", "rime", "son", "sans"} & set(c) else None


class Lexique:
    def __init__(self, chemin=os.path.join(os.path.dirname(os.path.abspath(__file__)), "lexique.tsv")):
        with open(chemin, encoding="utf-8") as f:
            self.mots = [(m, p, int(n), c) for l in f if not l.startswith("#") for m, p, n, c in [l.rstrip("\n").split("\t")]]
        self.sons = {m: p for m, p, _, _ in self.mots}
        self.dits = set()

    def cherche(self, c):
        l = [x for x in self.mots if not c.get("nature") or x[3] == c["nature"]]
        if c.get("syllabes"):
            l = [x for x in l if x[2] == c["syllabes"]]
        if c.get("sans"):
            l = [x for x in l if not re.search(c["sans"], x[1])]
        if c.get("son"):
            s = c["son"]
            motif = {"debut": rf"^(?:{s})", "fin": rf"(?:{s})$", "milieu": rf"^.+(?:{s}).+$"}.get(c["place"], s)
            l = [x for x in l if re.search(motif, x[1])]
        if c.get("rime"):
            p = self.sons.get(c["rime"])
            if not p:
                return None
            fin = re.search(r"[aiyuoOeE°29513@§][^aiyuoOeE°29513@§]*$", p)
            fin = p[max(0, fin.start() - (fin.end() - fin.start() == 1 and fin.start() > 0)):] if fin else p[-2:]
            l = [x for x in l if x[1].endswith(fin) and x[0] != c["rime"]]
        return l

    def paires(self, a, b):
        """Deux mots qui ne diffèrent que par ce son : « pain » et « bain »."""
        par_son, r = {}, []
        for m, p, n, _ in self.mots:
            if n <= 2:
                par_son.setdefault(p, m)
        for p, m in par_son.items():
            for i in (x.start() for x in re.finditer(a, p)):
                autre = par_son.get(p[:i] + b.strip("[]")[0] + p[i + 1:]) if len(b.strip("[]")) else None
                if autre and autre != m:
                    r.append(f"{m} et {autre}")
        return list(dict.fromkeys(r))

    def reponse(self, c):
        if c.get("paire"):
            l, quoi = self.paires(*c["paire"]), "paires"
        else:
            l = self.cherche(c)
            if l is None:
                return f"Je n'ai pas « {c['rime']} » dans mon lexique."
            l, quoi = [x[0] for x in l], "mots"
        l = [x for x in l if x not in self.dits] or l
        if not l:
            return "Je ne trouve aucun mot comme ça dans mon lexique."
        tete = l[:max(60, c["n"] * 4)]  # des mots courants, mais pas toujours les mêmes
        choix = random.sample(tete, min(c["n"], len(tete)))
        self.dits |= set(choix)
        return (f"Je n'en ai que {len(choix)}. " if len(choix) < c["n"] else "") + ", ".join(choix).capitalize() + "."
