// Editor dei documenti di stampa unione: testo fisso più dati presi dalla richiesta.
import { el, menu, nomeInterno, riga, spunta } from "./comuni.js";
import { converti, leggiFile, sembraCodice } from "./importa.js";
import { Editor, Extension, ListItem, Node, StarterKit, TableCell, TableHeader, TableKit, TextAlign, mergeAttributes }
  from "../vendor/tiptap/tiptap.min.js";

export const FISSI = {
  "La richiesta": { "richiesta:numero": "Numero della richiesta", "richiesta:titolo": "Titolo della richiesta",
    "richiesta:processo": "Nome del processo", "richiesta:data": "Data della richiesta" },
  "Chi l'ha avviata": { "richiedente:nome": "Nome del richiedente", "richiedente:email": "Email del richiedente" },
  "Data di creazione del documento": { "oggi:data": "Data del documento (28/12/2026)", "oggi:esteso": "Data del documento (28 dicembre 2026)" },
};
const SVOLTA = { persona: "chi l'ha svolta", data: "data", ora: "ora", esito: "esito" };
const DENTRO_CELLA = "(paragraph | heading | bulletList | orderedList | horizontalRule | immagine)+";
const righe = (larghezze) => `<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">${larghezze.map(([x, l], i) =>
  `<rect x="${x}" y="${2 + i * 4}" width="${l}" height="1.6" fill="currentColor"/>`).join("")}</svg>`;
const ALLINEAMENTI = [
  ["left", "A sinistra", righe([[1, 14], [1, 9], [1, 14]])], ["center", "Al centro", righe([[1, 14], [3.5, 9], [1, 14]])],
  ["right", "A destra", righe([[1, 14], [6, 9], [1, 14]])], ["justify", "Giustificato", righe([[1, 14], [1, 14], [1, 14]])],
];

export class Documenti {
  // Testi e differenze che l'editor delle email ridefinisce.
  nomi = { titolo: "Documenti", nuovo: "Nuovo documento", testo: "Testo del documento",
    vuoto: "Un documento unisce un testo fisso ai dati della richiesta e diventa un PDF e un file Word quando l'attività scelta viene completata." };
  conPagine = true; // immagini, interruzioni di pagina e aspetto del foglio

  constructor({ elenco, foglio, pannello, moduli, disegno, invia, immagini, anteprimaPdf, avvisa, cambiato }) {
    Object.assign(this, { elenco, foglio, pannello, moduli, disegno, invia, immagini, anteprimaPdf, avvisa, cambiato });
  }

  get lista() { return this.moduli.moduli.documenti; }
  get documento() { return this.lista.find((d) => d.nome === this.scelto); }

  apri(nome) { this.scelto = nome; this.mostra(); }

  mostra() {
    this.gruppi = this.dati();
    this.etichette = Object.fromEntries(this.gruppi.flatMap((g) => g.voci));
    if (!this.documento) this.scelto = this.lista[0]?.nome;
    this.disegnaElenco();
    this.disegnaFoglio();
    this.disegnaPannello();
  }

  // Dati richiamabili, raggruppati come li cerca chi scrive il documento.
  dati() {
    const gruppi = Object.entries(FISSI).map(([nome, voci]) => ({ nome, voci: Object.entries(voci) }));
    const parametri = new Set(this.moduli.moduli.parametri.map((p) => p.nome));
    const campi = this.moduli.campi(true).filter((c) => !parametri.has(c.nome));
    const attivita = this.disegno.attivita().map((a) => ({ nome: a.nome, aperto: true, voci: [
      ...campi.filter((c) => c.codice === a.id).map((c) => [`campo:${c.nome}`, c.etichetta]),
      ...Object.entries(SVOLTA).map(([k, v]) => [`attivita:${a.id}:${k}`, `${a.nome}: ${v}`])] }));
    gruppi.splice(2, 0, ...attivita);
    if (parametri.size) gruppi.push({ nome: "Valori da impostare", voci: this.moduli.moduli.parametri.map((p) => [`valore:${p.nome}`, p.etichetta]) });
    return gruppi;
  }

