from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import include, path

from processi import lingue_admin
from processi.lingue import tl
from processi.management.commands import dati_prova

admin.site.site_header = tl("MyProcessMaker: amministrazione")
admin.site.site_title = "MyProcessMaker"
admin.site.index_title = tl("Utenti, ruoli e processi")

handler400 = "processi.views.richiesta_sbagliata"

urlpatterns = [
    path("amministrazione/lingue/", lingue_admin.elenco, name="lingue"),
    path("amministrazione/lingue/nuova/", lingue_admin.nuova, name="nuova_lingua"),
    path("amministrazione/lingue/importa/", lingue_admin.importa, name="importa_lingua"),
    path("amministrazione/lingue/<slug:codice>/", lingue_admin.testi, name="lingua"),
    path("amministrazione/lingue/<slug:codice>/formati/", lingue_admin.formati, name="formati_lingua"),
    path("amministrazione/lingue/<slug:codice>/esporta/", lingue_admin.esporta, name="esporta_lingua"),
    path("amministrazione/lingue/<slug:codice>/attiva/", lingue_admin.attiva, name="attiva_lingua"),
    path("amministrazione/", admin.site.urls),
    path("accesso/", auth.LoginView.as_view(
        redirect_authenticated_user=True,
        extra_context={"persone": dati_prova.elenco, "password": dati_prova.PASSWORD} if settings.PROVA else None), name="accesso"),
    path("uscita/", auth.LogoutView.as_view(), name="uscita"),
    path("password/", auth.PasswordChangeView.as_view(success_url="/password/fatto/"), name="password_change"),
    path("password/fatto/", auth.PasswordChangeDoneView.as_view(), name="password_change_done"),
    path("", include("processi.urls")),
]
