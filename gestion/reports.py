from io import BytesIO
from decimal import Decimal
from datetime import date
from calendar import monthrange
from django.db.models import Sum
from django.http import FileResponse
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from xml.sax.saxutils import escape
from .models import LedgerEntry, Activity, Member, Policy, Loan, BudgetLine, ZERO
from .services import balance

NAVY=colors.HexColor("#102b52")
RED=colors.HexColor("#b81f36")

def money(x):
    return f"{x:,.2f}".replace(","," ").replace(".",",")+" EUR"

def p(text,style):
    return Paragraph(escape(str(text)),style)

def make_pdf(title, sections, filename):
    buff=BytesIO()
    doc=SimpleDocTemplate(buff,pagesize=A4,leftMargin=20*mm,rightMargin=20*mm,topMargin=20*mm,bottomMargin=20*mm)
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Brand",fontName="Helvetica-Bold",fontSize=19,leading=24,textColor=NAVY))
    styles.add(ParagraphStyle(name="Cell",fontSize=9,leading=12))
    elements=[p("DÈMÈYA  |  W932013444",styles["Brand"]),p("L'entraide dans la fraternité",styles["Normal"]),
              Spacer(1,8*mm),p(title,styles["Heading1"]),
              p("Édité le "+timezone.localdate().strftime("%d/%m/%Y"),styles["Normal"]),Spacer(1,5*mm)]
    for heading, data in sections:
        elements.append(p(heading,styles["Heading2"]))
        if isinstance(data,str):
            elements.append(p(data,styles["Normal"]))
        else:
            width=doc.width/len(data[0])
            rows=[[p(x,styles["Cell"]) for x in row] for row in data]
            t=Table(rows,colWidths=[width]*len(data[0]),repeatRows=1,hAlign="LEFT")
            t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#dce8f4")),
                ("VALIGN",(0,0),(-1,-1),"TOP"),("BOTTOMPADDING",(0,0),(-1,-1),7),
                ("LINEBELOW",(0,0),(-1,0),0.7,NAVY),
                ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#f2f5f8")])]))
            elements.append(t)
        elements.append(Spacer(1,5*mm))
    def footer(canvas,document):
        canvas.setStrokeColor(RED)
        canvas.line(20*mm,15*mm,A4[0]-20*mm,15*mm)
        canvas.setFont("Helvetica",8)
        canvas.drawString(20*mm,10*mm,"Association DÈMÈYA — Document interne")
        canvas.drawRightString(A4[0]-20*mm,10*mm,str(document.page))
    doc.build(elements,onFirstPage=footer,onLaterPages=footer)
    buff.seek(0)
    return FileResponse(buff,as_attachment=True,filename=filename,content_type="application/pdf")

def financial_data(year,month=None):
    first=date(year,month or 1,1)
    last=date(year,month or 12,monthrange(year,month or 12)[1])
    entries=LedgerEntry.objects.filter(date__range=(first,last))
    opening=balance(LedgerEntry.objects.filter(date__lt=first))
    incoming=entries.filter(direction="in").aggregate(s=Sum("amount"))["s"] or ZERO
    outgoing=entries.filter(direction="out").aggregate(s=Sum("amount"))["s"] or ZERO
    categories={k:v for k,v in LedgerEntry.CATEGORIES}
    breakdown=[(categories.get(row["category"],row["category"]),row["direction"],row["total"])
        for row in entries.values("category","direction").annotate(total=Sum("amount")).order_by("category")]
    policy=Policy.objects.filter(year=year).first()
    end=opening+incoming-outgoing
    eligible=ZERO
    activity_allocation=ZERO
    reserve_allocation=ZERO
    if policy:
        categories_eligible=["dues"] if policy.allocation_base=="dues" else ["dues","donation","grant","other_in"]
        eligible=entries.filter(direction="in",category__in=categories_eligible).aggregate(s=Sum("amount"))["s"] or ZERO
        eligible-=entries.filter(category="reversal",direction="out",reverses__category__in=categories_eligible).aggregate(s=Sum("amount"))["s"] or ZERO
        activity_allocation=(eligible*Decimal(policy.activity_share)/100).quantize(Decimal("0.01"))
        reserve_allocation=eligible-activity_allocation
    return {"opening":opening,"incoming":incoming,"outgoing":outgoing,"closing":end,
        "change":incoming-outgoing,"breakdown":breakdown,"policy":policy,"allocation_eligible":eligible,"activity_allocation":activity_allocation,"reserve_allocation":reserve_allocation,
        "unreconciled":entries.filter(bankline__isnull=True).count(),
        "loan_out":entries.filter(category="loan_out").aggregate(s=Sum("amount"))["s"] or ZERO,
        "loan_in":entries.filter(category="loan_in").aggregate(s=Sum("amount"))["s"] or ZERO}

