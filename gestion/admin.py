from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.admin import AdminSite
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.db.models import Sum
from django.forms import ModelForm
from urllib.parse import urlencode
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.crypto import get_random_string
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from .models import *
from .permissions import *
from .forms import MemberAddForm, MemberChangeForm, AdmissionReviewForm
from .whatsapp import whatsapp_contact_url
from .services import (audit, generate_dues, validate_payment, refuse_payment, validate_public_donation,
    refuse_public_donation, approve_aid, disburse_aid, approve_loan, disburse_loan, approve_status,
    approve_admission, refuse_admission, open_year, balance)

class GestionSite(AdminSite):
    site_header="DÈMÈYA | Gestion associative"
    site_title="DÈMÈYA"
    index_title="Administration"
    def has_permission(self, request):
        return request.user.is_active and request.user.is_staff and bool(roles(request.user))
    def login(self, request, extra_context=None):
        candidate=(request.GET.get("next") or "").strip()
        safe_next=candidate if (candidate and url_has_allowed_host_and_scheme(candidate,allowed_hosts={request.get_host()},require_https=request.is_secure())) else reverse("admin:index")
        if request.user.is_authenticated:
            return HttpResponseRedirect(safe_next if self.has_permission(request) else reverse("dashboard"))
        return HttpResponseRedirect(f"{reverse('login')}?{urlencode({'next': safe_next})}")
site=GestionSite(name="admin")
site.register(get_user_model(),UserAdmin)

class RoleAdmin(admin.ModelAdmin):
    view_roles={PRESIDENT}
    edit_roles={PRESIDENT}
    list_per_page=50
    def has_module_permission(self,request):
        return can(request.user,self.view_roles|self.edit_roles)
    def has_view_permission(self,request,obj=None):
        return can(request.user,self.view_roles|self.edit_roles)
    def has_add_permission(self,request):
        return can(request.user,self.edit_roles)
    def has_change_permission(self,request,obj=None):
        return can(request.user,self.edit_roles)
    def has_delete_permission(self,request,obj=None):
        return False
    def save_model(self,request,obj,form,change):
        super().save_model(request,obj,form,change)
        audit(request.user,"admin.update" if change else "admin.create",obj)
    def run_action(self,request,queryset,fn):
        done=0
        for pk in queryset.values_list("pk",flat=True):
            try:
                fn(pk,request.user)
                done+=1
            except ValidationError as exc:
                self.message_user(request,f"#{pk} : {' ; '.join(exc.messages)}",level=messages.ERROR)
        self.message_user(request,f"{done} opération(s) réalisée(s).",level=messages.INFO)

class ReadOnlyAdmin(RoleAdmin):
    edit_roles=set()
    def has_add_permission(self,request):
        return False
    def has_change_permission(self,request,obj=None):
        return False

