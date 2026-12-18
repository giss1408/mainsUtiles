from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_staff_device_proxy"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="auth_user_id",
            field=models.UUIDField(blank=True, null=True, unique=True),
        ),
        migrations.AlterModelOptions(
            name="device",
            options={
                "permissions": [
                    ("manage_staff_devices", "Peut activer ou révoquer les appareils du personnel"),
                ],
            },
        ),
    ]
