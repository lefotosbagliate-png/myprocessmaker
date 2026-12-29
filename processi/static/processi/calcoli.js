// Calcola le formule come `formule.py`: qui solo per mostrare il risultato mentre si compila, quello che vale lo calcola il server.
import { conUnita, conValuta, leggiImporto, scriviData } from "./editor/comuni.js";
import { FORMATI, FORMATI_PREDEFINITI, t } from "./lingua.js";

const GIORNO = 86400000;
const arrotonda = (v) => Math.sign(v) * Math.floor(Math.abs(v) + 0.5 + 1e-7);

const inData = (v, formati) => {
  const d = new Date(v * GIORNO);
  return Number.isNaN(d.getTime()) ? "" : scriviData(d, formati);
};

function inTesto(genere, v, formati) {
  if (v === null) return "";
  if (genere === "t") return v;
  if (genere === "d") return inData(Math.floor(v), formati);
  const centesimi = arrotonda(v * 100);
  if (genere === "e") return conValuta(centesimi, formati);
  return String(centesimi / 100).replace(".", formati.decimali);
}

// `leggi(nome, genere)` dà il valore di un campo.
function valuta(nodo, leggi) {
  if ("c" in nodo) return leggi(nodo.c, nodo.k);
  if ("v" in nodo) {
    if (nodo.v === null || nodo.k === "t") return nodo.v;
    const [sopra, sotto = 1] = String(nodo.v).split("/").map(Number);
    return sopra / sotto;
  }
  const a = valuta(nodo.a, leggi), b = valuta(nodo.b, leggi);
  if (nodo.k === "t") return inTesto(nodo.a.k, a, FORMATI_PREDEFINITI) + inTesto(nodo.b.k, b, FORMATI_PREDEFINITI); // un testo resta nei dati: non segue chi compila
  if (a === null || b === null || (nodo.o === "/" && b === 0)) return null;
  return { "+": a + b, "-": a - b, "*": a * b, "/": a / b }[nodo.o];
}

function delControllo(controlli, genere) {
  const c = controlli[0];
  if (!c) return genere === "t" ? "" : genere === "d" ? null : 0;
  if (genere === "t") {
    if (c.type === "radio") return [...controlli].find((r) => r.checked)?.closest("label").textContent.trim() ?? "";
    return c.tagName === "SELECT" ? (c.value ? c.selectedOptions[0].textContent.trim() : "") : c.value.trim();
  }
  if (genere === "d") return /^\d{4}-\d\d-\d\d$/.test(c.value) ? Date.parse(c.value) / GIORNO : null;
  if (genere === "e") return (leggiImporto(c.value) ?? 0) / 100;
  return /^\s*\d+\s*$/.test(c.value) ? Number(c.value) : 0;
}

// Aggiorna un risultato e lo conserva in `valori`, dove lo trovano i totali e le formule seguenti.
export function calcola(uscita, modulo, valori) {
  if (!uscita.dataset.formula) return;
  const { calcolato, campo, tipo } = uscita.dataset, prefisso = calcolato.slice(0, calcolato.length - campo.length);
  const formula = JSON.parse(uscita.dataset.formula);
  let v = valuta(formula, (nome, genere) => (valori.has(prefisso + nome) ? valori.get(prefisso + nome)
    : delControllo(modulo.querySelectorAll(`[name="${prefisso}${nome}"]`), genere)));
  if (tipo === "testo") v = inTesto(formula.k, v, FORMATI_PREDEFINITI).trim();
  else if (v !== null) v = tipo === "importo" ? arrotonda(v * 100) / 100 : tipo === "numero" ? arrotonda(v) : Math.floor(v);
  valori.set(calcolato, v);
  uscita.textContent = v === null || v === "" ? t("Manca un dato") : tipo === "testo" ? v : tipo === "numero" ? conUnita(v, uscita.dataset.unita) : inTesto({ importo: "e", data: "d" }[tipo], v, FORMATI);
}
