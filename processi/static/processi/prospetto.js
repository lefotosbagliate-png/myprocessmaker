// Pagina «Tabelle»: ricarica quando cambia l'elenco e aiuta a scegliere i campi.
const modulo = document.querySelector("#prospetto");

for (const nome of ["processo", "vista"])
  modulo.elements[nome].addEventListener("change", () => {
    if (nome === "processo") modulo.elements.vista.value = "richieste";
    for (const altro of ["stato", "ordina"]) if (modulo.elements[altro]) modulo.elements[altro].value = "";
    modulo.requestSubmit();
  });

for (const bottone of modulo.querySelectorAll("[data-gruppo]")) {
  bottone.hidden = false;
  bottone.addEventListener("click", () => {
    const caselle = [...bottone.closest("fieldset").querySelectorAll("[type=checkbox]")];
    const tutte = caselle.every((c) => c.checked);
    for (const casella of caselle) casella.checked = !tutte;
  });
}
