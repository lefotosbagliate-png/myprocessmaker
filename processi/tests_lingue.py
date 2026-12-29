"""Le lingue del programma: traduzioni complete, scelta di ognuno, formati, file da importare, pagine di amministrazione."""

import json
import re
import tempfile
import zipfile
from datetime import date
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock

import openpyxl
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.template import engines
from django.core.management import call_command
from django.test import SimpleTestCase, override_settings

from . import backup, formati, formule, lingue
from .management.commands import testi
from .models import AccountPosta, Attivita, Email, Preferenza, Richiesta
from .stampa import valori_richiesta
from .tests import ACQUISTO, ProcessoTestBase

INGLESE = json.loads((lingue.FORNITE / "en.json").read_text(encoding="utf-8"))


class ConLingue:
    """Una cartella dei dati vuota, e una lingua predefinita da cambiare senza toccare impostazioni.ini."""

    def setUp(self):
        super().setUp()
        cartella = tempfile.TemporaryDirectory()
        self.addCleanup(cartella.cleanup)
        self.cartella = Path(cartella.name)
        dati = override_settings(DATI_DIR=self.cartella)
        dati.enable()
        self.addCleanup(dati.disable)
        self.addCleanup(lingue.usa, None)
        lingue.usa(None)

    def predefinita(self, codice):
        finta = mock.patch.object(lingue, "predefinita", lambda cartella=None: codice)
        finta.start()
        self.addCleanup(finta.stop)
        lingue.usa(None)


class TraduzioniTest(ConLingue, SimpleTestCase):
    def test_elenco_dei_testi_aggiornato(self):
        self.assertEqual((lingue.FORNITE / "testi.json").read_text(encoding="utf-8"), testi.scritto(testi.raccogli()),
                         "Dopo aver cambiato un testo avvia «manage.py testi» e traducilo in en.json")

    def test_inglese_completo_e_valido(self):
        tutti = lingue.tutti_i_testi()
        self.assertEqual([x for x in tutti if not INGLESE["testi"].get(x)], [])
        self.assertEqual([x for x in INGLESE["testi"] if x not in tutti], [])
        self.assertEqual([(x, str(d)) for x, y in INGLESE["testi"].items() if (d := lingue.difetto(x, y))], [])
        lingue.controlla_formati(INGLESE["formati"])

    def test_ogni_pagina_si_compila_in_inglese(self):
        inglese = lingue.lingua("en")
        base = Path(__file__).parent / "templates"
        for file in base.rglob("*.html"):
            sorgente = file.read_text(encoding="utf-8")
            with self.subTest(file.name):
                tradotta = lingue.traduci_modello(sorgente, inglese)
                engines["django"].from_string(tradotta)
                # gli stessi pezzi di codice, solo in un altro ordine
                self.assertEqual(*(sorted(re.findall(r"\{%.*?%\}|\{\{.*?\}\}", x)) for x in (sorgente, tradotta)))

    def test_nota_per_chi_traduce(self):
        self.assertEqual(lingue.t("attività¦plurale"), "attività")
        with lingue.in_lingua("en"):
            self.assertEqual((lingue.t("attività"), lingue.t("attività¦plurale")), ("task", "tasks"))

    def test_quello_che_manca_si_legge_in_italiano(self):
        lingue.salva("fr", nome="Français", testi={"Richieste": "Demandes"})
        with lingue.in_lingua("fr"):
            self.assertEqual((lingue.t("Richieste"), lingue.t("Tabelle")), ("Demandes", "Tabelle"))

    def test_una_traduzione_non_esegue_codice(self):
        lingue.salva("fr", nome="Français", testi={"Richieste": 'x" onclick="y'})
        uscita = lingue.traduci_modello('<p>Richieste</p><a title="Richieste">1</a>', lingue.lingua("fr"))
        self.assertNotIn('" onclick="', uscita.split("<a")[1])
        for cattiva in ("<script>x</script>", "{{ settings }}", "{% load x %}", "<b>x</b>"):
            self.assertIsNotNone(lingue.difetto("Richieste", cattiva))
        self.assertIsNotNone(lingue.difetto("Mancano {n} file", "{x} files"))
        self.assertIsNotNone(lingue.difetto("<1>a</1> <2>b</2>", "<1>a <2>b</1></2>"))


