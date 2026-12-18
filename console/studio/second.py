"""The second step of the operator's sign-in: a six-digit code from an authenticator (ADR 0010).

The password alone was the only thing between the internet and an agent with root on the box.
With this on, a sign-in needs the password and a code that changes every 30 seconds (RFC 6238,
the kind every authenticator and the phone's own password manager produce), or one of eight
one-time recovery codes. It is off until the operator sets it up, signed in, at
/studio/console/second-step/, and from a shell on the box `manage.py secondstep off` removes it.
"""
import base64
import threading
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from django.core.cache import caches

from .models import SecondStep

STEP = 30
CODE_TRIES = 10          # wrong codes for the account in CODE_WINDOW before codes are refused
CODE_WINDOW = 60 * 60


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret, step):
    key = base64.b32decode(secret)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    at = digest[-1] & 0x0F
    return "%06d" % ((struct.unpack(">I", digest[at:at + 4])[0] & 0x7FFFFFFF) % 1000000)


def matching_step(secret, code, now=None):
    """The time step a code is good for (this one, the one before or the one after), or 0."""
    code = "".join(ch for ch in str(code or "") if ch in "0123456789")
    if len(code) != 6:
        return 0
    now_step = int((now or time.time()) // STEP)
    for step in (now_step, now_step - 1, now_step + 1):
        if hmac.compare_digest(code_at(secret, step), code):
            return step
    return 0


def _hash(code):
    return hashlib.sha256("".join(str(code or "").lower().split()).replace("-", "").encode()).hexdigest()


def new_recovery():
    """Eight one-time codes to show once, and the hashes to keep."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    codes = ["-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(2)) for _ in range(8)]
    return codes, [_hash(c) for c in codes]


def is_on(user):
    return SecondStep.objects.filter(user=user, confirmed=True).exists()


_COUNT_LOCK = threading.Lock()


def _locked(user):
    return caches["throttle"].get("second-step-fails:%d" % user.pk, 0) >= CODE_TRIES


def check(user, code, now=None):
    """True when `code` is this moment's code, not used before, or an unused recovery code (which
    is then spent). Wrong codes are counted for the account, whatever address they come from."""
    row = SecondStep.objects.filter(user=user, confirmed=True).first()
    if row is None:
        return False
    # The try is counted before the code is looked at, under a lock, so codes sent together each
    # take a place. A right code gives its place back.
    key = "second-step-fails:%d" % user.pk
    with _COUNT_LOCK:
        if _locked(user):
            return False
        caches["throttle"].set(key, caches["throttle"].get(key, 0) + 1, CODE_WINDOW)

    def right():
        with _COUNT_LOCK:
            caches["throttle"].set(key, max(0, caches["throttle"].get(key, 1) - 1), CODE_WINDOW)
        return True
    step = matching_step(row.secret, code, now)
    # One statement decides and records it, so two requests with the same code cannot both pass.
    if step and SecondStep.objects.filter(pk=row.pk, last_step__lt=step).update(last_step=step):
        return right()
    h = _hash(code)
    if not step and h in row.recovery:
        left = [r for r in row.recovery if r != h]
        if SecondStep.objects.filter(pk=row.pk, recovery=row.recovery).update(recovery=left):
            return right()
    return False


def locked(user):
    return _locked(user)


def link(user, secret):
    """What an authenticator opens to add the key (a tap on a phone)."""
    label = quote("Operator console:" + user.get_username())
    return "otpauth://totp/%s?secret=%s&issuer=%s&digits=6&period=30" % (label, secret, quote("Operator console"))
