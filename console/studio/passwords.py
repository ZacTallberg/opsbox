"""A changed password ends every sign-in that was made with the old one (ADR 0029, amendment).

Django calls `password_changed` on every validator when a user's password is saved. This one checks
nothing: it is here for that call. Sessions are removed, the marks of browsers "the operator has
used" stop counting, and open terminals are closed, exactly as "Sign out every device" does."""


class EndSignInsOnChange:
    def validate(self, password, user=None):
        return None

    def get_help_text(self):
        return ""

    def password_changed(self, password, user=None):
        if user is None or user.pk is None:
            return
        from django.contrib.auth import SESSION_KEY
        from django.contrib.sessions.models import Session

        from . import views
        mine = str(user.pk)
        for row in Session.objects.all():
            if str(row.get_decoded().get(SESSION_KEY)) == mine:
                row.delete()
        views.forget_known_devices()
        views.close_terminals()
