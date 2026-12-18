import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger("gestion.whatsapp")

COUNTRY_CODES = [
    ("33", "France (+33)"),
    ("225", "Côte d'Ivoire (+225)"),
    ("223", "Mali (+223)"),
    ("221", "Sénégal (+221)"),
    ("226", "Burkina Faso (+226)"),
    ("224", "Guinée (+224)"),
    ("32", "Belgique (+32)"),
    ("41", "Suisse (+41)"),
    ("352", "Luxembourg (+352)"),
    ("44", "Royaume-Uni (+44)"),
    ("1", "États-Unis / Canada (+1)"),
    ("212", "Maroc (+212)"),
    ("213", "Algérie (+213)"),
    ("216", "Tunisie (+216)"),
    ("237", "Cameroun (+237)"),
    ("243", "RD Congo (+243)"),
    ("229", "Bénin (+229)"),
    ("228", "Togo (+228)"),
    ("49", "Allemagne (+49)"),
    ("34", "Espagne (+34)"),
    ("39", "Italie (+39)"),
    ("351", "Portugal (+351)"),
]

TRUNK_ZERO_COUNTRIES = {"33", "32", "41", "44", "49", "212", "213", "216", "224"}


def combine_phone(country_code, raw_number):
    """Combine un indicatif pays (ex: 33) et un numéro saisi en chiffres E.164."""
    if not raw_number:
        return ""
    text = str(raw_number).strip()
    if not text:
        return ""
    if text.startswith("+") or text.startswith("00"):
        return normalize_phone(text, default_country=country_code or "33")
    digits = re.sub(r"\D", "", text)
    if not digits:
        return ""
    cc = re.sub(r"\D", "", str(country_code or "33")) or "33"
    if cc in TRUNK_ZERO_COUNTRIES and digits.startswith("0"):
        result = f"{cc}{digits[1:]}"
    elif digits.startswith(cc) and len(digits) >= 10:
        result = digits
    else:
        result = f"{cc}{digits}"
    return result if 8 <= len(result) <= 15 else ""


def split_phone(raw, default_country="33"):
    """Sépare un numéro enregistré en (indicatif_pays, numéro_national)."""
    if not raw:
        return (default_country, "")
    text = str(raw).strip()
    if not text:
        return (default_country, "")
    if text.startswith("0") and not text.startswith("00"):
        return ("33", text)
    digits = normalize_phone(text, default_country=default_country)
    if not digits:
        return (default_country, text)
    for cc, _ in sorted(COUNTRY_CODES, key=lambda item: -len(item[0])):
        if digits.startswith(cc):
            rest = digits[len(cc):]
            if cc == "33" and len(rest) == 9:
                rest = "0" + rest
            return (cc, rest)
    return (default_country, digits)


def normalize_phone(raw, default_country="33"):
    """Normalise un numéro de téléphone en chiffres internationaux (ex: 33652689895)."""
    if not raw:
        return ""
    text = str(raw).strip()
    digits = re.sub(r"\D", "", text)
    if not digits:
        return ""
    if text.startswith("00") or digits.startswith("00"):
        digits = digits[2:]
    elif text.startswith("+"):
        pass
    elif digits.startswith("0") and len(digits) == 10 and default_country:
        digits = f"{default_country}{digits[1:]}"
    if not 8 <= len(digits) <= 15:
        return ""
    return digits


def format_e164(raw, default_country="33"):
    digits = normalize_phone(raw, default_country=default_country)
    return f"+{digits}" if digits else ""


def mask_phone(raw):
    digits = normalize_phone(raw)
    if len(digits) < 4:
        return "••••"
    return f"+{digits[:2]} •••• •• {digits[-2:]}"


def whatsapp_chat_id(raw):
    digits = normalize_phone(raw)
    return f"{digits}@c.us" if digits else ""


def whatsapp_contact_url(raw, text=""):
    digits = normalize_phone(raw)
    if not digits:
        return ""
    base = f"https://wa.me/{digits}"
    if text:
        return f"{base}?text={urllib.parse.quote(text)}"
    return base


