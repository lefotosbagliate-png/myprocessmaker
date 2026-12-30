// Editor BPMN: bpmn-js con i soli elementi che il motore esegue.
import { el, menu, riga } from "./comuni.js";
import { descriviCondizione, editorCondizione } from "./condizioni.js";
import { t } from "../lingua.js";

const è = (elemento, tipo) => elemento.businessObject?.$instanceOf?.(`bpmn:${tipo}`);

const ELEMENTI = {
  attivita: { type: "bpmn:UserTask", icona: "bpmn-icon-user-task", titolo: t("Attività"), nome: t("Nuova attività") },
  bivio: { type: "bpmn:ExclusiveGateway", icona: "bpmn-icon-gateway-xor", titolo: t("Bivio: segue una sola strada"), nome: "" },
  parallelo: { type: "bpmn:ParallelGateway", icona: "bpmn-icon-gateway-parallel", titolo: t("Parallelo: segue tutte le strade"), nome: "" },
  fine: { type: "bpmn:EndEvent", icona: "bpmn-icon-end-event-none", titolo: t("Fine"), nome: t("Conclusa") },
};

const TRADUZIONI = {
  "Align elements": t("Allinea"), "Distribute elements": t("Distribuisci"),
  "Align elements left": t("Allinea a sinistra"), "Align elements center": t("Allinea al centro"),
  "Align elements right": t("Allinea a destra"), "Align elements top": t("Allinea in alto"),
  "Align elements middle": t("Allinea a metà"), "Align elements bottom": t("Allinea in basso"),
  "Distribute elements horizontally": t("Distribuisci in orizzontale"), "Distribute elements vertically": t("Distribuisci in verticale"),
};
const traduci = (testo, valori = {}) => (TRADUZIONI[testo] ?? testo).replace(/{([^}]+)}/g, (_, v) => valori[v] ?? `{${v}}`);

function forma(elementFactory, bpmnFactory, chiave) {
  const { type, nome } = ELEMENTI[chiave];
  return elementFactory.createShape({ type, businessObject: bpmnFactory.create(type, nome ? { name: nome } : {}) });
}

class Tavolozza {
  static $inject = ["palette", "create", "elementFactory", "bpmnFactory", "handTool", "lassoTool", "spaceTool", "globalConnect"];
  constructor(palette, create, elementFactory, bpmnFactory, handTool, lassoTool, spaceTool, globalConnect) {
    Object.assign(this, { create, elementFactory, bpmnFactory, handTool, lassoTool, spaceTool, globalConnect });
    palette.registerProvider(this);
  }
  getPaletteEntries() {
    const strumento = (className, title, click) => ({ group: "tools", className, title, action: { click } });
    const voci = {
      mano: strumento("bpmn-icon-hand-tool", t("Sposta la vista"), (e) => this.handTool.activateHand(e)),
      lasso: strumento("bpmn-icon-lasso-tool", t("Seleziona più elementi"), (e) => this.lassoTool.activateSelection(e)),
      spazio: strumento("bpmn-icon-space-tool", t("Aggiungi o togli spazio"), (e) => this.spaceTool.activateSelection(e)),
      freccia: strumento("bpmn-icon-connection-multi", t("Collega due elementi"), (e) => this.globalConnect.start(e)),
      riga: { group: "tools", separator: true },
    };
    for (const [chiave, { icona, titolo }] of Object.entries(ELEMENTI)) {
      const avvia = (e) => this.create.start(e, forma(this.elementFactory, this.bpmnFactory, chiave));
      voci[chiave] = { group: "elementi", className: icona, title: titolo, action: { click: avvia, dragstart: avvia } };
    }
    const inizio = (e) => this.create.start(e, this.elementFactory.createShape({ type: "bpmn:StartEvent" }));
    voci.inizio = { group: "elementi", className: "bpmn-icon-start-event-none", title: t("Inizio"), action: { click: inizio, dragstart: inizio } };
    return voci;
  }
}

