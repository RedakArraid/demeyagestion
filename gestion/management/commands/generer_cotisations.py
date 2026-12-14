from django.core.management.base import BaseCommand,CommandError
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from gestion.models import Member
from gestion.services import generate_dues

class Command(BaseCommand):
    help="Génère les échéances d'un exercice paramétré (idempotent)."
    def add_arguments(self,parser):
        parser.add_argument("--year",type=int,default=timezone.localdate().year)
    @transaction.atomic
    def handle(self,*args,**options):
        try:
            n=sum(generate_dues(m,options["year"]) for m in Member.objects.all())
        except ValidationError as e:
            raise CommandError("; ".join(e.messages))
        self.stdout.write(self.style.SUCCESS(f"{n} échéance(s) créée(s)."))
