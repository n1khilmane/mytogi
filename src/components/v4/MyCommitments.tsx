/**
 * v4 "My commitments" list: composer → control row → rows. Yours = not pending (pending
 * tasks are Waiting on others), roots only; children render as inline subtasks.
 * Drag a row (Priority / Due date sort): Priority drop re-places it at the target's rank,
 * Due-date drop moves its due date to the target's.
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ArrowUp } from 'lucide-react';
import { toast } from 'sonner';
import type { Task } from '@/types/task';
import { trackUiEvent } from '@/lib/uiEvents';
import { useCommitmentIndex, useCreateTask, useNestTask, useSetAgendaPosition, useUpdateTask } from '@/hooks/useApi';
import { useAuth } from '@/contexts/AuthContext';
import { CommitmentRow } from './CommitmentRow';
import { Composer, type ComposerValue } from './Composer';
import { useComposerCreate } from './useComposerCreate';
import { ControlRow, CounterChip } from './ControlRow';
import { SortTray } from './SortTray';
import { useToSort } from './useToSort';
import {
  DEFAULT_COLUMNS, isYours, dueCounts, isDone, isFocus, initiativeName, matchesQuery, rankMap, sortCommitments, toSort, daysUntil,
  placementFor, zoneOf, type RowColumns, type SortMode, type Zone,
} from './rules';
import { DOMAIN_NAMES, domainOf, T } from './tokens';

const PREFS_KEY = 'togi.v4.commitments';
interface Prefs { sort: SortMode; focus: 'focus' | 'all'; columns: RowColumns; areasOff: Record<string, boolean> }
function loadPrefs(): Prefs {
  const d: Prefs = { sort: 'priority', focus: 'all', columns: DEFAULT_COLUMNS, areasOff: {} };
  try {
    const p = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}');
    return { ...d, ...p, columns: { ...DEFAULT_COLUMNS, ...(p.columns || {}) } };
  } catch { return d; }
}
function savePrefs(p: Prefs) { try { localStorage.setItem(PREFS_KEY, JSON.stringify(p)); } catch { /* private mode */ } }

export interface MyCommitmentsProps {
  tasks: Task[];
  selectedId?: string | null;
  /** `blank`: the composer created an untitled row (Index discards it if it is left untitled). */
  onSelect: (t: Task, opts?: { blank?: boolean }) => void;
  onToggleDone: (id: string) => void;
  /** Called when To-sort opens: the tray takes the detail panel's slot. */
  onClosePanel?: () => void;
}

