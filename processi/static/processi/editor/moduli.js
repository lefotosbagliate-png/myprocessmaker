// Editor dei moduli: ogni attività ha una scheda con campi, testi e regole.
import { ALLEGATI, el, leggiImporto, menu, nomeInterno, riga, scriviImporto, spunta, tipoDi, totali } from "./comuni.js";
import { FORMATI, t } from "../lingua.js";
import { aggiungiVariabile, pannelloVariabili, sceltaAssegnazione, variabiliDiPersone, voceVariabile } from "./variabili.js";
import { aggiornaNomi, assegnata, MODI, ritrova, sceltaDestinatario } from "./destinatari.js";

const TIPI = {
  testo: t("Testo breve"), testo_lungo: t("Testo lungo"), numero: t("Numero"), importo: t("Importo ({valuta})", { valuta: FORMATI.valuta }), data: t("Data"),
  scelta: t("Scelta"), lista: t("Lista da un elenco"), casella: t("Casella sì/no"), calcolato: t("Campo calcolato"), email: t("Indirizzo email"), allegato: t("Allegato"),
  allegati: t("Allegati multipli"), immagine: t("Immagine"), tabella: t("Tabella con righe"), titolo: t("Titolo di sezione"), testo_fisso: t("Testo informativo"),
};
const SENZA_DATO = new Set(["titolo", "testo_fisso"]);
const COLONNE = Object.fromEntries(["testo", "numero", "importo", "data", "scelta", "lista", "casella", "calcolato"].map((t) => [t, TIPI[t]]));
const RISULTATI = { numero: t("Numero intero"), importo: t("Importo ({valuta})", { valuta: FORMATI.valuta }), data: t("Data"), testo: t("Testo") };
const IN_FORMULA = new Set(["numero", "importo", "data", "testo", "testo_lungo", "email", "lista", "scelta", "persona"]);
const TIPI_VALORE = { importo: t("Importo ({valuta})", { valuta: FORMATI.valuta }), numero: t("Numero"), testo: t("Testo") };

export class Moduli {
  constructor({ elenco, foglio, pannello, valori, moduli, disegno, elenchi, unita, gruppi, utenti, amministraElenchi, anteprima, cambiato }) {
    Object.assign(this, { elenco, foglio, pannello, valori, disegno, elenchi, unita, gruppi, utenti, amministraElenchi, anteprima, cambiato });
    this.moduli = { parametri: moduli.parametri ?? [], attivita: moduli.attivita ?? {}, documenti: moduli.documenti ?? [], email: moduli.email ?? [] };
    aggiornaNomi(this);
    this.storia = [];
    this.nuovi = new Set(); // campi appena creati: il nome interno segue ancora l'etichetta
    this.richiesta = 0;
  }

  get scheda() {
    this.moduli.attivita[this.attiva] ??= { campi: [] };
    return (this.moduli.attivita[this.attiva].campi ??= [], this.moduli.attivita[this.attiva]);
  }
  get campo() { return this.scheda.campi.find((c) => c.nome === this.scelto); }

  // Campi e valori che una condizione può usare. Delle tabelle si usano i totali; nei documenti anche le tabelle intere.
  campi(conTabelle = false) {
    const visti = new Set();
    const compilati = this.disegno.attivita().flatMap((a) => (this.moduli.attivita[a.id]?.campi ?? [])
      .filter((c) => !SENZA_DATO.has(c.tipo) && !ALLEGATI.has(c.tipo))
      .flatMap((c) => (c.tipo !== "tabella" ? [c] : conTabelle ? [c, ...totali(c)] : totali(c))).map((c) => ({ ...c, attivita: a.nome, codice: a.id })));
    const origini = new Map([...compilati, ...this.moduli.parametri].map((c) => [c.nome, c]));
    const variabili = this.disegno.attivita().flatMap((a) => (this.moduli.attivita[a.id]?.variabili ?? []).map((v) => ({ ...voceVariabile(v, origini), attivita: a.nome, codice: a.id })));
    return [...compilati, ...this.moduli.parametri, ...variabili].filter((c) => !visti.has(c.nome) && visti.add(c.nome));
  }

  nomiUsati() {
    return new Set([...this.moduli.parametri, ...Object.values(this.moduli.attivita).flatMap((s) => s.variabili ?? []), ...Object.values(this.moduli.attivita).flatMap((s) => s.campi ?? []).flatMap((c) => [c, ...totali(c)])].map((c) => c.nome));
  }

  // Applica una modifica e la rende annullabile. Le digitazioni di seguito contano come una sola.
  modifica(fai, chiave = null) {
    if (!chiave || chiave !== this.ultimaChiave) this.ricorda();
    if (this.storia.length > 100) this.storia.shift();
    this.ultimaChiave = chiave;
    fai();
    this.cambiato();
    const attivita = this.disegno.attivita();
    this.elenco.querySelectorAll(".scelte-attivita .tenue").forEach((s, i) => { s.textContent = this.chi(attivita[i]); });
    this.disegnaFoglio();
    if (!chiave) this.disegnaPannello();
    else for (const t of this.pannello.querySelectorAll("textarea")) t.riallinea?.();
  }

  // I documenti hanno il loro «Annulla»: qui si ricordano solo i nomi dei campi cambiati, che anche loro usano.
  ricorda() {
    const { parametri, attivita } = this.moduli;
    this.storia.push({ prima: JSON.stringify({ parametri, attivita }), nomi: [] });
  }

