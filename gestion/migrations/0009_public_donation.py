from decimal import Decimal
import django.core.validators
import django.db.models.deletion
import gestion.validators
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gestion", "0008_member_matricule"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PublicDonation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("first_name", models.CharField(max_length=120, verbose_name="Prénom")),
                ("last_name", models.CharField(max_length=120, verbose_name="Nom")),
                ("email", models.EmailField(blank=True, max_length=254, verbose_name="Adresse e-mail")),
                ("phone", models.CharField(blank=True, max_length=40, verbose_name="Téléphone WhatsApp")),
                (
                    "amount",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=11,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.01"))],
                        verbose_name="Montant (€)",
                    ),
                ),
                (
                    "status_kind",
                    models.CharField(
                        choices=[("pledge", "Promesse de don (à régler)"), ("sent", "Don déjà effectué")],
                        default="pledge",
                        max_length=12,
                        verbose_name="Situation du versement",
                    ),
                ),
                (
                    "method",
                    models.CharField(
                        choices=[
                            ("transfer", "Virement bancaire"),
                            ("helloasso", "HelloAsso"),
                            ("cheque", "Chèque"),
                            ("cash", "Espèces"),
                            ("other", "Autre"),
                        ],
                        default="transfer",
                        max_length=15,
                        verbose_name="Moyen de règlement",
                    ),
                ),
                ("reference", models.CharField(blank=True, max_length=120, verbose_name="Référence du règlement")),
                ("message", models.TextField(blank=True, max_length=1000, verbose_name="Message ou précision")),
                (
                    "proof",
                    models.FileField(
                        blank=True,
                        upload_to="private/donations/",
                        validators=[gestion.validators.private_file],
                        verbose_name="Justificatif",
                    ),
                ),
                ("consent", models.BooleanField(verbose_name="Information relative aux données acceptée")),
                (
                    "state",
                    models.CharField(
                        choices=[("pending", "En attente"), ("validated", "Validé"), ("refused", "Refusé")],
                        default="pending",
                        max_length=12,
                        verbose_name="État",
                    ),
                ),
                ("created", models.DateTimeField(auto_now_add=True, verbose_name="Créé le")),
                ("reviewed_at", models.DateTimeField(blank=True, null=True, verbose_name="Vérifié le")),
                (
                    "activity",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="public_donations",
                        to="gestion.activity",
                        verbose_name="Action soutenue",
                    ),
                ),
                (
                    "entry",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="public_donation",
                        to="gestion.ledgerentry",
                        verbose_name="Écriture comptable",
                    ),
                ),
                (
                    "reviewed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Vérifié par",
                    ),
                ),
            ],
            options={
                "verbose_name": "don public",
                "verbose_name_plural": "dons publics",
                "ordering": ["-created"],
            },
        ),
    ]
