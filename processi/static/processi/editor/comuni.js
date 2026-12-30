// Funzioni condivise dagli editor.
import { CODICE, FORMATI, t } from "../lingua.js";

export function el(nome, attributi = {}, ...figli) {
  const nodo = document.createElement(nome);
  for (const [chiave, valore] of Object.entries(attributi)) {
    if (chiave.startsWith("on")) nodo.addEventListener(chiave.slice(2), valore);
    else if (chiave in nodo && chiave !== "list") nodo[chiave] = valore;
    else if (valore !== false && valore != null) nodo.setAttribute(chiave, valore);
  }
  nodo.append(...figli.flat().filter((f) => f != null && f !== false));
  return nodo;
}

// Un campo calcolato ha il tipo del suo risultato e, in più, una formula.
export const tipoDi = (campo) => (campo.formula === undefined ? campo.tipo : "calcolato");
export const ALLEGATI = new Set(["allegato", "allegati", "immagine"]);

// Come `totali` in definizione.py: i totali di una tabella sono dati a sé, usabili in condizioni e documenti.
export function totali(campo) {
  return (campo.colonne ?? []).filter((c) => c.totale && (c.tipo === "importo" || c.tipo === "numero"))
    .map((c) => ({ nome: `${campo.nome}_${c.nome}_totale`, etichetta: t("{etichetta}: totale {etichetta2}", { etichetta: campo.etichetta, etichetta2: c.etichetta }), tipo: c.tipo, unita: c.unita }));
}

let contatore = 0;
export function riga(etichetta, controllo, aiuto) {
  controllo.id ||= `controllo-${++contatore}`;
  return el("div", { className: "campo" }, el("label", { htmlFor: controllo.id }, etichetta), controllo,
    aiuto && el("p", { className: "tenue" }, aiuto));
}

export function spunta(etichetta, valore, cambia, aiuto) {
  return el("div", { className: "campo" },
    el("label", { className: "scelta" }, el("input", { type: "checkbox", checked: valore, onchange: (e) => cambia(e.target.checked) }), " ", etichetta),
    aiuto && el("p", { className: "tenue" }, aiuto));
}

export function menu(opzioni, valore, cambia) {
  const scelta = el("select", { onchange: (e) => cambia(e.target.value) },
    opzioni.map(([v, testo]) => el("option", { value: v }, testo)));
  scelta.value = valore;
  return scelta;
}

const RISERVATE = new Set(["and", "as", "assert", "async", "await", "break", "class", "continue", "def", "del", "elif",
  "else", "except", "finally", "for", "from", "global", "if", "import", "in", "is", "lambda", "nonlocal", "not", "or",
  "pass", "raise", "return", "try", "while", "with", "yield"]);

export function nomeInterno(etichetta, usati) {
  let base = etichetta.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 50);
  if (!base || /^\d/.test(base) || RISERVATE.has(base)) base = `campo_${base}`.replace(/_$/, "");
  let nome = base;
  for (let n = 2; usati.has(nome); n++) nome = `${base}_${n}`;
  return nome;
}

// Come `leggi_importo` in formati.py, con i segni della lingua in uso.
const alla = (segno) => segno.replace(/[.]/g, "\\.");
const { decimali, migliaia } = FORMATI, gruppi = migliaia.trim() ? `\\d{1,3}(?:${alla(migliaia)}\\d{3})+|` : "";
const IMPORTO = new RegExp(`^(?:(${gruppi}\\d+)(?:${alla(decimali)}(\\d{1,2}))?|(\\d+)${alla(decimali === "," ? "." : ",")}(\\d{1,2}))$`);
export function leggiImporto(testo) {
  const m = IMPORTO.exec(testo.replace(/\s/g, "").replace(FORMATI.valuta.trim(), "").replace("€", ""));
  if (!m) return null;
  return Number((m[1] ?? m[3]).replace(/\D/g, "")) * 100 + Number((m[2] ?? m[4] ?? "").padEnd(2, "0"));
}

export function scriviImporto(centesimi, formati = FORMATI) {
  if (centesimi < 0) return `-${scriviImporto(-centesimi, formati)}`;
  return String(Math.floor(centesimi / 100)).replace(/\B(?=(\d{3})+$)/g, formati.migliaia) + formati.decimali + String(centesimi % 100).padStart(2, "0");
}

export function conValuta(centesimi, formati = FORMATI) {
  if (!formati.valuta_prima) return `${scriviImporto(centesimi, formati)} ${formati.valuta}`;
  return (centesimi < 0 ? "-" : "") + formati.valuta + (/\p{L}$/u.test(formati.valuta) ? " " : "") + scriviImporto(Math.abs(centesimi), formati);
}

// `unita` è come la scrive il server: «giorno|giorni», oppure niente.
export function conUnita(numero, unita) {
  const [uno, tanti] = (unita ?? "").split("|");
  return unita ? `${numero} ${Math.abs(numero) === 1 ? uno : tanti ?? uno}` : String(numero);
}

// Una data in forma breve. Il formato è quello dei modelli di Django: d/m/Y.
export function scriviData(giorno, formati = FORMATI) {
  const numero = (n) => String(n).padStart(2, "0"), g = giorno.getUTCDate(), m = giorno.getUTCMonth(), a = String(giorno.getUTCFullYear()).padStart(4, "0");
  const nome = (come) => new Intl.DateTimeFormat(CODICE, { timeZone: "UTC", ...come }).format(giorno);
  const lettere = { d: () => numero(g), j: () => g, m: () => numero(m + 1), n: () => m + 1, Y: () => a, y: () => a.slice(-2), D: () => nome({ weekday: "short" }), l: () => nome({ weekday: "long" }),
    M: () => nome({ month: "short" }), b: () => nome({ month: "short" }), N: () => nome({ month: "short" }), F: () => nome({ month: "long" }), S: () => "" };
  return formati.data_breve.replace(/\\(.)|([a-zA-Z])/g, (_, fisso, lettera) => fisso ?? lettere[lettera]?.() ?? lettera);
}
export const dataEsempio = scriviData(new Date(Date.UTC(2026, 11, 28)));

export function scarica(nome, testo, tipo) {
  const indirizzo = URL.createObjectURL(new Blob([testo], { type: tipo }));
  el("a", { href: indirizzo, download: nome }).click();
  setTimeout(() => URL.revokeObjectURL(indirizzo), 1000);
}
