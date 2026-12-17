from django.conf import settings
from django.db import migrations


def add_operator(apps, schema_editor):
    """The operator account, with no usable password until one is set on the server."""
    User = apps.get_model("auth", "User")
    user, created = User.objects.get_or_create(username=settings.OPERATOR_USERNAME)
    if created:
        user.password = "!"
    user.is_staff = user.is_superuser = user.is_active = True
    user.save()


class Migration(migrations.Migration):
    dependencies = [("auth", "0012_alter_user_first_name_max_length")]

    operations = [migrations.RunPython(add_operator, migrations.RunPython.noop)]
