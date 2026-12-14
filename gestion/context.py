import os
from urllib.parse import urlsplit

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
    return {"association": {"name": "DÈMÈYA", "rna": "W932013444", "founded": 2025,
        "address": os.getenv("ASSOCIATION_ADDRESS", ""), "email": os.getenv("ASSOCIATION_EMAIL", ""),
        "phone": os.getenv("ASSOCIATION_PHONE") or "07 43 53 62 25", "helloasso_dues_url": helloasso_dues_url(), "donation_url": os.getenv("ASSOCIATION_DONATION_URL", "")}}
