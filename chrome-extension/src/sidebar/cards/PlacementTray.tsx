/**
 * Accept ▾ tray + "Choose position…" chooser (spec "Placement"). One inset hanging
 * under the card: "Place [Pin as #1] [Choose position…]" — Choose expands the same
 * inset into the agenda list with the new item pre-placed at the end, slot number as
 * an input (type + Enter jumps, ↑↓ steps), "Accept as #k" confirms.
 *
 * Placement keeps the integer Task.agendaOrder (rollout 06 decision 3): no bucket
 * model, so the spec's Today | Week toggle is not rendered — the chooser lists the
 * whole ordered agenda.
 */
import { useEffect, useState } from 'react';
import { ListOrdered, Zap } from 'lucide-react';
import type { AgendaItem } from '../../lib/api';
import { fetchAgenda } from '../../lib/api';
import { Btn, Tray } from '../ui/primitives';
import { C, R } from '../ui/tokens';

interface Props {
  /** Dashed border = suggested card (not yet persisted); solid = accepted "#3 of 5". */
  dashed: boolean;
  /** Current slot when re-placing an accepted item; null for a fresh accept. */
  current: number | null;
  /** The accepted task's id, so the chooser can leave it out of the list. */
  selfTaskId?: string | null;
  /** Card title shown in the pre-placed row. */
  title: string;
  onPin: () => Promise<void>;
  onPlace: (position: number) => Promise<void>;
  onClose: () => void;
  confirmLabel?: string; // "Accept as" | "Move to"
}

export function PlacementTray({ dashed, current, selfTaskId, title, onPin, onPlace, onClose, confirmLabel = 'Accept as' }: Props) {
  const [mode, setMode] = useState<'tray' | 'chooser'>('tray');
  const [busy, setBusy] = useState(false);
  const [agenda, setAgenda] = useState<AgendaItem[] | null>(null);
  const [total, setTotal] = useState(0);

  useEffect(() => {
    if (mode !== 'chooser' || agenda) return;
    let cancelled = false;
    fetchAgenda()
      .then((items) => { if (!cancelled) { const rows = items.filter((i) => i.id !== selfTaskId); setAgenda(rows); setTotal(rows.length); } })
      .catch(() => { if (!cancelled) { setAgenda([]); setTotal(0); } });
    return () => { cancelled = true; };
  }, [mode, agenda, selfTaskId]);

  const run = async (fn: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    try { await fn(); } finally { setBusy(false); }
  };

  if (mode === 'tray') {
    return (
      <Tray dashed={dashed}>
        <span style={{ whiteSpace: 'nowrap', flex: 'none' }}>{current != null ? `#${current}${total ? ` of ${total}` : ''}` : 'Place'}</span>
        <Btn tone="outline" icon={<Zap size={12} color={C.text2} />} label="Pin as #1" title="Put this at the top" disabled={busy} onClick={() => run(onPin)} />
        <Btn tone="outline" icon={<ListOrdered size={12} color={C.text2} />} label="Choose position…" title="Pick the slot in your list" disabled={busy} onClick={() => setMode('chooser')} />
      </Tray>
    );
  }

  return (
    <PositionChooser
      dashed={dashed}
      agenda={agenda}
      current={current}
      title={title}
      busy={busy}
      confirmLabel={confirmLabel}
      onConfirm={(k) => run(() => onPlace(k))}
      onClose={onClose}
    />
  );
}

/** The expanded list. Rows beyond ±2 of the marker dim to 55%. `standalone` drops
 *  the tray chrome so the same chooser works inside a Modal (manual "Add & place…"). */
