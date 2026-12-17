from datetime import date
from decimal import Decimal
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone
from gestion.models import Activity, LedgerEntry, Loan, Mandate, Member, Payment, Policy, ZERO
from gestion.services import generate_dues, record_member_debt, validate_payment

DEMO_PASSWORD = "DemeyaTest2026!"


class Command(BaseCommand):
    help = "Jeu de données fictif complet et idempotent pour les essais en mode DEBUG."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Démo interdite en production.")

        today = timezone.localdate()
        now = timezone.now()
        Policy.objects.get_or_create(
            year=today.year,
            defaults={"decision_reference": "Démonstration fictive"},
        )

        User = get_user_model()
        specs = [
            ("demo-president", "Camille", "Exemple", "active", "+33600000010", "president"),
            ("demo-vice-president", "Sacha", "Exemple", "active", "+33600000011", "vice_president"),
            ("demo-tresorier", "Alex", "Exemple", "active", "+33600000012", "treasurer"),
            ("demo-secretaire", "Lou", "Exemple", "active", "+33600000013", "secretary"),
            ("demo-community", "Noor", "Exemple", "active", "+33600000014", "community"),
            ("demo-membre", "Morgan", "Exemple", "active", "+33600000001", None),
            ("demo-benevole", "Charlie", "Exemple", "volunteer", "+33600000002", None),
        ]

        for username, first, last, kind, phone, role in specs:
            u, _ = User.objects.get_or_create(
                username=username,
                defaults={
                    "first_name": first,
                    "last_name": last,
                    "email": f"{username}@example.invalid",
                    "is_staff": bool(role),
                    "is_active": True,
                },
            )
            u.first_name = first
            u.last_name = last
            u.is_staff = bool(role)
            u.is_active = True
            u.last_login = now
            u.set_password(DEMO_PASSWORD)
            u.save(update_fields=["first_name", "last_name", "is_staff", "is_active", "last_login", "password"])

            m, _ = Member.objects.get_or_create(
                user=u,
                defaults={
                    "first_name": first,
                    "last_name": last,
                    "kind": kind,
                    "initial_kind": kind,
                    "joined": date(today.year, 1, 1),
                    "status_since": date(today.year, 1, 1),
                    "active": True,
                    "phone": phone,
                },
            )
            m.first_name = first
            m.last_name = last
            m.kind = kind
            m.status_since = date(today.year, 1, 1)
            m.active = True
            m.phone = phone
            m.changes.filter(origin="auto_arrears").delete()
            m.save(update_fields=["first_name", "last_name", "kind", "status_since", "active", "phone"])

            if role:
                has_active_mandate = (
                    Mandate.objects.filter(member=m, role=role, start__lte=today, end__gte=today)
                    .filter(Q(terminated_on__isnull=True) | Q(terminated_on__gt=today))
                    .exists()
                )
                if not has_active_mandate:
                    Mandate.objects.create(
                        member=m,
                        role=role,
                        start=date(today.year, 1, 1),
                        end=date(today.year + 1, 12, 31),
                        reference="Mandat fictif",
                    )
            generate_dues(m, today.year)
            self.stdout.write(f"{username} ({phone}) : {DEMO_PASSWORD}")

        admin_u, _ = User.objects.get_or_create(
            username="admin",
            defaults={"email": "admin@example.invalid", "is_staff": True, "is_superuser": True, "is_active": True},
        )
        admin_u.is_staff = True
        admin_u.is_superuser = True
        admin_u.is_active = True
        admin_u.last_login = now
        admin_u.set_password(DEMO_PASSWORD)
        admin_u.save(update_fields=["is_staff", "is_superuser", "is_active", "last_login", "password"])
        self.stdout.write(f"admin : {DEMO_PASSWORD}")

        nouveau_u, _ = User.objects.get_or_create(
            username="demo-nouveau",
            defaults={"first_name": "Nouveau", "last_name": "Test", "email": "nouveau@example.invalid", "is_active": True},
        )
        nouveau_u.set_unusable_password()
        nouveau_u.last_login = None
        nouveau_u.is_active = True
        nouveau_u.save(update_fields=["password", "last_login", "is_active"])
        nouveau_m, _ = Member.objects.get_or_create(
            user=nouveau_u,
            defaults={
                "first_name": "Nouveau",
                "last_name": "Test",
                "kind": "active",
                "initial_kind": "active",
                "joined": date(today.year, 1, 1),
                "status_since": date(today.year, 1, 1),
                "active": True,
                "phone": "+33600000099",
            },
        )
        nouveau_m.kind = "active"
        nouveau_m.status_since = date(today.year, 1, 1)
        nouveau_m.phone = "+33600000099"
        nouveau_m.active = True
        nouveau_m.changes.filter(origin="auto_arrears").delete()
        nouveau_m.save(update_fields=["kind", "status_since", "phone", "active"])
        generate_dues(nouveau_m, today.year)

        treasurer = User.objects.get(username="demo-tresorier")
        if not LedgerEntry.objects.filter(category="grant", label="Dotation initiale démonstration").exists():
            LedgerEntry.objects.create(
                date=date(today.year, 1, 2),
                direction="in",
                category="grant",
                amount=Decimal("1500.00"),
                label="Dotation initiale démonstration",
                recorded_by=treasurer,
            )

        cutoff_period = date(today.year, max(1, today.month - 1), 1)
        for uname in ("demo-president", "demo-vice-president", "demo-tresorier", "demo-secretaire", "demo-community", "demo-nouveau"):
            m = Member.objects.get(user__username=uname)
            to_pay = sum((d.outstanding for d in m.dues.filter(period__lte=cutoff_period)), ZERO)
            if to_pay > ZERO:
                p = Payment.objects.create(member=m, purpose="dues", amount=to_pay, date=today, method="transfer", note="Règlement démo à jour")
                validate_payment(p.pk, treasurer)

        demo_member = Member.objects.get(user__username="demo-membre")
        if today.month > 2:
            keep_from = date(today.year, today.month - 1, 1)
            old_due = sum((d.outstanding for d in demo_member.dues.filter(period__lt=keep_from)), ZERO)
            if old_due > ZERO:
                p = Payment.objects.create(member=demo_member, purpose="dues", amount=old_due, date=today, method="transfer", note="Cotisations démo antérieures")
                validate_payment(p.pk, treasurer)
        if not demo_member.loans.filter(state="paid").exists():
            record_member_debt(
                member_id=demo_member.pk,
                amount=Decimal("200.00"),
                day=today,
                reason="Prêt de démonstration à rembourser",
                decision_reference="Démo DÈMÈYA",
                actor=treasurer,
            )

        Activity.objects.get_or_create(
            title="Exemple : journée de solidarité",
            defaults={
                "date": today,
                "category": "solidarity",
                "description": "Activité de démonstration, sans données réelles.",
                "published": True,
            },
        )
