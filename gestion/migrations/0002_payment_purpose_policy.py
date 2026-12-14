from django.db import migrations,models
class Migration(migrations.Migration):
    dependencies=[("gestion","0001_initial")]
    operations=[
        migrations.AddField(model_name="payment",name="purpose",field=models.CharField(max_length=12,choices=[("dues","Cotisation / adhésion"),("donation","Don")],default="dues")),
        migrations.AddField(model_name="policy",name="allocation_base",field=models.CharField(max_length=12,choices=[("dues","Cotisations uniquement"),("income","Recettes hors prêts et solde initial")],default="dues")),
    ]