@admin.register(Member,site=site)
class MemberAdmin(RoleAdmin):
    view_roles=ADMINISTRATION|FINANCE|{VICE}
    edit_roles=ADMINISTRATION
    list_display=("last_name","first_name","kind","joined","active","code")
    list_filter=("kind","active")
    search_fields=("first_name","last_name","matricule","user__email")
    readonly_fields=("code","initial_kind","status_since")
    actions=("build_dues","reset_access")
    def get_form(self,request,obj=None,change=False,**kwargs):
        kwargs["form"]=MemberAddForm if obj is None else MemberChangeForm
        return super().get_form(request,obj=obj,change=change,**kwargs)
    def get_fields(self,request,obj=None):
        if obj is None:
            return ("first_name","last_name","phone","email","kind","joined","matricule","related_member","photo","generate_current_dues")
        return ("user","code","matricule","first_name","last_name","kind","initial_kind","joined","status_since","active","left_on","phone","related_member","photo")
    def get_readonly_fields(self,request,obj=None):
        if obj is None:
            return ()
        return tuple(super().get_readonly_fields(request,obj))+("user","kind","joined")
    def save_model(self,request,obj,form,change):
        with transaction.atomic():
            if not change:
                User=get_user_model()
                email=(form.cleaned_data.get("email") or "").strip()
                u=User(
                    username="dem-"+get_random_string(20).lower(),
                    email=email,
                    first_name=obj.first_name,
                    last_name=obj.last_name,
                    is_active=True,
                )
                u.set_unusable_password()
                u.save()
                obj.user=u
                obj.initial_kind=obj.kind
                obj.status_since=obj.joined
                obj.active=True
            super().save_model(request,obj,form,change)
            if not change:
                if form.cleaned_data.get("generate_current_dues"):
                    try:
                        generate_dues(obj,obj.joined.year)
                    except ValidationError as exc:
                        self.message_user(request,f"Adhérent créé, échéances non générées : {' ; '.join(exc.messages)}",level=messages.WARNING)
                if obj.phone:
                    self.message_user(request,"Compte prêt : l'adhérent peut activer son accès dès maintenant sur /connexion/ en saisissant son numéro de téléphone (code OTP WhatsApp).",level=messages.INFO)
    @admin.action(description="Générer les échéances de l'exercice courant")
    def build_dues(self,request,queryset):
        self.run_action(request,queryset,lambda pk,actor:generate_dues(Member.objects.get(pk=pk),timezone.localdate().year))
    @admin.action(description="Envoyer les liens de création / réinitialisation de mot de passe")
    def reset_access(self,request,queryset):
        if not can(request.user,ADMINISTRATION):
            raise PermissionDenied
        for member in queryset.select_related("user"):
            form=PasswordResetForm({"email":member.user.email})
            if form.is_valid() and member.user.email:
                form.save(request=request,use_https=request.is_secure())
        self.message_user(request,"Demandes de réinitialisation transmises au service e-mail.")

@admin.register(Admission,site=site)
class AdmissionAdmin(RoleAdmin):
    view_roles=ADMINISTRATION|{VICE}
    edit_roles=ADMINISTRATION
    form=AdmissionReviewForm
    list_display=("first_name","last_name","phone","email","kind","decision","created")
    list_filter=("decision","kind")
    search_fields=("first_name","last_name","email","phone")
    readonly_fields=("first_name","last_name","email","kind","message","consent","created","decision","member")
    actions=("approve","refuse")
    def get_readonly_fields(self,request,obj=None):
        fields=tuple(super().get_readonly_fields(request,obj))
        if obj and obj.decision!="pending":
            return fields+("phone","decision_reference")
        return fields
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None):
        return super().has_change_permission(request,obj) and (obj is None or obj.decision=="pending")
    @admin.action(description="Admettre les candidats (référence de décision obligatoire)")
    def approve(self,request,queryset):
        self.run_action(request,queryset,approve_admission)
    @admin.action(description="Refuser les candidatures")
    def refuse(self,request,queryset):
        self.run_action(request,queryset,refuse_admission)
    def response_change(self,request,obj):
        if "_approve_admission" in request.POST:
            try:
                member=approve_admission(obj.pk,request.user)
            except (ValidationError,PermissionDenied) as exc:
                msg=" ; ".join(exc.messages) if isinstance(exc,ValidationError) else "Action non autorisée."
                self.message_user(request,msg,level=messages.ERROR)
                return HttpResponseRedirect(reverse("admin:gestion_admission_change",args=[obj.pk]))
            if member.phone:
                wa_url=whatsapp_contact_url(
                    member.phone,
                    f"Bonjour {member.first_name}, votre adhésion à l'association DÈMÈYA est validée ! Vous pouvez activer votre espace membre avec votre numéro de téléphone sur https://associationdemeya.com/connexion/",
                )
                if wa_url:
                    self.message_user(
                        request,
                        format_html(
                            'Adhésion validée pour <strong>{}</strong> (compte prêt et échéances générées). <a href="{}" target="_blank" rel="noopener noreferrer">Prévenir sur WhatsApp →</a>',
                            member,
                            wa_url,
                        ),
                        level=messages.SUCCESS,
                    )
                else:
                    self.message_user(request,f"Adhésion validée pour {member} (compte prêt et échéances générées).",level=messages.SUCCESS)
            else:
                self.message_user(request,f"Adhésion validée pour {member} (compte prêt et échéances générées).",level=messages.SUCCESS)
            return HttpResponseRedirect(reverse("admin:gestion_admission_changelist"))
        if "_refuse_admission" in request.POST:
            try:
                refuse_admission(obj.pk,request.user)
            except (ValidationError,PermissionDenied) as exc:
                msg=" ; ".join(exc.messages) if isinstance(exc,ValidationError) else "Action non autorisée."
                self.message_user(request,msg,level=messages.ERROR)
                return HttpResponseRedirect(reverse("admin:gestion_admission_change",args=[obj.pk]))
            self.message_user(request,"Candidature refusée.",level=messages.INFO)
            return HttpResponseRedirect(reverse("admin:gestion_admission_changelist"))
        return super().response_change(request,obj)

