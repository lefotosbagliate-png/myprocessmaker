// «Chi la svolge»: un gruppo o un utente preciso al posto del ruolo della corsia.
import { menu, riga } from "./comuni.js";
import { t } from "../lingua.js";
import { variabiliDiPersone } from "./variabili.js";

export const MODI = ["variabile", "gruppo", "utente"];
const elenco = (moduli, tipo) => (tipo === "gruppo" ? moduli.gruppi : moduli.utenti);
const leggibile = (voce) => voce.persona && voce.persona !== voce.nome ? `${voce.persona} (${voce.nome})` : voce.nome;

function* scelte(moduli) {
  for (const scheda of Object.values(moduli.moduli.attivita)) for (const tipo of ["gruppo", "utente"]) {
    const scelta = scheda[`assegnata_a_${tipo}`];
    if (scelta && typeof scelta === "object") yield [scelta, elenco(moduli, tipo)];
  }
}

// Gruppi e utenti si riconoscono dall'id: se sono stati rinominati si scrive il nome di adesso.
export function aggiornaNomi(moduli) {
  for (const [scelta, voci] of scelte(moduli)) scelta.nome = voci.find((v) => v.id === scelta.id)?.nome ?? scelta.nome;
}

// In un file caricato gli id possono venire da un altro programma: vale solo il nome. Chi non si trova resta da scegliere.
export function ritrova(moduli) {
  for (const [scelta, voci] of scelte(moduli)) scelta.id = voci.find((v) => v.nome === scelta.nome)?.id ?? null;
}

// A chi va un'attività, se non a chi ha il ruolo della corsia; altrimenti null. `breve` è per il disegno, dove c'è poco posto.
export function assegnata(moduli, id, breve = false) {
  const s = moduli.moduli.attivita[id] ?? {}, manca = t("da scegliere");
  if (s.al_richiedente) return breve ? t("Richiedente") : t("Chi ha avviato la richiesta");
  if (s.assegnata_a_variabile !== undefined) return t("Variabile: {nome}", { nome: variabiliDiPersone(moduli.moduli).find(([n]) => n === s.assegnata_a_variabile)?.[1] ?? manca });
  const nome = s.assegnata_a_gruppo ? moduli.gruppi.find((g) => g.id === s.assegnata_a_gruppo.id)?.nome
    : s.assegnata_a_utente ? moduli.utenti.find((u) => u.id === s.assegnata_a_utente.id)?.persona : null;
  if (nome === null) return null;
  return breve && nome ? nome : s.assegnata_a_gruppo ? t("Gruppo: {nome}", { nome: nome ?? manca }) : t("Utente: {nome}", { nome: nome ?? manca });
}

export function sceltaDestinatario(moduli, tipo) {
  const scelta = moduli.scheda[`assegnata_a_${tipo}`], voci = elenco(moduli, tipo), presente = voci.some((v) => v.id === scelta.id);
  const opzioni = voci.map((v) => [String(v.id), leggibile(v)]);
  if (!presente) opzioni.unshift(["", scelta.nome ? t("{nome} (qui non c'è o non è attivo)", { nome: scelta.nome }) : t("Scegli...")]);
  const aiuto = tipo === "gruppo"
    ? t("L'attività va solo a chi è in questo gruppo, non a chi ha il ruolo della corsia. Se nel gruppo non c'è nessuno, va all'amministratore come da assegnare.")
    : t("L'attività arriva direttamente a questa persona. Se non è più un utente attivo, o se una delle regole qui sotto la esclude, va all'amministratore come da assegnare.");
  return riga(tipo === "gruppo" ? t("Gruppo") : t("Utente"), menu(opzioni, presente ? String(scelta.id) : "", (id) => {
    const nuova = voci.find((v) => String(v.id) === id);
    if (nuova) moduli.modifica(() => { moduli.scheda[`assegnata_a_${tipo}`] = { id: nuova.id, nome: nuova.nome }; });
  }), aiuto);
}
