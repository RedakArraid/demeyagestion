from calendar import monthrange
from datetime import date
from decimal import Decimal
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from .models import (Member, MemberType, Admission, Policy, StatusChange, Due, Payment,
    PublicDonation, Allocation, Aid, Loan, LoanInstallment, LedgerEntry, BankLine, Audit, Notification, FiscalClose, ZERO)
from .permissions import can, FINANCE, ADMINISTRATION, PRESIDENT
from .whatsapp import find_member_by_phone, queue_whatsapp_text, site_base_url

AID_LIMITS = {"marriage":Decimal("100"),"birth":Decimal("50"),"death":Decimal("200"),
              "hardship":Decimal("150"),"emergency":Decimal("100")}

def add_months(day, n):
    total = day.year * 12 + day.month - 1 + n
    year, m = divmod(total, 12)
    return date(year, m + 1, min(day.day, monthrange(year, m+1)[1]))

def audit(actor, action, obj, **details):
    return Audit.objects.create(actor=actor, action=action, object_type=obj._meta.label,
        object_id=str(obj.pk), details=details)

def notify(member, key, message, whatsapp=True):
    notif, created = Notification.objects.get_or_create(key=key, defaults={"member":member,"message":message})
    if created and whatsapp and member.active and member.phone:
        queue_whatsapp_text(
            member.phone,
            f"Bonjour {member.first_name},\n{message}\nEspace DÈMÈYA : {site_base_url()}/espace/",
        )
    return notif, created

def require(actor, permissions):
    if not can(actor, permissions):
        raise PermissionDenied

def ensure_annual_policy(year):
    """Crée automatiquement la politique annuelle en reconduisant la précédente si elle n'existe pas encore."""
    existing = Policy.objects.filter(year=year).first()
    if existing is not None:
        return existing, False
    prev = Policy.objects.filter(year__lt=year).order_by("-year").first()
    defaults = {
        "monthly": prev.monthly if prev else Decimal("20.00"),
        "admission_fee": prev.admission_fee if prev else Decimal("15.00"),
        "allocation_base": prev.allocation_base if prev else "dues",
        "activity_share": prev.activity_share if prev else 70,
        "annual_aid_cap": prev.annual_aid_cap if prev else Decimal("250.00"),
        "reserve_floor": prev.reserve_floor if prev else ZERO,
        "decision_reference": f"Reconduction statutaire {year}",
    }
    policy, created = Policy.objects.get_or_create(year=year, defaults=defaults)
    if created:
        audit(None, "policy.auto_opened", policy, year=year)
    return policy, created

def policy_for(year):
    try:
        return Policy.objects.get(year=year)
    except Policy.DoesNotExist:
        raise ValidationError(f"Paramétrez et validez l'exercice {year} avant toute opération.")

def open_year(day):
    policy_for(day.year)
    if FiscalClose.objects.filter(year=day.year).exists():
        raise ValidationError("Exercice clôturé.")
    if day > timezone.localdate():
        raise ValidationError("Date future interdite pour une opération financière.")

def balance(entries=None):
    if entries is None:
        entries = LedgerEntry.objects.all()
    groups = {r["direction"]:r["total"] for r in entries.values("direction").annotate(total=Sum("amount"))}
    return groups.get("in",ZERO) - groups.get("out",ZERO)

def total_due(member, as_of=None):
    qs = member.dues.all()
    if as_of:
        qs = qs.filter(deadline__lte=as_of)
    return sum((d.outstanding for d in qs.prefetch_related("allocations")), ZERO)

def member_kind_at(member, day):
    if day < member.joined or (member.left_on and day >= member.left_on):
        return None
    change = member.changes.filter(decision="approved",effective__lte=day).order_by("-effective","-pk").first()
    return change.target if change else member.initial_kind

