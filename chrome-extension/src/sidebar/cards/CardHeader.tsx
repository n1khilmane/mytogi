/**
 * Card header (spec "Header"): stage pill on the left — Suggested (sparkle) · due date
 * (calendar, red if past) · Awaiting (hourglass) · Completed (check + timestamp) — and
 * the who-strip on the right: hand + holder avatar → shield + owner avatar. Indigo
 * avatar = the current user. The ▾ people-select arrives with the backend (P7).
 */
import type { MouseEvent, ReactNode } from 'react';
import { Calendar, CheckCircle2, Hand, Hourglass, RotateCcw, ShieldCheck, Sparkles } from 'lucide-react';
import type { Kind, Person, Stage } from './model';
import { Avatar, Btn, Caret, Pill } from '../ui/primitives';
import { C, fmtDate, isPast } from '../ui/tokens';

export function CardHeader({
  stage, kind, due, completedAt, onReopen, reopening, holder, owner, editablePeople, onHolderClick, onOwnerClick,
}: {
  stage: Stage; kind: Kind;
  due?: string | null;
  completedAt?: string | null;
  onReopen?: () => void;
  reopening?: boolean;
  holder: Person; owner: Person;
  editablePeople?: boolean;
  onHolderClick?: (e: MouseEvent<HTMLElement>) => void;
  onOwnerClick?: (e: MouseEvent<HTMLElement>) => void;
}) {
  if (stage === 'completed') {
    return (
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '10px 12px 6px' }}>
        <CheckCircle2 size={14} color={C.green} strokeWidth={1.75} style={{ flex: 'none' }} />
        <span style={{ fontSize: 11, fontWeight: 500, color: C.greenText, whiteSpace: 'nowrap', flex: 'none' }}>Completed</span>
        {completedAt && <span style={{ fontSize: 11, color: C.muted2, whiteSpace: 'nowrap', flex: 'none' }}>· {fmtDate(completedAt)}</span>}
        <span style={{ marginLeft: 'auto' }} />
        {onReopen && (
          <Btn tone="muted" icon={<RotateCcw size={12} color={C.muted2} />} label="Reopen" title="Reopen — back to its previous status" disabled={reopening} onClick={onReopen} style={{ height: 22, fontSize: 11 }} />
        )}
      </div>
    );
  }

  let pill: ReactNode;
  if (stage === 'suggested') {
    pill = <Pill icon={<Sparkles size={12} color={C.violet} strokeWidth={1.75} />} label="Suggested" color={C.violet} border={C.violetDash} title="Suggested — not yet accepted" />;
  } else if (kind === 'woo') {
    pill = <Pill icon={<Hourglass size={12} color={C.amberText} strokeWidth={1.75} />} label="Awaiting" color={C.amberText} border={C.amberBorder} title="Awaiting their reply" />;
  } else {
    const past = isPast(due);
    const color = past ? C.red : C.text3;
    pill = (
      <Pill
        icon={<Calendar size={12} color={past ? C.red : C.icon} strokeWidth={1.75} />}
        label={due ? fmtDate(due) : 'No due'}
        color={due ? color : C.muted2}
        border={past ? C.redBorder : C.border}
        title={due ? (past ? `Due ${fmtDate(due)} — overdue` : `Due ${fmtDate(due)}`) : 'No due date — set one in the grid below'}
      />
    );
  }

  const personStyle = (clickable: boolean) => ({ display: 'flex', alignItems: 'center', gap: 3, cursor: clickable ? 'pointer' : 'default' } as const);
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '10px 12px 8px' }}>
      {pill}
      <span style={{ display: 'flex', alignItems: 'center', gap: 4, minWidth: 0, marginLeft: 'auto' }}>
        <span title={`Holder — does it · ${holder.name}`} style={personStyle(!!editablePeople)} onClick={editablePeople ? onHolderClick : undefined}>
          <Hand size={13} color={C.icon} strokeWidth={1.75} />
          <Avatar initials={holder.initials} me={holder.isMe} />
          {editablePeople && <Caret />}
        </span>
        <span style={{ color: C.iconFaint, fontSize: 12, padding: '0 2px' }}>→</span>
        <span title={`Project owner — accountable · ${owner.name}`} style={personStyle(!!editablePeople)} onClick={editablePeople ? onOwnerClick : undefined}>
          <ShieldCheck size={13} color={C.icon} strokeWidth={1.75} />
          <Avatar initials={owner.initials} me={owner.isMe} />
          {editablePeople && <Caret />}
        </span>
      </span>
    </div>
  );
}
