from django.db import models


class UsedPass(models.Model):
    """A single sign-on pass that has been used: each is good once (see views.sso)."""
    nonce = models.CharField(max_length=64, unique=True)
    used = models.DateTimeField(auto_now_add=True)


class Message(models.Model):
    """What a visitor sent through the message form (views.message). The owner reads them at /inbox/
    and is told on their phone when one arrives."""
    name = models.CharField(max_length=120)
    contact = models.CharField(max_length=200)
    body = models.TextField(max_length=5000)
    page = models.CharField(max_length=200, blank=True)
    sender = models.CharField(max_length=64, blank=True, db_index=True)  # a salted hash of the address, never the address
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-at"]
