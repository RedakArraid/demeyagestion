import csv
import hashlib
from decimal import Decimal
from pathlib import Path
from openpyxl import load_workbook
from django.core.management.base import BaseCommand,CommandError

class Command(BaseCommand):
    help="Extrait uniquement les cellules de saisie 2025/2026 vers un CSV privé de vérification."
    def add_arguments(self,p):
        p.add_argument("workbook");p.add_argument("output")
    def handle(self,*args,**o):
        book=Path(o["workbook"]);output=Path(o["output"])
        if output.exists():
            raise CommandError("Le fichier de destination existe déjà.")
        try:
            workbook=load_workbook(book,data_only=False,read_only=True)
            fingerprint=hashlib.sha256(book.read_bytes()).hexdigest()[:16]
            rows=[]
            for year,member_end,external,expenses in [(2025,22,(26,28),(36,45)),(2026,24,(28,30),(38,50))]:
                name=f"ANNÉE {year}"
                if name not in workbook.sheetnames: raise CommandError(f"Feuille attendue absente : {name}")
                sheet=workbook[name]
                sheet.reset_dimensions()
                for r in range(15,expenses[1]+1):
                    kind="payment" if r<=member_end else "external" if external[0]<=r<=external[1] else "expense" if expenses[0]<=r<=expenses[1] else None
                    if not kind: continue
                    label=sheet.cell(r,1).value
                    if not label: continue
                    for month in range(1,13):
                        cell=sheet.cell(r,month+1)
                        if cell.value is None or cell.value==0: continue
                        if cell.data_type=="f" or isinstance(cell.value,bool) or not isinstance(cell.value,(int,float)):
                            raise CommandError(f"Cellule source non numérique ou formule à vérifier : {name} {cell.coordinate}")
                        value=Decimal(str(cell.value)).quantize(Decimal("0.01"))
                        source=f"{fingerprint}-{year}-{cell.coordinate}"
                        flag="Date réelle et catégorie à confirmer"
                        if kind=="payment": flag="Adhérent, ventilation cotisation/adhésion et date à confirmer"
                        if "pret" in str(label).lower() or "prêt" in str(label).lower(): flag="Identifier le prêt et vérifier le sens ; ne pas assimiler à une charge"
                        rows.append({"source":source,"year":year,"month":month,"cell":cell.coordinate,"type_source":kind,
                            "libelle_source":str(label),"montant_source":str(value),"controle":flag,
                            "date":"","category":"","amount":"","label":"","member_code":"","confirmed":""})
            workbook.close()
            # Le fichier est volontairement privé, et ne crée aucune opération financière.
            fd=output.open("x",encoding="utf-8-sig",newline="")
            with fd as f:
                writer=csv.DictWriter(f,fieldnames=["source","year","month","cell","type_source","libelle_source","montant_source","controle","date","category","amount","label","member_code","confirmed"],delimiter=";")
                writer.writeheader()
                for row in rows:
                    # Protège les cellules textuelles contre l'injection de formules dans un tableur.
                    for k in ("libelle_source","controle"):
                        if row[k].startswith(("=","+","-","@","\t","\r")): row[k]="'"+row[k]
                    writer.writerow(row)
            output.chmod(0o600)
            self.stdout.write(f"{len(rows)} cellules extraites. Aucune écriture créée. Le fichier contient des données privées.")
        except OSError as e:
            raise CommandError(str(e))
