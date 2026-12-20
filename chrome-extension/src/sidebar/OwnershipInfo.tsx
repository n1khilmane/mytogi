/**
 * OwnershipInfo — the ⓘ "Project & owner" popover on every commitment / waiting-on card.
 * Renders what the backend already knows (context name + the cached Gate C
 * project-ownership tag for this counterparty). Never triggers detection; missing
 * fields read "Not assessed". Inline styles only (Shadow DOM).
 */
import { useEffect, useRef, useState } from 'react';
import { Info } from 'lucide-react';
import type { Ownership } from '../lib/ownership';

export type { Ownership };

export function OwnershipInfo({ ownership, align = 'right' }: {
  ownership?: Ownership | null;
  /** Which edge the popover hangs from. Right for icon rows, left for metadata blocks. */
  align?: 'left' | 'right';
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    function onDoc(e: Event) {
      // composedPath so the check works through the Shadow DOM boundary.
      if (ref.current && !e.composedPath().includes(ref.current)) setOpen(false);
    }
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, [open]);

  const o = ownership ?? {};
  const ownerLine = o.owner
    ? `${o.owner}${o.userIsOwner === true ? ' (you)' : o.userIsOwner === false ? ' (not you)' : ''}`
    : o.userIsOwner === true ? 'You' : o.userIsOwner === false ? 'Someone else' : 'Not assessed';

  return (
    <span ref={ref} style={{ position: 'relative', display: 'inline-flex' }}>
      <button
        type="button"
        onClick={(e) => { e.stopPropagation(); setOpen((v) => !v); }}
        title="Project & owner"
        style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: open ? '#6D28D9' : '#9CA3AF', display: 'flex', alignItems: 'center' }}
      >
        <Info style={{ width: 14, height: 14 }} strokeWidth={1.6} />
      </button>
      {open && (
        <div
          onClick={(e) => e.stopPropagation()}
          style={{
            position: 'absolute', top: 20, [align]: 0, zIndex: 50, width: 240,
            background: 'white', border: '1px solid #E5E7EB', borderRadius: 8,
            boxShadow: '0 8px 24px rgba(0,0,0,0.12)', padding: '8px 10px',
            fontSize: 11, color: '#1E293B', lineHeight: 1.45, textAlign: 'left',
          }}
        >
          <div><span style={{ color: '#64748B' }}>Project:</span> {o.project || 'Not assessed'}</div>
          <div style={{ marginTop: 2 }}><span style={{ color: '#64748B' }}>Project owner:</span> {ownerLine}</div>
          {o.reasoning && (
            <div style={{ marginTop: 4, color: '#64748B', fontStyle: 'italic' }}>{o.reasoning}</div>
          )}
        </div>
      )}
    </span>
  );
}
