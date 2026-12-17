from decimal import Decimal
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils import timezone
from .models import Admission, Due, Payment, PublicDonation, Aid, Loan, StatusChange, MemberType, Member, BankLine, LedgerEntry, Activity, FamilyEvent, ZERO
from .whatsapp import COUNTRY_CODES, combine_phone, find_member_by_phone, normalize_phone, split_phone


class PhoneSplitWidget(forms.MultiWidget):
    """Sélecteur d'indicatif pays (+33 par défaut) + champ numéro de téléphone."""

    def __init__(self, allow_identifier=False, attrs=None):
        self.allow_identifier = allow_identifier
        num_attrs = {
            "type": "text" if allow_identifier else "tel",
            "autocomplete": "username" if allow_identifier else "tel-national",
            "class": "phone-num",
            "placeholder": "06 52 68 98 95",
        }
        widgets = [
            forms.Select(choices=COUNTRY_CODES, attrs={"class": "phone-cc", "aria-label": "Indicatif pays"}),
            forms.TextInput(attrs=num_attrs),
        ]
        super().__init__(widgets, attrs=attrs)

    def decompress(self, value):
        if not value:
            return ["33", ""]
        text = str(value).strip()
        if self.allow_identifier and (any(ch.isalpha() for ch in text) or "@" in text):
            return ["33", text]
        return list(split_phone(text))

    def value_from_datadict(self, data, files, name):
        if f"{name}_0" in data or f"{name}_1" in data:
            return [data.get(f"{name}_0") or "33", data.get(f"{name}_1", "")]
        if name in data:
            val = str(data.get(name, "") or "").strip()
            if not val:
                return ["33", ""]
            if self.allow_identifier and (any(ch.isalpha() for ch in val) or "@" in val):
                return ["33", val]
            return list(split_phone(val))
        return ["33", ""]


class PhoneNumberField(forms.MultiValueField):
    """Champ téléphone avec indicatif pays (+33 par défaut)."""

    def __init__(self, *, return_digits=False, **kwargs):
        self.return_digits = return_digits
        fields = (
            forms.ChoiceField(choices=COUNTRY_CODES, initial="33", required=False),
            forms.CharField(max_length=30, required=False),
        )
        kwargs.setdefault("widget", PhoneSplitWidget())
        kwargs.setdefault("require_all_fields", False)
        super().__init__(fields=fields, **kwargs)

    def compress(self, data_list):
        if not data_list:
            if self.required:
                raise ValidationError("Saisissez votre numéro de téléphone.")
            return ""
        cc = (data_list[0] or "33").strip()
        raw = (data_list[1] or "").strip()
        if not raw:
            if self.required:
                raise ValidationError("Saisissez votre numéro de téléphone.")
            return ""
        digits = combine_phone(cc, raw)
        if not digits:
            raise ValidationError("Saisissez un numéro de téléphone valide.")
        return digits if self.return_digits else f"+{digits}"


class PhoneLoginField(forms.MultiValueField):
    """Champ de connexion par téléphone (avec indicatif) ou identifiant/e-mail."""

    def __init__(self, **kwargs):
        fields = (
            forms.ChoiceField(choices=COUNTRY_CODES, initial="33", required=False),
            forms.CharField(max_length=150, required=False),
        )
        kwargs.setdefault("widget", PhoneSplitWidget(allow_identifier=True))
        kwargs.setdefault("require_all_fields", False)
        super().__init__(fields=fields, **kwargs)

    def compress(self, data_list):
        if not data_list:
            raise ValidationError("Saisissez votre numéro de téléphone.")
        cc = (data_list[0] or "33").strip()
        raw = (data_list[1] or "").strip()
        if not raw:
            raise ValidationError("Saisissez votre numéro de téléphone.")
        if any(ch.isalpha() for ch in raw) or "@" in raw:
            return raw
        digits = combine_phone(cc, raw)
        return f"+{digits}" if digits else raw


