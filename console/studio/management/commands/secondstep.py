from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from studio.models import SecondStep


class Command(BaseCommand):
    help = ("The second step of the operator's sign-in, from a shell on the box. "
            "`secondstep status` says whether it is on; `secondstep off` removes it "
            "(for a lost phone: sudo dokku run ops python manage.py secondstep off).")

    def add_arguments(self, parser):
        parser.add_argument("what", choices=["status", "off"])

    def handle(self, what, **_):
        user = get_user_model().objects.filter(username=settings.OPERATOR_USERNAME).first()
        row = SecondStep.objects.filter(user=user).first() if user else None
        if what == "off":
            if row:
                row.delete()
            self.stdout.write("off: the sign-in asks for the password only until it is set up again")
            return
        if row and row.confirmed:
            self.stdout.write("on since %s, %d recovery codes left" % (row.created.date(), len(row.recovery)))
        else:
            self.stdout.write("off")
