"""Members: the other people a console is given to (ADR 0049). The operator adds them by name
(`manage.py members add "Mum"`); each gets chats of their own and no password. The first time they
sign in they type their name and choose one. A name not claimed in CLAIM_DAYS can no longer be
claimed: `members reset <name>` opens it again (and is how a forgotten password is replaced).

Members reach the console, their chats, the Files page and the apps; the operator alone reaches the
keys, the box page and the sign-in settings."""
import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone

GROUP = "members"
CLAIM_DAYS = 14


def username_for(name):
    """The account name for a person's name: its letters and digits, lowercase ("Mum" -> "mum"), cut
    where the console cuts the name of a person's chat session, so no two people can share one."""
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())[:16]


def is_operators_name(name):
    """Whether a typed name is the operator's: their account name or their first name, read the way a
    member's is ("Zac ", "ZAC" and "zac" alike). A box set up under an account like "family" still
    takes its owner's own name."""
    from django.conf import settings
    key = username_for(name)
    if not key:
        return False
    if key == username_for(settings.OPERATOR_USERNAME):
        return True
    first = get_user_model().objects.filter(username=settings.OPERATOR_USERNAME).values_list("first_name", flat=True).first()
    return bool(first) and key == username_for(first)


def is_member(user):
    return bool(user.is_authenticated and user.is_active and not user.is_superuser
                and user.groups.filter(name=GROUP).exists())


def find(name):
    """The member a typed name stands for, or None. "Mum", "mum " and "MUM" are the same person."""
    key = username_for(name)
    if not key:
        return None
    return get_user_model().objects.filter(username=key, is_active=True, is_superuser=False,
                                           groups__name=GROUP).first()


def claimable(user):
    """A member with no password yet, added (or reset) within CLAIM_DAYS."""
    return (user is not None and not user.has_usable_password()
            and user.date_joined >= timezone.now() - timedelta(days=CLAIM_DAYS))


def add(name):
    key = username_for(name)
    if not key:
        raise ValueError("a name needs a letter or a digit")
    User = get_user_model()
    # Every account's chats are kept under its name read the same way (views.console_user_key): a
    # name that reads as one already there, the operator's included, would share their chats.
    if any(username_for(u) == key for u in User.objects.values_list("username", flat=True)):
        raise ValueError("%s is taken, or reads the same as an account that has it" % key)
    if is_operators_name(name):
        raise ValueError("%s is the operator's own name" % key)
    user = User(username=key, first_name=str(name).strip()[:150])
    user.set_unusable_password()
    user.save()
    user.groups.add(Group.objects.get_or_create(name=GROUP)[0])
    return user


def reset(user):
    """No password again, claimable for another CLAIM_DAYS, and every sign-in of theirs ended."""
    user.set_unusable_password()
    user.date_joined = timezone.now()
    user.is_active = True
    user.save()
    _sign_out(user)


def remove(user):
    """They can no longer sign in, and are signed out now; their chats stay on the box."""
    user.is_active = False
    user.save(update_fields=["is_active"])
    _sign_out(user)


def _sign_out(user):
    """Every sign-in of theirs ended, and the open terminals closed: a terminal is checked against
    the sign-in only when it opens."""
    from django.contrib.auth import SESSION_KEY
    from django.contrib.sessions.models import Session
    from .views import close_terminals
    for row in Session.objects.all():
        if str(row.get_decoded().get(SESSION_KEY)) == str(user.pk):
            row.delete()
    close_terminals()


def everyone():
    return get_user_model().objects.filter(groups__name=GROUP).order_by("date_joined")
