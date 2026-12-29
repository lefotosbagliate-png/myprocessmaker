import base64
import contextlib
import copy
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from datetime import timedelta
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from lxml import etree
from docx import Document
from PIL import Image

from . import aggiornamento, aiuto, backup, cruscotto, esempi, formule, https, impostazioni, in_funzione, motore, posta, prospetti, scambio
from .definizione import TIPI_CAMPO, DefinizioneNonValida, esamina
from .formati import ValoreTabella, leggi_importo, leggi_tabella, scrivi_importo
from .management.commands import dati_prova, prepara
from .models import AccountPosta, Allegato, Attivita, Bozza, Documento, Elenco, Email, ImmagineDocumento, Intervento, Parametro, Processo, Richiesta, Versione
from .novita import NOVITA
from .stampa import crea_pdf, valori_richiesta
from .urls import urlpatterns
from .versione import VERSIONE, numeri
from .word import crea_docx

DEFINIZIONI = Path(__file__).parent / "definizioni"
BPMN = (DEFINIZIONI / "richiesta_acquisto.bpmn").read_text(encoding="utf-8")
MODULI = json.loads((DEFINIZIONI / "richiesta_acquisto.json").read_text(encoding="utf-8"))
ACQUISTO = {"oggetto": "Sedie", "motivazione": "Rotte", "quantita": "4", "importo_cent": "1.200,00"}
OFFERTA = {"fornitore": "Rossi srl", "importo_effettivo_cent": "1.180,50"}
ORDINE = {"numero_ordine": "7/2027", "data_ordine": "2027-01-15"}


class FormatiTest(SimpleTestCase):
    def test_importi_leggibili(self):
        for testo, atteso in {"1.234,56": 123456, "1234,5": 123450, "5.000": 500000, "12.50": 1250, "€ 7": 700,
                              "1.000.000,00": 100000000}.items():
            self.assertEqual(leggi_importo(testo), atteso, testo)
        self.assertEqual(scrivi_importo(123456), "1.234,56")

    def test_importi_ambigui_rifiutati(self):
        for testo in ("", "abc", "1,234.56", "1.23.456", "-5", "1,234", "1e5"):
            with self.assertRaises(ValueError, msg=testo):
                leggi_importo(testo)


class DefinizioneTest(SimpleTestCase):
    def rifiuta(self, bpmn=BPMN, moduli=MODULI, testo=""):
        with self.assertRaisesRegex(DefinizioneNonValida, testo):
            esamina(bpmn, moduli)

    def test_definizione_fornita(self):
        esame = esamina(BPMN, MODULI)
        self.assertEqual((esame.codice, esame.ruolo_avvio), ("richiesta_acquisto", "Richiedente"))
        self.assertEqual(len(esame.ruoli), 5)

    def test_codice_eseguibile_rifiutato(self):
        script = '<bpmn:scriptTask id="s"><bpmn:script>x=1</bpmn:script></bpmn:scriptTask></bpmn:process>'
        self.rifiuta(BPMN.replace("</bpmn:process>", script), testo="scriptTask")
        for condizione in ("__import__('os')", "esito.__class__", "[x for x in esito]", "(lambda: 1)()"):
            self.rifiuta(BPMN.replace("copertura == 'presente'", condizione), testo="non ammessa")

    def test_percorsi_e_condizioni_sbagliate(self):
        self.rifiuta(re.sub(r' default="[^"]*"', "", BPMN, count=1), testo="tutti gli altri casi")
        self.rifiuta(BPMN.replace("importo_cent &lt;= soglia_cent", "oggetto &lt;= soglia_cent"), testo="tipo diverso")
        self.rifiuta(BPMN.replace("esito == 'approva' and", "esito == 'boh' and", 1), testo="scelta che il campo non prevede")
        # esito_seconda si compila dopo questo bivio
        self.rifiuta(BPMN.replace("copertura == 'presente'", "esito_seconda == 'approva'"), testo="non essere ancora compilati")
        moduli = copy.deepcopy(MODULI)
        del moduli["attivita"]["compila"]["campi"][3]["obbligatorio"]
        self.rifiuta(moduli=moduli, testo="deve essere obbligatorio")
        self.rifiuta(BPMN.replace('targetRef="decisione"', 'targetRef="compila"'), testo="nessuna freccia ci arriva")

    def test_giro_senza_attivita(self):
        self.rifiuta(BPMN.replace('sourceRef="gw_copertura" targetRef="compila"',
                                  'sourceRef="gw_copertura" targetRef="gw_copertura"'), testo="giro senza attività")

    def test_errori_spiegati(self):
        self.rifiuta("non xml", testo="XML valido")
        self.rifiuta('<!DOCTYPE x [<!ENTITY e "e">]>' + BPMN.split("?>", 1)[1], testo="DOCTYPE")
        self.rifiuta(BPMN.replace("copertura == 'presente'", "sconosciuto == 1"), testo="sconosciuto")
        moduli = copy.deepcopy(MODULI)
        moduli["attivita"]["decisione"]["campi"][0]["tipo"] = "strano"
        self.rifiuta(moduli=moduli, testo="strano")
        for moduli in ([], {"attivita": []}, {"attivita": {"decisione": {"campi": ["x"]}}}, {"parametri": [1]}):
            self.rifiuta(moduli=moduli)


class ProcessoTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        Versione.objects.create(numero=VERSIONE)  # un archivio già aggiornato
        cls.processo = Processo(nome="Richiesta di acquisto", bpmn=BPMN, moduli=MODULI)
        cls.processo.save()
        for nome, ruoli in {
            "anna": ["Richiedente"], "bruno": ["Ragioneria"], "carla": ["Richiedente", "Responsabile", "Seconda firma"],
            "dario": ["Seconda firma"], "elena": ["Ufficio acquisti"], "franco": ["Responsabile"],
        }.items():
            utente = User.objects.create_user(nome, password="x")
            utente.groups.set(Group.objects.filter(name__in=ruoli))
        User.objects.create_user("zoe", password="x")
        User.objects.create_superuser("admin", password="x")

    def setUp(self):
        cartella = tempfile.TemporaryDirectory()
        self.addCleanup(cartella.cleanup)
        impostazioni = override_settings(MEDIA_ROOT=cartella.name)
        impostazioni.enable()
        self.addCleanup(impostazioni.disable)

    def entra(self, nome):
        self.client.force_login(User.objects.get(username=nome))

    def nuova(self, nome="anna", **dati):
        self.entra(nome)
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        richiesta = Richiesta.objects.latest("pk")
        self.passo(richiesta, nome, "compila", **{**ACQUISTO, **dati})
        return richiesta

    def aperta(self, richiesta):
        return Attivita.objects.aperte().get(richiesta=richiesta)

    def passo(self, richiesta, nome, codice, **dati):
        """Prende in carico, se serve, e completa l'attività attraverso le pagine."""
        self.entra(nome)
        attivita = self.aperta(richiesta)
        self.assertEqual(attivita.codice, codice)
        if attivita.assegnata_a is None:
            self.client.post(f"/attivita/{attivita.pk}/prendi/")
        risposta = self.client.post(f"/attivita/{attivita.pk}/", dati)
        self.assertRedirects(risposta, richiesta.get_absolute_url())
        attivita.refresh_from_db()
        self.assertIsNotNone(attivita.completata_il)

    def chiudi(self, richiesta):
        self.passo(richiesta, "elena", "conferma_importo", **OFFERTA)
        self.passo(richiesta, "elena", "registra_ordine", **ORDINE)
        self.passo(richiesta, "anna", "conferma")
        richiesta.refresh_from_db()
        self.assertEqual((richiesta.stato, richiesta.esito), ("conclusa", "Chiusa"))


