import { createContext, useContext, useEffect, useState } from 'react';

export type MetaPrefKey =
  | 'areaIndicator'
  | 'dealValue'
  | 'link'
  | 'source'
  | 'priority'
  | 'notifications'
  | 'dueDate';

type MetaPrefs = Record<MetaPrefKey, boolean>;

const EVENT = 'togi:metaPrefsChanged';
const keyFor = (scope: string) => `togi.metaPrefs.${scope}`;

/** Scope (e.g. viewMode) for per-view metadata visibility preferences. */
export const MetaPrefsScopeContext = createContext<string>('default');

const DEFAULTS: MetaPrefs = {
  areaIndicator: true,
  dealValue: true,
  link: true,
  source: true,
  priority: true,
  notifications: true,
  dueDate: true,
};

function read(scope: string): MetaPrefs {
  if (typeof window === 'undefined') return DEFAULTS;
  try {
    // Try scoped key, then fall back to legacy unscoped key as a one-time
    // migration so users don't lose their settings.
    const raw =
      localStorage.getItem(keyFor(scope)) ?? localStorage.getItem('togi.metaPrefs');
    if (!raw) return DEFAULTS;
    const parsed = JSON.parse(raw);
    return { ...DEFAULTS, ...parsed };
  } catch {
    return DEFAULTS;
  }
}

export function useMetaPrefs(
  scopeOverride?: string,
): [MetaPrefs, (key: MetaPrefKey, next: boolean) => void] {
  const ctxScope = useContext(MetaPrefsScopeContext);
  const scope = scopeOverride ?? ctxScope;
  const [prefs, setPrefs] = useState<MetaPrefs>(() => read(scope));

  useEffect(() => {
    setPrefs(read(scope));
  }, [scope]);

  useEffect(() => {
    const handler = (e: Event) => {
      const detail = (e as CustomEvent).detail as { scope?: string } | undefined;
      if (!detail || detail.scope === scope) setPrefs(read(scope));
    };
    window.addEventListener(EVENT, handler as EventListener);
    return () => window.removeEventListener(EVENT, handler as EventListener);
  }, [scope]);

  const setKey = (key: MetaPrefKey, next: boolean) => {
    const cur = read(scope);
    const updated = { ...cur, [key]: next };
    localStorage.setItem(keyFor(scope), JSON.stringify(updated));
    window.dispatchEvent(new CustomEvent(EVENT, { detail: { scope } }));
  };

  return [prefs, setKey];
}