  annulla() {
    if (!this.storia.length) return;
    const { prima, nomi } = this.storia.pop();
    for (const [vecchio, nuovo] of nomi.reverse()) this.rinominaNeiDocumenti(nuovo, vecchio);
    this.moduli = { ...JSON.parse(prima), documenti: this.moduli.documenti, email: this.moduli.email };
    this.ultimaChiave = null;
    this.cambiato();
    this.mostra();
    this.mostraValori();
  }

  // Prende il posto di tutto: si rifiuta un file che non ha la forma giusta.
  sostituisci(nuovi) {
    const oggetto = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
    const elenco = (x) => x === undefined || (Array.isArray(x) && x.every(oggetto));
    if (!oggetto(nuovi) || !oggetto(nuovi.attivita) || ![nuovi.parametri, nuovi.documenti, nuovi.email].every(elenco)
      || !Object.values(nuovi.attivita).every((s) => oggetto(s) && elenco(s.campi) && elenco(s.variabili))
      || ![...(nuovi.documenti ?? []), ...(nuovi.email ?? [])].every((d) => oggetto(d.contenuto))) return false;
    this.moduli = { parametri: nuovi.parametri ?? [], attivita: nuovi.attivita, documenti: nuovi.documenti ?? [], email: nuovi.email ?? [] };
    ritrova(this);
    this.storia = [];
    this.ultimaChiave = null;
    this.nuovi.clear();
    this.mostraValori();
    return true;
  }

  apri(id, campo = null) { this.attiva = id; this.scelto = campo; this.mostra(); }

  mostra() {
    const attivita = this.disegno.attivita();
    if (!attivita.some((a) => a.id === this.attiva)) { this.attiva = attivita[0]?.id; this.scelto = null; }
    this.elenco.replaceChildren(el("h2", {}, t("Attività¦plurale")), el("ul", { className: "scelte-attivita" }, attivita.map((a) =>
      el("li", {}, el("button", { type: "button", "aria-current": a.id === this.attiva ? "true" : null, onclick: () => this.apri(a.id) },
        a.nome, el("span", { className: "tenue" }, this.chi(a)))))));
    if (!this.attiva) {
      this.foglio.replaceChildren(el("p", { className: "vuoto" }, t("Aggiungi un'attività al disegno per creare il suo modulo.")));
      this.pannello.replaceChildren();
      return;
    }
    this.elenco.append(el("h2", {}, t("Aggiungi al modulo")), el("div", { className: "tipi" }, Object.entries(TIPI).map(([tipo, nome]) =>
      el("button", { type: "button", className: "secondario piccolo", draggable: true, onclick: () => this.aggiungi(tipo),
        ondragstart: (e) => { this.trascinato = { tipo }; e.dataTransfer.effectAllowed = "copyMove"; e.dataTransfer.setData("text/plain", nome); },
        ondragend: () => this.fineTrascinamento() }, nome))),
    el("h2", {}, t("Variabili")), el("div", { className: "tipi" }, el("button", { type: "button", className: "secondario piccolo", onclick: () => aggiungiVariabile(this) }, t("Aggiungi una variabile"))));
    this.attivitaCorrente = attivita.find((a) => a.id === this.attiva);
    this.disegnaFoglio();
    this.disegnaPannello();
  }

  assegnata(id, breve) { return assegnata(this, id, breve); }

  // Sotto il nome di ogni attività: a chi va.
  chi(attivita) { return assegnata(this, attivita.id) ?? (attivita.ruolo || t("nessun ruolo")); }

  aggiungi(tipo, posizione = null) {
    const etichetta = TIPI[tipo] === t("Titolo di sezione") ? t("Nuova sezione") : tipo === "testo_fisso" ? t("Scrivi qui le informazioni") : t("Nuovo campo: {tipo}", { tipo: TIPI[tipo].toLowerCase() });
    const campo = { nome: nomeInterno(SENZA_DATO.has(tipo) ? tipo : `campo ${tipo}`, this.nomiUsati()), etichetta, tipo };
    this.completaTipo(campo, tipo);
    if (tipo === "tabella") campo.colonne = this.colonneIniziali();
    this.nuovi.add(campo.nome);
    const dopo = this.scheda.campi.findIndex((c) => c.nome === this.scelto);
    this.modifica(() => {
      this.scheda.campi.splice(posizione ?? (dopo < 0 ? this.scheda.campi.length : dopo + 1), 0, campo);
      this.scelto = campo.nome;
    });
    this.pannello.querySelector("input, textarea")?.select();
  }

  // Le voci che valgono sia per i campi sia per le colonne di una tabella.
  completaTipo(voce, tipo) {
    voce.tipo = tipo === "calcolato" ? "numero" : tipo;
    if (tipo === "calcolato") { voce.formula ??= ""; delete voce.obbligatorio; delete voce.obbligatorio_se; } else delete voce.formula;
    if (voce.tipo !== "numero") delete voce.unita;
    if (tipo === "lista") voce.elenco ??= this.elenchi[0]?.codice ?? ""; else delete voce.elenco;
    if (tipo === "scelta") voce.scelte ??= [["prima", t("Prima scelta")], ["seconda", t("Seconda scelta")]]; else delete voce.scelte;
  }

  // I dati degli altri moduli, che un campo calcolato può usare.
  altre() {
    const propri = new Set(this.scheda.campi.flatMap((c) => [c, ...totali(c)]).map((c) => c.nome));
    return Object.fromEntries(this.campi().filter((c) => !propri.has(c.nome)).map((c) => [c.nome, c]));
  }

