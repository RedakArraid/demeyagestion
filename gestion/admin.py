from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.admin import AdminSite
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.db.models import Sum
from django.forms import ModelForm
from django.urls import reverse
from django.utils.html import format_html
from django.utils import timezone
from .models import *
from .permissions import *
from .services import (audit, generate_dues, validate_payment, refuse_payment, approve_aid,
    disburse_aid, approve_loan, disburse_loan, approve_status, approve_admission, open_year, balance)

class GestionSite(AdminSite):
    site_header="DÈMÈYA | Gestion associative"
    site_title="demeyagestion"
    index_title="Administration"
    def has_permission(self, request):
        return request.user.is_active and request.user.is_staff and bool(roles(request.user))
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
    search_fields=("first_name","last_name","user__email")
    readonly_fields=("code","initial_kind","status_since")
    actions=("build_dues","reset_access")
    def get_readonly_fields(self,request,obj=None):
        fields=list(super().get_readonly_fields(request,obj))
        if obj:
            fields+=["user","kind","joined"]
        return fields
    def save_model(self,request,obj,form,change):
        if not change:
            obj.initial_kind=obj.kind
            obj.status_since=obj.joined
        super().save_model(request,obj,form,change)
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
    list_display=("first_name","last_name","kind","decision","created")
    list_filter=("decision","kind")
    readonly_fields=("first_name","last_name","email","phone","kind","message","consent","created","decision","member")
    actions=("approve","refuse")
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None):
        return super().has_change_permission(request,obj) and (obj is None or obj.decision=="pending")
    @admin.action(description="Admettre les candidats (référence de décision obligatoire)")
    def approve(self,request,queryset):
        self.run_action(request,queryset,approve_admission)
    @admin.action(description="Refuser les candidatures")
    def refuse(self,request,queryset):
        for obj in queryset.filter(decision="pending"):
            if not obj.decision_reference:
                self.message_user(request,"Référence de décision requise.",level=messages.ERROR)
                continue
            obj.decision="refused";obj.save(update_fields=["decision"]);audit(request.user,"admission.refused",obj)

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
    list_display=("member","purpose","amount","date","method","state","reference")
    list_filter=("state","purpose","method","date")
    search_fields=("member__last_name","reference")
    readonly_fields=("state","created","reviewed_at","reviewed_by","download")
    actions=("approve","refuse")
    def get_readonly_fields(self,request,obj=None):
        return tuple(self.readonly_fields)+(("member","purpose","activity","amount","date","method","reference","note","proof") if obj else ())
    def has_change_permission(self,request,obj=None):
        return super().has_change_permission(request,obj) and (obj is None or obj.state=="pending")
    @admin.display(description="Justificatif sécurisé")
    def download(self,obj):
        return format_html('<a href="{}">Télécharger</a>',reverse("private_download",args=["payment",obj.pk])) if obj.pk and obj.proof else "—"
    @admin.action(description="Valider : réception des fonds vérifiée")
    def approve(self,request,queryset): self.run_action(request,queryset,validate_payment)
    @admin.action(description="Refuser les déclarations")
    def refuse(self,request,queryset): self.run_action(request,queryset,refuse_payment)

@admin.register(Allocation,site=site)
class AllocationAdmin(ReadOnlyAdmin):
    view_roles=FINANCE
    list_display=("payment","due","amount")

@admin.register(StatusChange,site=site)
class StatusAdmin(RoleAdmin):
    view_roles=ADMINISTRATION|FINANCE
    edit_roles={PRESIDENT}
    list_display=("member","previous","target","decision","effective")
    list_filter=("decision","target")
    readonly_fields=("member","previous","target","reason","requested","effective","decision")
    actions=("approve","refuse")
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None):
        return super().has_change_permission(request,obj) and (obj is None or obj.decision=="pending")
    @admin.action(description="Appliquer après décision du bureau")
    def approve(self,request,queryset): self.run_action(request,queryset,approve_status)
    @admin.action(description="Refuser après décision du bureau")
    def refuse(self,request,queryset):
        for obj in queryset.filter(decision="pending"):
            if not obj.decision_reference:
                self.message_user(request,"Référence de décision requise.",level=messages.ERROR);continue
            obj.decision="refused";obj.save(update_fields=["decision"]);audit(request.user,"status.refused",obj)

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
    list_display=("role","member","start","end","reference")
    def has_add_permission(self,request):
        return request.user.is_superuser
    def has_change_permission(self,request,obj=None):
        return request.user.is_superuser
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
