/**
 * v4 "Waiting on others": one card per initiative (project label from the commitment
 * index; unassigned asks get their own card). Line 1 = initiative + inline "+N other(s)",
 * line 2 = holder avatars · names · the ask. ✦ opens an inline follow-up draft
 * (Cmd/Ctrl+Enter → 3 s countdown, Esc cancels); Send creates a native Gmail draft once the
 * countdown ends (useComposeFollowup). "N to sort" tray and card drag rank the WOO lane.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Mail, Sparkles } from 'lucide-react';
import { toast } from 'sonner';
import type { BackendCommitment } from '@/lib/api';
import type { Task } from '@/types/task';
import { trackUiEvent } from '@/lib/uiEvents';
import { useCommitmentIndex, useComposeFollowup, usePendingFollowupDrafts, useSetAgendaPosition, useUpdateTask } from '@/hooks/useApi';
import { initials } from '@/components/commitment/v14';
import { AreaBadge, Checkbox, DueCell } from './CommitmentRow';
import { Composer, type ComposerValue } from './Composer';
import { useComposerCreate } from './useComposerCreate';
import { ControlRow, CounterChip } from './ControlRow';
import { SortTray } from './SortTray';
import { useToSort } from './useToSort';
import {
  DEFAULT_COLUMNS, cardAnchor, daysUntil, expectedDate, rankMap, sortWooGroups, defaultDraft, groupBar, groupWoo, holderName, holderNames, initiativeName, isDone, isWoo, wooBar, wooDueCounts,
  matchesQuery, moreLabel, whoText,
  type RowColumns, type SortMode, type WooGroup, type Zone,
} from './rules';
import { DOMAIN_NAMES, domainOf, RADIUS, SHADOW_HOVER, SHADOW_XS, T } from './tokens';

const PREFS_KEY = 'togi.v4.waiting';
// WOO lines have no link / estimate / reasoning / completed cells; the due cell is the expected date.
const WOO_HIDDEN: (keyof RowColumns)[] = ['link', 'estimate', 'completed', 'reasoning'];
const WOO_LABELS = { due: 'Expected date' } as const;
/** "N to nudge": expected date passed and Togi has a follow-up draft ready. */
const needsNudge = (t: Task) => { const n = daysUntil(expectedDate(t)); return !!t.followUpDraftReady && n != null && n < 0; };


/** Stacked 16px initials; with more than three people: the first two and a "+N" bubble (prototype). */
function Avatars({ names }: { names: string[] }) {
  const all = [...new Set(names)];
  const u = all.length > 3 ? all.slice(0, 2) : all;
  const circle = { width: 16, height: 16, borderRadius: 8, background: T.hairline, color: '#3b4456', border: '1.5px solid #fff', fontSize: 8, fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center' } as const;
  return (
    <span style={{ display: 'inline-flex', flex: 'none' }} title={all.join(', ')}>
      {u.map((n, i) => <span key={n} style={{ ...circle, marginLeft: i ? -4 : 0 }}>{initials(n)}</span>)}
      {all.length > 3 && <span style={{ ...circle, marginLeft: -4, background: T.border }}>+{all.length - 2}</span>}
    </span>
  );
}

/** Inline follow-up draft. Enter = newline · Cmd/Ctrl+Enter = send after a 3 s countdown · Esc cancels. */
function FollowupDraft({ initial, onSend, onClose }: { initial: string; onSend: (text: string) => void; onClose: () => void }) {
  const [text, setText] = useState(initial);
  const [count, setCount] = useState<number | null>(null);
  // Refs so a parent re-render (hover, data refetch) never restarts the one-second tick.
  const latest = useRef({ text, onSend });
  latest.current = { text, onSend };
  useEffect(() => {
    if (count == null) return;
    if (count === 0) { latest.current.onSend(latest.current.text); setCount(null); return; }
    const id = setTimeout(() => setCount((c) => (c == null ? c : c - 1)), 1000);
    return () => clearTimeout(id);
  }, [count]);
  return (
    <span onClick={(e) => e.stopPropagation()} style={{ flex: 1, minWidth: 0, display: 'flex', alignItems: 'center', gap: 6 }}>
      <textarea
        autoFocus
        rows={2}
        value={text}
        aria-label="Follow-up draft"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') { e.preventDefault(); if (count != null) setCount(null); else onClose(); }
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); setCount(3); }
          else if (e.key === 'Enter' && count != null) { e.preventDefault(); setCount(0); }
        }}
        style={{ flex: 1, minWidth: 0, resize: 'none', fontSize: 12, lineHeight: 1.4, padding: '4px 8px', border: `1px solid ${T.selectedBorder}`, borderRadius: 6, outline: 'none', fontFamily: 'inherit' }}
      />
      <button type="button" onClick={() => setCount(count == null ? 3 : 0)} style={{ height: 24, padding: '0 10px', fontSize: 12, borderRadius: 6, border: 'none', background: T.brand, color: '#fff', cursor: 'pointer', flex: 'none' }}>
        {count == null ? 'Send' : `Sending in ${count}…`}
      </button>
    </span>
  );
}

