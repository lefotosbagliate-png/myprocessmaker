// Condizioni delle frecce: da testo BPMN a righe modificabili e viceversa.
import { conValuta, el, leggiImporto, menu, scriviImporto } from "./comuni.js";
import { t } from "../lingua.js";

const OPERATORI = {
  "==": t("è uguale a"), "!=": t("è diverso da"), ">": t("è maggiore di"), ">=": t("è almeno"), "<": t("è minore di"), "<=": t("è al massimo"),
};
const ORDINABILI = new Set(["numero", "importo", "data"]);
const famiglia = (tipo) => (tipo === "testo_lungo" || tipo === "email" || tipo === "lista" ? "testo" : tipo);

export function leggiCondizione(testo) {
  if (!testo.trim()) return [];
  const righe = testo.trim().split(/\s+and\s+/).map((parte) => {
    const m = /^([A-Za-z]\w*)\s*(==|!=|<=|>=|<|>)\s*(?:'([^'"\\]*)'|"([^'"\\]*)"|(\d+)|(True|False)|([A-Za-z]\w*))$/.exec(parte);
    if (!m) return null;
    const [, campo, operatore, apice, virgolette, numero, logico, altro] = m;
    if (altro) return { campo, operatore, altro };
    const valore = numero ? Number(numero) : logico ? logico === "True" : apice ?? virgolette;
    return { campo, operatore, valore };
  });
  return righe.includes(null) ? null : righe;
}

export function scriviCondizione(righe) {
  return righe.map(({ campo, operatore, valore, altro }) => {
    const destra = altro ?? (typeof valore === "boolean" ? (valore ? "True" : "False")
      : typeof valore === "number" ? String(valore) : `'${String(valore).replace(/['"\\]/g, "")}'`);
    return `${campo} ${operatore} ${destra}`;
  }).join(" and ");
}

function valoreIniziale(campo) {
  if (campo.tipo === "scelta") return campo.scelte?.[0]?.[0] ?? "";
  if (campo.tipo === "casella") return true;
  return campo.tipo === "numero" || campo.tipo === "importo" ? 0 : "";
}

export function descriviCondizione(testo, campi) {
  const righe = leggiCondizione(testo);
  if (!righe) return testo;
  const etichetta = (nome) => campi.find((c) => c.nome === nome)?.etichetta ?? nome;
  return righe.map((r) => {
    const campo = campi.find((c) => c.nome === r.campo);
    let destra = r.altro ? etichetta(r.altro) : r.valore;
    if (!r.altro && campo?.tipo === "importo") destra = conValuta(r.valore);
    if (!r.altro && campo?.tipo === "scelta") destra = campo.scelte.find((s) => s[0] === r.valore)?.[1] ?? r.valore;
    if (typeof r.valore === "boolean") destra = r.valore ? t("sì") : t("no");
    return `${etichetta(r.campo)} ${OPERATORI[r.operatore]} ${destra}`;
  }).join(t(" e "));
}

// Disegna le righe; chiama cambia(testo) a ogni modifica.
export function editorCondizione(testo, campi, cambia) {
  const contenitore = el("div", { className: "condizioni" });
  let righe = leggiCondizione(testo);
  // Una persona si confronta solo con un'altra persona.
  if (campi.filter((c) => c.tipo === "persona").length < 2) campi = campi.filter((c) => c.tipo !== "persona");
  const nuova = (campo) => (campo.tipo === "persona" ? { campo: campo.nome, operatore: "==", altro: campi.find((c) => c.tipo === "persona" && c !== campo).nome }
    : { campo: campo.nome, operatore: "==", valore: valoreIniziale(campo) });
  if (righe === null) {
    contenitore.append(el("p", { className: "tenue" }, t("Questa condizione è troppo articolata per le righe guidate.")),
      el("textarea", { rows: 3, value: testo, ariaLabel: t("Condizione"), onchange: (e) => cambia(e.target.value) }));
    return contenitore;
  }
  if (!campi.length) {
    contenitore.append(el("p", {}, t("Prima aggiungi un campo a un modulo: le condizioni confrontano i dati inseriti.")));
    return contenitore;
  }
  const salva = () => { cambia(scriviCondizione(righe)); disegna(); };

  function disegna() {
    contenitore.replaceChildren(...righe.map((r, i) => {
      const campo = campi.find((c) => c.nome === r.campo);
      const opzioni = campi.map((c) => [c.nome, c.attivita ? `${c.etichetta} (${c.attivita})` : c.etichetta]);
      if (!campo) opzioni.unshift([r.campo, t("{campo} (non esiste più)", { campo: r.campo })]);
      const gruppo = el("div", { className: "condizione" }, i > 0 && el("p", { className: "tenue" }, t("e inoltre")));
      const sceltaCampo = menu(opzioni, r.campo, (nome) => {
        righe[i] = nuova(campi.find((c) => c.nome === nome)); salva();
      });
      sceltaCampo.ariaLabel = t("Campo");
      const operatori = Object.entries(OPERATORI).filter(([o]) => ["==", "!="].includes(o) || !campo || ORDINABILI.has(campo.tipo));
      const sceltaOperatore = menu(operatori, r.operatore, (o) => { r.operatore = o; salva(); });
      sceltaOperatore.ariaLabel = t("Confronto");
      gruppo.append(sceltaCampo, sceltaOperatore);
      if (campo) gruppo.append(...valore(r, campo));
      gruppo.append(el("button", { type: "button", className: "link", onclick: () => { righe.splice(i, 1); salva(); } }, t("Togli")));
      return gruppo;
    }), el("button", { type: "button", className: "secondario piccolo", onclick: () => {
      righe.push(nuova(campi[0])); salva();
    } }, righe.length ? t("Aggiungi condizione") : t("Scrivi la condizione")));
  }

  function valore(r, campo) {
    const altri = campi.filter((c) => c.nome !== campo.nome && famiglia(c.tipo) === famiglia(campo.tipo) && c.tipo !== "scelta" && c.tipo !== "casella");
    const pezzi = [];
    if (altri.length || r.altro) {
      const scelta = menu([...(campo.tipo === "persona" ? [] : [["", t("un valore preciso")]]), ...altri.map((c) => [c.nome, c.etichetta])], r.altro ?? "", (nome) => {
        if (nome) { r.altro = nome; delete r.valore; } else { delete r.altro; r.valore = valoreIniziale(campo); }
        salva();
      });
      scelta.ariaLabel = t("Confronta con");
      pezzi.push(scelta);
    }
    if (r.altro) return pezzi;
    let controllo;
    const imposta = (v) => { r.valore = v; salva(); };
    if (campo.tipo === "scelta") {
      const scelte = campo.scelte ?? [];
      const opzioni = scelte.some((s) => s[0] === r.valore) ? scelte : [[r.valore, t("{valore} (non esiste più)", { valore: r.valore })], ...scelte];
      controllo = menu(opzioni, r.valore, imposta);
    } else if (campo.tipo === "casella") controllo = menu([["si", t("sì")], ["no", t("no")]], r.valore ? "si" : "no", (v) => imposta(v === "si"));
    else if (campo.tipo === "importo") controllo = el("input", { inputMode: "decimal", value: scriviImporto(r.valore), onchange: (e) => imposta(leggiImporto(e.target.value) ?? r.valore) });
    else if (campo.tipo === "numero") controllo = el("input", { type: "number", min: 0, step: 1, value: r.valore, onchange: (e) => imposta(Math.max(0, Math.trunc(Number(e.target.value)) || 0)) });
    else controllo = el("input", { type: campo.tipo === "data" ? "date" : "text", value: r.valore, onchange: (e) => imposta(e.target.value) });
    controllo.ariaLabel = t("Valore");
    pezzi.push(controllo);
    return pezzi;
  }

  disegna();
  return contenitore;
}
