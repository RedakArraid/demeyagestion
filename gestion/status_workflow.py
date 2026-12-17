"""Basculements actif/bénévole, rappels écrits et votes nominatifs du bureau."""
from calendar import monthrange
from datetime import date
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .models import (Member, MemberType, Mandate, StatusChange, StatusVote, ContributionReminder,
                     Due, Policy, Aid, FiscalClose, ZERO)
from .permissions import BOARD, PRESIDENT, ADMINISTRATION, FINANCE, can
from .services import (add_months, audit, notify, require, open_year, member_kind_at,
                       generate_dues, total_due, unpaid_at, aid_wait, aid_eligibility)

ACTIVE=MemberType.ACTIVE
VOLUNTEER=MemberType.VOLUNTEER

def history_state(member):
    changes=list(member.changes.filter(decision="approved").order_by("effective","pk"))
    valid=member.initial_kind in (ACTIVE,VOLUNTEER)
    current=member.initial_kind
    last=member.joined
    returns=0
    for change in changes:
        if (not change.effective or change.effective<last or change.previous!=current
                or {change.previous,change.target}!={ACTIVE,VOLUNTEER}):
            valid=False
            break
        last=change.effective
        current=change.target
        returns+=int(current==ACTIVE)
    valid=valid and current==member.kind and (not changes or last==member.status_since)
    limit=3 if member.initial_kind==ACTIVE else 2
    return {"valid":valid,"count":len(changes),"initial_remaining":max(0,limit-len(changes)) if valid else None,
            "initial_returns_remaining":max(0,1-returns) if valid else None,
            "returns":returns,"renewal":returns>=1,
            "next_return":add_months(member.status_since,24) if valid and member.kind==VOLUNTEER and returns else None}

def missing_active_months(member,through):
    cursor=member.joined.replace(day=1)
    existing=set(member.dues.filter(kind="monthly",period__lte=through).values_list("period",flat=True))
    while cursor<=through.replace(day=1):
        last=date(cursor.year,cursor.month,monthrange(cursor.year,cursor.month)[1])
        first=max(cursor,member.joined)
        end=min(last,through)
        if cursor not in existing and first<=end and any(member_kind_at(member,date(cursor.year,cursor.month,d))==ACTIVE for d in range(first.day,end.day+1)):
            yield cursor
        cursor=add_months(cursor,1)

def transition_reasons(member,target,today,check_dues=False):
    state=history_state(member)
    reasons=[]
    if not member.active or {member.kind,target}!={ACTIVE,VOLUNTEER}:
        return ["Adhésion ou parcours incompatible."]
    if not state["valid"]:
        return ["Historique des statuts incohérent : vérifiez le registre avant toute bascule."]
    if member.changes.filter(decision="approved",effective=today).exists():
        reasons.append("Une bascule a déjà pris effet aujourd'hui.")
    if target==ACTIVE and state["next_return"] and today<state["next_return"]:
        reasons.append(f"Délai de stabilité de deux ans : nouvelle demande possible le {state['next_return']:%d/%m/%Y}.")
    if check_dues and target==ACTIVE:
        if total_due(member,today)>ZERO:
            reasons.append("Régularisez les cotisations échues avant le retour au statut actif.")
        if next(missing_active_months(member,today),None):
            reasons.append("Historique des cotisations actives incomplet : contrôle du trésorier requis.")
    return reasons

def status_summary(member):
    today=timezone.localdate()
    state=history_state(member)
    state["pending"]=member.changes.filter(decision="pending").first()
    state["monthly"]=None
    if member.active and member.kind==ACTIVE:
        policy=Policy.objects.filter(year=today.year).first()
        state["monthly"]=policy.monthly if policy else None
        state["aid_date"]=None
        try:
            start,delay,_=aid_wait(member,today)
            state["aid_date"]=add_months(start,delay)
            state["aid_delay"]=delay
            reasons,maximum=aid_eligibility(Aid(member=member,date=today,kind="marriage"))
            if not state["valid"]:
                reasons.append("Historique des statuts à vérifier.")
            if maximum<=ZERO:
                reasons.append("Plafond standard disponible épuisé.")
            state["aid_reasons"]=reasons
            state["aid_eligible"]=not reasons
        except ValidationError:
            state["aid_reasons"]=["Politique annuelle manquante."]
    elif member.active:
        state["monthly"]=ZERO
    return state