  // --- a sinistra: documenti e dati da inserire
  disegnaElenco() {
    this.elenco.replaceChildren(el("h2", {}, this.nomi.titolo),
      el("ul", { className: "scelte-attivita" }, this.lista.map((d) => el("li", {},
        el("button", { type: "button", "aria-current": d.nome === this.scelto ? "true" : null, onclick: () => this.apri(d.nome) },
          d.titolo || "Senza titolo", el("span", { className: "tenue" }, this.quando(d)))))),
      el("div", { className: "azioni avvolgi" }, el("button", { type: "button", className: "secondario piccolo", id: `nuovo-${this.nomi.titolo.toLowerCase()}`, onclick: () => this.crea() }, this.nomi.nuovo),
      this.conPagine && el("button", { type: "button", className: "secondario piccolo", id: "nuovo-da-html", onclick: () => this.finestraHtml(true) }, "Nuovo da HTML")));
    if (!this.documento) return;
    this.elenco.append(el("h2", {}, "Inserisci un dato"), el("p", { className: "tenue" }, "Fai clic su un dato per metterlo dove si trova il cursore."),
      ...this.gruppi.map((g) => el("details", { open: Boolean(g.aperto && g.voci.length > 4) }, el("summary", {}, g.nome),
        el("div", { className: "tipi" }, g.voci.map(([chiave, nome]) => el("button", { type: "button", className: "secondario piccolo", "data-chiave": chiave,
          onmousedown: (e) => e.preventDefault(),
          onclick: () => this.comando((c) => c.insertContent({ type: "campo", attrs: { chiave } }), this.attivo) }, nome))))));
  }

  quando(d) {
    const dopo = this.disegno.attivita().find((a) => a.id === d.dopo);
    return dopo ? `dopo «${dopo.nome}»` : "attività da scegliere";
  }

  crea() {
    const attivita = this.disegno.attivita();
    const nome = nomeInterno("documento", new Set(this.lista.map((d) => d.nome)));
    this.lista.push({ nome, titolo: "Nuovo documento", dopo: attivita.at(-1)?.id ?? "", contenuto: { type: "doc", content: [{ type: "paragraph" }] } });
    this.cambiato();
    this.apri(nome);
    this.pannello.querySelector("input").select();
  }

  // Il cursore torna subito nel testo: focus() di TipTap aspetta e farebbe perdere i primi tasti premuti.
  comando(fai, editor = this.editor) {
    editor.view.focus();
    fai(editor.chain().focus()).run();
  }

  // --- al centro: barra e foglio
  disegnaFoglio() {
    this.editor?.destroy();
    this.editor = null;
    if (!this.documento) {
      this.foglio.replaceChildren(el("p", { className: "vuoto" }, this.nomi.vuoto));
      return;
    }
    const documento = this.documento, barra = el("div", { className: "barra-testo", role: "toolbar", ariaLabel: "Formato del testo" });
    this.pagina = el("div", { className: "pagina" }, this.testa = el("div", { className: "margine-pagina" }),
      this.testoPagina = el("div", {}), this.coda = el("div", { className: "margine-pagina" }));
    this.foglio.replaceChildren(barra, el("div", { className: "scrivania" }, this.pagina));
    this.editor = new Editor({
      element: this.testoPagina, content: documento.contenuto, extensions: this.estensioni(),
      editorProps: { attributes: { "aria-label": this.nomi.testo, role: "textbox", "aria-multiline": "true", spellcheck: "true", lang: "it" },
        handlePaste: (_, evento) => this.incolla(evento) },
      onUpdate: ({ editor }) => { documento.contenuto = editor.getJSON(); this.cambiato(); },
      onTransaction: () => this.aggiornaBarra?.(),
      onFocus: ({ editor }) => { this.attivo = editor; },
    });
    this.attivo = this.editor;
    this.disegnaBarra(barra);
    this.aspetto();
  }

