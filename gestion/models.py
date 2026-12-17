import re
import unicodedata
import uuid
from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import IntegrityError, models, transaction
from django.utils import timezone
from .validators import private_file

ZERO = Decimal("0.00")
POS = [MinValueValidator(Decimal("0.01"))]
NONNEG = [MinValueValidator(ZERO)]
MATRICULE_RE = re.compile(r"^\d{4}[A-Z]{2}(\d{3,})$")


def _name_initial(value):
    """Retourne la première lettre ASCII majuscule (sans accent) d'un prénom ou nom."""
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    for ch in normalized:
        if unicodedata.combining(ch):
            continue
        up = ch.upper()
        if "A" <= up <= "Z":
            return up
    return "X"


def next_matricule(first_name, last_name, joined=None):
    """Génère le prochain matricule selon la règle {YYYY}{InitialePrénom}{InitialeNom}{NNN}."""
    year = (joined or timezone.localdate()).year
    initials = f"{_name_initial(first_name)}{_name_initial(last_name)}"
    existing = set(
        Member.objects.exclude(matricule__isnull=True).exclude(matricule="").values_list("matricule", flat=True)
    )
    max_seq = 0
    for code in existing:
        match = MATRICULE_RE.match(str(code).strip().upper())
        if match:
            max_seq = max(max_seq, int(match.group(1)))
    seq = max_seq + 1
    candidate = f"{year}{initials}{seq:03d}"
    while candidate in existing or Member.objects.filter(matricule=candidate).exists():
        seq += 1
        candidate = f"{year}{initials}{seq:03d}"
    return candidate

class MemberType(models.TextChoices):
    ACTIVE = "active", "Actif"
    VOLUNTEER = "volunteer", "Bénévole"
    ASSOCIATE = "associate", "Associé"
    HONOR = "honor", "Honneur"
    BENEFACTOR = "benefactor", "Bienfaiteur"

class Member(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="member")
    number = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    matricule = models.CharField("Matricule", max_length=32, blank=True, null=True, unique=True)
    first_name = models.CharField("Prénom", max_length=100)
    last_name = models.CharField("Nom", max_length=100)
    kind = models.CharField("Type", max_length=16, choices=MemberType.choices, default=MemberType.ACTIVE)
    initial_kind = models.CharField("Type initial", max_length=16, choices=MemberType.choices, default=MemberType.ACTIVE)
    joined = models.DateField("Date d'adhésion", default=timezone.localdate)
    status_since = models.DateField("Statut depuis", default=timezone.localdate)
    active = models.BooleanField("Adhésion en cours", default=True)
    left_on = models.DateField("Fin d'adhésion", null=True, blank=True)
    phone = models.CharField("Téléphone", max_length=30, blank=True)
    related_member = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)
    photo = models.ImageField(upload_to="private/portraits/", blank=True, validators=[private_file])
    class Meta:
        ordering = ["last_name", "first_name"]
        verbose_name = "adhérent"
        verbose_name_plural = "adhérents"
    @property
    def code(self):
        return self.matricule or ("DEM-" + self.number.hex.upper())
    def __str__(self):
        return f"{self.first_name} {self.last_name}"
    def clean(self):
        if self.matricule is not None:
            self.matricule = self.matricule.strip() or None
        if self.status_since and self.joined and self.status_since < self.joined:
            raise ValidationError("La date de statut précède l'adhésion.")
        if self.left_on and self.joined and self.left_on < self.joined:
            raise ValidationError("La fin précède l'adhésion.")
        if self.active and self.left_on:
            raise ValidationError("Une adhésion terminée ne peut pas être active.")
        if not self.active and not self.left_on:
            raise ValidationError("Indiquez la date de fin de l’adhésion.")
        if self.kind == MemberType.ASSOCIATE and not self.related_member_id:
            raise ValidationError("Un membre associé doit être rattaché à un membre.")
    def save(self, *args, **kwargs):
        if self.matricule is not None:
            self.matricule = self.matricule.strip() or None
        update_fields = kwargs.get("update_fields")
        if not self.matricule and (update_fields is None or "matricule" in update_fields):
            for attempt in range(5):
                self.matricule = next_matricule(self.first_name, self.last_name, self.joined)
                try:
                    with transaction.atomic():
                        return super().save(*args, **kwargs)
                except IntegrityError:
                    self.matricule = None
                    if attempt == 4:
                        raise
        return super().save(*args, **kwargs)