@transaction.atomic
def submit_status_change(member_id,actor,target,reason,origin="member",reference="",reminder_id=None):
    if origin=="staff":
        require(actor,ADMINISTRATION)
        if not reference.strip():
            raise ValidationError("Référence de la demande écrite du membre obligatoire.")
    elif origin=="arrears":
        require(actor,FINANCE)
    elif origin!="member":
        raise PermissionDenied
    member=Member.objects.select_for_update().get(pk=member_id)
    if origin=="member" and (not actor.is_authenticated or member.user_id!=actor.pk):
        raise PermissionDenied
    today=timezone.localdate()
    problems=transition_reasons(member,target,today)
    if problems:
        raise ValidationError(problems)
    if member.changes.filter(decision="pending").exists():
        raise ValidationError("Une demande est déjà en attente.")
    if not reason.strip() or len(reason)>2000 or len(reference)>250:
        raise ValidationError("Un motif est obligatoire (2 000 caractères maximum).")
    reminder=None
    if origin=="arrears":
        reminder=ContributionReminder.objects.filter(pk=reminder_id,member=member).first()
        if not reminder or target!=VOLUNTEER:
            raise ValidationError("Rappel écrit correspondant requis.")
        problems=arrears_reasons(reminder,today)
        if problems:
            raise ValidationError(problems)
    change=StatusChange.objects.create(member=member,previous=member.kind,target=target,reason=reason.strip(),origin=origin,
        requested_by=actor,request_reference=reference.strip(),reminder=reminder)
    audit(actor,"status.requested",change,origin=origin)
    notify(member,f"status-{change.pk}-requested","Une demande de changement de statut est en attente d'examen par le bureau.")
    return change

@transaction.atomic
def record_contribution_reminder(member_id,actor,sent_on,reference):
    require(actor,FINANCE)
    member=Member.objects.select_for_update().get(pk=member_id)
    today=timezone.localdate()
    if not member.active or member.kind!=ACTIVE or not member.joined<=sent_on<=today or sent_on<member.status_since:
        raise ValidationError("Rappel incompatible avec la période active actuelle.")
    if not reference.strip() or len(reference)>250:
        raise ValidationError("Indiquez la référence du rappel écrit effectivement envoyé.")
    if not any(unpaid_at(d,sent_on)>ZERO for d in member.dues.filter(kind="monthly",deadline__lt=sent_on)):
        raise ValidationError("Aucune cotisation mensuelle échue impayée à cette date.")
    if member.contribution_reminders.filter(sent_on=sent_on).exists():
        raise ValidationError("Ce rappel est déjà enregistré.")
    reminder=ContributionReminder.objects.create(member=member,sent_on=sent_on,reference=reference.strip(),recorded_by=actor)
    audit(actor,"contribution.reminder_recorded",reminder)
    notify(member,f"contribution-reminder-{reminder.pk}","Un rappel écrit de cotisation a été enregistré. Consultez votre situation.")
    return reminder

def arrears_reasons(reminder,today,exclude_change=None):
    member=reminder.member
    reasons=transition_reasons(member,VOLUNTEER,today)
    if reminder.sent_on<member.status_since:
        reasons.append("Rappel antérieur à la période active actuelle.")
    if today<add_months(reminder.sent_on,3):
        reasons.append(f"Délai de trois mois non atteint : {add_months(reminder.sent_on,3):%d/%m/%Y}.")
    if not any(unpaid_at(d,today)>ZERO for d in member.dues.filter(kind="monthly",deadline__lt=reminder.sent_on)):
        reasons.append("Les échéances concernées par le rappel sont régularisées.")
    voluntary=member.changes.filter(target=VOLUNTEER,requested__date__gte=reminder.sent_on,origin__in=["member","staff","legacy"])
    if voluntary.exists():
        reasons.append("Une demande de passage bénévole existe depuis ce rappel : traiter cette demande avant toute procédure pour impayés.")
    if member.changes.filter(decision="pending").exclude(pk=exclude_change).exists():
        reasons.append("Une demande est déjà en attente.")
    return reasons

