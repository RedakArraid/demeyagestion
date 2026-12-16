import re
import unicodedata
from django.db import migrations
from django.db.models import Q
from django.utils import timezone

MATRICULE_RE = re.compile(r"^\d{4}[A-Z]{2}(\d{3,})$")


def _name_initial(value):
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    for ch in normalized:
        if unicodedata.combining(ch):
            continue
        up = ch.upper()
        if "A" <= up <= "Z":
            return up
    return "X"


def backfill_matricules(apps, schema_editor):
    Member = apps.get_model("gestion", "Member")
    existing = set()
    max_seq = 0
    for code in Member.objects.exclude(matricule__isnull=True).exclude(matricule="").values_list("matricule", flat=True):
        existing.add(code)
        match = MATRICULE_RE.match(str(code).strip().upper())
        if match:
            max_seq = max(max_seq, int(match.group(1)))

    seq = max_seq
    pending = Member.objects.filter(Q(matricule__isnull=True) | Q(matricule="")).order_by("joined", "pk")
    for member in pending:
        year = (member.joined or timezone.localdate()).year
        initials = f"{_name_initial(member.first_name)}{_name_initial(member.last_name)}"
        seq += 1
        candidate = f"{year}{initials}{seq:03d}"
        while candidate in existing:
            seq += 1
            candidate = f"{year}{initials}{seq:03d}"
        existing.add(candidate)
        member.matricule = candidate
        member.save(update_fields=["matricule"])


class Migration(migrations.Migration):
    dependencies = [
        ("gestion", "0009_public_donation"),
    ]

    operations = [
        migrations.RunPython(backfill_matricules, migrations.RunPython.noop),
    ]