class Comandi {
  static $inject = ["contextPad", "modeling", "elementFactory", "bpmnFactory", "connect", "create", "autoPlace"];
  constructor(contextPad, modeling, elementFactory, bpmnFactory, connect, create, autoPlace) {
    Object.assign(this, { contextPad, modeling, elementFactory, bpmnFactory, connect, create, autoPlace });
    contextPad.registerProvider(this);
  }
  elimina() {
    return { elimina: { group: "edit", className: "bpmn-icon-trash", title: t("Elimina"), action: { click: (_, e) => this.modeling.removeElements([].concat(e)) } } };
  }
  getMultiElementContextPadEntries() { return this.elimina(); }
  getContextPadEntries(elemento) {
    if (elemento.type === "label") return {};
    if (è(elemento, "Participant") || è(elemento, "Lane")) {
      const corsia = (posizione, icona, title) => ({ group: posizione, className: icona, title, action: { click: (_, e) => this.modeling.addLane(e, posizione) } });
      return { sopra: corsia("top", "bpmn-icon-lane-insert-above", t("Aggiungi una corsia sopra")),
        sotto: corsia("bottom", "bpmn-icon-lane-insert-below", t("Aggiungi una corsia sotto")),
        ...(è(elemento, "Lane") ? this.elimina() : {}) };
    }
    const voci = {};
    if (è(elemento, "FlowNode") && !è(elemento, "EndEvent")) {
      for (const [chiave, { icona, titolo }] of Object.entries(ELEMENTI)) {
        voci[chiave] = { group: "model", className: icona, title: t("Aggiungi dopo: {titolo}", { titolo }), action: {
          click: (_, e) => this.autoPlace.append(e, forma(this.elementFactory, this.bpmnFactory, chiave)),
          dragstart: (evento, e) => this.create.start(evento, forma(this.elementFactory, this.bpmnFactory, chiave), { source: e }),
        } };
      }
      const collega = (evento, e) => this.connect.start(evento, e);
      voci.collega = { group: "connect", className: "bpmn-icon-connection-multi", title: t("Collega a un altro elemento"), action: { click: collega, dragstart: collega } };
    }
    return { ...voci, ...this.elimina() };
  }
}

export class Disegno {
  constructor({ tela, pannello, codice, ruoli, campi, chi, cambiato, apriModulo }) {
    Object.assign(this, { pannello, codice, ruoli, campi, chi, cambiato, apriModulo });
    this.modeler = new window.BpmnJS({ container: tela, additionalModules: [{
      paletteProvider: ["type", Tavolozza], contextPadProvider: ["type", Comandi], translate: ["value", traduci] }] });
    for (const servizio of ["modeling", "elementRegistry", "selection", "canvas", "moddle", "bpmnReplace", "overlays"]) this[servizio] = this.modeler.get(servizio);
    this.modeler.on("commandStack.changed", () => { if (this.pronto) { this.cambiato(); this.scriviChi(); this.mostra(); } });
    this.modeler.on("selection.changed", () => this.mostra());
  }

  async apri(xml) {
    this.pronto = false;
    await this.modeler.importXML(xml);
    const processi = this.modeler.getDefinitions().rootElements.filter((r) => r.$type === "bpmn:Process");
    if (processi.length === 1) processi[0].id = this.codice;
    this.pronto = true;
    this.adatta();
    this.scriviChi();
    this.mostra();
  }

  // Sotto le attività che non vanno a chi ha il ruolo della corsia c'è scritto a chi vanno. Non entra nel file BPMN.
  scriviChi() {
    this.overlays.remove({ type: "a-chi" });
    for (const e of this.elementRegistry.filter((e) => è(e, "Task") && e.type !== "label")) {
      const testo = this.chi(e.id), breve = this.chi(e.id, true);
      if (testo && breve !== this.corsia(e)) this.overlays.add(e.id, "a-chi", { position: { bottom: 9, left: 4 }, show: { minZoom: 0 },
        html: el("span", { className: "a-chi", title: testo, style: `max-width:${e.width + 20}px` }, breve) });
    }
  }