@admin.register(Policy,site=site)
class PolicyAdmin(RoleAdmin):
    view_roles=FINANCE|ADMINISTRATION
    list_display=("year","monthly","admission_fee","allocation_base","activity_share","reserve_floor","annual_aid_cap")
    def has_change_permission(self,request,obj=None):
        return super().has_change_permission(request,obj) and (obj is None or not Due.objects.filter(period__year=obj.year).exists())

@admin.register(Due,site=site)
class DueAdmin(ReadOnlyAdmin):
    view_roles=FINANCE|ADMINISTRATION
    list_display=("member","period","kind","amount","paid","outstanding","deadline")
    list_filter=("kind","period")
    search_fields=("member__last_name","member__first_name")

@admin.register(Payment,site=site)
class PaymentAdmin(RoleAdmin):
    view_roles=FINANCE
    edit_roles=FINANCE
    list_display=("member","purpose","loan","amount","date","method","state","reference")
    list_filter=("state","purpose","method","date")
    search_fields=("member__last_name","reference")
    readonly_fields=("state","created","reviewed_at","reviewed_by","download")
    actions=("approve","refuse")
    def get_readonly_fields(self,request,obj=None):
        extra=("member","purpose","activity","amount","date","method","reference","note","proof","target_dues")
        if obj and (obj.state!="pending" or obj.purpose!="loan"):
            extra=extra+("loan",)
        return tuple(self.readonly_fields)+(extra if obj else ())
    def formfield_for_foreignkey(self,db_field,request,**kwargs):
        if db_field.name=="loan" and request.resolver_match and request.resolver_match.kwargs.get("object_id"):
            try:
                p=Payment.objects.get(pk=request.resolver_match.kwargs["object_id"])
                kwargs["queryset"]=Loan.objects.filter(member=p.member,state="paid")
            except Payment.DoesNotExist:
                pass
        return super().formfield_for_foreignkey(db_field,request,**kwargs)
    def has_change_permission(self,request,obj=None):
        return super().has_change_permission(request,obj) and (obj is None or obj.state=="pending")
    @admin.display(description="Justificatif sécurisé")
    def download(self,obj):
        return format_html('<a href="{}">Télécharger</a>',reverse("private_download",args=["payment",obj.pk])) if obj.pk and obj.proof else "—"
    @admin.action(description="Valider : réception des fonds vérifiée")
    def approve(self,request,queryset): self.run_action(request,queryset,validate_payment)
    @admin.action(description="Refuser les déclarations")
    def refuse(self,request,queryset): self.run_action(request,queryset,refuse_payment)
    def response_change(self,request,obj):
        if "_validate_payment" in request.POST:
            try:
                validate_payment(obj.pk,request.user)
            except (ValidationError,PermissionDenied) as exc:
                msg=" ; ".join(exc.messages) if isinstance(exc,ValidationError) else "Action non autorisée."
                self.message_user(request,msg,level=messages.ERROR)
                return HttpResponseRedirect(reverse("admin:gestion_payment_change",args=[obj.pk]))
            self.message_user(request,f"Paiement de {obj.amount:.2f} € validé pour {obj.member}.",level=messages.SUCCESS)
            return HttpResponseRedirect(reverse("admin:gestion_payment_changelist"))
        if "_refuse_payment" in request.POST:
            try:
                refuse_payment(obj.pk,request.user)
            except (ValidationError,PermissionDenied) as exc:
                msg=" ; ".join(exc.messages) if isinstance(exc,ValidationError) else "Action non autorisée."
                self.message_user(request,msg,level=messages.ERROR)
                return HttpResponseRedirect(reverse("admin:gestion_payment_change",args=[obj.pk]))
            self.message_user(request,"Déclaration refusée.",level=messages.INFO)
            return HttpResponseRedirect(reverse("admin:gestion_payment_changelist"))
        return super().response_change(request,obj)

