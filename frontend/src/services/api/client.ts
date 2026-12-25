import { rectangleRequest } from './rectangleBudget'
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";

export function apiUrl(path: string): string {
  return `${API_BASE_URL}${path}`;
}

export class ApiHttpError extends Error {
  readonly code: string;
  readonly details?: unknown;
  readonly status?: number;

  constructor(message: string, code = "REQUEST_ERROR", details?: unknown, status?: number) {
    super(message);
    this.name = "ApiHttpError";
    this.code = code;
    this.details = details;
    this.status = status;
  }
}

/**
 * Een fout die verdwijnt zodra de server terug is: geen antwoord, of een
 * gateway die meldt dat de backend (her)start. Een langlopende wachtlus mag
 * daar overheen pollen; elke andere fout is een echte uitkomst.
 */
export function isTransientServerError(error: unknown): boolean {
  if (!(error instanceof ApiHttpError)) return false;
  return error.code === "NETWORK_UNREACHABLE" || error.status === 502 || error.status === 503 || error.status === 504;
}

/**
 * Een Nederlandse zin voor een HTTP-status, voor antwoorden zonder eigen
 * melding (een proxy of gateway die HTML teruggeeft, bijvoorbeeld).
 */
export function statusMessage(status: number): string {
  if (status === 401) return "Uw sessie is verlopen. Meld u opnieuw aan.";
  if (status === 403) return "U hebt geen toegang tot deze handeling.";
  if (status === 404) return "Het gevraagde onderdeel bestaat niet (meer).";
  if (status === 408 || status === 504) return "De server antwoordde niet op tijd. Probeer het opnieuw.";
  if (status === 413) return "Het bestand is te groot om te verwerken.";
  if (status === 429) return "Er lopen te veel verzoeken tegelijk. Wacht even en probeer opnieuw.";
  if (status === 502 || status === 503) return "De server is tijdelijk niet beschikbaar. Probeer het zo opnieuw.";
  if (status >= 500) return "Er ging iets mis op de server. Probeer het opnieuw.";
  return `Het verzoek is mislukt (status ${status}).`;
}

/** Een netwerkfout (geen antwoord) wordt een Nederlandse ApiHttpError. */
function networkError(error: unknown): never {
  if (error instanceof DOMException && error.name === "AbortError") throw error;
  throw new ApiHttpError("De server is niet bereikbaar. Controleer de verbinding en probeer opnieuw.", "NETWORK_UNREACHABLE");
}

async function parseResponse<T>(response: Response): Promise<T> {
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const legacyError = typeof payload?.error === "object" && payload?.error !== null ? payload.error : null;
    const code = typeof payload?.error === "string" ? payload.error : legacyError?.code ?? "REQUEST_ERROR";
    const message = payload?.message ?? legacyError?.message ?? statusMessage(response.status);
    const details = payload?.details ?? legacyError?.details;
    if (response.status === 401 && code === "AUTHENTICATION_REQUIRED") {
      window.dispatchEvent(new CustomEvent("geointel:session-expired"));
    }
    throw new ApiHttpError(message, code, details, response.status);
  }
  return payload.data as T;
}

/**
 * Gelijktijdige identieke GET-verzoeken worden gedeeld.
 *
 * Bij het opstarten vroegen drie verschillende plekken tegelijk om
 * /api/v1/projects, en areas en datasets elk twee keer — 27 verzoeken in totaal
 * waarvan vijf overbodig. Elke aanroeper hier krijgt dezelfde belofte zolang
 * het verzoek onderweg is; zodra het klaar is verdwijnt het uit de tabel, dus
 * er wordt niets gecachet en een volgende aanroep haalt gewoon opnieuw op.
 *
 * Alleen GET. Een POST twee keer versturen is een andere handeling en mag
 * nooit stilzwijgend samengevoegd worden.
 */
const lopendeGets = new Map<string, Promise<unknown>>();

/**
 * Hoe lang een afgerond GET-verzoek nog gedeeld wordt.
 *
 * Puur gelijktijdige verzoeken samenvoegen was niet genoeg: bij het opstarten
 * vroegen twee verschillende effecten dezelfde gebieden en bronnen op met
 * ongeveer negentig milliseconde ertussen, dus was de eerste al klaar voordat
 * de tweede begon. Dit venster is kort genoeg om nooit verouderde gegevens te
 * tonen — een gebruiker die op "Vernieuwen" drukt zit er ruim boven — en lang
 * genoeg om de opstartcascade op te vangen.
 */
const DEEL_VENSTER_MS = 300;

/**
 * Vergeet alle gedeelde antwoorden.
 *
 * Uitloggen herlaadt de pagina niet, dus zonder dit zou een antwoord van de ene
 * gebruiker binnen het deelvenster nog aan de volgende geserveerd kunnen worden.
 * Dat is binnen driehonderd milliseconde met de hand nauwelijks te bereiken,
 * maar een verzoekcache die een identiteitswissel overleeft is hoe dan ook fout.
 */
export function vergeetGedeeldeVerzoeken(): void {
  lopendeGets.clear();
}

if (typeof window !== "undefined") {
  window.addEventListener("geointel:session-expired", vergeetGedeeldeVerzoeken);
}

export async function apiGet<T>(path: string): Promise<T> {
  const lopend = lopendeGets.get(path);
  if (lopend) {
    return lopend as Promise<T>;
  }

  const verzoek = fetch(apiUrl(path), { credentials: "same-origin" })
    .then((response) => parseResponse<T>(response), networkError)
    .finally(() => {
      window.setTimeout(() => {
        lopendeGets.delete(path);
      }, DEEL_VENSTER_MS);
    });

  lopendeGets.set(path, verzoek);
  return verzoek;
}

export async function apiPost<T>(path: string, body?: object): Promise<T> {
  const payload = body ? JSON.stringify(body) : undefined;
  return rectangleRequest(path, () => fetch(apiUrl(path), {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: payload,
  }).catch(networkError), parseResponse<T>);
}

export async function apiPatch<T>(path: string, body?: object): Promise<T> {
  const response = await fetch(apiUrl(path), {
    method: "PATCH",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  }).catch(networkError);
  return parseResponse<T>(response);
}

export async function apiPut<T>(path: string, body?: object): Promise<T> {
  const response = await fetch(apiUrl(path), {
    method: "PUT",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  }).catch(networkError);
  return parseResponse<T>(response);
}

export async function apiDelete<T>(path: string): Promise<T> {
  const response = await fetch(apiUrl(path), {
    method: "DELETE",
    credentials: "same-origin",
  }).catch(networkError);
  return parseResponse<T>(response);
}

export async function apiMultipart<T>(path: string, form: FormData): Promise<T> {
  const response = await fetch(apiUrl(path), {
    method: "POST",
    credentials: "same-origin",
    body: form,
  }).catch(networkError);
  return parseResponse<T>(response);
}
