"""I moduli pubblicati dopo l'avvio valgono anche per le richieste in corso, nei passi non ancora completati."""

import copy

from django.core.files.uploadedfile import SimpleUploadedFile

from . import motore
from .models import Allegato, Attivita, Richiesta
from .tests import ACQUISTO, BPMN, MODULI, OFFERTA, ORDINE, ProcessoTestBase

NOTA = {"nome": "nota_nuova", "etichetta": "Nota aggiunta dopo", "tipo": "testo"}


class ModuliAggiornatiTest(ProcessoTestBase):
    def pubblica(self, cambia, bpmn=BPMN):
        """`cambia` riceve le schede pubblicate adesso e le modifica."""
        moduli = copy.deepcopy(self.processo.moduli)
        cambia(moduli["attivita"], moduli) if cambia.__code__.co_argcount == 2 else cambia(moduli["attivita"])
        self.processo.moduli, self.processo.bpmn = moduli, bpmn
        self.processo.save()

    def aggiungi(self, codice, campo=NOTA, **scheda):
        def cambia(schede):
            schede.setdefault(codice, {"campi": []}).setdefault("campi", []).append(campo)
            schede[codice].update(scheda)
        self.pubblica(cambia)

    def togli(self, codice, nome):
        def cambia(schede, moduli):
            schede[codice]["campi"] = [c for c in schede[codice]["campi"] if c["nome"] != nome]
            moduli["documenti"] = []  # quelli di esempio citano i campi tolti
        self.pubblica(cambia)

    def modulo(self, richiesta, nome, dati=None):
        """La pagina dell'attività aperta."""
        self.entra(nome)
        aperta = self.aperta(richiesta)
        self.client.post(f"/attivita/{aperta.pk}/prendi/")
        indirizzo = f"/attivita/{aperta.pk}/"
        return self.client.get(indirizzo) if dati is None else self.client.post(indirizzo, dati)

    def riporta(self, richiesta, codice):
        self.entra("admin")
        fatta = richiesta.attivita.filter(codice=codice, superata_da=None).exclude(completata_il=None).latest("pk")
        self.client.post(f"/attivita/{fatta.pk}/riporta/")

    def test_campo_aggiunto_a_un_passo_gia_aperto(self):
        """Il caso segnalato: la richiesta esiste, il passo è aperto, e il campo si aggiunge dopo."""
        richiesta = self.nuova()
        self.assertNotContains(self.modulo(richiesta, "bruno"), "Nota aggiunta dopo")
        prima = Richiesta.objects.get().aggiornata
        self.aggiungi("verifica_copertura", istruzioni="Istruzioni nuove")
        pagina = self.modulo(richiesta, "bruno")
        self.assertContains(pagina, "Nota aggiunta dopo")
        self.assertContains(pagina, "Istruzioni nuove")
        self.assertEqual(Richiesta.objects.get().aggiornata, prima)  # guardare il modulo non è un'attività sulla richiesta
        self.assertEqual(self.aperta(richiesta).assegnata_a.username, "bruno")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente", nota_nuova="Scritta")
        self.assertEqual(Richiesta.objects.get().dati["nota_nuova"], "Scritta")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "Nota aggiunta dopo", 2)
        self.assertContains(self.modulo(richiesta, "carla"), "Scritta")

    def test_campo_aggiunto_a_un_passo_futuro_o_gia_fatto(self):
        richiesta = self.nuova()
        self.aggiungi("decisione")
        self.aggiungi("compila", {**NOTA, "nome": "altra", "etichetta": "Nota nel primo passo"})
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertContains(self.modulo(richiesta, "carla"), "Nota aggiunta dopo")
        self.entra("admin")
        fatta = richiesta.attivita.get(codice="compila")
        self.assertNotContains(self.client.get(f"/attivita/{fatta.pk}/correggi/"), "Nota nel primo passo")
        self.riporta(richiesta, "compila")
        self.assertContains(self.modulo(richiesta, "anna"), "Nota nel primo passo")
        self.passo(richiesta, "anna", "compila", **ACQUISTO, altra="Eccola")
        self.assertEqual(Richiesta.objects.get().dati["altra"], "Eccola")

    def test_storico_com_era(self):
        richiesta = self.nuova(allegato=SimpleUploadedFile("uno.pdf", b"%PDF"))
        self.togli("compila", "motivazione")
        self.riporta(richiesta, "compila")
        self.assertNotContains(self.modulo(richiesta, "anna"), 'name="motivazione"')
        self.passo(richiesta, "anna", "compila", **{k: v for k, v in ACQUISTO.items() if k != "motivazione"})
        richiesta = Richiesta.objects.get()
        vecchia, nuova = richiesta.attivita.filter(codice="compila").order_by("pk")
        self.assertIn("motivazione", {c["nome"] for c in vecchia.scheda["campi"]})
        self.assertNotIn("motivazione", {c["nome"] for c in nuova.scheda["campi"]})
        self.assertNotIn("motivazione", richiesta.dati)
        self.assertContains(self.client.get(richiesta.get_absolute_url()), ACQUISTO["motivazione"], 1)
        self.assertTrue(Allegato.objects.exists())

    def test_campo_tolto_da_un_passo_completato(self):
        """I dati già inseriti restano leggibili e correggibili."""
        richiesta = self.nuova()
        self.togli("compila", "motivazione")
        self.assertContains(self.modulo(richiesta, "bruno"), ACQUISTO["motivazione"])
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.entra("admin")
        fatta = richiesta.attivita.get(codice="compila")
        self.assertContains(self.client.get(f"/attivita/{fatta.pk}/correggi/"), 'name="motivazione"')
        self.client.post(f"/attivita/{fatta.pk}/correggi/", {**ACQUISTO, "motivazione": "Corretta"})
        self.assertEqual(Richiesta.objects.get().dati["motivazione"], "Corretta")

    def test_campo_tolto_ma_con_un_dato(self):
        """Nel giro delle correzioni il dato c'è già: il campo resta, insieme a quelli nuovi."""
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="assente", nota_copertura="Riduci")
        self.togli("compila", "motivazione")
        self.togli("compila", "fornitore_suggerito")
        self.aggiungi("compila")
        pagina = self.modulo(richiesta, "anna")
        self.assertContains(pagina, ACQUISTO["motivazione"])
        self.assertContains(pagina, 'name="nota_nuova"')
        self.assertNotContains(pagina, 'name="fornitore_suggerito"')  # era vuoto
        self.passo(richiesta, "anna", "compila", **ACQUISTO, nota_nuova="Fatto")
        self.assertEqual(self.aperta(richiesta).codice, "verifica_copertura")

    def test_un_bivio_non_resta_senza_il_suo_campo(self):
        """La nuova versione cambia il disegno e toglie, o cambia, i campi su cui decide quella della richiesta."""
        richiesta = self.nuova()
        nuovo = BPMN.replace("copertura == 'presente'", "copertura2 == 'si'").replace("esito == 'approva' and ", "")

        def cambia(schede, moduli):
            schede["verifica_copertura"] = {"campi": [{"nome": "copertura2", "etichetta": "C'è?", "tipo": "scelta", "obbligatorio": True,
                                                       "scelte": [["si", "Sì"], ["no", "No"]]}, NOTA]}
            esito = next(c for c in schede["decisione"]["campi"] if c["nome"] == "esito")
            esito["scelte"] = [s if s[0] != "approva" else ["accetta", "Accetta"] for s in esito["scelte"]] + [["dopo", "Dopo"]]
            moduli["documenti"], moduli["email"] = [], []
        self.pubblica(cambia, nuovo)
        pagina = self.modulo(richiesta, "bruno")
        for nome in ("copertura", "copertura2", "nota_nuova"):
            self.assertContains(pagina, f'name="{nome}"')
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente", copertura2="si")
        self.assertContains(self.modulo(richiesta, "carla"), 'value="approva"')
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.passo(richiesta, "elena", "conferma_importo", **OFFERTA)
        self.passo(richiesta, "elena", "registra_ordine", **ORDINE)

    def test_tipo_cambiato(self):
        """Un nome che contiene già un dato di un altro tipo resta com'era; altrove vale il tipo nuovo."""
        richiesta = self.nuova()

        def cambia(schede, moduli):
            for scheda, nome in (("compila", "quantita"), ("verifica_copertura", "nota_copertura")):
                campo = next(c for c in schede[scheda]["campi"] if c["nome"] == nome)
                campo.update(tipo="data", obbligatorio=False)
            schede["verifica_copertura"]["campi"].append({"nome": "quantita", "etichetta": "Quando", "tipo": "data"})
            moduli["documenti"] = []
        self.pubblica(cambia)
        pagina = self.modulo(richiesta, "bruno")
        self.assertNotContains(pagina, "Quando")
        self.assertContains(pagina, '<input type="date" name="nota_copertura"')
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente", nota_copertura="2027-01-10")
        self.assertEqual(Richiesta.objects.get().dati["quantita"], int(ACQUISTO["quantita"]))

    def test_formule_e_valori_aggiunti(self):
        """Una formula nuova può citare un campo mai compilato e un valore da impostare aggiunto dopo."""
        richiesta = self.nuova()

        def cambia(schede, moduli):
            schede["compila"]["campi"].append({"nome": "sconto", "etichetta": "Sconto", "tipo": "numero"})
            moduli["parametri"].append({"nome": "aliquota", "etichetta": "Aliquota", "tipo": "numero", "predefinito": 3})
            schede["verifica_copertura"]["campi"] += [
                {"nome": "conto", "etichetta": "Conto", "tipo": "numero", "formula": "quantita * aliquota - sconto"}]
        self.pubblica(cambia)
        self.assertContains(self.modulo(richiesta, "bruno"), "Conto")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertEqual(Richiesta.objects.get().dati["conto"], int(ACQUISTO["quantita"]) * 3)
        self.entra("admin")
        fatta = richiesta.attivita.get(codice="compila")
        self.client.post(f"/attivita/{fatta.pk}/correggi/", {**ACQUISTO, "quantita": "7"})
        self.assertEqual(Richiesta.objects.get().dati["conto"], 21)

    def test_formula_che_serve_a_un_bivio(self):
        bivio = BPMN.replace("copertura == 'presente'", "copertura == 'presente' and doppio &gt; 1")
        campi = [{"nome": "base", "etichetta": "Base", "tipo": "numero", "obbligatorio": True},
                 {"nome": "doppio", "etichetta": "Doppio", "tipo": "numero", "formula": "base * 2"}]
        self.pubblica(lambda schede: schede["verifica_copertura"]["campi"].extend(campi), bivio)
        richiesta = self.nuova()
        self.pubblica(lambda schede: schede.update(verifica_copertura={"campi": MODULI["attivita"]["verifica_copertura"]["campi"] + [NOTA]}))
        pagina = self.modulo(richiesta, "bruno")
        self.assertContains(pagina, 'name="base"')
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente", base="4")
        self.assertEqual((self.aperta(richiesta).codice, Richiesta.objects.get().dati["doppio"]), ("decisione", 8))

    def test_modulo_aperto_nel_browser_mentre_si_pubblica(self):
        richiesta = self.nuova()
        pagina = self.modulo(richiesta, "bruno")
        impronta = pagina.context["attivita"].impronta_modulo
        self.assertContains(pagina, f'name="_modulo" value="{impronta}"')
        self.aggiungi("verifica_copertura")
        risposta = self.modulo(richiesta, "bruno", {"_modulo": impronta, "copertura": "presente", "nota_copertura": "Già scritta"})
        self.assertContains(risposta, "Il modulo è cambiato mentre lo compilavi")
        self.assertContains(risposta, "Già scritta")
        self.assertContains(risposta, "Nota aggiunta dopo")
        self.assertIsNone(self.aperta(richiesta).completata_il)
        nuova = risposta.context["attivita"].impronta_modulo
        self.assertNotEqual(nuova, impronta)
        self.assertEqual(self.modulo(richiesta, "bruno", {"_modulo": nuova, "copertura": "presente", "nota_nuova": "Ok"}).status_code, 302)
        self.assertEqual(Richiesta.objects.get().dati["nota_nuova"], "Ok")

    def test_pubblicato_nell_istante_dell_invio(self):
        richiesta = self.nuova()
        self.modulo(richiesta, "bruno")
        aperta = self.aperta(richiesta)
        self.aggiungi("verifica_copertura")
        with self.assertRaisesRegex(motore.OperazioneNonValida, "appena cambiato"):
            motore.completa(Attivita.objects.get(pk=aperta.pk), aperta.assegnata_a, {"copertura": "presente"})
        self.assertIsNone(self.aperta(richiesta).completata_il)

    def test_disegno_e_versione(self):
        """Le richieste che non ricordano la versione la ritrovano dai moduli: va fatto prima che cambino."""
        richiesta = self.nuova()
        Richiesta.objects.update(versione=None)
        self.aggiungi("verifica_copertura")
        self.modulo(richiesta, "bruno")
        self.assertEqual(Richiesta.objects.get().versione.numero, 1)
        self.assertEqual(self.client.get(f"/richieste/{richiesta.pk}/disegno/").status_code, 200)
        prima = Richiesta.objects.get().moduli
        self.modulo(richiesta, "bruno")
        self.assertEqual(Richiesta.objects.get().moduli, prima)