function AskLine({ t, c, lead, label, more, onMore, groupNames, selected, columns, draftOpen, draftText, onDraft, onSend, onSelect, onToggleDone, onUpdate }: {
  t: Task; c?: BackendCommitment; lead: boolean; label?: string; more?: string; onMore?: () => void;
  /** A ready Togi-generated draft body for this ask, if any (prefills the textarea). */
  draftText?: string | null;
  onSend: (text: string) => void;
  /** Row pickers (area · expected date) write through here. */
  onUpdate: (updates: Partial<Pick<Task, 'area' | 'dueDate'>>) => void;
  /** Collapsed lead line summarizes every holder on the card. */
  groupNames?: string[];
  selected: boolean; columns: RowColumns; draftOpen: boolean; onDraft: () => void; onSelect: () => void; onToggleDone: () => void;
}) {
  const [hover, setHover] = useState(false);
  const names = holderNames(t, c);  // several people on one ask (UI v4 multi-holder)
  const who = names[0];
  const done = isDone(t);
  const bar = wooBar(t);  // per-line bar on the expected date (estimates amber at most); the card keeps the worst-ask bar
  return (
    <div
      onClick={onSelect}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      data-task-card
      data-task-id={t.id}
      style={{ position: 'relative', display: 'flex', alignItems: 'center', gap: 12, minHeight: lead ? 42 : 30, padding: lead ? '5px 12px 5px 14px' : '0 12px 0 14px', borderTop: lead ? 'none' : `1px solid ${T.hairline}`, cursor: 'pointer', background: selected ? T.rowSelected : hover ? T.rowHover : 'transparent' }}
    >
      {bar && <span data-testid="line-bar" data-color={bar} style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: 3, background: bar }} />}
      <Checkbox done={done} label={done ? 'Received — click to undo' : 'Mark received'} onToggle={onToggleDone} />
      <div style={{ flex: draftOpen ? '0 0 35%' : 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 2, justifyContent: 'center' }}>
        {lead && (
          // "+N others" sits right after the initiative name (title shrinks, no spacer).
          <span style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
            <span style={{ flex: '0 1 auto', minWidth: 0, fontSize: 14, fontWeight: 500, color: T.navy, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{label || 'Untitled'}</span>
            {more && (
              <button type="button" onClick={(e) => { e.stopPropagation(); onMore?.(); }} title={more.startsWith('+') ? 'Show the other asks under this initiative' : 'Collapse'} style={{ flex: 'none', border: 'none', background: 'transparent', padding: 0, fontSize: 12, color: T.brand, cursor: 'pointer' }}>
                {more}
              </button>
            )}
          </span>
        )}
        <span style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0, fontSize: lead ? 12 : 13, color: T.text2 }}>
          <Avatars names={groupNames ?? names} />
          <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{whoText(groupNames ?? names)} · {t.title || 'Untitled'}</span>
        </span>
      </div>
      {draftOpen ? (
        <FollowupDraft
          initial={draftText || defaultDraft(who.split(/\s+/)[0], t.dueDate)}
          onClose={onDraft}
          onSend={(text) => { trackUiEvent('v4.woo.draft_send'); onSend(text); onDraft(); }}
        />
      ) : <span style={{ flex: 1 }} />}
      <span style={{ display: 'flex', alignItems: 'center', gap: 12, flex: 'none' }}>
        {!done && (hover || draftOpen) && (
          <button type="button" aria-label="Follow-up draft" title="Follow-up draft (click again to close)" onClick={(e) => { e.stopPropagation(); onDraft(); }} style={{ border: 'none', background: 'transparent', cursor: 'pointer', display: 'flex', color: draftOpen ? T.brand : T.icon }}>
            <Sparkles size={14} strokeWidth={1.75} />
          </button>
        )}
        {columns.area && <AreaBadge area={t.area} onChange={(area) => onUpdate({ area })} />}
        {columns.source && (
          <span data-testid="source-slot" style={{ width: 15, height: 15, display: 'flex', alignItems: 'center', flex: 'none' }}>
            {t.sourceThreadId && <span title="From an email thread" style={{ display: 'flex', color: T.icon }}><Mail size={14} strokeWidth={1.75} /></span>}
          </span>
        )}
        {columns.due && <DueCell due={expectedDate(t)} label={t.inferredDueDate ? 'Estimated — click to set' : t.dueDate ? 'Expected date' : 'No expected date'} onChange={(dueDate) => onUpdate({ dueDate })} />}
      </span>
    </div>
  );
}

