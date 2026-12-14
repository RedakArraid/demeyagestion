import os
def association(request):
    return {"association": {"name": "DÈMÈYA", "rna": "W932013444", "founded": 2025,
        "address": os.getenv("ASSOCIATION_ADDRESS", ""), "email": os.getenv("ASSOCIATION_EMAIL", ""),
        "phone": os.getenv("ASSOCIATION_PHONE") or "07 43 53 62 25", "donation_url": os.getenv("ASSOCIATION_DONATION_URL", "")}}
