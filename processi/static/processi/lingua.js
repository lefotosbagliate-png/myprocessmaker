// La lingua di chi guarda: i testi si scrivono in italiano e si cercano nel catalogo che la pagina ha già caricato.
const { codice = "it", testi = {}, formati, formati_predefiniti: predefiniti } = globalThis.MPM_LINGUA ?? {};
const ITALIANI = { data_breve: "d/m/Y", decimali: ",", migliaia: ".", valuta: "€", valuta_prima: false };

export const CODICE = codice;
export const FORMATI = formati ?? ITALIANI;
export const FORMATI_PREDEFINITI = predefiniti ?? ITALIANI; // per i testi calcolati, che restano nei dati

// t("Mancano {n} file", { n: 3 })
export function t(testo, valori) {
  const tradotto = testi[testo] || testo.split("¦")[0]; // dopo «¦» c'è una nota per chi traduce
  return valori ? tradotto.replace(/\{(\w+)\}/g, (tutto, nome) => (nome in valori ? valori[nome] : tutto)) : tradotto;
}
