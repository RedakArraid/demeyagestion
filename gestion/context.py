import os
from urllib.parse import urlsplit
from .models import Member
from .permissions import FINANCE, PRESIDENT, SECRETARY, VICE, member_function, roles
from .whatsapp import whatsapp_contact_url


def safe_https_url(value):
    value = (value or "").strip()
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and not parsed.username
            and not parsed.password
            and parsed.port in (None, 443)
            and not any(ch.isspace() or ord(ch) < 32 for ch in value)
        ):
            return value
    except ValueError:
        pass
    return ""


def helloasso_dues_url():
    value=os.getenv('HELLOASSO_DUES_URL','').strip()
    try:
        parsed=urlsplit(value)
        if (parsed.scheme=='https' and parsed.hostname in ('www.helloasso.com','helloasso.com')
            and not parsed.username and not parsed.password and parsed.port in (None,443)
            and parsed.path.startswith('/associations/') and not any(ch.isspace() or ord(ch)<32 for ch in value)):
            return value
    except ValueError:
        pass
    return ''

def association(request):
    phone = os.getenv("ASSOCIATION_PHONE") or "+33 6 52 68 98 95"
    whatsapp_phone = os.getenv("ASSOCIATION_WHATSAPP") or phone
    user = getattr(request, "user", None)
    nav_user = {}
    if user and user.is_authenticated:
        member = Member.objects.filter(user=user).first()
        user_roles = roles(user)
        nav_user = {
            "member": member,
            "display_name": str(member) if member else user.get_username(),
            "function": member_function(member) if member else ("Administrateur" if user.is_superuser else "Compte"),
            "code": member.code if member else "",
            "is_active_member": bool(member and member.active),
            "has_admin": bool(user.is_staff and user_roles),
            "has_board": bool(user_roles & {PRESIDENT, SECRETARY, VICE, "treasurer"}),
            "has_finance": bool(user_roles & FINANCE),
        }
    return {
        "association": {
            "name": "DÈMÈYA",
            "rna": "W932013444",
            "founded": 2025,
            "address": os.getenv("ASSOCIATION_ADDRESS", ""),
            "email": os.getenv("ASSOCIATION_EMAIL", ""),
            "phone": phone,
            "whatsapp_phone": whatsapp_phone,
            "whatsapp_url": whatsapp_contact_url(whatsapp_phone, "Bonjour, je souhaite contacter l'association DÈMÈYA."),
            "donation_whatsapp_url": whatsapp_contact_url(whatsapp_phone, "Bonjour, je souhaite faire un don à l'association DÈMÈYA."),
            "helloasso_dues_url": helloasso_dues_url(),
            "donation_url": safe_https_url(os.getenv("ASSOCIATION_DONATION_URL", "")),
            "iban": os.getenv("ASSOCIATION_IBAN", "").strip(),
            "bic": os.getenv("ASSOCIATION_BIC", "").strip(),
            "bank_holder": (os.getenv("ASSOCIATION_BANK_HOLDER") or "Association DÈMÈYA").strip(),
        },
        "nav_user": nav_user,
    }
