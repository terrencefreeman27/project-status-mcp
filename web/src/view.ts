import { useSyncExternalStore } from 'react'

export type View = 'demo' | 'how-it-works'

function subscribe(onChange: () => void) {
  window.addEventListener('hashchange', onChange)
  return () => window.removeEventListener('hashchange', onChange)
}

function currentView(): View {
  return window.location.hash === '#how-it-works' ? 'how-it-works' : 'demo'
}

/** The URL hash is the only source of truth, so back and forward work. */
export function useView(): View {
  return useSyncExternalStore(subscribe, currentView)
}

export function openView(view: View) {
  if (view !== currentView()) window.location.hash = view
}
