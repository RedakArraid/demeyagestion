from datetime import date
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError, PermissionDenied
from django.test import TestCase
from django.urls import reverse
from .models import Member,Mandate,Policy,StatusChange,Payment,Notification
from .permissions import roles
from .services import generate_dues,validate_payment,total_due,aid_wait
from .status_workflow import (submit_status_change,history_state,status_summary,board_voters,open_status_vote,
    cast_status_vote,decide_status,record_vote_absence,record_contribution_reminder,arrears_reasons,ballot_summary,
    arrears_watch,apply_automatic_arrears_switches)

D=Decimal

class StatusWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User=get_user_model()
        cls.start=date(2026,1,1)
        cls.end=date(2026,12,31)
        cls.tech=User.objects.create_superuser("tech-status","tech@example.invalid","test-password-technical")
        def member(name,kind="active"):
            user=User.objects.create_user(name,password="test-password")
            return Member.objects.create(user=user,first_name=name,last_name="Fictif",kind=kind,initial_kind=kind,joined=cls.start,status_since=cls.start)
        cls.president=member("president-status")
        cls.treasurer=member("treasurer-status")
        cls.secretary=member("secretary-status","volunteer")
        cls.community=member("community-status")
        cls.subject=member("subject-status")
        cls.volunteer=member("volunteer-status","volunteer")
        for m,role in [(cls.president,"president"),(cls.treasurer,"treasurer"),(cls.secretary,"secretary"),(cls.community,"community")]:
            Mandate.objects.create(member=m,role=role,start=cls.start,end=cls.end,reference="PV fictif")
        Policy.objects.create(year=2026,decision_reference="Tarif fictif")
        for m in [cls.subject,cls.volunteer,cls.treasurer]:
            generate_dues(m,2026)

    def setUp(self):
        self.clock=patch("django.utils.timezone.localdate",return_value=date(2026,9,20))
        self.today=self.clock.start()
        self.addCleanup(self.clock.stop)

    def move(self,day):
        self.today.return_value=day

    def request(self,m,target,actor=None):
        return submit_status_change(m.pk,actor or m.user,target,"Demande fictive")

    def unanimous(self,change):
        open_status_vote(change.pk,self.president.user)
        cast_status_vote(change.pk,self.president.user,"yes")
        cast_status_vote(change.pk,self.treasurer.user,"yes")

    def apply(self,change):
        self.unanimous(change)
        decide_status(change.pk,self.president.user,True,"PV fictif")

    def pay_all(self,member):
        amount=sum((d.outstanding for d in member.dues.all()),D("0"))
        if amount:
            payment=Payment.objects.create(member=member,amount=amount,date=self.today.return_value,method="transfer")
            validate_payment(payment.pk,self.treasurer.user)

    def test_staff_initiates_written_request_member_sees_pending(self):
        with self.assertRaises(PermissionDenied):
            submit_status_change(self.subject.pk,self.treasurer.user,"volunteer","Motif",origin="staff",reference="Courrier")
        with self.assertRaises(PermissionDenied):
            submit_status_change(self.subject.pk,self.volunteer.user,"volunteer","Motif")
        with self.assertRaises(ValidationError):
            submit_status_change(self.subject.pk,self.secretary.user,"volunteer","Motif",origin="staff")
        change=submit_status_change(self.subject.pk,self.secretary.user,"volunteer","Motif",origin="staff",reference="Courrier 1")
        self.assertEqual(change.origin,"staff")
        self.assertEqual(change.requested_by,self.secretary.user)
        self.assertEqual(change.decision,"pending")
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.kind,"active")
        with self.assertRaises(ValidationError):
            self.request(self.subject,"volunteer")
        self.client.force_login(self.subject.user)
        self.assertContains(self.client.get(reverse("dashboard")),"Ma situation associative")
        self.assertContains(self.client.get(reverse("dashboard")),"suivre le dossier")
        self.assertEqual(self.client.get(reverse("status_case",args=[change.pk])).status_code,200)
        self.client.force_login(self.volunteer.user)
        self.assertEqual(self.client.get(reverse("status_case",args=[change.pk])).status_code,403)
        self.assertEqual(self.client.get(reverse("status_cases")).status_code,403)
        self.client.force_login(self.secretary.user)
        self.assertEqual(self.client.get(reverse("status_cases")).status_code,200)
        self.assertEqual(self.client.get(reverse("status_propose")).status_code,200)

    def test_member_submission_requires_reason_and_keeps_status(self):
        self.client.force_login(self.subject.user)
        url=reverse("member_action",args=["status"])
        response=self.client.post(url,{"target":"volunteer","reason":""})
        self.assertEqual(response.status_code,200)
        self.assertFalse(StatusChange.objects.exists())
        response=self.client.post(url,{"target":"volunteer","reason":"Motif","decision":"approved","member":self.volunteer.pk})
        self.assertRedirects(response,reverse("dashboard"))
        change=StatusChange.objects.get()
        self.assertEqual(change.member,self.subject)
        self.assertEqual(change.requested_by,self.subject.user)
        self.assertEqual(change.decision,"pending")
        self.assertEqual(Member.objects.get(pk=self.subject.pk).kind,"active")

    def test_vote_access_and_majority(self):
        change=self.request(self.subject,"volunteer")
        self.assertEqual(set(board_voters()),{self.president.user_id,self.treasurer.user_id})
        with self.assertRaises(PermissionDenied):
            open_status_vote(change.pk,self.secretary.user)
        open_status_vote(change.pk,self.president.user)
        self.client.force_login(self.president.user)
        self.assertContains(self.client.get(reverse("status_case",args=[change.pk])),"Mon vote")
        for user in [self.secretary.user,self.community.user,self.tech]:
            with self.assertRaises(PermissionDenied):
                cast_status_vote(change.pk,user,"yes")
        cast_status_vote(change.pk,self.president.user,"yes")
        with self.assertRaises(ValidationError):
            cast_status_vote(change.pk,self.president.user,"no")
        with self.assertRaises(ValidationError):
            decide_status(change.pk,self.president.user,True,"PV")
        cast_status_vote(change.pk,self.treasurer.user,"no")
        with self.assertRaises(PermissionDenied):
            decide_status(change.pk,self.treasurer.user,True,"PV")
        with self.assertRaises(ValidationError):
            decide_status(change.pk,self.president.user,True,"PV")
        decide_status(change.pk,self.president.user,False,"PV")
        change.refresh_from_db()
        self.assertEqual(change.decision,"refused")
        self.assertEqual(Member.objects.get(pk=self.subject.pk).kind,"active")

    def test_active_path_and_two_year_renewal(self):
        change=self.request(self.subject,"volunteer")
        old_dues=total_due(self.subject,self.today.return_value)
        self.apply(change)
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.kind,"volunteer")
        self.assertEqual(total_due(self.subject,self.today.return_value),old_dues)
        self.assertFalse(self.subject.dues.filter(kind="monthly",period__gt=date(2026,9,1)).exists())
        self.assertEqual(history_state(self.subject)["initial_remaining"],2)
        self.move(date(2026,10,20))
        back=self.request(self.subject,"active")
        self.unanimous(back)
        with self.assertRaises(ValidationError):
            decide_status(back.pk,self.president.user,True,"PV")
        self.pay_all(self.subject)
        decide_status(back.pk,self.president.user,True,"PV")
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.kind,"active")
        self.assertTrue(self.subject.dues.filter(kind="monthly",period=date(2026,10,1)).exists())
        self.assertTrue(self.subject.dues.filter(kind="monthly",period=date(2026,12,1)).exists())
        self.assertEqual(aid_wait(self.subject,date(2026,10,20))[1],3)
        self.move(date(2026,11,20))
        self.apply(self.request(self.subject,"volunteer"))
        self.subject.refresh_from_db()
        info=history_state(self.subject)
        self.assertEqual(info["initial_remaining"],0)
        self.assertEqual(info["next_return"],date(2028,11,20))
        self.move(date(2028,11,19))
        with self.assertRaises(ValidationError):
            self.request(self.subject,"active")
        self.move(date(2028,11,20))
        self.assertEqual(self.request(self.subject,"active").decision,"pending")

    def test_initial_volunteer_gets_six_month_carence(self):
        self.pay_all(self.volunteer)
        self.apply(self.request(self.volunteer,"active"))
        self.volunteer.refresh_from_db()
        summary=status_summary(self.volunteer)
        self.assertEqual(summary["aid_delay"],6)
        self.assertEqual(summary["aid_date"],date(2027,3,20))
        self.assertFalse(summary["aid_eligible"])
        self.assertEqual(summary["monthly"],D("20"))
        self.assertEqual(summary["initial_remaining"],1)

    def test_reminder_requires_three_months_and_original_debt(self):
        with self.assertRaises(PermissionDenied):
            record_contribution_reminder(self.subject.pk,self.secretary.user,date(2026,6,20),"Mail")
        r=record_contribution_reminder(self.subject.pk,self.treasurer.user,date(2026,6,20),"Mail écrit")
        self.assertTrue(arrears_reasons(r,date(2026,9,19)))
        self.assertFalse(arrears_reasons(r,date(2026,9,20)))
        self.client.force_login(self.treasurer.user)
        self.assertContains(self.client.get(reverse("status_cases")),"Signalement possible")
        response=self.client.post(reverse("status_signal",args=[r.pk]))
        change=StatusChange.objects.get()
        self.assertRedirects(response,reverse("status_case",args=[change.pk]))
        self.assertEqual(change.reminder,r)
        self.assertEqual(change.origin,"arrears")
        self.assertEqual(Member.objects.get(pk=self.subject.pk).kind,"active")
        self.unanimous(change)
        self.pay_all(self.subject)
        with self.assertRaises(ValidationError):
            decide_status(change.pk,self.president.user,True,"PV")
        decide_status(change.pk,self.president.user,False,"PV",note="Dette régularisée")
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.kind,"active")

    def test_arrears_applies_only_after_collective_decision(self):
        r=record_contribution_reminder(self.subject.pk,self.treasurer.user,date(2026,6,20),"Mail")
        self.move(date(2026,9,19))
        with self.assertRaises(ValidationError):
            submit_status_change(self.subject.pk,self.treasurer.user,"volunteer","Impayés",origin="arrears",reminder_id=r.pk)
        self.move(date(2026,9,20))
        change=submit_status_change(self.subject.pk,self.treasurer.user,"volunteer","Impayés",origin="arrears",reminder_id=r.pk)
        self.assertEqual(change.decision,"pending")
        self.apply(change)
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.kind,"volunteer")
        self.assertGreater(total_due(self.subject,self.today.return_value),D("0"))
        self.assertTrue(Notification.objects.filter(member=self.subject,key=f"status-{change.pk}-approved").exists())

    def test_prepaid_future_cotisations_block_switch(self):
        self.pay_all(self.subject)
        change=self.request(self.subject,"volunteer")
        self.unanimous(change)
        with self.assertRaises(ValidationError):
            decide_status(change.pk,self.president.user,True,"PV")
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.kind,"active")
        self.assertEqual(self.subject.dues.count(),13)

    def test_vote_roster_change(self):
        change=self.request(self.subject,"volunteer")
        self.unanimous(change)
        mandate=Mandate.objects.get(member=self.treasurer,role="treasurer")
        mandate.terminated_on=self.today.return_value
        mandate.save(update_fields=["terminated_on"])
        self.assertNotIn("treasurer",roles(self.treasurer.user))
        with self.assertRaises(ValidationError):
            decide_status(change.pk,self.president.user,True,"PV")
        open_status_vote(change.pk,self.president.user)
        change.refresh_from_db()
        self.assertEqual(change.vote_round,2)
        self.assertEqual(change.votes.count(),3)
        cast_status_vote(change.pk,self.president.user,"yes")
        decide_status(change.pk,self.president.user,True,"PV")

    def test_absence_recorded_with_reference(self):
        change=self.request(self.subject,"volunteer")
        open_status_vote(change.pk,self.president.user)
        with self.assertRaises(ValidationError):
            record_vote_absence(change.pk,self.president.user,self.treasurer.user_id,"")
        record_vote_absence(change.pk,self.president.user,self.treasurer.user_id,"PV absence")
        cast_status_vote(change.pk,self.president.user,"yes")
        change.refresh_from_db()
        self.assertTrue(ballot_summary(change)["complete"])
        self.assertTrue(ballot_summary(change)["majority"])
        decide_status(change.pk,self.president.user,True,"PV")

    def test_automatic_switch_to_volunteer_on_15th_of_4th_unpaid_month(self):
        from django.core.management import call_command
        # Régler janvier à mai 2026 pour subject : il reste juin, juillet, août, septembre (4e mois impayé = septembre)
        first_five=sum((d.outstanding for d in self.subject.dues.filter(period__lte=date(2026,5,1))),D("0"))
        p=Payment.objects.create(member=self.subject,amount=first_five,date=date(2026,5,15),method="transfer")
        validate_payment(p.pk,self.treasurer.user)

        # Le 14 septembre 2026 (veille du 15 du 4e mois impayé) : aucune bascule
        self.assertFalse(arrears_watch(self.subject,date(2026,9,14))["due_now"])
        switched_early=apply_automatic_arrears_switches(today=date(2026,9,14))
        self.assertFalse(any(c.member_id==self.subject.pk for c in switched_early))
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.kind,"active")

        # Le 15 septembre 2026 : subject et treasurer (tout impayé depuis janv.) basculent automatiquement,
        # les dettes jusqu'à la bascule sont conservées, les mois futurs impayés sont supprimés, et le mandat treasurer est terminé.
        switched=apply_automatic_arrears_switches(today=date(2026,9,15))
        self.assertTrue(any(c.member_id==self.subject.pk for c in switched))
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.kind,"volunteer")
        self.assertEqual(self.subject.status_since,date(2026,9,15))
        self.assertTrue(history_state(self.subject)["valid"])
        self.assertFalse(self.subject.dues.filter(kind="monthly",period__gt=date(2026,9,1)).exists())
        self.assertEqual(self.subject.dues.filter(kind="monthly").count(),9)
        self.assertEqual(total_due(self.subject,date(2026,9,15)),D("80.00"))
        auto_change=self.subject.changes.get(origin="auto_arrears")
        self.assertEqual(auto_change.decision,"approved")
        self.assertTrue(Notification.objects.filter(member=self.subject,key=f"status-{auto_change.pk}-auto-arrears").exists())

        # Le 15 du 4e mois pour treasurer résilie son mandat de trésorier
        self.treasurer.refresh_from_db()
        self.assertEqual(self.treasurer.kind,"volunteer")
        self.assertEqual(Mandate.objects.get(member=self.treasurer,role="treasurer").terminated_on,date(2026,4,15))

        # Idempotence : un second appel de la commande ne crée aucune bascule en double
        call_command("appliquer_bascules_impayes","--date","2026-09-15")
        self.assertEqual(self.subject.changes.filter(origin="auto_arrears").count(),1)
