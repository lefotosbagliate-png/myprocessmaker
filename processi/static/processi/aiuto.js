// Ricerca nell'aiuto: restano visibili solo le parti che contengono tutte le parole cercate.
import { t } from "./lingua.js";
const semplice = (t) => t.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const parti = [...document.querySelectorAll(".guida section")].map((s) => ({ s, testo: semplice(s.textContent), voce: document.querySelector(`.indice a[href="#${s.id}"]`).parentElement }));
const campo = document.getElementById("cerca-aiuto"), esito = document.getElementById("esito-ricerca");

campo.addEventListener("input", () => {
  const parole = semplice(campo.value).split(/\s+/).filter(Boolean);
  let trovate = 0;
  for (const { s, testo, voce } of parti) {
    const si = parole.every((p) => testo.includes(p));
    s.hidden = voce.hidden = !si;
    trovate += si;
  }
  esito.textContent = !parole.length ? "" : trovate ? `${trovate} ${trovate === 1 ? t("argomento") : t("argomenti")}` : t("Nessun argomento trovato. Prova con un'altra parola.");
});
