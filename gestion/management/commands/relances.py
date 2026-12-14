from django.core.management.base import BaseCommand
from django.utils import timezone
from gestion.models import Due, ZERO
from gestion.services import notify

class Command(BaseCommand):
    help="Prépare une notification interne par échéance dépassée. N'envoie aucun message externe."
    def handle(self,*args,**options):
        today=timezone.localdate()
        n=0
        for due in Due.objects.filter(deadline__lt=today,member__active=True).select_related("member"):
            if due.outstanding > ZERO:
                _,created=notify(due.member,f"due-{due.pk}-late",f"Une échéance de {due.get_kind_display().lower()} ({due.period:%m/%Y}) reste à régulariser. Consultez votre espace.")
                n+=created
        self.stdout.write(self.style.SUCCESS(f"{n} nouvelle(s) notification(s). Les rappels écrits officiels restent à enregistrer par le bureau."))