class Admission(models.Model):
    first_name = models.CharField("Prénom", max_length=100)
    last_name = models.CharField("Nom", max_length=100)
    email = models.EmailField("Adresse e-mail")
    phone = models.CharField("Téléphone", max_length=30, blank=True)
    kind = models.CharField("Type d'adhésion", max_length=16, choices=[("active", "Actif"), ("volunteer", "Bénévole")])
    message = models.TextField("Motivation", blank=True, max_length=2000)
    consent = models.BooleanField("Information relative aux données acceptée")
    created = models.DateTimeField("Créée le", auto_now_add=True)
    decision = models.CharField("Décision", max_length=20, choices=[("pending","En attente"),("approved","Acceptée"),("refused","Refusée")], default="pending")
    decision_reference = models.CharField("Référence de décision", max_length=250, blank=True)
    member = models.OneToOneField(Member, verbose_name="Adhérent", on_delete=models.PROTECT, null=True, blank=True)
    class Meta:
        verbose_name = "candidature"
        verbose_name_plural = "candidatures"
    def __str__(self):
        return f"{self.first_name} {self.last_name}"

class Policy(models.Model):
    year = models.PositiveIntegerField(unique=True, validators=[MinValueValidator(2025), MaxValueValidator(2100)])
    monthly = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("20.00"), validators=POS)
    admission_fee = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("15.00"), validators=NONNEG)
    allocation_base = models.CharField(max_length=12, choices=[("dues","Cotisations uniquement"),("income","Recettes hors prêts et solde initial")], default="dues")
    activity_share = models.PositiveSmallIntegerField(default=70, validators=[MaxValueValidator(100)])
    annual_aid_cap = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("250.00"), validators=NONNEG)
    reserve_floor = models.DecimalField(max_digits=9, decimal_places=2, default=ZERO, validators=NONNEG)
    decision_reference = models.CharField(max_length=250, blank=True)
    class Meta:
        verbose_name = "politique annuelle"
        verbose_name_plural = "politiques annuelles"
    def __str__(self):
        return str(self.year)

class ContributionReminder(models.Model):
    member = models.ForeignKey(Member,on_delete=models.PROTECT,related_name="contribution_reminders")
    sent_on = models.DateField("Date du rappel écrit")
    reference = models.CharField("Référence du rappel effectivement adressé",max_length=250)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="recorded_contribution_reminders")
    created = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=["-sent_on","-pk"]
        constraints=[models.UniqueConstraint(fields=["member","sent_on"],name="unique_contribution_reminder_day")]
        verbose_name="rappel écrit de cotisation"
        verbose_name_plural="rappels écrits de cotisation"
    def __str__(self):
        return f"{self.member} – {self.sent_on:%d/%m/%Y}"

class StatusChange(models.Model):
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="changes")
    previous = models.CharField(max_length=16, choices=MemberType.choices)
    target = models.CharField(max_length=16, choices=MemberType.choices)
    requested = models.DateTimeField(auto_now_add=True)
    effective = models.DateField(null=True, blank=True)
    decision = models.CharField(max_length=16, choices=[("pending","En attente"),("approved","Validé"),("refused","Refusé")], default="pending")
    decision_reference = models.CharField(max_length=250, blank=True)
    reason = models.TextField(blank=True, max_length=2000)
    origin = models.CharField(max_length=16,choices=[("legacy","Historique"),("member","Demande du membre"),("staff","Demande écrite enregistrée par un responsable"),("arrears","Signalement pour impayés"),("auto_arrears","Bascule automatique (15 du 4e mois impayé)")],default="legacy")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="requested_status_changes")
    request_reference = models.CharField(max_length=250,blank=True)
    reminder = models.ForeignKey(ContributionReminder,on_delete=models.PROTECT,null=True,blank=True,related_name="status_changes")
    vote_round = models.PositiveIntegerField(default=0)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="decided_status_changes")
    decided_at = models.DateTimeField(null=True,blank=True)
    decision_note = models.TextField(blank=True,max_length=2000)
    class Meta:
        verbose_name = "changement de statut"
        verbose_name_plural = "changements de statut"
    def __str__(self):
        return f"{self.member} : {self.get_target_display()}"

