from django.utils import timezone
from django.db.models import Q
from .models import Mandate, Member, MemberType

PRESIDENT = "president"
TREASURER = "treasurer"
SECRETARY = "secretary"
COMMUNITY = "community"
VICE = "vice_president"
FINANCE = {PRESIDENT, TREASURER}
ADMINISTRATION = {PRESIDENT, SECRETARY}
PUBLICATION = {PRESIDENT, COMMUNITY}
BOARD = {PRESIDENT,TREASURER,SECRETARY,VICE}
OFFICERS = BOARD | {COMMUNITY}

def roles(user):
    if not user.is_authenticated or not user.is_active:
        return set()
    if user.is_superuser:
        return OFFICERS.copy()
    member = Member.objects.filter(user=user, active=True).first()
    if not member:
        return set()
    today = timezone.localdate()
    result = set(Mandate.objects.filter(member=member, start__lte=today, end__gte=today).filter(Q(terminated_on__isnull=True)|Q(terminated_on__gt=today)).values_list("role",flat=True))
    if member.kind != MemberType.ACTIVE:
        result -= {PRESIDENT,TREASURER}
    if member.kind not in (MemberType.ACTIVE,MemberType.VOLUNTEER):
        result -= {VICE,SECRETARY}
    if member.kind not in (MemberType.ACTIVE,MemberType.VOLUNTEER,MemberType.ASSOCIATE):
        result.discard(COMMUNITY)
    return result

def can(user, allowed):
    return bool(roles(user) & set(allowed))
