#!/usr/bin/env python3
"""Notifications du site (Web Push), sans rien installer d'autre que Python.

Le site, ajouté à l'écran d'accueil du téléphone, s'abonne auprès du service de notifications de son
navigateur (celui d'Apple pour un iPhone). Ce module chiffre le texte pour cet abonnement et le remet
à ce service : lui ne voit qu'un bloc chiffré, seul le téléphone peut le lire.

  - chiffrement du message : RFC 8291 (ECDH P-256, HKDF-SHA-256, AES-128-GCM, encodage aes128gcm) ;
  - identification de l'expéditeur : RFC 8292 (VAPID, un jeton signé ES256).

La bibliothèque standard de Python n'a ni courbe elliptique ni AES : ils sont écrits ici, au plus
simple, et vérifiés contre l'exemple de la RFC 8291. Ils ne servent qu'à ces messages.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import time
import urllib.error
import urllib.parse
import urllib.request

import i18n  # noqa: E402,F401
from i18n import _, N_  # noqa: E402,F401  (le code s'écrit en anglais : voir docs/i18n.md)

# Services de notifications des navigateurs : rien n'est envoyé ailleurs, quoi que dise un abonnement.
SERVICES = ("web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com", "notify.windows.com")


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64(text):
    text = str(text).strip().replace("+", "-").replace("/", "_")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ---------------------------------------------------------------------------
# Courbe P-256
# ---------------------------------------------------------------------------
P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
A = P - 3
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
     0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def _add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    (x1, y1), (x2, y2) = p1, p2
    if x1 == x2:
        if (y1 + y2) % P == 0:
            return None
        lam = (3 * x1 * x1 + A) * pow(2 * y1, -1, P) % P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, P) % P
    x3 = (lam * lam - x1 - x2) % P
    return x3, (lam * (x1 - x3) - y1) % P


def _mul(k, point):
    out = None
    while k:
        if k & 1:
            out = _add(out, point)
        point = _add(point, point)
        k >>= 1
    return out


def _encode(point):
    return b"\x04" + point[0].to_bytes(32, "big") + point[1].to_bytes(32, "big")


def _decode(raw):
    """Un point reçu d'un abonnement : refusé s'il n'est pas sur la courbe."""
    if len(raw) != 65 or raw[0] != 4:
        raise ValueError(_("unreadable public key"))
    x, y = int.from_bytes(raw[1:33], "big"), int.from_bytes(raw[33:], "big")
    if not (0 < x < P and 0 < y < P) or (y * y - (x * x * x + A * x + B)) % P:
        raise ValueError(_("public key off the curve"))
    return x, y


def new_key():
    """(clé privée, clé publique encodée) tirées au hasard."""
    d = secrets.randbelow(N - 1) + 1
    return d, _encode(_mul(d, G))


def _sign(d, message):
    """Signature ECDSA P-256 / SHA-256, au format r||s des jetons JWT."""
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    while True:
        k = secrets.randbelow(N - 1) + 1
        r = _mul(k, G)[0] % N
        s = pow(k, -1, N) * (z + r * d) % N
        if r and s:
            return r.to_bytes(32, "big") + s.to_bytes(32, "big")


# ---------------------------------------------------------------------------
# AES-128 et son mode GCM
# ---------------------------------------------------------------------------
def _sbox():
    box, p, q = [0] * 256, 1, 1
    while True:
        p = (p ^ (p << 1) ^ (0x1B if p & 0x80 else 0)) & 0xFF
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ (q << 1 | q >> 7) ^ (q << 2 | q >> 6) ^ (q << 3 | q >> 5) ^ (q << 4 | q >> 4)
        box[p] = (x ^ 0x63) & 0xFF
        if p == 1:
            break
    box[0] = 0x63
    return box


SBOX = _sbox()


def _xtime(v):
    return ((v << 1) ^ 0x1B) & 0xFF if v & 0x80 else v << 1


def _round_keys(key):
    words = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        t = list(words[i - 1])
        if i % 4 == 0:
            t = [SBOX[t[1]] ^ rcon, SBOX[t[2]], SBOX[t[3]], SBOX[t[0]]]
            rcon = _xtime(rcon)
        words.append([a ^ b for a, b in zip(words[i - 4], t)])
    return [sum(words[r * 4:r * 4 + 4], []) for r in range(11)]


def _aes(keys, block):
    s = [b ^ k for b, k in zip(block, keys[0])]
    for rnd in range(1, 11):
        s = [SBOX[b] for b in s]
        s = [s[(i + 4 * (i % 4)) % 16] for i in range(16)]  # décalage des lignes
        if rnd < 10:
            out = []
            for c in range(0, 16, 4):
                a = s[c:c + 4]
                t = a[0] ^ a[1] ^ a[2] ^ a[3]
                out += [a[i] ^ t ^ _xtime(a[i] ^ a[(i + 1) % 4]) for i in range(4)]
            s = out
        s = [b ^ k for b, k in zip(s, keys[rnd])]
    return bytes(s)


