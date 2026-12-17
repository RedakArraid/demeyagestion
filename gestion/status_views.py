from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404,redirect,render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods
from .models import Member,StatusChange,ContributionReminder,MemberType
from .permissions import BOARD,ADMINISTRATION,FINANCE,PRESIDENT,can
from .status_workflow import (submit_status_change,record_contribution_reminder,arrears_reasons,arrears_watch,apply_automatic_arrears_switches,
    open_status_vote,cast_status_vote,record_vote_absence,decide_status,ballot_summary,transition_reasons)
from .services import add_months

class StaffStatusForm(forms.Form):
    member=forms.ModelChoiceField(label="Adhérent",queryset=Member.objects.filter(active=True,kind__in=[MemberType.ACTIVE,MemberType.VOLUNTEER]))
    reference=forms.CharField(label="Référence de la demande écrite du membre",max_length=250)
    reason=forms.CharField(label="Motif et précisions",max_length=2000,widget=forms.Textarea)

class ReminderForm(forms.Form):
    member=forms.ModelChoiceField(label="Membre actif",queryset=Member.objects.filter(active=True,kind=MemberType.ACTIVE))
    sent_on=forms.DateField(label="Date du rappel effectivement adressé",initial=timezone.localdate,widget=forms.DateInput(attrs={"type":"date"}))
    reference=forms.CharField(label="Référence du rappel écrit (courrier/e-mail)",max_length=250)

@login_required
@never_cache
def cases(request):
    if not can(request.user,BOARD):
        raise PermissionDenied
    today=timezone.localdate()
    reminders=[]
    for r in ContributionReminder.objects.select_related("member").filter(member__active=True,member__kind=MemberType.ACTIVE).order_by("-sent_on")[:200]:
        reasons=arrears_reasons(r,today)
        reminders.append({"item":r,"deadline":add_months(r.sent_on,3),"reasons":reasons,"ready":not reasons})
    arrears_watchlist=[]
    for m in Member.objects.filter(active=True,kind=MemberType.ACTIVE).order_by("last_name","first_name"):
        watch=arrears_watch(m,today)
        if watch["count"]>0:
            arrears_watchlist.append({"member":m,**watch})
    return render(request,"status_cases.html",{"cases":StatusChange.objects.select_related("member").order_by("-requested")[:200],
        "reminders":reminders,"arrears_watchlist":arrears_watchlist,
        "can_propose":can(request.user,ADMINISTRATION),"can_remind":can(request.user,FINANCE),
        "can_apply_arrears":can(request.user,FINANCE|{PRESIDENT})})

@login_required
@never_cache
@require_POST
def apply_arrears_now(request):
    if not can(request.user,FINANCE|{PRESIDENT}):
        raise PermissionDenied
    switched=apply_automatic_arrears_switches(actor=request.user)
    if switched:
        messages.success(request,f"{len(switched)} bascule(s) automatique(s) vers bénévole appliquée(s) (15 du 4e mois impayé).")
    else:
        messages.info(request,"Aucun membre actif n'a atteint le 15 du 4e mois impayé à ce jour.")
    return redirect("status_cases")

@login_required
@never_cache
@require_http_methods(["GET","POST"])
def propose(request):
    if not can(request.user,ADMINISTRATION):
        raise PermissionDenied
    form=StaffStatusForm(request.POST if request.method=="POST" else None)
    if request.method=="POST" and form.is_valid():
        data=form.cleaned_data
        m=data["member"]
        target=MemberType.VOLUNTEER if m.kind==MemberType.ACTIVE else MemberType.ACTIVE
        try:
            change=submit_status_change(m.pk,request.user,target,data["reason"],origin="staff",reference=data["reference"])
            return redirect("status_case",pk=change.pk)
        except ValidationError as exc:
            form.add_error(None," ; ".join(exc.messages))
    return render(request,"form.html",{"title":"Enregistrer une demande écrite de bascule","form":form,"intro":"Le statut opposé sera proposé ; aucun changement n'est appliqué avant le vote du bureau et la validation finale."})

@login_required
@never_cache
@require_http_methods(["GET","POST"])
def reminder(request):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    form=ReminderForm(request.POST if request.method=="POST" else None)
    if request.method=="POST" and form.is_valid():
        d=form.cleaned_data
        try:
            record_contribution_reminder(d["member"].pk,request.user,d["sent_on"],d["reference"])
            messages.success(request,"Rappel écrit enregistré. Le délai de trois mois sera calculé à partir de sa date.")
            return redirect("status_cases")
        except ValidationError as exc:
            form.add_error(None," ; ".join(exc.messages))
    return render(request,"form.html",{"title":"Enregistrer un rappel écrit de cotisation","form":form,"intro":"Cette saisie atteste un rappel déjà envoyé ; elle ne transmet pas de courrier ou d'e-mail."})

@login_required
@never_cache
@require_POST
def signal(request,pk):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    r=get_object_or_404(ContributionReminder,pk=pk)
    try:
        change=submit_status_change(r.member_id,request.user,MemberType.VOLUNTEER,"Procédure pour cotisations impayées après rappel écrit.",origin="arrears",reference=r.reference,reminder_id=r.pk)
        return redirect("status_case",pk=change.pk)
    except ValidationError as exc:
        messages.error(request," ; ".join(exc.messages))
        return redirect("status_cases")

@login_required
@never_cache
@require_http_methods(["GET","POST"])
def case(request,pk):
    change=get_object_or_404(StatusChange.objects.select_related("member","reminder"),pk=pk)
    board=can(request.user,BOARD)
    president=can(request.user,{PRESIDENT})
    if not board and change.member.user_id!=request.user.pk:
        raise PermissionDenied
    if request.method=="POST":
        action=request.POST.get("action")
        try:
            if action=="open":
                open_status_vote(pk,request.user)
            elif action=="vote":
                cast_status_vote(pk,request.user,request.POST.get("choice"))
            elif action=="absent":
                try:
                    voter_id=int(request.POST.get("voter_id",""))
                except ValueError:
                    raise ValidationError("Votant invalide.")
                record_vote_absence(pk,request.user,voter_id,request.POST.get("reference",""))
            elif action in ("approve","refuse"):
                decide_status(pk,request.user,approve=action=="approve",reference=request.POST.get("reference",""),note=request.POST.get("note",""))
            else:
                raise ValidationError("Action non reconnue.")
            messages.success(request,"Opération enregistrée.")
        except ValidationError as exc:
            messages.error(request," ; ".join(exc.messages))
        return redirect("status_case",pk=pk)
    summary=ballot_summary(change)
    own_vote=next((b for b in summary["ballots"] if b.voter_id==request.user.pk),None)
    problems=transition_reasons(change.member,change.target,timezone.localdate(),check_dues=True) if change.decision=="pending" else []
    if change.decision=="pending" and change.reminder_id:
        problems+=arrears_reasons(change.reminder,timezone.localdate(),exclude_change=change.pk)
    return render(request,"status_case.html",{"change":change,"board":board,"president":president,
        "summary":summary,"own_vote":own_vote,"problems":list(dict.fromkeys(problems)),"previous_votes":change.votes.exclude(round=change.vote_round).select_related("voter") if board else []})
