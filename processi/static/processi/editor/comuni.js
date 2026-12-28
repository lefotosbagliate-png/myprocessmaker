// Funzioni condivise dagli editor.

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
export const ALLEGATI = new Set(["allegato", "allegati"]);

// Come `totali` in definizione.py: i totali di una tabella sono dati a sé, usabili in condizioni e documenti.
export function totali(campo) {
  return (campo.colonne ?? []).filter((c) => c.totale && (c.tipo === "importo" || c.tipo === "numero"))
    .map((c) => ({ nome: `${campo.nome}_${c.nome}_totale`, etichetta: `${campo.etichetta}: totale ${c.etichetta}`, tipo: c.tipo }));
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

export function leggiImporto(testo) {
  const m = /^(?:(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?|(\d+)\.(\d{1,2}))$/.exec(testo.replace(/[\s€]/g, ""));
  if (!m) return null;
  return Number((m[1] ?? m[3]).replaceAll(".", "")) * 100 + Number((m[2] ?? m[4] ?? "").padEnd(2, "0"));
}

export function scriviImporto(centesimi) {
  if (centesimi < 0) return `-${scriviImporto(-centesimi)}`;
  return String(Math.floor(centesimi / 100)).replace(/\B(?=(\d{3})+$)/g, ".") + "," + String(centesimi % 100).padStart(2, "0");
}

export function scarica(nome, testo, tipo) {
  const indirizzo = URL.createObjectURL(new Blob([testo], { type: tipo }));
  el("a", { href: indirizzo, download: nome }).click();
  setTimeout(() => URL.revokeObjectURL(indirizzo), 1000);
}
