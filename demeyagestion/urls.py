from django.urls import path
from django.contrib.auth import views as auth
from gestion import views
from gestion.admin import site

urlpatterns=[
    path("",views.home,name="home"),
    path("sw.js",views.service_worker,name="service_worker"),
    path("activites/",views.activities,name="activities"),
    path("activites/<int:pk>/",views.activity,name="activity"),
    path("photos/<int:pk>/",views.photo,name="activity_photo"),
    path("adherer/",views.admission,name="admission"),
    path("adherer/confirmation/",views.admission_done,name="admission_done"),
    path("confidentialite/",views.privacy,name="privacy"),
    path("connexion/",auth.LoginView.as_view(),name="login"),
    path("deconnexion/",auth.LogoutView.as_view(),name="logout"),
    path("mot-de-passe/",auth.PasswordResetView.as_view(),name="password_reset"),
    path("mot-de-passe/envoye/",auth.PasswordResetDoneView.as_view(),name="password_reset_done"),
    path("mot-de-passe/<uidb64>/<token>/",auth.PasswordResetConfirmView.as_view(),name="password_reset_confirm"),
    path("mot-de-passe/termine/",auth.PasswordResetCompleteView.as_view(),name="password_reset_complete"),
    path("espace/",views.dashboard,name="dashboard"),
    path("espace/carte/",views.member_card,name="member_card"),
    path("espace/carte.pdf",views.card_pdf,name="card_pdf"),
    path("carte/verifier/<str:token>/",views.verify_card,name="verify_card"),
    path("espace/demarche/<str:kind>/",views.member_action,name="member_action"),
    path("espace/notifications/lues/",views.read_notifications,name="read_notifications"),
    path("espace/recus/<int:pk>/",views.payment_receipt,name="payment_receipt"),
    path("documents/<str:kind>/<int:pk>/",views.private_download,name="private_download"),
    path("rapports/finances/<int:year>.pdf",views.finance_report,name="finance_report"),
    path("rapports/activites/<int:year>.pdf",views.activity_report,name="activity_report"),
    path("rapports/journal/<int:year>.csv",views.ledger_csv,name="ledger_csv"),
    path("rapports/journal/<int:year>.xlsx",views.ledger_xlsx,name="ledger_xlsx"),
    path("finance/rapprocher/",views.finance_action,{"kind":"reconcile"},name="reconcile"),
    path("finance/prets/<int:pk>/rembourser/",views.finance_action,{"kind":"repay"},name="repay"),
    path("finance/ecritures/<int:pk>/corriger/",views.finance_action,{"kind":"reverse"},name="reverse"),
    path("gestion/",site.urls),
]
