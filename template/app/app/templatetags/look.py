"""Small helpers for the look ({% load look %}): a colour of its own for each name, and its initials.

    <span class="avatar" style="--h:{{ person.name|hue }}">{{ person.name|initials }}</span>
"""
import hashlib

from django import template

register = template.Library()


@register.filter
def hue(value):
    """The same name always gets the same hue (0-359), and different names usually get different ones."""
    return int(hashlib.md5(str(value).strip().lower().encode("utf-8")).hexdigest()[:6], 16) % 360


@register.filter
def initials(value):
    words = [w for w in str(value).replace("-", " ").split() if w[:1].isalnum()]
    return ("".join(w[0] for w in words[:2]) or "?").upper()