class PhoneAuthenticationForm(AuthenticationForm):
    """Formulaire de connexion mettant en avant le numéro de téléphone et le mot de passe."""

    username = PhoneLoginField(
        label="Numéro de téléphone",
        help_text="Sélectionnez votre indicatif pays (+33 par défaut) puis saisissez votre numéro.",
    )
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Numéro de téléphone ou mot de passe incorrect.",
    }


class LoginIdentifierForm(forms.Form):
    """Première étape de connexion : saisie du numéro de téléphone (ou identifiant)."""

    username = PhoneLoginField(
        label="Numéro de téléphone",
        help_text="Sélectionnez votre indicatif pays (+33 par défaut) puis saisissez votre numéro.",
    )


class LoginPasswordForm(forms.Form):
    """Deuxième étape de connexion : saisie du mot de passe."""

    password = forms.CharField(
        label="Mot de passe",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password", "autofocus": True}),
    )

class AdmissionForm(forms.ModelForm):
    phone = PhoneNumberField(required=False, label="Téléphone WhatsApp", help_text="Sélectionnez votre indicatif pays (+33 par défaut) pour recevoir vos codes de connexion WhatsApp.")
    consent = forms.BooleanField(required=True,label="J'ai lu les informations sur le traitement de mes données.")
    class Meta:
        model=Admission
        fields=["first_name","last_name","email","phone","kind","message","consent"]
        labels={"email":"Adresse e-mail","kind":"Type d'adhésion souhaité"}

