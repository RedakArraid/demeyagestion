import csv
from datetime import date
from decimal import Decimal,InvalidOperation
from django.core.management.base import BaseCommand,CommandError
from django.core.exceptions import ValidationError
from django.db import transaction
from gestion.models import BankLine

class Command(BaseCommand):
    help="Import CSV bancaire normalisé : reference;date;libelle;montant (signé). Aperçu sans --apply."
    def add_arguments(self,p):
        p.add_argument("file");p.add_argument("--apply",action="store_true")
    @transaction.atomic
    def handle(self,*args,**o):
        n=0;skips=0;seen=set()
        try:
            with open(o["file"],encoding="utf-8-sig",newline="") as f:
                reader=csv.DictReader(f,delimiter=";")
                if not {"reference","date","libelle","montant"}<=set(reader.fieldnames or []):
                    raise ValueError("Colonnes attendues manquantes.")
                for row in reader:
                    ref=row["reference"].strip()
                    d=date.fromisoformat(row["date"])
                    amount=Decimal(row["montant"].replace(" ","").replace(",","."))
                    if not ref or len(ref)>150 or ref in seen or not amount.is_finite() or amount==0 or amount!=amount.quantize(Decimal("0.01")):
                        raise ValueError(f"Ligne invalide : {reader.line_num}")
                    seen.add(ref)
                    obj=BankLine(reference=ref,date=d,label=row["libelle"],amount=amount)
                    existing=BankLine.objects.filter(reference=ref).first()
                    if existing:
                        if (existing.date,existing.label,existing.amount)!=(d,obj.label,amount):
                            raise ValueError(f"Référence existante avec données différentes : ligne {reader.line_num}")
                        skips+=1;continue
                    obj.full_clean()
                    if o["apply"]: obj.save()
                    n+=1
        except (OSError,ValueError,InvalidOperation,ValidationError) as e:
            raise CommandError(str(e))
        self.stdout.write(f"{n} nouvelle(s) ligne(s), {skips} déjà présente(s). {'Importé' if o['apply'] else 'Aperçu uniquement'}.")