@admin.register(Allocation,site=site)
class AllocationAdmin(ReadOnlyAdmin):
    view_roles=FINANCE
    list_display=("payment","due","amount")

@admin.register(StatusChange,site=site)
class StatusAdmin(ReadOnlyAdmin):
    view_roles=BOARD
    list_display=("member","previous","target","origin","decision","effective","workflow")
    list_filter=("decision","target","origin")
    readonly_fields=("workflow",)
    @admin.display(description="Dossier")
    def workflow(self,obj):
        return format_html('<a href="{}">Ouvrir le dossier et les votes</a>',reverse("status_case",args=[obj.pk]))

@admin.register(ContributionReminder,site=site)
class ContributionReminderAdmin(ReadOnlyAdmin):
    view_roles=BOARD
    list_display=("member","sent_on","reference","recorded_by")

@admin.register(Aid,site=site)
class AidAdmin(RoleAdmin):
    view_roles={PRESIDENT,SECRETARY,TREASURER}
    edit_roles={PRESIDENT,TREASURER}
    list_display=("member","kind","date","amount_requested","approved_amount","state")
    list_filter=("state","kind")
    actions=("approve","disburse","refuse")
    readonly_fields=("member","kind","date","amount_requested","note","proof","state","download")
    def get_fields(self,request,obj=None):
        fields=super().get_fields(request,obj)
        if not can(request.user,{PRESIDENT,SECRETARY}):
            return [f for f in fields if f not in ("note","proof","download")]
        return fields
    def get_readonly_fields(self,request,obj=None):
        r=list(self.readonly_fields)
        if not can(request.user,{PRESIDENT}) or (obj and obj.state!="pending"):
            r+=["approved_amount","decision_reference","exceptional"]
        return r
    def has_add_permission(self,request): return False
    @admin.display(description="Justificatif")
    def download(self,obj):
        return format_html('<a href="{}">Télécharger</a>',reverse("private_download",args=["aid",obj.pk])) if obj.pk and obj.proof else "—"
    @admin.action(description="Approuver après vote")
    def approve(self,request,queryset):
        if not can(request.user,{PRESIDENT}): raise PermissionDenied
        self.run_action(request,queryset,approve_aid)
    @admin.action(description="Enregistrer le versement effectué")
    def disburse(self,request,queryset): self.run_action(request,queryset,disburse_aid)
    @admin.action(description="Refuser après décision")
    def refuse(self,request,queryset):
        if not can(request.user,{PRESIDENT}): raise PermissionDenied
        for obj in queryset.filter(state="pending"):
            if not obj.decision_reference:
                self.message_user(request,"Référence de décision requise.",level=messages.ERROR);continue
            obj.state="refused";obj.save(update_fields=["state"]);audit(request.user,"aid.refused",obj)

class InstallmentInline(admin.TabularInline):
    model=LoanInstallment
    extra=1
    def has_add_permission(self,request,obj=None):
        return can(request.user,{PRESIDENT}) and (obj is None or obj.state=="pending")
    def has_change_permission(self,request,obj=None):
        return can(request.user,{PRESIDENT}) and (obj is None or obj.state=="pending")
    def has_delete_permission(self,request,obj=None): return self.has_change_permission(request,obj)
    def has_view_permission(self,request,obj=None): return can(request.user,FINANCE)

