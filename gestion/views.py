import csv
from io import BytesIO
from datetime import date
from decimal import Decimal
from pathlib import Path
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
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
from .permissions import roles, can, FINANCE, ADMINISTRATION, PRESIDENT, SECRETARY, VICE
from .services import (total_due,balance,reconcile,repay_loan,reverse_entry,audit,aid_eligibility)
from .forms import AdmissionForm, PaymentForm, AidForm, LoanForm, StatusForm, ProfileForm, ReconcileForm, RepayForm, ReverseForm, DonationForm, FamilyEventForm
from .status_workflow import status_summary, submit_status_change
from .reports import financial_pdf, activity_pdf, financial_data, make_pdf, money, budget_pdf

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
        form.save()
        return redirect("admission_done")
    return render(request,"form.html",{"title":"Nous rejoindre","form":form,"public":True,
        "intro":"Droit d'adhésion : 15 €. Membre actif : 20 €/mois ou 240 €/an. Membre bénévole : sans cotisation mensuelle. Votre demande sera examinée selon les procédures de l'association."})

def admission_done(request):
    return render(request,"notice.html",{"title":"Demande reçue","message":"Le secrétariat examinera votre demande. L'envoi du formulaire ne constitue pas une admission."})

def privacy(request):
    return render(request,"privacy.html")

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
        context["status_info"]=status_summary(member)
        dues=member.dues.filter(period__year=year).prefetch_related("allocations")
        context.update(dues=dues,paid=sum((d.paid for d in dues),ZERO),outstanding=total_due(member,today),
            payments=member.payments.all().order_by("-created")[:15],aids=member.aids.all().order_by("-date")[:10],
            loans=member.loans.all().order_by("-date")[:10],changes=member.changes.all().order_by("-requested")[:10],
            notifications=member.notifications.order_by("-created")[:10],events=member.family_events.all()[:10])
    if context["finance"]:
        context.update(cash=balance(),finance_summary=financial_data(year),
            pending_payments=Payment.objects.filter(state="pending").count(),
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
    return member.active and (member.kind in (MemberType.ACTIVE,MemberType.VOLUNTEER) or member.dues.exists())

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
    kwargs={"member":member} if kind=="status" else {"instance":member} if kind=="profile" else {}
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
        audit(request.user,"member."+kind,obj)
        if kind in ("payment","donation"):
            messages.success(request,"Déclaration enregistrée, en attente de vérification par le trésorier. Aucun montant n’a encore été crédité.")
        else:
            messages.success(request,"Informations enregistrées. Les demandes sont soumises à validation.")
        return redirect("dashboard")
    return render(request,"form.html",{"title":title,"form":form,
        "external_payment":kind in ("payment","donation"),"payment_kind":kind,
        "intro":"Vous avez déjà réglé hors de demeyagestion ? Indiquez le montant, la date et le moyen de paiement. Le trésorier vérifiera les fonds avant de créditer votre compte. Aucun paiement ne sera débité ici." if kind in ("payment","donation") else ""})

@login_required
@never_cache
def member_card(request):
    m=own_member(request,True)
    return render(request,"card.html",{"member":m})

@login_required
@never_cache
def card_pdf(request):
    m=own_member(request,True)
    buf=BytesIO()
    c=canvas.Canvas(buf,pagesize=(86*mm,54*mm))
    c.setFillColor(colors.HexColor("#102b52"));c.rect(0,0,86*mm,54*mm,fill=1,stroke=0)
    c.setFillColor(colors.white);c.setFont("Helvetica-Bold",13);c.drawString(5*mm,45*mm,"ASSOCIATION DÈMÈYA")
    c.setFont("Helvetica",7);c.drawString(5*mm,39*mm,"Carte de membre  |  RNA W932013444")
    from django.conf import settings
    logo=settings.BASE_DIR / "static" / "logo.webp"
    if logo.exists():
        c.drawImage(ImageReader(str(logo)),72*mm,42*mm,11*mm,8.25*mm,mask="auto")
    offset=5
    if m.photo:
        try:
            with m.photo.open("rb") as source:
                portrait=ImageOps.fit(ImageOps.exif_transpose(Image.open(source)).convert("RGB"),(180,220))
                c.drawImage(ImageReader(portrait),5*mm,20*mm,12*mm,15*mm)
                offset=19
        except (OSError,ValueError):
            pass
    c.setFont("Helvetica-Bold",9);c.drawString(offset*mm,31*mm,(m.first_name+" "+m.last_name)[:25])
    c.setFont("Helvetica",8);c.drawString(offset*mm,25*mm,m.get_kind_display())
    c.setFont("Helvetica",6);c.drawString(5*mm,16*mm,m.code)
    c.drawString(5*mm,11*mm,"Adhésion : "+m.joined.strftime("%d/%m/%Y"))
    token=Signer(salt="member-card").sign(str(m.number))
    url=request.build_absolute_uri(reverse("verify_card",args=[token]))
    qr=qrcode.make(url); qbuf=BytesIO();qr.save(qbuf,format="PNG");qbuf.seek(0)
    c.drawImage(ImageReader(qbuf),61*mm,20*mm,21*mm,21*mm)
    c.setFillColor(colors.HexColor("#b81f36"));c.rect(0,0,86*mm,3*mm,fill=1,stroke=0)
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
    allocations=[["Échéance","Montant affecté"]]+[[str(a.due.period),money(a.amount)] for a in p.allocations.select_related("due")]
    return make_pdf("Attestation de don (non fiscale)" if p.purpose=="donation" else "Reçu de cotisation",[("Paiement confirmé",rows),("Affectation",allocations),
        ("Information","Ce document n'est pas un reçu fiscal ouvrant droit à une réduction d'impôt.")],f"recu-{p.pk}.pdf")

@login_required
@never_cache
def private_download(request,kind,pk):
    config={"payment":(Payment,"proof",FINANCE),"aid":(Aid,"proof",{PRESIDENT,SECRETARY}),
            "loan":(Loan,"agreement",FINANCE),"entry":(LedgerEntry,"proof",FINANCE),
            "portrait":(Member,"photo",ADMINISTRATION)}
    if kind not in config:
        raise Http404
    model,field,allowed=config[kind]
    obj=get_object_or_404(model,pk=pk)
    owner=obj.user_id if kind=="portrait" else getattr(getattr(obj,"member",None),"user_id",None)
    if kind=="entry":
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
