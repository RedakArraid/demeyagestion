from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies=[("gestion","0004_external_payment_methods"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[
        migrations.CreateModel(name="ContributionReminder",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("member",models.ForeignKey(to="gestion.member",on_delete=django.db.models.deletion.PROTECT,related_name="contribution_reminders")),
            ("sent_on",models.DateField("Date du rappel écrit")),
            ("reference",models.CharField("Référence du rappel effectivement adressé",max_length=250)),
            ("recorded_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=django.db.models.deletion.PROTECT,related_name="recorded_contribution_reminders")),
            ("created",models.DateTimeField(auto_now_add=True)),
        ],options={"ordering":["-sent_on","-pk"],"verbose_name":"rappel écrit de cotisation","verbose_name_plural":"rappels écrits de cotisation","constraints":[models.UniqueConstraint(fields=["member","sent_on"],name="unique_contribution_reminder_day")]}),
        migrations.AddField(model_name="statuschange",name="origin",field=models.CharField(max_length=16,choices=[("legacy","Historique"),("member","Demande du membre"),("staff","Demande écrite enregistrée par un responsable"),("arrears","Signalement pour impayés")],default="legacy")),
        migrations.AddField(model_name="statuschange",name="requested_by",field=models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=django.db.models.deletion.PROTECT,null=True,blank=True,related_name="requested_status_changes")),
        migrations.AddField(model_name="statuschange",name="request_reference",field=models.CharField(max_length=250,blank=True)),
        migrations.AddField(model_name="statuschange",name="reminder",field=models.ForeignKey(to="gestion.contributionreminder",on_delete=django.db.models.deletion.PROTECT,null=True,blank=True,related_name="status_changes")),
        migrations.AddField(model_name="statuschange",name="vote_round",field=models.PositiveIntegerField(default=0)),
        migrations.AddField(model_name="statuschange",name="decided_by",field=models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=django.db.models.deletion.PROTECT,null=True,blank=True,related_name="decided_status_changes")),
        migrations.AddField(model_name="statuschange",name="decided_at",field=models.DateTimeField(null=True,blank=True)),
        migrations.AddField(model_name="statuschange",name="decision_note",field=models.TextField(blank=True,max_length=2000)),
        migrations.AddField(model_name="mandate",name="terminated_on",field=models.DateField("Fin anticipée effective",null=True,blank=True,editable=False)),
        migrations.CreateModel(name="StatusVote",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("change",models.ForeignKey(to="gestion.statuschange",on_delete=django.db.models.deletion.PROTECT,related_name="votes")),
            ("voter",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=django.db.models.deletion.PROTECT,related_name="status_votes")),
            ("role_snapshot",models.CharField(max_length=100)),
            ("round",models.PositiveIntegerField()),
            ("choice",models.CharField(max_length=12,choices=[("pending","En attente"),("yes","Pour"),("no","Contre"),("abstain","Abstention"),("absent","Absent (PV)")],default="pending")),
            ("voted_at",models.DateTimeField(null=True,blank=True)),
            ("absence_reference",models.CharField(max_length=250,blank=True)),
        ],options={"constraints":[models.UniqueConstraint(fields=["change","round","voter"],name="unique_status_vote_round")],"ordering":["round","voter_id"],"verbose_name":"vote de bascule","verbose_name_plural":"votes de bascule"}),
    ]
