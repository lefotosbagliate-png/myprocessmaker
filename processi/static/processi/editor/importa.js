// Converte una pagina HTML qualsiasi in quello che i documenti sanno contenere:
// paragrafi, titoli, elenchi, tabelle, immagini e campi. Il resto (colori, colonne, script) si perde.

const BLOCCHI = new Set(["block", "flex", "grid", "list-item", "table", "flow-root", "table-row", "table-cell",
  "table-row-group", "table-header-group", "table-footer-group", "table-caption"]);
// Segnaposto dei modelli più comuni. I primi si segnalano se non corrispondono a un dato, gli altri possono essere testo normale.
const SEGNAPOSTO = /\{\{\{?\s*([^{}]+?)\s*\}?\}\}|\$\{\s*([^{}]+?)\s*\}|@[@#%=?$!]([A-Za-z_]\w*)|«\s*([^«»]+?)\s*»|<<\s*([^<>]+?)\s*>>|\[\s*([^[\]]+?)\s*\]/g;
const semplice = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9:]+/g, "_").replace(/^_+|_+$/g, "");

export function sembraCodice(testo) {
  return /^\s*<(!doctype|html|head|body|style|table|div|section|article|header|p|h[1-6]|ul|ol|span|b|strong|img|!--)\b[^]*>\s*$/i.test(testo) || /^\s*<!--[^]*>\s*$/.test(testo);
}

export async function leggiFile(file) {
  const dati = await file.arrayBuffer();
  if (new Uint8Array(dati.slice(0, 2)).join() === "255,254") return new TextDecoder("utf-16le").decode(dati);
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(dati);
  } catch {
    return new TextDecoder("windows-1252").decode(dati); // tipico dei file salvati da vecchi programmi Windows
  }
}

// `etichette`: chiave del dato -> nome mostrato. `carica(blob)`: salva un'immagine e ne restituisce l'id, o null.
export async function converti(html, { etichette, carica }) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  const titolo = doc.title.trim();
  const cornice = await apri(doc);
  try {
    const lettore = new Lettore(cornice.contentDocument, indice(etichette), carica);
    await lettore.leggi(cornice.contentDocument.body);
    return { titolo, html: lettore.esce.innerHTML, frammento: lettore.frammento(), sconosciuti: [...lettore.sconosciuti], immaginiPerse: lettore.immaginiPerse };
  } finally {
    cornice.remove();
  }
}