class StatusVote(models.Model):
    change = models.ForeignKey(StatusChange,on_delete=models.PROTECT,related_name="votes")
    voter = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="status_votes")
    role_snapshot = models.CharField(max_length=100)
    round = models.PositiveIntegerField()
    choice = models.CharField(max_length=12,choices=[("pending","En attente"),("yes","Pour"),("no","Contre"),("abstain","Abstention"),("absent","Absent (PV)")],default="pending")
    voted_at = models.DateTimeField(null=True,blank=True)
    absence_reference = models.CharField(max_length=250,blank=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["change","round","voter"],name="unique_status_vote_round")]
        ordering=["round","voter_id"]
        verbose_name="vote de bascule"
        verbose_name_plural="votes de bascule"

class Due(models.Model):
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="dues")
    period = models.DateField("Mois de cotisation (1er jour)")
    kind = models.CharField(max_length=12, choices=[("monthly","Cotisation"),("admission","Adhésion")], default="monthly")
    amount = models.DecimalField(max_digits=9, decimal_places=2, validators=POS)
    deadline = models.DateField()
    class Meta:
        ordering = ["period", "kind"]
        constraints = [models.UniqueConstraint(fields=["member","period","kind"], name="unique_due_period")]
        verbose_name = "échéance"
        verbose_name_plural = "échéances"
    @property
    def paid(self):
        return self.allocations.aggregate(total=models.Sum("amount"))["total"] or ZERO
    @property
    def outstanding(self):
        return max(ZERO, self.amount - self.paid)
    def clean(self):
        if self.period.day != 1:
            raise ValidationError("Le mois doit être représenté par son premier jour.")
    def __str__(self):
        return f"{self.member} – {self.get_kind_display()} {self.period:%m/%Y}"

class Activity(models.Model):
    title = models.CharField("Titre", max_length=180)
    description = models.TextField()
    category = models.CharField(max_length=20, choices=[("solidarity","Solidarité"),("sport","Sport"),("social","Cohésion"),("education","Éducation"),("other","Autre")])
    date = models.DateField()
    location = models.CharField(max_length=200, blank=True)
    responsible = models.ForeignKey(Member, on_delete=models.PROTECT, null=True, blank=True)
    budget = models.DecimalField(max_digits=11, decimal_places=2, default=ZERO, validators=NONNEG)
    beneficiaries = models.PositiveIntegerField(default=0)
    published = models.BooleanField(default=False)
    completed = models.BooleanField(default=False)
    donation_url = models.URLField(blank=True)
    fundraising_goal = models.DecimalField(max_digits=11, decimal_places=2, default=ZERO, validators=NONNEG)
    fundraising_text = models.TextField(blank=True, max_length=2000)
    @property
    def raised(self):
        entries=self.entries.all()
        receipts=entries.filter(category="donation",direction="in").aggregate(total=models.Sum("amount"))["total"] or ZERO
        reversals=LedgerEntry.objects.filter(category="reversal",direction="out",reverses__activity=self,reverses__category="donation").aggregate(total=models.Sum("amount"))["total"] or ZERO
        return receipts-reversals
    @property
    def fundraising_percent(self):
        if not self.fundraising_goal or self.fundraising_goal <= ZERO:
            return 0
        return max(0, min(100, int((self.raised * 100) / self.fundraising_goal)))
    class Meta:
        ordering = ["-date"]
        verbose_name = "activité"
        verbose_name_plural = "activités"
    def __str__(self):
        return self.title

