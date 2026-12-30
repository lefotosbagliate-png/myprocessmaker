// Variabili di un'attività: valori che si memorizzano quando il modulo viene inviato. Le voci sono le stesse di `variabili.py`.
import { ALLEGATI, el, leggiImporto, menu, nomeInterno, riga, scriviImporto, totali } from "./comuni.js";
import { FORMATI, t } from "../lingua.js";

const SISTEMA = [
  [t("Chi compila il modulo"), {
    "utente:persona": [t("La persona (utente)"), "persona"], "utente:id": [t("Id dell'utente"), "numero"], "utente:username": [t("Nome utente"), "testo"],
    "utente:nome": [t("Nome"), "testo"], "utente:cognome": [t("Cognome"), "testo"], "utente:nome_completo": [t("Nome e cognome"), "testo"],
    "utente:email": [t("Indirizzo email"), "email"],
  }],
  [t("Quando viene inviato"), {
    "compilazione:data": [t("Data"), "data"], "compilazione:ora": [t("Ora"), "testo"], "compilazione:data_ora": [t("Data e ora"), "testo"],
  }],
  [t("Richiesta"), {
    "richiedente:persona": [t("Chi ha avviato la richiesta"), "persona"], "richiesta:numero": [t("Numero della richiesta"), "numero"],
    "richiesta:data": [t("Data di avvio"), "data"],
  }],
];
const DEL_PROGRAMMA = Object.assign({}, ...SISTEMA.map(([, voci]) => voci));
const DI_PERSONE = new Set(["utente:persona", "utente:id", "richiedente:persona"]);
const FISSI = { testo: t("Testo"), numero: t("Numero"), importo: t("Importo ({valuta})", { valuta: FORMATI.valuta }), data: t("Data"), casella: t("Sì o no") };
const VUOTI = { testo: "", numero: 0, importo: 0, data: () => new Date().toLocaleDateString("sv"), casella: true };

// Una variabile descritta come un campo. `origini` sono i dati da cui può prendere il valore, per nome.
export function voceVariabile(v, origini) {
  const comune = { nome: v.nome, etichetta: v.etichetta, variabile: true };
  if (v.origine === "valore") return { ...comune, tipo: v.tipo };
  if (DEL_PROGRAMMA[v.origine]) return { ...comune, tipo: DEL_PROGRAMMA[v.origine][1] };
  const { tipo = "testo", scelte, unita } = origini.get(v.origine.slice(6)) ?? {};
  return { ...comune, tipo, ...(scelte && { scelte }), ...(unita && { unita }) };
}

export function variabiliDiPersone(moduli) {
  const trovate = new Map();
  for (const s of Object.values(moduli.attivita)) for (const v of s.variabili ?? []) if (DI_PERSONE.has(v.origine)) trovate.set(v.nome, v.etichetta);
  return [...trovate];
}

function tutte(moduli) { return Object.values(moduli.moduli.attivita).flatMap((s) => s.variabili ?? []); }

export function aggiungiVariabile(moduli, gia = null) {
  const nuova = gia ? structuredClone(gia) : { nome: nomeInterno("variabile", moduli.nomiUsati()), etichetta: t("Nuova variabile"), origine: "utente:persona" };
  if (!gia) moduli.nuovi.add(nuova.nome);
  moduli.scelto = null;
  moduli.modifica(() => { (moduli.scheda.variabili ??= []).push(nuova); });
  moduli.segna();
  const riquadro = [...moduli.pannello.querySelectorAll(".variabile")].at(-1);
  riquadro?.scrollIntoView({ block: "nearest" });
  if (!gia) riquadro?.querySelector("input").select();
}

// Il nome si legge uguale ovunque: se la variabile è impostata in più attività, cambia in tutte.
function cambiaEtichetta(moduli, variabile, etichetta) {
  const vecchio = variabile.nome, uguali = tutte(moduli).filter((v) => v.nome === vecchio);
  for (const v of uguali) v.etichetta = etichetta;
  if (!moduli.nuovi.has(vecchio) || moduli.inCondizioni([vecchio])) return;
  const usati = moduli.nomiUsati();
  usati.delete(vecchio);
  const nuovo = nomeInterno(etichetta || "variabile", usati);
  if (nuovo === vecchio) return;
  for (const v of uguali) v.nome = nuovo;
  for (const s of Object.values(moduli.moduli.attivita)) if (s.assegnata_a_variabile === vecchio) s.assegnata_a_variabile = nuovo;
  moduli.nuovi.delete(vecchio);
  moduli.nuovi.add(nuovo);
  moduli.rinominaNeiDocumenti(vecchio, nuovo);
  moduli.rinominaNelleFormule(vecchio, nuovo);
  moduli.storia.at(-1).nomi.push([vecchio, nuovo]);
}

function sceltaOrigine(moduli, v, cambia) {
  const voce = (valore, testo) => el("option", { value: valore }, testo);
  const gruppo = (nome, voci) => voci.length > 0 && el("optgroup", { label: nome }, voci.map(([valore, testo]) => voce(valore, testo)));
  const campi = moduli.campi().filter((c) => !c.variabile), qui = (c) => c.codice === moduli.attiva;
  const nome = v.origine.startsWith("campo:") ? v.origine.slice(6) : null;
  const scelta = el("select", { onchange: (e) => cambia(e.target.value) }, voce("valore", t("Un valore fisso")),
    SISTEMA.map(([titolo, voci]) => gruppo(titolo, Object.entries(voci).map(([k, [testo]]) => [k, testo]))),
    gruppo(t("Campi di questo modulo"), moduli.scheda.campi.length ? campiPropri(moduli).map((c) => [`campo:${c.nome}`, c.etichetta]) : []),
    gruppo(t("Dati già inseriti"), campi.filter((c) => c.attivita && !qui(c)).map((c) => [`campo:${c.nome}`, `${c.etichetta} (${c.attivita})`])),
    gruppo(t("Valori da impostare"), moduli.moduli.parametri.map((p) => [`campo:${p.nome}`, p.etichetta])),
    nome && !campi.some((c) => c.nome === nome) && !campiPropri(moduli).some((c) => c.nome === nome) && voce(v.origine, t("{campo} (non esiste più)", { campo: nome })));
  scelta.value = v.origine;
  return scelta;
}