class PaymentForm(forms.ModelForm):
    MEMBER_PURPOSE_CHOICES = [
        ("dues", "Côté cotisation / adhésion"),
        ("loan", "Côté dette / remboursement de prêt"),
    ]
    purpose = forms.ChoiceField(
        label="Que souhaitez-vous régler ?",
        choices=MEMBER_PURPOSE_CHOICES,
        initial="dues",
        required=False,
        widget=forms.RadioSelect,
    )
    target_dues = forms.ModelMultipleChoiceField(
        label="Échéances à régler (facultatif)",
        queryset=Due.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Payment
        fields = ["purpose", "loan", "target_dues", "amount", "date", "method", "reference", "note", "proof"]
        widgets = {"date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}
        labels = {
            "loan": "Dette / prêt à rembourser",
            "amount": "Montant (€)",
            "date": "Date du paiement",
            "method": "Moyen de paiement",
            "reference": "Référence du règlement (facultative)",
            "note": "Précisions",
            "proof": "Justificatif (facultatif)",
        }
        help_texts = {
            "reference": "Ex. référence du virement, numéro de chèque ou référence de transaction. Ne saisissez jamais votre numéro de carte ni votre code bancaire.",
            "note": "Ajoutez toute précision utile (ex. mois réglés ou détail du remboursement de dette).",
            "proof": "PDF, JPG, PNG ou WebP, 10 Mo maximum. Masquez les informations bancaires inutiles.",
        }

    def __init__(self, *args, member=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.member = member
        self.fields["method"].label = "Moyen utilisé pour le règlement hors application"
        if member is not None:
            open_due_ids = [d.pk for d in member.dues.prefetch_related("allocations").order_by("period", "kind") if d.outstanding > ZERO]
            self.fields["target_dues"].queryset = Due.objects.filter(pk__in=open_due_ids).order_by("period", "kind")
            self.fields["target_dues"].label_from_instance = (
                lambda d: f"{d.get_kind_display()} {d.period:%m/%Y} — reste {d.outstanding:.2f} €"
            )
            open_loans = [l for l in member.loans.filter(state="paid").order_by("date", "pk") if l.outstanding > ZERO]
            self.fields["loan"].queryset = Loan.objects.filter(pk__in=[l.pk for l in open_loans]).order_by("date", "pk")
            self.fields["loan"].label_from_instance = (
                lambda l: f"Prêt / dette du {l.date:%d/%m/%Y} — reste {l.outstanding:.2f} €"
            )
            if len(open_loans) == 1 and not self.is_bound:
                self.fields["loan"].initial = open_loans[0]
        else:
            self.fields["loan"].queryset = Loan.objects.none()
        self.fields["loan"].required = False
        self.fields["loan"].empty_label = "Aucune dette rattachée / à préciser par le trésorier"

    def clean_purpose(self):
        return self.cleaned_data.get("purpose") or "dues"

    def clean_date(self):
        day = self.cleaned_data["date"]
        if day > timezone.localdate():
            raise forms.ValidationError("La date ne peut pas être future.")
        return day

    def clean(self):
        data = super().clean()
        purpose = data.get("purpose") or "dues"
        if purpose == "loan":
            data["target_dues"] = Due.objects.none()
            loan = data.get("loan")
            if loan is None and self.member is not None:
                open_loans = [l for l in self.member.loans.filter(state="paid").order_by("date", "pk") if l.outstanding > ZERO]
                if len(open_loans) == 1:
                    loan = open_loans[0]
                    data["loan"] = loan
            if loan is not None and data.get("amount") and data["amount"] > loan.outstanding:
                self.add_error("amount", f"Ce montant dépasse le reste à rembourser sur cette dette ({loan.outstanding:.2f} €).")
        else:
            data["loan"] = None
            if self.member is not None:
                total_open = sum((d.outstanding for d in self.member.dues.prefetch_related("allocations")), ZERO)
                if total_open > ZERO and data.get("amount") and data["amount"] > total_open:
                    self.add_error("amount", f"Ce montant dépasse vos cotisations impayées ({total_open:.2f} €).")
        return data


class DirectPaymentForm(forms.Form):
    """Permet au trésorier d'enregistrer et valider immédiatement un paiement reçu."""

    member = forms.ModelChoiceField(
        label="Adhérent",
        queryset=Member.objects.filter(active=True).order_by("last_name", "first_name"),
    )
    purpose = forms.ChoiceField(
        label="Côté / affectation",
        choices=[
            ("dues", "Côté cotisation / adhésion"),
            ("loan", "Côté dette / remboursement de prêt"),
            ("donation", "Don d'un membre"),
        ],
        initial="dues",
    )
    loan = forms.ModelChoiceField(
        label="Dette / prêt concerné (si côté dette)",
        queryset=Loan.objects.none(),
        required=False,
    )
    activity = forms.ModelChoiceField(
        label="Campagne soutenue (si don ciblé)",
        queryset=Activity.objects.filter(published=True).order_by("-date"),
        required=False,
    )
    amount = forms.DecimalField(label="Montant reçu (€)", min_value=Decimal("0.01"), max_digits=11, decimal_places=2)
    date = forms.DateField(label="Date de réception", initial=timezone.localdate, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    method = forms.ChoiceField(label="Moyen de paiement", choices=Payment._meta.get_field("method").choices, initial="transfer")
    reference = forms.CharField(label="Référence bancaire / reçu (facultative)", max_length=120, required=False)
    note = forms.CharField(label="Précisions (facultatives)", max_length=1000, required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        open_loans = [l.pk for l in Loan.objects.filter(state="paid").select_related("member") if l.outstanding > ZERO]
        self.fields["loan"].queryset = Loan.objects.filter(pk__in=open_loans).select_related("member").order_by("member__last_name", "date")
        self.fields["loan"].label_from_instance = lambda l: f"{l.member} — {l.date:%d/%m/%Y} (reste {l.outstanding:.2f} €)"

    def clean_date(self):
        day = self.cleaned_data["date"]
        if day > timezone.localdate():
            raise forms.ValidationError("La date ne peut pas être future.")
        return day

    def clean(self):
        data = super().clean()
        if data.get("purpose") == "loan" and data.get("loan") and data.get("member"):
            if data["loan"].member_id != data["member"].pk:
                self.add_error("loan", "Ce prêt appartient à un autre adhérent.")
        return data


class RecordDebtForm(forms.Form):
    """Enregistre ou rattache en une étape une dette / un prêt à rembourser pour un adhérent."""

    ACCOUNTING_MODES = [
        ("new_disbursement", "Nouveau décaissement (sortie de trésorerie à la date choisie)"),
        ("attach_existing", "Rattacher une écriture « Autre sortie » déjà enregistrée (solde inchangé)"),
    ]
    member = forms.ModelChoiceField(
        label="Adhérent concerné",
        queryset=Member.objects.filter(active=True).order_by("last_name", "first_name"),
    )
    accounting_mode = forms.ChoiceField(
        label="Origine comptable",
        choices=ACCOUNTING_MODES,
        initial="new_disbursement",
        widget=forms.RadioSelect,
    )
    source_entry = forms.ModelChoiceField(
        label="Écriture existante à reclasser en dette",
        queryset=LedgerEntry.objects.none(),
        required=False,
    )
    amount = forms.DecimalField(
        label="Montant de la dette / du prêt (€)",
        min_value=Decimal("0.01"),
        max_digits=11,
        decimal_places=2,
        required=False,
    )
    date = forms.DateField(
        label="Date d'octroi / décaissement",
        initial=timezone.localdate,
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    reason = forms.CharField(
        label="Motif / libellé de la dette",
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    decision_reference = forms.CharField(
        label="Référence de décision / PV",
        max_length=250,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        available = LedgerEntry.objects.filter(
            direction="out", category="other_out", payment__isnull=True, reversal__isnull=True
        ).order_by("-date", "-pk")
        self.fields["source_entry"].queryset = available
        self.fields["source_entry"].label_from_instance = (
            lambda e: f"{e.date:%d/%m/%Y} — {e.amount:.2f} € — {e.label}"
        )
        if not self.is_bound:
            self.initial.setdefault("decision_reference", f"Décision bureau {timezone.localdate():%d/%m/%Y}")

    def clean(self):
        data = super().clean()
        mode = data.get("accounting_mode")
        if mode == "attach_existing":
            entry = data.get("source_entry")
            if not entry:
                self.add_error("source_entry", "Sélectionnez l'écriture existante à rattacher à cet adhérent.")
            else:
                data["amount"] = entry.amount
                data["date"] = entry.date
        else:
            if not data.get("amount") or data["amount"] <= ZERO:
                self.add_error("amount", "Indiquez le montant de la dette.")
            if not data.get("date"):
                self.add_error("date", "Indiquez la date du décaissement.")
            elif data["date"] > timezone.localdate():
                self.add_error("date", "La date ne peut pas être future.")
        return data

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
    phone=PhoneNumberField(required=False,label="Téléphone WhatsApp",help_text="Sélectionnez votre indicatif pays (+33 par défaut) puis saisissez votre numéro.")
    class Meta:
        model=Member
        fields=["phone","photo"]
        widgets={"photo":forms.FileInput(attrs={"accept":"image/jpeg,image/png,image/webp"})}
        help_texts={"photo":"JPG, PNG ou WebP, 10 Mo maximum. Photo recadrée automatiquement en portrait."}

class MemberPhotoForm(forms.ModelForm):
    """Formulaire dédié à l'ajout ou au remplacement de la photo sur la carte de membre."""
    class Meta:
        model=Member
        fields=["photo"]
        labels={"photo":"Choisir une photo de profil"}
        widgets={"photo":forms.FileInput(attrs={"accept":"image/jpeg,image/png,image/webp","id":"id_card_photo"})}
        help_texts={"photo":"Formats JPG, PNG ou WebP (10 Mo max). Recadrage portrait automatique ; métadonnées EXIF supprimées."}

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

class DonationForm(forms.ModelForm):
    class Meta:
        model=Payment
        fields=["amount","date","method","reference","note","proof","activity"]
        widgets={"date":forms.DateInput(attrs={"type":"date"},format="%Y-%m-%d")}
        labels={"amount":"Montant (€)","date":"Date du paiement","method":"Moyen de paiement",
            "reference":"Référence du règlement (facultative)","note":"Précisions (facultatives)",
            "proof":"Justificatif (facultatif)","activity":"Campagne soutenue (facultatif)"}
        help_texts={"reference":"Ex. référence du virement, numéro de chèque ou référence de transaction HelloAsso.",
                    "note":"Le trésorier contrôle la réception avant de comptabiliser le don.",
                    "proof":"PDF, JPG, PNG ou WebP, 10 Mo maximum."}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.instance.purpose="donation"
        self.fields["method"].label="Moyen utilisé pour le règlement hors application"
        self.fields["activity"].queryset=Activity.objects.filter(published=True)
    def clean_date(self):
        day=self.cleaned_data["date"]
        if day>timezone.localdate():
            raise forms.ValidationError("La date ne peut pas être future.")
        return day

class FamilyEventForm(forms.ModelForm):
    class Meta:
        model=FamilyEvent
        fields=["kind","date","note"]
        widgets={"date":forms.DateInput(attrs={"type":"date"},format="%Y-%m-%d")}
        labels={"kind":"Événement","date":"Date","note":"Précisions utiles uniquement"}

class WhatsAppOTPRequestForm(forms.Form):
    phone=PhoneNumberField(
        required=True,
        return_digits=True,
        label="Numéro de téléphone WhatsApp",
        help_text="Sélectionnez votre indicatif pays (+33 par défaut) puis saisissez le numéro enregistré sur votre fiche adhérent.",
    )

class WhatsAppOTPVerifyForm(forms.Form):
    code=forms.CharField(
        label="Code reçu sur WhatsApp (6 chiffres)",
        max_length=6,
        min_length=6,
        widget=forms.TextInput(attrs={"inputmode":"numeric","pattern":"[0-9]{6}","autocomplete":"one-time-code","placeholder":"123456"}),
    )
    new_password1=forms.CharField(
        label="Nouveau mot de passe",
        widget=forms.PasswordInput(attrs={"autocomplete":"new-password"}),
        help_text="Au moins 8 caractères, pas uniquement numérique ni trop courant.",
    )
    new_password2=forms.CharField(
        label="Confirmer le mot de passe",
        widget=forms.PasswordInput(attrs={"autocomplete":"new-password"}),
    )
    def __init__(self,*args,user=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.user=user
    def clean_code(self):
        code=self.cleaned_data["code"].strip()
        if not code.isdigit() or len(code)!=6:
            raise ValidationError("Le code doit contenir exactement 6 chiffres.")
        return code
    def clean(self):
        cleaned=super().clean()
        p1=cleaned.get("new_password1")
        p2=cleaned.get("new_password2")
        if p1 and p2:
            if p1!=p2:
                self.add_error("new_password2","Les deux mots de passe ne correspondent pas.")
            else:
                validate_password(p1,user=self.user)
        return cleaned


class PublicDonationForm(forms.ModelForm):
    """Formulaire public d'intention ou de déclaration de don."""

    amount = forms.DecimalField(
        label="Montant du don (€)",
        min_value=Decimal("1.00"),
        max_digits=11,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"step": "0.01", "min": "1", "placeholder": "20"}),
    )
    phone = PhoneNumberField(
        required=False,
        label="Téléphone WhatsApp",
        help_text="Sélectionnez votre indicatif pays (+33 par défaut) pour faciliter le suivi.",
    )
    consent = forms.BooleanField(
        required=True,
        label="J'ai lu les informations sur le traitement de mes données.",
    )

    class Meta:
        model = PublicDonation
        fields = [
            "amount",
            "activity",
            "status_kind",
            "method",
            "first_name",
            "last_name",
            "phone",
            "email",
            "reference",
            "proof",
            "message",
            "consent",
        ]
        labels = {
            "activity": "Action soutenue",
            "status_kind": "Situation du versement",
            "method": "Moyen de règlement",
            "first_name": "Prénom",
            "last_name": "Nom",
            "email": "Adresse e-mail",
            "reference": "Référence du règlement (facultative)",
            "proof": "Justificatif (facultatif)",
            "message": "Message ou précision (facultatif)",
        }
        help_texts = {
            "reference": "Ex. référence de virement, numéro de chèque ou transaction HelloAsso. Ne saisissez jamais votre numéro de carte ni votre code bancaire.",
            "proof": "PDF, JPG, PNG ou WebP, 10 Mo maximum. Masquez les informations bancaires inutiles.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["activity"].queryset = Activity.objects.filter(published=True).order_by("-date")
        self.fields["activity"].empty_label = "Don général à l'association DÈMÈYA"
        self.fields["activity"].required = False

    def clean(self):
        cleaned = super().clean()
        phone = (cleaned.get("phone") or "").strip()
        email = (cleaned.get("email") or "").strip()
        if not phone and not email:
            raise ValidationError(
                "Indiquez au moins un numéro de téléphone ou une adresse e-mail afin que le trésorier puisse assurer le suivi de votre don."
            )
        return cleaned


class MemberAddForm(forms.ModelForm):
    """Création directe d'un adhérent dans l'admin avec provisionnement automatique du compte."""

    phone = PhoneNumberField(
        required=False,
        label="Téléphone WhatsApp",
        help_text="Sélectionnez l'indicatif pays (+33 par défaut). Permet au membre d'activer son accès via code OTP WhatsApp dès sa première connexion.",
    )
    email = forms.EmailField(
        required=False,
        label="Adresse e-mail",
        help_text="Facultatif si un numéro WhatsApp est renseigné.",
    )
    generate_current_dues = forms.BooleanField(
        required=False,
        initial=True,
        label="Générer les échéances de l'exercice",
        help_text="Crée le droit d'adhésion et, pour un membre actif, les cotisations mensuelles de l'année d'adhésion.",
    )

    class Meta:
        model = Member
        fields = [
            "first_name",
            "last_name",
            "phone",
            "email",
            "kind",
            "joined",
            "matricule",
            "related_member",
            "photo",
            "generate_current_dues",
        ]
        help_texts = {
            "matricule": "Laissez vide pour générer automatiquement (ex. 2026AB007).",
        }

    def clean(self):
        cleaned = super().clean()
        phone = (cleaned.get("phone") or "").strip()
        email = (cleaned.get("email") or "").strip()
        if not phone and not email:
            raise ValidationError(
                "Renseignez au moins un numéro de téléphone WhatsApp ou une adresse e-mail pour permettre au membre de se connecter."
            )
        if email and get_user_model().objects.filter(email__iexact=email).exists():
            raise ValidationError("Un compte utilisateur existe déjà avec cette adresse e-mail.")
        if phone and find_member_by_phone(phone):
            raise ValidationError("Un adhérent actif utilise déjà ce numéro de téléphone.")
        return cleaned

    def _post_clean(self):
        self.instance.initial_kind = self.cleaned_data.get("kind") or MemberType.ACTIVE
        self.instance.status_since = self.cleaned_data.get("joined") or timezone.localdate()
        super()._post_clean()


class MemberChangeForm(forms.ModelForm):
    """Formulaire de modification d'un adhérent avec sélecteur d'indicatif pays."""

    phone = PhoneNumberField(required=False, label="Téléphone WhatsApp")

    class Meta:
        model = Member
        fields = "__all__"


class AdmissionReviewForm(forms.ModelForm):
    """Formulaire d'examen d'une candidature dans l'admin."""

    phone = PhoneNumberField(
        required=False,
        label="Téléphone WhatsApp",
        help_text="Corrigez ou complétez si besoin avant validation (indicatif +33 par défaut).",
    )

    class Meta:
        model = Admission
        fields = ["phone", "decision_reference"]
        labels = {"decision_reference": "Référence de décision"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.decision == "pending" and not self.instance.decision_reference:
            default_ref = f"Validation Bureau du {timezone.localdate():%d/%m/%Y}"
            self.initial["decision_reference"] = default_ref
            self.fields["decision_reference"].initial = default_ref