def board_voters():
    today=timezone.localdate()
    roster={}
    rows=Mandate.objects.filter(role__in=BOARD,start__lte=today,end__gte=today,
        member__active=True,member__kind=ACTIVE,member__user__is_active=True).filter(Q(terminated_on__isnull=True)|Q(terminated_on__gt=today))
    for user_id,role in rows.values_list("member__user_id","role"):
        roster.setdefault(user_id,set()).add(role)
    return {user_id:", ".join(sorted(roles)) for user_id,roles in roster.items()}

def current_ballots(change):
    return change.votes.filter(round=change.vote_round).select_related("voter").order_by("voter_id")

def ballot_summary(change):
    ballots=list(current_ballots(change))
    snapshot={b.voter_id:b.role_snapshot for b in ballots}
    current=bool(change.vote_round and snapshot and snapshot==board_voters())
    yes=sum(b.choice=="yes" for b in ballots)
    no=sum(b.choice=="no" for b in ballots)
    complete=bool(ballots) and not any(b.choice=="pending" for b in ballots)
    return {"ballots":ballots,"current":current,"complete":complete,"yes":yes,"no":no,
            "abstain":sum(b.choice=="abstain" for b in ballots),"absent":sum(b.choice=="absent" for b in ballots),
            "majority":yes>no,"pending":sum(b.choice=="pending" for b in ballots)}

@transaction.atomic
def open_status_vote(pk,actor):
    require(actor,{PRESIDENT})
    change=StatusChange.objects.select_for_update().get(pk=pk)
    if change.decision!="pending":
        raise ValidationError("Dossier déjà décidé.")
    roster=board_voters()
    if not roster:
        raise ValidationError("Aucun membre actif du bureau habilité à voter.")
    if ballot_summary(change)["current"]:
        raise ValidationError("Un vote est déjà ouvert pour ce bureau.")
    change.vote_round+=1
    change.save(update_fields=["vote_round"])
    StatusVote.objects.bulk_create([StatusVote(change=change,round=change.vote_round,voter_id=uid,role_snapshot=role) for uid,role in roster.items()])
    audit(actor,"status.vote_opened",change,round=change.vote_round,voters=len(roster))
    return change

@transaction.atomic
def cast_status_vote(pk,actor,choice):
    if choice not in ("yes","no","abstain"):
        raise ValidationError("Vote non valide.")
    change=StatusChange.objects.select_for_update().get(pk=pk)
    if change.decision!="pending" or not ballot_summary(change)["current"]:
        raise ValidationError("Vote fermé ou composition du bureau modifiée.")
    ballot=current_ballots(change).filter(voter_id=actor.pk).first()
    if not actor.is_authenticated or not ballot or actor.pk not in board_voters():
        raise PermissionDenied
    if ballot.choice!="pending":
        raise ValidationError("Votre vote a déjà été enregistré.")
    ballot.choice=choice
    ballot.voted_at=timezone.now()
    ballot.save(update_fields=["choice","voted_at"])
    audit(actor,"status.vote_cast",change,round=change.vote_round,choice=choice)
    return ballot

@transaction.atomic
def record_vote_absence(pk,actor,voter_id,reference):
    require(actor,{PRESIDENT})
    change=StatusChange.objects.select_for_update().get(pk=pk)
    if change.decision!="pending" or not ballot_summary(change)["current"]:
        raise ValidationError("Vote fermé ou composition du bureau modifiée.")
    if not reference.strip() or len(reference)>250:
        raise ValidationError("Référence du PV attestant l'absence obligatoire.")
    ballot=current_ballots(change).filter(voter_id=voter_id,choice="pending").first()
    if not ballot:
        raise ValidationError("Bulletin absent ou déjà enregistré.")
    ballot.choice="absent"
    ballot.absence_reference=reference.strip()
    ballot.voted_at=timezone.now()
    ballot.save(update_fields=["choice","absence_reference","voted_at"])
    audit(actor,"status.vote_absence_recorded",change,round=change.vote_round,voter_id=voter_id)