  // Tutto il disegno in vista, lasciando libera la barra degli strumenti a sinistra.
  adatta() {
    this.canvas.resized();
    const { inner, outer } = this.canvas.viewbox();
    const scala = Math.min(1, (outer.width - 110) / inner.width, (outer.height - 40) / inner.height);
    this.canvas.viewbox({ x: inner.x - 90 / scala, y: inner.y - 20 / scala, width: outer.width / scala, height: outer.height / scala });
  }
  async xml() { return (await this.modeler.saveXML({ format: true })).xml; }

  // Le attività nell'ordine in cui il processo le incontra; in fondo quelle non collegate.
  attivita() {
    const nodi = this.elementRegistry.filter((e) => e.type !== "label" && è(e, "FlowNode")).sort((a, b) => a.x - b.x);
    const visti = new Set(nodi.filter((e) => è(e, "StartEvent")));
    for (const nodo of visti) for (const freccia of nodo.outgoing) visti.add(freccia.target);
    return [...new Set([...visti, ...nodi])].filter((e) => è(e, "UserTask") || è(e, "ManualTask"))
      .map((e) => ({ id: e.id, nome: e.businessObject.name || t("Attività senza nome"), ruolo: this.corsia(e) }));
  }

  corsia(elemento) {
    const corsie = elemento.businessObject.lanes?.length ? elemento.businessObject.lanes
      : this.elementRegistry.filter((e) => è(e, "Lane")).map((e) => e.businessObject).filter((l) => l.flowNodeRef?.includes(elemento.businessObject));
    return corsie.at(-1)?.name ?? "";
  }

  condizioni() {
    return this.elementRegistry.filter((e) => è(e, "SequenceFlow") && e.type !== "label")
      .map((e) => e.businessObject.conditionExpression?.body ?? "").filter(Boolean);
  }

  seleziona(id) {
    const elemento = this.elementRegistry.get(id);
    if (!elemento) return false;
    this.selection.select(elemento);
    this.canvas.scrollToElement(elemento);
    return true;
  }

  aggiorna(elemento, valori) { this.modeling.updateProperties(elemento, valori); }

  mostra() {
    if (!this.pronto) return;
    // Mentre si scrive in un campo del pannello, ridisegnarlo farebbe perdere il cursore.
    const scelti = this.selection.get();
    const elemento = scelti.length === 1 ? scelti[0].labelTarget ?? scelti[0] : null;
    if (elemento && elemento.id === this.mostrato && this.pannello.contains(document.activeElement)
      && document.activeElement.matches("input, textarea")) return;
    this.mostrato = elemento?.id;
    this.pannello.replaceChildren(...(elemento ? this.scheda(elemento) : this.aiuto(scelti.length)));
  }

  aiuto(quanti) {
    if (quanti > 1) return [el("p", {}, t("{quanti} elementi selezionati.", { quanti }))];
    return [el("h2", {}, t("Come si disegna")), el("ul", {},
      el("li", {}, t("Ogni corsia è un ruolo: chi la occupa svolge le sue attività.")),
      el("li", {}, t("Trascina gli elementi dalla barra a sinistra, oppure seleziona un elemento e aggiungi il successivo.")),
      el("li", {}, t("Dopo un bivio, seleziona ogni freccia per dire quando seguirla.")),
      el("li", {}, t("Il nome dell'evento finale diventa l'esito della richiesta."))),
      el("p", { className: "tenue" }, t("Ctrl+Z annulla, Ctrl+Y ripete."))];
  }

  nome(elemento, etichetta, opzioni = {}, aiuto) {
    return riga(etichetta, el("input", { value: elemento.businessObject.name ?? "", maxLength: 150, ...opzioni,
      oninput: (e) => this.aggiorna(elemento, { name: e.target.value }) }), aiuto);
  }