@transaction.atomic
def generate_dues(member, year):
    member = Member.objects.select_for_update().get(pk=member.pk)
    p = policy_for(year)
    if FiscalClose.objects.filter(year=year).exists():
        raise ValidationError("Exercice clôturé.")
    count = 0
    if member.joined.year == year and member.initial_kind in (MemberType.ACTIVE, MemberType.VOLUNTEER) and p.admission_fee:
        _, created = Due.objects.get_or_create(member=member, period=member.joined.replace(day=1),
            kind="admission",defaults={"amount":p.admission_fee,"deadline":member.joined})
        count += int(created)
    for month in range(1,13):
        first = date(year,month,1)
        last = date(year,month,monthrange(year,month)[1])
        start = max(first,member.joined)
        end = min(last,member.left_on) if member.left_on else last
        if start > end:
            continue
        # A month containing at least one active day is due in full (rule to validate).
        active_day = None
        for day in range(start.day, end.day+1):
            candidate = date(year,month,day)
            if member_kind_at(member,candidate) == MemberType.ACTIVE:
                active_day = candidate
                break
        if active_day is None:
            continue
        _, created = Due.objects.get_or_create(member=member,period=first,kind="monthly",
            defaults={"amount":p.monthly,"deadline":max(date(year,month,15),active_day)})
        count += int(created)
    return count

@transaction.atomic
def validate_payment(pk, actor):
    require(actor, FINANCE)
    payment = Payment.objects.select_for_update().get(pk=pk)
    member = Member.objects.select_for_update().get(pk=payment.member_id)
    if payment.state != "pending":
        raise ValidationError("Seuls les paiements en attente peuvent être validés.")
    open_year(payment.date)
    payment.full_clean()
    if LedgerEntry.objects.filter(payment=payment).exists():
        raise ValidationError("Paiement déjà comptabilisé.")
    if payment.reference and Payment.objects.filter(member=member,reference=payment.reference,state="validated").exists():
        raise ValidationError("Référence déjà utilisée pour ce membre.")
    if payment.purpose == "donation":
        entry = LedgerEntry.objects.create(date=payment.date,direction="in",category="donation",amount=payment.amount,label="Don déclaré par un membre",member=member,activity=payment.activity,payment=payment,recorded_by=actor)
        payment.state="validated"
        payment.reviewed_by=actor
        payment.reviewed_at=timezone.now()
        payment.save(update_fields=["state","reviewed_by","reviewed_at"])
        audit(actor,"donation.validated",payment,entry=entry.pk)
        notify(member,f"payment-{pk}-validated",f"Votre don de {payment.amount} € a été confirmé.")
        return entry
    if payment.purpose == "loan":
        if payment.loan_id:
            loan = Loan.objects.select_for_update().get(pk=payment.loan_id)
        else:
            open_loans = [l for l in Loan.objects.select_for_update().filter(member=member, state="paid").order_by("date", "pk") if l.outstanding > ZERO]
            if len(open_loans) != 1:
                raise ValidationError("Associez d'abord la dette ou le prêt en cours de cet adhérent avant de valider ce remboursement.")
            loan = open_loans[0]
            payment.loan = loan
        if loan.member_id != member.pk:
            raise ValidationError("Cette dette n'appartient pas à cet adhérent.")
        remaining_debt = loan.outstanding
        if loan.state != "paid" or not ZERO < payment.amount <= remaining_debt:
            raise ValidationError(f"Le montant ({payment.amount} €) est incompatible avec le reste à rembourser ({remaining_debt} €).")
        entry = LedgerEntry.objects.create(
            date=payment.date,
            direction="in",
            category="loan_in",
            amount=payment.amount,
            label=f"Remboursement prêt / dette – {member}"[:250],
            loan=loan,
            member=member,
            payment=payment,
            recorded_by=actor,
        )
        if loan.outstanding == ZERO:
            loan.state = "closed"
            loan.save(update_fields=["state"])
        payment.state = "validated"
        payment.reviewed_by = actor
        payment.reviewed_at = timezone.now()
        payment.save(update_fields=["loan", "state", "reviewed_by", "reviewed_at"])
        audit(actor, "loan_payment.validated", payment, entry=entry.pk, loan=loan.pk)
        notify(member, f"payment-{pk}-validated", f"Votre remboursement de dette de {payment.amount} € a été validé.")
        return entry
    dues = list(Due.objects.select_for_update().filter(member=member).order_by("deadline","kind","pk"))
    targeted_ids = set(payment.target_dues.filter(member=member).values_list("pk", flat=True))
    if targeted_ids:
        dues = [d for d in dues if d.pk in targeted_ids] + [d for d in dues if d.pk not in targeted_ids]
    outstanding = sum((d.outstanding for d in dues),ZERO)
    if payment.amount > outstanding:
        raise ValidationError("Montant supérieur aux échéances ouvertes : générez les échéances ou vérifiez l'affectation.")
    remaining = payment.amount
    for due in dues:
        if remaining <= ZERO:
            break
        applied = min(remaining,due.outstanding)
        if applied:
            Allocation.objects.create(payment=payment,due=due,amount=applied)
            remaining -= applied
    if remaining:
        raise ValidationError("Affectation incomplète.")
    entry = LedgerEntry.objects.create(date=payment.date,direction="in",category="dues",
        amount=payment.amount,label="Cotisations / adhésion",member=member,payment=payment,recorded_by=actor)
    payment.state = "validated"
    payment.reviewed_by = actor
    payment.reviewed_at = timezone.now()
    payment.save(update_fields=["state","reviewed_by","reviewed_at"])
    audit(actor,"payment.validated",payment,entry=entry.pk)
    notify(member,f"payment-{pk}-validated",f"Votre paiement de {payment.amount} € a été validé.")
    return entry

