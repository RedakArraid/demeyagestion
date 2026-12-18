from datetime import date
import signal
import time
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from gestion.models import Due, FiscalClose, Member, Policy, ZERO
from gestion.services import ensure_annual_policy, generate_dues, notify
from gestion.status_workflow import apply_automatic_arrears_switches


class Command(BaseCommand):
    help = "Génère les échéances ouvertes, applique les bascules automatiques vers bénévole le 15 du 4e mois impayé et prépare les notifications internes."

    def add_arguments(self, parser):
        parser.add_argument("--date", help="Date de référence YYYY-MM-DD (défaut : aujourd'hui).")
        parser.add_argument("--daemon", action="store_true", help="Exécute la vérification en continu.")
        parser.add_argument("--interval", type=int, default=3600, help="Intervalle entre deux vérifications en secondes (défaut : 3600).")

    def run_once(self, ref_date=None):
        today = ref_date or timezone.localdate()
        ensure_annual_policy(today.year)
        if today.month == 12:
            ensure_annual_policy(today.year + 1)
        created_dues = 0
        if Policy.objects.filter(year=today.year).exists() and not FiscalClose.objects.filter(year=today.year).exists():
            for member in Member.objects.filter(active=True):
                created_dues += generate_dues(member, today.year)
        switched = apply_automatic_arrears_switches(today=today)
        notified = 0
        for due in Due.objects.filter(deadline__lt=today, member__active=True).select_related("member"):
            if due.outstanding > ZERO:
                _, created = notify(
                    due.member,
                    f"due-{due.pk}-late",
                    f"Une échéance de {due.get_kind_display().lower()} ({due.period:%m/%Y}) reste à régulariser. Consultez votre espace.",
                )
                notified += int(created)
        return created_dues, len(switched), notified

    def handle(self, *args, **options):
        ref_date = None
        if options.get("date"):
            try:
                ref_date = date.fromisoformat(options["date"])
            except ValueError as exc:
                raise CommandError("Format de date invalide (attendu YYYY-MM-DD).") from exc
        if not options.get("daemon"):
            created_dues, switched_count, notified = self.run_once(ref_date=ref_date)
            self.stdout.write(
                self.style.SUCCESS(
                    f"{created_dues} échéance(s) générée(s), {switched_count} bascule(s) automatique(s) effectuée(s), {notified} notification(s)."
                )
            )
            return

        running = True

        def stop_handler(_signum, _frame):
            nonlocal running
            running = False

        signal.signal(signal.SIGTERM, stop_handler)
        signal.signal(signal.SIGINT, stop_handler)
        interval = max(60, int(options.get("interval") or 3600))
        self.stdout.write(self.style.SUCCESS(f"Planificateur des bascules automatiques démarré (intervalle {interval}s)."))
        while running:
            try:
                created_dues, switched_count, notified = self.run_once()
                self.stdout.write(
                    f"[{timezone.now():%Y-%m-%d %H:%M}] échéances={created_dues}, bascules={switched_count}, notifications={notified}"
                )
            except Exception as exc:
                self.stderr.write(f"[{timezone.now():%Y-%m-%d %H:%M}] erreur: {exc}")
            for _ in range(interval):
                if not running:
                    break
                time.sleep(1)