export function PositionChooser({
  dashed, agenda, current, title, busy, confirmLabel, onConfirm, onClose, standalone,
}: {
  dashed: boolean; agenda: AgendaItem[] | null; current: number | null; title: string; busy: boolean;
  confirmLabel: string; onConfirm: (k: number) => void; onClose: () => void; standalone?: boolean;
}) {
  const n = (agenda?.length ?? 0) + 1;           // slots incl. the new item
  const clamp = (k: number) => Math.min(Math.max(k, 1), n);
  // Pre-placed at the current slot (re-place) or the end of the agenda (fresh accept)
  // until the user moves it; `typed` is the input's draft while it is being edited.
  const [picked, setPicked] = useState<number | null>(null);
  const [typed, setTyped] = useState<string | null>(null);
  const slot = clamp(picked ?? current ?? n);
  const move = (k: number) => { setPicked(clamp(k)); setTyped(null); };
  const commitTyped = () => { const k = parseInt(typed ?? '', 10); if (Number.isFinite(k)) move(k); else setTyped(null); };

  // Build the display order: existing rows with the new item inserted at `slot`.
  const rows: Array<{ key: string; label: string; self: boolean }> = [];
  const others = agenda ?? [];
  for (let i = 1, j = 0; i <= n; i++) {
    if (i === slot) rows.push({ key: '__self', label: title, self: true });
    else { const it = others[j++]; if (it) rows.push({ key: it.id, label: it.title, self: false }); }
  }

  const inner = (
    <>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '6px 10px 4px' }}>
        <span style={{ fontSize: 12, fontWeight: 600, color: C.text }}>Agenda · {n}</span>
        {!standalone && <span onClick={onClose} title="Close" style={{ fontSize: 11, color: C.muted2, cursor: 'pointer' }}>✕</span>}
      </div>
      {!agenda && <div style={{ padding: '6px 10px', fontSize: 11, color: C.muted2 }}>Loading agenda…</div>}
      {agenda && (
        <div style={{ maxHeight: 220, overflowY: 'auto' }}>
          {rows.map((r, idx) => {
            const i = idx + 1;
            const dim = Math.abs(i - slot) > 2;
            if (r.self) {
              return (
                <div key={r.key} style={{ display: 'flex', alignItems: 'center', gap: 8, height: 30, padding: '0 10px', borderRadius: R.chip, background: C.violetSoft, border: `1px dashed ${C.violet300}` }}>
                  <input
                    value={typed ?? String(slot)}
                    title="Type a number to jump"
                    onChange={(e) => setTyped(e.target.value.replace(/[^\d]/g, ''))}
                    onBlur={commitTyped}
                    onClick={(e) => e.stopPropagation()}
                    onKeyDown={(e) => {
                      e.stopPropagation();
                      if (e.key === 'Enter') { e.preventDefault(); commitTyped(); }
                      if (e.key === 'ArrowUp') { e.preventDefault(); move(slot - 1); }
                      if (e.key === 'ArrowDown') { e.preventDefault(); move(slot + 1); }
                      if (e.key === 'Escape') onClose();
                    }}
                    style={{
                      width: 26, height: 20, boxSizing: 'border-box', border: `1px solid ${C.violet}`, borderRadius: R.row,
                      boxShadow: `0 0 0 3px rgba(124,92,255,.2)`, background: C.white, fontSize: 11, fontWeight: 600, color: C.violet,
                      textAlign: 'center', outline: 'none', padding: 0, fontFamily: 'inherit',
                    }}
                  />
                  <span style={{ flex: 1, minWidth: 0, fontSize: 12, fontWeight: 500, color: C.text, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.label}</span>
                  <span title="Move up / down" style={{ display: 'flex', flexDirection: 'column', gap: 2, color: C.violet, fontSize: 9, lineHeight: 1, fontFamily: 'system-ui, sans-serif', cursor: 'pointer' }}>
                    <span onClick={() => move(slot - 1)}>▲</span>
                    <span onClick={() => move(slot + 1)}>▼</span>
                  </span>
                </div>
              );
            }
            return (
              <div key={r.key} onClick={() => move(i)} style={{ display: 'flex', alignItems: 'center', gap: 10, height: 30, padding: '0 10px', borderRadius: R.row, opacity: dim ? 0.55 : 1, cursor: 'pointer' }}>
                <span style={{ width: 26, fontSize: 11, color: C.muted2, textAlign: 'center', flex: 'none' }}>{i}</span>
                <span style={{ flex: 1, minWidth: 0, fontSize: 12, color: C.text, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.label}</span>
              </div>
            );
          })}
        </div>
      )}
      <div style={{ display: 'flex', alignItems: 'center', gap: 2, padding: '6px 6px 4px', borderTop: `1px solid ${C.border}`, marginTop: 4 }}>
        <span style={{ fontSize: 11, color: C.muted2, flex: 1, paddingLeft: 4 }}>Type a number or ↑↓</span>
        <Btn tone="primary" label={`${confirmLabel} #${slot}`} title="Accept at this position" disabled={busy || !agenda} onClick={() => onConfirm(slot)} />
      </div>
    </>
  );
  return standalone
    ? <div style={{ display: 'flex', flexDirection: 'column' }}>{inner}</div>
    : <Tray dashed={dashed} style={{ flexDirection: 'column', alignItems: 'stretch', gap: 0, padding: 4 }}>{inner}</Tray>;
}
