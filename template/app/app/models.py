from django.db import models


class UsedPass(models.Model):
    """A single sign-on pass that has been used: each is good once (see views.sso)."""
    nonce = models.CharField(max_length=64, unique=True)
    used = models.DateTimeField(auto_now_add=True)