  aspetto() {
    const d = this.documento, orizzontale = d.orientamento === "orizzontale";
    Object.assign(this.pagina.style, { width: orizzontale ? "297mm" : "210mm", minHeight: orizzontale ? "210mm" : "297mm",
      padding: `10mm ${d.margine ?? 20}mm`, fontSize: `${d.corpo ?? 11}pt`,
      fontFamily: d.carattere === "serif" ? '"Liberation Serif", "Times New Roman", serif' : '"Liberation Sans", Arial, sans-serif' });
    this.testa.textContent = d.intestazione ?? "";
    this.coda.replaceChildren(el("span", {}, d.pie ?? ""), el("span", {}, d.numeri === false ? "" : "Pagina 1 di 1"));
  }

  nodoCampo() {
    const documenti = this;
    return Node.create({
      name: "campo", group: "inline", inline: true, atom: true,
      addAttributes: () => ({ chiave: { default: "", parseHTML: (e) => e.dataset.chiave, renderHTML: (a) => ({ "data-chiave": a.chiave }) } }),
      parseHTML: () => [{ tag: "span[data-chiave]" }],
      renderHTML: ({ HTMLAttributes, node }) => ["span", mergeAttributes(HTMLAttributes, { class: `dato${documenti.etichette[node.attrs.chiave] ? "" : " manca"}` }),
        documenti.etichette[node.attrs.chiave] ?? "dato che non esiste più"],
      renderText: ({ node }) => `[${documenti.etichette[node.attrs.chiave] ?? ""}]`,
    });
  }

  estensioni() {
    const documenti = this, dentroCella = this.conPagine ? DENTRO_CELLA : DENTRO_CELLA.replace(" | immagine", "");
    const immagine = Node.create({
      name: "immagine", group: "block", atom: true, draggable: true,
      addAttributes: () => ({
        id: { default: null, parseHTML: (e) => Number(e.dataset.immagine), renderHTML: (a) => ({ "data-immagine": a.id }) },
        larghezza: { default: 30, parseHTML: (e) => Number(e.dataset.larghezza) || 30, renderHTML: (a) => ({ "data-larghezza": a.larghezza, width: `${a.larghezza}%` }) } }),
      parseHTML: () => [{ tag: "div[data-immagine]" }],
      renderHTML: ({ HTMLAttributes: { width, ...altri }, node }) => ["div", altri, ["img", { src: `${documenti.immagini}${node.attrs.id}/`, alt: "Immagine", width }]],
    });
    const interruzione = Node.create({ name: "interruzione", group: "block", atom: true,
      parseHTML: () => [{ tag: "div[data-interruzione]" }], renderHTML: () => ["div", { "data-interruzione": "" }, "Nuova pagina"] });
    const bordi = Extension.create({ name: "bordi", addGlobalAttributes: () => [{ types: ["table"], attributes: { bordi: { default: true,
      parseHTML: (e) => !e.classList.contains("senza-bordi"), renderHTML: (a) => (a.bordi ? {} : { class: "senza-bordi" }) } } }] });
    return [
      StarterKit.configure({ blockquote: false, code: false, codeBlock: false, strike: false, link: false, listItem: false, heading: { levels: [1, 2, 3] } }),
      ListItem.extend({ content: "paragraph (paragraph | bulletList | orderedList)*" }),
      TableKit.configure({ table: { resizable: true, View: null }, tableCell: false, tableHeader: false }),
      TableCell.extend({ content: dentroCella }), TableHeader.extend({ content: dentroCella }),
      TextAlign.configure({ types: this.conPagine ? ["heading", "paragraph", "immagine"] : ["heading", "paragraph"] }),
      this.nodoCampo(), bordi, ...(this.conPagine ? [immagine, interruzione] : []),
    ];
  }