class ActivityPhoto(models.Model):
    activity = models.ForeignKey(Activity, on_delete=models.PROTECT, related_name="photos")
    image = models.ImageField(upload_to="private/activities/", validators=[private_file])
    caption = models.CharField(max_length=200, blank=True)
    consent_confirmed = models.BooleanField("Autorisation de publication vérifiée", default=False)
    class Meta:
        verbose_name = "photo d'activité"
        verbose_name_plural = "photos d'activité"
    def __str__(self):
        return self.caption or str(self.activity)

class Attendance(models.Model):
    activity = models.ForeignKey(Activity, on_delete=models.PROTECT, related_name="attendance")
    member = models.ForeignKey(Member, on_delete=models.PROTECT)
    present = models.BooleanField(default=False)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["activity","member"], name="unique_activity_attendance")]
        verbose_name = "présence à une activité"
        verbose_name_plural = "présences aux activités"

class Payment(models.Model):
    purpose = models.CharField("Côté / motif", max_length=12, choices=[("dues","Cotisation / adhésion"),("loan","Remboursement de dette / prêt"),("donation","Don")], default="dues")
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="payments")
    activity = models.ForeignKey(Activity, on_delete=models.PROTECT, null=True, blank=True, related_name="declared_donations")
    loan = models.ForeignKey("Loan", on_delete=models.PROTECT, null=True, blank=True, related_name="declared_payments", verbose_name="Dette / prêt concerné")
    target_dues = models.ManyToManyField("Due", blank=True, related_name="targeted_payments", verbose_name="Échéances choisies")
    amount = models.DecimalField(max_digits=11, decimal_places=2, validators=POS)
    date = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=15, choices=[("transfer","Virement"),("cash","Espèces"),("cheque","Chèque"),("card","Carte bancaire (hors application)"),("helloasso","HelloAsso"),("other","Autre")])
    reference = models.CharField(max_length=120, blank=True)
    note = models.TextField(blank=True, max_length=1000)
    proof = models.FileField(upload_to="private/payments/", blank=True, validators=[private_file])
    state = models.CharField(max_length=12, choices=[("pending","En attente"),("validated","Validé"),("refused","Refusé")], default="pending")
    created = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        verbose_name = "paiement"
        verbose_name_plural = "paiements"
    def clean(self):
        if self.activity_id and self.purpose!="donation":
            raise ValidationError("Une activité ne peut être associée qu’à un don.")
        if self.loan_id and self.purpose!="loan":
            raise ValidationError("Une dette ou un prêt ne peut être associé qu’à un remboursement de dette.")
        if self.loan_id and self.member_id and self.loan.member_id!=self.member_id:
            raise ValidationError("Cette dette n’appartient pas à cet adhérent.")
    def __str__(self):
        return f"{self.member} – {self.amount} € ({self.date})"

class Allocation(models.Model):
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="allocations")
    due = models.ForeignKey(Due, on_delete=models.PROTECT, related_name="allocations")
    amount = models.DecimalField(max_digits=11, decimal_places=2, validators=POS)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["payment","due"], name="unique_payment_allocation")]
        verbose_name = "affectation de paiement"
        verbose_name_plural = "affectations de paiement"

class Aid(models.Model):
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="aids")
    kind = models.CharField(max_length=16, choices=[("marriage","Mariage"),("birth","Naissance"),("death","Décès"),("hardship","Maladie ou précarité"),("emergency","Urgence")])
    date = models.DateField(default=timezone.localdate)
    amount_requested = models.DecimalField(max_digits=9, decimal_places=2, validators=POS)
    note = models.TextField(blank=True, max_length=2000)
    proof = models.FileField(upload_to="private/aids/", blank=True, validators=[private_file])
    state = models.CharField(max_length=12, choices=[("pending","En attente"),("approved","Approuvée"),("refused","Refusée"),("paid","Versée")], default="pending")
    approved_amount = models.DecimalField(max_digits=9, decimal_places=2, default=ZERO, validators=NONNEG)
    decision_reference = models.CharField(max_length=250, blank=True)
    exceptional = models.BooleanField("Dérogation votée", default=False)
    class Meta:
        verbose_name = "demande d'aide"
        verbose_name_plural = "demandes d'aide"
    def __str__(self):
        return f"{self.member} – {self.get_kind_display()}"