@transaction.atomic
def refuse_payment(pk, actor):
    require(actor, FINANCE)
    p = Payment.objects.select_for_update().get(pk=pk)
    if p.state != "pending":
        raise ValidationError("Paiement déjà traité.")
    p.state = "refused"
    p.reviewed_by = actor
    p.reviewed_at = timezone.now()
    p.save(update_fields=["state","reviewed_by","reviewed_at"])
    audit(actor,"payment.refused",p)
    notify(p.member,f"payment-{pk}-refused","Votre déclaration de paiement n'a pas été validée. Contactez le trésorier.")

@transaction.atomic
def validate_public_donation(pk, actor):
    require(actor, FINANCE)
    d = PublicDonation.objects.select_for_update().get(pk=pk)
    if d.state != "pending" or d.entry_id is not None:
        raise ValidationError("Ce don a déjà été traité.")
    today = timezone.localdate()
    open_year(today)
    entry = LedgerEntry.objects.create(
        date=today,
        direction="in",
        category="donation",
        amount=d.amount,
        label=f"Don public – {d.first_name} {d.last_name}",
        activity=d.activity,
        recorded_by=actor,
    )
    d.state = "validated"
    d.reviewed_by = actor
    d.reviewed_at = timezone.now()
    d.entry = entry
    d.save(update_fields=["state", "reviewed_by", "reviewed_at", "entry"])
    audit(actor, "public_donation.validated", d, entry=entry.pk)
    return entry

@transaction.atomic
def refuse_public_donation(pk, actor):
    require(actor, FINANCE)
    d = PublicDonation.objects.select_for_update().get(pk=pk)
    if d.state != "pending":
        raise ValidationError("Ce don a déjà été traité.")
    d.state = "refused"
    d.reviewed_by = actor
    d.reviewed_at = timezone.now()
    d.save(update_fields=["state", "reviewed_by", "reviewed_at"])
    audit(actor, "public_donation.refused", d)

@transaction.atomic
def reconcile(line_id, entry_id, actor):
    require(actor,FINANCE)
    line = BankLine.objects.select_for_update().get(pk=line_id)
    entry = LedgerEntry.objects.select_for_update().get(pk=entry_id)
    if line.entry_id or BankLine.objects.filter(entry=entry).exists():
        raise ValidationError("Opération déjà rapprochée.")
    if line.amount != (entry.amount if entry.direction=="in" else -entry.amount):
        raise ValidationError("Les montants signés ne correspondent pas.")
    line.entry = entry
    line.reconciled_at = timezone.now()
    line.reconciled_by = actor
    line.save(update_fields=["entry","reconciled_at","reconciled_by"])
    audit(actor,"bank.reconciled",line,entry=entry.pk)
    return line

def unpaid_at(due,as_of):
    paid=due.allocations.filter(payment__date__lte=as_of,payment__state="validated").aggregate(s=Sum("amount"))["s"] or ZERO
    return max(ZERO,due.amount-paid)

def aid_wait(member,as_of):
    last_change=member.changes.filter(decision="approved",target=MemberType.ACTIVE,effective__lte=as_of).order_by("-effective","-pk").first()
    annual=list(member.dues.filter(kind="monthly",period__year=as_of.year))
    annual_paid=len(annual)==12 and all(unpaid_at(d,as_of)==ZERO for d in annual)
    delay=(3 if member.initial_kind==MemberType.ACTIVE else 6) if last_change else (3 if annual_paid else 6)
    return (last_change.effective if last_change else member.joined),delay,last_change

