/**
 * Panel header (rollout 06): stage pill with the status menu on the left — due date
 * (calendar; red if past) · Awaiting (hourglass) · Completed (check + date, Reopen) —
 * the who-strip (holder → owner; indigo = you) and the close ✕. UI v4 drops the hand/shield
 * icons (initials circle → initials circle); on your own commitments the right circle is who
 * it is OWED TO (its own field, not the project owner) and collapses to one circle when that
 * is you. Waiting on others keeps holder → owner; with several holders the left side is a stack
 * (click an extra one to remove it, "+" adds another).
 */
import { useState } from 'react';
import { Calendar, CheckCircle2, Hand, Hourglass, Plus, RotateCcw, ShieldCheck, X } from 'lucide-react';
import { getUiV4Enabled } from '@/components/v4/rules';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import type { TaskStatus } from '@/types/task';
import { PeoplePopover } from './PeoplePopover';
import { ActionBtn, Avatar, Caret, MenuItem, Pill } from './primitives';
import { C, fmtDate, initials as initialsOf, isPast, type Kind, type Person, type Stage } from './v14';
import type { PersonInput } from '@/lib/api';

type Role = 'holder' | 'owner' | 'owedTo';

const STATUSES: { value: TaskStatus; label: string }[] = [
  { value: 'not-categorized', label: 'Not categorized' },
  { value: 'needs-attention', label: 'Needs attention' },
  { value: 'pending', label: 'Awaiting' },
  { value: 'scheduled', label: 'Scheduled' },
  { value: 'completed', label: 'Completed' },
];