@admin.register(Loan,site=site)
class LoanAdmin(RoleAdmin):
    view_roles=FINANCE
    edit_roles=FINANCE
    list_display=("member","requested","approved_amount","outstanding","state","repayment")
    list_filter=("state",)
    inlines=[InstallmentInline]
    readonly_fields=("member","requested","reason","date","state","repayment","download")
    actions=("approve","disburse","refuse")
    def get_readonly_fields(self,request,obj=None):
        r=list(self.readonly_fields)
        if not can(request.user,{PRESIDENT}) or (obj and obj.state!="pending"):
            r+=["approved_amount","decision_reference","agreement"]
        return r
    def has_add_permission(self,request): return False
    @admin.display(description="Rembourser")
    def repayment(self,obj):
        return format_html('<a href="{}">Enregistrer</a>',reverse("repay",args=[obj.pk])) if obj.pk and obj.state=="paid" else "—"
    @admin.display(description="Convention")
    def download(self,obj):
        return format_html('<a href="{}">Télécharger</a>',reverse("private_download",args=["loan",obj.pk])) if obj.pk and obj.agreement else "—"
    @admin.action(description="Approuver avec convention et échéancier")
    def approve(self,request,queryset):
        if not can(request.user,{PRESIDENT}): raise PermissionDenied
        self.run_action(request,queryset,approve_loan)
    @admin.action(description="Enregistrer le décaissement effectué")
    def disburse(self,request,queryset): self.run_action(request,queryset,disburse_loan)
    @admin.action(description="Refuser après décision")
    def refuse(self,request,queryset):
        if not can(request.user,{PRESIDENT}): raise PermissionDenied
        for obj in queryset.filter(state="pending"):
            if not obj.decision_reference:
                self.message_user(request,"Référence de décision requise.",level=messages.ERROR);continue
            obj.state="refused";obj.save(update_fields=["state"]);audit(request.user,"loan.refused",obj)

class LedgerForm(ModelForm):
    class Meta:
        model=LedgerEntry
        fields=["date","direction","category","amount","label","member","activity","proof"]
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["category"].choices=[(k,v) for k,v in LedgerEntry.CATEGORIES if k not in {"dues","aid","loan_in","loan_out","reversal"}]
    def clean(self):
        data=super().clean()
        if data.get("date"):
            open_year(data["date"])
        return data

@admin.register(LedgerEntry,site=site)
class LedgerAdmin(RoleAdmin):
    view_roles=FINANCE
    edit_roles=FINANCE
    form=LedgerForm
    fields=("date","direction","category","amount","label","member","activity","proof","recorded_by","payment","aid","loan","reverses","download","correction")
    list_display=("date","direction","category","amount","label","download","correction")
    list_filter=("direction","category","date")
    search_fields=("label",)
    readonly_fields=("recorded_by","payment","aid","loan","reverses","download","correction")
    def get_readonly_fields(self,request,obj=None):
        return self.fields if obj else self.readonly_fields
    def has_change_permission(self,request,obj=None):
        return obj is None and can(request.user,FINANCE)
    def save_model(self,request,obj,form,change):
        if change: raise PermissionDenied
        obj.recorded_by=request.user
        open_year(obj.date)
        super().save_model(request,obj,form,change)
    @admin.display(description="Justificatif")
    def download(self,obj):
        return format_html('<a href="{}">Télécharger</a>',reverse("private_download",args=["entry",obj.pk])) if obj.pk and obj.proof else "—"
    @admin.display(description="Correction")
    def correction(self,obj):
        return format_html('<a href="{}">Contrepasser</a>',reverse("reverse",args=[obj.pk])) if obj.pk and not obj.payment_id and obj.category not in {"dues","aid","loan_in","loan_out","reversal"} else "—"

