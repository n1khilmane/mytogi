/**
 * v4 control row: SORT segmented (Priority | Due date | Areas) with the embedded counter
 * chips, search (split from quick-add), "Showing N", the eye "Show in rows" popover and
 * an optional Focus | All toggle.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { AlertCircle, Eye, Search, X } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { trackUiEvent } from '@/lib/uiEvents';
import { hexAlpha } from '@/components/commitment/v14';
import { COLUMN_LABELS, type RowColumns, type SortMode } from './rules';
import { domainOf, T } from './tokens';

export function Segmented<V extends string>({ options, value, onChange, track = T.track }: { options: { value: V; label: ReactNode }[]; value: V; onChange: (v: V) => void; track?: string }) {
  return (
    <span style={{ display: 'inline-flex', padding: 2, gap: 2, borderRadius: 7, background: track }}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
          style={{
            height: 24, padding: '0 10px', borderRadius: 5, border: 'none', cursor: 'pointer', fontSize: 12, fontWeight: 500, display: 'flex', alignItems: 'center', gap: 6,
            background: o.value === value ? '#fff' : 'transparent', color: o.value === value ? T.navy : T.text2,
            boxShadow: o.value === value ? '0 1px 2px rgba(15,23,41,.08)' : 'none',
          }}
        >
          {o.label}
        </button>
      ))}
    </span>
  );
}

/**
 * Counter pill embedded in a sort tab — "2 to sort", "1 due · 4 late" (late in red). White with
 * a hairline border; lavender with ✕ while its filter is on. `aria-label` carries the full text.
 */
export function CounterChip({ n, label, late = 0, active, alert, icon, tone, onClick }: {
  n: number; label: string;
  /** Appends " · N late" in red when > 0. */
  late?: number;
  active: boolean; alert?: boolean; icon?: ReactNode;
  /** Amber pill (WOO "N to nudge"). */
  tone?: 'amber';
  onClick: () => void;
}) {
  const text = `${n} ${label}${late > 0 ? ` · ${late} late` : ''}`;
  const amber = tone === 'amber' && !active;
  return (
    <span
      role="button"
      tabIndex={0}
      aria-label={text}
      title={text}
      onClick={(e) => { e.stopPropagation(); onClick(); }}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); onClick(); } }}
      style={{
        height: 18, padding: '0 6px', borderRadius: 9, fontSize: 11, display: 'inline-flex', alignItems: 'center', gap: 3, whiteSpace: 'nowrap', cursor: 'pointer',
        background: active ? T.brandSoft : amber ? T.amberBg : '#fff', border: `1px solid ${active ? T.selectedBorder : amber ? '#fde68a' : T.border}`, color: active ? T.brand : amber ? T.amberText : '#3b4456',
      }}
    >
      {alert && <AlertCircle size={10} strokeWidth={2} color={T.red} />}
      {icon}
      <b style={{ fontWeight: 600, color: active ? T.brand : amber ? T.amberText : T.navy }}>{n}</b>{' '}{label}
      {late > 0 && <>{' · '}<b style={{ fontWeight: 600, color: T.red }}>{late}</b>{' late'}</>}
      {active && <X size={10} strokeWidth={2} />}
    </span>
  );
}

/** Area pills under the sort row (Areas sort only): click hides / shows that area's rows. */
export function AreaFilterRow({ areas, onToggle }: { areas: { name: string; off: boolean }[]; onToggle: (name: string) => void }) {
  if (!areas.length) return null;
  return (
    <div data-testid="area-filter" style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 6, minHeight: 30 }}>
      <span style={{ fontSize: 11, fontWeight: 500, letterSpacing: '.04em', color: T.muted, marginRight: 4 }}>AREAS</span>
      {areas.map(({ name, off }) => {
        const d = domainOf(name)!;
        return (
          <button
            key={name}
            type="button"
            aria-pressed={!off}
            title={off ? `Show ${name}` : `Hide ${name}`}
            onClick={() => onToggle(name)}
            style={{ height: 22, padding: '0 8px', borderRadius: 11, border: 'none', cursor: 'pointer', fontSize: 11, display: 'inline-flex', alignItems: 'center', gap: 6, background: off ? 'transparent' : hexAlpha(d.color, 0.12), color: off ? T.muted : '#3b4456', opacity: off ? 0.7 : 1 }}
          >
            <span style={{ width: 7, height: 7, borderRadius: 4, background: d.color, flex: 'none' }} />
            {d.short}
          </button>
        );
      })}
    </div>
  );
}