def aid_eligibility(aid):
    member = aid.member
    as_of = aid.date
    p = policy_for(as_of.year)
    reasons = []
    if not member.active or member.kind != MemberType.ACTIVE or member_kind_at(member,as_of) != MemberType.ACTIVE:
        reasons.append("Membre non actif à la date de demande.")
    if any(unpaid_at(d,as_of)>ZERO for d in member.dues.filter(deadline__lte=as_of)):
        reasons.append("Cotisations échues impayées.")
    # Absence de données ne signifie pas absence de dettes.
    cursor = member.joined.replace(day=1)
    while cursor <= as_of.replace(day=1):
        last = date(cursor.year,cursor.month,monthrange(cursor.year,cursor.month)[1])
        end = min(last,as_of)
        first = max(cursor,member.joined)
        if first <= end and any(member_kind_at(member,date(cursor.year,cursor.month,n))==MemberType.ACTIVE for n in range(first.day,end.day+1)):
            if not member.dues.filter(kind="monthly",period=cursor).exists():
                reasons.append("Historique des échéances incomplet : contrôle du trésorier requis.")
                break
        cursor = add_months(cursor,1)
    start,delay,last_change=aid_wait(member,as_of)
    if as_of < add_months(start,delay):
        reasons.append(f"Délai de carence de {delay} mois non atteint.")
    elif last_change:
        for i in range(delay):
            month = add_months(start.replace(day=1),i)
            due = member.dues.filter(kind="monthly",period=month).first()
            if not due or unpaid_at(due,as_of) > ZERO:
                reasons.append("Mois de cotisation active complète non justifiés.")
                break
    prior = member.aids.filter(date__year=as_of.year,state__in=["approved","paid"]).exclude(pk=aid.pk).aggregate(s=Sum("approved_amount"))["s"] or ZERO
    maximum = max(ZERO,min(AID_LIMITS[aid.kind],p.annual_aid_cap-prior))
    return reasons, maximum

@transaction.atomic
def approve_aid(pk, actor):
    require(actor,{PRESIDENT})
    aid = Aid.objects.select_for_update().get(pk=pk)
    Member.objects.select_for_update().get(pk=aid.member_id)
    if aid.state != "pending" or not aid.decision_reference.strip() or aid.approved_amount <= ZERO:
        raise ValidationError("Demande en attente, montant et référence du vote obligatoires.")
    if aid.approved_amount > aid.amount_requested:
        raise ValidationError("Le montant approuvé dépasse la demande.")
    reasons, maximum = aid_eligibility(aid)
    hard = [r for r in reasons if not r.startswith("Délai de carence")]
    if hard or (reasons and not (aid.exceptional and aid.kind == "emergency")):
        raise ValidationError(reasons)
    if aid.approved_amount > maximum and not aid.exceptional:
        raise ValidationError(f"Plafond standard disponible : {maximum} €.")
    aid.state = "approved"
    aid.save(update_fields=["state"])
    audit(actor,"aid.approved",aid,reference=aid.decision_reference)
    notify(aid.member,f"aid-{pk}-approved","Votre demande d'aide a été approuvée.")
    return aid

@transaction.atomic
def disburse_aid(pk, actor):
    require(actor,FINANCE)
    aid = Aid.objects.select_for_update().get(pk=pk)
    if aid.state != "approved":
        raise ValidationError("Approbation préalable obligatoire.")
    member=Member.objects.select_for_update().get(pk=aid.member_id)
    if not member.active or member.kind!=MemberType.ACTIVE:
        raise ValidationError("Le versement exige un statut actif en cours.")
    today = timezone.localdate()
    open_year(today)
    p = Policy.objects.select_for_update().get(pk=policy_for(today.year).pk)
    if balance() - aid.approved_amount < p.reserve_floor:
        raise ValidationError("Fonds disponibles insuffisants selon le seuil de réserve.")
    entry = LedgerEntry.objects.create(date=today,direction="out",category="aid",amount=aid.approved_amount,
        label="Aide solidaire",member=aid.member,aid=aid,recorded_by=actor)
    aid.state = "paid"
    aid.save(update_fields=["state"])
    audit(actor,"aid.paid",aid,entry=entry.pk)
    notify(aid.member,f"aid-{pk}-paid","Le versement de votre aide a été enregistré.")
    return entry

