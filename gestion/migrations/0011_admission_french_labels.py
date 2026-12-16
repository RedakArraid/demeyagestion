import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gestion", "0010_backfill_member_matricules"),
    ]

    operations = [
        migrations.AlterField(
            model_name="admission",
            name="created",
            field=models.DateTimeField(auto_now_add=True, verbose_name="Créée le"),
        ),
        migrations.AlterField(
            model_name="admission",
            name="decision",
            field=models.CharField(
                choices=[("pending", "En attente"), ("approved", "Acceptée"), ("refused", "Refusée")],
                default="pending",
                max_length=20,
                verbose_name="Décision",
            ),
        ),
        migrations.AlterField(
            model_name="admission",
            name="decision_reference",
            field=models.CharField(blank=True, max_length=250, verbose_name="Référence de décision"),
        ),
        migrations.AlterField(
            model_name="admission",
            name="email",
            field=models.EmailField(max_length=254, verbose_name="Adresse e-mail"),
        ),
        migrations.AlterField(
            model_name="admission",
            name="kind",
            field=models.CharField(
                choices=[("active", "Actif"), ("volunteer", "Bénévole")],
                max_length=16,
                verbose_name="Type d'adhésion",
            ),
        ),
        migrations.AlterField(
            model_name="admission",
            name="member",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="gestion.member",
                verbose_name="Adhérent",
            ),
        ),
    ]
