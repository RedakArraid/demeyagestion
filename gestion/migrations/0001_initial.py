# Initial schema. Keep historical migration definitions independent of live models.
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
import django.db.models.deletion
from gestion.validators import private_file

ZERO = Decimal("0.00")
POS = [MinValueValidator(Decimal("0.01"))]
NONNEG = [MinValueValidator(ZERO)]
MEMBER_TYPES = [("active","Actif"),("volunteer","Bénévole"),("associate","Associé"),("honor","Honneur"),("benefactor","Bienfaiteur")]
CATEGORIES = [("dues","Adhésions et cotisations"),("donation","Don"),("grant","Subvention"),("loan_in","Remboursement de prêt"),("other_in","Autre recette"),("opening","Solde initial positif"),("activity","Activité"),("aid","Aide"),("bank_fee","Frais bancaires"),("operations","Fonctionnement"),("loan_out","Prêt accordé"),("other_out","Autre sortie"),("reversal","Contrepassation")]

class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="Member",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("user", models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="member")),
                ("number", models.UUIDField(default=uuid.uuid4, unique=True, editable=False)),
                ("first_name", models.CharField("Prénom", max_length=100)),
                ("last_name", models.CharField("Nom", max_length=100)),
                ("kind", models.CharField("Type", max_length=16, choices=MEMBER_TYPES, default="active")),
                ("initial_kind", models.CharField("Type initial", max_length=16, choices=MEMBER_TYPES, default="active")),
                ("joined", models.DateField("Date d'adhésion", default=timezone.localdate)),
                ("status_since", models.DateField("Statut depuis", default=timezone.localdate)),
                ("active", models.BooleanField("Adhésion en cours", default=True)),
                ("left_on", models.DateField("Fin d'adhésion", null=True, blank=True)),
                ("phone", models.CharField("Téléphone", max_length=30, blank=True)),
                ("related_member", models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)),
                ("photo", models.ImageField(upload_to="private/portraits/", blank=True, validators=[private_file])),
            ],
            options={"ordering": ["last_name", "first_name"], "verbose_name": "adhérent"},
        ),
        migrations.CreateModel(
            name="Admission",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("first_name", models.CharField("Prénom", max_length=100)),
                ("last_name", models.CharField("Nom", max_length=100)),
                ("phone", models.CharField("Téléphone", max_length=30, blank=True)),
                ("kind", models.CharField(max_length=16, choices=[("active", "Actif"), ("volunteer", "Bénévole")])),
                ("message", models.TextField("Motivation", blank=True, max_length=2000)),
                ("consent", models.BooleanField("Information relative aux données acceptée")),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("decision", models.CharField(max_length=20, choices=[("pending","En attente"),("approved","Acceptée"),("refused","Refusée")], default="pending")),
                ("decision_reference", models.CharField(max_length=250, blank=True)),
                ("member", models.OneToOneField("gestion.member", on_delete=models.PROTECT, null=True, blank=True)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="Policy",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("year", models.PositiveIntegerField(unique=True, validators=[MinValueValidator(2025), MaxValueValidator(2100)])),
                ("monthly", models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("20.00"), validators=POS)),
                ("admission_fee", models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("15.00"), validators=NONNEG)),
                ("activity_share", models.PositiveSmallIntegerField(default=70, validators=[MaxValueValidator(100)])),
                ("annual_aid_cap", models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("250.00"), validators=NONNEG)),
                ("reserve_floor", models.DecimalField(max_digits=9, decimal_places=2, default=ZERO, validators=NONNEG)),
                ("decision_reference", models.CharField(max_length=250, blank=True)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="StatusChange",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("member", models.ForeignKey("gestion.member", on_delete=models.PROTECT, related_name="changes")),
                ("previous", models.CharField(max_length=16, choices=MEMBER_TYPES)),
                ("target", models.CharField(max_length=16, choices=MEMBER_TYPES)),
                ("requested", models.DateTimeField(auto_now_add=True)),
                ("effective", models.DateField(null=True, blank=True)),
                ("decision", models.CharField(max_length=16, choices=[("pending","En attente"),("approved","Validé"),("refused","Refusé")], default="pending")),
                ("decision_reference", models.CharField(max_length=250, blank=True)),
                ("reason", models.TextField(blank=True, max_length=2000)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="Due",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("member", models.ForeignKey("gestion.member", on_delete=models.PROTECT, related_name="dues")),
                ("period", models.DateField("Mois de cotisation (1er jour)")),
                ("kind", models.CharField(max_length=12, choices=[("monthly","Cotisation"),("admission","Adhésion")], default="monthly")),
                ("amount", models.DecimalField(max_digits=9, decimal_places=2, validators=POS)),
            ],
            options={"ordering": ["period", "kind"], "constraints": [models.UniqueConstraint(fields=["member","period","kind"], name="unique_due_period")]},
        ),
        migrations.CreateModel(
            name="Activity",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField("Titre", max_length=180)),
                ("category", models.CharField(max_length=20, choices=[("solidarity","Solidarité"),("sport","Sport"),("social","Cohésion"),("education","Éducation"),("other","Autre")])),
                ("location", models.CharField(max_length=200, blank=True)),
                ("responsible", models.ForeignKey("gestion.member", on_delete=models.PROTECT, null=True, blank=True)),
                ("budget", models.DecimalField(max_digits=11, decimal_places=2, default=ZERO, validators=NONNEG)),
                ("beneficiaries", models.PositiveIntegerField(default=0)),
                ("published", models.BooleanField(default=False)),
                ("completed", models.BooleanField(default=False)),
                ("donation_url", models.URLField(blank=True)),
            ],
            options={"ordering": ["-date"], "verbose_name_plural": "activités"},
        ),
        migrations.CreateModel(
            name="ActivityPhoto",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("activity", models.ForeignKey("gestion.activity", on_delete=models.PROTECT, related_name="photos")),
                ("image", models.ImageField(upload_to="private/activities/", validators=[private_file])),
                ("caption", models.CharField(max_length=200, blank=True)),
                ("consent_confirmed", models.BooleanField("Autorisation de publication vérifiée", default=False)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="Attendance",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("activity", models.ForeignKey("gestion.activity", on_delete=models.PROTECT, related_name="attendance")),
                ("member", models.ForeignKey("gestion.member", on_delete=models.PROTECT)),
                ("present", models.BooleanField(default=False)),
            ],
            options={"constraints": [models.UniqueConstraint(fields=["activity","member"], name="unique_activity_attendance")]},
        ),
        migrations.CreateModel(
            name="Payment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("member", models.ForeignKey("gestion.member", on_delete=models.PROTECT, related_name="payments")),
                ("amount", models.DecimalField(max_digits=11, decimal_places=2, validators=POS)),
                ("date", models.DateField(default=timezone.localdate)),
                ("method", models.CharField(max_length=15, choices=[("transfer","Virement"),("cash","Espèces"),("card","Carte"),("other","Autre")])),
                ("reference", models.CharField(max_length=120, blank=True)),
                ("note", models.TextField(blank=True, max_length=1000)),
                ("proof", models.FileField(upload_to="private/payments/", blank=True, validators=[private_file])),
                ("state", models.CharField(max_length=12, choices=[("pending","En attente"),("validated","Validé"),("refused","Refusé")], default="pending")),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("reviewed_by", models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)),
                ("reviewed_at", models.DateTimeField(null=True, blank=True)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="Allocation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("payment", models.ForeignKey("gestion.payment", on_delete=models.PROTECT, related_name="allocations")),
                ("due", models.ForeignKey("gestion.due", on_delete=models.PROTECT, related_name="allocations")),
                ("amount", models.DecimalField(max_digits=11, decimal_places=2, validators=POS)),
            ],
            options={"constraints": [models.UniqueConstraint(fields=["payment","due"], name="unique_payment_allocation")]},
        ),
        migrations.CreateModel(
            name="Aid",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("member", models.ForeignKey("gestion.member", on_delete=models.PROTECT, related_name="aids")),
                ("kind", models.CharField(max_length=16, choices=[("marriage","Mariage"),("birth","Naissance"),("death","Décès"),("hardship","Maladie ou précarité"),("emergency","Urgence")])),
                ("date", models.DateField(default=timezone.localdate)),
                ("amount_requested", models.DecimalField(max_digits=9, decimal_places=2, validators=POS)),
                ("note", models.TextField(blank=True, max_length=2000)),
                ("proof", models.FileField(upload_to="private/aids/", blank=True, validators=[private_file])),
                ("state", models.CharField(max_length=12, choices=[("pending","En attente"),("approved","Approuvée"),("refused","Refusée"),("paid","Versée")], default="pending")),
                ("approved_amount", models.DecimalField(max_digits=9, decimal_places=2, default=ZERO, validators=NONNEG)),
                ("decision_reference", models.CharField(max_length=250, blank=True)),
                ("exceptional", models.BooleanField("Dérogation votée", default=False)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="Loan",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("member", models.ForeignKey("gestion.member", on_delete=models.PROTECT, related_name="loans")),
                ("requested", models.DecimalField(max_digits=11, decimal_places=2, validators=POS)),
                ("reason", models.TextField(max_length=2000)),
                ("date", models.DateField(default=timezone.localdate)),
                ("state", models.CharField(max_length=12, choices=[("pending","En attente"),("approved","Approuvé"),("refused","Refusé"),("paid","Décaissé"),("closed","Soldé")], default="pending")),
                ("approved_amount", models.DecimalField(max_digits=11, decimal_places=2, default=ZERO, validators=NONNEG)),
                ("decision_reference", models.CharField(max_length=250, blank=True)),
                ("agreement", models.FileField(upload_to="private/loans/", blank=True, validators=[private_file])),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="LoanInstallment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("loan", models.ForeignKey("gestion.loan", on_delete=models.PROTECT, related_name="installments")),
                ("amount", models.DecimalField(max_digits=11, decimal_places=2, validators=POS)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="LedgerEntry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("direction", models.CharField(max_length=3, choices=[("in","Entrée"),("out","Sortie")])),
                ("category", models.CharField(max_length=20, choices=CATEGORIES)),
                ("amount", models.DecimalField(max_digits=11, decimal_places=2, validators=POS)),
                ("label", models.CharField(max_length=250)),
                ("member", models.ForeignKey("gestion.member", on_delete=models.PROTECT, null=True, blank=True)),
                ("activity", models.ForeignKey("gestion.activity", on_delete=models.PROTECT, null=True, blank=True, related_name="entries")),
                ("payment", models.OneToOneField("gestion.payment", on_delete=models.PROTECT, null=True, blank=True, related_name="entry")),
                ("aid", models.OneToOneField("gestion.aid", on_delete=models.PROTECT, null=True, blank=True)),
                ("loan", models.ForeignKey("gestion.loan", on_delete=models.PROTECT, null=True, blank=True, related_name="entries")),
                ("reverses", models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversal")),
                ("proof", models.FileField(upload_to="private/ledger/", blank=True, validators=[private_file])),
                ("recorded_by", models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)),
                ("created", models.DateTimeField(auto_now_add=True)),
            ],
            options={"ordering": ["-date", "-pk"], "verbose_name": "écriture financière"},
        ),
        migrations.CreateModel(
            name="BankLine",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("label", models.CharField(max_length=250)),
                ("amount", models.DecimalField("Montant signé", max_digits=11, decimal_places=2)),
                ("reference", models.CharField(max_length=150, unique=True)),
                ("entry", models.OneToOneField("gestion.ledgerentry", on_delete=models.PROTECT, null=True, blank=True)),
                ("reconciled_at", models.DateTimeField(null=True, blank=True)),
                ("reconciled_by", models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="Meeting",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=180)),
                ("kind", models.CharField(max_length=12, choices=[("monthly","Mensuelle"),("ordinary","AG ordinaire"),("extra","AG extraordinaire"),("board","Bureau")])),
                ("location", models.CharField(max_length=200, blank=True)),
                ("minutes", models.TextField(blank=True)),
                ("invitation_date", models.DateField(null=True, blank=True)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="MeetingAttendance",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("meeting", models.ForeignKey("gestion.meeting", on_delete=models.PROTECT)),
                ("member", models.ForeignKey("gestion.member", on_delete=models.PROTECT)),
                ("present", models.BooleanField(default=False)),
                ("proxy_to", models.ForeignKey("gestion.member", on_delete=models.PROTECT, null=True, blank=True, related_name="proxies")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=["meeting","member"], name="unique_meeting_attendance")]},
        ),
        migrations.CreateModel(
            name="Resolution",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("meeting", models.ForeignKey("gestion.meeting", on_delete=models.PROTECT, related_name="resolutions")),
                ("title", models.CharField(max_length=180)),
                ("for_votes", models.PositiveIntegerField(default=0)),
                ("against_votes", models.PositiveIntegerField(default=0)),
                ("abstentions", models.PositiveIntegerField(default=0)),
                ("outcome", models.CharField(max_length=12, choices=[("pending","À voter"),("approved","Adoptée"),("refused","Rejetée")], default="pending")),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="Mandate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("member", models.ForeignKey("gestion.member", on_delete=models.PROTECT)),
                ("role", models.CharField(max_length=20, choices=[("president","Président"),("vice_president","Vice-président"),("secretary","Secrétaire"),("treasurer","Trésorier"),("community","Community Manager")])),
                ("reference", models.CharField(max_length=250)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="Audit",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("actor", models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)),
                ("action", models.CharField(max_length=80)),
                ("object_type", models.CharField(max_length=80)),
                ("object_id", models.CharField(max_length=80)),
                ("details", models.JSONField(default=dict, blank=True)),
                ("created", models.DateTimeField(auto_now_add=True)),
            ],
            options={"ordering": ["-created"]},
        ),
        migrations.CreateModel(
            name="Notification",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("member", models.ForeignKey("gestion.member", on_delete=models.PROTECT, related_name="notifications")),
                ("message", models.CharField(max_length=300)),
                ("key", models.CharField(max_length=160, unique=True)),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("read", models.BooleanField(default=False)),
            ],
            options={},
        ),
        migrations.CreateModel(
            name="FiscalClose",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("year", models.PositiveIntegerField(unique=True)),
                ("date", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)),
                ("reference", models.CharField(max_length=250)),
            ],
            options={},
        ),
    ]