export interface WaitingOnOthersProps {
  tasks: Task[];
  selectedId?: string | null;
  onSelect: (t: Task, opts?: { blank?: boolean }) => void;
  onToggleDone: (id: string) => void;
  /** Called when To-sort opens: the tray takes the detail panel's slot. */
  onClosePanel?: () => void;
}

export function WaitingOnOthers({ tasks, selectedId, onSelect, onToggleDone, onClosePanel }: WaitingOnOthersProps) {
  const index = useCommitmentIndex();
  const composerCreate = useComposerCreate('woo');
  const setPosition = useSetAgendaPosition();
  const dragKey = useRef<string | null>(null);
  const compose = useComposeFollowup();
  const anyDraftReady = tasks.some((t) => isWoo(t) && t.followUpDraftReady);
  const pendingDrafts = usePendingFollowupDrafts(anyDraftReady);
  const updateTask = useUpdateTask();
  const [sort, setSort] = useState<SortMode>(() => { try { return (localStorage.getItem(PREFS_KEY) as SortMode) || 'priority'; } catch { return 'priority'; } });
  const [columns, setColumns] = useState<RowColumns>(DEFAULT_COLUMNS);
  const [query, setQuery] = useState('');
  const [lateOnly, setLateOnly] = useState(false);
  const [nudgeOnly, setNudgeOnly] = useState(false);
  const [areasOff, setAreasOff] = useState<Record<string, boolean>>({});
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [draftId, setDraftId] = useState<string | null>(null);
  const idx = index.data;

  // Every date rule (counters, nudge, bars, late filter, sort) runs on `rules.expectedDate` =
  // `dueDate ?? inferredDueDate`; `dueDate` itself stays the explicit date (never the estimate, so
  // nothing can persist a guess and the nudge prefill only names real dates). Only an explicit
  // date can be "late" — a passed estimate is amber and counts as due.
  const woo = useMemo(() => tasks.filter(isWoo), [tasks]);
  const draftBodyFor = (t: Task): string | null => {
    if (!t.followUpDraftReady || !t.commitmentId) return null;
    const d = pendingDrafts.data?.drafts.find((x) => x.status === 'ready' && x.dependency_ids.includes(t.commitmentId!));
    return d?.body ?? null;
  };
  const send = (t: Task, text: string) => {
    if (!t.commitmentId) {
      toast.error('This ask isn’t linked to an email yet — open it in Gmail to follow up');
      return;
    }
    compose.mutate(
      { commitmentId: t.commitmentId, taskId: t.id, body: text },
      {
        onSuccess: (r) => toast.success('Draft created in Gmail', {
          action: { label: 'Open Gmail', onClick: () => window.open(r.gmail_url, '_blank', 'noopener') },
        }),
      },
    );
  };
  const counts = useMemo(() => wooDueCounts(woo), [woo]);
  const toNudge = useMemo(() => woo.filter((t) => !isDone(t) && needsNudge(t)).length, [woo]);
  // "N to sort": every unplaced open ask (the prototype queues all of them; one "Move all to
  // #1" ranks the whole lane). Cards are the targets; no nesting on Waiting on others.
  const unsorted = useMemo(() => woo.filter((t) => !isDone(t) && t.agendaOrder == null), [woo]);
  const sorter = useToSort(unsorted, { page: 'woo', allowNest: false, onOpen: onClosePanel });

  const groups = useMemo(() => {
    let list = woo.filter((t) => !isDone(t) && (matchesQuery(t, query) || holderName(t, idx?.get(t.id)).toLowerCase().includes(query.trim().toLowerCase())));
    if (lateOnly) list = list.filter((t) => { const n = daysUntil(expectedDate(t)); return n != null && n <= 0; });
    if (nudgeOnly) list = list.filter(needsNudge);
    if (sort === 'areas') list = list.filter((t) => !t.area || !areasOff[t.area]);
    if (sorter.sorting) list = list.filter((t) => t.agendaOrder != null);  // placed cards only while sorting
    return sortWooGroups(groupWoo(list, (t) => initiativeName(idx?.get(t.id))), sorter.sorting ? 'priority' : sort);
  }, [woo, query, lateOnly, nudgeOnly, areasOff, idx, sort, sorter.sorting]);
  const ranks = useMemo(() => rankMap(woo), [woo]);
  /** To-sort: a click on a card places the queued ask at the card's rank (above) or right after it. */
  const placeOn = (target: WooGroup) => (item: Task, zone: Zone) => {
    const rank = ranks.get(cardAnchor(target).id) ?? ranks.size + 1;
    const position = zone === 'after' ? rank + 1 : rank;
    trackUiEvent('v4.sort.place', { page: 'woo' });
    setPosition.mutate({ id: item.id, position });
    toast(`Placed at #${position}`);
  };

  /** Priority sort: dropping card A on card B places A's anchor ask at B's rank
   *  (unplaced B → right after the last placed card). */
  const drop = (target: WooGroup) => {
    const key = dragKey.current;
    dragKey.current = null;
    const moved = groups.find((g) => g.key === key);
    if (!moved || moved.key === target.key) return;
    trackUiEvent('v4.woo.drop');
    const position = ranks.get(cardAnchor(target).id) ?? ranks.size + 1;
    setPosition.mutate({ id: cardAnchor(moved).id, position });
  };

  const create = (v: ComposerValue, openDetail: boolean) => {
    trackUiEvent('v4.composer.create', { page: 'woo', where: !!v.area, initiative: !!v.initiative, person: !!v.person, due: !!v.dueDate, moreOptions: openDetail });
    void composerCreate(v).then((t) => { if (t && openDetail) onSelect(t, { blank: !v.title.trim() && !v.person && !v.initiative }); });
  };

  const card = (g: WooGroup) => {
    const isOpen = !!open[g.key];
    const bar = groupBar(g.asks, undefined, wooBar);
    const n = g.asks.length - 1;
    const asks = isOpen ? g.asks : g.asks.slice(0, 1);
    const names = g.asks.flatMap((a) => holderNames(a, idx?.get(a.id)));
    const selected = g.asks.some((a) => a.id === selectedId);
    const canDrag = sort === 'priority' && !sorter.sorting;
    const h = sorter.zoneOn(g.key);
    return (
      <div
        key={g.key}
        data-woo-card={g.key}
        {...sorter.targetProps(g.key, placeOn(g))}
        draggable={canDrag}
        onDragStart={canDrag ? () => { dragKey.current = g.key; } : undefined}
        onDragOver={canDrag ? (e) => e.preventDefault() : undefined}
        onDrop={canDrag ? () => drop(g) : undefined}
        style={{ cursor: canDrag ? 'grab' : undefined, position: 'relative', background: '#fff', border: `1px solid ${selected ? T.selectedBorder : T.border}`, borderRadius: RADIUS, boxShadow: SHADOW_XS, overflow: 'hidden' }} onMouseEnter={(e) => { e.currentTarget.style.boxShadow = SHADOW_HOVER; }} onMouseLeave={(e) => { e.currentTarget.style.boxShadow = SHADOW_XS; }}>
        {bar && <span data-testid="card-bar" data-color={bar} style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: 3, background: bar }} />}
        {h === 'before' && <span data-testid="insert-line" style={{ position: 'absolute', left: 0, right: 0, top: 0, height: 2, background: T.brand, zIndex: 1 }} />}
        {h === 'after' && <span data-testid="insert-line" style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: 2, background: T.brand, zIndex: 1 }} />}
        {asks.map((a, i) => (
          <AskLine
            key={a.id}
            t={a}
            c={idx?.get(a.id)}
            lead={i === 0}
            label={g.label}
            more={i === 0 && n > 0 ? moreLabel(n, isOpen) : undefined}
            onMore={() => { trackUiEvent('v4.woo.more', { open: !isOpen }); setOpen((o) => ({ ...o, [g.key]: !o[g.key] })); }}
            groupNames={i === 0 && !isOpen && n > 0 ? names : undefined}
            selected={a.id === selectedId}
            columns={columns}
            draftOpen={draftId === a.id}
            draftText={draftBodyFor(a)}
            onSend={(text) => send(a, text)}
            onDraft={() => { trackUiEvent('v4.woo.draft_toggle', { open: draftId !== a.id }); setDraftId((d) => (d === a.id ? null : a.id)); }}
            onSelect={() => onSelect(a)}
            onToggleDone={() => onToggleDone(a.id)}
            onUpdate={(updates) => updateTask.mutate({ id: a.id, updates })}
          />
        ))}
      </div>
    );
  };

  const areaChips = DOMAIN_NAMES.filter((d) => woo.some((t) => t.area === d && !isDone(t))).map((name) => ({ name, off: !!areasOff[name] }));
  const byArea = sort === 'areas'
    ? [...DOMAIN_NAMES, null].map((d) => ({ d, items: groups.filter((g) => { const a = g.asks[0].area; return d ? a === d : !a || !DOMAIN_NAMES.includes(a); }) })).filter((x) => x.items.length)
    : null;

  return (
    <div style={{ display: 'flex', gap: 24, minWidth: 0, alignItems: 'flex-start' }}>
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0, flex: 1 }}>
      <Composer placeholder="Add something you’re waiting on…" personLabel="Who" dueLabel="Expected" onCreate={create} />
      <ControlRow
        sort={sort}
        onSort={(s) => { trackUiEvent('v4.sort_tab', { page: 'woo', to: s }); setSort(s); try { localStorage.setItem(PREFS_KEY, s); } catch { /* private mode */ } }}
        sortLabels={{
          priority: (
            <>Priority
              {unsorted.length > 0 && <CounterChip n={unsorted.length} label="to sort" active={sorter.sorting} onClick={() => { setSort('priority'); sorter.toggle(); }} />}
              {toNudge > 0 && <CounterChip n={toNudge} label="to nudge" tone="amber" icon={<Sparkles size={10} strokeWidth={2} />} active={nudgeOnly} onClick={() => { trackUiEvent('v4.chip.nudge'); setSort('priority'); setNudgeOnly((v) => !v); }} />}
            </>
          ),
          due: <>Due date{counts.due + counts.late > 0 && <CounterChip n={counts.due} label="due" late={counts.late} alert={counts.late > 0} active={lateOnly} onClick={() => { trackUiEvent('v4.chip.due', { page: 'woo' }); setSort('due'); setLateOnly((v) => !v); }} />}</>,
          areas: 'Areas',
        }}
        query={query}
        onQuery={setQuery}
        showing={groups.reduce((n, g) => n + g.asks.length, 0)}
        columns={columns}
        onColumns={setColumns}
        hiddenColumns={WOO_HIDDEN}
        columnLabels={WOO_LABELS}
        areas={areaChips}
        onAreaToggle={(name) => { trackUiEvent('v4.area_toggle', { page: 'woo' }); setAreasOff((o) => ({ ...o, [name]: !o[name] })); }}
      />
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, paddingBottom: 24 }}>
        {sorter.sorting && groups.length === 0 && sorter.placing && (
          <button type="button" onClick={() => { setPosition.mutate({ id: sorter.placing!.id, position: 1 }); }} style={{ height: 44, border: `1.5px dashed ${T.brand}`, borderRadius: 8, background: T.rowSelected, color: T.brand, fontSize: 13, cursor: 'pointer' }}>
            Place at #1
          </button>
        )}
        {!sorter.sorting && groups.length === 0 && <div style={{ fontSize: 13, color: T.muted, padding: '24px 0', textAlign: 'center' }}>Nothing here.</div>}
        {byArea
          ? byArea.map((x) => (
            <div key={x.d ?? 'none'} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 600, color: T.navy, paddingTop: 4 }}>
                <span style={{ width: 8, height: 8, borderRadius: 4, background: x.d ? domainOf(x.d)!.color : T.muted }} />
                {x.d ?? 'No area'} <span style={{ color: T.muted, fontWeight: 400 }}>({x.items.length})</span>
              </div>
              {x.items.map(card)}
            </div>
          ))
          : groups.map(card)}
      </div>
    </div>
    {sorter.sorting && (
      <SortTray queue={sorter.queue} total={sorter.total} meta={(t) => { const c = idx?.get(t.id); return { initiative: initiativeName(c), person: holderName(t, c), personLabel: 'Waiting on' }; }} onPull={sorter.pull} onSkip={sorter.skip} onMoveAllTop={sorter.moveAllTop} onExit={sorter.exit} />
    )}
    </div>
  );
}