def financial_pdf(year,month=None):
    d=financial_data(year,month)
    main=[["Indicateur","Montant"],["Solde antérieur",money(d["opening"])],
          ["Encaissements",money(d["incoming"])],["Décaissements",money(d["outgoing"])],
          ["Variation de trésorerie",money(d["change"])],["Solde théorique",money(d["closing"])],
          ["Prêts versés (inclus dans sorties)",money(d["loan_out"])],
          ["Remboursements de prêts (inclus dans entrées)",money(d["loan_in"])]]
    categories=[["Catégorie","Sens","Montant"]]+[[name,"Entrée" if direction=="in" else "Sortie",money(amount)] for name,direction,amount in d["breakdown"]]
    sections=[("Synthèse de trésorerie",main),("Répartition des mouvements",categories),
        ("Contrôles",f"{d['unreconciled']} écritures sans rapprochement bancaire. Les mouvements de caisse peuvent être concernés. Ce rapport de trésorerie n'est pas un bilan comptable certifié.")]
    if d["policy"]:
        sections.append(("Affectation budgétaire indicative",[["Indicateur","Montant"],["Assiette "+d["policy"].get_allocation_base_display(),money(d["allocation_eligible"])],["Activités et aides",money(d["activity_allocation"])],["Réserve",money(d["reserve_allocation"])],["Seuil de réserve",money(d["policy"].reserve_floor)]]))
        sections.append(("Méthode","Les affectations de recettes ne sont pas des soldes bancaires séparés. Les arbitrages de dépenses doivent être documentés."))
    sections.append(("Validation","Trésorier : __________________   Président : __________________"))
    period=f"{month:02d}/{year}" if month else str(year)
    return make_pdf(f"Rapport financier — {period}",sections,f"demeya-finances-{period.replace(chr(47),chr(45))}.pdf")

def activity_pdf(year):
    rows=[["Date","Activité","Budget","Dépenses brutes","Bénéficiaires"]]
    activities=Activity.objects.filter(date__year=year,completed=True)
    for a in activities:
        spent=a.entries.filter(direction="out").aggregate(s=Sum("amount"))["s"] or ZERO
        rows.append([a.date.strftime("%d/%m/%Y"),a.title,money(a.budget),money(spent),a.beneficiaries])
    return make_pdf(f"Rapport d'activité — {year}",[("Synthèse",f"{activities.count()} activités terminées. Les bénéficiaires peuvent être comptés plusieurs fois."),("Activités réalisées",rows),("Validation","Secrétaire : __________________   Président : __________________")],f"demeya-activites-{year}.pdf")

def budget_pdf(year):
    plans={(b.category,b.direction):b for b in BudgetLine.objects.filter(year=year)}
    actual={}
    for e in LedgerEntry.objects.filter(date__year=year).select_related("reverses"):
        source=e.reverses if e.category=="reversal" else e
        if not source:
            continue
        key=(source.category,source.direction)
        actual[key]=actual.get(key,ZERO)+(e.amount if e.category!="reversal" else -e.amount)
    rows=[["Catégorie","Sens","Prévu","Réalisé net","Écart réalisé - prévu","Décision"]]
    labels=dict(LedgerEntry.CATEGORIES)
    for category,direction in sorted(set(plans)|set(actual)):
        plan=plans.get((category,direction))
        expected=plan.amount if plan else ZERO
        done=actual.get((category,direction),ZERO)
        rows.append([labels[category],"Entrée" if direction=="in" else "Sortie",money(expected),money(done),money(done-expected),plan.decision_reference if plan else "Non prévu"])
    income=sum((b.amount for b in plans.values() if b.direction=="in"),ZERO)
    outgoing=sum((b.amount for b in plans.values() if b.direction=="out"),ZERO)
    return make_pdf(f"Budget prévisionnel — {year}",[("Synthèse",[["Indicateur","Montant"],["Entrées prévues",money(income)],["Sorties prévues",money(outgoing)],["Variation prévue",money(income-outgoing)]]),("Comparaison au journal",rows),("Méthode","Les contrepassations sont réaffectées à la catégorie et au sens d'origine. Le prévisionnel doit être approuvé selon les statuts.")],f"budget-{year}.pdf")
