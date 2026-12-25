/**
 * De melding die een gebruiker ziet. De technische foutcode blijft op het
 * foutobject (voor logboeken en het detailpaneel) maar komt niet in de tekst:
 * "… (DATASET_PROVENANCE_INCOMPLETE)" zegt een operator niets.
 *
 * Een browserfout zonder antwoord van de server ("Failed to fetch",
 * "NetworkError …", "Load failed") wordt een Nederlandse zin.
 */
const NETWORK_TEXT = /failed to fetch|networkerror|load failed|network request failed/i

export function formatError(error: unknown, fallback: string): string {
  if (error instanceof Error) {
    if (error instanceof TypeError && NETWORK_TEXT.test(error.message)) {
      return 'De server is niet bereikbaar. Controleer de verbinding en probeer opnieuw.'
    }
    return error.message.trim() || fallback
  }
  return fallback
}

/** De technische code van een fout, als die er is. */
export function errorCode(error: unknown): string | null {
  if (error instanceof Error) {
    const code = (error as { code?: unknown }).code
    return typeof code === 'string' && code ? code : null
  }
  return null
}
