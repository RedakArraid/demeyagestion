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
from .services import (generate_dues,validate_payment,reconcile,approve_aid,aid_eligibility,
    reverse_entry,approve_status,balance,repay_loan,approve_loan,disburse_loan,approve_admission,disburse_aid)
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
