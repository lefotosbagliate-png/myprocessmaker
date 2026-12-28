// Calcola le formule come `formule.py`: qui solo per mostrare il risultato mentre si compila, quello che vale lo calcola il server.
import { leggiImporto, scriviImporto } from "./editor/comuni.js";

const GIORNO = 86400000;
const arrotonda = (v) => Math.sign(v) * Math.floor(Math.abs(v) + 0.5 + 1e-7);

const inData = (v) => {
  const d = new Date(v * GIORNO);
  return Number.isNaN(d.getTime()) ? "" : [d.getUTCDate(), d.getUTCMonth() + 1].map((n) => String(n).padStart(2, "0")).join("/") + `/${String(d.getUTCFullYear()).padStart(4, "0")}`;
};

function inTesto(genere, v) {
  if (v === null) return "";
  if (genere === "t") return v;
  if (genere === "d") return inData(Math.floor(v));
  const centesimi = arrotonda(v * 100);
  if (genere === "e") return `${scriviImporto(centesimi)} €`;
  return centesimi % 100 ? scriviImporto(centesimi).replaceAll(".", "").replace(/0$/, "") : String(centesimi / 100);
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
  if (nodo.k === "t") return inTesto(nodo.a.k, a) + inTesto(nodo.b.k, b);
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
  if (tipo === "testo") v = inTesto(formula.k, v).trim();
  else if (v !== null) v = tipo === "importo" ? arrotonda(v * 100) / 100 : tipo === "numero" ? arrotonda(v) : Math.floor(v);
  valori.set(calcolato, v);
  uscita.textContent = v === null || v === "" ? "Manca un dato" : tipo === "testo" ? v : inTesto({ importo: "e", numero: "n", data: "d" }[tipo], v);
}