export function MyCommitments({ tasks, selectedId, onSelect, onToggleDone, onClosePanel }: MyCommitmentsProps) {
  const createTask = useCreateTask();
  const composerCreate = useComposerCreate('mine');
  const { user } = useAuth();
  const idx = useCommitmentIndex().data;  // initiative / owed-to for the tray cards
  const updateTask = useUpdateTask();
  const setPosition = useSetAgendaPosition();
  const nestTask = useNestTask();
  const [prefs, setPrefsState] = useState<Prefs>(loadPrefs);
  const setPrefs = (p: Partial<Prefs>) => setPrefsState((s) => { const n = { ...s, ...p }; savePrefs(n); return n; });
  const [query, setQuery] = useState('');
  const [chip, setChip] = useState<null | 'due'>(null);
  const dragId = useRef<string | null>(null);
  // Row under a native drag + where it would land (insert line above/below, or nest as subtask).
  const [dragOver, setDragOver] = useState<{ id: string; zone: Zone } | null>(null);

  // FB-570: a due-date change re-sorts the list; hold the scroller where it was instead of
  // following the moved card (the picker's focus return / DOM move otherwise drags the viewport).
  const listRef = useRef<HTMLDivElement>(null);
  const keepScroll = useRef<{ el: HTMLElement; top: number; until: number } | null>(null);
  const [showTop, setShowTop] = useState(false);
  const scroller = () => listRef.current?.closest<HTMLElement>('.overflow-y-auto') ?? null;
  const holdScroll = () => {
    const el = scroller();
    if (el) keepScroll.current = { el, top: el.scrollTop, until: Date.now() + 1000 };
  };
  useEffect(() => {
    const el = scroller();
    if (!el) return;
    const onScroll = () => setShowTop(el.scrollTop > 600);
    el.addEventListener('scroll', onScroll, { passive: true });
    return () => el.removeEventListener('scroll', onScroll);
  }, []);

  const roots = useMemo(() => tasks.filter(isYours), [tasks]);
  const childrenOf = useMemo(() => {
    const m = new Map<string, Task[]>();
    for (const t of tasks) if (t.parentId) m.set(t.parentId, [...(m.get(t.parentId) ?? []), t]);
    for (const v of m.values()) v.sort((a, b) => (a.childPosition ?? 0) - (b.childPosition ?? 0));
    return m;
  }, [tasks]);
  const ranks = useMemo(() => rankMap(roots), [roots]);
  const unsorted = useMemo(() => toSort(roots), [roots]);
  const counts = useMemo(() => dueCounts(roots), [roots]);
  const sorter = useToSort(unsorted, { page: 'mine', onOpen: onClosePanel });
  const { sorting, queue } = sorter;

  const place = (row: Task) => (item: Task, zone: Zone) => {
    const p = placementFor(zone, ranks.get(row.id) ?? 1, row.id);
    trackUiEvent(p.kind === 'nest' ? 'v4.sort.place_subtask' : 'v4.sort.place');
    if (p.kind === 'nest') {
      nestTask.mutate({ taskId: item.id, parentId: p.parentId, childPosition: childrenOf.get(p.parentId)?.length ?? 0 });
      toast(`Added as subtask of “${row.title}”`);
    } else {
      setPosition.mutate({ id: item.id, position: p.position });
      toast(`Placed at #${p.position}`);
    }
  };

  const visible = useMemo(() => {
    if (sorting) return sortCommitments(roots.filter((t) => t.agendaOrder != null && !isDone(t)), 'priority');
    let list = roots.filter((t) => matchesQuery(t, query));
    if (!prefs.columns.completed) list = list.filter((t) => !isDone(t));
    if (prefs.focus === 'focus') list = list.filter((t) => isFocus(t, ranks.get(t.id) ?? null));
    if (chip === 'due') list = list.filter((t) => { const n = daysUntil(t.dueDate); return n != null && n <= 0; });
    if (prefs.sort === 'areas') list = list.filter((t) => !t.area || !prefs.areasOff[t.area]);
    return sortCommitments(list, prefs.sort);
  }, [roots, query, prefs, ranks, chip, sorting]);

  useLayoutEffect(() => {
    const k = keepScroll.current;
    if (!k || Date.now() > k.until) { keepScroll.current = null; return; }
    const restore = () => { if (Date.now() <= k.until && k.el.scrollTop !== k.top) k.el.scrollTop = k.top; };
    restore();
    const ids = [requestAnimationFrame(restore), window.setTimeout(restore, 120), window.setTimeout(restore, 400)];
    return () => { cancelAnimationFrame(ids[0]); clearTimeout(ids[1]); clearTimeout(ids[2]); };
  }, [visible]);

  const create = (v: ComposerValue, openDetail: boolean) => {
    trackUiEvent('v4.composer.create', { page: 'mine', where: !!v.area, initiative: !!v.initiative, person: !!v.person, due: !!v.dueDate, moreOptions: openDetail });
    void composerCreate(v).then((t) => { if (t && openDetail) onSelect(t, { blank: !v.title.trim() && !v.person && !v.initiative }); });
  };

  const addSubtask = (parent: Task, title: string) =>
    createTask.mutate({ title, priority: parent.priority, status: 'not-categorized', parentId: parent.id, childPosition: childrenOf.get(parent.id)?.length ?? 0 });

  /** Landing zone under the pointer; no nesting for a row that has subtasks of its own.
   *  Due sort keeps the old behavior: any drop just takes the target's due date. */
  const dragZone = (e: React.DragEvent<HTMLElement>): Zone => {
    const r = e.currentTarget.getBoundingClientRect();
    const canNest = prefs.sort !== 'due' && !(childrenOf.get(dragId.current ?? '')?.length);
    return zoneOf((e.clientY - r.top) / Math.max(1, r.height), canNest);
  };

  const drop = (target: Task, zone: Zone) => {
    const id = dragId.current;
    dragId.current = null;
    setDragOver(null);
    if (!id || id === target.id) return;
    trackUiEvent('v4.row.drop', { sort: prefs.sort, zone });
    if (zone === 'nest') {
      nestTask.mutate({ taskId: id, parentId: target.id, childPosition: childrenOf.get(target.id)?.length ?? 0 });
      toast(`Added as subtask of “${target.title}”`);
      return;
    }
    if (prefs.sort === 'priority') {
      const rank = ranks.get(target.id);
      if (rank == null) return;
      const from = ranks.get(id);
      const position = placementFor(zone, rank, target.id);
      const pos = position.kind === 'position' ? position.position : rank;
      // Positions are final ranks: moving down past the old slot shifts everything up by one.
      setPosition.mutate({ id, position: from != null && from < pos ? pos - 1 : pos });
    } else if (prefs.sort === 'due') {
      const moved = roots.find((t) => t.id === id);
      if (moved && target.dueDate) {
        updateTask.mutate({ id, updates: { dueDate: target.dueDate } });
        toast(`Due moved to ${target.dueDate.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })}`);
      }
    }
  };

  const row = (t: Task) => {
    const canDrag = !sorting && prefs.sort !== 'areas' && !isDone(t);
    // No insert line in Due sort: position there comes from the date, not the drop point.
    const dz = dragOver?.id === t.id && dragId.current !== t.id && prefs.sort !== 'due' ? dragOver.zone : null;
    const h = sorter.zoneOn(t.id) ?? dz;
    return (
      <div
        key={t.id}
        style={{ position: 'relative' }}
        onDragOver={(e) => {
          if (!dragId.current || isDone(t)) return;
          e.preventDefault();
          const zone = dragZone(e);
          if (dragOver?.id !== t.id || dragOver.zone !== zone) setDragOver({ id: t.id, zone });
        }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragOver((d) => (d?.id === t.id ? null : d)); }}
        onDrop={(e) => { e.preventDefault(); drop(t, dragZone(e)); }}
        {...sorter.targetProps(t.id, place(t))}
      >
        {h === 'before' && <span data-testid="insert-line" style={{ position: 'absolute', left: 0, right: 0, top: -5, height: 2, background: T.brand, borderRadius: 1, zIndex: 1 }} />}
        {h === 'after' && <span data-testid="insert-line" style={{ position: 'absolute', left: 0, right: 0, bottom: -5, height: 2, background: T.brand, borderRadius: 1, zIndex: 1 }} />}
        {h === 'nest' && (
          // White pill at the right edge (prototype) so the row text stays readable; the row itself turns lavender.
          <span style={{ position: 'absolute', right: 12, top: '50%', transform: 'translateY(-50%)', fontSize: 11, fontWeight: 500, color: T.brand, background: '#fff', border: `1px solid ${T.selectedBorder}`, borderRadius: 4, padding: '2px 7px', zIndex: 2, whiteSpace: 'nowrap', pointerEvents: 'none' }}>
            Add as subtask of “{t.title}”
          </span>
        )}
        <CommitmentRow
          task={t}
          subtasks={childrenOf.get(t.id) ?? []}
          selected={t.id === selectedId}
          columns={prefs.columns}
          draggable={canDrag}
          nestHover={h === 'nest'}
          onDragStart={(e) => { e.dataTransfer.setData('text/plain', t.id); e.dataTransfer.effectAllowed = 'move'; dragId.current = t.id; }}
          onDragEnd={() => { dragId.current = null; setDragOver(null); }}
          onSelect={() => onSelect(t)}
          onToggleDone={(x) => onToggleDone(x.id)}
          onAddSubtask={(title) => addSubtask(t, title)}
          onUpdate={(updates) => {
            if (updates.dueDate !== undefined && prefs.sort === 'due') {
              holdScroll();
              toast(`Moved to ${updates.dueDate ? updates.dueDate.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }) : 'no date'}`, {
                action: { label: 'Show', onClick: () => document.querySelector(`[data-task-id="${t.id}"]`)?.scrollIntoView({ block: 'center', behavior: 'smooth' }) },
              });
            }
            updateTask.mutate({ id: t.id, updates });
          }}
        />
      </div>
    );
  };

  // Pills come from the same rows the areas filter applies to (done rows included only when the
  // Completed column is on), so a hidden area always has a pill to unhide it.
  const areaChips = DOMAIN_NAMES.filter((d) => roots.some((t) => t.area === d && (prefs.columns.completed || !isDone(t)))).map((name) => ({ name, off: !!prefs.areasOff[name] }));
  const groups = prefs.sort === 'areas'
    ? [...DOMAIN_NAMES, null].map((d) => ({ d, items: visible.filter((t) => (d ? t.area === d : !t.area || !DOMAIN_NAMES.includes(t.area))) })).filter((g) => g.items.length)
    : null;

  return (
    <div style={{ display: 'flex', gap: 24, minWidth: 0, alignItems: 'flex-start' }}>
    <div ref={listRef} style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0, flex: 1, overflowAnchor: 'none' }}>
      <Composer placeholder="Add a commitment…" personLabel="Owed to" meName={user?.name || 'You'} onCreate={create} />
      <ControlRow
        sort={prefs.sort}
        onSort={(sort) => { trackUiEvent('v4.sort_tab', { page: 'mine', to: sort }); setPrefs({ sort }); setChip(null); }}
        sortLabels={{
          priority: <>Priority{unsorted.length > 0 && <CounterChip n={unsorted.length} label="to sort" active={sorting} onClick={() => { setPrefs({ sort: 'priority' }); sorter.toggle(); }} />}</>,
          due: <>Due date{counts.due + counts.late > 0 && <CounterChip n={counts.due} label="due" late={counts.late} alert={counts.late > 0} active={chip === 'due'} onClick={() => { trackUiEvent('v4.chip.due', { page: 'mine' }); setPrefs({ sort: 'due' }); setChip(chip === 'due' ? null : 'due'); }} />}</>,
          areas: 'Areas',
        }}
        query={query}
        onQuery={setQuery}
        showing={visible.length}
        columns={prefs.columns}
        onColumns={(columns) => { trackUiEvent('v4.columns', { page: 'mine' }); setPrefs({ columns }); }}
        focus={prefs.focus}
        onFocus={(focus) => { trackUiEvent('v4.focus_toggle', { to: focus }); setPrefs({ focus }); }}
        areas={areaChips}
        onAreaToggle={(name) => {
          trackUiEvent('v4.area_toggle', { page: 'mine' });
          // Drop stale keys (areas without a pill any more) so nothing stays hidden without a way back.
          const areasOff = Object.fromEntries(areaChips.filter((c) => c.off).map((c) => [c.name, true]));
          if (areasOff[name]) delete areasOff[name]; else areasOff[name] = true;
          setPrefs({ areasOff });
        }}
      />
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, paddingBottom: 24 }}>
        {sorting && visible.length === 0 && queue.length > 0 && (
          <button type="button" onClick={() => { setPosition.mutate({ id: queue[0].id, position: 1 }); }} style={{ height: 44, border: `1.5px dashed ${T.brand}`, borderRadius: 8, background: T.rowSelected, color: T.brand, fontSize: 13, cursor: 'pointer' }}>
            Place at #1
          </button>
        )}
        {!sorting && visible.length === 0 && <div style={{ fontSize: 13, color: T.muted, padding: '24px 0', textAlign: 'center' }}>Nothing here.</div>}
        {groups
          ? groups.map((g) => (
            <div key={g.d ?? 'none'} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 600, color: T.navy, paddingTop: 4 }}>
                <span style={{ width: 8, height: 8, borderRadius: 4, background: g.d ? domainOf(g.d)!.color : T.muted }} />
                {g.d ?? 'No area'} <span style={{ color: T.muted, fontWeight: 400 }}>({g.items.length})</span>
              </div>
              {g.items.map(row)}
            </div>
          ))
          : visible.map(row)}
      </div>
      {showTop && (
        <button type="button" title="Back to top" aria-label="Back to top" onClick={() => scroller()?.scrollTo({ top: 0, behavior: 'smooth' })}
          style={{ position: 'fixed', right: 24, bottom: 24, width: 36, height: 36, borderRadius: 18, border: `1px solid ${T.border}`, background: '#fff', color: T.brand, boxShadow: '0 2px 8px rgba(0,0,0,0.12)', cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 20 }}>
          <ArrowUp size={16} />
        </button>
      )}
    </div>
    {sorting && (
      <SortTray
        queue={queue}
        total={sorter.total}
        meta={(t) => { const o = idx?.get(t.id)?.owedTo; return { initiative: initiativeName(idx?.get(t.id)), person: !o || o.isMe ? 'Me' : (o.name || o.email || 'Them'), personLabel: 'Owed to' }; }}
        onPull={sorter.pull}
        onSkip={sorter.skip}
        onMoveAllTop={sorter.moveAllTop}
        onExit={sorter.exit}
      />
    )}
    </div>
  );
}
