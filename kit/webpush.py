"""Web Push from the console service: a notification on the operator's own phone or browser when a
chat finishes, needs an answer or had to be picked up again, with no other app or account.

Implements what a push service asks of a sender and nothing more: the message encryption of
RFC 8291 (aes128gcm, RFC 8188) and the sender's signature of RFC 8292 (VAPID). Uses the
`cryptography` package the system Python already has.
"""
import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Where browsers register for push. A subscription naming any other host is refused, so the
# service cannot be pointed at an address of someone's choosing.
PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com",
              ".notify.windows.com", ".push.apple.com")


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text):
    text = "".join((text or "").split())
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _hkdf(salt, ikm, info, length):
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def _raw_public(key):
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _private(raw):
    return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())


def encrypt(plaintext, ua_public, auth_secret, as_private=None, salt=None):
    """The body to POST to a subscription's endpoint (RFC 8291 section 3.4). `as_private` and
    `salt` are random per message; they are arguments so the published example can be checked."""
    as_key = _private(as_private) if as_private else ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    as_public = _raw_public(as_key)
    shared = as_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    sealed = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_public)]) + as_public + sealed


def new_keys():
    """A sender identity: {"private": ..., "public": ...}, both base64url. The public half is what
    the page hands the browser when it subscribes."""
    key = ec.generate_private_key(ec.SECP256R1())
    return {"private": b64(key.private_numbers().private_value.to_bytes(32, "big")), "public": b64(_raw_public(key))}


def _vapid(endpoint, keys, contact):
    u = urlparse(endpoint)
    head = b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = b64(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": contact},
                            separators=(",", ":")).encode())
    r, s = decode_dss_signature(_private(unb64(keys["private"])).sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
    token = f"{head}.{claims}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f"vapid t={token}, k={keys['public']}"


def allowed(endpoint):
    u = urlparse(endpoint or "")
    host = u.hostname or ""
    return u.scheme == "https" and any(host == h or (h.startswith(".") and host.endswith(h)) for h in PUSH_HOSTS)


def send(sub, payload, keys, contact, ttl=86400, urgency="normal", post=None):
    """Send one message. Returns "ok", "gone" (the browser dropped the subscription: forget it) or
    "failed". `post(url, body, headers)` -> status code stands in for the network in checks."""
    try:
        endpoint = sub["endpoint"]
        if not allowed(endpoint):
            return "gone"
        body = encrypt(json.dumps(payload).encode(), unb64(sub["keys"]["p256dh"]), unb64(sub["keys"]["auth"]))
        headers = {"Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(ttl),
                   "Urgency": urgency, "Authorization": _vapid(endpoint, keys, contact)}
        if post:
            code = post(endpoint, body, headers)
        else:
            try:
                with urllib.request.urlopen(urllib.request.Request(endpoint, data=body, headers=headers, method="POST"), timeout=10) as r:
                    code = r.status
            except urllib.error.HTTPError as e:
                code = e.code
        return "ok" if 200 <= code < 300 else "gone" if code in (404, 410) else "failed"
    except Exception:  # noqa: BLE001
        return "failed"
