from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("gestion", "0011_admission_french_labels"),
    ]

    operations = [
        migrations.AlterField(
            model_name="statuschange",
            name="origin",
            field=models.CharField(
                choices=[
                    ("legacy", "Historique"),
                    ("member", "Demande du membre"),
                    ("staff", "Demande écrite enregistrée par un responsable"),
                    ("arrears", "Signalement pour impayés"),
                    ("auto_arrears", "Bascule automatique (15 du 4e mois impayé)"),
                ],
                default="legacy",
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="payment",
            name="purpose",
            field=models.CharField(
                choices=[
                    ("dues", "Cotisation / adhésion"),
                    ("loan", "Remboursement de dette / prêt"),
                    ("donation", "Don"),
                ],
                default="dues",
                max_length=12,
                verbose_name="Côté / motif",
            ),
        ),
        migrations.AddField(
            model_name="payment",
            name="loan",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="declared_payments",
                to="gestion.loan",
                verbose_name="Dette / prêt concerné",
            ),
        ),
        migrations.AddField(
            model_name="payment",
            name="target_dues",
            field=models.ManyToManyField(
                blank=True,
                related_name="targeted_payments",
                to="gestion.due",
                verbose_name="Échéances choisies",
            ),
        ),
    ]
