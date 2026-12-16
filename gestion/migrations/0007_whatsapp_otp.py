import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gestion", "0006_french_verbose_names"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="WhatsAppOTP",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("phone", models.CharField(max_length=20, verbose_name="Téléphone normalisé")),
                (
                    "purpose",
                    models.CharField(
                        choices=[("first_login", "Première connexion"), ("password_reset", "Mot de passe oublié")],
                        default="first_login",
                        max_length=20,
                        verbose_name="Objet",
                    ),
                ),
                ("code_hash", models.CharField(max_length=128)),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField()),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("used_at", models.DateTimeField(blank=True, null=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="whatsapp_otps",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "code OTP WhatsApp",
                "verbose_name_plural": "codes OTP WhatsApp",
                "ordering": ["-created"],
            },
        ),
    ]
