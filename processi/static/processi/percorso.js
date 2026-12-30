// Il disegno del processo, in sola lettura, con i passi fatti e il punto in cui si trova la richiesta.
import { t } from "./lingua.js";
const MARGINE = 24, SOTTO = 42 /* il logo di bpmn.io resta libero */, LEGGIBILE = 0.6, SEGNI = { fatto: "✓", attuale: t("È qui"), fermo: t("Annullata qui"), arrivo: t("Conclusa qui") };
const LEGENDA = { fatto: t("Passaggio fatto"), attuale: t("La richiesta è qui"), fermo: t("Annullata qui"), arrivo: t("Conclusa qui") };

const crea = (nome, proprieta = {}, ...figli) => {
  const elemento = Object.assign(document.createElement(nome), proprieta);
  elemento.append(...figli);
  return elemento;
};

// Il programma che disegna pesa: si carica solo quando serve.
let programma;
const carica = (indirizzo) => (programma ??= new Promise((fatto, errore) =>
  document.head.append(crea("script", { src: indirizzo, onload: fatto, onerror: errore }))));

async function mostra(riquadro) {
  const avviso = (testo) => riquadro.replaceChildren(crea("p", { className: "tenue" }, testo));
  try {
    const [risposta] = await Promise.all([fetch(riquadro.dataset.percorso), carica(riquadro.dataset.programma)]);
    if (!risposta.ok) throw new Error(risposta.status);
    const dati = await risposta.json();
    if (dati.errore) return avviso(dati.errore);
    await disegna(riquadro, dati);
  } catch (errore) {
    console.error(errore);
    avviso(t("Non riesco a mostrare il disegno. I passaggi fatti si leggono nello storico."));
  }
}