class Loan(models.Model):
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="loans")
    requested = models.DecimalField(max_digits=11, decimal_places=2, validators=POS)
    reason = models.TextField(max_length=2000)
    date = models.DateField(default=timezone.localdate)
    state = models.CharField(max_length=12, choices=[("pending","En attente"),("approved","Approuvé"),("refused","Refusé"),("paid","Décaissé"),("closed","Soldé")], default="pending")
    approved_amount = models.DecimalField(max_digits=11, decimal_places=2, default=ZERO, validators=NONNEG)
    decision_reference = models.CharField(max_length=250, blank=True)
    agreement = models.FileField(upload_to="private/loans/", blank=True, validators=[private_file])
    class Meta:
        verbose_name = "prêt"
        verbose_name_plural = "prêts"
    @property
    def outstanding(self):
        totals = self.entries.values("category").annotate(total=models.Sum("amount"))
        d = {r["category"]: r["total"] for r in totals}
        return d.get("loan_out", ZERO) - d.get("loan_in", ZERO)
    def __str__(self):
        return f"{self.member} – {self.requested} €"

class LoanInstallment(models.Model):
    loan = models.ForeignKey(Loan, on_delete=models.PROTECT, related_name="installments")
    deadline = models.DateField()
    amount = models.DecimalField(max_digits=11, decimal_places=2, validators=POS)
    class Meta:
        verbose_name = "échéance de prêt"
        verbose_name_plural = "échéances de prêt"

class LedgerEntry(models.Model):
    INCOME = {"dues","donation","grant","loan_in","other_in","opening"}
    CATEGORIES = [("dues","Adhésions et cotisations"),("donation","Don"),("grant","Subvention"),("loan_in","Remboursement de prêt"),("other_in","Autre recette"),("opening","Solde initial positif"),("activity","Activité"),("aid","Aide"),("bank_fee","Frais bancaires"),("operations","Fonctionnement"),("loan_out","Prêt accordé"),("other_out","Autre sortie"),("reversal","Contrepassation")]
    date = models.DateField()
    direction = models.CharField(max_length=3, choices=[("in","Entrée"),("out","Sortie")])
    category = models.CharField(max_length=20, choices=CATEGORIES)
    amount = models.DecimalField(max_digits=11, decimal_places=2, validators=POS)
    label = models.CharField(max_length=250)
    member = models.ForeignKey(Member, on_delete=models.PROTECT, null=True, blank=True)
    activity = models.ForeignKey(Activity, on_delete=models.PROTECT, null=True, blank=True, related_name="entries")
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, null=True, blank=True, related_name="entry")
    aid = models.OneToOneField(Aid, on_delete=models.PROTECT, null=True, blank=True)
    loan = models.ForeignKey(Loan, on_delete=models.PROTECT, null=True, blank=True, related_name="entries")
    reverses = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversal")
    proof = models.FileField(upload_to="private/ledger/", blank=True, validators=[private_file])
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-date", "-pk"]
        verbose_name = "écriture financière"
        verbose_name_plural = "écritures financières"
    def clean(self):
        if self.category != "reversal" and self.direction != ("in" if self.category in self.INCOME else "out"):
            raise ValidationError("Sens incompatible avec la catégorie.")
        if self.category in {"loan_in", "loan_out"} and not self.loan_id:
            raise ValidationError("Associez le prêt.")
        if self.loan_id and self.category not in {"loan_in","loan_out"}:
            raise ValidationError("Catégorie de prêt requise.")
        if self.category == "dues" and not self.payment_id:
            raise ValidationError("Validez une déclaration de paiement.")
        if self.category == "aid" and not self.aid_id:
            raise ValidationError("Validez une demande d'aide.")
        if self.category == "reversal" and not self.reverses_id:
            raise ValidationError("Écriture d'origine requise.")
    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Écriture validée : correction par contrepassation.")
        with transaction.atomic():
            if not Policy.objects.select_for_update().filter(year=self.date.year).first():
                raise ValidationError("Politique annuelle manquante.")
            if self.date > timezone.localdate() or FiscalClose.objects.filter(year=self.date.year).exists():
                raise ValidationError("Date future ou exercice clôturé.")
            self.full_clean()
            return super().save(*args, **kwargs)
    def delete(self, *args, **kwargs):
        raise ValidationError("Écriture financière non supprimable.")
    def __str__(self):
        return f"{self.date} – {self.label} – {self.amount} €"