  disegnaBarra(barra) {
    const esegui = (fai) => () => this.comando(fai);
    const pulsanti = [];
    const tasto = (nome, contenuto, fai, attivo, possibile) => {
      const b = el("button", { type: "button", className: "secondario piccolo", title: nome, ariaLabel: nome, onmousedown: (e) => e.preventDefault(), onclick: esegui(fai) });
      if (contenuto.startsWith("<")) b.innerHTML = contenuto; else b.textContent = contenuto;
      pulsanti.push([b, attivo, possibile]);
      return b;
    };
    const gruppo = (nome, ...figli) => el("div", { className: "gruppo", role: "group", ariaLabel: nome }, figli.filter(Boolean));
    const stile = menu([["0", "Testo normale"], ["1", "Titolo grande"], ["2", "Titolo medio"], ["3", "Titolo piccolo"]], "0", (v) =>
      esegui((c) => (v === "0" ? c.setParagraph() : c.setHeading({ level: Number(v) })))());
    stile.ariaLabel = "Stile del paragrafo";
    const carica = el("input", { type: "file", accept: "image/png,image/jpeg", className: "nascosto", onchange: (e) => this.caricaImmagine(e.target) });
    const tabella = gruppo("Tabella",
      tasto("Aggiungi una riga sotto", "+ riga", (c) => c.addRowAfter()), tasto("Aggiungi una colonna a destra", "+ colonna", (c) => c.addColumnAfter()),
      tasto("Elimina la riga", "− riga", (c) => c.deleteRow()), tasto("Elimina la colonna", "− colonna", (c) => c.deleteColumn()),
      tasto("Unisci o dividi le celle selezionate", "Unisci/dividi", (c) => c.mergeOrSplit(), null, () => this.editor.can().mergeOrSplit()),
      tasto("Riga di intestazione", "Intestazione", (c) => c.toggleHeaderRow()),
      tasto("Mostra i bordi", "Bordi", (c) => c.updateAttributes("table", { bordi: !this.editor.getAttributes("table").bordi }), () => this.editor.getAttributes("table").bordi),
      tasto("Elimina la tabella", "Elimina tabella", (c) => c.deleteTable()));
    const larghezza = menu([10, 20, 30, 40, 50, 75, 100].map((n) => [String(n), `Larga ${n}%`]), "30", (v) =>
      esegui((c) => c.updateAttributes("immagine", { larghezza: Number(v) }))());
    larghezza.ariaLabel = "Larghezza dell'immagine";
    const figura = gruppo("Immagine", larghezza, tasto("Elimina l'immagine", "Elimina immagine", (c) => c.deleteSelection()));
    barra.append(gruppo("Stile", stile),
      gruppo("Carattere", tasto("Grassetto", "<b>G</b>", (c) => c.toggleBold(), () => this.editor.isActive("bold")),
        tasto("Corsivo", "<i>C</i>", (c) => c.toggleItalic(), () => this.editor.isActive("italic")),
        tasto("Sottolineato", "<u>S</u>", (c) => c.toggleUnderline(), () => this.editor.isActive("underline"))),
      gruppo("Allineamento", ...ALLINEAMENTI.map(([v, nome, segno]) => tasto(nome, segno, (c) => c.setTextAlign(v), () => this.editor.isActive({ textAlign: v })))),
      gruppo("Elenchi", tasto("Elenco puntato", "• Elenco", (c) => c.toggleBulletList(), () => this.editor.isActive("bulletList")),
        tasto("Elenco numerato", "1. Elenco", (c) => c.toggleOrderedList(), () => this.editor.isActive("orderedList"))),
      gruppo("Inserisci", tasto("Inserisci una tabella", "Tabella", (c) => c.insertTable({ rows: 3, cols: 3, withHeaderRow: true }), null, () => !this.editor.isActive("table")),
        this.conPagine && el("label", { className: "bottone secondario piccolo" }, "Immagine", carica),
        tasto("Inserisci una linea", "Linea", (c) => c.setHorizontalRule()),
        this.conPagine && tasto("Inserisci un'interruzione di pagina", "Nuova pagina", (c) => c.insertContent({ type: "interruzione" }), null, () => !this.editor.isActive("table") && !this.editor.isActive("listItem")),
        el("button", { type: "button", className: "secondario piccolo", id: `importa-html-${this.nomi.titolo.toLowerCase()}`, onclick: () => this.finestraHtml(false) }, "HTML")),
      gruppo("Modifiche", tasto("Annulla la modifica", "Annulla", (c) => c.undo(), null, () => this.editor.can().undo()),
        tasto("Ripeti la modifica", "Ripeti", (c) => c.redo(), null, () => this.editor.can().redo())),
      tabella, figura);
    this.aggiornaBarra = () => {
      if (!this.editor) return;
      const immagine = this.editor.isActive("immagine");
      stile.value = String([1, 2, 3].find((level) => this.editor.isActive("heading", { level })) ?? 0);
      tabella.hidden = !this.editor.isActive("table");
      figura.hidden = !immagine;
      if (immagine) larghezza.value = String(this.editor.getAttributes("immagine").larghezza);
      for (const [b, attivo, possibile] of pulsanti) {
        if (attivo) b.ariaPressed = String(Boolean(attivo()));
        if (possibile) b.disabled = !possibile();
      }
    };
    this.aggiornaBarra();
  }

