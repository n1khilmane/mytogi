/**
 * Action bar (spec "Actions · suggested" / "Actions · accepted").
 *   suggested  yours: Dismiss ▾ · Edit · [Accept | ▾]      WOO: Dismiss · Edit · Accept
 *   accepted   yours: Complete ▾ · Hand off · #n ▾ · (trash) · Open ↗
 *              WOO:   Nudge · Back to me · (trash) · Open ↗
 * Merge mode swaps the whole bar for the "Select for merge" checkbox.
 */
import type { MouseEvent } from 'react';
import { ArrowLeft, CheckCircle2, CornerUpRight, Megaphone, Pencil, PlusCircle, Split, Trash2, X } from 'lucide-react';
import type { Kind, Stage } from './model';
import { Btn, Caret } from '../ui/primitives';
import { C, R } from '../ui/tokens';

interface ActionHandlers {
  onAccept: () => void;
  onAcceptMenu?: (anchor: HTMLElement) => void;
  onDismiss: () => void;
  onDismissMenu?: (anchor: HTMLElement) => void;
  onEdit?: () => void;
  onComplete?: () => void;
  onCompleteMenu?: (anchor: HTMLElement) => void;
  onHandOff?: (anchor: HTMLElement) => void;
  onSlotChip?: () => void;
  slotLabel?: string;
  slotOpen?: boolean;
  onArchive?: () => void;
  onOpen?: () => void;
  onNudge?: () => void;
  onBackToMe?: () => void;
  onSplit?: () => void;
  splitCount?: number;
}

