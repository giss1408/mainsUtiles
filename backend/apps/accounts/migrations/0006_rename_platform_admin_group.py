from django.db import migrations

OLD = "petitgombo_platform_admin"
NEW = "gombos_platform_admin"


def _rename(apps, old, new):
    Group = apps.get_model("auth", "Group")
    # A fresh database only ever has the old name (created by 0005); a database
    # that somehow has both keeps the new one and drops the stale duplicate.
    if Group.objects.filter(name=new).exists():
        Group.objects.filter(name=old).delete()
    else:
        Group.objects.filter(name=old).update(name=new)


def forwards(apps, schema_editor):
    _rename(apps, OLD, NEW)


def backwards(apps, schema_editor):
    _rename(apps, NEW, OLD)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0005_platform_admin_permissions"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