@transaction.atomic
def decide_status(pk,actor,approve,reference=None,note=""):
    require(actor,{PRESIDENT})
    change=StatusChange.objects.select_for_update().get(pk=pk)
    member=Member.objects.select_for_update().get(pk=change.member_id)
    reference=(change.decision_reference if reference is None else reference).strip()
    if change.decision!="pending" or not reference or len(reference)>250 or len(note)>2000:
        raise ValidationError("Dossier en attente, référence de décision obligatoire.")
    vote=ballot_summary(change)
    if not vote["current"] or not vote["complete"]:
        raise ValidationError("Vote nominatif incomplet ou composition du bureau modifiée.")
    today=timezone.localdate()
    problems=transition_reasons(member,change.target,today,check_dues=True)
    if member.kind!=change.previous:
        problems.append("Le statut de départ a changé.")
    if change.origin=="arrears":
        if not change.reminder_id:
            problems.append("Rappel écrit manquant.")
        else:
            problems+=arrears_reasons(change.reminder,today,exclude_change=change.pk)
    if approve:
        if not vote["majority"]:
            raise ValidationError("La majorité simple des voix exprimées n'est pas atteinte.")
        if problems:
            raise ValidationError(problems)
        open_year(today)
        # Reconstituer les échéances de l'année avant la bascule afin de conserver les dettes.
        generate_dues(member,today.year)
        if next(missing_active_months(member,today),None):
            raise ValidationError("Échéances historiques incomplètes ; régulariser les données avant la bascule.")
        if change.target==VOLUNTEER:
            future=member.dues.filter(kind="monthly",period__gt=today.replace(day=1))
            if any(d.paid for d in future):
                raise ValidationError("Cotisations futures déjà payées : une régularisation préalable est nécessaire.")
            removed=future.count()
            future.delete()
        else:
            removed=0
        change.effective=today
        change.decision="approved"
        change.decision_reference=reference
        change.decision_note=note
        change.decided_by=actor
        change.decided_at=timezone.now()
        change.save(update_fields=["effective","decision","decision_reference","decision_note","decided_by","decided_at"])
        member.kind=change.target
        member.status_since=today
        member.save(update_fields=["kind","status_since"])
        created=generate_dues(member,today.year) if change.target==ACTIVE else 0
        if change.target==VOLUNTEER:
            mandates=Mandate.objects.filter(member=member,role__in=["president","treasurer"],start__lte=today,end__gte=today).filter(Q(terminated_on__isnull=True)|Q(terminated_on__gt=today))
            for mandate in mandates:
                mandate.terminated_on=today
                mandate.save(update_fields=["terminated_on"])
                audit(actor,"mandate.terminated_by_status",mandate,status_change=change.pk)
        audit(actor,"member.status_changed",change,reference=reference,round=change.vote_round,dues_created=created,dues_removed=removed)
        notify(member,f"status-{pk}-approved","Votre changement de statut a été validé. Consultez votre nouvelle carte et vos cotisations.")
    else:
        if vote["majority"] and not problems:
            raise ValidationError("Vote favorable : la décision ne peut pas être refusée sans obstacle métier.")
        if vote["majority"] and not note.strip():
            raise ValidationError("Documentez l'obstacle qui empêche l'application du vote favorable.")
        change.decision="refused"
        change.decision_reference=reference
        change.decision_note=note
        change.decided_by=actor
        change.decided_at=timezone.now()
        change.save(update_fields=["decision","decision_reference","decision_note","decided_by","decided_at"])
        audit(actor,"status.refused",change,round=change.vote_round,reference=reference)
        notify(member,f"status-{pk}-refused","Votre demande de changement de statut a été clôturée sans changement.")
    return change


def arrears_watch(member, today=None):
    """Calcule les mois impayés d'un membre actif et la date de bascule automatique (le 15 du 4e mois impayé)."""
    today = today or timezone.localdate()
    if not member.active or member.kind != ACTIVE:
        return {"unpaid_months": [], "count": 0, "fourth_due": None, "switch_date": None, "due_now": False}
    start_period = max(member.joined, member.status_since).replace(day=1)
    dues = list(
        member.dues.filter(kind="monthly", period__gte=start_period, period__lte=today.replace(day=1))
        .prefetch_related("allocations")
        .order_by("period", "pk")
    )
    unpaid = [d for d in dues if d.outstanding > ZERO]
    fourth_due = unpaid[3] if len(unpaid) >= 4 else None
    if fourth_due is not None:
        switch_date = date(fourth_due.period.year, fourth_due.period.month, 15)
        due_now = today >= switch_date
    elif unpaid:
        # Projection indicative si le membre reste sans payer les mois suivants.
        projected = add_months(unpaid[0].period, 3)
        switch_date = date(projected.year, projected.month, 15)
        due_now = False
    else:
        switch_date = None
        due_now = False
    return {
        "unpaid_months": unpaid,
        "count": len(unpaid),
        "fourth_due": fourth_due,
        "switch_date": switch_date,
        "due_now": due_now,
    }