  sposta(nome, posizione) {
    const campi = this.scheda.campi, da = campi.findIndex((c) => c.nome === nome);
    const a = posizione > da ? posizione - 1 : posizione;
    if (da < 0 || a === da || a < 0 || a >= campi.length) return;
    this.modifica(() => campi.splice(a, 0, ...campi.splice(da, 1)));
  }

  // --- anteprima: la disegna il server, con lo stesso codice delle attività vere
  disegnaFoglio() {
    clearTimeout(this.attesa);
    this.attesa = setTimeout(() => this.aggiornaFoglio(), 120);
  }

  async aggiornaFoglio() {
    const numero = ++this.richiesta, id = this.attiva;
    if (!id) return;
    const risposta = await this.anteprima(this.scheda, this.altre());
    if (numero !== this.richiesta || !risposta) return;
    if (this.foglio.dataset.attivita !== id || !this.foglio.querySelector(".modulo")) {
      this.foglio.dataset.attivita = id;
      this.foglio.replaceChildren(el("div", { className: "testata" }, el("h1", {}), el("button", { type: "button", className: "secondario piccolo", onclick: () => this.annulla() }, t("Annulla l'ultima modifica"))),
        el("p", { className: "messaggio error", hidden: true }), el("div", { className: "modulo" }));
    }
    this.foglio.querySelector("h1").textContent = this.attivitaCorrente.nome;
    const avviso = this.foglio.querySelector(".messaggio"), modulo = this.foglio.querySelector(".modulo");
    avviso.hidden = !risposta.errore;
    avviso.textContent = risposta.errore ?? "";
    if (risposta.errore) return;
    modulo.innerHTML = risposta.html;
    modulo.classList.toggle("piena", this.scheda.larghezza === "piena");
    modulo.onclick = (e) => { if (!e.target.closest("[data-nome]")) this.scegli(null); };
    for (const c of modulo.querySelectorAll("input, textarea, select, button, a")) c.tabIndex = -1;
    const blocchi = [...modulo.querySelectorAll("[data-nome]")];
    blocchi.forEach((blocco, i) => this.preparaBlocco(blocco, i));
    const griglia = modulo.querySelector(".griglia");
    if (!blocchi.length) griglia.append(el("p", { className: "vuoto" }, t("Nessun campo: chi svolge l'attività preme solo il pulsante.")));
    griglia.ondragover = (e) => { if (this.trascinato) e.preventDefault(); };
    griglia.ondrop = (e) => { e.preventDefault(); this.lascia(this.scheda.campi.length); };
    const ripresi = Object.entries(this.moduli.attivita).filter(([id]) => id !== this.attiva).flatMap(([, s]) => s.campi ?? [])
      .filter((c) => (this.scheda.modificabili ?? []).includes(c.nome)).map((c) => c.etichetta);
    if (ripresi.length) modulo.prepend(el("p", { className: "ripresi" }, t("Prima di questi campi compaiono, già compilati e modificabili: {ripresi}.", { ripresi: ripresi.join(", ") })));
    this.segna();
  }

