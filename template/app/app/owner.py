"""Telling the operator something on their phone: a new sign-up, a price that moved, a job that failed.

    from .owner import tell_owner
    tell_owner("New sign-up", "Maria is bringing lasagne")

The app never reaches the console (its ports are closed to every container). It leaves a small file
on its own storage; the box passes it on within a minute, once, under the app's name, by the same
notifications the console uses for its chats (`opsbox-notify`, docs/APPS.md "Telling the operator").
The box lets an app say six things an hour, so say what the operator would want to be interrupted
for, and put the rest on a page."""
import json
import os
import time
import uuid

from django.conf import settings


def tell_owner(title, message="", urgent=False):
    """Leave a note for the operator's phone. Never raises: a notification must not break the request
    or the job that wanted to send it. Returns True when the note was left."""
    try:
        folder = os.path.join(settings.DATA_DIR, "tell-owner")
        os.makedirs(folder, exist_ok=True)
        name = "%d-%s" % (time.time() * 1000, uuid.uuid4().hex[:8])
        tmp = os.path.join(folder, "." + name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"title": str(title)[:80], "message": str(message)[:300], "urgent": bool(urgent), "at": int(time.time())}, f)
        os.replace(tmp, os.path.join(folder, name + ".json"))
        return True
    except OSError:
        return False