export function PanelHeader({
  kind, stage, status, due, completedAt, holder, owner, owedTo, holders, me, editablePeople,
  onStatus, onReopen, onClose, onHolder, onOwner, onOwedTo, onHolders,
}: {
  kind: Kind; stage: Stage; status: TaskStatus; due?: Date; completedAt?: Date;
  holder: Person; owner: Person; me: Person;
  /** UI v4 multi-holder (waiting on others): every holder, primary first. */
  holders?: Person[];
  /** UI v4, yours only: who is waiting on this (you when unset). */
  owedTo?: Person;
  editablePeople: boolean;
  /** Awaiting is picked through the pending form (who — what), the others apply directly. */
  onStatus: (s: TaskStatus, pending?: { who: string; what: string }) => void;
  onReopen: () => void;
  onClose: () => void;
  onHolder: (p: PersonInput & { isMe: boolean }) => void;
  onOwner: (p: PersonInput & { isMe: boolean }) => void;
  onOwedTo?: (p: PersonInput & { isMe: boolean }) => void;
  /** Replace the whole holder list (add / remove a person). */
  onHolders?: (list: Person[]) => void;
}) {
  const [menu, setMenu] = useState(false);
  const [pendingWhat, setPendingWhat] = useState<string | null>(null);

  const closeBtn = (
    <button type="button" title="Close panel" onClick={onClose} className="hover:bg-[#f3f4f6]" style={{ width: 24, height: 24, borderRadius: 12, display: 'flex', alignItems: 'center', justifyContent: 'center', color: C.muted, background: 'transparent', border: 'none', cursor: 'pointer', flex: 'none' }}>
      <X size={14} strokeWidth={1.75} />
    </button>
  );

  if (stage === 'completed') {
    return (
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '12px 12px 8px 15px' }}>
        <CheckCircle2 size={14} color={C.green} strokeWidth={1.75} style={{ flex: 'none' }} />
        <span style={{ fontSize: 12, fontWeight: 500, color: C.greenText, whiteSpace: 'nowrap' }}>Completed</span>
        {completedAt && <span style={{ fontSize: 12, color: C.muted2, whiteSpace: 'nowrap' }}>· {fmtDate(completedAt)}</span>}
        <span style={{ marginLeft: 'auto' }} />
        <ActionBtn icon={<RotateCcw size={12} color={C.muted2} />} label="Reopen" title="Reopen — back to its previous status" onClick={onReopen} style={{ height: 24, fontSize: 12 }} />
        {closeBtn}
      </div>
    );
  }

  const past = isPast(due);
  const pill = kind === 'woo'
    ? <Pill icon={<Hourglass size={13} color={C.amberText} strokeWidth={1.75} />} label="Awaiting" color={C.amberText} border={C.amberBorder} title="Awaiting their reply — click to change status" />
    : <Pill icon={<Calendar size={13} color={past ? C.red : C.icon} strokeWidth={1.75} />} label={due ? fmtDate(due) : 'No due'} color={due ? (past ? C.red : C.text3) : C.muted2} border={past ? C.redBorder : C.border} title={due ? `Due ${fmtDate(due)}${past ? ' — overdue' : ''} — click to change status` : 'No due date — click to change status'} />;

  const v4 = getUiV4Enabled();
  // v4 on your own commitments: the right circle is who it is owed to, not the project owner.
  const owedToMode = v4 && kind === 'yours' && !!owedTo;
  const right: Person = owedToMode ? owedTo! : owner;
  const rightRole: Role = owedToMode ? 'owedTo' : 'owner';
  const person = (p: Person, role: Role) => {
    const who = p.isMe ? 'You' : p.name;
    const label = role === 'holder' ? `Holder — does it · ${who}` : role === 'owedTo' ? `Owed to — who is waiting on this · ${who}` : `Project owner — accountable · ${who}`;
    const Icon = role === 'holder' ? Hand : ShieldCheck;
    const inner = (
      <span title={label} style={{ display: 'flex', alignItems: 'center', gap: 3, cursor: editablePeople ? 'pointer' : 'default' }}>
        {!v4 && <Icon size={13} color={C.icon} strokeWidth={1.75} />}
        <Avatar initials={p.initials} me={p.isMe} />
        {editablePeople && <Caret />}
      </span>
    );
    if (!editablePeople) return inner;
    return (
      <PeoplePopover title={role === 'holder' ? 'Who does it' : role === 'owedTo' ? 'Who is this owed to' : 'Who is accountable'} me={me} extra={[holder, owner, ...(owedTo ? [owedTo] : [])]} exclude={p} onPick={role === 'holder' ? onHolder : role === 'owedTo' ? (onOwedTo ?? onOwner) : onOwner}>
        {inner}
      </PeoplePopover>
    );
  };

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '12px 12px 8px 15px' }}>
      <Popover open={menu} onOpenChange={(o) => { setMenu(o); if (!o) setPendingWhat(null); }}>
        <PopoverTrigger asChild><span>{pill}</span></PopoverTrigger>
        <PopoverContent align="start" className="p-1 w-56">
          {pendingWhat === null ? STATUSES.map((s) => (
            <MenuItem key={s.value} active={s.value === status} onClick={() => {
              if (s.value === 'pending') { setPendingWhat(''); return; }
              setMenu(false);
              onStatus(s.value);
            }}>
              {s.label}
            </MenuItem>
          )) : (
            <div style={{ padding: 6, display: 'flex', flexDirection: 'column', gap: 6 }}>
              <span style={{ fontSize: 11, color: C.muted }}>Who and what is this waiting on?</span>
              <input
                autoFocus
                value={pendingWhat}
                onChange={(e) => setPendingWhat(e.target.value)}
                placeholder="e.g. James Chen — API review"
                style={{ height: 26, fontSize: 12, border: `1px solid ${C.border}`, borderRadius: 4, padding: '0 8px', outline: 'none' }}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') setPendingWhat(null);
                  if (e.key === 'Enter' && pendingWhat.trim()) {
                    const parts = pendingWhat.trim().split(/\s*[—–-]\s*/);
                    onStatus('pending', { who: parts.length > 1 ? parts[0] : '', what: parts.length > 1 ? parts.slice(1).join(' — ') : pendingWhat.trim() });
                    setMenu(false); setPendingWhat(null);
                  }
                }}
              />
              <span style={{ fontSize: 11, color: C.muted2 }}>Enter to confirm · Esc back</span>
            </div>
          )}
        </PopoverContent>
      </Popover>

      <span style={{ display: 'flex', alignItems: 'center', gap: 4, minWidth: 0, marginLeft: 'auto' }}>
        {v4 && holder.isMe && right.isMe ? person(right, rightRole) : (
          <>
            {person(holder, 'holder')}
            {kind === 'woo' && onHolders && (holders ?? []).slice(1).map((p) => (
              // Looking at who it is must not remove them: the avatar is inert; the ✕ shows on hover / focus
              // (always on touch) and stays in the tab order.
              <span key={p.email || p.name} className="group" title={`Also waiting on ${p.name} — closes when any of them delivers`} style={{ position: 'relative', display: 'flex', marginLeft: -6 }}>
                <Avatar initials={p.initials} me={false} />
                {editablePeople && (
                  <button type="button" aria-label={`Remove ${p.name}`} title={`Remove ${p.name}`} onClick={() => onHolders(holders!.filter((h) => h !== p))} className="opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus:opacity-100 [@media(pointer:coarse)]:opacity-100" style={{ position: 'absolute', top: -6, right: -6, width: 14, height: 14, borderRadius: 7, border: 'none', background: C.text3, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 0, cursor: 'pointer' }}>
                    <X size={9} strokeWidth={2.5} />
                  </button>
                )}
              </span>
            ))}
            {kind === 'woo' && onHolders && editablePeople && (
              <PeoplePopover title="Also waiting on" me={me} extra={[owner]} exclude={holder} onPick={(p) => {
                const list = holders ?? [holder];
                if (p.isMe || list.some((h) => (h.email && p.email && h.email.toLowerCase() === p.email.toLowerCase()) || h.name === p.name)) return;
                onHolders([...list, { name: p.name || p.email || 'Them', email: p.email, initials: initialsOf(p.name, p.email), isMe: false }]);
              }}>
                <button type="button" title="Add another person" aria-label="Add another person" style={{ width: 18, height: 18, borderRadius: 9, border: `1px dashed ${C.border}`, background: 'transparent', color: C.muted, cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 0 }}>
                  <Plus size={11} strokeWidth={2} />
                </button>
              </PeoplePopover>
            )}
            <span style={{ color: C.iconFaint, fontSize: 12, padding: '0 2px' }}>→</span>
            {person(right, rightRole)}
          </>
        )}
      </span>
      {closeBtn}
    </div>
  );
}