@transaction.atomic
def approve_loan(pk, actor):
    require(actor,{PRESIDENT})
    loan = Loan.objects.select_for_update().get(pk=pk)
    if loan.state != "pending" or not loan.member.active or loan.approved_amount <= ZERO or loan.approved_amount > loan.requested or not loan.decision_reference.strip() or not loan.agreement:
        raise ValidationError("Décision, montant dans la limite de la demande, adhésion en cours et convention requis.")
    if loan.installments.aggregate(s=Sum("amount"))["s"] != loan.approved_amount:
        raise ValidationError("L'échéancier doit couvrir exactement le capital approuvé.")
    loan.state="approved"
    loan.save(update_fields=["state"])
    audit(actor,"loan.approved",loan,reference=loan.decision_reference)
    notify(loan.member,f"loan-{pk}-approved","Votre demande de prêt a été approuvée.")
    return loan

@transaction.atomic
def disburse_loan(pk, actor):
    require(actor,FINANCE)
    loan = Loan.objects.select_for_update().get(pk=pk)
    if loan.state != "approved":
        raise ValidationError("Approbation préalable obligatoire.")
    today = timezone.localdate()
    open_year(today)
    p = Policy.objects.select_for_update().get(pk=policy_for(today.year).pk)
    if balance()-loan.approved_amount < p.reserve_floor:
        raise ValidationError("Fonds disponibles insuffisants.")
    entry = LedgerEntry.objects.create(date=today,direction="out",category="loan_out",amount=loan.approved_amount,
        label="Prêt accordé",member=loan.member,loan=loan,recorded_by=actor)
    loan.state="paid"
    loan.save(update_fields=["state"])
    audit(actor,"loan.paid",loan,entry=entry.pk)
    return entry

@transaction.atomic
def repay_loan(pk, amount, day, label, actor):
    require(actor,FINANCE)
    loan = Loan.objects.select_for_update().get(pk=pk)
    open_year(day)
    if loan.state != "paid" or not ZERO < amount <= loan.outstanding:
        raise ValidationError("Montant incompatible avec le capital restant.")
    entry = LedgerEntry.objects.create(date=day,direction="in",category="loan_in",amount=amount,
        label=label,loan=loan,member=loan.member,recorded_by=actor)
    if loan.outstanding == ZERO:
        loan.state="closed"
        loan.save(update_fields=["state"])
    audit(actor,"loan.repaid",loan,entry=entry.pk)
    return entry

@transaction.atomic
def record_member_debt(member_id, amount, day, reason, decision_reference, actor, source_entry_id=None, attach_payment_id=None):
    """Enregistre en une étape une dette / un prêt décaissé pour un adhérent (nouveau ou reclassé depuis Autre sortie)."""
    require(actor, FINANCE)
    member = Member.objects.select_for_update().get(pk=member_id)
    if not member.active:
        raise ValidationError("L'adhésion du membre doit être en cours.")
    reason = (reason or "").strip()
    decision_reference = (decision_reference or "").strip()
    if not reason or not decision_reference:
        raise ValidationError("Motif et référence de décision obligatoires.")
    if source_entry_id:
        orig = LedgerEntry.objects.select_for_update().get(pk=source_entry_id)
        if orig.direction != "out" or orig.category != "other_out" or orig.payment_id or LedgerEntry.objects.filter(reverses=orig).exists():
            raise ValidationError("Cette écriture ne peut pas être reclassée en prêt / dette.")
        open_year(orig.date)
        day = orig.date
        amount = orig.amount
        LedgerEntry.objects.create(
            date=day,
            direction="in",
            category="reversal",
            amount=amount,
            label=f"Reclassement en dossier dette/prêt : {orig.label}"[:250],
            reverses=orig,
            recorded_by=actor,
        )
        loan = Loan.objects.create(
            member=member,
            requested=amount,
            approved_amount=amount,
            date=day,
            reason=reason,
            decision_reference=decision_reference,
            state="paid",
        )
        LoanInstallment.objects.create(loan=loan, deadline=add_months(day, 3), amount=amount)
        entry = LedgerEntry.objects.create(
            date=day,
            direction="out",
            category="loan_out",
            amount=amount,
            label=f"Prêt / dette – {member} ({reason[:120]})"[:250],
            member=member,
            loan=loan,
            recorded_by=actor,
        )
        audit(actor, "loan.attached_from_entry", loan, entry=entry.pk, source_entry=orig.pk)
    else:
        if not amount or amount <= ZERO:
            raise ValidationError("Montant strictement positif requis.")
        open_year(day)
        p = Policy.objects.select_for_update().get(pk=policy_for(day.year).pk)
        if balance() - amount < p.reserve_floor:
            raise ValidationError("Fonds disponibles insuffisants selon le seuil de réserve.")
        loan = Loan.objects.create(
            member=member,
            requested=amount,
            approved_amount=amount,
            date=day,
            reason=reason,
            decision_reference=decision_reference,
            state="paid",
        )
        LoanInstallment.objects.create(loan=loan, deadline=add_months(day, 3), amount=amount)
        entry = LedgerEntry.objects.create(
            date=day,
            direction="out",
            category="loan_out",
            amount=amount,
            label=f"Prêt / dette accordé – {member}"[:250],
            member=member,
            loan=loan,
            recorded_by=actor,
        )
        audit(actor, "loan.direct_recorded", loan, entry=entry.pk)
    if attach_payment_id:
        pending_payment = Payment.objects.select_for_update().filter(
            pk=attach_payment_id, member=member, purpose="loan", state="pending", loan__isnull=True
        ).first()
        if pending_payment:
            pending_payment.loan = loan
            pending_payment.save(update_fields=["loan"])
    notify(member, f"loan-{loan.pk}-opened", f"Un dossier de prêt / dette de {loan.approved_amount} € est suivi dans votre espace. Vous pouvez y déclarer vos remboursements.")
    return loan

