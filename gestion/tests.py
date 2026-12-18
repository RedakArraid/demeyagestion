from datetime import date, timedelta
from io import BytesIO
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError, PermissionDenied
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from .models import *
from .services import (generate_dues,validate_payment,validate_public_donation,refuse_public_donation,
    reconcile,approve_aid,aid_eligibility,reverse_entry,approve_status,balance,repay_loan,approve_loan,
    disburse_loan,approve_admission,disburse_aid)
from .permissions import roles

D=Decimal

class GestionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User=get_user_model()
        cls.today=timezone.localdate()
        cls.year=cls.today.year
        cls.admin=User.objects.create_superuser("root-test","root@example.invalid","test-secret-not-for-prod")
        cls.u=User.objects.create_user("membre-a",password="test-secret-a")
        cls.other=User.objects.create_user("membre-b",password="test-secret-b")
        cls.m=Member.objects.create(user=cls.u,first_name="A",last_name="Exemple",joined=date(cls.year,1,1),status_since=date(cls.year,1,1))
        cls.m2=Member.objects.create(user=cls.other,first_name="B",last_name="Exemple",joined=date(cls.year,1,1),status_since=date(cls.year,1,1))
        cls.policy=Policy.objects.create(year=cls.year,decision_reference="Test")
        generate_dues(cls.m,cls.year)
        generate_dues(cls.m2,cls.year)
    def payment(self,amount="35.00",**kwargs):
        return Payment.objects.create(member=self.m,amount=D(amount),date=self.today,method="transfer",**kwargs)
    def test_home_and_admission(self):
        self.assertEqual(self.client.get(reverse("home")).status_code,200)
        data={"first_name":"Essai","last_name":"Fictif","email":"fake@example.invalid","kind":"volunteer","consent":"on"}
        self.assertRedirects(self.client.post(reverse("admission"),data),reverse("admission_done"))
        self.assertEqual(Admission.objects.count(),1)
        self.assertEqual(Admission.objects.first().decision,"pending")
    def test_member_dashboard_and_admin_forbidden(self):
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code,200)
        self.assertEqual(self.client.get(reverse("finance_report",args=[self.year])).status_code,403)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code,302)
    def test_due_generation_idempotent(self):
        self.assertEqual(self.m.dues.count(),13)
        self.assertEqual(generate_dues(self.m,self.year),0)
    def test_payment_once_and_allocation(self):
        p=self.payment()
        e=validate_payment(p.pk,self.admin)
        self.assertEqual(p.allocations.aggregate(s=models.Sum("amount"))["s"],D("35.00"))
        self.assertEqual(e.amount,D("35.00"))
        self.assertEqual(balance(),D("35.00"))
        with self.assertRaises(ValidationError):validate_payment(p.pk,self.admin)
        self.assertEqual(LedgerEntry.objects.count(),1)
    def test_overpayment_rolls_back(self):
        p=self.payment("500.00")
        with self.assertRaises(ValidationError):validate_payment(p.pk,self.admin)
        self.assertFalse(p.allocations.exists())
        self.assertFalse(LedgerEntry.objects.exists())
    def test_member_cannot_validate(self):
        p=self.payment()
        with self.assertRaises(PermissionDenied):validate_payment(p.pk,self.u)
    def test_donation_not_allocated(self):
        p=self.payment("40.00",purpose="donation")
        e=validate_payment(p.pk,self.admin)
        self.assertEqual(e.category,"donation")
        self.assertFalse(p.allocations.exists())
        with self.assertRaises(ValidationError):reverse_entry(e.pk,self.admin,"Test")
    def test_bank_reconciliation_amount_and_uniqueness(self):
        p=self.payment()
        e=validate_payment(p.pk,self.admin)
        line=BankLine.objects.create(date=self.today,label="Test",amount=D("35.00"),reference="a")
        mismatch=BankLine.objects.create(date=self.today,label="Test",amount=D("34.00"),reference="b")
        with self.assertRaises(ValidationError):reconcile(mismatch.pk,e.pk,self.admin)
        reconcile(line.pk,e.pk,self.admin)
        with self.assertRaises(ValidationError):reconcile(line.pk,e.pk,self.admin)
    def test_ledger_immutable_and_reversal(self):
        e=LedgerEntry.objects.create(date=self.today,direction="in",category="grant",amount=D("50"),label="Test",recorded_by=self.admin)
        e.amount=D("60")
        with self.assertRaises(ValidationError):e.save()
        with self.assertRaises(ValidationError):e.delete()
        reverse_entry(e.pk,self.admin,"Rectification fictive")
        self.assertEqual(balance(),ZERO)
        with self.assertRaises(ValidationError):reverse_entry(e.pk,self.admin,"Bis")
    def test_receipt_not_visible_to_other_member(self):
        p=self.payment()
        validate_payment(p.pk,self.admin)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("payment_receipt",args=[p.pk])).status_code,404)
        self.client.force_login(self.u)
        response=self.client.get(reverse("payment_receipt",args=[p.pk]))
        self.assertEqual(response.status_code,200)
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
    def test_private_document_object_permission(self):
        p=self.payment()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("private_download",args=["payment",p.pk])).status_code,404)
    def test_public_draft_hidden(self):
        a=Activity.objects.create(title="Privée",description="Brouillon",category="solidarity",date=self.today)
        self.assertEqual(self.client.get(reverse("activity",args=[a.pk])).status_code,404)
        a.published=True
        a.save()
        self.assertEqual(self.client.get(reverse("activity",args=[a.pk])).status_code,200)
    def test_eligibility_blocks_unpaid_and_incomplete(self):
        a=Aid.objects.create(member=self.m,kind="marriage",amount_requested=D("100"),approved_amount=D("100"),decision_reference="Vote test")
        reasons,_=aid_eligibility(a)
        self.assertTrue(reasons)
        with self.assertRaises(ValidationError):approve_aid(a.pk,self.admin)
    def test_status_approval_revokes_treasurer_role(self):
        self.u.is_staff=True;self.u.save()
        Mandate.objects.create(member=self.m,role="treasurer",start=date(self.year,1,1),end=date(self.year,12,31),reference="Test")
        self.assertIn("treasurer",roles(self.u))
        from .status_workflow import open_status_vote, cast_status_vote
        Mandate.objects.create(member=self.m2,role="president",start=date(self.year,1,1),end=date(self.year,12,31),reference="Test")
        change=StatusChange.objects.create(member=self.m,previous="active",target="volunteer",decision_reference="Vote test")
        open_status_vote(change.pk,self.admin)
        cast_status_vote(change.pk,self.u,"yes")
        cast_status_vote(change.pk,self.other,"yes")
        approve_status(change.pk,self.admin)
        self.assertNotIn("treasurer",roles(self.u))
        self.assertEqual(Mandate.objects.get(member=self.m,role="treasurer").terminated_on,self.today)
    def test_member_card_and_financial_pdf(self):
        self.client.force_login(self.u)
        response=self.client.get(reverse("card_pdf"))
        self.assertEqual(response.status_code,200)
        self.assertEqual(response["Content-Type"],"application/pdf")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
        self.client.force_login(self.admin)
        response=self.client.get(reverse("finance_report",args=[self.year]))
        self.assertEqual(response.status_code,200)
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
    def test_admin_home_and_payment_form(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code,200)
        self.assertEqual(self.client.get(reverse("admin:gestion_payment_add")).status_code,200)
        self.assertEqual(self.client.get(reverse("admin:gestion_ledgerentry_add")).status_code,200)
    def test_member_form_cannot_set_payment_state(self):
        self.client.force_login(self.u)
        self.client.post(reverse("member_action",args=["payment"]),{"amount":"20.00","date":str(self.today),"method":"transfer","state":"validated","member":self.m2.pk})
        p=Payment.objects.get()
        self.assertEqual(p.member_id,self.m.pk)
        self.assertEqual(p.state,"pending")
    def test_admission_creates_individual_account(self):
        a=Admission.objects.create(first_name="Test",last_name="Candidat",kind="volunteer",email="candidate@example.invalid",consent=True,decision_reference="PV test")
        m=approve_admission(a.pk,self.admin)
        self.assertEqual(m.kind,"volunteer")
        self.assertTrue(m.user.is_active)
        self.assertNotEqual(m.user.password,"")
        with self.assertRaises(ValidationError):approve_admission(a.pk,self.admin)

    def test_loan_disbursement_repayment_and_balance(self):
        LedgerEntry.objects.create(date=self.today,direction="in",category="grant",amount=D("500"),label="Test",recorded_by=self.admin)
        loan=Loan.objects.create(member=self.m,requested=D("200"),approved_amount=D("200"),reason="Fictif",decision_reference="PV test",agreement="private/loans/test.pdf")
        LoanInstallment.objects.create(loan=loan,deadline=self.today+timedelta(days=30),amount=D("200"))
        approve_loan(loan.pk,self.admin)
        disburse_loan(loan.pk,self.admin)
        loan.refresh_from_db()
        self.assertEqual(loan.state,"paid")
        self.assertEqual(loan.outstanding,D("200"))
        self.assertEqual(balance(),D("300"))
        with self.assertRaises(ValidationError):repay_loan(loan.pk,D("201"),self.today,"Test",self.admin)
        repay_loan(loan.pk,D("60"),self.today,"Test",self.admin)
        self.assertEqual(loan.outstanding,D("140"))
        repay_loan(loan.pk,D("140"),self.today,"Test",self.admin)
        loan.refresh_from_db()
        self.assertEqual(loan.state,"closed")
        self.assertEqual(loan.outstanding,ZERO)
        self.assertEqual(balance(),D("500"))
    def test_aid_exception_requires_vote_and_funds(self):
        validate_payment(self.payment("255").pk,self.admin)
        a=Aid.objects.create(member=self.m,kind="emergency",amount_requested=D("100"),approved_amount=D("100"),decision_reference="Dérogation votée",exceptional=True)
        approve_aid(a.pk,self.admin)
        disburse_aid(a.pk,self.admin)
        a.refresh_from_db()
        self.assertEqual(a.state,"paid")
        self.assertEqual(balance(),D("155"))
        with self.assertRaises(ValidationError):disburse_aid(a.pk,self.admin)
    def test_xlsx_export_and_formula_injection(self):
        from openpyxl import load_workbook
        LedgerEntry.objects.create(date=self.today,direction="in",category="grant",amount=D("50"),label="=1+1",recorded_by=self.admin)
        self.client.force_login(self.admin)
        response=self.client.get(reverse("ledger_xlsx",args=[self.year]))
        self.assertEqual(response.status_code,200)
        book=load_workbook(BytesIO(b"".join(response.streaming_content)))
        self.assertEqual(book.active["E2"].value,"=1+1")
        self.assertEqual(book.active["E2"].data_type,"s")
        self.assertEqual(book.active["D2"].value,50)
    def test_treasurer_and_community_permissions(self):
        self.u.is_staff=True;self.u.save()
        self.other.is_staff=True;self.other.save()
        Mandate.objects.create(member=self.m,role="treasurer",start=date(self.year,1,1),end=date(self.year,12,31),reference="Test")
        Mandate.objects.create(member=self.m2,role="community",start=date(self.year,1,1),end=date(self.year,12,31),reference="Test")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("admin:gestion_activity_changelist")).status_code,200)
        self.assertEqual(self.client.get(reverse("admin:gestion_payment_changelist")).status_code,403)
        self.assertEqual(self.client.get(reverse("ledger_xlsx",args=[self.year])).status_code,403)
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(reverse("admin:gestion_payment_changelist")).status_code,200)
        self.assertEqual(self.client.get(reverse("admin:gestion_activity_add")).status_code,403)
    def test_monthly_report(self):
        self.client.force_login(self.admin)
        response=self.client.get(reverse("finance_report",args=[self.year]),{"month":self.today.month})
        self.assertEqual(response.status_code,200)
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
        self.assertEqual(self.client.get(reverse("finance_report",args=[self.year]),{"month":13}).status_code,404)

    def test_family_event_separate_and_private(self):
        self.client.force_login(self.u)
        response=self.client.post(reverse("member_action",args=["event"]),{"kind":"birth","date":str(self.today),"note":"Confidentiel"})
        self.assertRedirects(response,reverse("dashboard"))
        event=FamilyEvent.objects.get(member=self.m)
        self.assertEqual(event.state,"received")
        self.assertEqual(Aid.objects.count(),0)
        self.assertContains(self.client.get(reverse("dashboard")),"Naissance")
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(reverse("dashboard")),"Naissance")
    def test_targeted_donation_confirmed_only(self):
        a=Activity.objects.create(title="Collecte test",category="solidarity",date=self.today,published=True,fundraising_goal=D("100"))
        self.client.force_login(self.u)
        response=self.client.post(reverse("member_action",args=["donation"]),{"amount":"40.00","date":str(self.today),"method":"transfer","activity":a.pk})
        self.assertRedirects(response,reverse("dashboard"))
        p=Payment.objects.get(member=self.m)
        self.assertEqual(p.purpose,"donation")
        self.assertEqual(a.raised,ZERO)
        e=validate_payment(p.pk,self.admin)
        self.assertEqual(e.activity,a)
        self.assertEqual(a.raised,D("40"))
        self.assertContains(self.client.get(reverse("activity",args=[a.pk])),"dons nets confirmés")
        with self.assertRaises(ValidationError):
            reverse_entry(e.pk,self.admin,"Correction test")
        other=LedgerEntry.objects.create(date=self.today,direction="in",category="donation",amount=D("10"),label="Don externe",activity=a,recorded_by=self.admin)
        self.assertEqual(a.raised,D("50"))
        reverse_entry(other.pk,self.admin,"Correction test")
        self.assertEqual(a.raised,D("40"))
    def test_public_document_requires_both_flags(self):
        d=PublicDocument.objects.create(title="Document vérifié",file="private/public_documents/test.pdf",published=True,reviewed_for_publication=True)
        hidden=PublicDocument.objects.create(title="Document réservé",file="private/public_documents/hidden.pdf",published=True)
        response=self.client.get(reverse("public_documents"))
        self.assertContains(response,d.title)
        self.assertNotContains(response,hidden.title)
        self.assertEqual(self.client.get(reverse("public_document",args=[hidden.pk])).status_code,404)
    def test_budget_and_certificate(self):
        BudgetLine.objects.create(year=self.year,category="grant",direction="in",amount=D("100"),decision_reference="PV fictif")
        with self.assertRaises(ValidationError):
            BudgetLine.objects.create(year=self.year,category="grant",direction="out",amount=D("100"),decision_reference="PV fictif")
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(reverse("budget_report",args=[self.year])).status_code,403)
        response=self.client.get(reverse("membership_certificate"))
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
        self.client.force_login(self.admin)
        response=self.client.get(reverse("budget_report",args=[self.year]))
        self.assertEqual(response.status_code,200)
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))

    def test_external_payment_methods_require_review(self):
        self.client.force_login(self.u)
        for method in ("transfer","cash","cheque","card","helloasso","other"):
            response=self.client.post(reverse("member_action",args=["payment"]),{"amount":"20.00","date":str(self.today),"method":method,"reference":"ext-"+method,"note":"Test","state":"validated"})
            self.assertRedirects(response,reverse("dashboard"))
        self.assertEqual(Payment.objects.filter(member=self.m,state="pending").count(),6)
        self.assertFalse(LedgerEntry.objects.exists())
        self.assertEqual(sum(d.paid for d in self.m.dues.all()),ZERO)
        p=Payment.objects.get(reference="ext-cheque")
        self.assertEqual(self.client.get(reverse("payment_receipt",args=[p.pk])).status_code,404)
        validate_payment(p.pk,self.admin)
        self.assertEqual(balance(),D("20"))
        self.assertEqual(sum(d.paid for d in self.m.dues.all()),D("20"))
        self.assertContains(self.client.get(reverse("dashboard")),"Chèque")
        with self.assertRaises(ValidationError):validate_payment(p.pk,self.admin)

    def test_volunteer_can_declare_admission_before_due_generation(self):
        self.m.kind="volunteer"
        self.m.initial_kind="volunteer"
        self.m.save()
        self.m.dues.all().delete()
        self.client.force_login(self.u)
        self.assertContains(self.client.get(reverse("dashboard")),"Déclarer un paiement déjà effectué")
        response=self.client.post(reverse("member_action",args=["payment"]),{"amount":"15.00","date":str(self.today),"method":"cash"})
        self.assertRedirects(response,reverse("dashboard"))
        p=Payment.objects.get(member=self.m)
        with self.assertRaises(ValidationError):validate_payment(p.pk,self.admin)
        generate_dues(self.m,self.year)
        validate_payment(p.pk,self.admin)
        self.assertEqual(balance(),D("15"))

    def test_helloasso_button_requires_valid_config_and_login(self):
        from unittest.mock import patch
        import os
        from .context import helloasso_dues_url
        url="https://www.helloasso.com/associations/exemple/adhesions/cotisations"
        with patch.dict(os.environ,{"HELLOASSO_DUES_URL":url}):
            self.assertEqual(helloasso_dues_url(),url)
            self.assertNotContains(self.client.get(reverse("home")),"Payer en ligne via HelloAsso")
            self.client.force_login(self.u)
            self.assertContains(self.client.get(reverse("dashboard")),url)
        for invalid in ("","http://www.helloasso.com/associations/test","https://www.helloasso.com.evil.example/associations/test","https://www.helloasso.com@evil.example/associations/test"):
            with patch.dict(os.environ,{"HELLOASSO_DUES_URL":invalid}):
                self.assertEqual(helloasso_dues_url(),"")
                self.assertNotContains(self.client.get(reverse("dashboard")),"Payer en ligne via HelloAsso")
        self.assertFalse(Payment.objects.exists())
        self.assertFalse(LedgerEntry.objects.exists())

    def test_external_payment_private_proof(self):
        from tempfile import TemporaryDirectory
        from django.test import override_settings
        with TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            self.client.force_login(self.u)
            proof=SimpleUploadedFile("preuve.pdf",b"%PDF-1.4\n%%EOF",content_type="application/pdf")
            response=self.client.post(reverse("member_action",args=["payment"]),{"amount":"20.00","date":str(self.today),"method":"transfer","proof":proof})
            self.assertRedirects(response,reverse("dashboard"))
            p=Payment.objects.get(member=self.m)
            path=reverse("private_download",args=["payment",p.pk])
            response=self.client.get(path)
            self.assertEqual(response.status_code,200)
            self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
            self.client.force_login(self.other)
            self.assertEqual(self.client.get(path).status_code,404)
            self.client.force_login(self.admin)
            response=self.client.get(path)
            self.assertEqual(response.status_code,200)
            self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
            validate_payment(p.pk,self.admin)
            self.assertEqual(balance(),D("20"))

    def test_member_card_photo_upload_preview_and_pdf(self):
        from tempfile import TemporaryDirectory
        from django.test import override_settings
        from PIL import Image
        with TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            self.client.force_login(self.u)
            self.assertEqual(self.client.get(reverse("member_portrait")).status_code,404)
            card_resp=self.client.get(reverse("member_card"))
            self.assertEqual(card_resp.status_code,200)
            self.assertContains(card_resp,"PHOTO")
            self.assertContains(card_resp,"MEMBRE")
            self.assertEqual(self.m.code,f"{self.year}AE001")
            self.m.matricule="2026TEST01"
            self.m.save(update_fields=["matricule"])
            self.assertEqual(self.m.code,"2026TEST01")
            self.assertContains(self.client.get(reverse("member_card")),"2026TEST01")
            Mandate.objects.create(member=self.m,role="vice_president",start=date(self.year,1,1),end=date(self.year,12,31),reference="Mandat test")
            self.assertContains(self.client.get(reverse("member_card")),"VICE-PRÉSIDENT")
            buf=BytesIO()
            Image.new("RGB",(120,120),(16,43,82)).save(buf,format="PNG")
            photo=SimpleUploadedFile("portrait.png",buf.getvalue(),content_type="image/png")
            post_resp=self.client.post(reverse("member_card"),{"photo":photo})
            self.assertRedirects(post_resp,reverse("member_card"))
            self.m.refresh_from_db()
            self.assertTrue(bool(self.m.photo))
            portrait_resp=self.client.get(reverse("member_portrait"))
            self.assertEqual(portrait_resp.status_code,200)
            self.assertEqual(portrait_resp["Content-Type"],"image/jpeg")
            self.assertIn("no-store",portrait_resp["Cache-Control"])
            b"".join(portrait_resp.streaming_content)
            self.client.force_login(self.other)
            self.assertEqual(self.client.get(reverse("member_portrait")).status_code,404)
            self.client.force_login(self.u)
            pdf_resp=self.client.get(reverse("card_pdf"))
            self.assertEqual(pdf_resp.status_code,200)
            self.assertTrue(b"".join(pdf_resp.streaming_content).startswith(b"%PDF-"))
            del_resp=self.client.post(reverse("member_card"),{"remove_photo":"1"})
            self.assertRedirects(del_resp,reverse("member_card"))
            self.m.refresh_from_db()
            self.assertFalse(bool(self.m.photo))
            self.assertEqual(self.client.get(reverse("member_portrait")).status_code,404)

    def test_about_page_and_navigation(self):
        from django.templatetags.static import static
        home_resp=self.client.get(reverse("home"))
        self.assertEqual(home_resp.status_code,200)
        self.assertContains(home_resp,reverse("about"))
        self.assertNotContains(home_resp,reverse("public_documents"))
        about_resp=self.client.get(reverse("about"))
        self.assertEqual(about_resp.status_code,200)
        for text in ("Qui sommes-nous","Membre actif","Membre bénévole",static("illustrations/entraide.webp"),static("illustrations/membres.webp")):
            self.assertContains(about_resp,text)
        for hidden in ("70 %","Le Bureau"):
            self.assertNotContains(about_resp,hidden)

    def test_phone_normalization_and_openwa_payload(self):
        import json
        import os
        from unittest.mock import patch, MagicMock
        from .whatsapp import normalize_phone, send_whatsapp_text
        self.assertEqual(normalize_phone("06 52 68 98 95"),"33652689895")
        self.assertEqual(normalize_phone("+33 6 52 68 98 95"),"33652689895")
        self.assertEqual(normalize_phone("0033652689895"),"33652689895")
        self.assertEqual(normalize_phone("123"),"")

        resp=MagicMock(status=200)
        resp.__enter__.return_value=resp
        with patch.dict(os.environ,{"OPENWA_URL":"http://openwa.local:8080","OPENWA_API_KEY":"secret-k","OPENWA_API_FORMAT":"openwa"}), patch("urllib.request.urlopen",return_value=resp) as mock_open:
            self.assertTrue(send_whatsapp_text("06 00 00 00 01","Code 123456"))
            req=mock_open.call_args[0][0]
            self.assertEqual(req.full_url,"http://openwa.local:8080/sendText")
            self.assertEqual(json.loads(req.data.decode()),{"args":{"to":"33600000001@c.us","content":"Code 123456"}})
            self.assertEqual(req.headers.get("Api_key"),"secret-k")

        with patch.dict(os.environ,{"OPENWA_URL":"http://openwa.local:2785/api/sessions/default/messages/send-text","OPENWA_API_KEY":"secret-k","OPENWA_API_FORMAT":"session_api"}), patch("urllib.request.urlopen",return_value=resp) as mock_open:
            self.assertTrue(send_whatsapp_text("+33 6 00 00 00 01","Code 654321"))
            req=mock_open.call_args[0][0]
            self.assertEqual(req.full_url,"http://openwa.local:2785/api/sessions/default/messages/send-text")
            self.assertEqual(json.loads(req.data.decode()),{"chatId":"33600000001@c.us","text":"Code 654321"})

        with patch.dict(os.environ,{"OPENWA_URL":"http://openwa.local:2785","OPENWA_SESSION_ID":"test-session-123","OPENWA_API_KEY":"secret-k"}), patch("urllib.request.urlopen",return_value=resp) as mock_open:
            self.assertTrue(send_whatsapp_text("06 00 00 00 01","Code 777888"))
            req=mock_open.call_args[0][0]
            self.assertEqual(req.full_url,"http://openwa.local:2785/api/sessions/test-session-123/messages/send-text")
            self.assertEqual(json.loads(req.data.decode()),{"chatId":"33600000001@c.us","text":"Code 777888"})
            self.assertEqual(req.headers.get("User-agent"),"demeyagestion/1.0")

    def test_whatsapp_otp_first_login_and_phone_auth(self):
        import re
        from unittest.mock import patch
        self.m.phone="06 00 00 00 01"
        self.m.save(update_fields=["phone"])
        self.u.last_login=None
        self.u.save(update_fields=["last_login"])

        step1_get=self.client.get(reverse("login"))
        self.assertEqual(step1_get.status_code,200)
        self.assertNotContains(step1_get,'type="password"')
        self.assertNotContains(step1_get,"Première connexion / OTP WhatsApp")

        wa_get=self.client.get(reverse("whatsapp_otp_request"))
        self.assertRedirects(wa_get,reverse("login"))

        captured=[]
        def fake_send(phone,msg):
            captured.append((phone,msg))
            return True
        with patch("gestion.views.send_whatsapp_text",side_effect=fake_send):
            req_resp=self.client.post(f"{reverse('login')}?next={reverse('member_card')}",{"username_0":"33","username_1":"06 00 00 00 01"})
            self.assertRedirects(req_resp,reverse("whatsapp_otp_verify"))
        self.assertEqual(len(captured),1)
        code=re.search(r"(\d{6})",captured[0][1]).group(1)
        otp=WhatsAppOTP.objects.get(user=self.u)
        self.assertEqual(otp.purpose,"first_login")

        bad_resp=self.client.post(reverse("whatsapp_otp_verify"),{"code":"000000" if code!="000000" else "999999","new_password1":"DemeyaSecurite2026!","new_password2":"DemeyaSecurite2026!"})
        self.assertEqual(bad_resp.status_code,200)
        otp.refresh_from_db()
        self.assertEqual(otp.attempts,1)
        self.assertIsNone(otp.used_at)

        ok_resp=self.client.post(reverse("whatsapp_otp_verify"),{"code":code,"new_password1":"DemeyaSecurite2026!","new_password2":"DemeyaSecurite2026!"})
        self.assertRedirects(ok_resp,reverse("member_card"))
        otp.refresh_from_db()
        self.assertIsNotNone(otp.used_at)

        self.client.logout()
        s=self.client.session
        s["wa_otp_phone"]="33600000001"
        s.save()
        replay_resp=self.client.post(reverse("whatsapp_otp_verify"),{"code":code,"new_password1":"AutreMotDePasse2026!","new_password2":"AutreMotDePasse2026!"})
        self.assertEqual(replay_resp.status_code,200)
        self.assertContains(replay_resp,"Code invalide ou expiré")

        with patch("gestion.views.send_whatsapp_text",side_effect=fake_send):
            step1_post=self.client.post(f"{reverse('login')}?next={reverse('member_card')}",{"username_0":"33","username_1":"06 00 00 00 01"})
            self.assertRedirects(step1_post,f"{reverse('login')}?etape=mot-de-passe")
        self.assertEqual(len(captured),1)

        step2_get=self.client.get(f"{reverse('login')}?etape=mot-de-passe")
        self.assertEqual(step2_get.status_code,200)
        self.assertContains(step2_get,'type="password"')
        self.assertContains(step2_get,"Recevoir un code sur WhatsApp")

        wrong_pw=self.client.post(reverse("login"),{"step":"password","password":"MauvaisMotDePasse!"})
        self.assertEqual(wrong_pw.status_code,200)
        self.assertContains(wrong_pw,"Numéro de téléphone ou mot de passe incorrect.")

        login_resp=self.client.post(reverse("login"),{"step":"password","password":"DemeyaSecurite2026!"})
        self.assertRedirects(login_resp,reverse("member_card"))

        self.client.logout()
        self.client.post(reverse("login"),{"username_0":"33","username_1":"06 00 00 00 01"})
        WhatsAppOTP.objects.filter(user=self.u).update(created=timezone.now()-timedelta(minutes=2))
        with patch("gestion.views.send_whatsapp_text",side_effect=fake_send):
            forgot_resp=self.client.post(reverse("whatsapp_otp_request"),{"from_login":"1"})
            self.assertRedirects(forgot_resp,reverse("whatsapp_otp_verify"))
        self.assertEqual(len(captured),2)
        latest_otp=WhatsAppOTP.objects.filter(user=self.u,used_at__isnull=True).order_by("-created").first()
        self.assertEqual(latest_otp.purpose,"password_reset")

    def test_whatsapp_contact_links_and_rate_limit(self):
        from unittest.mock import patch
        for route in ("home","about","login"):
            resp=self.client.get(reverse(route))
            self.assertEqual(resp.status_code,200)
            self.assertContains(resp,"https://wa.me/33652689895")
        self.m.phone="06 00 00 00 02"
        self.m.save(update_fields=["phone"])
        with patch("gestion.views.send_whatsapp_text",return_value=True) as mock_send:
            self.assertRedirects(self.client.post(reverse("whatsapp_otp_request"),{"phone":"0600000002"}),reverse("whatsapp_otp_verify"))
            self.assertRedirects(self.client.post(reverse("whatsapp_otp_request"),{"resend":"1"}),reverse("whatsapp_otp_verify"))
            self.assertEqual(mock_send.call_count,1)

        with patch("gestion.views.send_whatsapp_text",return_value=True) as mock_send:
            unk=self.client.post(reverse("login"),{"username_0":"33","username_1":"06 99 99 99 99"})
            self.assertRedirects(unk,f"{reverse('login')}?etape=mot-de-passe")
            self.assertEqual(mock_send.call_count,0)

    def test_country_code_selector_and_phone_login_everywhere(self):
        from .whatsapp import combine_phone, split_phone
        self.assertEqual(combine_phone("33","06 52 68 98 95"),"33652689895")
        self.assertEqual(combine_phone("225","07 01 02 03 04"),"2250701020304")
        self.assertEqual(combine_phone("221","77 123 45 67"),"221771234567")
        self.assertEqual(combine_phone("33","+2250701020304"),"2250701020304")
        self.assertEqual(split_phone("0605914953"),("33","0605914953"))
        self.assertEqual(split_phone("+33652689895"),("33","0652689895"))
        self.assertEqual(split_phone("+2250701020304"),("225","0701020304"))
        self.assertEqual(split_phone("+221771234567"),("221","771234567"))

        for path in (reverse("login"),reverse("admission")):
            resp=self.client.get(path)
            self.assertEqual(resp.status_code,200)
            self.assertContains(resp,'class="phone-cc"')
            self.assertContains(resp,'<option value="33" selected>France (+33)</option>')

        adm_resp=self.client.post(reverse("admission"),{
            "first_name":"Awa","last_name":"Essai","email":"awa.essai@example.invalid",
            "phone_0":"225","phone_1":"07 01 02 03 04","kind":"volunteer","consent":"on",
        })
        self.assertRedirects(adm_resp,reverse("admission_done"))
        self.assertEqual(Admission.objects.get(email="awa.essai@example.invalid").phone,"+2250701020304")

        adm_empty=self.client.post(reverse("admission"),{
            "first_name":"Sam","last_name":"Essai","email":"sam.essai@example.invalid",
            "phone_0":"33","phone_1":"","kind":"volunteer","consent":"on",
        })
        self.assertRedirects(adm_empty,reverse("admission_done"))
        self.assertEqual(Admission.objects.get(email="sam.essai@example.invalid").phone,"")

        self.m.phone="+2250701020304"
        self.m.save(update_fields=["phone"])
        self.u.set_password("DemeyaPass2026!")
        self.u.last_login=timezone.now()
        self.u.save(update_fields=["password","last_login"])

        self.client.force_login(self.u)
        prof_resp=self.client.get(reverse("member_action",args=["profile"]))
        self.assertEqual(prof_resp.status_code,200)
        self.assertContains(prof_resp,'class="phone-cc"')
        self.assertContains(prof_resp,'<option value="225" selected>')

        self.client.logout()
        self.assertRedirects(self.client.post(reverse("login"),{"username_0":"225","username_1":"07 01 02 03 04"}),f"{reverse('login')}?etape=mot-de-passe")
        login_phone=self.client.post(reverse("login"),{"step":"password","password":"DemeyaPass2026!"})
        self.assertRedirects(login_phone,reverse("dashboard"))

        self.client.logout()
        self.assertRedirects(self.client.post(reverse("login"),{"username_0":"33","username_1":"root-test"}),f"{reverse('login')}?etape=mot-de-passe")
        login_admin=self.client.post(reverse("login"),{"step":"password","password":"test-secret-not-for-prod"})
        self.assertRedirects(login_admin,reverse("dashboard"))

    def test_public_donation_page_and_treasurer_validation(self):
        import os
        from unittest.mock import patch
        act=Activity.objects.create(
            title="Paniers solidaires",description="Collecte solidaire",category="solidarity",
            date=self.today,published=True,fundraising_goal=D("500.00"),fundraising_text="Aidez-nous à financer 20 paniers.",
        )
        get_resp=self.client.get(reverse("donate"))
        self.assertEqual(get_resp.status_code,200)
        self.assertContains(get_resp,"Faire un don")
        self.assertContains(get_resp,'class="phone-cc"')
        self.assertContains(get_resp,'data-amount="20"')
        self.assertContains(get_resp,"https://wa.me/33652689895")
        self.assertContains(get_resp,"Paniers solidaires")

        # Email or phone required
        missing_contact=self.client.post(reverse("donate"),{
            "amount":"25.00","status_kind":"pledge","method":"transfer",
            "first_name":"Ines","last_name":"Essai","phone_0":"33","phone_1":"","email":"","consent":"on",
        })
        self.assertEqual(missing_contact.status_code,200)
        self.assertEqual(PublicDonation.objects.count(),0)

        # Valid public donation creates pending record without incrementing raised until validated
        ok_resp=self.client.post(reverse("donate"),{
            "amount":"50.00","activity":act.pk,"status_kind":"sent","method":"transfer",
            "first_name":"Youssef","last_name":"Essai","phone_0":"33","phone_1":"06 11 22 33 44",
            "email":"youssef.essai@example.invalid","reference":"VIR-DON-2026","consent":"on",
        })
        self.assertRedirects(ok_resp,reverse("donate_done"))
        don=PublicDonation.objects.get(reference="VIR-DON-2026")
        self.assertEqual(don.state,"pending")
        self.assertEqual(don.phone,"+33611223344")
        act.refresh_from_db()
        self.assertEqual(act.raised,D("0.00"))

        with self.assertRaises(PermissionDenied):
            validate_public_donation(don.pk,self.u)

        entry=validate_public_donation(don.pk,self.admin)
        don.refresh_from_db()
        act.refresh_from_db()
        self.assertEqual(don.state,"validated")
        self.assertEqual(don.entry_id,entry.pk)
        self.assertEqual(entry.category,"donation")
        self.assertEqual(entry.direction,"in")
        self.assertEqual(act.raised,D("50.00"))
        self.assertEqual(act.fundraising_percent,10)

        # Refusing another pending donation leaves ledger untouched
        pledge=PublicDonation.objects.create(
            first_name="Nadia",last_name="Essai",email="nadia.essai@example.invalid",
            amount=D("30.00"),status_kind="pledge",method="transfer",consent=True,
        )
        refuse_public_donation(pledge.pk,self.admin)
        pledge.refresh_from_db()
        self.assertEqual(pledge.state,"refused")
        self.assertIsNone(pledge.entry_id)

        # Safe HTTPS donation URL and IBAN rendering
        with patch.dict(os.environ,{
            "ASSOCIATION_IBAN":"FR7600000000000000000000000",
            "ASSOCIATION_DONATION_URL":"https://www.helloasso.com/associations/demeya/formulaires/1",
        }):
            env_resp=self.client.get(reverse("donate"))
            self.assertContains(env_resp,"FR7600000000000000000000000")
            self.assertContains(env_resp,"https://www.helloasso.com/associations/demeya/formulaires/1")
        for bad_url in ("javascript:alert(1)","http://example.invalid/don"):
            with patch.dict(os.environ,{"ASSOCIATION_DONATION_URL":bad_url}):
                bad_url_resp=self.client.get(reverse("donate"))
                self.assertNotContains(bad_url_resp,bad_url)

    def test_president_can_add_member_directly_for_whatsapp_otp(self):
        from unittest.mock import patch
        self.u.is_staff=True
        self.u.save(update_fields=["is_staff"])
        Mandate.objects.create(member=self.m,role="president",start=date(self.year,1,1),end=date(self.year,12,31),reference="AG")

        self.client.force_login(self.u)
        dash=self.client.get(reverse("dashboard"))
        self.assertContains(dash,reverse("admin:gestion_member_add"))
        self.assertContains(dash,"+ Ajouter un membre")

        add_get=self.client.get(reverse("admin:gestion_member_add"))
        self.assertEqual(add_get.status_code,200)
        self.assertContains(add_get,'class="phone-cc"')
        self.assertContains(add_get,'<option value="33" selected>France (+33)</option>')
        self.assertNotContains(add_get,'name="user"')

        add_post=self.client.post(reverse("admin:gestion_member_add"),{
            "first_name":"Mariam","last_name":"Essai","phone_0":"33","phone_1":"06 44 55 66 77",
            "email":"mariam.essai@example.invalid","kind":"active","joined":str(self.today),
            "generate_current_dues":"on",
        })
        self.assertRedirects(add_post,reverse("admin:gestion_member_changelist"))
        new_member=Member.objects.get(last_name="Essai",first_name="Mariam")
        self.assertEqual(new_member.phone,"+33644556677")
        self.assertEqual(new_member.user.email,"mariam.essai@example.invalid")
        self.assertIsNone(new_member.user.last_login)
        self.assertFalse(new_member.user.has_usable_password())
        self.assertTrue(new_member.dues.filter(period__year=self.year).exists())

        dup_phone=self.client.post(reverse("admin:gestion_member_add"),{
            "first_name":"Autre","last_name":"Essai","phone_0":"33","phone_1":"06 44 55 66 77",
            "email":"autre.essai@example.invalid","kind":"volunteer","joined":str(self.today),
        })
        self.assertEqual(dup_phone.status_code,200)
        dup_email=self.client.post(reverse("admin:gestion_member_add"),{
            "first_name":"Autre","last_name":"Essai","phone_0":"33","phone_1":"06 88 99 00 11",
            "email":"mariam.essai@example.invalid","kind":"volunteer","joined":str(self.today),
        })
        self.assertEqual(dup_email.status_code,200)

        self.other.is_staff=True
        self.other.save(update_fields=["is_staff"])
        Mandate.objects.create(member=self.m2,role="treasurer",start=date(self.year,1,1),end=date(self.year,12,31),reference="AG")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("admin:gestion_member_add")).status_code,403)

        self.client.logout()
        with patch("gestion.views.send_whatsapp_text",return_value=True) as mock_send:
            otp_resp=self.client.post(reverse("login"),{"username_0":"33","username_1":"06 44 55 66 77"})
            self.assertRedirects(otp_resp,reverse("whatsapp_otp_verify"))
            self.assertEqual(mock_send.call_count,1)
        self.assertEqual(WhatsAppOTP.objects.get(user=new_member.user).purpose,"first_login")

    def test_president_one_click_admission_approval_and_refusal(self):
        from unittest.mock import patch
        self.u.is_staff=True
        self.u.save(update_fields=["is_staff"])
        Mandate.objects.create(member=self.m,role="president",start=date(self.year,1,1),end=date(self.year,12,31),reference="AG")
        adm=Admission.objects.create(
            first_name="Kadi",last_name="Essai",email="kadi.essai@example.invalid",
            phone="+33655443322",kind="active",consent=True,
        )

        self.client.logout()
        adm_login=self.client.get(reverse("admin:login"))
        self.assertRedirects(adm_login,f"{reverse('login')}?next={reverse('admin:index')}")

        self.client.force_login(self.u)
        chg_get=self.client.get(reverse("admin:gestion_admission_change",args=[adm.pk]))
        self.assertEqual(chg_get.status_code,200)
        self.assertContains(chg_get,"Admettre et créer le compte")
        self.assertContains(chg_get,"Refuser la candidature")
        self.assertContains(chg_get,"Validation Bureau du")
        self.assertContains(chg_get,"Type d&#x27;adhésion")
        self.assertContains(chg_get,"Décision")
        self.assertContains(chg_get,"Référence de décision")
        self.assertContains(chg_get,'class="phone-cc"')

        chg_post=self.client.post(reverse("admin:gestion_admission_change",args=[adm.pk]),{
            "phone_0":"33","phone_1":"06 55 44 33 22","decision_reference":"Bureau test",
            "_approve_admission":"Admettre et créer le compte",
        })
        self.assertRedirects(chg_post,reverse("admin:gestion_admission_changelist"))
        adm.refresh_from_db()
        self.assertEqual(adm.decision,"approved")
        self.assertIsNotNone(adm.member)
        self.assertEqual(adm.member.phone,"+33655443322")
        self.assertIsNone(adm.member.user.last_login)
        self.assertFalse(adm.member.user.has_usable_password())
        self.assertTrue(adm.member.dues.filter(period__year=self.year).exists())
        self.assertEqual(self.client.get(reverse("admin:gestion_admission_change",args=[adm.pk])).status_code,200)

        dup_adm=Admission.objects.create(
            first_name="Doublon",last_name="Essai",email="doublon.essai@example.invalid",
            phone="+33655443322",kind="volunteer",consent=True,
        )
        dup_post=self.client.post(reverse("admin:gestion_admission_change",args=[dup_adm.pk]),{
            "phone_0":"33","phone_1":"06 55 44 33 22","decision_reference":"Bureau test",
            "_approve_admission":"Admettre et créer le compte",
        })
        self.assertRedirects(dup_post,reverse("admin:gestion_admission_change",args=[dup_adm.pk]))
        dup_adm.refresh_from_db()
        self.assertEqual(dup_adm.decision,"pending")

        ref_post=self.client.post(reverse("admin:gestion_admission_change",args=[dup_adm.pk]),{
            "phone_0":"33","phone_1":"06 55 44 33 22","decision_reference":"Refus test",
            "_refuse_admission":"Refuser la candidature",
        })
        self.assertRedirects(ref_post,reverse("admin:gestion_admission_changelist"))
        dup_adm.refresh_from_db()
        self.assertEqual(dup_adm.decision,"refused")
        self.assertIsNone(dup_adm.member)

        self.other.is_staff=True
        self.other.save(update_fields=["is_staff"])
        Mandate.objects.create(member=self.m2,role="treasurer",start=date(self.year,1,1),end=date(self.year,12,31),reference="AG")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("admin:gestion_admission_change",args=[adm.pk])).status_code,403)

        self.client.logout()
        with patch("gestion.views.send_whatsapp_text",return_value=True) as mock_send:
            otp_resp=self.client.post(reverse("login"),{"username_0":"33","username_1":"06 55 44 33 22"})
            self.assertRedirects(otp_resp,reverse("whatsapp_otp_verify"))
            self.assertEqual(mock_send.call_count,1)

    def test_auto_matricule_generation_rule(self):
        self.assertEqual(self.m.matricule,f"{self.year}AE001")
        self.assertEqual(self.m2.matricule,f"{self.year}BE002")

        User=get_user_model()
        u6=User.objects.create_user("hist-006",email="hist006@example.invalid",password="test-pw")
        m6=Member.objects.create(
            user=u6,first_name="Ismael",last_name="Fictive",
            joined=date(2025,1,14),status_since=date(2025,1,14),matricule="2025IF006",
        )
        self.assertEqual(m6.matricule,"2025IF006")

        u7=User.objects.create_user("auto-007",email="auto007@example.invalid",password="test-pw")
        m7=Member.objects.create(
            user=u7,first_name="Élodie",last_name="Çamara",
            joined=date(2026,9,1),status_since=date(2026,9,1),
        )
        self.assertEqual(m7.matricule,"2026EC007")
        self.assertEqual(m7.code,"2026EC007")

        adm=Admission.objects.create(
            first_name="Moussa",last_name="Koné",email="moussa.kone@example.invalid",
            phone="+33677889900",kind="volunteer",consent=True,decision_reference="Bureau test",
        )
        m8=approve_admission(adm.pk,self.admin)
        self.assertEqual(m8.matricule,f"{self.today.year}MK008")

        self.client.force_login(self.admin)
        self.client.post(reverse("admin:gestion_member_add"),{
            "first_name":"Amina","last_name":"Diallo","phone_0":"33","phone_1":"06 99 88 77 66",
            "email":"amina.diallo@example.invalid","kind":"active","joined":str(self.today),
        })
        m9=Member.objects.get(first_name="Amina",last_name="Diallo")
        self.assertEqual(m9.matricule,f"{self.today.year}AD009")

    def test_pwa_manifest_icons_and_service_worker(self):
        import json
        manifest_resp=self.client.get(reverse("manifest"))
        self.assertEqual(manifest_resp.status_code,200)
        self.assertTrue(manifest_resp["Content-Type"].startswith("application/manifest+json"))
        data=json.loads(manifest_resp.content.decode("utf-8"))
        self.assertEqual(data["display"],"standalone")
        self.assertEqual(data["short_name"],"DÈMÈYA")
        self.assertEqual(data["start_url"],"/")
        self.assertIs(data["prefer_related_applications"],False)
        sizes_purposes={(icon["sizes"],icon["type"],icon["purpose"]) for icon in data["icons"]}
        self.assertIn(("192x192","image/png","any"),sizes_purposes)
        self.assertIn(("512x512","image/png","any"),sizes_purposes)
        self.assertIn(("512x512","image/png","maskable"),sizes_purposes)
        shortcut_urls={s["url"] for s in data["shortcuts"]}
        self.assertIn(reverse("dashboard"),shortcut_urls)
        self.assertIn(reverse("donate"),shortcut_urls)

        sw_resp=self.client.get(reverse("service_worker"))
        self.assertEqual(sw_resp.status_code,200)
        self.assertIn("javascript",sw_resp["Content-Type"])
        self.assertEqual(sw_resp["Service-Worker-Allowed"],"/")

        home_resp=self.client.get(reverse("home"))
        self.assertContains(home_resp,'rel="manifest" href="/manifest.webmanifest"')
        self.assertContains(home_resp,'rel="apple-touch-icon"')
        self.assertContains(home_resp,"data-pwa-install")
        self.assertContains(home_resp,"pwa-android-copy")

    def test_authenticated_floating_sidebar_and_no_header(self):
        anon_home=self.client.get(reverse("home"))
        self.assertContains(anon_home,'<header class="site-header">')
        self.assertNotContains(anon_home,'class="app-sidebar"')

        self.client.force_login(self.u)
        dash_resp=self.client.get(reverse("dashboard"))
        self.assertEqual(dash_resp.status_code,200)
        self.assertNotContains(dash_resp,'<header class="site-header">')
        self.assertContains(dash_resp,'class="app-sidebar"')
        self.assertContains(dash_resp,self.m.code)
        self.assertContains(dash_resp,"Ma carte &amp; photo")
        self.assertContains(dash_resp,reverse("logout"))

        auth_home=self.client.get(reverse("home"))
        self.assertEqual(auth_home.status_code,200)
        self.assertNotContains(auth_home,'<header class="site-header">')
        self.assertContains(auth_home,'class="app-sidebar"')

    def test_login_password_copy_paste_whitespace_and_identifier_fallback(self):
        self.m.phone="+33612345678"
        self.m.save(update_fields=["phone"])
        self.u.set_password("DemeyaTest2026!")
        self.u.last_login=timezone.now()
        self.u.save(update_fields=["password","last_login"])

        # Whitespace/tab from copying a table cell should still log in cleanly
        self.client.post(reverse("login"),{"username_0":"33","username_1":"06 12 34 56 78"})
        paste_resp=self.client.post(reverse("login"),{"step":"password","identifier":"+33612345678","password":"  DemeyaTest2026!\t"})
        self.assertRedirects(paste_resp,reverse("dashboard"))

        # Even if session login_identifier was lost, hidden identifier keeps step 2 working
        self.client.logout()
        s=self.client.session
        s.pop("login_identifier",None)
        s.save()
        fallback_resp=self.client.post(reverse("login"),{"step":"password","identifier":"+33612345678","password":"DemeyaTest2026!"})
        self.assertRedirects(fallback_resp,reverse("dashboard"))

    def test_member_choice_between_dues_and_debt_and_quick_treasurer_validation(self):
        from .services import record_member_debt
        LedgerEntry.objects.create(date=self.today,direction="in",category="grant",amount=D("800.00"),label="Subvention test",recorded_by=self.admin)
        # Reclasser une écriture other_out existante en dette sans changer la trésorerie
        old_out=LedgerEntry.objects.create(date=self.today,direction="out",category="other_out",amount=D("300.00"),label="Prêt historique test",recorded_by=self.admin)
        bal_before=balance()
        loan=record_member_debt(self.m.pk,None,None,"Prêt solidaire test","PV bureau",self.admin,source_entry_id=old_out.pk)
        self.assertEqual(balance(),bal_before)
        self.assertEqual(loan.state,"paid")
        self.assertEqual(loan.outstanding,D("300.00"))

        # Côté membre : choix explicite côté cotisation avec échéance ciblée
        self.client.force_login(self.u)
        page=self.client.get(reverse("member_action",args=["payment"]))
        self.assertContains(page,"Côté cotisation / adhésion")
        self.assertContains(page,"Côté dette / remboursement de prêt")
        target_due=self.m.dues.filter(kind="monthly").order_by("period")[2]
        r_dues=self.client.post(reverse("member_action",args=["payment"]),{
            "purpose":"dues","target_dues":[str(target_due.pk)],"amount":"20.00","date":str(self.today),"method":"transfer","reference":"COT-TEST",
        })
        self.assertRedirects(r_dues,reverse("dashboard"))
        p_dues=Payment.objects.get(reference="COT-TEST")
        self.assertEqual(list(p_dues.target_dues.values_list("pk",flat=True)),[target_due.pk])

        # Côté membre : choix explicite côté dette
        r_debt=self.client.post(reverse("member_action",args=["payment"]),{
            "purpose":"loan","loan":str(loan.pk),"amount":"120.00","date":str(self.today),"method":"transfer","reference":"DET-1",
        })
        self.assertRedirects(r_debt,reverse("dashboard"))
        p_debt=Payment.objects.get(reference="DET-1")
        self.assertEqual(p_debt.purpose,"loan")
        self.assertEqual(p_debt.loan_id,loan.pk)

        # Validation en 1 clic par le trésorier depuis le tableau de bord
        self.client.force_login(self.admin)
        dash=self.client.get(reverse("dashboard"))
        self.assertContains(dash,"Déclarations de paiement à valider")
        self.assertRedirects(self.client.post(reverse("review_payment_quick",args=[p_dues.pk]),{"decision":"validate"}),reverse("dashboard"))
        target_due.refresh_from_db()
        self.assertEqual(target_due.outstanding,ZERO)

        self.assertRedirects(self.client.post(reverse("review_payment_quick",args=[p_debt.pk]),{"decision":"validate"}),reverse("dashboard"))
        loan.refresh_from_db()
        self.assertEqual(loan.outstanding,D("180.00"))
        self.assertEqual(loan.state,"paid")

        # Reçu PDF pour remboursement de dette
        self.client.force_login(self.u)
        receipt=self.client.get(reverse("payment_receipt",args=[p_debt.pk]))
        self.assertEqual(receipt.status_code,200)
        self.assertTrue(b"".join(receipt.streaming_content).startswith(b"%PDF-"))

        # Saisie directe par le trésorier pour solder la dette (fermeture automatique du prêt)
        self.client.force_login(self.admin)
        direct=self.client.post(reverse("record_direct_payment"),{
            "member":str(self.m.pk),"purpose":"loan","loan":str(loan.pk),"amount":"180.00","date":str(self.today),"method":"transfer","reference":"DET-SOLDE",
        })
        self.assertRedirects(direct,reverse("dashboard"))
        loan.refresh_from_db()
        self.assertEqual(loan.outstanding,ZERO)
        self.assertEqual(loan.state,"closed")

    def test_annual_policy_auto_rollover_and_december_next_year_opening(self):
        from django.core.management import call_command
        from .services import ensure_annual_policy

        Policy.objects.filter(year=self.year+1).delete()
        dec_day=date(self.year,12,18)
        call_command("appliquer_bascules_impayes","--date",str(dec_day))
        next_policy=Policy.objects.get(year=self.year+1)
        self.assertEqual(next_policy.monthly,self.policy.monthly)
        self.assertEqual(next_policy.admission_fee,self.policy.admission_fee)
        self.assertFalse(Due.objects.filter(period__year=self.year+1).exists())

        _,created=ensure_annual_policy(self.year+1)
        self.assertFalse(created)

    def test_whatsapp_automatic_notifications_and_unattached_loan_banner(self):
        from unittest.mock import patch
        from .services import notify

        self.m.phone="+33611111111"
        self.m.save(update_fields=["phone"])
        self.m2.phone="+33622222222"
        self.m2.save(update_fields=["phone"])
        Mandate.objects.create(member=self.m2,role="treasurer",start=date(self.year,1,1),end=date(self.year+1,12,31),reference="Mandat test")
        Mandate.objects.create(member=self.m,role="president",start=date(self.year,1,1),end=date(self.year+1,12,31),reference="Mandat test")

        unattached=LedgerEntry.objects.create(
            date=self.today,direction="out",category="other_out",amount=D("500.00"),
            label="Prêt Août 2026 (dossier prêt à ouvrir)",recorded_by=self.admin,
        )
        self.client.force_login(self.admin)
        dash=self.client.get(reverse("dashboard"))
        self.assertContains(dash,"Prêt(s) ou dette(s) déjà comptabilisés à rattacher")
        self.assertContains(dash,f"{reverse('record_debt')}?source={unattached.pk}")
        debt_prefill=self.client.get(f"{reverse('record_debt')}?source={unattached.pk}")
        self.assertEqual(debt_prefill.status_code,200)
        self.assertContains(debt_prefill,"Prêt Août 2026")

        sent=[]
        with patch("gestion.whatsapp.send_whatsapp_text",side_effect=lambda p,msg: sent.append((p,msg)) or True):
            # Une candidature alerte le président / secrétaire sur WhatsApp
            self.client.logout()
            with self.captureOnCommitCallbacks(execute=True):
                self.assertRedirects(self.client.post(reverse("admission"),{
                    "first_name":"Nouvelle","last_name":"Recrue","email":"recrue@example.invalid","kind":"volunteer","consent":"on",
                }),reverse("admission_done"))
            self.assertTrue(any(p=="33611111111" and "Nouvelle candidature" in m for p,m in sent))

            # Un paiement déclaré par le membre alerte le trésorier sur WhatsApp
            self.client.force_login(self.u)
            with self.captureOnCommitCallbacks(execute=True):
                self.assertRedirects(self.client.post(reverse("member_action",args=["payment"]),{
                    "purpose":"dues","amount":"20.00","date":str(self.today),"method":"transfer","reference":"WA-AUTO-1",
                }),reverse("dashboard"))
            self.assertTrue(any(p=="33622222222" and "WA-AUTO-1" not in m and "Nouvelle déclaration" in m for p,m in sent))

            # La notification interne dédupliquée n'envoie le WhatsApp qu'une seule fois
            before=len(sent)
            with self.captureOnCommitCallbacks(execute=True):
                notify(self.m,"wa-idempotent-key","Message test WhatsApp")
                notify(self.m,"wa-idempotent-key","Message test WhatsApp")
            self.assertEqual(sum(1 for p,m in sent[before:] if p=="33611111111" and "Message test WhatsApp" in m),1)