def apply_automatic_arrears_switches(today=None, actor=None):
    """Bascule automatiquement en bénévole tout membre actif ayant atteint le 15 du 4e mois impayé."""
    today = today or timezone.localdate()
    switched = []
    candidate_ids = list(Member.objects.filter(active=True, kind=ACTIVE).order_by("pk").values_list("pk", flat=True))
    for member_id in candidate_ids:
        with transaction.atomic():
            member = Member.objects.select_for_update().get(pk=member_id)
            if not member.active or member.kind != ACTIVE:
                continue
            start_year = max(member.joined.year, member.status_since.year, 2025)
            for y in range(start_year, today.year + 1):
                if Policy.objects.filter(year=y).exists() and not FiscalClose.objects.filter(year=y).exists():
                    generate_dues(member, y)
            watch = arrears_watch(member, today)
            if not watch["due_now"]:
                continue
            state = history_state(member)
            if not state["valid"]:
                continue
            fourth_due = watch["fourth_due"]
            switch_day = watch["switch_date"]
            effective_date = max(switch_day, member.status_since)
            paid_after = [
                d for d in member.dues.filter(kind="monthly", period__gt=effective_date.replace(day=1)).prefetch_related("allocations")
                if d.paid > ZERO
            ]
            if paid_after:
                last_paid = max(d.period for d in paid_after)
                effective_date = max(effective_date, date(last_paid.year, last_paid.month, 15))
            if effective_date > today:
                continue
            # Conserver les échéances échues jusqu'au mois de bascule inclus et supprimer les mois futurs non payés.
            closed_years = set(FiscalClose.objects.values_list("year", flat=True))
            future_unpaid = [
                d for d in member.dues.filter(kind="monthly", period__gt=effective_date.replace(day=1)).prefetch_related("allocations")
                if d.paid == ZERO and d.period.year not in closed_years
            ]
            removed = len(future_unpaid)
            if removed:
                Due.objects.filter(pk__in=[d.pk for d in future_unpaid]).delete()
            for pending in member.changes.filter(decision="pending"):
                pending.decision = "refused"
                pending.decision_reference = "Clôture auto (impayés)"
                pending.decision_note = "Remplacée par la bascule automatique au 15 du 4e mois impayé."
                pending.decided_by = actor
                pending.decided_at = timezone.now()
                pending.save(update_fields=["decision", "decision_reference", "decision_note", "decided_by", "decided_at"])
            change = StatusChange.objects.create(
                member=member,
                previous=ACTIVE,
                target=VOLUNTEER,
                effective=effective_date,
                decision="approved",
                decision_reference=f"Auto-impayés {switch_day:%d/%m/%Y}",
                reason=f"Bascule automatique le 15 du 4e mois de cotisation impayée ({fourth_due.period:%m/%Y}).",
                origin="auto_arrears",
                requested_by=actor,
                decision_note="Application automatique de la règle du 15 du 4e mois impayé.",
                decided_by=actor,
                decided_at=timezone.now(),
            )
            member.kind = VOLUNTEER
            member.status_since = effective_date
            member.save(update_fields=["kind", "status_since"])
            mandates = Mandate.objects.filter(
                member=member, role__in=["president", "treasurer"], start__lte=today, end__gte=today
            ).filter(Q(terminated_on__isnull=True) | Q(terminated_on__gt=today))
            for mandate in mandates:
                mandate.terminated_on = max(effective_date, mandate.start)
                mandate.save(update_fields=["terminated_on"])
                audit(actor, "mandate.terminated_by_status", mandate, status_change=change.pk)
            audit(
                actor,
                "member.status_auto_arrears",
                change,
                switch_day=str(switch_day),
                effective=str(effective_date),
                fourth_period=str(fourth_due.period),
                dues_removed=removed,
            )
            notify(
                member,
                f"status-{change.pk}-auto-arrears",
                "Suite à 4 mois de cotisations impayées au 15 du mois, votre statut est passé automatiquement à membre bénévole. Les cotisations échues restent dues.",
            )
            switched.append(change)
    return switched