class ProcessoTest(ProcessoTestBase):
    def test_una_firma_fino_alla_soglia(self):
        richiesta = self.nuova(importo_cent="5.000,00")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.chiudi(richiesta)
        pagina = self.client.get(richiesta.get_absolute_url())
        for testo in ("1.180,50 €", "15/01/2027", "Approva", "Copertura di spesa"):
            self.assertContains(pagina, testo)

    def test_due_firme_oltre_la_soglia(self):
        richiesta = self.nuova(importo_cent="5.000,01")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        attivita = self.aperta(richiesta)
        self.client.post(f"/attivita/{attivita.pk}/prendi/")
        attivita.refresh_from_db()
        self.assertIsNone(attivita.assegnata_a, "chi ha firmato per primo non può firmare di nuovo")
        self.passo(richiesta, "dario", "seconda_firma", esito_seconda="approva")
        self.chiudi(richiesta)

    def test_correzioni_e_rifiuto(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="assente", nota_copertura="Capitolo esaurito")
        self.entra("anna")
        modulo = self.client.get(f"/attivita/{self.aperta(richiesta).pk}/")
        self.assertContains(modulo, 'value="1.200,00"')
        self.assertContains(modulo, "Capitolo esaurito")
        self.passo(richiesta, "anna", "compila", **ACQUISTO)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="rifiuta", nota_decisione="Non serve")
        richiesta.refresh_from_db()
        self.assertEqual((richiesta.stato, richiesta.esito), ("conclusa", "Rifiutata"))

    def test_rifiuto_senza_nota_non_passa(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        attivita = self.aperta(richiesta)
        self.entra("carla")
        self.client.post(f"/attivita/{attivita.pk}/prendi/")
        self.assertContains(self.client.post(f"/attivita/{attivita.pk}/", {"esito": "rifiuta"}), "obbligatorio per la scelta")
        self.assertEqual(self.aperta(richiesta), attivita)

    def test_non_si_approva_la_propria_richiesta(self):
        richiesta = self.nuova("carla")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.entra("carla")
        self.assertEqual(motore.da_fare(User.objects.get(username="carla")), ([], []))
        self.client.post(f"/attivita/{self.aperta(richiesta).pk}/prendi/")
        self.assertIsNone(self.aperta(richiesta).assegnata_a)

    def test_presa_in_carico_esclusiva_e_rilascio(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        attivita = self.aperta(richiesta)
        carla, franco = (User.objects.get(username=n) for n in ("carla", "franco"))
        motore.prendi_in_carico(attivita, carla)
        with self.assertRaises(motore.OperazioneNonValida):
            motore.prendi_in_carico(attivita, franco)
        with self.assertRaises(motore.OperazioneNonValida):
            motore.completa(attivita, franco, {"esito": "approva"})
        motore.rilascia(attivita, carla)
        motore.prendi_in_carico(attivita, franco)
        motore.completa(attivita, franco, {"esito": "approva"})
        with self.assertRaisesRegex(motore.OperazioneNonValida, "già stata completata"):
            motore.completa(attivita, franco, {"esito": "approva"})

    def test_cruscotto(self):
        for giorni in (0, 5, 12):
            richiesta = self.nuova(oggetto=f"Da {giorni}")
            Attivita.objects.filter(pk=self.aperta(richiesta).pk).update(creata=timezone.now() - timedelta(days=giorni))
        self.entra("bruno")
        risposta = self.client.get("/")
        self.assertEqual([a["n"] for a in risposta.context["attese"]], [1, 0, 1, 1])
        self.assertEqual(list(risposta.context["ferme"]), [{"nome": "Verifica la copertura", "n": 3}])
        self.assertContains(risposta, "Da 12 giorni")
        filtrate = "/richieste/?vista=tutte&attesa="
        self.assertContains(self.client.get(filtrate + "Verifica+la+copertura"), "/richieste/", count=self.client.get(
            "/richieste/?vista=tutte").content.count(b"/richieste/"))
        self.assertContains(self.client.get(filtrate + "Altro"), "Nessuna richiesta trovata")
        self.entra("anna")
        risposta = self.client.get("/")
        self.assertEqual((risposta.context["quante_avviate"], risposta.context["attese_max"]), (3, 0))
        self.assertContains(risposta, "in attesa di Ragioneria", count=3)
        self.entra("zoe")  # nessun ruolo: non vede il lavoro degli altri
        self.assertEqual(self.client.get("/").context["ferme"], [])

    def test_grafici_e_collegamenti(self):
        prima, seconda, terza = (self.nuova(oggetto=nome) for nome in ("Sedie", "Carta", "Toner"))
        Richiesta.objects.filter(pk=prima.pk).update(stato="conclusa")
        Richiesta.objects.filter(pk=seconda.pk).update(creata=timezone.now() - timedelta(days=400))
        Attivita.objects.filter(pk=self.aperta(terza).pk).update(creata=timezone.now() - timedelta(days=8))
        self.entra("admin")
        risposta = self.client.get("/")
        self.assertEqual([(f["n"], f["percento"]) for f in risposta.context["stati"]["fette"]], [(2, 67), (1, 33)])
        self.assertEqual([(f["n"], f["tracciato"]) for f in risposta.context["processi"]["fette"]], [(3, "")])  # una sola: un cerchio
        self.assertEqual([m["n"] for m in risposta.context["mesi"]], [0, 0, 0, 0, 0, 2])
        self.assertContains(risposta, '<span class="stato ritardo">1</span>')
        aperte = {}
        for grafico in ("stati", "processi"):
            aperte |= {f["url"]: f["n"] for f in risposta.context[grafico]["fette"]}
        aperte |= {m["url"]: m["n"] for m in risposta.context["mesi"]} | {risposta.context["collegamenti"]["gestione"][0][1]: 1}
        for indirizzo, quante in aperte.items():  # ogni elenco contiene proprio le richieste contate
            self.assertEqual(self.client.get(indirizzo).context["pagina"].paginator.count, quante, indirizzo)
        due = self.client.get("/richieste/?vista=tutte&stato=in_corso&ferme=1&pagina=1")
        self.assertEqual([f["senza"] for f in due.context["filtri"]], ["?vista=tutte&ferme=1", "?vista=tutte&stato=in_corso"])
        for strano in ("stato=x", "processo=x", "processo=²", "mese=2026-13", "mese=x"):
            self.assertEqual(self.client.get("/richieste/?vista=tutte&" + strano).context["pagina"].paginator.count, 3, strano)
        for nome, collegamenti, avvii in (("anna", 0, 1), ("bruno", 0, 0), ("zoe", 0, 0)):
            self.entra(nome)
            risposta = self.client.get("/")
            self.assertEqual((len(risposta.context["collegamenti"]["gestione"]), len(risposta.context["avviabili"])), (collegamenti, avvii), nome)
            self.assertEqual("In cifre" in risposta.content.decode(), nome != "zoe")  # chi non vede richieste non ne vede il numero
        self.assertNotContains(self.client.get(f"/richieste/?vista=tutte&processo={terza.processo_id}"), terza.processo.nome)

    def test_aspetto_unico_e_sempre_chiaro(self):
        self.entra("admin")
        for indirizzo, attuale in (("/", "Dashboard"), ("/amministrazione/", "Amministrazione"), ("/amministrazione/auth/user/", "Amministrazione"),
                                   ("/amministrazione/lingue/", "Amministrazione")):
            pagina = self.client.get(indirizzo).content.decode()
            self.assertRegex(pagina, rf'aria-current="page"\s*>{attuale}', indirizzo)
            for voce in ("Dashboard", "Richieste", "Tabelle", "Progettazione", "Amministrazione", "Esci"):
                self.assertIn(f">{voce}<", pagina, indirizzo)
            self.assertNotRegex(pagina, "theme.js|dark_mode|theme-toggle", indirizzo)
        radice = Path(__file__).resolve().parent
        for file in [radice.parent / "pannello.html", *(radice / "static" / "processi").glob("*.css"), *(radice / "static/processi/editor").glob("*.css")]:
            self.assertNotRegex(file.read_text(encoding="utf-8"), "prefers-color-scheme|color-scheme: light dark", file.name)

    def test_molte_attivita_e_molte_procedure(self):
        for i in range(10):
            self.nuova(oggetto=f"Oggetto {i}")
        self.entra("bruno")
        self.assertContains(self.client.get("/"), "Mostra le altre 2")
        torta = cruscotto.torta("Prova", [{"nome": "a", "n": 1, "colore": "c1"}, {"nome": "b", "n": 3, "colore": "c2"}])
        self.assertEqual([f["tracciato"] for f in torta["fette"]], [
            "M0 0L0.000 -50.000A50 50 0 0 1 50.000 -0.000Z", "M0 0L50.000 -0.000A50 50 0 1 1 -0.000 -50.000Z"])
        origine = Processo.objects.first()
        for i in range(5):
            [altro] = Processo.objects.bulk_create([Processo(codice=f"altro{i}", nome=f"Altro {i}", ruolo_avvio=origine.ruolo_avvio)])
            Richiesta.objects.filter(titolo=f"Oggetto {i}").update(processo=altro)
        torta = cruscotto.per_processo(Richiesta.objects.all())
        self.assertEqual([(f["n"], f["colore"]) for f in torta["fette"]], [(5, "c1"), (1, "c2"), (1, "c3"), (1, "c4"), (2, "altre")])
        self.assertEqual(torta["fette"][-1]["nome"], "Altre 2 procedure")

    def test_visibilita_e_allegati(self):
        file = SimpleUploadedFile("preventivo è.pdf", b"contenuto")
        richiesta = self.nuova(allegato=file)
        allegato = Allegato.objects.get()
        for nome, codice in {"anna": 200, "bruno": 200, "admin": 200, "elena": 404, "zoe": 404}.items():
            self.entra(nome)
            self.assertEqual(self.client.get(richiesta.get_absolute_url()).status_code, codice, nome)
            risposta = self.client.get(f"/allegati/{allegato.pk}/")
            self.assertEqual(risposta.status_code, codice, nome)
            if codice == 200:
                self.assertEqual(b"".join(risposta.streaming_content), b"contenuto")
                self.assertTrue(risposta["Content-Disposition"].startswith("attachment"))
        self.client.logout()
        self.assertRedirects(self.client.get("/"), "/accesso/?next=/")

    def test_allegato_di_tipo_non_ammesso(self):
        self.entra("anna")
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        attivita = Attivita.objects.latest("pk")
        dati = {**ACQUISTO, "allegato": SimpleUploadedFile("virus.exe", b"x")}
        self.assertEqual(self.client.post(f"/attivita/{attivita.pk}/", dati).status_code, 200)
        self.assertFalse(Allegato.objects.exists())

    def test_avvio_solo_con_ruolo_e_processo_attivo(self):
        self.entra("zoe")
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        self.processo.attivo = False
        self.processo.save()
        self.entra("anna")
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        self.assertFalse(Richiesta.objects.exists())

    def test_annullamento_solo_in_compilazione(self):
        richiesta = self.nuova()
        self.client.post(f"/richieste/{richiesta.pk}/annulla/")
        richiesta.refresh_from_db()
        self.assertEqual(richiesta.stato, "in_corso")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="assente", nota_copertura="No")
        self.entra("anna")
        self.client.post(f"/richieste/{richiesta.pk}/annulla/")
        richiesta.refresh_from_db()
        self.assertEqual(richiesta.stato, "annullata")
        self.assertEqual(motore.da_fare(User.objects.get(username="anna")), ([], []))
        self.assertEqual(self.client.get(richiesta.get_absolute_url()).status_code, 200)

    def test_ricerca(self):
        richiesta = self.nuova()
        self.assertContains(self.client.get("/richieste/", {"cerca": "sed"}), "Sedie")
        self.assertContains(self.client.get("/richieste/", {"cerca": str(richiesta.pk)}), "Sedie")
        self.assertNotContains(self.client.get("/richieste/", {"cerca": "²", "pagina": "x"}), "Sedie")

    def test_soglia_modificata_dall_amministrazione(self):
        gia_avviata = self.nuova(importo_cent="900,00")
        self.entra("admin")
        parametro = Parametro.objects.get()
        dati = {"nome": "Acquisti", "attivo": "on", "parametri-TOTAL_FORMS": 1, "parametri-INITIAL_FORMS": 1,
                "parametri-0-id": parametro.pk, "parametri-0-processo": self.processo.pk}
        indirizzo = f"/amministrazione/processi/processo/{self.processo.pk}/change/"
        self.assertContains(self.client.get(indirizzo), "5.000,00")
        self.assertEqual(self.client.post(indirizzo, {**dati, "parametri-0-testo": "boh"}).status_code, 200)
        self.assertEqual(self.client.post(indirizzo, {**dati, "parametri-0-testo": "800,00"}).status_code, 302)
        parametro.refresh_from_db()
        self.assertEqual(parametro.valore, 80000)
        nuova = self.nuova(importo_cent="900,00")
        for richiesta, attesa in ((gia_avviata, "conferma_importo"), (nuova, "seconda_firma")):
            self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
            self.passo(richiesta, "carla", "decisione", esito="approva")
            self.assertEqual(self.aperta(richiesta).codice, attesa)

    def test_caricamento_di_un_processo(self):
        self.entra("admin")
        indirizzo = "/amministrazione/processi/processo/add/"
        moduli = SimpleUploadedFile("m.json", json.dumps(MODULI).encode())
        self.assertContains(self.client.post(indirizzo, {"nome": "X"}), "serve il file BPMN")
        doppio = SimpleUploadedFile("p.bpmn", BPMN.encode())
        self.assertContains(self.client.post(indirizzo, {"nome": "X", "file_bpmn": doppio, "file_moduli": moduli}), "esiste già")
        nuovo = SimpleUploadedFile("p.bpmn", BPMN.replace("richiesta_acquisto", "missione").encode())
        moduli.seek(0)
        risposta = self.client.post(indirizzo, {"nome": "Missione", "attivo": "on", "file_bpmn": nuovo, "file_moduli": moduli})
        self.assertEqual(risposta.status_code, 302)
        self.assertEqual(Processo.objects.get(codice="missione").parametri.count(), 1)

    def test_pagine_di_amministrazione(self):
        richiesta = self.nuova()
        attivita = self.aperta(richiesta)
        self.entra("admin")
        for pagina in ("", "processi/richiesta/", f"processi/richiesta/{richiesta.pk}/change/", "processi/attivita/",
                       f"processi/attivita/{attivita.pk}/change/", "auth/user/"):
            self.assertEqual(self.client.get(f"/amministrazione/{pagina}").status_code, 200, pagina)

    def test_errore_del_motore_non_salva_nulla(self):
        richiesta = self.nuova()
        bruno, attivita = User.objects.get(username="bruno"), self.aperta(richiesta)
        motore.prendi_in_carico(attivita, bruno)
        with self.assertLogs("processi.motore"), self.assertRaises(motore.OperazioneNonValida):
            motore.completa(attivita, bruno, {})  # manca il campo che serve alla condizione
        self.assertEqual(self.aperta(richiesta), attivita)

    def test_prepara_ripetibile(self):
        call_command("prepara", senza_amministratore=True)
        self.assertEqual(Processo.objects.count(), 1)  # l'ambiente effettivo non riceve procedure
        with override_settings(PROVA=True):
            for _ in range(2):
                call_command("prepara", senza_amministratore=True)
        self.assertEqual(Processo.objects.count(), len(prepara.PROCESSI))
        with override_settings(PROVA=False), self.assertRaises(CommandError):
            call_command("dati_prova")

    def test_un_utente_di_prova_per_ogni_funzione(self):
        call_command("prepara", senza_amministratore=True)
        anna = User.objects.get(username="anna")
        anna.groups.set(Group.objects.filter(name__in=["Richiedente", "Responsabile"]))
        Group.objects.create(name="Ufficio nuovo")
        with override_settings(PROVA=True):
            for _ in range(2):
                call_command("dati_prova", stdout=StringIO())
        for ruolo in Group.objects.all():
            utente = User.objects.get(username=dati_prova.nome_utente(ruolo.name))
            self.assertEqual([g.name for g in utente.groups.all()], [ruolo.name])
            self.assertTrue(utente.check_password(dati_prova.PASSWORD))
            self.assertIn((utente.username, ruolo.name, True), dati_prova.elenco())
        self.assertEqual(anna.groups.count(), 2)  # chi c'era già non cambia

    def test_modello_rifiuta_definizioni_sbagliate(self):
        with self.assertRaises(ValidationError):
            Processo(nome="X", bpmn="<x/>", moduli={}).full_clean(exclude=["ruolo_avvio"])

    def test_importo_superiore_ripete_l_approvazione(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.passo(richiesta, "elena", "conferma_importo", fornitore="Rossi", importo_effettivo_cent="1.200,01")
        self.passo(richiesta, "anna", "compila", **{**ACQUISTO, "importo_cent": "1.300,00"})
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.chiudi(richiesta)

    def test_dati_mostrati_a_chi_svolge_l_attivita(self):
        self.entra("bruno")
        for visibili, presenti in ((None, 2), (["oggetto"], 1)):
            if visibili:
                self.processo.moduli["attivita"]["verifica_copertura"]["dati_visibili"] = visibili
                self.processo.save()
            attivita = self.aperta(self.nuova())
            motore.prendi_in_carico(attivita, User.objects.get(username="bruno"))
            self.entra("bruno")
            pagina = self.client.get(f"/attivita/{attivita.pk}/").content.decode().split("<h2>Storico")[0]
            self.assertIn("Dati della richiesta", pagina)
            self.assertEqual(("<dd>Sedie" in pagina) + ("1.200,00 €" in pagina), presenti)

    # --- progettazione

    def bozza(self, **valori):
        """Apre la bozza del processo e restituisce i dati da inviare."""
        self.entra("admin")
        self.client.post(f"/progettazione/processo/{self.processo.pk}/")
        bozza = Bozza.objects.get()
        self.assertEqual(self.client.get(f"/progettazione/{bozza.pk}/").status_code, 200)
        return bozza, {"nome": "Acquisti", "descrizione": "", "bpmn": bozza.bpmn, "moduli": copy.deepcopy(bozza.moduli),
                       "revisione": bozza.revisione, **valori}

    def invia(self, bozza, azione, dati):
        return self.client.post(f"/progettazione/{bozza.pk}/{azione}/", dati, content_type="application/json")

    def test_progettazione_riservata(self):
        bozza, dati = self.bozza()
        self.entra("anna")
        self.assertNotContains(self.client.get("/"), "Progettazione")
        for risposta in (self.client.get("/progettazione/"), self.client.get(f"/progettazione/{bozza.pk}/"),
                         self.invia(bozza, "pubblica", dati), self.client.post("/progettazione/nuovo/", {"nome": "x"}),
                         self.client.post("/progettazione/anteprima/", {}, content_type="application/json")):
            self.assertEqual(risposta.status_code, 403)
        call_command("prepara", senza_amministratore=True)
        User.objects.get(username="anna").groups.add(Group.objects.get(name="Progettazione dei processi"))
        self.assertEqual(self.client.get("/progettazione/").status_code, 200)

    def test_elimina_bozza(self):
        bozza, _ = self.bozza()
        indirizzo = f"/progettazione/{bozza.pk}/elimina/"
        self.entra("anna")
        self.assertEqual(self.client.post(indirizzo, {"revisione": bozza.revisione}).status_code, 403)
        self.entra("admin")
        self.assertContains(self.client.get("/progettazione/"), indirizzo)
        self.assertContains(self.client.get(indirizzo), "Il processo pubblicato")
        self.assertContains(self.client.post(indirizzo, {"revisione": 999}, follow=True), "Nel frattempo")
        self.assertTrue(Bozza.objects.filter(pk=bozza.pk).exists())
        self.assertContains(self.client.post(indirizzo, {"revisione": bozza.revisione}, follow=True), "eliminata")
        self.assertFalse(Bozza.objects.exists())
        self.assertTrue(Processo.objects.filter(pk=self.processo.pk).exists())
        self.assertContains(self.client.get(indirizzo, follow=True), "non c&#x27;è più")
        self.client.post("/progettazione/nuovo/", {"nome": "Mai pubblicato"})
        nuova = Bozza.objects.get()
        self.assertContains(self.client.get(f"/progettazione/{nuova.pk}/elimina/"), "mai stato pubblicato")
        self.client.post(f"/progettazione/{nuova.pk}/elimina/", {"revisione": nuova.revisione})
        self.assertFalse(Bozza.objects.exists())

    def test_bozza_incompleta_si_salva_ma_non_si_pubblica(self):
        bozza, dati = self.bozza()
        dati["bpmn"] = dati["bpmn"].replace('name="Decide sulla richiesta"', 'name=""')
        self.assertEqual(self.invia(bozza, "salva", dati).json(), {"revisione": 2})
        risposta = self.invia(bozza, "pubblica", {**dati, "revisione": 2})
        self.assertEqual((risposta.status_code, risposta.json()["elemento"]), (422, "decisione"))
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.bpmn, BPMN)

    def test_salvataggio_su_revisione_vecchia(self):
        bozza, dati = self.bozza()
        self.assertEqual(self.invia(bozza, "salva", dati).status_code, 200)
        self.assertEqual(self.invia(bozza, "salva", {**dati, "nome": "Altro"}).status_code, 409)
        bozza.refresh_from_db()
        self.assertEqual(bozza.nome, "Acquisti")
        for sbagliati in ({}, [], {**dati, "moduli": []}):
            self.assertEqual(self.invia(bozza, "salva", sbagliati).status_code, 400)

    def test_pubblicazione_e_versioni(self):
        vecchia = self.nuova()
        bozza, dati = self.bozza()
        dati["moduli"]["attivita"]["verifica_copertura"]["istruzioni"] = "Guarda il capitolo"
        dati["moduli"]["attivita"]["attivita_tolta"] = {"campi": []}
        self.assertIn("vai", self.invia(bozza, "pubblica", dati).json())
        self.assertFalse(Bozza.objects.exists())
        self.processo.refresh_from_db()
        self.assertNotIn("attivita_tolta", self.processo.moduli["attivita"])
        self.assertEqual([v.numero for v in self.processo.versioni.all()], [2, 1])
        nuova = self.nuova()
        self.entra("bruno")
        for richiesta, presente in ((vecchia, False), (nuova, True)):
            attivita = self.aperta(richiesta)
            self.client.post(f"/attivita/{attivita.pk}/prendi/")
            pagina = self.client.get(f"/attivita/{attivita.pk}/")
            self.assertEqual("Guarda il capitolo" in pagina.content.decode(), presente)
        bozza, _ = self.bozza()
        prima = self.processo.versioni.get(numero=1)
        self.client.post(f"/progettazione/{bozza.pk}/riprendi/{prima.pk}/")
        bozza.refresh_from_db()
        self.assertEqual(bozza.moduli, MODULI)

    def test_nuovo_processo_dal_modello_vuoto(self):
        self.entra("admin")
        for _ in range(2):
            self.client.post("/progettazione/nuovo/", {"nome": "Ferie è permessi"})
        self.assertEqual({b.codice for b in Bozza.objects.all()}, {"processo_ferie_e_permessi", "processo_ferie_e_permessi_2"})

    def test_anteprima(self):
        self.entra("admin")
        campi = [{"nome": "t", "etichetta": "<b>Sezione</b>", "tipo": "titolo"}, {"nome": "x", "etichetta": "Va bene", "tipo": "casella"}]
        risposta = self.client.post("/progettazione/anteprima/", {"scheda": {"campi": campi}}, content_type="application/json")
        self.assertIn("&lt;b&gt;Sezione", risposta.json()["html"])
        campi[0]["tipo"] = "boh"
        risposta = self.client.post("/progettazione/anteprima/", {"scheda": {"campi": campi}}, content_type="application/json")
        self.assertEqual(risposta.status_code, 422)

    def test_prepara_aggiorna_solo_il_processo_non_modificato(self):
        vecchio = BPMN.replace("Compila e invia", "Compila")
        self.processo.bpmn = vecchio
        self.processo.save()
        call_command("prepara", senza_amministratore=True)
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.bpmn, vecchio)
        with mock.patch.object(prepara, "VERSIONI_SUPERATE", {prepara.impronta(vecchio, MODULI)}):
            call_command("prepara", senza_amministratore=True)
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.bpmn, BPMN)


    def assegna(self, attivita, nome, **altro):
        self.entra("admin")
        utente = User.objects.get(username=nome)
        return self.client.post(f"/amministrazione/processi/attivita/{attivita.pk}/change/", {"assegnata_a": utente.pk, **altro})

    def test_attivita_assegnata_a_chi_non_ha_il_ruolo(self):
        richiesta = self.nuova("carla")
        attivita = self.aperta(richiesta)
        self.assertEqual(self.assegna(attivita, "anna").status_code, 302)
        self.entra("anna")
        self.assertContains(self.client.get("/"), "In carico a te")
        self.assertContains(self.client.get(f"/attivita/{attivita.pk}/"), 'name="copertura"')
        self.passo(richiesta, "anna", "verifica_copertura", copertura="presente")
        self.entra("carla")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "assegnata da admin")
        self.assertIsNone(self.aperta(richiesta).assegnata_da)  # vale solo per quell'attività
        with self.assertRaises(motore.OperazioneNonValida):
            motore.prendi_in_carico(self.aperta(richiesta), User.objects.get(username="anna"))

    def test_assegnazioni_che_violano_le_firme(self):
        richiesta = self.nuova(importo_cent="6.000,00")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertContains(self.assegna(self.aperta(richiesta), "anna"), "approvare una tua richiesta")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.assertContains(self.assegna(self.aperta(richiesta), "carla"), "già svolto")
        self.assertIsNone(self.aperta(richiesta).assegnata_a)

    def test_assegnazione_forzata(self):
        richiesta = self.nuova(importo_cent="6.000,00")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        # anna non ha nessuno dei due ruoli, è la richiedente e mette entrambe le firme
        for codice, campo, regola in (("decisione", "esito", "approvare una tua richiesta"),
                                      ("seconda_firma", "esito_seconda", "approvare una tua richiesta. Hai già svolto")):
            self.assertContains(self.assegna(self.aperta(richiesta), "anna"), "Forza l&#x27;assegnazione")
            self.assertEqual(self.assegna(self.aperta(richiesta), "anna", forza="on").status_code, 302)
            self.passo(richiesta, "anna", codice, **{campo: "approva"})
            self.assertIn(regola, richiesta.attivita.get(codice=codice).regola_ignorata)
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "forzando la regola", count=2)
        self.assertEqual(self.aperta(richiesta).codice, "conferma_importo")

    def test_riassegna_dalla_pagina_della_richiesta(self):
        richiesta = self.nuova(importo_cent="6.000,00")
        attivita = self.aperta(richiesta)
        indirizzo, id_ = f"/attivita/{attivita.pk}/riassegna/", {u.username: u.pk for u in User.objects.all()}
        for nome in ("anna", "bruno"):
            self.entra(nome)
            self.assertNotContains(self.client.get(richiesta.get_absolute_url()), "Riassegna")
            self.assertEqual(self.client.get(indirizzo).status_code, 403)
            self.assertEqual(self.client.post(indirizzo, {"assegnata_a": id_[nome]}).status_code, 403)
        self.entra("admin")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), indirizzo)
        self.assertContains(self.client.get(indirizzo), '<optgroup label="Con il ruolo Ragioneria">')
        self.assertRedirects(self.client.post(indirizzo, {"assegnata_a": id_["dario"]}), richiesta.get_absolute_url())
        attivita = self.aperta(richiesta)
        self.assertEqual((attivita.assegnata_a.username, attivita.assegnata_da.username), ("dario", "admin"))
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "Assegnata da admin")
        self.assertContains(self.client.post(indirizzo, {"assegnata_a": id_["dario"]}, follow=True), "non è cambiata")
        self.client.post(indirizzo, {"assegnata_a": ""})  # di nuovo a chi ha il ruolo
        attivita = self.aperta(richiesta)
        self.assertEqual((attivita.assegnata_a, attivita.assegnata_da), (None, None))
        # Passa da una persona all'altra anche quando qualcuno l'ha già presa in carico.
        motore.prendi_in_carico(attivita, User.objects.get(username="bruno"))
        self.client.post(indirizzo, {"assegnata_a": id_["dario"]})
        self.entra("bruno")
        self.assertRedirects(self.client.get(indirizzo.replace("riassegna/", "")), richiesta.get_absolute_url())
        self.passo(richiesta, "dario", "verifica_copertura", copertura="presente")
        self.entra("admin")
        self.assertContains(self.client.get(indirizzo, follow=True), "ancora da svolgere")
        # Una regola che lo vieta ferma l'assegnazione, finché non si forza.
        attivita = self.aperta(richiesta)
        indirizzo = f"/attivita/{attivita.pk}/riassegna/"
        risposta = self.client.post(indirizzo, {"assegnata_a": id_["anna"]})
        self.assertContains(risposta, "approvare una tua richiesta")
        self.assertContains(risposta, "in attesa di Responsabile")
        self.assertIsNone(self.aperta(richiesta).assegnata_a)
        with self.assertRaises(motore.OperazioneNonValida):
            motore.riassegna(attivita, User.objects.get(username="admin"), User.objects.get(username="anna"))
        self.client.post(indirizzo, {"assegnata_a": id_["anna"], "forza": "on"})
        self.assertIn("approvare", self.aperta(richiesta).regola_ignorata)
        self.passo(richiesta, "anna", "decisione", esito="approva")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "forzando la regola")

    def test_riassegna_un_attivita_senza_ruolo_e_chi_non_e_attivo(self):
        self.entra("anna")
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        richiesta = Richiesta.objects.latest("pk")
        attivita = self.aperta(richiesta)
        self.assertIsNone(attivita.ruolo)
        User.objects.filter(username="zoe").update(is_active=False)
        self.entra("admin")
        indirizzo = f"/attivita/{attivita.pk}/riassegna/"
        for scelta in ("", User.objects.get(username="zoe").pk):
            self.assertEqual(self.client.post(indirizzo, {"assegnata_a": scelta}).status_code, 200)
        self.assertEqual(self.aperta(richiesta).assegnata_a.username, "anna")
        self.client.post(indirizzo, {"assegnata_a": User.objects.get(username="bruno").pk})
        self.assertEqual(self.aperta(richiesta).assegnata_a.username, "bruno")

    def test_forzatura_vale_solo_per_quella_persona(self):
        richiesta = self.nuova(importo_cent="6.000,00")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.assegna(self.aperta(richiesta), "carla", forza="on")
        attivita = self.aperta(richiesta)
        self.assertIn("già svolto", attivita.regola_ignorata)
        motore.rilascia(attivita, attivita.assegnata_a)
        with self.assertRaisesRegex(motore.OperazioneNonValida, "già svolto"):
            motore.prendi_in_carico(self.aperta(richiesta), User.objects.get(username="carla"))
        self.assegna(self.aperta(richiesta), "dario", forza="on")  # nessuna regola violata: niente da segnalare
        self.assertEqual(self.aperta(richiesta).regola_ignorata, "")

    def test_una_persona_con_tutti_i_ruoli(self):
        """La regola del processo la ferma e lo spiega; tolta la regola, può fare tutto lei."""
        User.objects.get(username="anna").groups.set(Group.objects.all())
        richiesta = self.nuova()
        self.passo(richiesta, "anna", "verifica_copertura", copertura="presente")
        for pagina in ("/", richiesta.get_absolute_url()):
            self.assertContains(self.client.get(pagina), "Non puoi approvare una tua richiesta.")
        attivita = self.aperta(richiesta)
        risposta = self.client.post(f"/attivita/{attivita.pk}/prendi/", follow=True)
        self.assertContains(risposta, "Non puoi approvare una tua richiesta.")
        moduli = copy.deepcopy(MODULI)
        del moduli["attivita"]["decisione"]["non_richiedente"]
        self.processo.moduli = moduli
        self.processo.save()
        richiesta = self.nuova()
        self.passo(richiesta, "anna", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "anna", "decisione", esito="approva")

    def test_chi_perde_il_ruolo_legge_il_motivo(self):
        richiesta = self.nuova()
        attivita, bruno = self.aperta(richiesta), User.objects.get(username="bruno")
        motore.prendi_in_carico(attivita, bruno)
        bruno.groups.clear()
        self.entra("bruno")
        self.assertContains(self.client.get(f"/attivita/{attivita.pk}/", follow=True), "serve il ruolo Ragioneria")

    def test_correzione_dei_dati_gia_inseriti(self):
        moduli = copy.deepcopy(MODULI)
        moduli["attivita"]["verifica_copertura"]["modificabili"] = ["importo_cent", "motivazione", "allegato", "sparito"]
        self.processo.moduli = moduli
        self.processo.save()
        richiesta = self.nuova()
        attivita = self.aperta(richiesta)
        self.entra("bruno")
        self.client.post(f"/attivita/{attivita.pk}/prendi/")
        pagina = self.client.get(f"/attivita/{attivita.pk}/")
        self.assertContains(pagina, 'value="1.200,00"')
        self.assertNotContains(pagina, 'name="allegato"')
        risposta = self.client.post(f"/attivita/{attivita.pk}/", {"copertura": "presente", "importo_cent": "", "motivazione": "x"})
        self.assertEqual(risposta.status_code, 200)  # resta obbligatorio
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente", importo_cent="6.000,00", motivazione="x")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.assertEqual(self.aperta(richiesta).codice, "seconda_firma")  # il percorso usa il nuovo importo
        richiesta.refresh_from_db()
        self.assertEqual(richiesta.dati["importo_cent"], 600000)
        self.assertEqual(richiesta.attivita.get(codice="compila").dati["importo_cent"], 120000)


TABELLA = {"nome": "articoli", "etichetta": "Articoli", "tipo": "tabella", "obbligatorio": True, "colonne": [
    {"nome": "descrizione", "etichetta": "Descrizione", "tipo": "testo", "obbligatorio": True},
    {"nome": "prezzo", "etichetta": "Prezzo", "tipo": "importo", "totale": True},
    {"nome": "iva", "etichetta": "IVA", "tipo": "scelta", "scelte": [["22", "22%"], ["4", "4%"]]},
    {"nome": "entro", "etichetta": "Entro il", "tipo": "data"},
    {"nome": "urgente", "etichetta": "Urgente", "tipo": "casella"}]}


class TabellaTest(ProcessoTestBase):
    def moduli(self, **cambi):
        moduli = copy.deepcopy(MODULI)
        moduli["attivita"]["compila"]["campi"].append({**copy.deepcopy(TABELLA), **cambi})
        return moduli

    def righe(self, *righe):
        dati = {"articoli-riga": [str(i) for i in range(len(righe))]}
        for i, riga in enumerate(righe):
            dati |= {f"articoli-{i}-{colonna}": valore for colonna, valore in riga.items()}
        return dati

    def test_righe_totali_e_pdf(self):
        self.processo.bpmn = re.sub(r"\bimporto_cent (&[lg]t;=?) soglia", r"articoli_prezzo_totale \1 soglia", BPMN)
        documento = {"nome": "elenco", "titolo": "Elenco", "dopo": "compila", "contenuto": {"type": "doc", "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "Ecco:"},
                                              {"type": "campo", "attrs": {"chiave": "campo:articoli"}},
                                              {"type": "campo", "attrs": {"chiave": "campo:articoli_prezzo_totale"}}]}]}}
        self.processo.moduli = {**self.moduli(), "documenti": [documento]}
        self.processo.save()
        richiesta = self.nuova(**self.righe(
            {"descrizione": "Sedia <b>", "prezzo": "4.000,00", "iva": "22", "entro": "2027-02-01", "urgente": "on"},
            {"descrizione": "", "prezzo": ""}, {"descrizione": "Tavolo", "prezzo": "2.000,50"}))
        richiesta.refresh_from_db()
        self.assertEqual(richiesta.dati["articoli"], [
            {"descrizione": "Sedia <b>", "prezzo": 400000, "iva": "22", "entro": "2027-02-01", "urgente": True},
            {"descrizione": "Tavolo", "prezzo": 200050, "iva": "", "entro": None, "urgente": False}])
        self.assertEqual(richiesta.dati["articoli_prezzo_totale"], 600050)
        pagina = self.client.get(richiesta.get_absolute_url())
        for testo in ("Sedia &lt;b&gt;", "01/02/2027", "22%", "6.000,50 €"):
            self.assertContains(pagina, testo)
        self.assertEqual(Documento.objects.count(), 1)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.assertEqual(self.aperta(richiesta).codice, "seconda_firma")  # il totale supera la soglia

    def test_righe_non_valide(self):
        self.processo.moduli = self.moduli()
        self.processo.save()
        self.entra("anna")
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        attivita = Attivita.objects.latest("pk")

        def invia(**righe):
            risposta = self.client.post(f"/attivita/{attivita.pk}/", {**ACQUISTO, **righe})
            self.assertEqual(risposta.status_code, 200)
            return risposta
        self.assertContains(invia(), "Compila almeno una riga.")
        risposta = invia(**self.righe({"descrizione": "Sedia", "prezzo": "boh"}, {"prezzo": "3"}))
        self.assertContains(risposta, "Controlla le celle segnalate.")
        self.assertContains(risposta, 'value="Sedia"')
        self.assertContains(risposta, "Scrivi l&#x27;importo così", count=1)
        self.assertContains(risposta, "Questo campo è obbligatorio.", count=1)
        self.assertContains(invia(**self.righe(*[{"descrizione": "x"}] * 201)), "al massimo 200 righe")
        invia(**{"articoli-riga": ["x", "-1", "9" * 50]})

    def test_tabelle_non_valide(self):
        casi = [
            (dict(colonne=[]), "da 1 a 10 colonne"), (dict(colonne=[{"nome": "a", "etichetta": "A", "tipo": "allegato"}]), "non è valida"),
            (dict(colonne=[TABELLA["colonne"][0]] * 2), "ripetuto"), (dict(colonne=[{"nome": "a", "etichetta": " ", "tipo": "testo"}]), "etichetta"),
        ]
        for cambi, testo in casi:
            with self.assertRaisesRegex(DefinizioneNonValida, testo):
                esamina(BPMN, self.moduli(**cambi))
        with self.assertRaisesRegex(DefinizioneNonValida, "usa il totale"):
            esamina(BPMN.replace("copertura == 'presente'", "articoli == 'presente'"), self.moduli())

    def test_tabella_lunga_nel_pdf(self):
        voci = [{"nome": "articoli", "etichetta": "Articoli", "tipo": "tabella", "colonne": TABELLA["colonne"]}]
        righe = [{"descrizione": "x" * 200, "prezzo": 1}, *[{"descrizione": "parola " * 25, "prezzo": 5}] * 199]
        valori = {"campo:articoli": leggi_tabella(voci[0], righe)}
        campo = {"type": "campo", "attrs": {"chiave": "campo:articoli"}}
        cella = {"type": "tableCell", "content": [{"type": "paragraph", "content": [campo]}]}
        for blocco in ({"type": "paragraph", "content": [campo]}, {"type": "heading", "attrs": {"level": 1}, "content": [campo]},
                       {"type": "table", "content": [{"type": "tableRow", "content": [cella, cella]}]}):
            documento = {"titolo": "x", "contenuto": {"type": "doc", "content": [blocco]}}
            self.assertTrue(crea_pdf(documento, valori).startswith(b"%PDF"))


