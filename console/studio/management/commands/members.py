"""The people a console is given to besides its operator (ADR 0049).

    manage.py members add "Mum" "Dad"   each gets an account with no password; they claim it by name
    manage.py members list              who there is, whether they have chosen a password, when last in
    manage.py members reset "Mum"       no password again (a forgotten one), and every sign-in of theirs ended
    manage.py members remove "Mum"      can no longer sign in; their chats stay on the box
"""
import json

from django.core.management.base import BaseCommand, CommandError

from studio import members


class Command(BaseCommand):
    help = "Add, list, reset or remove the people this console is given to."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["add", "list", "reset", "remove"])
        parser.add_argument("names", nargs="*")
        parser.add_argument("--json", action="store_true", help="list as JSON")

    def handle(self, action, names, **opts):
        if action == "list":
            rows = [{"name": u.first_name or u.username, "username": u.username, "active": u.is_active,
                     "password": u.has_usable_password(), "claimable": members.claimable(u),
                     "added": u.date_joined.isoformat(timespec="minutes"),
                     "last_in": u.last_login.isoformat(timespec="minutes") if u.last_login else ""}
                    for u in members.everyone()]
            if opts["json"]:
                self.stdout.write(json.dumps(rows))
                return
            for r in rows:
                state = ("removed" if not r["active"] else "has a password" if r["password"]
                         else "waiting to choose a password" if r["claimable"] else "never claimed; reset to open again")
                self.stdout.write("%-16s %-10s %s, last in %s" % (r["name"], r["username"], state, r["last_in"] or "never"))
            return
        if not names:
            raise CommandError("name at least one person")
        for name in names:
            if action == "add":
                try:
                    u = members.add(name)
                except ValueError as e:
                    raise CommandError("%s: %s" % (name, e))
                self.stdout.write("added %s: they sign in with the name %r and choose a password" % (u.first_name, name))
                continue
            u = members.everyone().filter(username=members.username_for(name)).first()
            if u is None:
                raise CommandError("%s: no such person" % name)
            if action == "reset":
                members.reset(u)
                self.stdout.write("reset %s: they choose a new password at their next sign-in (within %d days)" % (u.first_name, members.CLAIM_DAYS))
            else:
                members.remove(u)
                self.stdout.write("removed %s: they can no longer sign in" % (u.first_name or u.username))
