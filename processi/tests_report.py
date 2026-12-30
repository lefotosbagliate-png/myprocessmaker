"""«Report e stampe»: chi vede che cosa, i filtri e quello che finisce nei PDF."""

import copy
from datetime import timedelta
from io import BytesIO
from unittest import mock

from django.contrib.auth.models import Group, Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from pypdf import PdfReader, PdfWriter

from . import motore, report
from .foglio import Foglio
from .models import Allegato, Attivita, Intervento, Preferenza, Richiesta
from .stampa import crea_pdf
from .tests import MODULI, ProcessoTestBase
from .tests_immagini import DOCUMENTO, figura

ALLEGATI = {"nome": "altri_file", "etichetta": "Altri file", "tipo": "allegati"}
RIGHE = {"nome": "righe", "etichetta": "Articoli", "tipo": "tabella", "colonne": [
    {"nome": "cosa", "etichetta": "Cosa", "tipo": "testo"}, {"nome": "costo", "etichetta": "Costo", "tipo": "importo", "totale": True}]}
GESTIONE = ("tempi", "ferme", "carico", "procedura", "interventi", "persone")
TUTTO = "&".join(f"{n}=on" for n in ("disegno", "storico", "dettagli", "immagini", "email", "documenti", "allegati"))


def pdf_di_prova(testo="Preventivo allegato"):
    return crea_pdf({"titolo": "Prova", "contenuto": {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": testo}]}]}}, {})


class ReportTest(ProcessoTestBase):
    def setUp(self):
        super().setUp()
        self.processo.moduli = copy.deepcopy(MODULI)
        self.processo.moduli["attivita"]["compila"]["campi"] += [DOCUMENTO | {"obbligatorio": False}, ALLEGATI, RIGHE]
        self.processo.save()

    def richiesta(self, titolo="Sedie", nome="anna", **dati):
        return self.nuova(nome, oggetto=titolo, documento=figura("carta.png"), altri_file=[
            SimpleUploadedFile("preventivo.pdf", pdf_di_prova()), figura("foto.jpg", "JPEG"), SimpleUploadedFile("nota.txt", b"ciao")],
            **{"righe-riga": ["0", "1"], "righe-0-cosa": "Sedia <b>rossa</b> & blu", "righe-0-costo": "10,00", "righe-1-cosa": "Tavolo", "righe-1-costo": "5,50"}, **dati)

    def chiusa(self, titolo="Sedie"):
        richiesta = self.richiesta(titolo)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "franco", "decisione", esito="approva")
        self.chiudi(richiesta)
        return richiesta

    def pdf(self, nome, codice, domanda=""):
        self.entra(nome)
        risposta = self.client.get(f"/report/{codice}/pdf/?{domanda}")
        self.assertEqual(risposta.status_code, 200, risposta.content[:300])
        self.assertEqual((risposta["Content-Type"], risposta["Cache-Control"], risposta["X-Frame-Options"]), ("application/pdf", "private, no-store", "SAMEORIGIN"))
        return PdfReader(BytesIO(risposta.content))

    def leggi(self, *args):
        return " ".join(" ".join(p.extract_text() for p in self.pdf(*args).pages).split())

    def test_chi_vede_che_cosa(self):
        self.entra("anna")
        pagina = self.client.get("/report/")
        self.assertContains(pagina, "Fascicolo di una richiesta")
        self.assertNotContains(pagina, "Carico di lavoro")
        for codice in GESTIONE:
            for coda in ("", "pdf/"):
                self.assertEqual(self.client.get(f"/report/{codice}/{coda}").status_code, 403, codice)
        self.assertEqual(self.client.get("/report/inventato/").status_code, 404)
        self.entra("admin")
        self.assertContains(self.client.get("/report/"), "Carico di lavoro")
        self.client.logout()
        for indirizzo in ("/report/", "/report/elenco/", "/report/elenco/pdf/", "/tabelle/pdf/"):
            self.assertEqual(self.client.get(indirizzo).status_code, 302)

    def test_chi_progetta_stampa_la_scheda_delle_procedure(self):
        User.objects.get(username="zoe").user_permissions.add(Permission.objects.get(codename="change_processo"))
        testo = self.leggi("zoe", "procedura", f"processo={self.processo.pk}")
        for atteso in ("Verifica la copertura", "Gruppo «Ragioneria»", "Non può svolgerla chi ha avviato la richiesta.", "Importo stimato", "Colonne: Cosa, Costo", "5.000,00 €", "Ordine di acquisto"):
            self.assertIn(atteso, testo)
        self.assertEqual(self.client.get("/report/carico/").status_code, 403)

    def test_tutte_si_creano_anche_senza_dati(self):
        for _, voci in report.CATALOGO:
            for voce in voci:
                with self.subTest(voce.codice):
                    self.entra("admin")
                    pagina = self.client.get(f"/report/{voce.codice}/")
                    if voce.codice in ("fascicolo", "procedura"):
                        self.assertContains(pagina, "Completa le scelte")
                        self.assertNotContains(pagina, "errorlist")
                        continue
                    self.assertContains(pagina, "<iframe")
                    self.assertGreaterEqual(len(self.pdf("admin", voce.codice).pages), 1)

    def test_fascicolo(self):
        richiesta = self.chiusa()
        letto = self.pdf("anna", "fascicolo", f"richiesta={richiesta.pk}&f=1&{TUTTO}")
        testo = " ".join(" ".join(p.extract_text() for p in letto.pages).split())
        for atteso in ("Sedie", "Chiusa", "1.200,00 €", "Sedia <b>rossa</b> & blu", "15,50 €", "Decide sulla richiesta", "nota.txt", "Preventivo allegato", "In fondo, 1 pagina", "Dati inseriti in «Verifica la copertura»", "Pagina 1 di"):
            self.assertIn(atteso, testo)
        self.assertGreaterEqual(sum(len(p.images) for p in letto.pages), 2)
        self.assertIn("preventivo.pdf", [getattr(v, "title", "") for v in letto.outline])
        solo = self.leggi("anna", "fascicolo", f"richiesta={richiesta.pk}&f=1")
        self.assertNotIn("Preventivo allegato", solo)
        self.assertNotIn("Storico", solo)
        self.assertIn("Solo elencato", solo)

    def test_fascicolo_solo_di_cio_che_si_puo_aprire(self):
        richiesta = self.richiesta("Segreta")
        self.entra("zoe")
        for domanda in (f"richiesta={richiesta.pk}", "richiesta=99999", "richiesta=abc", "richiesta=-1", "richiesta=99999999999999999999999"):
            risposta = self.client.get(f"/report/fascicolo/pdf/?{domanda}")
            self.assertEqual(risposta.status_code, 400)
            self.assertNotIn("Segreta", risposta.content.decode())
        self.assertNotContains(self.client.get("/report/fascicolo/"), "Segreta")
        self.assertContains(self.client.get(f"/report/fascicolo/?richiesta={richiesta.pk}"), "oppure non puoi aprirla")
        for codice in ("elenco", "riepilogo", "attivita"):
            self.assertNotIn("Segreta", self.leggi("zoe", codice))

    def test_file_che_non_si_leggono(self):
        richiesta = self.richiesta()
        protetto = PdfWriter(clone_from=BytesIO(pdf_di_prova()))
        protetto.encrypt("segreta")
        chiuso = BytesIO()
        protetto.write(chiuso)
        rovinati = {"preventivo.pdf": chiuso.getvalue(), "carta.png": b"non sono un'immagine", "foto.jpg": b""}
        for allegato in Allegato.objects.filter(nome__in=rovinati):
            with open(allegato.file.path, "wb") as file:
                file.write(rovinati[allegato.nome])
        testo = self.leggi("anna", "fascicolo", f"richiesta={richiesta.pk}&f=1&{TUTTO}")
        self.assertIn("Non unito: il PDF è protetto o non si legge", testo)
        self.assertEqual(testo.count("L'immagine non si legge"), 2)
        percorso = Allegato.objects.get(nome="preventivo.pdf").file.path
        for contenuto in (b"%PDF-1.4 rotto", b"", pdf_di_prova()[:900]):
            with open(percorso, "wb") as file:
                file.write(contenuto)
            self.assertIn("Non unito", self.leggi("anna", "fascicolo", f"richiesta={richiesta.pk}&f=1&{TUTTO}"))
        with mock.patch("django.db.models.fields.files.FieldFile.size", new_callable=mock.PropertyMock, side_effect=FileNotFoundError):
            self.assertIn("il file non si trova", self.leggi("anna", "fascicolo", f"richiesta={richiesta.pk}&f=1&{TUTTO}"))
        with mock.patch.object(report, "MASSIMO_DA_UNIRE", 10):
            self.assertIn("sarebbe troppo grande", self.leggi("anna", "fascicolo", f"richiesta={richiesta.pk}&f=1&{TUTTO}"))

    def test_interventi(self):
        richiesta = self.richiesta()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        admin = User.objects.get(username="admin")
        fatta = richiesta.attivita.get(codice="compila")
        motore.cambia_allegati(fatta, admin, [("altri_file", SimpleUploadedFile("nuovo.txt", b"x"))],
                               togli=[Allegato.objects.get(nome="nota.txt").pk], motivo="File sbagliato")
        motore.riporta(richiesta.attivita.get(codice="verifica_copertura"), admin, "Da ricontrollare")
        aperta = self.aperta(richiesta)
        motore.riassegna(aperta, admin, User.objects.get(username="anna"), True)
        testo = self.leggi("admin", "interventi")
        for atteso in ("Da ricontrollare", "File sbagliato", "Aggiunto il file nuovo.txt", "Riportata a «Verifica la copertura»", "Attività affidate"):
            self.assertIn(atteso, testo)
        fascicolo = self.leggi("anna", "fascicolo", f"richiesta={richiesta.pk}&f=1&{TUTTO}")
        self.assertIn("Non vale più", fascicolo)
        self.assertIn("nuovo.txt", fascicolo)
        self.assertIn("Adesso è a: Verifica la copertura", fascicolo)
        self.assertIn("Nessun intervento in questo periodo", self.leggi("admin", "interventi", "f=1&dal=2001-01-01&al=2001-12-31"))
        self.assertEqual(Intervento.objects.count(), 2)

    def test_filtri_dell_elenco(self):
        self.richiesta("Sedie girevoli")
        self.chiusa("Tavoli")
        self.richiesta("Lampade", "carla")
        self.assertIn("Richieste (3)", self.leggi("admin", "elenco"))
        for domanda, trovata in (("stato=conclusa", "Tavoli"), ("cerca=sedie", "Sedie girevoli"), ("stato=in_corso&cerca=lam", "Lampade")):
            testo = self.leggi("admin", "elenco", domanda)
            self.assertIn("Richieste (1)", testo)
            self.assertIn(trovata, testo)
        self.assertIn("Lampade", self.leggi("carla", "elenco", "f=1&mie=on"))
        self.assertIn("Richieste (1)", self.leggi("carla", "elenco", "f=1&mie=on"))
        self.assertIn("Nessuna richiesta", self.leggi("admin", "elenco", "al=2001-01-01"))
        with mock.patch.object(report, "MASSIME_RIGHE", 2):
            testo = self.leggi("admin", "elenco")
            self.assertIn("Le righe sono 3: qui ci sono le prime 2", testo)
            self.assertNotIn("Sedie girevoli", testo)

    def test_filtri_sbagliati(self):
        self.entra("admin")
        for codice, domanda in (("elenco", "dal=2027-02-01&al=2027-01-01"), ("elenco", "dal=domani"), ("elenco", "processo=999"), ("elenco", "stato=boh"), ("ferme", "giorni=-1"), ("ferme", "f=1&giorni=")):
            pagina = self.client.get(f"/report/{codice}/?{domanda}")
            self.assertContains(pagina, "errorlist")
            self.assertNotContains(pagina, "<iframe")
            risposta = self.client.get(f"/report/{codice}/pdf/?{domanda}")
            self.assertEqual((risposta.status_code, risposta["Content-Type"][:10]), (400, "text/plain"))

    def test_le_procedure_altrui_non_si_rivelano(self):
        self.richiesta()
        self.entra("zoe")
        self.assertNotContains(self.client.get("/report/elenco/"), "Richiesta di acquisto")
        self.assertEqual(self.client.get(f"/report/elenco/pdf/?processo={self.processo.pk}").status_code, 400)
        self.assertNotContains(self.client.get("/report/attivita/"), 'name="persona"')
        self.assertIn("Attività di zoe", self.leggi("zoe", "attivita", f"persona={User.objects.get(username='bruno').pk}"))

    def test_attivita_e_carico(self):
        richiesta = self.richiesta("Vecchia")
        Attivita.objects.aperte().update(creata=timezone.now() - timedelta(days=20))
        testo = self.leggi("admin", "ferme")
        self.assertIn("Vecchia", testo)
        self.assertIn("20 giorni", testo)
        self.assertIn("Nessuna attività ferma", self.leggi("admin", "ferme", "giorni=20"))
        bruno = User.objects.get(username="bruno")
        self.assertIn("Verifica la copertura", self.leggi("admin", "attivita", f"persona={bruno.pk}"))
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertIn("20 giorni", self.leggi("admin", "tempi"))
        self.assertIn("Ragioneria 1 0 0 1", self.leggi("admin", "carico"))
        bruno.is_active = False
        bruno.save()
        self.assertIn("bruno (non attivo)", self.leggi("admin", "carico"))

    def test_da_assegnare(self):
        self.richiesta("Orfana")
        Group.objects.get(name="Ragioneria").user_set.clear()
        self.assertIn("Orfana", self.leggi("admin", "ferme"))

    def test_riepilogo(self):
        self.chiusa()
        self.richiesta("Altra")
        testo = self.leggi("admin", "riepilogo")
        self.assertIn("Richiesta di acquisto 2 1 1", testo)
        Richiesta.objects.update(creata=timezone.now() - timedelta(days=900))
        self.assertIn("Avviate 0", self.leggi("admin", "riepilogo").replace("nel periodo", ""))
        self.assertIn(str(timezone.localdate().year - 2), self.leggi("admin", "riepilogo", "f=1"))  # tutto il tempo: una colonna per anno

    def test_serie_dei_mesi(self):
        def momento(anno, mese):
            return timezone.now().replace(year=anno, month=mese, day=15)
        self.assertEqual(report._serie([], {}), [])
        serie = report._serie([momento(2025, 11), momento(2026, 1), momento(2026, 1)], {})
        self.assertEqual(serie, [("nov 25", 1), ("dic", 0), ("gen 26", 2)])
        self.assertEqual(report._serie([momento(2020, 1)], [momento(2023, 1)], {}), [("2020", [1, 0]), ("2021", [0, 0]), ("2022", [0, 0]), ("2023", [0, 1])])

    def test_durate(self):
        for secondi, attesa in ((0, "0 minuti"), (60, "1 minuto"), (3600, "1 ora"), (47 * 3600, "47 ore"), (3.5 * 86400, "3,5 giorni"), (30.4 * 86400, "30 giorni")):
            self.assertEqual(report.durata(timedelta(seconds=secondi)), attesa)

    def test_persone(self):
        User.objects.create_user("vecchio", is_active=False, first_name="Ugo", last_name="Vecchi")
        self.assertNotIn("Ugo Vecchi", self.leggi("admin", "persone"))
        self.assertIn("Ugo Vecchi", self.leggi("admin", "persone", "f=1&inattivi=on"))
        gruppo = Group.objects.get(name="Ragioneria")
        self.assertNotIn("elena", self.leggi("admin", "persone", f"gruppo={gruppo.pk}"))

    def test_tabelle_in_pdf(self):
        self.richiesta("Sedie girevoli")
        self.entra("anna")
        self.assertContains(self.client.get("/tabelle/"), "/tabelle/pdf/?")
        for vista in ("richieste", "attivita", "compila"):
            campi = "&".join(f"campo={c}" for c in ("r:numero", "r:titolo", "c:importo_cent", "c:righe"))
            risposta = self.client.get(f"/tabelle/pdf/?processo={self.processo.pk}&vista={vista}&per={self.processo.pk}:{vista}&{campi}")
            testo = PdfReader(BytesIO(risposta.content)).pages[0].extract_text()
            self.assertIn("1.200,00 €", testo)
        self.client.force_login(User.objects.get(username="zoe"))
        self.assertContains(self.client.get("/tabelle/pdf/"), "ancora nessuna richiesta che puoi vedere")
        with mock.patch.object(report, "MASSIME_COLONNE", 2):
            self.entra("anna")
            self.assertIn("qui ci sono i primi 2", PdfReader(BytesIO(self.client.get("/tabelle/pdf/").content)).pages[0].extract_text().replace("\n", " "))

    def test_scaricare(self):
        self.entra("admin")
        self.assertTrue(self.client.get("/report/elenco/pdf/").headers["Content-Disposition"].startswith("inline"))
        self.assertIn("attachment", self.client.get("/report/elenco/pdf/?scarica").headers["Content-Disposition"])

    def test_in_inglese(self):
        richiesta = self.chiusa()
        Preferenza.objects.create(utente=User.objects.get(username="admin"), lingua="en")
        testo = self.leggi("admin", "fascicolo", f"richiesta={richiesta.pk}")
        self.assertIn("Page 1 of", testo)
        self.assertIn("€1,200.00", testo)
        self.assertNotIn("Storico", testo)

    def test_testi_lunghi_e_caratteri_strani(self):
        lunga = "parolalunghissima" * 30
        richiesta = self.richiesta("Ω & <script> " + "x" * 150)
        richiesta.refresh_from_db()
        richiesta.dati["motivazione"] = (lunga + "\n\x07riga <b> & fine\n") * 60
        richiesta.save()
        self.assertGreater(len(self.pdf("anna", "fascicolo", f"richiesta={richiesta.pk}&f=1&{TUTTO}").pages), 3)
        self.leggi("anna", "elenco")
        self.entra("anna")
        self.assertEqual(self.client.get("/tabelle/pdf/").status_code, 200)

    def test_molte_righe(self):
        foglio = Foglio("Prova", User.objects.get(username="anna"))
        foglio.sezione("Righe")
        foglio.tabella([("N.", True), "Testo"], [[i, "riga"] for i in range(600)], totali=["", "fine"])
        letto = PdfReader(BytesIO(foglio.crea()))
        self.assertGreater(len(letto.pages), 10)
        self.assertTrue(all("Testo" in p.extract_text() for p in letto.pages))  # l'intestazione si ripete
