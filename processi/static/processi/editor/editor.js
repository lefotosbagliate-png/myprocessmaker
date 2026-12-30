// Pagina di progettazione: linguette, salvataggio della bozza, pubblicazione.
import { scarica } from "./comuni.js";
import { Disegno } from "./disegno.js";
import { Documenti } from "./documenti.js";
import { EditorEmail } from "./email.js";
import { Moduli } from "./moduli.js";
import { t } from "../lingua.js";

const $ = (id) => document.getElementById(id);
const radice = $("editor"), { salva, controlla, pubblica, anteprima, anteprimaPdf, anteprimaEmail, immagini, token } = radice.dataset;
const iniziale = JSON.parse($("dati-iniziali").textContent), ruoli = JSON.parse($("ruoli").textContent);
let { revisione } = iniziale, modifiche = 0, salvate = 0, attesa, coda = Promise.resolve(), bloccata = false;

async function invia(indirizzo, dati) {
  try {
    const risposta = await fetch(indirizzo, {
      method: "POST", headers: { "X-CSRFToken": token, ...(dati instanceof FormData ? {} : { "Content-Type": "application/json" }) },
      body: dati instanceof FormData ? dati : JSON.stringify(dati) });
    const tipo = risposta.headers.get("Content-Type") ?? "";
    if (tipo.includes("pdf") || tipo.includes("wordprocessingml")) return { file: await risposta.blob() };
    if (!tipo.includes("json")) return { errore: risposta.redirected || risposta.status === 403 ? t("La sessione è scaduta: accedi di nuovo in un'altra scheda.") : t("Il programma non risponde correttamente."), guasto: true };
    return { ...(await risposta.json()), conflitto: risposta.status === 409 };
  } catch {
    return { errore: t("Il programma non risponde: controlla che sia avviato."), guasto: true };
  }
}

function avvisa(testo, errore = false) {
  const avviso = $("avviso");
  avviso.hidden = !testo;
  avviso.textContent = testo ?? "";
  avviso.classList.toggle("error", errore);
}

const stato = (testo) => { $("salvataggio").textContent = testo; };

function cambiato() {
  modifiche++;
  stato(t("Modifiche da salvare..."));
  clearTimeout(attesa);
  if (!bloccata) attesa = setTimeout(() => manda(salva), 800);
}

// I salvataggi vanno uno alla volta, perché ognuno parte dalla revisione del precedente.
function manda(indirizzo) {
  clearTimeout(attesa);
  coda = coda.then(async () => {
    const numero = modifiche;
    const risposta = await invia(indirizzo, { revisione, nome: $("nome-processo").value, descrizione: $("descrizione-processo").value,
      bpmn: await disegno.xml(), moduli: moduli.moduli });
    if (risposta.revisione) { revisione = risposta.revisione; salvate = numero; }
    if (risposta.vai) salvate = modifiche;
    if (risposta.conflitto) bloccata = true;
    if (risposta.guasto || risposta.conflitto) { avvisa(risposta.errore, true); stato(t("Non salvata")); }
    else if (salvate === modifiche) stato(t("Bozza salvata, da pubblicare"));
    return risposta;
  });
  return coda;
}

function mostraErrore({ errore, elemento }) {
  avvisa(errore, true);
  if (!elemento) return;
  const [, dove, nome] = /^(documento|email):(.*)$/.exec(elemento) ?? [];
  if (dove === "documento") { documenti.scelto = nome; return vaiA("documenti"); }
  if (dove === "email") { email.scelto = nome; return vaiA("email"); }
  const attivita = disegno.attivita().some((a) => a.id === elemento);
  if (attivita && !$("moduli").hidden) moduli.apri(elemento);
  else { vaiA("disegno"); disegno.seleziona(elemento); }
}

const linguette = ["disegno", "moduli", "documenti", "email", "valori", "altro"];
function vaiA(nome) {
  document.activeElement?.blur();
  for (const l of linguette) {
    $(l).hidden = l !== nome;
    $(`tab-${l}`).ariaSelected = String(l === nome);
    $(`tab-${l}`).tabIndex = l === nome ? 0 : -1;
  }
  $("apri-aiuto").hash = { moduli: "moduli", documenti: "documenti", email: "email" }[nome] ?? "progettazione";
  if (nome === "disegno") { disegno.scriviChi(); disegno.mostra(); }
  if (nome === "moduli") moduli.mostra();
  if (nome === "documenti") documenti.mostra();
  if (nome === "email") email.mostra();
  if (nome === "valori") moduli.mostraValori();
}

