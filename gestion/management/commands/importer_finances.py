import csv
from datetime import date
from decimal import Decimal,InvalidOperation
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from gestion.models import Member,Payment,LedgerEntry,Audit
from gestion.services import validate_payment,open_year,audit
from gestion.permissions import can,FINANCE

class Command(BaseCommand):
    help="Importe les lignes d'un CSV révisé avec dates et catégories confirmées. Aperçu par défaut, prêt/aide à traiter avec dossiers dédiés."
    def add_arguments(self,p):
        p.add_argument("file");p.add_argument("--actor",required=True);p.add_argument("--apply",action="store_true")
    @transaction.atomic
    def handle(self,*args,**o):
        actor=get_user_model().objects.filter(username=o["actor"],is_active=True).first()
        if not actor or not can(actor,FINANCE): raise CommandError("Acteur financier autorisé requis.")
        n=0;skipped=0;seen=set()
        try:
            with open(o["file"],encoding="utf-8-sig",newline="") as f:
                reader=csv.DictReader(f,delimiter=";")
                required={"source","date","category","amount","label","member_code","confirmed"}
                if not required<=set(reader.fieldnames or []): raise ValueError("En-têtes incomplets.")
                for row in reader:
                    if row["confirmed"].strip().lower() not in ("oui","yes","1"):
                        skipped+=1;continue
                    key=row["source"].strip()
                    if not key or len(key)>80 or key in seen: raise ValueError(f"Identifiant source invalide/dupliqué : ligne {reader.line_num}")
                    seen.add(key)
                    if Audit.objects.filter(action="import.finance",object_id=key).exists():
                        skipped+=1;continue
                    day=date.fromisoformat(row["date"]);open_year(day)
                    amount=Decimal(row["amount"].replace(" ","").replace(",","."))
                    if not amount.is_finite() or amount<=0 or amount!=amount.quantize(Decimal("0.01")):
                        raise ValueError(f"Montant invalide : ligne {reader.line_num}")
                    category=row["category"].strip(); label=row["label"].strip()
                    if not label: raise ValueError(f"Libellé obligatoire : ligne {reader.line_num}")
                    member=None
                    if row["member_code"].strip():
                        number=row["member_code"].strip().removeprefix("DEM-")
                        member=Member.objects.get(number=number)
                    if category=="dues":
                        if not member: raise ValueError(f"Adhérent obligatoire : ligne {reader.line_num}")
                        p=Payment.objects.create(member=member,amount=amount,date=day,method="other",reference=key,note="Import historique contrôlé")
                        entry=validate_payment(p.pk,actor)
                    elif category in {"donation","grant","other_in","opening","activity","bank_fee","operations","other_out"}:
                        entry=LedgerEntry.objects.create(date=day,direction="in" if category in LedgerEntry.INCOME else "out",category=category,
                            amount=amount,label=label,member=member,recorded_by=actor)
                    else:
                        raise ValueError(f"Catégorie non importable directement ({category}) : ligne {reader.line_num}. Ouvrir un dossier dédié si prêt ou aide.")
                    Audit.objects.create(actor=actor,action="import.finance",object_type="gestion.LedgerEntry",object_id=key,details={"entry":entry.pk})
                    n+=1
            if not o["apply"]: transaction.set_rollback(True)
        except (OSError,ValueError,InvalidOperation,ValidationError,Member.DoesNotExist) as e:
            raise CommandError(str(e))
        self.stdout.write(f"{n} lignes traitées, {skipped} ignorées. {'Import enregistré' if o['apply'] else 'Simulation annulée, aucune donnée enregistrée'}.")