  // --- HTML da un file, dal codice o dagli appunti
  converti(html) {
    return converti(html, { etichette: this.etichette, carica: async (blob) => {
      if (!this.conPagine) return null;
      const dati = new FormData();
      dati.append("file", blob, blob.type === "image/jpeg" ? "immagine.jpeg" : "immagine.png");
      return (await this.invia(this.immagini, dati)).id ?? null;
    } });
  }

  incolla(evento) {
    const html = evento.clipboardData?.getData("text/html") ?? "", testo = evento.clipboardData?.getData("text/plain") ?? "";
    // Ciò che viene da questo stesso editor è già a posto.
    if (this.incollando || html.includes("data-pm-slice")) return false;
    const codice = sembraCodice(testo);
    if (!html && !codice) return false;
    this.converti(codice ? testo : html).then((esito) => { this.inserisci(esito); this.racconta(esito); })
      .catch(() => this.avvisa("Non riesco a leggere quello che hai incollato.", true));
    return true;
  }

  inserisci(esito) {
    if (!this.editor) return;
    this.incollando = true;
    this.editor.view.focus();
    // In una riga vuota i paragrafi entrano interi, così il primo conserva il suo allineamento.
    const intero = this.editor.state.selection.$from.parent.content.size === 0 && /^<(p|h\d|ul|ol|table|div|hr)\b/.test(esito.frammento);
    this.editor.view.pasteHTML(intero ? esito.frammento.replace(/^<\w+/, '$& data-pm-slice="0 0 []"') : esito.frammento);
    this.incollando = false;
  }

  racconta({ sconosciuti, immaginiPerse }) {
    const note = [];
    if (sconosciuti.length) note.push(`Questi segnaposto non corrispondono a nessun dato e sono rimasti come testo: ${sconosciuti.slice(0, 8).join(", ")}${sconosciuti.length > 8 ? "..." : ""}.`);
    if (immaginiPerse) note.push(`${immaginiPerse === 1 ? "Un'immagine non è stata importata" : `${immaginiPerse} immagini non sono state importate`}: ${this.conPagine ? "aggiungi con il pulsante «Immagine» quelle che ti servono" : "nelle email si usano solo testo e tabelle"}.`);
    this.avvisa(note.join(" "));
  }

  finestraHtml(nuovo) {
    let file = null;
    const codice = el("textarea", { rows: 10, spellcheck: false, className: "codice" });
    const scelta = el("input", { type: "file", accept: ".html,.htm,text/html", onchange: async () => {
      file = scelta.files[0] ?? null;
      if (file) codice.value = await leggiFile(file);
    } });
    const modo = menu([["tutto", "Sostituisci il testo del documento"], ["cursore", "Inserisci dove si trova il cursore"]], this.editor?.isEmpty === false ? "cursore" : "tutto", () => {});
    const errore = el("p", { className: "errorlist", role: "alert" });
    const importa = el("button", { type: "button", onclick: async () => {
      errore.textContent = "";
      if (!codice.value.trim()) { errore.textContent = "Scegli un file o incolla il codice HTML."; return; }
      importa.disabled = true;
      try {
        const esito = await this.converti(codice.value);
        if (!esito.html) { errore.textContent = "Non ho trovato testo da importare."; return; }
        finestra.close();
        if (nuovo) {
          this.crea();
          this.documento.titolo = (esito.titolo || file?.name.replace(/\.[^.]+$/, "") || "Nuovo documento").slice(0, 200);
        }
        if (nuovo || modo.value === "tutto") this.editor.commands.setContent(esito.html); else this.inserisci(esito);
        if (nuovo) { this.disegnaElenco(); this.disegnaPannello(); }
        this.racconta(esito);
      } catch {
        errore.textContent = "Non riesco a leggere questo HTML.";
      } finally {
        importa.disabled = false;
      }
    } }, "Importa");
    const finestra = el("dialog", { className: "finestra-html", ariaLabel: "Importa HTML", onclose: () => finestra.remove() }, el("h2", {}, nuovo ? "Nuovo documento da HTML" : "Importa HTML"),
      riga("File HTML", scelta), riga("Oppure incolla qui il codice", codice), !nuovo && riga("Che cosa fare", modo, "Puoi tornare indietro con «Annulla»."),
      el("details", {}, el("summary", {}, "Come scrivere i campi nel file"),
        el("p", {}, "Scrivi il nome del campo o la sua etichetta tra doppie graffe. Valgono anche «Campo», [Campo], ${campo} e @@campo."),
        el("table", {}, el("tbody", {}, this.gruppi.flatMap((g) => g.voci).map(([chiave, nome]) => el("tr", {}, el("td", {}, nome), el("td", {}, el("code", {}, `{{${chiave.replace(/^(campo|valore):/, "")}}}`))))))),
      el("p", { className: "tenue" }, "Si conservano testo, titoli, elenchi, tabelle, allineamenti e immagini incluse nel file. Colori e tipi di carattere no."),
      errore, el("div", { className: "azioni" }, importa, el("button", { type: "button", className: "secondario", onclick: () => finestra.close() }, "Annulla")));
    document.body.append(finestra);
    finestra.showModal();
  }