class BankLine(models.Model):
    date = models.DateField()
    label = models.CharField(max_length=250)
    amount = models.DecimalField("Montant signé", max_digits=11, decimal_places=2)
    reference = models.CharField(max_length=150, unique=True)
    entry = models.OneToOneField(LedgerEntry, on_delete=models.PROTECT, null=True, blank=True)
    reconciled_at = models.DateTimeField(null=True, blank=True)
    reconciled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    class Meta:
        verbose_name = "ligne bancaire"
        verbose_name_plural = "lignes bancaires"
    def __str__(self):
        return f"{self.date} – {self.label} – {self.amount} €"

class Meeting(models.Model):
    title = models.CharField(max_length=180)
    date = models.DateTimeField()
    kind = models.CharField(max_length=12, choices=[("monthly","Mensuelle"),("ordinary","AG ordinaire"),("extra","AG extraordinaire"),("board","Bureau")])
    location = models.CharField(max_length=200, blank=True)
    agenda = models.TextField()
    minutes = models.TextField(blank=True)
    invitation_date = models.DateField(null=True, blank=True)
    class Meta:
        verbose_name = "réunion"
        verbose_name_plural = "réunions"
    def __str__(self):
        return self.title

class MeetingAttendance(models.Model):
    meeting = models.ForeignKey(Meeting, on_delete=models.PROTECT)
    member = models.ForeignKey(Member, on_delete=models.PROTECT)
    present = models.BooleanField(default=False)
    proxy_to = models.ForeignKey(Member, on_delete=models.PROTECT, null=True, blank=True, related_name="proxies")
    class Meta:
        constraints = [models.UniqueConstraint(fields=["meeting","member"], name="unique_meeting_attendance")]
        verbose_name = "présence en réunion"
        verbose_name_plural = "présences en réunion"

class Resolution(models.Model):
    meeting = models.ForeignKey(Meeting, on_delete=models.PROTECT, related_name="resolutions")
    title = models.CharField(max_length=180)
    text = models.TextField()
    for_votes = models.PositiveIntegerField(default=0)
    against_votes = models.PositiveIntegerField(default=0)
    abstentions = models.PositiveIntegerField(default=0)
    outcome = models.CharField(max_length=12, choices=[("pending","À voter"),("approved","Adoptée"),("refused","Rejetée")], default="pending")
    class Meta:
        verbose_name = "résolution"
        verbose_name_plural = "résolutions"
    def __str__(self):
        return self.title

