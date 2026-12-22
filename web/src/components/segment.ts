/** Shared look for the tab links and the project buttons. */
export const SEGMENT_TRACK = 'flex rounded-[10px] border border-border bg-track p-[3px]'

export function segment(active: boolean): string {
  return `flex h-8 flex-1 items-center justify-center rounded-[7px] px-3.5 text-sm font-medium whitespace-nowrap transition duration-150 ${
    active ? 'bg-surface text-ink shadow-raised' : 'text-ink-2 hover:text-ink'
  }`
}
