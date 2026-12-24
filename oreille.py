"""Découpe le son en phrases. Aucune dépendance au matériel : tout peut être testé."""
from collections import deque

TRAME = 512  # 32 ms à 16 kHz
DUREE = TRAME / 16000
FENETRE = 94  # trois secondes : ce que la petite oreille écoute pour reconnaître son nom


def niveau(trame):
    return float((trame * trame).mean()) ** 0.5 if hasattr(trame, "mean") else 0.0


class Decoupeur:
    """Trois temps. « guet » : quelqu'un vient de prendre la parole, est-ce à elle qu'on parle ? Elle le sait donc avant la fin de la phrase.
    « essai » : dès une courte pause, on transcrit d'avance et un ordre complet part tout de suite. « fin » : vrai silence.
    Un bruit de fond (vidéo, collègue) garde la phrase ouverte : on note chaque reprise de parole, car son nom peut être dit à n'importe laquelle."""

    def __init__(self, essai=0.32, silence=0.75, maxi=45):
        self.t_essai, self.t_silence, self.maxi = essai, silence, maxi
        self.version = self.numero = 0
        self.vide()

    def vide(self):
        self.avant, self.phrase, self.calme, self.parole, self.essaye = deque(maxlen=12), [], 0, 0, False
        self.debuts, self.depuis, self.eveil, self.fort, self.forces = [0], 0, None, 0.0, deque(maxlen=FENETRE)

    def seuil(self):
        return 0.35 if self.phrase else 0.55

    def eveille(self, numero, debut):
        """C'est bien à elle qu'on parle, depuis cette trame. Ce qui est nettement moins fort que cette voix n'est plus que du bruit de fond."""
        if not self.phrase or numero != self.numero:
            return False
        self.eveil = debut
        if debut:
            f = sorted(list(self.forces)[-max(1, len(self.phrase) - debut):])
            self.fort = f[int(0.8 * (len(f) - 1))]
        return True

    def avance(self, trame, voix):
        """Renvoie None, ou (genre, version, trames, (numéro de la phrase, reprises de parole))."""
        n = niveau(trame)
        if self.fort and n < 0.3 * self.fort:
            voix = False
        if not self.phrase:
            self.avant.append(trame)
            if voix:
                self.phrase, self.calme, self.parole, self.essaye, self.depuis = list(self.avant), 0, 1, False, 1
                self.version += 1
                self.numero += 1
            return None
        self.phrase.append(trame)
        self.forces.append(n)
        if voix:
            if self.essaye:
                self.version += 1  # elle continue : l'essai en cours ne vaut plus rien
                self.essaye = False
            if self.calme >= 6:  # quelqu'un reprend la parole
                self.debuts.append(len(self.phrase) - 1 - min(self.calme, 10))
                self.depuis = 0
            self.calme, self.parole, self.depuis = 0, self.parole + 1, self.depuis + 1
            if self.eveil is None:
                if self.depuis in (20, 38):
                    return self._evt("guet", self.phrase[self.debuts[-1]:], self.debuts[-1])
                if self.depuis >= FENETRE and self.depuis % 40 == 0:  # parole sans aucune pause : son nom peut être au milieu
                    d = len(self.phrase) - FENETRE
                    return self._evt("milieu", self.phrase[d:], d)
        else:
            self.calme += 1
        long = len(self.phrase) * DUREE > self.maxi or self.eveil and (len(self.phrase) - self.eveil) * DUREE > 20
        if self.calme * DUREE >= self.t_silence or long:
            evt = self._evt("fin", self.phrase, self.debuts) if self.parole >= 5 else None
            self.vide()
            return evt
        if not self.essaye and self.parole >= 5 and self.calme * DUREE >= self.t_essai:
            self.essaye = True
            return self._evt("essai", list(self.phrase), list(self.debuts))
        return None

    def _evt(self, genre, trames, ou):
        return genre, self.version, trames, (self.numero, ou)

    def accepte(self, version):
        """L'essai est retenu. Faux si elle a déjà repris la parole."""
        if self.essaye and self.version == version:
            self.vide()
            return True
        return False