@admin.register(BankLine,site=site)
class BankAdmin(RoleAdmin):
    view_roles=FINANCE
    edit_roles=FINANCE
    readonly_fields=("entry","reconciled_at","reconciled_by")
    list_display=("date","label","amount","reference","entry")
    def has_change_permission(self,request,obj=None):
        return super().has_change_permission(request,obj) and (obj is None or not obj.entry_id)

@admin.register(Activity,site=site)
class ActivityAdmin(RoleAdmin):
    view_roles=OFFICERS
    edit_roles=PUBLICATION|{SECRETARY}
    list_display=("title","date","category","budget","published","completed","beneficiaries")
    list_filter=("published","completed","category")
    search_fields=("title",)
    def get_readonly_fields(self,request,obj=None):
        fields=[]
        if not can(request.user,PUBLICATION): fields.append("published")
        if not can(request.user,{PRESIDENT,SECRETARY}): fields.extend(["budget","beneficiaries"])
        return fields

@admin.register(ActivityPhoto,site=site)
class ActivityPhotoAdmin(RoleAdmin):
    view_roles=PUBLICATION
    edit_roles=PUBLICATION
    list_display=("activity","caption","consent_confirmed")

@admin.register(Attendance,site=site)
class AttendanceAdmin(RoleAdmin):
    view_roles=ADMINISTRATION|{VICE}
    edit_roles=ADMINISTRATION
    list_display=("activity","member","present")
    list_filter=("present","activity")

@admin.register(Meeting,site=site)
class MeetingAdmin(RoleAdmin):
    view_roles=ADMINISTRATION|{VICE}
    edit_roles=ADMINISTRATION
    list_display=("title","date","kind","invitation_date")
    list_filter=("kind",)

@admin.register(MeetingAttendance,site=site)
class MeetingAttendanceAdmin(RoleAdmin):
    view_roles=ADMINISTRATION|{VICE}
    edit_roles=ADMINISTRATION
    list_display=("meeting","member","present","proxy_to")

@admin.register(Resolution,site=site)
class ResolutionAdmin(RoleAdmin):
    view_roles=ADMINISTRATION|{VICE}
    edit_roles=ADMINISTRATION
    list_display=("meeting","title","for_votes","against_votes","abstentions","outcome")

@admin.register(Mandate,site=site)
class MandateAdmin(RoleAdmin):
    view_roles=ADMINISTRATION|{VICE}
    edit_roles={PRESIDENT}
    list_display=("role","member","start","end","terminated_on","reference")
    readonly_fields=("terminated_on",)
    def has_add_permission(self,request):
        return request.user.is_superuser
    def has_change_permission(self,request,obj=None):
        return request.user.is_superuser and (obj is None or obj.terminated_on is None)
    def save_model(self,request,obj,form,change):
        super().save_model(request,obj,form,change)
        user=obj.member.user
        if not user.is_staff:
            user.is_staff=True
            user.save(update_fields=["is_staff"])

@admin.register(Audit,site=site)
class AuditAdmin(ReadOnlyAdmin):
    view_roles={PRESIDENT}
    list_display=("created","actor","action","object_type","object_id")
    list_filter=("action","object_type")

class CloseForm(ModelForm):
    class Meta:
        model=FiscalClose
        fields=["year","reference"]
    def clean_year(self):
        year=self.cleaned_data["year"]
        if year >= timezone.localdate().year or not Policy.objects.filter(year=year).exists():
            raise ValidationError("Exercice achevé et paramétré requis.")
        return year

@admin.register(FiscalClose,site=site)
class CloseAdmin(RoleAdmin):
    form=CloseForm
    view_roles=FINANCE
    readonly_fields=("actor","date")
    list_display=("year","date","actor","reference")
    def has_change_permission(self,request,obj=None): return obj is None and can(request.user,{PRESIDENT})
    def save_model(self,request,obj,form,change):
        if change: raise PermissionDenied
        obj.actor=request.user
        super().save_model(request,obj,form,change)

site.register(Notification, type("NotificationAdmin",(ReadOnlyAdmin,),{"view_roles":{PRESIDENT},"list_display":("member","message","created","read")}))