function campiPropri(moduli) {
  return moduli.scheda.campi.filter((c) => !["titolo", "testo_fisso"].includes(c.tipo) && !ALLEGATI.has(c.tipo)).flatMap((c) => (c.tipo === "tabella" ? totali(c) : [c]));
}

function valoreFisso(v, imposta) {
  if (v.tipo === "casella") return menu([["si", t("Sì")], ["no", t("No")]], v.valore ? "si" : "no", (x) => imposta(x === "si"));
  return el("input", { type: v.tipo === "data" ? "date" : "text", value: v.tipo === "importo" ? scriviImporto(v.valore) : v.valore, inputMode: v.tipo === "importo" ? "decimal" : v.tipo === "numero" ? "numeric" : "text",
    onchange: (e) => {
      const testo = e.target.value.trim();
      const nuovo = v.tipo === "importo" ? leggiImporto(testo) : v.tipo === "numero" ? (/^-?\d{1,14}$/.test(testo) ? Number(testo) : null) : v.tipo === "data" ? testo || null : e.target.value;
      e.target.setCustomValidity(nuovo === null ? (v.tipo === "data" ? t("Scrivi una data") : t("Scrivi un numero valido")) : "");
      if (nuovo === null) e.target.reportValidity(); else imposta(nuovo);
    } });
}

export function pannelloVariabili(moduli) {
  const s = moduli.scheda, elenco = s.variabili ?? [], qui = new Set(elenco.map((v) => v.nome));
  const altrove = [...new Map(tutte(moduli).filter((v) => !qui.has(v.nome)).map((v) => [v.nome, v])).values()];
  const togli = (i) => moduli.modifica(() => { elenco.splice(i, 1); if (!elenco.length) delete s.variabili; });
  return [el("h2", { id: "variabili" }, t("Variabili da memorizzare")),
    el("p", { className: "tenue" }, t("Prendono il valore da sole quando il modulo viene inviato. Chi compila non le vede nel modulo; dopo si usano nelle attività successive, nei bivi, nei documenti e nelle email.")),
    ...elenco.map((v, i) => el("fieldset", { className: "campo colonna-tabella variabile", ariaLabel: t("Variabile {nome}", { nome: v.etichetta }) },
      riga(t("Nome della variabile"), el("input", { value: v.etichetta, maxLength: 200, oninput: (e) => moduli.modifica(() => cambiaEtichetta(moduli, v, e.target.value), `${moduli.attiva}.variabile${i}`) })),
      riga(t("Valore da memorizzare"), sceltaOrigine(moduli, v, (origine) => moduli.modifica(() => {
        v.origine = origine;
        if (origine === "valore") { v.tipo = "testo"; v.valore = ""; } else { delete v.tipo; delete v.valore; }
      })), DI_PERSONE.has(v.origine) ? t("Si conserva l'id dell'utente. A questa variabile si può assegnare un'attività successiva, in «Chi la svolge».") : null),
      v.origine === "valore" && riga(t("Tipo"), menu(Object.entries(FISSI), v.tipo, (tipo) => moduli.modifica(() => {
        v.tipo = tipo;
        v.valore = typeof VUOTI[tipo] === "function" ? VUOTI[tipo]() : VUOTI[tipo];
      }))),
      v.origine === "valore" && riga(t("Valore"), valoreFisso(v, (valore) => moduli.modifica(() => { v.valore = valore; }))),
      el("button", { type: "button", className: "link", ariaLabel: t("Elimina la variabile {nome}", { nome: v.etichetta }), onclick: () => togli(i) }, t("Elimina")))),
    el("button", { type: "button", className: "secondario piccolo", id: "aggiungi-variabile", onclick: () => aggiungiVariabile(moduli) }, t("Aggiungi una variabile")),
    altrove.length > 0 && riga(t("Oppure cambia il valore di una già definita"), menu([["", t("Scegli...")], ...altrove.map((v) => [v.nome, v.etichetta])], "",
      (nome) => nome && aggiungiVariabile(moduli, altrove.find((v) => v.nome === nome))), t("Dopo questa attività varrà il nuovo valore."))].filter(Boolean);
}

// «Assegnata a»: la scelta della variabile e che cosa succede se non contiene nessuno.
export function sceltaAssegnazione(moduli) {
  const s = moduli.scheda, persone = variabiliDiPersone(moduli.moduli);
  const aiuto = t("Se la variabile è vuota o l'utente non è più attivo, l'attività va all'amministratore come da assegnare. Succede lo stesso se una delle regole qui sotto esclude quella persona, per esempio perché ha avviato la richiesta.");
  if (!persone.length) return el("p", { className: "messaggio" }, t("Nessuna variabile contiene una persona. Aggiungine una in un'attività precedente, scegliendo «La persona (utente)»."));
  const voci = persone.some(([n]) => n === s.assegnata_a_variabile) ? persone : [["", t("Scegli...")], ...persone];
  return riga(t("Variabile"), menu(voci, persone.some(([n]) => n === s.assegnata_a_variabile) ? s.assegnata_a_variabile : "", (nome) => moduli.modifica(() => { s.assegnata_a_variabile = nome; })), aiuto);
}