// La pagina si apre in una cornice isolata, senza script né rete: serve solo a sapere come il browser applica gli stili.
async function apri(doc) {
  doc.querySelectorAll("script, noscript, link, iframe, object, embed, base, meta, template").forEach((n) => n.remove());
  for (const img of doc.querySelectorAll("img, source")) {
    img.removeAttribute("srcset");
    if (!/^data:image\//i.test(img.getAttribute("src") ?? "")) img.removeAttribute("src");
  }
  const regola = doc.createElement("meta");
  regola.httpEquiv = "Content-Security-Policy";
  regola.content = "default-src 'none'; style-src 'unsafe-inline'; img-src data:";
  doc.head.prepend(regola);
  const cornice = document.createElement("iframe");
  cornice.setAttribute("sandbox", "allow-same-origin");
  cornice.setAttribute("aria-hidden", "true");
  cornice.style.cssText = "position:fixed;left:-10000px;top:0;width:642px;height:900px;border:0"; // 170 mm: la larghezza utile di un A4
  cornice.srcdoc = `<!DOCTYPE html>${doc.documentElement.outerHTML}`;
  const pronta = new Promise((fatto) => { cornice.onload = fatto; });
  document.body.append(cornice);
  await Promise.race([pronta, new Promise((fatto) => { setTimeout(fatto, 5000); })]);
  return cornice;
}

function indice(etichette) {
  const trovati = new Map();
  const aggiungi = (nome, chiave) => { if (nome && !trovati.has(nome)) trovati.set(nome, chiave); };
  for (const chiave of Object.keys(etichette)) aggiungi(semplice(chiave), chiave);
  for (const chiave of Object.keys(etichette)) if (/^(campo|valore):/.test(chiave)) aggiungi(semplice(chiave.split(":")[1]), chiave);
  for (const [chiave, nome] of Object.entries(etichette)) aggiungi(semplice(nome), chiave);
  return trovati;
}

class Lettore {
  constructor(doc, dati, carica) {
    Object.assign(this, { doc, dati, carica, sconosciuti: new Set(), immaginiPerse: 0 });
    this.nuovo = document.implementation.createHTMLDocument("");
    this.esce = this.nuovo.createElement("div");
    this.larghezza = doc.body.clientWidth || 642;
  }

  crea(nome, attributi = {}) {
    const nodo = this.nuovo.createElement(nome);
    for (const [k, v] of Object.entries(attributi)) if (v != null) nodo.setAttribute(k, v);
    return nodo;
  }

  async leggi(corpo) {
    await this.blocco(corpo, this.esce, {});
    this.chiudi(this.esce);
  }

  // Un solo paragrafo incollato deve entrare nella riga dove si trova il cursore.
  frammento() {
    // Dopo una figura o un'interruzione serve una riga dove continuare a scrivere, altrimenti il primo tasto le sostituisce.
    if (["DIV", "HR"].includes(this.esce.lastElementChild?.tagName)) this.esce.append(this.crea("p"));
    const [primo] = this.esce.children;
    return this.esce.children.length === 1 && primo?.tagName === "P" && !primo.style.textAlign ? primo.innerHTML : this.esce.innerHTML;
  }

  // --- testo in riga: si raccoglie in un paragrafo aperto finché non arriva un blocco
  paragrafo(esce, dove) {
    if (!esce.aperto) {
      esce.aperto = this.crea(dove.titolo && !dove.voce ? `h${dove.titolo}` : "p");
      if (dove.allinea) esce.aperto.style.textAlign = dove.allinea;
      esce.append(esce.aperto);
    }
    return esce.aperto;
  }

  chiudi(esce) {
    const p = esce.aperto;
    esce.aperto = null;
    if (!p) return;
    // Un «a capo» alla fine di un paragrafo nel browser non si vede.
    if (p.lastChild?.nodeName === "BR" && p.childNodes.length > 1) p.lastChild.remove();
    if (!p.textContent.replace(/[ \t\r\n]+/g, "") && !p.querySelector("br, [data-chiave]")) p.remove();
  }

  testo(contenuto, esce, dove, stile) {
    const pieno = stile.whiteSpace.startsWith("pre") || stile.whiteSpace === "break-spaces";
    if (!pieno) contenuto = contenuto.replace(/[ \t\r\n\f]+/g, " ");
    if (!esce.aperto && !contenuto.trim() && !contenuto.includes("\u00a0")) return;
    const p = this.paragrafo(esce, dove);
    const metti = (nodo) => {
      if (dove.sottolinea) nodo = this.avvolgi("u", nodo);
      if (stile.fontStyle !== "normal") nodo = this.avvolgi("em", nodo);
      if (Number(stile.fontWeight) >= 600 && !dove.titolo) nodo = this.avvolgi("strong", nodo);
      p.append(nodo);
    };
    const scrivi = (t) => t.split(pieno ? /\r?\n/ : /$^/).forEach((riga, i) => {
      if (i) p.append(this.crea("br"));
      if (riga) metti(this.nuovo.createTextNode(riga));
    });
    let da = 0;
    for (const trovato of contenuto.matchAll(SEGNAPOSTO)) {
      const nome = trovato.slice(1).find((v) => v !== undefined), chiave = this.dati.get(semplice(nome));
      if (!chiave) {
        if (trovato[1] || trovato[2] || trovato[3]) this.sconosciuti.add(trovato[0]);
        continue;
      }
      scrivi(contenuto.slice(da, trovato.index));
      metti(this.crea("span", { "data-chiave": chiave }));
      da = trovato.index + trovato[0].length;
    }
    scrivi(contenuto.slice(da));
  }

  avvolgi(nome, figlio) { const n = this.crea(nome); n.append(figlio); return n; }

  // --- elementi
  async figli(nodo, esce, dove) {
    const stile = this.doc.defaultView.getComputedStyle(nodo);
    for (const figlio of nodo.childNodes) {
      if (figlio.nodeType === 3) this.testo(figlio.data, esce, dove, stile);
      else if (figlio.nodeType === 1) await this.elemento(figlio, esce, dove);
    }
  }

  async elemento(nodo, esce, dove) {
    const stile = this.doc.defaultView.getComputedStyle(nodo), nome = nodo.tagName;
    if (stile.display === "none" || /mso-list:\s*ignore/i.test(nodo.getAttribute("style") ?? "") || ["STYLE", "TITLE", "SVG", "svg"].includes(nome)) return;
    if (nome === "BR") {
      // Word e altri usano <br> anche per cambiare pagina.
      if (dove.dentro || !/page|always/.test(nodo.getAttribute("style") ?? "")) this.paragrafo(esce, dove).append(this.crea("br"));
      else this.nuovaPagina(esce);
      return;
    }
    if (nome === "IMG") return this.immagine(nodo, esce, dove);
    if (nodo.dataset.chiave) { this.paragrafo(esce, dove).append(this.crea("span", { "data-chiave": nodo.dataset.chiave })); return; }
    if (["INPUT", "TEXTAREA", "SELECT", "BUTTON"].includes(nome)) return;
    const qui = { ...dove, sottolinea: dove.sottolinea || (nome !== "A" && stile.textDecorationLine.includes("underline")) };
    if (!BLOCCHI.has(stile.display) && nome !== "HR") return this.figli(nodo, esce, qui);
    this.chiudi(esce);
    if (!dove.dentro && /page|left|right/.test(stile.breakBefore) && esce.children.length) this.nuovaPagina(esce);
    if (nome === "HR") { if (!dove.voce) esce.append(this.crea("hr")); }
    else await this.blocco(nodo, esce, qui);
    this.chiudi(esce);
    if (!dove.dentro && /page|left|right/.test(stile.breakAfter)) this.nuovaPagina(esce);
  }

  nuovaPagina(esce) { this.chiudi(esce); esce.append(this.crea("div", { "data-interruzione": "" })); }

  async blocco(nodo, esce, dove) {
    const stile = this.doc.defaultView.getComputedStyle(nodo), nome = nodo.tagName;
    const allinea = { center: "center", "-webkit-center": "center", "-moz-center": "center", right: "right", "-webkit-right": "right", "-moz-right": "right", end: "right", justify: "justify" }[stile.textAlign];
    const qui = { ...dove, allinea };
    if (/^H[1-6]$/.test(nome)) return this.figli(nodo, esce, { ...qui, titolo: Math.min(3, Number(nome[1])) });
    if (nome === "UL" || nome === "OL") return this.elenco(nodo, esce, qui);
    if (nome === "TABLE") return this.tabella(nodo, esce, qui);
    const word = nome === "P" && /mso-list:\s*l\d/i.test(nodo.getAttribute("style") ?? "");
    if (word) return this.voceWord(nodo, esce, qui);
    await this.figli(nodo, esce, qui);
    // Le righe vuote volute, come <p>&nbsp;</p>, restano.
    if (nome === "P" && !esce.aperto && !nodo.textContent.trim() && nodo.textContent.includes("\u00a0")) esce.append(this.crea("p"));
  }

  async elenco(nodo, esce, dove) {
    const lista = this.crea(nodo.tagName.toLowerCase(), { start: nodo.tagName === "OL" && nodo.start > 1 ? nodo.start : null });
    for (const voce of nodo.children) {
      if (["UL", "OL"].includes(voce.tagName) && lista.lastChild) { await this.elenco(voce, lista.lastChild, { ...dove, dentro: true, voce: true }); continue; }
      const li = this.crea("li");
      await this.blocco(voce, li, { ...dove, dentro: true, voce: true });
      this.chiudi(li);
      if (!li.children.length) continue;
      if (li.firstChild.tagName !== "P") li.prepend(this.crea("p"));
      lista.append(li);
    }
    if (lista.children.length) esce.append(lista);
  }

  // Word incolla gli elenchi come paragrafi con il segno scritto nel testo.
  async voceWord(nodo, esce, dove) {
    const segno = [...nodo.querySelectorAll("[style]")].find((n) => /mso-list:\s*ignore/i.test(n.getAttribute("style")))?.textContent.trim() ?? "";
    const tipo = /^\(?[0-9a-z]{1,4}[.)]/i.test(segno) ? "ol" : "ul";
    let lista = esce.lastElementChild;
    if (!lista?.daWord || lista.localName !== tipo) { lista = this.crea(tipo); lista.daWord = true; esce.append(lista); }
    const li = this.crea("li");
    await this.figli(nodo, li, { ...dove, dentro: true, voce: true });
    this.chiudi(li);
    if (li.children.length) lista.append(li);
  }

  async tabella(nodo, esce, dove) {
    const righe = [...nodo.rows].filter((r) => r.cells.length), celle = righe.flatMap((r) => [...r.cells]);
    if (nodo.caption) { await this.figli(nodo.caption, esce, { ...dove, allinea: "center" }); this.chiudi(esce); }
    // Le tabelle usate per impaginare (una cella sola, o dentro un'altra tabella) si sciolgono nel testo.
    if (dove.dentro || celle.length < 2) {
      for (const cella of celle) { await this.blocco(cella, esce, dove); this.chiudi(esce); }
      return;
    }
    const larghezze = this.larghezze(righe);
    const conBordi = celle.some((c) => { const s = this.doc.defaultView.getComputedStyle(c); return ["Top", "Left", "Bottom", "Right"].some((l) => parseFloat(s[`border${l}Width`]) > 0); })
      || righe.some((r) => parseFloat(this.doc.defaultView.getComputedStyle(r).borderBottomWidth) > 0 && nodo.ownerDocument.defaultView.getComputedStyle(nodo).borderCollapse === "collapse");
    const tabella = this.crea("table", { class: conBordi ? null : "senza-bordi" }), corpo = this.crea("tbody");
    tabella.append(corpo);
    for (const riga of righe) {
      const tr = this.crea("tr");
      for (const cella of riga.cells) {
        const nuova = this.crea(cella.tagName.toLowerCase(), { colspan: cella.colSpan > 1 ? cella.colSpan : null, rowspan: cella.rowSpan > 1 ? cella.rowSpan : null, colwidth: larghezze.get(cella) });
        await this.blocco(cella, nuova, { dentro: true, sottolinea: dove.sottolinea, spazio: this.interno(cella) });
        this.chiudi(nuova);
        if (!nuova.children.length) nuova.append(this.crea("p"));
        tr.append(nuova);
      }
      corpo.append(tr);
    }
    esce.append(tabella);
  }

  interno(cella) {
    const s = this.doc.defaultView.getComputedStyle(cella);
    return cella.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
  }

  // Larghezza di ogni colonna come la disegna il browser, per ogni cella che la occupa.
  larghezze(righe) {
    const colonne = [], posti = new Map(), occupate = new Set();
    righe.forEach((riga, r) => {
      let c = 0;
      for (const cella of riga.cells) {
        while (occupate.has(`${r},${c}`)) c++;
        for (let i = 0; i < Math.min(cella.rowSpan || righe.length, righe.length - r); i++) for (let j = 0; j < cella.colSpan; j++) occupate.add(`${r + i},${c + j}`);
        posti.set(cella, c);
        if (cella.colSpan === 1) colonne[c] ??= Math.round(cella.getBoundingClientRect().width);
        c += cella.colSpan;
      }
    });
    return new Map([...posti].map(([cella, c]) => {
      const sue = Array.from({ length: cella.colSpan }, (_, j) => colonne[c + j]);
      return [cella, sue.every((l) => l > 0) ? sue.join(",") : null];
    }));
  }

  async immagine(nodo, esce, dove) {
    const id = nodo.src.startsWith("data:image/") ? await this.salva(nodo) : null;
    if (!id) { this.immaginiPerse++; return; }
    const parte = Math.round(100 * nodo.getBoundingClientRect().width / (dove.spazio || this.larghezza));
    this.chiudi(esce);
    if (dove.voce) return void this.immaginiPerse++;
    const figura = this.crea("div", { "data-immagine": id, "data-larghezza": Math.min(100, Math.max(5, parte || 30)) });
    if (dove.allinea) figura.style.textAlign = dove.allinea;
    esce.append(figura);
  }

  // Il server accetta PNG e JPEG: gli altri formati si ridisegnano come PNG.
  async salva(nodo) {
    try {
      const [, tipo] = /^data:([^;,]+)/.exec(nodo.src), immagine = new Image();
      immagine.src = nodo.src;
      await immagine.decode();
      if (tipo === "image/png" || tipo === "image/jpeg") {
        const base64 = /^data:[^,]*;base64,/.test(nodo.src), corpo = nodo.src.slice(nodo.src.indexOf(",") + 1);
        const binario = base64 ? atob(decodeURIComponent(corpo)) : unescape(corpo);
        return await this.carica(new Blob([Uint8Array.from(binario, (c) => c.charCodeAt(0))], { type: tipo }));
      }
      const tela = document.createElement("canvas");
      tela.width = immagine.naturalWidth || 600; tela.height = immagine.naturalHeight || 300;
      tela.getContext("2d").drawImage(immagine, 0, 0, tela.width, tela.height);
      return await this.carica(await new Promise((fatto) => { tela.toBlob(fatto, "image/png"); }));
    } catch {
      return null;
    }
  }
}
