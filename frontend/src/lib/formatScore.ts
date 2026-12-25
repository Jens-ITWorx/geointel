/** Scores en drempels met een komma, zoals overal in de werkbank. */
export function formatScore(value: number, digits = 3): string {
  return value.toLocaleString('nl-BE', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}