@admin.register(FamilyEvent,site=site)
class FamilyEventAdmin(RoleAdmin):
    view_roles=ADMINISTRATION
    edit_roles=ADMINISTRATION
    list_display=("member","kind","date","state","created")
    list_filter=("kind","state")
    readonly_fields=("member","kind","date","note","created")
    def has_add_permission(self,request):
        return False

@admin.register(PublicDocument,site=site)
class PublicDocumentAdmin(RoleAdmin):
    view_roles=ADMINISTRATION
    edit_roles=ADMINISTRATION
    list_display=("title","published","reviewed_for_publication","updated")

@admin.register(BudgetLine,site=site)
class BudgetLineAdmin(RoleAdmin):
    view_roles=FINANCE
    edit_roles=FINANCE
    list_display=("year","category","direction","amount","decision_reference")
    list_filter=("year","direction")
    def has_change_permission(self,request,obj=None):
        return super().has_change_permission(request,obj) and (obj is None or not FiscalClose.objects.filter(year=obj.year).exists())

@admin.register(WhatsAppOTP,site=site)
class WhatsAppOTPAdmin(ReadOnlyAdmin):
    view_roles={PRESIDENT}
    fields=("user","phone","purpose","created","expires_at","attempts","used_at")
    list_display=("user","phone","purpose","created","expires_at","attempts","used_at")
    list_filter=("purpose",)

@admin.register(PublicDonation,site=site)
class PublicDonationAdmin(RoleAdmin):
    view_roles=FINANCE
    edit_roles=FINANCE
    list_display=("first_name","last_name","amount","status_kind","method","activity","state","created")
    list_filter=("state","status_kind","method","activity","created")
    search_fields=("first_name","last_name","email","phone","reference")
    readonly_fields=("state","created","reviewed_at","reviewed_by","entry","download")
    actions=("approve","refuse")
    def get_readonly_fields(self,request,obj=None):
        return tuple(self.readonly_fields)+(("first_name","last_name","email","phone","amount","activity","status_kind","method","reference","message","proof","consent") if obj else ())
    def has_change_permission(self,request,obj=None):
        return super().has_change_permission(request,obj) and (obj is None or obj.state=="pending")
    @admin.display(description="Justificatif sécurisé")
    def download(self,obj):
        return format_html('<a href="{}">Télécharger</a>',reverse("private_download",args=["donation",obj.pk])) if obj.pk and obj.proof else "—"
    @admin.action(description="Valider : don reçu et comptabilisé")
    def approve(self,request,queryset): self.run_action(request,queryset,validate_public_donation)
    @admin.action(description="Refuser les dons sélectionnés")
    def refuse(self,request,queryset): self.run_action(request,queryset,refuse_public_donation)
    def response_change(self,request,obj):
        if "_validate_public_donation" in request.POST:
            try:
                validate_public_donation(obj.pk,request.user)
            except (ValidationError,PermissionDenied) as exc:
                msg=" ; ".join(exc.messages) if isinstance(exc,ValidationError) else "Action non autorisée."
                self.message_user(request,msg,level=messages.ERROR)
                return HttpResponseRedirect(reverse("admin:gestion_publicdonation_change",args=[obj.pk]))
            self.message_user(request,f"Don public de {obj.amount:.2f} € validé.",level=messages.SUCCESS)
            return HttpResponseRedirect(reverse("admin:gestion_publicdonation_changelist"))
        if "_refuse_public_donation" in request.POST:
            try:
                refuse_public_donation(obj.pk,request.user)
            except (ValidationError,PermissionDenied) as exc:
                msg=" ; ".join(exc.messages) if isinstance(exc,ValidationError) else "Action non autorisée."
                self.message_user(request,msg,level=messages.ERROR)
                return HttpResponseRedirect(reverse("admin:gestion_publicdonation_change",args=[obj.pk]))
            self.message_user(request,"Don public refusé.",level=messages.INFO)
            return HttpResponseRedirect(reverse("admin:gestion_publicdonation_changelist"))
        return super().response_change(request,obj)