  async caricaImmagine(scelta) {
    const [file] = scelta.files, editor = this.editor;
    scelta.value = "";
    if (!file) return;
    const dati = new FormData();
    dati.append("file", file);
    const risposta = await this.invia(this.immagini, dati);
    if (risposta.errore) return this.avvisa(risposta.errore, true);
    this.avvisa("");
    if (editor === this.editor) editor.chain().focus().insertContent({ type: "immagine", attrs: { id: risposta.id } }).run();
  }

  // --- a destra: impostazioni
  imposta(chiave, valore, normale) {
    if (valore === normale) delete this.documento[chiave]; else this.documento[chiave] = valore;
    this.cambiato();
    this.aspetto();
  }

  // Limita un documento o un'email a certe scelte fatte nell'attività.
  casi(d, attivita, cambia) {
    const scelte = (this.moduli.moduli.attivita[attivita]?.campi ?? []).filter((c) => c.tipo === "scelta");
    const guida = scelte.find((c) => c.nome === d.solo_se?.campo);
    if (!scelte.length && !d.solo_se) return [];
    return [riga("In quali casi", menu([["", "Sempre"], ...scelte.map((c) => [c.nome, `Secondo «${c.etichetta}»`])], guida?.nome ?? "", (v) => cambia(() => {
      if (v) d.solo_se = { campo: v, valori: [scelte.find((c) => c.nome === v).scelte[0][0]] }; else delete d.solo_se;
    }))), ...(guida?.scelte ?? []).map(([valore, nome]) => spunta(nome, d.solo_se.valori.includes(valore), (si) => cambia(() => {
      d.solo_se.valori = si ? [...d.solo_se.valori, valore] : d.solo_se.valori.filter((x) => x !== valore);
    })))];
  }

