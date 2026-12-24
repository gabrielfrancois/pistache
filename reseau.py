"""Pistache n'a pas le droit de sortir de ce Mac. Deux verrous, en plus de n'avoir aucun code réseau :
- dans son propre processus, toute connexion Python vers l'extérieur est refusée ;
- son moteur d'IA tourne sous un profil macOS qui lui interdit Internet, sauf l'adresse locale."""
import sys

LOCAL = {"127.0.0.1", "::1", "localhost"}
PROFIL = '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))'


def verrouille():
    def garde(evenement, args):
        if evenement in ("socket.connect", "socket.sendto", "socket.sendmsg"):
            adresse = args[1] if len(args) > 1 else None
            if isinstance(adresse, tuple) and str(adresse[0]) not in LOCAL:
                raise PermissionError("Pistache reste sur ce Mac")
        elif evenement in ("socket.getaddrinfo", "socket.gethostbyname") and args[0] and str(args[0] if not isinstance(args[0], bytes) else args[0].decode()) not in LOCAL:
            raise PermissionError("Pistache reste sur ce Mac")
    sys.addaudithook(garde)
