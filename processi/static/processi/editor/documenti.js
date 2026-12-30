// Editor dei documenti di stampa unione: testo fisso più dati presi dalla richiesta.
import { dataEsempio, el, menu, nomeInterno, riga, spunta } from "./comuni.js";
import { converti, leggiFile, sembraCodice } from "./importa.js";
import { Editor, Extension, ListItem, Node, StarterKit, TableCell, TableHeader, TableKit, TextAlign, mergeAttributes }
  from "../vendor/tiptap/tiptap.min.js";
import { t } from "../lingua.js";

export const FISSI = {
  [t("La richiesta")]: { "richiesta:numero": t("Numero della richiesta"), "richiesta:titolo": t("Titolo della richiesta"),
    "richiesta:processo": t("Nome del processo"), "richiesta:data": t("Data della richiesta") },
  [t("Chi l'ha avviata")]: { "richiedente:nome": t("Nome del richiedente"), "richiedente:email": t("Email del richiedente") },
  [t("Data di creazione del documento")]: { "oggi:data": t("Data del documento ({esempio})", { esempio: dataEsempio }), "oggi:esteso": t("Data del documento ({esempio})", { esempio: t("28 dicembre 2026") }) },
};
const SVOLTA = { persona: t("chi l'ha svolta"), data: t("data"), ora: t("ora"), esito: t("esito") };
const DENTRO_CELLA = "(paragraph | heading | bulletList | orderedList | horizontalRule | immagine)+";
const righe = (larghezze) => `<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">${larghezze.map(([x, l], i) =>
  `<rect x="${x}" y="${2 + i * 4}" width="${l}" height="1.6" fill="currentColor"/>`).join("")}</svg>`;
const ALLINEAMENTI = [
  ["left", t("A sinistra"), righe([[1, 14], [1, 9], [1, 14]])], ["center", t("Al centro"), righe([[1, 14], [3.5, 9], [1, 14]])],
  ["right", t("A destra"), righe([[1, 14], [6, 9], [1, 14]])], ["justify", t("Giustificato"), righe([[1, 14], [1, 14], [1, 14]])],
];

