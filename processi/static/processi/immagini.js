// Campi «immagine»: l'anteprima di quella scelta e la finestra a dimensione reale, senza lasciare il modulo.
import { el } from "./editor/comuni.js";
import { t } from "./lingua.js";

document.addEventListener("click", (evento) => {
  const link = evento.target.closest("a[data-immagine]");
  if (!link || evento.ctrlKey || evento.metaKey || evento.shiftKey) return;
  evento.preventDefault();
  const nome = link.dataset.immagine, figura = el("img", { src: link.href, alt: link.querySelector("img").alt });
  const misure = el("span", { className: "tenue" });
  figura.addEventListener("load", () => { misure.textContent = `${figura.naturalWidth} × ${figura.naturalHeight}`; });
  const finestra = el("dialog", { className: "finestra-immagine", ariaLabel: nome, onclose: () => { finestra.remove(); link.focus(); } },
    el("div", { className: "testata" }, el("div", {}, el("strong", {}, nome), " ", misure),
      el("div", { className: "azioni" }, el("a", { className: "bottone secondario", href: link.href, target: "_blank" }, t("Apri in un'altra scheda")),
        el("button", { type: "button", onclick: () => finestra.close() }, t("Chiudi")))),
    el("div", { className: "scorri-immagine", tabIndex: 0 }, figura));
  document.body.append(finestra);
  finestra.showModal();
});

for (const riquadro of document.querySelectorAll("[data-anteprima]")) {
  const campo = document.getElementById(riquadro.dataset.anteprima), prima = [...riquadro.childNodes];
  let indirizzo = null;
  const mostra = () => {
    if (indirizzo) URL.revokeObjectURL(indirizzo);
    indirizzo = null;
    const [file] = campo.files;
    if (!file) return riquadro.replaceChildren(...prima);
    indirizzo = URL.createObjectURL(file);
    const figura = el("img", { src: indirizzo, alt: file.name });
    const togli = el("button", { type: "button", className: "link", onclick: () => { campo.value = ""; mostra(); campo.focus(); } }, t("Togli"));
    figura.addEventListener("error", () => {
      if (campo.files[0] === file) riquadro.replaceChildren(el("p", { className: "errorlist" }, t("Scegli un'immagine PNG, JPEG, GIF o WebP.")), togli);
    });
    const link = el("a", { className: "figura", href: indirizzo, target: "_blank", title: t("Apri a dimensione reale") }, figura);
    link.dataset.immagine = file.name;
    riquadro.replaceChildren(link, togli);
  };
  campo.addEventListener("change", mostra);
  if (campo.files.length) mostra(); // tornando indietro con il browser la scelta può esserci già
}
