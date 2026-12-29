"""Pistache n'a pas le droit de sortir de ce Mac. Deux verrous, en plus de n'avoir aucun code réseau :
- dans son propre processus, toute connexion Python vers l'extérieur est refusée, et tout sous-processus
  hors liste blanche est refusé (les appels Python `run`/`call`/`check_output` passent par `Popen`) ;
- son moteur d'IA tourne sous un profil macOS qui lui interdit Internet, sauf l'adresse locale."""
import ipaddress
import os
import sys

LOCAL = {"127.0.0.1", "::1", "localhost"}
PROFIL = '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))'
# Le gardien exact de moteur._lance : doit rester identique à la chaîne qu'il passe à `sh -c`.
GARDIEN = ('"$@" & p=$!; trap "kill $p 2>/dev/null; exit 0" TERM INT; '
           'while kill -0 "$PARENT" 2>/dev/null && kill -0 $p 2>/dev/null; do sleep 2; done; kill $p 2>/dev/null; wait $p')


def _local(hote):
    """Uniquement l'adresse locale, sans ambiguïté : nom, octets ou IP de boucle. Tout le reste est refusé."""
    if isinstance(hote, bytes):
        try:
            hote = hote.decode()
        except UnicodeDecodeError:
            return False
    if not isinstance(hote, str):
        return False
    hote = hote.strip().lower().rstrip(".")
    if hote in LOCAL:
        return True
    try:
        return ipaddress.ip_address(hote).is_loopback
    except ValueError:
        return False


def _adresse_locale(adresse):
    """Une adresse (hôte, port, …) ou un hôte seul : c'est le premier élément qui compte."""
    if isinstance(adresse, (tuple, list)):
        return bool(adresse) and _local(adresse[0])
    return _local(adresse)


def _sendmmsg_locale(messages):
    """Chaque message est (données, adresse, …) : toutes les adresses doivent être locales."""
    if isinstance(messages, (tuple, list)) and messages and isinstance(messages[0], (bytes, bytearray, memoryview)):
        return len(messages) >= 2 and _adresse_locale(messages[1])  # un seul message, pas une liste
    try:
        messages = list(messages)
    except TypeError:
        return False
    return all(isinstance(m, (tuple, list)) and len(m) >= 2 and _adresse_locale(m[1]) for m in messages)


# Sous-processus autorisés par nom de base : ceux que l'application lance réellement
# (mac.py, moteur.py, assistant.py, tableau.py, fichiers.py, courrier.py, interface.py).
# `sh` et `sandbox-exec` sont vérifiés sur leurs arguments ci-dessous, jamais à l'aveugle.
_AUTORISES = {"open", "osascript", "pkill", "sysctl", "lsof", "pgrep", "mdls", "mdfind",
              "shortcuts", "tccutil", "say", "afplay", "omlx", "true"}


def _commande_autorisee(args):
    """`subprocess.Popen` : (exécutable, arguments, …). Seul l'exécutable compte, sauf `sh`/`sandbox-exec`."""
    if not args or len(args) < 2:
        return False
    exe, argv = args[0], args[1]
    if isinstance(exe, os.PathLike):
        exe = os.fspath(exe)
    if not isinstance(exe, str) or not exe:
        return False
    if isinstance(argv, os.PathLike):
        argv = [os.fspath(argv)]
    if not isinstance(argv, (list, tuple)) or not argv:
        return False
    nom = os.path.basename(exe)
    if nom == "python3.12":
        from actualisation import PYTHON, commande
        return exe == PYTHON and list(argv) in (commande("verifier"), commande("installer"))
    if nom == "sh":  # uniquement le gardien de moteur.py : sh -c <gardien> moteur-pistache sandbox-exec -p <profil> omlx …
        return (len(argv) >= 8 and argv[1] == "-c" and argv[2] == GARDIEN and argv[3] == "moteur-pistache"
                and isinstance(argv[4], str) and os.path.basename(argv[4]) == "sandbox-exec" and argv[5] == "-p"
                and isinstance(argv[6], str) and argv[6].startswith("(version") and "(deny network-outbound" in argv[6]
                and isinstance(argv[7], str) and os.path.basename(argv[7]) == "omlx")
    if nom == "sandbox-exec":  # uniquement sa sonde et le lancement du moteur, jamais un autre programme
        return (len(argv) >= 4 and argv[1] == "-p" and isinstance(argv[2], str)
                and argv[2].startswith("(version") and "(deny network-outbound" in argv[2] and isinstance(argv[3], str)
                and os.path.basename(argv[3]) in ("true", "omlx"))
    return nom in _AUTORISES


def _bibliotheque_autorisee(args):
    """`ctypes.dlopen` : la Carbon d'interface.py et les bibliothèques système ou livrées avec
    l'application. Jamais un chemin relatif, ni une bibliothèque posée dans un dossier d'utilisateur."""
    if not args:
        return False
    nom = args[0]
    if nom is None:  # le programme courant : aucune bibliothèque chargée
        return True
    if isinstance(nom, os.PathLike):
        nom = os.fspath(nom)
    if not isinstance(nom, str) or not os.path.isabs(nom):
        return False
    interdits = (os.path.expanduser("~"), "/tmp", "/private/tmp", "/var/tmp")
    return not any(nom == p or nom.startswith(p + "/") for p in interdits)


def garde(evenement, args):
    if evenement == "subprocess.Popen":
        if not _commande_autorisee(args):
            raise PermissionError("Pistache reste sur ce Mac")
    elif evenement == "os.system" or evenement.startswith("os.exec") or evenement in ("os.spawn", "os.posix_spawn"):
        raise PermissionError("Pistache reste sur ce Mac")
    elif evenement == "ctypes.dlopen":
        if not _bibliotheque_autorisee(args):
            raise PermissionError("Pistache reste sur ce Mac")
    elif evenement in ("socket.connect", "socket.connect_ex", "socket.sendto", "socket.sendmsg"):
        if len(args) < 2 or not _adresse_locale(args[1]):
            raise PermissionError("Pistache reste sur ce Mac")
    elif evenement == "socket.sendmmsg":
        if len(args) < 2 or not (_sendmmsg_locale(args[1]) or _adresse_locale(args[1])):
            raise PermissionError("Pistache reste sur ce Mac")
    elif evenement in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex", "socket.gethostbyaddr"):
        if not args or not _local(args[0]):
            raise PermissionError("Pistache reste sur ce Mac")
    elif evenement == "socket.getnameinfo":
        if not args or not _adresse_locale(args[0]):
            raise PermissionError("Pistache reste sur ce Mac")


def verrouille():
    sys.addaudithook(garde)