def find_member_by_phone(raw):
    """Retourne l'adhérent actif correspondant de manière unique au numéro normalisé."""
    from .models import Member

    target = normalize_phone(raw)
    if not target:
        return None
    matches = []
    for member in Member.objects.select_related("user").filter(active=True, user__is_active=True).exclude(phone=""):
        if normalize_phone(member.phone) == target:
            matches.append(member)
            if len(matches) > 1:
                return None
    return matches[0] if len(matches) == 1 else None


def send_whatsapp_text(phone, message):
    """Envoie un message texte via OpenWA (ou journalise en mode DEBUG sans passerelle)."""
    digits = normalize_phone(phone)
    if not digits or not message:
        return False

    base_url = os.getenv("OPENWA_URL", "").strip()
    api_key = os.getenv("OPENWA_API_KEY", "").strip()
    session_id = os.getenv("OPENWA_SESSION_ID", "").strip()
    api_format = os.getenv("OPENWA_API_FORMAT", "openwa").strip().lower()
    try:
        timeout = int(os.getenv("OPENWA_TIMEOUT", "10"))
    except ValueError:
        timeout = 10

    if not base_url:
        if settings.DEBUG:
            msg = f"[WHATSAPP DEV] To +{digits}: {message}"
            logger.info(msg)
            print(msg, flush=True)
            return True
        logger.error("OPENWA_URL non configuré en production ; envoi WhatsApp impossible.")
        return False

    chat_id = f"{digits}@c.us"
    parsed = urllib.parse.urlsplit(base_url)
    path = parsed.path.rstrip("/")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "demeyagestion/1.0",
    }
    if api_key:
        headers["X-API-Key"] = api_key

    if session_id and "/messages/send-text" not in parsed.path and not path.endswith("/sendText") and api_format != "openwa_legacy":
        endpoint = f"{base_url.rstrip('/')}/api/sessions/{session_id}/messages/send-text"
        payload = {"chatId": chat_id, "text": message}
    elif api_format == "session_api" or "/messages/send-text" in parsed.path:
        endpoint = base_url
        payload = {"chatId": chat_id, "text": message}
    else:
        if path.endswith("/sendText"):
            endpoint = base_url
        else:
            endpoint = f"{base_url.rstrip('/')}/sendText"
        if api_key:
            headers["api_key"] = api_key
        payload = {"args": {"to": chat_id, "content": message}}

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as exc:
        logger.warning("Échec d'envoi WhatsApp OpenWA vers +%s : %s", digits, exc)
        return False


def site_base_url():
    return (os.getenv("ASSOCIATION_SITE_URL") or "https://associationdemeya.com").strip().rstrip("/")


def queue_whatsapp_text(phone, message):
    """Planifie un envoi WhatsApp non bloquant après validation de la transaction."""
    digits = normalize_phone(phone)
    if not digits or not message:
        return False
    if os.getenv("WHATSAPP_NOTIFICATIONS_ENABLED", "1").strip().lower() in ("0", "false", "no"):
        return False

    def _deliver():
        if (
            not os.getenv("OPENWA_URL", "").strip()
            and not settings.DEBUG
            and getattr(send_whatsapp_text, "__module__", "") == __name__
        ):
            return
        try:
            send_whatsapp_text(digits, message)
        except Exception as exc:
            logger.warning("Erreur lors de la notification WhatsApp vers +%s : %s", digits, exc)

    transaction.on_commit(_deliver)
    return True


def notify_officers_whatsapp(target_roles, message):
    """Alerte sur WhatsApp les membres du bureau titulaires d'un mandat actif parmi target_roles."""
    from .models import Mandate

    today = timezone.localdate()
    mandates = (
        Mandate.objects.filter(
            role__in=target_roles,
            start__lte=today,
            end__gte=today,
            member__active=True,
            member__user__is_active=True,
        )
        .filter(Q(terminated_on__isnull=True) | Q(terminated_on__gt=today))
        .select_related("member")
    )
    seen = set()
    for mandate in mandates:
        digits = normalize_phone(mandate.member.phone)
        if digits and digits not in seen:
            seen.add(digits)
            queue_whatsapp_text(digits, message)