class FormuleTest(SimpleTestCase):
    VOCI = {n: {"nome": n, "etichetta": n, "tipo": t} for n, t in {
        "q": "numero", "p": "importo", "dal": "data", "al": "data", "nome": "testo", "foto": "allegati", "righe": "tabella"}.items()}
    VALORI = {"q": 3, "p": 1050, "dal": "2027-02-27", "al": "2027-03-02", "nome": "Ada"}

    def calcola(self, formula, tipo="importo", **valori):
        voce = {"nome": "x", "etichetta": "X", "tipo": tipo, "formula": formula}
        formule.controlla(voce, self.VOCI)
        return formule.calcola(voce, self.VOCI, self.VALORI | valori)

    def test_risultati(self):
        for formula, tipo, atteso in [
                ("q * p", "importo", 3150), ("p * 22%", "importo", 231), ("p * 0,1 + 1", "importo", 205), ("(q + 1) × 2", "numero", 8),
                ("al - dal + 1", "numero", 4), ("dal + 2", "data", timezone.datetime(2027, 3, 1).date()), ("p / 4", "importo", 263),
                ("-p", "importo", -1050), ("p - 20", "importo", -950), ("-q / 2", "numero", -2), ("p / p", "numero", 1),
                ('nome + " x 50% " + q', "testo", "Ada x 50% 3"), ("nome + p", "testo", "Ada10,50 €"), ("q / 2", "testo", "1,5"),
                ("al", "testo", "02/03/2027")]:
            self.assertEqual(self.calcola(formula, tipo), atteso, formula)
        self.assertEqual(scrivi_importo(-123456), "-1.234,56")

    def test_dati_mancanti(self):
        self.assertIsNone(self.calcola("al - dal", "numero", al=None))
        self.assertIsNone(self.calcola("p / q", q=0))
        self.assertEqual(self.calcola("p + 1", p=None), 100)
        with self.assertRaises(formule.RisultatoTroppoGrande):
            self.calcola("p * p * p", p=10**13)

    def test_formule_rifiutate(self):
        for formula, tipo, testo in [
                ("", "numero", "manca"), ("q *", "numero", "non è completa"), ("q ** 9", "numero", "permessi"), ("len(nome)", "numero", "permessi"),
                ("nome.x", "testo", "permessi"), ("__import__", "numero", "non è il nome"), ("boh + 1", "numero", "«boh»"), ("nome * 2", "testo", "solo \\+"),
                ("dal + al", "data", "con le date"), ("dal", "importo", "altro tipo"), ("foto", "testo", "non si può usare"),
                ("righe + 1", "numero", "totale di una sua colonna"), ("1" * 600, "numero", "troppo lunga"), ("(" * 240 + "q", "numero", "")]:
            with self.assertRaisesRegex(formule.FormulaNonValida, testo, msg=formula):
                self.calcola(formula, tipo)


class NuoviCampiTest(ProcessoTestBase):
    """Campi calcolati, liste e allegati multipli."""

    def setUp(self):
        super().setUp()
        self.elenco = Elenco.objects.create(nome="Sedi e uffici", voci=["Roma", "Bari"])
        self.moduli = moduli = copy.deepcopy(MODULI)
        moduli["attivita"]["compila"]["campi"] += [
            {"nome": "sede", "etichetta": "Sede", "tipo": "lista", "elenco": "sedi_e_uffici", "obbligatorio": True},
            {"nome": "righe", "etichetta": "Righe", "tipo": "tabella", "colonne": [
                {"nome": "pezzi", "etichetta": "Pezzi", "tipo": "numero"}, {"nome": "prezzo", "etichetta": "Prezzo", "tipo": "importo"},
                {"nome": "dove", "etichetta": "Dove", "tipo": "lista", "elenco": "sedi_e_uffici"},
                {"nome": "importo", "etichetta": "Importo", "tipo": "importo", "formula": "pezzi * prezzo", "totale": True}]},
            {"nome": "iva", "etichetta": "IVA", "tipo": "importo", "formula": "righe_importo_totale * 22%"},
            {"nome": "ivato", "etichetta": "Ivato", "tipo": "importo", "formula": "righe_importo_totale + iva"},
            {"nome": "foto", "etichetta": "Foto", "tipo": "allegati"}]
        moduli["attivita"]["verifica_copertura"]["campi"].append(
            {"nome": "oltre", "etichetta": "Oltre soglia", "tipo": "importo", "formula": "ivato - soglia_cent"})
        moduli["attivita"]["verifica_copertura"]["modificabili"] = ["righe", "sede"]
        self.processo.moduli = moduli
        self.processo.bpmn = re.sub(r"\bimporto_cent (&[lg]t;=?) soglia", r"ivato \1 soglia", BPMN)
        self.processo.save()

    def riga(self, pezzi, prezzo, numero=0, **altro):
        return {"righe-riga": [str(numero)], f"righe-{numero}-pezzi": pezzi, f"righe-{numero}-prezzo": prezzo,
                **{f"righe-{numero}-{n}": v for n, v in altro.items()}}

    def file(self, nome, contenuto=b"x"):
        return SimpleUploadedFile(nome, contenuto)

    def test_percorso_completo(self):
        richiesta = self.nuova(sede="Roma", iva="9,99", foto=[self.file("a.pdf"), self.file("b.png")],
                               **self.riga("3", "1.000,00", dove="Bari", importo="1,00"))
        richiesta.refresh_from_db()
        self.assertEqual(richiesta.dati["righe"], [{"pezzi": 3, "prezzo": 100000, "dove": "Bari", "importo": 300000}])
        self.assertEqual([richiesta.dati[n] for n in ("righe_importo_totale", "iva", "ivato", "sede")], [300000, 66000, 366000, "Roma"])
        self.assertEqual(list(Allegato.objects.order_by("pk").values_list("campo", "nome")), [("foto", "a.pdf"), ("foto", "b.png")])
        pagina = self.client.get(richiesta.get_absolute_url())
        for testo in ("3.660,00 €", "Scarica a.pdf", "Scarica b.png"):
            self.assertContains(pagina, testo)
        # Chi corregge le righe aggiorna anche i calcoli; un valore tolto dall'elenco resta valido dove c'era già.
        Elenco.objects.update(voci=["Lecce"])
        self.entra("bruno")
        attivita = self.aperta(richiesta)
        self.client.post(f"/attivita/{attivita.pk}/prendi/")
        self.assertContains(self.client.get(f"/attivita/{attivita.pk}/"), "Roma")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente", sede="Roma", **self.riga("5", "1.000,00", dove="Bari"))
        richiesta.refresh_from_db()
        self.assertEqual([richiesta.dati[n] for n in ("righe_importo_totale", "iva", "ivato")], [500000, 110000, 610000])
        soglia = Parametro.objects.get(nome="soglia_cent").valore
        self.assertEqual(richiesta.dati["oltre"], 610000 - soglia)
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.assertEqual(self.aperta(richiesta).codice, "seconda_firma")

    def test_valori_rifiutati(self):
        self.entra("anna")
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        indirizzo = f"/attivita/{Attivita.objects.latest('pk').pk}/"
        prova = lambda **dati: self.client.post(indirizzo, {**ACQUISTO, "sede": "Roma", **dati})
        self.assertContains(prova(sede="Milano"), "non è più nell&#x27;elenco")
        self.assertContains(prova(foto=[self.file("a.pdf"), self.file("b.exe")]), "b.exe: ")
        self.assertContains(prova(foto=[self.file(f"{i}.pdf") for i in range(21)]), "al massimo 20 file")
        self.assertContains(prova(**self.riga("999999999", "99.999.999.999,00")), "troppo grande")
        self.assertContains(prova(**self.riga("x", "5")), "Controlla le celle segnalate.")
        self.assertFalse(Allegato.objects.exists())
        self.assertRedirects(prova(**self.riga("", "")), Richiesta.objects.get().get_absolute_url())  # solo una riga vuota
        self.assertEqual((Richiesta.objects.get().dati["righe"], Richiesta.objects.get().dati["ivato"]), ([], 0))

    def test_definizioni_rifiutate(self):
        def con(testo, codice="compila", **campo):
            moduli = copy.deepcopy(self.moduli)
            moduli["attivita"][codice]["campi"].append({"nome": "z", "etichetta": "Z", "tipo": "importo", **campo})
            with self.assertRaisesRegex(DefinizioneNonValida, testo):
                esamina(BPMN, moduli)
        con("usa sé stesso", formula="z + 1")
        con("possono non esserci ancora", formula="importo_effettivo_cent")
        con("non è valido", formula="1", obbligatorio=True)
        con("non è valido", formula="1", tipo="scelta", scelte=[["a", "A"]])
        con("Scegli l'elenco", tipo="lista")
        moduli = copy.deepcopy(self.moduli)
        campi = moduli["attivita"]["compila"]["campi"]
        campi[-3], campi[-2] = campi[-2], campi[-3]
        with self.assertRaisesRegex(DefinizioneNonValida, "viene dopo"):
            esamina(BPMN, moduli)
        moduli = copy.deepcopy(self.moduli)
        moduli["attivita"]["compila"]["campi"][-5]["elenco"] = "boh"
        self.processo.moduli = moduli
        with self.assertRaisesRegex(ValidationError, "non c'è"):
            self.processo.full_clean()

    def test_elenchi_solo_amministratore(self):
        progettista = User.objects.create_user("gino", password="x", is_staff=True)
        call_command("prepara", senza_amministratore=True, stdout=StringIO())
        progettista.groups.set(Group.objects.filter(name="Progettazione dei processi"))
        bozza = Bozza.objects.create(codice="b", nome="B", bpmn=BPMN, moduli=self.moduli)
        base = "/amministrazione/processi/elenco/"
        for nome, stato, collegamento in (("gino", 403, False), ("admin", 200, True)):
            self.entra(nome)
            self.assertEqual(self.client.get(base).status_code, stato)
            self.assertEqual(self.client.get(f"{base}{self.elenco.pk}/change/").status_code, stato)
            self.assertEqual(b"data-amministra-elenchi" in self.client.get(f"/progettazione/{bozza.pk}/").content, collegamento)
        self.client.post(f"{base}{self.elenco.pk}/change/", {"nome": "Sedi", "testo": " Roma \n\nLa  Spezia\r\nRoma"})
        self.elenco.refresh_from_db()
        self.assertEqual((self.elenco.codice, self.elenco.voci), ("sedi_e_uffici", ["Roma", "La Spezia"]))
        self.assertEqual(self.client.post(f"{base}{self.elenco.pk}/delete/", {"post": "yes"}).status_code, 403)  # lo usa un processo
        libero = Elenco.objects.create(nome="Sedi e uffici", voci=["x"])
        self.assertEqual(libero.codice, "sedi_e_uffici_2")
        self.client.post(f"{base}{libero.pk}/delete/", {"post": "yes"})
        self.assertFalse(Elenco.objects.filter(pk=libero.pk).exists())

    def test_elenchi_esportati(self):
        self.entra("admin")
        pacchetto = self.client.get(f"/progettazione/processo/{self.processo.pk}/esporta/").content
        importa = lambda: self.client.post("/progettazione/importa/", {"file": SimpleUploadedFile("a.zip", pacchetto), "come": "copia"}, follow=True)
        self.assertNotContains(importa(), "elenchi che")
        Elenco.objects.all().delete()
        progettista = User.objects.create_user("gino", password="x")
        call_command("prepara", senza_amministratore=True, stdout=StringIO())
        progettista.groups.set(Group.objects.filter(name="Progettazione dei processi"))
        self.entra("gino")
        self.assertContains(importa(), "elenchi che qui non ci sono: Sedi e uffici")
        self.assertFalse(Elenco.objects.exists())
        self.entra("admin")
        self.assertContains(importa(), "Ho creato anche gli elenchi che usa: Sedi e uffici")
        self.assertEqual(Elenco.objects.get().voci, ["Roma", "Bari"])

    def test_anteprima(self):
        self.entra("admin")
        chiama = lambda *campi, altre=None: self.client.post("/progettazione/anteprima/", json.dumps(
            {"scheda": {"campi": list(campi)}, "altre": altre or {}}), content_type="application/json").json()
        calcolato = {"nome": "z", "etichetta": "Z", "tipo": "importo", "formula": "p * 2"}
        self.assertIn("non è il nome", str(chiama(calcolato)))
        self.assertIn("data-calcolato", str(chiama(calcolato, altre={"p": {"nome": "p", "etichetta": "P", "tipo": "importo"}})))
        self.assertIn("data-calcolato", str(chiama({**calcolato, "formula": ""})))
        self.assertIn("multiple", str(chiama({"nome": "f", "etichetta": "F", "tipo": "allegati"})))


class DocumentiTest(ProcessoTestBase):
    def documento(self, *contenuto, **altro):
        return {"nome": "prova", "titolo": "Prova", "dopo": "compila",
                "contenuto": {"type": "doc", "content": list(contenuto)}, **altro}

    def moduli(self, *documenti):
        return {**copy.deepcopy(MODULI), "documenti": list(documenti)}

    def pubblica(self, *documenti):
        self.processo.moduli = self.moduli(*documenti)
        self.processo.save()

    def test_ordine_creato_e_scaricato(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.assertFalse(Documento.objects.exists())
        self.chiudi(richiesta)
        documento = Documento.objects.get()
        indirizzo = f"/documenti/{documento.pk}/"
        self.assertContains(self.client.get(richiesta.get_absolute_url()), indirizzo)
        self.assertContains(self.client.get(indirizzo), f"{indirizzo}pdf/")
        risposta = self.client.get(f"{indirizzo}pdf/")
        self.assertEqual((risposta["Content-Type"], risposta["X-Frame-Options"]), ("application/pdf", "SAMEORIGIN"))
        self.assertTrue(b"".join(risposta.streaming_content).startswith(b"%PDF"))
        risposta = self.client.get(f"{indirizzo}pdf/?scarica")
        self.assertIn(f'attachment; filename="Ordine_di_acquisto_{richiesta.pk}.pdf"', risposta["Content-Disposition"])
        self.assertTrue(b"".join(risposta.streaming_content))
        self.assertContains(self.client.get(richiesta.get_absolute_url()), f"{indirizzo}word/")
        self.assertContains(self.client.get(indirizzo), f"{indirizzo}word/")
        risposta = self.client.get(f"{indirizzo}word/")
        self.assertIn(f'attachment; filename="Ordine_di_acquisto_{richiesta.pk}.docx"', risposta["Content-Disposition"])
        word = Document(BytesIO(b"".join(risposta.streaming_content)))
        testo = "\n".join([p.text for p in word.paragraphs] + [c.text for t in word.tables for r in t.rows for c in r.cells])
        self.assertIn("1.180,50 €", testo)
        self.entra("dario")  # non ha a che fare con questa richiesta
        for fine in ("", "pdf/", "word/"):
            self.assertEqual(self.client.get(indirizzo + fine).status_code, 404)

    def test_chi_svolge_i_passi_seguenti_vede_tutti_i_documenti(self):
        self.pubblica(self.documento(), self.documento(nome="esito", titolo="Esito della verifica", dopo="verifica_copertura"))
        richiesta = self.nuova()
        self.entra("bruno")
        verifica = self.aperta(richiesta)
        self.client.post(f"/attivita/{verifica.pk}/prendi/")
        risposta = self.client.get(f"/attivita/{verifica.pk}/")
        self.assertContains(risposta, "Visualizza</a>", 1)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        # Vale anche per chi non c'entrava e riceve l'attività dall'amministratore.
        decisione, dario = self.aperta(richiesta), User.objects.get(username="dario")
        primo = Documento.objects.earliest("pk")
        self.entra("dario")
        self.assertEqual(self.client.get(f"/documenti/{primo.pk}/pdf/").status_code, 404)
        Attivita.objects.filter(pk=decisione.pk).update(assegnata_a=dario, ruolo=None)
        pagina = self.client.get(f"/attivita/{decisione.pk}/").content.decode()
        self.assertEqual(Documento.objects.count(), 2)
        for documento in Documento.objects.all():
            self.assertLess(pagina.index(f'data-pdf="/documenti/{documento.pk}/pdf/"'), pagina.index("<form method=\"post\" enctype"))
            for fine in ("", "pdf/", "word/"):
                risposta = self.client.get(f"/documenti/{documento.pk}/{fine}")
                self.assertEqual(risposta.status_code, 200)
                self.assertTrue(b"".join(risposta))  # letto fino in fondo, il file si chiude

    def test_i_documenti_creati_prima_restano_solo_pdf(self):
        self.pubblica(self.documento())
        richiesta = self.nuova()
        Documento.objects.update(word="")
        indirizzo = f"/documenti/{Documento.objects.get().pk}/"
        for pagina in (richiesta.get_absolute_url(), indirizzo):
            risposta = self.client.get(pagina)
            self.assertContains(risposta, "Scarica PDF")
            self.assertNotContains(risposta, "Scarica Word")
        self.assertEqual(self.client.get(f"{indirizzo}word/").status_code, 404)

    def test_word(self):
        def testo(valore, *stili):
            return {"type": "text", "text": valore, "marks": [{"type": s} for s in stili]}

        def paragrafo(*contenuto):
            return {"type": "paragraph", "attrs": {"textAlign": "center"}, "content": list(contenuto)}

        def cella(*contenuto, tipo="tableCell", **attributi):
            return {"type": tipo, "attrs": attributi, "content": list(contenuto)}
        righe = {"type": "campo", "attrs": {"chiave": "campo:righe"}}
        voce = {"type": "listItem", "content": [paragrafo(testo("Voce"))]}
        documento = self.documento(
            {"type": "heading", "attrs": {"level": 2}, "content": [testo("Titolo")]},
            paragrafo(testo("Neretto \x00\ud800", "bold", "underline"), {"type": "hardBreak"}, testo("a & <b>\tb")), paragrafo(),
            {"type": "orderedList", "attrs": {"start": 4}, "content": [voce, voce]}, {"type": "orderedList", "content": [voce]},
            {"type": "horizontalRule"}, {"type": "interruzione"}, paragrafo(testo("Prima"), righe, testo("dopo")),
            {"type": "table", "content": [
                {"type": "tableRow", "content": [cella(paragrafo(testo("A")), tipo="tableHeader", colspan=2)]},
                {"type": "tableRow", "content": [cella(paragrafo(righe)), cella(paragrafo(testo("C")), paragrafo(testo("D")))]}]},
            intestazione="Comune \x01di Prova", pie="Ufficio", orientamento="orizzontale", carattere="serif", corpo=12, margine=15)
        valore = ValoreTabella([("Descrizione", False), ("Importo", True)], [["Penne", "12,00 €"]], ["", "12,00 €"])
        word = Document(BytesIO(crea_docx(documento, {"campo:righe": valore})))
        testi = [p.text for p in word.paragraphs]
        self.assertEqual([t for t in testi if t.strip()], ["Titolo", "Neretto \na & <b>    b", "Voce", "Voce", "Voce", "Prima", "dopo"])
        self.assertEqual(word.paragraphs[0].style.name, "Heading 2")
        self.assertTrue(word.paragraphs[1].runs[0].bold and word.paragraphs[1].runs[0].underline)
        numeri = [p._p.pPr.numPr.numId.val for p in word.paragraphs if p._p.pPr is not None and p._p.pPr.numPr is not None]
        self.assertEqual((len(numeri), len(set(numeri))), (3, 2))  # il secondo elenco riparte da capo
        compilata, disegnata = word.tables
        self.assertEqual([[c.text for c in r.cells] for r in compilata.rows],
                         [["Descrizione", "Importo"], ["Penne", "12,00 €"], ["", "12,00 €"]])
        self.assertEqual([disegnata.cell(0, 1).text, disegnata.cell(1, 1).text], ["A", "C\nD"])
        self.assertEqual(disegnata.cell(1, 0).tables[0].cell(1, 0).text, "Penne")
        pagina = word.sections[0]
        self.assertGreater(pagina.page_width, pagina.page_height)
        self.assertEqual((pagina.header.paragraphs[0].text, pagina.footer.paragraphs[0].text), ("Comune di Prova", "Ufficio\tPagina 1 di 1"))
        self.assertEqual((word.styles["Normal"].font.name, word.styles["Normal"].font.size.pt), ("Times New Roman", 12))

    def test_valori_dei_dati(self):
        richiesta = self.nuova(oggetto="Sedie & <b>tavoli</b>")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        richiesta.refresh_from_db()
        valori = valori_richiesta(richiesta, {**richiesta.dati, "soglia_cent": 500000})
        attesi = {"campo:importo_cent": "1.200,00 €", "campo:copertura": "Presente", "valore:soglia_cent": "5.000,00 €",
                  "richiesta:numero": str(richiesta.pk), "attivita:verifica_copertura:esito": "Presente",
                  "campo:oggetto": "Sedie & <b>tavoli</b>", "campo:fornitore": ""}
        self.assertEqual({k: valori[k] for k in attesi}, attesi)

    def test_solo_per_certe_scelte_e_di_nuovo_dopo_una_correzione(self):
        regola = {"campo": "copertura", "valori": ["assente"]}
        self.pubblica(self.documento(), self.documento(nome="altro", dopo="verifica_copertura", solo_se=regola))
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="assente", nota_copertura="Manca")
        self.passo(richiesta, "anna", "compila", **ACQUISTO)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        richiesta.refresh_from_db()
        self.assertEqual([(d.codice, ultimo) for d, ultimo in richiesta.documenti],
                         [("prova", True), ("altro", True), ("prova", False)])

    def test_un_documento_pubblicato_dopo_vale_anche_per_le_richieste_in_corso(self):
        """L'ordine è spostato dopo «Compila e invia» e la richiesta è riportata a quel passaggio."""
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        moduli = copy.deepcopy(MODULI)
        moduli["documenti"][0]["dopo"] = "compila"
        self.processo.moduli = moduli
        self.processo.save()
        self.entra("anna")
        self.assertNotContains(self.client.get(richiesta.get_absolute_url()), "Documenti che mancano")
        self.assertEqual(self.client.post(f"/richieste/{richiesta.pk}/documento/", {"documento": "ordine"}).status_code, 403)
        self.entra("admin")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "Documenti che mancano")
        self.client.post(f"/attivita/{richiesta.attivita.get(codice='compila').pk}/riporta/")
        self.assertNotContains(self.client.get(richiesta.get_absolute_url()), "Documenti che mancano")
        self.passo(richiesta, "anna", "compila", **ACQUISTO)
        documento = Documento.objects.get()
        self.assertEqual((documento.codice, documento.attivita.codice), ("ordine", "compila"))
        self.assertContains(self.client.get(richiesta.get_absolute_url()), f"/documenti/{documento.pk}/pdf/")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.chiudi(richiesta)
        self.assertEqual(Documento.objects.count(), 1)  # non più dopo «Registra l'ordine»

    def test_l_amministratore_crea_un_documento_che_manca(self):
        richiesta = self.nuova()
        regola = {"campo": "copertura", "valori": ["presente"]}
        testo = {"type": "paragraph", "content": [{"type": "campo", "attrs": {"chiave": "campo:oggetto"}}]}
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.pubblica(self.documento(testo), self.documento(nome="si", titolo="Sì", dopo="verifica_copertura", solo_se=regola),
                      self.documento(nome="no", titolo="No", dopo="verifica_copertura", solo_se={**regola, "valori": ["assente"]}),
                      self.documento(nome="poi", dopo="decisione"))
        richiesta = Richiesta.objects.get(pk=richiesta.pk)
        self.assertEqual([d["nome"] for _, d in richiesta.documenti_mancanti], ["prova", "si"])
        self.entra("admin")
        indirizzo = f"/richieste/{richiesta.pk}/documento/"
        for nome in ("prova", "si"):
            self.assertContains(self.client.post(indirizzo, {"documento": nome}, follow=True), "Documento creato.")
        for nome in ("prova", "no", "poi", ""):
            self.assertContains(self.client.post(indirizzo, {"documento": nome}, follow=True), "non è più da creare")
        self.assertEqual(sorted(Documento.objects.values_list("codice", "attivita__codice")), [("prova", "compila"), ("si", "verifica_copertura")])
        with Documento.objects.get(codice="prova").word.open("rb") as file:
            self.assertEqual(Document(BytesIO(file.read())).paragraphs[0].text, "Sedie")

    def test_documenti_legati_ad_attivita_che_la_richiesta_non_ha(self):
        self.pubblica(self.documento(), self.documento(nome="altro", dopo="verifica_copertura"), self.documento(nome="tolto"))
        richiesta = self.nuova()
        self.assertEqual(Documento.objects.count(), 2)
        nuovo = {"type": "paragraph", "content": [{"type": "campo", "attrs": {"chiave": "campo:aggiunto"}}]}
        moduli = self.moduli(self.documento(dopo="nuova_attivita"), self.documento(nuovo, nome="extra", dopo="verifica_copertura"))
        # Nella nuova versione «Verifica la copertura» si chiama in un altro modo: per questa richiesta vale ancora il documento di partenza.
        Processo.objects.filter(pk=self.processo.pk).update(moduli=moduli, bpmn=BPMN.replace("verifica_copertura", "verifica_nuova"))
        richiesta = Richiesta.objects.get(pk=richiesta.pk)
        self.assertEqual({(d["nome"], d["dopo"]) for d in richiesta.documenti_previsti},
                         {("prova", "compila"), ("extra", "verifica_copertura"), ("altro", "verifica_copertura")})
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")  # il campo che non esisteva resta vuoto
        self.assertEqual(sorted(Documento.objects.values_list("codice", flat=True)), ["altro", "extra", "prova", "tolto"])

    def test_se_il_pdf_non_riesce_non_si_salva_niente(self):
        self.pubblica(self.documento())
        self.entra("anna")
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        attivita = Attivita.objects.latest("pk")
        with mock.patch("processi.motore.crea_pdf", side_effect=RuntimeError), self.assertLogs("processi", "ERROR"):
            risposta = self.client.post(f"/attivita/{attivita.pk}/", ACQUISTO)
        self.assertContains(risposta, "Niente è stato salvato")
        with mock.patch("processi.motore.crea_docx", side_effect=RuntimeError), self.assertLogs("processi", "ERROR"):
            self.assertContains(self.client.post(f"/attivita/{attivita.pk}/", ACQUISTO), "Niente è stato salvato")
        attivita.refresh_from_db()
        self.assertIsNone(attivita.completata_il)
        self.assertFalse(Documento.objects.exists())

    def test_testi_lunghi_e_tabelle(self):
        def cella(testo, **attributi):
            return {"type": "tableCell", "attrs": attributi, "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": testo}]}]}
        lungo = "parola " * 1500
        tabella = {"type": "table", "content": [
            {"type": "tableRow", "content": [cella("a", rowspan=2), cella("b", colspan=2)]},
            {"type": "tableRow", "content": [cella(lungo, colwidth=[60]), cella("x" * 5000)]},
            {"type": "tableRow", "content": [cella(lungo), cella("c"), cella("d")]}]}
        voce = {"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": lungo}]}]}
        elenco = {"type": "orderedList", "attrs": {"start": 3}, "content": [voce, voce]}
        for orientamento in ("verticale", "orizzontale"):
            for margine in (10, 40):
                documento = self.documento(tabella, elenco, orientamento=orientamento, margine=margine, corpo=16)
                esamina(BPMN, self.moduli(documento))
                self.assertTrue(crea_pdf(documento, {}).startswith(b"%PDF"))
                self.assertEqual(Document(BytesIO(crea_docx(documento, {}))).tables[0].cell(1, 2).text, "x" * 5000)
        Document(BytesIO(crea_docx(self.documento(), {})))
        self.assertTrue(crea_pdf(self.documento(), {}).startswith(b"%PDF"))

    def test_documenti_non_validi(self):
        campo = {"type": "paragraph", "content": [{"type": "campo", "attrs": {"chiave": "campo:sparito"}}]}
        errati = [
            (self.documento(campo), "non esiste più"),
            (self.documento({"type": "script"}), "non ammesso"),
            (self.documento({"type": "text", "text": "x", "marks": [{"type": "link"}]}), "non ammesso"),
            (self.documento({"type": "immagine", "attrs": {"id": "../x", "larghezza": 10}}), "non ammesso"),
            (self.documento(dopo="sparita"), "dopo quale attività"),
            (self.documento(solo_se={"campo": "copertura", "valori": ["presente"]}), "per quali scelte"),
            (self.documento(titolo=" "), "titolo"), (self.documento(margine=500), "impostazioni di pagina"),
        ]
        for documento, testo in errati:
            with self.assertRaisesRegex(DefinizioneNonValida, testo) as errore:
                esamina(BPMN, self.moduli(documento))
            self.assertEqual(errore.exception.elemento, "documento:prova")

    def test_anteprima_e_immagini(self):
        def carica(formato, nome="logo.png"):
            contenuto = BytesIO()
            Image.new("RGB", (40, 20), "red").save(contenuto, formato)
            return self.client.post("/progettazione/immagini/", {"file": SimpleUploadedFile(nome, contenuto.getvalue())})
        self.entra("anna")
        self.assertEqual(carica("PNG").status_code, 403)
        self.entra("admin")
        self.assertEqual(carica("GIF").status_code, 422)
        pk = carica("PNG").json()["id"]
        self.assertEqual(self.client.get(f"/progettazione/immagini/{pk}/")["Content-Type"], "image/png")

        def anteprima(documento, **altro):
            return self.client.post("/progettazione/documento/", {"documento": documento, "etichette": {}, **altro},
                                    content_type="application/json")
        figura = {"type": "immagine", "attrs": {"id": pk, "larghezza": 100, "textAlign": "center"}}
        self.assertEqual(anteprima(self.documento(figura))["Content-Type"], "application/pdf")
        word = anteprima(self.documento(figura), formato="word")
        self.assertEqual(len(Document(BytesIO(word.content)).inline_shapes), 1)
        figura["attrs"]["id"] = pk + 1
        self.assertContains(anteprima(self.documento(figura)), "caricala di nuovo", status_code=422)
        self.assertEqual(ImmagineDocumento.objects.count(), 1)
        self.assertEqual(anteprima(None).status_code, 422)