class FormatiDelleLingueTest(ConLingue, SimpleTestCase):
    def test_importi(self):
        with lingue.in_lingua("en"):
            self.assertEqual(formati.scrivi_importo(123456), "1,234.56")
            self.assertEqual(formati.con_valuta(-123456), "-€1,234.56")
            for scritto, atteso in {"1,234.56": 123456, "1234.5": 123450, "5,000": 500000, "12,50": 1250}.items():
                self.assertEqual(formati.leggi_importo(scritto), atteso, scritto)
            for ambiguo in ("1.234,56", "1.234"):
                with self.assertRaises(ValueError):
                    formati.leggi_importo(ambiguo)
            # Un modulo mostrato in italiano si legge in italiano, anche se nel frattempo la lingua è cambiata.
            with lingue.scritto_in("it"):
                self.assertEqual(formati.leggi_importo("1.234,56"), 123456)

    def test_date_e_unita(self):
        giorno = date(2026, 3, 1)
        self.assertEqual((formati.giorno(giorno), lingue.unita("giorni", 1), lingue.unita("giorni", 3)), ("1 marzo 2026", "giorno", "giorni"))
        with lingue.in_lingua("en"):
            self.assertEqual((formati.giorno(giorno), lingue.unita("giorni", 1), lingue.unita("giorni", 3)), ("1 March 2026", "day", "days"))
        lingue.salva("en", formati={**lingue.lingua("en").formati, "valuta": "$", "data_breve": "m/d/Y", "unita": {"ettari": "hectare|hectares"}})
        with lingue.in_lingua("en"):
            self.assertEqual((formati.con_valuta(100), formati.breve(giorno), lingue.unita("ettari", 2)), ("$1.00", "03/01/2026", "hectares"))
        self.assertEqual(formati.con_valuta(100), "1,00 €")

    def test_formati_sbagliati(self):
        for sbagliato in ({"decimali": ".", "migliaia": "."}, {"data_breve": "d/m"}, {"data_breve": "d/m/Y {x}"}, {"valuta": "<b>"}, {"valuta": "1"},
                          {"unita": {"Km": "km"}}, {"unita": {"km": "<b>"}}, {"altro": 1}, {"valuta_prima": "si"}, []):
            with self.assertRaises(lingue.LinguaNonValida, msg=sbagliato):
                lingue.controlla_formati(sbagliato)


class FileDiLinguaTest(ConLingue, SimpleTestCase):
    def file(self, **cambi):
        return json.dumps({"programma": "MyProcessMaker", "tipo": "lingua", "codice": "fr", "nome": "Français", "testi": {}, **cambi}).encode()

    def test_esporta_traduci_importa(self):
        lingue.salva("fr", nome="Français", attiva=False)
        dati = lingue.da_esportare(lingue.lingua("fr"))
        self.assertEqual(set(dati["testi"]), set(lingue.tutti_i_testi()))
        dati["testi"].update({"Richieste": "Demandes", "Mancano {mancano} testi": "manca il segno", "Mai visto": "x"})
        lingua, buoni, scartati, estranei = lingue.importa(json.dumps(dati).encode("utf-8-sig"))
        self.assertEqual((lingua.testi, buoni, len(scartati), estranei, lingua.attiva), ({"Richieste": "Demandes"}, 1, 1, 1, False))
        # Un file con pochi testi non toglie quelli già tradotti, e il file di prima resta da parte.
        lingue.importa(self.file(testi={"Tabelle": "Tableaux"}))
        self.assertEqual(lingue.lingua("fr").testi, {"Richieste": "Demandes", "Tabelle": "Tableaux"})
        self.assertTrue(list((self.cartella / "lingue").glob("fr-fino-al-*.json")))
        self.assertEqual([x.codice for x in lingue.tutte()], ["it", "en", "fr"])

    def test_file_sbagliati(self):
        for contenuto in (b"", b"\xff\xfe", b"[]", b"{}", b"[" * 100000, self.file(codice="../x"), self.file(codice="testi"), self.file(codice=3), self.file(testi=[]),
                          self.file(nome="<b>"), self.file(formati={"valuta": ""}), self.file(formati=3)):
            with self.assertRaises(lingue.LinguaNonValida, msg=contenuto[:60]):
                lingue.importa(contenuto)
        self.assertFalse((self.cartella / "lingue").exists())

    def test_si_scrive_solo_quello_che_cambia(self):
        lingue.salva("en", testi={"Richieste": "Cases", "Tabelle": INGLESE["testi"]["Tabelle"]})
        scritto = json.loads((self.cartella / "lingue" / "en.json").read_text(encoding="utf-8"))
        self.assertEqual((scritto["testi"], scritto["formati"]), ({"Richieste": "Cases"}, {}))
        self.assertEqual((lingue.lingua("en").testi["Richieste"], lingue.lingua("en").testi["Tabelle"]), ("Cases", "Tables"))
        lingue.salva("en", testi={"Richieste": ""})
        self.assertEqual(lingue.lingua("en").testi["Richieste"], "Requests")

    def test_un_file_rovinato_non_ferma_il_programma(self):
        (self.cartella / "lingue").mkdir()
        (self.cartella / "lingue" / "en.json").write_text("{rotto", encoding="utf-8")
        self.assertEqual(lingue.lingua("en").testi["Richieste"], "Requests")
        with self.assertRaises(lingue.LinguaNonValida):
            lingue.salva("it", attiva=False)