async function disegna(riquadro, { bpmn, passi, chi, frecce, descrizione }) {
  const tela = crea("div", { className: "tela", tabIndex: 0 });
  tela.setAttribute("role", "img");
  tela.setAttribute("aria-label", descrizione);
  const dettaglio = crea("p", { className: "dettaglio tenue" }, t("Scegli una figura per sapere chi l'ha svolta e quando."));
  dettaglio.setAttribute("role", "status");
  const comandi = crea("div", { className: "comandi" }), sopra = crea("div", { className: "sopra-disegno" });
  const presenti = new Set(Object.values(passi).map((p) => p.stato));
  sopra.append(crea("ul", { className: "legenda" }, ...Object.keys(LEGENDA).filter((s) => presenti.has(s)).map((s) =>
    crea("li", {}, crea("i", { className: `segno ${s}`, ariaHidden: "true" }, s === "fatto" ? SEGNI.fatto : ""), LEGENDA[s]))), comandi);
  riquadro.replaceChildren(sopra, tela, dettaglio);

  const visore = new window.BpmnJS({ container: tela });
  await visore.importXML(bpmn);
  tela.querySelector("svg").setAttribute("tabindex", "-1"); // alla tastiera basta il riquadro
  const canvas = visore.get("canvas"), figure = visore.get("elementRegistry"), etichette = visore.get("overlays");
  const nome = (figura) => figura.businessObject.name || t("Passaggio automatico");
  const racconta = (figura) => {
    const passo = passi[figura.businessObject.id];
    return `${nome(figura)}. ${passo ? passo.testo.join(". ") || t("Superato") : t("Non fa parte della strada percorsa finora")}.${chi[figura.businessObject.id] ? ` ${t("Assegnata a: {chi}", { chi: chi[figura.businessObject.id] })}.` : ""}`;
  };
  for (const figura of figure.filter((f) => f.businessObject.$instanceOf("bpmn:FlowNode") && f.type !== "label")) {
    const passo = passi[figura.id];
    if (chi[figura.id]) etichette.add(figura.id, { position: { bottom: 9, left: 4 }, html: crea("span", { className: "a-chi", title: chi[figura.id], style: `max-width:${figura.width + 20}px` }, chi[figura.id]), show: { minZoom: 0 } });
    canvas.addMarker(figura.id, passo ? `passo-${passo.stato}` : "passo-futuro");
    const titolo = document.createElementNS("http://www.w3.org/2000/svg", "title");
    titolo.textContent = racconta(figura);
    figure.getGraphics(figura).prepend(titolo);
    if (!passo || (passo.stato === "fatto" && !passo.testo.length)) continue; // bivi ed eventi: basta il colore
    const segno = crea("span", { className: `segno ${passo.stato}${figura.width < 60 ? " centrato" : ""}` }, SEGNI[passo.stato] + (passo.stato === "fatto" && passo.volte > 1 ? t(" {volte} volte", { volte: passo.volte }) : ""));
    etichette.add(figura.id, { position: figura.width < 60 ? { top: -28, left: figura.width / 2 } : { top: -13, left: figura.width + 8 }, html: segno, show: { minZoom: 0 } });
  }
  for (const freccia of figure.filter((f) => f.businessObject.$instanceOf("bpmn:SequenceFlow") && f.type !== "label"))
    canvas.addMarker(freccia.id, frecce.includes(freccia.id) ? "percorsa" : "passo-futuro");
  visore.on("element.click", ({ element }) => {
    const figura = element.labelTarget ?? element;
    if (!mosso && figura.businessObject.$instanceOf("bpmn:FlowNode")) dettaglio.textContent = racconta(figura);
  });

  // Si calcola qui che cosa si vede: tutto, se resta leggibile, altrimenti il punto in cui si trova la richiesta.
  const tutto = canvas.viewbox().inner;
  const posto = figure.filter((f) => f.type !== "label" && ["attuale", "fermo", "arrivo"].includes(passi[f.id]?.stato))[0];
  const intera = () => Math.min(1, (tela.clientWidth - 2 * MARGINE) / tutto.width, (tela.clientHeight - 2 * SOTTO) / tutto.height);
  let scala = 1, scelta = false, mosso = false;
  const inquadra = (x, y, nuova) => {
    scala = Math.min(2, Math.max(Math.min(0.2, intera()), nuova));
    const larga = tela.clientWidth / scala, alta = tela.clientHeight / scala;
    const entro = (centro, lato, inizio, misura, bordo) => misura + 2 * bordo <= lato ? inizio - (lato - misura) / 2
      : Math.min(inizio + misura + bordo - lato, Math.max(inizio - bordo, centro - lato / 2));
    canvas.viewbox({ x: entro(x, larga, tutto.x, tutto.width, MARGINE / scala), y: entro(y, alta, tutto.y, tutto.height, SOTTO / scala), width: larga, height: alta });
  };
  const centro = () => { const v = canvas.viewbox(); return [v.x + v.width / 2, v.y + v.height / 2]; };
  const vediTutto = () => inquadra(tutto.x + tutto.width / 2, tutto.y + tutto.height / 2, intera());
  const vediPosto = () => inquadra(posto.x + posto.width / 2, posto.y + posto.height / 2, Math.max(scala, 0.8));
  const sposta = (dx, dy) => { const [x, y] = centro(); inquadra(x + dx / scala, y + dy / scala, scala); };
  const adatta = () => {
    const perLarghezza = Math.min(1, (tela.clientWidth - 2 * MARGINE) / tutto.width);
    tela.style.height = `${Math.min(tutto.height * Math.max(perLarghezza, LEGGIBILE) + 2 * SOTTO, innerHeight * 0.7)}px`;
    canvas.resized();
    if (scelta) return sposta(0, 0);
    scala = LEGGIBILE;
    if (intera() >= LEGGIBILE || !posto) vediTutto(); else vediPosto();
  };
  const comando = (testo, titolo, azione) => comandi.append(crea("button", { type: "button", className: "secondario piccolo", title: titolo, ariaLabel: titolo,
    onclick: () => { scelta = true; azione(); } }, testo));
  comando("−", t("Rimpicciolisci il disegno"), () => inquadra(...centro(), scala / 1.25));
  comando("+", t("Ingrandisci il disegno"), () => inquadra(...centro(), scala * 1.25));
  comando(t("Tutto"), t("Mostra tutto il disegno"), vediTutto);
  if (posto) comando(t("Vai al punto"), t("Vai al punto in cui si trova la richiesta"), vediPosto);

  // Si trascina con il mouse o con il dito; in verticale il dito continua a scorrere la pagina.
  tela.addEventListener("pointerdown", (evento) => {
    if (evento.button || evento.target.closest("a")) return;
    let { clientX: x, clientY: y } = evento;
    mosso = false;
    const muovi = (e) => {
      if (!mosso && Math.hypot(e.clientX - x, e.clientY - y) < 4) return;
      mosso = scelta = true;
      sposta(x - e.clientX, y - e.clientY);
      ({ clientX: x, clientY: y } = e);
    };
    const fine = () => { for (const [tipo, azione] of ascolti) removeEventListener(tipo, azione); };
    const ascolti = [["pointermove", muovi], ["pointerup", fine], ["pointercancel", fine]];
    for (const [tipo, azione] of ascolti) addEventListener(tipo, azione);
  });
  tela.addEventListener("keydown", (evento) => {
    const passo = { ArrowLeft: [-60, 0], ArrowRight: [60, 0], ArrowUp: [0, -60], ArrowDown: [0, 60] }[evento.key];
    if (!passo) return;
    evento.preventDefault();
    scelta = true;
    sposta(...passo);
  });
  let larghezza;
  new ResizeObserver(() => { if (tela.clientWidth && tela.clientWidth !== larghezza) { larghezza = tela.clientWidth; adatta(); } }).observe(tela);
}

for (const riquadro of document.querySelectorAll("[data-percorso]")) {
  const piega = riquadro.closest("details");
  if (!piega) { mostra(riquadro); continue; }
  // Nella pagina di un'attività si apre a richiesta, e la scelta vale anche per le prossime.
  let fatto = false;
  piega.addEventListener("toggle", () => {
    try { localStorage.setItem("disegno-aperto", piega.open ? "1" : ""); } catch { /* il browser può vietarlo */ }
    if (piega.open && !fatto) { fatto = true; mostra(riquadro); }
  });
  try { if (localStorage.getItem("disegno-aperto")) piega.open = true; } catch { /* resta chiuso */ }
}