  disegnaPannello() {
    const d = this.documento;
    if (!d) return this.pannello.replaceChildren(el("p", { className: "tenue" }, "Le impostazioni compaiono quando c'è un documento."));
    const testo = (chiave, etichetta, aiuto) => riga(etichetta, el("input", { value: d[chiave] ?? "", maxLength: 200, oninput: (e) => {
      this.imposta(chiave, e.target.value, chiave === "titolo" ? null : "");
      if (chiave === "titolo") this.elenco.querySelector("[aria-current]").firstChild.textContent = d.titolo || "Senza titolo";
    } }), aiuto);
    const attivita = this.disegno.attivita();
    const cambia = (fai) => { fai(); this.cambiato(); this.disegnaPannello(); this.disegnaElenco(); };
    const pezzi = [el("button", { type: "button", id: "anteprima-pdf", onclick: (e) => this.anteprima(e.target) }, "Anteprima"),
      el("h2", {}, "Impostazioni"), testo("titolo", "Titolo", "Dà il nome ai file e compare nella richiesta."),
      riga("Crealo quando si completa", menu([...(attivita.some((a) => a.id === d.dopo) ? [] : [[d.dopo ?? "", "Scegli un'attività"]]), ...attivita.map((a) => [a.id, a.nome])], d.dopo ?? "",
        (v) => cambia(() => { d.dopo = v; delete d.solo_se; })), "I dati inseriti dopo quel momento non ci saranno. Dopo la pubblicazione vale anche per le richieste già in corso.")];
    pezzi.push(...this.casi(d, d.dopo, cambia));
    const opzioni = (chiave, etichetta, valori, normale) => riga(etichetta, menu(valori, String(d[chiave] ?? normale), (v) =>
      this.imposta(chiave, typeof normale === "number" ? Number(v) : v, normale)));
    pezzi.push(el("h2", {}, "Pagina"),
      opzioni("orientamento", "Orientamento", [["verticale", "A4 verticale"], ["orizzontale", "A4 orizzontale"]], "verticale"),
      opzioni("carattere", "Carattere", [["sans", "Senza grazie (come Arial)"], ["serif", "Con grazie (come Times)"]], "sans"),
      opzioni("corpo", "Dimensione del testo", [8, 9, 10, 11, 12, 13, 14, 15, 16].map((n) => [String(n), `${n} punti`]), 11),
      opzioni("margine", "Margini", [[10, "Stretti"], [20, "Normali"], [30, "Larghi"]].map(([v, n]) => [String(v), n]), 20),
      testo("intestazione", "Intestazione di ogni pagina"), testo("pie", "Piè di pagina"),
      spunta("Numeri di pagina", d.numeri !== false, (v) => this.imposta("numeri", v, true)),
      el("details", { className: "annulla" }, el("summary", {}, "Elimina il documento"),
        el("p", {}, "I documenti già creati restano nelle richieste."), el("button", { type: "button", className: "pericolo piccolo", onclick: () => {
          this.lista.splice(this.lista.indexOf(d), 1);
          this.cambiato();
          this.mostra();
        } }, "Elimina definitivamente")));
    this.pannello.replaceChildren(...pezzi);
  }

  colonneTabelle() {
    return Object.fromEntries(this.moduli.campi(true).filter((c) => c.colonne).map((c) => [`campo:${c.nome}`, c.colonne.map((x) => x.etichetta)]));
  }

  async anteprima(pulsante) {
    const dati = { documento: structuredClone(this.documento), etichette: this.etichette, tabelle: this.colonneTabelle() };
    pulsante.disabled = true;
    const risposta = await this.invia(this.anteprimaPdf, dati);
    pulsante.disabled = false;
    if (risposta.errore) return this.avvisa(risposta.errore, true);
    this.avvisa("");
    const indirizzo = URL.createObjectURL(risposta.file);
    const messaggio = el("p", {}, "Tra parentesi quadre ci sono i dati che verranno presi dalla richiesta.");
    const scaricaWord = async ({ target }) => {
      target.disabled = true;
      const word = await this.invia(this.anteprimaPdf, { ...dati, formato: "word" });
      target.disabled = false;
      if (word.errore) return void (messaggio.textContent = word.errore);
      const file = URL.createObjectURL(word.file);
      el("a", { href: file, download: "anteprima.docx" }).click();
      setTimeout(() => URL.revokeObjectURL(file), 60000);
    };
    const finestra = el("dialog", { className: "finestra-pdf", ariaLabel: "Anteprima PDF", onclose: () => { finestra.remove(); URL.revokeObjectURL(indirizzo); } },
      el("div", { className: "testata" }, messaggio,
        el("div", { className: "azioni" }, el("a", { className: "bottone secondario", href: indirizzo, download: "anteprima.pdf" }, "Scarica PDF"),
          el("button", { type: "button", className: "secondario", onclick: scaricaWord }, "Scarica Word"),
          el("button", { type: "button", onclick: () => finestra.close() }, "Chiudi"))),
      el("iframe", { src: indirizzo, title: "Anteprima PDF" }));
    document.body.append(finestra);
    finestra.showModal();
  }
}
