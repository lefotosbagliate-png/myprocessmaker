"""Variabili dei moduli e attività assegnate alla persona che contengono."""

import copy
import re
from pathlib import Path

from django.contrib.auth.models import User
from django.test import SimpleTestCase
from django.utils import timezone

from . import formule, motore, variabili
from .definizione import DefinizioneNonValida, esamina, voci_dati
from .models import AccountPosta, Attivita, Documento, Email, Intervento
from .stampa import valori_richiesta
from .tests import ACQUISTO, BPMN, MODULI, OFFERTA, ORDINE, ProcessoTestBase


def variabile(nome, origine, **altro):
    return {"nome": nome, "etichetta": nome.replace("_", " ").capitalize(), "origine": origine, **altro}


def con(schede, **altro):
    """I moduli della richiesta di acquisto con altre voci nelle schede indicate."""
    moduli = copy.deepcopy(MODULI) | altro
    for codice, voci in schede.items():
        moduli["attivita"].setdefault(codice, {}).update(copy.deepcopy(voci))
    return moduli


RAGIONIERE = {"verifica_copertura": {"variabili": [variabile("ragioniere", "utente:persona")]},
              "registra_ordine": {"assegnata_a_variabile": "ragioniere"}}


class DefinizioneVariabiliTest(SimpleTestCase):
    def rifiuta(self, testo, schede, bpmn=BPMN):
        with self.assertRaisesRegex(DefinizioneNonValida, testo):
            esamina(bpmn, con(schede))

    def test_accettate(self):
        esamina(BPMN, con(RAGIONIERE))
        tutte = [variabile(f"v{i}", origine) for i, origine in enumerate(variabili.SISTEMA)] + [
            variabile("fisso", "valore", tipo="importo", valore=500), variabile("copia", "campo:importo_cent"), variabile("soglia_allora", "campo:soglia_cent")]
        esamina(BPMN.replace("copertura == 'presente'", "copia &lt;= soglia_allora and v7 &gt; v12 and v0 == v10"), con({"compila": {"variabili": tutte}}))

    def test_rifiutate(self):
        una = lambda *a, **k: {"compila": {"variabili": [variabile(*a, **k)]}}
        self.rifiuta("già usato", una("oggetto", "utente:id"))
        self.rifiuta("da dove", una("x", "utente:password"))
        self.rifiuta("non c'è più", una("x", "campo:sparito"))
        self.rifiuta("può non esserci ancora", una("x", "campo:numero_ordine"))
        self.rifiuta("non corrisponde al tipo", una("x", "valore", tipo="numero", valore="3"))
        self.rifiuta("non corrisponde al tipo", una("x", "valore", tipo="data", valore="ieri"))
        self.rifiuta("mancanti o sconosciute", una("x", "utente:id", valore=1))
        self.rifiuta("Nome non valido", una("con spazio", "utente:id"))
        self.rifiuta("ripetuta", {"compila": {"variabili": [variabile("x", "utente:id")] * 2}})
        self.rifiuta("tipo diverso", {"compila": {"variabili": [variabile("x", "utente:id")]}, "decisione": {"variabili": [variabile("x", "utente:nome")]}})
        for storto in ("x", {"a": 1}, [None], [{"origine": []}]):
            self.rifiuta("", {"compila": {"variabili": storto}})

    def test_assegnazioni_rifiutate(self):
        self.rifiuta("Scegli la variabile", {"decisione": {"assegnata_a_variabile": "nessuna"}})
        self.rifiuta("Scegli la variabile", {"decisione": {"assegnata_a_variabile": ""}})
        self.rifiuta("Scegli la variabile", {"compila": {"variabili": [variabile("x", "utente:nome")]}, "decisione": {"assegnata_a_variabile": "x"}})
        self.rifiuta("Scegli la variabile", {**RAGIONIERE, "conferma": {"assegnata_a_variabile": "ragioniere"}})  # è già del richiedente
        self.rifiuta("Nessuna attività precedente", {
            "conferma": {"variabili": [variabile("x", "utente:persona")]}, "registra_ordine": {"assegnata_a_variabile": "x"}})
        moduli = con({**RAGIONIERE, "compila": {"assegnata_a_variabile": "ragioniere"}})
        del moduli["attivita"]["compila"]["al_richiedente"]
        with self.assertRaisesRegex(DefinizioneNonValida, "prima attività"):
            esamina(BPMN, moduli)

    def test_formula_con_una_variabile(self):
        conto = lambda formula: {"campi": [{"nome": "conto", "etichetta": "Conto", "tipo": "testo", "formula": formula}]}
        di_compila = {"compila": {"variabili": [variabile("chi", "utente:persona")]}}
        moduli = con(di_compila)
        moduli["attivita"]["registra_ordine"]["campi"] += conto('"Per " + chi')["campi"]
        esamina(BPMN, moduli)
        moduli = con(di_compila)  # nello stesso modulo la variabile non ha ancora un valore
        moduli["attivita"]["compila"]["campi"] += conto("chi")["campi"]
        with self.assertRaisesRegex(DefinizioneNonValida, "possono non esserci ancora"):
            esamina(BPMN, moduli)

    def test_nomi_cambiati_in_una_formula(self):
        self.assertEqual(formule.cambia_nomi('a + "a b" + ab * a', {"a": "z"}), 'z + "a b" + ab * z')

    def test_editor_e_programma_hanno_le_stesse_voci(self):
        testo = (Path(__file__).parent / "static/processi/editor/variabili.js").read_text(encoding="utf-8")
        self.assertEqual(dict(re.findall(r'"(\w+:\w+)": \[t\("[^"]*"\), "(\w+)"\]', testo)), variabili.SISTEMA)
        self.assertEqual(set(re.findall(r'"(\w+:\w+)"', re.search(r"DI_PERSONE = .*", testo)[0])), variabili.DI_PERSONE)