def _gmul(x, y):
    z = 0
    for i in range(127, -1, -1):
        if (y >> i) & 1:
            z ^= x
        x = (x >> 1) ^ (0xE1 << 120) if x & 1 else x >> 1
    return z


def aes_gcm(key, nonce, plaintext):
    """AES-128-GCM sans données associées : renvoie le texte chiffré suivi de son sceau de 16 octets."""
    keys = _round_keys(key)
    h = int.from_bytes(_aes(keys, bytes(16)), "big")
    j0 = nonce + b"\x00\x00\x00\x01"
    out = bytearray()
    for i in range(0, len(plaintext), 16):
        counter = nonce + struct.pack(">I", 2 + i // 16)
        out += bytes(a ^ b for a, b in zip(plaintext[i:i + 16], _aes(keys, counter)))
    y = 0
    padded = bytes(out) + bytes(-len(out) % 16) + struct.pack(">QQ", 0, 8 * len(out))
    for i in range(0, len(padded), 16):
        y = _gmul(y ^ int.from_bytes(padded[i:i + 16], "big"), h)
    tag = bytes(a ^ b for a, b in zip(y.to_bytes(16, "big"), _aes(keys, j0)))
    return bytes(out) + tag


# ---------------------------------------------------------------------------
# Message chiffré pour un abonnement (RFC 8291) et jeton de l'expéditeur (RFC 8292)
# ---------------------------------------------------------------------------
def _hmac(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def encrypt(payload, client_public, auth, salt=None, sender=None):
    """Le corps aes128gcm à remettre au service de notifications. salt et sender ne servent qu'aux essais."""
    salt = salt or os.urandom(16)
    d, public = sender or new_key()
    shared = _mul(d, _decode(client_public))[0].to_bytes(32, "big")
    ikm = _hmac(_hmac(auth, shared), b"WebPush: info\x00" + client_public + public + b"\x01")
    prk = _hmac(salt, ikm)
    key = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    return salt + struct.pack(">IB", 4096, len(public)) + public + aes_gcm(key, nonce, payload + b"\x02")


def vapid_token(private, audience, subject, now=None):
    def part(obj):
        return b64(json.dumps(obj, separators=(",", ":")).encode("utf-8"))
    head = part({"typ": "JWT", "alg": "ES256"}) + "." + part(
        {"aud": audience, "exp": int(now or time.time()) + 12 * 3600, "sub": subject})
    return head + "." + b64(_sign(private, head.encode("ascii")))


def valid_subscription(sub):
    """Un abonnement tel que le navigateur le donne, vers un service de notifications connu."""
    try:
        url = urllib.parse.urlsplit(sub["endpoint"])
        host = (url.hostname or "").lower()
        _decode(unb64(sub["keys"]["p256dh"]))
        return (url.scheme == "https" and len(sub["endpoint"]) < 1000 and len(unb64(sub["keys"]["auth"])) == 16
                and any(host == s or host.endswith("." + s) for s in SERVICES))
    except (KeyError, TypeError, ValueError):
        return False


def send(sub, message, private, public, subject, ttl=12 * 3600):
    """Remet un message (dictionnaire) à un abonnement. Renvoie (code HTTP, détail) ; 0 si rien n'est parti.
    201 : remis. 404 ou 410 : l'abonnement n'existe plus, il faut l'oublier."""
    if not valid_subscription(sub):
        return 0, _("unreadable subscription")
    url = urllib.parse.urlsplit(sub["endpoint"])
    body = encrypt(json.dumps(message, ensure_ascii=False).encode("utf-8"), unb64(sub["keys"]["p256dh"]),
                   unb64(sub["keys"]["auth"]))
    token = vapid_token(private, "%s://%s" % (url.scheme, url.netloc), subject)
    req = urllib.request.Request(sub["endpoint"], data=body, method="POST", headers={
        "Content-Type": "application/octet-stream", "Content-Encoding": "aes128gcm", "TTL": str(int(ttl)),
        "Urgency": "high", "Authorization": "vapid t=%s, k=%s" % (token, b64(public))})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, ""
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(300).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        return 0, str(getattr(exc, "reason", exc))


def keys(path):
    """La paire de clés de ce front, créée au premier besoin : (clé privée, clé publique encodée)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return int(data["private"], 16), unb64(data["public"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    d, public = new_key()
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump({"private": "%064x" % d, "public": b64(public)}, f)
    os.replace(tmp, path)
    return d, public
