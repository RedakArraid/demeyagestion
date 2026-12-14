from datetime import date
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand,CommandError
from django.utils import timezone
from django.utils.crypto import get_random_string
from gestion.models import Member,Policy,Mandate,Activity
from gestion.services import generate_dues

class Command(BaseCommand):
    help="Jeu de données entièrement fictif pour un essai local en mode DEBUG."
    def handle(self,*args,**options):
        if not settings.DEBUG: raise CommandError("Démo interdite en production.")
        today=timezone.localdate()
        Policy.objects.get_or_create(year=today.year,defaults={"decision_reference":"Démonstration fictive"})
        users=[("demo-president","Camille","Exemple","president"),("demo-tresorier","Alex","Exemple","treasurer"),("demo-secretaire","Lou","Exemple","secretary"),("demo-membre","Morgan","Exemple",None)]
        User=get_user_model()
        for username,first,last,role in users:
            if User.objects.filter(username=username).exists(): continue
            password=get_random_string(20)
            u=User.objects.create_user(username=username,password=password,is_staff=bool(role),email=username+"@example.invalid")
            m=Member.objects.create(user=u,first_name=first,last_name=last,joined=date(today.year,1,1),status_since=date(today.year,1,1))
            if role:
                Mandate.objects.create(member=m,role=role,start=date(today.year,1,1),end=date(today.year,12,31),reference="Mandat fictif")
            generate_dues(m,today.year)
            self.stdout.write(f"{username} : {password}")
        Activity.objects.get_or_create(title="Exemple : journée de solidarité",defaults={"date":today,"category":"solidarity","description":"Activité de démonstration, sans données réelles.","published":True})
