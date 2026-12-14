from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies=[("gestion","0003_campagnes_evenements_budget")]
    operations=[
        migrations.AlterField(model_name="payment",name="method",field=models.CharField(max_length=15,choices=[("transfer","Virement"),("cash","Espèces"),("cheque","Chèque"),("card","Carte bancaire (hors application)"),("helloasso","HelloAsso"),("other","Autre")])),
    ]