class VariabiliBase(ProcessoTestBase):
    def pubblica(self, schede=RAGIONIERE, **altro):
        self.processo.moduli = con(schede, **altro)
        self.processo.save()

    def fino_all_ordine(self, **dati):
        richiesta = self.nuova(**dati)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.passo(richiesta, "elena", "conferma_importo", **OFFERTA)
        richiesta.refresh_from_db()
        return richiesta

    def utente(self, nome):
        return User.objects.get(username=nome)


class VariabiliTest(VariabiliBase):
    def test_valori_memorizzati(self):
        User.objects.filter(username="anna").update(first_name="Anna", last_name="Neri", email="anna@ente.it")
        origini = {o.replace(":", "_"): o for o in variabili.SISTEMA} | {"copia": "campo:importo_cent", "soglia_allora": "campo:soglia_cent"}
        self.pubblica({"compila": {"variabili": [variabile(n, o) for n, o in origini.items()] + [
            variabile("urgente", "valore", tipo="casella", valore=True), variabile("ufficio", "valore", tipo="testo", valore="Economato")]}})
        richiesta = self.nuova()
        richiesta.refresh_from_db()
        anna, dati = self.utente("anna"), richiesta.dati
        fatta = richiesta.attivita.get(codice="compila")
        quando = timezone.localtime(fatta.completata_il)
        attesi = {
            "utente_persona": anna.pk, "utente_id": anna.pk, "utente_username": "anna", "utente_nome": "Anna", "utente_cognome": "Neri",
            "utente_nome_completo": "Anna Neri", "utente_email": "anna@ente.it", "compilazione_data": quando.date().isoformat(),
            "compilazione_ora": f"{quando:%H:%M}", "compilazione_data_ora": f"{quando:%d/%m/%Y %H:%M}", "richiedente_persona": anna.pk,
            "richiesta_numero": richiesta.pk, "richiesta_data": timezone.localdate(richiesta.creata).isoformat(), "copia": 120000,
            "soglia_allora": richiesta.processo.valori_parametri()["soglia_cent"], "urgente": True, "ufficio": "Economato"}
        self.assertEqual({n: dati[n] for n in attesi}, attesi)
        self.assertEqual(fatta.dati, dati)
        pagina = self.client.get(richiesta.get_absolute_url())
        self.assertContains(pagina, "Variabili memorizzate")
        self.assertContains(pagina, "<dt>Utente persona</dt><dd>Anna Neri (id %s)</dd>" % anna.pk)
        with self.settings():
            valori = valori_richiesta(richiesta, dati)
        self.assertEqual((valori["campo:utente_persona"], valori["campo:copia"], valori["campo:urgente"]), ("Anna Neri", "1.200,00 €", "Sì"))

    def test_assegnata_a_chi_ha_svolto_un_passo_precedente(self):
        self.pubblica()
        richiesta = self.fino_all_ordine()
        aperta, bruno = self.aperta(richiesta), self.utente("bruno")
        self.assertEqual((aperta.codice, aperta.assegnata_a, aperta.ruolo, aperta.variabile), ("registra_ordine", bruno, None, "Ragioniere"))
        self.entra("elena")  # ha il ruolo della corsia, ma l'attività è di Bruno
        self.client.post(f"/attivita/{aperta.pk}/prendi/")
        self.assertRedirects(self.client.get(f"/attivita/{aperta.pk}/"), richiesta.get_absolute_url(), fetch_redirect_response=False)
        self.entra("bruno")
        self.assertContains(self.client.get("/"), "Registra l&#x27;ordine")
        self.assertNotContains(self.client.get(richiesta.get_absolute_url()), "Rilascia")
        self.passo(richiesta, "bruno", "registra_ordine", **ORDINE)
        self.passo(richiesta, "anna", "conferma")

    def test_con_l_id_al_posto_della_persona(self):
        self.pubblica({**RAGIONIERE, "verifica_copertura": {"variabili": [variabile("ragioniere", "utente:id")]}})
        self.assertEqual(self.aperta(self.fino_all_ordine()).assegnata_a, self.utente("bruno"))

    def test_utente_non_piu_attivo_va_all_amministratore(self):
        self.pubblica()
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        User.objects.filter(username="bruno").update(is_active=False, first_name="Bruno", last_name="Conti")
        self.passo(richiesta, "elena", "conferma_importo", **OFFERTA)
        aperta = self.aperta(richiesta)
        self.assertEqual((aperta.assegnata_a, aperta.ruolo), (None, None))
        self.assertIn("Bruno Conti", aperta.da_assegnare)
        # Nessuno può prenderla, nemmeno chi ha il ruolo della corsia: non c'è un ruolo di riserva.
        for nome in ("elena", "carla", "admin"):
            self.entra(nome)
            self.client.post(f"/attivita/{aperta.pk}/prendi/")
            self.assertIsNone(self.aperta(richiesta).assegnata_a)
        for nome in ("elena", "anna"):
            self.entra(nome)
            self.assertNotContains(self.client.get("/"), 'id="da-assegnare"')
            self.assertEqual(self.client.get(f"/attivita/{aperta.pk}/riassegna/").status_code, 403)
        self.entra("anna")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "In attesa di un amministratore, che deve assegnarla")
        self.entra("admin")
        pagina = self.client.get("/")
        self.assertContains(pagina, 'id="da-assegnare"')
        self.assertContains(pagina, f'href="/attivita/{aperta.pk}/riassegna/"')
        self.assertContains(self.client.get(richiesta.get_absolute_url()), f'aria-label="Assegna {aperta.nome}"'.replace("'", "&#x27;"))
        modulo = self.client.get(f"/attivita/{aperta.pk}/riassegna/")
        self.assertContains(modulo, "Scegli chi deve svolgerla")
        self.assertContains(modulo, '<option value="" selected>Scegli...</option>', html=True)
        self.assertContains(self.client.post(f"/attivita/{aperta.pk}/riassegna/", {"assegnata_a": ""}), "scegli una persona")
        self.client.post(f"/attivita/{aperta.pk}/riassegna/", {"assegnata_a": self.utente("dario").pk})
        self.assertNotContains(self.client.get("/"), 'id="da-assegnare"')
        self.passo(richiesta, "dario", "registra_ordine", **ORDINE)
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "assegnata da admin")

    def test_disattivato_dopo_l_assegnazione(self):
        self.pubblica()
        richiesta = self.fino_all_ordine()
        self.assertEqual(motore.da_assegnare(), [])
        User.objects.filter(username="bruno").update(is_active=False)
        self.assertEqual(motore.da_assegnare(), [self.aperta(richiesta)])
        self.entra("admin")
        self.assertContains(self.client.get("/"), "bruno non è più un utente attivo")

    def test_variabile_vuota(self):
        # La imposta solo la seconda firma, che sotto la soglia non c'è.
        self.pubblica({"seconda_firma": {"variabili": [variabile("firmatario", "utente:persona")]}, "registra_ordine": {"assegnata_a_variabile": "firmatario"}})
        self.assertEqual(self.aperta(self.fino_all_ordine()).da_assegnare, "La variabile «Firmatario» è vuota.")

    def test_le_regole_valgono_anche_per_la_variabile(self):
        schede = {**RAGIONIERE, "registra_ordine": {"assegnata_a_variabile": "ragioniere", "diverso_da": ["verifica_copertura"]}}
        self.pubblica(schede)
        aperta = self.aperta(self.fino_all_ordine())
        self.assertIsNone(aperta.assegnata_a)
        self.assertIn("Le regole del processo", aperta.da_assegnare)

    def test_ultimo_valore_e_ritorno(self):
        due = {**RAGIONIERE, "conferma_importo": {"variabili": [variabile("ragioniere", "utente:persona")]}}
        self.pubblica(due)
        richiesta = self.fino_all_ordine()
        self.assertEqual(self.aperta(richiesta).assegnata_a, self.utente("elena"))
        self.entra("admin")
        fatta = richiesta.attivita.get(codice="conferma_importo")
        self.client.post(f"/attivita/{fatta.pk}/riporta/")
        richiesta.refresh_from_db()
        self.assertEqual(richiesta.dati["ragioniere"], self.utente("bruno").pk)  # torna il valore di prima
        pagina = self.client.get(f"/attivita/{richiesta.attivita.get(codice='decisione').pk}/riporta/")
        self.assertEqual(pagina.status_code, 200)

    def test_ritorno_a_un_attivita_assegnata_con_una_variabile(self):
        self.pubblica()
        richiesta = self.fino_all_ordine()
        self.passo(richiesta, "bruno", "registra_ordine", **ORDINE)
        fatta = richiesta.attivita.get(codice="registra_ordine")
        self.entra("admin")
        self.assertContains(self.client.get(f"/attivita/{fatta.pk}/riporta/"), "per la persona memorizzata in «Ragioniere»")
        self.client.post(f"/attivita/{fatta.pk}/riporta/")
        self.assertEqual(self.aperta(richiesta).assegnata_a, self.utente("bruno"))

    def test_bivio_con_le_variabili(self):
        # Chi verifica la copertura è chi ha avviato la richiesta: si torna a compilare.
        self.processo.bpmn = BPMN.replace("copertura == 'presente'", "copertura == 'presente' and chi != autore")
        self.pubblica({"compila": {"variabili": [variabile("autore", "utente:persona")]}, "verifica_copertura": {"variabili": [variabile("chi", "utente:persona")]}})
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertEqual(self.aperta(richiesta).codice, "decisione")
        self.utente("bruno").groups.add(*self.utente("anna").groups.all())
        richiesta = self.nuova("bruno")
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertEqual(self.aperta(richiesta).codice, "compila")

    def test_correzione_di_un_dato_copiato(self):
        testo = lambda *chiavi: {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "campo", "attrs": {"chiave": c}} for c in chiavi]}]}
        schede = {"compila": {"variabili": [variabile("stima", "campo:importo_cent"), variabile("autore", "utente:persona")]}}
        documento = {"nome": "nota", "titolo": "Nota", "dopo": "verifica_copertura", "contenuto": testo("campo:stima", "campo:autore")}
        self.pubblica(schede, documenti=[documento])
        moduli = self.processo.moduli
        moduli["attivita"]["verifica_copertura"]["campi"].append({"nome": "doppio", "etichetta": "Doppio", "tipo": "importo", "formula": "stima * 2"})
        self.processo.save()
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        richiesta.refresh_from_db()
        self.assertEqual(richiesta.dati["doppio"], 240000)
        self.entra("admin")
        fatta = richiesta.attivita.get(codice="compila")
        self.assertContains(self.client.get(f"/attivita/{fatta.pk}/correggi/"), "Doppio")
        self.client.post(f"/attivita/{fatta.pk}/correggi/", {**ACQUISTO, "importo_cent": "100,00", "documenti": "on"})
        richiesta.refresh_from_db()
        self.assertEqual([richiesta.dati[n] for n in ("importo_cent", "stima", "doppio")], [10000, 10000, 20000])
        self.assertEqual(richiesta.dati["autore"], self.utente("anna").pk)
        self.assertEqual({m["campo"] for m in Intervento.objects.get().modifiche}, {"importo_cent", "stima", "doppio"})
        self.assertEqual(Documento.objects.count(), 2)  # rifatto, perché usa la variabile
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "Stima")

    def test_copia_di_un_dato_poi_cambiato_da_altri(self):
        """La variabile conserva il valore di allora: segue solo le correzioni di quel valore."""
        self.pubblica({"compila": {"variabili": [variabile("stima", "campo:importo_cent")]}, "verifica_copertura": {"modificabili": ["importo_cent"]}})
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente", importo_cent="50,00", quantita="4")
        richiesta.refresh_from_db()
        self.assertEqual((richiesta.dati["importo_cent"], richiesta.dati["stima"]), (5000, 120000))
        self.entra("admin")
        fatta = richiesta.attivita.get(codice="verifica_copertura")
        self.client.post(f"/attivita/{fatta.pk}/correggi/", {"copertura": "presente", "importo_cent": "60,00"})
        richiesta.refresh_from_db()
        self.assertEqual((richiesta.dati["importo_cent"], richiesta.dati["stima"]), (6000, 120000))

    def test_email_alla_persona_memorizzata_e_a_chi_deve_assegnare(self):
        User.objects.filter(username="bruno").update(email="bruno@ente.it")
        User.objects.filter(username="admin").update(email="admin@ente.it")
        AccountPosta.objects.create(nome="Ufficio", indirizzo="ufficio@ente.it", smtp_server="posta.interna", predefinito=True)
        testo = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "campo", "attrs": {"chiave": "campo:ragioniere"}}]}]}
        email = lambda nome, a, attivita, quando: {"nome": nome, "titolo": nome, "quando": quando, "attivita": attivita, "a": [a], "oggetto": testo, "contenuto": testo}
        self.pubblica(email=[email("decisa", "campo:ragioniere", "decisione", "completata"), email("arrivo", "incaricato", "registra_ordine", "attivata")])
        self.fino_all_ordine()
        self.assertEqual(list(Email.objects.order_by("pk").values_list("destinatario", "oggetto")), [("bruno@ente.it", "bruno")] * 2)
        Email.objects.all().delete()
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        User.objects.filter(username="bruno").update(is_active=False)
        self.passo(richiesta, "carla", "decisione", esito="approva")
        self.assertIn("non è più un utente attivo", Email.objects.get().errore)
        self.passo(richiesta, "elena", "conferma_importo", **OFFERTA)
        self.assertEqual(Email.objects.latest("pk").destinatario, "admin@ente.it")

    def test_tabelle(self):
        self.pubblica({"compila": {"variabili": [variabile("autore", "utente:persona"), variabile("stima", "campo:importo_cent")]}, **RAGIONIERE})
        richiesta = self.fino_all_ordine()
        self.entra("admin")
        dati = {"processo": self.processo.pk, "vista": "richieste", "per": f"{self.processo.pk}:richieste", "campo": ["r:numero", "c:autore", "c:stima", "c:ragioniere"]}
        celle = [[v for v, _ in c] for _, c in self.client.get("/tabelle/", dati).context["righe"]]
        self.assertEqual(celle, [[str(richiesta.pk), "anna", "1.200,00 €", "bruno"]])
        self.assertEqual(self.client.get("/tabelle/esporta/", dati).status_code, 200)
        dati = {"processo": self.processo.pk, "vista": "registra_ordine", "per": f"{self.processo.pk}:registra_ordine", "campo": ["r:ruolo", "r:persona"]}
        celle = [[v for v, _ in c] for _, c in self.client.get("/tabelle/", dati).context["righe"]]
        self.assertEqual(celle, [["Variabile «Ragioniere»", "bruno"]])

    def test_voci_delle_persone(self):
        self.pubblica()
        self.assertEqual(voci_dati(self.processo.moduli)["ragioniere"]["tipo"], "persona")


