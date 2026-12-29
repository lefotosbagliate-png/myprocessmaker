// Moduli da compilare: righe delle tabelle, totali, campi calcolati e file da allegare.
import { calcola } from "./calcoli.js";
import { conUnita, conValuta, el, leggiImporto } from "./editor/comuni.js";
import { CODICE, t } from "./lingua.js";

const modulo = document.querySelector("form.modulo");
const tabelle = [...modulo.querySelectorAll("[data-tabella]")];

function aggiorna() {
  const valori = new Map();
  for (const tabella of tabelle) {
    const corpo = tabella.querySelector("tbody"), nomeTabella = tabella.dataset.tabella;
    for (const uscita of corpo.querySelectorAll("[data-calcolato]")) calcola(uscita, corpo, valori);
    for (const cella of tabella.querySelectorAll("[data-totale]")) {
      const importo = cella.dataset.tipo === "importo";
      const somma = [...corpo.querySelectorAll(`[data-colonna="${cella.dataset.totale}"]`)].reduce((somma, c) => {
        const uscita = c.querySelector("[data-calcolato]"), testo = c.querySelector("input")?.value ?? "";
        if (uscita) return somma + Math.round((valori.get(uscita.dataset.calcolato) ?? 0) * (importo ? 100 : 1));
        return somma + ((importo ? leggiImporto(testo) : /^\s*\d+\s*$/.test(testo) ? Number(testo) : 0) ?? 0);
      }, 0);
      cella.textContent = importo ? conValuta(somma) : conUnita(somma, cella.dataset.unita);
      valori.set(`${nomeTabella}_${cella.dataset.totale}_totale`, importo ? somma / 100 : somma);
    }
  }
  for (const uscita of modulo.querySelectorAll("[data-calcolato]")) if (!uscita.closest("[data-tabella]")) calcola(uscita, modulo, valori);
}

for (const tabella of tabelle) {
  const corpo = tabella.querySelector("tbody"), modello = tabella.querySelector("template");
  const aggiungi = tabella.parentElement.querySelector("[data-aggiungi]");
  let numero = Math.max(...[...corpo.querySelectorAll(`[name="${tabella.dataset.tabella}-riga"]`)].map((n) => Number(n.value)), 0);

  const nuova = () => {
    numero++;
    const contenitore = document.createElement("template");
    contenitore.innerHTML = modello.innerHTML.replaceAll("__N__", numero);
    corpo.append(contenitore.content);
    return corpo.lastElementChild;
  };
  aggiungi.addEventListener("click", () => { nuova().querySelector("input, select").focus(); aggiorna(); });
  corpo.addEventListener("click", (e) => {
    const riga = e.target.closest("[data-togli]")?.closest("tr");
    if (!riga) return;
    const vicina = riga.nextElementSibling ?? riga.previousElementSibling;
    riga.remove();
    (vicina ?? nuova()).querySelector("input, select").focus();
    aggiorna();
  });
}
modulo.addEventListener("input", aggiorna);
modulo.addEventListener("change", aggiorna);
aggiorna();

// --- file: più scelte si sommano, e ciò che è troppo grande si segnala prima di inviare
const { massimoFile, massimoTutti, massimoQuanti } = modulo.dataset;
const mega = (byte) => byte < 1024 * 1024 ? `${Math.ceil(byte / 1024)} kB` : `${(byte / 1024 / 1024).toLocaleString(CODICE, { maximumFractionDigits: 1 })} MB`;

for (const campo of modulo.querySelectorAll("input[type=file][multiple]")) {
  const elenco = el("ul", { className: "file-scelti" });
  let scelti = [];
  campo.after(elenco);
  const mostra = () => {
    const raccolta = new DataTransfer();
    for (const f of scelti) raccolta.items.add(f);
    campo.files = raccolta.files;
    elenco.replaceChildren(...scelti.map((f) => el("li", {}, `${f.name} (${mega(f.size)}) `, el("button", { type: "button", className: "link", ariaLabel: `Togli ${f.name}`,
      onclick: () => { scelti = scelti.filter((x) => x !== f); mostra(); campo.focus(); } }, t("Togli")))));
  };
  campo.addEventListener("change", () => {
    const uguale = (a, b) => a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;
    scelti = [...scelti, ...[...campo.files].filter((f) => !scelti.some((s) => uguale(s, f)))];
    mostra();
  });
}

modulo.addEventListener("submit", (e) => {
  const campi = [...modulo.querySelectorAll("input[type=file]")], file = campi.flatMap((c) => [...c.files]);
  const grande = file.find((f) => f.size > Number(massimoFile)), tutti = file.reduce((somma, f) => somma + f.size, 0);
  const problema = grande ? t("«{name}» supera {mega}.", { name: grande.name, mega: mega(massimoFile) })
    : campi.some((c) => c.files.length > Number(massimoQuanti)) ? t("Puoi allegare al massimo {massimoQuanti} file per campo.", { massimoQuanti })
      : tutti > Number(massimoTutti) ? t("I file insieme superano {mega}: togline qualcuno.", { mega: mega(massimoTutti) }) : null;
  modulo.querySelector("[data-avviso-file]")?.remove();
  if (!problema) return;
  e.preventDefault();
  const avviso = el("p", { className: "messaggio error", role: "alert", tabIndex: -1 }, problema);
  avviso.dataset.avvisoFile = "";
  modulo.querySelector(".azioni").before(avviso);
  avviso.focus();
});
