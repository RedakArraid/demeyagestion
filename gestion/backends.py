from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from .whatsapp import find_member_by_phone


class MemberPhoneOrEmailBackend(ModelBackend):
    """Permet la connexion avec le numéro de téléphone ou l'adresse e-mail d'un membre."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if not username or not password:
            return None

        member = find_member_by_phone(username)
        if member and member.user.check_password(password) and self.user_can_authenticate(member.user):
            return member.user

        ident = str(username).strip()
        if "@" in ident:
            User = get_user_model()
            users = list(User.objects.filter(email__iexact=ident, is_active=True)[:2])
            if len(users) == 1:
                user = users[0]
                if user.check_password(password) and self.user_can_authenticate(user):
                    return user

        return None
