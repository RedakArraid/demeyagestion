from decimal import Decimal
import django.core.validators
import django.db.models.deletion
import django.utils.timezone
import gestion.validators
from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies=[("gestion","0002_payment_purpose_policy")]
    operations=[
        migrations.AddField(model_name="activity",name="fundraising_goal",field=models.DecimalField(max_digits=11,decimal_places=2,default=Decimal("0.00"),validators=[django.core.validators.MinValueValidator(Decimal("0.00"))])),
        migrations.AddField(model_name="activity",name="fundraising_text",field=models.TextField(blank=True,max_length=2000)),
        migrations.AddField(model_name="payment",name="activity",field=models.ForeignKey(to="gestion.activity",on_delete=django.db.models.deletion.PROTECT,null=True,blank=True,related_name="declared_donations")),
        migrations.CreateModel(name="FamilyEvent",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("member",models.ForeignKey(to="gestion.member",on_delete=django.db.models.deletion.PROTECT,related_name="family_events")),
            ("kind",models.CharField(max_length=16,choices=[("marriage","Mariage"),("birth","Naissance"),("death","Décès"),("other","Autre événement")])),
            ("date",models.DateField(default=django.utils.timezone.localdate)),
            ("note",models.TextField(blank=True,max_length=1000)),
            ("state",models.CharField(max_length=12,choices=[("received","Reçu"),("handled","Traité")],default="received")),
            ("created",models.DateTimeField(auto_now_add=True)),
        ],options={"ordering":["-created"],"verbose_name":"événement familial","verbose_name_plural":"événements familiaux"}),
        migrations.CreateModel(name="PublicDocument",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("title",models.CharField(max_length=180)),
            ("description",models.TextField(blank=True,max_length=1000)),
            ("file",models.FileField(upload_to="private/public_documents/",validators=[gestion.validators.private_file])),
            ("published",models.BooleanField(default=False)),
            ("reviewed_for_publication",models.BooleanField("Document vérifié et publiable sans données privées",default=False)),
            ("updated",models.DateTimeField(auto_now=True)),
        ],options={"ordering":["title"],"verbose_name":"document public","verbose_name_plural":"documents publics"}),
        migrations.CreateModel(name="BudgetLine",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("year",models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(2025),django.core.validators.MaxValueValidator(2100)])),
            ("category",models.CharField(max_length=20,choices=[("dues","Adhésions et cotisations"),("donation","Don"),("grant","Subvention"),("loan_in","Remboursement de prêt"),("other_in","Autre recette"),("opening","Solde initial positif"),("activity","Activité"),("aid","Aide"),("bank_fee","Frais bancaires"),("operations","Fonctionnement"),("loan_out","Prêt accordé"),("other_out","Autre sortie"),("reversal","Contrepassation")])),
            ("direction",models.CharField(max_length=3,choices=[("in","Entrée"),("out","Sortie")])),
            ("amount",models.DecimalField(max_digits=11,decimal_places=2,validators=[django.core.validators.MinValueValidator(Decimal("0.00"))])),
            ("decision_reference",models.CharField(max_length=250)),
            ("note",models.TextField(blank=True,max_length=1000)),
        ],options={"ordering":["year","direction","category"],"verbose_name":"ligne budgétaire","verbose_name_plural":"budget prévisionnel","constraints":[models.UniqueConstraint(fields=["year","category","direction"],name="unique_budget_line")]}),
    ]