PRIMO = {"compila": {"variabili": [variabile("primoutente", "utente:persona")]}, "verifica_copertura": {"assegnata_a_variabile": "primoutente"}}


class RichiesteGiaAvviateTest(VariabiliBase):
    """Variabili e «Chi la svolge» seguono l'ultima pubblicazione anche nelle richieste già in corso."""

    def riporta(self, richiesta, codice):
        self.entra("admin")
        fatta = richiesta.attivita.filter(codice=codice, superata_da=None).exclude(completata_il=None).latest("pk")
        self.client.post(f"/attivita/{fatta.pk}/riporta/")
        richiesta.refresh_from_db()

    def test_richiesta_nuova(self):
        self.pubblica(PRIMO)
        self.assertEqual(self.aperta(self.nuova()).assegnata_a, self.utente("anna"))

    def test_si_ripassa_dal_primo_passo(self):
        """La prova di chi usa il programma: variabile aggiunta dopo l'avvio, poi si torna al primo passo."""
        richiesta = self.nuova()
        self.pubblica(PRIMO)
        aperta = self.aperta(richiesta)
        self.assertEqual((aperta.assegnata_a, aperta.ruolo.name), (None, "Ragioneria"))  # quella già aperta resta com'è
        self.riporta(richiesta, "compila")
        self.passo(richiesta, "anna", "compila", **ACQUISTO)
        aperta = self.aperta(richiesta)
        self.assertEqual((aperta.codice, aperta.assegnata_a, aperta.ruolo), ("verifica_copertura", self.utente("anna"), None))

    def test_valore_ricavato_da_un_passo_gia_completato(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        # Il passo che imposta le variabili è già alle spalle; l'attività aperta, «Decide», resta al ruolo.
        self.pubblica({
            "compila": {"variabili": [variabile("stima", "campo:importo_cent"), variabile("soglia_allora", "campo:soglia_cent")]},
            "verifica_copertura": {"variabili": [variabile("ragioniere", "utente:persona"), variabile("quando", "compilazione:data")]},
            "decisione": {"assegnata_a_variabile": "ragioniere"}, "conferma_importo": {"assegnata_a_variabile": "ragioniere"}})
        self.assertEqual(self.aperta(richiesta).ruolo.name, "Responsabile")
        self.passo(richiesta, "carla", "decisione", esito="approva")
        aperta = self.aperta(richiesta)
        self.assertEqual((aperta.codice, aperta.assegnata_a), ("conferma_importo", self.utente("bruno")))
        richiesta.refresh_from_db()
        self.assertEqual((richiesta.dati["stima"], richiesta.dati["quando"]), (120000, timezone.localdate().isoformat()))
        self.assertEqual(richiesta.dati["soglia_allora"], self.processo.valori_parametri()["soglia_cent"])
        self.assertEqual(richiesta.attivita.get(codice="verifica_copertura").dati["ragioniere"], self.utente("bruno").pk)
        self.entra("admin")
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "Variabili memorizzate", 3)
        self.riporta(richiesta, "verifica_copertura")  # tornando indietro il valore va perso e si imposta di nuovo
        self.assertNotIn("ragioniere", richiesta.dati)
        self.assertEqual(richiesta.dati["stima"], 120000)

    def test_ritorno_diretto_all_attivita_assegnata(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.pubblica(PRIMO)
        self.riporta(richiesta, "verifica_copertura")
        self.assertEqual(self.aperta(richiesta).assegnata_a, self.utente("anna"))

    def test_si_torna_al_ruolo(self):
        self.pubblica()
        richiesta = self.fino_all_ordine()
        self.pubblica({"verifica_copertura": {"variabili": RAGIONIERE["verifica_copertura"]["variabili"]}})
        self.assertEqual(self.aperta(richiesta).assegnata_a, self.utente("bruno"))
        self.riporta(richiesta, "conferma_importo")
        self.passo(richiesta, "elena", "conferma_importo", **OFFERTA)
        self.assertEqual(self.aperta(richiesta).ruolo.name, "Ufficio acquisti")

    def test_il_disegno_dell_avvio_tiene_le_sue_variabili(self):
        """Se la nuova versione toglie o cambia una variabile usata da un bivio, la richiesta in corso prosegue lo stesso."""
        nuovo = BPMN.replace("copertura == 'presente'", "copertura == 'presente' and stima &gt; limite")
        self.processo.bpmn = nuovo
        self.pubblica({"compila": {"variabili": [variabile("stima", "campo:importo_cent"), variabile("limite", "valore", tipo="importo", valore=100)]}})
        richiesta = self.nuova()
        self.processo.bpmn = BPMN
        self.pubblica({"compila": {"variabili": [variabile("stima", "utente:persona"), variabile("altra", "utente:id")]}})
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertEqual(self.aperta(richiesta).codice, "decisione")
        richiesta.refresh_from_db()
        self.assertEqual((richiesta.dati["stima"], richiesta.dati["altra"]), (120000, self.utente("anna").pk))

    def test_variabile_cambiata_e_nome_di_un_campo_di_prima(self):
        self.pubblica({"compila": {"variabili": [variabile("chi", "utente:nome")]}})
        richiesta = self.nuova()
        schede = {"compila": {"variabili": [variabile("chi", "utente:persona")]}, "decisione": {"assegnata_a_variabile": "chi", "non_richiedente": False}}
        self.pubblica(schede)
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertEqual(self.aperta(richiesta).assegnata_a, self.utente("anna"))
        # «quantita» era un campo numerico: il suo valore non va scambiato per l'id di una persona.
        moduli = con({"verifica_copertura": {"variabili": [variabile("quantita", "utente:persona")]}, "decisione": {"assegnata_a_variabile": "quantita"}})
        moduli["attivita"]["compila"]["campi"] = [c for c in moduli["attivita"]["compila"]["campi"] if c["nome"] != "quantita"]
        moduli["documenti"] = []
        self.pubblica({})
        richiesta = self.nuova(quantita=str(self.utente("anna").pk))
        self.processo.moduli = moduli
        self.processo.save()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        aperta = self.aperta(richiesta)
        self.assertEqual((aperta.assegnata_a, aperta.ruolo), (None, None))
        self.assertIn("vuota", aperta.da_assegnare)

    def test_documento_con_una_variabile_in_una_richiesta_gia_avviata(self):
        richiesta = self.nuova()
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        testo = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "campo", "attrs": {"chiave": "campo:primoutente"}}]}]}
        self.pubblica(PRIMO, documenti=[{"nome": "nota", "titolo": "Nota", "dopo": "compila", "contenuto": testo}])
        self.entra("admin")
        self.client.post(f"/richieste/{richiesta.pk}/documento/", {"documento": "nota"})
        self.assertEqual(Documento.objects.count(), 1)
        richiesta.refresh_from_db()
        self.assertEqual(richiesta.dati["primoutente"], self.utente("anna").pk)
        fatta = richiesta.attivita.get(codice="compila")
        self.client.post(f"/attivita/{fatta.pk}/correggi/", {**ACQUISTO, "importo_cent": "100,00"})
        richiesta.refresh_from_db()
        self.assertEqual((richiesta.dati["importo_cent"], richiesta.dati["primoutente"]), (10000, self.utente("anna").pk))
