/** UTC clock time with seconds, for the engineering log. */
export function utcTime(iso: string): string {
  return new Date(iso).toISOString().slice(11, 19) + 'Z'
}

/** Clock time in the visitor's own zone, like a chat client shows it. */
export function localTime(iso: string): string {
  return new Date(iso).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
}

export function shortToken(token: string): string {
  return token.length > 12 ? `${token.slice(0, 8)}…${token.slice(-4)}` : token
}

/** `2026-12-21`, `2026-12-27` → `Dec 21 → Dec 27, 2026`. */
export function weekRange(start: string, end: string): string {
  const day = (iso: string, year?: 'numeric') =>
    new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year, timeZone: 'UTC' })
  return `${day(start)} → ${day(end, 'numeric')}`
}

export function plural(n: number, noun: string): string {
  return `${n} ${noun}${n === 1 ? '' : 's'}`
}
