from django.contrib.auth.management import create_permissions
from django.db import migrations

GROUP = "petitgombo_platform_admin"
PERMISSIONS = {
    "accounts": [
        "manage_staff_devices",
        "review_enrolment",
        "send_enrolment_code",
        "view_deviceenrolmentrequest",
    ],
    "verification": [
        "review_verification",
        "view_verification_photo",
        "view_identityverification",
        "view_addressproof",
        "view_homelocation",
    ],
    "listings": [
        "moderate_offer",
        "view_offer",
        "add_offercategory",
        "change_offercategory",
        "delete_offercategory",
        "view_offercategory",
        "add_moderationterm",
        "change_moderationterm",
        "delete_moderationterm",
        "view_moderationterm",
    ],
}


def create_group(apps, schema_editor):
    for label in PERMISSIONS:
        app_config = apps.get_app_config(label)
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    group, _ = Group.objects.get_or_create(name=GROUP)
    for label, codenames in PERMISSIONS.items():
        group.permissions.add(
            *Permission.objects.filter(content_type__app_label=label, codename__in=codenames)
        )


def remove_group(apps, schema_editor):
    apps.get_model("auth", "Group").objects.filter(name=GROUP).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0004_platform_staff_sso"),
        ("verification", "0002_verification_agent_group"),
        ("listings", "0002_seed_catalogue_and_groups"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(create_group, remove_group)]