class SceltaTest(ConLingue, ProcessoTestBase):
    def scegli(self, codice, dopo="/"):
        return self.client.post("/lingua/", {"lingua": codice, "next": dopo})

    def test_ognuno_la_sua(self):
        self.entra("anna")
        self.assertContains(self.client.get("/richieste/"), "Richieste")
        self.assertRedirects(self.scegli("en", "/richieste/"), "/richieste/")
        pagina = self.client.get("/richieste/")
        self.assertContains(pagina, '<html lang="en"')
        self.assertContains(pagina, "No requests found.")
        self.assertNotContains(pagina, "Nessuna richiesta")
        self.assertEqual(pagina.headers["Content-Language"], "en")
        # Le procedure restano come le ha scritte chi le ha disegnate.
        self.assertContains(self.client.get("/richieste/nuova/"), "Richiesta di acquisto")
        self.entra("bruno")
        self.assertContains(self.client.get("/richieste/"), '<html lang="it"')

    def test_prima_dell_accesso(self):
        self.scegli("en", "/accesso/")
        self.assertContains(self.client.get("/accesso/"), "Sign in")
        self.client.post("/accesso/", {"username": "anna", "password": "x"})
        self.assertEqual(Preferenza.objects.get(utente__username="anna").lingua, "en")

    def test_scelte_non_valide(self):
        self.entra("anna")
        self.assertEqual(self.scegli("xx").status_code, 400)
        self.assertEqual(self.scegli("en", "https://altrove.example/").headers["Location"], "/")
        lingue.salva("fr", nome="Français", attiva=False)
        self.assertEqual(self.scegli("fr").status_code, 400)

    def test_lingua_predefinita(self):
        self.predefinita("en")
        self.assertContains(self.client.get("/accesso/"), "Sign in")
        self.entra("anna")
        self.assertContains(self.client.get("/"), '<html lang="en"')
        self.scegli("it")
        self.assertContains(self.client.get("/"), '<html lang="it"')

    def test_esempi_con_un_altra_lingua_predefinita(self):
        self.predefinita("en")
        with override_settings(PROVA=True):
            call_command("prepara", stdout=StringIO(), senza_amministratore=True)
            uscita = StringIO()
            call_command("dati_prova", stdout=uscita, stderr=uscita)
        self.assertEqual(Richiesta.objects.count(), 14, uscita.getvalue())
        self.assertIn(620000, [r.dati.get("importo_cent") for r in Richiesta.objects.all()])

    def test_tutte_le_pagine_in_inglese(self):
        richiesta = self.nuova("anna")
        self.entra("admin")
        self.scegli("en")
        for indirizzo in ("/", "/richieste/", "/richieste/nuova/", f"/richieste/{richiesta.pk}/", "/tabelle/", "/progettazione/", "/aiuto/", "/amministrazione/",
                          "/amministrazione/lingue/", "/amministrazione/lingue/en/", "/amministrazione/lingue/en/formati/", "/amministrazione/processi/attivita/",
                          "/amministrazione/processi/processo/", f"/amministrazione/processi/processo/{self.processo.pk}/change/", "/amministrazione/processi/accountposta/add/", "/password/"):
            with self.subTest(indirizzo):
                self.assertContains(self.client.get(indirizzo), 'lang="en"')
        catalogo = self.client.get("/lingua/en.js").content.decode()
        self.assertIn('"Chiudi": "Close"', catalogo)

    def test_importi_nella_lingua_del_modulo(self):
        self.entra("anna")
        self.scegli("en")
        dati = {**ACQUISTO, "importo_cent": "1,200.50"}
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        attivita = Attivita.objects.get(assegnata_a__username="anna", completata_il=None)
        pagina = self.client.get(f"/attivita/{attivita.pk}/")
        self.assertContains(pagina, 'name="_lingua" value="en"')
        self.scegli("it")  # in un'altra scheda, mentre il modulo inglese è ancora aperto
        self.client.post(f"/attivita/{attivita.pk}/", {**dati, "_lingua": "en"})
        self.assertEqual(Richiesta.objects.get().dati["importo_cent"], 120050)

    def test_documenti_e_calcoli_nella_lingua_predefinita(self):
        """Quello che resta scritto non dipende da chi preme il pulsante."""
        voci = {"p": {"nome": "p", "etichetta": "p", "tipo": "importo"}, "g": {"nome": "g", "etichetta": "g", "tipo": "data"}}
        voce = {"nome": "x", "etichetta": "X", "tipo": "testo", "formula": 'p + " " + g'}
        richiesta = self.nuova("anna")
        with lingue.in_lingua("en"):
            self.assertEqual(formule.calcola(voce, voci, {"p": 123456, "g": "2026-03-01"}), "1.234,56 € 01/03/2026")
            self.assertEqual(formule.calcola({**voce, "tipo": "numero", "formula": "1,5 * 2"}, voci, {}), 3)
        self.assertEqual(Richiesta.objects.get(pk=richiesta.pk).dati["importo_cent"], 120000)

    def test_documenti_ed_email_nella_lingua_predefinita(self):
        def testo(*pezzi):
            return {"type": "doc", "content": [{"type": "paragraph", "content": list(pezzi)}]}
        self.processo.moduli = {**self.processo.moduli, "documenti": [], "email": [{
            "nome": "avviso", "titolo": "Avviso", "quando": "attivata", "attivita": "verifica_copertura", "a": ["capo@ente.it"], "oggetto": testo({"type": "text", "text": "Prova"}),
            "contenuto": testo({"type": "campo", "attrs": {"chiave": "campo:importo_cent"}})}]}
        self.processo.save()
        AccountPosta.objects.create(nome="Ufficio", indirizzo="ufficio@ente.it", smtp_server="posta.interna", predefinito=True)
        self.entra("anna")
        self.scegli("en")
        self.nuova("anna", _lingua="it")
        self.assertIn("1.200,00 €", Email.objects.get().testo)
        richiesta = Richiesta.objects.get()
        with lingue.in_lingua("en"):
            self.assertEqual(valori_richiesta(richiesta, richiesta.dati)["campo:importo_cent"], "€1,200.00")

    def test_unita_di_misura(self):
        moduli = json.loads(json.dumps(self.processo.moduli))
        next(c for c in moduli["attivita"]["compila"]["campi"] if c["nome"] == "quantita")["unita"] = "pezzi"
        self.processo.moduli = moduli
        self.processo.save()
        richiesta = self.nuova("anna")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "4 pezzi")
        self.scegli("en")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "4 pieces")
        self.assertEqual(Richiesta.objects.get().dati["quantita"], 4)

    def test_le_lingue_sono_nelle_copie(self):
        lingue.salva("fr", nome="Français", testi={"Richieste": "Demandes"})
        with tempfile.TemporaryDirectory() as cartella, override_settings(PROVA=True):
            with zipfile.ZipFile(backup.crea(cartella)) as copia:
                self.assertIn("Demandes", copia.read("file/lingue/fr.json").decode())

    def test_excel(self):
        self.nuova("anna")
        self.entra("admin")
        self.scegli("en")
        risposta = self.client.get(f"/tabelle/esporta/?processo={self.processo.pk}")
        foglio = openpyxl.load_workbook(BytesIO(risposta.content)).active
        self.assertEqual(foglio.title, "Requests")


