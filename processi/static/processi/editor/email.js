// Editor delle email: quando partono, chi le invia, a chi e con quale testo.
import { dataEsempio, el, menu, nomeInterno, riga, spunta } from "./comuni.js";
import { Documenti, FISSI } from "./documenti.js";
import { Editor, Node, StarterKit } from "../vendor/tiptap/tiptap.min.js";
import { t } from "../lingua.js";

const MOMENTI = [["attivata", t("C'è un'attività da svolgere")], ["completata", t("Un'attività viene completata")],
  ["conclusa", t("La richiesta si conclude")], ["annullata", t("La richiesta viene annullata")]];
const DATI = {
  [t("Questa email")]: { "destinatario:nome": t("Nome di chi la riceve"), "questa:attivita": t("Attività di cui si parla"),
    "questa:persona": t("Chi ha svolto l'ultima azione"), "questa:esito": t("Esito dell'attività"), "richiesta:collegamento": t("Collegamento per aprire la richiesta"),
    "richiesta:esito": t("Stato della richiesta") },
};
const testo = (text) => ({ type: "text", text }), dato = (chiave) => ({ type: "campo", attrs: { chiave } });
const paragrafo = (...content) => ({ type: "paragraph", content }), doc = (...content) => ({ type: "doc", content });

// Il testo da cui si parte è già un avviso utile: di solito basta ritoccarlo.
function testoIniziale(quando) {
  const richiesta = [testo(t("la richiesta n. ")), dato("richiesta:numero"), testo(", "), dato("richiesta:titolo"), testo(t(", di ")), dato("richiedente:nome")];
  const [oggetto, frase] = {
    attivata: [[testo(t("Da fare: ")), dato("questa:attivita")], [testo(t("c'è un'attività per te: ")), dato("questa:attivita"), testo(t(". Riguarda ")), ...richiesta, testo(".")]],
    completata: [[testo(t("Completata: ")), dato("questa:attivita")], [dato("questa:persona"), testo(t(" ha completato l'attività «")), dato("questa:attivita"), testo(t("» per ")), ...richiesta, testo(".")]],
    conclusa: [[testo(t("Richiesta n. ")), dato("richiesta:numero"), testo(" conclusa")], [testo(t("si è conclusa ")), ...richiesta, testo(t(". Esito: ")), dato("richiesta:esito"), testo(".")]],
    annullata: [[testo(t("Richiesta n. ")), dato("richiesta:numero"), testo(" annullata")], [testo(t("è stata annullata ")), ...richiesta, testo(".")]],
  }[quando];
  return { oggetto: doc(paragrafo(...oggetto)), contenuto: doc(paragrafo(testo(t("Gentile ")), dato("destinatario:nome"), testo(",")),
    paragrafo(...frase), paragrafo(testo(t("Aprila qui: ")), dato("richiesta:collegamento"))) };
}

export class EditorEmail extends Documenti {
  nomi = { titolo: t("Email"), nuovo: t("Nuova email"), testo: t("Testo dell'email"),
    vuoto: t("Un'email parte da sola quando succede qualcosa nella richiesta: per esempio avvisa chi deve svolgere la prossima attività.") };
  conPagine = false;

  constructor({ ruoli, mittenti, anteprimaEmail, ...altro }) {
    super(altro);
    Object.assign(this, { ruoli, mittenti, anteprimaEmail });
  }

  get lista() { return this.moduli.moduli.email; }

  dati() {
    const gruppi = super.dati();
    const senzaDocumento = gruppi.map((g) => (FISSI[g.nome] && g.voci.some(([k]) => k.startsWith("oggi:"))
      ? { nome: t("Data dell'invio"), voci: [["oggi:data", t("Data ({esempio})", { esempio: dataEsempio })], ["oggi:esteso", t("Data ({esempio})", { esempio: t("28 dicembre 2026") })]] } : g));
    return [...Object.entries(DATI).map(([nome, voci]) => ({ nome, aperto: true, voci: Object.entries(voci) })), ...senzaDocumento];
  }

  nomeAttivita(id) { return id === "*" ? t("qualsiasi attività") : this.disegno.attivita().find((a) => a.id === id)?.nome; }

  quando(d) {
    if (d.quando === "conclusa") return t("alla conclusione");
    if (d.quando === "annullata") return "all'annullamento";
    const nome = this.nomeAttivita(d.attivita);
    return nome ? `${d.quando === "attivata" ? t("da svolgere") : "completata"}: ${nome}` : t("attività da scegliere");
  }

  crea() {
    const nome = nomeInterno("email", new Set(this.lista.map((d) => d.nome)));
    this.lista.push({ nome, titolo: t("Avviso a chi tocca"), quando: "attivata", attivita: "*", a: ["incaricato"], ...testoIniziale("attivata") });
    this.cambiato();
    this.apri(nome);
    this.pannello.querySelector("input").select();
  }