export function CardActions({
  stage, kind, busy, h, selectMode, selected, selectDisabled, onToggleSelect,
}: {
  stage: Stage; kind: Kind; busy: boolean; h: ActionHandlers;
  selectMode?: boolean; selected?: boolean; selectDisabled?: boolean; onToggleSelect?: () => void;
}) {
  // Gmail's companion panel is ~290px inside the card: the accepted bars (Complete ▾ ·
  // Hand off · #n ▾ · trash · Open, or Nudge · Back to me · Received ▾ · …) don't fit on
  // one line, so the bar wraps and the right-hand group drops to a second line instead
  // of overflowing the panel (which gave the whole sidebar a horizontal scrollbar).
  const bar = { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 2, rowGap: 4, padding: '6px 8px 6px 6px', borderTop: `1px solid ${C.border}`, marginTop: 6 } as const;
  const right = { marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 2 } as const;

  if (selectMode) {
    return (
      <label title={selectDisabled ? 'Cannot merge a composed row' : 'Select for merge'} style={{ ...bar, gap: 6, cursor: selectDisabled ? 'not-allowed' : 'pointer', opacity: selectDisabled ? 0.4 : 1 }}>
        <input type="checkbox" checked={!!selected} disabled={selectDisabled} onChange={onToggleSelect} style={{ width: 16, height: 16, accentColor: C.violet }} />
        <span style={{ fontSize: 11, color: C.text2 }}>Select for merge</span>
      </label>
    );
  }

  const stop = (fn?: (a: HTMLElement) => void) => (e: MouseEvent<HTMLElement>) => { e.stopPropagation(); fn?.(e.currentTarget); };

  if (stage === 'suggested') {
    return (
      <div style={bar}>
        <Btn tone="muted" icon={<X size={13} color={C.muted2} />} label="Dismiss" title={h.onDismissMenu ? 'Not a commitment / not mine / duplicate' : 'Dismiss'} disabled={busy}
          onClick={h.onDismissMenu ? stop(h.onDismissMenu) : h.onDismiss} />
        {h.onDismissMenu && <span onClick={stop(h.onDismissMenu)} style={{ marginLeft: -6, marginRight: 4, cursor: 'pointer' }}><Caret /></span>}
        {h.onEdit && <Btn icon={<Pencil size={13} color={C.text2} />} label="Edit" title="Edit all fields before accepting" disabled={busy} onClick={h.onEdit} />}
        {h.onSplit && <Btn icon={<Split size={13} color={C.text2} />} title={`Split into ${h.splitCount ?? 'multiple'} commitments`} disabled={busy} onClick={h.onSplit} />}
        <span style={right}>
          {kind === 'yours' && h.onAcceptMenu ? (
            <span style={{ display: 'flex', alignItems: 'stretch', borderRadius: R.chip, overflow: 'hidden', background: C.violet, flex: 'none', opacity: busy ? 0.6 : 1 }}>
              <Btn tone="primary" icon={<PlusCircle size={13} color={C.white} />} label="Accept" title="Accept — add, sorted by due date" disabled={busy} onClick={h.onAccept} style={{ borderRadius: 0, padding: '0 10px 0 8px' }} />
              <span title="Accept and place…" onClick={busy ? undefined : stop(h.onAcceptMenu)} style={{ display: 'flex', alignItems: 'center', padding: '0 7px', borderLeft: '1px solid rgba(255,255,255,.25)', background: C.violetHover, cursor: 'pointer' }}>
                <Caret color={C.white} />
              </span>
            </span>
          ) : (
            <Btn tone="primary" icon={<PlusCircle size={13} color={C.white} />} label="Accept" title={kind === 'woo' ? 'Accept — add to waiting-on' : 'Accept'} disabled={busy} onClick={h.onAccept} />
          )}
        </span>
      </div>
    );
  }

  // accepted
  if (kind === 'yours') {
    return (
      <div style={bar}>
        <Btn tone="green" icon={<CheckCircle2 size={13} color={C.greenText} />} label="Complete" title="Mark complete — Togi couldn't have known" disabled={busy} onClick={h.onComplete} />
        {h.onCompleteMenu && <span onClick={stop(h.onCompleteMenu)} title="Already done — Togi missed this" style={{ marginLeft: -6, marginRight: 4, cursor: 'pointer' }}><Caret /></span>}
        {h.onHandOff && <Btn icon={<CornerUpRight size={13} color={C.text2} />} label="Hand off" title="Give this to someone → becomes waiting on others" disabled={busy} onClick={stop(h.onHandOff)} />}
        {h.onSlotChip && (
          <span
            title="Agenda position — change"
            onClick={h.onSlotChip}
            style={{
              display: 'flex', alignItems: 'center', gap: 3, height: 24, padding: '0 7px', border: `1px solid ${C.border}`, borderRadius: R.chip,
              fontSize: 11, fontWeight: 600, color: C.violet, cursor: 'pointer', background: h.slotOpen ? C.violetSoft : C.white, whiteSpace: 'nowrap',
            }}
          >
            {h.slotLabel}<Caret />
          </span>
        )}
        <span style={right}>
          {h.onArchive && <Btn tone="muted" icon={<Trash2 size={13} color={C.iconDim} />} title="Archive" disabled={busy} onClick={h.onArchive} />}
          {h.onOpen && <a href="#" onClick={(e) => { e.preventDefault(); h.onOpen?.(); }} title="Open in Togi" style={{ fontSize: 12, color: C.violet, whiteSpace: 'nowrap', padding: '0 4px', textDecoration: 'none' }}>Open ↗</a>}
        </span>
      </div>
    );
  }
  return (
    <div style={bar}>
      {h.onNudge && <Btn icon={<Megaphone size={13} color={C.text2} />} label="Nudge" title="Draft a nudge on the thread" disabled={busy} onClick={h.onNudge} />}
      {h.onBackToMe && <Btn icon={<ArrowLeft size={13} color={C.text2} />} label="Back to me" title="Take it back → becomes your commitment" disabled={busy} onClick={h.onBackToMe} />}
      {h.onComplete && <Btn tone="green" icon={<CheckCircle2 size={13} color={C.greenText} />} label="Received" title="They delivered — close this" disabled={busy} onClick={h.onComplete} />}
      {h.onCompleteMenu && <span onClick={stop(h.onCompleteMenu)} title="Already received — pick the email" style={{ marginLeft: -6, marginRight: 4, cursor: 'pointer' }}><Caret /></span>}
      <span style={right}>
        {h.onArchive && <Btn tone="muted" icon={<Trash2 size={13} color={C.iconDim} />} title="Delete" disabled={busy} onClick={h.onArchive} />}
        {h.onOpen && <a href="#" onClick={(e) => { e.preventDefault(); h.onOpen?.(); }} title="Open in Togi" style={{ fontSize: 12, color: C.violet, whiteSpace: 'nowrap', padding: '0 4px', textDecoration: 'none' }}>Open ↗</a>}
      </span>
    </div>
  );
}