export class Documenti {
  // Testi e differenze che l'editor delle email ridefinisce.
  nomi = { titolo: t("Documenti"), nuovo: t("Nuovo documento"), testo: t("Testo del documento"),
    vuoto: t("Un documento unisce un testo fisso ai dati della richiesta e diventa un PDF e un file Word quando l'attività scelta viene completata.") };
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
      ...campi.filter((c) => c.codice === a.id).map((c) => [`campo:${c.nome}`, c.variabile ? t("{etichetta} (variabile)", { etichetta: c.etichetta }) : c.etichetta]),
      ...Object.entries(SVOLTA).map(([k, v]) => [`attivita:${a.id}:${k}`, `${a.nome}: ${v}`])] }));
    gruppi.splice(2, 0, ...attivita);
    if (parametri.size) gruppi.push({ nome: t("Valori da impostare"), voci: this.moduli.moduli.parametri.map((p) => [`valore:${p.nome}`, p.etichetta]) });
    return gruppi;
  }

  // --- a sinistra: documenti e dati da inserire
  disegnaElenco() {
    this.elenco.replaceChildren(el("h2", {}, this.nomi.titolo),
      el("ul", { className: "scelte-attivita" }, this.lista.map((d) => el("li", {},
        el("button", { type: "button", "aria-current": d.nome === this.scelto ? "true" : null, onclick: () => this.apri(d.nome) },
          d.titolo || t("Senza titolo"), el("span", { className: "tenue" }, this.quando(d)))))),
      el("div", { className: "azioni avvolgi" }, el("button", { type: "button", className: "secondario piccolo", id: `nuovo-${this.nomi.titolo.toLowerCase()}`, onclick: () => this.crea() }, this.nomi.nuovo),
      this.conPagine && el("button", { type: "button", className: "secondario piccolo", id: "nuovo-da-html", onclick: () => this.finestraHtml(true) }, t("Nuovo da HTML"))));
    if (!this.documento) return;
    this.elenco.append(el("h2", {}, t("Inserisci un dato")), el("p", { className: "tenue" }, t("Fai clic su un dato per metterlo dove si trova il cursore.")),
      ...this.gruppi.map((g) => el("details", { open: Boolean(g.aperto && g.voci.length > 4) }, el("summary", {}, g.nome),
        el("div", { className: "tipi" }, g.voci.map(([chiave, nome]) => el("button", { type: "button", className: "secondario piccolo", "data-chiave": chiave,
          onmousedown: (e) => e.preventDefault(),
          onclick: () => this.comando((c) => c.insertContent({ type: "campo", attrs: { chiave } }), this.attivo) }, nome))))));
  }

  quando(d) {
    const dopo = this.disegno.attivita().find((a) => a.id === d.dopo);
    return dopo ? t("dopo «{nome}»", { nome: dopo.nome }) : t("attività da scegliere");
  }

  crea() {
    const attivita = this.disegno.attivita();
    const nome = nomeInterno("documento", new Set(this.lista.map((d) => d.nome)));
    this.lista.push({ nome, titolo: t("Nuovo documento"), dopo: attivita.at(-1)?.id ?? "", contenuto: { type: "doc", content: [{ type: "paragraph" }] } });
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
    const documento = this.documento, barra = el("div", { className: "barra-testo", role: "toolbar", ariaLabel: t("Formato del testo") });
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
    this.coda.replaceChildren(el("span", {}, d.pie ?? ""), el("span", {}, d.numeri === false ? "" : t("Pagina 1 di 1")));
  }

  nodoCampo() {
    const documenti = this;
    return Node.create({
      name: "campo", group: "inline", inline: true, atom: true,
      addAttributes: () => ({ chiave: { default: "", parseHTML: (e) => e.dataset.chiave, renderHTML: (a) => ({ "data-chiave": a.chiave }) } }),
      parseHTML: () => [{ tag: "span[data-chiave]" }],
      renderHTML: ({ HTMLAttributes, node }) => ["span", mergeAttributes(HTMLAttributes, { class: `dato${documenti.etichette[node.attrs.chiave] ? "" : " manca"}` }),
        documenti.etichette[node.attrs.chiave] ?? t("dato che non esiste più")],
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
      renderHTML: ({ HTMLAttributes: { width, ...altri }, node }) => ["div", altri, ["img", { src: `${documenti.immagini}${node.attrs.id}/`, alt: t("Immagine"), width }]],
    });
    const interruzione = Node.create({ name: "interruzione", group: "block", atom: true,
      parseHTML: () => [{ tag: "div[data-interruzione]" }], renderHTML: () => ["div", { "data-interruzione": "" }, t("Nuova pagina")] });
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
    const stile = menu([["0", t("Testo normale")], ["1", t("Titolo grande")], ["2", t("Titolo medio")], ["3", t("Titolo piccolo")]], "0", (v) =>
      esegui((c) => (v === "0" ? c.setParagraph() : c.setHeading({ level: Number(v) })))());
    stile.ariaLabel = t("Stile del paragrafo");
    const carica = el("input", { type: "file", accept: "image/png,image/jpeg", className: "nascosto", onchange: (e) => this.caricaImmagine(e.target) });
    const tabella = gruppo(t("Tabella"),
      tasto(t("Aggiungi una riga sotto"), t("+ riga"), (c) => c.addRowAfter()), tasto(t("Aggiungi una colonna a destra"), t("+ colonna"), (c) => c.addColumnAfter()),
      tasto(t("Elimina la riga"), t("− riga"), (c) => c.deleteRow()), tasto(t("Elimina la colonna"), t("− colonna"), (c) => c.deleteColumn()),
      tasto(t("Unisci o dividi le celle selezionate"), t("Unisci/dividi"), (c) => c.mergeOrSplit(), null, () => this.editor.can().mergeOrSplit()),
      tasto(t("Riga di intestazione"), t("Intestazione"), (c) => c.toggleHeaderRow()),
      tasto(t("Mostra i bordi"), t("Bordi"), (c) => c.updateAttributes("table", { bordi: !this.editor.getAttributes("table").bordi }), () => this.editor.getAttributes("table").bordi),
      tasto(t("Elimina la tabella"), t("Elimina tabella"), (c) => c.deleteTable()));
    const larghezza = menu([10, 20, 30, 40, 50, 75, 100].map((n) => [String(n), t("Larga {n}%", { n })]), "30", (v) =>
      esegui((c) => c.updateAttributes("immagine", { larghezza: Number(v) }))());
    larghezza.ariaLabel = t("Larghezza dell'immagine");
    const figura = gruppo(t("Immagine"), larghezza, tasto(t("Elimina l'immagine"), t("Elimina immagine"), (c) => c.deleteSelection()));
    barra.append(gruppo(t("Stile"), stile),
      gruppo(t("Carattere"), tasto(t("Grassetto"), "<b>G</b>", (c) => c.toggleBold(), () => this.editor.isActive("bold")),
        tasto(t("Corsivo"), "<i>C</i>", (c) => c.toggleItalic(), () => this.editor.isActive("italic")),
        tasto(t("Sottolineato"), "<u>S</u>", (c) => c.toggleUnderline(), () => this.editor.isActive("underline"))),
      gruppo(t("Allineamento"), ...ALLINEAMENTI.map(([v, nome, segno]) => tasto(nome, segno, (c) => c.setTextAlign(v), () => this.editor.isActive({ textAlign: v })))),
      gruppo(t("Elenchi"), tasto(t("Elenco puntato"), t("• Elenco"), (c) => c.toggleBulletList(), () => this.editor.isActive("bulletList")),
        tasto(t("Elenco numerato"), t("1. Elenco"), (c) => c.toggleOrderedList(), () => this.editor.isActive("orderedList"))),
      gruppo(t("Inserisci"), tasto(t("Inserisci una tabella"), t("Tabella"), (c) => c.insertTable({ rows: 3, cols: 3, withHeaderRow: true }), null, () => !this.editor.isActive("table")),
        this.conPagine && el("label", { className: "bottone secondario piccolo" }, t("Immagine"), carica),
        tasto(t("Inserisci una linea"), t("Linea"), (c) => c.setHorizontalRule()),
        this.conPagine && tasto(t("Inserisci un'interruzione di pagina"), t("Nuova pagina"), (c) => c.insertContent({ type: "interruzione" }), null, () => !this.editor.isActive("table") && !this.editor.isActive("listItem")),
        el("button", { type: "button", className: "secondario piccolo", id: `importa-html-${this.nomi.titolo.toLowerCase()}`, onclick: () => this.finestraHtml(false) }, "HTML")),
      gruppo(t("Modifiche"), tasto(t("Annulla la modifica"), t("Annulla¦modifica"), (c) => c.undo(), null, () => this.editor.can().undo()),
        tasto(t("Ripeti la modifica"), t("Ripeti"), (c) => c.redo(), null, () => this.editor.can().redo())),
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
      .catch(() => this.avvisa(t("Non riesco a leggere quello che hai incollato."), true));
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
    if (sconosciuti.length) note.push(t("Questi segnaposto non corrispondono a nessun dato e sono rimasti come testo: {elenco}.", { elenco: sconosciuti.slice(0, 8).join(", ") + (sconosciuti.length > 8 ? "..." : "") }));
    if (immaginiPerse) note.push(`${immaginiPerse === 1 ? t("Un'immagine non è stata importata") : t("{immaginiPerse} immagini non sono state importate", { immaginiPerse })}: ${this.conPagine ? t("aggiungi con il pulsante «Immagine» quelle che ti servono") : t("nelle email si usano solo testo e tabelle")}.`);
    this.avvisa(note.join(" "));
  }

  finestraHtml(nuovo) {
    let file = null;
    const codice = el("textarea", { rows: 10, spellcheck: false, className: "codice" });
    const scelta = el("input", { type: "file", accept: ".html,.htm,text/html", onchange: async () => {
      file = scelta.files[0] ?? null;
      if (file) codice.value = await leggiFile(file);
    } });
    const modo = menu([["tutto", t("Sostituisci il testo del documento")], ["cursore", t("Inserisci dove si trova il cursore")]], this.editor?.isEmpty === false ? "cursore" : "tutto", () => {});
    const errore = el("p", { className: "errorlist", role: "alert" });
    const importa = el("button", { type: "button", onclick: async () => {
      errore.textContent = "";
      if (!codice.value.trim()) { errore.textContent = t("Scegli un file o incolla il codice HTML."); return; }
      importa.disabled = true;
      try {
        const esito = await this.converti(codice.value);
        if (!esito.html) { errore.textContent = t("Non ho trovato testo da importare."); return; }
        finestra.close();
        if (nuovo) {
          this.crea();
          this.documento.titolo = (esito.titolo || file?.name.replace(/\.[^.]+$/, "") || t("Nuovo documento")).slice(0, 200);
        }
        if (nuovo || modo.value === "tutto") this.editor.commands.setContent(esito.html); else this.inserisci(esito);
        if (nuovo) { this.disegnaElenco(); this.disegnaPannello(); }
        this.racconta(esito);
      } catch {
        errore.textContent = t("Non riesco a leggere questo HTML.");
      } finally {
        importa.disabled = false;
      }
    } }, t("Importa"));
    const finestra = el("dialog", { className: "finestra-html", ariaLabel: "Importa HTML", onclose: () => finestra.remove() }, el("h2", {}, nuovo ? t("Nuovo documento da HTML") : t("Importa HTML")),
      riga(t("File HTML"), scelta), riga(t("Oppure incolla qui il codice"), codice), !nuovo && riga(t("Che cosa fare"), modo, t("Puoi tornare indietro con «Annulla».")),
      el("details", {}, el("summary", {}, t("Come scrivere i campi nel file")),
        el("p", {}, t("Scrivi il nome del campo o la sua etichetta tra doppie graffe. Valgono anche «Campo», [Campo], ${campo} e @@campo.")),
        el("table", {}, el("tbody", {}, this.gruppi.flatMap((g) => g.voci).map(([chiave, nome]) => el("tr", {}, el("td", {}, nome), el("td", {}, el("code", {}, `{{${chiave.replace(/^(campo|valore):/, "")}}}`))))))),
      el("p", { className: "tenue" }, t("Si conservano testo, titoli, elenchi, tabelle, allineamenti e immagini incluse nel file. Colori e tipi di carattere no.")),
      errore, el("div", { className: "azioni" }, importa, el("button", { type: "button", className: "secondario", onclick: () => finestra.close() }, t("Annulla"))));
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
    return [riga(t("In quali casi"), menu([["", t("Sempre")], ...scelte.map((c) => [c.nome, t("Secondo «{etichetta}»", { etichetta: c.etichetta })])], guida?.nome ?? "", (v) => cambia(() => {
      if (v) d.solo_se = { campo: v, valori: [scelte.find((c) => c.nome === v).scelte[0][0]] }; else delete d.solo_se;
    }))), ...(guida?.scelte ?? []).map(([valore, nome]) => spunta(nome, d.solo_se.valori.includes(valore), (si) => cambia(() => {
      d.solo_se.valori = si ? [...d.solo_se.valori, valore] : d.solo_se.valori.filter((x) => x !== valore);
    })))];
  }

  disegnaPannello() {
    const d = this.documento;
    if (!d) return this.pannello.replaceChildren(el("p", { className: "tenue" }, t("Le impostazioni compaiono quando c'è un documento.")));
    const testo = (chiave, etichetta, aiuto) => riga(etichetta, el("input", { value: d[chiave] ?? "", maxLength: 200, oninput: (e) => {
      this.imposta(chiave, e.target.value, chiave === "titolo" ? null : "");
      if (chiave === "titolo") this.elenco.querySelector("[aria-current]").firstChild.textContent = d.titolo || t("Senza titolo");
    } }), aiuto);
    const attivita = this.disegno.attivita();
    const cambia = (fai) => { fai(); this.cambiato(); this.disegnaPannello(); this.disegnaElenco(); };
    const pezzi = [el("button", { type: "button", id: "anteprima-pdf", onclick: (e) => this.anteprima(e.target) }, t("Anteprima")),
      el("h2", {}, t("Impostazioni")), testo("titolo", t("Titolo"), t("Dà il nome ai file e compare nella richiesta.")),
      riga(t("Crealo quando si completa"), menu([...(attivita.some((a) => a.id === d.dopo) ? [] : [[d.dopo ?? "", t("Scegli un'attività")]]), ...attivita.map((a) => [a.id, a.nome])], d.dopo ?? "",
        (v) => cambia(() => { d.dopo = v; delete d.solo_se; })), t("I dati inseriti dopo quel momento non ci saranno. Dopo la pubblicazione vale anche per le richieste già in corso."))];
    pezzi.push(...this.casi(d, d.dopo, cambia));
    const opzioni = (chiave, etichetta, valori, normale) => riga(etichetta, menu(valori, String(d[chiave] ?? normale), (v) =>
      this.imposta(chiave, typeof normale === "number" ? Number(v) : v, normale)));
    pezzi.push(el("h2", {}, t("Pagina")),
      opzioni("orientamento", t("Orientamento"), [["verticale", t("A4 verticale")], ["orizzontale", t("A4 orizzontale")]], "verticale"),
      opzioni("carattere", t("Carattere"), [["sans", t("Senza grazie (come Arial)")], ["serif", t("Con grazie (come Times)")]], "sans"),
      opzioni("corpo", t("Dimensione del testo"), [8, 9, 10, 11, 12, 13, 14, 15, 16].map((n) => [String(n), t("{n} punti", { n })]), 11),
      opzioni("margine", t("Margini"), [[10, t("Stretti")], [20, t("Normali")], [30, t("Larghi")]].map(([v, n]) => [String(v), n]), 20),
      testo("intestazione", t("Intestazione di ogni pagina")), testo("pie", t("Piè di pagina")),
      spunta(t("Numeri di pagina"), d.numeri !== false, (v) => this.imposta("numeri", v, true)),
      el("details", { className: "annulla" }, el("summary", {}, t("Elimina il documento")),
        el("p", {}, t("I documenti già creati restano nelle richieste.")), el("button", { type: "button", className: "pericolo piccolo", onclick: () => {
          this.lista.splice(this.lista.indexOf(d), 1);
          this.cambiato();
          this.mostra();
        } }, t("Elimina definitivamente"))));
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
    const messaggio = el("p", {}, t("Tra parentesi quadre ci sono i dati che verranno presi dalla richiesta."));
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
        el("div", { className: "azioni" }, el("a", { className: "bottone secondario", href: indirizzo, download: "anteprima.pdf" }, t("Scarica PDF")),
          el("button", { type: "button", className: "secondario", onclick: scaricaWord }, t("Scarica Word")),
          el("button", { type: "button", onclick: () => finestra.close() }, t("Chiudi")))),
      el("iframe", { src: indirizzo, title: t("Anteprima PDF") }));
    document.body.append(finestra);
    finestra.showModal();
  }
}
