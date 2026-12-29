// Mostra i documenti creati dalla procedura sopra la pagina, così i dati già scritti nel modulo non si perdono.
import { t } from "./lingua.js";
const crea = (nome, proprieta, ...figli) => {
  const elemento = Object.assign(document.createElement(nome), proprieta);
  elemento.append(...figli);
  return elemento;
};

document.addEventListener("click", (evento) => {
  const link = evento.target.closest("a[data-pdf]");
  if (!link || evento.ctrlKey || evento.metaKey || evento.shiftKey) return;
  evento.preventDefault();
  const { titolo, pdf, word } = link.dataset;
  const chiudi = crea("button", { type: "button", onclick: () => finestra.close() }, t("Chiudi"));
  const azioni = crea("div", { className: "azioni" },
    crea("a", { className: "bottone secondario", href: pdf, target: "_blank" }, t("Apri a tutta pagina")),
    crea("a", { className: "bottone secondario", href: `${pdf}?scarica` }, t("Scarica PDF")));
  if (word) azioni.append(crea("a", { className: "bottone secondario", href: word }, t("Scarica Word")));
  azioni.append(chiudi);
  const finestra = crea("dialog", { className: "finestra-pdf", ariaLabel: titolo, onclose: () => { finestra.remove(); link.focus(); } },
    crea("div", { className: "testata" }, crea("strong", {}, titolo), azioni), crea("iframe", { src: pdf, title: titolo }));
  document.body.append(finestra);
  finestra.showModal();
});