  disegnaFoglio() {
    this.oggetto?.destroy();
    this.oggetto = null;
    super.disegnaFoglio();
    const email = this.documento;
    if (!email) return;
    this.pagina.className = "messaggio-email";
    const riquadro = el("div", {});
    this.testa.className = "oggetto-email";
    this.testa.replaceChildren(el("span", {}, t("Oggetto")), riquadro);
    this.oggetto = new Editor({
      element: riquadro, content: email.oggetto,
      extensions: [Node.create({ name: "doc", topNode: true, content: "paragraph" }),
        StarterKit.configure({ document: false, blockquote: false, bold: false, bulletList: false, code: false, codeBlock: false, hardBreak: false, heading: false,
          horizontalRule: false, italic: false, link: false, listItem: false, listKeymap: false, orderedList: false, strike: false, underline: false, trailingNode: false }),
        this.nodoCampo()],
      editorProps: { attributes: { "aria-label": t("Oggetto dell'email"), role: "textbox", spellcheck: "true", lang: "it" } },
      onUpdate: ({ editor }) => { email.oggetto = editor.getJSON(); this.cambiato(); },
      onFocus: ({ editor }) => { this.attivo = editor; },
    });
  }

  aspetto() {} // l'aspetto lo decide il programma di posta di chi riceve

  // --- a destra
  disegnaPannello() {
    const d = this.documento;
    if (!d) return this.pannello.replaceChildren(el("p", { className: "tenue" }, t("Le impostazioni compaiono quando c'è un'email.")));
    const cambia = (fai) => { fai(); this.cambiato(); this.disegnaPannello(); this.disegnaElenco(); };
    const attivita = this.disegno.attivita(), conAttivita = d.quando === "attivata" || d.quando === "completata";
    const pezzi = [el("button", { type: "button", id: "anteprima-email", onclick: (e) => this.anteprima(e.target) }, t("Anteprima")),
      el("h2", {}, t("Quando")),
      riga(t("Nome dell'email"), el("input", { value: d.titolo, maxLength: 200, oninput: (e) => {
        d.titolo = e.target.value;
        this.cambiato();
        this.elenco.querySelector("[aria-current]").firstChild.textContent = d.titolo || t("Senza nome");
      } }), t("Serve solo a riconoscerla qui.")),
      riga(t("Inviala quando"), menu(MOMENTI, d.quando, (v) => cambia(() => {
        const prima = testoIniziale(d.quando), dopo = testoIniziale(v);
        // Il testo proposto segue la scelta; quello già ritoccato resta com'è.
        for (const parte of ["oggetto", "contenuto"]) if (JSON.stringify(d[parte]) === JSON.stringify(prima[parte])) d[parte] = dopo[parte];
        d.quando = v;
        delete d.solo_se;
        if (v === "conclusa" || v === "annullata") delete d.attivita; else d.attivita ??= "*";
        if (v !== "attivata") d.a = d.a.filter((a) => a !== "incaricato");
        this.disegnaFoglio();
      })))];
    if (conAttivita) {
      pezzi.push(riga(t("Quale attività"), menu([...(this.nomeAttivita(d.attivita) ? [] : [[d.attivita ?? "", t("Scegli un'attività")]]), ["*", t("Qualsiasi")], ...attivita.map((a) => [a.id, a.nome])],
        d.attivita ?? "", (v) => cambia(() => { d.attivita = v; delete d.solo_se; }))));
      if (d.quando === "completata") pezzi.push(...this.casi(d, d.attivita, cambia));
    }
    pezzi.push(el("h2", {}, t("Chi la invia")), ...this.mittente(d, cambia), el("h2", {}, t("A chi")), ...this.destinatari(d, attivita, cambia));
    const documenti = this.moduli.moduli.documenti;
    if (documenti.length) {
      const scelti = d.allega ?? [];
      pezzi.push(el("fieldset", { className: "campo" }, el("legend", {}, t("Allega i PDF della richiesta")),
        documenti.map((x) => spunta(x.titolo, scelti.includes(x.nome), (si) => cambia(() => {
          const nuovi = si ? [...scelti, x.nome] : scelti.filter((n) => n !== x.nome);
          if (nuovi.length) d.allega = nuovi; else delete d.allega;
        }))), el("p", { className: "tenue" }, t("Solo quelli già creati quando l'email parte."))));
    }
    pezzi.push(el("details", { className: "annulla" }, el("summary", {}, t("Elimina l'email")), el("button", { type: "button", className: "pericolo piccolo", onclick: () => {
      this.lista.splice(this.lista.indexOf(d), 1);
      this.cambiato();
      this.mostra();
    } }, t("Elimina definitivamente"))));
    this.pannello.replaceChildren(...pezzi);
  }

