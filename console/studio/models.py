from django.conf import settings
from django.db import models


class SecondStep(models.Model):
    """The second step of the operator's sign-in (docs/ADR/0010): a code from an authenticator.

    `secret` is the shared key the authenticator holds too, so it has to be kept as it is.
    `last_step` is the newest 30-second step a code was accepted for, so a code works once.
    `recovery` holds hashes of the one-time recovery codes that have not been used."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="second_step")
    secret = models.CharField(max_length=64)
    confirmed = models.BooleanField(default=False)
    last_step = models.BigIntegerField(default=0)
    recovery = models.JSONField(default=list)
    created = models.DateTimeField(auto_now_add=True)