PARALLELO = """<?xml version="1.0" encoding="UTF-8"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL" id="d" targetNamespace="http://bpmn.io/schema/bpmn">
<bpmn:process id="parallelo" isExecutable="true"><bpmn:laneSet id="ls">
<bpmn:lane id="l1" name="Richiedente">%s</bpmn:lane></bpmn:laneSet>
<bpmn:startEvent id="inizio" /><bpmn:userTask id="apri" name="Apri" /><bpmn:parallelGateway id="divide" />
<bpmn:userTask id="a1" name="A1" /><bpmn:userTask id="b1" name="B1" /><bpmn:userTask id="b2" name="B2" />
<bpmn:parallelGateway id="unisce" /><bpmn:userTask id="dopo" name="Dopo" /><bpmn:endEvent id="fine" name="Finita" />
%s</bpmn:process></bpmn:definitions>""" % (
    "".join(f"<bpmn:flowNodeRef>{n}</bpmn:flowNodeRef>" for n in "inizio apri divide a1 b1 b2 unisce dopo fine".split()),
    "".join(f'<bpmn:sequenceFlow id="f{i}" sourceRef="{da}" targetRef="{a}" />' for i, (da, a) in enumerate([
        ("inizio", "apri"), ("apri", "divide"), ("divide", "a1"), ("divide", "b1"), ("b1", "b2"), ("a1", "unisce"), ("b2", "unisce"),
        ("unisce", "dopo"), ("dopo", "fine")])))


class InterventiTest(ProcessoTestBase):
    """L'amministratore riporta indietro una richiesta o ne corregge i dati."""

    def fatta(self, richiesta, codice):
        return richiesta.attivita.filter(codice=codice, superata_da=None).exclude(completata_il=None).latest("pk")

    def intervieni(self, richiesta, codice, cosa, atteso=302, **dati):
        self.entra("admin")
        risposta = self.client.post(f"/attivita/{self.fatta(richiesta, codice).pk}/{cosa}/", dati)
        self.assertEqual(risposta.status_code, atteso)
        richiesta.refresh_from_db()
        return risposta

    def approvata(self, **dati):
        richiesta = self.nuova(**dati)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        return richiesta

    def test_solo_l_amministratore(self):
        richiesta = self.approvata()
        prima = self.fatta(richiesta, "compila")
        for nome in ("anna", "bruno", "carla"):
            self.entra(nome)
            self.assertNotContains(self.client.get(richiesta.get_absolute_url()), "Riporta qui")
            for cosa in ("riporta", "correggi"):
                self.assertEqual(self.client.get(f"/attivita/{prima.pk}/{cosa}/").status_code, 403)
                self.assertEqual(self.client.post(f"/attivita/{prima.pk}/{cosa}/", ACQUISTO).status_code, 403)
        self.entra("admin")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "Riporta qui</a>", 3)
        self.assertFalse(Intervento.objects.exists())

    def test_ritorno_e_nuovo_percorso(self):
        richiesta = self.approvata()
        aperta = self.aperta(richiesta)
        self.entra("admin")
        pagina = self.client.get(f"/attivita/{self.fatta(richiesta, 'verifica_copertura').pk}/riporta/")
        self.assertContains(pagina, "Decide")
        self.assertContains(pagina, aperta.nome)
        self.assertFalse(Intervento.objects.exists())
        self.intervieni(richiesta, "verifica_copertura", "riporta", motivo="Capitolo sbagliato")
        nuova = self.aperta(richiesta)
        self.assertEqual((nuova.codice, nuova.assegnata_a, nuova.ruolo.name), ("verifica_copertura", None, "Ragioneria"))
        self.assertEqual(richiesta.attivita.count(), 5)  # niente è stato cancellato
        self.assertNotIn("esito", richiesta.dati)
        self.assertNotIn("copertura", richiesta.dati)
        self.assertEqual(richiesta.dati["oggetto"], "Sedie")
        self.entra("elena")
        self.assertRedirects(self.client.get(f"/attivita/{aperta.pk}/"), richiesta.get_absolute_url(), fetch_redirect_response=False)
        self.entra("bruno")
        self.client.post(f"/attivita/{nuova.pk}/prendi/")
        pagina = self.client.get(f"/attivita/{nuova.pk}/")
        self.assertContains(pagina, "Capitolo sbagliato")
        self.assertRegex(pagina.content.decode(), r'value="presente"[^>]*checked')
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        # Chi aveva deciso può decidere di nuovo, e il giro si chiude.
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.chiudi(richiesta)
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "Non vale più", 2)

    def test_ritorno_al_primo_passo_da_conclusa_o_annullata(self):
        richiesta = self.approvata()
        self.chiudi(richiesta)
        quanti = Documento.objects.count()
        self.intervieni(richiesta, "compila", "riporta")
        self.assertEqual((richiesta.stato, richiesta.esito, self.aperta(richiesta).assegnata_a.username), ("in_corso", "", "anna"))
        self.assertEqual(Documento.objects.count(), quanti)
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "che ora va rifatto")
        self.passo(richiesta, "anna", "compila", **{**ACQUISTO, "oggetto": "Tavoli"})
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.chiudi(richiesta)
        self.assertEqual(Documento.objects.count(), quanti + 1)
        Richiesta.objects.filter(pk=richiesta.pk).update(stato="annullata")
        self.intervieni(richiesta, "decisione", "riporta")
        self.assertEqual(self.aperta(richiesta).codice, "decisione")

    def test_ritorno_ripetuto_e_giri(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="assente", nota_copertura="Manca")
        self.passo(richiesta, "anna", "compila", **ACQUISTO)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        prima = richiesta.attivita.filter(codice="compila").earliest("pk")
        for _ in range(2):
            self.entra("admin")
            self.client.post(f"/attivita/{prima.pk}/riporta/")
            self.assertEqual(self.aperta(richiesta).codice, "compila")
            self.passo(richiesta, "anna", "compila", **ACQUISTO)
            prima = self.fatta(richiesta, "compila")
        superata = richiesta.attivita.exclude(superata_da=None).first()
        risposta = self.client.post(f"/attivita/{superata.pk}/riporta/")
        self.assertEqual(risposta.status_code, 403)  # è entrata anna
        self.entra("admin")
        self.assertContains(self.client.post(f"/attivita/{superata.pk}/riporta/", follow=True), "Si può tornare solo")
        self.assertEqual(richiesta.attivita.count(), 9)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")

    def test_rami_paralleli(self):
        processo = Processo(nome="Parallelo", bpmn=PARALLELO, moduli={"attivita": {
            c: {"campi": [{"nome": f"c_{c}", "etichetta": c, "tipo": "testo"}]} for c in ("apri", "a1", "b1", "b2", "dopo")}})
        processo.save()
        admin_, anna = (User.objects.get(username=n) for n in ("admin", "anna"))

        def svolgi(codice, valore="x"):
            attivita = Attivita.objects.aperte().get(richiesta=richiesta, codice=codice)
            motore.prendi_in_carico(attivita, anna)
            motore.completa(attivita, anna, {f"c_{codice}": valore})

        def aperte():
            return sorted(Attivita.objects.aperte().filter(richiesta=richiesta).values_list("codice", flat=True))
        for ordine in (["a1", "b1", "b2"], ["b1", "b2", "a1"], ["b1", "a1", "b2"]):
            for indietro, restano, da_fare in (("a1", ["a1"], ["a1"]), ("b1", ["b1"], ["b1", "b2"]), ("b2", ["b2"], ["b2"])):
                for conclusa in (False, True):
                    with self.subTest(ordine=ordine, indietro=indietro, conclusa=conclusa):
                        richiesta = motore.avvia(processo, anna)
                        for codice in ["apri", *ordine] + ["dopo"] * conclusa:
                            svolgi(codice)
                        motore.riporta(self.fatta(richiesta, indietro), admin_)
                        self.assertEqual(aperte(), restano)
                        for codice in da_fare:
                            svolgi(codice, "nuovo")
                        self.assertEqual(aperte(), ["dopo"])
                        svolgi("dopo")
                        richiesta.refresh_from_db()
                        self.assertEqual((richiesta.stato, richiesta.esito), ("conclusa", "Finita"))
                        attesi = {"c_apri": "x", "c_a1": "x", "c_b1": "x", "c_b2": "x", "c_dopo": "x", **{f"c_{c}": "nuovo" for c in da_fare}}
                        self.assertEqual(richiesta.dati, attesi)
                        flusso = motore.serializzatore.deserialize_json(richiesta.flusso)
                        self.assertEqual({k: v for k, v in flusso.data.items() if k in attesi}, attesi)
        # Con un ramo ancora aperto l'altro non si tocca, e si torna anche prima della divisione.
        richiesta = motore.avvia(processo, anna)
        svolgi("apri")
        svolgi("a1")
        motore.riporta(self.fatta(richiesta, "a1"), admin_)
        self.assertEqual(aperte(), ["a1", "b1"])
        svolgi("b1")
        motore.riporta(self.fatta(richiesta, "apri"), admin_)
        self.assertEqual(aperte(), ["apri"])
        svolgi("apri")
        self.assertEqual(aperte(), ["a1", "b1"])

    def test_correzione(self):
        richiesta = self.approvata()
        aperta = self.aperta(richiesta)
        self.entra("admin")
        pagina = self.client.get(f"/attivita/{self.fatta(richiesta, 'compila').pk}/correggi/")
        self.assertContains(pagina, 'value="1.200,00"')
        self.intervieni(richiesta, "compila", "correggi", **{**ACQUISTO, "oggetto": "Sedie blu", "importo_cent": "1.300,00"}, motivo="Refuso")
        intervento = Intervento.objects.get()
        self.assertEqual(sorted((m["campo"], m["prima"], m["dopo"]) for m in intervento.modifiche),
                         [("importo_cent", 120000, 130000), ("oggetto", "Sedie", "Sedie blu")])
        self.assertEqual((richiesta.titolo, richiesta.dati["importo_cent"], intervento.avviso), ("Sedie blu", 130000, ""))
        self.assertEqual(self.aperta(richiesta), aperta)
        self.entra("anna")
        pagina = self.client.get(richiesta.get_absolute_url())
        for testo in ("Refuso", "1.200,00 €", "1.300,00 €", "Prima: Sedie"):
            self.assertContains(pagina, testo)
        self.intervieni(richiesta, "compila", "correggi", **{**ACQUISTO, "oggetto": "Sedie blu", "importo_cent": "1.300,00"})
        self.assertEqual(Intervento.objects.count(), 1)  # niente di cambiato
        self.intervieni(richiesta, "compila", "correggi", atteso=200, **{**ACQUISTO, "oggetto": ""})
        self.assertEqual(richiesta.dati["oggetto"], "Sedie blu")
        self.chiudi(richiesta)

    def test_una_correzione_vale_ai_bivi_seguenti_e_avvisa_su_quelli_passati(self):
        richiesta = self.nuova()
        self.intervieni(richiesta, "compila", "correggi", **{**ACQUISTO, "importo_cent": "9.000,00"})
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.passo(richiesta, "dario", "seconda_firma", esito_seconda="approva")
        risposta = self.intervieni(richiesta, "compila", "correggi", **ACQUISTO)
        self.assertIn("un'altra strada", Intervento.objects.latest("pk").avviso)
        self.assertContains(self.client.get(risposta["Location"]), "un&#x27;altra strada")
        self.intervieni(richiesta, "decisione", "correggi", esito="approva", nota_decisione="Va bene")
        self.assertEqual(Intervento.objects.latest("pk").avviso, "")
        self.assertEqual(self.aperta(richiesta).codice, "conferma_importo")

    def test_correzione_da_conclusa_e_documenti(self):
        richiesta = self.approvata()
        self.chiudi(richiesta)
        primo = Documento.objects.get()
        self.intervieni(richiesta, "compila", "correggi", **{**ACQUISTO, "motivazione": "Vecchie"})
        self.assertEqual(Documento.objects.count(), 1)
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "prima dell&#x27;ultima correzione")
        self.intervieni(richiesta, "registra_ordine", "correggi", **{**ORDINE, "numero_ordine": "8/2027"}, documenti="on")
        self.assertEqual((richiesta.stato, Documento.objects.count()), ("conclusa", 2))
        ultimo = Documento.objects.latest("pk")
        self.assertEqual(ultimo.attivita, primo.attivita)
        with ultimo.word.open("rb") as file:
            word = Document(BytesIO(file.read()))
        testo = "\n".join([p.text for p in word.paragraphs] + [c.text for t in word.tables for r in t.rows for c in r.cells])
        self.assertIn("8/2027", testo)
        self.assertIn("Vecchie", testo)
        self.assertEqual([d.nota if not u else getattr(d, "nota", "") for d, u in Richiesta.objects.get(pk=richiesta.pk).documenti],
                         ["", "Sostituito da una versione più recente"])

    def test_un_dato_scritto_due_volte_si_corregge_nell_ultimo_passo(self):
        moduli = copy.deepcopy(MODULI)
        moduli["attivita"]["conferma_importo"]["modificabili"] = ["quantita"]
        self.processo.moduli = moduli
        self.processo.save()
        richiesta = self.approvata()
        self.passo(richiesta, "elena", "conferma_importo", **OFFERTA, quantita="6")
        self.intervieni(richiesta, "compila", "correggi", **{**ACQUISTO, "quantita": "99"})
        self.assertEqual((richiesta.dati["quantita"], Intervento.objects.count()), (6, 0))
        self.assertContains(self.client.get(f"/attivita/{self.fatta(richiesta, 'compila').pk}/correggi/"), "in un passaggio successivo")
        self.intervieni(richiesta, "conferma_importo", "correggi", **OFFERTA, quantita="7")
        self.assertEqual(richiesta.dati["quantita"], 7)

    def test_calcolati_e_allegati(self):
        moduli = copy.deepcopy(MODULI)
        moduli["attivita"]["compila"]["campi"].append({"nome": "prova", "etichetta": "Prova", "tipo": "allegato", "obbligatorio": True})
        moduli["attivita"]["verifica_copertura"]["campi"].append(
            {"nome": "doppio", "etichetta": "Doppio", "tipo": "numero", "formula": "quantita * 2"})
        self.processo.moduli = moduli
        self.processo.save()
        richiesta = self.nuova(prova=SimpleUploadedFile("uno.pdf", b"%PDF"))
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        richiesta.refresh_from_db()
        self.assertEqual(richiesta.dati["doppio"], 8)
        self.intervieni(richiesta, "compila", "correggi", **{**ACQUISTO, "quantita": "5"}, prova=SimpleUploadedFile("due.pdf", b"%PDF"))
        self.assertEqual((richiesta.dati["doppio"], self.fatta(richiesta, "verifica_copertura").dati["doppio"]), (10, 10))
        self.assertEqual(sorted(Allegato.objects.values_list("nome", flat=True)), ["due.pdf", "uno.pdf"])
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "Aggiunto il file due.pdf")
        self.intervieni(richiesta, "compila", "riporta")
        self.passo(richiesta, "anna", "compila", **ACQUISTO)  # il file già allegato non va scelto di nuovo

    def test_allegati_a_piacimento(self):
        richiesta = self.nuova(allegato=SimpleUploadedFile("uno.pdf", b"%PDF"))
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        uno, compila = Allegato.objects.get(), self.fatta(richiesta, "compila")
        self.entra("anna")
        self.assertEqual(self.client.post(f"/attivita/{compila.pk}/allegati/", {"togli": uno.pk}).status_code, 403)
        self.assertNotContains(self.client.get(richiesta.get_absolute_url()), f"/attivita/{compila.pk}/allegati/")
        self.entra("admin")
        pagina = self.client.get(f"/attivita/{compila.pk}/allegati/")
        self.assertContains(pagina, "uno.pdf")
        self.assertContains(pagina, '<option value="allegato" selected>')
        self.intervieni(richiesta, "compila", "allegati", togli=uno.pk, campo="allegato", motivo="Sbagliato", file=[
            SimpleUploadedFile("due.pdf", b"%PDF"), SimpleUploadedFile("tre.pdf", b"%PDF")])
        self.assertEqual([(m["azione"], m["file"]) for m in Intervento.objects.get().modifiche],
                         [("Tolto", "uno.pdf"), ("Aggiunto", "due.pdf"), ("Aggiunto", "tre.pdf")])
        due = Allegato.objects.get(nome="due.pdf")
        for nome, esito in (("anna", 404), ("admin", 200)):
            self.entra(nome)
            pagina = self.client.get(richiesta.get_absolute_url())
            self.assertContains(pagina, "Tolto il file uno.pdf")
            self.assertNotContains(pagina, f'href="/allegati/{uno.pk}/"')
            self.assertContains(pagina, f'href="/allegati/{due.pk}/"')
            risposta = self.client.get(f"/allegati/{uno.pk}/")
            self.assertEqual(risposta.status_code, esito)
            if esito == 200:
                self.assertEqual(b"".join(risposta), b"%PDF")  # il file c'è ancora
        # Dove il modulo non prevede allegati, su un file di un altro passo, e su una richiesta conclusa.
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.chiudi(richiesta)
        self.intervieni(richiesta, "decisione", "allegati", togli=due.pk, file=SimpleUploadedFile("parere.pdf", b"%PDF"))
        due.refresh_from_db()
        self.assertIsNone(due.tolto_da)
        self.assertEqual((Allegato.objects.get(nome="parere.pdf").campo, richiesta.stato), ("", "conclusa"))
        self.intervieni(richiesta, "compila", "allegati", rimetti=uno.pk)
        uno.refresh_from_db()
        self.assertIsNone(uno.tolto_da)
        quanti = Intervento.objects.count()
        self.intervieni(richiesta, "compila", "allegati", rimetti=uno.pk, togli="x")
        self.intervieni(richiesta, "compila", "allegati", atteso=200, file=SimpleUploadedFile("virus.exe", b"MZ"))
        self.assertEqual((Intervento.objects.count(), Allegato.objects.count()), (quanti, 4))

    def test_modulo_a_tutto_schermo(self):
        richiesta = self.nuova()
        self.entra("bruno")
        attivita = self.aperta(richiesta)
        self.client.post(f"/attivita/{attivita.pk}/prendi/")
        indirizzo = f"/attivita/{attivita.pk}/"
        self.assertNotContains(self.client.get(indirizzo), 'class="largo"')
        moduli = copy.deepcopy(MODULI)
        moduli["attivita"]["verifica_copertura"]["larghezza"] = "piena"
        self.processo.moduli = moduli
        self.processo.save()
        pagina = self.client.get(indirizzo)  # la richiesta era già avviata
        for testo in ('class="largo"', "colonne una", "Dati della richiesta", "Storico"):
            self.assertContains(pagina, testo)
        moduli["attivita"]["verifica_copertura"]["larghezza"] = "enorme"
        with self.assertRaisesRegex(DefinizioneNonValida, "larghezza"):
            esamina(BPMN, moduli)

    def test_nelle_tabelle(self):
        richiesta = self.approvata()
        self.intervieni(richiesta, "decisione", "riporta")
        indirizzo = f"/tabelle/?processo={self.processo.pk}&vista=attivita&stato="
        for stato, annullate in (("", 2), ("da_fare", 0)):
            righe = self.client.get(indirizzo + stato).context["righe"]
            self.assertEqual(sum(valore == "Annullata" for _, celle in righe for valore, _ in celle), annullate, stato)


