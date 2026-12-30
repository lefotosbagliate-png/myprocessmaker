"""I moduli di una richiesta già avviata dopo una nuova pubblicazione.

Il disegno resta quello dell'avvio. I passi già completati tengono i loro campi; gli altri prendono quelli pubblicati adesso, e in più
quelli tolti di cui la richiesta ha ancora bisogno: per un bivio, una formula, un'email, o perché contengono già un dato.
"""

import re

from . import formule, variabili
from .definizione import totali, voci_dati

CHI_LA_SVOLGE = ("al_richiedente", "assegnata_a_variabile", "assegnata_a_gruppo", "assegnata_a_utente", "non_richiedente", "diverso_da", "annullabile", "ripropone")
PAROLA = re.compile(r"[A-Za-z_]\w*", re.ASCII)


def _nomi(campo):
    return {campo["nome"], *(t["nome"] for t in totali(campo))}


def _tipi(campo):
    return {campo["nome"]: campo["tipo"], **{t["nome"]: t["tipo"] for t in totali(campo)}}


def _formule(campo):
    return {n for v in (campo, *(campo.get("colonne") or [])) for n in formule.nomi(v.get("formula", ""))}


def _usati_nelle_condizioni(testi):
    """I campi usati nelle condizioni, senza i valori scritti fra virgolette."""
    return {n for testo in testi for n in PAROLA.findall(re.sub(r"'[^']*'|\"[^\"]*\"", " ", testo))}


