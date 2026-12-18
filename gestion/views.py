import csv
import secrets
from io import BytesIO
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from django.contrib import messages
from django.contrib.auth import authenticate, login as auth_login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe
from django.core.signing import Signer, BadSignature
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
import qrcode
from PIL import Image, ImageOps
from .models import *
from .permissions import roles, can, member_function, FINANCE, ADMINISTRATION, PRESIDENT, SECRETARY, VICE
from .services import (total_due,balance,reconcile,repay_loan,reverse_entry,audit,aid_eligibility,
    validate_payment,refuse_payment,validate_public_donation,refuse_public_donation,record_member_debt)
from .forms import (AdmissionForm, PaymentForm, AidForm, LoanForm, StatusForm, ProfileForm, MemberPhotoForm,
    ReconcileForm, RepayForm, ReverseForm, DonationForm, PublicDonationForm, FamilyEventForm,
    DirectPaymentForm, RecordDebtForm,
    LoginIdentifierForm, LoginPasswordForm, PhoneAuthenticationForm, WhatsAppOTPRequestForm, WhatsAppOTPVerifyForm)
from .status_workflow import status_summary, submit_status_change
from .reports import financial_pdf, activity_pdf, financial_data, make_pdf, money, budget_pdf
from .whatsapp import find_member_by_phone, mask_phone, normalize_phone, notify_officers_whatsapp, send_whatsapp_text, site_base_url

def home(request):
    return render(request,"home.html",{"activities":Activity.objects.filter(published=True)[:6]})

def activities(request):
    return render(request,"activities.html",{"activities":Activity.objects.filter(published=True)})

def activity(request,pk):
    obj=get_object_or_404(Activity,pk=pk,published=True)
    return render(request,"activity.html",{"activity":obj,"photos":obj.photos.filter(consent_confirmed=True)})

def photo(request,pk):
    obj=get_object_or_404(ActivityPhoto,pk=pk,consent_confirmed=True,activity__published=True)
    try:
        # Réencodage : suppression des métadonnées EXIF et impossibilité de servir du HTML.
        with obj.image.open("rb") as source:
            image=ImageOps.exif_transpose(Image.open(source))
            image.thumbnail((1800,1800))
            out=BytesIO()
            image.convert("RGB").save(out,format="JPEG",quality=86)
            out.seek(0)
        response=FileResponse(out,content_type="image/jpeg")
        response["Cache-Control"]="no-store"
        return response
    except (OSError,ValueError):
        raise Http404

def admission(request):
    form=AdmissionForm(request.POST or None)
    if request.method=="POST" and form.is_valid():
        obj=form.save()
        notify_officers_whatsapp(
            {"secretary","president"},
            f"[DÈMÈYA Adhésion] Nouvelle candidature reçue : {obj.first_name} {obj.last_name} ({obj.get_kind_display()}).\nÀ traiter sur : {site_base_url()}/gestion/gestion/admission/",
        )
        return redirect("admission_done")
    return render(request,"form.html",{"title":"Nous rejoindre","form":form,"public":True,
        "intro":"Droit d'adhésion : 15 €. Membre actif : 20 €/mois ou 240 €/an. Membre bénévole : sans cotisation mensuelle. Votre demande sera examinée selon les procédures de l'association."})

def admission_done(request):
    return render(request,"notice.html",{"title":"Demande reçue","message":"Le secrétariat examinera votre demande. L'envoi du formulaire ne constitue pas une admission."})

def privacy(request):
    return render(request,"privacy.html")

def about(request):
    return render(request,"about.html")