class AmministrazioneLingueTest(ConLingue, ProcessoTestBase):
    def test_solo_l_amministratore(self):
        User.objects.filter(username="carla").update(is_staff=True)
        for nome, atteso in (("carla", 403), ("anna", 403), ("admin", 200)):
            self.entra(nome)
            self.assertEqual(self.client.get("/amministrazione/lingue/").status_code, atteso, nome)
        self.client.logout()
        self.assertEqual(self.client.get("/amministrazione/lingue/").status_code, 302)

    def test_editor(self):
        self.entra("admin")
        pagina = self.client.get("/amministrazione/lingue/en/?cerca=Nessuna richiesta trovata")
        voce = next(v for v in pagina.context["voci"] if v["originale"] == "Nessuna richiesta trovata.")
        self.assertEqual(voce["traduzione"], "No requests found.")
        campo = f"testo-{voce['chiave']}"
        self.client.post("/amministrazione/lingue/en/", {campo: "Nothing here."})
        self.assertEqual(lingue.lingua("en").testi["Nessuna richiesta trovata."], "Nothing here.")
        self.assertContains(self.client.get("/amministrazione/lingue/en/?mostra=modificati"), "Nothing here.")
        risposta = self.client.post("/amministrazione/lingue/en/", {campo: "<script>"})
        self.assertContains(risposta, "&lt;script&gt;")
        self.assertEqual(lingue.lingua("en").testi["Nessuna richiesta trovata."], "Nothing here.")
        self.client.post("/amministrazione/lingue/en/", {campo: ""})
        self.assertEqual(lingue.lingua("en").testi["Nessuna richiesta trovata."], "No requests found.")
        # Anche l'italiano si può correggere.
        self.client.post("/amministrazione/lingue/it/", {campo: "Qui non c'è niente."})
        self.assertContains(self.client.get("/richieste/?cerca=zzz"), "Qui non c'è niente.")

    def test_nuova_importa_esporta_attiva(self):
        self.entra("admin")
        self.client.post("/amministrazione/lingue/nuova/", {"codice": "FR", "nome": "Français"})
        self.assertNotContains(self.client.get("/"), "Français")
        dati = json.loads(self.client.get("/amministrazione/lingue/fr/esporta/").content)
        dati["testi"]["Richieste"] = "Demandes"
        self.client.post("/amministrazione/lingue/importa/", {"file": SimpleUploadedFile("fr.json", json.dumps(dati).encode())})
        self.assertContains(self.client.get("/amministrazione/lingue/fr/?mostra=mancanti&cerca=Tabelle"), "Tabelle")
        self.client.post("/amministrazione/lingue/fr/attiva/", {"attiva": "1"})
        self.client.post("/lingua/", {"lingua": "fr", "next": "/"})
        self.assertContains(self.client.get("/richieste/"), "Demandes")
        self.client.post("/amministrazione/lingue/fr/attiva/", {"attiva": "0"})
        self.assertContains(self.client.get("/richieste/"), "Richieste")
        self.client.post("/amministrazione/lingue/importa/", {"file": SimpleUploadedFile("x.json", b"no")})
        self.client.post("/amministrazione/lingue/importa/")
        self.assertEqual(self.client.get("/amministrazione/lingue/xx/").status_code, 404)

    def test_formati(self):
        self.entra("admin")
        indirizzo = "/amministrazione/lingue/en/formati/"
        dati = {**self.client.get(indirizzo).context["modulo"].initial, "nome": "English (US)", "valuta": "$", "valuta_prima": "on", "data_breve": "m/d/Y"}
        dati.pop("mesi_minuscoli")
        self.assertRedirects(self.client.post(indirizzo, dati), indirizzo)
        en = lingue.lingua("en")
        self.assertEqual((en.nome, en.formati["valuta"], en.formati["data_breve"], en.formati["unita"]["giorni"]), ("English (US)", "$", "m/d/Y", "day|days"))
        self.assertEqual(self.client.post(indirizzo, {**dati, "migliaia": "."}).status_code, 200)
        self.assertEqual(self.client.post(indirizzo, {**dati, "unita": "km"}).status_code, 200)
