from decimal import Decimal
from django import forms
from django.utils import timezone
from .models import Admission, Payment, Aid, Loan, StatusChange, MemberType, Member, BankLine, LedgerEntry, Activity, FamilyEvent

class AdmissionForm(forms.ModelForm):
    consent = forms.BooleanField(required=True,label="J'ai lu les informations sur le traitement de mes données.")
    class Meta:
        model=Admission
        fields=["first_name","last_name","email","phone","kind","message","consent"]

class PaymentForm(forms.ModelForm):
    class Meta:
        model=Payment
        fields=["amount","date","method","reference","note","proof"]
        widgets={"date":forms.DateInput(attrs={"type":"date"},format="%Y-%m-%d")}
        labels={"amount":"Montant (€)","date":"Date du paiement","method":"Moyen de paiement",
            "reference":"Référence du règlement (facultative)","note":"Périodes ou précisions",
            "proof":"Justificatif (facultatif)"}
        help_texts={"reference":"Ex. référence du virement, numéro de chèque ou référence de transaction HelloAsso. Ne saisissez jamais votre numéro de carte ni votre code bancaire.",
                    "note":"Indiquez les mois concernés si utile. Le trésorier contrôle la réception ; l’affectation suit les échéances les plus anciennes.",
                    "proof":"PDF, JPG, PNG ou WebP, 10 Mo maximum. Masquez les informations bancaires inutiles."}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["method"].label="Moyen utilisé pour le règlement hors application"
    def clean_date(self):
        day=self.cleaned_data["date"]
        if day>timezone.localdate():
            raise forms.ValidationError("La date ne peut pas être future.")
        return day

class AidForm(forms.ModelForm):
    class Meta:
        model=Aid
        fields=["kind","amount_requested","note","proof"]
        labels={"kind":"Événement","amount_requested":"Montant demandé (€)","note":"Précisions utiles uniquement","proof":"Justificatif (si nécessaire)"}

class LoanForm(forms.ModelForm):
    class Meta:
        model=Loan
        fields=["requested","reason"]
        labels={"requested":"Montant demandé (€)","reason":"Motif"}

class StatusForm(forms.ModelForm):
    reason=forms.CharField(label="Motif de la demande",max_length=2000,widget=forms.Textarea)
    class Meta:
        model=StatusChange
        fields=["target","reason"]
        labels={"target":"Nouveau statut","reason":"Motif"}
    def __init__(self,*args,member,**kwargs):
        super().__init__(*args,**kwargs)
        self.member=member
        target=MemberType.VOLUNTEER if member.kind==MemberType.ACTIVE else MemberType.ACTIVE
        self.fields["target"].choices=[(target,target.label)]
    def clean_target(self):
        target=self.cleaned_data["target"]
        if {target,self.member.kind}!={MemberType.ACTIVE,MemberType.VOLUNTEER}:
            raise forms.ValidationError("Changement de statut incompatible.")
        return target

class ProfileForm(forms.ModelForm):
    class Meta:
        model=Member
        fields=["phone","photo"]

class ReconcileForm(forms.Form):
    line=forms.ModelChoiceField(queryset=BankLine.objects.none(),label="Ligne bancaire non rapprochée")
    entry=forms.ModelChoiceField(queryset=LedgerEntry.objects.none(),label="Écriture non rapprochée")
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["line"].queryset=BankLine.objects.filter(entry__isnull=True).order_by("-date")
        self.fields["entry"].queryset=LedgerEntry.objects.filter(bankline__isnull=True).order_by("-date")

class RepayForm(forms.Form):
    amount=forms.DecimalField(label="Montant (€)",min_value=Decimal('0.01'),max_digits=11,decimal_places=2)
    date=forms.DateField(initial=timezone.localdate,widget=forms.DateInput(attrs={"type":"date"},format="%Y-%m-%d"))
    label=forms.CharField(label="Référence / libellé",max_length=250)

class ReverseForm(forms.Form):
    reason=forms.CharField(label="Motif de la contrepassation",max_length=250)

class DonationForm(PaymentForm):
    class Meta(PaymentForm.Meta):
        fields=PaymentForm.Meta.fields+["activity"]
        labels={**PaymentForm.Meta.labels,"activity":"Campagne soutenue (facultatif)"}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.instance.purpose="donation"
        self.fields["activity"].queryset=Activity.objects.filter(published=True)

class FamilyEventForm(forms.ModelForm):
    class Meta:
        model=FamilyEvent
        fields=["kind","date","note"]
        widgets={"date":forms.DateInput(attrs={"type":"date"},format="%Y-%m-%d")}
        labels={"kind":"Événement","date":"Date","note":"Précisions utiles uniquement"}