class Mandate(models.Model):
    member = models.ForeignKey(Member, on_delete=models.PROTECT)
    role = models.CharField(max_length=20, choices=[("president","Président"),("vice_president","Vice-président"),("secretary","Secrétaire"),("treasurer","Trésorier"),("community","Community Manager")])
    start = models.DateField()
    end = models.DateField()
    terminated_on = models.DateField("Fin anticipée effective",null=True,blank=True,editable=False)
    reference = models.CharField(max_length=250)
    class Meta:
        verbose_name = "mandat du bureau"
        verbose_name_plural = "mandats du bureau"
    def clean(self):
        if not self.start or not self.end or not self.member_id:
            return
        if self.end <= self.start:
            raise ValidationError("Fin postérieure au début requise.")
        if self.role in ("president","treasurer") and self.member.kind != MemberType.ACTIVE:
            raise ValidationError("Fonction réservée aux membres actifs.")
        if self.role in ("vice_president","secretary") and self.member.kind not in (MemberType.ACTIVE, MemberType.VOLUNTEER):
            raise ValidationError("Type de membre incompatible.")
        if self.role == "community" and self.member.kind not in (MemberType.ACTIVE,MemberType.VOLUNTEER,MemberType.ASSOCIATE):
            raise ValidationError("Type de membre incompatible.")
        if self.role != "community" and Mandate.objects.filter(role=self.role,start__lte=self.end,end__gte=self.start).filter(models.Q(terminated_on__isnull=True)|models.Q(terminated_on__gt=self.start)).exclude(pk=self.pk).exists():
            raise ValidationError("Deux mandats ne peuvent se chevaucher pour cette fonction.")
        if not self.member.active:
            raise ValidationError("Adhésion terminée.")
    def __str__(self):
        return f"{self.get_role_display()} – {self.member}"

class Audit(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    action = models.CharField(max_length=80)
    object_type = models.CharField(max_length=80)
    object_id = models.CharField(max_length=80)
    details = models.JSONField(default=dict, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created"]
        verbose_name = "journal d'audit"
        verbose_name_plural = "journal d'audit"

class Notification(models.Model):
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="notifications")
    message = models.CharField(max_length=300)
    key = models.CharField(max_length=160, unique=True)
    created = models.DateTimeField(auto_now_add=True)
    read = models.BooleanField(default=False)
    class Meta:
        verbose_name = "notification"
        verbose_name_plural = "notifications"

class FiscalClose(models.Model):
    year = models.PositiveIntegerField(unique=True)
    date = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reference = models.CharField(max_length=250)
    class Meta:
        verbose_name = "clôture d'exercice"
        verbose_name_plural = "clôtures d'exercice"
    def save(self,*args,**kwargs):
        if self.pk or self.year >= timezone.localdate().year or not self.reference.strip():
            raise ValidationError("Clôture immuable, exercice achevé et décision obligatoire.")
        with transaction.atomic():
            if not Policy.objects.select_for_update().filter(year=self.year).first():
                raise ValidationError("Politique annuelle manquante.")
            self.full_clean()
            return super().save(*args,**kwargs)
    def __str__(self):
        return f"Clôture {self.year}"

class FamilyEvent(models.Model):
    member=models.ForeignKey(Member,on_delete=models.PROTECT,related_name="family_events")
    kind=models.CharField(max_length=16,choices=[("marriage","Mariage"),("birth","Naissance"),("death","Décès"),("other","Autre événement")])
    date=models.DateField(default=timezone.localdate)
    note=models.TextField(blank=True,max_length=1000)
    state=models.CharField(max_length=12,choices=[("received","Reçu"),("handled","Traité")],default="received")
    created=models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=["-created"]
        verbose_name="événement familial"
        verbose_name_plural="événements familiaux"
    def __str__(self):
        return f"{self.member} – {self.get_kind_display()}"

class PublicDocument(models.Model):
    title=models.CharField(max_length=180)
    description=models.TextField(blank=True,max_length=1000)
    file=models.FileField(upload_to="private/public_documents/",validators=[private_file])
    published=models.BooleanField(default=False)
    reviewed_for_publication=models.BooleanField("Document vérifié et publiable sans données privées",default=False)
    updated=models.DateTimeField(auto_now=True)
    class Meta:
        ordering=["title"]
        verbose_name="document public"
        verbose_name_plural="documents publics"
    def __str__(self):
        return self.title

class BudgetLine(models.Model):
    year=models.PositiveIntegerField(validators=[MinValueValidator(2025),MaxValueValidator(2100)])
    category=models.CharField(max_length=20,choices=LedgerEntry.CATEGORIES)
    direction=models.CharField(max_length=3,choices=[("in","Entrée"),("out","Sortie")])
    amount=models.DecimalField(max_digits=11,decimal_places=2,validators=NONNEG)
    decision_reference=models.CharField(max_length=250)
    note=models.TextField(blank=True,max_length=1000)
    class Meta:
        ordering=["year","direction","category"]
        constraints=[models.UniqueConstraint(fields=["year","category","direction"],name="unique_budget_line")]
        verbose_name="ligne budgétaire"
        verbose_name_plural="budget prévisionnel"
    def clean(self):
        if self.category=="reversal" or self.direction!=("in" if self.category in LedgerEntry.INCOME else "out"):
            raise ValidationError("Catégorie budgétaire ou sens incompatible.")
        if not Policy.objects.filter(year=self.year).exists():
            raise ValidationError("Créez d'abord la politique de l’exercice.")
        if FiscalClose.objects.filter(year=self.year).exists():
            raise ValidationError("Exercice clôturé.")
    def save(self,*args,**kwargs):
        self.full_clean()
        return super().save(*args,**kwargs)
    def __str__(self):
        return f"{self.year} – {self.get_category_display()} : {self.amount} €"

class WhatsAppOTP(models.Model):
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE,related_name="whatsapp_otps")
    phone=models.CharField("Téléphone normalisé",max_length=20)
    purpose=models.CharField("Objet",max_length=20,choices=[("first_login","Première connexion"),("password_reset","Mot de passe oublié")],default="first_login")
    code_hash=models.CharField(max_length=128)
    created=models.DateTimeField(auto_now_add=True)
    expires_at=models.DateTimeField()
    attempts=models.PositiveSmallIntegerField(default=0)
    used_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        ordering=["-created"]
        verbose_name="code OTP WhatsApp"
        verbose_name_plural="codes OTP WhatsApp"
    def __str__(self):
        return f"{self.user} – {self.phone}"