class Unione:
    """`ferme` sono le attività completate, `aperte` quelle di cui non cambia chi le svolge.

    `condizioni` sono quelle dei bivi della richiesta, `condizioni_nuove` quelle del disegno pubblicato. `inseriti` dice, per le attività
    che si stanno rifacendo, quali campi hanno già un dato.
    """

    def __init__(self, vecchi, nuovi, *, disegno, ferme, aperte, condizioni, condizioni_nuove, inseriti, con_valore):
        self.vecchie, self.nuove = vecchi.get("attivita", {}), nuovi.get("attivita", {})
        self.moduli_vecchi, self.moduli_nuovi = vecchi, nuovi
        self.codici = [*self.vecchie, *(c for c in self.nuove if c in disegno and c not in self.vecchie)]
        self.ferme, self.aperte, self.inseriti, self.con_valore = ferme, aperte, inseriti, con_valore
        self.mobili = [c for c in self.codici if c in self.nuove and c not in ferme]
        self.vincolati = _usati_nelle_condizioni(set(condizioni) - set(condizioni_nuove))  # il nuovo disegno non garantisce più per loro
        self.usati = _usati_nelle_condizioni(condizioni) | {
            n for e in vecchi.get("email", []) for n in re.findall(r"campo:(\w+)", repr(e))} | {
            e["solo_se"]["campo"] for e in vecchi.get("email", []) if e.get("solo_se")}
        for codice in self.codici:
            if codice not in self.nuove or codice in aperte:
                self.usati |= {self.vecchie.get(codice, {}).get("assegnata_a_variabile")} - {None}
            if codice not in self.nuove:
                self.usati |= {n for c in self._campi_vecchi(codice) for n in _formule(c)}
        self.fissi = {p["nome"]: p["tipo"] for p in vecchi.get("parametri", [])}
        for codice in self.codici:
            if codice not in self.mobili:
                for campo in self._campi_vecchi(codice):
                    self.fissi |= _tipi(campo)

    def _campi_vecchi(self, codice):
        return self.vecchie.get(codice, {}).get("campi", [])

    def moduli(self):
        while True:  # ciò che si tiene può avere bisogno di altro
            prima = len(self.usati), len(self.fissi)
            campi = {codice: self._campi(codice) for codice in self.mobili}
            for variabile in (v for s in self.vecchie.values() for v in s.get("variabili", [])):
                if variabile["nome"] in self.usati and variabili.campo(variabile):
                    self.usati.add(variabili.campo(variabile))
            if prima == (len(self.usati), len(self.fissi)):
                break
        self._togli_impossibili(campi)
        definite = self._variabili({c: campi.get(c, self._campi_vecchi(c)) for c in self.codici})
        schede = {}
        for codice in self.codici:
            vecchia, nuova = self.vecchie.get(codice, {}), self.nuove.get(codice)
            scheda = vecchia if nuova is None or codice in self.ferme else {**nuova, "campi": campi[codice]}
            chi = vecchia if nuova is None or codice in self.aperte else nuova
            scheda = {k: v for k, v in scheda.items() if k not in CHI_LA_SVOLGE and k != "variabili"} | {
                k: v for k, v in chi.items() if k in CHI_LA_SVOLGE}
            if scheda.get("campo_esito") and not any(c["nome"] == scheda["campo_esito"] and c["tipo"] == "scelta" for c in scheda.get("campi", [])):
                del scheda["campo_esito"]
            schede[codice] = scheda | ({"variabili": definite[codice]} if definite.get(codice) else {})
        return {**self.moduli_vecchi, "attivita": schede, "parametri": self._parametri(schede)}

    def _campi(self, codice):
        vecchi, scelti = {c["nome"]: c for c in self._campi_vecchi(codice)}, []
        for campo in self.nuove[codice].get("campi", []):
            vecchio = vecchi.get(campo["nome"])
            if vecchio:
                campo = self._scegli(codice, vecchio, campo)
            if self._si_scontra(campo):  # lo stesso nome indica già un dato di un altro tipo
                campo = vecchio if vecchio and not self._si_scontra(vecchio) else None
            if campo:
                scelti.append(campo)
        posto = 0
        for nome, vecchio in vecchi.items():
            presente = next((i for i, c in enumerate(scelti) if c["nome"] == nome), None)
            if presente is None and (_nomi(vecchio) & self.usati or nome in self.inseriti.get(codice, ())) and not self._si_scontra(vecchio):
                self._tieni(vecchio)
                scelti.insert(posto, vecchio)
                presente = posto
            if presente is not None:
                posto = presente + 1
        return scelti

    def _scegli(self, codice, vecchio, nuovo):
        """La definizione nuova, se la richiesta può proseguire anche con quella."""
        diverso = vecchio["tipo"] != nuovo["tipo"]
        if diverso and vecchio["nome"] in self.inseriti.get(codice, ()) or (_nomi(vecchio) & self.usati) - _nomi(nuovo):
            return self._tieni(vecchio)
        if not _nomi(vecchio) & self.vincolati:
            return nuovo
        valori = [{s[0] for s in c.get("scelte") or []} for c in (vecchio, nuovo)]
        if diverso or valori[0] != valori[1] or vecchio["tipo"] == "tabella":
            return self._tieni(vecchio)
        regole = ("obbligatorio", "obbligatorio_se", "formula")
        return self._tieni({k: v for k, v in nuovo.items() if k not in regole} | {k: v for k, v in vecchio.items() if k in regole})

    def _tieni(self, campo):
        self.fissi |= _tipi(campo)
        self.usati |= _formule(campo) - set(c["nome"] for c in campo.get("colonne") or [])
        if campo.get("obbligatorio_se"):
            self.usati.add(campo["obbligatorio_se"]["campo"])
        return campo

    def _si_scontra(self, campo):
        return any(self.fissi.get(nome, tipo) != tipo for nome, tipo in _tipi(campo).items())

    def voci(self, campi):
        """Tutti i dati che una formula può citare, compresi quelli che in questa richiesta non ci sono: valgono come non compilati."""
        schede = {c: {**self.vecchie.get(c, {}), "campi": campi.get(c, self._campi_vecchi(c))} for c in self.codici}
        return voci_dati(self.moduli_nuovi) | voci_dati({**self.moduli_vecchi, "attivita": schede})

    def _togli_impossibili(self, campi):
        voci = self.voci(campi)
        for codice, elenco in campi.items():
            vecchi, buoni = {c["nome"]: c for c in self._campi_vecchi(codice)}, []
            for campo in elenco:
                if "formula" in campo:
                    campo = next((c for c in (campo, vecchi.get(campo["nome"])) if c and self._funziona(c, voci)), None)
                if campo and campo.get("obbligatorio_se") and not any(
                        c["nome"] == campo["obbligatorio_se"]["campo"] and c["tipo"] == "scelta" for c in buoni):
                    campo = {k: v for k, v in campo.items() if k != "obbligatorio_se"}
                if campo:
                    buoni.append(campo)
            campi[codice] = buoni

    @staticmethod
    def _funziona(campo, voci):
        if "formula" not in campo:
            return True
        try:
            formule.controlla(campo, voci)
        except formule.FormulaNonValida:
            return False
        return True

    def _variabili(self, campi):
        """Le variabili pubblicate adesso, più quelle dell'avvio che servono ancora o che hanno già un valore."""
        di_prima = {v["nome"] for s in self.vecchie.values() for v in s.get("variabili", [])}
        di_adesso = {v["nome"] for s in self.nuove.values() for v in s.get("variabili", [])}
        tenute = {n for n in di_prima if n in self.vincolati or n not in di_adesso and (n in self.usati or n in self.con_valore)}
        occupati = {n for elenco in campi.values() for c in elenco for n in _nomi(c)} | {p["nome"] for p in self.moduli_vecchi.get("parametri", [])}
        return {codice: [v for v in self.vecchie.get(codice, {}).get("variabili", []) if v["nome"] in tenute]
                + [v for v in self.nuove.get(codice, {}).get("variabili", []) if v["nome"] not in tenute | occupati]
                for codice in self.codici}

    def _parametri(self, schede):
        """I valori da impostare dell'avvio, più quelli aggiunti dopo."""
        vecchi = self.moduli_vecchi.get("parametri", [])
        occupati = {p["nome"] for p in vecchi} | {n for s in schede.values() for c in s.get("campi", []) for n in _nomi(c)} | {
            v["nome"] for s in schede.values() for v in s.get("variabili", [])}
        return vecchi + [p for p in self.moduli_nuovi.get("parametri", []) if p["nome"] not in occupati]
