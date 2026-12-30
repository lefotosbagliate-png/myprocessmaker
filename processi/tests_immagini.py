"""Il campo «Immagine» dei moduli."""

import copy
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from .definizione import DefinizioneNonValida, esamina
from .models import Allegato, Richiesta
from .tests import ACQUISTO, BPMN, MODULI, ProcessoTestBase

DOCUMENTO = {"nome": "documento", "etichetta": "Documento di identità", "tipo": "immagine", "obbligatorio": True}


def figura(nome="carta.png", formato="PNG", colore="red"):
    contenuto = BytesIO()
    Image.new("RGB", (900, 600), colore).save(contenuto, formato)
    return SimpleUploadedFile(nome, contenuto.getvalue())


def con_immagine(**scheda):
    moduli = copy.deepcopy(MODULI)
    moduli["attivita"]["compila"]["campi"].append(DOCUMENTO)
    moduli["attivita"]["verifica_copertura"] |= scheda
    return moduli


class ImmagineTest(ProcessoTestBase):
    def setUp(self):
        super().setUp()
        self.processo.moduli = con_immagine()
        self.processo.save()

    def pagina(self, nome, indirizzo):
        self.entra(nome)
        return self.client.get(indirizzo)

    def presa(self, richiesta, nome):
        """La pagina dell'attività aperta, dopo averla presa in carico."""
        self.entra(nome)
        aperta = self.aperta(richiesta)
        self.client.post(f"/attivita/{aperta.pk}/prendi/")
        return self.client.get(f"/attivita/{aperta.pk}/")

    def fatta(self, richiesta, codice="compila"):
        return richiesta.attivita.filter(codice=codice).exclude(completata_il=None).latest("pk")

    def test_si_vede_nei_passaggi_successivi(self):
        richiesta = self.nuova(documento=figura())
        foto = Allegato.objects.get()
        mostrata = f'src="/allegati/{foto.pk}/?mostra"'
        self.assertContains(self.pagina("anna", richiesta.get_absolute_url()), mostrata, count=2)  # nei dati e nello storico
        self.assertContains(self.presa(richiesta, "bruno"), mostrata, count=2)
        risposta = self.client.get(f"/allegati/{foto.pk}/?mostra")
        self.assertEqual((risposta["Content-Type"], risposta["Cache-Control"]), ("image/png", "private, no-store"))
        self.assertTrue(risposta["Content-Disposition"].startswith("inline"))
        self.assertEqual(risposta["X-Content-Type-Options"], "nosniff")
        self.assertEqual(Image.open(BytesIO(b"".join(risposta.streaming_content))).size, (900, 600))  # quella vera, non ridotta
        self.assertIn("attachment", self.client.get(f"/allegati/{foto.pk}/")["Content-Disposition"])

    def test_solo_chi_vede_la_richiesta(self):
        self.nuova(documento=figura())
        foto = Allegato.objects.get()
        estraneo = self.estraneo()
        for indirizzo in (f"/allegati/{foto.pk}/", f"/allegati/{foto.pk}/?mostra"):
            self.assertEqual(self.pagina(estraneo, indirizzo).status_code, 404)
            self.client.logout()
            self.assertEqual(self.client.get(indirizzo).status_code, 302)

    def estraneo(self):
        from django.contrib.auth.models import Group, User
        utente = User.objects.create_user("estraneo", password="x")
        utente.groups.add(Group.objects.get(name="Richiedente"))
        return utente.username

    def test_non_tra_i_dati_se_non_scelta(self):
        self.processo.moduli = con_immagine(dati_visibili=["oggetto"])
        self.processo.save()
        richiesta = self.nuova(documento=figura())
        self.assertContains(self.presa(richiesta, "bruno"), "?mostra\" alt", count=1)  # solo nello storico

    def test_file_rifiutati(self):
        self.entra("anna")
        self.client.post(f"/richieste/nuova/{self.processo.pk}/")
        aperta = self.aperta(Richiesta.objects.get())
        for file in (SimpleUploadedFile("a.png", b"<svg onload=alert(1)>"), SimpleUploadedFile("a.html", b"<script>"), figura("a.bmp", "BMP"),
                     figura("a.png", "TIFF"), SimpleUploadedFile("carta.pdf", b"%PDF")):
            with self.subTest(file.name):
                risposta = self.client.post(f"/attivita/{aperta.pk}/", {**ACQUISTO, "documento": file})
                self.assertContains(risposta, "Scegli un&#x27;immagine PNG, JPEG, GIF o WebP.")
        self.assertContains(self.client.post(f"/attivita/{aperta.pk}/", ACQUISTO), "obbligatorio")
        self.assertFalse(Allegato.objects.exists())

    def test_estensione_del_vero_formato(self):
        self.nuova(documento=figura("pagina.html", "JPEG"))
        foto = Allegato.objects.get()
        self.assertEqual(foto.nome, "pagina.jpg")
        self.assertEqual(self.client.get(f"/allegati/{foto.pk}/?mostra")["Content-Type"], "image/jpeg")

    def test_un_allegato_normale_si_scarica_soltanto(self):
        self.nuova(documento=figura(), allegato=figura("altra.png"))
        altra = Allegato.objects.get(campo="allegato")
        self.assertIn("attachment", self.client.get(f"/allegati/{altra.pk}/?mostra")["Content-Disposition"])

    def test_riportata_indietro(self):
        richiesta = self.nuova(documento=figura())
        prima = Allegato.objects.get()
        for file, attesa in (({}, "prima"), ({"documento": figura("nuova.png")}, "nuova"), ({}, "nuova")):
            self.entra("admin")
            self.client.post(f"/attivita/{self.fatta(richiesta).pk}/riporta/", {"motivo": ""})
            aperta = self.aperta(richiesta)
            in_vigore = Allegato.objects.latest("pk")
            pagina = self.pagina("anna", f"/attivita/{aperta.pk}/")
            self.assertContains(pagina, "Se ne scegli un&#x27;altra")
            self.assertContains(pagina, f'src="/allegati/{in_vigore.pk}/?mostra"')
            self.passo(richiesta, "anna", "compila", **ACQUISTO, **file)
            valida = Richiesta.objects.get().immagini()["documento"]
            self.assertEqual(valida, [prima if attesa == "prima" else Allegato.objects.get(nome="nuova.png")])

    def test_correzione_e_allegati(self):
        richiesta = self.nuova(documento=figura())
        vecchia, compila = Allegato.objects.get(), self.fatta(richiesta)
        self.assertContains(self.pagina("admin", f"/attivita/{compila.pk}/correggi/"), f'src="/allegati/{vecchia.pk}/?mostra"')
        self.client.post(f"/attivita/{compila.pk}/correggi/", {**ACQUISTO, "documento": figura("giusta.png")})
        vecchia.refresh_from_db()
        self.assertIsNotNone(vecchia.tolto_da)
        giusta = Allegato.objects.get(nome="giusta.png")
        self.assertEqual(Richiesta.objects.get().immagini(), {"documento": [giusta]})
        self.assertEqual(self.pagina("anna", f"/allegati/{vecchia.pk}/?mostra").status_code, 404)
        self.assertContains(self.client.get(richiesta.get_absolute_url()), "Tolto il file carta.png")
        self.entra("admin")
        allega = lambda file: self.client.post(f"/attivita/{compila.pk}/allegati/", {"campo": "documento", "file": file, "togli": giusta.pk})
        self.assertContains(allega(SimpleUploadedFile("x.pdf", b"%PDF")), "Scegli un&#x27;immagine")
        self.assertRedirects(allega(figura("terza.webp", "WEBP")), richiesta.get_absolute_url())
        self.assertEqual([f.nome for f in Richiesta.objects.get().immagini()["documento"]], ["terza.webp"])
        self.client.post(f"/attivita/{compila.pk}/allegati/", {"togli": Allegato.objects.get(nome="terza.webp").pk})
        self.assertEqual(Richiesta.objects.get().immagini(), {})

    def test_non_e_un_dato_per_bivi_e_colonne(self):
        with self.assertRaises(DefinizioneNonValida):
            esamina(BPMN.replace("copertura == 'presente'", "documento == 'x'"), con_immagine())
        moduli = con_immagine()
        moduli["attivita"]["compila"]["campi"].append({"nome": "righe", "etichetta": "Righe", "tipo": "tabella", "colonne": [DOCUMENTO]})
        with self.assertRaisesRegex(DefinizioneNonValida, "colonna"):
            esamina(BPMN, moduli)

    def test_tabelle(self):
        self.nuova(documento=figura())
        self.assertContains(self.pagina("admin", f"/tabelle/?processo={self.processo.pk}&vista=richieste&per={self.processo.pk}:richieste&campo=c:documento"), "carta.png")