class PercorsoTest(ProcessoTestBase):
    """Il disegno del processo con il punto in cui si trova la richiesta."""

    def disegno(self, richiesta, chi="admin", stato=200):
        self.entra(chi)
        risposta = self.client.get(f"/richieste/{richiesta.pk}/disegno/")
        self.assertEqual(risposta.status_code, stato)
        return risposta.json() if stato == 200 else None

    def con_stato(self, dati, *stati):
        return {c for c, p in dati["passi"].items() if p["stato"] in stati}

    def test_punto_attuale_passi_fatti_e_frecce(self):
        richiesta = self.nuova()
        dati = self.disegno(richiesta, "anna")
        self.assertEqual(self.con_stato(dati, "attuale"), {"verifica_copertura"})
        self.assertIn("compila", self.con_stato(dati, "fatto"))
        self.assertNotIn("decisione", dati["passi"])
        self.assertIn("anna", dati["passi"]["compila"]["testo"][0])
        self.assertIn("in attesa di Ragioneria", dati["passi"]["verifica_copertura"]["testo"][0])
        self.assertIn("Adesso è a: ", dati["descrizione"])
        self.assertEqual(dati["bpmn"], richiesta.processo.bpmn)
        prima = set(dati["frecce"])
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        dopo = set(self.disegno(richiesta)["frecce"])
        self.assertTrue(prima < dopo)
        flussi = {f.get("id") for f in etree.fromstring(dati["bpmn"].encode()).iter("{*}sequenceFlow")}
        self.assertTrue(dopo < flussi)

    def test_giro_ripetuto(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="assente", nota_copertura="Manca")
        dati = self.disegno(richiesta)
        self.assertEqual(self.con_stato(dati, "attuale"), {"compila"})
        self.assertEqual(dati["passi"]["compila"]["volte"], 1)
        self.passo(richiesta, "anna", "compila", **ACQUISTO)
        dati = self.disegno(richiesta)
        self.assertEqual((dati["passi"]["compila"]["stato"], dati["passi"]["compila"]["volte"]), ("fatto", 2))

    def test_conclusa_annullata_e_riportata_indietro(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.chiudi(richiesta)
        dati = self.disegno(richiesta)
        self.assertFalse(self.con_stato(dati, "attuale", "fermo"))
        self.assertEqual(len(self.con_stato(dati, "arrivo")), 1)
        self.assertIn("conclusa", dati["descrizione"])
        self.entra("admin")
        fatta = richiesta.attivita.get(codice="verifica_copertura")
        self.client.post(f"/attivita/{fatta.pk}/riporta/")
        dati = self.disegno(richiesta)
        self.assertEqual(self.con_stato(dati, "attuale"), {"verifica_copertura"})
        self.assertNotIn("decisione", dati["passi"])  # va rifatta
        self.assertFalse(self.con_stato(dati, "arrivo"))
        Richiesta.objects.filter(pk=richiesta.pk).update(stato="annullata")
        dati = self.disegno(richiesta)
        self.assertEqual(self.con_stato(dati, "fermo"), {"verifica_copertura"})
        self.assertFalse(self.con_stato(dati, "attuale"))
        self.assertIn("Annullata mentre era a", dati["descrizione"])

    def test_rami_paralleli(self):
        processo = Processo(nome="Parallelo", bpmn=PARALLELO, moduli={"attivita": {
            c: {"campi": [{"nome": f"c_{c}", "etichetta": c, "tipo": "testo"}]} for c in ("apri", "a1", "b1", "b2", "dopo")}})
        processo.save()
        anna = User.objects.get(username="anna")
        for ordine in (["a1", "b1", "b2"], ["b1", "b2", "a1"]):
            richiesta = motore.avvia(processo, anna)
            for numero, codice in enumerate(["apri", *ordine, "dopo"]):
                attivita = Attivita.objects.aperte().get(richiesta=richiesta, codice=codice)
                motore.prendi_in_carico(attivita, anna)
                motore.completa(attivita, anna, {f"c_{codice}": "x"})
                dati = self.disegno(richiesta)
                if numero == 0:
                    self.assertEqual(self.con_stato(dati, "attuale"), {"a1", "b1"})
                    self.assertEqual(set(dati["frecce"]), {"f0", "f1", "f2", "f3"})
                if ordine[0] == "a1" and numero == 1:
                    self.assertEqual(self.con_stato(dati, "attuale"), {"b1"})
                    self.assertNotIn("unisce", self.con_stato(dati, "fatto"))
            self.assertEqual(set(dati["frecce"]), {f"f{i}" for i in range(9)})
            self.assertEqual(self.con_stato(dati, "arrivo"), {"fine"})

    def test_vale_il_disegno_dell_avvio(self):
        richiesta = self.nuova()
        processo = Processo.objects.get(pk=richiesta.processo_id)
        vecchio = processo.bpmn
        processo.bpmn = vecchio.replace('id="verifica_copertura" name="', 'id="verifica_copertura" name="Nuova ', 1)
        self.assertNotEqual(processo.bpmn, vecchio)
        processo.save()
        self.assertEqual(self.disegno(richiesta)["bpmn"], vecchio)
        nuova = self.nuova()
        self.assertEqual(self.disegno(nuova)["bpmn"], processo.bpmn)
        # Le richieste nate prima della 1.9.0 non ricordano la versione: si riconosce dai passi e dai moduli.
        Richiesta.objects.update(versione=None)
        self.assertEqual(self.disegno(richiesta)["bpmn"], vecchio)
        self.assertEqual(self.disegno(nuova)["bpmn"], processo.bpmn)
        # Se cambia solo la posizione delle figure vale la versione che c'era all'avvio.
        spostato = processo.bpmn.replace('<dc:Bounds x="', '<dc:Bounds x="1', 1)
        self.assertNotEqual(spostato, processo.bpmn)
        atteso, processo.bpmn = processo.bpmn, spostato
        processo.save()
        self.assertEqual(self.disegno(nuova)["bpmn"], atteso)
        # Senza una versione uguale non si mostra un disegno sbagliato.
        Richiesta.objects.filter(pk=nuova.pk).update(moduli={})
        self.assertIn("non è fra quelli conservati", self.disegno(nuova)["errore"])

    def test_chi_lo_vede(self):
        richiesta = self.nuova()
        self.disegno(richiesta, "elena", 404)
        self.client.logout()
        self.assertEqual(self.client.get(f"/richieste/{richiesta.pk}/disegno/").status_code, 302)
        self.entra("bruno")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), f'data-percorso="/richieste/{richiesta.pk}/disegno/"')
        aperta = self.aperta(richiesta)
        self.client.post(f"/attivita/{aperta.pk}/prendi/")
        self.assertContains(self.client.get(f"/attivita/{aperta.pk}/"), f'data-percorso="/richieste/{richiesta.pk}/disegno/"')

    def test_ogni_procedura_fornita_ha_il_disegno_completo(self):
        for file in DEFINIZIONI.glob("*.bpmn"):
            radice = etree.parse(file)
            disegnati = {e.get("bpmnElement") for e in radice.iter("{*}BPMNShape", "{*}BPMNEdge")}
            passi = {e.get("id") for e in radice.iter("{*}userTask", "{*}startEvent", "{*}endEvent", "{*}sequenceFlow", "{*}exclusiveGateway")}
            self.assertLessEqual(passi, disegnati, file.name)


class EmailTest(ProcessoTestBase):
    def testo(self, *contenuto):
        return {"type": "doc", "content": [{"type": "paragraph", "content": list(contenuto)}]}

    def avviso(self, **altro):
        dato = lambda chiave: {"type": "campo", "attrs": {"chiave": chiave}}
        return {"nome": "avviso", "titolo": "Avviso", "quando": "attivata", "attivita": "*", "a": ["incaricato"],
                "oggetto": self.testo({"type": "text", "text": "Da fare: "}, dato("questa:attivita")),
                "contenuto": self.testo({"type": "text", "text": "Gentile "}, dato("destinatario:nome"), {"type": "text", "text": ", "},
                                        dato("campo:oggetto"), {"type": "text", "text": " "}, dato("richiesta:collegamento")), **altro}

    def con_email(self, *email, documenti=()):
        moduli = copy.deepcopy(MODULI) | {"email": list(email), "documenti": list(documenti)}
        self.processo.moduli = moduli
        self.processo.save()

    def setUp(self):
        super().setUp()
        for persona in User.objects.all():
            persona.email = f"{persona.username}@ente.it"
            persona.save()
        self.account = AccountPosta.objects.create(
            nome="Ufficio", indirizzo="ufficio@ente.it", nome_mittente="Ufficio acquisti", smtp_server="posta.interna", predefinito=True)

    def test_chi_riceve_un_attivita_riassegnata_viene_avvisato(self):
        self.con_email(self.avviso())
        attivita = self.aperta(self.nuova())
        prima = Email.objects.count()
        self.entra("admin")
        dario = User.objects.get(username="dario")
        for _ in range(2):  # la seconda volta non cambia niente e non parte niente
            self.client.post(f"/attivita/{attivita.pk}/riassegna/", {"assegnata_a": dario.pk})
            self.assertEqual(Email.objects.count(), prima + 1)
        self.assertEqual(Email.objects.latest("pk").destinatario, "dario@ente.it")

    def spedite(self):
        """Fa partire le email pronte e le restituisce secondo il destinatario."""
        mail.outbox.clear()
        posta.invia_in_attesa()
        return {m.to[0]: m for m in mail.outbox}

    def test_avviso_a_chi_deve_svolgere_l_attivita(self):
        self.con_email(self.avviso())
        richiesta = self.nuova(oggetto="Sedie & tavoli")
        spedite = self.spedite()
        self.assertEqual(set(spedite), {"bruno@ente.it"})  # non chi ha appena avviato la richiesta
        messaggio = spedite["bruno@ente.it"]
        self.assertEqual(messaggio.subject, "Da fare: Verifica la copertura")
        self.assertEqual(messaggio.from_email, "Ufficio acquisti <ufficio@ente.it>")
        self.assertIn("Gentile bruno, Sedie & tavoli http", messaggio.body)
        self.assertIn(richiesta.get_absolute_url(), messaggio.body)
        self.assertIn("Sedie &amp; tavoli", messaggio.alternatives[0][0])
        self.assertEqual(self.spedite(), {})  # una volta sola
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertEqual(set(self.spedite()), {"carla@ente.it", "franco@ente.it"})

    def test_destinatari_mittente_e_casi(self):
        altro = AccountPosta.objects.create(nome="Protocollo", indirizzo="protocollo@ente.it", smtp_server="altro.interno")
        self.con_email(
            self.avviso(nome="no", quando="completata", attivita="decisione", solo_se={"campo": "esito", "valori": ["rifiuta"]},
                        a=["richiedente", "svolta:verifica_copertura", "ruolo:Ufficio acquisti", "capo@ente.it", "ANNA@ente.it"],
                        da=altro.pk, rispondi_a="svolta"),
            self.avviso(nome="si", quando="completata", attivita="decisione", solo_se={"campo": "esito", "valori": ["approva"]}, a=["capo@ente.it"]),
            self.avviso(nome="fine", quando="conclusa", attivita="*", a=["richiedente"]))
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertEqual(self.spedite(), {})
        self.passo(richiesta, "carla", "decisione", esito="rifiuta", nota_decisione="No")
        self.assertEqual(Email.objects.filter(destinatario="anna@ente.it").count(), 2)
        spedite = self.spedite()
        self.assertEqual(set(spedite), {"anna@ente.it", "bruno@ente.it", "elena@ente.it", "capo@ente.it"})
        self.assertEqual((spedite["capo@ente.it"].from_email, spedite["capo@ente.it"].reply_to), ("protocollo@ente.it", ["carla@ente.it"]))

    def test_annullamento(self):
        self.con_email(self.avviso(quando="annullata", a=["ufficio2@ente.it"]))
        self.entra("anna")
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        richiesta = Richiesta.objects.latest("pk")
        motore.annulla(richiesta, richiesta.richiedente)
        self.assertEqual(set(self.spedite()), {"ufficio2@ente.it"})

    def test_documenti_allegati(self):
        documento = {"nome": "modulo", "titolo": "Modulo", "dopo": "compila", "contenuto": self.testo({"type": "text", "text": "Ciao"})}
        self.con_email(self.avviso(quando="completata", attivita="compila", a=["capo@ente.it"], allega=["modulo"]), documenti=[documento])
        richiesta = self.nuova()
        nome, contenuto, tipo = self.spedite()["capo@ente.it"].attachments[0]
        self.assertEqual((nome, tipo, contenuto[:4]), (f"Modulo_{richiesta.pk}.pdf", "application/pdf", b"%PDF"))

    def test_problemi_nel_registro_senza_fermare_l_attivita(self):
        User.objects.filter(username="bruno").update(email="")
        self.con_email(self.avviso())
        richiesta = self.nuova()
        email = Email.objects.get()
        self.assertEqual(email.stato, "errore")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "non ha un indirizzo email")
        User.objects.filter(username="bruno").update(email="bruno@ente.it")
        self.assertEqual(posta.rimetti_in_attesa(Email.objects.all()), 1)
        self.assertEqual(set(self.spedite()), {"bruno@ente.it"})
        AccountPosta.objects.update(attivo=False)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertEqual(Email.objects.filter(errore__contains="Manca l'account").count(), 2)

    def test_nuovi_tentativi(self):
        self.con_email(self.avviso())
        self.nuova()
        with mock.patch.object(posta, "spedisci", side_effect=posta.ErrorePosta("spento")):
            for tentativo in range(1, len(posta.ATTESE) + 2):
                self.assertEqual(posta.invia_in_attesa(), 1)
                email = Email.objects.get()
                self.assertEqual((email.tentativi, email.errore), (tentativo, "spento"))
                self.assertEqual(posta.invia_in_attesa(), 0)  # aspetta il momento giusto
                Email.objects.update(prossimo_tentativo=email.creata)
        self.assertEqual(email.stato, "errore")

    def test_email_non_valide(self):
        for cambi, testo in (
            ({"a": []}, "almeno un destinatario"), ({"a": ["campo:inventato"]}, "non è valido"), ({"a": ["a@b.it\nBcc: c@d.it"]}, "non è valido"),
            ({"quando": "mai"}, "quando inviarla"), ({"attivita": "manca"}, "scegli l'attività"), ({"quando": "completata"}, "destinatario"),
            ({"allega": ["manca"]}, "allegare"), ({"contenuto": self.testo({"type": "campo", "attrs": {"chiave": "campo:manca"}})}, ""),
        ):
            with self.subTest(cambi), self.assertRaisesRegex(DefinizioneNonValida, testo) as preso:
                esamina(BPMN, copy.deepcopy(MODULI) | {"email": [self.avviso(**cambi)]})
            self.assertEqual(preso.exception.elemento, "email:avviso")

    def test_password_cifrata_e_mai_mostrata(self):
        self.entra("admin")
        indirizzo = f"/amministrazione/processi/accountposta/{self.account.pk}/change/"
        dati = {"nome": "Ufficio", "indirizzo": "ufficio@ente.it", "attivo": "on", "utente": "ufficio", "password": "segrèta", "smtp_server": "posta.interna",
                "smtp_porta": "2500", "smtp_sicurezza": "nessuna", "imap_porta": "993", "imap_sicurezza": "ssl", "prova_a": "io@ente.it"}
        self.assertRedirects(self.client.post(indirizzo, dati), "/amministrazione/processi/accountposta/")
        self.assertEqual(mail.outbox[0].to, ["io@ente.it"])
        self.account.refresh_from_db()
        self.assertNotIn("segr", self.account.password_cifrata)
        self.assertEqual(posta._password(self.account), "segrèta")
        self.assertNotContains(self.client.get(indirizzo), "segrèta")
        self.client.post(indirizzo, dati | {"password": "", "prova_a": ""})  # vuota: resta quella salvata
        self.account.refresh_from_db()
        self.assertEqual(posta._password(self.account), "segrèta")
        with override_settings(SECRET_KEY="un'altra"), self.assertRaisesRegex(posta.ErrorePosta, "scrivila di nuovo"):
            posta._password(self.account)

    def test_anteprima(self):
        self.entra("admin")
        risposta = self.client.post("/progettazione/email/", {"email": self.avviso(), "etichette": {"questa:attivita": "Attività"}, "tabelle": {}},
                                    content_type="application/json")
        self.assertEqual(risposta.json()["oggetto"], "Da fare: [Attività]")


class ProcedureTest(ProcessoTestBase):
    """Le altre procedure fornite con il programma, percorse dalle persone di prova."""

    @classmethod
    def setUpTestData(cls):
        Versione.objects.create(numero=VERSIONE)
        with mock.patch("sys.stdout"), override_settings(PROVA=True), mock.patch.object(esempi, "crea", return_value=0):
            call_command("prepara", senza_amministratore=True)
            call_command("dati_prova")

    def avvia(self, codice, nome):
        self.entra(nome)
        self.client.post(f"/richieste/nuova/{Processo.objects.get(codice=codice).pk}/")
        return Richiesta.objects.latest("pk")

    def esito(self, richiesta):
        richiesta.refresh_from_db()
        return richiesta.stato, richiesta.esito

    def test_elenco_nella_pagina_di_accesso(self):
        self.assertNotContains(self.client.get("/accesso/"), "ufficio_personale")  # solo nell'ambiente di prova
        self.assertEqual(len(dati_prova.elenco()), Group.objects.count() + 1 + len(esempi.DIPENDENTI))
        for utente in ("ufficio_personale", "seconda_firma", "admin"):
            self.assertTrue(self.client.login(username=utente, password=dati_prova.PASSWORD))

    def test_password_di_prova_aggiornata(self):
        nuova = User.objects.create_user("persona.vera", password="Sua-password-9")
        for nome in ("admin", "richiedente"):
            persona = User.objects.get(username=nome)
            persona.set_password("un'altra")
            persona.save()
        for prova, versione, riesce in ((False, "1.0.0", False), (True, "1.0.1", False), (True, None, False), (True, "1.0.0", True)):
            with mock.patch("sys.stdout"), override_settings(PROVA=prova), mock.patch.object(aggiornamento, "aggiorna", return_value=versione):
                call_command("prepara", senza_amministratore=True)
            self.assertEqual(self.client.login(username="richiedente", password=dati_prova.PASSWORD), riesce)
        nuova.refresh_from_db()
        self.assertTrue(nuova.check_password("Sua-password-9"))
        with self.assertRaises(CommandError):
            call_command("dati_prova")  # mai sui dati reali

    def test_ferie(self):
        richiesta = self.avvia("richiesta_ferie", "richiedente")
        ferie = {"tipo": "ferie", "dal": "2027-08-20", "al": "2027-08-02", "giorni": "10"}
        self.passo(richiesta, "richiedente", "compila", **ferie)
        self.passo(richiesta, "richiedente", "compila", **ferie | {"dal": "2027-08-02", "al": "2027-08-13"})  # date rovesciate
        self.passo(richiesta, "ufficio_personale", "verifica_saldo", saldo="sufficiente", giorni_residui="22")
        self.passo(richiesta, "responsabile", "decisione", esito="approva")
        self.assertTrue(Documento.objects.filter(titolo="Autorizzazione alle ferie").exists())
        self.passo(richiesta, "ufficio_personale", "registra", data_registrazione="2027-07-01")
        self.assertEqual(self.esito(richiesta), ("conclusa", "Approvata"))
        rifiutata = self.avvia("richiesta_ferie", "richiedente")
        self.passo(rifiutata, "richiedente", "compila", **ferie | {"al": "2027-08-21"})
        self.passo(rifiutata, "ufficio_personale", "verifica_saldo", saldo="sufficiente", giorni_residui="22")
        self.passo(rifiutata, "responsabile", "decisione", esito="rifiuta", nota_decisione="Periodo già coperto")
        self.assertEqual(self.esito(rifiutata), ("conclusa", "Rifiutata"))
        self.assertEqual(Documento.objects.count(), 1)

    def test_rimborso(self):
        richiesta = self.avvia("rimborso_spese", "richiedente")
        spese = {"oggetto": "Missione", "dal": "2027-03-01", "al": "2027-03-02", "dichiarazione": "on", "spese-riga": ["0", "1"]}
        for i, importo in enumerate(("45,50", "30,00")):
            spese |= {f"spese-{i}-data": "2027-03-01", f"spese-{i}-tipo": "vitto", f"spese-{i}-descrizione": "Pranzo", f"spese-{i}-importo": importo}
        spese["giustificativi"] = SimpleUploadedFile("scontrini.pdf", b"%PDF")
        self.passo(richiesta, "richiedente", "compila", **spese)
        self.passo(richiesta, "ragioneria", "controllo", controllo_esito="integrare", nota_controllo="Manca una ricevuta")
        del spese["giustificativi"]  # non si allega di nuovo
        self.passo(richiesta, "richiedente", "compila", **spese)
        self.passo(richiesta, "ragioneria", "controllo", controllo_esito="regolare")
        self.passo(richiesta, "responsabile", "decisione", esito="approva")
        self.passo(richiesta, "ragioneria", "liquida", importo_liquidato_cent="75,50", data_pagamento="2027-03-20", riferimento="118")
        self.assertEqual(self.esito(richiesta), ("conclusa", "Rimborsata"))
        self.assertEqual(richiesta.dati["spese_importo_totale"], 7550)
        self.assertTrue(Documento.objects.exists())

    def test_validazione(self):
        richiesta = self.avvia("validazione_documento", "redattore")
        def carica(versione):
            self.passo(richiesta, "redattore", "compila", oggetto="Procedura acquisti", tipo_documento="procedura", versione=versione,
                       documento=SimpleUploadedFile("procedura.docx", b"x"))
        carica("1.0")
        self.passo(richiesta, "revisore", "revisione", esito_revisione="correggere", osservazioni="Manca l'indice")
        carica("1.1")
        self.passo(richiesta, "revisore", "revisione", esito_revisione="conforme", completo="on")
        self.passo(richiesta, "validatore", "validazione", esito_validazione="valida")
        self.passo(richiesta, "protocollo", "protocolla", numero_protocollo="42/2027", data_protocollo="2027-02-01")
        self.assertEqual(self.esito(richiesta), ("conclusa", "Validato"))
        self.assertEqual(Allegato.objects.count(), 2)


