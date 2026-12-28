from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import include, path

from processi.management.commands import dati_prova

admin.site.site_header = "MyProcessMaker: amministrazione"
admin.site.site_title = "MyProcessMaker"
admin.site.index_title = "Utenti, ruoli e processi"

urlpatterns = [
    path("amministrazione/", admin.site.urls),
    path("accesso/", auth.LoginView.as_view(
        redirect_authenticated_user=True,
        extra_context={"persone": dati_prova.elenco, "password": dati_prova.PASSWORD} if settings.PROVA else None), name="accesso"),
    path("uscita/", auth.LogoutView.as_view(), name="uscita"),
    path("password/", auth.PasswordChangeView.as_view(success_url="/password/fatto/"), name="password_change"),
    path("password/fatto/", auth.PasswordChangeDoneView.as_view(), name="password_change_done"),
    path("", include("processi.urls")),
]