  mittente(d, cambia) {
    const predefinito = this.mittenti.find((m) => m.predefinito);
    const voci = [["", predefinito ? t("Predefinito: {nome}", { nome: predefinito.nome }) : t("Account predefinito")], ...this.mittenti.map((m) => [String(m.id), m.nome])];
    if (d.da && !this.mittenti.some((m) => m.id === d.da)) voci.push([String(d.da), t("Account che non c'è più")]);
    return [riga(t("Account di posta"), menu(voci, String(d.da ?? ""), (v) => cambia(() => { if (v) d.da = Number(v); else delete d.da; })),
      this.mittenti.length ? null : t("Non c'è ancora nessun account: l'amministratore lo aggiunge da «Amministrazione», «Account di posta». Fino ad allora le email non partono.")),
    riga(t("Le risposte vanno"), menu([["", t("All'account di posta")], ["richiedente", t("A chi ha avviato la richiesta")], ["svolta", t("A chi ha svolto l'ultima azione")]], d.rispondi_a ?? "",
      (v) => cambia(() => { if (v) d.rispondi_a = v; else delete d.rispondi_a; })))];
  }

  destinatari(d, attivita, cambia) {
    const campi = this.moduli.campi().filter((c) => c.tipo === "email" || c.tipo === "persona");
    const possibili = new Map([["richiedente", t("Chi ha avviato la richiesta")], ...(d.quando === "attivata" ? [["incaricato", t("Chi deve svolgere l'attività")]] : []),
      ...attivita.map((a) => [`svolta:${a.id}`, t("Chi ha svolto «{nome}»", { nome: a.nome })]), ...this.ruoli.map((r) => [`ruolo:${r}`, t("Tutto il ruolo {r}", { r })]),
      ...campi.map((c) => [`campo:${c.nome}`, c.tipo === "persona" ? t("La persona memorizzata in «{etichetta}»", { etichetta: c.etichetta }) : t("Indirizzo scritto in «{etichetta}»", { etichetta: c.etichetta })])]);
    const nome = (a) => possibili.get(a) ?? (a.includes("@") && !a.includes(":") ? a : t("{a} (non c'è più)", { a }));
    const aggiungi = (a) => cambia(() => { if (!d.a.includes(a)) d.a.push(a); });
    const indirizzo = el("input", { type: "email", placeholder: "nome@ente.it", ariaLabel: t("Altro indirizzo"), onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); aggiungiIndirizzo(); } } });
    const aggiungiIndirizzo = () => { if (indirizzo.value.trim() && indirizzo.reportValidity()) aggiungi(indirizzo.value.trim()); };
    return [d.a.length ? el("ul", { className: "destinatari" }, d.a.map((a) => el("li", {}, nome(a),
      el("button", { type: "button", className: "link", ariaLabel: `Togli ${nome(a)}`, onclick: () => cambia(() => { d.a = d.a.filter((x) => x !== a); }) }, t("Togli"))))) : el("p", { className: "tenue" }, t("Nessun destinatario.")),
    riga(t("Aggiungi un destinatario"), menu([["", t("Scegli...")], ...[...possibili].filter(([a]) => !d.a.includes(a))], "", (a) => a && aggiungi(a))),
    riga(t("Oppure un indirizzo"), indirizzo, t("Ognuno riceve un messaggio separato e non vede gli altri.")),
    el("button", { type: "button", className: "secondario piccolo", onclick: aggiungiIndirizzo }, t("Aggiungi indirizzo"))];
  }

  async anteprima(pulsante) {
    pulsante.disabled = true;
    const risposta = await this.invia(this.anteprimaEmail, { email: this.documento, etichette: this.etichette, tabelle: this.colonneTabelle() });
    pulsante.disabled = false;
    if (risposta.errore) return this.avvisa(risposta.errore, true);
    this.avvisa("");
    const cornice = el("iframe", { title: t("Anteprima dell'email"), srcdoc: risposta.html });
    cornice.setAttribute("sandbox", "");
    const finestra = el("dialog", { className: "finestra-pdf", ariaLabel: "Anteprima dell'email", onclose: () => finestra.remove() },
      el("div", { className: "testata" }, el("div", {}, el("strong", {}, risposta.oggetto), el("p", { className: "tenue" }, t("Tra parentesi quadre ci sono i dati che verranno presi dalla richiesta."))),
        el("button", { type: "button", onclick: () => finestra.close() }, t("Chiudi"))), cornice);
    document.body.append(finestra);
    finestra.showModal();
  }
}