class EsempiTest(ProcessoTestBase):
    """Le richieste inventate dell'ambiente di prova."""

    def prova(self):
        uscita = StringIO()
        with override_settings(PROVA=True):
            call_command("prepara", senza_amministratore=True, stdout=uscita)
            call_command("dati_prova", stdout=uscita)
        return uscita.getvalue()

    def test_una_sola_volta_accanto_a_quelle_esistenti(self):
        moduli = copy.deepcopy(MODULI)  # processo cambiato da chi prova, con un'email e un'altra soglia
        testo = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Ciao"}]}]}
        account = AccountPosta.objects.create(nome="Ufficio", indirizzo="ufficio@ente.it", smtp_server="x")
        moduli["email"] = [{"nome": "e", "titolo": "E", "quando": "conclusa", "a": ["richiedente"], "da": account.pk, "oggetto": testo, "contenuto": testo}]
        self.processo.moduli = moduli
        self.processo.save()
        self.processo.parametri.update(valore=1)
        mia = self.nuova()
        prima = Richiesta.objects.values().get(pk=mia.pk)
        self.assertIn("14 richieste di esempio", self.prova())
        self.assertNotIn("richieste di esempio", self.prova())
        self.assertEqual(Richiesta.objects.values().get(pk=mia.pk), prima)
        self.processo.refresh_from_db()
        self.assertEqual((self.processo.moduli, self.processo.parametri.get().valore), (moduli, 1))
        self.assertFalse(Email.objects.exists())
        nuove = Richiesta.objects.exclude(pk=mia.pk)
        self.assertEqual({p.codice: nuove.filter(processo=p).count() for p in Processo.objects.all()}, {
            "richiesta_ferie": 3, "rimborso_spese": 4, "richiesta_acquisto": 5, "validazione_documento": 2})
        aperte = Attivita.objects.aperte().filter(richiesta__in=nuove)
        self.assertEqual(len(set(aperte.values_list("richiesta"))), nuove.filter(stato="in_corso").count())
        self.assertGreater(len(set(aperte.values_list("nome"))), 6)
        for richiesta in nuove:
            tempi = [a.completata_il for a in richiesta.attivita.exclude(completata_il=None)]
            self.assertTrue(richiesta.creata <= tempi[0] and tempi == sorted(tempi) and richiesta.aggiornata <= timezone.now())
            self.entra("admin")
            self.assertEqual(self.client.get(richiesta.get_absolute_url()).status_code, 200)
        self.assertEqual(list(nuove.order_by("pk")), list(nuove.order_by("creata", "pk")))
        for lavorabile in aperte:  # si possono portare avanti
            self.assertTrue(motore.incaricati(lavorabile))

    def test_mai_nell_ambiente_effettivo(self):
        with self.assertRaises(RuntimeError):
            esempi.crea()
        Processo.objects.all().delete()
        call_command("prepara", senza_amministratore=True)
        self.assertFalse(Processo.objects.exists() or Richiesta.objects.exists())
        self.entra("admin")
        for pagina in ("/", "/richieste/", "/tabelle/", "/progettazione/"):
            self.assertEqual(self.client.get(pagina).status_code, 200)
        self.assertContains(self.client.get("/richieste/nuova/"), "importala in Progettazione")

    def test_senza_chi_svolge_una_funzione_il_programma_parte_lo_stesso(self):
        with mock.patch.object(esempi, "_preferita", side_effect=motore.OperazioneNonValida("Nessuno.")):
            self.assertIn("Non ho potuto", self.prova())
        self.assertFalse(Richiesta.objects.exists())

    def test_giorni_lavorativi(self):
        with mock.patch.object(timezone, "now", return_value=timezone.make_aware(timezone.datetime(2027, 1, 4, 9))):  # lunedì
            self.assertEqual([esempi.giorno(n).day for n in (0, 1, 5, 6)], [4, 1, 28, 25])
            self.assertEqual([esempi.giorno(-n).day for n in (1, 4, 5)], [5, 8, 11])


class ScambioTest(ProcessoTestBase):
    def importa(self, *file, come="aggiorna"):
        return self.client.post("/progettazione/importa/", {"file": [SimpleUploadedFile(n, c) for n, c in file], "come": come}, follow=True)

    def setUp(self):
        super().setUp()
        self.entra("admin")
        immagine = BytesIO()
        Image.new("RGB", (8, 8)).save(immagine, "PNG")
        self.figura = ImmagineDocumento.objects.create(file=SimpleUploadedFile("logo.png", immagine.getvalue()))
        self.account = AccountPosta.objects.create(nome="Ufficio", indirizzo="ufficio@ente.it", smtp_server="x")
        testo = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Ciao"}]}]}
        self.processo.moduli = copy.deepcopy(MODULI) | {
            "documenti": [{"nome": "d", "titolo": "D", "dopo": "compila", "contenuto": {"type": "doc", "content": [
                {"type": "immagine", "attrs": {"id": self.figura.pk, "larghezza": 30, "textAlign": None}}]}}],
            "email": [{"nome": "e", "titolo": "E", "quando": "conclusa", "a": ["richiedente"], "da": self.account.pk, "oggetto": testo, "contenuto": testo}]}
        self.processo.save()
        self.pacchetto = self.client.get(f"/progettazione/processo/{self.processo.pk}/esporta/").content

    def test_esporta_e_importa(self):
        AccountPosta.objects.all().delete()
        nuovo = AccountPosta.objects.create(nome="Altro", indirizzo="Ufficio@ente.it", smtp_server="y")
        risposta = self.importa(("acquisto.zip", self.pacchetto), come="copia")
        self.assertContains(risposta, "importato in una bozza")
        bozza = Bozza.objects.get()
        self.assertEqual((bozza.processo, bozza.nome), (None, "Richiesta di acquisto (copia)"))
        self.assertEqual(bozza.moduli["email"][0]["da"], nuovo.pk)
        figura = bozza.moduli["documenti"][0]["contenuto"]["content"][0]["attrs"]["id"]
        self.assertNotEqual(figura, self.figura.pk)
        risposta = self.client.post(f"/progettazione/{bozza.pk}/pubblica/", json.dumps({
            "nome": bozza.nome, "descrizione": "", "bpmn": bozza.bpmn, "moduli": bozza.moduli, "revisione": 1}), content_type="application/json")
        self.assertEqual(risposta.status_code, 200, risposta.content)
        self.assertEqual(Processo.objects.count(), 2)

    def test_nuova_versione(self):
        self.importa(("acquisto.zip", self.pacchetto))
        self.assertEqual(Bozza.objects.get().processo, self.processo)
        self.assertContains(self.importa(("acquisto.zip", self.pacchetto)), "ha già una bozza")
        esportata = self.client.get(f"/progettazione/{Bozza.objects.get().pk}/esporta/")
        self.assertEqual(zipfile.ZipFile(BytesIO(esportata.content)).read("processo.bpmn").decode(), Bozza.objects.get().bpmn)

    def test_bpmn_di_un_altro_programma(self):
        esterno = BPMN.replace('<bpmn:userTask id="compila" name="Compila e invia">',
                               '<bpmn:userTask id="compila" name="Compila e invia" c:form="1"><bpmn:extensionElements><c:x/></bpmn:extensionElements>')
        esterno = esterno.replace('id="definizioni"', 'id="definizioni" xmlns:c="http://camunda.org/schema"').replace(
            'bpmn:userTask id="conferma"', 'bpmn:task id="conferma"').replace("richiesta_acquisto", "esterno")
        esterno = re.sub(r'(<bpmn:task id="conferma".*?)</bpmn:userTask>', r"\1</bpmn:task>", esterno, flags=re.DOTALL)
        self.importa(("disegno.bpmn", esterno.encode()), ("moduli.json", json.dumps(MODULI).encode()))
        bozza = Bozza.objects.get()
        self.assertNotIn("camunda", bozza.bpmn)
        self.assertEqual(esamina(bozza.bpmn, bozza.moduli).codice, "esterno")
        script = BPMN.replace("richiesta_acquisto", "altro").replace("</bpmn:process>", '<bpmn:scriptTask id="s"/></bpmn:process>')
        self.assertContains(self.importa(("a.bpmn", script.encode())), "scriptTask")

    def test_file_non_validi(self):
        zip_estraneo = BytesIO()
        with zipfile.ZipFile(zip_estraneo, "w") as z:
            z.writestr("x", "y")
        senza_disegno = re.sub(r"<bpmndi:BPMNDiagram.*</bpmndi:BPMNDiagram>", "", BPMN, flags=re.DOTALL)
        for file in ([("a.zip", b"no")], [("a.zip", zip_estraneo.getvalue())], [("a.json", b"{}")], [("a.exe", b"x")], [("a.bpmn", b"<x/>")],
                     [("a.bpmn", b'<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>')], [("a.bpmn", senza_disegno.encode())],
                     [("a.bpmn", BPMN.encode()), ("a.json", b'{"attivita": {"x": []}}')],
                     [("a.bpmn", BPMN.encode()), ("a.json", b'{"attivita": {}, "email": [{}]}')]):
            with self.subTest(file[-1]):
                self.assertContains(self.importa(*file), "Importazione non riuscita")
        self.assertFalse(Bozza.objects.exists())
        self.entra("anna")
        self.assertEqual(self.client.get(f"/progettazione/processo/{self.processo.pk}/esporta/").status_code, 403)