def approve_status(pk,actor):
    # Point d'entrée conservé ; le service exige désormais un vote nominatif complet.
    from .status_workflow import decide_status
    return decide_status(pk,actor,approve=True)

@transaction.atomic
def approve_admission(pk, actor):
    require(actor, ADMINISTRATION)
    from django.contrib.auth import get_user_model
    from django.utils.crypto import get_random_string
    a = Admission.objects.select_for_update().get(pk=pk)
    if a.decision != "pending" or not a.consent or not a.decision_reference.strip():
        raise ValidationError("Consentement et référence d'admission nécessaires.")
    User = get_user_model()
    if User.objects.filter(email__iexact=a.email).exists():
        raise ValidationError("Adresse e-mail déjà utilisée : rapprochez le compte existant manuellement.")
    if a.phone and find_member_by_phone(a.phone):
        raise ValidationError("Un adhérent actif utilise déjà ce numéro de téléphone.")
    u = User(
        username="dem-" + get_random_string(20).lower(),
        email=a.email,
        first_name=a.first_name,
        last_name=a.last_name,
        is_active=True,
    )
    u.set_unusable_password()
    u.save()
    m = Member.objects.create(
        user=u,
        first_name=a.first_name,
        last_name=a.last_name,
        kind=a.kind,
        initial_kind=a.kind,
        phone=a.phone,
        active=True,
    )
    a.member = m
    a.decision = "approved"
    a.save(update_fields=["member", "decision"])
    try:
        generate_dues(m, m.joined.year)
    except ValidationError:
        pass
    if m.phone:
        queue_whatsapp_text(
            m.phone,
            f"Bonjour {m.first_name},\nBienvenue dans l'association DÈMÈYA ! Votre adhésion est validée.\nActivez votre espace membre avec votre numéro de téléphone sur : {site_base_url()}/connexion/",
        )
    audit(actor, "admission.approved", a, reference=a.decision_reference)
    return m

@transaction.atomic
def refuse_admission(pk, actor):
    require(actor, ADMINISTRATION)
    a = Admission.objects.select_for_update().get(pk=pk)
    if a.decision != "pending" or not a.decision_reference.strip():
        raise ValidationError("Référence de décision et candidature en attente nécessaires.")
    a.decision = "refused"
    a.save(update_fields=["decision"])
    audit(actor, "admission.refused", a, reference=a.decision_reference)
    return a

@transaction.atomic
def reverse_entry(pk, actor, reason):
    require(actor,FINANCE)
    original=LedgerEntry.objects.select_for_update().get(pk=pk)
    if original.payment_id or original.category in ("dues","aid","loan_in","loan_out","reversal") or LedgerEntry.objects.filter(reverses=original).exists():
        raise ValidationError("Correction métier spécifique nécessaire ou écriture déjà contrepassée.")
    today=timezone.localdate()
    open_year(today)
    if not reason.strip():
        raise ValidationError("Motif obligatoire.")
    entry=LedgerEntry.objects.create(date=today,direction="out" if original.direction=="in" else "in",
        category="reversal",amount=original.amount,label=reason[:250],reverses=original,recorded_by=actor)
    audit(actor,"ledger.reversed",entry,original=original.pk)
    return entry
