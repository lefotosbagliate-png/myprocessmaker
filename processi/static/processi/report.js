// Pagina di una stampa: i periodi più usati riempiono le due date, che si possono sempre cambiare a mano.
const modulo = document.querySelector("#filtri-stampa");
const periodi = modulo.querySelector(".periodi");

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

function date(quale) {
  const oggi = new Date(), anno = oggi.getFullYear(), mese = oggi.getMonth();
  return {
    mese: [new Date(anno, mese, 1), oggi],
    scorso: [new Date(anno, mese - 1, 1), new Date(anno, mese, 0)],
    12: [new Date(anno, mese - 11, 1), oggi],
    anno: [new Date(anno, 0, 1), oggi],
    "anno-scorso": [new Date(anno - 1, 0, 1), new Date(anno - 1, 11, 31)],
  }[quale];
}

if (periodi) {
  periodi.hidden = false;
  periodi.addEventListener("click", (evento) => {
    const quale = evento.target.dataset?.periodo;
    if (!quale) return;
    const [dal, al] = date(quale) ?? [];
    modulo.elements.dal.value = dal ? iso(dal) : "";
    modulo.elements.al.value = al ? iso(al) : "";
    modulo.requestSubmit();
  });
}