class HttpsTest(SimpleTestCase):
    def setUp(self):
        cartella = tempfile.TemporaryDirectory()
        self.addCleanup(cartella.cleanup)
        self.cartella = Path(cartella.name)
        impostazioni = override_settings(
            HTTPS_DIR=self.cartella / "https", ALLOWED_HOSTS=["localhost", "127.0.0.1", "server-ufficio", ".ente.it"], CERTIFICATO="",
            CHIAVE="", PASSWORD_CERTIFICATO="", INDIRIZZO="127.0.0.1", PORTA=0)
        impostazioni.enable()
        self.addCleanup(impostazioni.disable)

    def test_certificato_proprio(self):
        self.assertIn("certificato nuovo", https.contesto()[1][0])
        prima = (self.cartella / "https/certificato.crt").read_bytes()
        self.assertEqual(https.contesto()[1], [])
        self.assertEqual((self.cartella / "https/certificato.crt").read_bytes(), prima)
        with override_settings(ALLOWED_HOSTS=["altro"]):
            self.assertEqual(len(https.contesto()[1]), 1)
        self.assertEqual(len(list((self.cartella / "https").iterdir())), 4)  # i vecchi restano

    def test_certificato_dell_ente(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization as s
        https.contesto()
        file, chiave = self.cartella / "https/certificato.crt", self.cartella / "https/chiave.pem"
        privata = s.load_pem_private_key(chiave.read_bytes(), None)
        pfx = self.cartella / "server.pfx"
        pfx.write_bytes(s.pkcs12.serialize_key_and_certificates(
            b"x", privata, x509.load_pem_x509_certificate(file.read_bytes()), None, s.BestAvailableEncryption(b"segreta")))
        with override_settings(CERTIFICATO=str(pfx), PASSWORD_CERTIFICATO="segreta"):
            https.contesto()
            self.carica(https.pem_del_programma())
        with override_settings(CERTIFICATO=str(pfx), PASSWORD_CERTIFICATO="no"), self.assertRaises(https.ErroreHttps):
            https.contesto()
        with override_settings(CERTIFICATO=str(file), CHIAVE=str(chiave), PASSWORD_CERTIFICATO="inutile"):
            https.contesto()
            self.carica(https.pem_del_programma())

    def carica(self, pem):
        """Il pannello usa il certificato della suite da un testo solo."""
        file = self.cartella / "uno.pem"
        file.write_bytes(pem)
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(file)

    def test_server_cifrato(self):
        def applicazione(ambiente, inizia):
            inizia("200 OK", [("Content-Type", "text/plain")])
            return [ambiente["wsgi.url_scheme"].encode()]
        server = https.crea_server(applicazione, https.contesto()[0])
        self.addCleanup(server.stop)
        threading.Thread(target=server.serve, daemon=True).start()
        indirizzo = server.bind_addr[:2]
        # Lo stesso programma dopo aver tolto la cifratura: risponde in chiaro e rimanda chi apre ancora https.
        in_chiaro = https.crea_server(applicazione, None, https.contesto_di_prima())
        self.addCleanup(in_chiaro.stop)
        threading.Thread(target=in_chiaro.serve, daemon=True).start()
        fidato = ssl.create_default_context(cafile=str(self.cartella / "https/certificato.crt"))
        for percorso, atteso in (("/", "/?senza-https"), ("/richieste/?a=1", "/richieste/?a=1&senza-https")):
            with socket.create_connection(in_chiaro.bind_addr[:2], 3) as presa, fidato.wrap_socket(presa, server_hostname="server-ufficio") as c:
                c.sendall(f"GET {percorso} HTTP/1.1\r\nHost: server-ufficio:8000\r\n\r\n".encode())
                risposta = c.recv(4096)
            self.assertIn(f"Location: http://server-ufficio:8000{atteso}\r\n".encode(), risposta)
            self.assertTrue(risposta.startswith(b"HTTP/1.1 302"))  # non definitivo: la cifratura può tornare
        with socket.create_connection(in_chiaro.bind_addr[:2], 3) as presa:
            presa.sendall(b"GET / HTTP/1.1\r\nHost: a\r\n\r\nGET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
            self.assertEqual(b"".join(iter(lambda: presa.recv(4096), b"")).count(b"HTTP/1.1 200"), 2)

        muto = socket.create_connection(indirizzo)  # si collega e tace: non deve fermare gli altri
        self.addCleanup(muto.close)
        for inizio in (b"", b"\x16", b"\x16\x03\x01\x00\x05abcde", b"\x00"):  # collegamenti interrotti o senza senso
            with socket.create_connection(indirizzo) as presa:
                presa.sendall(inizio)
        for _ in range(3):  # certificato non accettato, come fa un browser prima di chiedere conferma
            with self.assertRaises(ssl.SSLError), socket.create_connection(indirizzo) as presa:
                ssl.create_default_context().wrap_socket(presa, server_hostname="server-ufficio")
        cliente = ssl.create_default_context(cafile=str(self.cartella / "https/certificato.crt"))
        with socket.create_connection(indirizzo, 3) as presa, cliente.wrap_socket(presa, server_hostname="server-ufficio") as cifrata:
            cifrata.sendall(b"GET / HTTP/1.1\r\nHost: server-ufficio\r\nConnection: close\r\n\r\n")
            risposta = b"".join(iter(lambda: cifrata.recv(4096), b""))
        self.assertTrue(risposta.startswith(b"HTTP/1.1 200") and b"\r\nhttps\r\n" in risposta, risposta)
        with socket.create_connection(indirizzo, 3) as presa:
            presa.sendall(b"GET /richieste/?a=1 HTTP/1.1\r\nHost: server-ufficio:8000\r\n\r\n")
            self.assertIn(b"Location: https://server-ufficio:8000/richieste/?a=1\r\n", presa.recv(4096))


class BackupTest(ProcessoTestBase):
    def test_copia_completa_e_verificata(self):
        self.nuova(allegato=SimpleUploadedFile("preventivo.pdf", b"%PDF"))
        with tempfile.TemporaryDirectory() as cartella, override_settings(PROVA=True):
            file = backup.crea(cartella)
            info = backup.controlla(file)
            self.assertEqual((info["righe"]["processi.Richiesta"], info["righe"]["auth.User_groups"]), (1, 8))
            with zipfile.ZipFile(file) as copia:
                self.assertIn("anna", copia.read("tabelle/auth.User.jsonl").decode())
            with override_settings(PROVA=False), self.assertRaisesRegex(backup.ErroreBackup, "ambiente di prova"):
                backup.controlla(file)
            contenuto = file.read_bytes()
            for rovinato in (b"no", contenuto[:len(contenuto) // 2], contenuto[:500] + b"xxxx" + contenuto[504:]):
                file.write_bytes(rovinato)
                with self.assertRaises(backup.ErroreBackup):
                    backup.controlla(file)
            for nome, valore in (("file/../fuori.txt", ""), ("info.json", json.dumps(info | {"migrazioni": [["processi", "9999_futura"]]}))):
                with zipfile.ZipFile(file, "w") as copia:
                    copia.writestr(nome, valore)
                    if nome != "info.json":
                        copia.writestr("info.json", json.dumps(info))
                with self.assertRaises(backup.ErroreBackup):
                    backup.controlla(file)


class ProspettoTest(ProcessoTestBase):
    """Richieste e attività in tabella, ed esportazione in Excel."""

    def setUp(self):
        super().setUp()
        self.prima = self.nuova(oggetto="=SOMMA(A1)", importo_cent="5.000,00")
        self.seconda = self.nuova("carla", oggetto="Sedie", importo_cent="300,00")
        self.passo(self.prima, "bruno", "verifica_copertura", copertura="presente")

    def tabella(self, nome="admin", vista="richieste", campi=(), **scelte):
        self.entra(nome)
        dati = {"processo": self.processo.pk, "vista": vista, "campo": campi, **scelte}
        if campi:
            dati["per"] = f"{self.processo.pk}:{vista}"
        self.dati = dati
        return self.client.get("/tabelle/", dati)

    def celle(self, risposta):
        return [[valore for valore, _ in celle] for _, celle in risposta.context["righe"]]

    def test_campi_scelti_ordine_e_filtri(self):
        campi = ["r:numero", "c:importo_cent", "c:copertura"]
        copertura = dict(next(c for c in MODULI["attivita"]["verifica_copertura"]["campi"] if c["nome"] == "copertura")["scelte"])["presente"]
        righe = [[str(self.prima.pk), "5.000,00 €", copertura], [str(self.seconda.pk), "300,00 €", ""]]
        self.assertEqual(self.celle(self.tabella(campi=campi, ordina="-c:importo_cent")), righe)
        self.assertEqual(self.celle(self.tabella(campi=campi, ordina="c:importo_cent")), righe[::-1])
        self.assertEqual(self.celle(self.tabella(campi=campi, ordina="-c:copertura")), righe)  # le vuote in fondo
        self.assertEqual(self.celle(self.tabella(campi=campi, cerca="300,00")), righe[1:])
        self.assertEqual(self.celle(self.tabella(campi=campi, stato="conclusa")), [])
        self.assertEqual(self.celle(self.tabella(campi=campi, al="2001-01-01")), [])
        self.assertEqual(len(self.celle(self.tabella(campi=campi, dal="non una data", ordina="x", pagina="99"))), 2)
        self.assertEqual(len(self.celle(self.client.get("/tabelle/"))[0]), 3)  # ricorda l'ultima scelta
        self.assertContains(self.tabella(campi=["c:inesistente"]), "Scegli almeno un campo")

    def test_ognuno_vede_solo_le_sue(self):
        numeri = lambda nome: [r[0] for r in self.celle(self.tabella(nome, campi=["r:numero"]))]
        self.assertEqual(numeri("anna"), [str(self.prima.pk)])
        self.assertEqual(numeri("bruno"), [str(self.seconda.pk), str(self.prima.pk)])
        self.assertContains(self.tabella("zoe"), "nessuna richiesta che puoi vedere")
        self.assertNotIn(b"PK", self.client.get("/tabelle/esporta/", self.dati).content[:2])
        self.tabella("anna", campi=["r:numero", "c:oggetto"])
        self.assertEqual(self.excel(), [["N.", "Oggetto"], [self.prima.pk, "=SOMMA(A1)"]])

    def test_attivita(self):
        risposta = self.tabella(vista="verifica_copertura", campi=["r:numero", "r:stato", "r:persona", "c:copertura", "c:oggetto"])
        self.assertEqual([r[:3] + r[4:] for r in self.celle(risposta)], [
            [str(self.seconda.pk), "", "Da fare", "Sedie"], [str(self.prima.pk), "bruno", "Completata", "=SOMMA(A1)"]])
        self.assertEqual(len(self.celle(self.tabella(vista="attivita"))), 5)
        self.assertEqual(len(self.celle(self.tabella(vista="attivita", stato="da_fare"))), 2)
        self.assertEqual(len(self.celle(self.tabella(vista="attivita", stato="completata"))), 3)

    def test_campi_delle_versioni_precedenti(self):
        self.processo.moduli = copy.deepcopy(MODULI)
        campo = next(c for c in self.processo.moduli["attivita"]["verifica_copertura"]["campi"] if c["nome"] == "copertura")
        campo["etichetta"] = "Copertura nuova"
        self.processo.moduli["attivita"]["compila"]["campi"].append({"nome": "colore", "etichetta": "Colore", "tipo": "testo"})
        self.processo.save()
        self.assertContains(self.tabella(campi=["c:copertura", "c:colore"]), "Copertura nuova")
        self.processo.moduli["attivita"]["compila"]["campi"].pop()
        self.processo.save()
        self.assertContains(self.tabella(), "Colore")

    def excel(self):
        """Le celle del file esportato: testi, oppure numeri."""
        risposta = self.client.get("/tabelle/esporta/", self.dati)
        self.assertIn(".xlsx", risposta["Content-Disposition"])
        with zipfile.ZipFile(BytesIO(risposta.content)) as file:
            nomi = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            testi = ["".join(t.itertext()) for t in etree.fromstring(file.read("xl/sharedStrings.xml")).findall("x:si", nomi)]
            foglio = etree.fromstring(file.read("xl/worksheets/sheet1.xml"))
        self.assertEqual(foglio.findall(".//x:f", nomi), [])  # nessuna formula
        return [[testi[int(c[0].text)] if c.get("t") == "s" else float(c[0].text) for c in riga]
                for riga in foglio.findall(".//x:row", nomi)]

    def test_excel(self):
        self.tabella(campi=["r:numero", "c:oggetto", "c:importo_cent"], ordina="c:importo_cent")
        righe = self.excel()
        self.assertEqual([r[1:] for r in righe[1:]], [["Sedie", 300.0], ["=SOMMA(A1)", 5000.0]])

    def test_valori_insoliti(self):
        voce = {"nome": "x", "tipo": "numero", "scelte": {}}
        self.assertEqual(prospetti._leggi(voce, "dodici"), "dodici")
        self.assertEqual(prospetti._leggi(voce | {"tipo": "data"}, "ieri"), "ieri")
        self.assertEqual(prospetti._leggi(voce | {"tipo": "casella"}, False), "No")
        colonne = [prospetti.Colonna("c:x", "X", "testo", "", None)]
        for valore in ("a\x00b\ud800", "x" * 40_000, 10**20, timezone.datetime(1500, 1, 1).date()):
            self.assertEqual(prospetti.crea_xlsx(colonne, [(1, [valore])], "Richieste")[:2], b"PK")


class AiutoTest(ProcessoTestBase):
    """L'aiuto va aggiornato a ogni versione: qui si vede se manca qualcosa."""

    def leggi(self, nome):
        self.entra(nome)
        return self.client.get("/aiuto/").content.decode()

    def test_aggiornato(self):
        self.assertEqual(NOVITA[0][0], VERSIONE, "Descrivi la nuova versione in novita.py")
        self.assertEqual([n[0] for n in NOVITA], sorted((n[0] for n in NOVITA), key=numeri, reverse=True))
        pagina = self.leggi("admin")
        spiegati = {t for tipi in re.findall(r'data-tipo="([^"]*)"', pagina) for t in tipi.split()}
        self.assertEqual(set(TIPI_CAMPO) | {"calcolato"}, spiegati)
        for codice, *_ in aiuto.SEZIONI:
            self.assertIn(f'<section id="{codice}"', pagina)
        self.assertLessEqual(set(aiuto.PAGINE.values()), {s[0] for s in aiuto.SEZIONI})
        self.assertLessEqual(set(aiuto.PAGINE), {u.name for u in urlpatterns} | {"password_change", "password_change_done"})
        for comando in settings.BASE_DIR.glob("*.bat"):
            if comando.stem not in ("avvia", "prova"):
                self.assertIn(comando.name, pagina)
        for modello in admin.site._registry:
            if modello._meta.app_label == "processi" and modello is not Richiesta:
                self.assertIn(str(modello._meta.verbose_name_plural).lower(), pagina.lower())

    def test_ognuno_legge_la_sua_parte(self):
        anna = self.leggi("anna")
        self.assertIn('id="compilare"', anna)
        self.assertNotIn('id="moduli"', anna)
        self.assertNotIn('id="copie"', anna)
        self.assertContains(self.client.get("/tabelle/"), "/aiuto/#tabelle")
        self.assertContains(self.client.get("/"), f"versione {VERSIONE}")
        self.entra("admin")
        self.assertContains(self.client.get("/amministrazione/"), "/aiuto/#persone")


class AggiornamentoTest(ProcessoTestBase):
    def test_confronto(self):
        self.nuova()
        prima = aggiornamento.fotografa()
        aggiornamento.confronta(prima)
        User.objects.create_user("nuovo")  # le righe in più vanno bene
        aggiornamento.confronta(prima)
        Richiesta.objects.update(titolo="Altro")
        with self.assertRaisesRegex(aggiornamento.ErroreAggiornamento, "processi.Richiesta sono cambiati i valori di titolo"):
            aggiornamento.confronta(prima)
        with mock.patch.object(aggiornamento, "CAMBIATI_APPOSTA", {("processi.Richiesta", "titolo")}):
            aggiornamento.confronta(prima)
        User.objects.get(username="zoe").delete()
        with self.assertRaisesRegex(aggiornamento.ErroreAggiornamento, "auth.User mancano 1 righe"):
            aggiornamento.confronta(prima)

    def test_dati_di_una_versione_piu_recente(self):
        Versione.objects.create(numero="99.0.0")
        with self.assertRaisesRegex(aggiornamento.ErroreAggiornamento, "versione più recente"):
            aggiornamento.aggiorna()


def in_attesa(funzione, secondi=30):
    fine = time.time() + secondi
    while time.time() < fine:
        if esito := funzione():
            return esito
        time.sleep(0.1)
    raise AssertionError("Attesa troppo lunga.")


class AggiornaProgrammaTest(SimpleTestCase):
    """Un'installazione completa in una cartella a parte, aggiornata con pacchetti buoni e difettosi."""

    def setUp(self):
        cartella = tempfile.TemporaryDirectory()
        self.addCleanup(cartella.cleanup)
        self.base = Path(cartella.name)
        self.qui = self.base / "installato"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.porta = s.getsockname()[1]
        self.gia_date = {self.porta}
        self.copia_programma(self.qui)
        (self.qui / "impostazioni.ini").write_text(f"[server]\nporta = {self.porta}\n")

    def copia_programma(self, dove):
        dove.mkdir()
        for nome in ("processi", "config", "manage.py", "aggiorna.py", "pannello.py", "pannello.html", "porte.py", "requirements.txt"):
            origine = settings.BASE_DIR / nome
            if origine.is_dir():
                shutil.copytree(origine, dove / nome, ignore=shutil.ignore_patterns("__pycache__", "vendor", "caratteri"))
            else:
                shutil.copy2(origine, dove / nome)
        (dove / "requirements.txt").write_text("")  # le librerie ci sono già

    def pacchetto(self, versione, migrazione="", rovina=""):
        sorgente = self.base / f"sorgente-{len(list(self.base.iterdir()))}"
        self.copia_programma(sorgente)
        file = sorgente / "processi" / "versione.py"
        file.write_text(file.read_text(encoding="utf-8").replace(f'"{VERSIONE}"', f'"{versione}"'), encoding="utf-8")
        ultima = sorted((sorgente / "processi" / "migrations").glob("0*.py"))[-1].stem
        if migrazione:
            (sorgente / "processi" / "migrations" / "9999_prova.py").write_text(
                f"from django.db import migrations, models\nclass Migration(migrations.Migration):\n"
                f"    dependencies = [('processi', '{ultima}')]\n    operations = [{migrazione}]\n", encoding="utf-8")
        (sorgente / "nuovo.txt").write_text(versione)
        zip_ = self.base / f"{sorgente.name}.zip"
        with zipfile.ZipFile(zip_, "w") as z:
            for f in sorgente.rglob("*"):
                if f.is_file():
                    z.write(f, f"myprocessmaker/{f.relative_to(sorgente).as_posix()}")
            if rovina:
                z.writestr(rovina, "x")
        return zip_

    def esegui(self, *argomenti, esito=0):
        ambiente = {k: v for k, v in os.environ.items() if not k.startswith(("MPM_", "DJANGO_"))} | {"PYTHONUTF8": "1", "PIP_NO_INDEX": "1"}
        fatto = subprocess.run([sys.executable, *map(str, argomenti)], cwd=self.qui, env=ambiente, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(fatto.returncode, esito, fatto.stdout + fatto.stderr)
        return fatto.stdout + fatto.stderr

    def sql(self, comando):
        archivio = sqlite3.connect(self.qui / "dati" / "archivio.sqlite3")
        try:
            with archivio:
                return archivio.execute(comando).fetchall()
        finally:
            archivio.close()

    def versione(self):
        return re.search(r'^VERSIONE = "(.*)"', (self.qui / "processi" / "versione.py").read_text(encoding="utf-8"), re.MULTILINE)[1]

    def altra_porta(self):
        """Una porta libera, mai la stessa due volte: il sistema può proporre di nuovo quella di prima."""
        while True:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                porta = s.getsockname()[1]
            if porta not in self.gia_date:
                self.gia_date.add(porta)
                return porta

    def certificato_ente(self):
        """Un .pfx per il server e uno per una persona, in base64, e il certificato del primo."""
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization as s
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import ExtendedKeyUsageOID as usi
        esito, adesso, nome = [], timezone.now(), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "server.ente.it")])
        for uso in (usi.SERVER_AUTH, usi.CLIENT_AUTH):
            chiave = ec.generate_private_key(ec.SECP256R1())
            certificato = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chiave.public_key()).serial_number(1)
                           .not_valid_before(adesso - timedelta(days=1)).not_valid_after(adesso + timedelta(days=90))
                           .add_extension(x509.ExtendedKeyUsage([uso]), False).sign(chiave, hashes.SHA256()))
            esito.append(base64.b64encode(s.pkcs12.serialize_key_and_certificates(
                b"x", chiave, certificato, None, s.BestAvailableEncryption(b"segreta"))).decode())
            esito.append(certificato.public_bytes(s.Encoding.PEM).decode())
        return esito[0], esito[2], esito[1]

    def test_porte(self):
        ini, porte = self.qui / "impostazioni.ini", [self.altra_porta() for _ in range(3)]
        self.assertIn("devono essere diverse", self.esegui("porte.py", porte[0], porte[0], esito=1))
        self.assertIn("browser", self.esegui("porte.py", porte[0], 6000, esito=1))
        with socket.create_server(("127.0.0.1", porte[1])):
            self.assertIn("già usata", self.esegui("porte.py", porte[0], porte[1], esito=1))
        self.assertIn("Non ho cambiato", self.esegui("porte.py", esito=1))  # nessuno risponde alle domande
        originale = "\ufeff; nota\r\n[Altro]\r\nporta = 1\r\n[server]\r\n; porta = 5\r\nPorta : boh\r\nnomi = a,\r\n  b\r\npassword_certificato = 10%;x\r\n[database]\r\ntipo = sqlite"
        ini.write_bytes(originale.encode())
        self.assertIn("«boh» non è valida", self.esegui("porte.py", *porte))
        self.assertEqual(ini.read_text(encoding="utf-8"), (
            f"\ufeff; nota\n[Altro]\nporta = 1\n[server]\n; porta = 5\nporta = {porte[0]}\nnomi = a,\n  b\npassword_certificato = 10%;x\n[database]\n"
            f"tipo = sqlite\n\n[pannello]\nporta = {porte[1]}\n\n[prova]\nporta = {porte[2]}\n"))
        self.assertEqual(max((self.qui / "dati").glob("impostazioni-fino-al-*")).read_text(encoding="utf-8"), originale[1:].replace("\r\n", "\n"))
        self.assertIn("restano quelle", self.esegui("porte.py", *porte))
        leggi = "import os, sys; os.environ['MPM_PROVA'] = sys.argv[1]; from config import settings; print(settings.PORTA, settings.INDIRIZZO)"
        self.assertEqual([self.esegui("-c", leggi, p).split()[0] for p in "01"], [str(porte[0]), str(porte[2])])

    def test_impostazioni_ambiente_di_prova(self):
        """Si apre dalla rete come l'ambiente effettivo, ma non ne usa mai archivio, copie e collegamento delle email."""
        (self.qui / "impostazioni.ini").write_text(
            "[server]\nindirizzo = 0.0.0.0\nporta = 8000\nnomi = srv, 10.1.2.3\nhttps = yes\ncollegamento = https://vero.ente.it\ncertificato = ente.pfx\n"
            "password_certificato = segreta\n[prova]\nporta = 8010\n[backup]\ncartella = altrove\n[database]\ntipo = postgresql\nnome = vero\nutente = vero\n",
            encoding="utf-8")
        leggi = ("import json, os, sys; os.environ['MPM_PROVA'] = sys.argv[1]; from config import settings as s; print(json.dumps([str(x) for x in ("
                 "s.INDIRIZZO, s.ALLOWED_HOSTS[2:], s.HTTPS, s.CERTIFICATO, s.PASSWORD_CERTIFICATO, s.HTTPS_DIR, s.PORTA, s.COLLEGAMENTO, s.BACKUP_DIR, s.DATI_DIR,"
                 " s.DATABASES['default']['ENGINE'], s.SESSION_COOKIE_NAME, s.CSRF_COOKIE_NAME)]))")
        effettivo, prova = (json.loads(self.esegui("-c", leggi, p)) for p in "01")
        self.assertEqual(effettivo[:6], prova[:6])
        self.assertEqual(prova[:3], ["0.0.0.0", "['srv', '10.1.2.3']", "True"])
        self.assertEqual(prova[6:11], ["8010", "https://srv:8010", str(self.qui / "backup"), str(self.qui / "dati-prova"), "django.db.backends.sqlite3"])
        self.assertFalse(set(effettivo[6:]) & set(prova[6:]))

    def test_aggiorna_dal_pannello(self):
        """Il pannello vero, in un processo a parte: aggiorna anche sé stesso e chi lo sta usando resta collegato."""
        try:
            (self.qui / ".venv").symlink_to(sys.prefix, target_is_directory=True)
        except OSError:
            self.skipTest("Qui non si possono creare collegamenti.")
        sua = self.altra_porta()
        self.esegui("porte.py", self.porta, sua, self.porta)
        self.esegui("manage.py", "prepara", "--senza-amministratore")
        self.sql("INSERT INTO processi_elenco (codice, nome, voci) VALUES ('sedi', 'Sedi', '[\"Bari\"]')")
        self.sql("INSERT INTO auth_user (username, password, is_superuser, is_staff, is_active, first_name, last_name, email, date_joined) "
                 "VALUES ('capo', '', 1, 1, 1, '', '', '', '2026-01-01')")
        ambiente = {k: v for k, v in os.environ.items() if not k.startswith(("MPM_", "DJANGO_"))} | {"PYTHONUTF8": "1", "PIP_NO_INDEX": "1"}
        processo = subprocess.Popen([sys.executable, "pannello.py", "--non-aprire"], cwd=self.qui, env=ambiente, stdout=subprocess.DEVNULL)
        self.addCleanup(processo.wait)
        self.addCleanup(processo.terminate)
        self.addCleanup(lambda: chiama("/ferma", {"ambiente": "effettivo"}) and aspetta())

        def chiama(percorso, dati=None, firma=None):
            collegamento = http.client.HTTPConnection("127.0.0.1", sua, timeout=60)
            corpo = dati if dati is None or isinstance(dati, bytes) else json.dumps(dati)
            try:
                collegamento.request("GET" if dati is None else "POST", percorso, corpo, {"X-Firma": firma or in_funzione.pannello_aperto(self.qui)["firma"]})
                risposta = collegamento.getresponse()
                return risposta.status, json.loads(risposta.read())
            finally:
                collegamento.close()

        def aspetta(firma=None):
            for _ in range(600):
                try:
                    stato = chiama("/stato", firma=firma)[1]
                    if stato["lavoro"]["esito"] and stato["controlli"]:
                        return stato
                except (OSError, http.client.HTTPException, TypeError):
                    pass  # si sta riaprendo
                time.sleep(0.1)
            self.fail("Il pannello non ha finito.")

        firma, primo = in_attesa(lambda: in_funzione.pannello_aperto(self.qui)), aspetta()
        firma = firma["firma"]
        self.assertIsNone(primo["controlli"]["precedente"])
        chiama("/avvia", {"ambiente": "effettivo"})
        self.assertEqual(aspetta()["ambienti"]["effettivo"]["stato"], "avviato")

        # Zip che non vanno bene: lo si sa prima di installarli.
        self.assertIn("Non riesco a leggere", chiama("/pacchetto", b"non uno zip")[1]["errore"])
        self.assertIn("copia di sicurezza", chiama("/pacchetto", self.copia_di_sicurezza())[1]["errore"])
        self.assertEqual(chiama("/pacchetto", self.pacchetto(VERSIONE).read_bytes())[1]["confronto"], 0)
        self.assertEqual(chiama("/pacchetto", b"x", firma="sbagliata")[0], 403)
        vecchio = chiama("/pacchetto", self.pacchetto("0.9.0").read_bytes())[1]
        self.assertIn("contiene la versione 0.9.0", chiama("/aggiorna", {"impronta": vecchio["impronta"]})[1]["errore"])

        # Una versione difettosa: resta quella di prima, riavviata.
        difettoso = chiama("/pacchetto", self.pacchetto("9.0.0", "migrations.RunSQL('DELETE FROM processi_elenco')").read_bytes())[1]
        self.assertEqual((difettoso["versione"], difettoso["confronto"]), ("9.0.0", 1))
        self.assertIn("è cambiato", chiama("/aggiorna", {"impronta": vecchio["impronta"]})[1]["errore"])
        chiama("/aggiorna", {"impronta": difettoso["impronta"]})
        stato = aspetta()
        self.assertEqual(stato["lavoro"]["esito"], "fallito", stato["lavoro"])
        self.assertIn(f"resta la versione {VERSIONE}", stato["lavoro"]["righe"][-1])
        self.assertEqual((stato["versione"], stato["ambienti"]["effettivo"]["stato"]), (VERSIONE, "avviato"))

        # Una versione buona: stessa firma e stessa porta, pannello e programma nuovi.
        buono = chiama("/pacchetto", self.pacchetto("9.0.0", "migrations.AddField('elenco', 'nota', models.TextField(default=''))").read_bytes())[1]
        self.assertEqual(chiama("/aggiorna", {"impronta": buono["impronta"]})[0], 200)
        stato = aspetta(firma)
        self.assertEqual(stato["lavoro"]["esito"], "riuscito", stato["lavoro"])
        self.assertIn("non manca niente", "".join(stato["lavoro"]["righe"]))
        self.assertEqual((stato["versione"], stato["ambienti"]["effettivo"]["versione"]), ("9.0.0", "9.0.0"))
        self.assertEqual(json.loads((self.qui / "dati" / "pannello" / "ripresa.json").read_text()), None)

        # Indietro, con i dati di allora. Quelli inseriti dopo restano in una copia.
        self.sql("INSERT INTO processi_elenco (codice, nome, voci, nota) VALUES ('nuovo', 'Nuovo', '[]', '')")
        prima = stato["controlli"]["precedente"]
        self.assertEqual((prima["versione"], prima["problema"], list(prima["copie"])), (VERSIONE, "", ["effettivo"]))
        copie = {"effettivo": prima["copie"]["effettivo"]["file"]}
        self.assertIn("Le copie sono cambiate", chiama("/indietro", {"versione": VERSIONE, "copie": {}})[1]["errore"])
        rovinata = Path(copie["effettivo"])
        buona = rovinata.read_bytes()
        rovinata.write_bytes(b"x")
        chiama("/indietro", {"versione": VERSIONE, "copie": copie})
        stato = aspetta(firma)
        self.assertIn("Resta la versione 9.0.0", stato["lavoro"]["righe"][-1])
        self.assertEqual((self.versione(), stato["ambienti"]["effettivo"]["versione"]), ("9.0.0", "9.0.0"))
        self.assertEqual(self.sql("SELECT nome FROM processi_elenco ORDER BY id"), [("Sedi",), ("Nuovo",)])
        rovinata.write_bytes(buona)
        chiama("/controlla", {})
        self.assertEqual(aspetta(firma)["controlli"]["precedente"]["problema"], "")
        self.assertEqual(chiama("/indietro", {"versione": VERSIONE, "copie": copie})[0], 200)
        stato = aspetta(firma)
        self.assertEqual(stato["lavoro"]["esito"], "riuscito", stato["lavoro"])
        self.assertEqual((stato["versione"], stato["ambienti"]["effettivo"]["versione"]), (VERSIONE, VERSIONE))
        self.assertEqual(self.sql("SELECT nome FROM processi_elenco"), [("Sedi",)])
        self.assertIsNone(stato["controlli"]["precedente"])
        with zipfile.ZipFile(max((self.qui / "backup").glob("*.zip"))) as copia:
            self.assertIn("Nuovo", copia.read("tabelle/processi.Elenco.jsonl").decode())

        # Verso una versione con un pannello che non sa riprendere: il programma lo riavvia quello di adesso, prima di chiudersi.
        buono = chiama("/pacchetto", self.pacchetto("9.0.0").read_bytes())[1]
        chiama("/aggiorna", {"impronta": buono["impronta"]})
        prima = aspetta(firma)["controlli"]["precedente"]
        vecchio = max((self.qui / "versioni-precedenti").glob(f"{VERSIONE}-*")) / "pannello.py"
        vecchio.write_text(vecchio.read_text(encoding="utf-8").replace('"--riaperto"', '"--altro"'), encoding="utf-8")
        chiama("/indietro", {"versione": VERSIONE, "copie": {"effettivo": prima["copie"]["effettivo"]["file"]}})
        in_attesa(lambda: (in_funzione.pannello_aperto(self.qui) or {"firma": firma})["firma"] != firma, 60)
        stato = aspetta()
        self.assertEqual((stato["versione"], stato["ambienti"]["effettivo"]["stato"], stato["ambienti"]["effettivo"].get("versione")), (VERSIONE, "avviato", VERSIONE))

    def copia_di_sicurezza(self):
        self.esegui("manage.py", "backup")
        return max((self.qui / "backup").glob("*.zip")).read_bytes()

    @staticmethod
    def solleva(errore):
        raise errore

    def test_pannello(self):
        import aggiorna
        import pannello
        for modulo, valori in ((aggiorna, {"CARTELLA": self.qui}), (pannello, {
                "CARTELLA": self.qui, "PYTHON": Path(sys.executable), "MIO": self.qui / "dati" / "pannello.json",
                "RETE": self.qui / "dati" / "pannello"})):
            if modulo is pannello:  # nelle prove «un altro PC» è chi si collega da 127.0.0.2
                valori["di_casa"] = lambda presa, chi: chi[0].startswith("127.") and chi[0] != "127.0.0.2"
            sostituti = mock.patch.multiple(modulo, **valori)
            sostituti.start()
            self.addCleanup(sostituti.stop)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            sua = s.getsockname()[1]
        self.esegui("porte.py", self.porta, sua, self.porta)
        server = pannello.Rete(pannello.Lavori())
        server.apri()
        self.addCleanup(server.chiudi)
        self.assertEqual((server.server.server_address, server.problema), (("127.0.0.1", sua), ""))
        self.assertEqual(in_funzione.pannello_aperto(self.qui)["porta"], sua)

        def chiama(percorso, dati=None, rete=None, cifrato=None, firmata=True, **intestazioni):
            da = {"timeout": 60, "source_address": ("127.0.0.2", 0) if rete else None}
            if rete and (server.server.cifrato if cifrato is None else cifrato):
                collegamento = http.client.HTTPSConnection("127.0.0.1", rete, context=ssl._create_unverified_context(), **da)
            else:
                collegamento = http.client.HTTPConnection("127.0.0.1", sua, **da)
            metodo, corpo = "GET" if dati is None else "POST", None if dati is None else json.dumps(dati)
            nome, _, chiave = intestazioni.get("X-Firma", server.firma).partition(" ")
            if chiave and firmata:  # come fa la pagina: ogni richiesta ha la sua firma
                numero = os.urandom(8).hex()
                testo = f"{metodo} {percorso} {numero} {hashlib.sha256((corpo or '').encode()).hexdigest()}"
                nome = f"{nome}:{numero}:{pannello.firma_di(chiave.encode(), testo)}"
            chiama.ultima = nome
            try:
                collegamento.request(metodo, percorso, corpo, {**intestazioni, "X-Firma": nome})
                risposta = collegamento.getresponse()
                return risposta.status, risposta.read().decode()
            finally:
                collegamento.close()

        def lavora(azione, esito="riuscito", /, **dati):
            self.assertEqual(chiama(f"/{azione}", dati), (200, "{}"))
            if azione not in ("rete", "disattiva"):  # questi due riaprono subito la porta
                self.assertEqual(chiama("/controlla", {})[0], 409)  # un lavoro alla volta
            stato = {"lavoro": {"esito": None}}
            while stato["lavoro"]["esito"] is None:
                time.sleep(0.1)
                try:
                    stato = json.loads(chiama("/stato")[1])
                except OSError:  # per un attimo, mentre la porta si riapre: anche la pagina riprova
                    continue
            self.assertEqual(stato["lavoro"]["esito"], esito, stato["lavoro"])
            return "\n".join(stato["lavoro"]["righe"]), stato["ambienti"]["effettivo"]["stato"], stato["controlli"]["effettivo"]

        # Solo da questo computer e solo con la firma.
        self.assertIn("Pannello di controllo", chiama("/", **{"X-Firma": ""})[1])
        self.assertEqual(chiama("/stato", **{"X-Firma": ""})[0], 403)
        self.assertEqual(chiama("/ferma", {"ambiente": "effettivo"}, **{"X-Firma": "altra"})[0], 403)
        self.assertEqual(chiama("/lingua", {"lingua": "en"})[0], 200)
        self.assertIn("predefinita = en", (self.qui / "impostazioni.ini").read_text(encoding="utf-8"))
        self.assertEqual(chiama("/lingua", {"lingua": "../x"})[0], 409)
        self.assertEqual(chiama("/lingua", {"lingua": "it"})[0], 200)  # anche se i controlli non sono finiti
        while server.lavori.occupato.locked():
            time.sleep(0.1)
        self.assertEqual(chiama("/", Host="sito-esterno.it")[0], 403)
        self.assertEqual(chiama("/avvia", {"ambiente": "altro"})[0], 400)
        self.assertEqual(chiama("/ripristina", {"ambiente": "effettivo", "file": "manca.zip"})[0], 409)

        self.assertTrue(lavora("controlla")[2]["manca_amministratore"])
        self.assertFalse((self.qui / "dati" / "archivio.sqlite3").exists())  # controllare non crea niente
        self.assertIn("Manca l'amministratore", lavora("avvia", "fallito", ambiente="effettivo")[0])
        persona = {"nome": "capo", "email": "", "password": "Lunga-frase-77"}
        self.assertIn("troppo corta", lavora("amministratore", "fallito", **{**persona, "password": "ab1"})[0])
        self.assertFalse(lavora("amministratore", **persona)[2]["manca_amministratore"])
        self.assertNotIn(persona["password"], (self.qui / "dati" / "pannello.log").read_text(encoding="utf-8"))

        self.addCleanup(lambda: pannello.risponde("effettivo") and server.lavori.ferma("effettivo"))
        self.assertEqual(lavora("avvia", ambiente="effettivo")[1], "avviato")
        prima = in_funzione.leggi(self.qui / "dati")
        in_funzione.chiedi_arresto(self.qui / "dati", "firma-di-un-altro")
        self.assertEqual(lavora("riavvia", ambiente="effettivo")[1], "avviato")
        self.assertNotEqual(in_funzione.leggi(self.qui / "dati")["firma"], prima["firma"])
        copie = lavora("copia", ambiente="effettivo")[2]["copie"]
        self.assertEqual([c["utenti"] for c in copie], [1])
        self.sql("INSERT INTO processi_elenco (nome, codice, voci) VALUES ('Sedi', 'sedi', '[]')")
        messaggi, stato, _ = lavora("ripristina", "fallito", ambiente="effettivo", file=str(self.qui / "manage.py"))
        self.assertIn("non è una copia", messaggi)
        self.assertEqual((stato, len(self.sql("SELECT * FROM processi_elenco"))), ("avviato", 1))
        self.assertEqual(lavora("ripristina", ambiente="effettivo", file=copie[0]["file"])[1], "avviato")
        self.assertEqual(self.sql("SELECT * FROM processi_elenco"), [])
        self.assertEqual(len(list((self.qui / "dati").glob("prima-del-ripristino-*/archivio.sqlite3"))), 1)

        # Dagli altri computer: solo dopo aver scelto una password, e solo con quella. Senza certificato, come il programma.
        rete = sua

        def entra_con(password):
            """Come la pagina: la password non parte, si risponde a una domanda."""
            domanda = json.loads(chiama("/domanda", rete=rete, **{"X-Firma": ""})[1])
            chiave = pannello.impronta(password, domanda["sale"]).encode()
            dati = {"domanda": domanda["domanda"], "risposta": pannello.firma_di(chiave, f"entra {domanda['domanda']}")}
            stato, corpo = chiama("/accedi", dati, rete=rete, **{"X-Firma": ""})
            entra_con.dati = dati
            return stato, f"{json.loads(corpo)['nome']} {pannello.firma_di(chiave, 'sessione ' + domanda['domanda'])}" if stato == 200 else corpo
        for password in ("", "corta", "aaaaaaaaaaaa", dati_prova.PASSWORD):
            self.assertEqual(chiama("/rete", {"password": password})[0], 409)
        self.assertRaises(OSError, chiama, "/", rete=rete)
        lavora("rete", password="Quercia-lago-42")
        self.assertEqual(server.server.server_address, ("0.0.0.0", sua))
        self.assertNotIn("Quercia", (self.qui / "dati" / "pannello" / "rete.json").read_text())
        self.assertFalse(server.server.cifrato)
        self.assertFalse((self.qui / "dati" / "pannello" / "certificato.crt").exists())
        self.assertIn('data-dove="rete"', chiama("/", rete=rete)[1])
        self.assertIn('data-dove="server"', chiama("/")[1])
        self.assertNotIn(server.firma, chiama("/", rete=rete)[1])
        for firma in ("", server.firma):  # quella locale non vale dalla rete
            self.assertEqual(chiama("/stato", rete=rete, **{"X-Firma": firma})[0], 401)
            self.assertEqual(chiama("/ferma", {"ambiente": "effettivo"}, rete=rete, **{"X-Firma": firma})[0], 401)
        entra = entra_con("Quercia-lago-42")[1]
        self.assertIn("riprova", chiama("/accedi", entra_con.dati, rete=rete)[1])  # la stessa risposta non vale due volte
        self.assertEqual(chiama("/controlla", {}, rete=rete, **{"X-Firma": entra})[0], 200)
        while server.lavori.occupato.locked():
            time.sleep(0.1)
        vista = chiama.ultima  # chi ascolta la rete non può ripetere un comando, né usare quella firma per un altro
        self.assertEqual(chiama("/controlla", {}, rete=rete, firmata=False, **{"X-Firma": vista})[0], 401)
        numero, firma = "ab", vista.rpartition(":")[2]
        self.assertEqual(chiama("/ferma", {"ambiente": "effettivo"}, rete=rete, **{"X-Firma": f"{vista.split(':')[0]}:{numero}:{firma}"})[0], 401)
        self.assertIsNone(json.loads(chiama("/stato", rete=rete, **{"X-Firma": entra})[1])["rete"])
        self.assertEqual(chiama("/disattiva", {}, rete=rete, **{"X-Firma": entra})[0], 409)
        self.assertEqual(chiama("/stato", **{"X-Firma": entra})[0], 403)
        self.assertEqual(chiama("/copia", {"ambiente": "effettivo"}, rete=rete, **{"X-Firma": entra}), (200, "{}"))
        while json.loads(chiama("/stato", rete=rete, **{"X-Firma": entra})[1])["lavoro"]["esito"] is None:
            time.sleep(0.1)
        self.assertEqual(server.lavori.ultimo["esito"], "riuscito")
        self.assertIn(", da 127.0.0.2", (self.qui / "dati" / "pannello.log").read_text(encoding="utf-8"))
        with socket.create_connection(("127.0.0.1", rete)) as muto:
            self.assertEqual(chiama("/", rete=rete)[0], 200)  # chi si collega e tace non ferma gli altri
            muto.close()
        self.assertEqual(entra_con("Quercia-lago-42")[0], 200)
        self.assertIn("ricarica", chiama("/accedi", {"password": "Quercia-lago-42"}, rete=rete)[1])  # pagina rimasta aperta da prima
        for tentativo in range(6):
            risposta = entra_con(f"sbagliata-{tentativo}")[1]
        self.assertIn("Troppi tentativi", risposta)
        self.assertIn("Troppi tentativi", entra_con("Quercia-lago-42")[1])  # nemmeno quella giusta
        self.assertEqual(chiama("/esci", {}, rete=rete, **{"X-Firma": entra})[0], 200)
        self.assertEqual(chiama("/stato", rete=rete, **{"X-Firma": entra})[0], 401)
        # Chi può aprire il programma: indirizzo e nomi in impostazioni.ini, con il resto del file com'era.
        def apertura(esito="riuscito", **dati):
            return lavora("apertura", esito, **{"aperto": True, "nomi": "server-ufficio, 10.1.2.3", "riavvia": True, **dati})[0]

        def vista():
            return json.loads(chiama("/stato")[1])
        ini = self.qui / "impostazioni.ini"
        prima, computer = ini.read_text(encoding="utf-8"), vista()["apertura"]
        self.assertEqual((computer["aperto"], computer["indirizzi"], computer["nomi"]), (False, [], computer["computer"]))
        for nomi in ("", "https://server", "server:8000", "10.1.2.300", "localhost", "127.0.0.1, server"):
            self.assertEqual(chiama("/apertura", {"aperto": True, "nomi": nomi, "riavvia": True})[0], 409, nomi)
        self.assertEqual(ini.read_text(encoding="utf-8"), prima)
        self.assertIn(f"http://server-ufficio:{self.porta}/", apertura(riavvia=False))
        self.assertIn("Le impostazioni di rete sono cambiate", vista()["ambienti"]["effettivo"]["riavviare"])
        self.assertEqual(ini.read_text(encoding="utf-8").replace("indirizzo = 0.0.0.0\n", "").replace("nomi = server-ufficio, 10.1.2.3\n", ""), prima)
        self.assertIn("erano già queste", apertura())
        self.assertEqual(vista()["ambienti"]["effettivo"]["riavviare"], "")
        info = in_funzione.leggi(self.qui / "dati")
        self.assertEqual((info["indirizzo"], info["https"], info["nomi"]), ("0.0.0.0", False, ["server-ufficio", "10.1.2.3"]))
        prove = server.lavori.controlli["prove_programma"]
        propri = in_funzione.indirizzi_propri()
        self.assertEqual([p[1] for p in prove], ["attenzione", "attenzione"] + ["bene"] * len(propri), prove)
        self.assertEqual({p[1] for p in server.lavori.controlli["prove_pannello"] if propri and propri[0] in p[0]}, {"bene"} if propri else set())
        for nome, stato in ((socket.gethostname().lower(), 302), ("mai-sentito", 400)):  # i nomi del computer valgono anche se non sono scritti
            with contextlib.closing(http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)) as c:
                c.request("GET", "/", headers={"Host": f"{nome}:{self.porta}"})
                risposta = c.getresponse()
                self.assertEqual(risposta.status, stato)
                if stato == 400:
                    self.assertIn("non conosce il nome «mai-sentito»", risposta.read().decode())
        self.assertFalse((self.qui / "dati" / "https").exists())  # senza certificato finché non lo si sceglie

        # Con o senza certificato: la prima volta solo dal server, poi anche dalla rete.
        def entrato():
            server.guardia.falliti.clear()
            return entra_con("Quercia-lago-42")[1]

        def in_corso():
            in_funz = in_funzione.leggi(self.qui / "dati")
            return in_funz["https"], in_funz["collegamento"], "https = " + ("yes" if in_funz["https"] else "no") in ini.read_text(encoding="utf-8")
        entra = entrato()
        self.assertFalse(json.loads(chiama("/stato", rete=rete, **{"X-Firma": entra})[1])["cifratura_da_qui"])
        self.assertIn("La prima volta", chiama("/cifratura", {"attiva": True, "riavvia": True}, rete=rete, **{"X-Firma": entra})[1])
        impostazioni.cambia(self.qui, {("server", "collegamento"): f"http://server-ufficio:{self.porta}"})
        self.assertIn(f"https://server-ufficio:{self.porta}/", lavora("cifratura", attiva=True, riavvia=True)[0])
        self.assertEqual(in_corso(), (True, f"https://server-ufficio:{self.porta}", True))
        certificato_in_uso = ssl.get_server_certificate(("127.0.0.1", self.porta))
        self.assertEqual(certificato_in_uso, ssl.get_server_certificate(("127.0.0.1", sua)))  # uno solo sui PC
        self.assertEqual(json.loads(chiama("/stato", rete=rete, cifrato=False, **{"X-Firma": entra})[1])["vai"], "https")  # la pagina aperta
        self.assertEqual(chiama("/", rete=rete, cifrato=False)[0], 302)
        with mock.patch.object(pannello, "PYTHON", self.qui / "manca"):  # senza librerie resta il certificato già pronto
            server.riapri()
        self.assertEqual(chiama("/", rete=rete)[0], 200)
        server.riapri()
        for attiva in (False, True, False):
            self.assertEqual(chiama("/cifratura", {"attiva": attiva, "riavvia": True}, rete=rete, **{"X-Firma": entra}), (200, "{}"))
            while server.lavori.ultimo["esito"] is None:
                time.sleep(0.1)
            self.assertEqual((server.lavori.ultimo["esito"], *in_corso()),
                             ("riuscito", attiva, f"http{'s' * attiva}://server-ufficio:{self.porta}", True))
            for porta in (self.porta, sua):  # lo stesso anche per chi viene rimandato dall'indirizzo di prima
                self.assertEqual(ssl.get_server_certificate(("127.0.0.1", porta)), certificato_in_uso)
            self.assertEqual(server.server.cifrato, attiva)
            self.assertEqual([chiama("/", rete=rete, cifrato=c)[0] for c in (attiva, not attiva)], [200, 302])
        server.riapri()  # riaprendo il pannello, la scelta resta
        self.assertEqual([chiama("/", rete=rete, cifrato=c)[0] for c in (False, True)], [200, 302])
        impostazioni.cambia(self.qui, {("server", "collegamento"): ""})

        # L'ambiente di prova segue le stesse scelte, su una porta sua, e si riavvia insieme all'altro.
        di_prova = self.altra_porta()
        impostazioni.cambia(self.qui, {("prova", "porta"): str(di_prova)})
        self.addCleanup(lambda: pannello.risponde("prova") and server.lavori.ferma("prova"))
        shutil.copytree(settings.BASE_DIR / "processi" / "caratteri", self.qui / "processi" / "caratteri")  # servono ai documenti di esempio
        lavora("avvia", ambiente="prova")

        def da_fuori(porta, tls=False):
            with contextlib.closing((http.client.HTTPSConnection if tls else http.client.HTTPConnection)(
                    "127.0.0.1", porta, timeout=30, **({"context": ssl._create_unverified_context()} if tls else {}))) as c:
                c.request("GET", "/accesso/", headers={"Host": f"server-ufficio:{porta}"})
                return (r := c.getresponse()).status, "Ambiente di prova" in r.read().decode()
        self.assertEqual([da_fuori(self.porta), da_fuori(di_prova)], [(200, False), (200, True)])
        self.assertEqual({(i["indirizzo"], i["prova"]) for i in vista()["apertura"]["indirizzi"]},
                         {(f"http://{n}:{p}/", p == di_prova) for n in ("server-ufficio", "10.1.2.3") for p in (self.porta, di_prova)})
        self.assertEqual(len(server.lavori.controlli["prove_programma"]), 2 * (2 + len(propri)))
        lavora("cifratura", attiva=True, riavvia=True)
        self.assertEqual([da_fuori(self.porta, True), da_fuori(di_prova, True)], [(200, False), (200, True)])
        self.assertEqual(ssl.get_server_certificate(("127.0.0.1", di_prova)), certificato_in_uso)
        vero, scritto = server.lavori.riavvia, ini.read_text(encoding="utf-8")

        def non_parte(quale):
            if quale == "prova" and "indirizzo = 127" in ini.read_text(encoding="utf-8"):
                server.lavori.ferma(quale)
                raise pannello.Errore("non parte")
            vero(quale)
        with mock.patch.object(server.lavori, "riavvia", side_effect=non_parte):  # il primo è già ripartito: torna indietro anche lui
            apertura("fallito", aperto=False)
        self.assertEqual(ini.read_text(encoding="utf-8"), scritto)
        self.assertEqual([info["indirizzo"] for info in pannello.avviati().values()], ["0.0.0.0"] * 2)
        lavora("cifratura", attiva=False, riavvia=True)
        lavora("ferma", ambiente="prova")
        aperto = ini.read_text(encoding="utf-8")
        with mock.patch.object(server.lavori, "riavvia", side_effect=lambda quale: (server.lavori.ferma(quale), self.solleva(pannello.Errore("non parte")))):
            self.assertIn("Rimetto le impostazioni di prima", apertura("fallito", nomi="altro"))
        self.assertEqual((ini.read_text(encoding="utf-8"), vista()["ambienti"]["effettivo"]["stato"]), (aperto, "avviato"))
        self.assertIn("solo da questo computer", apertura(aperto=False))
        self.assertEqual(ini.read_text(encoding="utf-8"), aperto.replace("0.0.0.0", "127.0.0.1"))  # i nomi restano, per la prossima volta
        self.assertEqual(in_funzione.leggi(self.qui / "dati")["indirizzo"], "127.0.0.1")

        # Certificati: quello dell'ente, uno sbagliato, il ritorno al nostro e uno nuovo.
        def certificato(**dati):
            return lavora("certificato", **dati)[0]
        pfx, sbagliato, atteso = self.certificato_ente()
        certificato(azione="carica", certificato=pfx, chiave="", password="segreta")
        self.assertEqual(ssl.get_server_certificate(("127.0.0.1", sua)).strip(), atteso.strip())
        ini = (self.qui / "impostazioni.ini").read_text(encoding="utf-8")
        for file, password, testo in ((pfx, "no", "password"), (sbagliato, "segreta", "non è per un server"), ("eA==", "", "Non riesco ad aprire")):
            self.assertIn(testo, lavora("certificato", "fallito", azione="carica", certificato=file, chiave="", password=password)[0])
        self.assertEqual((self.qui / "impostazioni.ini").read_text(encoding="utf-8"), ini)
        self.assertTrue(server.lavori.controlli["certificato"]["dell_ente"])
        certificato(azione="programma")
        self.assertFalse(server.lavori.controlli["certificato"]["dell_ente"])
        self.assertEqual(len(list((self.qui / "dati" / "certificati").iterdir())), 2)  # i file dell'ente restano
        self.assertEqual(chiama("/certificato", {"azione": "crea", "nomi": "https://server"})[0], 409)
        certificato(azione="crea", nomi="server-ufficio, 10.1.2.3")
        descritto = server.lavori.controlli["certificato"]
        self.assertEqual((descritto["mancano"], descritto["scelti"]), ([], ["server-ufficio", "10.1.2.3"]))
        self.assertIn(descritto["da_installare"].strip(), ssl.get_server_certificate(("127.0.0.1", sua)))

        lavora("disattiva")
        self.assertRaises(OSError, chiama, "/", rete=rete)
        self.assertFalse(pannello.Rete(server.lavori).scelte["attiva"])

        # Porta cambiata con il programma avviato: si riconosce ancora, e lo si dice.
        self.assertIn("da riavviare: programma", self.esegui("porte.py", libera := self.altra_porta(), sua))
        self.assertIn(str(libera), json.loads(chiama("/stato")[1])["ambienti"]["effettivo"]["riavviare"])
        self.assertIn("è avviato", self.esegui("aggiorna.py", self.pacchetto("9.0.0"), esito=1))
        self.assertIn("è avviato", self.esegui("manage.py", "ripristina", "--si", copie[0]["file"], esito=1))
        self.assertEqual(lavora("riavvia", ambiente="effettivo")[1], "avviato")
        self.assertEqual(in_funzione.leggi(self.qui / "dati")["porta"], libera)
        self.esegui("porte.py", self.porta, sua)

        self.assertEqual(lavora("ferma", ambiente="effettivo")[1], "fermo")
        self.assertIsNone(in_funzione.leggi(self.qui / "dati"))
        with socket.create_server(("127.0.0.1", self.porta)):  # un altro programma sulla stessa porta
            self.assertIn("è occupata", lavora("avvia", "fallito", ambiente="effettivo")[0])

    def test_aggiornamenti(self):
        self.esegui("manage.py", "prepara")
        self.sql("INSERT INTO processi_elenco (nome, codice, voci) VALUES ('Sedi', 'sedi', '[\"Bari\"]')")
        self.assertNotIn("Copia", self.esegui("manage.py", "prepara"))  # niente da aggiornare
        prima = (self.qui / "dati" / "archivio.sqlite3").read_bytes()

        # Pacchetti da rifiutare: non cambia niente.
        for zip_, testo in ((self.pacchetto("0.9.0"), "più vecchia"), (self.pacchetto("9.0.0", rovina="myprocessmaker/dati/x"), "non dovrebbe esserci"),
                            (self.pacchetto("9.0.0", rovina="myprocessmaker/../x"), "non dovrebbe esserci"),
                            (self.pacchetto("9.0.0", rovina="info.json"), "copia di sicurezza"), (self.qui / "manage.py", "Non riesco a leggere")):
            self.assertIn(testo, self.esegui("aggiorna.py", zip_, esito=1))
        with socket.create_server(("127.0.0.1", self.porta)):
            self.assertIn("è avviato", self.esegui("aggiorna.py", self.pacchetto("9.0.0"), esito=1))
        self.assertFalse((self.qui / "versioni-precedenti").exists())

        # Versioni difettose, che perdono dati o si interrompono: tornano il programma e i dati di prima.
        for migrazione, testo in (
                ("migrations.RunSQL('DELETE FROM processi_elenco')", "Elenco mancano 1 righe"),
                ("migrations.RunSQL(\"UPDATE processi_elenco SET voci='[]'\")", "Elenco sono cambiati i valori di voci"),
                ("migrations.RemoveField('elenco', 'voci')", "Elenco mancano i dati di voci"),
                ("migrations.DeleteModel('Elenco')", "Manca la tabella"), ("migrations.RunSQL('SELECT boh')", "boh")):
            uscita = self.esegui("aggiorna.py", self.pacchetto("9.0.0", migrazione), esito=1)
            self.assertIn(testo, uscita)
            self.assertIn(f"resta la versione {VERSIONE}", uscita)
            self.assertEqual(self.versione(), VERSIONE)
            self.assertFalse((self.qui / "nuovo.txt").exists())
            self.assertFalse((self.qui / "processi" / "migrations" / "9999_prova.py").exists())
            self.assertEqual((self.qui / "dati" / "archivio.sqlite3").read_bytes(), prima)
            self.esegui("manage.py", "prepara")  # il programma di prima funziona ancora

        # Una versione buona.
        uscita = self.esegui("aggiorna.py", self.pacchetto("9.0.0", "migrations.AddField('elenco', 'nota', models.TextField(default=''))"))
        self.assertIn("non manca niente", uscita)
        self.assertEqual(self.versione(), "9.0.0")
        self.assertEqual(self.sql("SELECT voci, nota FROM processi_elenco"), [('["Bari"]', "")])
        self.assertEqual(self.sql("SELECT numero FROM processi_versione ORDER BY id"), [(VERSIONE,), ("9.0.0",)])
        self.assertIn("già installata", self.esegui("aggiorna.py", self.pacchetto("9.0.0")))

        # Tornare indietro: il programma vecchio non apre i dati nuovi, ma ripristina la copia fatta prima.
        self.assertIn(f"Ho rimesso la versione {VERSIONE}", self.esegui("aggiorna.py", "indietro"))
        self.assertIn("Non c'è una versione precedente", self.esegui("aggiorna.py", "indietro", esito=1))
        self.assertEqual(self.versione(), VERSIONE)
        self.assertIn("versione più recente", self.esegui("manage.py", "prepara", esito=1))
        copia = max((self.qui / "backup").glob("*.zip"))
        self.esegui("manage.py", "ripristina", "--si", copia)
        self.esegui("manage.py", "prepara")
        self.assertEqual(self.sql("SELECT voci FROM processi_elenco"), [('["Bari"]',)])
