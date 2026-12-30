"""Attività assegnate a un altro gruppo o a un utente preciso, al posto del ruolo della corsia."""

import copy
import json
import re

from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile

from .definizione import DefinizioneNonValida, esamina
from .models import AccountPosta, Attivita, Bozza, Email, Richiesta
from .tests import BPMN, MODULI, ProcessoTestBase


class DestinatariTest(ProcessoTestBase):
    def setUp(self):
        super().setUp()
        self.legale = Group.objects.create(name="Ufficio legale")
        self.lia = User.objects.create_user("lia", password="x", first_name="Lia", last_name="Neri")
        self.lia.groups.add(self.legale)

    def con(self, codice, chiave, scelto, **altro):
        moduli = copy.deepcopy(self.processo.moduli)
        moduli["attivita"].setdefault(codice, {"campi": []}).update(
            {chiave: {"id": scelto and scelto.pk, "nome": getattr(scelto, "name", None) or getattr(scelto, "username", "")}}, **altro)
        return moduli

    def pubblica(self, *args, **altro):
        self.processo.moduli = self.con(*args, **altro)
        self.processo.save()

    def stato(self, richiesta):
        aperta = self.aperta(richiesta)
        return aperta.codice, aperta.ruolo and aperta.ruolo.name, aperta.assegnata_a and aperta.assegnata_a.username

    def disegno(self, richiesta):
        self.entra("admin")
        return self.client.get(f"/richieste/{richiesta.pk}/disegno/").json()["chi"]

    def test_un_altro_gruppo(self):
        self.pubblica("verifica_copertura", "assegnata_a_gruppo", self.legale)
        richiesta = self.nuova()
        self.assertEqual(self.stato(richiesta), ("verifica_copertura", "Ufficio legale", None))
        aperta = self.aperta(richiesta)
        self.entra("bruno")  # ha il ruolo della corsia, che qui non conta più
        self.client.post(f"/attivita/{aperta.pk}/prendi/")
        self.assertIsNone(self.aperta(richiesta).assegnata_a)
        self.entra("lia")
        self.assertContains(self.client.get("/"), "Da prendere in carico")
        self.passo(richiesta, "lia", "verifica_copertura", copertura="presente")
        self.assertEqual(self.aperta(richiesta).codice, "decisione")

    def test_un_utente_preciso(self):
        self.pubblica("verifica_copertura", "assegnata_a_utente", self.lia)
        richiesta = self.nuova()
        self.assertEqual(self.stato(richiesta), ("verifica_copertura", None, "lia"))
        self.assertEqual(self.disegno(richiesta), {"verifica_copertura": "Lia Neri"})
        self.entra("lia")
        aperta = self.aperta(richiesta)
        self.assertNotContains(self.client.get(richiesta.get_absolute_url()), "Rilascia")
        self.client.post(f"/attivita/{aperta.pk}/", {"copertura": "presente"})
        self.assertEqual(self.aperta(richiesta).codice, "decisione")
        self.entra("admin")
        self.assertContains(self.client.get(f"/attivita/{aperta.pk}/riporta/"), "torna da svolgere per Lia Neri")
        self.assertContains(self.client.get("/tabelle/", {
            "processo": self.processo.pk, "vista": "attivita", "per": f"{self.processo.pk}:attivita", "campo": ["r:nome", "r:ruolo"]}), "Lia Neri")

    def test_rinominati(self):
        self.pubblica("verifica_copertura", "assegnata_a_gruppo", self.legale)
        self.pubblica("decisione", "assegnata_a_utente", self.lia)
        Group.objects.filter(pk=self.legale.pk).update(name="Avvocatura")
        User.objects.filter(pk=self.lia.pk).update(username="lia.neri")
        richiesta = self.nuova()
        self.assertEqual(self.stato(richiesta), ("verifica_copertura", "Avvocatura", None))
        self.assertEqual(self.disegno(richiesta), {"verifica_copertura": "Avvocatura", "decisione": "Lia Neri"})
        self.assertFalse(Group.objects.filter(name="Ufficio legale").exists())
        self.passo(richiesta, "lia.neri", "verifica_copertura", copertura="presente")
        self.assertEqual(self.stato(richiesta), ("decisione", None, "lia.neri"))

    def test_utente_non_attivo_o_escluso(self):
        self.pubblica("verifica_copertura", "assegnata_a_utente", self.lia)
        User.objects.filter(pk=self.lia.pk).update(is_active=False)
        richiesta = self.nuova()
        self.assertEqual(self.stato(richiesta), ("verifica_copertura", None, None))
        self.entra("admin")
        self.assertContains(self.client.get("/"), "Lia Neri, la persona scelta nel processo, non è più un utente attivo.")
        self.assertEqual(self.disegno(richiesta), {"verifica_copertura": "Da assegnare"})
        self.client.post(f"/attivita/{self.aperta(richiesta).pk}/riassegna/", {"assegnata_a": User.objects.get(username="bruno").pk})
        self.assertEqual(self.stato(richiesta)[2], "bruno")
        self.pubblica("verifica_copertura", "assegnata_a_utente", User.objects.get(username="anna"), non_richiedente=True)
        altra = self.nuova()
        self.assertIn("Le regole del processo non permettono", self.aperta(altra).perche_da_assegnare)

    def test_gruppo_vuoto(self):
        """Finché è vuoto l'attività la vede chi amministra; appena una persona vi entra può prenderla."""
        AccountPosta.objects.create(nome="Ufficio", indirizzo="ufficio@ente.it", smtp_server="x", predefinito=True)
        User.objects.filter(username="admin").update(email="admin@ente.it")
        testo = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Ciao"}]}]}
        self.processo.moduli = {**self.processo.moduli, "email": [
            {"nome": "e", "titolo": "E", "quando": "attivata", "attivita": "verifica_copertura", "a": ["incaricato"], "oggetto": testo, "contenuto": testo}]}
        self.lia.groups.clear()
        self.pubblica("verifica_copertura", "assegnata_a_gruppo", self.legale)
        richiesta = self.nuova()
        self.assertIn("admin@ente.it", str(list(Email.objects.values())))
        self.entra("admin")
        self.assertContains(self.client.get("/"), "Nel gruppo «Ufficio legale» non c&#x27;è nessuna persona attiva.")
        self.assertEqual(Attivita.objects.senza_persona().count(), 1)
        self.lia.groups.add(self.legale)
        self.assertNotContains(self.client.get("/"), "nessuna persona attiva")
        self.passo(richiesta, "lia", "verifica_copertura", copertura="presente")

    def test_eliminati(self):
        """Dall'amministrazione non si può finché un processo li usa; se succede lo stesso, decide chi amministra."""
        self.pubblica("verifica_copertura", "assegnata_a_gruppo", self.legale)
        self.pubblica("decisione", "assegnata_a_utente", self.lia)
        self.entra("admin")
        for oggetto, indirizzo in ((self.legale, "group"), (self.lia, "user")):
            base = f"/amministrazione/auth/{indirizzo}/"
            self.assertContains(self.client.get(f"{base}{oggetto.pk}/change/"), "Non si può eliminare")
            self.assertEqual(self.client.post(f"{base}{oggetto.pk}/delete/", {"post": "yes"}).status_code, 403)
            self.client.post(base, {"action": "delete_selected", "_selected_action": oggetto.pk, "post": "yes"})
            self.assertTrue(type(oggetto).objects.filter(pk=oggetto.pk).exists())
        libero = Group.objects.create(name="Libero")
        self.client.post(f"/amministrazione/auth/group/{libero.pk}/delete/", {"post": "yes"})
        self.assertFalse(Group.objects.filter(name="Libero").exists())
        self.legale.delete()
        self.assertIn("«Ufficio legale», scelto nel processo, non esiste più", self.aperta(self.nuova()).perche_da_assegnare)

    def test_richieste_gia_avviate(self):
        """Vale dal prossimo passo che si apre; quello aperto resta a chi ce l'ha."""
        richiesta = self.nuova()
        self.pubblica("verifica_copertura", "assegnata_a_utente", self.lia)
        self.pubblica("decisione", "assegnata_a_gruppo", self.legale)
        self.assertEqual(self.disegno(richiesta), {"decisione": "Ufficio legale"})
        self.passo(richiesta, "bruno", "verifica_copertura", copertura="presente")
        self.assertEqual(self.stato(richiesta), ("decisione", "Ufficio legale", None))
        self.assertEqual(Richiesta.objects.get().moduli["attivita"]["decisione"]["assegnata_a_gruppo"]["id"], self.legale.pk)

    def test_controlli(self):
        for args, messaggio in ((("verifica_copertura", "assegnata_a_gruppo", None), "Scegli il gruppo"),
                                (("verifica_copertura", "assegnata_a_utente", None), "Scegli l'utente"),
                                (("compila", "assegnata_a_gruppo", self.legale), "un modo solo")):
            with self.subTest(messaggio), self.assertRaisesRegex(DefinizioneNonValida, messaggio):
                esamina(BPMN, self.con(*args))
        moduli = self.con("compila", "assegnata_a_gruppo", self.legale)
        for chiave in ("al_richiedente", "annullabile", "ripropone"):
            moduli["attivita"]["compila"].pop(chiave, None)
        with self.assertRaisesRegex(DefinizioneNonValida, "La prima attività la svolge chi avvia"):
            esamina(BPMN, moduli)
        for storto in ("5", {"id": "5", "nome": "x"}, {"id": True, "nome": "x"}, {"id": 5}):
            moduli = copy.deepcopy(MODULI)
            moduli["attivita"]["decisione"]["assegnata_a_gruppo"] = storto
            with self.subTest(storto), self.assertRaisesRegex(DefinizioneNonValida, "non è scritto bene"):
                esamina(BPMN, moduli)

    def test_editor_e_pubblicazione(self):
        User.objects.create_user("via", is_active=False)
        self.entra("admin")
        self.client.post(f"/progettazione/processo/{self.processo.pk}/")
        bozza = Bozza.objects.get()
        pagina = self.client.get(f"/progettazione/{bozza.pk}/")
        utenti = {u["nome"]: u["persona"] for u in pagina.context["utenti"]}
        self.assertEqual(utenti["lia"], "Lia Neri")
        self.assertNotIn("via", utenti)
        self.assertEqual({g["nome"] for g in pagina.context["gruppi"]}, set(Group.objects.values_list("name", flat=True)))

        def pubblica(moduli):
            bozza.refresh_from_db()
            return self.client.post(f"/progettazione/{bozza.pk}/pubblica/", json.dumps({
                "nome": "A", "descrizione": "", "bpmn": BPMN, "moduli": moduli, "revisione": bozza.revisione}), content_type="application/json")
        risposta = pubblica(self.con("decisione", "assegnata_a_utente", User.objects.get(username="via")))
        self.assertEqual((risposta.status_code, risposta.json()["elemento"]), (422, "decisione"))
        self.assertIn("non è un utente attivo", risposta.json()["errore"])
        self.assertEqual(pubblica(self.con("decisione", "assegnata_a_utente", self.lia)).status_code, 200)

    def test_esporta_e_importa(self):
        """Dove si importa valgono i nomi, mai gli id; chi manca resta da scegliere e non torna alla corsia."""
        self.pubblica("verifica_copertura", "assegnata_a_gruppo", self.legale)
        self.pubblica("decisione", "assegnata_a_utente", self.lia)
        User.objects.filter(pk=self.lia.pk).update(username="lia.neri")
        self.entra("admin")
        pacchetto = self.client.get(f"/progettazione/processo/{self.processo.pk}/esporta/").content
        self.legale.delete()
        User.objects.filter(username="lia.neri").update(username="un.altro")  # lo stesso id, ma un'altra persona
        nuova = User.objects.create_user("lia.neri")

        def importa(*file):
            return self.client.post("/progettazione/importa/", {"file": file, "come": "copia"}, follow=True)
        risposta = importa(SimpleUploadedFile("a.zip", pacchetto))
        self.assertContains(risposta, "qui non ci sono: Ufficio legale")
        self.assertContains(risposta, "scelti per nome: lia.neri")
        schede = Bozza.objects.get().moduli["attivita"]
        self.assertEqual(schede["verifica_copertura"]["assegnata_a_gruppo"], {"id": None, "nome": "Ufficio legale"})
        self.assertEqual(schede["decisione"]["assegnata_a_utente"], {"id": nuova.pk, "nome": "lia.neri"})
        self.assertFalse(Group.objects.filter(name="Ufficio legale").exists())
        bozza = Bozza.objects.get()
        with self.assertRaisesRegex(DefinizioneNonValida, "Scegli il gruppo"):
            esamina(bozza.bpmn, bozza.moduli)
        risposta = self.client.post(f"/amministrazione/processi/processo/{self.processo.pk}/change/", {
            "nome": "A", "attivo": "on", "file_moduli": SimpleUploadedFile("m.json", json.dumps(self.processo.moduli).encode()),
            "parametri-TOTAL_FORMS": "0", "parametri-INITIAL_FORMS": "0"})
        self.assertRegex(re.sub(r"\s+", " ", risposta.content.decode()), "qui non ci sono: Ufficio legale")