export function ControlRow({
  sort, onSort, sortLabels, query, onQuery, showing, columns, onColumns, hiddenColumns = [], columnLabels = {}, focus, onFocus, areas, onAreaToggle,
}: {
  sort: SortMode;
  onSort: (s: SortMode) => void;
  sortLabels: Record<SortMode, ReactNode>;
  query: string;
  onQuery: (q: string) => void;
  showing: number;
  columns: RowColumns;
  onColumns: (c: RowColumns) => void;
  hiddenColumns?: (keyof RowColumns)[];
  /** Per-page wording, e.g. WOO: `{ due: 'Expected date' }`. */
  columnLabels?: Partial<Record<keyof RowColumns, string>>;
  focus?: 'focus' | 'all';
  onFocus?: (f: 'focus' | 'all') => void;
  /** Areas present in the list (Areas sort): pills that hide / show each one. */
  areas?: { name: string; off: boolean }[];
  onAreaToggle?: (name: string) => void;
}) {
  const [searchOpen, setSearchOpen] = useState(!!query);
  const searchRef = useRef<HTMLInputElement>(null);
  // "/" opens / focuses the search — the global Header (and its shortcut) is gone on the v4 pages.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = !!el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable);
      // Not while an overlay owns the keyboard (dialog / popover / menu): focus would land behind it.
      const overlay = !!(document.activeElement as HTMLElement | null)?.closest('[role="dialog"],[role="menu"],[role="listbox"]');
      if (e.key !== '/' || typing || overlay || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
      e.preventDefault();
      setSearchOpen(true);
      searchRef.current?.focus();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  return (
    <>
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, minHeight: 34, borderBottom: `1px solid ${T.border}` }}>
      <span style={{ fontSize: 11, fontWeight: 500, letterSpacing: '.04em', color: T.muted, marginRight: 4 }}>SORT</span>
      <Segmented
        value={sort}
        onChange={onSort}
        options={(['priority', 'due', 'areas'] as SortMode[]).map((v) => ({ value: v, label: sortLabels[v] }))}
      />
      <span style={{ flex: 1 }} />
      {searchOpen ? (
        <span style={{ display: 'flex', alignItems: 'center', gap: 4, height: 26, padding: '0 6px', border: `1px solid ${T.border}`, borderRadius: 6, background: '#fff' }}>
          <Search size={13} color={T.icon} strokeWidth={1.75} />
          <input
            ref={searchRef}
            autoFocus
            value={query}
            onChange={(e) => onQuery(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Escape') { onQuery(''); setSearchOpen(false); } }}
            placeholder="Search…"
            aria-label="Search"
            style={{ width: 160, border: 'none', outline: 'none', fontSize: 12, background: 'transparent' }}
          />
          <button type="button" title="Close search" onClick={() => { onQuery(''); setSearchOpen(false); }} style={{ border: 'none', background: 'transparent', color: T.muted, cursor: 'pointer', display: 'flex' }}>
            <X size={12} />
          </button>
        </span>
      ) : (
        <button type="button" title="Search" aria-label="Open search" onClick={() => { trackUiEvent('v4.search_open'); setSearchOpen(true); }} style={{ border: 'none', background: 'transparent', color: T.icon, cursor: 'pointer', display: 'flex' }}>
          <Search size={15} strokeWidth={1.75} />
        </button>
      )}
      <span style={{ fontSize: 12, color: T.text2 }}>Showing {showing}</span>
      <Popover>
        <PopoverTrigger asChild>
          <button type="button" title="Show in rows" style={{ border: 'none', background: 'transparent', color: T.icon, cursor: 'pointer', display: 'flex' }}>
            <Eye size={15} strokeWidth={1.75} />
          </button>
        </PopoverTrigger>
        <PopoverContent align="end" className="p-2 w-48">
          <div style={{ fontSize: 11, fontWeight: 600, letterSpacing: '.06em', color: T.muted, padding: '2px 4px 6px' }}>SHOW IN ROWS</div>
          {COLUMN_LABELS.filter(([k]) => !hiddenColumns.includes(k)).map(([k, label]) => (
            <label key={k} style={{ display: 'flex', alignItems: 'center', gap: 8, height: 26, padding: '0 4px', fontSize: 13, cursor: 'pointer' }}>
              <input type="checkbox" checked={columns[k]} onChange={(e) => onColumns({ ...columns, [k]: e.target.checked })} />
              {columnLabels[k] ?? label}
            </label>
          ))}
        </PopoverContent>
      </Popover>
      {focus && onFocus && (
        <Segmented value={focus} onChange={onFocus} track="#eef0f4" options={[{ value: 'focus', label: 'Focus' }, { value: 'all', label: 'All' }]} />
      )}
    </div>
    {sort === 'areas' && areas && onAreaToggle && <AreaFilterRow areas={areas} onToggle={onAreaToggle} />}
    </>
  );
}
