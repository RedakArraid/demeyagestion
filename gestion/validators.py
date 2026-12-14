from django.core.exceptions import ValidationError
from pathlib import Path

def private_file(value):
    if not value:
        return
    if value.size > 10 * 1024 * 1024:
        raise ValidationError("Maximum 10 Mo.")
    ext = Path(value.name).suffix.lower()
    if ext not in (".pdf", ".jpg", ".jpeg", ".png", ".webp"):
        raise ValidationError("Formats autorisés : PDF, JPG, PNG, WebP.")
    # Contrôle de signature minimale ; analyse antivirus externe recommandée.
    value.seek(0)
    header = value.read(16)
    value.seek(0)
    valid = (ext == ".pdf" and header.startswith(b"%PDF-")) or (
        ext in (".jpg", ".jpeg") and header.startswith(b"\xff\xd8\xff")) or (
        ext == ".png" and header.startswith(b"\x89PNG\r\n\x1a\n")) or (
        ext == ".webp" and header.startswith(b"RIFF") and header[8:12] == b"WEBP")
    if not valid:
        raise ValidationError("Le contenu ne correspond pas au format annoncé.")
