from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gestion", "0007_whatsapp_otp"),
    ]

    operations = [
        migrations.AddField(
            model_name="member",
            name="matricule",
            field=models.CharField(blank=True, max_length=32, null=True, unique=True, verbose_name="Matricule"),
        ),
    ]