class PublicDonation(models.Model):
    first_name = models.CharField("Prénom", max_length=120)
    last_name = models.CharField("Nom", max_length=120)
    email = models.EmailField("Adresse e-mail", blank=True)
    phone = models.CharField("Téléphone WhatsApp", max_length=40, blank=True)
    amount = models.DecimalField("Montant (€)", max_digits=11, decimal_places=2, validators=POS)
    activity = models.ForeignKey(Activity, verbose_name="Action soutenue", on_delete=models.PROTECT, null=True, blank=True, related_name="public_donations")
    status_kind = models.CharField("Situation du versement", max_length=12, choices=[("pledge", "Promesse de don (à régler)"), ("sent", "Don déjà effectué")], default="pledge")
    method = models.CharField("Moyen de règlement", max_length=15, choices=[("transfer", "Virement bancaire"), ("helloasso", "HelloAsso"), ("cheque", "Chèque"), ("cash", "Espèces"), ("other", "Autre")], default="transfer")
    reference = models.CharField("Référence du règlement", max_length=120, blank=True)
    message = models.TextField("Message ou précision", blank=True, max_length=1000)
    proof = models.FileField("Justificatif", upload_to="private/donations/", blank=True, validators=[private_file])
    consent = models.BooleanField("Information relative aux données acceptée")
    state = models.CharField("État", max_length=12, choices=[("pending", "En attente"), ("validated", "Validé"), ("refused", "Refusé")], default="pending")
    created = models.DateTimeField("Créé le", auto_now_add=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="Vérifié par", on_delete=models.PROTECT, null=True, blank=True)
    reviewed_at = models.DateTimeField("Vérifié le", null=True, blank=True)
    entry = models.OneToOneField("LedgerEntry", verbose_name="Écriture comptable", on_delete=models.PROTECT, null=True, blank=True, related_name="public_donation")

    class Meta:
        ordering = ["-created"]
        verbose_name = "don public"
        verbose_name_plural = "dons publics"

    def __str__(self):
        return f"{self.first_name} {self.last_name} – {self.amount} €"