  scheda(elemento) {
    if (è(elemento, "Participant")) return [el("h2", {}, t("Riquadro del processo")), this.nome(elemento, t("Nome"))];
    if (è(elemento, "Lane")) {
      const usati = this.elementRegistry.filter((e) => è(e, "Lane")).map((e) => e.businessObject.name).filter(Boolean);
      return [el("h2", {}, t("Corsia")), this.nome(elemento, t("Ruolo"), { list: "ruoli-noti" },
        t("Con la pubblicazione il ruolo viene creato, se manca. Le persone si assegnano dall'amministrazione.")),
        el("datalist", { id: "ruoli-noti" }, [...new Set([...this.ruoli, ...usati])].map((r) => el("option", { value: r })))];
    }
    if (è(elemento, "SequenceFlow")) return this.freccia(elemento);
    if (è(elemento, "Gateway")) return this.bivio(elemento);
    if (è(elemento, "Task")) return [el("h2", {}, t("Attività")), this.nome(elemento, t("Nome")),
      el("p", {}, t("Ruolo della corsia: "), el("strong", {}, this.corsia(elemento) || t("nessuna corsia"))),
      this.chi(elemento.id) && el("p", {}, t("La svolge invece: "), el("strong", {}, this.chi(elemento.id))),
      el("p", { className: "tenue" }, t("Per assegnarla a un altro gruppo o a un utente preciso apri il modulo e usa «Chi la svolge».")),
      el("button", { type: "button", onclick: () => this.apriModulo(elemento.id) }, t("Modifica il modulo"))];
    if (è(elemento, "EndEvent")) return [el("h2", {}, t("Fine")), this.nome(elemento, t("Esito"), {}, t("Per esempio Approvata o Rifiutata."))];
    if (è(elemento, "StartEvent")) return [el("h2", {}, t("Inizio")), this.nome(elemento, t("Nome"))];
    return [this.nome(elemento, t("Nome"))];
  }

  bivio(elemento) {
    const esclusivo = è(elemento, "ExclusiveGateway"), frecce = elemento.outgoing;
    const tipo = menu([["bpmn:ExclusiveGateway", t("Una sola strada, secondo le condizioni")], ["bpmn:ParallelGateway", t("Tutte le strade insieme")]],
      elemento.type, (type) => this.selection.select(this.bpmnReplace.replaceElement(elemento, { type })));
    const pezzi = [el("h2", {}, t("Bivio")), this.nome(elemento, t("Domanda"), {}, esclusivo ? t("Per esempio: approvata?") : ""), riga(t("Che cosa fa"), tipo)];
    if (esclusivo && frecce.length > 1) pezzi.push(el("h3", {}, t("Strade")), el("ul", { className: "strade" }, frecce.map((f) => {
      const bo = f.businessObject, condizione = bo.conditionExpression?.body;
      return el("li", {}, el("button", { type: "button", className: "link", onclick: () => this.seleziona(f.id) },
        t("Verso {nome}", { nome: f.target.businessObject.name || t("l'elemento seguente") })), el("p", { className: "tenue" },
        elemento.businessObject.default === bo ? t("In tutti gli altri casi") : condizione ? t("Se {condizione}", { condizione: descriviCondizione(condizione, this.campi()) }) : t("Manca la condizione")));
    })));
    return pezzi;
  }

  freccia(elemento) {
    const pezzi = [el("h2", {}, t("Freccia")), this.nome(elemento, t("Etichetta"))];
    const origine = elemento.source;
    if (!è(origine, "ExclusiveGateway") || origine.outgoing.length < 2) return pezzi;
    const predefinita = origine.businessObject.default === elemento.businessObject;
    pezzi.push(riga(t("Quando si segue"), menu([["condizione", t("Se vale una condizione")], ["altrimenti", t("In tutti gli altri casi")]],
      predefinita ? "altrimenti" : "condizione", (v) => {
        if (v === "altrimenti") this.aggiorna(elemento, { conditionExpression: undefined });
        this.aggiorna(origine, { default: v === "altrimenti" ? elemento.businessObject : undefined });
        this.mostra();
      })));
    if (!predefinita) pezzi.push(editorCondizione(elemento.businessObject.conditionExpression?.body ?? "", this.campi(), (testo) => {
      const conditionExpression = testo ? this.moddle.create("bpmn:FormalExpression", { body: testo }) : undefined;
      this.aggiorna(elemento, { conditionExpression });
    }));
    return pezzi;
  }
}