  preparaBlocco(blocco, i) {
    const nome = blocco.dataset.nome;
    Object.assign(blocco, { tabIndex: 0, draggable: true, title: t("Fai clic per modificare, trascina per spostare") });
    blocco.setAttribute("role", "button");
    blocco.setAttribute("aria-label", t("Modifica {campo}", { campo: this.scheda.campi[i]?.etichetta ?? "" }));
    blocco.onclick = (e) => { e.preventDefault(); e.stopPropagation(); this.scegli(nome); };
    blocco.onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); this.scegli(nome); }
      if (e.key === "Delete") this.elimina(nome);
      if (e.altKey && e.key === "ArrowUp") { e.preventDefault(); this.sposta(nome, i - 1); }
      if (e.altKey && e.key === "ArrowDown") { e.preventDefault(); this.sposta(nome, i + 2); }
    };
    blocco.ondragstart = (e) => { this.trascinato = { nome }; e.dataTransfer.effectAllowed = "copyMove"; e.dataTransfer.setData("text/plain", nome); };
    blocco.ondragend = () => this.fineTrascinamento();
    const dopo = (e) => { const r = blocco.getBoundingClientRect(); return e.clientY > r.top + r.height / 2; };
    blocco.ondragover = (e) => {
      if (!this.trascinato) return;
      e.preventDefault();
      this.togliSegni();
      blocco.classList.add(dopo(e) ? "sotto" : "sopra");
    };
    blocco.ondrop = (e) => { e.preventDefault(); e.stopPropagation(); this.lascia(dopo(e) ? i + 1 : i); };
  }

  lascia(posizione) {
    const { tipo, nome } = this.trascinato ?? {};
    this.fineTrascinamento();
    if (tipo) this.aggiungi(tipo, posizione);
    else if (nome) this.sposta(nome, posizione);
  }
  togliSegni() { this.foglio.querySelectorAll(".sopra, .sotto").forEach((b) => b.classList.remove("sopra", "sotto")); }
  fineTrascinamento() { this.trascinato = null; this.togliSegni(); }

  scegli(nome) { this.scelto = nome; this.ultimaChiave = null; this.segna(); this.disegnaPannello(); }
  segna() { this.foglio.querySelectorAll("[data-nome]").forEach((b) => b.classList.toggle("scelto", b.dataset.nome === this.scelto)); }

  elimina(nome) {
    this.modifica(() => {
      const s = this.scheda;
      s.campi = s.campi.filter((c) => c.nome !== nome);
      if (s.campo_esito === nome) delete s.campo_esito;
      for (const c of s.campi) if (c.obbligatorio_se?.campo === nome) delete c.obbligatorio_se;
      this.scelto = null;
    });
  }

  // --- pannello delle proprietà
  disegnaPannello() {
    if (!this.attiva) return;
    this.pannello.replaceChildren(...(this.campo ? this.schedaCampo(this.campo) : this.schedaAttivita()));
  }

  testo(oggetto, chiave, etichetta, { lungo = false, aiuto, dopo, ...opzioni } = {}) {
    return riga(etichetta, el(lungo ? "textarea" : "input", { value: oggetto[chiave] ?? "", ...(lungo ? { rows: 3 } : {}), ...opzioni,
      oninput: (e) => this.modifica(() => {
        if (e.target.value || chiave === "etichetta") oggetto[chiave] = e.target.value; else delete oggetto[chiave];
        dopo?.();
      }, `${oggetto.nome ?? this.attiva}.${chiave}`) }), aiuto);
  }

  segnala(oggetto, chiave, etichetta, aiuto) {
    return spunta(etichetta, Boolean(oggetto[chiave]), (v) => this.modifica(() => { if (v) oggetto[chiave] = true; else delete oggetto[chiave]; }), aiuto);
  }

  rinominaNeiDocumenti(vecchio, nuovo) {
    const segui = (blocco) => {
      if (blocco.type === "campo" && blocco.attrs.chiave === `campo:${vecchio}`) blocco.attrs.chiave = `campo:${nuovo}`;
      blocco.content?.forEach(segui);
    };
    for (const d of [...this.moduli.documenti, ...this.moduli.email]) {
      segui(d.contenuto);
      if (d.oggetto) segui(d.oggetto);
      if (d.a) d.a = d.a.map((a) => (a === `campo:${vecchio}` ? `campo:${nuovo}` : a));
      if (d.solo_se?.campo === vecchio) d.solo_se.campo = nuovo;
    }
  }

  // Cambia un nome interno e, con lui, quello dei totali della tabella, ovunque siano usati.
  rinominaTotali(campo, cambia) {
    const prima = totali(campo).map((t) => t.nome);
    cambia();
    totali(campo).forEach(({ nome }, i) => {
      if (nome === prima[i]) return;
      this.rinominaNeiDocumenti(prima[i], nome);
      this.rinominaNelleFormule(prima[i], nome);
      this.storia.at(-1).nomi.push([prima[i], nome]);
    });
  }

  inCondizioni(nomi) { return this.disegno.condizioni().some((t) => nomi.some((n) => new RegExp(`\\b${n}\\b`).test(t))); }

  rinomina(campo) {
    const vecchio = campo.nome;
    if (!this.nuovi.has(vecchio) || this.inCondizioni([vecchio, ...totali(campo).map((t) => t.nome)])) return;
    const usati = this.nomiUsati();
    usati.delete(vecchio);
    const nuovo = nomeInterno(campo.etichetta, usati);
    if (nuovo === vecchio) return;
    this.rinominaTotali(campo, () => { campo.nome = nuovo; });
    this.nuovi.delete(vecchio); this.nuovi.add(nuovo);
    for (const c of campo.colonne ?? []) if (this.nuovi.delete(`${vecchio}.${c.nome}`)) this.nuovi.add(`${nuovo}.${c.nome}`);
    for (const s of Object.values(this.moduli.attivita)) {
      if (s.campo_esito === vecchio) s.campo_esito = nuovo;
      for (const k of ["dati_visibili", "modificabili"]) if (s[k]) s[k] = s[k].map((n) => (n === vecchio ? nuovo : n));
      for (const c of s.campi ?? []) if (c.obbligatorio_se?.campo === vecchio) c.obbligatorio_se.campo = nuovo;
    }
    this.rinominaNeiDocumenti(vecchio, nuovo);
    this.rinominaNelleFormule(vecchio, nuovo);
    this.storia.at(-1).nomi.push([vecchio, nuovo]);
    if (this.scelto === vecchio) this.scelto = nuovo;
    this.ultimaChiave = `${nuovo}.etichetta`;
  }

  schedaCampo(campo) {
    const s = this.scheda, i = s.campi.indexOf(campo), dato = !SENZA_DATO.has(campo.tipo);
    const pezzi = [el("button", { type: "button", className: "link", onclick: () => this.scegli(null) }, t("Impostazioni dell'attività")),
      el("h2", {}, TIPI[tipoDi(campo)]),
      this.testo(campo, "etichetta", dato ? t("Etichetta") : t("Testo"), { lungo: campo.tipo === "testo_fisso", dopo: () => this.rinomina(campo) })];
    if (dato) {
      const compatibili = Object.entries(TIPI).filter(([t]) => !SENZA_DATO.has(t));
      pezzi.push(riga(t("Tipo"), menu(compatibili, tipoDi(campo), (tipo) => this.modifica(() => this.cambiaTipo(campo, tipo)))),
        this.testo(campo, "aiuto", t("Suggerimento sotto il campo")));
      if (campo.formula === undefined) pezzi.push(...this.obbligo(campo, i));
      else pezzi.push(...this.formula(campo, `${campo.nome}`, () => this.campi().filter((c) => c.nome !== campo.nome && !(c.variabile && c.codice === this.attiva))));
      if (campo.tipo === "numero") pezzi.push(this.sceltaUnita(campo));
      if (campo.tipo === "lista") pezzi.push(this.sceltaElenco(campo));
      if (campo.tipo === "allegati") pezzi.push(el("p", { className: "tenue" }, t("Chi compila può scegliere fino a 20 file, anche in più volte.")));
      if (campo.tipo === "immagine") pezzi.push(el("p", { className: "tenue" }, t("Chi compila carica la sua immagine: si vede ridotta nel modulo e nei passaggi successivi, e con un clic si apre a dimensione reale.")));
      if (campo.tipo === "scelta") pezzi.push(...this.scelte(campo));
      if (campo.tipo === "tabella") pezzi.push(this.colonne(campo));
    }
    pezzi.push(riga(t("Larghezza"), menu([["intera", t("Tutta la riga")], ["meta", t("Metà riga")]], campo.larghezza ?? "intera", (v) => this.modifica(() => {
      if (v === "meta") campo.larghezza = v; else delete campo.larghezza;
    }))));
    if (campo.nome === "oggetto") pezzi.push(el("p", { className: "tenue" }, t("Questo campo dà il titolo alla richiesta negli elenchi.")));
    pezzi.push(el("div", { className: "azioni avvolgi" },
      el("button", { type: "button", className: "secondario piccolo", disabled: i === 0, onclick: () => this.sposta(campo.nome, i - 1) }, t("Sposta su")),
      el("button", { type: "button", className: "secondario piccolo", disabled: i === s.campi.length - 1, onclick: () => this.sposta(campo.nome, i + 2) }, t("Sposta giù")),
      el("button", { type: "button", className: "pericolo piccolo", onclick: () => this.elimina(campo.nome) }, t("Elimina"))));
    return pezzi;
  }

  cambiaTipo(campo, tipo) {
    this.completaTipo(campo, tipo);
    if (tipo === "tabella") campo.colonne ??= this.colonneIniziali(); else delete campo.colonne;
    if (tipo !== "scelta") {
      delete campo.aspetto;
      if (this.scheda.campo_esito === campo.nome) delete this.scheda.campo_esito;
      for (const c of this.scheda.campi) if (c.obbligatorio_se?.campo === campo.nome) delete c.obbligatorio_se;
    }
  }

  obbligo(campo, i) {
    const precedenti = this.scheda.campi.slice(0, i).filter((c) => c.tipo === "scelta");
    const regola = campo.obbligatorio_se;
    const opzioni = [["no", t("No, è facoltativo")], ["si", t("Sì, sempre")]];
    if (precedenti.length || regola) opzioni.push(["se", t("Solo per certe scelte")]);
    const pezzi = [riga(t("Obbligatorio"), menu(opzioni, regola ? "se" : campo.obbligatorio ? "si" : "no", (v) => this.modifica(() => {
      delete campo.obbligatorio; delete campo.obbligatorio_se;
      if (v === "si") campo.obbligatorio = true;
      if (v === "se") campo.obbligatorio_se = { campo: precedenti[0].nome, valori: [precedenti[0].scelte[0][0]] };
    })), campo.tipo === "casella" ? t("Se è obbligatoria, bisogna spuntarla per proseguire.") : campo.tipo === "tabella" ? t("Se è obbligatoria, bisogna compilare almeno una riga.") : null)];
    if (regola) {
      const guida = precedenti.find((c) => c.nome === regola.campo);
      pezzi.push(riga(t("Dipende da"), menu(precedenti.map((c) => [c.nome, c.etichetta]), regola.campo, (nome) => this.modifica(() => {
        campo.obbligatorio_se = { campo: nome, valori: [] };
      }))));
      for (const [valore, etichetta] of guida?.scelte ?? []) pezzi.push(spunta(etichetta, regola.valori.includes(valore), (v) => this.modifica(() => {
        regola.valori = v ? [...regola.valori, valore] : regola.valori.filter((x) => x !== valore);
      })));
    }
    return pezzi;
  }

  sceltaUnita(voce) {
    const opzioni = [["", t("Nessuna")], ...this.unita];
    if (voce.unita && !this.unita.some(([codice]) => codice === voce.unita)) opzioni.push([voce.unita, voce.unita]);
    return riga(t("Unità di misura"), menu(opzioni, voce.unita ?? "", (codice) => this.modifica(() => { if (codice) voce.unita = codice; else delete voce.unita; })),
      t("Si legge accanto al numero, scritta nella lingua di chi guarda. Il valore non cambia."));
  }

  sceltaElenco(voce) {
    const opzioni = this.elenchi.map((e) => [e.codice, `${e.nome} (${e.quanti})`]);
    if (!this.elenchi.some((e) => e.codice === voce.elenco)) opzioni.unshift([voce.elenco, voce.elenco ? t("{elenco} (non esiste più)", { elenco: voce.elenco }) : t("Nessun elenco")]);
    const gestione = this.amministraElenchi ? el("p", { className: "tenue" }, t("I valori si cambiano in "), el("a", { href: this.amministraElenchi, target: "_blank" }, t("Amministrazione, Elenchi")),
      t(". Dopo aver creato un elenco ricarica questa pagina.")) : el("p", { className: "tenue" }, t("Gli elenchi li crea e li modifica l'amministratore."));
    return el("div", {}, riga(t("Elenco"), menu(opzioni, voce.elenco, (codice) => this.modifica(() => { voce.elenco = codice; }))), gestione);
  }

  // Formula di un campo o di una colonna: si scrive, oppure si compone scegliendo i campi.
  formula(voce, chiave, campi) {
    const opzioni = () => [["", t("Scegli un campo...")], ...campi().filter((c) => IN_FORMULA.has(c.tipo)).map((c) => [c.nome, c.attivita && c.codice !== this.attiva ? `${c.etichetta} (${c.attivita})` : c.etichetta])];
    const casella = el("textarea", { rows: 3, value: voce.formula, spellcheck: false, placeholder: "quantita * prezzo", oninput: () => this.modifica(() => { voce.formula = casella.value; }, `${chiave}.formula`) });
    const inserisci = menu(opzioni(), "", (nome) => {
      const { selectionStart: da, selectionEnd: a, value: testo } = casella;
      const prima = testo.slice(0, da), spazio = prima && !/[\s(]$/.test(prima) ? " " : "";
      casella.value = `${prima}${spazio}${nome}${testo.slice(a)}`;
      inserisci.value = "";
      this.modifica(() => { voce.formula = casella.value; }, `${chiave}.formula`);
      casella.focus();
      casella.setSelectionRange(da + spazio.length + nome.length, da + spazio.length + nome.length);
    });
    // Mentre si scrive un'etichetta può cambiare un nome interno: formula e menu lo seguono.
    casella.riallinea = () => {
      if (casella.value !== voce.formula) casella.value = voce.formula;
      inserisci.replaceChildren(...opzioni().map(([valore, testo]) => el("option", { value: valore }, testo)));
    };
    return [riga(t("Risultato"), menu(Object.entries(RISULTATI), voce.tipo, (tipo) => this.modifica(() => { voce.tipo = tipo; if (tipo !== "importo" && tipo !== "numero") delete voce.totale; if (tipo !== "numero") delete voce.unita; })),
      voce.tipo === "numero" ? t("Si arrotonda all'intero.") : null),
    riga(t("Formula"), casella, t("Si usano + - * / e le parentesi. Esempi: quantita * prezzo, imponibile * 22%, al - dal + 1 (giorni), nome + \" \" + cognome.")),
    riga(t("Inserisci nella formula"), inserisci)];
  }

  // Quando cambia un nome interno, le formule e le variabili che lo usano lo seguono. I testi tra virgolette restano com'erano.
  static cambiaNome(formula, vecchio, nuovo) {
    return formula.split(/("[^"]*"|'[^']*')/).map((p, i) => (i % 2 ? p : p.replace(new RegExp(`\\b${vecchio}\\b`, "g"), nuovo))).join("");
  }
  rinominaNelleFormule(vecchio, nuovo) {
    for (const s of Object.values(this.moduli.attivita)) {
      for (const c of s.campi ?? []) if (c.formula) c.formula = Moduli.cambiaNome(c.formula, vecchio, nuovo);
      for (const v of s.variabili ?? []) if (v.origine === `campo:${vecchio}`) v.origine = `campo:${nuovo}`;
    }
  }

  scelte(campo) {
    return [el("fieldset", { className: "campo" }, el("legend", {}, t("Scelte")), campo.scelte.map((scelta, i) => el("div", { className: "scelta-modificabile" },
      el("input", { value: scelta[1], ariaLabel: t("Scelta {i}", { i: i + 1 }), oninput: (e) => this.modifica(() => { scelta[1] = e.target.value; }, `${campo.nome}.scelta${i}`) }),
      el("button", { type: "button", className: "link", disabled: campo.scelte.length < 2, onclick: () => this.modifica(() => {
        campo.scelte.splice(i, 1);
        for (const c of this.scheda.campi) if (c.obbligatorio_se?.campo === campo.nome) c.obbligatorio_se.valori = c.obbligatorio_se.valori.filter((v) => v !== scelta[0]);
      }) }, t("Togli")))),
      el("button", { type: "button", className: "secondario piccolo", onclick: () => this.modifica(() => {
        campo.scelte.push([nomeInterno("scelta", new Set(campo.scelte.map((s) => s[0]))), t("Nuova scelta")]);
      }) }, t("Aggiungi scelta"))),
    riga(t("Aspetto"), menu([["elenco", t("Tutte le scelte visibili")], ["menu", t("Menu a tendina")]], campo.aspetto ?? "elenco", (v) => this.modifica(() => {
      if (v === "menu") campo.aspetto = v; else delete campo.aspetto;
    }))),
    spunta(t("È l'esito dell'attività"), this.scheda.campo_esito === campo.nome, (v) => this.modifica(() => {
      if (v) this.scheda.campo_esito = campo.nome; else delete this.scheda.campo_esito;
    }), t("La scelta fatta compare nello storico accanto al nome dell'attività."))];
  }

  // --- colonne di una tabella
  colonneIniziali() {
    return [{ nome: "descrizione", etichetta: t("Descrizione"), tipo: "testo", obbligatorio: true }, { nome: "quantita", etichetta: t("Quantità"), tipo: "numero" }];
  }

  colonne(campo) {
    const lista = campo.colonne, sposta = (i, passo) => this.modifica(() => lista.splice(i + passo, 0, ...lista.splice(i, 1)));
    const piccolo = (testo, onclick, disabled = false, className = "link") => el("button", { type: "button", className, disabled, onclick }, testo);
    return el("fieldset", { className: "campo" }, el("legend", {}, t("Colonne")), lista.map((c, i) => el("div", { className: "colonna-tabella" },
      riga(t("Colonna {i}", { i: i + 1 }), el("input", { value: c.etichetta, oninput: (e) => this.modifica(() => {
        c.etichetta = e.target.value;
        this.rinominaColonna(campo, c);
      }, `${campo.nome}.colonna${i}`) })),
      riga(t("Tipo"), menu(Object.entries(COLONNE), tipoDi(c), (tipo) => this.modifica(() => {
        this.completaTipo(c, tipo);
        if (c.tipo !== "importo" && c.tipo !== "numero") delete c.totale;
        if (tipo === "casella") delete c.obbligatorio;
      }))),
      ...(c.formula === undefined ? [] : this.formula(c, `${campo.nome}.colonna${i}`, () => lista.filter((x) => x !== c))),
      c.tipo === "numero" && this.sceltaUnita(c),
      c.tipo === "lista" && this.sceltaElenco(c),
      c.tipo === "scelta" && riga(t("Scelte, una per riga"), el("textarea", { rows: 3, value: c.scelte.map((s) => s[1]).join("\n"), onchange: (e) => this.modifica(() => {
        const usati = new Set();
        c.scelte = e.target.value.split("\n").map((t) => t.trim()).filter(Boolean).map((testo) => {
          const nome = c.scelte.find((s) => s[1] === testo && !usati.has(s[0]))?.[0] ?? nomeInterno(testo, new Set([...usati, ...c.scelte.map((s) => s[0])]));
          usati.add(nome);
          return [nome, testo];
        });
      }) })),
      c.tipo !== "casella" && c.formula === undefined && spunta(t("Obbligatoria in ogni riga"), Boolean(c.obbligatorio), (v) => this.modifica(() => { if (v) c.obbligatorio = true; else delete c.obbligatorio; })),
      (c.tipo === "importo" || c.tipo === "numero") && spunta(t("Mostra il totale"), Boolean(c.totale), (v) => this.modifica(() => { if (v) c.totale = true; else delete c.totale; })),
      el("div", { className: "azioni avvolgi" }, piccolo(t("Sposta prima"), () => sposta(i, -1), i === 0), piccolo(t("Sposta dopo"), () => sposta(i, 1), i === lista.length - 1),
        piccolo(t("Elimina"), () => this.modifica(() => lista.splice(i, 1)), lista.length < 2)))),
    piccolo(t("Aggiungi colonna"), () => {
      const nome = nomeInterno("colonna", new Set(lista.map((c) => c.nome)));
      this.nuovi.add(`${campo.nome}.${nome}`);
      this.modifica(() => lista.push({ nome, etichetta: t("Nuova colonna"), tipo: "testo" }));
      this.pannello.querySelectorAll(".colonna-tabella").item(lista.length - 1)?.querySelector("input").select();
    }, lista.length >= 10, "secondario piccolo"),
    el("p", { className: "tenue" }, t("I totali si possono usare nelle condizioni del disegno e nei documenti.")));
  }

  // Finché la colonna è nuova, il nome interno segue l'etichetta.
  rinominaColonna(campo, colonna) {
    const vecchio = `${campo.nome}.${colonna.nome}`;
    if (!this.nuovi.has(vecchio) || this.inCondizioni(totali(campo).map((t) => t.nome))) return;
    const nome = nomeInterno(colonna.etichetta, new Set(campo.colonne.filter((c) => c !== colonna).map((c) => c.nome)));
    if (nome === colonna.nome) return;
    this.nuovi.delete(vecchio);
    this.nuovi.add(`${campo.nome}.${nome}`);
    this.rinominaTotali(campo, () => {
      for (const c of campo.colonne) if (c.formula) c.formula = Moduli.cambiaNome(c.formula, colonna.nome, nome);
      colonna.nome = nome;
    });
  }

  schedaAttivita() {
    const s = this.scheda, { ruolo } = this.attivitaCorrente, altre = this.disegno.attivita().filter((a) => a.id !== this.attiva);
    const pezzi = [el("h2", {}, t("Schermata")),
      riga(t("Larghezza del modulo"), menu([["normale", t("Normale")], ["piena", t("Tutto lo schermo")]], s.larghezza ?? "normale", (v) => this.modifica(() => {
        if (v === "piena") s.larghezza = v; else delete s.larghezza;
      })), t("A tutto schermo i dati già inseriti e lo storico vanno sotto il modulo. Utile con tabelle di molte colonne.")),
      this.testo(s, "istruzioni", t("Istruzioni per chi la svolge"), { lungo: true }),
      this.testo(s, "pulsante", t("Testo del pulsante"), { placeholder: t("Completa"), maxLength: 60 }),
      riga(t("Dati già inseriti da mostrare"), menu([["tutti", t("Tutti")], ["alcuni", t("Solo quelli scelti")]], s.dati_visibili ? "alcuni" : "tutti", (v) => this.modifica(() => {
        if (v === "alcuni") s.dati_visibili = []; else delete s.dati_visibili;
      })), t("Lo storico completo resta comunque consultabile."))];
    const propri = new Set(s.campi.map((c) => c.nome));
    const altri = altre.flatMap((a) => (this.moduli.attivita[a.id]?.campi ?? []).filter((c) => !SENZA_DATO.has(c.tipo) && (c.tipo === "immagine" || !ALLEGATI.has(c.tipo)) && !propri.has(c.nome)));
    if (s.dati_visibili) {
      pezzi.push(...altri.map((c) => spunta(c.etichetta, s.dati_visibili.includes(c.nome), (v) => this.modifica(() => {
        s.dati_visibili = v ? [...s.dati_visibili, c.nome] : s.dati_visibili.filter((n) => n !== c.nome);
      }))));
    }
    const correggibili = altri.filter((c) => c.formula === undefined && !ALLEGATI.has(c.tipo));
    if (correggibili.length) {
      const scelti = s.modificabili ?? [];
      pezzi.push(el("fieldset", { className: "campo" }, el("legend", {}, t("Dati già inseriti che qui si possono correggere")),
        correggibili.map((c) => spunta(c.etichetta, scelti.includes(c.nome), (v) => this.modifica(() => {
          const nuovi = v ? [...scelti, c.nome] : scelti.filter((n) => n !== c.nome);
          if (nuovi.length) s.modificabili = nuovi; else delete s.modificabili;
        }))), el("p", { className: "tenue" }, t("Compaiono nel modulo già compilati. Lo storico conserva anche il valore precedente. I campi calcolati che ne dipendono si aggiornano da soli."))));
    }
    pezzi.push(...pannelloVariabili(this), el("h2", {}, t("Chi la svolge")), riga(t("Assegnata a"), menu([["ruolo", t("Una persona con il ruolo {ruolo}", { ruolo: ruolo || t("(manca la corsia)") })], ["richiedente", t("Chi ha avviato la richiesta")], ["gruppo", t("Una persona di un altro gruppo")], ["utente", t("Un utente preciso")], ["variabile", t("La persona in una variabile")]],
      s.al_richiedente ? "richiedente" : MODI.find((m) => s[`assegnata_a_${m}`] !== undefined) ?? "ruolo", (v) => this.modifica(() => {
        delete s.al_richiedente; for (const m of MODI) delete s[`assegnata_a_${m}`];
        if (v === "richiedente") { s.al_richiedente = true; delete s.non_richiedente; delete s.diverso_da; }
        else { delete s.annullabile; delete s.ripropone; }
        if (v === "variabile") s.assegnata_a_variabile = variabiliDiPersone(this.moduli)[0]?.[0] ?? "";
        if (v === "gruppo" || v === "utente") s[`assegnata_a_${v}`] = { id: null, nome: "" };
      }))));
    if (s.assegnata_a_gruppo) pezzi.push(sceltaDestinatario(this, "gruppo"));
    if (s.assegnata_a_utente) pezzi.push(sceltaDestinatario(this, "utente"));
    if (s.assegnata_a_variabile !== undefined) pezzi.push(sceltaAssegnazione(this),
      this.segnala(s, "ripropone", t("Ripropone i dati già inseriti"), t("Utile se la richiesta può tornare indietro per correzioni.")));
    if (s.al_richiedente) {
      pezzi.push(this.segnala(s, "ripropone", t("Ripropone i dati già inseriti"), t("Utile se la richiesta può tornare indietro per correzioni.")),
        this.segnala(s, "annullabile", t("Da qui può annullare la richiesta")));
    } else {
      pezzi.push(this.segnala(s, "non_richiedente", t("Non può svolgerla chi ha avviato la richiesta")));
      if (altre.length) pezzi.push(el("fieldset", { className: "campo" }, el("legend", {}, t("Deve essere una persona diversa da chi ha svolto")),
        altre.map((a) => spunta(a.nome, (s.diverso_da ?? []).includes(a.id), (v) => this.modifica(() => {
          const scelte = (s.diverso_da ?? []).filter((x) => x !== a.id);
          if (v) scelte.push(a.id);
          if (scelte.length) s.diverso_da = scelte; else delete s.diverso_da;
        })))));
    }
    return pezzi;
  }

  // --- valori che l'amministrazione può cambiare senza ripubblicare
  mostraValori() {
    const cambia = (fai) => { this.ricorda(); this.ultimaChiave = null; fai(); this.cambiato(); };
    const parametri = this.moduli.parametri;
    this.valori.replaceChildren(
      el("p", {}, t("Sono valori da usare nelle condizioni, come una soglia di spesa. Dopo la pubblicazione si cambiano dall'amministrazione, senza toccare il disegno.")),
      el("ul", { className: "elenco" }, parametri.map((p, i) => el("li", {}, el("div", { className: "griglia" },
        riga(t("Nome"), el("input", { value: p.etichetta, onchange: (e) => cambia(() => { p.etichetta = e.target.value; }) })),
        el("div", { className: "meta" }, riga(t("Tipo"), menu(Object.entries(TIPI_VALORE), p.tipo, (tipo) => { cambia(() => { p.tipo = tipo; p.predefinito = tipo === "testo" ? "" : 0; }); this.mostraValori(); }))),
        el("div", { className: "meta" }, riga(t("Valore iniziale"), el("input", { value: p.tipo === "importo" ? scriviImporto(p.predefinito) : p.predefinito, onchange: (e) => {
          const testo = e.target.value;
          const nuovo = p.tipo === "testo" ? testo : p.tipo === "importo" ? leggiImporto(testo) : /^\d+$/.test(testo.trim()) ? Number(testo) : null;
          e.target.setCustomValidity(nuovo === null ? t("Scrivi un numero valido") : "");
          if (nuovo === null) e.target.reportValidity(); else cambia(() => { p.predefinito = nuovo; });
        } })))),
      el("button", { type: "button", className: "pericolo piccolo", onclick: () => { cambia(() => parametri.splice(i, 1)); this.mostraValori(); } }, t("Elimina"))))),
      el("button", { type: "button", onclick: () => {
        cambia(() => parametri.push({ nome: nomeInterno("valore", this.nomiUsati()), etichetta: t("Nuovo valore"), tipo: "importo", predefinito: 0 }));
        this.mostraValori();
      } }, t("Aggiungi un valore")));
    if (!parametri.length) this.valori.querySelector(".elenco").remove();
  }
}
