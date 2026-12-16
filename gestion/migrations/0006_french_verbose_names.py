from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("gestion", "0005_status_workflow"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="activity",
            options={"ordering": ["-date"], "verbose_name": "activité", "verbose_name_plural": "activités"},
        ),
        migrations.AlterModelOptions(
            name="activityphoto",
            options={"verbose_name": "photo d'activité", "verbose_name_plural": "photos d'activité"},
        ),
        migrations.AlterModelOptions(
            name="admission",
            options={"verbose_name": "candidature", "verbose_name_plural": "candidatures"},
        ),
        migrations.AlterModelOptions(
            name="aid",
            options={"verbose_name": "demande d'aide", "verbose_name_plural": "demandes d'aide"},
        ),
        migrations.AlterModelOptions(
            name="allocation",
            options={"verbose_name": "affectation de paiement", "verbose_name_plural": "affectations de paiement"},
        ),
        migrations.AlterModelOptions(
            name="attendance",
            options={"verbose_name": "présence à une activité", "verbose_name_plural": "présences aux activités"},
        ),
        migrations.AlterModelOptions(
            name="audit",
            options={"ordering": ["-created"], "verbose_name": "journal d'audit", "verbose_name_plural": "journal d'audit"},
        ),
        migrations.AlterModelOptions(
            name="bankline",
            options={"verbose_name": "ligne bancaire", "verbose_name_plural": "lignes bancaires"},
        ),
        migrations.AlterModelOptions(
            name="due",
            options={"ordering": ["period", "kind"], "verbose_name": "échéance", "verbose_name_plural": "échéances"},
        ),
        migrations.AlterModelOptions(
            name="fiscalclose",
            options={"verbose_name": "clôture d'exercice", "verbose_name_plural": "clôtures d'exercice"},
        ),
        migrations.AlterModelOptions(
            name="ledgerentry",
            options={"ordering": ["-date", "-pk"], "verbose_name": "écriture financière", "verbose_name_plural": "écritures financières"},
        ),
        migrations.AlterModelOptions(
            name="loan",
            options={"verbose_name": "prêt", "verbose_name_plural": "prêts"},
        ),
        migrations.AlterModelOptions(
            name="loaninstallment",
            options={"verbose_name": "échéance de prêt", "verbose_name_plural": "échéances de prêt"},
        ),
        migrations.AlterModelOptions(
            name="mandate",
            options={"verbose_name": "mandat du bureau", "verbose_name_plural": "mandats du bureau"},
        ),
        migrations.AlterModelOptions(
            name="meeting",
            options={"verbose_name": "réunion", "verbose_name_plural": "réunions"},
        ),
        migrations.AlterModelOptions(
            name="meetingattendance",
            options={"verbose_name": "présence en réunion", "verbose_name_plural": "présences en réunion"},
        ),
        migrations.AlterModelOptions(
            name="member",
            options={"ordering": ["last_name", "first_name"], "verbose_name": "adhérent", "verbose_name_plural": "adhérents"},
        ),
        migrations.AlterModelOptions(
            name="notification",
            options={"verbose_name": "notification", "verbose_name_plural": "notifications"},
        ),
        migrations.AlterModelOptions(
            name="payment",
            options={"verbose_name": "paiement", "verbose_name_plural": "paiements"},
        ),
        migrations.AlterModelOptions(
            name="policy",
            options={"verbose_name": "politique annuelle", "verbose_name_plural": "politiques annuelles"},
        ),
        migrations.AlterModelOptions(
            name="resolution",
            options={"verbose_name": "résolution", "verbose_name_plural": "résolutions"},
        ),
        migrations.AlterModelOptions(
            name="statuschange",
            options={"verbose_name": "changement de statut", "verbose_name_plural": "changements de statut"},
        ),
    ]
