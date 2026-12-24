"""Les identifiants gardés par Pistache dans le trousseau de macOS (trousseau de session, chiffré).
Un mot de passe va du trousseau au champ de la page, et nulle part ailleurs : ni à l'IA, ni à l'écran, ni dans un journal."""
import re

SERVICE = "Pistache"
_S = {}


def _securite():
    if not _S:
        import objc
        from Foundation import NSBundle
        b = NSBundle.bundleWithPath_("/System/Library/Frameworks/Security.framework")
        objc.loadBundleFunctions(b, _S, [("SecItemCopyMatching", b"i@o^@"), ("SecItemAdd", b"i@o^@"), ("SecItemUpdate", b"i@@"), ("SecItemDelete", b"i@")])
        objc.loadBundleVariables(b, _S, [(n, b"@") for n in ("kSecClass", "kSecClassInternetPassword", "kSecAttrServer", "kSecAttrAccount", "kSecAttrLabel", "kSecAttrCreator", "kSecAttrDescription",
                                                             "kSecValueData", "kSecReturnData", "kSecReturnAttributes", "kSecMatchLimit", "kSecMatchLimitOne", "kSecMatchLimitAll")])
    return _S


def domaine(hote):
    """« www.app.doctolib.fr » -> « app.doctolib.fr ». Le port compte pour un site local."""
    return re.sub(r"^www\.", "", str(hote or "").lower())


def convient(garde, page):
    """Un identifiant de doctolib.fr sert sur pro.doctolib.fr, jamais sur doctolib.fr.pirate.com."""
    g, p = domaine(garde), domaine(page)
    return bool(g) and (p == g or p.endswith("." + g) and g.count(".") >= 1)


def _base():
    s = _securite()
    return {s["kSecClass"]: s["kSecClassInternetPassword"], s["kSecAttrDescription"]: SERVICE}


def sites():
    """[(site, identifiant)], sans aucun mot de passe."""
    s = _securite()
    err, r = s["SecItemCopyMatching"]({**_base(), s["kSecReturnAttributes"]: True, s["kSecMatchLimit"]: s["kSecMatchLimitAll"]}, None)
    return [(str(x.get(s["kSecAttrServer"]) or ""), str(x.get(s["kSecAttrAccount"]) or "")) for x in r] if err == 0 and r is not None else []


def cherche(hote):
    """(identifiant, mot de passe) pour cette page, ou None."""
    s = _securite()
    c = sorted((x for x in sites() if convient(x[0], hote)), key=lambda x: -len(x[0]))
    if not c:
        return None
    err, r = s["SecItemCopyMatching"]({**_base(), s["kSecAttrServer"]: c[0][0], s["kSecAttrAccount"]: c[0][1], s["kSecReturnData"]: True, s["kSecMatchLimit"]: s["kSecMatchLimitOne"]}, None)
    return (c[0][1], bytes(r).decode("utf-8")) if err == 0 and r is not None else None


def garde(hote, identifiant, secret):
    from Foundation import NSData
    s, h = _securite(), domaine(hote)
    d = secret.encode("utf-8")
    cle = {**_base(), s["kSecAttrServer"]: h, s["kSecAttrAccount"]: identifiant}
    donnee = NSData.dataWithBytes_length_(d, len(d))
    err = s["SecItemAdd"]({**cle, s["kSecAttrLabel"]: f"Pistache : {h}", s["kSecValueData"]: donnee}, None)
    err = err[0] if isinstance(err, tuple) else err
    if err == -25299:  # déjà là : on remplace
        err = s["SecItemUpdate"](cle, {s["kSecValueData"]: donnee})
    return err == 0


def oublie(hote):
    s, n = _securite(), 0
    for h, i in sites():
        if convient(h, hote) or convient(hote, h):
            n += s["SecItemDelete"]({**_base(), s["kSecAttrServer"]: h, s["kSecAttrAccount"]: i}) == 0
    return n
