export function formatError(error: unknown, fallback: string): string {
  if (error instanceof Error) {
    const code = (error as { code?: string }).code
    return code ? `${error.message} (${code})` : error.message
  }
  return fallback
}