const disegno = new Disegno({ tela: $("tela"), pannello: $("proprieta-disegno"), codice: iniziale.codice, ruoli,
  campi: () => moduli.campi(), chi: (id, breve) => moduli.assegnata(id, breve), cambiato, apriModulo: (id) => { moduli.apri(id); vaiA("moduli"); } });
const moduli = new Moduli({ elenco: $("elenco-attivita"), foglio: $("foglio"), pannello: $("proprieta-modulo"), valori: $("valori"),
  moduli: iniziale.moduli, disegno, elenchi: JSON.parse($("elenchi").textContent), unita: JSON.parse($("unita").textContent), gruppi: JSON.parse($("gruppi").textContent), utenti: JSON.parse($("utenti").textContent), amministraElenchi: radice.dataset.amministraElenchi,
  anteprima: async (scheda, altre) => invia(anteprima, { scheda, altre }), cambiato });
const documenti = new Documenti({ elenco: $("elenco-documenti"), foglio: $("foglio-documento"), pannello: $("proprieta-documento"),
  moduli, disegno, invia, immagini, anteprimaPdf, avvisa, cambiato });
const email = new EditorEmail({ elenco: $("elenco-email"), foglio: $("foglio-email"), pannello: $("proprieta-email"), ruoli,
  mittenti: JSON.parse($("mittenti").textContent), moduli, disegno, invia, immagini, anteprimaEmail, avvisa, cambiato });

for (const [i, l] of linguette.entries()) {
  $(`tab-${l}`).addEventListener("click", () => vaiA(l));
  $(`tab-${l}`).addEventListener("keydown", (e) => {
    const passo = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!passo) return;
    const altra = linguette[(i + passo + linguette.length) % linguette.length];
    vaiA(altra); $(`tab-${altra}`).focus();
  });
}
$("nome-processo").addEventListener("input", cambiato);
$("descrizione-processo").addEventListener("input", cambiato);
$("controlla").addEventListener("click", async () => {
  const risposta = await manda(controlla);
  if (risposta.guasto || risposta.conflitto) return;
  if (risposta.errore) mostraErrore(risposta);
  else avvisa(t("Il processo è completo: puoi pubblicarlo."));
});
$("pubblica").addEventListener("click", async () => {
  $("pubblica").disabled = true;
  const risposta = await manda(pubblica);
  $("pubblica").disabled = false;
  if (risposta.vai) location.href = risposta.vai;
  else if (risposta.errore && !risposta.guasto && !risposta.conflitto) mostraErrore(risposta);
});
$("scarica-bpmn").addEventListener("click", async () => scarica(`${iniziale.codice}.bpmn`, await disegno.xml(), "application/xml"));
$("scarica-moduli").addEventListener("click", () => scarica(`${iniziale.codice}.json`, JSON.stringify(moduli.moduli, null, 2), "application/json"));
$("carica-bpmn").addEventListener("change", async (e) => {
  const [file] = e.target.files;
  e.target.value = "";
  if (!file) return;
  const prima = await disegno.xml();
  vaiA("disegno");
  try {
    await disegno.apri(await file.text());
    cambiato();
    avvisa(t("Disegno caricato. Premi Controlla per vedere se contiene elementi non ammessi."));
  } catch {
    await disegno.apri(prima);
    avvisa(t("Il file non è un BPMN leggibile. Il disegno non è cambiato."), true);
  }
});
$("carica-moduli").addEventListener("change", async (e) => {
  const [file] = e.target.files;
  e.target.value = "";
  if (!file) return;
  let letti = null;
  try { letti = JSON.parse(await file.text()); } catch { /* lo dice il messaggio qui sotto */ }
  if (!moduli.sostituisci(letti)) return avvisa(t("Il file non contiene moduli. Quelli attuali non sono cambiati."), true);
  cambiato();
  vaiA("moduli");
  avvisa(t("Moduli caricati. Premi Controlla per vedere se corrispondono al disegno."));
});
$("esporta").addEventListener("click", async (e) => {
  if (salvate === modifiche) return; // la bozza salvata è già quella che si vede
  e.preventDefault();
  const risposta = await manda(salva);
  if (!risposta.errore) location.href = e.target.href;
});
for (const modulo of document.querySelectorAll("[data-sostituisce]")) {
  // Questi pulsanti sostituiscono la bozza: le modifiche in sospeso non vanno più salvate.
  modulo.addEventListener("submit", () => { clearTimeout(attesa); salvate = modifiche; });
}
addEventListener("beforeunload", (e) => { if (salvate !== modifiche) e.preventDefault(); });

try {
  await disegno.apri(iniziale.bpmn);
} catch {
  avvisa(t("Il disegno salvato non si apre. Carica un BPMN o riprendi una versione da «File e versioni»."), true);
  bloccata = true;
}
radice.dataset.pronto = "si";