@never_cache
def donate(request):
    campaigns = (
        Activity.objects.filter(published=True)
        .filter(Q(fundraising_goal__gt=ZERO) | ~Q(fundraising_text="") | ~Q(donation_url=""))
        .order_by("-date")
    )
    member = Member.objects.filter(user=request.user).first() if request.user.is_authenticated else None
    is_member = bool(member and member.active)
    initial = {}
    act_param = request.GET.get("activite", "").strip()
    if act_param.isdigit():
        act = Activity.objects.filter(pk=int(act_param), published=True).first()
        if act:
            initial["activity"] = act
    amt_param = request.GET.get("montant", "").strip().replace(",", ".")
    if amt_param:
        try:
            amt = Decimal(amt_param)
            if amt > ZERO:
                initial["amount"] = amt
        except (InvalidOperation, ValueError):
            pass
    if member:
        initial.setdefault("first_name", member.first_name)
        initial.setdefault("last_name", member.last_name)
        if request.user.email:
            initial.setdefault("email", request.user.email)
        if member.phone:
            initial.setdefault("phone", member.phone)

    form = PublicDonationForm(request.POST or None, request.FILES or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        audit(
            request.user if request.user.is_authenticated else None,
            "public_donation.created",
            obj,
            status_kind=obj.status_kind,
            method=obj.method,
        )
        notify_officers_whatsapp(
            {"treasurer"},
            f"[DÈMÈYA Trésorerie] Nouveau don public déclaré : {obj.first_name} {obj.last_name} — {obj.amount:.2f} €.\nVérifier sur : {site_base_url()}/espace/",
        )
        request.session["last_donation_summary"] = {
            "amount": f"{obj.amount:.2f}",
            "activity": obj.activity.title if obj.activity else "Don général à l'association DÈMÈYA",
            "status_kind": obj.status_kind,
            "status_label": obj.get_status_kind_display(),
            "method_label": obj.get_method_display(),
        }
        return redirect("donate_done")
    return render(
        request,
        "donate.html",
        {
            "form": form,
            "campaigns": campaigns,
            "preset_amounts": [10, 20, 50, 100],
            "is_member": is_member,
        },
    )

@never_cache
def donate_done(request):
    return render(request, "donate_done.html", {"summary": request.session.get("last_donation_summary")})

def own_member(request,require_active=False):
    m=get_object_or_404(Member,user=request.user)
    if require_active and not m.active:
        raise PermissionDenied
    return m

@login_required
@never_cache
def dashboard(request):
    member=Member.objects.filter(user=request.user).first()
    user_roles=roles(request.user)
    today=timezone.localdate()
    try:
        year=checked_year(int(request.GET.get("annee",today.year)))
    except (ValueError,TypeError,Http404):
        year=today.year
    context={"member":member,"roles":user_roles,"board_access":bool(user_roles&{PRESIDENT,SECRETARY,VICE,"treasurer"}),"finance":bool(user_roles&FINANCE),
        "administration":bool(user_roles&ADMINISTRATION),"report_activity":bool(user_roles&{PRESIDENT,SECRETARY,VICE}),
        "year":year,"years":range(2025,max(today.year+2,2028)),"months":range(1,13)}
    if member:
        context["can_declare_payment"]=may_declare_dues(member)
        context["member_role"]=member_function(member)
        context["status_info"]=status_summary(member)
        dues=member.dues.filter(period__year=year).prefetch_related("allocations")
        open_dues=[d for d in member.dues.prefetch_related("allocations").order_by("period","kind") if d.outstanding>ZERO]
        active_loans=[l for l in member.loans.filter(state="paid").order_by("date","pk") if l.outstanding>ZERO]
        context.update(dues=dues,open_dues=open_dues,active_loans=active_loans,
            member_debt_total=sum((l.outstanding for l in active_loans),ZERO),
            paid=sum((d.paid for d in dues),ZERO),outstanding=total_due(member,today),
            payments=member.payments.select_related("loan","activity").prefetch_related("target_dues").all().order_by("-created")[:15],
            aids=member.aids.all().order_by("-date")[:10],
            loans=member.loans.all().order_by("-date")[:10],changes=member.changes.all().order_by("-requested")[:10],
            notifications=member.notifications.order_by("-created")[:10],events=member.family_events.all()[:10])
    if context["finance"]:
        pending_payment_qs=Payment.objects.filter(state="pending").select_related("member","loan","activity").prefetch_related("target_dues").order_by("created")
        pending_donation_qs=PublicDonation.objects.filter(state="pending").select_related("activity").order_by("created")
        members_needing_loan_setup={
            p.member_id: not any(l.outstanding > ZERO for l in p.member.loans.filter(state="paid"))
            for p in pending_payment_qs if p.purpose == "loan" and not p.loan_id
        }
        unattached_loan_entries=list(
            LedgerEntry.objects.filter(direction="out",category="other_out",payment__isnull=True,reversal__isnull=True)
            .filter(Q(label__icontains="prêt")|Q(label__icontains="pret")|Q(label__icontains="dette"))
            .order_by("-date")[:20]
        )
        context.update(cash=balance(),finance_summary=financial_data(year),
            pending_payments=pending_payment_qs.count(),
            pending_payment_list=list(pending_payment_qs[:50]),
            members_needing_loan_setup=members_needing_loan_setup,
            unattached_loan_entries=unattached_loan_entries,
            pending_public_donations=pending_donation_qs.count(),
            pending_donation_list=list(pending_donation_qs[:50]),
            pending_loans=Loan.objects.filter(state="pending").count(),
            pending_bank=BankLine.objects.filter(entry__isnull=True).count(),
            debt=sum((total_due(m,today) for m in Member.objects.filter(active=True)),ZERO),
            loans_out=sum((l.outstanding for l in Loan.objects.filter(state="paid")),ZERO))
    if user_roles&{PRESIDENT,SECRETARY,VICE}:
        context.update(member_count=Member.objects.filter(active=True).count(),
            admission_count=Admission.objects.filter(decision="pending").count(),
            aid_count=Aid.objects.filter(state="pending").count(),
            event_count=FamilyEvent.objects.filter(state="received").count(),
            activity_count=Activity.objects.filter(date__year=year,completed=True).count(),
            meeting_count=Meeting.objects.filter(date__year=year).count())
    return render(request,"dashboard.html",context)

def may_declare_dues(member):
    return member.active and (member.kind in (MemberType.ACTIVE,MemberType.VOLUNTEER) or member.dues.exists() or member.loans.filter(state="paid").exists())

@login_required
@never_cache
def member_action(request,kind):
    member=own_member(request,True)
    options={"payment":(PaymentForm,"Déclarer un paiement déjà effectué"),"donation":(DonationForm,"Déclarer un don déjà effectué"),"event":(FamilyEventForm,"Déclarer un événement familial"),"aid":(AidForm,"Demander une aide"),
             "loan":(LoanForm,"Demander un prêt"),"status":(StatusForm,"Demander un changement de statut"),
             "profile":(ProfileForm,"Mon profil")}
    if kind not in options:
        raise Http404
    if kind=="payment" and not may_declare_dues(member):
        raise PermissionDenied
    if kind=="aid" and member.kind!=MemberType.ACTIVE:
        raise PermissionDenied
    if kind=="status" and member.kind not in (MemberType.ACTIVE,MemberType.VOLUNTEER):
        raise PermissionDenied
    form_cls,title=options[kind]
    kwargs={"member":member} if kind in ("status","payment") else {"instance":member} if kind=="profile" else {}
    initial={}
    if kind=="payment":
        cote=request.GET.get("cote","").strip().lower()
        if cote in ("dette","pret"):
            initial["purpose"]="loan"
        elif cote in ("cotisation","dues"):
            initial["purpose"]="dues"
        if initial:
            kwargs["initial"]=initial
    form=form_cls(request.POST or None,request.FILES or None,**kwargs)
    if request.method=="POST" and form.is_valid():
        if kind=="status":
            try:
                submit_status_change(member.pk,request.user,form.cleaned_data["target"],form.cleaned_data["reason"])
            except ValidationError as exc:
                form.add_error(None," ; ".join(exc.messages))
                return render(request,"form.html",{"title":title,"form":form})
            messages.success(request,"Votre demande a été transmise au bureau. Votre statut actuel est inchangé jusqu’à la décision.")
            return redirect("dashboard")
        obj=form.save(commit=False)
        if kind!="profile":
            obj.member=member
        if kind=="donation":
            obj.purpose="donation"
        obj.save()
        if hasattr(form,"save_m2m"):
            form.save_m2m()
        audit(request.user,"member."+kind,obj)
        if kind in ("payment","donation"):
            notify_officers_whatsapp(
                {"treasurer"},
                f"[DÈMÈYA Trésorerie] Nouvelle déclaration de {member} : {obj.amount:.2f} € ({obj.get_purpose_display()}).\nValider en 1 clic sur : {site_base_url()}/espace/",
            )
            messages.success(request,"Déclaration enregistrée, en attente de vérification par le trésorier. Aucun montant n’a encore été crédité.")
        else:
            messages.success(request,"Informations enregistrées. Les demandes sont soumises à validation.")
        return redirect("dashboard")
    if kind=="payment":
        today=timezone.localdate()
        open_dues=[d for d in member.dues.prefetch_related("allocations").order_by("period","kind") if d.outstanding>ZERO]
        active_loans=[l for l in member.loans.filter(state="paid").order_by("date","pk") if l.outstanding>ZERO]
        prior_dues_total=sum((d.outstanding for d in open_dues if d.period.year<today.year),ZERO)
        open_dues_total=sum((d.outstanding for d in open_dues),ZERO)
        active_loans_total=sum((l.outstanding for l in active_loans),ZERO)
        loan_outstanding_map={str(l.pk):f"{l.outstanding:.2f}" for l in active_loans}
        due_amounts_map={str(d.pk):f"{d.outstanding:.2f}" for d in open_dues}
        return render(request,"payment_declare.html",{
            "title":title,
            "form":form,
            "member":member,
            "open_dues":open_dues,
            "open_dues_total":open_dues_total,
            "prior_dues_total":prior_dues_total,
            "active_loans":active_loans,
            "active_loans_total":active_loans_total,
            "loan_outstanding_map":loan_outstanding_map,
            "due_amounts_map":due_amounts_map,
            "monthly_amount":status_summary(member).get("monthly") or Decimal("20.00"),
        })
    return render(request,"form.html",{"title":title,"form":form,
        "external_payment":kind in ("payment","donation"),"payment_kind":kind,
        "intro":"Vous avez déjà réglé hors de demeyagestion ? Indiquez le montant, la date et le moyen de paiement. Le trésorier vérifiera les fonds avant de créditer votre compte. Aucun paiement ne sera débité ici." if kind in ("payment","donation") else ""})

@login_required
@never_cache
def member_portrait(request):
    """Sert le portrait recadré du membre connecté sans métadonnées EXIF."""
    m=own_member(request)
    if not m.photo:
        raise Http404
    try:
        with m.photo.open("rb") as source:
            image=ImageOps.fit(ImageOps.exif_transpose(Image.open(source)).convert("RGB"),(420,520))
            out=BytesIO()
            image.save(out,format="JPEG",quality=88)
            out.seek(0)
        response=FileResponse(out,content_type="image/jpeg")
        response["Cache-Control"]="private, no-store"
        return response
    except (OSError,ValueError):
        raise Http404

@login_required
@never_cache
def member_card(request):
    m=own_member(request,True)
    if request.method=="POST":
        if request.POST.get("remove_photo")=="1":
            if m.photo:
                m.photo.delete(save=True)
                audit(request.user,"member.photo_removed",m)
                messages.success(request,"Votre photo a été supprimée.")
            return redirect("member_card")
        old_name=m.photo.name if m.photo else ""
        form=MemberPhotoForm(request.POST,request.FILES,instance=m)
        if not request.FILES.get("photo"):
            form.add_error("photo","Sélectionnez une image avant d'enregistrer.")
        elif form.is_valid():
            updated=form.save()
            if old_name and old_name!=updated.photo.name:
                try:
                    updated.photo.storage.delete(old_name)
                except OSError:
                    pass
            audit(request.user,"member.photo",updated)
            messages.success(request,"Votre photo de membre a été mise à jour.")
            return redirect("member_card")
    else:
        form=MemberPhotoForm(instance=m)
    return render(request,"card.html",{"member":m,"member_role":member_function(m),"photo_form":form})

@login_required
@never_cache
def card_pdf(request):
    m=own_member(request,True)
    buf=BytesIO()
    c=canvas.Canvas(buf,pagesize=(86*mm,54*mm))
    navy=colors.HexColor("#102b52")
    crimson=colors.HexColor("#b81f36")
    pale=colors.HexColor("#ebf1f9")
    border=colors.HexColor("#c5d6e8")
    muted=colors.HexColor("#607084")
    c.setFillColor(colors.white);c.rect(0,0,86*mm,54*mm,fill=1,stroke=0)
    c.setFillColor(navy);c.rect(0,40*mm,86*mm,14*mm,fill=1,stroke=0)
    from django.conf import settings
    logo=settings.BASE_DIR/"static"/"logo.webp"
    if logo.exists():
        c.setFillColor(colors.white)
        c.roundRect(3.5*mm,41.8*mm,13*mm,10.2*mm,1.8*mm,fill=1,stroke=0)
        c.drawImage(ImageReader(str(logo)),4.2*mm,42.4*mm,11.6*mm,8.7*mm,mask="auto")
    c.setFillColor(colors.white);c.setFont("Helvetica-Bold",10.5);c.drawString(18.5*mm,47.8*mm,"ASSOCIATION DÈMÈYA")
    c.setFillColor(colors.HexColor("#c3e3ff"));c.setFont("Helvetica",6.2);c.drawString(18.5*mm,43.0*mm,"L'entraide dans la fraternité  ·  RNA W932013444")
    c.setFillColor(crimson);c.rect(0,39*mm,86*mm,1*mm,fill=1,stroke=0)
    c.setFillColor(pale);c.setStrokeColor(border);c.setLineWidth(0.5)
    c.roundRect(3.5*mm,11.5*mm,18*mm,23.5*mm,1.2*mm,fill=1,stroke=1)
    drawn_photo=False
    if m.photo:
        try:
            with m.photo.open("rb") as source:
                portrait=ImageOps.fit(ImageOps.exif_transpose(Image.open(source)).convert("RGB"),(340,450))
                c.drawImage(ImageReader(portrait),4*mm,12*mm,17*mm,22.5*mm)
                drawn_photo=True
        except (OSError,ValueError):
            pass
    if not drawn_photo:
        c.setFillColor(muted);c.setFont("Helvetica-Bold",7);c.drawCentredString(12.5*mm,22.5*mm,"PHOTO")
    c.setFillColor(muted);c.setFont("Helvetica",5.2);c.drawString(24*mm,33.5*mm,"NOM & PRÉNOMS")
    c.setFillColor(navy);c.setFont("Helvetica-Bold",8.5);c.drawString(24*mm,29.2*mm,(m.last_name.upper()+" "+m.first_name)[:26])
    c.setFillColor(muted);c.setFont("Helvetica",5.2);c.drawString(24*mm,24.5*mm,"STATUT")
    c.setFillColor(colors.HexColor("#172538"));c.setFont("Helvetica",7.5);c.drawString(24*mm,21.0*mm,f"Membre {m.get_kind_display().lower()}")
    c.setFillColor(muted);c.setFont("Helvetica",5.2);c.drawString(45.5*mm,24.5*mm,"DATE D'ADHÉSION")
    c.setFillColor(colors.HexColor("#172538"));c.setFont("Helvetica",7.5);c.drawString(45.5*mm,21.0*mm,m.joined.strftime("%d/%m/%Y"))
    c.setFillColor(pale);c.setStrokeColor(colors.HexColor("#dce4ec"));c.setLineWidth(0.5)
    c.roundRect(24*mm,11.5*mm,39*mm,6.2*mm,1.5*mm,fill=1,stroke=1)
    c.setFillColor(navy);c.setFont("Helvetica-Bold",7);c.drawString(26*mm,13.6*mm,member_function(m).upper()[:25])
    token=Signer(salt="member-card").sign(str(m.number))
    url=request.build_absolute_uri(reverse("verify_card",args=[token]))
    qr=qrcode.make(url);qbuf=BytesIO();qr.save(qbuf,format="PNG");qbuf.seek(0)
    c.drawImage(ImageReader(qbuf),65.5*mm,15*mm,17.5*mm,17.5*mm)
    c.setFillColor(muted);c.setFont("Helvetica",4.8);c.drawCentredString(74.25*mm,12*mm,"VÉRIFICATION")
    c.setFillColor(navy);c.rect(0,0,86*mm,7.5*mm,fill=1,stroke=0)
    c.setFillColor(colors.HexColor("#dceaff"));c.setFont("Helvetica",5.8);c.drawString(3.5*mm,2.6*mm,f"MATRICULE : {m.code}")
    c.showPage();c.save();buf.seek(0)
    return FileResponse(buf,content_type="application/pdf",as_attachment=True,filename="carte-demeya.pdf")

@never_cache
def verify_card(request,token):
    try:
        number=Signer(salt="member-card").unsign(token)
        m=Member.objects.filter(number=number,active=True).first()
    except (BadSignature,ValidationError,ValueError):
        m=None
    return render(request,"notice.html",{"title":"Vérification de carte DÈMÈYA","message":"Carte d'une adhésion en cours." if m else "Carte non valide ou adhésion terminée."})

@login_required
@never_cache
def payment_receipt(request,pk):
    p=get_object_or_404(Payment,pk=pk,state="validated")
    if p.member.user_id!=request.user.pk and not can(request.user,FINANCE):
        raise Http404
    rows=[["Information","Valeur"],["Adhérent",str(p.member)],["Numéro",p.member.code],["Montant",money(p.amount)],
          ["Date",str(p.date)],["Moyen",p.get_method_display()],["Référence interne",str(p.pk)]]
    if p.purpose=="loan":
        loan_rows=[["Dossier","Valeur"]]
        if p.loan:
            loan_rows.append(["Prêt / dette du",str(p.loan.date)])
            loan_rows.append(["Montant initial",money(p.loan.approved_amount)])
            loan_rows.append(["Reste à rembourser",money(p.loan.outstanding)])
            loan_rows.append(["État du dossier",p.loan.get_state_display()])
        else:
            loan_rows.append(["Affectation","Remboursement de dette"])
        return make_pdf("Reçu de remboursement de dette",[("Paiement confirmé",rows),("Suivi de la dette",loan_rows),
            ("Information","Ce document confirme l'enregistrement comptable du remboursement.")],f"recu-{p.pk}.pdf")
    allocations=[["Échéance","Montant affecté"]]+[[str(a.due.period),money(a.amount)] for a in p.allocations.select_related("due")]
    return make_pdf("Attestation de don (non fiscale)" if p.purpose=="donation" else "Reçu de cotisation",[("Paiement confirmé",rows),("Affectation",allocations),
        ("Information","Ce document n'est pas un reçu fiscal ouvrant droit à une réduction d'impôt.")],f"recu-{p.pk}.pdf")

@login_required
@never_cache
def private_download(request,kind,pk):
    config={"payment":(Payment,"proof",FINANCE),"donation":(PublicDonation,"proof",FINANCE),
            "aid":(Aid,"proof",{PRESIDENT,SECRETARY}),
            "loan":(Loan,"agreement",FINANCE),"entry":(LedgerEntry,"proof",FINANCE),
            "portrait":(Member,"photo",ADMINISTRATION)}
    if kind not in config:
        raise Http404
    model,field,allowed=config[kind]
    obj=get_object_or_404(model,pk=pk)
    owner=obj.user_id if kind=="portrait" else getattr(getattr(obj,"member",None),"user_id",None)
    if kind in ("entry","donation"):
        owner=None
    if owner!=request.user.pk and not can(request.user,allowed):
        raise Http404
    attachment=getattr(obj,field)
    if not attachment:
        raise Http404
    try:
        return FileResponse(attachment.open("rb"),content_type="application/octet-stream",as_attachment=True,filename=Path(attachment.name).name)
    except OSError:
        raise Http404

def checked_year(year):
    if not 2025<=year<=2100:
        raise Http404
    return year

@login_required
@never_cache
def finance_report(request,year):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    month=None
    if request.GET.get("month"):
        try:
            month=int(request.GET["month"])
            if not 1<=month<=12: raise ValueError
        except ValueError:
            raise Http404
    return financial_pdf(checked_year(year),month)

@login_required
@never_cache
def activity_report(request,year):
    if not can(request.user,{PRESIDENT,SECRETARY,VICE}):
        raise PermissionDenied
    return activity_pdf(checked_year(year))

@login_required
@never_cache
def ledger_csv(request,year):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    checked_year(year)
    response=HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"]=f'attachment; filename="journal-{year}.csv"'
    response.write("\ufeff")
    writer=csv.writer(response,delimiter=";")
    writer.writerow(["Date","Sens","Catégorie","Montant EUR","Libellé","Référence"])
    def safe(s):
        return "'"+s if s.startswith(("=","+","-","@","\t","\r")) else s
    for e in LedgerEntry.objects.filter(date__year=year).order_by("date","pk"):
        writer.writerow([e.date,e.get_direction_display(),e.get_category_display(),str(e.amount).replace(".",","),safe(e.label),e.pk])
    return response

@login_required
@never_cache
def finance_action(request,kind,pk=None):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    if kind=="reconcile":
        form=ReconcileForm(request.POST or None)
        title="Rapprocher une ligne bancaire"
    elif kind=="repay":
        loan=get_object_or_404(Loan,pk=pk)
        form=RepayForm(request.POST or None)
        title=f"Remboursement du prêt — capital restant {loan.outstanding} €"
    elif kind=="reverse":
        obj=get_object_or_404(LedgerEntry,pk=pk)
        form=ReverseForm(request.POST or None)
        title="Contrepasser une écriture"
    else:
        raise Http404
    if request.method=="POST" and form.is_valid():
        try:
            d=form.cleaned_data
            if kind=="reconcile":
                reconcile(d["line"].pk,d["entry"].pk,request.user)
            elif kind=="repay":
                repay_loan(pk,d["amount"],d["date"],d["label"],request.user)
            else:
                reverse_entry(pk,request.user,d["reason"])
            messages.success(request,"Opération enregistrée.")
            return redirect("dashboard")
        except ValidationError as exc:
            form.add_error(None," ; ".join(exc.messages))
    return render(request,"form.html",{"title":title,"form":form})

@login_required
@require_POST
def review_payment_quick(request,pk):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    decision=request.POST.get("decision")
    try:
        if decision=="validate":
            validate_payment(pk,request.user)
            messages.success(request,"Déclaration validée et comptabilisée.")
        elif decision=="refuse":
            refuse_payment(pk,request.user)
            messages.info(request,"Déclaration refusée.")
        else:
            messages.error(request,"Action non reconnue.")
    except ValidationError as exc:
        messages.error(request," ; ".join(exc.messages))
    return redirect("dashboard")

@login_required
@require_POST
def review_public_donation_quick(request,pk):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    decision=request.POST.get("decision")
    try:
        if decision=="validate":
            validate_public_donation(pk,request.user)
            messages.success(request,"Don public validé et comptabilisé.")
        elif decision=="refuse":
            refuse_public_donation(pk,request.user)
            messages.info(request,"Don public refusé.")
        else:
            messages.error(request,"Action non reconnue.")
    except ValidationError as exc:
        messages.error(request," ; ".join(exc.messages))
    return redirect("dashboard")

@login_required
@never_cache
def record_direct_payment_view(request):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    initial={}
    if request.GET.get("member","").isdigit():
        initial["member"]=int(request.GET["member"])
    if request.GET.get("cote") in ("dues","loan","donation"):
        initial["purpose"]=request.GET["cote"]
    form=DirectPaymentForm(request.POST or None,initial=initial)
    if request.method=="POST" and form.is_valid():
        d=form.cleaned_data
        try:
            with transaction.atomic():
                payment=Payment.objects.create(
                    member=d["member"],
                    purpose=d["purpose"],
                    loan=d["loan"] if d["purpose"]=="loan" else None,
                    activity=d["activity"] if d["purpose"]=="donation" else None,
                    amount=d["amount"],
                    date=d["date"],
                    method=d["method"],
                    reference=d["reference"],
                    note=d["note"],
                )
                validate_payment(payment.pk,request.user)
            messages.success(request,f"Paiement de {d['amount']:.2f} € enregistré et validé immédiatement pour {d['member']}.")
            return redirect("dashboard")
        except ValidationError as exc:
            form.add_error(None," ; ".join(exc.messages))
    return render(request,"form.html",{
        "title":"Enregistrer et valider un paiement reçu",
        "form":form,
        "intro":"Saisissez directement un règlement déjà encaissé (côté cotisation, côté dette/prêt ou don) : il est validé et inscrit au journal comptable en une seule étape.",
    })

@login_required
@never_cache
def record_debt_view(request):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    initial={}
    if request.GET.get("member","").isdigit():
        initial["member"]=int(request.GET["member"])
    if request.GET.get("source","").isdigit():
        src=LedgerEntry.objects.filter(pk=int(request.GET["source"]),direction="out",category="other_out",payment__isnull=True,reversal__isnull=True).first()
        if src:
            initial["accounting_mode"]="attach_existing"
            initial["source_entry"]=src.pk
            initial["reason"]=src.label
    attach_payment_id=int(request.GET["payment"]) if request.GET.get("payment","").isdigit() else None
    form=RecordDebtForm(request.POST or None,initial=initial)
    if request.method=="POST" and form.is_valid():
        d=form.cleaned_data
        try:
            source_id=d["source_entry"].pk if d["accounting_mode"]=="attach_existing" and d.get("source_entry") else None
            loan=record_member_debt(
                member_id=d["member"].pk,
                amount=d.get("amount"),
                day=d.get("date"),
                reason=d["reason"],
                decision_reference=d["decision_reference"],
                actor=request.user,
                source_entry_id=source_id,
                attach_payment_id=attach_payment_id,
            )
            messages.success(request,f"Dette / prêt de {loan.approved_amount:.2f} € ouvert(e) pour {loan.member}.")
            return redirect("dashboard")
        except ValidationError as exc:
            form.add_error(None," ; ".join(exc.messages))
    return render(request,"form.html",{
        "title":"Enregistrer une dette / un prêt adhérent",
        "form":form,
        "debt_form":True,
        "intro":"Ouvrez un dossier de dette ou prêt pour un adhérent (nouveau décaissement ou reclassement d'une écriture « Autre sortie » existante sans changer le solde de trésorerie).",
    })

@login_required
@require_POST
def read_notifications(request):
    m=own_member(request)
    m.notifications.filter(read=False).update(read=True)
    return redirect("dashboard")

@login_required
@never_cache
def ledger_xlsx(request,year):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    checked_year(year)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo
    book=Workbook()
    ws=book.active
    ws.title="Journal"
    ws.append(["Date","Sens","Catégorie","Montant EUR","Libellé","Référence"])
    for e in LedgerEntry.objects.filter(date__year=year).order_by("date","pk"):
        ws.append([e.date,e.get_direction_display(),e.get_category_display(),float(e.amount),e.label,str(e.pk)])
        for c in (2,3,5,6):
            ws.cell(ws.max_row,c).data_type="s"
        ws.cell(ws.max_row,1).number_format="dd/mm/yyyy"
        ws.cell(ws.max_row,4).number_format='#,##0.00 "€"'
    ws.freeze_panes="A2"
    for i,w in enumerate([14,12,30,18,55,14],1):
        ws.column_dimensions[get_column_letter(i)].width=w
    for cell in ws[1]:
        cell.font=Font(color="FFFFFF",bold=True)
        cell.fill=PatternFill("solid",fgColor="102B52")
    if ws.max_row>1:
        table=Table(displayName="JournalDemeya",ref=f"A1:F{ws.max_row}")
        table.tableStyleInfo=TableStyleInfo(name="TableStyleMedium2",showRowStripes=True)
        ws.add_table(table)
    buf=BytesIO();book.save(buf);buf.seek(0)
    return FileResponse(buf,content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",as_attachment=True,filename=f"journal-demeya-{year}.xlsx")

def service_worker(request):
    from django.conf import settings
    response=HttpResponse((settings.BASE_DIR/"static"/"sw.js").read_text(encoding="utf-8"),content_type="application/javascript")
    response["Cache-Control"]="no-store"
    response["Service-Worker-Allowed"]="/"
    return response

@require_safe
def manifest_view(request):
    import json
    from django.templatetags.static import static
    icon_192=static("icons/icon-192.png")
    icon_512=static("icons/icon-512.png")
    icon_maskable=static("icons/icon-512-maskable.png")
    payload={
        "id":"/",
        "name":"Association DÈMÈYA",
        "short_name":"DÈMÈYA",
        "description":"Espace membre, carte d'adhérent et actions solidaires de l'association DÈMÈYA.",
        "lang":"fr",
        "start_url":"/",
        "scope":"/",
        "display":"standalone",
        "orientation":"portrait-primary",
        "background_color":"#f5f7fa",
        "theme_color":"#102b52",
        "prefer_related_applications":False,
        "icons":[
            {"src":icon_192,"sizes":"192x192","type":"image/png","purpose":"any"},
            {"src":icon_512,"sizes":"512x512","type":"image/png","purpose":"any"},
            {"src":icon_maskable,"sizes":"512x512","type":"image/png","purpose":"maskable"},
        ],
        "shortcuts":[
            {"name":"Mon espace","url":reverse("dashboard"),"icons":[{"src":icon_192,"sizes":"192x192","type":"image/png"}]},
            {"name":"Ma carte de membre","url":reverse("member_card"),"icons":[{"src":icon_192,"sizes":"192x192","type":"image/png"}]},
            {"name":"Faire un don","url":reverse("donate"),"icons":[{"src":icon_192,"sizes":"192x192","type":"image/png"}]},
        ],
    }
    response=HttpResponse(json.dumps(payload,ensure_ascii=False),content_type="application/manifest+json; charset=utf-8")
    response["Cache-Control"]="public, max-age=3600"
    return response

@require_safe
@never_cache
def public_documents(request):
    return render(request,"public_documents.html",{"documents":PublicDocument.objects.filter(published=True,reviewed_for_publication=True)})

@require_safe
@never_cache
def public_document(request,pk):
    obj=get_object_or_404(PublicDocument,pk=pk,published=True,reviewed_for_publication=True)
    try:
        return FileResponse(obj.file.open("rb"),content_type="application/octet-stream",as_attachment=True,filename=Path(obj.file.name).name)
    except OSError:
        raise Http404

@login_required
@never_cache
def budget_report(request,year):
    if not can(request.user,FINANCE):
        raise PermissionDenied
    return budget_pdf(checked_year(year))

@login_required
@never_cache
def membership_certificate(request):
    m=own_member(request,True)
    return make_pdf("Attestation d'adhésion",[("Membre",[["Information","Valeur"],["Nom",str(m)],["Numéro",m.code],["Statut",m.get_kind_display()],["Adhésion depuis",m.joined.strftime("%d/%m/%Y")]]),("Situation","Adhésion en cours à la date d'édition."),("Validation","Signature du représentant : __________________")],"attestation-adhesion.pdf")

def _safe_next_url(request, candidate=""):
    val = (candidate or request.POST.get("next") or request.GET.get("next") or request.session.get("login_next", "")).strip()
    if val and url_has_allowed_host_and_scheme(val, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return val
    return ""


def _needs_first_login_otp(member):
    return bool(member and (member.user.last_login is None or not member.user.has_usable_password()))


def _dispatch_whatsapp_otp(request, digits, member=None, *, first_login_notice=False):
    now = timezone.now()
    request.session["wa_otp_phone"] = digits
    request.session["wa_otp_requested_at"] = now.isoformat()
    member = member or find_member_by_phone(digits)
    if member:
        recent_cooldown = WhatsAppOTP.objects.filter(
            user=member.user, phone=digits, created__gte=now - timedelta(seconds=60)
        ).exists()
        if recent_cooldown:
            messages.info(
                request,
                "Un code vient déjà d'être envoyé récemment. Vérifiez vos messages WhatsApp ou patientez 1 minute.",
            )
            return True
        hourly_count = WhatsAppOTP.objects.filter(
            user=member.user, phone=digits, created__gte=now - timedelta(minutes=60)
        ).count()
        if hourly_count < 5:
            WhatsAppOTP.objects.filter(user=member.user, used_at__isnull=True, expires_at__gt=now).update(expires_at=now)
            code = f"{secrets.randbelow(1000000):06d}"
            purpose = "first_login" if _needs_first_login_otp(member) else "password_reset"
            otp = WhatsAppOTP.objects.create(
                user=member.user,
                phone=digits,
                purpose=purpose,
                code_hash=make_password(code),
                expires_at=now + timedelta(minutes=10),
            )
            ok = send_whatsapp_text(
                digits,
                f"DÈMÈYA : votre code de vérification est {code}. Il est valable 10 minutes. Ne le partagez avec personne.",
            )
            if not ok:
                otp.expires_at = now
                otp.save(update_fields=["expires_at"])
                messages.error(
                    request,
                    "L'envoi WhatsApp est momentanément indisponible. Contactez le bureau ou utilisez la réinitialisation par e-mail.",
                )
                return False
            audit(member.user, "auth.whatsapp_otp_sent", member, purpose=purpose)
            request.session["wa_otp_purpose"] = purpose
    if first_login_notice:
        messages.success(
            request,
            "C'est votre première connexion : un code à 6 chiffres vient d'être envoyé sur WhatsApp pour activer votre accès et choisir votre mot de passe.",
        )
    else:
        messages.success(
            request,
            "Si ce numéro est associé à un compte membre actif, un code à 6 chiffres vient d'être envoyé sur WhatsApp.",
        )
    return True


def _authenticate_with_trim_fallback(request, identifier, raw_password):
    user = authenticate(request, username=identifier, password=raw_password)
    if user is None and raw_password and raw_password.strip() and raw_password != raw_password.strip():
        user = authenticate(request, username=identifier, password=raw_password.strip())
    return user


@never_cache
def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.GET.get("reset") == "1":
        for key in ("login_identifier", "wa_otp_phone", "wa_otp_requested_at", "wa_otp_purpose"):
            request.session.pop(key, None)
        next_param = _safe_next_url(request, request.GET.get("next", ""))
        url = reverse("login")
        return redirect(f"{url}?next={next_param}" if next_param else url)

    next_url = _safe_next_url(request)

    if request.method == "POST":
        if "password" in request.POST and request.POST.get("step") != "password":
            form = PhoneAuthenticationForm(request, data=request.POST)
            if form.is_valid():
                auth_login(request, form.get_user())
                request.session.pop("login_identifier", None)
                request.session.pop("login_next", None)
                return redirect(next_url or reverse("dashboard"))
            pw_form = LoginPasswordForm()
            pw_form.add_error(None, "Numéro de téléphone ou mot de passe incorrect.")
            raw_ident = (request.POST.get("username") or request.POST.get("username_1") or "").strip()
            return render(
                request,
                "registration/login.html",
                {
                    "step": "password",
                    "form": pw_form,
                    "identifier": raw_ident,
                    "is_phone": bool(normalize_phone(raw_ident)),
                    "next": next_url,
                },
            )

        if request.POST.get("step") == "password":
            identifier = (request.session.get("login_identifier") or request.POST.get("identifier") or "").strip()
            if not identifier:
                messages.info(request, "Votre session a expiré. Veuillez ressaisir votre numéro de téléphone.")
                return redirect("login")
            password_form = LoginPasswordForm(request.POST)
            if password_form.is_valid():
                user = _authenticate_with_trim_fallback(request, identifier, password_form.cleaned_data["password"])
                if user is not None and user.is_active:
                    auth_login(request, user)
                    target = _safe_next_url(request) or reverse("dashboard")
                    for key in ("login_identifier", "login_next", "wa_otp_phone", "wa_otp_requested_at", "wa_otp_purpose"):
                        request.session.pop(key, None)
                    return redirect(target)
                password_form.add_error(None, "Numéro de téléphone ou mot de passe incorrect.")
            return render(
                request,
                "registration/login.html",
                {
                    "step": "password",
                    "form": password_form,
                    "identifier": identifier,
                    "is_phone": bool(normalize_phone(identifier)),
                    "next": next_url,
                },
            )

        id_form = LoginIdentifierForm(request.POST)
        if id_form.is_valid():
            identifier = id_form.cleaned_data["username"]
            if next_url:
                request.session["login_next"] = next_url
            member = find_member_by_phone(identifier)
            if _needs_first_login_otp(member):
                digits = normalize_phone(identifier)
                sent = _dispatch_whatsapp_otp(request, digits, member=member, first_login_notice=True)
                return redirect("whatsapp_otp_verify" if sent else "login")
            request.session["login_identifier"] = identifier
            return redirect(f"{reverse('login')}?etape=mot-de-passe")
        return render(request, "registration/login.html", {"step": "identifier", "form": id_form, "next": next_url})

    if request.GET.get("etape") == "mot-de-passe":
        identifier = request.session.get("login_identifier", "").strip()
        if not identifier:
            return redirect("login")
        return render(
            request,
            "registration/login.html",
            {
                "step": "password",
                "form": LoginPasswordForm(),
                "identifier": identifier,
                "is_phone": bool(normalize_phone(identifier)),
                "next": next_url,
            },
        )

    return render(request, "registration/login.html", {"step": "identifier", "form": LoginIdentifierForm(), "next": next_url})


@never_cache
def whatsapp_otp_request(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.method == "POST":
        if request.POST.get("resend") == "1":
            digits = request.session.get("wa_otp_phone", "")
            if not digits:
                return redirect("login")
            ok = _dispatch_whatsapp_otp(request, digits)
            return redirect("whatsapp_otp_verify" if ok else "login")
        if request.POST.get("from_login") == "1":
            digits = normalize_phone(request.session.get("login_identifier", ""))
            if not digits:
                messages.error(request, "Aucun numéro de téléphone valide n'est sélectionné.")
                return redirect("login")
            ok = _dispatch_whatsapp_otp(request, digits)
            return redirect("whatsapp_otp_verify" if ok else "login")
        form = WhatsAppOTPRequestForm(request.POST)
        if form.is_valid():
            ok = _dispatch_whatsapp_otp(request, form.cleaned_data["phone"])
            return redirect("whatsapp_otp_verify" if ok else "login")
        messages.error(request, "Saisissez un numéro de téléphone valide.")
        return redirect("login")
    return redirect("login")


@never_cache
def whatsapp_otp_verify(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    digits = request.session.get("wa_otp_phone", "")
    if not digits:
        return redirect("login")
    now = timezone.now()
    otp = WhatsAppOTP.objects.select_related("user").filter(
        phone=digits, used_at__isnull=True, expires_at__gt=now, attempts__lt=5
    ).order_by("-created").first()
    form = WhatsAppOTPVerifyForm(request.POST or None, user=otp.user if otp else None)
    if request.method == "POST" and form.is_valid():
        code = form.cleaned_data["code"]
        new_password = form.cleaned_data["new_password1"]
        if not otp or not check_password(code, otp.code_hash):
            if otp:
                WhatsAppOTP.objects.filter(pk=otp.pk).update(attempts=F("attempts") + 1)
            form.add_error(None, "Code invalide ou expiré. Vérifiez le code reçu sur WhatsApp ou demandez-en un nouveau.")
        else:
            with transaction.atomic():
                user = otp.user
                otp.used_at = now
                otp.save(update_fields=["used_at"])
                WhatsAppOTP.objects.filter(user=user, used_at__isnull=True).exclude(pk=otp.pk).update(expires_at=now)
                user.set_password(new_password)
                user.save(update_fields=["password"])
                target_obj = getattr(user, "member", None) or user
                audit(user, "auth.whatsapp_otp_verified", target_obj, purpose=otp.purpose)
            target = _safe_next_url(request) or reverse("dashboard")
            for key in ("wa_otp_phone", "wa_otp_requested_at", "wa_otp_purpose", "login_identifier", "login_next"):
                request.session.pop(key, None)
            auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(
                request,
                "Votre mot de passe a été enregistré et vous êtes connecté(e). Vous pouvez désormais vous connecter avec votre numéro de téléphone et ce mot de passe.",
            )
            return redirect(target)
    return render(
        request,
        "registration/whatsapp_otp_verify.html",
        {
            "form": form,
            "masked_phone": mask_phone(digits),
            "purpose": otp.purpose if otp else request.session.get("wa_otp_purpose", "first_login"),
        },
    )
